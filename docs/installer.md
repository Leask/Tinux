# Debian installer on virtual UFS

This is a QEMU test harness for the Titan 2 port. The selectable boot
entries are Debian and USB rescue. The installer is a separate initramfs
and is absent from that menu. These artifacts contain synthetic disk
identifiers, test services and a virtual USB relay. Keep them off phones.

## What ran

| Guest | Observed result |
| --- | --- |
| Install | The Mac sent the Debian 13 arm64 root through the simulated USB gadget. The receiver verified the compressed and raw images and required a final ACK. It created Btrfs, populated `@`, prepared `@swap` and rechecked the locks. |
| Install again | The one-use marker was gone. The second request stopped before enabling writes. |
| Two disk boots | The same virtual loader pack booted Debian twice without the USB transport. The second boot read a marker in `/home` and compared it to the persistent machine ID. Both boots checked an active 8 GiB swapfile. |
| Root name lost | A separate test boot renamed `@` to `@saved`. The regular boot entry requested rescue and stopped before opening the disk for writes. |
| Rescue | The Mac provided an independent Debian RAM root. Inspection reported `ROOT_MISSING` and left the renamed subvolume in place. |
| Invalid plan or transfer | A wrong expected backup GPT digest and a damaged USB payload both stopped without writes. |
| Provisioner failure | On a fresh fixture the test exited after mkfs and before copying Debian. The installer unmounted and resealed the disk. A repeat wrote nothing. Rescue reported `ROOT_MISSING`. |

The menu test uses the QEMU build of the upstream Titan 2 bootloader,
two different Linux kernels and a common initramfs. Both unsigned packs
occupied 51,400,704 bytes in a 64 MiB budget. Only the test default
changes between the menu configurations. QEMU uses a zero timeout to
exercise each default. The test checks actual loader output for the
selected entry. It does not emulate physical key presses or automatic
failover. The disk boot uses a transient systemd check and shuts down.
There is no persistent login account in this experiment.

## Write boundaries

1. The [harness](../tests/install_qemu.py) creates three new writable
   images in a fresh directory. The 12 GiB synthetic `userdata` begins
   at 8 MiB in LUN 2. Its ordinal, sizes and test marker only apply to
   these fixtures. There is no physical disk target argument.
2. The standard [UFS helper](../tools/ufs_guard.c) can only lock and
   check disks. The separately compiled `TINUX_UFS_LAB` variant has two
   additional PID 1 operations for this PCI fixture. The installer
   checks the controller, three LUNs, 77 extents, live label, both
   GPT areas and the one-use marker. Installed boots check the expected
   Btrfs UUID, a root marker and `@/sbin/init` before opening writes.
3. The raw parent must accept writes for a partition to be writable.
   The guard checks that all siblings remain read-only when it clears
   the parent flag, then verifies the selected child and every other
   node. The trusted formatter sees one block node in a private
   `/dev`. The chroot limits accidental device access. It does not
   isolate a malicious root process. Device registration via
   `/dev/btrfs-control` is unavailable there. Explicit single-device
   mounting and subsequent checks still succeed.
4. The formatter rejects existing filesystem signatures, consumes the
   marker, runs mkfs without force or discard and calls the shared
   [provisioner](../tools/provision_root.sh). A failed copy cannot
   authorize a second format. The [persistent layout](persistence.md)
   keeps home in the system subvolume. The swapfile stays outside it.
5. After each poweroff, the host verifies QEMU SCSI commands and block
   write offsets and lengths. It also compares the SHA-256 of both small
   LUNs and **all bytes before and after** `userdata` on LUN 2. Rejection
   and rescue runs must show zero media writes. The tests still observe
   controller management operations and cache flushes.

## Reproduce on Apple Silicon

Start with the [USB rescue lab](rescue.md#reproduce-on-apple-silicon).
Use the same verified `rescue-virt` kernel, config, wire image, helpers,
cloud initrd and read-only lock helper. Add the uncompressed `persistent`
kernel and its resolved configuration from the [disk lab](persistence.md#reproduce-in-qemu).
Obtain the [pinned packer and QEMU loader](usb.md#menu-build-and-replay)
and record the loader digest. All paths should be absolute, private and
external to this repository. Use a new output directory on a filesystem
that supports sparse files. Only the new synthetic files are attached as
UFS drives. QEMU runs without a network adapter.

```sh
zig cc -target aarch64-linux-musl -std=c11 -O2 -Wall -Wextra -Werror \
    -DTINUX_UFS_LAB -static -s tools/ufs_guard.c -o "$WORK/lab-guard"
shasum -a 256 "$WORK/lab-guard"
```

Record the new helper digest as `LAB_SHA256`. Keep the normal helper and
its digest separate. With both sets of verified inputs, run

```sh
run_install_test() {
    python3 -I -B tests/install_qemu.py "$@" \
        --kernel "$KERNEL" --kernel-sha256 "$KERNEL_SHA256" \
        --config "$CONFIG" --config-sha256 "$CONFIG_SHA256" \
        --disk-kernel "$DISK_KERNEL" --disk-kernel-sha256 "$DISK_KERNEL_SHA256" \
        --disk-config "$DISK_CONFIG" --disk-config-sha256 "$DISK_CONFIG_SHA256" \
        --initrd "$INITRD" --initrd-sha256 "$INITRD_SHA256" \
        --wire "$WIRE" --wire-sha256 "$WIRE_SHA256" \
        --helpers "$HELPERS" --helpers-sha256 "$HELPERS_SHA256" \
        --lock "$WORK/ufs-guard" --lock-sha256 "$LOCK_SHA256" \
        --lab "$WORK/lab-guard" --lab-sha256 "$LAB_SHA256" \
        --root-sha256 "$ROOT_SHA256"
}
run_install_test "$WORK/complete" --packer "$MENU/tools/mkpack.py" \
    --loader "$VIRTUAL_LOADER" --loader-sha256 "$VIRTUAL_LOADER_SHA256"
run_install_test "$WORK/interrupted" --interrupt
```

## Before installing on hardware

The [handset rescue trial](rescue.md#handset-inventory) verified RAM boot
and read-only inventory with Android intact. The installer deliberately
accepts only a new virtual target. A phone needs its own verified write
policy, a recovery route for an incomplete install, local credentials
and an explicit decision about encryption of the root and swapfile.
The [two-entry preflight](preflight.md) requires manual selection in
all modes. Power-off charging and Recovery still need hardware tests. A controlled failed provisioner does not test sudden
power loss. Formatting real `userdata` would remove Android data and
the normal Android fallback. Restoring only `boot_a` would no longer
restore that installation.
