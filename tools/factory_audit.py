"""Audit the official V01.00.14 TEE factory package entirely offline."""

import argparse
import hashlib
from pathlib import Path, PurePosixPath
import sys
import xml.etree.ElementTree as ET
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boot_ram import check_file  # noqa: E402
from slot_map import BASES  # noqa: E402
from super_image import audit_super  # noqa: E402
from verify_backup import LAYOUT  # noqa: E402

FACTORY = 'd0d5931750abb617150a034055441ad0f6925628cd26a6f5140030b13e02163d'
BYTES = 3743249119
ROOT = Path(__file__).resolve().parents[1]


def select(bundle: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    files = {}
    for entry in bundle.infolist():
        if entry.is_dir():
            continue
        path = PurePosixPath(entry.filename)
        if (path.is_absolute() or '..' in path.parts or '\\' in entry.filename
                or path.name in files or entry.flag_bits & 1):
            raise ValueError('Ambiguous or unsupported factory entry')
        files[path.name] = entry
    return files


def scatter(data: bytes) -> list[str]:
    """Check only the UFS plan. The file also contains an eMMC layout."""
    root = ET.fromstring(data)
    cfg = root.find('general/config_version')
    if (cfg is None or cfg.findtext('platform') != 'MT6878'
            or cfg.findtext('project') != 'g71v78c2k_dfl_tee'):
        raise ValueError('Unexpected factory target')
    entries = root.findall("storage_type[@name='UFS']/partition_index")
    lookup = {item.findtext('partition_name'): item for item in entries}
    if len(lookup) != len(entries):
        raise ValueError('Ambiguous UFS map')
    for name, (size, _, _) in LAYOUT.items():
        for suffix in ('_a', '_b'):
            item = lookup[name + suffix]
            if (int(item.findtext('partition_size'), 0) != size
                    or item.findtext('region') != 'UFS_LU2'):
                raise ValueError('UFS map differs from measured slot sizes')
    if (int(lookup['super'].findtext('partition_size'), 0) != 9 << 30
            or lookup['userdata'].findtext('operation_type') != 'NEEDRESIZE'):
        raise ValueError('Unexpected dynamic storage layout')
    return [name for name, item in lookup.items()
            if item.findtext('is_download') == 'true']


def compare_image(bundle: zipfile.ZipFile, entry: zipfile.ZipInfo,
                  digest: str) -> int:
    """Check exact data or zero-extension to the OTA's 4 KiB boundary."""
    with bundle.open(entry) as stream:
        check = hashlib.file_digest(stream, 'sha256')
    if check.hexdigest() == digest:
        return 0
    gap = -entry.file_size % 4096
    check.update(bytes(gap))
    if not gap or check.hexdigest() != digest:
        raise ValueError(f'Unexpected SHA-256 for {entry.filename}')
    return gap


def run(factory: Path, folder: Path) -> None:
    for path in (factory, folder):
        if root_inside(path):
            raise ValueError('Use private files outside the project')
    if factory.stat().st_size != BYTES or factory.is_symlink():
        raise ValueError('Expected standard TEE .14 factory archive')
    check_file(factory, FACTORY)
    print('Factory length and SHA-256 match.', flush=True)
    checks = folder / 'SHA256SUMS'
    check_file(checks,
               'f651d9fcc9e8e3b516ae8c052217f00bae225dd36418e5f31fb2ed5408933d78')
    digests = {}
    for line in checks.read_text().splitlines():
        sha, name = line.split('  ')
        digests[name.removesuffix('.img')] = sha
    with zipfile.ZipFile(factory) as bundle:
        files = select(bundle)
        selected = scatter(bundle.read(files['MT6878_Android_scatter.xml']))
        print('UFS download flags', len(selected), 'including userdata',
              'userdata' in selected)
        direct = sorted(set(digests) - set(BASES))
        if len(direct) != 27:
            raise ValueError('Unexpected OTA image count')
        exact = 0
        for name in direct:
            filename = name + '.img'
            if name == 'preloader_raw':
                filename = 'preloader_g71v78c2k_dfl_tee.bin'
            gap = compare_image(bundle, files[filename], digests[name])
            exact += gap == 0
            print(name, 'zero-extension bytes', gap)
        print('Exact matches', exact, 'zero-extended matches',
              len(direct) - exact, flush=True)
        with bundle.open(files['super.img']) as stream:
            holes = audit_super(stream, digests)
        for name in sorted(BASES):
            print(name, 'expanded OTA match, unspecified bytes', holes[name])
        print('No device access, boot or restore tested.')


def root_inside(path: Path) -> bool:
    resolved = path.resolve(strict=True)
    return ROOT in (resolved, *resolved.parents)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('factory', type=Path)
    parser.add_argument('folder', type=Path)
    run(**vars(parser.parse_args()))
