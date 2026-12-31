"""Isolate Serlk's first queue writes in the diskless experiment only."""

from titan2_ccci import REQUIRED
from titan2_md_lab import replace

CCIF = 'mtk_ccci_ccif.c'
FSM = 'mtk_ccci_fsm.c'
HEADER = 'mtk_ccci.h'


def function(code: str, signature: str) -> str:
    start = code.index('\n' + signature + '(') + 1
    return code[start:code.index('\n}', start) + 2] + '\n'


def prepare(ccif: str) -> str:
    """Map all three windows before committing to a power change."""
    for suffix, member, region in (('', 'ccism', 19), ('_exp', 'ccism_exp', 20)):
        original = (f'\tret = mtk_ccci_rings{suffix}_init(ccci, '
                    f'ccci->{member}, size);\n\tif (ret)\n\t\tgoto err;')
        ccif = replace(ccif, original, (
            f'\tccci->tinux_{member}_bytes = size;\n'
            f'\tif (size < {REQUIRED[region][1]}) {{\n'
            '\t\tret = -ENOSPC;\n\t\tgoto err;\n\t}'))

    # A partial map may call stop twice. Neither call may reset the peer.
    ccif = replace(ccif, '\tif (ccci->clks_on && ccci->ccism)\n'
                   '\t\tmtk_ccci_ccif_reset(ccci);\n\n', '')
    return replace(ccif, '\tmtk_ccci_ccif_reset(ccci);\n\treturn 0;', (
        f'\tif (ccci->rt_data_size < {REQUIRED[14][1]}) {{\n'
        '\t\tret = -ENOSPC;\n\t\tgoto err;\n\t}\n\treturn 0;'))


ARM = """int tinux_ccif_arm(struct mtk_ccci *ccci)
{
    int ret;

    if (!ccci->clks_on || ccci->irqs_on || ccci->irq_ccif[0] <= 0 ||
        ccci->irq_ccif[1] <= 0 || atomic_read(&ccci->ccif_pending) ||
        mtk_ccci_ccif_pending(ccci) || readl(ccci->ccif_ap + CCIF_BUSY))
        return -EBUSY;
    mtk_ccci_ccif_reset(ccci);
    ret = mtk_ccci_ccif_irq_start(ccci);
    if (ret)
        return ret;
    if (mtk_ccci_ccif_pending(ccci) || atomic_read(&ccci->ccif_pending))
        return -EIO;
    return 0;
}
"""

# Polling the power fields can reject a change. Only the simulator
# supplies an independent peer drain. The object build must fail closed.
DRAIN = """bool tinux_peer_drained(struct mtk_ccci *ccci)
{
    return false;
}
"""

LAYOUT = """static bool tinux_can_write(struct mtk_ccci *ccci)
{
    return ccci->lk_modem_gone && !ccci->md_domain_held &&
           ccci->ccif_clk_req && !READ_ONCE(ccci->hif_on) &&
           !atomic_read(&ccci->ccif_pending) &&
           pm_runtime_suspended(ccci->dev) &&
           !atomic_read(&ccci->dev->power.usage_count) &&
           tinux_md_verified(ccci->dev, false) &&
           mtk_ccci_md_pwr_ack(ccci) == 0 && tinux_peer_drained(ccci);
}

static int tinux_prepare_shared(struct mtk_ccci *ccci)
{
    int ret;

    if (!tinux_can_write(ccci))
        return -EBUSY;
    ret = mtk_ccci_rings_init(ccci, ccci->ccism, ccci->tinux_ccism_bytes);
    if (ret || !tinux_can_write(ccci))
        return ret ?: -EBUSY;
    ret = mtk_ccci_rings_exp_init(ccci, ccci->ccism_exp,
                                   ccci->tinux_ccism_exp_bytes);
    if (ret || !tinux_can_write(ccci))
        return ret ?: -EBUSY;
    ret = mtk_ccci_ccb_init(ccci);
    if (ret || !tinux_can_write(ccci))
        return ret ?: -EBUSY;
    wmb();
    return 0;
}

"""


