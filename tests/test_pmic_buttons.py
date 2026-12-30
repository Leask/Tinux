"""Check the exact Titan 2 RCS hook against a simulated register bus."""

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
#include <string.h>
#define MT6363_IRQ_PWRKEY 48
#define MT6363_IRQ_HOMEKEY 49
#define MT6363_IRQ_PWRKEY_R 51
#define MT6363_IRQ_HOMEKEY_R 52
#define MTK_SPMI_PMIC_RCS_INT_DONE 0x41b
struct mtk_spmi_pmic {
    unsigned long *irq_enable_cur;
    int regmap;
    bool wait_for_keys;
};
struct device { int of_node; };
struct spmi_device { int usid; };
static unsigned int writes, faults;
static int error;
static bool titan, mtk;
#define dev_err(...) ((void)++faults)
#define dev_info(...) ((void)0)
static bool of_machine_is_compatible(const char *name)
{
    if (!strcmp(name, "unihertz,titan2"))
        return titan;
    assert(!strcmp(name, "mediatek,mt6878"));
    return mtk;
}
static bool of_device_is_compatible(int node, const char *name)
{
    assert(!strcmp(name, "mediatek,mt6363"));
    return node == 6363;
}
static bool test_bit(unsigned int bit, const unsigned long *bits)
{
    assert(bit >= 48 && bit <= 52);
    return (*bits >> (bit - 48)) & 1;
}
static int regmap_write(int map, int reg, int value)
{
    assert(map == 4 && reg == 0x41b && value == 1);
    ++writes;
    return error;
}
static void probe(struct mtk_spmi_pmic *pmic, struct spmi_device *sdev,
                  struct device *dev)
{
''' + buttons.INIT + '}\n'

CASES = r'''
int main(void)
{
    unsigned long enabled = 0x1b;
    struct mtk_spmi_pmic pmic = {&enabled, 4, false};
    struct device dev = {6363};
    struct spmi_device slave = {4};

    for (int mask = 0; mask < 16; ++mask) {
        titan = mask & 1;
        mtk = mask & 2;
        slave.usid = mask & 4 ? 4 : 5;
        dev.of_node = mask & 8 ? 6363 : 6369;
        probe(&pmic, &slave, &dev);
        assert(pmic.wait_for_keys == (mask == 15));
    }

    for (enabled = 0; enabled < 32; ++enabled) {
        if ((enabled & 0x1b) == 0x1b)
            continue;
        titan2_rearm_keys(&pmic);
        assert(!writes && pmic.wait_for_keys);
    }
    enabled = 0x1b;
    titan2_rearm_keys(&pmic);
    assert(writes == 1 && !faults && !pmic.wait_for_keys);
    enabled = 0;
    titan2_rearm_keys(&pmic);
    enabled = 0x1f;
    titan2_rearm_keys(&pmic);
    assert(writes == 1);
    probe(&pmic, &slave, &dev);
    error = -5;
    titan2_rearm_keys(&pmic);
    titan2_rearm_keys(&pmic);
    assert(writes == 2 && faults == 1);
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

    def test_hook_uses_synced_masks_under_lock(self):
        anchors = (
            '\tunsigned long *irq_enable_cur;',
            '\tret = mtk_spmi_pmic_irq_init(pmic);',
            'static void mtk_spmi_pmic_irq_sync_unlock(',
            '\tmutex_unlock(&pmic->irq_lock);',
        )
        source = '\n'.join(anchors)
        result = buttons.patch(source)
        self.assertIn(buttons.INIT + anchors[1], result)
        self.assertIn('titan2_rearm_keys(pmic);\n' + anchors[3], result)
        self.assertNotIn('poll', result)
        self.assertEqual(buttons.DRIVER, 'drivers/mfd/mtk-spmi-pmic.c')
        self.assertEqual(result.count('regmap_write('), 1)
        self.assertNotIn('regmap_read(', result)
        for line in anchors:
            with self.assertRaises(ValueError):
                buttons.patch(source + '\n' + line)

    @unittest.skipUnless(shutil.which('cc'), 'requires a C compiler')
    def test_rearm_once_after_all_key_irqs(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / 'buttons'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-x', 'c', '-', '-o', program], check=True,
                           input=STUBS + buttons.REARM + CASES, text=True)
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
