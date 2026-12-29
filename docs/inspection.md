# Inspect an encrypted Debian root

This is a separate diagnostic menu. Keep the existing [USB rescue](rescue.md)
for inventory when the disk is absent or unreadable. The new menu retains
that entry as its highlighted choice. The other choice, **Inspect encrypted
Debian**, uses the disk kernel for dm-crypt and the Mac's verified Debian
RAM image for tools. Neither choice boots the installed userspace.

## Boundaries

- The builder extracts the expected LUKS and filesystem UUIDs and disk
  geometry from the original disk boot archive. It compares them with the
  saved GPT profile and requires the same inventory receiver. An installer,
  a different platform or a different disk extent is rejected. Preserve the
  private disk initrd, its independently recorded digest and the exact
  matching build inputs. They do not contain an unlock key.
- The inspection entry runs the preflight read-only guard as PID 1's child.
  The kernel supports swap but this entry checks that it stays inactive.
  All three UFS disks and their 77 partitions must report read-only. The
  normal helper for making a target writable is absent. As in preflight,
  controller initialization precedes these software checks.
- The expected LUKS2 identity is checked before any credential request.
  Only the ordinary RAM payload protocol is used. The channel closes before
  the local passphrase prompt. The [Debian unlock tool](https://manpages.debian.org/trixie/cryptsetup-bin/cryptsetup-open.8.en.html)
  gets a single timed attempt with a read-only mapping. No key is saved.
- The mapping must have exactly the expected underlying partition and
  report read-only. The Btrfs identity must also match. The top level
  is mounted with `ro,nodev,nosuid,noexec,rescue=nologreplay,skip_balance`
  to avoid [tree log replay](https://btrfs.readthedocs.io/en/latest/ch-mount-options.html).
  Only the completion marker and layout metadata are checked. Home files
  are never listed. No installed binaries are run. Swap remains inactive.
- The inspector unmounts the volume, closes the mapping, detaches the
  RAM tools and checks the original protection state before reporting
  success. It powers off without a shell. Treat any unexpected failure
  as a reason to stop. Do not retry a format or attempt a repair.

This diagnostic cannot restore a missing header, repair Btrfs, recover
lost keys or establish that all files are readable. An unlocked bootloader
can run altered software. Use only trusted images and never enter a real
passphrase into a virtual guest or an unfamiliar prompt.

## Reproduce on synthetic UFS

Use the same Apple Silicon environment, inputs and Bash function as
[the encrypted guest checks](encryption.md#reproduce-the-guest-checks).
Build the separate preflight guard as described in
[preflight](preflight.md#reproduce-on-apple-silicon). Keep its recorded
digest. Do not substitute the installer's write-capable helper. Each
directory in this example must be new.

```bash
inspect_tinux_guest() {
    run_tinux_guest "$@" --inspect \
        --readonly "$WORK/readonly" --readonly-sha256 "$READONLY_SHA256"
}
inspect_tinux_guest "$WORK/view"
inspect_tinux_guest "$WORK/view-early" --early
inspect_tinux_guest "$WORK/view-cut" --interrupt
inspect_tinux_guest "$WORK/view-incomplete" --incomplete
inspect_tinux_guest "$WORK/view-faults" --faults
```

The harness uses fresh synthetic disks. Fixture creation and controlled
fault injection are **writable** VM operations. Inspection boots have
separate traces. For each inspection and inventory boot the harness
rejects write commands, compares the entire simulated user LUN with its
pre-boot hash and checks the other LUNs. It also checks for shutdown,
credential echo and an unexpected handoff to the installed OS. The
inspection transport uses a virtual serial channel in QEMU. The retained
inventory entry exercises a simulated USB gadget.

## Interpreting a result

| Console result | Meaning |
| --- | --- |
| `LAYOUT_OK` | The expected root, completion marker, home directory and swapfile metadata passed. Contents and swap activation were not tested. |
| `ROOT_MISSING` | No usable `@` subvolume under the expected name. |
| `HOME_MISSING` | Home is missing, is a symlink or is not part of the root subvolume. |
| `ROOT_INCOMPLETE` | The completion marker is missing, unsafe to read or does not match. |
| `SWAP_MISSING` | The swap subvolume or expected 8 GiB file is missing or its metadata does not match. |
| `TINUX_INSPECT_REJECT identity` | No matching LUKS2 volume was found. No passphrase was requested. |
| `TINUX_INSPECT_REJECT wire` | The received compressed payload failed verification before the unlock prompt. |
| `TINUX_INSPECT_REJECT unlock` | Unlock did not succeed. No filesystem inspection occurred. |
| `TINUX_INSPECT_REJECT filesystem` | The expected Btrfs identity was not found after unlock. |
| `TINUX_INSPECT_REJECT cleanup` | The final teardown or read-only check failed. Do not accept a layout result. |

Other rejections identify the failed stage. Preserve the sanitized
result and keep the original media untouched. A negative result cannot
distinguish every possible cause.

## Results on synthetic media

Five runs covered 20 virtual starts. The five guest installations (one
intentionally interrupted) and four fault preparations created the test
conditions. The eleven read-only boots comprised nine encrypted checks
and two independent inventory sessions. Each returned the expected status,
recorded zero writes and preserved the full simulated user LUN digest.

- A complete install passed inspection. One wrong passphrase was rejected.
- A different expected LUKS UUID and a corrupted RAM payload both stopped
  before a passphrase prompt.
- Stopping the VM just after LUKS opened left no matching Btrfs. The new
  entry reported `filesystem`. Independent inventory still succeeded.
- Moving the completion marker, hiding the swapfile, substituting a home
  symlink and renaming the root each produced a distinct status.

These failures are controlled guest conditions. The interrupted setup is
not a physical power-loss test. The checks do not simulate malicious
filesystem structures, damage to the LUKS header or loss of USB power.

## Offline board build

`python3.11 -I -B tools/crypt_inspect.py --help` lists the private
inputs. Use the matching board versions of the preflight inputs, the
verified disk initrd and digest, the ARM64 early crypto archive and the
local keyboard helper. The packer checks the private unsigned Android
v4 payload and reserves AVB headroom. The output contains private GPT
fingerprints and volume identifiers. Do not publish it. No installation
permit or physical connection is required to build it.

The existing manual menu and independent inventory image remain available.
This experiment does not establish hardware acceptance, physical USB
behavior, keypad unlock, power stability or repair capability.
