"""Check the stock Android USB cable path with ephemeral ADB loopback data."""

import os
import re
import subprocess
import time

LENGTHS = (4096, 75827128, 128 << 20, 128 << 20)
PROPERTIES = {
    'ro.product.model': 'Titan 2',
    'ro.build.display.id': 'Titan 2_V01.00.14',
    'ro.boot.slot_suffix': '_a',
    'ro.boot.flash.locked': '1',
    'ro.boot.verifiedbootstate': 'green',
    'sys.boot_completed': '1',
}


def transport(devices: str) -> str:
    ids = []
    for line in devices.splitlines():
        fields = line.split()
        if (len(fields) < 5 or fields[1] != 'device'
                or not any(f.startswith('usb:') for f in fields[2:])
                or 'model:Titan_2' not in fields[2:]):
            continue
        for item in fields[2:]:
            if re.fullmatch(r'transport_id:[0-9]+', item):
                ids.append(item.split(':')[1])
    if len(ids) != 1:
        raise ValueError('Expected one authorized USB Titan 2')
    return ids[0]


def adb(args: list[str], data: bytes = b'') -> bytes:
    result = subprocess.run(['adb', *args], input=data, capture_output=True,
                            timeout=100 if data else 10)
    if result.returncode or result.stderr:
        raise OSError('ADB transport failed')
    return result.stdout


def run() -> None:
    target = transport(adb(['devices', '-l']).decode())
    command = ['-t', target, 'shell', '-T']
    for name, want in PROPERTIES.items():
        if adb(command + ['getprop', name]).decode().strip() != want:
            raise ValueError(f'Unexpected {name}')
    for length in LENGTHS:
        data = os.urandom(length)
        start = time.monotonic()
        if adb(command + ['cat'], data) != data:
            raise ValueError('Truncated or altered USB stream')
        print(length, 'bytes echoed in', round(time.monotonic() - start, 3),
              'seconds', flush=True)
        del data
    print('ADB only. Fastboot downloads and physical ACM still untested.')


if __name__ == '__main__':
    run()
