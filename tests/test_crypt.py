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
from crypt_menu import format_files, menu, new_plan  # noqa: E402
from install_wire import consume_permit, transfer  # noqa: E402
from rescue_qemu import sample, save  # noqa: E402
from usb_wire import sha  # noqa: E402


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
