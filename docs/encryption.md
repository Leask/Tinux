# Encrypted installation lab

Tinux uses one [LUKS2 volume](https://manpages.debian.org/trixie/cryptsetup-bin/cryptsetup-luksFormat.8.en.html) on `userdata`. Linux [dm-crypt](https://docs.kernel.org/admin-guide/device-mapper/dm-crypt.html) exposes the unlocked volume as `/dev/mapper/tinux`. Btrfs on that mapping holds `@` for Debian and home, plus a sibling `@swap` for the 8 GiB swapfile. No LVM or extra GPT entries are needed. Hibernate and resume are disabled.

This is an experimental installer. Formatting the physical partition would destroy Android data. Replacing `boot_a` with its original image afterward cannot undo that. Do not start Android with the new data layout. Keep the independent physical Fastboot path available.

## Credentials and trust

During the first installation the operator chooses a new user name and enters one long passphrase twice on the device. The current early keymap supports printable ASCII. The installer accepts 6 to 256 bytes. It disables echo and uses a private file on tmpfs with no active swap. The disk and account are configured separately.

- Debian's `cryptsetup` creates a LUKS2 keyslot with Argon2id. The disk uses 4096-byte encryption sectors. Normal boots prompt for the passphrase before mounting the root.
- The first local account joins `sudo`. [Debian's chpasswd](https://manpages.debian.org/trixie/passwd/chpasswd.8.en.html) reads the same initial password from a pipe. Root password login remains locked, following [Debian's installer convention](https://www.debian.org/releases/trixie/arm64/ch06s03.en.html). Normal login and sudo still authenticate the user.
- [passwd](https://manpages.debian.org/trixie/passwd/passwd.1.en.html) changes the account password. [cryptsetup luksChangeKey](https://manpages.debian.org/trixie/cryptsetup-bin/cryptsetup-luksChangeKey.8.en.html) changes a disk keyslot. Neither action updates the other. Anyone who learns the shared initial password can also unlock the disk. No passphrase is sent to the Mac. The installer does not create a recovery password or export a header backup.
- Only `userdata` is encrypted. The boot image stays readable and replaceable on an [unlocked bootloader](https://source.android.com/docs/security/features/verifiedboot/device-state). A malicious replacement could capture the passphrase. Never type it into an unexpected boot screen. A lost passphrase or damaged LUKS header can make data inaccessible, even with working USB rescue. The earlier Mac backups do not contain this key.

## Two images

Both use the [manual menu](preflight.md) and a separate swap-disabled RAM rescue kernel. The temporary image highlights USB Rescue. Explicitly selecting the erase entry starts a separate encrypted kernel and PID 1. The permanent image has Debian and USB Rescue, with no installation script or permit. Both original builds require a key. The later [installed GPU menu](graphics.md#installed-boot-menu) adds a countdown for normal boots. The installer stays manual. The Debian kernel and the rescue kernel use different configuration digests.

Before enabling writes, the installer validates the controller, disk geometry, all 77 partitions, five GPT fragments and a saved SHA-256 of one raw block at byte 0 within `userdata`. This enrollment block must be captured from the raw partition, never the decrypted Android mapping. A mismatch aborts. The installer checks for existing signatures, verifies the USB image and obtains a separate one-use permit. The host and the operator must be trusted. The TINUX5 protocol protects against accidentally using a normal rescue sender, and does not authenticate a malicious USB peer.

The host marks a permit spent before sending the final authorization for this boot. The phone verifies both passphrase entries, rechecks the target, then overwrites and verifies the enrollment block before creating LUKS. This first write is already destructive. After interruption, use rescue to establish the current state. Never retry a format automatically.

The read-only [preflight](preflight.md) remains a separate build. On normal encrypted boots, the initramfs starts Debian's udev daemon just before cryptsetup opens the verified LUKS2 target. Device Mapper's [coldplug rules](https://github.com/lvmteam/lvm2/blob/main/udev/10-dm.rules.in) use the activation recorded in `/run/udev` after the handoff to systemd. Without that record the root could mount but systemd timed out waiting for the Btrfs UUID of `/swap`.

The kernel requires clearing the read-only flag on the parent disk as well as the selected partition. The other 76 partition flags stay locked. The privileged initramfs can still access the parent disk during that window. The provisioning chroot only receives the unlocked mapping. These software checks reduce accidental writes. They do not provide hardware write protection. The installer closes the mapping and checks all locks before displaying `TINUX_INSTALL_OK`.

## Correcting input before installation

The phone accepts three attempts for the account name and a separate
three attempts for the passphrase. The counter beside the prompt includes
the first attempt. Use 1–31 characters for the account. Start with a
lowercase ASCII letter and continue with lowercase letters, digits,
underscores or hyphens. Reserved names and names already in the source
user or group database are rejected locally.

Tinux accepts 6–256 printable ASCII characters. This minimum is a local
input policy. Use a longer passphrase when possible. A short numeric PIN
provides little protection against offline guesses. The three attempts
limit setup mistakes in this session only. The disk still uses LUKS2 with
Argon2id, and the installer keeps the system password checks enabled.

Neither entry is displayed. An invalid first entry returns to the first prompt
without asking for confirmation. A mismatch or a control character in
the confirmation clears both entries. Enter both again. Only a matching
pair allows the installer to recheck the layout and enrollment block
and then start overwriting Android data. No further confirmation follows.

| Display | Action |
| --- | --- |
| `Too short`, `Too long`, `printable ASCII only` | Follow the prompt and retype the field. Avoid modifier keys if uncertain about the mapping. |
| `Passphrases do not match` | Start with the first passphrase prompt again. The username is retained. |
| `No attempts left` | The session ends before opening the partition for writes. Do not resend a spent permit. |
| `TINUX_REJECT tty-*`, `*-read`, `account-database`, `source-unmount`, `source-detach` or `key-file` | Stop and investigate terminal, input, source image or RAM errors. They do not consume another input attempt. |
| `TINUX_REJECT enable` or a later stage | Stop. If storage may have changed, use read-only diagnosis. Never retry formatting automatically. |

Corrections happen on the local terminal within one authorized boot.
The Mac never receives typed credentials. Report only the stage or error
message. The earlier build used a single `passphrase` label for multiple
checks. A report from that build cannot identify the underlying cause.

## Hardware boundary

The separate [read-only inspection menu](inspection.md) can test a
synthetic encrypted root without starting it. Keep the normal inventory
path available when the encrypted disk is absent.

In an earlier attempt both images passed offline pack and test-signature checks.
The temporary menu was written to `boot_a` and the original restored
before booting the installer. No installation payload or erase permit
was transmitted. Android returned on A. All sixteen boot-chain hashes,
the vbmeta digest, five GPT regions and the first 4096 bytes of
`userdata` matched their pre-trial values. The unused permit was retired.
That comparison applied only to this early trial.

Later attempts reached local input on the standard Titan 2. The phone
verified the root image and the Mac sent a one-use permit. After the
first rejection, another boot reached the installer USB wait state with
no transfer. That path checks the saved GPT and enrollment block first.
On the subsequent attempt the operator saw `TINUX_REJECT passphrase`
immediately after confirmation. The installed script reaches that label
before enabling writes. The next installation boot rechecked the saved
GPT and enrollment block before the USB handshake.

### Completed handset installer

With the revised prompts, the operator confirmed `TINUX_INSTALL_OK`
on the same phone. This marker is emitted after provisioning, syncing,
unmounting, closing the LUKS mapping and rechecking the write locks.
It establishes that the installer completed. It gives no information
about the passphrase the operator chose or how many attempts they used.

The operator returned to Fastboot using the physical keys. The host
verified the device, slot A, USB location and matching pair again.
Fastboot acknowledged writing the permanent menu to `boot_a` and
rebooting. The partition was not independently read back. Keep a private
copy of that exact image. Its expected volume identifiers are specific
to this installation. Another pair built from the same sources uses new
identifiers. Never run the installer again to diagnose a boot failure.

On the first disk boot the operator unlocked the disk, logged in, and
confirmed hostname `Tinux`, UID 1000, and UID 0 with `sudo id`. The host
sent no RAM root on this boot. The operator noticed a brief message
resembling “can not open” during startup. Its text and source are
unconfirmed. A later difficulty entering a dash merits checking
the modifier mapping in the installed console separately from the
[RAM terminal results](usb.md#handset-terminal-results).

## Default hostname

The builder writes `Tinux` (capital T) to `/etc/hostname` and
`127.0.1.1 Tinux` to `/etc/hosts` in each new root. Both files are
readable by the login account. The local mapping lets sudo resolve
the host with no network. The installer checks the mounted source
before asking for credentials or enabling writes, then checks the
copied root. `TINUX_REJECT hostname` indicates a source check failure.
Check the root build and its manifest offline. Repacking the menu alone
cannot update an old root filesystem. These checks apply to a new
installation. They do not impose a hostname on later disk boots.

Debian's [hostname(5)](https://manpages.debian.org/trixie/systemd/hostname.5.en.html)
recommends lower-case names. Tinux deliberately preserves the capital T.
Check the actual login prompt and kernel hostname when updating systemd.
The lower-case mapper name, file paths and protocol tags are independent
of the system hostname.

## Delay before the disk passphrase

On a standard 512 GB Titan 2, the long pause was between the second
`TINUX_UFS_OK` and `TINUX_GPT_MATCH`. On one boot all three UFS disks
appeared within 1.24 seconds. The encrypted initramfs started at 1.51 s
and the first Btrfs scan occurred at 104.84 s. This interval includes
manual passphrase entry and key derivation. Debian userspace took
another 2.26 s.

The base initrd used klibc dd. In the [klibc 2.0.14 source archive](https://deb.debian.org/debian/pool/main/k/klibc/klibc_2.0.14.orig.tar.xz),
`usr/utils/dd.c` advances one block per seek in `skip_blocks`. Reading
the two backup GPT ranges separately required nearly 250 million seeks
on this model. Only nine blocks of 4096 bytes are checked in total.
Small disk read counters can coexist with a long wait.

An ARM64 QEMU comparison used a read-only sparse device of matching
capacity, with five synthetic fragments at the same offsets. We used
the original initrd executable and GNU dd from Debian coreutils 9.7-3.
Both readers returned the expected lengths and digests and increased
the block counter by 256 sectors each, including read-ahead. The
original took 33.91 s and GNU dd about 0.02 s, measured with
`/proc/uptime` at 0.01 s resolution. These times apply to the guest.

For encrypted menus the builder exports Debian's ARM64 `/usr/bin/dd`
and its dependencies in `crypto.tar`. The initramfs installs the reader
as `/tinux-gpt-dd`. Only the bounded reads in `match_blocks` use it.
The five exact size and SHA-256 comparisons still run before write access.
The installer retains its original one-block write helper. The update
does not change the rescue receiver, LUKS keys, installed filesystem or
slot selection. It does not address unrelated older preflight images.

After a normal boot, compare `tinux: GPT begin` and `tinux: GPT end`
in the kernel log. The difference excludes key entry and includes
partition discovery and fragment verification. If the markers are
missing, report the gap as unmeasured. Do not publish raw boot logs.

### Measured on the installed phone

The updated encrypted menus passed the nine standard QEMU scenarios.
A separate encrypted guest booted with the Debian SELinux policy,
passed the ordinary login and sudo checks, then started RAM rescue.
The ARM64 reader and the other 17 files in the test archive matched
the dependency list and file digests from the Debian source root.

We checked two copies of the prior USB menu and verified both boot
image signatures offline. Only the device script changed in the disk
extension and the dedicated reader was added. Fastboot acknowledged
writing `boot_a` and rebooting. We did not independently read the
partition back. The operator reported that the pre-unlock pause was
gone. After login the Mac reached a normal shell over USB.

| Observation | Prior boot | Updated boot |
| --- | ---: | ---: |
| First Btrfs scan after kernel start | 104.839 s | 14.839 s |
| Kernel and early userspace, including local unlock | 104.974 s | 14.941 s |
| Debian userspace | 2.264 s | 2.316 s |
| Total reported by systemd | 107.239 s | 17.257 s |

The new markers were at 2.690367 s and 2.878655 s, spanning 0.188288 s.
The previous image had no equivalent markers. The two totals are single
observations with different human input times. Neither includes the
boot menu. The new boot retained SELinux in permissive mode with PID 1
in `init_t`, active auditd, the encrypted root and swap subvolumes, the
8 GiB swapfile and zero failed units. No Android partition was mounted.

## Reproduce the guest checks

Use the [preflight toolchain](preflight.md#reproduce-on-apple-silicon)
with the virtual loader and the **encrypted** disk kernel and config.
The inventory receiver needs its own rescue kernel, config and compressed
root. Keep these separate from the encrypted installation root. Build
that root in an ARM64 Debian guest using `TINUX_ROOT_PROFILE=encrypted`
with `tools/build_rootfs.sh`. Keep its package list and `crypto.tar`.
Hash the raw ext4 and its gzip stream separately. The installer expects
the complete 1 GiB root. Retain the hashes of each pinned input from
the build, outside Git. Do not calculate fresh expected values from
untrusted files.

Use the [static ARM64 build flags](usb.md#offline-build) for
`tools/tty_setup.c` and `tools/ufs_guard.c`. Use `-DTINUX_TARGET=2`
for the virtual disk guard. The physical guard uses a different profile.
The rescue lock helper is the separate inventory-only build. Check the
available arguments with `python3.11 -I -B tests/crypt_qemu.py --help`.

The example uses Bash. Supply the private paths and their recorded
SHA-256 values. Each invocation creates its own output directory, GPT,
blank test disks, enrollment block and disposable account. No phone,
production permit or real partition data is needed.

```bash
set -eu
umask 077
run_tinux_guest() {
    python3.11 -I -B tests/crypt_qemu.py "$@" \
        --loader "$VIRTUAL_LOADER" --packer "$PACKER" \
        --kernel "$KERNEL_GZ" --kernel-sha256 "$KERNEL_GZ_SHA256" \
        --config "$CONFIG" --config-sha256 "$CONFIG_SHA256" \
        --initrd "$INITRD" --initrd-sha256 "$INITRD_SHA256" \
        --helpers "$HELPERS" --helpers-sha256 "$HELPERS_SHA256" \
        --lock "$LOCK" --lock-sha256 "$LOCK_SHA256" \
        --wire "$WIRE" --wire-sha256 "$WIRE_SHA256" \
        --root-sha256 "$ROOT_SHA256" \
        --disk-kernel "$DISK_GZ" --disk-kernel-sha256 "$DISK_GZ_SHA256" \
        --disk-config "$DISK_CONFIG" --disk-config-sha256 "$DISK_CONFIG_SHA256" \
        --setup "$SETUP" --setup-sha256 "$SETUP_SHA256" \
        --window "$WINDOW" --window-sha256 "$WINDOW_SHA256" \
        --crypto "$CRYPTO" --crypto-sha256 "$CRYPTO_SHA256" \
        --install-wire "$INSTALL_WIRE" --install-wire-sha256 "$INSTALL_WIRE_SHA256" \
        --install-root-sha256 "$INSTALL_ROOT_SHA256"
}
run_tinux_guest "$WORK/full"
run_tinux_guest "$WORK/console" --console
run_tinux_guest "$WORK/interrupt" --interrupt
```

The normal run expects nine boots. Console mode exercises ordinary getty
and sudo in two boots. Interruption mode exercises four boots. The USB
installation protocol uses a virtual serial channel. Rescue uses a
simulated gadget. Inspect failures in the private output folder before
trying again with a new directory.

For an optional negative control, use a **known old** encrypted root
with lower-case `tinux` and its own recorded wire and raw hashes in the
three `INSTALL_*` variables. Run
`run_tinux_guest "$WORK/old-root" --old-root` in a subshell so the
old input variables stay isolated. Expect one rejection before the username prompt
and zero media writes. Keep all other inputs current.

## Check an existing board pair

For an authorized local code review, use a complete private **board**
output tree. Its root contains `rescue/receiver.img`, `disk/` and
`install/`. Each role needs `initrd` and `menu.img`. The following
check also requires both wrapped `boot.img` files. Use independently
verified board inputs. No keys, permits, connected devices or network
access are needed.

```sh
python3.11 -I -B tools/check_crypt_pair.py \
    --pair "$PAIR" --loader "$BOARD_LOADER" --stock "$STOCK_BOOT" \
    --kernel "$BOARD_RESCUE_GZ" --disk-kernel "$DISK_GZ" \
    --dtb "$BOARD_DTB" --signed
```

The checker compares the common rescue prefix, both encrypted archives,
the six shell scripts, shared disk identity and installer-only entries.
It unpacks each menu and compares its kernel, DTB, menu configuration
and initramfs bytes. It also checks that each wrapper starts with the
expected menu payload. Omit `--signed` only for an unsigned build.
The checker does not authenticate AVB signatures, validate the trust
of supplied inputs, verify a root payload or determine if an installation
is authorized. Validate signatures and root digests separately.

If the checker detects a stale script, keep the old pair out of service.
Do not copy individual files across sets. Keep the prior receipt for
comparison. The archived board pair from the stopped attempt had a
valid test signature but lacked the local hostname correction. Its
replacement was checked offline with the prior permit retired. Neither
set is a release image.

## Observed results

Four synthetic UFS sets exercised sixteen boots. The terminal used
a random six-character credential for each set and exercised the
five-character rejection during installation. The test harness checked that it
did not occur in the captured guest output.

| Test | Observation |
| --- | --- |
| Previous installation root | Rejected at `hostname` before the username prompt, zero media writes |
| Incorrect permit or three mismatched confirmations | No media writes. Three mismatches left the enrollment block intact and never opened the write window. |
| Install after corrections | A reserved username, a short passphrase and a mismatch were corrected under one permit. One write window, LUKS signature, two Btrfs subvolumes, locked root, sudo account, disks sealed again. |
| Retry or incorrect disk passphrase | No media writes and no root handoff |
| Interactive login | Debian serial getty displayed `Tinux login:` and accepted the first account. The shell reported UID 1000 and sudo authenticated a normal poweroff offline. |
| Two disk boots | Both reported hostname `Tinux`, resolved it from local files, authenticated sudo and activated the 8 GiB swapfile. The machine ID persisted. |
| Rescue from each menu | Debian in RAM returned `INVENTORY_OK` with no media writes |
| Abrupt stop immediately after LUKS opened | The original enrollment block changed. Repeating installation failed closed. Both rescue menus reached inventory with no further writes |

The two roots for this replay came from verified copies of earlier Debian
builds. An offline ARM64 guest applied the hostname section of the builder
to each copy, checked ext4 before and after, and read back the files on
a read-only mount. This replay did not repeat package acquisition.

The harness checks the write locations in complete traces and hashes
the protected bytes before and after each run. The interrupted trace
may be incomplete. These tests do not demonstrate power-loss durability
on a phone. The two automated disk boots use a transient test service. A separate
console run uses Debian's ordinary serial getty without that service.
These checks do not cover the handset keypad at the LUKS prompt or
the phone's installer USB transport. An inventory result alone does not establish
that encrypted files can be repaired or recovered.

With the same input arguments, add `--interrupt` for the interrupted
case or `--console` to exercise login and sudo via getty. Choose a fresh
output directory for each run. Do not use a real
disk as a fixture. Do not copy any generated key material, archives,
logs or device data into this repository.
