"""Guard three early probes in the pinned Titan 2 kernel source."""

from hashlib import sha256
from pathlib import Path
import sys

CORE = 'drivers/base/core.c'
MBOX = 'drivers/mailbox/mailbox.c'
RSI = 'arch/arm64/kernel/rsi.c'
PINS = {
    CORE: 'fa223c8f9f1bb40ca52c73f156439d311065e9be04efa2c6cf57039940e1c9fa',
    MBOX: '9d5e80a73f20b493686956e1af16d51a016f78de33e35b956dc10801a8b53918',
    RSI: '3e091cad2ae1db36568ace9b91c6517b87ab39378df1d08754a21a8713fa9fc7',
}

# The cycle walk must still run. Check status while holding the same
# write lock as device_links_driver_bound(). Do not take a supplier ref.
LINK = ('\tdevice_links_write_unlock();\n\n'
        '\tif (con->fwnode == link->consumer)')
PROXY = (
    '\t/* A proxy only delays sync_state until its parent probes. */\n'
    '\tif (con->fwnode != link->consumer &&\n'
    '\t    con->links.status == DL_DEV_DRIVER_BOUND) {\n'
    '\t\tdevice_links_write_unlock();\n'
    '\t\treturn -EINVAL;\n'
    '\t}\n'
)
# Preserve the errno and errors for malformed or out-of-range entries.
PARSE = r'''dev_err(dev, "%s: can't parse \"%s\" property\n", __func__, "mboxes");'''
OPTIONAL = (
    'if (ret == -ENOENT && !fwnode_property_present(fwnode, "mboxes"))\n'
    '\t\t\tdev_dbg(dev, "No mailbox property\\n");\n'
    '\t\telse\n\t\t\t' + PARSE
)
# This kernel predates a separate RSI build switch. Only skip the
# Realm guest SMC on this bare-metal board. Keep PSCI and other SMCs.
VERSION = '\tif (!rsi_version_matches())'
BOARD = (
    '\t/* Native Titan 2 firmware does not implement the Realm ABI. */\n'
    '\tif (of_machine_is_compatible("unihertz,titan2") &&\n'
    '\t    of_machine_is_compatible("mediatek,mt6878"))\n'
    '\t\treturn;\n'
)
INCLUDE = '#include <linux/psci.h>'
EDITS = {
    CORE: [(LINK, PROXY + LINK)],
    MBOX: [(PARSE, OPTIONAL)],
    RSI: [(INCLUDE, '#include <linux/of.h>\n' + INCLUDE),
          (VERSION, BOARD + VERSION)],
}


def prepare(root: Path) -> None:
    """Validate the complete source set before editing the guest copy."""
    prepared = {}
    for name, digest in PINS.items():
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'expected regular file {name}')
        data = path.read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f'unexpected source for {name}')
        source = data.decode('utf-8')
        for old, new in EDITS[name]:
            if source.count(old) != 1:
                raise ValueError(f'unexpected layout for {name}')
            source = source.replace(old, new)
        prepared[path] = source
    for path, source in prepared.items():
        path.write_text(source, encoding='utf-8')


if __name__ == '__main__':
    prepare(Path(sys.argv[1]))
