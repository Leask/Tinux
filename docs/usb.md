# USB and boot menu experiments

**Offline lab only. No installation or recovery image is produced.**
Keep all results, especially those containing a vendor kernel, private.
The original examples below use a QEMU-only initramfs and a simulated
USB bus. See the [follow-up experiments](bringup.md) for the separate
MTU3 build, first-stage Android init and physical Fastboot test.

## Original virtual receiver results

| Check | Observation |
| --- | --- |
| Menu → Linux | QEMU version of the menu entered the 7.2.0 kernel, transferred the compressed Debian root over virtual USB, started systemd on tmpfs and powered off |
| Normal Android selection | Simulated normal boot selected the factory 6.1.145 kernel |
| Recovery selection | Simulated recovery boot selected Android even with Linux as the test default |
| Both Android paths | Kernel panic at root mount in the absence of an Android filesystem. Only the kernel entry was verified. Neither Android userspace nor recovery was tested |
| Hardware layout sample | 48,476,160 bytes packed, leaving 18,632,704 bytes in a 64 MiB boot partition |
| Hardware layout unpacked | 52,658,176 bytes, leaving 77,856,768 bytes before the LK device tree after alignment |

The sample uses the unmodified compressed Android kernel taken from a
verified V01.00.14 full OTA, a board loader, the UFS-disabled Titan 2 DTB,
the 16,077,320-byte Linux kernel and an 18,891,436-byte test initrd.
It defaults to Android and has no UFS menu entry. Actual bootability, slot
state, Android verification, bootloader behavior and rollback are separate
questions. The simulated LK inputs do not contain the phone's calibration
or memory reservations.

## USB path

Use the [RAM experiment](ram.md) with the current kernel fragment and
add `--acm` to the pinned-kernel command. The host requires the receiver
to report the expected byte count before sending. The same script tests
five scenarios. For example, use a fresh output directory for each.

```sh
for scenario in ok short corrupt disk config; do
    python3 -I -B tools/boot_ram.py "$ROOTFS" "$KERNEL" "$INITRD" \
        "$WORK/usb-$scenario" --case "$scenario" --acm \
        --sha256 "$ROOT_SHA256" --kernel-sha256 "$KERNEL_SHA256" \
        --initrd-sha256 "$INITRD_SHA256" --config-sha256 "$CONFIG_SHA256" \
        || exit 1
done
```

1. The VM checks the running kernel configuration and disk inventory.
   `acm_loop.sh` accepts exactly one controller, `dummy_udc.0`. The
   kernel provides the ACM gadget and the CDC ACM host driver. There is
   no physical USB passthrough, login, DHCP, SSH or network interface for
   the test.
2. The Mac sends data through a local socket and virtio port to a
   simulated PC in the guest. The PC stages a private copy in tmpfs, then
   sends all 75,827,128 compressed bytes from `ttyACM0` to `ttyGS0` over
   the kernel's dummy USB bus. Status messages travel back to the Mac
   through the reverse path. The receiver checks the size and SHA-256
   of the decompressed root before mounting any filesystem from it.
3. Success requires `READY`, `VERIFIED`, gadget unbinding and the Debian
   PID 1 proof. The short case sends 4096 bytes and disconnects the
   dummy controller. Corruption must elicit `REJECT` and no root mount.
   Unexpected storage or a config mismatch must stop before USB setup.

This tests the kernel USB data path and endpoint framing. It does not
measure real cable throughput or the behavior of a macOS USB serial
driver. No peer authentication is provided by the status messages.

## Menu build and replay

