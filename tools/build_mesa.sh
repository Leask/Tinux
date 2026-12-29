#!/bin/sh
# Private build inside a network-free disposable Debian 13 arm64 guest.
set -eu
test "$(id -u)" != 0
test "$(dpkg --print-architecture)" = arm64
test "$(ls /sys/class/net)" = lo
# Build in a new private directory without traversing any symlinks.
for item in pc xml out pkg debian mesa-26.3.3 tinux-mesa.deb \
    libs ldd.txt depvars; do
    test ! -e "$item" && test ! -L "$item" || exit 1
done
export LC_ALL=C.UTF-8
export PATH="/usr/lib/llvm-19/bin:$PATH"
export CC=clang-19 CXX=clang++-19
export LDFLAGS=-fuse-ld=lld
export SOURCE_DATE_EPOCH=1797811200
umask 022
test "$(stat -c %u .)" = "$(id -u)"
V=26.3.3
dest=/opt/tinux/mesa-$V
mesa_sha=36d5dd6f96244ceb3ab27e93cd20da63c8c57800151d032955d4d7adc81df025
echo "$mesa_sha  mesa.tar.xz" | sha256sum -c -
xml_sha=ea24430b820a4563a7879428d1cdd57afec5f5da13dbde743649d199e9559dbf
echo "$xml_sha  wayland.deb" | sha256sum -c -
tar -xf mesa.tar.xz
dpkg-deb -x wayland.deb xml
# Only protocol definitions. Never install testing packages.
mkdir pc
sed "s|^prefix=.*|prefix=$PWD/xml/usr|" xml/usr/share/pkgconfig/wayland-protocols.pc >pc/wayland-protocols.pc
export PKG_CONFIG_PATH=$PWD/pc
test "$(pkg-config --modversion wayland-protocols)" = 1.50
test -d "$(pkg-config --variable=pkgdatadir wayland-protocols)/stable"
echo TINUX_MESA_CONFIG
meson setup out mesa-$V --prefix="$dest" --libdir=lib \
    --buildtype=release --wrap-mode=nodownload --strip \
    -Dplatforms=x11,wayland -Dglvnd=enabled -Dglx=dri \
    -Degl=enabled -Dgbm=enabled -Dgles2=enabled \
    -Dgallium-drivers=panfrost,llvmpipe,softpipe \
    -Dvulkan-drivers=panfrost -Dgallium-va=disabled \
    -Dllvm=enabled -Dshared-llvm=enabled -Dpanfrost-rust=false
echo TINUX_MESA_COMPILE
ninja -C out -j12
DESTDIR="$PWD/pkg" meson install -C out --no-rebuild
echo TINUX_MESA_INSTALLED
tree=pkg$dest
test -f "$tree/lib/libEGL_mesa.so.0"
test -f "$tree/lib/libgbm.so.1"
test -f "$tree/lib/dri/panfrost_dri.so"
test -f "$tree/lib/dri/panthor_dri.so"
test -f "$tree/lib/dri/swrast_dri.so"
test -f "$tree/lib/libvulkan_panfrost.so"
test -f "$tree/share/glvnd/egl_vendor.d/50_mesa.json"
mkdir -p debian pkg/DEBIAN
cat >debian/control <<'EOF'
Source: tinux-mesa
Maintainer: Tinux project <tinux@localhost>
Section: libs
Priority: optional
Standards-Version: 4.7.0

Package: tinux-mesa
Architecture: arm64
Description: Private opt-in Titan 2 Mesa graphics runtime
EOF
find "$tree/lib" -type f -name '*.so*' -print | sort >libs
private_lib=$PWD/$tree/lib
while read -r obj; do
    LD_LIBRARY_PATH="$private_lib" ldd "$obj" >ldd.txt
    if grep -q 'not found' ldd.txt; then cat ldd.txt; exit 1; fi
done <libs
dpkg-shlibdeps --ignore-missing-info -O -l"$private_lib" $(cat libs) >depvars
deps=$(sed -n 's/^shlibs:Depends=//p' depvars)
test -n "$deps"
echo "Runtime dependencies $deps"
{
    echo 'Package: tinux-mesa'
    echo "Version: $V-1~deb13u1"
    echo 'Architecture: arm64'
    echo 'Section: libs'
    echo 'Priority: optional'
    echo 'Maintainer: Tinux project <tinux@localhost>'
    echo "Depends: $deps"
    echo 'Description: Private opt-in Titan 2 Mesa graphics runtime'
} >pkg/DEBIAN/control
dpkg-deb -Zxz -z3 --root-owner-group --build pkg tinux-mesa.deb
dpkg-deb --info tinux-mesa.deb
echo TINUX_MESA_PACKED
