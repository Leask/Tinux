"""Replay the installed boot menu with a simulated clock and button edges.

Supply a clean pinned titan2-boot checkout. Build the C parser and real
selection loop only in a temporary directory. No board, keys or USB access.
"""

import argparse
from hashlib import sha256
from itertools import groupby
from pathlib import Path
import subprocess
import sys
import tempfile

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / 'tools'))
from crypt_menu import menu  # noqa: E402
from menu_policy import display, installed  # noqa: E402
from titan2_md_menu import config as md_config  # noqa: E402
from ram_window import add_entry  # noqa: E402
from titan2_gpu import display_menu, installed_menu  # noqa: E402

INPUTS = {
    'conf.c': '65deba6b591913094ceb2e3b85314e7d1b283d0a7d267bdd81c644080e00de25',
    'conf.h': '280a8b4f6cadaa8fae6b174db4bc506718a0a7648ac084e74d4c6f295429b0aa',
    'io.h': 'f0e68379af669168c4b99f055e5725ac10c3bfa44233f1b1a9e66eb309024b9f',
}


def compile_loop(src: Path, dest: Path, native: bool) -> Path:
    for name, digest in INPUTS.items():
        data = (src / name).read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError('unverified loader input ' + name)
        (dest / name).write_bytes(data)
    variant = display if native else installed
    code = variant((src / 'main.c').read_bytes()).decode()
    text = code[code.index('static void countdown_text'):
                code.index('static void memory_setup')]
    loop = code[code.index('for (i = 0; i < conf.n; i++) {',
                           code.index('void bl_main')):]
    loop = loop.replace('mode = lk_fdt ? lk_boot_mode(lk_fdt) : -1;', '')
    shim = (TESTS / 'countdown.c.in').read_text()
    (dest / 'loop.c').write_text(shim.replace('/* CLOCK_TEXT */', text) + loop)
    subprocess.run(['cc', '-std=c11', '-Werror', 'loop.c', 'conf.c',
                    '-o', 'test-menu'], check=True, cwd=dest, timeout=30)
    return dest / 'test-menu'


