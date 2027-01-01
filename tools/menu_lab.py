"""Check Titan 2 menu capacity or exercise its QEMU-only loader path."""

import argparse
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boot_ram import (  # noqa: E402
    CMDLINE, check_acm_log, check_file, check_ram_log, payload, send_acm,
)
from stock_boot import inject  # noqa: E402
from usb_wire import (  # noqa: E402
    CONSOLE_FLAGS, KEY_FLAGS, check_evidence, transfer,
)
from titan2_dtb import verify_board  # noqa: E402

# tools/mkpack.py in Serlk/titan2-boot, 358b88c8a3c011d0d83d7c8aa285171d324432a7
PACKER = '0e664b79d36efbe7b19c301dcafeadcf4fc6376b57f568bb7625e4ac03859976'
BOARD_MODES = ('capacity', 'capacity-local', 'capacity-debian',
               'capacity-console', 'capacity-ufs', 'capacity-rescue')
MODES = BOARD_MODES + ('linux', 'local', 'android', 'recovery')
UFS_FLAGS = (
    ' noresume systemd.unit=tinux-ufs.service systemd.gpt_auto=0'
    ' systemd.swap=0 fstab=no systemd.getty_auto=no'
    ' systemd.mask=systemd-udevd.service systemd.mask=systemd-udev-trigger.service'
    ' systemd.mask=systemd-udevd-kernel.socket'
    ' systemd.mask=systemd-udevd-control.socket systemd.show_status=0'
    ' systemd.mask=systemd-repart.service systemd.mask=udisks2.service'
    ' systemd.mask=systemd-fsck-root.service loglevel=4'
)
PARTITION = 64 << 20
PACK_START = 1 << 20
FDT_ADDR = 0x47C80000
PAGE = 4096
NAMES = ('extlinux.conf', 'android/Image', 'linux/Image.gz',
         'linux/board.dtb', 'linux/initramfs')
LINUX_NAMES = ('extlinux.conf', 'debian/Image.gz', 'rescue/Image.gz',
               'linux/board.dtb', 'linux/initramfs')
GAUGE_NAMES = LINUX_NAMES + ('debian/gauge.dtb',)
DISPLAY_NAMES = GAUGE_NAMES + ('debian/simple.dtb',)
RAM_NAMES = GAUGE_NAMES + ('debian/ram.dtb',)
MD_NAMES = ('extlinux.conf', 'modem/Image.gz', 'rescue/Image.gz',
            'linux/board.dtb', 'linux/initramfs', 'modem/board.dtb',
            'modem/initramfs')


def v4(blob: bytes) -> tuple[bytes, int]:
    """Only the v4 Titan 2 split-boot layout is accepted in this lab."""
    if not PAGE < len(blob) <= PARTITION or len(blob) % PAGE:
        raise ValueError('Invalid boot image length')
    magic, size, ramdisk, version, header = struct.unpack_from('<8s4I', blob)
    if (magic != b'ANDROID!' or ramdisk or header != 1584
            or struct.unpack_from('<I', blob, 40)[0] != 4
            or not 64 <= size <= len(blob) - PAGE):
        raise ValueError('Expected a kernel-only Android v4 image')
    return blob[PAGE:PAGE + size], version


def align(value: int, page: int = PAGE) -> int:
    return (value + page - 1) // page * page


def audit(blob: bytes, loader: bytes, files: dict[str, bytes],
          version: int, address: int) -> bytes:
    """Round-trip the packed data, including alignment and declared sizes."""
    compressed, actual = v4(blob)
    if actual != version or len(blob) != align(PAGE + len(compressed)):
        raise ValueError('Changed Android OS field or trailing data')
    limit = FDT_ADDR - address
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    raw = decoder.decompress(compressed, limit + 1)
    if (not decoder.eof or decoder.unused_data or not PACK_START < len(raw)
            or align(len(raw), 65536) > limit):
        raise ValueError('Invalid compressed menu or LK memory overrun')
    check_entries(raw, loader, files)
    return raw


def check_entries(raw: bytes, loader: bytes, files: dict[str, bytes]) -> None:
    if (tuple(files) not in (NAMES, LINUX_NAMES, GAUGE_NAMES, DISPLAY_NAMES,
                             RAM_NAMES, MD_NAMES)
            or not 64 <= len(loader) <= PACK_START):
        raise ValueError('Unexpected entry set or loader size')
    expected = bytearray(loader)
    struct.pack_into('<Q', expected, 16, align(len(raw), 65536))
    if raw[:len(expected)] != expected or raw[56:60] != b'ARM\x64':
        raise ValueError('Unexpected loader bytes')
    header = struct.unpack_from('<8sIIQ', raw, PACK_START)
    if header != (b'T2BOOTPK', 2, len(files), len(raw)):
        raise ValueError('Unexpected pack header')
    offset = PACK_START + PAGE
    for i, (name, data) in enumerate(files.items()):
        entry = struct.unpack_from('<56sQQ', raw, PACK_START + 24 + i * 72)
        if (entry != (name.encode().ljust(56, b'\0'), offset, len(data))
                or raw[offset:offset + len(data)] != data):
            raise ValueError(f'Unexpected placement or bytes for {name}')
        offset += align(len(data))
    if offset != len(raw):
        raise ValueError('Unexpected pack end')


