# Persistent Debian on a virtual disk

## Layout

The virtual guest runs one Debian Stable installation. The planned
phone layout uses the existing `userdata` partition. Keep the GPT,
vendor partitions, Android slot layout and physical Fastboot entry.
Debian uses one Btrfs filesystem, without a Debian A/B pair, separate
recovery partition or Android dual boot.

| Top level (ID 5) | Mount | Contents |
| --- | --- | --- |
| `@` | `/` | Debian and a regular `/home` directory |
| `@swap` | `/swap` | One preallocated 8 GiB swapfile |
| `snapshots/` | Offline only | Read-only test checkpoint |
| `@other` | Offline only | Temporary replacement or previous root |

The two permanent subvolumes share free space. ID 5 stays the default
for maintenance. Boot with `rootflags=subvol=@` so a replacement root
can have a different ID. Switching `@` rolls back the package database,
service state, local files and sync client state together. Check for
unsynced files before discarding an old root or reconnecting sync clients.
The separate kernel, device tree and initramfs need their own backups.

The [provisioner](../tools/provision_root.sh) expects an empty Btrfs
top level and a trusted read-only Debian tree in the guest. It writes
the same filesystem UUID in both mount entries.

```fstab
UUID=<uuid> / btrfs subvol=@,noatime 0 0
UUID=<uuid> /swap btrfs subvol=@swap,noatime,nofail 0 0
/swap/swapfile none swap sw,nofail 0 0
```

