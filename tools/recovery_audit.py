"""Verify recovery contents and OTA trust for the standard TEE V01.00.14."""

import argparse
import hashlib
import io
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from inspect_ota import inspect  # noqa: E402
from stock_boot import GENERIC, VENDOR, fragments, verified  # noqa: E402

OTA = 'b88874767cbab8806c118495dc36088f7d12fad6c4581f40acfd457fc03a4fb5'
SIZE = 3144634024
OTACERTS_SHA256 = 'dc1d16796f5574580c339544699908901761eb8368363b55eefee1416a2e61e2'
CERT_PATH = b'system/etc/security/otacerts.zip'
NEEDED = {
    CERT_PATH, b'system/bin/recovery', b'system/bin/update_engine_sideload',
    b'system/bin/fastbootd', b'system/etc/recovery.fstab',
}


def scan(data: bytes, needed: set[bytes] | None = NEEDED) -> dict[bytes, bytes]:
    """Select regular newc files in memory. None checks every member."""
    pos = 0
    files = {}
    while True:
        head = data[pos:pos + 110]
        if len(head) != 110 or head[:6] != b'070701':
            raise ValueError('Invalid newc header')
        mode = int(head[14:22], 16)
        size = int(head[54:62], 16)
        length = int(head[94:102], 16)
        pos += 110
        name = data[pos:pos + length]
        if not 2 <= length <= 4096 or not name.endswith(b'\0'):
            raise ValueError('Invalid member name')
        label = name[:-1]
        start = (pos + length + 3) & ~3
        end = start + size
        pos = (end + 3) & ~3
        if end > len(data) or b'\0' in label:
            raise ValueError('Invalid member bounds')
        if label == b'TRAILER!!!':
            if size or any(data[pos:]):
                raise ValueError('Unexpected data after trailer')
            return files
        if needed is not None and label not in needed:
            continue
        if label in files or not stat.S_ISREG(mode) or not size:
            raise ValueError('Invalid or duplicate newc file')
        files[label] = data[start:end]


def recovery_key(folder: Path) -> bytes:
    parts = fragments(verified(folder / 'vendor_boot.img', VENDOR),
                      verified(folder / 'init_boot.img', GENERIC))
    files = {}
    for fragment in parts:
        archive = subprocess.check_output(
            ['lz4', '-qdc'], input=fragment, timeout=25)
        selected = scan(archive)
        if CERT_PATH in files and CERT_PATH in selected:
            raise ValueError('Conflicting trust stores')
        files.update(selected)
    if set(files) != NEEDED:
        raise ValueError('Missing recovery artifacts')
    store = files[CERT_PATH]
    if hashlib.sha256(store).hexdigest() != OTACERTS_SHA256:
        raise ValueError('Recovery trust store differs from stock Android')
    with zipfile.ZipFile(io.BytesIO(store)) as keys:
        if keys.namelist() != ['releasekey.x509.pem']:
            raise ValueError('Unexpected signer set')
        return keys.read('releasekey.x509.pem')


def envelope(footer: bytes, total: int) -> tuple[int, int]:
    start, marker, length = struct.unpack('<3H', footer)
    if not 6 < start <= length < total - 22 or marker != 0xffff:
        raise ValueError('Invalid signed ZIP footer')
    return total - length - 2, start - 6


def check_signature(ota: Path, work: Path, pem: bytes) -> None:
    # The only accepted CMS signer is the exact public certificate from
    # recovery. Use OpenSSL for signature verification, no web PKI lookup.
    with tempfile.TemporaryDirectory(dir=work) as tmp, ota.open('rb') as src:
        src.seek(-6, 2)
        signed, length = envelope(src.read(6), SIZE)
        src.seek(-6 - length, 2)
        sig, cert = Path(tmp) / 'ota.der', Path(tmp) / 'signer.pem'
        sig.write_bytes(src.read(length))
        cert.write_bytes(pem)
        src.seek(0)
        cmd = ['openssl', 'cms', '-verify', '-binary', '-inform', 'DER',
               '-in', sig, '-content', '/dev/stdin', '-nointern',
               '-certfile', cert, '-noverify']
        with subprocess.Popen(cmd, stdin=subprocess.PIPE,
                              stdout=subprocess.DEVNULL) as process:
            while signed:
                chunk = src.read(min(1 << 20, signed))
                if not chunk:
                    raise ValueError('Truncated signed OTA')
                process.stdin.write(chunk)
                signed -= len(chunk)
            process.stdin.close()
            if process.wait(timeout=30):
                raise ValueError('Unexpected OTA signature')


def run(folder: Path, ota: Path, work: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    for path in (folder, ota, work):
        path = path.resolve(strict=True)
        if root in (path, *path.parents):
            raise ValueError('Use private paths outside the repository')
    if not ota.is_file() or ota.is_symlink():
        raise ValueError('Expected a local OTA file')
    meta = inspect(ota, OTA, SIZE)
    if (meta.get('post-build-incremental') != 'V01.00.14'
            or meta.get('post-timestamp') != '1776829107'
            or 'pre-build' in meta):
        raise ValueError('Unexpected build or incremental OTA')
    print('Verified TEE OTA, payload and metadata.', flush=True)
    pem = recovery_key(folder)
    print('Recovery files present. Certificate store matches Android.', flush=True)
    check_signature(ota, work, pem)
    print('Verified OTA signature against recovery certificate.')
    print('No device install, sideload or recovery boot tested.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('folder', 'ota', 'work'):
        parser.add_argument(name, type=Path)
    os.umask(0o077)
    run(**vars(parser.parse_args()))
