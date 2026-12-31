"""Compose a diskless KUnit test from a local, pinned MediaTek provider."""

import argparse
from hashlib import sha256
from pathlib import Path
import sys

DIR = Path('drivers/pmdomain/mediatek')
DRIVER = DIR / 'mtk-pm-domains.c'
FSM = Path('drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c')
PINS = {
    FSM:
        'cc5fb0da6233fa0154ee37c2e231e7cac7eeda239670cdad72523f813f6d4578',
    DRIVER:
        '4b2e70b1a94a6161e34f598173c37dd0387ca1d2ac14182ff206a229c96e5b8e',
    DIR / 'mtk-pm-domains.h':
        'ba72f9bd6b3b5195e792d3fb17d1e7763eee3e29e405ab06c1ecaa7738862f17',
    DIR / 'mt6878-pm-domains.h':
        '4914a3d4c3efa3788a8714885a291b9afc37b98367443da5a2ae80386d72d88f',
    Path('include/dt-bindings/power/mediatek,mt6878-power.h'):
        'a25d586394c8af9f74bb039270ebc71fce03dcd2ac2819528c88ed9c61fafb8b',
}


def check_isolation(code: str) -> str:
    """Patch just the two isolation writes in a diskless test copy."""
    for action, state, failure in (
        ('clear', 'false', 'goto err_pwr_ack'),
        ('set', 'true', 'return ret'),
    ):
        pad = '  ' if action == 'clear' else ''
        call = (f'regmap_{action}_bits(scpsys->base, '
                'pd->data->ext_buck_iso_offs,\n'
                f'\t\t\t\t{pad}pd->data->ext_buck_iso_mask);')
        if code.count(call) != 1:
            raise ValueError(f'expected one isolation {action}')
        code = code.replace(call, (
            '{\n'
            f'\t\tret = tinux_md_isolation(scpsys, pd->data, {state});\n'
            '\t\tif (ret)\n'
            f'\t\t\t{failure};\n'
            '\t}'))
    return code


def check_bus(code: str) -> str:
    """Keep Serlk's polls. Check MD writes and enable levels separately."""
    md = 'pd->data == &mt6878_scpsys_data.domains_data[MT6878_POWER_DOMAIN_MD]'
    for action, call, expect, fail in (
        ('set', 'enable', 'true', 'return -EIO;'),
        ('clr', 'disable', 'false', 'ret = -EIO;\n\t\tgoto err_disable_sram;'),
    ):
        write = (f'regmap_write(regmap, bpd->bus_prot_{action}, '
                 'bpd->bus_prot_set_clr_mask)')
        branch = '\telse\n\t\t' + write + ';'
        # Always perform the original write, including for other domains.
        checked = ('\telse if (' + write + ' &&\n\t\t ' + md + ')\n'
                   '\t\treturn -EIO;')
        begin = f'\tret = scpsys_bus_protect_{call}(pd, 0);'
        if code.count(branch) != 1 or code.count(begin) != 1:
            raise ValueError('unexpected MD bus protection path')
        code = code.replace(branch, checked)
        code = code.replace(begin, begin + '\n\tif (!ret && ' + md +
                            ' &&\n\t    !tinux_md_bus(pd, ' + expect +
                            ')) {\n\t\t' + fail + '\n\t}')
    return code


def checked_provider(code: str) -> str:
    """Apply the same MD checks in KUnit and the board-configured objects."""
    code = check_bus(check_isolation(code))
    marker = 'static int scpsys_power_on_internal('
    if code.count(marker) != 1:
        raise ValueError('expected one power-on callback')
    prototypes = (
        'static int tinux_md_isolation(struct scpsys *spm,\n'
        '    const struct scpsys_domain_data *data, bool set);\n'
        'static bool tinux_md_bus(struct scpsys_domain *pd, bool block);\n\n')
    return code.replace(marker, prototypes + marker)


def shutdown(fsm: str, checked: bool) -> str:
    """Replay the first CCCI put against the diskless provider."""
    start = fsm.index('static int mtk_ccci_power_off(')
    block = fsm[start:fsm.index('static int mtk_ccci_power_on(', start)]
    if not checked:
        return block
    put = 'ret = pm_runtime_put_sync(ccci->dev);'
    if block.count(put) != 1:
        raise ValueError('expected one synchronous put')
    block = block.replace(put, 'ret = test_put(ccci);')
    ack = '\tif (ret >= 0 && mtk_ccci_md_pwr_ack(ccci) > 0) {'
    if block.count(ack) != 1:
        raise ValueError('expected one post-put ACK check')
    pos = block.index(ack)
    end = block.index('\n\t}', pos) + len('\n\t}')
    # Model a nonzero firmware result as unconfirmed in this test.
    flight = ('\tmtk_ccci_sip(ccci, CCCI_SIP_MD_FLIGHT_MODE_SET, '
              '1, 0, &res);')
    gate = '\tmtk_ccci_topckgen_md_clk(ccci, false);'
    pair = flight + '\n' + gate
    if (block.count(flight) != 1 or block.count(gate) != 1 or
            pair not in block[end:]):
        raise ValueError('expected one flight and clock sequence')
    block = block.replace(pair, (
        '\tif (!test_still_off(ccci))\n'
        '\t\treturn -EIO;\n' + flight + '\n'
        '\tif (res.a0 || mtk_ccci_topckgen_md_clk(ccci, false))\n'
        '\t\treturn -EIO;'))
    return (block[:pos] +
            '\tif (ret < 0 || !test_off_complete(ccci))\n'
            '\t\treturn -EIO;' + block[end:])


