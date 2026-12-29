#!/bin/sh
# Appended only to the wire receiver's post-handoff proof.
# A console buffer readback cannot prove a physical panel lit up.
set -eu
test -c /dev/tty1
test -c /dev/vcs1
test "$(cat /sys/class/tty/tty0/active)" = tty1
label='TINUX DEBIAN 13 OK'
{
    printf '\n\n    ========================\n'
    printf '       %s\n' "$label"
    printf '       ARM64   SYSTEMD\n'
    printf '       RAM     NO SWAP\n'
    printf '    ========================\n\n'
} > /dev/tty1
# vcs1 holds character cells for the whole terminal, without newlines.
grep -aFq "$label" /dev/vcs1
echo 'TINUX_VT_OK tty1 readback'

# No login, input echo, keystroke storage or USB return channel.
# Match one byte on the active virtual terminal after the Debian proof.
if grep -Eq '(^| )tinux\.keytest=1( |$)' /proc/cmdline; then
    exec 3<>/dev/tty1
    saved=$(stty -g <&3)
    trap 'stty "$saved" <&3' 0
    stty -echo -icanon min 1 time 0 <&3
    printf '\n    PRESS T ONCE    (30 s)\n\n' >&3
    echo 'Keyboard check ready'
    # A new process group can be suspended by SIGTTIN on this VT.
    if timeout --foreground 30 head -c 1 <&3 | LC_ALL=C grep -qx '[Tt]'; then
        result='KEYBOARD OK'
    else
        result='T NOT CONFIRMED'
    fi
    stty "$saved" <&3
    trap - 0
    # Logs can scroll a single line off the panel. Keep both verdicts
    # together and redraw them across the observation window.
    for seconds in 20 16 12 8 4; do
        {
            printf '\n\n    ================================\n'
            printf '       %s\n' "$label"
            printf '       %s\n' "$result"
            printf '       POWER OFF IN %s SECONDS\n' "$seconds"
            printf '    ================================\n\n'
        } >&3
        grep -aFq "$result" /dev/vcs1
        sleep 4
    done
    echo "Keyboard check result $result"
    exec 3>&-
else
    printf '    Test done. Powering off.\n\n' > /dev/tty1
    sleep 12
fi
