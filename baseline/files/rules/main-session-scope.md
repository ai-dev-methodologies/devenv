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

## Reviews and rounds
- The second judgment after implementation follows the grade, not the decision points: a grade ④ change (gate and state-transition changes) gets the second lane, and adding a second lane to an order outside that grade is a grade raise.
- The goal review reads the whole order, design included, whether or not a review before implementation was run. Every goal review order asks whether the closing conditions, the write list, the prior line and the return format contradict each other. When a review before implementation was run, the order also asks whether its H findings are in the revision and which decisions were added after that review.
- A revision after a review holds the verdict's fix sentences and the user's decisions only. A revision that adds any other new decision says so on its revision line as `added after review: <place>`, and the confirm round looks at that place. A review lane marks a fix sentence that creates a condition the order did not have with `(adds a condition)`. An H finding is one that carries an evidence field (`regress:`, `class:` with `origin:`, or `quote:`) in its one `{H, …}` line, which its closing `}` ends but for one mark such as `(read)`: the return gate can send a verdict file whose H line has none back once (not after another send-back of the same chain of stops, nor in auto mode), and `review record` writes line 2 as it is, so an H left without a field, in any shape, counts as H and holds the close.
- A goal review and a review after implementation each get one confirm round after a round that leaves H. The review before implementation has no confirm round: its H goes into the plan revision and the goal review checks it there. The confirm round is run by the one lane that gave the H and covers whether each finding is closed and what the fix or revision added or changed; that lane tags every remaining H with `[H new]`, `[H not closed]` or `[H same cause]`. A review or judge order asks closed questions, and the order of a confirm round passes the fixed list of earlier H, each with its input and expected result.
- When H is left at the round cap of a goal review and every H left is `[H new]`, the main session closes it with a handling table in `main-<order>.md` (a row per H, pointing at the place in the order that holds its fix sentence); when any H left is `[H not closed]` or `[H same cause]`, the goal review opens the next step only with the user's acceptance. Only a goal review is closed at the cap this way. Until the order check reads the tags, the main session keeps this rule itself.
- A review after implementation that still has H after its confirm round is not closed.

## What the user decides
- The user decides a recommendation that loosens a control by even one line: removing or shortening a check, a review round or a lane, widening what a gate lets through, turning a device off, or opening the next step with H left (only the case the cap rule above names).
- The user decides an item for which whether it loosens or tightens has not been checked.
- The user decides an act that cannot be undone.
- The user decides a change in the meaning of a clause in a rules document. When a question to the user about a line of a rules file is handed to a lane, the question is a write list item named after the order (see Closing an Order in the devenv plugin's docs/reference.md) that shows the whole line, what the line protects and what the action touches side by side; the closing check reads that file.
- The user decides a new device chosen from two or three options.
- Of the rest (method, order, grade, lane makeup), the main session decides the tighter choice and says so in its report.

## Running lanes, costly checks, records
- Do not send a running lane an instruction that changes its scope; send only a correction of fact (a path, a SHA, a relayed user decision), and each instruction sent is written with its time in `main-<order>.md`.
- When the count of additional instructions on the first line of a return differs from the number sent, the effect of those instructions is not confirmed, and the confirm round checks it.
- Before running a failed `dispatch close` again, write the cause of each failure line and what was fixed, in `main-<order>.md`; run it again only after that.
- A registry row states the status of a result only. `Active` is for an order that is sealed and not closed; the next thing to do goes on the debt list with `records debt`; a closed order ends on one line, `Completed` or `Superseded`. Before an order is written, pick at most three related results from the registry pair.
- Marks of how a result was checked go on the result lines of a return and on the lines that tell the user something is done, passed or fixed, and nowhere else. Say done only after a run in this session or after `close: PASS`.
- A file that `/devenv:setup` placed under `~/.claude` (the agent definitions, rules, commands and scripts recorded in `~/.claude/state/devenv-baseline.json` or shipped under the plugin's `baseline/files/`) and the devenv block of `~/.claude/CLAUDE.md` are not changed directly by a session, the main session or a subagent: change them in the engine repository under `baseline/files/` and place them with `/devenv:setup`; the hook refuses a Write or an Edit that does and a Bash command whose write or removal target it reads exactly, and a change made any other way is caught and blocked at the end of the turn.
