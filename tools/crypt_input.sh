#!/bin/sh
# Sourced only by the installer. PID 1 supplies LC_ALL=C, umask 077,
# the private tmpfs working directory, and the shutdown exit trap.
set -eu
set +x

input_error() {
    step=$1
    printf '%s\n' "$2"
    if [ "$attempt" = 3 ]; then
        echo 'No attempts left. Stopping before any disk write.'
        exit 1
    fi
}

ask_account() {
    step=account-database
    test -s "$1/etc/passwd"
    test -s "$1/etc/group"
    echo 'Username: 1-31 characters. Start with a-z, then use a-z, 0-9, _ or -.'
    for attempt in 1 2 3; do
        step=username-read
        printf '[%s/3] New username: ' "$attempt"
        IFS= read -r account
        case "$account" in
            ''|[!a-z]*|*[!a-z0-9_-]*)
                input_error username-format \
                    'Use 1-31 characters. Start with a-z. Only a-z, 0-9, _ and -.'
                continue ;;
            root|sudo|admin|users|staff|nobody)
                input_error username-reserved 'This username is reserved.'
                continue ;;
        esac
        if [ "${#account}" -gt 31 ]; then
            input_error username-length 'Too long. Use at most 31 characters.'
            continue
        fi
        step=account-database
        for file in passwd group; do
            if grep -q "^${account}:" "$1/etc/$file"; then
                input_error username-taken 'Name already in use. Choose another.'
                continue 2
            else
                test "$?" = 1
            fi
        done
        return 0
    done
    exit 1
}

input_abort() {
    trap - 0 HUP INT TERM
    unset first second
    stty "$settings" || step=tty-restore
    shutdown
}

ask_passphrase() {
    min_chars=6
    max_chars=256
    step=tty-save
    settings=$(stty -g)
    trap input_abort 0 HUP INT TERM
    step=tty-hide
    stty icanon -ixon icrnl -igncr -inlcr -echo -echonl
    printf 'Disk and login: %s-%s printable ASCII characters. Input is hidden.\n' \
        "$min_chars" "$max_chars"
    echo 'Prefer a longer passphrase. Avoid short numeric PINs.'
    echo 'Matching entries will ERASE Android userdata and start installation.'
    matched=no
    for attempt in 1 2 3; do
        unset first second
        step=passphrase-read
        printf '[%s/3] New disk passphrase: ' "$attempt"
        IFS= read -r first
        printf '\n'
        case "$first" in
            *[![:print:]]*)
                input_error passphrase-characters 'Use printable ASCII only.'
                continue ;;
        esac
        if [ "${#first}" -lt "$min_chars" ]; then
            input_error passphrase-short \
                "Too short. Use at least $min_chars characters."
            continue
        fi
        if [ "${#first}" -gt "$max_chars" ]; then
            input_error passphrase-long \
                "Too long. Use at most $max_chars characters."
            continue
        fi
        step=confirmation-read
        printf 'Confirm disk passphrase: '
        IFS= read -r second
        printf '\n'
        case "$second" in
            *[![:print:]]*)
                input_error confirmation-characters \
                    'Confirmation must use printable ASCII only.'
                continue ;;
            "$first") matched=yes; break ;;
            *)
                input_error passphrase-mismatch \
                    'Passphrases do not match. Enter both again.' ;;
        esac
    done
    test "$matched" = yes
    unset second
    step=tty-restore
    stty "$settings"
    trap - HUP INT TERM
    trap shutdown 0
    step=key-file
    test ! -e disk-key
    (set -C; printf '%s' "$first" > disk-key)
    unset first
}
