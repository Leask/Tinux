#!/bin/sh
# The early driver defers its first successful probe until unlock.
set -eu
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
driver=/sys/bus/platform/drivers/mt7921-soc
file=/usr/lib/firmware/mediatek/mt6878/WIFI
test "$(stat -c '%u:%a' "$file")" = 0:600
test -s "$file"
test "$(cat /proc/sys/kernel/modules_disabled)" = 1
found=
for dev in /sys/bus/platform/devices/*; do
    match=$dev/of_node/compatible
    if test -r "$match" && grep -Fzxq 'mediatek,mt6878-wifi' "$match"; then
        test -z "$found"
        found=$dev
    fi
done
test -n "$found"
# cfg80211 is built in, the signed database lives on encrypted root.
iw reg reload
if test ! -L "$found/driver"; then
    printf '%s\n' "${found##*/}" > "$driver/bind"
fi
test "$(readlink -f "$found/driver")" = "$driver"
