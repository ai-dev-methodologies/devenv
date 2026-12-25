# Handoff step file: fix

Read at Step 5 of SKILL.md when the file exceeds the size cap or `--carry` exits 2, and at Step 6 when the checker prints a `[FAIL]` line that names none of "Before Handoff", "After Handoff", "Work After Handoff" and "Reviews", or a `WARNING:` line. When a script printed `read step:` lines, read the ranges they name, each once. The last two sections are reference; the rules that always apply are in SKILL.md.

## Step 5 size cap and long lines

**Size cap.** The cap is the project `values` size cap, or 24 KiB when `values` sets none. When the
file would exceed it, shorten in this order and stop as soon as it fits:

1. Closed items that can move to the history file.
2. `What WORKED` rows that no open item leans on.
3. `Current State of Files` rows for files that are already committed.
4. Long quotes in the `Why` cells of Decisions Made, shortened.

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

A file that still exceeds the cap after that is left as it is, and so is a warned line that has no place to break.

## Step 5 carry exit 2

After the `--carry` call in SKILL.md:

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

## Step 6 checker failures and warnings

Run the `check_handoff.py` call in SKILL.md (`no` only when Step 0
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

## Step 6 transcript-based checks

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
the `env -u` call in SKILL.md
(on Windows, clear the variable first with `set CLAUDE_CODE_SESSION_ID=`).

## Step 6 run log

Both scripts append one JSON line per run to `~/.claude/handoffs/.state/runs.jsonl` (the handoff
file's path, never its body). When the user later asks what happened, read that file together with
the handoff file it names. Run the `run_report.py` call in SKILL.md only when the user asks what
happened: it summarizes that file.

## When to Use

- End of a work session before closing Claude Code
- Before hitting context limits, or when a context-usage check blocks the end of a response. Write
  the file and keep working; a new session or `/compact` happens only when the user asks for it
- After solving a problem whose reasoning would be expensive to rediscover
- Any time context must survive into a future session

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

