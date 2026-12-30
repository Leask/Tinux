"""Opt-in UFS retention for the pinned two-entry MCUPM build."""

from pathlib import Path
import subprocess
import tempfile

from boot_ram import check_file
from crypt_menu import INSTALL_ONLY
from titan2_sspm import MCUPM_TREE
from ufs_inventory import require

TOOLS = Path(__file__).resolve().parent
CONTROLLER = '/soc@0/ufshci@112b0000'
RETENTION = 'mediatek,ufs-rtff-mtcmos'
TREE = '0cb10d0ef0f0c3b8b4d9b0d8c8d4916ab366d2dc4cbc7c7a1d4382e33fe477f6'
ANCHOR = b'\nstep=enable\nenabled=yes\nopen_target\n'
BEFORE_WRITE = b'\n. /tinux-retention\n'


def guarded_init(script: bytes) -> bytes:
    """Insert the read-only exercise after disk identity, before any writes."""
    original = (TOOLS / 'crypt_init.sh').read_bytes()
    require(script == original and script.count(ANCHOR) == 1,
            'unexpected disk entry point')
    return script.replace(ANCHOR, BEFORE_WRITE + ANCHOR)


def enable(path: Path, files: dict[str, bytes]) -> None:
    """Change a single DT property together with its disk-only guard."""
    check_file(path, MCUPM_TREE)
    forbidden = INSTALL_ONLY | {'tinux-virtual', 'tinux-check', 'tinux-retention'}
    require(not forbidden.intersection(files), 'expected an installed disk')
    init = guarded_init(files['tinux-crypt'])
    probe = (TOOLS / 'ufs_retention.sh').read_bytes()
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        candidate = Path(folder) / 'retention.dtb'
        candidate.write_bytes(path.read_bytes())
        subprocess.run(['fdtput', candidate, CONTROLLER, RETENTION], check=True)
        check_file(candidate, TREE)
        candidate.replace(path)
    files['tinux-crypt'] = init
    files['tinux-retention'] = probe
