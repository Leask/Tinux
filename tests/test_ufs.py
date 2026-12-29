"""Synthetic paired GPT and disk inventory checks. No device inputs."""

import contextlib
import hashlib
import io
import json
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from ufs_inventory import Inputs, baseline, check_reports, main  # noqa: E402


def fragments() -> dict:
    """A tiny disk with two-sector partitions separated by free space."""
    mbr = bytearray(4096)
    mbr[510:512] = b'\x55\xaa'
    mbr[450] = 0xee
    struct.pack_into('<II', mbr, 454, 1, 511)
    table = bytearray(12288)
    for i in range(77):
        start = 8 + i * 4
        struct.pack_into('<16s16sQQQ72s', table, i * 128, b'type',
                         (i + 1).to_bytes(16, 'little'), start, start + 1, 0,
                         f'test{i}'.encode('utf-16le'))
    parts = {'protective-mbr': (0, mbr)}
    for copy, here, other, entries in (
            ('primary', 1, 511, 2), ('secondary', 511, 1, 504)):
        header = bytearray(4096)
        struct.pack_into('<8sIIIIQQQQ16sQIII', header, 0, b'EFI PART',
                         65536, 92, 0, 0, here, other, 8, 503, bytes(16),
                         entries, 77, 128, 0)
        parts[f'{copy}-header'] = (here, header)
        parts[f'{copy}-table'] = (entries, table.copy())
    return parts


def save(folder: Path, parts: dict, *, bad_crc: str = '') -> None:
    # Recalculate all other checksums, including those for invalid layouts.
    for name in ('primary', 'secondary'):
        header = parts[f'{name}-header'][1]
        table = parts[f'{name}-table'][1]
        crc = zlib.crc32(table[:77 * 128])
        struct.pack_into('<I', header, 88, crc ^ (bad_crc == name + '-table'))
        struct.pack_into('<I', header, 16, 0)
        crc = zlib.crc32(header[:92])
        struct.pack_into('<I', header, 16, crc ^ (bad_crc == name + '-header'))
    rows = []
    for name, (lba, data) in parts.items():
        rows.append({'name': name, 'lba': lba, 'bytes': len(data),
                     'sector': 4096, 'reads_match': True,
                     'sha256': hashlib.sha256(data).hexdigest()})
        for n in (1, 2):
            (folder / f'{name}.{n}.img').write_bytes(data)
    (folder / 'gpt.json').write_text(json.dumps(rows))


def report() -> dict:
    idle = {'ro': 1, 'swap': 0, 'holders': 0, 'mounts': 0}
    return {
        'controller': '/soc@0/ufshci@112b0000', 'lun': 3,
        'logical_block_bytes': 4096, 'sectors_512': 4096, **idle,
        'partitions': [
            {'number': i + 1, 'start_512': 64 + i * 32, 'sectors_512': 16,
             **idle} for i in range(77)
        ],
    }


