"""Offline Panthor build for the encrypted Debian Type-C menu."""

import argparse
import gzip
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from boot_ram import check_file, extend  # noqa: E402
from crypt_menu import extension  # noqa: E402
from menu_lab import GAUGE_NAMES, audit, v4  # noqa: E402
from preflight_menu import pack  # noqa: E402
from titan2_gauge import check_disk, gauge_menu, read_property  # noqa: E402
from titan2_port import (  # noqa: E402
    change, check_delta, check_drivers, check_wiring, inspect_menu,
)
from titan2_wifi import validate_kernel, wifi_tree  # noqa: E402
from ufs_inventory import require  # noqa: E402
from usb_wire import sha  # noqa: E402

# Pinned Wi-Fi DTS with the upstream GPU include. No panel or radio edits.
REFERENCE = '79c8157e67955c60bfeb6bf881f7b09958c2671c68d44419c982aada4d5c02ca'
FIRMWARE = '98ef32f43f05d03711580fb78f44a5b24dcd1f8a2f3ab09a25410fb3d39d7e1d'
# Build from the pinned loader using menu_policy.py --installed.
INSTALLED = 'fb06e3c8f7ac2093125552364f687bfd6352d5d5097d0fb1139aaeeeafe22dfa'
GPU = '/soc@0/gpu@13000000'
FREQ = '/soc@0/power-controller@13c3fd1c'
MAILBOX = '/soc@0/mailbox@13c3fd80'
ZONE = '/thermal-zones/gpu-thermal'
MODULES = ('DRM_EXEC', 'DRM_GPUVM', 'DRM_SCHED', 'DRM_PANTHOR')


def check_config(old: bytes, new: bytes) -> None:
    """Keep the tested kernel profile, including its module lock prerequisites."""
    before = set(old.splitlines())
    after = set(new.splitlines())
    removed = {f'CONFIG_{name}=m'.encode() for name in MODULES}
    added = {f'CONFIG_{name}=y'.encode() for name in MODULES}
    removed.add(b'CONFIG_EXTRA_FIRMWARE=""')
    added.update({
        b'CONFIG_EXTRA_FIRMWARE="arm/mali/arch11.8/mali_csffw.bin"',
        b'CONFIG_EXTRA_FIRMWARE_DIR="tinux-firmware"',
    })
    require(before - after == removed and after - before == added,
            'unexpected GPU kernel config delta')
    for name in ('MTK_GPUEB_MBOX', 'MTK_MFG_PM_DOMAIN',
                 'DEVFREQ_THERMAL', 'DRM_SIMPLEDRM'):
        require(f'CONFIG_{name}=y'.encode() in after, 'missing ' + name)


def check_gpu(path: Path) -> None:
    for node in (GPU, FREQ, MAILBOX):
        require(read_property(path, node, 'status') == 'okay', node)
    sensor = read_property(path, FREQ, 'phandle', 'x')
    gpu = read_property(path, GPU, 'phandle', 'x')
    trip = ZONE + '/trips/trip-alert'
    cooling = ZONE + '/cooling-maps/map0'
    for node, prop, fmt, value in (
        (GPU, 'dynamic-power-coefficient', 'u', '1452'),
        (GPU, 'power-domains', 'x', sensor),
        (ZONE, 'thermal-sensors', 'x', sensor),
        (trip, 'temperature', 'u', '85000'),
        (trip, 'type', 's', 'passive'),
        (ZONE + '/trips/trip-crit', 'temperature', 'u', '110000'),
        (ZONE + '/trips/trip-crit', 'type', 's', 'critical'),
        (cooling, 'trip', 'x', read_property(path, trip, 'phandle', 'x')),
        (cooling, 'cooling-device', 'x', gpu + ' ffffffff ffffffff'),
    ):
        require(read_property(path, node, prop, fmt) == value,
                'incorrect GPU wiring: ' + prop)


def gpu_tree(source: Path, target: Path) -> bytes:
    # The GPU trip and cooling phandles renumber later nodes. Start with
    # the pinned compiled tree, then replay both already tested edits.
    check_file(source, REFERENCE)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        wifi = Path(tmp) / 'wifi.dtb'
        with target.open('xb') as stream:
            stream.write(wifi_tree(source, wifi))
        change(target, reverse=False)
        check_delta(wifi, target)
    check_wiring(target)
    check_gpu(target)
    return target.read_bytes()


def installed_menu() -> bytes:
    """Change only the installed Debian timeout, in tenths of a second."""
    original = gauge_menu()
    old = b'\nTIMEOUT 200\nDEFAULT debian\n'
    require(original.count(old) == 1 and original.count(b'TIMEOUT ') == 1
            and original.count(b'DEFAULT ') == 1
            and b'tinux.stage=disk ' in original and b'install' not in original,
            'unexpected installed Debian menu')
    return original.replace(old, b'\nTIMEOUT 30\nDEFAULT debian\n')


def build(args: argparse.Namespace) -> None:
    out = args.out.resolve()
    for parent in (ROOT, args.source_disk.resolve(), args.pair.resolve()):
        require(parent not in (out, *out.parents), 'use a private directory')
    expected = inspect_menu(args, powered=True)
    board = argparse.Namespace(**vars(args))
    if args.installed_loader is not None:
        check_file(args.installed_loader, INSTALLED)
        board.loader = args.installed_loader
        expected[GAUGE_NAMES[0]] = installed_menu()
    for key in ('gpu_kernel', 'gpu_config'):
        check_file(getattr(args, key), getattr(args, key + '_sha256'))
    check_file(args.firmware, FIRMWARE)
    config = args.gpu_config.read_bytes()
    image = args.gpu_kernel.read_bytes()
    check_config(args.disk_config.read_bytes(), config)
    validate_kernel(config, image)
    check_drivers(config)
    require(gzip.decompress(image).count(args.firmware.read_bytes()) == 1,
            'missing or duplicate CSF firmware')
    base = args.pair / 'rescue/receiver.img'
    original = base.read_bytes()
    files = extension(original, expected['linux/initramfs'])
    files['tinux-config'] = sha(config).encode()
    check_disk(files, config)
    out.mkdir(mode=0o700)
    target = out / 'gauge.dtb'
    expected[GAUGE_NAMES[-1]] = gpu_tree(args.gpu_dtb, target)
    expected['debian/Image.gz'] = image
    initrd = out / 'initrd'
    extend(base, initrd, files)
    expected['linux/initramfs'] = initrd.read_bytes()
    require(extension(original, initrd.read_bytes()) == files,
            'changed rescue or disk payload')
    board.disk_kernel = args.gpu_kernel
    pack(board, out, initrd, expected[GAUGE_NAMES[0]], False, gauge=target)
    _, version = v4(args.stock.read_bytes())
    audit((out / 'menu.img').read_bytes(), board.loader.read_bytes(),
          expected, version, 0x40000000)
    print('Unsigned GPU menu checked. No device operation.')


if __name__ == '__main__':
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out', type=Path)
    cli.add_argument('--installed-loader', type=Path,
                     help='use the three-second loader for the installed system')
    for key in ('loader', 'packer', 'pair', 'source-disk', 'stock', 'dtb',
                'kernel', 'disk-kernel', 'disk-config', 'gpu-kernel',
                'gpu-config', 'gpu-dtb', 'firmware'):
        cli.add_argument('--' + key, type=Path, required=True)
    for key in ('boot', 'stock', 'dtb', 'kernel', 'disk-kernel', 'disk-config',
                'gpu-kernel', 'gpu-config'):
        cli.add_argument('--' + key + '-sha256', required=True)
    build(cli.parse_args())
