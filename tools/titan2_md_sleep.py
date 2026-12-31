"""Read Serlk's CCCI sleep evidence without issuing any modem commands."""

import argparse
import re
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

LPM = Path('/sys/bus/platform/devices/1c001000.syscon:low-power-manager/lpm')
STATS = Path('/sys/power/suspend_stats')
FSM = Path('/sys/kernel/debug/d180000.mddriver/fsm')
PARAMS = Path('/sys/module/mtk_lpm/parameters')
CPUS = Path('/sys/devices/system/cpu')

# Pinned mtk-lpm.c, fbb73db. Report differing names only. These values
# are a comparison baseline, never settings to write to the handset.
DEFAULTS = {
    'enable': 'Y',
    'runtime': 'N',
    'suspend_rc': 'Y',
    'res_ctrl': 'Y',
    'validate': 'N',
    'sleep_gate_unused': 'ifrao_dma,ifrao_cq_dma,peraop_',
    'sleep_req_mask': '0',
    'sleep_src_unmask': '0',
    'dvfsrc_start': 'N',
    'sleep_gate_exclude': '',
    'suspend_src_all': 'Y',
    'sleep_gate_pll': 'msdcpll,ufspll,apll1,apll2',
    'sleep_pll_off': 'univpll,mmpll',
    'sleep_pll_force': 'N',
    'sleep_pll_abort': 'Y',
}
CpuSample = dict[tuple[int, int], tuple[int, int]]


def differences() -> list[str]:
    return [name for name, value in DEFAULTS.items()
            if (PARAMS / name).read_text().removesuffix('\n') != value]


def cpu_sample() -> CpuSample:
    """Read completed s2idle callbacks on the eight Titan 2 CPUs."""
    if (CPUS / 'online').read_text().strip() != '0-7':
        raise ValueError('incomplete CPU topology')
    counts = {}
    for cpu in range(8):
        base = CPUS / f'cpu{cpu}' / 'cpuidle'
        for path in base.glob('state[0-9]*/s2idle'):
            state = path.parent.name.removeprefix('state')
            if not re.fullmatch(r'0|[1-9][0-9]*', state):
                raise ValueError('invalid idle state')
            values = [(path / key).read_text().strip()
                      for key in ('usage', 'time')]
            if any(not re.fullmatch(r'[0-9]+', v) for v in values):
                raise ValueError('invalid s2idle counters')
            counts[cpu, int(state)] = int(values[0]), int(values[1])
        if not any(index == cpu for index, state in counts):
            raise ValueError('missing s2idle counters')
    return counts


def cpu_deltas(before: CpuSample, after: CpuSample) -> list[str]:
    """Count callbacks separately. CPUs can overlap or re-enter."""
    if before.keys() != after.keys():
        raise ValueError('changed idle states')
    lines = []
    for cpu, state in sorted(before):
        key = cpu, state
        uses = after[key][0] - before[key][0]
        us = after[key][1] - before[key][1]
        if uses < 0 or us < 0 or (not uses and us):
            raise ValueError('inconsistent s2idle counters')
        lines.append(f'cpu{cpu} state{state} entries {uses} time_us {us}')
    return lines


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


# The MT6878 source mask uses positive polarity. Each MD vote occupies
# one bit, unlike e.g. the aggregate CCIF and multicore fields.
MD_LINES = ('apsrc', 'ddren', 'emi', 'infra', 'pmic', '26m', '26m1',
            'vcore', 'vrf18')
STATES = ('mcusys', '26m', 'vcore')


def field(record: str, label: str) -> str:
    rows = [line for line in record.splitlines()
            if line.split(maxsplit=1)[:1] == [label]]
    if len(rows) != 1 or not rows[0].startswith(label + ' '):
        raise ValueError('missing or duplicate LPM field')
    return rows[0][len(label) + 1:]


def md_bits(record: str, label: str) -> int:
    words = field(record, label).split()
    if len(words) != 13 or any(not re.fullmatch('0x[0-9a-f]{8}', word)
                               for word in words):
        raise ValueError('invalid MT6878 resource registers')
    return (int(words[9], 16) >> 24) | ((int(words[10], 16) & 1) << 8)


def votes(record: str, phase: str) -> list[str]:
    """Cross-check only MD against the register words. Never export the dump."""
    asserted = md_bits(record, 'req_sta')
    enabled = md_bits(record, 'src_mask')
    lines = []
    for name, bits in [('honours', asserted & enabled),
                       ('masked', asserted & ~enabled)]:
        value = field(record, 'spm_' + name)
        groups = [] if value == 'none' else value.split(' ')
        seen = set()
        for group in groups:
            match = re.fullmatch(r'([a-z0-9_]+)\(([a-z0-9]+(?:,[a-z0-9]+)*)\)',
                                 group)
            if not match or match[1] in seen:
                raise ValueError('invalid SPM requester')
            seen.add(match[1])
        expected = [res for i, res in enumerate(MD_LINES) if bits & (1 << i)]
        actual = [g for g in groups if g.startswith('md(')]
        if actual != (['md(' + ','.join(expected) + ')'] if expected else []):
            raise ValueError('inconsistent MD votes')
        lines.append(f'{phase}_spm_{name} {value}')
    return lines


def constraints(entry: str, wake: str, seq: int) -> list[str]:
    lines = []
    for text, phase in [(entry, 'entry'), (wake, 'wake')]:
        if field(text, 'seq') != str(seq):
            raise ValueError('stale sleep snapshot')
        lines.extend(votes(text, phase))
    for name in ('vcore', 'bus26m', 'syspll'):
        detail = field(entry, name)
        result = field(wake, 'rc_' + name)
        if not re.fullmatch(
                r'sw=[01] fw=[01] forced=[01] check=0x[0-9a-f]+ '
                r'block=0x[0-9a-f]+ [A-Za-z0-9_,-]+', detail):
            raise ValueError('invalid entry constraint')
        if not re.fullmatch(r'entered [0-9]+ residency_ms [0-9]+', result):
            raise ValueError('invalid wake constraint')
        lines.append(f'rc_{name} {detail} {result}')
    return lines


