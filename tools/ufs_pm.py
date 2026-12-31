"""Summarize Titan 2 runtime PM links in sysfs without opening any disk."""

from collections import Counter
from dataclasses import dataclass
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
LINK_STATES = {'active', 'available', 'dormant', 'consumer probing',
               'not tracked', 'supplier unbinding'}


@dataclass(frozen=True)
class Link:
    evidence: str
    pm: bool
    status: str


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


def points_to(alias: Path, target: Path) -> None:
    check(alias.is_symlink() and alias.resolve(strict=True) == target)


def present(path: Path) -> bool:
    # A dangling link is inconsistent evidence, not a missing alias.
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def read_link(root: Path, consumer: Path, supplier: Path) -> Link:
    """The kernel names devlinks supplier first, including pre-probe links."""
    name = f'scsi:{supplier.name}--scsi:{consumer.name}'
    entry = root / 'class/devlink' / name
    link = root / 'devices/virtual/devlink' / name
    aliases = {
        consumer / f'supplier:scsi:{supplier.name}': link,
        supplier / f'consumer:scsi:{consumer.name}': link,
        link / 'supplier': supplier,
        link / 'consumer': consumer,
    }
    # SCSI can create the class device before registering the consumer.
    # In that case all four convenience links are absent.
    count = sum(present(p) for p in aliases)
    if not present(entry) and not present(link):
        check(count == 0)
        return Link('missing', False, 'missing')
    points_to(entry, link)
    check(link.is_dir() and link.resolve(strict=True) == link)
    if count:
        check(count == len(aliases))
        for alias, target in aliases.items():
            points_to(alias, target)

    flag = (link / 'runtime_pm').read_text('ascii').strip()
    status = (link / 'status').read_text('ascii').strip()
    check(flag in ('0', '1') and status in LINK_STATES)
    check((link / 'sync_state_only').read_text('ascii').strip() == '0')
    return Link('both' if count else 'class_only', flag == '1', status)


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
    for unit in found:
        points_to(unit / 'subsystem', root / 'bus/scsi')
        points_to(root / 'bus/scsi/devices' / unit.name, unit)
    supplier = units[DEVICE]
    check(driver(supplier) == 'ufs_device_wlun')
    check((root / 'class/devlink').is_dir())
    check((root / 'devices/virtual/devlink').is_dir())
    consumers = found - {supplier}
    links = {p: read_link(root, p, supplier) for p in consumers}
    live = {p for p in consumers if links[p].pm}
    disks = {units[n] for n in DATA}
    other = consumers - disks
    evidence = Counter(link.evidence for link in links.values())
    return {
        'controller': state(hba),
        'host': state(host),
        'target': state(target),
        'device_wlun': state(supplier),
        'consumer_states': dict(Counter(map(state, consumers))),
        'link_evidence': dict(evidence),
        'disk_link_states': dict(Counter(links[p].status for p in disks)),
        'other_link_states': dict(Counter(links[p].status for p in other)),
        'disk_drivers': sum(driver(p) == 'sd' for p in disks),
        'disk_pm_links': len(live & disks),
        'other_pm_links': len(live - disks),
    }


if __name__ == '__main__':
    try:
        print(json.dumps(report(Path('/sys')), sort_keys=True))
    except (OSError, ValueError, RuntimeError):
        sys.exit('Incomplete or unrecognized UFS power topology.')
