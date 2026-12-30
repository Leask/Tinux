"""Synthetic tests for the SCP preflight. No device tree is installed."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
import sensor_init  # noqa: E402
import sensor_modules  # noqa: E402
sys.path.insert(0, str(ROOT / 'tools'))
import titan2_sensors as sensors  # noqa: E402


class SensorTests(unittest.TestCase):
    def test_no_hardware_module_trace(self):
        trace = b''.join(b'PROBE BEGIN ' + name + b'\r\nPROBE END '
                         + name + b'\r\n' for name in
                         (b'mtk-mbox', b'mtk_rpmsg_mbox',
                          b'mtk_tinysys_ipi', b'scp'))
        disabled = b'[SCP] scp disabled!!\n'
        stop = b'PROBE LOCKED\nreboot: Power down\n'
        good = trace + disabled + stop
        sensor_modules.check(good)
        for invalid in (
            trace + stop, good + disabled, good + good, good[:-4],
            good.replace(b'BEGIN scp', b'END scp'),
            good.replace(b'PROBE LOCKED', b''), b'BUG: bad\n' + good,
            b'ipi_comm register ipi 30\n' + good, b'Kernel panic\n' + good,
        ):
            with self.assertRaises(ValueError):
                sensor_modules.check(invalid)

    def test_exclude_board_and_wrong_modules(self):
        for files in ({}, {'tinux-virtual': b'pci\n'},
                      {'tinux-virtual': b'board\n', 'tinux-check': b''}):
            with patch.object(sensor_modules, 'extension', return_value=files):
                with self.assertRaisesRegex(ValueError, 'synthetic'):
                    sensor_modules.probe_files(ROOT, b'', b'')
        with self.assertRaisesRegex(ValueError, 'digest'):
            sensor_modules.pinned(Path(__file__), '0' * 64)

    def test_initcall_trace(self):
        def call(name, result):
            return (b'calling  ' + name + b'+0x0/0x20 @ 1\n'
                    b'initcall ' + name + b'+0x0/0x20 returned ' +
                    result + b' after 5 usecs\n')

        manager = call(b'hf_manager_init', b'0')
        disabled = b'[SCP] scp disabled!!\n'
        provider = call(b'scp_init', b'0').replace(
            b'\ninitcall', b'\n' + disabled + b'initcall')
        client = call(b'transceiver_init', b'-19')
        bridge = call(b'hf_iio_init', b'0')
        stop = b'Kernel panic - not syncing: VFS: Unable to mount root fs'
        good = manager + provider + client + bridge + stop
        sensor_init.check(good)
        sensor_init.check(provider + stop, provider_only=True)
        for bad in (manager + provider, provider + client,
                    provider + bridge, provider + provider, b''):
            with self.assertRaises(ValueError):
                sensor_init.check(bad + stop, provider_only=True)
        for invalid in (
            manager + client + bridge + provider + stop,
            good.replace(b'-19', b'0'), good.replace(provider, b''),
            good.replace(stop, b''), b'ipi_comm register ipi 30 fail -1' + good,
            good.replace(disabled, b''), b'WARNING: CPU: 1' + good,
            good + stop, manager + good, b'Internal error: ' + good,
        ):
            with self.assertRaises(ValueError):
                sensor_init.check(invalid)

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
        provider = config.replace(b'=m', b'=y', 4)
        sensors.compare_config(config, provider, provider_only=True)
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            sensors.compare_config(config + b'CONFIG_MTK_MBOX=m\n',
                                   provider, provider_only=True)
        for bad in (new, config, provider + b'CONFIG_OTHER=y\n',
                    provider.replace(b'=m', b'=y', 1)):
            with self.assertRaises(ValueError):
                sensors.compare_config(config, bad, provider_only=True)
        with self.assertRaises(ValueError):
            sensors.compare_config(config, provider)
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