def statistics() -> dict[str, tuple[int, int]]:
    text = (LPM / 'suspend_stat').read_text()
    values = {}
    for state in STATES:
        pair = re.fullmatch(r'([0-9]+) ([0-9]+)\.([0-9]{3})', field(text, state))
        if not pair:
            raise ValueError('invalid suspend statistics')
        values[state] = (int(pair[1]), 1000 * int(pair[2]) + int(pair[3]))
    return values


def deltas(start: dict[str, tuple[int, int]],
           end: dict[str, tuple[int, int]]) -> list[str]:
    lines = []
    for state in STATES:
        count = end[state][0] - start[state][0]
        ms = end[state][1] - start[state][1]
        if count < 0 or ms < 0:
            raise ValueError('firmware counters decreased')
        lines.append(f'suspend_{state} count_delta {count} ms_delta {ms}')
    return lines


def counts() -> tuple[int, int, int]:
    return (int((STATS / 'success').read_text()),
            int((STATS / 'fail').read_text()),
            int((LPM / 'suspends').read_text()))


def wait_for_resume(initial: tuple[int, int, int]) -> tuple[int, int, int]:
    """LPM counts attempts earlier than Linux publishes the outcome."""
    success, failed, seq = initial
    expected = success + 1, failed, seq + 1
    pending = success, failed, seq + 1
    deadline = time.monotonic() + 60
    current = counts()
    while current == initial:
        if time.monotonic() >= deadline:
            raise ValueError('no new sleep in 60 awake seconds')
        time.sleep(1)
        current = counts()

    # Thawed observers can run before dpm_save_errno(). Only this one
    # intermediate tuple may settle. Never retry a failed or extra sleep.
    if current == pending:
        deadline = time.monotonic() + 2
        while current == pending:
            if time.monotonic() >= deadline:
                raise ValueError('unsettled suspend outcome')
            time.sleep(0.05)
            current = counts()
    if current != expected or counts() != expected:
        raise ValueError('interrupted or multiple suspends')
    return expected


class Incomplete(ValueError):
    """Only fixed stage labels may reach the terminal."""


@contextmanager
def stage(label: str) -> Iterator[None]:
    try:
        yield
    except (OSError, ValueError, subprocess.SubprocessError):
        raise Incomplete(label) from None


def platform_fields(seq: int) -> list[str]:
    return constraints((LPM / 'last_entry').read_text(),
                       (LPM / 'last_wake').read_text(), seq)


def platform_report(seq: int) -> str:
    # The RAM shell reader also validates abort, BL31 path and tick units.
    reader = Path(__file__).with_name('titan2_lpm.sh')
    return subprocess.run(
        ['/bin/sh', reader, LPM / 'last_entry', LPM / 'last_wake', str(seq)],
        check=True, capture_output=True, text=True, timeout=5).stdout


def last_platform(seq: int) -> str:
    """Recover only the named platform pair from the current boot."""
    with stage('last sequence'):
        initial = counts()
        if seq < 1 or initial[2] != seq:
            raise ValueError
    with stage('platform records'):
        extra = platform_fields(seq)
        report = platform_report(seq)
    with stage('last sequence changed'):
        if counts() != initial:
            raise ValueError
    return ('platform_only no_interval_deltas\n' + report
            + '\n'.join(extra))


def observe(*, profile: bool = False) -> str:
    """Watch one externally requested sleep without initiating it."""
    with stage('baseline counters'):
        initial = counts()
    if profile:
        with stage('baseline profile unavailable or settings differ'):
            if differences():
                raise ValueError
            cpu_before = cpu_sample()
    with stage('baseline modem and firmware'):
        before = parse(FSM.read_text())
        start = statistics()
        if counts() != initial:
            raise ValueError
    print('Waiting for one external suspend', flush=True)
    with stage('resume counters'):
        expected = wait_for_resume(initial)
    with stage('modem interval'):
        md = compare(before, parse(FSM.read_text()))
    with stage('platform requests'):
        extra = platform_fields(expected[2])
    with stage('firmware deltas'):
        extra.extend(deltas(start, statistics()))
    if profile:
        with stage('CPU deltas'):
            extra.extend(cpu_deltas(cpu_before, cpu_sample()))
        with stage('LPM settings changed or unavailable'):
            if differences():
                raise ValueError
        extra.append('lpm_parameters matched_at_both_samples')
    with stage('platform timing'):
        report = platform_report(expected[2])
    with stage('final counters'):
        if counts() != expected:
            raise ValueError
    return report + '\n'.join(extra) + '\n' + md


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true',
                      help='compare LPM defaults and check CPU files now')
    mode.add_argument('--last-seq', type=int, metavar='N',
                      help='recover only the current boot LPM pair at N')
    mode.add_argument('--profile', action='store_true',
                      help='require reference settings and pair CPU counters')
    args = parser.parse_args()
    try:
        if args.check:
            changed = differences()
            if changed:
                sys.exit('LPM differences: ' + ', '.join(changed))
            cpu_sample()
            print('LPM defaults match and CPU counters are readable')
        elif args.last_seq is not None:
            print(last_platform(args.last_seq))
        else:
            print(observe(profile=args.profile))
    except Incomplete as exc:
        sys.exit(f'Incomplete power evidence at {exc}')
    except (OSError, ValueError, subprocess.SubprocessError):
        sys.exit('Incomplete or mismatched power evidence')
