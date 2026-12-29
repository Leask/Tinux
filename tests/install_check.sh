#!/bin/sh
# A transient systemd test, copied to tmpfs on each disk boot.
set -eu
export LC_ALL=C
exec >/dev/ttyAMA0 2>&1
test "$(cat /proc/1/comm)" = systemd
test "$(uname -m)" = aarch64
grep -qx VERSION_CODENAME=trixie /etc/os-release
test ! -e /dev/vport0p1
uuid=$(cat /etc/tinux-root)
test "$(findmnt -n -M / -t btrfs -O rw -o FSROOT)" = /@
test "$(findmnt -n -M / -o UUID)" = "$uuid"
test "$(btrfs inspect-internal rootid /)" = \
    "$(btrfs inspect-internal rootid /home)"
i=0
until systemctl -q is-active swap-swapfile.swap; do
    i=$((i + 1))
    test "$i" -lt 100
    sleep 0.1
done
test "$(findmnt -n -M /swap -o FSROOT)" = /@swap
test "$(findmnt -n -M /swap -o UUID)" = "$uuid"
test "$(swapon --noheadings --raw --show=NAME)" = /swap/swapfile
test "$(stat -c %a:%s /swap/swapfile)" = 600:8589934592
test "$(swapon --noheadings --raw --bytes --show=SIZE)" = 8589930496
test "$(findmnt -rn -t btrfs -o TARGET | sort)" = "$(printf '/\n/swap')"
for node in /sys/block/sd*/sd*; do
    if [ "$(cat "$node/partition")" = 75 ]; then
        test "$(cat "$node/ro")" = 0
        disk=/dev/${node##*/}
    else
        test "$(cat "$node/ro")" = 1
    fi
done

case "$1" in
    check)
        if [ -e /home/install-check ]; then set -- second; else set -- first; fi
        ;;
    detach) ;;
    *) exit 1 ;;
esac
case "$1" in
    first)
        test ! -e /home/install-check
        cat /etc/machine-id > /home/install-check
        test -s /home/install-check
        ;;
    second)
        cmp /home/install-check /etc/machine-id
        ;;
    detach)
        cmp /home/install-check /etc/machine-id
        # Simulate loss of the root name on the disposable disk only.
        grep -Fzxq linux,dummy-virt /sys/firmware/devicetree/base/compatible
        test "$(blockdev --getsize64 "$disk")" = 12884901888
        mount -t btrfs -o subvolid=5,nodiscard "$disk" /mnt
        test ! -e /mnt/@saved
        mv -T /mnt/@ /mnt/@saved
        umount /mnt
        ;;
    *) exit 1 ;;
esac
sync
echo "TINUX_DISK_OK $1"
