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
the three-second menu and USB Rescue. Preserve the previous three-entry
image on the host for simpledrm recovery. Its two display entries share
a kernel. A kernel regression can require Fastboot recovery.
Stop on abnormal heat, unstable power, filesystem errors or loss of both
maintenance paths. Do not queue the next change after a failed check.

After local unlock, check the intended build, mounts, swap, module lock,
failed units, new kernel errors, temperatures, Wi-Fi, a fresh SSH session,
input and the native desktop. Test the feature through an application,
turn it off, repeat after a cold boot and check idle power. Record only
sanitized observations. Keep firmware, device identities, calibration,
recordings, locations, pairing keys and biometric data private.

### Interpreting the disk unlock screen

The [initramfs](../tools/crypt_init.sh) calls the [storage guard](../tools/ufs_guard.c)
twice. The first pass sets devices read-only and the second checks the
result. Two `TINUX_UFS_OK` lines are expected. After `TINUX_GPT_MATCH`,
the normal boot path checks the LUKS identity and allows writes to
`userdata` before asking for the passphrase. `TINUX_USERDATA_RW` alone
does not indicate decryption or formatting.

We compared 21 retained kernel journals. To match console timestamps
use `_SOURCE_MONOTONIC_TIMESTAMP` in `journalctl -k -o json`. The
journal receipt time can be much later. All three error timestamps
matched a single boot that reached the desktop and SSH.

