<!--
devenv baseline block items: the lines /devenv:setup offers for the block that scripts/baseline_sync.py
writes into ~/.claude/CLAUDE.md between the HTML comment markers DEVENV:START version=<version> and
DEVENV:END. Only the items the user chooses go into the block, grouped under one `## <section>` title per
section in the order below; every write replaces the whole block.

One entry per item:
  id: <lower-case id>          names the item (`--select id,id,...` chooses items)
  section: <section title>     the title the item is grouped under in the block
  text: <the line as written>  exactly one per entry

Lines starting with `#`, blank lines and comments are ignored.
-->

id: cm-03
section: Hard constraints (check every proposed approach against these BEFORE proposing it)
text: - Hard constraint, checked before proposing any approach: stack conventions are a per-project decision and live in that repo's CLAUDE.md: read them there, never assume a stack from this file. No framework swaps in proposals.

id: cm-04
section: Hard constraints (check every proposed approach against these BEFORE proposing it)
text: - Hard constraint, checked before proposing any approach: regulated or high-blast-radius paths: none declared globally; a repo that has them names them in its own CLAUDE.md. Production gates there are never automated.

id: cm-05
section: Operating rules
text: - Restate before acting: open every non-trivial task by naming, in one line each, the **goal** (the end state, not the activity), the **acceptance criteria** (what must be true to call it done), and **how each will be verified** (the command, file, or observation that decides it; a metric only where one genuinely exists, invented numbers are worse than none). Close by reporting each criterion met or not met with this session's evidence; silence on a criterion means not met. Trivial work: goal-and-check in one sentence.

id: cm-06
section: Operating rules
text: - "Caution over speed" never means asking instead of deciding; it means verifying before claiming.

id: cm-07
section: Operating rules
text: - **Escalate (always the user's call):** anything sent outside the team (email, customer, public post), money, production deploys and release timing, credential handling, deleting shared resources, scope or strategy changes, and anything that smells of data loss or a security hole (say it loudly as a finding even when the answer is the user's). Everything reversible and internal: decide, act, mention it in the report. Never end a turn asking "should I…" for anything in the decide column.

id: cm-08
section: Operating rules
text: - Architecture-level choices (new system, distribution mechanism, auth design, data model): 2 to 3 approaches with the hard constraint that rules each in or out, one recommendation with why, then wait for the user's pick.

id: cm-09
section: Operating rules
text: - Batch questions: non-urgent decisions reach the user together, never scattered mid-work; where they appear is set by `rules/user-input-visibility.md`. Anything that could lose data, leak a secret, or break production is raised immediately.

id: cm-10
section: Operating rules
text: - Saved records are pointers, never authority: re-verify a fact against the system that owns it (the repo, the ticket tracker, the CI run) before acting on it or asserting it to the user, and say `UNVERIFIED (<date>, <source>)` when you cannot.

id: cm-11
section: Operating rules
text: - Long deliverables go to a file plus its path; the reply is the answer.

id: cm-12
section: Git hygiene
text: - Before any branch operation, run `git status` and `git branch -vv` and report the current state; never assert branch or commit state without verifying first.

id: cm-13
section: Git hygiene
text: - Never delete a source branch on merge unless the user asked in that turn.

id: cm-14
section: Git hygiene
text: - Sync feature branches from the integration branch (`main`, unless that repo names another) and confirm with an explicit diff before working.

id: cm-15
section: Git hygiene
text: - A successful-looking push is not proof the remote moved: check `git ls-remote` against local HEAD after every push.

id: cm-16
section: Git hygiene
text: - "Merge-ready" is a claim about mergeability AND CI: read both from the host's API at claim time, never from a cached digest or another agent's verdict. A red pipeline is classified code-regression vs environment before any recommendation.

id: cm-17a
section: Git hygiene
text: - Merge is the user's call. Commit and push only when asked.

id: cm-17b
section: Git hygiene
text: - Commit messages the user runs carry no AI attribution trailer: never write `Co-Authored-By: Claude …` (any model name) into a message file or proposal. The developer is the author of record.

id: cm-19
section: Environment preflight
text: - Long builds and installs: check free disk first (`df -h .`); a full disk kills a build mid-run with no error line.

id: cm-20
section: Environment preflight
text: - The tool's shell is a snapshot of the user's profile at session start: a shell-config fix does not reach the running session; trust it from the next session.

id: cm-21
section: Environment preflight
text: - The tool's working directory persists between calls: run one-offs as `(cd <dir> && …)` or with absolute paths, and `pwd` before believing "package missing".

id: cm-22
section: Environment preflight
text: - Any single tool command that can run longer than the tool's ceiling is launched detached with a log file and watched, never run inline.

id: cm-23
section: Environment preflight
text: - Deploy environments are not copies: verify the TARGET environment's own config before relying on a deploy path; staging having it proves nothing about prod.

id: cm-24
section: Coding guidelines (coding tasks only)
text: - For coding tasks: tests before implementation, every coding task: write or identify the test that specifies the behavior, run it, see it fail for the right reason, implement to green, refactor. Exempt: pure mechanical no-behavior edits (renames, formatting, comments, config value bumps).

id: cm-25
section: Coding guidelines (coding tasks only)
text: - For coding tasks: surgical changes: touch only what the request needs. Do not "improve" adjacent code, docs, or wording unasked; match the existing style even if you would do it differently. Test: every changed line traces to what the user asked for.

id: cm-26
section: Coding guidelines (coding tasks only)
text: - For coding tasks: smallest thing that works. No unrequested abstractions, no scaffolding "for later", no new dependency for what a few lines do. Mark a deliberate shortcut with a comment naming its ceiling and the trigger to upgrade it.

