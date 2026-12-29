"""Check an Android OTA offline against a previously trusted SHA-256."""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import zipfile


def fields(bundle: zipfile.ZipFile, name: str) -> dict[str, str]:
    info = bundle.getinfo(name)
    if info.file_size > 65536:
        raise ValueError('Unusually large metadata')
    out = {}
    for line in bundle.read(info).decode('utf-8').splitlines():
        key, sep, value = line.partition('=')
        if sep:
            if key in out:
                raise ValueError('Duplicate metadata field')
            out[key] = value
    return out


def inspect(path: Path, digest: str, size: int) -> dict[str, str]:
    if not re.fullmatch('[a-f0-9]{64}', digest):
        raise ValueError('Provide a lowercase SHA-256 from a trusted source')
    with path.open('rb') as src:
        if src.seek(0, 2) != size:
            raise ValueError('Wrong OTA size')
        src.seek(0)
        if hashlib.file_digest(src, 'sha256').hexdigest() != digest:
            raise ValueError('Wrong OTA digest')
        src.seek(0)
        with zipfile.ZipFile(src) as bundle:
            if len(bundle.infolist()) != len(set(bundle.namelist())):
                raise ValueError('Repeated ZIP entry')
            meta = fields(bundle, 'META-INF/com/android/metadata')
            if (meta.get('pre-device') != 'Titan_2'
                    or meta.get('ota-type') != 'AB'):
                raise ValueError('Expected Titan_2 A/B OTA')
            prop = fields(bundle, 'payload_properties.txt')
            info = bundle.getinfo('payload.bin')
            if info.file_size > size or info.file_size != int(prop['FILE_SIZE']):
                raise ValueError('Unexpected payload size')
            with bundle.open(info) as payload:
                if payload.read(4) != b'CrAU':
                    raise ValueError('Unexpected payload format')
                h = hashlib.sha256(b'CrAU')
                for chunk in iter(lambda: payload.read(1024 * 1024), b''):
                    h.update(chunk)
            if base64.b64encode(h.digest()).decode() != prop['FILE_HASH']:
                raise ValueError('Unexpected payload digest')
            return {k: v for k, v in meta.items() if k in {
                'pre-device', 'pre-build', 'post-build', 'post-timestamp',
                'post-security-patch-level', 'post-build-incremental', 'ota-type',
            }}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ota', type=Path)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--bytes', required=True, type=int)
    args = parser.parse_args()
    print(json.dumps(inspect(args.ota, args.sha256, args.bytes), indent=4))
