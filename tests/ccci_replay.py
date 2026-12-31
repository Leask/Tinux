"""Run pinned CCCI code on synthetic buffers. No driver or device access."""

import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'tools')]
from ccci_candidate import candidate  # noqa: E402
from titan2_ccci import REQUIRED  # noqa: E402
from titan2_md_lab import FSM, PINS, replace  # noqa: E402

HASHES = {
    'mtk_ccci_fsm.c': PINS[FSM],
    'mtk_ccci_hif.c':
        '34b59288211bedb2e793978830024e1e7aef256cbe0a6553e9299a97f3ce9c50',
    'mtk_ccci.h':
        'd1dc2b8e51b41aaed9b1e61ac0ee06d190ef830c9e04176ea09eb98b28429d22',
    'mtk_ccci_ring.c':
        '4938f99c53fab334c85ceea561fe8f07d7ea9dded1493e92ca4fcc9fb448d3e8',
    'mtk_ccci_ccb.c':
        '25319718c0e1ae0ea59d494d27ec955b383013cd54bb252ad66177784b7e1dff',
    'mtk_ccci_ccif.c':
        '19cc42f06922eb410ffb27e8b71ba9952c67ff0ffa60e5b28089668747bd6ca1',
}


def verified(root: Path) -> dict[str, str]:
    """Require the unmodified sources before composing any experiment."""
    files = {}
    for name, expected in HASHES.items():
        path = root / Path(FSM).parent / name
        if path.is_symlink() or not path.is_file():
            raise ValueError('expected regular files from a clean kernel tree')
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != expected:
            raise ValueError(f'unrecognized source for {name}')
        files[name] = raw.decode()

    return files


def recovery(root: Path) -> dict[str, str]:
    """Assemble an unregistered test function for offline type checking."""
    files = verified(root)
    field = '\tbool md_domain_held;'
    files['mtk_ccci.h'] = replace(
        files['mtk_ccci.h'], field,
        '\tbool tinux_observe, tinux_clock_unknown;\n' + field)
    # Preserve the ISR latch and leave packets in the rings. The test
    # environment has no cdev users, pending TX or other consumers.
    hook = '\tpending = atomic_xchg(&ccci->ccif_pending, 0);'
    files['mtk_ccci_hif.c'] = replace(
        files['mtk_ccci_hif.c'], hook,
        '\tif (READ_ONCE(ccci->tinux_observe))\n\t\treturn;\n' + hook)
    reset = 'if (ccci->clks_on && ccci->ccism)'
    files['mtk_ccci_ccif.c'] = replace(
        files['mtk_ccci_ccif.c'], reset,
        'if (!ccci->tinux_observe && ccci->clks_on && ccci->ccism)')
    fsm = candidate(files['mtk_ccci_fsm.c'])
    # The observer is terminal even if an operation failed before STARTING.
    first = '\tif (first && mtk_ccci_md_pwr_ack(ccci) != 1)'
    fsm = replace(fsm, first,
                  '\tif (ccci->tinux_observe)\n\t\treturn -EPERM;\n' + first)
    ack = '\t\tif (mtk_ccci_md_pwr_ack(ccci) != 0)'
    fsm = replace(fsm, ack, (
        '\t\tif (!pm_runtime_suspended(ccci->dev) ||\n'
        '\t\t    atomic_read(&ccci->dev->power.usage_count) ||\n'
        '\t\t    mtk_ccci_md_pwr_ack(ccci) != 0)'))
    rx = next(line for line in files['mtk_ccci_ring.c'].splitlines()
              if line.startswith('#define RB_RX_WRITE'))
    files['mtk_ccci_fsm.c'] = '\n'.join([
        fsm, rx.replace('RB_RX_WRITE', 'TINUX_RX_WRITE'),
        (HERE / 'ccci_recovery.c').read_text()])
    return files


def source(root: Path, guarded: bool, recover: bool = False) -> str:
    if recover and not guarded:
        raise ValueError('recovery requires the guarded path')
    files = recovery(root) if recover else verified(root)
    if guarded and not recover:
        files['mtk_ccci_fsm.c'] = candidate(files['mtk_ccci_fsm.c'])

    def section(name: str, start: str, stop: str) -> str:
        text = files['mtk_ccci' + name]
        pos = text.index(start)
        return text[pos:text.index(stop, pos)]

    params = [
        section('.h', 'enum mtk_ccci_smem_id {', '/* reserved memory LK'),
        section('.h', '#define MTK_CCCI_RINGQ_NUM', 'enum mtk_ccci_supply'),
        section('_fsm.c', 'enum {\n\tCCCI_SIP_MD_CLOCK_REQUEST',
                'static const char * const mtk_ccci_supply_names'),
    ]
    functions = [
        section('_ring.c', '#define RB_CTL_MAGIC', 'static void mtk_ccci_ring_copy_from'),
        section('_ccif.c', 'int mtk_ccci_ccif_start(', '/*\n * Both CCIF0 lines'),
        section('_fsm.c', 'static int mtk_ccci_wait_brom(', '/*\n * Is the modem asleep?'),
        section('_fsm.c', 'static int mtk_ccci_power_off(', 'static int mtk_ccci_power_on('),
        section('_fsm.c', 'static void mtk_ccci_ccif_clk_release(',
                'static int mtk_ccci_fsm_stop('),
    ]
    if recover:
        # Stop on any dispatch past the observer branch. Keep the original
        # hif_on check and the actual guard from the private worker.
        worker = section('_hif.c', 'static void mtk_ccci_rx_work(',
                         'static void mtk_ccci_poll_work(')
        gate = worker[worker.index('\tif (!READ_ONCE(ccci->hif_on))'):
                      worker.index('\tpending = atomic_xchg(')]
        fsm = files['mtk_ccci_fsm.c']
        functions.extend([
            section('_ccif.c', 'int mtk_ccci_ccif_irq_start(', '/**'),
            section('_hif.c', 'void mtk_ccci_hif_stop(', '/**'),
            'static void dispatch(struct mtk_ccci *ccci) {\n' +
            gate + '\tabort();\n}',
            fsm[fsm.index('#define TINUX_RX_WRITE'):],
        ])
    harness = (HERE / 'ccci_replay.c').read_text()
    host = (HERE.parent / 'tools/ufs_window.c').read_text()
    guard = host[host.index('static bool tinux_idle('):
                 host.rindex('int tinux_ufs_idle_window(')]
    harness = harness.replace('/* TINUX_HOST_BODY */', guard)
    return harness.replace('/* PINNED_TYPES */', '\n'.join(params)).replace(
        '/* PINNED_CODE */', '\n'.join(functions))


def run(root: Path, guarded: bool, recover: bool = False) -> None:
    program = source(root, guarded, recover)
    with tempfile.TemporaryDirectory() as folder:
        binary = Path(folder) / 'replay'
        subprocess.run([
            'cc', '-I', HERE, f'-DGUARDED={int(guarded)}',
            f'-DRECOVER={int(recover)}', '-std=gnu11',
            '-Wall', '-Wextra', '-Werror',
            '-Wno-unused-parameter', '-fsanitize=undefined,address',
            '-fno-sanitize-recover=all', '-fno-omit-frame-pointer',
            '-x', 'c', '-o', binary, '-',
        ], input=program.encode(), check=True, timeout=45)
        sizes = [str(REQUIRED[key][1]) for key in (19, 20, 14)]
        subprocess.run([binary, *sizes], cwd=folder, check=True, timeout=10)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('kernel', type=Path)
    args = cli.parse_args()
    for guarded in (False, True):
        run(args.kernel, guarded)
    run(args.kernel, True, True)
