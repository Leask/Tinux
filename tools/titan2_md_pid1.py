#!/usr/bin/python3.13 -IBS
"""Single-threaded, attended Titan 2 PID 1. Never run in installed Debian."""

from contextlib import contextmanager, nullcontext
import ctypes
import gzip
from hashlib import sha256
import os
from pathlib import Path
import re
import resource
import sys
import time
import tty

sys.path.insert(0, '/libexec')
import titan2_md_link as link  # noqa: E402
from titan2_md_link import io  # noqa: E402
import titan2_md_bundle as bundle  # noqa: E402
import titan2_md_sleep as md  # noqa: E402
import titan2_ready as ready  # noqa: E402

CONFIG = '4eed67c7eccab044977d3d1e15a1a3274b118a1981646a1e81a00c1d0eea5c54'
LIB = ctypes.CDLL(None, use_errno=True)
SYS = Path('/sys')
PM = SYS / 'power'
RTC = SYS / 'class/rtc/rtc0'
PARAMS = SYS / 'module/mtk_ccci/parameters'
APU = SYS / 'bus/platform/drivers/mtk-apu-pwr/190f0000.system-controller/stage'
IDLE = 'r done, w used, r used, RISC-V deep idle, automatic run'
SPOOL = Path('/run/shipment')
FS, RPC = 65534, 65533
STAGE = 'init'


def require(ok):
    if not ok:
        raise ValueError('precondition')


def step(label):
    global STAGE
    STAGE = label
    print('TINUX_MD', label, flush=True)
    # Mirror fixed stage names only. Recovery may not retain ramoops.
    if os.getpid() != 1:
        return
    try:
        fd = os.open('/dev/kmsg', os.O_WRONLY | os.O_NOFOLLOW)
        try:
            os.write(fd, b'<6>TINUX_MD ' + label.encode('ascii') + b'\n')
        finally:
            os.close(fd)
    except OSError:
        pass


def mount(path, kind, opts=None, flags=0):
    require(LIB.mount(kind, os.fsencode(path), kind, flags, opts) == 0)


def read(path):
    return path.read_text('ascii').strip()


def write(path, value):
    line = (str(value) + '\n').encode('ascii')
    with path.open('wb', buffering=0) as stream:
        require(stream.write(line) == len(line))


def only(pattern):
    path, = SYS.glob(pattern)
    return read(path)


def kernel_health():
    """Stop before USB or MD start if the kernel survived an oops."""
    kernel = Path('/proc/sys/kernel')
    require(read(kernel / 'panic_on_oops') == '1')
    require(read(kernel / 'panic') == '0')
    # Linux TAINT_DIE (bit 7) remains set after an oops or BUG.
    tainted = int(read(kernel / 'tainted'))
    require(tainted >= 0 and not tainted & (1 << 7))


def check_isolation(dt):
    require((dt / 'soc@0/ufshci@112b0000/status').read_bytes()
            == b'disabled\0')
    check_radios_audio(dt)


def check_radios_audio(dt):
    # Verify the live tree after bootloader fixups, before USB or CCCI.
    for node in ('wifi@18400000', 'bt@18800000',
                 'soc@0/consys@18000000', 'soc@0/audio-controller@11050000',
                 'sound'):
        require((dt / node / 'status').read_bytes() == b'disabled\0')
    for kind in ('ieee80211', 'bluetooth'):
        require(not any(SYS.glob('class/' + kind + '/*')))


def check_platform(config):
    kernel_health()
    with gzip.open('/proc/config.gz') as stream:
        require(sha256(stream.read()).hexdigest() == config)
    dt = Path('/proc/device-tree')
    hardware = (dt / 'compatible').read_bytes().split(b'\0')
    require(b'unihertz,titan2' in hardware and b'mediatek,mt6878' in hardware)
    return dt


READY_GPU_CONFIG = '3604821872883eb2ef8698ffbe559bc2cd470d465e020fc79355074df48efbc0'


def gpu_profile():
    selected = Path('/ready-gpu').is_file()
    options = [opt for opt in read(Path('/proc/cmdline')).split()
               if opt.startswith('tinux.md_gpu')]
    require(options == (['tinux.md_gpu=1'] if selected else []))
    if selected:
        require(Path('/return-result').is_file())
        for other in ('ready-idle', 'probe-only', 'passive-only',
                      'platform-only', 'idle-control'):
            require(not (Path('/') / other).exists())
    return selected


