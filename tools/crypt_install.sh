#!/bin/sh
# Sourced by the separate encrypted installation initramfs only.
set -eu
test "$$" = 1
test "$install" = yes
grep -Eq '(^| )tinux\.stage=install( |$)' /proc/cmdline
step=ticket
ticket=$(cat /tinux-ticket)
match_blocks "$target" 0 1 "$ticket"
if cryptsetup isLuks "$target"; then shutdown; fi
step=signature
rc=0
blkid -p -s TYPE -s PTTYPE -o value "$target" > /run/signature || rc=$?
test "$rc" = 0 || test "$rc" = 2
test ! -s /run/signature

cd /run/tinux
read -r wire_size digest wire_digest < /tinux-erase-manifest
stop() { shutdown; }
. /tinux-usb
if [ "$kind" = pci ]; then
    test "$(cat /sys/class/virtio-ports/vport0p1/name)" = tinux.stream
    protocol=TINUX5
    exec 4<>/dev/vport0p1
    receive_stream
else
    usb_receive
fi
step=payload
gzip -dc root.gz > root.ext4
rm root.gz
test "$(stat -c %s root.ext4)" = 1073741824
actual=$(sha256sum root.ext4)
test "${actual%% *}" = "$digest"
test "$protocol" = TINUX5
if [ "$kind" = pci ]; then
    finish_stream
    exec 4>&-
else
    usb_finish
fi

# Reject an old root image before asking for credentials or enabling writes.
step=hostname
losetup /dev/loop0 /run/tinux/root.ext4
mkdir -p /source
mount -t ext4 -o ro,noload /dev/loop0 /source
test "$(cat /source/etc/hostname)" = Tinux
grep -Fxq '127.0.1.1 Tinux' /source/etc/hosts
test "$(stat -c %a /source/etc/hosts)" = 644

step=passphrase
echo 'ERASE Android userdata and install encrypted Tinux'
echo 'First account has sudo privileges. Root stays locked.'
printf 'New username: '
IFS= read -r account
printf '%s\n' "$account" | grep -Eq '^[a-z][a-z0-9_-]{0,30}$'
case "$account" in root|sudo|admin|users|staff|nobody) shutdown ;; esac
for file in passwd group; do
    if grep -q "^${account}:" "/source/etc/$file"; then shutdown; fi
    test -s "/source/etc/$file"
done
umount /source
losetup -d /dev/loop0
echo 'Choose at least 12 printable ASCII characters for disk and login.'
settings=$(stty -g)
restore_input() {
    trap - HUP INT TERM
    stty "$settings" || :
    unset first second
}
trap 'restore_input; shutdown' 0 HUP INT TERM
stty -echo -echonl
printf 'New disk passphrase: '
IFS= read -r first
printf '\nConfirm disk passphrase: '
IFS= read -r second
printf '\n'
stty "$settings"
trap - HUP INT TERM
trap shutdown 0
test "${#first}" -ge 12
test "${#first}" -le 256
test "$first" = "$second"
printf '%s\n' "$first" | grep -Eq '^[ -~]+$'
test ! -e disk-key
(set -C; printf '%s' "$first" > disk-key)
unset first second
cd /
step=layout
/tinux-window check /tinux-layout
. /tinux-device
step=ticket
match_blocks "$target" 0 1 "$ticket"

step=enable
enabled=yes
open_target
step=consume
dd if=/dev/zero of="$target" bs=4096 count=1
sync
match_blocks "$target" 0 1 "$(cat /tinux-zero)"
step=luks
key=/run/tinux/disk-key
cryptsetup luksFormat --batch-mode --type luks2 --pbkdf argon2id \
    --sector-size 4096 --uuid "$luks" --key-file "$key" "$target"
test "$(cryptsetup luksUUID "$target")" = "$luks"
cryptsetup open --type luks2 --key-file "$key" "$target" tinux
opened=yes
echo TINUX_LUKS_OPEN
step=source
losetup /dev/loop0 /run/tinux/root.ext4
mkdir -p /source
mount -t ext4 -o ro,noload /dev/loop0 /source
mount -o bind /source /source/media
mount -t tmpfs tmpfs /source/run
mount -t proc proc /source/proc
mount -t sysfs -o ro sysfs /source/sys
mount -t tmpfs tmpfs /source/dev
mknod /source/dev/null c 1 3
mknod /source/dev/zero c 1 5
mknod /source/dev/urandom c 1 9
test "$(cat /sys/class/block/dm-0/dm/name)" = tinux
devno=$(cat /sys/class/block/dm-0/dev)
mknod /source/dev/dm-0 b "${devno%:*}" "${devno#*:}"
cp /tinux-provision /source/run/provision
cp /tinux-format /source/run/format
step=provision
{
    printf '%s:' "$account"
    cat "$key"
    printf '\n'
} | chroot /source /bin/sh /run/format /dev/dm-0 "$uuid" "$account" 3<&0 </dev/null
rm "$key"
step=reseal
for dir in dev sys proc run media; do umount "/source/$dir"; done
umount /source
losetup -d /dev/loop0
cryptsetup close tinux
opened=no
/tinux-window lock /tinux-layout
/tinux-window check /tinux-layout
echo TINUX_RESEALED
echo TINUX_INSTALL_OK
trap - 0
if [ "$kind" = board ]; then sleep 15; fi
poweroff -f || echo o > /proc/sysrq-trigger
while :; do sleep 1; done
