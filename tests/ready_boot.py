"""Boot the Serlk replay on QEMU virt with no disk, network or phone DTB."""

import argparse
import gzip
from pathlib import Path
import subprocess
import tempfile

EXPECTED = [
    'TINUX_VM_ONLY no-ufs no-disk no-modem no-network',
    'upstream 1 paired FSM cases passed',
    'checked 8 paired FSM cases passed',
    'TINUX_VM_REPLAY_OK',
]
FAILURE = ('TINUX_VM_REJECT', 'WARNING:', 'Kernel panic', 'Oops:',
           'Call trace:', 'Traceback (most recent call last)')


def verify(log: str) -> None:
    if any(item in log for item in FAILURE):
        raise RuntimeError('diskless guest fault')
    lines = [line for line in log.splitlines()
             if line.startswith('TINUX_VM_') or 'paired FSM cases' in line]
    if lines != EXPECTED:
        raise RuntimeError('missing or repeated diskless evidence')


def boot(image: Path, initrd: Path, folder: Path, cpus: int) -> None:
    path = folder / f'vm-{cpus}.log'
    cmd = [
        'qemu-system-aarch64', '-machine', 'virt,accel=hvf', '-cpu', 'host',
        '-smp', str(cpus), '-m', '2048', '-nodefaults', '-no-user-config',
        '-no-reboot', '-nic', 'none', '-display', 'none', '-monitor', 'none',
        '-serial', 'stdio', '-kernel', str(image), '-initrd', str(initrd),
        '-append', 'console=ttyAMA0 rdinit=/init panic=1 noresume',
    ]
    with path.open('xb') as output:
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=output,
                       stderr=subprocess.STDOUT, check=True, timeout=90)
    verify(path.read_text(errors='replace'))
    print(f'PASS {cpus} vCPU diskless ARM64')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('kernel_gz', type=Path)
    cli.add_argument('initrd', type=Path)
    cli.add_argument('folder', type=Path)
    args = cli.parse_args()
    args.folder.mkdir()
    with tempfile.TemporaryDirectory(dir=args.folder) as temp:
        raw = Path(temp) / 'Image'
        raw.write_bytes(gzip.decompress(args.kernel_gz.read_bytes()))
        for number in (1, 4):
            boot(raw, args.initrd, args.folder, number)
