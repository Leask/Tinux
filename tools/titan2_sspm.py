"""MT6878 SSPM preflight. No firmware commands or hardware writes."""

import argparse
from pathlib import Path
import struct
import subprocess
import tempfile

MAILBOX = '/soc@0/mailbox@1c351000'
SCMI = '/firmware/scmi'
SSPM = '/soc@0/sspm@1c300000'
NODES = (MAILBOX, SCMI, SSPM)
MCUPM = '/soc@0/mcupm@c540000'
MCUPM_DRIVERS = ('MTK_MBOX', 'RPMSG_MTK_MBOX', 'MTK_TINYSYS_IPI', 'MTK_MCUPM')
MCUPM_TREE = 'c469ea053e04646d7af2ec0bfa9e10d57cff7868bec64b73c9ad138617657d28'
DRIVERS = ('ARM_SCMI_PROTOCOL', 'ARM_SCMI_TRANSPORT_MAILBOX',
           'MTK_TINYSYS_MBOX', 'MTK_SCMI_TINYSYS_EXT', 'MTK_SSPM',
           'OF_RESERVED_MEM')
SSPM_TREE = '8f31d798ebbca490143169859a8ddeda3e9d973c0e3e03f25af9173cda24209c'


def enable(path: Path, original: str, config: bytes, *,
           mcupm: bool = False) -> None:
    """Enable the SSPM path and optionally MCUPM in the Debian DTB."""
    from boot_ram import check_file
    from titan2_gauge import read_property

    check_file(path, original)
    lines = set(config.splitlines())
    nodes = NODES + (MCUPM,) if mcupm else NODES
    for name in DRIVERS + (MCUPM_DRIVERS if mcupm else ()):
        if f'CONFIG_{name}=y'.encode() not in lines:
            raise ValueError('missing built-in ' + name)
    for node in nodes:
        if read_property(path, node, 'status') != 'disabled':
            raise ValueError('expected disabled SSPM path')
    with tempfile.TemporaryDirectory(dir=path.parent) as d:
        candidate = Path(d) / 'sspm.dtb'
        candidate.write_bytes(path.read_bytes())
        for node in nodes:
            subprocess.run(['fdtput', '-t', 's', candidate, node, 'status',
                            'okay'], check=True)
        check_file(candidate, MCUPM_TREE if mcupm else SSPM_TREE)
        candidate.replace(path)


def inspect_reserved(tree: Path) -> None:
    """Check LK's live reservation before staging the first SSPM boot."""
    root = tree / 'reserved-memory'
    for prop in ('#address-cells', '#size-cells'):
        if (root / prop).read_bytes() != struct.pack('>I', 2):
            raise ValueError('unsupported memory layout')
    if (root / 'ranges').read_bytes():
        raise ValueError('unexpected address translation')

    def shared(node: Path) -> bool:
        prop = node / 'compatible'
        return (prop.is_file() and b'mediatek,sspm_ap-shared'
                in prop.read_bytes().split(b'\0'))

    targets = [node for node in root.iterdir() if shared(node)]
    if len(targets) != 1:
        raise ValueError('need exactly one SSPM reservation')
    target = targets[0]
    # Stock worldwide Titan 2 layout in the pinned mt6878.dtsi.
    value = (target / 'reg').read_bytes()
    status = target / 'status'
    if (value != struct.pack('>QQ', 0x7f970000, 0x110000)
            or not (target / 'no-map').is_file()
            or (target / 'reusable').exists()
            or (status.exists() and status.read_bytes() not in
                (b'ok\0', b'okay\0'))):
        raise ValueError('unexpected SSPM reservation')
    start, size = struct.unpack('>QQ', value)
    for reg in root.glob('*/reg'):
        if reg.parent == target:
            continue
        for base, length in struct.iter_unpack('>QQ', reg.read_bytes()):
            if length and base < start + size and base + length > start:
                raise ValueError('overlapping SSPM reservation')


def inspect_mcupm(node: Path) -> None:
    """Check the pinned eight-mailbox layout before enabling MCUPM."""
    if (node / 'compatible').read_bytes() != b'mediatek,mt6878-mcupm\0':
        raise ValueError('unexpected MCUPM client')
    names = ['mcupm_base']
    regs = struct.pack('>II', 0xc540000, 0x22000)
    interrupts = b''
    lines = []
    for index in range(8):
        name = f'mbox{index}'
        lines.append(name)
        interrupts += struct.pack('>4I', 0, 24 + index, 4, 0)
        for suffix, address, size in (
            ('base', 0xc56fb00 + 0xa0 * index, 0xa0),
            ('set', 0xc582004, 4), ('clr', 0xc582018, 4),
            ('send', 0xc582000, 4), ('recv', 0xc582010, 4),
        ):
            names.append(f'{name}_{suffix}')
            regs += struct.pack('>II', address, size)
    for prop, value in (
        ('reg', regs), ('reg-names', ('\0'.join(names) + '\0').encode()),
        ('interrupts', interrupts),
        ('interrupt-names', ('\0'.join(lines) + '\0').encode()),
    ):
        if (node / prop).read_bytes() != value:
            raise ValueError('unexpected MCUPM ' + prop)


def preflight(tree: Path, *, mcupm: bool = False) -> None:
    """Validate the live board and shared mailbox used by mtk-sspm."""
    if b'unihertz,titan2' not in (tree / 'compatible').read_bytes().split(b'\0'):
        raise ValueError('expected the Titan 2')
    expected = b'okay\0' if mcupm else b'disabled\0'
    for name in NODES:
        if (tree / name[1:] / 'status').read_bytes() != expected:
            raise ValueError('unexpected SSPM starting profile')
    client = tree / MCUPM[1:]
    if (client / 'status').read_bytes() != b'disabled\0':
        raise ValueError('expected MCUPM disabled')
    if mcupm:
        inspect_mcupm(client)
    node = tree / SSPM[1:]
    registers = struct.pack('>6I', 0x1c300000, 0x2c000, 0x1c340000, 0x10000,
                            0x1c380000, 0x80)
    names = b'sspm_base\0cfgreg\0mbox_share\0'
    if ((node / 'memory-region').exists()
            or (node / 'reg-names').read_bytes() != names
            or (node / 'reg').read_bytes() != registers):
        raise ValueError('unexpected SSPM mailbox')
    feature = tree / SCMI[1:] / 'protocol@80/mediatek,scmi-plt'
    if feature.read_bytes() != struct.pack('>I', 7):
        raise ValueError('unexpected SCMI platform feature')
    inspect_reserved(tree)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mcupm', action='store_true',
                        help='check a running SSPM build before adding MCUPM')
    args = parser.parse_args()
    preflight(Path('/sys/firmware/devicetree/base'), mcupm=args.mcupm)
    print('SSPM preflight passed. No device access beyond the live tree.')
