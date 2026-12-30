"""Print a diskless test translation unit from pinned, local kernel sources."""

import argparse
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
CORE = 'drivers/ufs/core/ufshcd.c'
PIN = '2f610a861ecd220dc6a3bc7744c031adcb71b77c3a8d66e7d4d43bcbcc6c7e47'


def source(root: Path) -> str:
    path = root / CORE
    if path.is_symlink() or not path.is_file():
        raise ValueError('expected the pinned UFS core')
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != PIN:
        raise ValueError('unrecognized UFS core')
    core = raw.decode()
    begin = core.index('static u32 ufshcd_pending_cmds(')
    end = core.index('/**\n * ufshcd_scale_gear -', begin)
    host = (HERE.parent / 'tools/ufs_window.c').read_text()
    guard = host[host.index('static bool tinux_idle('):
                 host.rindex('int tinux_ufs_idle_window(')]
    unit = (HERE / 'ufs_workqueue.c').read_text()
    for tag, body in [('GUARD', guard), ('DRAIN', core[begin:end])]:
        marker = f'/* TINUX_{tag} */'
        if unit.count(marker) != 1 or not body.strip():
            raise ValueError('missing or duplicate KUnit section')
        unit = unit.replace(marker, body)
    return unit


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('kernel', type=Path)
    sys.stdout.write(source(cli.parse_args().kernel))