def replay(program: Path, native: bool) -> None:
    normal = display_menu() if native else installed_menu()
    name = 'Debian 13 (DRM)' if native else 'Debian 13'
    automatic = f'RUN {name} 3000000'
    cases = [(mode, 'none', normal, automatic if mode in (0, 3) else 'WAIT')
             for mode in (0, 3, 2, 8, 9, 255, -1)]
    for key, expected in (
        ('power-held', 'WAIT'), ('volume-late', 'WAIT'),
        ('deadline', 'WAIT'), ('up', 'WAIT'),
        ('rescue', 'RUN USB Rescue 4100000'),
        ('fallback', 'RUN USB Rescue 4100000'),
        ('confirm-twice', f'RUN {name} 4000000'),
        ('back', f'RUN {name} 4200000'),
    ):
        cases.append((0, key, normal, expected))
    for changed in (
        menu(False, True),
        normal.replace(b'TIMEOUT 30', b'TIMEOUT 0'),
        normal.replace(b'TIMEOUT 30', b'TIMEOUT 200'),
        normal.replace(b'DEFAULT debian', b'DEFAULT rescue'),
        normal.replace(b'Debian 13', b'ERASE userdata and install'),
    ):
        cases.append((0, 'none', changed, 'WAIT'))

    if native:
        cases.append((0, 'simple', normal, 'RUN Debian 13 (simpledrm) 4100000'))
        for changed in (
            installed_menu(),
            normal.replace(b'LABEL simple', b'LABEL android'),
            normal.replace(b'/debian/simple.dtb', b'/debian/gauge.dtb'),
            normal.replace(b'/linux/board.dtb', b'/debian/gauge.dtb'),
            normal.replace(b'/debian/Image.gz', b'/rescue/Image.gz', 1),
            normal.replace(b'stage=disk', b'stage=install', 1),
        ):
            cases.append((0, 'none', changed, 'WAIT'))

    if not native:
        ufs = md_config(normal, ufs_idle=True)
        cases += [(0, 'none', ufs, 'WAIT'),
                  (0, 'confirm-twice', ufs, 'RUN USB Rescue 500000'),
                  (0, 'rescue', ufs, 'RUN RAM UFS idle 4100000')]
        system = md_config(normal, ufs_suspend=True)
        cases += [(0, 'none', system, 'WAIT'),
                  (0, 'confirm-twice', system, 'RUN USB Rescue 500000'),
                  (0, 'rescue', system, 'RUN RAM UFS suspend 4100000')]
        platform = md_config(normal, ufs_platform=True)
        cases += [(0, 'none', platform, 'WAIT'),
                  (0, 'confirm-twice', platform, 'RUN USB Rescue 500000'),
                  (0, 'rescue', platform, 'RUN RAM UFS platform 4100000')]
        serial = md_config(normal, ufs_serial=True)
        cases += [(0, 'none', serial, 'WAIT'),
                  (0, 'confirm-twice', serial, 'RUN USB Rescue 500000'),
                  (0, 'rescue', serial, 'RUN RAM UFS serial 4100000')]
        handoff = md_config(normal, ufs_handoff=True)
        cases += [(0, 'none', handoff, 'WAIT'),
                  (0, 'confirm-twice', handoff, 'RUN USB Rescue 500000'),
                  (0, 'rescue', handoff, 'RUN RAM UFS handoff 4100000')]
        gpu = md_config(normal, ufs_gpu=True)
        cases += [(0, 'none', gpu, 'WAIT'),
                  (0, 'confirm-twice', gpu, 'RUN USB Rescue 500000'),
                  (0, 'rescue', gpu, 'RUN RAM UFS gpu 4100000')]
        md_gpu = md_config(normal, ready_gpu=True)
        cases += [(0, 'none', md_gpu, 'WAIT'),
                  (0, 'confirm-twice', md_gpu, 'RUN USB Rescue 500000'),
                  (0, 'rescue', md_gpu, 'RUN RAM MD gpu 4100000')]
        timing = md_config(normal, ready_gpu=True, timing=True)
        cases += [(0, 'none', timing, 'WAIT'),
                  (0, 'confirm-twice', timing, 'RUN USB Rescue 500000'),
                  (0, 'rescue', timing, 'RUN RAM MD timing 4100000')]
        ready = md_config(normal)
        for mode in (0, 3, 2, 8, 9, 255, -1):
            cases.append((mode, 'none', ready, 'WAIT'))
        cases += [(0, 'confirm-twice', ready, 'RUN USB Rescue 500000'),
                  (0, 'rescue', ready, 'RUN RAM MD ready 4100000')]
        for variant, title in (('guard', 'RAM UFS guard'),
                               ('attach', 'RAM MD attach'),
                               ('off', 'RAM MD power off')):
            lab = add_entry(normal, variant)
            for boot_mode in (0, 3, 2):
                cases.append((boot_mode, 'none', lab, 'WAIT'))
            # These input traces select the first, second and third entries.
            for key, entry, tick in (('confirm-twice', name, 500000),
                                     ('rescue', 'USB Rescue', 4100000),
                                     ('simple', title, 4100000)):
                cases.append((0, key, lab, f'RUN {entry} {tick}'))

    for index, (mode, key, content, expected) in enumerate(cases, 1):
        log = subprocess.check_output([program, str(mode), key],
                                      input=content, timeout=3)
        lines = log.decode().splitlines()
        if not lines or lines[-1] != expected:
            raise ValueError(f'case {index} expected {expected}, saw {lines}')
        manual = b'LABEL ram\n' in content or b'LABEL md\n' in content
        pauses = int(key != 'none' and not manual)
        if lines.count('Countdown stopped') != pauses:
            raise ValueError(f'case {index} missed pause')
        if expected == automatic:
            seconds = [s for s, _ in groupby(lines[:-1])]
            if seconds != [f'Booting {name} in {n} s - key pauses'
                           for n in (3, 2, 1)]:
                raise ValueError(f'case {index} wrong countdown')
    print(f'Passed {len(cases)} simulated boot menu cases.')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('checkout', type=Path)
    args = cli.parse_args()
    for native in (False, True):
        with tempfile.TemporaryDirectory() as tmp:
            program = compile_loop(args.checkout / 'src', Path(tmp), native)
            replay(program, native)
