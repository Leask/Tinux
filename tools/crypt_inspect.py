"""Build an offline LUKS inspection menu with independent inventory rescue."""

import argparse
from pathlib import Path
import sys
import uuid

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from boot_ram import check_file, extend  # noqa: E402
from crypt_menu import INSTALL_ONLY, early_tools, extension  # noqa: E402
from menu_lab import PACKER  # noqa: E402
from preflight_menu import (  # noqa: E402
    BOARD, VIRT, menu as preflight, pack, parser, profile,
)
from ufs_inventory import Inputs, baseline, require  # noqa: E402
from ufs_receiver import build  # noqa: E402


def inspection_menu(virtual: bool) -> bytes:
    cfg = preflight(virtual)
    require(cfg.count(b'rdinit=/tinux-preflight ') == 1 and
            cfg.count(b'DEFAULT debian\n') == 1, 'unexpected preflight')
    return (cfg.replace(b'Tinux PREFLIGHT', b'Tinux READ ONLY')
            .replace(b'DEFAULT debian\n', b'DEFAULT rescue\n')
            .replace(b'Debian (check only)', b'Inspect encrypted Debian')
            .replace(b'rdinit=/tinux-preflight ',
                     b'rdinit=/tinux-inspect tinux.inspect=1 '))


def identity(files: dict[str, bytes], extent: tuple[int, int, int],
             gpt: bytes, virtual: bool) -> dict[str, bytes]:
    """Never copy code, credentials or write helpers from an old boot."""
    require(not INSTALL_ONLY.intersection(files), 'use the disk initrd')
    require(('tinux-virtual' in files) == virtual, 'wrong platform')
    require(files.get('tinux-gpt') == gpt, 'different GPT')
    plan = files.get('tinux-target', b'')
    root = plan.partition(b' ')[0].decode('ascii')
    luks = files.get('tinux-luks', b'').decode('ascii')
    for label in (root, luks):
        require(str(uuid.UUID(label, version=4)) == label, 'invalid UUID')
    start, count, blocks = extent
    expected = f'{root} {start} {count} {blocks}\n'.encode()
    require(root != luks and plan == expected, 'different userdata extent')
    return {'tinux-gpt': gpt, 'tinux-target': plan, 'tinux-luks': luks.encode()}


def readonly_guard(data: bytes) -> None:
    require(data[:6] == b'\x7fELF\x02\x01' and data[18:20] == b'\xb7\0'
            and b'preflight' in data and b'swap-active' in data
            and b'target-open' not in data and b'lab-open' not in data,
            'expected preflight read-only helper')


def assemble(args: argparse.Namespace, virtual: bool) -> list[str]:
    check_file(args.packer, PACKER)
    check_file(args.loader, VIRT if virtual else BOARD)
    for key in ('disk_kernel', 'disk_config', 'kernel', 'readonly',
                'crypto', 'setup', 'disk_initrd'):
        check_file(getattr(args, key), getattr(args, key + '_sha256'))
    guard = args.readonly.read_bytes()
    readonly_guard(guard)
    config = set(args.disk_config.read_text().splitlines())
    for opt in ('BTRFS_FS', 'ARM64_4K_PAGES', 'SWAP', 'DM_CRYPT',
                'SCSI_UFS_MEDIATEK', 'USB_MTU3'):
        require(f'CONFIG_{opt}=y' in config, 'missing inspection capability')
    for opt in ('HIBERNATION', 'SCSI_UFS_BSG', 'BLK_DEV_BSG', 'CHR_DEV_SG'):
        require(not config.intersection({f'CONFIG_{opt}=m', f'CONFIG_{opt}=y'}),
                'unsafe disk configuration')

    build(args, virtual=virtual, rescue='inventory')
    base = args.out / 'receiver.img'
    disk = extension(base.read_bytes(), args.disk_initrd.read_bytes())
    layout = baseline(args.backup, Inputs())
    require(layout.userdata == 75, 'unexpected ordinal')
    first, last = layout.extents[74]
    extent = (first, last - first + 1, layout.blocks)
    gpt = profile(args.backup, args.disk_config_sha256)['tinux-gpt']
    files = identity(disk, extent, gpt, virtual)
    files.update(early_tools(args.crypto))
    files.update({
        'tinux-readonly': guard,
        'tinux-setup': args.setup.read_bytes(),
        'tinux-config': args.disk_config_sha256.encode(),
        'tinux-device': (TOOLS / 'crypt_device.sh').read_bytes(),
        'tinux-inspect': (TOOLS / 'inspect_init.sh').read_bytes(),
        'tinux-layout-check': (TOOLS / 'inspect_layout.sh').read_bytes(),
    })
    if virtual:
        files['tinux-virtual'] = b'pci\n'
    image = args.out / 'initrd'
    extend(base, image, files)
    actual = extension(base.read_bytes(), image.read_bytes())
    require(actual == files and not INSTALL_ONLY.intersection(actual)
            and 'tinux-window' not in actual and 'tinux-crypt' not in actual,
            'unexpected inspection archive')
    return pack(args, args.out, image, inspection_menu(virtual), virtual)


if __name__ == '__main__':
    cli = parser(False)
    cli.description = __doc__
    for name in ('disk-initrd', 'crypto', 'setup'):
        cli.add_argument('--' + name, type=Path, required=True)
        cli.add_argument('--' + name + '-sha256', required=True)
    assemble(cli.parse_args(), False)
