# Handoff step file: write

Read at Step 5 of SKILL.md, once, before writing the file. Steps 3 and 4 are here too.

## Step 3 details

The handoff folder is the folder named on the `handoff folder:` line of Step 0 (`<project>/.devenv-handoff/` in a
git repository, fixed, and git must ignore it; `~/.claude/handoffs/` outside git). Write creates the parent folder when the file is
written, so no separate folder-creation command is needed. Never write into
`~/.claude/session-data/` or any other folder owned by a plugin, and never into a path the project
layer lists under `forbidden-writes`.

## Step 4 details

Write to `<handoff file folder>/YYYY-MM-DD-<short-id>-session.tmp` using today's actual date, where `<handoff file folder>` is the folder on the `handoff file folder:` line of Step 0.

The short-id rules:

- Allowed: letters `a-zA-Z`, digits `0-9`, hyphens `-`, underscores `_`
- First character must be a letter, digit, or underscore
- Use 8 or more lowercase characters to avoid same-day collisions
- The project layer may replace this format through its `values` section

Valid example: `2026-09-16-a1b2c3d4-session.tmp`

Getting this wrong means `/resume-handoff` will not find the file.

## Step 5 header lines and goal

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

## Step 5 history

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

The call is the `--append-history` call in SKILL.md (Step 5).

Then add `## Closed (pointers)` to the handoff with one line (`- <N> items closed → <history file path>
(keys: a, b, c)`, N being the items closed this time: appended plus skipped). When nothing was closed, omit the section.

## Step 5 accumulated sections and order

**Accumulated sections.** In `What Did NOT Work` and `Discarded Hypotheses`, write only this
session's new items, each in full: one line `- **<what not to do, 80 characters or fewer>**`
followed, as in the format below, by `failed because: <reason>` (`rejected because:` for a
discarded hypothesis). A whole item, folded lines included, is 1,900 characters or fewer (its history
line, with the date, key and kind before it, must stay within 2,000). Do not copy
the items of earlier sessions, and do not write a `History:` line or a ` · L<n>` ending yourself.
After the file is written, run once:

The call is the `--carry` call in SKILL.md (Step 5).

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
