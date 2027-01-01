"""Build a synthetic VM initramfs from pinned Serlk sources in ARM64 tmpfs."""

import argparse
import gzip
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PIN = '71a8011a8f9d383570b448bb44b3a2873a66f17d97c527259adae653cb333d14'


class Archive:
    """Deterministic newc metadata. Only explicitly selected inputs."""

    def __init__(self):
        self.entries = {}

    def put(self, name, data=b'', mode=stat.S_IFREG | 0o444, *, uid=0, dev=0):
        if name.startswith('/') or '..' in name.split('/'):
            raise ValueError('archive path')
        for directory in reversed(Path(name).parents):
            if directory != Path('.') and str(directory) not in self.entries:
                self.directory(str(directory))
        item = (data, mode, uid, dev)
        if self.entries.setdefault(name, item) != item:
            raise ValueError('duplicate path')

    def directory(self, name, *, uid=0):
        self.put(name, mode=stat.S_IFDIR | 0o755, uid=uid)

    def file(self, name, path, *, executable=False):
        mode = 0o555 if executable else 0o444
        self.put(name, path.read_bytes(), stat.S_IFREG | mode)

    def binary(self, path, *, name=None):
        self.file(name or str(path).lstrip('/'), path, executable=True)
        text = subprocess.check_output(['ldd', path], text=True)
        if 'not found' in text:
            raise RuntimeError('missing shared library')
        for lib in re.findall(r'(?:^|\s)(/[^ \n]+) \(', text, re.M):
            self.file(lib.lstrip('/'), Path(lib), executable=True)

    def write(self, target):
        self.put('TRAILER!!!', mode=0)
        with target.open('xb') as raw, gzip.GzipFile(
                filename='', mode='wb', fileobj=raw, mtime=0) as out:
            for inode, (name, item) in enumerate(self.entries.items(), 1):
                data, mode, uid, dev = item
                encoded = name.encode() + b'\0'
                values = (inode, mode, uid, uid, 1, 0, len(data), 0, 0,
                          dev >> 8, dev & 255, len(encoded), 0)
                header = '070701' + ''.join(f'{x:08x}' for x in values)
                chunk = header.encode() + encoded
                out.write(chunk + bytes(-len(chunk) % 4))
                out.write(data)
                out.write(bytes(-len(data) % 4))


def package(target, firmware, record):
    package = Archive()
    package.file('init', HERE / 'ready_init.py', executable=True)
    for directory in ('dev', 'proc', 'sys'):
        package.directory(directory)
    package.put('dev/console', mode=stat.S_IFCHR | 0o600, dev=0x501)
    package.directory('trial', uid=65534)
    package.directory('trial/sandbox', uid=65534)
    package.directory('trial/sandbox/ro/nvdata/md_cmn')
    package.put('trial/sandbox/ro/nvdata/md/NVRAM/NVD_DATA/D2A0_007', record)
    package.put('trial/container', firmware)
    for item in ('ready_pair.py', 'modem_ready.py'):
        package.file('trial/tests/' + item, HERE / item)
    for item in ('titan2_ready.py', 'titan2_md_sleep.py'):
        package.file('trial/tools/' + item, HERE.parent / 'tools' / item)
    for server in ('ccci-fsd', 'ccci-rpcd'):
        script = Path('tools') / server / 'tests/test_replay.py'
        package.file('trial/' + str(script), script)
    for name in ('tools/ccci-fsd/t2-ccci-fsd', 'tools/ccci-rpcd/t2-ccci-rpcd',
                 'rpc-test', 'upstream', 'checked'):
        package.binary(Path(name), name='trial/' + name)
    package.binary(Path('/usr/bin/python3.13'))
    std = Path('/usr/lib/python3.13')
    for file in sorted(std.rglob('*.py')):
        if 'site-packages' in file.parts or 'dist-packages' in file.parts:
            continue
        package.file(str(file.relative_to('/')), file)
    for file in sorted((std / 'lib-dynload').glob('*.so')):
        package.binary(file)
    package.write(target)


def compile_pair(kernel, tools, target):
    sys.path.insert(0, str(HERE))
    import ready_pair
    ready_pair.isolated()
    data = tools.read_bytes()
    if sha256(data).hexdigest() != PIN:
        raise ValueError('unexpected tools archive')
    subprocess.run(['tar', 'xzf', '-', '--strip-components=1'],
                   input=data, check=True)
    for server in ('ccci-fsd', 'ccci-rpcd'):
        path = Path('tools') / server
        result = subprocess.check_output([
            sys.executable, '-IB', HERE.parent / 'tools/titan2_modem_helpers.py',
            path])
        (path / 'src/main.c').write_bytes(result)
        subprocess.run(['make', '-s', '-C', path, 'LDFLAGS=-l:libsystemd.so.0'],
                       env={**os.environ, 'CFLAGS': '-O2 -g0 -Werror'},
                       check=True)
    subprocess.run([sys.executable, '-IB', HERE / 'modem_ready.py'],
                   check=True)
    for checked in (False, True):
        ready_pair.build(kernel, checked, sanitize=False)
    record = bytes(2432)
    image = Path('container').read_bytes()
    package(target, image, record)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('kernel', type=Path)
    cli.add_argument('archive', type=Path)
    cli.add_argument('out', type=Path)
    args = cli.parse_args()
    if sys.version_info[:2] != (3, 13):
        cli.error('requires Debian 13 ARM64 Python 3.13')
    kernel = args.kernel.resolve(strict=True)
    archive = args.archive.resolve(strict=True)
    target = args.out.absolute()
    origin = Path.cwd()
    with tempfile.TemporaryDirectory() as work:
        try:
            if subprocess.check_output(
                    ['findmnt', '-n', '-o', 'FSTYPE', '-T', work],
                    text=True).strip() != 'tmpfs':
                cli.error('requires tmpfs')
            os.chdir(work)
            compile_pair(kernel, archive, target)
        finally:
            os.chdir(origin)
