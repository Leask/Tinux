"""Regression checks for the read-only UFS idle comparison."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from boot_ram import newc  # noqa: E402
from test_ready import ENTRY, FSM, WAKE  # noqa: E402
from test_ufs import fragments  # noqa: E402
import titan2_md_link as link  # noqa: E402
import titan2_md_menu as menu  # noqa: E402
import titan2_md_result as output  # noqa: E402
from titan2_gpu import installed_menu  # noqa: E402
import titan2_ufs_control as trial  # noqa: E402
from titan2_ufs_initrd import profiles  # noqa: E402

IDLE = WAKE.replace('bl31_path suspend', 'bl31_path idle')
PASSIVE = FSM.replace('terminal on exception: yes', 'power off on exception: no')
TOKEN = b'a' * 32


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.gpt = ''.join(
            f'{lba} {len(piece) // 4096} {sha256(piece).hexdigest()}\n'
            for lba, piece in fragments().values())

    def test_exact_ranges(self):
        self.assertEqual(len(trial.ranges(self.gpt, 4096)), 5)
        start, rest = self.gpt.split('\n', 1)
        for bad in (rest, self.gpt + start, self.gpt.replace('0 1 ', '8 1 '),
                    self.gpt.replace('2 3 ', '2 4 '), start + 'x\n' + rest):
            with self.assertRaises(ValueError):
                trial.ranges(bad, 4096)
        for capacity in (0, 4097, 8192):
            with self.assertRaises(ValueError):
                trial.ranges(self.gpt, capacity)

    def test_only_two_profiles(self):
        layout = b'board 4096\n' + b'8 16\n' * 77
        first = newc({'tinux-layout': layout, 'other': b'unrelated'})
        second = newc({'tinux-gpt': self.gpt.encode()})
        self.assertEqual(profiles(first + second), (layout, self.gpt.encode()))
        for bad in (first, second, first + second * 2,
                    first.replace(b'board', b'other') + second):
            with self.assertRaises(ValueError):
                profiles(bad)

    def test_missing_refclk_ack(self):
        for bad in (b'missing ack of refclk req', b'I/O error, dev sdc'):
            with (patch.object(output, 'read_new', return_value=[b'3,1;' + bad]),
                  self.assertRaises(ValueError)):
                trial.check_log(7)

    def test_power_transitions(self):
        with (patch.object(trial.time, 'sleep'),
              patch.object(trial, 'read') as state):
            state.side_effect = ['auto', 'active', 'suspending', 'suspended']
            trial.suspended()
            for seq in (['on'], ['auto', 'error'], ['auto'] + ['active'] * 100):
                state.side_effect = seq
                with self.assertRaises(ValueError):
                    trial.suspended()
            state.side_effect = ['suspended']
            with self.assertRaises(ValueError):
                trial.active()

    def test_large_offset_and_short_read(self):
        last = (1 << 27) - 1
        rows = trial.ranges(self.gpt.replace('504 3 ', f'{last - 7} 3 ')
                            .replace('511 1 ', f'{last} 1 '), (last + 1) * 8)
        offsets = []
        data = {k: v for k, v in fragments().values()}

        def read(fd, vec, offset):
            page, = vec
            self.assertEqual(fd, 55)
            offsets.append(offset)
            key = {last: 511, last - 7: 504}.get(offset // 4096, offset // 4096)
            page[:] = data[key]
            return len(page)

        with (patch.object(os, 'open', return_value=55) as opened,
              patch.object(os, 'close') as closed,
              patch.object(os, 'O_DIRECT', 0x4000, create=True),
              patch.object(os, 'preadv', side_effect=read, create=True) as io):
            trial.direct('device', rows, lambda: None)
            self.assertIn(last * 4096, offsets)
            opened.assert_called_once_with('device', os.O_RDONLY | os.O_DIRECT
                                           | os.O_NOFOLLOW)
            io.side_effect = None
            io.return_value = 0
            with self.assertRaises(ValueError):
                trial.direct('device', rows, self.fail)
            self.assertEqual(closed.call_count, 2)

    def test_gate_before_and_after(self):
        lab = trial.lab
        with (patch.object(trial, 'step'), patch.object(trial, 'check_log'),
              patch.object(trial, 'read', return_value='suspended'),
              patch.object(trial, 'suspended'), patch.object(lab, 'battery'),
              patch.object(lab, 'parameters'), patch.object(lab, 'unused'),
              patch.object(lab.Trial, 'fsm', return_value=PASSIVE),
              patch.object(lab, 'measured_freeze') as freeze,
              patch.object(trial, 'readback') as proof,
              patch.object(lab, 'active_trial') as active):
            proof.side_effect = ValueError
            with self.assertRaises(ValueError):
                trial.trial(None, {}, 0)
            freeze.assert_not_called()
            proof.reset_mock()
            proof.side_effect = None
            freeze.side_effect = OSError(16, 'refused')
            with self.assertRaises(OSError):
                trial.trial(None, {}, 0)
            self.assertEqual(proof.call_count, 2)
            freeze.assert_called_once_with(True)
            freeze.side_effect = None
            freeze.return_value = ENTRY, IDLE, 9
            proof.side_effect = [None, ValueError]
            with self.assertRaises(ValueError):
                trial.trial(None, {}, 0)
            proof.side_effect = None
            text = trial.trial(None, {}, 0)
            active.assert_not_called()
            freeze.return_value = ENTRY, WAKE, 9
            with self.assertRaises(ValueError):
                trial.trial(None, {}, 0)
        output.validate(text)
        self.assertTrue(text.endswith('TINUX_RAM_OK ufs_idle'))
        for old, new in [('80', '79'), ('5/5', '4/5'), ('idle', 'suspend'),
                         ('lk-owned', 'ready'), ('00 00', '11 00'),
                         ('ufs_idle', 'passive')]:
            with self.assertRaises(ValueError):
                output.validate(text.replace(old, new))

    def test_no_modem_command(self):
        checks = dict.fromkeys(link.STAGES, self.fail)
        for action in (b'LKRTC\n', b'PMCHK\n', b'START\n', b'LATCH\n'):
            a, b = socket.socketpair()
            with a, b, self.assertRaises(ValueError):
                b.sendall(action)
                link.ufs_device(a.fileno(), TOKEN, checks, self.fail)

    def test_profile_handshake(self):
        checks = []
        tasks = {key: lambda k=key: checks.append(k) for key in link.STAGES}
        a, b = socket.socketpair()
        history = []
        with ThreadPoolExecutor(1) as worker, a, b:
            future = worker.submit(link.ufs_device, a.fileno(), TOKEN, tasks,
                                   lambda: b'?' * 11)
            link.ufs_host(b.fileno(), TOKEN, history.append)
            self.assertIsNone(future.result(timeout=3))
        self.assertEqual(checks, list(link.STAGES))
        self.assertEqual(history, [b'?' * 11])

    def test_only_matching_profile_can_request_suspend(self):
        arg = 'tinux.ufs_suspend=1'
        self.assertTrue(trial.profile(b'suspend', 'noresume ' + arg))
        self.assertFalse(trial.profile(b'idle', 'noresume'))
        for mode, cmd in ((b'idle', arg), (b'', ''), (b'other', arg),
                          (b'suspend', ''), (b'suspend', arg + ' ' + arg),
                          (b'suspend', 'tinux.ufs_suspend=0')):
            with self.assertRaises(ValueError):
                trial.profile(mode, cmd)
        base = installed_menu()
        menu_bytes = menu.config(base, ufs_suspend=True)
        self.assertEqual(menu_bytes.count(b'RAM UFS suspend\n'), 1)
        self.assertEqual(menu_bytes.count(arg.encode()), 1)
        self.assertNotIn(b'RAM MD ready', menu_bytes)
        with self.assertRaises(ValueError):
            menu.config(base, ufs_suspend=True, ufs_idle=True)
        with self.assertRaises(ValueError):
            menu.config(base, ufs_suspend=1)

    def test_default_suspend_source_and_actual_path(self):
        lab = trial.lab
        knob = lab.md.PARAMS / 'suspend_src_all'

        def state(key):
            return {knob: 'Y', trial.STATUS: 'suspended'}[key]

        with (patch.object(trial, 'step'), patch.object(trial, 'check_log'),
              patch.object(trial, 'suspended'), patch.object(lab, 'battery'),
              patch.object(lab, 'parameters'), patch.object(lab, 'unused'),
              patch.object(lab.Trial, 'fsm', return_value=PASSIVE),
              patch.object(lab, 'measured_freeze') as freeze,
              patch.object(trial, 'read', return_value='suspended') as read,
              patch.object(trial, 'readback') as proof,
              patch.object(lab, 'write') as write):
            with self.assertRaises(ValueError):
                trial.trial(None, {}, 0, suspend=True)
            freeze.assert_not_called()
            read.side_effect = state
            freeze.return_value = ENTRY, WAKE, 9
            proof.reset_mock()
            text = trial.trial(None, {}, 0, suspend=True)
            self.assertEqual(proof.call_count, 2)
            freeze.assert_called_once_with(False)
            freeze.return_value = ENTRY, IDLE, 9
            with self.assertRaises(ValueError):
                trial.trial(None, {}, 0, suspend=True)
            freeze.side_effect = OSError(16, 'busy')
            proof.reset_mock()
            with self.assertRaises(OSError):
                trial.trial(None, {}, 0, suspend=True)
            self.assertEqual(proof.call_count, 2)
            write.assert_not_called()
        output.validate(text)
        self.assertTrue(output.UFS_SUSPEND.fullmatch(text))
        for old, new in [('5/5', '0/5'), ('path suspend', 'path idle'),
                         ('ufs_suspend', 'ufs_idle'), ('lk-owned', 'ready'),
                         ('00 00', '00 11')]:
            with self.assertRaises(ValueError):
                output.validate(text.replace(old, new))

    def test_usb_paths_are_disjoint(self):
        for suspend, bad in [(False, b'UFSSP\n'), (True, b'UFSID\n'),
                             (True, b'LKRTC\n'), (True, b'START\n')]:
            a, b = socket.socketpair()
            with a, b, self.assertRaises(ValueError):
                b.sendall(bad)
                link.ufs_device(a.fileno(), TOKEN, {}, self.fail,
                                suspend=suspend)
        with self.assertRaises(ValueError):
            link.ufs_greeting(1)

    def test_ufs_diagnostics_never_arm_sleep(self):
        for diagnose in (True, False):
            calls = []
            tasks = {key: lambda k=key: calls.append(k) for key in link.STAGES}
            history = self.fail if diagnose else lambda: b'0' * 11
            probe = (lambda: b'0102') if diagnose else self.fail
            a, b = socket.socketpair()
            with ThreadPoolExecutor(1) as worker, a, b:
                future = worker.submit(link.ufs_device, a.fileno(), TOKEN,
                                       tasks, history, suspend=True, latch=probe)
                if diagnose:
                    self.assertEqual(link.ufs_latch_host(b.fileno(), TOKEN),
                                     (1, 2))
                    self.assertIs(future.result(timeout=3), False)
                    self.assertEqual(calls, [b'APU', b'HEALTH'])
                else:
                    link.ufs_host(b.fileno(), TOKEN, lambda row: None,
                                  suspend=True)
                    self.assertIsNone(future.result(timeout=3))
                    self.assertEqual(calls, list(link.STAGES))

    def test_explicit_menu(self):
        base = installed_menu()
        normal = menu.config(base)
        ufs = menu.config(base, ufs_idle=True)
        self.assertEqual(ufs.partition(b'LABEL md\n')[0],
                         normal.partition(b'LABEL md\n')[0])
        self.assertIn(b'RAM UFS idle\n', ufs)
        self.assertNotIn(b'RAM MD ready', ufs)
        self.assertEqual(ufs.split(b'LABEL md\n')[1].count(b'tinux.ufs=board'), 1)
        with self.assertRaises(ValueError):
            menu.config(base, ufs_idle=1)


if __name__ == '__main__':
    unittest.main()
