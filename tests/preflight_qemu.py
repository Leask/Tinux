"""Rehearse a manual-only menu on QEMU virt with disposable UFS media."""

import argparse
import os
import re
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
from preflight_menu import assemble, parser  # noqa: E402
from rescue_qemu import (  # noqa: E402
    attach, digest, evidence, sample, save, trace_check, transfer,
)
from ufs_inventory import require  # noqa: E402

WAIT = b'TINUX_WAIT_FOR_KEY'
OK = b'TINUX DISK CHECK OK'
REJECT = b'TINUX_REJECT '
MODES = ('0', '3', '2', '8', '9', '255', 'missing', 'short')


def bootargs(src: Path, lk: Path, mode: str) -> None:
    lk.write_bytes(src.read_bytes())
    key = [lk, '/chosen', 'atag,boot']
    if mode == 'missing':
        command = ['fdtput', '-d', *key]
    else:
        command = ['fdtput', '-t', 'x', *key, '0', '0']
        if mode != 'short':
            command.extend([int(mode).to_bytes(4, 'little').hex(), '0'])
    subprocess.run(command, check=True, timeout=10)


def dispatch(vm: subprocess.Popen, log: Path, key: bytes) -> None:
    end = time.monotonic() + 12
    while WAIT not in log.read_bytes():
        require(vm.poll() is None and time.monotonic() < end, 'no menu')
        time.sleep(0.05)
    vm.stdin.write(b'x')
    vm.stdin.flush()
    time.sleep(0.25)
    require(vm.poll() is None and b'Linux version' not in log.read_bytes(),
            'boot without selection')
    if key:
        vm.stdin.write(key)
        vm.stdin.flush()


def replay(args: argparse.Namespace, base: list[str], case: str,
           mode: str = '0') -> None:
    folder = args.out / (case + '-' + mode)
    folder.mkdir()
    lk = folder / 'input.dtb'
    bootargs(args.out / 'lk.dtb', lk, mode)
    pack = args.out / 'preflight.pack'
    cmd = base + [
        '-device', f'loader,file={pack},addr=0x40200000,force-raw=on',
        '-device', f'loader,file={lk},addr=0x47c80000,force-raw=on',
        '-device', 'loader,addr=0x40200000,cpu-num=0',
    ]
    log, trace = folder / 'log', folder / 'trace'
    tx, rx = socket.socketpair()
    if case == 'rescue':
        cmd.extend([
            '-device', 'virtio-serial-pci', '-chardev',
            f'socket,id=stream,fd={rx.fileno()}', '-device',
            'virtserialport,chardev=stream,name=tinux.stream',
        ])
    # A changed partition name with the same geometry exercises rejection.
    args.case = case
    parts = sample()
    if case == 'gpt':
        # New disk GUID, still a valid GPT with identical partition names.
        for table in ('primary-header', 'secondary-header'):
            parts[table][1][56] ^= 1
    save(folder, parts)
    before = {} if case == 'wait' else attach(args, folder, parts, cmd)
    with tx, rx, trace.open('xb') as events, log.open('xb') as console:
        with subprocess.Popen(cmd, pass_fds=(rx.fileno(),),
                              stdin=subprocess.PIPE, stdout=console,
                              stderr=events) as vm:
            rx.close()
            try:
                key = {'wait': b'', 'rescue': b'r'}.get(case, b'd')
                dispatch(vm, log, key)
                tag = re.search(rb'LK boot mode (0x[0-9a-fA-F]+)',
                                log.read_bytes())
                expected = int(mode) if mode.isdigit() else (1 << 64) - 1
                require(tag and int(tag[1], 16) == expected, 'LK mode')
                if case == 'wait':
                    print('Manual wait', mode, flush=True)
                    return
                if case == 'rescue':
                    tx.setblocking(False)
                    transfer(tx.fileno(), args.wire.read_bytes(),
                             args.root_sha256, 'ok')
                require(vm.wait(timeout=90) == 0, 'QEMU exit')
            finally:
                if vm.poll() is None:
                    vm.kill()
    for path, original in before.items():
        require(digest(path) == original, 'synthetic disk changed')
    if before:
        trace_check(trace.read_text(), 'writable')
    report = log.read_bytes()
    require(b'Kernel panic' not in report, 'kernel panic')
    if case == 'rescue':
        evidence(report, 'inventory')
    elif case == 'disk':
        require(report.count(OK) == 1 and REJECT not in report and
                report.count(b'TINUX_UFS_OK') == 3 and
                report.rfind(b'Restarting system') > report.rfind(OK),
                'incomplete disk check')
    else:
        step = {'label': b'userdata', 'absent': b'ufs-lock',
                'gpt': b'gpt'}[case]
        require(OK not in report and REJECT + step in report and
                report.rfind(b'Power down') > report.rfind(REJECT),
                'unexpected rejection')
    print('PASS', case, mode, flush=True)


def run(args: argparse.Namespace) -> None:
    out = args.out.resolve()
    require(ROOT not in (out, *out.parents) and ',' not in str(out),
            'use an external output directory')
    out.mkdir(mode=0o700)
    save(out, sample())
    args.backup = out
    args.out = out / 'guest'
    base = assemble(args, virtual=True)
    for mode in MODES:
        replay(args, base, 'wait', mode)
    for case in ('disk', 'gpt', 'label', 'absent', 'rescue'):
        replay(args, base, case)


if __name__ == '__main__':
    os.umask(0o077)
    run(parser(True).parse_args())
