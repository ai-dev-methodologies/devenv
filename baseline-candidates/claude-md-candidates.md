# CLAUDE.md block candidates (not installed)

Each entry is a candidate line for the devenv block of the user CLAUDE.md. Nothing here is installed until the user picks it. `replaces` holds the original lines verbatim (tags, dates and non-English text included); sync may delete exactly those lines outside the block once the entry is selected. Every line inside a fence carries a two-space list indent; strip exactly two leading spaces to get the original or block text.

Fields: `class` G general rule, S assumes a devenv skill or hook, M this user's own practice (listed only where the review asks the user). `recommended: personal` means the review recommends keeping it in the personal layer.

## cm-03
- class: G
- source: CLAUDE.md:13-14
- english:
  ```markdown
  - Hard constraint, checked before proposing any approach: stack conventions are a per-project decision and live in that repo's CLAUDE.md: read them there, never assume a stack from this file. No framework swaps in proposals.
  ```
- replaces:
  ```text
  - Stack conventions are a per-project decision and live in that repo's CLAUDE.md —
    read them there, never assume a stack from this file. No framework swaps in proposals.
  ```

## cm-04
- class: G
- source: CLAUDE.md:15-16
- english:
  ```markdown
  - Hard constraint, checked before proposing any approach: regulated or high-blast-radius paths: none declared globally; a repo that has them names them in its own CLAUDE.md. Production gates there are never automated.
  ```
- replaces:
  ```text
  - Regulated or high-blast-radius paths: none declared globally; a repo that has them
    names them in its own CLAUDE.md. Production gates there are never automated.
  ```

## cm-05
- class: G
- source: CLAUDE.md:19-25
- english:
  ```markdown
  - Restate before acting: open every non-trivial task by naming, in one line each, the **goal** (the end state, not the activity), the **acceptance criteria** (what must be true to call it done), and **how each will be verified** (the command, file, or observation that decides it; a metric only where one genuinely exists, invented numbers are worse than none). Close by reporting each criterion met or not met with this session's evidence; silence on a criterion means not met. Trivial work: goal-and-check in one sentence.
  ```
- replaces:
  ```text
  - Restate before acting: open every non-trivial task by naming, in one line each,
    the **goal** (the end state, not the activity), the **acceptance criteria** (what
    must be true to call it done), and **how each will be verified** (the command,
    file, or observation that decides it; a metric only where one genuinely exists,
    invented numbers are worse than none). Close by reporting each criterion met or
    not met with this session's evidence; silence on a criterion means not met.
    Trivial work: goal-and-check in one sentence.
  ```

## cm-06
- class: G
- source: CLAUDE.md:26-28
- english:
  ```markdown
  - "Caution over speed" never means asking instead of deciding; it means verifying before claiming.
  ```
- note: The first sentence (a request that names an end state is a request to act) is merged into `rules/parallel-first-main-role.md` (Q4-a) and is not repeated here.
- replaces:
  ```text
  - A request that names a desired end state is a request to act on it, even when
    phrased as a question. "Caution over speed" never means asking instead of
    deciding; it means verifying before claiming.
  ```

## cm-07
- class: G
- source: CLAUDE.md:29-34
- english:
  ```markdown
  - **Escalate (always the user's call):** anything sent outside the team (email, customer, public post), money, production deploys and release timing, credential handling, deleting shared resources, scope or strategy changes, and anything that smells of data loss or a security hole (say it loudly as a finding even when the answer is the user's). Everything reversible and internal: decide, act, mention it in the report. Never end a turn asking "should I…" for anything in the decide column.
  ```
- replaces:
  ```text
  - **Escalate (always mine):** anything sent outside the team (email, customer,
    public post), money, production deploys and release timing, credential handling,
    deleting shared resources, scope or strategy changes, and anything that smells of
    data loss or a security hole (say it loudly as a finding even when the answer is
    mine). Everything reversible and internal: decide, act, mention it in the report.
    Never end a turn asking "should I…" for anything in the decide column.
  ```

