#!/bin/sh
# Offline guest only. Exchange an already staged writable clone with @.
# An identical retry verifies the new layout without reversing it.
set -eu
export LC_ALL=C
test "$#" = 4
uuid=$1
old=$2
new=$3
swap=$4
test -n "$uuid"
test "$(wc -l < /proc/swaps)" -eq 1
test "$(findmnt -n -M /mnt -o FSTYPE)" = btrfs
test "$(findmnt -n -M /mnt -o UUID)" = "$uuid"
test "$(btrfs inspect-internal rootid /mnt)" = 5
test "$(findmnt -rn -t btrfs | wc -l)" -eq 1
cd /mnt
for id in "$old" "$new" "$swap"; do
    test "$id" -gt 5
done
test "$old" != "$new"
test "$old" != "$swap"
test "$new" != "$swap"
for name in @ @other @swap; do
    test ! -L "$name"
    test "$(stat -c %i "$name")" = 256
    test "$(btrfs property get "$name" ro)" = ro=false
done
root_id() {
    btrfs inspect-internal rootid "$1"
}
test "$(root_id @swap)" = "$swap"
before=$(root_id @)
other=$(root_id @other)
if [ "$before" = "$old" ] && [ "$other" = "$new" ]; then
    btrfs filesystem sync .
    mv --exchange --no-copy -T -- @ @other
    btrfs filesystem sync .
else
    test "$before" = "$new"
    test "$other" = "$old"
fi
test "$(root_id @)" = "$new"
test "$(root_id @other)" = "$old"
test "$(root_id @swap)" = "$swap"
