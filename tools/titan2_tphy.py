"""Register debugfs files once per T-PHY instance on the pinned kernel."""

from hashlib import sha256
from pathlib import Path
import sys

DRIVER = 'drivers/phy/mediatek/phy-mtk-tphy.c'
SOURCE = '9ff13eeeaf0878edb686ccbc89a061d038ee9015906c74ef6c479cb9dd0145b5'
FIELD = b'\tbool software_role_switch;\n'
CREATE = b'\tdebugfs_create_file("type",'
FLAG = b'\tbool debugfs_registered;\n'
GUARD = (
    b'\t/* PHY core serializes xlate and owns the files until release. */\n'
    b'\tif (inst->debugfs_registered)\n'
    b'\t\treturn;\n'
    b'\tinst->debugfs_registered = true;\n\n'
)


def prepare(source: bytes) -> bytes:
    """Keep the second consumer's PHY setup, including role switching."""
    if sha256(source).hexdigest() != SOURCE:
        raise ValueError('expected the pinned, unmodified T-PHY driver')
    if source.count(FIELD) != 1 or source.count(CREATE) != 1:
        raise ValueError('unexpected T-PHY layout')
    return source.replace(FIELD, FIELD + FLAG).replace(CREATE, GUARD + CREATE)


if __name__ == '__main__':
    path = Path(sys.argv[1]) / DRIVER
    path.write_bytes(prepare(path.read_bytes()))
