"""Build an offline MT6878 packet test from the pinned Serlk driver."""

import argparse
from hashlib import sha256
from pathlib import Path

BASE = Path('drivers/net/wwan/mtk_ccci')
PINS = {
    'mtk_ccci.h':
        'd1dc2b8e51b41aaed9b1e61ac0ee06d190ef830c9e04176ea09eb98b28429d22',
    'mtk_ccci_rpc.c':
        '7d9eb5d9892eba3c78c755c9126cd9fee3b5445496eafb6904b54d0763ee0db2',
}


def pinned(root: Path, name: str) -> str:
    path = root / BASE / name
    if path.is_symlink() or not path.is_file():
        raise ValueError('missing regular CCCI file')
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != PINS[name]:
        raise ValueError('unrecognized CCCI source')
    return raw.decode()


def source(root: Path) -> str:
    header = pinned(root, 'mtk_ccci.h')
    rpc = pinned(root, 'mtk_ccci_rpc.c')
    # Use Serlk's protocol types and the in-kernel sender. Keep only the
    # receive argument walk. The fixture owns dispatch and packet lifetime.
    definitions = (
        header[header.index('struct mtk_ccci_header {'):
               header.index('#define MTK_CCCI_H_SEQ')]
        + header[header.index('enum mtk_ccci_channel {'):
                 header.index('#define MTK_CCCI_Q_RPC')].split('};')[0] + '};\n'
        + header[header.index('#define MTK_CCCI_Q_RPC'):
                 header.index('#define MTK_CCCI_Q_FS')]
        + rpc[rpc.index('#define RPC_GET_GPIO_NUM'):
              rpc.index('/* GET_EINT_ATTR: attributes')]
        + rpc[rpc.index('struct mtk_ccci_rpc_arg {'):
              rpc.index('/* CCCI_LHIF_MAPPING:')]
        + '#define RPC_REPLY_MAX 88\n'
        + rpc[rpc.index('struct mtk_ccci_rpc_reply {'):
              rpc.index('/*\n * The pin behind')]
    )
    send = rpc[rpc.index('static int mtk_ccci_rpc_send('):
               rpc.index('/**\n * mtk_ccci_rpc_recv()')]
    receive = rpc[rpc.index('\tif (skb->len > RPC_MAX_BUF)'):
                  rpc.index('\tr = kzalloc(sizeof(*r), GFP_KERNEL);')]
    text = Path(__file__).with_suffix('.c').read_text()
    parts = [('DEFS', definitions), ('SEND', send),
             ('WALK', receive.expandtabs(4))]
    for name, part in parts:
        marker = f'/* TINUX_RPC_{name} */'
        if text.count(marker) != 1 or not part.strip():
            raise ValueError('invalid RPC insertion')
        text = text.replace(marker, part)
    return text


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel', type=Path)
    print(source(parser.parse_args().kernel))
