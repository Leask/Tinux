"""Synthetic Serlk CCCI FSM snapshots. No device input or suspend."""

from dataclasses import replace
from pathlib import Path
import sys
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
                    patch.object(md, 'FSM') as fsm, \
                    patch.object(md.subprocess, 'run') as reader:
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
