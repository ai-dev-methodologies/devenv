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
   - Adversarial judgment, batch audits, money, permissions, concurrency, security → `opus`. The second adversarial lane `judge-max` (fable·xhigh) is used only for changes that meet upgrade criterion ① and for ADR, release-gate, legal, money, permission and security verdicts
   - Final release-gate verdict → `fable` (first-pass evidence gathering may use opus)
   - When fable is not available, change the judge-max definition to `model: opus` and `effort: xhigh`, so a call that states the pin states those values, and use opus·xhigh wherever these rules name fable.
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

## Enforcement
devenv's Agent gate (`hook_agent.py`, PreToolUse on `Agent`) enforces principle 2 wherever this rule's group is installed, in every session and in subagents: a call without `model` or `effort` is refused (`statusline-setup` and `fork` are exempt), and so is a call whose values differ from those its definition pins. A fork without the `FORK_REASON: conversation-context` line is refused. It also enforces principle 5's naming: a `name` on a type whose definition does not pin both model and effort is refused, and so is a name that is not `<task>-<model>-<effort>` or whose tokens are not the pinned values. A call of `executor-max` without one `- Upgrade basis: <number>` line in its prompt is refused (the definition's `devenv-requires-line` key asks the gate for that line). A call the gate cannot judge is refused with the reason, not let through. The other principles are a convention the model keeps.
