#!/bin/sh
# Initial enrollment only. Run as root on a clean Debian 13 installation.
# Inputs are the existing login name and a file with one public key.
set -eu
umask 077
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin

test "$(id -u)" = 0
test "$#" = 2
user=$1
key=$2
case "$user" in
    ''|*[!a-z0-9_-]*|-*) exit 2 ;;
esac
test "$(id -u "$user")" = 1000
test -f "$key"
test ! -L "$key"
test "$(stat -c %s "$key")" -lt 1024
test "$(awk 'END { print NR }' "$key")" = 1
grep -Eq '^ssh-ed25519 [A-Za-z0-9+/]{68}$' "$key"
ssh-keygen -l -f "$key" >/dev/null

keys=/etc/ssh/tinux-keys
conf=/etc/ssh/sshd_config.d/00-tinux.conf
stop=/etc/ssh/sshd_not_to_be_run
test -f "$stop"
test ! -L "$stop"
test "$(cat "$stop")" = tinux-enrollment
test ! -e "$keys"
test ! -L "$keys"
test ! -e "$conf"
test ! -L "$conf"
install -d -o root -g root -m 0755 "$keys" /run/sshd
install -o root -g root -m 0644 "$key" "$keys/$user"
cat > "$conf" <<EOF
AllowUsers $user
PermitRootLogin no
AuthenticationMethods publickey
PubkeyAuthentication yes
PubkeyAcceptedAlgorithms ssh-ed25519
AuthorizedKeysFile $keys/%u
AuthorizedKeysCommand none
TrustedUserCAKeys none
PasswordAuthentication no
KbdInteractiveAuthentication no
HostbasedAuthentication no
PermitEmptyPasswords no
EOF
chmod 0644 "$conf"
sshd -t
actual=$(sshd -T -C "user=$user,host=localhost,addr=127.0.0.1")
for rule in "allowusers $user" 'permitrootlogin no' \
    'authenticationmethods publickey' 'pubkeyauthentication yes' \
    'pubkeyacceptedalgorithms ssh-ed25519' \
    "authorizedkeysfile $keys/%u" 'authorizedkeyscommand none' \
    'trustedusercakeys none' 'passwordauthentication no' \
    'kbdinteractiveauthentication no' 'hostbasedauthentication no' \
    'permitemptypasswords no'; do
    printf '%s\n' "$actual" | grep -Fxq "$rule"
done
test "$(printf '%s\n' "$actual" | grep -c '^allowusers ')" = 1
# Caller removes the interlock only after all the other checks pass.
echo TINUX_SSH_ENROLLED
