"""Build only the explicit two-entry RAM lab. No flash or USB sender."""

from hashlib import sha256
from pathlib import Path
import subprocess
import sys

from menu_lab import MD_NAMES, PACKER, PAGE, PARTITION, audit, v4

KERNEL = '586b9bc6f892ce8f077872ab15ead76e21f14de637ba1d3411f78869327c1615'
TREE = '04891b47b18a6ebb250a738bef3e3043e7407f3c96e7c9105de446beed7b6134'
READY_GPU_KERNEL = 'd46c882cf80e72bb0e36fc8d704da519f7ef6421cfb3b94a3ce720f65a2182ac'
UFS_KERNEL = '648c011e7e11ee2659870544f530b668bc895326d9ba364ed7f6d0f336b5e4d7'
GPU_KERNEL = '8888e7ba00ea1ee3e6e94830da6dad3bb3197e287d977fba6090d9b10cbb9bbd'
UFS_TREE = 'c337b197cbf21269ef0b6dcf15abfb551dd378b47104ff1a6ade582d3766fc3e'
LAB = b"""LABEL md
  MENU LABEL RAM MD ready
  LINUX /modem/Image.gz
  FDT /modem/board.dtb
  INITRD /modem/initramfs
  APPEND console=tty0 rdinit=/init noresume oops=panic panic=0 loglevel=7 \
mtk_ccci.power_ctrl=1 mtk_ccci.runtime_data=1 mtk_ccci.exception_off=0
"""


def config(installed: bytes, *, ufs_idle=False, ufs_suspend=False,
           ufs_platform=False, ufs_serial=False, ufs_handoff=False,
           ufs_gpu=False, ready_gpu=False, timing=False) -> bytes:
    """Keep Rescue exactly as supplied by the verified installed builder."""
    from titan2_gpu import installed_menu
    if installed != installed_menu():
        raise ValueError('unexpected baseline')
    flags = (ufs_idle, ufs_suspend, ufs_platform, ufs_serial,
             ufs_handoff, ufs_gpu)
    if any(type(flag) is not bool for flag in flags) or sum(flags) > 1:
        raise ValueError('explicit profile required')
    if type(ready_gpu) is not bool or (ready_gpu and any(flags)):
        raise ValueError('diskless GPU comparison cannot use UFS')
    if type(timing) is not bool or (timing and not ready_gpu):
        raise ValueError('timing requires the diskless GPU profile')
    entry = LAB
    if ready_gpu:
        entry = LAB.replace(b'RAM MD ready', b'RAM MD gpu').rstrip()
        entry += b' tinux.md_gpu=1'
        if timing:
            entry = entry.replace(b'RAM MD gpu', b'RAM MD timing')
            entry += b' tinux.md_timing=1'
        entry += b'\n'
    if any(flags):
        modes = (b'idle', b'suspend', b'platform', b'serial', b'handoff', b'gpu')
        mode = modes[flags.index(True)]
        entry = LAB.replace(b'RAM MD ready', b'RAM UFS ' + mode).rstrip()
        entry += b' tinux.ufs=board'
        if mode != b'idle':
            entry += b' tinux.ufs_' + mode + b'=1'
        entry += b'\n'
    _, label, rescue = installed.partition(b'LABEL rescue\n')
    if not label or b'tinux.rescue=1' not in rescue:
        raise ValueError('missing rescue')
    return (b'MENU TITLE Tinux RAM\nUFS off\nTIMEOUT 0\nDEFAULT rescue\n'
            + label + rescue + entry)


def pack(output: Path, loader: Path, packer: Path, stock: Path,
         original: dict[str, bytes], kernel: bytes, tree: bytes,
         ram: bytes, *, ufs_idle=False,
         ufs_suspend=False, ufs_platform=False,
         ufs_serial=False, ufs_handoff=False, ufs_gpu=False,
         ready_gpu=False, timing=False) -> dict[str, bytes]:
    conf = config(original['extlinux.conf'], ufs_idle=ufs_idle,
                  ufs_suspend=ufs_suspend, ufs_platform=ufs_platform,
                  ufs_serial=ufs_serial, ufs_handoff=ufs_handoff,
                  ufs_gpu=ufs_gpu, ready_gpu=ready_gpu,
                  timing=timing)
    pins = (READY_GPU_KERNEL if ready_gpu else KERNEL), TREE
    if ufs_gpu:
        pins = GPU_KERNEL, UFS_TREE
    elif any((ufs_idle, ufs_suspend, ufs_platform, ufs_serial, ufs_handoff)):
        pins = UFS_KERNEL, UFS_TREE
    if (sha256(kernel).hexdigest() != pins[0]
            or sha256(tree).hexdigest() != pins[1]
            or sha256(packer.read_bytes()).hexdigest() != PACKER):
        raise ValueError('unexpected lab component')
    files = {
        'extlinux.conf': conf,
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
