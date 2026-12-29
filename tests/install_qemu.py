"""Offline USB installation, cold boots and independent recovery on PCI UFS."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from boot_ram import check_file, extend, qemu  # noqa: E402
from install_menu import (  # noqa: E402
    COMMON, DETACH, DISK, RESCUE, menus, replay,
)
from menu_lab import UFS_FLAGS  # noqa: E402
from persistent_qemu import check_path  # noqa: E402
from rescue_qemu import evidence, sample  # noqa: E402
from test_ufs import save  # noqa: E402
from ufs_inventory import SECTOR, require  # noqa: E402
from ufs_qemu import EVENTS, trace_check  # noqa: E402
from ufs_receiver import build, options  # noqa: E402
from usb_wire import transfer  # noqa: E402

START = 8 << 20
SIZE = 12 << 30
END = START + SIZE
TOTAL = END + (2 << 20)
WRITERS = {'install', 'first', 'second', 'detach', 'interrupted'}
PACKED = {'first', 'second', 'missing', 'rescue'}
OFFLINE = {'first', 'second', 'missing', 'detach'}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def region(path: Path, offset: int, size: int) -> str:
    with path.open('rb') as src:
        src.seek(offset)
        data = src.read(size)
        require(len(data) == size, 'short disk read')
        return sha(data)


def protected(disks: list[Path]) -> list[str]:
    """Cover both small LUNs and every byte around userdata on LUN 2."""
    return [region(p, 0, 4 << 20) for p in disks[:2]] + [
        region(disks[2], 0, START), region(disks[2], END, TOTAL - END),
    ]


def writes(trace: str, expected: bool) -> int:
    """Check write LBAs independently of in-guest read-only assertions."""
    control = []
    commands = total = 0
    for line in trace.splitlines():
        command = re.fullmatch(
            r'ufs_exec_scsi_cmd slot \d+, lun (0x[0-9a-f]+), '
            r'opcode (0x[0-9a-f]+)', line)
        if command and int(command[2], 16) in (0x2a, 0x8a):
            require(expected and int(command[1], 16) == 2, 'wrong write LUN')
            commands += 1
        elif line.startswith('blk_co_pwritev '):
            io = re.search(r' offset (\d+) bytes (\d+) flags ', line)
            require(io is not None, 'unexpected write trace')
            start, length = map(int, io.groups())
            require(expected and START <= start and length > 0 and
                    start + length <= END, 'out-of-range write')
            total += length
        else:
            control.append(line)
    # The inventory checker also rejects discard, write-zeroes, unknown
    # commands and unrecognized trace lines.
    trace_check('\n'.join(control), 'writable')
    require(bool(commands) == expected and bool(total) == expected,
            'incomplete write trace')
    return total


def fixtures(out: Path) -> tuple[list[Path], bytes]:
    if any(out.iterdir()):
        raise FileExistsError('Expected an empty fixture directory')
    parts = sample(START // SECTOR, SIZE)
    save(out, parts)
    disks = [out / f'lu{i}.raw' for i in range(3)]
    for path in disks[:2]:
        with path.open('xb') as disk:
            disk.write(secrets.token_bytes(4 << 20))
    ticket = secrets.token_bytes(SECTOR)
    with disks[2].open('xb') as disk:
        disk.truncate(TOTAL)
        for lba, data in parts.values():
            disk.seek(lba * SECTOR)
            disk.write(data)
        disk.seek(START)
        disk.write(ticket)
    first = region(disks[2], 0, 8 * SECTOR)
    last = region(disks[2], TOTAL - 8 * SECTOR, 8 * SECTOR)
    plan = f'75 {uuid.uuid4()} {first} {last} {sha(ticket)}\n'.encode()
    return disks, plan


def images(args: argparse.Namespace, out: Path, plan: bytes) -> None:
    """Separate initrds. Only the installer includes a formatter script."""
    args.backup = out
    args.out = out / 'rescue'
    build(args, virtual=True, rescue='inspect')
    args.out = out / 'base'
    lab = argparse.Namespace(**vars(args))
    lab.lock = args.lab
    lab.lock_sha256 = args.lab_sha256
    build(lab, virtual=True)
    tools = ROOT / 'tools'
    window = {
        'tinux-plan': plan,
        'tinux-userdata': (tools / 'userdata.sh').read_bytes(),
    }
    setup = {
        **window,
        'tinux-usb': (tools / 'usb_target.sh').read_bytes(),
        'tinux-relay': (tools / 'usb_relay.sh').read_bytes(),
        'tinux-install': (tools / 'install_init.sh').read_bytes(),
        'tinux-format': (tools / 'install_root.sh').read_bytes(),
        'tinux-provision': (tools / 'provision_root.sh').read_bytes(),
    }
    base = args.out / 'receiver.img'
    extend(base, out / 'install.img', setup)
    if args.interrupt:
        fail = b'echo TINUX_INJECT_FAILURE\nexit 23\n'
        extend(base, out / 'interrupted.img',
               {**setup, 'tinux-provision': fail})
    # A matching geometry but a different expected backup GPT digest.
    wrong = plan.split()
    wrong[3] = b'0' * 64
    extend(base, out / 'mismatch.img',
           {**setup, 'tinux-plan': b' '.join(wrong) + b'\n'})
    extend(out / 'rescue/receiver.img', out / 'disk.img', {
        **window,
        'tinux-config': args.disk_config_sha256.encode(),
        'tinux-window': args.lab.read_bytes(),
        'tinux-boot': (tools / 'disk_init.sh').read_bytes(),
        'tinux-check': (ROOT / 'tests/install_check.sh').read_bytes(),
    })


def guest(args: argparse.Namespace, out: Path, phase: str,
          port: str | None) -> list[str]:
    if phase in OFFLINE:
        require(port is None, 'disk boots must be offline')
    if args.menu and phase in PACKED:
        return replay(args.menu, out, port)
    if phase in OFFLINE:
        flags = DETACH if phase == 'detach' else DISK
        return qemu(args.disk_kernel, out / 'disk.img', None, flags)
    if phase == 'rescue':
        return qemu(args.kernel, out / 'disk.img', port, RESCUE)
    name = phase if phase in ('mismatch', 'interrupted') else 'install'
    image = out / f'{name}.img'
    return qemu(args.kernel, image, port,
                COMMON + 'rdinit=/tinux-init tinux.lab=install' + UFS_FLAGS)


def proof(data: bytes, phase: str) -> None:
    lines = data.replace(b'\r', b'').splitlines()
    require(b'Kernel panic' not in data and b'Power down' in data,
            'incomplete shutdown')
    if phase == 'rescue':
        evidence(data, 'root-missing')
        return
    rejects = {
        'mismatch': b'TINUX_REJECT layout',
        'repeat': b'TINUX_REJECT ticket',
        'missing': b'TINUX_RESCUE_REQUIRED root',
        'corrupt': b'TINUX_REJECT wire',
    }
    if phase in rejects:
        marker = rejects[phase]
        require(lines.count(marker) == 1 and b'TINUX_USERDATA_RW' not in data
                and b'TINUX_DISK_HANDOFF' not in data
                and b'TINUX_INSTALL_OK' not in data
                and data.index(marker) < data.rindex(b'Power down'),
                'wrong rejection')
        return
    if phase == 'interrupted':
        require(b'TINUX_INSTALL_OK' not in data, 'false install success')
        ordered = [b'TINUX_USERDATA_RW', b'TINUX_INJECT_FAILURE',
                   b'TINUX_RESEALED', b'TINUX_REJECT provision']
    elif phase == 'install':
        ordered = [b'TINUX_HASH_OK', b'TINUX_USB_UNBOUND', b'TINUX_GPT_MATCH',
                   b'TINUX_USERDATA_RW', b'TINUX_PROVISIONED',
                   b'TINUX_RESEALED', b'TINUX_INSTALL_OK']
    else:
        ordered = [b'TINUX_LAB_LOCKED', b'TINUX_GPT_MATCH',
                   b'TINUX_USERDATA_RW', b'TINUX_DISK_HANDOFF',
                   b'TINUX_DISK_OK ' + phase.encode()]
    if phase != 'interrupted':
        require(b'TINUX_REJECT' not in data and
                b'TINUX_RESCUE_REQUIRED' not in data, 'unexpected rejection')
    for marker in ordered:
        require(lines.count(marker) == 1, f'missing evidence {marker!r}')
        lines = lines[lines.index(marker) + 1:]
    require(any(b'Power down' in line for line in lines), 'poweroff order')


def cycle(args: argparse.Namespace, phase: str, out: Path,
          disks: list[Path], initial: list[str]) -> None:
    log = out / f'{phase}.log'
    trace = out / f'{phase}.trace'
    wired = phase not in OFFLINE
    tx, rx = socket.socketpair()
    with tx, rx, log.open('xb') as console, trace.open('xb') as events:
        fds = (rx.fileno(),) if wired else ()
        port = f'socket,id=stream,fd={rx.fileno()}' if wired else None
        cmd = guest(args, out, phase, port)
        cmd.extend(['-device', 'ufs,id=ufs0,serial=TINUX,mcq=off'])
        for i, path in enumerate(disks):
            cmd.extend(['-drive', f'if=none,format=raw,file={path},id=lu{i}',
                        '-device', f'ufs-lu,drive=lu{i},bus=ufs0,lun={i}'])
        for event in EVENTS:
            cmd.extend(['-trace', 'enable=' + event])
        with subprocess.Popen(cmd, pass_fds=fds, stdin=subprocess.DEVNULL,
                              stdout=console, stderr=events) as vm:
            rx.close()
            try:
                if wired:
                    tx.setblocking(False)
                    fault = 'corrupt' if phase == 'corrupt' else 'ok'
                    transfer(tx.fileno(), args.wire.read_bytes(),
                             args.root_sha256, fault)
                require(vm.wait(timeout=100) == 0, 'guest failure')
            finally:
                if vm.poll() is None:
                    vm.kill()
    require(protected(disks) == initial, 'protected bytes changed')
    data = log.read_bytes()
    if args.menu and phase in PACKED:
        label = b'rescue' if phase == 'rescue' else b'debian'
        entry = b'[titan2-boot] entry ' + label + b' from pack'
        require(entry in data and b'[titan2-boot] starting Linux' in data and
                b'[titan2-boot] entries from config: 0x2' in data and
                b'[titan2-boot] UFS not enabled in the pack' in data and
                b'[titan2-boot] starting Android' not in data, 'menu handoff')
    proof(data, phase)
    count = writes(trace.read_text(), phase in WRITERS)
    print(f'PASS {phase} written={count} protected=unchanged', flush=True)


def run(args: argparse.Namespace) -> None:
    for name in ('kernel', 'disk_kernel', 'disk_config', 'lab'):
        path = check_path(getattr(args, name))
        check_file(path, getattr(args, name + '_sha256'))
        setattr(args, name, path)
    out = check_path(args.out)
    out.mkdir(mode=0o700)
    disks, plan = fixtures(out)
    identities = [p.stat() for p in disks]
    initial = protected(disks)
    images(args, out, plan)
    args.menu = menus(args, out) if args.packer else None
    phases = ('install', 'repeat', 'first', 'second', 'detach', 'missing',
              'rescue', 'mismatch', 'corrupt')
    if args.interrupt:
        phases = ('interrupted', 'repeat', 'rescue')
    for phase in phases:
        for path, original in zip(disks, identities, strict=True):
            require(not path.is_symlink() and
                    os.path.samestat(path.stat(), original) and
                    path.stat().st_size == original.st_size, 'changed fixture')
        print('Booting', phase, flush=True)
        cycle(args, phase, out, disks, initial)


if __name__ == '__main__':
    os.umask(0o077)
    parser = options()
    for key in ('kernel', 'disk-kernel', 'disk-config', 'lab'):
        parser.add_argument('--' + key, type=Path, required=True)
        parser.add_argument('--' + key + '-sha256', required=True)
    parser.add_argument('--interrupt', action='store_true',
                        help='simulate a failed provisioner after mkfs')
    parser.add_argument('--packer', type=Path)
    parser.add_argument('--loader', type=Path)
    parser.add_argument('--loader-sha256')
    opts = parser.parse_args()
    group = [opts.packer, opts.loader, opts.loader_sha256]
    if any(group) and not all(group):
        parser.error('menu tests need packer, virtual loader and SHA-256')
    run(opts)
