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

# MT6878, pinned mtk-lpm.c (fbb73db), mtk_lpm_req_bits.
# Requester, word, first bit, width. Match mask and status per channel
# before grouping by requester. The three clock signals are distinct.
RESOURCE_FIELDS = {
    '26m': (
        ('apu', 0, 5, 1),
        ('audio_dsp', 0, 12, 1),
        ('cam', 0, 20, 1),
        ('ccif', 3, 0, 12),
        ('ccu', 3, 29, 1),
        ('cg_check', 4, 4, 1),
        ('conn', 4, 12, 1),
        ('mcupm', 4, 21, 1),
        ('disp0', 4, 28, 1),
        ('disp1', 5, 3, 1),
        ('dpm', 5, 25, 4),
        ('dpmaif', 6, 13, 1),
        ('gce_d', 6, 24, 1),
        ('gce_m', 6, 31, 1),
        ('gpueb', 7, 6, 1),
        ('hwccf', 7, 13, 1),
        ('img', 7, 21, 1),
        ('mcusys', 9, 8, 8),
        ('md', 9, 29, 1),
        ('mm_proc', 10, 8, 1),
        ('pcie0', 10, 16, 1),
        ('pcie1', 10, 21, 1),
        ('perisys', 10, 28, 1),
        ('scp', 11, 4, 1),
        ('srcclkeni', 11, 11, 2),
        ('sspm', 11, 18, 1),
        ('ssr', 11, 25, 1),
        ('ufs', 12, 0, 1),
        ('vdec', 12, 7, 1),
        ('venc', 12, 14, 1),
    ),
    '26m1': (
        ('md', 9, 30, 1),
    ),
    '26mb': (
        ('conn', 4, 13, 1),
    ),
    'vcore': (
        ('audio_dsp', 0, 13, 1),
        ('cg_check', 4, 5, 1),
        ('conn', 4, 14, 1),
        ('dpm', 6, 0, 4),
        ('hwccf', 7, 14, 1),
        ('md', 9, 31, 1),
        ('perisys', 10, 29, 1),
        ('scp', 11, 5, 1),
    ),
}


def field(record: str, label: str) -> str:
    rows = [line for line in record.splitlines()
            if line.split(maxsplit=1)[:1] == [label]]
    if len(rows) != 1 or not rows[0].startswith(label + ' '):
        raise ValueError('missing or duplicate LPM field')
    return rows[0][len(label) + 1:]


def registers(record: str, label: str) -> list[int]:
    words = field(record, label).split()
    if len(words) != 13 or any(not re.fullmatch('0x[0-9a-f]{8}', word)
                               for word in words):
        raise ValueError('invalid MT6878 resource registers')
    return [int(word, 16) for word in words]


def vote_groups(value: str) -> dict[str, list[str]]:
    groups = {}
    for group in ([] if value == 'none' else value.split(' ')):
        match = re.fullmatch(r'([a-z0-9_]+)\(([a-z0-9]+(?:,[a-z0-9]+)*)\)',
                             group)
        if not match or match[1] in groups:
            raise ValueError('invalid SPM requester')
        names = match[2].split(',')
        if len(set(names)) != len(names):
            raise ValueError('duplicate SPM resource')
        groups[match[1]] = names
    return groups


def check_votes(words: list[int], groups: dict[str, list[str]]) -> None:
    """Verify all MD lines and all clients of the clock and Vcore rails."""
    bits = (words[9] >> 24) | ((words[10] & 1) << 8)
    expected = [res for i, res in enumerate(MD_LINES) if bits & (1 << i)]
    if groups.get('md', []) != expected:
        raise ValueError('inconsistent MD votes')
    for resource, fields in RESOURCE_FIELDS.items():
        clients = {name for name, word, bit, width in fields
                   if (words[word] >> bit) & ((1 << width) - 1)}
        if clients != {name for name in groups if resource in groups[name]}:
            raise ValueError('inconsistent clock or Vcore votes')


