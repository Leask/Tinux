"""Check a disk-menu upgrade without any device images or identifiers."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from crypt_menu import COMMON, INSTALL_ONLY, scripts  # noqa: E402
from update_login import LOGIN, upgrade  # noqa: E402
from usb_wire import sha  # noqa: E402


class DiskUpdate(unittest.TestCase):
    def setUp(self):
        self.tools = {'usr/sbin/cryptsetup': b'fixture',
                      'tinux-gpt-dd': b'fixture-dd'}
        self.files = dict.fromkeys((
            'tinux-target', 'tinux-luks', 'tinux-gpt', 'tinux-config',
            'tinux-window', 'tinux-setup', 'usr/sbin/cryptsetup',
        ), b'fixture')
        self.files.update({'tinux-crypt': b'old',
                           'tinux-device': b'old reader'})
        reader = patch('update_login.OLD_DEVICE', sha(b'old reader'))
        reader.start()
        self.addCleanup(reader.stop)
        pinned = patch('update_login.PREVIOUS', sha(b'old'))
        pinned.start()
        self.addCleanup(pinned.stop)

    def test_preserve_disk_identity_and_tools(self):
        new = upgrade(self.files, self.tools)
        self.assertEqual(new.keys() - self.files.keys(), LOGIN | {'tinux-gpt-dd'})
        self.assertEqual({k for k in self.files if self.files[k] != new[k]},
                         {'tinux-crypt', 'tinux-device'})
        self.assertEqual(new, self.files | scripts(COMMON) | self.tools)

    def test_current_usb_menu_only_updates_reader(self):
        old = self.files | scripts(COMMON) | {'tinux-device': b'old reader'}
        new = upgrade(old, self.tools)
        self.assertEqual(new.keys() - old.keys(), {'tinux-gpt-dd'})
        self.assertEqual({k for k in old if old[k] != new[k]}, {'tinux-device'})
        for name in LOGIN | {'tinux-crypt'}:
            with self.subTest(name=name), self.assertRaises(ValueError):
                upgrade(old | {name: b'unknown'}, self.tools)
        with self.assertRaises(ValueError):
            upgrade(new, self.tools)

    def test_no_implicit_library_upgrade(self):
        for tools in ({}, self.tools | {'usr/sbin/cryptsetup': b'different'},
                      self.tools | {'usr/lib/missing.so.1': b'unexpected'}):
            with self.subTest(tools=tools), self.assertRaises(ValueError):
                upgrade(self.files, tools)

    def test_reject_other_images(self):
        for name in INSTALL_ONLY | LOGIN | {'tinux-virtual', 'tinux-check',
                                            'tinux-device', 'tinux-crypt'}:
            with self.subTest(name=name), self.assertRaises(ValueError):
                upgrade(self.files | {name: b'unexpected'}, self.tools)

    def test_require_identifiers(self):
        for name in ('tinux-luks', 'tinux-target', 'tinux-gpt'):
            items = self.files.copy()
            del items[name]
            with self.subTest(name=name), self.assertRaises(ValueError):
                upgrade(items, self.tools)
