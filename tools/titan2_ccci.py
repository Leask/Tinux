"""Check the Titan 2 LK handoff without opening modem devices or memory."""

import argparse
from pathlib import Path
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


def tag_window(root: Path) -> tuple[int, int]:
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
    _, start, end = found[TAGS][0]
    return start, end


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


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bound', action='store_true',
                        help='require the passive driver after a probe boot')
    args = parser.parse_args()
    try:
        check_handoff(Path('/sys/firmware/devicetree/base'), args.bound)
        check_driver(Path('/'), args.bound)
    except (OSError, struct.error, ValueError) as exc:
        msg = str(exc) if isinstance(exc, ValueError) else 'invalid sysfs data'
        parser.error(msg)
    stage = 'passive probe' if args.bound else 'disabled modem node'
    print(f'LK header and reservations checked, {stage}, controls off.')
