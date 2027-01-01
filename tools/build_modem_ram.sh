#!/bin/sh
# Offline only. Use the clean Serlk kernel archive and the probe configuration.
set -eu
umask 077
export LC_ALL=C KBUILD_BUILD_USER=tinux KBUILD_BUILD_HOST=builder
export KBUILD_BUILD_TIMESTAMP='1970-01-01 00:00:00 UTC' KBUILD_BUILD_VERSION=1
profile=diskless
gpu=
if test "$#" = 5; then
    case "$4" in
        --ufs-panthor) profile=ufs ;;
        --diskless-panthor) profile=diskless ;;
        *) exit 1 ;;
    esac
    gpu=$(realpath "$5")
    test -f "$gpu"
elif test "$#" = 4 && test "$4" = --ufs-control; then
    profile=ufs
else
    test "$#" = 3
fi
JOBS=${JOBS:-4}
test "$(id -u)" != 0
test "$(uname -m)" = aarch64
test "$(ls /sys/class/net)" = lo
test ! -e /dev/ccci_fs
tools=$(dirname "$(realpath "$0")")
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
# Reuse the board fixes for USB, optional probes and the MCUPM mailbox.
# Observe busy clocks and preserve cold MM_INFRA children. Keep the PLL refusal.
for fix in titan2_tphy titan2_boot_probes titan2_otg titan2_mbox \
           titan2_md_clock titan2_md_ven0; do
    python3 -IB "$tools/$fix.py" "$out/src"
done
cp "$config" build/.config
# Only dedicated Panthor comparisons include the verified Mali firmware.
# Leave the speaker model out of every RAM profile.
# Keep the display controller, console, sensors and USB transport built in.
if test "$profile" = ufs; then
    # Use the original MT6878 host and the synthetic PCI test host.
    src/scripts/config --file build/.config \
        --enable SCSI_UFSHCD --enable SCSI_UFSHCD_PLATFORM \
        --enable SCSI_UFS_MEDIATEK --enable SCSI_UFSHCD_PCI \
        --disable SCSI_UFS_HISI --disable SCSI_UFS_EXYNOS \
        --disable SCSI_UFS_QCOM --disable SCSI_UFS_RENESAS \
        --disable SCSI_UFS_ROCKCHIP --disable SCSI_UFS_CDNS_PLATFORM \
        --disable SCSI_UFS_TI_J721E
    suffix=-tin-ram-ufs
else
    src/scripts/config --file build/.config --disable SCSI_UFSHCD
    suffix=-tin-ram-md
fi
src/scripts/config --file build/.config \
    --disable DRM_PANTHOR --disable SND \
    --disable VIRTIO_BLK --disable VIRTIO_NET --disable LOCALVERSION_AUTO \
    --set-str EXTRA_FIRMWARE '' --set-str LOCALVERSION "$suffix"
if test -n "$gpu"; then
    csf=98ef32f43f05d03711580fb78f44a5b24dcd1f8a2f3ab09a25410fb3d39d7e1d
    fw=arm/mali/arch11.8/mali_csffw.bin
    install -D -m 0644 "$gpu" "src/tinux-firmware/$fw"
    printf '%s  %s\n' "$csf" "src/tinux-firmware/$fw" | sha256sum -c -
    src/scripts/config --file build/.config --enable DRM_PANTHOR \
        --set-str EXTRA_FIRMWARE "$fw" --set-str EXTRA_FIRMWARE_DIR tinux-firmware
