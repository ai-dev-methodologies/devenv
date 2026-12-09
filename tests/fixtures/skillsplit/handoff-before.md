---
name: handoff
description: Write a session handoff file to the project's handoff folder (.devenv-handoff/ of a git repository, which git must ignore; ~/.claude/handoffs/ outside git) without stopping any running work, so a future session can resume with full context. Read back with /resume-handoff.
allowed-tools: Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/handoff_state.py *), Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/check_handoff.py *), Bash(env -u CLAUDE_CODE_SESSION_ID devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/check_handoff.py *), Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/run_report.py *)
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

## When to Use

- End of a work session before closing Claude Code
- Before hitting context limits, or when a context-usage check blocks the end of a response. Write
  the file and keep working; a new session or `/compact` happens only when the user asks for it
- After solving a problem whose reasoning would be expensive to rediscover
- Any time context must survive into a future session

## Process

### Step 0: Load state and rules

Run exactly one shell command:

```
devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/handoff_state.py <cwd> --py ${user_config.python}
```

It prints toplevel, the `project key:` (the main worktree's top level for a linked worktree, the
top level for a git repository, the cwd outside git), whether the cwd is a linked worktree, the two
rules file paths, branch, upstream ahead/behind, a one-line git status summary, the
lockfile-changed flag, a `diffstat:` line, a `head:` line (the short commit id, or `none`), a
`previous handoff:` line (the most recent handoff of the same project key, or `none`; a candidate
for the `**Continues:**` header), a `history file:` line (the path of this project's history file
followed by `(exists)` or `(new)`, printed even when the file does not exist yet), a `handoff folder:` line (the handoff folder and its state: `ok`, `home` outside git, or `refused: <reason>`) and, when it is not refused, a `handoff file folder:` line, and optionally a
`context-budget:` line. The status block never lists file names: the full list goes to the file
named on the `status file:` line.

When `CLAUDE_CODE_SESSION_ID` is set to a UUID, it also prints two lines after the state block, git
or not: `session id: <uuid>` and `transcript: <absolute path | none (not found)>`. The `session id:`
value goes into the `**Session:**` header (Step 5). The `transcript:` path is this session's
transcript file; Step 2 derives the subagent result paths from it. Without the variable neither line
is printed, and the header reads `**Session:** none`.

The script also prints one `lean-mode:` line from the lean skill's state file `~/.claude/state/lean-mode.json`
(`on (default)` when the file is missing or holds no entry for this project, `on (since <UTC time>)`, `on` (when
`since` is not a strict UTC time), `off (by the user, since <UTC time>)` after `/devenv:lean-off`, or `unknown`)
before the `context-budget:` line; the resumed session reads the same file again, so the file does not record it.

Read the rules files it names, in this order, with the `Read` tool before anything else:

1. `user rules file: <path|none>`: `~/.claude/devenv.local.md`, falling back to
   `~/.claude/handoff-rules.local.md`, the user's own operating rules. It has no section restriction.
