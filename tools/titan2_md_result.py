"""One optional, read-only result on a trusted cable after unplugging."""

from contextlib import contextmanager
import errno
import os
import re
import time

import titan2_md_link as link
from titan2_md_names import CLOCKS, UNIV_CHILDREN, UNIV_NAMES
from titan2_md_sleep import DEVICE, MD_LINES, POWER_NAMES

MAX_SIZE = 384
REQUEST = b'MDRESULT\n'
REJECT = re.compile(
    r'TINUX_REJECT (services|start|handshake|READY|alarm|SLEEP_20s|'
    r'RESUMED|PM_TEST|LK_CONTROL|UFS_BEFORE|UFS_AFTER|UFS_PM)'
    r' line [1-9][0-9]{0,3} errno (?:0|[1-9][0-9]{0,3})')
PASSIVE = 'md_state lk-owned md_sleep_ms unavailable'
COUNTERS = (
    r'entry_md ([a-z0-9,]+)\nwake_md ([a-z0-9,]+)\n'
    r'slept_ms ([0-9]{1,10})\n26m_off_ticks ([0-9]{1,10})\n'
    r'vcore_off_ticks ([0-9]{1,10})\ndeepest [01]\n')
UFS = r' ufs_26m (?:00|01|10) (?:00|01|10)\n'
CONTROL = re.compile(
    r'(?:hook_only bl31_path (?:suspend|idle)' + UFS + ')?'
    + PASSIVE + r'\n' + COUNTERS + 'TINUX_RAM_OK passive')
RETENTION = re.compile(
    'ufs_ro 80 gpt 5/5 hook_only bl31_path idle' + UFS
    + PASSIVE + r'\n' + COUNTERS + 'TINUX_RAM_OK ufs_idle')
# Wire order of primary, secondary and ACK-difference columns.
UFS_DOMAIN_BITS = (4, 5, 6, 14, 16, 28, 30, 31)
UFS_PLATFORM = re.compile(
    r'ufs_ro 80 gpt 5/5 md_state lk-owned\n'
    r'entry_source all ufs_26m (?:00|01|10) md_26m [01] md_vcore [01]\n'
    r'entry_cg 26m [01] vcore [01] sspm_26m [01]\n'
    r'entry_domains primary ([01]{8}) secondary ([01]{8}) ack_diff ([01]{8})\n'
    r'entry_pll sleep_pattern [01] con0_clear [01] mdsrc [01]{3} apu [01]{5}\n'
    r'TINUX_UFS_PLATFORM_OK no_cpu_sleep')
UFS_SUSPEND = re.compile(
    'ufs_ro 80 gpt 5/5 bl31_path suspend' + UFS
    + PASSIVE + r'\n' + COUNTERS + 'TINUX_RAM_OK ufs_suspend')
# Only a matching MT6878 BL31 state and eight state-5 deltas qualify.
SERIAL_HEADER = (
    'ufs_ro 80 gpt 5/5 bl31_path suspend' + UFS
    + r'pm_async 1>0>1 s5 11111111 last_cpu [0-7] state 80ff\n')
UFS_SERIAL = re.compile(
    SERIAL_HEADER + PASSIVE + r'\n' + COUNTERS + 'TINUX_RAM_OK ufs_serial')
UFS_GPU = re.compile(
    SERIAL_HEADER + r'panthor suspended mfg off before after\n'
    + PASSIVE + r'\n' + COUNTERS + 'TINUX_RAM_OK ufs_gpu')
READY = (
    r'md_state ready ccif_request released ccif_wakes [01]\n'
    r'md_entry (?:asleep|awake|unknown) md_sleep_ms '
    r'(?:unavailable|[1-9][0-9]{0,9})\n'
    + COUNTERS + 'TINUX_RAM_OK ready')
SUCCESS = re.compile(READY)
GPU_HEADER = r'gpu_pm 1111 s5 ff cpu [0-7] state 80ff' + UFS
READY_GPU = re.compile(GPU_HEADER + READY + '_gpu')
READY_TIMING = re.compile(GPU_HEADER + r'md_5_15_30 [01]{3}\n'
                          + READY + '_timing')
