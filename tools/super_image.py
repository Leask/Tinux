"""Read an Android sparse super image from a verified .14 factory ZIP."""

import hashlib
import struct
from typing import BinaryIO, Iterator

from slot_map import BASES, SECTOR, SIZE

MIB = 1 << 20
SPARSE = 0xed26ff3a
RAW, FILL, SKIP = 0xcac1, 0xcac2, 0xcac3


def take(src: BinaryIO, n: int) -> bytes:
    data = src.read(n)
    if len(data) != n:
        raise ValueError('Truncated super image')
    return data


def chunks(src: BinaryIO, total: int) -> Iterator[tuple[bytes, bool]]:
    """Emit bounded blocks with a flag distinguishing holes from stored data."""
    header = take(src, 28)
    magic, major, minor, fh, ch, block, count, records, _ = struct.unpack(
        '<I4H4I', header)
    if magic != SPARSE:
        yield header, False
        left = total - len(header)
        while left > 0:
            data = take(src, min(left, MIB))
            yield data, False
            left -= len(data)
    else:
        if ((major, minor, fh, ch, block) != (1, 0, 28, 12, 4096)
                or block * count != total or not 0 < records <= count):
            raise ValueError('Unexpected Android sparse header')
        left = total
        for _ in range(records):
            kind, _, blocks, full = struct.unpack('<HHII', take(src, ch))
            length = blocks * block
            expected = {RAW: length, FILL: 4, SKIP: 0}
            if (not 0 < length <= left or kind not in expected
                    or full != ch + expected[kind]):
                raise ValueError('Unsupported sparse chunk')
            left -= length
            fill = take(src, 4) if kind == FILL else bytes(4)
            while length:
                n = min(length, MIB)
                yield (take(src, n) if kind == RAW else fill * (n // 4),
                       kind == SKIP)
                length -= n
    if left or src.read(1):
        raise ValueError('Wrong expanded size or trailing bytes')


def checked(data: bytes, index: int) -> None:
    digest = data[index:index + 32]
    clear = data[:index] + bytes(32) + data[index + 32:]
    if hashlib.sha256(clear).digest() != digest:
        raise ValueError('LP metadata checksum mismatch')


def lp_view(data: bytes) -> list[tuple[int, int, str]]:
    """Accept the one-device, linear factory layout only."""
    geo = data[4096:4096 + 52]
    if (len(geo) != 52 or geo != data[8192:8192 + 52]
            or struct.unpack_from('<II', geo) != (0x616c4467, 52)):
        raise ValueError('Unexpected LP geometry')
    checked(geo, 8)
    limit, slots, block = struct.unpack_from('<III', geo, 40)
    if (limit, slots, block) != (65536, 3, 4096):
        raise ValueError('Unexpected metadata reservation')
    base = 12288
    header = data[base:base + limit]
    magic, major, minor, size = struct.unpack_from('<IHHI', header)
    if (magic != 0x414c5030 or major != 10 or minor > 2
            or size not in (128, 256)):
        raise ValueError('Incompatible LP metadata')
    checked(header[:size], 12)
    length, = struct.unpack_from('<I', header, 44)
    tables = header[size:size + length]
    if (len(tables) != length
            or hashlib.sha256(tables).digest() != header[48:80]):
        raise ValueError('Invalid LP tables')
    for copy in range(1, 2 * slots):
        off = base + copy * limit
        if data[off:off + size + length] != header[:size + length]:
            raise ValueError('Factory metadata copies disagree')

    def table(at: int, fmt: str) -> list[tuple]:
        start, count, width = struct.unpack_from('<III', header, at)
        if width != struct.calcsize(fmt) or start + count * width > length:
            raise ValueError('Invalid table bounds')
        return list(struct.iter_unpack(fmt, tables[start:start + count * width]))

    devices = table(116, '<QIIQ36sI')
    if (len(devices) != 1 or devices[0][0] * SECTOR != MIB
            or devices[0][3] != SIZE
            or devices[0][4].rstrip(b'\0') != b'super'):
        raise ValueError('Unexpected super device')
    extents = table(92, '<QIQI')
    entries = table(80, '<36sIIII')
    rows = []
    names = set()
    # This factory build carries one extra system_b extent. It is absent
    # from the A-slot OTA and does not constitute a full second OS.
    expected = {n + '_a': length for n, length in BASES.items()}
    expected['system_b'] = 660152
    for label, attrs, first, count, _ in entries:
        if not count:
            continue
        name = label.rstrip(b'\0').decode('ascii')
        if (name not in expected or name in names or not attrs & 1 or count != 1
                or first >= len(extents)):
            raise ValueError('Unexpected populated partition')
        names.add(name)
        sectors, kind, offset, device = extents[first]
        if (kind or device or sectors != expected[name]
                or (offset + sectors) * SECTOR > SIZE):
            raise ValueError('Unexpected partition size or extent')
        rows.append((offset * SECTOR, (offset + sectors) * SECTOR, name))
    if names != set(expected) or len(extents) != len(rows):
        raise ValueError('Incomplete factory layout')
    rows.sort()
    prev = MIB
    for start, end, _ in rows:
        if start < prev:
            raise ValueError('Overlapping factory extents')
        prev = end
    return [(start, end, name[:-2]) for start, end, name in rows
            if name.endswith('_a')]


def audit_super(src: BinaryIO, digests: dict[str, str]) -> dict[str, int]:
    """Compare every logical image with the matching verified OTA bytes."""
    prefix = bytearray()
    offset = 0
    rows = []
    hashes = {name: hashlib.sha256() for name in BASES}
    holes = dict.fromkeys(BASES, 0)
    for data, skipped in chunks(src, SIZE):
        end = offset + len(data)
        if offset < MIB:
            prefix.extend(data[:MIB - offset])
            if len(prefix) == MIB:
                rows = lp_view(bytes(prefix))
        for start, limit, name in rows:
            lo, hi = max(offset, start), min(end, limit)
            if lo < hi:
                hashes[name].update(memoryview(data)[lo - offset:hi - offset])
                if skipped:
                    holes[name] += hi - lo
        offset = end
    if not rows or offset != SIZE:
        raise ValueError('Incomplete super stream')
    for name, digest in hashes.items():
        if digest.hexdigest() != digests[name]:
            raise ValueError(f'Expanded {name} differs from verified OTA')
    return holes
