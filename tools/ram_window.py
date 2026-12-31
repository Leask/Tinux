"""Opt-in RAM-only UFS and LK modem comparison. Never a Debian boot flag."""

from pathlib import Path
import subprocess

from boot_ram import check_file
from crypt_menu import INSTALL_ONLY
from titan2_ccci import MODEM, PROBE_TREE
from ufs_inventory import require

TOOLS = Path(__file__).resolve().parent
MARKER = 'tinux,ram-window'
KERNEL = '0bee48243909dbd70038c32850ae6b753e4651810395b43d152a727df879f6de'
TREES = {
    'guard': '9d0a12e70ec057a27c79da6945f665dd6fbf4e2ff3371d7916d7abc4df89acd6',
    'off': '40e8fe60382b5e0adaec3efd77d8ca0a546348731f05e7cc2f781835a601858b',
}


def program(mode: str, retention: bytes) -> bytes:
    require(mode in TREES, 'unknown RAM profile')
    anchor = b'step=ufs-readback\n'
    require(retention.count(anchor) == 1, 'unexpected idle/readback order')
    idle, readback = retention.split(anchor)
    template = (TOOLS / 'ram_window.sh').read_bytes()
    report = (TOOLS / 'titan2_lpm.sh').read_bytes()
    require(template.count(b'@LPM@') == 1, 'missing sleep report')
    return (template.replace(b'@MODE@', mode.encode())
            .replace(b'@RESULT@', b'lk' if mode == 'guard' else b'off')
            .replace(b'@LPM@', report.rstrip())
            .replace(b'@IDLE@', idle.rstrip())
            .replace(b'@READBACK@', anchor + readback.rstrip()))


def add_entry(menu: bytes, mode: str) -> bytes:
    from titan2_gpu import installed_menu

    require(mode in TREES and menu == installed_menu(), 'RAM menu base')
    title = 'RAM UFS guard' if mode == 'guard' else 'RAM MD power off'
    # The installed loader permits automatic selection on two entries only.
    # Leave Debian highlighted. Never dispatch a lab on a timer.
    return menu.replace(b'TIMEOUT 30\n', b'TIMEOUT 0\n') + (
        f'LABEL ram\n  MENU LABEL {title}\n'
        '  LINUX /debian/Image.gz\n  FDT /debian/ram.dtb\n'
        '  INITRD /linux/initramfs\n'
        '  APPEND console=tty0 tinux.ufs=board panic=5 rdinit=/tinux-ram-test '
        'noresume tinux.stage=ram loglevel=4\n'
    ).encode('ascii')


def make_tree(base: Path, output: Path, mode: str) -> None:
    # The shutdown outcome is unknown. Retain the image identity for
    # offline inspection, but never reproduce that board configuration.
    require(mode == 'guard', 'only the UFS guard is qualified for packaging')
    check_file(base, PROBE_TREE)
    with output.open('xb') as stream:
        stream.write(base.read_bytes())
    subprocess.run(['fdtput', '-t', 's', output, MODEM, MARKER, mode],
                   check=True)
    check_file(output, TREES[mode])
    check_file(base, PROBE_TREE)


def prepare(files: dict[str, bytes], base: Path, mode: str) -> Path:
    require(not files.keys() & (INSTALL_ONLY | {
        'tinux-virtual', 'tinux-check', 'tinux-ram-test',
    }), 'expected installed board')
    retention = (TOOLS / 'ufs_retention.sh').read_bytes()
    require(files.get('tinux-retention') == retention, 'expected idle guard')
    script = program(mode, retention)
    output = base.with_name('ram.dtb')
    make_tree(base, output, mode)
    files['tinux-ram-test'] = script
    return output
