#!/bin/sh
# QEMU only. Validate the real PAM and sudo path against a disposable login.
set -eu
exec </dev/ttyAMA0 >/dev/ttyAMA0 2>&1
grep -Fzxq linux,dummy-virt /sys/firmware/devicetree/base/compatible
test "$(hostname)" = Tinux
test "$(cat /etc/hostname)" = Tinux
test "$(stat -c %a /etc/hosts)" = 644
grep -Fxq '127.0.1.1 Tinux' /etc/hosts
getent -s files hosts Tinux | grep -Eq '^127\.0\.1\.1[[:space:]]'
echo TINUX_HOSTS_OK
test "$(stat -c %u:%a /run/usb)" = 0:700
test -x /run/usb
test "$(systemctl is-enabled tinux-usb.service)" = static
if systemctl is-active --quiet tinux-usb.service serial-getty@ttyGS0.service; then
    exit 1
fi
test ! -e /dev/ttyGS0
echo TINUX_USB_DEFAULT_OFF
test "$(passwd -S root | awk '{print $2}')" = L
test "$(passwd -S tester | awk '{print $2}')" = P
id -nG tester | grep -qw sudo
test "$(readlink -f "/dev/disk/by-uuid/$(cat /etc/tinux-root)")" = /dev/dm-0
test "$(cat /sys/block/dm-0/dm/name)" = tinux
test "$(ls /sys/block/dm-0/slaves | wc -l)" = 1
stty -echo
echo TINUX_SUDO_PROMPT
runuser -u tester -- sudo -k -S -p '' /usr/bin/true
stty echo
echo TINUX_SUDO_OK
