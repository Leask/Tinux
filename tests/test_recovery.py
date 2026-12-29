"""In-memory tests for the recovery checks. No phone or ZIP required."""

import hashlib
import io
from pathlib import Path
import struct
import sys
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from boot_ram import newc  # noqa: E402
from factory_audit import compare_image, select  # noqa: E402
from recovery_audit import CERT_PATH, envelope, scan  # noqa: E402
from slot_map import BASES, Extent, SECTOR, overlap, read_view  # noqa: E402
from stock_boot import lk_ramdisk  # noqa: E402
from stock_board import tree  # noqa: E402
from usb_roundtrip import transport  # noqa: E402
from super_image import (  # noqa: E402
    FILL, RAW, SKIP, SPARSE, checked, chunks, lp_view,
)


class RecoveryTests(unittest.TestCase):
    def test_physical_transport_filter(self):
        usb = 'anonymous device usb:1-1 model:Titan_2 transport_id:4\n'
        self.assertEqual(transport(usb), '4')
        for bad in (usb + usb, usb.replace('usb:', 'tcp:'),
                    usb.replace('device', 'offline'),
                    usb.replace('Titan_2', 'Titan_2_Elite')):
            with self.assertRaises(ValueError):
                transport(bad)

    def test_single_tree(self):
        dtb = struct.pack('>II', 0xd00dfeed, 40) + bytes(32)
        header = struct.pack('>8I', 0xd7b7ab1e, 104, 32, 32, 1, 32, 2048, 0)
        sample = header + struct.pack('>II', 40, 64) + bytes(24) + dtb
        self.assertEqual(tree(sample), dtb)
        for index in (0, 7, 19, 35, 39, 64, 71):
            bad = bytearray(sample)
            bad[index] ^= 1
            with self.assertRaises(ValueError):
                tree(bad)

    def test_only_known_files(self):
        blob = newc({CERT_PATH.decode(): b'key', 'extra': b'unused'})
        self.assertEqual(scan(blob), {CERT_PATH: b'key'})
        for bad in (blob[1:], blob[:-16], blob + b'extra'):
            with self.assertRaises(ValueError):
                scan(bad)

    def test_signed_bounds(self):
        self.assertEqual(envelope(struct.pack('<3H', 20, 65535, 30), 256),
                         (224, 14))
        for fields in ((6, 65535, 12), (21, 65535, 20),
                       (20, 0, 30), (20, 65535, 250)):
            with self.assertRaises(ValueError):
                envelope(struct.pack('<3H', *fields), 256)

    def test_lk_gap_and_bootconfig(self):
        parts = [b'vendor', b'recovery', b'init']
        normal = lk_ramdisk(parts, False)
        recovery = lk_ramdisk(parts, True)
        self.assertEqual(len(normal), len(recovery))
        self.assertTrue(normal.startswith(b'vendorinit' + b'U' * 8))
        self.assertTrue(recovery.startswith(b'vendorrecoveryinit'))
        for blob in (normal, recovery):
            self.assertEqual(len(blob) % 4, 0)
            size, checksum, magic = struct.unpack('<II12s', blob[-20:])
            self.assertEqual(magic, b'#BOOTCONFIG\n')
            self.assertEqual(checksum, sum(blob[-20 - size:-20]))


class SlotTests(unittest.TestCase):
    def test_shared_and_cross_named(self):
        a = [Extent(2, 10, 'x_a'), Extent(12, 13, 'y_a')]
        b = [Extent(3, 7, 'x_b'), Extent(8, 14, 'y_b')]
        self.assertEqual(overlap(a, b), (7 * SECTOR, 2 * SECTOR))

    def test_matching_physical_view(self):
        body = ['Slot 0:', 'Header flags: virtual_ab_device', 'Partition table:']
        summary = ['Super partition layout:']
        for i, name in enumerate(BASES):
            at = 2048 + i * 8
            body.extend([f'  Name: {name}_a', '  Group: main_a',
                         '  Attributes: readonly,updated',
                         f'    0 .. 7 linear super {at}'])
            summary.append(f'super: {at} .. {at + 8}: {name}_a (8 sectors)')
        summary.extend(['  Partition name: super', '  First sector: 2048',
                        '  Size: 9663676416 bytes', 'Current slot: _a',
                        'Update state: none'])
        data = '\n'.join(body + summary)
        self.assertEqual(len(read_view(data, 'a')), len(BASES))
        for before, after in [('0 .. 7', '1 .. 7'), ('2048 ..', '2049 ..'),
                              ('state: none', 'state: merging'),
                              ('main_a', 'cow'), ('readonly', 'none')]:
            with self.assertRaises(ValueError):
                read_view(data.replace(before, after, 1), 'a')


class FactoryTests(unittest.TestCase):
    def test_exact_padding_and_changes(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as archive:
            archive.writestr('folder/ok.img', b'A')
        with zipfile.ZipFile(buf) as archive:
            item = select(archive)['ok.img']
            for data, length in [(b'A', 0), (b'A' + bytes(4095), 4095)]:
                sha = hashlib.sha256(data).hexdigest()
                self.assertEqual(compare_image(archive, item, sha), length)
            for bad in (b'A\0', b'B' + bytes(4095)):
                with self.assertRaises(ValueError):
                    compare_image(archive, item, hashlib.sha256(bad).hexdigest())

    def test_ambiguous_members(self):
        for name in ('b/boot.img', '../test', '/absolute', r'x\y'):
            data = io.BytesIO()
            with zipfile.ZipFile(data, 'w') as archive:
                archive.writestr('a/boot.img', b'')
                archive.writestr(name, b'')
                with self.assertRaises(ValueError):
                    select(archive)

    def test_direct_and_menu_stops(self):
        # Both runs must reach init. Failure before the module is different.
        from menu_lab import check_first_stage
        for error in (b'Kernel panic', b'Run /init as init process\n',
                      b'VFS: Unable to mount root fs'):
            with self.assertRaises(RuntimeError):
                check_first_stage(error)

    def test_geometry_digest(self):
        geo = bytearray(52)
        geo[8:40] = hashlib.sha256(geo).digest()
        checked(geo, 8)
        geo[40] ^= 1
        with self.assertRaises(ValueError):
            checked(geo, 8)


class SparseTests(unittest.TestCase):
    def test_holes_and_bounds(self):
        header = struct.pack('<I4H4I', SPARSE, 1, 0, 28, 12, 4096, 3, 3, 0)
        a = struct.pack('<HHII', RAW, 0, 1, 4108) + b'A' * 4096
        b = struct.pack('<HHII', FILL, 0, 1, 16) + b'code'
        c = struct.pack('<HHII', SKIP, 0, 1, 12)
        blob = header + a + b + c
        blocks = list(chunks(io.BytesIO(blob), 12288))
        self.assertEqual(blocks, [(b'A' * 4096, False),
                                  (b'code' * 1024, False), (bytes(4096), True)])
        for bad in (blob[:-1], blob + b'x', header + a + b + c[:8] + bytes(4)):
            with self.assertRaises(ValueError):
                list(chunks(io.BytesIO(bad), 12288))

    def test_invalid_metadata(self):
        with self.assertRaises(ValueError):
            lp_view(bytes(12288))
