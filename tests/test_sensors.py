"""Synthetic tests for the SCP preflight. No device tree is installed."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import titan2_sensors as sensors  # noqa: E402


class SensorTests(unittest.TestCase):
    def test_config(self):
        base = [b'CONFIG_IIO=y', b'CONFIG_OF_RESERVED_MEM=y',
                b'CONFIG_HAVE_ARM_SMCCC=y']
        flags = [f'CONFIG_{k}=m'.encode() for k in sensors.OPTIONS]
        config = b'\n'.join(base + flags)
        self.assertEqual(sensors.inspect_config(config), 'modular')
        self.assertEqual(sensors.inspect_config(config.replace(b'=m', b'=y')),
                         'built-in')
        for flag in base + flags:
            with self.assertRaises(ValueError):
                sensors.inspect_config(config.replace(flag, b''))
        with self.assertRaises(ValueError):
            sensors.inspect_config(config.replace(b'=m', b'=y', 1))

    def test_only_driver_bindings_can_change(self):
        common = b'CONFIG_IIO=y\nCONFIG_OF_RESERVED_MEM=y\n' \
            b'CONFIG_HAVE_ARM_SMCCC=y\n'
        config = common + b''.join(f'CONFIG_{key}=m\n'.encode()
                                  for key in sensors.OPTIONS)
        new = config.replace(b'=m', b'=y')
        sensors.compare_config(config, new)
        with self.assertRaisesRegex(ValueError, 'outside'):
            sensors.compare_config(config, new + b'CONFIG_OTHER=y\n')
        with self.assertRaisesRegex(ValueError, 'built-in'):
            sensors.compare_config(config, config)
        with self.assertRaisesRegex(ValueError, 'modular'):
            sensors.compare_config(new, new)

    def test_other_device_tree_delta(self):
        header = sensors.COMPAT
        values = b'00\n' * len(sensors.KEYS)
        with patch.object(sensors, 'expand', return_value=b''), \
                patch.object(sensors.subprocess, 'run'), \
                patch.object(sensors.subprocess, 'check_output') as read:
            read.side_effect = [header, values, header, b'foo', b'bar']
            with self.assertRaisesRegex(ValueError, 'DTB change'):
                sensors.check(Path('old'), b'', Path('new'))

    def test_reject_changed_source(self):
        with self.assertRaisesRegex(ValueError, 'pinned'):
            sensors.check(Path('unused'), b'changed')

    def test_reject_changed_boot_property_or_duplicate(self):
        header = sensors.COMPAT
        original = [b'00'] * len(sensors.KEYS)
        with patch.object(sensors, 'expand', return_value=b''), \
                patch.object(sensors.subprocess, 'run'), \
                patch.object(sensors.subprocess, 'check_output') as read:
            for i, key in enumerate(sensors.KEYS):
                changed = original.copy()
                changed[i] = b'ff'
                read.side_effect = [header, b'\n'.join(original), header,
                                    b'\n'.join(changed)]
                with self.assertRaisesRegex(ValueError, key):
                    sensors.check(Path('unused'), b'')
            read.side_effect = [header, b'\n'.join(original), header * 2]
            with self.assertRaisesRegex(ValueError, 'replacement'):
                sensors.check(Path('unused'), b'')


if __name__ == '__main__':
    unittest.main()
