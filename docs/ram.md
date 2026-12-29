# Titan 2 RAM boot experiment

The development target is a disposable Debian session that survives the
loss of its transport. The host harness uses QEMU virt on Apple Silicon
and an inherited Unix socket. It has no network, shared directory, physical
block device or phone. The transport and hardware validation are separate.

## Inputs and toolchain

Use new private work directories outside the repository. Keep third-party
sources, package caches, serial logs, build output and images there. Review
these pinned sources and their licenses before building.

| Input | Revision |
| --- | --- |
| [Device kernel](https://github.com/Serlk/titan2-linux/tree/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027) | `fbb73db066ac2a04eaaa7052e6f07fd2b10ea027` |
| [Board configuration](https://github.com/Serlk/titan2-tools/blob/d3f83853e8f01f7ab197faa5756c0a5945d2cd7a/configs/mainline-titan2.config) | `d3f83853e8f01f7ab197faa5756c0a5945d2cd7a` |

Start from a clean kernel checkout. Use clang, dtc and fdtget on the host
to compare the baseline with the RAM variant. `LINUX` names that checkout
and `WORK` names an existing private workspace.

```sh
python3 -I -B tools/titan2_dtb.py "$LINUX" "$WORK/compare"
```

Both trees must identify the standard Titan 2, the 1440 × 1440 main panel,
the AW9523B keyboard with 35 keymap entries, the two Synaptics inputs
and USB peripheral mode. The
decompiled trees may differ only in the UFS host and PHY status. The test
rejects new device tree compiler warnings. Review the baseline warnings
too, including the shared address of the display trigger and mutex nodes.

Prepare a disposable arm64 Debian 13 builder from signed Debian archives.
Only the builder needs [Clang 21](https://packages.debian.org/trixie-backports/clang-21)
and the matching LLVM and LLD from trixie-backports. Keep stable as the
default suite. With the backports index enabled, install the build tools
inside the VM.

```sh
apt-get update
apt-get install --no-install-recommends build-essential flex bison bc \
    libssl-dev libelf-dev cpio kmod rsync xz-utils zstd lz4 \
    device-tree-compiler clang-21/trixie-backports \
    llvm-21/trixie-backports lld-21/trixie-backports
```

For the build, disconnect the network and use an ordinary unprivileged
account. Supply a freshly extracted copy of the pinned Linux tree,
the exact board configuration above, and Tinux source. The script places
the additional DTS in the disposable source tree. Choose a new absolute
output path on a case-sensitive Linux filesystem. Use a clean source copy
for every run.

```sh
JOBS=4 sh tools/build_kernel.sh "$LINUX_COPY" "$MAINLINE_CONFIG" \
    "$PWD/configs" "$BUILD"
```

The script applies the device and RAM fragments in order, runs
`olddefconfig`, verifies built-in requirements and rejects UFS, MTD, NBD,
RAM block disks and swap. It then checks the compiled UFS nodes and
builds `arch/arm64/boot/Image.gz`. The resolved `.config` and the
`mediatek/mt6878-unihertz-titan2-ram.dtb` under the arm64 DTS output
must accompany that exact build. Record SHA-256 values of all three.
This recipe builds the kernel image and one DTB. It does not provide
loadable modules or an Android boot package.

## Run the offline experiment

The host needs QEMU with HVF and Python 3.11 or newer. Set `ROOTFS` to the
1 GiB ext4 file built by [the Debian recipe](boot.md). Use a trusted Debian
13 genericcloud arm64 initrd as the source of early userspace, and the
arm64 kernel built above. Use independently recorded SHA-256 values
from the build and export steps. A digest only checks identity relative
to the supplied value.

```sh
for scenario in ok short corrupt disk config; do
    python3 -I -B tools/boot_ram.py "$ROOTFS" "$KERNEL" "$INITRD" \
        "$WORK/ram-$scenario" --case "$scenario" \
        --sha256 "$ROOT_SHA256" --kernel-sha256 "$KERNEL_SHA256" \
        --initrd-sha256 "$INITRD_SHA256" --config-sha256 "$CONFIG_SHA256" \
        || exit 1
done
```

For a control run with a matching Debian cloud kernel and initrd, omit
`--config-sha256` and the `config` scenario. That mode needs the cloud
initrd's own loop and virtio block modules. The device kernel test uses
built-in drivers and checks the running kernel configuration before
accepting any root data. Never load cloud modules on a different kernel.

1. A preparation VM mounts the trusted base read-only with journal replay
   disabled. It exports a small fixed list of Debian utilities and one
   library. The host rejects unexpected archive members. This VM shuts
   down before the actual RAM boot.
2. A fresh VM receives a bounded gzip payload on a virtio serial port.
   The expected byte counts and SHA-256 arrive separately in the initrd.
   The sender closes its write side and the guest closes the data port.
3. The guest checks the decompressed bytes before attaching a loop
   device. It mounts the **RAM copy** read-only with `noload`, copies
   the tree with extended attributes into tmpfs, unmounts it, detaches
   the loop device and discards the intermediate file.
4. PID 1 moves the virtual filesystems and hands off to Debian's own
   `/sbin/init`. A systemd service verifies trixie, aarch64, PID 1,
   tmpfs on both `/` and `/run`, no active loop backing file, no swap
   and a successful write to the ephemeral root. The VM powers off.
   The host checks the serial sequence and rehashes the original base.

| Scenario | Required result |
| --- | --- |
| `ok` | Full handoff, guest proof, shutdown and unchanged base |
| `short` | Reject after the sender stops at 4096 bytes |
| `corrupt` | Reject one changed byte in a valid gzip stream before mounting |
| `disk` | Reject the injected read-only disk `vda` before receiving |
| `config` | Reject a changed expected kernel config hash before receiving |

Each fault must reach its own rejection marker, power off and show no
ext4 mount in the test VM. Timeouts and panics fail the test. This is a
smoke test. There is no login, desktop or persistence, and package changes
to the volatile root disappear on shutdown.

The QEMU virt board emulates platform flash even with no disk arguments.
An earlier build with MTD enabled exposed `mtdblock0` and triggered
storage rejection before examining the injected disk. The RAM profile
therefore excludes MTD. The negative test requires the exact offending
node to avoid confusing an unrelated failure with the intended fault.

## Original reference run on QEMU virt

This baseline predates the built-in CDC ACM host driver and the USB
harness. See [USB and menu experiments](usb.md) for the newer kernel,
updated sizes and return channel.

The Linux 7.2.0 build passed all five scenarios. The running kernel's
embedded configuration matched the exported file. The independently
compiled RAM DTB and the kernel build's DTB were byte-identical. Both
the baseline and modified board emitted 11 warnings with dtc 1.8.1.
The stock Debian 6.12.122 cloud kernel passed the normal control boot.

| Test input or output | Bytes |
| --- | ---: |
| Kernel Image.gz | 16,066,933 |
| Board DTB | 53,813 |
| QEMU test initrd | 18,755,148 |
| Compressed root stream | 75,827,128 |
| Original ext4 | 1,073,741,824 |

This is a development configuration. The minimal Debian tree lacks a
loaded SELinux policy and the test kernel lacks the BPF LSM hook used
by systemd's filesystem restrictions. Resolve and verify the security
profile before exposing services or introducing personal information.
The generic cloud control also reported a missing autofs4 module. The
device kernel builds autofs in.

## Repeat for updates

Change one input at a time. Keep the last passing kernel, configuration,
DTB, root image and manifest as a private set. For Debian security updates,
rebuild the base and compare its package list with the prior one. Run the
control and pinned scenarios again before replacing a known-good set.
A Debian userspace update does not patch this out-of-tree kernel. Review
kernel fixes, rebuild the board and repeat both the DTB and running-config
checks independently. No device update or rollback is automated here.

## Limits of virtual tests

QEMU supplies its own virtual device tree. The first handset run used
a separate Titan 2 DTB. Linux driver exclusion cannot prevent
earlier firmware from accessing storage. Check the tree actually passed
to Linux, the physical storage inventory, USB behavior, thermals and
recovery before treating this design as suitable for a phone.

The [LK layout](https://github.com/Serlk/titan2-docs/blob/c5efd47f5de3e1d00cab8711050aed48f27332be/docs/lk-boot-requirements.md#L63-L82)
and the [menu packer](https://github.com/Serlk/titan2-boot/blob/358b88c8a3c011d0d83d7c8aa285171d324432a7/tools/mkpack.py#L55-L101)
impose separate budgets. The compressed boot partition image must fit
64 MiB, including the menu and Android kernel when used. The unpacked
menu and pack must fit 124.5 MiB. [Offline packing](bringup.md) has been checked. The factory Android
fallback still needs validation. The root payload travels separately.

The QEMU port cannot be used on the phone. The new receiver adapts the [USB gadget](https://github.com/Serlk/titan2-docs/blob/c5efd47f5de3e1d00cab8711050aed48f27332be/docs/hardware/usb-gadget.md)
without exposing a login or an unrestricted file server. Keep the same
upper limits, independent digest and failure tests. Resolve the
[stock Android compatibility gap](https://github.com/Serlk/titan2-docs/blob/c5efd47f5de3e1d00cab8711050aed48f27332be/docs/INSTALL-LINUX.md#L32-L48)
before relying on automatic Android fallback.

## Local initramfs test without a host data channel

Use the same verified inputs as the RAM experiment with the physical
board kernel configuration. Replace the case and output directory in
the command above with `--case local` and a fresh directory. Omit
`--acm`. The preparation VM still extracts helpers from the read-only
Debian filesystem. The test VM boots the resulting `ram.img` with no
root image, USB relay, network interface or data port. Only the serial
log is observed. The test deliberately stops before Debian systemd.

After the pinned configuration and storage checks, the guest writes
`TINUX INITRAMFS 1/2` and then `TINUX INITRAMFS 2/2` three seconds
apart on tty1. Each must be present in the virtual console buffer
before its serial confirmation. A final storage check precedes poweroff.
A negative control with an unexpected read-only disk rejected storage
before either marker. The ordinary Debian RAM stream test also passed.

The [menu harness](usb.md) accepts mode `local` with its QEMU loader,
the same kernel and this `ram.img`. Omit the rootfs arguments and
`--wire`. The virtual menu selected Linux, produced both markers and
powered off in approximately six seconds. Mode `capacity` with the
board loader kept Android as the default. The pack measured 48,455,680
bytes. These two lab packs stayed on the host. The handset trial used
a separately assembled image described below.

Two reads of the running Android device tree agreed on 47 fixed memory
reservations for this rooted boot. All were within DRAM. None overlapped
the proposed uncompressed pack range, the first MiB at the expected LK
FDT address or the 64 MiB Android ramdisk reservation. The framebuffer
base matched the [pinned loader](https://github.com/Serlk/titan2-boot/blob/358b88c8a3c011d0d83d7c8aa285171d324432a7/src/display.h).
The kernel includes simpledrm, the command-mode refresh driver and fbcon.
These observations cover one running device tree. They cannot prove
the full boot-time allocation map or a future firmware handoff.

## First handset run

On the unlocked V01.00.14 handset, a reboot from bootloader Fastboot
with USB attached reached the Linux 7.2.0 local test. The owner saw
`TINUX INITRAMFS 1/2` and `TINUX INITRAMFS 2/2` in order, followed by
power-off or charging. This is visual evidence of a changing panel
and early Linux userspace. There was no serial log or USB data
channel in this test. The final power state was ambiguous.

The two markers come from [the initramfs](../tools/ram_init.sh) after
the kernel config and initial block inventory checks. Reaching the
second marker also requires reading the first one back from the active
virtual console. The second marker alone cannot confirm the final
readback, storage check or successful shutdown. The test ends before
loading a Debian root filesystem. A [later terminal trial](usb.md#handset-terminal-results)
tested physical keyboard input.

The private trial used the board loader, original Android kernel,
UFS-disabled Linux kernel and DTB, and the local initramfs. The menu
default was Android after 20 seconds. The unsigned v4 image measured
48,455,680 bytes and expanded to 52,629,504 bytes. Its aligned end
was 0x43240000. The loader and payload fit below the LK device tree
and outside all 47 recorded reserved ranges. A later
[offline rebuild](usb.md#menu-build-and-replay) from the same inputs
matched every byte before the trial image's AVB metadata.

The [restore](recovery.md#single-partition-restore) used the original
boot image. Android through the experimental menu remains unverified.
The next RAM trial kept USB connected. The later installed system
passed a separate [cold boot on battery](power.md#cold-boot-on-battery).

## Debian 13 on the handset

The second trial used the same unlocked V01.00.14 phone, the same
Linux 7.2.0 board kernel with UFS excluded, the same DTB and the
[board USB receiver](bringup.md#diskless-linux-receiver). Only
`boot_a` was temporarily replaced. The private test image used a
20-second Android default. The 48,455,680-byte unsigned boot image
expanded to 52,637,696 bytes. The USB receiver occupied 18,895,468
bytes inside the pack.

| Stage | Observed evidence |
| --- | --- |
| USB transport | On the original USB port, macOS identified a single Tinux RAM ACM function. The receiver verified the 75,827,128-byte stream and returned the matching SHA-256 of the decompressed 1 GiB filesystem. The host recorded about 13 seconds from send intent to receipt after acknowledgement. |
| Debian handoff | The owner specifically confirmed seeing `PRESS T ONCE` before pressing T. That prompt exists only in the post-handoff script. The USB receipt alone could not establish this stage. |
| Physical input | The owner pressed T. Text scrolled past before the result could be read. The charging screen followed. The exact input result and shutdown sequence remain unknown. |
| Return to Android | Button entry reached bootloader Fastboot. We restored the original `boot_a` and verified the running Android installation against the pre-test captures. |

The [initramfs](../tools/ram_init.sh) checked the kernel configuration
and block inventory, validated the payload and unbound the USB gadget.
It mounted the verified ext4 image read-only, copied the tree to tmpfs
and detached the loop device before starting init. The [Debian proof](../tools/ram_proof.sh)
required aarch64, trixie, systemd as PID 1, tmpfs for / and /run,
no active swap, no backed loop and a successful volatile write.
The [terminal check](../tools/vt_proof.sh) then verified the active tty1
buffer before prompting for a key. The host received no keystrokes.

This run established a native RAM boot of a minimal Debian installation.
It did not exercise an interactive login, a desktop, package updates,
a cold start on battery or an installation on the phone's storage.

After the trial the terminal script was changed to repeat the Debian
and keyboard results together every four seconds for twenty seconds.
The updated display has only been exercised in QEMU. The tested handset
image used the earlier single result line and twelve-second pause.
The later [interactive terminal](usb.md#interactive-terminal-in-ram)
reports fixed input checks over USB independently of screen timing.
