#!/bin/sh
# Run as an unprivileged user in an offline, disposable Debian arm64 VM.
# Input directories are private, fully extracted copies. Never run on a phone.
set -eu
umask 077
export LC_ALL=C
export KBUILD_BUILD_USER=tinux KBUILD_BUILD_HOST=builder
export KBUILD_BUILD_TIMESTAMP='1970-01-01 00:00:00 UTC'
export KBUILD_BUILD_VERSION=1
unset ARCH CROSS_COMPILE KBUILD_OUTPUT KCONFIG_CONFIG
if [ "$#" != 4 ] || [ "$(id -u)" = 0 ] || [ "$(uname -m)" != aarch64 ]; then
    echo 'Usage: build_kernel.sh LINUX MAINLINE_CONFIG TINUX_CONFIGS OUTPUT' >&2
    exit 2
fi

src=$(realpath "$1")
mainline=$(realpath "$2")
cfg=$(realpath "$3")
tools=$(dirname "$(realpath "$0")")
helper=$tools/titan2_wifi_probe.py
mkdir -m 700 -- "$4"
out=$(realpath "$4")
cd "$src"
test -f arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2.dts
expected=bc57d7b2bb77b185d4aca643a6270eb43e64dc9580c328b14584a92f800d4c34
printf '%s  %s\n' "$expected" "$mainline" | sha256sum -c -
test -r "$cfg/titan2_ram.config"
test -r "$cfg/titan2_ram.dts"
target=${TINUX_TARGET:-virt}
board=mt6878-unihertz-titan2-ram
status=disabled
dts=arch/arm64/boot/dts/mediatek
case "$target" in
    ufs-probe|persistent|encrypted|rescue|rescue-virt) storage=yes ;;
    virt|mtu3) storage=no ;;
    *) echo 'Unknown TINUX_TARGET' >&2; exit 2 ;;
esac
if [ "$storage" = yes ]; then
    board=mt6878-unihertz-titan2
    status=okay
else
    test ! -e "$dts/$board.dts"
    cp "$cfg/titan2_ram.dts" "$dts/$board.dts"
fi

if [ "${TINUX_WIFI:-0}" = 1 ]; then
    test "$target" = encrypted
    board=mt6878-unihertz-titan2-wifi
    # The experiment runs on a disposable source tree only.
    test -f "$helper" || helper=$cfg/titan2_wifi_probe.py
    python3 -IB "$helper" "$src"
fi

if [ "${TINUX_GPU:-0}" = 1 ]; then
    test "${TINUX_WIFI:-0}" = 1
    fw=arm/mali/arch11.8/mali_csffw.bin
    csf=98ef32f43f05d03711580fb78f44a5b24dcd1f8a2f3ab09a25410fb3d39d7e1d
    gpu=ca62f5f5ec9c7e4dc428e39a55625166c19bfdaa8b875847f22f2ddade40e421
    include=mt6878-unihertz-titan2-gpu.dtsi
    printf '%s  %s\n' "$csf" "tinux-firmware/$fw" | sha256sum -c -
    printf '%s  %s\n' "$gpu" "$dts/$include" | sha256sum -c -
    printf '#include "%s"\n' "$include" >> "$dts/$board.dts"
fi

case "${TINUX_NATIVE_DRM:-0}" in
    0) ;;
    1)
        test "${TINUX_GPU:-0}" = 1
        # Keep the display pair from the pinned board, without importing
        # its unrelated charger limits, audio, sleep and radio branches.
        display=mt6878-unihertz-titan2-drm.dtsi
        iommu=mt6878-unihertz-titan2-iommu-disp.dtsi
        ds=1b5b392fb1063e100a9c1e5b728a4d4bf705c8b9b61e176231595d5dd79e03e3
        is=1c05d00ad73784c836705b257b966f6c6ae996b870fed119ffb11df7738fa15c
        printf '%s  %s\n' "$ds" "$dts/$display" "$is" "$dts/$iommu" |
            sha256sum -c -
        cat >> "$dts/$board.dts" <<EOF
#include "$display"
#include "$iommu"
&m4u {
    mediatek,secure-bank;
    mediatek,secure-bank-init-only;
};
&mmsys {
    mediatek,disp-va-iommu = <&m4u>;
};
EOF
        ;;
    *) echo 'Invalid TINUX_NATIVE_DRM' >&2; exit 2 ;;