| Error before unlock | Evidence on the matching boot | What to recheck |
| --- | --- | --- |
| T-PHY reported two `0x180` links to `11200000.xhci0` | MTU3 reported successful xHCI registration 1.9 ms after the second message. All 12 journals with that xHCI marker had both messages. | Inspect actual driver binding, deferred probes, [role changes and VBUS](power.md#handset-power-and-usb-results). Registration alone cannot verify OTG. |
| MMSYS could not parse `mboxes` | Native DRM initialized 3.0 ms later and the framebuffer appeared after 48 ms. All six native boots had this message, a MediaTek framebuffer and Panthor initialization. | Check the [display and render nodes](graphics.md#verified-native-display-boot) separately. |

The [link flags](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/include/linux/device.h)
mean inferred and sync-state-only. The [driver core](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/base/core.c)
can request this link through a parent on behalf of a child, then
reject it if the parent has already probed. The observed sequence fits
that path. The [PHY driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/phy/mediatek/phy-mtk-tphy.c)
uses the endpoints for role selection. Preserve them and keep
`fw_devlink` active. On the recovered boot the PHY had both MTU3 and
charger consumers. No device was waiting for a deferred probe.

The live MMSYS node omits the optional display mailbox. The driver
falls back to CPU register writes. An [upstream proposal](https://lkml.iu.edu/2612.1/16487.html)
specifically covers this case and keeps malformed entries at error
level. Recheck its status when updating the kernel. Do not invent a
mailbox channel or lower the global console log level.

These messages predate the [SCP trial](#sensor-preflight). There was
no retained journal for that reset. A missing success marker or new
fault requires a separate investigation.

### Select the guarded probe build

Use the same encrypted two-entry Bluetooth build and set
`TINUX_BOOT_PROBES=1`. Include [the source helper](../tools/titan2_boot_probes.py)
next to `build_kernel.sh` or with the staged configs. For the
[offline menu builder](../tools/titan2_gpu.py), add `--boot-probes` to
the existing `--bluetooth --native` options. The original and updated
kernels have separate digest checks. Neither allows a sensor experiment.

The source helper checks all three pinned files before changing any of
them in the disposable build guest.

- **USB**. After dependency cycle detection, skip a proxy request only
  when its parent has already bound. Check the status under the device
  link write lock. The normal driver core already declines sync-only
  links at that stage. Retain direct links, unbound and probing
  consumers, real errors and the USB role graph. Revisit this local
  change when updating the [driver core](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/base/core.c).
- **Display**. Use debug level for a missing optional mailbox only when
  the lookup returns `-ENOENT` and the property is absent. Preserve the
  original return value and all diagnostics for present but invalid
  entries. This is narrower than the [upstream proposal](https://lkml.iu.edu/2612.1/16487.html).
- **Arm Realm**. The [pinned build](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/kernel/Makefile)
  includes the Realm guest probe unconditionally. This physical board
  consistently reported an unsupported version with an implausible
  upper bound. Skip that specific guest call only when both Titan 2 and
  MT6878 root compatibles match. Keep PSCI, the other firmware calls
  and version checks on other machines unchanged. This exception is
  for native boot only. It does not repair vendor firmware.

The [host checks](../tests/test_boot_probes.py) exercise the branches
with synthetic inputs. The encrypted ARM64 guest exercises the boot
path without the handset's peripherals. Compare the actual build ID,
USB consumers, native display, render node, temperature and journal on
hardware. Check the [PipeWire profile](graphics.md#titan-2-pcm-probing)
after a fresh desktop login.

### Retesting after a fresh login

The first phone boot with the probe fixes matched the new kernel build ID.
At the GNOME login checkpoint the kernel error count was zero, including
both T-PHY messages, the MMSYS and Realm messages, and the DL0 audio
error. Console log level remained 4. Both USB PHY consumers, the MTU3 and
xHCI drivers, the native panel and the Panthor render node were present.
The encrypted root and swap mounts, 8 GiB swap, Wi-Fi, SSH and time sync
were up with no failed system units. The owner saw a clean unlock screen.

The later keyboard test reproduced an older [host disconnect failure](power.md#usb-host-disconnect).
The [handover trial](power.md#two-keyboard-cycles-on-the-handset) passed
two keyboard cycles and both delayed error checks. Treat boot, keyboard
input, detach and the next attachment as separate checks.

## 1. Bluetooth and local controls

- [x] [Bluetooth with Wi-Fi](network.md#bluetooth-on-the-native-display-build).
  The controller stayed unbound across disk unlock. The owner-approved
  manual trial passed identity, LE and Classic discovery, and concurrent
  SSH transfer checks. See [controller quirks](network.md#optional-codec-query).
- [x] [Two-entry menu](graphics.md#native-display-with-one-debian-entry),
  keyboard backlight and a short haptic pulse confirmed on the handset.
- [ ] Pair an owned accessory when needed. Test keyboard input, reconnect
  and remove it. Check A2DP media and HFP microphone
  separately, including returning to the speaker. Decide on automatic
  activation only after repeated boots and Wi-Fi coexistence.
- [x] Use Func1 for primary click and dragging and Func2 for secondary
  click. The short power press worked again. See the
  [side buttons](graphics.md#physical-pointer-buttons) for the
  split between GPIO and [MT6363 key interrupts](graphics.md#mt6363-key-interrupts).
  Verify power-key wake independently before enabling automatic sleep.
- [ ] Exercise all key rows, Alt/Sym/Shift, shortcuts, volume, power,
  touchpad disable, screen multitouch and side keys. Verify lock, unlock
  and blanking with native DRM. The previous simpledrm option requires
  restoring an older boot image.

## 2. Audio inputs and sensors

- [x] [Internal microphone probe](graphics.md#internal-microphone-probe).
  Both ALSA channels had a signal. All route settings were restored.
- [x] [Desktop input](graphics.md#optional-desktop-input). Checked UCM,
  PipeWire stereo capture, digital silence when muted and idle power-down.
- [x] A fresh login kept input muted and the speaker at its prior level.
- [ ] Verify the physical microphone mapping and receiver.
  Verify routing, mute, idle amplifier shutdown and return to media.
  Record only with consent. Check digital USB audio and headset buttons
  separately from any analog accessory mode. Test USB data and charging
  again after detaching. USB audio is modular in the current config.
- [ ] Verify the SCP firmware, calibration, timestamps and individual
  channels for acceleration, gyro, compass, ambient light and proximity. Confirm orientation and near/far events through
  `iio-sensor-proxy` where supported. Test automatic brightness and
  call blanking last, retaining manual controls. Check for other channels
  before assuming a missing driver.

### Sensor preflight

Run [the source preflight](../tools/titan2_sensors.py) with
`python3 -IB tools/titan2_sensors.py NATIVE_DTB SENSOR_DTSI KERNEL_CONFIG`.
It needs dtc and fdtget, and discards the temporary merged tree.

The [SCP include](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-sensors.dtsi)
was merged offline into a decompiled native Bluetooth DTB using the
GIC SPI and level-high constants. One `mediatek,scp` node remained.
The old `/scp` and new `/scp@1c400000` matched byte for byte on
`compatible`, `scp-sram-size`, `secure-dump`, `secure-dump-size`,
`scp-protect`, `scp-mem-tbl` and `memorydump`.

Before the update, the live tree showed one non-reusable, page-aligned
`no-map` SCP region of 18,644,992 bytes. The 12 table entries totalled
3,676,928 bytes. Substituting the 14,843,904-byte secure dump for entry
zero brings the total to 18,520,832 bytes without SAP. All table
alignment fields were zero. The region fit in the SCP remap window.
This calculation checks the layout only. The GICv3 parent used four cells.
None of the 53 parsed GIC interrupt records on enabled nodes used SPI
516 through 522. This checks the device tree only. Firmware behavior
and runtime interrupt delivery need separate verification.

**The combined SCP build rebooted repeatedly on the handset. Do not flash it.**
Use `TINUX_SENSORS=1` only to reproduce the failed experiment in the
offline ARM64 guest with the [native Bluetooth build](network.md#manual-bluetooth-candidate).
The only Kconfig changes
were MTK_MBOX, RPMSG_MTK_MBOX, MTK_TINYSYS_IPI, MTK_TINYSYS_SCP_SUPPORT,
MTK_SENSOR_SUPPORT, MTK_SENSORHUB and MTK_SENSORHUB_IIO from modular to
built-in. Keep the module lock and the bootloader's SCP clock policy.
Pass `--candidate NEW_DTB NEW_CONFIG` to the preflight to check the
full sorted tree and exact config delta. Run the check twice, comparing
the two compiler outputs first and then both final menu trees.

The separate two-entry candidate passed nine encrypted guest cases.
The only change to the disk initramfs extension was the new config
digest. USB Rescue, the menu and the timeout were unchanged. These
guests do not exercise the MediaTek coprocessor, firmware handoff or IRQs.

On hardware Fastboot accepted the image. The owner then observed repeated
reboots and the host never obtained an SSH session. We returned through
physical Fastboot and wrote back the previous verified Bluetooth image
on `boot_a`. No calibration settings or other partitions were targeted.
The public menu builder accepts only the working Bluetooth kernel and DTB
for that profile. The failed sensor profile is excluded.

The menu counted down on each attempt. The owner saw the reset before
the first `UFS_OK` marker. That observation does not identify the failing
driver. There was no intervening system journal boot or new pstore dump.
The older console record cannot establish a watchdog reset in this trial.

After recovery the live GNU build ID matched the previous Bluetooth
kernel and excluded the experimental kernel. The original SCP node,
module lock, encrypted root, 8 GiB swap, panel, Wi-Fi, SSH, audio card
and desktop login were verified. The failed unit list was empty.
Microphone mute persisted across the reboot. Keep the sensor drivers
modular on the working system.

#### Checking initialization order offline

The pinned [transceiver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/sensorhub/sensorhub/transceiver.c)
uses `module_init`, which runs at level 6 for built-ins. The
[SCP provider](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/scp/scp_helper.c)
uses `device_initcall_sync` at level 6s. The consumer can run first.
[The IPI implementation](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk_tinysys_ipi.c)
rejects registration when the provider has not initialized. The
[consumer](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/sensorhub/sensorhub/ipi_comm.c)
logs those errors and still returns success.

The failed image reproduced this ordering in a diskless QEMU ARM64
guest. Both IPI 30 and 32 registrations returned −1, the transceiver
returned 0, and the IIO bridge ran before SCP initialization. A missing
ready acknowledgement can schedule an SCP watchdog action after five
seconds in [ready.c](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/sensorhub/sensorhub/ready.c).
The experiment cannot link this coprocessor action to the phone reset.

Use [the order test](../tests/sensor_init.py) with a private ARM64 kernel
and the expected SHA-256 from its verified build log. The invocation
`python3 -IB tests/sensor_init.py Image.gz "$DIGEST" --accel hvf` uses
Apple's hypervisor. Use `kvm` on a compatible Linux host or `tcg` for
software emulation. The VM has no devices from the phone, network, disk
or initramfs. It intentionally stops at the root mount attempt, after
driver initialization. The test checks for that exact stop, earlier
errors, initialization order and the missing-provider return code.
The failed combined kernel must fail this test.

For the controlled comparison, in an unprivileged, disposable ARM64
guest run `sh tests/sensor_order.sh "$SOURCE"` once on the unmodified
pinned kernel sources before the sensor experiment build. The [experiment](../tests/sensor_order.sh)
only adjusts two pinned files. It delays the transceiver and IIO bridge
until after SCP initialization and checks for an initialized provider
before allocating transceiver resources. Never flash either test image.

Both builds produced identical board DTBs and kernel configurations.
QEMU supplied its own virt device tree at runtime. The order test
rejected the original kernel and passed the comparison kernel.
In the latter, SCP reported that it was disabled, the transceiver
returned `-ENODEV` without trying to register either IPI and the IIO
bridge initialized last. No handset image was packaged for this build.
This result covers only the missing-provider path.

#### Isolating the sensor provider

Use `TINUX_SENSORS=provider` in the same isolated build with
`TINUX_BOOT_PROBES=0`. It builds in only the mailbox, RPMsg mailbox,
IPI and SCP options. The manager, transceiver and IIO bridge remain
modular. Do not load them. This kernel is for a diskless guest only.
Never package it as a phone update.

Use `--provider-only` with both the [tree comparison](../tools/titan2_sensors.py)
and [guest check](../tests/sensor_init.py). Compare against the working
Bluetooth configuration and raw board tree. The combined and isolated
experiments must have identical DTBs. Require the SCP disabled marker
in the virt guest and reject any client initcall or attempted sensor
IPI registration. The isolated guest passed. Its DTB matched the
combined experiment byte for byte. All three guarded menu profiles
rejected all three sensor kernels. This checks isolation with no
physical SCP.

The pinned [provider](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/scp/scp_helper.c)
sets `scp_enable` when reading `core-0`, before setting up the
mailboxes and mapping reserved memory. It can continue after a mailbox
probe or IPI registration error. Successful platform driver registration
does not prove that a device probe succeeded. Track each prerequisite
separately and require a firmware ready event before starting clients.
The observed reset has no confirmed cause.

The working handset registered ramoops at about 34 ms with a 256 KiB
console and 4 KiB records. After a subsequent Fastboot update the
archive still contained only an older console and no evidence of the
sensor reset. Registration alone does not demonstrate retention across
a reset. Before another hardware trial, establish an early log channel.
Initialization order alone cannot guarantee that the firmware is ready.

On a future supervised boot verify `/dev/hf_manager`, then look
for `hub-accel`, `hub-gyro`, `hub-magn`, `hub-light` and `hub-prox`
individually. The [IIO bridge](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/sensorhub/iio/mtk-hf-iio.c#L492-L537)
can stop retrying when just one sensor appears. Wait for initialization,
check each channel's actual samples, and defer writing calibration.

#### Testing module loading without a device

The [reference installation](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/netroot/install.d/titan2-sensors.sh)
loads modules. Tinux locks module insertion before entering Debian.
Keep that lock. In the offline [IR build](#infrared-transmitter), leave
`TINUX_SENSORS` unset. Repeat Kbuild with the same source, output
directory, LLVM 21 and reproducible build environment, using these targets.

```text
drivers/soc/mediatek/mtk-mbox.ko
drivers/rpmsg/mtk_rpmsg_mbox.ko
drivers/soc/mediatek/mtk_tinysys_ipi.ko
drivers/soc/mediatek/scp/scp.ko
drivers/soc/mediatek/sensorhub/core/hf_manager.ko
drivers/soc/mediatek/sensorhub/sensorhub/sensorhub.ko
drivers/soc/mediatek/sensorhub/iio/mtk-hf-iio.ko
```

The seven targets compiled. The kernel matched the IR reference byte
for byte. Place the unstripped files by basename alongside `Image.gz`.
Use the private synthetic `guest` from the [encrypted QEMU test](encryption.md#reproduce-the-guest-checks).

```sh
python3 -IB tests/sensor_modules.py "$BUILD" "$GUEST" --accel hvf
```

The [probe](../tests/sensor_modules.py) verifies the kernel and four module
digests, uses a virtual initramfs and attaches no storage or network.
It loaded the first four modules in order, checked sysfs, closed the
module lock and shut down. The SCP module returned success with
`[SCP] scp disabled!!` on virt. No clients were loaded. Stop at this
point on any missing ready event. The test cannot exercise the SCP
firmware, memory or interrupts. Keep all seven files off the handset.

## 3. Cellular and positioning

- [x] Build the [matching daemon and plugin](network.md#arm64-plugin-baseline)
  on Debian 13 ARM64 and exercise simulated modem and port behavior.
- [x] Check the LK header and reserved regions on the UFS profile.
  Prepare a [passive probe](network.md#passive-modem-probe) offline.
- [x] Verify the probe on the handset. The driver remained `lk-owned`
  across a [timed battery wake](power.md#passive-ccci-sleep-result).
  No data channel, modem power command or SIM operation was used.
- [x] Check [factory CCCI and UFS module linkage](network.md#modem-power-and-ufs)
  offline. Live reference clock calibration remains unimplemented.
- [x] Verify [RAM storage protection](ram-window.md#handset-control-result)
  without switching modem power.
- [x] Check the [CCIF buffers and clock references](network.md#passive-ccif-preflight)
  on the restored handset. Replay the [first handoff](network.md#offline-first-handoff)
  on synthetic devices. Only the passive checks ran on the phone.
- [x] Exercise [late UFS failure cleanup](network.md#partial-handoff-recovery)
  and [calibration request lifetime](network.md#calibration-request-lifetime)
  offline. The isolated trial cannot acknowledge an RPC or restart the modem.
- [x] Check [factory clock logging](network.md#ccif-clock-return-values) and
  [UFS cancellation](network.md#ufs-runtime-pm-and-cancellation) with real
  kernel locks and queues on synthetic devices.
- [x] Confirm [five UFS runtime PM links](network.md#handset-ufs-power-topology)
  on the handset and exercise [WLUN admission](network.md#active-wlun-admission)
  with synthetic devices and clock registers.
- [ ] Establish clock return semantics, live WLUN lifetime, stable clock
  ownership and recovery for a stuck queue. The drain loop timeout does
  not bound waiting for locks. Keep live takeover disabled.
- [x] Compare [recovered boot markers](ram-window.md#checking-for-a-reset-after-recovery),
  require APU readiness in the RAM test and exercise both
  [runtime PM calls](network.md#runtime-pm-versus-modem-power) in isolation.
- [x] Verify the [revised RAM guard](ram-window.md#handset-guard-after-apu-initialization)
  on the handset and compare the restored partition against both copies.
  Both clock-off counters and `deepest` stayed at zero.
- [x] Replay [domain attach through READY and suspend](network.md#replaying-ready-and-system-sleep)
  offline. Exercise [genpd wake routing](network.md#keeping-the-modem-domain-on-during-sleep)
  with a synthetic provider on one and four ARM64 virtual CPUs.
- [x] Match the passive interrupt map and wakeup setting on the phone.
  Exercise [the MD provider with the storage owner](network.md#testing-serlks-md-power-callbacks-with-the-storage-owner)
  in a diskless kernel with protection and ACK timeouts.
- [x] Build the [passive LK check](ram-window.md#observing-lk-power-without-taking-ownership) and test missing,
  partial and changed samples without switching modem power.
- [x] Confirm the [LK fields before and after suspend](ram-window.md#handset-lk-status-comparison)
  on the phone with no domain attachment. Both clock-off counters stayed zero.
- [x] Compare [MD isolation failures](network.md#checking-md-isolation-before-changing-power)
  with the pinned provider in diskless KUnit. Keep the change out of phone builds.
- [x] Exercise [CCCI and the MD provider together](network.md#joining-ccci-to-the-provider-test)
  in KUnit with simulated firmware and a synchronous completion check.
- [x] [Exercise the pinned UFS release sequence](network.md#joining-modem-shutdown-to-ufs-release)
  during a protected shutdown with synthetic devices and late failures.
- [x] [Check FS and RPC readiness](network.md#checking-the-helpers-before-modem-startup)
  with synthetic ports and a calibration container on ARM64.
- [x] Exercise [calibration packets](network.md#calibration-packets-and-ambiguous-delivery)
  with one UFS owner across requests and a lost response in a diskless guest.
- [x] Measure [which requests count](power.md#passive-debian-entry-votes-on-the-handset)
  and compare the three firmware constraints during an installed sleep.
- [x] [Delay transport and READY](network.md#release-the-clock-before-publishing-ready)
  in the offline first-start replay. Reject faults at five provider checks.
- [x] Run the [first-start replay](network.md#first-start-under-one-ufs-owner)
  with the kernel PM callbacks and one storage owner in diskless KUnit.
- [x] [Exercise in-flight sends and late IRQs](network.md#draining-ccci-after-a-fault)
  at startup and in the READY fault worker in diskless KUnit.
- [x] [Delay the first shared writes](network.md#delaying-shared-queue-writes)
  in diskless KUnit and verify refusals without a simulated peer drain.
- [x] Check [shared requesters and gate decoding](power.md#separating-clock-and-vcore-requesters)
  against the pinned LPM code offline.
- [x] Match [gates, power domains and BL31](power.md#clock-and-power-evidence-from-the-passive-handset)
  to the latest platform pair on the same boot.
- [ ] Check the MFG0 status discrepancy independently before using it
  as evidence of GPU residency.
- [x] [Inject completed writes between checks](network.md#a-peer-write-between-two-checks)
  in both rings and the CCB header, including a write that restores
  the original value. Only the diskless model provides exclusion.
- [x] Match [MD and APU handshakes, oscillator votes and PLLs](power.md#modem-and-apu-handshakes-on-the-passive-handset)
  to the same passive suspend on the handset.
- [x] Check [MD bus protection writes and enable levels](network.md#checking-the-request-behind-each-protection-ack)
  separately from the ACK in both directions in diskless KUnit.
- [ ] Check peer activity, device removal and failure recovery with
  storage still held. Keep the board driver passive.
- [x] Compare [all 15 LPM defaults](power.md#passive-profile-and-platform-readback)
  on the passive handset and recover the platform pair.
- [x] Obtain [per-CPU deltas](power.md#paired-cpu-and-firmware-sleep-on-the-passive-handset)
  in the same 17.878 s interval as the MCUSYS and SPM evidence.
- [x] Check [CCB reservations and header writes](network.md#preparing-ccb-control-headers-before-handoff).
  The phone supplied sizes only. All writes used simulated buffers.
- [x] Check [local exception work at FSM exit](network.md#closing-exception-work-at-driver-exit)
  in the diskless transport fixture.
- [ ] Verify physical wake routing before relying on incoming calls.
- [ ] Require independent transition evidence and recovery after partial
  protection. The [shutdown attempt](ram-window.md#handset-shutdown-attempt)
  remains inconclusive. Keep that profile excluded from board builds.
- [ ] Prepare an installable version with upgrade and removal tests.
  Check CCCI, DPMAIF, power,
  SIM wiring and calibration storage. Review [radio exposure during
  boot](network.md#separating-modem-boot-from-registration) first.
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

### Offline modem replay

In the same type of [offline Debian ARM64 guest](network.md#arm64-plugin-baseline),
use an unprivileged account with `build-essential`, `libasound2-dev`,
`libsystemd0` and `python3`. Pass the [pinned source archive](https://codeload.github.com/Serlk/titan2-tools/tar.gz/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2)
to `sh tests/radio_replay.sh "$ARCHIVE"`. The [test](../tests/radio_replay.sh)
uses synthetic data. AddressSanitizer and UndefinedBehaviorSanitizer
builds reported zero failures across 6,941 filesystem checks, 810 RPC
checks and 342 speech checks.

For the storage and RPC subset, run
`sh tests/radio_replay.sh --modem-only "$ARCHIVE"` without ALSA headers.
This run repeated all 6,941 filesystem and 810 RPC checks and passed
20 [overlay checks](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/netroot/tests/test-t2-modem-nvcheck.sh)
on synthetic files. The overlay suite also runs by default. BusyBox
adds an optional 21st check. The fixture covers unchanged, missing
and altered records as well as bounded quarantine. Keep it in
disposable storage. Running the actual pre-start tool on live data
can move records or prune old quarantines.

The [file server](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/ccci-fsd/README.md#sandbox-layout)
maps the Z and V drives to `nvdata/md` and `nvdata/md_cmn`.
The [RPC server](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/ccci-rpcd/README.md)
also needs matching DRDI data from the modem container. A successful
overlay test cannot confirm calibration correctness or server readiness.
These synthetic tests use no SIM, calibration data, audio device or
carrier. They do not establish voice service.

Keep any private backup checks separate from this test. In an offline
guest, attach one image read-only at a time without mounting it. Compare
both copies of each partition against their original recorded hashes.
For NVDATA, use filesystem metadata to check the two mapped directories
and the type and length of the
[reference record](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/netroot/t2-modem-nvcheck).
The expected layout has a 192-byte header and two 1,120-byte records.
Keep only local pass or fail flags. Never pass the backups to the
quarantine tool. Matching copies and a plausible length cannot establish
that the capture was coherent or that a modem can use it.

The worldwide V01.00.14 vendor boot tree with its DTBO overlay agrees
with the [modem include](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-modem.dtsi)
on SIM detection GPIOs 46/47, SIM signals 83–88, band GPIOs 186/187 and
the two active-low sockets with 10 ms debounce. The modem ADC is
MT6363 channel `0x313`. The board ID uses `0x317`. Do not substitute
a reference phone's raw ADC reading for a local measurement. Check
automatic probing by ModemManager before exposing a live port.

## 4. Sleep, power and networking

- [ ] Measure idle drain with controlled screen, radios and time windows.
  Distinguish PD negotiation from measured net charge at lower battery
  levels. Check temperature, USB peripheral and host roles, cable changes
  and charging after a reboot. Retain existing charge limits.
- [x] [Short battery s2idle](power.md#battery-suspend-and-wake) after a
  cold start. RTC and power-key wake each passed once. The lock screen,
  input, storage mounts and SSH were checked after resume.
- [x] [SSPM and SCMI](power.md#sspm-and-scmi) initialized. Verified firmware
  acceptance and time synchronization through a timed suspend on battery.
  The 26 MHz and Vcore off counters stayed at zero.
- [x] The [MCUPM time base](power.md#mcupm-time-base) survived an RTC
  wake. The revised kernel also handled the absent init register.
- [x] [UFS controller retention](power.md#ufs-retention-trial) passed
  direct readback before unlock and one short RTC wake with no storage
  errors. The entry-time UFS clock blocker cleared.
- [ ] Compare [modem requests](power.md#next-sleep-comparison) against
  the previous sleep. Separate LK handoff, Linux probe and modem power.
  Neither the 26 MHz clock nor Vcore has switched off yet.
- [ ] Keep automatic suspend off. Investigate [sleep depth](power.md#sleep-depth)
  and repeat wake checks before longer tests. Check charger and audio
  after resume. Repeat with Bluetooth and modem separately. Check calls
  and application alarms before enabling any sleep policy.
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
- [x] Check [onboard IR registration](#infrared-transmitter) and LIRC
  transmission capabilities without sending a signal.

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

### Infrared transmitter

Build the [USB handover profile](power.md#usb-host-disconnect) with `TINUX_IR=1` and add
`--infrared` to the existing `--otg-handover --boot-probes --bluetooth --native`
menu arguments. RC core and PWM IR TX move from modules to built-ins.
The compiled board tree is unchanged. The [validator](../tools/titan2_ir.py)
checks PWM1 on GPIO20 for IR and PWM2 on GPIO21 for the keyboard light.
Keep shared supply control and device permissions unchanged.

All nine encrypted guest scenarios passed. On the phone only `boot_a`
changed. The expected kernel booted into the native desktop with the
two-entry menu, Wi-Fi SSH, module lock and no kernel errors. On this
build `sudo python3 -IB tools/titan2_ir.py` opened the matching LIRC
character device read-only and queried [LIRC_GET_FEATURES](https://docs.kernel.org/userspace-api/media/rc/lirc-get-features.html).
The bound `pwm-ir-tx` driver reported `0x302` for pulse transmission,
carrier and duty cycle control. No pulses were sent. The [PWM driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/media/rc/pwm-ir-tx.c#L146-L182)
warns that a sleeping PWM controller can affect timing. Verify actual
output and timing with a receiver before claiming remote control.

### Camera and GNSS compile check

Use separate disposable copies of the [kernel base](https://github.com/Serlk/titan2-linux/tree/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027).
Apply the numbered `kernel/patches/*.patch` in order from each pinned
source. Both individual series and both concatenation orders applied
cleanly. The two combined trees had the same Git tree ID
`8afe06f330540a3a6f209174f38f35473959aef0`.

| Series | Patches | Compiled in the combined tree |
| --- | ---: | --- |
| [Camera](https://github.com/Serlk/titan2-camera/tree/9ef92f24ab1f402a664c2c0efa86a06c8763099f/kernel) | 35 | CAMSV, SENINF, IMX766, HI847, S5KGD1SP, DW9714, DW9719 |
| [GNSS](https://github.com/Serlk/titan2-gnss/tree/f61c9d4b55e56aab31e3dd68359baad50bb7e047/kernel) | 3 | MTK GPS data link |

In an offline ARM64 build guest, run the [object test](../tests/peripherals_arm64.sh)
as an unprivileged user from outside the combined source tree.

```sh
sh tests/peripherals_arm64.sh "$SOURCE" "$IR_CONFIG" "$FRESH_OUTPUT"
```

All eleven objects compiled with LLVM 21. The test excludes bundled
firmware, userspace regulator switches, experimental VCP and RAW replay.
It does not link a module, select a board DTB, probe hardware, open a
camera or locate the phone. Review supply sequencing, board-specific
memory reservations and the GNSS vendor dependencies before integration.

### Board identification before powering peripherals

The .14 vendor tree describes multiple options. It cannot identify
the fitted parts by itself.

- DSI1 panel candidate `panel21@0` lists reset GPIO30, VCI GPIO77,
  VDDIO GPIO82 and a 2.8 V enable on GPIO35. The alternative panel
  description does not identify the controller on this phone.
- Both THN31 at `0x28` and ST21NFC at `0x08` appear in the tree.
  Both use IRQ GPIO2. THN31 VEN also references GPIO35. Confirm the
  fitted controller and supply wiring before driving this pin, probing
  the I²C bus or attempting to power the secondary display.
- The FocalTech fingerprint description uses SPI controller
  `0x11011000`, chip select 0, up to 6 MHz and IRQ GPIO18. This
  does not establish a working trusted execution environment.

## Keeping the list current

At each handoff, link the test notes, mark the last proven operation,
state the next missing observation and name the known working fallback.
Repeat the [initial inventory](system-audit.md) after kernel updates.
Reconcile unbound devices, deferred probes, missing firmware and private
dependencies against this list. Add newly identified parts here.
