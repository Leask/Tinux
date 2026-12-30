#!/bin/sh
# Inside a disposable Debian 13 ARM64 guest only. Never install the output.
set -eu
test "$(id -u)" != 0
test "$#" = 2
test "$(dpkg --print-architecture)" = arm64
test "$(ls /sys/class/net)" = lo
export LC_ALL=C
umask 077
mm=$(realpath "$1")
tools=$(realpath "$2")
printf '%s  %s\n' \
    cd3ebc1c69753dca84ca5e10103edde53df80dbaeb52bcb2b041ec13df808c00 \
    "$mm" \
    71a8011a8f9d383570b448bb44b3a2873a66f17d97c527259adae653cb333d14 \
    "$tools" | sha256sum -c -
mkdir mm
cd mm
tar -xzf "$mm" --strip-components=1
patch=tools/mm-titan2/mm-mtk-ccci.patch
prefix=titan2-tools-fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2
tar -xOf "$tools" "$prefix/$patch" > plugin.patch
git apply --check plugin.patch
git apply plugin.patch
# The pinned test fixture uses 0x01 followed by ASCII 00101.
# Its full dump includes the first four bytes. Keep masking tests intact.
fixture=src/plugins/mtk-ccci/tests/test-mipc-proto.c
test "$(grep -Fc 'memcpy (block + 1, "00101", 5);' "$fixture")" -ge 1
test "$(grep -Fc '8106/4=01323530' "$fixture")" = 1
sed -i 's/8106\/4=01323530/8106\/4=01303031/' "$fixture"
# The raw APN bytes in tlv_ex still encode a different 17-byte example.
# Match the anonymized string used by both the parser and builder tests.
python3 -IB - "$fixture" <<'APN'
from pathlib import Path
import sys
path = Path(sys.argv[1])
text = path.read_text()
raw = "', 't', 'e',\n    'l', 'e', '2', '.', 'r', 'u', 0, 0, 0,"
fixed = "', 'c', 'a',\n    'r', 'r', 'i', 'e', 'r', '1', 0, 0, 0,"
assert text.count('internet.carrier1') == 2 and text.count(raw) == 1
path.write_text(text.replace(raw, fixed))
APN
meson setup build --wrap-mode=nodownload --prefix=/usr \
    --sharedstatedir=/var/lib -Dudevdir=/usr/lib/udev \
    -Dplugin_mtk_ccci=enabled -Dbuiltin_plugins=false \
    -Dtests=true -Dpolkit=strict -Dman=false -Dgtk_doc=false \
    -Dintrospection=false -Dvapi=false -Dbash_completion=false \
    -Dqmi=false -Dqrtr=false -Dmbim=false
meson compile -C build -j 6
test -f build/src/plugins/libmm-plugin-mtk-ccci.so
test -x build/src/ModemManager
meson test -C build --list | grep -E 'mtk-ccci|udev-rules'
meson test -C build --timeout-multiplier 5 --print-errorlogs 'test-plugin-mtk-ccci*' test-udev-rules
test -f build/meson-logs/testlog.json
python3 -IB - <<'CHECK'
import json
from pathlib import Path
results = [json.loads(line) for line in
           Path('build/meson-logs/testlog.json').read_text().splitlines()]
names = [item['name'].split()[-1] for item in results]
expected = {'', '-port-mipc', '-dual-sim', '-sms-poll', '-sms-ready',
            '-bearer-mipc', '-dual-modem', '-modem'}
assert all('test-plugin-mtk-ccci' + s in names for s in expected)
assert names.count('test-udev-rules') == 2
assert all(r['result'] == 'OK' for r in results)
for r in results:
    print(r['name'], sum(l.startswith('ok ') for l in r.get('stdout', '').splitlines()))
CHECK
