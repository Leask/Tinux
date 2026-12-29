"""Test a normal user login over the dummy USB bus in an offline snapshot."""

import argparse
import os
from pathlib import Path
import subprocess
import sys

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
sys.path.insert(0, str(ROOT / 'tools'))
from boot_ram import binaries, check_file, extend, qemu  # noqa: E402
from crypt_menu import COMMON, scripts  # noqa: E402
from ufs_inventory import require  # noqa: E402


def run(args: argparse.Namespace) -> None:
    for key in ('kernel', 'initrd', 'helpers', 'root'):
        path = getattr(args, key).resolve()
        require(ROOT not in path.parents and ',' not in str(path),
                'use private input paths')
        check_file(path, getattr(args, key + '_sha256'))
        setattr(args, key, path)
    out = args.out.resolve()
    require(ROOT not in (out, *out.parents), 'use a private output path')
    out.mkdir(mode=0o700)
    rd = out / 'test.img'
    files = binaries(args.helpers)
    board = scripts(COMMON)
    for name in ('tinux-usb-login', 'tinux-usb.service'):
        require(board[name].count(b'11201000.usb0') == 1, 'controller binding')
        files[name] = board[name].replace(b'11201000.usb0', b'dummy_udc.0')
    pid1 = board['tinux-crypt']
    start = pid1.index(b'stage_login()')
    end = pid1.index(b'if [ -f /tinux-virtual ]; then cp', start)
    files['stage-login'] = pid1[start:end]
    files['tinux-init'] = (TESTS / 'usb_login_init.sh').read_bytes()
    files['terminal-test'] = (TESTS / 'usb_login_check.sh').read_bytes()
    extend(args.initrd, rd, files)
    cmd = qemu(args.kernel, rd, None, (
        'console=ttyAMA0 rdinit=/tinux-init panic=1 noresume tinux.stage=disk '
        'systemd.gpt_auto=0 systemd.mask=serial-getty@ttyAMA0.service '
        'systemd.wants=tinux-check.service'))
    cmd.extend(['-drive', f'if=virtio,file={args.root},format=raw,snapshot=on'])
    log = out / 'guest.log'
    with log.open('xb') as output:
        subprocess.run(cmd, check=True, timeout=100, stdin=subprocess.DEVNULL,
                       stdout=output, stderr=subprocess.STDOUT)
    lines = log.read_text(errors='replace').splitlines()
    for stage in ('TINUX_DEFAULT_OFF', 'NORMAL_LOGIN_PROMPT',
                  'PASSWORD_REQUESTED', 'TINUX_REMOTE_UID_OK', 'TINUX_LOGOUT_OK',
                  'TINUX_OFF', 'TINUX_ON', 'TINUX_FOREIGN_OK', 'SERIAL_CLEAN'):
        require(stage in lines, f'missing {stage}')
    print('PASS manual USB login, logout, stop, restart and conflict handling')


if __name__ == '__main__':
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out', type=Path)
    for key in ('kernel', 'initrd', 'helpers', 'root'):
        cli.add_argument('--' + key, type=Path, required=True)
        cli.add_argument('--' + key + '-sha256', required=True)
    run(cli.parse_args())
