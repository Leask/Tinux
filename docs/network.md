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

The [roadmap](drivers.md) starts with manual activation. Keep the
last working boot image and its paired rescue payload on the host.
The [handset results](#bluetooth-on-the-native-display-build) cover
discovery and Wi-Fi coexistence on the standard model.

1. In the isolated [native audio build](graphics.md#audio-on-the-native-display-build)
   also set `TINUX_BLUETOOTH=1`. Keep the [config fragment](../configs/titan2_bluetooth.config)
   with the other configs. Place [the probe helper](../tools/titan2_bluetooth.py)
   beside the build script or in the guest configs directory. It checks
   the original driver hash before applying a small source change. The
   module lock stays set. Include Classic, LE, RFCOMM and
   [UHID for BlueZ input](https://github.com/bluez/bluez/blob/5.82/profiles/input/device.c#L86-L106).
2. Pass `--bluetooth` to [the offline menu builder](../tools/titan2_gpu.py)
   with the desktop, audio, installed loader and `--native` arguments
   for the [two-entry menu](graphics.md#native-display-with-one-debian-entry).
   The builder checks the exact kernel digest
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
   path shadows it. Install the Stable `bluez` tools first. Keep the
   Bluetooth service stopped and disabled during the initial bind.
5. After a supervised boot, check for no HCI controller, a working
   USB console, successful `tinux-wifi.service` and a fresh Wi-Fi SSH
   session. Only when ready to allow radio power, run the reviewed
   root-owned [trial helper](../tools/bind_bluetooth.py) on the phone
   with `sudo /usr/bin/python3 -IB bind_bluetooth.py --bind` from its
   trusted directory. It clears its temporary driver selection even
   if binding fails. It installs no service. The helper checks the
   configured primary controller, address and Wi-Fi before reporting
   success. Stop on errors and avoid repeated power cycling.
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
See the [physical results](#bluetooth-on-the-native-display-build) below.

### Bluetooth on the native display build

The supervised trial used the [first guarded build](https://github.com/Leask/Tinux/commit/04186db)
on the standard handset. The observed build ID and embedded config matched.
After unlock there was no HCI controller. Wi-Fi, a fresh SSH login,
the module lock, the native desktop and the independent USB serial login
were available. Only then did the first bind run.

- Both private backup reads agreed. The controller was configured as
  Primary. Comparing its reported address with the first six factory
  bytes on the phone confirmed the driver's default order. No identifiers
  were collected in the results.
- With the BlueZ daemon stopped, the Debian 13 BlueZ 5.82 management
  tool observed 64 distinct LE addresses and two Classic addresses in
  separate ten-second windows. An address count cannot identify the
  number of physical devices. Four independent SSH sessions echoed a
  256 KiB random payload each over the built-in Wi-Fi. A subsequent
  fresh SSH login succeeded. No MT7921 or connectivity timeout was
  observed. Discovery stopped and the radio returned to its prior state.
- During setup, temporarily masking the daemon blocked Debian's service
  preset. The mask was removed, the daemon started manually and the
  controller was visible on D-Bus with Powered and Discovering both
  false. The service was disabled for startup. The package audit and
  system and user failed-unit lists were empty. No peer was paired.
  Test an owned keyboard, reconnection, media and calls separately.

#### Optional codec query

Two controller starts reported `Failed to read local supported codecs (-95)`.
An unexpected completion for `0x100d` appeared on the first. The
[pinned HCI core](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/net/bluetooth/hci_sync.c#L4885-L4894)
selects the v2 codec query on bit 2 of supported commands byte 45.
The BGF firmware advertises it, then rejects the request. Clearing
only that bit allowed the v1 query to run. This removed the first
warning and exposed a second one. The [capability reader](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/net/bluetooth/hci_codec.c#L64-L82)
then issued `0x100e` for each codec and the controller rejected it
four times per power-up. LE and Classic discovery still worked.

The [driver adjustment](../tools/titan2_bluetooth.py) clears bits 2 and 3
of byte 45 only in a successful, exactly sized Read Local Supported
Commands reply from this BGF driver. It preserves the v1 list and leaves
other adapters alone. Re-evaluate both queries if the firmware changes.

The final build passed 177 host tests and nine encrypted VM cases before
the supervised `boot_a` update. The live kernel ID matched. The controller
remained unbound through unlock. After manual binding, the first attempt
to power it failed with a software block. No scan started. With the
hardware switch unblocked we temporarily unblocked that controller only,
then restored its original state. The two ten-second windows saw 65 LE
and two Classic addresses. Four new 256 KiB SSH round trips passed during
discovery. Neither codec warning recurred and there were no Bluetooth or
Wi-Fi driver failures observed. The BlueZ adapter then reported Powered
and Discovering both false. The temporary USB login was turned off.

If discovery cannot start, check `rfkill --output ID,TYPE,SOFT,HARD` and
the desktop Bluetooth switch. [Debian's rfkill manual](https://manpages.debian.org/trixie/rfkill/rfkill.8.en.html)
explains how to distinguish software and hardware blocks. Respect the
owner's choice. The boot and bind paths do not change rfkill settings.
Pairing and headset audio were deferred.

#### Installed manual control

On this test system the reviewed [helper](../tools/bind_bluetooth.py)
lives at `/usr/local/sbin/tinux-bt`. It is root-owned, mode 0755.
The first bind used the original helper and unpacked BlueZ tools.
The current helper requires the installed `bluez` package. It verifies
the firmware search paths, address order and controller identity.
It does not enable a boot service. Keep `AutoEnable=false` in the
Policy section of `/etc/bluetooth/main.conf` during bring-up.

After local unlock, known working Wi-Fi and independent console checks,
use `sudo tinux-bt --bind` once to allow HCI power-up. If it succeeds,
use `sudo systemctl start bluetooth` to expose the adapter to GNOME.
Use `sudo tinux-bt --check` to verify an existing binding. This displays
no address. Avoid repeated binding on a failure. A normal boot resets
the binding. The manual path still needs Wi-Fi, so standalone operation
without an access point is a separate milestone.

### Cellular data before calls

Before the passive probe the kernel had `CONFIG_WWAN=y` and `CONFIG_MTK_CCCI=y`.
The modem node was disabled and DPMAIF unbound. No WWAN port or
ModemManager service was present. The [modem include](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-modem.dtsi)
adds a power domain, SIM wiring and a fixed board ADC value. Verify the
board assumptions before enabling this path.

We checked the [mtk-ccci patch](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/mm-titan2/mm-mtk-ccci.patch)
against [Debian source packages](https://deb.debian.org/debian/pool/main/m/modemmanager/).
For each version we checked both archive hashes against the corresponding
`.dsc`, accounted for the Debian patch series and ran
`git apply --check` on the affected paths. All three textual checks
passed. Only the separate matching-revision experiment below compiled
the daemon and plugin.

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

#### Passive modem probe

The [sleep comparison](power.md#next-sleep-comparison) found persistent
modem requests. LK reported a loaded modem image despite the disabled
Linux node. An LK handoff check and a Linux probe are separate steps.
Neither proves that the modem slept or that radio transmission is off.

1. On the running UFS retention profile, run
   [titan2_ccci.py](../tools/titan2_ccci.py) with Python 3 and no
   options. It reads the first 32 bytes of the LK device tree property
   using the [driver layout](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci.h).
   It checks the format 3 header, loaded flag, load errors, available
   tag window, no-map reservations and conflicts with static ranges.
   It never follows the pointer or reads the actual table. The test
   phone passed with three shared areas and four modem memory areas.
   The kernel exposes the driver with its control flags off. No WWAN
   port was present.
2. On the host add `--ccci-probe` to the
   [guarded UFS build](power.md#ufs-retention-trial). Use the same
   pinned kernel and two-entry loader. Only the Debian modem node's
   status changes. Do not add either power-domain property, SIM GPIOs,
   board ADC data or modem parameters. Keep the kernel command line
   and initramfs unchanged. Retain two checked copies of the previous
   signed image. The virtual disk tests cannot exercise this driver.
3. A separate attended boot is required to verify the actual
   [LK tables](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_lk.c#L217-L312).
   The [probe](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_md.c#L224-L302)
   maps resources and registers wake sources, diagnostic files and
   [five root-only character devices](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_cdev.c#L291-L348).
   Some support mapping shared memory. Leave them closed. Avoid raw
   tag dumps, debugfs commands and any modem service.
4. After a separately approved test, run the same script with
   `--bound`. Verify driver binding, root-only device permissions,
   disabled controls, no DPMAIF binding and no WWAN ports. Count the
   kernel success marker `modem set up by LK, left alone` without
   exporting raw logs. Check the kernel error count, UFS readback,
   Btrfs counters and Wi-Fi management. On failure preserve the
   previous boot profile. Never substitute missing handoff data.

Keep power control, modem startup, SIM access, calibration, network
registration and calls out of this test. The driver skips its modem
sleep record when the host interface is inactive. A successful probe
can establish readiness for a later power experiment only.

The signed probe image passed one attended boot. The handset loaded
the same kernel and initramfs as the UFS trial. Both packed boot
entries were checked before the update. The driver parsed the LK
tables and bound to the platform device. All five character devices
were root-owned with mode `0600`. The seven checked flags were off.
DPMAIF was unbound and no WWAN interface appeared. ModemManager was
inactive. The test did not open CCCI devices, SIM data, calibration files
or raw debugfs tables.

The [battery wake comparison](power.md#passive-ccci-sleep-result) passed
with `lk-owned` at entry and resume. The wakeup attribute was enabled
and the modem had no power domain attached. This profile leaves power
management of the modem outside Linux. Do not interpret the absence
of a modem sleep report as zero modem sleep. The
[report is conditional](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_md.c#L383-L411)
on an active host interface.

#### Passive CCIF preflight

On a verified, running probe with debugfs already mounted, use
`python3 -IB tools/titan2_ccci.py --bound --ccif` with read access to the
root-only metadata. The optional check reads the driver's
[LK layout](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_lk.c)
and FSM summaries locally. Keep the tables private. The check prints
only selected sizes and status. It never opens the raw tags, shared
buffers, CCIF registers or modem ports.

The reader also checks the modem node's interrupt names and GIC tuples.
The pinned passive DTB has watchdog SPI 491, CCIF0 SPI 228 and CCIF1
SPI 229. These are firmware interrupt specifiers. Linux can assign other
IRQ numbers. The running phone and the pinned DTB matched all three
entries. Presence in the tree cannot prove that the lines are armed or can wake the phone.

| Noncached region | Allocated bytes on the handset | Minimum bytes | Spare bytes |
| --- | ---: | ---: | ---: |
| CCISM_MCU | 738,304 | 737,920 | 384 |
| CCISM_MCU_EXP | 123,904 | 123,520 | 384 |
| RUNTIME_DATA | 4,096 | 4,096 | 0 |
| CCB_CTRL | 4,096 | 1,280 | 2,816 |

The [ring layout](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_ring.c)
includes 40 bytes for each of 16 queues, even empty ones. The
[runtime exchange](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_rt.c)
requires two 2 KiB halves. All four regions passed the alignment,
AP reservation and modem address bounds checks. None overlapped other
shared entries in either view. Include the unused tails because ring
initialization clears the entire allocation.

The [CCB check](#preparing-ccb-control-headers-before-handoff) also
verified one cached 22 MiB block on the same handset. This layout
uses the first 2 MiB for CCB users, then 20 MiB for raw logs. Require
4 KiB alignment and room for the raw tail. An LK table with separate
user or log regions needs a different layout check. Only the descriptors
and size summaries were used. No shared payload or logs were opened.

The restored phone reported `lk-owned` with the firmware clock request
released on both sides of the check. The only missing start prerequisites
were the deliberately disabled power control parameter and power domain.
All six CCIF clocks showed zero Linux prepare and enable counts. Those
reference counts cannot establish physical gate state. Keep
[the first handoff](#offline-first-handoff) separate from this probe.

#### Modem power and UFS

One published MT6878 downstream kernel provides a useful comparison
for the [missing UFS hook](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L401-L443).
Nothing's Tetris 16b tree describes a different phone. Titan 2 firmware
behavior still needs independent verification.

- With `CONFIG_SCSI_UFS_MEDIATEK_DBG`, modem RPC
  [0x4017](https://github.com/NothingOSS/android_kernel_device_modules_6.1_nothing_mt6878/blob/29f8208febe62c2cab173a149fb1bb5cce16db19/drivers/misc/mediatek/eccci/port/port_rpc.h#L58)
  [selects a hold or release](https://github.com/NothingOSS/android_kernel_device_modules_6.1_nothing_mt6878/blob/29f8208febe62c2cab173a149fb1bb5cce16db19/drivers/misc/mediatek/eccci/port/port_rpc.c#L1272-L1300).
  The [state machine](https://github.com/NothingOSS/android_kernel_device_modules_6.1_nothing_mt6878/blob/29f8208febe62c2cab173a149fb1bb5cce16db19/drivers/misc/mediatek/eccci/fsm/ccci_fsm.c#L116-L148)
  tracks whether it has acquired the hold.
- The [hold](https://github.com/NothingOSS/android_kernel_device_modules_6.1_nothing_mt6878/blob/29f8208febe62c2cab173a149fb1bb5cce16db19/drivers/ufs/ufs-mediatek-dbg.c#L1764-L1817)
  protects reference clock calibration. It takes a runtime PM reference,
  blocks new requests, waits for in-flight I/O and pauses clock scaling.
  The [power-off path](https://github.com/NothingOSS/android_kernel_device_modules_6.1_nothing_mt6878/blob/29f8208febe62c2cab173a149fb1bb5cce16db19/drivers/misc/mediatek/eccci/fsm/md_sys1_platform.c#L899-L921)
  tries to release any existing hold after switching off the domain.
  This does not establish that every power transition takes a hold.
- The pinned [Serlk RPC dispatcher](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_rpc.c#L597-L611)
  does not forward this opcode and its [default response](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_rpc.c#L659-L691)
  reports it unsupported. The probe cannot tell whether this device
  will ever request the operation.

The verified V01.00.14 platform ramdisk supplied
`ufs-mediatek-dbg.ko`. The same release's `vendor_dlkm.img` supplied
`ccci_md_all.ko`. In an isolated ARM64 guest we read the latter from
a read-only EROFS mount with `nosuid,nodev,noexec` and examined the
two uncompressed objects with [ELF checks](../tests/ccci_ufs.sh).
Run `sh tests/ccci_ufs.sh /path/to/ccci_md_all.ko /path/to/ufs-mediatek-dbg.ko`
with GNU AArch64 binutils on verified inputs. No module is loaded. The
test checks the imported and exported calibration functions, their call
sites in `ccci_ufs_io_operate` and the three callers of that handler.
It also checks for a zero argument in `md_cd_power_off` and
`fsm_routine_exception`. Swapped inputs, a duplicate consumer and a
fixture with one renamed caller all failed the check.

The same offline test checked a call in the factory `md_cd_power_off`
body to `__pm_runtime_idle` with flags 4 before the calibration release
site in disassembly order. Renaming that relocation in a disposable
fixture failed the test. This matches the
[Linux 6.1 implementation](https://github.com/torvalds/linux/blob/v6.1/include/linux/pm_runtime.h#L449-L475)
of `pm_runtime_put_sync`. The retired experiment called
`pm_runtime_put_sync_suspend`, which
[bypasses outstanding autosuspend delays](https://docs.kernel.org/power/runtime_pm.html#c.pm_runtime_put_sync_suspend).
A static call site does not establish which branch ran during the shutdown trial.

A separate manual inspection of `rpc_msg_handler` followed the bounded
dispatch table from base 0x4001 to index 22. That entry (0x4017) takes
one argument and calls `ccci_ufs_io_operate`. Operation 1 acquires a
calibration hold and 0 releases an existing hold. Both cleanup sites
request release. This identifies the kernel interface for V01.00.14.
The table and operation semantics are outside the automated check.
There is no runtime evidence of a calibration request during that trial
or of how the modem reacts to an unsupported reply.

For any future active test, prefer a RAM environment with userdata closed,
no swap and no original partitions mounted. Keep USB Rescue independent.
Do not acknowledge calibration requests without the protection they
require. The current [stop path](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L721-L745)
does not accept the LK-owned state. A start followed by a stop would
actually boot the modem. That is outside this probe.

#### CCIF clock return values

The [module check](../tests/ccci_ufs.sh) also found three static SiP
call sites in the factory `fsm_routine_start`. One uses command 14
(request) and two use 15 (release). Each passes the first result word to
`ccci_dump_write` without an intervening conditional branch. Renaming
the caller, SMC target or logger separately in disposable objects caused
each check to fail. No object was loaded and no SMC was issued.

The [Android caller](https://github.com/Serlk/titan2-android/blob/dcfc7cf0996b22ef96334eaa6108b2845ce704ae/modem/src/eccci/fsm/ccci_fsm.c#L1303-L1443)
logs `res.a0`. The [Linux port](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L547-L645)
tracks issuance in software. Static call sites establish neither how
many calls run per boot nor the value returned on this handset. Keep
the conservative stop on nonzero replies in simulation. Even a zero
reply needs independent evidence of clock state before a live grant.
Do not retry a request or release whose effect is unknown.

#### Offline first handoff

Run `python3 -IB tests/ccci_replay.py /path/to/clean/kernel` on a
development host with a C compiler and AddressSanitizer and
UndefinedBehaviorSanitizer. Use a private temporary directory. The
[runner](../tests/ccci_replay.py) verifies the five input hashes from
the pinned GPL-2.0-only [Serlk source](https://github.com/Serlk/titan2-linux/tree/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci).
It uses the actual FSM first start, boot ROM wait, power-off routine,
CCIF setup and teardown and queue layout against synthetic buffers.
Firmware calls, resets, IRQs, HIF work, runtime PM and hardware reads
are simulated. The harness stops at entry to CCB initialization, before
any modem restart or handshake. It cannot diagnose a physical reset.

- The original driver matched 17 expected traces. A missing exception
  mapping can trigger a reset in cleanup after the normal queues were
  cleared. A boot ROM timeout can trigger a second reset. The driver
  keeps bulk clocks enabled after successful preparation.
- Four injected conditions still reached CCB setup in the reference
  code. They were nonzero clock-request and flight-mode results, an
  unreadable power acknowledgement and a failed gate write.
- The [test-only candidate](../tests/ccci_candidate.py) retains the
  CCIF, HIF, IRQ, boot ROM and runtime PM order. It checks for positive
  power acknowledgement before taking CCIF and again before domain
  takeover. It requires confirmed power loss after the PM put, both
  gates set and a final acknowledgement of zero. Nonzero firmware
  returns stop the experiment conservatively. Their meanings on this
  firmware and cleanup after partial transitions still need validation.
- The candidate passed 27 traces including the original 17 inputs,
  five additional acknowledgement and gate cases and five UFS faults.
  Both suites ran on the host and in an offline Debian ARM64 VM. The
  candidate CCCI kernel directory also compiled under Clang 21 with
  the installed configuration. Only the userspace harness combines
  CCCI and the UFS guard. No boot image was built.

The [harness](../tests/ccci_replay.c) runs the candidate inside the
[UFS guard](../tools/ufs_window.c) with a synthetic host. A pending
resume, outstanding I/O or missing Hibern8 clock acknowledgement stopped
the test before the first CCCI action. Two late faults injected a task
during the PM put or a request at the CCB boundary. Both returned an I/O
error after the simulated transition. All paths restored UFS runtime PM
and released the simulated locks.

The late failures left the modem FSM in STARTING with a clock request
held. A UFS error cannot roll back a modem transition. Do not retry,
resume normal storage use or treat this as confirmed power loss.
The [follow-up](#partial-handoff-recovery) closes this case in simulation.
Hardware recovery remains unverified. The harness holds the
window across simulated waits. It does not exercise real workqueue
progress, IRQs or lock timing. The candidate stays outside the board
builder.

#### Partial handoff recovery

The third run of [the replay](../tests/ccci_replay.py) includes the
[recovery routine](../tests/ccci_recovery.c). It is an offline experiment
with no callable interface on the phone. In the private kernel copy the
routine is unregistered. Only the C fixture invokes it. It stops before
CCB setup and never asks the modem to start.

1. Serialize one attempt under the FSM lock. Require power control and runtime
   data disabled, an unused runtime PM device, wake support and both IRQ lines.
   The original bulk clock and ring setup still clears shared memory
   and resets CCIF. This is a destructive operation on real hardware.
2. During the boot ROM wait the test copy keeps the
   [RX worker](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_hif.c#L348-L391)
   from consuming the IRQ latch or dispatching packets. Stop IRQ producers,
   then drain polling and RX work before changing power. Reject a pending
   channel, exception or nonzero RX write index in either ring set.
   The RAM model assumes no cdev clients. A real integration must rule out
   [racing enqueues](https://docs.kernel.org/core-api/workqueue.html#c.cancel_work_sync)
   and independently verify that the modem tolerates this ordering.
3. Use the candidate's power checks and require the PM state to be
   suspended with no outstanding reference. A
   [synchronous put](https://docs.kernel.org/power/runtime_pm.html#c.pm_runtime_put_sync)
   consumes the reference even on error. Never repeat it. Check the RX
   indices again after a successful transition. These snapshots cannot
   exclude a concurrent write around the switch.
4. Unmap without a second CCIF reset. Request a firmware clock release
   exactly once after a successful clock request, still inside the UFS
   guard. Treat nonzero request and release results as unknown. Retain
   the outstanding flag on a failed release. The existing Linux bulk
   clocks remain prepared as in the pinned driver.
5. Publish STOPPED only after the guard returns success and the final
   modem PM checks pass. A late error produces FAILED after a transition.
   Refuse another attempt and the ordinary start path in the same trial.
   No error authorizes disk I/O, suspend or a modem restart.

Both the host and the isolated ARM64 guest passed 49 recovery traces.
The two earlier late UFS faults now end with no mappings, no RX work
and one confirmed clock release in the mock. A combined release and
storage fault leaves the request outstanding and the trial failed.
These tests use pinned IRQ setup, IRQ teardown and HIF stop code with
simulated kernel services. They exercise the observer branch, not a real
scheduler or a complete incoming packet. The modified CCCI directory
compiled for ARM64 with Clang 21 and the installed configuration.
No handset image was produced or tested.

#### Calibration request lifetime

Serlk's [Android RPC handler](https://github.com/Serlk/titan2-android/blob/dcfc7cf0996b22ef96334eaa6108b2845ce704ae/modem/src/eccci/port/port_rpc.c#L1182-L1209)
calls the [serialized UFS handler](https://github.com/Serlk/titan2-android/blob/dcfc7cf0996b22ef96334eaa6108b2845ce704ae/modem/src/eccci/fsm/ccci_fsm.c#L108-L137)
for the [0x4017 operation](https://github.com/Serlk/titan2-android/blob/dcfc7cf0996b22ef96334eaa6108b2845ce704ae/modem/src/eccci/port/port_rpc.h#L35).
Its [shutdown path](https://github.com/Serlk/titan2-android/blob/dcfc7cf0996b22ef96334eaa6108b2845ce704ae/modem/src/eccci/fsm/md_sys1_platform.c#L579-L589)
attempts release after the PM put and before the 4 ms wait.
[Exception handling](https://github.com/Serlk/titan2-android/blob/dcfc7cf0996b22ef96334eaa6108b2845ce704ae/modem/src/eccci/fsm/ccci_fsm.c#L425-L429)
also requests release. This agrees with the local factory module call
sites. It does not tell us when the firmware requests the hold.

The [calibration model](../tests/ccci_calibration.c) is independent of
the synchronous RAM window. It models a single owner serializing admissions,
worker completions and replies. Run it with `sh tools/check.sh`. The
standalone C model also passed under the address and undefined behavior
sanitizers on the host and in the ARM64 guest.

- Assign an epoch before enqueue and a unique ticket on admission.
  Reject duplicate operations, old epochs, late completions and wraparound.
  Do not open another epoch before confirmed shutdown and worker completion.
- Model a PM reference, blocked dispatch, drained commands and stable clocks
  before granting a hold. Unwind partial acquisitions in reverse order.
  The [downstream example](https://github.com/NothingOSS/android_kernel_device_modules_6.1_nothing_mt6878/blob/29f8208febe62c2cab173a149fb1bb5cce16db19/drivers/ufs/ufs-mediatek-dbg.c#L1672-L1719)
  can report a drain timeout after taking a reference and blocking requests.
- After a granted hold or uncertain reply delivery, a timeout alone
  cannot establish that calibration ended. Stop admission, suppress stale
  replies and keep protection until a confirmed shutdown. A failed UFS
  unblock remains stuck even if modem power is off.

The [KUnit suite](../tests/ccci_workqueue.c) uses the same
[owner model](../tests/ccci_owner.h) on two independent Linux ordered
workqueues. An RX work item must complete within 500 ms while a mock
storage worker waits up to one second. The cases cover normal progress,
shutdown during acquisition, deadline expiry and shutdown during release.
All four passed in each of two diskless ARM64 QEMU boots with one and
four virtual CPUs. Lockdep and atomic sleep checks were enabled, with
no warnings. The deadlines are test parameters. They cannot cancel a
wedged hardware operation. This model provides no RPC service and
holds no driver locks. A stuck block on mounted storage could hang the
system. Do not enable modem control on this evidence.

To reproduce the workqueue checks, use an isolated disposable copy of
the pinned kernel. Copy only `tests/ccci_workqueue.c` and
`tests/ccci_owner.h` to `lib/kunit/` and append
`obj-y += ccci_workqueue.o` to that directory's Makefile. Start from
ARM64 `tinyconfig`, enable the following options, run `olddefconfig` and
build `Image` with Clang 21. Check that the final config has no MediaTek
platform, CCCI or UFS host driver.

```text
CONFIG_PRINTK=y
CONFIG_BUG=y
CONFIG_TTY=y
CONFIG_SERIAL_AMBA_PL011=y
CONFIG_SERIAL_AMBA_PL011_CONSOLE=y
CONFIG_KUNIT=y
CONFIG_KUNIT_DEFAULT_ENABLED=y
CONFIG_DEBUG_KERNEL=y
CONFIG_PROVE_LOCKING=y
CONFIG_DEBUG_ATOMIC_SLEEP=y
CONFIG_ARM_GIC_V3=y
```

Use QEMU's ARM64 `virt` machine with GICv3, 1 GiB RAM, a serial console,
no storage, no network and no initramfs. Pass
`console=ttyAMA0 kunit.enable=1 kunit.filter_glob=tinux-ccci-owner kunit_shutdown=poweroff`.
Require all four KTAP successes, no skips or kernel warnings and a clean
poweroff on each boot. Keep this kernel separate from all board builds.

#### Calibration packets and ambiguous delivery

The [diskless RPC generator](../tests/ccci_rpc.py) takes the CCCI
header and channel definitions, argument walk, scalar reply helper and
[sender](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_rpc.c#L558-L605)
from the pinned Linux tree. The [KUnit peer](../tests/ccci_rpc.c)
uses linear Linux socket buffers and intercepts transmission in RAM.
No CCIF ring, cdev, UFS device or network adapter is attached.

Only a 32-byte request on RPC RX carrying a single four-byte operation
is admitted. The owner handles hold (1) or release (0). The reply
retains the slot, sets the response bit pattern and contains two
separate four-byte arguments, status and result, per
[Serlk's Android handler](https://github.com/Serlk/titan2-android/blob/dcfc7cf0996b22ef96334eaa6108b2845ce704ae/modem/src/eccci/port/port_rpc.c#L1182-L1206).
A success requires the storage operation to finish first. The fixture
makes no wire compatibility claim for failure replies. It rejects bad
framing, duplicate requests and stale boots without acknowledging them.
The exercise covers the full length range from zero through 2,049,
plus bad argument counts, sizes, channels, operations and slot range.

All guarded provider cases now take the hold through this packet path.
Four additional ones lose the reply after UFS has paused. Admission
closes immediately. The single KUnit thread retains the hold through
the simulated shutdown. With a fully verified shutdown it releases
once. A missing EMI protection bit or modem clock gate leaves the owner
uncertain and queues held until fixture destruction. A failing final
storage PM put leaves the owner stuck after queue restart and prevents
a second put. The peer never retries a power operation. An uncertain
reply alone cannot authorize resumption of real storage.

Two tests deliver independent socket buffers to a dedicated Linux
kthread. The submitting task cannot release the pause. The holder
keeps both UFS locks while sleeping between requests and rejects a
stale release or duplicate hold. On a normal matching release the
owner passes all four release checkpoints before sending its reply.
After a lost hold reply it rejects even the current release and
keeps both locks until the diskless fixture is destroyed. The caller
joins the owner before freeing the mailbox. This tests a single
outstanding request and a cooperative stop only.

Build the [UFS fixture](#ufs-runtime-pm-and-cancellation) and the
[checked provider](#checking-md-isolation-before-changing-power) together.
Enable `CONFIG_NET=y` for socket buffers, without attaching any network.
Before compilation add the following to the disposable source tree.

```sh
python3 -IB tests/ccci_rpc.py "$src" > "$src/lib/kunit/ccci_wire.c"
echo 'obj-y += ccci_wire.o' >> "$src/lib/kunit/Makefile"
```

Run `tinux-ccci-rpc` and the other five suites separately. Each of one
and four ARM64 virtual CPUs passed seven packet cases, 91 checked provider
cases and the same 91 other cases. The fixture processes one transaction
per owner at a time. Live transport, concurrent producers, forced
cancellation, post-fault hardware recovery and the firmware's need for this
opcode are unverified. Keep the installed driver passive.
The two changed suites also passed three more runs per CPU count
with lockdep and atomic sleep checks enabled.

#### UFS runtime PM and cancellation

The [diskless KUnit suite](../tests/ufs_workqueue.c) distinguishes two
operations. The RAM guard starts with an already suspended host. A
calibration hold starts with an active device. They cannot be
interchanged.

**Suspended host.** The test compiles the unmodified `tinux_idle` and
`tinux_guard` bodies. Two real blk-mq queues share a tag set, with one
queue already quiesced by the caller. The cases exercise a pending
user, missing Hibern8 acknowledgement, late activity, scan and scaling
lock contention, cancellation and reuse. They check the inherited
queue depth, PM counters and lock release.

One negative control reproduced a blind spot. With host runtime PM
disabled, a synthetic child resumed and suspended within the callback.
Both boundary checks passed. Disabling that child blocked its own
resume, but another level below it could still resume. This follows the
[kernel's handling of disabled parents](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/base/power/runtime.c#L843-L927).
The [supplier path](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/base/power/runtime.c#L279-L316)
also accepts `-EACCES` from a disabled supplier. Do not try to protect a
live stack by disabling PM on a fixed list. The fixture has a synthetic
parent chain, with no SCSI device links, transport or silicon. There is
no evidence this race occurred during the handset trial.

**Active device.** A single worker takes a real runtime PM reference
on a synthetic child and runs the pinned [UFS pause, drain and resume
functions](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/ufs/core/ufshcd.c#L1180-L1384).
The SCSI budget bitmap, scan mutex, blk-mq dispatch barriers, scaling
rwsem and timer are real. The task doorbell, hardware clock hold and
release, power callbacks and peer are simulated. An independent test
thread checks both queues and locks before signalling release. The
same worker resumes dispatch and drops the PM reference.

The active cases cover a paired hold and release, cancellation before
grant, unknown grant delivery until simulated peer shutdown, a transient
task, a stuck SCSI budget bit and a stuck task. The last two deliberately
emit one drain timeout each and grant nothing. The 20 ms parameter
applies to the drain loop, which sleeps between checks and checks again
after the deadline. It cannot bound PM, lock acquisition, quiescing,
release or a wedged worker. Fixture watchdogs fail the test and clean up
synthetic state. They do not authorize releasing a real hold.

**Reproduction.** In a disposable checkout of the pinned kernel, use
the same toolchain, VM and config as the owner tests above. Also enable
`CONFIG_PM=y`, `CONFIG_BLOCK=y` and `CONFIG_SCSI=y`. Keep the hardware
drivers disabled. From the Tinux checkout, set `src` to the private
kernel source directory and prepare the extra test before building.

```sh
python3 -IB tests/ufs_kunit.py "$src" > "$src/lib/kunit/ufs_workqueue.c"
cp tests/ccci_owner.h tests/ufs_wlun.h tests/ufs_join.h "$src/lib/kunit/"
echo 'obj-y += ufs_workqueue.o' >> "$src/lib/kunit/Makefile"
```

The [generator](../tests/ufs_kunit.py) verifies the UFS core, host
driver and register header hashes. Use `kunit.filter_glob=tinux-ufs-guard` for
the diskless boot. Keep generated sources and kernels private.
Expect three deliberate drain timeouts (one stuck SCSI budget and two
stuck task doorbells) and one injected reference-clock timeout.

All 35 cases passed with lockdep and atomic sleep checks on both one
and four ARM64 virtual CPUs. The four calibration owner cases also
passed on both. Three further boots per CPU count repeated the UFS
checks. Keep the installed kernel passive.

#### Handset UFS power topology

A read-only SSH check on the restored two-entry CCCI probe found all
six logical units, including the UFS device well-known logical unit
(WLUN). The previous reader counted **zero** links because it only
looked for per-device aliases. The corrected [reader](../tools/ufs_pm.py)
found five kernel device links with runtime PM enabled and
`sync_state_only=0`. All five had class entries without endpoint aliases.

| Consumer group | PM links | Link status | Runtime status in one sample |
| --- | ---: | --- | --- |
| Three disk units with the `sd` driver | 3 | active | suspended |
| Two other units | 2 | available | suspended |

The controller, host, target and device WLUN were also suspended in
that sample. Driver binding and power state are different observations.
Another sample included active devices. These non-atomic reports cannot
measure standby current, prove uninterrupted suspension, establish clock
state or explain the inconclusive modem trial. This check changed no phone
settings or partitions and needed no recovery.

The pinned [UFS driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/ufs/core/ufshcd.c)
creates links during `sdev_init`, before the [SCSI scan](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/scsi/scsi_scan.c)
publishes the consumer in sysfs. The [driver core](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/base/core.c)
can keep the class object even if creating a [symlink to an unpublished
device](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/fs/sysfs/symlink.c)
fails. This ordering is consistent with the observation.

On an authorized running handset, use `python3 -IB tools/ufs_pm.py` as
an ordinary user. It checks the controller and WLUN driver identities,
the six unit paths and SCSI bus aliases, then cross-checks each
supplier-first `/sys/class/devlink` entry against its virtual device.
If present, all four endpoint aliases must agree. `link_evidence`
distinguishes class-only records, complete records and missing records.
A zero PM flag reduces the PM count without making the link missing.
An inconsistent path or unexpected attribute stops the report.
Only aggregate counts and allowlisted states are returned.


#### Active WLUN admission

The [KUnit-only experiment](../tests/ufs_wlun.h) builds on the UFS
drain test. It uses the real Linux SCSI reference, runtime PM, lock,
queue and completion APIs on synthetic devices. No SCSI device or
driver is registered. The foreground test can change pointer identity,
remove a mock binding or hold a competing lock after the worker gets
a reference.

1. Under the host spinlock, take a SCSI reference on the online device
   WLUN, following the lookup in `ufshcd_set_dev_pwr_mode`. Drop the
   spinlock before any sleeping operation. The reference protects object
   lifetime. [Queue teardown](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/scsi/scsi_sysfs.c)
   and unbinding require separate exclusion.
2. Try the scan mutex and device lock, then recheck the pointer, host,
   state and binding. Take [active-only PM references](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/base/power/runtime.c)
   on the controller and WLUN. Only a return value of one acquires a
   reference. Refuse a sleeping or PM-disabled target without waking it.
3. Quiesce dispatch and try the scaling write lock on the same worker.
   Call the pinned drain directly to avoid taking the scan mutex twice.
   Its internal hold has ended by the time it returns. Model an additional
   hold and a separate acknowledgement before allowing one synthetic
   operation. Release locks and restore dispatch before dropping the PM
   and SCSI references.

The fifteen WLUN cases cover the success path, suspended and disabled
PM, cancelled lookup, removal, unbinding, three lock conflicts, a stuck
task and five forms of missing or inconsistent clock evidence. In this
model an active clock requires the cached on flag and **both** request
and acknowledgement set in a single sample. An all-ones read is rejected.
Only the simulated second hold spans the final check. No setup request
is made during admission.

Two separate negative controls execute the pinned
[MediaTek clock routine](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/ufs/host/ufs-mediatek.c#L340-L395)
with synthetic MMIO and no firmware calls. With the cached on flag set,
setup returns success without reading the register. With an injected lost
request and both bits clear, the equality check also returns success and
sets the cached flag. The independent on-state check rejects both samples.
These are injected conditions. Neither was observed on the handset.

Six more cases exercise the exact clock check generated by the
[RAM lab patch](../tools/titan2_md_lab.py). After a release request, the
original equality test can also match two stale **on** bits. The lab
accepts the driver's existing sample only when both bits are clear and
the link is in Hibern8. It discards stale evidence on entry. A cache
hit, a timeout, an active link, both bits set or an all-ones read leaves
the guard closed. No extra register access is needed. The patched UFS
and CCCI objects also compiled against the handset configuration in a
separate ARM64 guest. The [passive RAM guard](ram-window.md#handset-guard-after-apu-initialization)
also passed once on the handset with the revised clock check.

The worker cannot answer a real modem RPC. Trylocks address lock admission
only. Quiescing and the real clock hold may still block. The tests cannot
prove hardware accessibility, a physical clock transition, or safety
during live queue teardown. An active reference-clock sample would still
be separate from the modem calibration acknowledgement and the later
release message.

#### Runtime PM versus modem power

The retired shutdown trial used `pm_runtime_put_sync_suspend()`.
Serlk and the factory path use `pm_runtime_put_sync()`. In Linux the
[idle request](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/base/power/runtime.c#L473-L528)
can consult an idle callback before suspend. Both paths can reach
[genpd runtime suspend](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/core.c#L1180-L1193).
A device can report successful runtime suspension even when its domain
provider failed to switch off.

The [MT6878 domain table](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mt6878-pm-domains.h#L198-L230)
lists three protection requests for MD. In the pinned
[provider](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mtk-pm-domains.c#L1276-L1333)
a failed protection can return before the power switch. The display
recovery branch does not apply to MD. An earlier protection may already
have taken effect. The actual bus state after a timeout is unknown.

The [diskless domain test](../tests/ccci_domain.c) exercises both calls
on fresh synthetic devices. The kernel runs real runtime PM and genpd.
The provider models only the order of the three protections and the final
power acknowledgement. There is a single consumer, no competing PM user,
no idle veto and no autosuspend delay.

Each call returned zero and released its usage reference in all five
cases. The device reported suspended each time. The domain reached OFF
only on the clean path. It stayed ON when the first, second or third
protection timed out and when the simulated final acknowledgement failed.
The [retired path](../tools/ccci_window.c) already required a separate
ACK check. It could reject an asserted ACK after the return, but cannot
undo a partial bus transition or help if the call never returns.
The result cannot explain the handset observation or make the calls interchangeable
on every system. Keep modem control disabled. Before considering another
handoff, establish how to observe completion and safely handle failure
at each protection step.

To reproduce, follow the [diskless KUnit setup](#calibration-request-lifetime)
in a fresh private tree. Use the same PM, lockdep and serial console
options. In the disposable test tree only, enable the hidden
`CONFIG_PM_GENERIC_DOMAINS` dependency before `olddefconfig`.

```sh
cp tests/ccci_domain.c "$src/lib/kunit/"
echo 'obj-y += ccci_domain.o' >> "$src/lib/kunit/Makefile"
cat >> "$src/lib/kunit/Kconfig" <<'EOF'

config TINUX_DOMAIN_TEST
    def_bool y
    select PM_GENERIC_DOMAINS
    depends on KUNIT && PM
EOF
```

Enable `CONFIG_SUSPEND=y` and check `CONFIG_PM_SLEEP=y` and
`CONFIG_PM_GENERIC_DOMAINS=y`. Keep `ARCH_MEDIATEK` and `MTK_CCCI`
disabled. Filter with `kunit.filter_glob=tinux-md-domain`.

#### Testing Serlk's MD power callbacks with the storage owner

The restored phone matches the passive configuration in six read-only
checks. The device tree declares the watchdog, CCIF0 and CCIF1 interrupt
tuples. The MD node has no domain attachment or RAM trial property.
The expected driver is bound, wakeup is enabled, the queried control
switches are off and neither DPMAIF nor WWAN is active. This checks
configuration only. It cannot demonstrate interrupt delivery, a live
modem handoff, paging or a wake from a mobile network.

The earlier generic domain fixture models a provider. To exercise the actual
[Serlk callbacks](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mtk-pm-domains.c#L1276-L1369)
and [MT6878 table](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mt6878-pm-domains.h),
[the generator](../tests/ccci_provider.py) verifies the local provider,
three headers and CCCI FSM by SHA-256. It inserts the selected functions
into the [diskless test](../tests/ccci_provider.c), including the
[CCCI ACK reader](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L312-L319). The domain
includes the actual MD power sequence, protection loops and ACK predicates.
Each poll evaluates one simulated final sample. Register contents, clocks,
supplies, timing, LK state and the UFS owner are synthetic. The VM runs
the real Linux runtime PM and genpd code. It has no MediaTek platform,
UFS host or CCCI driver.

Use the diskless kernel configuration from the domain test. Place
`ccci_owner.h` in `src/lib/kunit/`, generate the adjacent file with
`python3 -IB tests/ccci_provider.py src >src/lib/kunit/ccci_provider.c`
and add `ccci_provider.o` to the same KUnit Makefile. Build that object
with `KCFLAGS=-Werror`, rebuild the Image and boot with
`kunit.filter_glob=tinux-md-provider`. Keep the generated file and
Image private and outside the phone build.

The first nine runtime cases start with ACK high and the software domain off,
as in the handoff model. The three protection stages are INFRA_1,
INFRA and EMI. Power-on clears them in reverse order. The EMI fault
sets only one of the two requested bits.

| Fault injected | Observed outcome in the test |
| --- | --- |
| None | The ACK fell after all three protections. The owner released once. Power-on cleared the three protections. |
| First, second, partial EMI or power-off ACK timeout | Runtime put returned zero and the device was suspended. The provider and genpd still reported ON. A second get succeeded without running the provider. The owner retained the hold and rejected the next epoch. |
| Power-on ACK or any of three protection clear timeouts | Runtime resume failed. The software domain stayed OFF with isolation already removed. For the clear failures the simulated ACK was high. |

The owner models an existing hold at teardown. Release requires
a successful provider result, matching core and provider states, the
isolation flag and a fresh check of ACK and all three protections.
The CCCI reader and the provider use the same ACK bit. This second
sample is independent of the earlier return value but shares the same
underlying source. The second get deliberately tests what an unsafe retry would
observe. Never use it as a hardware recovery strategy.

Four more cases call the real [genpd noirq callbacks](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/core.c#L1404-L1492)
with a runtime reference held. An in-band wake path avoided all domain
transitions. Without the path, a clean cycle powered down and back up.
A partial EMI timeout during suspend left protection active across resume.
On a release timeout, resume returned zero and genpd reported ON while
the provider still reported unpowered. Validate the wake path before
sleep and confirm provider state before any subsequent transport access.

Four original cases first let power-off complete successfully, then
inject an unreadable ACK, a stale high ACK, an unreadable EMI status or
one missing EMI protection bit into the verification sample. Each case
left the simulated UFS hold intact and refused a new epoch. The checker
reads a synthetic register bank only. Physical access to those registers
at the relevant stages remains unverified. A failed check does not
license another PM put, retry or automatic power cycle.

All 17 original cases passed separately on one and four ARM64 virtual CPUs with
lock checking enabled. The other 48 domain, owner and UFS cases passed
on each configuration. No test performs real suspend, proves a recovery
sequence or identifies what happened during the handset shutdown trial.

#### Checking MD isolation before changing power

The [handset control](ram-window.md#handset-lk-status-comparison) gives
us a starting point. The modem power request and ACK were high with
no isolation or bus protection at both observations. The diskless model
checks this starting state before the first Linux get. It now models
the power request separately from ACK. Final verification samples
the request, ACK, both isolation bits and all protection groups twice,
then passes one verdict to the simulated UFS owner.

The pinned provider ignores the return from
[clearing isolation](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mtk-pm-domains.c#L1177-L1187)
and [setting it](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mtk-pm-domains.c#L1297-L1318).
The second KUnit variant checks that return and immediately verifies
both bits against the expected mask. It only accepts the MT6878 MD
descriptor. On a clear failure it takes the existing basic clock and
regulator cleanup path. On a set failure it returns before subsystem
clocks have been dropped.

The [shared helper](../tests/ccci_fields.h) now runs in the checked
KUnit provider and compiles into the disposable board-configured
provider. Only MT6878 MD gains the readback. Other domains keep the
original write and return handling. The unmodified provider remains
the KUnit control. A host regression checks that the board generator
emits both isolation checks and both bus protection checks. The
board-configured objects refuse modem startup and were never installed.

Use the same build as above. Generate a second translation unit with
`python3 -IB tests/ccci_provider.py --checked-isolation src >src/lib/kunit/ccci_checked.c`.
Include `ccci_checked.o`, `ccci_provider.o`, `ufs_workqueue.o`,
[`ccci_wire.o`](#calibration-packets-and-ambiguous-delivery) and
[`ccci_start.o`](#first-start-under-one-ufs-owner) in the same
built-in kernel with `CONFIG_NET=y` and no network device. Copy `tests/ufs_join.h` into `src/lib/kunit/` and run the
`tinux-md-checked` and `tinux-md-provider` suites separately.

Each variant ran the 17 original cases, four extra verification
faults and nine isolation faults. The four extra faults were a held
power request despite a low ACK, an unreadable isolation register,
a partial isolation mask and an EMI bit lost on the second read.
Each kept the storage hold. The nine cases injected a write error,
one latched bit or an unreadable register at each step below.
The mock allows power commands to succeed despite an isolation fault.

| Step | Pinned provider in the model | Checked provider in the model |
| --- | --- | --- |
| First get from LK | Issues an ON command. A lost clear can be invisible in the final sample because both bits were already clear. | Fails before the command. The LK request and ACK stay high. |
| Shutdown | Issues an OFF command. The final check refuses release of the storage hold. | Stops after asserting bus protection. Request and ACK stay high. The storage hold remains. |
| Restart after a verified OFF | Issues an ON command and drops protection. | Refuses the command and leaves protection asserted. |

For the three failed shutdowns, runtime put still returned zero and
the device appeared suspended in both variants. Neither allowed a
late release or a new storage epoch. The checked variant sent no new
power command in any of the nine fault cases. The synthetic clock
and supply counts matched the software state. Each variant passed
30 cases on one and four ARM64 virtual CPUs. All 48 accompanying
domain, owner and UFS cases passed on each configuration.

Stopping here can leave a powered modem behind an isolated bus. A
matching latch does not prove electrical isolation. The tests do not
establish that an LK-owned supply can be released, that a later
automatic retry is safe or that this fault occurred on the phone.
Keep the candidate outside handset builds. The next integration must
prevent further transport access after an uncertain transition, even
when upper layers return success. Do not infer an OFF state solely
from the PM return or a single ACK.

#### Checking the request behind each protection ACK

Serlk's [bus protection functions](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mtk-pm-domains.c#L374-L414)
issue each write and poll the status. The MT6878
[Android table](https://github.com/NothingOSS/android_kernel_device_modules_6.1_nothing_mt6878/blob/957dac185efe46cbf6336b0fff9516d84c8cd78f/drivers/soc/mediatek/mtk-scpsys-mt6878.c#L107-L122)
also gives a separate enable register for each group. Its
[SET helper](https://github.com/NothingOSS/android_kernel_device_modules_6.1_nothing_mt6878/blob/957dac185efe46cbf6336b0fff9516d84c8cd78f/drivers/soc/mediatek/mtk-scpsys.c#L414-L479)
tries the enable readback in a retry loop, then returns the status
poll result. The clear path uses the status poll alone.

| Group | Enable | Status | MD bits |
| --- | --- | --- | --- |
| INFRA 1 | 0xc50 | 0xc5c | 9 |
| INFRA | 0xc40 | 0xc4c | 11 |
| EMI | 0x80 | 0x8c | 6 and 7 |

The [MT6878 clock checker](https://github.com/NothingOSS/android_kernel_device_modules_6.1_nothing_mt6878/blob/957dac185efe46cbf6336b0fff9516d84c8cd78f/drivers/clk/mediatek/clkchk-mt6878.c#L839-L841)
lists the EMI enable at `0x40`. Both offsets also occur in the Titan 2
V01.00.14 factory image. The stock switching path uses the table above.
The diagnostic list alone cannot establish the enable offset.

To reproduce the offline comparison, verify the factory boot fragments
with [stock_boot.py](../tools/stock_boot.py). Inspect the following ELF
objects from the first vendor ramdisk without loading them.

1. In `mtk-scpsys-mt6878.ko`, resolve the name relocation of the `md`
   entry in `scp_domain_mt6878_spm_data`. The three 32-byte protection
   rows at byte offset `0xb4` use bus indices 1, 1 and 2. Index 2
   resolves to `nemicfg-ao-mem-reg-bus`. Its SET, CLEAR, enable and
   status offsets are `0x84`, `0x88`, `0x80`, `0x8c`. Both masks are
   `0xc0`.
2. Follow the `regmap_read` relocations in `mtk-scpsys.ko` at
   `scpsys_bus_protect_enable`. The SET retry reads the field at row
   offset `+0x0c` and the status poll uses `+0x10`. That distinguishes
   how the two fields are actually used.
3. In `clk-chk-mt6878.ko`, resolve the `rn` rows for
   `GLITCH_PROTECT_EN` and `GLITCH_PROTECT_RDY` on the same
   `nemicfg_ao_mem_reg_bus` bank. They list `0x40` and `0x8c`.

The [last handset run](ram-window.md#handset-result-with-paired-clock-requests)
read both INFRA pairs and only the EMI status. The revised
[passive RAM observer](ram-window.md#paired-observations-during-passive-attach)
uses the same `0x80` as the offline provider fixture. The host model
rejects changes in the bank, mask or CLEAR offset before the EMI read.
It covers all three nonzero request values with clear status. The
module comparison establishes the factory driver's choice. Register
semantics, safe rollback and bus quiescence still require separate
evidence before switching power.

The [test provider](../tests/ccci_provider.py) keeps the three Serlk
polls. It checks the return from each write and compares the masked
[enable and status fields](../tests/ccci_fields.h) before asserting
isolation on shutdown and before declaring power-on complete. The
consumer checks both sets of fields again with the power and isolation
readbacks. Only the offline MD path gains these checks. No extra SET,
CLEAR or runtime PM retry is issued.

Eleven additional faults ran on each provider. The five in each
direction included a bad enable bit in each group despite a matching
status, an unreadable EMI enable register and an error on the second
write despite matching levels. The last case changed one EMI enable
bit on the consumer's second sample after shutdown.

| Fault phase | Original provider | Checked provider |
| --- | --- | --- |
| Shutdown | All five reached isolation and sent OFF. A matching readback hid the write failure even from the consumer. | All five stopped before isolation and OFF. Runtime put still returned zero. |
| Restart | All five reported success. The command and power ACK were high. | All five refused success. The command had already been sent and ACK was high. |
| Late change | Consumer kept the storage hold. | Consumer kept the storage hold. |

The checked runs kept storage blocked on every injected failure.
The two provider suites passed 54 original and 136 checked cases
on each of one and four ARM64 vCPUs. The other five suites passed
67 cases in each configuration. The disposable board-configured
objects also compiled with startup disabled.

Checking command delivery cannot drain in-flight DMA.
A failed restart can leave the modem powered even though Linux has
rejected startup. Before a handset trial, establish how to exclude
[late writes](#a-peer-write-between-two-checks) during initialization
and how to contain a partially applied transition with UFS held.
Keep the [passive handset](power.md#modem-and-apu-handshakes-on-the-passive-handset)
as the control.

#### Joining CCCI to the provider test

The [same generator](../tests/ccci_provider.py) also extracts Serlk's
[CCCI shutdown function](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L401-L443).
The first get and synchronous put call real runtime PM and genpd in
the diskless kernel. IRQ stop, the four millisecond delay, the firmware
flight mode request and the clock operation are stubs. In the first
eleven cases the last two count calls and model successful replies.
No packet, SIM or radio operation is part of this test.

A fault on the first get is injected before the call. Shutdown faults
start inside the off callback.
Final read faults start only after the provider has returned.

| Scenario | Pinned code with simulated hardware | Checked test |
| --- | --- | --- |
| Clean control | Continues to both stubs and marks the LK modem gone | Same, releases the simulated UFS hold once |
| Another shutdown after a clean cycle | Continues to both stubs | Uses the new completion and releases the new hold once |
| A previous clean shutdown followed by an extra runtime reference | Reports error but still calls both stubs | No new off callback. Stops before both stubs and preserves the extra reference |
| Lost initial clear, lost isolation set or half isolation | Both stubs run and the function returns success | Stops before both stubs |
| Partial EMI protection or ACK stays high on shutdown | Returns an error but still calls both stubs | Stops before both stubs |
| ACK unreadable after put, request high or EMI changes on the second sample | Both stubs run and the function returns success | Stops before both stubs |

The checked test compares callback counts immediately before and after
the synchronous put. It requires one new off callback on the same task,
a suspended device with no runtime reference, agreement of software
states, a low ACK and two complete matching hardware samples. An
unreadable ACK is an error. In all nine fault cases it prevented
both stub calls, kept the simulated storage hold and refused a new
epoch. Only the simulated holder released the extra reference. Each
variant passed **41 cases** alongside the other 48 domain, UFS and
owner cases on one and four ARM64 virtual CPUs.

The fixture can observe both sides of the operation. The runtime
PM return alone cannot convey that information. The tests above use
a serialized caller.

#### Cancellation and late power changes

The same two suites now inject two additional failures in the final
[flight and clock sequence](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L434-L443).
The unmodified consumer reported success both when the simulated
firmware returned a nonzero status and when the simulated clock update
failed. In the checked test, a nonzero firmware result stops the clock
call. Either failure keeps the hold and prevents another start.
Treating a nonzero result as unconfirmed is a test assumption. The
handset firmware contract and physical clock state need separate
verification.

Seven more cases in the checked suite schedule the shutdown function
on a Linux workqueue. The owner closes admission and keeps the device
alive until the work finishes. The worker and owner compete for one
decision using an atomic state per work item. Only the owner publishes
the result after `flush_work()`. A commit grants permission to attempt
the remaining steps. Success still requires the complete sequence.

| Forced order or injected fault | Expected result |
| --- | --- |
| No cancellation | One simulated flight request, one clock call and one release |
| Cancellation wins after the synchronous put | Neither call runs. The owner retains the hold even if the domain has already switched off |
| Commit wins before cancellation | Cancellation waits for the worker. Successful completion releases once |
| EMI changes between samples | No commit or release |
| A second actor resumes the device after commit | The check immediately before the firmware call rejects the stale observation. Only the second actor drops its new reference |
| Firmware or clock failure after commit | No release or new epoch in either case |

Both successful cases replay a duplicate completion against a fresh
hold. The old epoch cannot release it. The fixture pauses the worker
outside the domain callback to force both orders. It skips the
physical delay. It does not run a real driver removal or prevent
another PM consumer from changing state after the last check.
Cancellation cannot reverse a power transition already attempted.

The expanded suites passed **43** pinned and **50** checked cases on
each of one and four ARM64 virtual CPUs. The other 48 tests also passed
on each configuration. The handset build includes none of this fixture.
A live handoff would still need exclusive ownership through the last
hardware operation and a recovery path for partial failure. Neither a
safe retry nor cellular registration or deep sleep has been established.

#### Distinguishing domain notifications from hardware state

In the [pinned genpd core](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/core.c)
a failed power-on can end in an OFF notification. A failed power-off
can end in ON. Neither event identifies the operation on its own.
The [notification tests](../tests/ccci_notify.h) register a notifier
on a synthetic, single-consumer domain. The observer requires a single
`PRE_OFF → OFF` sequence on the initiating task for the synchronous
put. Extra references can suppress the callback entirely. A later
`PRE_ON → ON` invalidates an otherwise successful observation.
Only the clean case releases the simulated storage hold.

The [RAM rehearsal](ram-window.md#attaching-the-modem-domain-without-switching-it)
uses a different notifier. It denies all transitions. The checked suite
uses the actual passive notifier and runtime PM guard from
[the lab CCCI code](../tools/ccci_window.c). In the diskless guest a
competing resume-and-get returned `-EACCES` while runtime PM was disabled.
A no-resume reference can still increment the count. The guard rejects
that case and leaves the reference to its owner. Runtime PM is restored
after failure, including a simulated storage timeout. A request outside
this interval is rejected by the notifier and invalidates the run.

These observations are bounded to a single test device. Linux
[runtime PM](https://docs.kernel.org/power/runtime_pm.html#c.pm_runtime_disable)
may service a pending resume while disabling PM. This API does not lock
out other domain consumers, platform firmware or direct hardware users.
A future active implementation must retain the provider checks and
keep the domain stable until verified clock readback. No simulated
event authorizes a retry after a partial transition.

The diskless suite ran 63 checked, 43 reference and 48 supporting
cases with one and four ARM64 virtual CPUs. This includes eight passive
checks and five notification traces in the checked kernel. The generator
requires `tools/ccci_window.c` and `tests/ccci_notify.h` with the checkout
layout intact. The notification trace uses a separate test-only
observer that permits simulated transitions. Only the passive denial
path is in the lab kernel.

#### Holding the domain through storage release

The [diskless shutdown tests](../tests/ccci_notify.h) add a competing
Linux worker after a synchronous put. In the control case it resumed
the sole consumer after a valid off-state readback. This reproduced
the race without any simulated firmware failure.

The guarded cases arm a notifier before the put. Only the owner's
single `PRE_OFF → OFF` sequence qualifies. The test then disables
runtime PM for that consumer, rechecks the domain and performs the
last simulated firmware, clock and storage operations. It keeps the
notifier until runtime PM is enabled again. No worker waits inside a
notifier. Only the owner closes the simulated UFS hold.

| Injection | Observed result in KUnit |
| --- | --- |
| Resume between the put and disabling runtime PM | The notifier returned `-EPERM`. No flight or clock call ran. Storage stayed held. |
| Resume before the flight call, between flight and clock calls, or after the first full readback | Each competing get returned `-EACCES`. The clean path released once. A get after release and removal of the veto succeeded. |
| Extra no-resume reference or partial EMI protection at the last check | The owner retained the hold. Only the simulated holder dropped its reference. |
| Firmware error or clock write error | The owner retained the hold. A firmware error skipped the clock write. |
| Failed gate read, missing bit 8 or 9, or a bit lost between samples | Even after a successful write, storage stayed held. |
| Worker get immediately after simulated UFS thaw | Runtime PM was still disabled. The get failed and the owner released exactly once. |
| Extra no-resume reference or lost gate bit after thaw | The owner entered `STUCK`. Replaying a successful completion could neither release storage twice nor start a new epoch. |

The generator extracts the pinned CCCI clock helper and its mask, and
redirects the register update into a synthetic word. The test checks
both gate bits twice and preserves an unrelated bit. It models the
final call order separately from the unmodified CCCI shutdown replay.
Firmware replies, register reads and storage release are simulated.
A stuck hold is containment only. There is no automatic recovery.
These checks cannot exclude a firmware write, handle device teardown,
or make the final sample and a real UFS thaw atomic.

The first run covered 80 checked cases including these 17. The reference
suite has 43. With 48 other cases, **171** passed on each of one and
four ARM64 virtual CPUs with lock checking enabled. Five additional
boots per CPU count repeated all 80 checked cases. The installed and
RAM kernels include none of the simulated shutdown paths.

#### Joining modem shutdown to UFS release

The [shared KUnit fixture](../tests/ufs_join.h) initially connected 23 guarded
shutdown cases to the pinned kernel's UFS command pause and resume
helpers. The unguarded control remains separate. The
[generator](../tests/ufs_kunit.py) inserts observation points in the
verified source. The owner pauses two Linux block queues, keeps a
synthetic clock hold through the release and holds a runtime reference on
a synthetic storage child. The MD put still uses `pm_runtime_put_sync`.
Only the storage child uses `pm_runtime_put_sync_suspend`.

The four checkpoints follow the scaling unlock, tag set restart, SCSI
scan unlock and storage PM put. At each one, a separate worker requesting
a modem resume got `-EACCES` and the owner had yet to report completion.
The last three cases inject a no-resume reference after scaling, a lost
modem clock gate after queue restart or a failing storage PM put. Each
blocks another start. Once queue release begins the owner cannot
retract it. The failing put consumes the reference exactly once.

The diskless ARM64 guest passed 87 checked, 43 reference, nine domain,
four owner and 35 UFS cases on **each** of one and four virtual CPUs.
Five more boots per CPU count passed all 87 checked cases with lockdep
and atomic sleep checks enabled. Queueing and locks use Linux code.
Controllers, provider registers, storage, clocks and firmware are
synthetic. Fixture teardown can discard a retained hold because there
is no media or live peer. A live controller still needs recovery after
a partial transition. Keep this experiment out of board kernels.

#### Keeping the modem domain on during sleep

The [MT6878 domain description](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mt6878-pm-domains.h#L198-L230)
sets `MTK_SCPD_ACTIVE_WAKEUP`. The provider maps this to
`GENPD_FLAG_ACTIVE_WAKEUP`. During system sleep, [Linux genpd](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/core.c#L1541-L1621)
also checks the current device wake path and out-of-band flag.

Four additional [diskless KUnit tests](../tests/ccci_domain.c) call
the real genpd suspend and resume callbacks for the noirq stage.
A synthetic single-consumer domain counts provider calls. The test
sets the wake path directly to model the outcome of the previous stage.
The runtime PM usage count stays at one in all four cases.

| Wake path | Active wake flag | Out of band | Provider calls during the pair |
| --- | --- | --- | --- |
| Yes | Yes | No | None |
| Missing | Yes | No | Off then on |
| Yes | Missing | No | Off then on |
| Yes | Yes | Yes | Off then on |

A runtime PM reference alone cannot guarantee retention. All nine domain
cases passed with one and four ARM64 virtual CPUs. The UFS and owner
suites passed again on this kernel. The tests exercise individual PM
callbacks with synthetic flags. They do not enter platform sleep or
verify when a physical wake interrupt reaches the application processor.

#### Replaying READY and system sleep

The handset still runs the passive probe. The manual
[LK status check](ram-window.md#observing-lk-power-without-taking-ownership) uses the provider table without
attaching a modem domain. Keep modem control disabled.
The [first start](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L574-L668)
and [system sleep](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_md.c#L315-L428)
have different power contracts.

The [board property](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-modem.dtsi#L8-L18)
`mediatek,modem-power-domain` lets the
[CCCI driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L939-L1000)
attach the consumer without taking a runtime PM reference. This leaves
the modem running under the bootloader (LK) until a deliberate start.
Generic `power-domains` can switch power during probe and cleanup.
Keep both properties absent on the passive Tinux build.

1. The first start requests the CCIF boot clock and prepares the modem
   transport while LK's modem still runs. After checking the boot ROM,
   the driver takes the domain reference, powers the modem down once,
   prepares shared memory and powers it back up. This is the hazardous
   transition. The [domain test](#runtime-pm-versus-modem-power) explains
   why a successful PM return cannot certify it.
2. Linux handles the first handshake (HS1), sends runtime data and waits
   for HS2 while the filesystem and board RPC helpers handle requests.
   At READY the normal path drops the **boot clock request** once and
   keeps the **modem power domain** held. Watch the actual
   [handshake deadline](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L505-L557).
   New FS or RPC activity extends it. The replay can reach READY after
   more than 60 simulated seconds. The [service loop](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/netroot/t2-modem.initd#L82-L108)
   starts counting after the synchronous start write returns.
3. During sleep the driver locks the state machine and arms wake
   interrupts. Resume restores normal operation without another modem
   boot. The [Serlk test](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/netroot/t2-s2idle-test#L5-L40)
   uses ModemManager's low-power radio state for `MODEM=off`. The retired
   RAM experiment switched domain power. Keep those measurements separate.

Run `python3 -IB tests/ccci_standby.py "$src"` with a clean pinned kernel
and a C compiler with ASan and UBSan. The [runner](../tests/ccci_standby.py)
checks six file digests, extracts domain attachment, the FSM, wake setup and
PM callbacks and compiles temporary executables. It leaves the kernel
tree unchanged. The [fixture](../tests/ccci_standby.c) models hardware,
TF-A, runtime PM, locks, interrupt delivery, time, packets, port
registration, transport and the DPMAIF hooks. It invokes the callbacks
in PM order. It never loads the driver or opens a device.

In the original run, the pinned code and the variant matched 42 expected
outcomes on the host and in an offline Debian ARM64 guest. The candidate
CCCI directory compiled for ARM64 with the board configuration. The VM
did not boot the candidate. Attachment, deferred probe and cleanup took
no PM reference in the fixture.

The upstream
[wake helper](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_ccif.c#L740-L770)
records successful enables, and the caller can continue with an empty
mask. A nonzero clock release reply also leaves the driver's request
flag clear. The reply's meaning on this handset is unknown.

The original offline variant combines the existing [first-start checks](../tests/ccci_candidate.py)
with a [sleep check](../tests/ccci_standby.h). It blocks active suspend
if the second boot ROM wait timed out, the boot or clock release reply
is uncertain, the domain reference is missing or the boot request is
held. It also checks the provider's active wake flag at attachment
and checks the in-band wake path at late suspend. Both CCIF lines and the watchdog must be distinct and armed.
Partial setup and exceptions observed during arming unwind before the
late suspend callback returns. A failed disarm leaves the affected bit
set and blocks a second attempt. The clean path handles two sleeps on
one modem boot. Passive and stopped paths arm no modem interrupts.

This experiment cannot verify real wake delivery, service readiness,
calibration, physical clock gating or the earlier shutdown outcome. It does not
cover all interrupt races, data-channel wake or recovery after an
uncertain disarm. Keep it out of boot images.

#### Release the clock before publishing READY

The [pinned HS2 path](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L543-L600)
sets READY and calls port registration while the caller still owns the
CCIF boot clock request. The caller then asks TF-A to release it.
The release helper logs the response and clears its flag even on a
nonzero reply. A reader racing the FSM lock can see a partial record.
The [installed reader](../tools/titan2_md_sleep.py) already rejects
`busy:` and a held request. Even a complete upstream report of a
released request cannot establish how the firmware answered.
[Port registration](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_port.c)
can skip a failed port and still succeed. Check actual ports separately.

The new [offline first-start variant](../tests/ccci_standby.py) keeps
Serlk's handshake order and changes when the data paths become available.

1. Initialize rings and clear software sequence numbers before arming
   IRQs. Keep ring I/O disabled through the two power transitions.
   Stop if a channel is already latched before takeover or before
   releasing the boot vector. After an acknowledged boot request, enter
   WAIT_HS1 and enable processing without clearing the latch again.
   The test injects a valid HS1 notification during the boot request.
2. Check the provider after the synchronous put, after closing the MD
   clock gates, after the new runtime PM get, before the boot vector,
   and after the CCIF clock reply. The [shared check](../tests/ccci_fields.h)
   compares provider power state and genpd state, then reads request,
   ACK, both isolation bits and the three bus protection groups twice.
   Reject a failed read, partial protection or mismatched state.
3. Keep the normal 30 s inactivity timeout during HS2. The replay adds
   a 90 s total budget from runtime data submission. This experimental
   limit admits the 62 s file exchange and stops a 100 s stream of helper
   traffic. It cannot interrupt a blocked synchronous call.
4. After HS2, request CCIF clock release once. A nonzero reply is
   ambiguous. Preserve the outstanding flag and do not retry. Require
   clean power and PM observations and no pending watchdog or exception
   before announcing READY or attempting port registration.
5. On failure from the first switch boundary onwards, stop IRQ delivery
   and HIF work, mark the attempt failed and retain its outstanding
   resources. Skip the ordinary reset and second power-off path.
   Reject subsequent start, stop, FSM writes and sleep preparation.
   Rejecting late suspend alone would still run resume callbacks.

The unmodified driver and candidate each matched 59 expected scenarios
on the host and in an isolated ARM64 Debian guest under ASan and UBSan.
This includes upstream behavior that would be unsafe to treat as a
successful takeover. Reproduce with the same standby runner above.
The [FSM fixture](../tests/ccci_standby.c) injects the provider verdict,
IRQ notifications, watchdog and firmware replies. The separate diskless
KUnit suites run the shared readback against simulated registers. The
CCCI and MT6878 provider objects compiled with warnings as errors on
ARM64. The CCCI object's reference and the provider's definition of
`tinux_md_verified` were checked in the objects. For this type check
use `ccci_standby.provider(root)` and `ccci_standby.sources(root, True)`
on pristine pinned inputs and write the results to a disposable build
copy. Both objects must be built in. No handset image was made.

The [joint fixture](#first-start-under-one-ufs-owner) below exercises the
two paths together.
Two matching snapshots cannot reserve the domain, exclude a late
interrupt or drain a concurrent sender. The lab has no active DPMAIF,
userspace clients or real firmware. Retaining locks after an uncertain
result only contains the fault in the fixture. It is not a recovery
strategy for a mounted root disk. Keep the board driver passive.

#### First start under one UFS owner

The [joint KUnit fixture](../tests/ccci_handoff.c) runs the guarded
first-start FSM, the pinned domain callbacks, Linux runtime PM and two
synthetic block queues in the same diskless kernel. Its hardware,
firmware, interrupts and handshake packets are mocks.
The FSM waits, PM reference changes, release of the UFS locks and queue
restart execute on the initiating test task. No calibration packet is
required to take the initial hold.

In the checked provider build, add the following translation unit.
Keep `ufs_join.h` and `ccci_wire.o` as above.

```sh
python3 -IB tests/ccci_standby.py --kunit "$src" > "$src/lib/kunit/ccci_start.c"
echo 'obj-y += ccci_start.o' >> "$src/lib/kunit/Makefile"
```

This generator alone inserts the release hook between the boot-vector
acknowledgement and enabling ring I/O. The same task holds storage
through OFF, ON and the ROM checks. During release it rereads the
provider after unlocking scaling, restarting queues, releasing the scan
mutex and dropping the PM reference. The diagnostic checks count the OFF
callback and verify its task as well as reading the simulated register
bank. In the initial eight-case trial port registration was mocked.
All eight paths rejected another start. The next trial also covers
the first writes into shared memory and omits port registration.

| Injected condition | Expected result |
| --- | --- |
| Partial EMI protection, lost isolation write, changing EMI read or failed EMI release at restart | No boot vector, queue restart or handshake. Only the diskless fixture can discard the hold |
| EMI protection returns during queue release, or storage PM put fails | Queues already restarted. No handshake or READY |
| Ambiguous CCIF release reply | Handshake completed once. No port registration or READY |
| Normal path | One OFF callback, one HS1 exchange, one clock release, one request to register ports and READY with the domain reference held |

In that initial run one and four virtual ARM64 CPUs each passed 99 checked provider
cases and 98 cases across the five companion suites. Three extra runs
of the checked and RPC suites passed on each configuration, with lockdep
and atomic sleep checks enabled. These runs did not measure power.

A late detection cannot recall I/O already dispatched by a real disk.
The [separate transport tests](#draining-ccci-after-a-fault) exercise
concurrent TX and late IRQs. Recovery after a partial transition is open. A held lock on a mounted root volume can
stall recovery itself. Keep the live driver passive.

#### Delaying shared queue writes

In the pinned [Serlk start path](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L640-L675),
[CCIF setup](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_ccif.c#L612-L682)
runs before the first power-off. Both calls into the
[ring layout](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_ring.c#L70-L110)
clear the entire region, including each 384-byte tail. Deferring the RX
worker alone still lets Linux overwrite the old queues. The
[optional DPMAIF data path](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_dpmaif.c#L1588-L1610)
is a separate interface. This observation establishes the order of
writes. It does not establish that the old modem was using those bytes
or explain a handset reset.

The [offline generator](../tests/ccci_queues.py) separates mapping,
shared writes, and the MMIO reset. Only the joint KUnit fixture supplies
a synthetic answer about the old peer. Without an independent contract
the object build refuses takeover before the first clock request.

1. Keep the clock and mapping functions. Validate all three lengths
   before formatting either queue. On a failed map, unmap without
   resetting CCIF. Exclude DPMAIF, omit WWAN publication and require
   the runtime-data handshake.
2. Keep UFS held. Check OFF, the consumer and domain states, protection
   fields, firmware clock request and the independent peer condition
   before the first write, between the two regions and on both sides
   of CCB setup. Stop on any failed check. A later failure cannot undo
   a previous write.
3. In simulation only, defer the CCIF reset until the second boot ROM
   wait completes with power back on. Require quiet status and both
   IRQs before releasing the boot vector. An interrupt that races the
   reset or a failed IRQ setup prevents release.

The experiment does not establish that MD-side SRAM is accessible at
that point, that the hardware permits the new reset order, or that a
peer can be kept quiescent during writes. IRQ silence, runtime PM and
a local worker flush cannot supply that guarantee. A later live design
needs an exclusion mechanism spanning the writes and evidence that
in-flight transfers have drained. A poll before and after a write can
miss an intervening access.

In the control, the pinned start routine wrote both synthetic regions
(738,304 and 123,904 bytes) before any OFF callback. The candidate
uses the same ring writer. The maps, CCB call, SRAM, IRQs and hardware
remain synthetic. Tests check the bytes just outside each region, the
first header, the final byte, and any region expected to be untouched.

| Fault | Result in the diskless test |
| --- | --- |
| No peer check or a DPMAIF instance | Stopped before requesting clocks |
| Short exception region or failed runtime map | Neither ring changed, no reset even on repeated cleanup |
| Peer busy after OFF | Both regions untouched |
| Lost peer condition after writing normal queues | Exception queues untouched, no restart |
| CCB error or loss after the CCB call | Both queue regions written, no restart |
| Pending work before reset, IRQ setup failure or a pending IRQ during setup | No vector release, storage held |
| Normal simulated handoff | READY without registering a WWAN port |

The twelve new cases bring the joint start coverage to 20. One and four
virtual ARM64 CPUs each passed 111 checked-provider cases and 110 cases
in the six other suites. Three additional runs of all 111 cases per CPU
configuration passed with lockdep and atomic sleep checks. In a separate
ARM64 object build, the FSM references the power verifier and both peer
checks. Both peer functions return false in the CCIF object. No boot
image or live modem test was produced.

#### Preparing CCB control headers before handoff

The [pinned CCB writer](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_ccb.c#L71-L164)
maps the control area after the first power-off. The
[upstream FSM](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L650-L675)
warns if setup fails and continues. Tinux's earlier replay stopped
on failure but both queues had already been written. The CCB call
was a stub in that replay.

The offline generator now reserves the control mapping before
the power transition. It still delays the first write until after
the simulated peer check. It reuses Serlk's table, direction writer,
initialization loop and write barrier. The control mapping covers only the 1,280 header bytes.
A repeated initialization is refused. Cleanup drops an unused map
once, even if CCIF stop runs twice.

The diskless fixture checks 20 pairs of 32-byte headers, including
the initially clear modem guard and indexes, page and buffer sizes
and the AP guard. It checks the remaining 2,816 bytes and both
outside sentinels. Synthetic missing, short, misaligned, unmappable
and already initialized control areas leave all windows unchanged.
Another case calls stop twice on an unused mapping. A stale initialization
flag injected just before the CCB write leaves the control area intact
but cannot undo the two preceding queue writes.

Before reserving the control mapping, check the cached data area
advertised by the [runtime exchange](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_rt.c#L510-L550).
A missing, unaligned, split or short allocation prevents the transition.
The fixture uses Serlk's data-size function. It sums the rounded
per-user sizes to 1,556,480 bytes. No logger data is mapped or read.

The passive layout check and the in-kernel test serve different purposes.
The handset reader checks the entire declared region for aliases. The
kernel test uses synthetic LK descriptors and I/O mappings. It cannot establish
exclusive access, safe SRAM timing or completion of modem DMA.
Both peer checks in the standalone object still return false.

The [downstream MT6878 domain](https://github.com/NothingOSS/android_kernel_device_modules_6.1_nothing_mt6878/blob/957dac185efe46cbf6336b0fff9516d84c8cd78f/drivers/soc/mediatek/mtk-scpsys-mt6878.c#L107-L122)
has three protection groups. Its [power-off sequence](https://github.com/NothingOSS/android_kernel_device_modules_6.1_nothing_mt6878/blob/957dac185efe46cbf6336b0fff9516d84c8cd78f/drivers/soc/mediatek/mtk-scpsys.c#L982-L1020)
does not document completion of every outstanding write to these windows.
Serlk's [DPMAIF stop](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_dpmaif.c#L1297-L1339)
depends on the data path having started. Keep the LK case separate.

With these ten extra cases, the checked-provider suite passed 121 cases
on each of one and four virtual ARM64 CPUs. The six companion suites
passed another 110 cases on each configuration. Lockdep and atomic
sleep checks were enabled. The separate ARM64 object build confirmed references from
CCIF to the mapper and from the FSM to the writer using the installed
kernel configuration. No boot image was installed.

#### A peer write between two checks

The [diskless FSM fixture](../tests/ccci_handoff.c) injects a completed
32-bit store just after each ring clear and after the CCB header writes.
The targets are the first RX write index in each region and the first
control guard. No writer is active at a sampling point. The peer is a
deterministic model, with no real DMA, clock or power controls.

| Case | Injected behavior | Observed result |
| --- | --- | --- |
| Sample only | The synthetic provider gives the old instantaneous answer | All three words changed. The simulated handshake still reached READY |
| Exclusive | The provider keeps the old writer excluded | All three attempts were blocked. Both indexes and the guard were clean at READY |
| Outstanding | An earlier transaction remains in flight at claim time | No shared queue or CCB control writes. No restart |
| Revoked | The third store completes and restores the previous value before the next sample | A latched loss stops startup before the next power-on, even though all checked bytes match |

The [offline candidate](../tests/ccci_queues.py) requires an exclusion
claim after the OFF checks and before the first clear. It rechecks the
claim between regions. After the write barrier it requires confirmation
that exclusion held continuously and the old writer stays excluded.
There is no unlock or retry on an ambiguous result. This is a contract
for a future hardware implementation. A Linux mutex, CPU memory barrier
or repeated inspection of shared words cannot provide that contract.

Serlk's [DPMAIF pre-stop](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_dpmaif.c#L1297-L1313)
only checks a data interface already started by Linux. Its
[idle polling](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_dpmaif.c#L1105-L1121)
logs timeouts without returning a failure to the caller. Even a
successful poll of those two queues would leave the first handoff
from LK unverified. Keep the old writer excluded through the last
CCB header write and the memory barrier.

The standalone ARM64 build still refuses the capability check before
the first clock request. Both that check and the guard return false.
One and four virtual CPUs each passed 125 checked-provider tests
and 110 companion cases. This establishes the distinction in the
simulation only. No measured phone fault is attributed to a late store.

#### Draining CCCI after a fault

The [pinned sender](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_hif.c#L151-L200)
checks admission before taking the queue lock, then drops that lock
before ringing the doorbell. The [exception path](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_ee.c#L229-L253)
can replace the ring under the queue locks. The
[transport replay](../tests/ccci_transport.py) pauses the sender before
lock acquisition and runs local shutdown to completion. In this injected
ordering the original sender still publishes a frame and notifies the peer.
The candidate returns `-ENODEV` with both write index and doorbell untouched.

- Check admission and ring length inside the queue lock and hold it
  through CCIF notification. Only nest the CCIF lock inside a TX lock.
  A busy doorbell after publication still consumes the packet once.
- Serialize READY publication and the decision to queue exception work
  with the CCIF lock. A fault before publication prevents READY. A fault
  after publication closes the interface and schedules one terminal
  worker, including when the startup task still holds the FSM mutex.
- Stop IRQ producers, then fence external kicks and resume under the
  CCIF lock. Drop it before joining TX locks individually. Cancel delayed
  polling before RX and wait for both outside spinlocks. A cdev read can
  also enqueue RX, so releasing the IRQs alone cannot satisfy the
  [workqueue cancellation contract](https://docs.kernel.org/core-api/workqueue.html#c.cancel_work_sync).
- Keep the power reference after a READY fault. No second OFF, shared
  memory reset, automatic retry or successful stop is reported.
  Normal modem stop remains unsupported in this one-shot test.

Reproduce in the diskless kernel above with lockdep enabled. The
[fixture](../tests/ccci_transport.c) uses the pinned frame writer, CCIF
notify and interrupt handlers, the modified Linux driver functions and
real kernel locks and workqueues. MMIO, IRQ delivery and masking, port
lifetime, RX payload processing and power management endpoints are
synthetic. The negative control deliberately accepts the late packet.

```sh
python3 -IB tests/ccci_transport.py "$src" > "$src/lib/kunit/ccci_transport.c"
echo 'obj-y += ccci_transport.o' >> "$src/lib/kunit/Makefile"
```

Run the KUnit filter `tinux-ccci-transport`. For a separate object-only
check on a fresh disposable tree, use `ccci_transport.kernel_sources(root)`
in place of `ccci_standby.sources(root, True)` with the same provider.
The generator verifies the exception reporter in addition to the six
startup source files. Neither build is a phone image.

The suspend check runs before arming, after arming and at entry to
`suspend_noirq`. If the fault worker closes transport, the remaining PM
callbacks cannot count the modem as passive. The noirq rejection path
leaves disarming to `resume_early`. A failed disarm followed by a terminal
fault masks all registered lines synchronously and retains their IRQ
descriptors. That case has no in-place restart.

Both host and ARM64 sanitizer runs matched **63** scenarios per variant.
On one and four virtual CPUs the nine transport cases passed with 197
companion cases per configuration. The transport, RPC and checked-domain
suites passed three more times on each configuration. These injections
test specific schedules. Real IRQ delivery, physical wake routing,
device removal, peer DMA and recovery after uncertain power transitions
remain unverified. Do not infer permission to release a storage hold
from a local transport drain. Keep the handset on the passive probe.

#### Closing exception work at driver exit

The pinned [platform driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_md.c#L447-L459)
suppresses manual bind and unbind. Its [domain attachment](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L1016-L1064)
also pins a modular driver. The passive preflight now refuses either
manual control in sysfs, even if it is write-only. Both bound and
unbound layouts were tested with synthetic directories only.

The [remove callback](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_md.c#L305-L311)
calls [FSM exit](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L1104-L1109)
before managed resource cleanup. The offline control uses that original
exit with the test transport. A fault delivered immediately after exit
still ran one exception worker. The fixture kept the object alive during
the injection. This tests the ordering if exit is reached, without
claiming that a user can remove the installed driver.

In the offline candidate, exit takes the FSM mutex and then the CCIF
lock, closes startup and transport admission and drops both locks.
The fault path takes its wake reference and queues the worker within
the same CCIF critical section. Exit can then
[flush accepted work](https://docs.kernel.org/core-api/workqueue.html#c.flush_work)
without waiting while holding the worker's mutex. The two directions
of the test cover a late fault with no new work or TX and an earlier
fault with exactly one completion and one balanced wake reference.

The transport suite now passes 12 cases plus 197 companion cases on
each of one and four virtual ARM64 CPUs. The candidate driver and power
provider compiled as AArch64 objects with warnings treated as errors.
These tests do not run platform removal, model peer DMA completion or
authorize releasing the UFS hold. [Managed resources](https://docs.kernel.org/driver-api/driver-model/devres.html)
can still be freed on detach. Prove peer quiescence and a safe teardown
path independently before exposing these operations on hardware.

#### Checking the helpers before modem startup

Serlk starts the two services before the handshake. In the pinned
[RPC loop](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/ccci-rpcd/src/main.c#L190-L222)
the process can keep serving even when every DRDI initialization
will fail. The [Tinux build adapter](../tools/titan2_modem_helpers.py)
uses the same foreground loops with an explicit Debian
[service notification](https://manpages.debian.org/trixie/libsystemd-dev/sd_notify.3.en.html).
Generate each replacement `main.c` in a disposable copy of the pinned
archive as in [radio replay](../tests/radio_replay.sh). Never redirect
the generator over its own input.

- The file daemon verifies that both NVDATA drives opened, then uses
  Serlk's confined file operations to check the read-only reference and
  the merged view. A missing, hidden or wrong-sized reference prevents
  readiness. This is a structural check of a known release. It cannot
  certify the contents of a backup or repair an overlay.
- The RPC daemon requires the modem container, a bounded `md1drdi`
  section and a successful 65,536-byte mapping on its open port.
  Raw input and different window sizes are rejected for the service.
  The image must remain an immutable private copy for later COPY calls.
- Each main process sends `READY=1` only after opening its own port.
  An absent or failed notification stops that instance. Replay mode
  never sends readiness. For a future supervised start use
  [Type=notify and NotifyAccess=main](https://manpages.debian.org/trixie/systemd/systemd.service.5.en.html)
  with a bounded start interval and no automatic restart. Require
  both live services. A notification does not establish that a process
  will stay alive or a real modem will reach HS2.

The [offline test](../tests/modem_ready.py) verifies the sending PIDs,
makes the actual daemons answer GetDrive and DRDI INIT/COPY on two
pseudo-terminals, and compares the entire synthetic window. Only the
positive mapping fixture substitutes a file for the driver's memory.
The other RPC binary exercises the real failed mapping on a PTY. All
ten refusal cases exited without a notification. This ran as an
unprivileged user in an isolated ARM64 guest with a datagram receiver.
No service was installed and no modem was started.

#### Diskless Serlk modem replay

The standalone lab uses Serlk's [Titan 2 modem board include](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-modem.dtsi), [CCCI first start](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L617-L694) and [userspace service order](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/netroot/t2-modem.initd#L67-L106). It stops short of requesting cellular service. The installed menu, installed device tree and rescue entry receive no changes. No live modem command is available in this package.

The [tree builder](../tools/titan2_modem_tree.py) resolves the SPM and pin controller against the exact Tinux probe DTB. Only the private MD domain, the two lists describing ten GPIOs, the ADC pair and two SIM interrupt descriptors are added. The source's ADC value comes from Serlk's measurements. It has not been measured on this unit. The lab disables the UFS node and verifies the entire decoded tree by reversing the changes. Do not pass this DTB to QEMU. The guest uses the virtual platform's own tree.

The [service supervisor](../tools/titan2_ready.py) checks the foreground PID, UID and GID for each notification. The paired fixture runs these steps in one process lifetime.

1. Open two separate PTYs. Start both actual helpers on synthetic files. Verify both port owners and require a fresh LK-owned state before admitting one synchronous first start.
2. Run the pinned C first-start code with simulated MMIO, firmware, queues and interrupts. Stop at the HS2 wait. Require an FS drive lookup and open/read/close of a test record plus RPC DRDI INIT/COPY. Compare the response bytes and the entire 64 KiB mapped window. Only the test RPC executable substitutes a file for the mapping.
3. After the simulated HS2 check the clock release, handshake fields, helper liveness and ports. Run the C suspend and resume callbacks once. Match the modem interval to the expected low-power sequence, verify the effective MD votes against the register masks and keep elapsed time, off ticks and the firmware latch separate. The zero off counters in the fixture are deliberate.
4. Refuse a second attempt after a ROM failure, lost HS1 or HS2, rejected clock release, failed wake IRQ arm or disarm, or an exited service. The checks cover transitions between samples. A process can still exit during a synchronous kernel operation.

The upstream replay and the checked replay (one success and seven faults) passed on each of one and four virtual CPUs. Two separate initramfs builds were byte-identical and passed both boots. Removing the synthetic calibration reference from a third copy made the VM reject the trial before the first start. The C fixture supplies its own hardware responses. It does not run the standalone checked driver's peer exclusion code. The latter still refuses a real start. There is no measured modem READY, radio status or deep residency on the handset from this exercise.

##### Reproducing the offline build

Use an isolated Debian 13 ARM64 builder with loopback only, the kernel toolchain including LLVM 21, GCC, GNU Make, libsystemd and Python 3.13. Use an unprivileged account with a fresh tmpfs workspace. Supply the pinned, uncompressed, root-level Serlk source tar used for the Tinux kernel build, the existing probe kernel configuration, a clean extracted kernel tree and the pinned tools tarball. The builder checks the hashes. Set TMPDIR to a private directory on tmpfs. Keep the private calibration backup and handset disconnected.

```sh
JOBS=4 sh tools/build_modem_ram.sh "$src_tar" "$probe_config" "$work/kernel"
python3 -IB tests/ready_ram.py "$src" "$tools_tar" "$work/ram.cpio.gz"
sh tests/radio_replay.sh --paired "$src" --modem-only "$tools_tar"
```

Run the script from the checkout with the four adjacent board fixes
(`titan2_tphy.py`, `titan2_boot_probes.py`, `titan2_otg.py` and `titan2_mbox.py`)
and the lab-only clock observer and multimedia domain policy
(`titan2_md_clock.py`, `titan2_md_names.py` and `titan2_md_ven0.py`).
The lab keeps Serlk's CCCI driver and PLL entry guard intact. It omits UFS, virtio block and virtio network drivers and the installed image's bundled firmware. The initramfs contains synthetic data generated by the pinned tool fixtures and runs only under the ARM64 virtual machine. The separate sanitizer replay compiles its own instruments. Keep local binaries and third-party sources outside Git. Use a dedicated clean builder, since the package copies the system Python 3.13 standard library and the dynamically linked dependencies from that guest.

On an Apple Silicon host, use the exported kernel and synthetic initramfs with the [offline runner](../tests/ready_boot.py). It uses one and four virtual CPUs in turn. Supply a fresh output directory for each invocation.

```sh
python3 -B tools/titan2_modem_tree.py "$probe_dtb" "$src" "$work/lab.dtb"
python3 -IB tests/ready_boot.py "$image_gz" "$initrd" "$work/boot-proof"
```

The [guest init](../tests/ready_init.py) checks the virtual machine identity, running kernel configuration, block devices, swap, network and absence of CCCI device nodes. It drops privileges before the replay. The VM has no attached drives, so this test cannot read GPT or establish physical UFS state. A separate, authorized local validation used the same handset's calibration data with a matching firmware container in a private offline VM. It passed. No handset data is part of the synthetic package.

For a hardware trial, Linux omitting UFS still leaves the bootloader's prior controller and modem state unknown. Serlk's normal first start initializes shared rings before cycling the existing modem. The checked Tinux driver still needs continuous exclusion and a recovery path. A successful replay cannot establish either property. Keep live calibration provisioning, device power control and any SIM or RF activity out of the offline workflow.

#### Separating modem boot from registration

Retain Debian Stable, systemd and NetworkManager. The [Serlk init
script](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/netroot/t2-modem.initd#L67-L124)
starts the filesystem and RPC helpers in the background before requesting
a modem boot. Process creation alone cannot confirm port readiness.
Keep the diagnostic endpoint separate from enabling service.

1. Require a verified UFS calibration hold and release path with timeout
   handling before any live start. Keep the RAM guard diagnostic-only.
   It cannot exclude a child resume or service asynchronous calibration.
2. Validate the same-handset NVRAM copy and writable overlay. Verify
   actual FS and RPC readiness, including the required calibration data.
   Unit ordering alone cannot verify either endpoint. Prevent automatic
   restart and modem probing while acquiring the ports.
3. In a separately approved boot-only exercise, stop at READY. Do not
   send EFUN. The [power sequence](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L430-L480)
   can clear platform flight mode before userspace sends a radio command.
   Treat SIM access and RF activity as possible even without EFUN.
4. Check that the [boot-time clock request](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L685-L694)
   was released. Use the [paired monitor](power.md#cellular-standby-on-debian)
   to measure an authorized sleep. ModemManager will be the sole AT and
   MIPC owner for subsequent registration. Leave the original Android
   partitions unmounted and the two-entry recovery path intact.

#### ARM64 plugin baseline

A fresh Debian 13 ARM64 guest built the matching daemon and plugin
without network access to the guest during compilation. No modem,
SIM, phone storage or private files were attached. Use a disposable
VM and prepare dependencies from signed Stable indexes before
disconnecting its network adapter.

- The build used `build-essential meson ninja-build pkgconf git gettext
  libdbus-1-dev libglib2.0-dev libgudev-1.0-dev libpolkit-gobject-1-dev
  polkitd libsystemd-dev systemd-dev python3 python3-dbus python3-gi
  dbus xsltproc dbus-daemon python3-dbusmock libglib2.0-dev-bin libxml2-utils`.
- Download the pinned
  [ModemManager archive](https://codeload.github.com/linux-mobile-broadband/ModemManager/tar.gz/fcc9d19f5ed63eb6ca63e0f9af6d36d755c59a27)
  and [Titan 2 tools archive](https://codeload.github.com/Serlk/titan2-tools/tar.gz/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2)
  on the host. Keep them outside the repository. The test checks the
  hashes of these specific archive encodings.
- From a new writable directory in the offline guest run
  `sh /path/to/modem_arm64.sh /path/to/ModemManager.tgz /path/to/titan2-tools.tgz`
  as a regular user. [The test](../tests/modem_arm64.sh) applies the
  upstream patch, disables dependency downloads and builds the daemon
  and plugin together with strict polkit. It never installs them.

The unmodified plugin test data produced two inconsistent expectations.
The diagnostic dump assertion still expected an old network code. The
encoded APN differed from the anonymized string in both parser and
builder tests. The recipe aligns those examples in the test file only.
The fake modem case took about 37 seconds and exceeded the initial
30-second timeout. We allowed five times the per-test limit.

With these changes all ten selected suites passed, including 68 GLib
cases across eight plugin binaries plus 22 cases in two udev binaries.
This covers synthetic MIPC messages, fake modems, dual SIM handling,
SMS, bearer state and rules. No cellular traffic was sent.

QMI, QRTR and MBIM were disabled for this isolated exercise.
The plugin needs private APIs including port groups missing from
[the Stable branch](https://github.com/linux-mobile-broadband/ModemManager/blob/1.24.0/src/mm-base-modem.h).
Do not install this binary into Debian's stock daemon. Next compare a
separately packaged, version-matched build with a source backport.
Keep the other modem backends, NetworkManager and the desktop on
Stable until upgrade and removal tests pass.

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

## Modem power experiment

The [original](ram-window.md#handset-control-result) and
[revised](ram-window.md#handset-guard-after-apu-initialization) RAM guards passed. The
[third guard](ram-window.md#handset-lk-status-comparison) also read the
masked power and protection fields twice on each side of suspend. The
[shutdown trial](ram-window.md#handset-shutdown-attempt) has no confirmed
outcome and remains excluded from board builds. The restored CCCI
profile remains passive. Neither test enables RPC, CCIF transport,
SIM access, a data channel or network registration. The RAM window is
synchronous and cannot be held across a pair of calibration RPCs.

#### Attended diskless modem handoff

The [temporary menu](../tools/titan2_md_menu.py) fits the 64 MiB partition by replacing the Debian entry for one trial. The USB Rescue kernel, device tree, initramfs and entry are copied from an independently verified installed image. Neither entry starts on a timer. The installed root stays encrypted. Returning to Debian requires restoring the verified two-entry image in Fastboot. Keep both copies and the host available throughout the experiment.

The [standalone PID 1](../tools/titan2_md_pid1.py) is separate from the synthetic replay. It runs a separate build of the pinned Serlk tree with the board fixes above and no UFS host driver. Its DT also disables the UFS controller. This removes Linux root I/O from the experiment. It cannot establish that LK, the modem or another processor has stopped accessing shared hardware. In particular, this upstream kernel lacks Tinux's peer exclusion test and the factory UFS calibration guard. There is no lab GPT readback. A successful restore of the boot image cannot repair a damaged data partition.

The [offline builder](../tools/titan2_md_initrd.py) takes the two service executables with the readiness changes, their shared libraries, Debian arm64 Python 3.13, its imported standard modules and the four sibling Python modules used by PID 1. Put the interpreter at its Debian path, the two service executables at `/bin/fsd` and `/bin/rpcd`, modules under `/libexec` and the Python entry at `/libexec/tinux-md.py`. Put the static [entropy launcher](../tools/titan2_md_init.c) at `/init`. Use newc archives. Exclude the PTY shim, test window, mock services, calibration contents, firmware and signing keys from the boot image.

In a clean offline ARM64 Debian guest, compile the helpers from the verified tools archive using the generated readiness changes and the system libsystemd. Invoke `runtime` under an ordinary account from the unpacked tools root in tmpfs, with Python's isolated, no-bytecode and no-site flags. It checks the complete runtime digest. Invoke `assemble` separately with this runtime, the launcher bytes, the lowercase hexadecimal ASCII reference digest and a fresh private 16-byte nonce encoded as 32 hexadecimal characters. The result contains the two concatenated compressed newc members. A second isolated build reproduced the runtime and the assembled lab initramfs matched the locally signed candidate. A normal virtual boot of the board initramfs rejected the virtual machine at the platform check. The synthetic one- and four-CPU harness used a separate init, pseudo terminals and a simulated RPC map. The production RPC helper rejected a pseudo terminal lacking a shared region. Those results establish no physical power transition.

The [transfer format](../tools/titan2_md_bundle.py) carries just the matching firmware container and the original phone's two modem trees. Reconstruct the trees from a read-only, hash-checked backup in a disconnected VM with swap off. Keep the working copy, service journal and modified overlay in memory. The per-image nonce and reference digest stay local. They allow a directly attached Mac to match the new port to the selected image and the receiver to reject mismatched inputs. The USB transfer is plaintext and requires a trusted physical connection. The host must independently check device identity in Fastboot, physical port ownership and the fresh nonce before sending anything private. Host authorizations never belong in the public tree.

After the board, APU, RTC, battery and policy checks, two unprivileged processes must signal readiness with matching kernel credentials. Only RPC may hold a wake lock. PID 1 checks both queues before issuing one synchronous start. The firmware can access SIM or radio hardware even though the lab leaves WWAN ports and packet data disabled and issues no AT commands. A rejected start never causes another attempt. Only a valid READY state with a released CCIF clock and live helpers permits one timed suspend.

Report the wake, MD sleep indication, two resource samples, clock and Vcore off ticks and deepest latch separately. A returned suspend can have zero deep residency. A silent screen does not distinguish sleep, reset and shutdown. Record the bounded on-screen summary and account for the original boot partition after restoration. No automatic retries or production enablement follow this test.

##### First attended boot and recovery

The first physical diskless boot stopped about 2.1 seconds into kernel
startup. The screen showed missing Panthor firmware, a missing FS199x
speaker model, USB PHY and mailbox probe errors, then an instruction
permission fault in a kernel worker. The sender never reached its
transfer intent. The host stopped it without sending the modem image
or calibration data. There was no observed userspace start, READY
or suspend. This run says nothing about modem sleep or deep residency.

Fastboot restored the previously verified Debian and USB Rescue image.
After the fresh boot, the entire read-only boot partition matched the
backup. The original kernel, encrypted root, Btrfs, swap, desktop and
passive CCCI checks passed, with no failed services or kernel errors.
No matching call trace was found in pstore or the recovery archive.
Do not rerun the failed image.

The [pinned Panthor probe](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/gpu/drm/panthor/panthor_device.c#L232-L284)
initializes devfreq before loading firmware. Its
[cooling registration](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/gpu/drm/panthor/panthor_devfreq.c#L279-L294)
matches an [upstream report about cleanup after probe failure](https://lore-kernel.gnuweeb.org/dri-devel/20261220123050.75359-1-jperlow%40gmail.com/).
This is one possible cause. The screen alone cannot identify the
failing callback. Keep the installed GPU, sound and thermal setup intact.

The second lab kernel excludes Panthor and ALSA at build time.
It still includes the native display controller, panel, framebuffer
console, thermal framework, RTC, USB serial gadget and modem. The initial three
shared Tinux fixes cover the USB PHY, early probes and USB role handover.
The Serlk CCCI and power-domain sources are unchanged. The lab command
line requests `oops=panic panic=0` to stop on an oops without a timed
kernel reboot. PID 1 checks that policy and the
[TAINT_DIE flag](https://docs.kernel.org/admin-guide/tainted-kernels.html)
before exposing the transfer endpoint and again before modem start.
This cannot prevent a hardware reset. If the machine stops, keep the
workqueue and function names if visible, stop the sender and recover
through Fastboot. Do not wait for an unplug prompt after an oops.

The second kernel passed the diskless replay and separate synthetic
USB and service harness on one and four ARM64 virtual CPUs. The board
initramfs refused the virtual platform before USB. Neither harness
runs the phone's physical drivers.

The second physical attempt ended in a reported restart before the host
sent any firmware or calibration data. The last reported message concerned
the optional MCUPM mailbox 0 init register. The
[MT6878 driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-mcupm.c#L374-L398)
documents its absence. A prior [successful boot](power.md#interpreting-the-sleep-counters)
showed the same message. It does not explain the reset on its own.
The restored Debian image passed full partition readback and fresh
boot checks. Do not reuse either failed image.

##### Reusing the USB lab

The third diskless build applied the installed kernel's optional
[MCUPM register check](../tools/titan2_mbox.py). Its modem, power
domain and suspend drivers are unchanged. The image has two manual
choices, USB Rescue and RAM MD ready. Keep the last verified Debian
image and an independent copy on the Mac until the batch is closed.

The [USB check protocol](../tools/titan2_md_link.py) runs after the
platform, storage isolation and kernel checks. PID 1 waits up to ten
seconds for device role and publishes ACM before waiting for the APU.
It mirrors fixed stage names to the kernel log when available.
Failure before enumeration cannot be diagnosed from the USB exchange.
A missing handshake does not establish a reset cause.

Use a trusted direct cable. The local operator tool must separately
verify the handset, physical port, slot, signed contents and fresh
callout. Give `host` the exclusive raw descriptor, the local image token
and a callback for stage names. The correlation token identifies the
build on this link. It provides no transport encryption.

- The default operation checks APU readiness, module policy, RTC and
  sleep state, bootloader ownership of the modem and kernel health.
  Request one to three passes in the same boot. Each stage starts with
  its name. Only an explicit OK advances the host. A refusal, unknown
  command or disconnect cannot select the active path.
- After a successful check the default host requests a return to
  Fastboot. After a final acknowledgement PID 1 unbinds the gadget and
  uses Linux [RESTART2](https://man7.org/linux/man-pages/man2/reboot.2.html)
  with the bootloader mode. Verify the actual Fastboot device again.
  The acknowledgement alone does not establish a reboot.
- A separately approved active run needs the explicit shipment branch,
  the existing image-bound transfer, digest verification and final arm
  message. A check never sends the modem image or calibration files.
  The modem may start only once. Unplugging still requires the operator.
- Rebooting the same lab from Fastboot needs no flash. To change the
  kernel, DTB or bundled programs, verify a new signed lab image before
  changing only `boot_a`. Recheck the fallback pair before every write.
  Never promote a candidate just because it booted. On unexpected reset
  stop the sender and identify the current state before proceeding.
  Restore the stable pair's boot image at batch end and read it back.

The new link passed socket tests and a two-pass pseudo-terminal exchange
for each branch on one and four virtual ARM64 CPUs. The board initramfs
rejected QEMU at the hardware check. The [later handset trial](#first-two-pass-return-on-the-handset)
confirmed the physical return to Fastboot.


##### Isolating the combo chip

The operator saw a black screen and restart twice on the third image.
The host saw no RAM handshake, sent no modem payload and verified a
manual return to Fastboot. The last kernel stage is unknown. These
observations neither identify the reset source nor test suspend.

Inspection found a separate conflict with the loopback-only check. The
lab inherited enabled Wi-Fi, Bluetooth and CONNSYS nodes from Debian
without its delayed binding patches. The pinned
[Wi-Fi driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wireless/mediatek/mt76/mt7921/soc.c#L1958-L2042)
can power the chip without the optional calibration file.
[Bluetooth](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/bluetooth/btmtkbgf.c#L1552-L1638)
can register an HCI device before PID 1. No observation confirms that
either probe completed on the failed boots.

The [lab builder](../tools/titan2_modem_tree.py) now disables those
three nodes alongside UFS. Reversing the edits must recover the full
decoded reference tree. The kernel, modem wiring, memory reservations
and USB Rescue are unchanged. PID 1 checks all four statuses after the
loader fixups and rejects registered Wi-Fi PHYs or Bluetooth devices
even before an interface appears. Only the RAM entry uses loglevel 7.
Look for the kernel's init launch message, then the PID 1, platform and
USB markers. Record only the last stage or driver name. Kernel output
can contain identifying information.

In an offline ARM64 boot, the exact lab initramfs reached PID 1 and
refused the virtual platform before USB. The separate synthetic harness
passed two USB rounds, both exit branches and the service checks with
one and four virtual CPUs. These guests cannot exercise phone hardware.

##### Starting PID 1 before the kernel RNG is ready

The isolated build reached the kernel's init launch message at 2.38 s
on the handset. CPython failed in `_Py_HashRandomization_Init`. PID 1
exited with status 1 and Linux panicked. The host never received the
USB handshake. No modem payload was sent. The same handset was verified
in Fastboot after the restart. This identifies the failure on this
build. It cannot identify the earlier kernel worker fault.

CPython's [early startup](https://peps.python.org/pep-0524/) can fall
back to a device node when the kernel RNG is still starting. This
initramfs has a console but no urandom node before Python mounts
devtmpfs. The static launcher requests one byte with blocking
[getrandom](https://man7.org/linux/man-pages/man2/getrandom.2.html)
and discards it. It uses a 60 s alarm. On success it replaces itself
with the isolated interpreter as PID 1. Failure stops before USB, with
a short error label and a power-off delay. No seed is supplied to
Python. The kernel, DTB and rescue entry are unchanged.

Build twice in the offline Debian 13 ARM64 guest with GCC 14.2.0-19
and compare the stripped binaries. The assembler checks the result
against a pinned digest. With the new lab initramfs use the separate
cold-start test on the Apple Silicon host.

```sh
gcc -std=c11 -Os -Wall -Wextra -Werror -static -s -Wl,--build-id=none \
    -o init tools/titan2_md_init.c
python3 -IB tests/ready_boot.py --lab-init "$image_gz" "$lab_initrd" "$work/cold"
```

The original QEMU run showed RNG initialization at time zero. With
`dtb-randomness=off` and the old initramfs, the same ARM64 kernel
reproduced the fatal Python message and exit code 0x00000100. With the
launcher, one and four virtual CPUs reached RANDOM_WAIT, kernel RNG
initialization, RANDOM_READY, Python and the expected non-phone rejection
in order. A guest with an early seed does not qualify for this check.

##### First two-pass return on the handset

The same diskless kernel and isolated tree booted with the static
launcher. The Mac verified the USB device on its original physical
port and observed **two complete passes in the same boot**. Both
reported APU, POLICY, RTC, MODEM and HEALTH in order. The elapsed time
from the first APU stage to the two-pass acknowledgement was about
22 seconds. The host verified the handset again in stock Fastboot
about 12 seconds later, including the original port, slot A and all
14 expected variables. This was the first confirmed automatic return.

The host used the check-only branch. It sent no firmware or calibration
data and requested no modem start or suspend. MODEM confirms that the
loader still owned the modem at that point. The next attempt reused the
installed lab through a normal Fastboot reboot.

##### First READY on the handset

After the automatic Fastboot return the operator approved one active
trial. The Mac rebooted the **same** lab without flashing it again.
All five USB checks passed. The handset acknowledged the image-bound
transfer and the Mac sent the one-shot arm message. The operator then
unplugged the cable for a battery-only run.

| Phase | Observed on the handset |
| --- | --- |
| CCCI | The driver reported HS2 about 632 ms after the runtime data, released its CCIF clock request and reached READY. |
| Entry | Five seconds later the modem was awake at the suspend check. The low-power manager refused entry because a required PLL stayed enabled. |
| Return | The driver reported no wake-up record, resumed with the modem ready and returned `TINUX_REJECT SLEEP_20s` with errno 16 (`EBUSY`). |

This establishes a real bootloader-to-Linux handoff in the RAM lab.
The request for a 20-second sleep ended at the entry guard. There is
**no valid interval** for MD sleep, 26 MHz off time, Vcore off time
or the deepest latch. Do not record zeros or a successful RTC wake.
The image did not request registration, data or calls. No SIM or RF
inactivity can be inferred from that fact.

Fastboot restored the stable Debian and USB Rescue image. The fresh
kernel matched its original build, the entire 64 MiB read-only
`boot_a` matched the recovery copy and the passive CCCI profile was
back. SSH, GNOME, LUKS, Btrfs, swap and RTC checks passed. There were
no failed units or kernel errors. The installed system remains passive.

##### Reading a refused suspend

In the [pinned low-power manager](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L2331-L2414)
the off list contains UNIVPLL and MMPLL. The refusal is separate from
the modem's CCIF handshake. The wider photo of this same run shows
`off mmpll`, a change in PLL_EN from `0x3e8` to `0x3e0` and a wrapped
`5 enabled)`. The first two identify UNIVPLL as the remaining clock.
The suffix and console width suggest `univpll_d5`. The complete child
name was cropped. The downstream consumer is still unknown.
Keep the two-name list, abort enabled and force disabled together.
[Serlk documents the watchdog risk](https://github.com/Serlk/titan2-linux/commit/15a27e9b)
if the system advances with either PLL running.

For a separately authorized diagnostic build, pass
`return_result=True` to `assemble`. The default omits the endpoint
and diagnostic module. When enabled, PID 1 opens a nonblocking read-only
kernel message cursor at the end of the ring immediately before the one
freeze request. Only an EBUSY causes it to read up to 512 new records.
The [result filter](../tools/titan2_md_result.py) requires the clock
detail, refusal and aborted-entry markers in order. Missing, stale,
ambiguous or incomplete evidence leaves the original failure intact.
It emits a short `TINUX_PLL` line for the screen and the USB result.

| Value for each PLL | Interpretation |
| --- | --- |
| `off` | Driver read back that PLL as off. |
| A known clock name or `other_child` | Linux found an enabled descendant. [The first enabled clock](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/clk/clk.c#L1858-L1871) can be a divider. Trace its enabled children before attributing it to hardware. |
| `other_vote` or `vote_remains` | The driver detected a hardware vote after a direct switch or after dropping the AP vote. Neither identifies the voter. |
| `driver_error` | The clock operation itself failed. |

As in [Serlk's test](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/netroot/t2-s2idle-test#L118-L166),
disconnect the gadget before sleep. In this lab the cable must also
come out. After the battery check and a terminal result, the operator
may reconnect at `Reconnect USB for result` during the existing 60 s
shutdown countdown. Use the same trusted port. The product name is
`Tinux MD Result`. Verify a fresh, unique ACM callout belonging to that
device and open it exclusively in raw mode. Give `collect` its descriptor
and the current image token. This is plaintext build correlation, with
no transport security. Both ends validate the same limited fields.
The result connection accepts a single read and acknowledgement. It
cannot accept another shipment, a command shell or a retry. No raw
logs, register contents, identifiers or calibration files are sent.
If the cable stays out or the read fails, the on-screen result and
original shutdown deadline remain. Follow the same Fastboot recovery
procedure at batch end.

##### Tracing an enabled divider

The first [diskless observer](../tools/titan2_md_clock.py) instrumented
only the existing refusal branch of `clk_sleep_hw_off()`. When the first
reported child of UNIVPLL was `univpll_d5`, it walked the enabled
descendants of that divider under the existing clock locks. It reads
software counts and links without querying hardware or calling clock
providers. The diagnostic is printed after both locks are released.
The return value, clock operations and abort policy are unchanged.

`TINUX_D5_V1 <active> <direct> <cut>` uses two hexadecimal masks and
a decimal flag. Use `titan2_md_result.d5_names(line)` to decode the
[fixed labels](../tools/titan2_md_names.py). An enabled child adds
[one parent reference](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/clk/clk.c#L1252-L1273)
when its enable count changes from zero. A direct bit marks an excess
over the number of enabled children. Framework holds count too. A bit
cannot identify a particular device or process. The last bit groups
unknown names. Treat the masks as partial when the walk exceeds eight
levels or 96 child links, or finds inconsistent counts (`cut=1`).

The optional reader accepts a single matching snapshot before the
ordered PLL refusal. Missing, malformed or ambiguous snapshots leave
the shorter PLL report intact. USB and xHCI can select `univpll_d5_d4`,
a separate child of UNIVPLL in the [pinned clock tree](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/clk/mediatek/clk-mt6878-topckgen.c).
Do not infer that a divider is active from its name alone.

The result exchange passed synthetic success and rejection tests on
one and four ARM64 virtual CPUs over pseudo-terminals.

##### First result on the original cable

On a fresh attended boot of the diskless observer, two five-stage
USB checks preceded one transfer. The handset acknowledged the
shipment, the operator unplugged, then reconnected at the result prompt.
The Mac received a validated summary from the original port.

| Field | Observation |
| --- | --- |
| Suspend | `SLEEP_20s` failed with `EBUSY` at entry. No residency sample. |
| PLLs | MMPLL off. UNIVPLL held by `univpll_d5`. |
| Active mask | `0x801` selected `univpll_d5` and `venc_sel`. |
| Direct mask | `0x800` selected only `venc_sel`. The traversal was complete. |

The operator returned to stock Fastboot. The full stable boot partition
matched the retained copy on two reads. The original kernel, passive
CCCI, GNOME, SSH, UFS, swap, LUKS and Btrfs passed the restore checks.
This closes the trial. The data does not identify a process, establish
a video workload or show how long the modem could sleep.

##### Preserving a cold VEN0

In the [board tree](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878.dtsi)
VEN0 takes the encoder selector as its domain clock. The diskless
tree enables the domain definition while disabling the encoder
clock controller, larb7 and JPEG encoder. The [domain driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mtk-pm-domains.c)
normally powers VEN0 at probe and takes a clock reference.
The tree retains `pd_ignore_unused`, so the [generic late cleanup](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/core.c)
does not release unused domains. This is a candidate explanation for
the measured reference.

The [cold-domain build](../tools/titan2_md_ven0.py) uses Serlk's
existing default-off path for Titan 2 VEN0 only when both power switch
requests and both acknowledgements are already clear. A read error,
an asserted bit or another board keeps the original initialization.
The same decision is used for probe unwind. There is no forced switch,
parent change or global cleanup. The installed image and Rescue retain
their kernels.

Both USB policy passes and the final pre-start check require the live
device tree to keep all three clients disabled and the generic domain
to report `off-0` with no devices or subdomains. A missing status or
busy domain stops the test. The host harness covers every combination
of the four bits and a failed register read. The attended trial passed
both cable checks and the pre-start guard, then reached modem READY.
The reconnect summary reported `EBUSY` at suspend entry. MMPLL was off
and the first busy child of UNIVPLL was `univpll_d4`. The
[upstream check](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/clk/clk.c#L1858-L1871)
returns the first enabled clock it finds. No D5 snapshot was produced.
D5's state at entry and the downstream holder of D4 remain unknown.
There was no valid interval, modem sleep sample or deep-sleep result.

Only `boot_a` was written for the trial and restoration. After the
operator returned to Fastboot, two full reads matched the stable image.
The original kernel, passive CCCI, GNOME, SSH, UFS, LUKS, Btrfs, swap
and RTC passed the restore checks. There were no failed units or kernel
errors at verification.

##### Following sibling dividers

The wider [diskless observer](../tools/titan2_md_clock.py) starts at
UNIVPLL whenever an enabled descendant blocks the existing switch-off
check. It visits siblings first. It preserves the original abort,
clock references and register operations. Under the two existing
clock locks it reads only software counts, names and links. It emits
a single bounded record after unlocking. The stable and rescue kernels
do not contain the observer.

`TINUX_UNIV_V1 <nodes> <cut>` contains up to 32 pairs of hexadecimal
bytes. Number nodes from one, with zero reserved for the implicit
UNIVPLL root. The first byte contains the parent index and a high bit
for an extra reference. The second byte is a [fixed label](../tools/titan2_md_names.py)
with zero for an unknown name. The table includes the 29 direct factors
and 54 selectors that can use them in the pinned topckgen tree.
An extra reference can be a framework hold. It does not identify an
owner. Exceeding 256 child links or 32 enabled nodes, or inconsistent
reference counts, sets `cut=1`. On a partial walk a missing flag or
an absent node is inconclusive.

Use `titan2_md_result.univ_paths(line)` to decode the paths. Both
ends check the first divider against the refusal and validate the tree
order, indices, flags and complete leaves. On the handset a damaged,
late or duplicate optional record leaves the original refusal intact.
Legacy D5 reports remain readable. The USB result limit stays at 384
bytes. The synthetic fixture exercises two simultaneous dividers and
a selector with both an enabled child and an extra reference.

##### The multimedia infrastructure clock

The attended observer boot reached modem READY and the same suspend
refusal. The complete walk showed only `univpll → univpll_d4 →
top_mminfra_sel`, with an extra reference at the selector. D5 was
inactive at that instant. MMPLL was off. The test produced no sleep
interval or deep-sleep measurement. Only `boot_a` was changed. After
the return to Fastboot, two full reads of the restored partition
matched the stable image. GNOME, SSH, passive CCCI, storage and RTC
checks passed with no failed units or kernel errors.

The [MT6878 tree](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878.dtsi#L1740-L1775)
uses this selector for MM_INFRA. The SMI common device also uses it.
The trace identifies the clock, leaving the holding consumer open.
Linux [checks the active child count](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/core.c#L1404-L1455)
before suspending the parent. In the diskless tree its enabled children
are DISP, VEN0, VDE0 and MM_PROC_DORMANT. The last two normally power
up at probe even with no devices. Either could keep the parent active.

The three-domain lab kernel applies the same cold-start test to VDE0 and
MM_PROC_DORMANT as to VEN0. It leaves DISP, MM_INFRA, the IOMMU and
SMI on the original Serlk paths. No clocks are forcibly disabled.
Both cable passes and the pre-start check require all five encoder
and decoder client nodes to remain disabled. Each of the three leaf
domains must report `off-0`, no devices and no subdomains. The pinned
tree has no MM_PROC_DORMANT client. A live or ambiguous leaf stops the
trial. Allowing the parent to suspend may expose display faults on
resume. Check the screen and keep the original recovery pair available.

##### Reporting a blocked domain

The attended three-domain kernel passed APU startup and stopped in the
first POLICY check. The operator's screen showed line 127 of PID 1 in
`38f4419` with errno zero. All five client status checks had passed.
One of three `current_state` comparisons failed. The old reply gave
no domain name. No calibration transfer, ARM command, active modem
handoff or suspend followed. Only `boot_a` changed. After a manual
Fastboot return the stable image matched twice in full. GNOME, SSH,
passive modem detection and storage checks passed.

The [USB check](../tools/titan2_md_link.py) now distinguishes these
failures with a fixed `PD` line and three lowercase hex digits, one
each for VEN0, VDE0 and MM_PROC_DORMANT, in that order. For each digit
the low bits mean 0 for `off-0`, 1 for `on` or 2 for another state.
Add 4 for any device and 8 for any subdomain. A read failure returns
3 alone. No names or raw values cross the link. All-zero is invalid
as a refusal and the successful protocol remains unchanged.

The handset prints the same three digits. In check-only mode the Mac
acknowledges a valid refusal with the existing return handshake. It
still reports a failed check. In shipment mode it requests a stop.
No retry or transfer is accepted after rejection. A broken exchange
does not establish a Fastboot return. Verify the actual endpoint and
the recovery images before restoring.

##### Cable-only policy result

On the standard Titan 2 (worldwide TEE V01.00.14), the check-only
build from `a0b625b` reused the kernel and device tree of the previous
trial. The first POLICY check returned `001`. Linux reported `off-0`
for VEN0 and VDE0 and `on` for MM_PROC_DORMANT. Each domain had an
empty list of devices and subdomains. The earlier refusal carried
no digits, so only this run identifies the leaf.

The check stopped before any firmware or calibration transfer, modem
handoff or suspend. The host acknowledged the refusal and verified
the automatic return to stock Fastboot on the same phone and port.
Only `boot_a` changed. Two full reads after automatic restoration
matched the stable image. The original kernel, passive CCCI, GNOME,
SSH, UFS, LUKS, Btrfs, swap and RTC passed the restore checks. There
were no failed units or kernel errors at verification.

The result describes Linux's view after initialization. The
[lab check](../tools/titan2_md_ven0.py) preserves a cold leaf only
when both requests and both acknowledgements read clear. A read failure
or any set bit leaves the [upstream initialization](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mtk-pm-domains.c#L1614-L1652)
in place. That path can power up the domain. To distinguish these
cases, capture the outcome of the existing read before initialization,
including any deferred probe attempts, and compare it with the later
Linux state. An empty device list does not establish ownership or
whether power-down is safe. This run did not measure the PLL or sleep
residency.

##### Checking the handoff to Linux power management

The diskless kernel has no sound driver, but the previous lab tree
enabled the audio front end (AFE) and sound card. The AFE uses the
audio domain of the same controller as MM_PROC_DORMANT. An unbound
consumer can delay synchronization for the whole provider. The next
lab tree disables just those two audio nodes in addition to the four
existing exclusions. Reversing the two status changes reproduces the
previous decoded tree. Debian and Rescue retain their audio settings.

The [driver core](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/base/core.c#L1193-L1216)
waits for active managed links before queuing the provider callback.
The [generic power domain callback](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/core.c#L3677-L3702)
clears the initial hold and tries to power off matching domains.
This path is independent of the late cleanup skipped by
`pd_ignore_unused`. Keep the original boot arguments and all PLL
guards. Do not write to `state_synced` or force a clock or domain off.

The diskless kernel records the first 16 MM_PROC events in a read-only
parameter. A hex digit captures the existing pre-initialization read.
Bits 0 and 1 are the two power requests and bits 2 and 3 the two ACKs.
Each retry reaching this check adds another digit. An `x` is a read
failure. `U` records a completed power-on callback, `D` a successful
power-off callback and `E` a failed power-off callback. A final `!`
means the record overflowed. The observer adds no hardware reads or
writes. A mask of `f` means the domain was already on at that check.
It cannot identify the owner.

Build with `probe_only=True` in [assemble](../tools/titan2_md_initrd.py).
This mode accepts only the [dedicated cable check](../tools/titan2_md_link.py)
and the Fastboot return. After APU idle, the fixed 33-byte report has
the three domain digits, the padded event history, the provider's
`state_synced` flag and ten consumer slots. The last slot aggregates
unrecognized nodes. The codes are `.` for no tracked link seen, `a`
for active, `p` for pending and `?` for unavailable. No device names
or raw register values leave the phone. A queued sync alone cannot
establish successful power-down. Check the event sequence and leaf
states too. A probe cannot establish sleep residency or cellular
service.

##### Provider sync on the handset

On the worldwide Titan 2 with TEE V01.00.14, disabling the two
unbound audio nodes in the diskless tree changed the cable check
from `001` to `000`. Both power requests and acknowledgements were
already set at the first sample. The normal power-on and power-off
callbacks then completed in order (event history `fUD`). Linux reported
provider synchronization and eight active links. The AFE link was
absent. This is consistent with a delayed handoff. It does not
identify the original owner or prove which consumer had delayed
the callback. The wired check sent no payload and requested no
sleep. Fastboot returned automatically. Both full reads of the
restored stable boot partition matched. The installed sound card,
PipeWire and WirePlumber were available in GNOME.

An attended boot with the same kernel and tree passed the five checks
twice. The host received one acknowledgement of the RAM transfer.
The operator observed a restart after unplugging. The next USB device
advertised the initial RAM receiver. The collector refused it without
opening a port or sending a second payload. The later picture shows
APU deep idle on the second boot. The first boot has no confirmed
handshake, suspend entry, wake or counters. Leave those fields unknown.
The operator returned to stock Fastboot to continue the same batch.

##### Isolating platform suspend

Build the separate `platform_only=True` image with a random placeholder
digest. It accepts only the platform check on the original cable.
There is no modem start, calibration delivery, RTC alarm or CPU sleep
request in this mode. The initial report gives eleven presence flags
from at most one MiB of the previous ramoops console, mounted read-only.
Their order is USB wait, digest, unplug prompt, start, READY, 20 s
request, platform test, resumed, kernel suspend entry, kernel suspend
exit and panic. A question mark means unavailable. A zero only means
the marker was absent from the fragment. A retained console can belong
to an intervening boot. Never attribute it to a particular trial
without separate evidence.

After a positive check and a physical disconnect, the test requires
battery power, the original three idle leaves, a quiescent APU and
LK ownership. It selects `platform` in `pm_test`, checks the selection
and makes one freeze request. The [pinned kernel](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/kernel/power/suspend.c#L391-L420)
runs the noirq and platform callbacks and skips the s2idle loop.
Restore the selector to `none` even on refusal. A pass requires one
successful transition, no errors and unchanged per-CPU s2idle counters.
The [result reader](../tools/titan2_md_result.py) distinguishes this
from a residency measurement. Only an acknowledged platform result
requests an automatic return to Fastboot. Check the physical device
and port again before any further action.

##### Platform test on the handset

The standard Titan 2 (worldwide TEE V01.00.14) returned the platform
success marker over USB. The previous console was unavailable. All
three idle leaf checks passed. The test finished one device suspend
and resume with no CPU s2idle entries. The return to stock Fastboot
was automatic and the host independently verified the device and port.
The modem remained with LK. No calibration or firmware was transferred.
Only the temporary boot partition changed. The same two stable copies
are retained across this batch. There was no intervening Debian boot.

##### Passive CPU sleep control

Use `passive_only=True` in the diskless builder to change one variable
from the platform test. The host selects the distinct `LKRTC` protocol
with `platform_host(..., passive=True)`. The original provider, PLL
and battery checks still apply. There is no shipment, helper launch
or modem command. The kernel and board tree match the platform test.
The CPU loop is now allowed. Check the test selector is clear, set
one 20 s RTC alarm and require a fresh CPU s2idle count and matched
firmware entry and wake records. Check LK ownership on both sides.
The result separates AP residency from modem sleep, which remains
unavailable for this control. It cannot establish cellular service.
Require the result acknowledgement and independently verify Fastboot
before proceeding. Recover the original boot partition at batch end.

##### Restart after unplugging without modem startup

The passive control passed the cable exchange. On the same worldwide
TEE V01.00.14 handset, the operator saw a restart a few seconds after
disconnecting. No result arrived. There was no firmware transfer
or CCCI start command. The reboot can occur without active handoff.
The last confirmed host event preceded the battery check. It does not
show whether the freeze request or the CPU loop was reached. The
operator returned to stock Fastboot and the host verified the same
handset, physical port, A slot and retained recovery images.

##### Comparing the CPU suspend source

The [pinned low-power driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L182-L198)
describes a comparison using only the cpuidle hook. Select both
`passive_only=True` and `idle_control=True` at build time. This
mode temporarily sets `suspend_src_all` to zero around the one freeze
request. Check the original value and read back each change. Restore
the default on return, including refusal. Keep the PLL abort policy,
request masks and UFS exclusion unchanged.

The requested setting alone cannot determine which firmware program
ran. Check [the recorded BL31 path](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L1447-L1453)
and the paired clock counters. The `ufs_26m` pairs cover entry and wake
in order. Within each pair the first digit indicates a request the SPM
honours and the second a masked request. They do not measure physical
power or identify a reset cause. The standard active and passive
measurements still require the suspend path.

##### CPU idle on the handset

On the same worldwide TEE V01.00.14 handset the hook-only trial
returned a matching entry and wake pair with BL31 path `idle`.
An RTC alarm was set for 20 seconds. The firmware recorded 19,026 ms.
The host acknowledged the result and independently confirmed the
automatic return to Fastboot on the original port. No calibration
or firmware was sent and the modem remained under LK control.

| Reading | At entry | At wake |
| --- | --- | --- |
| UFS 26 MHz request honoured / masked | 1 / 0 | 1 / 0 |
| Honoured MD requests | apsrc, ddren, emi, infra, 26m, 26m1, vcore, vrf18 | Same |

Both off-time counters and `deepest` were zero. The idle firmware
program keeps 26 MHz. These snapshots cannot show which request
lasted through the interval or why the earlier attempt restarted.
No matched record from the failed attempt establishes its BL31 path.

The [LK handoff](https://github.com/Serlk/titan2-boot/blob/main/spec/ufs-mt6878.md#L21-L29)
can leave UFS clocks available with the host disabled. Serlk's
[full system tree](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-all.dts#L113-L129)
uses the Linux UFS driver and retention. The diskless image omits
that driver. Compare a separate [read-only UFS trial](power.md#ufs-retention-trial)
with LK ownership before attributing any difference to the host.
Do not override UFS requests or turn off a clock by hand.

##### Comparing a ready modem on the idle path

For an independently authorized active comparison, explicitly select
`return_result=True, ready_idle=True` in the diskless builder. This
profile retains the two wired checks, one shipment to RAM, APU and
power domain guards, both services and the single CCCI start. Only
after READY does it change the suspend source for one timed freeze.
It restores the setting on return and checks for new CPU callbacks,
one modem suspend, a matched firmware interval and the idle path.

The result must include `hook_only bl31_path idle`, both UFS request
pairs and the distinct final marker `TINUX_RAM_OK ready_idle`. An
unchanged modem sleep record still gives `md_sleep_ms unavailable`.
A normal READY result or an LK result cannot certify this comparison.
The active mode retains the timed shutdown and manual return to
Fastboot. Do not infer deep sleep or cellular service from a pass.

##### READY across CPU idle on the handset

The same worldwide TEE V01.00.14 phone completed both wired checks
and one transfer to RAM. The kernel and device tree matched the LK
idle control byte for byte. The operator disconnected USB, waited
for the result prompt and reconnected. The host accepted
`TINUX_RAM_OK ready_idle`. The modem was READY both before and after
the interval. The CCIF boot clock request was released and the driver
counted no CCIF wake. The operator returned to stock Fastboot. The
host independently verified the original device, port, A slot and
recovery copies. The lab boot image remains in place at this checkpoint.

| Observation | LK idle control | Linux READY idle |
| --- | --- | --- |
| BL31 path | idle | idle |
| AP interval | 19,026 ms | 19,018 ms |
| UFS 26 MHz at entry and wake | honoured | honoured |
| MD DDR enable at entry and wake | honoured | absent from honoured set |
| Other honoured MD requests at both samples | apsrc, emi, infra, 26m, 26m1, vcore, vrf18 | Same |
| 26 MHz off ticks, Vcore off ticks, deepest | 0, 0, 0 | 0, 0, 0 |

The READY sample said the modem was awake on entry. Its
[sleep record](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L808-L815)
did not establish a positive duration. The AP interval cannot be
used as the modem duration. The test issued no network registration
or radio policy command. In particular it did not exercise the
[optional ModemManager low-power request](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/netroot/t2-s2idle-test#L115-L120).
The comparison covers one sample of each profile.

##### Reading the SPM probe after a restart

New passive-only builds can answer `latch_host(fd, token)` over an
independently verified USB connection. The host must select this
instead of launching another RTC test. Keep the cable connected.
The [reader](../tools/titan2_md_pid1.py) uses a nonblocking read-only
kernel log cursor and scans up to 4096 records in RAM. It looks for
one [driver probe message](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L2865-L2869)
and cross-checks the two decimal steps against the low 16 bits of
the [step word](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L452-L460).
Only the step and substep go to the host. Missing, ambiguous or
inconsistent evidence yields `????` on the wire and `None` on the
host. Zero is a separate valid reading. No raw logs or register
words are returned. An SPM reset can preserve the latch. Intervening
boots and a missing trial identifier limit attribution.

After APU idle and a health check, the only accepted response is a
request to return to Fastboot. No payload, modem start, unplug prompt
or freeze follows. Independently verify the return. Host tests and
single- and four-CPU diskless ARM64 guests exercised synthetic frames
and the unavailable case.

Following a [UFS suspend restart](power.md#ufs-system-suspend-comparison),
a separate tethered diagnostic boot of the same image ran the UFS
variant (`ufs_latch_host`). It returned a valid step 0, substep 1.
The phone automatically returned to the verified Fastboot device and
port on slot A. This boot did not arm an alarm, transfer modem data or
attempt sleep. The same value appeared at probe on all [35 retained
Debian boots](ram-window.md#checking-for-a-reset-after-recovery).
The value cannot locate the reset or prove that TF-A entered suspend.

##### Separate passive UFS comparison

The [storage profile](power.md#passive-ufs-idle-control) keeps the modem
with LK throughout. Its USB entry requires a separate `UFSID` exchange
before the existing passive checks. It has no calibration transfer or
modem start command. The default diskless lab still rejects an enabled
UFS controller. Keep READY testing separate from this comparison.

The [handset UFS idle run](power.md#ufs-idle-on-the-handset) cleared
the UFS vote at both boundaries. The honoured modem labels still
included apsrc, ddren, emi, infra, 26m, 26m1, vcore and vrf18.
The separate system-suspend check uses `UFSSP`. It also retains LK
ownership and excludes calibration transfer and modem start.

The [UFS platform trial](power.md#ufs-platform-check-on-the-handset)
used `UFSPL` without a modem payload or RTC alarm. It returned
`TINUX_UFS_PLATFORM_OK no_cpu_sleep`. The host confirmed Fastboot
on the original port and slot. For subsequent UFS runs, pass the
selected `ufs_mode` (`idle`, `suspend`, `platform`, `serial` or `gpu`) to
[collect](../tools/titan2_md_result.py) to check the success marker
or permitted rejection stage before sending the USB acknowledgement.
Replay of the handset idle and platform results passed only in their
respective modes. A shared storage rejection cannot distinguish modes.

The [serial callback trial](power.md#serial-device-callbacks-and-the-cpu-handoff)
uses a separate `UFSSR` greeting and `UFS4` reply before the passive
RTC exchange. Select `serial=True` on the host and `ufs_mode='serial'`
in the collector. A timed report for another mode cannot acknowledge
this trial. There is no payload or radio command.

The wired `UFSHP` probe returns a fixed boot snapshot and acknowledges
only a return to Fastboot. The `UFSGP` comparison uses a separate
greeting and an explicit GPU idle check before the RTC exchange.
Select `ufs_mode='gpu'` to validate its return. The [handset result](power.md#panthor-and-ufs-on-the-handset)
confirmed a BL31 suspend with no UFS 26 MHz vote at either endpoint.
The modem requests were the same as the LK idle control.

##### Diskless Panthor comparison

The offline `--diskless-panthor` build takes the verified local Mali
firmware as its final argument. The MT6878 UFS controller remains
disabled in the diskless tree and there is no Linux UFS host driver.
The earlier `RAM UFS gpu` build must never accept a modem transfer.
A kernel with a storage driver, an enabled UFS node or a live data
path is outside the scope of the READY experiment.

Build the RAM archive with `ready_gpu=True` and `return_result=True`.
Select the same exclusive option in the menu builder. This adds a
manual `RAM MD gpu` entry with a separate kernel pin, archive marker
and command line. The host checks the new `MDGPU` greeting against
the expected image token before entering the two existing rounds
of policy checks. Each round requires the native GPU driver to have
suspended its only domain consumer. The checks run again before the
modem start and around one synchronous device suspend.

The result must correlate HS2, helper and queue liveness, CCIF
release, eight state 5 callbacks, BL31 suspend state 0x80ff, modem
sleep evidence and both boundary samples of the UFS request.
`TINUX_RAM_OK ready_gpu` is distinct from READY idle, LK control and
the storage comparison. The CPU interval cannot substitute for modem
sleep time. With no Linux UFS owner, the storage clock request may
remain set. Never infer an integrated UFS and modem result by
combining observations from different boots.

Offline replay uses synthetic inputs. A physical transfer, modem
start or radio activity requires a separate attended decision.

##### READY across system suspend

A separate RAM boot combined Panthor with the pinned diskless modem
kernel. Only `boot_a` was written. An initial menu selection exposed
a different USB interface. The host stopped before the handshake or
shipment. After the correct selection on the same image, the host
verified the original port, unique endpoint and image greeting, then
completed two sets of checks and a single transfer to RAM.

| Measurement | READY idle | READY with Panthor |
| --- | --- | --- |
| BL31 path | idle | suspend |
| AP interval | 19,018 ms | 18,817 ms |
| Modem on entry | awake | awake |
| Modem sleep duration | unavailable | unavailable |
| CCIF boot request / CCIF wakes | released / 0 | released / 0 |
| UFS 26 MHz request | honoured at both snapshots | honoured at both snapshots |
| 26 MHz off ticks / Vcore off ticks / deepest | 0 / 0 / 0 | 0 / 0 / 0 |

For the suspend sample, the GPU checks passed before and after sleep.
Eight CPUs reported new state 5 entries. BL31 reported CPU 7 last and
state `0x80ff`. The modem was READY on both sides. The power manager
honoured the same seven modem requests at entry and wake as in the
[READY idle sample](#ready-across-cpu-idle-on-the-handset).
No radio policy or registration command was sent. The driver did not
establish a positive modem sleep interval. An entry sample alone
cannot describe the entire interval.

Neither diskless test loaded a Linux UFS driver or verified the GPT.
The [passive UFS result](power.md#panthor-and-ufs-on-the-handset)
came from a different boot. A combined storage and modem handoff
remains unverified. The operator returned manually to Fastboot.
The host confirmed the original handset, port and slot A and checked
both stable images locally. There was no restoration or partition
readback.

##### Checking modem sleep before suspend

The previous trial waited five seconds after READY. A separate
`RAM MD timing` build samples TF-A at 5, 15 and 30 seconds, then
uses the same single 20-second RTC alarm. Serlk's
[CCCI sleep query](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L943-L955)
asks for the [current state](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L354-L374).
It does not ask the modem to power off. The optional
[ModemManager experiment](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/netroot/t2-s2idle-test#L118-L120)
changes radio policy and remains outside this trial.

Keep `ready_gpu=True` and set `timing=True` in the builder, menu,
host greeting and result collector. Require the matching command
line, archive marker, `MDTIM` greeting, two complete checks and a
fresh token. In RAM each sample checks READY, helper liveness, queues,
battery and kernel health. A late sample, failed query or ambiguous
reply ends the test before the alarm. Only three bits leave the phone
for these queries. In `md_5_15_30`, 1 means asleep at that instant.
The final marker is `TINUX_RAM_OK ready_timing`. Keep the suspend-time
sample and the modem sleep duration separate from the three bits.
Timing and the extra queries both differ from the five-second trial.
The snapshots cannot measure continuous residency.
