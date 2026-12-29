# SELinux on encrypted Tinux

## Why the warning appeared

Immediately after disk handoff and before the login prompt, a matching
ARM64 guest printed a warning about opening an SELinux policy up to
`/etc/selinux/default/policy/policy.35`. The kernel supports SELinux
and the initial minimal root had no policy. Both the observed timing
and the handset's kernel and package state matched the reproduction.
This line comes from early userspace. It may be absent from the kernel
message buffer. A broken locale link can produce a different PAM warning
later in login.

The [policy loader](https://github.com/SELinuxProject/selinux/blob/3.8.1/libselinux/src/load_policy.c)
can accept a compatible lower version. The Debian trixie packages in
this test built `policy.34` and the next guest boot loaded the default
policy without the warning. Do not rename the binary to change its
version.

## Upgrading an existing installation

Follow [Debian's SELinux setup guidance](https://wiki.debian.org/SELinux/Setup)
with the Tinux boot path in mind. The disk kernel already has SELinux
active. The Tinux menu has no GRUB configuration. The upgrade left the bootloader alone and labelled both mounted
subvolumes explicitly.

This was a one-time Debian package upgrade on an installed system.
The base image recipe does not yet perform this upgrade. Keep the
Debian default policy in permissive mode for the first tests. It records would-be denials without
blocking them. This stage provides no enforcement guarantee.

Before installing, check for package errors, existing policy or local
customizations and pending relabels. Check the expected LUKS mapping,
the mounted Btrfs root `/@`
and sibling `/@swap` against the installed root marker. They share a
filesystem UUID and have distinct Btrfs root IDs. Device numbers alone
cannot distinguish them. Handle both mounted trees explicitly. Check
the default labels with `matchpathcon` and actual labels with `ls -Z`.
Keep the phone's original partitions unmounted.

On a matching disposable Debian 13 arm64 guest, resolve
`selinux-policy-default` and `auditd` with APT from authenticated trixie
sources. Match the installed packages to the target and skip recommendations.
Review the proposed changes. For this minimal system the complete delta
was six packages. APT selected `libauparse0t64`, `libwrap0`,
`policycoreutils` and `selinux-utils` alongside the two requested packages.
The policy package was `2:2.20250213-13~deb13u1`. Other revisions may
resolve differently. Keep the archives and checksums outside the checkout.

The handset had no network. We checked the transferred archive against
the digest from the trusted builder and verified each package again in
a private staging directory. After installing the reviewed set with
`dpkg -i`, we checked `dpkg --audit`, the default policy binary, the
configuration and the enabled audit service. We left the kernel, boot
menu and disk layout unchanged.

Only after confirming the policy was loaded and permissive did we run
`restorecon -Rx /` and `restorecon -Rx /swap` as root. This writes labels.
A nonzero status or a mismatch from `matchpathcon -V` on the login,
sudo, shadow or systemd files calls for inspection before a reboot.
Do not assume a newly installed policy has moved a running PID 1 into
its final domain.

## How to verify after a reboot

Unlock the disk locally. Watch for the warning between disk handoff and
login. Check USB login is initially off, then follow the
[manual activation steps](usb-login.md#use-the-terminal). With the repository on the target,
run `sh tools/check_selinux.sh` as an ordinary user. It checks the
permissive stage and exits unsuccessfully on a missing policy, an
unexpected PID 1 domain, mismatched critical labels or unavailable
audit service. It is intentionally specific to this Debian policy.
It does not check access decisions or authorize enabling enforcement.

For manual inspection, use these commands in the installed system.

```sh
sestatus
tr -d '\000' </proc/1/attr/current
echo
stat -c '%C %n' / /usr/lib/systemd/systemd /usr/bin/login /usr/bin/sudo
systemctl is-enabled auditd
systemctl is-active auditd
systemctl --failed --no-pager
findmnt -rn -t btrfs -o TARGET,FSROOT
cat /proc/swaps
```

Expect enabled SELinux with the default policy, both modes permissive,
PID 1 in `init_t`, and file types `root_t`, `init_exec_t`, `login_exec_t`
and `sudo_exec_t` respectively. Confirm auditd is enabled and active and
both Btrfs mounts and the swapfile are available. Keep raw audit events,
login details and serial transcripts private.

## Observations

An ARM64 guest upgraded an existing encrypted installation. The first
boot reproduced the warning before the upgrade. PID 1 remained in
`kernel_t` after policy installation and labelling. On the next boot
it entered `init_t` and the warning disappeared. The guest passed sudo,
login and the independent RAM rescue test. The rescue step recorded
zero writes to synthetic UFS. Separate USB loopback tests used a virtual
controller. The read-only check ran as an ordinary user on the encrypted
guest. It rejected the transitional `kernel_t` domain and passed after a
normal login on a subsequent boot. An earlier test tried to use the
system bus in the minimal test target before it was available. Only
run the full check after the normal system has started.

On the standard Titan 2 running Debian 13.8, the package upgrade and
the two labelling passes completed. After a USB-connected reboot the
operator unlocked LUKS, observed no open-policy warning and logged in.
The Mac saw no USB login device before manual activation. After the
operator started the helper and logged in over USB, ordinary user
queries confirmed the default policy, permissive mode, PID 1 in
`init_t`, active auditd, no failed units, LUKS2, both mounts and the
8 GiB swapfile. The handset check used individual queries. The original
fleeting warning was reproduced in the guest, not captured on the phone.

A privileged, read-only count from the current boot's audit files
found four AVC records, all permissive, involving `getty_t` or
`local_login_t` and `tmpfs_t`. Audit reported no lost records at
the time of inspection. A separate kernel buffer sample had nine
permissive denials involving `syslogd_t` or `systemd_pstore_t`. These
sources cover different intervals. Do not sum the counts or treat
them as a complete denial history. The runtime helper had type
`tmpfs_t`, the active serial terminal `user_tty_device_t`, and the
swapfile `default_t`. Review these before any enforcement test.

## What remains before enforcement

- Check PID 1 in `init_t`, the active policy, audit log and failed services.
- Exercise cold disk unlock, local login, sudo, swap, USB login, logout
  and service shutdown. Retain a recovery path independent of normal login.
- Review actual denials and compare the default contexts for `/run/usb`,
  its service, `/dev/ttyGS0` and `/swap/swapfile`. Permissive login
  alone cannot establish that those paths will work under enforcement.
- Decide on narrowly scoped labels and test a disposable enforcing boot
  before considering that mode on a handset. Do not grant blanket access
  to temporary or unlabelled files.
