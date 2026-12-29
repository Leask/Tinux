"""Synthetic host transport, Android ramdisk and offline backup checks."""

import contextlib
import io
from pathlib import Path
import socket
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from menu_lab import check_first_stage  # noqa: E402
from stock_boot import LZ4, PAGE, ramdisks  # noqa: E402
from usb_wire import (  # noqa: E402
    ACK, HELLO, check_evidence, check_keyboard, expect, sha, transfer,
)
from tty_status import events  # noqa: E402
from verify_backup import compare  # noqa: E402


class Transport(unittest.TestCase):
    data = b'z' * 5100
    root = sha(b'fixture')
    ready = f'TINUX1 READY {len(data)} {sha(data)}\n'.encode()
    success = f'TINUX1 VERIFIED {root}\n'.encode()

    def exchange(self, frames, case='ok', fails=False):
        client, peer = socket.socketpair()
        with client, peer:
            client.setblocking(False)
            peer.sendall(frames)
            peer.shutdown(socket.SHUT_WR)
            if fails:
                with self.assertRaises((OSError, ValueError)):
                    transfer(client.fileno(), self.data, self.root, case)
            else:
                transfer(client.fileno(), self.data, self.root, case)
            client.shutdown(socket.SHUT_WR)
            with peer.makefile('rb') as reader:
                return reader.read()

    def test_frames(self):
        frames = self.ready + self.success
        self.assertEqual(self.exchange(frames), HELLO + self.data + ACK)
        self.assertEqual(self.exchange(self.ready, 'short'),
                         HELLO + self.data[:4096])
        self.assertEqual(self.exchange(frames, 'bad-ack'),
                         HELLO + self.data + b'TINUX1 BAD\n')
        corrupted = self.exchange(self.ready + b'TINUX1 REJECT\n', 'corrupt')
        self.assertNotEqual(corrupted, HELLO + self.data + ACK)
        self.assertTrue(corrupted.endswith(self.data[1:] + ACK))

    def test_wrong_peer_or_root(self):
        for ready in (b'', self.ready[:-1], self.ready.replace(b'51', b'61'),
                      b'UNKNOWN\n', self.ready[:-6] + b'wrong\n'):
            self.assertEqual(self.exchange(ready, fails=True), HELLO)
        for status in (self.success[:-1], self.success[:-6] + b'wrong\n'):
            self.assertEqual(self.exchange(self.ready + status, fails=True),
                             HELLO + self.data)

    def test_repeated_terminal_heartbeat(self):
        tx, rx = socket.socketpair()
        with tx, rx:
            tx.sendall(b'TINUX2 PROMPT\nTINUX2 DEBIAN_OK\n' * 2)
            tx.sendall(b'TINUX2 OK_T\nTINUX2 PROMPT\nTINUX2 END\n')
            self.assertEqual(list(events(rx.fileno(), 1)),
                             ['DEBIAN_OK', 'PROMPT', 'OK_T', 'END'])

    def test_unknown_and_unfinished_status(self):
        for bad in (b'unknown\n', b'x' * 50, b'TINUX2 OK_T'):
            tx, rx = socket.socketpair()
            with tx, rx:
                tx.sendall(b'TINUX2 DEBIAN_OK\n' + bad)
                tx.shutdown(socket.SHUT_WR)
                with self.assertRaises((ValueError, OSError)):
                    list(events(rx.fileno(), 1))

    def test_timeout(self):
        client, peer = socket.socketpair()
        with client, peer, self.assertRaises(TimeoutError):
            expect(client.fileno(), HELLO, 0)

    def test_vt_readback_after_handoff(self):
        vt = b'sh[2]: TINUX_VT_OK tty1 readback\n'
        log = (b'TINUX_CONFIG_OK\nTINUX_RECEIVING\nTINUX_USB_BIND\n'
               b'using dummy_hcd\nttyACM0: USB ACM\nTINUX_USB_WAIT\n'
               b'TINUX_USB_WIRE_OK\nTINUX_RECEIVED\nTINUX_HASH_OK\n'
               b'TINUX_USB_UNBOUND\nTINUX_DETACHED\nTINUX_HANDOFF\n'
               b'sh[2]: TINUX_RAM_OK trixie aarch64 systemd tmpfs '
               b'no-loop no-swap\n' + vt + b'Power down\n')
        check_evidence(log, 'ok')
        for invalid in (log.replace(vt, b''), log + vt,
                        vt + log.replace(vt, b'')):
            with self.assertRaises(RuntimeError):
                check_evidence(invalid, 'ok')

    def test_keyboard_requires_an_ordered_result(self):
        ready = b'Keyboard check ready\n'
        result = b'Keyboard check result KEYBOARD OK\n'
        vt = b'TINUX_VT_OK tty1 readback\n'
        log = vt + ready + result + b'Power down\n'
        check_keyboard(log, 'key-ok')
        wrong = log.replace(b'KEYBOARD OK', b'T NOT CONFIRMED')
        check_keyboard(wrong, 'key-wrong')
        for bad in (wrong, log + result, log.replace(ready, b''),
                    log.replace(vt, b''), result + log.replace(result, b'')):
            with self.assertRaises(RuntimeError):
                check_keyboard(bad, 'key-ok')
        with self.assertRaises(RuntimeError):
            check_keyboard(log, 'key-wrong')

    def test_reject_virtual_board(self):
        log = (b'TINUX_CONFIG_OK\nTINUX_RECEIVING\n'
               b'TINUX_REJECT board\nPower down\n')
        check_evidence(log, 'board')
        for extra in (b'TINUX_HANDOFF\n', b'TINUX_USB_BIND\n',
                      b'Kernel panic\n', b'EXT4-fs (loop0)\n'):
            with self.assertRaises(RuntimeError):
                check_evidence(log + extra, 'board')


