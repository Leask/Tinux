"""Pack a private manual-only disk check and inventory-only USB rescue."""

import argparse
from pathlib import Path
import subprocess
import sys

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from boot_ram import check_file, extend  # noqa: E402
from menu_lab import (  # noqa: E402
    DISPLAY_NAMES, GAUGE_NAMES, LINUX_NAMES, PACKER, PARTITION, RAM_NAMES,
    UFS_FLAGS,
    audit, v4, virt_board,
)
from titan2_dtb import verify_board  # noqa: E402
from ufs_inventory import Inputs, SECTOR, require, verified_gpt  # noqa: E402
from ufs_receiver import build, options  # noqa: E402

# Reviewed manual-only builds from menu_policy.py. Keep these pins separate
# so an emulated keypad can never be selected for the physical board.
BOARD = '56a7496beec9d819b94b67c301c7bd34f0442e61e6911ae525809f1375c2f2a0'
VIRT = 'c1ec507f33bb907855a44079885132282f0f65f2861d661f3a11d16258dd9d71'


def menu(virtual: bool) -> bytes:
    """Use immediate and timed defaults to exercise both disabled paths."""
    base = ('console=ttyAMA0 tinux.ufs=pci panic=1' if virtual else
            'console=tty0 tinux.ufs=board panic=5')
    entries = (
        ('debian', 'Debian (check only)',
         'rdinit=/tinux-preflight noresume loglevel=4'),
        ('rescue', 'USB Rescue',
         'rdinit=/tinux-init tinux.rescue=1' + UFS_FLAGS),
    )
    lines = ['MENU TITLE Tinux PREFLIGHT', 'UFS off', 'DEFAULT debian',
             'TIMEOUT 0' if virtual else 'TIMEOUT 200']
    for label, title, params in entries:
        lines.extend([f'LABEL {label}', f'  MENU LABEL {title}',
                      f'  LINUX /{label}/Image.gz', '  FDT /linux/board.dtb',
                      '  INITRD /linux/initramfs', f'  APPEND {base} {params}'])
    return ('\n'.join(lines) + '\n').encode('ascii')


def profile(backup: Path, digest: str) -> dict[str, bytes]:
    """Use only ranges checked against both GPT copies and both reads."""
    layout, rows = verified_gpt(backup, Inputs())
    require(layout.userdata is not None, 'missing userdata')
    fragments = ''.join(
        f'{row["lba"]} {row["bytes"] // SECTOR} {row["sha256"]}\n'
        for row in rows)
    return {
        'tinux-disk-config': f'{digest} {layout.userdata}\n'.encode(),
        'tinux-gpt': fragments.encode(),
    }


def assemble(args: argparse.Namespace, *, virtual: bool) -> list[str]:
    """Build one receiver and audit the complete, unsigned v4 container."""
    check_file(args.packer, PACKER)
    check_file(args.loader, VIRT if virtual else BOARD)
    for key in ('disk_kernel', 'disk_config', 'kernel', 'readonly'):
        check_file(getattr(args, key), getattr(args, key + '_sha256'))
    guard = args.readonly.read_bytes()
    require(guard[:6] == b'\x7fELF\x02\x01' and guard[18:20] == b'\xb7\0'
            and b'swap-active' in guard and b'lab-open' not in guard
            and b'preflight' in guard, 'wrong read-only guard')
    config = args.disk_config.read_text().splitlines()
    for opt in ('BTRFS_FS', 'SWAP', 'ARM64_4K_PAGES', 'SCSI_UFSHCD',
                'SCSI_UFS_MEDIATEK', 'PHY_MTK_UFS', 'BLK_DEV_SD',
                'EFI_PARTITION', 'IKCONFIG_PROC'):
        require(f'CONFIG_{opt}=y' in config, 'incomplete disk kernel')
    for opt in ('BLK_DEV_BSG', 'SCSI_UFS_BSG', 'CHR_DEV_SG', 'RPMB', 'MD',
                'MTD', 'MMC', 'ZRAM', 'HIBERNATION', 'BLK_DEV_NBD',
                'BLK_DEV_RAM', 'USB_DUMMY_HCD', 'USB_ACM'):
        require(all(f'CONFIG_{opt}={v}' not in config for v in 'ym'),
                'unsafe disk kernel')
    files = profile(args.backup, args.disk_config_sha256)
    files.update({'tinux-preflight': (TOOLS / 'preflight.sh').read_bytes(),
                  'tinux-readonly': guard})
    build(args, virtual=virtual, rescue='inventory')
    out = args.out
    initrd = out / 'shared.img'
    extend(out / 'receiver.img', initrd, files)
    return pack(args, out, initrd, menu(virtual), virtual, 'preflight')


def pack(args: argparse.Namespace, out: Path, initrd: Path, content: bytes,
         virtual: bool, stem: str = 'menu', *,
         gauge: Path | None = None,
         simple: Path | None = None,
         ram: Path | None = None) -> list[str]:
    conf = out / 'extlinux.conf'
    conf.write_bytes(content)
    image = out / (stem + '.img')
    pack = [sys.executable, '-I', '-B', args.packer, '--loader', args.loader,
            '--conf', conf, '--out', image]
    if virtual:
        control = argparse.Namespace(out=out, mode='linux', lk_layout=False)
        cmd, dtb, _ = virt_board(control)
        address, version = 0x40200000, 0
    else:
        check_file(args.stock, args.stock_sha256)
        check_file(args.dtb, args.dtb_sha256)
        verify_board(args.dtb, 'okay')
        _, version = v4(args.stock.read_bytes())
        pack.extend(['--android-boot', args.stock])
        cmd, dtb, address = [], args.dtb, 0x40000000
    pack.extend(['--load-addr', hex(address)])
    paths = [conf, args.disk_kernel, args.kernel, dtb, initrd]
    names = LINUX_NAMES
    if gauge is not None:
        require(not virtual, 'board gauge in a virtual menu')
        paths.append(gauge)
        names = GAUGE_NAMES
    if simple is not None:
        require(gauge is not None and not virtual, 'missing native display')
        paths.append(simple)
        names = DISPLAY_NAMES
    if ram is not None:
        require(gauge is not None and simple is None and not virtual,
                'RAM test needs the native board profile')
        paths.append(ram)
        names = RAM_NAMES
    for name, path in zip(names[1:], paths[1:], strict=True):
        pack.extend(['--file', f'{name}={path}'])
    expected = {k: p.read_bytes()
                for k, p in zip(names, paths, strict=True)}
    subprocess.run(pack, check=True, stdout=subprocess.PIPE, timeout=60)
    blob = image.read_bytes()
    require(len(blob) + 65536 <= PARTITION, 'no AVB headroom')
    raw = audit(blob, args.loader.read_bytes(), expected, version, address)
    if virtual:
        (out / (stem + '.pack')).write_bytes(raw)
    print('Verified dual menu', len(blob), 'bytes', flush=True)
    return cmd


def parser(virtual: bool) -> argparse.ArgumentParser:
    cli = options()
    cli.description = __doc__
    for arg in ('loader', 'packer'):
        cli.add_argument('--' + arg, type=Path, required=True)
    keys = ['disk-kernel', 'disk-config', 'kernel', 'readonly']
    if not virtual:
        cli.add_argument('--backup', type=Path, required=True)
        keys.extend(['stock', 'dtb'])
    for arg in keys:
        cli.add_argument('--' + arg, type=Path, required=True)
        cli.add_argument('--' + arg + '-sha256', required=True)
    return cli


if __name__ == '__main__':
    assemble(parser(False).parse_args(), virtual=False)
