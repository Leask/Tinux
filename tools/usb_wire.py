"""Build a Tinux RAM receiver or transfer a verified payload over USB ACM."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import select
import socket
import subprocess
import sys
import termios
import time
import tty

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boot_ram import (  # noqa: E402
    CMDLINE, PROOF, ROOT_SIZE, TOOLS, WIRE_LIMIT, check_file, check_ram_log,
    extend, payload, prepare, qemu,
)

HELLO = b'TINUX1 HELLO\n'
ACK = b'TINUX1 ACK\n'
NO_GETTY = ' systemd.getty_auto=no systemd.mask=getty@tty1.service'
KEY_FLAGS = NO_GETTY + ' tinux.keytest=1'
CONSOLE_FLAGS = (NO_GETTY + ' systemd.mask=serial-getty@ttyGS0.service'
                 ' tinux.console=1')
KEYS = {'key-ok': 't', 'key-wrong': 'q'}
CASES = ('ok', 'short', 'corrupt', 'bad-ack', 'board', *KEYS)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_hash(value: str) -> None:
    if not re.fullmatch('[a-f0-9]{64}', value):
        raise ValueError('Expected lowercase SHA-256')


def write_all(fd: int, data: bytes, seconds: int) -> None:
    pending = memoryview(data)
    end = time.monotonic() + seconds
    while pending:
        left = end - time.monotonic()
        if left <= 0 or not select.select([], [fd], [], left)[1]:
            raise TimeoutError('USB write timed out')
        try:
            count = os.write(fd, pending[:65536])
        except BlockingIOError:
            continue
        if not count:
            raise OSError('Disconnected during transfer')
        pending = pending[count:]


def receive(fd: int, length: int, seconds: int,
            prefix: bytes | None = None) -> bytes:
    end = time.monotonic() + seconds
    got = bytearray()
    while len(got) < length:
        left = end - time.monotonic()
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            raise TimeoutError('USB response timed out')
        try:
            chunk = os.read(fd, length - len(got))
        except BlockingIOError:
            continue
        if not chunk:
            raise OSError('Disconnected during handshake')
        got.extend(chunk)
        if prefix is not None and not prefix.startswith(got):
            raise ValueError('Unexpected USB response')
    return bytes(got)


def expect(fd: int, frame: bytes, seconds: int) -> None:
    receive(fd, len(frame), seconds, frame)


def transfer(fd: int, data: bytes, root_hash: str, case: str = 'ok') -> None:
    """Use a nonblocking descriptor. Faults are only exposed to the VM."""
    validate_hash(root_hash)
    if not 4096 < len(data) <= WIRE_LIMIT:
        raise ValueError('Unexpected payload size')
    write_all(fd, HELLO, 5)
    expect(fd, f'TINUX1 READY {len(data)} {sha(data)}\n'.encode(), 25)
    if case == 'short':
        write_all(fd, data[:4096], 10)
        return
    if case == 'corrupt':
        data = bytes([data[0] ^ 1]) + data[1:]
    write_all(fd, data, 100)
    if case == 'corrupt':
        expect(fd, b'TINUX1 REJECT\n', 10)
        write_all(fd, ACK, 5)
        return
    expect(fd, f'TINUX1 VERIFIED {root_hash}\n'.encode(), 40)
    write_all(fd, ACK if case != 'bad-ack' else b'TINUX1 BAD\n', 5)


def send(args: argparse.Namespace) -> None:
    """Use an explicit macOS callout device. Never enumerate or auto-open."""
    validate_hash(args.root_hash)
    if not re.fullmatch(r'/dev/cu\.usbmodem[A-Za-z0-9._-]+', str(args.port)):
        raise ValueError('Choose an explicit macOS USB modem callout device')
    if not args.wire.is_file() or args.wire.stat().st_size > WIRE_LIMIT:
        raise ValueError('Expected a bounded regular file')
    data = args.wire.read_bytes()
    if sha(data) != args.wire_hash:
        raise ValueError('Unexpected wire image')
    flags = os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY | os.O_NOFOLLOW
    fd = os.open(args.port, flags)
    try:
        if not os.isatty(fd):
            raise ValueError('Expected a terminal')
        fcntl.ioctl(fd, termios.TIOCEXCL)
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            transfer(fd, data, args.root_hash)
            time.sleep(0.25)
        finally:
            try:
                termios.tcsetattr(fd, termios.TCSANOW, old)
            except termios.error:
                pass  # The receiver unbinds after the final acknowledgement.
    finally:
        os.close(fd)
    print('Root verified by receiver. Handoff and PID 1 still unconfirmed.')


def check_evidence(log: bytes, case: str) -> None:
    events = [s for s in log.splitlines() if s.startswith(b'TINUX_')]
    start = [b'TINUX_CONFIG_OK', b'TINUX_RECEIVING']
    if case == 'board':
        wanted = start + [b'TINUX_REJECT board']
    else:
        start.extend([b'TINUX_USB_BIND', b'TINUX_USB_WAIT'])
        if b'using dummy_hcd' not in log or b'ttyACM0: USB ACM' not in log:
            raise RuntimeError('Missing simulated USB enumeration')
        if case == 'short':
            if b'RELAY_DISCONNECTED' not in log or b'Stream length mismatch' not in log:
                raise RuntimeError('Missing link interruption evidence')
            wanted = start + [b'TINUX_REJECT transport']
        elif case == 'corrupt':
            if b'Wire digest mismatch' not in log:
                raise RuntimeError('Missing compressed payload check')
            wanted = start + [b'TINUX_REJECT wire']
        else:
            start.extend([b'TINUX_USB_WIRE_OK', b'TINUX_RECEIVED',
                          b'TINUX_HASH_OK'])
            if case == 'bad-ack':
                wanted = start + [b'TINUX_REJECT ack']
            elif case == 'ok':
                wanted = start + [b'TINUX_USB_UNBOUND', b'TINUX_DETACHED',
                                  b'TINUX_HANDOFF']
                vt = b'TINUX_VT_OK tty1 readback'
                if log.count(vt) != 1 or not (
                        0 <= log.find(PROOF) < log.find(vt) < log.find(b'Power down')):
                    raise RuntimeError('Missing post-handoff VT readback')
                stripped = b'\n'.join(
                    s for s in log.splitlines()
                    if not s.startswith(b'TINUX_USB_') and vt not in s
                )
                check_ram_log(stripped, 'ok', pinned=True)
            else:
                raise ValueError('Unknown case')
    if case != 'ok' and (b'TINUX_VT_OK' in log or PROOF in log):
        raise RuntimeError('Unexpected handoff during rejection')
    if (events != wanted or b'Power down' not in log
            or b'Kernel panic' in log
            or (case != 'ok' and b'EXT4-fs (' in log)):
        raise RuntimeError('Unexpected USB boot evidence. Inspect serial.log')


def check_keyboard(log: bytes, case: str) -> None:
    """Require one answer after the prompt and before shutdown."""
    result = b'KEYBOARD OK' if KEYS[case] == 't' else b'T NOT CONFIRMED'
    prompt = b'Keyboard check ready'
    prefix = b'Keyboard check result '
    start = log.find(b'TINUX_VT_OK tty1 readback')
    if (log.count(prompt) != 1 or log.count(prefix) != 1 or not
            0 <= start < log.find(prompt) < log.find(prefix + result)
            < log.find(b'Power down')):
        raise RuntimeError('Unexpected keyboard result')


def press_key(sock: socket.socket, log: Path, key: str) -> None:
    """Send one synthetic key to the isolated guest after its tty1 prompt."""
    end = time.monotonic() + 32
    while b'Keyboard check ready' not in log.read_bytes():
        if time.monotonic() >= end:
            raise TimeoutError('Guest did not request a key')
        time.sleep(0.1)
    sock.settimeout(4)
    with sock.makefile('rb') as replies:
        if 'QMP' not in json.loads(replies.readline()):
            raise RuntimeError('Missing QEMU monitor greeting')

        def execute(command: str, **args: object) -> None:
            request = {'execute': command, 'arguments': args}
            sock.sendall(json.dumps(request).encode() + b'\n')
            for line in replies:
                reply = json.loads(line)
                if 'event' in reply:
                    continue
                if 'return' in reply:
                    return
                break
            raise RuntimeError('QEMU rejected a monitor command')

        execute('qmp_capabilities')
        for down in (True, False):
            data = {'down': down, 'key': {'type': 'qcode', 'data': key}}
            execute('input-send-event', events=[{'type': 'key', 'data': data}])
            time.sleep(0.2)


def run_vm(args: argparse.Namespace, image: Path, data: bytes) -> None:
    log = args.out / 'serial.log'
    tx, rx = socket.socketpair()
    key = KEYS.get(args.case)
    case = 'ok' if key else args.case
    monitor, guest = socket.socketpair()
    with tx, rx, monitor, guest, log.open('xb') as stream:
        tx.setblocking(False)
        fd = rx.fileno()
        flags = CMDLINE + KEY_FLAGS if key else CMDLINE
        if getattr(args, 'console_helper', None):
            flags += CONSOLE_FLAGS
        cmd = qemu(args.kernel, image, f'socket,id=stream,fd={fd}', flags)
        fds = [fd]
        if key:
            fds.append(guest.fileno())
            cmd.extend([
                '-device', 'qemu-xhci,id=xhci',
                '-device', 'usb-kbd,bus=xhci.0',
                '-chardev', f'socket,id=keys,fd={guest.fileno()}',
                '-mon', 'chardev=keys,mode=control',
            ])
        with subprocess.Popen(cmd, pass_fds=fds, stdin=subprocess.DEVNULL,
                              stdout=stream, stderr=subprocess.STDOUT) as vm:
            rx.close()
            guest.close()
            try:
                if case != 'board':
                    transfer(tx.fileno(), data, args.sha256, case)
                if key:
                    press_key(monitor, log, key)
                if vm.wait(timeout=50) != 0:
                    raise RuntimeError('QEMU failed')
            finally:
                if vm.poll() is None:
                    vm.kill()
    report = log.read_bytes()
    check_evidence(report, case)
    if key:
        check_keyboard(report, args.case)


def console_files(helper: Path, digest: str) -> dict[str, bytes]:
    """Include the local terminal only for an explicit lab build."""
    helper = helper.resolve(strict=True)
    if TOOLS.parent in helper.parents or helper.stat().st_size > 1 << 20:
        raise ValueError('Choose a small external console helper')
    validate_hash(digest)
    binary = helper.read_bytes()
    if (sha(binary) != digest or binary[:6] != b'\x7fELF\x02\x01'
            or binary[18:20] != b'\xb7\0'):
        raise ValueError('Expected a verified AArch64 console helper')
    return {
        'tinux-console': binary,
        'tinux-guest': (TOOLS / 'tty_guest.sh').read_bytes(),
        'tinux-proof': ((TOOLS / 'ram_proof.sh').read_bytes() + b'\n'
                        + (TOOLS / 'tty_session.sh').read_bytes()),
    }


def build(args: argparse.Namespace) -> None:
    for key in ('rootfs', 'kernel', 'initrd', 'out'):
        path = getattr(args, key).resolve()
        if TOOLS.parent in (path, *path.parents) or ',' in str(path):
            raise ValueError('Use external paths without commas')
        setattr(args, key, path)
    check_file(args.rootfs, args.sha256)
    check_file(args.kernel, args.kernel_sha256)
    check_file(args.initrd, args.initrd_sha256)
    validate_hash(args.config_sha256)
    if args.rootfs.stat().st_size != ROOT_SIZE:
        raise ValueError('Expected a 1 GiB root image')
    args.out.mkdir(mode=0o700)
    os.environ['TMPDIR'] = str(args.out)
    extras = {}
    if args.console_helper or args.console_sha256:
        if not (args.case == 'board' and args.console_helper
                and args.console_sha256):
            raise ValueError('Console needs board mode and both inputs')
        extras = console_files(args.console_helper, args.console_sha256)
    files = prepare(args)
    data = payload(args.rootfs, False)
    digest = sha(data)
    manifest = (f'{len(data)} {ROOT_SIZE} {args.sha256} '
                f'{args.config_sha256} {digest}\n')
    files.update({
        'tinux-init': (TOOLS / 'ram_init.sh').read_bytes(),
        'tinux-proof': ((TOOLS / 'ram_proof.sh').read_bytes() + b'\n'
                        + (TOOLS / 'vt_proof.sh').read_bytes()),
        'tinux-usb': (TOOLS / 'usb_target.sh').read_bytes(),
        'tinux-manifest': manifest.encode(),
    })
    files.update(extras)
    if args.case != 'board':
        files['tinux-relay'] = (TOOLS / 'usb_relay.sh').read_bytes()
    else:
        (args.out / 'root.ext4.gz').write_bytes(data)
        (args.out / 'wire.txt').write_text(manifest)
    if args.case == 'short':
        files['tinux-cut'] = b'1'
    image = args.out / 'receiver.img'
    extend(args.initrd, image, files)
    print('Wire', len(data), digest, 'initrd', sha(image.read_bytes()),
          flush=True)
    run_vm(args, image, data)
    check_file(args.rootfs, args.sha256)
    if args.case == 'board':
        print('PASS board receiver rejected virtual hardware before USB')
    else:
        print('PASS virtual USB', args.case)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    lab = commands.add_parser('lab')
    for name in ('rootfs', 'kernel', 'initrd', 'out'):
        lab.add_argument(name, type=Path)
    for name in ('sha256', 'kernel-sha256', 'initrd-sha256', 'config-sha256'):
        lab.add_argument('--' + name, required=True)
    lab.add_argument('--case', choices=CASES, required=True)
    lab.add_argument('--console-helper', type=Path)
    lab.add_argument('--console-sha256')
    lab.set_defaults(run=build)
    client = commands.add_parser('send')
    client.add_argument('port', type=Path)
    client.add_argument('wire', type=Path)
    client.add_argument('--wire-hash', required=True)
    client.add_argument('--root-hash', required=True)
    client.set_defaults(run=send)
    os.umask(0o077)
    opts = parser.parse_args()
    opts.run(opts)
