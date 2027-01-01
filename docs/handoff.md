# Tinux handoff

[繁體中文](handoff.zh-Hant.md) · [Host setup](getting-started.md) · [Recovery](recovery.md)

## Where to resume

The revised installer displayed `TINUX_INSTALL_OK` on the standard
Titan 2. The phone now has the paired Debian and USB Rescue menu on
`boot_a`. Preserve its private backup. A replacement from a different
installation will expect different volume identifiers. The one-use
permit is spent. Do not format again or boot Android with this layout.

The target is Debian 13 Stable (arm64) and a small device-specific layer.
One LUKS2 volume on `userdata` holds Btrfs `@` for the system and home,
and a sibling `@swap` with an 8 GiB swapfile. Keep the stock bootloader,
Fastboot, GPT and other partitions. Debian leaves Android partitions
unmounted. The default hostname is `Tinux`. The second menu entry is
USB RAM rescue. The [two-entry layout](graphics.md#native-display-with-one-debian-entry)
keeps simpledrm in a separate host-side rollback image.
GDM and GNOME are active on the test handset. Scheduled snapshots and
zram remain deferred. There is no Android entry or second Debian slot.

The [installer](encryption.md#correcting-input-before-installation) accepts 6–256 printable ASCII characters.
The initial passphrase sets up two independent credentials for LUKS and
the first sudo user. Changing one later does not update the other. Root
login stays locked. The [hostname check](encryption.md#default-hostname)
applies to the source image during installation. Installed users can rename
their machine.

On the first disk boot the operator unlocked the volume, logged in
locally, confirmed `Tinux` and UID 1000, then obtained UID 0 with
`sudo id`. Check [handset observations](encryption.md#completed-handset-installer)
before relying on the RAM console keyboard mapping.

A [manual USB login](usb-login.md) is available with the updated disk
menu. It is off at each boot. Preserve the original paired installation
and the updated disk menu separately. Check the former with its original
source revision. Never rerun the installer to refresh the USB helper.

On the next disk boot the [USB terminal](usb-login.md#handset-observations)
confirmed the encrypted root, both mounts, swap and zero failed units.
The charger parent and fuel gauge were both disabled at that point.
The subsequent gauge-only update is recorded below.

The installed system now has the [Debian SELinux policy](selinux.md)
in permissive mode. A new install still needs a separate policy rollout.
Check the PID 1 context after a normal boot and review audit events for
USB login and swap before testing enforcement in a disposable guest.
Preserve an independent rescue path. Keep raw audit data private.

The second disk-only update uses a
[dedicated GPT reader](encryption.md#delay-before-the-disk-passphrase)
and retains manual USB login. Preserve
the previous USB build and the original pair separately. A matching
`crypto.tar` now includes the ARM64 coreutils reader. Inspect older
archives with their original source revision. Do not apply the updater
again to an already updated menu.

Read the [installed system and driver audit](system-audit.md) before the
next trial. New logins use C.UTF-8. The working Debian entry includes
[SH366100, LVTS and CPU scaling](power.md#cpu-scaling-trial),
[revised Wi-Fi](network.md) and [Type-C support](power.md#handset-power-and-usb-results).
The phone now uses the [three-second menu](graphics.md#installed-boot-menu).
The [USB PHY fix](power.md#single-registration-on-the-installed-kernel)
is active. Preserve both copies of this image and the previous timed
GPU build for rollback. The Type-C build is the fallback without Panthor. The first Wi-Fi revision
reset the radio once during startup. The scaling build is the fallback
without Wi-Fi.

Local disk unlock starts Wi-Fi and key-only SSH automatically on the
enrolled system. Confirm the pinned SSH host key. Check that the MT7921
timeout has not returned. Keep all enrollment data private. The USB
login helper remains manual. [Direct Fastboot restarts](usb-login.md#restart-directly-into-stock-fastboot)
worked with USB attached. Keep physical recovery available and obtain
specific write approval before changing the active menu.

One running phone switched between computer power, a fixed 9 V PD
contract, a working USB keyboard and the original computer port. The
serial login prompt returned. Keep charging in suspend off. A short
measurement confirmed net gain on 5 V. Repeat with the PD adapter at a
lower charge level. Review the [USB PHY diagnostics](power.md#usb-phy-debugfs-diagnostics).
The phone passed a [battery-only cold boot](power.md#cold-boot-on-battery)
and another on the IRQ-only build. Standby drain, sustained charging and
end-to-end IPv6 still need testing.
Review the [graphics checks](graphics.md) before the GNOME trial. Keep
Debian Stable as the package source for GNOME and its dependencies.
The handset has the opt-in Mesa 26.3.3 runtime alongside 25.0.7.
The 26.3.3 pixel test used Mali-G615 when the process alone ran with
the render group. Verify the actual local seat and desktop renderer
separately. The operator confirmed automatic Debian selection and a
second boot with the timer stopped by a volume key. No display manager
was installed.

[GNOME desktop preparation](graphics.md#debian-stable-desktop-preparation)
added Shell 48.7 and GNOME Session from Stable. Text login and SSH
remain available. Keep UFS rules in place. Verify the active local
seat before launching a graphical session.

The [isolated Shell and GTK test](graphics.md#wayland-compositor-and-gtk-on-the-handset)
passed with a virtual Wayland output on the physical handset. In a
[local test](graphics.md#physical-panel-results), the owner saw Shell
and typed on the keyboard. Full redraws cleared the reported black
specks. The [GDM login cycle](graphics.md#installed-login-and-desktop-policy)
and return to tty1 passed. GDM is now the default. Keep automatic system
sleep off during standby testing. Do not infer suspend from DPMS.
The [former three-entry menu](graphics.md#native-display-with-a-simpledrm-fallback)
is available in the host backup. The current menu omits simpledrm.
The [native entry](graphics.md#verified-native-display-boot) reached the
desktop. A fresh login confirmed normal pointer rendering with the
four Mesa settings intact and no `CLUTTER_PAINT` override. Keep GNOME's
default redraw behavior on this path. Preserve both signed builds.
Review [driver gaps](graphics.md#driver-inventory-after-the-first-trial)
separately. Keep unsigned builds and device evidence private.

After the [first audio boot](graphics.md#first-audio-boot), the owner
confirmed [internal speaker playback](graphics.md#built-in-speaker-on-debian-13)
in Chrome. The temporary WirePlumber video-only override was removed.
Check the Titan2 UCM profile, the software mixer and both application
and sink mute states before adjusting gain. Pause playback before
changing profiles. Keep both the native display and audio boot images.
The [direct ALSA probe](graphics.md#internal-microphone-probe) measured
two input channels. The [optional desktop profile](graphics.md#optional-desktop-input)
also passed PipeWire mute and stereo capture checks. The speaker resumed
its previous software volume. The mute persisted through a reboot and
desktop login. Voice quality, duplex echo and telephony remain untested.

The [native panel profile](graphics.md#native-panel-scale) is installed
on the phone and included in new encrypted root builds. Both the real
GDM greeter and the returning desktop reported 200%. Keep the user's
display preferences separate. Use a fresh greeter to verify future changes.

Follow the [driver roadmap](drivers.md). The first guarded [Bluetooth build](network.md#bluetooth-on-the-native-display-build)
passed manual binding and both types of discovery with concurrent SSH.
The controller was powered down afterwards. The two-entry kernel
workaround removed both optional codec query warnings. See the
[failed sensor trial](drivers.md#sensor-preflight) before changing
the SCP configuration. The combined built-in profile caused repeated
reboots after the menu countdown and before the first `UFS_OK`.
The [offline test](drivers.md#checking-initialization-order-offline)
caught an initialization order error. We have no evidence tying that
error to the reset. Keep both experiments off the phone. Preserve the
three-entry image and its matching rescue material on the host. Pairing needs a known
accessory and separate consent. The [modem plugin baseline](network.md#arm64-plugin-baseline)
passed ten suites on a separate ARM64 guest. Cellular hardware stays
disabled on the phone.

The [IR build](drivers.md#infrared-transmitter) booted on the phone.
Keep the preceding two-entry USB handover image as the immediate fallback.
Do not infer optical output from LIRC registration. The
[module test](drivers.md#testing-module-loading-without-a-device),
[radio replay](drivers.md#offline-modem-replay) and
[camera and GNSS builds](drivers.md#camera-and-gnss-compile-check)
are offline results only. Resolve the [possible GPIO35 conflict](drivers.md#board-identification-before-powering-peripherals)
before attempting NFC or the rear panel.

The [side button trial](graphics.md#physical-pointer-buttons) maps
Func1 to left and Func2 to right. Preserve the IR image from before
the remap. The first pointer image only delivered right clicks.
The [MT6363 interrupt fix](graphics.md#mt6363-key-interrupts) completes
the RCS handoff once both press and release IRQ pairs are enabled.
The handset booted the IRQ-only build via Fastboot. Func1 and power
delivered paired interrupts without polling. Keep the signed diagnostic
image with polling and the same button mapping for recovery. Restore
touchpad tapping before reverting to the IR kernel with the original keycodes.

The [battery wake trials](power.md#battery-suspend-and-wake) confirmed
both key IRQ pairs after a cold start, then one RTC wake and one power-key
wake. The 26 MHz clock and Vcore stayed on throughout both sleeps.
Leave idle suspend disabled. The operator enabled [manual suspend](graphics.md#idle-and-lock-defaults)
on short power presses for the logged-in user. Rapid presses can be
ignored during sleep preparation or just after resume. The [MCUPM trial](power.md#mcupm-time-base)
and [UFS retention build](power.md#ufs-retention-trial) each passed a
short RTC wake. The current handset checks UFS idle and direct GPT
readback before opening userdata. Retain the previous signed boot
images. The UFS clock blocker cleared but deep sleep is still unproven.
[Compare modem requests](power.md#next-sleep-comparison) without
forcing clocks, switching modem power or masking hardware requests.
The current [passive CCCI probe](network.md#passive-modem-probe) passed
one boot and [one battery RTC wake](power.md#passive-ccci-sleep-result).
The modem remained `lk-owned` and off-time counters stayed at zero.
Keep the previous UFS build for recovery. Review the verified
[factory module dependency](network.md#modem-power-and-ufs) before
any active modem trial. This passive probe leaves power to LK. Network
attachment remains untested.
The separate [attended RAM handoff](network.md#attended-diskless-modem-handoff)
requires a fresh operator decision and a verified Fastboot restore.
Keep its active kernel and private data out of installed and rescue builds.
The [first attended boot](network.md#first-attended-boot-and-recovery)
stopped before USB transfer. Fastboot restore, full partition readback
and the fresh Debian boot passed. Retire that lab image. The second attempt also stopped before transfer and the restored
partition matched. The third image restarted twice before the host
received a USB handshake. The operator returned to Fastboot manually.
Retire all three failed images. The [isolated tree](network.md#isolating-the-combo-chip)
changes three radio statuses without changing the lab kernel.
This fourth build identified a [Python startup panic](network.md#starting-pid-1-before-the-kernel-rng-is-ready).
Retire it too. Require the pinned static launcher and a no-seed QEMU
test of the actual lab archive. The [first physical two-pass run](network.md#first-two-pass-return-on-the-handset)
completed with the launcher and returned automatically to the verified
stock Fastboot endpoint. The next, separately approved boot of the
same image reached [READY](network.md#first-ready-on-the-handset).
The PLL guard rejected suspend with EBUSY. The operator returned to
Fastboot and the stable partition matched on full readback. Close this
batch. Keep its calibration transfer and start approvals single-use.

The [first cable result](network.md#first-result-on-the-original-cable)
confirmed an enabled `venc_sel` below `univpll_d5`. The stable image
matched on two full reads after restoration. This trial is closed.
The [cold VEN0 trial](network.md#preserving-a-cold-ven0) passed the
domain checks and reached modem READY. Suspend stopped at `univpll_d4`.
The stable partition matched twice on readback. Close this trial too.
The [wider observer](network.md#following-sibling-dividers) returned
a complete D4 to `top_mminfra_sel` path. D5 was inactive at this check.
The stable image matched on both full reads after restoration. Close
that trial. The [three-domain check](network.md#reporting-a-blocked-domain)
rejected a power state on the first pass before shipment. Both stable
readbacks passed. The [cable-only follow-up](network.md#cable-only-policy-result)
with the same kernel returned `001`. Only MM_PROC_DORMANT reported
`on`. No payload, modem handoff or sleep followed. The automatic
Fastboot return and restore succeeded. Both full readbacks matched.
This session is closed.

The [provider sync check](network.md#provider-sync-on-the-handset) passed
with all three idle leaves off. Both stable readbacks passed. The next
RAM transfer completed once, followed by a reported restart after
unplugging. A new RAM receiver cannot supply the missing result.
The [platform test](network.md#platform-test-on-the-handset) passed
without CPU sleep. It returned to Fastboot and the retained console
was unavailable. The [passive control](network.md#restart-after-unplugging-without-modem-startup)
also restarted after unplugging. No evidence establishes the last
stage. Fastboot was verified again. The [hook-only control](network.md#cpu-idle-on-the-handset)
returned on the idle path after 19.026 s. The SPM honoured UFS and MD
26 MHz requests at entry and wake. Neither off-time counter advanced.
The host confirmed Fastboot again. The [READY comparison](network.md#ready-across-cpu-idle-on-the-handset)
returned on the idle path after 19.018 s. The modem was awake on entry
and still READY after resume. No modem duration was available. The
operator returned to stock Fastboot. The host verified device, port
and slot A. At that point the menu offered Rescue and RAM MD ready.
The [UFS idle control](power.md#passive-ufs-idle-control) then
returned after 19.249 s with both GPT readbacks verified, no UFS
26 MHz request at either sample and unchanged LK modem requests.
The host confirmed automatic return to Fastboot. At that checkpoint
the temporary menu contained Rescue and RAM UFS idle.

The [system suspend comparison](power.md#ufs-system-suspend-comparison)
restarted after unplugging. Do not repeat it. A single separately
approved tethered boot read [SPM step 0.1](network.md#reading-the-spm-probe-after-a-restart)
and returned automatically to the same Fastboot device and port on A.
The step does not identify the reset.

The [UFS platform check](power.md#ufs-platform-check-on-the-handset)
returned before CPU sleep. Both GPT comparisons passed and all eight
sampled domains were off at entry. The host verified the automatic
return to the original Fastboot port on A.

The [serial comparison](power.md#serial-device-callbacks-and-the-cpu-handoff)
restarted after the unplug prompt. No result reached the host. The
operator returned manually to Fastboot and the host checked the same
unit, port and slot A. Keep both failed suspend profiles stopped.

The [wired probe](power.md#wired-cpu-handoff-probe) confirmed an unbound
GPU and a domain reported on without consumers. The host verified the
automatic return on the original port and slot. At that checkpoint
the temporary menu held only USB Rescue and RAM UFS handoff.
The [Panthor comparison](power.md#panthor-and-ufs-on-the-handset)
subsequently passed one 18.707 s system sleep with the modem left
to LK. That image returned automatically to Fastboot. Preserve this
sample as the passive reference. Do not reuse it for an active modem
start. Both off-time counters were zero.

The [diskless READY run](network.md#ready-across-system-suspend)
completed a BL31 suspend and returned with the modem ready. The host
confirmed a manual Fastboot return on the same device, port and A slot.
The temporary menu at that checkpoint was USB Rescue and RAM MD gpu.
Both stable recovery copies were checked. A later
[timing comparison](network.md#checking-modem-sleep-before-suspend)
uses a separate token and exchange. Do not start it on the earlier image.
Restoring the verified stable boot image is required to boot Debian.
Preserve the shared parent, display
and clock protections. Require a fresh nonce, matching
runtime, two verified recovery copies and a new operator decision
before testing.
Use the original cable when prompted. Keep the PLL abort guard enabled.
Keep the stable baseline fixed across the batch and verify the actual
Fastboot return before any new write.

## Evidence and limits

| Environment | Last demonstrated result | Open question |
| --- | --- | --- |
| [Phone](../README.md#what-ran-on-the-phone) | Standard Titan 2, worldwide TEE V01.00.14. Six USB-connected Linux trials covered RAM boot, Debian, local keyboard, read-only UFS, RAM inventory and the two-entry preflight. | Repeated cold starts, sustained charging and native display wake. |
| [Recovery](recovery.md) | Two reads of 23 targeted partitions and five GPT regions. Original `boot_a` restored after trials. | No whole-device restore. A working physical Fastboot entry is essential. Slot B is unproven. |
| [Encrypted guest](encryption.md#observed-results) | Synthetic UFS install, two boots, login, sudo, swap and interrupted installation. | Retry behavior on the physical keypad and abrupt power loss on real UFS. |
| [Rescue](rescue.md#handset-inventory) | The handset returned `INVENTORY_OK` from independent Debian in RAM. [Read-only encrypted inspection](inspection.md) runs in a separate QEMU experiment. | Unlock and repair of a real encrypted root. Inventory alone cannot establish either. |

An earlier installation attempt wrote a temporary menu to `boot_a`.
The host authorization step was denied before the menu booted. No payload
or permit was sent. The original `boot_a` was restored. Android booted
on A. Sixteen boot-chain hashes, the vbmeta digest, five GPT regions
and the first 4096 bytes of raw `userdata` matched the pre-attempt
measurements. The device had already been unlocked and its `init_boot_a`
patched for the backup. This comparison used that baseline. It covers
neither the rest of `userdata` nor a clean factory state.

Later [hardware attempts](encryption.md#hardware-boundary) reached USB
verification and local input. The old rejection label covered multiple
causes. Do not infer a typo from it. The [new input flow](encryption.md#correcting-input-before-installation)
distinguishes validation, terminal and key file errors. Try corrections
only at an offered prompt, before the write window opens. A new build
requires checking the embedded input script as part of the installer.

## A first session without a phone

1. Check the revision, working tree and [publication rules](../CONTRIBUTING.md).
   A plain clone is enough for these checks.

   ```sh
   git status -sb
   git log -1 --oneline
   sh tools/check.sh
   ```
2. For encrypted changes, read [the build and test instructions](encryption.md).
   Use fresh synthetic disks. Record each scenario separately. If private
   inputs are missing, report which checks are outstanding.
3. For a private board pair, [compare the packed scripts](encryption.md#check-an-existing-board-pair)
   against the checkout. Confirm both menu roles, the source revision,
   input digests, output hashes and separate signature results. A successful
   signature check alone can accept an old formatter.
4. Reproduce the [encrypted inspection](inspection.md#reproduce-on-synthetic-ufs)
   cases before changing rescue. Misidentified disks and corrupt
   payloads already fail before the prompt. Next, exercise a USB disconnect
   and a timed-out unlock on synthetic storage. Keep the zero-write and
   shutdown checks. Never use a real backup as a writable fixture.

## Before any further hardware work

Re-establish the variant, release, active slot, power, working physical
Fastboot path and same-device recovery material. The tested loader rejected
RAM-only Fastboot boot. Even a RAM trial previously required temporarily
changing `boot_a`. Stop on a mismatched identity, missing recovery input,
unknown media state or denied operation. Review the proposed scope with the
owner. There is no standing authorization in this document.

The first write to the enrollment block is destructive even if subsequent
LUKS creation fails. With an unknown or changed block, preserve evidence
and use read-only diagnosis. Do not repeat installation, assume Android can
safely start or rely on restoring `boot_a` alone. Recovery also depends on
the boot kernel. The original restore record applies only before a change
to the filesystem.

## What would close the milestone

Only record a physical installation after an observed completion, a local
unlock and normal non-root login, a working `sudo` prompt, and evidence
that the expected mounts and swap survived a second boot. Check charging
and unplugged startup separately. Keep passphrases, account names, raw
logs, paths, identifiers, private images and hashes of personal data out
of the public report.

After a permitted boot, these checks read the local state. Compare results
on the phone and publish only a sanitized summary.

```sh
cat /etc/debian_version
hostname
id -u
getent -s files hosts Tinux
findmnt -n -M / -o FSTYPE,FSROOT
findmnt -n -M /swap -o FSTYPE,FSROOT
swapon --show=NAME,SIZE --bytes
systemctl --failed --no-pager
```

Expect Debian 13, hostname `Tinux`, the first account (UID 1000 in the guest), local
`127.0.1.1` resolution, Btrfs `/@` and `/@swap`, and one active
`/swap/swapfile`. The swap header occupies one 4096-byte page of the
8 GiB file. Investigate failed units before expanding hardware scope.

## RAM power tests

The [RAM control](ram-window.md#handset-control-result) passed on the
handset. It slept for 19.061 seconds and passed both GPT readbacks.
The 26 MHz and Vcore counters remained at zero. The two-entry CCCI probe
was restored and verified over SSH. The original control recorded MD requests
at wake only. Do not infer continuous demand.

The separate [shutdown trial](ram-window.md#handset-shutdown-attempt)
went dark after USB removal. A reboot was never confirmed. There was no confirmed power transition or
sleep measurement. Fastboot restored the two-entry probe again. SSH
confirmed the original kernel, passive CCCI, GNOME, UFS readback and
healthy storage counters. The board builder now rejects the retired
profile. Do not retry it. Keep modem startup and data transport disabled.
The [passive CCIF checks](network.md#passive-ccif-preflight) passed on the
restored phone. Both [first-start replays](network.md#offline-first-handoff)
ran on the host and in an ARM64 guest. Keep the candidate out of board
builds. In simulation the UFS guard rejected two late failures after
the modem state had changed. A [separate recovery test](network.md#partial-handoff-recovery)
passed 49 traces on the host and ARM64 guest. The two late UFS faults
terminated in FAILED with a single clock release. A rejected release
kept the request outstanding. The [calibration owner](network.md#calibration-request-lifetime)
is a separate model. Its four workqueue tests passed on one and four
virtual CPUs with lockdep.

The [factory clock check](network.md#ccif-clock-return-values) verified
the logging path offline. Numeric reply meanings remain unknown.
[UFS KUnit](network.md#ufs-runtime-pm-and-cancellation) reproduced a
child resume inside an apparently idle guard. Restrict the suspended
guard to the RAM diagnostic. An active worker on synthetic hardware
passed the pinned drain, cancellation and release tests. A [read-only check](network.md#handset-ufs-power-topology)
on the restored probe found all five runtime PM links through the devlink
class. The endpoint aliases were absent. The expanded [KUnit suite](network.md#active-wlun-admission)
passed 35 cases on one and four virtual CPUs. It rejects conflicting
locks, stale bindings and unconfirmed reference clocks on synthetic
devices. The driver can return success in two simulated cases without
evidence that the clock is on. The RAM lab now requires both bits
clear in the driver's final sample before accepting a gated clock.
Next address real teardown, waiting outside the drain loop and independent
clock verification. Do not retry the modem power transition.

The [recovery check](ram-window.md#checking-for-a-reset-after-recovery)
matched the two restored boots. All 35 retained Debian boots had the same
initial SPM latch. No crash record identified the RAM trial. The RAM
script now waits for the automatic APU deep idle stage before prompting
for USB removal. The resulting kernel and 19 virtual boots passed offline.
The [revised handset guard](ram-window.md#handset-guard-after-apu-initialization)
then passed once. GPT readback passed before and after 18.747 seconds
of sleep. The paired records showed zero 26 MHz and Vcore off ticks and
`deepest=0`. Fastboot restored the two-entry probe. The full `boot_a`
hash matched both signed copies and SSH confirmed a healthy system.
See the
[domain tests](network.md#runtime-pm-versus-modem-power) before changing
the modem handoff. The old shutdown path stays disabled.

The [offline standby replay](network.md#replaying-ready-and-system-sleep)
covers domain attachment, startup through READY and repeated sleep.
The [genpd comparison](network.md#keeping-the-modem-domain-on-during-sleep)
found that a held runtime PM reference alone cannot protect the modem
during system sleep. Check both the provider flag and the in-band wake
path. The passive interrupt table matched both the pinned DTB and
the running phone. The device wake setting is enabled. No physical modem
wake was tested.

The [provider tests](network.md#testing-serlks-md-power-callbacks-with-the-storage-owner)
exercise partial protection, ACK and release failures with Linux genpd.
The storage owner keeps its simulated hold on uncertain shutdown,
including missing or inconsistent ACK and EMI readbacks. A new
[display tag](ram-window.md#recognizing-a-single-ram-test) separates
suspend intent, return and poweroff intent in future RAM runs.
Next establish independent completion evidence and a recovery path
when the core and provider disagree. Keep the passive probe
and both recovery copies. Do not repeat the retired shutdown experiment
or enable modem control on this evidence.

The [passive RAM observer](ram-window.md#observing-lk-power-without-taking-ownership) uses an opt-in
lab kernel and the existing manual guard entry. A domain registered for
MD, an unstable sample or even one asserted protection bit invalidates
the comparison. The first and second observations follow the respective
UFS readbacks. Report only the masked fields and counters. Keep the
retired shutdown image out of board builds.

The [handset run](ram-window.md#handset-lk-status-comparison) passed both
observations. MD requests persisted at entry and wake with zero off
ticks over 19.619 seconds. The signed two-entry image is back on the
phone. Its full partition digest matched both copies. Treat this as
an awake LK baseline only. Do not infer a safe power cycle.

The [diskless isolation comparison](network.md#checking-md-isolation-before-changing-power)
shows why the consumer needs an explicit fault indication. A failed
write at the first get can be invisible after the fact. Shutdown can
return success to the caller even if the provider stopped on error.
The [combined CCCI test](network.md#joining-ccci-to-the-provider-test)
covers a previous successful cycle and a competing runtime reference.
All nine fault cases stopped before the simulated flight mode and
clock calls. Keep hardware switching disabled pending a reliable way
to associate a provider result with its transition in the real driver.

The [shutdown workqueue test](network.md#cancellation-and-late-power-changes)
adds late cancellation, a competing PM get, stale completion delivery
and injected firmware and clock failures. Only the owner may release
the simulated UFS hold after joining the worker. A cancelled put may
already have changed power. The next step is to establish exclusive
ownership during the last checks and recovery after a partial switch.
Keep the [synthetic overlay tests](drivers.md#offline-modem-replay)
separate from private backup checks. Neither authorizes a live start.

The [notification tests](network.md#distinguishing-domain-notifications-from-hardware-state)
now distinguish an OFF event after a failed start from a successful
shutdown. The manual [RAM MD attach](ram-window.md#attaching-the-modem-domain-without-switching-it)
profile allows only the passive case on a board. It keeps both provider
and notifier interlocks and the original PLL and UFS checks. Hold the
two-entry fallback for restoration. The lab driver no longer accepts
the retired power-off command.

One [handset attachment](ram-window.md#passive-attachment-on-the-handset)
completed both readbacks and the suspend path. MD requests were still
present and both off counters were zero. The restored two-entry probe
matched both recovery copies. Keep the next ownership and failure
recovery tests offline. Do not assume this validates an active start.

The [paired passive trial](ram-window.md#handset-result-with-paired-clock-requests)
passed both storage checks. At both boundaries the INFRA enables were clear,
the five MD-side FPM requests were asserted and UFS was clear. Both off
counters were zero. The old `TINUX_LP invalid` cannot identify which sample
failed. The revised lab reader reports each boundary separately and
checks both [EMI request bits](network.md#checking-the-request-behind-each-protection-ack)
at the offset used by the factory power driver. The [next handset
attempt](ram-window.md#handset-attempt-with-separate-sleep-record-states)
had no readable result. Neither the EMI state nor the new sleep sample
labels were confirmed. The two-entry probe was restored and verified.
The longer, battery-checked result display has passed offline tests only.
Keep the retired shutdown image out of service.

The [diskless shutdown test](network.md#holding-the-domain-through-storage-release)
reproduced a resume after verified power loss. A per-consumer runtime
PM guard and a domain veto stopped the competing worker. A retained
simulated storage hold still needs a recovery protocol. A late fault
after simulated release now prevents a second release and blocks the
next start. The [joint test](network.md#joining-modem-shutdown-to-ufs-release)
now covers the pinned UFS release sequence, including a failing PM put.
The [FS and RPC helpers](network.md#checking-the-helpers-before-modem-startup)
answered synthetic requests on ARM64. Both remain offline. Recovery
with a live peer and a retained storage hold is unresolved.

The [diskless Serlk replay](network.md#diskless-serlk-modem-replay)
joins both helpers to a simulated first start and suspend on ARM64.
The separate offline calibration compatibility check passed. Preserve
the probe and rescue images. The synthetic replay is VM-only and has no
UFS driver, handset credentials or modem start command for real hardware.

The [installed measurement](power.md#passive-debian-entry-votes-on-the-handset)
showed one 13.587 s MCUSYS interval, eight effective modem requests
and other active clients at entry. Both off counters stayed at zero.
The [calibration packet tests](network.md#calibration-packets-and-ambiguous-delivery)
now exercise a dedicated owner and uncertain replies in a diskless
kernel. The need for this calibration opcode on the handset is unknown.
The [first-start replay](network.md#release-the-clock-before-publishing-ready)
now delays transport and READY, handles failed power checks and refuses
repeat commands. The [joint run](network.md#first-start-under-one-ufs-owner) covers
the provider and FSM under one UFS owner in a diskless kernel.
The [transport replay](network.md#draining-ccci-after-a-fault) reproduced
a late send after local shutdown and blocked it in the candidate.
A later [platform readback](power.md#passive-profile-and-platform-readback)
confirmed 17.982 s and no off time. All 15 LPM defaults matched.
The observer rejected that interval. Keep the fixed failure stage from
stderr next time. Use the [paired reader](power.md#checking-the-sleep-profile)
for CPU deltas and reserve `--last-seq` for same-boot platform evidence.
The [same-boot journal comparison](power.md#clock-and-power-evidence-from-the-passive-handset)
identified ten named clocks at entry. BL31 reported clear PERI and hardware
clock views. Keep the MFG0 ACK mismatch open.
A subsequent [paired measurement](power.md#paired-cpu-and-firmware-sleep-on-the-passive-handset)
captured one 17.878 s MCUSYS interval and state 5 callbacks on all eight
CPUs. Both off times stayed zero. The `--power-path` comparison matched.
Use this interval for the passive control. Do not change masks or clock
ownership based on a snapshot.
The [handoff reader](power.md#modem-and-apu-handshakes-on-the-passive-handset)
matched the same interval. AP had no MD clock request. Four MD
oscillator inputs requested full power at both boundaries. The APU
ARE ACK was high in both samples. None measures continuous activity.
The [provider test](network.md#checking-the-request-behind-each-protection-ack)
now checks protection commands and enable levels separately from ACK.
Five shutdown faults stopped before isolation. Five restart faults
were detected after power had already been requested. Keep UFS held
on ambiguous outcomes. The physical recovery path is still open.
The disposable ARM64 objects and checked KUnit provider share the
[immediate isolation readback](network.md#checking-md-isolation-before-changing-power).
Both peer checks in the ARM64 objects still return false.

The [CCB preflight](network.md#preparing-ccb-control-headers-before-handoff) matched
the handset metadata. The diskless test now uses the pinned header writer.
The [queue replay](network.md#delaying-shared-queue-writes) now delays
both ring writes until the synthetic peer has drained. The standalone
objects refuse startup. The [peer simulation](network.md#a-peer-write-between-two-checks)
reproduced three completed stores between checks. The exclusive model
blocked all three. Real exclusion during writes is still open.
The [exit tests](network.md#closing-exception-work-at-driver-exit) cover
local exception work. Peer DMA, actual removal and recovery from a
partial power change remain open.
Keep the passive probe, both recovery copies and the two-entry menu. No live handoff or radio operation is implied.