[A sibling of the mounted root](https://btrfs.readthedocs.io/en/latest/btrfs-subvolume.html)
needs its own mount. [systemd](https://manpages.debian.org/trixie/systemd/systemd.swap.5.en.html)
orders the swap unit after its mount. We also require `/swap` to be a
mount point. Both optional entries use `nofail` to allow startup without
swap. Do not carry `fstab=no` or `systemd.swap=0` over from the RAM tests.

The swapfile is uncompressed, NOCOW and mode 0600. A separate subvolume
keeps the active file out of root snapshots. [Active Btrfs swapfiles](https://btrfs.readthedocs.io/en/latest/Swapfile.html)
can still cause scrub and balance to skip block groups. Deactivate swap
before full maintenance. To resize later, recreate and check the file
at the same path while swap is off. Zram, zswap and hibernation stay off.
The 8 GiB trial size adds paging capacity with higher latency than RAM.

## Reproduce in QEMU

Use the [Debian base recipe](boot.md#build-a-small-debian-root) as root
inside an isolated arm64 builder with `TINUX_ROOT_PROFILE=persistent`.
It includes Debian's [btrfs-progs](https://packages.debian.org/trixie/btrfs-progs)
in the ext4 input. The default RAM profile is unchanged.

```sh
TINUX_ROOT_PROFILE=persistent sh tools/build_rootfs.sh "$BASE"
```

In a fresh [kernel builder](ram.md), use the same pinned source, board
configuration and build dependencies. As an unprivileged user, run

```sh
TINUX_TARGET=persistent JOBS=4 sh tools/build_kernel.sh \
    "$LINUX_COPY" "$MAINLINE_CONFIG" "$PWD/configs" "$BUILD"
```

The target builds in Btrfs, swap, pressure stall accounting and the UFS
drivers. Keep this kernel separate from the RAM and read-only probe
targets. No phone boot image is generated.

On Apple Silicon with QEMU HVF and Python 3.11+, provide private absolute
paths outside the checkout. Use the kernel's uncompressed arm64 `Image`,
a trusted Debian 13 genericcloud arm64 initrd for maintenance, the
verified base directory and a new output directory. Allow space for
a sparse 12 GiB raw disk, private initrds and serial logs.

```sh
python3 -I -B tests/persistent_qemu.py "$IMAGE" "$INITRD" \
    "$BASE/tinux-trixie-arm64.ext4" "$OUT" \
    --sha256 "$(cut -d ' ' -f1 "$BASE/SHA256SUMS")"
```

[The harness](../tests/persistent_qemu.py) creates its own disk and never
accepts a destination device. Maintenance guests receive the base image
read-only, check both virtual disks and use the Debian tools from the
base. Normal boots use only the new disk and the kernel, without an
initrd, USB transfer or network. On failure inspect the last phase log
and retry in a fresh directory. This is a destructive test of synthetic
data only.

## Results with the Titan 2 kernel

The Linux 7.2.0 `persistent` build ran on QEMU virt with 3 GiB RAM.
Debian 13 arm64 provided systemd 257.13, coreutils 9.7 and btrfs-progs
6.14. Six system boots and seven maintenance runs completed. The root
mount was `/@`, with `noatime` applied by systemd from fstab. Passing
`noatime` directly in the kernel's `rootflags` caused a mount failure.
Pass only `subvol=@` there.

| Stage | Observed result |
| --- | --- |
| First boot | Debian started from `@` (ID 256). The swapfile was the only swap device. The guest installed a local test package at version 1 and wrote markers in `/etc` and `/home`. |
| Missing file | After an offline read-only checkpoint, the test changed both markers and moved the swapfile aside. The swap unit failed. Debian still started and upgraded the test package to version 2. |
| Missing mount | With `@swap` moved aside, the swap mount failed. The guest ran without swap even with a valid 16 MiB decoy at the same path inside `@`. |
| Replacement staged | The guest restored `@swap` and created a writable clone at `@other`. A reboot before the exchange still ran version 2 on ID 256. |
| Exchange and retry | A mismatched candidate ID was rejected. The correct request switched the root. Repeating it in a fresh guest kept the replacement active. |
| Restored boot | The executable and dpkg both reported version 1. The two markers reverted. The original swap subvolume and 8 GiB file remained available. |
| Final boot | After verifying the restored boot the test discarded only the synthetic old root. Another boot verified the same replacement (ID 259), version 1 and swap. |

[The offline helper](../tools/exchange_root.sh) checks the filesystem UUID,
subvolume IDs, mount layout and inactive swap. [GNU mv](https://manpages.debian.org/trixie/coreutils/mv.1.en.html)
exchanges the two sibling names in one operation with copying disabled.
If the IDs are already reversed, the helper checks them without swapping
again. Only the test harness deletes the previous version. It requires
a successful restored boot and a matching guest verification marker.
The rehearsals used orderly shutdowns. Abrupt power loss remains untested.

The earlier Debian cloud kernel trial used ID 5 as the root and a
nested swap subvolume. That trial verified a 16 MiB page-out and
readback. The new run verifies automatic activation, identity and
capacity across the switch. It does not measure phone storage speed
or test the entire 8 GiB. Snapshot scheduling is deferred.

## Before installing on a phone

The initial [handset test](ufs-trial.md) checked all 77 partitions
read-only. A later [encrypted installation](encryption.md#completed-handset-installer)
completed on the phone. The virtual storage experiments above remain
separate from that result.
Verify that only `userdata` is writable during normal operation and
prevent automounts of vendor partitions. The swap-free [USB rescue
receiver](rescue.md) boots independently of the installed filesystem
in QEMU. On the phone, [inventory mode](rescue.md#handset-inventory)
ran from RAM while Android storage was intact. The first installation
targets a text console. Check unplugged boot and basic updates before
adding a desktop. Measure swap traffic and memory pressure with GUI
workloads before changing swap size.

Keep known-good boot artifacts on the Mac. If the boot image fails,
recovery depends on physical Fastboot access. This firmware
[rejected temporary Fastboot boot](recovery.md#single-partition-restore).
There is no verified general recovery path if Fastboot is lost.

Two vendor partitions follow `userdata` and the paired GPT has no gap
of 1 MiB or more between partitions. Leave the Android slot layout and
shared [Virtual A/B extents](recovery.md) alone. Formatting `userdata`
destroys Android data and removes the normal Android fallback. Stock
Android or recovery could overwrite Linux if booted afterward. Restoring
`boot_a` alone would no longer recover a working Android installation.

Before formatting, replace the lab menu's Android timeout fallback
with a Linux boot path that can still reach USB rescue if `@` fails.
The inventory receiver cannot reinstall Debian. The [QEMU installer](installer.md)
verified writes confined to synthetic `userdata`. The PCI-only guard and
one-use fixture marker do not authorize writes on the phone.
Decide how to protect data at rest and get explicit approval for the
wipe. Keep external backups of the boot images and important files.
