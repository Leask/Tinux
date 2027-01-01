"""Keep cold, unused MM_INFRA children off in the diskless Titan 2 lab."""

from hashlib import sha256
from pathlib import Path
import sys

DRIVER = 'drivers/pmdomain/mediatek/mtk-pm-domains.c'
PIN = '4b2e70b1a94a6161e34f598173c37dd0387ca1d2ac14182ff206a229c96e5b8e'
TABLE = 'drivers/pmdomain/mediatek/mt6878-pm-domains.h'
TABLE_PIN = '4914a3d4c3efa3788a8714885a291b9afc37b98367443da5a2ae80386d72d88f'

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

\tif (regmap_read(pd->scpsys->base, pd->data->ctl_offs, &val))
\t\treturn false;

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
    if (any(source.count(tag) != 1 for tag in (FIELD, FUNCTION, FIRST))
            or source.count(CAP) != 3 or 'pd->keep_default_off' in source):
        raise ValueError('unexpected domain policy')
    source = source.replace(FIELD, FIELD + '\tbool keep_default_off;\n')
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
