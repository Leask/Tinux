"""Model key levels and bus errors without a PMIC, keyboard or shell."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import titan2_buttons as buttons  # noqa: E402
import titan2_gpu as menu  # noqa: E402

STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#define MT6363_TOPSTATUS 0x1e
#define MTK_PMIC_MAX_KEY_COUNT 2
#define guard(x) (void)
struct input_dev { int state[273]; unsigned int changes; };
struct reg { unsigned int deb_mask; };
struct mtk_pmic_keys_info { unsigned int keycode; struct reg *regs; };
struct mtk_pmic_keys {
    int sample_lock;
    int regmap;
    struct mtk_pmic_keys_info keys[2];
};
static struct reg power = {2}, home = {8};
static struct mtk_pmic_keys keys = {0, 4, {{116, &power}, {272, &home}}};
static int levels;
static unsigned int reads;
static struct mtk_pmic_keys *input_get_drvdata(struct input_dev *dev)
{
    assert(dev);
    return &keys;
}
static int regmap_read(int map, int addr, unsigned int *value)
{
    assert(map == 4 && addr == MT6363_TOPSTATUS);
    reads++;
    if (levels < 0)
        return -1;
    *value = levels;
    return 0;
}
static void input_report_key(struct input_dev *dev, int code, int value)
{
    assert(code == 116 || code == 272);
    if (dev->state[code] != value)
        dev->changes++;
    dev->state[code] = value;
}
static void input_sync(struct input_dev *dev)
{
    assert(dev);
}
'''

CASES = r'''
int main(void)
{
    struct input_dev dev = {0};
    int samples[] = {26, 18, 18, -1, 16, 24, 26, 2, 10};
    int left[] =    { 0,  1,  1,  1,  1,  0,  0, 1,  0};
    int pwr[] =     { 0,  0,  0,  0,  1,  1,  0, 0,  0};

    for (unsigned int i = 0; i < sizeof(samples) / sizeof(*samples); i++) {
        levels = samples[i];
        titan2_poll_keys(&dev);
        assert(reads == i + 1);
        assert(dev.state[272] == left[i] && dev.state[116] == pwr[i]);
    }
    assert(dev.changes == 6);
    return 0;
}
'''


class PmicButtonTests(unittest.TestCase):
    def test_reject_other_source(self):
        with self.assertRaises(ValueError):
            buttons.patch('')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / buttons.DRIVER
            path.parent.mkdir(parents=True)
            path.write_bytes(b'wrong')
            with self.assertRaises(ValueError):
                buttons.apply(Path(tmp))
            self.assertEqual(path.read_bytes(), b'wrong')

    @unittest.skipUnless(shutil.which('cc'), 'requires a C compiler')
    def test_two_keys_one_read_and_no_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / 'buttons'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-x', 'c', '-', '-o', program], check=True,
                           input=STUBS + buttons.POLL + CASES, text=True)
            subprocess.run([program], check=True, timeout=5)

    def test_kernel_gate(self):
        candidate = Path('unused')
        with self.assertRaises(ValueError):
            menu.check_bluetooth_kernel(candidate, True, True, True,
                                        False, True)
        with patch.object(menu, 'check_file') as verify:
            menu.check_bluetooth_kernel(candidate, True, True, True,
                                        True, True)
            verify.assert_called_once_with(candidate, menu.PMIC_KEYS)
        self.assertNotEqual(menu.PMIC_KEYS, menu.INFRARED)
