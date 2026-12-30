"""On the host, fault-inject the actual lab C bodies with synthetic devices."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tools'


sys.path[:0] = [str(TOOLS), str(ROOT / 'tests')]


class WindowTest(unittest.TestCase):
    def test_faults(self):
        harness = Path(__file__).with_name('ram_window.c').read_text()
        host = (TOOLS / 'ufs_window.c').read_text()
        md = (TOOLS / 'ccci_window.c').read_text()
        host = host[host.index('static bool tinux_idle('):
                    host.rindex('int tinux_ufs_idle_window(')]
        md = md[md.index('static bool tinux_attempted;'):
                md.index('static DEVICE_ATTR_ADMIN_RW(')]
        code = harness.replace('/* TINUX_HOST_BODY */', host)
        code = code.replace('/* TINUX_MODEM_BODY */', md)
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'test'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-x', 'c', '-o', binary,
                            '-'], input=code.encode(), check=True)
            subprocess.run([binary], check=True, timeout=5)

    def test_isolation(self):
        from ram_window import add_entry, program
        from titan2_gpu import installed_menu

        base = installed_menu()
        retention = (TOOLS / 'ufs_retention.sh').read_bytes()
        for mode in ('guard', 'off'):
            entries = add_entry(base, mode)
            self.assertEqual(entries.count(b'\nLABEL '), 3)
            self.assertTrue(entries.startswith(
                base.replace(b'TIMEOUT 30\n', b'TIMEOUT 0\n')))
            self.assertIn(b'DEFAULT debian\n', entries)
            self.assertEqual(entries.count(b'rdinit=/tinux-ram-test '), 1)
            script = program(mode, retention)
            subprocess.run(['sh', '-n'], input=script, check=True)
            self.assertIn(b'1c001000.syscon:low-power-manager/lpm\n', script)
            self.assertIn(b'\nmode=' + mode.encode() + b'\n', script)
            steps = (b'/tinux-window lock', b'cryptsetup isLuks',
                     b'step=ufs-idle', b'step=window\n',
                     b'echo "$mode" > "$md/tinux_window"',
                     b'step=ufs-readback', b'step=alarm', b'echo freeze',
                     b'step=wake', b'. /tinux-retention', b'step=done')
            positions = [script.index(step) for step in steps]
            self.assertEqual(sorted(positions), positions)
            for item in (b'open_target', b'target-open', b'cryptsetup open',
                         b'swapon', b'switch_root', b'/dev/ccci', b'@MODE@'):
                self.assertNotIn(item, script)
        with self.assertRaises(ValueError):
            add_entry(base, 'start')
        with self.assertRaises(ValueError):
            add_entry(base.replace(b'DEFAULT debian', b'DEFAULT ram'), 'off')
        with self.assertRaises(ValueError):
            program('off', retention + retention)

    def test_reject_unpinned(self):
        from titan2_md_lab import PINS, apply

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in PINS:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('unreviewed')
            with self.assertRaises(ValueError):
                apply(root)
            for name in PINS:
                self.assertEqual((root / name).read_text(), 'unreviewed')

    def test_ram_fixtures(self):
        from ram_window_qemu import CASES, fixture

        for phase in CASES:
            script = fixture(phase)
            self.assertIn(b'test -f /tinux-virtual', script)
            self.assertNotIn(b'echo freeze', script)
            self.assertNotIn(b'open_target', script)
            subprocess.run(['sh', '-n'], input=script, check=True)


if __name__ == '__main__':
    unittest.main()
