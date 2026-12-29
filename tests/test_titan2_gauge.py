"""Synthetic tests for the offline, Debian-only gauge and LVTS experiments."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import call, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from crypt_menu import COMMON, menu, scripts  # noqa: E402
from titan2_gauge import (  # noqa: E402
    BUS, GAUGE, PMIC, check_config, check_delta, check_disk, check_power,
    PERFORMANCE, SENSORS, check_thermal, check_thermal_config,
    check_clusters, check_scaling_config, enable_gauge, enable_scaling,
    enable_thermal, gauge_menu, sha,
)

CONFIG = b"""CONFIG_POWER_SUPPLY=y
CONFIG_I2C_MT65XX=y
CONFIG_BATTERY_BQ27XXX=y
CONFIG_BATTERY_BQ27XXX_I2C=y
# CONFIG_BATTERY_BQ27XXX_DT_UPDATES_NVM is not set
"""


class GaugeTests(unittest.TestCase):
    def test_only_debian_fdt_changes(self):
        source = menu(False, False)
        target = gauge_menu()
        self.assertEqual(target.count(b'FDT /debian/gauge.dtb'), 1)
        self.assertEqual(target.replace(b'/debian/gauge.dtb',
                                        b'/linux/board.dtb'), source)
        self.assertEqual(target.split(b'\nLABEL rescue\n')[1],
                         source.split(b'\nLABEL rescue\n')[1])

    def test_only_one_change(self):
        old = b'status = "disabled";\n'
        new = b'status = "okay";\n'
        check_delta(old * 2, new + old)
        for bad in (old * 2, new * 2, old, new + old + b'unexpected',
                    new + b'status = "disabled"; // other change'):
            with self.assertRaises(ValueError):
                check_delta(old * 2, bad)

    def test_built_in_and_no_nvm(self):
        check_config(CONFIG)
        for bad in (CONFIG.replace(b'=y', b'=m'),
                    CONFIG.replace(b'_I2C=y', b'_I2C=m'),
                    CONFIG + b'CONFIG_BATTERY_BQ27XXX_DT_UPDATES_NVM=y\n'):
            with self.assertRaises(ValueError):
                check_config(bad)

    def test_disk_only(self):
        reader = (b'\x7fELF\x02\x01' + bytes(12) + b'\xb7\0'
                  + b'GNU coreutils iflag=FLAGS')
        files = scripts(COMMON) | {
            'tinux-target': b'test', 'tinux-luks': b'test',
            'tinux-gpt': b'test', 'tinux-window': b'test',
            'tinux-setup': b'test', 'tinux-config': sha(CONFIG).encode(),
            'tinux-gpt-dd': reader,
        }
        check_disk(files, CONFIG)
        for name in ('tinux-virtual', 'tinux-check', 'tinux-format',
                     'tinux-crypt', 'tinux-usb-login', 'tinux-gpt-dd'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                check_disk(files | {name: b'wrong'}, CONFIG)
        with self.assertRaisesRegex(ValueError, 'config mismatch'):
            check_disk(files, CONFIG + b'\n')

    def test_scaling_drivers_required(self):
        data = b"""CONFIG_ARM_MEDIATEK_CPUFREQ_HW=y
CONFIG_CPU_FREQ=y
CONFIG_CPU_FREQ_DEFAULT_GOV_SCHEDUTIL=y
CONFIG_CPU_FREQ_GOV_SCHEDUTIL=y
CONFIG_CPU_FREQ_THERMAL=y
CONFIG_THERMAL_DEFAULT_GOV_STEP_WISE=y
"""
        check_scaling_config(data)
        for option in data.splitlines():
            with self.subTest(option=option), self.assertRaises(ValueError):
                check_scaling_config(data.replace(option, option[:-1] + b'm'))

    def test_cluster_cooling_maps(self):
        properties = {(PERFORMANCE, 'phandle'): 'f'}
        for index in range(8):
            big = index >= 4
            node = f'/cpus/cpu@{(index + 252 if big else index):x}'
            properties[node, 'compatible'] = 'arm,cortex-a' + ('78' if big else '55')
            properties[node, 'phandle'] = str(index + 1)
            properties[node, '#cooling-cells'] = '2'
            properties[node, 'performance-domains'] = 'f 1' if big else 'f 0'
            for suffix in (('-0', '-1') if big else ('',)):
                zone = f'/thermal-zones/cpu{index}{suffix}-thermal'
                trip = zone + '/trips/trip-alert'
                mapping = zone + '/cooling-maps/map0'
                properties[trip, 'type'] = 'passive'
                properties[trip, 'phandle'] = properties[mapping, 'trip'] = zone
                group = range(5, 9) if big else range(1, 5)
                properties[mapping, 'cooling-device'] = ' '.join(
                    f'{i} ffffffff ffffffff' for i in group)

        def read(path, name, prop, fmt='s'):
            return properties[name, prop]

        with patch('titan2_gauge.read_property', read):
            check_clusters(Path('fixture'))
            for node, field, wrong in [
                ('/cpus/cpu@100', 'performance-domains', 'f 0'),
                (mapping, 'trip', 'another'),
                (mapping, 'cooling-device', '1 0 0 2 0 0 3 0 0 4 0 0'),
            ]:
                with patch.dict(properties, {(node, field): wrong}):
                    with self.assertRaises(ValueError):
                        check_clusters(Path('fixture'))

    def test_thermal_drivers_required(self):
        config = b"""CONFIG_THERMAL=y
