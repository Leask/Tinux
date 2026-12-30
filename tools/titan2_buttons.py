"""Add an input-core fallback for the two MT6363 buttons on Titan 2."""

from hashlib import sha256
from pathlib import Path
import sys

DRIVER = 'drivers/input/keyboard/mtk-pmic-keys.c'
PIN = 'a3d75d05681de54c54c0dec9877d1da31b0156ea7215cbb03aa6f99ae72b0129'

POLL = r'''/*
 * RCS can stay silent with both edges pending on the MT6363.
 * Sample only TOPSTATUS, once for both keys, while an input client is
 * present. Leave interrupt routing, acknowledgements and reset alone.
 */
static void titan2_poll_keys(struct input_dev *dev)
{
    struct mtk_pmic_keys *keys = input_get_drvdata(dev);
    unsigned int status;
    int i;

    guard(mutex)(&keys->sample_lock);
    if (regmap_read(keys->regmap, MT6363_TOPSTATUS, &status))
        return;

    for (i = 0; i < MTK_PMIC_MAX_KEY_COUNT; i++) {
        struct mtk_pmic_keys_info *info = &keys->keys[i];

        input_report_key(dev, info->keycode, !(status & info->regs->deb_mask));
    }
    input_sync(dev);
}

'''

SETUP = r'''    if (mtk_pmic_regs == &mt6363_regs && keycount == 2 &&
        of_machine_is_compatible("unihertz,titan2") &&
        of_machine_is_compatible("mediatek,mt6878") &&
        keys->keys[0].keycode == KEY_POWER &&
        keys->keys[1].keycode == BTN_LEFT) {
        input_set_drvdata(input_dev, keys);
        error = input_setup_polling(input_dev, titan2_poll_keys);
        if (error)
            return error;
        input_set_poll_interval(input_dev, 20);
        input_set_min_poll_interval(input_dev, 20);
    }

'''


def patch(source: str) -> str:
    """Require each anchor exactly once, including the IRQ read."""
    edits = (
        ('#include <linux/module.h>\n',
         '#include <linux/module.h>\n#include <linux/mutex.h>\n'),
        ('struct mtk_pmic_keys {\n',
         'struct mtk_pmic_keys {\n    struct mutex sample_lock;\n'),
        ('\tkeys->dev = &pdev->dev;',
         '    mutex_init(&keys->sample_lock);\n\tkeys->dev = &pdev->dev;'),
        ('static irqreturn_t mtk_pmic_keys_irq_handler_thread(',
         POLL + 'static irqreturn_t mtk_pmic_keys_irq_handler_thread('),
        ('\tregmap_read(info->keys->regmap, info->regs->deb_reg, &key_deb);',
         '    guard(mutex)(&info->keys->sample_lock);\n'
         '    if (regmap_read(info->keys->regmap, info->regs->deb_reg, '
         '&key_deb))\n        return IRQ_HANDLED;'),
        ('\terror = input_register_device(input_dev);',
         SETUP + '\terror = input_register_device(input_dev);'),
    )
    for old, new in edits:
        if source.count(old) != 1:
            raise ValueError('unexpected PMIC key source')
        source = source.replace(old, new)
    return source


def apply(root: Path) -> None:
    path = root / DRIVER
    data = path.read_bytes()
    if path.is_symlink() or sha256(data).hexdigest() != PIN:
        raise ValueError('wrong MT6363 key driver revision')
    path.write_text(patch(data.decode('utf-8')), encoding='utf-8')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Pass the private kernel source directory.')
    apply(Path(sys.argv[1]))
