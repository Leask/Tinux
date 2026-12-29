"""Check paired Titan 2 GPT files and optional user LUN reports offline."""

import argparse
import hashlib
import json
import os
import re
import stat
import struct
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from titan2_dtb import UFS  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SECTOR = 4096
RATIO = SECTOR // 512
COUNT = 77
ENTRY = struct.Struct('<16s16sQQQ72s')
HEADER = struct.Struct('<8sIIIIQQQQ16sQIII')
TABLE_BYTES = COUNT * ENTRY.size
TABLE_BLOCKS = (TABLE_BYTES + SECTOR - 1) // SECTOR
JSON_LIMIT = 64 * 1024


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


class Inputs:
    """Only bounded private regular files, each used once."""

    def __init__(self) -> None:
        self.seen: set[tuple[int, int]] = set()

    def read(self, path: Path, size: int | None = None) -> bytes:
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and
                ROOT not in path.resolve(strict=True).parents, 'private file')
        key = (info.st_dev, info.st_ino)
        require(key not in self.seen, 'repeated input')
        self.seen.add(key)
        require(0 < info.st_size <= JSON_LIMIT and
                (size is None or size == info.st_size), 'input length')
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path, flags), 'rb') as stream:
            require(os.path.samestat(info, os.fstat(stream.fileno())),
                    'input replaced')
            data = stream.read(info.st_size + 1)
            end = os.fstat(stream.fileno())
        require(len(data) == info.st_size == end.st_size and
                info.st_mtime_ns == end.st_mtime_ns and
                info.st_ctime_ns == end.st_ctime_ns, 'input changed')
        return data

    def document(self, path: Path) -> object:
        def unique(pairs: list[tuple[str, object]]) -> dict:
            fields = dict(pairs)
            require(len(fields) == len(pairs), 'duplicate field')
            return fields

        return json.loads(self.read(path).decode('utf-8'),
                          object_pairs_hook=unique)


@dataclass(frozen=True)
class Layout:
    blocks: int
    # GPT index order, inclusive first and last logical block.
    extents: tuple[tuple[int, int], ...]
    userdata: int | None = None


def header(data: bytes, table: bytes, last: int, backup: bool) -> bytes:
    """Check the observed .14 layout, including the backup table gap."""
    (magic, rev, size, crc, reserved, here, other, first_use, last_use,
     guid, entries, count, width, table_crc) = HEADER.unpack_from(data)
    require((magic, rev, size, reserved) ==
            (b'EFI PART', 0x10000, HEADER.size, 0), 'header format')
    cleared = data[:16] + bytes(4) + data[20:size]
    require(crc == zlib.crc32(cleared) and not any(data[size:]),
            'header checksum or padding')
    require((here, other) == ((last, 1) if backup else (1, last)),
            'header locations')
    require((first_use, last_use) == (8, last - 8), 'usable range')
    require((count, width) == (COUNT, ENTRY.size) and
            entries == (last - 7 if backup else 2), 'table geometry')
    require(table_crc == zlib.crc32(table[:TABLE_BYTES]) and
            not any(table[TABLE_BYTES:]), 'table checksum or padding')
    return guid


def layout(parts: dict[str, bytes], last: int) -> Layout:
    mbr = parts['protective-mbr']
    require(mbr[510:512] == b'\x55\xaa' and mbr[446] == 0 and
            mbr[450] == 0xee and not any(mbr[462:510]) and
            struct.unpack_from('<II', mbr, 454) == (1, last), 'PMBR')
    primary = parts['primary-table']
    secondary = parts['secondary-table']
    first = header(parts['primary-header'], primary, last, False)
    second = header(parts['secondary-header'], secondary, last, True)
    # The disk GUID can be zero. It cannot identify the phone.
    require(first == second and primary == secondary, 'GPT copies differ')

    seen_ids = set()
    labels = set()
    userdata = None
    extents = []
    for kind, guid, start, end, _, raw in ENTRY.iter_unpack(
            primary[:TABLE_BYTES]):
        require(any(kind) and any(guid) and guid not in seen_ids, 'entry ID')
        seen_ids.add(guid)
        label = raw.decode('utf-16le').rstrip('\0')
        require(re.fullmatch(r'[a-zA-Z0-9_.-]+', label) is not None and
                label not in labels, 'entry label')
        labels.add(label)
        if label == 'userdata':
            userdata = len(extents) + 1
        require(8 <= start <= end <= last - 8, 'entry bounds')
        extents.append((start, end))
    previous = 0
    for start, end in sorted(extents):
        require(start > previous, 'overlapping partitions')
        previous = end
    return Layout(last + 1, tuple(extents), userdata)