def votes(record: str, phase: str) -> list[str]:
    """Check both views before exporting labels. Never export the dump."""
    requests = registers(record, 'req_sta')
    masks = registers(record, 'src_mask')
    lines = []
    for name in ('honours', 'masked'):
        value = field(record, 'spm_' + name)
        words = [req & (mask if name == 'honours' else ~mask)
                 for req, mask in zip(requests, masks, strict=True)]
        check_votes(words, vote_groups(value))
        lines.append(f'{phase}_spm_{name} {value}')
    return lines


def clients(value: str, phase: str) -> list[str]:
    """Summarize the honoured clients at one boundary, without attribution."""
    groups = vote_groups(value)
    lines = []
    for resource in RESOURCE_FIELDS:
        names = sorted(name for name in groups if resource in groups[name])
        names_text = ','.join(names) or 'none'
        lines.append(f'{phase}_clients_{resource} {names_text}')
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
    lines.extend(clients(field(entry, 'spm_honours'), 'entry'))
    lines.extend(clients(field(wake, 'spm_honours'), 'wake'))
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


# clk-mt6878-infra_ao.c in the same pin as mtk-lpm.c. The latter
# samples four banks (0x90, 0x94, 0xac, 0xc8). It omits bank 4.
INFRA_GATES = {
    (0, 28): 'ifrao_dma',
    (1, 12): 'ifrao_ccif1_ap',
    (1, 13): 'ifrao_ccif1_md',
    (1, 23): 'ifrao_ccif_ap',
    (1, 26): 'ifrao_ccif_md',
    (2, 3): 'ifrao_cldmabclk',
    (2, 27): 'ifrao_cq_dma',
    (3, 10): 'ifrao_ccif5_md',
    (3, 16): 'ifrao_ccif2_ap',
    (3, 17): 'ifrao_ccif2_md',
    (3, 26): 'ifrao_dpmaif_main',
    (3, 29): 'ifrao_ccif4_md',
}
DEVICE = '1c001000.syscon:low-power-manager: suspend '
REQUESTS = ', all request lines the SPM honours: '
CLOCKS = ', cg_check: '
RECORDS = ('entry' + REQUESTS, 'entry' + CLOCKS, 'wake up by ',
           'wake up' + REQUESTS, 'wake up' + CLOCKS)


DOMAINS = ', power domains: '
BLOCKERS = 'entry, PERI request / HW clock gates blocking (BL31 view): '
POWER_RECORDS = (*RECORDS[:2], 'entry' + DOMAINS, BLOCKERS,
                 *RECORDS[2:], 'wake up' + DOMAINS)
# Serlk fbb73db, mtk_lpm_pwr_names and mtk_lpm_hwcg_plls.
POWER_NAMES = {
    0: 'md1', 1: 'conn', 4: 'ufs0', 5: 'ufs0-phy', 6: 'audio',
    10: 'isp-main', 11: 'isp-dip1', 13: 'isp-vcore', 14: 'vde0',
    16: 'ven0', 18: 'cam-main', 20: 'cam-suba', 21: 'cam-subb',
    23: 'cam-vcore', 24: 'cam-ccu', 25: 'cam-ccu-ao', 28: 'disp',
    30: 'mm-infra', 31: 'mm-proc', 34: 'scp-peri', 35: 'dpm0',
    36: 'dpm1', 37: 'emi0', 39: 'csi-rx', 40: 'ssrsys', 41: 'sspm',
    42: 'ssusb', 45: 'mfg0',
}
PLL_NAMES = {1: 'mmpll', 2: 'ufspll', 3: 'msdcpll', 4: 'univpll'}
EMI_NOTE = ' (emi0 on: the SPM powers it down itself)'


# Serlk logs these on either side of sleep. The wake PLL snapshot comes
# after restoring clocks. It cannot be used to infer sleep residency.
HANDSHAKE = ', MD source / APU handshake: '
OSCILLATOR = ', SRCLKEN_RC: '
PLL = ', APMIXED: '
HANDOFF_RECORDS = ('entry' + REQUESTS, 'entry' + OSCILLATOR,
                   'entry' + CLOCKS, 'entry' + DOMAINS, BLOCKERS,
                   'entry' + PLL, 'entry' + HANDSHAKE, 'wake up by ',
                   'wake up' + REQUESTS, 'wake up' + OSCILLATOR,
                   'wake up' + CLOCKS, 'wake up' + DOMAINS,
                   'wake up' + HANDSHAKE, 'wake up' + PLL)
