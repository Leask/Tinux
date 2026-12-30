#!/bin/sh
# Run in a disposable Debian arm64 builder, never on the Android phone.
set -eu
umask 077

if [ "$#" -ne 1 ] || [ "$(id -u)" != 0 ]; then
    echo 'Usage as root in an arm64 Debian VM: build_rootfs.sh OUTDIR' >&2
    exit 2
fi
if [ "$(dpkg --print-architecture)" != arm64 ]; then
    echo 'Native arm64 builder required.' >&2
    exit 2
fi
for tool in mmdebstrap mkfs.ext4 e2fsck sha256sum; do
    command -v "$tool" >/dev/null
done
out=$1
case "$out" in
    /*) ;;
    *) echo 'OUTDIR must be an absolute, new directory.' >&2; exit 2 ;;
esac
mkdir -m 700 -- "$out"
root="$out/tree"
image="$out/tinux-trixie-arm64.ext4"
packages=systemd-sysv,udev,dbus,iproute2,kmod,ca-certificates
case "${TINUX_ROOT_PROFILE:-ram}" in
    ram) ;;
    persistent) packages="$packages,btrfs-progs" ;;
    encrypted)
        panel=$(dirname "$0")/../configs/titan2-monitors.xml
        test -f "$panel"
        test -r "$panel"
        packages="$packages,btrfs-progs,login,passwd,sudo,adduser"
        packages="$packages,cryptsetup-bin"
        ;;
    *) echo 'Unknown TINUX_ROOT_PROFILE' >&2; exit 2 ;;
esac
mmdebstrap --architectures=arm64 --variant=minbase --format=directory \
    --include="$packages" \
    trixie "$root" \
    'deb https://deb.debian.org/debian trixie main' \
    'deb https://deb.debian.org/debian trixie-updates main' \
    'deb https://security.debian.org/debian-security trixie-security main'

# Supply a Mutter default for the native panel even if GNOME is added later.
# Keep per-user settings and other display layouts under Mutter's control.
if [ "${TINUX_ROOT_PROFILE:-ram}" = encrypted ]; then
    xdg="$root/etc/xdg"
    test ! -L "$xdg"
    if [ ! -d "$xdg" ]; then mkdir -m 0755 "$xdg"; fi
    test ! -e "$xdg/monitors.xml"
    test ! -L "$xdg/monitors.xml"
    install -m 0644 "$panel" "$xdg/monitors.xml"
fi

test -x "$root/usr/lib/systemd/systemd"
chroot "$root" test -x /sbin/init
for d in dev proc sys run; do
    test -d "$root/$d"
done
test ! -e "$root/etc/machine-id" || test ! -L "$root/etc/machine-id"
: > "$root/etc/machine-id"
if [ -f "$root/var/lib/dbus/machine-id" ] &&
    [ ! -L "$root/var/lib/dbus/machine-id" ]; then
    : > "$root/var/lib/dbus/machine-id"
fi
# Keep the image independent of the builder's host and DNS configuration.
printf 'Tinux\n' > "$root/etc/hostname"
cat > "$root/etc/hosts" <<'HOSTS'
127.0.0.1 localhost
127.0.1.1 Tinux
::1 localhost ip6-localhost ip6-loopback
ff02::1 ip6-allnodes
ff02::2 ip6-allrouters
HOSTS
chmod 0644 "$root/etc/hostname" "$root/etc/hosts"
chroot "$root" getent -s files hosts Tinux | grep -Eq '^127\.0\.1\.1[[:space:]]'
# Debian login reads /etc/default/locale through the trixie symlink.
chroot "$root" /bin/sh -eu <<'LOCALE'
test "$(readlink /etc/default/locale)" = ../locale.conf
test ! -L /etc/locale.conf
if [ ! -e /etc/locale.conf ]; then
    (umask 022; set -C; printf '%s\n' LANG=C.UTF-8 > /etc/locale.conf)
fi
test "$(stat -c %u:%a /etc/locale.conf)" = 0:644
test "$(cat /etc/default/locale)" = LANG=C.UTF-8
test "$(env -i PATH=/usr/bin LANG=C.UTF-8 locale charmap)" = UTF-8
LOCALE
printf '# No internal storage mounts.\n' > "$root/etc/fstab"
chroot "$root" dpkg-query -W > "$out/packages.tsv"
if [ "${TINUX_ROOT_PROFILE:-ram}" = encrypted ]; then
    # Export the standard Debian early unlock tools with their SONAMEs.
    # The receiver installs these as files in a merged-/usr initramfs.
    chroot "$root" /usr/bin/dd --version | grep -Fq coreutils
    chroot "$root" ldd /usr/sbin/cryptsetup > "$out/ldd.txt"
    chroot "$root" ldd /usr/bin/dd >> "$out/ldd.txt"
    if grep -q 'not found' "$out/ldd.txt"; then exit 1; fi
    {
        echo usr/sbin/cryptsetup
        echo usr/bin/dd
        awk '$2 == "=>" && $3 ~ /^\// {print $3}
             $1 ~ /^\// {print $1}' "$out/ldd.txt" |
            sed -E 's|^/(usr/)?lib/|usr/lib/|'
    } | LC_ALL=C sort -u > "$out/crypto.list"
    tar -C "$root" -chf "$out/crypto.tar" -T "$out/crypto.list"
fi
truncate -s 1G "$image"
mkfs.ext4 -q -L TINUX_ROOT -d "$root" "$image"
e2fsck -fn "$image"
(cd "$out" && sha256sum tinux-trixie-arm64.ext4 > SHA256SUMS)
