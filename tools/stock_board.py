"""Compare factory LK device trees with the stock Android boot inputs."""

import argparse
import os
from pathlib import Path
import struct
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stock_boot import VENDOR, aligned, region, verified  # noqa: E402
from verify_backup import LAYOUT  # noqa: E402


def tree(table: bytes) -> bytes:
    if len(table) < 64:
        raise ValueError('Missing Android DT table')
    header = struct.unpack_from('>8I', table)
    magic, total, head, entry, count, start, page, version = header
    if (magic, head, entry, count, start, page, version) != (
            0xd7b7ab1e, 32, 32, 1, 32, 2048, 0):
        raise ValueError('Unsupported Android DT table')
    length, pos = struct.unpack_from('>II', table, start)
    if pos != 64 or pos + length != total or length < 40:
        raise ValueError('Unexpected FDT bounds')
    blob = region(table, pos, length)
    if struct.unpack_from('>II', blob) != (0xd00dfeed, length):
        raise ValueError('Unexpected FDT header')
    return blob


def run(stock: Path, out: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    stock, out = stock.resolve(strict=True), out.resolve()
    if any(root in (path, *path.parents) for path in (stock, out)):
        raise ValueError('Use private locations outside the source tree')
    vendor = verified(stock / 'vendor_boot.img', VENDOR)
    overlay = verified(stock / 'dtbo.img', LAYOUT['dtbo'][2])
    loader = verified(stock / 'lk.img', LAYOUT['lk'][2])
    size, = struct.unpack_from('<I', vendor, 24)
    base = tree(vendor[4096 + aligned(size):])
    extra = tree(overlay)
    if loader.count(base) != 1 or loader.count(extra) != 1:
        raise ValueError('Factory LK and Android trees differ')
    print('LK matches the Android base and overlay bytes.', flush=True)
    out.mkdir(mode=0o700)
    dtb, dtbo, merged = [out / f for f in ('base.dtb', 'add.dtbo', 'static.dtb')]
    dtb.write_bytes(base)
    dtbo.write_bytes(extra)
    subprocess.run(['fdtoverlay', '-i', dtb, '-o', merged, dtbo], check=True)
    nodes = subprocess.check_output(['fdtget', '-l', merged, '/reserved-memory'])
    count = sum(s.startswith(b'mblock-') for s in nodes.splitlines())
    print('Static tree mblock count', count)
    print('Live LK reservations must be supplied independently.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    parser.add_argument('out', type=Path)
    os.umask(0o077)
    run(**vars(parser.parse_args()))
