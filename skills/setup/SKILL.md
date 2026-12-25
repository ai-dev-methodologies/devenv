---
name: setup
description: Set up the devenv baseline in ~/.claude - ask five choices (delegation, main session, CLAUDE.md block, cross critic, second-judgment lane), show the dry-run, ask about conflicts only when there are any, apply after consent. User-invoked only (/devenv:setup).
argument-hint: "[decline]"
disable-model-invocation: true
allowed-tools: Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py *), Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py *)
---

# Setup

The baseline is a set of files the plugin keeps current in `~/.claude`, plus block items the user may choose
for a marked block in `~/.claude/CLAUDE.md`. What the engine itself relies on is installed without a question;
only claims about how the user works are asked. This skill asks those choices, shows what would change, asks
about conflicts and overlapping lines only when there are any, and writes only after the user says yes. That
first yes is the consent: afterwards the SessionStart hook applies conflict-free changes of a new plugin
version by itself, within the stored choices, and names what changed in one line.

| Kind | What | Asked |
|---|---|---|
| Always installed | the `/lean` link command, `rules/context-stop-handoff.md`, the fixed entry script `scripts/devenv_engine.py`, and `devenv.local.md` (placed once, only when missing) | never |
| Asked | 1. the delegation group, 2. the main-session group, 3. the CLAUDE.md block sections, 4. the cross critic, 5. the second-judgment lane | Step 1 |
| Asked when there is one | an existing file of the same name, a line outside the block that says the same as a chosen item | Steps 3 and 4 |
| Defaults, not asked | the context stop levels, lean keywords and limits, `## paths`, `## priority`, `## worker-rules` | the note under "After setup" |

Steps 1 to 5 review and apply the baseline; Step 6 saves the cross critic answer. Step 6 runs even when
Steps 2 to 5 end early. Never pick for the user: every choice below is the user's, the recommendation only
comes first.

With the argument `decline`, run only
`devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --decline --py ${user_config.python}`, pass its line
on, and stop. Any other argument: say that `decline` is the only one and run nothing.

## Step 1: the five choices

Run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --items --py ${user_config.python}`. It prints
`group <name> <x|-> files=<targets> items=<ids>` lines (`x` is in the stored choice), then `section <title>`
lines with `item <id> <mark> <text>` under each: mark `x` is in the stored choice, `new` was added to the
bundle since that choice, `-` is not chosen. A stored choice is the default for each question below. Ask the
five questions, each with its recommendation first and the reason in one line:

```text
1. Delegation: install the ten tier agent definitions, rules/subagent-model-routing.md and rules/main-session-scope.md, with the three CLAUDE.md block items that depend on them (delegation structure, the cap on concurrent agents, messages sent to a running subagent)? It also turns on the Agent gate: in every session, a subagent call without a model and an effort is refused, and so is one whose values differ from what the type's definition pins.
   Recommended: yes. The main session then plans and checks while tier subagents with a pinned model and effort do the work; without it, the main session works directly and the three items stay out of the block.
2. Main session: install rules/parallel-first-main-role.md (with its work order) and rules/user-input-visibility.md?
   Recommended: yes. Questions get a report before action, independent work runs in parallel, and items that wait for your answer stay visible until you answer.
3. CLAUDE.md block: which sections go into the block? You can still add or drop single items by id.
   Recommended: Operating rules, Git hygiene, Coding guidelines. They hold the habits that hold in every repository; the Lessons sections are one team's experience and worth a read first.
4. Cross critic: which second reviewer runs when a project turns it on?
   Recommended: the one you already use; with none, choose None. For Codex: the model and effort of the `recommend:` line (effort `medium`, or `high`); a Claude model, including the one used instead: the model and effort of that line.
5. Second-judgment lane: which lane runs the second judgment of a unit in a project that asks for one?
   Recommended: `judge-xhigh`, the engine default lane. The other two lanes, `judge-med` and `judge-unit-max`, run on a model that spends many more tokens.