def timing_profile():
    selected = Path('/md-timing').is_file()
    options = [opt for opt in read(Path('/proc/cmdline')).split()
               if opt.startswith('tinux.md_timing')]
    require(options == (['tinux.md_timing=1'] if selected else []))
    require(not selected or gpu_profile())
    return selected


def diskless():
    selected = Path('/ready-gpu').is_file()
    config = READY_GPU_CONFIG if selected else CONFIG
    check_isolation(check_platform(config))
    require(gpu_profile() == selected)
    timing_profile()
    require(not list(SYS.glob('module/ufs*')))
    require(all(p.name.startswith(('loop', 'ram', 'zram'))
                for p in (SYS / 'block').iterdir()))
    require(len(Path('/proc/swaps').read_text().splitlines()) == 1)
    require(os.listdir('/sys/class/net') == ['lo'])
    require(read(Path('/proc/sys/kernel/modules_disabled')) == '1')


# These leaves share MM_INFRA with the display. Do not bypass a live
# consumer or change the parent's clock. The pinned DT has no MMUP client.
IDLE_CLIENTS = ('clock-controller@17000000', 'smi@17010000',
                'jpeg-encoder@17030000', 'smi@1602e000',
                'clock-controller@1602f000')


def leaf_flags(domain):
    """Low bits encode state, high bits describe registered consumers."""
    try:
        state = read(domain / 'current_state')
        flags = {'off-0': 0, 'on': 1}.get(state, 2)
        if read(domain / 'devices'):
            flags |= 4
        if read(domain / 'sub_domains'):
            flags |= 8
        return flags
    except (OSError, UnicodeError):
        return 3


def leaf_states():
    root = SYS / 'kernel/debug/pm_genpd'
    return ''.join(f'{leaf_flags(root / name):x}' for name in link.LEAVES)


def consumer_states(provider):
    """One code per DT consumer. Never return a device name over USB."""
    result = ['.'] * (len(link.CONSUMERS) + 1)
    for item in provider.iterdir():
        if not item.name.startswith('consumer:'):
            continue
        slot = -1
        try:
            node = (item / 'consumer/of_node').resolve(strict=True)
            if (node.parent == SYS / 'firmware/devicetree/base/soc@0'
                    and node.name in link.CONSUMERS):
                slot = link.CONSUMERS.index(node.name)
            status = read(item / 'status')
            if status == 'not tracked':
                continue
            if status == 'active':
                code = 'a'
            elif status in ('available', 'dormant', 'consumer probing',
                            'supplier unbinding'):
                code = 'p'
            else:
                code = '?'
        except (OSError, ValueError, RuntimeError):
            code = '?'
        # Multiple devices may share a node, or the unknown slot.
        priority = '.a?p'
        if priority.index(code) > priority.index(result[slot]):
            result[slot] = code
    return ''.join(result)


def probe_snapshot():
    """Read the already sampled probe history, never a hardware register."""
    kernel_health()
    flags = leaf_states()
    try:
        trace = read(SYS / 'module/mtk_pm_domains/parameters/tinux_mm_probe')
    except (OSError, ValueError):
        trace = '?'
    if not link.EVENTS.fullmatch(trace):
        trace = '?'
    synced = '?'
    consumers = '?' * (len(link.CONSUMERS) + 1)
    try:
        node = (SYS / 'firmware/devicetree/base/soc@0/syscon@1c001000'
                / 'power-controller')
        provider, = (item for item in (SYS / 'bus/platform/devices').iterdir()
                     if (item / 'of_node').resolve() == node)
        consumers = consumer_states(provider)
        status = read(provider / 'state_synced')
        if status in ('0', '1'):
            synced = status
    except (OSError, ValueError, RuntimeError):
        pass
    row = f'{flags} {trace:_<16} {synced} {consumers}'.encode('ascii')
    link.validate_audit(row)
    return row


