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
            subprocess.run(['cc', '-I', ROOT / 'tests', '-std=c11', '-Wall', '-Wextra', '-Werror',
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
                     b'TINUX_RAM_BATTERY_OK', b'step=ufs-idle',
                     b'step=window\n', b'TINUX_WINDOW_BEGIN',
                     b'echo "$mode" > "$md/tinux_window"',
                     b'step=ufs-readback', b'step=alarm', b'echo freeze',
                     b'step=wake', b'TINUX_RAM_SUSPEND_RETURN',
                     b'. /tinux-retention', b'step=done')
            positions = [script.index(step) for step in steps]
            self.assertEqual(sorted(positions), positions)
            for item in (b'open_target', b'target-open', b'cryptsetup open',
                         b'swapon', b'switch_root', b'/dev/ccci', b'@MODE@',
                         b'@LPM@'):
                self.assertNotIn(item, script)
        with self.assertRaises(ValueError):
            add_entry(base, 'start')
        with self.assertRaises(ValueError):
            add_entry(base.replace(b'DEFAULT debian', b'DEFAULT ram'), 'off')
        with self.assertRaises(ValueError):
            program('off', retention + retention)

    def test_shutdown_only_in_simulation(self):
        from ram_window import make_tree

        with tempfile.TemporaryDirectory() as directory:
            for mode in ('off', 'start', ''):
                with self.subTest(mode=mode):
                    out = Path(directory) / 'ram.dtb'
                    with self.assertRaisesRegex(ValueError, 'UFS guard'):
                        make_tree(out.with_name('missing.dtb'), out, mode)
                    self.assertFalse(out.exists())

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


class LowPowerReportTest(unittest.TestCase):
    ENTRY = 'seq 7\nrequests md(26m,vcore) conn(emi)\nsw_requests none\n'
    WAKE = (
        'seq 7\nsources EINT_EVENT_B\nrequests md(emi)\nabort_reason 0\n'
        'timer_out 655359\nslept_ms 19999\n26m_off_ticks 327680\n'
        'vcore_off_ticks 0\ndeepest 0\nbl31_path suspend\n'
    )

    def report(self, entry=ENTRY, wake=WAKE, seq=None):
        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(directory) / name for name in ('entry', 'wake')]
            paths[0].write_text(entry)
            paths[1].write_text(wake)
            args = ['sh', TOOLS / 'titan2_lpm.sh', *paths]
            if seq is not None:
                args.append(str(seq))
            return subprocess.run(args, capture_output=True, text=True,
                                  timeout=5)

    def test_pair(self):
        run = self.report(seq=7)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('entry_requests md(26m,vcore) conn(emi)\n', run.stdout)
        self.assertIn('wake_requests md(emi)\n', run.stdout)
        self.assertIn('26m_off_ticks 327680 (50.00%)', run.stdout)
        self.assertIn('vcore_off_ticks 0 (0.00%)', run.stdout)
        self.assertIn('deepest 0', run.stdout)

    def test_reject_stale_or_incomplete_pair(self):
        self.assertNotEqual(self.report(seq=1).returncode, 0)
        for entry in ('', self.ENTRY.replace('seq 7', 'seq 6'),
                      self.ENTRY + 'requests none\n',
                      self.ENTRY.replace('sw_requests none', 'sw_requests')):
            self.assertNotEqual(self.report(entry=entry).returncode, 0)

    def test_reject_bad_measurements(self):
        for line, invalid in (
            ('timer_out 655359', 'timer_out 0'),
            ('timer_out 655359', 'timer_out 4294967296'),
            ('26m_off_ticks 327680', '26m_off_ticks 655360'),
            ('slept_ms 19999', 'slept_ms 20000'),
            ('deepest 0', 'deepest 2'),
            ('deepest 0', 'deepest 0\ndeepest 1'),
            ('deepest 0', 'deepest 00'),
            ('vcore_off_ticks 0', 'vcore_off_ticks 1+2'),
            ('abort_reason 0', 'abort_reason 1'),
            ('bl31_path suspend', 'bl31_path idle'),
            ('bl31_path suspend', 'bl31_path unknown'),
            ('sources EINT_EVENT_B', ''),
        ):
            with self.subTest(invalid=invalid):
                run = self.report(wake=self.WAKE.replace(line, invalid))
                self.assertNotEqual(run.returncode, 0)


if __name__ == '__main__':
    unittest.main()
