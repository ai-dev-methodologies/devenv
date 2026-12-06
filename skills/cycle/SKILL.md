---
name: cycle
description: Run the default work cycle on a task - one planner run, one critic lane, a revision with no re-review, execution, then one adversarial verify pass that fixes only H findings. Roles map to agent type, model and effort; rules layers may override. User-invoked only.
argument-hint: "<task>"
disable-model-invocation: true
allowed-tools: Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py *), Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/review_exempt.py *), Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/review_rounds.py *), Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/lane_ledger.py *)
---

# Default Work Cycle

The light default way to carry a task (`$ARGUMENTS`) from plan to verified change. The session that
runs this skill is the main session: it plans the order of work, writes the orders, spawns the roles,
reads their returns and judges. The roles do the planning, review and editing.

## Steps

1. **PLAN** - one planner run. The plan names the goal, the acceptance criteria, how each criterion is
   verified (a command, a file or an observation), and the work units with the files each one touches.
2. **CRITIC** - one critic lane reviews the plan and returns findings in the finding format below.
3. **Revise** - the main session revises the plan for the H findings. There is no re-review after the
   revision. The user approves the revised plan (the default approval point) before any execution.
4. **EXECUTE** - one executor per work unit, tests first: the executor writes or names the test that
   specifies the behavior, sees it fail for the right reason, then implements to green.
5. **VERIFY** - one adversarial verify pass over the whole change, whose job is to break it. Only H
   findings become fix work units. M and L findings are recorded and asked about once, together, at
   the end.

## Roles

Engine defaults. Every agent call names model and effort explicitly; none inherits the session's.

| Role | Agent type | Model | Effort | Writes |
|---|---|---|---|---|
| planner | `general-purpose` | `opus` | `high` | the plan file only |
| critic | `general-purpose` | `opus` | `high` | nothing, or the file of the order's `Verdict file:` line |
| executor | `general-purpose` | `sonnet` | `high` | the files of its work unit |
| verifier | `general-purpose` | `opus` | `high` | nothing, or the file of the order's `Verdict file:` line |

A rules layer may replace the agent type, model or effort of any role: `plan-lane` for the planner,
`critic-lanes` for the critic, `grading` for the executor and verifier lanes. A user layer that keeps
its own agent definitions names them there.

## Finding format

Every critic and verifier finding is `{severity, claim, evidence, location}`:

- `severity` is H (blocks the next step), M or L.
- `claim` is one sentence that can be checked.
- `evidence` is the command that was run and its output, or the quoted line and its call path.
- `location` is `path:line` or the plan section.

An H without evidence counts as M and is not fixed. The report keeps it in an `Unsupported H` list,
word for word. The main session applies this when it reads the verdict. A security or data-loss H is
placed at the top of the report, even when it is downgraded.

## Role return rules

Every order carries these rules; the engine default text is below. To keep a critic's or verifier's verdict in a file, the order holds one line `Verdict file: <path>`. It is the same field the baseline's review agent definitions read.

All roles:
- The last message is the deliverable.
- Never end on a message without content.
- Stay within the line limit the order sets.
- Do not run anything in the background; return as soon as the work is done.

Critic and verifier:
- Line 2 is `H n · M n · L n`.
- Every finding has the four fields.
- A return carries at most 10 findings.
- When the order has a line `Verdict file: <path>`, write the whole verdict to that one file (line 1, line 2, every finding with its evidence, then every section the order asks for) and return only line 1, line 2 and the path. Only that field triggers the file; a path elsewhere in the order does not. Create or change no other file.

Executor:
- Return the list of changed files and each verification command with its result.

## Recording each verdict