def baseline(folder: Path, inputs: Inputs) -> Layout:
    return verified_gpt(folder, inputs)[0]


def verified_gpt(folder: Path, inputs: Inputs) -> tuple[Layout, list[dict]]:
    """Match both reads to the original, independently retained manifest."""
    records = inputs.document(folder / 'gpt.json')
    require(isinstance(records, list) and len(records) == 5, 'manifest')
    rows = {}
    for row in records:
        require(isinstance(row, dict) and set(row) == {
            'name', 'lba', 'sector', 'bytes', 'sha256', 'reads_match',
        }, 'manifest schema')
        require(type(row['name']) is str and row['name'] not in rows and
                row['reads_match'] is True and row['sector'] == SECTOR and
                all(type(row[k]) is int for k in ('lba', 'sector', 'bytes')),
                'manifest metadata')
        rows[row['name']] = row
    require('secondary-header' in rows, 'missing last header')
    last = rows['secondary-header']['lba']
    require(16 <= last < 2**32, 'disk bounds')
    positions = {
        'protective-mbr': (0, 1),
        'primary-header': (1, 1),
        'primary-table': (2, TABLE_BLOCKS),
        'secondary-table': (last - 7, TABLE_BLOCKS),
        'secondary-header': (last, 1),
    }
    require(rows.keys() == positions.keys(), 'fragment set')
    parts = {}
    for name, (lba, blocks) in positions.items():
        size = blocks * SECTOR
        row = rows[name]
        require((row['lba'], row['bytes']) == (lba, size), 'fragment range')
        a, b = (inputs.read(folder / f'{name}.{i}.img', size) for i in (1, 2))
        require(a == b and hashlib.sha256(a).hexdigest() == row['sha256'],
                'fragment mismatch')
        parts[name] = a
    return layout(parts, last), records


def check_reports(disk: Layout, lun: int, paths: list[Path],
                  inputs: Inputs) -> None:
    """Require two exact, independently supplied user LUN inventories."""
    require(type(lun) is int and 0 <= lun <= 7 and len(paths) == 2,
            'expected a data LUN and two reports')
    idle = {'ro': 1, 'mounts': 0, 'swap': 0, 'holders': 0}
    expected = {
        'controller': UFS[0], 'lun': lun, 'logical_block_bytes': SECTOR,
        'sectors_512': disk.blocks * RATIO, **idle,
        'partitions': [
            {'number': n, 'start_512': start * RATIO,
             'sectors_512': (end - start + 1) * RATIO, **idle}
            for n, (start, end) in enumerate(disk.extents, 1)
        ],
    }
    # Compare JSON types as well as values. Python equates True, 1 and 1.0.
    wanted = json.dumps(expected, sort_keys=True)
    for path in paths:
        require(json.dumps(inputs.document(path), sort_keys=True) == wanted,
                'user LUN report mismatch')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('backup', type=Path)
    parser.add_argument('--lun', type=int)
    parser.add_argument('--reports', type=Path, nargs=2)
    args = parser.parse_args()
    if (args.reports is None) != (args.lun is None):
        parser.error('supply --lun and --reports together')
    inputs = Inputs()
    stage = 'GPT'
    try:
        disk = baseline(args.backup, inputs)
        if args.reports:
            stage = 'REPORTS'
            check_reports(disk, args.lun, args.reports, inputs)
    except (ValueError, OSError, RecursionError, struct.error):
        print(f'TINUX_REJECT {stage}', file=sys.stderr)
        return 1
    print(f'TINUX_GPT_OK partitions={len(disk.extents)}')
    if args.reports:
        print('TINUX_USER_LUN_REPORTS_MATCH')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
