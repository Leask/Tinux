"""Exercise LUKS2, local account setup and independent rescue in QEMU."""

import argparse
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
from crypt_menu import assemble, menu, pack, parser  # noqa: E402
from install_qemu import (  # noqa: E402
    EVENTS, START, fixtures, protected, region, writes,
)
from install_wire import transfer  # noqa: E402
from preflight_qemu import dispatch  # noqa: E402
from rescue_qemu import evidence  # noqa: E402
from ufs_inventory import require  # noqa: E402
from usb_wire import sha, transfer as rescue_transfer  # noqa: E402


def respond(vm: subprocess.Popen, log: Path, prompt: bytes,
            answer: bytes, count: int = 1) -> None:
    end = time.monotonic() + 90
    while log.read_bytes().count(prompt) < count:
        require(vm.poll() is None and time.monotonic() < end,
                'missing prompt ' + str(prompt))
        time.sleep(0.1)
    vm.stdin.write(answer + b'\n')
    vm.stdin.flush()


def cycle(args: argparse.Namespace, base: list[str], disks: list[Path],
          phase: str, guest_credential: bytes) -> None:
    out = args.out
    boot = phase in ('first', 'second', 'wrong-key', 'login')
    rescue = phase in ('rescue', 'final-rescue')
    folder = out / ('disk' if boot or phase == 'final-rescue' else 'install')
    if phase == 'login':
        # Use the production flags with QEMU's console and controller.
        console = out / 'console'
        console.mkdir()
        cfg = menu(False, False).replace(
            b'console=tty0 tinux.ufs=board panic=5',
            b'console=ttyAMA0 tinux.ufs=pci panic=1')
        require(b'systemd.run' not in cfg and
                b'getty' not in cfg.split(b'LABEL rescue')[0], 'login flags')
        base = pack(args, console, folder / 'initrd', cfg, True)
        folder = console
    cmd = base + [
        '-device', f'loader,file={folder}/menu.pack,addr=0x40200000,force-raw=on',
        '-device', f'loader,file={folder}/lk.dtb,addr=0x47c80000,force-raw=on',
        '-device', 'loader,addr=0x40200000,cpu-num=0',
        '-device', 'ufs,id=ufs0,serial=TINUX,mcq=off',
    ]
    for i, path in enumerate(disks):
        cmd.extend(['-drive', f'if=none,format=raw,file={path},id=lu{i}',
                    '-device', f'ufs-lu,drive=lu{i},bus=ufs0,lun={i}'])
    for event in EVENTS:
        cmd.extend(['-trace', 'enable=' + event])
    log, trace = out / (phase + '.log'), out / (phase + '.trace')
    tx, rx = socket.socketpair()
    if not boot:
        cmd.extend(['-device', 'virtio-serial-pci', '-chardev',
                    f'socket,id=stream,fd={rx.fileno()}', '-device',
                    'virtserialport,chardev=stream,name=tinux.stream'])
    with tx, rx, log.open('xb') as console, trace.open('xb') as events:
        fds = () if boot else (rx.fileno(),)
        with subprocess.Popen(cmd, pass_fds=fds, stdin=subprocess.PIPE,
                              stdout=console, stderr=events) as vm:
            rx.close()
            tx.setblocking(False)
            try:
                dispatch(vm, log, b'r' if rescue else b'd')
                if rescue:
                    rescue_transfer(tx.fileno(), args.wire.read_bytes(),
                                    args.root_sha256)
                elif boot:
                    bad = phase == 'wrong-key'
                    for i in range(3 if bad else 1):
                        respond(vm, log, b'Enter passphrase',
                                b'incorrect' if bad else guest_credential, i + 1)
                    if phase == 'login':
                        prompts = ((b'Tinux login', b'tester'),
                                   (b'Password', guest_credential))
                        for label, answer in prompts:
                            respond(vm, log, label + b': ', answer)
                        respond(vm, log, b'$ ', b'id -u; sudo -k -p TINUXADMIN '
                                b'/usr/bin/systemctl poweroff')
                        # Command echo first, actual sudo prompt second.
                        respond(vm, log, b'TINUXADMIN', guest_credential, 2)
                    elif not bad:
                        respond(vm, log, b'TINUX_SUDO_PROMPT', guest_credential)
                elif phase != 'repeat':
                    token = (out / 'permit').read_bytes()
                    if phase == 'bad-permit':
                        token = secrets.token_hex(32).encode()
                    transfer(tx.fileno(), args.install_wire.read_bytes(),
                             args.install_root_sha256, lambda: token)
                    if phase not in ('bad-permit', 'old-root'):
                        respond(vm, log, b'New username:', b'tester')
                        respond(vm, log, b'New disk passphrase:', guest_credential)
                        respond(vm, log, b'Confirm disk passphrase:',
                                b'different' if phase == 'mismatch' else guest_credential)
                if phase == 'cut':
                    end = time.monotonic() + 100
                    while b'TINUX_LUKS_OPEN' not in log.read_bytes():
                        require(vm.poll() is None and time.monotonic() < end,
                                'missed interruption point')
                        time.sleep(0.01)
                    vm.kill()
                    require(vm.wait(timeout=10) == -9, 'unexpected exit')
                else:
                    require(vm.wait(timeout=150) == 0, 'VM exit')
            finally:
                if vm.poll() is None:
                    vm.kill()
    report = log.read_bytes()
    require(guest_credential not in report, 'test credential echoed')
    if phase == 'cut':
        require(b'TINUX_INSTALL_OK' not in report and
                b'TINUX_PROVISIONED' not in report, 'late interruption')
        require(region(disks[2], START, 4096) != args.ticket,
                'replay marker survived')
        print('PASS cut after LUKS open', flush=True)
        return
    require(b'Kernel panic' not in report and b'Power down' in report,
            'incomplete shutdown')
    if rescue:
        evidence(report, 'inventory')
    elif phase == 'install':
        for event in (b'PERMIT_OK', b'LUKS_OPEN', b'USER_READY',
                      b'PROVISIONED', b'RESEALED', b'INSTALL_OK'):
            require(report.count(b'TINUX_' + event) == 1, 'missing ' + str(event))
        require(region(disks[2], START, 6) == sha(b'LUKS\xba\xbe'),
                'missing LUKS signature')
    elif phase == 'login':
        require(b'1000' in report.splitlines() and
                b'unable to resolve host' not in report and
                b'Login incorrect' not in report and
                b'TINUX_DISK_HANDOFF' in report, 'interactive login')
    elif phase in ('first', 'second'):
        require(b'TINUX_HOSTS_OK' in report and
                b'unable to resolve host' not in report and
                b'TINUX_SUDO_OK' in report and
                b'TINUX_DISK_OK ' + phase.encode() in report, 'disk boot')
    else:
        if phase == 'old-root':
            require(b'New username:' not in report, 'late root rejection')
        expected = {'bad-permit': 'permit', 'mismatch': 'passphrase',
                    'old-root': 'hostname',
                    'repeat': 'ticket', 'wrong-key': 'unlock'}[phase]
        require(b'TINUX_REJECT ' + expected.encode() in report and
                b'TINUX_INSTALL_OK' not in report and
                b'TINUX_DISK_HANDOFF' not in report, 'failure path')
    total = writes(trace.read_text(), phase in ('install', 'first', 'second', 'login'))
    print(f'PASS {phase} written={total}', flush=True)


