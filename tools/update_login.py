"""Update a matching encrypted disk menu offline, with or without USB login."""

import argparse
import os
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from boot_ram import check_file, extend  # noqa: E402
from check_crypt_pair import check_prefix  # noqa: E402
from crypt_menu import (  # noqa: E402
    COMMON, INSTALL_ONLY, early_tools, extension, menu, scripts,
)
from menu_lab import LINUX_NAMES, PACKER, audit, v4  # noqa: E402
from preflight_menu import BOARD, pack  # noqa: E402
from ufs_inventory import require  # noqa: E402
from usb_wire import sha, validate_hash  # noqa: E402

# The predecessor is the encrypted disk init at 4e6859d. Reject a different
# boot path instead of silently replacing unrelated local changes.
PREVIOUS = '47748d14768f257e95fd9f21bf1a8b1ceb8f09575e083f34b7d601dfafecacbe'
# The same device script shipped on the pre-USB and manual USB menus.
OLD_DEVICE = 'e93ce3c78b319f4c56a225a87dc4dbae99ca10d73eeed5f53ae89de15958a3f3'
LOGIN = {'tinux-usb-login', 'tinux-usb.service'}


def upgrade(files: dict[str, bytes],
            tools: dict[str, bytes]) -> dict[str, bytes]:
    forbidden = INSTALL_ONLY | {'tinux-virtual', 'tinux-check', 'tinux-gpt-dd'}
    require(not forbidden.intersection(files), 'expected previous board disk')
    required = {'tinux-target', 'tinux-luks', 'tinux-gpt', 'tinux-window',
                'tinux-device', 'tinux-crypt', 'tinux-config', 'tinux-setup'}
    require(required <= files.keys(), 'incomplete disk identity')
    require(sha(files['tinux-device']) == OLD_DEVICE, 'device mismatch')
    current = scripts(COMMON)
    if LOGIN.intersection(files):
        require(all(files.get(k) == current[k] for k in LOGIN | {'tinux-crypt'}),
                'unexpected manual login menu')
    else:
        require(sha(files['tinux-crypt']) == PREVIOUS, 'unexpected disk init')
    # Keep all libraries and the existing unlock executable byte-identical.
    require('tinux-gpt-dd' in tools and all(files.get(k) == v
            for k, v in tools.items() if k != 'tinux-gpt-dd'),
            'different unlock tools or libraries')
    return files | current | {'tinux-gpt-dd': tools['tinux-gpt-dd']}


def build(args: argparse.Namespace) -> None:
    pair, out = args.pair.resolve(), args.out.resolve()
    for path in (pair, out):
        require(TOOLS.parent not in (path, *path.parents) and ',' not in str(path),
                'use a private workspace')
    require(pair not in out.parents, 'keep the known-good pair separate')
    check_file(args.loader, BOARD)
    check_file(args.packer, PACKER)
    for key in ('dtb', 'stock', 'kernel', 'disk_kernel'):
        check_file(getattr(args, key), getattr(args, key + '_sha256'))
    folder = args.source_disk.resolve() if args.source_disk else pair / 'disk'
    require(folder not in out.parents, 'keep the working disk menu separate')
    check_file(args.crypto, args.crypto_sha256)
    validate_hash(args.boot_sha256)
    signed = (folder / 'boot.img').read_bytes()
    require(sha(signed) == args.boot_sha256, 'wrong source boot image')
    original = (folder / 'menu.img').read_bytes()
    check_prefix(original, signed)
    base = pair / 'rescue/receiver.img'
    old = (folder / 'initrd').read_bytes()
    files = (menu(False, False), args.disk_kernel.read_bytes(),
             args.kernel.read_bytes(), args.dtb.read_bytes(), old)
    expected = dict(zip(LINUX_NAMES, files, strict=True))
    _, version = v4(args.stock.read_bytes())
    audit(original, args.loader.read_bytes(), expected, version, 0x40000000)
    prefix = base.read_bytes()
    new = upgrade(extension(prefix, old), early_tools(args.crypto))
    out.mkdir(mode=0o700)
    initrd = out / 'initrd'
    extend(base, initrd, new)
    require(extension(prefix, initrd.read_bytes()) == new, 'initrd mismatch')
    # pack also audits the new v4 payload, loader and remaining AVB space.
    pack(args, out, initrd, menu(False, False), False)
    print('Verified unsigned disk menu. Retain the matching original boot.img.')


if __name__ == '__main__':
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out', type=Path)
    for key in ('pair', 'loader', 'packer'):
        cli.add_argument('--' + key, type=Path, required=True)
    cli.add_argument('--boot-sha256', required=True)
    cli.add_argument('--source-disk', type=Path,
                     help='existing disk-only USB update instead of PAIR/disk')
    cli.add_argument('--crypto', type=Path, required=True)
    cli.add_argument('--crypto-sha256', required=True)
    for key in ('dtb', 'stock', 'kernel', 'disk-kernel'):
        cli.add_argument('--' + key, type=Path, required=True)
        cli.add_argument('--' + key + '-sha256', required=True)
    try:
        build(cli.parse_args())
    except (OSError, ValueError) as exc:
        cli.exit(1, f'Disk menu update failed: {exc}\n')
