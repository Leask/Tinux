"""Offline encrypted Titan 2 installer and permanent disk / RAM menu pair."""

import argparse
from pathlib import Path
import re
import secrets
import sys
import tarfile
import uuid

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from boot_ram import check_file, extend, newc  # noqa: E402
from menu_lab import PACKER, UFS_FLAGS  # noqa: E402
from preflight_menu import BOARD, VIRT, pack, profile  # noqa: E402
from recovery_audit import scan  # noqa: E402
from ufs_inventory import Inputs, baseline, require  # noqa: E402
from ufs_receiver import build, options  # noqa: E402
from usb_wire import sha, validate_hash  # noqa: E402

COMMON = {'tinux-crypt': 'crypt_init.sh', 'tinux-device': 'crypt_device.sh',
          'tinux-usb-login': 'usb_login.sh', 'tinux-usb.service': 'tinux-usb.service'}
INSTALL = {'tinux-stage': 'crypt_install.sh',
           'tinux-input': 'crypt_input.sh',
           'tinux-format': 'crypt_format.sh',
           'tinux-provision': 'provision_root.sh'}
INSTALL_ONLY = set(INSTALL) | {
    'tinux-erase-manifest', 'tinux-ticket', 'tinux-permit', 'tinux-zero',
}


def scripts(names: dict[str, str]) -> dict[str, bytes]:
    return {name: (TOOLS / path).read_bytes() for name, path in names.items()}


def extension(base: bytes, image: bytes) -> dict[str, bytes]:
    """Read just the canonical, regular-file archive appended by extend."""
    prefix = base + bytes(-len(base) % 4)
    require(bool(base) and image.startswith(prefix), 'wrong rescue prefix')
    archive = image[len(prefix):]
    files = {name.decode('ascii'): data
             for name, data in scan(archive, None).items()}
    require(newc(files) == archive, 'noncanonical encrypted extension')
    return files


def verify_pair(base: bytes, disk: bytes, install: bytes, virtual: bool) -> None:
    """Catch stale installer scripts and accidental mixing of two builds."""
    run = extension(base, disk)
    setup = extension(base, install)
    require(not INSTALL_ONLY.intersection(run), 'installer in disk boot')
    require(set(setup) == set(run) | INSTALL_ONLY, 'wrong installer files')
    require({'tinux-target', 'tinux-gpt', 'tinux-luks'} <= set(run),
            'missing disk identity')
    require(all((name in run) == virtual
                for name in ('tinux-virtual', 'tinux-check')), 'wrong profile')
    require(all(setup[name] == data for name, data in run.items()),
            'mixed encrypted pair')
    check_reader(run.get('tinux-gpt-dd', b''))
    for name, expected in scripts(COMMON | INSTALL).items():
        require(setup.get(name) == expected, f'stale or missing {name}')


def check_reader(data: bytes) -> None:
    """Check format only. Trust comes from the pinned builder archive."""
    require(data[:6] == b'\x7fELF\x02\x01' and data[18:20] == b'\xb7\0'
            and b'GNU coreutils' in data and b'iflag=FLAGS' in data,
            'expected Debian arm64 coreutils dd for GPT reads')


def early_tools(path: Path) -> dict[str, bytes]:
    """Accept only the signed-package builder's ARM64 executables and libraries."""
    result = {}
    with tarfile.open(path, 'r:') as archive:
        for item in archive:
            require(item.isfile() and 0 < item.size < 8 << 20 and
                    item.name not in result and re.fullmatch(
                        r'usr/(bin/dd|sbin/cryptsetup|lib/(aarch64-linux-gnu/)?'
                        r'[\w.+-]+\.so[.\d]*)', item.name), 'crypto archive')
            data = archive.extractfile(item).read()
            require(data[:6] == b'\x7fELF\x02\x01' and
                    data[18:20] == b'\xb7\0', 'expected ARM64')
            result[item.name] = data
    require('usr/sbin/cryptsetup' in result and
            'usr/lib/ld-linux-aarch64.so.1' in result, 'missing unlock tools')
    reader = result.pop('usr/bin/dd', b'')
    check_reader(reader)
    result['tinux-gpt-dd'] = reader
    return result


def menu(virtual: bool, install: bool) -> bytes:
    base = ('console=ttyAMA0 tinux.ufs=pci panic=1' if virtual else
            'console=tty0 tinux.ufs=board panic=5')
    stage = 'install' if install else 'disk'
    title = 'ERASE userdata and install' if install else 'Debian 13'
    flags = f'{base} rdinit=/tinux-crypt noresume tinux.stage={stage}'
    flags += ' systemd.gpt_auto=0 systemd.show_status=0 loglevel=4'
    if virtual and not install:
        flags += (' systemd.show_status=1 systemd.log_target=console'
                  ' systemd.default_device_timeout_sec=15s'
                  ' systemd.mask=serial-getty@ttyAMA0.service'
                  ' systemd.run="/bin/sh /run/install-check check"'
                  ' systemd.run_success_action=poweroff'
                  ' systemd.run_failure_action=poweroff')
    rescue = base + ' rdinit=/tinux-init tinux.rescue=1' + UFS_FLAGS
    lines = ['MENU TITLE Tinux', 'UFS off', 'TIMEOUT 200',
             'DEFAULT rescue' if install else 'DEFAULT debian']
    for label, name, params in (('debian', title, flags),
                                ('rescue', 'USB Rescue', rescue)):
        lines.extend([f'LABEL {label}', f'  MENU LABEL {name}',
                      f'  LINUX /{label}/Image.gz', '  FDT /linux/board.dtb',
                      '  INITRD /linux/initramfs', f'  APPEND {params}'])
    return ('\n'.join(lines) + '\n').encode('ascii')


