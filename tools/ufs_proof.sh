#!/bin/sh
# Executed only in Debian on the disposable RAM root.
set -eu
printf '\n'
trap 'echo TINUX_UFS_DEBIAN_REJECT; sleep 6' 0
test "$(uname -m)" = aarch64
test "$(cat /proc/1/comm)" = systemd
grep -qx 'VERSION_CODENAME=trixie' /etc/os-release
test "$(findmnt -n -o FSTYPE /)" = tmpfs
test "$(findmnt -n -o FSTYPE /run)" = tmpfs
test ! -e /run/tinux/root.ext4
test ! -e /run/udev/control
/run/tinux/ufs check /run/tinux/layout
echo TINUX_UFS_DEBIAN_OK

status() {
    gadget=/sys/kernel/config/usb_gadget/tinux
    test -d "$gadget/functions/acm.ram"
    test -z "$(cat "$gadget/UDC")"
    echo 'Tinux Status' > "$gadget/strings/0x409/product"
    exec 5<>/dev/ttyGS0
    stty raw -echo -ixon -ixoff <&5
    echo 11201000.usb0 > "$gadget/UDC"
    for tick in 1 2 3 4 5 6 7 8 9 10 11 12; do
        if [ "$(cat /sys/class/udc/11201000.usb0/state)" = configured ]; then
            if [ -f /run/tinux/verified ]; then
                printf 'TINUX3 FINAL_77_OK\n' >&5
            else
                printf 'TINUX3 DEBIAN_77_OK\n' >&5
            fi
        fi
        sleep 1
    done
}

if grep -qw 'tinux.ufs=board' /proc/cmdline; then
    printf '\n    TINUX DEBIAN 13 OK\n    UFS 77 READ ONLY\n' > /dev/tty1
    grep -aFq 'UFS 77 READ ONLY' /dev/vcs1
    status &
    reporter=$!
    sleep 7
fi
/run/tinux/ufs check /run/tinux/layout
echo TINUX_UFS_FINAL_OK
if [ -n "${reporter:-}" ]; then
    : > /run/tinux/verified
    printf '\n    UFS FINAL CHECK OK\n' > /dev/tty1
    sleep 6
    kill "$reporter" 2>/dev/null || :
    echo '' > /sys/kernel/config/usb_gadget/tinux/UDC
fi
trap - 0
