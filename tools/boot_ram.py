"""Test a verified ext4 root streamed into RAM on an offline arm64 QEMU VM."""

import argparse
import gzip
import hashlib
import io
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import tarfile

TOOLS = Path(__file__).resolve().parent
ROOT_SIZE = 1 << 30
WIRE_LIMIT = 256 << 20
PROGRAMS = ('head', 'timeout', 'sha256sum', 'stat', 'gzip', 'cp', 'stty')
HELPERS = [f'usr/bin/{name}' for name in PROGRAMS]
HELPERS.append('usr/lib/aarch64-linux-gnu/libattr.so.1')
FAILURES = {
    'corrupt': b'digest',
    'short': b'transport',
    'disk': b'storage',
    'config': b'config',
}
REASONS = {
    'corrupt': b'Root digest mismatch',
    'short': b'Stream length mismatch',
    'disk': b'Unexpected block node vda',
    'config': b'Kernel config digest mismatch',
}
PROOF = b'TINUX_RAM_OK trixie aarch64 systemd tmpfs no-loop no-swap'
CMDLINE = (
    'console=ttyAMA0 rdinit=/tinux-init panic=1 noresume '
    'systemd.gpt_auto=0 systemd.swap=0 systemd.show_status=1 '
    'systemd.default_standard_output=journal+console '
    'systemd.run="/bin/sh /run/tinux/proof" '
    'systemd.run_success_action=poweroff systemd.run_failure_action=poweroff'
)

# A separate preparation VM copies a few coreutils and gzip from the
# trusted filesystem. Never include this script in the RAM boot initrd.
PREPARE = b"""#!/bin/sh
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
trap 'poweroff -f' 0
mkdir -p /dev /sys /proc /root
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys
if [ ! -e /sys/bus/virtio/drivers/virtio_blk ]; then
    modprobe virtio_blk
fi
test "$(cat /sys/block/vda/ro)" = 1
test -c /dev/vport0p1
mount -t ext4 -o ro,noload /dev/vda /root
chroot /root /usr/bin/tar -chf - %s > /dev/vport0p1
umount /root
echo TINUX_TOOLS_OK
""" % b' '.join(name.encode() for name in HELPERS)


def check_file(path: Path, expected: str) -> None:
    if not path.is_file():
        raise ValueError('Expected a regular file')
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
            raise ValueError(f'Unexpected SHA-256 for {path.name}')


def newc(files: dict[str, bytes]) -> bytes:
    """Small Linux initramfs extension, regular files only, owned by root."""
    out = bytearray()
    for inode, (name, data) in enumerate(
            [*files.items(), ('TRAILER!!!', b'')], start=1):
        label = name.encode('ascii') + b'\0'
        fields = (inode, stat.S_IFREG | 0o700, 0, 0, 1, 0, len(data),
                  0, 0, 0, 0, len(label), 0)
        out.extend(b'070701')
        out.extend(''.join(f'{n:08x}' for n in fields).encode('ascii'))
        out.extend(label)
        out.extend(b'\0' * (-len(out) % 4))
        out.extend(data)
        out.extend(b'\0' * (-len(out) % 4))
    return bytes(out)


def extend(base: Path, target: Path, files: dict[str, bytes]) -> None:
    original = base.read_bytes()
    with target.open('xb') as dest:
        dest.write(original)
        dest.write(b'\0' * (-len(original) % 4))
        dest.write(newc(files))


def binaries(path: Path) -> dict[str, bytes]:
    """Read named regular files only. Never unpack a guest archive on disk."""
    needed = set(HELPERS)
    data = {}
    with tarfile.open(path, 'r:') as archive:
        for entry in archive:
            if (entry.name not in needed or not entry.isfile()
                    or not 0 < entry.size < 2 << 20):
                raise ValueError('Unexpected helper archive entry')
            needed.remove(entry.name)
            with archive.extractfile(entry) as fp:
                data[entry.name] = fp.read()
    if needed:
        raise ValueError('Incomplete helper archive')
    return data


def payload(root: Path, corrupt: bool) -> bytes:
    """Compress in memory, optionally changing one byte before compression."""
    buf = io.BytesIO()
    with root.open('rb') as src, gzip.GzipFile(
            fileobj=buf, mode='wb', compresslevel=1, mtime=0) as dest:
        while chunk := src.read(1 << 20):
            if corrupt:
                chunk = bytes([chunk[0] ^ 1]) + chunk[1:]
                corrupt = False
            dest.write(chunk)
            if buf.tell() > WIRE_LIMIT:
                raise ValueError('Compressed payload too large')
    if not 0 < buf.tell() <= WIRE_LIMIT:
        raise ValueError('Invalid payload size')
    return buf.getvalue()


