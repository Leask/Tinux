"""Boot the Serlk replay on QEMU virt with no disk, network or phone DTB."""

import argparse
import gzip
from pathlib import Path
import re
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


def verify_lab(log: str) -> None:
    """Require a late CRNG and the rejection at the board identity check."""
    if any(item in log for item in (*FAILURE, 'Fatal Python error')):
        raise RuntimeError('lab boot fault')
    program = Path(__file__).resolve().parents[1] / 'tools/titan2_md_pid1.py'
    lines = program.read_text(encoding='utf-8').splitlines()
    line, = (i for i, text in enumerate(lines, 1)
             if text.strip().startswith("require(b'unihertz,titan2'"))
    expected = [
        'TINUX_MD RANDOM_WAIT', 'random: crng init done',
        'TINUX_MD RANDOM_READY', 'TINUX_MD pid1', 'TINUX_MD platform',
        f'TINUX_REJECT platform line {line} errno 0', 'POWER OFF IN 60s',
    ]
    stages = [re.sub(r'^\[ *[0-9.]+\] ', '', text)
              for text in log.splitlines()
              if text.startswith(('TINUX_', 'POWER OFF')) or
              'random: crng init done' in text]
    if stages != expected:
        raise RuntimeError('missing delayed entropy or board rejection')


def boot(image: Path, initrd: Path, folder: Path, cpus: int,
         *, lab: bool = False) -> None:
    path = folder / f'vm-{cpus}.log'
    machine = 'virt,accel=hvf'
    args = 'console=ttyAMA0 rdinit=/init panic=1 noresume'
    if lab:
        machine += ',dtb-randomness=off'
        args = ('console=ttyAMA0 rdinit=/init noresume oops=panic '
                'panic=0 loglevel=7 mtk_ccci.power_ctrl=1 '
                'mtk_ccci.runtime_data=1 mtk_ccci.exception_off=0')
    cmd = [
        'qemu-system-aarch64', '-machine', machine, '-cpu', 'host',
        '-smp', str(cpus), '-m', '2048', '-nodefaults', '-no-user-config',
        '-no-reboot', '-nic', 'none', '-display', 'none', '-monitor', 'none',
        '-serial', 'stdio', '-kernel', str(image), '-initrd', str(initrd),
        '-append', args,
    ]
    with path.open('xb') as output:
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=output,
                       stderr=subprocess.STDOUT, check=True,
                       timeout=150 if lab else 90)
    check = verify_lab if lab else verify
    check(path.read_text(errors='replace'))
    print(f'PASS {cpus} vCPU diskless ARM64')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('kernel_gz', type=Path)
    cli.add_argument('initrd', type=Path)
    cli.add_argument('folder', type=Path)
    cli.add_argument('--lab-init', action='store_true',
                     help='boot the lab initrd with no virtual DT seed')
    args = cli.parse_args()
    args.folder.mkdir()
    with tempfile.TemporaryDirectory(dir=args.folder) as temp:
        raw = Path(temp) / 'Image'
        raw.write_bytes(gzip.decompress(args.kernel_gz.read_bytes()))
        for number in (1, 4):
            boot(raw, args.initrd, args.folder, number, lab=args.lab_init)
