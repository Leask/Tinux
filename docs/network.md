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

## First physical Wi-Fi boot

A USB-attached Titan 2 booted the new encrypted Debian entry with the
original rescue payload. After disk unlock, the driver loaded the private
RF records and NetworkManager connected automatically. The client
verified the SSH host key over USB. A new SSH session reached the
ordinary account through the Wi-Fi address, with the return route to
the client on the wireless interface. The service configuration
accepted only the enrolled public key. The SSH socket unit was disabled.
The module lock was still set and systemd reported no failed units.

DNS and the signed APT index refresh for trixie, trixie-updates and
trixie-security succeeded. The minimal installation lacked a network
clock service. Installing Debian's `systemd-timesyncd` added one package
and `timedatectl` subsequently reported synchronization.

The first activation was unstable. The kernel recorded an association
at 25.6 s and `Message 00020006 (seq 14) timeout` at 31.2 s. It then
repeated calibration and firmware initialization. The supplicant
reported disconnection at 33.8 s and reconnected at 34.6 s. These are
times since kernel start, including the operator's disk unlock.

### SoC offload change

The [command encoding](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wireless/mediatek/mt76/mt76_connac_mcu.h)
identifies unified offload. Several operations share the ID.
On the pinned revision, the [driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wireless/mediatek/mt76/mt7921/main.c)
already skips unified ARP and GTK updates on this SoC. The
[IPv6 neighbor solicitation worker](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wireless/mediatek/mt76/mt7921/mac.c)
still sends that command and waits for an acknowledgment. A
[timeout requests a reset](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wireless/mediatek/mt76/mt7921/mcu.c).

The [build helper](../tools/titan2_wifi_probe.py) now omits the optional
IPv6 address change callback on the SoC's private operations table.
[mac80211 checks for that callback](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/net/mac80211/driver-ops.h).
Linux keeps IPv6 enabled. Other devices keep their original callbacks.
Retest on a new kernel before retaining this change. Compare associations,
timeouts, IPv6 address state and new SSH connections. Check sleep and
wake separately before relying on reachability during suspend.

### Physical result with the change

The signed menu used the same DT, configuration, initrd and rescue
payload. The live kernel build ID matched the revised image only.
In one warm boot, calibration ran once. The supplicant connected 5.2 s
after RF data became available. NetworkManager completed activation
within another half second. There was no MT7921 timeout, recalibration or
disconnect in the first 204 seconds of kernel uptime. Manual LUKS unlock
accounts for much of the time before the radio could start.

With the cable still connected, the USB login gadget stayed off. Fresh
SSH sessions over Wi-Fi passed host verification and reached the
enrolled account. DNS, clock synchronization and signed APT index
refresh worked. CPU scaling, thermal readings, encrypted root, swap
and the module lock remained available. Systemd had no failed units.
The phone retained an IPv6 link-local address. The client interface had
no IPv6 link-local address, so end-to-end IPv6 remains unverified.
Cable removal, suspend and a full restore drill were outside this trial.

## Bluetooth and cellular on the audio build

These are separate bring-up tasks. The measurements below came from
the running encrypted Debian system, its saved native display DTB and
offline source checks. Neither radio was enabled during the audit.

### Bluetooth first

The phone had working Wi-Fi and SSH, no HCI controller and only WLAN
in rfkill. `CONFIG_BT` and `CONFIG_BT_MTKBGF` were modules. Runtime
module loading was locked and the running kernel had no installed
module directory. The Debian Stable package simulation for BlueZ
added only `bluez` and `libdw1t64`. PipeWire's
`libspa-0.2-bluetooth` and the GNOME Bluetooth library were present.

