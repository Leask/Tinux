"""Summarize Titan 2 runtime PM links in sysfs without opening any disk."""

from collections import Counter
import json
from pathlib import Path
import re
import sys

HBA = 'bus/platform/devices/112b0000.ufshci'
DEVICE = 0xc150
DATA = (0, 1, 2)
UNITS = (*DATA, 0xc130, 0xc144, DEVICE)
STATES = {'active', 'suspending', 'suspended', 'resuming', 'unsupported',
          'error'}


def check(condition: bool) -> None:
    if not condition:
        raise ValueError('unexpected UFS topology')


def driver(node: Path) -> str:
    entry = node / 'driver'
    return entry.resolve(strict=True).name if entry.is_symlink() else ''


def state(node: Path) -> str:
    value = (node / 'power/runtime_status').read_text('ascii').strip()
    check(value in STATES)
    return value


def linked(consumer: Path, supplier: Path) -> bool:
    forward = consumer / f'supplier:scsi:{supplier.name}'
    reverse = supplier / f'consumer:scsi:{consumer.name}'
    if not forward.is_symlink() and not reverse.is_symlink():
        return False
    check(forward.is_symlink() and reverse.is_symlink())
    link = forward.resolve(strict=True)
    check(reverse.resolve(strict=True) == link)
    for name, node in [('supplier', supplier), ('consumer', consumer)]:
        edge = link / name
        check(edge.is_symlink() and edge.resolve(strict=True) == node)
    flag = (link / 'runtime_pm').read_text('ascii').strip()
    check(flag in ('0', '1'))
    return flag == '1'


def report(root: Path) -> dict:
    hba = (root / HBA).resolve(strict=True)
    check(hba.is_relative_to((root / 'devices').resolve(strict=True)))
    check(driver(hba) == 'ufshcd-mtk')
    host, = [p for p in hba.iterdir() if re.fullmatch(r'host[0-9]+', p.name)]
    address = host.name[4:] + ':0:0'
    target = host / ('target' + address)
    check(not host.is_symlink() and not target.is_symlink())
    units = {n: target / f'{address}:{n}' for n in UNITS}
    found = {p for p in target.iterdir() if p.name.startswith(address + ':')}
    check(found == set(units.values()))
    check(all(p.is_dir() and not p.is_symlink() for p in found))
    supplier = units[DEVICE]
    check(driver(supplier) == 'ufs_device_wlun')
    consumers = found - {supplier}
    live = {p for p in consumers if linked(p, supplier)}
    disks = {units[n] for n in DATA}
    return {
        'controller': state(hba),
        'host': state(host),
        'target': state(target),
        'device_wlun': state(supplier),
        'consumer_states': dict(Counter(map(state, consumers))),
        'disk_drivers': sum(driver(p) == 'sd' for p in disks),
        'disk_pm_links': len(live & disks),
        'other_pm_links': len(live - disks),
    }


if __name__ == '__main__':
    try:
        print(json.dumps(report(Path('/sys')), sort_keys=True))
    except (OSError, ValueError, RuntimeError):
        sys.exit('Incomplete or unrecognized UFS power topology.')
