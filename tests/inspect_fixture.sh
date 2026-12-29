#!/bin/sh
# Test service for the disposable QEMU guest. Hold each fault for one boot.
set -eu
export LC_ALL=C
exec >/dev/ttyAMA0 2>&1
grep -Fzxq linux,dummy-virt /sys/firmware/devicetree/base/compatible
grep -qw tinux.ufs=pci /proc/cmdline
test "$(cat /sys/block/dm-0/dm/name)" = tinux
set -- /sys/block/dm-0/slaves/*
test "$#" = 1
test "$(cat "$1/partition")" = 75
test "$(cat "$1/size")" = 25165824
test "$(findmnt -n -M / -t btrfs -o FSROOT)" = /@
test "$(id -u tester)" = 1000
test "$(findmnt -n -M /swap -t btrfs -o FSROOT)" = /@swap
mount -t btrfs -o subvolid=5,nodiscard /dev/dm-0 /mnt
cd /mnt
case "$fault" in
    swap)
        if grep -q '^/swap/swapfile ' /proc/swaps; then
            swapoff /swap/swapfile
        fi
        mv -T @swap/swapfile @swap/held
        ;;
    home)
        mv -T @swap/held @swap/swapfile
        mv -T @/home @/held
        ln -s held @/home
        ;;
    marker)
        mv -T @/etc/tinux-root @/etc/held
        ;;
    root)
        test -L @/home
        unlink @/home
        mv -T @/held @/home
        mv -T @ @held
        ;;
    *) exit 1 ;;
esac
cd /
umount /mnt
sync
echo "TINUX_FIXTURE_OK $fault"
