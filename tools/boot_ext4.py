"""Boot a raw trixie root through a throwaway QEMU overlay on Apple Silicon."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess

CMDLINE = (
    'console=ttyAMA0 root=/dev/vda rootfstype=ext4 rw rootwait '
    'systemd.gpt_auto=0 systemd.show_status=1 '
    'systemd.default_standard_output=journal+console '
    'systemd.run="/usr/bin/cat /etc/os-release /proc/1/comm" '
    'systemd.run_success_action=poweroff systemd.run_failure_action=poweroff'
)


def verify(file: Path, expected: str) -> None:
    if not file.is_file():
        raise ValueError('Only regular root filesystem images are supported')
    with file.open('rb') as fp:
        if hashlib.file_digest(fp, 'sha256').hexdigest() != expected:
            raise ValueError('Unexpected rootfs SHA-256')


def check_log(log: bytes) -> None:
    clean = re.sub(rb'\x1b\[[0-9;?]*[a-zA-Z]', b'', log.replace(b'\r', b''))
    if (b'VERSION_CODENAME=trixie' not in clean
            or not re.search(rb'(?m)(?:^|\]: )systemd$', clean)
            or b'Power down' not in clean):
        raise RuntimeError('Missing guest checks. Review serial.log')


def run(args: argparse.Namespace) -> None:
    root = args.rootfs.resolve(strict=True)
    verify(root, args.sha256)
    out = args.out.resolve()
    if Path(__file__).resolve().parents[1] in (out, *out.parents):
        raise ValueError('Use a new output directory outside the project')
    if ',' in str(out):
        raise ValueError('Comma in QEMU image path')
    out.mkdir(mode=0o700)
    overlay = out / 'session.qcow2'
    env = dict(os.environ, TMPDIR=str(out), XDG_CACHE_HOME=str(out / 'cache'))
    subprocess.run([
        'qemu-img', 'create', '-q', '-f', 'qcow2', '-F', 'raw',
        '-b', str(root), str(overlay),
    ], check=True, env=env)
    log = out / 'serial.log'
    with log.open('xb') as stream:
        subprocess.run([
            'qemu-system-aarch64', '-machine', 'virt,accel=hvf',
            '-cpu', 'host', '-smp', '2', '-m', '1536', '-display', 'none',
            '-monitor', 'none', '-serial', 'stdio', '-no-reboot', '-nic',
            'none', '-kernel', str(args.kernel.resolve(strict=True)),
            '-initrd', str(args.initrd.resolve(strict=True)), '-append', CMDLINE,
            '-drive', f'if=virtio,file={overlay},format=qcow2',
        ], stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
           timeout=120, env=env, check=True)
    verify(root, args.sha256)
    check_log(log.read_bytes())
    print('Verified trixie on arm64, systemd PID 1, poweroff, unchanged base')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('rootfs', 'kernel', 'initrd', 'out'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--sha256', required=True)
    os.umask(0o077)
    run(parser.parse_args())