class Inventory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        save(self.folder, fragments())
        self.paths = [self.folder / f'capture{i}' for i in (1, 2)]
        for path in self.paths:
            path.write_text(json.dumps(report()))

    def compare(self):
        inputs = Inputs()
        disk = baseline(self.folder, inputs)
        check_reports(disk, 3, self.paths, inputs)

    def test_complete_profiles(self):
        disk = baseline(self.folder, Inputs())
        self.assertEqual(disk.blocks, 512)
        self.assertEqual(len(disk.extents), 77)
        self.assertEqual(disk.extents[0], (8, 9))
        self.compare()

    def test_both_crcs_on_both_copies(self):
        for copy in ('primary', 'secondary'):
            for kind in ('table', 'header'):
                bad = f'{copy}-{kind}'
                save(self.folder, fragments(), bad_crc=bad)
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    baseline(self.folder, Inputs())

    def test_semantic_corruption_with_valid_crcs(self):
        for part, offset, value in (
                ('protective-mbr', 450, 0), ('protective-mbr', 462, 1),
                ('secondary-header', 32, 2), ('secondary-header', 72, 0),
                ('primary-header', 56, 1), ('primary-header', 8, 1),
                ('primary-table', 56, 65), ('primary-table', 12000, 9)):
            parts = fragments()
            parts[part][1][offset] = value
            save(self.folder, parts)
            with self.subTest(part=part, offset=offset), \
                    self.assertRaises(ValueError):
                baseline(self.folder, Inputs())

    def test_bad_extents_even_when_copies_agree(self):
        for start, end in ((7, 8), (9, 12), (11, 10), (504, 504)):
            parts = fragments()
            for copy in ('primary-table', 'secondary-table'):
                struct.pack_into('<QQ', parts[copy][1], 128 + 32, start, end)
            save(self.folder, parts)
            with self.subTest(start=start), self.assertRaises(ValueError):
                baseline(self.folder, Inputs())

    def test_empty_or_duplicate_entries(self):
        for position, length in ((0, 16), (16, 16), (56, 72)):
            parts = fragments()
            for copy in ('primary-table', 'secondary-table'):
                t = parts[copy][1]
                field = t[position:position + length]
                value = field if position else bytes(16)
                t[128 + position:128 + position + length] = value
            save(self.folder, parts)
            with self.subTest(at=position), self.assertRaises(ValueError):
                baseline(self.folder, Inputs())

    def test_no_aliases_or_partial_reads(self):
        first = self.folder / 'primary-table.1.img'
        second = self.folder / 'primary-table.2.img'
        second.write_bytes(first.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            baseline(self.folder, Inputs())
        second.write_bytes(bytes(12288))
        with self.assertRaises(ValueError):
            baseline(self.folder, Inputs())
        second.unlink()
        second.hardlink_to(first)
        with self.assertRaises(ValueError):
            baseline(self.folder, Inputs())
        second.unlink()
        second.symlink_to(first)
        with self.assertRaises(ValueError):
            baseline(self.folder, Inputs())

    def test_manifest_validation(self):
        path = self.folder / 'gpt.json'
        valid = path.read_text()
        for field, value in (('sha256', '0' * 64), ('reads_match', 1),
                             ('lba', False), ('sector', 512),
                             ('name', '../unexpected'), ('other', 1)):
            rows = json.loads(valid)
            rows[0][field] = value
            path.write_text(json.dumps(rows))
            with self.subTest(field=field), self.assertRaises(ValueError):
                baseline(self.folder, Inputs())

    def test_busy_or_unlocked_nodes(self):
        for field, value in (('ro', 0), ('ro', True), ('ro', 1.0),
                             ('holders', 1), ('mounts', 1), ('swap', 1)):
            for child in (False, True):
                data = report()
                node = data['partitions'][-1] if child else data
                node[field] = value
                self.paths[1].write_text(json.dumps(data))
                with self.subTest(field=field, child=child), \
                        self.assertRaises(ValueError):
                    self.compare()

    def test_reports_must_match_the_entire_lun(self):
        for key, value in (('controller', 'other'), ('lun', 4),
                           ('sectors_512', 512), ('logical_block_bytes', 512),
                           ('partitions', []), ('extra', 'unexpected')):
            bad = report()
            bad[key] = value
            self.paths[0].write_text(json.dumps(bad))
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.compare()
        for key, value in (('start_512', 8), ('sectors_512', 8),
                           ('number', 2)):
            bad = report()
            bad['partitions'][0][key] = value
            self.paths[0].write_text(json.dumps(bad))
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.compare()

    def test_duplicate_keys_and_repeated_report(self):
        valid = self.paths[1].read_text()
        self.paths[1].write_text('{"lun":3,' + valid[1:])
        with self.assertRaises(ValueError):
            self.compare()
        self.paths[1] = self.paths[0]
        with self.assertRaises(ValueError):
            self.compare()

    def test_aggregate_output_on_invalid_file(self):
        self.paths[0].write_text('private diagnostic')
        argv = ['check', str(self.folder), '--lun', '3', '--reports',
                *map(str, self.paths)]
        messages = io.StringIO()
        with patch.object(sys, 'argv', argv), \
                contextlib.redirect_stdout(messages), \
                contextlib.redirect_stderr(messages):
            self.assertEqual(main(), 1)
        self.assertEqual(messages.getvalue(), 'TINUX_REJECT REPORTS\n')
