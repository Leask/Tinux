# Privacy and publication

Only source, documentation and synthetic tests belong here. The Git ignore
rules allow individual files. Add an explicit exception to .gitignore for
each reviewed new source. Never use force-add to include a device artifact.

Keep the following in a separate private workspace outside the Git tree.

- phone backups, device records, screenshots, logs, credentials and account data
- USB identifiers, serials, IMEI, SIM information, network addresses and keys
- ROMs, OTA archives, partition images, proprietary firmware, calibration data,
  build trees, disk overlays, root filesystems, signing material and package caches

The local Git hook reads staged blobs. It rejects entries outside the staged
allowlist, symlinks, submodules, files larger than 256 KiB, invalid UTF-8, NULs
and several common patterns for secrets. These are heuristics. They cannot
detect every private string, and local hooks can be skipped. Review the staged
diff and the complete history manually before the first public push.
Do not paste raw bug reports, shell traces or diagnostic archives into issues.
No redistribution rights for third-party images are implied.

A verified firmware download and an Android user backup have different
purposes. Unlocking a bootloader normally erases user data. A raw copy of an
encrypted partition alone may be unusable after device keys change. Retain
independent recovery methods for accounts and applications.
