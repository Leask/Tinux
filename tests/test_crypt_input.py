"""Drive the installer prompts on a disposable terminal, without a disk."""

import os
from pathlib import Path
import pty
import select
import subprocess
import tempfile
import termios
import time
import unittest

INPUT = Path(__file__).resolve().parents[1] / 'tools/crypt_input.sh'
DRIVER = r'''
set -eu
set +x
export LC_ALL=C
umask 077
shutdown() {
    trap - 0
    echo "TINUX_REJECT $step"
    exit 1
}
trap shutdown 0
. "$1"
ask_account .
ask_passphrase
trap - 0
echo FINISHED
'''


class InstallerInput(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.key = self.root / 'disk-key'
        (self.root / 'etc').mkdir()
        for name in ('passwd', 'group'):
            (self.root / 'etc' / name).write_text(name + ':x:1:1\n')
        self.master, self.slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        self.addCleanup(os.close, self.slave)
        self.initial = termios.tcgetattr(self.slave)
        self.proc = subprocess.Popen(
            ['sh', '-c', DRIVER, 'input-test', str(INPUT)], cwd=self.root,
            stdin=self.slave, stdout=self.slave, stderr=self.slave)
        self.addCleanup(self.stop)
        self.output = b''

    def stop(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=5)

    def wait(self, prompt, count=1):
        end = time.monotonic() + 5
        while self.output.count(prompt) < count:
            left = max(0, end - time.monotonic())
            if not select.select([self.master], [], [], left)[0]:
                self.fail('missing prompt or result: ' + str(prompt))
            self.output += os.read(self.master, 8192)

    def reply(self, prompt, data, count=1):
        self.wait(prompt, count)
        os.write(self.master, data + b'\n')

    def finish(self, result, secret=None):
        self.wait(result)
        self.assertEqual(self.proc.wait(timeout=5), int(secret is None))
        self.assertEqual(termios.tcgetattr(self.slave), self.initial)
        if secret is None:
            self.assertFalse(self.key.exists())
        else:
            self.assertTrue(self.key.read_bytes() == secret)
            self.assertEqual(self.key.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(secret, self.output)

    def test_recover_both_fields(self):
        self.reply(b'New username:', b'ADMIN')
        self.wait(b'Use 1-31')
        self.reply(b'New username:', b'group', 2)
        self.wait(b'already in use')
        self.reply(b'New username:', b'valid_1', 3)
        self.reply(b'New disk passphrase:', b'tiny!')
        self.wait(b'Too short. Use at least 6 characters.')
        self.reply(b'New disk passphrase:', b'not-a-secret-1', 2)
        self.reply(b'Confirm disk passphrase:', b'not-a-secret-2')
        self.wait(b'Passphrases do not match')
        value = b'  ! * ? [ab] \\ end '
        self.reply(b'New disk passphrase:', value, 3)
        self.reply(b'Confirm disk passphrase:', value, 2)
        self.finish(b'FINISHED', value)
        self.assertNotIn(b'tiny!', self.output)
        self.assertNotIn(b'not-a-secret', self.output)

    def test_invalid_accounts_stop_before_secrets(self):
        for i, user in enumerate((b'root', b'passwd', b'1bad'), 1):
            self.reply(b'New username:', user, i)
        self.finish(b'TINUX_REJECT username-format')
        self.assertIn(b'reserved', self.output)
        self.assertIn(b'already in use', self.output)
        self.assertNotIn(b'New disk passphrase:', self.output)

    def test_invalid_secrets_never_reach_confirmation(self):
        self.reply(b'New username:', b'tester')
        self.reply(b'New disk passphrase:', b'z' * 257)
        self.wait(b'Too long')
        self.reply(b'New disk passphrase:', b'printable\tnot', 2)
        self.wait(b'printable ASCII only')
        self.reply(b'New disk passphrase:', b'short', 3)
        self.finish(b'TINUX_REJECT passphrase-short')
        self.assertNotIn(b'Confirm disk passphrase:', self.output)
        self.assertNotIn(b'z' * 12, self.output)

    def test_eof_during_confirmation(self):
        self.reply(b'New username:', b'tester')
        self.reply(b'New disk passphrase:', b'private-input')
        self.wait(b'Confirm disk passphrase:')
        os.write(self.master, b'\x04')
        self.finish(b'TINUX_REJECT confirmation-read')
        self.assertNotIn(b'private-input', self.output)

    def test_confirmation_control_character_then_retry(self):
        self.reply(b'New username:', b'tester')
        value = b'X' * 12
        self.reply(b'New disk passphrase:', value)
        self.reply(b'Confirm disk passphrase:', value + b'\t')
        self.wait(b'Confirmation must use printable ASCII only')
        value = b'Q' * 256
        self.reply(b'New disk passphrase:', value, 2)
        self.reply(b'Confirm disk passphrase:', value, 2)
        self.finish(b'FINISHED', value)

    def test_account_too_long_then_success_at_limit(self):
        self.reply(b'New username:', b'a' * 32)
        self.wait(b'at most 31 characters')
        self.reply(b'New username:', b'a' * 31, 2)
        value = b'A' * 6
        self.reply(b'New disk passphrase:', value)
        self.reply(b'Confirm disk passphrase:', value)
        self.finish(b'FINISHED', value)

    def test_three_mismatches_stop_before_key_file(self):
        self.reply(b'New username:', b'tester')
        for count in range(1, 4):
            self.reply(b'New disk passphrase:', b'private-value-', count)
            self.reply(b'Confirm disk passphrase:', b'private-value!', count)
            self.wait(b'Passphrases do not match', count)
        self.finish(b'TINUX_REJECT passphrase-mismatch')
        self.assertEqual(self.output.count(b'New disk passphrase:'), 3)
        self.assertNotIn(b'private-value', self.output)

    def test_existing_key_is_not_replaced(self):
        self.key.write_bytes(b'previous')
        self.reply(b'New username:', b'tester')
        value = b'new-password-here'
        self.reply(b'New disk passphrase:', value)
        self.reply(b'Confirm disk passphrase:', value)
        self.wait(b'TINUX_REJECT key-file')
        self.assertEqual(self.proc.wait(timeout=5), 1)
        self.assertEqual(termios.tcgetattr(self.slave), self.initial)
        self.assertEqual(self.key.read_bytes(), b'previous')
        self.assertNotIn(value, self.output)

    def test_interrupt_restores_tty(self):
        self.reply(b'New username:', b'tester')
        self.wait(b'New disk passphrase:')
        self.proc.terminate()
        self.finish(b'TINUX_REJECT passphrase-read')

    def test_enter_as_carriage_return(self):
        self.reply(b'New username:', b'tester')
        self.wait(b'New disk passphrase:')
        value = b'literal * \\ ? [abc] '
        os.write(self.master, value + b'\r')
        self.wait(b'Confirm disk passphrase:')
        os.write(self.master, value + b'\r')
        self.finish(b'FINISHED', value)
