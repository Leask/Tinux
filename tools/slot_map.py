"""Audit the two lpdump views of a Titan 2 Virtual A/B super partition."""

import argparse
from dataclasses import dataclass
from pathlib import Path
import re

SECTOR = 512
SIZE = 9663676416
# Sectors in the seven verified logical images from the TEE .14 OTA.
BASES = {
    'odm_dlkm': 680, 'product': 3598920, 'system': 1478632,
    'system_dlkm': 14624, 'system_ext': 1375848, 'vendor': 1705240,
    'vendor_dlkm': 35872,
}


@dataclass(frozen=True, order=True)
class Extent:
    start: int
    end: int
    name: str


def read_view(data: str, slot: str) -> list[Extent]:
    """Check contiguous logical ranges and the separate physical summary."""
    if slot not in ('a', 'b'):
        raise ValueError('Invalid slot')
    lines = data.splitlines()
    for marker in ('Slot 0:' if slot == 'a' else 'Slot 1:',
                   'Header flags: virtual_ab_device',
                   f'  Size: {SIZE} bytes', '  Partition name: super',
                   '  First sector: 2048', 'Current slot: _a',
                   'Update state: none'):
        if lines.count(marker) != 1:
            raise ValueError('Unexpected device or snapshot state')
    rows = []
    names = set()
    name = ''
    group_ok = attrs_ok = False
    for line in lines[lines.index('Partition table:') + 1:
                      lines.index('Super partition layout:')]:
        if line.startswith('  Name: '):
            name = line.split()[-1]
            if name in names or name.removesuffix('-cow') not in {
                    f'{base}_{slot}' for base in BASES}:
                raise ValueError('Duplicate or unexpected partition')
            names.add(name)
            logical = 0
            group_ok = attrs_ok = False
            cow = name.endswith('-cow')
        elif line.startswith('  Group: ') and name:
            group = 'cow' if cow else f'main_{slot}'
            group_ok = line == '  Group: ' + group
        elif line.startswith('  Attributes: ') and name:
            attrs = 'none' if cow else 'readonly,updated'
            attrs_ok = line == '  Attributes: ' + attrs
        elif line.startswith('    '):
            match = re.fullmatch(r'    (\d+) \.\. (\d+) linear super (\d+)', line)
            if not name or not match or not group_ok or not attrs_ok:
                raise ValueError('Unexpected logical extent')
            begin, last, start = map(int, match.groups())
            if begin != logical or last < begin:
                raise ValueError('Logical hole or overlap')
            logical = last + 1
            rows.append(Extent(start, start + logical - begin, name))
    if ({e.name for e in rows} != names
            or {f'{n}_{slot}' for n in BASES} != {
                n for n in names if not n.endswith('-cow')}):
        raise ValueError('Missing extents')
    rows.sort()
    summary = [line for line in lines if line.startswith('super: ')]
    if len(summary) != len(rows):
        raise ValueError('Physical summary mismatch')
    prev = 2048
    for row, text in zip(rows, summary, strict=True):
        if (row.start < prev or row.end * SECTOR > SIZE
                or text != f'super: {row.start} .. {row.end}: '
                f'{row.name} ({row.end - row.start} sectors)'):
            raise ValueError('Overlapping or inconsistent physical range')
        prev = row.end
    return [e for e in rows if not e.name.endswith('-cow')]


def overlap(a: list[Extent], b: list[Extent]) -> tuple[int, int]:
    """Count main-group bytes only. COW reservations are excluded."""
    shared = other = 0
    for first in a:
        for second in b:
            size = max(0, min(first.end, second.end)
                       - max(first.start, second.start)) * SECTOR
            shared += size
            if first.name.removesuffix('_a') != second.name.removesuffix('_b'):
                other += size
    return shared, other


def totals(rows: list[Extent]) -> dict[str, int]:
    result = {}
    for item in rows:
        base = item.name[:-2]
        result[base] = result.get(base, 0) + (item.end - item.start) * SECTOR
    return result


def audit(a: Path, b: Path) -> None:
    left = read_view(a.read_text(), 'a')
    right = read_view(b.read_text(), 'b')
    sizes = {name: n * SECTOR for name, n in BASES.items()}
    if totals(left) != sizes:
        raise ValueError('Slot A differs from OTA partition lengths')
    shared, other = overlap(left, right)
    size_b = sum(totals(right).values())
    print('A main bytes', sum(sizes.values()), 'B main bytes', size_b)
    print('Main-group physical overlap', shared, 'bytes')
    print('Overlap across different partition names', other, 'bytes')
    print('Layout only. Bootability and live contents are unknown.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('a', 'b'):
        parser.add_argument(key, type=Path)
    audit(**vars(parser.parse_args()))
