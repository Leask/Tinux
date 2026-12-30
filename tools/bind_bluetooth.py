#!/usr/bin/python3 -I
"""Explicit, one-boot Titan 2 Bluetooth trial. Binding can power the radio."""

import argparse
import fcntl
import os
import re
from pathlib import Path
import stat
import subprocess
import sys
import time


BUS = Path('/sys/bus/platform')
ADDRESS = Path('/usr/lib/firmware/mediatek/mt6878/BT_Addr')
LOCK = Path('/proc/sys/kernel/modules_disabled')
DRIVER = 'btmtkbgf'


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def check_search(root: Path, release: str, custom: Path) -> None:
    """Reject paths that the kernel could search before the checked copy."""
    require(not custom.read_text().strip(), 'custom firmware path set')
    name = 'mediatek/mt6878/BT_Addr'
    for prefix in (root / 'updates' / release, root / 'updates', root / release):
        for suffix in ('', '.xz', '.zst'):
            path = prefix / (name + suffix)
            require(not (path.exists() or path.is_symlink()),
                    'shadowing Bluetooth address file')


def check_address(file: Path) -> bytes:
    meta = file.lstat()
    require(stat.S_ISREG(meta.st_mode) and meta.st_uid == meta.st_gid == 0
            and stat.S_IMODE(meta.st_mode) == 0o600 and meta.st_size >= 6,
            'expected a private root-owned factory address file')
    with file.open('rb') as stream:
        value = stream.read(6)
    require(len(value) == 6 and value not in (bytes(6), b'\xff' * 6),
            'invalid factory address')
    return value


def configured(info: bytes, extended: bytes, address: bytes) -> bool:
    values = re.findall(rb'\baddr ([\da-fA-F:]{17})\b', info)
    return (len(values) == 1 and b'Primary' in extended
            and b'Unconfigured' not in extended
            and values[0].lower() == address.hex(':').encode())


def wait_for_hci(address: bytes) -> None:
    def read(action: str) -> bytes:
        # BlueZ 5.82 needs a pollable stdin even for one command.
        return subprocess.check_output(
            ['/usr/bin/btmgmt', action], input=b'', timeout=4,
            stderr=subprocess.DEVNULL, env={'LC_ALL': 'C'})

    for _ in range(10):
        if configured(read('info'), read('extinfo'), address):
            return
        time.sleep(1)
    raise ValueError('HCI not ready or identity mismatch. Do not rebind.')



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
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--bind', action='store_true',
                      help='allow HCI registration and power-on')
    mode.add_argument('--check', action='store_true',
                      help='verify an existing controller without binding')
    args = parser.parse_args()
    require(os.geteuid() == 0, 'need root')
    with open('/run/tinux-bgf.lock', 'a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(LOCK.read_text().strip() == '1', 'module lock missing')
        root = Path('/lib/firmware')
        require((root / 'mediatek/mt6878/BT_Addr').resolve() == ADDRESS,
                'unexpected firmware location')
        check_search(root, os.uname().release,
                     Path('/sys/module/firmware_class/parameters/path'))
        require(Path('/sys/module/btmtkbgf/parameters/nvram_addr_le')
                .read_text().strip() == 'N', 'unexpected address order')
        require(os.access('/usr/bin/btmgmt', os.X_OK), 'need BlueZ tools')
        address = check_address(ADDRESS)
        if args.bind:
            check_wifi()
            bind(BUS)
        wait_for_hci(address)
        if args.bind:
            check_wifi()
    print('HCI configured. Factory address matches.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f'Bluetooth trial stopped: {exc}')