RC_NAMES = ('suspend', 'md1', 'md2', 'md3', 'mdrf', 'mmw', 'gps', 'bt',
            'wf', 'mcu', 'co-ant', 'nfc', 'suspend-rsv', 'ufs')
APU_WARNING = ('; APU_ARE_ACK is set: the SPM will wait for the APU, '
               'which has not reached its deep idle')


def handshake_values(line: str, phase: str) -> list[int]:
    """Cross-check the decoded values against the two sampled words."""
    fields = re.fullmatch(
        r'AP_MDSRC_REQ 0x([0-9a-f]{8}) \(req ([01]) ack ([01]) wait ([01])\), '
        r'SPM2MD_SWITCH_CTRL 0x[0-9a-f]{8}, RC_SPM_CTRL 0x[0-9a-f]{8}, '
        r'SPM2APU_CON 0x([0-9a-f]{8}) \(ARE_REQ ([01]) ARE_ACK ([01]) '
        r'ACTIVE ([01]) VCORE_OFF_ISO ([01]) SRAM_MUX ([01])\)(.*)', line)
    if not fields:
        raise ValueError('invalid MD or APU handshake')
    md, apu = int(fields[1], 16), int(fields[5], 16)
    values = [(md >> bit) & 1 for bit in (0, 4, 8)]
    values += [(apu >> bit) & 1 for bit in (4, 8, 9, 1, 0)]
    warning = APU_WARNING if phase == 'entry' and values[4] else ''
    shown = [int(fields[i]) for i in (2, 3, 4, 6, 7, 8, 9, 10)]
    if values != shown or fields[11] != warning:
        raise ValueError('inconsistent MD or APU handshake')
    return values


def handshake_report(line: str, phase: str) -> str:
    values = handshake_values(line, phase)
    return (f'{phase}_mdsrc req {values[0]} ack {values[1]} wait {values[2]} '
            f'apu_req {values[3]} apu_ack {values[4]} active {values[5]} '
            f'vcore_iso {values[6]} sram_mux {values[7]}')


def oscillator_report(line: str, phase: str) -> str:
    """Return the MD-related full-power votes and counts only."""
    fields = re.fullmatch(
        r'fsm 0x([0-9a-f]{8}) \(DCXO request (yes|no)\), cmd 0x[0-9a-f]{8}, '
        r'latched 0x[01][0-9a-f]{3}; FPM requests: ([a-z0-9,-]+); '
        r'software FPM: ([a-z0-9,-]+); software mode: ([a-z0-9,-]+)', line)
    if (not fields or len(line) >= 255 or
            bool(int(fields[1], 16) & 8) != (fields[2] == 'yes')):
        raise ValueError('invalid oscillator report')
    result = [phase + '_dcxo', fields[2]]
    for label, text in zip(('fpm', 'sw_fpm', 'sw_mode'), fields.groups()[2:],
                           strict=True):
        names = [] if text == 'none' else text.split(',')
        if names != [v for v in RC_NAMES if v in names]:
            raise ValueError('invalid oscillator requester')
        md = [v for v in names if v.startswith('md')]
        result.extend((label, ','.join(md) or 'none', 'total', str(len(names))))
    return ' '.join(result)


def pll_state(line: str) -> tuple[int, list[str], list[str]]:
    fields = re.fullmatch(
        r'PLL_EN 0x([0-9a-f]{3,8}) RSTB 0x[0-9a-f]{1,8}, CON0 bit 0: '
        r'univpll ([01]) mmpll ([01]) msdcpll ([01]) ufspll ([01])'
        r'( \(set: counted by TF-A as a running PLL\))?; voter: '
        r'(?:not mapped|AP enable votes 0x[0-9a-f]{3,8}, reset-bar votes '
        r'0x[0-9a-f]{1,8}, done 0x[0-9a-f]{3,8} 0x[0-9a-f]{1,8})', line)
    if not fields:
        raise ValueError('invalid PLL report')
    enable = int(fields[1], 16)
    names = ('univpll', 'mmpll', 'msdcpll', 'ufspll')
    clocked = [name for name, bit in zip(names, (5, 3, 4, 2), strict=True)
               if enable & (1 << bit)]
    con = [name for i, name in enumerate(names, 2) if fields[i] == '1']
    if bool(con) != bool(fields[6]):
        raise ValueError('inconsistent PLL report')
    return enable, clocked, con


