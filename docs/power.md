# Titan 2 power, charging and temperature

This note separates observations on Tinux from results on other phones.
The [base audit](system-audit.md) predates the gauge update. Device-tree
and driver references here use the kernel revision pinned by Tinux.

## Observed on Tinux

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

## Next experiments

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
rescue tree. No physical thermal boot, CPU scaling, charger or suspend
test is claimed here. Separate approval is required before a hardware trial.
