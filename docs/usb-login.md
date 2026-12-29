# Manual USB login after disk unlock

Use a trusted computer as the USB host. Earlier builds support only
peripheral mode. The [Type-C build](power.md#handset-power-and-usb-results)
can also power a keyboard after boot. Use the built-in keyboard for disk
unlock and local login. USB login is off at each boot.

## Use the terminal

1. Boot Debian, unlock locally, log in and connect a trusted USB data
   cable. Check which serial ports exist on the host before starting.
2. On the phone run `sudo /run/usb`. Hold Alt or Sym and press F for
   each slash. Enter the sudo password on the phone. Only this boot is
   affected. The script refuses an existing gadget or an occupied port.
3. Expect one new USB CDC ACM device named **Tinux Login**. On macOS
   compare the new `/dev/cu.usbmodem*` entry with the device on the
   connected port. On Linux look for a new `/dev/ttyACM*`. Stop if
   identification is ambiguous. The shared [test VID and PID](https://pid.codes/1209/0001/)
   are for private development only and cannot authenticate a device.
4. Open just that device at 115200 8N1, raw mode, local echo and flow
   control off. For example, with the verified pathname in `PORT`,
   run `screen "$PORT" 115200`. Press Return for a fresh login prompt.
   Log in as a normal user. Check `tty` for `/dev/ttyGS0` and `id -u`
   for your UID. Root stays locked. The helper starts neither SSH nor a
   network interface. On an [enrolled system](network.md), Wi-Fi and SSH
   start independently after disk unlock. Turning off USB leaves them up.
5. Type `exit` in the remote shell and wait for a fresh login prompt.
   On the phone run `sudo /run/usb off` to stop the getty and remove
   the gadget. Use `sudo /run/usb status` to check it. A reboot drops
   the temporary setup.

**Serial traffic is plaintext.** The host can read credentials and send
keystrokes. Only use a computer you trust, with terminal logging disabled.
Do not share an authenticated terminal unless you intend to grant access
to the account. Closing a window or detaching a client may leave an active
login. If the host disconnects unexpectedly, turn the service off locally
before attaching a different computer. Do not send a password to an agent.

## Restart directly into stock Fastboot

The installed Titan 2 kernel registers a
[reboot-mode driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878.dtsi).
Its `bootloader` value matches [Fastboot in the boot menu](https://github.com/Serlk/titan2-boot/blob/358b88c8a3c011d0d83d7c8aa285171d324432a7/src/io.h).
Debian's [systemctl](https://manpages.debian.org/trixie/systemd/systemctl.1.en.html)
can pass this value through normal shutdown. No persistent phone helper
or modified bootloader is needed.

Before an attended update, finish the offline checks, verify the signed
rollback image and save open work. Keep the data cable connected to
the same trusted host. From the authenticated Debian console, check
for the exact mode before requesting an orderly restart.

```sh
(
    set -- /sys/class/reboot-mode/*/reboot_modes
    test "$#" = 1 && grep -awq bootloader "$1" &&
        sudo systemctl --reboot-argument=bootloader reboot
)
```

This command only requests Fastboot. Do not use forced reboot. The
terminal disconnects, so verify the result independently on the host.
Two trials from encrypted Debian reached stock Fastboot in roughly
15 seconds including host checks. A physical cold entry remains the
fallback if Linux cannot start. See [recovery](recovery.md).

For automated iteration, keep per-device records outside the repository.
The lab host checked the following conditions in order.

1. Reject an existing or ambiguous Fastboot connection. Verify the
   attended terminal, expected user session and health of the running
   system. Check that no other reboot or update is in progress.
2. After the request, wait for one Fastboot device. Match its private
   identity and physical port against the known-good lab record. Check
   the bootloader variables including slot A, unlock state, absence of
   an OTA snapshot and boot partition size. Stop on timeout or mismatch.
3. A restart is independent of authorization to change the phone.
   For an approved update, verify the exact image, signature and rollback
   material again. Record a single write intent before sending anything.
   Require successful transfer and write replies for `boot_a` and
   recheck the device and slot before reboot. Never replay a failed or
   ambiguous write automatically.
4. The operator still unlocks the disk and signs in. Enable USB manually
   and verify the actual hardware change, storage, swap and failed units.
   Keep the previous known-good version until the new boot is confirmed.

## Boot and recovery

Only the normal encrypted disk path stages the helper and a static
systemd unit in tmpfs, after the root marker check. There is no enable
link. The [configfs setup](https://docs.kernel.org/usb/gadget_configfs.html)
creates one ACM function. The helper starts Debian's
`serial-getty@ttyGS0.service` once that function exists. Standard login
and PAM handle credentials. The USB receiver, recovery entry and disk
passphrase prompt do not offer this shell. If the phone cannot unlock,
this helper cannot repair it.

This change ships in the permanent boot image. An older installation
can keep its Debian filesystem. The [offline updater](../tools/update_login.py)
accepts the encrypted disk init from revision `4e6859d` or its manual
USB successor at `fbbf740`. It also updates the
[GPT reader](encryption.md#delay-before-the-disk-passphrase).
Run `python3 -IB tools/update_login.py --help` for inputs. Use a trusted
SHA-256 from the previous successful disk write, the matching private
pair, loader, packer, kernels, DTB and stock image. If the currently
working boot came from a disk-only upgrade, pass its directory as
`--source-disk` and its own boot image digest as `--boot-sha256`.
Keep `--pair` pointing at the original pair for the rescue receiver.

Supply the encrypted builder's updated `crypto.tar` and its trusted digest
as `--crypto` and `--crypto-sha256`. Use the same Debian root as the
original build. The archive now includes `usr/bin/dd` from coreutils.
For an existing image, verify the old signed inputs and extract this
binary in an isolated VM from the matched read-only original root.
Check its runtime dependencies against the existing libraries and add
the verified ARM64 binary under that exact name to a new copy of
the original archive. The updater rejects different library contents.
Keep an independent copy of the working Debian boot image. Never
substitute the installer or an Android boot image.

The updater checks the old image prefix and contents, preserves the
rescue receiver and disk identifiers, and builds an **unsigned** menu
outside the checkout. It cannot sign, flash or verify a phone. Verify
signatures separately and review the exact device, slot, rollback
materials and owner authorization before hardware work. Keep each
revision separate. A new disk-only update does not form a new installer
pair with the old installer.

## Handset observations

After checking the previous Debian boot image and its recovery copy,
the operator updated only `boot_a` on the same Titan 2. Fastboot confirmed
the transfer, write and reboot. There was no independent partition
readback. The encrypted installation remained usable. After local unlock
and manual activation, the Mac matched the physical port and a new
**Tinux Login** callout. A shared terminal reached an authenticated
ordinary account on `/dev/ttyGS0` with UID 1000. The controller reported
high speed. The USB unit was static, its helper root-owned on tmpfs and
the serial getty disabled for automatic startup.

The phone reported Debian 13.8 arm64, Linux 7.2.0, the LUKS2 mapping,
Btrfs `/@` and `/@swap`, and 8,388,604 KiB usable swap. Normal system
state and zero failed units were observed. One startup took about
105 seconds including manual unlock. Userspace accounted for about two
seconds. That earlier image had no power supplies registered. The
[subsequent gauge trial](power.md) exposed the SH366100 with the MT6375
charger disabled.

On the later dual-role build, USB login and Wi-Fi SSH worked together.
After changing to an external keyboard, then back to the same computer,
the existing manual USB setup presented a fresh login prompt. No second
activation or reboot was needed. Always log out before changing cables.

## Offline evidence

The encrypted QEMU suite checks a root-owned helper and an inactive
static service on two disk boots. A separate ARM64 guest used a
disposable Debian root and the kernel dummy USB controller in place of
the phone controller. It logged in as UID 1000 on ttyGS0, logged out,
stopped and restarted the service, then verified refusal of an existing
gadget. This exercise uses a virtual host and cannot measure physical
USB behavior or charging.

To repeat the separate loopback test on an Apple Silicon Mac with QEMU
and HVF, use the virtual RAM kernel with dummy HCD and host ACM, its
base initrd and helper archive, and a pristine 1 GiB Tinux install
root. Supply trusted SHA-256 values and a new output directory outside
the checkout. Use a private temporary directory for QEMU's disk overlay.

```sh
python3 -IB tests/usb_login_qemu.py "$WORK/usb-login" \
    --kernel "$KERNEL" --kernel-sha256 "$KERNEL_SHA256" \
    --initrd "$INITRD" --initrd-sha256 "$INITRD_SHA256" \
    --helpers "$HELPERS" --helpers-sha256 "$HELPERS_SHA256" \
    --root "$ROOTFS" --root-sha256 "$ROOT_SHA256"
```

The test substitutes the dummy controller in the unit and helper only
inside the virtual initrd. A fresh test account and random credential
exist only in the VM snapshot. The test does not enable USB passthrough.
