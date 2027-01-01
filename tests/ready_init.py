#!/usr/bin/python3.13 -IBS
"""PID 1 for the diskless ARM64 synthetic CCCI replay only."""

import ctypes
import gzip
import os
from pathlib import Path
import sys
import traceback

LIBC = ctypes.CDLL(None, use_errno=True)


def mount(target, kind, options=None):
    if LIBC.mount(kind, target, kind, 0, options):
        raise OSError(ctypes.get_errno(), 'mount')


def check():
    compatible = Path('/proc/device-tree/compatible').read_bytes()
    if b'linux,dummy-virt' not in compatible.split(b'\0'):
        raise RuntimeError('expected virtual machine')
    with gzip.open('/proc/config.gz', 'rt') as config:
        lines = set(config.read().splitlines())
    if not {'# CONFIG_SCSI_UFSHCD is not set', 'CONFIG_MTK_CCCI=y',
            '# CONFIG_VIRTIO_BLK is not set', '# CONFIG_VIRTIO_NET is not set',
            'CONFIG_EXTRA_FIRMWARE=""'} <= lines:
        raise RuntimeError('unexpected kernel')
    if any(Path('/sys').glob('module/ufs*')) or list(Path('/dev').glob('ccci*')):
        raise RuntimeError('device unexpectedly present')
    for item in Path('/sys/block').iterdir():
        if not item.name.startswith(('loop', 'ram', 'zram')):
            raise RuntimeError('unexpected disk')
    if Path('/proc/swaps').read_text().count('\n') != 1:
        raise RuntimeError('unexpected swap')
    if sorted(os.listdir('/sys/class/net')) != ['lo']:
        raise RuntimeError('unexpected network')
    print('TINUX_VM_ONLY no-ufs no-disk no-modem no-network', flush=True)


def exercise():
    os.chdir('/trial')
    os.umask(0o077)
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)
    sys.path.insert(0, '/trial/tests')
    from ready_pair import replay
    replay(Path('/trial/upstream'), False)
    replay(Path('/trial/checked'), True)
    sys.stdout.flush()


def main():
    if os.getpid() != 1 or os.uname().machine != 'aarch64':
        raise RuntimeError('not a VM boot')
    try:
        mount(b'/proc', b'proc')
        mount(b'/sys', b'sysfs')
        mount(b'/dev', b'devtmpfs')
        Path('/dev/pts').mkdir(exist_ok=True)
        mount(b'/dev/pts', b'devpts', b'mode=0620,ptmxmode=0666')
        check()
        if not os.fork():
            try:
                exercise()
            except BaseException:
                traceback.print_exc()
                os._exit(1)
            os._exit(0)
        if os.wait()[1]:
            raise RuntimeError('paired replay failed')
        print('TINUX_VM_REPLAY_OK', flush=True)
    except BaseException:
        traceback.print_exc()
        print('TINUX_VM_REJECT', flush=True)
    finally:
        LIBC.reboot(0x4321fedc)


if __name__ == '__main__':
    main()
