# One Debian root and Mac-assisted recovery

**QEMU result.** Debian 13 arm64 booted from a persistent Btrfs root
with one 8 GiB swapfile. This used a Debian cloud kernel on a synthetic
disk. The [Titan 2 trial](ufs-trial.md) still used a RAM root and
read-only storage. Android booted after restoration. No persistent
installation has been performed on the handset.

## Filesystem layout

The planned installation uses one Btrfs filesystem on the existing
`userdata` partition. Keep the GPT layout, vendor partitions and
physical Fastboot entry. The design has one Debian installation
without Debian A/B slots, a recovery partition or Android dual boot.

Mount the [Btrfs top level](https://btrfs.readthedocs.io/en/latest/btrfs-subvolume.html)
of `userdata` directly at `/` (ID 5). Leave it as the default. Keep
`/home` as an ordinary directory alongside `/etc`, `/usr` and `/var`.
The only additional subvolume is `/@swap`. It shares free space and
is visible through the root mount without a second mount or quota.

The top level cannot be deleted or replaced. Restoring the file tree
offline keeps ID 5 as the root. Alternatively a future rescue environment
could boot a writable copy of a snapshot by selecting a different root.
It would need to make swap available separately because snapshots do
not include nested subvolumes. Defer snapshot tooling for now.

Use Debian Stable, updates and security. Only mount Tinux filesystems
from internal storage. Disable GPT auto-discovery and desktop automount
for the other internal partitions. Verify that they stay unmounted and
read-only while `userdata` is writable.

## One 8 GiB swapfile

Use one disk swapfile, with zram and zswap off for this phase.
The installed system needs only this swap entry in `/etc/fstab`.

```fstab
/@swap/swapfile none swap sw,nofail 0 0
```

The root mount already exposes `/@swap`. No extra mount or priority
setting is needed. [systemd](https://manpages.debian.org/trixie/systemd/systemd.swap.5.en.html)
attempts activation at boot. With `nofail`, a failed swap unit leaves
the system running without swap. Do not inherit `fstab=no` or
`systemd.swap=0` from the probe. Keep swap disabled in rescue.

Provision the file once. Verify that `/@swap` is a distinct subvolume,
then use [`btrfs filesystem mkswapfile --size 8G`](https://manpages.debian.org/trixie/btrfs-progs/btrfs-filesystem.8.en.html)
on the 4 KiB page target. Check mode 0600, size 8,589,934,592 bytes
and `btrfs inspect-internal map-swapfile`. The file is preallocated
and uncompressed with copy-on-write disabled. Never create a replacement
automatically in an ordinary directory.

To resize, use a swap-free rescue session or confirm there is enough
memory and successfully deactivate the file first. Recreate and verify
the file at the same path. The fstab entry stays unchanged.
[Active Btrfs swapfiles](https://btrfs.readthedocs.io/en/latest/Swapfile.html)
also affect scrub and balance. Disable swap before full maintenance.
Address data protection before paging memory to phone storage.

## Virtual disk results

The offline guest used QEMU virt, 3 GiB RAM, a 12 GiB virtual disk,
Debian kernel `6.12.122+deb13-cloud-arm64` and its initramfs. We copied
the [Debian base](boot.md#build-a-small-debian-root) to Btrfs on the
blank disk and used btrfs-progs 6.14 during preparation. Each systemd
boot used only that disk, with a single Btrfs mount at `/` (ID 5).
The nested `@swap` had ID 256 in this test. Its ID can vary.

| Boot | Result |
| --- | --- |
| Initial | systemd activated the file. Linux reported 8,388,604 KiB usable after the header page. |
| Restart | Swap activated again and a marker in `/home` survived. We deactivated and moved the file aside. |
| File absent | The swap unit failed, `swap.target` became active and the check ran without swap. We moved the subvolume aside. |
| Subvolume absent | The same failure stayed nonfatal. We restored the original paths. |
| Paths restored | Automatic activation and the home marker check passed. |
| After the paging check | Automatic activation and the home marker check passed again. |

A separate offline guest session activated the same file manually.
A 16 MiB anonymous mapping was filled with a per-page pattern. The
first readback matched the digest but recorded zero swap-ins, so it
could not establish a disk read. We repeated the test in a 64 MiB
memory cgroup, requested page-out and reclaimed memory in that cgroup
before reading. Kernel counters rose by 4,096 pages each for
`pswpout` and `pswpin`. The SHA-256 digest matched and swap was
deactivated successfully. This checked data integrity for the sample.
It did not exercise all 8 GiB or measure UFS performance.

## Two boot paths

- **Normal boot** should mount the local Btrfs top level at `/`.
  No Mac or streamed root should be needed.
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

Use a separate persistent kernel target with `CONFIG_SWAP=y`. Keep the
existing RAM and UFS probe targets swap-free. Repeat the virtual tests
with the device kernel and verify a package change across reboot.

After GUI bring-up, measure swap usage, `vmstat` swap-in and swap-out
rates, memory pressure and app switching latency under typical workloads.
Record OOM events. Choose any later size adjustment or zram trial from
these results. Disk swap adds capacity with higher latency than RAM.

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
