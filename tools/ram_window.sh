#!/bin/sh
# Separate RAM PID 1. No disk mapping, shell, radio startup or disk-backed swap.
set -eu
set +x
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 077
test "$$" = 1
step=setup
run=unknown
alarm=
rtc=/sys/class/rtc/rtc0
md=/sys/bus/platform/devices/d180000.mddriver
mode=@MODE@
md_expected=@RESULT@
enabled=no
opened=no
install=no
battery_seen=no
md_fault=

apu=/sys/bus/platform/drivers/mtk-apu-pwr/190f0000.system-controller/stage
apu_ready='r done, w used, r used, RISC-V deep idle, automatic run'

# The kernel vetoes sleep only while the automatic run is in progress.
# Before it starts, "none" is possible even with autostart enabled.
wait_apu() {
    step=apu-stage
    left=120
    echo TINUX_RAM_APU_WAIT
    while :; do
        state=$(cat "$apu")
        case "$state" in
            "$apu_ready") break ;;
            none|busy|\
            'r done, w used, r used, RISC-V booting, automatic run'|\
            'r done, w used, r used, RISC-V running, automatic run'|\
            'r done, w used, r used, RISC-V powering off, automatic run')
                if [ "$left" = 0 ]; then
                    step=apu-timeout
                    exit 1
                fi
                left=$((left - 1))
                sleep 1
                ;;
            *) exit 1 ;;
        esac
    done
    echo "TINUX_RAM_APU_READY polls=$((121 - left))"
}

disarm() {
    # Also used from the exit trap with errexit disabled.
    armed=$(cat "$rtc/wakealarm") || return 1
    if [ -n "$armed" ]; then
        test "$armed" = "$alarm" || return 1
        echo 0 > "$rtc/wakealarm" || return 1
        armed=$(cat "$rtc/wakealarm") || return 1
        test -z "$armed" || return 1
    fi
    alarm=
}

# Repeat only fixed labels and checked measurements. Never re-read the
# modem or the sleep records here. The original machine markers stay unique.
photo() {
    if [ "$step" != done ]; then
        echo "RESULT $run   $mode   REJECT $step"
        if [ -n "$md_fault" ]; then echo "MD $md_fault"; fi
        return 0
    fi
    echo "RESULT $run   $mode   PASS   UFS readbacks 2/2"
    if [ "$mode" != off ]; then
        echo "MD before $md_before"
        echo "MD after $md_after"
    fi
    printf 'entry %s\nwake %s\nsources %s\n' "$before" "$after" "$sources"
    echo "slept_ms $ms   timer_out $total   deepest $deepest"
    echo "26m_off_ticks $clock   vcore_off_ticks $core"
    if [ "$mode" = attach ]; then
        echo "LP $lp"
        echo "RC entry $rc_entry"
        echo "RC wake  $rc_wake"
    fi
}

# A bounded photo interval after RTC cleanup. Keep the short exit for
# early failures. A display failure must not interrupt PID 1 shutdown.
show_result() (
    set -eu
    duration=25
    case "$battery_seen/$step" in
        yes/rtc|yes/rtc-disarm) ;;
        yes/*) duration=90 ;;
    esac
    remaining=$duration
    while [ "$remaining" -gt 0 ]; do
        case "$remaining" in
            "$duration"|60|30) photo ;;
        esac
        if [ "$battery_seen" = yes ] && ! battery; then
            echo 'Ending display - battery or cable changed'
            exit 1
        fi
        case "$remaining" in
            "$duration"|60|30|5)
                echo "TINUX_RUN $run - POWER OFF IN ${remaining}s"
                ;;
        esac
        sleep 5
        remaining=$((remaining - 5))
    done
)

finish() {
    trap - 0
    set +e
    if [ -n "$alarm" ] && ! disarm; then
        echo TINUX_RTC_BUSY
        step=rtc-disarm
    fi
    if [ "$step" = done ] && [ "$1" != 0 ]; then step=result; fi
    if [ "$step" = done ]; then
        echo "TINUX_RAM_OK $mode"
    else
        echo "TINUX_REJECT $step"
    fi
    show_result
    echo "TINUX_RUN $run - REQUESTING POWER OFF"
    poweroff -f || echo o > /proc/sysrq-trigger
    while :; do sleep 1; done
}

passive() {
    for flag in power_ctrl runtime_data data wwan_ports ccif_regs \
            ccb_data_lk ccif_clk_hold; do
        test "$(cat "/sys/module/mtk_ccci/parameters/$flag")" = N
    done
    test ! -L /sys/bus/platform/devices/10014000.dpmaif/driver
    test -e /sys/bus/platform/drivers/mtk-ccci-md/d180000.mddriver
    test "$(cat "$md/power/wakeup")" = enabled
    test ! -e "$md/of_node/power-domains"
    grep -Fzxq "$mode" "$md/of_node/tinux,ram-window"
    if [ "$mode" = guard ]; then
        test ! -e "$md/of_node/mediatek,modem-power-domain"
    else
        test "$mode" = attach || test "$mode" = off
        test -e "$md/of_node/mediatek,modem-power-domain"
    fi
}

battery() {
    # Also called from the exit trap, where errexit does not apply.
    test "$(cat /sys/class/usb_role/*/role)" = none || return 1
    test "$(cat /sys/class/power_supply/mt6375*/online)" = 0 || return 1
    test "$(cat /sys/class/power_supply/sh366100-*/status)" = Discharging ||
        return 1
    capacity=$(cat /sys/class/power_supply/sh366100-*/capacity) || return 1
    t=$(cat /sys/class/power_supply/sh366100-*/temp) || return 1
    case "$capacity$t" in *[!0-9]*) return 1 ;; esac
    test "$capacity" -gt 25 && test "$capacity" -le 100 || return 1
    test "$t" -gt 150 && test "$t" -lt 400 || return 1
}

