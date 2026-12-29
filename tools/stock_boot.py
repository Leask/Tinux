"""Replay verified Titan 2 V01.00.14 split ramdisks on a virtual board."""

import hashlib
from pathlib import Path
import struct
import subprocess

BOOT = 'cdc1ab40b7016bb3da0713c872e165506f1a29c89259fc2dc8c5539930e96df8'
VENDOR = '370b649b6fe1213467f9758fdda89c0c4c86a8c1b770e562b352cf955a6171de'
GENERIC = '35c5219672c8ca1809c1c6c67adbc28c98d83f70fd2c75df010e18d2528bf300'
PAGE = 4096
RAM = 0x66F00000
LIMIT = 64 << 20
LZ4 = b'\x02\x21\x4c\x18'


def verified(path: Path, digest: str) -> bytes:
    if (path.is_symlink() or not path.is_file()
            or not PAGE < path.stat().st_size <= LIMIT):
        raise ValueError('Invalid stock input')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f'Unexpected V01.00.14 image for {path.name}')
    return data


def region(data: bytes, start: int, size: int) -> bytes:
    if start < 0 or size <= 0 or start + size > len(data):
        raise ValueError('Invalid ramdisk extent')
    return data[start:start + size]


def aligned(size: int) -> int:
    return (size + PAGE - 1) // PAGE * PAGE


def fragments(vendor: bytes, generic: bytes) -> list[bytes]:
    """Only accept two contiguous platform and recovery fragments in order."""
    if len(vendor) < PAGE or len(generic) < PAGE:
        raise ValueError('Truncated Android headers')
    magic, version, page = struct.unpack_from('<8sII', vendor)
    size, = struct.unpack_from('<I', vendor, 24)
    hdr, dtb, addr, table, count, entry, extra = struct.unpack_from(
        '<IIQ4I', vendor, 2096)
    if ((magic, version, page, hdr) != (b'VNDRBOOT', 4, PAGE, 2128)
            or addr != 0x47C80000 or dtb < 8
            or (table, count, entry, extra) != (216, 2, 108, 0)):
        raise ValueError('Unexpected vendor boot layout')
    fragments = region(vendor, PAGE, size)
    entries = region(vendor, PAGE + aligned(size) + aligned(dtb), table)
    pieces = []
    cursor = 0
    for index in range(count):
        length, offset, kind = struct.unpack_from('<III', entries, index * entry)
        if offset != cursor or kind != index + 1:
            raise ValueError('Unexpected fragment order or offset')
        piece = region(fragments, offset, length)
        if not piece.startswith(LZ4):
            raise ValueError('Unexpected fragment encoding')
        pieces.append(piece)
        cursor += length
    if cursor != size:
        raise ValueError('Unaccounted vendor ramdisk data')
    magic, kernel, length, _, hdr = struct.unpack_from('<8s4I', generic)
    version, = struct.unpack_from('<I', generic, 40)
    if (magic, kernel, hdr, version) != (b'ANDROID!', 0, 1584, 4):
        raise ValueError('Unexpected generic boot layout')
    init = region(generic, PAGE, length)
    if not init.startswith(LZ4) or size + length > LIMIT:
        raise ValueError('Unexpected generic ramdisk encoding or size')
    return [*pieces, init]


def lk_ramdisk(pieces: list[bytes], recovery: bool) -> bytes:
    """Model the reported LK region with a synthetic gap and bootconfig."""
    platform, extra, generic = pieces
    if recovery:
        data = platform + extra + generic
    else:
        # Deterministic nonzero filler tests the documented stale-gap case.
        data = platform + generic + b'\x55' * len(extra)
    config = b'tinux.replay = 1\n'
    config += b'\0' * (-(len(data) + len(config)) % 4)
    trailer = struct.pack('<II', len(config), sum(config)) + b'#BOOTCONFIG\n'
    if len(data) + len(config) + len(trailer) > LIMIT:
        raise ValueError('LK ramdisk exceeds reservation')
    return data + config + trailer


def ramdisks(vendor: bytes, generic: bytes, recovery: bool,
             layout: str = 'compact') -> bytes:
    pieces = fragments(vendor, generic)
    if layout == 'lk':
        return lk_ramdisk(pieces, recovery)
    if layout != 'compact':
        raise ValueError('Unsupported ramdisk layout')
    return b''.join(pieces if recovery else pieces[::2])


def inject(folder: Path, lk: Path, mode: str, boot_hash: str,
           layout: str = 'compact') -> str:
    if mode not in ('android', 'recovery') or boot_hash != BOOT:
        raise ValueError('Only supported for the matching factory kernel')
    image = ramdisks(verified(folder / 'vendor_boot.img', VENDOR),
                     verified(folder / 'init_boot.img', GENERIC),
                     mode == 'recovery', layout)
    path = lk.parent / 'android.ramdisk'
    with path.open('xb') as stream:
        stream.write(image)
    for name, value in [('start', RAM), ('end', RAM + len(image))]:
        subprocess.run(['fdtput', '-t', 'x', lk, '/chosen',
                        f'linux,initrd-{name}', f'{value:x}'], check=True)
        cells = subprocess.check_output(['fdtget', '-t', 'x', lk, '/chosen',
                                         f'linux,initrd-{name}'], text=True)
        if cells.split() != [f'{value:x}']:
            raise ValueError('Expected one 32-bit initrd address cell')
    print('Synthetic LK ramdisk', len(image), 'bytes', flush=True)
    return f'loader,file={path},addr={RAM:#x},force-raw=on'
