"""Offline checks for the USB power trial."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from titan2_port import (  # noqa: E402
    BATTERY, BOOST, CHARGER, CONN, CONNECTOR, PMIC, REQUIRED, TCPC, USB, WIFI,
    check_drivers, check_wiring,
)


class PortTest(unittest.TestCase):
    def test_drivers_must_be_built_in(self):
        cfg = '\n'.join('CONFIG_' + key + '=y' for key in REQUIRED).encode()
        check_drivers(cfg)
        for key in ('TYPEC_TCPCI_MT6375', 'CHARGER_MT6375', 'USB_ROLE_SWITCH',
                    'USB_XHCI_MTK', 'MEDIATEK_MT6375_ADC', 'USB_HID'):
            with self.subTest(key=key):
                setting = f'CONFIG_{key}=y'.encode()
                with self.assertRaisesRegex(ValueError, key):
                    check_drivers(cfg.replace(setting, setting[:-1] + b'm'))

    def test_usb_gauge_links_and_roles(self):
        props = {USB: {'usb-role-switch'}, CHARGER: set()}
        values = {
            (PMIC, 'compatible'): 'mediatek,mt6375',
            (CHARGER, 'compatible'): 'mediatek,mt6375-chg',
            (CHARGER, 'phy-names'): 'usb2-phy',
            (BOOST, 'regulator-name'): 'usb-otg-vbus',
            (BATTERY, 'compatible'): 'simple-battery',
            (TCPC, 'compatible'): 'mediatek,mt6375-tcpc',
            (CONNECTOR, 'compatible'): 'usb-c-connector',
            (CONNECTOR, 'data-role'): 'dual',
            (CONNECTOR, 'power-role'): 'dual',
            (USB, 'role-switch-default-mode'): 'peripheral',
            (USB, 'maximum-speed'): 'high-speed',
            (WIFI, 'status'): 'okay',
            (CONN, 'status'): 'okay',
            (CHARGER, 'monitored-battery'): '10',
            (BATTERY, 'phandle'): '10',
            (TCPC, 'vbus-source-supply'): '11',
            (BOOST, 'phandle'): '11',
            (USB + '/port/endpoint', 'phandle'): '12',
            (USB + '/port/endpoint', 'remote-endpoint'): '13',
            (CONNECTOR + '/port/endpoint', 'phandle'): '13',
            (CONNECTOR + '/port/endpoint', 'remote-endpoint'): '12',
            (CONNECTOR, 'try-power-role'): 'sink',
            (CONNECTOR, 'source-pdos'): '4019096',
            (CONNECTOR, 'sink-pdos'): '2601912c 2d0c8',
            (CONNECTOR, 'op-sink-microwatt'): '10000000',
        }

        def get(_path, node, key, fmt='s'):
            return values[node, key]

        with patch('titan2_port.read_property', get), patch(
                'titan2_port.properties', lambda _, node: props[node]):
            check_wiring(ROOT)
            for key in ('try-power-role', 'source-pdos', 'sink-pdos'):
                with self.subTest(key=key), patch.dict(
                        values, {(CONNECTOR, key): 'unexpected'}):
                    with self.assertRaises(ValueError):
                        check_wiring(ROOT)
            for key in ((USB + '/port/endpoint', 'remote-endpoint'),
                        (TCPC, 'vbus-source-supply'),
                        (CHARGER, 'monitored-battery')):
                with self.subTest(key=key), patch.dict(values, {key: '0'}):
                    with self.assertRaisesRegex(ValueError, 'reference'):
                        check_wiring(ROOT)
            with patch.dict(props, {USB: set()}):
                with self.assertRaisesRegex(ValueError, 'role switch'):
                    check_wiring(ROOT)
            props[CHARGER].add('mediatek,charge-in-suspend')
            with self.assertRaisesRegex(ValueError, 'suspend charging'):
                check_wiring(ROOT)

    def test_trial_limits_are_explicit(self):
        from titan2_port import CHANGES, CV

        changes = {(node, key): new for node, key, fmt, old, new in CHANGES}
        self.assertEqual(len(changes), 9)
        self.assertNotIn((BATTERY, CV), changes)
        self.assertNotIn((CHARGER, 'mediatek,charge-in-suspend'), changes)
        self.assertEqual(changes[USB, 'dr_mode'], 'otg')
        self.assertEqual(changes[BATTERY, 'operating-range-celsius'], '5 45')
        self.assertEqual(
            changes[BATTERY, 'constant-charge-current-max-microamp'], '2050000')
        self.assertEqual(changes[BATTERY, 'charge-term-current-microamp'],
                         '150000')
        self.assertEqual(
            changes[CHARGER, 'mediatek,jeita-cool-charge-current-microamp'],
            '1000000')

    def test_reject_unknown_board_before_writing(self):
        from tempfile import TemporaryDirectory
        from titan2_port import trial_tree

        with TemporaryDirectory() as d:
            src, dst = Path(d) / 'in.dtb', Path(d) / 'out.dtb'
            src.write_bytes(b'different board')
            with self.assertRaisesRegex(ValueError, 'unexpected Wi-Fi tree'):
                trial_tree(src, dst)
            self.assertFalse(dst.exists())
