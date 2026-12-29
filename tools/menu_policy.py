"""Produce the manual-only preflight build of Serlk/titan2-boot.

Run against a disposable checkout of the pinned GPL upstream. The resulting
loader and modified upstream sources retain their upstream licensing.
"""

import argparse
from hashlib import sha256
from pathlib import Path

UPSTREAM = '03b4a2b27410a929363b34ae81cfd0277fc182ba2697b850d59f742224e0b5fc'

# QEMU virt has a PL011 but no handset keypad. Drive the same run() function
# past the automatic dispatch point. This code is absent from the board build.
VIRTUAL_KEYS = r'''
#ifdef T2_QEMU
    log_puts("TINUX_WAIT_FOR_KEY\n");
    for (;;) {
        if (mmio_read32(0x09000018UL) & (1u << 4))
            continue;
        u32 key = mmio_read32(0x09000000UL) & 255;
        if (n_items == 5 && (key == 'd' || key == 'r'))
            run(&items[key == 'r'], lk_fdt);
    }
#endif
'''


def patch(source: bytes) -> bytes:
    """Disable both forms of automatic Linux dispatch for this trial."""
    if sha256(source).hexdigest() != UPSTREAM:
        raise ValueError('unexpected loader source')
    code = source.decode()
    start = code.index('\tif (n_items > 3 && !timeout_us)')
    end = code.index('\tkey_init();', start)
    code = code[:start] + VIRTUAL_KEYS + code[end:]
    edits = {
        'counting = n_items > 3 && timeout_us;': 'counting = 0;',
        '\tif (n_items <= 3)\n\t\tdraw_status':
            '\tif (n_items > 3)\n'
            '\t\tdraw_status("Manual selection only", COL_FG);\n'
            '\telse\n\t\tdraw_status',
    }
    for old, new in edits.items():
        if code.count(old) != 1:
            raise ValueError('loader source anchor')
        code = code.replace(old, new)
    return code.encode()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('main', type=Path)
    path = parser.parse_args().main
    path.write_bytes(patch(path.read_bytes()))
