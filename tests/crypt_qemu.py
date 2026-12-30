"""Exercise LUKS2, local account setup and independent rescue in QEMU."""

import argparse
import hashlib
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
from boot_ram import extend  # noqa: E402
from crypt_inspect import assemble as inspect_menu  # noqa: E402
from crypt_menu import assemble, extension, menu, pack, parser  # noqa: E402
from install_qemu import (  # noqa: E402
    EVENTS, START, fixtures, protected, region, writes,
)
from install_wire import transfer  # noqa: E402
from preflight_qemu import dispatch  # noqa: E402
from rescue_qemu import evidence  # noqa: E402
from ram_window_qemu import CASES, prepare_window, verify_window  # noqa: E402
from retention_qemu import FAULTS, prepare_retention, verify_probe  # noqa: E402
from ufs_inventory import require  # noqa: E402
from usb_wire import sha, transfer as rescue_transfer  # noqa: E402

VIEWS = {
    'view-foreign': b'TINUX_INSPECT_REJECT identity',
    'view-corrupt': b'TINUX_INSPECT_REJECT wire',
    'view-good': b'TINUX_INSPECT LAYOUT_OK',
    'view-wrong': b'TINUX_INSPECT_REJECT unlock',
    'view-swap': b'TINUX_INSPECT SWAP_MISSING',
    'view-home': b'TINUX_INSPECT HOME_MISSING',
    'view-marker': b'TINUX_INSPECT ROOT_INCOMPLETE',
    'view-root': b'TINUX_INSPECT ROOT_MISSING',
    'view-cut': b'TINUX_INSPECT_REJECT filesystem',
}
EARLY = {'view-foreign', 'view-corrupt'}


def disk_hash(path: Path) -> bytes:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def foreign_menu(args: argparse.Namespace) -> list[str]:
    """Change only the fixture's expected UUID. Never edit the LUKS header."""
    original = args.out / 'inspect'
    folder = args.out / 'foreign'
    folder.mkdir()
    base = original / 'receiver.img'
    files = extension(base.read_bytes(), (original / 'initrd').read_bytes())
    require('tinux-virtual' in files, 'virtual inspection only')
    files['tinux-luks'] = str(uuid.uuid4()).encode()
    initrd = folder / 'initrd'
    extend(base, initrd, files)
    return pack(args, folder, initrd, (original / 'extlinux.conf').read_bytes(),
                True)


def prepare_fault(args: argparse.Namespace, phase: str) -> list[str]:
    """Boot a test service on the disposable encrypted guest only."""
    folder = args.out / phase
    folder.mkdir()
    base = args.out / 'rescue/receiver.img'
    disk = (args.out / 'disk/initrd').read_bytes()
    files = extension(base.read_bytes(), disk)
    require('tinux-virtual' in files, 'virtual disks only')
    fault = phase.removeprefix('prepare-')
    require(fault in ('swap', 'home', 'marker', 'root'), 'bad fixture')
    script = (ROOT / 'tests/inspect_fixture.sh').read_bytes()
    files['tinux-check'] = f'fault={fault}\n'.encode() + script
    image = folder / 'initrd'
    extend(base, image, files)
    return pack(args, folder, image, menu(True, False), True)


def respond(vm: subprocess.Popen, log: Path, prompt: bytes,
            answer: bytes, count: int = 1) -> None:
    end = time.monotonic() + 90
    while log.read_bytes().count(prompt) < count:
        require(vm.poll() is None and time.monotonic() < end,
                'missing prompt ' + str(prompt))
        time.sleep(0.1)
    vm.stdin.write(answer + b'\n')
    vm.stdin.flush()


def enroll(vm: subprocess.Popen, log: Path, phase: str, secret: bytes) -> None:
    """All corrections take place after one transfer and before any write."""
    user = b'New username:'
    first = b'New disk passphrase:'
    again = b'Confirm disk passphrase:'
    if phase == 'install':
        respond(vm, log, user, b'root')
        respond(vm, log, user, b'tester', 2)
        respond(vm, log, first, b'five!')
        respond(vm, log, first, secret, 2)
        respond(vm, log, again, secret[::-1] + b'!')
        respond(vm, log, first, secret, 3)
        respond(vm, log, again, secret, 2)
    else:
        respond(vm, log, user, b'tester')
        if phase == 'mismatch':
            for count in range(1, 4):
                respond(vm, log, first, secret, count)
                respond(vm, log, again, secret[::-1] + b'!', count)
        else:
            respond(vm, log, first, secret)
            respond(vm, log, again, secret)