READY_IDLE = re.compile('hook_only bl31_path idle' + UFS + READY + '_idle')


def d5_masks(line):
    """Decode only the two bounded bitsets and the incomplete-walk bit."""
    match = re.fullmatch(
        r'TINUX_D5_V1 ([1-9a-f][0-9a-f]{0,15}) '
        r'(0|[1-9a-f][0-9a-f]{0,15}) ([01])', line)
    link.require(match is not None)
    active, direct, cut = (int(value, 16) for value in match.groups())
    link.require(active & 1 and active < (1 << len(CLOCKS)))
    link.require(not (direct & ~active) and (direct or cut))
    return active, direct, bool(cut)


def d5_names(line):
    """Expand validated masks locally. They identify clocks, not owners."""
    active, direct, cut = d5_masks(line)

    def labels(mask):
        return tuple(name for i, name in enumerate(CLOCKS) if mask & (1 << i))

    return labels(active), labels(direct), cut


def univ_paths(line):
    """Return (path, extra reference) records and a partial-walk flag."""
    match = re.fullmatch(r'TINUX_UNIV_V1 ((?:[0-9a-f]{4}){1,32}) ([01])', line)
    link.require(match is not None)
    raw = bytes.fromhex(match[1])
    cut = match[2] == '1'
    paths = [('univpll',)]
    direct = set()
    parents = set()
    seen = set()
    last = 0
    for tag, index in zip(raw[::2], raw[1::2], strict=True):
        parent = tag & 0x7f
        link.require(last <= parent < len(paths) and index < len(UNIV_NAMES))
        last = parent
        name = UNIV_NAMES[index]
        if index:
            link.require(index not in seen)
            link.require((name in UNIV_CHILDREN) == (parent == 0))
            seen.add(index)
        if tag & 0x80:
            direct.add(len(paths))
        parents.add(parent)
        paths.append(paths[parent] + (name,))
    # In a complete walk even one enabled leaf needs its own reference.
    nodes = range(1, len(paths))
    link.require(cut or all(i in direct or i in parents for i in nodes))
    return tuple((paths[i], i in direct) for i in nodes), cut


def check_snapshot(child, row):
    """Tie the optional record to the first child Serlk reported."""
    if row.startswith('TINUX_D5_V1 '):
        link.require(child == 'univpll_d5')
        d5_masks(row)
        return
    nodes, _ = univ_paths(row)
    link.require(child in UNIV_CHILDREN and nodes[0][0][-1] == child)


