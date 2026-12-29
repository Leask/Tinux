#!/bin/sh
# Prepare an empty, mounted Btrfs top level in the offline layout VM.
# The caller mounts the read-only, trusted Tinux source at /media.
set -eu
umask 077
export LC_ALL=C

test "$(findmnt -n -M /media -o FSTYPE)" = ext4
findmnt -n -M /media -O ro >/dev/null
test "$(findmnt -n -M /mnt -o FSTYPE)" = btrfs
test "$(btrfs inspect-internal rootid /mnt)" = 5
test "$(getconf PAGESIZE)" = 4096
if [ -e /proc/swaps ]; then
    test "$(wc -l < /proc/swaps)" -eq 1
else
    test -r /proc/self/mountinfo
    grep -Eq '(^| )tinux\.lab=install( |$)' /proc/cmdline
fi
test -x /media/usr/bin/btrfs
test -x /media/usr/sbin/swapon
test -x /media/sbin/init
grep -qx 'VERSION_CODENAME=trixie' /media/etc/os-release
uuid=$(findmnt -n -M /mnt -o UUID)
printf '%s\n' "$uuid" | grep -Eq '^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$'
cd /mnt
entries=$(ls -A)
test -z "$entries"

btrfs subvolume create @
btrfs subvolume create @swap
chmod 0700 @swap
cp -ax /media/. @/
chmod 0755 @
mkdir -m 0700 @/swap
test "$(btrfs inspect-internal rootid @)" != \
    "$(btrfs inspect-internal rootid @swap)"
btrfs filesystem mkswapfile --size 8G @swap/swapfile
chmod 0600 @swap/swapfile
test "$(stat -c %a:%s @swap/swapfile)" = 600:8589934592
btrfs inspect-internal map-swapfile @swap/swapfile >/dev/null

# Use names so that a writable clone can replace @ without editing fstab.
cat > @/etc/fstab <<EOF
UUID=$uuid / btrfs subvol=@,noatime 0 0
UUID=$uuid /swap btrfs subvol=@swap,noatime,nofail 0 0
/swap/swapfile none swap sw,nofail 0 0
EOF
# Also refuse a file on the root if the mount entry is ever removed.
guard=@/etc/systemd/system/swap-swapfile.swap.d
mkdir -m 0755 "$guard"
printf '[Unit]\nConditionPathIsMountPoint=/swap\n' > "$guard/mount.conf"
chmod 0644 @/etc/fstab "$guard/mount.conf"
btrfs filesystem sync .
