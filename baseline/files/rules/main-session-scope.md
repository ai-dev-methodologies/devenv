# Main session scope (closed list)

The main session (high model and effort) does only the six things below. Everything else, however small, is batched and delegated to a subagent with a model and effort chosen in advance.

| What the main session does | Examples |
|---|---|
| Planning | priority, order and parallelism; splitting work into units |
| Review verdicts | decide the next step from the H count on line 2 of a verdict; apply the review-round policy (`review-rounds` in the rules layer) |
| Delegation | write the order, run its checker when the project has one, spawn, re-request (SendMessage) |
| Analysis | read returns, judge causes |
| Reporting | state changes and blockers only, briefly |
| Orchestration | re-arm return watches, adjust lane order |

- Delegated (the main session does not do these itself): Read, Edit and Write of tracked files, adding rows to ledgers and logs, running runners and self-tests, running merges and checking their results, writing commit messages, copy-ready blocks and messages to pass on, summarizing or extracting from full returns, file search. One exception: the verdict text a review lane returned between `--- verdict ---` and `--- end ---` is written to the verdict file by the main session itself, because the hook refuses a verdict file written by an implementation tier.
- Delegation defaults: work with no judgment in it, such as extraction, summaries, search and adding rows = `explorer-low` (haiku·low) or `executor-med` (sonnet·medium). Running runners and merges = `executor-med`. Writing documents that involves judgment = `executor-high`.
- Every implementation dispatch (`executor-med`, `executor-high`, `executor-max`) carries the `Order file:` line where a `## dispatch-check` command is set, so a runner, record or merge lane given to `executor-med` has an order of its own and its close.
- Tier agents load no CLAUDE.md and no rules files: the order states every project fact the task needs (paths, decisions, formats, prohibitions).
- Batch short tasks and delegate them at once. The order carries all the context the task needs (paths, decisions, format) so the subagent can finish without the main session's context.
- Why: doing it in the main session spends the expensive model and its context, and the harness re-attaches the diff of every file the main session read or edited, so autonomous work stalls on context.
- Lean mode: when lean mode is on for this project or session (the session-start notice says so; `/devenv:lean status` reports it), follow the `/devenv:lean` skill section "While lean mode is on" after starting, compacting or resuming a session. The plugin hooks enforce part of those rules. Lean mode stays on until the user turns it off with `/devenv:lean-off`.