def cycle(args: argparse.Namespace, base: list[str], disks: list[Path],
          phase: str, guest_credential: bytes) -> None:
    out = args.out
    prepare = phase.startswith('prepare-')
    boot = prepare or phase in ('first', 'second', 'wrong-key', 'login')
    boot = boot or phase in FAULTS or phase in CASES
    rescue = phase in ('rescue', 'final-rescue', 'view-rescue')
    folder = out / ('disk' if boot or phase == 'final-rescue' else 'install')
    if phase in CASES:
        folder, base = prepare_window(args, phase)
    elif args.retention and boot:
        folder, base = prepare_retention(args, phase)
    if prepare:
        base = prepare_fault(args, phase)
        folder = out / phase
    if phase in VIEWS or phase == 'view-rescue':
        folder = out / 'inspect'
    if phase == 'view-foreign':
        base = foreign_menu(args)
        folder = out / 'foreign'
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
                elif phase in FAULTS or phase in CASES:
                    pass  # No input to a guard rejection.
                elif phase == 'view-foreign':
                    # No USB frame or credential is sent for a foreign disk.
                    pass
                elif phase == 'view-corrupt':
                    rescue_transfer(tx.fileno(), args.wire.read_bytes(),
                                    args.root_sha256, case='corrupt')
                elif phase in VIEWS:
                    rescue_transfer(tx.fileno(), args.wire.read_bytes(),
                                    args.root_sha256)
                    answer = (b'incorrect' if phase == 'view-wrong'
                              else guest_credential)
                    respond(vm, log, b'Enter passphrase', answer)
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
                    elif not bad and not prepare:
                        respond(vm, log, b'TINUX_SUDO_PROMPT', guest_credential)
                elif phase != 'repeat':
                    token = (out / 'permit').read_bytes()
                    if phase == 'bad-permit':
                        token = secrets.token_hex(32).encode()
                    transfer(tx.fileno(), args.install_wire.read_bytes(),
                             args.install_root_sha256, lambda: token)
                    if phase not in ('bad-permit', 'old-root'):
                        enroll(vm, log, phase, guest_credential)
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
    require(guest_credential not in report and
            guest_credential[::-1] not in report, 'test credential echoed')
    if phase in ('mismatch', 'install'):
        failures = 3 if phase == 'mismatch' else 1
        require(report.count(b'TINUX_PERMIT_OK') == 1 and
                report.count(b'New disk passphrase:') == 3 and
                report.count(b'Passphrases do not match') == failures,
                'unexpected retry flow')
        if phase == 'mismatch':
            require(b'TINUX_USERDATA_RW' not in report and
                    region(disks[2], START, 4096) == args.ticket,
                    'retries reached write access')
        else:
            require(b'username is reserved' in report and b'Too short' in report
                    and report.count(b'TINUX_USERDATA_RW') == 1 and
                    report.index(b'Passphrases do not match') <
                    report.index(b'TINUX_USERDATA_RW'),
                    'invalid credential accepted')
    if phase == 'cut':
        require(b'TINUX_INSTALL_OK' not in report and
                b'TINUX_PROVISIONED' not in report, 'late interruption')
        require(region(disks[2], START, 4096) != args.ticket,
                'replay marker survived')
        print('PASS cut after LUKS open', flush=True)
        return
    require(b'Kernel panic' not in report and b'Power down' in report,
            'incomplete shutdown')
    if phase in CASES:
        verify_window(phase, report)
    elif args.retention and boot:
        verify_probe(phase, report)
    if phase in FAULTS or phase in CASES:
        require(writes(trace.read_text(), False) == 0, 'unexpected writes')
        print(f'PASS {phase} written=0', flush=True)
        return
    if rescue:
        evidence(report, 'inventory')
    elif phase in VIEWS:
        label = VIEWS[phase]
        earlier = report.partition(label)[0]
        last = earlier.split(b'TINUX_GPT_MATCH')[-1].split(b'Enter passphrase')[-1]
        require(label in report.splitlines() and
                b'TINUX_UFS_OK disks=3 partitions=77 ro=80' in last and
                report.count(b'Enter passphrase') == int(phase not in EARLY) and
                b'TINUX_USERDATA_RW' not in report and
                b'TINUX_DISK_HANDOFF' not in report,
                'inspection result')
        require((b'TINUX_INSPECT_MAPPING_RO' in report) ==
                (phase not in EARLY and phase != 'view-wrong'), 'read-only mapping')
    elif prepare:
        label = phase.removeprefix('prepare-').encode()
        require(b'TINUX_FIXTURE_OK ' + label in report, 'fixture failed')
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
                b'TINUX_USB_DEFAULT_OFF' in report and
                b'unable to resolve host' not in report and
                b'TINUX_SUDO_OK' in report and
                b'TINUX_DISK_OK ' + phase.encode() in report, 'disk boot')
    else:
        if phase == 'old-root':
            require(b'New username:' not in report, 'late root rejection')
        expected = {'bad-permit': 'permit',
                    'mismatch': 'passphrase-mismatch',
                    'old-root': 'hostname',
                    'repeat': 'ticket', 'wrong-key': 'unlock'}[phase]
        require(b'TINUX_REJECT ' + expected.encode() in report and
                b'TINUX_INSTALL_OK' not in report and
                b'TINUX_DISK_HANDOFF' not in report, 'failure path')
    writer = prepare or phase in ('install', 'first', 'second', 'login')
    total = writes(trace.read_text(), writer)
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
    # Exercise the exact lower bound through unlock, PAM and sudo.
    guest_credential = secrets.token_urlsafe(4).encode()
    require(len(guest_credential) == 6, 'test credential length')
    phases = ('bad-permit', 'mismatch', 'install', 'repeat', 'rescue',
              'wrong-key', 'first', 'second', 'final-rescue')
    if args.ram_window:
        phases = ('install', *CASES, 'final-rescue')
    if args.retention:
        phases = phases[:5] + tuple(FAULTS) + phases[5:]
    if args.console:
        phases = ('install', 'login')
    if args.interrupt:
        phases = ('cut', 'repeat', 'rescue', 'final-rescue')
    if args.old_root:
        phases = ('old-root',)
    if args.inspect:
        require(args.readonly and args.readonly_sha256, 'preflight guard required')
        view = argparse.Namespace(**vars(args))
        view.out = args.out / 'inspect'
        view.disk_initrd = args.out / 'disk/initrd'
        view.disk_initrd_sha256 = disk_hash(view.disk_initrd).hex()
        inspect_menu(view, True)
        phases = ('install', 'view-good', 'view-wrong', 'view-rescue')
        if args.interrupt:
            phases = ('cut', 'view-cut', 'view-rescue')
        elif args.early:
            phases = ('install', 'view-foreign', 'view-corrupt')
        elif args.incomplete:
            phases = ('install', 'prepare-marker', 'view-marker')
        elif args.faults:
            phases = ('install', 'prepare-swap', 'view-swap', 'prepare-home',
                      'view-home', 'prepare-root', 'view-root')
    for phase in phases:
        for path, before in zip(disks, identity, strict=True):
            require(not path.is_symlink() and
                    os.path.samestat(path.stat(), before) and
                    path.stat().st_size == before.st_size, 'fixture changed')
        print('Booting', phase, flush=True)
        if phase.startswith('view-') or phase in CASES:
            before_hash = disk_hash(disks[2])
        cycle(args, base, disks, phase, guest_credential)
        require(original == protected(disks), 'changed protected bytes')
        if phase.startswith('view-') or phase in CASES:
            require(before_hash == disk_hash(disks[2]), 'user LUN changed')
            print('Entire user LUN matched', flush=True)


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
    group.add_argument('--faults', action='store_true',
                       help='induce guest layout faults for inspection')
    group.add_argument('--incomplete', action='store_true',
                       help='simulate an unfinished root in a separate VM')
    group.add_argument('--early', action='store_true',
                       help='reject a wrong UUID and damaged USB payload')
    group.add_argument('--ram-window', action='store_true',
                       help='exercise the RAM-only UFS and modem comparison')
    group.add_argument('--retention', action='store_true',
                       help='exercise the pre-unlock UFS guard with mock PM')
    cli.add_argument('--inspect', action='store_true')
    cli.add_argument('--readonly', type=Path)
    cli.add_argument('--readonly-sha256')
    parsed = cli.parse_args()
    if (parsed.faults or parsed.incomplete or parsed.early) and not parsed.inspect:
        cli.error('layout fault tests require --inspect')
    if parsed.inspect and (parsed.console or parsed.old_root or
                           parsed.retention or parsed.ram_window):
        cli.error('incompatible inspection mode')
    run(parsed)
