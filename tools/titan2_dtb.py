"""Compile and compare the two Titan 2 board descriptions, offline."""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REVISION = 'fbb73db066ac2a04eaaa7052e6f07fd2b10ea027'
DTS = 'arch/arm64/boot/dts/mediatek'
BASE = 'mt6878-unihertz-titan2.dts'
UFS = ('/soc@0/ufshci@112b0000', '/soc@0/ufsphy@112a0000')
USB = '/soc@0/usb0@11201000'
USB_PHY = '/soc@0/t-phy@11f40000'
KEYS = '/soc@0/i2c@11e01000/keyboard@58'
SCREEN = '/soc@0/i2c@11c20000/touchscreen@67'
PAD = '/soc@0/i2c@11c22000/touchpad@20'
PANEL = '/chosen/simplefb@fe04f000'


def verify_delta(before: bytes, after: bytes) -> None:
    """Compare decompiled trees. Node identity is checked separately."""
    changes = [(a.strip(), b.strip()) for a, b in zip(
        before.splitlines(), after.splitlines(), strict=True) if a != b]
    if changes != [(b'status = "okay";', b'status = "disabled";')] * 2:
        raise ValueError('Expected exactly two disabled nodes')


def verify_board(dtb: Path, status: str) -> None:
    def read(node: str, prop: str, fmt: str = 's') -> str:
        return subprocess.check_output(
            ['fdtget', '-t', fmt, dtb, node, prop], text=True,
        ).strip()

    expected = {
        ('/', 'compatible'): 'unihertz,titan2 mediatek,mt6878',
        (USB, 'dr_mode'): 'peripheral',
        (USB, 'status'): 'okay',
        (USB, 'maximum-speed'): 'high-speed',
        (USB_PHY, 'status'): 'okay',
        (SCREEN, 'compatible'): 'syna,rmi4-i2c',
        (PAD, 'compatible'): 'syna,rmi4-i2c',
        (KEYS, 'compatible'): 'awinic,aw9523b-keypad',
        (PANEL, 'compatible'): 'simple-framebuffer',
        **{(node, 'status'): status for node in UFS},
    }
    for (node, prop), value in expected.items():
        if read(node, prop) != value:
            raise ValueError(f'Unexpected {node} {prop}')
    # Node suffixes in the vendor DT can be misleading. Check reg too.
    for node, addr in ((SCREEN, '67'), (PAD, '20'), (KEYS, '58')):
        if read(node, 'reg', 'x') != addr:
            raise ValueError(f'Unexpected I2C address on {node}')
        bus = node.rsplit('/', 1)[0]
        for path in (bus, node):
            props = subprocess.check_output(['fdtget', '-p', dtb, path])
            if (b'status' in props.splitlines()
                    and read(path, 'status') not in ('ok', 'okay')):
                raise ValueError(f'Disabled input device or bus at {path}')
    for prop in ('width', 'height'):
        if read(PANEL, prop, 'u') != '1440':
            raise ValueError('Unexpected display geometry')
    if len(read(KEYS, 'linux,keymap', 'u').split()) != 35:
        raise ValueError('Unexpected keyboard map')


def build(src: Path, out: Path, name: str, source: Path) -> tuple[bytes, set]:
    cpp = subprocess.check_output([
        'clang', '-E', '-P', '-nostdinc', '-undef', '-D__DTS__',
        '-x', 'assembler-with-cpp', '-I', src / 'include',
        '-I', src / DTS, source,
    ])
    result = subprocess.run(['dtc', '-I', 'dts', '-O', 'dtb', '-'],
                            input=cpp, capture_output=True, check=True)
    blob = out / f'{name}.dtb'
    blob.write_bytes(result.stdout)
    (out / f'{name}.log').write_bytes(result.stderr)
    warnings = {s.split(b'Warning ', 1)[1] for s in result.stderr.splitlines()
                if b'Warning ' in s}
    tree = subprocess.check_output(['dtc', '-q', '-I', 'dtb', '-O', 'dts', blob])
    print(name, len(result.stdout), 'bytes', len(warnings), 'warnings',
          hashlib.sha256(result.stdout).hexdigest())
    return tree, warnings


def run(src: Path, out: Path) -> None:
    src, out = src.resolve(strict=True), out.resolve()
    if any(p in (out, *out.parents) for p in (ROOT, src)):
        raise ValueError('Use a new directory outside both repositories')

    def git(*args: str) -> bytes:
        return subprocess.check_output(
            ['git', '--no-optional-locks', '-C', src, *args])

    if (git('rev-parse', 'HEAD').strip().decode() != REVISION
            or git('status', '--porcelain', '--untracked-files=all')):
        raise ValueError('Expected the pinned, clean kernel tree')
    out.mkdir(mode=0o700)
    os.environ['TMPDIR'] = str(out)
    before, baseline = build(src, out, 'base', src / DTS / BASE)
    after, warnings = build(src, out, 'ram', ROOT / 'configs/titan2_ram.dts')
    if warnings - baseline:
        raise ValueError('New dtc warning. Inspect ram.log')
    verify_board(out / 'base.dtb', 'okay')
    verify_board(out / 'ram.dtb', 'disabled')
    verify_delta(before, after)
    print('PASS only UFS host and PHY disabled. No new dtc warnings.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('src', type=Path)
    parser.add_argument('out', type=Path)
    os.umask(0o077)
    os.environ['GIT_NO_LAZY_FETCH'] = '1'
    run(**vars(parser.parse_args()))
