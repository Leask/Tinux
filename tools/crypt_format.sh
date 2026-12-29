#!/bin/sh
# The chroot sees only the newly opened LUKS mapping.
set -eu
umask 077
export LC_ALL=C
test "$#" = 3
name=$3
printf '%s\n' "$name" | grep -Eq '^[a-z][a-z0-9_-]{0,30}$'
target=$1
uuid=$2
grep -Eq '(^| )tinux\.stage=install( |$)' /proc/cmdline
test "$(wc -l < /proc/swaps)" -eq 1
test "$(findmnt -n -M /media -t ext4 -O ro -o FSTYPE)" = ext4
test "$(find /dev -type b)" = "$target"
test "$(cat /sys/class/block/dm-0/dm/name)" = tinux
test "$target" = /dev/dm-0
test "$(blockdev --getro "$target")" = 0
test "$(blockdev --getsize64 "$target")" -gt 10737418240
mkfs.btrfs -q -K -d single -U "$uuid" -L TINUX "$target"
test "$(blkid -p -s UUID -o value "$target")" = "$uuid"
mount -n -t btrfs -o nodiscard,subvolid=5 "$target" /mnt
cleanup() {
    umount -n /mnt/@/dev 2>/dev/null || :
    umount -n /mnt/@/proc 2>/dev/null || :
    umount -n /mnt
}
trap cleanup 0
sh /run/provision
test -x /mnt/@/sbin/init
test -d /mnt/@/home
test -f /mnt/@swap/swapfile
test -x /mnt/@/usr/bin/sudo
test -x /mnt/@/usr/bin/passwd
test ! -s /mnt/@/etc/machine-id
test "$(cat /mnt/@/etc/hostname)" = tinux
if ! grep -Eq '^[^#]+[[:space:]]tinux([[:space:]]|$)' /mnt/@/etc/hosts; then
    printf '\n127.0.1.1 tinux\n' >> /mnt/@/etc/hosts
fi
chmod 0644 /mnt/@/etc/hosts
grep -q '^root:[!*]' /mnt/@/etc/shadow
# Feed the new account via a private pipe. No credentials in argv or on
# the installation media. PAM selects the normal Debian password hash.
mount -n -t proc proc /mnt/@/proc
mount -n -t tmpfs tmpfs /mnt/@/dev
mknod /mnt/@/dev/null c 1 3
mknod /mnt/@/dev/urandom c 1 9
chroot /mnt/@ useradd -m -U -s /bin/bash -G sudo "$name"
chroot /mnt/@ chpasswd <&3
exec 3<&-
test "$(chroot /mnt/@ passwd -S root | awk '{print $2}')" = L
test "$(chroot /mnt/@ passwd -S "$name" | awk '{print $2}')" = P
chroot /mnt/@ id -nG "$name" | grep -qw sudo
chroot /mnt/@ visudo -c
umount -n /mnt/@/dev
umount -n /mnt/@/proc
echo TINUX_USER_READY
# Set the completion marker only after the root and account are durable.
sync
printf '%s\n' "$uuid" > /mnt/@/etc/tinux-root
sync
umount -n /mnt
trap - 0
echo TINUX_PROVISIONED