def multimedia_idle(dt):
    """Require unused leaves before shipment and MD start."""
    for node in IDLE_CLIENTS:
        status = dt / 'soc@0' / node / 'status'
        require(status.read_bytes() == b'disabled\0')
    flags = leaf_states()
    if flags != '000':
        step('LEAVES ' + flags)
        raise link.LeafRefusal(flags.encode('ascii'))


def parameters():
    multimedia_idle(Path('/proc/device-tree'))
    if Path('/ready-gpu').is_file():
        require(gpu_profile() and gpu_status() == link.GPU_IDLE)
        require(not md.differences())
    for key in ('power_ctrl', 'runtime_data'):
        require(read(PARAMS / key) == 'Y')
    for key in ('data', 'exception_off', 'wwan_ports', 'ccif_clk_hold',
                'ccb_data_lk', 'ccb_init_every_start'):
        require(read(PARAMS / key) == 'N')
    require(not (SYS / 'bus/platform/devices/10014000.dpmaif/driver').exists())
    require(read(SYS / 'bus/platform/devices/d180000.mddriver/power/wakeup')
            == 'enabled')
    require(read(PM / 'mem_sleep') == '[s2idle]')
    require(read(md.PARAMS / 'sleep_pll_off') == 'univpll,mmpll')
    require(read(md.PARAMS / 'sleep_pll_abort') == 'Y')
    require(read(md.PARAMS / 'sleep_pll_force') == 'N')


def battery():
    require(only('class/usb_role/*/role') == 'none')
    require(only('class/power_supply/mt6375*/online') == '0')
    require(only('class/power_supply/sh366100-*/status') == 'Discharging')
    require(25 < int(only('class/power_supply/sh366100-*/capacity')) <= 100)
    require(150 < int(only('class/power_supply/sh366100-*/temp')) < 400)
    require(read(APU) == IDLE)


def receive(fd, token, digest):
    """Only expose the nonce after the host has opened the raw ACM port."""
    require(io(fd, 6, 120) == b'MDRAM\n')
    line = b'MD1 ' + token + b'\n'
    io(fd, len(line), 10, line)
    length = int.from_bytes(io(fd, 4, 30), 'big')
    require(0 < length <= bundle.LIMIT)
    step('transfer')
    image = io(fd, bundle.IMAGE, 210)
    data = io(fd, length, 210)
    step('digest')
    bundle.install(SPOOL, image, data, digest, FS, RPC)
    io(fd, 3, 10, b'OK\n')
    require(io(fd, 4, 15) == b'ARM\n')


def wait_usb():
    # The port may still be switching roles when PID 1 starts.
    step('USB_ROLE')
    for _ in range(100):
        roles = list(SYS.glob('class/usb_role/*/role'))
        require(len(roles) <= 1)
        if roles and read(roles[0]) == 'device' and list(SYS.glob('class/udc/*')):
            return
        time.sleep(0.1)
    raise ValueError('device role timeout')


@contextmanager
def acm_port(product):
    udc, = (SYS / 'class/udc').iterdir()
    require(udc.name == '11201000.usb0')
    gadget = SYS / 'kernel/config/usb_gadget/md'
    gadget.mkdir()
    write(gadget / 'idVendor', '0x1209')
    write(gadget / 'idProduct', '0x0001')
    strings = gadget / 'strings/0x409'
    strings.mkdir()
    write(strings / 'manufacturer', 'Tinux')
    write(strings / 'product', product)
    config = gadget / 'configs/c.1'
    config.mkdir()
    acm = gadget / 'functions/acm.md'
    acm.mkdir()
    require(read(acm / 'port_num') == '0')
    (config / 'acm.md').symlink_to(acm)
    with open('/dev/ttyGS0', 'rb+', buffering=0) as port:
        fd = port.fileno()
        tty.setraw(fd)
        os.set_blocking(fd, False)
        write(gadget / 'UDC', udc.name)
        try:
            yield fd
        finally:
            write(gadget / 'UDC', '')
    require(not read(gadget / 'UDC'))
    (config / 'acm.md').unlink()
    for path in (acm, config, strings, gadget):
        path.rmdir()


LATCH = (b'1c001000.syscon:low-power-manager: '
         b'SPM latch left from the previous boot: ')
LATCH_FIELDS = re.compile(
    rb'step (0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2}) '
    rb'\(0x([0-9a-f]{8})\), footprint 0x[0-9a-f]{8}, '
    rb'event 0x[0-9a-f]{8}, EMI_SLB_CON 0x[0-9a-f]{8}')


