---
name: setup
description: Review the devenv baseline (shared files and one CLAUDE.md block for ~/.claude) and apply it after the user's consent, asking about each conflict and each overlapping line first. Only the user can run it, by typing /devenv:setup.
argument-hint: "[decline]"
disable-model-invocation: true
allowed-tools: Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py *)
---

# Setup

The baseline is a set of files and CLAUDE.md lines the plugin keeps current in `~/.claude`. This skill shows
what it would change, asks the user about every conflict and every overlapping line, and writes only after
the user says yes. That first yes is the consent: afterwards the SessionStart hook applies conflict-free
changes of a new plugin version by itself and names them in one line.

With the argument `decline`, run only
`devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --decline --py ${user_config.python}`, pass its line
on, and stop. Any other argument: say that `decline` is the only one and run nothing.

## Step 1: dry-run

Run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --py ${user_config.python}` and show every
output line unchanged, then the exit code.

- Exit 1: the line on stderr says why nothing can be written (CLAUDE.md block markers, a symbolic link, the
  bundle). Pass it on and stop; the user fixes it, then runs `/devenv:setup` again.
- The summary line reads `baseline dry-run version=… new=N update=N same=N conflict-modified=N
  conflict-unrecorded=N skipped=N block=<state> remove-lines=N writes=N`. When every count is 0 and the
  block is `none`, the baseline is empty: say so and stop.

## Step 2: one question per conflict

For each `conflict-modified <target>` and `conflict-unrecorded <target>` line, and for a `block
user-modified` or `block unrecorded` line, ask one question about that item alone:

1. Keep yours (recommended): the file or block stays as it is. To stop it being reported, the user can add
   `- file: <target>` (or `- line: <id>` for one block line) under `## baseline-skip` in
   `~/.claude/devenv.local.md`.
2. Take the baseline: the item is overwritten after a backup. Note `--take <target>` (`--take block` for the
   block) for Step 4.

Never pick for the user.

## Step 3: overlapping lines

The `remove-line N: <text>` lines are older lines the bundle lists as replaced; they are removed on apply.
`kept-line` lines are listed but stay, with the reason. Then read `~/.claude/CLAUDE.md` and compare each
`block-line + <text>` with the lines outside the block. A line that says the same thing in other words and
is not a `remove-line` is a candidate. Show each candidate with its line number and ask, one at a time:
remove it, or keep it (recommended). The meaning check is yours to propose and the user's to decide; never
remove a line the user did not choose.

When the user chose any line, run the dry-run again with every `--take <target>` and `--drop <N>` option:
`devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py [--take <target>]... [--drop <N>]... --py ${user_config.python}`.
It prints `drop-line N:HASH <text>` for each chosen line; show those lines. Step 4 passes `--drop N:HASH`, so
a line that changed in the meantime is refused instead of removed.

## Step 4: apply or decline

Show the exact command, then ask once whether to apply it now.

- Yes: run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --apply [--take <target>]... [--drop N:HASH]... --py ${user_config.python}`.
- No: run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --decline --py ${user_config.python}`.
  The SessionStart line stays quiet until the next plugin version.

Show every output line unchanged and the exit code. The `backup <folder>` line names where the files that
were overwritten were copied first; restoring one is copying it back.

## What the script guarantees

- Nothing is written without `--apply`. Files the user changed, and files that existed before without a
  record, are never overwritten unless named with `--take`.
- CLAUDE.md is written only when it holds no block marker or exactly one START line before one END line,
  both outside code fences. Headings, fences, rules, blank lines and table lines are never removed. The BOM
  and the line endings stay as they were.
- A symbolic link at a target or at CLAUDE.md is refused. A failed backup writes nothing; a failed write
  restores what that run changed.
- Older lines in the user's own words can be listed under `## baseline-replaces` in
  `~/.claude/devenv.local.md` as `- <id>: <exact older line>`; they are then removed like the bundle's own
  `replaces` lines.
