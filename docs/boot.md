# Boot design and validation boundaries

## Build a small Debian root

In a disposable, native arm64 Debian 13 VM with root, mmdebstrap, e2fsprogs,
ca-certificates and the Debian archive keyring, run
`sh tools/build_rootfs.sh /var/tmp/tinux-build` with a new output directory.
Use only virtual disks. The recipe uses signed stable, updates and security
indices. It records package versions and creates a plain ext4 filesystem with
no partition table or configured local mounts. Builds follow current package
updates. They are not bit-for-bit reproducible snapshots.

The builder checks the Debian login locale link, supplies
`LANG=C.UTF-8` in `/etc/locale.conf` when missing and verifies UTF-8
support with the guest libc. A conflicting setting stops the build.
The locale step ran twice on a temporary copy of the guest configuration
in an isolated arm64 VM. It rejected a different language setting and
a dangling target symlink. The read-only base image digest stayed the same.

For `TINUX_ROOT_PROFILE=encrypted`, include `configs/titan2-monitors.xml`
alongside the tools directory in the VM. It supplies the [native panel
default](graphics.md#native-panel-scale) if GDM or GNOME is installed later.
The RAM and unencrypted test profiles remain independent of that file.

No passwords, SSH keys or enabled remote access are provided. A device kernel,
its matching modules, a DTB and a compatible initramfs are still required.
The early boot handoff must set up /dev, /proc, /sys and /run, and start
/sbin/init as PID 1. Keep device adaptations separate from the Debian base.
Prefer upstream packages over local rebuilds. Consider a narrow backport only
after identifying a missing feature and testing rollback.

## Before any device boot

1. Establish a recovery plan specific to the phone firmware and region.
   Check the original Android state. Never treat an inactive slot as free
   space. [Virtual A/B](https://source.android.com/docs/core/ota/virtual_ab)
   shares storage between logical partitions.
2. Review the exact kernel and initramfs. The
   [Titan 2 reference](https://github.com/Serlk/titan2-docs/blob/main/docs/STATUS.md)
   uses Alpine and OpenRC. The upstream
   [root helpers](https://github.com/Serlk/titan2-tools/blob/main/tools/initramfs/rootfs/etc/t2/rootlib.sh)
   modify mount handling and install OpenRC services. Debian needs a separate
   path that preserves its own mount binary and systemd.
3. For the [RAM-only experiment](ram.md), exclude the UFS driver in
   the resolved kernel configuration and disable both the controller and
   PHY in the final device tree. Verify these conditions independently
   before accepting an empty physical disk inventory. Stop on unexpected
   disks, active swap or incomplete checks.
4. The [offline GPT check](storage.md) validates the saved user LUN layout.
   The [PCI experiment](ufs.md) runs only in QEMU with synthetic disks.
   The [dedicated board probe](ufs-trial.md) uses its own policy. Identify
   the controller and require a nonempty, complete inventory of disks and
   partitions, each locked read-only. Stop on any missing lock or device.
   Treat network block storage as a separate mode. Test link loss, shutdown
   signals, updates and restart before relying on it.

## Hardware milestones

Record generic QEMU boot, a custom Debian filesystem boot and physical phone
boot separately. Test the main output alone first. A second display and a
pointer can trigger Phosh docked mode. Test physical keyboard input, pointer
suppression while typing and lock-screen behavior before activating a second
display. Compare Phosh and GNOME with identical rendering and scale settings.