def probe_step(records):
    """Keep only the validated two step bytes from one kernel probe."""
    found = None
    for record in records:
        # /dev/kmsg may append a device dictionary on subsequent lines.
        header, sep, message = record.partition(b'\n')[0].partition(b';')
        if not sep or not re.fullmatch(rb'6,[0-9]+,[0-9]+,-(?:,.*)?', header):
            continue
        message = message.removeprefix(b'mtk-lpm ')
        if not message.startswith(LATCH):
            continue
        match = LATCH_FIELDS.fullmatch(message[len(LATCH):])
        if not match or found is not None:
            return b'????'
        word = int(match[3], 16) & 0xffff
        if divmod(word, 256) != (int(match[1]), int(match[2])):
            return b'????'
        found = f'{word:04x}'.encode('ascii')
    return found or b'????'


def previous_step():
    """Open a private read cursor. No console clear or register access."""
    import titan2_md_result as output
    try:
        fd = os.open('/dev/kmsg', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            return probe_step(output.read_new(fd, limit=4096))
        finally:
            os.close(fd)
    except (OSError, ValueError):
        return b'????'


def previous_console():
    """Read one retained console in RAM. No raw text or identifiers."""
    unknown = b'?' * 11
    try:
        root = SYS / 'fs/pstore'
        # MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC
        mount(str(root), b'pstore', flags=15)
        with (root / 'console-ramoops-0').open('rb') as stream:
            data = stream.read(1048577)
        if not data or len(data) > 1048576:
            return unknown
    except (ValueError, OSError):
        return unknown
    return stage_flags(data)


def stage_flags(data):
    """A missing bit means no matching marker in the retained fragment."""
    stages = (b'USB_WAIT', b'digest', b'unplug USB now', b'start',
              b'READY', b'SLEEP_20s', b'PM_TEST', b'RESUMED')
    markers = [b'TINUX_MD ' + key for key in stages]
    markers.extend((b'PM: suspend entry (s2idle)', b'PM: suspend exit',
                    b'Kernel panic - not syncing'))
    return bytes(49 if key in data else 48 for key in markers)


def usb():
    token = Path('/nonce').read_bytes()
    digest = Path('/reference').read_text('ascii')
    require(re.fullmatch(b'[0-9a-f]{32}', token))
    require(re.fullmatch('[0-9a-f]{64}', digest))
    wait_usb()
    with acm_port('Tinux MD RAM') as fd:
        step('USB_WAIT')
        if Path('/probe-only').is_file():
            step('PD_CHECK')
            result = link.audit_device(fd, token, wait_apu, probe_snapshot)
            require(result is False)
            return False
        checks = {
            b'APU': wait_apu,
            b'POLICY': parameters,
            b'RTC': unused,
            b'MODEM': check_owner,
            b'HEALTH': diskless,
        }
        if Path('/platform-only').is_file():
            step('PM_CHECK')
            link.platform_device(fd, token, checks, previous_console)
            return 'platform'
        if Path('/passive-only').is_file():
            step('LK_CHECK')
            result = link.platform_device(fd, token, checks, previous_console,
                                          passive=True, latch=previous_step)
            if result is False:
                return False
            require(result is None)
            return 'passive'
        shipment = link.device(fd, token, checks, step,
                               ready_gpu=gpu_profile(), timing=timing_profile())
        if shipment:
            receive(fd, token, digest)
    return shipment


def drop(uid):
    """Single-threaded child. Only RPC may hold the kernel wake lock."""
    require(LIB.prctl(38, 1, 0, 0, 0) == 0)  # PR_SET_NO_NEW_PRIVS
    if uid == RPC:
        require(LIB.prctl(8, 1, 0, 0, 0) == 0)  # PR_SET_KEEPCAPS
    os.setgroups([])
    os.setgid(uid)
    os.setuid(uid)
    if uid == RPC:
        # Linux v3 capability ABI, effective/permitted/inheritable, bit 36.
        header = (ctypes.c_uint * 2)(0x20080522, 0)
        masks = (ctypes.c_uint * 6)(0, 0, 0, 16, 16, 16)
        require(LIB.capset(header, masks) == 0)
        require(LIB.prctl(47, 2, 36, 0, 0) == 0)  # AMBIENT_RAISE


@contextmanager
def helpers():
    for node, uid in (('/dev/ccci_fs', FS), ('/dev/ccci_rpc', RPC)):
        require(Path(node).is_char_device())
        os.chown(node, uid, uid)
        os.chmod(node, 0o600)
    for name in ('wake_lock', 'wake_unlock'):
        os.chown(PM / name, 0, RPC)
        (PM / name).chmod(0o620)
    fs = ['/bin/fsd', '-r', SPOOL / 'store', '-d', '/dev/ccci_fs']
    rpc = ['/bin/rpcd', '-m', SPOOL / 'modem.img', '-d', '/dev/ccci_rpc']
    with ready.service(fs, uid=FS, prepare=lambda: drop(FS)) as a:
        with ready.service(rpc, uid=RPC, prepare=lambda: drop(RPC)) as b:
            for child, caps in ((a, 0), (b, 1 << 36)):
                status = Path(f'/proc/{child.pid}/status').read_text()
                value, = md.one(r'^CapEff:\s+([0-9a-f]+)$', status)
                require(int(value, 16) == caps)
            yield ready.Helpers(a, b)


def unused():
    require(read(RTC / 'device/power/wakeup') == 'enabled')
    require(read(RTC / 'wakealarm') == '')
    require(read(md.STATS / 'success') == read(md.STATS / 'fail') == '0')
    require(read(md.LPM / 'suspends') == '0')
    for name in ('last_entry', 'last_wake'):
        require(md.field((md.LPM / name).read_text(), 'seq') == '0')


def sleep_answer(text):
    """Accept only the pinned TF-A success ABI and a complete READY read."""
    state = ready.state(text, 'ready', checked=False)
    require(not state.suspends and not state.wakes)
    word = r'(?:0|0x[0-9a-f]{1,16})'
    answer, = md.one(
        rf'^md sleep: last answer (?:0|0x0) (0|0x0|0x1) {word} {word}, '
        r'last stop waited 0 ms$', text)
    return '1' if answer == '0x1' else '0'


class Trial:
    checked = False

    def __init__(self, *, ready_idle=False, ready_gpu=False, timing=False):
        require(type(timing) is bool and (not timing or ready_gpu))
        self.timing = timing
        self.samples = ''
        self.timing_started = False
        require(not (ready_idle and ready_gpu))
        self.ready_gpu = ready_gpu
        self.ready_idle = ready_idle
        self.detail = ''
        self.attempted = False
        self.returned = False

    def fsm(self):
        return md.FSM.read_text('ascii')

    def queues(self):
        data = md.FSM.with_name('queues').read_text('ascii')
        require(data.startswith('hif on, ' if self.attempted else 'hif off, '))
        return data

    def start_guarded(self):
        require(not self.attempted)
        diskless()
        parameters()
        unused()
        battery()
        self.attempted = True
        step('start')
        write(md.FSM, 'start')
        step('handshake')

    def check_ready(self):
        battery()
        unused()
        ready.state(self.fsm(), 'ready', checked=False)
        ready.ports(self.queues(), fresh=False, checked=False)
        self.pair.check()

    def sample_sleep(self):
        """Three status queries. No radio commands or power transitions."""
        require(self.timing and self.attempted and not self.returned)
        require(not self.timing_started and timing_profile())
        self.timing_started = True
        print('TINUX_MD checking modem sleep for 30s', flush=True)
        start = time.monotonic()
        for offset in (5, 15, 30):
            target = start + offset
            time.sleep(max(0, target - time.monotonic()))
            self.check_ready()
            kernel_health()
            require(target <= time.monotonic() < target + 1)
            # Serlk's FSM 'sleep' only issues GET_SLEEP_MODE to TF-A.
            write(md.FSM, 'sleep')
            self.samples += sleep_answer(self.fsm())
            require(time.monotonic() < target + 1)

    def suspend_once(self):
        require(self.attempted and not self.returned)
        step('READY')
        if self.timing:
            self.sample_sleep()
        else:
            time.sleep(5)
        self.check_ready()
        if self.ready_gpu:
            return self.suspend_gpu()
        if self.ready_idle:
            interval = measured_freeze(True)
            self.detail = hook_detail(*interval[:2])
        else:
            interval = timed_freeze()
        self.returned = True
        return interval

    def suspend_gpu(self):
        require(self.ready_gpu and self.attempted and not self.returned)
        if self.timing:
            require(timing_profile() and re.fullmatch('[01]{3}', self.samples))
        require(gpu_profile() and gpu_status() == link.GPU_IDLE)
        self.returned = True
        entry, wake, seq, cpu = serial_suspend()
        require(gpu_status() == link.GPU_IDLE)
        self.detail = (f'gpu_pm 1111 s5 ff cpu {cpu} state 80ff '
                       f'ufs_26m {ufs_clock(entry)} {ufs_clock(wake)}')
        if self.timing:
            self.detail += f'\nmd_5_15_30 {self.samples}'
        return entry, wake, seq


def timed_freeze(*, serial=False):
    require(type(serial) is bool)
    require('[none]' in read(PM / 'pm_test').split())
    watch = nullcontext()
    if Path('/return-result').is_file():
        import titan2_md_result as output
        watch = output.watch_pll()
    step('alarm')
    alarm = RTC / 'wakealarm'
    deadline = int(read(RTC / 'since_epoch')) + 20
    write(alarm, deadline)
    try:
        require(read(alarm) == str(deadline))
        step('SLEEP_20s')
        count = read(PM / 'wakeup_count')
        require(deadline - int(read(RTC / 'since_epoch')) >= 18)
        write(PM / 'wakeup_count', count)
        with watch:
            if serial:
                require(read(PM / 'pm_async') == '0')
                require(read(PM / 'mem_sleep') == '[s2idle]')
            write(PM / 'state', 'mem' if serial else 'freeze')
        step('RESUMED')
    finally:
        if read(alarm) == str(deadline):
            write(alarm, 0)
    require(not read(alarm))
    require(read(md.STATS / 'success') == '1')
    require(read(md.STATS / 'fail') == '0')
    require(read(md.LPM / 'suspends') == '1')
    return ((md.LPM / 'last_entry').read_text(),
            (md.LPM / 'last_wake').read_text(), 1)


def summary(result, *, passive=False, detail='', ufs_path=None,
            ready_gpu=False, timing=False):
    require(type(timing) is bool and (not timing or ready_gpu))
    label = 'passive' if passive else 'ready'
    if ready_gpu:
        require(not passive and detail and ufs_path is None)
        label = 'ready_timing' if timing else 'ready_gpu'
    elif ufs_path is not None:
        require(passive and detail and ufs_path in (
            'idle', 'suspend', 'serial', 'gpu'))
        label = 'ufs_' + ufs_path
    elif detail and not passive:
        label = 'ready_idle'
    prefix = detail + '\n' if detail else ''
    entry = ','.join(result.entry_votes) or 'none'
    wake = ','.join(result.wake_votes) or 'none'
    return (f'{prefix}{result.modem}\nentry_md {entry}\nwake_md {wake}\n'
            f'slept_ms {result.slept_ms}\n26m_off_ticks {result.clock_ticks}\n'
            f'vcore_off_ticks {result.core_ticks}\ndeepest {int(result.deepest)}'
            f'\nTINUX_RAM_OK {label}')


def wait_apu():
    for _ in range(120):
        if APU.exists() and read(APU) == IDLE:
            break
        time.sleep(1)
    require(read(APU) == IDLE)


def check_owner():
    ready.state(Trial().fsm(), 'lk-owned', checked=False)


def bootloader():
    """Only ARM64 RAM PID 1 may request the stock reboot mode."""
    require(os.getpid() == 1 and os.uname().machine == 'aarch64')
    modes = only('class/reboot-mode/*/reboot_modes')
    require(re.search(r'\bbootloader\b', modes))
    kernel_health()
    step('FASTBOOT')
    # Linux arm64 __NR_reboot and LINUX_REBOOT_CMD_RESTART2.
    LIB.syscall(142, ctypes.c_uint(0xfee1dead), 672274793,
                ctypes.c_uint(0xa1b2c3d4), b'bootloader')
    raise OSError(ctypes.get_errno(), 'bootloader restart returned')


def run():
    step('platform')
    diskless()
    step('gadget')
    kernel_health()
    action = usb()
    if action is False:
        bootloader()
        return
    require(action is True or action in ('platform', 'passive'))
    step('unplug USB now')
    for _ in range(90):
        if only('class/usb_role/*/role') == 'none':
            break
        time.sleep(1)
    time.sleep(4)
    battery()
    if action in ('platform', 'passive'):
        try:
            if action == 'platform':
                text = platform_trial()
            else:
                text = passive_trial(idle=Path('/idle-control').is_file())
        except Exception as exc:
            text = rejection(exc)
        finish(text, detached=True, auto_back=True)
        return
    try:
        active_trial()
    except Exception as exc:
        finish(rejection(exc), detached=True)


@contextmanager
def cpu_profile(idle):
    """Use the pinned driver's hook-only control for one freeze."""
    if not idle:
        yield
        return
    knob = md.PARAMS / 'suspend_src_all'
    require(read(knob) == 'Y')
    try:
        write(knob, '0')
        require(read(knob) == 'N')
        yield
    finally:
        write(knob, '1')
        require(read(knob) == 'Y')


def ufs_clock(record):
    """Return only the effective and masked UFS 26 MHz votes."""
    md.votes(record, 'control')
    return ''.join('1' if '26m' in md.vote_groups(
        md.field(record, key)).get('ufs', []) else '0'
        for key in ('spm_honours', 'spm_masked'))


def measured_freeze(idle):
    first = md.cpu_sample()
    with cpu_profile(idle):
        interval = timed_freeze()
    kernel_health()
    last = md.cpu_sample()
    md.cpu_deltas(first, last)
    require(any(last[key][0] > first[key][0] for key in first))
    return interval


def hook_detail(entry, wake):
    path = md.field(wake, 'bl31_path')
    require(path in ('suspend', 'idle'))
    return (f'hook_only bl31_path {path} ufs_26m '
            f'{ufs_clock(entry)} {ufs_clock(wake)}')


def passive_trial(*, idle=False):
    """Keep the original owner and measure one CPU sleep interval."""
    step('LK_CONTROL')
    diskless()
    parameters()
    unused()
    battery()
    require(read(APU) == IDLE)
    trial = Trial()
    before = ready.state(trial.fsm(), 'lk-owned', checked=False)
    entry, wake, seq = measured_freeze(idle)
    after = ready.state(trial.fsm(), 'lk-owned', checked=False)
    path = md.field(wake, 'bl31_path') if idle else 'suspend'
    result = ready.interval(before, after, entry, wake, seq, path=path)
    detail = hook_detail(entry, wake) if idle else ''
    return summary(result, passive=True, detail=detail)


def platform_trial():
    """Exercise device noirq callbacks, never the CPU sleep loop or MD start."""
    step('PM_TEST')
    diskless()
    parameters()
    unused()
    battery()
    check_owner()
    require(read(APU) == IDLE)
    platform_freeze()
    return 'TINUX_PLATFORM_OK no_cpu_sleep'


def platform_freeze():
    """Only after the caller's diskless or read-only UFS preflight."""
    import titan2_md_result as output
    test = PM / 'pm_test'
    require('[none]' in read(test).split())
    before = md.cpu_sample()
    try:
        write(test, 'platform')
        require('[platform]' in read(test).split())
        count = read(PM / 'wakeup_count')
        write(PM / 'wakeup_count', count)
        with output.watch_pll():
            require('[platform]' in read(test).split())
            write(PM / 'state', 'freeze')
    finally:
        write(test, 'none')
        require('[none]' in read(test).split())
    kernel_health()
    require(before == md.cpu_sample())
    require(read(md.STATS / 'success') == '1')
    require(read(md.STATS / 'fail') == '0')
    require(not read(RTC / 'wakealarm'))
    battery()


@contextmanager
def serial_callbacks():
    """Serlk t2-pmtest ordering for one RAM trial. Restore on refusal too."""
    knob = PM / 'pm_async'
    require(read(knob) == '1')
    try:
        write(knob, 0)
        require(read(knob) == '0')
        yield
        require(read(knob) == '0')
    finally:
        write(knob, 1)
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
    require('mem' in read(PM / 'state').split())
    first = md.cpu_sample()
    require(all((cpu, 5) in first for cpu in range(8)))
    with serial_callbacks():
        entry, wake, seq = timed_freeze(serial=True)
    kernel_health()
    require(not md.differences())
    cpu = handoff_cpu(wake, first, md.cpu_sample())
    return entry, wake, seq, cpu


def gpu_status():
    """No GPU MMIO or clock reads. Only the native driver can idle MFG."""
    gpu = SYS / 'bus/platform/devices/13000000.gpu'
    domain = SYS / 'kernel/debug/pm_genpd/13c3fd1c.power-controller'
    flags = ['?'] * 4
    try:
        driver = gpu / 'driver'
        flags[0] = str(int(driver.is_symlink() and
                           driver.resolve(strict=True).name == 'panthor'))
        flags[1] = str(int(read(gpu / 'power/runtime_status') == 'suspended'))
        devices = read(domain / 'devices').splitlines()
        flags[2] = str(int(devices == [gpu.name]))
        flags[3] = str(int(leaf_flags(domain) == 4))
    except (OSError, UnicodeError):
        pass
    return ''.join(flags).encode('ascii')


def active_trial():
    step('services')
    trial = Trial(ready_idle=Path('/ready-idle').is_file(),
                  ready_gpu=gpu_profile(), timing=timing_profile())
    with helpers() as pair:
        trial.pair = pair
        result = ready.trial(trial, pair, ready_idle=trial.ready_idle)
        # Let both servers continue servicing requests until system shutdown.
        finish(summary(result, detail=trial.detail, ready_gpu=trial.ready_gpu,
                       timing=trial.timing), detached=True)


def return_result(text, deadline):
    # The optional endpoint only exists after a battery-only trial.
    import titan2_md_result as output
    output.validate(text)
    token = Path('/nonce').read_bytes()
    print('Reconnect USB for result', flush=True)
    while deadline - time.monotonic() > 5:
        role = only('class/usb_role/*/role')
        if role == 'device':
            kernel_health()
            with acm_port('Tinux MD Result') as fd:
                output.publish(fd, token, text, deadline)
            print('TINUX_MD result acknowledged', flush=True)
            return True
        require(role == 'none')
        time.sleep(0.25)


def finish(text, *, detached=False, auto_back=False):
    print(text, flush=True)
    print('POWER OFF IN 60s', flush=True)
    deadline = time.monotonic() + 60
    try:
        if detached and Path('/return-result').is_file():
            received = return_result(text, deadline)
            if (received and auto_back and (Path('/platform-only').is_file()
                                           or Path('/passive-only').is_file())):
                time.sleep(1)
                bootloader()
    except Exception:
        # A failed optional read must not restart a test or kill PID 1.
        print('TINUX_MD no USB result', flush=True)
    time.sleep(max(0, deadline - time.monotonic()))
    LIB.reboot(0x4321FEDC)
    while True:
        time.sleep(1)


def main(program=run):
    if os.getpid() != 1 or os.geteuid() != 0:
        raise SystemExit('requires RAM PID 1')
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        step('pid1')
        mount('/proc', b'proc')
        mount('/sys', b'sysfs')
        mount('/dev', b'devtmpfs')
        mount('/run', b'tmpfs', b'size=384m', flags=14)
        mount('/sys/kernel/debug', b'debugfs')
        mount('/sys/kernel/config', b'configfs')
        write(Path('/proc/sys/kernel/modules_disabled'), 1)
        program()
    except Exception as exc:
        finish(rejection(exc))


def rejection(exc):
    # Only emit our own line numbers, never a filename, path or message.
    tb = exc.__traceback__
    line = 0
    while tb:
        if tb.tb_frame.f_globals.get('__name__') in (__name__, '__main__',
                                                     'titan2_ufs_control'):
            if tb.tb_frame.f_code.co_name != 'require':
                line = tb.tb_lineno
        tb = tb.tb_next
    err = exc.errno if isinstance(exc, OSError) else 0
    text = f'TINUX_REJECT {STAGE} line {line} errno {err}'
    if hasattr(exc, 'pll'):
        text += '\n' + exc.pll
    return text


if __name__ == '__main__':
    main()
