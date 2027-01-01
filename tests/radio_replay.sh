#!/bin/sh
# Synthetic modem filesystem, RPC and speech tests in an offline ARM64 guest.
set -eu
paired=
if [ "${1:-}" = --paired ]; then
    paired=$(realpath "$2")
    shift 2
fi
speech=yes
if [ "${1:-}" = --modem-only ]; then
    speech=no
    shift
fi
test "$#" = 1
test "$(id -u)" != 0
test "$(dpkg --print-architecture)" = arm64
test "$(ls /sys/class/net)" = lo
test ! -e /dev/ccci_fs
test ! -e /dev/ccci_rpc
export LC_ALL=C
umask 077
repo=$(dirname "$(dirname "$(realpath "$0")")")
archive=$(realpath "$1")
pin=71a8011a8f9d383570b448bb44b3a2873a66f17d97c527259adae653cb333d14
printf '%s  %s\n' "$pin" "$archive" | sha256sum -c -
dir=$(mktemp -d)
trap 'rm -rf -- "$dir"' EXIT
cd "$dir"
tar -xzf "$archive" --strip-components=1
set -- ccci-fsd ccci-rpcd
if [ "$speech" = yes ]; then set -- "$@" speechd; fi
for name do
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

# Use upstream's throwaway overlay only. Never run nvcheck on a real tree.
log="$dir/overlay.log"
env -i PATH=/usr/bin:/bin LC_ALL=C TMPDIR="$dir" \
    sh tools/netroot/tests/test-t2-modem-nvcheck.sh > "$log" 2>&1
grep -Fxq 'all passed' "$log"
checks=$(grep -c '^ok - ' "$log")
# The pinned suite adds one BusyBox case if that shell is installed.
test "$checks" = 20 || test "$checks" = 21
printf 'nvcheck %s checks, 0 failures\n' "$checks"

# Compile the pinned, notify-capable variants after the pristine replays.
for name in ccci-fsd ccci-rpcd; do
    target="tools/$name"
    python3 -IB "$repo/tools/titan2_modem_helpers.py" "$target" > main.new
    mv main.new "$target/src/main.c"
    make -s -C "$target" LDFLAGS=-l:libsystemd.so.0
done
python3 -IB "$repo/tests/modem_ready.py"
if [ -n "$paired" ]; then
    python3 -IB "$repo/tests/ready_pair.py" "$paired"
fi
