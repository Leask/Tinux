#!/bin/sh
# PID 1 for the disk kernel trial. No root mount or USB dependency.
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077

stop() {
    trap - 0
    echo "TINUX_REJECT $step"
    if [ ! -f /tinux-relay ]; then sleep 12; fi
    poweroff -f || echo o > /proc/sysrq-trigger
    while :; do sleep 1; done
}

step=setup
trap stop 0
mkdir -p /dev /sys /proc /run
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t tmpfs -o size=4m,nodev,nosuid,noexec tmpfs /run
if [ -e /proc/sys/kernel/modules_disabled ]; then
    echo 1 > /proc/sys/kernel/modules_disabled
fi
step=config
test ! -e /tinux-install
test ! -e /tinux-boot
test "$(cat /tinux-rescue)" = inventory
read -r expected index < /tinux-disk-config
gzip -dc /proc/config.gz > /run/config
actual=$(sha256sum /run/config)
test "${actual%% *}" = "$expected"
grep -Fxq CONFIG_BTRFS_FS=y /run/config
grep -Fxq CONFIG_SWAP=y /run/config
grep -qw noresume /proc/cmdline
step=ufs-lock
for retry in 1 2 3 4 5 6 7 8; do
    if /tinux-readonly lock /tinux-layout; then break; fi
    test "$retry" != 8
    sleep 1
done
sleep 1
step=ufs-check
/tinux-readonly check /tinux-layout

step=userdata
parent=
for dev in /sys/block/sd*/sd*; do
    if grep -Fxq PARTNAME=userdata "$dev/uevent"; then
        test -z "$parent"
        parent=${dev%/*}
        test "$(cat "$dev/partition")" = "$index"
        test "$(cat "$dev/ro")" = 1
    else
        test "$?" = 1
    fi
done
test -n "$parent"
test "$(cat "$parent/ro")" = 1
test "$(cat "$parent/queue/logical_block_size")" = 4096
disk=/dev/${parent##*/}
test -b "$disk"

step=gpt
count=0
while read -r lba blocks expected; do
    dd if="$disk" of=/run/fragment bs=4096 skip="$lba" count="$blocks" \
        2>/run/dd.log
    test "$(stat -c %s /run/fragment)" = "$((blocks * 4096))"
    actual=$(sha256sum /run/fragment)
    test "${actual%% *}" = "$expected"
    count=$((count + 1))
done < /tinux-gpt
test "$count" = 5
step=final
/tinux-readonly check /tinux-layout
echo
echo '    TINUX DISK CHECK OK'
echo '    GPT 5/5   READ ONLY'
echo '    Returning to menu'
if [ ! -f /tinux-relay ]; then sleep 12; fi
step=restart
reboot -f
while :; do sleep 1; done
