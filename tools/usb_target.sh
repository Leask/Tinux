#!/bin/sh
# Sourced by PID 1. No networking, console, shell or mass-storage function.
set -eu

controller() {
    # Private bench testing only. Shared pid.codes test ID, never ship it.
    # https://pid.codes/1209/0001/
    vid=0x1209
    pid=0x0001
    dt=/sys/firmware/devicetree/base
    soc=$dt/soc@0
    usb=$soc/usb0@11201000
    grep -Fzxq 'unihertz,titan2' "$dt/compatible"
    grep -Fzxq 'mediatek,mt6878' "$dt/compatible"
    grep -Fxq '# CONFIG_USB_DUMMY_HCD is not set' config
    grep -Fxq '# CONFIG_USB_ACM is not set' config
    grep -Fxq 'CONFIG_USB_MTU3=y' config
    storage_status=disabled
    if [ -f /tinux-ufs ]; then storage_status=okay; fi
    grep -Fzxq "$storage_status" "$soc/ufshci@112b0000/status"
    grep -Fzxq "$storage_status" "$soc/ufsphy@112a0000/status"
    grep -Fzxq 'mediatek,mtu3' "$usb/compatible"
    grep -Fzxq 'peripheral' "$usb/dr_mode"
    grep -Fzxq 'high-speed' "$usb/maximum-speed"
    grep -Fzxq 'okay' "$usb/status"
    udc=/sys/class/udc/11201000.usb0
    for attempt in 1 2 3 4 5; do
        if [ -d "$udc" ]; then break; fi
        sleep 1
    done
    test -d "$udc"
    test "$(readlink -f "$udc/device/of_node")" = "$usb"
    test "$(readlink -f "$udc/device/driver")" = /sys/bus/platform/drivers/mtu3
}

usb_message() {
    timeout 5 sh -c 'printf "%s\n" "$1" >&4' sh "$1"
}

usb_expect() {
    # Command substitution strips newlines. Compare the exact frame bytes.
    printf '%s\n' "$1" > wanted
    timeout "$2" head -c "$(stat -c %s wanted)" <&4 > received
    actual=$(sha256sum received)
    expected=$(sha256sum wanted)
    test "${actual%% *}" = "${expected%% *}"
}

usb_receive() {
    step=board
    controller
    set -- /sys/class/udc/*
    test "$#" = 1
    test "$1" = "$udc"
    step=gadget
    mount -t configfs configfs /sys/kernel/config
    gadget=/sys/kernel/config/usb_gadget/tinux
    mkdir "$gadget"
    echo "$vid" > "$gadget/idVendor"
    echo "$pid" > "$gadget/idProduct"
    mkdir "$gadget/strings/0x409"
    product='Tinux RAM'
    protocol=TINUX1
    if [ "${install:-no}" = yes ] && [ -f /tinux-permit ]; then
        product='Tinux Install'
        protocol=TINUX5
    fi
    echo "$product" > "$gadget/strings/0x409/product"
    echo 'Tinux' > "$gadget/strings/0x409/manufacturer"
    mkdir "$gadget/configs/c.1" "$gadget/functions/acm.ram"
    test "$(cat "$gadget/functions/acm.ram/port_num")" = 0
    ln -s "$gadget/functions/acm.ram" "$gadget/configs/c.1/acm.ram"
    # Open the allocated gadget terminal in raw mode before enumeration.
    test -c /dev/ttyGS0
    exec 4<>/dev/ttyGS0
    stty raw -echo -ixon -ixoff <&4
    echo "TINUX_USB_BIND"
    echo "$controller_name" > "$gadget/UDC"
    step=enumeration
    echo 'Waiting for USB on the Mac'
    for attempt in 1 2 3 4 5 6 7 8 9 10; do
        if [ "$(cat "$udc/state")" = configured ]; then break; fi
        sleep 2
    done
    test "$(cat "$udc/state")" = configured
    if [ -f /tinux-relay ]; then relay_start; fi
    receive_stream
}

receive_stream() {
    step=hello
    echo TINUX_USB_WAIT
    usb_expect "$protocol HELLO" 60
    usb_message "$protocol READY $wire_size $wire_digest"
    step=transport
    echo 'Receiving Debian 13 into RAM'
    rc=0
    timeout 120 head -c "$wire_size" <&4 > root.gz || rc=$?
    test "$rc" != 124
    if [ "$(stat -c %s root.gz)" != "$wire_size" ]; then
        echo 'Stream length mismatch'
        stop
    fi
    test "$rc" = 0
    step=wire
    actual=$(sha256sum root.gz)
    if [ "${actual%% *}" != "$wire_digest" ]; then
        echo 'Wire digest mismatch'
        usb_message "$protocol REJECT"
        usb_expect "$protocol ACK" 5
        stop
    fi
    echo TINUX_USB_WIRE_OK
}

usb_finish() {
    finish_stream
    if [ -f /tinux-relay ]; then wait "$relay"; fi
    exec 4>&-
    echo '' > "$gadget/UDC"
    state=$(cat "$gadget/UDC")
    test -z "$state"
    echo TINUX_USB_UNBOUND
}

finish_stream() {
    step=ack
    if [ "$protocol" = TINUX5 ]; then
        step=permit
        nonce=$(cat /proc/sys/kernel/random/uuid)
        test "${#nonce}" = 36
        usb_message "TINUX5 VERIFIED $digest $nonce"
        usb_expect "TINUX5 ERASE $nonce" 10
        timeout 5 head -c 64 <&4 > token
        test "$(stat -c %s token)" = 64
        actual=$(sha256sum token)
        rm token
        test "${actual%% *}" = "$(cat /tinux-permit)"
        echo TINUX_PERMIT_OK
    else
        usb_message "TINUX1 VERIFIED $digest"
        usb_expect 'TINUX1 ACK' 10
    fi
}

controller_name=11201000.usb0
if [ -f /tinux-relay ]; then . /tinux-relay; fi
