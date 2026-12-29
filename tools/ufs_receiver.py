"""Assemble a private inventory or rescue receiver. No device or partition writes."""

import argparse
import os
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from boot_ram import (  # noqa: E402
    ROOT_SIZE, WIRE_LIMIT, binaries, check_file, extend,
)
from ufs_inventory import Inputs, Layout, RATIO, baseline, require  # noqa: E402
from usb_wire import sha, validate_hash  # noqa: E402


def geometry(disk: Layout, mode: str) -> bytes:
    """Private, geometry-only profile in GPT order and 512-byte units."""
    require(mode in ('board', 'pci') and len(disk.extents) == 77, 'profile')
    rows = [f'{mode} {disk.blocks * RATIO}']
    for start, end in disk.extents:
        rows.append(f'{start * RATIO} {(end - start + 1) * RATIO}')
    return ('\n'.join(rows) + '\n').encode('ascii')


def rescue_policy(disk: Layout, mode: str) -> bytes:
    """Only an explicit request can examine a pinned userdata partition."""
    if mode == 'inventory':
        return b'inventory\n'
    require(mode == 'inspect' and disk.userdata is not None and
            1 <= disk.userdata <= len(disk.extents), 'missing userdata')
    return f'{disk.userdata}\n'.encode('ascii')


def build(args: argparse.Namespace, *, virtual: bool = False,
          rescue: str | None = None) -> None:
    for key in ('wire', 'initrd', 'config', 'helpers', 'lock', 'out'):
        path = getattr(args, key).resolve()
        require(TOOLS.parent not in (path, *path.parents) and
                ',' not in str(path), 'use external inputs and output')
        setattr(args, key, path)
        if key != 'out':
            digest = getattr(args, key + '_sha256')
            validate_hash(digest)
            check_file(path, digest)
    validate_hash(args.root_sha256)
    disk = baseline(args.backup, Inputs())
    conf = args.config.read_text().splitlines()
    for opt in ('SCSI_UFSHCD', 'SCSI_UFS_MEDIATEK', 'PHY_MTK_UFS',
                'USB_MTU3', 'EFI_PARTITION', 'BLK_DEV_SD'):
        require(f'CONFIG_{opt}=y' in conf, 'missing board driver')
    for opt in ('BLK_DEV_BSG', 'CHR_DEV_SG', 'SCSI_UFS_BSG', 'SWAP', 'MD'):
        require(all(f'CONFIG_{opt}={v}' not in conf for v in 'ym'),
                'unsafe config')
    size = args.wire.stat().st_size
    require(4096 < size <= WIRE_LIMIT, 'wire size')
    require(0 < args.lock.stat().st_size <= 1 << 20, 'helper size')
    helper = args.lock.read_bytes()
    require(helper[:6] == b'\x7fELF\x02\x01' and helper[18:20] == b'\xb7\0'
            and sha(helper) == args.lock_sha256, 'arm64 lock helper')
    manifest = (f'{size} {ROOT_SIZE} {args.root_sha256} '
                f'{args.config_sha256} {args.wire_sha256}\n')
    files = binaries(args.helpers)
    files.update({
        'tinux-init': (TOOLS / 'ram_init.sh').read_bytes(),
        'tinux-ufs': helper,
        'tinux-layout': geometry(disk, 'pci' if virtual else 'board'),
        'tinux-service': (TOOLS / 'tinux-ufs.service').read_bytes(),
        'tinux-proof': (TOOLS / 'ufs_proof.sh').read_bytes(),
        'tinux-manifest': manifest.encode(),
    })
    if rescue is not None:
        require('CONFIG_BTRFS_FS=y' in conf and 'CONFIG_ARM64_4K_PAGES=y' in conf,
                'need built-in Btrfs and 4 KiB pages')
        for driver in ('USB_ACM', 'USB_DUMMY_HCD'):
            expected = (f'CONFIG_{driver}=y' if virtual else
                        f'# CONFIG_{driver} is not set')
            require(expected in conf, 'wrong USB controller profile')
        files['tinux-rescue'] = rescue_policy(disk, rescue)
        files['tinux-proof'] = (TOOLS / 'rescue.sh').read_bytes()
        if virtual:
            files['tinux-relay'] = (TOOLS / 'usb_relay.sh').read_bytes()
    if not virtual or rescue is not None:
        files['tinux-usb'] = (TOOLS / 'usb_target.sh').read_bytes()
    args.out.mkdir(mode=0o700)
    image = args.out / 'receiver.img'
    extend(args.initrd, image, files)
    print('Receiver', image.stat().st_size, sha(image.read_bytes()))


def options() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    parser.add_argument('--root-sha256', required=True)
    for arg in ('wire', 'initrd', 'config', 'helpers', 'lock'):
        parser.add_argument('--' + arg, type=Path, required=True)
        parser.add_argument('--' + arg + '-sha256', required=True)
    return parser


if __name__ == '__main__':
    os.umask(0o077)
    cli = options()
    cli.add_argument('--backup', type=Path, required=True)
    cli.add_argument('--rescue', choices=('inventory', 'inspect'))
    opts = cli.parse_args()
    build(opts, rescue=opts.rescue)