def qemu(kernel: Path, initrd: Path | None, port: str | None,
         args: str) -> list[str]:
    command = [
        'qemu-system-aarch64', '-machine', 'virt,accel=hvf',
        '-cpu', 'host', '-smp', '2', '-m', '3072', '-nodefaults',
        '-display', 'none', '-monitor', 'none', '-serial', 'stdio',
        '-no-reboot', '-nic', 'none', '-kernel', str(kernel),
    ]
    if initrd is not None:
        command.extend(['-initrd', str(initrd)])
    command.extend(['-append', args])
    if port is not None:
        command.extend([
            '-device', 'virtio-serial-pci', '-chardev', port,
            '-device', 'virtserialport,chardev=stream,name=tinux.stream',
        ])
    return command


def prepare(args: argparse.Namespace) -> dict[str, bytes]:
    initrd = args.out / 'prepare.img'
    archive = args.out / 'helpers.tar'
    extend(args.initrd, initrd, {'tinux-init': PREPARE})
    command = qemu(args.kernel, initrd, f'file,id=stream,path={archive}',
                   'console=ttyAMA0 rdinit=/tinux-init panic=1')
    command.extend([
        '-drive', f'if=virtio,format=raw,readonly=on,file={args.rootfs}',
    ])
    log = args.out / 'prepare.log'
    with log.open('xb') as output:
        subprocess.run(command, check=True, stdin=subprocess.DEVNULL,
                       stdout=output, stderr=subprocess.STDOUT, timeout=30)
    evidence = log.read_bytes()
    if (b'TINUX_TOOLS_OK' not in evidence.splitlines()
            or b'Kernel panic' in evidence or b'Power down' not in evidence):
        raise RuntimeError('Could not export tools. See prepare.log')
    return binaries(archive)


def check_ram_log(log: bytes, case: str, pinned: bool = False) -> None:
    clean = re.sub(rb'\x1b\[[0-9;?]*[a-zA-Z]', b'', log.replace(b'\r', b''))
    lines = [line.split(b']: ', 1)[-1] for line in clean.splitlines()]
    events = [line for line in lines if line.startswith(b'TINUX_')]
    expected = [b'TINUX_RECEIVING', b'TINUX_RECEIVED']
    if case in ('disk', 'config'):
        expected = []
    elif case == 'short':
        expected = expected[:1]
    if case == 'local':
        if not pinned:
            raise ValueError('Local console test needs a pinned config')
        expected = [b'TINUX_LOCAL_VT_1', b'TINUX_LOCAL_VT_2']
        if (b'Unexpected block node' in clean or b'using dummy_hcd' in clean
                or b'ttyACM0: USB ACM' in clean
                or clean.find(b'Power down') < clean.find(expected[-1])):
            raise RuntimeError('Unexpected local console evidence')
    elif case in FAILURES:
        if REASONS[case] not in lines:
            raise RuntimeError('Unexpected reason for guest rejection')
        expected.append(b'TINUX_REJECT ' + FAILURES[case])
    elif case == 'ok':
        expected.extend([b'TINUX_HASH_OK', b'TINUX_DETACHED',
                         b'TINUX_HANDOFF', PROOF])
    else:
        raise ValueError('Unknown test')
    if case == 'config' and not pinned:
        raise ValueError('Config fault requires a pinned config')
    if pinned and case != 'config':
        expected.insert(0, b'TINUX_CONFIG_OK')
    if (events != expected or b'Kernel panic' in clean
            or (case == 'ok' and b'Unexpected block node' in clean)
            or b'Power down' not in clean
            or b'Not all loop devices detached' in clean
            or (case != 'ok' and b'EXT4-fs (' in clean)):
        raise RuntimeError(f'Unexpected {case} boot evidence. See serial.log')


def expect_status(channel: socket.socket, message: bytes) -> None:
    """Read one small, exact frame. The sender must not race enumeration."""
    want = message + b'\n'
    got = bytearray()
    while len(got) < len(want):
        part = channel.recv(len(want) - len(got))
        if not part:
            raise RuntimeError('Missing USB status')
        got.extend(part)
    if got != want:
        raise RuntimeError('Unexpected USB status')


def send_acm(channel: socket.socket, data: bytes, case: str) -> None:
    """Exchange fixed status frames with the guest's simulated USB host."""
    channel.settimeout(20)
    expect_status(channel, f'READY {len(data)}'.encode())
    channel.settimeout(110)
    if case == 'short':
        channel.sendall(data[:4096])
        channel.shutdown(socket.SHUT_WR)
        return
    channel.sendall(data)
    expect_status(channel, b'REJECT' if case == 'corrupt' else b'VERIFIED')


def check_acm_log(log: bytes, case: str, size: int) -> None:
    """Require actual status round trips through the guest's USB host."""
    messages = [s for s in log.splitlines() if s.startswith(b'ACM_HOST ')]
    wanted = []
    if case not in ('config', 'disk'):
        wanted.append(f'ACM_HOST READY {size}'.encode())
        if case == 'short':
            wanted.append(b'ACM_HOST DISCONNECT')
        else:
            wanted.extend([b'ACM_HOST REJECT' if case == 'corrupt'
                           else b'ACM_HOST VERIFIED', b'ACM_HOST UNBOUND'])
    if messages != wanted:
        raise RuntimeError('Unexpected USB status. See serial.log')


