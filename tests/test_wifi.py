"""Offline regressions for the encrypted Wi-Fi and SSH enrollment path."""

import gzip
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

    def test_guard_precedes_wakeup(self):
        import hashlib
        fixture = (b'\tplatform_set_drvdata(pdev, soc);\n'
                   b'\tdevice_init_wakeup(pdev_dev, true);\n'
                   b'\tmt7921_soc_load_nvram(soc);\n\n')
        with patch('titan2_wifi_probe.SOURCE',
                   hashlib.sha256(fixture).hexdigest()):
            new = prepare(fixture)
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
        import hashlib
        source = (b'\tplatform_set_drvdata(pdev, soc);\n'
                  b'\tmt7921_soc_load_nvram(soc);\n')
        with patch('titan2_wifi_probe.SOURCE',
                   hashlib.sha256(source).hexdigest()):
            with self.assertRaisesRegex(ValueError, 'layout'):
                prepare(source)
