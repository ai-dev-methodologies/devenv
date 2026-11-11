# CLAUDE.md block items

The items `/devenv:setup` offers for the `CLAUDE.md` block are in `baseline/claude-md-block.md`: one entry
per item with its `id`, `section` and `text`. Only the items the user chooses go into the block, and every
apply rewrites the whole block. Lines outside the block change only when the user picks them in
`/devenv:setup` (`--drop N:HASH`).

## Personal policy lines

These three lines state one person's way of working rather than something the engine relies on, so the block
does not offer them. Copy one into your own `CLAUDE.md`, outside the block, if it is yours too. They use the
item format of `baseline/claude-md-block.md`.

id: cm-17b
section: Git hygiene
text: - Commit messages the user runs carry no AI attribution trailer: never write `Co-Authored-By: Claude …` (any model name) into a message file or proposal. The developer is the author of record.

id: cm-32
section: Self-learning
text: - First occurrence of a mistake: one dated line in `~/.claude/lessons-log.md`. Second occurrence of the same mistake: one line under Lessons below, with both dates. Every quarter: any Lessons line with no recurrence since it was added moves back to `lessons-log.md`. Never let this file bloat: new guidance goes to `~/.claude/rules/<topic>.md`; only single-line rules land here.

id: cm-56
section: Lessons: Scope
text: - Every progress report (including the first briefing after a resume, heartbeats and replies to completion notices) ends with the remaining-work table (number, step, state, start time, elapsed, expected finish), one line `Remaining N min · expected finish HH:MM`, and a delay-risk table. Only running steps carry a start time and an expected finish; waiting steps carry an expected duration only (the expected-finish cell is `-`). A single ETA line is a violation.
