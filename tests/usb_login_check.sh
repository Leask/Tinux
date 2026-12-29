#!/bin/sh
# Disposable QEMU snapshot only. Never log the simulated terminal stream.
set -eu
set +x
exec >/dev/ttyAMA0 2>&1
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
test "$(ls /sys/class/udc)" = dummy_udc.0
grep -Fzxq linux,dummy-virt /sys/firmware/devicetree/base/compatible
test "$(findmnt -n -M / -o SOURCE)" = /dev/vda
echo TINUX_DUMMY_ONLY
test -x /run/usb
test ! -c /dev/ttyGS0
test ! -c /dev/ttyACM0
test "$(systemctl is-enabled tinux-usb)" = static
if systemctl is-active --quiet tinux-usb; then exit 1; fi
echo TINUX_DEFAULT_OFF
test "$(stat -c %u:%a /run/usb)" = 0:700
useradd -m -s /bin/bash testonly
key=$(od -An -N20 -tx1 /dev/urandom | tr -d ' \n')
test "${#key}" = 40
printf 'testonly:%s\n' "$key" | chpasswd
/run/usb
for n in $(seq 1 80); do
    if test -c /dev/ttyACM0; then break; fi
    sleep 0.05
done
test -c /dev/ttyGS0
test -c /dev/ttyACM0
echo ACM_CONNECTED
exec 3<>/dev/ttyACM0
stty raw -echo -ixon -ixoff 115200 <&3
cat <&3 >>/run/output &
reader=$!
wait_for() {
    for try in $(seq 1 100); do
        if grep -Fqi "$1" /run/output; then return 0; fi
        sleep 0.1
    done
    return 1
}
sleep 1
printf '\r' >&3
wait_for 'login:'
echo NORMAL_LOGIN_PROMPT
printf 'testonly\r' >&3
wait_for 'Password'
echo PASSWORD_REQUESTED
printf '%s\r' "$key" >&3
sleep 2
printf 'echo CHECK-$(id -u)-$(tty)\r' >&3
wait_for 'CHECK-1000-/dev/ttyGS0'
if grep -q "$key" /run/output; then exit 1; fi
unset key
echo TINUX_REMOTE_UID_OK
: > /run/output
printf 'exit\r' >&3
wait_for 'login:'
echo TINUX_LOGOUT_OK
kill "$reader" 2>/dev/null || :
exec 3>&-
/run/usb off
test ! -e /dev/ttyGS0
test ! -d /sys/kernel/config/usb_gadget/tinux-login
if systemctl is-active --quiet serial-getty@ttyGS0; then exit 1; fi
echo TINUX_OFF
/run/usb on
sleep 1
test -c /dev/ttyGS0
systemctl is-active serial-getty@ttyGS0
echo TINUX_ON
/run/usb off
/run/usb off
mkdir /sys/kernel/config/usb_gadget/foreign
if /run/usb; then exit 1; fi
test -d /sys/kernel/config/usb_gadget/foreign
test ! -c /dev/ttyGS0
rmdir /sys/kernel/config/usb_gadget/foreign
echo TINUX_FOREIGN_OK
echo SERIAL_CLEAN
