"""Host-only checks for the Debian Panthor image."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from crypt_menu import menu  # noqa: E402
from menu_policy import installed  # noqa: E402
from preflight_menu import BOARD, VIRT  # noqa: E402
from titan2_gauge import gauge_menu  # noqa: E402
from titan2_gpu import (  # noqa: E402
    FREQ, GPU, INSTALLED, MAILBOX, MODULES, ZONE,
    check_config, check_gpu, gpu_tree, installed_menu,
)


class GpuTest(unittest.TestCase):
    def test_installed_timeout(self):
        timed = installed_menu()
        self.assertEqual(timed.replace(b'TIMEOUT 30\n', b'TIMEOUT 200\n'),
                         gauge_menu())
        self.assertIn(b'UFS off\nTIMEOUT 30\nDEFAULT debian\n', timed)
        self.assertIn(b'LABEL rescue\n  MENU LABEL USB Rescue\n', timed)
        self.assertEqual(len({BOARD, VIRT, INSTALLED}), 3)
        with self.assertRaisesRegex(ValueError, 'unexpected loader'):
            installed(b'unverified source')

    def test_no_installer_or_ambiguous_countdown(self):
        original = gauge_menu()
        for changed in (
            menu(False, True),
            original.replace(b'200', b'0'),
            original + b'TIMEOUT 30\n',
            original + b'DEFAULT rescue\n',
            original.replace(b'stage=disk', b'stage=install'),
        ):
            with patch('titan2_gpu.gauge_menu', return_value=changed):
                with self.assertRaisesRegex(ValueError, 'unexpected installed'):
                    installed_menu()

    def test_driver_delta(self):
        common = [
            'CONFIG_MTK_GPUEB_MBOX=y',
            'CONFIG_MTK_MFG_PM_DOMAIN=y',
            'CONFIG_DEVFREQ_THERMAL=y',
            'CONFIG_DRM_SIMPLEDRM=y',
        ]
        prior = common + ['CONFIG_EXTRA_FIRMWARE=""']
        prior.extend(f'CONFIG_{name}=m' for name in MODULES)
        old = '\n'.join(prior).encode()
        settings = (ROOT / 'configs/titan2_gpu.config').read_text()
        flags = [line for line in settings.splitlines()
                 if line.startswith('CONFIG_')]
        flags.extend(f'CONFIG_{name}=y' for name in MODULES)
        new = '\n'.join(dict.fromkeys(common + flags)).encode()
        check_config(old, new)
        for changed in (
            new.replace(b'PANTHOR=y', b'PANTHOR=m'),
            new.replace(b'arch11.8', b'arch10.8'),
            new.replace(b'SIMPLEDRM=y', b'SIMPLEDRM=m'),
            new + b'\nCONFIG_MMC=y',
        ):
            with self.assertRaises(ValueError):
                check_config(old, changed)

    def test_power_and_cooling(self):
        trip = ZONE + '/trips/trip-alert'
        critical = ZONE + '/trips/trip-crit'
        mapping = ZONE + '/cooling-maps/map0'
        props = {
            (GPU, 'status'): 'okay',
            (FREQ, 'status'): 'okay',
            (MAILBOX, 'status'): 'okay',
            (GPU, 'phandle'): 'a',
            (FREQ, 'phandle'): 'b',
            (GPU, 'dynamic-power-coefficient'): '1452',
            (GPU, 'power-domains'): 'b',
            (ZONE, 'thermal-sensors'): 'b',
            (trip, 'temperature'): '85000',
            (trip, 'type'): 'passive',
            (trip, 'phandle'): 'c',
            (critical, 'temperature'): '110000',
            (critical, 'type'): 'critical',
            (mapping, 'trip'): 'c',
            (mapping, 'cooling-device'): 'a ffffffff ffffffff',
        }

        def read(path, node, key, fmt='s'):
            return props[node, key]

        with patch('titan2_gpu.read_property', read):
            check_gpu(Path('synthetic'))
            for key in props:
                with self.subTest(key=key):
                    with patch.dict(props, {key: '0'}):
                        with self.assertRaises(ValueError):
                            check_gpu(Path('synthetic'))

    def test_reject_unpinned_board_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'board.dtb'
            dest = Path(tmp) / 'out.dtb'
            src.write_bytes(b'unknown')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                gpu_tree(src, dest)
            self.assertFalse(dest.exists())
