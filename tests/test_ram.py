"""RAM-boot serial evidence, malformed guest output, and board deltas."""

import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from boot_ram import (  # noqa: E402
    HELPERS, PROOF, binaries, check_file, check_ram_log, newc, qemu,
)
from titan2_dtb import verify_delta  # noqa: E402

DOWN = b'reboot: Power down\n'
READY = b'TINUX_RECEIVING\n'
END = b'TINUX_RECEIVED\n'
OK = (READY + END + b'TINUX_HASH_OK\nTINUX_DETACHED\nTINUX_HANDOFF\n'
      + b'[1.5] sh[88]: ' + PROOF + b'\r\n' + DOWN)


class RamChecks(unittest.TestCase):
    def test_only_complete_ordered_success(self):
        check_ram_log(OK, 'ok')
        for token in (READY, END, b'TINUX_HASH_OK', b'TINUX_DETACHED',
                      b'TINUX_HANDOFF', PROOF, DOWN):
            with self.subTest(token=token), self.assertRaises(RuntimeError):
                check_ram_log(OK.replace(token, b''), 'ok')
        for bad in (OK.replace(READY + END, END + READY),
                    b'Kernel panic\n' + OK, b'TINUX_REJECT storage\n' + OK,
                    b'Not all loop devices detached\n' + OK):
            with self.assertRaises(RuntimeError):
                check_ram_log(bad, 'ok')

    def test_local_console_does_not_require_a_transport(self):
        args = qemu(Path('kernel'), Path('ram.img'), None, 'console=ttyAMA0')
        self.assertNotIn('-chardev', args)
        self.assertNotIn('-device', args)
        self.assertNotIn('-drive', args)
        self.assertEqual(args[args.index('-nic') + 1], 'none')
        first = b'TINUX_LOCAL_VT_1\n'
        second = b'TINUX_LOCAL_VT_2\n'
        log = b'TINUX_CONFIG_OK\n' + first + second + DOWN
        check_ram_log(log, 'local', pinned=True)
        with self.assertRaises(ValueError):
            check_ram_log(log, 'local')
        for bad in (log.replace(first, b''), log.replace(second, b''),
                    log.replace(first + second, second + first),
                    log.replace(second, READY + second), log + PROOF,
                    log + b'Kernel panic', log + b'EXT4-fs (loop0)',
                    log + b'using dummy_hcd', log.replace(DOWN, b''),
                    DOWN + log.replace(DOWN, b'')):
            with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                check_ram_log(bad, 'local', pinned=True)

    def test_running_kernel_config(self):
        pinned = b'TINUX_CONFIG_OK\n' + OK
        check_ram_log(pinned, 'ok', pinned=True)
        with self.assertRaises(RuntimeError):
            check_ram_log(OK, 'ok', pinned=True)
        with self.assertRaises(RuntimeError):
            check_ram_log(pinned, 'config', pinned=True)
        log = (b'Kernel config digest mismatch\n'
               b'TINUX_REJECT config\n' + DOWN)
        check_ram_log(log, 'config', pinned=True)
        with self.assertRaises(ValueError):
            check_ram_log(log, 'config')

    def test_rejections_must_match_stage(self):
        for case, start, reason, detail in (
                ('short', READY, b'transport', b'Stream length mismatch'),
                ('corrupt', READY + END, b'digest', b'Root digest mismatch'),
                ('disk', b'', b'storage', b'Unexpected block node vda')):
            log = start + detail + b'\nTINUX_REJECT ' + reason + b'\n' + DOWN
            check_ram_log(log, case)
            for wrong in (OK, log + b'EXT4-fs (loop0): mounted\n',
                          log.replace(detail, b'Unexpected block node mtdblock0'),
                          log.replace(reason, b'unknown')):
                with self.assertRaises(RuntimeError):
                    check_ram_log(wrong, case)

    def test_initramfs_alignment(self):
        data = newc({'first': b'b', 'second': b'xyz'})
        for name, contents in ((b'first', b'b'), (b'second', b'xyz'),
                               (b'TRAILER!!!', b'')):
            self.assertEqual(data[:6], b'070701')
            length = int(data[54:62], 16)
            namesize = int(data[94:102], 16)
            self.assertEqual(data[110:110 + namesize], name + b'\0')
            start = (110 + namesize + 3) & ~3
            self.assertEqual(data[start:start + length], contents)
            data = data[(start + length + 3) & ~3:]
        self.assertEqual(data, b'')

    def test_archive_allowlist_and_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            tar = Path(tmp) / 'guest.tar'
            for extra in (None, '../unknown', HELPERS[0], 'link'):
                with tarfile.open(tar, 'w') as out:
                    for name in HELPERS:
                        entry = tarfile.TarInfo(name)
                        entry.size = 1
                        out.addfile(entry, io.BytesIO(b'x'))
                    if extra:
                        entry = tarfile.TarInfo(extra)
                        if extra == 'link':
                            entry.type = tarfile.SYMTYPE
                        out.addfile(entry)
                if extra:
                    with self.assertRaises(ValueError):
                        binaries(tar)
                else:
                    self.assertEqual(set(binaries(tar)), set(HELPERS))
            with self.assertRaises(ValueError):
                check_file(tar, '0' * 64)

    def test_dtb_delta(self):
        before = b'status = "okay";\n' * 2 + b'width = <1440>;\n'
        after = before.replace(b'okay', b'disabled')
        verify_delta(before, after)
        for other in (before, after + b'extra\n',
                      after.replace(b'1440', b'720')):
            with self.assertRaises(ValueError):
                verify_delta(before, other)
