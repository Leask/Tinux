"""Compare offline V01.00.14 OTA files with paired, full-length A-slot reads."""

import argparse
import hashlib
import os
from pathlib import Path
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stock_boot import BOOT, GENERIC, VENDOR  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MIB = 1 << 20
# Partition size from bootloader fastboot, signed OTA extent, OTA SHA-256.
LAYOUT = {
    'boot': (64 * MIB, 64 * MIB, BOOT),
    'init_boot': (8 * MIB, 8 * MIB, GENERIC),
    'vendor_boot': (64 * MIB, 64 * MIB, VENDOR),
    'dtbo': (8 * MIB, 8 * MIB,
             '6af22cb59458de0a7017ea5d0953ec67d5a99a08234c30cbc6a2f74fdf08f88c'),
    'vbmeta': (8 * MIB, 8192,
               '58db651a312f3f3f350d11142de55f8c37e1394f1ecea870e6b97a5ae7e0edac'),
    'vbmeta_system': (8 * MIB, 4096,
                      '4dda8ebc659f2e1db9fdf2977a16224521b738e74ced387caa2bab9f7dfede7e'),
    'vbmeta_vendor': (8 * MIB, 4096,
                      '5d01ab8a94fcf642d8197a759394541d2aa4689858d8f92283a808ea6f5ca9b7'),
    'lk': (16 * MIB, 3047424,
           '759b8e38b7e6572fa8d2447bd7583dd7ebedf9acc1bb47e9dc16c24a5d6a6c63'),
}


def inspect(path: Path, total: int, extent: int, digest: str) -> tuple:
    """Hash the full file, checking the OTA extent before the remaining tail."""
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size != total:
        raise ValueError(f'Expected a regular {total}-byte {path.name}')
    if not 0 < extent <= total:
        raise ValueError('Invalid OTA extent')
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), 'rb') as stream:
        start = os.fstat(stream.fileno())
        if not os.path.samestat(info, start) or start.st_size != total:
            raise ValueError('Input changed before open')
        result = hashlib.sha256()
        remaining = extent
        while remaining:
            chunk = stream.read(min(remaining, MIB))
            if not chunk:
                raise ValueError('Truncated image')
            result.update(chunk)
            remaining -= len(chunk)
        if result.hexdigest() != digest:
            raise ValueError(f'OTA extent differs for {path.name}')
        while chunk := stream.read(MIB):
            result.update(chunk)
        end = os.fstat(stream.fileno())
        if (stream.tell() != total or start.st_mtime_ns != end.st_mtime_ns
                or start.st_ctime_ns != end.st_ctime_ns):
            raise ValueError('Input changed during read')
    return (start.st_dev, start.st_ino), result.digest()


def compare(stock: Path, reads: list[Path], layout: dict = LAYOUT) -> None:
    if len(reads) not in (0, 2):
        raise ValueError('Supply both reads or neither')
    for path in (stock, *reads):
        folder = path.resolve(strict=True)
        if not folder.is_dir() or ROOT in (folder, *folder.parents):
            raise ValueError('Choose private directories outside the repository')
    for name, (size, extent, digest) in layout.items():
        original, _ = inspect(stock / f'{name}.img', extent, extent, digest)
        if reads:
            first, second = [inspect(p / f'{name}_a.img', size, extent, digest)
                             for p in reads]
            if len({original, first[0], second[0]}) != 3:
                raise ValueError('Expected distinct inputs')
            if first[1] != second[1]:
                raise ValueError(f'Full reads disagree for {name}_a')
        coverage = 'complete' if size == extent else 'prefix only'
        print(name, extent, '/', size, 'OTA coverage', coverage)
    if reads:
        print('Paired A-slot files agree. Acquisition and restore unverified.')
    else:
        print('OTA files checked only. No device dump checked.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    parser.add_argument('--reads', nargs=2, type=Path, default=[])
    args = parser.parse_args()
    compare(args.stock, args.reads)
