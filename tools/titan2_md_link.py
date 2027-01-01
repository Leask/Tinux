"""Bounded USB checks for the diskless lab. No port discovery or payload."""

from hashlib import sha256
import os
import re
import select
import time

# These fixed stages never include raw sysfs contents or exception details.
STAGES = (b'APU', b'POLICY', b'RTC', b'MODEM', b'HEALTH')
ROUNDS = 3
LEAVES = ('ven0', 'vde0', 'mm-proc-dormant')


def require(ok):
    if not ok:
        raise ValueError('unexpected lab exchange')


class LeafRefusal(ValueError):
    """One fixed status digit per leaf. Never include sysfs contents."""

    def __init__(self, flags):
        require(isinstance(flags, bytes) and
                re.fullmatch(b'[012345689acde]{3}', flags) and flags != b'000')
        self.flags = flags
        super().__init__('multimedia policy ' + flags.decode('ascii'))


def io(fd, size, timeout, output=None):
    end = time.monotonic() + timeout
    received = bytearray()
    while size:
        left = end - time.monotonic()
        require(left > 0)
        if output is None:
            require(select.select([fd], [], [], left)[0])
            chunk = os.read(fd, min(size, 65536))
            require(chunk)
            received.extend(chunk)
            size -= len(chunk)
        else:
            require(select.select([], [fd], [], left)[1])
            sent = os.write(fd, output)
            require(sent)
            output = output[sent:]
            size -= sent
    return received


def send(fd, frame):
    io(fd, len(frame), 5, frame)


def expect(fd, frame, timeout=10):
    require(io(fd, len(frame), timeout) == frame)


def hello(token):
    # A per-image correlation check on a trusted direct cable.
    require(re.fullmatch(b'[0-9a-f]{32}', token))
    return b'MD2 ' + sha256(token).hexdigest().encode('ascii') + b'\n'


def back(fd):
    send(fd, b'BACK\n')
    expect(fd, b'ACK\n')
    return False


def device(fd, token, checks, report=None, *, ready_gpu=False, timing=False):
    """Only a complete successful pass can reach the shipment protocol."""
    require(tuple(checks) == STAGES)
    require(type(ready_gpu) is bool)
    require(type(timing) is bool and (not timing or ready_gpu))
    if ready_gpu:
        ready_gpu_device(fd, token, timing=timing)
    expect(fd, b'MDCHK\n', 120)
    send(fd, hello(token))
    expect(fd, b'CHECK ' + token + b'\n')
    for number in range(ROUNDS):
        for stage in STAGES:
            if report is not None:
                report(stage.decode('ascii'))
            send(fd, stage + b'\n')
            try:
                checks[stage]()
            except LeafRefusal as exc:
                require(stage == b'POLICY')
                send(fd, b'PD\n' + exc.flags + b'\n')
                # Only a return to Fastboot is possible after refusal.
                action = io(fd, 6, 15)
                if action == b'BACK!\n':
                    return back(fd)
                raise
            except (OSError, ValueError):
                send(fd, b'NO\n')
                raise
            send(fd, b'OK\n')
        action = io(fd, 6, 15)
        if action == b'START\n':
            require(not ready_gpu or number == 1)
            return True
        if action == b'BACK!\n':
            return back(fd)
        require(not ready_gpu or number == 0)
        require(action == b'AGAIN\n' and number + 1 < ROUNDS)
    raise ValueError('pass limit')


def request_back(fd):
    send(fd, b'BACK!\n')
    expect(fd, b'BACK\n')
    send(fd, b'ACK\n')


def host(fd, token, report, *, rounds=1, shipment=False):
    """Use an already verified raw ACM fd. Never open a connection here."""
    require(type(rounds) is int and 1 <= rounds <= ROUNDS)
    require(type(shipment) is bool)
    greeting = hello(token)
    send(fd, b'MDCHK\n')
    expect(fd, greeting)
    send(fd, b'CHECK ' + token + b'\n')
    for number in range(rounds):
        if number:
            send(fd, b'AGAIN\n')
        for stage in STAGES:
            expect(fd, stage + b'\n')
            report(stage.decode('ascii'))
            reply = io(fd, 3, 130 if stage == b'APU' else 10)
            if stage == b'POLICY' and reply == b'PD\n':
                flags = bytes(io(fd, 3, 5))
                expect(fd, b'\n')
                refusal = LeafRefusal(flags)
                if shipment:
                    send(fd, b'STOP!\n')
                else:
                    request_back(fd)
                raise refusal
            require(reply == b'OK\n')
    if shipment:
        send(fd, b'START\n')
        return
    request_back(fd)


# Each diagnostic image accepts one fixed exchange. The report describes
# an uncorrelated retained console and cannot certify the preceding boot.
HISTORY = re.compile(rb'[01?]{11}')


STEP = re.compile(rb'(?:[0-9a-f]{4}|\?{4})')


