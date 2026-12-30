#!/bin/sh
# Disposable source checkout only. No installation or phone operations.
set -eu
test "$#" = 1
test "$(id -u)" != 0
cd "$1/drivers/soc/mediatek/sensorhub"
tx=sensorhub/transceiver.c
iio=iio/mtk-hf-iio.c
tx_sha=cd5cdb0f6202784a8dbad4b7582cec412c44acab6660600519a77349209f83b3
iio_sha=e6bd7e1ebc8998bb092ac3f414c32b80b00934bebd0ca573ee905a54ea430334
printf '%s  %s\n' "$tx_sha" "$tx" "$iio_sha" "$iio" | sha256sum -c -
# The SCP device gets registered at device_initcall_sync (6s). Delay
# its consumer to level 7 and the IIO bridge to 7s. QEMU virt has no
# SCP. It must return before allocating resources or registering IPIs.
sed -i '
    /^#include "ready.h"$/i #include "scp.h"
    /^static int __init transceiver_init(void)$/,/^}$/ {
        /mutex_init(\&dev->enable_lock);/i\
\    if (!READ_ONCE(scp_ipidev.ipi_inited))\
\        return -ENODEV;
    }
    s/^module_init(transceiver_init);$/late_initcall(transceiver_init);/
' "$tx"
sed -i 's/^module_init(hf_iio_init);$/late_initcall_sync(hf_iio_init);/' "$iio"
grep -Fxq 'late_initcall(transceiver_init);' "$tx"
grep -Fq 'if (!READ_ONCE(scp_ipidev.ipi_inited))' "$tx"
grep -Fxq 'late_initcall_sync(hf_iio_init);' "$iio"