2. `rules file: <path|none>`: `<toplevel>/.claude/devenv.local.md` (then the main worktree's),
   falling back to `.claude/handoff-rules.local.md` in the same order, the project's rules.

When both names exist in one layer the script uses `devenv.local.md` and prints
`WARNING: both .claude/devenv.local.md and .claude/handoff-rules.local.md exist; using devenv.local.md`
(`~/.claude/` paths for the user layer). The project file is local: put the line
`.claude/devenv.local.md` in `.gitignore` (`/devenv:doctor init-project` creates the file and shows
the line). In `devenv.local.md`, sections that belong to other devenv parts (the cycle override ids,
`lean-limits`) print no warning; this command does not apply them.

**Rules apply in the order core, then user, then project.** A later layer wins wherever it
differs from an earlier one; everything it does not change still follows this file. The project
layer may change only the four override points below, each as a `## <id>` section. For any other
`## ` section the script prints `WARNING: rules file section outside override points: <title>`;
that section is not applied.

| Override point | What the project layer decides |
|---|---|
| `runner-completion` | How a running runner's completion is judged (read by `/resume-handoff`) |
| `state-files` | Extra state or design files to read |
| `forbidden-writes` | Paths this command must never write |
| `values` | Item-unit name, session file size cap, short-id format |

`/resume-handoff` runs the same script with `--resume`. Whatever this step prints is what the next
session will compare against, so `Session State` is written from this output and nothing else.

When the `handoff folder:` line says `refused`, write nothing in any later step, results included:
show the reason to the user and stop.

### Step 1: Gather what only this session knows

Before writing, collect:

- Files modified this session (recall from the conversation; the `status:` and `diffstat:` lines
  from Step 0 give the totals; when the names are needed, Read the file named on `status file:`)
- What was attempted, what failed, and the exact reason each failure happened
- Approaches that were consciously rejected, and why they were rejected
- Claims the user made about the system that are not visible in the code
- The goal chain. When this session started with `/resume-handoff`, take `Goal (carried)` from
  that handoff's section and copy it verbatim; Read that file again if it is no longer in context.
  Do not re-summarize it. Change `Goal` or `Done-when` only when the user said to change them, and
  keep the user's quote. Carry only the constraints that open work still depends on into `Constraints`, each with the name of the decision or document that is its basis on the same line; the rest of the previous `Constraints` and `Changes` is stored in the history file by the command in Step 5 and is not copied here.
  When the session did not start from a handoff,
  the user's own words in this session become `Goal` (quote them), `Done-when`, and `Constraints`
- Whether the requirement changed during the session, and in what order
- The unresolved `Live` items of the previous handoff (the file `**Continues:**` will name; Read it
  again if needed). Each one is copied into this handoff or closed into the history file (key = its
  id), so it never drops out of the chain silently
- Work still running in the background: call `ListAgents` to see which subagents are running now
  (skip the call when the tool is not available), then collect each subagent, runner, and scheduled
  wait (monitor, cron, wakeup): its id, what it is doing, when it was spawned and when it should
  return (`started`, `expected-by`), and where its result will land (transcript, output file, or
  log path). Record only; do not stop or restart anything
- For every open work item and every decision, three lines: **what** (the end state), **why**
  (the user's own words, quoted), **how** (the mechanism and files). A title or action list alone
  is incomplete; the next session will shrink it into a smaller task than the one decided. In the
  `Why` cell of Decisions Made and the why line of an open item, quote the user's words as they were
  said; a reason that is the agent's own judgment starts with `agent:`
- A design the user settled in conversation that is not yet in a durable project file (plan or
  design note): write it to that file first, then point the handoff at the path. Designs that live
  only in the conversation are what a handoff loses

**Which items go in the file (every section, not only live work):** write an item when the next session needs it to carry on the work now in progress or to understand a decision that work depends on. An item that has finished and that no open work leans on is not written, not even as a pointer line; it stays in the history file. Never write an item only because the previous handoff had it.

An item that fails that test is forgotten with a record: take it out of the handoff body and append one line to the history file (Step 5). `What Did NOT Work`, `Discarded Hypotheses`, `Constraints` and `Changes` are not moved to the history file by hand: after the file is written, one command stores the items of the previous handoff there, and none of them is written back into this file (end of Step 5).

Read a file before asserting its state when the session has been compacted three or more times
(for the Uncommitted field, that file is the one named on `status file:`). Degraded memory is the
main source of wrong handoffs.

### Step 2: Fill Session State from the Step 0 output

No further shell command. Map the Step 0 lines onto the fields:

| Step 0 line | Session State field |
|---|---|
| `toplevel: not a git repository` | keep Session State; write `n/a` in **Branch**, **Uncommitted changes**, **Unpushed commits**, **Lockfile changed**, and **HEAD** |
| `branch:` | **Branch** |
| `upstream: … ahead N behind M` / `upstream: none` | **Unpushed commits** (`N` · "none" · "no upstream configured") |
| `status:` + `status file:` + `diffstat:` | **Uncommitted changes**: names of the files this session changed, then the count of the rest (`status:` gives the total; the full list is in `status file:`) |
| `lockfile changed:` | **Lockfile changed** |
| `head:` | **HEAD** (`none` when it prints `none`) |

Live work comes from the conversation, not from the script, and the three Live fields are always
written, inside a git repository or not. Write `Live subagents`, `Live
runners`, and `Live scheduled` (monitor, cron, and wakeup waits that have no result path) as three
separate fields, each `none` or a list of items. Subagent and runner items have six keys; a
scheduled item has the same keys with `fires-at` in place of `result`:

| Key | Value |
|---|---|
| `name` | Subagent and runner: `<name> (<id>)`, the id in parentheses being the agent id, task id, shell id, or PID (required; the checker looks for it, and the next session finds the subagent transcript `agent-<id>.jsonl` by it). Scheduled: the name of the wait |
| `does` | What it is doing |
| `decision` | The decision it serves: a `What` value from the Decisions table, or a design file path |
| `result` | Absolute path where the result lands (subagent: its transcript `subagents/agent-<id>.jsonl` inside the folder named by the `transcript:` path without `.jsonl`, or the file it writes its result to; runner: log file) |
| `fires-at` | Scheduled only: the time or trigger at which it fires |
| `done-when` | The one observation that means it has returned (a log's last line, a marker file, a transcript stop reason) |
| `after-return` | What to do once it has returned |
| `started`, `expected-by` | Optional: spawn time and expected return time. Not checked |

`result` must be an absolute path (`/…`, `~/…`, or a Windows `C:\…`, `C:/…`, `/c/…`, `/mnt/c/…`
path), never a sentence. A `result` under `.claude/jobs/` fails the checker, because that location
is cleaned up automatically. A `result` under `/tmp/claude-` or `/private/tmp/claude-` (background
task output) fails the same way. For a finished item whose result sits there, copy the result to a
durable location (for example `<handoff folder>/results/<short-id>-<name>.md`, written with Write while the `handoff folder:` line says `ok` or `home`)
and put the copy's path in `result`. For an item still running whose output will land there, put
the jobs path in `done-when` (where to watch), put the durable destination in `result`, and make
the first step of `after-return` "copy the jobs result to `result`". The next session judges live
work from those paths alone.

A subagent transcript path is built from the `transcript:` line of Step 0: the folder is that path
without `.jsonl`, and the file is `subagents/agent-<id>.jsonl` inside it. Never guess the folder. When
the line reads `none (not found)` or is absent, have the subagent write its result to an absolute
path, and record that path as `result`.

Never invent a value. Do not collect listening ports, Docker state, migration status, or CI
results; they cost network and database calls, and several of the usual commands are Linux-only.

### Step 3: Locate the folder

The handoff folder is the folder named on the `handoff folder:` line of Step 0 (`<project>/.devenv-handoff/` in a
git repository, fixed, and git must ignore it; `~/.claude/handoffs/` outside git). Write creates the parent folder when the file is
written, so no separate folder-creation command is needed. Never write into
`~/.claude/session-data/` or any other folder owned by a plugin, and never into a path the project
layer lists under `forbidden-writes`.

### Step 4: Choose the filename

Write to `<handoff file folder>/YYYY-MM-DD-<short-id>-session.tmp` using today's actual date, where `<handoff file folder>` is the folder on the `handoff file folder:` line of Step 0.

The short-id rules:

- Allowed: letters `a-zA-Z`, digits `0-9`, hyphens `-`, underscores `_`
- First character must be a letter, digit, or underscore
- Use 8 or more lowercase characters to avoid same-day collisions
- The project layer may replace this format through its `values` section

Valid example: `2026-09-16-a1b2c3d4-session.tmp`

Getting this wrong means `/resume-handoff` will not find the file.

### Step 5: Write the file

Use the format below. Core sections are always present; write "None" rather than deleting them,
because an honest empty section tells the next session that the question was considered. Two
sections are the exception: when the previous handoff has items in `What Did NOT Work` or
`Discarded Hypotheses`, keep that heading in this file even when this session adds nothing, and
write no sentence under it (not "None" and not a placeholder); the command fills it.

Put the `project key:` value from Step 0 in the `**Toplevel:**` header line, right after
`**Project:**`. `/resume-handoff` uses it to pick only this project's files.

Put the handoff this session started from in the `**Continues:**` header line, right after
`**Toplevel:**`: the file `/resume-handoff` loaded at the start of this session, or `none` when the
session did not start that way. The `previous handoff:` line from Step 0 is a candidate; confirm it
against how this session actually started.

Put the `session id:` value from Step 0 in the `**Session:**` header line, right after
`**Continues:**`; write `none` when Step 0 printed no `session id:` line. The checker compares it with
this session's id.

Write `## Goal (carried)` before `## What We Are Building`, with its five keys:

- `Origin`: the absolute path of the first handoff of the chain, and its date. The first handoff of
  a chain writes its own absolute path, so every later copy stays byte-identical and still correct.
- `Goal` and `Done-when`: copy the previous file's values verbatim. Do not re-summarize them. Change
  them only when the user said to change the goal or the done condition in this session; then add
  the date, the user's quote, and `<before> → <now>` to `Changes`, and keep `Origin` as it is. Also record the same event in `Requirement Changes`, and have
  each of the two sections point at the other.
- `Constraints`: what was decided not to do, and what is out of scope, as far as open work still depends on it. Write one entry per constraint, separated by `; `, each with the name of the decision or document that is its basis on the same line; do not write a history line number, and naming a basis is not a change of the words of an entry. The command in Step 5 stores the previous file's entries in the history file, and the checker fails when an earlier entry is neither here nor there. `none` means zero entries. Do not change the words of a carried entry unless the user said so in this session; then keep the user's quote and add a `Changes` entry that contains `Constraints:`, the date, and `<before> → <now>`.
- `Changes`: `none` until the user changes the goal. Write only this session's entries, each with the user's quote; the earlier ones are in the history file.

When the previous file has no `Goal (carried)` (it was written in an older format), build the
section from its `What We Are Building` and the user's own words, and set `Origin` to that file.

**Size cap.** The cap is the project `values` size cap, or 24 KiB when `values` sets none. When the
file would exceed it, shorten in this order and stop as soon as it fits:

1. Closed items that can move to the history file.
2. `What WORKED` rows that no open item leans on.
3. `Current State of Files` rows for files that are already committed.
4. Long quotes in the `Why` cells of Decisions Made, shortened.

Never trim these: `Goal (carried)`, `Live` items, `What Did NOT Work`, `Discarded Hypotheses`,
`Exact Next Step`, and the what, why and how of an open item.

**Long lines.** Keep every line at 2,000 characters or fewer by wrapping, never by cutting content.
Wrap only a `- ` list line or a paragraph line over 2,000 characters. Break it at a single space
(never where two spaces meet, never inside a run without spaces), and turn that space into a newline
followed by the line's own indentation plus two spaces. Never break inside the line's lead (the `- `
and a `**Label:**` with the first word after it), and never right before a word that would read as a
new line of its own: `-`, `*`, `+`, `1.`, `|`, `#`, `>`, a code fence, `「`, or a lower-case `key:`
word. Every line after the break keeps those two spaces. The readers join the indented lines back
with one space, so the value stays the same. Do not wrap the head (before the first `## `), a table
row, a code block, a quote line (`- 「…」`), or any line of `## Before Handoff`, `## Work After Handoff`
and `## After Handoff`.

**History file.** Append one line per forgotten item to the file named on the `history file:` line
of Step 0, in this form; the command below skips keys already in the file, so do not read the file:

```
<YYYY-MM-DD> · <key> · <what ended> · <result or evidence path>
```

Whether the `history file:` line ends in `(new)` or `(exists)`, never Write the file or append to it
by hand: one command does both. The lines go to its stdin through a quoted heredoc, so the shell
expands nothing in them. Inside a field write `,` where you would write ` · `, since the line splits
on ` · ` into exactly four fields. The command creates the file and its parent folder when they are missing, leaves the existing
lines as they are, and skips a key that is already there. A malformed line makes it write nothing
and exit 2 with the line number on stderr; fix the line and run it again. Its last stdout line is
`history: appended N · skipped M · <history file path>`.

```
devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/handoff_state.py <cwd> --append-history <<'EOF' --py ${user_config.python}
<YYYY-MM-DD> · <key> · <what ended> · <result or evidence path>
EOF
```

Then add `## Closed (pointers)` to the handoff with one line (`- <N> items closed → <history file path>
(keys: a, b, c)`, N being the items closed this time: appended plus skipped). When nothing was closed, omit the section.

**Accumulated sections.** In `What Did NOT Work` and `Discarded Hypotheses`, write only this
session's new items, each in full: one line `- **<what not to do, 80 characters or fewer>**`
followed, as in the format below, by `failed because: <reason>` (`rejected because:` for a
discarded hypothesis). A whole item, folded lines included, is 1,900 characters or fewer (its history
line, with the date, key and kind before it, must stay within 2,000). Do not copy
the items of earlier sessions, and do not write a `History:` line or a ` · L<n>` ending yourself.
After the file is written, run once:

```
devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/handoff_state.py <cwd> --carry <file> --py ${user_config.python}
```

It stores this session's new items, the items of the previous handoff in both sections and the `Constraints` and `Changes` entries of its `Goal (carried)` in the history file (a line already there is not added again), and rewrites the two sections to a `History:` line and this session's items, each ending in ` · L<n>`; the items of earlier sessions are not written back. When it stored `Constraints` or `Changes` entries it prints their history line range (`constraint L<first>-L<last>`, `change L<first>-L<last>`).
Exit 2 means it wrote nothing: do not go on to Step 6; read stderr, fix what it names and run it
again. Tell whose cause it is by the words of the stderr line after its leading `carry: `. A cause in
the previous handoff has `of the previous handoff` in it, or starts with `chain: previous handoff`
unless it ends in `is this file`, or starts with `chain: secret-like value` (that line is followed by
a `carry: nothing written` line). Every other cause is in this file
(`of this file`, `section missing for`, `is this file`, `pointer does not match: line N of this file`,
a secret-like value on a line of this file): fix it here, that is give the section its heading,
delete or merge a second heading, correct the `**Continues:**` line or the pointer, or replace the
value with REDACTED, and run the command again. You cannot fix a cause in the previous handoff: tell the user the error text, then write the previous handoff's `Constraints` and `Changes` entries and every non-blank line of its two sections into this file as they are (a secret-like value replaced by REDACTED), without a `History:` line or pointers, and go to the checker without the command.

The order is: write the file, run `--carry`, run the checker (Step 6). When the two sections are
edited again, run `--carry` again before the checker. To edit the text of a new item that ends in a
` · L<n>` the command added, first delete its pointer; leave the `History:` line and the pointers of
the other items as they are.

When open work (a Live item, Exact Next Step, What Has NOT Been Tried Yet, Blockers) still leans on
an earlier item, cite it there as `→L<n>` (the earlier item's number), write the fourth column of its
history line in full, without a pointer, into its section again, and then run `--carry`.

The four added sections (Discarded Hypotheses, User Assumptions, Requirement Changes,
Environment & Setup Notes) are conditional. Omit an added section entirely when it has no content,
since an empty one carries no signal. Discarded Hypotheses is the exception when the previous
handoff has items in it: keep its heading.

If Step 0 printed a `context-budget:` line, put it as the first line of the file as
`<!-- context-budget: … -->`. If it printed none, write no such line.

**After Handoff.** `/handoff` starts the baseline: only user messages that arrive after it count.
Whenever a user message arrives after `/handoff` started, whether typed, queued while a tool ran, or
the answer to a question dialog (for a question-dialog answer, quote the chosen answers: answers to
several questions joined by ` / `, several choices for one question by `, `), append one line to the
`## After Handoff` section at the very end of the file (create the section when it is missing):

```
- 「<user message verbatim>」 → decision: <what changed and how>
```

Write the line even when nothing changed: `→ decision: unchanged`. Copy the message as typed, whole; cut one
over 300 characters to its first 259 characters, `…`, and its last 40. Write `REDACTED` only where the checker's printed line
shows `REDACTED`. If a message holds a secret the checker does not mask, never write the value:
report `not ready — unmaskable secret in a message` and tell the user. This is the only exception
to the "exits 0" rule; never run `/handoff` again to clear it (the baseline would move past that
message). Never rewrite
the body to absorb the decision: when a decision contradicts the body, this section is later and wins.
Append only; do not touch existing lines. When `/handoff` runs again (typed by the user or re-run
through the Skill tool), first add a line for every user message since the previous run that has
none, and carry every existing line over (as is, or folded into the body with its quote); the
baseline then moves, but only when a Write or a `>` redirect rewrites the whole file (an Edit or an append leaves
it where it was).

**Before Handoff.** When `CLAUDE_CODE_SESSION_ID` is a UUID, the checker lists the user messages that
came right before the baseline `/handoff` input (the last 5, counted past earlier `/handoff` inputs) and
that input's arguments, at most 6. Add one line for each to `## Before Handoff`, right before
`## Work After Handoff` or `## After Handoff`, whichever comes first (last in the file when there is neither):

```
- 「<the user's own sentence>」 → reflected: <section title>
- 「<the user's own sentence>」 → unrelated
```

Copy the lines the checker shows. A message that opens with a quote of the assistant's output (a
`'…'` span, a `「…」` span, or lines opening with `>`) is written from the user's own sentence on
when that sentence is 40 characters or more (a shorter one keeps the quote); copying the quote along
on one line also passes. A message of several lines goes on one line. A line quotes the message
whole; one over 300 characters is its first 259 characters, `…`, and its last 40. Everything after the last
`→ ` is the disposition. `reflected: <section title>` names a `## ` section of this file exactly as it is
titled (not Before Handoff or After Handoff). `unrelated` means the message changed nothing in this file;
a few words may follow it. A message that gave an instruction or a decision is never `unrelated`: record
it in Decisions Made, Goal (carried), or Exact Next Step, and name that section. When `/handoff`
runs again, write the section again from the checker's lines for the new `/handoff` input.

**Reviews.** When the checker finds review runs in this session's transcript, `## Reviews` (right
after `## Decisions Made`) holds one row per run, in launch order:

```
- <agent id | runId> · <type> · <final verdict | running> · <adopted or rejected, one line>
```

A review run is an Agent whose `subagent_type`, after its last `:`, contains `review`, `critic`, or
`judge` or equals `architect` or `verifier`, and every Workflow run. The id is the `agentId` or
`runId` of the run's result. The checker shows each missing row as
`- <id> · <type> · <verdict> · <adopted/rejected>`: replace the last two cells. The verdict is the run's
last return, and `running` when it has not returned by the time `/handoff` runs. Never write a
transcript path in a row. An agent's transcript is `subagents/agent-<id>.jsonl` and a Workflow's is
`subagents/workflows/<runId>/`, both under the folder of the `transcript:` path without `.jsonl`.
Rows of earlier sessions are not carried over: keep their conclusions in Decisions Made or
Discarded Hypotheses.

**Next-step order.** When a numbered step of `## Exact Next Step` is a 🔴 user step (the user acts
first), end every later numbered step with `(independent)` when it can start now, or
with `(← n)` (or `(<- n)`) naming the earlier step n it waits for.

Write the English markers shown in this step;
legacy Korean markers remain accepted (listed in CHANGELOG `2026.11.10-5`).

### Step 6: Check, report and continue

Run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/check_handoff.py <file> --git yes|no --py ${user_config.python}` (`no` only when Step 0
printed `toplevel: not a git repository`). It exits 1 and lists every open item that lacks the
what/why/how lines or a design-file path, every Decisions row with an empty `What`, `Why`, or `How`
cell, and every break of the resume contract (a missing or relative `**Toplevel:**` line, Session
State without its eight fields (the seven earlier ones and `**HEAD:**`; the five git fields may be
`n/a` outside git), a live item missing one of
its six keys, a `name` without its `(<id>)`, or a `result` that is not an absolute path, a missing
or placeholder-only `Exact Next Step`), and every break of the goal chain: a `Goal (carried)`
without its five keys, a `Goal`, `Done-when`, or `Origin` that differs from the `**Continues:**`
file without a matching `Changes` entry, a `**Continues:**` that is
neither `none` nor an existing absolute path, a `Closed (pointers)` path that does not exist or
lacks a listed key (a listed key must equal the second column of a line of that file exactly), and a
Live item of the previous handoff that is neither carried nor closed
(`Live item <name> from the previous handoff is missing`). In the two accumulated sections it fails
on a `History:` line that is missing or names no existing file, an item without its pointer or with
a pointer that does not match its history line, an entry count that differs from the items, a new item that is not written in full (a bold
title of 80 characters or fewer, a `because:` reason,
1,900 characters or fewer so that its history line stays within 2,000 characters), and a `→L<n>` that names a shortened or missing item: writing that item in full from its history line and running `--carry` fixes it (for a new item that already ends in a pointer, see Accumulated sections in Step 5). An arrow followed by `L<n>`, with at most one space between, in
Session State, Exact Next Step, What Has NOT Been Tried Yet or Blockers is read as a citation even in
ordinary prose; when it is not one, write the text another way. An open item that fails ends with
`(missing: what, why, how)`, naming the lines it lacks: write it as
`- … — what: … · why: "…" · how: …` (or give a design-file path). A missing Live item is fixed by
keeping an item with that id in a Live field, or by closing it with one `Closed (pointers)` line such as
`- 1 items closed → <history file> (keys: <id>)`. It also fails on a secret value in a
provider-specific format: a token, or a private key block (from the `BEGIN … PRIVATE KEY` line to
its `END` line, or a run of three or more long base64 lines). It prints the kind and the line or
lines and never prints the value. The fix is to replace the token, or the whole key block, with
`REDACTED` (no brackets); replacing only the header line still fails. These failures are printed
before every other failure. The
`Goal (carried)` comparison does not count that `REDACTED` replacement as a change. Fix those
items and run it again; do not report until it exits 0 (the one exception: an unmaskable secret in
a user message, Step 5). The checker also prints
`WARNING: handoff file is <N> KiB (over 24 KiB)` for a large file, after the result block
(`[PASS]` or `[FAIL]` and its list); the exit code does not change. Shorten the file as Step 5
describes. Keep the never-trim list; a file that still exceeds the cap after that is left as it
is. The checker's limit is fixed at 24 KiB. The project `values` size cap is used only for the
Step 5 shortening order, and the checker never reads it. Right after that line, the checker prints
`WARNING: handoff line <n> is <N> characters (over 2000)` for each line Step 5's long-line rule
would wrap (at most 5, then `WARNING: handoff line … and N more`); the exit code does not change.
Wrap those lines as Step 5 describes and check again. A warned line that has no place to break is
left as it is; `/resume-handoff` reads it as a range of its own. The head, quote lines and the lines of
`## Before Handoff`, `## Work After Handoff` and `## After Handoff` are never warned and stay inside
their ranges (only a line over 25,000 tokens is cut into pieces, wherever it stands).
`/resume-handoff` runs the same checker on load, so a file that passes here is a file the next
session can resume with one command.

When `CLAUDE_CODE_SESSION_ID` is a UUID, the checker also reads this session's transcript, and these
failures can appear. `contract-session` fires when the `**Session:**` line is missing or is not
this session's id (message `**Session:** must be this session's id <id>`). `after-handoff` fires
when a user message after the baseline `/handoff` input is not quoted in `## After Handoff` (a message under 40
characters must open its own `- 「` line; a longer one counts when its whole quote, or for one over 300
characters its first 259 characters and its last 40, appears inside one line): it exits 1 and
prints each missing message verbatim, at most 5 lines. Fix it by appending the missing lines to
`## After Handoff` (`→ decision:` as in Step 5); do not rewrite the body.
`before-handoff` fires when a message before the baseline `/handoff` input, or an argument of it, is not in
`## Before Handoff` with a valid disposition (Step 5). `reviews` fires when a review run of this
session has no valid row in `## Reviews`: a row copied as the checker shows it still fails until the
verdict and the last cell are filled. `contract-next-step-deps` fires when a numbered step after the
first 🔴 step of `## Exact Next Step` lacks `(independent)` or `(← n)`.
`after-handoff-work` fires when work done after the baseline `/handoff` input is not recorded: a return, an
Agent, Workflow or SendMessage call, a Write or Edit, a git call that changes state, a background runner, or a
schedule. The baseline is the last `/handoff` input that a write of this handoff file follows: a call that writes
it whole (a Write, a `>` redirect or `tee` without `-a` by this session, or the same by a lane it dispatched, even
a lane that writes other files too). An Edit, an append (`>>`, `tee -a`), a write whose result is a refusal
(a hook or permission refusal, a tool error) and a Write with no result at all do not move it; a shell call that
exits non-zero counts as a write, because its redirect already happened. Without such a call, the baseline is
the input before the first call that names the
file's full path (the checker run on the file counts); without that either, the last input, and when there
were two or more (a Skill call right after a typed `/handoff` line is one input with it) the checker prints `WARNING: after-handoff work: baseline not confirmed, last /handoff input used`.
So a later `/handoff` that ended before writing the file does not move it, and `after-handoff` and
`before-handoff` take the same baseline. A dispatch and a runner count as recorded only by the name value of a Live item (`<name> (<id>)`
giving the lane's or runner's name or id), never by its other keys such as after-return or result, which are
plans. When the Live item and the call both carry an id, only the id counts, so a new lane under an old name is
counted; an Agent call without a `name` is recorded by a Live item only through its id, never through its
subagent_type. A lane's first return counts as recorded the same way, or by its id among the `Closed (pointers)`
keys; a lane whose last event before the baseline was a return is past its first return: a later notice with the
same body (`result`, else `summary`) is that return again and is not counted, while another body is a new return
and needs its line. An Agent call whose result is a refusal never launched and is not counted. A schedule (CronCreate, ScheduleWakeup) counts as recorded when a `Live scheduled` name equals
its key. Anything else, a message sent to a lane and the return after it included, needs its own line in
`## Work After Handoff`. The checker prints each missing item as `- <kind> <key> → `: copy the line there as it
is (backticks may stay) and write after `→ ` what came of it. A teammate's plain-text message (a question, an
FYI) is not a return. A Bash call is read per simple command (split on `&&`, `||`, `;`, `|` and newlines), past
shell keywords (`if`, `then`, `for`, `do` …) and the wrappers `env`, `timeout`, `nice`, `nohup` and `sudo`; a
`bash -c`, `sh -c` or `zsh -c` string is read again; a redirect is read before quotes are removed, so
`grep '>' <file>` writes nothing. Not counted (limit): `gh pr merge`, `rm`, a `>` redirect
into a work file, another tool's state command, a Skill call, TaskStop, and a failed lane's idle notice without
a result. Not read either (limit): a command behind `gtimeout`, `caffeinate`, `xargs`, `eval`, a backtick
substitution, `find -exec`, `| sh`, a here-document body a shell runs, or `uv run git`; the lines after
`$((a<<b))`, read as a here-document body; a redirect into a variable such as `"$F"`, never taken for the
handoff file; a handoff file written only by a relative or variable path (`cd <folder> && cat > <name>`,
`"$H/<name>"`), found only by the checker run or not at all; a lane's `H=…; cat >> "$H"` and a checker run
piped into `tee <log>`, which count as other writes of that lane; and a line added to the handoff file with a
Write, which moves the baseline (add lines with an Edit or `>>`). The handoff procedure's own calls are not work:
writes under `~/.claude/handoffs/`, under the handoff folder of the file's own `**Toplevel:**` project (`<Toplevel>/.devenv-handoff/`; a write under another project's folder is work), or to the handoff file's name; writes to a path with a component `tmp` (`/tmp` included), so real work there is not counted
either; a simple command that runs one of the three handoff scripts (that command only: `git add` of a script
is work); and the writer lane, whose transcript has a Write or Edit of the handoff file or a Bash redirect or
`tee` into the handoff file (full path compared), writes nothing but such procedure writes or a handoff script's
output and runs no git call that changes state, while a lane that only reads it, also writes another file, or
writes it another way, is counted and needs its line. For a lane, a write under another home's handoffs folder
or to a file of the same name elsewhere is another file. When the transcript cannot be
read, it prints `WARNING: after-handoff messages not checked: <reason>` and
`WARNING: reviews not checked: <reason>` after the result block and the exit code does not change.
`WARNING: after-handoff work not checked: <reason>` appears only when the work check fails for another reason.
One reason is `more than one transcript for the session`: two or more copies of the session's transcript
under `~/.claude/projects/`, so none is trusted.
A review launch whose result carries no `agentId` (`runId` for a Workflow) prints the same reviews
WARNING; the runs that carry one are still checked. To run the checker by hand from another session on an older file, drop
the session variable so the writing-side checks are skipped:
`env -u CLAUDE_CODE_SESSION_ID devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/check_handoff.py <file> --git yes|no --py ${user_config.python}`
(on Windows, clear the variable first with `set CLAUDE_CODE_SESSION_ID=`).

