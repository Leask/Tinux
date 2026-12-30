#!/bin/sh
# Sourced once by disk PID 1 after the normal read-only GPT and LUKS checks.
# Let runtime PM idle the controller. Never force a PM setting or unmount.
set -eu
step=ufs-controller
test "$$" = 1
test "$kind" = board
test "$enabled" = no
test "$opened" = no
test "$install" = no
host=/sys/bus/platform/devices/112b0000.ufshci
test -e "$host/of_node/mediatek,ufs-rtff-mtcmos"
test -e "$host/of_node/mediatek,ufs-disable-mcq"
test "$(cat "$host/power/control")" = auto
test "$(cat "$disk/ro")" = 1
test "$(cat "$disk/$node/ro")" = 1
step=ufs-idle
echo TINUX_UFS_IDLE_WAIT
for retry in 1 2 3 4 5 6 7 8 9 10; do
    state=$(cat "$host/power/runtime_status")
    case "$state" in
        suspended) break ;;
        active|suspending) sleep 1 ;;
        *) exit 1 ;;
    esac
done
test "$(cat "$host/power/runtime_status")" = suspended
echo '<6>tinux: UFS runtime suspended' >/dev/kmsg
step=ufs-readback
count=0
while read -r lba size expected; do
    /tinux-gpt-dd if="$parent" of=/run/sample bs=4096 iflag=direct \
        skip="$lba" count="$size" status=none
    if [ "$count" = 0 ]; then
        test "$(cat "$host/power/runtime_status")" = active
    fi
    test "$(stat -c %s /run/sample)" = "$((4096 * size))"
    actual=$(sha256sum /run/sample)
    rm /run/sample
    test "${actual%% *}" = "$expected"
    count=$((count + 1))
done < /tinux-gpt
test "$count" = 5
/tinux-window check /tinux-layout
echo '<6>tinux: UFS direct readback verified' >/dev/kmsg
echo TINUX_UFS_READBACK_OK
