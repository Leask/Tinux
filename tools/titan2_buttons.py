"""Rearm SID4 after all MT6363 button interrupts are enabled on Titan 2."""

from hashlib import sha256
from pathlib import Path
import sys

DRIVER = 'drivers/mfd/mtk-spmi-pmic.c'
PIN = '6e02e410780561a44bc14a07cc8bf70ee748721c39f4c3b3a7d6bec80d6983bf'

INIT = '''    pmic->wait_for_keys = sdev->usid == 4 &&
        of_device_is_compatible(dev->of_node, "mediatek,mt6363") &&
        of_machine_is_compatible("unihertz,titan2") &&
        of_machine_is_compatible("mediatek,mt6878");
'''

REARM = r'''/*
 * The initial RCS completion runs with every source masked. Finish the
 * boot handoff once both press/release pairs have been synchronized.
 * Called under irq_lock. Leave status and normal IRQ completion alone.
 */
static void titan2_rearm_keys(struct mtk_spmi_pmic *pmic)
{
    int ret;

    if (!pmic->wait_for_keys ||
        !test_bit(MT6363_IRQ_PWRKEY, pmic->irq_enable_cur) ||
        !test_bit(MT6363_IRQ_PWRKEY_R, pmic->irq_enable_cur) ||
        !test_bit(MT6363_IRQ_HOMEKEY, pmic->irq_enable_cur) ||
        !test_bit(MT6363_IRQ_HOMEKEY_R, pmic->irq_enable_cur))
        return;

    pmic->wait_for_keys = false;
    ret = regmap_write(pmic->regmap, MTK_SPMI_PMIC_RCS_INT_DONE, 1);
    if (ret)
        dev_err(pmic->dev, "Cannot rearm key interrupts: %d\n", ret);
    else
        dev_info(pmic->dev, "MT6363 key interrupts armed\n");
}

'''


def patch(source: str) -> str:
    """Require the pinned probe and IRQ sync sequence exactly once."""
    field = '\tunsigned long *irq_enable_cur;'
    sync = 'static void mtk_spmi_pmic_irq_sync_unlock('
    unlock = '\tmutex_unlock(&pmic->irq_lock);'
    probe = '\tret = mtk_spmi_pmic_irq_init(pmic);'
    for old, new in (
        (field, field + '\n    bool wait_for_keys;'),
        (sync, REARM + sync),
        (unlock, '    titan2_rearm_keys(pmic);\n' + unlock),
        (probe, INIT + probe),
    ):
        if source.count(old) != 1:
            raise ValueError('unexpected PMIC interrupt source')
        source = source.replace(old, new)
    return source


def apply(root: Path) -> None:
    path = root / DRIVER
    data = path.read_bytes()
    if path.is_symlink() or sha256(data).hexdigest() != PIN:
        raise ValueError('wrong SPMI PMIC driver revision')
    path.write_text(patch(data.decode('utf-8')), encoding='utf-8')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Pass the private kernel source directory.')
    apply(Path(sys.argv[1]))
