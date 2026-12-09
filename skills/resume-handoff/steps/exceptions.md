# Resume-handoff step file: exceptions

Read at Step 0, once, right after the script output, when the output holds a `WARNING:` line, a `handoff check: exit 1` line or a `continue: no (` line with a reason; at Step 2 when a read of a range is refused and this file is not read yet. It explains what each warning and reason means and what to do with it; `## Usage` holds the argument examples and `## Reference` the Step 0 output order, the token count and the lean-mode line. The Read is outside the call list and the read bound of the Steps 0–3 table and counts in `read N` of the `TOOLS USED` line. If the read hook refuses it, do not retry: brief from SKILL.md and name this file as unread.

## Step 0 Rules files and the after-handoff warnings

Before the age line it prints the file's read plan (Step 2): one line per range, then the total,
then one `WARNING: long line <n> (…)` per line planned on its own (at most 3 lines, then `… and N more`):

```
read plan: <k>/<n> file=<path> offset=<o> limit=<l> (~<T> tokens, <section heading | head | long line>)
read plan: <n> ranges, ~<T> tokens
```

When the file's head carries `**Session:** <UUID>`, the script also reads that session's transcript
and compares the user messages after its baseline `/handoff` input (the one the work below uses) with the
file's `## After Handoff` section.
Each message the section does not quote is unrecorded. The script then prints, right after the
`handoff:` line (after the project WARNING when there is one):

```
WARNING: N user message(s) after the last /handoff are not in the handoff file
  「<message as the script prints it, over 300 characters: first 259, `…`, last 40>」 (HH:MM:SSZ)
```

One indented line per message, at most 5, then `  … and N more` (every line with `--after-all`). When the transcript cannot be
judged, a single `WARNING: after-handoff messages not checked: <reason>` takes that place and
`continue:` does not change. One reason is `more than one transcript for the session`: two or more copies of
the session's transcript under `~/.claude/projects/`, so none is trusted. A file without the `**Session:**` line, or with `none`, prints neither.
The indented lines are the user's own words as the script prints them (whitespace folded, secrets
masked; the time is shown when known): the briefing shows them as they are.

The same transcript also gives the work the session did after its baseline `/handoff` input (the last one
that a whole write of the handoff file follows, by the session or by a lane it dispatched; an Edit or an append
does not count. Without one, the input before the first call naming the file's full path; without that either,
the last input, with `WARNING: after-handoff work: baseline not confirmed, last /handoff input used` when there
were two or more. A later `/handoff` that wrote nothing does not move it): returns,
dispatches (Agent, Workflow, SendMessage), writes (Write, Edit, a git call that changes state), runners
and schedules, without the calls of the handoff procedure itself. Work that neither the name value of a Live
item (`<name> (<id>)`) nor an item of the file's `## Work After Handoff` names by its key is unrecorded, and the script prints, right
after the message lines above:

```
WARNING: N work item(s) after the last /handoff are not in the handoff file
  <kind> <key> (HH:MM:SSZ)
```

A lane or runner shows its name and id as `<name> (<id>)` when both are known (`return review-high (a1b2c3d4)`).
One indented line per item, at most 5, then `  … and N more` (every line with `--after-all`). When the
transcript cannot be judged, a single `WARNING: after-handoff work not checked: <reason>` takes that place and
`continue:` does not change; when the reason is the one the messages WARNING above already gives, that line
alone is printed.

The same transcript also gives the messages the user sent right before the file's last `/handoff`
input (the last 5) and that input's arguments, at most 6. The script prints them after the lines above
and before `handoff age:`:

```
before handoff: N user message(s)
  「<message as the script prints it>」 (HH:MM:SSZ)
WARNING: N user message(s) before the last /handoff are not in the handoff file
```

The WARNING appears when the file's `## Before Handoff` does not record all of them. The block is for
display only: `continue:` does not change. A file without the `**Session:**` line, or with `none`,
prints nothing; when the transcript cannot be judged, only the not-checked WARNING above appears.