def config(mode: str) -> bytes:
    if mode not in MODES:
        raise ValueError('Unknown menu experiment')
    android = mode in BOARD_MODES or mode == 'android'
    default = 'android' if android else 'linux'
    timeout = 0
    if mode in BOARD_MODES:
        timeout = 50 if mode == 'capacity' else 200
    opts = CMDLINE
    if mode == 'capacity-local':
        opts = 'console=tty0 rdinit=/tinux-init panic=5 noresume'
    elif mode in ('capacity-ufs', 'capacity-rescue'):
        opts = ('console=tty0 rdinit=/tinux-init panic=5 tinux.ufs=board'
                + UFS_FLAGS)
        if mode == 'capacity-rescue':
            opts += ' tinux.rescue=1'
    elif mode in BOARD_MODES:
        opts = CMDLINE.replace('ttyAMA0', 'tty0')
        if mode == 'capacity-debian':
            opts += KEY_FLAGS
        elif mode == 'capacity-console':
            opts = opts.replace('show_status=1', 'show_status=0')
            opts = opts.replace('journal+console', 'journal')
            opts += CONSOLE_FLAGS + ' loglevel=3'
    if len(opts.encode()) > 1023 or '\n' in opts:
        raise ValueError('Invalid menu command line')
    return (
        'MENU TITLE Tinux LAB ONLY\n'
        f'TIMEOUT {timeout}\nDEFAULT {default}\n'
        'LABEL android\n  ANDROID /android/Image\n'
        'LABEL linux\n  LINUX /linux/Image.gz\n'
        '  FDT /linux/board.dtb\n  INITRD /linux/initramfs\n'
        f'  APPEND {opts}\n'
    ).encode()


def pack(args: argparse.Namespace, dtb: Path) -> bytes:
    kernel, version = v4(args.stock.read_bytes())
    if not kernel.startswith(b'\x02\x21\x4c\x18'):
        raise ValueError('Expected the legacy LZ4 factory kernel')
    android = args.out / 'android.Image'
    android.write_bytes(kernel)
    conf = args.out / 'extlinux.conf'
    conf.write_bytes(config(args.mode))
    paths = [conf, android, args.kernel, dtb, args.initrd]
    files = {k: p.read_bytes() for k, p in zip(NAMES, paths, strict=True)}
    address = 0x40000000 if args.mode in BOARD_MODES else 0x40200000
    image = args.out / 'lab-only.img'
    cmd = [sys.executable, '-I', '-B', args.packer, '--loader', args.loader,
           '--conf', conf, '--android-boot', args.stock, '--out', image,
           '--load-addr', hex(address)]
    for name, path in zip(NAMES[1:], paths[1:], strict=True):
        cmd.extend(['--file', f'{name}={path}'])
    subprocess.run(cmd, stdout=subprocess.PIPE, check=True, timeout=60)
    blob = image.read_bytes()
    raw = audit(blob, args.loader.read_bytes(), files, version, address)
    print('PASS capacity and payload checks:', len(blob), 'bytes packed,',
          PARTITION - len(blob), 'spare,', len(raw), 'unpacked,',
          FDT_ADDR - address - align(len(raw), 65536), 'before LK FDT',
          flush=True)
    return raw


def virt_board(args: argparse.Namespace) -> tuple[list[str], Path, Path]:
    """Generate the matching virtual board and a synthetic boot ROM input."""
    dtb, lk = args.out / 'virt.dtb', args.out / 'lk.dtb'
    machine = 'virt,accel=hvf'
    command = [
        'qemu-system-aarch64', '-machine', machine, '-cpu', 'host',
        '-m', '3072', '-smp', '1', '-nodefaults', '-no-reboot',
        '-display', 'none', '-monitor', 'none', '-serial', 'stdio',
        '-nic', 'none',
    ]
    dump = command.copy()
    dump[2] += f',dumpdtb={dtb}'
    subprocess.run(dump, check=True, stdin=subprocess.DEVNULL, timeout=10)
    lk.write_bytes(dtb.read_bytes())
    root = subprocess.check_output(['fdtget', '-l', lk, '/']).splitlines()
    if b'reserved-memory' not in root:
        subprocess.run(['fdtput', '-c', lk, '/reserved-memory'], check=True)
    mode = '02000000' if args.mode == 'recovery' else '0'
    subprocess.run(['fdtput', '-t', 'x', lk, '/chosen', 'atag,boot',
                    '0', '0', mode, '0'], check=True)
    opts = 'earlycon=pl011,mmio32,0x9000000 console=ttyAMA0 panic=1'
    if args.lk_layout:
        opts += ' bootconfig'
    subprocess.run(['fdtput', '-t', 's', lk, '/chosen', 'bootargs', opts],
                   check=True)
    return command, dtb, lk