# Read as PID 1 after each guard readback. The modem remains under LK.
observe_md() {
    if [ "$mode" = off ]; then return 0; fi
    step=md-status-$1
    set -- "$1" /sys/bus/platform/drivers/mtk-power-controller/*/tinux_md_status
    test "$#" = 2
    test -r "$2"
    IFS= read -r sample < "$2"
    printf '%s\n' "$sample" | grep -Eq \
        '^req=[01] ack=[01] iso=[0-3] infra1=[01] infra=[01] emi=[0-3] en=[01]{2} emi_en=[0-3]$'
    echo "TINUX_MD $1 $sample"
    md_fault=$sample
    test "$sample" = 'req=1 ack=1 iso=0 infra1=0 infra=0 emi=0 en=00 emi_en=0'
    case "$1" in
        before) md_before=$sample ;;
        after) md_after=$sample ;;
    esac
    md_fault=
}

# PID 1 alone may read the delta attribute. Check both RC rows before
# printing any of the paired evidence, including the informational states.
observe_pair() {
    step=md-sleep
    IFS= read -r lp < "$md/tinux_lp"
    case "$lp" in
        unmapped|unchanged|inconsistent|out-of-window) ;;
        invalid\ *)
            states='(ok|unmapped|blank|guard|sequence|changing)'
            printf '%s\n' "$lp" |
                grep -Eq "^invalid before=$states after=$states\$"
            test "$lp" != 'invalid before=ok after=ok'
            test "$lp" != 'invalid before=unmapped after=unmapped'
            ;;
        *)
            printf '%s\n' "$lp" |
                grep -Eq '^updated ticks=[0-9]{1,6} md_us=[0-9]{1,8}$'
            ticks=${lp#updated ticks=}
            test "${ticks%% *}" -le 819200
            test "${lp##*md_us=}" -le 25000000
            ;;
    esac

    step=rc-pair
    rc_entry=$(clock_row /run/entry)
    rc_wake=$(clock_row /run/wake)
    echo "TINUX_LP $lp"
    echo "TINUX_RC entry $rc_entry"
    echo "TINUX_RC wake  $rc_wake"
}

clock_row() {
    test "$(grep -cE '^tinux_rc([[:space:]]|$)' "$1")" = 1 || return 1
    row=$(grep '^tinux_rc ' "$1") || return 1
    test "${#row}" = 36 || return 1
    printf '%s\n' "$row" | grep -Eq '^tinux_rc [01]{6}(/[01]{6}){3}$' ||
        return 1
    printf '%s\n' "${row#tinux_rc }"
}

confirm() {
    passive
    read -r result < "$md/tinux_window"
    test "$result" = "$md_expected"
}

trap 'finish "$?"' 0
mkdir -p /proc /sys /dev /run
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t tmpfs -o size=32m,nodev,nosuid,mode=0755 tmpfs /run
exec </dev/tty1 >/dev/tty1 2>&1
echo 1 > /proc/sys/kernel/modules_disabled
# A fresh display tag per run. Never print a device or boot identifier.
if IFS=- read -r tag rest < /proc/sys/kernel/random/uuid; then
    case "$tag" in
        *[!0-9a-f]*) ;;
        ????????) run=$tag ;;
    esac
fi
echo "TINUX_RUN $run - RAM TEST"
step=profile
grep -Eq '(^| )tinux\.stage=ram( |$)' /proc/cmdline
grep -qw noresume /proc/cmdline
test ! -e /tinux-virtual
test ! -e /tinux-permit
test ! -e /tinux-format
test ! -e /tinux-stage
test ! -e /dev/mapper/tinux
read -r header < /proc/swaps
test -n "$header"
if grep -q ^/ /proc/swaps; then exit 1; fi
gzip -dc /proc/config.gz > /run/config
actual=$(sha256sum /run/config)
test "${actual%% *}" = "$(cat /tinux-config)"
step=lock
for retry in 1 2 3 4 5 6 7 8; do
    if /tinux-window lock /tinux-layout; then break; fi
    test "$retry" != 8
    sleep 1
done
sleep 1
/tinux-window check /tinux-layout
step=identity
. /tinux-device
test "$kind" = board
cryptsetup isLuks --type luks2 "$target"
test "$(cryptsetup luksUUID "$target")" = "$(cat /tinux-luks)"
step=handoff
passive
test -w "$md/tinux_window"
wait_apu
step=battery
echo "TINUX_RUN $run - EXPECT DARK SCREEN FOR ABOUT 20s"
echo 'TINUX RAM @MODE@ - unplug USB now'
for retry in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    if [ "$(cat /sys/class/usb_role/*/role)" = none ]; then break; fi
    sleep 2