def boot(args: argparse.Namespace, files: dict[str, bytes]) -> None:
    local = args.case == 'local'
    data = b'' if local else payload(args.rootfs, args.case == 'corrupt')
    config = args.config_sha256 or '-'
    if args.case == 'config':
        config = ('0' if config[0] != '0' else '1') + config[1:]
    manifest = f'{len(data)} {ROOT_SIZE} {args.sha256} {config}\n'
    initrd = args.out / 'ram.img'
    if local:
        files['tinux-local'] = b'1'
    if args.acm:
        files['tinux-acm'] = (TOOLS / 'acm_loop.sh').read_bytes()
    extend(args.initrd, initrd, {
        **files,
        'tinux-init': (TOOLS / 'ram_init.sh').read_bytes(),
        'tinux-proof': (TOOLS / 'ram_proof.sh').read_bytes(),
        'tinux-manifest': manifest.encode('ascii'),
    })
    print(f'Initrd {initrd.stat().st_size} bytes, stream {len(data)} bytes',
          flush=True)
    log = args.out / 'serial.log'
    if local:
        # No disk, network, USB relay or host data port in the test VM.
        cmd = qemu(args.kernel, initrd, None, CMDLINE)
        with log.open('xb') as output:
            subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=output,
                           stderr=subprocess.STDOUT, timeout=45, check=True)
        check_ram_log(log.read_bytes(), 'local', pinned=True)
        return
    size = len(data)
    sender, receiver = socket.socketpair()
    with sender, receiver, log.open('xb') as output:
        fd = receiver.fileno()
        command = qemu(args.kernel, initrd, f'socket,id=stream,fd={fd}',
                       CMDLINE)
        if args.case == 'disk':
            dummy = args.out / 'dummy.raw'
            with dummy.open('xb') as stream:
                stream.truncate(1 << 20)
            command.extend([
                '-drive', f'if=virtio,format=raw,readonly=on,file={dummy}',
            ])
        with subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=output,
                stderr=subprocess.STDOUT, pass_fds=(fd,)) as vm:
            receiver.close()
            try:
                sender.settimeout(110)
                if args.case not in ('disk', 'config'):
                    try:
                        if args.acm:
                            send_acm(sender, data, args.case)
                        else:
                            if args.case == 'short':
                                data = data[:4096]
                            sender.sendall(data)
                            sender.shutdown(socket.SHUT_WR)
                    except (BrokenPipeError, ConnectionResetError) as exc:
                        raise RuntimeError(
                            'Guest closed the stream. Review serial.log'
                        ) from exc
                if vm.wait(timeout=130) != 0:
                    raise RuntimeError('QEMU failed. See serial.log')
            finally:
                if vm.poll() is None:
                    vm.kill()
    evidence = log.read_bytes()
    check_ram_log(evidence, args.case, bool(args.config_sha256))
    if args.acm:
        check_acm_log(evidence, args.case, size)


def run(args: argparse.Namespace) -> None:
    for name in ('kernel', 'initrd', 'rootfs', 'out'):
        path = getattr(args, name).resolve()
        if TOOLS.parent in (path, *path.parents) or ',' in str(path):
            raise ValueError('Use external paths without commas')
        setattr(args, name, path)
    if args.config_sha256 is not None and not re.fullmatch(
            r'[a-f0-9]{64}', args.config_sha256):
        raise ValueError('Expected a SHA-256 of the resolved kernel config')
    if args.case == 'local' and (args.acm or not args.config_sha256):
        raise ValueError('Local test requires a pinned kernel and no ACM')
    if args.acm and not args.config_sha256:
        raise ValueError('The USB simulation requires a pinned kernel')
    if args.case == 'config' and args.config_sha256 is None:
        raise ValueError('Pass --config-sha256 for this fault test')
    check_file(args.kernel, args.kernel_sha256)
    check_file(args.initrd, args.initrd_sha256)
    check_file(args.rootfs, args.sha256)
    if args.rootfs.stat().st_size != ROOT_SIZE:
        raise ValueError('Expected a 1 GiB root filesystem')
    args.out.mkdir(mode=0o700)
    os.environ.update(TMPDIR=str(args.out), XDG_CACHE_HOME=str(args.out))
    files = prepare(args)
    boot(args, files)
    check_file(args.rootfs, args.sha256)
    print(f'PASS {args.case}, verified serial evidence and unchanged base')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('rootfs', 'kernel', 'initrd', 'out'):
        parser.add_argument(name, type=Path)
    for name in ('sha256', 'kernel-sha256', 'initrd-sha256'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--config-sha256', help='Require built-in drivers '
                        'and verify /proc/config.gz before receiving data')
    parser.add_argument('--acm', action='store_true',
                        help='Route the transfer through dummy_hcd and ACM')
    parser.add_argument('--case', choices=['ok', 'local', *FAILURES], default='ok')
    os.umask(0o077)
    run(parser.parse_args())
