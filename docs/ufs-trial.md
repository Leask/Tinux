# Native UFS inventory on the Titan 2

The fourth cabled test reached Debian 13 with the MediaTek UFS driver
enabled. The phone booted from RAM and reported three disks and 77
partitions read-only during the checks. The root image still came from
the host over USB. No internal partition was mounted as a filesystem.

**Hardware scope.** The standard Titan 2 ran worldwide TEE V01.00.14 on
slot A. Fastboot on this build rejects temporary boot. The trial required
replacing the only confirmed working `boot_a` and later restoring it.
This is a lab result. No autonomous recovery or whole-device restore has
been demonstrated.

## What we measured

| Stage | Evidence |
| --- | --- |
| Preflight | Both sets of eight boot-chain partition hashes matched the earlier paired captures. The [saved GPT](storage.md) and two [Android snapshots](ufs.md) provided an independent layout for LUN 2. |
| Native initramfs | The board receiver bound USB only after the lock and a second inventory pass. The host received the verified SHA-256 acknowledgement about 13 seconds after starting the transfer. |
| Debian | The re-enumerated status channel on the same physical port sent `DEBIAN_77_OK`. The proof required trixie, arm64, systemd as PID 1, tmpfs root and run directories, a detached root image and a complete read-only inventory. |
| Final sample | The host received `FINAL_77_OK` about nine seconds after the root acknowledgement. This frame follows a further check in Debian. It precedes poweroff. |
| [Return to Android](recovery.md#restore-after-the-ufs-trial) | The original boot image was restored using physical Fastboot. The boot-chain digests and all five checked GPT regions matched. |

The 80 checks per pass cover the parent disks and their partitions.
The three well-known SCSI units are accounted for separately. Device
names, partition labels, GPT identifiers and paths stay out of the USB
status messages.

## How the lock works

The ordinary RAM targets continue to exclude UFS. A separate
`ufs-probe` kernel target uses the upstream board DTB with the
controller and PHY enabled. It includes PCI UFS so QEMU can run the
same Image. The build excludes swap, MD, SCSI generic and BSG interfaces.
Module loading is disabled in the initramfs.

The [guest helper](../tools/ufs_guard.c) requires an explicit command-line
mode and an external layout embedded in the private receiver. It resolves
the host and device ancestry from sysfs. On the board the host must
belong to the expected device-tree node. It opens each block device
read-only, verifies its device number and applies `BLKROSET` first to
whole disks and then to partitions during initial enumeration. A short
retry window accommodates device discovery. Checks after the first
complete pass only read the flags.

Each complete pass requires the expected logical units, disk sizes, 4096-byte
logical blocks, exact GPT offsets and sizes in 512-byte units, and matching
`BLKROGET` and sysfs read-only flags. It checks holders and mount devices,
requires swap to be absent, and permits only idle loop devices alongside
the inventory. The only filesystem image mounted in this path is the
verified RAM copy, using a temporary loop device and `ro,noload`.

[The one-shot service](../tools/tinux-ufs.service) runs the fixed
[proof](../tools/ufs_proof.sh) without the usual multi-user target,
interactive shell or automatic storage discovery services. The receiver
sends only fixed status frames. The final check and forced poweroff are
bounded independently of a host status reader.

**Limitations.** These are point-in-time block-layer checks. Probe runs
before userspace. The checks cannot exclude transient state changes,
controller management requests, every possible privileged passthrough or
writes after the last sample. The experiment did not try a write on the
phone. The [PCI trace](ufs.md#limits-of-the-pci-experiment) illustrates
why unchanged data images alone cannot establish total write protection.

## Reproduce the host checks

Use the pinned kernel source, board configuration and toolchain in
[RAM build inputs](ram.md#inputs-and-toolchain). Start in a disposable
offline arm64 builder with fresh source and output directories. The
following target is separate from both diskless builds.

```sh
TINUX_TARGET=ufs-probe sh tools/build_kernel.sh \
    "$LINUX" "$MAINLINE_CONFIG" "$PWD/configs" "$OUT"
```

Keep the resulting `.config`, `arch/arm64/boot/Image.gz` and
`arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2.dtb` together.
Use trusted external inputs and absolute paths outside the checkout.
For the host helper, use the [same Zig cache setup](usb.md#offline-build)
and compile from the project root.

```sh
zig cc -target aarch64-linux-musl -std=c11 -O2 -Wall -Wextra -Werror \
    -static -s tools/ufs_guard.c -o "$WORK/ufs-guard"
```

On Apple Silicon use the original Debian arm64 cloud initrd, the
`helpers.tar` and `root.ext4.gz` from the [diskless receiver](bringup.md#diskless-linux-receiver),
the new kernel and helper, and their independently recorded SHA-256 values.
`ROOT_SHA256` covers the raw 1 GiB filesystem. The virtual tests generate
their own GPT and do not consume any phone backup.

```sh
for mode in ok missing geometry foreign; do
    python3 -I -B tests/ufs_guest.py "$WORK/guest-$mode" --case "$mode" \
        --kernel "$KERNEL" --kernel-sha256 "$KERNEL_SHA256" \
        --initrd "$INITRD" --initrd-sha256 "$INITRD_SHA256" \
        --config "$CONFIG" --config-sha256 "$CONFIG_SHA256" \
        --helpers "$HELPERS" --helpers-sha256 "$HELPERS_SHA256" \
        --wire "$WIRE" --wire-sha256 "$WIRE_SHA256" \
        --lock "$WORK/ufs-guard" --lock-sha256 "$LOCK_SHA256" \
        --root-sha256 "$ROOT_SHA256" || exit 1
done
```

The positive test used writable synthetic backends and observed seven
successful inventory passes through the final Debian check. With a missing
LUN, a CRC-valid but changed partition extent, or a foreign disk, the guest
stopped before receiving the root. All four tests preserved the UFS
image hashes. The virtual transport is virtio serial. Only the handset ran
the board USB transport. CI runs synthetic parser and unit tests separately
from these QEMU trials.

For offline board packaging, use `tools/ufs_receiver.py` with the same
initrd, config, helpers, wire, lock and root digest options, a fresh output
directory and `--backup` pointing at the private recovery set. The receiver
contains device-specific geometry. Keep it private. The
[menu tool](usb.md#menu-build-and-replay) accepts `capacity-ufs` with the
matching board DTB, kernel, receiver and hashes. The unsigned pack was
48,312,320 bytes and the expanded pack was 52,523,008 bytes. The test used
a disposable signature and left the stock vbmeta partitions in place.

The original USB sender handles the transfer. The separate
`tools/tty_status.py --ufs` reader accepts the two fixed UFS events on the
verified re-enumerated port. A transfer acknowledgement alone establishes
neither Debian boot nor the final check.
