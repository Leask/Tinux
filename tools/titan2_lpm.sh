#!/bin/sh
# Read only the two MT6878 LPM records. Also embedded in the RAM trial.
set -eu
export LC_ALL=C
test "$#" = 2 || test "$#" = 3
entry=$1
wake=$2

field() {
    # Keep the entire value, including multiple subsystem requests.
    test "$(grep -cE "^$2([[:space:]]|$)" "$1")" = 1 || return 1
    record=$(grep -E "^$2 .+" "$1") || return 1
    printf '%s\n' "${record#* }"
}

number() {
    value=$(field "$1" "$2") || return 1
    # Validate canonical decimal before feeding any sysfs data to $((...)).
    printf '%s\n' "$value" | grep -Eq '^(0|[1-9][0-9]{0,9})$' || return 1
    test "$value" -le 4294967295 || return 1
    printf '%s\n' "$value"
}

percent() {
    # Work in hundredths of a percent on the 64-bit target.
    ratio=$((10000 * $1 / total))
    printf '%d.%02d' "$((ratio / 100))" "$((ratio % 100))"
}

seq=$(number "$entry" seq)
test "$seq" -gt 0
test "$seq" = "$(number "$wake" seq)"
if [ "$#" = 3 ]; then test "$seq" = "$3"; fi
test "$(number "$wake" abort_reason)" = 0
path=$(field "$wake" bl31_path)
before=$(field "$entry" requests)
software=$(field "$entry" sw_requests)
after=$(field "$wake" requests)
sources=$(field "$wake" sources)
total=$(number "$wake" timer_out)
ms=$(number "$wake" slept_ms)
clock=$(number "$wake" 26m_off_ticks)
core=$(number "$wake" vcore_off_ticks)
deepest=$(number "$wake" deepest)
test "$total" -gt 0
test "$ms" = "$((total * 1000 / 32768))"
test "$clock" -le "$total"
test "$core" -le "$total"
test "$deepest" -le 1
printf 'seq %s bl31_path %s\n' "$seq" "$path"
printf 'entry_requests %s\nentry_sw %s\n' "$before" "$software"
printf 'wake_requests %s\nsources %s\n' "$after" "$sources"
printf 'timer_out %s slept_ms %s\n' "$total" "$ms"
printf '26m_off_ticks %s (%s%%)\n' "$clock" "$(percent "$clock")"
printf 'vcore_off_ticks %s (%s%%)\n' "$core" "$(percent "$core")"
printf 'deepest %s\n' "$deepest"
# An idle path is diagnostic evidence but cannot qualify this comparison.
test "$path" = suspend
