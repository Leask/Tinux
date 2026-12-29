"""Boot the USB rescue receiver with disposable UFS storage on Apple Silicon."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from boot_ram import ROOT_SIZE, check_file, extend, qemu  # noqa: E402
from menu_lab import UFS_FLAGS  # noqa: E402
from test_ufs import fragments, save  # noqa: E402
from ufs_inventory import SECTOR, require  # noqa: E402
from ufs_qemu import EVENTS, trace_check  # noqa: E402
from ufs_receiver import build, options  # noqa: E402
from usb_wire import transfer  # noqa: E402

OFFSET = 512
SIZE = 256 << 20
RESULTS = {
    'absent': 'ABSENT', 'geometry': 'LAYOUT_MISMATCH',
    'label': 'LAYOUT_MISMATCH', 'bad-super': 'NO_BTRFS_ID',
    'inventory': 'INVENTORY_OK', 'blank': 'NO_BTRFS_ID',
    'damaged': 'UNREADABLE', 'root-missing': 'ROOT_MISSING',
    'swap-missing': 'SWAP_MISSING', 'healthy': 'LAYOUT_OK',
}
FAULTS = {'corrupt': 'wire', 'bad-ack': 'ack'}
FORMATTED = {'healthy', 'damaged', 'root-missing', 'swap-missing',
             'bad-super'}


def sample(offset: int = OFFSET, size: int = SIZE) -> dict:
    """Grow synthetic GPT entry 75 and move the two entries after it."""
    last = offset + size // SECTOR + 511
    parts = fragments()
    struct.pack_into('<I', parts['protective-mbr'][1], 458, last)
    for side, here, other, entries in (
            ('primary', 1, last, 2), ('secondary', last, 1, last - 7)):
        header = parts[side + '-header'][1]
        table = parts[side + '-table'][1]
        struct.pack_into('<QQ', header, 24, here, other)
        struct.pack_into('<Q', header, 48, last - 8)
        struct.pack_into('<Q', header, 72, entries)
        struct.pack_into('<QQQ72s', table, 74 * 128 + 32, offset,
                         offset + size // SECTOR - 1, 0,
                         'userdata'.encode('utf-16le'))
        for i, start in enumerate((last - 20, last - 16), 75):
            struct.pack_into('<QQ', table, i * 128 + 32, start, start + 1)
        parts[side + '-header'] = (here, header)
        parts[side + '-table'] = (entries, table)
    return parts


def fixture(args: argparse.Namespace, out: Path) -> Path:
    """Format a new file in a separate VM, never in the rescue guest."""
    root = args.rootfs.resolve(strict=True)
    require(',' not in str(root) and ROOT not in root.parents and
            root.is_file() and root.stat().st_size == ROOT_SIZE, 'root image')
    check_file(root, args.root_sha256)
    raw = out / 'fixture.raw'
    with raw.open('xb') as disk:
        disk.truncate(SIZE)
    image = out / 'setup.img'
    extend(args.initrd, image, {
        'tinux-init': Path(__file__).with_name('rescue_fixture.sh').read_bytes(),
        'scenario': (args.case + '\n').encode(),
    })
    cmd = qemu(args.kernel, image, None,
               'console=ttyAMA0 rdinit=/tinux-init panic=1')
    cmd.extend([
        '-drive', f'if=none,id=base,format=raw,readonly=on,file={root}',
        '-device', 'virtio-blk-pci,drive=base',
        '-drive', f'if=none,id=fake,format=raw,file={raw}',
        '-device', 'virtio-blk-pci,drive=fake,serial=TINUX_FIXTURE',
    ])
    setup = out / 'setup.log'
    with setup.open('xb') as log:
        subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL,
                       stdout=log, stderr=subprocess.STDOUT, timeout=40)
    report = setup.read_bytes()
    require(b'TINUX_FIXTURE_OK' in report.splitlines() and
            b'Kernel panic' not in report and b'Power down' in report,
            'fixture failed')
    if args.case == 'damaged':
        # Keep the primary superblock, remove all the referenced trees.
        with raw.open('r+b') as disk:
            disk.truncate(1 << 20)
            disk.truncate(SIZE)
    elif args.case == 'bad-super':
        # Keep Btrfs magic but invalidate both superblock checksums.
        with raw.open('r+b') as disk:
            for offset in (64 << 10, 64 << 20):
                disk.seek(offset)
                disk.write(bytes(32))
    return raw


def digest(path: Path) -> bytes:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def attach(args: argparse.Namespace, out: Path, parts: dict,
           cmd: list[str]) -> dict[Path, bytes]:
    if args.case == 'absent':
        return {}
    if args.case in ('geometry', 'label'):
        for side in ('primary', 'secondary'):
            table = parts[side + '-table'][1]
            if args.case == 'geometry':
                struct.pack_into('<Q', table, 40, 10)
            else:
                struct.pack_into('<72s', table, 74 * 128 + 56,
                                 'other'.encode('utf-16le'))
        changed = out / 'changed'
        changed.mkdir()
        save(changed, parts)
    fixture_path = fixture(args, out) if args.case in FORMATTED else None
    cmd.extend(['-device', 'ufs,id=ufs0,serial=TINUX,mcq=off'])
    before = {}
    for n in range(3):
        path = out / f'disk{n}.raw'
        with path.open('xb') as stream:
            if n < 2:
                stream.truncate(4 << 20)
            else:
                for lba, data in parts.values():
                    stream.seek(lba * SECTOR)
                    stream.write(data)
                if fixture_path:
                    stream.seek(OFFSET * SECTOR)
                    with fixture_path.open('rb') as src:
                        shutil.copyfileobj(src, stream)
        before[path] = digest(path)
        cmd.extend(['-drive', f'if=none,format=raw,file={path},id=lu{n}',
                    '-device', f'ufs-lu,drive=lu{n},bus=ufs0,lun={n}'])
    for event in EVENTS:
        cmd.extend(['-trace', 'enable=' + event])
    return before

def evidence(log: bytes, case: str) -> None:
    sealed = b'TINUX_RESCUE_SEALED'
    expected = [b'TINUX_CONFIG_OK', sealed, sealed, b'TINUX_RECEIVING',
                b'TINUX_USB_BIND', b'TINUX_USB_WAIT']
    if case != 'corrupt':
        expected.extend([b'TINUX_USB_WIRE_OK', b'TINUX_RECEIVED',
                         b'TINUX_HASH_OK'])
    if case in FAULTS:
        expected.append(b'TINUX_REJECT ' + FAULTS[case].encode())
        if case == 'corrupt':
            require(b'Wire digest mismatch' in log, 'no checksum failure')
    else:
        expected.extend([
            b'TINUX_USB_UNBOUND', sealed, sealed, b'TINUX_DETACHED',
            sealed, b'TINUX_HANDOFF', sealed, b'TINUX_RESCUE_RAM_READY',
            sealed, b'TINUX_RESCUE_RESULT ' + RESULTS[case].encode(),
        ])
    markers = [s for s in log.splitlines() if s.startswith(b'TINUX_')]
    require(markers == expected and b'Kernel panic' not in log and
            log.rfind(b'Power down') > log.rfind(expected[-1]),
            'missing, unexpected or reordered rescue evidence')


def run(args: argparse.Namespace) -> None:
    check_file(args.kernel, args.kernel_sha256)
    out = args.out.resolve()
    require(ROOT not in (out, *out.parents) and ',' not in str(out),
            'use an external work directory')
    out.mkdir(mode=0o700)
    parts = sample()
    save(out, parts)
    args.backup = out
    args.out = out / 'guest'
    policy = 'inventory' if args.case == 'inventory' else 'inspect'
    build(args, virtual=True, rescue=policy)
    log = out / 'serial.log'
    trace = out / 'trace.log'
    tx, rx = socket.socketpair()
    with tx, rx, trace.open('xb') as events, log.open('xb') as console:
        tx.setblocking(False)
        cmd = qemu(args.kernel, args.out / 'receiver.img',
                   f'socket,id=stream,fd={rx.fileno()}',
                   'console=ttyAMA0 rdinit=/tinux-init panic=1 '
                   'tinux.ufs=pci tinux.rescue=1' + UFS_FLAGS)
        before = attach(args, out, parts, cmd)
        data = args.wire.read_bytes()
        require(hashlib.sha256(data).hexdigest() == args.wire_sha256,
                'payload changed')
        with subprocess.Popen(cmd, pass_fds=(rx.fileno(),),
                              stdin=subprocess.DEVNULL, stdout=console,
                              stderr=events) as vm:
            rx.close()
            try:
                fault = args.case if args.case in FAULTS else 'ok'
                transfer(tx.fileno(), data, args.root_sha256, fault)
                require(vm.wait(timeout=80) == 0, 'VM failure')
            finally:
                if vm.poll() is None:
                    vm.kill()
    for path, original in before.items():
        require(digest(path) == original, 'synthetic disk changed')
    if before:
        report = trace.read_text()
        count, changes = trace_check(report, 'writable')
        # No other LUN spans this far. Detect probing even without a mount.
        reads = [int(line.split()[6]) for line in report.splitlines()
                 if line.startswith('blk_co_preadv ')]
        probed = any((4 << 20) <= pos < OFFSET * SECTOR + SIZE
                     for pos in reads)
        require(probed == (args.case in FORMATTED or args.case == 'blank'),
                'unexpected userdata read pattern')
        print(f'scsi={count} management={changes} unchanged')
    evidence(log.read_bytes(), args.case)
    print('PASS', args.case, RESULTS.get(args.case, 'rejected'))


if __name__ == '__main__':
    os.umask(0o077)
    cli = options()
    cli.add_argument('--kernel', required=True, type=Path)
    cli.add_argument('--kernel-sha256', required=True)
    cli.add_argument('--rootfs', required=True, type=Path)
    cli.add_argument('--case', choices=[*RESULTS, *FAULTS], required=True)
    run(cli.parse_args())