def latch_host(fd, token):
    """Ask an existing passive lab for the probe step, then only BACK."""
    greeting = hello(token)
    send(fd, b'LATCH\n')
    expect(fd, b'SPM1 ' + greeting)
    send(fd, b'PROBE ' + token + b'\n')
    expect(fd, b'APU\n')
    expect(fd, b'STEP ', 130)
    code = bytes(io(fd, 4, 5))
    require(STEP.fullmatch(code))
    expect(fd, b'\n')
    request_back(fd)
    if code == b'????':
        return None
    return divmod(int(code, 16), 256)


def run_stages(fd, checks):
    for stage, check in checks.items():
        send(fd, stage + b'\n')
        check()
        send(fd, b'OK\n')


def expect_stages(fd):
    for stage in STAGES:
        expect(fd, stage + b'\n')
        expect(fd, b'OK\n', 130 if stage == b'APU' else 10)


# Read-only wired profile. Every field has a fixed width and alphabet.
# Probe CPU_PM_CTRL, mailbox 3, state 5 per CPU, MFG, watchdog, SPM step.
HANDOFF = re.compile(
    rb'([0-2][0-2][01]|\?{3}) ([01][0-9a-f][0-2][0-2][0-5]|\?{5}) '
    rb'([01?]{8}) ([0-9a-f][01?][01]) ([01?]{2}) ([0-9a-f]{4}|\?{4})')
HANDOFF_SIZE = len(b'??? ????? ???????? 3?0 ?? ????')


def handoff_device(fd, token, checks, snapshot):
    require(tuple(checks) == STAGES)
    expect(fd, b'UFSHP\n', 120)
    send(fd, b'UFS5 ' + hello(token))
    expect(fd, b'SNAPSHOT ' + token + b'\n')
    run_stages(fd, checks)
    row = snapshot()
    require(type(row) is bytes and HANDOFF.fullmatch(row))
    send(fd, b'PROBE ' + row + b'\n')
    expect(fd, b'BACK!\n', 15)
    return back(fd)


def handoff_host(fd, token):
    send(fd, b'UFSHP\n')
    expect(fd, b'UFS5 ' + hello(token))
    send(fd, b'SNAPSHOT ' + token + b'\n')
    expect_stages(fd)
    expect(fd, b'PROBE ')
    row = bytes(io(fd, HANDOFF_SIZE, 5))
    require(HANDOFF.fullmatch(row))
    expect(fd, b'\n')
    request_back(fd)
    return row


# Only the GPU comparison may request an interval after this exchange.
# Panthor bound, runtime suspended, single GPU consumer, domain off-0.
GPU_IDLE = b'1111'


def ready_gpu_device(fd, token, *, timing=False):
    """Separate diskless READY from all passive GPU and legacy MD trials."""
    require(type(timing) is bool)
    expect(fd, b'MDTIM\n' if timing else b'MDGPU\n', 120)
    send(fd, (b'TIM1 ' if timing else b'GPM1 ') + hello(token))


def ready_gpu_host(fd, token, *, timing=False):
    require(type(timing) is bool)
    send(fd, b'MDTIM\n' if timing else b'MDGPU\n')
    expect(fd, (b'TIM1 ' if timing else b'GPM1 ') + hello(token))


def gpu_device(fd, token, checks, snapshot):
    require(tuple(checks) == STAGES)
    expect(fd, b'UFSGP\n', 120)
    send(fd, b'UFS6 ' + hello(token))
    expect(fd, b'GPU-PM ' + token + b'\n')
    run_stages(fd, checks)
    flags = snapshot()
    require(type(flags) is bytes and re.fullmatch(rb'[01?]{4}', flags))
    send(fd, b'GPU ' + flags + b'\n')
    if flags != GPU_IDLE:
        expect(fd, b'BACK!\n', 15)
        return back(fd)
    expect(fd, b'RTC20\n', 15)
    send(fd, b'UNPLUG\n')


def gpu_host(fd, token, report):
    send(fd, b'UFSGP\n')
    expect(fd, b'UFS6 ' + hello(token))
    send(fd, b'GPU-PM ' + token + b'\n')
    expect_stages(fd)
    expect(fd, b'GPU ')
    flags = bytes(io(fd, 4, 5))
    require(re.fullmatch(rb'[01?]{4}', flags))
    expect(fd, b'\n')
    report(flags)
    if flags != GPU_IDLE:
        request_back(fd)
        return False
    send(fd, b'RTC20\n')
    expect(fd, b'UNPLUG\n')
    return True


def ufs_greeting(suspend, platform=False, serial=False):
    flags = suspend, platform, serial
    require(all(type(x) is bool for x in flags) and sum(flags) <= 1)
    if serial:
        return b'UFSSR\n', b'UFS4 '
    if platform:
        return b'UFSPL\n', b'UFS3 '
    if suspend:
        return b'UFSSP\n', b'UFS2 '
    return b'UFSID\n', b'UFS1 '


def ufs_connect(fd, token, suspend, platform=False, serial=False):
    command, reply = ufs_greeting(suspend, platform, serial)
    send(fd, command)
    expect(fd, reply + hello(token))


