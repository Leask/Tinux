"""Check the encrypted Titan 2 Wi-Fi menu for a Type-C power trial."""

import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from boot_ram import check_file  # noqa: E402
from check_crypt_pair import check_prefix  # noqa: E402
from crypt_menu import extension  # noqa: E402
from menu_lab import GAUGE_NAMES, PACKER, audit, v4  # noqa: E402
from preflight_menu import BOARD, pack  # noqa: E402
from titan2_dtb import USB, verify_board  # noqa: E402
from titan2_gauge import (  # noqa: E402
    PMIC, check_clusters, check_disk, check_power, check_thermal,
    gauge_menu, read_property,
)
from titan2_wifi import CONN, WIFI, validate_kernel  # noqa: E402
from ufs_inventory import require  # noqa: E402
from usb_wire import sha  # noqa: E402

CHARGER = PMIC + '/charger'
TCPC = PMIC + '/tcpc'
CONNECTOR = TCPC + '/connector'
BATTERY = '/battery'
BOOST = CHARGER + '/otg'
REQUIRED = (
    'MFD_MT6375', 'CHARGER_MT6375', 'MEDIATEK_MT6375_ADC', 'IIO',
    'TYPEC', 'TYPEC_TCPM', 'TYPEC_TCPCI', 'TYPEC_TCPCI_MT6375',
    'EXTCON', 'REGULATOR', 'PHY_MTK_TPHY', 'USB', 'USB_ROLE_SWITCH',
    'USB_MTU3', 'USB_MTU3_DUAL_ROLE', 'USB_XHCI_HCD', 'USB_XHCI_MTK',
    'USB_HID', 'HID_GENERIC', 'USB_GADGET', 'USB_CONFIGFS_ACM',
)


def check_drivers(config: bytes) -> None:
    lines = set(config.splitlines())
    for key in REQUIRED:
        require(f'CONFIG_{key}=y'.encode() in lines, f'not built in: {key}')


def properties(path: Path, node: str) -> set[str]:
    return set(subprocess.check_output(
        ['fdtget', '-p', path, node], text=True).splitlines())


def check_wiring(path: Path) -> None:
    """A working fuel gauge alone cannot establish port controller wiring."""
    for node, prop, wanted in (
        (PMIC, 'compatible', 'mediatek,mt6375'),
        (CHARGER, 'compatible', 'mediatek,mt6375-chg'),
        (CHARGER, 'phy-names', 'usb2-phy'),
        (BOOST, 'regulator-name', 'usb-otg-vbus'),
        (BATTERY, 'compatible', 'simple-battery'),
        (TCPC, 'compatible', 'mediatek,mt6375-tcpc'),
        (CONNECTOR, 'compatible', 'usb-c-connector'),
        (CONNECTOR, 'data-role', 'dual'),
        (CONNECTOR, 'power-role', 'dual'),
        (CONNECTOR, 'try-power-role', 'sink'),
        (USB, 'role-switch-default-mode', 'peripheral'),
        (USB, 'maximum-speed', 'high-speed'),
        (WIFI, 'status', 'okay'),
        (CONN, 'status', 'okay'),
    ):
        require(read_property(path, node, prop) == wanted,
                f'unexpected {node} {prop}')
    require('usb-role-switch' in properties(path, USB), 'missing role switch')
    require('mediatek,charge-in-suspend' not in properties(path, CHARGER),
            'suspend charging enabled')
    a, b = USB + '/port/endpoint', CONNECTOR + '/port/endpoint'
    for node, prop, endpoint in (
        (a, 'remote-endpoint', b), (b, 'remote-endpoint', a),
        (CHARGER, 'monitored-battery', BATTERY),
        (TCPC, 'vbus-source-supply', BOOST),
    ):
        link = read_property(path, node, prop, 'x')
        require(link not in ('0', 'ffffffff') and link ==
                read_property(path, endpoint, 'phandle', 'x'),
                f'incorrect {prop} reference')
    # Fixed PDOs from the pinned base DT, including USB communication flags.
    for key, expected in (
        ('source-pdos', '4019096'),     # 5 V / 1.5 A
        ('sink-pdos', '2601912c 2d0c8'),  # 5 V / 3 A and 9 V / 2 A
    ):
        require(read_property(path, CONNECTOR, key, 'x') == expected,
                f'unexpected {key}')
    require(read_property(path, CONNECTOR, 'op-sink-microwatt', 'u')
            == '10000000', 'unexpected sink operating power')


def check_base(path: Path) -> None:
    verify_board(path, 'okay')
    check_power(path, 'okay')
    check_thermal(path, 'okay', scaling=True)
    check_clusters(path)
    check_wiring(path)


def inspect_menu(args: argparse.Namespace, *,
                 powered: bool = False) -> dict[str, bytes]:
    """Authenticate inputs against an independently checked Wi-Fi menu."""
    folder = args.source_disk
    check_file(args.loader, BOARD)
    check_file(args.packer, PACKER)
    for key in ('stock', 'dtb', 'kernel', 'disk_kernel', 'disk_config'):
        check_file(getattr(args, key), getattr(args, key + '_sha256'))
    check_file(folder / 'boot.img', args.boot_sha256)
    menu = (folder / 'menu.img').read_bytes()
    check_prefix(menu, (folder / 'boot.img').read_bytes())
    payload = (
        gauge_menu(), args.disk_kernel.read_bytes(), args.kernel.read_bytes(),
        args.dtb.read_bytes(), (folder / 'initrd').read_bytes(),
        (folder / 'gauge.dtb').read_bytes(),
    )
    expected = dict(zip(GAUGE_NAMES, payload, strict=True))
    _, version = v4(args.stock.read_bytes())
    audit(menu, args.loader.read_bytes(), expected, version, 0x40000000)
    config = args.disk_config.read_bytes()
    validate_kernel(config, expected['debian/Image.gz'])
    check_drivers(config)
    base = (args.pair / 'rescue/receiver.img').read_bytes()
    check_disk(extension(base, expected['linux/initramfs']), config)
    verify_board(args.dtb, 'okay')
    check_power(args.dtb, 'disabled')
    if powered:
        require(sha(expected[GAUGE_NAMES[-1]]) == PORT_HASH,
                'expected the pinned Type-C build')
        check_profile(folder / 'gauge.dtb', True)
        check_wiring(folder / 'gauge.dtb')
    else:
        check_base(folder / 'gauge.dtb')
    return expected


