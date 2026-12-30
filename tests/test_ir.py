"""IR checks without a board, a live descriptor or a transmitter."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import titan2_gpu as menu  # noqa: E402
import titan2_ir as ir  # noqa: E402


class InfraredTest(unittest.TestCase):
    def test_only_query_features(self):
        for features in (0, 2, 0x102, 0x202, 0x300, 0x302):
            with patch.object(ir.fcntl, 'ioctl',
                              return_value=features.to_bytes(4, 'little')) as call:
                if features == 0x302:
                    self.assertEqual(ir.capabilities(42), features)
                else:
                    with self.assertRaises(ValueError):
                        ir.capabilities(42)
                call.assert_called_once_with(42, 0x80046900, bytes(4))

    def test_paired_channels(self):
        kb = '/soc@0/pinctrl/kbd-led-pins'
        tx = '/soc@0/pinctrl/ir-tx-pins'
        props = {
            (ir.PWM, 'phandle'): '12',
            (ir.PWM, 'status'): 'okay',
            (ir.PWM, '#pwm-cells'): '2',
            (ir.PWM, 'pinctrl-0'): '15 16',
            (ir.IR, 'compatible'): 'pwm-ir-tx',
            (ir.IR, 'pwms'): '12 1 26316',
            (ir.KEY, 'pwms'): '12 2 50000',
            (kb, 'phandle'): '15',
            (tx, 'phandle'): '16',
            (kb + '/pins-pwm', 'pinmux'): '1501',
            (tx + '/pins-pwm', 'pinmux'): '1401',
        }

        def get(_, node, key, fmt):
            return props[node, key]

        with patch('titan2_gauge.read_property', get):
            ir.check_tree(Path('unused'))
            for key, invalid in (
                ((ir.PWM, 'status'), 'disabled'),
                ((ir.IR, 'pwms'), '12 2 26316'),
                ((ir.KEY, 'pwms'), '12 1 50000'),
                ((ir.PWM, 'pinctrl-0'), '16 15'),
                ((tx, 'phandle'), '0'),
                ((tx + '/pins-pwm', 'pinmux'), '1501'),
            ):
                with patch.dict(props, {key: invalid}):
                    with self.assertRaises(ValueError):
                        ir.check_tree(Path('unused'))

    def test_requires_current_handover_kernel(self):
        path = Path('unused')
        with self.assertRaisesRegex(ValueError, 'require OTG'):
            menu.check_bluetooth_kernel(path, True, True, False, True)
        with patch.object(menu, 'check_file') as verify:
            menu.check_bluetooth_kernel(path, True, True, True, True)
            verify.assert_called_once_with(path, menu.INFRARED)
            self.assertNotEqual(menu.INFRARED, menu.OTG_HANDOVER)


if __name__ == '__main__':
    unittest.main()
