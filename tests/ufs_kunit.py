"""Print a diskless test translation unit from pinned, local kernel sources."""

import argparse
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'tools'))
from titan2_md_lab import HEADER, HOST, PINS, record_gated_clock  # noqa: E402

CORE = 'drivers/ufs/core/ufshcd.c'
PIN = '2f610a861ecd220dc6a3bc7744c031adcb71b77c3a8d66e7d4d43bcbcc6c7e47'


def pinned(path: Path, digest: str, label: str) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'expected the pinned {label}')
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f'unrecognized {label}')
    return raw.decode()


def clock_source(root: Path) -> tuple[str, str]:
    header = pinned(root / HEADER, PINS[HEADER], 'UFS host header')
    host = pinned(root / HOST, PINS[HOST], 'UFS host driver')
    registers = []
    for name in ('REG_UFS_REFCLK_CTRL', 'REFCLK_REQUEST', 'REFCLK_RELEASE',
                 'REFCLK_ACK', 'REFCLK_REQ_TIMEOUT_US'):
        line, = [s for s in header.splitlines()
                 if s.split()[:2] == ['#define', name]]
        registers.append(line)
    begin = host.index('static int ufs_mtk_setup_ref_clk(')
    end = host.index('static void ufs_mtk_setup_ref_clk_wait_us(', begin)
    return '\n'.join(registers), host[begin:end]


def observe_resume(block: str) -> str:
    """Observe release points without reimplementing UFS queue ordering."""
    start = block.index('void ufshcd_resume_command_processing(')
    end = block.index('\n}', start)
    body = block[start:end]
    targets = (
        ('up_write(&hba->clk_scaling_lock);', 'SCALE_UNLOCKED'),
        ('blk_mq_unquiesce_tagset(&hba->host->tag_set);', 'QUEUES_RESUMED'),
        ('mutex_unlock(&hba->host->scan_mutex);', 'SCAN_UNLOCKED'),
    )
    for call, stage in targets:
        if body.count(call) != 1:
            raise ValueError('unexpected UFS release helper')
        body = body.replace(call, call + f'\n\trelease_step(hba, {stage});')
    return block[:start] + body + block[end:]


def source(root: Path) -> str:
    core = pinned(root / CORE, PIN, 'UFS core')
    registers, clock = clock_source(root)
    begin = core.index('static u32 ufshcd_pending_cmds(')
    end = core.index('/**\n * ufshcd_scale_gear -', begin)
    host = (HERE.parent / 'tools/ufs_window.c').read_text()
    guard = host[host.index('static bool tinux_idle('):
                 host.rindex('int tinux_ufs_idle_window(')]
    unit = (HERE / 'ufs_workqueue.c').read_text()
    sections = [('GUARD', guard), ('DRAIN', observe_resume(core[begin:end])),
                ('REGS', registers), ('CLOCK', clock),
                ('LAB_CLOCK', record_gated_clock(clock))]
    for tag, body in sections:
        marker = f'/* TINUX_{tag} */'
        if unit.count(marker) != 1 or not body.strip():
            raise ValueError('missing or duplicate KUnit section')
        unit = unit.replace(marker, body)
    return unit


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('kernel', type=Path)
    sys.stdout.write(source(cli.parse_args().kernel))
