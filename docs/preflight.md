# Two Linux entries before installation

This experiment asks whether the disk kernel and a separate RAM rescue
kernel can share a single Titan 2 boot image while the original Android
data remains intact. The [installer](installer.md) still runs only on
synthetic UFS in QEMU. This preflight has no installer or disk-root init.

## Menu

The [upstream loader](https://github.com/Serlk/titan2-boot/tree/358b88c8a3c011d0d83d7c8aa285171d324432a7)
can forward a nonstandard LK boot mode to an Android entry. Without that
entry, the usual countdown or immediate default can still run. A powered
cable after shutdown could then start another test. The private preflight
build disables both automatic paths for every mode, including normal and
software reboot. An operator must stay nearby. A stopped menu can consume
battery, and its appearance gives no evidence of working charge control.

| Entry | Scope | Completion |
| --- | --- | --- |
| Debian (check only) | The disk kernel runs a dedicated initramfs PID 1. It checks the running kernel config, empty swap list, expected UFS controller, read-only state of three disks and 77 partitions, and the unique position of `userdata`. It compares five GPT fragments against both saved reads and repeats the read-only check. | `TINUX DISK CHECK OK` on the console, then a restart request. No Debian root is mounted. |
| USB Rescue | The separate rescue kernel has swap disabled. It verifies the Debian root sent by the Mac, starts Debian in RAM and repeats the [inventory](rescue.md#handset-inventory). | `TINUX4 INVENTORY_OK` over USB, then a power-off request. |

The first entry has no host transport. Read its result on the display.
The second entry provides no evidence of the first entry's outcome.
The upstream Fastboot, Recovery and Reboot actions are still visible.
Recovery cannot be assumed to start stock Android while this image is in
place. Keep the independent hardware-key path to Fastboot and the two
matching original boot images available. Neither test establishes
recovery after loss of Fastboot or after erasing Android data.

The pack includes both compressed kernels, a shared DTB and an initramfs.
`UFS off` applies to the menu itself. Linux enumerates UFS before PID 1
can set read-only flags. Those flags restrict subsequent block writes.
They cannot prevent controller initialization or protect against faulty
kernel drivers. The preflight build has no path to enable writes from
the virtual installer. The board pack uses the stock OS version field
and contains no Android kernel. It must stay private because its checks
include device-specific GPT digests.

## Handset results

On the standard Titan 2 with worldwide TEE firmware V01.00.14 we tested
the [preflight code](https://github.com/Leask/Tinux/commit/8e29c04)
with the cable connected. The unsigned pack occupied 51,396,608 bytes.
We temporarily replaced only `boot_a` with the locally test-signed image.

1. The operator selected **Debian (check only)**, saw
   `DISK CHECK OK` on the phone and observed an automatic restart
   back to the manual menu. The preflight ran entirely in initramfs.
2. The operator selected **USB Rescue**. The Mac matched the new USB
   endpoint on the original port. The receiver acknowledged the verified
   image 13.6 seconds after the send began. The second endpoint reported
   `INVENTORY_OK` after Debian started in RAM.
3. After shutdown or the charging screen, the operator used the hardware
   buttons to enter stock Fastboot. We [restored the original image](recovery.md#restore-after-the-two-entry-trial)
   and confirmed the boot-chain and partition metadata.

This run establishes a manual path back to RAM rescue after a successful
software restart. It leaves power-off charging, Recovery, the menu's own
Fastboot action, boot with the cable removed, and an interrupted installation
on real UFS untested. Android data was still in place throughout the test.

## QEMU results

The virtual loader reached the manual wait point for LK modes 0, 3, 2,
8, 9 and 255, a missing tag and a short tag. A PL011 test input replaces
the keypad in this build only. The harness sent an invalid key first,
then selected each entry in a fresh VM. The disk check completed and
requested reboot. A new disk GUID with unchanged names and extents
failed at `gpt`, a renamed target failed at `userdata`, and absent disks
failed at `ufs-lock`. USB rescue reached `INVENTORY_OK`. The virtual
disk hashes and traces showed no media writes. QEMU stops on reset.
These cases do not test a real restart, physical keys, panel state,
actual Recovery routing, alarm wakeups or power-off charging.

## Reproduce on Apple Silicon

Use the kernel and receiver inputs from the [installer lab](installer.md#reproduce-on-apple-silicon).
Both kernels here must be **gzip-compressed** ARM64 Images. Record their
compressed digests as `KERNEL_GZ_SHA256` and `DISK_GZ_SHA256`.
Use the regular rescue lock helper for `LOCK`. Keep the separate disk
check helper under `WORK`. All generated files belong outside the checkout.

Apply the change to a fresh private copy of the pinned loader. Keep its
upstream license and use the [same compiler setup](usb.md#menu-build-and-replay).
The build tool checks the two loader hashes separately. Investigate a
mismatch before proceeding.

```sh
python3 -I -B tools/menu_policy.py "$LOADER_SOURCE/src/main.c"
make -C "$LOADER_SOURCE" TOOLCHAIN=/usr/lib/llvm-21 qemu
zig cc -target aarch64-linux-musl -std=c11 -O2 -Wall -Wextra -Werror \
    -DTINUX_PREFLIGHT -static -s tools/ufs_guard.c -o "$WORK/readonly"
shasum -a 256 "$WORK/readonly"
```

Record that digest as `READONLY_SHA256`. Choose a fresh output directory
and run the test with a QEMU build that supports UFS and HVF.

```sh
python3 -I -B tests/preflight_qemu.py "$WORK/replay" \
    --loader "$LOADER_SOURCE/out-qemu/titan2-boot.bin" --packer "$PACKER" \
    --kernel "$KERNEL_GZ" --kernel-sha256 "$KERNEL_GZ_SHA256" \
    --config "$CONFIG" --config-sha256 "$CONFIG_SHA256" \
    --disk-kernel "$DISK_GZ" --disk-kernel-sha256 "$DISK_GZ_SHA256" \
    --disk-config "$DISK_CONFIG" --disk-config-sha256 "$DISK_CONFIG_SHA256" \
    --initrd "$INITRD" --initrd-sha256 "$INITRD_SHA256" \
    --helpers "$HELPERS" --helpers-sha256 "$HELPERS_SHA256" \
    --wire "$WIRE" --wire-sha256 "$WIRE_SHA256" --root-sha256 "$ROOT_SHA256" \
    --lock "$LOCK" --lock-sha256 "$LOCK_SHA256" \
    --readonly "$WORK/readonly" --readonly-sha256 "$READONLY_SHA256"
```