def pll_report(line: str, phase: str) -> str:
    enable, clocked, con = pll_state(line)
    return (f'{phase}_pll enabled ' + (','.join(clocked) or 'none')
            + ' con0 ' + (','.join(con) or 'none')
            + f' sleep_pattern {int(enable == 0x3c0)}')


def domain_names(bits: int) -> str:
    names = []
    for bit in range(64):
        if bits & (1 << bit):
            fallback = f'lsb{bit}' if bit < 32 else f'msb{bit - 32}'
            names.append(POWER_NAMES.get(bit, fallback))
    return ','.join(names) or 'none'


def gate_footer(line: str) -> tuple[str, int]:
    banks, _, footer = line.partition('; pwr-status 26m-mask ')
    fields = re.fullmatch(r'([0-9a-f]{8}) ([0-9a-f]{8}), '
                          r'busy 26m-mask [0-9a-f]{8}', footer)
    if not fields:
        raise ValueError('invalid gate trailer')
    return banks, int(fields[1], 16) | (int(fields[2], 16) << 32)


def domain_state(line: str, gates: str) -> tuple[int, int, int, int]:
    """Match both power words, ACK evidence and the preceding gate masks."""
    # A full Serlk buffer could have lost the optional ACK warning.
    if len(line) >= 639:
        raise ValueError('possibly truncated domain report')
    _, mask = gate_footer(gates)
    status = re.match(r'status ([0-9a-f]{16}) \(2nd ([0-9a-f]{16})\), on: ',
                      line)
    if not status:
        raise ValueError('missing domain fields')
    on, secondary = (int(value, 16) for value in status.groups())
    counted = domain_names(on & ~mask)
    summary, sep, diff = line[status.end():].partition(
        '; PWR_ACK differs for: ')
    if summary != (domain_names(on) + '; on, ignored (26m-mask 1): '
                   + domain_names(on & mask)
                   + '; on, counted for 26M (26m-mask 0): ' + counted):
        raise ValueError('inconsistent power mask or domain name')
    ack = 0
    mismatched = diff.split(',') if sep else []
    if sep:
        # Only named domains have an independent ACK check.
        ack = sum(1 << n for n, name in POWER_NAMES.items()
                  if name in mismatched)
        if not ack or domain_names(ack) != diff:
            raise ValueError('invalid domain acknowledgement')
    return on, secondary, mask, ack


def domain_report(line: str, gates: str, phase: str) -> list[str]:
    on, secondary, mask, ack = domain_state(line, gates)
    counted = domain_names(on & ~mask)
    # A difference may involve a domain outside the 26 MHz mask.
    # Keep it visible without treating either view as authoritative.
    if on != secondary or ack:
        counted = 'unconfirmed'
    return [f'{phase}_domains_26m {counted}',
            f'{phase}_domain_mismatch status2 {(on ^ secondary).bit_count()} '
            f'ack {ack.bit_count()}',
            f'{phase}_domain_detail primary_only {domain_names(on & ~secondary)} '
            f'secondary_only {domain_names(secondary & ~on)} '
            f'ack_diff {domain_names(ack)} '
            f'primary_26m {domain_names(on & ~mask)}']


def hw_names(word: int, bits: int) -> str:
    if word == 1 and bits & (1 << 5):
        raise ValueError('unexpected unfiltered EMI0')
    labels = []
    for bit in range(32):
        if not bits & (1 << bit):
            continue
        name = None
        if word < 2:
            name = POWER_NAMES.get(32 * word + bit)
        elif word == 2:
            name = PLL_NAMES.get(bit)
        labels.append(name or f'bit{bit}')
    return ','.join(labels)