Both scripts append one JSON line per run to `~/.claude/handoffs/.state/runs.jsonl` (the handoff
file's path, never its body). When the user later asks what happened, read that file together with
the handoff file it names. Run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/run_report.py --py ${user_config.python}` only when the user asks what
happened: it summarizes that file.

Report three lines, without printing the file or asking anything:

```
Handoff saved to [resolved path]
Live work: [n] subagent(s), [m] runner(s), [k] scheduled, not yet finished
Resume: ready — run `/clear`, then `/resume-handoff <short-id>`
```

The third line is the user's cue to switch sessions. Write `ready` only when all of these hold;
otherwise write `not ready — <which condition failed>`, fix it, and run `/handoff` again (never to
clear an after-handoff failure: append the lines instead; the same holds for `after-handoff-work`):

- The checker above exited 0.
- Every live item in the file names where its result lands (an absolute path that is not under
  `~/.claude/jobs/`) or, for a scheduled item, when it fires, so the next session can judge it
  without this one. In-process subagents and background jobs survive `/clear`; their transcripts
  continue under the new session's directory.
- Nothing decided or designed in this conversation is missing from the file or from a durable
  file the handoff points at.
- Every user message after the last `/handoff` is quoted in `## After Handoff` (the checker tests
  this).
- Every message and argument the checker lists for `## Before Handoff` is there with its
  disposition (the checker tests this).