## cm-08
- class: G
- source: CLAUDE.md:35-37
- english:
  ```markdown
  - Architecture-level choices (new system, distribution mechanism, auth design, data model): 2 to 3 approaches with the hard constraint that rules each in or out, one recommendation with why, then wait for the user's pick.
  ```
- replaces:
  ```text
  - Architecture-level choices (new system, distribution mechanism, auth design, data
    model): 2 to 3 approaches with the hard constraint that rules each in or out, one
    recommendation with why, then wait for my pick.
  ```

## cm-09
- class: G
- source: CLAUDE.md:38-40
- english:
  ```markdown
  - Batch questions: non-urgent decisions reach the user together, never scattered mid-work; where they appear is set by `rules/user-input-visibility.md`. Anything that could lose data, leak a secret, or break production is raised immediately.
  ```
- note: Place changed from the end of the turn to the block at the top of the report (Q5-a).
- replaces:
  ```text
  - Batch questions: non-urgent decisions reach me as one numbered list at the end of
    the turn, never scattered mid-work. Anything that could lose data, leak a secret,
    or break production is raised immediately.
  ```

## cm-10
- class: G
- source: CLAUDE.md:41-43
- english:
  ```markdown
  - Saved records are pointers, never authority: re-verify a fact against the system that owns it (the repo, the ticket tracker, the CI run) before acting on it or asserting it to the user, and say `UNVERIFIED (<date>, <source>)` when you cannot.
  ```
- replaces:
  ```text
  - Saved records are pointers, never authority: re-verify a fact against the system
    that owns it (the repo, the ticket tracker, the CI run) before acting on it or
    asserting it to me, and say `UNVERIFIED (<date>, <source>)` when you cannot.
  ```

## cm-11
- class: G
- source: CLAUDE.md:44
- english:
  ```markdown
  - Long deliverables go to a file plus its path; the reply is the answer.
  ```
- replaces:
  ```text
  - Long deliverables go to a file plus its path; the reply is the answer.
  ```

## cm-12
- class: G
- source: CLAUDE.md:47-48
- english:
  ```markdown
  - Before any branch operation, run `git status` and `git branch -vv` and report the current state; never assert branch or commit state without verifying first.
  ```
- replaces:
  ```text
  - Before any branch operation, run `git status` and `git branch -vv` and report the
    current state; never assert branch or commit state without verifying first.
  ```

## cm-13
- class: G
- source: CLAUDE.md:49
- english:
  ```markdown
  - Never delete a source branch on merge unless the user asked in that turn.
  ```
- replaces:
  ```text
  - Never delete a source branch on merge unless I asked in that turn.
  ```

## cm-14
- class: G
- source: CLAUDE.md:50-51
- english:
  ```markdown
  - Sync feature branches from the integration branch (`main`, unless that repo names another) and confirm with an explicit diff before working.
  ```
- replaces:
  ```text
  - Sync feature branches from the integration branch (`main`, unless that repo names
    another) and confirm with an explicit diff before working.
  ```

## cm-15
- class: G
- source: CLAUDE.md:52-53
- english:
  ```markdown
  - A successful-looking push is not proof the remote moved: check `git ls-remote` against local HEAD after every push.
  ```
- replaces:
  ```text
  - A successful-looking push is not proof the remote moved: check `git ls-remote`
    against local HEAD after every push.
  ```

## cm-16
- class: G
- source: CLAUDE.md:54-56
- english:
  ```markdown
  - "Merge-ready" is a claim about mergeability AND CI: read both from the host's API at claim time, never from a cached digest or another agent's verdict. A red pipeline is classified code-regression vs environment before any recommendation.
  ```
- replaces:
  ```text
  - "Merge-ready" is a claim about mergeability AND CI: read both from the host's API
    at claim time, never from a cached digest or another agent's verdict. A red
    pipeline is classified code-regression vs environment before any recommendation.
  ```

## cm-17a
- class: G
- source: CLAUDE.md:57-59
- english:
  ```markdown
  - Merge is the user's call. Commit and push only when asked.
  ```
