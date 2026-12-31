"""Run the RAM PID 1 with real virtual UFS disks and synthetic PM responses."""

from pathlib import Path
import re

from boot_ram import extend
from crypt_menu import extension, menu, pack
from ram_window import RESULTS, program
from retention_qemu import retention_probe
from ufs_inventory import require

CASES = {
    'ram-attach': ('attach', b'TINUX_RAM_OK attach'),
    'ram-attach-unmapped': ('attach', b'TINUX_RAM_OK attach'),
    'ram-attach-first': ('attach', b'TINUX_RAM_OK attach'),
    'ram-attach-format': ('attach', b'TINUX_REJECT md-sleep'),
    'ram-attach-enable': ('attach', b'TINUX_REJECT md-status-before'),
    'ram-attach-lp': ('attach', b'TINUX_REJECT md-sleep'),
    'ram-attach-duplicate': ('attach', b'TINUX_REJECT rc-pair'),
    'ram-attach-rc': ('attach', b'TINUX_REJECT rc-pair'),
    'ram-attach-busy': ('attach', b'TINUX_REJECT window'),
    'ram-attach-event': ('attach', b'TINUX_REJECT wake'),
    'ram-emi-request': ('guard', b'TINUX_REJECT md-status-before'),
    'ram-emi-wake': ('attach', b'TINUX_REJECT md-status-after'),
    'ram-attach-emi': ('attach', b'TINUX_REJECT md-status-before'),
    'ram-attach-change': ('attach', b'TINUX_REJECT md-status-after'),
    'ram-guard': ('guard', b'TINUX_RAM_OK guard'),
    'ram-md-missing': ('guard', b'TINUX_REJECT md-status-before'),
    'ram-md-partial': ('guard', b'TINUX_REJECT md-status-before'),
    'ram-md-changed': ('guard', b'TINUX_REJECT md-status-after'),
    'ram-off': ('off', b'TINUX_RAM_OK off'),
    'ram-apu-delay': ('guard', b'TINUX_RAM_OK guard'),
    'ram-apu-stopped': ('guard', b'TINUX_REJECT apu-stage'),
    'ram-apu-timeout': ('guard', b'TINUX_REJECT apu-timeout'),
    'ram-apu-window': ('guard', b'TINUX_REJECT apu-window'),
    'ram-apu-alarm': ('guard', b'TINUX_REJECT apu-alarm'),
    'ram-apu-suspend': ('guard', b'TINUX_REJECT apu-suspend'),
    'ram-apu-replaced': ('guard', b'TINUX_REJECT rtc-disarm'),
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
apu=/run/apu
echo "$apu_ready" > "$apu"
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
    end = script.index('step=apu-window\n', start)
    script = script[:start] + pre + script[end:]
    start = script.index('step=ufs-readback\n')
    end = script.index('step=apu-alarm\n', start)
    script = script[:start] + 'step=ufs-readback\n' + post + script[end:]
    setup = FAKE
    status_path = '/sys/bus/platform/drivers/mtk-power-controller/*/tinux_md_status'
    require(script.count(status_path) == 1, 'observer path')
    script = script.replace(status_path, '/run/banks/*/tinux_md_status')
    sample = 'req=1 ack=1 iso=0 infra1=0 infra=0 emi=0 en=00 emi_en=0'
    bank = '/run/banks/spm/tinux_md_status'
    if phase != 'ram-md-missing':
        partial = phase in ('ram-md-partial', 'ram-attach-emi')
        value = sample.replace('emi=0', 'emi=1') if partial else sample
        if phase == 'ram-emi-request':
            value = sample.replace('emi_en=0', 'emi_en=1')
        if phase == 'ram-attach-enable':
            value = sample.replace('en=00', 'en=01')
        setup += f"mkdir -p /run/banks/spm\necho '{value}' > {bank}\n"
    if phase in ('ram-apu-delay', 'ram-apu-timeout'):
        setup += 'echo none > "$apu"\n'
        # Replace only the wait loop's sleep. Exercise all 121 polls.
        wait = ':'
        if phase == 'ram-apu-delay':
            wait = """case "$left" in
                    119) echo busy > "$apu" ;;
                    118) echo "$apu_ready" > "$apu" ;;
                esac"""
        delay = '                sleep 1\n'
        require(script.count(delay) == 1, 'APU wait anchor')
        script = script.replace(delay, '                ' + wait + '\n')
    if phase == 'ram-apu-stopped':
        setup += 'echo stopped > "$apu"\n'
    for stage in ('window', 'alarm', 'suspend'):
        if phase == 'ram-apu-' + stage:
            marker = 'step=apu-' + stage + '\n'
            require(script.count(marker) == 1, 'APU fault anchor')
            script = script.replace(marker, marker + 'echo busy > "$apu"\n')
    if phase == 'ram-apu-replaced':
        script = script.replace('step=apu-suspend\n', """step=apu-suspend
echo 901 > "$rtc/wakealarm"
echo busy > "$apu"
""")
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
    if phase in ('ram-md-changed', 'ram-attach-change'):
        value = sample.replace('ack=1', 'ack=0')
        wake += f"echo '{value}' > {bank}\n"
    if phase == 'ram-emi-wake':
        value = sample.replace('emi_en=0', 'emi_en=2')
        wake += f"echo '{value}' > {bank}\n"
    if phase in ('ram-returned', 'ram-attach-event'):
        wake += 'echo lk > "$md/tinux_window"\n'
    if mode == 'attach':
        delta = 'updated ticks=491520 md_us=15000000'
        if phase == 'ram-attach-unmapped':
            delta = 'unmapped'
        if phase == 'ram-attach-first':
            delta = 'invalid before=blank after=ok'
        if phase == 'ram-attach-format':
            delta = 'invalid before=ok after=ok'
        if phase == 'ram-attach-lp':
            delta = 'updated ticks=819201 md_us=0'
        wake += f"""echo '{delta}' > "$md/tinux_lp"
echo 'tinux_rc 100001/100000/100001/000001' >> /run/lpm/last_entry
"""
        row = 'tinux_rc 000001/000001/000001/000000'
        if phase == 'ram-attach-rc':
            row = row[:-1] + 'x'
        wake += f"echo '{row}' >> /run/lpm/last_wake\n"
        if phase == 'ram-attach-duplicate':
            wake += f"echo '{row}' >> /run/lpm/last_wake\n"
    status = RESULTS[mode].decode()
    if phase in ('ram-denied', 'ram-attach-busy'):
        status = 'unknown'
    for old, new in (
        ('test ! -e /tinux-virtual', 'test -f /tinux-virtual'),
        ('        sleep 5\n', '        echo TINUX_FAKE_DELAY\n'),
        ('    show_result\n',
         '    echo "TINUX_FAKE_RTC $(cat "$rtc/wakealarm")end"\n'
         '    show_result\n'),
        ('echo 0 > "$rtc/wakealarm" ||', ': > "$rtc/wakealarm" ||'),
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


def verify_progress(report: bytes, attempted: bool, returned: bool,
                    extended: bool) -> None:
    """Ensure the screen identifies a single run and its shutdown intent."""
    labels = [b'RAM TEST']
    if b'unplug USB now' in report:
        labels.append(b'EXPECT DARK SCREEN FOR ABOUT 20s')
    if attempted:
        labels.append(b'SUSPEND REQUEST NEXT')
    if returned:
        labels.append(b'RETURNED - CHECKING STORAGE')
    times = (90, 60, 30, 5) if extended else (25, 5)
    labels += [f'POWER OFF IN {n}s'.encode() for n in times]
    labels.append(b'REQUESTING POWER OFF')
    seen = [s for s in report.splitlines() if s.startswith(b'TINUX_RUN ')]
    require(bool(seen), 'no RAM run markers')
    first = re.fullmatch(rb'TINUX_RUN ([0-9a-f]{8}) - RAM TEST', seen[0])
    require(first is not None, 'invalid RAM run tag')
    prefix = b'TINUX_RUN ' + first.group(1) + b' - '
    require(seen == [prefix + label for label in labels],
            'mixed or missing RAM run markers')


def verify_window(phase: str, report: bytes) -> None:
    expected = CASES[phase][1]
    require(expected in report.splitlines() and
            b'TINUX_USERDATA_RW' not in report and
            b'Enter passphrase' not in report and
            b'TINUX_DISK_HANDOFF' not in report, 'RAM stop condition')
    success = phase in ('ram-guard', 'ram-attach', 'ram-off', 'ram-apu-delay',
                        'ram-attach-unmapped', 'ram-attach-first')
    require(report.count(b'TINUX_RAM_OK') == int(success) and
            report.count(b'TINUX_REJECT') == int(not success),
            'unexpected RAM result')
    paired = success or phase in ('ram-stale', 'ram-idle', 'ram-md-changed',
                                   'ram-attach-change', 'ram-attach-duplicate',
                                   'ram-attach-rc', 'ram-attach-lp',
                                   'ram-attach-format', 'ram-emi-wake')
    returned = paired or phase in ('ram-returned', 'ram-attach-event')
    attempted = returned or phase == 'ram-refused'
    ready = phase not in ('ram-apu-stopped', 'ram-apu-timeout')
    entered = ready and phase not in ('ram-rtc-busy', 'ram-prior',
                                      'ram-apu-window')
    require(report.count(b'unplug USB now') == int(ready), 'unplug prompt')
    extended = ready and phase not in (
        'ram-rtc-busy', 'ram-prior', 'ram-apu-replaced')
    verify_progress(report, attempted, returned, extended)
    require(report.index(expected) < report.index(b'POWER OFF IN '),
            'RAM result after shutdown prompt')
    require(report.splitlines().count(b'TINUX_FAKE_DELAY') ==
            (18 if extended else 5), 'wrong photo duration')
    tag = report.split(b'TINUX_RUN ', 1)[1].split(b' ', 1)[0]
    result = (b'PASS   UFS readbacks 2/2' if success
              else expected.removeprefix(b'TINUX_'))
    title = b'   '.join((b'RESULT ' + tag, CASES[phase][0].encode(), result))
    photos = [s for s in report.splitlines() if s.startswith(b'RESULT ')]
    require(photos == [title] * (3 if extended else 1), 'photo verdict')
    require(report.index(expected) < report.index(title), 'early photo')
    allowed = entered and phase not in ('ram-denied', 'ram-attach-busy')
    checkpoints = [
        (b'TINUX_RAM_APU_WAIT', True),
        (b'TINUX_RAM_APU_READY', ready),
        (b'TINUX_RAM_BATTERY_OK', ready),
        (b'TINUX_WINDOW_BEGIN', entered),
        (b'TINUX_WINDOW_OK', allowed),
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
    if ready:
        polls = b'3' if phase == 'ram-apu-delay' else b'1'
        require(b'TINUX_RAM_APU_READY polls=' + polls in report.splitlines(),
                'wrong APU poll count')
    replaced = phase == 'ram-apu-replaced'
    require(report.count(b'TINUX_RTC_BUSY') == int(replaced),
            'unconfirmed alarm cleanup')
    saved = b'901' if replaced else b'900' if phase == 'ram-rtc-busy' else b''
    require(b'TINUX_FAKE_RTC ' + saved + b'end' in report.splitlines(),
            'alarm lost or left armed')
    reads = report.count(b'TINUX_UFS_READBACK_OK')
    first = allowed and phase != 'ram-corrupt'
    require(reads == int(first) + int(paired), 'wrong readback count')

    observations = [s for s in report.splitlines() if s.startswith(b'TINUX_MD ')]
    wanted = []
    good = b'req=1 ack=1 iso=0 infra1=0 infra=0 emi=0 en=00 emi_en=0'
    if (CASES[phase][0] != 'off' and first
            and phase not in ('ram-apu-alarm', 'ram-md-missing')):
        partial = phase in ('ram-md-partial', 'ram-attach-emi')
        before = good.replace(b'emi=0', b'emi=1') if partial else good
        if phase == 'ram-emi-request':
            before = good.replace(b'emi_en=0', b'emi_en=1')
        if phase == 'ram-attach-enable':
            before = good.replace(b'en=00', b'en=01')
        wanted.append(b'TINUX_MD before ' + before)
        if paired:
            changed = phase in ('ram-md-changed', 'ram-attach-change')
            after = good.replace(b'ack=1', b'ack=0') if changed else good
            if phase == 'ram-emi-wake':
                after = good.replace(b'emi_en=0', b'emi_en=2')
            wanted.append(b'TINUX_MD after ' + after)
    require(observations == wanted, 'wrong modem observation')
    pair = [s for s in report.splitlines()
            if s.startswith((b'TINUX_LP ', b'TINUX_RC '))]
    if success and CASES[phase][0] == 'attach':
        delta = {
            'ram-attach': b'updated ticks=491520 md_us=15000000',
            'ram-attach-unmapped': b'unmapped',
            'ram-attach-first': b'invalid before=blank after=ok',
        }[phase]
        require(pair == [b'TINUX_LP ' + delta,
                         b'TINUX_RC entry 100001/100000/100001/000001',
                         b'TINUX_RC wake  000001/000001/000001/000000'],
                'incorrect modem or clock pair')
        for line in pair:
            require(report.splitlines().count(line.removeprefix(b'TINUX_'))
                    == 3, 'missing modem evidence on photo page')
        require(report.index(pair[0]) > report.rindex(b'TINUX_UFS_READBACK_OK'),
                'pair exposed before post-wake readback')
    else:
        require(not pair, 'partial modem or clock report')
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
        for line in evidence['ram-off' if phase == 'ram-off' else 'ram-guard']:
            require(line in report.splitlines(), 'wrong residency report')
        for line in wanted:
            require(report.splitlines().count(line.removeprefix(b'TINUX_'))
                    == 3, 'missing MD sample on photo page')
        off = phase == 'ram-off'
        for line in (
            b'slept_ms 19000   timer_out 622592   deepest ' +
            (b'1' if off else b'0'),
            (b'26m_off_ticks 466944   vcore_off_ticks 311296' if off else
             b'26m_off_ticks 0   vcore_off_ticks 0'),
        ):
            require(report.splitlines().count(line) == 3, 'photo counters')
