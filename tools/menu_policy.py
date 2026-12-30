"""Prepare manual and installed variants of Serlk/titan2-boot.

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


def installed(source: bytes) -> bytes:
    """Allow the countdown only on the installed two-entry Debian menu."""
    if sha256(source).hexdigest() != UPSTREAM:
        raise ValueError('unexpected loader source')
    code = source.decode()
    start = code.index('\tcounting = n_items > 3 && timeout_us;')
    end = code.index('\tkey_init();', start)
    # Do not retain upstream's immediate dispatch when TIMEOUT is zero.
    guard = """    counting = (mode == BOOTMODE_NORMAL || mode == BOOTMODE_SW_REBOOT)
        && timeout_us == 3000000 && conf.ufs == 0 && conf.n == 2
        && android < 0 && def == 0 && !strcmp(conf.def, "debian")
        && !strcmp(conf.entry[0].label, "debian")
        && !strcmp(conf.entry[0].title, "Debian 13")
        && !strcmp(conf.entry[1].label, "rescue");

"""
    code = code[:start] + guard + code[end:]
    # The first confirm edge pauses. A new edge starts the selection.
    # Keep upstream's movement, key-release detection and PMIC fallback.
    edits = {
        '\t*p++ = \'s\';\n\t*p = 0;':
            '    for (q = "s - key pauses"; *q && p < buf + 44; q++)\n'
            '        *p++ = *q;\n    *p = 0;',
        ('if (move || start) {\n\t\t\tif (counting) {\n'
         '\t\t\t\tcounting = 0;\n\t\t\t\tdraw_status(NULL, COL_FG);\n'
         '\t\t\t}'):
            """if (counting && (move || start)) {
            counting = 0;
            start = 0;
            draw_status("Countdown stopped", COL_FG);
            if (!move)
                disp_flush();
        }
        if (move || start) {""",
    }
    for old, new in edits.items():
        if code.count(old) != 1:
            raise ValueError('installed loader source anchor')
        code = code.replace(old, new)
    return code.encode()


def display(source: bytes) -> bytes:
    """Allow only the three-entry native display and fallback menu."""
    code = installed(source).decode()
    start = code.index('        && timeout_us == 3000000')
    end = code.index(';', start)
    guard = """        && timeout_us == 3000000 && conf.ufs == 0 && conf.n == 3
        && android < 0 && def == 0 && !strcmp(conf.def, "debian")
        && !strcmp(conf.entry[0].label, "debian")
        && !strcmp(conf.entry[0].title, "Debian 13 (DRM)")
        && !strcmp(conf.entry[0].kernel, "/debian/Image.gz")
        && !strcmp(conf.entry[0].fdt, "/debian/gauge.dtb")
        && !strcmp(conf.entry[0].initrd, "/linux/initramfs")
        && !strcmp(conf.entry[1].label, "rescue")
        && !strcmp(conf.entry[1].title, "USB Rescue")
        && !strcmp(conf.entry[1].kernel, "/rescue/Image.gz")
        && !strcmp(conf.entry[1].fdt, "/linux/board.dtb")
        && !strcmp(conf.entry[1].initrd, "/linux/initramfs")
        && !strcmp(conf.entry[2].label, "simple")
        && !strcmp(conf.entry[2].title, "Debian 13 (simpledrm)")
        && !strcmp(conf.entry[2].kernel, "/debian/Image.gz")
        && !strcmp(conf.entry[2].fdt, "/debian/simple.dtb")
        && !strcmp(conf.entry[2].initrd, "/linux/initramfs")
        && !strcmp(conf.entry[0].append, conf.entry[2].append)"""
    return (code[:start] + guard + code[end:]).encode()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('main', type=Path)
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument('--installed', action='store_true',
                        help='build the three-second installed menu')
    variant.add_argument('--display', action='store_true',
                         help='build the installed native and fallback menu')
    args = parser.parse_args()
    change = installed if args.installed else patch
    if args.display:
        change = display
    args.main.write_bytes(change(args.main.read_bytes()))
