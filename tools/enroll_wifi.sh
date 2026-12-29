#!/bin/sh
# Install a root-only, auto-connecting NetworkManager profile and RF data.
# Run after the Debian packages have been installed. Never log these inputs.
set -eu
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077
test "$(id -u)" = 0
test "$#" = 2
here=$(dirname "$(realpath "$0")")
rf=$1
profile=$2
for f in "$rf" "$profile"; do
    test -s "$f"
    test ! -L "$f"
done
test "$(stat -c %s "$rf")" -ge 262
nm=/etc/NetworkManager/system-connections
fw=/usr/lib/firmware/mediatek/mt6878
helper=/usr/local/libexec/tinux-wifi
unit=/etc/systemd/system/tinux-wifi.service
dest=$nm/tinux.nmconnection
for f in "$fw/WIFI" "$dest" "$helper" "$unit"; do
    test ! -e "$f"
    test ! -L "$f"
done
test -d "$nm"
test -e /usr/lib/firmware/regulatory.db
test -e /usr/lib/firmware/regulatory.db.p7s
# Only install the normalized output. The input may disable autoconnect.
tmp=$(mktemp /run/tinux-wifi.XXXXXXXX)
trap 'rm -f -- "$tmp"' EXIT
nmcli --offline connection modify connection.autoconnect yes \
    connection.autoconnect-retries 0 < "$profile" > "$tmp" 2>/dev/null
grep -Fxq type=wifi "$tmp"
grep -Fxq mode=infrastructure "$tmp"
grep -Fxq autoconnect-retries=0 "$tmp"
grep -q '^psk=.' "$tmp"
# The pinned upstream kernel trusts upstream's wireless-regdb signer.
# Keep package-managed database and signature links together.
update-alternatives --set regulatory.db /lib/firmware/regulatory.db-upstream
for suffix in '' .p7s; do
    test "/lib/firmware/regulatory.db$suffix" -ef \
        "/lib/firmware/regulatory.db$suffix-upstream"
done
install -d -m 0755 "$fw" /usr/local/libexec
install -m 0600 "$rf" "$fw/WIFI"
install -m 0600 "$tmp" "$dest"
install -m 0755 "$here/tinux_wifi.sh" "$helper"
install -m 0644 "$here/tinux-wifi.service" "$unit"
echo TINUX_WIFI_STAGED
