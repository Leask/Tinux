"""Synthetic SSPM reservation checks and offline DTB changes."""

from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import titan2_gpu as menu  # noqa: E402
import titan2_sspm as sspm  # noqa: E402
from usb_wire import sha  # noqa: E402


class ReservationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tree = Path(tmp.name)
        self.reserved = self.tree / 'reserved-memory'
        self.shared = self.reserved / 'shared'
        self.shared.mkdir(parents=True)
        for name in ('#address-cells', '#size-cells'):
            (self.reserved / name).write_bytes(struct.pack('>I', 2))
        (self.reserved / 'ranges').touch()
        (self.shared / 'compatible').write_bytes(b'mediatek,sspm_ap-shared\0')
        (self.shared / 'no-map').touch()
        (self.shared / 'reg').write_bytes(struct.pack('>QQ', 0x7f970000,
                                                       0x110000))
        (self.tree / 'compatible').write_bytes(b'unihertz,titan2\0')
        for path in sspm.NODES + (sspm.MCUPM,):
            node = self.tree / path[1:]
            node.mkdir(parents=True)
            (node / 'status').write_bytes(b'disabled\0')
        client = self.tree / sspm.SSPM[1:]
        (client / 'reg-names').write_bytes(b'sspm_base\0cfgreg\0mbox_share\0')
        (client / 'reg').write_bytes(struct.pack(
            '>6I', 0x1c300000, 0x2c000, 0x1c340000, 0x10000, 0x1c380000, 0x80))
        self.proto = self.tree / 'firmware/scmi/protocol@80'
        self.proto.mkdir()
        (self.proto / 'mediatek,scmi-plt').write_bytes(struct.pack('>I', 7))

    def test_live_preflight(self):
        sspm.preflight(self.tree)
        (self.proto / 'mediatek,scmi-plt').write_bytes(struct.pack('>I', 6))
        with self.assertRaisesRegex(ValueError, 'platform feature'):
            sspm.preflight(self.tree)

    def test_mcupm_requires_running_sspm(self):
        with self.assertRaisesRegex(ValueError, 'starting profile'):
            sspm.preflight(self.tree, mcupm=True)
        for path in sspm.NODES:
            (self.tree / path[1:] / 'status').write_bytes(b'okay\0')
        with self.assertRaisesRegex(ValueError, 'starting profile'):
            sspm.preflight(self.tree)
        (self.tree / sspm.MCUPM[1:] / 'status').write_bytes(b'okay\0')
        with self.assertRaisesRegex(ValueError, 'MCUPM disabled'):
            sspm.preflight(self.tree, mcupm=True)

    def test_mcupm_transport(self):
        for path in sspm.NODES:
            (self.tree / path[1:] / 'status').write_bytes(b'okay\0')
        node = self.tree / sspm.MCUPM[1:]
        (node / 'compatible').write_bytes(b'mediatek,mt6878-mcupm\0')
        registers = [0xc540000, 0x22000]
        names = ['mcupm_base']
        irqs = []
        lines = [f'mbox{i}' for i in range(8)]
        for i, name in enumerate(lines):
            irqs.extend([0, 24 + i, 4, 0])
            registers.extend([0xc56fb00 + i * 160, 160, 0xc582004, 4,
                              0xc582018, 4, 0xc582000, 4, 0xc582010, 4])
            names.extend(f'{name}_{k}' for k in 'base set clr send recv'.split())
        (node / 'reg').write_bytes(struct.pack('>82I', *registers))
        (node / 'interrupts').write_bytes(struct.pack('>32I', *irqs))
        for key, values in [('reg-names', names), ('interrupt-names', lines)]:
            (node / key).write_bytes(('\0'.join(values) + '\0').encode())
        sspm.preflight(self.tree, mcupm=True)
        for prop in ('reg', 'interrupts', 'reg-names', 'interrupt-names'):
            with self.subTest(prop=prop):
                field = node / prop
                data = field.read_bytes()
                field.write_bytes(data[:-1])
                with self.assertRaisesRegex(ValueError, 'MCUPM ' + prop):
                    sspm.preflight(self.tree, mcupm=True)
                field.write_bytes(data)

    def test_ambiguous_or_absent(self):
        other = self.reserved / 'other'
        shutil.copytree(self.shared, other)
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            sspm.preflight(self.tree)
        (other / 'compatible').unlink()
        (self.shared / 'compatible').unlink()
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            sspm.preflight(self.tree)

    def test_reject_overlap_in_second_range(self):
        other = self.reserved / 'other'
        other.mkdir()
        reg = other / 'reg'
        low = struct.pack('>QQ', 0x7f960000, 0x10000)
        reg.write_bytes(low)
        sspm.preflight(self.tree)
        reg.write_bytes(low + struct.pack('>QQ', 0x7fa7f000, 0x2000))
        with self.assertRaisesRegex(ValueError, 'overlap'):
            sspm.preflight(self.tree)

    def test_reject_unsafe_layouts(self):
        for prop, value in (
            ('reusable', b''), ('status', b'disabled\0'),
            ('reg', struct.pack('>QQ', 0x7f970000, 8)),
            ('reg', struct.pack('>QQ', 0xfffff000, 0x110000)),
        ):
            with self.subTest(prop=prop, value=value):
                path = self.shared / prop
                path.write_bytes(value)
                with self.assertRaisesRegex(ValueError, 'reservation'):
                    sspm.preflight(self.tree)
                path.unlink()

    def test_no_map_required(self):
        (self.shared / 'no-map').unlink()
        with self.assertRaisesRegex(ValueError, 'reservation'):
            sspm.preflight(self.tree)

    def test_reject_other_memory_region(self):
        (self.tree / sspm.SSPM[1:] / 'memory-region').touch()
        with self.assertRaisesRegex(ValueError, 'mailbox'):
            sspm.preflight(self.tree)


