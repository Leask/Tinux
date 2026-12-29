# Planning a persistent Debian root

**Status. Design for a disposable virtual disk.** The [UFS trial](ufs-trial.md)
used a RAM root. The next experiment should prove offline boot, updates and
rollback on virtual storage before selecting a phone layout.

## Constraints from the handset

- The paired user LUN tables show no gap of 1 MiB or more between
  partitions. Two vendor partitions follow `userdata`. Keep both in place.
  A factory scatter resize template cannot provide the deployed geometry.
- [Virtual A/B](recovery.md) shares physical extents inside `super`.
  Android B has no demonstrated independent boot path here. Preserve
  both slots, GPT, device calibration, vendor metadata and boot LUNs.
- The [targeted backup](recovery.md#rooted-android-backup-on-the-test-handset)
  can restore the tested `boot_a`. It cannot put the original encrypted
  Android data partition back after formatting.
- The USB menu can carry a kernel and initramfs. A persistent root still
  needs an independent boot and recovery path. The Android branch of the
  experimental menu has yet to be verified on this firmware.

## First virtual experiment

1. Keep the existing diskless boot available. Give QEMU a separate,
   newly created synthetic data LUN. Use one ext4 filesystem on it
   with two versioned Debian root images and a separate home directory.
   The Linux image slots have no relationship to Android A and B.
2. Use the existing arm64 trixie recipe as the source. Record the root
   image digest, package list and required kernel, modules, DTB and
   initramfs for each version. Keep a known-good bundle until the new
   version has passed a clean restart.
3. Have the initramfs identify the synthetic disk and check the selected
   image against an independently trusted manifest before use. Mount the
   base read-only and place transient writes in RAM. Keep persistent
   user data separate from the root. Start with a test file and stable
   machine identity. Decide explicitly which service state must survive.
4. Build updates into the inactive image from signed Debian Stable,
   updates and security repositories. Keep the package database and
   system files in the same version. Stage both the data and manifest
   durably before changing the boot choice. Never trigger a phone boot
   partition write from a routine package update.
5. Power off and cold boot without a root stream. Verify the test file,
   machine identity and OS version. Repeat with an interrupted update,
   truncated candidate, missing disk, full storage and unsuccessful first
   boot. A bad candidate must leave the known-good version selectable.
   Reject an unknown disk without formatting it or repairing a filesystem.

Before real deployment the design needs an explicit trust model, a plan
for persistent state migrations and a tested way to enter rescue without
either installed root. A checksum stored next to an image only catches
accidental damage when both are writable.

## Device decision deferred

For a dedicated Linux device, one option is to reuse the existing
`userdata` extent without editing the GPT. Formatting it destroys Android
data and may prevent normal Android startup. The stock OS or recovery
could also overwrite Linux data. Restoring `boot_a` alone would then be
insufficient. This option requires a separate decision and a tested
recovery procedure.

Keeping usable Android would require a different storage plan. Neither
shrinking Android storage nor redirecting the inactive boot slot has
been validated. No installer, resizing or format operation is part of
the current project stage.
