"""Add the RAM-only idle window to one pinned, built-in driver pair."""

from hashlib import sha256
from pathlib import Path
import sys

HOST = 'drivers/ufs/host/ufs-mediatek.c'
HEADER = 'drivers/ufs/host/ufs-mediatek.h'
FSM = 'drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c'
DOMAINS = 'drivers/pmdomain/mediatek/'
PROVIDER = DOMAINS + 'mtk-pm-domains.c'
MD = 'drivers/net/wwan/mtk_ccci/mtk_ccci_md.c'
LPM = 'drivers/soc/mediatek/mtk-lpm.c'
PINS = {
    MD: '30f6bc7866ecb8801421ed2911c284cbe19fea8b2c6d912a484635fe9ee18601',
    LPM: 'aea2640d291e9828d23bac1ad9cfdacc38bfc2b0c395d326ab5cc503a2a81b7c',
    PROVIDER:
        '4b2e70b1a94a6161e34f598173c37dd0387ca1d2ac14182ff206a229c96e5b8e',
    DOMAINS + 'mtk-pm-domains.h':
        'ba72f9bd6b3b5195e792d3fb17d1e7763eee3e29e405ab06c1ecaa7738862f17',
    DOMAINS + 'mt6878-pm-domains.h':
        '4914a3d4c3efa3788a8714885a291b9afc37b98367443da5a2ae80386d72d88f',
    'include/dt-bindings/power/mediatek,mt6878-power.h':
        'a25d586394c8af9f74bb039270ebc71fce03dcd2ac2819528c88ed9c61fafb8b',
    HOST: 'e0a07babd66e0418cd487488946f0952632ef92ece5f80f269c779645798cd7d',
    HEADER: 'aa2e5092c95db7c7bf06693e51466e5f85c9f3d737ecaa63bdc07a93faeba7c9',
    FSM: 'cc5fb0da6233fa0154ee37c2e231e7cac7eeda239670cdad72523f813f6d4578',
}


def replace(text: str, anchor: str, updated: str) -> str:
    if text.count(anchor) != 1:
        raise ValueError('unexpected kernel source anchor')
    return text.replace(anchor, updated)


def record_gated_clock(host: str) -> str:
    """Use the last live sample. Never read MMIO after power-down."""
    skip = '\tif (host->ref_clk_enabled == on)'
    host = replace(host, skip, '\thost->tinux_h8_ack = false;\n' + skip)
    # The timeout path can clear the cache. Even a successful equality
    # check can match stale ON bits after a lost release request.
    success = '\thost->ref_clk_enabled = on;'
    evidence = ('\n\thost->tinux_h8_ack = !on &&\n'
                '\t\t!(value & (REFCLK_REQUEST | REFCLK_ACK)) &&\n'
                '\t\tufshcd_is_link_hibern8(hba);')
    return replace(host, success, success + evidence)


def patch(files: dict[str, str], guard: str, modem: str) -> dict[str, str]:
    field = '\tbool ref_clk_enabled;'
    header = replace(files[HEADER], field, field + '\n\tbool tinux_h8_ack;')
    host = record_gated_clock(files[HOST])
    init = '/**\n * mtk_ccci_fsm_init()'
    fsm = replace(files[FSM], init, modem + '\n' + init)
    call = '\tret = mtk_ccci_md_domain_attach(ccci);\n\tif (ret)\n\t\treturn ret;\n'
    fsm = replace(fsm, call + '\n\treturn 0;',
                  call + '\n\treturn tinux_test_init(ccci);')
    return {HEADER: header, HOST: host + '\n' + guard, FSM: fsm}


def block_md_switches(code: str) -> str:
    """Reject MD changes even during early probe and error cleanup."""
    first = 'static int scpsys_power_on_internal(struct scpsys_domain *pd)'
    code = replace(code, first, (
        'static atomic_t tinux_switch_denied = ATOMIC_INIT(0);\n\n' + first))
    for action in ('on', 'off'):
        start = code.index('static int scpsys_power_' + action +
                           '_internal(struct scpsys_domain *pd)\n{')
        end = code.index('\n}', start)
        body = code[start:end]
        decl = '\tint ret;\n\n'
        barrier = ('\tif (pd->data == &scpsys_domain_data_mt6878['
                   'MT6878_POWER_DOMAIN_MD]) {\n'
                   '\t\tatomic_set(&tinux_switch_denied, 1);\n'
                   '\t\treturn -EPERM;\n\t}\n\n')
        code = replace(code, body, replace(body, decl, decl + barrier))
    return code


def observer(code: str, monitor: str) -> str:
    probe = 'static int scpsys_probe(struct platform_device *pdev)'
    tail = '\treturn 0;\n\nerr_cleanup_domains:'
    code = replace(code, probe, monitor + '\n' + probe)
    return replace(code, tail, '\ttinux_md_register(scpsys);\n' + tail)


