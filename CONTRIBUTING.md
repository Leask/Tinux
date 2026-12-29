# Contributing to Tinux

Read the [handoff](docs/handoff.md) before resuming a hardware experiment.
Coding agents should also read [AGENTS.md](AGENTS.md).

The easiest way to help is to reproduce a host test, add a synthetic
failure case or review a claim against its [hardware evidence](docs/usb.md#handset-terminal-results).
Please read the [license](LICENSE) and [privacy rules](SECURITY.md) first.

## Prepare a change

1. Use a Git checkout and a separate private directory for all inputs,
   logs and outputs. Review `.githooks/pre-commit` and
   `tools/check_index.py`, then enable the hook in this clone.
2. Keep changes focused. Add an exact path to `.gitignore` for each
   reviewed new source file and its parent directories. Stage only the
   paths you intend to publish. The default rule ignores everything else.
3. Check the staged diff and run the same offline checks as CI. The
   tests run from the working tree. The publication guard reads the index.

```sh
git config --local core.hooksPath .githooks
git diff --cached --stat
git diff --cached
sh tools/check.sh
```

A hook can miss personal information. Check all commits before pushing.
A CI failure comes too late to keep an uploaded secret private.

## Report a result

Describe the build, the expected outcome, what was observed and how the
test ended. Distinguish synthetic tests, QEMU and a physical handset.
For hardware, include the variant and public firmware release, the
partitions changed and the extent of any restore verification. Omit
identifiers, raw command output, dumps, photographs and personal paths.

Keep the default RAM target independent of phone storage. Propose changes
to its safety checks separately and include a negative test. Document any
new external dependency, its revision and its license. Keep upstream
sources, binaries and generated images outside the repository.