- Every review run of this session has a row in `## Reviews` (the checker tests this).
- All work after the last `/handoff` is in a Live field or in `## Work After Handoff` (the checker tests
  this).
- No write to the handoff file is still pending (a lane whose result you are about to fold in
  within the next minute: fold it in first, then report).

`/handoff` never runs `/clear` itself. The user decides when to switch.

The final reply (the three-line report and the rest of that reply) restates the file only and never
states a plan, a decision, or a next step that differs from it. A plan or decision the file lacks
goes into its body section first (Edit), then the checker runs again; `## After Handoff` holds user
messages only.

Then continue the task that was in progress. A user message that arrives after this report gets one
line in `## After Handoff` (Edit, append only), and the checker runs again. A return, a dispatch or a write
after this report makes the next resume stop with `continue: no (unrecorded work after handoff)`: add its line
to `## Work After Handoff` (Edit, append only) and run the checker again. If the user later points
out a mistake in the file, append its line to `## After Handoff` with the correction after
`→ decision:`; Edit the body only for a wrong fact (path, id, command), never Write the whole file, and
run the checker again.

## Safety rules

- Record environment variable names only, never their values.
- Do not paste diffs into the file. Reference `path:L10-L45` and say what changed and why.
- If an error message or command contains a credential, redact it with `REDACTED` (no brackets) and
  say that it was redacted. The Step 6 checker scans the file for provider-specific secret formats
  mechanically and fails on a match.
