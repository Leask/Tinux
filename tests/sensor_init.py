"""Check Titan 2 sensor initcall order in a diskless ARM64 guest."""

import argparse
import gzip
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import tempfile


def check(log: bytes, *, provider_only: bool = False) -> None:
    """Require the no-SCP path. No physical ready event can occur on virt."""
    previous = -1
    events = (
        (b'hf_manager_init', 0),
        (b'scp_init', 0),
        (b'transceiver_init', -19),  # -ENODEV, no MediaTek IPI provider.
        (b'hf_iio_init', 0),
    )
    if provider_only:
        for name, _ in events:
            if name != b'scp_init' and name + b'+' in log:
                raise ValueError('unexpected sensor client ' + name.decode())
        events = ((b'scp_init', 0),)
    for name, code in events:
        start = list(re.finditer(rb'calling\s+' + name + rb'\+', log))
        end = list(re.finditer(
            rb'initcall ' + name + rb'\+.*? returned (-?\d+) after', log))
        if len(start) != 1 or len(end) != 1:
            raise ValueError('missing or duplicate initcall ' + name.decode())
        if not previous < start[0].start() < end[0].start():
            raise ValueError('out of order ' + name.decode())
        if int(end[0].group(1)) != code:
            raise ValueError('unexpected result for ' + name.decode())
        if name == b'scp_init':
            trace = log[start[0].end():end[0].start()]
            if b'[SCP] scp disabled!!' not in trace:
                raise ValueError('missing disabled SCP marker')
        previous = end[0].end()
    if b'ipi_comm register ipi ' in log:
        raise ValueError('unexpected sensor IPI attempt')
    # The deliberately empty guest must reach the root mount attempt.
    stop = b'Kernel panic - not syncing: VFS: Unable to mount root fs'
    if (log.find(stop) <= previous or log.count(b'Kernel panic') != 1
            or b'WARNING: CPU:' in log or b'Internal error:' in log):
        raise ValueError('unexpected kernel stop')


def run(kernel: Path, digest: str, accel: str, *,
        provider_only: bool = False) -> None:
    image = kernel.read_bytes()
    if sha256(image).hexdigest() != digest:
        raise ValueError('kernel digest mismatch')
    with tempfile.TemporaryDirectory() as directory:
        raw = Path(directory) / 'Image'
        raw.write_bytes(gzip.decompress(image))
        cmd = [
            'qemu-system-aarch64', '-machine', 'virt,accel=' + accel,
            '-cpu', 'host' if accel != 'tcg' else 'max',
            '-smp', '2', '-m', '2048', '-display', 'none',
            '-monitor', 'none', '-serial', 'stdio', '-no-reboot',
            '-nic', 'none', '-nodefaults', '-kernel', str(raw),
            '-append', 'console=ttyAMA0 earlycon=pl011,0x09000000 '
            'initcall_debug ignore_loglevel panic=1',
        ]
        result = subprocess.run(cmd, check=True, timeout=90,
                                stdin=subprocess.DEVNULL, capture_output=True)
        check(result.stdout, provider_only=provider_only)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel', type=Path)
    parser.add_argument('sha256')
    parser.add_argument('--accel', choices=('hvf', 'kvm', 'tcg'), default='tcg')
    parser.add_argument('--provider-only', action='store_true',
                        help='reject sensor clients in the SCP-only build')
    args = parser.parse_args()
    run(args.kernel, args.sha256, args.accel, provider_only=args.provider_only)
    print('SCP init order and no-provider path passed on virt.')
