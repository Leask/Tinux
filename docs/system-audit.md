# Installed Debian and Titan 2 hardware

**29 December 2026 · Standard Titan 2 · worldwide TEE V01.00.14.**
One USB-connected handset, Linux 7.2.0, Debian 13.8 arm64. Checks followed
the [GPT reader update](encryption.md#delay-before-the-disk-passphrase).
The installed console is usable. Charging, thermal management, network
updates and an accelerated desktop still need work. No subsequent hardware
change is implied by the offline results below.

The hardware table describes the pre-gauge boot. Later trials cover
[thermal monitoring and CPU scaling](power.md#cpu-scaling-trial),
[Wi-Fi and SSH](network.md) and [PD and USB host operation](power.md#handset-power-and-usb-results).
See also [cold boot on battery](power.md#cold-boot-on-battery) and
[display, touch and GPU preparation](graphics.md).

## Base system

| Check | Result on this boot |
| --- | --- |
| Boot and services | About 17.3 seconds to the systemd target including manual disk unlock. Eight CPUs online. Zero failed units and zero pending jobs. |
| Storage | LUKS2 mapping with Btrfs `/@` and `/@swap`. The expected volume identity matched. Five Btrfs device error counters were zero. Only the userdata partition was writable among 77 partitions. Its parent disk is writable. Android filesystems were unmounted. |
| Swap | One active 8 GiB regular file, root-owned, mode 0600, valid Btrfs swap mapping. The file-source warning from `findmnt --verify` had no corresponding mount or activation error. |
| Users and security | UID 1000, sudo configuration checked, root login locked. Debian default SELinux policy loaded in **permissive** mode, PID 1 in `init_t`, auditd active. [Policy rollout](selinux.md) remains separate from a stock image build. |
| Packages | 126 installed, no holds. `dpkg --audit`, `dpkg --verify` and the local APT dependency simulation found no issue. These checks cover installed package metadata and recorded file digests. |
| Updates | Only trixie, trixie-updates and trixie-security, all main. No usable package indexes or external connectivity. Pending security updates are unknown. RTC initialized the clock. No network time synchronization yet. |
| Login | Two PAM errors traced to `/etc/default/locale` pointing at a missing `../locale.conf`. Added `LANG=C.UTF-8`, verified mode and SELinux label, then confirmed UTF-8 through a new PAM session with inherited locale variables removed. Existing sessions retain their environment. |

The review covered known installer paths and names, temporary and runtime
directories, system units, processes, package-manager state and executable
ownership in system directories. No abandoned installer, permit, transfer
archive, guest test job or unowned system executable was found in that scope.
No files were removed. This was a targeted check, with no scan of personal
file contents.

Keep the persistent root identity marker and the swap mount condition.
`provision.conf` in the system tmpfiles directory belongs to Debian's systemd
package. The [USB helper](usb-login.md), its service and ownership marker
are runtime files. `/run/tinux/keys` records console keymap setup status.
`/run/tinux/config` holds the kernel configuration. These disappear with
the runtime filesystem.

## Driver inventory

Device registration, driver binding and successful operation are separate
checks. The platform bus showed 59 bound devices out of 75. The remainder
include system controller descriptions that may have no dedicated driver.
One deferred probe remained for keyboard lighting.

| Subsystem | Observed | Next proof |
| --- | --- | --- |
| Storage, clock, CPU | Three UFS disks, MT6685 RTC, eight CPUs and PSCI idle. Only s2idle advertised. | Verify cold boot and timekeeping off cable once power is observable. Deep suspend remains untested. |
| Battery and charging | No power supplies registered. I²C bus present, SH366100 and MT6375 parent disabled. | Test the isolated gauge first. USB enumeration alone does not establish net charging. |
| Thermal and CPU frequency | Zero thermal zones, hwmon devices and frequency policies. Both LVTS blocks and the performance controller are disabled. Drivers and efuse support are built in. | Validate calibration, idle readings and thermal policy before load tests. Review frequency control independently. Battery temperature cannot stand in for SoC temperature. |
| USB | High-speed peripheral, manual ACM login works. No host or Ethernet test. | Preserve serial access when testing an optional composite configuration. Investigate the USB PHY device-link warning before role changes. |
| Network and time | Only loopback, no default route, DNS stub address without a resolver listening. No SSH server or TCP/UDP listeners observed. | Verify DHCP, DNS, time and signed archive refresh individually. |
| Main panel | 1440 × 1440, 32-bit framebuffer through simpledrm. Display PWM exposes brightness. No render node. | Test brightness and native display, IOMMU and GPU separately. Rear panel unverified. |
| Input and haptics | TitanKey, PMIC and GPIO keys, Synaptics touchpad and touchscreen and a haptic input device registered. Console keyboard works. TitanKey has a key tag without the keyboard tag. | Check physical events and libinput classification before adding any device-specific udev rule. Keyboard PWM driver is modular. |
| Audio | Only the sound timer. No sound card. AFE, codec, amplifier and sound path disabled in the tree. | Check routing and calibration before speaker tests. |
| Wi-Fi, Bluetooth and cellular | No radio interfaces observed. Wi-Fi, cfg80211 and Bluetooth support are modular. Modem data path unbound. | Verify matched drivers, firmware and private calibration. Calls, emergency services, GNSS and NFC remain unverified. |
| Sensors and cameras | No IIO or video devices. SCP, sensor hub and video support are modular. | Verify the sensor chain and camera pipeline separately. |

Other messages to track include an unsupported Arm RSI version, CPU cache
topology, regulator fallbacks and DMA mask warnings. No boot failure was
attributed to these. Keep the early clock and power-domain workarounds
until reliable power measurements and a recovery path are available.

The [encrypted boot](../tools/crypt_init.sh) locks module loading. No modules
were loaded and no matching module tree or firmware payload was installed.
A driver marked `=m` in the build therefore cannot be used on demand.
Prefer verified built-ins for a small first change. Keep any later module
and firmware provisioning tied to the exact kernel and retain the lock.

## Debian-only gauge experiment

The [Serlk idle tree](https://github.com/Serlk/titan2-linux/blob/titan2/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-idle.dtsi)
enables the gauge alongside a timer. The Tinux experiment changes only
the gauge. The original menu shares one device tree between Debian and
USB Rescue. The candidate points the Debian entry at a new file so the
rescue entry retains its original tree.

Run [the offline builder](../tools/titan2_gauge.py) on a private copy of
the matching [disk update](usb-login.md), with Python 3.11 or later and
`dtc`, `fdtget` and `fdtput` on PATH. Start from the known-good menu with
manual USB login and the dedicated GPT reader. Verify its AVB signature
and rollback copy independently. Use the trusted hashes recorded at build
time. Never take a hash from an unknown image as proof of its origin.

```sh
python3 -IB tools/titan2_gauge.py "$NEW_DIRECTORY" \
    --pair "$ORIGINAL_PAIR" --source-disk "$WORKING_MENU" \
    --boot-sha256 "$WORKING_BOOT_SHA256" \
    --stock "$STOCK_BOOT" --stock-sha256 "$STOCK_BOOT_SHA256" \
    --dtb "$BOARD_DTB" --dtb-sha256 "$BOARD_DTB_SHA256" \
    --disk-config "$DISK_CONFIG" --disk-kernel "$DISK_KERNEL" \
    --kernel "$RESCUE_KERNEL" --loader "$LOADER" --packer "$PACKER"
```

The source directory must contain `boot.img`, `menu.img` and `initrd`.
The original pair supplies the rescue prefix. The tool checks the boot
digest, embedded menu, loader, kernels, initrd, disk scripts and embedded
kernel configuration digest. It creates an **unsigned** menu in a fresh
directory. It does not sign, contact a phone or issue write commands.

In the tested candidate the only decompiled tree change was the status of
`/soc@0/i2c@11d71000/fuel-gauge@55` from disabled to okay. The MT6375
parent stayed disabled. The packed bootloader payload retained both
kernel files, the shared initrd, the rescue entry and its original tree.
Both bq27xxx drivers are built in and device-tree NVM updates are off.
The [port's driver](https://github.com/Serlk/titan2-linux/blob/titan2/drivers/power/supply/bq27xxx_battery.c)
exposes capacity, voltage, signed current and battery temperature.
No claim is made about all I²C transactions being reads.

One additional ARM64 virtual test packed two tagged QEMU device trees
with a test-only loader. Selecting each menu entry booted a minimal
initramfs that checked its own live tree. Both tags matched, without
a disk or network attached. The synthetic UFS regression used the normal
menus and passed all nine cases. Both rescue boots recorded zero writes.
Neither simulation exercised a real fuel gauge.

A further physical test needs separate approval, the matching rollback image and
a working Fastboot route. Verify normal unlock and USB login, sample the
four readings repeatedly and check driver errors. Report missing, stale
or implausible data. Record current units and sign before drawing any
conclusion about charging. Do not enable charger, PD or role switching
as part of this test. Recheck the rescue path separately.

After the driver binds, look for a battery under
`/sys/class/power_supply`. Read `capacity`, `voltage_now`, `current_now`,
`temp` and `status`. The [kernel interface](https://docs.kernel.org/power/power_supply_class.html)
normally uses percent, microvolts, microamps and tenths of a degree Celsius
for these values. A [second Titan 2 port](https://github.com/npushkarev/titan2-linux/blob/main/platform-driver/native-charger/README.md)
observed discharge on a computer port. No charge current or safety limit
from that experiment has been applied here.

## Original development order

The steps below record the plan at audit time. The current
[network plan](network.md) prioritizes Wi-Fi before USB role changes so
remote maintenance can remain available across cable disconnects.

1. Start with battery observability. Review the
   [MT6878 thermal and frequency nodes](https://github.com/Serlk/titan2-linux/blob/titan2/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-dvfs.dtsi)
   and the [same-model port's results](https://github.com/Serlk/titan2-docs/blob/main/docs/STATUS.md)
   before any power policy changes. Retain the working disk and USB rescue paths.
2. Keep serial-only as a fallback. Prototype an opt-in, per-boot
   [ACM plus CDC-ECM gadget](https://docs.kernel.org/usb/gadget_configfs.html)
   on a trusted host. Both functions, IPv4 and packet sockets are built in.
   Changing configurations drops the current console. Start locally,
   test reconnect and verify both functions disappear on reboot.
   Scope [networkd DHCP](https://manpages.debian.org/trixie/systemd/systemd.network.5.en.html)
   to the actual gadget interface. A host uplink, DNS and time need separate
   setup. The Stable [resolver package](https://packages.debian.org/trixie/systemd-resolved)
   replaces the resolver configuration on install. Verify DNS and a signed
   APT refresh before claiming updates work.
3. Bring up Wi-Fi and graphics after the preceding checks. Keep
   [phone-specific calibration](https://github.com/Serlk/titan2-docs/blob/main/docs/INSTALL-LINUX.md)
   private. Follow [Mobian's separation of device settings](https://wiki.debian.org/Teams/Mobian/DevelopersGuide)
   from the base system. Test the display path and an actual renderer before
   depending on acceleration. [Mesa 26.3](https://docs.mesa3d.org/relnotes/26.3.0.html)
   lists Mali-G615 support. The [trixie Mesa package](https://packages.debian.org/trixie/arm64/libgl1-mesa-dri)
   observed during review was 25.0.7. Check for working backports or
   board-specific changes before deciding how to handle this gap.
4. Try [GNOME Core](https://packages.debian.org/trixie/gnome-core) from
   Debian 13 Stable with its current security updates. Keep the console
   as the default for the first trial and inspect the simulated APT
   transaction. No testing or third-party desktop repository is planned.
   Check layout, scaling, keyboard, touch, idle power and the renderer on
   the square panel before making a graphical login the default.
