# Display, input and GPU on the Titan 2

## Battery-only console test

The [unplugged boot](power.md#cold-boot-on-battery) used the signed
Type-C build. The phone exposed a connected 1440 × 1440 display through
simpledrm with a 32-bit framebuffer. The display trigger's frame counter
advanced from 366 to 1,174. Its timeout and DCS error counters stayed at
zero. The operator saw the PWM backlight dim and recover. Its reported
brightness moved from 16 to 10 and back to 16.

udev classified the two Synaptics devices independently. In a short
second test, a contact counter saw 42 contact starts on the main screen
with two slots active together, and 22 on the keyboard touchpad with one
active at a time. Use the device path and input tags to select them.
Event numbers can change between boots. The test counted tracking IDs and
synchronization reports without storing coordinates, keystrokes or text.
Desktop gestures and coordinate mapping remain untested. TitanKey carried
the key tag but lacked the keyboard tag. Check libinput on the active
seat before adding an exception.

The original boot had no render node. The GPU, its power controller and
mailbox were disabled, and Panthor was modular. Module loading stays
locked. The bootloader provided the GPUEB shared memory reservation.
The proposed change keeps the working display path and adds a separate
GPU render path. Native DSI scanout is another experiment.

## Why a separate Mesa package

Debian 13's ARM64 [Mesa](https://packages.debian.org/trixie/arm64/libgl1-mesa-dri)
was 25.0.7 on this system. The signed trixie-backports ARM64 package
index on 29 December 2026 offered 26.1.6. [Mesa 26.3](https://docs.mesa3d.org/relnotes/26.3.0.html)
added Mali-G615 support to Panfrost and PanVK. The
[Serlk port](https://github.com/Serlk/titan2-docs/blob/main/docs/STATUS.md#display-input-sound)
uses its own [Alpine build](https://github.com/Serlk/titan2-tools/blob/main/scripts/build-mesa.sh).
Tinux uses an isolated build on Debian 13, leaving the desktop and the
default graphics stack on Stable. Recheck the Debian versions before
rebuilding. Prefer supported packages when they provide this driver.

The local package owns a versioned directory under `/opt/tinux`. It has
no maintainer scripts, linker configuration or automatic repository.
Using it entails tracking Mesa fixes ourselves. No changes to the
phone's APT sources are required. Never replace a single DRI library in
a different Mesa version.

## Offline kernel preparation

Use a disposable ARM64 guest and the [pinned kernel tree](boot.md).
No signing key, handset backup or device access belongs in that guest.

1. Verify Debian's trixie-backports InRelease with the Debian archive
   keyring. Check the validity period, the signed index digest, and the
   package size and SHA-256. The tested
   [firmware-misc-nonfree](https://packages.debian.org/trixie-backports/all/firmware-misc-nonfree/filelist)
   version was `20261124-1~bpo13+1`. Extract only
   `usr/lib/firmware/arm/mali/arch11.8/mali_csffw.bin` into the disposable
   kernel source at `tinux-firmware/arm/mali/arch11.8/mali_csffw.bin`.
   The builder checks the 299,008-byte file's digest. Keep the firmware
   and resulting kernel private.
2. Follow the [Wi-Fi build](network.md#build-the-debian-entry) with
   `TINUX_GPU=1 TINUX_WIFI=1 TINUX_TARGET=encrypted`. Include the new
   config fragment. Start with a clean source tree for every run.
   [build_kernel.sh](../tools/build_kernel.sh) appends the pinned
   [GPU include](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-gpu.dtsi)
   to the disposable Wi-Fi DTS. It keeps the thermal sensor, passive trip,
   critical trip and cooling map from that include. The private kernel
   embeds the CSF firmware for early probe. Four DRM options move from
   modules to built-ins.
3. Use `python3 -IB tools/titan2_gpu.py --help` for the private packaging
   inputs. Check the prior [Type-C build](power.md#combined-type-c-trial)
   and rollback copy independently. The source disk is that menu's
   directory. Use its disk kernel and config, the original rescue inputs,
   the verified firmware and the newly built GPU kernel, config and
   Wi-Fi DTB. Verify artifact hashes against separate build records.
   The GPU DTB must match the pinned reference. The tool replays the
   existing six status changes and nine power changes, checks cooling
   links and requires the installed disk scripts and rescue payload.
   The shared initramfs changes only the disk config digest. The result
   is unsigned and this tool never communicates with a phone.

An independently compiled GPU DTB matched the isolated build. The
kernel contained one copy of the checked firmware. The encrypted QEMU
suite passed all nine cases with the new kernel, including both disk
boots and both read-only rescue runs. A separate local signature check
passed for a 64 MiB candidate. QEMU cannot test the real GPU or thermal
sensors.

## Build and exercise Mesa privately

Use a disposable Debian 13 ARM64 guest. Install the following build and
test dependencies from the signed Stable repositories, then disable
network access. Keep the package lists and build cache off the phone.

```sh
apt-get install --no-install-recommends build-essential meson ninja-build \
    pkg-config python3-mako python3-yaml python3-packaging python3-ply \
    python3-pycparser python3-setuptools python3-venv python3-jinja2 \
    python3-markupsafe flex bison xz-utils libdrm-dev libwayland-dev \
    libwayland-egl-backend-dev libdisplay-info-dev libelf-dev libzstd-dev \
    libglvnd-dev libexpat1-dev libxcb-dri3-dev libxcb-present-dev \
    libxcb-shm0-dev libxcb-xfixes0-dev libxcb-randr0-dev libxcb-glx0-dev \
    libxcb-keysyms1-dev libxcb-sync-dev libx11-xcb-dev libxext-dev \
    libxdamage-dev libxfixes-dev libxrandr-dev libxshmfence-dev \
    libxxf86vm-dev libxrender-dev libxkbcommon-dev libx11-dev \
    libxcb-dri2-0-dev libudev-dev llvm-19-dev libclang-19-dev \
    libclang-cpp19-dev lld-19 clang-19 libllvmspirvlib-19-dev \
    libclc-19-dev libclc-19 spirv-tools spirv-headers glslang-tools \
    zlib1g-dev libunwind-dev cmake libgbm-dev gettext mesa-utils \
    vulkan-tools libvulkan-dev libvulkan1 bzip2 libarchive-tools
```

Prepare a new private build directory owned by the unprivileged builder.
Place the [Mesa 26.3.3 archive](https://archive.mesa3d.org/mesa-26.3.3.tar.xz)
there as `mesa.tar.xz`. Verify its
[release digest](https://docs.mesa3d.org/relnotes/26.3.3.html). Verify
Debian's signed index for the architecture-independent
[wayland-protocols 1.50-1](https://packages.debian.org/forky/wayland-protocols)
package and save it as `wayland.deb`. This supplies build-time XML only.
The script extracts it without installing it or enabling another suite.

Run `sh /path/to/tools/build_mesa.sh` from that directory. It checks
both digests and produces a private `tinux-mesa.deb`. Record the package
hash. Test installation in a disposable guest first. The
[opt-in wrapper](../tools/with_mesa.sh) sets library, DRI, GLVND and
Vulkan paths only for a regular user's selected command and its children.
Do not export these globally or assume systemd user services inherit
them. On removal, first exit any session using the private runtime.

The ARM64 VM rendered and read back a red pixel with a surfaceless
OpenGL ES context. The default renderer reported Mesa 25.0.7. Through
the wrapper it reported 26.3.3. The default still reported 25.0.7 both
with the package present and after purging it. All four used llvmpipe.
They establish software rendering and package isolation only.

## Handset software baseline

Three isolated builds produced the same ARM64 package digest. On the
cold-booted Type-C system, APT added the local package and 36 libraries
from Debian Stable. The transaction upgraded and removed nothing. The
phone kept its original Stable, updates and security sources. GNOME and
GDM were absent. The Debian package audit and service checks were clean.

Compile [the pixel test](../tests/mesa_pixel.c) in a disposable ARM64
guest with `libglvnd-dev`. Verify the binary hash before using it.
With the test binary and wrapper in a private directory, run as an
ordinary user. Avoid forcing a software driver during hardware testing.

```sh
cc -Wall -Werror mesa_pixel.c -o pixel -lEGL -lGLESv2
EGL_PLATFORM=surfaceless ./pixel
EGL_PLATFORM=surfaceless sh with_mesa.sh ./pixel
EGL_PLATFORM=surfaceless ./pixel
```

The handset passed all three pixel readbacks in order, reporting
25.0.7, 26.3.3 and 25.0.7. The GPU node was still disabled and all
three runs used llvmpipe. The test files and temporary APT cache were
removed. The opt-in runtime stays installed for the Panthor trial.

## Hardware acceptance

- With the operator present and recovery ready, check the booted kernel
  identity, encrypted mounts, swap, Wi-Fi, SSH and power. Check the GPU
  driver, devfreq, thermal sensor, cooling link and render node. Stop on
  faults or implausible temperature readings. Never force clocks.
- Check the actual renderer and a pixel readback on the render node.
  Verify the compositor separately. A render node alone cannot establish
  that Mutter uses it. Keep console login available.
- Use Debian Stable GNOME on a local seat for the first trial. Review
  the APT simulation, keep internal partitions out of desktop volume
  management and inhibit automatic sleep during the attended test.
  Confirm input, panel update counters, frame pacing, temperature and
  the ability to exit to text mode before considering a display manager.

## Hardware renderer on the phone

The running kernel build ID matched the checked GPU image. The firmware
started, Panthor bound to the Mali-G615 and the GPU power domain and
mailbox bound. The display stayed on simpledrm. The kernel exposed one
Panthor render node, a 265–1,047 MHz devfreq range with simple_ondemand
and one GPU cooling link. Five samples on the manual GPU build covered
24 SoC sensors and the battery. The GPU reported 35 °C in each sample.
The 85 °C passive and 110 °C critical trips were present but never
exercised. A reported clock rate can persist during runtime suspend.
Check runtime_status and the active and suspended counters together.

The ordinary remote login lacked access to the render node. Both
versions used llvmpipe in that session. We granted just the unprivileged
test process the render group for its lifetime. No permissions, permanent
groups or global library settings changed. The same 2 × 2 surfaceless
GLES test and pixel readback then gave these results on both the manual
and timed GPU builds.

| Runtime | Actual renderer | OpenGL ES |
| --- | --- | --- |
| Debian 25.0.7 | llvmpipe | 3.2 |
| Opt-in 26.3.3 | Mali-G615 MC2 (Panfrost) | 3.1 |
| Debian 25.0.7 again | llvmpipe | 3.2 |

Test the compositor on the actual seat. Check the simpledrm KMS device,
GBM, the render node and the libraries loaded by the compositor. The
surfaceless test does not establish desktop acceleration, Vulkan support,
frame pacing or sustained-load stability.

## Installed boot menu

The original installed image used the same manual-only loader as the
preflight. Editing TIMEOUT alone cannot enable its countdown. The new
loader is specific to the installed two-entry menu. It accepts normal
and software reboot modes, UFS off, a three-second timeout and Debian 13
as the first and default entry. Unexpected modes or missing boot mode
data leave this menu manual. Keep the original installer and all
preflight builds manual.

1. Start with a second clean private source tree of the [same pinned
   loader](https://github.com/Serlk/titan2-boot/tree/358b88c8a3c011d0d83d7c8aa285171d324432a7).
   In a disposable Debian ARM64 build guest run the following steps
   from the Tinux checkout. Preserve the upstream license.

   ```sh
   python3 -IB tools/menu_policy.py --installed "$TIMED_SOURCE/src/main.c"
   make -C "$TIMED_SOURCE" TOOLCHAIN=/usr/lib/llvm-21
   sha256sum "$TIMED_SOURCE/out/titan2-boot.bin"
   ```

2. Repeat the [offline GPU build](#offline-kernel-preparation), retaining
   the original manual loader for source validation. Supply the additional
   option `--installed-loader "$TIMED_SOURCE/out/titan2-boot.bin"` to
   tools/titan2_gpu.py. The tool checks the two loader digests separately.
   Omitting that option reproduces the manual GPU menu.
3. Compare with the verified manual GPU pack before any hardware trial.
   Check that the only payload change besides the loader is
   `TIMEOUT 200` to `TIMEOUT 30` in the packed extlinux.conf. Units are
   tenths of a second. Check both kernel files, both device trees and
   the shared initramfs byte for byte. Keep signed recovery copies private.

Two clean guest builds produced matching loader bytes. A host replay of
the patched C loop with a simulated clock and key inputs passed 20 cases.
Run `python3 -IB tests/countdown.py "$CLEAN_LOADER_SOURCE"` with a clean
upstream checkout and a host C compiler to repeat it. The cases covered
automatic dispatch, prompt cancellation through the deadline,
a held confirm key, fallback controls, switching to Rescue, other boot
modes, zero timeout and an installer menu. This replay did not emulate
the hardware. The encrypted QEMU suite used the manual virtual loader.

On the handset the countdown began after drawing the menu. On the first
boot the operator saw it start Debian automatically. A normal restart
then tested a volume key. The selection moved, the countdown stopped
and the menu stayed open past five seconds. Manual Debian selection and
disk unlock worked. Wi-Fi and SSH returned on both boots.

During the countdown, tap a volume key to stop it and navigate. The
first press of the indicated start key also cancels the timer. Release
and press again to start the selected entry. Follow the footer if the
power key is unavailable. Keys already held at entry must be released
and pressed again. The physical keyboard and touchscreen do not control
this menu. The disk always requires its passphrase. Special boot modes,
cold boot with this loader and launching Rescue from this revision
remain unverified on hardware.

## Debian Stable desktop preparation

### Internal storage

Keep the UFS policy enforced in the kernel and early userspace.
[UDisks hints](https://manpages.debian.org/trixie/udisks2/udisks.8.en.html)
are an additional desktop preference. They do not prevent explicit
mounts by an administrator. On this device the system uses three
physical UFS disks, 77 partitions and a decrypted mapping named
`tinux`. Check the parent of all three disks before relying on the
[board rules](../configs/99-tinux-ufs.rules). The controller must be
`112b0000.ufshci`. Verify 76 read-only partitions and that the one
writable partition backs the encrypted system. Keep external storage
disconnected for this first check.

Install the rules before adding the desktop packages. First run
`udevadm verify configs/99-tinux-ufs.rules` on Debian. Check for a
conflicting file and copy it to the same basename in
`/etc/udev/rules.d` as root with mode 0644. Restore the SELinux file
context if the policy is active. Reload rules, trigger change events
only for block devices under the verified controller and for the
decrypted root mapping, then run `udevadm settle`. A subsequent boot
will also apply the rules. Check the udev properties of every internal
device. Require `UDISKS_IGNORE=1` and `UDISKS_AUTO=0`. Confirm no raw
partition has been mounted. After installation verify HintIgnore is
true and HintAuto is false on those same 81 objects with UDisks.
Do not apply a blanket rule to external USB disks.

### Packages and input

The manual trial used Debian 13 arm64 with the opt-in Mesa build already
installed. Review the simulation against the current system. Changes to
boot components, network management and display managers require separate
review. Do not enable automatic login.

```sh
apt-get -s --no-remove --no-install-recommends install \
    gnome-session gnome-shell gnome-console fonts-cantarell \
    dbus-user-session libpam-systemd libegl-mesa0 libgl1-mesa-dri \
    libgles2 mesa-utils xwayland
```

The reviewed installation added 482 packages, with zero upgrades or
removals. GNOME Shell and Mutter were 48.7, GNOME Session 48.0 and
Console 48.0.1. GDM was absent. The default target remained
`graphical.target` with a working text getty and no display manager.
A polkit activation attempt during unpack failed before the package
created its service account. After configuration, starting polkit
succeeded. UDisks checked all 81 internal objects, no raw mounts
appeared, dpkg audit was empty and zero system units were failed.
The temporary APT cache was removed.

A libinput capability check classified TitanKey as a keyboard and
the two Synaptics devices as touch and pointer respectively, without
adding tags or capturing input. Test physical keys and layout separately.
Log in locally after package installation to get the new PAM session.

### Wayland compositor and GTK on the handset

Before the local seat test, we ran the installed GNOME Shell 48.7 on
the handset with a virtual monitor. We used a private runtime directory,
temporary home, in-memory settings, a separate D-Bus session and a
bounded process lifetime. These tests did not take over the panel.
Run only when no other graphical session is active.

- Shell started with software rendering and created a Wayland socket.
- With the opt-in libraries and the render group scoped to the test
  process, Shell started with
  `--wayland --headless --no-x11 --virtual-monitor 1440x1440`.
  Mutter logged a GBM renderer on the Panthor render node. The live
  Shell process held that node open.
- A separate GTK 4 Wayland client on the private socket reported
  1440 × 1440 at scale 1. It mapped a window, changed its label through
  32 frame callbacks and queried a GL context on that surface.
  GL_RENDERER reported `Mali-G615 MC2 (Panfrost)`. The callback count
  is a smoke test, not a throughput or scanout measurement.
- The isolated session logged missing integrations, including GDM,
  accessibility bus, calendar, location and Thunderbolt authorization.
  Full session integration remains untested. All temporary test
  processes exited and their runtime directories were removed.
  GPU runtime power returned to suspended.

The virtual path exercises the real ARM64 GPU and Wayland client.
It does not exercise the simpledrm display path, local seat permissions,
physical input, screen scaling on the panel or full GNOME Session.

### Attended native Shell trial

This follows the [GNOME 48 native test](https://github.com/GNOME/gnome-shell/blob/48.0/docs/building-and-running.md#L75-L88).
It is a standalone Shell inside a private D-Bus session. A full
GNOME Session includes additional services such as settings and logout.
The trial does not enable a display manager or change the login target.

Check that the local getty, a separate authenticated SSH connection,
charging and thermal monitoring are working. Save work. Use a fresh
boot with no existing trial files or inhibitor unit. Keep the handset
attended, and stop on faults or abnormal temperatures. The following
steps assume that the local checkout is trusted, the GNOME packages
above have been installed and the installed desktop rules were checked.
Stage the two scripts from the reviewed revision. Do not overwrite
existing paths or run the desktop as root.

```sh
sudo install -d -m 0755 /run/tinux-wayland
sudo install -m 0755 tools/with_mesa.sh /run/tinux-wayland/with-mesa
sudo install -m 0755 tools/try_gnome.sh /run/gui
sudo restorecon /run/tinux-wayland/with-mesa /run/gui
sudo systemd-run --unit=tinux-gnome-awake --collect --service-type=exec \
    --property=RuntimeMaxSec=1250 systemd-inhibit --what=sleep:idle \
    --mode=block --who=Tinux --why='Attended Wayland test' sleep 1200
systemd-inhibit --list
```

After confirming the block inhibitor, run `/run/gui` from the foreground
local text login as a regular user. Start within the first few minutes
of the inhibitor lifetime. The [trial command](../tools/try_gnome.sh)
checks local seat access and stops Shell after 120 seconds. A private
diagnostic file is kept in a unique directory under the user's runtime
directory. Never publish the log. Observe the panel and inputs in person.
Check compositor file descriptors, loaded libraries and GPU counters
from the separate connection. A Wayland socket alone cannot verify the
panel, touch or hardware rendering.

After returning to the local text prompt, stop the temporary unit if it
is still active with `sudo systemctl stop tinux-gnome-awake.service`.
Remove only the two trial scripts you staged above, their empty
directory and the trial user's matching temporary diagnostic directory.
Verify the SSH session, getty and storage policy again.

### Physical panel results

The owner saw the desktop on the built-in screen and could type on the
physical keyboard. Both two-minute tests returned to the text console.
In the first test, moving the pointer left black specks along its path.
The owner saw no specks during a second run with clipped redraws disabled.
During that run the local Shell process held the simpledrm card and the
Panthor render node open, and mapped the private Mesa 26.3.3 EGL, Gallium
and GBM libraries. Both runs produced the same VSYNC sequence warning.
The panel trigger reported zero timeouts and zero DCS errors. This
comparison narrows the investigation to partial updates. It cannot tell
us which layer introduced stale pixels.

On this build [simpledrm](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/gpu/drm/sysfb/simpledrm.c#L717-L735)
has one primary plane and no separate hardware cursor. To compare
redraw behavior, repeat the trial on the same local seat, first with
`/run/gui` and then with `/run/gui full` under the same sleep inhibitor.
The second invocation sets Mutter's
[disable-clipped-redraws](https://github.com/GNOME/mutter/blob/48.7/src/backends/meta-stage-impl.c#L413-L441)
flag for that trial. Check whether old cursor images remain after motion
stops and whether moving windows have the same symptom. Full redraw
can increase memory traffic. Scope this workaround to the Wayland Shell
unit while comparing the display paths. Do not export it system-wide.
Recheck without the workaround after changing the display driver.

Before switching to a graphical boot, test GDM on demand with the
normal user password. Preserve the console boot path and test independent
SSH access. GDM takes over tty1. End local work first. Verify the active
Wayland session, renderer, screen lock, unlock, logout, return to a getty
and UFS rules. Keep automatic suspend off during the trial. Neither the
standalone Shell nor a successful desktop login verifies suspend and wake.

### Driver inventory after the first trial

| Subsystem | Installed kernel observation | Next check |
| --- | --- | --- |
| Keyboard light | The single deferred probe was `keyboard-backlight`. LCD brightness control works separately. | Test the general PWM controller below. |
| Audio | The initial display build had no sound card. | See the [first audio boot](#first-audio-boot) for the later probe. |
| Sensors | Only the MT6375 ADC registered on IIO. The sensor hub and IIO bridge are modules. | Review the SCP boot requirements before enabling motion and light sensors. |
| Bluetooth | No HCI controller. The MediaTek BGF driver is modular. | Check firmware and coexistence with the working Wi-Fi connection. |
| Other peripherals | No V4L2, WWAN, NFC or GNSS class device was observed. | Check each subsystem independently. Class counts alone cannot establish hardware support. |

The [board DTS](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2.dts#L217-L230)
routes the keyboard to channel 2 of the general controller with a
50,000 ns period. The phone exposed that controller at `11008000.pwm`
with status `okay` and no driver. The kernel has `CONFIG_LEDS_PWM=y`
but `CONFIG_PWM_MEDIATEK=m` and runtime module loading is locked.
The panel uses a separate driver at `1100e000.pwm`.

For an offline comparison, add `TINUX_KEYBOARD_PWM=1` to the existing
encrypted disk kernel build. Keep Wi-Fi, GPU and T-PHY options unchanged.
Confirm the raw DTB is identical and the sole config change is
`CONFIG_PWM_MEDIATEK=m` to `y`. Keep the module lock and leave the
rescue entry unchanged.

The offline build met both comparisons and the nine synthetic encrypted
guest scenarios passed. We skipped this standalone build on the phone. Verify a
bound controller, the LED class device, visible brightness changes and
a return to the original brightness before claiming hardware support.

### GDM trial on Debian 13

The full desktop adds the session manager, settings daemon, password
greeter and lock screen to the earlier Shell test. Use a second SSH
connection independent of the display and save work on tty1. The Debian
GDM unit conflicts with that getty. On this installation the original
target was graphical even though there was no display manager. Before
adding GDM we set `multi-user.target` as the next boot default and
temporarily masked `gdm.service` and its alias at runtime during the
installation. Check for pre-existing masks and overrides first. Keep
the original target in the private recovery notes. Never isolate the
graphical target from a running desktop to test a new login.

We reviewed `apt-get -s --no-install-recommends --no-remove install gdm3`
on the handset. Stable supplied GDM 48.0-2 and nine dependencies without
upgrades or removals. Check the plan on each release. Unmask only the
runtime units masked for installation. Verify the display-manager link
and the running SSH connection, then end the local text session before
running `sudo systemctl start gdm.service`. Keep the user password prompt.
LUKS unlock remains a separate step.

#### Compositor selection

The regular Wayland desktop launches Shell as a systemd user service.
It does not pass through the manual Mesa wrapper. For a one-boot test use
`/run/systemd/user/org.gnome.Shell@wayland.service.d/70-tinux-mesa.conf`
owned by root with mode 0644. The example below requires the complete
private package described above. Keep the paths in step with the wrapper.
Check parent directories, ownership, permissions and labels. Reload the
affected user manager before logging in. A new Shell process must start
to pick up the settings.

```ini
[Service]
Environment=LD_LIBRARY_PATH=/opt/tinux/mesa-26.3.3/lib
Environment=LIBGL_DRIVERS_PATH=/opt/tinux/mesa-26.3.3/lib/dri
Environment=__EGL_VENDOR_LIBRARY_FILENAMES=/opt/tinux/mesa-26.3.3/share/glvnd/egl_vendor.d/50_mesa.json
Environment=VK_DRIVER_FILES=/opt/tinux/mesa-26.3.3/share/vulkan/icd.d/panfrost_icd.aarch64.json
```

Keep GNOME's default redraw behavior on the
[verified native display](#verified-native-display-boot). The earlier
simpledrm trial also forced full redraws in Shell. During that trial
the greeter used Debian's Mesa 25.0.7 and the authenticated Wayland
session on tty2 used the private Mesa libraries and Panthor. Independently
started applications can still use Debian's graphics libraries. Verify
their rendering separately.

#### Idle and lock defaults

During attended tests we used the temporary sleep inhibitor above.
For the installed desktop, put the following defaults into the previously
absent `/etc/dconf/db/tinux.d/10-power`. Keep these defaults during
[standby testing](power.md#battery-suspend-and-wake). Keeping the
system awake costs some battery life.
Users can override defaults.

```ini
[org/gnome/settings-daemon/plugins/power]
sleep-inactive-ac-type='nothing'
sleep-inactive-battery-type='nothing'
power-button-action='interactive'
```

In `/etc/dconf/profile/user`, put `user-db:user` first and
`system-db:tinux` next. The corresponding `gdm` profile retains
`file-db:/var/lib/gdm3/greeter-dconf-defaults` as the last line.
On this release `Debian-gdm` points to the `gdm` profile.
Preserve any existing site settings. Use `dconf update` and check all
three profiles. Verify the actual logged-in user's settings too. The
screen should blank after five minutes with password locking enabled
and no extra lock delay. The initial profile asks before sleeping.
Keep that behavior in GDM. After confirming RTC and PMIC wake on the
[unplugged handset](power.md#battery-suspend-and-wake), opt in from
the logged-in GNOME session without sudo.

```sh
gsettings set org.gnome.settings-daemon.plugins.power power-button-action suspend
gsettings get org.gnome.settings-daemon.plugins.power power-button-action
```

Short presses now request suspend while awake. The PMIC wakes the
sleeping phone. This user preference persists across reboot. It leaves
automatic suspend disabled and adds no long-press binding. To return to
the site default, use `gsettings reset` with the same schema and key.

[GNOME 48.1](https://github.com/GNOME/gnome-settings-daemon/blob/48.1/plugins/media-keys/gsd-media-keys-manager.c#L3084-L3098)
ignores power presses for [three seconds after resume](https://github.com/GNOME/gnome-settings-daemon/blob/48.1/plugins/media-keys/gsd-media-keys-manager.c#L86-L88).
On the IRQ-only build, eight short presses inside this window produced
no new suspend request. In two other cycles GNOME Shell held a delay
inhibitor until logind timed out after five seconds. A second press
during preparation can precede kernel sleep even with a dark screen.
The user observed inconsistent rapid toggles. Check the timing and
lock state separately. Keep the screen lock and inhibitor checks intact.
Use one desktop key handler. [Serlk's power manager](https://github.com/Serlk/titan2-tools/blob/main/tools/powerd/README.md#L58-L61)
also allows the desktop to own the key.

#### Physical pointer buttons

For the two-entry [infrared build](drivers.md#infrared-transmitter),
`--pointer-buttons` in the [menu builder](../tools/titan2_gpu.py)
changes exactly two cells in the Debian device tree. The upper left
key (Func1, MT6363 home) becomes `BTN_LEFT` (272). The lower one
(Func2, GPIO keys) becomes `BTN_RIGHT` (273). The changes preserve
the other keycodes, debounce intervals and wake sources. They do not
apply to the loader or USB Rescue. Keep a signed copy of the preceding
IR image on the host.

The existing drivers can report native buttons. [udev](https://github.com/systemd/systemd/blob/v257.13/src/udev/udev-builtin-input_id.c)
recognizes mouse buttons without coordinate axes. Both input nodes
must retain `ID_INPUT_KEY` and gain `ID_INPUT_MOUSE`. Check that the
PMIC device also retains the `power-switch` tag. No input relay or
extra device permissions are needed. In a disposable offline ARM64
QEMU guest with uinput, python3-evdev and libinput-tools, run
`python3 -IB tests/side_buttons_arm64.py` as guest root.
The [guest test](../tests/side_buttons_arm64.py) observed both key
and pointer capabilities with udev 257.13 and libinput 1.28.1. Both
buttons sent one press and one release. It only opens synthetic nodes.

After the handset reboot the IR kernel build ID was unchanged. Both
live keycodes matched the new DT, each node had both input tags, and
the PMIC retained its power switch tag. Volume and power keycodes and
all five wake properties matched the previous build. The S1403 still
reported a touchpad with no hardware mouse buttons.

**The device-tree change alone was insufficient.** Func2 worked as
a right button. Func1 and a short power press produced no visible
result. The MT6363 reported both transitions for each key. Its key
enable and pending masks both had the four bits for 48, 49, 51 and
52 set. The PMIC parent and child interrupt counts stayed at zero.

The [SPMI path](https://github.com/Serlk/titan2-docs/blob/main/docs/hardware/spmi.md)
uses EINT 212. The stock tree and the kernel pin table agree on
bank 3 bit 16. A read-only snapshot found the line enabled, unmasked,
active high, level-sensitive and idle. SID 4 had no pending request
at the SPMI master. This narrows the fault but does not establish
why the message failed. Do not clear pending bits by hand or assume
that the RTC wake path works.

#### MT6363 key interrupts

The original 20 ms fallback sampled both key levels while the input
device was open. The operator verified clicks, dragging and short
power presses, but SID 4 and the four key IRQ counters stayed at zero.
Keep the signed polling image for rollback. Both versions use the
same pointer mapping and touchpad preferences.

A temporary diagnostic build kept that fallback. Its trace showed
the PMIF handler was ready and received a request for SID 4 before
the PMIC interrupt was enabled. At this point the controller can
acknowledge the message without running the PMIC thread that normally
completes the RCS transaction. The diagnostic build sent one extra
completion after all four key interrupts were enabled. On the phone
the parent delivered 28 interrupts. The HOME and POWER pairs recorded
13 and 1 press/release cycles respectively. The trace establishes the
ordering on that boot. It does not prove the origin of the early event.

The [CMF Phone 1 patch](https://github.com/rajmahavir/cmf-mainline/blob/b61fe9ca0dadb59e8e56780a7b417371b82ce591/kernel/patches/0005-spmi-mfd-regulator-MT6363-MT6369-RF-regulators-PMIF-.patch#L351-L365)
also completes RCS after enabling key interrupts. Tinux keeps the
[existing PMIC driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/mfd/mtk-spmi-pmic.c#L163-L197).
The [helper](../tools/titan2_buttons.py) waits for the synchronized
enable bitmap to contain POWER, HOME and both release bits. Under the
IRQ bus lock it attempts one additional RCS completion per probe of
the Titan 2 MT6363 at SID 4. It leaves other devices, status bits,
normal IRQ handling and reset settings alone. A failed write is
reported in the kernel log. The stock input driver is unchanged.

Use `TINUX_PMIC_KEYS=1` with `TINUX_IR=1` in the encrypted build.
Stage the helper with the other kernel tools and pass `--pmic-keys`
with `--pointer-buttons` to the menu builder. Check for the absence of
a `poll` attribute on the input device named `mtk-pmic-keys`. Compare
SID 4 and IRQs 48/51 (power) and 49/52 (Func1) in `/proc/interrupts`
before and after separate key presses. Counts for each pair should
balance after release and stop changing when idle. Several pending
bits can share one parent interrupt. Treat missing edges, unprompted
clicks or an interrupt storm as a failed trial.

[Host tests](../tests/test_pmic_buttons.py) exercise the board guard,
partial enables, repeated synchronizations and a failed write. QEMU
checks encrypted boot and recovery with simulated storage. Physical
key interrupts and wake from suspend require separate handset tests.

The IRQ-only build passed 201 host tests and nine encrypted QEMU
scenarios. Its kernel configuration and device tree matched the polling
and diagnostic builds. It preserved the paired initramfs, menu and USB
Rescue. Only `boot_a` was flashed on the standard Titan 2. After a
Fastboot reboot the live kernel build ID matched the IRQ-only image.
The sole `mtk-pmic-keys` input device had no `poll` attribute.

The first SSH sample already included one complete Func1 press.
During subsequent desktop use, IRQs 49 and 52 each increased by 29,
48 and 51 each increased by two, and SID 4 increased by 62. These
counts stayed stable for 32 seconds. The operator confirmed primary
click, drag and release, right click and a short power press. Func2
also showed independent GPIO activity on a follow-up check. There
were no kernel errors or failed units at the check. A later
[unplugged cold start](power.md#battery-suspend-and-wake) confirmed both
IRQ pairs and a short power-key wake. Idle power remains unmeasured.

The installed drop-in matched the repository file. The active desktop,
`gdm` and `Debian-gdm` all returned false for the three tapping options.
The desktop retained two-finger scrolling and enabled touchpad events.
The operator confirmed that only the physical buttons clicked. Motion
and scrolling on the keyboard surface continued to work. The greeter
profiles were read without switching away from the desktop.

First verify clicking, holding the upper button while moving the
pointer, releasing it and opening a context menu with the lower button.
Confirm volume, power, normal typing and touchscreen operation.
Before enabling suspend, check that waking on either button cannot
trigger an unwanted click.

Only after verifying physical buttons, install [20-pointer](../configs/20-pointer)
as a root-owned 0644 file in `/etc/dconf/db/tinux.d/` alongside
[10-power](#idle-and-lock-defaults). With those same user and greeter
profiles, run `dconf update`. Check `tap-to-click`, `tap-and-drag`
and `tap-and-drag-lock` under `org.gnome.desktop.peripherals.touchpad`.
All should be false. Explicit user settings take precedence. GNOME
applies the defaults to all touchpads, including external ones, but
not to the touchscreen. Retain motion, scrolling and normal button
dragging. Before reverting to the original keycodes, remove only this
drop-in and run `dconf update`. Verify that tapping works again.

### Document portal on the installed desktop

The first regular GNOME login exposed a failed
`xdg-document-portal.service` in the **user** manager. The system
manager reported zero failures. The log named a missing FUSE device
when mounting the per-user document portal. The installed kernel has
`CONFIG_FUSE_FS=m` and module loading is disabled. The Debian helper
`fusermount3` was already present. This limits document exchange with
sandboxed apps. Do not disable the portal or unlock module loading.

Use `TINUX_DESKTOP_FUSE=1` for an optional encrypted disk kernel build.
We combined this with `TINUX_KEYBOARD_PWM=1`. The resulting config
changed only the two drivers from modules to built-ins. The DTB was
identical. All nine synthetic encrypted guest scenarios passed again.
The phone skipped this intermediate build. On newer kernels check `/dev/fuse`,
the portal's user service, the mount under `$XDG_RUNTIME_DIR/doc`
and a real file chooser before marking this fixed. A graphical login
alone does not exercise that path.

### Installed login and desktop policy

On the earlier simpledrm kernel the owner confirmed GDM login, locking,
unlocking and logout. A second connection verified that GNOME's
`LockedHint` was set, the panel went off and the GPU reached runtime
suspend while SSH stayed up. After logout, stopping GDM and starting
`getty@tty1` succeeded. The regular desktop's Shell settings then moved
to `/etc/systemd/user/org.gnome.Shell@wayland.service.d/70-tinux-mesa.conf`.
The systemd user manager was reloaded. Starting GDM again worked and
`systemctl get-default` returned `graphical.target` after selecting it.
The owner saw a normal pointer on the new login. Automatic login remains
disabled.

The minimal installation omitted an optional module referenced by
Debian's GDM password stack. We installed `gnome-keyring` and
`libpam-gnome-keyring` from Stable. The next login started the daemon,
reported a successful keyring unlock and logged no missing PAM module.
No keyring contents were needed. SSH remained key-only with root login off.

For a text boot on an installed machine with working SSH, use
`sudo systemctl set-default multi-user.target` before rebooting. This
leaves the current session running. To return to a getty immediately,
save work, log out of the desktop and verify that only the greeter
remains on the seat. From SSH, stop `gdm.service` and then start
`getty@tty1.service`. Confirm that tty1 is active. This route requires
a working kernel and a successful local disk unlock.

## Native display with a simpledrm fallback

The test port uses the pinned Serlk
[DSI panel](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-drm.dtsi)
and [display IOMMU](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-iommu-disp.dtsi)
includes plus the M4U initialization and MMSYS link from the
[combined device tree](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-all.dts#L22-L47).
The IOMMU maps scanout buffers for the display engine. Keep the rest
of the tested Tinux board profile, including the existing charger limits,
storage guards and manual USB login. Retain the display power and
memory settings as a unit. Enabling address translation on only one
side risks a frozen frame or IOMMU faults.

1. Use a fresh copy of the pinned source with the GPU and Wi-Fi build
   above. Keep `TINUX_TPHY_DEBUGFS=1`. Set `TINUX_NATIVE_DRM=1`,
   `TINUX_KEYBOARD_PWM=1` and `TINUX_DESKTOP_FUSE=1`. The MediaTek
   driver, MIPI PHY, panel and dependencies must be built in to show
   the local unlock prompt. Build a matching simpledrm tree without
   the native option. The raw DTB hashes are pinned separately.
2. Apply `tools/menu_policy.py --display` to the clean bootloader
   source in place of `--installed`, following the same isolated
   loader build. Compare two independent builds. Run
   `python3 -IB tests/countdown.py PATH_TO_CLEAN_LOADER` against a clean
   source tree. This runs 20 original and 27 display-menu scenarios.
3. Use `tools/titan2_gpu.py` with the original verified Type-C inputs,
   the new kernel and config digests, `--desktop`, the native
   `--gpu-dtb`, the raw GPU fallback as `--simple-dtb` and this
   variant's `--installed-loader`. Keep installer inputs and virtual
   loaders out of the image. Check both DTBs and compare the unpacked
   contents against the last installed boot image before signing.
4. Retain the signed previous boot and a second verified copy. Confirm
   the hardware Fastboot path. Any write requires separate approval.

The default is `Debian 13 (DRM)`. The second entry is still USB Rescue.
Press a volume key during the three-second countdown to pause. Select
`Debian 13 (simpledrm)` for the third entry. It uses the previous
display tree, sharing the new kernel, encrypted root and initramfs with
the primary entry. A kernel regression can break both. Keep Fastboot
recovery available. Never type a secret into a blank or stale screen.

The build produced matching loader binaries twice. The fallback DTB
matched the previous installed display tree byte for byte. The rescue
kernel and DTB matched, and the only change within the shared initramfs
was the disk kernel config digest. All nine synthetic encrypted guest
cases passed. The guest tests do not exercise the physical display.

### Native panel scale

For new encrypted installations the [root builder](../tools/build_rootfs.sh)
installs [the panel profile](../configs/titan2-monitors.xml) as
`/etc/xdg/monitors.xml` (root, 0644). Keep the configs directory alongside
tools when staging the builder. GNOME and GDM use the same system default.
Mutter matches a single DSI-1 panel at 1440 × 1440 and 59.750 Hz.
Scale 2 gives a 720 × 720 logical desktop. There is no global text zoom,
fractional scaling requirement or rule for an external display.

[Mutter 48](https://github.com/GNOME/mutter/blob/48.7/doc/monitor-configuration.md)
prefers a matching per-user configuration. Change the scale in Settings
to override the default. Check for a pre-existing system or greeter
profile before updating an existing installation. Preserve local choices.
The builder stops on a conflicting system file. The default takes effect
when the next matching session starts. It does not install a desktop or
change the text console, LUKS prompt, rescue or boot menu.

On the audio build the owner's saved panel layout matched the profile.
The system and greeter had no previous monitor file. After installing
the profile we switched users and queried `GetCurrentState` on the active
Wayland greeter's own `org.gnome.Mutter.DisplayConfig` bus. The owner of
that service was the GDM Shell process. It reported scale 2 on DSI-1.
The returning user session also reported scale 2. Locking the desktop
alone would only test the user's Shell. Host tests cover profile staging
and conflicts. A fresh image install was not part of this check.

### Verified native display boot

The handset booted the combined kernel and reached a password-authenticated
GNOME 48.7 Wayland session. The build ID and embedded configuration matched
the candidate. Both display choices share that kernel, so the build ID
alone cannot identify the selected entry. The following live checks did.

- The simple framebuffer and its trigger were disabled in the active
  device tree. The MediaTek display controller owned the connected,
  enabled DSI output. Its framebuffer reported `mediatekdrmfb`. The
  display IOMMU was bound and the overlay was in an IOMMU group.
- Mutter reported 1440 × 1440 at 59.75 Hz and scale 2.25. This is its
  configured mode. No frame-rate benchmark was run. Shell held the
  MediaTek card and the Panthor render node and mapped Mesa 26.3.3.
  In this boot Panthor registered as card0 and the display as card1.
- The pointer looked normal on the first login with
  `CLUTTER_PAINT=disable-clipped-redraws` still set.
- The missing `mboxes` property caused a mailbox request error.
  [The pinned CRTC driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/drivers/gpu/drm/mediatek/mtk_crtc.c#L1215-L1228)
  handles this by writing display registers from the CPU. This concerns
  display programming. Check the renderer separately.

On the same boot we removed the forced redraw setting from the installed
Shell drop-in, kept all four Mesa settings and ran
`systemctl --user daemon-reload` as the desktop user. After logout and
login through GDM, the new Wayland Shell process had no `CLUTTER_PAINT`
variable. It still mapped Mesa 26.3.3 and held the MediaTek display and
Panthor render nodes open. The owner confirmed normal pointer movement
without black specks. No new kernel errors appeared during the check.
This result covers the native display path. The simpledrm fallback
still needs a separate test with these settings.

The document portal was active with a `fuse.portal` mount. Neither the
system nor user manager reported failed units. The keyboard PWM driver
bound, the LED appeared at brightness 0 of 100 and the deferred probe
list was empty. Verify visible keyboard lighting and file chooser behavior
separately. The earlier lock and wake observations were on simpledrm.
That trial did not exercise the third menu entry or system suspend.
The later two-entry build passed [two short wake checks](power.md#battery-suspend-and-wake).

### Audio on the native display build

The original GNOME desktop sometimes showed a volume slider. During a
later login the mixer had no output. Restarting the idle user's
`pipewire-pulse` restored only `auto_null` (Dummy Output). The stock
Tinux profile still reported no ALSA cards. Check `/proc/asound/cards`,
`/proc/asound/pcm` and `wpctl status` before drawing conclusions from
the panel.

For an offline audio build use the native display recipe above with
`TINUX_AUDIO=1`. Keep the same simpledrm DTB and USB Rescue. Use the
matching verified V01.00.14 vendor image offline. Extract only
`firmware/frsm-spk1.bin` from the read-only filesystem into the private
kernel tree under `tinux-firmware/`. Keep the firmware, kernel and
resulting images private. Supply the same file to `tools/titan2_gpu.py`
with `--speaker-firmware`. The build pins both the speaker file and
[the audio include](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/arch/arm64/boot/dts/mediatek/mt6878-unihertz-titan2-audio.dtsi).
The packer checks the compiled tree, the two codec links and the
presence of both private firmware files in the kernel.

The [FS199x driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/sound/soc/codecs/fs199x.c)
requests its speaker model at probe time. The driver and helper are
built in because module loading is locked. Keep the calibration behavior
and the board's factory resistance fallback. The register's dB scale
is undocumented. For the first boot keep desktop audio away from the
card and leave playback and capture closed. Check the AFE, MT6369,
FS199x and Titan2 card, kernel diagnostics, and mixer routes first.
Do not infer output safety from successful card registration.

The separate GPL-2.0-or-later [Serlk UCM profiles](https://github.com/Serlk/titan2-tools/tree/d3f83853e8f01f7ab197faa5756c0a5945d2cd7a/tools/ucm/Titan2)
describe PCM 0 for the receiver, PCM 1 for the speaker and PCM 2 for
the internal microphones. Check the live mapping before use. The
HiFi profile prioritizes the speaker and sets its volume when selected.
Review it against the installed PipeWire and WirePlumber before deployment.
Defer voice calls and analog USB-C routing to separate tests.

Offline evidence on the V01.00.14 build included the verified private
model, a raw DTB comparison showing only four status changes and a
configuration comparison showing only the two FourSemi drivers and
the firmware list changed. The signed menu retained its loader,
simpledrm DTB and rescue payload. All nine synthetic encrypted guest
scenarios passed. They do not exercise the physical sound hardware.

### First audio boot

The V01.00.14 handset booted the signed audio build after a Fastboot
update to `boot_a` only. The running build ID and configuration matched.
The previous image and an additional verified copy remain available.
The normal DRM tree enables the four audio nodes. The simpledrm tree
leaves them disabled. The fallback did not run during this check.

We used WirePlumber's `video-only` profile for GDM and the user so that
desktop clients could not automatically start the new device. GNOME
showed Dummy Output. A browser could keep playing into that virtual sink.
Pause existing streams before making a real output available.

- The FS199x driver detected the amplifier and loaded the private
  4,882-byte model file. The MTKAIF interface calibration succeeded.
- ALSA reported Titan2 as its card driver, ID and name. The platform
  driver was `mt6878-titan2`. Verify the ALSA driver string for UCM
  lookup before using the directory suggested in the upstream notes.
- PCM numbers 0 through 4 reported codec playback, speaker playback,
  microphone capture, I2SIN4 capture and bidirectional voice respectively.
  All six playback and capture directions were closed. The 34 controls
  referenced by the master and HiFi profiles were readable. The DAPM
  endpoints were off despite enabled pin switches.
- The amplifier reported dummy regulators for PVDD and DVDD. The codec
  reported an unset DMA mask. The card registered with no deferred probes.
  The speaker volume control read 959 out of 1023. This raw value does
  not establish sound pressure. Speaker protection programming occurs
  in the driver's playback path and was outside the registration check.

The separate Debian arm64 guest parsed a media-only UCM test profile
against libasound 1.2.14 with a placeholder card ID. This established
the PCM mappings only. Keep the original GPL license on derivative
profiles and verify target discovery on the phone.

### Built-in speaker on Debian 13

The owner heard both 16-bit and 32-bit test pulses on the internal
speaker, then confirmed playback in Chrome from GNOME. The first very
quiet pulses were inaudible. The playback pointer advancing, the
amplifier reporting clock lock and the ASoC speaker path switching on
were useful diagnostics. None of these confirmed audible sound alone.

The handset used Debian Stable's alsa-ucm-conf 1.2.14-1, PipeWire 1.4.2
and WirePlumber 0.5.8. No new kernel or reboot was needed after the
first audio boot. The change only covers media playback on the native
display entry. It does not configure the receiver, USB-C headset,
microphones or call audio.

The private speaker-only adaptation of the pinned Serlk profiles keeps
the upstream license. It has one HiFi verb and one Speaker device.

- The master file lives under `/usr/share/alsa/ucm2/Titan2/`.
  The link `conf.d/Titan2/Titan2.conf` relative to the UCM root points
  to `../../Titan2/Titan2.conf`. Opening `hw:Titan2` through libasound
  resolved the speaker playback device to `hw:Titan2,1`.
- BootSequence switches the speaker off, clears the two DL1 to I2SOUT4
  routes and resets Speaker Volume to zero. The HiFi verb enables
  the corresponding CH1 and CH2 routes before PipeWire opens the PCM.
  DisableSequence removes both in reverse order.
- The Speaker device selects stereo PCM 1, playback priority 100.
  Its enable sequence sets the tested raw volume before switching the
  speaker on. Disable switches it off before setting the volume to zero.
  Omit PlaybackMixerElem and PlaybackVolume in this version.
- Install the [WirePlumber fragment](../configs/80-tinux-speaker.conf)
  under `/etc/wireplumber/wireplumber.conf.d/`. It matches only the
  Titan2 card and keeps desktop volume in the
  [software mixer](https://pipewire.pages.freedesktop.org/wireplumber/daemon/configuration/alsa.html).
  The kernel control has no dB information. The software setting does
  not restrict applications with direct access to the ALSA controls.

Pause clients before any profile change. During discovery the Speaker
enable sequence also left the switch off and volume zero. After removing
the temporary video-only override we reloaded the user service manager
and restarted WirePlumber. Verify one HiFi speaker output, software
mixing and no capture node. Mute that output at a low level and check
the mute survives a WirePlumber restart **before** enabling the speaker
sequence. Check application mute separately. Inspect the default device
with `wpctl inspect @DEFAULT_AUDIO_SINK@` and its volume with
`wpctl get-volume @DEFAULT_AUDIO_SINK@`.

The desktop used 48 kHz stereo S32_LE. Only PCM 1 playback opened.
One DL0 missing-backend message occurred during discovery. DL0 is the
separate codec path and stayed closed in the browser test. No FS199x
fault was reported. To isolate audio again, pause playback and mute,
restore the temporary video-only service profile, reload the user
manager and restart WirePlumber. Check all PCM directions have closed.

#### Interpreting the volume control

The tested software mixer keeps the ALSA control fixed. The GNOME
percentage applies another gain. For example, at 50% the stored
channel factor was 0.125, about −18 dB. A raw ALSA value of 768
displayed as 75% on the 0–1023 scale. That percentage describes the
control position, not sound pressure.

Serlk's [HiFi settings](https://github.com/Serlk/titan2-tools/blob/d3f83853e8f01f7ab197faa5756c0a5945d2cd7a/tools/ucm/Titan2/HiFi.conf#L50-L74)
start the speaker at 768 and expose the mixer to userspace.
The [FS199x driver](https://github.com/Serlk/titan2-linux/blob/fbb73db066ac2a04eaaa7052e6f07fd2b10ea027/sound/soc/codecs/fs199x.c)
initializes it at 959 and does not specify a dB curve. Another Titan 2
port [reports 896 and about 0.094 dB per step](https://github.com/npushkarev/titan2-linux/blob/104fd4346d5b31b258988df12ab636ed8cc77c67/platform-driver/native-audio/README.md#L41-L56).
Its [actual loader](https://github.com/npushkarev/titan2-linux/blob/104fd4346d5b31b258988df12ab636ed8cc77c67/ansible/roles/titan2_native_audio/files/audio-load#L34-L36)
overrides both limits to 1023 on a different driver. None of those
figures establishes a safe acoustic limit.

The owner found 768 quiet. With the system slider at 50% and one active
Chrome stream, we briefly stepped the speaker control from 768 to 896 in
increments of 16. The control returned to 768 after the nine steps.
The driver logged no amplifier protection event. This short comparison
does not establish sustained output, distortion or thermal limits.

The next trial changed the Speaker enable level to 896 with playback
paused. WirePlumber restarted with the output muted at 50%. Both the
ALSA control and the amplifier read back 896 during playback. Returning
to 768 requires only the previous `HiFi.conf` and a WirePlumber restart
with playback paused and the output muted. This round tested service
restarts. The next cold boot and a new login still need checking.

A separate short comparison reached the driver's maximum code of 1023.
The desktop volume changed from the specified 30% during the last
step. The check stopped the trial and restored 896, confirmed by the
ALSA control. A later desktop reading was 100% and was reset to 30%.
There was no reported amplifier fault. This was an interrupted test,
with no reliable comparison at constant software volume. It did not
qualify 1023 for daily use.

The owner subsequently selected 1023 for the installed system. With all
playback paused and the sink muted, we applied that profile. After a
WirePlumber restart the ALSA control read 1023 and GNOME retained the
30% muted setting. The chip still held the earlier value in standby.
A stream of digital zeros through the muted PipeWire speaker caused the
driver to apply the new setting. The chip volume field read back 1023
during the stream. All six PCM directions closed afterwards and the
amplifier returned to standby. This verified programming only.

1023 is the full hardware volume code. The GNOME slider still controls
software volume. Direct ALSA clients can change the hardware control
independently.
The builder can regenerate the 896 profile. Pause all streams and mute the output
before replacing the HiFi file and restarting WirePlumber.

#### Rebuild the speaker profiles offline

Use the [pinned source directory](https://github.com/Serlk/titan2-tools/tree/d3f83853e8f01f7ab197faa5756c0a5945d2cd7a/tools/ucm/Titan2)
from the external project. Set `UCM_SOURCE` to this directory and
`WORK` to a private directory outside the checkout. Each output
directory must be new. The helper only writes files and has no
installer or device access.

```sh
python3 -I -B tools/titan2_speaker.py "$UCM_SOURCE" "$WORK/discovery"
python3 -I -B tools/titan2_speaker.py "$UCM_SOURCE" "$WORK/quiet" --level 768
python3 -I -B tools/titan2_speaker.py "$UCM_SOURCE" "$WORK/trial" --level 896
```

The tool also accepts an explicit `--level 1023` to reproduce the
owner's final configuration. The 896 and 1023 profiles matched the
respective installations byte for byte. The default remains discovery
with the speaker off. Keep the generated GPL-2.0-or-later files outside
the project. Start new boards with discovery and test outputs separately.
Full gain with loud material could damage the speaker or hearing.
No acoustic calibration or sustained full-volume test was performed.

## Native display with one Debian entry

The installed two-entry layout uses `--native`
with the existing `--installed` two-entry loader. Supply the matching
`--installed-loader`, `--desktop`, `--speaker-firmware` and `--bluetooth`
arguments for the Bluetooth build. Use the native source DTB for
`--gpu-dtb`. Omit `--simple-dtb`. The loader, config parser and
[menu tests](../tests/countdown.py) retain the three-second countdown
and cancel-on-input behavior. The menu contains one `Debian 13` entry
using the MediaTek panel and one `USB Rescue` entry.

The earlier `--simple-dtb` option requires the separate display loader
and is retained for rebuilding the historical three-entry fallback on
the host. Keep the paired fallback image privately. Restoring it requires
working Fastboot and another write to `boot_a`. The reduced menu cannot
switch display drivers on-device.

The two-entry Bluetooth candidate passed 20 countdown simulations
and nine synthetic encrypted guest scenarios. The old three-entry path
also passed 27 simulations. The native DTB, embedded kernel config and
initramfs matched the first guarded Bluetooth image. The disk kernel
has the [optional codec fix](network.md#optional-codec-query). The
rescue stanza and payload are unchanged.

On the handset the owner confirmed just the two entries, an unattended
countdown to disk unlock and a successful desktop login. SSH returned.
A further kernel update retained the same menu and rescue content.

### Keyboard lighting and haptics

The owner saw the keyboard LED at 30% for six seconds. The control
returned to zero without changing the display brightness. The first
100 ms rumble was inconclusive. The owner felt the second 300 ms
`FF_RUMBLE` pulse using `regulator-haptic` at the existing voltage.
No input events were collected by these tests.

## Internal microphone probe

On the two-entry build, the six PCM directions were closed. With consent,
a one-shot test opened `hw:Titan2,2` for five seconds at 48 kHz, stereo,
signed 16-bit little endian. The [MT6369 profile](https://github.com/Serlk/titan2-tools/blob/d3f83853/tools/ucm/Titan2/HiFi.conf#L131-L174)
maps AIN0 and AIN2 to the left and right preamps. Both PGA controls
stayed at 0 dB. The ADC paths fed UL0 through the two ADDA links.

The phone processed 240,000 frames in memory. One-second AC RMS
levels peaked at −44.5 and −41.6 dBFS and fell below −80 dBFS on
both channels. Neither channel clipped. Only aggregate measurements
left the handset. The program restored all 13 controls, verified that
every PCM closed and retained no audio. This establishes signal on
both channels. The individual microphone positions, desktop input
quality, echo cancellation and call routing still need separate tests.

### Optional desktop input

The [profile builder](../tools/titan2_speaker.py) keeps its original
speaker-only output by default. Choose an independently verified
speaker level and use the same value for all three profiles. With the
pinned input and work directories described [above](#rebuild-the-speaker-profiles-offline),
build the additional profiles in new directories.

```sh
python3 -IB tools/titan2_speaker.py "$UCM_SOURCE" "$WORK/probe" --level "$LEVEL" --input probe
python3 -IB tools/titan2_speaker.py "$UCM_SOURCE" "$WORK/internal" --level "$LEVEL" --input internal
```

Both profiles put digital UL0 links in the verb so the front end can
open. Only the internal Mic enable sequence selects the preamps and
turns on the microphone switches. Probe uses the disable sequence for
both actions. Both keep the software mixer and avoid exposing the
analog headset, receiver or speech devices.

An isolated ARM64 guest with Debian's libasound2t64 1.2.14-1+deb13u1
and alsa-ucm-conf 1.2.14-1 parsed all three profiles. The guest had no
sound card, so the test substituted Titan2 for the card ID. It checked
the speaker on PCM 1 and, for both optional profiles, stereo Mic on PCM 2.
The real controls, mute state and mixer policy require a physical test.

On the handset, pause all streams and mute the output before touching
the card profile. Retain the previous speaker settings and check the
[software mixer rule](../configs/80-tinux-speaker.conf). Test the probe
files on the same card first. Restart the user's WirePlumber, verify
`@DEFAULT_AUDIO_SOURCE@` is the internal device, mute it with
`wpctl set-mute @DEFAULT_AUDIO_SOURCE@ 1` and verify the mute survives
another service restart. Both hardware mic switches should be off with
the probe profile. Only then install the internal profile with consent.
Recheck the source, sink, mute and gain before resuming playback.

The physical test followed that sequence. The master and HiFi files
were checked against the previous generated pair. The stereo PipeWire
source reported `hw:Titan2,2` and FL, FR channels. The user's raw speaker
gain was unchanged. The speaker's previous volume was restored.

With consent, a separate PipeWire test received digital silence for
the first half second, then unmuted the source for four seconds.
Both channels had signal (−65.1 and −68.5 dBFS AC RMS) and zero clipped
samples. The test retained no audio. It muted the source again on exit.
After idle suspension all six PCM directions were closed. ASoC showed
the two microphones and speaker powered off. This mute applies to the
desktop source. It does not prevent direct ALSA access. On the next boot
the source remained muted after GNOME login.

The boot log contained an earlier DL0 missing-backend warning before the
profile update. This profile routes DL1 and UL0. No new backend warning
appeared during the capture test. On the recovered boot we saw one DL0
warning during desktop audio startup, after unlock. The active desktop
profile still exposed the expected source and sink. Check the codec
playback path separately before testing the receiver. Do not enable a
speaker or microphone route to work around a DL0 probe.

### Titan 2 PCM probing

The speaker uses DL1 and the microphone uses UL0. Codec playback on
PCM 0 (DL0) has no active backend in this profile. [PipeWire 1.4.2](https://github.com/PipeWire/pipewire/blob/1.4.2/spa/plugins/alsa/acp/acp.c)
also probed devices for a Pro Audio profile. That was a plausible cause
of a DL0 error during login. [PipeWire 1.6.9](https://github.com/PipeWire/pipewire/blob/1.6.9/spa/plugins/alsa/acp/acp.c)
can skip that extra probe. The [WirePlumber rule](../configs/80-tinux-speaker.conf)
applies to the Titan2 ALSA card only. Keep UCM and software mixing enabled.

For the tested ARM64 Debian 13 combination, review any existing backports
preferences before installing [the pin](../configs/tinux-pipewire.pref)
under `/etc/apt/preferences.d/` and [the source](../configs/tinux-pipewire.sources)
under `/etc/apt/sources.list.d/`. The wildcard pin blocks all other
trixie-backports packages, so merge it with any local exceptions. Refresh
the signed indexes and simulate the transaction first. Include
`gstreamer1.0-pipewire` with the other nine packages in the pin. With
that bridge omitted APT proposed removing GNOME Shell and GDM.
Use `--no-remove --no-install-recommends` and stop if unrelated changes
appear. On this device ten packages moved together from 1.4.2-1 to
1.6.9-2~bpo13+1, with nine dependencies from Stable.

Stop playback and recording before restarting the user services.
On the running handset, `EnumProfile` changed to `off` and `HiFi`.
The stereo sink and source used `hw:Titan2,1` and `hw:Titan2,2`.
The speaker control stayed at 1023, software volume returned to 28%
and the source remained muted. Do not copy these volume
settings to another speaker. ASoC uses `dev_err_once` here.
Check for `DL0_FE` again after a fresh kernel boot and desktop login.

On the next kernel boot, a fresh GNOME login showed no DL0 error.
The same two stereo endpoints were present and the microphone stayed
muted. Debian Stable's `rtkit` service was active. Its journal for
that boot recorded eight real-time priority grants and eight nice
adjustments. These are requests granted over the boot, not a count
of simultaneous real-time threads. The previous RTKit warnings were
absent. This check used service and route state only. It did not play
or capture audio.
