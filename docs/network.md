# Wi-Fi and automatic SSH on encrypted Debian

This experiment keeps the physical Fastboot path and the manual
[USB serial console](usb-login.md). NetworkManager and OpenSSH start
on the installed system after local LUKS unlock. Neither service runs
in the bootloader or the RAM rescue image.

## Build the Debian entry

Use [the pinned source and isolated ARM64 build](boot.md). Start with a
fresh disposable copy. In the offline guest, set `TINUX_TARGET=encrypted`
and `TINUX_WIFI=1` for [build_kernel.sh](../tools/build_kernel.sh).
Include the entire reviewed configs directory. Keep
[the Wi-Fi probe helper](../tools/titan2_wifi_probe.py) alongside the
build script, or copy it to the guest's configs directory. It runs on the kernel
source before compilation. The helper requires Python 3 and refuses a
different driver hash. Keep the original source checkout clean.

The [upstream Wi-Fi DT](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-wifi.dts)
includes power domains for CONN, the framebuffer and USB. It describes
the radio but leaves CONNSYS and Wi-Fi disabled. The
[combined framebuffer variant](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-all-fb.dts#L19-L30)
enables them. Use a compatible menu with support for the bootloader's
restricted DMA pool. Keep Bluetooth, charger control and the Type-C
manager disabled for this trial.

Use `python3 -IB tools/titan2_wifi.py --help` for the offline update
interface. Start from the signed [CPU scaling build](power.md#cpu-scaling-trial).
The normal disk entry uses the new `Image.gz`, its matching config and
the compiled `mt6878-unihertz-titan2-wifi.dtb`. Pass the preceding
build's kernel and config as the disk inputs, and the unchanged rescue
kernel, tree and receiver from the original pair. Provide hashes from
the build and prior verification records. The packer checks the prior
payload and reconstructs the shared initrd, changing only the disk
kernel config digest. Independently verify the previous signature
and both rollback copies. The output is unsigned. There is no flash
operation in the builder.

## Device enrollment

Keep this material out of Git, the build VM and the unencrypted menu.
All private device files belong on the encrypted root. Use a trusted
maintenance session, disable transcript logging and keep credentials
out of command lines. Never copy a client private key onto the phone.

- Use the handset's own [Wi-Fi calibration](https://github.com/Serlk/titan2-docs/blob/main/docs/INSTALL-LINUX.md#L291-L311)
  from a verified private backup. Never mount another phone's data.
  The [original driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wireless/mediatek/mt76/mt7921/soc.c)
  reads this during probe. The built-in Tinux driver declines to power
  the radio without usable RF records and a valid address. The
  [oneshot service](../tools/tinux-wifi.service) requests a regulatory
  database reload and a new probe after disk unlock. The module lock
  stays set. This service does not manage Wi-Fi connections.
- On a clean install, before installing OpenSSH, create a root-owned
  `/etc/ssh/sshd_not_to_be_run` with the single line `tinux-enrollment`.
  Stop if a prior SSH configuration, listener or interlock exists.
  Suppress automatic service starts while installing the packages.
  The lab used a temporary Debian policy-rc.d on a machine without an
  existing policy. Remove only the temporary policy after installation.
  Keep the SSH interlock until enrollment succeeds.
- Install Debian Stable's `network-manager`, `wpasupplicant`, `iw`,
  `rfkill`, `wireless-regdb` and `openssh-server` with dependencies.
  The lab used an isolated ARM64 guest and signed Debian indexes,
  verified the package archive on both ends and ran a package audit.
- Run [enroll_ssh.sh](../tools/enroll_ssh.sh) with the initial ordinary
  account name and a single bare Ed25519 public key file (algorithm and
  base64 only). It uses a root-owned key file outside the home directory.
  It checks the effective [OpenSSH settings](https://manpages.debian.org/trixie/openssh-server/sshd_config.5.en.html)
  before the service can start. This is initial enrollment only.
- Run [enroll_wifi.sh](../tools/enroll_wifi.sh) alongside the service and
  helper with the verified calibration file and a private NetworkManager
  Wi-Fi keyfile. Use a system connection with automatic activation,
  automatic addressing and a locally stored secret. The enrollment tool
  installs those two files with mode 0600. Keep the local console open.
  It selects the upstream database and matching signature bundled by
  Debian using `update-alternatives`. The pinned kernel rejected the
  Debian-signed alternative in QEMU and accepted the upstream pair.
  Keep signed regulatory database enforcement enabled. Recheck the
  selection and `iw reg reload` after kernel or database updates.
- Check labels and permissions. Disable the SSH socket unit. Enable
  `NetworkManager.service`, `tinux-wifi.service` and `ssh.service`.
  Check `sshd -t`, remove the enrollment interlock only after successful
  validation and start the services. The Wi-Fi service is skipped on
  the older kernel. Preserve an independent way to disable SSH locally.

## Access and verification

The server accepts the enrolled key from any reachable network.
Password and keyboard-interactive authentication and direct root login
are disabled. This configuration trusts possession of the private key.
It does not authenticate a physical client or restrict IP addresses.
The default system SSH service also listens on future interfaces.
Keep an independently verified host key on the client. Check that
`ssh.service` and NetworkManager start even if the initial network is
unavailable. Avoid publishing raw logs, radio identifiers or addresses.

Confirm the matching host key through USB before the first connection.
Use the actual Wi-Fi address. Check that the client uses public key
authentication, the session reaches the ordinary user and the route
stays available after unplugging USB. Check DNS, time synchronization
and a signed APT refresh separately. Recheck after a cold boot.

## Lab results and rollback

An ARM64 guest verified an SSH session with the enrolled key and
rejected a second key even when it was present in the home directory.
Root, password and keyboard-interactive login tests also failed as
expected. A synthetic profile with automatic activation disabled and a
finite retry limit was normalized for automatic retries. These tests
exercise Debian package behavior. They cannot establish radio operation.

For a local stop, use `sudo systemctl disable --now ssh.service` at the
phone console and confirm the socket unit remains disabled. Disable
automatic Wi-Fi activation separately in NetworkManager if desired.
A kernel rollback uses the preceding signed scaling image on the same
device. The unit skips binding when the driver is absent. Reverting the
boot image does not remove persistent SSH configuration or credentials.