The [pinned board](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-wifi.dtsi#L188-L208)
describes a MediaTek BGF controller sharing CONNINFRA with Wi-Fi. Both
phandles matched on the saved disk tree. Enabling only the status of
`/bt@18800000` on a temporary copy and comparing sorted decompilations
changed one property. The modem stayed disabled. This did not exercise
the driver. Keep the existing Wi-Fi builder's disabled-Bluetooth check.

1. Use an opt-in built-in driver for the native Debian entry. Keep the
   module lock, the simpledrm tree and USB Rescue. Keep the same handset's
   [BT_Addr](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/bluetooth/btmtkbgf.c#L1398-L1430)
   on encrypted storage. Do not embed it in a menu, image or public log.
2. Defer the first probe until after unlock and Wi-Fi calibration.
   [HCI registration queues power-on](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/net/bluetooth/hci_core.c#L2458-L2488)
   even if bluetooth.service has not started. Preserve the driver's
   [shared radio sequencing](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-conninfra.c#L1259-L1317).
   A missing calibration file should leave Bluetooth off and Wi-Fi usable.
3. With an independent console available, check new SSH connections and
   Wi-Fi traffic in both directions before, during and after a short
   discovery window. Stop discovery before pairing a known keyboard.
   Check reconnection, then A2DP and HFP separately using
   [WirePlumber's normal seat handling](https://pipewire.pages.freedesktop.org/wireplumber/daemon/configuration/bluetooth.html).
   [Serlk's results](https://github.com/Serlk/titan2-docs/blob/main/docs/STATUS.md#connectivity)
   cover power and scans. Headsets still need verification.

### Manual Bluetooth candidate

The [roadmap](drivers.md) starts with a supervised, one-boot trial.
The installed audio build remains unchanged. Software preparation alone
cannot establish successful radio power-up or coexistence.

1. In the isolated [native audio build](graphics.md#audio-on-the-native-display-build)
   also set `TINUX_BLUETOOTH=1`. Keep the [config fragment](../configs/titan2_bluetooth.config)
   with the other configs. Place [the probe helper](../tools/titan2_bluetooth.py)
   beside the build script or in the guest configs directory. It checks
   the original driver hash before applying a small source change. The
   module lock stays set. Include Classic, LE, RFCOMM and
   [UHID for BlueZ input](https://github.com/bluez/bluez/blob/5.82/profiles/input/device.c#L86-L106).
2. Pass `--bluetooth` to [the offline menu builder](../tools/titan2_gpu.py)
   with the desktop, audio, loader and fallback arguments. Keep both
   source DTBs unchanged. The builder checks the exact kernel digest
   because IKCONFIG cannot prove that the early probe guard is present.
   A toolchain or source update needs a reviewed rebuild before changing
   that pin. Only the native DTB enables the BGF node. The modem stays
   disabled. Neither the fallback DTB nor the rescue payload changes.
3. On this build, automatic probe returns before hardware access.
   A deliberate [platform override](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/Documentation/ABI/testing/sysfs-bus-platform#L1-L20)
   and the correct device compatible are both required. Before HCI
   registration, the driver requests the factory address and rejects
   absent, truncated, all-zero or all-ones data. The probe no longer
   prints the address. The checks cannot establish provenance.
4. Before the hardware trial, verify `APCFG/APRDEB/BT_Addr` against
   the same handset's private backup and confirm the expected byte
   order. Stop if unavailable or ambiguous. Stage the file on encrypted
   root as `/usr/lib/firmware/mediatek/mt6878/BT_Addr` with owner and
   group root and mode 0600. Check that no higher-priority firmware
   path shadows it. Keep BlueZ inactive during the initial bind.
5. After a supervised boot, check for no HCI controller, a working
   USB console, successful `tinux-wifi.service` and a fresh Wi-Fi SSH
   session. Only when ready to allow radio power, run the reviewed
   root-owned [trial helper](../tools/bind_bluetooth.py) on the phone
   with `sudo /usr/bin/python3 -IB bind_bluetooth.py --bind` from its
   trusted directory. It clears its temporary driver selection even
   if binding fails. It installs no service. A successful bind says
   nothing about HCI readiness. Verify the controller and Wi-Fi before
   starting BlueZ. Stop on errors and avoid repeated power cycling.
   Reboot to return to the unbound state. Use the previous paired image
   for a kernel regression.

The first offline ARM64 build passed nine [synthetic encrypted boot
scenarios](../tests/crypt_qemu.py), including the wrong-key and repeat
guards, two disk boots and two rescue checks. The audited unsigned
menu was 58,474,496 bytes. Compared with the paired audio build, the
native DTB changed just the BGF status. The menu and fallback DTB were
byte-identical. Only the config identifier changed in the initramfs
extension. Both existing NVDATA reads matched their private manifests
and contained the same non-placeholder factory record. This was a
read-only in-memory comparison. It does not prove the controller's
address byte order. Keep the [reference installation's file order](https://github.com/Serlk/titan2-docs/blob/main/docs/INSTALL-LINUX.md#L291-L311)
and verify the controller locally before pairing. Do not infer byte order
from the Wi-Fi prefix. No device identity was added to the kernel.
Neither the binding
helper nor BlueZ has been run on this candidate on the handset.

### Cellular data before calls

The running kernel had `CONFIG_WWAN=y` and `CONFIG_MTK_CCCI=y`.
The modem node was disabled and DPMAIF unbound. No WWAN port or
ModemManager service was present. The [modem include](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-modem.dtsi)
adds a power domain, SIM wiring and a fixed board ADC value. Verify the
board assumptions before enabling this path.

We checked the [mtk-ccci patch](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/mm-titan2/mm-mtk-ccci.patch)
against [Debian source packages](https://deb.debian.org/debian/pool/main/m/modemmanager/).
For each version we checked both archive hashes against the corresponding
`.dsc`, accounted for the Debian patch series and ran
`git apply --check` on the affected paths. All three textual checks
passed. These are source checks only. No package was built or installed.

| Source version | Static compatibility check |
| --- | --- |
| 1.24.0-1+deb13u1 (handset candidate) and 1.24.2-2 | The plugin uses `mm-bind.h` and `mm-call-at.h`. Both headers and the test fixture `fake-modem.h` are missing. |
| 1.25.95-1 | The three headers exist. All three source versions lack the `mm_pkgsharedstatedir` Meson variable used by the patch. |

Start with the [author's matching revision and options](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/mm-titan2/INSTALL.md)
in an isolated builder. Compare the private interfaces with Stable.
Build the daemon and plugin together, retain their upstream licenses
and run the fake modem, MIPC port, SIM, bearer and SMS tests. Keep
NetworkManager and the desktop on Stable. Avoid loading an Alpine binary
into Debian's daemon.

On the phone, use verified same-device calibration copies and a disposable
writable layer, leaving the original Android partitions unmounted.
Separate filesystem and RPC readiness from enabling the radio. Give
ModemManager sole control of AT and MIPC. Start with a single SIM1
data profile and IMS disabled. Confirm that SSH over Wi-Fi survives
route changes. Check data usage, roaming and exposure of listening
services before attaching to a carrier.

[Serlk](https://github.com/Serlk/titan2-docs/blob/main/docs/STATUS.md)
reports SIM1 IPv4 LTE, SMS and two-way VoLTE on another installation.
Test SMS, IMS, the microphone, earpiece and return to media audio separately.
[Mobian's call audio guide](https://wiki.debian.org/Mobian/AudioPhoneCallsDebuggingHints)
separates modem signaling from audio routing. The speaker-only profile
does not establish either. Do not rely on this handset for emergency
calls. 5G and SIM2 data remain unverified.

### Other peripherals

The handset exposed only the MT6375 ADC through IIO. The SCP and sensor
hub drivers were modular. A separate sensor trial could use
`iio-sensor-proxy` for brightness and orientation. The [sensor include](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-sensors.dtsi)
replaces the bootloader compatibility node. Check that exactly one SCP
node remains and preserve its reserved memory layout.

There were no GNSS or video capture device nodes in this boot.
[Serlk's GNSS implementation](https://github.com/Serlk/titan2-gnss)
uses a separate Android userspace component and private calibration.
Evaluate that dependency separately from the native Debian base.
The [camera project](https://github.com/Serlk/titan2-camera) has its own
kernel and image processing requirements. Neither is a prerequisite
for a Bluetooth keyboard or cellular data.
