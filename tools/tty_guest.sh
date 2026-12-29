#!/bin/bash
# Executed on tty1 as the unprivileged, disposable console user.
set -euo pipefail
umask 077
[[ $(id -u) == 65534 && $(tty) == /dev/tty1 ]]
[[ -t 1 && -t 2 && $(cat /sys/class/tty/tty0/active) == tty1 ]]
[[ $(pwd) == /run/tinux-guest ]]
grep -Eq '^NoNewPrivs:[[:space:]]+1$' /proc/self/status
stty sane
printf '\033[2J\033[H'
printf '    TINUX    /    DEBIAN 13    /    ARM64\n\n'
printf '    Local terminal on tty1. RAM only. No saved files.\n'
printf '    %s\n\n' "$(cat /run/tinux-layout)"
printf '    Press the indicated key. Enter skips a test.\n'
printf '    Hold modifiers until the letter is pressed.\n\n'
mkdir LOCAL

check_key() {
    local name=$1 hint=$2 wanted=$3 key='' tail=''
    printf '    %-22s' "$hint"
    mkdir "ASK_$name"
    if IFS= read -r -s -t 25 -n 1 key; then
        if [[ $key == $'\e' ]]; then
            IFS= read -r -s -t 1 -n 2 tail || :
            key+=$tail
        fi
    fi
    if [[ $key == "$wanted" ]]; then
        printf 'OK\n'
        mkdir "OK_$name"
    else
        printf 'not confirmed\n'
        mkdir "MISS_$name"
    fi
    sleep 0.6
}

check_key T 'T' t
check_key SHIFT 'Shift + T' T
check_key ALT 'Alt + Q   (1)' 1
check_key SYM 'Sym + F   (/)' /
check_key LEFT 'Alt + H   (left)' $'\e[D'
stty sane
printf '\n    Tinux RAM shell. Try: id   pwd   uname   date\n'
printf '    Alt or Sym + H/J/K/L = left/down/up/right\n'
printf '    F slash, D dash, G tab, Q through P digits. Fn = Ctrl.\n'
printf '    Type exit to power off. Session limit 9.5 minutes.\n\n'
export TERM=linux HISTFILE=/dev/null HISTSIZE=0 HISTFILESIZE=0
export PS1='tinux:\w\$ '
# Record that the first prompt ran, never the command line.
export PROMPT_COMMAND='mkdir -p /run/tinux-guest/PROMPT; unset PROMPT_COMMAND'
exec /bin/bash --noprofile --norc +o history -i