def ufs_host(fd, token, report, *, suspend=False, platform=False,
             serial=False):
    # Platform uses PMCHK / TEST. Timed profiles use LKRTC / RTC20.
    ufs_connect(fd, token, suspend, platform, serial)
    return platform_host(fd, token, report, passive=not platform)


def ufs_latch_host(fd, token):
    # On a separate diagnostic boot only. Never request an interval.
    ufs_connect(fd, token, True)
    return latch_host(fd, token)


def ufs_device(fd, token, checks, history, *, suspend=False, latch=None,
               platform=False, serial=False):
    command, reply = ufs_greeting(suspend, platform, serial)
    require(latch is None or suspend)
    expect(fd, command, 120)
    send(fd, reply + hello(token))
    return platform_device(fd, token, checks, history, passive=not platform,
                           latch=latch)


def platform_device(fd, token, checks, history, *, passive=False, latch=None):
    require(tuple(checks) == STAGES)
    require(type(passive) is bool)
    command = io(fd, 6, 120)
    if passive and latch is not None and command == b'LATCH\n':
        send(fd, b'SPM1 ' + hello(token))
        expect(fd, b'PROBE ' + token + b'\n')
        send(fd, b'APU\n')
        code = latch()
        require(type(code) is bytes and STEP.fullmatch(code))
        checks[b'APU']()
        checks[b'HEALTH']()
        send(fd, b'STEP ' + code + b'\n')
        expect(fd, b'BACK!\n', 15)
        return back(fd)
    require(command == (b'LKRTC\n' if passive else b'PMCHK\n'))
    send(fd, b'PM1 ' + hello(token))
    mode = b'LK-OWNED ' if passive else b'PLATFORM '
    expect(fd, mode + token + b'\n')
    row = history()
    require(type(row) is bytes and HISTORY.fullmatch(row))
    send(fd, b'OLD ' + row + b'\n')
    run_stages(fd, checks)
    expect(fd, b'RTC20\n' if passive else b'TEST\n', 15)
    send(fd, b'UNPLUG\n')


def platform_host(fd, token, report, *, passive=False):
    require(type(passive) is bool)
    send(fd, b'LKRTC\n' if passive else b'PMCHK\n')
    expect(fd, b'PM1 ' + hello(token))
    mode = b'LK-OWNED ' if passive else b'PLATFORM '
    send(fd, mode + token + b'\n')
    expect(fd, b'OLD ')
    row = bytes(io(fd, 11, 5))
    require(HISTORY.fullmatch(row))
    expect(fd, b'\n')
    report(row)
    expect_stages(fd)
    send(fd, b'RTC20\n' if passive else b'TEST\n')
    expect(fd, b'UNPLUG\n')


# Check-only protocol. No shipment action or arbitrary log strings.
# Index order on both sides of the direct cable, with one unknown slot.
CONSUMERS = ('audio-controller@11050000', 'usb0@11201000', 'syscon@14000000',
             'mutex@14001000', 'ovl@14002000', 'dsi@1401a000', 'smi@1401e000',
             'smi@1e801000', 'iommu@1e802000')
AUDIT_SIZE = 3 + 16 + 1 + len(CONSUMERS) + 1 + 3  # fields and spaces
EVENTS = re.compile(r'[0-9a-fx](?:[0-9a-fxUDE]{0,15}|[0-9a-fxUDE]{14}!)')


def validate_audit(row):
    """Check three leaves, MM_PROC events, provider sync and consumer slots."""
    require(isinstance(row, bytes) and len(row) == AUDIT_SIZE)
    match = re.fullmatch(
        rb'([012345689acde]{3}) ([0-9a-fxUDE!?_]{16}) ([01?]) ([.ap?]{10})',
        row)
    require(match is not None)
    flags, trace, synced, consumers = match.groups()
    trace = trace.rstrip(b'_')
    require(trace == b'?' or EVENTS.fullmatch(trace.decode('ascii')))
    return flags, trace, synced, consumers


def audit_device(fd, token, wait, snapshot):
    """Separate image mode. A valid exchange can only return to Fastboot."""
    expect(fd, b'PDCHK\n', 120)
    send(fd, hello(token))
    expect(fd, b'PROBE ' + token + b'\n')
    send(fd, b'APU\n')
    wait()
    row = snapshot()
    validate_audit(row)
    send(fd, b'PD3 ' + row + b'\n')
    expect(fd, b'BACK!\n', 15)
    return back(fd)


def audit_host(fd, token):
    """Use an already verified descriptor. No fallback to a shipment."""
    greeting = hello(token)
    send(fd, b'PDCHK\n')
    expect(fd, greeting)
    send(fd, b'PROBE ' + token + b'\n')
    expect(fd, b'APU\n')
    expect(fd, b'PD3 ', 130)
    fields = validate_audit(bytes(io(fd, AUDIT_SIZE, 5)))
    expect(fd, b'\n')
    request_back(fd)
    return fields
