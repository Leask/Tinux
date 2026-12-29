#!/bin/sh
# Only the blank, serial-tagged virtio disk from rescue_qemu.py.
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
test "$$" = 1
test -f /scenario
trap 'poweroff -f' 0
mkdir -p /dev /proc /sys /root
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys
test "$(cat /sys/block/vda/ro)" = 1
test "$(cat /sys/block/vdb/serial)" = TINUX_FIXTURE
test "$(cat /sys/block/vdb/size)" = 524288
test ! -e /dev/sda
mount -t ext4 -o ro,noload /dev/vda /root
for fs in proc sys dev; do mount -o bind "/$fs" "/root/$fs"; done
mount -t tmpfs tmpfs /root/run
read -r scenario < /scenario
case "$scenario" in
    healthy|damaged|bad-super|root-missing|swap-missing) ;;
    *) exit 1 ;;
esac
chroot /root /bin/sh -es -- "$scenario" <<'SH'
mkfs.btrfs -q -K -d single /dev/vdb
mount -t btrfs /dev/vdb /mnt
case "$1" in
    root-missing) mkdir /mnt/@ ;;
    *) btrfs subvolume create /mnt/@ ;;
esac
case "$1" in
    swap-missing) ln -s @ /mnt/@swap ;;
    *) btrfs subvolume create /mnt/@swap ;;
esac
umount /mnt
SH
echo TINUX_FIXTURE_OK
