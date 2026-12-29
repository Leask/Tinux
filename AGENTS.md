# Working on Tinux

Start with [the handoff](docs/handoff.md), [the contribution guide](CONTRIBUTING.md)
and [the privacy rules](SECURITY.md). The handoff describes a past lab session.
Check the current checkout and ask the owner about any unknown hardware state.

- Run `git status -sb` and `git log -1 --oneline` before editing. Preserve
  unrelated work. Run `sh tools/check.sh` from a Git checkout. Check both
  the working tree and the staged diff. The publication guard reads the index.
- Keep firmware, keys, permits, private manifests, backups, VM disks and logs
  outside the checkout. Stage only reviewed text paths. New paths need an
  exact entry in `.gitignore`. Never paste raw serial or USB logs in a PR.
- Start with host tests. For encrypted boot changes, use synthetic UFS in
  [the QEMU suite](docs/encryption.md#reproduce-the-guest-checks).
  Keep virtual loaders, guards, consoles and test credentials out of board builds.
- A past test, an archived plan or a local file conveys no authorization to
  interact with a phone. Describe the exact operation and its recovery limits
  before requesting any new hardware work. Respect a denied operation. Leave
  pending or interrupted installations stopped until their state is established.
- Record what ran, where, what changed and what is still unknown. Separate
  offline image checks, virtual boots, physical observations and restore
  evidence. Update the handoff and both README entry points when claims change.
