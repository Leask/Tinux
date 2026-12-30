"""Prepare the pinned Titan 2 BGF driver for an explicit post-unlock bind."""

import hashlib
from pathlib import Path
import sys


SOURCE = '875928859120d0b165ea955b2f31de534ae03bde18da7188f8b9a50be79ca363'
DRIVER = 'drivers/bluetooth/btmtkbgf.c'


def prepare(source: bytes) -> bytes:
    """Keep automatic probe and missing factory data from powering the radio."""
    if hashlib.sha256(source).hexdigest() != SOURCE:
        raise ValueError('expected the unmodified, pinned BGF driver')
    alloc = b'\tb = devm_kzalloc(dev, sizeof(*b), GFP_KERNEL);'
    wake = b'\tdevice_init_wakeup(dev, true);'
    report = (b'\t\t\tdev_info(b->dev, "BD address %pMR from %s\\n", &addr,\n'
              b'\t\t\t\t BTMTKBGF_NVRAM_ADDR);\n')
    register = b'\tret = hci_register_dev(hdev);'
    if (any(source.count(key) != 1 for key in (alloc, wake, report, register))
            or not source.index(alloc) < source.index(wake)
            < source.index(register)):
        raise ValueError('unexpected BGF probe layout')
    # A platform override skips normal OF matching, so check the hardware
    # again. An absent override returns a negative value, not zero.
    manual = (
        b'\tif (!of_device_is_compatible(dev->of_node, "mediatek,mt6878-bt") ||\n'
        b'\t    device_match_driver_override(dev, dev->driver) <= 0)\n'
        b'\t\treturn -ENODEV;\n\n'
    )
    # HCI registration schedules power-on. Load the address first. The
    # existing setup callback skips the read once public_addr is populated.
    address = (
        b'\tbtmtkbgf_nvram_bdaddr(b);\n'
        b'\tif (!bacmp(&hdev->public_addr, BDADDR_ANY) ||\n'
        b'\t    !bacmp(&hdev->public_addr, BDADDR_NONE)) {\n'
        b'\t\thci_free_dev(hdev);\n'
        b'\t\treturn -ENODATA;\n'
        b'\t}\n'
    )
    return (source.replace(report, b'').replace(alloc, manual + alloc)
            .replace(wake, address + wake))


if __name__ == '__main__':
    target = Path(sys.argv[1]) / DRIVER
    target.write_bytes(prepare(target.read_bytes()))
