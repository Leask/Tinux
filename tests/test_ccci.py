"""Test modem handoff checks with synthetic headers and device metadata."""

from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import titan2_ccci as ccci  # noqa: E402
import titan2_ufs as ufs  # noqa: E402
from usb_wire import sha  # noqa: E402


class ModemTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.node = self.root / ccci.MODEM[1:]
        self.node.mkdir(parents=True)
        (self.root / 'compatible').write_bytes(b'unihertz,titan2\0')
        (self.node / 'compatible').write_bytes(b'mediatek,mt6878-ccci\0')
        (self.node / 'status').write_bytes(b'disabled\0')
        self.info = self.node / 'ccci,modem_info_v2'
        self.fields = (65536, 1024, 0, 3, 2, 1, 0)
        self.info.write_bytes(ccci.HEADER.pack(*self.fields) + bytes(16))
        self.resv = self.root / 'reserved-memory'
        self.resv.mkdir()
        for prop in ('#size-cells', '#address-cells'):
            (self.resv / prop).write_bytes(struct.pack('>I', 2))
        (self.resv / 'ranges').touch()
        for i, name in enumerate((*ccci.SHARED, ccci.MD), 1):
            node = self.resv / str(i)
            node.mkdir()
            (node / 'compatible').write_bytes(name + b'\0')
            (node / 'no-map').touch()
            (node / 'reg').write_bytes(struct.pack('>QQ', 65536 * i, 65536))

    def test_stages(self):
        ccci.check_handoff(self.root, False)
        with self.assertRaises(ValueError):
            ccci.check_handoff(self.root, True)
        (self.node / 'status').write_bytes(b'okay\0')
        ccci.check_handoff(self.root, True)
        for name in ccci.FORBIDDEN:
            with self.subTest(prop=name):
                path = self.node / name
                path.touch()
                with self.assertRaises(ValueError):
                    ccci.check_handoff(self.root, True)
                path.unlink()

    def test_lk_header(self):
        for pos, bad in [(0, 65537), (1, 65537), (1, 40), (2, 1), (3, 2),
                         (4, 0), (4, 14), (5, 2), (6, 1)]:
            with self.subTest(pos=pos, bad=bad):
                data = list(self.fields)
                data[pos] = bad
                self.info.write_bytes(ccci.HEADER.pack(*data))
                with self.assertRaisesRegex(ValueError, 'handoff'):
                    ccci.check_handoff(self.root, False)
        self.info.write_bytes(bytes(31))
        with self.assertRaisesRegex(ValueError, 'short'):
            ccci.check_handoff(self.root, False)

    def test_reservations(self):
        node = self.resv / '2'
        (node / 'no-map').unlink()
        with self.assertRaisesRegex(ValueError, 'invalid modem'):
            ccci.tag_window(self.resv)
        (node / 'no-map').touch()
        extra = self.resv / 'other'
        extra.mkdir()
        (extra / 'reg').write_bytes(struct.pack('>QQ', 65535, 2))
        with self.assertRaisesRegex(ValueError, 'overlapping'):
            ccci.tag_window(self.resv)
        (extra / 'reg').write_bytes(struct.pack('>QQ', (1 << 64) - 1, 2))
        with self.assertRaisesRegex(ValueError, 'range'):
            ccci.tag_window(self.resv)
        (extra / 'reg').unlink()
        (extra / 'compatible').write_bytes((node / 'compatible').read_bytes())
        (extra / 'reg').write_bytes(struct.pack('>QQ', 500000, 65536))
        (extra / 'no-map').touch()
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            ccci.tag_window(self.resv)

    def test_controls_off(self):
        params = self.root / 'sys/module/mtk_ccci/parameters'
        params.mkdir(parents=True)
        for name in ccci.PARAMS:
            (params / name).write_bytes(b'N\n')
        bus = self.root / 'sys/bus/platform'
        driver = bus / 'drivers/mtk-ccci-md'
        driver.mkdir(parents=True)
        ccci.check_driver(self.root, False)
        for name in ccci.PARAMS:
            with self.subTest(name=name):
                (params / name).write_bytes(b'Y\n')
                with self.assertRaisesRegex(ValueError, 'parameter'):
                    ccci.check_driver(self.root, False)
                (params / name).write_bytes(b'N\n')
        link = bus / 'devices/d180000.mddriver/driver'
        link.parent.mkdir(parents=True)
        link.symlink_to(driver)
        with self.assertRaisesRegex(ValueError, 'binding'):
            ccci.check_driver(self.root, False)
        dev = self.root / 'dev'
        dev.mkdir()
        for name in ccci.DEVICES:
            (dev / name).touch()
        with self.assertRaisesRegex(ValueError, 'root-only'):
            ccci.check_driver(self.root, True)
        self.check_bound(dev)

    def check_bound(self, dev):
        original = Path.lstat
        info = SimpleNamespace(st_mode=stat.S_IFCHR | 0o600, st_uid=0)

        def metadata(path):
            return info if path.parent == dev else original(path)

        with patch.object(Path, 'lstat', metadata):
            ccci.check_driver(self.root, True)
            info.st_mode |= 0o004
            with self.assertRaisesRegex(ValueError, 'root-only'):
                ccci.check_driver(self.root, True)
            (self.root / 'sys/class/wwan/port').mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, 'WWAN'):
                ccci.check_driver(self.root, True)

    @unittest.skipUnless(all(map(shutil.which, ('dtc', 'fdtput', 'fdtget'))),
                         'needs device tree tools')
    def test_only_one_status_change(self):
        dtb = self.root / 'test.dtb'
        config = (b'CONFIG_WWAN=y\nCONFIG_MTK_CCCI=y\n'
                  b'CONFIG_OF_RESERVED_MEM=y\nCONFIG_CMDLINE=""\n')
        src = b'''/dts-v1/;
/ { soc@0 { mddriver@d180000 { status = "disabled"; };
    ufshci@112b0000 { mediatek,ufs-rtff-mtcmos; }; }; };
'''
        subprocess.run(['dtc', '-q', '-o', dtb, '-I', 'dts', '-O', 'dtb'],
                       input=src, check=True)
        before = dtb.read_bytes()
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            ccci.enable(dtb, config)
        with patch.object(ufs, 'TREE', sha(before)):
            with self.assertRaisesRegex(ValueError, 'configuration'):
                ccci.enable(dtb, config.replace(b'CCCI=y', b'CCCI=m'))
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                ccci.enable(dtb, config)
            self.assertEqual(dtb.read_bytes(), before)
            ref = self.root / 'ref.dtb'
            ref.write_bytes(before)
            subprocess.run(['fdtput', '-t', 's', ref, ccci.MODEM,
                            'status', 'okay'], check=True)
            with patch.object(ccci, 'PROBE_TREE', sha(ref.read_bytes())):
                ccci.enable(dtb, config)
                self.assertEqual(dtb.read_bytes(), ref.read_bytes())
