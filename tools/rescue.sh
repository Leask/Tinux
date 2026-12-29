#!/bin/sh
# Fixed diagnostics on a verified RAM root. No installed programs are run.
set -eu
umask 077
export LC_ALL=C
printf '\n'
trap 'echo TINUX_RESCUE_REJECT' 0
cd /run/tinux
test "$(uname -m)" = aarch64
test "$(cat /proc/1/comm)" = systemd
grep -qx VERSION_CODENAME=trixie /etc/os-release
test "$(findmnt -n -M / -o FSTYPE)" = tmpfs
test "$(findmnt -n -M /run -o FSTYPE)" = tmpfs
test ! -e root.ext4
test ! -e /run/udev/control
test ! -e /proc/swaps
test -x /usr/bin/btrfs
grep -Fxq CONFIG_BTRFS_FS=y config
grep -Fxq '# CONFIG_SWAP is not set' config

check_idle() {
    ./ufs sealed layout
    # Btrfs can report anonymous device numbers in mountinfo.
    if grep -q ' - btrfs ' /proc/self/mountinfo; then
        exit 1
    else
        test "$?" = 1
    fi
}

subvolume() {
    test ! -L "$1" && test -d "$1" &&
        test "$(stat -c %i "$1")" = 256 &&
        test "$(btrfs inspect-internal rootid "$1")" -gt 5
}

inspect() {
    # Match the ordinal from the verified GPT to a unique live PARTNAME.
    result=LAYOUT_MISMATCH
    node=
    for part in /sys/block/sd*/sd*; do
        if grep -Fxq PARTNAME=userdata "$part/uevent"; then
            test -z "$node" || return 0
            test "$(cat "$part/partition")" = "$policy" || return 0
            node=/dev/${part##*/}
        fi
    done
    test -n "$node" || return 0
    test -b "$node"
    test "$(blockdev --getro "$node")" = 1
    rc=0
    kind=$(blkid -p -o value -s TYPE "$node") || rc=$?
    if [ "$rc" = 2 ] || { [ "$rc" = 0 ] && [ "$kind" != btrfs ]; }; then
        result=NO_BTRFS_ID
        return
    fi
    result=UNREADABLE
    if [ "$rc" != 0 ]; then return; fi

    # Even a read-only mount can otherwise replay the Btrfs tree log.
    mkdir volume
    opts=ro,rescue=nologreplay,skip_balance,nodev,nosuid,noexec,subvolid=5
    if ! mount -n -i -t btrfs -o "$opts" "$node" volume; then return; fi
    trap 'umount volume || :; echo TINUX_RESCUE_REJECT' 0
    test "$(findmnt -n -M /run/tinux/volume -t btrfs \
        -O ro,nodev,nosuid,noexec -o FSROOT)" = /
    test "$(btrfs inspect-internal rootid volume)" = 5
    test "$(blockdev --getro "$node")" = 1
    if ! subvolume volume/@; then
        result=ROOT_MISSING
    elif ! subvolume volume/@swap; then
        result=SWAP_MISSING
    else
        result=LAYOUT_OK
    fi
    umount -n volume
    trap 'echo TINUX_RESCUE_REJECT' 0
}

check_idle
echo TINUX_RESCUE_RAM_READY
read -r policy < rescue
set -- /sys/block/sd*
if [ ! -e "$1" ]; then
    result=ABSENT
elif ! ./ufs check layout >inventory.log 2>&1; then
    result=LAYOUT_MISMATCH
elif [ "$policy" = inventory ]; then
    result=INVENTORY_OK
else
    inspect
fi

check_idle
test ! -e /proc/swaps
echo "TINUX_RESCUE_RESULT $result"
if grep -qw tinux.ufs=board /proc/cmdline; then
    printf '\n TINUX RESCUE RAM\n %s\n' "$result" > /dev/tty1
    gadget=/sys/kernel/config/usb_gadget/tinux
    test -z "$(cat "$gadget/UDC")"
    echo 'Tinux Status' > "$gadget/strings/0x409/product"
    exec 5<>/dev/ttyGS0
    stty raw -echo -ixon -ixoff <&5
    echo 11201000.usb0 > "$gadget/UDC"
    for tick in 1 2 3 4 5 6 7 8 9 10 11 12; do
        if [ "$(cat /sys/class/udc/11201000.usb0/state)" = configured ]; then
            printf 'TINUX4 %s\n' "$result" >&5
        fi
        sleep 1
    done
    echo '' > "$gadget/UDC"
fi
trap - 0
