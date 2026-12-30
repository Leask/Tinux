"""Inspect the pinned sensor include offline without exporting a bootable DTB."""

import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile


INCLUDE = 'e25f1ee20cf82f81e734329e3ed8292984a1f297f4af7c93bfeb4a20de57b540'
COMPAT = b'compatible = "mediatek,scp";'
KEYS = ('compatible', 'scp-sram-size', 'secure-dump', 'secure-dump-size',
        'scp-protect', 'scp-mem-tbl', 'memorydump')
PROVIDER = ('MTK_MBOX', 'RPMSG_MTK_MBOX', 'MTK_TINYSYS_IPI',
            'MTK_TINYSYS_SCP_SUPPORT')
CLIENTS = ('MTK_SENSOR_SUPPORT', 'MTK_SENSORHUB', 'MTK_SENSORHUB_IIO')
OPTIONS = PROVIDER + CLIENTS


def inspect_config(config: bytes) -> str:
    options = set(config.splitlines())
    for opt in ('IIO', 'OF_RESERVED_MEM', 'HAVE_ARM_SMCCC'):
        if f'CONFIG_{opt}=y'.encode() not in options:
            raise ValueError('missing built-in prerequisite ' + opt)
    for binding in ('m', 'y'):
        if all(f'CONFIG_{key}={binding}'.encode() in options for key in OPTIONS):
            return 'modular' if binding == 'm' else 'built-in'
    raise ValueError('mixed or incomplete SCP driver set')


def expand(source: bytes) -> bytes:
    if hashlib.sha256(source).hexdigest() != INCLUDE:
        raise ValueError('expected the pinned Titan 2 sensors include')
    # These are the only macros in this exact revision. Expand locally
    # without passing input files or their includes to a shell.
    return source.replace(b'GIC_SPI ', b'0 ').replace(b'IRQ_TYPE_LEVEL_HIGH', b'4')


def values(dtb: Path, node: str) -> list[bytes]:
    args = [part for key in KEYS for part in (node, key)]
    data = subprocess.check_output(['fdtget', '-t', 'bx', dtb, *args])
    rows = data.splitlines()
    if len(rows) != len(KEYS) or not all(rows):
        raise ValueError('incomplete boot properties')
    return rows


def compare_config(baseline: bytes, candidate: bytes, *,
                   provider_only: bool = False) -> None:
    if inspect_config(baseline) != 'modular':
        raise ValueError('expected modular baseline')
    if not provider_only and inspect_config(candidate) != 'built-in':
        raise ValueError('expected built-in sensor drivers')
    expected = baseline
    selected = PROVIDER if provider_only else OPTIONS
    for key in selected:
        old = f'CONFIG_{key}=m\n'.encode()
        if expected.count(old) != 1:
            raise ValueError('ambiguous baseline for ' + key)
        expected = expected.replace(old, f'CONFIG_{key}=y\n'.encode())
    if expected != candidate:
        raise ValueError('unexpected change outside SCP driver settings')


def check(dtb: Path, source: bytes, candidate: Path | None = None) -> None:
    fragment = expand(source)
    dtc = ['dtc', '-q', '-I', 'dtb', '-O', 'dts']
    original = subprocess.check_output([*dtc, dtb])
    if original.count(COMPAT) != 1 or b'scp@1c400000 {' in original:
        raise ValueError('expected one original SCP node')
    before = values(dtb, '/scp')
    with tempfile.TemporaryDirectory() as tmp:
        merged = Path(tmp) / 'inspection.dtb'
        subprocess.run(['dtc', '-q', '-I', 'dts', '-O', 'dtb', '-o', merged],
                       input=original + b'\n' + fragment, check=True)
        after = subprocess.check_output([*dtc, merged])
        if after.count(COMPAT) != 1 or b'\n\tscp {' in after:
            raise ValueError('unexpected SCP replacement')
        if candidate is not None:
            # Compare sorted trees to ignore padding and property ordering.
            if (subprocess.check_output([*dtc, '-s', merged]) !=
                    subprocess.check_output([*dtc, '-s', candidate])):
                raise ValueError('unexpected sensor DTB change')
        for key, old, new in zip(KEYS, before, values(merged, '/scp@1c400000'),
                                 strict=True):
            if old != new:
                raise ValueError('incompatible SCP property ' + key)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('dtb', 'include', 'config'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--candidate', type=Path, nargs=2,
                        metavar=('DTB', 'CONFIG'))
    parser.add_argument('--provider-only', action='store_true',
                        help='require only mailbox, IPI and SCP built in')
    args = parser.parse_args()
    if args.provider_only and not args.candidate:
        parser.error('--provider-only needs --candidate')
    mode = inspect_config(args.config.read_bytes())
    candidate = None
    if args.candidate:
        candidate, kernel_config = args.candidate
        compare_config(args.config.read_bytes(), kernel_config.read_bytes(),
                       provider_only=args.provider_only)
        mode = 'provider only' if args.provider_only else 'modular to built-in'
    check(args.dtb, args.include.read_bytes(), candidate)
    print(f'One SCP node, seven boot properties preserved. Drivers: {mode}.')
