"""Exercise Serlk's foreground daemons with synthetic ports in radio_replay.sh."""

from contextlib import contextmanager
import os
from pathlib import Path
import pty
import runpy
import select
import socket
import struct
import subprocess
import tty


# Substitute only the positive RPC case's shared window. Real PTYs reject
# mmap, which is also exercised against the unmodified linker configuration.
WINDOW = r'''
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>

void *__real_mmap(void *, size_t, int, int, int, off_t);

void *__wrap_mmap(void *addr, size_t len, int prot, int flags, int fd, off_t off)
{
    if (addr || len != 65536 || prot != (PROT_READ | PROT_WRITE) ||
        flags != MAP_SHARED || !isatty(fd) || off)
        return MAP_FAILED;
    int window = open("window", O_RDWR | O_NOFOLLOW | O_CLOEXEC);
    if (window < 0)
        return MAP_FAILED;
    void *result = __real_mmap(addr, len, prot, flags, window, off);
    close(window);
    return result;
}
'''


def require(ok, label):
    if not ok:
        raise RuntimeError(label)


@contextmanager
def serve(args, listener, *, error=None, notify=True):
    master, slave = pty.openpty()
    proc = None
    try:
        tty.setraw(slave)
        env = {'LC_ALL': 'C'}
        if notify:
            env['NOTIFY_SOCKET'] = listener.getsockname()
        proc = subprocess.Popen(
            [*args, '-d', os.ttyname(slave)], env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE)
        if error:
            _, log = proc.communicate(timeout=4)
            require(proc.returncode == 1 and error in log, 'wrong refusal')
        else:
            msg, info, flags, _ = listener.recvmsg(64, socket.CMSG_SPACE(12))
            cred = (socket.SOL_SOCKET, socket.SCM_CREDENTIALS,
                    struct.pack('3i', proc.pid, os.getuid(), os.getgid()))
            require(not flags and msg == b'READY=1' and info == [cred],
                    'missing or misattributed readiness')
            require(proc.poll() is None, 'unexpected daemon exit')
        yield master
        if not error:
            proc.terminate()
            proc.communicate(timeout=3)
            require(proc.returncode == 0, 'service shutdown')
        require(not select.select([listener], [], [], 0)[0], 'extra READY')
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.communicate()
        os.close(master)
        os.close(slave)


def exchange(fd, frames, expected):
    request, = frames
    require(os.write(fd, request) == len(request), 'short request')
    size = len(expected) + 20
    reply = b''
    while len(reply) < size:
        require(select.select([fd], [], [], 2)[0], 'no daemon reply')
        part = os.read(fd, 4096)
        require(part, 'port closed')
        reply += part
    require(reply[20:] == expected, 'unexpected reply payload')


def exercise(listener):
    root = Path('sandbox')
    root.mkdir()
    record = Path('nvdata/md/NVRAM/NVD_DATA/D2A0_007')
    base = root / 'ro' / record
    base.parent.mkdir(parents=True)
    fs = ['tools/ccci-fsd/t2-ccci-fsd', '-r', root]
    fsd = runpy.run_path('tools/ccci-fsd/tests/test_replay.py')
    rpcd = runpy.run_path('tools/ccci-rpcd/tests/test_replay.py')
    marker = b'Tinux FS readiness failed'
    data = bytes(192 + 2 * 1120)
    base.write_bytes(data)
    with serve(fs, listener, error=marker):
        pass  # missing V:
    (root / 'ro/nvdata/md_cmn').mkdir()
    base.write_bytes(data[:-1])
    with serve(fs, listener, error=marker):
        pass
    base.write_bytes(data)
    shadow = root / 'rw' / record
    shadow.parent.mkdir(parents=True)
    shadow.write_bytes(data[:-1])
    with serve(fs, listener, error=marker):
        pass
    shadow.unlink()
    with serve(fs, listener, error=marker, notify=False):
        pass

    image = Path('container')
    window = Path('window')
    window.write_bytes(bytes(65536))
    rpc = ['tools/ccci-rpcd/t2-ccci-rpcd', '-L']
    missing = b'Tinux requires a container'
    with serve(rpc, listener, error=missing):
        pass
    rpc.extend(['-m', image])
    for option in (['-b'], ['-w', '4096']):
        with serve(rpc + option, listener, error=missing):
            pass
    image.write_bytes(bytes(512))
    with serve(rpc, listener, error=b'no section magic'):
        pass
    image.write_bytes(rpcd['container'](rpcd['DRDI'])[0])
    with serve(rpc, listener, error=b'mmap of 65536'):
        pass
    subprocess.run([
        'cc', '-std=c11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror',
        '-o', 'rpc-test', *sorted(Path('tools/ccci-rpcd/src').glob('*.c')),
        '-x', 'c', '-', '-Wl,--wrap=mmap', '-l:libsystemd.so.0',
    ], input=WINDOW.encode(), check=True, timeout=30)
    rpc[0] = './rpc-test'
    with serve(rpc, listener, error=b'Tinux RPC readiness', notify=False):
        pass
    with serve(fs, listener) as left, serve(rpc, listener) as right:
        exchange(left, fsd['req'](fsd['GET_DRIVE'], 4, 1, 0),
                 fsd['stream'](ord('Z')))
        for seq, operation, code in (
            (1, rpcd['drdi_init'](1, [(0, 256)]), 3),
            (2, rpcd['drdi_copy'](2, [(0, 0, 256)]), 255),
        ):
            exchange(right, rpcd['req'](rpcd['OP_DRDI'], operation),
                     rpcd['stream'](0, rpcd['status'](0, seq, code)))
        require(window.read_bytes() == rpcd['DRDI'][:256] + bytes(65536 - 256),
                'DRDI copy or bounds')
    print('notify: 10 refusals, 2 ready PIDs, GetDrive, DRDI INIT/COPY OK')


if __name__ == '__main__':
    require(os.getuid() and os.uname().machine == 'aarch64'
            and os.listdir('/sys/class/net') == ['lo']
            and not list(Path('/dev').glob('ccci*')), 'offline guest only')
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        sock.settimeout(4)
        sock.bind(str(Path.cwd() / 'notify'))
        exercise(sock)
