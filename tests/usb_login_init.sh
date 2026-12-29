#!/bin/sh
set -eu
test "$$" = 1
trap 'echo SESSION_FAILED; poweroff -f' 0
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
mkdir -p /sys /proc /dev /root /run
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys
grep -Fzxq linux,dummy-virt /sys/firmware/devicetree/base/compatible
set -- /sys/class/udc/*
test "$#" = 1
test "$1" = /sys/class/udc/dummy_udc.0
test -e /dev/vda
mount -t tmpfs tmpfs /run
mount -t ext4 /dev/vda /root
: > /root/etc/tinux-root
. /stage-login
cat /terminal-test > /run/terminal-test
cat >/root/etc/systemd/system/tinux-check.service <<'UNIT'
[Unit]
After=systemd-user-sessions.service
SuccessAction=poweroff
FailureAction=poweroff
[Service]
Type=simple
TimeoutStartSec=60
ExecStart=/bin/sh /run/terminal-test
UNIT
for d in sys dev proc run; do mount -o move "/$d" "/root/$d"; done
trap - 0
exec run-init /root /sbin/init </root/dev/console >/root/dev/console 2>&1