def validate(text):
    """Accept only the exact console summary, never logs or tracebacks."""
    link.require(0 < len(text) <= MAX_SIZE)
    if text == 'TINUX_PLATFORM_OK no_cpu_sleep' or UFS_PLATFORM.fullmatch(text):
        return
    first, _, extra = text.partition('\n')
    if REJECT.fullmatch(first):
        if first == text:
            return
        link.require(first.startswith(('TINUX_REJECT SLEEP_20s ',
                                       'TINUX_REJECT PM_TEST '))
                     and first.endswith(' errno 16'))
        pll, sep, snapshot = extra.partition('\n')
        pair = re.fullmatch(r'TINUX_PLL univpll=(\w+) mmpll=(\w+)', pll)
        link.require(pair is not None and pair.groups() != ('off', 'off'))
        if sep:
            check_snapshot(pair[1], snapshot)
        labels = {'off', 'driver_error', 'other_child', *OTHER.values()}
        for name, value in zip(CHILDREN, pair.groups(), strict=True):
            link.require(value in labels or value in CHILDREN[name])
        return
    match = (SUCCESS.fullmatch(text) or CONTROL.fullmatch(text)
             or READY_IDLE.fullmatch(text) or READY_GPU.fullmatch(text)
             or READY_TIMING.fullmatch(text)
             or RETENTION.fullmatch(text)
             or UFS_SUSPEND.fullmatch(text) or UFS_SERIAL.fullmatch(text)
             or UFS_GPU.fullmatch(text))
    link.require(match is not None)
    for line in match.group(1, 2):
        labels = [] if line == 'none' else line.split(',')
        link.require(labels == [item for item in MD_LINES if item in labels])
    elapsed, clock, core = map(int, match.group(3, 4, 5))
    # The console omits timer_out and rounds elapsed down to milliseconds.
    link.require(max(clock, core) <= ((elapsed + 1) * 32768 - 1) // 1000)


def greeting(token):
    return b'RESULT1 ' + link.hello(token)


def publish(fd, token, text, deadline):
    """Serve one frame within the existing power-off window. No commands."""
    validate(text)
    data = text.encode('ascii')
    header = greeting(token)
    frame = len(data).to_bytes(2, 'big') + data

    def remaining():
        return deadline - time.monotonic()

    link.expect(fd, REQUEST, remaining())
    link.io(fd, len(header), remaining(), header)
    link.expect(fd, b'READ ' + token + b'\n', remaining())
    link.io(fd, len(frame), remaining(), frame)
    link.expect(fd, b'ACK\n', remaining())


def platform_domains(text):
    """Decode only a complete UFS platform result, never infer residency."""
    match = UFS_PLATFORM.fullmatch(text)
    link.require(match is not None)
    domains = {}
    for bit, first, second, mismatch in zip(
            UFS_DOMAIN_BITS, *match.groups(), strict=True):
        state = 'unknown'
        if first == second and mismatch == '0':
            state = 'on' if first == '1' else 'off'
        domains[POWER_NAMES[bit]] = state
    return domains


UFS_MODES = {'idle': RETENTION, 'suspend': UFS_SUSPEND,
             'platform': UFS_PLATFORM, 'serial': UFS_SERIAL, 'gpu': UFS_GPU}


def validate_ufs(text, mode):
    """Match one operator-selected profile before acknowledging the result."""
    validate(text)
    link.require(type(mode) is str and mode in UFS_MODES)
    refusal = REJECT.fullmatch(text.partition('\n')[0])
    if refusal:
        shared = ('UFS_BEFORE', 'UFS_AFTER', 'UFS_PM')
        specific = (('PM_TEST',) if mode == 'platform'
                    else ('alarm', 'SLEEP_20s', 'RESUMED'))
        link.require(refusal[1] in shared + specific)
    else:
        link.require(UFS_MODES[mode].fullmatch(text) is not None)


def validate_ready_gpu(text, *, timing=False):
    link.require(type(timing) is bool)
    validate(text)
    refused = REJECT.fullmatch(text.partition('\n')[0])
    if refused:
        link.require(refused[1] in ('services', 'start', 'handshake', 'READY',
                                    'alarm', 'SLEEP_20s', 'RESUMED'))
    else:
        pattern = READY_TIMING if timing else READY_GPU
        link.require(pattern.fullmatch(text) is not None)


def collect(fd, token, *, ufs_mode=None, ready_gpu=False, timing=False):
    """Caller must verify the physical port and open an exclusive raw fd."""
    link.require(type(timing) is bool and (not timing or ready_gpu))
    link.require(type(ready_gpu) is bool and not (
        ready_gpu and ufs_mode is not None))
    if ufs_mode is not None:
        link.require(type(ufs_mode) is str and ufs_mode in UFS_MODES)
    header = greeting(token)
    link.send(fd, REQUEST)
    link.expect(fd, header)
    link.send(fd, b'READ ' + token + b'\n')
    size = int.from_bytes(link.io(fd, 2, 5), 'big')
    link.require(0 < size <= MAX_SIZE)
    data = link.io(fd, size, 5)
    link.require(data.isascii())
    text = data.decode('ascii')
    if ready_gpu:
        validate_ready_gpu(text, timing=timing)
    elif ufs_mode is None:
        validate(text)
        link.require(not READY_GPU.fullmatch(text)
                     and not READY_TIMING.fullmatch(text))
    else:
        validate_ufs(text, ufs_mode)
    link.send(fd, b'ACK\n')
    return text


# Serlk fbb73db, clk-mt6878-topckgen.c. Only named direct children.
CHILDREN = {
    'univpll': frozenset(UNIV_CHILDREN),
    'mmpll': set("""
        mmpll_ck mmpll_d3 mmpll_d4 mmpll_d4_d2 mmpll_d4_d4 mmpll_d5
        mmpll_d5_d2 mmpll_d5_d4 mmpll_d6 mmpll_d6_d2 mmpll_d7 mmpll_d9
    """.split()),
}
OTHER = {
    'still enabled after the switch-off: another master votes; on again':
        'other_vote',
    "the AP's vote is dropped, another master keeps it on": 'vote_remains',
}
DETAIL = 'entry: sleep_pll_off=univpll,mmpll: off '
REFUSAL = ('entry: a PLL of sleep_pll_off stays on, refusing the suspend '
           '(mtk_lpm.sleep_pll_abort=1)')
ABORTED = 'aborted at the entry: no wake-up report'


def reason(pll, value):
    if value in OTHER:
        return OTHER[value]
    if re.fullmatch(r'error -[1-9][0-9]{0,3}', value):
        return 'driver_error'
    clock = value.removesuffix(' enabled')
    link.require(value != clock and re.fullmatch('[a-z0-9_]{1,47}', clock))
    return clock if clock in CHILDREN[pll] else 'other_child'


def pll_line(records):
    """Process a single complete Serlk refusal, never forward free text."""
    rows = []
    snapshots = []
    start = DEVICE.encode('ascii')
    for record in records:
        header, _, body = record.partition(b';')
        # Use kernel facility records only, excluding userspace kmsg writes.
        priority = header.partition(b',')[0]
        if priority not in (b'4', b'6'):
            continue
        line = body.split(b'\n', 1)[0].removeprefix(b'mtk-lpm ')
        if line.startswith((b'TINUX_D5_', b'TINUX_UNIV_')):
            snapshots.append((len(rows), line))
        if line.startswith(start):
            payload = line[len(start):].decode('ascii')
            if payload.startswith((DETAIL, REFUSAL, ABORTED)):
                rows.append(payload)
    link.require(len(rows) == 3 and rows[1:] == [REFUSAL, ABORTED])
    item = re.fullmatch(
        re.escape(DETAIL) + r'(univpll|mmpll|none); PLL_EN '
        r'0x[0-9a-f]+ -> 0x[0-9a-f]+, RSTB 0x[0-9a-f]+ -> 0x[0-9a-f]+; '
        r'kept on: (.+)', rows[0])
    link.require(item is not None)
    status = {} if item[1] == 'none' else {item[1]: 'off'}
    for entry in re.split(r', (?=(?:univpll|mmpll) \()', item[2]):
        name, sep, info = entry.partition(' (')
        link.require(name in CHILDREN and name not in status and sep)
        link.require(info.endswith(')'))
        status[name] = reason(name, info[:-1])
    link.require(status.keys() == CHILDREN.keys())
    result = f'TINUX_PLL univpll={status["univpll"]} mmpll={status["mmpll"]}'
    # Never lose the original refusal to a missing or damaged optional row.
    if len(snapshots) == 1 and snapshots[0][0] == 0:
        try:
            row = snapshots[0][1].decode('ascii')
            check_snapshot(status['univpll'], row)
            return result + '\n' + row
        except ValueError:
            pass
    return result


def read_new(fd, *, limit=512):
    for _ in range(limit):
        try:
            record = os.read(fd, 8192)
        except BlockingIOError:
            return
        link.require(record)
        yield record
    raise ValueError('too many records')


@contextmanager
def watch_pll():
    """A read-only cursor at the end of kmsg. Never mask a suspend error."""
    fd = None
    try:
        try:
            fd = os.open('/dev/kmsg', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            os.lseek(fd, 0, os.SEEK_END)
        except OSError:
            yield
            return
        try:
            yield
        except OSError as exc:
            if exc.errno == errno.EBUSY:
                try:
                    exc.pll = pll_line(read_new(fd))
                except (OSError, ValueError):
                    pass
            raise
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
