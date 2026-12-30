#!/bin/sh
# Offline ELF evidence from verified V01.00.14 modules. Never load a module.
set -eu
export LC_ALL=C
if [ "$#" -ne 2 ]; then
    echo 'Usage: sh ccci_ufs.sh ccci_md_all.ko ufs-mediatek-dbg.ko' >&2
    exit 2
fi
for obj in "$@"; do
    test -f "$obj" && test ! -L "$obj" || exit 1
    header=$(readelf -h -- "$obj")
    printf '%s\n' "$header" | grep -Eq 'Machine: +AArch64$'
    printf '%s\n' "$header" | grep -Eq 'Type: +REL '
done

# Check both ends. A matching string by itself could be a log message.
consumer=$(readelf -Ws -- "$1")
provider=$(readelf -Ws -- "$2")
printf '%s\n' "$consumer" | awk '
    $7 != "UND" && $8 == "ccci_ufs_io_operate" { handler++ }
    $7 == "UND" && $8 == "ufs_mtk_cali_hold" { hold++ }
    $7 == "UND" && $8 == "ufs_mtk_cali_release" { release++ }
    END { exit !(handler == 1 && hold == 1 && release == 1) }
'
printf '%s\n' "$provider" | awk '
    $7 != "UND" && $8 == "ufs_mtk_cali_hold" { hold++ }
    $7 != "UND" && $8 == "ufs_mtk_cali_release" { release++ }
    $7 != "UND" && $8 == "__ksymtab_ufs_mtk_cali_hold" { export_h++ }
    $7 != "UND" && $8 == "__ksymtab_ufs_mtk_cali_release" { export_r++ }
    END { exit !(hold == 1 && release == 1 && export_h == 1 && export_r == 1) }
'
echo 'CCCI imports and UFS exports verified.'
