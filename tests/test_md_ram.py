"""Diskless handoff checks using only in-memory wire data and temp files."""

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import titan2_md_bundle as bundle  # noqa: E402
import titan2_md_menu as menu  # noqa: E402
import titan2_md_pid1 as pid  # noqa: E402
from titan2_gpu import installed_menu  # noqa: E402


class BundleTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.base = self.folder / 'source'
        self.record = self.base / bundle.RECORD
        self.record.parent.mkdir(parents=True)
        self.record.write_bytes(bytes(2432))
        (self.base / 'md_cmn').mkdir()
        self.data = bundle.pack(self.base)
        self.digest = sha256(self.data).hexdigest()
        self.image = b'mock container'
        for key, value in [('IMAGE', len(self.image)),
                           ('FIRMWARE', sha256(self.image).hexdigest())]:
            change = patch.object(bundle, key, value)
            change.start()
            self.addCleanup(change.stop)

    def test_layout(self):
        target = self.folder / 'ram'
        with patch.object(os, 'chown'):
            bundle.install(target, self.image, self.data, self.digest, 45)
        self.assertEqual(bundle.pack(target / 'store/ro/nvdata'), self.data)
        self.assertFalse(list((target / 'store/rw').iterdir()))
        self.assertEqual((target / 'modem.img').read_bytes(), self.image)
        pin = target / 'store/ro/nvdata' / bundle.RECORD
        self.assertEqual(pin.stat().st_mode & 0o777, 0o440)

    def test_corrupt(self):
        for image, data in ((b'x', self.data), (self.image, self.data[:-1])):
            with self.assertRaises(ValueError):
                bundle.validate(image, data, self.digest)

    def test_truncated(self):
        for size in range(len(self.data)):
            with self.assertRaises(ValueError):
                list(bundle.records(self.data[:size]))

    def test_extra_fields(self):
        for name in ('md', 'md/../oops', '/md/file', 'md//x', 'md/x\n',
                     'md/new/name', 'md_cmn/.', 'other', bundle.RECORD):
            record = bundle.HEADER.pack(len(name), 0) + name.encode()
            with self.assertRaises(ValueError):
                list(bundle.records(self.data + record))

    def test_aliases(self):
        path = self.base / 'md_cmn/link'
        path.symlink_to(self.record)
        with self.assertRaises(ValueError):
            bundle.pack(self.base)
        path.unlink()
        os.link(self.record, path)
        with self.assertRaises(ValueError):
            bundle.pack(self.base)

    def transfer(self, frame):
        with redirect_stdout(StringIO()):
            a, b = socket.socketpair()
            with a, b, patch.object(bundle, 'install') as install:
                a.sendall(frame)
                a.shutdown(socket.SHUT_WR)
                pid.receive(b.fileno(), b'x' * 32, self.digest)
                install.assert_called_once_with(pid.SPOOL, self.image,
                                                self.data, self.digest, pid.FS,
                                                pid.RPC)
                b.shutdown(socket.SHUT_WR)
                self.assertEqual(a.recv(256), b'MD1 ' + b'x' * 32 + b'\nOK\n')

    def test_framing(self):
        packet = (b'MDRAM\n' + len(self.data).to_bytes(4, 'big')
                  + self.image + self.data + b'ARM\n')
        self.transfer(packet)
        for frame in (packet[:-1], packet[:10], packet[1:],
                      b'MDRAM\n' + bytes(4), b'MDRAM\n' + b'\xff' * 4):
            with self.assertRaises(ValueError):
                self.transfer(frame)

    def test_only_one_start_even_on_failure(self):
        modem = pid.Trial()
        with (patch.object(pid, 'diskless'), patch.object(pid, 'parameters'),
              patch.object(pid, 'unused'), patch.object(pid, 'battery'),
              patch.object(pid, 'step'), patch.object(pid, 'write') as send):
            send.side_effect = OSError('simulated')
            with self.assertRaises(OSError):
                modem.start_guarded()
            with self.assertRaises(ValueError):
                modem.start_guarded()
            send.assert_called_once_with(pid.md.FSM, 'start')

    def test_no_start_when_guard_rejects(self):
        for key in ('diskless', 'parameters', 'unused', 'battery'):
            with (patch.object(pid, 'diskless'), patch.object(pid, 'parameters'),
                  patch.object(pid, 'unused'), patch.object(pid, 'battery'),
                  patch.object(pid, 'write') as send):
                getattr(pid, key).side_effect = ValueError
                with self.assertRaises(ValueError):
                    pid.Trial().start_guarded()
                send.assert_not_called()


class KernelHealthTest(unittest.TestCase):
    def test_oops_policy(self):
        with patch.object(pid, 'read', side_effect=['1', '0', '0']):
            pid.kernel_health()
        for reads in (['0'], ['1', '10'], ['1', '0', '128'],
                      ['1', '0', '640'], ['1', '0', 'invalid']):
            with (self.subTest(reads=reads),
                  patch.object(pid, 'read', side_effect=reads),
                  self.assertRaises(ValueError)):
                pid.kernel_health()

    def test_refuse_usb_after_oops(self):
        with (patch.object(pid, 'step'), patch.object(pid, 'diskless'),
              patch.object(pid, 'APU') as apu,
              patch.object(pid, 'read', return_value=pid.IDLE),
              patch.object(pid, 'parameters'), patch.object(pid, 'unused'),
              patch.object(pid, 'Trial'), patch.object(pid.ready, 'state'),
              patch.object(pid, 'kernel_health', side_effect=ValueError) as gate,
              patch.object(pid, 'usb') as usb):
            apu.exists.return_value = True
            with self.assertRaises(ValueError):
                pid.run()
            gate.assert_called_once_with()
            usb.assert_not_called()

    def test_recheck_before_modem_start(self):
        with (patch.object(pid, 'read', side_effect=['1', '0', '128']),
              patch.object(pid, 'write') as send):
            with self.assertRaises(ValueError):
                pid.Trial().start_guarded()
            send.assert_not_called()


class MenuTest(unittest.TestCase):
    def test_manual_only(self):
        prior = installed_menu()
        ram = menu.config(prior)
        self.assertIn(b'TIMEOUT 0\nDEFAULT rescue\n', ram)
        self.assertEqual(ram.count(b'\nLABEL '), 2)
        self.assertIn(prior[prior.index(b'LABEL rescue\n'):], ram)
        lab = ram.split(b'LABEL md\n', 1)[1]
        self.assertIn(b' oops=panic panic=0 ', lab)
        self.assertEqual(lab.count(b' panic='), 1)
        self.assertNotIn(b'debian', ram)
        self.assertNotIn(b'tinux.stage=', ram)
        self.assertNotIn(b'wwan_ports=1', ram)
        self.assertNotIn(b'mtk_ccci.data=1', ram)
        with self.assertRaises(ValueError):
            menu.config(prior.replace(b'tinux.rescue=1', b'tinux.rescue=0'))
