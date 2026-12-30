"""Run the RAM PID 1 with real virtual UFS disks and synthetic PM responses."""

from pathlib import Path

from boot_ram import extend
from crypt_menu import extension, menu, pack
from ram_window import program
from retention_qemu import retention_probe
from ufs_inventory import require

CASES = {
    'ram-guard': ('guard', b'TINUX_RAM_OK guard'),
    'ram-off': ('off', b'TINUX_RAM_OK off'),
    'ram-denied': ('off', b'TINUX_REJECT window'),
    'ram-rtc-busy': ('off', b'TINUX_REJECT rtc'),
    'ram-refused': ('guard', b'TINUX_REJECT suspend'),
    'ram-returned': ('off', b'TINUX_REJECT wake'),
    'ram-stale': ('off', b'TINUX_REJECT lpm'),
    'ram-idle': ('guard', b'TINUX_REJECT lpm'),
    'ram-prior': ('off', b'TINUX_REJECT rtc'),
    'ram-corrupt': ('guard', b'TINUX_REJECT ufs-readback'),
}

# Never feed this file to a board builder. The production script has no
# flag to simulate MMIO, an RTC, a clock acknowledgment or a wake event.
FAKE = r'''
test -f /tinux-virtual
test "$kind" = pci
md=/run/md
rtc=/run/rtc
mkdir -p "$md" "$rtc/device/power" /run/lpm /run/pm/suspend_stats
echo enabled > "$rtc/device/power/wakeup"
echo 100 > "$rtc/since_epoch"
echo none > /run/usb-role
: > "$rtc/wakealarm"
echo '[s2idle]' > /run/pm/mem_sleep
echo 0 > /run/pm/wakeup_count
echo 0 > /run/pm/suspend_stats/success
echo 0 > /run/pm/suspend_stats/fail
echo 0 > /run/lpm/suspends
echo Y > /run/abort
echo N > /run/force
echo 'seq 0' > /run/lpm/last_entry
echo 'seq 0' > /run/lpm/last_wake
: > "$md/tinux_window"
passive() { test -f /tinux-virtual; }
battery() { test -f /tinux-virtual; }
'''

WAKE = r'''
test "$(cat "$rtc/wakealarm")" = 120
echo 120 > "$rtc/since_epoch"
: > "$rtc/wakealarm"
echo 1 > /run/pm/suspend_stats/success
echo 1 > /run/lpm/suspends
printf '%s\n' 'seq 1' 'requests md(26m,vcore) conn(emi)' 'sw_requests none' \
    > /run/lpm/last_entry
printf '%s\n' 'seq 1' 'sources RTC' 'requests none' 'abort_reason 0' \
    'bl31_path suspend' 'timer_out 622592' \
    'slept_ms 19000' '26m_off_ticks 0' 'vcore_off_ticks 0' 'deepest 0' \
    > /run/lpm/last_wake
'''


def fixture(phase: str) -> bytes:
    mode = CASES[phase][0]
    tools = Path(__file__).resolve().parents[1] / 'tools'
    script = program(mode, (tools / 'ufs_retention.sh').read_bytes()).decode()
    script = script.replace('/sys/class/usb_role/*/role', '/run/usb-role')
    script = script.replace('/dev/tty1', '/dev/ttyAMA0').replace(
        '/sys/power/', '/run/pm/')
    host = 'bad-read' if phase == 'ram-corrupt' else 'normal'
    pre, post = retention_probe(host).decode().split('step=ufs-readback\n')
    start = script.index('# Sourced once by disk PID 1')
    end = script.index('step=window\n', start)
    script = script[:start] + pre + script[end:]
    start = script.index('step=ufs-readback\n')
    end = script.index('step=alarm\n', start)
    script = script[:start] + 'step=ufs-readback\n' + post + script[end:]
    setup = FAKE
    if phase == 'ram-rtc-busy':
        setup += 'echo 900 > "$rtc/wakealarm"\n'
    wake = 'false' if phase == 'ram-refused' else WAKE
    if phase == 'ram-prior':
        setup += "echo 'seq 1' > /run/lpm/last_entry\n"
    if phase == 'ram-stale':
        wake = wake.replace("'seq 1'", "'seq 0'", 1)
    if phase == 'ram-idle':
        wake = wake.replace('bl31_path suspend', 'bl31_path idle')
    if phase == 'ram-off':
        # Synthetic positive signal to exercise the parser, not a prediction.
        wake = wake.replace('md(26m,vcore) conn(emi)', 'none')
        wake = wake.replace('26m_off_ticks 0', '26m_off_ticks 466944')
        wake = wake.replace('vcore_off_ticks 0', 'vcore_off_ticks 311296')
        wake = wake.replace('deepest 0', 'deepest 1')
    if phase == 'ram-returned':
        wake += 'echo lk > "$md/tinux_window"\n'
    status = 'unknown' if phase == 'ram-denied' else 'lk' if mode == 'guard' else 'off'
    for old, new in (
        ('test ! -e /tinux-virtual', 'test -f /tinux-virtual'),
        ('sleep 25', ':'),
        ('sleep 3\nbattery', 'battery'),
        ('test "$kind" = board', 'test "$kind" = pci'),
        ('step=handoff', setup + 'step=handoff'),
        ('/sys/module/mtk_lpm/parameters/sleep_pll_abort', '/run/abort'),
        ('/sys/module/mtk_lpm/parameters/sleep_pll_force', '/run/force'),
        ('lpm=/sys/bus/platform/devices/1c001000.syscon:low-power-manager',
         'lpm=/run'),
        ('echo "$mode" > "$md/tinux_window"',
         f'echo {status} > "$md/tinux_window"'),
        ('echo freeze > /run/pm/state', wake),
    ):
        require(script.count(old) == 1, 'RAM fixture anchor: ' + old)
        script = script.replace(old, new)
    return script.encode()


