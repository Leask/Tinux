# Encrypted installation lab

Tinux uses one [LUKS2 volume](https://manpages.debian.org/trixie/cryptsetup-bin/cryptsetup-luksFormat.8.en.html) on `userdata`. Linux [dm-crypt](https://docs.kernel.org/admin-guide/device-mapper/dm-crypt.html) exposes the unlocked volume as `/dev/mapper/tinux`. Btrfs on that mapping holds `@` for Debian and home, plus a sibling `@swap` for the 8 GiB swapfile. No LVM or extra GPT entries are needed. Hibernate and resume are disabled.

This is an experimental installer. Formatting the physical partition would destroy Android data. Replacing `boot_a` with its original image afterward cannot undo that. Do not start Android with the new data layout. Keep the independent physical Fastboot path available.

## Credentials and trust

During the first installation the operator chooses a new user name and enters one long passphrase twice on the device. The current early keymap supports printable ASCII. The installer accepts 12 to 256 bytes. It disables echo and uses a private file on tmpfs with no active swap. The disk and account are configured separately.

- Debian's `cryptsetup` creates a LUKS2 keyslot with Argon2id. The disk uses 4096-byte encryption sectors. Normal boots prompt for the passphrase before mounting the root.
- The first local account joins `sudo`. [Debian's chpasswd](https://manpages.debian.org/trixie/passwd/chpasswd.8.en.html) reads the same initial password from a pipe. Root password login remains locked, following [Debian's installer convention](https://www.debian.org/releases/trixie/arm64/ch06s03.en.html). Normal login and sudo still authenticate the user.
- [passwd](https://manpages.debian.org/trixie/passwd/passwd.1.en.html) changes the account password. [cryptsetup luksChangeKey](https://manpages.debian.org/trixie/cryptsetup-bin/cryptsetup-luksChangeKey.8.en.html) changes a disk keyslot. Neither action updates the other. Anyone who learns the shared initial password can also unlock the disk. No passphrase is sent to the Mac. The installer does not create a recovery password or export a header backup.
- Only `userdata` is encrypted. The boot image stays readable and replaceable on an [unlocked bootloader](https://source.android.com/docs/security/features/verifiedboot/device-state). A malicious replacement could capture the passphrase. Never type it into an unexpected boot screen. A lost passphrase or damaged LUKS header can make data inaccessible, even with working USB rescue. The earlier Mac backups do not contain this key.

## Two images

Both use the [manual menu](preflight.md) and a separate swap-disabled RAM rescue kernel. The temporary image highlights USB Rescue. Explicitly selecting the erase entry starts a separate encrypted kernel and PID 1. The permanent image has Debian and USB Rescue, with no installation script or permit. Neither menu starts automatically. The Debian kernel and the rescue kernel use different configuration digests.

Before enabling writes, the installer validates the controller, disk geometry, all 77 partitions, five GPT fragments and a saved SHA-256 of one raw block at byte 0 within `userdata`. This enrollment block must be captured from the raw partition, never the decrypted Android mapping. A mismatch aborts. The installer checks for existing signatures, verifies the USB image and obtains a separate one-use permit. The host and the operator must be trusted. The TINUX5 protocol protects against accidentally using a normal rescue sender, and does not authenticate a malicious USB peer.

The host marks a permit spent before sending the final authorization for this boot. The phone verifies both passphrase entries, rechecks the target, then overwrites and verifies the enrollment block before creating LUKS. This first write is already destructive. After interruption, use rescue to establish the current state. Never retry a format automatically.

The read-only [preflight](preflight.md) remains a separate build. On normal encrypted boots, the initramfs starts Debian's udev daemon just before cryptsetup opens the verified LUKS2 target. Device Mapper's [coldplug rules](https://github.com/lvmteam/lvm2/blob/main/udev/10-dm.rules.in) use the activation recorded in `/run/udev` after the handoff to systemd. Without that record the root could mount but systemd timed out waiting for the Btrfs UUID of `/swap`.

The kernel requires clearing the read-only flag on the parent disk as well as the selected partition. The other 76 partition flags stay locked. The privileged initramfs can still access the parent disk during that window. The provisioning chroot only receives the unlocked mapping. These software checks reduce accidental writes. They do not provide hardware write protection. The installer closes the mapping and checks all locks before displaying `TINUX_INSTALL_OK`.

## Hardware boundary

Both private handset images passed offline pack and test-signature checks.
The temporary menu was written to `boot_a` and the original restored
before booting the installer. No installation payload or erase permit
was transmitted. Android returned on A. All sixteen boot-chain hashes,
the vbmeta digest, five GPT regions and the first 4096 bytes of
`userdata` matched their pre-trial values. The unused permit was retired.
This is a partial comparison. Neither a physical encrypted installation
nor an encrypted disk boot has been demonstrated on the handset.

## Reproduction

Use the [preflight inputs](preflight.md#reproduce-on-apple-silicon) for the rescue kernel, RAM receiver, disk DTB, tools and pinned loader. Build the disk kernel with `TINUX_TARGET=encrypted`. Build the separate installation payload with `TINUX_ROOT_PROFILE=encrypted` in a clean Debian ARM64 guest. Retain its `crypto.tar`, compressed ext4 image and signed-package build records outside Git. The cryptsetup tools come from the same Debian build. The normal rescue payload stays separate.

Compile `tools/ufs_guard.c` with `-DTINUX_TARGET=2` for QEMU, or `-DTINUX_TARGET=1` for the board. Compile `tools/tty_setup.c` separately. Use the [static ARM64 build flags](preflight.md#reproduce-on-apple-silicon). Preserve the original inventory-only helper for rescue. Record individual digests and see `python3.11 -I -B tests/crypt_qemu.py --help` for the input arguments. Use a fresh private output directory. The test generates its own GPT, enrollment block and disposable account. The emulated transport routes installer frames through virtio and tests rescue through the USB gadget simulation.

## Observed results

Three new synthetic UFS sets exercised fifteen boots. The terminal used
a short-lived random test credential. The test harness checked that it
did not occur in the captured guest output.

| Test | Observation |
| --- | --- |
| Incorrect permit or mismatched passphrases | No media writes |
| Install | LUKS signature, two Btrfs subvolumes, locked root, sudo account, disks sealed again |
| Retry or incorrect disk passphrase | No media writes and no root handoff |
| Interactive login | Debian serial getty accepted the same passphrase for the first account. The shell reported UID 1000 and sudo authenticated a normal poweroff offline. |
| Two disk boots | Same test passphrase unlocked the volume and authenticated sudo, the machine ID persisted, and the 8 GiB swapfile activated on both boots |
| Rescue from each menu | Debian in RAM returned `INVENTORY_OK` with no media writes |
| Abrupt stop immediately after LUKS opened | The original enrollment block changed. Repeating installation failed closed. Both rescue menus reached inventory with no further writes |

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
