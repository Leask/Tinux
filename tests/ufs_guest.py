"""Test the early UFS lock on writable, disposable PCI disks under QEMU."""

import hashlib
import os
import socket
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from boot_ram import check_file, qemu  # noqa: E402
from menu_lab import UFS_FLAGS  # noqa: E402
from test_ufs import fragments, save  # noqa: E402
from ufs_inventory import require  # noqa: E402
from ufs_qemu import EVENTS, trace_check  # noqa: E402
from ufs_receiver import build, options  # noqa: E402

OK = b'TINUX_UFS_OK disks=3 partitions=77 ro=80'
FAILURES = {
    'missing': b'TINUX_UFS_REJECT missing-disk',
    'geometry': b'TINUX_UFS_REJECT extent',
    'foreign': b'TINUX_UFS_REJECT foreign',
}


def evidence(log: bytes, case: str) -> None:
    require(b'Kernel panic' not in log and b'Power down' in log,
            'guest did not power off')
    if case in FAILURES:
        require(FAILURES[case] in log and b'TINUX_REJECT ufs-lock' in log and
                b'TINUX_RECEIVING' not in log and b'TINUX_HANDOFF' not in log,
                'wrong failure stage')
        return
    require(case == 'ok' and b'REJECT' not in log, 'unexpected rejection')
    expected = [b'TINUX_CONFIG_OK', OK, OK, b'TINUX_RECEIVING',
                b'TINUX_RECEIVED', b'TINUX_HASH_OK', OK, OK,
                b'TINUX_DETACHED', OK, b'TINUX_HANDOFF',
                OK, b'TINUX_UFS_DEBIAN_OK', OK, b'TINUX_UFS_FINAL_OK']
    markers = [line for line in log.splitlines() if line.startswith(b'TINUX_')]
    require(markers == expected, 'incomplete or reordered proof')


def run(args):
    check_file(args.kernel, args.kernel_sha256)
    out = args.out.resolve()
    require(ROOT not in (out, *out.parents) and ',' not in str(out),
            'use an external work directory')
    out.mkdir(mode=0o700)
    parts = fragments()
    save(out, parts)
    args.backup = out
    args.out = out / 'guest'
    build(args, virtual=True)
    if args.case == 'geometry':
        # A CRC-valid GPT with a different first partition.
        for side in ('primary', 'secondary'):
            struct.pack_into('<Q', parts[side + '-table'][1], 40, 10)
        other = out / 'changed'
        other.mkdir()
        save(other, parts)
    image = bytearray(512 * 4096)
    for lba, data in parts.values():
        image[lba * 4096:lba * 4096 + len(data)] = data

    trace = out / 'trace.log'
    log = out / 'serial.log'
    tx, rx = socket.socketpair()
    with tx, rx, trace.open('xb') as events, log.open('xb') as console:
        cmd = qemu(args.kernel, args.out / 'receiver.img',
                   f'socket,id=stream,fd={rx.fileno()}',
                   'console=ttyAMA0 rdinit=/tinux-init panic=1 tinux.ufs=pci'
                   + UFS_FLAGS)
        cmd.extend(['-device', 'ufs,id=ufs0,serial=TINUX,mcq=off'])
        digests = {}
        for n in (0, 1, 2):
            if args.case == 'missing' and n == 1:
                continue
            path = out / f'disk{n}.raw'
            raw = image if n == 2 else bytes(4 << 20)
            with path.open('xb') as stream:
                stream.write(raw)
            digests[path] = hashlib.sha256(raw).digest()
            cmd.extend(['-drive', f'if=none,format=raw,file={path},id=lu{n}',
                        '-device', f'ufs-lu,drive=lu{n},bus=ufs0,lun={n}'])
        if args.case == 'foreign':
            path = out / 'other.raw'
            path.write_bytes(bytes(1 << 20))
            cmd.extend(['-drive', f'if=virtio,format=raw,readonly=on,'
                        f'file={path}'])
        for event in EVENTS:
            cmd.extend(['-trace', 'enable=' + event])
        with subprocess.Popen(cmd, pass_fds=(rx.fileno(),),
                              stdin=subprocess.DEVNULL, stdout=console,
                              stderr=events) as vm:
            rx.close()
            try:
                if args.case == 'ok':
                    tx.settimeout(90)
                    tx.sendall(args.wire.read_bytes())
                require(vm.wait(timeout=80) == 0, 'VM failure')
            finally:
                if vm.poll() is None:
                    vm.kill()
    for path, digest in digests.items():
        require(hashlib.sha256(path.read_bytes()).digest() == digest,
                'synthetic image changed')
    evidence(log.read_bytes(), args.case)
    count, changes = trace_check(trace.read_text(), 'writable',
                                 missing=args.case == 'missing')
    print(f'PASS {args.case} scsi={count} management={changes} unchanged')


if __name__ == '__main__':
    os.umask(0o077)
    cli = options()
    cli.add_argument('--kernel', required=True, type=Path)
    cli.add_argument('--kernel-sha256', required=True)
    cli.add_argument('--case', choices=['ok', *FAILURES], required=True)
    run(cli.parse_args())
