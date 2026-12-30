#!/bin/sh
# Compile individual objects on an offline ARM64 guest. No Image or .ko.
set -eu
umask 077
test "$#" = 3
test "$(id -u)" != 0
test "$(uname -m)" = aarch64
test "$(ls /sys/class/net)" = lo
test ! -e /dev/gpsdl0
test ! -e /dev/ccci_fs
src=$(realpath "$1")
config=$(realpath "$2")
mkdir -- "$3"
out=$(realpath "$3")
cd "$src"
export LC_ALL=C
unset ARCH CROSS_COMPILE KBUILD_OUTPUT KCONFIG_CONFIG
kbuild() {
    make -s ARCH=arm64 LLVM=-21 O="$out" -j4 "$@"
}
cp "$config" "$out/.config"
set -- MTK_GPS_DL VIDEO_MEDIATEK_CAMSV VIDEO_MEDIATEK_SENINF \
    VIDEO_IMX766 VIDEO_HI847 VIDEO_S5KGD1SP VIDEO_DW9714 VIDEO_DW9719
for symbol do
    scripts/config --file "$out/.config" -m "$symbol"
done
scripts/config --file "$out/.config" --set-str EXTRA_FIRMWARE '' \
    -d MTK_TINYSYS_VCP_SUPPORT -d VIDEO_MEDIATEK_CAMRAW_REPLAY \
    -d REGULATOR_USERSPACE_CONSUMER
kbuild olddefconfig
for symbol do
    grep -Fxq "CONFIG_$symbol=m" "$out/.config"
done
for symbol in MTK_TINYSYS_VCP_SUPPORT VIDEO_MEDIATEK_CAMRAW_REPLAY \
        REGULATOR_USERSPACE_CONSUMER; do
    if grep -q "^CONFIG_$symbol=" "$out/.config"; then
        exit 1
    fi
done
base=drivers/media/platform/mediatek
set -- drivers/soc/mediatek/mtk-gps-dl.o \
    "$base"/camsv/mtk-camsv-drv.o "$base"/camsv/mtk-camsv-hw.o \
    "$base"/camsv/mtk-camsv-video.o "$base"/seninf/mtk-seninf-drv.o \
    "$base"/seninf/mtk-seninf-hw.o \
    drivers/media/i2c/imx766.o drivers/media/i2c/hi847.o \
    drivers/media/i2c/s5kgd1sp.o drivers/media/i2c/dw9714.o \
    drivers/media/i2c/dw9719.o
kbuild "$@"
for file do
    test -s "$out/$file"
done
echo "Compiled $# camera and GNSS objects. No link or device test."
