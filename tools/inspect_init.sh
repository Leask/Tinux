#!/bin/sh
# PID 1 reads only a pinned encrypted root. No installed program runs.
set -eu
set +x
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 077
test "$$" = 1
step=setup
complete=no
locked=no
mapped=no
volume=no
proc=no
source=no
loop=no

stop() {
    trap - 0
    set +e
    clean=yes
    if [ "$volume" = yes ]; then umount /source/media || clean=no; fi
    if [ "$mapped" = yes ]; then cryptsetup close tinux_view || clean=no; fi
    if [ "$proc" = yes ]; then umount /source/proc || clean=no; fi
    if [ "$source" = yes ]; then umount /source || clean=no; fi
    if [ "$loop" = yes ]; then losetup -d /dev/loop0 || clean=no; fi
    if [ "$locked" = yes ]; then
        test ! -e /sys/block/dm-0 || clean=no
        /tinux-readonly check /tinux-layout || clean=no
    fi
    if [ "$clean" != yes ]; then
        echo TINUX_INSPECT_REJECT cleanup
    elif [ "$complete" = yes ]; then
        echo "TINUX_INSPECT $result"
    else
        echo "TINUX_INSPECT_REJECT $step"
    fi
    if [ ! -f /tinux-virtual ]; then sleep 15; fi
    poweroff -f || echo o > /proc/sysrq-trigger
    while :; do sleep 1; done
}

trap stop 0
mkdir -p /proc /sys /dev /run /source
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t tmpfs -o size=1536m,nosuid,nodev,mode=0700 tmpfs /run
mkdir /run/tinux
cd /run/tinux
if [ -e /proc/sys/kernel/modules_disabled ]; then
    echo 1 > /proc/sys/kernel/modules_disabled
fi
if [ -w /proc/sys/kernel/core_pattern ]; then
    echo /dev/null > /proc/sys/kernel/core_pattern
fi
step=config
for item in window stage permit format crypt install; do
    test ! -e "/tinux-$item"
done
grep -qw noresume /proc/cmdline
grep -qw 'tinux.inspect=1' /proc/cmdline
grep -Fxq inventory /tinux-rescue
gzip -dc /proc/config.gz > config
actual=$(sha256sum config)
test "${actual%% *}" = "$(cat /tinux-config)"
step=layout
for retry in 1 2 3 4 5 6 7 8; do
    if /tinux-readonly lock /tinux-layout; then break; fi
    test "$retry" != 8
    sleep 1
done
sleep 1
/tinux-readonly check /tinux-layout
locked=yes
. /tinux-device
if [ "$kind" = board ]; then
    exec </dev/tty1 >/dev/tty1 2>&1
    /tinux-setup > keys
    grep -Fxq MAP_OK keys
else
    exec </dev/ttyAMA0 >/dev/ttyAMA0 2>&1
fi
step=identity
cryptsetup isLuks --type luks2 "$target"
test "$(cryptsetup luksUUID "$target")" = "$(cat /tinux-luks)"
echo TINUX_INSPECT_READY

# Use the same pinned RAM payload as inventory. End USB before the prompt.
read -r wire_size root_size digest cfg wire_digest < /tinux-manifest
. /tinux-usb
if [ "$kind" = board ]; then
    usb_receive
else
    test "$(cat /sys/class/virtio-ports/vport0p1/name)" = tinux.stream
    protocol=TINUX1
    exec 4<>/dev/vport0p1
    receive_stream
fi
step=payload
test "$protocol" = TINUX1
gzip -dc root.gz > root.ext4
rm root.gz
test "$(stat -c %s root.ext4)" = "$root_size"
actual=$(sha256sum root.ext4)
test "${actual%% *}" = "$digest"
if [ "$kind" = board ]; then
    usb_finish
else
    finish_stream
    exec 4>&-
fi
/tinux-readonly check /tinux-layout
step=tools
# The initramfs losetup only supports basic attachment. This file is on
# tmpfs. Mount it read-only without journal recovery.
losetup /dev/loop0 root.ext4
loop=yes
mount -n -t ext4 -o ro,noload /dev/loop0 /source
source=yes
mount -n -t proc -o ro,nodev,nosuid,noexec proc /source/proc
proc=yes
test ! -L /source/media
test -d /source/media
step=unlock
echo 'TINUX READ ONLY'
cryptsetup open --type luks2 --readonly --disable-external-tokens \
    --tries 1 --timeout 90 "$target" tinux_view
mapped=yes
step=mapping
test "$(cat /sys/block/dm-0/dm/name)" = tinux_view
set -- /sys/block/dm-0/slaves/*
test "$#" = 1
test "${1##*/}" = "$node"
test "$(cat "$disk/ro")" = 1
test "$(cat "$disk/$node/ro")" = 1
test "$(cat /sys/block/dm-0/ro)" = 1
echo TINUX_INSPECT_MAPPING_RO
step=filesystem
test "$(blkid -p -s TYPE -o value /dev/dm-0)" = btrfs
test "$(blkid -p -s UUID -o value /dev/dm-0)" = "$uuid"
step=mount
opts=ro,nodev,nosuid,noexec,rescue=nologreplay,skip_balance,subvolid=5
mount -n -t btrfs -o "$opts" /dev/dm-0 /source/media
volume=yes
step=inspect
result=$(chroot /source /bin/sh -eu -s "$uuid" < /tinux-layout-check)
case "$result" in
    LAYOUT_OK|ROOT_MISSING|ROOT_INCOMPLETE|HOME_MISSING|SWAP_MISSING) ;;
    *) exit 1 ;;
esac
test "$(cat /sys/block/dm-0/ro)" = 1
complete=yes
exit 0
