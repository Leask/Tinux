"""Explicit installation transport for an attended, trusted USB cable."""

import argparse
import fcntl
import os
from pathlib import Path
import re
import stat
import sys
import termios
import time
import tty
import uuid
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from usb_wire import (  # noqa: E402
    WIRE_LIMIT, expect, receive, sha, validate_hash, write_all,
)
from ufs_inventory import require  # noqa: E402


def transfer(fd: int, data: bytes, root_hash: str,
             consume: Callable[[], bytes]) -> None:
    """Consume permission only after the fresh challenge and payload match."""
    validate_hash(root_hash)
    require(4096 < len(data) <= WIRE_LIMIT, 'wire length')
    write_all(fd, b'TINUX5 HELLO\n', 5)
    expect(fd, f'TINUX5 READY {len(data)} {sha(data)}\n'.encode(), 25)
    write_all(fd, data, 100)
    expect(fd, f'TINUX5 VERIFIED {root_hash} '.encode(), 40)
    nonce = receive(fd, 36, 5).decode('ascii')
    expect(fd, b'\n', 5)
    require(str(uuid.UUID(nonce)) == nonce, 'boot challenge')
    token = consume()
    validate_hash(token.decode('ascii'))
    write_all(fd, f'TINUX5 ERASE {nonce}\n'.encode() + token, 5)


def consume_permit(path: Path) -> bytes:
    """The receipt survives a crash or an uncertain transfer. Never retry."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as src:
        info = os.fstat(src.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_size == 64 and
                info.st_uid == os.getuid() and info.st_nlink == 1 and
                not info.st_mode & 0o077, 'private permit required')
        token = src.read(65)
    validate_hash(token.decode('ascii'))
    with path.with_name(path.name + '.spent').open('xb') as receipt:
        receipt.write(b'Authorization attempted\n')
        receipt.flush()
        os.fsync(receipt.fileno())
    return token


def send(args: argparse.Namespace) -> None:
    require(args.erase_userdata and re.fullmatch(
        r'/dev/cu\.usbmodem[A-Za-z0-9._-]+', str(args.port)),
        'explicit Mac installer port and erase permission required')
    require(args.wire.is_file() and args.wire.stat().st_size <= WIRE_LIMIT,
            'expected bounded image')
    data = args.wire.read_bytes()
    require(sha(data) == args.wire_sha256, 'wire mismatch')
    fd = os.open(args.port, os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY |
                 os.O_NOFOLLOW)
    try:
        require(os.isatty(fd), 'not a terminal')
        fcntl.ioctl(fd, termios.TIOCEXCL)
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            transfer(fd, data, args.root_sha256,
                     lambda: consume_permit(args.permit))
            time.sleep(0.25)
        finally:
            try:
                termios.tcsetattr(fd, termios.TCSANOW, old)
            except termios.error:
                pass
    finally:
        os.close(fd)
    print('Erase permission sent. Verify completion on the phone.')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--erase-userdata', action='store_true', required=True)
    for arg in ('port', 'wire', 'permit'):
        cli.add_argument('--' + arg, type=Path, required=True)
    for arg in ('root-sha256', 'wire-sha256'):
        cli.add_argument('--' + arg, required=True)
    send(cli.parse_args())
