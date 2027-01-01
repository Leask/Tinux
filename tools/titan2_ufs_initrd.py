"""Assemble the passive UFS-only trial from audited local components."""

import gzip
from hashlib import sha256
from pathlib import Path
import re
import tempfile

from recovery_audit import scan
from titan2_md_initrd import Archive, BOOTSTRAP, HERE, RUNTIME
from titan2_ufs_control import ranges, require

GUARD = 'a26ea32d145ca3273c074e84a4b8999b6ebf147a4fc4d12a2b2d2ecdf97633fa'


def stripped(runtime):
    """Remove both native MD services from the pinned Python runtime."""
    require(sha256(runtime).hexdigest() == RUNTIME)
    data = gzip.decompress(runtime)
    pos = 0
    keep = bytearray()
    skip = {b'bin', b'bin/fsd', b'bin/rpcd'}
    while pos < len(data):
        header = data[pos:pos + 110]
        require(header.startswith(b'070701'))
        size = int(header[54:62], 16)
        length = int(header[94:102], 16)
        start = pos + 110
        name = data[start:start + length - 1]
        end = ((start + length + 3) & ~3) + ((size + 3) & ~3)
        require(pos < end <= len(data))
        if name in skip:
            skip.remove(name)
        else:
            keep.extend(data[pos:end])
        pos = end
    require(not skip)
    return gzip.compress(bytes(keep), compresslevel=9, mtime=0)


def profiles(verified_initrd):
    """Extract only two regular files from the verified stable extensions."""
    files = {}
    for key in (b'tinux-layout', b'tinux-gpt'):
        require(verified_initrd.count(key + b'\0') == 1)
        at = verified_initrd.index(key + b'\0')
        start = verified_initrd.rindex(b'07070100000001', 0, at)
        end = (verified_initrd.index(b'TRAILER!!!\0', at) + 14) & ~3
        files[key] = scan(verified_initrd[start:end], {key})[key]
    layout = files[b'tinux-layout']
    gpt = files[b'tinux-gpt']
    lines = layout.splitlines()
    require(len(lines) == 78 and re.fullmatch(rb'board [0-9]+', lines[0]))
    require(all(re.fullmatch(rb'[0-9]+ [0-9]+', row) for row in lines[1:]))
    ranges(gpt.decode('ascii'), int(lines[0].split()[1]))
    return layout, gpt


def assemble(runtime, bootstrap, guard, verified_initrd, nonce, *,
             suspend=False, platform=False, serial=False, handoff=False, gpu=False):
    flags = suspend, platform, serial, handoff, gpu
    require(all(type(x) is bool for x in flags) and sum(flags) <= 1)
    require(sha256(bootstrap).hexdigest() == BOOTSTRAP)
    require(sha256(guard).hexdigest() == GUARD)
    require(re.fullmatch(b'[0-9a-f]{32}', nonce))
    layout, gpt = profiles(verified_initrd)
    files = Archive()
    files.put('init', bootstrap, 0o100555)
    files.put('libexec/ufs-guard', guard, 0o100555)
    files.put('tinux-layout', layout)
    files.put('tinux-gpt', gpt)
    files.put('nonce', nonce)
    files.put('passive-only')
    mode = b'suspend' if suspend else b'idle'
    if serial:
        mode = b'serial'
    if handoff:
        mode = b'handoff'
    if gpu:
        mode = b'gpu'
    files.put('ufs-profile', b'platform' if platform else mode)
    files.put('return-result')
    for module in ('md_bundle', 'ready', 'md_sleep', 'md_link', 'md_pid1',
                   'md_names', 'md_result'):
        name = 'titan2_' + module + '.py'
        files.file('libexec/' + name, HERE / name)
    files.file('libexec/tinux-md.py', HERE / 'titan2_ufs_control.py')
    with tempfile.TemporaryDirectory() as tmp:
        second = Path(tmp) / 'ufs.gz'
        files.write(second)
        return stripped(runtime) + second.read_bytes()
