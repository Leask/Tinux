# Tinux

[繁體中文](README.zh-Hant.md) · [Handoff](docs/handoff.md) · [Driver roadmap](docs/drivers.md) · [Run the checks](docs/getting-started.md) · [Hardware results](docs/usb.md#handset-terminal-results) · [Recovery](docs/recovery.md)

**Native Debian on the Unihertz Titan 2, starting with the physical keyboard.**
On a standard Titan 2 we booted Debian 13 (trixie, arm64) from encrypted
internal storage. The operator unlocked the disk with the phone's keyboard,
logged in locally and confirmed `hostname`, `id` and `sudo id` on the
square display. Android userspace stayed out of the boot path.

**Experimental.** On the standard Titan 2, the encrypted installer
reported completion on internal storage. It repurposes Android
`userdata` and replaces `boot_a`. The tested Fastboot rejected RAM-only
boot. Losing Fastboot access could leave the phone unusable. Only source
and test procedures are distributed.

**Resuming the project?** Start with the [handoff](docs/handoff.md).
The permanent menu offers Debian and USB Rescue. The hostname is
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

The [encrypted installer](docs/encryption.md#hardware-boundary) displayed
`TINUX_INSTALL_OK` on this phone. After a physical return to Fastboot,
the host wrote the matching Debian and USB Rescue menu to `boot_a`.
Restoring the original Android boot image cannot undo the change to
`userdata`.

The restore covered one partition. Whole-device recovery and booting Android
through the experimental menu remain unverified. The installed system
passed a [cold boot on battery](docs/power.md#cold-boot-on-battery)
and a later one with the IRQ-only kernel.
A separate [QEMU replay](docs/bringup.md) of the stock Android
path reached first-stage init and then panicked in a vendor module.

## USB terminal

The Mac reached a normal Debian shell on `ttyGS0` after a boot-only
update. With the updated disk menu, unlock Debian on the phone and run
`sudo /run/usb` to allow normal serial login from a trusted computer.
It starts off on every boot. Always log out and run `sudo /run/usb off`
locally before changing hosts. [Setup and safety](docs/usb-login.md)
cover the plaintext connection and the offline update for an existing
encrypted installation.

## Disk boot time

On the installed Titan 2, the [GPT reader update](docs/encryption.md#delay-before-the-disk-passphrase)
reduced one observed boot from 107.24 s to 17.26 s. Both totals include
manual disk unlock. The updated partition and GPT checks took 0.188 s
with all five comparisons enabled.

## SELinux on the installed phone

The [permissive rollout](docs/selinux.md) added the Debian default
policy and auditd to the running encrypted system. After reboot the
operator no longer saw the policy warning between unlock and login.
The base installer is unchanged. Enforcement remains untested.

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

The [installed-system audit](docs/system-audit.md) covers the console,
package checks, expected runtime files and driver gaps. On encrypted
Debian, the [power trials](docs/power.md#cpu-scaling-trial) verified the
battery gauge, 23 SoC temperature zones and two CPU frequency policies
using `schedutil`. All twelve CPU zones have passive cooling links.
The phone supports
[direct restarts into stock Fastboot](docs/usb-login.md#restart-directly-into-stock-fastboot)
with the cable connected.

[Wi-Fi and single-key SSH](docs/network.md) started automatically after
disk unlock with USB login off. DNS, clock synchronization and signed
APT refresh passed. The first Wi-Fi build had a firmware timeout.
The [revised build](docs/network.md#physical-result-with-the-change)
completed one warm boot without it.

[Bluetooth](docs/network.md#bluetooth-on-the-native-display-build)
passed manual bring-up, LE and Classic discovery with Wi-Fi SSH traffic.
Pairing, headset audio and automatic startup remain unverified. The
[passive modem probe](docs/network.md#passive-modem-probe) verified
the bootloader handoff and one RTC wake. A separate [RAM shutdown
trial](docs/ram-window.md#handset-shutdown-attempt) has no confirmed outcome.
The passive build was restored. Keep the shutdown image off hardware.
A [read-only CCIF check](docs/network.md#passive-ccif-preflight) passed.
[First-handoff recovery](docs/network.md#partial-handoff-recovery) and
[calibration tests](docs/network.md#calibration-request-lifetime) ran
offline. [Kernel tests](docs/network.md#ufs-runtime-pm-and-cancellation)
reproduced a child resume inside the idle window and exercised active
queue handling on synthetic devices. The handset has [five UFS runtime
PM links](docs/network.md#handset-ufs-power-topology). WLUN removal tests
remain offline. The [revised RAM guard](docs/ram-window.md#handset-guard-after-apu-initialization)
waited for APU deep idle and passed both UFS readbacks on the handset.
During 18.747 seconds of sleep, the 26 MHz and Vcore off-time counters
both stayed at zero.
The [offline power handoff replay](docs/network.md#replaying-ready-and-system-sleep)
now covers modem startup through READY, wake interrupts and two sleep
cycles. The handset still leaves modem power under bootloader control.
The passive interrupt map matched on the phone. [Provider tests](docs/network.md#testing-serlks-md-power-callbacks-with-the-storage-owner)
showed that a successful Linux PM return can hide a protection timeout.
The [RAM observer](docs/ram-window.md#observing-lk-power-without-taking-ownership)
checks both sides of sleep without taking modem ownership.
The [handset comparison](docs/ram-window.md#handset-lk-status-comparison)
found the same state before and after 19.619 seconds of sleep. Both
clock-off counters remained zero.
The [passive attachment trial](docs/ram-window.md#passive-attachment-on-the-handset)
passed both storage checks on the phone. Both counters were still zero
after 19.151 seconds. The two-entry probe was restored and verified.
The [UFS release test](docs/network.md#joining-modem-shutdown-to-ufs-release)
and [modem helper checks](docs/network.md#checking-the-helpers-before-modem-startup)
passed in isolated ARM64 guests. An [installed suspend](docs/power.md#passive-debian-entry-votes-on-the-handset)
lasted 13.587 s in MCUSYS with no 26 MHz or Vcore off time.
A second [platform reading](docs/power.md#passive-profile-and-platform-readback)
reported 17.982 s with both off counters still zero. Per-CPU changes
could not be recovered. The [same-boot clock report](docs/power.md#clock-and-power-evidence-from-the-passive-handset)
matched ten named gates at entry. Their effect on sleep remains open.
A [later 17.878 s interval](docs/power.md#paired-cpu-and-firmware-sleep-on-the-passive-handset)
captured state 5 callbacks on all eight CPUs. Both off times stayed zero.
[Handshake records](docs/power.md#modem-and-apu-handshakes-on-the-passive-handset)
showed the AP clock request clear and four MD oscillator requests
at both boundaries. [Offline fault tests](docs/network.md#checking-the-request-behind-each-protection-ack)
caught failed bus protection writes even when the status matched.

In a [passive RAM trial](docs/ram-window.md#handset-result-with-paired-clock-requests),
all five modem-side clock channels asserted FPM at both suspend
boundaries. The UFS channel was clear. Both storage checks passed, but
the 26 MHz and Vcore off counters stayed at zero. The modem sleep record
was unusable and the bootloader still owns the modem.
A [follow-up attempt](docs/ram-window.md#handset-attempt-with-separate-sleep-record-states)
yielded no readable result. The two-entry image was restored and verified.

The [offline handoff](docs/network.md#release-the-clock-before-publishing-ready)
checks modem power and the CCIF clock reply before reporting READY.
The [joint kernel test](docs/network.md#first-start-under-one-ufs-owner)
uses synthetic storage and modem hardware. It now
[delays shared queue writes](docs/network.md#delaying-shared-queue-writes)
until the simulated peer has stopped. [CCB headers](docs/network.md#preparing-ccb-control-headers-before-handoff)
were checked in the same diskless test. The [transport
test](docs/network.md#draining-ccci-after-a-fault) reproduced a late packet
and blocked it in the offline candidate. Cellular service remains untested.
The [diskless Serlk replay](docs/network.md#diskless-serlk-modem-replay)
runs both helpers during a simulated modem handshake and suspend cycle.
Its kernel omits UFS. The replay accepts only virtual hardware.
A separate [attended modem trial](docs/network.md#attended-diskless-modem-handoff)
keeps USB Rescue available while the normal Debian entry is temporarily absent.
The [first attempt](docs/network.md#first-attended-boot-and-recovery)
stopped on a kernel fault before USB transfer. The restored boot partition
matched its backup. A second trial also stopped before transfer.
The [USB checks](docs/network.md#reusing-the-usb-lab) repeated in the
virtual harness. The third build restarted on the phone before a USB
handshake. The [isolated lab tree](docs/network.md#isolating-the-combo-chip)
keeps Wi-Fi and Bluetooth out of the experiment. That boot exposed
a Python startup panic. A [static launcher](docs/network.md#starting-pid-1-before-the-kernel-rng-is-ready)
waits for the kernel RNG and passed the delayed-start test in QEMU.
The [two-pass check](docs/network.md#first-two-pass-return-on-the-handset)
returned the handset to Fastboot automatically. A reboot of that same
lab reached [modem READY](docs/network.md#first-ready-on-the-handset).
A PLL guard refused suspend. The stable boot partition was restored
and read back. A [second trial](docs/network.md#first-result-on-the-original-cable)
returned the blocking clock over USB. The video encoder selector
`venc_sel` held `univpll_d5`. On the [next run](docs/network.md#preserving-a-cold-ven0)
the encoder domain stayed off through preflight. The guard reported
`univpll_d4` and refused suspend again. A [follow-up trace](docs/network.md#the-multimedia-infrastructure-clock)
located an extra reference at `top_mminfra_sel` and found D5 inactive.
The [three-domain check](docs/network.md#reporting-a-blocked-domain)
then stopped before transfer. A [cable-only follow-up](docs/network.md#cable-only-policy-result)
showed that only MM_PROC_DORMANT was active in Linux. The phone
returned to Fastboot automatically. Both full reads of the restored
boot partition matched the stable image.
The [audio-node check](docs/network.md#provider-sync-on-the-handset)
allowed all three idle domains to switch off. The following RAM trial
restarted after unplugging without a verified sleep result.
The [platform test](docs/network.md#platform-test-on-the-handset)
then completed device suspend and resume with CPU sleep excluded.
A [separate control](docs/network.md#restart-after-unplugging-without-modem-startup)
also restarted after unplugging with no modem start or transfer.
The [CPU idle comparison](docs/network.md#cpu-idle-on-the-handset)
returned after 19.026 s with both off-time counters at zero.
The [active comparison](docs/network.md#ready-across-cpu-idle-on-the-handset)
kept the modem READY across 19.018 s of CPU idle. The modem sleep
duration was unavailable. Deep sleep and cellular service remain unverified.
The [UFS idle control](docs/power.md#passive-ufs-idle-control)
passed on the phone in 19.249 s. The five GPT checks matched before
and after. Neither boundary showed a UFS 26 MHz request. The MD
request remained and both off-time counters stayed at zero.
The [matched system suspend](docs/power.md#ufs-system-suspend-comparison)
restarted after unplugging. No timed result was recovered. The
subsequent tethered SPM probe returned the usual boot value `0.1`.
The [platform check](docs/power.md#ufs-platform-check-on-the-handset)
returned before CPU sleep with both GPT comparisons verified and all
eight sampled domains off at entry. Deep sleep remains unverified.
The [serial callback test](docs/power.md#serial-device-callbacks-and-the-cpu-handoff)
also restarted after unplugging. No CPU or firmware result came back.
The [wired probe](docs/power.md#wired-cpu-handoff-probe) found the GPU
domain on without a driver and returned to Fastboot. The [Panthor comparison](docs/power.md#panthor-and-ufs-on-the-handset)
returned through BL31 system suspend in 18.707 s. All eight CPUs
reported new state 5 entries and both GPT checks passed. The modem
remained with the bootloader. The 26 MHz and Vcore off times were zero.
A separate [diskless modem trial](docs/network.md#ready-across-system-suspend)
returned through the same BL31 path after 18.817 s. The modem stayed
READY across the interval. Its own sleep time was unavailable. Neither
off-time counter advanced, and UFS still requested 26 MHz at both checks.

The [combined sensor
hub trial](docs/drivers.md#sensor-preflight) rebooted repeatedly on hardware.
Keep the SCP sensor experiment out of installed builds.

The [side buttons](docs/graphics.md#physical-pointer-buttons) handled
left click, dragging and right click on the native desktop. The
[MT6363 interrupts](docs/graphics.md#mt6363-key-interrupts) for the upper
button and power key worked on the handset with the 20 ms poller
removed. The lower button uses GPIO.
With [tapping disabled](configs/20-pointer), the keyboard touchpad
retained motion and scrolling. [Two short battery sleeps](docs/power.md#battery-suspend-and-wake)
ended on an RTC alarm and a power press respectively. Neither reached
the deepest power state. [Short presses](docs/graphics.md#idle-and-lock-defaults)
now request suspend in the tested GNOME session. Automatic suspend
stays off. The [SSPM and MCUPM trials](docs/power.md#mcupm-time-base)
and the [UFS retention trial](docs/power.md#ufs-retention-trial) woke
on schedule. UFS passed readback before unlock and no longer blocked
the clock check. The deepest state still recorded zero time.

The [infrared driver](docs/drivers.md#infrared-transmitter) reported
pulse, carrier and duty cycle support on the phone. Emission and timing
remain untested. [Camera and GNSS](docs/drivers.md#camera-and-gnss-compile-check)
have only been checked offline.

The [Type-C trial](docs/power.md#handset-power-and-usb-results) enabled
Linux charger control on the Debian entry. The phone accepted 5 V from
a computer and negotiated 9 V from a PD adapter. It powered a working
USB keyboard and returned to the computer's serial login prompt.
The [5 V charge counter](docs/power.md#short-net-charge-check) rose by
2 mAh in 20 seconds. Sustained charging remains unverified.

The [graphics trial](docs/graphics.md) confirmed two simultaneous
touches on the main panel, keyboard touchpad events and visible backlight
control. That trial used simpledrm. With access to the render node, the
opt-in Mesa 26.3.3 build drew and read back a pixel on Mali-G615. Stock
Mesa 25.0.7 used llvmpipe.

The [native display boot](docs/graphics.md#verified-native-display-boot)
reached the GNOME Wayland desktop with MediaTek DRM driving the panel
and Panthor open in Shell. After a fresh login with GNOME's default
redraw settings, the owner confirmed the pointer left no black specks.
The [two-entry menu](docs/graphics.md#native-display-with-one-debian-entry)
keeps native Debian and USB Rescue. Retain the older simpledrm choice
in the paired fallback image on the host.

The encrypted root builder supplies a [200% scale default](docs/graphics.md#native-panel-scale)
for GDM and GNOME on the native panel. Both reported a 720 × 720 logical
layout on the test phone. User settings take precedence.

The [built-in speaker](docs/graphics.md#built-in-speaker-on-debian-13)
played direct ALSA test tones and media from Chrome on the GNOME desktop.
The [internal microphones](docs/graphics.md#internal-microphone-probe)
delivered stereo audio through ALSA and [PipeWire](docs/graphics.md#optional-desktop-input).
The optional desktop profile was tested with input muted before and
after a short capture. The receiver, headset and call audio remain unverified.

The [installed menu](docs/graphics.md#installed-boot-menu) starts Debian
after three seconds. Press a volume key during the countdown to stop it
and select another entry. The first confirm press during the countdown
also stops it. Disk unlock stays local. USB Rescue remains selectable.
The [USB PHY update](docs/power.md#single-registration-on-the-installed-kernel)
removed all seven duplicate registration errors while retaining both
consumers and their debugfs files.

[Debian GNOME 48](docs/graphics.md#debian-stable-desktop-preparation)
is installed on the test handset. [GDM password login](docs/graphics.md#installed-login-and-desktop-policy)
is the new default. Lock, unlock, logout, text fallback and keyring
unlock worked on the simpledrm system. The volume manager
ignores all internal UFS disks and partitions and the root mapping.

In an [isolated Wayland test](docs/graphics.md#wayland-compositor-and-gtk-on-the-handset)
on the handset, Mutter opened Panthor and a GTK 4 window reported
Mali-G615 on a virtual 1440 × 1440 monitor. A [local Shell trial](docs/graphics.md#physical-panel-results)
then showed the desktop on the built-in screen. The owner confirmed
typing. On that earlier simpledrm build, forcing full redraws cleared
black specks left by the pointer. The compositor opened Panthor and
loaded Mesa 26.3.3 on the physical seat.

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