esac

# Private stock speaker model required at ASoC probe, before disk unlock.
case "${TINUX_AUDIO:-0}" in
    0) ;;
    1)
        test "${TINUX_NATIVE_DRM:-0}" = 1
        audio=mt6878-unihertz-titan2-audio.dtsi
        tree=4c3358a7fe1fe3414ba12490674d85a13456ace0b7cd738cbedc6e874e3a8893
        model=0a15dae1890e08a2948e691b4c4567555267cfa88c4bb340eafb4418335b4f81
        printf '%s  %s\n' "$tree" "$dts/$audio" | sha256sum -c -
        printf '%s  %s\n' "$model" tinux-firmware/frsm-spk1.bin | sha256sum -c -
        printf '#include "%s"\n' "$audio" >> "$dts/$board.dts"
        ;;
    *) echo 'Invalid TINUX_AUDIO' >&2; exit 2 ;;
esac

# The raw tree stays unchanged. Only the native menu may opt into BGF.
case "${TINUX_BLUETOOTH:-0}" in
    0) ;;
    1)
        test "$target" = encrypted
        test "${TINUX_AUDIO:-0}" = 1
        bt=$tools/titan2_bluetooth.py
        test -f "$bt" || bt=$cfg/titan2_bluetooth.py
        python3 -IB "$bt" "$src"
        ;;
    *) echo 'Invalid TINUX_BLUETOOTH' >&2; exit 2 ;;
esac

if [ "${TINUX_TPHY_DEBUGFS:-0}" = 1 ]; then
    test "$target" = encrypted
    tphy=$tools/titan2_tphy.py
    test -f "$tphy" || tphy=$cfg/titan2_tphy.py
    python3 -IB "$tphy" "$src"
fi

case "${TINUX_BOOT_PROBES:-0}" in
    0) ;;
    1)
        test "$target" = encrypted
        test "${TINUX_BLUETOOTH:-0}" = 1
        test "${TINUX_SENSORS:-0}" = 0
        probes=$tools/titan2_boot_probes.py
        test -f "$probes" || probes=$cfg/titan2_boot_probes.py
        python3 -IB "$probes" "$src"
        ;;
    *) echo 'Invalid TINUX_BOOT_PROBES' >&2; exit 2 ;;
esac

case "${TINUX_OTG_HANDOVER:-0}" in
    0) ;;
    1)
        test "${TINUX_BOOT_PROBES:-0}" = 1
        otg=$tools/titan2_otg.py
        test -f "$otg" || otg=$cfg/titan2_otg.py
        python3 -IB "$otg" "$src"
        ;;
    *) echo 'Invalid TINUX_OTG_HANDOVER' >&2; exit 2 ;;
esac

case "${TINUX_PMIC_KEYS:-0}" in
    0) ;;
    1)
        test "$target" = encrypted
        test "${TINUX_IR:-0}" = 1
        test "${TINUX_SENSORS:-0}" = 0
        buttons=$tools/titan2_buttons.py
        test -f "$buttons" || buttons=$cfg/titan2_buttons.py
        python3 -IB "$buttons" "$src"
        ;;
    *) echo 'Invalid TINUX_PMIC_KEYS' >&2; exit 2 ;;
esac

kbuild() {
    make ARCH=arm64 LLVM=-21 O="$out" -j"${JOBS:-4}" "$@"
}

fragment="$out/tinux.config"
case "$target" in
    virt)
        cp "$cfg/titan2_ram.config" "$fragment"
        ;;
    mtu3|ufs-probe|persistent|encrypted|rescue|rescue-virt)
        sed '/^CONFIG_USB_DUMMY_HCD=/d; /^CONFIG_USB_ACM=/d' \
            "$cfg/titan2_ram.config" > "$fragment"
        cat >> "$fragment" <<'MTU3'