def baseline(args: argparse.Namespace, cmd: list[str], lk: Path) -> str:
    """Direct QEMU kernel loading with the same synthetic LK ramdisk."""
    compressed, _ = v4(args.stock.read_bytes())
    raw = subprocess.check_output(['lz4', '-qdc'], input=compressed, timeout=20)
    if raw[56:60] != b'ARM\x64':
        raise ValueError('Expected the stock AArch64 kernel')
    kernel = args.out / 'control.Image'
    kernel.write_bytes(raw)
    opts = subprocess.check_output(
        ['fdtget', '-t', 's', lk, '/chosen', 'bootargs'], text=True).strip()
    log = args.out / 'control.log'
    direct = [*cmd, '-kernel', kernel, '-dtb', lk, '-append', opts]
    with log.open('xb') as stream:
        try:
            subprocess.run(direct, stdin=subprocess.DEVNULL, stdout=stream,
                           stderr=subprocess.STDOUT, timeout=12)
        except subprocess.TimeoutExpired:
            pass  # The serial evidence below is mandatory even on timeout.
    report = log.read_bytes()
    if (b'[titan2-boot]' in report
            or b'Linux version 6.1.145-android14-' not in report
            or b'Load bootconfig: 17 bytes 3 nodes' not in report):
        raise RuntimeError('Unexpected direct kernel control. See control.log')
    return check_first_stage(report)


def exercise(args: argparse.Namespace) -> None:
    cmd, tree, lk = virt_board(args)
    if args.stock_ramdisks:
        layout = 'lk' if args.lk_layout else 'compact'
        spec = inject(args.stock_ramdisks, lk, args.mode, args.stock_sha256,
                      layout)
        cmd.extend(['-device', spec])
    control = cmd.copy()
    raw = args.out / 'virt.pack'
    raw.write_bytes(pack(args, tree))
    cmd.extend([
        '-device', f'loader,file={raw},addr=0x40200000,force-raw=on',
        '-device', f'loader,file={lk},addr=0x47c80000,force-raw=on',
        '-device', 'loader,addr=0x40200000,cpu-num=0',
    ])
    log = args.out / 'serial.log'
    local = args.mode == 'local'
    linux = args.mode == 'linux'
    data = payload(args.rootfs, False) if linux else b''
    tx, rx = socket.socketpair()
    with tx, rx, log.open('xb') as output:
        fd = rx.fileno()
        if linux:
            cmd.extend([
                '-device', 'virtio-serial-pci',
                '-chardev', f'socket,id=stream,fd={fd}',
                '-device', 'virtserialport,chardev=stream,name=tinux.stream',
            ])
        with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=output,
                              stderr=subprocess.STDOUT,
                              pass_fds=(fd,) if linux else ()) as vm:
            rx.close()
            try:
                if args.wire:
                    tx.setblocking(False)
                    transfer(tx.fileno(), data, args.rootfs_sha256)
                elif linux:
                    send_acm(tx, data, 'ok')
                result = vm.wait(timeout=140 if linux else 45 if local else 12)
            except subprocess.TimeoutExpired:
                if linux or local:
                    raise
                # Bound the observation window for Android on virt.
                result = None
            finally:
                if vm.poll() is None:
                    vm.kill()
    report = log.read_bytes()
    check_handoff(report, args.mode)
    if local:
        if result != 0:
            raise RuntimeError('Local test failed to shut down')
        check_ram_log(report, 'local', pinned=True)
        print('PASS simulated menu through initramfs without a data port')
        return
    if linux:
        if result != 0:
            raise RuntimeError('VM did not shut down normally')
        if args.wire:
            check_evidence(report, 'ok')
        else:
            check_ram_log(report, 'ok', pinned=True)
            check_acm_log(report, 'ok', len(data))
        check_file(args.rootfs, args.rootfs_sha256)
    if linux:
        print('PASS simulated menu through USB to Debian systemd')
    elif args.stock_ramdisks:
        if args.lk_layout and b'Load bootconfig: 17 bytes 3 nodes' not in report:
            raise RuntimeError('Missing synthetic LK bootconfig')
        stop = check_first_stage(report)
        print('Observed Android first-stage init in QEMU.')
        print('Stopped in aee_hangdet', stop, 'before Android or recovery.')
        if args.control:
            print('Direct factory control stopped in aee_hangdet',
                  baseline(args, control, lk))
    else:
        print('Verified factory kernel entry only. Android did not boot.')
        if b'VFS: Unable to mount root fs' in report:
            print('Expected stop in VM without Android root filesystem.')


