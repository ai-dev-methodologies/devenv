# Handoff step file: gates

Read at Step 5 of SKILL.md when a user message arrived after `/handoff` started or `## Exact Next Step` has a 🔴 step, and at Step 6 when a `[FAIL]` line of the checker names "After Handoff", "Work After Handoff" or "Reviews" (then the ranges the `read step:` lines name, each once). It holds the line forms of those sections, the ready conditions and what follows the report.

## Step 5 After Handoff, Before Handoff, Reviews and next-step order

**After Handoff.** `/handoff` starts the baseline: only user messages that arrive after it count.
Whenever a user message arrives after `/handoff` started, whether typed, queued while a tool ran, or
the answer to a question dialog (for a question-dialog answer, quote the chosen answers: answers to
several questions joined by ` / `, several choices for one question by `, `), append one line to the
`## After Handoff` section at the very end of the file (create the section when it is missing):

```
- 「<user message verbatim>」 → decision: <what changed and how>
```

Write the line even when nothing changed: `→ decision: unchanged`. Copy the message as typed, whole; cut one
over 300 characters to its first 259 characters, `…`, and its last 40. Write `REDACTED` only where the checker's printed line
shows `REDACTED`. If a message holds a secret the checker does not mask, never write the value:
report `not ready — unmaskable secret in a message` and tell the user. This is the only exception
to the "exits 0" rule; never run `/handoff` again to clear it (the baseline would move past that
message). Never rewrite
the body to absorb the decision: when a decision contradicts the body, this section is later and wins.
Append only; do not touch existing lines. When `/handoff` runs again (typed by the user or re-run
through the Skill tool), first add a line for every user message since the previous run that has
none, and carry every existing line over (as is, or folded into the body with its quote); the
baseline then moves, but only when a Write or a `>` redirect rewrites the whole file (an Edit or an append leaves
it where it was).

**Before Handoff.** When `CLAUDE_CODE_SESSION_ID` is a UUID, the checker lists the user messages that
came right before the baseline `/handoff` input (the last 5, counted past earlier `/handoff` inputs) and
that input's arguments, at most 6. Add one line for each to `## Before Handoff`, right before
`## Work After Handoff` or `## After Handoff`, whichever comes first (last in the file when there is neither):

```
- 「<the user's own sentence>」 → reflected: <section title>
- 「<the user's own sentence>」 → unrelated
```

Copy the lines the checker shows. A message that opens with a quote of the assistant's output (a
`'…'` span, a `「…」` span, or lines opening with `>`) is written from the user's own sentence on
when that sentence is 40 characters or more (a shorter one keeps the quote); copying the quote along
on one line also passes. A message of several lines goes on one line. A line quotes the message
whole; one over 300 characters is its first 259 characters, `…`, and its last 40. Everything after the last
`→ ` is the disposition. `reflected: <section title>` names a `## ` section of this file exactly as it is
titled (not Before Handoff or After Handoff). `unrelated` means the message changed nothing in this file;
a few words may follow it. A message that gave an instruction or a decision is never `unrelated`: record
it in Decisions Made, Goal (carried), or Exact Next Step, and name that section. When `/handoff`
runs again, write the section again from the checker's lines for the new `/handoff` input.

**Reviews.** When the checker finds review runs in this session's transcript, `## Reviews` (right
after `## Decisions Made`) holds one row per run, in launch order:

```
- <agent id | runId> · <type> · <final verdict | running> · <adopted or rejected, one line>
```

A review run is an Agent whose `subagent_type`, after its last `:`, contains `review`, `critic`, or
`judge` or equals `architect` or `verifier`, and every Workflow run. The id is the `agentId` or
`runId` of the run's result. The checker shows each missing row as
`- <id> · <type> · <verdict> · <adopted/rejected>`: replace the last two cells. The verdict is the run's
last return, and `running` when it has not returned by the time `/handoff` runs. Never write a
transcript path in a row. An agent's transcript is `subagents/agent-<id>.jsonl` and a Workflow's is
`subagents/workflows/<runId>/`, both under the folder of the `transcript:` path without `.jsonl`.
Rows of earlier sessions are not carried over: keep their conclusions in Decisions Made or
Discarded Hypotheses.

**Next-step order.** When a numbered step of `## Exact Next Step` is a 🔴 user step (the user acts
first), end every later numbered step with `(independent)` when it can start now, or
with `(← n)` (or `(<- n)`) naming the earlier step n it waits for.

## Step 6 ready conditions and after the report

The conditions for `ready` in Step 6:

- The checker above exited 0.
- Every live item in the file names where its result lands (an absolute path that is not under
  `~/.claude/jobs/`) or, for a scheduled item, when it fires, so the next session can judge it
  without this one. In-process subagents and background jobs survive `/clear`; their transcripts
  continue under the new session's directory.
- Nothing decided or designed in this conversation is missing from the file or from a durable
  file the handoff points at.
- Every user message after the last `/handoff` is quoted in `## After Handoff` (the checker tests
  this).
- Every message and argument the checker lists for `## Before Handoff` is there with its
  disposition (the checker tests this).
- Every review run of this session has a row in `## Reviews` (the checker tests this).
- All work after the last `/handoff` is in a Live field or in `## Work After Handoff` (the checker tests
  this).
- No write to the handoff file is still pending (a lane whose result you are about to fold in
  within the next minute: fold it in first, then report).

The final reply and what follows the report in Step 6:

The final reply (the three-line report and the rest of that reply) restates the file only and never
states a plan, a decision, or a next step that differs from it. A plan or decision the file lacks
goes into its body section first (Edit), then the checker runs again; `## After Handoff` holds user
messages only.

Then continue the task that was in progress. A user message that arrives after this report gets one
line in `## After Handoff` (Edit, append only), and the checker runs again. A return, a dispatch or a write
after this report makes the next resume stop with `continue: no (unrecorded work after handoff)` (unless it is given `--c`): add its line
to `## Work After Handoff` (Edit, append only) and run the checker again. If the user later points
out a mistake in the file, append its line to `## After Handoff` with the correction after
`→ decision:`; Edit the body only for a wrong fact (path, id, command), never Write the whole file, and
run the checker again.
