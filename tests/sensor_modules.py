"""Load only the SCP prerequisites and provider on an empty QEMU virt."""

import argparse
import gzip
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from boot_ram import newc  # noqa: E402
from crypt_menu import extension  # noqa: E402

# Unstripped, unmodified Kbuild outputs from the IR reference configuration.
IMAGE = '52002e5915774f6f0b263cf0b2cc3a9e2176e8d909d62283cb314b308a31f143'
PROVIDERS = {
    'mtk-mbox': '538b0f07b8f3709ffd41e368c070c599aa468384a5afee11ce58a155cfd72dab',
    'mtk_rpmsg_mbox': '9a9452ec496f2b67ddf87319a6296cd1c84d918d905f7415adbe431473499d91',
    'mtk_tinysys_ipi': '6b549b53cc392139668b8b6a979d99b232128005381c3ca12b773bb159eda1b1',
    'scp': '7409d6c85c6ef0af9d9c3c13bd0b4eb010c55955760f4bc58c6c58333d16ae8f',
}
INIT = b"""#!/bin/sh
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
trap 'poweroff -f; while :; do sleep 2; done' 0
mkdir -p /sys /dev /proc
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys
test "$(cat /tinux-virtual)" = pci
grep -aq '^linux,dummy-virt' /proc/device-tree/compatible
test ! -e /sys/bus/platform/devices/1c400000.scp
echo /bin/false >/proc/sys/kernel/modprobe
sha256sum -c /providers.sha256
for m in mtk-mbox mtk_rpmsg_mbox mtk_tinysys_ipi scp; do
    echo PROBE BEGIN "$m"
    insmod "/$m.ko"
    case "$m" in
        mtk-mbox) name=mtk_mbox ;;
        *) name=$m ;;
    esac
    test -d "/sys/module/$name"
    echo PROBE END "$m"
done
echo 1 >/proc/sys/kernel/modules_disabled
test "$(cat /proc/sys/kernel/modules_disabled)" = 1
test ! -e /dev/hf_manager
for name in hf_manager sensorhub mtk_hf_iio; do
    test ! -e "/sys/module/$name"
done
dmesg
echo PROBE LOCKED
"""


def check(log: bytes) -> None:
    events = [line for line in log.splitlines() if line.startswith(b'PROBE ')]
    expected = [f'PROBE {event} {name}'.encode()
                for name in PROVIDERS for event in ('BEGIN', 'END')]
    if events != expected + [b'PROBE LOCKED']:
        raise ValueError('incomplete or unordered SCP probe')
    if log.count(b'[SCP] scp disabled!!') != 1:
        raise ValueError('expected one inactive provider')
    if any(marker in log for marker in (
        b'WARNING: CPU:', b'Internal error:', b'Kernel panic',
        b'ipi_comm register ipi ', b'BUG:', b'Unknown symbol',
    )) or b'reboot: Power down' not in log.split(b'PROBE LOCKED')[-1]:
        raise ValueError('unexpected guest activity or termination')


def pinned(path: Path, digest: str) -> bytes:
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f'unexpected digest for {path.name}')
    return data


def probe_files(build: Path, base: bytes, disk: bytes) -> dict[str, bytes]:
    files = extension(base, disk)
    if files.get('tinux-virtual') != b'pci\n' or 'tinux-check' not in files:
        raise ValueError('synthetic guest required')
    result = {'init-probe': INIT}
    manifest = []
    for name, digest in PROVIDERS.items():
        filename = name + '.ko'
        result[filename] = pinned(build / filename, digest)
        manifest.append(f'{digest}  /{filename}\n')
    result['providers.sha256'] = ''.join(manifest).encode()
    return result


def run(build: Path, guest: Path, accel: str) -> None:
    image = pinned(build / 'Image.gz', IMAGE)
    disk = (guest / 'disk/initrd').read_bytes()
    base = (guest / 'rescue/receiver.img').read_bytes()
    files = probe_files(build, base, disk)
    with tempfile.TemporaryDirectory() as tmp:
        kernel = Path(tmp) / 'Image'
        kernel.write_bytes(gzip.decompress(image))
        initrd = Path(tmp) / 'initrd'
        initrd.write_bytes(disk + bytes(-len(disk) % 4) + newc(files))
        cmd = [
            'qemu-system-aarch64', '-machine', 'virt,accel=' + accel,
            '-cpu', 'max' if accel == 'tcg' else 'host',
            '-smp', '2', '-m', '2048', '-nodefaults', '-nic', 'none',
            '-display', 'none', '-monitor', 'none', '-serial', 'stdio',
            '-no-reboot', '-kernel', str(kernel), '-initrd', str(initrd),
            '-append', 'console=ttyAMA0 rdinit=/init-probe noresume '
            'loglevel=4 panic=1',
        ]
        result = subprocess.run(cmd, check=True, timeout=90,
                                stdin=subprocess.DEVNULL, capture_output=True)
        check(result.stdout)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    parser.add_argument('guest', type=Path)
    parser.add_argument('--accel', choices=('hvf', 'kvm', 'tcg'), default='tcg')
    args = parser.parse_args()
    run(args.build, args.guest, args.accel)
    print('Ordered module load, inactive SCP and final lock passed on virt.')
