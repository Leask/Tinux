"""Read Serlk's CCCI sleep evidence without issuing any modem commands."""

import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

LPM = Path('/sys/bus/platform/devices/1c001000.syscon:low-power-manager/lpm')
STATS = Path('/sys/power/suspend_stats')
FSM = Path('/sys/kernel/debug/d180000.mddriver/fsm')


@dataclass(frozen=True)
class Snapshot:
    state: str
    suspends: int
    wakes: int
    exceptions: int
    at_entry: str
    slept: str
    elapsed: int
    request: str


def one(pattern: str, text: str) -> tuple[str, ...]:
    matches = list(re.finditer(pattern, text, re.MULTILINE))
    if len(matches) != 1:
        raise ValueError('missing or duplicate CCCI field')
    return matches[0].groups()


def parse(text: str) -> Snapshot:
    """Accept only the expected interface. Never echo private debugfs data."""
    if any(line.startswith('busy:') for line in text.splitlines()):
        raise ValueError('incomplete CCCI snapshot')
    state, = one(r'^state: (lk-owned|stopped|ready)$', text)
    exceptions, = one(r'^exceptions while running: ([0-9]+), .+$', text)
    suspends, wakes = one(
        r'^sleep: ([0-9]+) suspends with the modem up, ([0-9]+) woken by '
        r'CCIF0 .* wakeup enabled$', text)
    at_entry, slept, elapsed, request = one(
        r'^sleep: [0-9]+ CCIF0 raised at resume without TF-A naming it; '
        r'modem at the last suspend: (asleep|awake|unknown); '
        r'slept in the last AP sleep: (yes|no|unknown) \(([0-9]+) ms\); '
        r'CCIF clock request (held|released)$', text)
    return Snapshot(state, int(suspends), int(wakes), int(exceptions),
                    at_entry, slept, int(elapsed), request)


def compare(before: Snapshot, after: Snapshot) -> str:
    """A missing LOW_POWER update cannot establish zero time asleep."""
    wakes = after.wakes - before.wakes
    if (before.state != after.state or before.exceptions != after.exceptions
            or before.request != after.request or wakes not in (0, 1)):
        raise ValueError('modem transition during measurement')
    active = after.state == 'ready'
    if after.suspends - before.suspends != int(active):
        raise ValueError('no corresponding modem interval')
    if after.request != 'released':
        raise ValueError('CCIF boot clock request held')
    if not active:
        if wakes:
            raise ValueError('unexpected inactive modem wake')
        return f'md_state {after.state} md_sleep_ms unavailable'
    # The driver reports "no" when the record count has not advanced.
    # It also clamps a decreasing tick counter to zero.
    updated = after.slept == 'yes' and after.elapsed > 0
    elapsed = str(after.elapsed) if updated else 'unavailable'
    return (f'md_state ready ccif_request released ccif_wakes {wakes}\n'
            f'md_entry {after.at_entry} md_sleep_ms {elapsed}')


def counts() -> tuple[int, int, int]:
    return (int((STATS / 'success').read_text()),
            int((STATS / 'fail').read_text()),
            int((LPM / 'suspends').read_text()))


def observe() -> str:
    """Watch one externally requested sleep, without inhibiting or starting it."""
    initial = counts()
    before = parse(FSM.read_text())
    if counts() != initial:
        raise ValueError('unstable baseline')
    print('Waiting for one external suspend', flush=True)
    deadline = time.monotonic() + 60
    while counts() == initial:
        if time.monotonic() >= deadline:
            raise ValueError('no new sleep in 60 awake seconds')
        time.sleep(1)
    success, failed, seq = initial
    expected = success + 1, failed, seq + 1
    if counts() != expected:
        raise ValueError('interrupted or multiple suspends')
    after = parse(FSM.read_text())
    md = compare(before, after)
    # Run the same reader as the RAM test. Never save the debugfs dump.
    reader = Path(__file__).with_name('titan2_lpm.sh')
    report = subprocess.run(
        ['/bin/sh', reader, LPM / 'last_entry', LPM / 'last_wake', str(seq + 1)],
        check=True, capture_output=True, text=True, timeout=5)
    if counts() != expected:
        raise ValueError('sleep counters changed during capture')
    return report.stdout + md


if __name__ == '__main__':
    try:
        print(observe())
    except (OSError, ValueError, subprocess.SubprocessError):
        sys.exit('Incomplete or mismatched power evidence')
