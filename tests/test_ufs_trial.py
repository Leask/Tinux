"""Offline checks for the dedicated UFS RAM receiver."""

import socket
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from menu_lab import MODES, config  # noqa: E402
from tty_status import events  # noqa: E402
from ufs_guest import OK, evidence  # noqa: E402
from ufs_inventory import Layout  # noqa: E402
from ufs_receiver import geometry  # noqa: E402


class UfsTrial(unittest.TestCase):
    def test_profile_has_only_geometry(self):
        disk = Layout(512, tuple((8 + 4 * i, 9 + 4 * i) for i in range(77)))
        profile = geometry(disk, 'board').splitlines()
        self.assertEqual(len(profile), 78)
        self.assertEqual(profile[:2], [b'board 4096', b'64 16'])
        self.assertEqual(profile[-1], b'2496 16')
        for bad in (Layout(512, ()), Layout(512, disk.extents[:-1])):
            with self.assertRaises(ValueError):
                geometry(bad, 'board')
        with self.assertRaises(ValueError):
            geometry(disk, 'other')

    def test_mode_is_opt_in(self):
        menu = config('capacity-ufs')
        for arg in (b'DEFAULT android', b'tinux.ufs=board', b' noresume ',
                    b'systemd.unit=tinux-ufs.service', b'fstab=no',
                    b'systemd.gpt_auto=0', b'systemd.swap=0',
                    b'systemd.mask=systemd-udevd.service'):
            self.assertIn(arg, menu)
        for bad in (b'tinux.console', b'systemd.run=', b'root='):
            self.assertNotIn(bad, menu)
        for mode in set(MODES) - {'capacity-ufs', 'capacity-rescue'}:
            self.assertNotIn(b'tinux.ufs=', config(mode))

    def test_only_complete_ordered_proof(self):
        proof = [b'TINUX_CONFIG_OK', OK, OK, b'TINUX_RECEIVING',
                 b'TINUX_RECEIVED', b'TINUX_HASH_OK', OK, OK,
                 b'TINUX_DETACHED', OK, b'TINUX_HANDOFF', OK,
                 b'TINUX_UFS_DEBIAN_OK', OK, b'TINUX_UFS_FINAL_OK',
                 b'reboot: Power down']
        log = b'\n'.join(proof)
        evidence(log, 'ok')
        for i in range(len(proof)):
            with self.subTest(index=i), self.assertRaises(ValueError):
                evidence(b'\n'.join(proof[:i] + proof[i + 1:]), 'ok')
        for bad in (b'TINUX_REJECT ufs-check\n' + log,
                    log + b'\nKernel panic'):
            with self.assertRaises(ValueError):
                evidence(bad, 'ok')

    def test_negative_control_cannot_reach_handoff(self):
        log = (b'TINUX_UFS_REJECT extent\nTINUX_REJECT ufs-lock\n'
               b'reboot: Power down')
        evidence(log, 'geometry')
        for bad in (b'TINUX_HANDOFF\n', b'TINUX_RECEIVING\n'):
            with self.assertRaises(ValueError):
                evidence(bad + log, 'geometry')

    def test_status_channels_are_separate(self):
        ok = b'TINUX3 DEBIAN_77_OK\n'
        final = b'TINUX3 FINAL_77_OK\n'
        for data, ufs in ((ok, False), (b'TINUX2 DEBIAN_OK\n', True),
                          (b'unknown\n', True)):
            tx, rx = socket.socketpair()
            with tx, rx, self.assertRaises(ValueError):
                tx.sendall(data)
                list(events(rx.fileno(), 1, ufs=ufs))
        tx, rx = socket.socketpair()
        with tx, rx:
            tx.sendall(ok + ok + final)
            self.assertEqual(list(events(rx.fileno(), 1, ufs=True)),
                             ['DEBIAN_77_OK', 'FINAL_77_OK'])
