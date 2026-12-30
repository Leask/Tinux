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

# Pin the call sites on this release, including the two cleanup arguments.
# Use GNU AArch64 instruction aliases and relocation names, not addresses.
dump=$(objdump -dr -- "$1")
printf '%s\n' "$dump" | awk '
    /^[0-9a-f]+ <[^>]+>:/ {
        caller = $2
        prev_zero = zero = call = 0
        idle_flags = arg0 = arg1 = 0
        next
    }
    $1 ~ /^[0-9a-f]+:$/ && $2 ~ /^[0-9a-f]+$/ {
        # RPM_GET_PUT in w1, then form the device argument in x0.
        idle_flags = arg0
        arg0 = arg1 && $3 == "add" && $4 == "x0,"
        arg1 = $3 == "mov" && $4 == "w1," && $5 == "#0x4"
        prev_zero = zero
        zero = ($3 == "mov" && $4 == "w0," && $5 == "wzr")
        call = ($3 == "bl") ? $1 : ""
        next
    }
    $2 == "R_AARCH64_CALL26" && $1 == call {
        if (caller == "<md_cd_power_off>:" && $3 == "__pm_runtime_idle" &&
                idle_flags) idle++
        if ($3 == "ccci_ufs_io_operate") {
            total++
            if (caller == "<rpc_msg_handler>:") rpc++
            if (caller == "<md_cd_power_off>:" && prev_zero && idle == 1) off++
            if (caller == "<fsm_routine_exception>:" && prev_zero) fault++
        }
        if (caller == "<ccci_ufs_io_operate>:") {
            if ($3 == "ufs_mtk_cali_hold") hold++
            if ($3 == "ufs_mtk_cali_release") release++
        }
    }
    END {
        exit !(total == 3 && rpc == 1 && off == 1 && fault == 1 &&
               idle == 1 && hold == 1 && release == 1)
    }
'
echo 'CCCI call sites verified.'
