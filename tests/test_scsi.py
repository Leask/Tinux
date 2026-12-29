"""Regression tests for Android observations and QEMU UFS controls."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from scsi_topology import (  # noqa: E402
    ANDROID_HOST,
    ANDROID_NODE,
    Observation,
    main,
    observe,
)
from test_ufs import fragments, save  # noqa: E402
from ufs_inventory import Layout  # noqa: E402
from ufs_qemu import check_guest, trace_check  # noqa: E402

PCI = '/sys/devices/platform/4010000000.pcie/pci0000:00/0000:00:01.0'
DISK = Layout(512, ((8, 9), (12, 13)))


def snapshot(*, pci=False, missing=False, ro=1):
    node = 'qemu-pci' if pci else ANDROID_NODE
    host = (PCI if pci else ANDROID_HOST) + '/host3'
    rows = [f'NODE {node}', 'TINUX_SCSI_V1', f'HOST host3 {host}']
    for n in (0, 1, 2, 49456, 49476, 49488):
        if n == 1 and missing:
            continue
        address = f'3:0:0:{n}'
        link = f'{host}/target3:0:0/{address}'
        rows.append(f'SCSI {address} {link} {30 if n > 2 else 0}')
        if n > 2:
            continue
        name = ('sdc', 'sda', 'sdb')[n]
        path = f'{link}/block/{name}'
        size = 4096 if n == 2 else 8192
        rows.append(f'DISK {name} {path} 4096 {size} {ro}')
        if n == 2:
            for i, start in ((2, 96), (1, 64)):
                rows.append(f'PART {name}{i} {path}/{name}{i} '
                            f'{i} {start} 16 {ro}')
    rows.append('TINUX_SCSI_END')
    return ('\n'.join(rows) + '\n').encode()


def guest(first, second=None):
    return first + (second or first) + b'TINUX_QEMU_END\nreboot: Power down\n'


class Topology(unittest.TestCase):
    def test_reordered_device_names_and_partitions(self):
        self.assertEqual(observe(snapshot(ro=0), DISK), Observation(3, 2, 0))
        self.assertEqual(observe(snapshot(), DISK), Observation(3, 2, 5))

    def test_reject_bad_ancestry_or_extent(self):
        data = snapshot()
        cases = [
            (b'/soc/', b'/other/'), (b'/host3/', b'/host4/'),
            (b'3:0:0:49456', b'3:0:0:49455'), (b'49476 30', b'49476 0'),
            (b'DISK sdc', b'DISK sdb'), (b'/block/sda', b'/block/sdb'),
            (b'sdb1 1 64', b'sdb1 1 8'), (b'sdb2 2 96', b'sdb2 1 96'),
            (b' 16 1\n', b' 16 2\n'), (b'4096 8192', b'512 8192'),
            (b' 8192 1', b' 8193 1'), (b'TINUX_SCSI_END', b''),
        ]
        for old, new in cases:
            self.assertIn(old, data)
            with self.subTest(field=old), self.assertRaises(ValueError):
                observe(data.replace(old, new, 1), DISK)

    def test_missing_extra_and_duplicate_records(self):
        data = snapshot()
        first = data.splitlines()[3]
        for bad in (snapshot(missing=True), data + b'other\n',
                    data.replace(first, first + b'\n' + first),
                    data.replace(first, b'UNKNOWN'), snapshot(pci=True)):
            with self.assertRaises(ValueError):
                observe(bad, DISK)

    def test_reject_changed_private_snapshots_without_echo(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            save(folder, fragments())
            one, two = folder / 'first', folder / 'second'
            one.write_bytes(snapshot())
            two.write_bytes(b'private observation')
            output = io.StringIO()
            argv = ['check', tmp, str(one), str(two)]
            with patch.object(sys, 'argv', argv), \
                    contextlib.redirect_stderr(output), \
                    contextlib.redirect_stdout(output):
                self.assertEqual(main(), 1)
            self.assertEqual(output.getvalue(),
                             'TINUX_REJECT ANDROID_TOPOLOGY\n')


class Emulation(unittest.TestCase):
    def test_controls(self):
        for case, options, result in (
                ('readonly', {}, 'readonly-observed'),
                ('writable', {'ro': 0}, 'reject-writable'),
                ('missing', {'missing': True}, 'reject-missing')):
            data = guest(snapshot(pci=True, **options))
            self.assertEqual(check_guest(data, DISK, case), result)

    def test_fail_closed(self):
        good = snapshot(pci=True)
        for bad in (guest(snapshot(pci=True, missing=True)),
                    guest(good, snapshot(pci=True, ro=0)),
                    guest(good).replace(b'Power down', b''),
                    guest(good).replace(b' 16 1\n', b' 16 0\n'),
                    guest(good) + b'Kernel panic'):
            with self.assertRaises(ValueError):
                check_guest(bad, DISK, 'readonly')

    def test_trace_coverage(self):
        query = 'ufs_exec_query_cmd slot 0, opcode 0x6\n'
        read = 'ufs_exec_scsi_cmd slot 0, lun 0x{}, opcode 0x28\n'
        trace = query + ''.join(read.format(i) for i in range(3))
        self.assertEqual(trace_check(trace, 'readonly'), (3, 1))
        for bad in (trace[len(query):], trace + 'blk_co_pwritev event\n',
                    trace + 'bdrv_co_pwrite_zeroes event\n',
                    trace + read.format(3), trace + 'unknown event\n',
                    trace.replace('0x6', '0x2'), trace + 'truncated'):
            with self.assertRaises(ValueError):
                trace_check(bad, 'readonly')
        for opcode in ('2a', '42', '8a', '93', '35'):
            with self.subTest(op=opcode), self.assertRaises(ValueError):
                trace_check(trace + read.format(0).replace('28', opcode),
                            'readonly')
