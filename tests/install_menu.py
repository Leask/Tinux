"""Exercise two Linux entries through the pinned virtual Titan 2 loader."""

import argparse
import gzip
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from boot_ram import check_file  # noqa: E402
from menu_lab import (  # noqa: E402
    LINUX_NAMES, PACKER, PARTITION, UFS_FLAGS, audit, virt_board,
)
from ufs_inventory import require  # noqa: E402

COMMON = 'console=ttyAMA0 panic=1 tinux.ufs=pci '
SYSTEMD = (COMMON + 'rdinit=/tinux-boot tinux.lab=boot noresume '
           'systemd.gpt_auto=0 systemd.show_status=0 '
           'systemd.run_success_action=poweroff '
           'systemd.run_failure_action=poweroff ')
DISK = SYSTEMD + 'systemd.run="/bin/sh /run/install-check check"'
DETACH = SYSTEMD + 'systemd.run="/bin/sh /run/install-check detach"'
RESCUE = COMMON + 'rdinit=/tinux-init tinux.rescue=1' + UFS_FLAGS


def menu(default: str) -> bytes:
    """No Android kernel or installer. TIMEOUT 0 selects without a keypad."""
    require(default in ('debian', 'rescue'), 'invalid lab default')
    lines = ['MENU TITLE Tinux QEMU', 'UFS off', 'TIMEOUT 0',
             'DEFAULT ' + default]
    for label, flags in (('debian', DISK), ('rescue', RESCUE)):
        lines.extend(['LABEL ' + label, f'  LINUX /{label}/Image.gz',
                      '  FDT /linux/board.dtb', '  INITRD /linux/initramfs',
                      '  APPEND ' + flags])
    return ('\n'.join(lines) + '\n').encode('ascii')


def menus(args: argparse.Namespace, out: Path) -> list[str]:
    """Pack, unpack and verify both test defaults with the same inputs."""
    check_file(args.packer, PACKER)
    check_file(args.loader, args.loader_sha256)
    control = argparse.Namespace(out=out, mode='linux', lk_layout=False)
    cmd, dtb, _ = virt_board(control)
    paths = [out / 'debian.gz', out / 'rescue.gz', dtb, out / 'disk.img']
    for dest, kernel in zip(paths[:2], (args.disk_kernel, args.kernel)):
        dest.write_bytes(gzip.compress(kernel.read_bytes(), mtime=0))
    for default in ('debian', 'rescue'):
        conf = out / f'{default}.conf'
        conf.write_bytes(menu(default))
        image = out / f'{default}.boot'
        source = [conf, *paths]
        files = {name: path.read_bytes()
                 for name, path in zip(LINUX_NAMES, source, strict=True)}
        address = 0x40200000
        pack = [sys.executable, '-I', '-B', args.packer,
                '--loader', args.loader, '--conf', conf, '--out', image,
                '--load-addr', hex(address)]
        for name, path in zip(LINUX_NAMES[1:], paths, strict=True):
            pack.extend(['--file', f'{name}={path}'])
        subprocess.run(pack, check=True, stdout=subprocess.PIPE, timeout=60)
        blob = image.read_bytes()
        require(len(blob) + 65536 <= PARTITION, 'no AVB headroom')
        raw = audit(blob, args.loader.read_bytes(), files, 0, address)
        (out / f'{default}.pack').write_bytes(raw)
        print('Menu', default, len(blob), 'bytes', flush=True)
    return cmd


def replay(cmd: list[str], out: Path, port: str | None) -> list[str]:
    name = 'rescue' if port else 'debian'
    raw, lk = out / (name + '.pack'), out / 'lk.dtb'
    args = cmd + [
        '-device', f'loader,file={raw},addr=0x40200000,force-raw=on',
        '-device', f'loader,file={lk},addr=0x47c80000,force-raw=on',
        '-device', 'loader,addr=0x40200000,cpu-num=0',
    ]
    if port:
        args.extend([
            '-device', 'virtio-serial-pci', '-chardev', port,
            '-device', 'virtserialport,chardev=stream,name=tinux.stream',
        ])
    return args
