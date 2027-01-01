# Titan 2 power, charging and temperature

This note separates observations on Tinux from results on other phones.
The [base audit](system-audit.md) predates the gauge update. Device-tree
and driver references here use the kernel revision pinned by Tinux.

## Battery gauge trial

Later stages added [SoC temperature](#soc-temperature-trial),
[CPU scaling](#cpu-scaling-trial) and [dual-role USB and charging](#handset-power-and-usb-results).
Each stage was tested separately.

On 29 December 2026 Fastboot acknowledged a single `boot_a` update and
reboot on the standard Titan 2. The operator unlocked the existing
encrypted Debian installation and enabled USB login manually. Linux
reported the SH366100 at the expected node, bound to `bq27xxx-battery`.
The MT6375 parent was still disabled. The only thermal zone belonged
to the battery. No Linux CPU frequency policies were present.

On the same computer port, seven samples about ten seconds apart
spanned just over a minute. The gauge reported 96%, 4.357–4.358 V,
29.0 °C and +11 to +15 mA. Remaining charge stayed at 4,647 mAh. The reported full capacity was 4,859 mAh. The
[driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/power/supply/bq27xxx_battery.c)
checks a full flag before the sign of the average battery current. The
observed `Full` status and 96% can coexist. The reported current was
slightly positive, with no visible change in the remaining charge.
A spot check about nine minutes after the first sample gave 0 mA,
4,648 mAh, 29.2 °C and 96%. These samples cannot establish the USB
input current, charge termination, sustained charging under load, or operation with a wall charger.

Encrypted root and swap mounts survived the reboot. The active swapfile
was 8 GiB. SELinux remained permissive, auditd active and systemd had
zero failed units. The new terminal used UTF-8. No gauge or I²C failures
matched the kernel log checks. Two prior errors concerning Arm RSI and
the USB device link remain. The packed rescue files matched the previous
build. This trial did not boot rescue or independently read back `boot_a`.
Preserve the working gauge image and its separately verified copy.

## What other ports demonstrate

| Reference | Useful result and limit |
| --- | --- |
| [Serlk, same model and firmware](https://github.com/Serlk/titan2-docs/blob/main/docs/STATUS.md#power) | The author reports USB-A, computer and 9 V PD charging, charging during sleep, thermal zones and CPU scaling. The low-battery shutdown guard had only a simulated test. Use the drivers as references and measure our own board. |
| [Native Ubuntu and Lomiri on Titan 2](https://github.com/npushkarev/titan2-linux/blob/main/README.md) | R91 reports a kernel charger with a userspace Type-C bridge, two CPU policies with schedutil and 19 LVTS channels. It measured 5 V input and still listed 9 V verification as pending. The [older charger note](https://github.com/npushkarev/titan2-linux/blob/main/platform-driver/native-charger/README.md) documents an earlier register-writing daemon and discharge on a computer port. This project runs Ubuntu 24.04 and is distinct from Ubuntu Touch. |
| [CMF Phone 1](https://github.com/rajmahavir/cmf-mainline/blob/main/docs/status.md) | Same SoC, different gauge. The port reports limited charging on a PC. Compare cold boot, cable changes and wake tests independently. |
| [Mobian](https://wiki.debian.org/Mobian/KnownIssues) and [Librem 5 kernel tree](https://github.com/torvalds/linux/blob/master/arch/arm64/boot/dts/freescale/imx8mq-librem5.dtsi) | USB power can be insufficient while the phone stays awake. The Librem 5 describes its gauge, charger and Type-C path separately. Check net battery current as well as external power presence. |
| [Ubuntu Touch architecture](https://ubports.com/architecture) and [repowerd](https://docs.ubports.com/en/latest/porting/configure_test_fix/device_info/Repowerd.html) | A device can distinguish interactive bursts, sustained display use, screen-off and suspend. Use these as four measurement scenarios. Tinux does not need an Android power HAL or a second suspend manager for this. |
| postmarketOS [PinePhone](https://gitlab.com/postmarketOS/pmaports/-/raw/master/device/main/device-pine64-pinephone/UPower.conf) and [SDM845](https://gitlab.com/postmarketOS/pmaports/-/raw/master/device/community/soc-qcom-sdm845/UPower.conf) | Both choose orderly power-off through UPower. Their action thresholds are 15% and 3% respectively. The [PinePhone rationale](https://gitlab.com/postmarketOS/pmaports/-/merge_requests/2193) ties the former to a PMIC wake event. Establish the Titan's warning and wake behavior before choosing a threshold. |

## Check the compiled tree

Four reference trees were built offline with the pinned Tinux kernel
sources. The two diagnostic filenames are easy to misinterpret.

| Tree | MT6375 | monitored-battery | Type-C controller | USB role | CPU performance controller |
| --- | --- | --- | --- | --- | --- |
| Base | disabled | present | disabled | peripheral | disabled |
| charger-diag | enabled | removed | enabled | OTG | enabled |
| charger-test | enabled | present | enabled | OTG | enabled |
| all | enabled | present | enabled | OTG | enabled |

The [diagnostic](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-charger-diag.dts)
and [charge test](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-charger-test.dts)
inherit [the combined tree](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-all.dts).
The compiled properties show enabled nodes. They cannot prove that a PD
contract was reached. None of these three combined trees was booted here.

Preserve peripheral mode and the current rescue route. For a future
input telemetry experiment review the
[charger probe](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/power/supply/mt6375-charger.c)
and its report-only path. Simply enabling the parent on the base tree
would expose a configured battery. Even in reporting mode the
[PMIC parent](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/mfd/mt6375.c)
writes interrupt masks and clears events. Treat that as a separate
hardware change. Keep PD, host mode, charger control and suspend charging
out of the gauge and thermal trials.

## Test sequence

1. **Observe SoC temperature.** The running system exposed the boot
   firmware's devinfo property and bound NVMEM provider. Only their
   presence was checked. The offline candidate enables the AP and MCU
   LVTS nodes in Debian's private tree. It validates both calibration
   references and leaves the performance controller disabled.
   The [LVTS driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/thermal/mediatek/lvts_thermal.c)
   keeps the firmware setup. Some points may be inactive. Record types,
   readings, unavailable sensors, trips, cooling bindings and probe errors
   at idle. The tree describes 23 points. Activating zones also enables
   critical thermal actions, so incorrect readings could shut down the
   phone. Do not stress-test the device at this stage.
2. **Verify CPU scaling separately.** The
   [MT6878 CPUFreq driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/cpufreq/mediatek-cpufreq-hw.c)
   uses tables supplied by MCUPM firmware. Missing Linux policies do not
   establish a fixed CPU frequency. The kernel already selects
   [schedutil](https://docs.kernel.org/admin-guide/pm/cpufreq.html) by
   default. Check actual cluster membership, frequency tables, effective
   governor, cooling devices and their links to the CPU zones. Establish
   idle and ordinary interactive behavior before considering any extra
   performance service.
3. **Test supply and USB together.** With separate approval, compare
   battery-side and input-side readings. Keep serial maintenance working
   through USB reconnect. Test external power changes and verify the
   charger and temperature error paths independently before relying on
   unattended charging. Preserve one owner for each charger control.
4. **Add desktop policy later.** Use Debian Stable
   [UPower](https://packages.debian.org/trixie/upower) and GNOME with
   logind. Verify power source changes, warning behavior, orderly shutdown
   and wake sources. Borrow [t2-powerd](https://github.com/Serlk/titan2-tools/blob/main/tools/powerd/README.md)'s
   maintenance-session protection and confirmation of low readings.
   A bounded [sleep inhibitor](https://manpages.debian.org/trixie/systemd/systemd-inhibit.1.en.html)
   can protect an active maintenance command. Do not block shutdown or
   leave an inhibitor permanently active. Screen blanking, CPU idle and
   system suspend need different tests.

### Build the thermal candidate offline

Follow the [gauge builder instructions](system-audit.md#debian-only-gauge-experiment)
with `--thermal`, a new output directory, the known-good signed gauge
menu as `--source-disk` and its recorded `--boot-sha256`. That directory
must also contain the matching `gauge.dtb` and unchanged `initrd`. Keep
`--dtb` and its digest pinned to the original rescue tree. The gauge-only
entry must differ from that tree in just one status. The second stage
changes only the two LVTS statuses. The original `/debian/gauge.dtb`
path is retained inside the pack.

The gauge-only control rebuilt byte-for-byte. Offline comparison of the
thermal candidate confirmed identical menu text, kernels, initrd and
rescue tree. A hardware trial requires separate approval.

## SoC temperature trial

An attended [warm restart](usb-login.md#restart-directly-into-stock-fastboot)
from the gauge build reached stock Fastboot. Only `boot_a` was changed.
The next Debian boot exposed 23 SoC zones plus a separate SH366100
battery zone. Five rounds at idle with USB connected produced 115 valid
SoC readings. All 23 points varied, with a range of 34.2–36.5 °C overall.
The battery read 29.3 °C. Two LVTS warnings indicated a difference
between firmware and efuse calibration. The driver uses the calibration
already active in hardware. No calibration data was changed or published.
This observation cannot certify absolute sensor accuracy.

All 23 SoC zones exposed critical trips at 110 °C. The twelve CPU zones
also exposed passive trips at 85 °C. Leave these trips unchanged. Do not
heat the device to test them. The kernel reported no CPU policies or
cooling devices on this intermediate build. The previous gauge-only
build and verified copies of the thermal build are retained privately.

## Build the scaling candidate offline

Use the same builder and original rescue inputs with `--cpufreq`
instead of `--thermal`. The input is now the verified signed thermal
menu, including its matching `gauge.dtb`, unchanged `initrd` and recorded
boot digest. The flags are mutually exclusive. A gauge-only build cannot
skip straight to this stage. Only the Debian performance controller
changes from disabled to enabled. The builder checks both CPU clusters,
their performance domains, all twelve passive cooling maps and the
kernel's default governors before repacking. No service, frequency
table, voltage setting or boot-time policy script is installed.

The previous thermal menu rebuilt byte-for-byte. The scaling pack kept the
same menu, both kernels, initrd and rescue tree. Two synthetic ARM64
boots in QEMU exercised disk and rescue tree selection. Those tests
cannot exercise the handset's sensors or MCUPM.

## CPU scaling trial

The second warm restart reached the same stock Fastboot port and slot.
The host checked 14 bootloader values before updating only `boot_a`.
After local unlock and manual USB login, all eight cores were online.
Both policies reported `mtk-cpufreq-hw` and `schedutil`. Their allowed
ranges matched the hardware ranges exported by the driver.

| CPUs | Firmware table | Most frequent request during a quiet 12 s window | Passive cooling |
| --- | --- | --- | --- |
| 0–3, Cortex-A55 | 17 levels, 450–2,000 MHz | 500 MHz, 99.9% | Four zones linked to `cpufreq-cpu0`, state 0 of 16 |
| 4–7, Cortex-A78 | 22 levels, 400–2,500 MHz | 600 MHz, 99.8% | Eight zones linked to `cpufreq-cpu4`, state 0 of 21 |

Both policies moved between levels during that window. The bottom of
each range is a lower bound. There is no fixed target for idle. Cumulative
[time in state](https://docs.kernel.org/cpu-freq/cpufreq-stats.html)
included the maximum for each cluster since boot. The
[driver in kHz mode](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/cpufreq/mediatek-cpufreq-hw.c#L213-L218)
reads back the last request. These counters cannot establish actual
clock rates, CPU utilization, throughput or energy savings. The USB cable
remained connected. No workload was run to force throttling.

Five rounds returned 115 SoC readings between 33.9 and 35.4 °C.
The battery read 96% and 29.2 °C. All 24 zones used `step_wise`.
The two LVTS calibration warnings persisted. There were no new thermal
or CPUFreq probe failures in the log checks. The earlier Arm RSI and USB
link errors remain. The encrypted root and swap subvolumes were mounted,
8 GiB of swap was active, SELinux was permissive, auditd was active and
systemd reported zero failed units. The MT6375 parent and Type-C port
controller remained disabled.

For a read-only check after a future update, run this twice several
seconds apart. Compare counter differences for matching frequencies.
A single current-frequency reading can include the work of the probe.

```sh
for p in /sys/devices/system/cpu/cpufreq/policy*; do
    echo "$p"
    cat "$p"/related_cpus "$p"/scaling_driver "$p"/scaling_governor
    cat "$p"/scaling_min_freq "$p"/scaling_max_freq
    cat "$p"/stats/time_in_state
done
for c in /sys/class/thermal/cooling_device*; do
    echo "$c"
    cat "$c"/type "$c"/cur_state "$c"/max_state
done
```

Both hardware updates have successful Fastboot replies, post-boot
checks and separately verified private image copies. Neither update
included a raw readback of `boot_a`, a physical rescue boot or a restore
drill. Keep the thermal build for rollback. Unplugged cold boot,
sustained load, charging and suspend remain separate tests.

## Combined Type-C trial

The [revised Wi-Fi build](network.md#physical-result-with-the-change)
is the reference. It already includes the MT6375 parent, ADC and
charger, TCPCI, TCPM, MTU3 dual role, MediaTek xHCI and USB HID.
The serial console was off while Wi-Fi SSH was in use. An attached
cable was present throughout. That is useful for recovery but does
not establish charging or host operation.

[The checker](../tools/titan2_port.py) defaults to inspecting the
previous signed menu. Use `--help` for the private inputs. Verify
the signature and both copies independently. Supply the actual disk
kernel and config from the Wi-Fi build. Supply the stock-derived boot
header, rescue kernel, tree, receiver directory and pinned loader and
packer used for the previous menu. Each input digest must come from
its own verification record. The tool requires the exact prior Wi-Fi
tree for the comparison. Supplying `--out` requests an unsigned lab
image in a new private directory. It cannot install anything.

The comparison imports only these nine properties from the
[combined reference](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-all.dts#L49-L96).
Removing them or reversing their values must restore the original tree.

| Area | Compared values |
| --- | --- |
| MT6375 parent and Type-C controller | Both enabled |
| SSUSB | OTG, retain peripheral default and prefer sink |
| Battery | 2.05 A maximum, 150 mA termination, 5 °C to below 45 °C |
| Temperature bands | Cool below 15 °C, 1 A cool limit, warm threshold 45 °C |

Two choices remain distinct from the combined reference. The Tinux
profile retains the 4.35 V limit in the [base tree](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2.dts).
The merged factory data contains both 4.35 V and 4.45 V. The
[radio test report, page 7](https://manuals.plus/m/128844b348adc32e12a607cf6c9615ee2d712e99fd6fe5e42366f123ae787572.pdf#page=7)
gives operating limits for the tested sample. It cannot establish the
correct charging setpoint for an individual cell. The gauge provided a
design capacity and live voltage but no charge voltage rating. Also,
leave charging in system sleep off until the wake alarm and temperature
supervision have been tested.

The connector describes source capability at 5 V and sink profiles at
5 V and 9 V. The [charger driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/power/supply/mt6375-charger.c)
applies its own input limit according to the negotiated source. Keep
the firmware's protection settings and the driver's BC1.2 default.
There is no second userspace current controller. The
[Type-C driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/usb/typec/tcpm/tcpci_mt6375.c)
can enable the boost regulator. Treat the trial as capable of sourcing
power to an accessory even when the phone normally charges as a sink.

A temporary unsigned pack on the lab machine passed a complete menu
comparison. Both kernels, the shared initrd, the menu text and the
rescue tree matched the verified Wi-Fi payloads. Nine deliberately
mutated trees failed validation. The temporary pack was removed.
These checks do not exercise real power negotiation.

### Handset power and USB results

On 29 December 2026, Debian restarted into stock Fastboot over SSH with
the cable attached. Checking the same phone, port, A slot and all 14
Fastboot values took 13 seconds including the restart. Fastboot accepted
the signed `boot_a` update and reboot. This timing ends at Fastboot.
It excludes the menu wait and the subsequent encrypted Debian boot.

After local unlock, the running kernel build ID matched the Wi-Fi fix.
The live device tree matched 20 expected values and the USB role and
sleep-charging flags. The MT6375 reported 4.35 V constant voltage,
2.05 A charge current and 150 mA termination settings. The driver
reported its temperature bands and battery monitor. Sleep charging
stayed disabled. Neither the cutoff nor a thermal fault was exercised.

The following observations came from one boot. SSH over Wi-Fi worked
throughout the cable changes. The MT6375 measures the USB bus. The
SH366100 measures the battery. Keep the two sets of readings separate.

| Connection | Port and bus | Battery or functional check |
| --- | --- | --- |
| Computer, seven samples over 64 s | 5 V Type-C, 1.5 A advertised. Measured 4.931–4.944 V and 425–465 mA. | 96%, 30.1–30.2 °C, 0 mA and 4,648 mAh. Manual USB login worked alongside SSH. |
| PD adapter, three samples over 22 s | Fixed 9 V / 2 A contract. Measured 9.000–9.006 V and 265–273 mA. The charger input limit was 1.5 A. | 96%, 29.7–29.8 °C, 0 mA and 4,647 mAh. |
| Cable removed | Both input supplies went offline. USB role was `none`. | Battery current fell to about −375 mA despite a `Full` flag. |
| USB keyboard | The phone became host and source. Bus voltage was 5.063 V. | One full-speed device, two HID interfaces and one keyboard protocol interface. The operator confirmed typing. |
| Original computer port | The boost regulator switched off. The phone returned to sink and device roles, 5 V Type-C and a configured USB gadget. | The same physical port presented a fresh serial login prompt. No password was sent on reconnect. |

For PD, read `power_operation_mode` on the attached Type-C port and
`online`, `voltage_now` and `current_now` on the TCPM supply. The
[pinned TCPM driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/usb/typec/tcpm/tcpm.c#L7786-L7869)
reported `online=1` for a fixed contract even though `usb_type` displayed
`PD_PPS`. Its current is the negotiated limit. The MT6375 ADC readings
put actual input near 2.4 W in the three samples. We did not exercise PPS
or measure 18 W input. The gauge read 4.357–4.358 V near full,
slightly above the programmed 4.35 V setting even before the PD test.
Check the cell voltage trend again while charge is actually flowing.

The boot log still contained a USB PHY device-link warning and a
device-role fallback message. During attachment, check the partner,
USB role, regulator events and input devices together. A detached port
can still display the previous Type-C roles. Count boost start and stop
events separately from driver faults. Both observed starts had matching
stops. A keyboard enumerated on the second interval. No USB enumeration
errors, charger faults or repeat Wi-Fi timeouts appeared in these checks.
See the [later disconnect analysis](#usb-host-disconnect) for a delayed
host controller error missed in the initial review.

Five idle samples covered all 23 SoC sensors and the battery. SoC readings
ranged from 34.24 to 36.43 °C. Both CPU policies used `schedutil`.
Encrypted root and swap remained mounted with 8 GiB swap active.
Systemd reported zero failed units. We verified two copies of the signed
menu and retained the prior Wi-Fi pair. This run did not read back
`boot_a`, restore a partition or boot USB rescue.

### Cold boot on battery

The operator disconnected all accessories, powered off Debian, then
powered on and unlocked the disk with the built-in keyboard. The local
login prompt appeared with the cable still unplugged. A fresh SSH session
verified a changed boot ID and systemd as PID 1. The charger reported zero
input at probe. Both input supplies stayed offline. USB had no role and
the manual login gadget was absent.

Wi-Fi associated at 19.24 seconds of kernel uptime. NetworkManager
finished activation at 19.91 seconds, including the time taken to unlock.
The pinned SSH key, Wi-Fi route, DNS, RTC initialization, network clock
sync, encrypted Btrfs mounts and swap all checked out. Systemd reported
zero failed units. No new Wi-Fi timeout appeared. The battery read 96%,
28.9 °C and −427 mA at 32 seconds. This is one cold boot on this unit.

### Short net charge check

After the battery-only cold boot, the operator reconnected the computer
at 92%. The port advertised 5 V and 1.5 A. Three samples ten seconds
apart showed 4.850–4.856 V and 810–815 mA on the bus. The battery
reported +454, +437 and +424 mA. Its charge counter increased from
4,451 to 4,452 to 4,453 mAh while the cell rose from 4.349 to 4.350 V.
The gauge temperature held at 29.1 °C. No charging fault appeared.
This confirms a short net gain on 5 V. Charging on a PD adapter, sustained
current and charge termination still need separate measurements.

### Battery suspend and wake

After a full shutdown with USB disconnected, the operator started the
[IRQ-only kernel](graphics.md#mt6363-key-interrupts) with the power key.
The boot ID changed. Wi-Fi and SSH returned after disk unlock. With GNOME
running, the upper side button delivered four press/release pairs and the
power key delivered one. At that point short presses still opened the
power menu while awake. The operator later opted into [direct suspend](graphics.md#idle-and-lock-defaults).
Keep automatic suspend and charging during sleep disabled.

The MT6685 RTC delivered one alarm event per seven-second test while
awake, twice on the previous boot and once after the cold start. Its
SPMI interrupt count sometimes advanced by two for one event. Check
the RTC event flags and wake source before drawing conclusions from
interrupt counts.

Two attended trials used the same unplugged boot, locked GNOME session
and kernel `s2idle` mode. The phone armed the RTC locally. To avoid a
network wake, the host waited for the deadline or the operator's
confirmation before reconnecting over Wi-Fi.

| Trial | Time asleep reported by the SoC | Evidence at resume |
| --- | ---: | --- |
| 30 s RTC alarm | 29.036 s | The kernel named the MT6685 RTC on SPMI SID 9 as the wake IRQ. The alarm deadline had arrived. |
| Short power press with a 25 s RTC fallback | 16.579 s | The wake IRQ mapped to SID 4. Power press and release each advanced once. The RTC count stayed unchanged. Seven seconds remained on the fallback, which the test cancelled. |

The kernel recorded two successes and zero failures. The difference
between `CLOCK_BOOTTIME` and `CLOCK_MONOTONIC` grew by 45.619 s across the
two trials. Both returned to the same boot with the desktop locked.
After the first wake, the operator verified unlock, touchscreen, dragging
and right click. In the second trial, the power key woke the lock
screen promptly. After each wake, SSH responded, both Btrfs mounts
were read-write and 8 GiB of swap stayed active. No kernel errors,
failed system units or leftover RTC alarms were observed. Playback
and recording remain untested after resume.

For future attended checks, verify battery power, known recovery,
an enabled RTC wake source and an empty alarm slot. Before the first
wake, reading `pm_wakeup_irq` returned `ENODATA`. Handle this as an
unknown wake source so the preflight can complete. Request sleep
through the active desktop user with inhibitor checks enabled. A root
request with those checks was rejected because another user was logged
in on the graphical console. To verify a suspend, compare the boot ID,
suspend counters, clock delta, wake IRQ and alarm deadline after resume.
Never clear an unrelated alarm.

#### Sleep depth

The firmware counted two CPU subsystem sleeps totalling 45.615 s.
Both had zero time with the 26 MHz clock or Vcore off and `deepest=0`.
This establishes short wake paths only. Standby drain is unmeasured.

- The low-power manager reported modem resource requests even with
  the CCCI node disabled. Its [decoder](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L628-L635)
  assumes a bit order. The [CCCI state machine](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L3-L18)
  notes that LK can start the modem before Linux. The requests alone
  cannot establish a network registration or the cause of shallow sleep.
- The [APU driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-apu-pwr.c)
  reported deep-idle completion at boot, but the [sleep handshake](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L462-L466)
  still showed `ARE_ACK=1` at both entries. The [APU completion test](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-apu-pwr.c#L1352-L1383)
  checks RPC power-ready and sleep status, while LPM samples a different
  acknowledgement bit. Keep the PLL abort protection enabled.
- Compare the [same-board sleep configuration](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-all.dts#L98-L129)
  one dependency at a time. The live tree already uses display IOMMU
  translation. The first trial enabled the built-in SSPM path.
  On that build MCUPM was disabled. Its client, tinysys IPI, RPMsg
  mailbox and MTK mailbox were modules with module loading locked.
  Check the dependencies separately from the failed SCP sensor trial.
  Keep UFS power gating separate. The live UFS node disables MCQ and
  omits `mediatek,ufs-rtff-mtcmos`.

### SSPM and SCMI

The [SSPM client](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-sspm.c)
uses a reservation the bootloader supplies at runtime. It writes a
header and end marker before sending the platform initialization
command. Before the first trial we ran the [read-only preflight](../tools/titan2_sspm.py)
on the existing IRQ-only handset. The single SSPM region matched the
pinned 1,114,112-byte layout. It was marked `no-map`, non-reusable and
disjoint from the other fixed reserved ranges in the live tree. The
mailbox and platform feature ID also matched. Do not infer a new
handset's live reservations from an offline DTB.

On the host, add `--sspm` to the [two-entry IRQ-only build](graphics.md#mt6363-key-interrupts).
The [menu builder](../tools/titan2_gpu.py) changes only the status of the
tinysys mailbox, SCMI and SSPM nodes in the Debian tree. Two unsigned
builds matched. The kernel, paired initramfs, menu and USB Rescue stayed
identical. The 209 host tests and nine synthetic encrypted QEMU scenarios
do not exercise the physical firmware.

After a single `boot_a` update, the handset reported a live SSPM,
accepted platform initialization and set the time base. Check all three
results. Binding alone does not guarantee firmware acceptance. The
module lock stayed on. MCUPM, the CCCI device and the SCP sensor stack
remained inactive in Linux. Neither the UFS nor charger policy changed.

In a 20 s RTC trial on battery, GNOME released its last delay inhibitor
(the lock screen) about 1.2 s after the request. The SSPM time base froze
and resumed. The RTC woke the same boot after 17.619 s in the SoC.
The desktop was locked, SSH responded and both Btrfs mounts and swap
were present. Kernel errors, failed system units and the RTC alarm slot
were all clear. Neither the 26 MHz clock nor Vcore turned off. The
firmware still reported modem requests and `ARE_ACK=1`. This run did
not establish a standby power improvement.

### MCUPM time base

The [MCUPM client](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-mcupm.c)
talks to firmware that is already running. It uses a different transport
from SSPM. To test it separately, run `tools/titan2_sspm.py --mcupm`
with Python 3 on the running SSPM build. It checks the reservation again,
requires the SSPM path active and the MCUPM node disabled, and matches
all eight mailbox ranges, register names and interrupt assignments.
Also verify that the firmware accepted SSPM initialization and resumed
its time base before continuing.

For the IRQ-only kernel build add `TINUX_MCUPM=1`. This changes just
`MTK_MBOX`, `RPMSG_MTK_MBOX`, `MTK_TINYSYS_IPI` and `MTK_MCUPM` from
modules to built-ins. Keep the module lock and sensor exclusion. Use
`--sspm --mcupm` with the corresponding menu build. Only MCUPM changes
status relative to the SSPM tree. The initramfs carries the updated
kernel configuration digest. Preserve the previous signed image off
the handset. The [UFS option](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/ufs/host/ufs-mediatek.c#L1300-L1306)
can cycle storage power at probe and requires independent review.

On the first hardware boot the client registered eight IPI channels,
received a positive firmware response and set the time base. Both SSPM
and MCUPM froze and restored their time bases across a 20 s RTC test on
battery. The MT6685 alarm arrived on time, with a single wake interrupt.
The kernel reported one successful suspend, no failures and a locked
desktop. Both Btrfs mounts, the 8 GiB swapfile and SSH were available
again. The entry-time UFS gate still blocked Vcore.

| Tested configuration | SoC sleep | Change in boottime minus monotonic | 26 MHz off | Vcore off |
| --- | ---: | ---: | ---: | ---: |
| SSPM | 17.619 s | 17.621 s | 0 | 0 |
| SSPM and MCUPM | 17.976 s | 17.979 s | 0 | 0 |
| SSPM, MCUPM and UFS retention | 18.181 s | 18.183 s | 0 | 0 |

These runs establish timed wake and firmware communication. The
off-time counters still show shallow sleep. The difference in elapsed
time includes variations in desktop preparation and RTC rounding.

The first MCUPM boot also logged an invalid resource followed by a
missing init register for mailbox 0. The [MT6878 client](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-mcupm.c#L374-L398)
documents the absence of this register. The pinned
[mailbox adjustment](../tools/titan2_mbox.py) skips mapping that absent
optional resource. It rejects writes to a missing register and still
fails probe if a declared init resource cannot be mapped. No new
register address or firmware command is introduced.

### Interpreting the sleep counters

Read the last completed pair from the same boot. In the platform
driver's `*low-power-manager/lpm/` directory, compare `seq` in
`last_entry` and `last_wake`. Use the entry for resource requests and
the wake record for elapsed time, `26m_off_ticks`, `vcore_off_ticks`
and `deepest`. Check the change in `suspend_stat` as well. Wake-side
request bits can reflect devices already resuming.

On the SSPM-only run the firmware's software requests were empty.
The separate [hardware clock gate report](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L1647-L1700)
at suspend entry identified `vcore[0] 0x00000010 (ufs0)`. It computes
the intersection of gate status and settings. This is an entry sample.
It does not identify the only blocker or how long it persisted.

The running host already used runtime PM with both runtime and system
targets at level 3 (SLEEP and HIBERN8). The host and three SCSI devices
were observed runtime suspended. UFS link sleep and turning off the
controller's power domain are separate steps. The [same-board UFS option](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-all.dts#L119-L129)
also changes [runtime suspend and resume](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/ufs/host/ufs-mediatek.c#L2498-L2535).
Any later test must account for the live encrypted root and swap even
before the first screen-off test. Keep the PLL abort guard, storage
checks and normal firmware masks intact.

### UFS retention trial

The opt-in `--ufs-retention` switch in [the builder](../tools/titan2_gpu.py)
requires the MCUPM profile. Relative to that tree it adds only
`mediatek,ufs-rtff-mtcmos` on the existing host. Keep MCQ disabled and
preserve the existing rail configuration. The intent is to gate the
host power domain while holding state in retention flip-flops. This
does not request a power cycle of the flash memory itself. The [driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/ufs/host/ufs-mediatek.c#L2463-L2535)
skips a redundant system transition if runtime PM already suspended
the host. It does not check the firmware return value. Actual power
savings require independent measurement.

The [disk guard](../tools/ufs_retention.sh) runs at each boot of this
profile after normal read-only checks of the layout and LUKS identity.
It waits up to ten one-second intervals for runtime suspend, then uses
direct I/O to read the five pinned GPT regions again. The host must
be active after the first read. Size and digest checks must pass,
followed by the original whole-device read-only check, before the
normal path can open the write window for userdata. This adds some
boot latency. It cannot protect against a failed driver probe, a hung
read or later I/O failure. Keep both previous signed images offline.
A rollback restores boot code only.

For an attended test, watch for `TINUX_UFS_READBACK_OK` before
`TINUX_USERDATA_RW`. A rejection at `ufs-controller`, `ufs-idle` or
`ufs-readback` must never prompt for the disk passphrase. Use the
known-good boot image to recover. After a successful boot verify Btrfs
device error counters and kernel I/O errors before and after a wake.
Do not force power domains off or mask hardware requests.

Pass `--retention` to the encrypted QEMU suite to repeat the tests.
The [fixture](../tests/retention_qemu.py) models PM status in RAM and
uses real direct reads on the virtual UFS disk. The suite exercises
twelve scenarios. Failure to suspend, failure to resume and a mismatch
on the fifth read each stopped with zero observed writes, before the
prompt. The guest does not exercise MediaTek power hardware.

The first UFS retention boot passed the read-only guard. The kernel
logged runtime suspend 6.475 s after boot and verified readback at
6.613 s. GNOME, key-only SSH, both Btrfs mounts and the swapfile were
available after unlock. The two probe errors disappeared. Both firmware
clients replied and MCUPM registered all eight channels. The kernel log
contained no errors. All five Btrfs device error counters were zero.

The first 20 s battery RTC test woke on schedule with the desktop
locked, no pending alarm and SSH back. The interval includes GNOME
preparation and rounding to the alarm second. The clock delta was
18.183 s. Both firmware time bases resumed. There were no new kernel
errors or Btrfs device errors. This is one short test on one handset.

At entry the low power-domain status word changed from `0x3f` on
the preceding kernel to `0x0f`. Neither `ufs0` nor `ufs0-phy` was
listed as powered. The BL31 view showed no blocking PERI or hardware
clock gates. The SPM still reported no off time for either 26 MHz or
Vcore and `deepest=0`. The change removed the observed UFS blocker.
Standby energy savings remain unmeasured.

### Next sleep comparison

- The [same-board clock defaults](https://github.com/Serlk/titan2-linux/commit/15a27e9b154fa6b5120f16bc5768ca3badfae0fa)
  match. All CPUs were marked for system suspend. UNIVPLL, MMPLL,
  MSDCPLL and UFSPLL read off at entry. There were no software
  requests. Keep the PLL abort guard and the standard request masks.
- On installed Debian the APU completed its initial deep idle handshake
  before suspend. [Early RAM boot](ram-window.md#apu-readiness-before-the-ram-window)
  has different timing.
  [Serlk's measurements](https://github.com/Serlk/titan2-linux/commit/774ab96665320dbd6481c917f3de1175a2adace7)
  show that both ARE bits are high while awake. The SPM drops REQ
  later in the bus transition. The entry sample alone cannot prove
  that ACK was stuck.
- The MD requests remained, including 26 MHz and Vcore. The separate
  SRCLKEN_RC snapshot showed FPM requests from md1, md2, md3, mdrf
  and mmw. During the UFS trial the LK header reported a loaded image
  even though Linux had the modem node disabled. This is a lead only. [CCCI suspend](https://github.com/Serlk/titan2-linux/commit/92294c1)
  leaves LK's modem alone. A passive probe alone cannot release
  these requests. The [CCIF clock release](https://github.com/Serlk/titan2-linux/commit/74872db)
  runs after the modem reaches READY under Linux.
- Do not use a start/stop cycle as a passive test. The [power
  sequence](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_fsm.c#L401-L443)
  changes the domain, clocks and flight mode. The driver documents
  a missing downstream UFS I/O hold during that change. Account for
  both the encrypted root and swap before considering it.

### What the upstream low-power comparison measures

Serlk's [short s2idle report](https://github.com/Serlk/titan2-docs/blob/main/docs/STATUS.md)
records 74–83% residency across seven short sleeps. It does not give
the modem state for each run or a standby current. Its
[test script](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/netroot/t2-s2idle-test)
defaults to leaving the radio alone. With `MODEM=off` it asks an
already managed modem to enter low power and later asks it to return.
The CCCI handoff and the subsequent radio policy are separate steps.
Reproduce a managed low-power comparison only after a verified start
and an independent wake test. Keep the PLL abort guard enabled.

The [passive attachment on the phone](ram-window.md#passive-attachment-on-the-handset)
also showed zero off-time for both resources. Registering the power
domain without starting the transport leaves the LK requests visible
at entry and return. The later [RAM handoff](network.md#first-ready-on-the-handset)
reached READY and released the CCIF request. The PLL guard refused
entry before there was a valid sleep interval. Check the
[clock refusal reason](network.md#reading-a-refused-suspend) next.

### Passive CCCI sleep result

With only the [modem probe](network.md#passive-modem-probe) added,
a 20 s battery alarm woke the same kernel after 17.893 s of SoC sleep.
The clock delta was 17.895 s. The RTC interrupt count increased by
one. The session locked, SSH recovered, both firmware time bases
resumed and no alarm remained. Both mounts and 8 GiB of swap were
available. The kernel, Btrfs device and failed unit counts were clean.

CCCI reported `lk-owned` on both suspend and resume. The firmware took
the system-suspend path. UFS stayed clear of the clock check and MD
requests persisted. Both off-time counters and `deepest` were zero.
Binding the driver was insufficient. This trial cannot isolate the
modem as the only cause. Review the [same-device UFS dependency](network.md#modem-power-and-ufs)
before considering a change of modem power.

### Remaining checks

- Let the charge level drop again before testing PD. With the phone awake
  and attended, compare battery current and remaining charge over time
  on a known source. Check cell voltage, temperature, input limits and
  fault messages. Stop on abnormal heat, faults or unexpected sourcing.
  The near-full samples cannot establish sustained charging or termination.
- Keep physical Fastboot available and repeat cold boot after kernel changes.
  Leave USB storage disconnected at boot. The UFS guard intentionally
  refuses ambiguous SCSI hosts.
- Deep sleep, overnight charging, heavy load and long-term safety remain
  unverified. Keep sleep charging disabled.

### USB PHY debugfs diagnostics

The first two boots of the timed GPU menu each logged seven
`debugfs` errors. On the first boot they appeared at 1.8006–1.8067 s.
The names were `type`, `vrt`, `term`, `efuse`, `intr`, `discth` and
`preemph`. All reported an existing file in the same USB 2 PHY directory.
The PHY had two live consumer links, MTU3 and the MT6375 charger.

The [T-PHY lookup](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/phy/mediatek/phy-mtk-tphy.c)
calls `phy_debugfs_init` on each successful translation. The USB 2 path
creates the type file and six tuning files. The PHY core owns the directory
for the PHY lifetime. A second lookup can thus repeat all seven names.
The debugfs helpers return no error to this driver. The same boot still
reported a device role, net battery current and no charger faults.

### Single registration on the installed kernel

The [T-PHY change](../tools/titan2_tphy.py) adds a flag to each
zero-initialized PHY instance and checks it only inside debugfs setup.
The [PHY provider mutex](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/phy/phy-core.c)
serializes translation calls. Every consumer still gets normal property
parsing, calibration and role handling. Keep errors visible. The helper
rejects modified or unknown source. Check upstream before carrying it
to a different kernel revision.

For the [installed GPU profile](graphics.md#offline-kernel-preparation),
supply `TINUX_TPHY_DEBUGFS=1` to `tools/build_kernel.sh` in the isolated
build guest. Include `tools/titan2_tphy.py` beside the build script or
in the staged config directory. Omitting the flag retains the previous
kernel source. Use the new kernel digest and the same timed loader.
The signed candidate changed only the Debian kernel in the unpacked menu.
The device trees, loader, menu configuration, initramfs and rescue kernel
matched the previous build. The kernel configuration also matched.

A host test exercised repeated lookups on two synthetic instances.
The encrypted QEMU suite passed all nine scenarios. After updating
`boot_a` on the phone, the build ID matched, both PHY consumers were
present, all seven debugfs files remained and the duplicate count went
from seven to zero. The console log level stayed at 4. We inspected file
presence only, without reading or writing tuning registers.

In the same boot, the phone reported device role on the computer port,
the configured charger limits and no charger faults. Wi-Fi SSH, clock
sync, swap and the Mali pixel readback worked. The earlier 9 V and
keyboard-host tests have not been repeated on this build.

### USB host disconnect

A keyboard worked on the original power build and again after the
[boot probe fixes](drivers.md#select-the-guarded-probe-build).
The boost regulator switched off and the phone returned to sink and
device roles. A retrospective check of 22 boots found a later failure
in both of those runs. The xHCI Stop Endpoint command timed out 5.28
and 5.45 seconds after the disconnect message. The kernel declared the
host controller dead. The phone could still charge and accept SSH.

The [USB core](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/usb/core/hub.c)
logs disconnect before tearing down endpoints. The
[MTU3 role worker](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/usb/mtu3/mtu3_dr.c)
can switch the shared port to device mode while cleanup is pending.
The timing suggests a race. The logs alone cannot prove the cause.

To build the isolated trial, add `TINUX_OTG_HANDOVER=1` to the
guarded probe configuration and stage [the helper](../tools/titan2_otg.py)
beside the other source helpers. Add `--otg-handover` to the menu
builder's `--boot-probes --bluetooth --native` arguments. The two
kernels use separate digest checks. The sensor experiment stays off.

The candidate keeps the initial controller registration. On this
single-port layout TCPM owns VBUS. When leaving an actual host session,
remove only the xHCI child before forcing device mode or switching the
PHY. Its [remove callback](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/usb/host/xhci-mtk.c)
runs [usb_remove_hcd](https://docs.kernel.org/driver-api/usb/usb.html#c.usb_remove_hcd).
The next host request re-creates the child after restoring the host mux
and requires a bound driver. The role worker does not change the PD
contract, charger limits or the physical boost control.

On the phone, use Wi-Fi for inspection and keep USB login off.
Start with the computer cable. Check a low-power keyboard twice,
including the intervening return to a computer. Verify host and source
roles, boost and HID binding each time. After each removal allow at
least ten seconds for a delayed error. Check for a disabled boost,
device and sink roles with the computer attached, and no new endpoint
timeouts or host controller faults. A missing xHCI child is expected
between host sessions after the first removal. Confirm actual typing
locally. Avoid collecting input events and device identities.

#### Two keyboard cycles on the handset

The signed trial kept both menu entries, USB Rescue, the Debian
initramfs, DTB and kernel configuration unchanged. After a fresh
login the live build ID matched. The operator typed successfully
on both attachments, with a return to the computer between them.
Each time the phone became host and source, one keyboard interface
bound to USB HID, and the measured bus voltage was about 5.06 V.

The USB bus was removed 354 ms and 295 ms after the corresponding
disconnect messages. On the second connection a fresh xHCI child
bound and registered a new bus. After each keyboard removal we
observed the computer connection for over 20 seconds. The phone
reported sink and device roles with boost disabled. No endpoint
timeouts, dead controllers, kernel errors or failed units appeared.
Wi-Fi and SSH stayed available. These checks did not enable the
serial login gadget or repeat the 9 V PD negotiation.

There are still dummy regulator warnings. The live board has a
`vusb33-supply` on MTU3 and the TCPC points to the charger boost
regulator. The xHCI child has no independent supplies. A fresh
probe asks for both `vbus` and `vusb33` again. Keep the observed
topology and verify actual boost state on both sides of a role
change. Do not add a second VBUS controller to silence the warning.

For a repeat test, start from a fresh boot, keep the phone awake,
and perform the two cycles above. Run [the post-check](../tests/otg_cycle.py)
on the phone via an established SSH session with `python3 -IB -` and
the script on standard input. It needs read access to the kernel ring
buffer. It reports the two teardown times and keeps device names and
the kernel log on the phone. A missing event, extra cycle or short
observation fails the check. Confirm the intervening return to the
computer and the two typing results separately.

## RAM comparison

The [RAM-only UFS and modem protocol](ram-window.md) adds a matched
battery-only control and a separate MD shutdown trial. Use the passive
probe as the fallback. The [handset control](ram-window.md#handset-control-result)
slept for 19.061 seconds. A [second control](ram-window.md#handset-guard-after-apu-initialization)
waited for automatic APU deep idle and slept for 18.747 seconds. Both
recorded zero 26 MHz and Vcore off ticks. The
[shutdown trial](ram-window.md#handset-shutdown-attempt) yielded no
usable measurement or confirmation of a reset. Keep that profile out of board builds.
The installed power policy excludes all three tests.

## Cellular standby on Debian

The [CCCI replay](network.md#replaying-ready-and-system-sleep) and
[power domain tests](network.md#keeping-the-modem-domain-on-during-sleep)
cover different layers. Check both wake routing and firmware clock
requests. The reader now labels the driver's software flag
`ccif_request released` instead of `ccif_clock released`. Only the
platform counters characterize 26 MHz and Vcore residency here.
A held request invalidates a sample in any modem state.

Keep GNOME, logind and the existing power key policy. Use the
[Serlk sleep broker](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/powerd/README.md)
as a reference for events. Do not add another writer to `/sys/power/state`.
The upstream [status report](https://github.com/Serlk/titan2-docs/blob/c5efd47f5de3e1d00cab8711050aed48f27332be/docs/STATUS.md)
describes seven short sleeps with 74–83% residency and separate call and
SMS wake tests. The registration state during the seven samples and
standby current are unknown. Compare workloads before comparing results.

For an approved installed-system trial, keep both reader files together
in a trusted location on the test phone. Run
`python3 -IB tools/titan2_md_sleep.py` with permission to read the existing
CCCI debugfs FSM. It waits up to sixty awake seconds for one independently
requested suspend. It does not mount debugfs, initiate sleep or send a
modem command. Run it locally to avoid waking the phone with SSH traffic.
It prints only selected status fields and stores no raw FSM dump.

- Check [paired platform evidence](ram-window.md#paired-sleep-measurements)
  and the CCCI interval on the same boot. An exception, transition,
  busy reader, extra cycle or held boot clock invalidates a READY sample.
- With passive CCCI, modem sleep duration is unavailable. Once READY, the
  [driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_md.c#L191-L221)
  cannot distinguish continuous wakefulness from an unfinished sleep
  when the record counter does not advance. Keep missing, unchanged or
  clamped records unavailable. CCIF activity alone cannot identify a call.
- Compare LK ownership, verified power-off, a completed boot before radio
  commands, then authorized single-SIM registration and IMS. Track wake
  failures, long-window battery use and missed calls alongside residency.
  Never power-cycle the modem automatically at suspend.

When cellular service is ready, use ModemManager events with logind
inhibitors during call setup, ringing and calls. Bound the processing
time for SMS and routine updates. Check GNOME lock-screen ringing, audio
in both directions, message delivery, continued registration and return
to sleep. This policy is a design target. On the restored phone the
reader recognized the passive FSM and both initial LPM records at
sequence zero. A [paired passive interval](#passive-debian-entry-votes-on-the-handset)
has since been recorded. READY remains synthetic. The reader does not enable telephony.

### Checking the sleep profile

Before comparing a passive boot with READY, use the same installed
[reader](../tools/titan2_md_sleep.py) with `--check` to compare the 15
[MT6878 LPM parameters](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L77-L260)
and check CPU counter availability. This option exits immediately and
reports only differing parameter names. Investigate differences before
either run. It never applies settings.

Use `--profile` for an independently requested single suspend. It requires
the reference values at both reads, CPUs 0 through 7 online and a stable
set of idle states. It reports the change in each CPU state's
`s2idle/usage` and `s2idle/time`. The [kernel](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/cpuidle/cpuidle.c)
counts completed callbacks and elapsed microseconds. A CPU can enter
more than once. Times overlap across CPUs. Do not sum them or use them
in place of 26 MHz and Vcore residency. Compare zero entries with the
BL31 path, MCUSYS delta and any wake activity. Even full participation
cannot establish what each client requested during sleep.

The phone matched all 15 defaults and exposed 40 CPU/state pairs.
An [installed observation](#passive-profile-and-platform-readback)
recovered platform evidence only. A [later interval](#paired-cpu-and-firmware-sleep-on-the-passive-handset)
has complete per-CPU and firmware deltas.

The [platform](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L2073-L2082)
increments the sequence at entry. The [kernel](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/kernel/power/suspend.c#L560-L647)
thaws tasks before recording the result. For a single new platform
sequence with no change to Linux success or failure, the reader now
rechecks every 50 ms for up to two awake seconds. It still requires
one success, no failures and one new sequence, stable through capture.
Record the fixed failure stage on stderr. Do not forward debugfs
contents or assume that the phone failed to wake if the observer exits.

If the observer rejected a measurement, first confirm the boot identity
and expected sequence independently. On the same boot,
`python3 -IB tools/titan2_md_sleep.py --last-seq N` accepts only the
current platform pair for that sequence. It checks both records, the
suspend path, abort status, request masks, timing and stable counters.
The output is labelled `platform_only no_interval_deltas`. Sequence
numbers repeat across boots. This option cannot recover CPU, CCCI
or cumulative firmware deltas, and never triggers a second suspend.

### Which requests count at suspend entry

The installed-system reader now includes Serlk's
[request decoder](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L1842-L1883)
for both snapshots. `entry_spm_honours` gives the requests that the
power manager takes into account. `entry_spm_masked` gives the ignored
ones. For MD the reader also cross-checks each decoded list against
bits 24–31 of word 9 and bit 0 of word 10 in both 13-word arrays.
An asserted source mask bit enables the corresponding request. Other
requesters can have multiple channels for one resource, so the same
name can legitimately occur in both lists. Keep the wake snapshot
separate. A modem that just woke the processor may already have new
requests. Two snapshots cannot establish continuous activity.

For each of `vcore`, `bus26m` and `syspll`, compare the entry constraint
flags, check and block masks and named clock gates or PLLs against
[firmware entries and residency](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L2007-L2029).
The reader subtracts the two [suspend_stat](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L2703-L2735)
samples for MCUSYS, 26 MHz and Vcore. Keep these cumulative counters
separate from idle statistics. Each duration has already been truncated
to milliseconds. Use the paired 32,768 Hz off ticks for percentages.
`deepest` is a flag. A positive value alone gives no duration.

A missing record, inconsistent MD decoding, a counter decrease or a
second suspend invalidates the comparison. The earlier RAM results
contain raw requests and off ticks only. Their mask state is unknown.
Never change a mask to manufacture residency.

### Passive Debian entry votes on the handset

The first paired observation used the restored two-entry build on
battery, the logged-in GNOME session, a 20-second RTC deadline and
passive CCCI. The first cable check still saw external power and stopped
before arming an alarm. The retry saw battery power and no USB role.
The same boot resumed with the screen locked, the alarm empty, the
system running and no kernel errors or Btrfs device errors reported.

| Measurement | Result |
| --- | --- |
| BL31 path and wake source | `suspend`, `EINT_EVENT_B` |
| Timer and firmware MCUSYS delta | 445,245 ticks, 13,587 ms, one entry |
| 26 MHz and Vcore | Both had zero off ticks and no change in firmware counts or duration |
| Deepest state | 0 |
| Modem | LK-owned. Modem sleep time unavailable |
| Entry software requests | None |
| Entry MD requests honoured by SPM | APSRC, DDREN, EMI, INFRA, 26M, 26M1, VCORE and VRF18 |
| Other honoured requesters at entry | `cg_check`, `mcupm`, `mcu`, `sspm` |
| Masked at entry | `mcusys(apsrc,ddren,emi)` |

The RTC interval includes preparing for sleep. This sample cannot
attribute the difference between the deadline and MCUSYS time to any
one service. The three constraints had `sw=1 fw=0 forced=0`. Check
values in Vcore, bus26m and syspll order were 1, 1 and 0. All three
block masks, entry counts and residency values were zero.
The [Serlk suspend path](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L2084-L2109)
uses the SW bit to decide whether to enable each constraint.
The [downstream MT6878 debug reader](https://github.com/NothingOSS/android_kernel_device_modules_6.1_nothing_mt6878/blob/29f8208febe62c2cab173a149fb1bb5cce16db19/drivers/misc/mediatek/lpm/modules/debug/v2/lpm_dbg_rc_fs.c#L251-L258)
also uses that bit for its enable display. Other SoCs differ in
[firmware readiness criteria](https://github.com/ARM-software/arm-trusted-firmware/blob/master/plat/mediatek/drivers/spm/mt8188/mt_spm_constraint.h#L28-L41).
The exact MT6878 BL31 decision remains unknown.

The power manager accepted all eight observed MD requests at entry.
Other clients also requested resources, including 26 MHz and Vcore.
[Serlk samples before the final CPU suspend markers](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L2425-L2459).
The sample cannot establish which requests persisted once all CPUs
stopped. Compare the same fields after a verified READY handoff.
Leave PLL abort checks and request masks intact.

### Passive profile and platform readback

On battery with the passive driver, a 20 s RTC trial advanced the
Linux success count and platform sequence once on the same boot.
The failure count stayed zero. The desktop was locked on return,
SSH recovered and the alarm was clear. Kernel error and Btrfs device
checks were clean. Separate checks before and after the trial matched
all 15 Serlk parameters.

The observer rejected the interval and its wrapper discarded stderr.
A counter timing race is possible. The rejection stage is unknown.
The stable entry and wake records supplied the following evidence.

- BL31 used `suspend`, with no abort and wake source `EINT_EVENT_B`.
  The timer reported 589,239 ticks (17,982 ms). Both off counters
  and `deepest` were zero.
- SPM honoured the same eight MD requests at both boundaries.
  Other entry requesters included `cg_check`, `mcupm`, `mcu` and
  `sspm`. No software request was recorded. Vcore, bus26m and syspll
  had zero block masks and zero entries.
- The post-wake FSM was LK-owned with its CCIF clock request released.
  Only cumulative CPU counts survived. Leave this interval's per-CPU
  activity, modem sleep duration and MCUSYS delta unreported.

The revised reader passed synthetic delayed, missing, extra and failed
outcomes and rejected mixed, aborted or stale records. A [later trial](#paired-cpu-and-firmware-sleep-on-the-passive-handset)
used the revised reader on the handset.

### Separating clock and Vcore requesters

The reader cross-checks the honoured and masked clients of `26m`,
`26m1`, `26mb` and `vcore` against the
[MT6878 request fields](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L661-L918).
It applies each source mask before combining channels. The
`entry_clients_*` and `wake_clients_*` lines list only honoured clients.

Regrouping the saved labels from the 17.982 s passive trial gives the
following comparison. The raw arrays for other clients were not retained,
so the initial regrouping could not check those clients against the raw
bits. The [later readback](#clock-and-power-evidence-from-the-passive-handset)
performed the check locally on the same boot.

| Resource | At entry | At wake |
| --- | --- | --- |
| 26m | cg_check, md, sspm | cg_check, mcupm, md, sspm |
| 26m1 | md | md |
| 26mb | none | none |
| vcore | cg_check, md | cg_check, md |

Even with MD absent, the entry sample contains other requests for
26 MHz and Vcore. It cannot predict which requests would remain if
the modem changed state. Do not ignore a requester or force a clock
off to improve the counters.

With approval for a local kernel journal read, use
`python3 -IB tools/titan2_md_sleep.py --last-seq N --clock-gates`
on the same boot. The optional [journal query](https://manpages.debian.org/trixie/systemd/journalctl.1.en.html)
selects five LPM messages per suspend. These messages lack sequence numbers.
Require complete ordered history from sequence one, capped at 64 pairs
to bound the query. Match both lists of votes, wake sources, elapsed
time, off percentages, deepest flag and wake requests to the latest
platform records. If matching fails, leave gate evidence unavailable.
The ordinary profile and platform readback do not query the journal.

Serlk's [gate report](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L1128-L1153)
uses **one to ignore** a gate. Verify `open & ~mask` separately for
26 MHz and DDREN. The reader reports counted
[clock names](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/clk/mediatek/clk-mt6878-infra_ao.c#L91-L123)
and the number of unnamed bits. It covers four banks. The fifth bank,
including `ifrao_dpmaif_26m`, and other power or busy sources are outside
this measurement. An empty list does not rule out `cg_check`.

Offline comparison against the pinned C decoder passed 832 single-bit
inputs and 1,024 mixed inputs. The pinned gate formatter with simulated
registers matched 256 sets across four banks and twelve named clocks.

### Clock and power evidence from the passive handset

The 17.982 s sample was still the last completed suspend on the same boot.
A later read-only check matched the filtered journal to that pair. It
verified the request arrays against the decoded clock and Vcore clients
at both boundaries. There was no additional suspend in this readback.

| Signal | Entry | Wake |
| --- | --- | --- |
| Named infrastructure clocks counted for 26 MHz and DDREN | 8 CCIF gates, CLDMA and DPMAIF main | Same ten plus `ifrao_dma` |
| Counted positions without a name in the pinned clock table | 113 per mask | 113 per mask |
| Domain appearing only in the primary status | `md1` | `md1` |
| Domain where control ACK differed from primary status | `mfg0` | `mfg0` |
| Primary status after the 26 MHz domain mask | `emi0` only | `emi0` only |

The old host filter omitted all four long clock lines. Checking the
same pair again with a structured result recovered the missing fields.
The reader now keeps every known name and a count of unnamed positions.
Reserved bits can contribute to that count. It is not a device count.
The extra DMA clock at wake is consistent with restoring the
[unused gates](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L119-L133).
The two samples cannot show whether any of those gates stayed open
throughout the sleep. Serlk [leaves CCIF clocks on at stop](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/net/wwan/mtk_ccci/mtk_ccci_ccif.c#L655-L667).
A counted gate does not establish a Linux owner, an active transfer
or permission to shut off a modem clock.

Use `--last-seq N --power-path` with the same permission and boot
checks as `--clock-gates`. This includes the clock report and matches
eight filtered messages per cycle, adding both
[power-domain records](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L1171-L1202)
and the [BL31 entry view](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L1647-L1700).
The reader rebuilds the lists from the status bits and the preceding
26 MHz masks. A full domain buffer could lose an ACK warning, so the
reader rejects it. Mismatches leave the domain result unconfirmed
and appear by name in `domain_detail`. The busy mask alone cannot
identify an active user.

- The [MT6878 modem domain](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mt6878-pm-domains.h#L198-L227)
  uses the first ACK at `0xe00` for both checks. Its
  [power sequence](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mtk-pm-domains.c#L975-L1006)
  uses only the first power request. A missing second summary bit
  alone does not establish a modem failure.
- The [GPU domain](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mt6878-pm-domains.h#L270-L281)
  uses two local ACKs at `0xeb4`. The generic LPM log compares
  only the first with an assumed summary bit. The
  [downstream GPU diagnostics](https://github.com/NothingOSS/android_kernel_device_modules_6.1_nothing_mt6878/blob/29f8208febe62c2cab173a149fb1bb5cce16db19/drivers/gpu/mediatek/gpufreq/v2/gpufreq_mt6878.c#L229-L245)
  also inspect XPU status. The mismatch cannot determine GPU residency.
- BL31 reported no blocking PERI requests or hardware clock gates at
  entry. It separately noted EMI0, which SPM handles during the transition.
  An unsupported view is reported separately. This is compatible with
  active SPM requests and zero measured off ticks. Keep all masks and
  protections intact.

With simulated inputs the pinned power formatter produced 510 complete
records that matched and two truncated records that were rejected.
The readback provides no evidence of a radio transition or peer drain.

### Paired CPU and firmware sleep on the passive handset

One battery-powered GNOME suspend used a 20 s RTC deadline. It was
bracketed on the same boot by Linux success/failure and LPM sequence
counts of 4/0/4 and 5/0/5. The preceding 927 ms sleep had already
finished when observation began. It is excluded from the deltas.
The deadline matched to one-second precision. The RTC was clear,
GNOME was locked, SSH returned and the system was running. The
kernel error and Btrfs device checks were clean.

| Paired measurement | Observation |
| --- | --- |
| Profile | All 15 parameters matched at both ends. All 40 CPU/state pairs were available |
| CPU 0 through 6 | One completed s2idle callback each at state 5 |
| CPU 7 | Two completed callbacks at state 5 |
| States 1 through 4 | No new entries |
| BL31 and wake | `suspend`, `EINT_EVENT_B`, 585,842 ticks |
| Firmware | One MCUSYS interval of 17,878 ms. Both 26 MHz and Vcore recorded zero entries, milliseconds and off ticks. `deepest 0` |
| Modem | `lk-owned`. Sleep duration unavailable. The same eight MD requests were honoured at both boundaries |

The state 5 time deltas ranged from 96 to 561 microseconds per CPU.
[CPUIdle](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/cpuidle/cpuidle.c#L133-L192)
uses the local scheduler clock and charges the requested callback on
return. The [last CPU to freeze](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/kernel/time/tick-common.c#L519-L573)
suspends the [scheduler clock](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/kernel/time/sched_clock.c#L279-L310).
These deltas can be very small even when the platform timer advances
for seconds. Two entries on a CPU do not mean two system suspends.

The [clock and domain comparison](#clock-and-power-evidence-from-the-passive-handset)
matched again, including the unconfirmed MFG0 status. At entry SPM
honoured 26 MHz requests from `cg_check`, `md` and `sspm`, and Vcore
requests from `cg_check` and `md`. At wake `mcupm` also requested
26 MHz. No CPU missed the callback in this interval. Keep this as
the passive control for a future radio-off or READY comparison.
It does not identify a sole blocker or establish peer inactivity.

### Modem and APU handshakes on the passive handset

The [reader](../tools/titan2_md_sleep.py) accepts `--last-seq N --handoff`
for the latest platform sequence in the current boot. It includes
`--power-path` and pairs 14 ordered kernel messages per sequence.
It rejects missing, extra and reordered records, inconsistent bit
decodes and oscillator lines that reach the kernel buffer limit.
It reports selected flags, requester counts and clock names without
printing register dumps. This mode does not trigger another suspend.

The same 17.878 s interval above gave the following readings while
the modem remained under LK control.

| Observation | Entry | Wake |
| --- | --- | --- |
| AP modem source request, ACK, wait | 0, 1, 0 | 0, 1, 0 |
| APU ARE request, ACK, active | 1, 1, 0 | 1, 1, 0 |
| APU Vcore isolation, SRAM mux | 0, 0 | 0, 0 |
| DCXO request flag | Clear | Clear |
| Full-power requests | 6 including md1, md2, md3, mdrf | Same count and MD subset |
| Software full-power settings | 9 including the same MD subset | Same count and MD subset |
| Software mode selected | None | None |
| Enabled among the four sampled PLLs | None | UNIVPLL and MMPLL |
| CON0 bit 0 among those PLLs | Clear on all four | Clear on all four |

- The AP request was clear despite its ACK. The four MD labels are
  [oscillator inputs](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L1305-L1325).
  Their software settings alone do not show an active override.
- The [entry warning](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L1503-L1521)
  is expected for the sampled ARE ACK. Serlk
  [observed both ARE bits high while awake](https://github.com/Serlk/titan2-linux/commit/774ab96665320dbd6481c917f3de1175a2adace7).
  Neither sample shows whether the ACK followed the later request change.
- The entry PLL enable word matched the expected sleep pattern.
  [Early resume restores the PLLs](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L2457-L2476)
  before the wake sample. Neither clock can be assumed to have run
  throughout sleep.

The off counters and `deepest` stayed zero. Keep the other SPM
requesters in the comparison. A future [managed modem trial](#what-the-upstream-low-power-comparison-measures)
should compare READY with low radio power under the same sleep
settings. Do not mask votes or cycle the domain on every suspend.

A separate host test ran the pinned kernel log formatters over
16,384 synthetic combinations. The reader rejected all 1,575
oscillator lines at the length limit. The remaining records decoded
successfully. No device registers were accessed in that test.

### Passive UFS idle control

The [two diskless idle samples](network.md#ready-across-cpu-idle-on-the-handset)
both had an honoured UFS 26 MHz request at entry and wake. Compare
the LK-owned sample first. Keep its display, multimedia, CPU hook
and PLL refusal settings. Only the UFS node changes from disabled
to okay in the device tree. Keep the
[Serlk controller retention and single queue settings](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-all.dts#L113-L122)
and use the pinned
[MediaTek host PM callbacks](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/ufs/host/ufs-mediatek.c#L2310-L2396).
No regulator, request mask or force-off override is added.

The optional fourth argument `--ufs-control` to
[the lab build](../tools/build_modem_ram.sh) enables the MTK and PCI
hosts. The default lab still excludes UFS. The dedicated
[archive](../tools/titan2_ufs_initrd.py) takes just the expected
geometry and GPT digests from the audited private installed initrd.
It excludes both MD service binaries, credentials, payloads and
unlock tools. The guard is built with `TINUX_PREFLIGHT` and has
no writable transition. The loader still has `UFS off` and reads
its pack only. The selected Linux kernel handles the controller.

[PID 1](../tools/titan2_ufs_control.py) requires a single matching
controller, all 80 block nodes read-only, no swap, the idle multimedia
leaves and an LK-owned modem. Probing starts before userspace can
lock the nodes. A read-only policy cannot guarantee media safety.
Use a separate attended decision for any handset run.

1. Wait for runtime suspend. Check the first direct read wakes the
   host and all five GPT regions match. Wait for runtime suspend again.
2. Use one RTC alarm and one hook-only freeze on battery. Keep the
   modem with LK. Recheck the lock and repeat the direct reads on
   return, even after a freeze refusal. Reject a missing reference
   clock acknowledgement, a bad digest or an unexpected firmware path.
3. Accept only the paired `idle` records. Compare request word 12 bit 0
   and its mask with the decoded UFS labels. Each `ufs_26m` pair is
   honoured then masked. `10` means honoured, `01` masked and `00`
   absent. The first pair is entry, the second wake. These are boundary
   observations. Neither a zero request nor a passing readback proves
   deep residency. Check both off counters and `deepest` independently.

[The synthetic test](../tests/ufs_control_qemu.py) takes a pinned
kernel, runtime, bootstrap, preflight guard and a new private output
directory. One and four ARM64 vCPUs each passed the passive USB
exchange on a PTY, selector restoration, five lock checks and two
sets of direct reads. A mismatched digest was rejected. Host traces
and disk hashes showed no media writes. The actual lab archive also
rejected both non-board guests. These guests cannot validate the
handset's power transitions or wake behaviour.

#### UFS idle on the handset

The passive trial with the Serlk UFS host enabled returned on the
BL31 `idle` path after 19,249 ms. All 80 block nodes were read-only
and the five direct GPT reads matched before and after the interval.
The host collected the result and verified the original Fastboot
device, port and A slot after the automatic return.

| LK-owned modem, idle path | Without UFS driver | With UFS retention |
| --- | --- | --- |
| Elapsed ms | 19,026 | 19,249 |
| UFS 26 MHz honoured / masked at entry | 1 / 0 | 0 / 0 |
| UFS 26 MHz honoured / masked at wake | 1 / 0 | 0 / 0 |
| MD 26 MHz and Vcore honoured at both samples | Yes | Yes |
| 26 MHz off ticks, Vcore off ticks, deepest | 0, 0, 0 | 0, 0, 0 |

The samples show the UFS request clearing without changing its mask.
They cannot establish which hardware kept resources on throughout
the interval. LK retained modem ownership. No payload was transferred.

#### UFS system suspend comparison

The distinct `RAM UFS suspend` entry keeps the same UFS kernel and DT.
It requires an explicit agreement between the command line and archive,
a different USB greeting and an unchanged Serlk `suspend_src_all=Y`.
Leave the selector alone for the one freeze attempt. Verify `bl31_path
suspend` in the actual wake record. A return on the idle path is a
rejection. Even a matched suspend record needs separate residency
evidence from the two firmware off counters and `deepest`.

On the handset the host verified the same kernel and DT as the
successful UFS idle trial. The passive USB exchange reached the
unplug prompt. The operator then saw a restart. No result came back.
This leaves the direct GPT reads, CPU entry, firmware path and
off-time counters **unknown**. The earlier diskless passive trial
also restarted. The symptom can occur with either UFS configuration
and without modem takeover. A common cause is unproven.

One subsequent tethered boot reused the same image to read the
[SPM step](network.md#reading-the-spm-probe-after-a-restart). It
reported `0.1` and returned to Fastboot. The value matches the
historical boot baseline. Do not retry the failed profile.

The [Debian control](#paired-cpu-and-firmware-sleep-on-the-passive-handset)
did return via the suspend program after 17,878 ms. The audited board
trees for that build and the RAM trial agree on the UFS node. They
differ in radio and audio availability and modem power-domain wiring.
The kernels and running services also differ. These comparisons do
not isolate a single driver.

#### UFS platform check

The `RAM UFS platform` profile isolates device suspension,
late clock and power preparation and device recovery on the same
UFS kernel and board tree. It preserves the storage guards and
LK modem ownership. The archived profile and `tinux.ufs_platform=1`
must agree. The separate `UFSPL` greeting leads only to `PMCHK`
and `TEST`. There is no modem payload, alarm or CPU sleep trial.

The [Serlk kernel](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/kernel/power/suspend.c#L398-L423)
checks the platform test after device noirq and platform preparation,
before the CPU sleep loop. The [LPM driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L2271-L2302)
takes its entry snapshot after the PLL checks and before applying
the per-CPU source selection. The all-CPU log describes intent.
Firmware wake data from this test cannot measure sleep.

The [reader](../tools/titan2_ufs_control.py) uses a private kernel
log cursor, checks message sequence continuity and matches eight
ordered driver lines against a fresh `last_entry` sequence of one.
It checks the selector immediately before freeze, restores it in a
cleanup block and requires unchanged s2idle counters on all CPUs.
A failed attempt still has to pass a second direct GPT comparison
before it can return the original rejection.

- The UFS pair shows honoured and masked 26 MHz requests. The other
  requester fields show honoured lines only.
- The primary, secondary and ACK disagreement vectors each list
  UFS0, UFS0 PHY, audio, VDE0, VEN0, DISP, MM_INFRA and MM_PROC
  from left to right. An ACK difference leaves that domain uncertain.
- The PLL flags test the enable pattern and the four sampled CON0 bits.
  The MD source vector gives request, acknowledgement and wait. The
  APU vector gives ARE request, ARE acknowledgement, active state,
  Vcore isolation and SRAM mux. An entry ACK alone cannot prove a stall.

A successful result ends in `TINUX_UFS_PLATFORM_OK no_cpu_sleep`.
It cannot prove which transition caused the previous restart. One-
and four-vCPU guests tested the selector round trip, USB protocol and
synthetic UFS readbacks.

#### UFS platform check on the handset

The host verified identical kernel and DT bytes across the idle,
system suspend and platform trials. The last trial returned
`TINUX_UFS_PLATFORM_OK no_cpu_sleep` over USB and automatically
returned to the same stock Fastboot device on the original port
and slot A. The modem remained under LK control. No calibration
payload was sent. All 80 block nodes remained read-only at the
checks. Both sets of five direct GPT reads matched the reference.

| Sample at platform entry | Result |
| --- | --- |
| UFS 26 MHz, honoured and masked | Neither asserted |
| Honoured 26 MHz | MD, cg_check and SSPM asserted |
| Honoured Vcore | MD and cg_check asserted |
| Primary, secondary and ACK difference | All eight bits clear in all three columns |
| PLL enable pattern and four CON0 checks | Passed |
| MD source and APU vectors | `010` and `11000` |

This sampled all eight listed domains off, including MM_INFRA and
the UFS pair. The reported request and handshake subset also
appeared in the [Debian trial](#paired-cpu-and-firmware-sleep-on-the-passive-handset)
that returned from the suspend program. These values alone cannot
identify the reset cause.

Device preparation and recovery worked in this run. The CPU sleep
loop did not run, so there is no RTC interval, firmware wake record,
off time or `deepest` measurement. Investigate the handoff to the
firmware suspend program and early resume next. Preserve the clock
and domain checks and avoid repeating the uncontrolled reset.

#### Serial device callbacks and the CPU handoff

Serlk's [t2-s2idle-test](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/netroot/t2-s2idle-test#L119-L134)
calls [t2-pmtest](https://github.com/Serlk/titan2-tools/blob/fd474ffcb63b75a736083e1a8ab9d86c9fefa7b2/tools/netroot/t2-pmtest#L99-L135).
By default that diagnostic runs device callbacks synchronously. The
earlier RAM trial left `pm_async` unchanged and did not report its value.
This difference suggests a test for ordering and timing. It cannot
establish that asynchronous callbacks caused the restart.

The separate `RAM UFS serial` entry requires `pm_async=1`, switches it
to zero for one 20 s RTC attempt and verifies restoration on return,
including a refused attempt. It uses `mem` with only `[s2idle]` available.
The same wakeup count check and alarm ownership rules apply. Serial
ordering applies to device PM callbacks. All eight CPUs still participate.
The modem remains with LK. Both direct GPT checks are required. Loader,
kernel, DT, request masks and PLL protections stay unchanged.

- Check all 15 pinned LPM parameters before and after. The kernel already
  uses [Serlk's all-CPU suspend source](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L2415-L2476)
  after clock preparation. Restore runs after the CPU interval.
- Require a new state 5 callback on each CPU. The pinned
  [idle state](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878.dtsi#L216-L235)
  uses PSCI parameter `0x020180ff`. Cross-check the paired wake record
  for `bl31_path suspend` and [SYSRAM state 0x80ff](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L500-L517).
  Only the CPU index and checked state are reported from this word.
- A matched return establishes a suspend interval. Use the two off-time
  counters and `deepest` separately to assess residency. An interrupted
  attempt with no report leaves the CPU state and reset location unknown.

The serial trial reached the wired unplug prompt. The operator observed
a restart, probably before 20 seconds had elapsed. Timing was uncertain.
There was no return frame to establish whether the callback switch took
effect, any CPU entered state 5, or BL31 ran the suspend program. The
host verified a manual return to Fastboot. Do not repeat either failed
suspend trial.

#### Wired CPU handoff probe

The separate `RAM UFS handoff` menu uses the same kernel and DT as the
serial comparison. It locks the three LUNs and 77 partitions read-only
and checks the idle APU, policy, unused RTC, LK modem owner and kernel
health. It requires the pinned LPM defaults and eight CPUs online.
Keep the cable attached. The only exchange after the fixed probe is
the acknowledged return to Fastboot. Independently verify the return.
No alarm, CPU suspend request, modem transfer or power override is
available in this exchange.

The six fixed fields are, in order:

- Boot [CPU_PM_CTRL](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-lpm.c#L1524-L1538)
  buck mode, ARMPLL mode and CM notification.
- [MCUPM mailbox 3](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-mcupm.c#L192-L218)
  AP ready, control mask in hex, buck mode, ARMPLL mode and task state.
  Both probes describe configuration at boot. Their sampling times differ.
- State 5 enabled bits for CPUs 0 through 7. These describe availability
  only. They cannot establish CPU entry.
- MFG domain state and consumers in one hex digit (low two bits 0 off,
  1 on, 2 other, 3 unavailable, bit 2 devices, bit 3 subdomains), GPU
  driver bound and presence of `pd_ignore_unused`. The RAM kernel omits
  Panthor but includes the [MFG provider](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mtk-mfg-pmdomain.c#L1697-L1742).
  Generic domain state alone cannot establish physical rail state.
- Watchdog 0 active and `keep_in_sleep` enabled. No watchdog is opened.
- The retained SPM step in four hex digits. It may predate the trial.

Missing values use question marks, except for the domain status code.
The report excludes raw logs, addresses and identifiers. Neither initial
settings nor the retained step alone can establish a reset cause.

The wired probe returned `000 00001 11111111 101 ?0 0001` and the
host verified the same Fastboot device, port and slot A. The MCUPM
probe caught task state 1 (init). The [probe order](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/soc/mediatek/mtk-mcupm.c#L410-L420)
places this dump before the alive check and time synchronization.
The zeros cannot diagnose an incomplete handoff at suspend. All eight
state 5 entries were enabled. The watchdog state was unavailable,
keep-in-sleep was off and the SPM step was again 0.1.

#### Passive UFS comparison with Panthor

The same wired snapshot found MFG on with no registered clients or
subdomains, an unbound GPU and `pd_ignore_unused` present. Serlk's
[MFG provider](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/pmdomain/mediatek/mtk-mfg-pmdomain.c#L1697-L1742)
powers up the GPU during initialization. Whether this contributed
to the resets is unknown.

The separate `--ufs-panthor` build takes the locally verified GPU
firmware as its final input. Keep both firmware and images private.
It uses the same RAM DT, clock and domain checks, storage guard and
serial callback procedure as the failed comparison. Audio remains
disabled and the modem stays with LK. The switch does not change the
diskless or regular UFS build. Do not remove the global unused-domain
protection, access GPU PLL registers, or force any power switch.

The manual `RAM UFS gpu` entry checks four conditions over the cable.
Panthor must be bound, runtime power management must report suspended,
the GPU must be the sole domain consumer and MFG must report off-0
with no subdomains. Only `1111` can admit a timed attempt. On any
other valid snapshot the host requests a return to Fastboot with the
cable attached. The handset repeats all four checks before requesting
sleep and after the second GPT verification. A successful report also
requires eight new state 5 callbacks and a matching BL31 suspend record.
Boundary checks cannot prove continuous GPU or system residency.

#### Panthor and UFS on the handset

The GPU build matched the earlier serial comparison in its DT,
UFS guard and suspend procedure. The kernel configuration changes
were Panthor, built-in DRM EXEC, GPUVM and SCHED dependencies, and the
verified GPU firmware. The connected check returned `1111`. The host
accepted one result after disconnection and reconnection. It then
verified the same device, port and slot A in Fastboot. The stable
boot image was not restored between trials.

| Observation | Passive GPU comparison |
| --- | --- |
| Storage | 80 read-only block nodes, all five GPT ranges matched before and after |
| GPU | Panthor runtime suspended, MFG off at both checks |
| Linux | Synchronous device callbacks, pm_async restored, eight new state 5 counts |
| BL31 | suspend, last CPU 6, state 0x80ff |
| AP interval | 18,707 ms |
| UFS requests for 26 MHz | Absent at both snapshots |
| Modem | LK-owned, sleep duration unavailable |
| Modem votes at both snapshots | apsrc, ddren, emi, infra, 26m, 26m1, vcore, vrf18 |
| 26 MHz off ticks, Vcore off ticks, deepest | 0, 0, 0 |

One completed interval establishes that the all-CPU suspend program
can return on this board with UFS present. It leaves the exact cause
of earlier resets, long-term reliability and deepest residency open.
The two boundary samples cannot attribute the entire interval to one
requester. The [earlier READY idle test](network.md#ready-across-cpu-idle-on-the-handset)
had a different storage configuration and firmware path.
