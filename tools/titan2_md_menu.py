"""Build only the explicit two-entry RAM lab. No flash or USB sender."""

from hashlib import sha256
from pathlib import Path
import subprocess
import sys

from menu_lab import MD_NAMES, PACKER, PAGE, PARTITION, audit, v4

KERNEL = 'e0c08b2a86dbb0b5b94c822bae13e3d822e39a20f7c6dcabff11b8939ab33d25'
TREE = '78de0d68014974cdc8c5192ee09f40671cd54942589e2af4bbac5c2483ee22fe'
LAB = b"""LABEL md
  MENU LABEL RAM MD ready
  LINUX /modem/Image.gz
  FDT /modem/board.dtb
  INITRD /modem/initramfs
  APPEND console=tty0 rdinit=/init noresume oops=panic panic=0 loglevel=7 \
mtk_ccci.power_ctrl=1 mtk_ccci.runtime_data=1 mtk_ccci.exception_off=0
"""


def config(installed: bytes) -> bytes:
    """Keep Rescue exactly as supplied by the verified installed builder."""
    from titan2_gpu import installed_menu
    if installed != installed_menu():
        raise ValueError('unexpected baseline')
    _, label, rescue = installed.partition(b'LABEL rescue\n')
    if not label or b'tinux.rescue=1' not in rescue:
        raise ValueError('missing rescue')
    return (b'MENU TITLE Tinux RAM\nUFS off\nTIMEOUT 0\nDEFAULT rescue\n'
            + label + rescue + LAB)


def pack(output: Path, loader: Path, packer: Path, stock: Path,
         original: dict[str, bytes], kernel: bytes, tree: bytes,
         ram: bytes) -> dict[str, bytes]:
    if (sha256(kernel).hexdigest() != KERNEL
            or sha256(tree).hexdigest() != TREE
            or sha256(packer.read_bytes()).hexdigest() != PACKER):
        raise ValueError('unexpected lab component')
    files = {
        'extlinux.conf': config(original['extlinux.conf']),
        'modem/Image.gz': kernel,
        'rescue/Image.gz': original['rescue/Image.gz'],
        'linux/board.dtb': original['linux/board.dtb'],
        'linux/initramfs': original['linux/initramfs'],
        'modem/board.dtb': tree,
        'modem/initramfs': ram,
    }
    image = output / 'menu.img'
    cmd = [sys.executable, '-IB', packer, '--loader', loader, '--conf',
           output / 'extlinux.conf', '--android-boot', stock, '--out',
           image, '--load-addr', '0x40000000']
    for name in MD_NAMES:
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream:
            stream.write(files[name])
        if name != 'extlinux.conf':
            cmd += ['--file', f'{name}={target}']
    subprocess.run(cmd, stdout=subprocess.PIPE, check=True, timeout=90)
    blob = image.read_bytes()
    if len(blob) > PARTITION - 65536 - PAGE:
        raise ValueError('insufficient signature space')
    audit(blob, loader.read_bytes(), files, v4(stock.read_bytes())[1],
          0x40000000)
    return files
