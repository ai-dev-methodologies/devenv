---
name: setup
description: Review the devenv baseline (shared files for ~/.claude and the CLAUDE.md block items to choose from) and apply it after the user's consent, asking about each conflict, each block item and each overlapping line first. Only the user can run it, by typing /devenv:setup.
argument-hint: "[decline]"
disable-model-invocation: true
allowed-tools: Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py *), Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py *)
---

# Setup

The baseline is a set of files the plugin keeps current in `~/.claude`, plus block items the user may choose
for a marked block in `~/.claude/CLAUDE.md`. This skill shows what would change, asks the user about every
conflict, every block item and every overlapping line, and writes only after the user says yes. That first
yes is the consent: afterwards the SessionStart hook applies conflict-free changes of a new plugin version by
itself, rebuilds the block from the stored choice, and names what changed in one line.

Steps 1 to 5 review and apply the baseline; Step 6 asks which cross critic to use. Step 6 runs even when
Steps 1 to 5 end early.

With the argument `decline`, run only
`devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --decline --py ${user_config.python}`, pass its line
on, and stop. Any other argument: say that `decline` is the only one and run nothing.

## Step 1: dry-run

Run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --py ${user_config.python}` and show every
output line unchanged, then the exit code.

- Exit 1: the line on stderr says why nothing can be written (CLAUDE.md block markers, a symbolic link, the
  bundle). Pass it on, skip Steps 2 to 5 and go to Step 6; the user fixes it, then runs `/devenv:setup`
  again for the baseline.
- The summary line reads `baseline dry-run version=… new=N update=N same=N conflict-modified=N
  conflict-unrecorded=N skipped=N user-removed=N kept-user-file=N block=<state> remove-lines=N writes=N`,
  followed by one line
  per file, the `selection` line, `gone-item` or `new-items` lines when the bundle changed since the last
  choice, and `WARNING:` lines for `## baseline-skip` entries it could not read (pass them on).
- Exit 2 is a usage error in the command line: fix the arguments, do not retry the same line.

## Step 2: files that already exist

The bundle is the reference version of its rules files, agent definitions and link commands. Gather every
`conflict-modified <target>` and `conflict-unrecorded <target>` line into one list, show it, and ask once for all
of them:

1. All to the bundle version (recommended): every listed file is overwritten after a backup. Note `--take-all`
   for Step 5.
2. Choose per file: ask about each listed file; note `--take <target>` for each one the user takes.
3. Keep mine: the files stay as they are. To stop one being reported, the user can add `- file: <target>` under
   `## baseline-skip` in `~/.claude/devenv.local.md`.

For each `user-removed <target>` line (a file the user deleted after it was placed), say that it stays
removed, and ask whether to place it again; yes adds `--take <target>`.

A `kept-user-file <target>` line is the user's own settings file (`devenv.local.md`): it was placed only
because it was missing and is left as it is. Nothing to ask.

Never pick for the user.

## Step 3: choose the block items

Run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --items --py ${user_config.python}`. It prints
`section <title>` lines and, under each, `item <id> <mark> <text>`: mark `x` is in the stored choice, `new`
was added to the bundle since that choice, `-` is not chosen. Show the items section by section with the
stored choice as the default, and ask the user which ids to keep. The user may answer per item, per section,
all, or none. Only the chosen ids go into the block, under their section titles.

Every apply replaces the whole block between `<!-- DEVENV:START … -->` and `<!-- DEVENV:END -->`: lines the
user edited by hand inside it are overwritten (the backup keeps them, and the dry-run says so with a
`block-note` line). Say this before the user chooses. Note the choice as `--select <ids>` (comma-separated),
`--select-all`, or `--select-none`. A stored choice rebuilds a block the user deleted by hand, so the way to
remove the block for good is `--select-none`: it removes the block and empties the choice.

## Step 4: bring CLAUDE.md up to date

The block replaces the older lines it stands for; this step finds them so the file does not say the same thing
twice. Lines outside the block are never changed unless the user picks them here.

1. Run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --outside-lines --py ${user_config.python}`. It
   prints every sentence line of `~/.claude/CLAUDE.md` outside the block and outside code fences as
   `N:HASH<TAB>text`. It does not judge meaning.
2. Compare each chosen item with those lines. A line that says the same thing as an item is a candidate. Show the
   candidates as one table, `line number · line · item id`. The meaning check is yours to propose and the user's
   to decide.
