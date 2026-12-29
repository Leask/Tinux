#!/bin/sh
# Run inside the offline test guest, never on a host or phone.
set -eu
export LC_ALL=C
umask 077
test "$(cat /sys/block/vdb/serial)" = TINUX_LAYOUT
test "$(cat /sys/block/vdb/size)" = 25165824
test "$(cat /sys/block/vdb/ro)" = 0
test "$(cat /sys/block/vda/serial)" = TINUX_BASE
test "$(cat /sys/block/vda/ro)" = 1
test ! -e /sys/block/vdc
test "$(wc -l < /proc/swaps)" -eq 1
test "$(getconf PAGESIZE)" = 4096
phase=$1

# Only a new raw image created by the harness can enter this branch.
if [ "$phase" = prepare ]; then
    rc=0
    blkid -p /dev/vdb >/dev/null || rc=$?
    test "$rc" = 2
    mkfs.btrfs -q -d single -L TINUX_LAYOUT /dev/vdb
fi
test "$(blkid -s LABEL -o value /dev/vdb)" = TINUX_LAYOUT
mount -t btrfs -o subvolid=5 /dev/vdb /mnt
cd /mnt
uuid=$(blkid -s UUID -o value /dev/vdb)
test -n "$uuid"
test "$(btrfs inspect-internal rootid .)" = 5

root_id() {
    test ! -L "$1" || return 1
    test "$(stat -c %i "$1")" = 256 || return 1
    btrfs inspect-internal rootid "$1"
}

case "$phase" in
    prepare)
        mount -t ext4 -o ro,noload /dev/vda /media
        sh /run/provision
        umount /media
        install -m 0700 /run/check @/opt/layout-check
        printf '%s\n' "$uuid" > fsid
        root_id @ > original
        root_id @swap > swap-id
        cp fsid @/etc/layout-uuid
        cp original @/etc/layout-root
        cp swap-id @/etc/layout-swap
        stat -c %i:%s @swap/swapfile > swap-file
        ;;
    checkpoint)
        test "$(cat fsid)" = "$uuid"
        test "$(root_id @)" = "$(cat original)"
        grep -qx good @/etc/layout-version
        grep -qx good @/home/layout-version
        mkdir snapshots
        btrfs subvolume snapshot -r @ snapshots/good
        printf 'changed\n' > @/etc/layout-version
        printf 'changed\n' > @/home/layout-version
        mv -T @swap/swapfile @swap/held
        ;;
    hide)
        test "$(cat fsid)" = "$uuid"
        test "$(root_id @swap)" = "$(cat swap-id)"
        mv -T @swap/held @swap/swapfile
        mv -T @swap hidden
        # A valid decoy must never activate under a failed mount.
        btrfs filesystem mkswapfile --size 16M @/swap/swapfile
        ;;
    stage)
        test "$(cat fsid)" = "$uuid"
        test "$(root_id hidden)" = "$(cat swap-id)"
        mv -T @/swap/swapfile decoy
        mv -T hidden @swap
        test "$(btrfs property get snapshots/good ro)" = ro=true
        btrfs subvolume snapshot snapshots/good @other
        root_id @other > candidate
        ;;
    exchange|retry|retire)
        test "$(cat fsid)" = "$uuid"
        test "$(root_id @swap)" = "$(cat swap-id)"
        test "$(stat -c %i:%s @swap/swapfile)" = "$(cat swap-file)"
        test "$(btrfs property get snapshots/good ro)" = ro=true
        old=$(cat original)
        new=$(cat candidate)
        test "$new" != "$old"
        test "$old" -gt 5
        test "$new" -gt 5
        if [ "$phase" = exchange ]; then
            # A stale request must leave both root names intact.
            if sh /run/exchange "$uuid" "$old" "$((new + 1))" "$(cat swap-id)"
            then
                exit 1
            fi
            test "$(root_id @)" = "$old"
            test "$(root_id @other)" = "$new"
        fi
        if [ "$phase" != retire ]; then
            sh /run/exchange "$uuid" "$old" "$new" "$(cat swap-id)"
        fi
        test "$(root_id @)" = "$new"
        test "$(root_id @other)" = "$old"
        for path in etc home; do
            grep -qx good "@/$path/layout-version"
            grep -qx changed "@other/$path/layout-version"
        done
        if [ "$phase" = retire ]; then
            # Synthetic data only. The host also checks the restored boot.
            test "$(cat @/etc/layout-verified)" = "$new"
            btrfs subvolume delete --commit-after @other
            test ! -e @other
        fi
        ;;
    *) exit 1 ;;
esac
btrfs filesystem sync .
cd /
umount /mnt
