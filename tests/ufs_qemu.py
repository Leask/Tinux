"""Run a synthetic three-LUN UFS experiment on QEMU virt, Apple Silicon."""

import argparse
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from boot_ram import extend, qemu  # noqa: E402
from scsi_topology import Incomplete, observe  # noqa: E402
from test_ufs import fragments, save  # noqa: E402
from ufs_inventory import Inputs, Layout, baseline, require  # noqa: E402

EVENTS = ('ufs_exec_scsi_cmd', 'ufs_exec_query_cmd', 'blk_co_preadv',
          'blk_co_pwritev', 'bdrv_co_pwrite_zeroes')
# TEST UNIT READY, INQUIRY, START STOP, READ(10), MODE SENSE(10),
# SERVICE ACTION IN(16), REPORT LUNS. QEMU only traces the primary opcode.
SCSI = {0x00, 0x12, 0x1b, 0x28, 0x5a, 0x9e, 0xa0}
INIT = b"""#!/bin/sh
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
trap 'poweroff -f' 0
mkdir -p /dev /proc /sys
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys
sleep 3
/bin/sh /snapshot pci
sleep 1
/bin/sh /snapshot pci
echo TINUX_QEMU_END
"""


def trace_check(trace: str, case: str, *,
                missing: bool = False) -> tuple[int, int]:
    """Reject unexpected media operations. Count management changes apart."""
    expected = {0, 2} if missing or case == 'missing' else {0, 1, 2}
    reads = set()
    commands = 0
    changes = 0
    for line in trace.splitlines():
        if line.startswith('blk_co_preadv '):
            continue
        query = re.fullmatch(
            r'ufs_exec_query_cmd slot \d+, opcode (0x[0-9a-f]+)', line)
        if query:
            code = int(query[1], 16)
            require(code in (1, 3, 4, 5, 6, 7), 'unexpected UFS query')
            changes += code in (4, 6, 7)
            continue
        scsi = re.fullmatch(
            r'ufs_exec_scsi_cmd slot \d+, lun (0x[0-9a-f]+), '
            r'opcode (0x[0-9a-f]+)', line)
        require(scsi is not None, 'unrecognized trace or media write')
        lun, code = (int(x, 16) for x in scsi.groups())
        require(lun in expected | {0xb0, 0xc4, 0xd0}, 'unexpected LUN')
        # SYNCHRONIZE CACHE is expected only in the writable control.
        require(code in SCSI or (case == 'writable' and code == 0x35),
                'unexpected SCSI opcode')
        if code == 0x28:
            reads.add(lun)
        commands += 1
    require(reads == expected and changes > 0, 'incomplete trace')
    return commands, changes


def check_guest(log: bytes, disk: Layout, case: str) -> str:
    """Classify two steady guest observations after poweroff."""
    lines = log.replace(b'\r\n', b'\n')
    start = b'NODE qemu-pci\n'
    end = b'TINUX_SCSI_END\n'
    require(b'Kernel panic' not in lines and lines.count(start) == 2 and
            lines.count(end) == 2 and lines.count(b'TINUX_QEMU_END\n') == 1,
            'incomplete guest')
    _, first, second = lines.split(start)
    snapshot, tail = second.split(end)
    require(first == snapshot + end and tail.startswith(b'TINUX_QEMU_END\n')
            and b'reboot: Power down' in tail, 'unstable guest')
    data = start + first
    try:
        result = observe(data, disk, pci=True)
    except Incomplete as error:
        require(case == 'missing' and error.units == error.disks == {1},
                'unexpected missing LUN')
        return 'reject-missing'
    total = result.disks + result.partitions
    if result.ro_nodes != total:
        require(case == 'writable' and result.ro_nodes == 0,
                'unexpected writable node')
        return 'reject-writable'
    require(case == 'readonly', 'negative control failed')
    return 'readonly-observed'


def run(kernel: Path, initrd: Path, output: Path, case: str) -> None:
    """Create our own small raw images. No caller-supplied disk paths."""
    for path in (kernel, initrd, output):
        require(path.is_absolute() and ROOT not in path.resolve().parents and
                ',' not in str(path), 'use private absolute paths')
    require(kernel.is_file() and initrd.is_file(), 'need kernel and initrd')
    output.mkdir(mode=0o700)
    parts = fragments()
    save(output, parts)
    disk = baseline(output, Inputs())
    image = bytearray(disk.blocks * 4096)
    for lba, part in parts.values():
        image[lba * 4096:lba * 4096 + len(part)] = part

    guest = output / 'initrd'
    extend(initrd, guest, {
        'probe': INIT,
        'snapshot': (ROOT / 'tools/scsi_snapshot.sh').read_bytes(),
    })
    cmd = qemu(kernel, guest, None,
               'console=ttyAMA0 rdinit=/probe panic=1 loglevel=5')
    cmd.extend(['-device', 'ufs,id=ufs0,serial=TINUX,mcq=off'])
    digests = {}
    flag = 'off' if case == 'writable' else 'on'
    for n in (0, 1, 2):
        if case == 'missing' and n == 1:
            continue
        path = output / f'lu{n}.raw'
        data = image if n == 2 else bytes(4 * 1024 * 1024)
        with path.open('xb') as raw:
            raw.write(data)
        digests[path] = hashlib.sha256(data).digest()
        cmd.extend(['-drive', f'if=none,format=raw,readonly={flag},'
                    f'file={path},id=lu{n}',
                    '-device', f'ufs-lu,drive=lu{n},bus=ufs0,lun={n}'])
    for event in EVENTS:
        cmd.extend(['-trace', 'enable=' + event])
    log = output / 'serial.log'
    trace = output / 'trace.log'
    with log.open('xb') as console, trace.open('xb') as events:
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=console,
                       stderr=events, check=True, timeout=40)
    for path, expected in digests.items():
        require(hashlib.sha256(path.read_bytes()).digest() == expected,
                'synthetic disk changed')
    outcome = check_guest(log.read_bytes(), disk, case)
    commands, changes = trace_check(trace.read_text(), case)
    print(f'TINUX_QEMU_UFS {outcome} scsi={commands} '
          f'management_requests={changes} images=unchanged')


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel', type=Path)
    parser.add_argument('initrd', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--case', required=True,
                        choices=['readonly', 'writable', 'missing'])
    args = parser.parse_args()
    run(args.kernel, args.initrd, args.output, args.case)