done
sleep 3
battery
battery_seen=yes
echo TINUX_RAM_BATTERY_OK
step=rtc
test "$(cat /sys/power/mem_sleep)" = '[s2idle]'
test "$(cat /sys/module/mtk_lpm/parameters/sleep_pll_abort)" = Y
test "$(cat /sys/module/mtk_lpm/parameters/sleep_pll_force)" = N
test "$(cat "$rtc/device/power/wakeup")" = enabled
armed=$(cat "$rtc/wakealarm")
test -z "$armed"
test "$(cat /sys/power/suspend_stats/success)" = 0
test "$(cat /sys/power/suspend_stats/fail)" = 0
lpm=/sys/bus/platform/devices/1c001000.syscon:low-power-manager/lpm
test "$(cat "$lpm/suspends")" = 0
for record in last_entry last_wake; do
    grep -Fxq 'seq 0' "$lpm/$record"
done

@IDLE@
step=apu-window
test "$(cat "$apu")" = "$apu_ready"
step=window
echo "TINUX_WINDOW_BEGIN $mode"
echo "$mode" > "$md/tinux_window"
confirm
echo "TINUX_WINDOW_OK $mode"
@READBACK@

step=apu-alarm
test "$(cat "$apu")" = "$apu_ready"
observe_md before
step=alarm
battery
confirm
armed=$(cat "$rtc/wakealarm")
test -z "$armed"
now=$(cat "$rtc/since_epoch")
deadline=$((now + 20))
alarm=$deadline
echo "$alarm" > "$rtc/wakealarm"
test "$(cat "$rtc/wakealarm")" = "$alarm"
test "$((alarm - $(cat "$rtc/since_epoch")))" -ge 18
step=apu-suspend
test "$(cat "$apu")" = "$apu_ready"
step=suspend
echo TINUX_RAM_SLEEP
echo "TINUX_RUN $run - SUSPEND REQUEST NEXT"
read -r events < /sys/power/wakeup_count
test "$((deadline - $(cat "$rtc/since_epoch")))" -ge 15
echo "$events" > /sys/power/wakeup_count
echo freeze > /sys/power/state
step=wake
echo TINUX_RAM_SUSPEND_RETURN
echo "TINUX_RUN $run - RETURNED - CHECKING STORAGE"
disarm
confirm
test "$(cat /sys/power/suspend_stats/success)" = 1
test "$(cat /sys/power/suspend_stats/fail)" = 0
test "$(cat "$lpm/suspends")" = 1
# Capture before UFS is rechecked. A missing record must not skip readback.
captured=no
if cat "$lpm/last_entry" > /run/entry && cat "$lpm/last_wake" > /run/wake; then
    captured=yes
fi
elapsed=$(cat "$rtc/since_epoch")
test "$elapsed" -ge "$deadline"
test "$elapsed" -le "$((deadline + 5))"
step=post-wake
battery
. /tinux-retention
confirm
observe_md after
step=lpm
test "$captured" = yes
# Keep validated counters in PID 1 for the final display.
sleep_report() {
@LPM@
}
sleep_report /run/entry /run/wake 1
if [ "$mode" = attach ]; then observe_pair; fi
step=done