def check_first_stage(report: bytes) -> str:
    """Check this particular partial replay. A different stop needs review."""
    if b'VFS: Unable to mount root fs' in report:
        raise RuntimeError('Android ramdisks did not reach init')
    for event in (b'Freeing initrd memory:', b'Run /init as init process',
                  b'init: init first stage started!',
                  b'init: Loading module /lib/modules/aee_hangdet.ko'):
        if event not in report:
            raise RuntimeError('Android replay changed. Inspect serial.log')
        report = report.split(event, 1)[1]
    trace, panic, _ = report.partition(b'Kernel panic')
    for line in trace.splitlines():
        if not panic or b'[aee_hangdet]' not in line:
            continue
        if b'pc : readl+' in line:
            return 'readl'
        if b'lr : kwdt_thread+' in line and b'pc : __arm_smccc_smc+' in trace:
            return 'kwdt_thread'
    raise RuntimeError('Unrecognized Android stop. Inspect serial.log')


def check_handoff(report: bytes, mode: str) -> None:
    linux = mode in ('linux', 'local')
    target = b'Linux' if linux else b'Android'
    other = b'Android' if linux else b'Linux'
    version = b'7.2.0 ' if linux else b'6.1.145-android14-'
    boot_mode = b'0x2' if mode == 'recovery' else b'0x0'
    sequence = [
        b'[titan2-boot] stage 2 alive',
        b'[titan2-boot] entries from config: 0x2',
        b'[titan2-boot] UFS not enabled in the pack',
        b'[titan2-boot] LK boot mode ' + boot_mode + b'\n',
        b'[titan2-boot] entry ' + target.lower() + b' from pack',
        b'[titan2-boot] starting ' + target,
        b'Linux version ' + version,
    ]
    clean = report.replace(b'\r', b'')
    if b'starting ' + other in clean:
        raise RuntimeError('Mixed handoff paths')
    for token in sequence:
        if token not in clean:
            raise RuntimeError('Incomplete menu evidence. See serial.log')
        clean = clean.split(token, 1)[1]


def run(args: argparse.Namespace) -> None:
    root = Path(__file__).resolve().parents[1]
    args.out = args.out.resolve()
    if root in (args.out, *args.out.parents) or ',' in str(args.out):
        raise ValueError('Choose an external directory without commas')
    if args.control and not args.lk_layout:
        raise ValueError('Direct control requires the LK layout')
    if args.lk_layout and not args.stock_ramdisks:
        raise ValueError('LK layout requires stock ramdisks')
    if args.mode in ('local', 'capacity-local') and (
            args.rootfs or args.rootfs_sha256):
        raise ValueError('Local mode does not consume a root filesystem')
    if args.wire and args.mode != 'linux':
        raise ValueError('USB test requires Linux mode')
    if args.stock_ramdisks:
        folder = args.stock_ramdisks.resolve(strict=True)
        if root in (folder, *folder.parents) or args.mode not in (
                'android', 'recovery'):
            raise ValueError('Use external stock images in Android modes')
        args.stock_ramdisks = folder
    check_file(args.packer, PACKER)
    for key in ('stock', 'kernel', 'initrd', 'loader', 'dtb', 'rootfs'):
        path = getattr(args, key)
        digest = getattr(args, key + '_sha256')
        if path or digest or key != 'rootfs' or args.mode == 'linux':
            if not path or not digest:
                raise ValueError(f'Provide {key} and its expected SHA-256')
            path = path.resolve(strict=True)
            if root in path.parents:
                raise ValueError('Keep images outside the project')
            check_file(path, digest)
            setattr(args, key, path)
    args.out.mkdir(mode=0o700)
    os.environ['TMPDIR'] = str(args.out)
    storage = args.mode in ('capacity-ufs', 'capacity-rescue')
    verify_board(args.dtb, 'okay' if storage else 'disabled')
    if args.mode in BOARD_MODES:
        pack(args, args.dtb)
    else:
        exercise(args)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=MODES)
    parser.add_argument('out', type=Path)
    parser.add_argument('--wire', action='store_true')
    parser.add_argument('--stock-ramdisks', type=Path)
    parser.add_argument('--lk-layout', action='store_true')
    parser.add_argument('--control', action='store_true')
    parser.add_argument('--packer', type=Path, required=True)
    for key in ('stock', 'kernel', 'initrd', 'loader', 'dtb', 'rootfs'):
        parser.add_argument('--' + key, type=Path)
        parser.add_argument('--' + key + '-sha256')
    os.umask(0o077)
    run(parser.parse_args())