Read the files named on `user rules file:` and `rules file:` with the `Read` tool before anything
else (a path printed as `none` is skipped). The user file is `~/.claude/devenv.local.md`, falling
back to `~/.claude/handoff-rules.local.md`; the project file is `<toplevel>/.claude/devenv.local.md`
(then the main worktree's), falling back to `.claude/handoff-rules.local.md` in the same order. When
both names exist in one layer the script uses `devenv.local.md` and prints
`WARNING: both .claude/devenv.local.md and .claude/handoff-rules.local.md exist; using devenv.local.md`.
The project file is local: put the line `.claude/devenv.local.md` in `.gitignore`.
**Rules apply in the order core, then user, then project**: a later layer wins wherever it differs
from an earlier one. The user layer has no
section restriction. The project layer may change only the override points `runner-completion`,
`state-files`, `forbidden-writes`, and `values`; the script prints
`WARNING: rules file section outside override points: <title>` for any other section, which is not
applied. Sections of `devenv.local.md` that belong to other devenv parts (the cycle override ids,
`lean-limits`) print no warning and are not applied here.

## Step 1 Finding the file

The Step 0 script resolves it and prints `handoff: <path>`. These are the rules it applies:

- A path argument: exactly that file, wherever it is. Never substitute another file, even a
  newer one. Files written before the move to `~/.claude/handoffs/` are loaded this way. The file
  is not filtered by project; when it belongs to another project the script prints
  `continue: no (project mismatch)` and `WARNING: handoff project differs: <value>`, even with
  `--c`.
- A date or slug argument: candidates are `<date>-*-session.tmp` or `????-??-??-<slug>*-session.tmp` (the slug
  must start right after the date) in both places: its handoff folder (`sessions/` of the `handoff folder:` line,
  in a git repository) and `~/.claude/handoffs/`. Outside git only `~/.claude/handoffs/` is looked at.
- No argument: candidates are all `*-session.tmp` files of its handoff folder and of `~/.claude/handoffs/`. The
  older files under `~/.claude/handoffs/` are not moved; they stay candidates.
- Argument words that are neither a continue token nor a date, a path, or a matching slug are
  dropped with `WARNING: ignored argument words: <words>`.

A date, slug, or no-argument candidate must belong to this project: its `**Toplevel:**` line equals
the `project key:` value. A file written before that line existed counts when the first path token
of its `**Project:**` value (with `~` expanded) equals the `project key:` value. Paths compare with
`/` separators and no trailing slash; Windows forms (drive letter, `/c/`, `/mnt/c/`) compare
ignoring case.

Among candidates: drop files that are empty, unreadable (including files that are not valid UTF-8),
or hold only headings and placeholders;
take the newest modification time; on a tie the larger file, then the lexicographically smaller path.

A file of this project that has no usable `Exact Next Step` is skipped, and so is a file whose
project cannot be told. For each such file that is as new as or newer than the chosen one, the
script prints `WARNING: newer handoff skipped (<reason>): <file name>` (at most 3 lines, then
`… and N more`) and `continue: no (newer handoff skipped)`, even with `--c`. The reason is one of
`no usable Exact Next Step`, `empty file`, `project unknown`, or `not valid UTF-8`. A file confirmed
to belong to another project is not listed. A path argument is not affected by this rule.

A file chosen from the `sessions/` folder of a handoff folder whose `handoff folder:` line says `refused` gives
`continue: no (handoff folder refused: <reason>)`, even with `--c`; a file chosen from `~/.claude/handoffs/` does not.

The `continue:` line carries one reason. When several apply, the order is
`project mismatch` > `handoff folder refused` > `newer handoff skipped` > `unrecorded messages after handoff` > `unrecorded work after handoff`. The unrecorded-messages WARNING and
its quoted lines are printed whichever reason wins, and so are the work WARNING and its lines; `--c` does not change any of them.

If the script prints `handoff: none found for this project`, report
`No handoff file found for this project in its handoff folder or ~/.claude/handoffs/` and stop. When the newest file
overall belongs to another project, the script also prints
`WARNING: newest handoff belongs to another project: <value>`; report it with the stop message.
When only skipped files exist, the script prints the same `newer handoff skipped` WARNING lines
with it; report them too.

## Step 2 Range read refused

Read every range the `read plan:` lines name, in order, each once: one `Read` with that line's
`file=`, `offset=` and `limit=`. Do not merge ranges, read a range again, or read the whole file in
one call. Read all of them before summarizing anything. A range whose file is the long-line file
(`.long.txt`) holds the pieces of one long line of the handoff in order; joined without the newlines
between them, they are that line. When the script printed `WARNING: read plan not made …` or
`WARNING: long-line file not written …` instead of a plan (no `read plan:` line at all), read the file
in ranges of at most 400 lines.
If a read of a range is refused because it is over the size limit (the plan estimated it too small),
do not read that range again with `allow_large` and do not run the Step 0 script again. Split the
range's lines in two (offset and limit), read each half once, and split a half again if it is refused
too. A single line that is refused on its own is not read whole: have one read-only agent return a
summary of that line (at most 40 lines) and brief from that summary; a field Step 4 shows verbatim
that lies on such a line is shown as that summary, marked as a summary. This recovery is an
exception to the call list and the read bound of the Steps 0–3 table above: its reads and its agent
call count in the `TOOLS USED` line (so `read N` can be above `plan M`), and the briefing's warnings
name each range read in halves and each line read by summary.
In a lean report turn (a full table or report request), the hook refuses Reads outside the stored
plan. A session with no usable stored plan (`CLAUDE_CODE_SESSION_ID` not a UUID, or a plan the file
has changed since) can still read files under `~/.claude/handoffs/`, but its rules files are refused
in that turn: read them in the next turn, or have a subagent report them. A handoff outside
`~/.claude/handoffs/` (a path argument) is never planned for the hook, so it is refused in that turn.

## Step 5 Unrecorded messages and work

For `continue: no (unrecorded messages after handoff)`, show the unrecorded message lines first
(`AFTER HANDOFF:`) and wait. The user either records them in the old session or says to continue here.
To record them, the user returns to the old session (`claude --resume <the **Session:** id>`),
appends a line to `## After Handoff` for every message the checker lists (Edit, append only), and
reruns the checker until it exits 0; running `/handoff` there instead would move the baseline past
the unrecorded messages. When the user says to continue here, the unrecorded lines are the latest
decisions: apply them before Exact Next Step, and where one contradicts the file, it wins.

Whenever the `AFTER HANDOFF:` block ends with `… and N more`, do not continue, whatever the
`continue:` reason: the rest are not visible here. Run the Step 0 script once more with `--after-all` added to
the same arguments; it prints every message and work line. Show them all and wait. After that full list, the
user may record them in the old session or say to continue here, and continuing here applies the
`unrecorded messages after handoff` paragraph above and the two work paragraphs below to every listed line.
Even the full list leaves out what the checker does not count (`rm`, a `>` redirect into a work file,
`gh pr merge`, a file a script wrote): check `git status` and the old session's last steps for those.

For `continue: no (unrecorded work after handoff)`, show the work lines first (`AFTER HANDOFF:`) and wait.
The user either records them in the old session or says to continue here. To record them, the user returns
to the old session (`claude --resume <the **Session:** id>`), appends a line `- <kind> <key> → <what came of
it>` to `## Work After Handoff` for every item the checker lists (Edit, append only), and reruns the checker
until it exits 0; running `/handoff` there instead is not a fix. When the work lines end with `… and N more`,
first get the full list with `--after-all`, as for the message lines.

Whenever the script printed `WARNING: N work item(s) after the last /handoff are not in the handoff file`,
whatever the `continue:` reason (a message and work together give `unrecorded messages after handoff`), the
listed work was already done after the file once the user says to continue here: for a return, read its
result; for a dispatch or a resent message, check that lane's state; for a write, check the file and
`git log`; then carry out Exact Next Step. Never dispatch again what a listed dispatch already started.

## Warnings to include in the briefing

- Every `WARNING:` the Step 0 script printed (handoff older than 7 days, branch changed, an
  unreadable handoff skipped, ignored argument words, a handoff of another project, a missing or
  failing checker, a rules file section outside the override points, a newer handoff skipped with
  its reason, `N user message(s) after the last /handoff are not in the handoff file` with its
  quoted lines, `N user message(s) before the last /handoff are not in the handoff file`,
  `after-handoff messages not checked: <reason>`,
  `N work item(s) after the last /handoff are not in the handoff file` with its lines,
  `after-handoff work not checked: <reason>`, `after-handoff work: baseline not confirmed, last /handoff input
  used`) and a `handoff check: exit 1` with its listed problems.
- Commits since the handoff: `WARNING: <N> commits since the handoff` when N is 10 or more. When the
  recorded commit is not in this repository, the `since handoff:` line reads
  `since handoff: unknown (commit not found)`; report that line as it is.
- A file the subagent reported missing: `WARNING: <path> not found`.
- A range read in halves or a line read by a summary (Step 2): name each by its `read plan:` number or
  its line number, and, for a line read by a summary, say that its text comes from a summary.

## Usage

```
/resume-handoff                      # newest eligible file of this project in its handoff folder or ~/.claude/handoffs/
/resume-handoff 2026-11-01           # newest eligible file of this project for that date
/resume-handoff payments             # newest eligible file of this project whose short-id starts with that slug
/resume-handoff <path>               # exactly that file
/resume-handoff --c                  # continue after the briefing (also: --continue)
/resume-handoff 2026-11-01 --c       # a file selector and the continue argument together
/resume-handoff --after-all          # every after-handoff message and work line, no `… and N more` (Step 5)
```

## Reference

It prints the state block, in this order: `user rules file:`, `toplevel:`, `linked worktree:`,
`project key:`, `rules file:`, `branch:`, `head:` (the current short commit id), the upstream
ahead/behind, the git status summary with `status file:`, and lockfile-changed. Then it prints the
resume block, in this order: the `continue:` line, the resolved handoff file (Step 1 rules applied
to `<argument>`), its age, whether its recorded branch matches the current one, a `since handoff:`
line (the commits and changed files since the `**HEAD:**` the file recorded), and the
`check_handoff.py` result. It also prints one `live subagent:` line per item of the file's
`Live subagents` (Step 3), after `since handoff:` and before `handoff check:`, at most five lines
(then `live subagent: … and N more`). Every `WARNING:` it prints is a briefing warning.

A range holds at most about 20,000 tokens (a Hangul syllable, kana or common symbol counts as two
tokens, any other non-ASCII character as four, two ASCII characters as one, and each line adds two)
and ends at a `## ` heading when the next section does not fit. A line over
2,000 characters that the checker warns about is a range of its own (the head, quote lines and the
lines of `## Before Handoff`, `## Work After Handoff` and `## After Handoff` are not warned and stay in
their ranges). A line over 25,000 tokens is cut into pieces in
`~/.claude/handoffs/.state/<file name>.long.txt`, and its ranges name that file; the handoff itself is
never changed. The checker's `WARNING: handoff line …` lines are not repeated under `handoff check:`.
When `CLAUDE_CODE_SESSION_ID` is a UUID the script also stores the plan for the lean hooks; nothing is
printed about it.

The script also prints one `lean-mode:` line right after the state block, from the lean skill's state file
`~/.claude/state/lean-mode.json`: `lean-mode: on (default)` when the file is missing or holds no entry for the
current project key (entries of other projects do not count), `lean-mode: on (since <UTC time>)`,
`lean-mode: off (by the user, since <UTC time>)` after the user's `/devenv:lean-off`, or `lean-mode: unknown`
when the file cannot be read (the hooks then judge as on). When it prints `lean-mode: on`, the resumed session
follows the lean skill's operating rules.
