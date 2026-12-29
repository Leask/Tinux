#!/bin/sh
# Appended to the root proof only in the interactive lab receiver.
set -eu
test "$(cat /sys/class/tty/tty0/active)" = tty1
test -c /dev/tty1
test -c /dev/vcs1
printf '\n    TINUX DEBIAN 13 OK\n' > /dev/tty1
grep -aFq 'TINUX DEBIAN 13 OK' /dev/vcs1
echo 'TINUX_VT_OK tty1 readback'

guest=/run/tinux-guest
mkdir -m 0700 "$guest"
chown 65534:65534 "$guest"
chmod 0755 /usr/local/libexec
chmod 0555 /usr/local/libexec/tinux-guest
setup=/usr/local/libexec/tinux-setup
chmod 0700 "$setup"
"$setup" > /run/tinux-layout || echo SETUP_FAILED > /run/tinux-layout
chmod 0444 /run/tinux-layout
cat /run/tinux-layout

report() {
    # Rebind only the ACM function originally created by the receiver.
    # No input is read from this port, and no user-provided data is sent.
    gadget=/sys/kernel/config/usb_gadget/tinux
    test -d "$gadget/functions/acm.ram"
    test -z "$(cat "$gadget/UDC")"
    set -- /sys/class/udc/*
    test "$#" = 1
    case "$1" in
        /sys/class/udc/11201000.usb0|/sys/class/udc/dummy_udc.0) ;;
        *) return 1 ;;
    esac
    echo 'Tinux Status' > "$gadget/strings/0x409/product"
    exec 5<>/dev/ttyGS0
    stty raw -echo -ixon -ixoff <&5
    echo "$(basename "$1")" > "$gadget/UDC"
    while :; do
        if [ "$(cat "$1/state")" = configured ]; then
            printf 'TINUX2 DEBIAN_OK\n' >&5
            for status in FONT_16X32 FONT_DEFAULT MAP_OK MAP_INCOMPLETE; do
                if grep -Fxq "$status" /run/tinux-layout; then
                    printf 'TINUX2 %s\n' "$status" >&5
                fi
            done
            for status in LOCAL PROMPT; do
                if [ -d "$guest/$status" ]; then
                    printf 'TINUX2 %s\n' "$status" >&5
                fi
            done
            for name in T SHIFT ALT SYM LEFT; do
                for outcome in OK MISS ASK; do
                    if [ -d "$guest/$outcome"_"$name" ]; then
                        printf 'TINUX2 %s_%s\n' "$outcome" "$name" >&5
                        break
                    fi
                done
            done
            if [ -f /run/tinux-ended ]; then
                printf 'TINUX2 END\n' >&5
            fi
        fi
        sleep 1
    done
}

# Status failure or disconnection must not delay tty1 or shutdown.
report </dev/null &
reporter=$!
trap 'kill "$reporter" 2>/dev/null || :' 0
rc=0
# The kernel-command-line target stops at sysinit on this Debian image.
# systemd-run --wait needs the system bus socket before starting a unit.
timeout 12 systemctl start dbus.socket
systemd-run --quiet --wait --collect --service-type=exec \
    --unit=tinux-terminal --uid=65534 --gid=65534 \
    --working-directory="$guest" --setenv="HOME=$guest" \
    --setenv=TERM=linux --property=TTYPath=/dev/tty1 \
    --property=StandardInput=tty-force --property=StandardOutput=tty \
    --property=StandardError=tty --property=TTYReset=yes \
    --property=NoNewPrivileges=yes --property=CapabilityBoundingSet= \
    --property=TimeoutStartSec=5s --property=TimeoutStopSec=5s \
    --property=RuntimeMaxSec=570s --property=KillMode=control-group \
    /bin/bash --noprofile --norc /usr/local/libexec/tinux-guest || rc=$?
touch /run/tinux-ended
printf '\n    TINUX SESSION ENDED. POWERING OFF.\n' > /dev/tty1
echo "Terminal service returned $rc"
sleep 3
exit "$rc"
