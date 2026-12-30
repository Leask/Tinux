# Titan 2 RAM tests for UFS and the LK modem

These are two separate temporary images. Neither image implements cellular
service. Keep the verified two-entry probe image and its matching public
key on the recovery Mac. The installed build and USB Rescue retain their
existing settings. Do not start the modem from the encrypted root.

## What the comparison tests

Use the same kernel, userspace, physical board and battery-only conditions
for both measurements. A successful RTC wake from the installed system
cannot substitute for the RAM control. Compare the raw sleep duration and
the two clock-off counters. Zero residency is a valid measurement. One
nonzero sample does not establish standby current or long-term reliability.

| Manual third entry | Modem state | Expected evidence |
| --- | --- | --- |
| RAM UFS guard | Remains under LK control. No MD power domain in the test DTB. | `TINUX_WINDOW_OK guard`, two verified direct reads and `TINUX_RAM_OK guard` |
| RAM MD power off | Conditional takeover of an already powered modem, then one shutdown. | `TINUX_WINDOW_OK off`, two verified direct reads and `TINUX_RAM_OK off` |

The second image maps power domain 0 only in its RAM DTB. The pinned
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
also clears its software enable flag on a timeout.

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
requests. A live RPC implementation still needs an independently scheduled
owner, timeout recovery and an authenticated board-specific protocol
description. Keep unimplemented requests unsupported.

## Offline build and tests

1. Start from the pinned MCUPM build with the exact storage and passive
   CCCI prerequisites in [the power notes](power.md). In a fresh source
   tree set `TINUX_MD_LAB=1` in addition to those build options. Supply
   `titan2_md_lab.py`, `ufs_window.c` and `ccci_window.c` together. Do
   not reuse the patched source for a release build.
2. Use the normal installed native loader, never an emulated loader. Add
   `--ram-window guard` to the existing `--ccci-probe` board build with the
   lab kernel. The alternative `--ram-window off` requires another output
   directory. Keep the encrypted initramfs and extend it only with the
   test PID 1. The normal Debian DTB and Rescue DTB must match the probe
   build. Inspect both separately before signing.
3. Run `sh tools/check.sh`. Run `tests/crypt_qemu.py` with the existing
   private virtual inputs, the new lab kernel and configuration, and each
   of `--retention` and `--ram-window` in separate workspaces. Fixtures
   model the power and RTC responses in tmpfs. QEMU exercises the real
   encrypted disk identity, UFS reads and write traces. It cannot validate
   physical clock gating, the PMIC, a real modem or a board wakeup.

## Attended hardware protocol

Obtain separate approval for each trial. Check the two known bootable
fallback copies, the board identity and the Fastboot return path before
changing only `boot_a`. These images are for development. The temporary
three-entry menu highlights Debian first and waits for a manual selection.
There is no automatic dispatch of a RAM test. The normal two-entry build
retains its three-second timer.

Select only the agreed third entry. Unplug the phone when prompted and
leave it still. There is no passphrase prompt in the test. Note the final
stage, wake sources, request summary, `slept_ms`, `26m_off_ticks`,
`vcore_off_ticks` and `deepest`. The test displays the result for about
25 seconds and requests poweroff. It does not persist a log. Stop on any
rejection, missing evidence, unexpected reboot, abnormal temperature or
display failure. Restore the probe build through the stock Fastboot menu.
Never use the shutdown trial to troubleshoot a failed control.

## Offline results for this build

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
| Outstanding requests | `md(apsrc,ddren,emi,infra,26m,26m1,vcore,vrf18)` |

The RTC timing is consistent with a timer wake. The interrupt label alone
does not identify the source uniquely. The earlier [installed-system
trial](power.md#passive-ccci-sleep-result) also showed zero off-time.
This reproduces the symptom without the desktop, mounted root or swap.
It does not establish that MD alone holds those resources.

The recovery Mac restored the signed two-entry probe through Fastboot.
A fresh SSH login confirmed the original kernel build ID, no RAM test
attribute, passive CCCI, no pending RTC alarm, normal UFS readback, zero
Btrfs device error counts and no failed units. The shutdown profile has
only been exercised with synthetic PM responses. Keep it separate until
the operator approves the physical power transition.
