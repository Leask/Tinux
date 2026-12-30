#!/bin/sh
# Synthetic modem filesystem, RPC and speech tests in an offline ARM64 guest.
set -eu
test "$#" = 1
test "$(id -u)" != 0
test "$(dpkg --print-architecture)" = arm64
test "$(ls /sys/class/net)" = lo
test ! -e /dev/ccci_fs
test ! -e /dev/ccci_rpc
export LC_ALL=C
umask 077
archive=$(realpath "$1")
pin=71a8011a8f9d383570b448bb44b3a2873a66f17d97c527259adae653cb333d14
printf '%s  %s\n' "$pin" "$archive" | sha256sum -c -
dir=$(mktemp -d)
trap 'rm -rf -- "$dir"' EXIT
cd "$dir"
tar -xzf "$archive" --strip-components=1
for name in ccci-fsd ccci-rpcd speechd; do
    target="tools/$name"
    log="$dir/$name.log"
    if ! make -C "$target" test > "$log" 2>&1; then
        tail -25 "$log" >&2
        exit 1
    fi
    grep -Fq -- '-fsanitize=address,undefined' "$log"
    if grep -Eq 'runtime error:|ERROR: (Leak|Address)Sanitizer' "$log"; then
        echo "Unexpected sanitizer report for $name" >&2
        exit 1
    fi
    result=$(grep -Eo '[1-9][0-9]* checks, 0 failures' "$log")
    printf '%s %s\n' "$name" "$result"
done
