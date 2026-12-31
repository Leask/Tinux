"""Replay the pinned modem domain attach, first start and AP sleep offline."""

import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'tools')]
import ccci_provider  # noqa: E402
import ccci_queues  # noqa: E402
from ccci_replay import verified  # noqa: E402
from ccci_candidate import candidate  # noqa: E402
from titan2_md_lab import FSM, replace  # noqa: E402

MD = 'mtk_ccci_md.c'
MD_HASH = '30f6bc7866ecb8801421ed2911c284cbe19fea8b2c6d912a484635fe9ee18601'


CONFIRM = 'bool tinux_md_verified(struct device *dev, bool on);'


def provider(root: Path) -> str:
    """Type-check the shared readback on the disposable built-in driver."""
    code = ccci_provider.verified(root)[ccci_provider.DRIVER]
    code = ccci_provider.checked_provider(code)
    return code + '\n' + ccci_provider.fields() + '\n' + CONFIRM + """
bool tinux_md_verified(struct device *dev, bool on)
{
    struct generic_pm_domain *domain;
    struct scpsys_domain *pd;
    struct scpsys *spm;

    if (!dev->pm_domain)
        return false;
    domain = pd_to_genpd(dev->pm_domain);
    if (domain->power_on != scpsys_power_on ||
        domain->power_off != scpsys_power_off)
        return false;
    pd = to_scpsys_domain(domain);
    spm = pd->scpsys;
    if (spm->soc_data != &mt6878_scpsys_data || !spm->bus_prot ||
        spm->domains[MT6878_POWER_DOMAIN_MD] != domain)
        return false;
    return tinux_md_confirm(pd, on);
}
"""


