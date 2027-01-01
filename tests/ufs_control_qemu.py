"""Exercise the passive reader on three synthetic PCI UFS LUNs only."""

import argparse
import gzip
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
from boot_ram import qemu  # noqa: E402
from preflight_menu import profile  # noqa: E402
from test_ufs import fragments, save  # noqa: E402
from titan2_md_initrd import Archive, BOOTSTRAP  # noqa: E402
from titan2_md_menu import GPU_KERNEL, UFS_KERNEL  # noqa: E402
from titan2_ufs_initrd import GUARD, stripped  # noqa: E402
from ufs_inventory import Inputs, baseline, require  # noqa: E402
from ufs_qemu import EVENTS, trace_check  # noqa: E402
from ufs_receiver import geometry  # noqa: E402

# Separate virtual entry point. No handset tree, real profile or USB port.
PROBE = b"""
import os, sys, time, tty
sys.path.insert(0, '/libexec')
import titan2_ufs_control as control
from titan2_md_pid1 import (cpu_profile, kernel_health, link, md, mount,
                            serial_callbacks,
                            Path, read, require, write, LIB)
try:
    mount('/proc', b'proc')
    mount('/sys', b'sysfs')
    mount('/dev', b'devtmpfs')
    Path('/dev/pts').mkdir(exist_ok=True)
    mount('/dev/pts', b'devpts', b'ptmxmode=0666')
    require(b'linux,dummy-virt' in Path('/proc/device-tree/compatible')
            .read_bytes().split(b'\\0'))
    write(Path('/proc/sys/kernel/modules_disabled'), 1)
    kernel_health()
    require(read(md.PARAMS/'suspend_src_all') == 'Y')
    with cpu_profile(True):
        require(read(md.PARAMS/'suspend_src_all') == 'N')
    require(read(md.PARAMS/'suspend_src_all') == 'Y')
    with cpu_profile(False):
        require(read(md.PARAMS/'suspend_src_all') == 'Y')
    require(not md.differences())
    test = Path('/sys/power/pm_test')
    require('[none]' in read(test).split())
    try:
        write(test, 'platform')
        require('[platform]' in read(test).split())
    finally:
        write(test, 'none')
    require('[none]' in read(test).split())
    require(control.profile(b'suspend', 'tinux.ufs_suspend=1') == b'suspend')
    require(control.profile(b'platform', 'tinux.ufs_platform=1') == b'platform')
    require(control.profile(b'serial', 'tinux.ufs_serial=1') == b'serial')
    require(control.profile(b'handoff', 'tinux.ufs_handoff=1') == b'handoff')
    require(control.profile(b'gpu', 'tinux.ufs_gpu=1') == b'gpu')
    knob = Path('/sys/power/pm_async')
    require(read(knob) == '1')
    with serial_callbacks():
        require(read(knob) == '0')
    require(read(knob) == '1')
    try:
        with serial_callbacks():
            raise RuntimeError('simulate a refused suspend')
    except RuntimeError:
        require(read(knob) == '1')
    for mode in ('idle', 'suspend', 'platform', 'serial', 'latch', 'handoff',
                 'gpu', 'busy'):
        m, s = os.openpty()
        tty.setraw(s)
        if not os.fork():
            os.close(s)
            flags = []
            if mode in ('gpu', 'busy'):
                allowed = link.gpu_host(m, b'0'*32, flags.append)
                require(allowed is (mode == 'gpu'))
                require(flags == [b'1111' if allowed else b'1110'])
            elif mode == 'handoff':
                row = link.handoff_host(m, b'0'*32)
                require(row == b'221 1f223 11111111 100 00 0001')
            elif mode == 'latch':
                require(link.ufs_latch_host(m, b'0'*32) == (1, 2))
            else:
                link.ufs_host(m, b'0'*32, flags.append,
                              suspend=(mode == 'suspend'),
                              platform=(mode == 'platform'),
                              serial=(mode == 'serial'))
                require(flags == [b'0'*11])
            time.sleep(.2)
            os._exit(0)
        os.close(m)
        checks = dict.fromkeys(link.STAGES, kernel_health)
        if mode in ('gpu', 'busy'):
            action = link.gpu_device(
                s, b'0'*32, checks,
                lambda: b'1111' if mode == 'gpu' else b'1110')
        elif mode == 'handoff':
            action = link.handoff_device(
                s, b'0'*32, checks, lambda: b'221 1f223 11111111 100 00 0001')
        else:
            action = link.ufs_device(
                s, b'0'*32, checks, lambda: b'0'*11,
                suspend=mode in ('suspend', 'latch'),
                platform=mode == 'platform', serial=mode == 'serial',
                latch=(lambda: b'0102') if mode == 'latch' else None)
        back = mode in ('latch', 'handoff', 'busy')
        require(action is (False if back else None))
        require(os.wait()[1] == 0)
        os.close(s)
    print('TINUX_UFS_SUSPEND_PROTOCOL_OK', flush=True)
    print('TINUX_UFS_PLATFORM_PROTOCOL_OK', flush=True)
    print('TINUX_UFS_SERIAL_PROTOCOL_OK', flush=True)
    print('TINUX_UFS_HANDOFF_PROTOCOL_OK', flush=True)
    print('TINUX_UFS_GPU_PROTOCOL_OK', flush=True)
    print('TINUX_UFS_PROTOCOL_OK', flush=True)
    disk, rows = control.inventory()
    log = os.open('/dev/kmsg', os.O_RDONLY | os.O_NONBLOCK)
    for _ in range(2):
        control.check_log(log)
        control.direct(disk, rows, kernel_health)
        control.guard('check')
    first = next(iter(rows))
    rows[first] = '0' * 64
    try:
        control.direct(disk, rows, kernel_health)
    except ValueError:
        print('TINUX_UFS_MISMATCH_REJECTED', flush=True)
    else:
        raise RuntimeError('bad GPT accepted')
    control.guard('check')
    print('TINUX_UFS_REPLAY_OK', flush=True)
except Exception as exc:
    print(type(exc).__name__, exc.__traceback__.tb_lineno, flush=True)
finally:
    LIB.reboot(0x4321FEDC)
"""


