#!/usr/bin/python3.13 -IBS
"""Passive RAM-only UFS control. No unlock, payload, or modem start."""

from contextlib import contextmanager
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
import titan2_md_sleep as md  # noqa: E402
from titan2_md_pid1 import read, require, step  # noqa: E402

CONFIG = '101b4a508ef08be8e7217166c8c431d64f4e3621e1710c5cfa6d7c58bdc6fbb6'
GPU_CONFIG = 'e320329abf86c84d971110473935f215417a374e7a73f9f0bc981ee3aae5d55b'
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
    """The menu and signed archive must select the same single operation."""
    require(mode in (b'idle', b'suspend', b'platform', b'serial', b'handoff',
                     b'gpu'))
    args = [arg for arg in cmdline.split() if arg.startswith('tinux.ufs_')]
    expected = [] if mode == b'idle' else [f'tinux.ufs_{mode.decode()}=1']
    require(args == expected)
    return mode


# The source message is emitted before the firmware handoff. It indicates
# driver intent only. Never treat it as an observed BL31 path.
SOURCE = 'entry: suspend source '
ENTRY_KEYS = ('entry' + md.REQUESTS, 'entry' + md.OSCILLATOR,
              'entry' + md.CLOCKS, 'entry' + md.DOMAINS, md.BLOCKERS,
              'entry' + md.PLL, SOURCE, 'entry' + md.HANDSHAKE)
DOMAIN_BITS = output.UFS_DOMAIN_BITS


def entry_rows(records):
    """Accept one ordered set from a fresh, bounded /dev/kmsg cursor."""
    rows = {}
    last = None
    prefix = md.DEVICE.encode('ascii')
    for record in records:
        header, sep, body = record.partition(b';')
        fields = header.split(b',')
        require(sep and len(fields) >= 4 and fields[1].isdigit())
        seq = int(fields[1])
        require(last is None or seq == last + 1)
        last = seq
        line = body.partition(b'\n')[0].removeprefix(b'mtk-lpm ')
        if not line.startswith(prefix):
            continue
        line = line[len(prefix):].decode('ascii')
        if not line.startswith(ENTRY_KEYS):
            continue
        # The APU handshake can be KERN_WARNING. Only kernel messages
        # qualify, never a userspace string written to /dev/kmsg.
        require(re.fullmatch(rb'[46],[0-9]+,[0-9]+,-(?:,.*)?', header))
        require(len(rows) < len(ENTRY_KEYS))
        key = ENTRY_KEYS[len(rows)]
        require(line.startswith(key))
        rows[key] = line[len(key):]
    require(len(rows) == len(ENTRY_KEYS))
    return rows


def platform_report(entry, records):
    """Cross-check the noirq snapshot. No wake counters are valid here."""
    require(md.field(entry, 'seq') == '1')
    rows = entry_rows(records)
    require(rows[SOURCE] == 'for all CPUs (system-suspend program)')
    honours = md.field(entry, 'spm_honours')
    require(rows['entry' + md.REQUESTS] ==
            honours + '; masked: ' + md.field(entry, 'spm_masked'))
    ufs = lab.ufs_clock(entry)
    groups = md.vote_groups(honours)
    modem = groups.get('md', [])
    cg = groups.get('cg_check', [])
    sspm = groups.get('sspm', [])
    gates = rows['entry' + md.CLOCKS]
    md.gate_names(gates, 'entry')
    md.firmware_report(rows[md.BLOCKERS])
    md.oscillator_report(rows['entry' + md.OSCILLATOR], 'entry')
    primary, other, _, ack = md.domain_state(rows['entry' + md.DOMAINS], gates)
    enable, _, con = md.pll_state(rows['entry' + md.PLL])
    values = md.handshake_values(rows['entry' + md.HANDSHAKE], 'entry')
    hand = ''.join(map(str, values))

    def bits(word):
        return ''.join(str((word >> bit) & 1) for bit in DOMAIN_BITS)

    return (f'ufs_ro 80 gpt 5/5 md_state lk-owned\n'
            f'entry_source all ufs_26m {ufs} md_26m {int("26m" in modem)} '
            f'md_vcore {int("vcore" in modem)}\n'
            f'entry_cg 26m {int("26m" in cg)} vcore {int("vcore" in cg)} '
            f'sspm_26m {int("26m" in sspm)}\n'
            f'entry_domains primary {bits(primary)} secondary {bits(other)} '
            f'ack_diff {bits(ack)}\n'
            f'entry_pll sleep_pattern {int(enable == 0x3c0)} '
            f'con0_clear {int(not con)} mdsrc {hand[:3]} apu {hand[3:]}\n'
            'TINUX_UFS_PLATFORM_OK no_cpu_sleep')