CONFIG_THERMAL_OF=y
CONFIG_MTK_LVTS_THERMAL=y
CONFIG_NVMEM_MTK_DEVINFO=y
"""
        check_thermal_config(config)
        for option in config.splitlines():
            with self.subTest(option=option), self.assertRaises(ValueError):
                check_thermal_config(config.replace(option, option[:-1] + b'm'))

    @unittest.skipUnless(all(shutil.which(cmd) for cmd in
                             ('dtc', 'fdtget', 'fdtput')), 'needs dtc tools')
    def test_thermal_fixture(self):
        dts = b"""/dts-v1/;
/ {
    efuse {
        compatible = "mediatek,mt6878-devinfo";
        first: lvts-data1@1ac { reg = <0x1ac 0x30>; };
        second: lvts-data2@140 { reg = <0x140 0x14>; };
    };
    soc@0 {
        performance-controller@11bc00 {
            compatible = "mediatek,mt6878-cpufreq-hw";
            status = "disabled";
        };
        thermal-sensor@10315000 {
            compatible = "mediatek,mt6878-lvts-ap";
            reg = <0x10315000 0x1000>;
            status = "disabled";
            nvmem-cells = <&first &second>;
            nvmem-cell-names = "lvts-calib-data-1", "lvts-calib-data-2";
        };
        thermal-sensor@10316000 {
            compatible = "mediatek,mt6878-lvts-mcu";
            reg = <0x10316000 0x1000>;
            status = "disabled";
            nvmem-cells = <&first &second>;
            nvmem-cell-names = "lvts-calib-data-1", "lvts-calib-data-2";
        };
    };
};
"""
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'base.dtb'
            out = Path(tmp) / 'thermal.dtb'
            blob = subprocess.check_output(
                ['dtc', '-q', '-I', 'dts', '-O', 'dtb', '-'], input=dts)
            src.write_bytes(blob)
            # Power checks use a separate board fixture below.
            with patch('titan2_gauge.check_power') as power:
                self.assertNotEqual(enable_thermal(src, out), blob)
                self.assertEqual(power.call_args_list,
                                 [call(src, 'okay'), call(out, 'okay')])
            self.assertEqual(src.read_bytes(), blob)
            check_thermal(out, 'okay')
            freq = Path(tmp) / 'scaling.dtb'
            with patch('titan2_gauge.check_power'), patch(
                    'titan2_gauge.check_clusters'):
                with self.assertRaises(ValueError):
                    enable_scaling(src, freq)
                enable_scaling(out, freq)
                check_thermal(freq, 'okay', scaling=True)
                with self.assertRaises(ValueError):
                    enable_scaling(freq, Path(tmp) / 'repeat.dtb')
            for node, prop, fmt, value in (
                    (PERFORMANCE, 'status', 's', 'okay'),
                    ('/efuse/lvts-data1@1ac', 'reg', 'x', '140'),
                    (list(SENSORS)[0], 'nvmem-cells', 'x', '2'),
                    (list(SENSORS)[1], 'status', 's', 'okay')):
                src.write_bytes(blob)
                subprocess.run(['fdtput', '-t', fmt, src, node, prop, value],
                               check=True)
                with self.subTest(node=node), self.assertRaises(ValueError):
                    check_thermal(src, 'disabled')

    @unittest.skipUnless(all(shutil.which(cmd) for cmd in
                             ('dtc', 'fdtget', 'fdtput')), 'needs dtc tools')
    def test_board_fixture(self):
        dts = b"""/dts-v1/;
/ {
    soc@0 {
        i2c@11d71000 {
            fuel-gauge@55 {
                compatible = "sinowealth,sh366100";
                reg = <0x55>;
                status = "disabled";
            };
        };
        i2c@11280000 {
            pmic@34 {
                compatible = "mediatek,mt6375";
                reg = <0x34>;
                status = "disabled";
                tcpc { status = "disabled"; };
                charger { compatible = "mediatek,mt6375-chg"; };
            };
        };
    };
};
"""
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'base.dtb'
            out = Path(tmp) / 'gauge.dtb'
            blob = subprocess.check_output(
                ['dtc', '-q', '-I', 'dts', '-O', 'dtb', '-'], input=dts)
            src.write_bytes(blob)
            self.assertNotEqual(enable_gauge(src, out), blob)
            self.assertEqual(src.read_bytes(), blob)
            check_power(out, 'okay')
            with self.assertRaises(FileExistsError):
                enable_gauge(src, out)
            for node, prop, fmt, value in (
                    (PMIC, 'status', 's', 'okay'),
                    (PMIC + '/tcpc', 'status', 's', 'okay'),
                    (BUS, 'status', 's', 'disabled'),
                    (GAUGE, 'compatible', 's', 'other'),
                    (GAUGE, 'reg', 'x', '56')):
                src.write_bytes(blob)
                subprocess.run(['fdtput', '-t', fmt, src, node, prop, value],
                               check=True)
                with self.subTest(node=node), self.assertRaises(ValueError):
                    check_power(src, 'disabled')