Use a fresh checkout at [358b88c8](https://github.com/Serlk/titan2-boot/tree/358b88c8a3c011d0d83d7c8aa285171d324432a7).
Review it before use. In the offline, unprivileged Debian arm64 builder
described in the RAM experiment, run these from the loader source tree.

```sh
make TOOLCHAIN=/usr/lib/llvm-21
make TOOLCHAIN=/usr/lib/llvm-21 qemu
sha256sum out/titan2-boot.bin out-qemu/titan2-boot.bin
```

On the host, use `out/titan2-boot.bin` for `capacity`, `capacity-local`,
`capacity-debian` and [`capacity-console`](#interactive-terminal-in-ram).
Use `out-qemu/titan2-boot.bin` for `linux`, `local`, `android` and `recovery`.
Use the matching SHA-256 each time and the DTB from the same kernel
build. The stock input must be the independently verified split-boot
v4 image. The packer digest is pinned in the tool.

The example below uses the USB lab initramfs. For `local` or
`capacity-local`, replace the initrd with the verified
[local ram.img](ram.md#local-initramfs-test-without-a-host-data-channel)
and its digest. Omit both rootfs arguments and `--wire`.
The tool checks the supplied digest. Determine the initramfs behavior
separately through its build provenance and the local QEMU run.

```sh
python3 -I -B tools/menu_lab.py "$MODE" "$WORK/menu-$MODE" \
    --packer "$MENU/tools/mkpack.py" \
    --loader "$LOADER" --loader-sha256 "$LOADER_SHA256" \
    --stock "$STOCK_BOOT" --stock-sha256 "$STOCK_SHA256" \
    --kernel "$KERNEL" --kernel-sha256 "$KERNEL_SHA256" \
    --initrd "$WORK/usb-ok/ram.img" --initrd-sha256 "$RAM_SHA256" \
    --dtb "$DTB" --dtb-sha256 "$DTB_SHA256" \
    --rootfs "$ROOTFS" --rootfs-sha256 "$ROOT_SHA256"
```

The `capacity-local` mode reproduces the first handset trial's menu
and unsigned layout offline. It uses a 20-second Android default and
a Linux entry with `console=tty0 rdinit=/tinux-init panic=5 noresume`.
It produces a private lab file only. It does not sign an image,
communicate with a phone or verify an Android fallback.

For `capacity-debian`, use the hardware [USB receiver](bringup.md#diskless-linux-receiver)
from the `board` case as the initrd with its own digest. Omit `--wire`
and both rootfs arguments. Keep the matching compressed filesystem
separate. This mode checks an unsigned board layout with the Android
default, 20-second timeout and a Linux entry requesting the Debian
systemd proof and one-key test. Keep the virtual relay out of this pack.
The USB sender must have the expected compressed and raw root hashes
before the phone starts.

The tool checks all file placements and bytes after unpacking, the OS
field, loader size field, compressed image size and decompression budget.
The QEMU runs use a generated virt DTB and synthetic boot mode. Recovery
sets the LK mode to 2. The Linux run verifies a full handoff. The Android
runs only require the correct branch and factory kernel banner.

## Interactive terminal in RAM

The console variant is a temporary, local development environment.
It does not require an Android daemon. USB carries the verified root
image into RAM. The kernel has no UFS host driver. Debian boots from
tmpfs, so all files created in this session disappear on poweroff.

### Offline build

Use the private workspace, kernel and SHA-256 arguments from the
[receiver lab](bringup.md#diskless-linux-receiver). Build the small
[VT setup helper](../tools/tty_setup.c) for arm64. For example, with
Zig and its Linux headers installed locally, run the following from
the project root. Keep the output and both caches outside Git.

```sh
export ZIG_GLOBAL_CACHE_DIR="$WORK/zig-global"
export ZIG_LOCAL_CACHE_DIR="$WORK/zig-local"
zig cc -target aarch64-linux-musl -std=c11 -O2 -Wall -Wextra -Werror \
    -static -s tools/tty_setup.c -o "$WORK/tty-setup"
shasum -a 256 "$WORK/tty-setup"
```

Supply the reviewed binary and its expected hash using
`--console-helper "$WORK/tty-setup" --console-sha256 "$HELPER_SHA256"`
with `usb_wire.py lab --case board`. Use this receiver and its hash
for `menu_lab.py capacity-console`. This mode only generates an unsigned
lab pack. Keep it private. Use the board kernel and board loader, never
a QEMU image. The script requires a disposable RAM environment.

### Local controls

The startup service enlarges the console's own 8 by 16 font to 16 by
32 pixels when supported. The expected 1440 by 1440 layout is 90
columns by 45 rows. The temporary Linux console map is independent of
Android. Hold Alt or Sym while pressing the second key.

| Keys | Action |
| --- | --- |
| Alt or Sym + Q through P | 1 through 0 |
| Alt or Sym + H, J, K, L | Left, down, up, right |
| Alt or Sym + F, D, S, A | Slash, dash, underscore, pipe |
| Alt or Sym + X, C, V, B | Colon, period, comma, equals |
| Alt or Sym + N, M, G, Z | Plus, question mark, Tab, Escape |
| Fn | Control |

The five input checks compare a single expected value on tty1. They
accept Enter to skip and time out individually after 25 seconds.
The local shell runs as UID 65534 without capabilities. The 570-second
service limit includes these prompts. Use `exit` and Enter to finish
early. Reaching the prompt alone does not prove a command worked.

### Status channel

After the USB root transfer has disconnected and the Debian proof has
passed, a separate process rebinds the same ACM function as
`Tinux Status`. On macOS match the original physical USB port and
this product before selecting the new callout. Run
`python3 -I -B tools/tty_status.py "$STATUS_PORT"` on the host.
The reader accepts only predefined events and stops on disconnection
or an invalid frame. The terminal has no USB login. The reporter
does not read commands, terminal text, or keyboard bytes. A missing
heartbeat cannot establish whether the local shell is still running.
Status flags are for bench diagnostics only. A local user can alter
their own flags.

In QEMU the lab added a 1440 by 1440 simple framebuffer, an emulated
USB keyboard and a simulated USB host. It verified tty1, an unprivileged
`id` result, the status channel and `exit`. Another run shortened the
deadline to 14 seconds and interrupted a foreground sleep. The board
receiver separately rejected the virtual hardware before binding USB.

### Handset terminal results

A third single-partition trial used the same V01.00.14 phone, the same
board kernel, the UFS-disabled DTB and the previously checked Debian
root. The interactive receiver was 18,910,048 bytes. The unsigned
Android v4 pack measured 48,463,872 bytes and expanded to 52,649,984
bytes. All 47 recorded reserved ranges remained outside the pack.

The Mac observed the transfer acknowledgement. The status function
then enumerated on the same physical port and reported the Debian
proof, 16 by 32 font readback, map setup, local UID/tty checks and a
Bash prompt. Results were reported as fixed events. The owner read
the command output directly on the handset. The host recorded about
13 seconds for the root transfer and acknowledgement, then about
nine minutes from the first Debian status to the end of the session.

| Test | Confirmed on this run |
| --- | --- |
| T | Lowercase t |
| Shift + T | Uppercase T |
| Alt + Q | Digit 1 |
| Sym + F | Slash |
| Alt + H | Left cursor escape sequence |
| Local Bash | `id` reported UID 65534 and `uname` reported Linux. The font was readable. |

The other bindings in the table above describe the configured map.
They still need hardware testing. This is a temporary USB-fed RAM
system. It has no installed graphical session or persistent home.

## Hardware evidence and limits

Read-only inspection on stock Android confirmed the MTU3 controller at
`11201000.usb0` and the USB PHY node at `11f40000`. The active Android
I2C driver bindings correspond to the following mainline devices.

| Device | Android bus and address | Driver | DT controller |
| --- | --- | --- | --- |
| Display touch | `0-0067` | `synaptics_dsx` | `11c20000` |
| Keyboard touchpad | `2-0020` | `synaptics_dsx_pad` | `11c22000` |
| Physical keys | `6-0058` | `TitanKey` | `11e01000` |

The Android touchpad is bound at address 0x20 despite the vendor node
name ending in @2a. Another keyboard touch node at @5b has no observed
driver binding. The board checker verifies the mainline addresses, driver
compatibles and enabled buses. This says nothing about input quality.

The locked device did not expose a readable full LK FDT. A physical
version needs an independently validated LK handoff and recovery plan,
and a test of the MTU3 receiver and host sender. The [unlocked trial](ram.md#debian-13-on-the-handset)
later passed the physical transfer and Debian handoff. Keep the simulated
gadget identifiers and host-side relay out of device builds. Validate
timeouts, power behavior and the Android fallback independently before
considering any storage changes. See the upstream
[USB notes](https://github.com/Serlk/titan2-docs/blob/c5efd47f5de3e1d00cab8711050aed48f27332be/docs/hardware/usb-gadget.md)
and [menu tests](https://github.com/Serlk/titan2-tools/blob/d3f83853e8f01f7ab197faa5756c0a5945d2cd7a/scripts/test-bootmenu-qemu.sh).
