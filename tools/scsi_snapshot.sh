#!/bin/sh
# Read existing sysfs attributes only. Redirect stdout to private storage.
set -eu
export LC_ALL=C
case "${1:-android}" in
    android)
        dev=/sys/bus/platform/devices/112b0000.ufshci
        node=$(readlink -f "$dev/of_node")
        printf 'NODE %s\n' "$node"
        ;;
    pci) printf 'NODE qemu-pci\n' ;;
    *) exit 2 ;;
esac
cd /sys/class
printf 'TINUX_SCSI_V1\n'
for h in scsi_host/host*; do
    host=$(readlink -f "$h/device")
    printf 'HOST %s %s\n' "${h##*/}" "$host"
done
for s in scsi_device/*; do
    device=$(readlink -f "$s/device")
    read -r type < "$s/device/type"
    printf 'SCSI %s %s %s\n' "${s##*/}" "$device" "$type"
done
for d in block/sd*; do
    name=${d##*/}
    path=$(readlink -f "$d")
    read -r sectors < "$d/size"
    read -r ro < "$d/ro"
    if [ -f "$d/partition" ]; then
        read -r index < "$d/partition"
        read -r start < "$d/start"
        printf 'PART %s %s %s %s %s %s\n' \
            "$name" "$path" "$index" "$start" "$sectors" "$ro"
    else
        read -r bytes < "$d/queue/logical_block_size"
        printf 'DISK %s %s %s %s %s\n' \
            "$name" "$path" "$bytes" "$sectors" "$ro"
    fi
done
printf 'TINUX_SCSI_END\n'
