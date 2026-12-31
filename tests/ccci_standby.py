"""Replay the pinned modem domain attach, first start and AP sleep offline."""

import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'tools')]
from ccci_replay import verified  # noqa: E402
from ccci_candidate import candidate  # noqa: E402
from titan2_md_lab import FSM, replace  # noqa: E402

MD = 'mtk_ccci_md.c'
MD_HASH = '30f6bc7866ecb8801421ed2911c284cbe19fea8b2c6d912a484635fe9ee18601'


def sources(root: Path, strict: bool) -> dict[str, str]:
    """Return source strings only. Never change the reference tree."""
    files = verified(root)
    path = root / Path(FSM).parent / MD
    if path.is_symlink() or not path.is_file():
        raise ValueError('expected a regular CCCI platform source')
    data = path.read_bytes()
    if sha256(data).hexdigest() != MD_HASH:
        raise ValueError('unrecognized CCCI platform source')
    files[MD] = data.decode()
    if not strict:
        return files

    # A nonzero TF-A reply has unknown meaning. Preserve the evidence
    # across cleanup without introducing a second clock operation.
    field = '\tbool ccif_clk_req;'
    files['mtk_ccci.h'] = replace(
        files['mtk_ccci.h'], field,
        '\tbool tinux_uncertain_boot, tinux_active_wakeup;\n' + field)
    name = 'mtk_ccci_fsm.c'
    files[name] = candidate(files[name])
    # Only inspect the provider just attached by of_genpd_add_device().
    # The normal path rejects a pre-existing PM domain.
    attached = '\tccci->md_domain = true;'
    files[name] = replace(files[name], attached, attached + (
        '\n\tccci->tinux_active_wakeup = dev->pm_domain &&\n'
        '\t\t(pd_to_genpd(dev->pm_domain)->flags & GENPD_FLAG_ACTIVE_WAKEUP);'))
    for call in (
            '\tmtk_ccci_sip(ccci, CCCI_SIP_CCIF_CLK_RELEASE, 0, 0, &res);',
            '\t\t     CCCI_SIP_PWR_KERNEL_BOOT_UP, 0, &res);'):
        files[name] = replace(files[name], call, call + (
            '\n\tif (res.a0)\n\t\tccci->tinux_uncertain_boot = true;'))
    warn = '\t\tdev_warn(ccci->dev, "boot ROM not done, releasing anyway\\n");'
    check = '\tif (mtk_ccci_wait_brom(ccci))'
    files[name] = replace(files[name], check + '\n' + warn, (
        check + ' {\n\t\tccci->tinux_uncertain_boot = true;\n' + warn + '\n\t}'))

    # Keep any failed disarm visible. Never add another wake reference
    # over an uncertain one on a later cycle.
    name = 'mtk_ccci_ccif.c'
    old = (
        '\t\tif (ccci->sleep.wake_irqs & BIT(i))\n'
        '\t\t\tdisable_irq_wake(ccci->irq_ccif[i]);\n'
        '\tif (ccci->sleep.wake_irqs & BIT(2))\n'
        '\t\tdisable_irq_wake(ccci->irq_wdt);\n'
        '\tccci->sleep.wake_irqs = 0;')
    files[name] = replace(files[name], old, (
        '\t\tif ((ccci->sleep.wake_irqs & BIT(i)) &&\n'
        '\t\t    !disable_irq_wake(ccci->irq_ccif[i]))\n'
        '\t\t\tccci->sleep.wake_irqs &= ~BIT(i);\n'
        '\tif ((ccci->sleep.wake_irqs & BIT(2)) &&\n'
        '\t    !disable_irq_wake(ccci->irq_wdt))\n'
        '\t\tccci->sleep.wake_irqs &= ~BIT(2);'))

    anchor = 'static int mtk_ccci_prepare(struct device *dev)'
    policy = (HERE / 'ccci_standby.h').read_text()
    platform = replace(files[MD], anchor, policy + '\n' + anchor)
    call = '\tmtk_ccci_irq_wake(ccci, true);'
    platform = replace(platform, call, (
        '\tif (!tinux_sleep_allowed(ccci))\n\t\treturn -EBUSY;\n' +
        call + '\n'
        '\tif (READ_ONCE(ccci->hif_on) &&\n'
        '\t    (ccci->sleep.wake_irqs != GENMASK(2, 0) ||\n'
        '\t     READ_ONCE(ccci->wdt_fired) || READ_ONCE(ccci->exception))) {\n'
        '\t\tmtk_ccci_irq_wake(ccci, false);\n'
        '\t\treturn -EBUSY;\n\t}'))
    files[MD] = platform
    return files


def source(root: Path, strict: bool) -> str:
    files = sources(root, strict)

    def section(name: str, begin: str, end: str) -> str:
        text = files['mtk_ccci' + name]
        start = text.index(begin)
        return text[start:text.index(end, start)]

    types = [
        section('.h', 'enum mtk_ccci_fsm_state {', 'enum mtk_ccci_supply'),
        section('_fsm.c', 'enum {\n\tCCCI_SIP_MD_CLOCK_REQUEST',
                'static const char * const mtk_ccci_supply_names'),
    ]
    # Keep the actual wire constants for the synthetic HS1 header.
    for token in ('MTK_CCCI_H_CHANNEL', 'MTK_CCCI_CTL_MD_INIT_START_BOOT',
                  'MTK_CCCI_CTL_MD_INIT_CHK_ID', 'MTK_CCCI_MD_FEATURE_PATTERN'):
        line, = [s for s in files['mtk_ccci.h'].splitlines()
                 if s.startswith('#define ' + token) and s.split()[1] == token]
        types.append(line)
    types.append(section('.h', 'enum mtk_ccci_channel {', '};') + '};')
    pm_start = ('static bool tinux_sleep_allowed(' if strict
                else 'static int mtk_ccci_prepare(')
    code = [
        section('_fsm.c', 'static void mtk_ccci_md_domain_detach(',
                '/**\n * mtk_ccci_fsm_init()'),
        section('_fsm.c', 'static int mtk_ccci_wait_brom(',
                '/*\n * Is the modem asleep?'),
        section('_fsm.c', 'static int mtk_ccci_power_off(',
                'static int mtk_ccci_fsm_stop('),
        section('_ccif.c', 'void mtk_ccci_irq_wake(', '/* CCIF channel names'),
        section('_md.c', pm_start, 'static const struct dev_pm_ops'),
    ]
    harness = (HERE / 'ccci_standby.c').read_text()
    harness = replace(harness, '/* PINNED_TYPES */', '\n'.join(types))
    return replace(harness, '/* PINNED_CODE */', '\n'.join(code))


def run(root: Path, strict: bool) -> None:
    code = source(root, strict)
    with tempfile.TemporaryDirectory() as temp:
        exe = Path(temp) / 'standby'
        subprocess.run([
            'cc', f'-DSTRICT={int(strict)}', '-std=gnu11', '-Wall', '-Wextra',
            '-Werror', '-Wno-unused-parameter',
            '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
            '-fno-omit-frame-pointer', '-x', 'c', '-o', exe, '-',
        ], input=code.encode(), cwd=temp, check=True, timeout=45)
        subprocess.run([exe], cwd=temp, check=True, timeout=10)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('kernel', type=Path)
    args = cli.parse_args()
    for guarded in (False, True):
        run(args.kernel, guarded)
