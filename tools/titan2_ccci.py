"""Check the Titan 2 LK handoff without opening modem devices or memory."""

import argparse
from pathlib import Path
import re
import stat
import struct
import subprocess
import tempfile

MODEM = '/soc@0/mddriver@d180000'
PROBE_TREE = '5afc5289c591323dfc21fcf3aac8737dc7558338e6723c7a36b7176c21419724'
PARAMS = ('power_ctrl', 'runtime_data', 'data', 'wwan_ports', 'ccif_regs',
          'ccb_data_lk', 'ccif_clk_hold')
DEVICES = ('ccci_fs', 'ccci_rpc', 'ccci_aud', 'ccci_0_200', 'ccci_raw_audio')
FORBIDDEN = ('power-domains', 'mediatek,modem-power-domain',
             'mediatek,md-gpio-names', 'mediatek,md-gpios',
             'mediatek,md-adc', 'mediatek,md-sim-eints')
TAGS = b'mediatek,ccci_tag_mem'
MD = b'mediatek,md_mem_usage'
SHARED = (TAGS, b'mediatek,ap_md_nc_smem', b'mediatek,ap_md_c_smem')
HEADER = struct.Struct('<Q6I')


def enable(path: Path, config: bytes) -> None:
    """Only flip the modem status on the exact UFS retention tree."""
    from boot_ram import check_file
    from titan2_gauge import check_delta, read_property, tree
    from titan2_ufs import TREE

    needed = {b'CONFIG_MTK_CCCI=y', b'CONFIG_WWAN=y',
              b'CONFIG_OF_RESERVED_MEM=y', b'CONFIG_CMDLINE=""'}
    if not needed.issubset(config.splitlines()):
        raise ValueError('unexpected CCCI configuration')
    check_file(path, TREE)
    if read_property(path, MODEM, 'status') != 'disabled':
        raise ValueError('modem already enabled')
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        candidate = Path(folder) / 'probe.dtb'
        candidate.write_bytes(path.read_bytes())
        subprocess.run(['fdtput', '-t', 's', candidate, MODEM, 'status',
                        'okay'], check=True)
        check_delta(tree(path), tree(candidate))
        check_file(candidate, PROBE_TREE)
        candidate.replace(path)


def reservations(root: Path) -> dict[bytes, tuple[int, int]]:
    """Check no-map reservations, including overlap with unrelated reg nodes."""
    for prop in ('#address-cells', '#size-cells'):
        if (root / prop).read_bytes() != struct.pack('>I', 2):
            raise ValueError('unsupported reservation cells')
    if (root / 'ranges').read_bytes():
        raise ValueError('unexpected address translation')

    blocks = []
    found = {}
    for node in root.iterdir():
        compat = node / 'compatible'
        names = compat.read_bytes().split(b'\0') if compat.is_file() else []
        matches = [key for key in (*SHARED, MD) if key in names]
        reg = node / 'reg'
        data = reg.read_bytes() if reg.is_file() else b''
        status = node / 'status'
        if matches:
            if (len(matches) != 1 or len(data) != 16
                    or not (node / 'no-map').is_file()
                    or (node / 'reusable').exists()
                    or (status.exists() and status.read_bytes() not in
                        (b'ok\0', b'okay\0'))):
                raise ValueError('invalid modem reservation')
        for start, size in struct.iter_unpack('>QQ', data):
            end = start + size
            if end > 1 << 64 or (matches and not (start and size)):
                raise ValueError('invalid memory range')
            if size:
                blocks.append((node, start, end))
            if matches:
                found.setdefault(matches[0], []).append((node, start, end))

    if (any(len(found.get(key, ())) != 1 for key in SHARED)
            or not 1 <= len(found.get(MD, ())) <= 8):
        raise ValueError('missing or ambiguous modem reservations')
    for regions in found.values():
        for owner, start, end in regions:
            if any(other != owner and left < end and start < right
                   for other, left, right in blocks):
                raise ValueError('overlapping modem reservation')
    return {key: found[key][0][1:] for key in SHARED}


def tag_window(root: Path) -> tuple[int, int]:
    return reservations(root)[TAGS]