# CONFIG_USB_DUMMY_HCD is not set
# CONFIG_USB_ACM is not set
CONFIG_USB_MTU3=y
CONFIG_CONFIGFS_FS=y
CONFIG_USB_CONFIGFS=y
CONFIG_USB_F_ACM=y
MTU3
        if [ "$storage" = yes ]; then
            sed -i '/^# CONFIG_SCSI_UFSHCD /d; /^# CONFIG_PHY_MTK_UFS /d' \
                "$fragment"
            cat "$cfg/titan2_ufs.config" >> "$fragment"
            case "$target" in
                rescue|rescue-virt)
                    cat "$cfg/titan2_rescue.config" >> "$fragment"
                    ;;
            esac
            if [ "$target" = rescue-virt ]; then
                # The simulated host exists only in this QEMU build.
                sed -i '/^# CONFIG_USB_DUMMY_HCD /d; /^# CONFIG_USB_ACM /d' \
                    "$fragment"
                printf '%s\n' CONFIG_USB_DUMMY_HCD=y CONFIG_USB_ACM=y \
                    >> "$fragment"
            fi
            if [ "$target" = persistent ] || [ "$target" = encrypted ]; then
                sed -i '/^# CONFIG_SWAP is not set$/d' "$fragment"
                cat "$cfg/titan2_persistent.config" >> "$fragment"
                if [ "$target" = encrypted ]; then
                    sed -i '/^# CONFIG_MD is not set$/d' "$fragment"
                    cat "$cfg/titan2_encrypted.config" >> "$fragment"
                fi
            fi
        fi
        ;;
esac
if [ "${TINUX_WIFI:-0}" = 1 ]; then
    cat "$cfg/titan2_wifi.config" >> "$fragment"
fi
if [ "${TINUX_GPU:-0}" = 1 ]; then
    cat "$cfg/titan2_gpu.config" >> "$fragment"
fi
# The keypad LED uses the general PWM controller, separate from the LCD.
case "${TINUX_KEYBOARD_PWM:-0}" in
    0) ;;
    1)
        test "$target" = encrypted
        printf '%s\n' CONFIG_PWM_MEDIATEK=y CONFIG_LEDS_PWM=y >> "$fragment"
        ;;
    *) echo 'Invalid TINUX_KEYBOARD_PWM' >&2; exit 2 ;;
esac
# The desktop document portal uses /dev/fuse after disk unlock.
case "${TINUX_DESKTOP_FUSE:-0}" in
    0) ;;
    1)
        test "$target" = encrypted
        printf '%s\n' CONFIG_FUSE_FS=y >> "$fragment"
        ;;
    *) echo 'Invalid TINUX_DESKTOP_FUSE' >&2; exit 2 ;;
esac
if [ "${TINUX_NATIVE_DRM:-0}" = 1 ]; then
    # The local LUKS prompt needs the panel before the root is mounted.
    cat >> "$fragment" <<'EOF'
CONFIG_DRM_MEDIATEK=y
CONFIG_DRM_PANEL_UNIHERTZ_TITAN2_MAIN=y
CONFIG_PHY_MTK_MIPI_DSI=y
CONFIG_MTK_IOMMU=y
CONFIG_MTK_SMI=y
CONFIG_DRM_CLIENT_DEFAULT_FBDEV=y
CONFIG_DRM_FBDEV_EMULATION=y
CONFIG_FRAMEBUFFER_CONSOLE=y
EOF
fi
if [ "${TINUX_AUDIO:-0}" = 1 ]; then
    sed -i '/^CONFIG_EXTRA_FIRMWARE=/d' "$fragment"
    printf '%s\n' CONFIG_SND_SOC_FS199X=y CONFIG_SND_SOC_FS_AMP_LIB=y \
        CONFIG_SND_SOC_MT6878=y CONFIG_SND_SOC_MT6878_TITAN2=y \
        CONFIG_SND_SOC_MT6369=y >> "$fragment"
    printf 'CONFIG_EXTRA_FIRMWARE="%s frsm-spk1.bin"\n' "$fw" >> "$fragment"
fi
if [ "${TINUX_BLUETOOTH:-0}" = 1 ]; then
    cat "$cfg/titan2_bluetooth.config" >> "$fragment"
