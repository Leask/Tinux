#!/bin/sh
# Invoked in the read-only Debian chroot on a fresh QEMU fixture.
set -eu
umask 077
export LC_ALL=C
test "$$" != 1
test "$#" = 2
target=$1
uuid=$2
test -f /run/provision
test ! -e /proc/swaps
grep -Fzxq linux,dummy-virt /sys/firmware/devicetree/base/compatible
grep -Eq '(^| )tinux\.lab=install( |$)' /proc/cmdline
test "$(findmnt -n -M /media -t ext4 -O ro -o FSTYPE)" = ext4
test "$(find /dev -type b)" = "$target"
test "$(blockdev --getsize64 "$target")" = 12884901888
test "$(blockdev --getro "$target")" = 0
rc=0
blkid -p "$target" >/dev/null || rc=$?
test "$rc" = 2

# Consume the test ticket before mkfs. Never retry an interrupted format.
dd if=/dev/zero of="$target" bs=4096 count=1 conv=fsync status=none
mkfs.btrfs -q -K -d single -U "$uuid" -L TINUX "$target"
test "$(blkid -p -s UUID -o value "$target")" = "$uuid"
mount -n -t btrfs -o nodiscard,subvolid=5 "$target" /mnt
trap 'umount -n /mnt' 0
sh /run/provision
test -x /mnt/@/sbin/init
test -d /mnt/@/home
test -f /mnt/@swap/swapfile
printf '%s\n' "$uuid" > /mnt/@/etc/tinux-root
sync
umount -n /mnt
trap - 0
echo TINUX_PROVISIONED