def notifications() -> str:
    """Run the same passive notifier and PM guard in the test kernel."""
    here = Path(__file__).resolve().parent
    window = (here.parent / 'tools/ccci_window.c').read_text()
    start = window.index('static atomic_t tinux_md_event')
    end = window.index('/* One platform MD,', start)
    fragment = window[start:end]
    fixture = (here / 'ccci_notify.h').read_text()
    marker = '/* TINUX_PASSIVE_GATE */'
    if fixture.count(marker) != 1:
        raise ValueError('expected a single passive guard insertion point')
    return fixture.replace(marker, fragment)


def verified(root: Path) -> dict[Path, str]:
    """Verify the callback bodies and the three headers of the domain table."""
    files = {}
    for name, digest in PINS.items():
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'missing regular source for {name}')
        data = path.read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f'unrecognized source for {name}')
        files[name] = data.decode()
    return files


def fields() -> str:
    return Path(__file__).with_name('ccci_fields.h').read_text()


def source(root: Path, checked: bool = False) -> str:
    files = verified(root)
    code = files[DRIVER]

    def section(start: str, stop: str) -> str:
        pos = code.index(start)
        return code[pos:code.index(stop, pos)]

    fsm = files[FSM]
    pos = fsm.index('static int mtk_ccci_md_pwr_ack(')
    ack = fsm[pos:fsm.index('\n}', pos) + 2]
    blocks = []
    for token in ('SPM_MD_PWR_CON', 'SPM_MD_PWR_ACK',
                  'TOPCKGEN_MD1_CLK_MOD', 'TOPCKGEN_MD1_CLK_MASK'):
        line, = [s for s in fsm.splitlines()
                 if s.split()[:2] == ['#define', token]]
        blocks.append(line)
    blocks.append(ack)
    for token in ('PWR_ON_BIT', 'PWR_RST_B_BIT', 'MTK_POLL_DELAY_US',
                  'MTK_POLL_TIMEOUT'):
        line, = [s for s in code.splitlines()
                 if s.split()[:2] == ['#define', token]]
        blocks.append(line)
    first = code.index('static struct regmap *scpsys_bus_protect_get_regmap(')
    last = code.index('static int scpsys_bus_protect_disable(')
    end = code.index('\n}', last) + 2
    blocks.extend([
        section('static bool scpsys_domain_is_on(', 'static bool scpsys_hwv_'),
        code[first:end],
        section('static int scpsys_modem_pwrseq_on(', '/* MT6878 DISP:'),
        section('static int scpsys_power_on_internal(', '\n}\n\n') + '\n}',
        section('static int scpsys_power_off_internal(',
                'static bool scpsys_domain_data_is_on('),
    ])
    template = Path(__file__).with_suffix('.c').read_text()
    proof = '/* TINUX_MD_FIELDS */'
    if template.count(proof) != 1:
        raise ValueError('expected a single MD readback insertion')
    template = template.replace(proof, fields())
    marker = '/* TINUX_PROVIDER */'
    if template.count(marker) != 1:
        raise ValueError('expected a single provider insertion point')
    clock = '/* TINUX_CCCI_CLOCK */'
    pos = fsm.index('static int mtk_ccci_topckgen_md_clk(')
    helper = fsm[pos:fsm.index('\n}', pos) + 2]
    call = 'regmap_update_bits(ccci->topckgen,'
    if template.count(clock) != 1 or helper.count(call) != 1:
        raise ValueError('expected one modem clock update')
    template = template.replace(clock, helper.replace(
        call, 'test_clock_update(ccci,'))
    stop = '/* TINUX_CCCI_STOP */'
    if template.count(stop) != 1:
        raise ValueError('expected a single shutdown insertion point')
    template = template.replace(stop, shutdown(fsm, checked))
    notify = '/* TINUX_NOTIFICATIONS */'
    if template.count(notify) != 1:
        raise ValueError('expected a single notification insertion point')
    template = template.replace(notify, notifications() if checked else '')
    callbacks = '\n'.join(blocks)
    if checked:
        callbacks = checked_provider(callbacks)
    return template.replace(marker, f'#define CHECK_ISO {int(checked)}\n'
                            + callbacks)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('kernel', type=Path)
    cli.add_argument('--checked-isolation', action='store_true')
    args = cli.parse_args()
    sys.stdout.write(source(args.kernel, args.checked_isolation))
