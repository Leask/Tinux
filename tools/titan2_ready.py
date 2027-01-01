"""One CCCI start and suspend interval. No direct hardware control here."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
from typing import Protocol

import titan2_md_sleep as md


@contextmanager
def service(args: list[str | Path], *, uid: int | None = None,
            prepare: Callable[[], None] | None = None
            ) -> Iterator[subprocess.Popen]:
    """Receive one authenticated notification from this foreground child."""
    if (prepare is None) != (uid is None) or uid == 0:
        raise ValueError('helper identity')
    expected = (os.getuid(), os.getgid()) if uid is None else (uid, uid)
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        sock.bind(b'')  # Linux abstract autobind, no filesystem name to clean up
        address = '@' + sock.getsockname()[1:].decode('ascii')
        sock.settimeout(5)
        child = subprocess.Popen(
            args, env={'LC_ALL': 'C', 'NOTIFY_SOCKET': address},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, preexec_fn=prepare)
        try:
            body, info, flags, _ = sock.recvmsg(64, socket.CMSG_SPACE(12))
            creds = (socket.SOL_SOCKET, socket.SCM_CREDENTIALS,
                     struct.pack('3i', child.pid, *expected))
            if (flags or info != [creds] or body != b'READY=1'
                    or child.poll() is not None):
                raise ValueError('helper readiness')
            yield child
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
        if child.returncode:
            raise ValueError('helper exit')


@dataclass(frozen=True)
class Helpers:
    fs: subprocess.Popen
    rpc: subprocess.Popen

    def check(self) -> None:
        if self.fs.poll() is not None or self.rpc.poll() is not None:
            raise ValueError('helper exited')


@contextmanager
def services(root: Path, image: Path, *, fsd: Path, rpcd: Path,
             fs: str, rpc: str) -> Iterator[Helpers]:
    """Run in a dedicated unprivileged process with a RAM-only overlay."""
    if not os.getuid() or not os.geteuid() or fs == rpc:
        raise ValueError('service isolation')
    with ExitStack() as stack:
        left = stack.enter_context(service([fsd, '-r', root, '-d', fs]))
        # PTYs have no wake lock. Never disable it for a CCCI port.
        options = ['-L'] if re.fullmatch(r'/dev/pts/[0-9]+', rpc) else []
        right = stack.enter_context(service([rpcd, *options, '-m', image,
                                             '-d', rpc]))
        pair = Helpers(left, right)
        pair.check()
        yield pair
        pair.check()


def ports(text: str, *, fresh: bool, checked: bool) -> None:
    if checked:
        hif, = md.one(r'^hif (off|on)$', text)
        if hif != ('off' if fresh else 'on'):
            raise ValueError('unexpected HIF state')
    for name in ('fs', 'rpc'):
        label = '/dev/ccci_' + name + ':'
        lines = [s for s in text.splitlines() if s.startswith(label)]
        if len(lines) != 1:
            raise ValueError('CCCI port count')
        match = re.fullmatch(
            label + r' open, rx ([0-9]+) \(queued 0, full 0\) tx ([0-9]+)',
            lines[0])
        if not match or (fresh and any(map(int, match.groups()))):
            raise ValueError('CCCI port state')


NEEDS = ('module parameter power_ctrl=1', 'MD power domain attached',
         'topckgen regmap', 'CCIF reset', 'CCISM_MCU shared memory from LK',
         'md-vmodem-supply', 'md-vsram-supply', 'md-vdigrf-supply')


def state(text: str, expected: str, *, checked: bool) -> md.Snapshot:
    value = md.parse(text)
    if (value.state != expected or value.exceptions
            or value.request != 'released'):
        raise ValueError('CCCI state')
    if (sum(line.startswith('state:') for line in text.splitlines()) != 1
            or any(x.startswith('[MISS]') for x in text.splitlines())):
        raise ValueError('CCCI prerequisites')
    required = ('terminal on exception: yes' if checked
                else 'power off on exception: no')
    if md.one(r'^exceptions while running: 0, (.+)$', text) != (required,):
        raise ValueError('CCCI policy')
    prefixes = ('hs1 features:', 'runtime answer:', 'runtime data:')
    seen = [line for line in text.splitlines() if line.startswith(prefixes)]
    if expected == 'lk-owned':
        items = [line[5:].strip() for line in text.splitlines()
                 if line.startswith('[ok] ')]
        if len(items) != len(NEEDS) or any(
                item != key and not item.startswith(key + ' (')
                for item, key in zip(items, NEEDS)):
            raise ValueError('missing start checks')
        if seen or value.suspends or value.wakes:
            raise ValueError('stale handshake')
        return value
    if len(seen) != 3 or expected != 'ready':
        raise ValueError('incomplete handshake')
    for prefix in prefixes[:2]:
        payload, = md.one('^' + prefix +
                          r'((?: [0-9]{1,2}:0x[0-9a-f]{1,2})+)$', text)
        ids = [int(token.split(':')[0]) for token in payload.split()]
        if max(ids) >= 64 or ids != sorted(set(ids)):
            raise ValueError('invalid CCCI feature')
    size, = md.one(r'^runtime data: ([0-9]+) bytes$', text)
    if not 0 < int(size) <= 0x800:
        raise ValueError('runtime data size')
    return value


@dataclass(frozen=True)
class Result:
    modem: str
    slept_ms: int
    clock_ticks: int
    core_ticks: int
    deepest: bool
    entry_votes: tuple[str, ...]
    wake_votes: tuple[str, ...]


def modem_votes(record: str) -> tuple[str, ...]:
    """Export only MD resource labels confirmed by both register views."""
    md.votes(record, 'sample')
    return tuple(md.vote_groups(md.field(record, 'spm_honours')).get('md', ()))


def result(before: md.Snapshot, after: md.Snapshot, entry: str,
           wake: str, seq: int) -> Result:
    """READY and a returned suspend do not imply any deep residency."""
    if before.state != 'ready':
        raise ValueError('modem was not ready')
    return interval(before, after, entry, wake, seq)


def interval(before: md.Snapshot, after: md.Snapshot, entry: str,
             wake: str, seq: int, *, path: str = 'suspend') -> Result:
    """Validate the paired firmware records for either explicit profile."""
    if path != 'suspend' and (path != 'idle' or before.state != 'lk-owned'):
        raise ValueError('unexpected control path')
    return _measure(before, after, entry, wake, seq, path)


def _measure(before: md.Snapshot, after: md.Snapshot, entry: str,
             wake: str, seq: int, path: str) -> Result:
    def number(key: str) -> int:
        raw = md.field(wake, key)
        if not re.fullmatch('[0-9]{1,10}', raw):
            raise ValueError('invalid low power counter')
        return int(raw)

    if (before.state not in ('lk-owned', 'ready') or seq <= 0
            or md.field(entry, 'seq') != str(seq) or number('seq') != seq
            or md.field(wake, 'bl31_path') != path
            or number('abort_reason')):
        raise ValueError('unmatched suspend')
    report = md.compare(before, after)
    total = number('timer_out')
    elapsed = number('slept_ms')
    clock = number('26m_off_ticks')
    core = number('vcore_off_ticks')
    deep = number('deepest')
    if (not total or elapsed != total * 1000 // 32768
            or max(clock, core) > total or deep > 1):
        raise ValueError('inconsistent sleep counters')
    return Result(report, elapsed, clock, core, bool(deep),
                  modem_votes(entry), modem_votes(wake))


class Board(Protocol):
    """Backend owns UFS exclusion, wake IRQs and the synchronous start."""

    checked: bool

    def fsm(self) -> str: ...
    def queues(self) -> str: ...
    def start_guarded(self) -> None: ...
    def suspend_once(self) -> tuple[str, str, int]: ...


def trial(board: Board, pair: Helpers, *, ready_idle: bool = False) -> Result:
    """No blind retry, forced power-off, AT commands or network activation."""
    if type(ready_idle) is not bool:
        raise ValueError('invalid READY profile')
    checked = board.checked
    state(board.fsm(), 'lk-owned', checked=checked)
    ports(board.queues(), fresh=True, checked=checked)
    pair.check()
    board.start_guarded()
    pair.check()
    before = state(board.fsm(), 'ready', checked=checked)
    if before.suspends or before.wakes:
        raise ValueError('unexpected prior interval')
    ports(board.queues(), fresh=False, checked=checked)
    pair.check()
    entry, wake, seq = board.suspend_once()
    pair.check()
    after = state(board.fsm(), 'ready', checked=checked)
    ports(board.queues(), fresh=False, checked=checked)
    pair.check()
    if ready_idle:
        return _measure(before, after, entry, wake, seq, 'idle')
    return result(before, after, entry, wake, seq)