- The file lives in the home directory, never inside the repository.

---

## Session File Format

```markdown
<!-- context-budget: … -->   (optional first line: only when Step 0 printed a context-budget: line)
# Session: YYYY-MM-DD

**Started:** [approximate time if known]
**Last Updated:** [current time]
**Project:** [project name or path]
**Toplevel:** [the `project key:` value from Step 0, an absolute path]
**Continues:** [absolute path of the handoff this session started from | none]
**Session:** [the `session id:` value from Step 0 | none]
**Topic:** [one-line summary of what this session was about]

---

## Confidence

[high | medium | low]

- `high`: 0 or 1 compactions, nothing important inferred
- `medium`: exactly 2 compactions, or some context reconstructed rather than recalled
- `low`: 3 or more compactions. The next session verifies against the code before acting

---

## Session State

[Outside a git repository, write `n/a` in the five git fields (Branch, HEAD, Uncommitted changes,
Unpushed commits, Lockfile changed); the three Live fields stay required.]

- **Branch:** [branch name]
- **HEAD:** [short commit id | none]
- **Uncommitted changes:** [names of files this session changed · count of the rest | "none"]
- **Unpushed commits:** [list | "none" | "no upstream configured"]
- **Lockfile changed:** [yes, install before running anything | no]
- **Live subagents:** none | list of items, each:
  - name: [<name> (<id>)]
    does: [what it is doing]
    decision: [a `What` value from Decisions Made, or a design file path]
    result: [absolute path]
    done-when: [observation that means it has returned]
    after-return: [what to do then]
    started: [optional]
    expected-by: [optional]
- **Live runners:** none | list of items, same keys (`name`: `<runner name> (<id>)`, `result`: log path)
- **Live scheduled:** none | list of items, same keys with `fires-at` in place of `result`

---

## Goal (carried)

- **Origin:** [absolute path of the first handoff of the chain] · [YYYY-MM-DD]
- **Goal:** [the original goal; on the first handoff, include the user's own words quoted]
- **Done-when:** [the done condition; several conditions separated by `; `]
- **Constraints:** [what was decided not to do, and what is out of scope; `none` when there is nothing; several separated by `; `]
- **Changes:** [none | YYYY-MM-DD "[user's quote]" : [before → now]; several entries joined by `| `]

---

## What We Are Building

[1-3 paragraphs. Enough that someone with zero memory of this session understands the goal:
what it does, why it is needed, how it fits the larger system.]

---

## What WORKED (with evidence)

[Only confirmed items. Each needs the evidence that confirms it. Without evidence, move the item
to "What Has NOT Been Tried Yet" instead.]

- **[thing that works]** — confirmed by: [test name, HTTP status, observed output]

If nothing is confirmed: "Nothing confirmed working yet."

---

## What Did NOT Work (and why)

[Technical failures. The exact reason, so the next session does not retry them.
"Threw X because Y" is useful. "Did not work" is not.]

- **[approach]** — failed because: [exact error or reason]

If nothing failed: "No failed approaches yet."

---

## Discarded Hypotheses

[Omit when empty. Approaches rejected by choice rather than by failure. These are different from
the section above: nothing broke, the direction was reasoned away. Record the reasoning, or it
will be proposed again next session.]

- **[approach]** — rejected because: [reasoning]

---

## What Has NOT Been Tried Yet

[Promising directions nobody attempted. Specific enough to act on. Each item that was decided
with the user carries its three lines: what (end state), why (the user's words), how (mechanism
and files), or a path to the design file that holds them.]

- [approach] — what: [end state] · why: "[user's words]" · how: [mechanism, files]

If nothing is queued: "No specific untried approaches identified."

---

## Current State of Files

| File | Status | Notes |
| --- | --- | --- |
| `path/to/file.ts` | Complete | [what it does] |
| `path/to/file.ts` | In progress | [what is done, what is left] |
| `path/to/file.ts` | Broken | [what is wrong] |
| `path/to/file.ts` | Not started | [planned, untouched] |

Use concrete paths, never globs. Add `:L10-L45` when a specific range matters.

If no files were touched: "No files modified this session."

---

## Decisions Made

[Choices and their reasons, so the next session does not relitigate them. Every row has all three
cells filled; `How` may be a design file path.]

| What | Why | How |
|---|---|---|
| [the end state decided] | [why this over the alternatives, the user's words quoted] | [mechanism and files, or a design file path] |

If none: "No major decisions made this session."

---

## Reviews

[Optional. Omit when the checker found no review run in this session. One row per review run, in
launch order; the verdict is the run's last return, `running` while it has not returned.]

- [agent id | runId] · [type] · [final verdict | running] · [adopted or rejected, one line]

---

## User Assumptions

[Omit when empty. Statements the user made about the system that are not verifiable in the code.
Mark every one, because the next session will otherwise treat them as established fact.]

- [statement] `[user-stated — not in code]`

---

## Requirement Changes

[Omit when the scope never moved. List every state in order, not just the first and last.]

- State 1: [initial requirement]
- State 2: [what changed and why]
- State N (current): [where it stands now]

---

## Blockers & Open Questions

[Unresolved items the next session must address. Questions raised and not answered.
External dependencies being waited on.]

- [blocker or question]

If none: "No active blockers."

---

## Closed (pointers)

[Optional. Omit when nothing was closed.]

- [N] items closed → [absolute path of the history file] (keys: [a, b, c])

---

## Exact Next Step

[The single most important thing to do on resuming, precise enough that no thinking is needed
to start. If any live item exists, step 1 is to judge it as `/resume-handoff` Step 3 describes
(returned, running, or lost) before the rest. If genuinely unknown, say so and point at the sections that
decide the direction. When a numbered step is a 🔴 user step, every later numbered step ends with
`(independent)` or `(← n)`, as in:
1. 🔴 [what the user must do]
2. [a step that waits for step 1] (← 1)
3. [a step that does not wait] (independent)]

---

## Environment & Setup Notes

[Omit unless the project needs something non-obvious: commands to run it, services that must be
up, environment variable names that must be set. Names only, never values.]

---

## Before Handoff

[Optional. Omit when the checker lists no message. Right before `## Work After Handoff` or
`## After Handoff`, whichever comes first, or last when both are absent. One line per message the user gave
right before `/handoff` and per argument of `/handoff`, as the checker shows it:]

