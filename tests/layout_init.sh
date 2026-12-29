#!/bin/sh
# Early maintenance guest. Only the synthetic layout disk can be writable.
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
test "$$" = 1
test -f /phase
trap 'poweroff -f' 0
mkdir -p /dev /proc /sys /root
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys
test "$(cat /sys/block/vda/serial)" = TINUX_BASE
test "$(cat /sys/block/vda/ro)" = 1
test "$(cat /sys/block/vdb/serial)" = TINUX_LAYOUT
test "$(cat /sys/block/vdb/ro)" = 0
test ! -e /sys/block/vdc
mount -t ext4 -o ro,noload /dev/vda /root
mount -t devtmpfs devtmpfs /root/dev
mount -t proc proc /root/proc
mount -t sysfs sysfs /root/sys
mount -t tmpfs tmpfs /root/run
for script in maintain provision exchange check; do
    cat "/$script" > "/root/run/$script"
done
phase=$(cat /phase)
chroot /root /bin/sh /run/maintain "$phase"
echo "TINUX_LAYOUT_OK $phase"
