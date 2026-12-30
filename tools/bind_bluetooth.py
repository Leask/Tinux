#!/usr/bin/python3 -I
"""Explicit, one-boot Titan 2 Bluetooth trial. Binding can power the radio."""

import argparse
import fcntl
import os
from pathlib import Path
import stat
import subprocess
import sys


BUS = Path('/sys/bus/platform')
ADDRESS = Path('/usr/lib/firmware/mediatek/mt6878/BT_Addr')
LOCK = Path('/proc/sys/kernel/modules_disabled')
DRIVER = 'btmtkbgf'


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def check_address(file: Path) -> None:
    meta = file.lstat()
    require(stat.S_ISREG(meta.st_mode) and meta.st_uid == meta.st_gid == 0
            and stat.S_IMODE(meta.st_mode) == 0o600 and meta.st_size >= 6,
            'expected a private root-owned factory address file')
    with file.open('rb') as stream:
        value = stream.read(6)
    require(len(value) == 6 and value not in (bytes(6), b'\xff' * 6),
            'invalid factory address')


def check_wifi() -> None:
    env = {'LC_ALL': 'C', 'PATH': '/usr/sbin:/usr/bin:/sbin:/bin'}
    subprocess.run(['/usr/bin/systemctl', 'is-active', '--quiet',
                    'tinux-wifi.service'], check=True, timeout=5, env=env)
    states = subprocess.check_output(
        ['/usr/bin/nmcli', '-t', '-f', 'TYPE,STATE', 'device', 'status'],
        timeout=5, env=env)
    require(b'wifi:connected' in states.splitlines(), 'connect Wi-Fi first')


def bind(bus: Path) -> None:
    driver = bus / 'drivers' / DRIVER
    matches = []
    for node in (bus / 'devices').glob('*/of_node/compatible'):
        if b'mediatek,mt6878-bt' in node.read_bytes().split(b'\0'):
            matches.append(node.parent.parent)
    require(len(matches) == 1, 'expected one Titan 2 Bluetooth device')
    dev = matches[0]
    link = dev / 'driver'
    override = dev / 'driver_override'
    require(not link.is_symlink() and (driver / 'bind').is_file(),
            'driver already bound or unavailable')
    require(override.read_text().strip() in ('', '(null)'),
            'device has an existing override')
    try:
        override.write_text(DRIVER + '\n')
        require(override.read_text().strip() == DRIVER, 'override failed')
        (driver / 'bind').write_text(dev.name + '\n')
        require(link.resolve(strict=True) == driver.resolve(strict=True),
                'unexpected bound driver')
    finally:
        # Clearing a platform override leaves a successful binding intact.
        if override.read_text().strip() == DRIVER:
            override.write_text('\n')
            require(override.read_text().strip() in ('', '(null)'),
                    'could not clear driver override')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bind', action='store_true', required=True,
                        help='allow HCI registration and power-on')
    parser.parse_args()
    require(os.geteuid() == 0, 'need root')
    with open('/run/tinux-bgf.lock', 'a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(LOCK.read_text().strip() == '1', 'module lock missing')
        check_address(ADDRESS)
        check_wifi()
        bind(BUS)
    print('BGF bound for this boot. Check HCI and Wi-Fi before discovery.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f'Bluetooth trial stopped: {exc}')
