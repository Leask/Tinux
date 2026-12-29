"""Offline contracts for the private dual-kernel preflight."""

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
from menu_policy import patch  # noqa: E402
from preflight_menu import BOARD, VIRT, menu, profile  # noqa: E402
from rescue_qemu import sample, save  # noqa: E402


class Preflight(unittest.TestCase):
    def test_entries(self):
        self.assertNotEqual(BOARD, VIRT)
        for virtual in (False, True):
            content = menu(virtual)
            header, disk, rescue = content.split(b'\nLABEL ')
            self.assertIn(b'UFS off\n', header)
            self.assertIn(b'DEFAULT debian\n', header)
            self.assertTrue(header.endswith(
                b'TIMEOUT 0' if virtual else b'TIMEOUT 200'))
            self.assertTrue(disk.startswith(b'debian\n'))
            self.assertIn(b'rdinit=/tinux-preflight noresume', disk)
            self.assertNotIn(b'tinux.rescue', disk)
            self.assertTrue(rescue.startswith(b'rescue\n'))
            self.assertIn(b'rdinit=/tinux-init tinux.rescue=1', rescue)
            self.assertIn(b'systemd.swap=0 fstab=no', rescue)
            for name, entry in ((b'debian', disk), (b'rescue', rescue)):
                self.assertIn(b'LINUX /' + name + b'/Image.gz\n', entry)
                self.assertIn(b'INITRD /linux/initramfs\n', entry)
                self.assertIn(b'tinux.ufs=pci' if virtual else
                              b'tinux.ufs=board', entry)
            for forbidden in (b'ANDROID', b'part:', b'root=', b'install',
                              b'tinux.lab', b'tinux-boot'):
                self.assertNotIn(forbidden, content)

    def test_loader_source_mismatch(self):
        with self.assertRaisesRegex(ValueError, 'unexpected loader'):
            patch(b'counting = n_items > 3 && timeout_us;')

    def test_manifest_ranges_and_second_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            parts = sample()
            save(folder, parts)
            files = profile(folder, 'a' * 64)
            self.assertEqual(files['tinux-disk-config'], b'a' * 64 + b' 75\n')
            rows = [line.split() for line in files['tinux-gpt'].splitlines()]
            self.assertEqual(len(rows), 5)
            self.assertEqual({(int(a), int(b)) for a, b, _ in rows},
                             {(lba, len(data) // 4096)
                              for lba, data in parts.values()})
            path = folder / 'secondary-header.2.img'
            path.write_bytes(bytes(4096))
            with self.assertRaisesRegex(ValueError, 'fragment mismatch'):
                profile(folder, 'a' * 64)

    def test_missing_userdata(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            parts = sample()
            for name in ('primary-table', 'secondary-table'):
                i = 74 * 128 + 56
                parts[name][1][i:i + 16] = 'USERDATA'.encode('utf-16le')
            save(folder, parts)
            with self.assertRaisesRegex(ValueError, 'missing userdata'):
                profile(folder, 'a' * 64)