fi
# The pinned board already wires IR to PWM1 and keyboard light to PWM2.
case "${TINUX_IR:-0}" in
    0) ;;
    1)
        test "${TINUX_OTG_HANDOVER:-0}" = 1
        test "${TINUX_KEYBOARD_PWM:-0}" = 1
        printf '%s\n' CONFIG_RC_CORE=y CONFIG_LIRC=y CONFIG_RC_DEVICES=y \
            CONFIG_IR_PWM_TX=y >> "$fragment"
        ;;
    *) echo 'Invalid TINUX_IR' >&2; exit 2 ;;
esac
# MCUPM uses the tinysys IPI transport independently of the SCP hub.
case "${TINUX_MCUPM:-0}" in
    0) ;;
    1)
        test "${TINUX_PMIC_KEYS:-0}" = 1
        test "${TINUX_SENSORS:-0}" = 0
        mbox=$tools/titan2_mbox.py
        test -f "$mbox" || mbox=$cfg/titan2_mbox.py
        python3 -IB "$mbox" "$src"
        printf '%s\n' CONFIG_MTK_MBOX=y CONFIG_RPMSG_MTK_MBOX=y \
            CONFIG_MTK_TINYSYS_IPI=y CONFIG_MTK_MCUPM=y >> "$fragment"
        ;;
    *) echo 'Invalid TINUX_MCUPM' >&2; exit 2 ;;
esac
case "${TINUX_MD_LAB:-0}" in
    0) ;;
    1)
        test "${TINUX_MCUPM:-0}" = 1
        lab=$tools/titan2_md_lab.py
        test -f "$lab" || lab=$cfg/titan2_md_lab.py
        python3 -IB "$lab" "$src"
        ;;
    *) echo 'Invalid TINUX_MD_LAB' >&2; exit 2 ;;
esac
case "${TINUX_SENSORS:-0}" in
    0) ;;
    1|provider)
        # The first combined build rebooted repeatedly on the handset.
        echo 'Sensor experiment for offline tests only. Do not flash.' >&2
        test "${TINUX_BLUETOOTH:-0}" = 1
        sensors=mt6878-unihertz-titan2-sensors.dtsi
        pin=e25f1ee20cf82f81e734329e3ed8292984a1f297f4af7c93bfeb4a20de57b540
        printf '%s  %s\n' "$pin" "$dts/$sensors" | sha256sum -c -
        printf '#include "%s"\n' "$sensors" >> "$dts/$board.dts"
        drivers='MTK_MBOX RPMSG_MTK_MBOX MTK_TINYSYS_IPI'
        drivers="$drivers MTK_TINYSYS_SCP_SUPPORT"
        if [ "$TINUX_SENSORS" = 1 ]; then
            drivers="$drivers MTK_SENSOR_SUPPORT MTK_SENSORHUB MTK_SENSORHUB_IIO"
        fi
        for symbol in $drivers; do
            printf 'CONFIG_%s=y\n' "$symbol" >> "$fragment"
        done
        ;;
    *) echo 'Invalid TINUX_SENSORS' >&2; exit 2 ;;
esac
kbuild defconfig
scripts/kconfig/merge_config.sh -m -O "$out" "$out/.config" \
    "$mainline" "$fragment"
kbuild olddefconfig
if [ "${TINUX_AUDIO:-0}" = 1 ]; then
    grep -Fxq "CONFIG_EXTRA_FIRMWARE=\"$fw frsm-spk1.bin\"" "$out/.config"
fi
# Check resolved Kconfig dependencies, including silent re-enablement.
while IFS= read -r line; do
    case "$line" in
        CONFIG_*=y)
            grep -Fxq "$line" "$out/.config" || {
                echo "Missing required option $line" >&2
                exit 1
            }
            ;;
    esac
done < "$fragment"
if [ "$target" != virt ] && [ "$target" != rescue-virt ]; then
    grep -Fxq '# CONFIG_USB_DUMMY_HCD is not set' "$out/.config"
    grep -Fxq '# CONFIG_USB_ACM is not set' "$out/.config"
fi
deny='MTD|BLK_DEV_NBD|BLK_DEV_RAM'
if [ "$target" = persistent ] || [ "$target" = encrypted ]; then
    deny="$deny|ZSWAP"
    grep -Fxq 'CONFIG_SWAP=y' "$out/.config"
    grep -Fxq 'CONFIG_BTRFS_FS=y' "$out/.config"
