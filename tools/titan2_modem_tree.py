"""Port the pinned Serlk modem wiring into a separate lab DTB only."""

import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile

# Keep the offline CLI usable under python3 -IB.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ram_window import CONTROLLER, LINK, MARKER, make_tree
from titan2_ccci import MODEM
from titan2_gauge import read_property, tree
from titan2_gpu import BT
from titan2_wifi import CONN, WIFI
from ufs_inventory import require

DTSI = 'arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-modem.dtsi'
PIN = '9d2c3814cc6c5d86855a27d2655c0cf0a9ffc5498d4d3bd1bb26b3516656d589'
PIO = '/soc@0/pinctrl'
UFS = '/soc@0/ufshci@112b0000'
# Do not let a built-in client start the combo chip before PID 1.
ISOLATED = {
    UFS: 'mediatek,mt8183-ufshci',
    WIFI: 'mediatek,mt6878-wifi',
    BT: 'mediatek,mt6878-bt',
    CONN: 'mediatek,mt6878-6637-consys',
    # Without CONFIG_SND an enabled AFE can hold up SCPSYS sync_state.
    '/soc@0/audio-controller@11050000': 'mediatek,mt6878-afe',
    '/sound': 'unihertz,titan2-sound',
}
PROPERTIES = {
    'mediatek,md-gpio-names': ('s', 10),
    'mediatek,md-gpios': ('u', 30),
    'mediatek,md-adc': ('u', 2),
    'mediatek,md-sim-eints': ('u', 14),
}


def donor(base: Path, source: Path, target: Path) -> None:
    data = source.read_bytes()
    require(sha256(data).hexdigest() == PIN, 'unexpected Serlk modem include')
    require(read_property(base, PIO, 'compatible') ==
            'mediatek,mt6878-pinctrl', 'unexpected pin controller')
    pio = read_property(base, PIO, 'phandle', 'u')
    spm = read_property(base, CONTROLLER, 'phandle', 'u')
    # Resolve symbolic handles against the destination, never a foreign DTB.
    preamble = f"""/dts-v1/;
/ {{
    pio: pinctrl {{ phandle = <{pio}>; #gpio-cells = <2>; gpio-controller; }};
    spm: spm {{ phandle = <{spm}>; #power-domain-cells = <1>; }};
    modem: modem {{}};
}};
"""
    text = data.decode().replace('MT6878_POWER_DOMAIN_MD', '0')
    text = text.replace('GPIO_ACTIVE_HIGH', '0')
    subprocess.run(['dtc', '-q', '-I', 'dts', '-O', 'dtb', '-o', target],
                   input=(preamble + text).encode(), check=True)


def isolate(target: Path) -> bytes:
    """Capture the isolated tree, then undo the edits for the full diff."""
    for node, compatible in ISOLATED.items():
        require(read_property(target, node, 'compatible') == compatible
                and read_property(target, node, 'status') == 'okay',
                'unexpected lab device')

    def set_status(value: str) -> None:
        for node in ISOLATED:
            subprocess.run(['fdtput', '-t', 's', target, node, 'status',
                            value], check=True)
            require(read_property(target, node, 'status') == value,
                    'lab status readback')

    set_status('disabled')
    blob = target.read_bytes()
    set_status('okay')
    return blob


def build(base: Path, kernel: Path, output: Path) -> None:
    """Require an exact passive base, preserve its private domain binding."""
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        target = temp / 'lab.dtb'
        ref = temp / 'reference.dtb'
        make_tree(base, target, 'attach')
        donor(base, kernel / DTSI, ref)
        require(read_property(ref, '/modem', LINK, 'u') ==
                read_property(target, MODEM, LINK, 'u'), 'MD domain')
        subprocess.run(['fdtput', '-d', target, MODEM, MARKER], check=True)
        initial = tree(target)
        for key, (fmt, count) in PROPERTIES.items():
            value = read_property(ref, '/modem', key, fmt)
            require(len(value.split()) == count, 'modem property width')
            subprocess.run(['fdtput', '-t', fmt, target, MODEM, key,
                            *value.split()], check=True)
            require(read_property(target, MODEM, key, fmt) == value,
                    'modem property readback')
        props = subprocess.check_output(
            ['fdtget', '-p', target, MODEM], text=True).splitlines()
        require(not {'power-domains', MARKER}.intersection(props),
                'automatic power or passive marker')
        blob = isolate(target)
        # Reverse only the lab changes and compare the entire decoded tree.
        for key in PROPERTIES:
            subprocess.run(['fdtput', '-d', target, MODEM, key], check=True)
        require(tree(target) == initial, 'unexpected device tree change')
        with output.open('xb') as stream:
            stream.write(blob)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ('base', 'kernel', 'output'):
        cli.add_argument(arg, type=Path)
    args = cli.parse_args()
    build(args.base, args.kernel, args.output)
