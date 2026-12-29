#!/bin/sh
# Run once under Debian systemd in the disposable guest.
set -eu
test "$(uname -m)" = aarch64
test "$(cat /proc/1/comm)" = systemd
grep -qx 'VERSION_CODENAME=trixie' /etc/os-release
test "$(findmnt -n -o FSTYPE /run)" = tmpfs
test "$(findmnt -n -o FSTYPE /)" = tmpfs
test ! -e /run/tinux/root.ext4
if [ -e /proc/swaps ]; then
    test "$(wc -l < /proc/swaps)" -eq 1
else
    # Kernels built without swap do not expose the swaps table.
    grep -Fxq '# CONFIG_SWAP is not set' /run/tinux/config
fi
for device in /sys/class/block/*; do
    case "$(readlink -f "$device")" in
        /sys/devices/virtual/block/loop[0-9]*)
            test ! -e "$device/loop/backing_file"
            ;;
        *) exit 1 ;;
    esac
done
test ! -e /etc/tinux-session
echo volatile > /etc/tinux-session
test "$(cat /etc/tinux-session)" = volatile
echo 'TINUX_RAM_OK trixie aarch64 systemd tmpfs no-loop no-swap'
