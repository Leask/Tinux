"""Only synthetic summaries can cross the second RAM connection."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import socket
import sys
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import titan2_md_pid1 as pid  # noqa: E402
import titan2_md_result as output  # noqa: E402


TOKEN = b'9' * 32
FAILURE = 'TINUX_REJECT start line 279 errno 5'
RESULT = pid.ready.Result(
    'md_state ready ccif_request released ccif_wakes 0\n'
    'md_entry asleep md_sleep_ms 18200', 19700, 400, 100, True,
    ('apsrc', '26m1'), ())


# Synthetic tree in test_md_clock.py. Both D4 and D5 are active.
TREE = 'TINUX_UNIV_V1 000400088120824004748596 0'
D4 = 'TINUX_PLL univpll=univpll_d4 mmpll=off'


class ResultTest(unittest.TestCase):
    def test_duplex(self):
        good = pid.summary(RESULT)
        missing = good.replace('18200', 'unavailable')
        refusal = ('TINUX_REJECT SLEEP_20s line 69 errno 16\n'
                   'TINUX_PLL univpll=vote_remains mmpll=off')
        snapshot = (refusal.replace('vote_remains', 'univpll_d5')
                    + '\nTINUX_D5_V1 3 2 0')
        tree = refusal.partition('\n')[0] + '\n' + D4 + '\n' + TREE
        for text in (good, missing, FAILURE, refusal, snapshot, tree):
            a, b = socket.socketpair()
            with a, b, ThreadPoolExecutor(1) as pool:
                peer = pool.submit(output.publish, a.fileno(), TOKEN,
                                   text, time.monotonic() + 2)
                self.assertEqual(output.collect(b.fileno(), TOKEN), text)
                peer.result(3)

    def test_snapshot_binding(self):
        prefix = 'TINUX_REJECT SLEEP_20s line 69 errno 16\n'
        pair = 'TINUX_PLL univpll=univpll_d5 mmpll=off'
        sample = 'TINUX_D5_V1 3803 2802 0'
        frame = prefix + pair + '\n' + sample
        output.validate(frame)
        self.assertEqual(output.d5_names(sample), (
            ('univpll_d5', 'top_mminfra_sel', 'venc_sel', 'venc_ck',
             'ven1_larb'), ('top_mminfra_sel', 'venc_sel', 'ven1_larb'),
            False))
        self.assertEqual(output.d5_names('TINUX_D5_V1 1 0 1'),
                         (('univpll_d5',), (), True))
        for bad in ('3803 2802 0\n', '0 0 0', '1 0 0', '2 2 0', '1 3 0',
                    '01 1 0', '1 1 2', '1 1 1 private', '8000000001 1 0',
                    '3803 2802 0\n' + sample, '1 a 0', '1 1 0\x00'):
            with self.assertRaises(ValueError):
                output.validate(frame.replace('3803 2802 0', bad))
        for bad in (frame.replace('d5', 'd6'), frame.replace('16', '5'),
                    frame.replace('SLEEP_20s', 'start'), frame + '\nmore',
                    frame.replace('D5_V1', 'D5_V2'), frame.replace(sample, '')):
            with self.assertRaises(ValueError):
                output.validate(bad)

    def test_snapshot_order(self):
        detail = (output.DETAIL + 'mmpll; PLL_EN 0x3e8 -> 0x3e0, '
                  'RSTB 0x7 -> 0x7; kept on: univpll (univpll_d5 enabled)')
        rows = [('6,1,2,-;mtk-lpm ' + output.DEVICE + row).encode()
                for row in (detail, output.REFUSAL, output.ABORTED)]
        pair = 'TINUX_PLL univpll=univpll_d5 mmpll=off'
        marker = b'6,0,1,-;TINUX_D5_V1 3 2 0'
        self.assertEqual(output.pll_line([marker, *rows]),
                         pair + '\nTINUX_D5_V1 3 2 0')
        for records in (rows, [marker, marker, *rows], [*rows, marker],
                        [rows[0], marker, *rows[1:]], [marker + b'\xff', *rows],
                        [b'1' + marker, *rows], [marker + b' leaked', *rows]):
            self.assertEqual(output.pll_line(records), pair)
        other = [row.replace(b'd5', b'd6') for row in rows]
        self.assertEqual(output.pll_line([marker, *other]),
                         pair.replace('d5', 'd6'))

    def test_univ_paths(self):
        prefix = 'TINUX_REJECT SLEEP_20s line 69 errno 16\n' + D4 + '\n'
        output.validate(prefix + TREE)
        d4 = ('univpll', 'univpll_d4')
        d5 = ('univpll', 'univpll_d5')
        encoder = d5 + ('venc_sel',)
        self.assertEqual(output.univ_paths(TREE), ((
            (d4, False), (d5, False), (d4 + ('mmup_sel',), True),
            (encoder, True), (encoder + ('venc_ck',), False),
            (encoder + ('venc_ck', 'ven1_larb'), True)), False))
        self.assertEqual(output.univ_paths('TINUX_UNIV_V1 00040008 1'),
                         (((d4, False), (d5, False)), True))
        output.validate(prefix + 'TINUX_UNIV_V1 8004 0')
        output.validate(prefix + 'TINUX_UNIV_V1 0004' + '8100' * 31 + ' 0')
        for invalid in (
                '0004 0', '000481 1', '8004 2', '8004 0\n', '8004 0 raw',
                '8004 0\x00', '80048004 0', '80048108 0', '000481ff 0',
                '000481208120 0', '00048220 0', '000481208008 0',
                '00048020 0', '0004' + '8100' * 32 + ' 0'):
            with self.assertRaises(ValueError):
                output.validate(prefix + 'TINUX_UNIV_V1 ' + invalid)
        for invalid in ('univpll_d5', 'other_child', 'vote_remains'):
            with self.assertRaises(ValueError):
                output.validate(prefix.replace('univpll_d4', invalid) + TREE)

    def test_no_log_fields(self):
        good = pid.summary(RESULT)
        for invalid in (FAILURE + '\n', FAILURE.replace('start', 'APU'),
                        FAILURE.replace('279', '0'), good + '\nraw log',
                        good.replace('26m1', 'secret'),
                        good.replace('apsrc', '26m1'), good[:-1],
                        good.replace('400', '900000'), 'x' * 500):
            with self.assertRaises(ValueError):
                output.validate(invalid)

    def test_no_commands_or_stale_token(self):
        for p in (b'MDCHK\n', b'MDRAM\n', b'START\n', b'BACK!\n',
                  output.REQUEST + b'READ ' + b'0' * 32 + b'\n'):
            a, b = socket.socketpair()
            with a, b:
                b.sendall(p)
                b.shutdown(socket.SHUT_WR)
                with self.assertRaises(ValueError):
                    output.publish(a.fileno(), TOKEN, FAILURE,
                                   time.monotonic() + 1)
                a.shutdown(socket.SHUT_WR)
                self.assertNotIn(b'TINUX_', b.recv(512))

    def test_corrupt_host_reply(self):
        for data in (b'', b'\x00\x00', b'\xff\xff', b'\x00\x05log',
                     b'\x00\x03log', b'\x00\x01\xff'):
            a, b = socket.socketpair()
            with a, b:
                a.sendall(output.greeting(TOKEN) + data)
                a.shutdown(socket.SHUT_WR)
                with self.assertRaises(ValueError):
                    output.collect(b.fileno(), TOKEN)
                b.shutdown(socket.SHUT_WR)
                self.assertNotIn(b'ACK\n', a.recv(512))

    def test_no_usb_before_detach_or_opt_in(self):
        for detached, enabled in ((False, True), (True, False)):
            with (patch.object(Path, 'is_file', return_value=enabled),
                  patch.object(pid, 'return_result') as send,
                  patch.object(pid.time, 'sleep'),
                  patch.object(pid.LIB, 'reboot', side_effect=SystemExit),
                  redirect_stdout(StringIO()), self.assertRaises(SystemExit)):
                pid.finish(FAILURE, detached=detached)
            send.assert_not_called()

    def test_failed_return_never_extends_deadline(self):
        with (patch.object(Path, 'is_file', return_value=True),
              patch.object(pid.time, 'monotonic', side_effect=[0, 13]),
              patch.object(pid, 'return_result', side_effect=OSError('private')),
              patch.object(pid.time, 'sleep') as pause,
              patch.object(pid.LIB, 'reboot', side_effect=SystemExit) as off,
              redirect_stdout(StringIO()) as screen,
              self.assertRaises(SystemExit)):
            pid.finish(FAILURE, detached=True)
        pause.assert_called_once_with(47)
        off.assert_called_once_with(0x4321FEDC)
        self.assertNotIn('private', screen.getvalue())

    def test_reconnect_never_calls_control_path(self):
        with (patch.object(pid, 'only', side_effect=['none', 'device']),
              patch.object(pid.time, 'sleep'), patch.object(pid, 'usb') as usb,
              patch.object(pid, 'acm_port') as acm,
              patch.object(pid, 'kernel_health') as check,
              patch.object(Path, 'read_bytes', return_value=TOKEN),
              patch.object(output, 'publish') as send,
              redirect_stdout(StringIO())):
            until = time.monotonic() + 30
            pid.return_result(FAILURE, until)
            check.assert_called_once()
            acm.assert_called_once_with('Tinux MD Result')
            send.assert_called_once_with(acm.return_value.__enter__.return_value,
                                         TOKEN, FAILURE, until)
            usb.assert_not_called()


class PllTest(unittest.TestCase):
    @staticmethod
    def records(kept, off='mmpll'):
        prefix = '6,1,2,-;mtk-lpm ' + output.DEVICE
        detail = (output.DETAIL + off + '; PLL_EN 0x3ef -> 0x3e7, '
                  'RSTB 0x7 -> 0x6; kept on: ' + kept)
        return [(prefix + text + '\n').encode() for text in
                (detail, output.REFUSAL, output.ABORTED)]

    def test_univ_order(self):
        rows = self.records('univpll (univpll_d4 enabled)')
        marker = b'6,0,1,-;' + TREE.encode()
        self.assertEqual(output.pll_line([marker, *rows]), D4 + '\n' + TREE)
        for records in ([marker, marker, *rows], [*rows, marker],
                        [marker, b'6,1,1,-;TINUX_D5_V1 3 2 0', *rows],
                        [marker.replace(b'0004', b'0003'), *rows],
                        [marker + b' private', *rows], [marker + b'\xff', *rows]):
            self.assertEqual(output.pll_line(records), D4)

    def test_exact_clock_and_unknown_child(self):
        rows = self.records('univpll (usb20_192m_ck enabled)')
        rows.insert(1, b'4,2,2,-;ccci: unrelated\n')
        text = output.pll_line(rows)
        self.assertEqual(text, 'TINUX_PLL univpll=usb20_192m_ck mmpll=off')
        other = self.records('univpll (private_identifier enabled)')
        self.assertIn('univpll=other_child', output.pll_line(other))
        self.assertNotIn('private', output.pll_line(other))
        header = 'TINUX_REJECT SLEEP_20s line 69 errno 16\n'
        output.validate(header + text)
        for bad in (FAILURE + '\n' + text, header + text + ' extra',
                    header + text.replace('usb20_192m_ck', 'private'),
                    header + text.replace('usb20_192m_ck', 'off')):
            with self.assertRaises(ValueError):
                output.validate(bad)

    def test_external_voter_and_driver_error(self):
        for sentence, label in output.OTHER.items():
            rows = self.records(f'univpll ({sentence}), mmpll (error -2)',
                                off='none')
            self.assertEqual(output.pll_line(rows),
                             f'TINUX_PLL univpll={label} mmpll=driver_error')

    def test_missing_stale_or_ambiguous(self):
        rows = self.records('univpll (univpll_ck enabled)')
        for bad in (rows[1:], rows[:-1], rows[::-1], rows + rows,
                    self.records('mmpll (mmpll_ck enabled)'),
                    self.records('univpll (bogus)')):
            with self.assertRaises(ValueError):
                output.pll_line(bad)

    def test_capture_uses_only_new_records_and_preserves_errno(self):
        rows = self.records('univpll (univpll_d4 enabled)')
        for events, expected in ((rows + [BlockingIOError()], True),
                                 ([OSError('overrun')], False)):
            failure = OSError(16, 'private')
            with (patch.object(output.os, 'open', return_value=42),
                  patch.object(output.os, 'lseek') as seek,
                  patch.object(output.os, 'read', side_effect=events),
                  patch.object(output.os, 'close') as close,
                  self.assertRaises(OSError) as caught, output.watch_pll()):
                seek.assert_called_once_with(42, 0, output.os.SEEK_END)
                raise failure
            close.assert_called_once_with(42)
            self.assertIs(caught.exception, failure)
            self.assertEqual(hasattr(failure, 'pll'), expected)

    def test_refusal_keeps_the_pid1_line_and_errno(self):
        rows = self.records('univpll (univpll_d4 enabled)')
        target = Mock()
        target.open.side_effect = OSError(16, 'private')
        with (patch.object(pid, 'STAGE', 'SLEEP_20s'),
              patch.object(output.os, 'open', return_value=42),
              patch.object(output.os, 'lseek'),
              patch.object(output.os, 'read',
                           side_effect=rows + [BlockingIOError()]),
              patch.object(output.os, 'close')):
            try:
                with output.watch_pll():
                    pid.write(target, 'freeze')
            except OSError as error:
                report = pid.rejection(error)
            else:
                self.fail('missing suspend failure')
        output.validate(report)
        self.assertNotIn('private', report)
        self.assertIn('errno 16\nTINUX_PLL univpll=univpll_d4', report)

    def test_unavailable_kmsg_does_not_change_the_action(self):
        with (patch.object(output.os, 'open', side_effect=PermissionError),
              output.watch_pll()):
            reached = True
        self.assertTrue(reached)
