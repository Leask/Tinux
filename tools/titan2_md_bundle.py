"""One RAM-only shipment. No tar extraction, compression or device metadata."""

from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import struct

HEADER = struct.Struct('>HI')
DIRECTORY = 0xffffffff
PREFIX = b'TINUX-MD-1\n'
FIRMWARE = '96249f6e08f50fee22ac0980e01d174860352a75aa255742e800d039ed752408'
IMAGE = 82046976
LIMIT = 84 << 20
RECORD = 'md/NVRAM/NVD_DATA/D2A0_007'


def name_ok(name: str) -> bool:
    parts = name.split('/')
    return (0 < len(name) <= 512 and len(parts) <= 32
            and parts[0] in ('md', 'md_cmn')
            and all(item not in ('.', '..') and
                    re.fullmatch(r'[ -~]{1,255}', item) for item in parts))


def pack(base: Path) -> bytes:
    """Use only on the offline guest's freshly extracted read-only copy."""
    data = bytearray(PREFIX)
    for root in ('md', 'md_cmn'):
        folder = base / root
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError('missing drive')
        for path in [folder, *sorted(folder.rglob('*'))]:
            key = path.relative_to(base).as_posix()
            if not name_ok(key):
                raise ValueError('record name')
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode):
                size = DIRECTORY
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                size = info.st_size
                if size > LIMIT:
                    raise ValueError('record size')
            else:
                raise ValueError('record type')
            data.extend(HEADER.pack(len(key), size))
            data.extend(key.encode('ascii'))
            if size != DIRECTORY:
                data.extend(path.read_bytes())
            if len(data) > LIMIT:
                raise ValueError('aggregate size')
    return bytes(data)


def records(data: bytes):
    """Require parent-first, unique entries and a non-empty reference."""
    if not data.startswith(PREFIX) or len(data) > LIMIT:
        raise ValueError('bundle prefix')
    offset = len(PREFIX)
    kinds = {}
    while offset < len(data):
        if offset + HEADER.size > len(data) or len(kinds) >= 65536:
            raise ValueError('record count or header')
        width, size = HEADER.unpack_from(data, offset)
        offset += HEADER.size
        end = offset + width
        if end > len(data):
            raise ValueError('truncated name')
        key = data[offset:end].decode('ascii')
        parent = key.rpartition('/')[0]
        if (not name_ok(key) or key in kinds
                or (parent and kinds.get(parent) != DIRECTORY)):
            raise ValueError('record hierarchy')
        kinds[key] = size
        offset = end
        if size == DIRECTORY:
            yield key, None
        else:
            offset += size
            if offset > len(data):
                raise ValueError('truncated content')
            yield key, memoryview(data)[end:offset]
    if (any(kinds.get(k) != DIRECTORY for k in ('md', 'md_cmn'))
            or kinds.get(RECORD) != 192 + 2 * 1120):
        raise ValueError('missing reference')


def validate(image, data, expected):
    if (len(image) != IMAGE or sha256(image).hexdigest() != FIRMWARE
            or sha256(data).hexdigest() != expected):
        raise ValueError('shipment digest')
    for _ in records(data):
        pass


def install(target: Path, image, data, expected: str, gid: int,
            image_gid: int | None = None) -> None:
    """Root owns the reference. Separate tmpfs overlay for the FSD."""
    validate(image, data, expected)
    target.mkdir(mode=0o750)
    os.chown(target, 0, gid)
    root = target / 'store'
    root.mkdir(mode=0o750)
    os.chown(root, 0, gid)
    root.chmod(0o750)
    base = root / 'ro/nvdata'
    base.mkdir(parents=True)
    for sub in (root / 'ro', base):
        os.chown(sub, 0, gid)
        sub.chmod(0o750)
    for key, body in records(data):
        path = base / key
        if body is None:
            path.mkdir()
        else:
            with path.open('xb') as stream:
                stream.write(body)
        os.chown(path, 0, gid)
        path.chmod(0o750 if body is None else 0o440)
    modem = target / 'modem.img'
    with modem.open('xb') as stream:
        stream.write(image)
    os.chown(modem, 0, gid if image_gid is None else image_gid)
    modem.chmod(0o440)
    target.chmod(0o751)
    # Do not grant the helper write access to the reference or its parent.
    writable = root / 'rw'
    writable.mkdir(mode=0o700)
    os.chown(writable, gid, gid)
    journal = root / 'journal.log'
    journal.touch(mode=0o600, exist_ok=False)
    os.chown(journal, gid, gid)
