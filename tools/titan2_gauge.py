"""Prepare staged Debian-only Titan 2 power updates, entirely offline."""

import argparse
from functools import partial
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
PERFORMANCE = '/soc@0/performance-controller@11bc00'
SENSORS = {
    '/soc@0/thermal-sensor@10315000': 'ap',
    '/soc@0/thermal-sensor@10316000': 'mcu',
}


def read_property(path: Path, node: str, prop: str, fmt: str = 's') -> str:
    return subprocess.check_output(
        ['fdtget', '-t', fmt, path, node, prop], text=True,
    ).strip()


def check_thermal_config(config: bytes) -> None:
    needed = {b'CONFIG_THERMAL=y', b'CONFIG_THERMAL_OF=y',
              b'CONFIG_NVMEM_MTK_DEVINFO=y', b'CONFIG_MTK_LVTS_THERMAL=y'}
    require(needed.issubset(config.splitlines()), 'missing thermal support')


def check_scaling_config(config: bytes) -> None:
    needed = {b'CONFIG_ARM_MEDIATEK_CPUFREQ_HW=y', b'CONFIG_CPU_FREQ=y',
              b'CONFIG_CPU_FREQ_DEFAULT_GOV_SCHEDUTIL=y',
              b'CONFIG_CPU_FREQ_GOV_SCHEDUTIL=y', b'CONFIG_CPU_FREQ_THERMAL=y',
              b'CONFIG_THERMAL_DEFAULT_GOV_STEP_WISE=y'}
    require(needed.issubset(config.splitlines()), 'missing CPU scaling support')


def check_clusters(path: Path) -> None:
    """Use the controller selected by the original CPU and cooling maps."""
    read = partial(read_property, path)
    controller = read(PERFORMANCE, 'phandle', 'x')
    for cluster, model in enumerate(('arm,cortex-a55', 'arm,cortex-a78')):
        members = []
        for core in range(4):
            node = f'/cpus/cpu@{256 * cluster + core:x}'
            require(read(node, 'compatible') == model
                    and read(node, 'performance-domains', 'x')
                    == f'{controller} {cluster}'
                    and read(node, '#cooling-cells', 'x') == '2',
                    'unexpected CPU topology')
            members.append(read(node, 'phandle', 'x'))
        require(len(set(members)) == 4, 'duplicate CPU reference')
        for core in range(4):
            cpu = 4 * cluster + core
            for suffix in (('-0', '-1') if cluster else ('',)):
                zone = f'/thermal-zones/cpu{cpu}{suffix}-thermal'
                trip = zone + '/trips/trip-alert'
                mapping = zone + '/cooling-maps/map0'
                devices = read(mapping, 'cooling-device', 'x').split()
                require(len(devices) == 12 and devices[::3] == members
                        and read(trip, 'type') == 'passive'
                        and read(mapping, 'trip', 'x') == read(trip, 'phandle', 'x'),
                        'missing CPU cooling link')


def check_thermal(path: Path, status: str, *, scaling: bool = False) -> None:
    read = partial(read_property, path)

    require(read(PERFORMANCE, 'status') == ('okay' if scaling else 'disabled')
            and read(PERFORMANCE, 'compatible') == 'mediatek,mt6878-cpufreq-hw',
            'unexpected performance controller')
    require(read('/efuse', 'compatible') == 'mediatek,mt6878-devinfo',
            'unexpected calibration source')
    cells = []
    for name, region in (('lvts-data1@1ac', '1ac 30'),
                         ('lvts-data2@140', '140 14')):
        node = '/efuse/' + name
        require(read(node, 'reg', 'x') == region, 'wrong calibration region')
        cells.append(read(node, 'phandle', 'x'))
    require(len(set(cells)) == 2, 'duplicate calibration phandle')
    for node, kind in SENSORS.items():
        require(read(node, 'compatible') == 'mediatek,mt6878-lvts-' + kind
                and read(node, 'reg', 'x') == node.split('@')[-1] + ' 1000'
                and read(node, 'status') == status,
                'unexpected LVTS controller')
        require(read(node, 'nvmem-cells', 'x').split() == cells
                and read(node, 'nvmem-cell-names')
                == 'lvts-calib-data-1 lvts-calib-data-2',
                'incorrect LVTS calibration references')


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
    read = partial(read_property, path)

    props = subprocess.check_output(['fdtget', '-p', path, BUS]).splitlines()
    require(b'status' not in props or read(BUS, 'status') == 'okay',
            'gauge bus disabled')
    require(read(GAUGE, 'compatible') == 'sinowealth,sh366100'
            and read(GAUGE, 'reg', 'x') == '55'
            and read(GAUGE, 'status') == status, 'unexpected fuel gauge')
    require(read(PMIC, 'compatible') == 'mediatek,mt6375'
            and read(PMIC, 'reg', 'x') == '34'
            and read(PMIC, 'status') == 'disabled'
            and read(PMIC + '/tcpc', 'status') == 'disabled'
            and read(PMIC + '/charger', 'compatible') == 'mediatek,mt6375-chg',
            'unexpected charger configuration')


