"""Offline Debian Wi-Fi update from the verified CPU scaling menu."""

import argparse
import gzip
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boot_ram import check_file, extend  # noqa: E402
from check_crypt_pair import check_prefix  # noqa: E402
from crypt_menu import extension  # noqa: E402
from menu_lab import GAUGE_NAMES, PACKER, audit, v4  # noqa: E402
from preflight_menu import BOARD, pack  # noqa: E402
from titan2_dtb import verify_board  # noqa: E402
from titan2_gauge import (  # noqa: E402
    GAUGE, PERFORMANCE, SENSORS, check_clusters, check_delta, check_disk,
    check_power, check_scaling_config, check_thermal, check_thermal_config,
    gauge_menu, read_property, tree,
)
from ufs_inventory import require  # noqa: E402
from usb_wire import sha  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WIFI = '/wifi@18400000'
CONN = '/soc@0/consys@18000000'


def validate_kernel(config: bytes, image: bytes) -> None:
    options = set(config.decode().splitlines())
    wifi = (ROOT / 'configs/titan2_wifi.config').read_text().splitlines()
    required = {item for item in wifi if item.startswith('CONFIG_')}
    required.update('CONFIG_' + k + '=y' for k in (
        'BTRFS_FS', 'DM_CRYPT', 'CRYPTO_XTS', 'SCSI_UFS_MEDIATEK',
        'USB_MTU3', 'USB_CONFIGFS_ACM', 'CONFIGFS_FS', 'SWAP', 'IKCONFIG_PROC',
        'SECURITY_SELINUX', 'ARM64_4K_PAGES', 'FW_LOADER'))
    require(required <= options, 'missing built-in disk or Wi-Fi support')
    forbidden = ('HIBERNATION', 'BLK_DEV_MD', 'BLK_DEV_BSG', 'MMC', 'MTD',
                 'SCSI_UFS_BSG', 'SCSI_UFS_CRYPTO', 'CHR_DEV_SG', 'RPMB',
                 'BLK_DEV_NVME', 'ZRAM', 'ZSWAP', 'USB_DUMMY_HCD', 'USB_ACM')
    require(not any(f'CONFIG_{key}={v}' in options
                    for key in forbidden for v in 'ym'), 'unexpected device')
    check_scaling_config(config)
    check_thermal_config(config)
    data = gzip.decompress(image)
    start = data.index(b'IKCFG_ST' + bytes.fromhex('1f8b08')) + 8
    end = data.index(b'IKCFG_ED', start)
    require(gzip.decompress(data[start:end]) == config, 'wrong embedded config')


def wifi_tree(path: Path, target: Path) -> bytes:
    verify_board(path, 'okay')
    check_power(path, 'disabled')
    check_thermal(path, 'disabled')
    check_clusters(path)
    for key, value in (
        ('compatible', 'mediatek,mt6878-wifi'),
        ('status', 'disabled'),
        ('titan2,lk-refs', 'memory-region'),
        ('titan2,lk-region-compatible', 'restricted-dma-pool'),
    ):
        require(read_property(path, WIFI, key) == value, 'wrong Wi-Fi DT')
    require(read_property(path, CONN, 'status') == 'disabled'
            and read_property(path, CONN, 'compatible')
            == 'mediatek,mt6878-6637-consys'
            and read_property(path, WIFI, 'mediatek,conninfra', 'x')
            == read_property(path, CONN, 'phandle', 'x')
            and read_property(path, '/bt@18800000', 'status') == 'disabled',
            'wrong connectivity wiring')
    # The upstream Wi-Fi target describes both devices but disables them.
    with target.open('xb') as stream:
        stream.write(path.read_bytes())
    for node in (GAUGE, *SENSORS, PERFORMANCE, CONN, WIFI):
        subprocess.run(['fdtput', '-t', 's', target, node, 'status', 'okay'],
                       check=True)
    check_delta(tree(path), tree(target), count=6)
    verify_board(target, 'okay')
    check_power(target, 'okay')
    check_thermal(target, 'okay', scaling=True)
    for node in (CONN, WIFI):
        require(read_property(target, node, 'status') == 'okay', 'Wi-Fi off')
    return target.read_bytes()


def update(args: argparse.Namespace) -> None:
    prior = args.source_disk
    out = args.out.resolve()
    for parent in (ROOT, prior.resolve(), args.pair.resolve()):
        require(parent not in (out, *out.parents), 'use a new private directory')
    check_file(args.loader, BOARD)
    check_file(args.packer, PACKER)
    for name in ('stock', 'dtb', 'kernel', 'disk_kernel', 'disk_config',
                 'wifi_kernel', 'wifi_config', 'wifi_dtb'):
        check_file(getattr(args, name), getattr(args, name + '_sha256'))
    check_file(prior / 'boot.img', args.boot_sha256)
    old = (prior / 'menu.img').read_bytes()
    check_prefix(old, (prior / 'boot.img').read_bytes())
    loader = args.loader.read_bytes()
    _, version = v4(args.stock.read_bytes())
    dtb = prior / 'gauge.dtb'
    check_thermal(dtb, 'okay', scaling=True)
    check_power(dtb, 'okay')
    check_clusters(dtb)
    check_delta(tree(args.dtb), tree(dtb), count=4)
    inputs = (args.disk_kernel, args.kernel, args.dtb, prior / 'initrd', dtb)
    expected = dict(zip(GAUGE_NAMES, [gauge_menu()] +
                        [f.read_bytes() for f in inputs], strict=True))
    audit(old, loader, expected, version, 0x40000000)
    base = args.pair / 'rescue/receiver.img'
    original = base.read_bytes()
    files = extension(original, expected['linux/initramfs'])
    check_disk(files, args.disk_config.read_bytes())
    config = args.wifi_config.read_bytes()
    image = args.wifi_kernel.read_bytes()
    validate_kernel(config, image)
    # No keys, credentials or calibration in the unencrypted menu.
    files['tinux-config'] = sha(config).encode()
    check_disk(files, config)
    out.mkdir(mode=0o700)
    target = out / 'gauge.dtb'
    expected[GAUGE_NAMES[-1]] = wifi_tree(args.wifi_dtb, target)
    initrd = out / 'initrd'
    extend(base, initrd, files)
    expected['linux/initramfs'] = initrd.read_bytes()
    require(extension(original, initrd.read_bytes()) == files,
            'changed receiver or disk payload')
    expected['debian/Image.gz'] = image
    board = argparse.Namespace(**vars(args))
    board.disk_kernel = args.wifi_kernel
    pack(board, out, initrd, gauge_menu(), False, gauge=target)
    audit((out / 'menu.img').read_bytes(), loader, expected, version, 0x40000000)
    print('Unsigned Wi-Fi candidate validated. Rescue inputs unchanged.')


if __name__ == '__main__':
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out', type=Path)
    for key in ('loader', 'packer', 'pair', 'source-disk', 'stock', 'dtb',
                'kernel', 'disk-kernel', 'disk-config', 'wifi-kernel',
                'wifi-config', 'wifi-dtb'):
        cli.add_argument('--' + key, type=Path, required=True)
    for key in ('boot', 'stock', 'dtb', 'kernel', 'disk-kernel', 'disk-config',
                'wifi-kernel', 'wifi-config', 'wifi-dtb'):
        cli.add_argument('--' + key + '-sha256', required=True)
    update(cli.parse_args())
