#!/bin/sh
# Run on the installed system as an ordinary user after reboot.
# No policy changes, credentials, audit records or device IDs.
set -eu
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin

check() {
    label=$1
    shift
    if ! "$@"; then
        echo "Review $label" >&2
        exit 1
    fi
}

check 'SELinux mount' test -r /sys/fs/selinux/enforce
check 'loaded policy' test -e /sys/fs/selinux/class/process
check 'permissive mode' test "$(getenforce)" = Permissive
check 'configured mode' grep -Fxq SELINUX=permissive /etc/selinux/config
check 'configured policy' grep -Fxq SELINUXTYPE=default /etc/selinux/config
status=$(sestatus)
check 'active policy name' grep -Eq '^Loaded policy name: +default$' <<EOF
$status
EOF
pid1=$(tr -d '\000' </proc/1/attr/current)
check 'PID 1 context' grep -q ':init_t:' <<EOF
$pid1
EOF
echo 'SELinux default policy loaded in permissive mode, PID 1 in init_t'

check_type() {
    actual=$(stat -c %C "$1")
    case "$actual" in
        *:object_r:"$2":*) ;;
        *) echo "Review label for $1" >&2; exit 1 ;;
    esac
}

check_type / root_t
check_type /usr/lib/systemd/systemd init_exec_t
check_type /usr/bin/login login_exec_t
check_type /usr/bin/sudo sudo_exec_t
check 'auditd startup' test "$(systemctl is-enabled auditd)" = enabled
check 'auditd service' systemctl is-active --quiet auditd
echo 'Login and system labels match, auditd enabled and active'
