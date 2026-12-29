"""Offline invariants for the encrypted boot, payload and consent flow."""

import argparse
from pathlib import Path
import socket
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
from boot_ram import newc  # noqa: E402
from check_crypt_pair import check_prefix  # noqa: E402
from crypt_menu import (  # noqa: E402
    COMMON, INSTALL, INSTALL_ONLY, format_files, menu, new_plan, scripts,
    verify_pair,
)
from install_wire import consume_permit, transfer  # noqa: E402
from rescue_qemu import sample, save  # noqa: E402
from usb_wire import sha  # noqa: E402


class PairAudit(unittest.TestCase):
    def setUp(self):
        self.base = b'fixture'
        self.disk = scripts(COMMON) | {
            'tinux-target': b'plan', 'tinux-gpt': b'gpt',
            'tinux-luks': b'volume',
        }
        self.install = (self.disk | dict.fromkeys(INSTALL_ONLY, b'test')
                        | scripts(INSTALL))

    def check(self, virtual=False):
        prefix = self.base + b'\0'
        verify_pair(self.base, prefix + newc(self.disk),
                    prefix + newc(self.install), virtual)

    def test_login_is_volatile_and_manual(self):
        init = self.disk['tinux-crypt']
        unit = self.disk['tinux-usb.service']
        login = self.disk['tinux-usb-login']
        self.assertLess(init.index(b'cryptsetup open'), init.index(b'stage_login'))
        self.assertLess(init.index(b'mount -t btrfs -o rw'),
                        init.index(b'stage_login'))
        self.assertIn(b'cp /tinux-usb-login /run/usb', init)
        self.assertIn(b'ConditionKernelCommandLine=tinux.stage=disk', unit)
        self.assertIn(b'PropagatesStopTo=serial-getty@ttyGS0.service', unit)
        for token in (b'.wants/', b'WantedBy=', b'autologin', b'dummy_udc',
                      b'systemctl enable', b'/bin/login -f'):
            self.assertNotIn(token, init + unit + login)
        self.assertNotIn(b'/run/usb', self.install['tinux-stage'])

    def test_reject_stale_usb_helper_or_unit(self):
        for name in ('tinux-usb-login', 'tinux-usb.service'):
            self.disk[name] = self.install[name] = b'old'
            with self.assertRaisesRegex(ValueError, 'stale or missing ' + name):
                self.check()
            self.disk[name] = self.install[name] = scripts(COMMON)[name]

    def test_reject_old_formatter(self):
        self.check()
        formatter = self.install['tinux-format']
        self.assertIn(b'127.0.1.1 Tinux', formatter)
        self.install['tinux-format'] = formatter.replace(
            b'127.0.1.1 Tinux', b'127.0.1.1 tinux')
        with self.assertRaisesRegex(ValueError, 'stale or missing tinux-format'):
            self.check()

    def test_reject_stale_input_helper(self):
        self.install['tinux-input'] = b'old input handler'
        with self.assertRaisesRegex(ValueError, 'stale or missing tinux-input'):
            self.check()

    def test_mixed_pair(self):
        self.install['tinux-luks'] = b'another volume'
        with self.assertRaisesRegex(ValueError, 'mixed'):
            self.check()

    def test_no_installer_in_disk(self):
        for name in INSTALL_ONLY:
            with self.subTest(name=name):
                self.disk[name] = self.install[name]
                with self.assertRaisesRegex(ValueError, 'installer in disk'):
                    self.check()
                del self.disk[name]

    def test_wrong_profile_or_receiver(self):
        with self.assertRaisesRegex(ValueError, 'profile'):
            self.check(virtual=True)
        with self.assertRaisesRegex(ValueError, 'rescue prefix'):
            verify_pair(self.base, b'unrelated', b'unrelated', False)

    def test_signed_payload_mismatch(self):
        with patch('check_crypt_pair.PARTITION', 8):
            check_prefix(b'menu', b'menufoot')
            for boot in (b'menu', b'old!foot'):
                with self.assertRaises(ValueError):
                    check_prefix(b'menu', boot)


class Encrypted(unittest.TestCase):
    def test_menu(self):
        for virtual in (True, False):
            run = menu(virtual, False)
            setup = menu(virtual, True)
            self.assertIn(b'DEFAULT debian\n', run)
            self.assertIn(b'DEFAULT rescue\n', setup)
            self.assertNotIn(b'tinux.stage=install', run)
            for conf in (setup, run):
                self.assertIn(b'rdinit=/tinux-init tinux.rescue=1', conf)
                self.assertIn(b'rdinit=/tinux-crypt noresume', conf)
                self.assertNotIn(b'ANDROID', conf)
                if not virtual:
                    self.assertNotIn(b'systemd.run=', conf)
                    self.assertNotIn(b'tinux.ufs=pci', conf)

    def test_geometry(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            save(path, sample())
            plan = new_plan(path)
            self.assertNotIn('tinux-permit', plan)
            self.assertEqual(len(plan['tinux-gpt'].splitlines()), 5)
            self.assertNotEqual(plan['tinux-luks'],
                                plan['tinux-target'].split()[0])
            self.assertNotEqual(plan, new_plan(path))

    def test_reject_blank_enrollment(self):
        for value in (0, 255):
            args = argparse.Namespace(ticket=sha(bytes([value]) * 4096),
                                      install_root_sha256=sha(b'root'))
            with self.assertRaisesRegex(ValueError, 'blank'):
                format_files(args, b'dummy')

    def test_permit_is_one_use(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / 'permit'
            token.write_bytes(b'a' * 64)
            token.chmod(0o644)
            with self.assertRaises(ValueError):
                consume_permit(token)
            token.chmod(0o600)
            self.assertEqual(consume_permit(token), b'a' * 64)
            with self.assertRaises(FileExistsError):
                consume_permit(token)

    def test_rescue_or_mismatched_payload_cannot_authorize(self):
        wire = bytes(4100)
        ready = f'TINUX5 READY {len(wire)} {sha(wire)}\n'.encode()
        digest = sha(b'root')
        for frame in (b'TINUX1 READY ', ready + b'TINUX1 VERIFIED ',
                      ready + b'TINUX5 VERIFIED invalid\n',
                      ready + f'TINUX5 VERIFIED {digest} '.encode() +
                      b'x' * 36 + b'\n'):
            host, device = socket.socketpair()
            with host, device, patch('install_wire.consume_permit') as take:
                host.setblocking(False)
                device.sendall(frame)
                device.shutdown(socket.SHUT_WR)
                with self.assertRaises(ValueError):
                    transfer(host.fileno(), wire, digest, take)
                take.assert_not_called()

    def test_challenge_response(self):
        wire = bytes(4100)
        nonce = str(uuid.uuid4())
        token = b'b' * 64
        host, device = socket.socketpair()
        with host, device:
            host.setblocking(False)
            device.sendall((f'TINUX5 READY {len(wire)} {sha(wire)}\n'
                            f'TINUX5 VERIFIED {sha(wire)} {nonce}\n').encode())
            transfer(host.fileno(), wire, sha(wire), lambda: token)
            host.shutdown(socket.SHUT_WR)
            with device.makefile('rb') as stream:
                self.assertEqual(stream.read(), b'TINUX5 HELLO\n' + wire +
                                 f'TINUX5 ERASE {nonce}\n'.encode() + token)
