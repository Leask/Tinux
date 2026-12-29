"""Read fixed Tinux status events from one explicitly selected callout."""

import argparse
import fcntl
import os
from pathlib import Path
import re
import select
import termios
import time
import tty
from collections.abc import Iterator

STATES = {
    'DEBIAN_OK', 'FONT_16X32', 'FONT_DEFAULT', 'MAP_OK', 'MAP_INCOMPLETE',
    'LOCAL', 'PROMPT', 'END',
}
STATES.update(f'{action}_{name}' for action in ('ASK', 'OK', 'MISS')
              for name in ('T', 'SHIFT', 'ALT', 'SYM', 'LEFT'))
FRAMES = {b'TINUX2 ' + state.encode('ascii'): state for state in STATES}


UFS_FRAMES = {
    b'TINUX3 DEBIAN_77_OK': 'DEBIAN_77_OK',
    b'TINUX3 FINAL_77_OK': 'FINAL_77_OK',
}


RESCUE_STATES = (
    'ABSENT', 'LAYOUT_MISMATCH', 'INVENTORY_OK', 'NO_BTRFS_ID',
    'UNREADABLE', 'ROOT_MISSING', 'SWAP_MISSING', 'LAYOUT_OK',
)
RESCUE_FRAMES = {b'TINUX4 ' + s.encode('ascii'): s for s in RESCUE_STATES}


def events(fd: int, seconds: float = 600, *,
           ufs: bool = False, rescue: bool = False) -> Iterator[str]:
    """Never return unknown traffic, command text, or a partial frame."""
    if ufs and rescue:
        raise ValueError('Select one status protocol')
    states = RESCUE_FRAMES if rescue else (UFS_FRAMES if ufs else FRAMES)
    pending = bytearray()
    seen = set()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        left = max(0, end - time.monotonic())
        if not select.select([fd], [], [], min(left, 8))[0]:
            raise TimeoutError('Status heartbeat not observed')
        try:
            chunk = os.read(fd, 512)
        except BlockingIOError:
            continue
        if not chunk:
            raise OSError('Disconnected before session end')
        pending.extend(chunk)
        while b'\n' in pending:
            frame, _, pending = pending.partition(b'\n')
            state = states.get(bytes(frame))
            if state is None:
                raise ValueError('Unrecognized USB status')
            if rescue:
                yield state
                return
            if not ufs and not seen and state != 'DEBIAN_OK':
                continue
            if state not in seen:
                seen.add(state)
                yield state
            if state in ('END', 'FINAL_77_OK'):
                return
        if len(pending) > 40:
            raise ValueError('Oversize USB status')
    raise TimeoutError('Stopped waiting for the status channel')


def watch(port: Path, *, ufs: bool = False,
          rescue: bool = False) -> Iterator[str]:
    if not re.fullmatch(r'/dev/cu\.usbmodem[A-Za-z0-9._-]+', str(port)):
        raise ValueError('Choose an explicit macOS USB modem callout')
    fd = os.open(port, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY |
                 os.O_NOFOLLOW)
    try:
        fcntl.ioctl(fd, termios.TIOCEXCL)
        tty.setraw(fd, termios.TCSANOW)
        yield from events(fd, 25 if ufs or rescue else 600, ufs=ufs,
                          rescue=rescue)
    finally:
        os.close(fd)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('port', type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--ufs', action='store_true')
    group.add_argument('--rescue', action='store_true')
    args = parser.parse_args()
    for event in watch(args.port, ufs=args.ufs, rescue=args.rescue):
        print(event, flush=True)
