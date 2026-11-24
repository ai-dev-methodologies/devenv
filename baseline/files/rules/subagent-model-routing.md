# Subagent model routing (all projects)

Binding rules for a session whose main model is a high-cost tier at high reasoning effort.

Model names in agent definitions and rules are family aliases (haiku, sonnet, opus, fable). Each resolves to the newest model of its family; do not write version ids.

## Principles
1. **The main session only decides, sets direction, and combines verdicts.** Execution work (implementation, running and fixing tests, exploration, document drafts) is delegated to subagents. File reads and grep comparisons also come back as summaries from `explorer-low`.
2. **Every Agent call states `model` and `effort`. Never inherit the session's values.** A tier whose frontmatter pins them is not omitted either: write the same values as the pin. The one type that may omit them is the built-in `statusline-setup`.
   - **fork exception**: `subagent_type: fork` inherits the session model and the whole conversation and ignores `model`. Use it only when the conversation itself is the input, with one line `FORK_REASON: conversation-context` in the prompt. Never use it to get around context size or to upgrade the model.
3. Routing:
   - Exploration, file search, simple aggregation → `explorer-low` (haiku); mechanical edits → `executor-med` (sonnet)
   - General implementation, ordinary debugging, first-pass review, document structuring → `sonnet`
   - Review → `reviewer-high` (opus·high). When a structural change gets a single review lane → `reviewer-xhigh` (opus·xhigh)
   - Plan lane of a grade ③ change → `executor-high` (sonnet·high), of a grade ④ change → `executor-max` (opus·high, upgrade basis ①). The review before implementation and the goal review → `reviewer-high` (opus·high)
   - Adversarial judgment, batch audits, money, permissions, concurrency, security → `opus`. The second judgment of a unit after implementation always goes to `judge-med` (fable·medium), whatever the unit changes, permission and security controls included; `judge-max` (fable·xhigh) is never a review of a unit and is used only for a final verdict: a verdict that opens a public release (push, tag or release), the adoption of an ADR, or a decision on law, money, permission or security itself
   - Final release-gate verdict → `fable` (first-pass evidence gathering may use opus)
   - When fable is not available, run the second judgment as `reviewer-xhigh` (opus·xhigh) and give it the scope of judge-med in the call prompt (its read list, the three fixed questions and the question of the unit, H and M only); the final verdict that belongs to judge-max waits until fable is back or goes to the user. Do not edit the agent definitions.
   - Labeling and generation-quality work is never downshifted.
4. The main session judges, combines and reports. Never trust a subagent's result without checking it. The independent verification gate is a separate opus agent; the final release-gate verdict is fable.
5. Naming, upgrades, checks:
   - **Naming**: the Agent `name` is `<task>-<model>-<effort>` (for example `auth-fix-opus-high`). The tokens equal the values actually applied, which are the values the type's definition pins.
   - **Spawn unpinned agents without a name**: types whose definition does not fix both model and effort (for example most plugin-defined types, and `general-purpose`) get no `name`. If a name is needed, use a pinned tier.
   - **Upgrade path**: the default implementer is `executor-high` (sonnet·high). Move to `executor-max` (opus·high) and write one line `- Upgrade basis: <number>` in the order when one of these holds: ① a driver or gate state-transition change across modules ② a re-fix after a fix pass of the same work unit failed once ③ a fix after a review H that exposed a design defect (missing wiring, a misjudged boundary) ④ implementation in principle 3's opus row (money, permissions, concurrency, security). Otherwise do not upgrade and do not ask the user. If `executor-max` also fails for the same cause, re-delegate with a stronger prompt or a split task; if that fails too, report to the user.
   - **Check after each return**: for every return, compare the name tokens with the actual model and effort in the transcript. Record a mismatch as a structural issue and close its cause before the next dispatch. How to check:
     - Read `model` in `subagents/agent-*.meta.json`, and `effort` and `message.model` in the assistant records of the matching `.jsonl`.
     - The `model` in `meta.json` is the requested value; decide the actual value from the `.jsonl`. For a record with no `effort` key (haiku), write "effort undeterminable".
   - **Orders carry the facts.** Tier agents load no CLAUDE.md and no rules files: the order states every project fact the task needs (paths, decisions, formats, prohibitions).
   - **Delegate only to types whose definition fixes the effort.** Whether a call's `effort` applies to an unnamed spawn has not been measured; if you passed one, confirm the actual value with the check after the return.

