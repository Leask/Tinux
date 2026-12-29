#!/bin/sh
# Read from /media only. All executables come from the verified RAM image.
set -eu
export LC_ALL=C
test "$(findmnt -n -M /media -t btrfs -O ro,nodev,nosuid,noexec \
    -o FSROOT)" = /
test "$(btrfs inspect-internal rootid /media)" = 5
cd /media

subvolume() {
    test ! -L "$1" && test -d "$1" &&
        test "$(stat -c %i "$1")" = 256 &&
        test "$(btrfs inspect-internal rootid "$1")" -gt 5
}

if ! subvolume @; then
    echo ROOT_MISSING
elif [ -L @/etc ] || [ ! -d @/etc ] || [ -L @/etc/tinux-root ] ||
    [ ! -f @/etc/tinux-root ] ||
    [ "$(stat -c %s @/etc/tinux-root)" != 37 ] ||
    [ "$(cat @/etc/tinux-root)" != "$1" ]; then
    echo ROOT_INCOMPLETE
elif [ -L @/home ] || [ ! -d @/home ] ||
    [ "$(btrfs inspect-internal rootid @/home)" != \
      "$(btrfs inspect-internal rootid @)" ]; then
    echo HOME_MISSING
elif ! subvolume @swap || [ -L @swap/swapfile ] ||
    [ ! -f @swap/swapfile ] ||
    [ "$(stat -c %a:%s @swap/swapfile)" != 600:8589934592 ]; then
    echo SWAP_MISSING
else
    echo LAYOUT_OK
fi
