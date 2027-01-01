#!/bin/sh
# Offline checks for a Git checkout, independent of the phone and QEMU.
set -eu
cd "$(dirname "$0")/.."

python3 -I -B tools/check_index.py
git diff --cached --check
for file in tools/*.sh tests/*.sh; do
    case "$file" in
        tools/tty_guest.sh) bash -n "$file" ;;
        *) sh -n "$file" ;;
    esac
done
if [ "$(uname -s)" = Linux ]; then
    cc -std=c11 -Wall -Wextra -Werror -fsyntax-only tools/tty_setup.c \
        tools/ufs_guard.c tools/titan2_md_init.c
    cc -std=c11 -Wall -Wextra -Werror -DTINUX_UFS_LAB -fsyntax-only \
        tools/ufs_guard.c
    cc -std=c11 -Wall -Wextra -Werror -DTINUX_PREFLIGHT -fsyntax-only \
        tools/ufs_guard.c
    for profile in 1 2; do
        cc -std=c11 -Wall -Wextra -Werror -DTINUX_TARGET=$profile \
            -fsyntax-only tools/ufs_guard.c
    done
fi
python3 -I -B -m unittest discover -s tests -v
