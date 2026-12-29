# Host guide

Run the offline checks first. The QEMU and firmware experiments below
are optional. They require separate, independently verified inputs.
Use the repository root as your working directory.

## What works on the host

- `tools/check_index.py` checks the staged Git index for unexpected paths,
  oversized files, links, binary content and selected privacy risks.
- `tools/inspect_ota.py` checks a local Titan 2 A/B OTA ZIP and its payload
  against an externally obtained size and SHA-256. It reads metadata only.
- [Storage checks](storage.md) validate saved GPT fragments and compare
  normalized reports of the user LUN without connecting to a phone.
- `tools/qemu_smoke.py` checks a stock Debian ARM64 cloud image on an Apple
  Silicon Mac with QEMU, UEFI and hdiutil. The guest has no networking,
  shared host directory, phone or physical disk. It reports its architecture,
  release and PID 1 before powering off.
- `tools/build_rootfs.sh` builds a filesystem in an isolated arm64 Debian
  builder. See [Boot design](boot.md) for scope and limitations.
- `tools/boot_ext4.py` boots the custom filesystem under QEMU on Apple
  Silicon, with a trusted generic Debian arm64 kernel and matching initrd.
  Network and physical-device access are absent from this test.
- [The RAM boot experiment](ram.md) checks a diskless Debian handoff
  in QEMU, including fault injection. It also covers the pinned Titan 2
  kernel recipe and a board variant with UFS disabled.
- [USB and menu experiments](usb.md) test ACM transfer, the return
  status channel, boot image capacity and menu selection in QEMU.

## Local checks

Use a Git checkout, Python 3.11 or newer, Git, Bash and a POSIX shell.
On Linux the checks also use a C compiler and Linux userspace headers.
Choose a private, absolute work directory outside this repository and
set `WORK` to its path. The test suite uses temporary synthetic fixtures.

```sh
export TMPDIR="$WORK"
sh tools/check.sh
```

See [Contributing](../CONTRIBUTING.md) to enable the local publication
guard. The following experiments are separate from the test suite.

## Boot Debian in QEMU on Apple Silicon

Get the genericcloud arm64 qcow2 and SHA512SUMS from the
[official trixie image directory](https://cloud.debian.org/images/cloud/trixie/latest/).
Check the origin of the checksum file. Run the following in a shell with
`WORK` set to the private directory, `UEFI` set to the path of the QEMU
AArch64 firmware, and `DIGEST` set to the corresponding SHA-512.

```sh
python3 -I -B tools/qemu_smoke.py \
    "$WORK/debian-13-genericcloud-arm64.qcow2" "$WORK/first-boot" \
    --sha512 "$DIGEST" --firmware "$UEFI"
```

A successful run reports `TINUX_TEST_OK debian 13 aarch64 systemd`.
The output directory must be new. It contains a disposable overlay, seed
and serial log. Offline boots may wait approximately two minutes for the
network service to time out.

## Test the custom root filesystem

Use an absolute path to a verified ARM64 Linux Image and its matching initrd.
Both must support the QEMU virt board and virtio block storage. The test uses
a fresh qcow2 overlay for writes. It expects the root filesystem, kernel
and initrd to be local files outside the source tree.

```sh
python3 -I -B tools/boot_ext4.py "$ROOTFS" "$KERNEL" "$INITRD" \
    "$WORK/test-root" --sha256 "$ROOT_SHA256"
```

The guest reports its OS and PID 1 through a systemd one-shot service and
powers off. The host checks the base image hash again after shutdown.
This test does not exercise the phone kernel, USB root, modem or display.

## Local OTA inspection

Supply a trusted hash and byte count obtained independently of the local
download. This check does not authenticate a signing key, validate an
inactive slot or establish that the bootloader can recover a device.

```sh
python3 -I -B tools/inspect_ota.py "$OTA" --sha256 "$SHA256" --bytes "$SIZE"
```

Read [Privacy and publication](../SECURITY.md) before adding material.
