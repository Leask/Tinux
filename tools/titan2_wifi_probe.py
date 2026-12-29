"""Adapt the pinned built-in Titan 2 Wi-Fi driver for encrypted Debian."""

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
    source = source.replace(call + b'\n', b'').replace(before, guard + before)
    # Only the SoC driver copies mt7921_ops. Keep IPv6 in mac80211 and
    # avoid the unsupported unified ND command on this firmware.
    marker = b'\tfeatures = fw_features;'
    copy = b'\tops = devm_kmemdup(pdev_dev, &mt7921_ops,'
    alloc = b'\tmdev = mt76_alloc_device('
    if any(source.count(part) != 1 for part in (copy, marker, alloc)):
        raise ValueError('unexpected SoC operations layout')
    if not (source.index(copy) < source.index(marker)
            < source.index(alloc)):
        raise ValueError('unexpected SoC operations order')
    skip_nd = (
        b'#if IS_ENABLED(CONFIG_IPV6)\n'
        b'\t/* SoC firmware lacks the unified ND offload command. */\n'
        b'\tops->ipv6_addr_change = NULL;\n'
        b'#endif\n'
    )
    return source.replace(marker, skip_nd + marker)


if __name__ == '__main__':
    path = Path(sys.argv[1]) / DRIVER
    path.write_bytes(prepare(path.read_bytes()))
