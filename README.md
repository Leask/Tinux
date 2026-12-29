# Tinux

[繁體中文](README.zh-Hant.md) · [Handoff](docs/handoff.md) · [Run the checks](docs/getting-started.md) · [Hardware results](docs/usb.md#handset-terminal-results) · [Recovery](docs/recovery.md)

**Native Debian on the Unihertz Titan 2, starting with the physical keyboard.**
On a standard Titan 2 we booted Debian 13 (trixie, arm64) into a local
Bash session. We typed `id` and `uname` on the phone and read the results
on its square display. Android userspace stayed out of the boot path.

**Experimental.** Debian ran in RAM, but starting it required temporarily
overwriting `boot_a`. The tested Fastboot rejected `boot`. Losing access
to Fastboot could leave the phone unusable. This repository contains
source and test procedures only. Installation has completed only in QEMU. No flashable image is distributed.

**Resuming the project?** Start with the [last known state and next tests](docs/handoff.md).
The last phone session stopped during credential setup. New roots use the hostname
`Tinux`. Existing private builds need an [offline pair check](docs/encryption.md#check-an-existing-board-pair)
to catch stale embedded scripts.

## What ran on the phone

The test device was a standard Titan 2 (MT6878), worldwide TEE firmware
V01.00.14, Android 16, slot A. The initial six Linux trials started with a
USB cable connected. We have no equivalent results for the Elite, the
original Titan or the Pocket.

| Stage | Evidence |
| --- | --- |
| [Boot](docs/ram.md#first-handset-run) | The test menu loaded the Titan 2 Linux 7.2.0 build. Both initramfs markers appeared on the main display. The test kernel excluded UFS and the device tree disabled the storage controller and PHY. |
| [Debian](docs/ram.md#debian-13-on-the-handset) | The host sent a compressed root filesystem over USB. The receiver verified the 1 GiB image, switched to a RAM root and started systemd as PID 1. |
| [Console](docs/usb.md#handset-terminal-results) | Bash ran on `tty1` as UID 65534. The 16 × 32 font was readable. T, Shift+T, Alt+Q, Sym+F and Alt+H produced the expected input. USB carried fixed status messages. The shell stayed local. |
| [Internal storage](docs/ufs-trial.md) | In a separate RAM trial Linux detected all three disks and matched 77 partitions to the saved GPT. Debian confirmed the read-only flags again before shutdown. |
| [USB rescue](docs/rescue.md#handset-inventory) | The Mac loaded a separate Debian root into RAM. The phone returned `TINUX4 INVENTORY_OK` after matching the disk layout and checking write protection. No internal filesystem was mounted. |
| [Two-entry menu](docs/preflight.md#handset-results) | With no Android entry, the disk kernel passed its read-only checks and restarted to the menu. The second selection booted USB rescue in RAM and returned `INVENTORY_OK`. |
| [Return to Android](docs/recovery.md#restore-after-the-two-entry-trial) | After each of the initial six trials we used the physical Fastboot entry and restored the original `boot_a`. Android booted on A and all 16 checked boot-chain partitions matched their saved hashes. |

In a later [installer test](docs/encryption.md#hardware-boundary), the
phone verified the USB payload and prompted for local credentials. The
old installer stopped at `TINUX_REJECT passphrase` before enabling
writes. The new [input prompts](docs/encryption.md#correcting-input-before-installation)
allow three attempts per field. Handset verification remains open.

The restore covered one partition. Whole-device recovery, booting Android
through the experimental menu and an unplugged Linux cold boot remain
unverified. A separate [QEMU replay](docs/bringup.md) of the stock Android
path reached first-stage init and then panicked in a vendor module.

## Start without a phone

From a Git checkout with Python 3.11+, Git, Bash and a POSIX shell, run

```sh
sh tools/check.sh
```

The checks use synthetic inputs and the Git index. No firmware, device,
root access or network connection is needed. On Linux, install a C
compiler and Linux userspace headers for the console helper check.

- [Host guide](docs/getting-started.md) covers the checks, QEMU on Apple Silicon and local OTA inspection.
- [Boot design](docs/boot.md) separates Debian updates from the board kernel, modules, device tree and initramfs.
- [RAM boot](docs/ram.md) records pinned inputs, the build recipe and failure tests.
- [USB and keyboard](docs/usb.md) documents the transfer protocol, keyboard map and terminal session.
- [Recovery evidence](docs/recovery.md) explains the backup limits and why slot B cannot be treated as spare space.

[Persistent root in QEMU](docs/persistence.md) runs the Titan 2 kernel
on virtual hardware. Six Debian boots verified a writable `@` root,
a sibling `@swap` with an 8 GiB file, and rollback of a local package
and home files. No phone storage was modified in this experiment.

[USB rescue in QEMU](docs/rescue.md) starts Debian entirely in RAM
with missing storage or damaged Btrfs metadata. Inventory mode
checks disk geometry. A separate inspection mode checks the two
subvolumes read-only.

The [installer lab](docs/installer.md) writes a new Debian system to a
synthetic UFS partition. Two starts through the virtual Titan 2 loader
needed no USB connection. A separate rescue entry detected a missing
root. The menu contains no Android kernel or installation entry.

The [encrypted installation lab](docs/encryption.md) puts Debian and an
8 GiB swapfile inside one LUKS2 volume. The operator sets one initial
passphrase for disk unlock and the first sudo account. Root stays locked.
The temporary installer and permanent menu both include USB RAM rescue.

The [read-only encrypted inspection lab](docs/inspection.md) uses a
separate diagnostic menu. A trusted RAM image supplies the tools. The
operator can unlock locally and check the layout without starting the
installed OS or activating swap. Results so far are from QEMU.

## Next experiments

1. Verify the encrypted installer on the phone. Keep the USB rescue
   entry usable after a failed installation. Check charging and Recovery
   separately before relying on unattended boot.
2. Verify a persistent root, unplugged cold boot, the keyboard and swap.
3. Once boot and updates are reliable, compare Phosh and GNOME at the
   same scale. Graphics, suspend, radios and calling need hardware tests.

Tinux follows Debian Stable, including security updates. We aim to keep
board support small and rebuild individual packages only when we can
demonstrate a gap in Stable and test the upgrade and rollback.

## Credits and license

The port builds on [Debian](https://www.debian.org/) and Serlk's
[Titan 2 kernel](https://github.com/Serlk/titan2-linux),
[boot menu](https://github.com/Serlk/titan2-boot) and
[tools](https://github.com/Serlk/titan2-tools). See the
[port comparison](docs/recovery.md#recovery-and-linux-projects-compared-on-v010014)
for other projects that informed the recovery plan.

Original Tinux code and documentation use the
[MIT + NO CLAUDE License (MITNC-1.0)](LICENSE), a custom source-available
license with additional restrictions. Third-party components retain their
own licenses. Read [Contributing](CONTRIBUTING.md) and
[Privacy and publication](SECURITY.md) before sharing results.
