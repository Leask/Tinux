"""Host checks for the CCCI service boundary. All inputs are synthetic."""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))

import titan2_ready as ready  # noqa: E402
from test_md_sleep import snapshot  # noqa: E402


FSM = """state: lk-owned
exceptions while running: 0, terminal on exception: yes
sleep: 0 suspends with the modem up, 0 woken by CCIF0 (channels 0), wakeup enabled
sleep: 0 CCIF0 raised at resume without TF-A naming it; \
modem at the last suspend: awake; slept in the last AP sleep: \
unknown (0 ms); CCIF clock request released
start needs:
[ok]   module parameter power_ctrl=1
[ok]   MD power domain attached (mediatek,modem-power-domain in DT)
[ok]   topckgen regmap (mediatek,topckgen)
[ok]   CCIF reset (reg "infra", mediatek,ccif-reset-bit)
[ok]   CCISM_MCU shared memory from LK
[ok]   md-vmodem-supply (now 800000 uV, 800000 uV at start)
[ok]   md-vsram-supply (now 800000 uV, 800000 uV at start)
[ok]   md-vdigrf-supply (now 700000 uV, 700000 uV at start)
"""
ACTIVE = FSM.replace('lk-owned', 'ready') + """hs1 features: 0:0x1
runtime answer: 0:0x1
runtime data: 256 bytes
"""
RETURNED = ACTIVE.replace('0 suspends', '1 suspends')
QUEUES = """hif off
/dev/ccci_fs: open, rx 0 (queued 0, full 0) tx 0
/dev/ccci_rpc: open, rx 0 (queued 0, full 0) tx 0
"""
LIVE = QUEUES.replace('off', 'on').replace('rx 0', 'rx 1')
ENTRY = snapshot(0x1ef, 0x180, 'md(vcore,vrf18)',
                 'md(apsrc,ddren,emi,infra,26m,26m1)').replace('seq 3', 'seq 9')
WAKE = snapshot(0, 0, 'none', 'none').replace('seq 3', 'seq 9') + """
abort_reason 0
bl31_path suspend
timer_out 632814
slept_ms 19311
26m_off_ticks 0
vcore_off_ticks 0
deepest 0
"""


def fixture():
    board = Mock(checked=True)
    board.fsm.side_effect = [FSM, ACTIVE, RETURNED]
    board.queues.side_effect = [QUEUES, LIVE, LIVE]
    board.suspend_once.return_value = (ENTRY, WAKE, 9)
    return board