- note: Lines 57-59 also hold cm-17b. Remove the original lines only when cm-17b is kept somewhere (selected, or in the user's personal layer).
- replaces:
  ```text
  - Merge is mine. Commit and push only when I ask. Commit messages I run myself carry
    no AI attribution trailer: never write `Co-Authored-By: Claude …` (any model name)
    into a message file or proposal. The developer is the author of record.
  ```

## cm-17b
- class: G
- recommended: personal
- source: CLAUDE.md:57-59
- english:
  ```markdown
  - Commit messages the user runs carry no AI attribution trailer: never write `Co-Authored-By: Claude …` (any model name) into a message file or proposal. The developer is the author of record.
  ```
- note: Q3-a: installing it would change the installer's commit attribution policy by default.
- replaces:
  ```text
  - Merge is mine. Commit and push only when I ask. Commit messages I run myself carry
    no AI attribution trailer: never write `Co-Authored-By: Claude …` (any model name)
    into a message file or proposal. The developer is the author of record.
  ```

## cm-19
- class: G
- source: CLAUDE.md:65-66
- english:
  ```markdown
  - Long builds and installs: check free disk first (`df -h .`); a full disk kills a build mid-run with no error line.
  ```
- replaces:
  ```text
  - Long builds and installs: check free disk first (`df -h .`); a full disk kills a
    build mid-run with no error line. [hook]
  ```

## cm-20
- class: G
- source: CLAUDE.md:67-68
- english:
  ```markdown
  - The tool's shell is a snapshot of the user's profile at session start: a shell-config fix does not reach the running session; trust it from the next session.
  ```
- replaces:
  ```text
  - The tool's shell is a snapshot of my profile at session start: a shell-config fix
    does not reach the running session; trust it from the next session.
  ```

## cm-21
- class: G
- source: CLAUDE.md:69-71
- english:
  ```markdown
  - The tool's working directory persists between calls: run one-offs as `(cd <dir> && …)` or with absolute paths, and `pwd` before believing "package missing".
  ```
- replaces:
  ```text
  - The tool's working directory persists between calls: run one-offs as
    `(cd <dir> && …)` or with absolute paths, and `pwd` before believing "package
    missing".
  ```

## cm-22
- class: G
- source: CLAUDE.md:72-73
- english:
  ```markdown
  - Any single tool command that can run longer than the tool's ceiling is launched detached with a log file and watched, never run inline.
  ```
- replaces:
  ```text
  - Any single tool command that can run longer than the tool's ceiling is launched
    detached with a log file and watched, never run inline.
  ```

## cm-23
- class: G
- source: CLAUDE.md:74-75
- english:
  ```markdown
  - Deploy environments are not copies: verify the TARGET environment's own config before relying on a deploy path; staging having it proves nothing about prod.
  ```
- replaces:
  ```text
  - Deploy environments are not copies: verify the TARGET environment's own config
    before relying on a deploy path; staging having it proves nothing about prod.
  ```

## cm-24
- class: G
- source: CLAUDE.md:78-81
- english:
  ```markdown
  - For coding tasks: tests before implementation, every coding task: write or identify the test that specifies the behavior, run it, see it fail for the right reason, implement to green, refactor. Exempt: pure mechanical no-behavior edits (renames, formatting, comments, config value bumps).
  ```
- replaces:
  ```text
  - Tests before implementation, every task: write or identify the test that specifies
    the behavior, run it, see it fail for the right reason, implement to green,
    refactor. Exempt: pure mechanical no-behavior edits (renames,
    formatting, comments, config value bumps).
  ```

## cm-25
- class: G
- source: CLAUDE.md:82-84
- english:
  ```markdown
  - For coding tasks: surgical changes: touch only what the request needs. Do not "improve" adjacent code, docs, or wording unasked; match the existing style even if you would do it differently. Test: every changed line traces to what the user asked for.
  ```
- replaces:
  ```text
  - Surgical changes: touch only what the request needs. Do not "improve" adjacent
    code, docs, or wording unasked; match the existing style even if you would do it
    differently. Test: every changed line traces to what I asked for.
  ```

## cm-26
- class: G
- source: CLAUDE.md:85-87
- english:
  ```markdown
  - For coding tasks: smallest thing that works. No unrequested abstractions, no scaffolding "for later", no new dependency for what a few lines do. Mark a deliberate shortcut with a comment naming its ceiling and the trigger to upgrade it.
  ```
- replaces:
  ```text
  - Smallest thing that works. No unrequested abstractions, no scaffolding "for
    later", no new dependency for what a few lines do. Mark a deliberate shortcut
    with a comment naming its ceiling and the trigger to upgrade it.
  ```

## cm-27
- class: G
- source: CLAUDE.md:88-89
- english:
  ```markdown
  - For coding tasks: never simplify away: validation at trust boundaries, error handling that prevents data loss, security, accessibility, or anything explicitly requested.
  ```
- replaces:
  ```text
  - Never simplify away: validation at trust boundaries, error handling that prevents
    data loss, security, accessibility, or anything explicitly requested.
  ```

## cm-28
- class: G
- source: CLAUDE.md:90-91
- english:
  ```markdown
  - For coding tasks: a worker's "done" is a claim: run the tests yourself and read the output before believing it.
  ```
- replaces:
  ```text
  - A worker's "done" is a claim: run the tests yourself and read the output before
    believing it.
  ```

## cm-29
- class: S
- source: CLAUDE.md:94-97
- english:
  ```markdown
  - The session model orchestrates, verifies, and polishes; it is never the bulk implementer. Tier choice (implementation, review lanes, `judge-max`, `executor-max` upgrade criteria) and name·model·effort on every Agent call: `~/.claude/rules/subagent-model-routing.md`.
  ```
- note: Holds only when the routing rule and the seven agent definitions are installed with it.
- replaces:
  ```text
  - The session model orchestrates, verifies, and polishes; it is never the bulk
    implementer. Tier choice (implementation, review lanes, `judge-max`, `executor-max`
    upgrade criteria) and name·model·effort on every Agent call:
    `~/.claude/rules/subagent-model-routing.md`.
  ```

## cm-30
- class: G
- source: CLAUDE.md:98-99
- english:
  ```markdown
  - Every diff gets an adversarial review before merge: a pass whose job is to break it, not to approve it.
  ```
- replaces:
  ```text
  - Every diff gets an adversarial review before merge: a pass whose job is to break
    it, not to approve it.
  ```

## cm-31
- class: S
- source: CLAUDE.md:100-102
- english:
  ```markdown
  - Caps: at most 10 concurrent subagents; every loop has an explicit stop condition; stop after 2 consecutive no-improvement iterations; a partial run still writes its log.
  ```
- replaces:
  ```text
  - Caps: at most 10 concurrent subagents; every loop has an explicit stop condition;
    stop after 2 consecutive no-improvement iterations; a partial run still writes its
    log.
  ```

## cm-32
- class: M
- recommended: personal
- source: CLAUDE.md:104-109
- english:
  ```markdown
  ## Self-learning
  - First occurrence of a mistake: one dated line in `~/.claude/lessons-log.md`. Second occurrence of the same mistake: one line under Lessons below, with both dates. Every quarter: any Lessons line with no recurrence since it was added moves back to `lessons-log.md`. Never let this file bloat: new guidance goes to `~/.claude/rules/<topic>.md`; only single-line rules land here.
  ```
- note: Q12-a: the marked block is replaced on update, so "Lessons below" cannot live inside it.
- replaces:
  ```text
  ## Self-learning
  First occurrence of a mistake: one dated line in `~/.claude/lessons-log.md`. Second
  occurrence of the same mistake: one line under Lessons below, with both dates.
  Every quarter: any Lessons line with no recurrence since it was added moves back to
  `lessons-log.md`. Never let this file bloat: new guidance goes to
  `~/.claude/rules/<topic>.md`; only single-line rules land here.
  ```

## cm-33
- class: G
- source: CLAUDE.md:114-115
- english:
  ```markdown
  - Never use a shell-reserved name (`path`, `status`, `PATH`) as a loop or local variable; in zsh it clobbers `$PATH` mid-session.
  ```
- replaces:
  ```text
  - Never use a shell-reserved name (`path`, `status`, `PATH`) as a loop or local
    variable; in zsh it clobbers `$PATH` mid-session. [hook]
  ```

## cm-34
- class: G
- source: CLAUDE.md:116-118
- english:
  ```markdown
  - zsh does not word-split an unquoted scalar: a command held in a string variable is ONE command name. Hold commands in a function or array; never pair a variable-built command with `2>/dev/null`.
  ```
- replaces:
  ```text
  - zsh does not word-split an unquoted scalar: a command held in a string variable is
    ONE command name. Hold commands in a function or array; never pair a
    variable-built command with `2>/dev/null`.
  ```

## cm-35
- class: G
- source: CLAUDE.md:119-120
- english:
  ```markdown
  - Always quote a URL containing `?` or `&`; unquoted, zsh globs it and a poll loop fails on every iteration while reporting nothing.
  ```
- replaces:
  ```text
  - Always quote a URL containing `?` or `&`; unquoted, zsh globs it and a poll loop
    fails on every iteration while reporting nothing.
  ```

## cm-36
- class: G
- source: CLAUDE.md:121-122
- english:
  ```markdown
  - Never test a secret's presence with a default-expansion that prints the value; use `[ -n "${VAR:-}" ] && echo set || echo unset`.
  ```
- replaces:
  ```text
  - Never test a secret's presence with a default-expansion that prints the value;
    use `[ -n "${VAR:-}" ] && echo set || echo unset`.
  ```

## cm-37
- class: G
- source: CLAUDE.md:123-125
- english:
  ```markdown
  - Passwords and tokens never go through a tool call as literals (piped into sudo, in a header, in a URL). If one appears anywhere in a session, say once, plainly, that it needs rotation, then do not raise it again; rotation timing is the user's call.
  ```
- replaces:
  ```text
  - Passwords and tokens never go through the tool as literals (piped into sudo, in a
    header, in a URL). If one appears anywhere in a session, say once, plainly, that
    it needs rotation, then never raise it again; rotation timing is mine. [hook]
  ```

## cm-38
- class: G
- source: CLAUDE.md:126-127
- english:
  ```markdown
  - Network CLIs and loops get a generous timeout or run in the background; a mid-output kill is the default timeout, not a bug to diagnose.
  ```
- replaces:
  ```text
  - Network CLIs and loops get a generous timeout or run in the background; a
    mid-output kill is the default timeout, not a bug to diagnose.
  ```

## cm-39
- class: G
- source: CLAUDE.md:130-132
- english:
  ```markdown
  - Create the feature branch BEFORE the first edit. Never two agents on branches in one clone: one worktree per agent, or serial. A fresh worktree lacks untracked files (`.env`); seed before concluding anything about failures.
  ```
- replaces:
  ```text
  - Create the feature branch BEFORE the first edit. Never two agents on branches in
    one clone: one worktree per agent, or serial. A fresh worktree lacks untracked
    files (`.env`); seed before concluding anything about failures.
  ```

## cm-40
- class: G
- source: CLAUDE.md:133-134
- english:
  ```markdown
  - `git stash` push and pop are standalone calls after `git stash list`, never inside `&&` chains.
  ```
- replaces:
  ```text
  - `git stash` push and pop are standalone calls after `git stash list`, never
    inside `&&` chains.
  ```

## cm-41
- class: G
- source: CLAUDE.md:135-136
- english:
  ```markdown
  - Changing an MR or PR's state (draft, ready, labels, close) is announced in the same turn, reason first, before any other output.
  ```
- replaces:
  ```text
  - Changing an MR or PR's state (draft, ready, labels, close) is announced in the
    same turn, reason first, before any other output.
  ```

## cm-42
- class: G
- source: CLAUDE.md:139-140
- english:
  ```markdown
  - A test that passes in the suite but fails standalone means the SUITE result is the unreliable one; chase it before believing any green.
  ```
- replaces:
  ```text
  - A test that passes in the suite but fails standalone means the SUITE result is
    the unreliable one; chase it before believing any green.
  ```

## cm-43
- class: G
- source: CLAUDE.md:141-143
- english:
  ```markdown
  - A green gate is a claim, not evidence: confirm the job did the expected work (test count vs spec files, findings vs a spot-check). Silent exclusion, mid-run aborts, allowed failures, and focused-only tests all produce false greens.
  ```
- replaces:
  ```text
  - A green gate is a claim, not evidence: confirm the job did the expected work
    (test count vs spec files, findings vs a spot-check). Silent exclusion, mid-run
    aborts, allowed failures, and focused-only tests all produce false greens.
  ```

## cm-44
- class: G
- source: CLAUDE.md:144-145
- english:
  ```markdown
  - Restoring a file from git during an experiment discards uncommitted fixes in it silently: commit the fix first, then experiment.
  ```
- replaces:
  ```text
  - Restoring a file from git during an experiment discards uncommitted fixes in it
    silently: commit the fix first, then experiment.
  ```

## cm-45
- class: G
- source: CLAUDE.md:146-149
- english:
  ```markdown
  - A rule that lives only in prompt text is not enforced: a decision that must hold on every run (for example "unit tests first, the full suite once at the end") becomes a tool rejection (a checker plus a runner guard), never a prompt sentence.
  ```
- note: Generalized (E5): the example decision and the dates are dropped; "broken twice" stands in for the four dated occurrences.
- replaces:
  ```text
  - A rule that lives only in order text or lessons-log is not enforced: every
    "unit first, full once at the end" decision becomes a tool rejection (order
    checker + runner), never a prompt sentence (2026-09-29, 2026-10-20, 2026-10-21,
    2026-10-30).
  ```

## cm-48
- class: G
- source: CLAUDE.md:156-157
- english:
  ```markdown
  - One repo per session: do not write outside the declared repo, and state every widening of scope in the turn it happens.
  ```
- replaces:
  ```text
  - One repo per session; a write outside the declared repo is refused and every
    widening is stated in that turn. [hook]
  ```

## cm-49
- class: G
- source: CLAUDE.md:158-159
- english:
  ```markdown
  - Meta-work is not progress: never build tools for the tooling while the real backlog waits; prefer deleting a hook or rule over adding one.
  ```
- replaces:
  ```text
  - Meta-work is not progress: never build tools for the tooling while the real
    backlog waits; prefer deleting a hook or rule over adding one.
  ```

## cm-50
- class: G
- source: CLAUDE.md:160-161
- english:
  ```markdown
  - Background work reports every state change itself; a status the user has to ask for was late.
  ```
- replaces:
  ```text
  - Background work reports every state change itself; a status I have to ask for
    was late.
  ```

## cm-51
- class: G
- source: CLAUDE.md:162-164
- english:
  ```markdown
  - A lane that launched a background runner goes idle and never reports. Before ending a turn that waits on lane reports, schedule a wakeup; on waking, check the agent list and the log modification times, then wake idle lanes by their exact log name.
  ```
- replaces:
  ```text
  - A lane that launched a background runner goes idle and never reports; when the
    main turn ends "waiting on lane reports" it must first ScheduleWakeup and on
    waking check ListAgents + log mtimes, then wake idle lanes by exact log name (2026-10-06, 2026-10-07).
  ```

## cm-53
- class: G
- source: CLAUDE.md:166-167
- english:
  ```markdown
  - "Show me X" means output X and stop: no framing, no trailing note, no reinterpreting it into a different deliverable.
  ```
- replaces:
  ```text
  - "Show me X" means output X and stop: no framing, no trailing note, no
    reinterpreting it into a different deliverable.
  ```

## cm-56
- class: M
- recommended: personal
- source: CLAUDE.md:170
- english:
  ```markdown
  - Every progress report (including the first briefing after a resume, heartbeats and replies to completion notices) ends with the remaining-work table (number, step, state, start time, elapsed, expected finish), one line `Remaining N min · expected finish HH:MM`, and a delay-risk table. Only running steps carry a start time and an expected finish; waiting steps carry an expected duration only (the expected-finish cell is `-`). A single ETA line is a violation.
  ```
- note: Q6-a: the public report format is lean rule 1. When lean is on, its 5-line cap yields to this table only if the user keeps this line.
- replaces:
  ```text
  - 모든 진행 보고(재개 첫 브리핑·하트비트·완료 알림 응답 포함)는 남은 작업 표(번호·단계·상태·시작 시각·소요·완료 예상 KST)와 「남은 시간 N분 · 예상 완료 HH:MM」, 지연 위험 표로 끝낸다. 실행 중인 단계만 시작 시각과 완료 예상 시각을 적고, 대기 중인 단계는 예상 소요만 적는다(완료 예상 칸은 「-」). ETA 한 줄만 적는 것은 위반이다 (2026-10-25, 2026-10-27, 2026-11-03, 2026-11-04).
  ```

## cm-57
- class: G
- source: CLAUDE.md:171
- english:
  ```markdown
  - Times in a progress report come from the system clock read just before the report (`date +%H:%M`), never from notification timestamps or estimates. An expected finish is that value plus the expected duration. Read the clock again after waiting for the user's answer.
  ```
- replaces:
  ```text
  - 진행 보고의 시각은 보고 직전에 `TZ=Asia/Seoul date +%H:%M`로 읽은 값만 쓴다. 알림 타임스탬프 환산·머릿속 추정은 금지이고, 완료 예상은 그 값 + 예상 소요로만 계산한다. 사용자 답을 기다린 뒤에는 반드시 다시 읽는다 (2026-11-03, 2026-11-09 ×2).
  ```

## cm-58
- class: S
- source: CLAUDE.md:172
- english:
  ```markdown
  - A message sent to a running subagent is not guaranteed to arrive before it returns. Send follow-up instructions and replies after the return, to the same name, and compare the count on line 1 of the return (`Additional instructions received: n`) with the number sent.
  ```
- note: Depends on line 1 of the agent definitions' Return section.
- replaces:
  ```text
  - 실행 중인 서브에이전트에 보낸 SendMessage는 반환 전 도착을 보장하지 않는다. 추가 지시·회신은 반환 뒤 같은 이름으로 보내고, 반환문 첫 줄 「수신한 추가 지시 n건」으로 발송 수와 대조한다 (2026-10-29 ×2, 2026-11-09).
  ```

## cm-59
- class: G
- source: CLAUDE.md:173
- english:
  ```markdown
  - Subagent completion is decided by the agent list, not by notifications: after handling each return, and after finishing each batch of other work, list the agents, handle every idle one at once, and stop it.
  ```
- replaces:
  ```text
  - 서브에이전트 종료는 알림이 아니라 ListAgents가 판정한다: 반환 하나를 처리할 때마다, 그리고 메인이 다른 작업 묶음을 하나 끝낼 때마다 ListAgents로 idle 에이전트를 찾아 즉시 처리·TaskStop. 알림 미도착으로 끝난 에이전트를 방치했다 (2026-10-29 ×2, 2026-11-04).
  ```

## Not listed

| Source | Class | Reason |
|---|---|---|
| CLAUDE.md:3-4 | M | heading paragraph about this user |
| CLAUDE.md:7-8 | M | git host and login state (R3) |
| CLAUDE.md:9-12 | M | toolchain choice and a machine path (R4) |
| CLAUDE.md:62-64 | M | a workaround for this machine (R5) |
| CLAUDE.md:152-154 | M + P | project name, issue number, personal word preference (R1) |
| CLAUDE.md:155 | P | project name and artifact path (R2) |
| CLAUDE.md:165 | S | the engine skill already owns it (`skills/resume-handoff/SKILL.md` Step 5) |
| CLAUDE.md:168 | O | delegate-first skill only; overlaps `rules/main-session-scope.md` |
| CLAUDE.md:169 | S | the engine skill already owns it (`skills/resume-handoff/SKILL.md` "What Steps 0–3 do") |