def replay(args, folder, cpus):
    folder.mkdir(mode=0o700)
    parts = fragments()
    for side in ('primary', 'secondary'):
        table = parts[side + '-table'][1]
        start = 74 * 128 + 56
        table[start:start + 72] = 'userdata'.encode('utf-16le').ljust(72, b'\0')
    save(folder, parts)
    disk = baseline(folder, Inputs())
    require(disk.userdata == 75, 'virtual geometry')
    archive = Archive()
    archive.file('init', args.bootstrap, executable=True)
    archive.file('libexec/ufs-guard', args.guard, executable=True)
    for suffix in ('md_bundle', 'md_link', 'md_names', 'md_result', 'ready',
                   'md_sleep', 'md_pid1', 'ufs_control'):
        name = 'titan2_' + suffix + '.py'
        archive.file('libexec/' + name, ROOT / 'tools' / name)
    archive.put('libexec/tinux-md.py', PROBE)
    archive.put('tinux-layout', geometry(disk, 'pci'))
    archive.put('tinux-gpt', profile(folder, '0' * 64)['tinux-gpt'])
    second = folder / 'guest.gz'
    archive.write(second)
    initrd = folder / 'initrd'
    initrd.write_bytes(stripped(args.runtime.read_bytes()) + second.read_bytes())
    image = folder / 'Image'
    image.write_bytes(gzip.decompress(args.kernel.read_bytes()))
    cmd = qemu(image, initrd, None, 'console=ttyAMA0 rdinit=/init '
               'panic=0 oops=panic noresume tinux.ufs=pci')
    cmd[cmd.index('-smp') + 1] = str(cpus)
    cmd.extend(['-device', 'ufs,id=ufs0,serial=TINUX,mcq=off'])
    hashes = {}
    for n in range(3):
        path = folder / f'disk{n}.raw'
        data = bytearray(disk.blocks * 4096 if n == 2 else 4 << 20)
        if n == 2:
            for lba, piece in parts.values():
                data[lba * 4096:lba * 4096 + len(piece)] = piece
        path.write_bytes(data)
        hashes[path] = sha256(data).digest()
        cmd.extend(['-drive', f'if=none,format=raw,file={path},id=lu{n}',
                    '-device', f'ufs-lu,drive=lu{n},bus=ufs0,lun={n}'])
    for event in EVENTS:
        cmd.extend(['-trace', 'enable=' + event])
    log = folder / 'serial.log'
    trace = folder / 'trace.log'
    with log.open('xb') as serial, trace.open('xb') as events:
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=serial,
                       stderr=events, timeout=90, check=True)
    for path, digest in hashes.items():
        require(sha256(path.read_bytes()).digest() == digest, 'media changed')
    lines = log.read_bytes().splitlines()
    for marker in (b'TINUX_UFS_PROTOCOL_OK', b'TINUX_UFS_SUSPEND_PROTOCOL_OK',
                   b'TINUX_UFS_PLATFORM_PROTOCOL_OK',
                   b'TINUX_UFS_SERIAL_PROTOCOL_OK',
                   b'TINUX_UFS_HANDOFF_PROTOCOL_OK',
                   b'TINUX_UFS_GPU_PROTOCOL_OK',
                   b'TINUX_UFS_MISMATCH_REJECTED',
                   b'TINUX_UFS_REPLAY_OK'):
        require(lines.count(marker) == 1, 'missing guest evidence')
    require(lines.count(b'TINUX_UFS_OK disks=3 partitions=77 ro=80') == 5,
            'incomplete lock checks')
    require(not any(b'WARNING:' in row or b'Kernel panic' in row
                    or b'Traceback' in row for row in lines), 'guest fault')
    count, _ = trace_check(trace.read_text(), 'writable')
    print(f'PASS {cpus} vCPU synthetic UFS, {count} SCSI commands, no writes')


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('kernel', 'runtime', 'bootstrap', 'guard', 'output'):
        parser.add_argument(field, type=Path)
    parser.add_argument('--gpu', action='store_true')
    args = parser.parse_args()
    kernel = GPU_KERNEL if args.gpu else UFS_KERNEL
    for path, pin in ((args.kernel, kernel), (args.bootstrap, BOOTSTRAP),
                      (args.guard, GUARD)):
        require(sha256(path.read_bytes()).hexdigest() == pin, 'wrong component')
    require(args.output.is_absolute() and ',' not in str(args.output)
            and ROOT not in (args.output.resolve(), *args.output.resolve().parents),
            'use a private output folder')
    args.output.mkdir(mode=0o700)
    for cpus in (1, 4):
        replay(args, args.output / str(cpus), cpus)
