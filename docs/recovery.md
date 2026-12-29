# Recovery rehearsal on TEE V01.00.14

The handset is the standard Titan 2, worldwide TEE, Android 16, build
2026042212. The initial checks below preceded unlocking. Both
the user's original filesystem and the official firmware belong outside
this project. All commands here run on the host. Only the last optional
USB test communicates with the handset.

## After the encrypted installation

The stock `boot_a` restores documented below took place before the
[encrypted installer completed](encryption.md#completed-handset-installer).
The installed phone has a different `userdata` layout. Keep the exact
paired permanent menu and its checksum in private storage. This menu
contains no passphrase and cannot replace a backup of the LUKS header
or the data. Starting stock Android or Recovery risks losing Debian.

## Artifacts and trust

| Source | Length | SHA-256 |
| --- | ---: | --- |
| Factory package | 3,743,249,119 | `d0d5931750abb617150a034055441ad0f6925628cd26a6f5140030b13e02163d` |
| Full OTA | 3,144,634,024 | `b88874767cbab8806c118495dc36088f7d12fad6c4581f40acfd457fc03a4fb5` |

The official Google Drive files supplied the names, lengths and digests.
The [community archive](https://lichtmetzger.de/en/2026/05/12/unihertz-titan-2-firmware-archive-europe-worldwide/)
supplied the corresponding bytes under Android 16 / TEE. Do not substitute
EEA, the Elite or another software release. No factory executables were
run. Do not add either archive to source control.

Use Python 3.11+, OpenSSL with CMS support, lz4 and the Device Tree
Compiler tools. Use absolute external paths. STOCK holds the verified OTA
partition files, WORK is an existing private directory and the other
arguments are individual files. The factory and OTA tools read several
GiB. Run them sequentially. The factory tool also expects a SHA256SUMS
in STOCK, pinned to the 34 reconstructed OTA files in C filename order.
To recreate a missing list in a private folder containing only those
images, use `(cd "$STOCK" && export LC_ALL=C && shasum -a 256 *.img)`.
Save the exact standard output with LF newlines. The expected list
digest is built into the tool. Recheck the files with
`shasum -a 256 -c SHA256SUMS` from that directory.

```sh
python3 -I -B tools/recovery_audit.py "$STOCK" "$OTA" "$WORK"
python3 -I -B tools/factory_audit.py "$FACTORY" "$STOCK"
python3 -I -B tools/slot_map.py "$LPDUMP_A" "$LPDUMP_B"
python3 -I -B tools/stock_board.py "$STOCK" "$WORK/static-board"
```

The OTA tool checks the full ZIP and payload, extracts only an allowlist
of regular files into memory and checks the recovery trust store against
its fingerprint from verified Android. It then passes the signed bytes
to OpenSSL CMS with the single pinned recovery certificate as the only
signer candidate. This verifies the signature without relying on a
web PKI chain. The three original ramdisk fragments contain recovery,
fastbootd and update_engine_sideload. Recovery uses the
[OTA certificate bundle](https://android.googlesource.com/platform/bootable/recovery/+/master/install/install.cpp#730).
Recovery policy, anti-rollback and device installation are separate checks.

## How much protection does the other slot offer?

The two stock lpdump reports were rechecked over USB. Both report
Virtual A/B, A active and no update in progress. Physical intervals
were checked against each report's own super summary. Group and
attribute checks exclude snapshot COW reservations from these totals.

| Measured on the locked phone | Bytes |
| --- | ---: |
| A main logical extents | 4,203,425,792 |
| B main logical extents | 4,153,311,232 |
| Main-group overlap | 4,153,311,232 |
| Overlap between differently named logical partitions | 221,184 |

Every main B sector in this view is also mapped by A. This describes
two [Virtual A/B](https://source.android.com/docs/core/ota/virtual_ab)
metadata views of super, not the dedicated physical boot partitions.
There is no evidence of an independent working Android B installation.
Do not switch slots or repurpose the inactive one.

## Factory comparison

The UFS section of the factory scatter agrees with measured capacities
for both copies of the eight boot-related partitions and the 9 GiB
super device. It marks 30 entries for download including userdata,
both preloaders and super. The userdata field is a resize template.
Never use it to infer actual userdata capacity. All 77 ordinary UFS
partition names in the saved Android by-name inventory are present in
this map. The remaining names represent disks, GPT structures and
preloader aliases. Calibration partitions such as nvram and nvdata
have no selected factory payload. No flash plan was run.

Of the 34 reconstructed OTA image hashes, eight matched standalone factory
files exactly. These include boot, init_boot, vendor_boot, dtbo and the
three vbmeta images. A further 19 match after zero-extension to the OTA's
4 KiB boundary, including 3,952 extra zero bytes in the OTA LK image.
Only the hash calculation used padding. No input file was modified.

The remaining seven were compared by streaming the
[Android sparse image](https://android.googlesource.com/platform/system/core/+/refs/heads/main/libsparse/sparse_format.h)
and reading the [LP tables](https://android.googlesource.com/platform/system/core/+/refs/heads/main/fs_mgr/liblp/include/liblp/metadata_format.h).
Both geometry copies and all six metadata copies agreed. All seven
A image hashes matched. No unspecified sparse ranges contributed to
those hashes. The factory super has a partial B layout with only system_b
populated. The factory layout differs from the updated phone.
A matching logical image does not identify its live physical sectors.

## LK compatibility

A read-only inspection of the matched LK image found a common direct
registration pattern for getvar, download, reboot and continue, without
an equivalent registration for boot. The word boot also occurs outside
the command path. This limited static check cannot rule out other paths.
A later [physical attempt](#single-partition-restore) on the unlocked
bootloader returned `unknown command` for `boot`. AOSP describes a
[bootloader extension](https://source.android.com/docs/setup/build/building-kernels#flash-and-boot-kernels-with-fastboot).
The 128 MiB download limit alone says nothing about support.
The [community dual-boot test](https://github.com/Serlk/titan2-docs/blob/c5efd47f5de3e1d00cab8711050aed48f27332be/docs/INSTALL-LINUX.md#L32-L48)
covers crDroid 16 on .14 firmware. The stock Android combination remains
unproven. The production build reports ro.debuggable=0 and does not
satisfy the standard [fastbootd fetch requirements](https://source.android.com/docs/core/architecture/bootloader/fastbootd#fastbootd-changes).

The static vendor tree and overlay are present byte-for-byte in LK.
The phone exposed 46 runtime mblock node names including the framebuffer.
Permission to read their addresses and sizes was denied before root.
The [later rooted capture](ram.md#local-initramfs-test-without-a-host-data-channel)
covered 47 reservations. Neither observation establishes every boot-time
allocation.

The [earlier QEMU Android test](bringup.md) can also run with
`--stock-ramdisks "$STOCK" --lk-layout --control`. This version uses single-cell
initrd addresses, a [Linux bootconfig trailer](https://docs.kernel.org/admin-guide/bootconfig.html)
and the [reported LK reservation](https://github.com/Serlk/titan2-docs/blob/c5efd47f5de3e1d00cab8711050aed48f27332be/docs/lk-boot-requirements.md#5-ramdisk-assembly).
Normal mode uses a deterministic 1,665,018-byte gap where the recovery
reservation would remain. Recovery selection includes the actual fragment.
The bootconfig is synthetic and contains no identity fields.
Both runs loaded the test bootconfig, reached first-stage init and
panicked in aee_hangdet on QEMU virt. The direct controls start the same
stock kernel through QEMU without the menu. Both controls reproduced
the same readl failure. That stop can occur independently of the menu.
It still prevents a full Android fallback test.

## Optional USB loopback

Run `python3 -I -B tools/usb_roundtrip.py` only with one authorized
USB Titan 2 on the original locked build. Before and after the physical
Recovery check, the ADB tests sent and received 4,096 bytes, 75,827,128
bytes and 128 MiB twice per run. All eight exchanges matched. The four
128 MiB round trips took 6.8 to 9.3 seconds each. Only ephemeral bytes
flow through cat. ADB cannot demonstrate the later Linux gadget or
bootloader download path.

## Decision before changing the boot chain

The owner can enter bootloader Fastboot and return to stock Android.
The physical Recovery selection reached the stock No command screen.
The inner sideload menu remains unconfirmed. Normal Boot then returned
to Android with the original build, slot A, a locked bootloader,
green verified boot and sys.boot_completed=1.
Recovery uses the boot kernel. A damaged boot partition can also
prevent access to recovery. Neither successful certificate verification
nor possessing an archive proves an independent rescue path.
The vendor V6 manual
covers a Windows workflow. No compatible service host or restore was
tested. Unihertz [warns about the loss of device parameters](https://www.unihertz.com/blogs/news/titan-2-upgrades-to-android-16).

Retain both slots and validate an independent restoration route before
writing an image. The owner accepted the data loss for a separate unlock
test. File backups, factory firmware and a full raw
capture cover different data. The factory package cannot reproduce
personal app state, encryption keys or handset-specific calibration.

## Stock Android after unlocking

The first standard unlock request returned OKAY, but Fastboot still
reported locked. Android booted with the locked flag and green verified
boot. On a separately approved second attempt, Fastboot reported
unlocked twice. The next normal reboot reached the Android setup wizard.
Host command success alone was insufficient to distinguish the outcomes.

After setup and USB reauthorization, ADB confirmed a completed boot
on the same Titan 2 running V01.00.14 on slot A. Android reported
`ro.boot.flash.locked=0`, `ro.boot.vbmeta.device_state=unlocked` and
[`ro.boot.verifiedbootstate=orange`](https://source.android.com/docs/security/features/verifiedboot/boot-flow#orange-screen).
The reported vbmeta digest matched the verified OTA. Both logical
partition maps from lpdump matched the pre-reset maps, with no update
in progress. These comparisons do not verify every partition's contents.

The production build still reported `ro.debuggable=0`. The authorized
ADB shell ran as UID 2000 and had read access to 0 of 82 block device
links under `/dev/block/by-name`. No raw partition backup was obtained.

No image flash, slot change or critical unlock was issued. The original
Android slot was retained. The [Android unlock process](https://source.android.com/docs/core/architecture/bootloader/locking_unlocking)
resets the device. A later backup cannot recreate pre-reset app data.
This result does not demonstrate recovery after a failed flash.

## Rooted Android backup on the test handset

After unlocking, a second button-only entry from power-off reached
bootloader Fastboot on slot A. Stock Android returned. The
[Magisk 31.1 release](https://github.com/topjohnwu/Magisk/releases/tag/v31.1)
APK passed the upstream file digest and Android signature checks.
The handset patched its own build's stock init_boot. The new init
matched the APK. Its source reference, header, size and settings were
checked. Only `init_boot_a` was flashed for root. A preliminary Fastboot read
of super failed with an unsupported command. Sending and writing
init_boot both succeeded. Android booted on A and both subsequent
partition reads matched the patched file. No retry was needed.

The [31.1 permission model](https://github.com/topjohnwu/Magisk/releases/tag/v31.1)
required an explicit Shell grant for the backup. Limit access to
trusted hosts and revoke the grant after acquisition. The backup
belongs with the original handset and stays outside the source tree.

| Saved separately | Verification |
| --- | --- |
| Eight boot-related partitions per slot | Two full reads of each matched. Seven A images matched the OTA over its covered lengths. A init_boot matched the locally produced patch. Every pair of corresponding A and B files differed. |
| nvram, nvdata, nvcfg, proinfo, protect1, protect2, misc | Each pair of reads matched. Android was running, so these files do not constitute an atomic snapshot. |
| Protective MBR, primary and secondary GPT headers and entry arrays | Both rounds matched. Each header and table passed CRC checks. Both arrays described 77 partitions. The secondary array and header have a four-sector gap. |

The two sets total 1,181,818,880 bytes. Repeat reads check consistency.
Keep an independent copy to guard against failure of a backup disk.
The 58-file checksum list includes both the stock and patched init_boot
sources. The stock fallback is the matching firmware file. Neither
post-root read of init_boot represents its previous contents.
The eight-file stock comparator intentionally rejects a modified
init_boot. Keep original and post-change provenance separate.

This is a targeted recovery set. It excludes userdata, encryption
metadata, the full super partition and the UFS boot LUNs. Only the
following single-partition restore has been exercised.

## Single partition restore

On unlocked V01.00.14, the bootloader accepted a 33,344 KiB RAM
download but rejected the subsequent `boot` request with
`unknown command`. That image was never flashed.

For a separately authorized trial we used an Android-default menu with
an embedded Linux test, signed locally with a disposable test key.
Before the write, both original 64 MiB reads of `boot_a` matched the
verified firmware image and a fresh live digest. Only `boot_a` was
targeted. The [local test](ram.md#first-handset-run) produced both
expected markers. The owner then returned to bootloader Fastboot
through the physical buttons. Slot A was still active.

The original `boot_a` was written back from the first capture.
Before both writes, the host's attempt to fetch the first MiB of
`super` was rejected. Each actual `boot_a` transfer and write reported
OKAY. After rebooting into Android on A, we checked the result against
the phone itself.

- Normal boot completed on V01.00.14, kernel 6.1.145. The bootloader
  remained unlocked. The vbmeta digest matched the pre-test value.
- Full SHA-256 reads of boot, init_boot, vendor_boot, dtbo, vbmeta,
  vbmeta_system, vbmeta_vendor and lk on each slot matched both saved
  captures for all 16 partitions.
- No slot switch, GPT edit, vbmeta change or wipe was requested. The
  digest comparison covers only those 16 partitions. No whole-disk
  rollback, recovery without Fastboot or Android boot through the
  experimental menu was tested.

### Restore after the USB Debian trial

The later [Debian RAM trial](ram.md#debian-13-on-the-handset) repeated
the same single-partition procedure with a different receiver image.
The owner returned to Fastboot using the physical keys. After restoring
the first original capture of boot_a, Android returned on slot A. All
16 boot-chain partition digests matched both the immediate preflight
and the earlier restored state. The original caveats still apply.

### Restore after the interactive terminal trial

After the [interactive session](usb.md#handset-terminal-results), the
owner used the physical Fastboot entry again. The original boot_a was
restored from the first same-device capture. Android booted normally
on A. Live digests for both sets of eight boot-chain partitions matched
the immediate preflight, the prior restore and the paired backup files.

### Restore after the UFS trial

After [native UFS discovery](ufs-trial.md) the operator returned via
physical Fastboot. We wrote back the same-device original `boot_a` and
booted Android on A. Both slots' 16 boot-chain digests matched preflight,
the previous restore and the two sets of backup hashes. Android's vbmeta
digest also matched preflight. The protective MBR, both GPT headers and
both partition arrays matched the five saved SHA-256 values. This checks
36 KiB of partition metadata in addition to the boot-chain reads. No
whole-disk comparison was made.

We repeated the restore after the [USB rescue inventory](rescue.md#handset-inventory).
Fastboot reported an unsupported attempt to fetch the start of `super`
on both transfers. Sending and writing `boot_a` succeeded each time.
After restoring the original image we booted Android on A, read back
the 16 boot-chain partitions and checked the same five GPT regions.
All digests matched preflight, including Android's reported vbmeta digest.
We did not write or verify the full `super` partition.

### Restore after the two-entry trial

The [two-entry preflight](preflight.md#handset-results) removed the
Android entry from the temporary menu. The separate hardware-key route
to stock Fastboot still worked. Both transfers showed the same unsupported
`super` fetch as before. Fastboot acknowledged sending and writing
`boot_a` each time. After restoring the original, Android started on A.
All 16 boot-chain digests, the vbmeta digest and the five GPT regions
matched. The size of the user LUN and the index of `userdata` also matched.

We did not format `userdata`. After a future installation, restoring
`boot_a` alone cannot undo a change of filesystem or restore Android data.

## Recovery and Linux projects compared on V01.00.14

The first question for each procedure is what it has already changed
by the time the first backup can be read. The second is which part of
the boot chain must still work to use that backup.

### First backup and cold boot on the standard Titan 2

Tinux keeps the native Linux and Debian boot path. These observations
concern recovery and first execution only. TWRP is one example of how
others obtained read access after changing the phone. It is not a
dependency of the Tinux design.

**What existed before the first write?** The
[Serlk alpha1 instructions](https://github.com/Serlk/titan2-tools/blob/alpha1/README.md#L29-L39)
accept either matching firmware files or reads from an already rooted
phone. They request five A-slot images with checksums. The
[four early trials](https://github.com/Serlk/titan2-docs/blob/c5efd47f5de3e1d00cab8711050aed48f27332be/docs/boot-attempts.md)
report rollback through LK Fastboot. The
[alpha1 restore script](https://github.com/Serlk/titan2-tools/blob/alpha1/scripts/restore-stock-boot.sh)
verifies the manifest but writes only boot, init_boot, vendor_boot and
dtbo on A. It leaves vbmeta out. On .14 those four OTA files span the
reported partition lengths. The vbmeta file covers 8,192 of 8,388,608
bytes. File lengths alone cannot establish the prior on-device state.

The later [dual boot guide](https://github.com/Serlk/titan2-docs/blob/c5efd47f5de3e1d00cab8711050aed48f27332be/docs/DUALBOOT.md)
prefers offline reads for mutable radio data. The author's
[TWRP announcement, post 3152](https://4pda.to/forum/index.php?showtopic=1106822&st=3140)
marked the built-in partition backup and restore functions untested
at publication. This is distinct from copying raw partitions over ADB.
The [other Titan 2 readback playbook](https://github.com/npushkarev/titan2-linux/blob/104fd4346d5b31b258988df12ab636ed8cc77c67/ansible/playbooks/native-readback-boot-partitions.yml)
starts in running Linux and records five hashes and lengths in JSON.
Neither project documents a repeatable first full dump on an unmodified
production .14 installation. A [V6 recovery report](https://www.reddit.com/r/unihertz/comments/1tyeeqo/is_my_titan_2_dead/)
describes a successful reinstallation with no verified region, build
or pre-write readback.

**Where does Linux start?** The first two Serlk attempts stopped in LK
before kernel entry. In the third, USB worked despite a frozen panel.
Their first tests passed a custom device tree through LK. We rechecked
the .14 stock base and overlay against the LK bytes. The merged static
tree has enabled SCP, VCP, APU and SCP audio mailbox nodes with four
nonzero ADSP reservations. Preserve the stock inputs for LK. The
[menu](https://github.com/Serlk/titan2-boot/tree/358b88c8a3c011d0d83d7c8aa285171d324432a7)
can hand a separate DTB to Linux later. The first local handset run
reached the initramfs, but did not capture the final Linux device tree.

**What must work with the cable unplugged?** The
[early Titan 2 initramfs](https://github.com/Serlk/titan2-tools/blob/alpha1/tools/initramfs/rootfs/etc/t2/rc.init)
starts USB in the background and emits a local status message. The
[other port](https://github.com/npushkarev/titan2-linux/blob/104fd4346d5b31b258988df12ab636ed8cc77c67/README.md)
reports 14 cold-boot services. That count measures services, not
independent boot cycles. Neither record specifies the full unplugged
power-off test below.

1. From normal shutdown, unplugged and on battery, power on and select
   native Linux. Require a local kernel/initramfs signal before waiting
   for USB. Record the first observable stage, then test a late cable
   connection separately. Keep the physical Fastboot path available.
2. The separate USB lab pack defaults to Android. Linux selection has the
   kernel, DTB and 18,893,608-byte receiver inside the pack. The receiver
   requires USB enumeration and a separate 75,827,128-byte stream.
   The existing 18,653,184 bytes of free boot space cannot accommodate
   that stream as-is. A USB-fed Debian boot is a separate test.
3. For a standalone Debian result, start again from shutdown with no
   cable and verify local systemd as PID 1 and usable keyboard input.
   Record warm reboots and charging-only starts separately. The
   [single partition restore](#single-partition-restore) followed a
   cabled reboot with a local initramfs. The installed Debian system later passed a
   [cold boot on battery](power.md#cold-boot-on-battery).

### Titan 2 TWRP

Serlk's [3.7.1 prerelease](https://github.com/Serlk/titan2-twrp/releases/tag/twrp-titan2-20261024)
targets this firmware. Its [installation guide](https://github.com/Serlk/titan2-twrp/blob/1d1c3ce6958ea9f4eef8194d3aada88a6ae28313/docs/INSTALL.md)
describes rebuilding the v4 vendor image on the host with a new
RECOVERY fragment, then writing the resulting image to `vendor_boot_a`.
The fragment and the vendor image both lack a kernel. Neither is a
standalone [Fastboot boot image](https://android.googlesource.com/platform/system/core/+/refs/heads/main/fastboot/fastboot.cpp#662).
No successful temporary boot on this exact stock build was established.

A stock firmware file can supply the original bytes for offline work.
A dump obtained only after installing TWRP would already contain that
change. Label the source and time of each file. Keep the original
and subsequent captures separate. The [pre-decryption script](https://github.com/Serlk/titan2-twrp/blob/b7f90476d5cafbd6cd63b4470f90a474f56ad1f3/device/unihertz/Titan2/recovery/root/system/bin/prepdecrypt.sh)
mounts `protect1` without a read-only flag. The guide reports automatic
metadata processing, and the [maintainer](https://github.com/Serlk/titan2-twrp#data-decryption)
reports that PIN verification updates Gatekeeper state there.
Skipping the PIN alone cannot establish write isolation. The guide
also warns that a pending recovery command can take precedence over
the physical boot menu. The previously tested button path matters.

### Offline size check

The [tagged builder](https://github.com/Serlk/titan2-twrp/blob/b7f90476d5cafbd6cd63b4470f90a474f56ad1f3/tools/titan2-twrp-vendor-boot.py)
matched the release metadata SHA-256. No third-party code was run.
The TWRP fragment length came from [release metadata](https://api.github.com/repos/Serlk/titan2-twrp/releases/tags/twrp-titan2-20261024).
The fragment itself was neither downloaded nor validated. We checked
the original OTA inputs with `tools/stock_boot.py` and applied the
builder's arithmetic independently.

| Component | Bytes |
| --- | ---: |
| Stock PLATFORM | 25,339,543 |
| Stock RECOVERY, replaced in the estimate | 1,665,018 |
| Prerelease RECOVERY | 30,168,292 |
| Stock init_boot ramdisk | 3,093,838 |
| Static vendor bootconfig | 0 |
| Builder's allowance for LK | 1,024 |
| Estimated combined LK use | 58,602,697 |
| Left in the reported 64 MiB region | 8,506,167 |

The separate vendor image estimate is 55,844,864 bytes. Align each
of the header, combined vendor ramdisk, DTB, table and bootconfig to
4,096 bytes. The builder rewrites the header and table and stops at
the padded components. The verified 67,108,864-byte stock file has
an AVB footer and a 27,340,800-byte original image extent. The
repacked layout omits the original footer. These capacity checks
cannot establish LK acceptance with stock vbmeta, successful startup
or recovery. No image was built or sent in this comparison.

### What to preserve

Cross-checking the handset's saved by-name inventory against the
factory UFS scatter found the following entries, all with no factory
file and no download flag. The sizes describe the factory layout.
Confirm actual block lengths in a supported read environment before
using them to validate a capture.

| Group | Names | Factory bytes, in order |
| --- | --- | --- |
| Radio and device parameters | nvram, nvdata, nvcfg, proinfo | 67,108,864 / 83,886,080 / 33,554,432 / 3,145,728 |
| Protected records | protect1, protect2 | 8,388,608 / 8,388,608 |
| Encryption and boot state | metadata, misc | 77,561,856 / 524,288 |

These eight entries total 282,558,464 bytes. Keep them private.
Do not replay transient boot commands, old encryption state or trusted
storage by default. A separate `persist` name used by some projects
was absent from both lists. Retain the [boot partition checks](bringup.md#backup-boundaries)
and separately account for both GPT copies before any partition change.
A restore of a boot image, a GPT rollback and a recovery of user data
each require different evidence.

### Lessons for the first Debian boot

- [Serlk's dual boot](https://github.com/Serlk/titan2-docs/blob/c5efd47f5de3e1d00cab8711050aed48f27332be/docs/INSTALL-LINUX.md)
  used crDroid 16 on the .14 base. Its backup step follows changes
  to vbmeta and vendor_boot. The guide tests the menu before resizing
  userdata. Its [menu builder](https://github.com/Serlk/titan2-tools/blob/d3f83853e8f01f7ab197faa5756c0a5945d2cd7a/scripts/make-bootmenu.sh)
  also permits an initramfs-only payload without the menu's UFS reader.
  Keep the separate Tinux kernel and device tree storage checks. A RAM
  root still needs a way to load the kernel. For later disk boots,
  retain the previous kernel, DTB, initramfs and matching modules
  together, independently of Debian user-space updates.
- [npushkarev's Titan 2](https://github.com/npushkarev/titan2-linux/blob/104fd4346d5b31b258988df12ab636ed8cc77c67/docs/architecture.md)
  provides examples of early USB diagnostics and storage checks.
  Its [slot B setup](https://github.com/npushkarev/titan2-linux/blob/104fd4346d5b31b258988df12ab636ed8cc77c67/platform-driver/native-boot-menu/README.md)
  used .10 Android, changed firmware and super metadata and repurposed
  a GPT entry. Preserve both slots on this .14 handset.
- [CMF Phone 1](https://github.com/rajmahavir/cmf-mainline/blob/b61fe9ca0dadb59e8e56780a7b417371b82ce591/docs/guide/03-boot-image.md)
  shares MT6878. The author reports rejection of temporary Fastboot
  boot there. Its [preparation](https://github.com/rajmahavir/cmf-mainline/blob/b61fe9ca0dadb59e8e56780a7b417371b82ce591/docs/guide/01-prepare.md)
  changes init_boot before backup and excludes super and userdata.
  Reuse the idea of [early USB diagnostics](https://github.com/rajmahavir/cmf-mainline/blob/b61fe9ca0dadb59e8e56780a7b417371b82ce591/docs/guide/05-first-boot.md)
  through the existing bounded Tinux protocol. Test the Titan loader
  separately.
- [Mobian porting](https://wiki.debian.org/Mobian/Porting) separates
  kernel packaging from root filesystem construction. Keep Debian
  stable as the base. Version the Titan-specific components together
  and require a separate deployment decision for boot partition writes.