def guarded_start(fsm: str) -> str:
    """Offline first start only. Do not retry a partial power transition."""
    # Limit the whole HS2 exchange as well as the normal quiet interval.
    # Test budget, not a measured deadline for the handset firmware.
    poll = '\t\tif (READ_ONCE(ccci->hs2_seen))'
    fsm = replace(fsm, poll, (
        '\t\tif (time_after_eq(jiffies, t0 +\n'
        '\t\t\tmsecs_to_jiffies(3 * MTK_CCCI_HS2_TIMEOUT_MS)))\n'
        '\t\t\treturn -ETIMEDOUT;\n' + poll))

    # Move port publication to the far side of the one-shot clock release.
    ready = '\tWRITE_ONCE(ccci->state, MTK_CCCI_FSM_READY);'
    ports = '\tmtk_ccci_port_register(ccci);'
    fsm = replace(replace(fsm, ready + '\n', ''), ports + '\n', '')
    fsm = replace(fsm, '"modem ready, HS2 ', '"HS2 ')
    release = '\tmtk_ccci_sip(ccci, CCCI_SIP_CCIF_CLK_RELEASE, 0, 0, &res);'
    fsm = replace(fsm, release, release + (
        '\n\tif (res.a0) {\n'
        '\t\tccci->tinux_uncertain_boot = true;\n'
        '\t\treturn;\n\t}'))

    # Do not release the boot vector with an unconfirmed flight-mode
    # change, PM reference, power ACK or second boot ROM completion.
    flight = '\tmtk_ccci_sip(ccci, CCCI_SIP_MD_FLIGHT_MODE_SET, 0, 0, &res);'
    fsm = replace(fsm, flight, flight + '\n\tif (res.a0)\n\t\treturn -EIO;')
    warn = '\t\tdev_warn(ccci->dev, "boot ROM not done, releasing anyway\\n");'
    check = '\tif (mtk_ccci_wait_brom(ccci))'
    fsm = replace(fsm, check + '\n' + warn, (
        '\tif (!pm_runtime_active(ccci->dev) ||\n'
        '\t    !tinux_md_verified(ccci->dev, true) ||\n'
        '\t    mtk_ccci_md_pwr_ack(ccci) != 1)\n'
        '\t\treturn -EIO;\n' + check + '\n\t\treturn -ETIMEDOUT;'))
    vector = '\t/* make the boot vector take effect: the modem starts */'
    fsm = replace(fsm, vector, (
        '\tif (atomic_read(&ccci->ccif_pending))\n\t\treturn -EIO;\n' +
        vector))
    boot = '\t\t     CCCI_SIP_PWR_KERNEL_BOOT_UP, 0, &res);'
    fsm = replace(fsm, boot, boot + '\n\tif (res.a0)\n\t\treturn -EIO;')

    # The OFF callback may return success before the real provider did
    # all its work. Check the PM state before proceeding toward CCB.
    ack = '\t\tif (mtk_ccci_md_pwr_ack(ccci) != 0)'
    fsm = replace(fsm, ack, (
        '\t\tif (!pm_runtime_suspended(ccci->dev) ||\n'
        '\t\t    !tinux_md_verified(ccci->dev, false) ||\n'
        '\t\t    mtk_ccci_md_pwr_ack(ccci) != 0)'))
    gated = '\t\t    mtk_ccci_md_pwr_ack(ccci) != 0)\n\t\t\treturn -EIO;\n\t} else {'
    fsm = replace(fsm, gated,
                  '\t\t    !tinux_md_verified(ccci->dev, false) ||\n' + gated)
    vector_check = '\tif (atomic_read(&ccci->ccif_pending))'
    fsm = replace(fsm, vector_check, (
        '\tif (!tinux_md_verified(ccci->dev, true) ||\n'
        '\t    atomic_read(&ccci->ccif_pending))'))
    boundary = '\tif (ccci->state != MTK_CCCI_FSM_LK_OWNED &&'
    fsm = replace(fsm, boundary, (
        '\tif (!first || ccci->tinux_uncertain_boot)\n'
        '\t\treturn -EPERM;\n' + boundary))
    begin = '\tbool first = !ccci->lk_modem_gone;'
    fsm = replace(fsm, begin, begin + '\n\tbool switching = false;')
    takeover = '\t\tret = mtk_ccci_power_off(ccci);'
    idx = fsm.index('static int mtk_ccci_fsm_start(')
    end = fsm.index('static int mtk_ccci_fsm_stop(', idx)
    start = replace(fsm[idx:end], takeover, (
        '\t\tswitching = true;\n'
        '\t\tif (atomic_read(&ccci->ccif_pending)) {\n'
        '\t\t\tret = -EIO;\n\t\t\tgoto fail;\n\t\t}\n' + takeover))
    # The IRQ handler can latch the first HS1 while the boot request
    # returns. Do not clear ccif_pending again when enabling transport.
    hs1 = '\tWRITE_ONCE(ccci->state, MTK_CCCI_FSM_WAIT_HS1);'
    start = replace(start, hs1, hs1 + (
        '\n\tWRITE_ONCE(ccci->hif_on, true);\n'
        '\tmtk_ccci_hif_resume(ccci);'))
    release_call = ('\t\tif (!READ_ONCE(ccif_clk_hold))\n'
                    '\t\t\tmtk_ccci_ccif_clk_release(ccci);')
    start = replace(start, release_call, (
        '\t\tret = -EIO;\n'
        '\t\tif (!ccci->ccif_clk_req || READ_ONCE(ccif_clk_hold))\n'
        '\t\t\tgoto fail;\n'
        '\t\tmtk_ccci_ccif_clk_release(ccci);\n'
        '\t\tif (ccci->ccif_clk_req || ccci->tinux_uncertain_boot ||\n'
        '\t\t    READ_ONCE(ccci->exception) || READ_ONCE(ccci->wdt_fired) ||\n'
        '\t\t    !ccci->md_domain_held || !pm_runtime_active(ccci->dev) ||\n'
        '\t\t    !tinux_md_verified(ccci->dev, true) ||\n'
        '\t\t    mtk_ccci_md_pwr_ack(ccci) != 1)\n'
        '\t\t\tgoto fail;\n'
        '\t' + ready + '\n\t' + ports))
    # No second put, reset, shared-memory inspection or firmware request
    # after an ambiguous switch. This is containment, not live recovery.
    terminal = (
        'static void tinux_terminal(struct mtk_ccci *ccci)\n{\n'
        '\tccci->tinux_uncertain_boot = true;\n'
        '\tWRITE_ONCE(ccci->state, MTK_CCCI_FSM_FAILED);\n'
        '\tWRITE_ONCE(ccci->hif_on, false);\n'
        '\tmtk_ccci_wdt_irq_stop(ccci);\n'
        '\tmtk_ccci_ccif_irq_stop(ccci);\n'
        '\tmtk_ccci_hif_stop(ccci);\n}\n\n')
    start = replace(start, '\nfail:\n', (
        '\nfail:\n'
        '\tif (switching) {\n'
        '\t\ttinux_terminal(ccci);\n'
        '\t\treturn ret;\n\t}\n'))
    stop = '\tswitch (ccci->state) {'
    suffix = fsm[end:]
    pos = suffix.index(stop)
    suffix = (suffix[:pos] +
              '\tif (ccci->tinux_uncertain_boot || ccci->md_domain_held)\n'
              '\t\treturn -EPERM;\n' +
              suffix[pos:])
    command = '\tif (!strcmp(cmd, "dry-run")) {'
    suffix = replace(suffix, command, (
        '\tif (ccci->tinux_uncertain_boot) {\n'
        '\t\tmutex_unlock(&ccci->fsm_lock);\n'
        '\t\treturn -EPERM;\n\t}\n' + command))
    return fsm[:idx] + terminal + start + suffix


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
    include = '#include "mtk_ccci.h"'
    files[name] = replace(guarded_start(files[name]), include,
                          include + '\n\n' + CONFIRM)

    # Clear sequence numbers and the software latch before IRQ setup,
    # but keep ring I/O closed during both PM edges and the ROM waits.
    hif = 'mtk_ccci_hif.c'
    enable = files[hif].index('\tWRITE_ONCE(ccci->hif_on, true);')
    end = files[hif].index('\n}', enable)
    publish = files[hif][enable:end]
    if not publish.startswith('\tWRITE_ONCE(ccci->hif_on, true);\n'
                              '\tqueue_delayed_work('):
        raise ValueError('unexpected HIF startup')
    files[hif] = replace(files[hif], publish,
                         '\tWRITE_ONCE(ccci->hif_on, false);')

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
    # If late suspend rejects a boot, PM still calls resume. Block
    # earlier to avoid transport callbacks for an uncertain modem.
    wake = '\tif (ccci->md_domain && !device_may_wakeup(dev)) {'
    platform = replace(platform, wake, (
        '\tif (ccci->tinux_uncertain_boot) {\n'
        '\t\tmutex_unlock(&ccci->fsm_lock);\n'
        '\t\treturn -EBUSY;\n\t}\n' + wake))
    call = '\tmtk_ccci_irq_wake(ccci, true);'
    platform = replace(platform, call, (
        '\tif (!tinux_sleep_allowed(ccci, false))\n\t\treturn -EBUSY;\n' +
        call + '\n'
        '\tif (!tinux_sleep_allowed(ccci, true)) {\n'
        '\t\tmtk_ccci_irq_wake(ccci, false);\n'
        '\t\treturn -EBUSY;\n\t}'))
    # A fault may close HIF after late suspend completed. On a noirq
    # refusal PM still invokes resume_early to drop the wake references.
    marker = '\t\tccci->sleep.suspends++;'
    sample = '\tif (READ_ONCE(ccci->hif_on)) {\n' + marker
    platform = replace(platform, sample, (
        '\tif (!tinux_sleep_allowed(ccci, true))\n'
        '\t\treturn -EBUSY;\n' + sample))
    files[MD] = platform
    return files