3. Ask once: Remove all (the listed lines), Choose lines (ask about each), or Keep them; never remove a line the
   user did not choose.
4. Run the dry-run again with the choice and every `--take` and `--drop N:HASH` option, using the `N:HASH` the
   listing printed:
   `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py [--select <ids>] [--take <target>... | --take-all] [--drop N:HASH]... --py ${user_config.python}`.
   It prints the block lines that change (`block-line + …`, `block-line - …`), a `drop-line N:HASH <text>` for
   each line it will remove, and a `kept-line N: <text> (<reason>)` for each one it keeps; tell the user which
   chosen lines stay and why. A line is kept when it is a heading, fence, table or blank line, a line inside the
   block, a line that continues an item above it, or an item with lines of its own below it (a wrapped line,
   nested items, an indented fence or table, a paragraph after a blank line): removing it would move those lines
   under the item above. A line that changed since the listing is refused, not removed. The script backs up
   CLAUDE.md before it writes.

## Step 5: apply or decline

Show the exact command, then ask once whether to apply it now. Say that yes also lets the SessionStart hook
apply later plugin versions by itself (conflict-free files only, and the block rebuilt from the stored
choice; it never removes a line outside the block), and that `/devenv:setup decline` withdraws that consent.

- Yes: run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --apply [--select <ids>] [--take <target>... | --take-all] [--drop N:HASH]... --py ${user_config.python}`.
- No: run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --decline --py ${user_config.python}`.
  The SessionStart line stays quiet until the next plugin version.

Show every output line unchanged and the exit code. The `backup <folder>` line names where the files that
were overwritten were copied first; restoring one is copying it back.

## Step 6: cross critic

Run this step after Step 5, whatever the answer there was. A cross critic is a second reviewer from another
tool or model. Whether a project calls it is that project's `external-critic` override point; which one runs,
with which model and effort, is the user's choice, kept in `## cross-critic` of `~/.claude/devenv.local.md`.

1. Run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py detect --py ${user_config.python}`. It prints
   `codex=found` or `codex=missing` from a PATH lookup; Codex itself is not run.
2. Run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py get --py ${user_config.python}`. A `provider=…`
   line is the stored choice: show it and ask whether to keep it (recommended) or change it. On
   `unset: ask the user` or `invalid: <reason>; ask the user` (exit 3), say the reason and go to 3.
3. Ask the question below. With `codex=missing`, leave option 1 out and say that the Codex CLI was not found.

```text
Cross critic: a second reviewer from another tool or model that reviews plans next to the critic lane.
Which one should run when a project turns it on?
1. Codex, only when `codex=found`: the Codex model and reasoning effort, and the Claude model and effort to use instead when its quota check exits 2 (or none).
2. A Claude model: the model alias and the effort (low, medium, high, xhigh or max).
3. None: no cross critic.
The engine picks no model and no effort; the user names them.
```

4. Save the answer and show the line it prints:
   `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py set --provider <codex|claude|none> [--model <name> --effort <effort>] [--fallback-model <name|none> [--fallback-effort <effort>]] --py ${user_config.python}`.
   `--model` and `--effort` go with `codex` and `claude`; `--fallback-model` (and `--fallback-effort` unless it
   is `none`) go with `codex` only. Exit 2 names the value that was refused: ask again for that value alone.
   Never pick for the user: a model or effort the user did not name is asked for, never filled in.

## After setup

Tell the user two things: other sessions must start a new session to read the changed rules files and agent
definitions, and `/devenv:doctor` checks the result (the `baseline-drift` and `worker-rules` lines).

## What the script guarantees

- Nothing is written without `--apply`. Files the user changed, and files that existed before without a
  record, are never overwritten unless named with `--take` or taken with `--take-all`.
- The block holds only the chosen items. The choice is stored and reused on later updates: an item that left
  the bundle is dropped with one line, and an item the bundle added is never chosen automatically. With no
  item chosen and no block written before, CLAUDE.md is never opened.
- CLAUDE.md is written only when it holds no block marker or exactly one START line before one END line,
  both outside code fences. The BOM and the line endings stay as they were.
- A symbolic link at a target or at CLAUDE.md is refused. A failed backup writes nothing; a failed write
  restores what that run changed.
