# One Debian root and Mac-assisted recovery

**Design for the next virtual test.** Run a single writable Debian Stable
installation on one Btrfs filesystem occupying the existing `userdata`
partition. Keep the GPT layout and the vendor partitions. There are no
Debian A/B slots, separate recovery partition or Android dual-boot target.
The [handset trial](ufs-trial.md) still used a RAM root. Android booted
again after restoration. No persistent installation has been performed.

## Filesystem layout

| Btrfs top level | Normal mount | Purpose |
| --- | --- | --- |
| `@` | `/` | Debian, including `/etc`, `/usr`, `/var` and the package database. |
| `@home` | `/home` | Personal files survive a system rollback. |
| `snapshots/` | Outside the running root | Ordinary directory holding read-only snapshots of `@`. |

The two subvolumes share free space. They need no fixed sizes. Leave the
other directories inside the system subvolume. A plain home directory
inside `@` would roll back with the system. See the
[Btrfs subvolume and snapshot documentation](https://btrfs.readthedocs.io/en/latest/btrfs-subvolume.html).

Use normal APT updates from Debian Stable, updates and security. Before a
risky upgrade, finish any package transactions, quiesce stateful services
and take a read-only snapshot of `@`. Keep enough free space for changed
blocks and prune old snapshots after verifying a successful restart.
Rollback includes application state in `/var`. Review compatibility with
newer user settings and separately back up important files.

## Two boot paths

- **Normal boot** should mount `subvol=@` by name and then mount
  `@home`. No Mac or streamed root should be needed.
- **Rescue** should start independently of `userdata` and receive a
  maintenance system from the Mac over USB. Default to inspection.
  Require an explicit repair action before enabling writes. For rollback,
  keep the failed root, create a writable clone of the chosen snapshot,
  place it at `@` and verify the mounts before restarting. Leave
  `@home` untouched. Test interruption during the replacement.

A root snapshot cannot restore a separately flashed kernel, DTB or
initramfs. Keep matching boot artifacts and the known-good rescue bundle
on the Mac. Keep boot updates separate from routine APT transactions.
If the boot image itself breaks, the fallback depends on physical
Fastboot entry and restoring a verified boot image. This firmware
[rejected temporary Fastboot boot](recovery.md#single-partition-restore).
There is no demonstrated general recovery path if Fastboot is lost.

## What still needs testing

The [interactive RAM session](usb.md#handset-terminal-results) ran
unprivileged with UFS disabled. The [UFS probe](ufs-trial.md) used a
fixed read-only check. Neither can currently repair Btrfs. Both tested
kernels set `CONFIG_BTRFS_FS=m` and the initramfs disables module loading.
Build Btrfs into the next normal and rescue kernels with
`CONFIG_BTRFS_FS=y`. Include Debian's
[btrfs-progs](https://packages.debian.org/trixie/btrfs-progs) in the
installed system and RAM rescue environment.

Use a new synthetic disk in QEMU first. Boot without streaming the root,
make a snapshot, change a package and a home file, then simulate an
unbootable root. Verify that rescue starts without mounting the installed
root, that rollback restores the package and its database, and that the
newer home file survives. Also test an absent disk, full filesystem and
interrupted rollback. Fail safely without automatic formatting or repair.

## Handset boundary

Two vendor partitions follow `userdata` and the paired GPT has no gap
of 1 MiB or more between partitions. Leave the Android slot layout and
shared [Virtual A/B extents](recovery.md) alone. Formatting `userdata`
destroys Android data and removes the normal Android fallback. Stock
Android or recovery could overwrite Linux if booted afterward. Restoring
`boot_a` alone would no longer recover a working Android installation.

Before any real format, demonstrate the independent rescue path, decide
how to protect data at rest and obtain explicit approval for the wipe.
Keep external backups. Local snapshots share the same storage and cannot
recover a lost filesystem or a failed device.
