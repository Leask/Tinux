"""Add the RAM-only idle window to one pinned, built-in driver pair."""

from hashlib import sha256
from pathlib import Path
import sys

HOST = 'drivers/ufs/host/ufs-mediatek.c'
HEADER = 'drivers/ufs/host/ufs-mediatek.h'
FSM = 'drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c'
PINS = {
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
    for name, text in updated.items():
        (root / name).write_text(text, encoding='utf-8')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Pass the private kernel source directory.')
    apply(Path(sys.argv[1]))