Every verdict written to a `Verdict file:` is one review round of the target that file names: its key is the file
name without `.md` and without a `-verdict` or `-verdict.r<N>` ending (`plan-review-verdict.md` and
`plan-review-verdict.r2.md` are both `plan-review`). A `.r<N>` ending marks the next round of the same review lane;
a second lane writes its own file name (such as `<key>-second-verdict.md`; `-judge-verdict` is the name of a unit's second judgment, which the Agent gate holds to the project's lane), so it is its own key. As soon as the
verdict is there, and before the next review call with the same `Verdict file:` line, record it:
`devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/review_rounds.py record <toplevel> <verdict file> --py ${user_config.python}`.
It reads `H n · M n · L n` from line 2, counts the round and prints the next step: proceed, a fix pass, one
confirmation round, or the cap. Where the delegation group is installed, the Agent gate refuses a review call while
the verdict at its `Verdict file:` path is not recorded, refuses every next call of a key whose reserved round's verdict
differs from its bytes at the reservation and is not recorded (whatever path or time the call has), and refuses a round
past the `review-rounds` cap without an exemption (see "Review rounds past the cap"). A reservation past the cap does not lapse with time:
record its verdict; if the verdict is lost, write a new verdict with different bytes to that file and record it (it
counts as a round), or the user deletes the running rounds file by hand. A round that never ran is cleared only by
the user deleting its reservation; never write a verdict yourself to clear it. Outside a git repository the rounds
are not counted. The main session records the
rounds: the evidence guard refuses `review record` from a subagent and any direct change to the ledger or its
kept copies.

The return gate hook limits the length of returns only while lean mode is on, and never checks their
format; these rules cover both in every project.

## Lane ledger

A role call may run as a background lane. Where the lane ledger is on, the Stop hook's lane check holds the end of
a turn while such a lane's return is not handled, and while a hand-written remaining-work table stands in the
report. Skip this section where it is off (`off: true` in the user layer's `## lane-ledger`, or `lane-check` for
this repository in `## project-off`).

- After handling a returned lane's result, mark it:
  `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/lane_ledger.py done <agent id> --py ${user_config.python}`.
- A return that is not the end (the lane will be woken again) is marked instead:
  `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/lane_ledger.py pending <agent id> --note "<why>" --py ${user_config.python}`.
- A remaining-work table in a report is the output of
  `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/lane_ledger.py table --py ${user_config.python}`, pasted outside a code
  block so its end line is judged. Never write one by hand.

## External critic

When the `external-critic` section (user or project layer) turns an external critic on, the CRITIC step
adds one cross critic lane next to the critic lane. Which tool, model and effort it uses is the user's
choice in the user layer (`## cross-critic`); the engine never picks them.

1. Run `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py get --py ${user_config.python}`.
2. `unset: ask the user` or `invalid: <reason>; ask the user` (exit 3) means this is the first call or the
   stored choice is broken. Before the CRITIC step, ask once, with the question below. Leave option 1 out when
   `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py detect --py ${user_config.python}` prints `codex=missing`.
   Save the answer with
   `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py set --provider <codex|claude|none> [--model <name> --effort <effort>] [--fallback-model <name|none> [--fallback-effort <effort>]] --py ${user_config.python}`
   and go on with the line it prints. A model or effort the user did not name is asked for, never filled in.
3. `provider=none`: no cross critic lane; say so in one line.
4. `provider=claude model=<M> effort=<E>`: one more critic lane on that model and effort, with the critic's
   order, finding format and return rules.
5. `provider=codex …`: right before the call, run
   `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py check --py ${user_config.python}`. Only when it exits 0,
   call Codex with the model and effort of the line, through the command the `external-critic`
   section names. When it exits anything else, do not call it and do not retry: run the lane on
   `fallback-model` and `fallback-effort` instead, or no cross critic lane with `fallback-model=none`, and say
   which in one line with the check's reason.

```text
Cross critic: a second reviewer from another tool or model that reviews plans next to the critic lane.
Which one should run when a project turns it on?
1. Codex, only when `codex=found`: the Codex model and reasoning effort, and the Claude model and effort to use instead when its quota check exits 2 (or none).
2. A Claude model: the model alias and the effort (low, medium, high, xhigh or max).
3. None: no cross critic.
The engine picks no model and no effort; the user names them.
```

## Review rounds past the cap

A review target runs at most the rounds `review-rounds` sets. When the round that reaches the cap is recorded with
H above 0, one confirmation round follows without an exemption: it checks only that these findings are closed and is
not counted against the cap. One more round needs the user's yes, kept as an exemption record for that target and
that round number; without the record, stop at the cap and carry the open findings to the user.

1. Ask the user in a question dialog, never in passing. The question names the key and the round, and the first
   option's label is exactly `Run round <N+1> once`: the engine accepts only that label, round number included,
   as the yes. Do not reword it or add to it.