fi
build_kernel() {
    make -C src ARCH=arm64 LLVM=-21 O="$out/build" -j"$JOBS" "$@"
}
build_kernel olddefconfig
for item in MTK_CCCI MTK_LPM BLK_DEV_INITRD RD_GZIP IKCONFIG_PROC \
            DRM_MEDIATEK DRM_PANEL_UNIHERTZ_TITAN2_MAIN DRM_FBDEV_EMULATION \
            FRAMEBUFFER_CONSOLE VT_CONSOLE THERMAL MTK_APU_PWR RTC_DRV_MT6685 \
            MTK_MBOX RPMSG_MTK_MBOX MTK_TINYSYS_IPI MTK_MCUPM SYSCON_REBOOT_MODE \
            USB_MTU3_DUAL_ROLE USB_CONFIGFS_ACM SUSPEND KALLSYMS PSTORE_RAM \
            SERIAL_AMBA_PL011_CONSOLE UNIX98_PTYS DEVTMPFS TMPFS; do
    grep -Fxq "CONFIG_$item=y" build/.config
done
grep -Fxq 'CONFIG_INITRAMFS_SOURCE=""' build/.config
omit='VIRTIO_BLK|VIRTIO_NET|SND|SND_SOC[^=]*'
if test -n "$gpu"; then
    grep -Fxq "CONFIG_EXTRA_FIRMWARE=\"$fw\"" build/.config
    grep -Fxq 'CONFIG_EXTRA_FIRMWARE_DIR="tinux-firmware"' build/.config
    for item in DRM_PANTHOR MTK_GPUEB_MBOX MTK_MFG_PM_DOMAIN; do
        grep -Fxq "CONFIG_$item=y" build/.config
    done
else
    grep -Fxq 'CONFIG_EXTRA_FIRMWARE=""' build/.config
    omit="DRM_PANTHOR|$omit"
fi
if test "$profile" = ufs; then
    for item in SCSI_UFSHCD SCSI_UFSHCD_PCI SCSI_UFSHCD_PLATFORM \
                SCSI_UFS_MEDIATEK PHY_MTK_UFS BLK_DEV_SD EFI_PARTITION; do
        grep -Fxq "CONFIG_$item=y" build/.config
    done
else
    omit="SCSI_UFS[^=]*|$omit"
fi
if grep -Eq "^CONFIG_($omit)=[ym]$" build/.config; then
    exit 1
fi
if test "$profile" = ufs; then
    echo TINUX_UFS_CONTROL_CONFIG_OK
else
    echo TINUX_DISKLESS_CONFIG_OK
fi
build_kernel Image.gz
grep -aFq TINUX_UNIV_V1 build/drivers/clk/clk.o
grep -aFq tinux_mm_probe build/drivers/pmdomain/mediatek/mtk-pm-domains.o
gzip -t build/arch/arm64/boot/Image.gz
llvm-nm-21 build/vmlinux.unstripped > symbols
grep -F 'wwan/mtk_ccci/mtk_ccci.ko' build/modules.builtin
grep -E ' [tT] mtk_ccci_probe([.]|$)' symbols
if grep -E '^kernel/sound/soc/' build/modules.builtin ||
    grep -E ' [tT] fs199x_probe([.]|$)' symbols; then
    exit 1
fi
if test -n "$gpu"; then
    grep -F 'drivers/gpu/drm/panthor/panthor.ko' build/modules.builtin
    grep -E ' [tT] panthor_fw_init([.]|$)' symbols
    if test "$profile" = ufs; then
        echo TINUX_UFS_PANTHOR_OK
    else
        echo TINUX_DISKLESS_PANTHOR_OK
    fi
elif grep -E '^kernel/drivers/gpu/drm/panthor/' build/modules.builtin ||
    grep -E ' [tT] panthor_fw_init([.]|$)' symbols; then
    exit 1
fi
if test "$profile" = ufs; then
    grep -F 'drivers/ufs/host/ufs-mediatek.ko' build/modules.builtin
    grep -E ' [tT] ufshcd_init([.]|$)' symbols
    grep -E ' [tT] ufs_mtk_probe([.]|$)' symbols
    echo TINUX_UFS_CONTROL_KERNEL_OK
else
    if grep -q '^kernel/drivers/ufs/' build/modules.builtin ||
        grep -Eq ' [tT] (ufshcd_init|ufs_mtk_probe)([.]|$)' symbols; then
        exit 1
    fi
    echo TINUX_DISKLESS_KERNEL_OK
fi