else
    deny="$deny|SWAP"
fi
if [ "$storage" = yes ]; then
    deny="$deny|SCSI_UFS_BSG|SCSI_UFS_CRYPTO|RPMB|BLK_DEV_BSG|CHR_DEV_SG"
    deny="$deny|MMC|ZRAM|BLK_DEV_NVME|SCSI_SCAN_ASYNC|HIBERNATION"
    if [ "$target" = encrypted ]; then
        deny="$deny|BLK_DEV_MD|DM_SNAPSHOT|DM_THIN_PROVISIONING|DM_RAID"
    else
        deny="$deny|MD"
    fi
    grep -Fxq 'CONFIG_SCSI_UFS_MEDIATEK=y' "$out/.config"
else
    deny="$deny|SCSI_UFS.*|PHY_MTK_UFS"
    grep -Fxq '# CONFIG_SCSI_UFSHCD is not set' "$out/.config"
fi
if grep -E "^CONFIG_($deny)=[ym]$" "$out/.config"; then
    echo 'Unexpected storage or swap support' >&2
    exit 1
else
    test "$?" = 1
fi
if [ "${TINUX_MCUPM:-0}" = 1 ]; then
    for symbol in MTK_SCP MTK_TINYSYS_SCP_SUPPORT MTK_SENSOR_SUPPORT \
            MTK_SENSORHUB MTK_SENSORHUB_IIO; do
        grep -Fxq "CONFIG_${symbol}=m" "$out/.config"
    done
fi
if [ "${TINUX_MD_LAB:-0}" = 1 ]; then
    for symbol in SCSI_UFSHCD SCSI_UFS_MEDIATEK MTK_CCCI PM_GENERIC_DOMAINS \
            MTK_SCPSYS_PM_DOMAINS; do
        grep -Fxq "CONFIG_${symbol}=y" "$out/.config"
    done
fi
echo TINUX_CONFIG_CHECKED
kbuild "mediatek/$board.dtb"
blob="$out/$dts/$board.dtb"
for node in ufshci@112b0000 ufsphy@112a0000; do
    test "$(fdtget -t s "$blob" "/soc@0/$node" status)" = "$status"
done
if [ "${TINUX_KEYBOARD_PWM:-0}" = 1 ]; then
    pwm=/soc@0/pwm@11008000
    led=/keyboard-backlight/led-keyboard
    test "$(fdtget -t s "$blob" "$pwm" status)" = okay
    controller=$(fdtget -t u "$blob" "$pwm" phandle)
    test "$(fdtget -t u "$blob" "$led" pwms)" = "$controller 2 50000"
fi
if [ "${TINUX_NATIVE_DRM:-0}" = 1 ]; then
    for node in /chosen/simplefb@fe04f000 /soc@0/display-trigger@14001000; do
        test "$(fdtget -t s "$blob" "$node" status)" = disabled
    done
    for node in dsi-phy@11e50000 syscon@14000000 mutex@14001000 ovl@14002000 \
        dsi@1401a000 smi@1401e000 smi@1e801000 iommu@1e802000; do
        test "$(fdtget -t s "$blob" "/soc@0/$node" status)" = okay
    done
fi
if [ "${TINUX_SENSORS:-0}" = provider ]; then
    for symbol in MTK_SENSOR_SUPPORT MTK_SENSORHUB MTK_SENSORHUB_IIO; do
        grep -Fxq "CONFIG_$symbol=m" "$out/.config"
    done
fi
if [ "${TINUX_SENSORS:-0}" != 0 ]; then
    scp=/scp@1c400000
    test "$(fdtget -t s "$blob" "$scp" compatible)" = mediatek,scp
    test "$(fdtget -t s "$blob" "$scp" status)" = okay
    test "$(fdtget -t s "$blob" "$scp" scp-mem-key)" = \
        mediatek,reserve-memory-scp_share
    if fdtget -l "$blob" / | grep -Fxq scp; then
        echo 'Unexpected duplicate SCP node' >&2
        exit 1
    fi
fi
echo TINUX_DTB_CHECKED
kbuild Image.gz
gzip -t "$out/arch/arm64/boot/Image.gz"
echo TINUX_KERNEL_BUILT
