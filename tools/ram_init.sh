#!/bin/sh
# Debian initramfs PID 1. No fallback to a block root.
set -eu
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077

stop() {
    trap - 0
    echo "TINUX_REJECT $step"
    if [ -f /tinux-usb ] && [ ! -f /tinux-relay ]; then
        # Leave a failed handset boot visible before poweroff.
        sleep 8
    fi
    poweroff -f || echo o > /proc/sysrq-trigger
    while :; do sleep 1; done
}

step=setup
trap stop 0
mkdir -p /dev /sys /proc /root /run
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t tmpfs -o size=1536m,nodev,nosuid,mode=0755 tmpfs /run
mkdir -m 0700 /run/tinux
read -r wire_size root_size digest cfg wire_digest < /tinux-manifest
if [ "$cfg" = - ]; then
    # The stock Debian cloud kernel needs these two initrd modules.
    modprobe loop
    modprobe virtio_blk
else
    # The Titan 2 build carries its own config and all early drivers.
    # Never try a cloud kernel module with this kernel.
    step=config
    if [ -e /proc/sys/kernel/modules_disabled ]; then
        echo 1 > /proc/sys/kernel/modules_disabled
    fi
    gzip -dc /proc/config.gz > /run/tinux/config
    actual=$(sha256sum /run/tinux/config)
    if [ "${actual%% *}" != "$cfg" ]; then
        echo "Kernel config digest mismatch"
        stop
    fi
    grep -Fxq '# CONFIG_SCSI_UFSHCD is not set' /run/tinux/config
    if grep -E '^CONFIG_(SCSI_UFS.*|PHY_MTK_UFS|MTD|SWAP)=[ym]$' \
            /run/tinux/config; then
        stop
    else
        test "$?" = 1
    fi
    echo TINUX_CONFIG_OK
fi

# Permit only unused virtual loop nodes. In particular, never read a
# fallback virtio disk, even if it is offered as a read-only device.
check_disks() {
    step=storage
    test -d /sys/class/block
    test -b /dev/loop0
    for device in /sys/class/block/*; do
        case "$(readlink -f "$device")" in
            /sys/devices/virtual/block/loop[0-9]*)
                test ! -e "$device/loop/backing_file"
                ;;
            *)
                echo "Unexpected block node ${device##*/}"
                stop
                ;;
        esac
    done
}

check_disks
if [ -f /tinux-local ]; then
    # Separate cold-start probe. Stop here even if a cable is connected.
    step=local
    test "$cfg" != -
    test "$wire_size" = 0
    test ! -e /tinux-acm
    test ! -e /tinux-usb
    test ! -e /dev/vport0p1
    test -c /dev/tty1
    test -c /dev/vcs1
    for phase in 1 2; do
        test "$(cat /sys/class/tty/tty0/active)" = tty1
        label="TINUX INITRAMFS $phase/2"
        printf '\n\n    %s\n    LOCAL TEST    NO USB\n\n' "$label" > /dev/tty1
        grep -aFq "$label" /dev/vcs1
        echo "TINUX_LOCAL_VT_$phase"
        sleep 3
    done
    check_disks
    trap - 0
    poweroff -f || echo o > /proc/sysrq-trigger
    while :; do sleep 1; done
fi

step=transport
cd /run/tinux
echo TINUX_RECEIVING
if [ -f /tinux-usb ]; then
    test "$cfg" != -
    test -n "$wire_digest"
    . /tinux-usb
    usb_receive
else
    port=/dev/vport0p1
    test -c "$port"
    test "$(cat /sys/class/virtio-ports/vport0p1/name)" = tinux.stream
    if [ -f /tinux-acm ]; then
        test "$cfg" != -
        . /tinux-acm
        acm_receive
    else
        timeout 90 head -c "$wire_size" "$port" > root.gz
    fi
fi
if [ "$(stat -c %s root.gz)" != "$wire_size" ]; then
    echo 'Stream length mismatch'
    stop
fi
echo TINUX_RECEIVED

step=decompress
gzip -dc root.gz > root.ext4
rm root.gz
test "$(stat -c %s root.ext4)" = "$root_size"
step=digest
actual=$(sha256sum root.ext4)
if [ "${actual%% *}" != "$digest" ]; then
    if [ -f /tinux-acm ]; then acm_close REJECT; fi
    echo 'Root digest mismatch'
    stop
fi
echo TINUX_HASH_OK
if [ -f /tinux-acm ]; then acm_close VERIFIED; fi
if [ -f /tinux-usb ]; then usb_finish; fi
cd /
check_disks
step=mount
losetup /dev/loop0 /run/tinux/root.ext4
mkdir /source
mount -t ext4 -o ro,noload /dev/loop0 /source
mount -t tmpfs -o size=1024m,mode=0755 tmpfs /root
cp -a --preserve=xattr /source/. /root
umount /source
losetup -d /dev/loop0
rm /run/tinux/root.ext4
check_disks
echo TINUX_DETACHED
step=root
test -x /root/sbin/init
cat /tinux-proof > /run/tinux/proof
if [ -f /tinux-console ]; then
    step=console
    test -f /tinux-usb
    grep -Eq '(^| )tinux\.console=1( |$)' /proc/cmdline
    mkdir -p /root/usr/local/libexec
    cp /tinux-console /root/usr/local/libexec/tinux-setup
    cp /tinux-guest /root/usr/local/libexec/tinux-guest
fi
step=handoff
for fs in run sys proc dev; do
    mount -n -o move "/$fs" "/root/$fs"
done
echo TINUX_HANDOFF
exec run-init /root /sbin/init </root/dev/console >/root/dev/console 2>&1
