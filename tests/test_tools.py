"""Offline checks. Set TMPDIR to a workspace outside the repository."""

import base64
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from inspect_ota import inspect  # noqa: E402
from boot_ext4 import check_log  # noqa: E402


class Checks(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)

    def git(self, *args):
        subprocess.run(['git', *args], cwd=self.work, check=True,
                       capture_output=True)

    def rejected(self):
        proc = subprocess.run(
            [sys.executable, '-B', str(ROOT / 'tools/check_index.py')],
            cwd=self.work, capture_output=True,
        )
        return proc.returncode != 0

    def init(self):
        self.git('init', '-q', '-b', 'main')
        shutil.copyfile(ROOT / '.gitignore', self.work / '.gitignore')
        self.git('add', '.gitignore')
        self.assertFalse(self.rejected())

    def test_unlisted_and_forced(self):
        self.init()
        for name in ('image.img', '.env', 'backup.tar', 'identity.age'):
            (self.work / name).write_bytes(b'x')
        self.git('add', '.')
        self.assertFalse(self.rejected())
        self.git('add', '-f', 'backup.tar')
        self.assertTrue(self.rejected())

    def test_staged_content(self):
        self.init()
        note = self.work / 'README.md'
        for data in (b'text\x00binary', b'\xff', b'a' * 262145,
                     b'/Users' + b'/someone/private.txt',
                     b'serial' + b'no=example', b'AGE-SECRET-' + b'KEY-1TEST'):
            with self.subTest(sample=data[:8]):
                note.write_bytes(data)
                self.git('add', 'README.md')
                note.write_text('clean worktree')
                self.assertTrue(self.rejected())
        self.git('add', 'README.md')
        self.assertFalse(self.rejected())

    def test_symlink(self):
        self.init()
        (self.work / 'README.md').symlink_to('.gitignore')
        self.git('add', 'README.md')
        self.assertTrue(self.rejected())

    def test_panel_default(self):
        tree = ET.parse(ROOT / 'configs/titan2-monitors.xml')
        root = tree.getroot()
        self.assertEqual((root.tag, root.attrib), ('monitors', {'version': '2'}))
        self.assertEqual([node.tag for node in root], ['configuration'])
        self.assertEqual(root.findtext('configuration/layoutmode'), 'logical')
        panel, = root.findall('configuration/logicalmonitor')
        self.assertEqual(panel.findtext('scale'), '2')
        self.assertEqual(panel.findtext('primary'), 'yes')
        monitor, = panel.findall('monitor')
        spec = {e.tag: e.text for e in monitor.find('monitorspec')}
        self.assertEqual(spec, dict(connector='DSI-1', vendor='unknown',
                                    product='unknown', serial='unknown'))
        mode = {e.tag: e.text for e in monitor.find('mode')}
        self.assertEqual(mode, dict(width='1440', height='1440', rate='59.750'))

    def test_panel_staging(self):
        # Exercise the builder only up to its first chroot. No host root,
        # package downloads, mounts or real filesystem tools are available.
        for cmd in ('dirname', 'mkdir', 'install'):
            (self.work / cmd).symlink_to(shutil.which(cmd))
        stub = self.work / 'stub'
        stub.write_text("""#!/bin/sh
set -eu
case ${0##*/} in
    id) echo 0 ;;
    dpkg) echo arm64 ;;
    mmdebstrap)
        for arg do
            case "$arg" in */tree) tree=$arg ;; esac
        done
        mkdir -p "$tree/etc" "$tree/usr/lib/systemd"
        mkdir "$tree/usr/lib/systemd/systemd"
        if [ -n "${EXISTING:-}" ]; then
            mkdir "$tree/etc/xdg"
            echo local > "$tree/etc/xdg/monitors.xml"
        fi ;;
    chroot) exit 42 ;;
    *) exit 90 ;;
esac
""")
        stub.chmod(0o700)
        for cmd in ('id', 'dpkg', 'mmdebstrap', 'mkfs.ext4', 'e2fsck',
                    'sha256sum', 'chroot'):
            (self.work / cmd).symlink_to(stub)
        for profile in ('ram', 'persistent', 'encrypted', 'conflict'):
            with self.subTest(profile=profile):
                out = self.work / profile
                env = {'PATH': str(self.work), 'TINUX_ROOT_PROFILE': profile}
                if profile == 'conflict':
                    env.update(TINUX_ROOT_PROFILE='encrypted', EXISTING='1')
                result = subprocess.run(
                    ['/bin/sh', ROOT / 'tools/build_rootfs.sh', out],
                    cwd=self.work, env=env, capture_output=True,
                )
                dest = out / 'tree/etc/xdg/monitors.xml'
                if profile == 'conflict':
                    self.assertNotEqual(result.returncode, 42)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(dest.read_text(), 'local\n')
                    continue
                self.assertEqual(result.returncode, 42, result.stderr)
                if profile == 'encrypted':
                    self.assertEqual(dest.stat().st_mode & 0o777, 0o644)
                    self.assertEqual(dest.parent.stat().st_mode & 0o777, 0o755)
                    self.assertEqual(dest.read_bytes(), (
                        ROOT / 'configs/titan2-monitors.xml').read_bytes())
                else:
                    self.assertFalse(dest.exists())

    def test_boot_evidence(self):
        evidence = (b'VERSION_CODENAME=trixie\r\n'
                    b'cat[32]: systemd\r\nreboot: Power down\n')
        check_log(evidence)
        for field in (b'trixie', b'systemd', b'Power down'):
            with self.assertRaises(RuntimeError):
                check_log(evidence.replace(field, b''))

    def test_ota(self):
        file = self.work / 'test.zip'
        payload = b'CrAUtest'
        sha = base64.b64encode(hashlib.sha256(payload).digest()).decode()
        with zipfile.ZipFile(file, 'w') as z:
            z.writestr('META-INF/com/android/metadata',
                       'pre-device=Titan_2\nota-type=AB\n')
            z.writestr('payload_properties.txt',
                       f'FILE_SIZE={len(payload)}\nFILE_HASH={sha}\n')
            z.writestr('payload.bin', payload)
        size = file.stat().st_size
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        self.assertEqual(inspect(file, digest, size)['pre-device'], 'Titan_2')
        with self.assertRaises(ValueError):
            inspect(file, '0' * 64, size)
        with self.assertRaises(ValueError):
            inspect(file, digest, size - 1)


if __name__ == '__main__':
    unittest.main()
