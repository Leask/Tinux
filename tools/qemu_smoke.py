"""Offline Debian arm64 baseline on Apple Silicon, without a phone."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess

GUEST = """#!/bin/sh
set -eu
exec >/dev/ttyAMA0 2>&1
trap 'systemctl --no-block poweroff' EXIT
. /etc/os-release
test "$ID" = debian
test "$VERSION_CODENAME" = trixie
test "$(dpkg --print-architecture)" = arm64
test "$(cat /proc/1/comm)" = systemd
printf 'TINUX_TEST_OK %s %s %s %s\\n' "$ID" "$VERSION_ID" \\
    "$(uname -m)" "$(cat /proc/1/comm)"
"""
PASS = b'TINUX_TEST_OK debian 13 aarch64 systemd'


def smoke(image: Path, digest: str, firmware: Path, work: Path) -> None:
    if not re.fullmatch('[0-9a-f]{128}', digest):
        raise ValueError('Provide an official lowercase SHA-512')
    with image.open('rb') as fp:
        if hashlib.file_digest(fp, 'sha512').hexdigest() != digest:
            raise ValueError('The base image does not match SHA-512')
    repo = Path(__file__).resolve().parents[1]
    if work == repo or repo in work.parents:
        raise ValueError('Choose an output directory outside the project')
    if ',' in str(work):
        raise ValueError('Comma in QEMU image path')
    work.mkdir(mode=0o700)
    env = dict(os.environ, TMPDIR=str(work), XDG_CACHE_HOME=str(work / 'cache'))
    seed = work / 'seed'
    seed.mkdir()
    (seed / 'meta-data').write_text(
        'instance-id: tinux-smoke\nlocal-hostname: tinux-smoke\n')
    (seed / 'user-data').write_text(GUEST)
    (seed / 'network-config').write_text('version: 2\nethernets: {}\n')
    iso = work / 'seed.iso'
    overlay = work / 'overlay.qcow2'
    subprocess.run([
        'hdiutil', 'makehybrid', '-iso', '-joliet', '-default-volume-name',
        'cidata', '-o', str(iso), str(seed),
    ], check=True, env=env)
    subprocess.run([
        'qemu-img', 'create', '-q', '-f', 'qcow2', '-F', 'qcow2',
        '-b', str(image), str(overlay),
    ], check=True, env=env)
    log = work / 'serial.log'
    with log.open('xb') as stream:
        subprocess.run([
            'qemu-system-aarch64', '-machine', 'virt,accel=hvf',
            '-cpu', 'host', '-smp', '2', '-m', '1536', '-display', 'none',
            '-monitor', 'none', '-serial', 'stdio', '-no-reboot', '-nic',
            'none', '-bios', str(firmware),
            '-drive', f'if=virtio,file={overlay},format=qcow2',
            '-drive', f'if=virtio,file={iso},format=raw,readonly=on',
        ], stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
           timeout=210, env=env, check=True)
    if PASS not in log.read_bytes():
        raise RuntimeError('Guest did not finish. Check serial.log')
    print(PASS.decode())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--sha512', required=True)
    parser.add_argument('--firmware', type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    smoke(args.image.resolve(strict=True), args.sha512,
          args.firmware.resolve(strict=True), args.out.resolve())