```

- Question 1 and 2 are answered per group, never per file. The delegation items of the block follow
  question 1: they are in the block exactly while the delegation group is chosen. Note the answer as
  `--groups <names>` (comma-separated, from `delegation` and `main-session`), or `--groups none`.
- Question 3: show the sections with their items and the stored choice. Note the answer as
  `--sections "<title>,<title>"` (a title, or the title before ` (`), and any single items as
  `--select <ids>`; both add up. `--select-none` empties the block (with the delegation group, its items
  stay). Every apply replaces the whole block between `<!-- DEVENV:START … -->` and `<!-- DEVENV:END -->`:
  lines the user edited by hand inside it are overwritten (the backup keeps them, and the dry-run says so with
  a `block-note` line). Say this before the user chooses. A stored choice rebuilds a block the user deleted by
  hand, so the way to remove the block for good is `--select-none` without the delegation group.
- Question 4: run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py detect --py ${user_config.python}`,
  `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py get --py ${user_config.python}` and
  `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py recommend --py ${user_config.python}` first. The
  `recommend: …` line holds the engine's recommended model and effort for each lane: show it with the options
  and never name a model it does not hold. A `provider=…`
  line is the stored choice: show it and ask whether to keep it (recommended) or change it. On
  `unset: ask the user` or `invalid: <reason>; ask the user` (exit 3), say the reason and ask the question below.
  With `codex=missing`, leave option 1 out and say that the Codex CLI was not found. When the answer is Codex,
  add `codex` to `--groups`: that group is the quota check script `scripts/codex_quota.py`, placed only then.

```text
Cross critic: a second reviewer from another tool or model that reviews plans next to the critic lane.
Which one should run when a project turns it on?
1. Codex, only when `codex=found`: the Codex model and reasoning effort, and the Claude model and effort to use instead when its quota check exits 2 (or none).
2. A Claude model: the model alias and the effort (low, medium, high, xhigh or max).
3. None: no cross critic.
The engine picks no model and no effort; the user names them.
```

Show the `recommend:` line with the options and let the user choose. A model or effort the user did not name is asked for, never filled in. The answer is saved in Step 6.

- Question 5: ask it after question 4, with the three lanes and the one-line reason above. The answer
  `judge-xhigh` writes nothing: it is what runs when the project names no lane. If that project's file already
  has a `## second-judgment` section, the user has to remove or edit that section by hand to get back to it.
  For another answer, setup writes no file: show the two lines the user puts into that project's
  `<toplevel>/.claude/devenv.local.md` without indentation (the session never edits that section itself), with
  the chosen type in place of `<type>`:

  ```text
  ## second-judgment
  lane: <type>
  ```

## Step 2: dry-run

Run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --groups <names> [--sections "<titles>"] [--select <ids>] --py ${user_config.python}`
with the answers of Step 1, and show every output line unchanged, then the exit code.

- Exit 1: the line on stderr says why nothing can be written (CLAUDE.md block markers, a symbolic link, the
  bundle, a group or section name). Pass it on, skip Steps 3 to 5 and go to Step 6; the user fixes it, then
  runs `/devenv:setup` again for the baseline.
- The summary line reads `baseline dry-run version=… new=N update=N same=N conflict-modified=N
  conflict-unrecorded=N skipped=N user-removed=N kept-user-file=N unchosen=N block=<state> remove-lines=N
  writes=N`, followed by one line per file, the `groups` and `selection` lines, `new-groups`, `gone-item` or
  `new-items` lines when the bundle changed since the last choice, and `WARNING:` lines for `## baseline-skip`
  entries it could not read (pass them on).
- An `unchosen <target> (group <name> not chosen; placed earlier, left as it is)` line is a file of a group
  the user left out that an earlier run placed. It is never removed: say that the user can delete it by hand.
- Exit 2 is a usage error in the command line: fix the arguments, do not retry the same line.

## Step 3: files that already exist

Ask this only when the dry-run shows a `conflict-modified` or `conflict-unrecorded` line; otherwise say there
are none and go on. The bundle is the reference version of its rules files, agent definitions and link
commands. Gather every `conflict-modified <target>` and `conflict-unrecorded <target>` line into one list (not the
`copy …` lines: setup never overwrites a copy in a moved configuration folder, see Step 5), show it, and ask once
for all of them:

1. All to the bundle version (recommended): every listed file is overwritten after a backup. Note `--take-all`
   for Step 5.
2. Choose per file: ask about each listed file; note `--take <target>` for each one the user takes.
3. Keep mine: the files stay as they are. A kept file that differs from the install record (`conflict-modified`)
   blocks the end of each main session turn until /devenv:setup puts the bundle version back or the user lists it.
   Only the user lists a file: they open `~/.claude/devenv.local.md` themselves and write the line. A session may not
   change this section (the PreToolUse guard refuses the call), so do not try; show the user these lines as they are
   here, without indentation (an indented heading is not read), one `- file:` line per kept file:

```markdown
## baseline-skip
- file: <target>
```

   Setup then leaves a listed file alone and no longer reports it as a conflict (it shows as one `skipped` line), and
   that block stops. An edit made while a session is open blocks the end of that turn once. A listed file that the
   install record holds still blocks the end of that turn once when it changes during a session.

For each `user-removed <target>` line (a file the user deleted after it was placed), say that it stays
removed, and ask whether to place it again; yes adds `--take <target>`.

A `kept-user-file <target>` line is the user's own settings file (`devenv.local.md`): it was placed only
because it was missing and is left as it is. Nothing to ask.

## Step 4: bring CLAUDE.md up to date

The block replaces the older lines it stands for; this step finds them so the file does not say the same thing
twice. Lines outside the block are never changed unless the user picks them here.

1. Run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --outside-lines --py ${user_config.python}`. It
   prints every sentence line of `~/.claude/CLAUDE.md` outside the block and outside code fences as
   `N:HASH<TAB>text`. It does not judge meaning.
2. Compare each chosen item with those lines. A line that says the same thing as an item is a candidate. With
   no candidate, say so and go to Step 5. Otherwise show the candidates as one table,
   `line number · line · item id`. The meaning check is yours to propose and the user's to decide.
3. Ask once: Remove all (the listed lines), Choose lines (ask about each), or Keep them; never remove a line the
   user did not choose.
4. Run the dry-run again with the choices and every `--take` and `--drop N:HASH` option, using the `N:HASH` the
   listing printed:
   `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --groups <names> [--sections "<titles>"] [--select <ids>] [--take <target>... | --take-all] [--drop N:HASH]... --py ${user_config.python}`.
   It prints the block lines that change (`block-line + …`, `block-line - …`), a `drop-line N:HASH <text>` for
   each line it will remove, and a `kept-line N: <text> (<reason>)` for each one it keeps; tell the user which
   chosen lines stay and why. A line is kept when it is a heading, fence, table or blank line, a line inside the
   block, a line that continues an item above it, or an item with lines of its own below it (a wrapped line,
   nested items, an indented fence or table, a paragraph after a blank line): removing it would move those lines
   under the item above. A line that changed since the listing is refused, not removed. The script backs up
   CLAUDE.md before it writes.

## Step 5: apply or decline

Show the exact command, then ask once whether to apply it now. Say that yes also lets the SessionStart hook
apply later plugin versions by itself (conflict-free files of the chosen groups only, and the block rebuilt
from the stored choice; a group or item added later is never chosen for the user, and it never removes a line
outside the block), and that `/devenv:setup decline` withdraws that consent.

- Yes: run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --apply --groups <names> [--sections "<titles>"] [--select <ids>] [--take <target>... | --take-all] [--drop N:HASH]... --py ${user_config.python}`.
- No: run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/baseline_sync.py --decline --py ${user_config.python}`.
  The SessionStart line stays quiet until the next plugin version.

Show every output line unchanged and the exit code. The `backup <folder>` line names where the files that
were overwritten were copied first; restoring one is copying it back.

Where the user moved Claude Code's configuration folder with `CLAUDE_CONFIG_DIR` (an absolute folder that exists,
is no link and is not `~/.claude`), the apply also places copies of the `agents/`, `rules/` and `commands/` files of
the chosen groups and of the CLAUDE.md block in that folder, so that Claude Code there lists the tier agent types and
reads the rules; a `copies` line and `copy <kind> <target>` lines show them. The copies are a separate step after
`~/.claude` is placed: a copy problem never stops or rolls back the `~/.claude` files, the version or the exit code.
Each copy is tried on its own; one the user changed or that was there without a record, a link, one that cannot be
read or is no regular file, a CLAUDE.md there with broken markers or an edited block, and a failed write are left as
they are. A `copy-note:` line says (1) why no copy was placed (an empty, relative, missing or linked value, or
`~/.claude` itself), (2) that the copies were refreshed at the recorded folder because the value could not place
them, or that a recorded folder that is gone was retired, or (3) which copy or CLAUDE.md was left as it is and why.
`--take` and `--take-all` reach `~/.claude` only; to make a kept copy follow the bundle, the user copies the
`~/.claude` file over it. The engine, its scripts, the state and the Agent gate stay in `~/.claude`: the gate reads
only the definitions under `~/.claude/agents/`. The dry-run does not read the variable, and the SessionStart update
and the doctor use the folder setup recorded. Say that a setup run before this was added places no copy until it
is run once more.

## Step 6: save the cross critic

Run this step after Step 5, whatever the answer there was, unless the user kept the stored choice in Step 1.
A cross critic is a second reviewer from another tool or model. Whether a project calls it is that project's
`external-critic` override point; which one runs, with which model and effort, is the user's choice, kept in
`## cross-critic` of `~/.claude/devenv.local.md`.

Save the answer of question 4 and show the line it prints:
`devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py set --provider <codex|claude|none> [--model <name> --effort <effort>] [--fallback-model <name|none> [--fallback-effort <effort>]] --py ${user_config.python}`.
`--model` and `--effort` go with `codex` and `claude`; `--fallback-model` (and `--fallback-effort` unless it is
`none`) go with `codex` only. Exit 2 names the value that was refused: ask again for that value alone.

## After setup

Tell the user three things:

1. Other sessions must start a new session to read the changed rules files and agent definitions.
2. `/devenv:doctor` checks the result (the `baseline-drift` and `worker-rules` lines).
3. The defaults that were not asked: to change them, edit these sections of `~/.claude/devenv.local.md`:
   `## context-guard` (the stop levels), `## lean-limits` and `## lean-full-keywords` (lean mode), `## paths`,
   `## priority`, `## worker-rules`, `## lane-ledger` (the lane check's values) and `## project-off` (a repository
   where the Agent gate or the lane check stays off). A group or a section left out today can be chosen later with
   `/devenv:setup`.

## What the script guarantees

- Nothing is written without `--apply`. Files the user changed, and files that existed before without a
  record, are never overwritten unless named with `--take` or taken with `--take-all`.
- A file of a group the user did not choose is never written; one placed earlier is never removed.
- The block holds only the chosen items and the items of the chosen groups. The choices are stored and reused
  on later updates: an item that left the bundle is dropped with one line, and an item or a group the bundle
  added is never chosen automatically. With no item chosen, no group item and no block written before,
  CLAUDE.md is never opened.
- CLAUDE.md is written only when it holds no block marker or exactly one START line before one END line,
  both outside code fences. The BOM and the line endings stay as they were.
- A symbolic link at a target or at CLAUDE.md is refused. A failed backup writes nothing; a failed write
  restores what that run changed.
