#!/bin/sh
# Test payload installed only into an isolated, disposable QEMU disk.
set -eu
export LC_ALL=C
case_name=$1
test "$(cat /proc/1/comm)" = systemd
test "$(cat /sys/block/vda/serial)" = TINUX_LAYOUT
test ! -e /sys/block/vdb
exec >/dev/ttyAMA0 2>&1
grep -q '^some ' /proc/pressure/memory
findmnt -n -M / -O noatime >/dev/null
test "$(findmnt -n -M / -o FSROOT)" = /@
test "$(findmnt -n -M / -o FSTYPE)" = btrfs
test "$(findmnt -n -M / -o UUID)" = "$(cat /etc/layout-uuid)"
test "$(btrfs inspect-internal rootid /home)" = \
    "$(btrfs inspect-internal rootid /)"
test "$(systemctl is-active swap.target)" = active
test -f /run/systemd/generator/swap-swapfile.swap
grep -qx 'VERSION_CODENAME=trixie' /etc/os-release
# With nofail, swap.target can be reached while activation is pending.
case "$case_name" in
    no-mount) unit=swap.mount; expected=failed ;;
    no-file) unit=swap-swapfile.swap; expected=failed ;;
    *) unit=swap-swapfile.swap; expected=active ;;
esac
i=0
until [ "$(systemctl show -p ActiveState --value "$unit")" = "$expected" ]; do
    i=$((i + 1))
    test "$i" -le 50
    sleep 0.1
done
echo "TINUX_LAYOUT_UNIT $unit $expected"

if [ "$case_name" != no-mount ]; then
    test "$(findmnt -n -M /swap -o FSROOT)" = /@swap
    test "$(findmnt -n -M /swap -o UUID)" = "$(cat /etc/layout-uuid)"
    test "$(btrfs inspect-internal rootid /swap)" = "$(cat /etc/layout-swap)"
else
    if mountpoint -q /swap; then exit 1; fi
fi

case "$case_name" in
    no-file|no-mount)
        test "$(wc -l < /proc/swaps)" -eq 1
        if [ "$case_name" = no-mount ]; then
            test "$(stat -c %s /swap/swapfile)" = 16777216
        else
            test ! -e /swap/swapfile
        fi
        ;;
    first|before|restored|final)
        test "$(wc -l < /proc/swaps)" -eq 2
        test "$(swapon --noheadings --raw --show=NAME)" = /swap/swapfile
        test "$(swapon --noheadings --raw --show=SIZE --bytes)" = 8589930496
        test "$(stat -c %a:%s /swap/swapfile)" = 600:8589934592
        ;;
    *) exit 1 ;;
esac

# An offline Debian package verifies both /usr and /var/lib/dpkg.
install_trial() {
    mkdir -p /run/trial/DEBIAN /run/trial/usr/bin
    cat > /run/trial/DEBIAN/control <<EOF
Package: tinux-layout-test
Version: $1
Architecture: all
Maintainer: Tinux test <test@example.invalid>
Description: Temporary persistence test
EOF
    printf '#!/bin/sh\necho %s\n' "$1" > /run/trial/usr/bin/tinux-layout-test
    chmod 0755 /run/trial/usr/bin/tinux-layout-test
    dpkg-deb -Znone --build /run/trial /run/layout.deb
    dpkg --install /run/layout.deb
}
check_trial() {
    test "$(tinux-layout-test)" = "$1"
    test "$(dpkg-query -W -f='${Version}' tinux-layout-test)" = "$1"
    echo "TINUX_PACKAGE_OK $1"
}

case "$case_name" in
    first)
        install_trial 1
        check_trial 1
        printf 'good\n' > /etc/layout-version
        printf 'good\n' > /home/layout-version
        ;;
    no-file|no-mount|before)
        if [ "$case_name" = no-file ]; then
            check_trial 1
            install_trial 2
        fi
        check_trial 2
        grep -qx changed /etc/layout-version
        grep -qx changed /home/layout-version
        ;;
    restored|final)
        check_trial 1
        grep -qx good /etc/layout-version
        grep -qx good /home/layout-version
        ;;
esac
root_id=$(btrfs inspect-internal rootid /)
case "$case_name" in
    restored|final)
        test "$root_id" != "$(cat /etc/layout-root)"
        printf '%s\n' "$root_id" > /etc/layout-verified
        ;;
    *) test "$root_id" = "$(cat /etc/layout-root)" ;;
esac
sync
echo "TINUX_LAYOUT_OK $case_name root=$root_id"
