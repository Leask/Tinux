#!/usr/bin/python3.13 -IBS
"""Passive RAM-only UFS control. No unlock, payload, or modem start."""

import ctypes
from hashlib import sha256
import os
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, '/libexec')
import titan2_md_pid1 as lab  # noqa: E402
import titan2_md_result as output  # noqa: E402
from titan2_md_pid1 import read, require, step  # noqa: E402

CONFIG = '101b4a508ef08be8e7217166c8c431d64f4e3621e1710c5cfa6d7c58bdc6fbb6'
HOST = Path('/sys/bus/platform/devices/112b0000.ufshci')
STATUS = HOST / 'power/runtime_status'
BLOCK = 4096
GUARD = '/libexec/ufs-guard'


def guard(action):
    require(action in ('lock', 'check') and os.getpid() == 1)
    child = os.fork()
    if not child:
        try:
            os.execve(GUARD, [GUARD, action, '/tinux-layout'], {})
        finally:
            os._exit(127)
    require(os.waitpid(child, 0) == (child, 0))


def ranges(manifest, sectors):
    """Allow only the exact two headers, tables and protective MBR."""
    require(sectors % 8 == 0 and 16 <= sectors // 8 - 1 < 2**32)
    last = sectors // 8 - 1
    expected = {(0, 1), (1, 1), (2, 3), (last - 7, 3), (last, 1)}
    rows = {}
    for line in manifest.splitlines():
        lba, blocks, digest = line.split()
        key = int(lba), int(blocks)
        require(key in expected and key not in rows)
        require(re.fullmatch('[0-9a-f]{64}', digest))
        rows[key] = digest
    require(rows.keys() == expected)
    return rows


def inventory():
    for _ in range(100):
        if len(list(lab.SYS.glob('class/block/sd*'))) >= 80:
            break
        time.sleep(0.1)
    guard('lock')
    guard('check')
    # The guard already proved the unique 77-partition LUN and geometry.
    part, = lab.SYS.glob('block/sd*/sd*75')
    disk = part.parent
    require(part.name == disk.name + '75' and read(part / 'partition') == '75')
    require('PARTNAME=userdata' in read(part / 'uevent').splitlines())
    require(read(part / 'ro') == read(disk / 'ro') == '1')
    return (Path('/dev') / disk.name,
            ranges(read(Path('/tinux-gpt')), int(read(disk / 'size'))))


def suspended():
    require(read(HOST / 'power/control') == 'auto')
    for _ in range(100):
        status = read(STATUS)
        if status == 'suspended':
            return
        require(status in ('active', 'suspending'))
        time.sleep(0.1)
    raise ValueError('runtime suspend timeout')


def active():
    require(read(STATUS) == 'active')


def direct(disk, rows, first):
    """Read via an aligned buffer, including offsets above 4 GiB."""
    fd = os.open(disk, os.O_RDONLY | os.O_DIRECT | os.O_NOFOLLOW)
    try:
        raw = ctypes.create_string_buffer(4 * BLOCK)
        offset = -ctypes.addressof(raw) % BLOCK
        view = memoryview(raw).cast('B')[offset:]
        for i, ((lba, blocks), expected) in enumerate(rows.items()):
            require(blocks in (1, 3))
            sample = view[:blocks * BLOCK]
            require(os.preadv(fd, [sample], lba * BLOCK) == len(sample))
            if not i:
                first()
            require(sha256(sample).hexdigest() == expected)
        require(len(rows) == 5)
    finally:
        os.close(fd)


def check_log(fd):
    # A missing refclk acknowledgement can coexist with a software 'off'.
    # Neither raw messages nor addresses leave PID 1.
    for record in output.read_new(fd, limit=16384):
        line = record.partition(b';')[2].partition(b'\n')[0].lower()
        require(b'missing ack of refclk req' not in line)
        require(b'i/o error, dev sd' not in line)


def readback(disk, rows, log):
    guard('check')
    suspended()
    direct(disk, rows, active)
    guard('check')
    check_log(log)
    lab.kernel_health()
    step('UFS_READBACK_OK')


def profile(mode, cmdline):
    # The menu and the signed RAM archive must independently agree.
    require(mode in (b'idle', b'suspend'))
    suspend = mode == b'suspend'
    args = [word for word in cmdline.split()
            if word.startswith('tinux.ufs_suspend')]
    require(args == (['tinux.ufs_suspend=1'] if suspend else []))
    return suspend


def trial(disk, rows, log, *, suspend=False):
    require(type(suspend) is bool)
    path = 'suspend' if suspend else 'idle'
    step('UFS_BEFORE')
    readback(disk, rows, log)
    step('UFS_PM')
    lab.parameters()
    lab.unused()
    lab.battery()
    before = lab.ready.state(lab.Trial().fsm(), 'lk-owned', checked=False)
    suspended()
    check_log(log)
    lab.battery()
    require(read(STATUS) == 'suspended')
    if suspend:
        require(read(lab.md.PARAMS / 'suspend_src_all') == 'Y')
    try:
        entry, wake, seq = lab.measured_freeze(not suspend)
    finally:
        # Even an entry refusal needs a new storage check. Keep its original
        # rejection stage only when the post-check itself passed.
        prior = lab.STAGE
        step('UFS_AFTER')
        readback(disk, rows, log)
        lab.STAGE = prior
    step('UFS_PM')
    after = lab.ready.state(lab.Trial().fsm(), 'lk-owned', checked=False)
    require(lab.md.field(wake, 'bl31_path') == path)
    result = lab.ready.interval(before, after, entry, wake, seq, path=path)
    detail = 'ufs_ro 80 gpt 5/5 '
    if suspend:
        require(read(lab.md.PARAMS / 'suspend_src_all') == 'Y')
        detail += (f'bl31_path suspend ufs_26m {lab.ufs_clock(entry)} '
                   f'{lab.ufs_clock(wake)}')
    else:
        detail += lab.hook_detail(entry, wake)
    report = lab.summary(result, passive=True, detail=detail, ufs_path=path)
    output.validate(report)
    return report


def health():
    lab.kernel_health()
    lab.check_radios_audio(Path('/proc/device-tree'))
    require(os.listdir('/sys/class/net') == ['lo'])
    require(read(Path('/proc/sys/kernel/modules_disabled')) == '1')
    for prop in ('mediatek,ufs-rtff-mtcmos', 'mediatek,ufs-disable-mcq'):
        require((HOST / 'of_node' / prop).read_bytes() == b'')
    guard('check')


def run():
    step('platform')
    dt = lab.check_platform(CONFIG)
    require((dt / 'soc@0/ufshci@112b0000/status').read_bytes() == b'okay\0')
    step('UFS_LOCK')
    disk, rows = inventory()
    health()
    require(read(Path('/tinux-layout')).startswith('board '))
    require(Path('/passive-only').is_file() and Path('/return-result').is_file())
    suspend = profile(Path('/ufs-profile').read_bytes(),
                      read(Path('/proc/cmdline')))
    token = Path('/nonce').read_bytes()
    require(re.fullmatch(b'[0-9a-f]{32}', token))
    log = os.open('/dev/kmsg', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        check_log(log)
        lab.wait_usb()
        with lab.acm_port('Tinux MD RAM') as fd:
            step('UFS_SUSPEND_CHECK' if suspend else 'UFS_IDLE_CHECK')
            checks = {b'APU': lab.wait_apu, b'POLICY': lab.parameters,
                      b'RTC': lab.unused, b'MODEM': lab.check_owner,
                      b'HEALTH': health}
            action = lab.link.ufs_device(
                fd, token, checks, lab.previous_console, suspend=suspend,
                latch=lab.previous_step if suspend else None)
        if action is False:
            lab.bootloader()
            return
        require(action is None)
        step('unplug USB now')
        for _ in range(90):
            if lab.only('class/usb_role/*/role') == 'none':
                break
            time.sleep(1)
        time.sleep(4)
        lab.battery()
        try:
            text = trial(disk, rows, log, suspend=suspend)
        except Exception as exc:
            text = lab.rejection(exc)
    finally:
        os.close(log)
    lab.finish(text, detached=True, auto_back=True)


if __name__ == '__main__':
    lab.main(run)
