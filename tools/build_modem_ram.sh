#!/bin/sh
# Offline only. Use the clean Serlk kernel archive and the probe configuration.
set -eu
umask 077
export LC_ALL=C KBUILD_BUILD_USER=tinux KBUILD_BUILD_HOST=builder
export KBUILD_BUILD_TIMESTAMP='1970-01-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
test "$#" = 3
JOBS=${JOBS:-4}
test "$(id -u)" != 0
test "$(uname -m)" = aarch64
test "$(ls /sys/class/net)" = lo
test ! -e /dev/ccci_fs
source_tar=$(realpath "$1")
config=$(realpath "$2")
mkdir "$3"
out=$(realpath "$3")
test "$(findmnt -n -o FSTYPE -T "$out")" = tmpfs
export TMPDIR="$out"
cd "$out"
pin=67babc05ae809016cab5ffe1159177e09def43180de026c0a5ec65e7bcd53cff
base=d4f8c8137783a361ae451dd6f830edef66ecf44c875b49acb9446f6ae963c799
printf '%s  %s\n' "$pin" "$source_tar" "$base" "$config" | sha256sum -c -
mkdir src build
tar xf "$source_tar" -C src
cp "$config" build/.config
src/scripts/config --file build/.config --disable SCSI_UFSHCD \
    --disable VIRTIO_BLK --disable VIRTIO_NET --disable LOCALVERSION_AUTO \
    --set-str EXTRA_FIRMWARE '' --set-str LOCALVERSION '-tin-ram-md'
build_kernel() {
    make -C src ARCH=arm64 LLVM=-21 O="$out/build" -j"$JOBS" "$@"
}
build_kernel olddefconfig
for item in MTK_CCCI MTK_LPM BLK_DEV_INITRD RD_GZIP IKCONFIG_PROC \
            SERIAL_AMBA_PL011_CONSOLE UNIX98_PTYS DEVTMPFS TMPFS; do
    grep -Fxq "CONFIG_$item=y" build/.config
done
grep -Fxq 'CONFIG_EXTRA_FIRMWARE=""' build/.config
grep -Fxq 'CONFIG_INITRAMFS_SOURCE=""' build/.config
if grep -Eq '^CONFIG_(SCSI_UFS[^=]*|VIRTIO_BLK|VIRTIO_NET)=[ym]$' build/.config; then
    exit 1
fi
echo TINUX_DISKLESS_CONFIG_OK
build_kernel Image.gz
gzip -t build/arch/arm64/boot/Image.gz
llvm-nm-21 build/vmlinux.unstripped > symbols
grep -F 'wwan/mtk_ccci/mtk_ccci.ko' build/modules.builtin
grep -E ' [tT] mtk_ccci_probe([.]|$)' symbols
if grep -F 'kernel/drivers/ufs/' build/modules.builtin; then exit 1; fi
if grep -E ' [tT] (ufshcd_init|ufs_mtk_probe)([.]|$)' symbols; then exit 1; fi
echo TINUX_DISKLESS_KERNEL_OK
