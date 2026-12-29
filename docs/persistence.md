# One Debian root and Mac-assisted recovery

**Design for the next virtual test.** Run a single writable Debian Stable
installation on one Btrfs filesystem occupying the existing `userdata`
partition. Keep the GPT layout and the vendor partitions. There are no
Debian A/B slots, separate recovery partition or Android dual-boot target.
The [handset trial](ufs-trial.md) still used a RAM root. Android booted
again after restoration. No persistent installation has been performed.

## Filesystem layout

Mount `subvol=@` at `/` on the existing `userdata` partition. Keep
`/home` as an ordinary directory alongside `/etc`, `/usr` and `/var`.
Debian and personal files share all available space. A future rollback
of `@` will also roll back local files and sync client state. Snapshot
management is deferred.

Use normal APT updates from Debian Stable, updates and security.
Only mount Tinux filesystems from internal storage. Disable GPT
auto-discovery and desktop automount for the other internal partitions.
Verify that those partitions remain unmounted and read-only while
`userdata` is writable. Keep the stock bootloader and Fastboot entry.

## Swap experiment

Compare two configurations in the installed system. Start with a 4 GiB
zram device at priority 100 using Debian's
[systemd-zram-generator](https://manpages.debian.org/trixie/systemd-zram-generator/zram-generator.conf.5.en.html).
Then add a 4 GiB disk swapfile at priority 10 for memory pressure
beyond zram. These are trial sizes. Zram consumes RAM as pages are
stored. The disk file reserves its full size on UFS.

Only the disk experiment adds a sibling `@swap` mounted at `/swap`.
This shares the same filesystem without a quota or GPT change.
[Btrfs](https://btrfs.readthedocs.io/en/latest/Swapfile.html) cannot
snapshot a subvolume containing an active swapfile. A filename exclusion
cannot change that rule. Keep the file outside `@`.

Verify the mount before creating `/swap/swapfile`. Use
[`btrfs filesystem mkswapfile`](https://manpages.debian.org/trixie/btrfs-progs/btrfs-filesystem.8.en.html)
on the 4 KiB page target to preallocate a private, uncompressed NOCOW
file with mode 0600. Run `btrfs inspect-internal map-swapfile` before
activation. If the mount or file is missing, continue with zram alone.
Disable disk swap before a full scrub or balance because active swap
can cause Btrfs to skip block groups.
Resolve data protection before writing memory contents to phone storage.

## Two boot paths

- **Normal boot** should mount `@` locally. No Mac or streamed root
  should be needed.
- **Rescue** should receive a maintenance system from the Mac over USB
  independently of `userdata`. Keep swap off and start with read-only
  inspection. Require an explicit repair action before enabling writes.

Keep matching boot artifacts and the known-good rescue bundle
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

Use a separate persistent kernel target with built-in swap, zram and
its compressor. Keep the existing RAM and UFS probe targets swap-free.
On a synthetic QEMU disk, verify a local boot, a package change and a
home file across reboot. Check `swapon --show` for the expected devices
and priorities. Under bounded memory pressure compare zram usage, disk
writes, memory stalls and OOM events. Repeat with the swapfile absent.
Use real desktop workloads before settling on a phone configuration.

Verify that USB rescue starts without mounting the installed root or
activating disk swap, even with an absent, full or unbootable disk.
Never format or repair storage automatically.

## Handset boundary

Two vendor partitions follow `userdata` and the paired GPT has no gap
of 1 MiB or more between partitions. Leave the Android slot layout and
shared [Virtual A/B extents](recovery.md) alone. Formatting `userdata`
destroys Android data and removes the normal Android fallback. Stock
Android or recovery could overwrite Linux if booted afterward. Restoring
`boot_a` alone would no longer recover a working Android installation.

Before any real format, demonstrate the independent rescue path, decide
how to protect data at rest and obtain explicit approval for the wipe.
Keep external backups of the boot images and important files.
