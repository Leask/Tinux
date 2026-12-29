# UFS discovery on Android and QEMU

**Decision. Keep UFS disabled in the handset Linux build.** We now know
where the saved partition layout appears in Android. The virtual experiment
can detect writable disks after discovery. It cannot protect physical media
while a driver is loading.

## What the phone exposed

Two consecutive Android sysfs snapshots on the standard Titan 2 with TEE
V01.00.14 agreed byte for byte. The Android device tree uses
`/soc/ufshci@112b0000`. The [Linux board](ram.md#inputs-and-toolchain)
uses `/soc@0/ufshci@112b0000`. The controller address agrees. Neither
the device-tree spelling nor a name such as `sdc` is portable across boots.

| Android-visible unit | Observation |
| --- | --- |
| Data LUNs 0 and 1 | Two 4 MiB disks with 4096-byte logical blocks. Their size alone does not establish which one boots. |
| Data LUN 2 | Every one of the 77 GPT indices, start offsets and lengths matched the saved [paired GPT](storage.md). Each 4096-byte logical block corresponds to eight 512-byte reporting units. |
| Well-known LUNs | The SCSI addresses for boot, RPMB and device management were present separately. Their presence says nothing about access to their contents. |

All three parent disks and all 77 partitions reported `ro=0` under Android.
The observations came from existing sysfs properties. No block data,
persistent device identifiers or partition labels are needed in a snapshot.
The scope is the SCSI host, its SCSI devices and the `sd*` block nodes
visible to that kernel. Hidden units and other device classes remain outside
the check.

[The kernel UFS constants](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/include/ufs/ufs.h)
and [SCSI mapping](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/ufs/core/ufshcd.c)
explain the three extra SCSI addresses. Treating these as three more
ordinary disks would give a misleading inventory.

## Compare private captures

[The snapshot script](../tools/scsi_snapshot.sh) reads sysfs and writes
only to standard output. Its default mode is specific to this Android
build. Some attributes were inaccessible to the normal Android shell.
Collect two separate snapshots only with authorized read access. Stop if
either capture fails. Keep the captures and the recovery set private.
Use an external working directory and run the comparison on the host.

```sh
python3 -I -B tools/scsi_topology.py "$BACKUP" "$FIRST" "$SECOND"
```

The checker first validates the recovery set. It follows the host, SCSI
address and block parent relationships recorded in both captures. It
requires one controller, the expected LUNs, exact disk geometry and the
complete ordered GPT mapping, independent of directory enumeration order.
A topology match can include writable nodes. The [separate report
check](storage.md#compare-two-offline-reports) also requires read-only,
mount, swap and holder observations. Neither check changes device state.

## Reproduce the virtual experiment

Use a clean copy of the [pinned source and toolchain](ram.md#inputs-and-toolchain)
in an isolated Debian 13 arm64 builder. Set `LINUX` to the source directory
and `TINUX` to the source-only project checkout, both absolute paths. This
build uses a dedicated PCI controller configuration. Never use its Image
in a phone boot pack.

```sh
cd "$LINUX"
make ARCH=arm64 LLVM=-21 KCONFIG_ALLCONFIG="$TINUX/configs/ufs_qemu.config" allnoconfig
grep -Fx 'CONFIG_SCSI_UFSHCD_PCI=y' .config
grep -Fx '# CONFIG_SCSI_UFSHCD_PLATFORM is not set' .config
make ARCH=arm64 LLVM=-21 -j8 Image
```

On the Apple Silicon host, use QEMU with HVF and [UFS emulation](https://www.qemu.org/docs/master/system/devices/ufs.html).
The test used QEMU 11.2.0, the resulting Linux 7.2.0
`arch/arm64/boot/Image` and the Debian arm64 cloud initrd from the
[host experiments](getting-started.md). The guest uses the initrd's
shell utilities and built-in kernel drivers. Set `IMAGE` and `INITRD`
to the verified files and `WORK` to an existing private directory.
Use absolute paths outside the repository. Each output directory must
be new. Run the cases sequentially from the Tinux checkout.

```sh
for mode in readonly writable missing; do
    python3 -I -B tests/ufs_qemu.py "$IMAGE" "$INITRD" \
        "$WORK/ufs-$mode" --case "$mode" || exit 1
done
```

The runner creates its own small synthetic disk images and never takes a
disk path as input. It samples sysfs twice, waits for poweroff, checks
the serial log and command trace and compares the image digests. The host
classifies each result **after** the guest exits. A passing negative
control means that the host detected the expected fault. No installer
or writable phone operation follows a pass.

| Case | Recorded result |
| --- | --- |
| Three read-only backends | All 80 nodes reported read-only. The host accepted both snapshots. |
| Three writable backends | All 80 nodes reported writable. The host rejected the inventory. |
| LUN 1 omitted | The host detected the missing SCSI unit and its missing disk. |

All synthetic disk hashes stayed unchanged across these runs. In a
separate calibration, a one-byte change on a disposable synthetic disk
produced both a SCSI WRITE(10) and a QEMU backend write event. The runner
does not perform that calibration. The offline tests inject write and
discard events into the parser.

## What still blocks a hardware trial

Even with read-only backends the trace included four WRITE ATTR requests,
one SET FLAG and one CLEAR FLAG. These are UFS management requests. The
trace does not identify all parameters or show that settings persisted.
A stable data image cannot rule out controller state changes.

- [The pinned UFS core](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/ufs/core/ufshcd.c#L4942-L4978)
  sets the device initialization flag. Also review write booster policy,
  RTC updates, power transitions and shutdown.
- [SCSI disk revalidation](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/scsi/sd.c#L3045-L3104)
  can clear and reread the write-protect state. A one-time userspace
  read-only setting leaves a window before the first observation.
- The next experiment needs a guest-side protection mechanism that
  survives reprobe on a writable synthetic backend. Include passthrough
  commands, all block nodes, unexpected devices and busy-node checks.
  Review the MediaTek controller and PHY independently before considering
  a physical test. QEMU's PCI controller cannot exercise those drivers.