def firmware_view(value: str, *, hw: bool) -> str:
    """Summarize reported resources without copying the firmware text."""
    if value == 'not supported':
        return 'unsupported'
    if value == 'nothing blocking':
        return 'clear'
    blocked = []
    for item in value.split(', '):
        match = re.fullmatch(r'([a-zA-Z0-9_-]{1,8})\[([0-7])\] '
                             r'0x([0-9a-f]{8}) \(([a-zA-Z0-9_?,.-]*)\)', item)
        if not match or not int(match[3], 16):
            raise ValueError('invalid firmware blocker')
        word, bits = int(match[2]), int(match[3], 16)
        if hw and match[4] != hw_names(word, bits):
            raise ValueError('invalid hardware gate name')
        # PERI raw module names do not have a fixed bit-to-clock mapping.
        name = match[1].lower()
        if name not in ('vcore', '26m', 'bus26m', 'syspll', 'ddren', 'apsrc'):
            name = 'other'
        if name not in blocked:
            blocked.append(name)
    return 'reported ' + ','.join(blocked)


def firmware_report(line: str) -> list[str]:
    peri, sep, hw = line.partition('; hw_cg: ')
    if not sep or not peri.startswith('peri_req: '):
        raise ValueError('missing firmware view')
    emi = hw.endswith(EMI_NOTE)
    if emi and hw.removesuffix(EMI_NOTE) == 'not supported':
        raise ValueError('unavailable EMI0 view')
    periphery = firmware_view(peri.removeprefix('peri_req: '), hw=False)
    return ['entry_peri_req ' + periphery,
            'entry_hw_cg ' + firmware_view(hw.removesuffix(EMI_NOTE), hw=True),
            'entry_emi0_note ' + ('present' if emi else 'absent')]


def gate_names(line: str, phase: str) -> list[str]:
    """Match the four infrastructure banks and check both mask results."""
    hex32 = r'([0-9a-f]{8})'
    banks, _ = gate_footer(line)
    counted = {'26m': [], 'ddren': []}
    unknown = {'26m': 0, 'ddren': 0}
    for index, bank in zip(range(4), banks.split('; '), strict=True):
        match = re.fullmatch(
            f'cg{index} open {hex32} 26m-mask {hex32} counted {hex32}, '
            f'ddren {hex32} counted {hex32}', bank)
        if not match:
            raise ValueError('invalid gate bank')
        opened, clock, active, ddr, memory = (
            int(word, 16) for word in match.groups())
        # Gate masks ignore set bits. SPM source masks use the opposite.
        if active != (opened & ~clock) or memory != (opened & ~ddr):
            raise ValueError('inconsistent gate accounting')
        for key, bits in (('26m', active), ('ddren', memory)):
            for bit in range(32):
                if bits & (1 << bit):
                    label = INFRA_GATES.get((index, bit))
                    if label:
                        counted[key].append(label)
                    else:
                        unknown[key] += 1
    return [f'{phase}_counted_{key} ' + (','.join(names) or 'none')
            + f' unnamed_bits {unknown[key]}' for key, names in counted.items()]


def history(seq: int, records: tuple[str, ...]) -> dict[str, str]:
    if not 1 <= seq <= 64:
        raise ValueError('gate history outside supported range')
    pattern = re.escape(DEVICE) + '(' + '|'.join(map(re.escape, records)) + ')'
    size = len(records) * seq
    # One extra match detects duplicates. The driver logs no sequence
    # number, so the last group alone cannot identify a trial.
    log = subprocess.run(
        ['/usr/bin/journalctl', '--boot=0', '--dmesg', '--quiet', '--no-pager',
         '--output=cat', '--reverse', f'--lines={size + 1}',
         '--grep=' + pattern],
        check=True, capture_output=True, text=True, timeout=5)
    messages = log.stdout.splitlines()[::-1]
    if len(messages) != size:
        raise ValueError('incomplete gate history')
    for i, line in enumerate(messages):
        label = records[i % len(records)]
        prefix, sep, body = line.partition(DEVICE + label)
        if not sep or prefix not in ('', 'mtk-lpm '):
            raise ValueError('unexpected gate record')
        messages[i] = body
    return dict(zip(records, messages[-len(records):], strict=True))


