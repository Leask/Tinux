#!/bin/sh
# One local Wayland Shell trial. No persistent session or policy settings.
set -eu
umask 077
case "$#:${1:-}" in
    0:) unset CLUTTER_PAINT ;;
    1:full) export CLUTTER_PAINT=disable-clipped-redraws ;;
    *) echo 'Usage: /run/gui [full]' >&2; exit 2 ;;
esac
test -t 0 && test -t 1 || exit 1
test "$(id -u)" -ne 0
test "$(loginctl show-session "$XDG_SESSION_ID" -p Active --value)" = yes
test "$(loginctl show-session "$XDG_SESSION_ID" -p Remote --value)" = no
test "$(loginctl show-session "$XDG_SESSION_ID" -p Seat --value)" = seat0
case "$(tty)" in
    /dev/tty[1-9]*) ;;
    *) echo 'Use the local text console.'; exit 1 ;;
esac
test "$XDG_RUNTIME_DIR" = "/run/user/$(id -u)"
test -w "$XDG_RUNTIME_DIR"
test -z "${WAYLAND_DISPLAY:-}" && test -z "${DISPLAY:-}" || exit 1
# Both drivers can register a primary node. Probe order can change.
render=no
for path in /sys/class/drm/renderD*; do
    node=/dev/dri/${path##*/}
    if test -c "$node" && test -w "$node" &&
        test "$(basename "$(readlink "$path/device/driver")")" = panthor; then
        render=yes
    fi
done
test "$render" = yes || { echo 'No local Panthor access.'; exit 1; }
kms=no
for status in /sys/class/drm/card*-*/status; do
    test -r "$status" && grep -qx connected "$status" || continue
    name=${status%/status}
    connector=${name##*/}
    node=/dev/dri/${connector%%-*}
    if test -c "$node" && test -w "$node"; then kms=yes; fi
done
test "$kms" = yes || { echo 'No connected KMS device.'; exit 1; }
test "$(systemctl is-active tinux-gnome-awake.service)" = active || {
    echo 'Trial window closed.'
    exit 1
}
if pgrep -u "$(id -u)" -x gnome-shell >/dev/null; then
    echo 'A GNOME Shell is already running.'
    exit 1
fi
log=$(mktemp -d "$XDG_RUNTIME_DIR/tinux-demo.XXXXXXXX")
printf 'Wayland test. This console returns in 120 seconds.\n'
export XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=GNOME
export MESA_SHADER_CACHE_DISABLE=true
rc=0
# Let Shell shut down its own Xwayland before the private bus goes away.
dbus-run-session -- timeout --foreground --kill-after=8s 120s \
    /run/tinux-wayland/with-mesa gnome-shell --wayland \
    >"$log/desktop.log" 2>&1 || rc=$?
printf 'Wayland test ended (%s).\n' "$rc"
