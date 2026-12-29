"""Defer the built-in Titan 2 Wi-Fi probe until private RF data is present."""

import hashlib
import sys
from pathlib import Path


SOURCE = '7108842a5f88d2b1ef016cc4422edf0aed470c85cb2a2212f7f5b2ce99182f6d'
DRIVER = 'drivers/net/wireless/mediatek/mt76/mt7921/soc.c'


def prepare(source: bytes) -> bytes:
    """Edit only the pinned driver's probe, before wakeup or radio power."""
    if hashlib.sha256(source).hexdigest() != SOURCE:
        raise ValueError('expected the unmodified, pinned Titan 2 driver')
    before = b'\tplatform_set_drvdata(pdev, soc);'
    call = b'\tmt7921_soc_load_nvram(soc);\n'
    if (source.count(before) != 1 or source.count(call) != 1
            or call + b'\n' not in source):
        raise ValueError('unexpected probe layout')
    guard = (
        b'\t/* Tinux binds this device again after encrypted root unlock. */\n'
        + call
        + b'\tif (!soc->fem_tags_len || !is_valid_ether_addr(soc->nvram_mac)) {\n'
        b'\t\tret = -ENODEV;\n'
        b'\t\tgoto err_free_dev;\n'
        b'\t}\n'
    )
    return source.replace(call + b'\n', b'').replace(before, guard + before)


if __name__ == '__main__':
    path = Path(sys.argv[1]) / DRIVER
    path.write_bytes(prepare(path.read_bytes()))
