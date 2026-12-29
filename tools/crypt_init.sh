#!/bin/sh
# Encrypted disk boot and the separate one-shot installation image.
set -eu
set +x
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 077
test "$$" = 1
step=setup
install=no
opened=no
enabled=no
mapping=/dev/mapper/tinux

shutdown() {
    trap - 0
    echo "TINUX_REJECT $step"
    set +e
    rm -f /run/tinux/disk-key
    umount /root 2>/dev/null
    if [ "$install" = yes ]; then
        for dir in dev sys proc run media; do
            umount "/source/$dir" 2>/dev/null
        done
        umount /source 2>/dev/null
        losetup -d /dev/loop0 2>/dev/null
    fi
    if [ "$opened" = yes ]; then cryptsetup close tinux; fi
    if [ "$enabled" = yes ]; then
        /tinux-window lock /tinux-layout || echo TINUX_RESEAL_FAILED
    fi
    if [ ! -f /tinux-virtual ]; then sleep 12; fi
    poweroff -f || echo o > /proc/sysrq-trigger
    while :; do sleep 1; done
}
trap shutdown 0
mkdir -p /proc /sys /dev /root /run
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
if [ -w /proc/sys/kernel/core_pattern ]; then
    echo /dev/null > /proc/sys/kernel/core_pattern
fi
mount -t sysfs sysfs /sys
mount -t tmpfs -o size=1536m,nodev,nosuid,mode=0755 tmpfs /run
mkdir -m 0700 /run/tinux
if [ -e /proc/sys/kernel/modules_disabled ]; then
    echo 1 > /proc/sys/kernel/modules_disabled
fi
step=config
gzip -dc /proc/config.gz > /run/tinux/config
actual=$(sha256sum /run/tinux/config)
test "${actual%% *}" = "$(cat /tinux-config)"
grep -qw noresume /proc/cmdline
test -e /proc/swaps
step=lock
for retry in 1 2 3 4 5 6 7 8; do
    if /tinux-window lock /tinux-layout; then break; fi
    test "$retry" != 8
    sleep 1
done
sleep 1
step=layout
/tinux-window check /tinux-layout
. /tinux-device
luks=$(cat /tinux-luks)
if [ "$kind" = board ]; then
    exec </dev/tty1 >/dev/tty1 2>&1
    /tinux-setup > /run/tinux/keys
    grep -Fxq MAP_OK /run/tinux/keys
else
    exec </dev/ttyAMA0 >/dev/ttyAMA0 2>&1
fi

if [ -f /tinux-permit ]; then
    install=yes
    step=install
    . /tinux-stage
    shutdown
fi
step=identity
test ! -e /tinux-stage
test ! -e /tinux-format
test ! -e /dev/vport0p1
grep -Eq '(^| )tinux\.stage=disk( |$)' /proc/cmdline
cryptsetup isLuks --type luks2 "$target"
test "$(cryptsetup luksUUID "$target")" = "$luks"

# The mapping is created only after a correct passphrase. No swap resume.
step=enable
enabled=yes
open_target
# Record the real mapping activation in /run/udev for systemd coldplug.
# Do not trigger a general scan of devices in the initramfs.
step=udev
/usr/lib/systemd/systemd-udevd --daemon --resolve-names=never
step=unlock
echo 'TINUX UNLOCK'
cryptsetup open --type luks2 --tries 3 "$target" tinux
opened=yes
step=udev
udevadm settle --timeout=15
udevadm control --exit --timeout=10
step=filesystem
test "$(blkid -s UUID -o value "$mapping")" = "$uuid"
mount -t btrfs -o ro,rescue=nologreplay,skip_balance,subvol=@ "$mapping" /root
test "$(cat /root/etc/tinux-root)" = "$uuid"
test -x /root/sbin/init
umount /root
step=mount
mount -t btrfs -o rw,noatime,nodiscard,subvol=@ "$mapping" /root
test "$(cat /root/etc/tinux-root)" = "$uuid"
# Stage the installed system's optional USB login in volatile storage.
# Only Debian systemd binds it. Failure must not block a local login.
stage_login() (
    umask 022
    units=/run/systemd/system
    mkdir -p "$units" &&
        cp /tinux-usb-login /run/usb &&
        cat /tinux-usb.service > "$units/tinux-usb.service"
)
stage_login || echo TINUX_USB_LOGIN_UNAVAILABLE
if [ -f /tinux-virtual ]; then cp /tinux-check /run/install-check; fi
for fs in run sys proc dev; do
    mount -n -o move "/$fs" "/root/$fs"
done
echo TINUX_DISK_HANDOFF
trap - 0
exec run-init /root /sbin/init </root/dev/console >/root/dev/console 2>&1
