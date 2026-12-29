"""Prepare a Debian-only Titan 2 fuel gauge experiment, entirely offline."""

import argparse
import os
from pathlib import Path
import subprocess
import sys

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from boot_ram import check_file  # noqa: E402
from check_crypt_pair import check_prefix  # noqa: E402
from crypt_menu import (  # noqa: E402
    COMMON, INSTALL_ONLY, check_reader, extension, menu, scripts,
)
from menu_lab import GAUGE_NAMES, LINUX_NAMES, PACKER, audit, v4  # noqa: E402
from preflight_menu import BOARD, pack  # noqa: E402
from titan2_dtb import verify_board  # noqa: E402
from ufs_inventory import require  # noqa: E402
from usb_wire import sha  # noqa: E402

BUS = '/soc@0/i2c@11d71000'
GAUGE = BUS + '/fuel-gauge@55'
PMIC = '/soc@0/i2c@11280000/pmic@34'


def check_config(data: bytes) -> None:
    required = {
        b'CONFIG_POWER_SUPPLY=y', b'CONFIG_I2C_MT65XX=y',
        b'CONFIG_BATTERY_BQ27XXX=y', b'CONFIG_BATTERY_BQ27XXX_I2C=y',
        b'# CONFIG_BATTERY_BQ27XXX_DT_UPDATES_NVM is not set',
    }
    lines = data.splitlines()
    require(required.issubset(lines) and not any(line.startswith(
        b'CONFIG_BATTERY_BQ27XXX_DT_UPDATES_NVM=') for line in lines),
        'unexpected fuel gauge configuration')


def check_power(path: Path, status: str) -> None:
    def read(node: str, prop: str, fmt: str = 's') -> str:
        return subprocess.check_output(
            ['fdtget', '-t', fmt, path, node, prop], text=True,
        ).strip()

    props = subprocess.check_output(['fdtget', '-p', path, BUS]).splitlines()
    require(b'status' not in props or read(BUS, 'status') == 'okay',
            'gauge bus disabled')
    require(read(GAUGE, 'compatible') == 'sinowealth,sh366100'
            and read(GAUGE, 'reg', 'x') == '55'
            and read(GAUGE, 'status') == status, 'unexpected fuel gauge')
    require(read(PMIC, 'compatible') == 'mediatek,mt6375'
            and read(PMIC, 'reg', 'x') == '34'
            and read(PMIC, 'status') == 'disabled'
            and read(PMIC + '/charger', 'compatible') == 'mediatek,mt6375-chg',
            'unexpected charger configuration')


def check_delta(before: bytes, after: bytes) -> None:
    changes = [(a.strip(), b.strip()) for a, b in zip(
        before.splitlines(), after.splitlines(), strict=True) if a != b]
    require(changes == [(b'status = "disabled";', b'status = "okay";')],
            'expected just one status change')


def enable_gauge(source: Path, dest: Path) -> bytes:
    def tree(path: Path) -> bytes:
        return subprocess.check_output(
            ['dtc', '-q', '-I', 'dtb', '-O', 'dts', path])

    check_power(source, 'disabled')
    with dest.open('xb') as stream:
        stream.write(source.read_bytes())
    subprocess.run(['fdtput', '-t', 's', dest, GAUGE, 'status', 'okay'],
                   check=True)
    check_power(dest, 'okay')
    check_delta(tree(source), tree(dest))
    return dest.read_bytes()


def gauge_menu() -> bytes:
    original = menu(False, False)
    first, rescue = original.split(b'\nLABEL rescue\n')
    line = b'  FDT /linux/board.dtb\n'
    require(first.count(line) == rescue.count(line) == 1,
            'unexpected disk menu')
    return (first.replace(line, b'  FDT /debian/gauge.dtb\n')
            + b'\nLABEL rescue\n' + rescue)


def check_disk(files: dict[str, bytes], config: bytes) -> None:
    forbidden = INSTALL_ONLY | {'tinux-virtual', 'tinux-check'}
    identity = {'tinux-target', 'tinux-luks', 'tinux-gpt', 'tinux-window',
                'tinux-setup'}
    require(not forbidden.intersection(files) and identity <= files.keys(),
            'expected an installed board disk menu')
    require(all(files.get(k) == v for k, v in scripts(COMMON).items()),
            'different disk scripts')
    check_reader(files.get('tinux-gpt-dd', b''))
    require(files.get('tinux-config') == sha(config).encode(),
            'kernel config mismatch')
    check_config(config)


def build(args: argparse.Namespace) -> None:
    out = args.out.resolve()
    for parent in (TOOLS.parent, args.source_disk.resolve(), args.pair.resolve()):
        require(parent not in (out, *out.parents), 'use a new private directory')
    check_file(args.loader, BOARD)
    check_file(args.packer, PACKER)
    check_file(args.stock, args.stock_sha256)
    check_file(args.dtb, args.dtb_sha256)
    folder = args.source_disk
    signed = (folder / 'boot.img').read_bytes()
    require(sha(signed) == args.boot_sha256, 'wrong source boot image')
    original = (folder / 'menu.img').read_bytes()
    check_prefix(original, signed)
    initrd = folder / 'initrd'
    files = (menu(False, False), args.disk_kernel.read_bytes(),
             args.kernel.read_bytes(), args.dtb.read_bytes(), initrd.read_bytes())
    expected = dict(zip(LINUX_NAMES, files, strict=True))
    loader = args.loader.read_bytes()
    _, version = v4(args.stock.read_bytes())
    audit(original, loader, expected, version, 0x40000000)
    base = (args.pair / 'rescue/receiver.img').read_bytes()
    check_disk(extension(base, expected['linux/initramfs']),
               args.disk_config.read_bytes())
    verify_board(args.dtb, 'okay')
    out.mkdir(mode=0o700)
    gauge = out / 'gauge.dtb'
    expected[GAUGE_NAMES[-1]] = enable_gauge(args.dtb, gauge)
    verify_board(gauge, 'okay')
    expected['extlinux.conf'] = gauge_menu()
    pack(args, out, initrd, expected['extlinux.conf'], False, gauge=gauge)
    # Compare against the original pinned bytes, independently of pack's reads.
    audit((out / 'menu.img').read_bytes(), loader, expected, version, 0x40000000)
    check_file(args.dtb, args.dtb_sha256)
    print('Unsigned candidate. Rescue tree, both kernels and initrd unchanged.')


if __name__ == '__main__':
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out', type=Path)
    for key in ('source-disk', 'pair', 'loader', 'packer', 'dtb', 'stock',
                'kernel', 'disk-kernel', 'disk-config'):
        cli.add_argument('--' + key, type=Path, required=True)
    for key in ('boot', 'dtb', 'stock'):
        cli.add_argument('--' + key + '-sha256', required=True)
    build(cli.parse_args())