class StockChecks(unittest.TestCase):
    def setUp(self):
        self.vendor = bytearray(4 * PAGE)
        self.generic = bytearray(2 * PAGE)
        self.platform, self.recovery, self.init = (
            LZ4 + b'P', LZ4 + b'R', LZ4 + b'I')
        struct.pack_into('<8sII', self.vendor, 0, b'VNDRBOOT', 4, PAGE)
        struct.pack_into('<I', self.vendor, 24, 10)
        struct.pack_into('<IIQ4I', self.vendor, 2096, 2128, 8, 0x47C80000,
                         216, 2, 108, 0)
        self.vendor[PAGE:PAGE + 10] = self.platform + self.recovery
        struct.pack_into('<III', self.vendor, 3 * PAGE, 5, 0, 1)
        struct.pack_into('<III', self.vendor, 3 * PAGE + 108, 5, 5, 2)
        struct.pack_into('<8s4I', self.generic, 0, b'ANDROID!', 0, 5, 0, 1584)
        struct.pack_into('<I', self.generic, 40, 4)
        self.generic[PAGE:PAGE + 5] = self.init

    def test_composition(self):
        self.assertEqual(ramdisks(self.vendor, self.generic, False),
                         self.platform + self.init)
        self.assertEqual(ramdisks(self.vendor, self.generic, True),
                         self.platform + self.recovery + self.init)

    def test_bad_extents_and_encoding(self):
        for pos in (0, 8, 24, 2096, 2124, PAGE, 3 * PAGE + 112,
                    3 * PAGE + 116):
            bad = self.vendor.copy()
            bad[pos] ^= 1
            with self.assertRaises(ValueError):
                ramdisks(bad, self.generic, False)
        for bad in (self.generic[:PAGE], self.generic[4:], b''):
            with self.assertRaises(ValueError):
                ramdisks(self.vendor, bad, True)

    def test_init_is_not_a_boot(self):
        start = (b'Freeing initrd memory: 5K\nRun /init as init process\n'
                 b'init: init first stage started!\n'
                 b'init: Loading module /lib/modules/aee_hangdet.ko\n')
        trace = b'pc : readl+0 [aee_hangdet]\nKernel panic'
        self.assertEqual(check_first_stage(start + trace), 'readl')
        trace2 = (b'pc : __arm_smccc_smc+0\nlr : kwdt_thread+0 '
                  b'[aee_hangdet]\nKernel panic')
        self.assertEqual(check_first_stage(start + trace2), 'kwdt_thread')
        for bad in (start, trace, start + b'Kernel panic',
                    start + trace.replace(b'readl', b'unrelated')):
            with self.assertRaises(RuntimeError):
                check_first_stage(bad)


class OfflineBackup(unittest.TestCase):
    def test_extents_and_independent_reads(self):
        layout = {'test': (8, 4, sha(b'head'))}
        with tempfile.TemporaryDirectory() as temp, \
                contextlib.redirect_stdout(io.StringIO()):
            stock, a, b = [Path(temp) / n for n in ('stock', 'a', 'b')]
            for folder in (stock, a, b):
                folder.mkdir()
            (stock / 'test.img').write_bytes(b'head')
            source = a / 'test_a.img'
            source.write_bytes(b'headtail')
            second = b / 'test_a.img'
            second.write_bytes(b'headtail')
            compare(stock, [], layout)
            compare(stock, [a, b], layout)
            for pair in ([a], [a, a]):
                with self.assertRaises(ValueError):
                    compare(stock, pair, layout)
            for bad in (b'head', b'headmore', b'bad!tail'):
                second.write_bytes(bad)
                with self.assertRaises(ValueError):
                    compare(stock, [a, b], layout)
            second.unlink()
            second.symlink_to(source)
            with self.assertRaises(ValueError):
                compare(stock, [a, b], layout)
