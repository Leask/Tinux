"""Offline checks of the virtual install plan, traces and boot evidence."""

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(ROOT / 'tools'))
from install_menu import menu  # noqa: E402
from install_qemu import (  # noqa: E402
    END, SIZE, START, TOTAL, fixtures, proof, protected, region, writes,
)
from ufs_inventory import Inputs, SECTOR, baseline  # noqa: E402


def scsi(lun: int, cmd: int) -> str:
    return f'ufs_exec_scsi_cmd slot 1, lun {lun:#x}, opcode {cmd:#x}\n'


def write(start: int, size: int) -> str:
    return ('blk_co_pwritev blk 0x1 bs 0x2 '
            f'offset {start} bytes {size} flags 0x0\n')


CONTROL = ('ufs_exec_query_cmd slot 1, opcode 0x4\n' +
           ''.join(scsi(i, 0x28) for i in range(3)))


class Install(unittest.TestCase):
    def test_trace_boundaries(self):
        self.assertEqual(writes(CONTROL, False), 0)
        valid = CONTROL + scsi(2, 0x2a) + write(START, SECTOR)
        self.assertEqual(writes(valid, True), SECTOR)
        self.assertEqual(writes(CONTROL + scsi(2, 0x8a) +
                                write(END - SECTOR, SECTOR), True), SECTOR)
        with self.assertRaises(ValueError):
            writes(valid, False)
        for start, length in ((START - 1, 1), (START, 0),
                              (END - 1, 2), (END, SECTOR)):
            with self.subTest(offset=start), self.assertRaises(ValueError):
                writes(valid + write(start, length), True)

    def test_bad_commands_and_incomplete_traces(self):
        io = write(START, SECTOR)
        invalid = (scsi(0, 0x2a) + io, scsi(1, 0x8a) + io,
                   scsi(2, 0x42), scsi(2, 0x2a), io,
                   'bdrv_co_pwrite_zeroes', 'blk_co_pwritev truncated', '')
        for trace in invalid:
            with self.subTest(trace=trace), self.assertRaises(ValueError):
                writes(CONTROL + trace, True)

    def test_disposable_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            disks, plan = fixtures(out)
            profile = baseline(out, Inputs())
            number, _, first, last, ticket = plan.decode().split()
            self.assertEqual(int(number), profile.userdata)
            self.assertEqual(profile.extents[int(number) - 1],
                             (START // SECTOR, END // SECTOR - 1))
            self.assertEqual(first, region(disks[2], 0, 8 * SECTOR))
            self.assertEqual(last, region(disks[2], TOTAL - 8 * SECTOR,
                                          8 * SECTOR))
            self.assertEqual(ticket, region(disks[2], START, SECTOR))
            self.assertEqual(SIZE, 12 << 30)
            hashes = protected(disks)
            with disks[2].open('r+b') as disk:
                disk.seek(START)
                disk.write(bytes(SECTOR))
                disk.flush()
                self.assertNotEqual(ticket, region(disks[2], START, SECTOR))
                self.assertEqual(protected(disks), hashes)
                disk.seek(END)
                disk.write(b'x')
            self.assertNotEqual(protected(disks), hashes)
            with self.assertRaises(FileExistsError):
                fixtures(out)

    def test_only_two_linux_entries(self):
        debian = menu('debian')
        self.assertEqual(debian.replace(b'DEFAULT debian', b'DEFAULT rescue'),
                         menu('rescue'))
        self.assertEqual(debian.count(b'\nLABEL '), 2)
        self.assertEqual(debian.count(b'  INITRD /linux/initramfs\n'), 2)
        self.assertEqual(debian.count(b'rdinit=/tinux-init '), 1)
        self.assertEqual(debian.count(b'rdinit=/tinux-boot '), 1)
        for forbidden in (b'ANDROID', b'tinux.lab=install', b'detach'):
            self.assertNotIn(forbidden, debian)
        for label in ('android', 'install', 'part:boot_a', ''):
            with self.assertRaises(ValueError):
                menu(label)

    def test_interruption_requires_reseal(self):
        lines = [b'TINUX_USERDATA_RW', b'TINUX_INJECT_FAILURE',
                 b'TINUX_RESEALED', b'TINUX_REJECT provision',
                 b'reboot: Power down']
        proof(b'\n'.join(lines), 'interrupted')
        for i in range(len(lines)):
            with self.assertRaises(ValueError):
                proof(b'\n'.join(lines[:i] + lines[i + 1:]), 'interrupted')

    def test_rejects_unexpected_writable_state(self):
        log = b'TINUX_REJECT ticket\nreboot: Power down'
        proof(log, 'repeat')
        for invalid in (b'TINUX_USERDATA_RW', b'TINUX_DISK_HANDOFF',
                        b'TINUX_INSTALL_OK', b'Kernel panic'):
            with self.assertRaises(ValueError):
                proof(invalid + b'\n' + log, 'repeat')
