#!/bin/sh
# Disk-only test entry. No formatting code or USB payload is needed.
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077
test "$$" = 1
test -f /tinux-plan
step=setup
reject() {
    trap - 0
    echo "TINUX_RESCUE_REQUIRED $step"
    poweroff -f || echo o > /proc/sysrq-trigger
    while :; do sleep 1; done
}
trap reject 0
mkdir -p /proc /sys /dev /root /run
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
mount -t tmpfs -o mode=0755,nodev,nosuid tmpfs /run
test ! -e /dev/vport0p1
test ! -e /tinux-install
test ! -e /tinux-format
test -e /proc/swaps
if [ -e /proc/sys/kernel/modules_disabled ]; then
    echo 1 > /proc/sys/kernel/modules_disabled
fi
step=config
gzip -dc /proc/config.gz > /run/config
actual=$(sha256sum /run/config)
test "${actual%% *}" = "$(cat /tinux-config)"
grep -Eq '(^| )tinux\.lab=boot( |$)' /proc/cmdline
step=layout
window=/tinux-window
"$window" lab-lock /tinux-layout
. /tinux-userdata
step=uuid
test "$(blkid -s UUID -o value "$target")" = "$uuid"
step=root
mount -t btrfs -o ro,rescue=nologreplay,skip_balance,subvol=@ "$target" /root
test "$(cat /root/etc/tinux-root)" = "$uuid"
test -x /root/sbin/init
umount /root
step=enable
open_target
step=mount
mount -t btrfs -o rw,noatime,nodiscard,subvol=@ "$target" /root
test "$(cat /root/etc/tinux-root)" = "$uuid"
cp /tinux-check /run/install-check
for fs in run sys proc dev; do
    mount -n -o move "/$fs" "/root/$fs"
done
echo TINUX_DISK_HANDOFF
trap - 0
exec run-init /root /sbin/init </root/dev/console >/root/dev/console 2>&1