def prepare_window(args, phase: str):
    folder = args.out / ('fixture-' + phase)
    folder.mkdir()
    base = args.out / 'rescue/receiver.img'
    files = extension(base.read_bytes(), (args.out / 'disk/initrd').read_bytes())
    require(files.get('tinux-virtual') == b'pci\n', 'virtual disks only')
    files['tinux-ram-test'] = fixture(phase)
    files['tinux-retention'] = retention_probe('normal')
    initrd = folder / 'initrd'
    extend(base, initrd, files)
    config = menu(True, False).replace(
        b'rdinit=/tinux-crypt noresume tinux.stage=disk',
        b'rdinit=/tinux-ram-test noresume tinux.stage=ram')
    return folder, pack(args, folder, initrd, config, True)


def verify_window(phase: str, report: bytes) -> None:
    expected = CASES[phase][1]
    require(expected in report.splitlines() and
            b'TINUX_USERDATA_RW' not in report and
            b'Enter passphrase' not in report and
            b'TINUX_DISK_HANDOFF' not in report, 'RAM stop condition')
    success = phase in ('ram-guard', 'ram-off')
    require(report.count(b'TINUX_RAM_OK') == int(success) and
            report.count(b'TINUX_REJECT') == int(not success),
            'unexpected RAM result')
    paired = success or phase in ('ram-stale', 'ram-idle')
    returned = paired or phase == 'ram-returned'
    attempted = returned or phase == 'ram-refused'
    entered = phase not in ('ram-rtc-busy', 'ram-prior')
    checkpoints = [
        (b'TINUX_RAM_BATTERY_OK', True),
        (b'TINUX_WINDOW_BEGIN', entered),
        (b'TINUX_WINDOW_OK', entered and phase != 'ram-denied'),
        (b'TINUX_RAM_SLEEP', attempted),
        (b'TINUX_RAM_SUSPEND_RETURN', returned),
    ]
    previous = -1
    for marker, present in checkpoints:
        require(report.count(marker) == int(present), 'wrong RAM checkpoint')
        if present:
            position = report.index(marker)
            require(position > previous, 'out-of-order RAM checkpoint')
            previous = position
    reads = report.count(b'TINUX_UFS_READBACK_OK')
    require(reads == (2 if paired else int(attempted)), 'wrong readback count')

    if success:
        for line in (b'seq 1 bl31_path suspend', b'entry_sw none',
                     b'wake_requests none', b'sources RTC',
                     b'timer_out 622592 slept_ms 19000'):
            require(line in report.splitlines(), 'missing paired evidence')
        evidence = {
            'ram-guard': (b'entry_requests md(26m,vcore) conn(emi)',
                          b'26m_off_ticks 0 (0.00%)',
                          b'vcore_off_ticks 0 (0.00%)', b'deepest 0'),
            'ram-off': (b'entry_requests none',
                        b'26m_off_ticks 466944 (75.00%)',
                        b'vcore_off_ticks 311296 (50.00%)', b'deepest 1'),
        }
        for line in evidence[phase]:
            require(line in report.splitlines(), 'wrong residency report')
