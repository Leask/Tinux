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
        old = scripts(COMMON)
        self.files = dict.fromkeys((
            'tinux-target', 'tinux-luks', 'tinux-gpt', 'tinux-config',
            'tinux-window', 'tinux-setup', 'usr/sbin/cryptsetup',
        ), b'fixture')
        self.files.update({'tinux-crypt': b'old',
                           'tinux-device': old['tinux-device']})
        pinned = patch('update_login.PREVIOUS', sha(b'old'))
        pinned.start()
        self.addCleanup(pinned.stop)

    def test_preserve_disk_identity_and_tools(self):
        new = upgrade(self.files)
        self.assertEqual(new.keys() - self.files.keys(), LOGIN)
        self.assertEqual({k for k in self.files if self.files[k] != new[k]},
                         {'tinux-crypt'})
        self.assertEqual(new, self.files | scripts(COMMON))

    def test_reject_other_images(self):
        for name in INSTALL_ONLY | LOGIN | {'tinux-virtual', 'tinux-check',
                                            'tinux-device', 'tinux-crypt'}:
            with self.subTest(name=name), self.assertRaises(ValueError):
                upgrade(self.files | {name: b'unexpected'})

    def test_require_identifiers(self):
        for name in ('tinux-luks', 'tinux-target', 'tinux-gpt'):
            items = self.files.copy()
            del items[name]
            with self.subTest(name=name), self.assertRaises(ValueError):
                upgrade(items)
