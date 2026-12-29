#!/bin/sh
# Sourced from PID 1, after the strict UFS guard sealed all three LUNs.
set -eu
test "$$" = 1
grep -Fzxq linux,dummy-virt /sys/firmware/devicetree/base/compatible
grep -Eq '(^| )tinux\.ufs=pci( |$)' /proc/cmdline
read -r number uuid first last ticket < /tinux-plan
test "$number" = 75
node=
for candidate in /sys/block/sd*/sd*; do
    if grep -Fxq PARTNAME=userdata "$candidate/uevent"; then
        test -z "$node"
        test "$(cat "$candidate/partition")" = "$number"
        node=${candidate##*/}
        disk=${candidate%/*}
    fi
done
test -n "$node"
test "$node" = "${disk##*/}$number"
target=/dev/$node
test "$(cat "/sys/class/block/$node/ro")" = 1
test "$(cat "/sys/class/block/$node/start")" = 16384
test "$(cat "/sys/class/block/$node/size")" = 25165824
parent=/dev/${disk##*/}
sectors=$(cat "$disk/size")
test "$sectors" = 25186304
test "$(cat "$disk/ro")" = 1

check_bytes() {
    dd if="$1" bs=4096 skip="$2" count="$3" of=/run/sample 2>/dev/null
    test "$(stat -c %s /run/sample)" = "$((4096 * $3))"
    digest=$(sha256sum /run/sample)
    test "${digest%% *}" = "$4"
    rm /run/sample
}

# Both GPT headers, tables, protective MBR and adjacent padding.
check_bytes "$parent" 0 8 "$first"
check_bytes "$parent" "$((sectors / 8 - 8))" 8 "$last"
echo TINUX_GPT_MATCH

open_target() {
    "$window" lab-open /tinux-layout > /run/opened
    test "$(cat /run/opened)" = "$node"
    echo TINUX_USERDATA_RW
}