id: cm-27
section: Coding guidelines (coding tasks only)
text: - For coding tasks: never simplify away: validation at trust boundaries, error handling that prevents data loss, security, accessibility, or anything explicitly requested.

id: cm-28
section: Coding guidelines (coding tasks only)
text: - For coding tasks: a worker's "done" is a claim: run the tests yourself and read the output before believing it.

id: cm-29
section: Delegation
text: - The session model orchestrates, verifies, and polishes; it is never the bulk implementer. Tier choice (implementation, review lanes, `judge-max`, `executor-max` upgrade criteria) and name·model·effort on every Agent call: `~/.claude/rules/subagent-model-routing.md`.

id: cm-30
section: Delegation
text: - Every diff gets an adversarial review before merge: a pass whose job is to break it, not to approve it.

id: cm-31
section: Delegation
text: - Caps: at most 10 concurrent subagents; every loop has an explicit stop condition; stop after 2 consecutive no-improvement iterations; a partial run still writes its log.

id: cm-32
section: Self-learning
text: - First occurrence of a mistake: one dated line in `~/.claude/lessons-log.md`. Second occurrence of the same mistake: one line under Lessons below, with both dates. Every quarter: any Lessons line with no recurrence since it was added moves back to `lessons-log.md`. Never let this file bloat: new guidance goes to `~/.claude/rules/<topic>.md`; only single-line rules land here.

id: cm-33
section: Lessons: Shell
text: - Never use a shell-reserved name (`path`, `status`, `PATH`) as a loop or local variable; in zsh it clobbers `$PATH` mid-session.

id: cm-34
section: Lessons: Shell
text: - zsh does not word-split an unquoted scalar: a command held in a string variable is ONE command name. Hold commands in a function or array; never pair a variable-built command with `2>/dev/null`.

id: cm-35
section: Lessons: Shell
text: - Always quote a URL containing `?` or `&`; unquoted, zsh globs it and a poll loop fails on every iteration while reporting nothing.

id: cm-36
section: Lessons: Shell
text: - Never test a secret's presence with a default-expansion that prints the value; use `[ -n "${VAR:-}" ] && echo set || echo unset`.

id: cm-37
section: Lessons: Shell
text: - Passwords and tokens never go through a tool call as literals (piped into sudo, in a header, in a URL). If one appears anywhere in a session, say once, plainly, that it needs rotation, then do not raise it again; rotation timing is the user's call.

id: cm-38
section: Lessons: Shell
text: - Network CLIs and loops get a generous timeout or run in the background; a mid-output kill is the default timeout, not a bug to diagnose.

id: cm-39
section: Lessons: Git
text: - Create the feature branch BEFORE the first edit. Never two agents on branches in one clone: one worktree per agent, or serial. A fresh worktree lacks untracked files (`.env`); seed before concluding anything about failures.

id: cm-40
section: Lessons: Git
text: - `git stash` push and pop are standalone calls after `git stash list`, never inside `&&` chains.

id: cm-41
section: Lessons: Git
text: - Changing an MR or PR's state (draft, ready, labels, close) is announced in the same turn, reason first, before any other output.

id: cm-42
section: Lessons: Evidence
text: - A test that passes in the suite but fails standalone means the SUITE result is the unreliable one; chase it before believing any green.

id: cm-43
section: Lessons: Evidence
text: - A green gate is a claim, not evidence: confirm the job did the expected work (test count vs spec files, findings vs a spot-check). Silent exclusion, mid-run aborts, allowed failures, and focused-only tests all produce false greens.

id: cm-44
section: Lessons: Evidence
text: - Restoring a file from git during an experiment discards uncommitted fixes in it silently: commit the fix first, then experiment.

id: cm-45
section: Lessons: Evidence
text: - A rule that lives only in prompt text is not enforced: a decision that must hold on every run (for example "unit tests first, the full suite once at the end") becomes a tool rejection (a checker plus a runner guard), never a prompt sentence.

id: cm-48
section: Lessons: Scope
text: - One repo per session: do not write outside the declared repo, and state every widening of scope in the turn it happens.

id: cm-49
section: Lessons: Scope
text: - Meta-work is not progress: never build tools for the tooling while the real backlog waits; prefer deleting a hook or rule over adding one.

id: cm-50
section: Lessons: Scope
text: - Background work reports every state change itself; a status the user has to ask for was late.

id: cm-51
section: Lessons: Scope
text: - A lane that launched a background runner goes idle and never reports. Before ending a turn that waits on lane reports, schedule a wakeup; on waking, check the agent list and the log modification times, then wake idle lanes by their exact log name.

id: cm-53
section: Lessons: Scope
text: - "Show me X" means output X and stop: no framing, no trailing note, no reinterpreting it into a different deliverable.

id: cm-56
section: Lessons: Scope
text: - Every progress report (including the first briefing after a resume, heartbeats and replies to completion notices) ends with the remaining-work table (number, step, state, start time, elapsed, expected finish), one line `Remaining N min · expected finish HH:MM`, and a delay-risk table. Only running steps carry a start time and an expected finish; waiting steps carry an expected duration only (the expected-finish cell is `-`). A single ETA line is a violation.

id: cm-57
section: Lessons: Scope
text: - Times in a progress report come from the system clock read just before the report (`date +%H:%M`), never from notification timestamps or estimates. An expected finish is that value plus the expected duration. Read the clock again after waiting for the user's answer.

id: cm-58
section: Lessons: Scope
text: - A message sent to a running subagent is not guaranteed to arrive before it returns. Send follow-up instructions and replies after the return, to the same name, and compare the count on line 1 of the return (`Additional instructions received: n`) with the number sent.

id: cm-59
section: Lessons: Scope
text: - Subagent completion is decided by the agent list, not by notifications: after handling each return, and after finishing each batch of other work, list the agents, handle every idle one at once, and stop it.
