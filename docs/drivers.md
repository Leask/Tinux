# Titan 2 driver roadmap

This is the working checklist for the standard Titan 2, worldwide V01.00.14,
on encrypted Debian 13. **DisplayLink is out of scope.** The hardware inventory
starts with [Unihertz's specifications](https://www.unihertz.com/products/titan-2).
[Serlk's results](https://github.com/Serlk/titan2-docs/blob/main/docs/STATUS.md)
are leads. Tick a box only after observing the requested behavior on Tinux.
A compiled driver, a registered device and an application using that device
are three separate results. Mark an unconfirmed part as such.

## Baseline and rules for each step

- [x] [Internal boot and recovery](handoff.md) with LUKS2, Btrfs, 8 GiB
  swap, physical Fastboot and a separately tested RAM inventory. The RAM
  check does not establish that a damaged installation can be restored.
- [x] [Power](power.md) with battery gauge, temperature readings, CPU
  frequency control, PD negotiation and USB role switching with a keyboard.
  [Wi-Fi and SSH](network.md) also worked after a battery-only cold start.
- [x] [Native panel and Panthor](graphics.md#verified-native-display-boot),
  keyboard, pointer, [GDM and GNOME at 200%](graphics.md#native-panel-scale)
  and [speaker playback](graphics.md#built-in-speaker-on-debian-13).
  Recheck individual paths as dependencies change.

Keep one independently reversible hardware change per trial. Prepare
unrelated package ports in parallel. Start from Stable, prefer a kernel
config or DT change and package any required userspace delta separately.
Keep the module lock and service defaults. Use a new image only for a
kernel or boot change. Record source revisions, config and DT differences,
host tests, synthetic encrypted boot results and the physical outcome.

Before flashing, follow the [device checks](handoff.md#before-any-further-hardware-work).
Keep two verified copies of the last working paired image. Preserve the
stock bootloader, GPT, other partitions and the Debian installation. Keep
the three-second menu, USB Rescue and simpledrm. The two desktop choices
share one kernel. A kernel regression can require Fastboot recovery.
Stop on abnormal heat, unstable power, filesystem errors or loss of both
maintenance paths. Do not queue the next change after a failed check.

After local unlock, check the intended build, mounts, swap, module lock,
failed units, new kernel errors, temperatures, Wi-Fi, a fresh SSH session,
input and the native desktop. Test the feature through an application,
turn it off, repeat after a cold boot and check idle power. Record only
sanitized observations. Keep firmware, device identities, calibration,
recordings, locations, pairing keys and biometric data private.

## 1. Bluetooth and local controls

- [ ] **Next, [Bluetooth with Wi-Fi](network.md#manual-bluetooth-candidate).**
  The installed audio build has Bluetooth disabled. First confirm that
  the new candidate still boots without an HCI controller. Then bind
  once after unlock with USB console fallback. Confirm HCI initialization
  and fresh SSH connections during discovery. Stop before pairing.
- [ ] Verify LE and Classic discovery separately, pair a known keyboard,
  test keys, reconnect and remove it. Check A2DP media and HFP microphone
  separately, including returning to the speaker. Decide on automatic
  activation only after repeated boots and Wi-Fi coexistence.
- [ ] Exercise all key rows, Alt/Sym/Shift, shortcuts, volume, power,
  touchpad disable, screen multitouch and side keys. Verify visible
  keyboard brightness changes and off. Test one short haptic pulse and
  confirm stop. Verify lock, unlock and blanking with native DRM and
  check the third boot entry on hardware.

## 2. Audio inputs and sensors

- [ ] Use ALSA, UCM and PipeWire for each microphone and the receiver.
  Verify routing, mute, idle amplifier shutdown and return to media.
  Record only with consent. Check digital USB audio and headset buttons
  separately from any analog accessory mode. Test USB data and charging
  again after detaching. USB audio is modular in the current config.
- [ ] Verify SCP firmware, calibration and timestamps before exporting IIO
  channels. Test acceleration, gyro, compass, ambient light and proximity
  individually. Confirm orientation and near/far events through
  `iio-sensor-proxy` where supported. Test automatic brightness and
  call blanking last, retaining manual controls. Check for other channels
  before assuming a missing driver.

## 3. Cellular and positioning

- [ ] **Parallel offline work from stage 1.** Port the
  [ModemManager plugin](network.md#cellular-data-before-calls) with its
  matching daemon and fake-modem tests. Check CCCI, DPMAIF, power,
  SIM wiring and calibration storage. Start the modem offline first.
  Keep original partitions unmounted and use a private disposable copy.
- [ ] With permission for carrier use, test SIM1 registration, LTE IPv4,
  DNS, data transfer and route changes without losing Wi-Fi management.
  Gate roaming and paid traffic separately. Test SMS, SIM2 and dual
  standby independently. Verify 5G using actual radio measurements.
  Track legacy carrier fallback only where a compatible network exists.
- [ ] After stage 2, check IMS and two-way VoLTE with a consenting peer.
  Test mic, receiver, loudspeaker, proximity, ringing, hang-up and return
  to media. Never place test emergency calls. Emergency use is unverified.
- [ ] Evaluate [GNSS](https://github.com/Serlk/titan2-gnss) independently.
  The reference uses vendor Android components. Assess isolation and
  licensing before adopting them. Check time to first fix after a cold
  start, repeated fixes, speed, offline behavior and GeoClue permissions.
  Track GPS, GLONASS, BeiDou and Galileo observations separately.

## 4. Sleep, power and networking

- [ ] Measure idle drain with controlled screen, radios and time windows.
  Distinguish PD negotiation from measured net charge at lower battery
  levels. Check temperature, USB peripheral and host roles, cable changes
  and charging after a reboot. Retain existing charge limits.
- [ ] Keep automatic suspend off. Test short attended s2idle on battery
  with a timed wake first. Check keys, display, RTC, storage, charger,
  touch, audio and reconnect via SSH. Repeat with Bluetooth and modem
  separately. Check calls and alarms before enabling any sleep policy.
- [ ] Test 2.4/5 GHz association, reconnection, IPv6, rfkill, hotspot,
  Wi-Fi Direct, Wi-Fi Display and USB tethering as separate features.
  Record negotiated Wi-Fi 6 mode and spatial streams. Keep LAN access
  and routing changes explicit. Recheck coexistence under load.

## 5. Cameras, media and remaining board devices

- [ ] [Camera](https://github.com/Serlk/titan2-camera) via V4L2 and
  libcamera. Start with rear main and software ISP, then telephoto and
  front camera. Verify focus, exposure, orientation, flash/torch, stills,
  video and PipeWire access. Track hardware ISP tuning separately.
- [ ] Verify hardware video decode and encode separately from GPU rendering
  with local test clips. Check dropped frames, power and application
  support before attributing browser playback failures to the codec.
- [ ] Identify the 410 × 502 rear display controller, power and bus.
  Check blanking, independent updates and idle drain without changing
  the primary panel layout. Confirm whether a separate notification
  light exists before scheduling LED work.
- [ ] Verify NFC tag reading with an owned test tag, IR transmit with a
  receiver, and FM reception with the appropriate antenna. Establish
  driver and firmware requirements independently. The
  [IR transmitter](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2.dts#L190-L237)
  shares power with other devices. Preserve the existing regulator policy.
  NFC payments and secure element provisioning are separate concerns.
- [ ] Evaluate the [fingerprint stack](https://github.com/Serlk/titan2-fingerprint)
  and its vendor TEE dependencies offline. Only with explicit opt-in
  test enrollment, rejection, deletion and password fallback before
  considering desktop integration. Keep LUKS unlock independent.

## Keeping the list current

At each handoff, link the test notes, mark the last proven operation,
state the next missing observation and name the known working fallback.
Repeat the [initial inventory](system-audit.md) after kernel updates.
Reconcile unbound devices, deferred probes, missing firmware and private
dependencies against this list. Add newly identified parts here.