def clock_gates(entry: str, wake: str, seq: int, *,
                power: bool = False, handoff: bool = False) -> list[str]:
    """Only correlate complete, current-boot logs with the latest LPM pair."""
    power = power or handoff
    records = POWER_RECORDS if power else RECORDS
    rows = history(seq, HANDOFF_RECORDS if handoff else records)
    for phase, record in (('entry', entry), ('wake up', wake)):
        message = rows[phase + REQUESTS]
        expected = (field(record, 'spm_honours') + '; masked: '
                    + field(record, 'spm_masked'))
        if field(record, 'seq') != str(seq) or message != expected:
            raise ValueError('gate request mismatch')
    ticks = int(field(wake, 'timer_out'))
    elapsed = int(field(wake, 'slept_ms'))
    if ticks <= 0 or elapsed != ticks * 1000 // 32768:
        raise ValueError('invalid gate interval')
    clock = int(field(wake, '26m_off_ticks')) * 100 // ticks
    core = int(field(wake, 'vcore_off_ticks')) * 100 // ticks
    deep = {'0': 'no', '1': 'yes'}.get(field(wake, 'deepest'))
    source = field(wake, 'sources')
    expected = (f'{source}, slept {elapsed // 1000}.{elapsed % 1000:03d} s, '
                f'26M off {clock}%, vcore off {core}%, deepest {deep}, '
                'requests: ' + field(wake, 'requests'))
    if not deep or rows['wake up by '] != expected:
        raise ValueError('gate wake mismatch')
    result = []
    for label, phase in (('entry', 'entry'), ('wake up', 'wake')):
        gates = rows[label + CLOCKS]
        result.extend(gate_names(gates, phase))
        if power:
            result.extend(domain_report(rows[label + DOMAINS], gates, phase))
        if handoff:
            result.append(handshake_report(rows[label + HANDSHAKE], phase))
            result.append(oscillator_report(rows[label + OSCILLATOR], phase))
            result.append(pll_report(rows[label + PLL], phase))
    if power:
        result.extend(firmware_report(rows[BLOCKERS]))
    return result


def last_platform(seq: int, *, gates: bool = False,
                  power: bool = False, handoff: bool = False) -> str:
    """Recover only the named platform pair from the current boot."""
    with stage('last sequence'):
        initial = counts()
        if seq < 1 or initial[2] != seq:
            raise ValueError
    with stage('platform records'):
        entry = (LPM / 'last_entry').read_text()
        wake = (LPM / 'last_wake').read_text()
        extra = constraints(entry, wake, seq)
        report = platform_report(seq)
    if gates or power or handoff:
        label = 'power path history' if power else 'clock gate history'
        with stage('handoff history' if handoff else label):
            extra.extend(clock_gates(entry, wake, seq, power=power,
                                     handoff=handoff))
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
    parser.add_argument('--clock-gates', action='store_true',
                        help='match filtered kernel messages to --last-seq')
    parser.add_argument('--power-path', action='store_true',
                        help='also match power domains and BL31 clock reports')
    parser.add_argument('--handoff', action='store_true',
                        help='include power path, MD/APU, oscillator and PLL')
    args = parser.parse_args()
    if args.handoff and args.last_seq is None:
        parser.error('--handoff requires --last-seq')
    if args.power_path and args.last_seq is None:
        parser.error('--power-path requires --last-seq')
    if args.clock_gates and args.last_seq is None:
        parser.error('--clock-gates requires --last-seq')
    try:
        if args.check:
            changed = differences()
            if changed:
                sys.exit('LPM differences: ' + ', '.join(changed))
            cpu_sample()
            print('LPM defaults match and CPU counters are readable')
        elif args.last_seq is not None:
            print(last_platform(args.last_seq, gates=args.clock_gates,
                                power=args.power_path, handoff=args.handoff))
        else:
            print(observe(profile=args.profile))
    except Incomplete as exc:
        sys.exit(f'Incomplete power evidence at {exc}')
    except (OSError, ValueError, subprocess.SubprocessError):
        sys.exit('Incomplete or mismatched power evidence')
