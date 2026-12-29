#!/bin/sh
# The USB receiver has already checked the payload, ACK and disk locks.
set -eu
test "$$" = 1
test -f /tinux-relay
test ! -e /proc/swaps
step=layout
. /tinux-userdata
step=ticket
check_bytes "$target" 0 1 "$ticket"
step=enable
window=/tinux-ufs
open_target
step=source
losetup /dev/loop0 /run/tinux/root.ext4
mkdir /source
mount -t ext4 -o ro,noload /dev/loop0 /source
mount -o bind /source /source/media
mount -t tmpfs tmpfs /source/run
mount -t proc proc /source/proc
mount -t sysfs -o ro sysfs /source/sys

# The trusted installer sees only one block node in its private /dev.
mount -t tmpfs tmpfs /source/dev
mknod /source/dev/null c 1 3
mknod /source/dev/zero c 1 5
mknod /source/dev/urandom c 1 9
devno=$(cat "/sys/class/block/$node/dev")
mknod "/source$target" b "${devno%:*}" "${devno#*:}"
cp /tinux-provision /source/run/provision
cp /tinux-format /source/run/format
step=provision
rc=0
chroot /source /bin/sh /run/format "$target" "$uuid" || rc=$?
step=reseal
for dir in dev sys proc run media; do umount "/source/$dir"; done
umount /source
losetup -d /dev/loop0
/tinux-ufs lock /tinux-layout
/tinux-ufs check /tinux-layout
echo TINUX_RESEALED
if [ "$rc" != 0 ]; then
    step=provision
    stop
fi
echo TINUX_INSTALL_OK
trap - 0
poweroff -f || echo o > /proc/sysrq-trigger
while :; do sleep 1; done
