"""Offline regressions for the encrypted Wi-Fi and SSH enrollment path."""

import gzip
import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from titan2_wifi import validate_kernel  # noqa: E402
from titan2_wifi_probe import prepare  # noqa: E402


class Wireless(unittest.TestCase):
    def test_probe_rejects_different_sources(self):
        with self.assertRaisesRegex(ValueError, 'pinned'):
            prepare(b'wrong source')

    probe = (
        b'\tops = devm_kmemdup(pdev_dev, &mt7921_ops, sizeof(*ops), GFP_KERNEL);\n'
        b'\tif (!ops)\n\t\treturn -ENOMEM;\n'
        b'\tfeatures = fw_features;\n'
        b'\tmdev = mt76_alloc_device(pdev_dev, sizeof(*soc), ops, &drv_ops);\n'
        b'\tplatform_set_drvdata(pdev, soc);\n'
        b'\tdevice_init_wakeup(pdev_dev, true);\n'
        b'\tmt7921_soc_load_nvram(soc);\n\n'
    )

    @staticmethod
    def transform(fixture):
        with patch('titan2_wifi_probe.SOURCE',
                   hashlib.sha256(fixture).hexdigest()):
            return prepare(fixture)

    def test_soc_disables_only_ipv6_offload(self):
        new = self.transform(self.probe)
        callback = b'ops->ipv6_addr_change = NULL;'
        self.assertEqual(new.count(callback), 1)
        self.assertEqual(new.count(b'= NULL;'), 1)
        self.assertLess(new.index(b'return -ENOMEM;'), new.index(callback))
        self.assertLess(new.index(callback), new.index(b'features ='))
        self.assertIn(b'#if IS_ENABLED(CONFIG_IPV6)', new)
        self.assertNotIn(b'mt7921_ops.', new)

    def test_reject_ambiguous_soc_copy(self):
        for bad in (self.probe.replace(b'&mt7921_ops,', b'&other_ops,'),
                    self.probe + b'\tfeatures = fw_features;\n'):
            with self.assertRaisesRegex(ValueError, 'operations layout'):
                self.transform(bad)

    def test_guard_precedes_wakeup(self):
        new = self.transform(self.probe)
        self.assertEqual(new.count(b'mt7921_soc_load_nvram(soc);'), 1)
        self.assertLess(new.index(b'load_nvram'), new.index(b'fem_tags_len'))
        self.assertLess(new.index(b'goto err_free_dev'),
                        new.index(b'platform_set_drvdata'))

    def test_required_wireless_builtins(self):
        opts = (ROOT / 'configs/titan2_wifi.config').read_text().splitlines()
        for key in ('CFG80211', 'MAC80211', 'MT7921_SOC', 'RFKILL',
                    'MTK_CONNINFRA', 'CFG80211_REQUIRE_SIGNED_REGDB'):
            self.assertIn(f'CONFIG_{key}=y', opts)
        with self.assertRaisesRegex(ValueError, 'missing built-in'):
            validate_kernel(b'CONFIG_MT7921_SOC=m\n', gzip.compress(b''))

    def test_public_key_only(self):
        text = (ROOT / 'tools/enroll_ssh.sh').read_text()
        config = text.split('<<EOF\n', 1)[1].split('\nEOF', 1)[0].splitlines()
        for line in ('AuthenticationMethods publickey',
                     'AuthorizedKeysFile $keys/%u',
                     'PubkeyAcceptedAlgorithms ssh-ed25519',
                     'PermitRootLogin no', 'PasswordAuthentication no',
                     'KbdInteractiveAuthentication no',
                     'TrustedUserCAKeys none', 'AuthorizedKeysCommand none'):
            self.assertIn(line, config)
        for line in config:
            self.assertFalse(line.startswith(('Match ', 'ListenAddress ')))

    def test_offline_calibration_path(self):
        unit = (ROOT / 'tools/tinux-wifi.service').read_text()
        self.assertIn('Before=NetworkManager.service', unit)
        self.assertIn('ConditionPathExists=/sys/bus/platform/drivers/'
                      'mt7921-soc/bind', unit)
        bind = (ROOT / 'tools/tinux_wifi.sh').read_text()
        self.assertIn('modules_disabled)" = 1', bind)
        self.assertNotIn('modprobe ', bind)
        self.assertNotIn('insmod ', bind)

    def test_enrollment_uses_normalized_profile_and_signed_regdb(self):
        script = (ROOT / 'tools/enroll_wifi.sh').read_text()
        self.assertIn('connection.autoconnect yes', script)
        self.assertIn('connection.autoconnect-retries 0', script)
        self.assertIn('install -m 0600 "$tmp" "$dest"', script)
        self.assertIn('update-alternatives --set regulatory.db ', script)
        self.assertIn('regulatory.db$suffix-upstream', script)
        self.assertIn("for suffix in '' .p7s", script)

    def test_malformed_probe_call_is_rejected(self):
        source = (b'\tplatform_set_drvdata(pdev, soc);\n'
                  b'\tmt7921_soc_load_nvram(soc);\n')
        with self.assertRaisesRegex(ValueError, 'layout'):
            self.transform(source)
