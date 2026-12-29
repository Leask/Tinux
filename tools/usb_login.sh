#!/bin/sh
# The encrypted disk boot stages this helper in tmpfs after local unlock.
set -eu
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
unit=tinux-usb.service
getty=serial-getty@ttyGS0.service
owned=/run/tinux-usb/owned
base=/sys/kernel/config/usb_gadget
g=$base/tinux-login
udc=11201000.usb0

bind_acm() {
    # Never replace another function or start login on an existing port.
    test -d /sys/class/udc/"$udc"
    set -- /sys/class/udc/*
    test "$#" = 1
    test ! -e /dev/ttyGS0
    existing=$(ls -A "$base")
    test -z "$existing"
    mkdir "$g"
    cd "$g"
    touch "$owned"
    # Private development only. Shared pid.codes test ID, as in usb_target.
    echo 0x1209 > idVendor
    echo 0x0001 > idProduct
    mkdir strings/0x409 configs/c.1 functions/acm.login
    echo Tinux > strings/0x409/manufacturer
    echo 'Tinux Login' > strings/0x409/product
    test "$(cat functions/acm.login/port_num)" = 0
    test -c /dev/ttyGS0
    ln -s "$g/functions/acm.login" configs/c.1/acm.login
    echo "$udc" > UDC
}

unbind_acm() {
    # ExecStopPost runs after a partial start as well as a normal stop.
    test -f "$owned" || return 0
    cd "$g"
    case "$(cat UDC)" in
        "$udc") echo '' > UDC ;;
        '') ;;
        *) exit 1 ;;
    esac
    if test -L configs/c.1/acm.login; then unlink configs/c.1/acm.login; fi
    for dir in functions/acm.login configs/c.1 strings/0x409; do
        if test -d "$dir"; then rmdir "$dir"; fi
    done
    cd /
    rmdir "$g"
}

test "$(id -u)" = 0
test "$#" -le 1
case "${1:-on}" in
    off)
        if systemctl is-active --quiet "$unit"; then
            systemctl stop "$unit"
        fi
        ;;
    on)
        systemctl start "$unit"
        systemctl is-active --quiet "$unit"
        # Only queue the getty after the device exists. Otherwise systemd
        # can wait for a device that will never be registered.
        if ! timeout 15 systemctl start "$getty"; then
            systemctl stop "$unit"
            exit 1
        fi
        echo 'USB login enabled for this boot. Use a trusted cable.'
        ;;
    status)
        systemctl is-active "$unit"
        systemctl is-active "$getty"
        ;;
    bind)
        test "$RUNTIME_DIRECTORY" = /run/tinux-usb
        bind_acm
        ;;
    unbind)
        test "$RUNTIME_DIRECTORY" = /run/tinux-usb
        unbind_acm
        ;;
    *) echo 'Usage: sudo /run/usb [on|off|status]' >&2; exit 2 ;;
esac