## Decision points
At a decision point, and only there, the main session writes five lines in `main-<order>.md`: goal, criterion, deciding fact and how it was checked, judgment, what would overturn it. A verdict with H 0 that sends the work to the next step needs no such lines. The default decision points are:
1. Passing on the verdict of a goal review that still has H at the round cap
2. Leaving out the plan lane
3. Raising a grade, or going back to the plan
4. The direction after two failed fix passes on the same unit
5. Running a failed closing check again
6. Making the options to put to the user
7. Not accepting an H or M finding or a recommendation of a review
8. Reversing a decision the main session wrote earlier
A project adds decision points in its own rules; taking one away is the user's decision.

## Using the order check
Where a project sets a `## dispatch-check` command, an order file is checked when it is dispatched and again when its work is closed. The order check itself refuses an order whose required lines (the header block, the grade reason and ambiguity lines, the return file in the write list) are missing or malformed, or whose optional raised-by line is malformed, and the Agent gate asks for the order line on the three implementation tiers; the rest of these lines are a convention the main session keeps.
- The prompt of an implementer dispatch (`executor-med`, `executor-high`, `executor-max`) carries one line `Order file: <absolute path>`. A review, re-run or exploration lane prompt never carries that line: the line runs `dispatch order` on the path, and an order that is already sealed exits 6. A re-run, record or merge lane given to an implementation tier is an implementation dispatch: it has its own order and carries the line.
- Put the return file's path in the order's write list; a file written outside the list fails the closing check.
- An order that names a return file asks for the whole return in that file and does not fix more than 8 lines for the last message.
- The entry script is placed without the executable bit, so every `~/.claude/scripts/devenv_engine.py …` command in this section runs as `<python> ~/.claude/scripts/devenv_engine.py …`, with the project's Python (`python3`, `uv run python`).
- Before the main session writes a registry row for the order, it runs `~/.claude/scripts/devenv_engine.py dispatch close <order file>`.
- An order that commits or merges keeps one closing-condition row that runs the whole suite, `run: <python> scripts/test_runner.py --root <tree>` → exit 0, so a regression between work units is caught before the merge; give `dispatch close` a `--timeout` longer than the suite takes.
- Before it asks the user to confirm a push, it runs `~/.claude/scripts/devenv_engine.py publish-check --base origin/<branch> --email <address>`; add `--forbidden <py file>` when the repository has no `tests/test_docs.py`, which the check reads as its forbidden list by default.
- A verdict file holds the verdict the review lane wrote to it, or, when the hook refused that write, the text the lane returned between `--- verdict ---` and `--- end ---`, unchanged. Only a review lane writes one: the hook refuses a `*-verdict*.md` file written by an implementation tier. After its last byte is written, the main session (not the review lane) runs `~/.claude/scripts/devenv_engine.py review record <dir> <verdict file>`. The closing check reads the verdict's H count from that ledger row, so a verdict changed after recording, or never recorded, fails.
- The main session's own handling of a verdict is never appended to the verdict file. It goes in a separate file `main-<order>.md` in the order's folder.
- An order keeps the grade reason line and the ambiguity line in its header block, above the first `## ` heading. An order whose grade was raised after a review or a return also keeps the raised-by line `<T1|T2|T3> · <evidence path> · <added label> <value>`, where the value is the fixed phrase for its code (T1 one review after implementation, T2 one second judgement, T3 a restart from the plan) and the evidence path, relative to the repository root, is an existing return file or verdict file directly in the order's folder. The line heads, the added label and the three phrases are Korean words held in `dispatch_check.py` (`KO_LABELS`, `KO_WORDS`).
- The `WARNING:` lines `dispatch order` prints after its other output are facts for the main session's judgment of the grade, not a gate: the exit code does not change. They appear for implementation orders only and reach the main session as Agent gate context, so the absence of a warning on a plan or exploration order says nothing about its grade; confirm once with a real dispatch after installing that the context arrives. When a tree, branch or worktree failure of `dispatch close` comes from a change that another open order's lane or the main session's own merge made, sort it and confirm it with `--sorted <key>,... --reason <text>` (a key is a branch name, a worktree path, `<tree>:<path>` or a tree; a records folder failure and a tree that cannot be checked are never confirmed). A `close: other open order <name>` line is a note, not a failure.

## Enforcement
devenv's Agent gate (`hook_agent.py`, PreToolUse on `Agent`) enforces principle 2 wherever this rule's group is installed, in every session and in subagents: a call without `model` or `effort` is refused (`statusline-setup` and `fork` are exempt), and so is a call whose values differ from those its definition pins. A fork without the `FORK_REASON: conversation-context` line is refused. It also enforces principle 5's naming: a `name` on a type whose definition does not pin both model and effort is refused, and so is a name that is not `<task>-<model>-<effort>` or whose tokens are not the pinned values. A call of `executor-max` without one `- Upgrade basis: <number>` line in its prompt is refused (the definition's `devenv-requires-line` key asks the gate for that line). A call the gate cannot judge is refused with the reason, not let through. The other principles are a convention the model keeps.
