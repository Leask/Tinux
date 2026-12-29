"""Compare a private Titan 2 menu pair with this checkout, entirely offline."""

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boot_ram import check_file  # noqa: E402
from crypt_menu import menu, verify_pair  # noqa: E402
from menu_lab import LINUX_NAMES, PARTITION, audit, v4  # noqa: E402
from preflight_menu import BOARD  # noqa: E402
from ufs_inventory import require  # noqa: E402


def check_prefix(image: bytes, signed: bytes) -> None:
    """Check payload provenance only. AVB verification is a separate step."""
    require(len(signed) == PARTITION and signed.startswith(image),
            'boot.img differs from menu.img')


def check(args: argparse.Namespace) -> None:
    pair = args.pair
    check_file(args.loader, BOARD)
    _, version = v4(args.stock.read_bytes())
    base = (pair / 'rescue/receiver.img').read_bytes()
    disk = (pair / 'disk/initrd').read_bytes()
    install = (pair / 'install/initrd').read_bytes()
    verify_pair(base, disk, install, False)

    kernels = (args.disk_kernel.read_bytes(), args.kernel.read_bytes())
    dtb = args.dtb.read_bytes()
    loader = args.loader.read_bytes()
    for role, initrd in (('disk', disk), ('install', install)):
        folder = pair / role
        files = (menu(False, role == 'install'), *kernels, dtb, initrd)
        expected = dict(zip(LINUX_NAMES, files, strict=True))
        image = (folder / 'menu.img').read_bytes()
        require(len(image) + 65536 <= PARTITION, 'no AVB headroom')
        audit(image, loader, expected, version, 0x40000000)
        boot = folder / 'boot.img'
        if args.signed or boot.exists():
            check_prefix(image, boot.read_bytes())
            print(role, 'boot.img payload matches (AVB not checked)')
    print('Both board menus and encrypted scripts match')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for option in ('pair', 'loader', 'kernel', 'disk-kernel', 'dtb', 'stock'):
        cli.add_argument('--' + option, type=Path, required=True)
    cli.add_argument('--signed', action='store_true',
                     help='require matching payloads in both boot.img files')
    try:
        check(cli.parse_args())
    except (OSError, ValueError) as exc:
        cli.exit(1, f'Pair check failed: {exc}\n')
