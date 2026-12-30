"""Bluetooth host tests use synthetic input and a temporary platform bus."""

import hashlib
from pathlib import Path
from types import SimpleNamespace
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import bind_bluetooth as trial  # noqa: E402
import titan2_bluetooth as bgf  # noqa: E402
import titan2_gpu as gpu  # noqa: E402


class BluetoothBuild(unittest.TestCase):
    def test_probe_guards(self):
        source = (
            b'\tif (__le16_to_cpu(cc->opcode) != HCI_OP_READ_LOCAL_EXT_FEATURES)\n'
            b'\t\t\tdev_info(b->dev, "BD address %pMR from %s\\n", &addr,\n'
            b'\t\t\t\t BTMTKBGF_NVRAM_ADDR);\n'
            b'\tb = devm_kzalloc(dev, sizeof(*b), GFP_KERNEL);\n'
            b'\tdevice_init_wakeup(dev, true);\n'
            b'\tret = hci_register_dev(hdev);\n')
        with self.assertRaisesRegex(ValueError, 'pinned'):
            bgf.prepare(source)
        with patch.object(bgf, 'SOURCE', hashlib.sha256(source).hexdigest()):
            result = bgf.prepare(source)
        self.assertNotIn(b'%pMR', result)
        self.assertIn(b'cmd->commands[45] &= ~(BIT(2) | BIT(3))', result)
        self.assertIn(b'if (!cmd->status)', result)
        self.assertIn(b'hdr->plen != sizeof(*cc) + sizeof(*cmd)', result)
        self.assertNotIn(b'cmd->commands[29]', result)
        order = [result.index(part) for part in (
            b'mediatek,mt6878-bt', b'device_match_driver_override',
            b'<= 0', b'return -ENODEV', b'devm_kzalloc',
            b'btmtkbgf_nvram_bdaddr(b)', b'BDADDR_ANY', b'BDADDR_NONE',
            b'hci_free_dev(hdev)', b'return -ENODATA', b'device_init_wakeup',
            b'hci_register_dev')]
        self.assertEqual(order, sorted(order))
        bad = source + source
        with patch.object(bgf, 'SOURCE', hashlib.sha256(bad).hexdigest()):
            with self.assertRaisesRegex(ValueError, 'layout'):
                bgf.prepare(bad)

    def test_exact_config_delta(self):
        common = ['CONFIG_' + key + '=y' for key in (
            'BT_BREDR', 'HID_GENERIC', 'SND_SOC_MT6878', 'SND_SOC_MT6369',
            'SND_SOC_MT6878_TITAN2', 'MTK_GPUEB_MBOX', 'MTK_MFG_PM_DOMAIN',
            'DEVFREQ_THERMAL', 'DRM_SIMPLEDRM')]
        drivers = (gpu.MODULES + gpu.DESKTOP + gpu.DISPLAY + gpu.AUDIO
                   + gpu.BLUETOOTH)
        old = common + [f'CONFIG_{k}=m' for k in drivers]
        old.extend(f'# CONFIG_{k} is not set' for k in (
            'MEDIA_CEC_RC', 'BT_LE', 'BT_RFCOMM', 'UHID'))
        old.append('CONFIG_EXTRA_FIRMWARE=""')
        new = common + [f'CONFIG_{k}=y' for k in drivers]
        new.extend([
            'CONFIG_EXTRA_FIRMWARE="arm/mali/arch11.8/mali_csffw.bin frsm-spk1.bin"',
            'CONFIG_EXTRA_FIRMWARE_DIR="tinux-firmware"',
            'CONFIG_BT_LE=y', 'CONFIG_BT_RFCOMM=y', 'CONFIG_UHID=y',
            'CONFIG_BT_LE_L2CAP_ECRED=y', '# CONFIG_BT_RFCOMM_TTY is not set',
        ])
        before = '\n'.join(old).encode()
        after = '\n'.join(new).encode()
        flags = dict(desktop=True, native=True, audio=True, bluetooth=True)
        gpu.check_config(before, after, **flags)
        rc = b'\nCONFIG_PWM=y\nCONFIG_LIRC=y\nCONFIG_RC_DEVICES=y'
        plain = before + rc + b'\nCONFIG_RC_CORE=m\nCONFIG_IR_PWM_TX=m'
        ir = (after + rc + b'\nCONFIG_RC_CORE=y\nCONFIG_IR_PWM_TX=y'
              b'\n# CONFIG_MEDIA_CEC_RC is not set'
              b'\n# CONFIG_BPF_LIRC_MODE2 is not set')
        gpu.check_config(plain, ir, infrared=True, **flags)
        for broken in (ir.replace(b'LIRC=y', b'LIRC=m'),
                       ir.replace(b'IR_PWM_TX=y', b'IR_PWM_TX=m'),
                       ir + b'\nCONFIG_MTK_SENSORHUB=y'):
            with self.assertRaises(ValueError):
                gpu.check_config(plain, broken, infrared=True, **flags)
        with self.assertRaises(ValueError):
            gpu.check_config(plain, ir, **flags)

        # The experimental built-in sensor kernel reset on the phone.
        # Keep its delta out of the supported Bluetooth menu.
        with self.assertRaisesRegex(ValueError, 'config delta'):
            gpu.check_config(before + b'\nCONFIG_MTK_SENSORHUB=m',
                             after + b'\nCONFIG_MTK_SENSORHUB=y', **flags)
        for key in flags:
            with self.assertRaises(ValueError):
                gpu.check_config(before, after, **{**flags, key: False})
        for line in (ROOT / 'configs/titan2_bluetooth.config').read_text().splitlines():
            if line.startswith('CONFIG_'):
                self.assertIn(line, new)
                with self.assertRaises(ValueError):
                    gpu.check_config(before, after.replace(line.encode(), b''),
                                     **flags)

    def test_unsupported_tree(self):
        for native in (False, True):
            with self.assertRaisesRegex(ValueError, 'requires the audio'):
                gpu.gpu_tree(Path('unused'), Path('unused'), native=native,
                             bluetooth=True)

    def test_only_bluetooth_changes(self):
        props = {
            (gpu.BT, 'compatible'): 'mediatek,mt6878-bt',
            (gpu.BT, 'status'): 'disabled',
            (gpu.MODEM, 'status'): 'disabled',
            (gpu.CONN, 'status'): 'okay',
            (gpu.WIFI, 'status'): 'okay',
            (gpu.CONN, 'phandle'): '30',
            (gpu.BT, 'mediatek,conninfra'): '30',
            (gpu.WIFI, 'mediatek,conninfra'): '30',
        }

        def read(_, node, key, fmt='s'):
            return props[node, key]

        def change(cmd, check):
            self.assertEqual(cmd[-3:], [gpu.BT, 'status', 'okay'])
            props[gpu.BT, 'status'] = 'okay'

        before = b'status = "disabled";\nstatus = "disabled";'
        after = before.replace(b'disabled', b'okay', 1)
        with patch.object(gpu, 'read_property', read), \
                patch.object(gpu.subprocess, 'run', side_effect=change) as run, \
                patch.object(gpu.gauge, 'tree', side_effect=(
                    before, after, before, after.replace(b'disabled', b'okay'))):
            for key, value in (((gpu.BT, 'mediatek,conninfra'), '31'),
                               ((gpu.MODEM, 'status'), 'okay'),
                               ((gpu.WIFI, 'status'), 'disabled')):
                with patch.dict(props, {key: value}):
                    with self.assertRaises(ValueError):
                        gpu.enable_bluetooth(Path('unused'))
            run.assert_not_called()
            gpu.enable_bluetooth(Path('unused'))
            props[gpu.BT, 'status'] = 'disabled'
            with self.assertRaisesRegex(ValueError, 'status change'):
                gpu.enable_bluetooth(Path('unused'))


