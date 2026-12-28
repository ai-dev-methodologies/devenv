# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# Goal

**devenv builds the foundation for a main session that dispatches work and keeps subagents running without stalls. A large project builds its own harness and multi-agent rules on this foundation and does not carve them out from scratch.**

This section is the standard by which every piece of work in this repository is chosen and judged.

The foundation does four things:

1. **Dispatch**: a request gets a grade, and the procedure of that grade produces the order that delegates it.
2. **Keep running**: subagents run in parallel, meet no dead end, and do not need the main session to hold them. Returns, reviews and closes are settled by machine checks. In a unit the main session starts as a loop, the review lane and the implementation lane pass findings and fixes to each other directly, and the main session takes the one last return and records the rounds; whether this becomes the default procedure is decided after five units are measured. One judgment from outside the loop still follows it.
3. **Carry the session**: when the context fills, a handoff passes the same work to the next session.
4. **A place for projects to stand**: what is common is an engine default, and a project changes values, adds items at places the engine names, and replaces a device with its own tool that keeps the same contract.

Principle: the frame and direction of the harness are controlled, and inside them the model works on its own judgment. Do not control and tighten everything. Control is set by checklists and scripts that verify mechanically, not by sentences.

Questions to answer before opening a work unit:

- Which of 1 to 4 does this work make more possible? With no answer, do not open it.
- Does it remove a place where the main session or a subagent stops (a dead-end message, a false refusal, a close that reruns over a format, a state a person has to untangle by hand)? This comes first.
- Is it one more tightening against a rare path a model takes on purpose? Then first check that the work is not larger than what it buys. A control device must not grow larger than the work it guards.
- Is it a common structure another project can use as it is, or something only this repository uses?
- Did it come from a user's request or from something seen in a real run? An open record alone is not work to do.
- If it is a new control, what real failure did it come from, and when is it removed?
- Does it refuse a call on the text of its command? First ask whether the closing check would catch the same, do not refuse on words of prose, keep the guards of the evidence, and count whether a refused call soon passed in another shape.
- Does the tool name the next command, say so where the call is a judgment or is not known, and give the same answer when it is run again? A one-off procedure made twice is a defect of the normal path.

# Blueprint in brief

`docs/blueprint.md` owns the design. Its principles, one line each (section 3 keeps the reasons and the code that holds each):

- Common behavior lives in the engine; a project changes values, adds items and replaces a device only at places the engine names.
- Three layers, and the later layer wins.
- A setting that turns a guard off or loosens it is read from the user layer only, with one exception: `lean-limits`, which the project layer may raise to at most 4 times each default.
- The user layer's guard settings are edited by hand only.
- Evidence is written by engine commands only.
- When a device cannot judge, it says so; it never goes silent.
- The engine carries no project's own names.
- The engine default is complete without outside tools; an outside tool has a place in it, the user or the project turns it on, and the default is none.

Not built yet (section 1 holds the goal-to-device table, section 8 the list):

- Choosing a grade from a request. The main session writes the write list and the header grade; `dispatch order` proposes a grade from the write list's paths and refuses a lower header grade without a reason.
- The procedure and the order frame for a stage other than implementation. `dispatch plan` prints the steps of an implementation order's grade and writes its frame, and with `--role` prints a review lane's `Verdict file:` line; the rest of any other order is written by the main session.
- Checking that a call's type matches the role line of its order. `lanes-for` gives each role's lane from the bundle's default table and `## lanes`, and `dispatch plan` fills the role line with it; the Agent gate does not compare them.
- Handling a return by the engine, and a record of work sent to a lane by message. The main session types `review record`, and `lanes done` for a return the return length hook did not record; `next` sees a fix sent by message only while its lane runs in this session.
- A project setup that asks for a value and writes it. `points` shows every override point with the answer its reader gives, whether each layer holds a section for it, and what happens when it is left alone; it only shows, and does not say which layer a value came from.
- A command that starts a loop between an implementation lane and a review lane, a wait for a long run, a command that names the next step, and a record of a decision that several units rest on.
- Adding items at further places, replacing a device with a project's own tool, and a repository where a person commits by hand.
- The other devices of section 8, among them listing the findings left over as deferred work, running the tests picked on the merged tree, a check that asks for the basis of a raised grade, counting a refused call that soon passed in another shape, and a field for the unit and grade that caused a defect found later.

Where to read: the order-to-close flow is section 6.9, every guard with its limits is section 7, and what devenv does not do is section 8.

# Commands

Python 3.10 or later, no outside dependencies. Run every command through `uv run --no-project`.

```bash
# one test file
uv run --no-project python -m unittest discover -s tests -p test_hook_agent.py

# one test class, one test
uv run --no-project python -m unittest tests.test_hook_agent.SealGateTests
uv run --no-project python -m unittest tests.test_hook_agent.SealGateTests.<test_name>

# chosen test files only (the files a work unit touches)
uv run --no-project python scripts/test_runner.py --root . --only test_hook_agent.py test_docs.py

# the whole suite (one process per file, about 20 minutes)
uv run --no-project python scripts/test_runner.py --root .
```

- The whole suite does not run per work unit. A unit runs the files it touches with `--only`; the whole suite runs once on the merged tree.
- The runner stops a file at 1800 seconds. `test_hook_read.py` and `test_handoff_state.py` take 5 to 7 minutes on a quiet machine and about 20 minutes under heavy load, so on a machine loaded even more they end as `timeout N` with exit 1. Check the load (`uptime`) before reading that as a failure.
- There is no lint or build step. `tests/test_docs.py` checks the documents (forbidden strings, Hangul only where it is allowed), and `tests/test_baseline.py` pins the baseline files.

