"""Bounded USB checks for the diskless lab. No port discovery or payload."""

from hashlib import sha256
import os
import re
import select
import time

# These fixed stages never include raw sysfs contents or exception details.
STAGES = (b'APU', b'POLICY', b'RTC', b'MODEM', b'HEALTH')
ROUNDS = 3


def require(ok):
    if not ok:
        raise ValueError('unexpected lab exchange')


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


def device(fd, token, checks, report=None):
    """Only a complete successful pass can reach the shipment protocol."""
    require(tuple(checks) == STAGES)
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
            except (OSError, ValueError):
                send(fd, b'NO\n')
                raise
            send(fd, b'OK\n')
        action = io(fd, 6, 15)
        if action == b'START\n':
            return True
        if action == b'BACK!\n':
            send(fd, b'BACK\n')
            expect(fd, b'ACK\n')
            return False
        require(action == b'AGAIN\n' and number + 1 < ROUNDS)
    raise ValueError('pass limit')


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
            expect(fd, b'OK\n', 130 if stage == b'APU' else 10)
    if shipment:
        send(fd, b'START\n')
        return
    send(fd, b'BACK!\n')
    expect(fd, b'BACK\n')
    send(fd, b'ACK\n')
