# Checking the Titan 2 storage layout offline

The RAM kernel still excludes UFS. This host tool checks the storage
layout saved before the Linux trials. It can also compare two normalized
reports from one user data logical unit (LUN) against that layout. It
never opens a phone connection or changes a partition or read-only flag.

## Evidence so far

| Input | Result |
| --- | --- |
| Existing .14 recovery set | Two captures of each of five GPT regions matched the saved digests. The protective MBR, both headers and both tables passed. All 77 entries were in bounds and disjoint. |
| Synthetic user LUN reports | The tests exercised unit conversion, expected geometry, missing and busy devices, and read-only checks. |
| [Android and QEMU observations](ufs.md) | Two Android snapshots matched the saved GPT on LUN 2. The separate PCI test detected writable or missing virtual disks. |
| Titan 2 native Linux with UFS enabled | Pending. No physical UFS trial has been run under the Tinux kernel. |

Use `sh tools/check.sh` to run the public synthetic tests. For the
offline checks below, use an existing, trusted private backup outside
the checkout. Never post the backup, manifest or reports to GitHub.

## Validate saved GPT fragments

```sh
python3 -I -B tools/ufs_inventory.py "$BACKUP"
```

The directory must contain `gpt.json` and two separate files for each
region. Their names are `<region>.1.img` and `<region>.2.img`. The five
region names are `protective-mbr`, `primary-header`, `primary-table`,
`secondary-table` and `secondary-header`. The JSON array has one object
per region with exactly `name`, `lba`, `sector`, `bytes`, `sha256` and
`reads_match`. The [synthetic fixture](../tests/test_ufs.py) shows the
format. Keep the acquisition manifest trustworthy independently of the
copies. Matching files alone cannot authenticate their origin.

This is a strict profile of the [observed .14 layout](recovery.md#rooted-android-backup-on-the-test-handset).
Logical blocks are 4096 bytes. Each array contains 77 entries of 128
bytes. The table CRC covers the entries and excludes the sector padding.
The backup array begins seven blocks before the last header and occupies
three blocks. Four intervening blocks remain outside the array.
A disk GUID of zero is accepted. A GUID cannot establish device identity.

Success prints `TINUX_GPT_OK partitions=77`. The tool checks the structure
of the user LUN only. The boot LUNs, partition contents, write protection
and recoverability are outside this check.

## Compare two offline reports

Run this only with a data LUN number established independently on the
same handset. Device names such as `sda` can change across boots.

```sh
python3 -I -B tools/ufs_inventory.py "$BACKUP" \
    --lun "$LUN" --reports "$FIRST" "$SECOND"
```

Each report is a separate UTF-8 JSON file describing a single parent
device and its complete ordered list of child partitions.

| Scope | Required fields |
| --- | --- |
| Parent | `controller` is the board device-tree path `/soc@0/ufshci@112b0000`. `lun` is the expected data LUN number, `logical_block_bytes` is 4096, `sectors_512` covers the whole disk and `partitions` is an array in GPT index order. |
| Each child | `number` is its one-based GPT index. `start_512` is the first LBA multiplied by 8. `sectors_512` is the inclusive block count multiplied by 8. |
| Parent and every child | `ro` must be integer 1. `mounts`, `swap` and `holders` must each be integer 0. A missing observation must stay unknown and fail the comparison. |

Both reports must match the same reference exactly. Extra or duplicate
fields, booleans in place of integers, missing partitions and mismatched
units fail. Success adds `TINUX_USER_LUN_REPORTS_MATCH`. A failed check
returns a nonzero exit status with a stage marker and omits private
file contents. Two distinct files can still come from the same capture.

## Before any hardware test

The [Android observations](ufs.md) identify the exposed SCSI units on
one build. A future Linux collector must account for every device,
reject unknown or busy nodes and establish how writes are prevented
from first probe through shutdown. Consistent reports from one LUN
cannot prove these properties. Keep the [existing diskless target](boot.md)
unchanged and separately review any experiment that would enable UFS.
