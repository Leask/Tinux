"""Keep cold, unused MM_INFRA children off in the diskless Titan 2 lab."""

from hashlib import sha256
from pathlib import Path
import sys

DRIVER = 'drivers/pmdomain/mediatek/mtk-pm-domains.c'
PIN = '4b2e70b1a94a6161e34f598173c37dd0387ca1d2ac14182ff206a229c96e5b8e'
TABLE = 'drivers/pmdomain/mediatek/mt6878-pm-domains.h'
TABLE_PIN = '4914a3d4c3efa3788a8714885a291b9afc37b98367443da5a2ae80386d72d88f'

# Monitor only the direct MM_PROC switch. The first bytes survive retries.
# Read the already sampled value, never perform I/O from the sysfs getter.
MONITOR = '''static DEFINE_SPINLOCK(tinux_mm_lock);
static char tinux_mm_log[17];
static unsigned int tinux_mm_len;

static void tinux_mm_note(struct scpsys_domain *pd, char event)
{
\tconst struct scpsys_domain_data *domains = scpsys_domain_data_mt6878;
\tunsigned long flags;

\tif (pd->data != &domains[MT6878_POWER_DOMAIN_MM_PROC_DORMANT])
\t\treturn;

\tspin_lock_irqsave(&tinux_mm_lock, flags);
\tif (tinux_mm_len < sizeof(tinux_mm_log) - 1)
\t\ttinux_mm_log[tinux_mm_len++] = event;
\telse
\t\ttinux_mm_log[tinux_mm_len - 1] = '!';
\tspin_unlock_irqrestore(&tinux_mm_lock, flags);
}

static int tinux_mm_get(char *buf, const struct kernel_param *kp)
{
\tunsigned long flags;
\tchar copy[sizeof(tinux_mm_log)];

\tspin_lock_irqsave(&tinux_mm_lock, flags);
\tmemcpy(copy, tinux_mm_log, sizeof(copy));
\tspin_unlock_irqrestore(&tinux_mm_lock, flags);
\treturn sysfs_emit(buf, "%s\\n", copy);
}

static const struct kernel_param_ops tinux_mm_ops = {
\t.get = tinux_mm_get,
};
module_param_cb(tinux_mm_probe, &tinux_mm_ops, NULL, 0400);

'''
POWER = 'static int scpsys_power_on(struct generic_pm_domain *genpd)'
OFF = '\tret = scpsys_power_off_internal(pd);'
UP = '\tpd->powered = true;'
DOWN = "\n\ttinux_mm_note(pd, ret ? 'E' : 'D');"
ON = "\n\ttinux_mm_note(pd, 'U');"

# The pinned MT6878 table uses one PWR_CON word for both ACKs. Both switch
# requests must also be clear. Any ambiguity retains the original policy.
# Keep the decision per domain so that init and probe unwind always agree.
COLD = '''static bool tinux_mm_cold(struct scpsys_domain *pd)
{
\tconst struct scpsys_domain_data *domains = scpsys_domain_data_mt6878;
\tu32 val;

\t/* Never change MM_INFRA itself, DISP, or an active child. */
\tif (pd->data != &domains[MT6878_POWER_DOMAIN_VEN0] &&
\t    pd->data != &domains[MT6878_POWER_DOMAIN_VDE0] &&
\t    pd->data != &domains[MT6878_POWER_DOMAIN_MM_PROC_DORMANT])
\t\treturn false;
\tif (!of_machine_is_compatible("unihertz,titan2"))
\t\treturn false;

\tif (regmap_read(pd->scpsys->base, pd->data->ctl_offs, &val)) {
\t\ttinux_mm_note(pd, 'x');
\t\treturn false;
\t}
\t/* MT6878 requests at 2:3, acknowledgements at 30:31. */
\ttinux_mm_note(pd, "0123456789abcdef"[((val >> 2) & 3) |
\t\t\t\t\t       ((val >> 28) & 12)]);

\treturn !(val & (PWR_ON_BIT | PWR_ON_2ND_BIT |
\t\t\tMT6878_PWR_ACK | MT6878_PWR_ACK_2ND));
}

'''
FIELD = '\tbool boot_on;\n'
FUNCTION = 'static struct\ngeneric_pm_domain *scpsys_add_one_domain('
CAP = 'MTK_SCPD_CAPS(pd, MTK_SCPD_KEEP_DEFAULT_OFF)'
FIRST = '\tif (' + CAP + ') {\n\t\tbool domain_is_on;'
INIT = '''\tpd->keep_default_off = MTK_SCPD_CAPS(pd, MTK_SCPD_KEEP_DEFAULT_OFF) ||
\t\t\t       tinux_mm_cold(pd);
'''


def patch(source):
    anchors = (FIELD, FUNCTION, FIRST, POWER, UP, OFF)
    if (any(source.count(tag) != 1 for tag in anchors)
            or source.count(CAP) != 3 or 'pd->keep_default_off' in source):
        raise ValueError('unexpected domain policy')
    source = source.replace(FIELD, FIELD + '\tbool keep_default_off;\n')
    source = source.replace(POWER, MONITOR + POWER)
    source = source.replace(UP, UP + ON).replace(OFF, OFF + DOWN)
    source = source.replace(FUNCTION, COLD + FUNCTION)
    before, first, rest = source.partition(FIRST)
    return before + INIT + (first + rest).replace(CAP, 'pd->keep_default_off')


def apply(root):
    def checked(name, pin):
        path = root / name
        if path.resolve() != root.resolve() / name:
            raise ValueError('unexpected domain source path')
        data = path.read_bytes()
        if sha256(data).hexdigest() != pin:
            raise ValueError('unexpected domain source revision')
        return data

    checked(TABLE, TABLE_PIN)
    source = checked(DRIVER, PIN).decode('utf-8')
    (root / DRIVER).write_text(patch(source), encoding='utf-8')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Pass the private lab kernel source directory.')
    apply(Path(sys.argv[1]))