def run(args: argparse.Namespace) -> None:
    out = args.out.resolve()
    require(ROOT not in (out, *out.parents) and ',' not in str(out),
            'use an external work directory')
    out.mkdir(mode=0o700)
    disks, _ = fixtures(out)
    identity = [p.stat() for p in disks]
    original = protected(disks)
    args.ticket = region(disks[2], START, 4096)
    args.backup = out
    args.out = out / 'guest'
    base = assemble(args, True)
    guest_credential = secrets.token_hex(16).encode()
    phases = ('bad-permit', 'mismatch', 'install', 'repeat', 'rescue',
              'wrong-key', 'first', 'second', 'final-rescue')
    if args.console:
        phases = ('install', 'login')
    if args.interrupt:
        phases = ('cut', 'repeat', 'rescue', 'final-rescue')
    if args.old_root:
        phases = ('old-root',)
    for phase in phases:
        for path, before in zip(disks, identity, strict=True):
            require(not path.is_symlink() and
                    os.path.samestat(path.stat(), before) and
                    path.stat().st_size == before.st_size, 'fixture changed')
        print('Booting', phase, flush=True)
        cycle(args, base, disks, phase, guest_credential)
        require(original == protected(disks), 'changed protected bytes')


if __name__ == '__main__':
    os.umask(0o077)
    cli = parser(True)
    group = cli.add_mutually_exclusive_group()
    group.add_argument('--console', action='store_true',
                       help='exercise real serial login and sudo poweroff')
    group.add_argument('--interrupt', action='store_true',
                       help='stop the disposable QEMU process after LUKS opens')
    group.add_argument('--old-root', action='store_true',
                       help='expect rejection of a pre-Tinux hostname image')
    run(cli.parse_args())
