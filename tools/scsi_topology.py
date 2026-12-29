"""Compare two private Android SCSI snapshots with paired Titan 2 GPTs."""

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ufs_inventory import (  # noqa: E402
    RATIO,
    SECTOR,
    Inputs,
    Layout,
    baseline,
    require,
)

PCI_HOST = r'/sys/devices/platform/[0-9a-f]+\.pcie/pci0000:00/0000:00:01\.0'
ANDROID_NODE = '/sys/firmware/devicetree/base/soc/ufshci@112b0000'
ANDROID_HOST = '/sys/devices/platform/soc/112b0000.ufshci'
# SCSI_W_LUN_BASE | (UPIU well-known unit & 0x7f).
TYPES = {0: 0, 1: 0, 2: 0, 0xc130: 30, 0xc144: 30, 0xc150: 30}


class Incomplete(ValueError):
    def __init__(self, units: set[int], disks: set[int]):
        super().__init__('incomplete inventory')
        self.units = units
        self.disks = disks


@dataclass(frozen=True)
class Observation:
    disks: int
    partitions: int
    ro_nodes: int


def number(value: str) -> int:
    require(re.fullmatch(r'0|[1-9][0-9]{0,15}', value) is not None,
            'non-canonical integer')
    return int(value)


def observe(data: bytes, disk: Layout, *, pci: bool = False) -> Observation:
    """Identify units by ancestry. Never translate device names into LUNs."""
    rows = data.decode('ascii').split('\n')
    node = 'qemu-pci' if pci else ANDROID_NODE
    require(rows[:2] == [f'NODE {node}', 'TINUX_SCSI_V1'] and
            rows[-2:] == ['TINUX_SCSI_END', ''], 'incomplete observation')
    records = [row.split(' ') for row in rows[2:-2]]
    hosts = [r for r in records if r[0] == 'HOST']
    require(len(hosts) == 1, 'expected one SCSI host')
    _, host, path = hosts[0]
    require(host.startswith('host') and path.endswith('/' + host), 'host')
    index = number(host[4:])
    parent = path.rsplit('/', 1)[0]
    if pci:
        require(re.fullmatch(PCI_HOST, parent) is not None, 'PCI parent')
    else:
        require(parent == ANDROID_HOST, 'controller')

    target = f'{index}:0:0'
    units = {}
    for lun in TYPES:
        address = f'{target}:{lun}'
        units[f'{path}/target{target}/{address}'] = lun
    sizes = {0: 8192, 1: 8192, 2: disk.blocks * RATIO}
    devices = set()
    names = set()
    parents = {}
    children = {}
    ro_nodes = 0
    for row in records:
        if row[0] == 'HOST':
            continue
        if row[0] == 'SCSI':
            _, address, link, kind = row
            lun = units.get(link)
            require(lun is not None and address == f'{target}:{lun}' and
                    number(kind) == TYPES[lun] and lun not in devices,
                    'unexpected SCSI device')
            devices.add(lun)
            continue
        require(row[0] in ('DISK', 'PART') and len(row) >= 3, 'record')
        name, link = row[1:3]
        require(name not in names and row[-1] in ('0', '1'), 'node')
        names.add(name)
        ro_nodes += int(row[-1])
        if row[0] == 'DISK':
            _, _, _, logical, sectors, _ = row
            base, sep, leaf = link.rpartition('/block/')
            lun = units.get(base)
            require(sep == '/block/' and leaf == name and
                    re.fullmatch('sd[a-z]+', name) is not None and
                    lun in sizes and lun not in parents and
                    number(logical) == SECTOR and
                    number(sectors) == sizes[lun],
                    'disk or geometry')
            parents[lun] = (name, link)
        else:
            _, _, _, ordinal, start, sectors, _ = row
            n = number(ordinal)
            require(n not in children, 'repeated partition')
            children[n] = (name, link, number(start), number(sectors))

    require(2 in parents, 'user LUN missing')
    dev, base = parents[2]
    require(len(children) == len(disk.extents), 'partition count')
    for n, (start, last) in enumerate(disk.extents, 1):
        wanted = (f'{dev}{n}', f'{base}/{dev}{n}', start * RATIO,
                  (last - start + 1) * RATIO)
        require(children.get(n) == wanted, 'partition mismatch')
    if devices != TYPES.keys() or parents.keys() != sizes.keys():
        raise Incomplete(TYPES.keys() - devices, sizes.keys() - parents.keys())
    return Observation(len(parents), len(children), ro_nodes)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('backup', type=Path)
    parser.add_argument('snapshots', type=Path, nargs=2)
    args = parser.parse_args()
    files = Inputs()
    try:
        disk = baseline(args.backup, files)
        first, second = (files.read(p) for p in args.snapshots)
        require(first == second, 'unstable snapshots')
        result = observe(first, disk)
    except (ValueError, OSError, RecursionError):
        print('TINUX_REJECT ANDROID_TOPOLOGY', file=sys.stderr)
        return 1
    print(f'TINUX_ANDROID_TOPOLOGY_MATCH disks={result.disks} '
          f'user_lun=2 partitions={result.partitions} '
          f'ro_nodes={result.ro_nodes}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
