#!/bin/sh
# QEMU test fixture only. This file must never enter a board initrd.
set -eu

controller() {
    udc=/sys/class/udc/dummy_udc.0
    controller_name=dummy_udc.0
    test -d "$udc"
    test -c /dev/vport0p1
    test "$(cat /sys/class/virtio-ports/vport0p1/name)" = tinux.stream
    grep -Fxq 'CONFIG_USB_DUMMY_HCD=y' config
    vid=0x1d6b
    pid=0x0104
}

relay_start() {
    step=relay
    test -c /dev/ttyACM0
    exec 3<>/dev/ttyACM0
    stty raw -echo -ixon -ixoff <&3
    exec 5<>/dev/vport0p1
    (
        trap - 0
        timeout 10 head -c 13 <&5 >&3
        frame="TINUX1 READY $wire_size $wire_digest"
        timeout 10 head -c "$((${#frame} + 1))" <&3 >&5
        if [ -f /tinux-cut ]; then
            timeout 10 head -c 4096 <&5 >&3
            sleep 1
            echo disconnect > "$udc/soft_connect"
            echo 'RELAY_DISCONNECTED'
            exit 0
        fi
        timeout 110 head -c "$wire_size" <&5 >&3
        # Route the return line without fabricating a response.
        result=$(timeout 35 sh -c 'IFS= read -r line <&3; echo "$line"')
        printf '%s\n' "$result" >&5
        case "$result" in
            'TINUX1 VERIFIED '*|'TINUX1 REJECT') timeout 8 head -c 11 <&5 >&3 ;;
        esac
    ) &
    relay=$!
    exec 3>&-
    exec 5>&-
}
