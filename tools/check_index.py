"""Reject unreviewed paths, secrets and binary data in the Git index."""

import re
import subprocess
import sys
from pathlib import PurePosixPath

LIMIT = 256 * 1024
PRIVATE = re.compile(
    rb'(?i)(?:-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|'
    rb'AGE-SECRET-KEY-1[0-9A-Z]+|'
    rb'(?:github_pat_|gh[pousr]_)[a-z0-9_]{20,}|'
    rb'AKIA[A-Z0-9]{16}|'
    rb'/(?:Users|Volumes|home)/[^/\s]+/|'
    rb'(?<!\w)(?:serialno|imei[12]?|iccid|imsi|android_id|'
    rb'password|access_token|api_key)\s*[\x22\x27]?\s*[:=]\s*\S+|'
    rb'(?<![0-9])\d{15}(?![0-9])|'
    rb'\b(?:[\da-f]{2}:){5}[\da-f]{2}\b)'
)


def git(*args: str) -> bytes:
    return subprocess.check_output(['git', *args])


def paths() -> set[bytes]:
    """Use the staged allowlist, even when the work tree has other edits."""
    lines = git('show', ':.gitignore').splitlines()
    return {s[2:] for s in lines if s.startswith(b'!/') and not s.endswith(b'/')}


def check() -> int:
    allowed = paths()
    rejected = False
    for item in git('ls-files', '--stage', '-z').split(b'\0'):
        if not item:
            continue
        entry, name = item.split(b'\t', 1)
        mode, oid, stage = entry.decode('ascii').split()
        if (stage != '0' or mode not in ('100644', '100755')
                or name not in allowed):
            print('Rejected an unapproved path or file type.', file=sys.stderr)
            rejected = True
            continue
        path = PurePosixPath(name.decode('utf-8'))
        if int(git('cat-file', '-s', oid)) > LIMIT:
            print(f'{path}: exceeds 256 KiB', file=sys.stderr)
            rejected = True
            continue
        data = git('cat-file', 'blob', oid)
        try:
            data.decode('utf-8')
        except UnicodeDecodeError:
            rejected = True
            print(f'{path}: invalid UTF-8', file=sys.stderr)
        if b'\0' in data or PRIVATE.search(data):
            print(f'{path}: binary or potentially private content', file=sys.stderr)
            rejected = True
    return int(rejected)


if __name__ == '__main__':
    raise SystemExit(check())