def check_delta(before: bytes, after: bytes, *, count: int = 1) -> None:
    changes = [(a.strip(), b.strip()) for a, b in zip(
        before.splitlines(), after.splitlines(), strict=True) if a != b]
    require(changes == [(b'status = "disabled";', b'status = "okay";')] * count,
            f'expected {count} status change(s)')


def tree(path: Path) -> bytes:
    return subprocess.check_output(
        ['dtc', '-q', '-I', 'dtb', '-O', 'dts', path])


def enable_scaling(source: Path, dest: Path) -> bytes:
    check_thermal(source, 'okay')
    check_power(source, 'okay')
    check_clusters(source)
    with dest.open('xb') as stream:
        stream.write(source.read_bytes())
    subprocess.run(['fdtput', '-t', 's', dest, PERFORMANCE, 'status', 'okay'],
                   check=True)
    check_thermal(dest, 'okay', scaling=True)
    check_power(dest, 'okay')
    check_delta(tree(source), tree(dest))
    return dest.read_bytes()


def enable_thermal(source: Path, dest: Path) -> bytes:
    check_thermal(source, 'disabled')
    check_power(source, 'okay')
    with dest.open('xb') as stream:
        stream.write(source.read_bytes())
    for node in SENSORS:
        subprocess.run(['fdtput', '-t', 's', dest, node, 'status', 'okay'],
                       check=True)
    check_thermal(dest, 'okay')
    check_power(dest, 'okay')
    check_delta(tree(source), tree(dest), count=2)
    return dest.read_bytes()


def enable_gauge(source: Path, dest: Path) -> bytes:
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
    config = args.disk_config.read_bytes()
    if args.thermal or args.cpufreq:
        # Each change starts with the signed menu from the preceding stage.
        # Attribute every difference from the rescue tree to a known node.
        old_gauge = folder / 'gauge.dtb'
        check_thermal_config(config)
        check_power(args.dtb, 'disabled')
        check_power(old_gauge, 'okay')
        check_thermal(args.dtb, 'disabled')
        check_thermal(old_gauge, 'okay' if args.cpufreq else 'disabled')
        check_delta(tree(args.dtb), tree(old_gauge),
                    count=3 if args.cpufreq else 1)
        if args.cpufreq:
            check_scaling_config(config)
        expected['extlinux.conf'] = gauge_menu()
        expected[GAUGE_NAMES[-1]] = old_gauge.read_bytes()
    loader = args.loader.read_bytes()
    _, version = v4(args.stock.read_bytes())
    audit(original, loader, expected, version, 0x40000000)
    base = (args.pair / 'rescue/receiver.img').read_bytes()
    check_disk(extension(base, expected['linux/initramfs']), config)
    verify_board(args.dtb, 'okay')
    out.mkdir(mode=0o700)
    gauge = out / 'gauge.dtb'
    if args.cpufreq:
        expected[GAUGE_NAMES[-1]] = enable_scaling(old_gauge, gauge)
    elif args.thermal:
        expected[GAUGE_NAMES[-1]] = enable_thermal(old_gauge, gauge)
    else:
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
    stage = cli.add_mutually_exclusive_group()
    stage.add_argument('--thermal', action='store_true',
                       help='enable both LVTS blocks on a gauge-only menu')
    stage.add_argument('--cpufreq', action='store_true',
                       help='enable CPU scaling on a verified LVTS menu')
    for key in ('source-disk', 'pair', 'loader', 'packer', 'dtb', 'stock',
                'kernel', 'disk-kernel', 'disk-config'):
        cli.add_argument('--' + key, type=Path, required=True)
    for key in ('boot', 'dtb', 'stock'):
        cli.add_argument('--' + key + '-sha256', required=True)
    build(cli.parse_args())