def check_handoff(tree: Path, bound: bool) -> None:
    """The property contains a little-endian header. Never follow its pointer."""
    node = tree / MODEM[1:]
    expected = b'okay\0' if bound else b'disabled\0'
    if (b'unihertz,titan2' not in (tree / 'compatible').read_bytes().split(b'\0')
            or (node / 'compatible').read_bytes() != b'mediatek,mt6878-ccci\0'
            or (node / 'status').read_bytes() != expected
            or any((node / prop).exists() for prop in FORBIDDEN)):
        raise ValueError('expected Titan 2 without modem power or SIM wiring')
    start, end = tag_window(tree / 'reserved-memory')
    with (node / 'ccci,modem_info_v2').open('rb', buffering=0) as prop:
        data = prop.read(HEADER.size)
    if len(data) != HEADER.size:
        raise ValueError('short modem header')
    base, size, error, version, count, flags, md_error = HEADER.unpack(data)
    if (error or md_error or not flags & 1 or version != 3
            or not 1 <= count <= size // 76 or size > 65536
            or base < start or base + 65536 > end):
        raise ValueError('unexpected LK modem handoff')


def check_driver(root: Path, bound: bool) -> None:
    """Check kernel flags and node metadata only. Never open a character device."""
    sys = root / 'sys'
    params = sys / 'module/mtk_ccci/parameters'
    if any((params / p).read_bytes().strip() != b'N' for p in PARAMS):
        raise ValueError('unexpected modem parameter')
    bus = sys / 'bus/platform'
    driver = bus / 'drivers/mtk-ccci-md'
    link = bus / 'devices/d180000.mddriver/driver'
    if (not driver.is_dir() or link.is_symlink() != bound
            or (bound and not link.samefile(driver))
            or (bus / 'devices/10014000.dpmaif/driver').is_symlink()
            or any((sys / 'class/wwan').glob('*'))):
        raise ValueError('unexpected modem binding or WWAN port')
    # Serlk suppresses both attributes. Check names even for write-only
    # entries and fail if the directory cannot be inspected.
    if any(path.name in ('bind', 'unbind') for path in driver.iterdir()):
        raise ValueError('manual modem binding controls exposed')
    for name in DEVICES:
        path = root / 'dev' / name
        if not bound:
            if path.exists() or path.is_symlink():
                raise ValueError('unexpected CCCI device')
            continue
        info = path.lstat()
        if (not stat.S_ISCHR(info.st_mode) or info.st_uid != 0
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise ValueError('expected root-only CCCI character device')


# MT6878 LK table IDs. Each of the 16 queues, even an unused one,
# consumes 40 bytes in addition to both payload buffers.
QUEUE_HEADERS = 16 * 40
# With ccb_data_lk off the pinned writer needs 0x17c000 bytes.
# The stock Titan 2 exports the raw log tail starting at 2 MiB.
CCB_SECTION = 2 * 1024 * 1024
REQUIRED = {
    19: ('CCISM_MCU', 720 * 1024 + QUEUE_HEADERS),
    20: ('CCISM_MCU_EXP', 120 * 1024 + QUEUE_HEADERS),
    14: ('RUNTIME_DATA', 2 * 0x800),
    # The pinned CCB table contains 20 pairs of 32-byte DL and UL headers.
    4: ('CCB_CTRL', 20 * 0x40),
    1: ('CCB_DHL', CCB_SECTION + 0x1000),
}
CLOCKS = ('ccif-ap', 'ccif-md', 'ccif1-ap', 'ccif1-md', 'ccif4-md', 'ccif5-md')
PADDING = 1 << 2
HEX = r'(?:0x[0-9a-f]+|0+)'
ROW = re.compile(
    rf'(nc|c) +id +(-?[0-9]+) ap ({HEX}) md \+({HEX}) size ({HEX}) flags ({HEX})')
MD_ROW = re.compile(
    rf'md ap {HEX} md {HEX} size {HEX} inf {HEX} attr {HEX}')


def check_layout(text: str, windows: dict[bytes, tuple[int, int]]) -> list[str]:
    """Validate LK metadata in place. Return only labels and byte counts."""
    areas = {'nc': windows[SHARED[1]], 'c': windows[SHARED[2]]}
    rows = []
    tables = set()
    for line in text.splitlines():
        if MD_ROW.fullmatch(line):
            continue
        match = ROW.fullmatch(line)
        if not match:
            raise ValueError('unexpected LK layout format')
        table, ident, *fields = match.groups()
        tables.add(table)
        ap, md, size, flags = (int(x, 16) for x in fields)
        if not size:
            continue
        low, high = areas[table]
        if not low <= ap < ap + size <= high or md + size > 0xc0000000:
            raise ValueError('shared region outside AP or modem address space')
        rows.append((table, int(ident), ap, md, size, flags))
    if tables != set(areas):
        raise ValueError('incomplete LK layout')

    # This probe supports the verified one-block LK layout. A split
    # description needs its own validation of the runtime address ranges.
    if any(row[1] in (2, 3, 5, 6) and not row[5] & PADDING for row in rows):
        raise ValueError('split CCB data or log layout')

    result = []
    for ident, (name, minimum) in REQUIRED.items():
        matches = [r for r in rows if r[1] == ident and not r[5] & PADDING]
        if len(matches) != 1:
            raise ValueError(f'{name} absent or ambiguous')
        target, = matches
        table, _, ap, md, size, _ = target
        expected, mask = ('c', 0xfff) if ident == 1 else ('nc', 3)
        if table != expected or size < minimum or (ap | md | size) & mask:
            raise ValueError(f'{name} unsuitable for CCIF')
        # Validate declared extents, not just the initial write prefixes.
        # The runtime exchange also advertises ranges to the peer.
        for other in rows:
            if other is target:
                continue
            _, _, base, offset, length, _ = other
            if (base < ap + size and ap < base + length or
                    offset < md + size and md < offset + length):
                raise ValueError(f'{name} shared region overlaps')
        result.append(f'{name} bytes={size} minimum={minimum}')
    return result


def check_owner(text: str) -> None:
    lines = text.splitlines()
    checks = [x[5:].strip().partition(' ')[0] for x in lines
              if x.startswith('[ok] ')]
    missing = [x for x in lines if x.startswith('[MISS]')]
    if ([x for x in lines if x.startswith('state:')] != ['state: lk-owned']
            or any(x.startswith('busy:') for x in lines)
            or sum('CCIF clock request' in x for x in lines) != 1
            or not any(x.endswith('CCIF clock request released') for x in lines)
            or len(missing) != 2
            or missing[0] != '[MISS] module parameter power_ctrl=1'
            or not missing[1].startswith('[MISS] MD power domain attached ')
            or checks != ['topckgen', 'CCIF', 'CCISM_MCU', 'md-vmodem-supply',
                          'md-vsram-supply', 'md-vdigrf-supply']):
        raise ValueError('unexpected passive CCCI prerequisites')


def check_irq_map(node: Path) -> None:
    """Check the passive board's GIC tuples, without mapping Linux IRQs."""
    if ((node / 'interrupts-extended').exists()
            or (node / 'interrupt-names').read_bytes() != b'wdt\0ccif0\0ccif1\0'
            or (node / 'interrupts').read_bytes() != struct.pack(
                '>12I', 0, 491, 4, 0, 0, 228, 4, 0, 0, 229, 4, 0)):
        raise ValueError('unexpected modem interrupt map')


def check_ccif(root: Path) -> list[str]:
    """Opt-in passive preflight. Never enable debugfs or touch CCIF registers."""
    sys = root / 'sys'
    tree = sys / 'firmware/devicetree/base'
    debug = sys / 'kernel/debug'
    md = debug / 'd180000.mddriver'
    check_handoff(tree, True)
    check_driver(root, True)
    check_irq_map(tree / MODEM[1:])
    names = (tree / MODEM[1:] / 'clock-names').read_bytes()
    if names != b'\0'.join(x.encode() for x in CLOCKS) + b'\0':
        raise ValueError('unexpected CCIF clocks')
    if (tree / MODEM[1:] / 'tinux,ram-window').exists():
        raise ValueError('installed passive profile required')
    check_owner((md / 'fsm').read_text())
    report = check_layout((md / 'lk_layout').read_text(),
                          reservations(tree / 'reserved-memory'))
    for name in CLOCKS:
        clk = debug / 'clk' / ('ifrao_' + name.replace('-', '_'))
        for item in ('clk_prepare_count', 'clk_enable_count'):
            if (clk / item).read_text().strip() != '0':
                raise ValueError('CCIF clock has a Linux reference')
    check_owner((md / 'fsm').read_text())
    check_driver(root, True)
    return report + [
        'CCIF Linux prepare/enable counts zero on six clocks.',
        'Device tree matches the three expected modem interrupt entries.',
    ]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bound', action='store_true',
                        help='require the passive driver after a probe boot')
    parser.add_argument('--ccif', action='store_true',
                        help='check passive CCIF layout and Linux clock counts')
    args = parser.parse_args()
    if args.ccif and not args.bound:
        parser.error('--ccif requires --bound')
    try:
        if args.ccif:
            for line in check_ccif(Path('/')):
                print(line)
        else:
            check_handoff(Path('/sys/firmware/devicetree/base'), args.bound)
            check_driver(Path('/'), args.bound)
    except (OSError, struct.error, UnicodeError):
        parser.error('invalid or inaccessible kernel data')
    except ValueError as exc:
        parser.error(str(exc))
    stage = 'passive probe' if args.bound else 'disabled modem node'
    print(f'LK header and reservations checked, {stage}, controls off.')
