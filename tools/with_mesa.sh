#!/bin/sh
# Select the private build for one unprivileged process and its children.
set -eu
if [ "$#" -eq 0 ] || [ "$(id -u)" = 0 ]; then
    echo 'Usage as a regular user: sh tools/with_mesa.sh PROGRAM [ARG ...]' >&2
    exit 2
fi
root=/opt/tinux/mesa-26.3.3
test -r "$root/lib/libgbm.so.1"
test -r "$root/lib/libEGL_mesa.so.0"
test -r "$root/lib/dri/panthor_dri.so"
test -r "$root/lib/dri/swrast_dri.so"
egl=$root/share/glvnd/egl_vendor.d/50_mesa.json
vk=$root/share/vulkan/icd.d/panfrost_icd.aarch64.json
test -r "$egl" && test -r "$vk" || exit 1
export LD_LIBRARY_PATH=$root/lib
export LIBGL_DRIVERS_PATH=$root/lib/dri
export __EGL_VENDOR_LIBRARY_FILENAMES=$egl
export VK_DRIVER_FILES=$vk
exec "$@"
