# Independent USB rescue in RAM

The first rescue operation is diagnosis. With the kernel and receiver
already running, the Mac supplies a hash-pinned Debian 13 arm64 root.
Neither the initramfs nor systemd needs an installed root or swapfile.
The receiver disconnects the transport, switches to tmpfs, runs one
[fixed inspection](../tools/rescue.sh) and powers off. No network, login,
command channel, automatic repair or normal Android service is involved.

**What this covers.** Missing or damaged Linux storage after the rescue
kernel starts. The [boot menu](usb.md#menu-build-and-replay), its kernel,
DTB and initramfs must still be readable. A missing virtual disk exercises
the Linux path only. A real phone with failed UFS may never reach that
point. This firmware [rejected temporary Fastboot boot](recovery.md#single-partition-restore).
Preserve physical Fastboot access and external copies of working images.

## Handset inventory

For a LUKS2 root, see the [separate inspection experiment](inspection.md).
The original inventory path does not request a passphrase.

The fifth cabled test used `--rescue inventory` on the standard Titan 2,
worldwide TEE V01.00.14, slot A. We built a new receiver from the two
matching GPT captures and checked the live layout first. The operator
selected Linux in the temporary menu. Android storage was intact.

| Time from the Mac's reboot request | Observation |
| --- | --- |
| About 27 s | The Mac matched the RAM gadget on the same USB port and started the transfer. |
| About 40 s | The phone acknowledged the 1 GiB Debian root digest. |
| About 43 s | The Mac identified the new status endpoint and received `TINUX4 INVENTORY_OK`. |

These times include manual menu selection. The final frame requires
Debian 13 on tmpfs, systemd as PID 1, no swap, a successful check of
three disks and 77 partitions, and a final read-only check. Inventory
mode skips filesystem probes and mounts on internal storage.

After shutdown the operator used the physical Fastboot entry. We
[restored and checked the original boot image](recovery.md#restore-after-the-ufs-trial).
This demonstrates a working RAM diagnostic path with a readable boot
partition. Btrfs inspection and missing-disk cases have only run in
QEMU. This trial did not repair or reinstall an internal OS.

## How inspection is selected

The original [UFS trial](ufs-trial.md) still requires all 77 partitions
before transfer. Rescue requires a separate receiver and boot option.
The kernel has built-in Btrfs and no swap. The guard seals visible SCSI
disks and partitions with `BLKROSET` before accepting the payload.
It checks `BLKROGET`, sysfs, holders and mount state repeatedly, including
after handoff. A foreign block device or failed protection stops the trial.

- `--rescue inventory` compares the controller, LUNs and all 77 partition
  extents to the private baseline. It never probes filesystem contents.
- `--rescue inspect` also requires a unique live `userdata` label at the
  ordinal derived from both verified GPT copies. It probes only this
  partition and only attempts a mount for an unambiguous Btrfs signature.
  The top level must be ID 5, read-only, with `nodev,nosuid,noexec`.
  [Btrfs mount options](https://btrfs.readthedocs.io/en/latest/Administration.html)
  include `rescue=nologreplay` because even a read-only mount can replay the tree
  log. The tested kernel rejected the older standalone `nologreplay`.
  Use `skip_balance` to suppress automatic balance resumption.

The receiver never runs installed software. The layout check tests for
real `@` and `@swap` subvolume roots, then unmounts and checks protection
again. These names and extents cannot authenticate a disk. The check
cannot certify the contents of Debian, the swapfile or bootability.
The [offline root exchange](persistence.md) is separate and never
called here. Driver initialization precedes the write guards. See the
[limits of the PCI experiment](ufs.md#limits-of-the-pci-experiment).

## Reproduce on Apple Silicon

Use a new work directory outside the checkout. Follow the [UFS build
recipe](ufs-trial.md#reproduce-the-host-checks) for the pinned inputs and
static arm64 guard. In fresh offline builders compile
`TINUX_TARGET=rescue-virt` for the tests and `TINUX_TARGET=rescue` for
the board. Only the virtual kernel includes the dummy USB controller
and host ACM driver. Use the [persistent Debian base](persistence.md#reproduce-in-qemu)
with `btrfs-progs` for the 1 GiB ext4 input. Generate the helpers and
compressed wire payload from that same input using the
[diskless receiver recipe](bringup.md#diskless-linux-receiver) with
`--case board` and its diskless `mtu3` kernel. Only reuse `helpers.tar`
and `root.ext4.gz`. The rescue tests build their own receiver.

Use the uncompressed virtual `Image` and its resolved `.config`. Verify
each input against a previously recorded SHA-256. The runner creates
synthetic GPTs and new writable QEMU files. It accepts no disk device
or phone backup as a target.

```sh
for mode in absent geometry label inventory blank bad-super damaged \
    root-missing swap-missing healthy corrupt bad-ack; do
    python3 -I -B tests/rescue_qemu.py "$WORK/rescue-$mode" --case "$mode" \
        --kernel "$KERNEL" --kernel-sha256 "$KERNEL_SHA256" \
        --rootfs "$ROOTFS" --root-sha256 "$ROOT_SHA256" \
        --initrd "$INITRD" --initrd-sha256 "$INITRD_SHA256" \
        --config "$CONFIG" --config-sha256 "$CONFIG_SHA256" \
        --helpers "$HELPERS" --helpers-sha256 "$HELPERS_SHA256" \
        --wire "$WIRE" --wire-sha256 "$WIRE_SHA256" \
        --lock "$WORK/ufs-guard" --lock-sha256 "$LOCK_SHA256" || exit 1
done
```

## Reading results

| Test | Expected result | Meaning |
| --- | --- | --- |
| `absent` | `ABSENT` | No SCSI disk visible at inspection time |
| `geometry`, `label` | `LAYOUT_MISMATCH` | Changed extent or untrusted live label, no filesystem probe |
| `inventory` | `INVENTORY_OK` | Topology and geometry matched, no filesystem probe requested |
| `blank`, `bad-super` | `NO_BTRFS_ID` | No recognized Btrfs signature, possibly damaged or encrypted |
| `damaged` | `UNREADABLE` | Primary signature recognized, referenced trees unavailable |
| `root-missing` | `ROOT_MISSING` | A plain directory cannot stand in for `@` |
| `swap-missing` | `SWAP_MISSING` | A symlink cannot stand in for `@swap` |
| `healthy` | `LAYOUT_OK` | Both subvolume roots present |
| `corrupt`, `bad-ack` | Rejected before handoff | Modified wire payload or incorrect acknowledgement |

All twelve scenarios passed with the Debian 13 arm64 payload.
The ten valid transfers reached systemd on tmpfs. The two wire faults
stopped in the initramfs. The four original UFS trial cases also passed.

The test suite uses QEMU virt, a PCI UFS controller and a USB gadget on
the kernel dummy bus. The Mac connects through a local socket and a
virtio relay. A separate guest makes the 256 MiB fixtures on a blank
virtio disk. The rescue guest never sees the setup guest's ext4 disk.
The layout tests use empty subvolumes. The [persistent-root trial](persistence.md)
tests the full Debian filesystem, rollback and 8 GiB swap separately.

The runner checks ordered serial markers through poweroff, QEMU storage
traces and before/after SHA-256 of every UFS image. For disk-backed tests
it also checks reads inside the synthetic `userdata` range beyond the
sizes of the two small LUNs. This detects the probe in these fixtures.
UFS management commands and cache
flushes are visible even with unchanged media. This regression test
cannot prevent hardware writes.

## Board preparation

Use the board kernel, its matching configuration and DTB. The [receiver
builder](../tools/ufs_receiver.py) accepts the same `--initrd`, `--config`,
`--helpers`, `--lock`, `--wire` and hash arguments above, a new output
directory, `--backup` for the private paired GPT files, and an explicit
`--rescue inventory` or `--rescue inspect`. Use `capacity-rescue` with
[the menu tool](usb.md#menu-build-and-replay) for offline packaging.
Keep the default Android entry only for pre-installation trials with
intact Android storage. Never boot it against a Linux installation.

The existing USB sender transfers the payload. On the board the
[status reader](../tools/tty_status.py) with `--rescue` accepts one fixed
`TINUX4` result on the separately verified, re-enumerated port. The frames
do not authenticate a peer. A transfer ACK, display timeout or disconnect
does not count as a successful diagnosis.

With a synthetic geometry profile the unsigned board inventory pack
occupied 49,123,328 bytes, leaving 17,985,536 bytes in the 64 MiB budget.
The board receiver rejected QEMU before USB binding. These files use
fictional disk geometry and must stay off the phone.

The [handset trial](#handset-inventory) used a separate device-specific
receiver. The unsigned pack had the same size as the synthetic pack.
The signed test image occupied the full 64 MiB partition. Each test
requires its own verified inputs and a plan for restoring the original
boot image.
