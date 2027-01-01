"""Reproduce the two member newc archive for the attended RAM trial."""

from hashlib import sha256
from pathlib import Path
import re
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'tests'))
from ready_ram import Archive  # noqa: E402

# Private builder inputs are never included in this common runtime.
BOOTSTRAP = '93371e448b11f6c6f07a7feb8a559c949213f80deb63116a9deb3728ae8ec1f5'
RUNTIME = '6b13933afad170f6d0f2e6359ea08ea02be751893d89eb1f8ee32bf9656f226e'


def assemble(runtime: bytes, bootstrap: bytes, reference: bytes,
             nonce: bytes, *, return_result: bool = False,
             probe_only: bool = False, platform_only: bool = False,
             passive_only: bool = False, idle_control: bool = False,
             ready_idle: bool = False, ready_gpu: bool = False,
             timing: bool = False) -> bytes:
    """Package a verified launcher. Include only the digest and token as pins."""
    if (sha256(bootstrap).hexdigest() != BOOTSTRAP or
            sha256(runtime).hexdigest() != RUNTIME or
            not re.fullmatch(b'[0-9a-f]{64}', reference) or
            not re.fullmatch(b'[0-9a-f]{32}', nonce)):
        raise ValueError('unexpected runtime or pins')
    modes = (return_result, probe_only, platform_only, passive_only)
    if not all(type(x) is bool for x in modes) or sum(modes) > 1:
        raise ValueError('expected a single explicit return mode')
    if type(idle_control) is not bool or (idle_control and not passive_only):
        raise ValueError('idle comparison requires a passive-only image')
    if type(ready_idle) is not bool or (ready_idle and not return_result):
        raise ValueError('READY idle requires the active result protocol')
    if type(ready_gpu) is not bool or (ready_gpu and (
            ready_idle or not return_result)):
        raise ValueError('READY GPU requires an exclusive active result')
    if type(timing) is not bool or (timing and not ready_gpu):
        raise ValueError('timing requires the diskless GPU protocol')
    files = Archive()
    if timing:
        files.put('md-timing')
    if ready_gpu:
        files.put('ready-gpu')
    if ready_idle:
        files.put('ready-idle')
    if idle_control:
        files.put('idle-control')
    if probe_only:
        files.put('probe-only')
    if platform_only:
        files.put('platform-only')
    if passive_only:
        files.put('passive-only')
    if return_result or platform_only or passive_only:
        files.put('return-result')
        files.file('libexec/titan2_md_names.py', HERE / 'titan2_md_names.py')
        files.file('libexec/titan2_md_result.py', HERE / 'titan2_md_result.py')
    for module in ('titan2_md_bundle.py', 'titan2_ready.py',
                   'titan2_md_sleep.py', 'titan2_md_link.py'):
        files.file('libexec/' + module, HERE / module)
    files.put('init', bootstrap, 0o100555)
    files.file('libexec/tinux-md.py', HERE / 'titan2_md_pid1.py')
    files.put('nonce', nonce)
    files.put('reference', reference)
    with tempfile.TemporaryDirectory() as folder:
        second = Path(folder) / 'init.cpio.gz'
        files.write(second)
        return runtime + second.read_bytes()


def runtime(target: Path) -> None:
    """Call under Debian 13 arm64 with -IBS after compiling both helpers."""
    import os
    if (os.uname().machine != 'aarch64' or os.geteuid() == 0
            or sys.version_info[:2] != (3, 13)
            or os.listdir('/sys/class/net') != ['lo']
            or any(Path('/dev').glob('ccci*'))):
        raise ValueError('requires isolated unprivileged ARM64 builder')

    # Enumerate imports using a fresh interpreter, excluding builder modules.
    import stat
    import subprocess
    import json
    script = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import titan2_md_pid1 as md
import _posixsubprocess, fcntl, encodings.ascii, encodings.utf_8
import encodings.latin_1, signal, locale, select, pwd, grp, encodings.utf_8_sig
md.sha256(b'')
files = {str(mod.__file__) for mod in list(sys.modules.values())
         if str(getattr(mod, '__file__', '')).startswith('/usr/lib/python3.13/')}
import json
print(json.dumps(sorted(files)))
"""
    paths = json.loads(subprocess.check_output(
        [sys.executable, '-IBS', '-c', script, HERE], text=True))
    files = Archive()
    for folder in ('dev', 'proc', 'sys', 'run'):
        files.directory(folder)
    files.put('dev/console', mode=stat.S_IFCHR | 0o600, dev=0x501)
    files.binary(Path('/usr/bin/python3.13'))
    for name in ('fsd', 'rpcd'):
        path = Path(f'tools/ccci-{name}/t2-ccci-{name}')
        files.binary(path, name='bin/' + name)
    for name in paths:
        path = Path(name)
        if path.suffix == '.so':
            files.binary(path)
        else:
            files.file(name.lstrip('/'), path)
    files.write(target)
    if sha256(target.read_bytes()).hexdigest() != RUNTIME:
        raise ValueError('review changed runtime before using it')