def guarded(fsm: str) -> str:
    first = '\tif (!first || ccci->tinux_uncertain_boot)'
    fsm = replace(fsm, first, (
        '\tif (ccci->dpmaif || !mtk_ccci_rt_enabled())\n'
        '\t\treturn -EPERM;\n' + first))
    # Do not change power without an independent means to check the peer.
    check = '\tif (first && mtk_ccci_md_pwr_ack(ccci) != 1)'
    fsm = replace(fsm, check, (
        '\tif (!tinux_peer_supported(ccci))\n\t\treturn -EOPNOTSUPP;\n' + check))
    start = fsm.index('\tret = mtk_ccci_ccif_irq_start(ccci);')
    end = fsm.index('\n\tif (first) {', start)
    fsm = fsm[:start] + fsm[end:]
    start = fsm.index('\t/*\n\t * The CCB ring headers')
    end = fsm.index('\tret = mtk_ccci_power_on(ccci);', start)
    fsm = fsm[:start] + (
        '\tret = tinux_prepare_shared(ccci);\n\tif (ret)\n\t\tgoto fail;\n\n'
    ) + fsm[end:]
    # Do not experiment with MD-side SRAM access while MD is off.
    vector = '\t/* make the boot vector take effect: the modem starts */'
    fsm = replace(fsm, vector, (
        '\tret = tinux_ccif_arm(ccci);\n\tif (ret)\n\t\treturn ret;\n'
        '\tif (!tinux_md_verified(ccci->dev, true) ||\n'
        '\t    atomic_read(&ccci->ccif_pending))\n\t\treturn -EIO;\n' + vector))
    return replace(fsm, '\t\tmtk_ccci_port_register(ccci);\n', '')


SUPPORT = """bool tinux_peer_supported(struct mtk_ccci *ccci)
{
    return false;
}
"""


def adapt(files: dict[str, str]) -> None:
    """Input is the hash-checked standby generator output."""
    decl = 'int mtk_ccci_ccif_start(struct mtk_ccci *ccci);'
    member = '\tbool ccif_clk_req;'
    header = replace(files[HEADER], member, (
        '\tu32 tinux_ccism_bytes, tinux_ccism_exp_bytes;\n' + member))
    files[HEADER] = replace(header, decl, decl + '''
int tinux_ccif_arm(struct mtk_ccci *ccci);
bool tinux_peer_supported(struct mtk_ccci *ccci);
bool tinux_peer_drained(struct mtk_ccci *ccci);''')
    # Keep the two negative answers in the CCIF object. The FSM
    # object must still reference the provider and both checks.
    files[CCIF] = '\n'.join((prepare(files[CCIF]), ARM, SUPPORT, DRAIN))
    anchor = 'static int mtk_ccci_power_off(struct mtk_ccci *ccci)'
    files[FSM] = replace(guarded(files[FSM]), anchor, LAYOUT + anchor)


def fixture(files: dict[str, str], control: str) -> tuple[str, str]:
    """Insert real pinned ring layout and both CCIF mapping paths."""
    header = files[HEADER]
    ring = files['mtk_ccci_ring.c']
    types = header[header.index('struct mtk_ccci_ring {'):]
    types = types[:types.index('};') + 2]
    for token in ('MTK_CCCI_RINGQ_NUM', 'CCIF_BUSY'):
        line, = [line for line in (header + '\n' + control).splitlines()
                 if line.startswith('#define ') and line.split()[1] == token]
        types += '\n' + line

    layout = ring[ring.index('#define RB_CTL_MAGIC'):
                  ring.index('static void mtk_ccci_ring_copy_from')]
    code = layout.replace('\nint mtk_ccci_rings_', '\nstatic int mtk_ccci_rings_')
    start = 'int mtk_ccci_ccif_start'
    code += 'static ' + function(files[CCIF], 'void mtk_ccci_ccif_stop')
    code += 'static ' + function(files[CCIF], start)
    code += 'static ' + replace(function(control, start), start, 'int control_start')
    code += 'static ' + ARM + LAYOUT
    return types, code