- 「[the user's own sentence]」 → reflected: [the title of a `## ` section of this file]
- 「[the user's own sentence]」 → unrelated

---

## Work After Handoff

[Optional. Omit when the checker lists no work item. Right before `## After Handoff`, or last when that
section is absent. One line per item the checker lists, as it shows it, with what came of it after `→ `:]

- [return | agent | send | write | git | runner | scheduled] [key] → [what came of it]

---

## After Handoff

[Optional, always the last section. User messages only: omit it when no user message arrived after
`/handoff` started. One line per message, no message skipped:]

- 「[user message verbatim]」 → decision: [what changed and how | unchanged]
```

---

## Notes

- Every session gets its own handoff file. Never append to a previous handoff file. Running
  `/handoff` again in the same session rewrites that session's file as a whole. The history file is
  the one exception: it only grows by appended lines.
- "What Did NOT Work" and "Discarded Hypotheses" are the sections that pay for this command.
  Everything else can be rediscovered by reading the code; those two cannot.
- "Exact Next Step" is written as an instruction on purpose. `/resume-handoff` briefs the user and
  waits before acting unless it is run with the continue argument (`--c` or `--continue`), so a direct next
  step does not cause the next session to run off on its own. Whether to continue is decided by
  that argument alone, never by anything written in this file.
- Read the file back with `/resume-handoff`. It reads the whole file, so every section reaches the
  next session; an earlier item that no open work leans on is only in the history file.
