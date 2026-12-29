#!/bin/sh
# PID 1 only. Validate the private GPT profile with every node still locked.
set -eu
test "$$" = 1
# Record only monotonic timestamps in the kernel log, never disk IDs.
if [ -c /dev/kmsg ]; then echo '<6>tinux: GPT begin' >/dev/kmsg || :; fi
read -r uuid start length blocks < /tinux-target
read -r kind capacity < /tinux-layout
case "$kind" in
    pci)
        test -f /tinux-virtual
        grep -Fzxq linux,dummy-virt /sys/firmware/devicetree/base/compatible
        ;;
    board)
        test ! -e /tinux-virtual
        grep -Fzxq unihertz,titan2 /sys/firmware/devicetree/base/compatible
        grep -Fzxq mediatek,mt6878 /sys/firmware/devicetree/base/compatible
        ;;
    *) exit 1 ;;
esac
test "$capacity" = "$((blocks * 8))"
node=
for dev in /sys/block/sd*/sd*; do
    if grep -Fxq PARTNAME=userdata "$dev/uevent"; then
        test -z "$node"
        node=${dev##*/}
        disk=${dev%/*}
        test "$node" = "${disk##*/}75"
        test "$(cat "$dev/partition")" = 75
        test "$(cat "$dev/start")" = "$((start * 8))"
        test "$(cat "$dev/size")" = "$((length * 8))"
        test "$(cat "$dev/ro")" = 1
    else
        test "$?" = 1
    fi
done
test -n "$node"
target=/dev/$node
parent=/dev/${disk##*/}
test -b "$target"
test -b "$parent"
test "$(cat "$disk/size")" = "$capacity"
test "$(cat "$disk/queue/logical_block_size")" = 4096
test "$(cat "$disk/ro")" = 1

match_blocks() {
    # The klibc dd in the base initrd seeks once per skipped block.
    # Use Debian coreutils for these reads only. Keep the size and digest checks.
    /tinux-gpt-dd if="$1" bs=4096 skip="$2" count="$3" of=/run/sample \
        status=none
    test "$(stat -c %s /run/sample)" = "$((4096 * $3))"
    actual=$(sha256sum /run/sample)
    rm /run/sample
    test "${actual%% *}" = "$4"
}

count=0
while read -r lba size expected; do
    match_blocks "$parent" "$lba" "$size" "$expected"
    count=$((count + 1))
done < /tinux-gpt
test "$count" = 5
if [ -c /dev/kmsg ]; then echo '<6>tinux: GPT end' >/dev/kmsg || :; fi
echo TINUX_GPT_MATCH

open_target() {
    /tinux-window target-open /tinux-layout > /run/opened
    test "$(cat /run/opened)" = "$node"
    echo TINUX_USERDATA_RW
}
