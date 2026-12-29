"""Synthetic USB evidence and boot container regression tests."""

from pathlib import Path
import socket
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from boot_ram import check_acm_log, send_acm  # noqa: E402
from menu_lab import (  # noqa: E402
    MODES, NAMES, PACK_START, PAGE, align, check_entries, check_handoff,
    config, v4,
)


class UsbChecks(unittest.TestCase):
    def test_serial_frames(self):
        ready = b'ACM_HOST READY 1234\n'
        end = b'ACM_HOST UNBOUND\n'
        ok = ready + b'ACM_HOST VERIFIED\n' + end
        check_acm_log(ok, 'ok', 1234)
        check_acm_log(ready + b'ACM_HOST DISCONNECT\n', 'short', 1234)
        check_acm_log(ready + b'ACM_HOST REJECT\n' + end, 'corrupt', 1234)
        for other in (b'', ok + end, ok.replace(end, b''),
                      ok.replace(b'1234', b'1235'), ok.replace(ready, b'')):
            with self.assertRaises(RuntimeError):
                check_acm_log(other, 'ok', 1234)

    def test_sender_waits_for_matching_size(self):
        for status in (b'READY 3\n', b'READY 9\n', b''):
            tx, rx = socket.socketpair()
            with tx, rx:
                rx.sendall(status + (b'VERIFIED\n' if status else b''))
                rx.shutdown(socket.SHUT_WR)
                if status == b'READY 3\n':
                    send_acm(tx, b'abc', 'ok')
                    self.assertEqual(rx.recv(3), b'abc')
                else:
                    with self.assertRaises(RuntimeError):
                        send_acm(tx, b'abc', 'ok')
                    # The rejected frame may leave VERIFIED unread.
                    # A full close can reset a Linux socket in that state.
                    tx.shutdown(socket.SHUT_WR)
                    self.assertEqual(rx.recv(3), b'')

    def test_boot_header(self):
        image = bytearray(PAGE * 2)
        struct.pack_into('<8s4I', image, 0, b'ANDROID!', 100, 0, 5, 1584)
        struct.pack_into('<I', image, 40, 4)
        self.assertEqual(v4(image), (bytes(100), 5))
        for where, value in [(8, PAGE + 1), (12, 50), (40, 3), (20, 0)]:
            bad = image.copy()
            struct.pack_into('<I', bad, where, value)
            with self.assertRaises(ValueError):
                v4(bad)

    def test_entries(self):
        loader = bytes(56) + b'ARM\x64' + bytes(4)
        files = {name: name.encode() for name in NAMES}
        data = bytearray(PACK_START + (1 + len(files)) * PAGE)
        data[:len(loader)] = loader
        struct.pack_into('<Q', data, 16, align(len(data), 65536))
        struct.pack_into('<8sIIQ', data, PACK_START, b'T2BOOTPK', 2,
                         len(files), len(data))
        for n, (name, content) in enumerate(files.items()):
            offset = PACK_START + (n + 1) * PAGE
            struct.pack_into('<56sQQ', data, PACK_START + 24 + n * 72,
                             name.encode(), offset, len(content))
            data[offset:offset + len(content)] = content
        check_entries(data, loader, files)
        for pos in (0, 16, PACK_START, PACK_START + 24 + 56,
                    PACK_START + 2 * PAGE):
            bad = data.copy()
            bad[pos] ^= 1
            with self.assertRaises(ValueError):
                check_entries(bad, loader, files)

    def test_board_local_menu(self):
        local = config('capacity-local')
        self.assertEqual(local.splitlines(), [
            b'MENU TITLE Tinux LAB ONLY',
            b'TIMEOUT 200',
            b'DEFAULT android',
            b'LABEL android',
            b'  ANDROID /android/Image',
            b'LABEL linux',
            b'  LINUX /linux/Image.gz',
            b'  FDT /linux/board.dtb',
            b'  INITRD /linux/initramfs',
            b'  APPEND console=tty0 rdinit=/tinux-init panic=5 noresume',
        ])
        self.assertIn(b'TIMEOUT 50\n', config('capacity'))
        self.assertIn(b'console=ttyAMA0 ', config('local'))
        with self.assertRaises(ValueError):
            config('unknown')

    def test_console_is_a_separate_mode(self):
        menu = config('capacity-console')
        self.assertIn(b'console=tty0 ', menu)
        self.assertIn(b'DEFAULT android', menu)
        self.assertIn(b'systemd.mask=serial-getty@ttyGS0.service', menu)
        self.assertIn(b'tinux.console=1', menu)
        self.assertNotIn(b'tinux.keytest=1', menu)
        for mode in set(MODES) - {'capacity-console'}:
            self.assertNotIn(b'tinux.console=1', config(mode))

    def test_debian_handset_menu(self):
        menu = config('capacity-debian')
        self.assertIn(b'TIMEOUT 200\nDEFAULT android\n', menu)
        self.assertIn(b'APPEND console=tty0 rdinit=/tinux-init ', menu)
        self.assertIn(b'systemd.run="/bin/sh /run/tinux/proof"', menu)
        self.assertIn(b'systemd.getty_auto=no ', menu)
        self.assertIn(b'systemd.mask=getty@tty1.service ', menu)
        self.assertIn(b'tinux.keytest=1\n', menu)
        for mode in set(MODES) - {'capacity-debian'}:
            self.assertNotIn(b'tinux.keytest', config(mode))

    def test_default_and_handoff(self):
        self.assertIn(b'DEFAULT android\n', config('capacity'))
        self.assertIn(b'DEFAULT linux\n', config('recovery'))
        for mode in MODES:
            self.assertNotIn(b'UFS on', config(mode))
            self.assertNotIn(b'part:', config(mode))
        start = (b'[titan2-boot] stage 2 alive\n'
                 b'[titan2-boot] entries from config: 0x2\n'
                 b'[titan2-boot] UFS not enabled in the pack\n'
                 b'[titan2-boot] LK boot mode 0x0\n')
        android = (start + b'[titan2-boot] entry android from pack\n'
                   b'[titan2-boot] starting Android\n'
                   b'Linux version 6.1.145-android14-test')
        linux = (start + b'[titan2-boot] entry linux from pack\n'
                 b'[titan2-boot] starting Linux\nLinux version 7.2.0 test')
        with self.assertRaises(RuntimeError):
            check_handoff(android, 'recovery')
        recovery = android.replace(b'mode 0x0', b'mode 0x2')
        check_handoff(recovery, 'recovery')
        check_handoff(linux, 'linux')
        self.assertIn(b'DEFAULT linux\n', config('local'))
        check_handoff(linux, 'local')
        with self.assertRaises(RuntimeError):
            check_handoff(android, 'local')
        check_handoff(android, 'android')
        for bad in (android, linux + android, linux.replace(start, b'')):
            with self.assertRaises(RuntimeError):
                check_handoff(bad, 'linux')
