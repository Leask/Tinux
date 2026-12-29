# Titan 2 bring-up and recovery evidence

See the [physical backup](recovery.md#rooted-android-backup-on-the-test-handset),
[first local Linux run](ram.md#first-handset-run) and
[boot partition restore](recovery.md#single-partition-restore) for later
results. The checks below document the earlier stock setup and USB lab.

This is a bench report for the standard Titan 2 on V01.00.14. There is
no installer here. Keep the bootloader locked for these checks. Keep all
device reads, firmware, images and logs outside the repository.

## Physical check before unlocking

The owner entered **Select Boot Mode** from power-off with Power and
the upper side function key. On this handset the left function key
moved the cursor. Select **Fastboot Mode**. Follow the on-screen
confirmation key if present. The owner confirmed reaching FASTBOOT
but did not separately report the final key. The
[TWRP notes](https://github.com/Serlk/titan2-twrp/blob/1d1c3ce6958ea9f4eef8194d3aada88a6ae28313/docs/INSTALL.md)
describe a function key and volume up. The
[Linux notes](https://github.com/Serlk/titan2-docs/blob/c5efd47f5de3e1d00cab8711050aed48f27332be/docs/INSTALL-LINUX.md)
describe different controls. Avoid blind key sequences.

A static FASTBOOT screen can be normal. The host received replies to
individual getvar requests with `is-userspace=no`, `secure=yes` and
`unlocked=no`. The OEM unlock permission query returned true. The
permission and actual lock state are separate. No unlock was attempted during this check.
After one normal reboot, ADB confirmed Android had finished booting on
the same build and slot with verified boot green and the bootloader locked.

| Slot | Successful | Unbootable | Retry count |
| --- | --- | --- | --- |
| A, active | yes | no | 1 |
| B | no | no | 0 |

This established the button path and a normal reboot with the factory
boot chain intact. B has no confirmed successful boot. Preserve both
slots. A changed boot chain, a pending recovery command or a firmware
update can change these results. No post-flash recovery was demonstrated.

## Backup boundaries

Fastboot reported the following sizes on both slots. OTA bytes are the
extents of the reconstructed and verified V01.00.14 payload files.
An equal length does not prove that the live bytes match.

| Partition base | Each slot | OTA bytes |
| --- | ---: | ---: |
| boot | 64 MiB | 67,108,864 |
| init_boot | 8 MiB | 8,388,608 |
| vendor_boot | 64 MiB | 67,108,864 |
| dtbo | 8 MiB | 8,388,608 |
| vbmeta | 8 MiB | 8,192 |
| vbmeta_system | 8 MiB | 4,096 |
| vbmeta_vendor | 8 MiB | 4,096 |
| lk | 16 MiB | 3,047,424 |

The shared super partition is 9 GiB. Userdata is 500,111,998,976 bytes.
The phone reported a 128 MiB download limit. Empty replies for
`max-fetch-size`, `misc` and several other sizes leave those capabilities
unknown. Do not interpret empty values as zero-sized partitions. Normal
ADB lacked block access. There is no raw partition backup in this test.

The following command reads only local regular files. It requires the
eight verified OTA images named after the partition bases above.

```sh
python3 -I -B tools/verify_backup.py "$STOCK"
```

Only after obtaining two genuinely independent, full A-slot captures
can one add `--reads "$READ_ONE" "$READ_TWO"`. Each directory must contain
the corresponding `boot_a.img`, `init_boot_a.img` and six other A-slot
files. The verifier checks every byte of both reads for agreement and
compares only the covered region with each OTA digest. A mismatch must
be investigated, never patched over or padded. This cannot prove the
provenance of a capture, provide a B-slot reference or validate a restore.

Before any device change, record build, slot, source, byte count, time
and SHA-256 privately for each capture. Track which reads predate any
unlock or recovery changes. Preserve independent app and account backups.
If a supported read-only environment becomes available, prioritize the
boot partitions, then inventory device-specific calibration and metadata
partitions separately with confirmed names and capacities. Keep them
private and tied to the same phone. Never blindly replay security state,
boot control, encryption metadata or calibration from a different device.

[Android unlocking](https://source.android.com/docs/core/architecture/bootloader/locking_unlocking)
wipes user data. It does not give a production ADB shell root access.
A later capture cannot be treated as the pre-unlock state. A recovery
that modifies vendor_boot before reading it also changes the evidence.
A file backup, an OTA and a verified restore serve different purposes.

## Offline Android experiment

Use the virtual loader and arguments from the [menu tests](usb.md).
For `android` and `recovery` add `--stock-ramdisks "$STOCK"`. The
kernel-only v4 boot image, vendor_boot and init_boot are pinned to this
build. The replay follows the [Android vendor ramdisk layout](https://source.android.com/docs/core/architecture/partitions/vendor-boot-partitions).
It supplies the platform fragment, optionally the recovery fragment,
then the generic ramdisk. The LK input in QEMU uses a synthetic chosen
node and a 64 MiB reservation starting at 0x66f00000.

| Virtual route | Ramdisk bytes | Last verified stage |
| --- | ---: | --- |
| Android | 28,433,381 | First-stage Android init |
| Recovery selection | 30,098,399 | First-stage Android init |

Both runs advanced past the earlier root-mount failure. The stock
aee_hangdet module then panicked on QEMU virt. Two traces were seen,
one in readl and one in kwdt_thread via an ARM firmware call.
The test checks for these specific early stops. It does not demonstrate
the recovery UI, a complete Android boot or a fault on the actual phone.

## Diskless Linux receiver

Use the pinned [kernel recipe](ram.md) with the default virtual build.
For each test use a new output directory in a private workspace.

```sh
for scenario in ok short corrupt bad-ack key-ok key-wrong; do
    python3 -I -B tools/usb_wire.py lab "$ROOTFS" "$KERNEL" "$INITRD" \
        "$WORK/wire-$scenario" --case "$scenario" \
        --sha256 "$ROOT_SHA256" --kernel-sha256 "$KERNEL_SHA256" \
        --initrd-sha256 "$INITRD_SHA256" --config-sha256 "$CONFIG_SHA256" \
        || exit 1
done
```

Use the virtual `wire-ok/receiver.img` and its digest as the menu
initrd and add `--wire` in Linux mode. The virtual relay forwards both
directions between the local socket and the dummy USB bus. The Mac
sends HELLO, checks READY against the compressed length and digest,
sends the payload and checks VERIFIED against the raw root digest.
The receiver compares the wire digest before decompressing, checks the
root before mounting and requires the exact ACK before handoff. A bad
payload is rejected, with a bounded wait for receipt of the rejection.
These frames do not authenticate the peer. No shell is offered.

The successful menu run reached Debian 13 systemd with a tmpfs root,
no attached loop image and no swap. Only then did the proof write
`TINUX DEBIAN 13 OK` to tty1, read it back from the active virtual
console via /dev/vcs1 and pause for 12 seconds before poweroff.
This checks the virtual console buffer. The Debian proof has yet to
appear on the phone's display.
Interruption, corruption and bad ACK tests stopped before root mount.

The optional `key-ok` and `key-wrong` runs attach an emulated USB keyboard
to QEMU. A private QEMU monitor socket sends T or Q only after the
Debian proof checks PID 1, the tmpfs root and the active tty1 buffer.
The guest disables the login prompt and echo. A foreground reader
accepts one byte for up to 30 seconds and reports only the outcome.
The expected results are `KEYBOARD OK` for T and `T NOT CONFIRMED` for Q.
Each test requires the corresponding result followed by shutdown.
These checks exercise the VT input path. The handset keyboard uses a
separate AW9523 controller on I2C.

For the separate board candidate use a clean build with
`TINUX_TARGET=mtu3` in the builder environment. Supply the resulting
kernel and config hashes to the same lab command with `--case board`.
This omits the relay, disables the dummy host and USB ACM host driver,
and retains the MTU3 gadget controller. The candidate correctly rejected
QEMU before USB binding. The private [test VID/PID](https://pid.codes/1209/0001/)
must be replaced before distribution. A macOS sender exists for an
explicit serial port. It has been used on the bench with a single
identified callout device.

The later [Debian menu](usb.md#menu-build-and-replay) uses a board
receiver that identifies itself as `Tinux RAM` over USB. The lab pack
measured 48,455,680 bytes before signing. The external stream measured
75,827,128 bytes and decompressed to a 1 GiB filesystem. It stays on
the host until the receiver supplies the expected size and digest.
The USB function is removed before entering Debian. Confirm
`TINUX DEBIAN 13 OK` on the panel before trying the T key. A timeout
or wrong key does not invalidate the earlier Debian proof.
The [physical Debian run](ram.md#debian-13-on-the-handset) confirmed
MTU3 transport and reached the post-systemd prompt on the panel.
Keep the physical Fastboot recovery path available. The Android menu
fallback and complete boot-time memory map still need independent checks.
