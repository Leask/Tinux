"""Synthetic Serlk CCCI FSM snapshots. No device input or suspend."""

from dataclasses import replace
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import titan2_md_sleep as md  # noqa: E402

READY = """state: ready
exceptions while running: 0, power off on exception: yes
sleep: 5 suspends with the modem up, 2 woken by CCIF0 (channels 0), last resume channels 0, wakeup enabled
sleep: 1 CCIF0 raised at resume without TF-A naming it; \
modem at the last suspend: awake; slept in the last AP sleep: \
yes (16789 ms); CCIF clock request released
last wake-up packet: private
"""


def snapshot(requests, mask, active, ignored):
    def registers(bits):
        values = [0] * 13
        values[9] = (bits & 255) << 24
        values[10] = bits >> 8
        return ' '.join(f'0x{value:08x}' for value in values)

    return (f'seq 3\nreq_sta {registers(requests)}\n'
            f'src_mask {registers(mask)}\n'
            f'spm_honours {active}\nspm_masked {ignored}\n')


ENTRY = (snapshot(0x1ef, 0x180, 'md(vcore,vrf18)',
                  'md(apsrc,ddren,emi,infra,26m,26m1)')
         + 'requests md(apsrc,ddren,emi,infra,26m,26m1,vcore,vrf18)\n'
         + 'sw_requests none\n'
         + 'vcore sw=1 fw=1 forced=0 check=0x7 block=0x1 cg0\n'
         + 'bus26m sw=1 fw=1 forced=0 check=0x0 block=0x0 -\n'
         + 'syspll sw=1 fw=1 forced=0 check=0x0 block=0x0 -\n')
WAKE = (snapshot(0x20, 0x1ff, 'md(26m)', 'none')
        + 'timer_out 655360\nslept_ms 20000\nabort_reason 0\n'
        + '26m_off_ticks 327680\nvcore_off_ticks 0\ndeepest 0\n'
        + 'bl31_path suspend\nsources EINT_EVENT_B\nrequests md(26m)\n'
        + 'rc_vcore entered 0 residency_ms 0\n'
        + 'rc_bus26m entered 1 residency_ms 10000\n'
        + 'rc_syspll entered 0 residency_ms 0\n')
STAT = 'mcusys 2 16.301\n26m 1 1.092\nvcore 0 0.000\n'


class ProfileTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for target in ('CPUS', 'PARAMS'):
            context = patch.object(md, target, self.root)
            context.start()
            self.addCleanup(context.stop)
        for key, value in md.DEFAULTS.items():
            (self.root / key).write_text(value + '\n')
        (self.root / 'online').write_text('0-7\n')
        for cpu in range(8):
            path = self.root / f'cpu{cpu}/cpuidle/state2/s2idle'
            path.mkdir(parents=True)
            (path / 'usage').write_text('5\n')
            (path / 'time').write_text('1234\n')

    def test_differences(self):
        self.assertFalse(md.differences())
        (self.root / 'sleep_pll_abort').write_text('N\n')
        (self.root / 'sleep_gate_exclude').write_text('private\n')
        self.assertEqual(md.differences(),
                         ['sleep_gate_exclude', 'sleep_pll_abort'])
        with patch.object(md, 'counts', return_value=(0, 0, 0)), \
                self.assertRaisesRegex(ValueError, 'settings differ'):
            md.observe(profile=True)

    def test_each_cpu(self):
        before = md.cpu_sample()
        self.assertEqual(len(before), 8)
        path = self.root / 'cpu3/cpuidle/state2/s2idle'
        (path / 'time').write_text('1001234')
        (path / 'usage').write_text('7')
        report = md.cpu_deltas(before, md.cpu_sample())
        self.assertIn('cpu3 state2 entries 2 time_us 1000000', report)
        self.assertIn('cpu0 state2 entries 0 time_us 0', report)

    def test_incomplete(self):
        path = self.root / 'cpu2/cpuidle/state2/s2idle'
        (path / 'usage').write_text('-1')
        with self.assertRaises(ValueError):
            md.cpu_sample()
        (path / 'usage').write_text('5')
        path.rename(path.with_name('off'))
        with self.assertRaisesRegex(ValueError, 'missing s2idle'):
            md.cpu_sample()
        (self.root / 'online').write_text('0-6')
        with self.assertRaisesRegex(ValueError, 'topology'):
            md.cpu_sample()

    def test_inconsistent(self):
        before = md.cpu_sample()
        for invalid in ((4, 1234), (6, 0), (5, 3333), None):
            after = dict(before)
            if invalid:
                after[2, 2] = invalid
            else:
                del after[2, 2]
            with self.assertRaises(ValueError):
                md.cpu_deltas(before, after)

    def test_profile_pair(self):
        for changed in ([], ['sleep_pll_force']):
            end = (3, 0, 3)
            with patch.object(md, 'counts', side_effect=[
                    (2, 0, 2), (2, 0, 2), end, end, end]), \
                    patch.object(md, 'differences', side_effect=[[], changed]), \
                    patch.object(md, 'LPM') as lpm, \
                    patch.object(md, 'FSM') as fsm, \
                    patch.object(md.subprocess, 'run') as reader:
                lpm.__truediv__.return_value.read_text.side_effect = [
                    STAT, ENTRY, WAKE, STAT]
                fsm.read_text.side_effect = [READY, READY.replace(
                    '5 suspends', '6 suspends')]
                reader.return_value.stdout = 'seq 3 bl31_path suspend\n'
                if changed:
                    with self.assertRaisesRegex(ValueError, 'settings changed'):
                        md.observe(profile=True)
                else:
                    result = md.observe(profile=True)
                    self.assertIn('cpu7 state2 entries 0 time_us 0', result)
                    self.assertIn('matched_at_both_samples', result)
                    self.assertNotIn('private', result)


class ResumeCounterTest(unittest.TestCase):
    start = (2, 0, 2)
    pending = (2, 0, 3)
    end = (3, 0, 3)

    def test_delayed_success(self):
        samples = [self.start, self.pending, self.pending, self.end, self.end]
        with patch.object(md, 'counts', side_effect=samples), \
                patch.object(md.time, 'sleep') as delay:
            self.assertEqual(md.wait_for_resume(self.start), self.end)
        self.assertEqual([call.args[0] for call in delay.call_args_list],
                         [1, 0.05, 0.05])

    def test_timeout(self):
        for value, message, times in (
                (self.start, 'no new sleep', [0, 59, 60]),
                (self.pending, 'unsettled', [0, 10, 11.95, 12])):
            with patch.object(md, 'counts', return_value=value), \
                    patch.object(md.time, 'monotonic', side_effect=times), \
                    patch.object(md.time, 'sleep') as delay, \
                    self.assertRaisesRegex(ValueError, message):
                md.wait_for_resume(self.start)
            delay.assert_called_once()

    def test_never_wait_out_a_failure(self):
        for bad in [(2, 1, 3), (3, 0, 4), (3, 0, 2), (1, 0, 1)]:
            for prefix in ([], [self.pending], [self.end]):
                with patch.object(md, 'counts', side_effect=prefix + [bad]), \
                        patch.object(md.time, 'sleep'), \
                        self.assertRaisesRegex(ValueError, 'interrupted'):
                    md.wait_for_resume(self.start)
        with patch.object(md, 'counts', side_effect=[self.pending, self.start]), \
                patch.object(md.time, 'sleep'), self.assertRaises(ValueError):
            md.wait_for_resume(self.start)

    def test_fixed_failure_stage(self):
        with patch.object(md, 'counts', side_effect=OSError('private')), \
                self.assertRaises(md.Incomplete) as error:
            md.observe()
        self.assertEqual(str(error.exception), 'baseline counters')


class LastPlatformTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        context = patch.object(md, 'LPM', self.root)
        context.start()
        self.addCleanup(context.stop)
        (self.root / 'last_entry').write_text(ENTRY)
        (self.root / 'last_wake').write_text(WAKE)

    def test_platform_only(self):
        # Reproduce the timer relationship without a saved handset dump.
        wake = WAKE.replace('timer_out 655360', 'timer_out 589239')
        wake = wake.replace('slept_ms 20000', 'slept_ms 17982')
        wake = wake.replace('26m_off_ticks 327680', '26m_off_ticks 0')
        wake = wake.replace(
            'entered 1 residency_ms 10000', 'entered 0 residency_ms 0')
        (self.root / 'last_wake').write_text(wake)
        with patch.object(md, 'counts', return_value=(3, 0, 3)):
            result = md.last_platform(3)
        self.assertTrue(result.startswith('platform_only no_interval_deltas\n'))
        self.assertIn('timer_out 589239 slept_ms 17982', result)
        self.assertIn('26m_off_ticks 0 (0.00%)', result)
        self.assertIn('entry_spm_honours md(vcore,vrf18)', result)
        for field in ['md_state', 'count_delta', 'cpu0', 'req_sta', 'src_mask']:
            self.assertNotIn(field, result)

    def test_current_sequence_only(self):
        with patch.object(md, 'counts', return_value=(3, 0, 3)):
            for seq in [-1, 0, 2, 4]:
                with self.assertRaisesRegex(md.Incomplete, '^last sequence$'):
                    md.last_platform(seq)
        for end in [(4, 0, 4), (3, 1, 3), (4, 0, 3)]:
            with patch.object(md, 'counts', side_effect=[(3, 0, 3), end]), \
                    self.assertRaisesRegex(md.Incomplete, 'sequence changed'):
                md.last_platform(3)

    def test_invalid_record(self):
        for bad in (WAKE.replace('seq 3', 'seq 2'), WAKE + 'seq 3\n',
                    WAKE.replace('abort_reason 0', 'abort_reason 1'),
                    WAKE.replace('path suspend', 'path idle'),
                    WAKE.replace('slept_ms 20000', 'slept_ms 20001')):
            (self.root / 'last_wake').write_text(bad)
            with patch.object(md, 'counts', return_value=(3, 0, 3)), \
                    self.assertRaisesRegex(md.Incomplete, '^platform records$'):
                md.last_platform(3)