def device_files(args: argparse.Namespace, virtual: bool) -> dict[str, bytes]:
    check_file(args.packer, PACKER)
    check_file(args.loader, VIRT if virtual else BOARD)
    for key in ('kernel', 'disk_kernel', 'disk_config', 'crypto',
                'window', 'setup', 'install_wire'):
        check_file(getattr(args, key), getattr(args, key + '_sha256'))
    config = set(args.disk_config.read_text().splitlines())
    for opt in ('ARM64_4K_PAGES', 'BTRFS_FS', 'SWAP', 'MD', 'BLK_DEV_DM',
                'DM_CRYPT', 'CRYPTO_XTS', 'SCSI_UFS_MEDIATEK', 'USB_MTU3',
                'CONFIGFS_FS', 'USB_CONFIGFS_ACM'):
        require(f'CONFIG_{opt}=y' in config, 'missing disk kernel capability')
    for opt in ('BLK_DEV_MD', 'HIBERNATION', 'BLK_DEV_BSG', 'SCSI_UFS_BSG',
                'CHR_DEV_SG', 'MMC', 'MTD', 'USB_DUMMY_HCD', 'USB_ACM'):
        require(all(f'CONFIG_{opt}={v}' not in config for v in 'ym'),
                'unsafe disk kernel')
    guard = args.window.read_bytes()
    tag = b'virtual-window' if virtual else b'board-window'
    require(tag in guard and b'target-open' in guard and
            b'lab-open' not in guard, 'wrong guard')
    require(b'target-open' not in args.lock.read_bytes(), 'rescue guard')
    files = early_tools(args.crypto)
    files.update({'tinux-window': guard, 'tinux-setup': args.setup.read_bytes(),
                  'tinux-config': args.disk_config_sha256.encode()})
    files.update(scripts(COMMON))
    if virtual:
        files['tinux-virtual'] = b'pci\n'
        tests = TOOLS.parent / 'tests'
        files['tinux-check'] = ((tests / 'crypt_check.sh').read_bytes() +
                                (tests / 'install_check.sh').read_bytes())
    return files


def new_plan(backup: Path) -> dict[str, bytes]:
    disk = baseline(backup, Inputs())
    require(disk.userdata == 75, 'wrong userdata ordinal')
    start, end = disk.extents[74]
    plan = f'{uuid.uuid4()} {start} {end - start + 1} {disk.blocks}\n'
    return {
        'tinux-target': plan.encode(),
        'tinux-luks': str(uuid.uuid4()).encode(),
        'tinux-gpt': profile(backup, '0' * 64)['tinux-gpt'],
    }


def format_files(args: argparse.Namespace, token: bytes) -> dict[str, bytes]:
    validate_hash(args.ticket)
    validate_hash(args.install_root_sha256)
    require(args.ticket not in {sha(bytes(4096)), sha(b'\xff' * 4096)},
            'refuse a blank enrollment block')
    size = args.install_wire.stat().st_size
    require(4096 < size <= 256 << 20, 'install wire size')
    msg = f'{size} {args.install_root_sha256} {args.install_wire_sha256}\n'
    return {
        **scripts(INSTALL),
        'tinux-erase-manifest': msg.encode(),
        'tinux-ticket': args.ticket.encode(),
        'tinux-permit': sha(token).encode(),
        'tinux-zero': sha(bytes(4096)).encode(),
    }


def assemble(args: argparse.Namespace, virtual: bool) -> list[str]:
    """Build the permanent pair first. Never include a formatter there."""
    out = args.out.resolve()
    require(TOOLS.parent not in (out, *out.parents) and ',' not in str(out),
            'use a private work directory')
    out.mkdir(mode=0o700)
    files = device_files(args, virtual)
    files.update(new_plan(args.backup))
    rescue = argparse.Namespace(**vars(args))
    rescue.out = out / 'rescue'
    build(rescue, virtual=virtual, rescue='inventory')
    base = rescue.out / 'receiver.img'
    token = secrets.token_hex(32).encode()
    for install in (False, True):
        folder = out / ('install' if install else 'disk')
        folder.mkdir(mode=0o700)
        image = folder / 'initrd'
        items = dict(files)
        if install:
            items.update(format_files(args, token))
        extend(base, image, items)
        cmd = pack(args, folder, image, menu(virtual, install), virtual)
    verify_pair(base.read_bytes(), (out / 'disk/initrd').read_bytes(),
                (out / 'install/initrd').read_bytes(), virtual)
    with (out / 'permit').open('xb') as stream:
        stream.write(token)
    return cmd


def parser(virtual: bool) -> argparse.ArgumentParser:
    cli = options()
    cli.description = __doc__
    for key in ('packer', 'loader'):
        cli.add_argument('--' + key, type=Path, required=True)
    keys = ['disk-kernel', 'disk-config', 'kernel', 'setup', 'crypto',
            'window', 'install-wire']
    if not virtual:
        cli.add_argument('--backup', type=Path, required=True)
        cli.add_argument('--ticket', required=True)
        keys.extend(['stock', 'dtb'])
    for key in keys:
        cli.add_argument('--' + key, type=Path, required=True)
        cli.add_argument('--' + key + '-sha256', required=True)
    cli.add_argument('--install-root-sha256', required=True)
    return cli


if __name__ == '__main__':
    assemble(parser(False).parse_args(), False)
