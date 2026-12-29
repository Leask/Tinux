"""Storage identity, opt-in, evidence and USB framing for RAM rescue."""

import socket
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from menu_lab import MODES, config  # noqa: E402
from rescue_qemu import OFFSET, RESULTS, SIZE, evidence, sample  # noqa: E402
from test_ufs import save  # noqa: E402
from tty_status import RESCUE_STATES, events  # noqa: E402
from ufs_inventory import Inputs, Layout, SECTOR, baseline  # noqa: E402
from ufs_receiver import rescue_policy  # noqa: E402


class Rescue(unittest.TestCase):
    def test_private_ordinal(self):
        with tempfile.TemporaryDirectory() as folder:
            save(Path(folder), sample())
            disk = baseline(Path(folder), Inputs())
        self.assertEqual(disk.userdata, 75)
        self.assertEqual(disk.extents[74],
                         (OFFSET, OFFSET + SIZE // SECTOR - 1))
        self.assertEqual(rescue_policy(disk, 'inspect'), b'75\n')
        for idx in (None, 0, 78):
            bad = Layout(disk.blocks, disk.extents, idx)
            self.assertEqual(rescue_policy(bad, 'inventory'), b'inventory\n')
            with self.assertRaises(ValueError):
                rescue_policy(bad, 'inspect')
        with self.assertRaises(ValueError):
            rescue_policy(disk, 'repair')

    def test_no_implicit_rescue(self):
        self.assertEqual(config('capacity-rescue'),
                         config('capacity-ufs').replace(
                             b'loglevel=4', b'loglevel=4 tinux.rescue=1'))
        for mode in set(MODES) - {'capacity-rescue'}:
            self.assertNotIn(b'tinux.rescue=', config(mode))

    def test_distinct_status_channel(self):
        self.assertEqual(set(RESCUE_STATES), set(RESULTS.values()))
        for state in RESCUE_STATES:
            tx, rx = socket.socketpair()
            with tx, rx:
                tx.sendall(f'TINUX4 {state}\n'.encode() * 2)
                self.assertEqual(list(events(rx.fileno(), 1, rescue=True)),
                                 [state])
        for bad in (b'TINUX3 FINAL_77_OK', b'TINUX2 PROMPT',
                    b'TINUX4 LAYOUT_OK extra', b'TINUX4 UNKNOWN'):
            tx, rx = socket.socketpair()
            with tx, rx, self.assertRaises(ValueError):
                tx.sendall(bad + b'\n')
                list(events(rx.fileno(), 1, rescue=True))
        with self.assertRaises(ValueError):
            list(events(-1, 1, rescue=True, ufs=True))

    def test_complete_history_required(self):
        sealed = b'TINUX_RESCUE_SEALED'
        proof = [b'TINUX_CONFIG_OK', sealed, sealed, b'TINUX_RECEIVING',
                 b'TINUX_USB_BIND', b'TINUX_USB_WAIT', b'TINUX_USB_WIRE_OK',
                 b'TINUX_RECEIVED', b'TINUX_HASH_OK', b'TINUX_USB_UNBOUND',
                 sealed, sealed, b'TINUX_DETACHED', sealed, b'TINUX_HANDOFF',
                 sealed, b'TINUX_RESCUE_RAM_READY', sealed,
                 b'TINUX_RESCUE_RESULT ABSENT', b'reboot: Power down']
        log = b'\n'.join(proof)
        evidence(log, 'absent')
        for i in range(len(proof)):
            with self.subTest(index=i), self.assertRaises(ValueError):
                evidence(b'\n'.join(proof[:i] + proof[i + 1:]), 'absent')
        for bad in (log + b'\nKernel panic', b'TINUX_RESCUE_REJECT\n' + log,
                    log.replace(b'ABSENT', b'LAYOUT_OK')):
            with self.assertRaises(ValueError):
                evidence(bad, 'absent')