SOURCE = b"""/dts-v1/;
/ {
    firmware { scmi { status = "disabled"; }; };
    soc@0 {
        sspm@1c300000 { status = "disabled"; };
        mailbox@1c351000 { status = "disabled"; };
        mcupm@c540000 { status = "disabled"; };
        ufshci@112b0000 { mediatek,ufs-disable-mcq; };
    };
};
"""


@unittest.skipUnless(all(shutil.which(s) for s in ('dtc', 'fdtget', 'fdtput')),
                     'requires device tree tools')
class SspmTreeTest(unittest.TestCase):
    def compile_tree(self, data):
        return subprocess.check_output(
            ['dtc', '-q', '-I', 'dts', '-O', 'dtb'], input=data)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'tree.dtb'
        self.before = self.compile_tree(SOURCE)
        self.path.write_bytes(self.before)
        self.config = b'\n'.join(
            f'CONFIG_{name}=y'.encode() for name in sspm.DRIVERS)

    def enable_and_compare(self, mcupm):
        nodes = ['/soc@0/mailbox@1c351000', '/firmware/scmi',
                 '/soc@0/sspm@1c300000']
        config = self.config
        pin = 'SSPM_TREE'
        if mcupm:
            nodes.append('/soc@0/mcupm@c540000')
            config += b'\n' + b'\n'.join(
                f'CONFIG_{key}=y'.encode() for key in sspm.MCUPM_DRIVERS)
            pin = 'MCUPM_TREE'
        source = SOURCE.replace(b'disabled', b'okay', len(nodes))
        expected = self.compile_tree(source)
        # fdtput can leave old bytes in alignment padding. Pin its actual
        # output and compare the decompiled tree to a separate DTS build.
        other = self.path.with_name('reference.dtb')
        other.write_bytes(self.before)
        for node in nodes:
            subprocess.run(['fdtput', '-t', 's', other, node, 'status',
                            'okay'], check=True)
        with patch.object(sspm, pin, sha(other.read_bytes())):
            sspm.enable(self.path, sha(self.before), config, mcupm=mcupm)
        dump = ['dtc', '-q', '-I', 'dtb', '-O', 'dts']
        self.assertEqual(subprocess.check_output(dump + [self.path]),
                         subprocess.check_output(dump, input=expected))
        with self.assertRaises(ValueError):
            sspm.enable(self.path, sha(self.before), config, mcupm=mcupm)

    def test_only_sspm_transport_enabled(self):
        self.enable_and_compare(False)

    def test_mcupm_preserves_storage(self):
        self.enable_and_compare(True)

    def test_require_mcupm_transport(self):
        for missing in sspm.MCUPM_DRIVERS:
            config = self.config + b'\n' + b'\n'.join(
                f'CONFIG_{key}=y'.encode() for key in sspm.MCUPM_DRIVERS
                if key != missing)
            with self.assertRaisesRegex(ValueError, missing):
                sspm.enable(self.path, sha(self.before), config, mcupm=True)
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_kernel_profiles_are_not_interchangeable(self):
        opts = dict(bluetooth=True, probes=True, handover=True,
                    infrared=True, pmic_keys=True)
        with patch.object(menu, 'MCUPM_KERNEL', sha(self.before)):
            menu.check_bluetooth_kernel(self.path, **opts, mcupm=True)
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                menu.check_bluetooth_kernel(self.path, **opts)
            opts['pmic_keys'] = False
            with self.assertRaisesRegex(ValueError, 'PMIC'):
                menu.check_bluetooth_kernel(self.path, **opts, mcupm=True)

    def test_missing_driver_or_wrong_digest_does_not_modify_input(self):
        for name in sspm.DRIVERS:
            key = f'CONFIG_{name}=y'.encode()
            with self.assertRaisesRegex(ValueError, 'built-in'):
                sspm.enable(self.path, sha(self.before),
                            self.config.replace(key, key[:-1] + b'm'))
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            sspm.enable(self.path, sha(self.before), self.config)
        self.assertEqual(self.path.read_bytes(), self.before)
