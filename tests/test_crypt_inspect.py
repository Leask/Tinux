"""Encrypted inspection accepts only a matching plan and a read-only guard."""

from pathlib import Path
import sys
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from crypt_inspect import identity, inspection_menu, readonly_guard  # noqa: E402


class Inspection(unittest.TestCase):
    def setUp(self):
        self.gpt = b'pinned GPT'
        self.plan = {
            'tinux-luks': str(uuid.uuid4()).encode(),
            'tinux-target': f'{uuid.uuid4()} 42 900 1000\n'.encode(),
            'tinux-gpt': self.gpt,
            'tinux-window': b'not exported',
        }

    def test_copy_only_identity(self):
        result = identity(self.plan, (42, 900, 1000), self.gpt, False)
        self.assertEqual(set(result), {'tinux-luks', 'tinux-target',
                                       'tinux-gpt'})

    def test_reject_mixed_media(self):
        for extent, gpt, virtual in (
                ((42, 899, 1000), self.gpt, False),
                ((42, 900, 1000), b'other', False),
                ((42, 900, 1000), self.gpt, True)):
            with self.assertRaises(ValueError):
                identity(self.plan, extent, gpt, virtual)

    def test_reject_malformed_or_install_source(self):
        for key, value in (('tinux-luks', b'not-a-uuid'),
                           ('tinux-target', b''),
                           ('tinux-stage', b'installer'),
                           ('tinux-permit', b'forbidden')):
            with self.assertRaises(ValueError):
                identity(self.plan | {key: value}, (42, 900, 1000),
                         self.gpt, False)

    def test_reject_writable_guard(self):
        for tag in (b'target-open', b'lab-open', b'target-open-extra'):
            with self.assertRaises(ValueError):
                readonly_guard(b'\x7fELF\x02\x01' + bytes(12) +
                               b'\xb7\0preflight swap-active ' + tag)
        with self.assertRaises(ValueError):
            readonly_guard(b'preflight')

    def test_menu(self):
        for virtual in (False, True):
            cfg = inspection_menu(virtual)
            self.assertIn(b'DEFAULT rescue\n', cfg)
            self.assertIn(b'rdinit=/tinux-inspect ', cfg)
            self.assertIn(b'rdinit=/tinux-init tinux.rescue=1', cfg)
            self.assertNotIn(b'rdinit=/tinux-crypt', cfg)
            self.assertNotIn(b'tinux.stage=install', cfg)
            self.assertNotIn(b'systemd.run=', cfg)