class BluetoothTrial(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.bus = Path(folder.name)
        self.driver = self.bus / 'drivers' / trial.DRIVER
        self.driver.mkdir(parents=True)
        self.bind = self.driver / 'bind'
        self.bind.touch()
        self.dev = self.bus / 'devices' / 'example'
        self.add_device(self.dev)
        self.override = self.dev / 'driver_override'
        self.override.write_text('(null)\n')

    @staticmethod
    def add_device(device):
        node = device / 'of_node'
        node.mkdir(parents=True)
        (node / 'compatible').write_bytes(b'mediatek,mt6878-bt\0')

    def test_reject_firmware_shadowing(self):
        custom = self.bus / 'override'
        custom.write_text('/other')
        with self.assertRaisesRegex(ValueError, 'custom firmware'):
            trial.check_search(self.bus, 'test', custom)
        custom.write_text('')
        trial.check_search(self.bus, 'test', custom)
        for folder in ('updates/test', 'updates', 'test'):
            file = self.bus / folder / 'mediatek/mt6878/BT_Addr.zst'
            file.parent.mkdir(parents=True)
            file.touch()
            with self.assertRaisesRegex(ValueError, 'shadowing'):
                trial.check_search(self.bus, 'test', custom)
            file.unlink()

    def test_configured_identity(self):
        address = b'abcdef'
        info = b'addr ' + address.hex(':').upper().encode() + b' version 10'
        ext = b'Primary'
        self.assertTrue(trial.configured(info, ext, address))
        for text, flags in ((info, b'Unconfigured Primary'), (info, b''),
                            (info + b' ' + info, ext), (b'', ext)):
            self.assertFalse(trial.configured(text, flags, address))
        self.assertFalse(trial.configured(info, ext, address[::-1]))

    def test_private_address(self):
        file = self.bus / 'address'
        metadata = SimpleNamespace(st_mode=stat.S_IFREG | 0o600,
                                   st_uid=0, st_gid=0, st_size=6)
        with patch.object(Path, 'lstat', return_value=metadata):
            for data in (bytes(6), b'\xff' * 6, b'short'):
                file.write_bytes(data)
                with self.assertRaises(ValueError):
                    trial.check_address(file)
            file.write_bytes(b'abcdef')
            trial.check_address(file)
            metadata.st_mode |= 4
            with self.assertRaises(ValueError):
                trial.check_address(file)

    def test_requires_connected_wifi(self):
        with patch.object(trial.subprocess, 'run'), \
                patch.object(trial.subprocess, 'check_output') as states:
            states.return_value = b'ethernet:connected\nwifi:disconnected\n'
            with self.assertRaisesRegex(ValueError, 'connect Wi-Fi'):
                trial.check_wifi()
            states.return_value = b'wifi:connected\n'
            trial.check_wifi()

    def test_preserve_other_overrides_and_reject_ambiguity(self):
        self.override.write_text('other\n')
        with self.assertRaisesRegex(ValueError, 'existing override'):
            trial.bind(self.bus)
        self.assertEqual(self.override.read_text(), 'other\n')
        self.add_device(self.bus / 'devices' / 'extra')
        with self.assertRaisesRegex(ValueError, 'expected one'):
            trial.bind(self.bus)
        self.assertEqual(self.bind.read_text(), '')

    def test_failed_bind_clears_override(self):
        with self.assertRaises(FileNotFoundError):
            trial.bind(self.bus)
        self.assertEqual(self.override.read_text(), '\n')
        self.assertEqual(self.bind.read_text(), 'example\n')

    def test_success_and_no_rebind(self):
        write = Path.write_text

        def simulate(path, value):
            if path == self.bind:
                self.assertEqual(self.override.read_text(), trial.DRIVER + '\n')
                (self.dev / 'driver').symlink_to(self.driver)
            return write(path, value)

        with patch.object(Path, 'write_text', simulate):
            trial.bind(self.bus)
        self.assertEqual(self.override.read_text(), '\n')
        self.assertEqual((self.dev / 'driver').resolve(), self.driver.resolve())
        with self.assertRaisesRegex(ValueError, 'already bound'):
            trial.bind(self.bus)


if __name__ == '__main__':
    unittest.main()
