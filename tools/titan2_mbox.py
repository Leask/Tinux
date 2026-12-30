"""Handle the optional MCUPM init register on the pinned Titan 2 kernel."""

from hashlib import sha256
from pathlib import Path
import sys

DRIVER = 'drivers/soc/mediatek/mtk-mbox.c'
PIN = 'f7073497b98b1d30bcf4db2de7267b2a99a83da478d3d598ee26ed946b820471'

# MT6878 uses preallocated SRAM. Only the optional init register can be
# absent. Preserve errors for a resource that exists but fails to map.
MAP = '''\t\tminfo->init_base_reg = devm_ioremap_resource(dev, res);
\t\tif (IS_ERR((void const *) minfo->init_base_reg))
\t\t\tpr_err("MBOX %d can't find init reg\\n", mbox);
'''
OPTIONAL = '''\t\tminfo->init_base_reg = NULL;
\t\tif (res) {
\t\t\tminfo->init_base_reg = devm_ioremap_resource(dev, res);
\t\t\tif (IS_ERR(minfo->init_base_reg))
\t\t\t\tgoto mtk_mbox_probe_fail;
\t\t}
'''
WRITE = '\twritel(addr, minfo->init_base_reg);'
GUARD = '''\tif (IS_ERR_OR_NULL(minfo->init_base_reg))
\t\treturn MBOX_CONFIG_ERR;
'''


def patch(source: str) -> str:
    """Also reject base-address updates on channels without this register."""
    if source.count(MAP) != 1 or source.count(WRITE) != 1:
        raise ValueError('unexpected mailbox source')
    return source.replace(MAP, OPTIONAL).replace(WRITE, GUARD + WRITE)


def apply(root: Path) -> None:
    path = root / DRIVER
    if path.is_symlink() or not path.is_file():
        raise ValueError('expected a regular mailbox source')
    data = path.read_bytes()
    if sha256(data).hexdigest() != PIN:
        raise ValueError('wrong mailbox driver revision')
    path.write_text(patch(data.decode('utf-8')), encoding='utf-8')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Pass the private kernel source directory.')
    apply(Path(sys.argv[1]))
