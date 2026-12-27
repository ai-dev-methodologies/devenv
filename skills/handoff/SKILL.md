---
name: handoff
description: Write a session handoff file to the project's handoff folder (.devenv-handoff/ of a git repository, which git must ignore; ~/.claude/handoffs/ outside git) without stopping any running work, so a future session can resume with full context. Read back with /resume-handoff.
allowed-tools: Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/handoff_state.py *), Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/check_handoff.py *), Bash(env -u CLAUDE_CODE_SESSION_ID devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/check_handoff.py *), Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/run_report.py *), Read(/${CLAUDE_PLUGIN_ROOT}/skills/handoff/steps/*), Read(~/.claude/devenv.local.md), Read(~/.claude/handoffs/**)
---

# Handoff Command

Capture what happened in this session and write it to a dated file that `/resume-handoff` can load.

`/handoff` and `/resume-handoff` are one pair. They do not call or depend on any other session
command.

## Ground rules

- `/handoff` writes one handoff file plus lines appended to one history file (Step 5), and nothing
  else, apart from durable copies of live results that would otherwise sit under `~/.claude/jobs/`
  (Step 2) and the design file of Step 1 (a location the project decides, outside its
  `forbidden-writes`). The history file is appended to, never written over: the command never rewrites,
  deletes, or edits existing lines in it. A lane that writes the handoff file for the session may make the
  same writes; only a design file outside `~/.claude/handoffs/` makes its dispatch and return count as work
  (Step 6; the project's handoff folder of Step 0 counts as that folder too). The lines such a lane still has to add are written by the session with an Edit or handed to a
  new lane; sending the same lane again makes another send and return.
- It never stops subagents, background jobs, monitors, or scheduled tasks, and never tells them
  to stop.
- It never runs `/compact`, opens or suggests a new session, or ends the session.
- It never asks a confirmation question. After writing, it reports the path, the live work, and
  whether the user can switch sessions now (`Resume: ready` or `not ready — <reason>`); the
  current task continues in the same turn.
- A step file named below is in `steps/` under the Base directory for this skill; read it when its step says so, each range once per step. If the read hook refuses it, do not retry: go on with this file and name each unread file in the last reply.

## Process

### Step 0: Load state and rules

Run exactly one shell command:

```
devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/handoff_state.py <cwd> --py ${user_config.python}
```

Then Read, before anything else, the rules files it names (`user rules file:`, then `rules file:`; skip `none`) and `steps/collect.md`, which explains the output and covers Steps 1 and 2.

When the repository has more than one worktree the block also has a `worktrees:` clause (per worktree: branch, HEAD, staged / unstaged / untracked counts, write-tree id; a worktree not read in time shows its cached value with `(stale <time>)` or `(not read)`), and a `recent returns:` clause lists this session's saved returns by name, size and time; copy what they show into Session State as the handoff format asks, and never collect these by hand.

When the `handoff folder:` line says `refused`, write nothing in any later step, results included:
show the reason to the user and stop.

### Step 1: Gather what only this session knows

Gather it as `steps/collect.md` lists it. Copy `Goal (carried)` verbatim, never re-summarize it. Record running work only; do not stop or restart anything.

### Step 2: Fill Session State from the Step 0 output

Map the Step 0 lines onto the fields with the table in `steps/collect.md`; no further shell command, and `Session State` comes from that output and nothing else. The three Live fields are always written, `none` or a list; read `steps/live.md` first when a subagent, runner or scheduled wait is running or was started in this session. Never invent a value.

### Step 3: Locate the folder

Write only into the folder on the `handoff folder:` line; never into `~/.claude/session-data/`, another plugin's folder or a `forbidden-writes` path (`steps/write.md`).

### Step 4: Choose the filename

Write to `<handoff file folder>/YYYY-MM-DD-<short-id>-session.tmp` with today's date; short-id rules: `steps/write.md`. A wrong name means `/resume-handoff` will not find the file.

Every session gets its own handoff file. Never append to a previous handoff file. Running `/handoff` again in the same session rewrites that session's file as a whole. The history file is the one exception: it only grows by appended lines.

### Step 5: Write the file

Read `steps/write.md` and `steps/format.md` now; `steps/gates.md` when a user message arrived after `/handoff` started or `## Exact Next Step` has a 🔴 step; `steps/fix.md` when the file exceeds the size cap (the project `values` cap, else 24 KiB) or `--carry` exits 2 (then as its `read step:` line says).

Write the English markers shown in this step;
legacy Korean markers remain accepted (listed in CHANGELOG `2026.11.10-5`).

Never trim these: `Goal (carried)`, `Live` items, `What Did NOT Work`, `Discarded Hypotheses`,
`Exact Next Step`, and the what, why and how of an open item.

One command stores each forgotten item as one line; never Write the history file or append to it by hand:

```
devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/handoff_state.py <cwd> --append-history <<'EOF' --py ${user_config.python}
<YYYY-MM-DD> · <key> · <what ended> · <result or evidence path>
EOF
```

After the file is written, run once. Exit 2 means it wrote nothing: do not go on to Step 6, read `steps/fix.md` as its `read step:` line says.

```
devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/handoff_state.py <cwd> --carry <file> --py ${user_config.python}
```

The order is: write the file, run `--carry`, run the checker (Step 6). Add lines to `## After Handoff` and `## Work After Handoff` with an Edit or `>>`, never with a Write: a Write of the whole file moves the baseline. If a message holds a secret the checker does not mask, never write the value: report `not ready — unmaskable secret in a message` and tell the user.

`## Before Handoff` goes right before `## Work After Handoff` or `## After Handoff` (last when neither), one line per message the checker lists, copied as it shows: `- 「<the user's own sentence>」 → reflected: <section title>` or `- 「<the user's own sentence>」 → unrelated`. A message that gave an instruction or a decision is never `unrelated`: record
it in Decisions Made, Goal (carried), or Exact Next Step, and name that section.

### Step 6: Check, report and continue

Run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/check_handoff.py <file> --git yes|no --py ${user_config.python}` (`no` only when Step 0
printed `toplevel: not a git repository`). Exit 1 lists what to fix, secrets first. When the only `[FAIL]` line names "Before Handoff", add its lines in the Step 5 form; read `steps/gates.md` when one names "After Handoff", "Work After Handoff" or "Reviews", and `steps/fix.md` as well for any other `[FAIL]` or a `WARNING:` line, in both only the ranges the `read step:` lines name (`(whole file)`: all of it; no such line: do not open it). If a `[FAIL]` comes back, read that file whole; a repeated size or long-line `WARNING:` is no reason to. Fix them and run it again; do not report until it exits 0 (the one exception: an unmaskable secret in a user message, Step 5). From another session on an older file, drop the session variable so the writing-side checks are skipped: `env -u CLAUDE_CODE_SESSION_ID devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/check_handoff.py <file> --git yes|no --py ${user_config.python}`.

Both scripts log each run to `~/.claude/handoffs/.state/runs.jsonl`. Run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/run_report.py --py ${user_config.python}` only when the user asks what happened: it summarizes that file.

Report three lines, without printing the file or asking anything:

```
Handoff saved to [resolved path]
Live work: [n] subagent(s), [m] runner(s), [k] scheduled, not yet finished
Resume: ready — run `/clear`, then `/resume-handoff <short-id>`
```

The third line is the user's cue to switch sessions. Write `ready` only when all of these hold;
otherwise write `not ready — <which condition failed>`, fix it, and run `/handoff` again (never to
clear an after-handoff failure: append the lines instead; the same holds for `after-handoff-work`):
the checker exited 0; every live item names where its result lands or when it fires; nothing decided or designed here is missing from the file or a durable file it points at; every line the checker lists for `## Before Handoff`, `## Reviews`, `## Work After Handoff` and `## After Handoff` is written; no write to the handoff file is pending (`steps/gates.md`); the read hook refused no step file (if it did, write `not ready — step file not read: <names>`).

`/handoff` never runs `/clear` itself. The user decides when to switch.

The final reply restates the file only and never states a plan, a decision or a next step that differs from it; a plan the file lacks goes into its body (Edit) first. Then continue the task in progress: a user message after the report gets one line in `## After Handoff`, a return, dispatch or write one in `## Work After Handoff` (Edit, append only; `steps/gates.md`), and the checker runs again.

## Safety rules

- Record environment variable names only, never their values.
- Do not paste diffs into the file. Reference `path:L10-L45` and say what changed and why.
- If an error message or command contains a credential, redact it with `REDACTED` (no brackets) and
  say that it was redacted. The Step 6 checker scans the file for provider-specific secret formats
  mechanically and fails on a match.
- The file lives in the home directory, never inside the repository.
