"""Rehearse a Debian Btrfs root switch in an offline QEMU virt guest."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from boot_ram import check_file, extend, qemu  # noqa: E402

SIZE = 12 << 30
BOOTS = ('first', 'no-file', 'no-mount', 'before', 'restored', 'final')
STEPS = ('prepare', 'first', 'checkpoint', 'no-file', 'hide', 'no-mount',
         'stage', 'before', 'exchange', 'retry', 'restored', 'retire', 'final')
SCRIPTS = {
    'lab-init': 'tests/layout_init.sh',
    'maintain': 'tests/layout_maintenance.sh',
    'check': 'tests/layout_check.sh',
    'provision': 'tools/provision_root.sh',
    'exchange': 'tools/exchange_root.sh',
}
COMMON = 'console=ttyAMA0 panic=1 noresume loglevel=5 '
NORMAL = (
    'root=/dev/vda rootfstype=btrfs rootflags=subvol=@ rw '
    'systemd.gpt_auto=0 systemd.show_status=1 '
    'systemd.run_success_action=poweroff systemd.run_failure_action=poweroff '
)


def check_path(path: Path) -> Path:
    """Disallow QEMU key-value syntax and paths in the public checkout."""
    resolved = path.resolve()
    if (resolved == ROOT or ROOT in resolved.parents or
            ',' in str(resolved) or '\n' in str(resolved)):
        raise ValueError('Use private paths without commas or newlines')
    return resolved


def drive(image: Path, name: str, readonly: bool) -> list[str]:
    options = f'if=none,id={name},format=raw,file={image}'
    if readonly:
        options += ',readonly=on'
    return ['-drive', options, '-device',
            f'virtio-blk-pci,drive={name},serial=TINUX_{name.upper()}']


def command(kernel: Path, initrd: Path, base: Path, out: Path,
            phase: str) -> list[str]:
    if phase not in STEPS:
        raise ValueError('Unknown test phase')
    if phase in BOOTS:
        args = COMMON + NORMAL
        args += f'systemd.run="/bin/sh /opt/layout-check {phase}"'
        cmd = qemu(kernel, None, None, args)
    else:
        image = out / f'{phase}.img'
        files = {key: (ROOT / path).read_bytes()
                 for key, path in SCRIPTS.items()}
        files['phase'] = phase.encode('ascii')
        extend(initrd, image, files)
        cmd = qemu(kernel, image, None, COMMON + 'rdinit=/lab-init')
        cmd.extend(drive(base, 'base', True))
    cmd.extend(drive(out / 'layout.raw', 'layout', False))
    return cmd


def evidence(log: bytes, phase: str, original: int | None,
             restored: int | None) -> int | None:
    """Check each complete power cycle and track the active root ID."""
    data = log.replace(b'\r', b'')
    marker = b'TINUX_LAYOUT_OK '
    lines = [line for line in data.splitlines() if line.startswith(marker)]
    if (phase not in STEPS or b'Kernel panic' in data or len(lines) != 1
            or b'reboot: Power down' not in data.split(lines[0], 1)[1]):
        raise ValueError(f'Incomplete guest proof for {phase}')
    expected = marker + phase.encode('ascii')
    if phase not in BOOTS:
        if lines[0] != expected:
            raise ValueError('Wrong maintenance proof')
        return None
    match = re.fullmatch(expected + rb' root=([0-9]+)', lines[0])
    if not match or int(match[1]) < 256:
        raise ValueError('Wrong boot proof')
    active = int(match[1])
    if phase in ('restored', 'final'):
        if (original is None or active == original or
                (phase == 'final' and active != restored)):
            raise ValueError('Restored root mismatch')
    elif phase != 'first' and active != original:
        raise ValueError('Original root mismatch')
    return active


def run(kernel: Path, initrd: Path, base: Path, out: Path,
        sha256: str) -> None:
    kernel, initrd, base, out = map(check_path, (kernel, initrd, base, out))
    if not all(path.is_file() for path in (kernel, initrd, base)):
        raise ValueError('Expected three regular files')
    check_file(base, sha256)
    out.mkdir(mode=0o700)
    disk = out / 'layout.raw'
    with disk.open('xb') as raw:
        raw.truncate(SIZE)
    identity = disk.stat()
    original = restored = None
    for phase in STEPS:
        if (disk.is_symlink() or not disk.is_file() or
                not os.path.samestat(disk.stat(), identity) or
                disk.stat().st_size != SIZE):
            raise ValueError('Unexpected change to the lab disk')
        if phase == 'retire' and restored is None:
            raise ValueError('No verified replacement root')
        cmd = command(kernel, initrd, base, out, phase)
        log = out / f'{phase}.log'
        with log.open('xb') as stream:
            subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL,
                           stdout=stream, stderr=subprocess.STDOUT, timeout=60)
        active = evidence(log.read_bytes(), phase, original, restored)
        if phase == 'first':
            original = active
        elif phase == 'restored':
            restored = active
        print(phase, active if active is not None else 'OK', flush=True)
    check_file(base, sha256)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('kernel', 'initrd', 'base', 'out'):
        parser.add_argument(key, type=Path)
    parser.add_argument('--sha256', required=True)
    args = parser.parse_args()
    os.umask(0o077)
    run(args.kernel, args.initrd, args.base, args.out, args.sha256)
