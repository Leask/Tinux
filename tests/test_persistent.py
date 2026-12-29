"""Offline tests for the synthetic persistence guest and boot evidence."""

import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
import persistent_qemu as lab  # noqa: E402


class LayoutTest(unittest.TestCase):
    def test_no_device_or_public_output(self):
        for path in (ROOT, ROOT / 'image', Path('bad,option')):
            with self.subTest(path=path), self.assertRaises(ValueError):
                lab.check_path(path)
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            with self.assertRaises(ValueError):
                lab.run(base, base, base, base / 'out', '0' * 64)
            self.assertFalse((base / 'out').exists())

    def test_commands(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            initrd = out / 'input'
            initrd.write_bytes(b'initrd')
            base = out / 'base'
            kernel = out / 'kernel'
            for phase in lab.STEPS:
                command = lab.command(kernel, initrd, base, out, phase)
                args = command[command.index('-append') + 1]
                self.assertEqual(command[command.index('-nic') + 1], 'none')
                drives = [command[i + 1] for i, value in enumerate(command)
                          if value == '-drive']
                expected = ('if=none,id=layout,format=raw,'
                            f'file={out}/layout.raw')
                self.assertEqual(drives[-1], expected)
                if phase in lab.BOOTS:
                    self.assertEqual(len(drives), 1)
                    self.assertNotIn('-initrd', command)
                    self.assertIn('rootflags=subvol=@ ', args)
                    self.assertNotIn('systemd.swap=0', args)
                    self.assertNotIn('fstab=no', args)
                else:
                    self.assertEqual(len(drives), 2)
                    self.assertIn(f'file={base},readonly=on', drives[0])
                    self.assertIn('rdinit=/lab-init', args)
                    guest = (out / f'{phase}.img').read_bytes()
                    self.assertIn(phase.encode(), guest)
            with self.assertRaises(ValueError):
                lab.command(kernel, initrd, base, out, '../unknown')

    def test_root_identity(self):
        for phase in lab.STEPS:
            marker = b'TINUX_LAYOUT_OK ' + phase.encode()
            active = None
            if phase in lab.BOOTS:
                active = 259 if phase in ('restored', 'final') else 256
                marker += f' root={active}'.encode()
            log = marker + b'\r\nreboot: Power down\r\n'
            self.assertEqual(lab.evidence(log, phase, 256, 259), active)
            for bad in (b'', marker, log + log, log + b'Kernel panic',
                        b'reboot: Power down\n' + marker,
                        log.replace(phase.encode(), b'wrong')):
                with self.subTest(phase=phase), self.assertRaises(ValueError):
                    lab.evidence(bad, phase, 256, 259)

    def test_missing_or_reversed_exchange(self):
        for phase, active in [('first', 5), ('before', 259),
                              ('restored', 256), ('final', 260)]:
            log = (f'TINUX_LAYOUT_OK {phase} root={active}\n'
                   'reboot: Power down\n').encode()
            with self.subTest(phase=phase), self.assertRaises(ValueError):
                lab.evidence(log, phase, 256, 259)

    def test_runner_stops_before_retirement_on_bad_boot(self):
        for failure in (False, True):
            with (self.subTest(failure=failure),
                  tempfile.TemporaryDirectory() as tmp):
                work = Path(tmp)
                base = work / 'base'
                base.write_bytes(b'synthetic')
                digest = hashlib.sha256(base.read_bytes()).hexdigest()
                phases = []

                def guest(command, *, stdout, **kwargs):
                    phase = Path(stdout.name).stem
                    phases.append(phase)
                    suffix = ''
                    if phase in lab.BOOTS:
                        active = 259 if phase in ('restored', 'final') else 256
                        if failure and phase == 'restored':
                            active = 256
                        suffix = f' root={active}'
                    msg = f'TINUX_LAYOUT_OK {phase}{suffix}\n'
                    msg += 'reboot: Power down\n'
                    stdout.write(msg.encode())

                args = (base, base, base, work / 'output', digest)
                with (patch.object(lab, 'SIZE', 65536),
                      patch.object(lab.subprocess, 'run', side_effect=guest),
                      patch('builtins.print')):
                    if failure:
                        with self.assertRaises(ValueError):
                            lab.run(*args)
                        self.assertEqual(phases[-1], 'restored')
                        self.assertNotIn('retire', phases)
                    else:
                        lab.run(*args)
                        self.assertEqual(tuple(phases), lab.STEPS)
                        with self.assertRaises(FileExistsError):
                            lab.run(*args)