def platform_probe():
    """Only device callbacks. No RTC, CPU idle loop or modem commands."""
    step('PM_TEST')
    require(read(lab.APU) == lab.IDLE)
    require(not md.differences())
    require(md.field(read(md.LPM / 'last_entry'), 'seq') == '0')
    fd = os.open('/dev/kmsg', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        os.lseek(fd, 0, os.SEEK_END)
        lab.platform_freeze()
        require(not md.differences())
        return platform_report(read(md.LPM / 'last_entry'),
                               output.read_new(fd, limit=4096))
    finally:
        os.close(fd)


@contextmanager
def serial_callbacks():
    """Serlk t2-pmtest ordering for one RAM trial. Restore on refusal too."""
    knob = lab.PM / 'pm_async'
    require(read(knob) == '1')
    try:
        lab.write(knob, 0)
        require(read(knob) == '0')
        yield
        require(read(knob) == '0')
    finally:
        lab.write(knob, 1)
        require(read(knob) == '1')


def handoff_cpu(wake, first, last):
    """Correlate Linux callbacks with the independent LPM SYSRAM record."""
    require(md.field(wake, 'bl31_path') == 'suspend')
    raw = md.field(wake, 'bl31_entry')
    require(re.fullmatch('0x[0-9a-f]{8}', raw))
    word = int(raw, 16)
    cpu = word >> 28
    require(cpu < 8 and ((word >> 12) & 0xffff) == 0x80ff)
    md.cpu_deltas(first, last)
    for index in range(8):
        key = index, 5
        require(key in first and last[key][0] > first[key][0])
    return cpu


def serial_suspend():
    """Leave Serlk's all-CPU source and PLL refusal enabled throughout."""
    require(not md.differences())
    require('mem' in read(lab.PM / 'state').split())
    first = md.cpu_sample()
    require(all((cpu, 5) in first for cpu in range(8)))
    with serial_callbacks():
        entry, wake, seq = lab.timed_freeze(serial=True)
    lab.kernel_health()
    require(not md.differences())
    cpu = handoff_cpu(wake, first, md.cpu_sample())
    return entry, wake, seq, cpu


def gpu_status():
    """No GPU MMIO or clock reads. Only the native driver can idle MFG."""
    gpu = lab.SYS / 'bus/platform/devices/13000000.gpu'
    domain = lab.SYS / 'kernel/debug/pm_genpd/13c3fd1c.power-controller'
    flags = ['?'] * 4
    try:
        driver = gpu / 'driver'
        flags[0] = str(int(driver.is_symlink() and
                           driver.resolve(strict=True).name == 'panthor'))
        flags[1] = str(int(read(gpu / 'power/runtime_status') == 'suspended'))
        devices = read(domain / 'devices').splitlines()
        flags[2] = str(int(devices == [gpu.name]))
        flags[3] = str(int(lab.leaf_flags(domain) == 4))
    except (OSError, UnicodeError):
        pass
    return ''.join(flags).encode('ascii')


def trial(disk, rows, log, *, suspend=False, platform=False, serial=False,
          gpu=False):
    flags = suspend, platform, serial, gpu
    require(all(type(x) is bool for x in flags) and sum(flags) <= 1)
    serial = serial or gpu
    path = 'suspend' if suspend or serial else 'idle'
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
    if suspend or serial:
        require(read(lab.md.PARAMS / 'suspend_src_all') == 'Y')
    try:
        if platform:
            report = platform_probe()
        elif serial:
            if gpu:
                require(gpu_status() == lab.link.GPU_IDLE)
            entry, wake, seq, cpu = serial_suspend()
        else:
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
    if platform:
        health()
        require(output.UFS_PLATFORM.fullmatch(report))
        output.validate(report)
        return report
    require(lab.md.field(wake, 'bl31_path') == path)
    result = lab.ready.interval(before, after, entry, wake, seq, path=path)
    detail = 'ufs_ro 80 gpt 5/5 '
    if suspend or serial:
        require(read(lab.md.PARAMS / 'suspend_src_all') == 'Y')
        detail += (f'bl31_path suspend ufs_26m {lab.ufs_clock(entry)} '
                   f'{lab.ufs_clock(wake)}')
    else:
        detail += lab.hook_detail(entry, wake)
    if serial:
        detail += f'\npm_async 1>0>1 s5 11111111 last_cpu {cpu} state 80ff'
        path = 'serial'
        if gpu:
            require(gpu_status() == lab.link.GPU_IDLE)
            detail += '\npanthor suspended mfg off before after'
            path = 'gpu'
    report = lab.summary(result, passive=True, detail=detail, ufs_path=path)
    output.validate_ufs(report, path)
    return report


def health():
    lab.kernel_health()
    lab.check_radios_audio(Path('/proc/device-tree'))
    require(os.listdir('/sys/class/net') == ['lo'])
    require(read(Path('/proc/sys/kernel/modules_disabled')) == '1')
    for prop in ('mediatek,ufs-rtff-mtcmos', 'mediatek,ufs-disable-mcq'):
        require((HOST / 'of_node' / prop).read_bytes() == b'')
    guard('check')


# Pinned Serlk probe messages. Do not mistake a suspend or resume dump for
# this boot's initial configuration. Never forward a line or register value.
CPU_PROBE = re.compile(
    rb'(?:mtk-lpm )?1c001000\.syscon:low-power-manager: probe, '
    rb'CPU_PM_CTRL: buck mode ([0-2]), ARMPLL mode ([0-2]), CM notified ([01])')
MBOX_PROBE = re.compile(
    rb'(?:mtk-mcupm )?c540000\.mcupm: probe, mailbox 3 '
    rb'\(TF-A CPU power management\): ap_ready ([01]), '
    rb'pwr_ctrl_en (?:0x)?([0-9a-f]) \([a-z ]*\), l3_cache_mode [0-9]+, '
    rb'buck_mode ([0-2]) \([a-z ]+\), armpll_mode ([0-2]) \([a-z ]+\), '
    rb'task_sta ([0-5]) \([a-z ]+\), wakeup_cpu\? (?:0x)?[0-9a-f]+')


def cpu_probes(records):
    """Only unambiguous kernel INFO records, never user-written kmsg."""
    fields = [b'???', b'?????']
    seen = set()
    for record in records:
        header, sep, body = record.partition(b'\n')[0].partition(b';')
        if not sep or not re.fullmatch(rb'6,[0-9]+,[0-9]+,-(?:,.*)?', header):
            continue
        for i, pattern in enumerate((CPU_PROBE, MBOX_PROBE)):
            match = pattern.fullmatch(body)
            if match:
                if i in seen:
                    fields[i] = b'?' * len(fields[i])
                else:
                    fields[i] = b''.join(match.groups())
                    seen.add(i)
    return b' '.join(fields)


def status_bit(path, yes, no):
    try:
        return {yes: '1', no: '0'}.get(read(path), '?')
    except (OSError, UnicodeError):
        return '?'


def handoff_snapshot():
    """Observe existing kernel state. No watchdog device or MMIO access."""
    require(not md.differences() and read(md.CPUS / 'online') == '0-7')
    fd = os.open('/dev/kmsg', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        cpu = cpu_probes(output.read_new(fd, limit=16384))
    finally:
        os.close(fd)
    enabled = ''.join(status_bit(
        md.CPUS / f'cpu{i}/cpuidle/state5/disable', '0', '1')
        for i in range(8))
    domain = lab.SYS / 'kernel/debug/pm_genpd/13c3fd1c.power-controller'
    gpu = lab.SYS / 'bus/platform/devices/13000000.gpu'
    bound = str(int((gpu / 'driver').exists())) if gpu.exists() else '?'
    ignored = int('pd_ignore_unused' in read(Path('/proc/cmdline')).split())
    mfg = f'{lab.leaf_flags(domain):x}{bound}{ignored}'
    wdt = status_bit(lab.SYS / 'class/watchdog/watchdog0/state',
                     'active', 'inactive')
    keep = status_bit(lab.SYS / 'module/mtk_wdt/parameters/keep_in_sleep',
                      'Y', 'N')
    return b' '.join((cpu, enabled.encode(), mfg.encode(),
                      (wdt + keep).encode(), lab.previous_step()))


def run():
    step('platform')
    mode = Path('/ufs-profile').read_bytes()
    gpu = mode == b'gpu'
    dt = lab.check_platform(GPU_CONFIG if gpu else CONFIG)
    profile(mode, read(Path('/proc/cmdline')))
    require((dt / 'soc@0/ufshci@112b0000/status').read_bytes() == b'okay\0')
    step('UFS_LOCK')
    disk, rows = inventory()
    health()
    require(read(Path('/tinux-layout')).startswith('board '))
    require(Path('/passive-only').is_file() and Path('/return-result').is_file())
    suspend = mode == b'suspend'
    platform = mode == b'platform'
    serial = mode == b'serial'
    token = Path('/nonce').read_bytes()
    require(re.fullmatch(b'[0-9a-f]{32}', token))
    log = os.open('/dev/kmsg', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        check_log(log)
        lab.wait_usb()
        with lab.acm_port('Tinux MD RAM') as fd:
            step('UFS_' + mode.decode().upper() + '_CHECK')
            checks = {b'APU': lab.wait_apu, b'POLICY': lab.parameters,
                      b'RTC': lab.unused, b'MODEM': lab.check_owner,
                      b'HEALTH': health}
            if gpu:
                action = lab.link.gpu_device(fd, token, checks, gpu_status)
            elif mode == b'handoff':
                action = lab.link.handoff_device(
                    fd, token, checks, handoff_snapshot)
                require(action is False)
            else:
                action = lab.link.ufs_device(
                    fd, token, checks, lab.previous_console, suspend=suspend,
                    platform=platform, serial=serial,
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
            text = trial(disk, rows, log, suspend=suspend,
                         platform=platform, serial=serial, gpu=gpu)
        except Exception as exc:
            text = lab.rejection(exc)
    finally:
        os.close(log)
    lab.finish(text, detached=True, auto_back=True)


if __name__ == '__main__':
    lab.main(run)