```text
Review target <key> has used its <N> review rounds and still has blocking findings.
Run round <N+1> once more?
1. Run round <N+1> once
2. Stop here and list the open findings
```

2. Only when the answer is that label, record it:
   `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/review_exempt.py record <toplevel> --key <key> --round <N+1> --quote "Run round <N+1> once" --session ${CLAUDE_SESSION_ID} --require-key-in-question --py ${user_config.python}`.
   Exit 0 means recorded. Any other answer, including one typed in the dialog's own text field, is not a yes
   unless it is exactly the label. Exit 6 (no dialog answer to a question naming the key and the round is exactly
   the label) or 7 (the transcript could not be read) wrote nothing: say so and stop at the cap. Never write the
   record any other way.
3. Before round <N+1>, the Agent gate runs the check below with the round number it counted (where the delegation
   group is installed; elsewhere the main session runs it):
   `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/review_exempt.py check <toplevel> --key <key> --round <N+1> --require-key-in-question --py ${user_config.python}`.
   Only exit 0 runs the round. One record exempts one round: a further round needs a new question and a new
   record.

## Override points

Rules apply in the order engine, then user, then project; a later layer wins wherever it differs. The
user layer is `~/.claude/devenv.local.md` and has no section restriction. The project layer is
`<toplevel>/.claude/devenv.local.md` (then the main worktree's) and may change only the points below,
each as a `## <id>` section. Read both files with the `Read` tool before PLAN. Any other `## `
section is reported as `WARNING: rules file section outside override points: <title>` and is not
applied. The older file name `handoff-rules.local.md` carries the handoff points only; cycle sections
there are not applied.

`/devenv:doctor init-project` creates the project file with every point as a sample heading and shows
the line that keeps it out of git: put `.claude/devenv.local.md` in `.gitignore`. It then prints the
`points` table: each point's value, whether each layer holds a section for it (not whether its lines
apply), and what happens when it is left alone, which for these points is the Engine default column
below (the engine holds the same text).

| Id | What it sets | Engine default |
|---|---|---|
| `plan-lane` | which planner runs PLAN: the planner role or an adapter from `adapters` | the planner role, one run |
| `approval-points` | where the user approves | plan approval only |
| `critic-lanes` | number of critic lanes, their model and effort | 1 lane, `opus`, `high` |
| `external-critic` | a critic outside this tool and the command that must pass before calling it | off |
| `judge-conditions` | when a second, independent verify lane runs | never |
| `review-rounds` | rounds per review target, the blocking severity, handling of M and L; the engine reads `rounds: <n>` (1 to 10) from the user layer, and the project layer may only lower it; a target is the file of a `Verdict file: <path>` line | 1 round (plus one confirmation round after H at the cap), H blocks, M and L asked once at the end |
| `grading` | risk grades, the VERIFY lanes per grade, when EXECUTE moves to a stronger model | one grade, one verifier lane, no move |
| `ledger` | a work ledger and its commands | none |
| `dispatch-check` | commands that check an order before it is dispatched, one `command: <command line>` line each; the Agent gate runs the commands of both layers on a call whose prompt has one `Order file: <absolute path>` line, with that path as the last argument, and refuses on any exit but 0 | none |
| `priority-queue` | the values of the priority column in the remaining-work table | none |
| `lane-ledger` | values the engine's lane ledger reads (`devenv_engine.py lanes`, the Stop hook's lane check): `declared-minutes`, `declared-renewals`, `busy-minutes`, `stale-minutes`, `max-running`, `shared-files`, `footer`, `hand-footer`, `label-<column>`; the project layer only makes them stricter, and `off: true` is read from the user layer only | 60, 2, 10, 30, 10, none |
| `limits` | concurrent agents, and iterations without improvement before stopping | 10, 2 |
| `naming` | the agent naming rule; where the delegation group is installed the Agent gate checks `<task>-<model>-<effort>` against the pinned values, and a type that does not pin both is spawned without a name | checked by the Agent gate there, not elsewhere |
| `adapters` | optional tools the project plugs into the cycle | none |

What no layer changes: model and effort are named on every agent call.
