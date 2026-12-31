# Titan 2 RAM tests for UFS and the LK modem

**Board builds allow only passive guard and attach tests.** The [shutdown
attempt](#handset-shutdown-attempt) has no confirmed outcome. The board
builder rejects that profile. Do not flash an old copy. Retain the
verified two-entry probe and its matching public key on the recovery Mac.
Keep USB Rescue independent. Do not start the modem from the encrypted root.

## What the comparison tests

A valid comparison needs matched kernels, userspace, board and power
conditions. The shutdown attempt has no comparable sleep measurement. A successful RTC wake from the installed system
cannot substitute for the RAM control. Compare the raw sleep duration and
the two clock-off counters. Zero residency is a valid measurement. One
nonzero sample does not establish standby current or long-term reliability.

| Manual third entry | Modem state | Expected evidence |
| --- | --- | --- |
| RAM UFS guard | Remains under LK control. No MD power domain in the test DTB. | `TINUX_WINDOW_OK guard`, two verified direct reads, both `TINUX_MD` samples and `TINUX_RAM_OK guard` |
| RAM MD attach | Adds the Linux consumer and prevents MD power transitions. | `TINUX_WINDOW_OK attach`, unchanged LK observations, paired sleep counters, both direct reads, `TINUX_LP`, both `TINUX_RC` rows and `TINUX_RAM_OK attach` |
| RAM MD power off (retired) | Conditional takeover of an already powered modem, then one shutdown. | `TINUX_WINDOW_OK off`, two verified direct reads and `TINUX_RAM_OK off` |

The retired image let the RAM driver switch power domain 0. The pinned
[MediaTek controller](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mt6878-pm-domains.h)
registers it as default-off even when LK has powered the hardware. Taking
a runtime reference can execute power-on writes. An unreadable or cleared
SPM ACK, incomplete boot ROM, active host interface, or unexpected PM
ownership prevents takeover. A successful put alone cannot prove shutdown.
Check the MD ACK, TF-A result and both clock gate bits. Keep active wakeup,
reject out-of-band wakeup and check again on resume. A failure after
takeover can leave the hardware state unknown. Stop and power down.
A later cold boot may start the modem under LK again.

## Storage protection

The test runs as PID 1 from RAM without an unlocked root, swap, or another
userspace I/O producer. It locks the entire UFS inventory, validates the GPT
and LUKS2 identity and waits for normal runtime suspend. It does not send
a calibration reply. The lab kernel records successful reference-clock
acknowledgment separately because the
[pinned driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/ufs/host/ufs-mediatek.c)
also clears its software enable flag on a timeout. The revised guard
requires a completed release with both request and acknowledgement clear
in the last sample and the link in Hibern8. It reuses the sample taken
while the hardware is accessible. This [stricter check](network.md#active-wlun-admission)
passed on the [revised handset run](#handset-guard-after-apu-initialization).
Neither marker independently measures clock frequency.

The kernel synchronizes runtime PM, rechecks the suspended state, prevents
scans and dispatch, and checks for pending requests and tasks, link
Hibern8, UFS device sleep and a confirmed gated reference clock. One
synchronous operation owns and unwinds that window. No UFS register is
read while its domain is off. A pending resume can win the race with
[PM disabling](https://docs.kernel.org/power/runtime_pm.html), which must
abort the trial. The PM barrier itself can hang. The RTC alarm is for the
later suspend only.

Read all five GPT ranges with direct I/O after release and again after
wake. Recheck the read-only inventory on both passes. This exercises
readback and device state, not the integrity of every sector.
Do not use this path on a mounted system or for asynchronous calibration
requests. [Diskless kernel tests](network.md#ufs-runtime-pm-and-cancellation)
show that even two passing boundary checks can miss a complete child
resume and suspend. They cannot prove isolation throughout the window.
A live RPC implementation still needs an independently scheduled
owner, timeout recovery and an authenticated board-specific protocol
description. Keep unimplemented requests unsupported.
The [offline model](network.md#calibration-request-lifetime) covers stale
replies and partial acquisition. Its active-host tests run the pinned
UFS drain code with synthetic devices and no physical storage.

## Offline build and tests

1. Start from the pinned MCUPM build with the exact storage and passive
   CCCI prerequisites in [the power notes](power.md). In a fresh source
   tree set `TINUX_MD_LAB=1` in addition to those build options. Supply
   `titan2_md_lab.py`, `ufs_window.c`, `ccci_window.c` and `md_status.c` together. Do
   not reuse the patched source for a release build.
2. Use the normal installed native loader, never an emulated loader. Add
   `--ram-window guard` to the existing `--ccci-probe` board build with the
   lab kernel. To test passive domain attachment instead, choose
   `--ram-window attach`. Keep the shutdown fixture in simulation only. Keep the
   encrypted initramfs and extend it only with the
   test PID 1. The normal Debian DTB and Rescue DTB must match the probe
   build. Inspect both separately before signing.
3. Run `sh tools/check.sh`. Run `tests/crypt_qemu.py` with the existing
   private virtual inputs, the new lab kernel and configuration, and each
   of `--retention` and `--ram-window` in separate workspaces. Fixtures
   model the power and RTC responses in tmpfs. QEMU exercises the real
   encrypted disk identity, UFS reads and write traces. It cannot validate
   physical clock gating, the PMIC, a real modem or a board wakeup.

## Observing LK power without taking ownership

The unattached guard uses the
[existing MT6878 access controllers](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mtk-pm-domains.c#L2006-L2045)
and the [MD entry in Serlk's table](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mt6878-pm-domains.h#L198-L230).
It does not register an MD domain or call runtime PM. The probe only
registers a root-read-only attribute for the manual guard with both
domain properties absent. It never reads the registers at probe. Only
PID 1 can request a sample. Normal Debian and USB Rescue have no
observer interface.

After each successful direct GPT comparison the RAM script checks
the device again. The [provider](../tools/md_status.c) reads eight
registers twice per sample, without polling, changing clocks or
writing back. Only masked fields reach the console. The two samples
bracket the requested sleep, with UFS already readable. They cannot
observe the power state during sleep.

| Field | Masked meaning | Required for this LK control |
| --- | --- | --- |
| `req` | MD power-on request | 1 |
| `ack` | First SPM power acknowledgement, shared with CCCI | 1 |
| `iso` | External buck isolation, both bits | 0 |
| `infra1`, `infra` | Two infrastructure protection groups | 0, 0 |
| `emi` | EMI protection, both bits | 0 |
| `en` | INFRA 1 and INFRA enable bits in table order | 00 |
| `emi_en` | EMI protection request, bits 6 and 7 | 0 |

For two-bit fields 1 or 2 means partial and 3 means both set. A stable
contradiction is printed for diagnosis. Missing, unstable or unreadable
status also stops the test with `TINUX_REJECT md-status-before` or
`TINUX_REJECT md-status-after`. The former never arms the RTC. The
latter cannot qualify the run. A rejection does not authorize a retry,
a PM put or a power cycle. Record the `TINUX_MD before` and
`TINUX_MD after` lines with the final result. An inaccessible register
can stall a physical bus before software gets a chance to reject it.

An accepted pair only establishes a baseline for the LK path. It
does not demonstrate modem firmware readiness, a safe ownership
change or a recovery sequence after partial power loss.

The lab build keeps the prior configuration and Wi-Fi DTB. The host
fixture runs the actual C reader against eight simulated offsets. It
rejects each individual read error, a changing sample, a missing
controller mapping, an unexpected domain association and a different PID.
Bits outside the masks are ignored. The [guest checks](#paired-observations-during-passive-attach)
use synthetic replies for power management and real reads from virtual
storage.

## Attaching the modem domain without switching it

`RAM MD attach` follows the [private domain attachment](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L1006-L1062)
used by Serlk. Its DTB adds MD domain zero and the CCCI-specific
`mediatek,modem-power-domain` link. There is no platform
`power-domains` link, transport setup, SIM pin change or start command.
The RAM kernel rejects both MD power operations in the MediaTek
controller before any regulator or bus changes, including during probe
and cleanup. It also registers a Linux power-domain notifier at the
CCCI device. Any transition attempt invalidates the trial.

The two layers deliberately expect different initial states. Linux
starts with one suspended consumer in a logical OFF domain. LK has
already left the modem physically powered. Both sets of checks have to
pass. The guard requires the active wake flag, an isolated domain with
one device, no outstanding runtime references, and no attempted switch.
It drains runtime PM before taking the UFS locks, checks again inside
the storage window, and re-enables runtime PM on every return path.
The notifier stays installed over suspend. No storage lock is held
while sleeping.

The expected markers are `TINUX_WINDOW_OK attach`, the normal two
`TINUX_MD` observations, two direct readbacks and `TINUX_RAM_OK attach`.
A rejection before sleep does not qualify as a sleep result. Stop after
one attempt and restore the matching two-entry probe. A passed run
shows whether private attachment alone changes the sleep path. It
cannot qualify a power cycle, prove a safe retry or measure standby
current.

The first ARM64 guest ran 27 boots for this profile and 12 for the encrypted
retention suite. All 25 RAM cases reported zero writes and matched the
entire synthetic user LUN byte for byte. The five attachment cases
covered success, a busy domain, a transition attempt, an unexpected
EMI protection bit and a changed state after resume. The signed lab
image was checked against the previous two-entry image for identical
normal DTB, Debian and rescue scripts. These offline checks do not
establish how the modem responds on the handset.

### Paired observations during passive attach

The attach trial still refuses every MD power transition. It does not acquire or release a runtime PM reference. The same provider checks the physical power and isolation bits twice while UFS is held in Hibern8. The two INFRA protection enables must both read zero (`en=00`), as must the three protection status fields. The [factory driver comparison](network.md#checking-the-request-behind-each-protection-ack) identified the EMI enable readback used in the switching path. The revised lab reader checks both request bits at `0x80` as well as both status bits at `0x8c`. It reports `emi_en=0` only when both request bits are clear. Either bit set rejects the sample even with a clear status. The controller, mask and SET, CLEAR and status offsets must match the pinned group before the read. No alternate address is tried. Only the synthetic tests have confirmed the value of this extra read.

Read the following lines from the same run after the post-wake GPT readback.

- `TINUX_LP` compares the [Serlk LOW_POWER record](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_md.c#L128-L183) at CCCI suspend and resume with interrupts disabled. Only the paired guards, record count and two aggregate counters are read from the existing mapping. An `updated` line reports deltas in 32 kHz ticks and modem microseconds. These are completed firmware updates that can straddle AP suspend. Do not equate them with the AP timer or subtract one from the other.
- `unchanged` means no new completed record was seen. A modem still sleeping at resume may not have published its result yet. `unmapped`, `invalid`, `inconsistent` and `out-of-window` are inconclusive. A missing or repeated PM callback invalidates the pair. No fallback memory access is attempted.
- For an invalid record, the new lab kernel reports `invalid before=… after=…`. It samples each boundary independently, even if the first record is unusable. `blank` means only that both 64-bit boundary words were zero. `guard` means a signature did not match, `sequence` means the publication counts differed, and `changing` means the checks detected a change during sampling. `ok` describes one valid snapshot. `unmapped` at both boundaries still prints a single `unmapped`. Time fields are skipped on a bad initial guard or count. A single usable snapshot never yields a delta.
- The [Serlk noirq callbacks](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_md.c#L385-L406) normally sample with HIF running. Our passive probe keeps HIF off. The first publication time under bootloader ownership remains unknown.
- `TINUX_RC` shows four groups of six bits, FPM request, acknowledgement, target and command in progress. Within each group read MD1, MD2, MD3, MDRF, MMW and UFS from left to right. These reuse [Serlk's per-channel reads](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L1104-L1124) and the [vendor field definitions](https://github.com/NothingOSS/android_kernel_device_modules_6.1_nothing_mt6878/blob/957dac185efe46cbf6336b0fff9516d84c8cd78f/drivers/misc/mediatek/clkbuf/src/src-data-v1.c#L340-L376). Channel 13 (UFS) lies outside the existing 13-bit latch. Entry and wake are live snapshots, so a busy or mismatched channel is not proof it stayed active for the whole sleep.

Compare both snapshots with the SPM requests, the two off-duration counters and the deepest flag. A successful storage test alone cannot establish deep sleep or authorize a power transition. A missing firmware record cannot justify cutting power. Keep the [Serlk runtime PM handover](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L373-L413) separate until a dedicated, protected transition is reviewed.

The revised build passed 36 ARM64 guest boots and 12 encrypted retention boots. All 34 RAM scenarios matched the entire synthetic user LUN with zero writes. They include a blank entry followed by a valid wake record, rejection of two valid endpoints labelled invalid and an asserted EMI request with clear status on either side of suspend. These guests simulate PM replies.

### Handset result with paired clock requests

One battery-only passive attach run completed both direct GPT readbacks,
returned from suspend and reached `TINUX_RAM_OK attach`. The operator
transcribed 632,814 timer ticks (about 19.31 s), zero 26 MHz and Vcore
off ticks and `deepest 0`. Both boundary snapshots showed the MD domain
requested and acknowledged, isolation clear, the three protection status
masks clear and both readable INFRA enable bits clear. Only the MD
resource group was listed at entry and wake.

Both clock lines read `111110/111110/111110/000000`. The five MD-side
channels had request, acknowledgement and target set. UFS had none of
those three bits set and all six busy bits were clear. These are two
samples. They do not establish continuous clock demand, prove a unique
blocker or show that it is safe to remove power.

The tested build printed `TINUX_LP invalid`. It mapped the record at
entry, but skipped the wake read if entry validation failed. No modem
sleep duration or failing edge can be recovered from that result. This
build did not sample EMI enable. After restoring the two-entry image,
the live boot partition matched both rollback copies. The encrypted
desktop, storage and passive CCCI checks passed.

### Handset attempt with separate sleep record states

The next trial temporarily replaced only `boot_a` on the standard
Titan 2 (worldwide TEE V01.00.14). This build checks `emi_en` and can
identify which modem sleep sample failed validation. The operator saw
the screen change too quickly to read the result. No final marker or
measurements were recovered. We cannot tell whether this run reached
suspend, returned, rejected a check or restarted. Leave it out of the
timing table. The 19.311 s observation belongs to the previous build.

The restored two-entry `boot_a` matched both recovery copies. The
original kernel, encrypted storage, GNOME login and passive modem
configuration passed the post-restore checks. The [longer result
display](#recognizing-a-single-ram-test) has only been tested offline.

## Passive attachment on the handset

The first manual `RAM MD attach` run reached `TINUX_WINDOW_OK attach`,
returned from suspend and ended at `TINUX_RAM_OK attach`. Both direct
UFS readbacks passed. The inventory still covered three disks and
77 partitions, all 80 block devices read-only. The screen transcription
has some spelling errors. The final marker requires exact matches on
both hardware samples and the same suspend sequence in the two records.

| RAM profile | Timer ticks | Sleep | 26 MHz off ticks | Vcore off ticks | Deepest |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Earlier guard](#handset-lk-status-comparison) | 642,896 | 19.619 s | 0 | 0 | 0 |
| First passive attachment | 627,554 | 19.151 s | 0 | 0 | 0 |
| [Attachment with paired clocks](#handset-result-with-paired-clock-requests) | 632,814 | 19.311 s | 0 | 0 | 0 |

On entry and return the MD power request and ACK were set. Isolation
and all three protection masks were clear. Sequence 1 took the suspend
path. MD requests included 26 MHz and Vcore at both sample points.
The entry software request list was empty. No attempted domain switch
was detected by the guards.

All three runs showed zero residency. Each lab kernel was tested once.
This establishes that private attachment alone did not
suffice in the observed run. It cannot identify the sole blocker, prove
that MD stayed powered throughout sleep or quantify energy use.

The Mac restored the two-entry probe. The phone verified the complete
read-only `boot_a` against both recovery copies. The original kernel,
passive CCCI, encrypted root, Btrfs device counters, swap, Wi-Fi, SSH
and graphical login passed the post-restore checks.

## Handset LK status comparison

The operator selected the manual guard once. The text transcribed
from the panel showed APU readiness around poll 24, a successful
guard window, two UFS readbacks and the suspend return marker. The
paired sleep report appears only after both exact MD checks have
passed. The transcription contains recognition errors, so the table
uses that ordering and the enforced field values. It is not a raw log.

| Observation | Before sleep | After return |
| --- | --- | --- |
| Power request and acknowledgement | 1, 1 | 1, 1 |
| Isolation | 0 | 0 |
| INFRA_1, INFRA and EMI protection | 0, 0, 0 | 0, 0, 0 |
| MD resource requests in the LPM record | present | present |

The sequence was 1 on the suspend path. The 642,896 timer ticks
correspond to 19,619 ms after truncation. Both off counters and
`deepest` were zero. There is no evidence of a stuck protection
bit at either observation. The two awake readings cannot exclude a
transient state change or establish that MD is the only blocker.
The older shutdown attempt still has no confirmed outcome.

The Mac restored the signed two-entry image. The handset compared
the entire read-only `boot_a` partition with the digest of both
fallback files. The original kernel, passive CCCI, encrypted root,
swap, Wi-Fi and GNOME passed the post-restore checks. The test
interface and RTC alarm were absent.

## Attended hardware protocol for the guard

Obtain separate approval for each trial. Check the two known bootable
fallback copies, the board identity and the Fastboot return path before
changing only `boot_a`. These images are for development. The temporary
three-entry menu highlights Debian first and waits for a manual selection.
There is no automatic dispatch of a RAM test. The normal two-entry build
retains its three-second timer.

Select only the agreed third entry. Leave the cable connected while
`TINUX_RAM_APU_WAIT` is visible. Wait for `TINUX_RAM_APU_READY`
and the separate unplug instruction. Unplug the phone when prompted and
leave it still. There is no passphrase prompt in the test. Note the final
stage, wake sources, request summary, `slept_ms`, `26m_off_ticks`,
`vcore_off_ticks` and `deepest`. For attach, capture both MD samples,
the LP status and both RC rows. Leave the cable unplugged until poweroff.
The result stays in RAM. Stop on any
rejection, missing evidence, unexpected reboot, abnormal temperature or
display failure. Restore the probe build through the stock Fastboot menu.
Never use the shutdown trial to troubleshoot a failed control.

### Recognizing a single RAM test

The guard prints `TINUX_RUN` with a fresh eight-digit hexadecimal
tag. This is a visual aid only. A tag can repeat, and `unknown` means
it could not be generated. No device or Linux boot ID is shown.
The earlier handset trials did not display these tags.

- Note the tag before unplugging. A dark screen for about 20 seconds
  is expected after the suspend request. Leave the controls alone.
- `SUSPEND REQUEST NEXT` marks intent. `RETURNED - CHECKING STORAGE`
  with the same tag indicates the suspend write returned successfully.
  Only the paired sleep record and both UFS checks qualify the run.
- Capture the final `TINUX_RAM_OK` or `TINUX_REJECT` with its mode or
  stage. A `RESULT` page repeats the verdict with the same tag. PASS
  covers the test checks, including both storage readbacks. Check
  `deepest` and both off counters separately to assess sleep depth.
- After battery qualification and RTC cleanup, the page appears with
  about 90, 60 and 30 seconds left. The display reuses the captured
  samples. A rejected check shows its stage and, for an unexpected but
  well-formed MD status, the values that failed the check.
- Before battery qualification or on an RTC preflight or cleanup
  failure, the display keeps the shorter 25-second limit. After battery
  qualification, every five seconds the script checks for a cable,
  charging, invalid readings, low capacity or unsafe temperature. A
  failed check ends the wait. A normal countdown includes a five-second
  warning. `REQUESTING POWER OFF` confirms intent only.
- A fresh boot logo or menu without a manual start is evidence of
  another boot. A dark screen alone leaves the outcome unknown.
  If there is no visible return after 60 seconds, stop and report the
  last marker. Do not repeat the experiment to fill in a missing result.

The first tagged ARM64 VM suite exercised 17 RAM cases, installation and final
rescue. The RAM cases checked the tag sequence and result order, recorded
zero writes and matched the entire synthetic user LUN each time. The
fixture shortens the countdown and simulates PM. It cannot verify panel
behavior or physical sleep.

The updated ARM64 suite passed 36 boots, including 34 RAM cases with
zero writes and identical full synthetic user LUNs. The fixtures count
five-second intervals without waiting. A separate host run used real
delays with simulated battery and modem data. The three result pages
appeared at 0, 30 and 60 seconds and the wait ended at 90 seconds.
The 12 encrypted boot scenarios passed separately. Offline checks of
the signed candidate verified the original Debian and USB Rescue files,
normal device tree and unchanged passive attach device tree. A kernel
reset or an unavailable display can still prevent a result from being seen.

## Original control build results

The pinned ARM64 lab kernel matched the baseline configuration. The host
suite passed 229 tests. Replaying the loader parser and input loop with
`tests/countdown.py` passed 59 cases, including both manual profiles.
The encrypted regression suite passed 12 scenarios. In the separate
eight-boot RAM suite the disposable install created the test fixture.
Both comparison paths and all four injected failures recorded zero UFS
writes and identical before/after SHA-256 for the entire virtual user LUN.
The last boot exercised USB Rescue. These counts describe emulation only.

## Handset control result

One battery-only run used the manual guard entry. The operator's screen
record showed `TINUX_WINDOW_OK guard`, both `TINUX_UFS_READBACK_OK`
markers and `TINUX_RAM_OK guard`. The inventory covered three disks and
77 partitions with all 80 nodes read-only at each check. The encrypted
root stayed closed. The control made no MD takeover request.

| Observation | Result |
| --- | --- |
| RTC target | 20 s |
| Reported sleep | 19,061 ms |
| Wake source reported by SPM | `EINT_EVENT_B` |
| 26 MHz off ticks | 0 |
| Vcore off ticks | 0 |
| Deepest state | 0 |
| Requests sampled at wake | `md(apsrc,ddren,emi,infra,26m,26m1,vcore,vrf18)` |

The RTC timing is consistent with a timer wake. The interrupt label alone
does not identify the source uniquely. The earlier [installed-system
trial](power.md#passive-ccci-sleep-result) also showed zero off-time.
This reproduces the symptom without the desktop, mounted root or swap.
The original RAM observer printed only `last_wake.requests`. The separate
installed test also saw MD requests at entry. A wake sample may already
include a client requesting clocks again. Neither snapshot establishes
continuous demand or a unique blocker.

The recovery Mac restored the signed two-entry probe through Fastboot.
A fresh SSH login confirmed the original kernel build ID, no RAM test
attribute, passive CCCI, no pending RTC alarm, normal UFS readback, zero
Btrfs device error counts and no failed units.

## Handset shutdown attempt

The operator selected the temporary shutdown trial once and saw the screen
go dark after unplugging. The initial report of a reboot was later
qualified. No fresh boot logo, menu countdown, window completion,
suspend return, rejection or final result was confirmed. The script in
`de68ace` displayed either result for 25 seconds and requested poweroff.
Normal sleep followed by poweroff, a rejection and an unexpected reset
remain possible. The later passive guard also appeared to turn off
during sleep and then lit up again. That was a separate run.

No matching pstore record survived recovery. The available firmware
counters could not be tied to this attempt. Keep the modem power state,
last completed step and both residency measurements **unknown**. Do not
count this run as a reset, successful shutdown or zero-residency sample.

The recovery host checked the handset and restored only `boot_a` from
the signed two-entry probe. A new SSH session confirmed the original
kernel build ID, passive `lk-owned` state, absence of the lab interface,
UFS boot readback, encrypted Btrfs mounts, 8 GiB swap, GNOME and no
pending RTC alarm. No failed units, kernel errors or Btrfs device errors
were reported. These checks do not verify all user data.

The [Serlk first start](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c)
takes a CCIF clock request and starts CCIF and HIF before waiting for
the boot ROM and powering down the LK modem. It then boots the modem.
Our [shutdown-only path](../tools/ccci_window.c) omitted that transport
setup and used `pm_runtime_put_sync_suspend` where the upstream driver
used `pm_runtime_put_sync`. Neither difference establishes a cause.
Do not invoke the upstream start sequence as a shutdown test.

The subsequent [offline replay](network.md#offline-first-handoff)
verified the order and exposed ambiguous failure handling. The
[factory module](network.md#modem-power-and-ufs) also uses an idle
request at the power-off site. Keep power switching disabled until
storage coordination and partial handoff recovery are validated.

The current passive guard displays the checkpoints below. The previous
[handset result](#handset-guard-after-apu-initialization) predates the
two `TINUX_MD` markers. The [later run](#handset-lk-status-comparison) includes both.

| Last marker | What it confirms |
| --- | --- |
| `TINUX_RAM_APU_WAIT` | Waiting for the APU before unplugging |
| `TINUX_RAM_APU_READY` | The automatic APU sequence reported deep idle |
| `TINUX_RAM_BATTERY_OK` | USB role, charger and battery checks passed after unplugging |
| `TINUX_UFS_IDLE_WAIT` | The script started waiting for UFS idle |
| `TINUX_WINDOW_BEGIN guard` | UFS reported suspended and the kernel window request is next |
| `TINUX_WINDOW_OK guard` | The request returned and the modem still reported LK ownership |
| `TINUX_UFS_READBACK_OK` | One direct GPT comparison and read-only inventory check passed |
| `TINUX_MD before` | First stable sample after UFS readback. Check the fields and final result. |
| `TINUX_RAM_SLEEP` | The script is preparing a suspend request |
| `TINUX_RAM_SUSPEND_RETURN` | The suspend write returned success. Resume checks are still pending |
| `TINUX_MD after` | Second stable sample after UFS readback. Check the fields and final result. |
| `TINUX_RAM_OK guard` | Both readbacks and the paired sleep checks completed |

A reset can happen before the display updates. A missing marker cannot
identify the failing instruction. No persistent logging was added.

## Checking for a reset after recovery

The recovery receipts identify the first Debian boots after the successful
guard and the shutdown attempt. A read-only check matched those two
boots locally and compared their kernel logs with the other 33 retained
Debian boots. Only counts and stage comparisons left the phone.

- The kernel registered ramoops on both recovery boots. The
  [systemd pstore journal attachment](https://github.com/systemd/systemd/blob/v257/src/pstore/pstore.c#L106-L142)
  and the filesystem archive each yielded one historical console record.
  Neither had a RAM profile or window marker. No matching crash survived.
  Registration on a later boot cannot establish retention across Fastboot.
- The [SPM latch at probe](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L2865-L2869)
  showed step **0.1** and identical step word, footprint, event and EMI
  status on all 35 boots. The 19 wake records inside running systems
  showed step **0.0**. The probe value cannot distinguish the shutdown
  trial from the successful control on this recovery path.
- All 19 retained sleep entry handshakes showed both APU request and
  acknowledgement asserted. [Serlk observed this while awake](https://github.com/Serlk/titan2-linux/commit/774ab96665320dbd6481c917f3de1175a2adace7).
  The SPM drops the request later. A high acknowledgement at entry alone
  cannot establish a stuck transition.

### APU readiness before the RAM window

The shutdown build had the APU power driver enabled. Its [automatic
sequence](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-apu-pwr.c#L2753-L2845)
waits for the running kernel and a further 20 seconds by default. The
driver blocks suspend while that sequence runs. The initial delay falls
outside that protection. The old RAM script checked USB removal, battery,
RTC and UFS but had no dependency on APU completion.

The [SPM firmware description](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L433-L445)
identifies a possible reset about 30 seconds after the bus transition stalls
waiting for the APU. This explanation requires reaching that transition.
No timing, suspend entry or completed modem power switch was captured
during the shutdown trial. A fault before suspend, including during the
domain transition, remains possible. A later successful APU initialization
in Debian cannot establish the state of the previous RAM boot.

The revised RAM PID 1 waits **with USB still attached** for the exact
[driver stage](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-apu-pwr.c#L2614-L2637)
`r done, w used, r used, RISC-V deep idle, automatic run`. It polls a
software attribute with up to 120 one-second waits. Missing, failed,
manual, ambiguous and timed-out states stop the test. It checks again
before the window, before arming the RTC and before suspend. A late
failure goes through the normal alarm cleanup. It never commands an APU
transition. This prerequisite does not measure 26 MHz or Vcore residency.

The installed Debian system matched the driver stage, automatic enable
and 20-second delay in a separate ordinary-user read. No setting changed.
The 19-boot ARM64 suite with the rebuilt RAM kernel passed a disposable
installation, 17 RAM scenarios and final Rescue. All 17 RAM boots
reported zero writes and unchanged full virtual user LUNs. The new
scenarios cover delayed completion, a failed stage, timeout, readiness
lost at each recheck and replacement of our RTC alarm. A replacement
alarm remains untouched and the test reports `TINUX_RTC_BUSY` and
`TINUX_REJECT rtc-disarm`. The separate 12-boot encrypted storage suite
also passed, including two installed boots and a final Rescue boot.

## Handset guard after APU initialization

On the standard Titan 2 (V01.00.14), the operator selected the revised
RAM guard once. The Mac temporarily replaced only `boot_a`. The test
kept modem ownership with LK and the encrypted root closed.

The operator's screen transcription ended with `TINUX_RAM_OK guard`.
Both direct GPT readbacks passed, one before suspend and one after
resume. The inventory still showed three disks and 77 partitions, all
80 nodes read-only. The screen went dark after unplugging and lit again
with the result. The matching entry and wake reports establish that
suspend returned.

| Observation | Revised guard |
| --- | --- |
| Automatic APU deep idle | Poll count appears to be 24 |
| Paired sequence and firmware path | 1, `suspend` |
| RTC target | 20 s |
| SPM timer | 614,315 ticks at 32,768 Hz, or 18,747 ms truncated |
| 26 MHz and Vcore off time | 0 ticks each |
| Deepest state | 0 |

Poll 24 would mean 23 one-second waits before the unplug prompt.
This count is approximate because the transcription has character
errors. Both request lines appear to include MD and the entry software
request line appears to report `none`. The exact interrupt name and per-resource
spellings remain unverified. The snapshots cannot establish whether
the modem requested power throughout sleep.

Waiting for the APU and passing the stricter UFS check still produced
zero measured off time, as in the [first control](#handset-control-result).
Neither run identifies a sole blocker or explains the separate shutdown
attempt. The shutdown profile remains excluded.

Fastboot restored the signed two-entry image. A read-only SHA-256 check
of the full `boot_a` partition matched both fallback copies before the
trial and after recovery. A fresh SSH session confirmed the original
kernel, passive CCCI, no lab interface or pending alarm, UFS readback,
encrypted Btrfs mounts, swap and GNOME. The kernel error, failed unit
and Btrfs device error counts were zero.

## Paired sleep measurements

The revised PID 1 checks both [Serlk LPM records](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L2613-L2701)
at sequence zero before the power window. After the first suspend, capture
both records in tmpfs, check UFS again, then run the [shared reader](../tools/titan2_lpm.sh).
A stale or missing record, an abort, invalid durations or a path other than
`bl31_path suspend` cannot qualify the comparison. Record these separately.

- `entry_requests` and `entry_sw` describe the entry snapshot.
- `wake_requests` describes the [resuming system](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L1917-L1927).
  The driver's [per-resource bit order](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L628-L635)
  is provisional. Keep both labels when transcribing a result.
- Each percentage uses its own off ticks divided by `timer_out` at
  32,768 Hz, truncated to two decimals. `deepest` is an independent
  firmware flag. The two percentages do not measure their overlap.
  A valid zero-depth sample can pass the storage test.

The earlier ARM64 RAM suite exercised twelve boots, including ten RAM
cases with zero writes and matching full virtual user LUNs. It covers a
synthetic nonzero residency, an old entry, a prior sample before takeover,
a refused suspend and an idle firmware path. It checks marker order.
A rejected suspend never prints the return marker. Synthetic percentages
are test values.
That run predates the stricter clock check. Rebuild the RAM kernel
from the clean pinned source. The builder now checks the updated
kernel digest. The kernel configuration and base DTB were byte-identical
to the previous RAM build.