def sleep_hooks(code: str) -> str:
    """Use the modem driver's PM ordering without starting HIF."""
    declaration = 'extern void tinux_md_noirq(struct mtk_ccci *md, bool wake);\n\n'
    for phase, wake in (('suspend', 'false'), ('resume', 'true')):
        head = (f'static int mtk_ccci_{phase}_noirq(struct device *dev)\n'
                '{\n\tstruct mtk_ccci *ccci = dev_get_drvdata(dev);\n')
        hook = f'\n\ttinux_md_noirq(ccci, {wake});\n'
        code = replace(code, head, declaration + head + hook)
        declaration = ''
    return code


def clock_snapshots(code: str) -> str:
    """Keep only six channels from the existing request-status reads."""
    for name, var, when in (('entry', 'e', 'entry'), ('wake', 'w', 'wake up')):
        struct = f'struct mtk_lpm_{name} {{\n'
        code = replace(code, struct, struct + '\tchar tinux_rc[28];\n')
        call = f'mtk_lpm_log_rc(lpm, "suspend {when}"'
        code = replace(code, call + ');', call + f', {var}.tinux_rc);')
        start = code.index(f'static ssize_t last_{name}_show(')
        body = code[start:code.index('\n}', start)]
        tail = '\treturn seq_buf_used(&s);'
        show = (f'\tif ({var}.tinux_rc[0])\n'
                f'\t\tseq_buf_printf(&s, "tinux_rc %s\\n", {var}.tinux_rc);\n')
        code = replace(code, body, replace(body, tail, show + tail))

    start = code.index('static void mtk_lpm_rc_names(')
    original = code[start:code.index('\n}', start)]
    body = replace(original, 'struct seq_buf *s)', 'struct seq_buf *s, char *rc)')
    branch = '\t\tif (v & bit)'
    capture = (
        '\t\t/* md1, md2, md3, mdrf, mmw and ufs (outside the latch). */\n'
        '\t\tif (rc && ((i >= 1 && i <= 5) || i == 13)) {\n'
        '\t\t\tunsigned int j = i == 13 ? 5 : i - 1;\n\n'
        "\t\t\trc[j] = '0' + !!(v & BIT(0));\n"
        "\t\t\trc[j + 7] = '0' + !!(v & BIT(1));\n"
        "\t\t\trc[j + 14] = '0' + !!(v & BIT(15));\n"
        "\t\t\trc[j + 21] = '0' + !!(v & BIT(13));\n"
        '\t\t}\n')
    body = replace(body, branch, capture + branch)
    code = replace(code, original, body)
    head = 'static void mtk_lpm_log_rc(struct mtk_lpm *lpm, const char *when)'
    start = code.index(head)
    original = code[start:code.index('\n}', start)]
    body = replace(original, head, head[:-1] + ', char *rc)')
    check = '\tif (!lpm->rc)'
    init = ('\tmemset(rc, 0, 28);\n'
            '\tif (!lpm->rc)\n\t\treturn;\n'
            '\tif (!strstr(saved_command_line, " rdinit=/tinux-ram-test "))\n'
            '\t\trc = NULL;\n'
            '\telse\n'
            '\t\tmemcpy(rc, "000000/000000/000000/000000", 28);\n')
    # An absent controller must never appear as six idle channels.
    body = replace(body, check + '\n\t\treturn;\n', init)
    for bit in ('RC_REQ_FPM', 'RC_CFG_SW_FPM_EN', 'RC_CFG_SW_SRCLKEN_RC_EN'):
        arg = 'rc' if bit == 'RC_REQ_FPM' else 'NULL'
        body = replace(body, bit + ', &s);', f'{bit}, &s, {arg});')
    header = '#include <linux/interrupt.h>'
    code = replace(code, header, '#include <linux/init.h>\n' + header)
    return replace(code, original, body)


def apply(root: Path) -> None:
    sources = {}
    for name, expected in PINS.items():
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError('expected regular kernel sources')
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != expected:
            raise ValueError('unrecognized kernel tree')
        sources[name] = raw.decode('utf-8')
    here = Path(__file__).parent
    updated = patch(sources, (here / 'ufs_window.c').read_text('utf-8'),
                    (here / 'ccci_window.c').read_text('utf-8'))
    updated[MD] = sleep_hooks(sources[MD])
    updated[LPM] = clock_snapshots(sources[LPM])
    updated[PROVIDER] = observer(
        block_md_switches(sources[PROVIDER]), (here / 'md_status.c').read_text('utf-8'))
    for name, text in updated.items():
        (root / name).write_text(text, encoding='utf-8')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Pass the private kernel source directory.')
    apply(Path(sys.argv[1]))