def source(root: Path, strict: bool, *, kunit: bool = False) -> str:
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
    if kunit:
        if not strict:
            raise ValueError('joint test requires the guarded FSM')
        control = files[ccci_queues.CCIF]
        ccci_queues.adapt(files)
        queue_types, queues = ccci_queues.fixture(files, control)
        types.append(queue_types)
        body = section('_fsm.c', 'static int mtk_ccci_wait_brom(',
                       '/*\n * Is the modem asleep?')
        body += section('_fsm.c', 'static int mtk_ccci_power_off(',
                        'static int mtk_ccci_fsm_stop(')
        # Only the diskless kernel wires in the actual UFS release.
        enable = '\tWRITE_ONCE(ccci->hif_on, true);'
        body = replace(body, enable, (
            '\tret = finish_switch(ccci);\n'
            '\tif (ret)\n\t\tgoto fail;\n' + enable))
        harness = (HERE / 'ccci_handoff.c').read_text()
        harness = replace(harness, '/* TINUX_TYPES */', '\n'.join(types))
        harness = replace(harness, '/* TINUX_QUEUES */', queues)
        return replace(harness, '/* TINUX_START */', body)
    pm_start = ('static bool tinux_sleep_allowed(' if strict
                else 'static int mtk_ccci_prepare(')
    code = [
        section('_hif.c', 'void mtk_ccci_hif_start(', '/**'),
        section('_fsm.c', 'static void mtk_ccci_md_domain_detach(',
                '/**\n * mtk_ccci_fsm_init()'),
        section('_fsm.c', 'static int mtk_ccci_wait_brom(',
                '/*\n * Is the modem asleep?'),
        section('_fsm.c', 'static int mtk_ccci_power_off(',
                '/**\n * mtk_ccci_fsm_ready_exception()'),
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
    cli.add_argument('--kunit', action='store_true')
    args = cli.parse_args()
    if args.kunit:
        sys.stdout.write(source(args.kernel, True, kunit=True))
        sys.exit(0)
    for guarded in (False, True):
        run(args.kernel, guarded)