# Architecture

devenv is a Claude Code plugin (`.claude-plugin/`, eight skills, twelve hook registrations). `docs/blueprint.md` owns the overall design, `README.md` owns arguments, exit codes and setting scopes, and `docs/article.md` explains why it behaves this way. The three link to each other and do not repeat each other. Four things are repeated on purpose: the goal sentence, the four jobs, the states in the goal-to-device table, and the one-line principles. The blueprint is their source, and this file and `README.md` carry the same text; this file carries the states only as a summary of what is not built yet.

## Three kinds of code

- **Skills** (`skills/<name>/SKILL.md`): `handoff`, `resume-handoff`, `lean`, `lean-off`, `cycle`, `cross-verify`, `doctor`, `setup`. A skill document is a procedure; the judging is done by the scripts in `scripts/` that it calls.
- **Hooks** (`hooks/hooks.json` → `scripts/hook_*.py`): the devices that keep a rule by refusing, not by a sentence. Under `PreToolUse`, Read, Write, Edit and Bash go to `hook_read.py`, Agent and SendMessage go to `hook_agent.py` (the Agent gate), and TaskCreate and TaskUpdate go to `hook_tasks.py` (the length of a task subject and the rows of the task list); Bash output goes to `hook_bash.py` under `PostToolUse`. The end of a turn goes to `hook_context.py` (context stop, lane check), and a subagent's return to `hook_return.py`. A skill call, typed (`UserPromptExpansion`) or made through the Skill tool, goes to `hook_usage.py`, which only records it.
- **Baseline** (`baseline/`): the source of the rules files, agent definitions, entry script and `CLAUDE.md` block that `/devenv:setup` places under `~/.claude`. `scripts/baseline_sync.py` places them by `baseline/manifest` and refreshes them at each plugin version.

## From order to close (a flow across several files)

One work unit flows in this order, and a different script judges each step.

1. The main session writes an order (`<records_root>/<area>/<name>-order.md`). The names of its header lines are Korean words held in `KO_LABELS` of `scripts/dispatch_check.py`.
2. `dispatch order <order>` (`dispatch_check.py`) checks the format and seals it (`--dry-run` does not seal). The seal records the state of the files in that folder.
3. The Agent gate (`hook_agent.py`) looks, at each call, at `model`, `effort` and the name tokens, at the value of the `Order file:` line, at whether the seal exists, and at whether the unit needs a structure review. `agent_def.py` reads the values an agent definition pins.
4. The lane writes its return file and a review lane writes a verdict (`<name>-verdict.md`). `review record` (`review_rounds.py`) writes the verdict into the round ledger; the close check does not accept a verdict the ledger does not hold. When verdicts with H pile up, the unit needs a structure review, and only a new lane that never wrote a verdict of that unit can record the structure verdict.
5. `dispatch close <order>` checks the closing condition rows (`run`, `verdict`) and what changed after the seal (files and branches outside the write list). After `close: PASS`, `records add` (`records.py`) writes the result into the registry.

Beside this flow, `lane_ledger.py` holds the remaining-work table (the lane ledger), and the end-of-turn hook blocks an end that does not match it. `handoff_state.py` and `check_handoff.py` write and check the file that passes a session on.

## Rule layers

Engine defaults (`scripts/rules_layer.py` and the skill documents), then the user layer (`~/.claude/devenv.local.md`), then the project layer (`<toplevel>/.claude/devenv.local.md`); a later layer wins. The project layer can change only the named override points. Behavior common to several projects goes into the engine defaults, and a project gets a value to set or a place to add to.

# Rules of this repository

- **Never edit a file placed under `~/.claude` directly.** Change rules files, agent definitions and the entry script in `baseline/files/` and place them with `/devenv:setup`. A hook refuses the direct edit.
- **Documents change in pairs.** `README.md` and `README.ko.md`, and `docs/*.md` and `docs/*.ko.md`, keep the same meaning. A change in behavior adds one line to the top entry of `CHANGELOG.md`.
- **Engine files are English.** Text shown to the user (refusals, warnings, notes) is English and follows the form of the text already in that file. Hangul is allowed only where `tests/test_docs.py` allows it (the `.ko.md` documents, the order labels). A line the gate passes into the model's context carries only fixed words the engine made, never the text of an order.
- **A call that cannot be judged is refused with its reason, not let through.** Check at the same time that this does not block a project that uses its own check and not the engine's.
- **Tests come first.** See the new test fail before implementing, and do not change the expected value of an existing assertion. A unit that changes what a gate decides also confirms by mutation that breaking one line of the implementation dies on an assertion.
- **This is a public repository.** Put no company or personal trace and no token string in it. Do not use `git add -f` or `git clean -x` (ignored folders hold local material). A commit message is one English line with no AI attribution line.
- **Records are not tracked.** Orders, verdicts and the registry live under `.improve/` (the `records_root` of this repository) and handoffs under `.devenv-handoff/`; git ignores both. `scratch/` is local material too.
- **Branches**: the integration branch is `feat/baseline-v1`. A work unit runs in a worktree made from it (`../devenv-wt-<name>`, branch `fix/<name>`) and merges with `--no-ff` (a merge the engine records is `dispatch merge <order>`; a conflict or an order with several branches is merged by hand). The version bump and the tree to install come from a `deploy/local-<date>` branch. Merging to `main`, push, tag and release happen only on the user's instruction.