class PowerReportTest(unittest.TestCase):
    def test_split_md_votes(self):
        report = '\n'.join(md.constraints(ENTRY, WAKE, 3))
        self.assertIn('entry_spm_honours md(vcore,vrf18)\n', report)
        self.assertIn('entry_spm_masked md(apsrc,ddren,emi,infra,26m,26m1)',
                      report)
        self.assertIn('wake_spm_honours md(26m)\n', report)
        self.assertIn('block=0x1 cg0 entered 0', report)
        self.assertNotIn('0x00000000', report)
        votes = md.votes(snapshot(0, 0, 'ccif(apsrc)', 'ccif(apsrc)'), 'wake')
        self.assertEqual(votes, ['wake_spm_honours ccif(apsrc)',
                                 'wake_spm_masked ccif(apsrc)'])

    def test_invalid_evidence(self):
        for bad in (
            ENTRY.replace('seq 3', 'seq 4'),
            ENTRY.replace('sw=1', 'sw=2'),
            ENTRY.replace('md(vcore,vrf18)', 'md(vcore)'),
            ENTRY.replace('emi,infra,26m,26m1)', 'emi,infra)'),
            ENTRY.replace('0x00000000 ', '', 1),
            ENTRY.replace('0xef000000', '0x00000000'),
            ENTRY.replace('0x80000000', '0xff000000'),
            ENTRY + 'spm_masked none\n',
            ENTRY + 'vcore\n',
        ):
            with self.assertRaises(ValueError):
                md.constraints(bad, WAKE, 3)
        for bad in (WAKE.replace('seq 3', 'seq 4'),
                    WAKE.replace('entered 1', 'entered -1')):
            with self.assertRaises(ValueError):
                md.constraints(ENTRY, bad, 3)

    def test_firmware_stats(self):
        with patch.object(md, 'LPM') as lpm:
            lpm.__truediv__.return_value.read_text.side_effect = [
                STAT, STAT.replace('1 1.092', '2 11.092'),
                STAT.replace('16.301', '16.3'), STAT + '26m 2 4.200\n']
            start, end = md.statistics(), md.statistics()
            self.assertIn('suspend_26m count_delta 1 ms_delta 10000',
                          md.deltas(start, end))
            with self.assertRaises(ValueError):
                md.deltas(end, start)
            for _ in range(2):
                with self.assertRaises(ValueError):
                    md.statistics()

    def test_passive_interval(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for key, data in [('last_entry', ENTRY), ('last_wake', WAKE),
                              ('suspend_stat', STAT),
                              ('fsm', READY.replace('ready', 'lk-owned'))]:
                (root / key).write_text(data)
            end = (3, 0, 3)
            with patch.object(md, 'LPM', root), \
                    patch.object(md, 'FSM', root / 'fsm'), \
                    patch.object(md, 'counts', side_effect=[(2, 0, 2)] * 2
                                 + [end] * 3):
                report = md.observe()
            self.assertIn('md_state lk-owned md_sleep_ms unavailable', report)
            self.assertIn('26m_off_ticks 327680 (50.00%)', report)
            self.assertNotIn('private', report)


class SleepTest(unittest.TestCase):
    def setUp(self):
        self.after = md.parse(READY)
        self.before = replace(self.after, suspends=4, wakes=1)

    def test_data_minimization(self):
        text = md.compare(self.before, self.after)
        self.assertIn('md_sleep_ms 16789', text)
        self.assertIn('ccif_wakes 1', text)
        self.assertIn('ccif_request released', text)
        self.assertNotIn('ccif_clock', text)
        self.assertNotIn('private', text)

    def test_inactive_does_not_repeat_stale_results(self):
        for state in ('lk-owned', 'stopped'):
            snap = replace(self.after, state=state)
            self.assertEqual(md.compare(snap, snap),
                             f'md_state {state} md_sleep_ms unavailable')

    def test_held_request_invalidates_inactive_pair(self):
        for state in ('lk-owned', 'stopped'):
            snap = replace(self.after, state=state, request='held')
            with self.assertRaisesRegex(ValueError, 'request held'):
                md.compare(snap, snap)

    def test_missing_update(self):
        for status in ('yes', 'no', 'unknown'):
            snap = replace(self.after, slept=status, elapsed=0)
            self.assertIn('md_sleep_ms unavailable',
                          md.compare(self.before, snap))

    def test_unreliable_input(self):
        for data in (READY + READY, READY + 'busy: incomplete\n',
                     READY.replace('wakeup enabled', 'wakeup DISABLED'),
                     READY.replace('ready', 'failed')):
            with self.assertRaises(ValueError):
                md.parse(data)
        for changes in (dict(state='stopped'), dict(exceptions=1),
                        dict(wakes=3), dict(wakes=0), dict(suspends=6)):
            with self.assertRaises(ValueError):
                md.compare(self.before, replace(self.after, **changes))
        with self.assertRaises(ValueError):
            md.compare(replace(self.before, request='held'),
                       replace(self.after, request='held'))

    def test_pairing(self):
        start, end = (2, 0, 2), (3, 0, 3)
        for final in (end, (4, 0, 4)):
            with patch.object(md, 'counts', side_effect=[
                    start, start, end, end, final]), \
                    patch.object(md, 'LPM') as lpm, \
                    patch.object(md, 'FSM') as fsm, \
                    patch.object(md.subprocess, 'run') as reader:
                lpm.__truediv__.return_value.read_text.side_effect = [
                    STAT, ENTRY, WAKE, STAT]
                fsm.read_text.side_effect = [
                    READY.replace('5 suspends', '4 suspends'), READY]
                reader.return_value.stdout = 'seq 3 bl31_path suspend\n'
                if final == end:
                    self.assertIn('md_sleep_ms 16789', md.observe())
                else:
                    with self.assertRaises(ValueError):
                        md.observe()
                self.assertEqual(reader.call_args.args[0][-1], '3')


if __name__ == '__main__':
    unittest.main()
