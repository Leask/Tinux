"""An offline first-handoff experiment, never part of a board build."""

from hashlib import sha256
from titan2_md_lab import FSM, PINS, replace


def candidate(source: str) -> str:
    """Add checks inside the existing first-start path of a private copy."""
    if sha256(source.encode()).hexdigest() != PINS[FSM]:
        raise ValueError('unexpected CCCI FSM revision')

    # Test strictly positive acknowledgement before changing any CCIF state.
    first = '\tWRITE_ONCE(ccci->state, MTK_CCCI_FSM_STARTING);'
    source = replace(source, first, (
        '\tif (first && mtk_ccci_md_pwr_ack(ccci) != 1)\n'
        '\t\treturn -EIO;\n' + first))
    # Nonzero SiP results are unqualified, not decoded firmware errors.
    request = '\tccci->ccif_clk_req = true;'
    source = replace(source, request, request + (
        '\n\tif (first && res.a0) {\n'
        '\t\tret = -EIO;\n'
        '\t\tgoto fail;\n'
        '\t}'))
    # The LK handoff and a later stop of a running modem are distinct.
    start = source.index('static int mtk_ccci_power_off(')
    end = source.index('static int mtk_ccci_power_on(', start)
    off = source[start:end]
    decl = '\tstruct arm_smccc_res res;'
    off = replace(off, decl, decl + (
        '\n\tbool takeover = !ccci->lk_modem_gone && !ccci->md_domain_held;\n'
        '\tunsigned int gates;'))
    get = '\t\tret = pm_runtime_resume_and_get(ccci->dev);'
    off = replace(off, get, (
        '\t\tif (takeover && mtk_ccci_md_pwr_ack(ccci) != 1)\n'
        '\t\t\treturn -EIO;\n' + get))
    ack = '\tif (ret >= 0 && mtk_ccci_md_pwr_ack(ccci) > 0) {'
    off = replace(off, ack, (
        '\tif (takeover) {\n'
        '\t\tif (ret < 0)\n'
        '\t\t\treturn ret;\n'
        '\t\tif (mtk_ccci_md_pwr_ack(ccci) != 0)\n'
        '\t\t\treturn -EIO;\n'
        '\t} else ' + ack.lstrip()))
    gate = '\tmtk_ccci_topckgen_md_clk(ccci, false);'
    off = replace(off, gate, (
        '\tif (takeover) {\n'
        '\t\tif (res.a0 || mtk_ccci_topckgen_md_clk(ccci, false) ||\n'
        '\t\t    regmap_read(ccci->topckgen, TOPCKGEN_MD1_CLK_MOD, &gates) ||\n'
        '\t\t    (gates & TOPCKGEN_MD1_CLK_MASK) != TOPCKGEN_MD1_CLK_MASK ||\n'
        '\t\t    mtk_ccci_md_pwr_ack(ccci) != 0)\n'
        '\t\t\treturn -EIO;\n'
        '\t} else {\n\t' + gate + '\n\t}'))
    return source[:start] + off + source[end:]