class ReadyTest(unittest.TestCase):
    def test_return_is_not_residency(self):
        board = fixture()
        result = ready.trial(board, Mock())
        self.assertEqual(result.slept_ms, 19311)
        self.assertFalse(result.deepest)
        self.assertEqual(result.entry_votes, ('vcore', 'vrf18'))
        self.assertEqual(result.wake_votes, ())
        self.assertIn('md_sleep_ms unavailable', result.modem)
        board.start_guarded.assert_called_once_with()
        board.suspend_once.assert_called_once_with()

    def test_separate_counters(self):
        board = fixture()
        wake = (WAKE.replace('deepest 0', 'deepest 1')
                .replace('26m_off_ticks 0', '26m_off_ticks 200')
                .replace('vcore_off_ticks 0', 'vcore_off_ticks 100'))
        board.suspend_once.return_value = (ENTRY, wake, 9)
        result = ready.trial(board, Mock())
        self.assertEqual((result.clock_ticks, result.core_ticks), (200, 100))
        self.assertTrue(result.deepest)

    def test_firmware_latch_is_independent(self):
        board = fixture()
        wake = WAKE.replace('deepest 0', 'deepest 1')
        board.suspend_once.return_value = (ENTRY, wake, 9)
        result = ready.trial(board, Mock())
        self.assertEqual((result.clock_ticks, result.core_ticks), (0, 0))
        self.assertTrue(result.deepest)

    def test_no_passive_start_or_replay(self):
        for text in (ACTIVE, FSM + 'state: starting\n',
                     FSM.replace('[ok]', '[MISS]'), FSM + 'busy: reading\n',
                     FSM.replace('terminal on exception: yes',
                                 'power off on exception: no'),
                     FSM.replace('MD power domain', 'other domain'),
                     FSM.replace('released', 'held')):
            board = fixture()
            board.fsm.side_effect = [text]
            with self.assertRaises(ValueError):
                ready.trial(board, Mock())
            board.start_guarded.assert_not_called()

    def test_required_ports(self):
        for text in (QUEUES + QUEUES, QUEUES.replace('off', 'on'),
                     QUEUES.replace('open', 'closed', 1),
                     QUEUES.replace('full 0', 'full 1'),
                     QUEUES.replace('rx 0', 'rx 1'),
                     QUEUES.replace('ccci_fs', 'ccci_rpc'),
                     QUEUES.replace('queued 0', 'queued 1')):
            board = fixture()
            board.queues.side_effect = [text]
            with self.assertRaises(ValueError):
                ready.trial(board, Mock())
            board.start_guarded.assert_not_called()

    def test_no_suspend_after_bad_handshake(self):
        for text in (FSM, ACTIVE + 'hs1 features:\n',
                     ACTIVE.replace('256 bytes', '2049 bytes'),
                     ACTIVE.replace('0:0x1', '64:0x1'),
                     ACTIVE.replace('0:0x1', '0:0x1 0:0x2'),
                     ACTIVE.replace('runtime answer:', 'unknown:'),
                     ACTIVE.replace('0 suspends', '1 suspends'),
                     ACTIVE.replace('released', 'held')):
            board = fixture()
            board.fsm.side_effect = [FSM, text]
            with self.assertRaises(ValueError):
                ready.trial(board, Mock())
            board.start_guarded.assert_called_once_with()
            board.suspend_once.assert_not_called()

    def test_no_stale_interval_or_private_output(self):
        for wake in (WAKE + WAKE, WAKE.replace('seq 9', 'seq 8'),
                     WAKE.replace('suspend', 'idle'),
                     WAKE.replace('0\nbl31', '1\nbl31'),
                     WAKE.replace('honours none', 'honours md(26m)'),
                     WAKE.replace('masked none', 'masked md(vcore)'),
                     WAKE.replace('19311', '19312'),
                     WAKE.replace('off_ticks 0', 'off_ticks 632815'),
                     WAKE.replace('deepest 0', 'deepest 2')):
            board = fixture()
            board.suspend_once.return_value = (ENTRY, wake + 'private\n', 9)
            with self.assertRaises(ValueError) as error:
                ready.trial(board, Mock())
            self.assertNotIn('private', str(error.exception))
            board.suspend_once.assert_called_once_with()

    def test_stop_on_lost_helper(self):
        for index in (0, 1, 2, 3, 4):
            pair = ready.Helpers(Mock(), Mock())
            pair.rpc.poll.return_value = None
            pair.fs.poll.side_effect = [None] * index + [1]
            board = fixture()
            with self.assertRaisesRegex(ValueError, 'helper exited'):
                ready.trial(board, pair)
            self.assertEqual(board.start_guarded.call_count, int(index > 0))
            self.assertEqual(board.suspend_once.call_count, int(index > 2))

    def test_single_start_on_error(self):
        board = fixture()
        board.start_guarded.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            ready.trial(board, Mock())
        board.start_guarded.assert_called_once_with()
        board.suspend_once.assert_not_called()

    def test_must_have_resumed_ready(self):
        for text in (ACTIVE, FSM, RETURNED.replace('ready', 'failed'),
                     RETURNED.replace('0, terminal', '1, terminal')):
            board = fixture()
            board.fsm.side_effect = [FSM, ACTIVE, text]
            with self.assertRaises(ValueError):
                ready.trial(board, Mock())
            board.suspend_once.assert_called_once_with()

    def test_diskless_receipt_order_and_faults(self):
        from ready_boot import EXPECTED, verify
        valid = '\n'.join(EXPECTED)
        verify(valid)
        for log in (valid + '\nTINUX_VM_REJECT', valid + '\nWARNING: bad',
                    valid + '\n' + valid, '\n'.join(reversed(EXPECTED)),
                    '\n'.join(EXPECTED[1:])):
            with self.assertRaises(RuntimeError):
                verify(log)

    def test_donor_mismatch_is_rejected(self):
        from tempfile import TemporaryDirectory
        from titan2_modem_tree import donor
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'wrong.dtsi'
            output = root / 'result.dtb'
            source.write_text('/dts-v1/;\n')
            with self.assertRaisesRegex(ValueError, 'modem include'):
                donor(root / 'missing.dtb', source, output)
            self.assertFalse(output.exists())
