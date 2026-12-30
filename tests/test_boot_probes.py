"""Fault and branch checks for early boot probes. No real DT or devices."""

from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import titan2_boot_probes as probes  # noqa: E402


class BootProbeTest(unittest.TestCase):
    def test_profile_requires_exact_build(self):
        import titan2_gpu as menu

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'kernel'
            path.write_bytes(b'combined sensor candidate')
            with self.assertRaisesRegex(ValueError, 'require Bluetooth'):
                menu.check_bluetooth_kernel(path, False, True)
            for enabled in (True, False):
                with self.assertRaises(ValueError):
                    menu.check_bluetooth_kernel(path, True, enabled)
            with patch.object(menu, 'check_file') as checked:
                menu.check_bluetooth_kernel(path, True, True)
                checked.assert_called_once_with(path, menu.BOOT_PROBES)
                menu.check_bluetooth_kernel(path, True, False)
                checked.assert_called_with(path, menu.GUARDED_BGF)

    def test_reject_changed_source_before_any_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pins = {}
            for name, edits in probes.EDITS.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('\n'.join(old for old, _ in edits))
                pins[name] = sha256(path.read_bytes()).hexdigest()
            with self.assertRaisesRegex(ValueError, 'unexpected source'):
                probes.prepare(root)
            with patch.object(probes, 'PINS', pins):
                rsi = root / probes.RSI
                original = rsi.read_bytes()
                rsi.write_bytes(original + b' ')
                with self.assertRaises(ValueError):
                    probes.prepare(root)
                self.assertEqual((root / probes.CORE).read_text(), probes.LINK)
                rsi.write_bytes(original)
                probes.prepare(root)
                for name, edits in probes.EDITS.items():
                    for _, new in edits:
                        self.assertIn(new, (root / name).read_text())
                with self.assertRaises(ValueError):
                    probes.prepare(root)

    def test_probe_decisions(self):
        program = r'''
#include <assert.h>
#include <errno.h>
#include <string.h>
enum { DL_DEV_NO_DRIVER, DL_DEV_PROBING, DL_DEV_DRIVER_BOUND };
static int locks, debug, errors, queried, board, chip;
struct node { int fwnode, consumer; struct { int status; } links; };
static void device_links_write_unlock(void) { assert(locks == 1); locks--; }
static int connect_proxy(struct node *con, struct node *link) {
    locks++;
''' + probes.PROXY + r'''
    device_links_write_unlock();
    return 1;
}
#define dev_err(...) (++errors)
#define dev_dbg(...) (++debug)
#define fwnode_property_present(x, name) (x)
static int mailbox(int ret, int fwnode) {
    if (ret) {
''' + probes.OPTIONAL + r'''
        return ret;
    }
    return 0;
}
static int of_machine_is_compatible(const char *s) {
    if (!strcmp(s, "unihertz,titan2")) return board;
    assert(!strcmp(s, "mediatek,mt6878"));
    return chip;
}
static void probe(void) {
''' + probes.BOARD + r'''
    queried++;
}
int main(void) {
    struct node con = {0}, link = {0};
    for (int s = 0; s <= DL_DEV_DRIVER_BOUND; s++) {
        con.links.status = s;
        for (link.consumer = 0; link.consumer < 2; link.consumer++) {
            int skip = link.consumer && s == DL_DEV_DRIVER_BOUND;
            assert(connect_proxy(&con, &link) == (skip ? -EINVAL : 1));
            assert(!locks);
        }
    }
    assert(!mailbox(0, 1));
    assert(mailbox(-ENOENT, 0) == -ENOENT);
    assert(debug == 1 && errors == 0);
    assert(mailbox(-ENOENT, 1) == -ENOENT);
    assert(mailbox(-EINVAL, 0) == -EINVAL);
    assert(mailbox(-EINVAL, 1) == -EINVAL);
    assert(debug == 1 && errors == 3);
    for (board = 0; board < 2; board++)
        for (chip = 0; chip < 2; chip++) {
            queried = 0;
            probe();
            assert(queried == !(board && chip));
        }
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'probe'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-x', 'c',
                            '-', '-o', exe], input=program.encode(), check=True,
                           timeout=30)
            subprocess.run([exe], check=True, timeout=5)
