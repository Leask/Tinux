#!/bin/sh
# Sourced by ram_init.sh. Both ends are inside the disposable guest.
# Refuse physical USB controllers, including when a dummy one also exists.
set -eu

acm_status() {
    message=$1
    printf '%s' "$message" >&4
    reply=$(timeout 5 head -c "${#message}" <&3)
    test "$reply" = "$message"
    printf '%s\n' "$reply" >&5
    echo "ACM_HOST $reply"
}

acm_receive() {
    step=usb
    set -- /sys/class/udc/*
    udc=/sys/class/udc/dummy_udc.0
    test "$#" = 1
    test "$1" = "$udc"
    test -d "$udc"
    mount -t configfs configfs /sys/kernel/config
    g=/sys/kernel/config/usb_gadget/tinux
    mkdir "$g"
    # Linux Foundation test IDs for the virtual bus only.
    echo 0x1d6b > "$g/idVendor"
    echo 0x0104 > "$g/idProduct"
    mkdir "$g/configs/c.1" "$g/functions/acm.test"
    test "$(cat "$g/functions/acm.test/port_num")" = 0
    ln -s "$g/functions/acm.test" "$g/configs/c.1/acm.test"
    echo dummy_udc.0 > "$g/UDC"
    for attempt in 1 2 3 4 5; do
        if [ -c /dev/ttyACM0 ] && [ -c /dev/ttyGS0 ]; then
            break
        fi
        sleep 1
    done
    test -c /dev/ttyACM0
    test -c /dev/ttyGS0
    test "$(cat "$udc/state")" = configured
    exec 3<>/dev/ttyACM0
    exec 4<>/dev/ttyGS0
    stty raw -echo -ixon -ixoff <&3
    stty raw -echo -ixon -ixoff <&4
    # Proxy the return path to the external test sender as well.
    exec 5<>"$port"
    acm_status "READY $wire_size"
    # Only the simulated PC reads the QEMU input. The target below
    # receives every byte from the gadget's serial port.
    timeout 90 head -c "$wire_size" <&5 > host.gz
    sent=$(stat -c %s host.gz)
    (
        timeout 100 head -c "$sent" host.gz >&3
        if [ "$sent" != "$wire_size" ]; then
            sleep 1
            echo disconnect > "$udc/soft_connect"
            echo 'ACM_HOST DISCONNECT'
        fi
    ) &
    writer=$!
    step=transport
    rc=0
    timeout 110 head -c "$wire_size" <&4 > root.gz || rc=$?
    wait "$writer"
    rm host.gz
    test "$rc" != 124
    if [ "$sent" = "$wire_size" ]; then
        test "$rc" = 0
    fi
}

acm_close() {
    acm_status "$1"
    exec 5>&-
    exec 4>&-
    exec 3>&-
    echo '' > "$g/UDC"
    test -z "$(cat "$g/UDC")"
    echo 'ACM_HOST UNBOUND'
}
