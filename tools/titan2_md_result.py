"""One optional, read-only result on a trusted cable after unplugging."""

from contextlib import contextmanager
import errno
import os
import re
import time

import titan2_md_link as link
from titan2_md_names import CLOCKS
from titan2_md_sleep import DEVICE, MD_LINES

MAX_SIZE = 384
REQUEST = b'MDRESULT\n'
REJECT = re.compile(
    r'TINUX_REJECT (services|start|handshake|READY|alarm|SLEEP_20s|RESUMED)'
    r' line [1-9][0-9]{0,3} errno (?:0|[1-9][0-9]{0,3})')
SUCCESS = re.compile(
    r'md_state ready ccif_request released ccif_wakes [01]\n'
    r'md_entry (?:asleep|awake|unknown) md_sleep_ms '
    r'(?:unavailable|[1-9][0-9]{0,9})\n'
    r'entry_md ([a-z0-9,]+)\nwake_md ([a-z0-9,]+)\n'
    r'slept_ms ([0-9]{1,10})\n26m_off_ticks ([0-9]{1,10})\n'
    r'vcore_off_ticks ([0-9]{1,10})\ndeepest [01]\nTINUX_RAM_OK ready')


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


def validate(text):
    """Accept only the exact console summary, never logs or tracebacks."""
    link.require(0 < len(text) <= MAX_SIZE)
    first, _, extra = text.partition('\n')
    if REJECT.fullmatch(first):
        if first == text:
            return
        link.require(first.startswith('TINUX_REJECT SLEEP_20s ')
                     and first.endswith(' errno 16'))
        pll, sep, snapshot = extra.partition('\n')
        pair = re.fullmatch(r'TINUX_PLL univpll=(\w+) mmpll=(\w+)', pll)
        link.require(pair is not None and pair.groups() != ('off', 'off'))
        if sep:
            link.require(pair[1] == 'univpll_d5')
            d5_masks(snapshot)
        labels = {'off', 'driver_error', 'other_child', *OTHER.values()}
        for name, value in zip(CHILDREN, pair.groups(), strict=True):
            link.require(value in labels or value in CHILDREN[name])
        return
    match = SUCCESS.fullmatch(text)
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


def collect(fd, token):
    """Caller must verify the physical port and open an exclusive raw fd."""
    header = greeting(token)
    link.send(fd, REQUEST)
    link.expect(fd, header)
    link.send(fd, b'READ ' + token + b'\n')
    size = int.from_bytes(link.io(fd, 2, 5), 'big')
    link.require(0 < size <= MAX_SIZE)
    data = link.io(fd, size, 5)
    link.require(data.isascii())
    text = data.decode('ascii')
    validate(text)
    link.send(fd, b'ACK\n')
    return text


# Serlk fbb73db, clk-mt6878-topckgen.c. Only named direct children.
CHILDREN = {
    'univpll': set("""
        univpll_ck univpll_d2 univpll_d3 univpll_d4 univpll_d4_d2
        univpll_d4_d4 univpll_d4_d8 univpll_d5 univpll_d5_d2 univpll_d5_d4
        univpll_d5_d8 univpll_d5_d16 univpll_d6 univpll_d6_d2 univpll_d6_d4
        univpll_d6_d8 univpll_d6_d16 univpll_d7 univpll_d7_d2 uvpll192m_ck
        uvpll192m_d2 uvpll192m_d4 uvpll192m_d8 uvpll192m_d10 uvpll192m_d16
        uvpll192m_d32 usb20_192m_ck usb20_pll_d2 usb20_pll_d4
    """.split()),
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
        if line.startswith(b'TINUX_D5_'):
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
    if (status['univpll'] == 'univpll_d5' and len(snapshots) == 1
            and snapshots[0][0] == 0):
        try:
            row = snapshots[0][1].decode('ascii')
            d5_masks(row)
            return result + '\n' + row
        except ValueError:
            pass
    return result


def read_new(fd):
    for _ in range(512):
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