# Compare against the pinned Wi-Fi DT built with the six validated changes.
# No handset-specific data or firmware is present in this board description.
PORT_HASH = 'aa46d5c4a287704fefc1ef54c82f9facb5867d60274ed9b732e42e858ae4640c'
BASE_HASH = 'ca1963ffa9e6466c707ce2833ee4cf689204fbd9f4428183b86901a42c14bfc2'
CV = 'constant-charge-voltage-max-microvolt'
# Each row gives node, key, fdt type, previous value and experimental value.
# A missing old value authorizes adding that exact property.
CHANGES = (
    (PMIC, 'status', 's', 'disabled', 'okay'),
    (TCPC, 'status', 's', 'disabled', 'okay'),
    (USB, 'dr_mode', 's', 'peripheral', 'otg'),
    (BATTERY, 'constant-charge-current-max-microamp', 'u', '1000000', '2050000'),
    (BATTERY, 'charge-term-current-microamp', 'u', '300000', '150000'),
    (BATTERY, 'operating-range-celsius', 'u', '0 50', '5 45'),
    (CHARGER, 'mediatek,jeita-cool-celsius', 'u', None, '15'),
    (CHARGER, 'mediatek,jeita-warm-celsius', 'u', None, '45'),
    (CHARGER, 'mediatek,jeita-cool-charge-current-microamp', 'u', None,
     '1000000'),
)


def check_profile(path: Path, enabled: bool) -> None:
    check_wiring(path)
    require(read_property(path, BATTERY, CV, 'u') == '4350000',
            'wrong battery voltage limit')
    for node, key, fmt, old, new in CHANGES:
        expected = new if enabled else old
        if expected is None:
            require(key not in properties(path, node), f'unexpected {key}')
        else:
            require(read_property(path, node, key, fmt) == expected,
                    f'wrong {node} {key}')


def change(path: Path, *, reverse: bool) -> None:
    for node, key, fmt, old, new in CHANGES:
        value = old if reverse else new
        if value is None:
            cmd = ['fdtput', '-d', path, node, key]
        else:
            cmd = ['fdtput', '-t', fmt, path, node, key, *value.split()]
        subprocess.run(cmd, check=True)


def canonical(path: Path) -> bytes:
    return subprocess.check_output(
        ['dtc', '-q', '-s', '-I', 'dtb', '-O', 'dts', path])


def check_delta(source: Path, target: Path) -> None:
    """Undo only the nine power/role changes and compare every node."""
    import tempfile

    check_profile(target, True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        restored = Path(tmp) / 'restored.dtb'
        restored.write_bytes(target.read_bytes())
        change(restored, reverse=True)
        require(canonical(restored) == canonical(source), 'unrelated DT edits')


def trial_tree(source: Path, target: Path) -> bytes:
    blob = source.read_bytes()
    require(sha(blob) == BASE_HASH, 'unexpected Wi-Fi tree')
    check_base(source)
    check_profile(source, False)
    with target.open('xb') as dst:
        dst.write(blob)
    change(target, reverse=False)
    check_delta(source, target)
    return target.read_bytes()


def build(args: argparse.Namespace) -> None:
    expected = inspect_menu(args)
    source = args.source_disk
    original = source / 'gauge.dtb'
    require(sha(expected[GAUGE_NAMES[-1]]) == BASE_HASH,
            'signed menu uses a different DT')
    if args.out is None:
        print('Wi-Fi menu and Type-C prerequisites verified. No output.')
        return
    out = args.out.resolve()
    for parent in (ROOT, source.resolve(), args.pair.resolve()):
        require(parent not in (out, *out.parents), 'use a private directory')
    out.mkdir(mode=0o700)
    updated = out / 'gauge.dtb'
    expected[GAUGE_NAMES[-1]] = trial_tree(original, updated)
    initrd = out / 'initrd'
    initrd.write_bytes(expected['linux/initramfs'])
    pack(args, out, initrd, gauge_menu(), False, gauge=updated)
    _, version = v4(args.stock.read_bytes())
    check_file(args.loader, BOARD)
    audit((out / 'menu.img').read_bytes(), args.loader.read_bytes(),
          expected, version, 0x40000000)
    print('Unsigned port trial built. Only the disk DT changed.')


if __name__ == '__main__':
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--out', type=Path,
                     help='Build an unsigned trial in a new private directory')
    for key in ('loader', 'packer', 'pair', 'source-disk', 'stock', 'dtb',
                'kernel', 'disk-kernel', 'disk-config'):
        cli.add_argument('--' + key, type=Path, required=True)
    for key in ('boot', 'stock', 'dtb', 'kernel', 'disk-kernel', 'disk-config'):
        cli.add_argument('--' + key + '-sha256', required=True)
    build(cli.parse_args())
