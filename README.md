# devenv

English | [Korean](README.ko.md)

**devenv builds the foundation for a main session that dispatches work and keeps subagents running without stalls. A large project builds its own harness and multi-agent rules on this foundation and does not carve them out from scratch.**

devenv is a Claude Code plugin that helps one session hand work to AI subagents, check what they return, and pass unfinished work on to the next session.

[Modules](#modules) · [Quick Start](#quick-start) · [Evidence](#evidence) · [Blueprint](docs/blueprint.md) · [Article](docs/article.md)

## The Problem and the Answer
Long sessions have four problems, and each gets a device.

| Problem in long sessions | devenv's answer |
|---|---|
| The main session's context fills with subagent results and large output | Hooks send a long subagent return back and replace a large output with its head and a file path |
| Written instructions can be ignored | Hooks refuse calls that break the rules they check |
| There is no way to check a subagent that says "done" | A sealed order, a closing check, and reviews whose rounds are recorded |
| Decisions and running work are lost when the session changes | A handoff file that a script checks, and a resume that reads it back |

In the seven days to 2026-12-23, of 2,722 judgments by the return gate on the author's machine, 666 were send-backs: some for length, more than half only because the return did not say how its results were checked (a resubmitted answer counts as one judgment too).

## Modules
devenv has ten modules.

| Module | What it does | How you use it | State |
|---|---|---|---|
| Session handoff | Saves the state without stopping running work; the next session checks it, briefs and waits (`--c` continues at once) | `/devenv:handoff` · `/devenv:resume-handoff` | works |
| Context saving (lean) | Cuts long subagent returns, large file reads and large command output; on by default | `/devenv:lean` · `/devenv:lean-off` | works |
| Dispatch | An order template for the grade (① to ④, by how risky the change is), a format check and seal, a closing check, a recorded merge | `dispatch plan` · `dispatch order` · `dispatch close` · `dispatch merge` | partly |
| Agent gate | Refuses a subagent call whose model, effort, name or order does not fit | automatic, once `/devenv:setup` installs the delegation group | partly |
| Review rounds | Records each verdict and holds the cap on rounds (in a git repository with the Agent gate on, for review calls with a `Verdict file:` line); asks for a structure review when serious findings repeat | `review record` · `review status` | works |
| Lane ledger | A table of running and waiting work, evidence for why a job waits, a check at the end of each turn | `lanes add` · `lanes table` · `lanes done` | partly |
| Evidence seal | Always on: refuses the writes to ledgers, verdict copies and session records that it recognizes in Write, Edit and Bash ([some forms get past](#what-the-hooks-do-not-stop)), and at the end of a turn reports many of the changes made another way | automatic | works |
| Cross-verify | Claude and Codex judge on their own, answer each other, and agree on one text; needs the Codex CLI, and the target is sent to it | `/devenv:cross-verify` | works |
| Rule layers and baseline | Users and projects override only values on top of engine defaults; rules files and agent definitions are installed after your consent | `/devenv:setup` | partly |
| Doctor and publish check | Replays the hooks to check the install; finds personal traces before a push | `/devenv:doctor` · `publish-check` | works |

Words used here: a *hook* is a script Claude Code runs around a tool call; a *gate* is a check that passes or refuses a call or a return; a *lane* is one running subagent; to *dispatch* is to hand a job to a subagent, and the *order* is the file that states that job; to *seal* is to record the state of the files at that moment; a *ledger* is a record file the engine appends to; a *handoff* is the file that joins one session to the next.

`/devenv:cycle <task>` runs the default work order: plan, one critic review, revision, your approval, execution, then one adversarial check that fixes only blocking findings. Commands that do not start with `/` run through the entry script `devenv_engine.py`, which `/devenv:setup` places.

## How One Request Flows
```mermaid
flowchart TD
    R["Request"] --> O["Order with a grade, written by the main session"]
    O --> P["Goal review before implementation (grade ③ · ④)"]
    P --> S["Check and seal: dispatch order"]
    S --> G["Agent gate: model, effort, name, order"]
    G --> L["Subagent in its own git worktree"]
    L --> T["Short return"]
    T --> V["Review by grade: none at ①, a second judgment too at ④"]
    V -->|"serious finding: fix, then seal again"| S
    V --> C["Closing check: dispatch close"]
    C --> E["Entry in the registry: records"]
    E --> M["Merge: dispatch merge"]
```

The engine decides what a script can check: the order's format and lowest grade, the model and effort of a call, the length of a return, the round count, the closing commands, and files changed outside the order's list.
The model judges the rest: which files a request needs, the goal and decisions in the order, whether a finding is right, and whether to merge.

## What Is Enforced
- The main session reads a text file over 32 KiB or 400 lines (defaults) without a line range inside those limits → the read is refused; binary files and `~/.claude/handoffs/` are not (lean mode).
- A Bash tool command of the main session prints over 16 KiB or 200 lines (defaults) → the output is replaced by its first 40 lines and a file path (lean mode).
- A subagent returns more than 30 lines or 2,500 characters (defaults; the character limit can be smaller where its definition has the core rule, as every baseline definition does) → the return is sent back to be shortened, at most once each time the subagent finishes (lean mode).
- A `TaskCreate` or `TaskUpdate` call has a task subject over 80 characters → the call is refused, in subagents too (lean mode).
- The main thread calls `TaskCreate` while the task list holds 12 rows → the call is refused until rows are taken off the list (lean mode). A call that has a long subject too is refused for the subject first.
- A subagent is called without a model or an effort → the call is refused (Agent gate).
- In a git repository with the Agent gate on, a review call with a `Verdict file:` line comes while the last verdict is not recorded, or past the round cap without your yes → the call is refused.
- A Write, Edit or Bash call is recognized as writing to a session record or a ledger → the call is refused (always on; [some forms get past](#what-the-hooks-do-not-stop)).
- A turn ends near the point where Claude Code compacts the conversation → the end is refused and the session is told to hand off, up to two times by default.
- A turn ends with a waiting job that nothing blocks → the end is refused and the session is told to send the job, up to three times in a turn.

The hooks miss things too: see [What the Hooks Do Not Stop](#what-the-hooks-do-not-stop) and [Limits](#limits).

## Evidence
- Size: at commit f8b7b7e on 2026-12-23 there are 34 engine scripts (about 39,500 lines) and 84 test files (about 76,000 lines). Over 4,500 test functions is a count taken from the files. All 84 files passed, run in two parts on a tree with the same content.
- Use: In the seven days to 2026-12-23, of 2,722 judgments by the return gate on the author's machine, 666 were send-backs: some for length, more than half only because the return did not say how its results were checked (a resubmitted answer counts as one judgment too). Counted from the developer-mode event log.
- Install check: `/devenv:doctor` runs the real command of every registered hook on temporary state and sees that it does its set action (block, replace, pass or only record).
- Own use: changes to this repository are made with devenv: an order, review rounds, and a merge after the closing check.

## Quick Start
You need Python 3.10 or later on macOS or Linux. Windows is not supported.

```sh
claude plugin marketplace add ai-dev-methodologies/devenv
claude plugin install devenv@devenv --scope user --config python=/path/to/python3
```

1. Replace `/path/to/python3` above with the absolute path of your interpreter.
2. In a new session run `/devenv:doctor`. The last line must show `fail=0`; read the reason of any skipped (`SKIP`) item. On a machine with large personal rules files the `start-load` item can fail. If only `start-load` fails, the install is fine and you can go on: it means the files read when a session opens are over 48 KiB.
3. Run `/devenv:setup`. It shows what it would place in `~/.claude` and writes only after your yes.
4. In a git repository, first add `/.devenv-handoff/` to `.gitignore` (without it `/devenv:handoff` writes nothing and stops with the reason). Then try `/devenv:handoff`. In the next session `/devenv:resume-handoff` briefs and waits; with `--c` it continues at once.

## Status
Session handoff works. Dispatch, keeping subagents running and the place for projects to stand on are partly built. Nine things are not built yet. Four of them:

- Choosing a grade from the request alone.
- Order templates for stages other than implementation.
- Handling a return without the main session: a hook saves the return text, but the main session still records review verdicts and clears a return that was not recorded, with one command for both (`lanes settle`).
- A project setup that asks for a value and writes it.

The full list is in [blueprint section 8](docs/blueprint.md#8-out-of-scope-and-next-what-devenv-does-not-do-and-what-is-not-checked). The version is in [plugin.json](.claude-plugin/plugin.json), and the changes are in [CHANGELOG.md](CHANGELOG.md).

## How to Read This README
devenv is a Claude Code plugin that passes what one session knew to the next session and keeps the main session's context small with lean mode. This README owns the human-facing order of steps for devenv.

```sh
claude plugin marketplace add ai-dev-methodologies/devenv
claude plugin install devenv@devenv --scope user --config python=/path/to/python3
```

Replace `/path/to/python3` with the absolute path of a Python 3.10 or later interpreter. Then start a new session and run `/devenv:doctor`. The last line must show `fail=0`. Requirements and the other commands are in [Install](#install).

The README covers what devenv is, how to install it, how to use it, and how to check it. It owns seven facts:

- what devenv is, and its overall structure
- how to install, update, and remove it
- what each skill and hook does, and what the hooks do not stop
- the context carry-over principle and where the history file lives
- the rule layers (user layer and project layer)
- developer mode, the run log, and how to read the doctor output
- how to move from the older standalone handoff install

The format of the handoff file and the step-by-step procedures are owned by `skills/handoff/SKILL.md` and `skills/resume-handoff/SKILL.md`. The goal sentence, the four jobs, the states in the goal-to-device table and the one-line principles are owned by the blueprint; this README and `CLAUDE.md` carry the same text, and `CLAUDE.md` carries the states only as a summary of what is not built yet.

Contents: [The Problem and the Answer](#the-problem-and-the-answer) · [Modules](#modules) · [How One Request Flows](#how-one-request-flows) · [What Is Enforced](#what-is-enforced) · [Evidence](#evidence) · [Quick Start](#quick-start) · [Status](#status) · [How to Read This README](#how-to-read-this-readme) · [What devenv Is](#what-devenv-is) · [Install](#install-1) · [Skills](#skills) · [Baseline](#baseline) · [Subagents and Instructions](#subagents-and-instructions) · [Work Order](#work-order) · [What the Hooks Enforce](#what-the-hooks-enforce) · [Turning Lean Mode Off](#turning-lean-mode-off) · [Rule Layers](#rule-layers) · [Developer Mode and the Run Log](#developer-mode-and-the-run-log) · [Reading the Doctor Output](#reading-the-doctor-output) · [Moving from the Older Standalone Install](#moving-from-the-older-standalone-install) · [Limits](#limits) · [License](#license)

Release notes are in [CHANGELOG.md](CHANGELOG.md). The article [docs/article.md](docs/article.md) explains why devenv works this way.

The blueprint [docs/blueprint.md](docs/blueprint.md) shows the whole design in one place: the problems, the principles, seven diagrams, the procedures, and every guard with its limits.

## What devenv Is
devenv is a Claude Code plugin with eight skills and twelve hook registrations. Its means are these. It passes what one session knew to the next session (`handoff` and `resume-handoff`; the job "carry the session"). It keeps the main session's context small with lean mode, which hooks enforce (the job "keep running"). It runs a default plan-review-execute-verify cycle (the jobs "dispatch" and "keep running"). It checks its own install (`doctor`). It keeps a baseline of shared rules files, agent definitions, and a link command current in `~/.claude` after your consent (`setup`; the job "a place for projects to stand"). Every hook, and every script a skill calls, runs with the Python interpreter you name at install time.

### Goal and Blueprint in Brief
The goal is the first paragraph of this README. The foundation does four jobs, and the table says which devices do each job and how far it has come. The [blueprint](docs/blueprint.md#1-summary-one-plugin-sets-up-claude-code-the-same-way-everywhere-and-enforces-its-rules-with-devices) owns the table; this section carries a short form of it and of the parts of the blueprint below.

| Job | Devices | State | Read |
|---|---|---|---|
| 1. Dispatch | The order template (`dispatch plan`), the order check and seal (`dispatch order`), the Agent gate, the closing check (`dispatch close`), the merge (`dispatch merge`), the registry (`records`) | Partly. A grade is proposed from the write list, the steps of its procedure and the lane of each role are printed and the frame of an implementation order is written with its role line filled, the review structure it needs is checked, and a closed order is merged and recorded. Not built: a grade chosen from a request, and a check that a call's type matches the role line of its order | [Blueprint 6.9](docs/blueprint.md#69-from-order-to-close); [Order Check](#order-check) |
| 2. Keep running | The lane ledger and the Stop hook's lane check, the review round ledger and the structure review, the return length gate | Partly. The lane check, the round ledger and the structure review work, and the return length gate acts only while lean mode is on (on by default). Not built: a guide that resumes a cut lane, and handling of a return by the engine | [Lane Ledger](#lane-ledger), [Review Rounds](#review-rounds) |
| 3. Carry the session | `/devenv:handoff`, `/devenv:resume-handoff`, the context stop hook | Works, with lean mode on or off | [Handoff and Resume](#handoff-and-resume), [Context Stop Hook](#context-stop-hook) |
| 4. A place for projects to stand | The rule layers and their override points, the baseline bundle placed by `/devenv:setup`, `## project-off`, the entry script | Partly. The layers, the bundle, the machine setup and the `points` table (every override point with its value in use and what happens when it is left alone) work. Not built: a project setup that asks for a value and writes it | [Rule Layers](#rule-layers), [Baseline](#baseline) |

Principles ([Design Principles](docs/blueprint.md#3-design-principles-the-engine-owns-the-rules-the-layers-own-the-values) keeps the reasons and the code that holds each):

- The frame and direction of the harness are controlled, and inside them the model works on its own judgment.
- Common behavior lives in the engine; a project overrides values only.
- Three layers, and the later layer wins.
- A setting that turns a guard off or loosens it is read from the user layer only, with one exception: `lean-limits`, which the project layer may raise to at most 4 times each default.
- The user layer's guard settings are edited by hand only.
- Evidence is written by engine commands only.
- When a device cannot judge, it says so; it never goes silent.
- The engine carries no project's own names.
- The engine default is complete without outside tools; an outside tool has a place in it, the user or the project turns it on, and the default is none.

Order of use ([Procedures](docs/blueprint.md#6-procedures-commands-in-the-order-you-run-them)): install and check with `/devenv:doctor`, choose the baseline with `/devenv:setup`, then work day to day (lean mode on by default, dispatch through the gates, hand over before the context fills), fit a project, and update. The steps of one unit of work, from its order to its close, are section 6.9 there.

What devenv does not do ([Out of Scope and Next](docs/blueprint.md#8-out-of-scope-and-next-what-devenv-does-not-do-and-what-is-not-checked) lists the rest, and what is not built yet):

- It installs no settings (permissions, environment variables) and removes none of the files it placed.
- It does not read what a verdict or an answer means; a verdict counts by its `H n · M n · L n` line.
- It does not run on Windows.

### At a Glance
#### Install
```mermaid
flowchart TD
    subgraph REPO["This repository (plugin and marketplace)"]
        M[".claude-plugin/<br/>plugin.json · marketplace.json"]
        SK["skills/<br/>handoff · resume-handoff · lean · lean-off · cycle · cross-verify · doctor · setup"]
        HK["hooks/hooks.json"]
        SC["scripts/ · bin/devenv-py"]
    end
    CLI["claude plugin marketplace add<br/>claude plugin install devenv@devenv"]
    PY["userConfig python<br/>(absolute interpreter path)"]
    CC["Claude Code<br/>(/devenv:&lt;skill&gt;, hooks)"]
    M --> CLI
    CLI --> CC
    PY --> CC
    SK --> CC
    HK --> CC
    SC --> CC
```

#### Run (session A to session B)
```mermaid
flowchart TD
    UL["~/.claude/devenv.local.md<br/>(user layer)"]
    PL["project toplevel/.claude/devenv.local.md<br/>(project layer)"]
    subgraph A["Session A"]
        H["/devenv:handoff"]
    end
    subgraph OUT["~/.claude/handoffs/"]
        HF["handoff file<br/>YYYY-MM-DD-short-id-session.tmp"]
        HI["history/ history file"]
        ST[".state/ status file · runs.jsonl · events.jsonl"]
    end
    subgraph B["Session B"]
        RH["/devenv:resume-handoff [--c]"]
    end
    LS["~/.claude/state/<br/>lean-mode.json · devenv-dev.json"]
    NEXT["Next work"]
    H --> HF
    H --> HI
    H --> ST
    HF --> RH
    RH -->|"briefing → wait or continue"| NEXT
    UL -.-> H
    PL -.-> H
    UL -.-> RH
    PL -.-> RH
    ST -.-> RH
    LS -.->|"lean mode carries over"| RH
    HI -.->|"when an open item points to it"| RH
```

Solid lines are the main flow of install, run, write, and resume. Dotted lines are references read when needed.

### Components
| Path | What it does |
|---|---|
| `.claude-plugin/plugin.json` | The plugin manifest: name `devenv`, version, license, and the required userConfig option `python` |
| `.claude-plugin/marketplace.json` | The marketplace `devenv` with one plugin at the repository root, so the install id is `devenv@devenv` |
| `skills/handoff/SKILL.md` | The `/devenv:handoff` skill. It sets the format of the handoff file and the steps to write it |
| `skills/handoff/steps/*.md` | The six step files of the handoff skill (collect, live, write, format, gates, fix). The skill reads each one only at its step, so the text loaded on every call stays short. Of `gates.md` and `fix.md` it reads, after a script printed `read step:` lines, only the ranges they name |
| `skills/resume-handoff/SKILL.md` | The `/devenv:resume-handoff` skill. It sets the steps to pick, read, and brief a handoff file |
| `skills/resume-handoff/steps/*.md` | The two step files of the resume skill (brief-notes, exceptions). The skill reads one in Step 4, before the briefing, only when the script output or the handoff shows its case, so a resume with no warning reads neither. Of `exceptions.md` it reads only the ranges the `read step:` lines of the script name, so a warning that explains itself opens no file |
| `skills/lean/SKILL.md` · `skills/lean-off/SKILL.md` | Turn lean mode on, read its state, and turn it off (the user types the off skill) |
| `skills/cycle/SKILL.md` | The default work cycle and its 14 override points |
| `skills/cross-verify/SKILL.md` | The `/devenv:cross-verify` skill. It sets the stages of a two-reviewer check and the file each stage writes |
| `scripts/cross_verify_run.py` | Runs one codex call of a cross-verify stage under a deadline, keeps its JSON events and its stderr in two files, checks the answer of every stage (not empty, the shape of its stage, its context) and writes the stage's output file only for an answer that passes, sorts the end of each attempt into one of six outcomes and appends it to a hash-chained ledger; a transient end, a failed answer check and an unknown end are retried by the script itself (two retries) within its run time limit, a longer wait is handed to the next call, and every other end gets a result line and, when the ledger was written, a closing notice line. Its `start` and `open` commands write the run-start and stage-open lines; `/devenv:cross-verify` runs all three |
| `skills/doctor/SKILL.md` | Runs `scripts/doctor.py`: install checks, developer mode, and the project rules file |
| `skills/setup/SKILL.md` | The `/devenv:setup` skill. It reviews the baseline with you and applies it after your consent |
| `hooks/hooks.json` | Registers the 12 hook entries of the 10 hook scripts (`hook_return.py` serves SubagentStop and SubagentHandback, `hook_usage.py` serves UserPromptExpansion and the Skill tool) with `${user_config.python}` as the command |
| `bin/devenv-py` | Runs a plugin script with the interpreter given after `--py`. Skills call scripts through it |
| `scripts/handoff_state.py` | Run once in Step 0 of both handoff skills. It prints the git state, the rules file paths, and the status file path, then a `worktrees:` clause (one line per worktree: branch, HEAD, staged / unstaged / untracked counts, write-tree id; read-only, within 2.6 seconds, a worktree not read in time shows its cached value as `stale` or `not read`) when there is more than one worktree, and a `recent returns:` clause (name, size and time of this session's last 10 saved returns, never their content); the two clauses together stay within 60 lines and 6000 bytes (the worktree rows end in `… and N more`). Limits: if git or the file system stalls, the block can run past the 2.6 second budget; two runs at the same time can lose one run's update (it recovers on the next run). `--resume` also prints the chosen handoff, the `continue:` line, subagent states, and the check result. `--resume` and `--carry` end with one `read step:` line for each section of a step file their warnings need (none when no warning needs one) |
| `scripts/check_handoff.py` | Checks that a handoff file follows the format. `/devenv:handoff` Step 6 and `handoff_state.py` call it. After a failure or a warning that needs a step file it ends with `read step:` lines |
| `scripts/step_parts.py` | The table from a warning or failure line to the section of a step file that explains it. It counts the offset and limit from the headings at run time, and names the whole file for a line it has no row for |
| `scripts/run_log.py` · `scripts/run_report.py` | Write one line per handoff script run to `runs.jsonl` (developer mode), and summarize it read-only |
| `scripts/improve_find.py` | Counts from the session records where the hooks stopped a session (see "Counting Where Hooks Stopped Sessions") |
| `scripts/devenv_state.py` | The only writer of the lean mode and developer mode state files |
| `scripts/rules_layer.py` | Reads the rule layers and creates the project rules file |
| `scripts/review_exempt.py` | Records and checks review round exemptions (see "Review Round Exemptions") |
| `scripts/agent_def.py` | Finds the definition file a subagent type resolves to and what it pins (see "Agent Definition Lookup") |
| `scripts/lane_ledger.py` | The lane ledger: its commands, the blocker judgments, and the lane check the Stop hook calls (see "Lane Ledger") |
| `scripts/hook_read.py` · `scripts/hook_bash.py` · `scripts/hook_return.py` · `scripts/hook_session_start.py` · `scripts/hook_context.py` · `scripts/hook_prompt.py` · `scripts/hook_subagent_start.py` · `scripts/hook_agent.py` · `scripts/hook_usage.py` · `scripts/hook_tasks.py` | The hooks (see "What the Hooks Enforce", "Agent Gate", "Context Stop Hook", "Full-Answer Keywords", "Subagents and Instructions" and "Developer Mode and the Run Log") |
| `scripts/events.py` | Records each hook decision to `events.jsonl` while developer mode is on |
| `scripts/lane_text.py` | The texts subagents wrote: their list, the test for one, and the digest the main session gets (see "Texts a Subagent Wrote") |
| `scripts/context_budget.py` · `scripts/context_budget_check.py` | Measure the instruction files loaded at session start |
| `scripts/doctor.py` | Static checks, a replay of every registered hook, and live hook firing |
| `scripts/baseline_sync.py` | Classifies and writes the baseline files and the `CLAUDE.md` block, with a lock, backups, and roll-back |
| `scripts/cross_critic.py` | Reads and saves your cross critic choice, and runs the bundled quota check (see "Cross Critic") |
| `scripts/test_runner.py` | Runs every `tests/test_*.py` of a root as its own process (`<python> <engine>/scripts/test_runner.py --root <worktree> [--only <test_x.py> ...] [--jobs N \| --serial] [--timeout S] [--log FILE]`; 2 at a time at `nice` 10 by default, 1800 s per file; `--only` runs just the named files of `tests/`, prints `only <k> of <n> files` first, checks for a missing file against the chosen files, and stops with exit 2 before running anything when a name is not a `tests/test_*.py` file), writes one log line per file, and prints one summary line `files <log lines>/<files found> rc0 <n> ran <n> failed <n> timeout <n> skipped <n> log <path>` (`skipped` counts files whose every test was skipped; they are not failures). Each file's process group is stopped when the file ends. Exit 1 when a file fails or times out or the file names in the log differ from the names found after the run, 2 on usage, no test files, or a `--log` path that holds something other than this runner's log (another file, a folder, a pipe: it is left as it is; `<log>.d/` is emptied only beside the runner's own log); `test_*.py` in sub-folders of `tests/` are not run and are listed on stderr |
| `baseline/` · `baseline-candidates/` | The baseline bundle (`manifest`, `files/`, and the `CLAUDE.md` block items), and candidates kept for review that nothing reads |
| `tests/` · `docs/field-map.md` | Tests that pin the behavior above, and a record of where each field of the old handoff format went |

### Files Created at Run Time
| Path | Written by | Contents |
|---|---|---|
| `<main worktree>/.devenv-handoff/sessions/YYYY-MM-DD-<short-id>-session.tmp` (outside git `~/.claude/handoffs/YYYY-MM-DD-<short-id>-session.tmp`) | `/devenv:handoff` | One handoff body |
| `<main worktree>/.devenv-handoff/history.md` (outside git `~/.claude/handoffs/history/<project folder>-<hash>.md`) | `/devenv:handoff` (append only) | One line per item that has ended and that later steps do not use |
| `<main worktree>/.devenv-handoff/results/<short-id>-<name>.md` (outside git `~/.claude/handoffs/results/`) | `/devenv:handoff` | Durable copies of live results |
| `~/.claude/handoffs/.state/<top-level folder>-<hash>.status.txt` | `handoff_state.py` | The full list of changed files (the status file) |
| `~/.claude/handoffs/.state/runs.jsonl` | Both handoff scripts, developer mode only | Per run: output, exit code, and chosen file path (no body) |
| `~/.claude/handoffs/.state/events.jsonl` | The hooks, developer mode only | One line per hook decision, counts only |
| `~/.claude/state/lean-mode.json` · `~/.claude/state/devenv-dev.json` | `devenv_state.py` | Lean mode per project or session, and developer mode |
| `~/.claude/state/usage/<YYYY-MM>.jsonl` | The engine scripts (not `improve_find.py`), `hook_usage.py`, `hook_agent.py`, `hook_return.py` and `hook_context.py`, developer mode only | One line per script run, per skill call and per call the last three hooks judged: names, time, session and folder, for a refusal its reason codes, never arguments or text |
| `~/.claude/logs/context-budget.log` | The SessionStart hook, every session | One line with the start load of instruction files |
| `<plugin data>/bash-out/` | The Bash hook | Full outputs that were replaced, the newest 50 |
| `<plugin data>/handback/<agent id>` | The return length hook | A marker per subagent whose report was sent back once, naming its session and agent |
| `~/.claude/state/returns/<session id>/<agent id>-<n>.md` | The return length hook, in every project, lean mode on or off | Each subagent return in full, as it came, before it is judged, removed after 14 days. The reply saved right after a send-back for length is named `<agent id>-<n>-rewrite.md`, and an empty `<agent id>.sent-back` file stays until that agent's next save and is not removed by age |
| `~/.claude/state/lane-files/<YYYY-MM-DD>.txt` | `hook_read.py`, in every project, lean mode on or off | One line per `.md` or `.txt` file a subagent's Write or Edit changed that day (UTC): its path. A day's file is removed after 14 days |
| `~/.claude/state/report-turn/<session id>.full.json` | `hook_prompt.py` | The marker of a turn in which the user asked for a whole text (see "Texts a Subagent Wrote") |
| `~/.claude/state/lanes/<project folder>-<hash>.jsonl` · `~/.claude/state/lanes/started/<session id>` · `~/.claude/state/lanes/stop/<session id>.json` | `lane_ledger.py`, the SubagentStart hook, the Stop hook, the return length hook | The lane ledger events (the return length hook's return records and the stop's shown records included), one marker line per started subagent, and the lane block count of the current turn |
| `~/.claude/state/devenv-baseline.json` | `baseline_sync.py` | The applied baseline version, your consent, your chosen groups and block items, and the hash of each file and of the block it wrote |
| `~/.claude/backups/devenv-baseline/<UTC time>/` | `baseline_sync.py` | Copies of the files a baseline run overwrote |

The hash of the status file is made from the top-level folder path. The hash of the history file is made from the `project key:` value, so linked worktrees share one history file. `<plugin data>` is the folder Claude Code gives the plugin as `${CLAUDE_PLUGIN_DATA}`.

## Install
Python 3.10 or later is required. Skills run scripts through `bin/devenv-py`, a POSIX shell script, so macOS and Linux are supported and Windows is not. The commands in this section were checked with Claude Code 2.1.321.

1. Add the marketplace: `claude plugin marketplace add ai-dev-methodologies/devenv`. The source may also be the URL `https://github.com/ai-dev-methodologies/devenv` or a local path. The marketplace is named `devenv`.
2. Install the plugin with the interpreter: `claude plugin install devenv@devenv --scope user --config python=/path/to/python3`.
3. Start a new session and run `/devenv:doctor`. The last line must show `fail=0`.

To set or change the interpreter later, `claude plugin configure devenv@devenv` shows the options and which are unset. To save a value, pass it on stdin:

```
echo '{"python": "/path/to/python3"}' | claude plugin configure devenv@devenv --values-stdin
```

Give a stable absolute path. An interpreter inside a virtual environment stops working when that environment is deleted or recreated, and then every hook ends in a non-blocking error. The doctor line `python-version` checks that the interpreter is 3.10 or later.

Skills call scripts as `devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/<script> … --py ${user_config.python}`. Each skill's `allowed-tools` lists exactly these calls.

devenv writes no run log line (`runs.jsonl`) while developer mode is off. To keep the run log going after moving from the older install, turn developer mode on after installing (`/devenv:doctor dev on`).

### After Installing
1. Run `/devenv:doctor` in a new session. Each line reads `DOCTOR <id> PASS|WARN|FAIL|SKIP <evidence>`, and the last line must show `fail=0`. What each line proves is in [Reading the Doctor Output](#reading-the-doctor-output).
2. Lean mode is on by default in every project, so the hooks act from the first session; each session start shows a `lean-mode: on (default)` line with the limits. To turn it off for a project, type `/devenv:lean-off`. `/devenv:lean` turns it back on for this project, and `/devenv:lean session` for this session only. `/devenv:lean status` reports the state and turns nothing on.
3. Run `/devenv:handoff` before you hand the session over or before the context fills. In the next session, run `/devenv:resume-handoff`. Add `--c` to keep working right after the briefing.
4. The handoff skills are called as `/devenv:handoff` and `/devenv:resume-handoff`. For the short name `/lean`, `/devenv:setup` places a link command with the [Baseline](#baseline).

### Update and Remove
| Command | What it does |
|---|---|
| `claude plugin marketplace update devenv` | Fetches the marketplace again from its source. Run it before `claude plugin update` |
| `claude plugin update devenv@devenv` | Updates the plugin. A restart is required to apply it |
| `claude plugin disable devenv@devenv` | Disables the plugin and keeps it installed |
| `claude plugin uninstall devenv@devenv --keep-data` | Uninstalls the plugin and keeps its data folder |
| `claude plugin marketplace remove devenv` | Removes the marketplace |

The state files under `~/.claude/state/`, the files under `~/.claude/handoffs/`, and the baseline files placed under `~/.claude/` are not removed by any of these commands.

## Skills
devenv has eight skills. Each is called as `/devenv:<name>`.

| Skill | Who runs it | What it does |
|---|---|---|
| `/devenv:handoff` | The user or the model | Writes one handoff file and reports its path and whether it is `Resume: ready`. It never stops running work |
| `/devenv:resume-handoff [--c]` | The user or the model | Reads this project's most recent handoff file, checks the work it lists, briefs, and waits (continues with `--c`) |
| `/devenv:lean` · `session` · `status` | The user or the model | Lean mode is on by default. With no argument (or `on`), turns lean mode on for this project (removes the user's recorded off). `session` turns it on for this session only, in a project that is off. `status` reports its state and turns nothing on |
| `/devenv:lean-off` | The user only, by typing it | Turns lean mode off for this project and records the off (`on: false`), including a this-session-only entry inside it |
| `/devenv:cycle <task>` | The user only | Runs the default cycle: one planner run, one critic lane, a revision without re-review, execution, one adversarial verify pass that fixes H findings only |
| `/devenv:cross-verify` · `--doc <path>` · `--range <base>..<tip>` | The model when the user asks for it, or the user by typing it | Has a Claude reviewer and a codex reviewer judge a design document or a code range on their own, answer each other, and agree on one text. It calls codex, so the target leaves the machine |
| `/devenv:doctor` | The user only | Checks the install, switches developer mode (`dev on`, `dev off`, `dev status`, `dev report`), or creates the project rules file (`init-project`) |
| `/devenv:setup` · `decline` | The user only | Shows what the baseline would change, asks about each conflict and each overlapping line, and applies it after your consent. `decline` records a no for this version |

### Handoff and Resume
| Command | When | Result |
|---|---|---|
| `/devenv:handoff` | Before handing the session over, or before the context fills | Writes one handoff file and reports its path and whether it is `Resume: ready` |
| `/devenv:resume-handoff` | When starting a new session | Reads this project's most recent file, briefs, and waits |
| `/devenv:resume-handoff --c` or `/devenv:resume-handoff --continue` | To keep working right after the briefing | After the briefing, runs `Exact Next Step` without asking |

The Korean continue word (listed in CHANGELOG 2026.11.10-5) is a supported input word and is accepted as written. Whether to continue is decided only by the argument given to the resume skill. A sentence in the body of the handoff file is not grounds.

With no argument, a date, or a slug, the only candidates are the files of the current project, which `handoff_state.py` reports on the `project key:` line, in both places: the project's handoff folder (below) and `~/.claude/handoffs/`. If a path is given and the file belongs to another project, the script prints `continue: no (project mismatch)`, does not continue, and warns.

**Call the skills by their plugin names.** Type `/devenv:handoff` and `/devenv:resume-handoff`. The After Handoff and Before Handoff gates find the `/devenv:handoff` input in the transcript, as they find a `/handoff` input. The baseline no longer installs link commands for these two; only `/lean` keeps one, a `~/.claude/commands/lean.md` that passes its arguments on unchanged. A `handoff.md` or `resume-handoff.md` that an earlier baseline already placed in `~/.claude/commands/` stays there, so delete it by hand:

```markdown
---
description: Invoke the devenv:lean skill, passing the arguments through unchanged.
---

Call the `devenv:lean` skill with the Skill tool.
Pass `$ARGUMENTS` through exactly as given.
```

The continue decision of `/devenv:resume-handoff` still comes only from the arguments. Plugin skills are called as `/devenv:handoff` and `/devenv:resume-handoff`. `/devenv:lean-off` cannot be called through a link command, because the model cannot invoke that skill. Type `/devenv:lean-off` to turn lean mode off.

### The Handoff Folder
A new handoff goes to one fixed folder inside the project: `<main worktree>/.devenv-handoff/` (a linked worktree uses the folder of its main worktree). Outside a git repository there is nothing to ignore, so the handoff folder stays `~/.claude/handoffs/` as before. The folder holds `sessions/` (the handoff files), `history.md` (the history file) and `results/` (durable copies of live results). Git must ignore it: add the line `/.devenv-handoff/` to `.gitignore` (or to `.git/info/exclude`). Step 0 of both handoff skills prints a `handoff folder:` line that says `ok`, `home` (outside git) or `refused` with a reason. While the folder is refused (git does not ignore it, git tracks a file in it, a link leads out of the project, or git cannot be asked), `handoff_state.py --carry` and `--append-history` write nothing and exit 2, the checker fails a handoff file in it with the code `handoff-folder`, and a resume of a file in it prints `continue: no (handoff folder refused: <reason>)`. The older files under `~/.claude/handoffs/` stay readable and are not moved: a resume looks in both places and takes the newest file of the project. The first history write of a project copies its older history file into `history.md` once, so the history line numbers that older handoffs point to stay valid. The run log, the event log, the status file and the long-line files stay under `~/.claude/handoffs/.state/`.

### One Round Trip
`/devenv:handoff` (session A)

1. Run `handoff_state.py` once to get the state. The git summary is one line, and the file list goes to the status file. The previous handoff and history file paths also arrive here.
2. Read the rules files (user layer and project layer, at most 2).
3. Collect what the session knows. If there is a handoff being continued, copy its `Goal (carried)` exactly. Move each unresolved Live item of the previous handoff into this handoff, or close it in the history file.
4. Append one line per ended item that later steps do not use to the history file, and remove it from the body.
5. Write one handoff file.
6. Check it with `check_handoff.py`, and report the path and whether it is `Resume: ready`.

`/devenv:resume-handoff` (session B)

1. Run `handoff_state.py --resume` once. The script decides the following.
   - With no argument, or with a date or slug, it picks only this project's handoffs (by `**Toplevel:**`), from the project's handoff folder and from `~/.claude/handoffs/`.
   - If the chosen file is in a refused handoff folder, it prints `continue: no (handoff folder refused: <reason>)`, even with `--c`.
     - If a path is given, that file is used. If it belongs to another project, the script prints `continue: no (project mismatch)`.
   - It prints `continue: yes` only when the argument has `--c`, `--continue`, or the Korean word noted above.
   - If a file that is as new as or newer than the chosen one is dropped, it prints `WARNING: newer handoff skipped (<reason>): <file name>` and `continue: no (newer handoff skipped)`. Work does not continue even with `--c`. The reason is `no usable Exact Next Step`, `empty file`, `project unknown`, or `not valid UTF-8`. A file confirmed to belong to another project is not listed, and a path argument is not affected.
   - For each subagent it prints `live subagent: … -> returned / running? / lost / unknown`, at most 5 lines. Under a `lost` line it prints the item's `resume-from:` value (working tree · return file or `none` · remaining steps) when the handoff has one, and one `WARNING: lost subagent <name> has resume-from: …` line per such item (at most 3, then `… and N more`), so a cut-off lane is picked up from there instead of from the start. `/devenv:handoff` requires `resume-from` on each `Live subagents` item when it writes the file (`contract-resume-from`); runner and scheduled items do not have it, and an older file without it still resumes as before.
2. Read the rules files (0 to 2), then read the handoff file by its read plan: each `read plan: <k>/<n> file=… offset=… limit=…` range once, in order. A range holds at most about 20,000 tokens and ends at a `## ` heading when it can. A line over 2,000 characters is a range of its own, and a line over 25,000 tokens is read from its pieces in `~/.claude/handoffs/.state/<file name>.long.txt`.
3. Check the state of running work, read-only.
   - Subagents: decided from `ListAgents` and the `live subagent:` lines.
   - Runners: one read-only agent decides from `done-when`.
   - Scheduled jobs: not judged. The briefing lists them with `fires-at`.
4. Brief. The first item after the header line is the original goal (`Goal (carried)`).
5. If `continue: yes`, keep working without asking. Otherwise, wait after the briefing.
   - Order when continuing: `after-return` of `returned` items, then re-dispatch of `lost` items, then `Exact Next Step`.

### Structure of a Handoff File
| Part | Contents | When continuing |
|---|---|---|
| Header lines | `**Project:**` · `**Toplevel:**` (identifies the project) · `**Continues:**` · `**Session:**` · `**Topic:**` | `Continues` holds the path of the file being continued. `none` for the first one. `Session` holds this session's id, or `none` |
| `## Confidence` | `high` · `medium` · `low` | Decided anew each time |
| `## Session State` | Branch · HEAD · changed files · three Live fields (`Live subagents` · `Live runners` · `Live scheduled`) | Move each unresolved Live item, or close it in the history file |
| `## Goal (carried)` | `Origin` · `Goal` · `Done-when` · `Constraints` · `Changes` | Copy `Goal` and `Done-when` as they are. Change them only when the user says to. `Constraints` and `Changes` carry only what open work still depends on, each with the name of the decision or document that is its basis on the same line, without a history line number. The earlier entries stay in the history file. `none` means zero entries |
| Work record sections | What we are building · what worked · what did not work · discarded hypotheses · what has not been tried · state of files · decisions (`What` · `Why` · `How` table) · blockers | Move what has ended and what later steps do not use to the history file. Of what did not work and the discarded hypotheses, keep only this session's new items and the items open work leans on, in full. `--carry` stores the earlier items in the history file once and does not write them back into the body |
| `## Closed (pointers)` | The history file path and the keys of the closed items | Only when there are closed items |
| `## Reviews` | One row per review run of the session (optional, right after the decisions) | Not carried over. Keep the conclusions in the decisions |
| `## Exact Next Step` | What the next session does first | Written anew each time |
| `## Before Handoff` | One line per user message right before `/handoff` and per argument of it (optional, right before `## After Handoff`) | Read in the briefing. Not rewritten into the body |
| `## After Handoff` | One line per user message after `/handoff` started (optional, always last) | Read first in the briefing. Not rewritten into the body |

In the `Why` cell of the decisions table and the why line of an open item, the user's words are quoted as they were said. A reason that is the agent's own judgment starts with `agent:`.

### Context Carry-over
The original goal and purpose, and the context still in progress, are kept across the whole chain. Context that is finished or no longer needed is not carried. Context that is not carried is recorded in the history file and then forgotten.

| Item | Handling | Where |
|---|---|---|
| The original goal and done-when condition | The handoff that continues copies them as they are. It does not summarize them again | The `## Goal (carried)` section of the handoff |
| A change to the goal or done-when condition | Change it only when the user says to. Keep the date and the quote | `Changes` in `Goal (carried)`, and `Requirement Changes` |
| What was decided not to do, and what is out of scope | The handoff that continues carries only the entries open work still depends on, each with the name of the decision or document that is its basis on the same line, without a history line number. New items are separated by `; `. The earlier entries stay in the history file. To change the words of a carried entry, leave a `Changes` item with the user quote and `Constraints:` | `Constraints` in `Goal (carried)` |
| The previous handoff | Write the path of the file this session continued | Header line `**Continues:**` |
| An item that has ended and that later steps do not use | Remove it from the body and append one line to the history file | The history file, and `## Closed (pointers)` of the handoff |
| Failed methods and discarded hypotheses | Only this session's new items and the items open work leans on stay in the body, in full. handoff_state.py --carry stores the earlier items in the history file once and does not write them back into the body; nothing is deleted. | `What Did NOT Work`, `Discarded Hypotheses` |

#### History File
- The path is `history.md` of the project's handoff folder, `<main worktree>/.devenv-handoff/history.md`; outside git it is `~/.claude/handoffs/history/<folder name>-<first 8 characters of the project key hash>.md`, and the first history write in the handoff folder copies that older file once. `handoff_state.py` reports it on a `history file: <path> (exists)` or `history file: <path> (new)` line. With `(new)` the file does not exist yet, so create it. With `(exists)`, append to it.
- The line format is `<date> · <key> · <what ended> · <result or evidence path>`.
- The handoff skill only appends lines to the history file. It does not delete or edit existing lines.
- The resume skill does not read the history file by default. It reads it only when the `how` of an open item points to a history key. A shortened item is the exception: before it acts on something like the item's title, the skill reads that one history line by its line range (not in a report turn). The decision or document named in a `Constraints` entry is read only before work that the entry bears on.
- A handoff points to the history file with one line in the `## Closed (pointers)` section.
- `--carry` writes the items of the two accumulated sections as `<date> · <kind>-<first 8 characters of the hash> · <kind> · <item text>` (the text may hold ` · `). The checker matches each key of `Closed (pointers)` exactly with the second column of a line of this file.

#### After Handoff
A decision the user gives after `/handoff` starts is not in the file body. Two gates keep it from being lost.

- The handoff file has a header line `**Session:** <id>` (the `session id:` line that `handoff_state.py` prints in Step 0, or `none`) and an optional last section `## After Handoff`. Each user message after `/handoff` starts, whether typed, queued, or a dialog answer, gets one line there: `- 「<user message verbatim>」 → decision: <what changed and how>`. `→ decision: unchanged` is also a line. The body is not rewritten, and this section wins where it differs from the body.
- Writing gate: when `CLAUDE_CODE_SESSION_ID` is a UUID, `check_handoff.py` reads this session's transcript. It exits 1 with `after-handoff` when a user message after the baseline `/handoff` input (below) is not quoted in the section, and prints the missing messages verbatim (at most 5). It exits 1 with `contract-session` when `**Session:**` is missing or is not this session's id. It exits 1 with `after-handoff-work` when work after the baseline `/handoff` input is named neither by the name value of a Live item (`<name> (<id>)`; when both sides carry an id only the id counts; its after-return and other keys are plans and do not count) nor by a line `- <kind> <key> → <what came of it>` in `## Work After Handoff`, and prints each missing line. Work is a return, a dispatch, a write, a runner or a schedule; a Bash call is read per simple command, past shell keywords and wrappers, and only the command that runs a handoff script is left out. A teammate's plain-text message is not a return, and only a lane that writes the handoff file (full path), whose other writes are the procedure's own (under this home's `~/.claude/handoffs/` or the handoff folder of the file's `**Toplevel:**` project, a path with a `tmp` component, a handoff script's output), and that changes no git state is left out as the writer. The baseline is the last `/handoff` input that a whole write of the handoff file follows (a Write, a `>` redirect or `tee` without `-a`, by the session or by a lane it dispatched); an Edit, an append, a refused write, or a Write with no result does not move it. Without one, it is the input before the first call that names the file's full path; without that either, the last input, with `WARNING: after-handoff work: baseline not confirmed, last /handoff input used` when there were two or more (a typed `/handoff` line and the Skill call right after it count as one, and its arguments stay with that input). So a later `/handoff` that ended before writing the file does not move it, and the message gates take the same baseline. To check an older file by hand from another session, run the checker with `env -u CLAUDE_CODE_SESSION_ID` in front.
- Resume gate: when the file's `**Session:**` is a UUID, `handoff_state.py --resume` reads that transcript again. Messages that the section does not quote make `continue: no (unrecorded messages after handoff)` (with `--c` or `--continue` it is `continue: yes (<token>)` and the resume handles those messages first), and print `WARNING: N user message(s) after the last /handoff are not in the handoff file`. The briefing starts with an `AFTER HANDOFF:` block. Unrecorded work after the baseline `/handoff` input makes `continue: no (unrecorded work after handoff)`, after the message reason (also `yes` with a continue argument, the work handled first), and prints `WARNING: N work item(s) after the last /handoff are not in the handoff file` with a lane shown as `<name> (<id>)`; when it cannot be judged for a reason of its own, `WARNING: after-handoff work not checked: <reason>`. Five lines are shown, then `… and N more`; `--after-all` prints every message and work line.
- Degrade: when the transcript is missing, unreadable, too large, or in an unknown format, has no `/handoff` input, or has a second copy in the transcript folder (`projects/` of `CLAUDE_CONFIG_DIR` when it names a folder, and `~/.claude/projects/` only when that has no copy; the two are never joined; reason `more than one transcript for the session`), both gates print `WARNING: after-handoff messages not checked: <reason>`. Exit codes and `continue:` do not change.
- With the session variable, `handoff_state.py` in its default mode prints two more lines, `session id: <uuid>` and `transcript: <path | none (not found)>`.
- Accepted limit: the gates compare user messages and the work the transcript shows (returns, dispatches, writes, git calls that change state, runners, schedules). A decision that was reached but never typed is not caught, nor is work the checker does not read (the not-counted list of the handoff skill).

#### Before Handoff and Reviews
Two more optional sections keep what the session knew right before `/handoff`.

- `## Before Handoff` (right before `## After Handoff`): one line per user message right before the last `/handoff` input (the last 5) and per argument of that input. A line is `- 「<the user's own sentence>」 → reflected: <section title>` or `- 「…」 → unrelated`. `reflected:` names a `## ` section of the file exactly.
- `## Reviews` (right after `## Decisions Made`): one row per review run of the session: `- <agent id | runId> · <type> · <final verdict | running> · <adopted or rejected, one line>`. A review run is an Agent whose type, after its last `:`, contains `review`, `critic`, or `judge` or equals `architect` or `verifier`, and every Workflow run.
- Writing gate: when `CLAUDE_CODE_SESSION_ID` is a UUID, `check_handoff.py` exits 1 with `before-handoff` or `reviews` for each missing line or row. It exits 1 with `contract-next-step-deps` when a numbered `Exact Next Step` step after a 🔴 user step lacks `(independent)` or `(← n)`. When the transcript cannot be read, `WARNING: reviews not checked: <reason>` is printed and the exit code does not change.
- Legacy Korean markers from before 2026.11.10-5 are still accepted; CHANGELOG lists them.
- Resume: `handoff_state.py --resume` prints `before handoff: N user message(s)` with the messages (at most 6). It is display only, so `continue:` does not change. The briefing has a `BEFORE HANDOFF:` block and a `REVIEWS:` block.
- Size: the checker warns above 24 KiB (`WARNING: handoff file is <N> KiB (over 24 KiB)`).
- Long lines: the checker warns about a line over 2,000 characters (`WARNING: handoff line <n> is <N> characters (over 2000)`, at most 5) and the exit code does not change. `/devenv:handoff` wraps such a line at a single space into lines indented by two more spaces, and never cuts content. The head, quote lines, `## Before Handoff`, `## Work After Handoff` and `## After Handoff` are never wrapped. The readers join a wrapped value back with one space, so it reads the same.

### Exit Codes
These are the exit codes of `handoff_state.py`.

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | `--resume` found no handoff for this project |
| 2 | Usage error |
| 3 | The checker is missing or ended abnormally |
| 4 | Internal error (an unexpected exception). The last 5 lines of the traceback go to stderr |

These are the exit codes of `check_handoff.py`.

| Code | Meaning |
|---|---|
| 0 | Pass |
| 1 | Check failed. The list of problems is printed |
| 2 | Usage error, file missing or unreadable, or an unexpected error |

## Baseline
devenv ships a baseline that `scripts/baseline_sync.py` places under `~/.claude`. Nothing is written until you consent once with `/devenv:setup`.

Setup installs what the engine itself relies on without a question, and asks only about claims on how you work:

| Kind | What | Placed at |
|---|---|---|
| Always installed | One link command: `/lean` | `~/.claude/commands/` |
| Always installed | The rule for when devenv's Stop hook blocks for context, `context-stop-handoff.md` | `~/.claude/rules/` |
| Always installed | The fixed entry script `devenv_engine.py` (see "Fixed Entry Script") | `~/.claude/scripts/` |
| Always installed | The user rules file with the handoff additions and `## doctor-settings`, placed only when missing | `~/.claude/devenv.local.md` |
| Asked: 1. delegation (group `delegation`, recommended) | Ten agent definitions (one exploration tier, three implementation tiers, two review tiers, four adjudication tiers, each pinning a model family alias and an effort; see `baseline/files/agents/`), the rules `subagent-model-routing.md` and `main-session-scope.md`, and three block items: delegation structure, the cap on concurrent agents, and messages sent to a running subagent. Choosing it also turns on the Agent gate (see "Agent Gate"): every subagent call in every session names a model and an effort that match the type's pins | `~/.claude/agents/`, `~/.claude/rules/`, the block |
| Asked: 2. main session (group `main-session`, recommended) | The rules `parallel-first-main-role.md` (with the work order) and `user-input-visibility.md` | `~/.claude/rules/` |
| Asked: 3. block sections | The sections of the block between `<!-- DEVENV:START version=… -->` and `<!-- DEVENV:END -->` (49 items in 10 sections; recommended: Operating rules, Git hygiene, Coding guidelines). Single items can be added or dropped by id. With nothing chosen, `CLAUDE.md` is never opened | `~/.claude/CLAUDE.md` |
| Asked: 4. cross critic | The cross critic choice (see "Cross Critic"). Only with Codex is the quota check script `codex_quota.py` placed (group `codex`) | `## cross-critic`, `~/.claude/scripts/` |
| Asked: 5. second judgment lane | Which lane runs the second judgment of a unit: the engine default (recommended) or a lane on a model that spends many more tokens. Only another lane is shown, as two lines for you to put in the project's `.claude/devenv.local.md`; setup writes no file for it (the lane values are listed under the override points) | - |
| Asked when there is one | A file of the same name that already exists, and a line outside the block that says the same as a chosen item | - |
| Defaults, not asked | Context stop levels (`## context-guard`), lean keywords and limits, `## paths`, `## priority`, `## worker-rules`. Change them in those sections of `devenv.local.md` | - |
| Not shipped | Three personal policy lines (no AI attribution trailer, the self-learning log, the progress report format), kept in `baseline-candidates/claude-md-candidates.md` | - |

- First apply: `/devenv:setup` runs in this order, and writes only after you say yes. That yes is recorded as consent in `~/.claude/state/devenv-baseline.json`.
  1. The five questions, each with its recommendation and the reason in one line.
  2. A dry-run with your answers (`baseline_sync.py --groups … --sections …`).
  3. Files of the same name that already exist, only when there are any: one question for all of them, with all to the bundle version (recommended, after a backup), choose per file, or keep mine.
  4. Bringing `CLAUDE.md` up to date, only when a line outside the block says the same as a chosen item: one table of line number, line and item id, with remove all, choose lines, or keep them. `baseline_sync.py --outside-lines` lists the lines; the session proposes the matches and you decide.
  5. Apply or decline, then the cross critic answer is saved.
  6. A reminder that other sessions need a new session to read the changed files, that `/devenv:doctor` checks the result, and which `devenv.local.md` sections hold the defaults.
- Groups: a manifest line ending in `[<group>]` belongs to a group; a line without one is always installed. A block item with `requires: <group>` is in the block exactly while that group is chosen. The chosen groups are stored with the item choice and reused on every update, so their files and items follow the bundle. A group you leave out is never written; a file of it placed earlier stays where it is (the dry-run says `unchosen … placed earlier, left as it is`). A group the bundle adds later is never chosen for you: the SessionStart line and the doctor point at `/devenv:setup`. A state written before groups existed (consent recorded, no `groups`) is not read as "no group": updates write nothing and point at `/devenv:setup` until the groups are chosen there.
- Updates: after consent, the SessionStart hook compares the applied version with the plugin version. When they differ, it applies only the writes that conflict with nothing and names them in one line. When any conflict is open, it writes nothing and points at `/devenv:setup`. The line is shown to you and names the files it wrote. It never removes a line outside the block. A session whose plugin is not the installed plugin's folder (a development copy read with `--plugin-dir`, while the install record `~/.claude/plugins/installed_plugins.json` names another devenv folder) writes nothing there: it says so in one line when the applied version differs, and `/devenv:setup` still places the bundle when you ask. With no devenv entry in the install record, the update applies as above; a record that cannot be read, or whose devenv entry cannot be chosen, is treated like a different folder and the line says so.
- Your files win: a file you changed after devenv wrote it, and a file that existed before without a record, are reported as conflicts. They are overwritten only when you pick "take the baseline" in `/devenv:setup`. A file you delete after devenv placed it stays deleted (reported as `user-removed`) until you ask for it again in `/devenv:setup`.
- Placed files are changed through the plugin only: a Write, an Edit or a Bash command that writes or removes a file recorded in the `files` map of `~/.claude/state/devenv-baseline.json` or shipped under the plugin's `baseline/files/` (the agent definitions, rules, commands and scripts that `/devenv:setup` places), or that changes the block in `~/.claude/CLAUDE.md`, is refused in the main session and in subagents, whether the Agent gate is on or off (counter `guard` 18). A Write or Edit that leaves the block as it is passes; a Bash command that names `~/.claude/CLAUDE.md` as a target is refused whole. The call-time refusal covers Write, Edit and the Bash targets the evidence guard reads exactly (see "What the Hooks Do Not Stop"); a change made any other way is compared with the install record at the end of the main session's turn and blocks that stop, once per turn, for as long as it differs (see "Evidence Guard"). Two cases are compared with the session's seal instead and block once per change. For a file only the bundle lists (other than a bundled agent definition or the engine entry script), removing it or putting the bundle's own text back is no change. For a recorded file you list under `## baseline-skip`, every change during the session counts, its removal and a return to the recorded content included. Change a placed file in the plugin's `baseline/files/` and place it with `/devenv:setup`; remove one outside a session. A placed file you keep changed (Keep mine in `/devenv:setup`) without listing it under `## baseline-skip` blocks the end of each main session turn until `/devenv:setup` puts the bundle version back or you list it (see "Opting out of a file" below).
- The block is replaced whole on every write, rebuilt from your stored choice. Lines you edit by hand inside it are overwritten (the backup keeps them). An item that leaves the bundle is dropped with one line; an item the bundle adds is never chosen for you. A block you delete by hand comes back from the stored choice; to remove it for good, choose no item in `/devenv:setup`.
- Lines outside the block change only when you pick them in `/devenv:setup` as lines that say the same as a chosen item.
- Opting out of a file: open `~/.claude/devenv.local.md` yourself and list `- file: <path under ~/.claude>` under `## baseline-skip`. Only you edit this section, by hand: a session's Write, Edit or Bash call that would change it is refused, and your own edit while a session is open blocks the end of that turn once (`section changed`). A session that was open when you installed the version that guards this section may block once too, when the section was there already. Setup and updates then leave the file as it is, and its difference from the install record alone no longer blocks the end of a turn. When a listed file that the install record holds changes, is removed or appears during a session, that turn's end is blocked once, whatever the new content is (the recorded content too), and once the check has written its new seal, the new content is what it compares with. The list changes nothing for the devenv block of `~/.claude/CLAUDE.md`, for other evidence files or for the call-time refusal above. At a stop without a seal a listed file is compared with the install record as if it were not listed. When `devenv.local.md` cannot be read, it is compared with the install record and with the last check, and a difference from either blocks. A change made in a turn that is not compared (at or over the context block level, a user abort, a context-limit end), or after the session's last turn end, is not reported when that session does not go on: the next session starts from the changed content.
- `~/.claude/devenv.local.md` is your settings file: devenv places it only when it is missing and then leaves it to you. It is never tracked, overwritten or counted as a conflict (the dry-run shows `kept-user-file`), so your sections in it never stop an update.
- Backups: before a file is overwritten, a copy goes to `~/.claude/backups/devenv-baseline/<UTC time>/`. A failed backup writes nothing, and a failed write restores what that run changed. A read-only file, or one with another hard link, is refused and nothing is written.
- A moved configuration folder: when `CLAUDE_CONFIG_DIR` names an absolute folder that exists and is not `~/.claude`, `/devenv:setup` also places copies of the `agents/`, `rules/` and `commands/` files of the groups you chose, and of the CLAUDE.md block, in that folder, so that Claude Code there lists the tier agent types and reads the rules. The copies are a separate step after `~/.claude` is placed: a problem with a copy never stops, refuses or rolls back the files, the version or the backup under `~/.claude`. Each copy is tried on its own, and one that you changed or that was there without a record, a link, one that cannot be read or is no regular file, a CLAUDE.md there with broken markers or a block you edited, and a failed write are left as they are with one `copy-note:` line (setup never overwrites a copy, and `--take` and `--take-all` reach `~/.claude` only; copy the `~/.claude` file over it to follow the bundle again). An overwritten copy is backed up first, and the folder and the hashes are recorded in `~/.claude/state/devenv-baseline.json`. A relative value is not taken by setup (the handoff scripts take it from the current folder), nor a link, and a value that cannot place copies gives one `copy-note:` line. Only the apply reads the variable (never with `--home`); the SessionStart update, the dry-run and the doctor use the recorded folder, and the doctor warns with one line for each copy that is missing, differs, is older than the bundle or was skipped, for a recorded folder that is gone (restore it, or run `/devenv:setup`, which then retires the record), and for an earlier folder that still holds copies or the block (never deleted). The SessionStart line counts the copy problems. The engine, its scripts, the state and the Agent gate stay in `~/.claude`: the gate reads only the definitions under `~/.claude/agents/`, so a definition kept only in the configuration folder shows to the gate as a type with no definition. If you set up before this was added, run `/devenv:setup` once more.
- `rules/main-session-scope.md` is a strong default: with it installed, the main session delegates file reads and edits to subagents instead of doing them itself. Skip it with `## baseline-skip` to let the main session work directly.
- `rules/context-stop-handoff.md` tells the session what to do when devenv's own Stop hook blocks the end of a turn for context usage (see "Context Stop Hook").
- Not yet covered: a file that leaves the bundle in a later version, and the placed files and block after the plugin is uninstalled, stay where they are. Remove them by hand; the backup folder holds the earlier contents.

### Cross Critic
A cross critic is a second reviewer from another tool or model that reviews plans next to the critic lane of `/devenv:cycle`. Whether it runs is the `external-critic` override point (off by default), set in the user layer or the project layer; the project layer wins. The two names split one job: `external-critic` turns the lane on and names the command that must pass before a call, and `cross-critic` holds the tool, model and effort. Which one runs is your choice, asked once and kept in `## cross-critic` of `~/.claude/devenv.local.md` (user layer only).

- When you are asked: in `/devenv:setup` (question 4 of Step 1, saved in Step 6), and the first time a cycle calls the cross critic while no valid choice is stored. Setup shows the line `cross_critic.py recommend` prints, the engine defaults of `/devenv:cross-verify`, and you choose: `astra`, the newest astra model Codex lists (see below), at `medium` effort (recommended) or `high`, and `opus` at `xhigh` for a Claude model, whether it is the cross critic or the one used instead. A value you did not name is asked for, never filled in. The answer is saved in `## cross-critic` only: `/devenv:cross-verify` reads `## cross-verify`, so its Codex effort starts at `medium` and the skill's ladder raises it one step for a gate, hook or state change; to fix it, write `codex-effort` in that section by hand.
- The choices:
  - `provider: codex`: the Codex model and effort, plus the Claude `fallback-model` and `fallback-effort` used when the quota check fails, or `fallback-model: none` for no lane then.
  - `provider: claude`: a model alias and an effort (`low`, `medium`, `high`, `xhigh` or `max`).
  - `provider: none`: no cross critic.
- `astra` as a Codex model name is a family name that stays in the file as written and stands for the newest astra release in the model list Codex keeps (`models_cache.json` in `CODEX_HOME`, else in `~/.codex`). It works as `model:` of `## cross-critic`, among `codex-models:` of `## cross-verify` and as `--codex-model` of a call when the resolved release is among the candidates; without `codex-models`, `/devenv:cross-verify` uses it too. The name to hand to the runner or to Codex is the release `cross_verify.py resolve` or `cross_critic.py get` prints, never `astra` itself. Only listed `…-<release>-astra` entries count, releases compared as numbers. When the list gives none (missing, unreadable, or without such an entry), the engine's fallback, astra of release 6.3, is used with one `WARNING:` line. A choice saved with an exact model name keeps that model: change the line to `astra` to follow new releases. Limits: the list is what Codex last fetched, in a file Codex does not document, and a run that is cut and continued later takes the newest release of that later moment.
- `scripts/cross_critic.py get` prints one line: `provider=…` (exit 0), or `unset: ask the user` or `invalid: <reason>; ask the user` (exit 3); a stored `astra` is printed as the release. `set` checks the values, writes the section (`astra` as `astra`), and leaves every other line of the file as it was. `detect` prints `codex=found` or `codex=missing` from a PATH lookup. `recommend` prints the recommended model and effort of each lane, read from the engine defaults of `/devenv:cross-verify` with `astra` as the Codex model, and writes nothing. `check` runs the quota check script.
- The quota check script (`~/.claude/scripts/codex_quota.py`) starts `codex app-server` once and sends only `initialize`, `initialized` and `account/rateLimits/read`. No model turn is sent, so no tokens are used.
- Exit codes: 0 means every window is under 100% with no limit mark, so a call is possible. 2 means anything else: no quota left, Codex missing, not logged in, no response in 20 s, or a response it cannot read (fail-closed, one reason line on stderr). Call Codex only on exit 0, and never retry.
- Masking: `--json` output and the `--save <path>` file mask `accountId`, `email`, `token`, `accessToken` and `refreshToken` at any depth. `planType`, `credits.balance` and every other value stay as Codex sent them. Reset times show the system's local time zone with its UTC offset.
- Limits: the methods the script reads are not documented by Codex, so a Codex CLI update can break the check. It then exits 2 and the cross critic falls back. devenv never calls Codex itself; the project names that command.

### Cross-Verify Reads Outside the Work Folder
`/devenv:cross-verify` sends its codex reviewer a work folder that holds only the files of the run. `codex-reads` in `## cross-verify` of `~/.claude/devenv.local.md` (user layer only; the project file's section is never read) lists the files outside that folder the reviewer may still read.

- The engine default is the empty list (`CODEX_READS_DEFAULT` in `scripts/cross_verify.py`): no read outside the work folder is admitted. A value replaces that default as a whole, and `none` is the empty list. Write the line yourself in an editor: a file the list admits leaves the machine without the scan the work folder's files get, and the hooks refuse a tool call that writes the section (see "What the Hooks Do Not Stop").
- Grammar: `none`, or 1 to 10 comma-separated patterns such as `~/.codex/skills/*/SKILL.md`. A pattern starts with `~/`, its first part after `~/` has no glob, it has at least three parts, no `..`, no empty part and no `**`, and `*` matches inside one part only. A wrong value stops `scripts/cross_verify.py resolve` with exit 3 (`invalid: codex-reads: ...`).
- A pattern has no effect on the output folder, on `~/.claude/`, on a name starting with `<stem>-xv-`, or on the tool's session and archived session folders under the home folder (compared in lowercase).
- Not in use yet: `resolve` checks only the grammar, and the judging function `judge_command_text` is in the script, but no command of the skill calls it. Until a later change adds that command, the key admits nothing.

## Subagents and Instructions
The ten tier agent definitions of the baseline set `omitClaudeMd: true`. A subagent of those types starts without the instruction files and gets only what its task needs.

- Left out: the user's `~/.claude/CLAUDE.md`, the project's `CLAUDE.md` and `CLAUDE.local.md`, and the user's rules files without a path scope. Path-scoped rules files and managed policy files still load.
- Given instead: the definition's own `## Worker rules` section, and the order. The order states every project fact the task needs: paths, decisions, formats and prohibitions.
- The review and adjudication definitions write their whole verdict to a file only when the order has a line `Verdict file: <path>`. A path elsewhere in the order, such as where the main session will save the return, does not trigger it. With that line, the return holds only the first lines and the path, then the two closing lines; without it, the return carries the findings. The file is written with one Bash command, a heredoc into that path, and these definitions never run `review record`: the main session records each verdict. From a review definition, backticks, script names and quoted engine paths in the body are text, not commands; from another type, a body that also names a guarded place such as `~/.claude/` is still judged as written. If the hook refuses the heredoc, the verdict goes in the return between `--- verdict ---` and `--- end ---` and the main session writes it to the file. A lane whose `Verdict file:` key ends with `-structure` writes no file, as the order that `review record`'s `next:` line gives says (ahead of these definitions): it returns the whole verdict as its last message, and the main session records it with `review record --from-file`, which needs the verdict file not to be there yet. The read-only exploration definition has no tool that writes a file, so it writes none and its return is the whole answer. Every definition also tells its worker to end each return with two closing lines, `Key decision and why:` and `Order wrong or better way:`, after any end line the order fixes, such as the path. If the order asks for a line with the same meaning, that line is the closing line.
- Rules every worker must follow anyway go in a `## worker-rules` section of `devenv.local.md`, in the user layer, the project layer, or both. The SubagentStart hook `scripts/hook_subagent_start.py` adds them before the subagent's first prompt, marked `User layer (takes precedence):` and `Project layer:`, after a line saying that the order and the agent definition come first and that a project-layer line cannot cancel a user-layer line or a rule of the definition. A section runs to the next `## ` heading, so a `# ` heading inside it goes along.
- The project layer can be committed to a repository and edited by the model, so in a repository you do not trust it is a prompt injection path. To turn it off, write `project: off` in the user layer's `## worker-rules` section; the switch is read from the user layer only.
- The joined rules may hold 4000 characters. Over that, nothing is added (a cut rule would be half a rule), the hook prints one stderr line, and the doctor line `worker-rules` warns.
- The project layer is a file the model can edit. Keep guidance in `## worker-rules`, and enforce with hooks and checkers.

```
## worker-rules
- Run Python through uv, never a bare python3.
- Never write the word "simply" in a document.
```

- Not covered: built-in and plugin-defined agent types keep loading the instruction files, and the hook adds nothing to them by their type name. The hook acts for a subagent whose agent type is the name of a project or user agent definition with `omitClaudeMd: true`, and for a lane started with a `name`: Claude Code reports that name as the lane's agent type, and where the Agent gate is on it lets a name through only on a type that pins model and effort, as `<task>-<model>-<effort>` with those pins, so a lane named that way gets the rules when such a definition pins the same model and effort, whatever type the lane runs. Two cases the gate lets through still get nothing: a project definition that shadows a placed tier with other pins (the gate asks for the name of the placed pins), and the forced model variable `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` (the gate asks for the forced model in the name). A definition whose frontmatter cannot be read is matched by its file name, not by its `name:` line, so a type named by that line gets nothing when the two differ. Project definitions are found from the hook's working directory up to its git toplevel, so a linked worktree sees them only where `.claude/agents` is tracked, unlike the project rules file. Where the Agent gate is off for a repository a name is not held to that shape: a lane gets the rules there only when its name happens to have that shape and such a definition pins the same values, and any other name gets nothing. `omitClaudeMd` is ignored when an agent runs as the main session (`--agent`). Whether in-process teammates honor it was not checked.

## Work Order
The baseline rule `rules/parallel-first-main-role.md` sets how the main session orders several open requests.

- By default, work starts in the order it was requested. A free lane takes the earliest work with nothing blocking it.
- Related work goes root first: a dependency (B uses A's result) puts A first, a conflict (the same files, clone or branch) runs them one after the other, and work from the same cause starts with the work that solves the cause.
- Work waiting for the user's answer is skipped, not blocking the rest. Running work is never interrupted: when something must come earlier, the running work finishes its current step and does not start the next one.
- A changed order gets a one-line reason in the remaining-work table. Possible data loss, a leaked secret or a production outage comes before any order.
- The remaining-work table has one row per dispatch. It is the output of `devenv_engine.py lanes table`, not a hand copy (see "Lane Ledger").
- A waiting row names its blocker with evidence: the running lane it waits for, the files it shares with that lane, the user question it waits on, the concurrency cap, or an outside reason stated in a sentence. The main session being busy is not a blocker; a row without evidence is dispatched. The Stop hook enforces the ledger's part of this (see "Lane Check at the End of a Turn").
- Where `## project-off` turns the lane check off for a repository, that repository's own ledger holds the remaining-work table instead of the lane ledger.

A `## priority` section in `devenv.local.md` adds classes, highest first. The project layer's section wins whole over the user layer's. Within a class, the default order applies.

```
## priority
1. developer-release: what ships to developers and issues they reported
2. tooling: the improvement tools
```

- A line is `N. <id>: <description>`, the id lower-case letters, digits and `-` (at most 40 characters). A bad, repeated or empty line is dropped with a warning; at most 9 classes; a section over 2,000 characters is not used.
- `rules_layer.py priority <dir> [--home <dir>]` prints the layer and the classes, or `none`. The SessionStart hook adds one block to the session's context when a section applies, and the doctor line `priority` shows it.
- The order is not a safety device, and the project layer may set it: the model can edit that file. The rule is a convention the main session keeps; no hook enforces it.

## What the Hooks Enforce
The large Read and report turn refusals of `hook_read.py`, the Bash output replacement, the digest of a text a subagent wrote, the return length gate, the task gate and the prompt note act only in a project or session where lean mode is on. The rest do not depend on it: the other refusals of `hook_read.py` (the lean-off guard and the evidence guard among them), what the Agent gate refuses and lets through (only its note on the length of a call's prompt needs lean mode on, see "Order Check"), the Stop hook (see "Context Stop Hook"), the SubagentStart hook, the saving of subagent replies, and the SessionStart baseline update and notices. Lean mode is on by default: in every project and every folder, inside a git repository or not, unless the user turned it off for that project with `/devenv:lean-off`, which records `on: false` in the state file. `/devenv:lean` turns it back on (this project and every folder inside it, in every session) and `/devenv:lean session` for this session only. `/devenv:lean status` reports the state without turning it on. A session opened in a folder above a project that is off, such as a home folder or an outer repository, is a project of its own and stays on.

| Hook | Event | While lean mode is on |
|---|---|---|
| `hook_read.py` | PreToolUse (Read, Write, Edit, Bash) | Refuses a Read of a text file over 32 KiB or 400 lines unless it asks for a line range within the limit, counted in lines and in the bytes of the selected lines. In a report turn, refuses the main thread's Reads outside the `/devenv:resume-handoff` read plan (see "Full-Answer Keywords"). Refuses a Write or Edit of the lean state file and a Bash command that runs the state tool's `lean off` (see "What the Hooks Do Not Stop"). Always, lean mode on or off and in subagents too: refuses a change to a session transcript, to the review exemption file, to the review round ledger and its kept copies or to the lane ledger folder, and a lane ledger change or a review record from a subagent (see "Evidence Guard"), and any change to a file the baseline placed under ~/.claude or to the devenv block of ~/.claude/CLAUDE.md (see "Baseline") |
| `hook_bash.py` | PostToolUse (Bash, Read) | Replaces Bash output over 16 KiB or 200 lines with its first 40 lines and the path of a file holding the full output. Replaces a text a subagent wrote, opened whole and over 30 lines or 2,500 characters, with a digest that carries its line numbers, and cuts a part of it at 100 lines or 6,000 characters. A Bash output over 4,000 characters of a command that opens such a text among other commands keeps its start and its end (see "Texts a Subagent Wrote") |
| `hook_return.py` | SubagentStop, PreToolUse (SubagentHandback) | Saves each subagent reply in every project, lean mode on or off. Only while lean mode is on, sends one over the layer limits `return_lines` and `return_chars` (30 lines and 2,500 characters by default), at SubagentStop a saved one that is neither a pointer nor a peer handoff turn's and is over 1,200 characters from a type with the core rule, one without a check mark, or a pointer reply (a `return file:` line from a type with the pointer rule) over 8 lines or 1,200 characters (the smaller layer limits when those are lower) or naming no non-empty file, back once to be rewritten |
| `hook_session_start.py` | SessionStart | Reminds the session that lean mode is on, and reports the start load when it is over 48 KiB. While the project has no entry (on by default), the reminder is `lean-mode: on (default)` with the limits and `/devenv:lean-off`, shown to the user too |
| `hook_prompt.py` | UserPromptSubmit | Adds a note for the turn when the user's message holds a full-answer keyword or a report phrase or is a question, and marks a report turn on a report phrase (see "Full-Answer Keywords"). Marks a turn in which the user asks for a whole text (see "Texts a Subagent Wrote") |
| `hook_context.py` | Stop | Not tied to lean mode: the context stop (see "Context Stop Hook") and the lane check (see "Lane Check at the End of a Turn"), then the removal of the report-turn marker when a main-thread turn ends |
| `hook_subagent_start.py` | SubagentStart | Not tied to lean mode: hands `## worker-rules` to subagents whose definition sets `omitClaudeMd: true` (see "Subagents and Instructions") and leaves a lane marker line, both on every SubagentStart of that subagent, resumes and messages to a teammate included |
| `hook_agent.py` | PreToolUse (Agent, Task) | Its refusals are not tied to lean mode, only its note on a call's prompt over 800 characters is (see "Order Check"): where the delegation group is installed, refuses a subagent call without `model` or `effort` or with values other than its definition pins, a name or fork that breaks its rule, a review call with an unrecorded verdict or past the round cap without its exemption (it runs `exempt-check` then), an order whose `## dispatch-check` command fails, and a call it cannot judge (see "Agent Gate") |
| `hook_usage.py` | UserPromptExpansion, PreToolUse (Skill) | Not tied to lean mode, and blocks and changes nothing: while developer mode is on, leaves one usage line per call of a devenv skill (see "Developer Mode and the Run Log") |
| `hook_tasks.py` | PreToolUse (TaskCreate, TaskUpdate) | Refuses a call whose task subject is over 80 characters (a fixed limit), from the main thread and from subagents, whatever other fields it has: a subject is sent to the model again with every task reminder. Nothing of the refused call is saved, and the same call with a subject of at most 80 characters passes (leave a margin, characters are easy to miscount), unless it is a new task on a full list (below). The refusal says how to send that call again (a shorter subject, the cut text at the end of the description); the hook moves no text, so whoever sends the call again moves it. It also refuses a `TaskCreate` of the main thread while the task list already holds 12 rows or more, finished ones included (`task_rows` in `## lean-limits`, 48 at most): Claude Code sends every row to the model again with each task reminder. A teammate with its own session is not refused for the number of rows (the records of its transcript name its team and itself); a long subject is refused for it too. The rows are counted in the main transcript, from the last task reminder and the task calls that succeeded after it. The refusal names the finished rows and how many rows to take off; once those calls have returned, the same call sent in a new message passes. A new task with a subject over 80 characters is refused for the subject alone, without the rows being counted; they are counted when it is sent again with a shorter one. The hook never deletes or changes a task, and a `TaskUpdate` is never refused for the number of rows. A project that runs a team from its task list raises `task_rows` |

- The Read and Bash hooks act on the main thread only. A subagent can still read what its task needs.
- Binary files and files under `~/.claude/handoffs/` are not refused. A line range of another large file passes only when it is at most 400 lines and its selected lines are at most 32 KiB.
- The limits come from the `## lean-limits` section of the rule layers (see "Rule Layers").
- A lean state file that cannot be read is `unknown`, not off. The Read, Bash, return length, task and prompt hooks judge it as on and give a visible warning (the prompt hook a stderr line), so breaking the file does not turn the limits off.
- On bad input or an internal error a hook exits 1, which Claude Code shows as a non-blocking hook error. `hook_usage.py` is the exception: it always exits 0 and says nothing.

### Texts a Subagent Wrote
With lean mode on, the main session gets the core of a text a subagent wrote, not all of it, and opens the lines it needs.

| How the main session opens the text | What it gets |
|---|---|
| Whole: a Read without `offset` and `limit`, or a command that is `cat <file>` and nothing else | Up to 30 lines and 2,500 characters: the text. Over that: a digest within that size |
| Among other commands: any other Bash command that names such a text (`cd … && cat`, a pipe, `sed -n` with `ls`, several files) | A stdout up to 4,000 characters: as it is. Over that: its start and its end within 3,000 characters, and one line that names the lines between and the saved full output |
| A part: a Read with `offset` or `limit` | Up to 100 lines and 6,000 characters: the part as it is. Over that: its first lines, and the `offset` of the next part |
| A whole Read of a text over 400 lines or 32 KiB | Refused as before. The refusal starts with the way in: `cat <file>` for the digest, or, over 28,000 bytes, a `grep` for the outline and the range of the text's end |

- A text a subagent wrote is a saved return, a `.md` file with `-verdict` in its name, a verdict of the cross-verify
  runner (`<stem>-xv-codex-<n>.md`, `<stem>-xv-claude-<n>.md`), or a `.md` or `.txt` file that a subagent's Write or
  Edit changed in the last 14 days (today among them), in any session.
- These always come whole: a file git tracks, any other kind of file, `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`,
  `MEMORY.md`, `SKILL.md`, `requirements*.txt`, and a file in a `.claude` or `.devenv-handoff` folder (a saved return
  aside). For a link, the name and folders of the link and of the file behind it both count. When git does not answer
  within 2 seconds, the text comes whole.
- A digest picks lines by how they start, not by what they say, and shows them in the order of the file. Places go to
  the first three text lines and the last two, the lines that start with a severity (`H1`, `- [M] …`, `| L2 |`), H
  before M before L, the `C<n>` rows from the last one back, and the headings; the line after each heading fills the
  room left.
- Every line it shows starts with its line number in the file (`line 17: …`). A long line keeps its start and its end
  and says between them how many characters are left out (`… [350 characters] …`); a line without that mark is the
  file's line as it is.
- The last line names every text line that is not shown (`not shown: lines 7-10, 14 …`), or says `not shown: no line`.
  The second line gives the two ways to open them: a Read of a part, or the `sed` command that prints one line whole.
- When a `cat` of such a text also prints so much to stderr that the output is over the general Bash limits, stderr is
  cut to its first 10 lines and the path of the full output.
- A shell output opened among other commands is shortened by place and size alone: whole lines from the start (two
  thirds of the room) and from the end, the first line of a side cut as above when it does not fit. The line between
  them (`[devenv] lines 21-52 of 60 not shown; full output: …`) gives the numbers in the saved file, so a Read with
  its `offset` and `limit` opens what is left out. stderr comes as under the general limits. The text is known by a
  `.md` or `.txt` name in the command (the first 8), read from the current folder or a `cd` folder written in it
  (the first 3). A command that runs `python` or `uv` comes as before, so no row of a test run is left out.
- To get a text as it is, ask for it: `full text` or `verbatim`, or one of five Korean phrases listed in README.ko.md. A
  phrase with `do not`, `don't`, `never` or `without` in the 20 characters before it, in the same sentence, does not
  count. Until your next message, or for 60 minutes, only the general limits hold (400 lines or 32 KiB for a Read, 200
  lines or 16 KiB for Bash). In a report turn a Read still follows the report turn's rule.
- A subagent always gets the text itself.

### Agent Gate
`hook_agent.py` checks every subagent call (the `Agent` tool, and `Task`, its older name) on an install where you chose the delegation group in `/devenv:setup`. It reads that choice from `~/.claude/state/devenv-baseline.json` and the group of the agent definitions from the bundle manifest, at run time. Elsewhere it does nothing. Lean mode does not change what it refuses or lets through; the note on the length of a call's prompt (see "Order Check") comes only where lean mode is on.

| Refused | Reason shown |
|---|---|
| A call that does not name `model` or `effort` (`statusline-setup` and `fork` are exempt from this and the pin and name rows only; review rounds and order checks judge them too; a call without `subagent_type` is `general-purpose`) | The missing argument and the type |
| A call whose type resolves to a definition (as `agent-def` resolves it) that pins `model` or `effort`, with other values in the call | The pinned values, the definition path, and the values given |
| A `fork` call whose prompt has no line `FORK_REASON: conversation-context` | The line to add |
| A call with a `name` whose type's definition does not pin both `model` and `effort` (no definition, one pin, or `model: inherit`): such a type is spawned without a name | The name and the type |
| A `name` that is not `<task>-<model>-<effort>` (lower-case letters, digits and single hyphens, at most 64 characters), or whose model and effort are not the pinned values | The name and the values it should carry |
| Where the project layer's `## naming` holds `description: required`: a call without a `name` (absent or blank) of a type whose definition pins both `model` and `effort`, whose `description` is empty, blank or fails the name checks of the row above (with `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` on, the forced model's token; with it on and no `CLAUDE_CODE_SUBAGENT_MODEL`, no call is held, nor where the model that runs has no name token, such as `opus[1m]` or a Bedrock id, where the first such call of a session gives one `WARNING:` line naming the model and the way to have descriptions checked: a model alias that is a name token) | What is wrong with the description, and the way out: pass a `name`, or write the description as `<task>-<model>-<effort>` |
| A call of a type whose definition sets `devenv-requires-line: <label>`, without exactly one prompt line `<label>: <number>` (the bundle sets it on its upgrade tier, with the label `Upgrade basis`) | The label and what the prompt holds |
| A review call (a prompt line `Verdict file: <path>`) while the verdict at that path is not recorded under that key, while a reserved round of that key wrote its verdict and is not recorded, past the `## review-rounds` cap without an exemption for that round (the one confirmation round after a round that reached the cap with H above 0 is not past it), or while the previous call of that key is still running | The key, the round, and the command to run (see "Review Rounds") |
| A call with a prompt line `Order file: <absolute path>` when a `## dispatch-check` command exits other than 0 or cannot run | The command, its layer, the exit code and the first 3 output lines (see "Order Check") |
| A call for which the gate would read the `## dispatch-check` commands (an `Order file:` line, or a type that asks for it) where the project layer file holds a `command:` line and may come from the repository and not from the user; no command of either layer runs | The file, why it is not taken as the user's own, and what the user does, without the command's text (see "Order Check") |
| A call from a subagent (the input carries `agent_id`) whose prompt has an `Order file:` line, or of a type that asks for that line, while a `## dispatch-check` command is set | That only the main session dispatches an order |
| A call of a type whose definition sets `devenv-requires-order-line: Order file`, without exactly one prompt line `Order file: <absolute path>`, while a `## dispatch-check` command is set for the call's folder (the bundle sets it on its three implementation tiers) | The key and what the prompt holds |
| A call with an `Order file:` line whose value (backticks around it dropped) holds `-order.md` in any case but does not name an order file on disk: made into a path (`~` expanded, a relative path from the cwd), it must end in `-order.md` and be a regular file (a link followed) that can be read, and every name on it, with the links followed, must be written as its folder lists it (a name the disk keeps decomposed matches after NFC). A quoted path, text stuck to the path, a missing file and a name in another case than on disk are refused; a path with a space passes. Each such line is judged, before the structure gate, the seal and the `## dispatch-check` commands, with or without a command. A value without `-order.md` is not judged by this row | The line, and that it holds only the path of the order file, each name as the disk lists it |
| A call (from a folder in a git repository, a `## dispatch-check` command set or not, judged after the commands) whose `Order file:` names an order directly in an area folder of records_root (`<records_root>/<area>/<name>-order.md`) that has no seal `<improve_root>/state/dispatch-seal/<name>.json`; an order elsewhere, or one whose records_root does not resolve, is not judged | The order, the seal path and the `dispatch order` command to run first (`--dry-run` writes no seal) |
| A second judgment of a unit whose type is not the project's second-judgment lane (the lane `devenv_engine.py second-judgment` gives for the repository of the call's folder): a call of one of the second-judgment agent definitions the routing rule lists, or a call of any type whose `Verdict file:` names a file whose review key ends in `-judge` (a `<name>-judge-verdict.md` file with its `.r<N>` rounds, or a `<name>-judge.md` file; the key is the file name without `.md` and `-verdict` or `-verdict.r<N>`). A call of one of those definitions without exactly one such line. Where that command cannot give a lane (exit 3), every such call. Where the lane is `cross-critic`, the outside review tool, every such call of any type, with one added sentence that names the cross-verify runner and `review record`; no round is reserved. Judged before the other rows, for the exempt types and in subagents too | The lane and where it comes from, or the reason the lane cannot be read, or the line to add |
| Where the gate is on, a call it cannot judge | `the Agent gate cannot judge this call:` and what broke |

- Type names are compared as Claude Code compares them: surrounding space dropped and case ignored (`Worker-A` is the `worker-a` definition), the plugin prefix and the exempt types included. `agent-def` compares the same way.
- A pinned full model id (`claude-opus-5-5`) matches its alias (`opus`); `model: inherit` pins nothing. A type with no definition, or with no pinned value, is checked for the two arguments only. In a name the model token is the alias: `fix-auth-opus-high` for a type pinned to `claude-opus-5-5` and `high`.
- Calls made inside a subagent are checked too: the hook input then carries `agent_id`, and Claude Code lets a subagent start subagents up to its depth limit.
- Fail-closed: where the gate is on, a call it cannot judge is refused, and the reason names what broke: an unreadable or malformed state file, an unreadable manifest (the bundle's, or a plugin's `plugin.json` that is there), definition, install record, rules file, round ledger or verdict, a link in the round ledger's path, bad input, unknown arguments, or an error in the hook. A call goes ahead unjudged only where the gate is off, or where the state file does not exist. The doctor line `replay-agent` checks the gate. To keep working in one repository while a cause is fixed, list it under `## project-off`.
- A state file whose `consent` is not true or false, or whose `groups` is not a list of names, is such a refusal, not a silent off. The evidence guard refuses tool calls that change the state file or the agent definitions the baseline placed (see "Evidence Guard").
- Another definition with the name of one the baseline placed (in a project `.claude/agents/` folder, or a second file under `~/.claude/agents/`) that drops or changes the pins does not loosen the gate: the call is judged on the placed definition's pins and its `devenv-requires-line` and `devenv-requires-order-line`, with one warning line naming the hiding file when the pins differ. The placed file itself, changed by hand, is the reference.
- Off for one repository with `## project-off` in the user layer (see "project-off"). The first call there that the gate skips in a session shows one notice that the gate is off in that repository; a marker under `~/.claude/state/agent-gate-off/` remembers it per session. Without a session id, or when the marker cannot be written, the notice shows on every call.
- Messages: the gate appends a line for each named lane it lets through to `<improve_root>/state/lane-units.tsv` (its name and the units of its `Order file:` and `Verdict file:` lines), and refuses a SendMessage of the main session to a lane whose newest line there names a unit the structure review refuses (see "Review Rounds"). Limits: a lane's line is found by its name only, not by session or time, so a message to another session of the same name can be judged by an old unit; a message sent from a folder in another repository than the dispatch's is not judged; the file is never trimmed and keeps growing; a dispatch this gate let through and another hook then refused still leaves its line. A lane without a name gets no line, so it is no target of this message check or of the structure review's pairing of lanes.
- `description: required` is the one line of `## naming` the gate reads, from the project layer only: that key in the user layer, or with another value, shows one `WARNING:` line and is not applied; the other lines of the section are the cycle skill's text and give no warning. A type defined only in the `CLAUDE_CONFIG_DIR` folder has no definition for the gate (it reads `~/.claude`), so it counts as a type without pins and this check does not hold it. The gate reads the rules files for this line only in a call it can hold whose description is off the rule (no `name`, a type that pins both, and not `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` without a model); every other call is judged without them. There an unreadable project layer refuses the call with the file's path and the way out (fix the file, or pass a `name`), an unreadable user layer gives one `WARNING:` line, and a project candidate that is the user file itself (a working folder of HOME outside git, links followed) is not read as the project layer.
- Not checked: managed settings and the `--agents` flag (their definitions are not read), and whether the model a call names is the one that ran.

#### Review Rounds
A call whose prompt has one line `Verdict file: <path>` (the field the review agent definitions write their verdict to; a relative path is read from the call's folder) is one round of a review target. Its key is the file name without `.md` and without a `-verdict` or `-verdict.r<N>` ending: `plan-review-verdict.md` and `plan-review-verdict.r2.md` are both `plan-review`. A `.r<N>` ending marks the next round of the same review lane; a second lane writes its own file name (such as `<key>-second-verdict.md`; `-judge-verdict` is the name of a unit's second judgment, which the Agent gate holds to the project's lane), so it is its own key.

```
<python> ~/.claude/scripts/devenv_engine.py review record <dir> <verdict file> [--key <key>]
<python> ~/.claude/scripts/devenv_engine.py review status <dir> [--key <key>]
```

- Record each verdict before the next review call with the same file: the gate refuses the call while the verdict at that path has no row. While a reserved round's verdict file differs from its bytes at the reservation, every next call of that key is refused until that round is recorded, whatever path or time it has. `review record` reads `H n · M n · L n` from the verdict's second line, writes one row to `<improve_root>/state/review-rounds.tsv` (key, round, H, M, L, sha256, UTC time, kept copy), keeps a copy of the verdict under `<improve_root>/state/review-archive/`, and prints the next step. An H finding is written as one line `{H, …}` (only a `- ` and a round tag such as `[H new]` before the `{`, and the closing `}` ending the line but for one mark such as `(read)`) that holds an evidence field: `regress:`, `class:` with `origin: <path:line>`, or `quote:`. When a review lane's reply names its verdict file and line 2 there says H 1 or more, the return gate sends the lane back once when such lines are not as many as line 2's H or one of them has no field; the send-back names line numbers, not the verdict's words, and goes out only from a stop the gate otherwise passes (a stop already continuing after a send-back passes, so a chain of stops is sent back at most once). `review record` never reads the findings: it records line 2 as it is and refuses no verdict for its findings, so an H the lane leaves without a field, in any shape, counts as H and holds the close (a lane that has no field lowers the finding to M or L itself and fixes line 2). Verdicts with H 0 and structure verdicts are not checked by the gate. The same bytes recorded again under the same key write nothing; under another key they are that key's round. A kept copy is named by a hash of its key, counts above 999999 are refused, and no link below the repository toplevel is followed to the ledgers. `review status` lists each key with its rounds. Round 1 of a second-judgment key (one that ends in `-judge`) is recorded only when the Agent gate reserved its round 1 for a call of the project's lane (see "Agent Gate"); later rounds of that key, such as a confirmation round, need no new reservation, and where the gate is off this check is off too. Where the project's lane is `cross-critic`, no reservation is made or taken: every round of a `-judge` key, the gate on or off, is recorded only from the cross-verify runner's stage 1 answer (see "The second judgment on the outside review tool").
- One round runs at a time per key: a call that passes reserves its round in `<improve_root>/state/review-running.tsv`, and another call of that key is refused until the round is recorded; a reservation within the cap whose verdict file is unchanged also lapses after an hour. A call another engine rule refuses reserves nothing.
- Limits of the reservation: a reservation past the cap does not lapse with time; it ends when its round is recorded. If its verdict is lost, write a new verdict with different bytes to that file and record it (it counts as a round), or the user deletes review-running.tsv by hand. A round that never ran is cleared only by the user deleting its reservation; never write a verdict yourself to clear it. Within the cap a round without a record reopens once an hour: a verdict that was written and then removed, or restored to its reserved bytes, looks like a round that never wrote. Deleting the file lifts the reservations of every key, not only the stuck one.
- The cap is `rounds: <n>` in `## review-rounds` (1 to 10; the engine default is 1). The user layer sets it, for every repository or for one (next line); the project layer may only lower it. When the round that reaches the cap is recorded with H above 0, one confirmation round follows without an exemption: it checks only that these findings are closed and is not counted against the cap, and `review record` points at it. Past the cap (more rounds than the cap, or as many with H 0 in the last one) the gate runs `exempt-check --require-key-in-question` for the next round number and lets the call through only on exit 0 (see "Review Round Exemptions"). The refusal spells out the steps itself, because `/devenv:cycle` is user-invoked and no skill the model can call: a question dialog naming the key and the round with the first option labeled exactly `Run round <N> once` (only an answer in that dialog that is exactly the label counts, never a sentence typed in the conversation), then the `exempt-record` command with the toplevel, key, round and session filled in, and as the other way the user raising the cap in the user layer by hand, with the line for this repository named first and `rounds:` second (a lower project layer `rounds:` stays the cap; the session never edits it).
- A cap for one repository is the line `<absolute path>: rounds <n>` in the user layer's `## review-rounds`, for example `/home/me/work/repo-a: rounds 3`. The order is the engine default, the user layer's `rounds:`, the line of the current repository, then the project layer, which may only lower the result; a line for another repository changes nothing here.
  - The path rules are those of `## project-off`: the main worktree's absolute path without `~` or `..`, a link in it resolved first, and a linked worktree or a subfolder counted as that repository. A line with a linked worktree's own path applies nowhere.
  - A wrong line is dropped with a warning on stderr from `review record` and `review status`: a path that is not absolute, a value outside 1 to 10, or `rounds: <n>` or `round <n>` after the path. Such a line in a project file is not read and warns.
  - More than one line for one repository, a wrong one included, warns and never raises the cap: the cap is then the lowest of their valid values and of the user layer's `rounds:` (the engine default without one). A line that reads as two paths (a folder name with `: round` in it) warns too and may only lower the cap.
  - Limit, the same as for `## project-off`: a worktree of a bare repository is known by the folder that holds the bare repository, so all bare repositories in one folder share one line. A linked worktree of a submodule is known the same way, by the folder that holds the submodule's git folder (`.git/modules` of the outer repository), so the linked worktrees of the submodules kept there share one line.
- The ledger sits next to the exemption file and, like it, is read from the main worktree. In a folder that is not in git the ledger has no place: the gate does not count rounds there and lets the review call through with one line saying so. The model, effort and name rules still apply there.
- The ledger and its kept copies are evidence: a tool call that writes, removes or moves them is refused, and only the main session records a round, so `review record` from a subagent is refused (see "Evidence Guard"). The user layer's `## review-rounds` is guarded like `## project-off`: a Write or Edit that changes it, and a Bash command that names the user layer file with `review-rounds` or `rounds`, are refused.
- Structure review: at the third verdict with H above 0 of one unit (a key without its `-goal`, `-judge` or `-structure` ending), `review record` points at a structure review, and the gate refuses the unit's orders and review rounds until a structure verdict `<unit>-structure-verdict.md` is recorded from a review lane's saved return (`review record --from-file`) and its chosen option is written in `main-<unit>.md`. The user's word, asked in a question dialog, opens the unit unless `user-open:` in `## review-rounds` of the project layer turns that way off. Limits:
  - Order: dispatch the structure review lane only after every verdict of the unit is recorded. A lane started before a verdict of the unit is recorded has its structure verdict refused by the N check, and the gate refuses a new lane while the round the refused lane reserved holds (within the cap up to an hour, past the cap until the user clears it). A structure review call made while a round of its unit is unrecorded passes with one advice line of two facts: that round is reserved and unrecorded, and the N check refuses the structure verdict of a lane not started after every row of its unit. The refusals say what to do next.
  - `-structure` is a reserved key ending: a project whose usual review writes `<name>-structure-verdict.md` cannot record it as a plain review round.
  - `rounds:` is read from the project layer of the call's worktree, and `user-open:` from the main worktree's file only, so in a linked worktree with its own project layer file the two can come from different files.
  - Two or more lines that name user-open anywhere in that file (a comment or an example included) turn the user's way off, even with a `user-open: on` line; the refusal says so.

| Exit | `review record` and `review status` |
|---|---|
| 0 | Written, already recorded, or printed |
| 2 | Usage error, a verdict that cannot be read or has no `H n · M n · L n` second line, or a key that is not a key (letters, digits and `._:/@+-`), round 1 of a `-judge` key with no reservation of the Agent gate, or a `-judge` verdict file recorded under another key with `--key` |
| 3 | The paths do not resolve, or the folder is not in git |
| 5 | A ledger line that does not parse, or a kept copy already there with other bytes |

#### Writing an Order Template
`dispatch plan <area folder> <name> --tree <worktree | .> --paths <path>[,<path>...] [--raise <grade>] [--dry-run]` proposes the grade of a write list, prints the procedure of that grade and writes the template of an implementation order, `<area folder>/<name>-order.md`. The main session runs it, fills the goal, the decisions and the context, and then runs `dispatch order` (below).

- The area folder is a folder directly under records_root with an area name (`[a-z][a-z0-9_-]`) and is not the `state` folder of improve_root. The name takes ASCII letters, digits, `.`, `_` and `-`, with no `..` and no leading `.`, and is refused, as the order check refuses it, when it ends with `-judge`, `-goal`, `-main` or `-structure` or starts with `main-`. `--tree` is the worktree the paths belong to, read relative to the repository root as the order reads its tree, or `.` for the engine repository; `--paths` are the write list paths, relative to that tree. An argument with `~` of a user that does not exist, or with a character that cannot be written as UTF-8, is a usage error. A seal of the same name that another area's order owns, or that cannot be read, refuses the name: seals share one name space across areas.
- Grade: it builds the write list (the paths, a path that is a folder of the tree written with its `/`, a branch item with one commit and, when the tree is not there yet, its new-worktree item (`KO_WORDS` "new"), so the close takes the worktree the lane makes, in the tree's fragment, the return file in the engine repository fragment) and reads it with the function `dispatch order` uses, from the template's bytes in memory, so its `grade:` line is the one `dispatch order --dry-run` prints for the template. `--raise <grade>` (① to ④, or 1 to 4) above the proposal becomes the header grade; below it, `plan` fails: it does not lower a grade (lower the header in the template and write the lowered-grade line). A path that cannot be resolved or a wrong `## grade-gates` line fails, and nothing is written.
- Procedure: one `procedure: <step>` line per step, the engine's role words only; ` (+1 confirm)` marks a step a confirming round follows. ① `implement`. ② `implement`, `review (+1 confirm)`. ③ `plan`, `goal-review`, `implement`, `review (+1 confirm)`. ④ `design main`, `goal-review (+1 confirm)`, `implement`, `review (+1 confirm)`, `second-judgment (+1 confirm) <lane>`. The code names no lane type: the second-judgment step names the lane it reads from `## second-judgment` at run time, or `unavailable` in its place when it cannot be read (the confirming round stays, and `plan` does not fail). After the procedure lines come `lanes:` lines, one per role, the output of `lanes-for` for that grade (see "Role Lanes"). No outside tool is placed; add its steps and rows by hand.
- Template: the header block (area, grade and the implementation stage; the grade reason; the role line (`<type> · <model> · <effort>` of the grade's `implement` lane; when the lanes cannot be read, three placeholders the main session fills and one `lanes:` line that gives the reason, with the same exit code); the write list; the tree line with the branch the tree is on when the tree is not `.`; at ③ and ④ the prior line naming `<name>-goal-verdict.md`; at ④ `- Upgrade basis: 1`), the context and decision sections, the closure rows and the return format. When the tree holds `scripts/test_runner.py`, C1 runs `scripts/test_runner.py --only` in the tree with the test files of the paths (a path `tests/test_*.py`, and for a code path `<dir>/<name>.py` whose name is no test name the file `tests/test_<name>.py` the tree holds; a path such as `scripts/test_runner.py` gets no such partner and joins C1 by its name only), then, by name, every `tests/test_*.py` of the tree whose text names another path of the list that is no test file (a test file: a `.py` under a test folder (`tests`, `test`, `fixtures` or `__tests__`) whose name is a test name such as `test_*.py`; so `scripts/test_runner.py`, `tests/helper.py` and a `tests/fixtures/` data file are named; by its file name such as `README.md` or `hooks.json`, and the stem of a `.py` path, as a whole word; a file that cannot be stat'ed or read is added too, the `tests/test_<name>.py` of a code path also; a list of test files only reads no test file), `test_crossplatform.py`, `test_docs.py` and `test_baseline.py` when a code path lies under a `scripts` folder at any depth, and `test_docs.py` for a `.md` path (each only when the tree holds it); one `plan: C1 adds …` line before the pass line gives the reason. When files are added and C1 with them would name more than half of the tree's test files (a `tests/test_*.py` of the list not made yet counts as held, one whose name `--only` cannot take too), or an added file has a name `--only` cannot take, C1 runs every test file (no `--only`); that line says so and names the close `--timeout` to give (2700), and the template says the same on a line after the C1 row. Without `scripts/test_runner.py`, C1 is a run row to fill. Then come the branch check when the tree is not `.`, the verdict rows the grade needs, and a `live` row for the branch when a path of the list is a live path of `## live-gate` (see [Live Results](#live-results)). A run row gets its arguments without a shell, so a `--tree` that starts with `~` is written expanded in every place: the tree head, the tree line and the run rows.
- Placeholders: what the engine cannot fill is one of a fixed list of placeholders, `<<title>>`, `<<goal>>`, `<<clause>>`, `<<context>>`, `<<decisions>>`, `<<role-id>>`, `<<role-model>>`, `<<role-effort>>`, `<<branch>>` and `<<test-command>>`, and in a `live` row the count `<<live-scenarios>>`, each in a form the grammar of its line takes. `dispatch order` and the close's check fail an order with one of them left on any line, at any stage: `order: unfilled placeholder on line <n>`, with line numbers only. Lines inside a code fence and text inside backticks count too, so an order that quotes a template must not hold these words whole; `<<live-scenarios>>` counts in a `live` closure row only. Other `<<` and `>>` text is not a placeholder.
- Self check: before it writes, `plan` puts a copy of the template with a sample value in each placeholder through the order check, from bytes in memory. It writes the template only when nothing fails but the line saying that the goal verdict does not exist yet, or the line saying that its latest round has H left (the next goal review needs the order file). In that second case one `plan: note:` line names the verdict, its H and what opens the seal: at ④ only a recorded round with H 0, at ③ that or the main note `main-<name>.md` with this round in the round ledger; `dispatch order` still refuses the seal until then. A failure of the area or the setup (git does not ignore the improve layer, a goal verdict with H 0 that is not the round ledger's last round of its key, a registry row missing, the structure gate) is printed as the order check prints it; any other failure is `plan: engine defect: the template fails the order check: <line>`. Then `plan: FAIL <n> (nothing written)`.
- It never overwrites: an `<name>-order.md` that is there, a link included, is refused, with `--dry-run` too. It writes no other file. `--dry-run` writes nothing and prints the template after `plan: DRY-RUN PASS <name> (nothing written)`; a pass prints `plan: PASS <name> (<path> written)`.
- `dispatch plan <area folder> <name> --role review|judge|goal [--dry-run]` prints two lines to paste into a review lane's order and writes nothing, with or without `--dry-run`: `Verdict file: <absolute area folder>/<name>-verdict.md` (`-judge-verdict.md`, `-goal-verdict.md`), the round chosen by the engine (round 1 has no round mark; when the area holds verdict files of the same key, the largest round plus one, `.r<n>`), and one fixed line: the `## Return` section of the lane's agent definition sets the return when the lane's type reads the `Verdict file:` line, and an order that writes the return rules again keeps line 2 `H n · M n · L n`. `--role` takes no `--tree`, `--paths` or `--raise`. A role other than the three, an area folder that is not there, a name the rules above refuse (so a name ending with `-judge`, `-goal` or `-structure`), or a chosen file that is there already is a usage error (exit 2) with its reason. The printed path is not held for the caller: two calls before either verdict is written print the same path. The structure review gets its line from `review record`'s `next:` line, and the second-judgment lane's type is the Agent gate's to check.
- `dispatch_check.py plan <area folder> <unit> --role structure [--dry-run]` (for the main session) is for a unit that needs a structure review, and writes nothing. It prints `Verdict file: <absolute area folder>/<unit>-structure-verdict.md` (`.r<n>` from the unit's second structure review on), the name read from the round ledger of the repository holding the current folder as the structure gate and `review record` read it, wherever the area folder is, not from the files in the area; then the return rules of a structure verdict, the one constant in `review_rounds.py` that the structure gate's refusal and `review record`'s `next: structure review` line print too, each after a sentence naming this command (run with the record from the toplevel of the repository whose ledger they read, `cd <toplevel> && ...`, when that is not the current folder's; for a unit the command does not take, they give only its reason and that the ledger key needs correcting, without the rules); then a return template to fill: line 1 in its two forms, line 2, a finding line per H of each counted verdict, the common cause, two options and the pick, the lines from line 3 on ending in a method mark slot. Exit 0 when it prints them. It takes every unit with no `/` whose key `<unit>-structure` is a review key, not the order name rule. A unit it does not take, a unit that does not need a structure review (the line gives its count of verdicts with H), a round ledger that cannot be read, or an entry at that path is a usage error (exit 2) with one line.
- Exit codes: 0 written, or a dry run that passes, or with `--role` its lines printed (nothing written); 2 usage (an option, a name, a tree, a path list or an area folder outside these rules); 3 configuration or file (records_root does not resolve, the file cannot be written); 6 refused, nothing written (the order is there, a seal of the name belongs to another area or cannot be read, the grade cannot be proposed, `--raise` below the proposal, the self check failed).
- A subagent's Bash may run it with `--dry-run` only (see "Evidence Guard").

#### Order Check
`## dispatch-check` holds `command: <command line>` lines, in the user layer, the project layer or both. Every layer's commands run: the project layer adds a check and cannot drop the user's.

- On a call whose prompt has one line `Order file: <absolute path>` (a `- ` marker and backticks allowed), the gate runs each command split like a shell line (no shell runs it), with the order path as its last argument, in the project toplevel, without stdin. All of them must end within 300 seconds of the hook's start. The hook is registered with a 360-second `timeout`, because Claude Code lets a call through when a PreToolUse hook itself times out; the gate refuses before that.
- Any exit other than 0 refuses the call, and so do a command that cannot start or does not finish in time, two `Order file:` lines, and a path that is not absolute or not a file. The reason quotes the first 3 output lines.
- A command that exits 0 may print the engine's grade lines: the grade line and the warning W4 below, exactly as `dispatch order` prints them (the grade line only when the engine's fixed pattern matches it whole), and `WARNING: grade warnings skipped (<error class>)`. The call goes ahead, and those lines (at most 10, each cut to 300 characters) are returned as PreToolUse `additionalContext`, the string Claude Code adds to the model's context next to the tool result. No `permissionDecision` is set, so the permission flow is unchanged. `systemMessage` shows to the user and `permissionDecisionReason` goes to a debug log when the call is allowed, so neither is used. A refused call carries no such context; its reason, which the model sees, holds at most three output lines of 200 characters and leaves out a line with a control or format character. Any other output line is not handed on, a `WARNING:` line with other words or a control or format character included, so neither a project layer command nor the words of an order reach the model's context this way, except the branch name of the tree branch warning below. Whether `additionalContext` reaches the model on an Agent call is not stated for that tool in the hooks documentation; check it once with a real dispatch after installing.
- Where lean mode is on, a main session's call that goes ahead with an `Order file:` line and a prompt over 800 characters gets one more such line, after the others: the prompt's length, the limit and what belongs in the call (the file lines, the lines the agent type asks for, and what the order does not say). The call is neither refused nor changed, and a `fork` or `statusline-setup` call gets no note. Limits: the prompt already written stays in the context, nothing makes the next call shorter, and a `SendMessage` or a call without the `Order file:` line is not measured.
- Two more `dispatch order` lines are handed on the same way: the tree branch warning and the seal note (below), whose only words not fixed by the engine are a branch name of `A-Z a-z 0-9 . _ / -` and a number.
- A prompt without the line runs no check: the gate cannot tell an order from any other prompt. The configured check decides what an order is (the engine's own order format is judged by `dispatch order`, below, one command this section can hold), and the order line, or a definition that asks for it, is what makes it run.
- Limit: a command in the project layer file changes with that file, which the model can edit like any file in the repository; a check written there can be replaced by one that passes everything, or removed. A command in the user layer cannot be dropped by the project layer, because both layers' commands run, and the user layer's `## dispatch-check` is guarded like `## project-off`: a Write or Edit that changes it, and a Bash command that names the user layer file with `dispatch-check` or `command`, are refused. A check that must hold belongs in the user layer.
- A project layer command runs only from a file that is the user's own. Where the file may have come with the repository and holds a `command:` line, the gate refuses the call before any command runs, the user layer's included.
  - The user's own: a file with no `.git` in its `.claude` folder, beside that folder or in any folder above; or a file whose `.claude` folder has `.git` beside it and none inside it, when neither the file nor the folder is a link, git does not track the name in any case, and the repository holds no file with the same content (as it is, or with LF in place of CRLF). Everything else counts as the repository's, and so does a question git does not answer within 10 seconds. The user layer's file is always the user's.
  - What the user does: read the file's `## dispatch-check` section, then delete it or, to keep the check, make the file their own: a regular file in `.claude` at the top of the repository that git does not track, with at least one line changed after reading it. When the reason is that git did not answer, no change to the file helps: make git answer, then call again. The session changes neither the file nor what git tracks. The doctor line `dispatch-check` warns about such a file when it holds a command; the line `rules-ignored` says only whether git ignores the file.
  - Limits, refused though the file is the user's: a link the user made inside a repository; on a file system that tells the case of a name apart, a file whose name git tracks only in another case; a file in the folder that holds a bare repository, when that folder is inside another repository and has no `.git` file (put a `.git` file there, or move the file to the work tree's `.claude`); and, until its content changes, a file whose content the repository holds (once added with `git add`, taken back out of `git stash -u` or `-a`, or an exact copy of a tracked example); a `.claude` folder the user keeps as a git repository of its own (move the inner `.git` away); and a repository owned by another account that git trusts only through a `safe.directory` given in `GIT_CONFIG_*` variables.
  - Limits, not recognized as the repository's: a file in a folder of a clone where the user later ran git init (git then answers for the new repository only), a file whose content an `ident` attribute or a smudge filter changed on the way, one committed with mixed line ends and checked out with `text eol=crlf`, a file that did not come through git (an archive, a patch), and one the model wrote. In a partial clone, a git too old to know `GIT_NO_LAZY_FETCH` may ask the remote for an object it lacks.
- When both layers hold the same order check, only the user layer's runs: the entry form `devenv_engine.py dispatch order` and the module form `dispatch_check.py order` count as one, because `dispatch order` seals an order once.
- Limit: a call without the `Order file:` line runs no check, whatever its prompt holds.
- Limits of the `Order file:` value check: a folder on the path that cannot be listed for lack of permission is not compared, so another case of its name is not told apart; the file is judged when the call is made, and a change after that is not seen; a value without `-order.md` is not judged, so in a repository with no `## dispatch-check` command such a value passes by the structure gate and the seal check.
- The doctor line `dispatch-check` shows the commands of both layers on one line, and warns for one that cannot be split into a program and its arguments, or that holds a `~` argument (no shell expands it).
- A call from a subagent whose prompt has the `Order file:` line, or of a type that asks for the line, is refused before any command runs, while a command is set: only the main session dispatches an order.
- A definition can ask for the line with a key of its own, `devenv-requires-order-line: Order file` (the only value it takes): one line with an absolute path, only where a `## dispatch-check` command is set for the call's folder; elsewhere it asks for nothing. `devenv-requires-line` keeps its one label. A gate older than the key ignores it, so a session still running an older engine is not refused for it. The bundle sets it on its three implementation tiers.

The engine's own check is `dispatch order` (`dispatch_check.py order`). To make the gate run it on the orders of one repository, put these lines in that repository's project layer `.claude/devenv.local.md`. No shell runs the command, so write absolute paths: `<python>` is the interpreter named at install, `<home>` the home folder.

```
## dispatch-check
command: <python> <home>/.claude/scripts/devenv_engine.py dispatch order
```

- In the user layer the command reaches every repository: every call of the three implementation tiers in any repository then needs an order in this format, in that repository's records area. Put it there only when every repository uses the format.

- It reads one order `<records_root>/<area>/<name>-order.md` of the main worktree (records_root as `paths` resolves it) and prints one `order: <reason>` line per failed check. Exit 6 means at least one check failed; a pass prints `order: PASS <name>`.
- The order belongs to the repository the check runs from (the gate runs it in the calling repository's toplevel). An order of another repository, or a run outside git, fails; with `--dry-run` it is one `order: note:` line.
- Without `--dry-run`, an order that passes is sealed once: `<improve_root>/state/dispatch-seal/<name>.json` keeps the fingerprint of every file of the area folder (`__pycache__` and paths with a part that starts with a dot left out), the HEAD of each tree of the write list, the local branches and the worktrees. A second call exits 6 while the seal is there. `--reseal <reason>`, run by the main session from Bash, appends an entry that the gate's next call takes once, for example after the user refused the permission prompt of a dispatch. `--dry-run` gives the same verdict, writes nothing and passes with a seal there; with `--reseal` it is a usage error (exit 2). The seal holds absolute paths, the registry and order texts and the worktree list, so it is written only where git ignores it: when git does not ignore the seal path (a tracked improve_root), `order` exits 3 with `improve_root must be git-ignored` and writes nothing. A `--reseal` reason is one line without control or format characters (else exit 2). A seal or a reseal entry records the order bytes the checks read: when the order file changed while it was checked, `order` exits 6, writes nothing and asks for the check to run again.
- `dispatch audit <area folder>` lists the orders closed without a registry row and the Completed registry rows of orders sealed for the area without a closed marker or with an abandoned one (each exit 6), and the sealed orders not closed yet, or closed before with a last close that did not pass (shown only). The next `dispatch order` of the area fails on the same two. With `--dry-run`, an improve_root git does not ignore is an `order: note:` line.
- Proposed grade: for an order at the implementation stage, `order` sorts each path of the write list and of its widening lines (Korean label `KO_LABELS` "widen"), each path once, by the first rule that holds. Each path item is read as the close reads it, widening items without backticks included. A path under records_root (the return file included) is not counted. A path with a placeholder such as `<ROOT>` in it or in its tree head, and an item whose reading fails (a `~` of a user that does not exist), are unresolved, and the failure names the item; nothing else is. A path under a tree the order names (the engine repository, a tree head, the tree line, a worktree item) is read against the deepest such tree before git is asked, so a tree not made yet, a `~` tree head and a tree inside another repository read the same; an absolute or `~` path no named tree holds is sorted by its text and is never a gate path. Two spellings of one path (`pkg` and `pkg/`) count once, as a folder item when one of them ends in `/`. A folder item (ending in `/`, or naming a folder that is there) is a test under a tests folder, a document under a docs folder or a rules folder, and two code paths otherwise. A file under a tests folder, or named `test_*.py`, `*_test.<ext>`, `*.test.<ext>` or `*.spec.<ext>`, is a test. A document or rule document that is not code by its suffix is a document. Anything else is code: a code suffix, an unknown suffix, a settings file. The proposal is ④ when a path is a gate path, else ③ with two code paths or more, ② with one code path or with tests only, and ① otherwise. A tree folder the order names that is not made yet is read from the path text alone (a folder item only by its `/`). The proposal reads paths only, not file content.
- Gate paths: a project declares them in its project layer `.claude/devenv.local.md`, or in the tracked project file `.claude/devenv.md` of the main worktree when the local file holds no such section (see "Rule Layers"), one glob per line, relative to the repository root:
  ```
  ## grade-gates
  gate: scripts/dispatch_*.py
  gate: src/**/auth/*.py
  ```
  `*` and `?` stay within one path part and `**` crosses parts, so `gate: src/*.py` does not match `src/sub/x.py`. A folder item is a gate path when it sits above or below the fixed head of a glob, the parts before the first part with a wildcard: the head of `scripts/hook_*.py` is `scripts`, so `scripts/hooks_old/` is one. A glob ending in `/` names everything under that folder: `gate: scripts/` reads as `scripts/**`. Any other line in the section, an empty glob, an absolute glob, a glob with a `..` part and a glob with a space (a comment included) fail an implementation order, with the line number. The same section in the user layer is not read, and `order` prints an `order: note:` line for it. Without the section a project has no gate path, and grade ④ comes only from the header the main session writes. The engine names no gate module of its own.
- Header grade: an implementation order whose header grade is below the proposal fails, unless one line `<lowered label> <reason>` (Korean label `KO_LABELS` "lowered") stands above the first `##` heading; that line empty or twice fails. A header grade above the proposal passes. A path that cannot be resolved fails whatever the order says, the lowered-grade line included. The ambiguity line (Korean label `KO_LABELS` "ambiguity") is no longer read or required, and the earlier warnings W1 to W3 are gone: this failure and the project's gate paths take their place. `close --order-amended` works the proposal out again with the widening lines and the gate paths of now and fails the same way; a close without that flag does not. The close takes only text appended under the after-dispatch heading, so when a widening raised the proposal, raise the header grade (or write the lowered-grade line) and `--reseal` the order before the close.
- Grade line: an implementation order gets one line `grade: proposed <grade> (<reason>) · header <grade>` right after the PASS line, or after the last failure line, with `unavailable` for a proposal or a header grade that cannot be read. The reason is one of `docs only`, `tests only`, `no paths`, `1 code path`, `<k> code paths`, `1 gate path`, `<k> gate paths`, `1 unresolved path`, `<k> unresolved paths`, `grade-gates not read` and `path read error`: the engine's words and numbers, never a path or a word of the order. An exit 3 prints no grade line.
- Warning W4: for an order at the implementation stage, `order` prints one `WARNING:` line after the grade line and never changes the exit code, with `--dry-run` or without, when the grade is ① to ③ and an `Upgrade basis` line (Korean label `KO_LABELS` "upgrade") has the value ① or 1; the values are split at `·`, `,` and `/`, text in parentheses is left out, and only the first token of a value counts, so the 1 of `1st` does not. The header grade and `Upgrade basis` use the same symbols ① to ④ for two different scales: the grade sets the review structure of an order, the upgrade basis names why an implementer runs on the upgrade tier. An error while judging it prints `WARNING: grade warnings skipped (<error class>)` and the exit code stays as it was.
- Tree branch warning: when an implementation order passes and the branch its tree line (Korean label `KO_LABELS` "tree") names in backticks (a name of `A-Z a-z 0-9 . _ / -` only) is not a branch item of the write list, `order` prints one more `WARNING:` line saying that a commit or merge on that branch before the close fails the close. It reads the order text only (no git) and never changes the exit code; a commit made by the main session after the close is a reason to leave the branch out.
- Seal note: a seal step of an implementation order that passes (a first seal, a reseal entry, the call that takes it) prints one `order: note:` line with the number of area files sealed as fixed, what makes the close fail after it (the order changed, a `<name>-*` file outside the write list changed, a line of `_registry.md` or `_tech-debt.md` lost or edited, a new file with no source), what fixes a changed order (`--order-amended` at the close for text appended under the after-dispatch heading `KO_LABELS["after"]` only, `--reseal` for any other change) and that the main session runs `close --dry-run` on the return as soon as it arrives. The line stays within the 300 characters the gate hands on.
- The line heads of the order format are Korean words held in `dispatch_check.py` (`KO_LABELS`, `KO_WORDS`); lines inside a code fence are not read.

| Check | Refused when |
|---|---|
| Required lines | The title, header, goal, grade reason, role and write list lines do not appear once each (an ambiguity line may be there or not), the closure section has no `- C<n>` row, the goal line has no clause mark, or the name ends with `-judge`, `-goal` or `-main` or starts with `main-` |
| Placeholders | A placeholder of the list `dispatch plan` writes is left on any line, at any stage, the close's check included; the failure names the line numbers only (see "Writing an Order Template") |
| Area folder | `<records_root>/<area>/` is not a folder, or does not hold the order directly |
| Header and role | The header is not area, grade (① to ④) and stage, or the role line is not `<id> · <model> · <effort>` |
| Closure rows | A row is not `- C<n> · <kind>: <body> → <expectation>`, a number repeats, or an expectation is outside its kind's grammar |
| Run rows | Text outside the backticks, a shell connector token, a program outside `test`, `grep`, `python`, `git` read subcommands and `uv run`, a missing tree name, `discover -t`, or a `tests.<module>` that imports a sibling module |
| Verdict rows | Grade ① with a judgement row; an implementation with fewer verdict paths than its grade needs; a path other than `<name>-verdict.md` (and `<name>-judge-verdict.md` at grade ④); a `main-*.md` note |
| Live row | A `live` row that is not one branch of the write list in backticks and `green >= <n>` with a count of 1 or more, or a second one; an implementation order with a live path of `## live-gate` and no such row for the branch that path is on; a wrong line in `## live-gate` (see [Live Results](#live-results)) |
| Prior review | An implementation at grade ③ or ④ whose goal verdict, read at its latest `.r<N>` file, does not say H 0 on line 2 (an inheriting order takes its parent's, named by its name alone, judged at the grade of the order checked), or says H 0 but is not, by its sha256, the last round the round ledger holds under its key (the reason names `review record` when no row holds it, and the ledger's last round when another file is that round; a ledger that cannot be read refuses too). The recorded verdict of another unit may stand there. The close checks the same, except that an H 0 verdict passes without the ledger while its bytes are the ones the baseline entry of the order's own seal holds. The verdict sits in the area folder and is named `<order>-goal-verdict.md` or `<order>-goal-verdict.r<N>.md`. At grade ③, H above 0 passes when the area holds `main-<order>.md` of that verdict's order (its content is not read) and the round ledger holds the latest file under its key, before the round cap too, at the seal and the close alike. At grade ④, H above 0 never passes `order`; the close of a grade ④ order keeps the earlier rule (that note, that ledger row and as many rounds as the cap), so an order sealed under it still closes |
| Header grade | At the implementation stage: a header grade below the proposed grade without a lowered-grade line, a lowered-grade line that is empty or appears twice, a write list path that cannot be resolved, or a wrong line in the project layer's `## grade-gates` |
| Raised-by line | The optional line (label `Raised by`, Korean `KO_LABELS` "raised"; above the first `##` heading; a list marker, indentation, `**` emphasis, a full-width colon and spaces before the colon are the same label) appears twice, or is not `<T1\|T2\|T3> · <evidence path> · <added label> <value>` with T1 adding one review after implementation, T2 one second judgement, T3 a restart from the plan, or its evidence path (relative to the repository root, judged as written) is not a `<name>-return.md` or `<name>-verdict*.md` file directly in the area folder that exists, or is a link to a file outside the area folder |
| Write list | An item outside the grammar, an item or a tree head that cannot be resolved (a `~` of a user that does not exist), or no return file `<name>-return.md` |
| Return line heads | The write list holds the return file and the order text lacks one of the two closing labels the close asks the return for (Korean labels `KO_LABELS` "decisions" and "better"; `order` only, a `--reseal` included, so an open order sealed before this check needs the two labels before it is resealed; the close does not judge the order for them) |
| Improve layer | An order under improve_root while git does not ignore the project layer file and the order |
| Registry | An order of the area closed without a registry row |

- Limit: the run row check stops shell connectors only. What an allowed program does when it runs, `python` included, is not judged.
- Limit: the run row check reads tokens only. A `uv run` option that takes a value but is not in its list (`--config-file`) is read as a flag, so the next word is taken for the program; git configuration (`diff.external`, `core.fsmonitor`) can make an allowed read subcommand start a program; a quoted value is judged as plain tokens, so `grep -n "<"` is refused as a connector, and a tree name in any argument counts as naming the tree.
- An `Order file:` line runs the check, and so meets the seal, on any call: write it on the executor's dispatch call only. A review or rerun lane given the same line is refused (exit 6).
- Limit: the Agent gate's seal check reads only whether a seal file `<name>.json` is there, and that name has no area in it. In a repository with no `## dispatch-check` command, an order whose name is the name of an order sealed in another area passes the gate, and its close then fails with `seal of <name> belongs to <area>`.
- A subagent's Bash call of `dispatch order`, `dispatch close`, `dispatch merge`, `dispatch live record` or `dispatch plan` is refused by `hook_read.py`; `dispatch order --dry-run` without `--reseal`, `dispatch plan --dry-run`, `dispatch_check.py plan <area folder> <name> --role review|judge|goal` and `dispatch audit` pass (see "Evidence Guard").

#### Closing an Order
`dispatch close <order file> [--judged C<n>,...] [--order-amended] [--timeout <seconds>] [--sorted <key>,... --reason <text>] [--dry-run]` is the closing check. The main session runs it after it has read the return and before it writes the registry row. It prints one line per failed check, one line per closure row (`C<n> · <kind> · PASS|FAIL|CONFIRMED · <detail>`) and then `close: PASS`, or `close: FAIL <n>` with exit 6. A pass writes the closed marker `<improve_root>/state/dispatch-seal/<name>.closed` and prints the registry command to run next (`close: next:`).

- A row that runs a whole test suite can take longer than one tool call may; run `close` in the background with a log.
- `close --dry-run` runs no run, grep0 or files0 row, writes no closed marker and no close-fail record, and exits 0 only when every other check passes. It prints the lines `close` prints, without `close: next:`, and ends with `close: DRY-RUN PASS (<k> rows not run)` (exit 0) or `close: DRY-RUN FAIL <f> (<k> rows not run)` (exit 6); the rows not run are in `<k>` and not in `<f>`. It takes every option of `close` except `--abandon` (usage error). Run it first to see the return, seal and verdict checks before the long rows run.
- `--order-amended` lets the order change only by text appended after its after-dispatch section heading (`KO_LABELS["after"]`); the write list widening lines there (`KO_LABELS["widen"]`) join the write list. They are read as the write list is: an item joins the tree its tree head names, and a line without a tree head widens the engine repository only.
- `__pycache__` and paths with a part that starts with a dot (a tool's state folder, dot files) are left out of the area folder.
- `--sorted <key>,...` with `--reason <text>` confirms write list failures the main session has sorted, such as another lane's commit or its own merge. A key is a branch name, a worktree path, `<tree>:<path>`, or a tree for all its paths. Each such line shows as `close: CONFIRMED (--sorted):`, each key as `close: sorted key <key>: <n> lines`, and the closed marker keeps the keys, the reason and the confirmed lines. A line that cannot be checked (a tree of the write list, another worktree, the branches, the worktrees, a branch count) is never confirmed.
- Without `--sorted`, the close confirms on its own the lines an engine merge brought (`dispatch merge`, see [Merging a Closed Order](#merging-a-closed-order)). It reads the merge records `merges.jsonl` beside the seals and uses a record only when its git common folder is this repository's, it was made after this seal entry, its order is closed and not abandoned, and its done line follows it, both whole lines ending with a line feed (a record whose write did not finish is never read). A tree of the write list counts as moved by such merges only when its seal entry records the branch it was on (`on`, read whole; a seal written before this version has none), the seal's branch map holds that branch at the tree's sealed HEAD, the tree is on that branch now, that branch is not a branch item of this order, and following first parents from HEAD reaches the sealed HEAD only through commits that are each the merge a record names (its two parents exactly, that branch, this tree). Then the line of that branch moving from that sealed commit to HEAD is confirmed, and each path line of that tree whose path is in such a record's `paths`, is not a submodule pointer, and is in `git status` neither at the seal nor now. The line of a worktree new since the seal is confirmed too when the closed marker of a record on such a way names that worktree root as the `tree` of the record's branch, its HEAD is the record's `tip`, its `git status` (no submodule setting hiding a change) is clean, and git reads that path as this repository's own checkout of that root: the lane worktree of the merged order, made after this seal. That line leans on the tree whose way holds the record, which the end of the close reads again with it, even when that tree's own lines were sorted. A branch or path name with U+FFFD, a control or format character, a backslash or a space at either end is never confirmed, no path line is confirmed in a tree whose commits hold a name git log does not give whole (a line feed at an end, a carriage return, bytes that are not UTF-8), and neither are the lines of a branch that appeared, went or is a branch item of this order, nor the line of a worktree that went. Names and paths are read from git as bytes split at git's own separators; a failure line reads as before. Each such line shows as `close: CONFIRMED (auto: engine merge <12 hex> of <order>):`. At the end of the close, after the rows, every tree a confirmation leans on and every confirmed worktree are read again, all `git status` first, then HEADs, branches and checkouts, and last the branch tips by their exact refs; then only the marker is written. When one of them changed or cannot be read, the lines leaning on it fail, and a confirmed path that `git status` names now fails. With or without merge records, every tree of the write list whose HEAD the close read at its start is read again there: a HEAD that moved during the close (another session's commit the log read at the first HEAD misses) or cannot be read is `close: <tree>: HEAD moved during the close (<12 hex> to <12 hex>); close it again`, a failure `--sorted` cannot confirm. A path whose submodule lookup fails is not confirmed and gets a `close: main to sort: auto:` line naming it. The engine's git calls do not read replacement objects (`refs/replace`). `--sorted` is applied first. While there are usable records, a tree that still has a failure line and does not count as so moved gets a `close: main to sort: auto:` line with the reason, and record lines that cannot be read (a line nested too deep included) are counted in one such line. Without a usable record the output and the exit code are those of before.
- A close that passes also writes in its closed marker `common` (the git common folder of the repository), `branches` (for each branch item: `tip`, the commit the check read, null for a branch that is gone; `tree`, the tree of the write list checked out on that branch at that tip when it is a worktree root `git worktree list` names whose own git toplevel and common folder are that root and this repository's, else null (a subfolder of a worktree, or another checkout at a stale registration, is never one); `paths`, the write list paths of that tree with the widening lines; that tree is read again after the rows, right before the marker is written: when it holds tracked changes not committed or its `git status` cannot be read, `tip` is null and `uncommitted` is true; when it holds a file git neither tracks nor ignores (one a row left included) or they cannot be listed, `tip` is null and `untracked` is true; when the branch moved or the tree left it, `tip` is null; the closed order cannot be merged by the engine until that is sorted and it is closed again), `list` (the write list of the order text the close checked against, as fragments), `auto` (the key, the line and the merge commit of each line confirmed on its own) and `first_closed` (the time of the order's first close, kept when it is closed again). A closed order masks the lines of another order with its `list`, so a reseal after its close widens nothing; a marker without `list` masks as before. Whether it closed after another order's seal is read from `first_closed` (else, for a marker read whole without that key, from the marker file's time), so closing it again does not make it mask an order sealed in between. A marker that cannot be read whole masks nothing, and the close says so in a `close: main to sort:` line; closing that order again writes `first_closed` 0 with such a line. A tree of the write list whose HEAD cannot be read in a repository with commits is `close: <tree>: cannot be checked (HEAD cannot be read)`.
- The baseline of a resealed order is its last entry that `--reseal` wrote (a reason that is not blank); an entry after the first without one fails with `close: seal entry without reason`. A reseal does not hide what changed before it: what differs between the first entry and the baseline (tree HEADs and the `git status` content of each tree, branches, worktrees and the status content of the other worktrees, area files) is listed as `close: main to sort: resealed:`. For an order with a question file whose first seal entry holds the cited lines, the close of a reseal also reads again the rules file lines its baseline entry holds and lists each one that reads differently now, or cannot be read, as `close: main to sort: resealed: rules line <cite> ...` for the main session to sort; it only lists them, the card is still judged against the line the seal holds, and the exit code does not change.
- With `--order-amended`, every line appended to the sealed order is shown as `close: main to sort: amended: <line>` and every widened item as `close: main to sort: amended: widened: <tree>: <item>`.
- A path that was dirty at the seal and was committed with the same content (at HEAD and in the tree) is not counted again; each is shown as `close: main to sort: pre-seal: <tree>: <path>`. A path a merge brought in counts like any other path of a commit made after the seal: it fails unless the write list names it or an engine merge explains it (above), and the main session confirms it with `--sorted <tree>:<path>`. What a merge commit holds apart from merging its two parents (a conflict resolution, a change put into the merge) counts too (`git merge-tree --write-tree`, git 2.38 or later; a merge of more parents cannot be checked).
- A git command that fails is never read as zero or an empty list: `close: branches: cannot be checked`, `close: worktrees: cannot be checked`, `close: branch <name>: cannot be checked`.
- A close that fails appends a line with its time to `<name>.close-fail` beside the seal. While the order is not closed and its last failed close is later than its baseline, it is no longer open alongside: it masks no failure of another order. A reseal (a fix pass) lifts the failures before it, and a closed order masks by its closed marker's time as before. Fix it until its close passes, or give it up with `dispatch close <order file> --abandon --reason <text>`, which writes the closed marker with `"abandoned": true` and prints the registry command with the status Superseded. `records add` refuses a Completed row of an order sealed in the area that has no closed marker, or an abandoned one. When a closed order is closed again, the close first adds `undone` (the time) to its closed marker, before it reads the order file, and only a close that passes writes a marker without it. While it is there, `dispatch merge` and a Completed row are refused, and the order is not counted among the orders closed without a registry row, so it can be resealed. A close of a copy in another folder and a `--dry-run` leave the marker as it is; a marker that cannot be written stops the close with exit 3 before any check. Limit: a close of a closed order that was cut off (a killed process) counts as failed too; closing the order again clears it.
- Question files: a write list item named `<order name>-question.md` in the area folder is read at the close. The order check reads the order text for rules file lines cited as `path:line` (a file in a folder named `rules`, `CLAUDE.md`, a file the `premise` section lists under `rule-files`, `~/.claude/rules/<name>.md` and `~/.claude/CLAUDE.md`) and the seal entry keeps each line; the close judges a card against that line only, and the close of a resealed order reads the lines again only to list each one that reads differently now or cannot be read for the main session to sort. A question file must show every rules file line it cites whole on a line of the question form (its line heads are the Korean words listed in `README.ko.md`), and must hold a line for what the rule line protects and one for what the action touches. A line the seal does not hold, a path outside the closed list and a text that is not the whole line are refused with exit 6 and a `close: question:` line. The check does not judge whether the two types are the right ones, and it does not see a question that is not a write list item of that name, a text that quotes a rules line without `path:line`, or a citation inside a code block. Orders sealed before this check and orders without a question file are not asked for anything.
- The question check does not read these citations: a number followed by a colon (`path:4:` or `path:4:7`), a path whose backticks stop before the colon, the `#L4` and `:L4` forms, a path whose folder or file name differs only in case, and a path that starts right after a folder name in Hangul (it is read as an absolute path and refused as outside the closed list). A rule that spans several lines is judged by the one line cited, and a range such as `4-6` by its first line. A line that holds a character that ends a line in a question file, a file over 2 MiB, and more than 100 citations in one order are not read, and an order with a question file is refused for them. A reseal keeps the line the baseline entry held, even when the rules file changed since. A rules file or folder that links to a place outside the repository, or outside `~/.claude` for the user layer, is not read: keep the file as a plain file inside that place (the refusal says so). When the seal could not read a cited line, the closing refusal gives the reason the seal recorded; the seal of an order reads at most 100 citations, so a question file leaves out a citation beyond that. A byte order mark at the start of a rules file is not part of its first line: the first line reads exactly as in the same file without the mark (length, leading spaces and whitespace characters that end a line included), and a card passes only if it shows that whole line, so a card that carries the dropped mark is refused. Only the first mark is dropped, and a second one stays in the line text. A first line that holds only the mark and a line break reads as empty, and a file that holds only the mark has no first line. An order sealed before this version is judged by the line its seal holds. An installed version older than this one seals without the new field, so the check starts with the orders sealed after the installed version is updated.

| Check | Fails when |
|---|---|
| Order checks | O1 to O11 and O14 fail again, or a test module a run row names is missing from its tree |
| Seal | The order has no seal, the seal belongs to an order of the same name in another area, an entry after the first has no reseal reason, or the baseline entry is not older than the return |
| Area folder | Since the seal: a file named after this order (a link counts) changed, appeared or went and is neither a write list item (an absolute path item of any fragment included) nor a verdict of this order (`<name>-verdict*.md`, `<name>-judge-verdict*.md`, `<name>-structure-verdict.md` and its rounds `<name>-structure-verdict.r<N>.md`); the order changed without `--order-amended`; a verdict of this order that was there at the seal changed or went (even when a write list item covers it); a registry pair file lost a sealed line or reordered one, or appeared after the seal; a path is named after no order that had a seal or was in the area at the seal, while no other order of the area was open. Files named after another order (the longest name wins) and main notes (`main-*.md`, `*-decision.md`) are listed as `close: main to sort:`, not failed, and so are lines added to a registry pair file (`(+n lines)`) |
| Write list | A tree of the write list cannot be checked: it is gone or not a tree, git fails there, or its HEAD no longer holds the sealed commit (a rebase, amend or reset after the seal, or another branch checked out; the line says to merge rather than rebase and, once rewritten, to seal again with `dispatch order <order> --reseal <reason>`; a tree made after the seal starts from the commit its first-parent line left the sealed branches at; without one it cannot be checked). A path the tree changed after the seal lies outside that tree's items: a path of a commit no sealed commit reaches, or a `git status` path whose content is not what it was at the seal. Fragments of one tree are one list, and in the engine repository the area folder is left to the area check. Another worktree of the seal changed a `git status` path or went. A branch item's first-parent commits and merges differ from its action; another branch moved, appeared or went; a new worktree is not a worktree item. A path, branch or worktree that the sealed write list of an order open alongside names (sealed, not closed before this seal) is a `close: other open order <name>:` line instead |
| Run rows | A run, grep0 or files0 row does not meet its expectation when run again: no shell, in the toplevel, at most `--timeout` seconds each (900 by default; at the limit the row's process group gets SIGTERM, then SIGKILL 5 seconds later). No row runs without a seal or after the order changed |
| Return | The return file is missing, or lacks a line that starts with each of the two closing labels (`KO_LABELS` `decisions` and `better`) or with `C<n>` for each run, grep0 and files0 row. Each closing line may start with the order's Korean closing head or with the English head the agent definitions ask for (`Key decision and why`, `Order wrong or better way`), and the two may mix; a failure names the Korean head |
| Verdict rows | The latest file of the row's lane (the largest `.r<N>`) has no round ledger row with its sha256 under its key; the ledger's last round of that key is another file, as after a later round was removed or changed; or that last round's H is not 0. The verdicts used are listed on one `close: verdicts used:` line |
| Live rows | No live result is recorded for the order at the tip of the row's branch, or the last one there has `red` or `unrun` above 0, fewer `green` than the row asks, or a kept copy that changed or is gone. `close --dry-run` judges the row too. See [Live Results](#live-results) |
| Registry and judgement rows | The number of registry lines that start with the row head differs from the expected count; a judgement row is not named in `--judged`. A registry row also names how many of those lines were added after the seal |

- Limit: a judgement row passes on the main session's `--judged` mark alone; the check does not read what was judged.
- Limit: tracked changes another job makes while the order is open fail as if the order made them, unless an order open alongside names them or an engine merge explains them. A merge by hand in the main worktree and a lane without an open order are such jobs. The line names the path, branch or worktree; the main session sorts it and confirms it with `--sorted`, which the check trusts as it trusts `--judged`.
- Limit: what the closing check guards against, and what it leaves to the session (a deliberate rearrangement by the session that can confirm a failure by hand), is set in [section 7 of the blueprint](docs/blueprint.md#7-guards-when-each-acts-what-it-blocks-and-what-it-misses). The limits below and those of the merge are paths outside that scope, written down rather than closed one by one.
- Limit: a tree fragment that holds only a branch item lists no path, so the paths of its commits fail, except a path dirty at the seal and committed as it was. Name the paths in that fragment too.
- Limit: the first seal entry, and an entry written with a reason, are trusted as written. An entry appended with a reason that the main session did not write is shown only as `close: resealed: <reason> (entry <n>, <time>)` lines, which the main session matches with its own reseals. The evidence guard (counter `guard` 14) refuses only commands that name the seal folder; a write that reaches it through a glob, `find` or `python -c` passes, and the Stop compare finds a changed or removed seal, closed marker or failed-close record only afterwards.
- Limit: `/devenv:doctor init-project` does not add the improve_root line to `.gitignore`; until the user adds it, `dispatch order` exits 3 in that repository.
- Limit: an order open alongside is read from the write list its seal holds. Widening lines added to that order after its dispatch do not count. A closed order whose marker holds `list` is read from that list.
- Limit: the verdict rows see only the rounds the ledger holds. A verdict file removed before the main session records it leaves no trace.
- The records the main session writes after the seal (its notes, the follow-up list) are named `main-<name>…`, such as `main-<name>-followup.md`. A new file named after this order outside the write list is a failure line unless it is a verdict of this order or a main note by its name (`main-*.md`, `*-main.md`, `*-decision.md`).
- Limit: a main session file is told apart by its name only. No guard stops an implementation lane from writing a file of that name.
- Limit: an order changed after its seal and resealed (an amendment line) still has its seal later than the commits, so the order of the branch still needs to be confirmed.
- Limit: a goal review round written after the seal, and a main session file named after this order whose name is none of `main-*.md`, `*-main.md` and `*-decision.md`, still fail as before. Name such a file `main-…` or make it before the seal.
- Limit: the refusal of a subagent's `dispatch order` or `close` judges the command text, as the evidence guard does. The script with interpreter options, run as the program, through `devenv-py`, `runpy`, `-m dispatch_check` or an import, from standard input, and a variable in the entry's command place are refused. Not refused: a copy of the script under another name or a link to it, and a command built at run time.

#### Live Results
A live result is the outcome of the scenarios of an order, run for real at one commit: how many were green, red and not run. An order asks for one with a closure row ``- C<n> · live: `<branch>` → green >= <n>``, where `<n>` is the number of all its scenarios. Such an order closes only when the ledger holds a green result of the tip of that branch.

```
<python> ~/.claude/scripts/devenv_engine.py dispatch live record <order file> <result file>
```

- To ask for the row, a project names its live paths in the project layer, under the rules of `## grade-gates` (one glob per line, the local file or else the tracked one, a wrong line fails the order with its number, and so does a line that only looks like the heading, such as an indented one, or a glob with a backslash). An implementation order whose write list holds such a path is then refused without a `live` row for the branch that path is on, and `dispatch plan` writes the row. Without the section nothing is asked for; a `live` row written anyway is judged. A section with no `live:` line asks for nothing and gives an `order: note:` line.
  ```
  ## live-gate
  live: scripts/**
  live: skills/**
  ```
- The session or lane that ran the scenarios writes one line in its result file, alone on its line and nowhere else in the file: `Live result: order <name> · commit <commit> · green <n> · red <n> · unrun <n>`. The name is the order's, the commit is the full id `git rev-parse HEAD` gives in the tree that ran (40 hex digits, 64 in a SHA-256 repository), and the three numbers, each at most 999999, cover every scenario. `Live result:` anywhere on another line counts as a second one. Without exactly one such line, with another order's name, or with a commit that is not the branch's tip now, `live record` refuses and prints the line to ask that session for.
- `live record` (the main session) appends one line to `live.jsonl` beside the seals and keeps a copy of the result file in the folder `live` there. The order must be sealed and unchanged since, but for text appended under the after-dispatch heading (`KO_LABELS["after"]`). The result file itself is not needed afterwards. In the area folder, name it `main-<name>-….md`: a new file there named `<name>-…` fails the close.
- The last result of the same order and commit counts. It is green with red 0, unrun 0 and at least the row's count green; else the row fails with those numbers and the place of the copy. It fails too when the ledger line and the copy do not say the same. A pass says `recorded as reported` and names the red counts of earlier results.
- A new commit on the branch, a rewritten one included, needs a new result of every scenario. Merge the integration branch into the lane's branch first, and run the scenarios after that.
- A result of the same commit whose three numbers sum to less than an earlier one is refused, after a reseal too: a run of some scenarios again is not a result.
- No answer of the user accepts a red or a scenario not run. To leave out a scenario that cannot run: lower the count of the live row, `dispatch order --reseal <reason>`, put a new commit on top of the sealed tip (an empty one will do, never a rewritten one), run every scenario left there and record it, and have the lane write the return again.
- The close reads the branch and the last result again right before it writes the closed marker. The marker keeps the commit of the result, and `dispatch merge` refuses when it is not the tip to merge, when the last result of that commit is no longer green (read again right before the branch moves), or when the live row, resealed since, asks for more green.
- An order sealed before the section was there closes as before; `--order-amended` and `--reseal` ask for the row.
- Limits: the engine knows that a file was reported as the result of that commit and has not changed since, not whether a session ran the scenarios. A merge made by hand is not refused. The gate guards the commands one main session runs one after another: two sessions that record a result of the same order at the same moment are not kept apart. `dispatch order` reads the write list as it is written: a subfolder given as the tree, a worktree the order does not name, or a live path in a tree without a branch item gets no row, and the close or `dispatch merge` stops it instead. While the tracked project file cannot be read, a section that stands only there asks for nothing. An order takes one live row, so live paths on two branches need two orders. Removing the section from the project layer turns the requirement off for new orders.

#### Merging a Closed Order
`dispatch merge <order file> [--dry-run]` merges the branch of a closed order into the branch of the current tree (the toplevel of the folder it runs in, read whole) with a merge commit, as `--no-ff` would, and records the merge, so the close of another order confirms on its own what the merge brought. The main session runs it, as it runs `dispatch order` and `dispatch close`. A merge with a conflict, an order with more than one branch and a merge made by hand are not its work: merge those by hand with `--no-ff` and sort their lines in the other order's close with `--sorted`. Remove the merged order's worktree only after the other open orders have closed: until then their close sees it go as a `worktree ... is gone` line.

- It refuses with one `merge: <reason>` line and exit 6, before anything is merged, unless: the order file given is the one in its area folder (a copy elsewhere is refused); the order is closed and not abandoned, and its last close passed (its closed marker is not `undone`; else fix what that close named and close it again); its closed marker names that order and holds `common` equal to this repository's git common folder and `branches` with exactly one branch whose `tip` is a full commit id and whose `tree` is not null (a marker written before this version holds neither: close the order again, or merge by hand; a tip left null because the tree had changes not committed or files git does not track at the close is told so: commit or ignore them and close it again); for an order with a `live` row, the live result its marker keeps is of that tip and the last result of that commit is still green (see [Live Results](#live-results)); the branch, read by its exact ref (a tag of that name is no branch), is still at that tip; the current tree is on a branch other than that one, with no merge, rebase, cherry-pick or revert in progress (a cherry-pick or revert of several commits included) and no uncommitted change to a tracked path; `git merge-tree --write-tree` makes a tree without a conflict, and the paths it changes (read as bytes) are one or more, UTF-8 without a control or format character or U+FFFD, and each allowed by the marker's `paths` of that branch; none of those paths, and no folder above one of them, is a file or link git does not track in the current tree (the merge would overwrite it), and, when the current tree is the main worktree, none is a `.gitignore` in the folder of the merge records or above it (whether git ignores the records after such a merge cannot be read before it; merge it by hand). The current write list and seal are not read, and of the order text only the area and the `live` row are. `--dry-run` stops here and prints `merge: DRY-RUN PASS <order> (<n> paths)`.
- It then makes the merge commit of that tree itself (`git commit-tree`, with the branch's tip and the merged tip as parents and the message `Merge branch '<branch>' into <branch of the current tree>`). While the tree is still on that branch at that tip with nothing unfinished and an index git can refresh, it moves the branch to that commit only from that tip (`git update-ref <ref> <new> <old>`, git's compare and swap), and the working tree follows (`git read-tree -m -u`); when it cannot follow, the branch is set back the same way and the output says that the index and the working tree may be left half changed. When `git update-ref` itself fails, the exact ref is read again. A branch still at that tip merged nothing. A branch at the merge commit is not set back: another `dispatch merge` of the same order in the same second makes the same commit, and its move, index and record are never touched; when a record of that commit is there the output is `merge: <order> is already merged and recorded (<12 hex>); nothing was done here` and exit 0, else exit 6 with the state. When the ref cannot be read again after a move or a set back that failed, the output says the outcome cannot be known and names the ref. When the tree went to another branch at the same commit after the last check, the output names both branches and says that the index and working tree hold the merge's changes. No git call after the move has its result left unread, and no git call reads replacement objects. No `git merge` runs, so no branch merge option or merge hook changes it. Nothing moved means nothing merged: the commit it made is left unreachable. When afterwards the tree is no longer on that branch, the branch is not at that commit, or the tree's merge state cannot be read or holds an unfinished merge, rebase, cherry-pick or revert, it exits 6 and says that the merge commit is left without a record; undoing it is the main session's work. A commit the engine did not make, such as a merge made by hand meanwhile, is never recorded.
- Last it reads again that git ignores `merges.jsonl` beside the seals, then, under a lock on the seal folder, writes the file with one JSON line (`order`, `area`, `branch`, `tip`, `base`, `merge`, `into`, `tree`, `common`, `paths`, `made_ns`) and its done line added to a temporary file (an incomplete last piece of the file is set aside on a line of its own that never reads as a record), syncs and reads it back, and puts it in place at once (`os.replace`); only then it prints `merge: PASS <order> <merge commit, 12 hex>` and a `merge: next:` line. A failure before that puts nothing in place: a record it cannot write is exit 3, and the merge commit is left without a record. The close reads a record only with its done line, both whole lines. The record holds absolute paths, so git must ignore it (else exit 3 and nothing merged).
- Exit codes: 0 merged and recorded (or a dry run that passes, or the same merge already made and recorded by another run), 2 usage, 3 configuration or file (the order cannot be read, the record path is not ignored or cannot be written), 6 refused, nothing merged, or a merge commit left without a record.
- Limit: the evidence guard refuses the session's own writes to the merge records, but the Stop compare does not watch `merges.jsonl` as it watches the seals and closed markers: a record written or changed by a way the guard does not read (outside the session, or through a command it cannot name) is not found afterwards, and the close trusts it.
- Limit: a copy of the whole repository placed at the same path has the same git common folder, so a record of the one counts in the other.
- Limit: a merge commit rewritten after the merge (amend, rebase) has another commit id, so its lines are not confirmed on their own.
- Limit: a merge with a conflict and an order with several branches take the `--sorted` way.
- Limit: two refs whose names differ only in bytes that are not UTF-8, and ref or worktree names that hold a line separator, are not told apart. In a repository with a branch whose name holds a line separator, a seal made before this version is resealed.
- Limit: in a repository set to ignore submodules, a path that was a submodule and became an ordinary file does not show the dirt it had at the seal.
- Limit: a checkout of another repository put at the path of a registered worktree is not stopped; the marker's `tree` and the close's reads go as far as matching the git toplevel and the common folder.
- Limit: the reads again at the end of the close narrow the window; they do not close it. Another session that edits or commits a target file between the last read and the marker's write is not caught.
- Limit: a merge that turns a folder into a file, and a repository with a branch and a tag of the same name, can make `dispatch merge` refuse; merge those by hand.

### Evidence Guard
The review round exemption check and the handoff checks rely on what the session transcript says the user wrote. `hook_read.py` therefore refuses a change to that evidence, whether lean mode is on or off, in the main session and in subagents.

| What | Refused | Passes |
|---|---|---|
| Session transcripts: `.jsonl` files and `.meta.json` files under `~/.claude/projects/`, subagent transcripts and subagent meta files (`agent-<id>.meta.json`) included | A Write or Edit of such a file. A Bash command that writes into that folder (paths with `//` and `/./` folded): a redirection (`>`, `>>`) or `tee` onto it, `sed -i`, `mv` with it at either end, `cp`, `install`, `ln` or `rsync` with it as the target, `rm`, `truncate`, `shred`, `find … -delete` or `-exec` with a write command. A Write or Edit through a link to a transcript | Reading (`cat`, `grep`, `tail`, `find -exec grep`, Read, a copy out of it). A memory note (`.md`) under the projects folder. A `.jsonl` file anywhere else, a `.claude/projects` folder under another home included |
| The review exemption file `<improve_root>/state/review-exemptions.tsv` | A Write or Edit of it (improve_root from `## paths`, for the repository that holds the path). A Bash command that writes to a path named `review-exemptions.tsv` in the ways above, or copies or moves a file of that name into `<improve_root>/state/` | `exempt-record` through the entry script or the plugin script: its command line names the subcommand, not the file. Reading |
| The plugin install record `~/.claude/plugins/installed_plugins.json` and the installed plugin code under `~/.claude/plugins/cache/` | A Write or Edit of them, and a Bash command that writes there or removes or moves a folder above them | `claude plugin install`, `update` and `uninstall` (their command lines name no such path). Reading |
| The review round ledger `<improve_root>/state/review-rounds.tsv`, its running rounds `review-running.tsv` and its kept copies under `<improve_root>/state/review-archive/` | A Write or Edit of them (improve_root as for the exemption file). A Bash command that writes to a path named `review-rounds.tsv` or `review-running.tsv` or with a `review-archive` folder in it in the ways above, or copies or moves a file of that name into `<improve_root>/state/` | `review record` and `review status` through the entry script or the plugin script. Reading |
| The cross-verify runner's ledgers `*-xv-ledger.jsonl`, in any folder (what `review record` checks a second judgment on the outside review tool against) | A Write or Edit of such a file in any session, main or subagent. A Bash command that writes to a path whose last part is such a name, or a glob whose part after `-xv-` can match `ledger.jsonl`, in the ways above | The runner itself. Reading, a copy out included. The runner's stage outputs `*-xv-codex-<k>.md` (a verdict is checked by hash, and the skill renames an output it did not accept to `.rej<k>.md`), and names that only look alike (`-xv-ledger.lock`) |
| The order seals, closed markers, merge records and live results under `<improve_root>/state/dispatch-seal/` | A Write or Edit of them (improve_root as for the exemption file). A Bash command that writes to a path with a `dispatch-seal` folder in it in the ways above (a glob in the part after `state/` counts), removes or moves the folders above as for the exemption file, or changes into the seal folder, a `state` folder or an improve root with `cd` or `pushd` and then writes | `dispatch order`, `close`, `merge`, `live record` and `audit` through the entry script or the plugin script. Reading |
| The lane ledger folder `~/.claude/state/lanes/`: the ledger, the SubagentStart markers and the stop counts | A Write or Edit of anything in it, and a Bash command that writes there or removes or moves the folder or a folder above it | The `lanes` command through the entry script: its command line names no file there. Reading |
| The fixed entry script `~/.claude/scripts/devenv_engine.py`, and the hooks' own state: `~/.claude/state/context-guard/`, `~/.claude/state/agent-gate-off/`, `~/.claude/state/agent-naming-off/`, `~/.claude/state/returns/`, `~/.claude/state/lane-files/` and `<plugin data>/handback/` | A Write or Edit of them, and a Bash command that writes there or removes or moves them or a folder above them | The hooks writing their own files, `/devenv:setup` placing the entry script, and running the entry script. Reading |
| What the Agent gate reads: `~/.claude/state/devenv-baseline.json`, and, while the gate is on, the agent definitions the baseline placed under `~/.claude/agents/` | A Write or Edit of them, and a Bash command that writes to them or removes or moves a folder above them | `/devenv:setup` and the baseline scripts (their command lines name no such file). Reading. Your own other agent definitions |

- The reasons say what to do instead: "Session transcripts are evidence; a tool call may not change them." and "Write exemption rows with the exempt-record command."
- Also refused: a shell given a script (`bash -c`, `sh -c`, `zsh -c`), a command run through `uv run`, `uvx`, `poetry run` or `pipenv run`, `perl -i` and `ruby -i`, `tar -C`, `unzip -d`, `curl -o`, `wget -O`, `ditto`, `touch`, `git -C` with a writing subcommand, and removing or moving a folder above the guarded files (`rm -rf ~/.claude`, `mv ~/.claude …`, `rm -rf ~`). A permission or attribute change (`chmod`, `chown`, `chgrp`, `chflags`, `xattr`, `setfacl`, `chattr`) of a guarded path, of a folder above it, or of the user rules file, and a `mkdir` of a guarded path, are refused too: a locked file switches a check off as surely as a removed one. So is a link (`ln`, hard or symbolic) to a guarded file, and a write through an existing hard link to the baseline state, an agent definition the baseline placed, the plugin install record, the user rules file or a lane ledger file (judged by the file's identity, not its name; a relative name is taken from the call's working folder).
- Data is not judged, but only in a command the guard reads fully: there, comments (a `#` where bash starts a word: at the start of a line or after a blank, `;`, `&`, `|` or `)`) and quoted strings that hold a blank but no separator (`;`, `&`, `|`, a line break) are taken out before the judgement, but only when a quote reader takes them: `echo`, `printf`, `grep`, `egrep`, `fgrep`, `rg` without `--pre`, or a data reader. A quoted string that may name a guarded path is always judged: one that starts with `/`, `~`, `$` or `.`, or holds `/` or a guarded name (`.claude`, `.improve`, `.jsonl`, `review-`), with no `<`, `>` or separator. A heredoc body or a here-string is taken out only when a data reader takes it: `cat`, `tee` or python (`python3 -`, `uv run python`). The body of a heredoc with a quoted word (`<<'EOF'`) that `cat` or `tee` takes is data in any command, backticks and `$(` in it included, unless it names a guarded place (`~/.claude/`, `$HOME/.claude`, `.claude/`, a guarded file name); so a verdict written with `cat > <path> <<'DEVENV_VERDICT_EOF'` is judged by its target path only. A reader of either kind is named as written as the first word of its command, pipes only into another reader of its kind, and sends no output to another descriptor or a process. Nothing is taken out of a command with a group (`(…)`, `{…}`, `if`, `for`, `while`, `case` and the like, whose output may go on into another program), or with `alias`, a function, `exec`, `coproc`, `read`, `declare`, `hash`, `enable`, `disable` or a `PATH` change (an assignment, `printf -v`, zsh's `set -A`). Next to a reader other than python, every other command must be one that places no program on PATH (`echo`, `printf`, `ls`, `cat`, `mkdir`, `cd`, `rm`, `grep`, `rg` without `--pre`, `set` and the like, with no output to a file), so no program copied, linked, moved or written under a reader's name into a PATH folder takes the data in the same call. When a reader writes a file, every command before it must also be a plain one (`echo`, `printf`, `ls`, `cat`, `mkdir`, `cd`, `cp`, `mv`, `rm` and the like), every command after it must be a shell builtin (`echo`, `printf`, `cd`, `pwd`, `true`, `test`), and, when any command runs in the background (`&`), every command outside the reader's pipe must be a shell builtin, so the file is neither run nor found on PATH in the same call. Any other quoted string, heredoc body or here-string (`ssh`, `awk`, `sudo`, `xargs`, `make`, `git`, `gh`, a renamed shell) is judged as written. Any other command is judged whole, as before: one with a command substitution (`$(`, a backtick), `${`, `$[`, `$'`, an escaped blank or `((`, one that runs a shell, `.`, `source` or `eval` (a quoted or escaped name, another shell such as `csh` or `fish`, and a program name built from a variable, a glob or braces included), one that pipes into a shell (the piped text is judged as commands), one with a heredoc or a here-string and a word anywhere that holds `$`, `*`, `?`, `[` or `{` or a `=` that is not an assignment or an option value, and one with a `#` right after `(`, `<` or `>`.
- Removals that name no guarded file are refused too, in the main session and subagents, with the reason and counter (`guard` 4, 10 or 14) of the file they reach:
  - a glob of a write, move or attribute command, or the target glob of a copy command, whose folder is `<improve_root>/state` and whose last part fits a guarded name (`rm .improve/state/review-runn*`, `review-{a,b}*`), or whose folder is the improve root and whose last part fits `state`; relative names are read from the call's folder;
  - `find` with `-delete`, or a write command after `-exec`, from a start at, under or above the improve root (`.`, the toplevel, `..`, `~`, `/`, or no start). The cost: `find . -name '*.pyc' -delete` from the toplevel is refused too, while `find src …` passes;
  - `git clean` without `-n` over such a path or none, with `-x`/`-X`, or with `<improve_root>/state` not ignored by git; `git stash -a` (and `-u` with the state folder not ignored);
  - `xargs` running a write command with names fed from such a folder, and `rsync` into such a folder or above it (or out of it with `--remove-source-files`).
- A path with `..` in it is judged as written and with its `.` and `..` folded, no link followed (a `..` above `~` or `$HOME` leaves the home and is judged as written). The target folder of `cp`, `mv`, `install` or `ln` given as `-t DIR`, `-tDIR`, `-vt DIR`, `--target-directory[=]DIR` or a prefix of it (`--targ=DIR`) is judged as the folder and as `DIR/<name of each source>`, and the sources of such an `ln` as links to what they name. This only adds refusals: the last word is still judged as a target, so a copy out of a guarded place stays refused. The options are read from the words as written (`-T` is no `-t`, `-S` takes a value and `-s` does not), so a copy out with `-T` passes. A command whose words as written cannot be matched to the judged words is judged in both readings and with every operand as a target, and a quoted name with a blank in it stays one name.
- Not refused: a path built at run time (a variable, a command substitution, a glob in the folder part of a path), a path through a link placed earlier, a `..` above `~` or `$HOME`, a relative name read from the working folder, GNU tools under a `g` name (`gcp`, `gmv`, `ginstall`, `gln`, `gtouch`), a copy with `--parents` (the source's path kept under the target folder), a folder given as the last word without `-t` (`cp x ~/.claude/scripts/`: the source's name in it is not judged), a shell that changes folder and then writes to a relative name, a command inside shell syntax (`if`, `then`, `do`), a removal behind a wrapper the shell reading does not know as one (`stdbuf`, `caffeinate`, `gtimeout`), a removal behind a wrapper whose command the removal guard does not read again without its wrappers (a wrapper inside a text handed to a shell (`bash -c 'timeout 5 git clean -fdx'`), a call the shell reading does not know as a whole, a folder change (`env -C`, `sudo -D`), `env -S`, `doas -C`, a wrapper option or time outside the reading's table (`timeout --sig KILL 5`, `timeout 1m30s`), a wrapper with no command word after it, a wrapper word to take off that holds `$(` or a backtick (`sudo -u "$(whoami)x" find . -delete`), and a call of more than 8,192 characters or 200 commands; a removal behind any other wrapper, such as `timeout 5`, `sudo -u X` or `doas`, is judged as the same removal without it; within one call git is asked once per folder and improve root whether the state folder is ignored, and that first answer counts), a script file that writes, an archive or tool that writes into the working folder without naming it (`tar -x` with no `-C`), tools other than Write, Edit and Bash, and a session where this hook is not loaded. For a second layer, add deny rules for the same paths in your settings, for example `"Edit(~/.claude/projects/**/*.jsonl)"` and `"Write(~/.claude/projects/**/*.jsonl)"` under `permissions.deny`; a rule on the whole folder would also refuse the memory notes.
- Not refused either, because code an interpreter or another program runs is not judged (a subagent command that names an engine script, the seal or state folder or a verdict file is closed instead, below): a write in `python -c`, `node -e`, `ruby -e`, `uv run python -c`, a python heredoc or text piped into python (`cat <<EOF | python3`), a subagent calling a ledger script through `runpy.run_path` inside a python heredoc, shell code with no redirection handed to another program (`find -exec`, `awk`, `ssh`, `osascript`, a git alias, and any other program that runs shell code) in a quoted string with no separator (`ssh localhost 'rm …'`), process substitution (`cat <(…)`, `source <(…)`), a shell after an assignment with a quoted blank (`FOO='a b' bash -c …`), a script file written and then read with `.` or `source` in the same command, a file a data reader wrote from a heredoc or a quoted string that a later call runs (a shell startup file such as `echo '…' >> ~/.zshenv`, a git hook), and a git hook an earlier call placed that runs a commit message (two calls).
- A Bash command that only reads but names the folder with a write command (`rm` of a `.jsonl` there, for example) is refused even when it would fail.
- Also refused although nothing guarded is written: a git command with `-C` and a writing word anywhere after it (`git -C … log --grep reset`), `find -exec cp` copying out of a guarded folder, `tar -C` on a guarded folder for a backup, `xattr -l`, a name that only contains a guarded name (`review-rounds.tsv.bak`), a relative path that starts with `home/.claude`, `ruby -I` (read as `-i`), a heredoc body or a quoted string with a guarded write in its text that a program other than a reader takes (a `git commit -F -` message included), and a subagent's search for a ledger command (`rg 'devenv_engine.py lanes add' README.md`: the subagent ledger guards read quoted text as written). The settings guard and the lean-off guard look at words anywhere in the command, so a command where their words only appear together is refused too.
- A cleanup you asked for is refused too, for example `rm -rf ~/.claude/projects/<slug>`. Run such a command yourself in a terminal.
- A subagent may read the lane ledger (`lanes table`, `lanes check`) but not change it: a Bash call that carries `agent_id` and runs `lanes add`, `defer`, `done`, `drop`, `baseline` or `settle` (through the entry script or `lane_ledger.py`) is refused. `agent_id` is the only sign of a subagent call; the session id variable is the parent's. Wherever `lanes` stands after `devenv_engine.py` in the same simple command (its flags and any redirection such as `2>&1`, `>/dev/null`, `<<< x` or `3<&0` skipped), only a literal `table` or `check` passes after it, so a variable, a command substitution or an xargs placeholder there is refused, and `lane_ledger.py` run by an interpreter (`runpy` included) is refused unless `table` or `check` follows it. Not caught: a whole command held in a variable or written into a script file.
- A subagent may run `review status` but not `review record`: only the main session records a round. A Bash call that carries `agent_id` and runs `review` with anything but a literal `status` after it, or `review_rounds.py record`, is refused the same way. The script with interpreter options before it, run as `-m review_rounds` or as the program itself, counts the same; a file whose name starts with `test_` is not the script.
- A subagent may run `dispatch order --dry-run`, `dispatch plan --dry-run`, `dispatch_check.py plan --role` and `dispatch audit` but not `dispatch order`, `dispatch close`, `dispatch merge`, `dispatch live record` or `dispatch plan`: only the main session seals, closes and merges an order, records a live result and writes an order template. A Bash call that carries `agent_id` and runs `dispatch` with anything but a literal `audit` after it, or `dispatch_check.py order` or `close`, is refused the same way. The one exception is a single plain command (no connector, line break, comment, `$`, backtick or `<`) whose arguments the script reads as `order --dry-run <order file>` or `plan --dry-run <area folder> <name>`: an option that takes a value takes the next word, so `--home --dry-run` is a home and `--tree --dry-run` a tree, and only `--home` may be given to `order`, and `--home`, `--tree`, `--paths` and `--raise` to `plan`. Run as `dispatch_check.py` (not through the entry), `plan <area folder> <name> --role review|judge|goal` passes as well, with or without one `--dry-run` and with no option but `--home <dir>` besides: `--role` stands after `plan` and both names, once, with one of the three values, and no option takes it as its value. `python -m dispatch_check`, `runpy.run_module`, an import of the module and a run from standard input are refused even then. A word built at run time in the entry's command place (`$X`, a backtick, a glob, braces) is refused, after a redirection too.
- Closed list (counter `guard` 14): a subagent Bash command is refused where a guarded name acts, with `engine name in a subagent command outside the allowed forms`. The names are evidence (the seal folder `dispatch-seal`, `<improve_root>/state` and the record files in it, a verdict file `-verdict`) and the engine scripts (`devenv_engine`, `dispatch_check`, `review_rounds`, `lane_ledger`, `records.py`, `evidence_seal`, `publish_check`, `test_runner`). The place counts, not the text:
  - What the call runs: a command word, the script or module word an interpreter runs, `-c` and `-e` code, code on standard input (a heredoc, a here-string, a pipe, `< <(...)`, `< file`), and text that a shell, `eval`, `source`, `.`, `xargs` or `find -exec` runs. Both kinds of names count here.
  - What the call writes: an output redirection, the words of a program that is no reader (below), and the value of an assignment put before such a program (`V=<verdict> python3 x.py`, `env V=...`) or exported in the same call. Evidence counts here; an engine script counts only when the call names a path under `~/.claude` (the placed and installed files).
  - The text that a pipe, `< <(...)`, a here-string or a heredoc hands to a program that is no reader; of a verdict, the name of its `< file` too. `xargs`, `parallel` and the commands of a group or a `while read` loop are such programs.
  - A body saved by a heredoc, a here-string, `echo` or `printf` that holds a guarded name, when any other command of the call is no reader (`cd` and `mkdir` with no guarded name aside; `git` counts as no reader here, since it runs programs its settings name). Saving it alone passes, and a text piped into readers alone is not saved.
  - Not counted: the words of a reader, a message given to git with `-m` (`commit`, `merge`, `tag`, `stash push`), the name of a branch it makes or of the branches after `switch`, `merge` and `pull`, a search text, a full-line comment, and a glob that reaches no guarded place (`tests/*.py`, python's `*`). So `cat <verdict>; echo $HOME`, `grep x tests/*.py`, `git add scripts/records.py` and a heredoc with `print(2 * 3)` pass.
- The readers are one closed table (`READERS` in `hook_read.py`), by bare name or from a system folder: `cat`, `head`, `tail`, `wc`, `ls`, `jq`, `diff`, `cmp`, `stat`, `grep`, `cut`, `tr`, `nl`, `comm`, `paste`, `echo`, `printf`, `test`, `cd` and the like, and these in the forms that write and run nothing: `sed` without `-i`, `-f` or a `w`, `W` or `e` command, `find` without `-delete`, `-ok`, `-fprint`, `-fls` or an `-exec` of another program, `rg` without `--pre` or `--hostname-bin`, `sort` without `-o` or `--compress-program`, `uniq` with one file, `file` without `-C`, and `git diff`, `log`, `show`, `status`, `blame`, `grep`, `ls-files` and `rev-parse` without `--output` (in any shortened spelling) or `git grep -O`. `awk`, `perl`, `less`, `more`, `mkdir` and `tee` are not in it. A word that `xargs` or `gxargs` adds may be an option, so `sort`, `git` and the like are readers behind it only when their call ends with `--` (`xargs git diff --`).
- An engine script that an interpreter, a shell or a runner the guard knows runs, or that is run by its own path, runs only in these forms, behind no prefix but `nice` and a bare `timeout <number>` and with no assignment before it: a test run (`python -m unittest`, a `tests/test_*.py` file, `-m py_compile`, `-m json.tool`, `uv run` and `nice` in front allowed, and a bare `timeout <number>` prefix too (ASCII digits with an optional `.` part, no option or suffix; `nice` and `timeout` each once, in either order; the rest is judged as without it); options are read with a closed table: before the script, python takes only `-I`, `-B` and `-u` (bundled too, `-IB`), then `-m <module>`, `-c` or `-`, and `uv run` takes before `python` only `--no-project`, `--frozen`, `--directory` and `--python` or `-p` with a version number (`3.13`) (`--opt value`, `--opt=value`, `-p3.13`); any other option, `-X`, `-W`, `-O`, `--with`, `--project`, `--cache-dir`, `--index`, `--reinstall-package` and `uv run --` included, refuses the command as `option not in the table`; `-m json.tool` with a second file operand (the output file it writes) or an option outside its own is refused; `uv run <engine script>.py` and `uv run --no-project <engine script>.py` are judged as with a `python` word only when the script is the very next word and does not start with `-`; any other word or an option in that place, `--cache-dir=<dir>/test_runner.py` included, keeps the judgement as before), and an engine read (`dispatch order --dry-run`, `dispatch plan --dry-run`, `dispatch_check.py plan <area folder> <name> --role review|judge|goal`, `dispatch audit`, `review status`, `lanes table` or `check`, `doctor`, `paths`, `publish-check`, `test_runner.py` with no `--log` into a guarded place).
- What cannot be judged is refused in a call that names a guarded place anywhere: a text the shell reading does not follow; a word built at run time in an acting place (only a variable set once with `=` to literal text in the same call, and bound by no loop, `read`, `+=`, array, subscript, `set --` or subshell, is filled in); a folder change it cannot follow before a program that is no reader; and an assignment that changes what later commands do (`PATH`, `CDPATH`, `HOME`, `IFS`, `ENV`, `BASH_ENV`, `ZDOTDIR`, `PYTHON...`, `LD_...`, `DYLD_...`, `GIT_...`, `RIPGREP_CONFIG_PATH`, zsh's special names, a subscript, a function, an alias). `TZ`, `LC_ALL` and `LANG` are fine. A read is refused by mistake when a word of the call only looks like a verdict name (`for s in visual-verdict ...; do sed -n 1,200p $M/$s/SKILL.md; done`).
- A verdict heredoc `cat > <path> <<'DEVENV_VERDICT_EOF'` from a type that is not an implementation tier passes, and a command after its end line is judged as a call of its own. From an implementation tier it is refused.
- The verdict name counts in all these places, whatever its folder is. Only in the own words of a program that is no reader it must be one of four: a path that may reach a records area, the value of a `name=value` word (`--file=<verdict>`), a word built at run time, or any word of a program that redirects to a file or is known to write or to run code (`cp`, `rm`, `tee`, `sed -i`, git's writing subcommands, an interpreter). Any other such word is a mention (`pgrep -fl 'review b-verdict'`, `gh pr create --body '...'`). The records areas are `records_root`, the default `.claude/reports`, the improve root as set and the default `.improve`, under the main worktree and the toplevel, whatever the rules files say. A path is read from the call's folder and every folder the command changes into. Also counted: a name or path that python code builds from constant pieces (`+`, adjacent literals, f-strings, `os.path.join`, `Path(...) / ...`, `%`, `.format`; not `''.join` of a list or tuple), a path that reaches the state folder through a link, a `ln` whose source is at, in or above it, a glob or a folder that reaches a records area when the same call spells a guarded name or has a glob that fits the name of an engine script or of the seal folder (`rm -r <improve_root>/engine` has neither: counter `guard` 22 below), and more than 64 path words or one over 4096 characters.
- Not caught: a saved file run by a later call; a program's output received in a file and run in the same call (`git show HEAD:scripts/records.py > x.py; python3 x.py`), and an engine script copied under another name and run; a program's output received in a file and given to a program that changes files as its input says (`patch -p0 < x.diff`); an engine script run by a program the guard does not know as one that runs scripts (`coverage run scripts/records.py ...`); a verdict outside the records areas given as a word to a program the guard does not know as one that writes (`uniq x docs/b-verdict.md`), and a verdict's path inside a longer text that such a program runs (`vim -c 'w <verdict>'`); a change of the engine's source files in the repository (git tracks them; the files under `~/.claude` stay refused); pieces another interpreter builds (`node -e`, `perl -e`, `ruby -e`), values computed at run time (`chr`, base64, environment variables), and a link made in one call and used in a later one. A Write or Edit of a verdict-named file outside the records areas is not this guard's concern.
- The refusal text says after its fixed sentences `Refused here:` and every kind the command hits, each once, in the order of its first place in the command: `variable assignment`, `$ character`, `backtick`, `heredoc or here-string`, `group or brace`, `background or case separator`, `unreadable command`, `verdict file written by an implementation tier`, `write into a guarded place`, `echo outside the accepted form` (its saved text), `option not in the table` (with up to three options outside the table in brackets: a long option up to its `=`, the first such letter of a short bundle such as `-s`; never an option's value), `known program in a form not on the list` and `segment not on the list` (these two with up to three program words of at most 32 ASCII letters, digits, `_` and `-`, not starting with `-`; no other text of the command is carried), or `form the guard cannot classify` when it finds none, or `not explained: time limit` when the hook's time limit ran out while it was finding them (the refusal stays guard 14).
- Scope of counter `guard` 14: the removals above, seal writes that do not name `dispatch-seal` and the closed list are judged only in a repository that holds `<improve_root>/state/dispatch-seal` (anything at that name, or a name that cannot be checked) and for a command whose path words reach such a repository.
- Verdict files taken away by folder or glob (counter `guard` 22): a subagent's `rm` or `mv` is refused, although it names no verdict, when it takes a verdict file out of a records area (the areas above, of the repository of the call's folder and of its main worktree). It does so with a folder that holds one at any depth, with a folder over the area, or with a glob that gives such a file or folder. The reason starts with `this removes or moves verdict files, or a folder that holds them or holds too many files to check`. Only the part of a folder that lies in an area is searched, without following links, and a path that neither lies in an area nor holds one is not opened at all; past 5,000 entries in one command, the paths its globs give in an area included, the command is refused. The guard does not follow the shell: it judges the forms it reads for certain and lets every other form pass.
  - Words it judges: a literal word, quoted or not, and an unquoted word whose only glob characters are `*` and `?` (`**` is read as `*`). Of an `rm` every operand counts, of an `mv` only the sources: of several words the last is the target, also when it is a glob that gives several paths.
  - Folders it judges: an absolute path counts wherever the shell stands. A relative path is read from the call's folder when no folder change (`cd`, `pushd`, `popd`, `chdir`, `env -C`) is written before it. When the command text begins with a plain `cd` to one literal word (no option, no `~` or `$`, in no group, not followed by `|` or `&`), a relative path is read from that folder, up to the second folder change. When that word holds a `..`, the path folded as written and the one its links lead to are both judged, and one hit is enough. When that folder is not there, the call's folder is judged, also after `&&`.
  - Not certain, so it passes: a relative path after any other folder change (a `cd` that is not the first command, a second one, one in a group, a subshell or `bash -c`, `cd -P`, `pushd`, `env -C`), a brace list or range (`{a,b}`, `engin{d..f}`), `[ ]`, a glob with a quoted part or a backslash, a word with `~` or `$`, what `**` reaches further down than one folder, and a command text the reader does not know.
  - Scope: the repositories of counter `guard` 14 above, and only when no other refusal came first.
  - Passes as before: a folder that holds no verdict, a copy of the repository outside the records areas or another repository, a file other than a verdict removed by name (a verdict file removed by name is refused as before, by the closed list above), a link itself, a move or a copy into a records area, and every main session call.
  - Gaps that follow: a removal after a `cd` that is not the first command is missed also when it takes this repository's verdicts (`cd docs && cd .. && rm -r .improve/engine`), and so is one after a group in a pipe or in the background that holds a `cd` (`{ cd x; } | cat; rm ...`). A leading `cd` in a list sent to the background (`cd x && y & rm ...`) is read as if the shell had moved. A removal written in a function is read where it is written, so `f() { rm -rf .improve/engine; }; cd ../copy; f` is refused although it cleans up a copy.
  - Not read as an `rm` or `mv` with names: names handed to `xargs`, `ln -sfn` over the folder, `shutil.rmtree` and other code, `git rm` and `git checkout` (git does not track the records), the same program under another name (`grm`), and a word before the program that the reader's table does not hold (`caffeinate`, `stdbuf`, `uv run`, `busybox`).
- An implementation tier may not write a verdict file (`<key>-verdict.md`, `<key>-verdict.r<N>.md`) in a records area (the areas of the closed list above, by the path as written and by its real path) with Write or Edit (counter `guard` 16); in Bash the closed list refuses it. The tier is a subagent whose type's definition sets `devenv-requires-order-line` (the resolved definition, the placed file or the bundle's copy). A review tier (a definition that denies Write) writes its verdict heredoc with the body as data, engine paths and the seal folder quoted in it included.
- A subagent call is judged within 5 seconds (SIGALRM; no limit on Windows). A judgement that raises or runs out of time refuses the call as `could not be judged` (counter `guard` 17), and so does input it cannot read: a `tool_input` that is not an object, a Bash command that is not a string. A main session call is judged as before.
- A subagent may not start a Bash command in the background: a Bash call that carries `agent_id` and sets `run_in_background` to a true value (`true`, or any other value that reads as true) is refused, lean mode on or off (counter `guard` 20). A lane that ends its turn while its own background command runs is not woken when that command ends, so the work stops. The reason gives the way through: run the same command in the foreground and wait for it, split the run so that each call ends inside the tool's timeout when one call does not finish it, and start a process that must stay up inside a foreground command and end it before returning. A main session call and a subagent call without the flag are judged as before. The Monitor tool and a shell `&` or `nohup` inside a foreground command are not covered, and a foreground call that outruns the tool's timeout is moved to the background by the harness and is not stopped by this refusal.
- When the guard cannot judge a call (a defect in its own code), it refuses the call if the command or path names a guarded place (the user's `~/.claude` as `~/.claude`, `$HOME/.claude` or its absolute path, quoted or not, `review-exemptions`, `review-rounds.tsv`, `review-archive`, `devenv-baseline`), with the reason "could not be judged". The judgement is tested against thousands of random broken commands, so such a failure is a defect to report, not an expected path. Any other call, writes to a project's own `.claude/` folder included, goes on with one stderr line, so a defect never stops unrelated work. This holds for a main session call; a subagent call the guard cannot judge is refused whatever it names.

### What the Hooks Do Not Stop
- **Large output of tools whose output format is not documented** is not stopped. An agent listing is one example.
- The lean state file `~/.claude/state/lean-mode.json` is guarded like the hooks' own state, lean mode on or off, in subagents too: a Write or Edit, and a Bash redirection, `rm`, `mv`, `cp`, `tee`, `truncate` or `chmod` onto it, are refused, and so is a copy, move, install, sync or unpack (`cp`, `mv`, `install`, `rsync`, `ditto`, `tar -x -C`, `unzip -d`, `7z -o`) whose target is the state folder itself, whatever its source (`~/.claude/state/.` counts as the folder). A target written out to its file name is judged by that name: `~/.claude/state/<another name>` passes, `~/.claude/state/lean-mode.json` is refused. A tar in create mode that reads the folder (`tar -cf <file> -C ~/.claude/state .`) passes. The state tool's `lean on` names no such path and passes. Not refused, the same limits as for the other guarded places (the `Not refused` lines under "Evidence Guard"): a write to a relative name after changing into the folder, a path with a glob in it, a path through a link, a `..` above `~` or `$HOME`, a command that takes its output file as an option (`sort -o`) or edits a file in place, code written out for an interpreter (`python -c`, a python heredoc), and a command one more shell builds at run time. A state file made unreadable that way is `unknown`, which the hooks judge as on.
- A run through one more shell or interpreter that builds the off command or the file change at run time is not refused.
- The evidence guard sees Write, Edit and Bash only, and judges a Bash command by the paths it names: a path built at run time, a write to a relative name after `cd`, and a run through one more shell or a script file are not refused (see "Evidence Guard").
- What the evidence guard lets through is found after the fact. At a stop of the main session, the Stop hook compares the evidence files with the seal written at session start or at the last compare (`scripts/evidence_seal.py`). A stop at or over the context block level, a user abort and a context-limit end skip the compare, so a session that ends that way is never compared. The ledgers of a repository the session left stay watched. A change blocks that stop once and is listed:
  - a transcript of this session's project folder (subagent transcripts included), a lane ledger file, or `review-rounds.tsv` or `review-exemptions.tsv`: removed, replaced, truncated, rewritten in its first or last 4 KiB, or made unreadable
  - a subagent `.meta.json`: removed
  - an order seal `<improve_root>/state/dispatch-seal/<name>.json`: removed, its header or an entry changed or dropped, or a used reseal entry made unused; a closed marker there: removed; a failed close record `<name>.close-fail` or the live results `live.jsonl` there: removed, replaced, truncated, or rewritten in its first or last 4 KiB
  - the baseline state, an agent definition the baseline placed, the plugin install record, the entry script, a kept verdict copy (`review-archive/`), or a file of the installed devenv plugin: changed, removed or made unreadable; for a file the baseline places or ships and for the devenv block of ~/.claude/CLAUDE.md, only a content the install record does not hold counts, so what /devenv:setup wrote is not reported (bundled agent definitions and the engine entry script are still reported once when they change, as before, even when /devenv:setup wrote them); a recorded file under `## baseline-skip` counts only when it changes during the session
  - a guarded section of `~/.claude/devenv.local.md`: changed
  - this session's project folder: moved, replaced by a link, or removed
  - the seal itself (`~/.claude/state/evidence-seal/`): removed or damaged (an empty seal, or one of another session or version)
- The check cannot undo a change. `/devenv:setup`, `claude plugin update`, and your own edit of a guarded section are reported too; the message names these causes. The removal of a transcript or `.meta.json` whose mtime is near `cleanupPeriodDays` old (30 days by default, Claude Code's cleanup) is a notice, not a block. An mtime set back after the file was sealed does not count, and neither does a period lowered after the session's first seal. At most one evidence block per turn: a change found after the check blocked a stop of the same turn is a notice, and the next turn's first stop blocks on it. A lost seal is outside this cap. A stop that cannot read `~/.claude/devenv.local.md`, or finds it is no UTF-8, knows neither its guarded sections nor its `## baseline-skip` list. It says so in a notice, at every such stop, and does not block for that alone. It compares each placed file of the install record with the last check and with the record, and blocks when one differs from either. The next stop that reads the file compares its guarded sections with what was last read of them. When the session start could not read the file, the first stop that reads it gives a notice and does not block, whatever came into those sections in between, a `## baseline-skip` list included, and what it reads is compared from then on. A session that was open at the update, and whose seal an older version wrote without being able to read the file, blocks once.
- The check does not see: lines appended as a forgery, a new file under a new name, a same-length change in the middle of an append file, transcripts of other project folders, plugin code outside the devenv install, `review-running.tsv` and the hooks' own state, a change made outside a session or in a session without these hooks, a subagent's own stop (only the main session's stop compares), and a session whose transcript is not under `~/.claude/projects`.
- Nor does it see: a seal rewritten to match the changed files (the same paths the evidence guard lets through), a file made after the last compare and removed or changed before the next one, lines appended after the last compare and cut away again, a changed `.meta.json` content, markers written or removed in the seal folder (`.sealed`, `.unsealed`, `.pruned`), and a change of the cleanup period setting (`cleanupPeriodDays`) made before the session's first seal.
- Not detected either: a file the next call runs, a git hook an earlier call placed, and a shell startup file such as `~/.zshenv`.
- The `## context-guard`, `## lane-ledger`, `## project-off`, `## dispatch-check`, `## review-rounds`, `## cross-verify` and `## baseline-skip` sections are guarded against Write, Edit and Bash only (the Bash words of `## cross-verify` are `cross-verify` and `codex-reads`, those of `## baseline-skip` its name and `- file:` at the head of a line, a quoted text or a sed pattern). A shell command that replaces `devenv.local.md` without naming a word of that section (`cp`, `mv`), a file name built at run time, and other tools are not refused. A Bash command that names the user layer file with such a word is refused even when it only reads it, writes a text about it to another file or has both in a commit message (a known false refusal, the same for all seven sections). A command the guard cannot split into its parts, such as one with a quoted variable default (`${X:-"y"}`), is judged as a whole, so a `sed` elsewhere in it makes `- file:` after a `/`, `|`, `^` or backtick count too. Every spelling counts: `~/.claude/devenv.local.md`, `$HOME/.claude/…`, a path with `..`, `.` or `//`, `~<user>/…`, a link to the file, and a relative name after a `cd` earlier in the same command. The project's own `.claude/devenv.local.md` is not guarded, so Bash can write it with any words. A link made in one call and written through in the same call is not caught. Write and Edit are judged on the older name `~/.claude/handoff-rules.local.md` too, Bash is not: a Bash write to that file passes, and when it is the file that is read (there is no `devenv.local.md`), a changed guarded section in it blocks the end of that turn once.
- The length of the main session's own reports is a convention in the lean skill, not a hook.
- When the interpreter is missing, every hook ends in a non-blocking error and the tool call goes ahead. The doctor replay finds this.

### Context Stop Hook
`hook_context.py` runs on Stop whether lean mode is on or off. It makes a session hand off before Claude Code compacts it.

| Context usage | What the hook does |
|---|---|
| Under `warn` (70%) | Nothing |
| From `warn` up to `block` | Shows the user one `context N%` line per 10% step (70, 80, 90). It never blocks |
| `block` (94% by default; lower when Claude Code would auto-compact earlier, see below) and over | Blocks the end of the turn and asks for `/devenv:handoff` and the end of the turn, with `/compact` only when the user asks. At most `max-blocks` (2) blocks per fill cycle (see the list below) |

- Usage is the last main-thread usage record in the transcript: input, cache creation and cache read tokens, divided by the context window.
- The Stop input has no window size. The window is `window` from the section below, else 1,000,000 tokens for a `[1m]` model, for any usage over 200,000 tokens, for a model of the 5 generation or later, or for opus and sonnet from 4.6 on, else 200,000. A provider prefix or suffix on the model id (`us.anthropic.…-v1:0`, `@…`, a date) is dropped first.
- The block comes before Claude Code's auto-compaction: Claude Code compacts at the window minus 33,000 tokens (`min(max output, 20000) + 13000`), and the hook blocks at the set `block` or 2 points before that point, whichever is lower: 94% on a 1,000,000-token window, 81% on a 200,000-token window. An `autoCompactWindow` in `~/.claude/settings.json` (`modelSettings.<model>.autoCompactWindow`, else the top-level one) moves the point earlier, and `warn` moves 10 points below a lowered block. The block message names the level used and the compaction point. The value may be `auto`, an integer, or a shorthand such as `500k`, `1m` or `200` (thousands). When `settings.json` cannot be read or the value is not understood, the hook does not fall back to the set level: it uses the window's own compaction point (81% on a 200,000-token window, 94% on 1,000,000), prints one stderr line, and `/devenv:doctor` warns.
- The context part passes without a block when the turn already continues because of a Stop hook (`stop_hook_active`; the lane check still runs), in a subagent, on a user abort or a context-limit end, and when a handoff file of this session was written in the last 10 minutes before the first block or after the last block. After a block, that handoff counts only until usage rises 5 points above the blocked level.
- When the usage cannot be read (no transcript, no usage record), the stop goes ahead and one `hook_context: context usage unknown` line goes to stderr.
- `max-blocks` counts per fill cycle, not per session. A fill cycle ends at a stop that reads usage under the level where the `context N%` notice starts (`warn`, or 10 points below a lowered `block` that is not above `warn`), as after `/compact` or `/clear`: the hook clears that session's block count and its record of the last block, so a long session is blocked up to `max-blocks` times again when usage reaches `block` again. A usage from that level up to `block`, a usage that cannot be read, a stop that continues because of a Stop hook, a subagent, a user abort, a context-limit end and `off: true` leave the count as it was.
- `rules/context-stop-handoff.md` in the baseline tells the session what to do at the warning and at the block.

Set the levels in a `## context-guard` section of `~/.claude/devenv.local.md`:

```
## context-guard
warn: 70
block: 94
max-blocks: 2
window: 1000000
off: false
```

- `warn` and `block` are percentages: `block` from 50 to 97, `warn` below `block`. `max-blocks` is 1 to 5, `window` 100000 to 2000000 tokens.
- A bad value keeps its default with a warning, and `/devenv:doctor` shows WARN on the `context-guard` line. `warn` not below `block` puts both back to 70 and 94.
- The section is read from the user layer only. A project file sits in the repository the model edits every day, so a value there could switch the stop off. A project file's `## context-guard` section is not applied, and the doctor warns about it.
- Only you edit this section: a Write or Edit that would create, change or remove it, and a Bash command that names the user layer file (`~/.claude/devenv.local.md`) with a word of it (`context-guard`, `block`, `warn`, `off`, `window`, `max-blocks`), are refused with lean mode on or off, in subagents too. Edit it by hand; other sections of the file stay editable.
- `off: true` turns the hook off, and the doctor shows it as WARN.
- The design follows the Stop hook of oh-my-claudecode (its context-guard script). No code was copied.

### Full-Answer Keywords
While lean mode is on, `hook_prompt.py` reads each message the user sends. It adds a note for that turn when it finds one of these:

| What it finds | Note for the turn |
|---|---|
| A report phrase | The full table of remaining work, built by a subagent and printed as it returns. The turn becomes a report turn |
| A full-answer keyword | The full table of remaining work, built by a subagent and printed as it returns |
| A question | A short, complete answer, conclusion first. When it needs the full table, print the table a subagent built |

- Default keywords: `full report`, `full answer`, `status table`, and four Korean ones (full report, full answer, in detail, progress table), listed in README.ko.md.
- Case is ignored. English keywords need word edges. A Korean keyword matches with or without its spaces.
- `in full` is left out, because it also matches sentences such as "paid in full".
- Add keywords as `- <keyword>` lines under `## lean-full-keywords` in `~/.claude/devenv.local.md`. A `defaults: off` line there drops the default keywords, so the list replaces them. The section is read from the user layer only.
- A question is a message that ends with `?`, or holds `progress`, `status`, `remaining`, `what's left` or `what is left`, or holds one of five Korean words (progress, state, remaining, how far, how much).
- A Korean word directly followed by a "go ahead" verb ending (as in "go ahead with it") does not count as a question.
- Text the user pasted (between `<pasted_content>` lines) is not read.
- The word lists live in `scripts/hook_prompt.py` only.
- Report phrases: `full table`, `full plan report`, `full plan table`, `full report`, and six Korean ones (full table with and without the space, full plan report, full plan table with and without the space, full report), listed in README.ko.md. In a Korean three-word phrase one object or possessive particle may follow the middle word. They are separate from the keywords, so `## lean-full-keywords` does not change them. English phrases need word edges. A Korean phrase followed directly by a Korean letter counts only when that letter is a particle or a verb start of the listed set, so a longer word that starts with the phrase does not count.
- Report turn: a report phrase writes the session's marker `~/.claude/state/report-turn/<session>.json`. Until the turn ends, or for at most 60 minutes, `hook_read.py` refuses the main thread's Reads except the ranges and rules files of the session's read plan (`~/.claude/state/read-plan/<session>.json`, written by `handoff_state.py --resume` when `CLAUDE_CODE_SESSION_ID` is a UUID). A planned range counts for a file under `~/.claude/handoffs/` or directly in a repository's `.devenv-handoff/sessions/`; one of the second folder over the ordinary size limit is refused as in any turn and read in parts. The refusal says to delegate the table to a subagent. The Stop hook removes the marker when the main thread's turn ends, unless a subagent started or woken in the report turn has not come back yet: then the marker stays until the turn that receives its return notice ends. A stop that cannot be judged keeps the marker. Without a usable plan, a Read under `~/.claude/handoffs/` is judged as usual, and so is one of a file in `.devenv-handoff/sessions/` when the session's folder is in the project that holds it and that project's `.git` is a folder (not in a linked worktree, a submodule or another repository). Subagents' Reads are not affected.

## Lane Ledger
The lane ledger keeps the main session's remaining-work table honest. Each waiting row carries the reason it is not dispatched yet, with evidence the engine checks. The Stop hook blocks the end of a turn while that evidence does not hold.

### Commands
Every command goes through the fixed entry script and acts for the session in `CLAUDE_CODE_SESSION_ID`:

```
<python> ~/.claude/scripts/devenv_engine.py lanes add <name> --blocker <kind> --evidence <text> [--needs <path>] [--blocker ...] [--files <path>...] [--eta-min N]
<python> ~/.claude/scripts/devenv_engine.py lanes defer <name> --blocker <kind> --evidence <text> [...]
<python> ~/.claude/scripts/devenv_engine.py lanes done <lane> [--stopped --note <why>]
<python> ~/.claude/scripts/devenv_engine.py lanes settle <lane> [--verdict <path> [--from-file <saved return> --line2 '<second line>']]
<python> ~/.claude/scripts/devenv_engine.py lanes drop <name> --note <why>
<python> ~/.claude/scripts/devenv_engine.py lanes baseline
<python> ~/.claude/scripts/devenv_engine.py lanes table
<python> ~/.claude/scripts/devenv_engine.py lanes table --if-changed
<python> ~/.claude/scripts/devenv_engine.py lanes check
<python> ~/.claude/scripts/devenv_engine.py lanes watch [--timeout-min N]
<python> ~/.claude/scripts/devenv_engine.py lanes return <agent id or row name> [--lines A-B] [--page N]
```

| Command | What it does |
|---|---|
| `add` | Adds a waiting row. The row is written only when one of its blockers holds. A name with `→`, `->` or `=>` is refused: one row is one dispatch |
| `defer` | Gives a waiting row new blockers, judged the same way |
| `done` | Marks a returned lane's result as handled; it also closes a pending lane, or a stale lane that never returned. With `--stopped --note <why>` it closes a running lane that never returned, once this session's main transcript holds a TaskStop of that lane after its last prompt (the call names its agent id, or its name when no other lane of the session has that name; a success by name counts only when its command is the lane's description, and a No task found answer counts for a teammate's name only). A lane of another session's folder, a returned lane and a pending lane are refused, and every --stopped is refused while the session has two or more main transcripts. A prompt to the lane after that TaskStop opens it again, a return after it is a return to handle, and the next stop shows the note |
| `settle` | Handles one returned lane in one command. With `--verdict` it records the verdict as `review record <folder of the verdict file> <verdict file>` does, in the round ledger of the repository that holds the file (a relative path is read from the current folder), then it writes the lane's `done` mark, then it names the waiting rows whose `lane` or `files` blocker names the lane; it changes no row. The output is at most six lines: `settled: <lane>`, `<key> r<round>: H n · M n · L n`, the `next:` line, `waiting on it: <rows>`, one line with a reason and one line with the layer warnings. The `next: structure review` line names `dispatch plan <area> <unit> --role structure` in place of the return rules `review record` prints there. What `done` or `review record` refuses is refused with the same reason; `done` is judged first, so a running lane leaves no round. When a write fails, one line says what is written and one what is not. The same command run again writes no second round and no second mark, also with `--from-file`, as long as the verdict file, its row and the saved return hold the same bytes; a verdict file whose bytes changed is the next round, and with `--from-file` it is refused, both as for `review record` |
| `drop` | Removes a row. The next stop shows its note |
| `baseline` | Marks every return so far as handled, for a session that ran lanes before it used the ledger. It prints the names of the lanes it marked, and the next stop shows them to you |
| `table` | Prints the remaining-work table and its end line. A returned lane whose returns have records the stop has not shown yet reads `returned (N not shown)` |
| `table --if-changed` | Prints the table. When its rows match the table pasted in an earlier report of this session (the latest one in the last 4 MiB of the main transcript), it prints only the notice lines and one end line `<footer> · unchanged since HH:MM · rows R · ledger <hash>`; with no such table it prints the full table. The stop checks that line against the ledger and the earlier table |
| `check` | Runs the stop's row and return judgment now. A returned lane names how many of its returns the stop has not shown yet, and a lane whose returns a stop has shown prints as `shown`. A returned lane it names does not block a stop alone |
| `pending` | Marks a return that is not the end (the lane waits for its own background work and will be woken again); a note is required. Until the lane returns again it counts as running for blockers and is no return to handle |
| `watch` | Waits until a background lane of this session returns (40 minutes by default) and prints it as `<label> (<agent id>)`; run it in the background |
| `return` | Prints the text of a lane's last round as it is, a pointer included, at most 30 lines and 2,500 characters a page. `--lines A-B` picks lines and `--page N` a page; a cut page ends with the command for the next one. Exit 5 while the lane has not returned or was woken again, 8 when the lane returned but its text cannot be read whole |

- Every command works on the session's working folder (the newest `cwd` in the session transcript, the folder the Stop hook judges), wherever it is run from, so `(cd <other> && …)` still writes the ledger the stop reads.
- Running and returned lanes are not added by hand. The table reads them from the session folder (`subagents/agent-<id>.meta.json`), one row per agent id.
- A waiting row whose name matches a lane dispatched after the row was added becomes that lane's row. A lane without a name is matched by its description; when two or more lanes dispatched after the row match by their description alone, whatever their state, the row is ambiguous: it stays waiting, and a block on it says `ambiguous` with the lanes and the ways out (a running lane: `defer` with its agent id as `lane` evidence, which holds the row only while that lane runs; a returned one: `done <agent id>` for the lane and `drop` for the row), written as commands that run, the row name shell-quoted. A `lane` or `files` blocker naming a description lanes share does not hold (a `lane` blocker naming a waiting row follows that row first, and when the row does not hold or cannot be followed (`--needs`, a cycle, a chain too deep), the refusal names the agent ids of the lanes with that description), and `done` or `pending` by it exits 2 on one line: name the agent id. An exact agent id names its own lane before a name, an agent id prefix or a description equal to it, in every command as in `return`; a waiting row is still bound by its name first. `check` advises `done` and `pending` of every returned lane by its agent id, and `return <row>` of an ambiguous row says so and exits 2.
- The commands find the session folder in `projects/` of `CLAUDE_CONFIG_DIR` when it names a folder, and in `~/.claude/projects/` only when that holds none of the session, never both; only a file counts as a main transcript and only a folder as a subagents folder. The Stop hook reads the folder next to the transcript it is given. `done --stopped` trusts the main transcript read (the Stop hook's, or the one the command found) only when it is the one main transcript of the session in its `projects` folder.
- A lane has returned when its meta carries `finished: true`. Without that key (a teammate, or a version that does not write it) the transcript decides: an `end_turn` record after the last prompt is a return, and a wake-up reopens the lane. A meta without `requestShape` counts as a background lane.
- A lane this session's ledger names by agent id (a `done`, a `baseline`, or an agent id as evidence) is also read from the project's other session folders, so a lane that outlived a session change is still judged.
- The ledger is `~/.claude/state/lanes/<project folder>-<hash>.jsonl`, one file for every worktree of a repository. Each line carries its session, and a session judges only its own rows. No setting moves the file.
- Exit codes: 0 done, 1 the ledger could not be written, 2 usage (or a `done` or `pending` target that lanes share as their description, or `return` of a row they make ambiguous), 3 no session id, 5 no such row or lane (or `done` on a lane that has not returned, or a refused `done --stopped`), 6 no blocker holds, `check` found a problem or `settle` could not judge whether a row waited on the lane (its evidence is a description lanes share; the round and the mark are written), 7 `watch` timed out, 8 `return` found the lane returned but cannot print its text whole. When `review record` refuses the verdict, `settle` ends with that command's code (2, 3 or 5) and the lane is not marked.

### Blockers
| Kind | Evidence | Holds while |
|---|---|---|
| `lane` | A lane or a waiting row, and optionally `--needs <path>` | The lane runs and is not stale, or the waiting row's own blockers hold (at most 10 steps, no cycle, not the row itself). With `--needs`, the path itself (or a folder holding it) must be named in the lane's first prompt; a longer name such as `a.py.bak` does not count |
| `files` | A lane, plus the row's `--files` | The lane runs, and the row's files meet the lane's files: paths in its first prompt and in its Write and Edit calls, a folder covering what is under it, less `shared-files` |
| `user` | The question | The question (15 characters or more) is in this turn's report outside a table or in an AskUserQuestion input, and the user has not answered since the row was added or deferred (a typed message, a queued message, or an answer in a question dialog) |
| `busy` | A log file outside `~/.claude` and outside `projects/` of `CLAUDE_CONFIG_DIR` (a session transcript there changes all the time; the path is compared in one form, links resolved and case folded where the system ignores case) | The file changed within `busy-minutes` (10) |
| `declared` | A sentence of 15 characters or more | For `declared-minutes` (60) after the last add or defer. One name gets it 1 + `declared-renewals` (2) times per session, a drop included; after that only `user` keeps the row |
| `capacity` | None needed | The running background lanes reach `max-running` (10). At a stop they are the stop input's `background_tasks` entries of type `subagent` with status running (a background shell is no lane); `add`, `table` and `check` have no stop input and count the running lanes of the session folder |
| `run` | The id of a background run (the `id` of a `background_tasks` entry; empty or with whitespace is invalid) | Judged at a stop only. With a `background_tasks` list it holds while the list has an entry of type `shell` with that id and status `running`, with no end and no renewal count (a `subagent` or `teammate` entry with the id does not count); once the run ends the row blocks, so handle the result, then dispatch or drop the row. A stop input without the list does not judge it and shows a notice (a row whose `lane` blocker follows such a row gets one too), for `declared-minutes` (60) from the first add of the name with `run` in this session; a defer, or an add after a drop, does not start it again, and after that it is invalid. `add`, `defer`, `table` and `check` have no stop input and do not judge it: the table shows the row as unjudged, and `check` names it (`waiting row <name>: unjudged: …`, a row whose `lane` blocker follows it too), leaves it out of the rows that hold, counts it as unjudged and still exits 0 |
| `none` | | Never |

- The main session being busy is no blocker. A row whose blockers do not hold is dispatched, deferred with evidence that holds, or dropped.
- A lane is stale when its transcript has not changed for `stale-minutes` (30). At a stop, a running background lane that the stop input's `background_tasks` does not list is stale too.
- `add` and `check` cannot see the report being written, so for `user` they check the length and later answers only; the stop checks the report.

### Lane Check at the End of a Turn
`hook_context.py` runs the lane check after the context check on every main-session stop.

- It is on when the session started a subagent, has a lane meta file or a ledger line of its own, or ends with a table end line or a remaining-work table. Otherwise it reads nothing more and writes nothing.
- A remaining-work table is a table whose header (the table's first line, or a line right above a delimiter row) names the state column in one cell and the blocker column in another. A cell names a column when the whole cell, or one of its pieces split at `()`, `（）`, `[]` or `/`, is one of these names once spaces, `*`, `_`, backticks and a closing `:` are dropped and case is ignored: state `state`, `status` and one Korean name; blocker `blocker`, `blockers`, `blocked`, `blocked by`, `blocked on`, `blocking`, `waiting on`, `waiting for` and seven Korean names (the Korean names are listed in README.ko.md); and the `label-state` and `label-blocker` names. So `Waiting (blocker)` and `**Status:**` name their columns, while `exit status` and data rows name nothing. A pipe table without its outer pipes counts too, and so does a table quoted with `> `. Such a table without the ledger's end line right under it blocks, even in a session that never started a subagent; the reason adds that a table that is not a remaining-work table gets another column name or goes into a code block. Other tables are not judged.
- After a lane block, the stop judges the tables and end lines written after that block only (the block's feedback continues the turn). So each way out clears it on the next stop: another column name, a code block, a report without the table, or the pasted `lanes table` output. A turn with no lane block yet judges every message of the turn.
- A `user` blocker that is not in the report outside a table blocks with the question quoted: ask it again word for word, in the language it was recorded in. Table lines do not count, inside a code block too, so the question in the evidence cell of a pasted `lanes table` output is not the question asked.
- It blocks the end of the turn when a waiting row of this session has no holding blocker, or when the latest table end line lacks the ledger's current hash (the latest of the turn, or of what was written after the turn's last lane block). One stop names both table problems when both hold: a wrong end line and a hand-written remaining-work table. The reason names each problem and the ways out, a returned lane by its agent id (`done <agent id>`, `pending <agent id> --note "<why>"` for a return that is not the end, or `baseline` for every return so far). A pending lane that is not woken again within `stale-minutes` shows a notice, not a block: `done <agent id>` closes it, and `pending <agent id> --note "<why>"` again renews it while it will still be woken.
- A finished lane's return alone does not block. When the only problem is that background lanes returned after their last `lanes done` and no stop has shown those returns, and the evidence check has no reason to block, the stop passes with one line on the screen (`systemMessage`): ``[devenv] lane check: N finished lane(s) whose return was neither shown nor marked handled (no block): <name> (`lanes return <agent id>`), …; `lanes` is `<python> <engine>/scripts/lane_ledger.py` ``. You see that line; the main session does not get it. It holds no word of a return, writes no shown record, leaves the turn's block count as it was, and says nothing of a count it cannot read or write. Beside any other problem, or a block of the evidence check, such a return is part of the block, as the next point says.
- A return needs no `lanes done` when the return length hook recorded it. For every reply it takes, lean mode on or off, that hook writes a return record into the ledger: an id the engine makes, the lane, the head of the reply (its first 10 lines and 800 characters, control and format characters dropped, each line behind `| `) and the saved reply's path. The hook saves replies in every project, lean mode on or off, so the path is missing only when the reply was not saved: a session or agent id other than 1 to 128 letters, digits, `_` and `-`, a reply over 1 MiB (1,048,576 bytes in UTF-8), or a failed save (a `returns` or session place that is not a real folder, or a failed write). A stop that blocks for another reason carries the head of such a return under the lane's line (`returned lane <name> (<agent id>): N return(s) not shown yet; a return shown here does not block the next stop`, then `return <id> · full text: <path>` and the head), at most three returns a block, the oldest first; one line says how many come at the next block. Right before that block goes out the stop writes a shown record for each return it carries, and from the next stop on those returns count as handled. A stop that passes because of the three-block cap or a block count it cannot write writes no shown record, so a later block shows them again. A record whose head cannot be read never blocks: the stop shows `lane check: lane <name>: return <id> has no readable text, so it was not shown` once. A return with no record written after the lane's last prompt stays not handled after a block names it, so it needs `lanes done`; `done`, `pending` and `baseline` still handle any return. A head that is a text is shown once whatever it holds; only a record whose head is missing or not a text gets the notice that it has no readable text, and `check` and the table sort the returns as the stop does (a lane with only such records leaves the table). A block that shows a recorded return ends its ways out with `A return with a record needs no mark: a return a block has shown does not block the next stop.` The records do not move the ledger hash; the table's state cell names how many returns of a lane are not shown yet (`returned (N not shown)`), and a lane whose returns were shown leaves the table. A ledger holding only records does not turn the lane check on. Where the lane check is off, the commands read the hand marks only.
- The ways out are commands that run as written: `<python> <engine>/scripts/lane_ledger.py …`, the engine that judged the stop with the interpreter the hook runs with. Not the entry script: it runs the engine the install record names, which may be missing or another version. So an install where `/devenv:setup` has not placed the entry script still blocks by the same rules and still names a working command; to turn the check off there, use `## lane-ledger` `off: true` or `## project-off` in the user layer.
- Where the commands cannot run (a project that limits Bash to an allow list), a report can record a ledger change on a line of its own that starts with `lane-close: ` and goes on with the arguments of a command: `done <agent id>`, `pending <agent id> --note "<why>"`, `add <name> --blocker <kind> --evidence <text>`, `defer <name> ...` or `drop <name> --note "<why>"`. The agent id is the full one, never a name or a part of it, and a `done` or `pending` line is not applied to a lane that was woken again after this turn started (a block with the reason when it has returned since, a notice while it is running). A `done <agent id> --stopped --note "<why>"` line is applied to such a lane when the TaskStop came after that wake and it has not returned since. A start record of another kind that arrives after the wake (for example the end notice of another lane) moves the start this check compares with, so the lane is then judged by its state like any other, and that holds for a `pending` line written right after the wake too. The stop reads the main text of this turn, leaves out lines inside code blocks, quotes and backticks, runs each line through the checks the command uses (at most 20 lines per stop), and writes the same ledger event with `via` `stop-text`. Write the close lines in the last report of the turn: a task notice that arrives in the middle of a turn starts a new turn, and the lines written before it are not read. A line it refuses blocks the stop with the reason (`close line not applied (...)`), a line it applies shows as `lane check: recorded from the report: ...`, and a close line in the last message also turns the lane check on. When a report quotes the text of a returned lane, quote it with `> `, so none of its lines is read. The table end line is still compared with the ledger as it was before the stop wrote the line.
- The idle check blocks the end of a turn while a background run is going, no lane is running and the ledger holds no waiting row of this session. A run is an entry of the stop input's `background_tasks` with type `shell` and status `running`; teammate entries are not runs, and a stop input without that list is not judged. A running lane is a lane whose state is running (a teammate only while the list also holds one running teammate entry with its description and no other teammate lane has that description), a lane that went stale and whose record changed within `stale-minutes`, or a lane that started less than two minutes ago and has no meta yet (a lane adopted from another session's folder is not counted, and a teammate that went stale counts while its running entry shows). A record is a waiting row that is not invalid, or a lane marked pending that is not stale; rows bound to a lane and rows of another session are not records. The block names the runs and the ways out: dispatch a lane for work that does not need the result, or record what waits (`add`, `add <name> --blocker run --evidence <run id>` for a row that waits for the run, `pending`, or a `lane-close: ` line), and it counts in the three blocks per turn. `lane-idle` in `## project-off` turns only this check off for a repository, and the stop then shows `lane check: idle: off for this repository` while the condition holds.
- The cite notice: when the last message of a turn cites a line of a rules file as `path:line` outside code blocks and does not hold that whole line, the stop shows `lane check: cite:` with the citation (at most three). It never blocks and is not counted, it runs in a session with no lane signal, and `lane-check` in `## project-off` or `off` in `## lane-ledger` turns it off. It reads the same files and the same citation forms as the question check (see Closing an Order), so a citation by line number alone, a file that cannot be read and a path outside the closed list are not judged. It compares the line as written: a line shown without its list marker is noticed, and a line short enough to appear in the message by chance is not. A stop reads at most the first 100 citations of a message and says so when there are more. A question put through a choice dialog instead of the message text is not seen, and a line the reader cannot read is not noticed (a rules file under `~/.claude` that links to a place outside it, a file over 2 MiB or split by carriage returns alone, a line over 4000 characters or one that holds a character that ends a line). When the check itself fails, the stop shows `lane check: cite: not judged` with the error name and goes on. A path is read from the git top folder of the session, not from its working folder: a citation relative to a subfolder is judged against the file of that relative path under the git top folder when there is one and is not judged when there is none, a citation of a repository file in a session outside a git repository is not judged (only the user layer's closed list in the `~/` form, `~/.claude/rules/<name>.md` and `~/.claude/CLAUDE.md`, is read there), and a citation of a repository file by its absolute path is not judged. A repository path is not judged when `~/.claude` lies on its way: the folders the path passes, with every link followed, are compared with `~/.claude` by identity, not by name, so another case of the folder name, a link to it, a link that passes through it and leaves again and a git top folder written through a link are all caught, and a path that cannot be compared (a missing folder, a link loop) is not read. A home without a `~/.claude` folder has nothing to compare with, so no repository citation is judged there. A home folder that is a git repository is a git top folder like any other, so a file of another project under it is read as a repository file. With a git that does not know the `--path-format=absolute` option no git top folder is found, so no repository citation is read. A line counts as shown when it appears anywhere in the message, code blocks included. In a linked worktree the `rule-files` come from the same project layer file the lane settings read (the main worktree's).
- The table end line is `remaining N min · done by HH:MM · rows R · ledger <hash>` in local time. `N` comes from the rows' `--eta-min`: when no open row has one, the line reads `remaining ? min · done by ?`; when only some do, `N+` and `HH:MM+` (at least). The hash mixes the session id and the number of this session's ledger lines with the lines themselves, so even an empty ledger gives each session its own value.
- The stop judges the latest end line of the turn, or, after a lane block, the latest one written after that block. It blocks when the line has no hash or an old one, or when the table right above it has another number of rows than `rows R` (a row added by hand). For a pasted table it does not compare the rows' text. For the one end line of `lanes table --if-changed` (the one with `unchanged since HH:MM`) it checks the line's hash and `rows R` against the ledger and compares the rows of the earlier report's table with the current table, the number, started, eta and done by cells and the times and minutes in the verdict cells left out. The `HH:MM` of that line must be the time of the earlier report's record. A line counts as that end line when `unchanged since H:MM` and `ledger <hash>` (any letter case) stand on one line, whether or not it holds the footer text. A table right above that line must have `rows R` rows and rows that match the current table.
- An end line is a line in the end line form as written, a line that holds a `hand-footer` phrase of the settings, or a line right under a table that matches the form loosely (the same words in order, other separators, `mins`, `~30`, other case; a line over 300 characters is never a loose end line). A sentence in prose such as `remaining time 20 min, done by 15:10` is not an end line, so it neither turns the check on nor blocks. A line inside a code block is not judged; a fence closes only with a line of its own character (backtick or tilde), at least as long, as in Markdown.
- It blocks at most three times per turn. The fourth stop passes and shows the user `lane check blocked 3 times this turn; unresolved: <names>`, and the next turn blocks again. The turn starts at the transcript's last user message, task notification or other turn start, so the count holds whatever `stop_hook_active` says.
- The context block comes first: at the context block level the lane check stays out. A context notice and a lane block go out as one answer.
- It does not run in a subagent (an input with `agent_id`, or a transcript at `…/subagents/agent-<id>.jsonl`), on a user abort or on a context-limit end.
- A damaged ledger line, start markers that cannot be read, and, at a stop it would block, a block count that cannot be read are said in a notice; the check does not quietly treat them as empty. Paths are compared after links are resolved (and without case on macOS and Windows), and a quoted or backticked path with spaces is one path.
- An error inside it, or a block count it cannot write at a stop it would block, never passes silently: the stop goes ahead (an endless block would be worse), the context output stays, and you see `[devenv] lane check error …` or `[devenv] lane check could not record its block count …` on every such stop until it is fixed.
- The SubagentStart hook leaves one marker line per started subagent. A lane whose meta file does not appear within two minutes shows as `lane check could not judge: <reason>`, and a row that names it by its agent id is not blocked. An agent that a workflow started (its record is right under `subagents/workflows/<run id>/` of the session folder) gives no such line, and a row that names it by its agent id is not blocked either. A row naming a lane found nowhere is blocked even then, except while a lane started less than two minutes ago has no meta yet (it has no name until then): such a row is reported as unjudged instead.
- Off for one repository with `## project-off` in the user layer (see "project-off").

### lane-ledger Settings
Values go in a `## lane-ledger` section of `devenv.local.md`. The defaults:

```
## lane-ledger
declared-minutes: 60
declared-renewals: 2
busy-minutes: 10
stale-minutes: 30
footer: remaining {N} min · done by {HH:MM}
off: false
```

| Key | User layer | Project layer |
|---|---|---|
| `declared-minutes` | 10 to 240 | Lower only, not below 10 |
| `declared-renewals` | 0 to 5 | Lower only |
| `busy-minutes` | 2 to 60 | Lower only, not below 2 |
| `stale-minutes` | 10 to 120 | Lower only, not below 10 |
| `max-running` | 1 to 40, default 10: the number of running background lanes at which `capacity` holds | Raise only: a smaller value would let one running lane hold every waiting row |
| `shared-files: <glob>` | Adds a file every lane may touch (a log, a changelog) | Adds |
| `footer` | Replaces the end line; it must hold `{N}` and `{HH:MM}` once each, in at most 10 words | Adds a form the stop looks for |
| `hand-footer: <phrase>` | Adds a phrase that marks a hand-written end line (for example the words your own report rule uses) | Adds |
| `label-<column>` | Renames a table column | Renames a table column |
| `label-<value>` | Renames a cell value: `waiting`, `running`, `stale`, `returned`, `pending`, `ok`, `ok-until`, `no-blocker`, `not-done`, `unjudged`, and the end line's `rows` and `ledger` words (the stop reads both the engine word and the label) | The same |
| `off: true` | Turns the lane check off | Not applied |

- A project value that would loosen the check, `off` in a project file, and an unknown key warn and are not applied. The project file sits in the repository the model edits every day.
- `/devenv:doctor` shows the values in effect on the `lane-ledger` line and warns for `off: true`.
- Only you edit the user layer's section: a Write or Edit that changes it, and a Bash command that names the user layer file (`~/.claude/devenv.local.md`) with one of its keys, are refused, in subagents too. A project's own `.claude/devenv.local.md` stays writable.
- `## context-guard` `off: true` does not turn the lane check off.

### What the Lane Check Does Not Catch
- Work written nowhere: a dispatch nobody put into the ledger or into a table.
- Work after a handoff: a return notice can reopen the turn after `/handoff`, and work done then may be missing from the handoff file. The lane check does not catch it; the resume stops with `continue: no (unrecorded work after handoff)` and lists that work; with `--c` it lists the work and handles it before `Exact Next Step`.
- Returns during the context block: at the context block level the lane check stays out, so a session can hand off with a return not handled; the next session does not judge it.
- A false outside reason: `declared` holds for its minutes whatever the truth; only its renewals are capped, also when another blocker is paired with it.
- Evidence that holds but is not the real reason: `lane` accepts any running lane, an unrelated one too (only `--needs` ties the row to that lane's work); a log outside `~/.claude` can be touched to look busy; `--needs` can name any path in a lane's prompt. All of this shows in the evidence column of the table.
- A hand-written table that keeps the row count and pastes a current end line, with rows changed in place.
- An end line written in a form that neither the loose form nor a `hand-footer` phrase covers. Add the phrase you use.
- A report that quotes the end line outside a code block is read as a table and blocked. Put the quote in a code block, or paste the `lanes table` output.
- A line right under a table without outer pipes, with no blank line between, that holds a `|` is read as a row of that table, so a `user` question on that line is not found. Leave a blank line between the table and the question.
- A report table that has a state column (`status` or its Korean name) and a column with any built-in blocker name (`blocked`, `Blocked by`, `Blocking`, `waiting for` and the others) is read as a remaining-work table and blocked once. Rename one of the columns, or put the table in a code block; the next stop passes.
- A header with a column name outside the built-in list (`Depends on`, `current status`, and Korean names such as "note" or "reason" alone) is not read as a remaining-work table. Add the name you use as `label-state` or `label-blocker`.
- The first line of a table without a delimiter row is read as its header, so a data row that comes first and names both columns is judged as a header.
- For two minutes after a subagent starts, before its meta file exists, a row naming any lane found nowhere passes as unjudged, a made-up name included. The notice names the starting lanes.
- A new session does not take over the rows of an earlier one: they are not judged and not blocked, and its table shows only `other sessions: N open rows`. Add them again with `lanes add` to carry them.
- Waiting that no run shows: a turn that waits for the user or for a teammate at rest, with no running shell entry, is not judged by the idle check (a resting teammate after done belongs to the reclaim check); a stop input without `background_tasks`, a session without any lane signal, a repository with `lane-idle` off and the fourth stop of a turn pass too, and a declared reason that is not true passes it.
- An unfinished foreground lane counts as running for stale-minutes: an interrupted foreground lane (no finished key, no end of turn) lets the idle check pass until its record has been still for that long.
- A shown return the session never saw: when the harness loses a block after the stop wrote its shown records, those returns count as handled unseen. The engine cannot see that loss; the saved reply stays, and its path is in the return record.
- The ledger grows by each return's head (at most about 2.4 KB a return) and is never pruned, and every stop and command reads the whole ledger.
- A lane that works in another repository writes its return record into that repository's ledger, which this session's stop does not read, so its return needs `lanes done` as before.
- An empty reply is shown once, in a block, with an empty quote, and so is a reply whose first 10 lines are blank: the head shows nothing of it, and the saved reply's path in the block is the way to read it.
- A stop with nothing but unshown returns passes, and its notice line goes to the screen, not to the main session. A return whose harness notice never came therefore reaches the main session only with the row of the next remaining-work table it prints, or with the next block for another reason. The hash of a table end line does not count return records, so it never calls a table old because a lane returned.
- Where the lane check is off, that notice line does not come either.
- That line grows with the number of lanes not marked (no cap), and it comes at every stop until `lanes done`, `pending`, `baseline` or a block for another reason takes the return.
- The words `the other N return(s) are shown at the next stop` in a block do not hold when only returns are left at the next stop: that stop passes and shows no head.
- Returns not marked pile up, and the next block for another reason carries the heads of the three oldest, so the head of a return the main session has already handled can come again.
- When the Stop hook is registered so that two processes judge the same turn's end, the later one can count the shown records the earlier one wrote.
- A session that can mark lanes by hand and swaps a return file, a ledger line or a lane name on purpose, and a ledger edited by hand outside the session, are outside what the check guards.

### Moving From Your Own Lane Tool
A project with its own lane tool and its own Stop hook moves like this:

1. Install the version, then run `/devenv:doctor`: `lane-ledger`, `replay-context` and `replay-read` must pass.
2. Put the project's shared files and any stricter values into the project layer's `## lane-ledger`. Map the project's own blocker names to the eight kinds in the project's documents.
3. Switch at a session boundary. Keep the old table; in the new session, add every open waiting row with `lanes add` and its evidence, and run `lanes baseline` once if the older returns were handled.
4. Remove the project's own Stop hook line for the same check in the same step, so one stop is not blocked twice.
5. To go back, put that hook line back and `lanes drop` the rows, or set `off: true` in the user layer.

## project-off
`## project-off` in `~/.claude/devenv.local.md` turns three devices off for one repository. It is meant for a repository that still runs its own gate or lane check and has not moved to the engine's yet.

```
## project-off
/home/me/work/repo-a: agent-gate, lane-check
/home/me/work/repo-b: lane-check
```

| Device | What is off in that repository |
|---|---|
| `agent-gate` | The Agent call gate (`hook_agent.py`): every Agent call passes |
| `lane-check` | The Stop hook's lane check: rows, returns and the table end line are not judged. The `lanes` commands and the SubagentStart markers keep working |
| `lane-idle` | The idle check inside the lane check: a background run with no lane and no waiting row is not blocked. Rows, returns, the table end line and close lines are still judged |

- One line per repository: the main worktree's absolute path, `:`, and one or more devices. Its linked worktrees and subfolders count as the same repository.
- Paths are compared as the project key is: `/` separators, no trailing slash, Windows forms without case. A link in the path is resolved first (`/tmp` and `/private/tmp` on macOS name the same folder), and `/devenv:doctor` warns about a line that matches no repository's main worktree.
- A path that is not absolute (relative, `~`, `..`), a line without a device, and a line naming another device warn and are dropped whole.
- Nothing else can be turned off here. The evidence guard (transcripts, the exemption file, the round ledger, the baseline state, the lane ledger folder) and the guarded sections of the user layer stay on.
- User layer only: a project file sits in the repository the model edits every day, so a list there could switch the gate off. A project file's `## project-off` gets the outside-override-points warning and is not applied.
- Only you edit it. A Write or Edit that changes it, and a Bash command that names the user layer file (`~/.claude/devenv.local.md`) with `project-off`, `agent-gate`, `lane-check` or `lane-idle`, are refused, in subagents too.
- It never switches off silently. The session start shows `[devenv] project-off: <devices> off for this repository` to you and to the session, every stop in that repository shows `[devenv] project-off: lane-check off for this repository …` while the lane check is off, the first Agent call the gate skips in a session shows a notice (see "Agent Gate"), and `/devenv:doctor` lists the repositories on the `project-off` line, with WARN when the current repository is listed.
- Write a new device name such as lane-idle only after the installed version knows it, and not on the same line as another device before that: a version that does not know the name drops the whole line, the other devices on it included.
- To move a repository onto the engine's gate and lane check, remove its line and, in the same step, the repository's own hook.

## Turning Lean Mode Off
Lean mode is on by default. The user turns it off for a project by typing `/devenv:lean-off`, which records `on: false` for the project in the state file. The model cannot invoke that skill, and the Read hook refuses a Write or Edit of the state file, a shell command that changes it, and the state tool's `lean off` command, lean mode on or off, in subagents too. `/devenv:lean off` answers with one line and changes nothing. `/devenv:lean` removes the recorded off, so the project is on by default again.

When a folder above this project still has lean mode on, the off skill keeps it on there and records this project as off.

The off skill replaces this project's own entry with `on: false` and removes the this-session-only entries set in this project. A project inside it with its own entry, such as a nested repository, keeps its own state.

In a project that is off, `/devenv:lean session` turns lean mode on for this session only. Where lean mode is already on, it writes nothing and says so; there is no off for one session.

An older install of the plugin reads an `on: false` entry without a format error, but its off removes the entry, so that project is on again in this version. A project turned off with an older version has no entry (the older off removed it), so it is on in this version: type `/devenv:lean-off` once more there.

## Rule Layers
The engine defaults are the same for every user. What a user or a project wants to do differently goes into the two rules files. The layers apply in this order:

1. Engine defaults (`scripts/rules_layer.py` and the skill documents)
2. User layer
3. Project layer

A later layer wins over an earlier layer. What a later layer does not write follows the earlier layer. The files are read when a command runs, so they add nothing to the start load.

| Layer | File | Scope |
|---|---|---|
| Engine defaults | `scripts/rules_layer.py`, the skill documents | All users and projects |
| User layer | `~/.claude/devenv.local.md` (else the older `~/.claude/handoff-rules.local.md`) | All projects of this user. No section limit |
| Project layer | `<toplevel>/.claude/devenv.local.md` (else the older `.claude/handoff-rules.local.md`) | That project. Uses only the listed override points |

The project layer's `## paths`, `## grade-gates` and `## live-gate` may also stand in the tracked project file `.claude/devenv.md`, which git tracks, so that every clone gets the repository's records place, gate paths and live paths without a local file. It is read from the main worktree, also from a linked worktree (a branch that changes it does not change its own records place, grade proposal or live row), and not outside git. Each of the three sections is read from it only when the local project file `.claude/devenv.local.md` holds no such section: the local file wins a section whole, and in `## paths` the user layer still stays below the project layer key by key. No other section of the tracked file is read. A wrong line there is reported as in the local file, naming the tracked file. When both files hold a section, an empty local one too, one line names both files and says the tracked file's section is not read: an `order: note:` line of `dispatch order` for `## grade-gates` and `## live-gate`, a `WARNING:` line of `paths` for `## paths`.

`handoff_state.py` reports the paths of the two rules files on two lines, `user rules file:` and `rules file:`. When both names exist in one layer, `WARNING: both .claude/devenv.local.md and .claude/handoff-rules.local.md exist; using devenv.local.md` is printed. A file with the older name keeps the four handoff points only. When both files exist, only `devenv.local.md` is read, so move what the older file holds into it and remove the older file.

```mermaid
flowchart TD
    subgraph W["/devenv:handoff (core steps)"]
        W0["Step 0 read state and rules"] --> W1["Step 1 collect session info"]
        W1 --> W2["Step 2 fill Session State"]
        W2 --> W3["Step 3 folder location"]
        W3 --> W4["Step 4 file name"]
        W4 --> W5["Step 5 write file"]
        W5 --> W6["Step 6 check and report"]
    end
    subgraph R["/devenv:resume-handoff (core steps)"]
        R0["Step 0 read state and rules"] --> R1["Step 1 find file"]
        R1 --> R2["Step 2 read file"]
        R2 --> R3["Step 3 check live work"]
        R3 --> R4["Step 4 brief"]
        R4 --> R5["Step 5 continue or wait"]
    end
    U["User layer (no section limit)"] -.-> W0
    U -.-> R0
    P1["state-files"] -.-> W1
    P1 -.-> R3
    P2["forbidden-writes"] -.-> W3
    P3["values"] -.-> W4
    P3 -.-> W5
    P4["runner-completion"] -.-> R3
    P5["lean-limits"] -.-> HK["hooks"]
```

### What Each Rules File Holds
- The user layer holds one person's own working rules. Example: how work is split and handed off, and which tools are used.
- The project layer holds facts that are true only for that project. Example: the marker that tells that the project's runner has finished, and design files to read separately.

### Which Points the Project Layer Overrides
The project layer overrides only the points below, each with a `## <identifier>` section heading. A `:` and a description may follow the identifier. Example: `## runner-completion: how to judge runner completion`.

| Identifier | What it overrides | Where it applies | If left alone |
|---|---|---|---|
| `runner-completion` | How to judge that a running runner has finished | `/devenv:resume-handoff` Step 3 | a runner item is returned when what its done-when names shows completion |
| `state-files` | Extra state files and design file paths to read | `/devenv:handoff` Step 1 · `/devenv:resume-handoff` Step 3 | no extra state or design file is read |
| `forbidden-writes` | Paths that must not be written | `/devenv:handoff` Step 3 | no project path is closed to the handoff; the skill's own limits stay |
| `values` | Item-level names · session file size limit · short-id format | `/devenv:handoff` Step 4 · Step 5 | the skill's item names, a 24 KiB session file cap and its short-id rules |
| `plan-lane` | Which planner runs PLAN: the planner role or an adapter from `adapters` | `/devenv:cycle` | the planner role, one run |
| `approval-points` | Where the user approves | `/devenv:cycle` | plan approval only |
| `critic-lanes` | The number of critic lanes, their model and effort | `/devenv:cycle` | 1 lane, opus, high |
| `external-critic` | A critic outside this tool and the command that must pass before calling it. See [Cross Critic](#cross-critic) | `/devenv:cycle` | off |
| `judge-conditions` | When a second, independent verify lane runs | `/devenv:cycle` | never |
| `review-rounds` | Rounds per review target, the blocking severity, the handling of M and L; the engine reads `rounds: <n>` (the user layer sets it, the project layer only lowers it) and, in the user layer, `<absolute path>: rounds <n>` for one repository. See [Review Rounds](#review-rounds) | `/devenv:cycle` · the Agent gate | 1 round (plus one confirmation round after H at the cap), H blocks, M and L asked once at the end |
| `grading` | Risk grades, the VERIFY lanes per grade, when EXECUTE moves to a stronger model | `/devenv:cycle` | one grade, one verifier lane, no move |
| `ledger` | A work ledger and its commands | `/devenv:cycle` | none |
| `dispatch-check` | `command: <command line>` lines that check an order before it is dispatched; every layer's commands run. See [Order Check](#order-check) | `/devenv:cycle` · the Agent gate | none |
| `priority-queue` | The values of the priority column in the remaining-work table | `/devenv:cycle` | none |
| `lane-ledger` | `key: value` lines the lane ledger reads; the project layer only makes them stricter. See [lane-ledger Settings](#lane-ledger-settings) | The `lanes` commands · the lane check · `/devenv:doctor` line `lane-ledger` | 60, 2, 10, 30, 10, none |
| `limits` | Concurrent agents, and iterations without improvement before stopping | `/devenv:cycle` | 10, 2 |
| `naming` | The agent naming rule, and the line `description: required` (project layer only), which holds a call without a name to that rule through its description | `/devenv:cycle` · the Agent gate where the delegation group is installed | names checked by the Agent gate there, not elsewhere; a call without a name passes whatever its description |
| `adapters` | Optional tools the project plugs into the cycle | `/devenv:cycle` | none |
| `lean-limits` | `key: number` lines: `read_bytes`, `read_lines`, `bash_bytes`, `bash_lines`, `bash_head_lines`, `return_lines`, `return_chars`, `peer_return_lines` (5), `peer_return_chars` (300), `lane_file_lines` (30), `lane_file_chars` (2500), `lane_range_lines` (100), `lane_range_chars` (6000), `task_rows` (12) | The hooks | the engine limits: read_bytes 32768, read_lines 400, bash_bytes 16384, bash_lines 200, bash_head_lines 40, return_lines 30, return_chars 2500 |
| `paths` | `key: relative path` lines for the project's improvement folders. See [Project Paths](#project-paths) | Tools that read `rules_layer.py paths` · `/devenv:doctor` line `work-paths` | improve_root .improve, artifacts_root scratch, records_root .claude/reports |
| `worker-rules` | Rules handed to every subagent that loads no `CLAUDE.md`; `project: off` in the user layer's section drops the project layer's. See [Subagents and Instructions](#subagents-and-instructions) | The SubagentStart hook · `/devenv:doctor` line `worker-rules` | a worker that loads no CLAUDE.md gets no extra rules |
| `priority` | `N. <id>: <description>` lines: the priority classes of the work order, highest first; the project layer's section wins whole. See [Work Order](#work-order) | `devenv_engine.py priority` · the SessionStart hook · `/devenv:doctor` line `priority` | no priority classes; the priority command prints none |
| `premise` | `rule-files:` (more rules files, paths or globs) lines for the premise check; the project layer can only add | The order check and the closing check | the premise check reads only the engine's rules files |
| `second-judgment` | One `lane:` line: which of the second-judgment agent definitions the routing rule lists runs the second judgment of a unit after implementation, or `cross-critic`, the outside review tool. Read from the project layer only (the user layer's section is not read and warns); a value that is not one of them, a second line or an unreadable file stops the second judgment instead of falling back to the default. It is not the cycle points `judge-conditions` or `grading`, which set the verify lanes of `/devenv:cycle` | `devenv_engine.py second-judgment` · the routing rule | the engine's default second-judgment lane runs the second judgment |
| `grade-gates` | `gate: <glob>` lines: the gate paths of the repository, for which the order check proposes grade ④. Read from the project layer only (the user layer's section is not read and gives a note); a wrong line fails an implementation order. See [Order Check](#order-check) | `dispatch order` · `dispatch close --order-amended` | no gate path, so no write list is proposed grade 4 for one |
| `live-gate` | `live: <glob>` lines: the paths an implementation order writes only with a `live` closure row, so the order closes only with a green live result recorded. Read from the project layer only (the user layer's section is not read and gives a note); a wrong line fails an implementation order. See [Live Results](#live-results) | `dispatch order` · `dispatch plan` · `dispatch close --order-amended` | no path asks for a live row, so an order closes without a recorded live result |
| `lanes` | `<role>[@<grade>]: <type name>` lines: the agent type of a role of a grade's procedure, over the engine's default table. Only the keys written are replaced. Read from the project layer only (the user layer's section is not read and warns); a wrong line or a type that does not pin both model and effort stops `lanes-for` instead of falling back to the default. The cycle points `plan-lane`, `critic-lanes` and `grading` still set the lanes of `/devenv:cycle`. See [Role Lanes](#role-lanes) | `devenv_engine.py lanes-for` · the role line of `dispatch plan` | every role takes the engine's default lane table |

The last column is the phrase the engine holds for each point (`scripts/rules_layer.py`): `points` prints it, the sample `init-project` writes lists it, and the cycle points' phrases are the default column of `skills/cycle/SKILL.md`.

#### Every Point of a Project in One Table
`<python> ~/.claude/scripts/devenv_engine.py points <toplevel> [--home <dir>]` prints, for the project holding the folder, a header line, a line that says what `set` means, and then one line per override point, `<point> · <value> · project: <mark> · user: <mark> · <if left alone>`, in the order of the table above. Then come the user layer's own rows, `<name> · <value> · project: <mark> · user-only · <if left alone>`: `context-guard`, `lean-full-keywords`, `doctor-settings`, `project-off`, `cross-critic`, `cross-verify`, `lane-ledger (off)` and `worker-rules (project: off)`. It only shows; it never writes a value. `/devenv:doctor init-project` prints the same table after it creates the file, on every path that exits 0; when the table cannot be made or the output's encoding cannot take its characters, the lines before it and the exit code stay as they are and one stderr line says so.
- A mark says only whether that layer holds a section for the point and whether the point reads that layer: `none`, `set`, or `set (not read here)` (a project-only point, `second-judgment`, `grade-gates`, `live-gate` or `lanes`, written in the user layer; a user-only section in the project file; a file with the older name that the point's reader skips; the project's `worker-rules` after a `project: off` line in the user layer's; the user's `priority` when the project's section answers first). A layer whose file cannot be read shows `unreadable` on that side only, and its line counts in `points: <n> invalid`. `set` does not mean the section's lines were applied: a project value that loosens `lane-ledger` or raises `rounds:` is `set`, and the value still shows what the reader left. The `review-rounds` value is this repository's cap, its own `<absolute path>: rounds <n>` line of the user layer included; another repository's path is never shown. The table does not say which layer a value came from.
- For `paths`, `grade-gates` and `live-gate`, the `project:` cell adds `, tracked: set` when the tracked project file `.claude/devenv.md` holds the section and the point reads it, or `, tracked: set (not read here)` when the local project file holds the section too; a line count then counts the lines read from the tracked file. A section of the tracked file outside those three gives one line after the `set` line: `tracked file .claude/devenv.md: <n> section(s) not read from this file; only paths, grade-gates and live-gate are read there`.
- The value is the answer of the point's reader, the one its reference consumer uses (`second-judgment` runs the command's own judgment). A reader that names a layer with its answer (`second-judgment`, `lanes`, `priority`) shows that layer beside it. When the point's command stops, the line shows `invalid: <reason>`; run that command for the file and the line. A reader that fails shows `invalid: reader failed` on its own line only. The other lines go on, the last line is always `points: <n> invalid` (0 too, so a cut output shows), and the exit is 0. A point only the skill text reads shows `set (<n> lines)` or `(not set)`.
- Each point reads the project file its reference consumer reads: `grade-gates`, `live-gate` and `premise` the main worktree's, as the order check does, and the others the worktree's file, else the main worktree's. In a linked worktree where both hold one, a head line names the file the worktree's readers picked (the main worktree's when this worktree's has the older name), and when that is this worktree's, a line read from the main worktree's ends with `(read from the main worktree)`.
- Numbers and true or false are shown as they are, and `project-off` only with the devices off for this repository. A point that can hold a path, a command or free text shows only `set (<n> lines)`, the lines of the sections it reads as its reader takes them (`worker-rules` keeps fenced lines and leaves out the user layer's `project: off`), so the table holds no home path and no other project's path. `second-judgment` and `lanes` show the lane type names their commands print.
- `points` is a main-session command: it is not on the read hook's list of engine commands a subagent may run.

- The four handoff points and the 14 cycle points are applied by the model that reads the skill documents; no code checks what they hold. The exceptions are read by the engine: `lane-ledger`, the `rounds:` line of `review-rounds` (the project layer only lowers it) and the user layer's line for one repository (see "Review Rounds"), and the `command:` lines of `dispatch-check` (every layer's run; see "Order Check"). The `values` size cap does not reach the checker: `check_handoff.py` warns above a fixed 24 KiB.
- A `lean-limits` value can raise a limit to at most 4 times its default. Example: 1600 for `read_lines`, 120 for `return_lines`, 10000 for `return_chars`, 20 for `peer_return_lines`, 48 for `task_rows`. A `lane_*` value under 10 lines or 1,000 characters counts as that much.
- A larger value is cut to that cap. `/devenv:doctor` reports a cut or invalid value of the seven limits in the table's last column as WARN on the `rules-limits` line; that line does not look at the `peer_*`, `lane_*` and `task_rows` values. A cut or invalid `task_rows` value is reported nowhere, by the hook either.
- Why the cap exists: the model can write the rules files while lean mode is on. Without a bound, one large value would turn the limits off.

The second judgment lane, in one place (the routing rule names the agent types; this is how a project picks one):
- Where: the project layer file `<repository>/.claude/devenv.local.md`, one section with one line, written by the user:
  ```
  ## second-judgment
  lane: judge-med
  ```
- Values: `judge-xhigh`, the engine default, runs on opus at extra-high effort. `judge-med` runs at medium effort and `judge-unit-max` at the same extra-high effort as the default; both run on another model than the default, the one their bundle definitions pin (`agents/judge-med.md`, `agents/judge-unit-max.md`), so `judge-unit-max` differs from the default only in that model. `cross-critic` is the outside review tool (Codex): no Agent call runs it, the cross-verify runner does (below).
- No section, or no project file: the engine default runs. The same section in the user layer `~/.claude/devenv.local.md` is not read; it only warns.
- A value not in that list, a second `lane:` line, another key, a heading that only looks like the section, or an unreadable file stops the second judgment (exit 3); it never falls back to the default.
- The Agent gate refuses a second judgment of any type but the lane (see "Agent Gate"), and the session never edits the section. When the lane's model cannot run, the main session says so, shows how to change the setting and stops; the user sets `lane: judge-xhigh` or removes the section, and the engine default runs.

The second judgment on the outside review tool (`lane: cross-critic`):
- The Agent gate refuses every second-judgment call of such a project, whatever its type, with fixed sentences that name the runner, its area, `review record` and the two checks below, and reserves no round.
- The main session runs stage 1 of the cross-verify runner `cross_verify_run.py` once per round, with `--area <verdict folder>/.xv` (make the `.xv` folder first when it is missing: the runner does not take a missing `--area` folder) and `--name <name>-judge` (round N: `<name>-judge-r<N>`), with `--model` and `--effort` taken from the line `cross_critic.py get` printed, then runs `review record <dir> <name>-judge-verdict.md` (round N: `<name>-judge-verdict.r<N>.md`). The runner's files stay in that dot folder, which the closing check passes over as tool state, so they never stand in the order's area folder.
- Before `call`, search every file in the call's work folder for the home folder path, the git user name, the git user email and secret-shaped values, and send nothing if one is found. Before `record`, read the events file of the completed attempt and record nothing if it read a file outside the work folder. These are the same two checks /devenv:cross-verify makes around a call.
- `review record` takes the verdict only when the runner's ledger `<stem>-xv-ledger.jsonl` in `.xv` holds exactly one completed stage 1 attempt-end line and the verdict file's sha256 is its `answer_sha256`: the ledger is the one trust anchor. A name has one completed answer: a ledger with two is refused and shown to the user, so an answer with H cannot be rolled again. The verdict file's round (no `.r`: 1) must be the key's recorded rounds plus one, so no round is skipped, and the round passes the same cap, exemption and structure-review judgment the Agent gate makes before a judge lane's round. The same bytes recorded again stay `already recorded`. When the verdict file is not there yet, `review record` copies the runner's output `<stem>-xv-codex-1.md` into it first, and only when those bytes pass the same check (an output edited by hand is refused). The check runs for every round, whether the Agent gate is on or off; anything else is refused and nothing is written. The verdict's first line is `pass` or `needs changes`, and its second line `H n · M n · L n` gives the counts.
- The runner takes only names of lowercase letters, digits and hyphens, so a project on `cross-critic` names its units that way; `review record` refuses another name with the form.
- The evidence guard refuses every session's Write, Edit or Bash write of a `*-xv-ledger.jsonl` file (see "Evidence Guard"); only the runner writes it. The stage outputs are not guarded, so the skill's rename of an output it did not accept works as before.
- When the runner gives no answer, the engine does not fall back to another lane: the main session does not run the second judgment and tells the user, and the user changes the `lane:` line or removes the section to go back to the engine default.

`project-off` (see "project-off") is read from the user layer only, like `doctor-settings`.

`doctor-settings` lists names of settings keys the doctor looks for (`/devenv:doctor` line `settings-names`). It is read from the user layer only; a project file that holds it gets the warning below. Write it in this format:

- One settings key name per list line, its parts joined by dots, with no file name in front. Example: `- enabledPlugins.devenv@devenv`.
- The doctor looks each name up in `settings.json` and `settings.local.json` together. It also finds a key that holds a dot itself. Example: `extraKnownMarketplaces.my.market`.
- A list line in another format is skipped, and the `settings-names` line warns with the number of such lines.

If there is a `## ` section outside the list, `WARNING: rules file section outside override points: <heading>` is printed. That section is not applied. The warning does not change the exit code.

#### Role Lanes
Which agent type takes each role of a grade's procedure is read from one place, by `dispatch plan` and by the main session:
- The engine's default table is a file of the baseline bundle, `scripts/devenv_lanes.txt`, placed under `~/.claude` with the tier agent definitions (the `delegation` group). The engine reads the placed file, or the bundle's own copy when none is placed. Its values are the ones the routing rule names; type names appear only in the bundle.
- A key is a role, `implement`, `review`, `goal-review` or `plan`, with an optional grade 1 to 4, such as `implement@4`. For a grade, the key with that grade beats the plain key. A project key without a grade does not replace the table's key with a grade; to change that grade, write `<role>@<grade>`. The second judgment is not a key (`## second-judgment` sets it), nor is the main session's own design step.
- A project replaces keys in its project layer file `<repository>/.claude/devenv.local.md`; only the keys written change:
  ```
  ## lanes
  implement@4: <type name>
  review: <type name>
  ```
  A type is taken when its definition pins both model and effort, the rule the Agent gate uses, with `inherit` pinning nothing for the model or the effort. A line with one `#` is a comment, unless its text after the `#` is the word `lanes` alone (any case, one `:` allowed). A line with two or more `#` whose title starts with `lane` is read as the heading: anything but `## lanes` (a title after `: ` allowed) stops, except the heading of another override point such as `## lane-ledger`. There is no closed list, so a project's own type works, and a project may choose a lower tier than the engine default. The same section in the user layer is not read; it only warns.
- `<python> ~/.claude/scripts/devenv_engine.py lanes-for <toplevel> [--grade <n>]` prints one line per role, `<key>: <type> · <model> · <effort> · <default|project>`, where the key is the one that decided the value. It exits 3 with one stderr line `lanes-for: <reason>` that names the file and the line, and never falls back to the default, on: an unknown role key or grade, a type with no definition (in the table too: the delegation group not chosen, or a placed table older than the engine that lacks a role), a type that does not pin both model and effort or pins a value with a space or `·`, a key given twice, any other line that is not blank or a `#` comment, the second-judgment key, a line that only looks like the heading `## lanes` (above), a code fence the section opens and never closes, the section in the older file name, an unreadable file, and a placed table whose place cannot be checked. A grade outside 1 to 4, or a path whose `~` cannot be expanded, is a usage error (exit 2).
- Whether a placed table is older than the engine is judged only by whether it holds the plain keys of the four roles.
- The Agent gate does not compare a call's type with the role line of its order yet.

### Keeping the Project File Out of Git
The project rules file records how one person runs work in that repository, not facts about the code. Keep it out of git: put `.claude/devenv.local.md` in `.gitignore`. The repository's own facts every clone needs, its records place and gate paths, may go in the tracked project file `.claude/devenv.md` instead (see "Rule Layers"). `/devenv:doctor init-project` creates the file with every point as a sample heading and prints the `.gitignore` line when git does not ignore the file yet, then the `points` table (see "Every Point of a Project in One Table"). The doctor line `rules-ignored` warns while the file is not ignored.

### What Must Not Be Written
- **Restating the engine rules.** Do not write again what the skill documents already set. When the engine changes, the two places drift apart.
- **History and dates.** Leave when and why something changed in the commit message.
- **Sensitive values.** Do not write the value of a token, password, or environment variable. Write only the name.
- **Sections outside the list (project layer).** A section that is not one of the listed identifiers is not applied.

### Project Paths
A `## paths` section names where a project keeps the files of its improvement work. Tools read the paths from this section instead of writing them into their code. Both layers may hold it, and the project layer wins. The project layer's section may stand in the tracked project file `.claude/devenv.md` instead (see "Rule Layers").

| Key | Engine default | What it names |
|---|---|---|
| `improve_root` | `.improve` | The folder for improvement rules, gate tools and plans. Keep it out of git |
| `artifacts_root` | `scratch` | Files that can be made again: logs and evidence |
| `records_root` | `.claude/reports` | Reports and registries, one folder per area. Git tracks the default; a layer may point it at an ignored folder such as `.improve` |

- A project adds its own keys in its layer, for files only it decides on. For example, `ledger: .improve/state/ledger.tsv` and `backlog: docs/backlog.tsv`. These names are an example only: the engine does not know them and gives them no default.
- A key name is lower-case letters, digits and `_`, starting with a letter, at most 40 characters. Another name is skipped with a warning. A key the engine does not know is not warned about.
- Each value is a path relative to the project toplevel, written in full: a value never refers to another key. A value that is empty, starts with `/` or `~`, or has a `..` part keeps the value from the layer below, with a warning.
- `improve_root` and `artifacts_root` may not be `.git` or `.claude` or a folder inside them: git's own folder and the Claude Code folder hold no work files. The default mode warns; `--strict` stops with exit 3. A project's own keys are not judged this way.
- `records_root` may sit inside `.claude` (its default does). It may not be `.git` or inside it, `.claude` itself, or a folder Claude Code reads or manages directly under `.claude` (`agents`, `commands`, `skills`, `rules`, `hooks`, `output-styles`, `agent-memory`, `agent-memory-local`, `worktrees`, `workflows`, `routines`, `plugins`, `checkpoints`, `mailbox`) or inside one. It may not overlap `artifacts_root` or be `<improve_root>/state` or inside it. Names are compared without regard to letter case.
- A `records_root` problem stops `--strict` only for a call with `--key records_root` or no `--key`. A call with `--key improve_root` is not stopped, so the Agent gate keeps working.
- A `records_root` written in the user layer moves the records of every project that reads that layer.
- Writing the engine default values in the project layer resolves to the same paths as writing nothing.
- A file with the older name `handoff-rules.local.md` does not apply `## paths`.

Resolve the paths with the plugin script `scripts/rules_layer.py`, run by the interpreter you named at install time:

```
rules_layer.py paths <dir> [--key <key> | --json] [--relative] [--strict] [--require <key>,<key>...] [--main-worktree] [--home <dir>]
```

| Argument | What it does |
|---|---|
| (none) | Prints `toplevel: <path>` (with ` (not a git repository)` outside git), then `<key>: <absolute path> (<layer>)` for the three engine keys and every key a layer wrote |
| `--key <key>` | Prints that key's absolute path only |
| `--relative` | Prints the root-relative values instead of absolute paths, in either form above |
| `--json` | Prints everything in one call: `toplevel`, `git`, `main_worktree`, `linked_worktree`, `keys` (each `value`, `path`, `layer`) and `warnings`. Not with `--key` or `--relative` |
| `--strict` | Turns every problem in the asked range into a stop (exit 3): a bad value, a bad or repeated key name, a line that is not `key: value`, an unreadable layer file, `## paths` in the older file name, `improve_root` and `artifacts_root` overlapping, and either of them being `.git` or `.claude` or inside one. A `records_root` that is not allowed (see above) is a problem too. With `--key`, only that key is judged, but the file-level problems and the overlap of `improve_root` and `artifacts_root` always counts. Outside git is allowed and shown |
| `--require <keys>` | Each listed key must be set by the user layer or the project layer; an engine default or no value stops with exit 3 |
| `--main-worktree` | Uses the main worktree for both the base folder and the project rules file, also from a linked worktree. With `--strict` outside git, exit 3 |
| `--home <dir>` | Replaces the home folder of the user layer, for a caller that cannot change `HOME`. Tests change `HOME`. No environment variable changes the layers |

| Exit | Meaning |
|---|---|
| 0 | Done |
| 1 | The `--key` key is not set by any layer |
| 2 | Usage error (an unknown argument, a bad key name, a missing folder) |
| 3 | Configuration error under `--strict`, `--require` or `--strict --main-worktree` outside git: one stderr line naming the layer, file and key, nothing on stdout |

- In the default mode, problems are warnings on stderr and a bad value keeps the value from the layer below. The text form is kept as it was, so existing callers keep working; `--relative` and `--json` give the root-relative values.
- `--json` example:

```json
{
 "toplevel": "/work/project-x/repo",
 "git": true,
 "main_worktree": "/work/project-x/repo",
 "linked_worktree": false,
 "keys": {
  "improve_root": {
   "value": ".improve",
   "path": "/work/project-x/repo/.improve",
   "layer": "project"
  },
  "artifacts_root": {
   "value": "scratch",
   "path": "/work/project-x/repo/scratch",
   "layer": "engine"
  },
  "records_root": {
   "value": ".claude/reports",
   "path": "/work/project-x/repo/.claude/reports",
   "layer": "engine"
  },
  "ledger": {
   "value": ".improve/state/ledger.tsv",
   "path": "/work/project-x/repo/.improve/state/ledger.tsv",
   "layer": "project"
  }
 },
 "warnings": []
}
```
- The toplevel is the git toplevel of `<dir>`, else `<dir>` itself. A linked worktree uses its own toplevel and finds the project file as the other commands do.

Two doctor lines check the result:

- `work-paths` warns about a bad key name or value, about an `improve_root` folder that exists while git does not ignore it, and about a default `records_root` folder that exists while git ignores it. A `records_root` a layer wrote is not judged.
- `project-hook-scripts` warns when a script path in a hook command of the project's `.claude/settings.json` or `.claude/settings.local.json` does not exist. A hook whose folder moved stops without a message, and this line shows it.

### Records
Each area keeps its reports and two record files in `<records_root>/<area>/`: the report registry `_registry.md` and the tech debt file `_tech-debt.md`. The engine script `scripts/records.py` writes both files, so the rules for times and numbers live in one place. Call it through the entry command `records`:

```
<python> ~/.claude/scripts/devenv_engine.py records <command> <dir> <area> [arguments...]
```

| Command | What it does |
|---|---|
| `init <dir> <area> [--append-gitattributes]` | Makes the area folder and the empty pair, never over an existing file. Shows the `merge=union` lines below; the flag appends the missing ones |
| `add <dir> <area> <report> <status> <summary>` | Appends one registry row with the local time. `<status>` is `Active`, `Completed` or `Superseded`. A `Completed` row of an order sealed in the area is refused (exit 6) until `dispatch close` wrote its closed marker, again while a later close of the order has not passed, and for good when the order was abandoned (its row is `Superseded`) |
| `debt <dir> <area> <text> --impact <text> --source <text>` | Adds an open tech debt line with the next number, above `## Resolved` |
| `resolve <dir> <area> <TD-NNN> <note>` | Adds a closed line for an open number at the end of the Resolved section |
| `check <dir> <area> [--row <report>]` | Writes nothing. Exit 0 when the area folder and both files are there, 5 when not; with `--row`, 6 when no row names that report |

- A registry row is `| <report> | <status> <YYYY-MM-DD HH:MM> | <summary> |`. A report's latest row is its state, so `add` refuses (exit 6) a time at or before a row of the same report. A second state in the same minute waits for the next minute.
- An order's own registry row is written after its `dispatch close`: a closure row never counts a registry row of the order's own name. The Completed check of `add` reads the seals of the main worktree; a row written into the registry file directly is not refused, and `dispatch audit` lists it. Limit: a Completed row already written stays when a later close of the order does not pass, and `dispatch audit` does not list it.
- A tech debt line is `- [ ] **TD-NNN**: <text>`, an em dash (U+2014), then `Impact: <text> · Source: <text> · Created: <date>`. The number is one more than the highest `TD-` number in the file. In a linked worktree the line gets `TD-NEW` instead of a number, so two branches never take the same number.
- A cell that is empty or holds a line break is exit 2, and so is `|` in a registry cell.
- An area name is lower-case letters, digits, `_` and `-`, starting with a letter. An area folder that overlaps `<improve_root>/state` is exit 2, because that folder holds the review ledger.
- Before it writes, the tool follows links: the area folder and each file must stay inside the project toplevel and outside `.git` (exit 3). A linked worktree keeps its records in its own toplevel.
- A writer takes a file lock, checks that the locked file is still the one at the path, and replaces the tech debt file through a temporary file. Two sessions that write at once lose no line.
- Each write prints `wrote: <path> (tracked | ignored | not in git)`, where `tracked` means git does not ignore it. The tool only shows where a record went; it does not stop a write.
- Times are this PC's local time. Rows written on PCs in other time zones do not compare correctly.
- Exit codes: 0 done, 1 git still does not report `union` after `--append-gitattributes`, 2 usage, 3 configuration (`records_root`, or a link out of the project), 5 a missing or unreadable file, a record file that is a link, or no `## Resolved` heading, 6 refused.

Two branches append to the same two files, so git merges them with `merge=union`. With the default `records_root`, `init` shows these lines for the project's `.gitattributes`:

```
.claude/reports/*/_registry.md merge=union
.claude/reports/*/_tech-debt.md merge=union
```

- When git ignores the records folder, `init` prints `gitattributes: not applicable (ignored by git)` instead.
- When `records_root` holds whitespace or one of `# ! \ * ? [`, the lines would match other paths. `init` then appends nothing and prints the reason.

### Moving Records When a Worktree Is Merged
When git ignores `records_root`, a linked worktree's records stay in that worktree, and `git merge` does not carry them. The engine script `scripts/records_move.py` copies them into the main worktree after the branch is merged. When the branch is not merged, the records stay behind and go away with the worktree. It is not an entry command; run it with the engine's Python from the main worktree:

```
<python> <engine>/scripts/records_move.py check <worktree>
<python> <engine>/scripts/records_move.py apply <worktree>
```

Merging a worktree branch into the integration branch takes these steps, in this order:

1. Run `git status` and `git branch -vv` in both worktrees.
2. Run `records_move.py check <worktree>`. Go on only on exit 0; on 5 (conflict) or 3 (configuration), stop without merging.
3. Run `git merge --no-ff --no-edit <branch>`. On a conflict, run `git merge --abort` and stop; the records stay in the worktree.
4. Run `records_move.py apply <worktree>`. On exit 1, fix the cause and run the same command again. On exit 6, stop and report its reason line.
5. Run the full test suite; on a failure, revert the merge before the next order.
6. Removing the worktree is a separate step that the user confirms.

- `check` prints the plan, one line per item, and writes nothing: `copy`, `skip`, `append <area>/_registry.md <n> rows`, `number <area>/_tech-debt.md TD-NEW -> TD-031`, `add`, `conflict`, `stale`.
- `apply` writes only when the branch is merged: the worktree has no uncommitted or untracked files, the main worktree has no merge in progress, a `--no-ff` merge commit on the main branch's first-parent line has the worktree HEAD as its second parent, and the branch or worktree reflog names a commit of its own inside that merge (a `commit`, a `revert`, a `cherry-pick` that is not a fast-forward, or a pick of `rebase` or `pull --rebase`). A fast-forward, squash, cherry-pick or rebase onto the main branch, a branch with no commits of its own, a detached HEAD, and commits after the merge are exit 6.
- Copying never overwrites. A file the main worktree lacks is copied; the same bytes are skipped. A file copied from this branch before and changed only in the main worktree is skipped. A file copied from this branch before and since removed or archived in the main worktree is skipped too; it is not brought back. Any other difference is a conflict, and `apply` then writes nothing.
- Registry rows the main registry lacks are appended at its end. An open `TD-NEW` line gets the next number of the main file and goes above `## Resolved`. An area the main worktree lacks is copied with its pair, its open `TD-NEW` lines numbered after the highest TD number in that file (from 1 when it has none). A closed `TD-NEW` line, and a numbered line whose number and state the main file holds with another text, are conflicts.
- The folder `<improve_root>/state` is never moved. Any other folder right under `records_root` must hold the registry pair and have an area name (`[a-z][a-z0-9_-]`), or it is exit 3. `.DS_Store` and the temporary files of this tool and of `records.py` are skipped as `skip <path> (not a record)`.
- `records_root` must be ignored as a whole in the main worktree and in the worktree's branch. When the main worktree ignores only part of it (`/.improve/engine/`), or the branch lacks the ignore rule, `check` and `apply` stop with exit 3.
- Every file copied, or found with the same bytes, adds one line to `<improve_root>/state/records-move.tsv` of the main worktree. The worktree's files are only read.
- Writes take the same lock as `records.py` and go through a temporary file. A failed write leaves the main file whole, and the same `apply` finishes the rest.
- Exit codes: 0 done, 1 an OS error while reading or writing, 2 usage or not a linked worktree, 3 configuration (`records_root` not ignored as a whole, a tracked record, a missing pair, a file right under `records_root`, a folder that is not an area name, a link, a tab or line break in a name, a pair that is not UTF-8, no `## Resolved`, no hard links), 5 conflict, 6 not merged or a detached HEAD.
- Limits: the unit is the worktree, so the records of work dropped after a merge (a reset, or a switch to another branch) move with the next `apply`. Remove such records from the worktree, after the user confirms, before running it. A branch whose reflog was copied (`git branch -c`) or written by hand passes. An expired (90 days) or disabled reflog, commits made by a tool that sets its own `GIT_REFLOG_ACTION`, and a branch that came in only through an inner merge are exit 6. A reverted merge still passes. Only a TD line itself moves, not lines that continue it. A `TD-NEW` line is skipped on a second merge only when the main file holds its numbered line unchanged; an edited line is numbered again.

### Fixed Entry Script
A project hook gets no `${CLAUDE_PLUGIN_ROOT}`, and a session may not have loaded the plugin. The baseline therefore places one script at a fixed path, and project hooks and gate tools call only that path:

```
<python> ~/.claude/scripts/devenv_engine.py <command> [arguments...]
```

- It finds the engine through `~/.claude/plugins/installed_plugins.json` (the `devenv@…` entries: one entry, or the one user-scope entry among several), runs the engine script with the same Python, and passes stdin, stdout, stderr and the exit code through unchanged. It never scans the plugin cache folders.
- The commands are a closed list: `paths` (`rules_layer.py paths`), `second-judgment` (`rules_layer.py second-judgment`, see "Which Points the Project Layer Overrides"), `lanes-for` (`rules_layer.py lanes-for`, see "Role Lanes"), `priority` (`rules_layer.py priority`, see "Work Order"), `points` (`rules_layer.py points`, see "Every Point of a Project in One Table"), `exempt-record` and `exempt-check` (`review_exempt.py record` and `check`, see "Review Round Exemptions"), `agent-def` (`agent_def.py`, see "Agent Definition Lookup"), `records` (`records.py`, see "Records"), `lanes` (`lane_ledger.py`, see "Lane Ledger"), and `review` (`review_rounds.py`, see "Review Rounds"), plus `dispatch` (`dispatch_check.py`, see "Order Check") and `publish-check` (`publish_check.py`, see "Before a Public Push"). Any other command exits 2.
- Only `HOME` decides where it looks. A test puts a fake `installed_plugins.json` and a stub engine in a fake home; there is no test argument.
- It holds no rule of its own, so an older copy still runs the installed engine. The doctor line `baseline-drift` warns when the placed copy is older than the bundle.

| Exit | Meaning |
|---|---|
| 0 to 3, 5 to 8 | The engine script's own exit code (5 comes from the exemption commands, `agent-def`, `records`, `lanes` and `review`, 6 from the exemption commands, `records`, `lanes`, `dispatch` and `publish-check`, 7 from the exemption commands and `lanes watch`, 8 from `lanes return`) |
| 2 | Also: a command outside the list, or no command |
| 4 | The engine was not found: no install record, an install record that cannot be read, no devenv entry, more than one devenv entry, no engine script at the entry's `installPath`, or a path that cannot be checked (an OS error such as a name too long or a folder it may not read). One stderr line says which, and it starts with `devenv_engine: engine not found:` for an OS error too |

### Calling the Engine from Hooks
A project hook or gate tool that calls the entry script follows these rules:

- A PreToolUse hook blocks a tool call only on exit 2. Any other code, 1 included, lets the call go ahead. So a gate turns every exit but its command's pass code into a block.
- Exit 4 (engine not found) is always a block in a gate: a missing engine must not open the gate.
- `--gate` does this for you: `<python> ~/.claude/scripts/devenv_engine.py --gate <command> [arguments...]` keeps exit 0, and turns every other exit into 2 (an error of the entry script itself included) after one stderr line `devenv_engine: --gate: <command> exited N; refused`. The engine's own stderr line comes first, so the reason reaches the model.

| Command | Pass code | What a gate does with the rest |
|---|---|---|
| `paths` | 0 | Block |
| `second-judgment` | 0 | Block: usage (2), a setting that cannot be used (3) |
| `lanes-for` | 0 | Block: usage (2), a lane that cannot be used (3) |
| `exempt-check` | 0 | Block: no exemption (1), configuration or file error (3, 5), transcript (6, 7) |
| `exempt-record` | 0 | Block: nothing was written |
| `agent-def` | 0 | Block, or judge 1 (no definition) by its own rule first and call without `--gate` |
| `records` | 0 | Block: merge not `union` after `--append-gitattributes` (1), usage or a bad cell (2), configuration or a link out of the project (3), missing file (5), refused (6) |
| `lanes` | 0 | Block: ledger not written (1), usage (2), no session id (3), no such row or lane (5), no blocker holds or `check` found a problem (6), `watch` timed out (7) |
| `review` | 0 | Block: usage or a verdict without its count line (2), configuration (3), ledger file (5) |
| `dispatch` | 0 | Block: usage (2), configuration or an order that cannot be read (3), a failed check (6) |
| `publish-check` | 0 | Block: usage (2), a base or forbidden list that cannot be read (3), a finding (6) |
| Any, engine not found | - | Exit 4: block |

- A Stop hook does not block on a missing engine: that would block every turn end. It passes and shows the reason to the user, for example `rc=$?; [ "$rc" -eq 4 ] && echo '{"systemMessage": "devenv engine not found"}'; exit 0`. Do not use `--gate` there.
- `--gate` keeps no state and adds nothing else. A hook that needs another pass code (for `agent-def`, 1) calls without it and folds the codes itself.

### Before a Public Push
`publish-check` reads what a push would publish: the commits not on the remote yet, every tag, and the index. The main session runs it before it asks the user to confirm a push, and reports its lines as they are. No hook runs it.

```
<python> ~/.claude/scripts/devenv_engine.py publish-check --base origin/<branch> --email <address>
```

- `--base` is the remote's ref. The range is `git rev-list <base>..HEAD`, in the repository of the current folder. A base outside `refs/remotes/` gets the note `publish: note base <ref> is not a remote ref`.
- `--email` is the address public commits and tags carry.
- `--forbidden <py file>` names the list file, a path from the toplevel. The default is `tests/test_docs.py`.
- `--no-engine-repo` turns off the engine repository check of P2.

| Check | Finding line |
|---|---|
| P0 Base | `publish: base <ref> does not resolve` (exit 3): there is no check without a range |
| P1 Forbidden words | `publish: <commit> message:<n>`, `<commit> <file>:<n>`, `<commit> path:<n>`, `<commit> author-name:<n>` or `committer-name:<n>`; `publish: tag <name> name:<n>`, `tagger-name:<n>` or `message:<n>` |
| P2 Improve layer paths | `publish: <commit or index> tracks <path>` for the improve_root the layers set (`.improve/` by default) or `.claude/devenv.local.md`, and `.claude/reports/` in the engine repository |
| P3 Address | `publish: <commit> author <part>…` or `committer`, `publish: tag <name> tagger <part>…`, when an address differs from `--email` |

- P1 reads these per commit. A line added and removed again inside the range is still found.
  - The message lines
  - The author and committer names
  - The lines the commit adds. Of a merge, only lines added against every parent count
  - The path names it adds or renames
- P1 also reads every tag name, and the tagger name and message of every annotated tag. Tags outside the range count too, because a push of tags sends them all.
- The list is `FORBIDDEN` of the list file at the base and at HEAD together, so a range cannot shorten it. No label at all exits 3.
- Exemptions (`forbidden_exempt`) come from the base. Only when the base has no such function are HEAD's asked. Every exempted finding is counted: `publish: note exempt <n> <count> by base` or `by HEAD`.
- Output names no forbidden text:
  - A label is named by its place in the merged list (`F01`, base labels first), never by its text
  - A path or tag name shows `***` where a forbidden word matched
  - An address shows at most its first 3 characters, and never more than a third of it
  - An error line names no absolute path
- Do not copy output lines into a commit message, a pull request or a public document. They are for the session only.
- The engine repository is detected: `.claude-plugin/plugin.json` named `devenv` and a `baseline/manifest`. A bare repository has no index, so the index check is skipped with a note line.
- Exit 0 prints `publish: PASS <n> commits <base>..HEAD (base <id>, HEAD <id>), list <file> at base and HEAD, <count> labels`. A list missing at one side gets a note line. Exit 6 means at least one finding. Exit 3 means the range or a list cannot be read.
- Findings in the history are removed by the release rewrite, which squashes the range into one commit. Run the check again after the rewrite.
- Order: commits, trees, diffs, tags and the index are read first. Then the list files run, each side in a separate interpreter. A list file still runs as a program, as the range's tests do: it cannot change what was read, and a change to HEAD, the base or the tags while it ran exits 3.
- Git runs without replace refs and grafts, so the objects read are the ones a push sends. A file git classifies as binary is read as text.
- Limit: P2 checks the folders at the toplevel only. P3 compares addresses only; names are read for forbidden words.
- Limit: content is read as UTF-8, so a CP949 or UTF-16 file does not match labels written in Korean. The `mergetag` header of a merge commit is not read.
- Limit: a list pattern does not match full-width letters, decomposed (NFD) letters or URL-encoded text unless it is written for them.
- Limit: a tag is read as a tag object only. A commit a tag points to outside the range is not read.
- Limit: each list file runs as a copy in a temporary folder. A list that imports a module from its own folder, or reads a file next to `__file__`, does not load and exits 3.

### Agent Definition Lookup
A spawn gate needs to know whether a subagent type has a definition and which model and effort it pins. It asks the engine once per process instead of reading the install record itself:

```
<python> ~/.claude/scripts/devenv_engine.py agent-def <type> [<type> ...] [--cwd <dir>]
<python> ~/.claude/scripts/devenv_engine.py agent-def --all [--cwd <dir>]
```

- It looks where Claude Code does, highest first: every `.claude/agents/` from `--cwd` up to the git toplevel (the closest first), then `~/.claude/agents/`. Both are scanned with subfolders, and a definition is matched by its frontmatter `name`. A file there with no frontmatter or no `name` is documentation and skipped, as Claude Code skips it. A file whose `name` has no `description`, starts with `-`, holds `:` or is over 256 characters is skipped too, because Claude Code skips it ([Subagent files Claude Code skips](https://code.claude.com/docs/en/sub-agents#subagent-files-claude-code-skips)), so it hides nothing. A YAML comment after a value (`model: opus # pinned`, `model: "opus" # pinned`) is not part of it.
- The frontmatter is read as YAML for the forms definitions use: plain, quoted and multi-line values, block values (`name: >-` on one line and the value indented on the next), `[a, b]` and `- a` lists, and nested mappings under keys the engine does not read (`hooks:`). Anything else (an anchor, alias or tag, a flow mapping, `key:value` without a space, a tab in the indentation, a nested list) makes the file unreadable, never absent: a file that cannot be read and ranks above the match, or any such file when there is no match, answers the type with exit 3, because it may define that type.
- A type `<plugin>:<name>` is looked up in that plugin's install path from `~/.claude/plugins/installed_plugins.json`: its `agents/` folder (a subfolder adds `:<folder>` to the name), or the `agents` list of its `plugin.json`, which replaces that folder. A plain name never matches a plugin agent.
- One JSON line per type, in the order asked. `--all` prints every definition it can see, with `"active": false` for one that a closer definition of the same name hides. Example:

```json
{"found": true, "type": "worker", "source": "project", "path": "/work/repo/.claude/agents/worker.md", "model": "opus", "effort": "high", "tools": "Read, Grep", "omitClaudeMd": true, "shadowed": [{"source": "user", "path": "/home/me/.claude/agents/worker.md"}], "reason": null}
```

- `source` is `project`, `user`, `plugin` or `builtin-unknown`. `model`, `effort`, `tools` and `omitClaudeMd` come from the frontmatter and are `null` when absent. A plain name with no file is `builtin-unknown`: a built-in type such as `general-purpose`, or an unknown name; the engine cannot tell which.

| Exit | Meaning |
|---|---|
| 0 | Every asked type was found |
| 1 | Some asked type was not found: `reason` says no file, plugin not installed, or no such agent in the plugin |
| 2 | Usage error |
| 3 | A definition that would answer an asked type, or a file ranked above it that may define it, has frontmatter that cannot be read |
| 5 | The install record cannot be read, or a plugin has several install entries and none can be chosen |

- When several apply, 3 comes before 5 and 5 before 1. Exit 4 stays the entry script's "engine not found".
- Not looked at: managed settings and the `--agents` flag (both rank above the project), folders added with `--add-dir`, and whether a plugin is enabled.

### Review Round Exemptions
A review target runs at most the rounds `review-rounds` sets. When the user approves one more round, that approval is kept as a row a gate can check, and the gate exempts that one round only when the row matches exactly. `/devenv:cycle` asks the question and writes the row (see its "Review rounds past the cap" section).

```
<python> ~/.claude/scripts/devenv_engine.py exempt-record <dir> --key <key> --round <N> --quote "<the user's answer>" --session <session id> [--verify-transcript] [--require-key-in-question]
<python> ~/.claude/scripts/devenv_engine.py exempt-check <dir> --key <key> --round <N> [--verify-transcript] [--require-key-in-question]
```

- The file is `<improve_root>/state/review-exemptions.tsv`. `improve_root` comes from `paths` in strict mode, read from the main worktree, so a linked worktree reads and writes the same file.
- One row per exemption, tab-separated, after a `#` header line: key, round, the user's answer as a JSON string, session id, UTC time, and evidence. JSON keeps tabs and line breaks inside the one row. The evidence is the `uuid` of the transcript record the transcript check matched, or `-` for a row written without one. Example:

```
plan-review-a	4	"Yes, run round 4 once"	00000000-0000-4000-8000-000000000001	2026-11-11T05:30:00Z	11111111-2222-4333-8444-555555555555
```

- The key names the review target: letters, digits and `._:/@+-`, at most 200 characters. The round is the round number the row exempts: 1 or more, no leading zero.
- `exempt-record` refuses a second row for the same key and round, an empty answer, and an answer over 1000 characters.
- `exempt-check` exempts the round only when exactly one row has that key and that round. A row for another round or another key exempts nothing. Any line that does not parse makes the whole file an error, and so do two rows for the asked key and round.
- `--verify-transcript` looks for the answer among the user's own messages in the session transcript (`~/.claude/projects/*/<session id>.jsonl`): a typed or queued message, or an answer to a question dialog. The quote must equal the whole message or the whole answer; part of one does not count. Runs of whitespace count as one space. The model's own text does not count.
  - The engine fixes the yes: the accept label `Run round <N> once`, with the round of the row. With a transcript check, `--quote` must be exactly that label (exit 2 otherwise), and only a message or answer that is exactly the label matches. A decline, or the label of another round, never backs a row; the engine never reads what an answer means.
  - An answer the user typed into the dialog's own text field counts when it is exactly the label: it is the user's words, and the transcript does not tell a typed answer from a chosen option apart.
  - Without a transcript check, `--quote` holds any answer, for rows moved from older records (see "Moving Older Exemption Evidence"); such a row is never backed by a later transcript check.
  - One transcript record backs one row: a record that already backs another row is not used again. A record is its session and its evidence together (`line3` of one session is another record than `line3` of another), and `exempt-record` picks it under the file lock, so two records written at once take two answers when there are two. This holds within one exemption file: each repository has its own file, so the same answer could back a row in another repository (a known limit; a cross-repository check would need new shared state). A row written without a transcript check (evidence `-`) is never backed by a later check with a transcript option.
  - `exempt-record` writes nothing unless the answer is found. `exempt-check` reads the row's session, and the match must be the row's evidence. The Agent gate runs `exempt-check --require-key-in-question` for a review call past the `review-rounds` cap (after its confirmation round, if there was one) and lets it through only on exit 0 (see "Review Rounds"); a project gate that wants the check calls it itself.
- `--require-key-in-question` reads the transcript by itself and accepts only a whole answer in a question dialog whose question text holds the key as a whole word (`t-1` is not found in `t-12`, `pre-t-1`, `pre.t-1`, `t-1.2` or `t-1/x`: a key character next to it makes another key; punctuation after it ends the key only when no key character follows) and `round <N>`. A typed message no longer counts. In the transcript a dialog answer carries `toolUseResult.answers` as `{question text: answer}`.
- `--home <dir>` replaces the home folder of the user layer only, for tests. It is refused together with `--verify-transcript` or `--require-key-in-question` (exit 2), so a transcript is read from the real home only. A transcript check also refuses to run (exit 7) when the `HOME` variable is not the account's own home folder (from the account database), so a transcript is read from the account's home only.

| Exit | `exempt-record` | `exempt-check` |
|---|---|---|
| 0 | Written | Exactly one row exempts this round, and its answer was found when `--verify-transcript` was given |
| 1 | A row for this key and round already exists | No exemption: no row for this key and round |
| 2 | Usage error: a missing or unknown argument, a bad key, round, answer or session id, a missing folder, `--home` with a transcript check | The same |
| 3 | Configuration error: the paths do not resolve, or the folder is not in git | The same |
| 5 | The file cannot be read or holds a line that does not parse | The same, or two or more rows for this key and round |
| 6 | `--verify-transcript`: no whole user message or answer equals the quote (with `--require-key-in-question`: no whole answer to a question naming the key and the round), or every match already backs another row; nothing written | The same for the row's answer, or the match is not the row's evidence |
| 7 | `--verify-transcript`: could not check: no transcript, two or more copies of it under `~/.claude/projects/` (a copy placed in another folder must not become the evidence), unreadable, too large, or no user record in it; nothing written | The same. The transcript is read before the row's evidence, so a row written without a transcript check (evidence `-`) gives 7, not 6, when the transcript cannot be read |

Every exit but 0 prints one `review_exempt: <reason>` line on stderr. Exit 4 is not used, because the entry script uses it for "engine not found".

- Limit: the file sits in a folder the model can write. The evidence guard refuses Write, Edit and the Bash writes it can read (see "Evidence Guard"), but the engine cannot fully stop a model from writing a row itself and exempting its own round. `--verify-transcript` narrows that path to an answer the user really typed or chose, and the same guard covers the transcript.

### Moving Older Exemption Evidence
A project that recorded round exemptions some other way, for example as decision rows in a tracked file that a gate resolves by hash, moves to the exemption file in this order:

1. Leave the older rows where they are until the engine version with `exempt-record` is installed, so references to them keep resolving.
2. For each older exemption that is still in use, write the same target and round with `exempt-record`. Quote the older row's sentence as the answer. Leave out `--verify-transcript` for these rows: the answer was given in a session whose transcript may be gone, so the row rests on the older record, not on the transcript.
3. Check each one with `exempt-check <dir> --key <key> --round <N>` (exit 0).
4. Only then switch the gate to `exempt-check`, and remove its older path (the hash lookup).
5. Keep the older rows as history: do not delete or move them.

Doing step 4 before step 2 refuses every exemption in between. A moved row has `-` as its evidence and an answer that is not the accept label, so a check with `--verify-transcript` or `--require-key-in-question` refuses it (exit 6). Whether the gate checks such rows without those options, and until when, is the project's decision.

## Developer Mode and the Run Log
Developer mode is off by default. While it is off, devenv writes no run log line to the default path and no event line. Turn it on with `/devenv:doctor dev on`, off with `/devenv:doctor dev off`, and read it with `/devenv:doctor dev status`. The state is kept in `~/.claude/state/devenv-dev.json`.

- Each run of the two handoff scripts appends one JSON line to `~/.claude/handoffs/.state/runs.jsonl`. It records the path of the handoff file, not the body. When the file exceeds 5 MB, it is renamed to `runs.jsonl.1` and a new file starts.
- `HANDOFF_LOG` names another run log path and is written whether developer mode is on or off. `HANDOFF_LOG=off` writes nothing.
- Each hook decision appends one line to `~/.claude/handoffs/.state/events.jsonl` with the version, the kind (`read_deny`, `bash_replace`, `return_block`, `handback_deny`, `return_pass`, `session_start`, `lane_replace`), and integer counts only.
- The SessionStart hook appends one start load line to `~/.claude/logs/context-budget.log` in every session, whatever the mode.
- While developer mode is on, each run of an engine script (`improve_find.py` leaves none) and each call of a devenv skill, typed by you or made by the model by its full name `devenv:<skill>`, appends one line to `~/.claude/state/usage/<YYYY-MM>.jsonl`: the name, the caller (of a skill `typed` or `model`, of a script the engine script that started it), the time, the session and the folder, and for a script its subcommand, exit code and time taken. Each call that the Agent gate, the return gate or the Stop hook judges appends one line too: the hook, `pass` or `block`, the fixed reason codes of a block, the time, the session and the folder, so the lines alone say how often each hook judged, refused and why. A stop that an evidence file blocked says which kind: `placed-listed` for a file on your `## baseline-skip` list that changed in the session, `placed-record` for any other placed file or the devenv block of `~/.claude/CLAUDE.md`, `evidence` for the rest, and all that fit when there are several. The code `retry` marks what came after a block, so count how often a hook refuses over the lines without it: every stop Claude Code sends with `stop_hook_active` true, which it does when a Stop hook's block made the turn go on (after the reason codes when it blocks again), a subagent's reply that the return gate lets through unread after a send-back (only when the agent's type can be found), and every hand-back of an agent the gate denied once before in that session, a report on another matter too (the gate denies an agent once). A stop that comes again in the same turn without that flag counts as a new one. A stop that no check judged (the context stop off, no lane activity, a transcript outside `~/.claude/projects`) leaves no line. Arguments, output and conversation text are not recorded. `DEVENV_USAGE_LOG=off` stops this record and an absolute path moves it. A typed skill is not recorded by a Claude Code without the `UserPromptExpansion` event; a call the model makes without the `devenv:` prefix is not recorded (your own command of that name sends the same input); a skill an agent definition preloads with `skills:` is not counted as a call.

### Run Log Keys
Every line has 26 keys. These twelve are the newest. A key without a value is `null`. Lines written by an older version lack them, and the report counts those lines under Coverage.

| Key | Contents |
|---|---|
| `session_id` | The value of `CLAUDE_CODE_SESSION_ID` when it is a UUID (8-4-4-4-12 hex digits); otherwise `null` |
| `caller` | `handoff_state.py` when that script ran the checker, set through `HANDOFF_CALLER`. Otherwise `null` |
| `project` | The project key. For a check run, the `**Toplevel:**` of the checked file when it is an existing absolute folder |
| `fail_codes` | `check_handoff.py` only. An object of fixed failure codes with counts, `{}` on a pass, `null` for `handoff_state.py` |
| `handoff_bytes` | `check_handoff.py` only. The UTF-8 byte count of the checked text after newline normalization to LF |
| `after_handoff_lines` | `check_handoff.py` on the writing side only. The number of user messages after the last `/handoff`. `null` when the gate did not run |
| `before_handoff_lines` | The same side. The number of Before Handoff messages (the arguments of `/handoff` included, 0 to 6) |
| `before_unrelated` | The same side. How many matched Before Handoff lines end in `unrelated` (or its legacy marker) |
| `attempt_n` | The same side. The try number at this handoff file in this session |
| `elapsed_ms` | The same side. Milliseconds from the last `/handoff` input to this check |
| `reviews_found` | The same side. The number of review runs found in the transcript. `null` when it could not be judged |
| `reviews_recorded` | The same side. How many of them have a valid row in `## Reviews` |

### Run Report
`/devenv:doctor dev report` prints the event counts per version and kind, and the run report. The run report comes from `run_report.py`, which reads the run log (and `runs.jsonl.1` when it exists) and prints what happened and what to fix. It never writes the log, and it never prints the `stdout` or `args` of a record. Do not paste report output into a public repository, because it holds local paths and session ids.

To run the report with options, call the script with the configured interpreter. `<plugin root>` is the folder Claude Code gives the plugin as `${CLAUDE_PLUGIN_ROOT}`.

```
<python> <plugin root>/scripts/run_report.py [--log PATH] [--since DATE] [--project PATH] [--version V] [--json]
```

| Option | Meaning |
|---|---|
| `--log PATH` | The log to read. The default is the run log path, and `HANDOFF_LOG` is respected |
| `--since DATE` | Only records at or after the date. Form: `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SSZ` |
| `--project PATH` | Only records of that project |
| `--version V` | Only records of that version. `V` also matches `V-<n>` and `V.<n>` |
| `--json` | The same content as JSON with fixed keys |

- A run that only printed the usage is counted as `handoff_state.py/usage` or `check_handoff.py/usage` in Runs.
- Check failures also gives the attempts to pass per version (`attempts_by_version`, one line per version).
- Handoff size counts the last direct check of each file directly under `~/.claude/handoffs/`. The limit is 24 KiB (`over_24_kib`).
- Exit code 0: the report was printed, including when the log is missing or empty. Exit code 2: a usage error, a log path that cannot be read, or an internal error.

### Environment Variables
| Name | Meaning |
|---|---|
| `HANDOFF_LOG` | The path of the run log file. If the value is `off`, nothing is logged |
| `HANDOFF_CHECKER` | The path of the checker that `handoff_state.py` calls. If unset, it uses `check_handoff.py` in the same folder |
| `CLAUDE_CODE_SESSION_ID` | Set by Claude Code. The run log records it as `session_id` when it is a UUID, otherwise `null`. No other variable is recorded |
| `HANDOFF_CALLER` | Set by `handoff_state.py` for the checker it runs. The run log records it as `caller` only when the value is `handoff_state.py` |

`handoff_state.py` runs `context_budget.py` from its own folder (else an older copy in `~/.claude/scripts/`) and prints a `context-budget:` line. It prints one `lean-mode:` line (`on (default)`, also when the state file is missing, `on (since <UTC time>)`, `off (by the user, since <UTC time>)`, or `unknown`) so that a resumed session knows lean mode carries over. `/devenv:doctor`'s `lean-state` line names the same value for its working folder.

### Counting Where Hooks Stopped Sessions

`improve_find.py` reads the session records of a window once and reports where the hooks stopped sessions: refusals, Stop blocks, return send-backs and engine commands that ended in an error. It writes nothing under `~/.claude` (no usage record either), runs no command of a record and prints no text of one.

```
<python> <plugin root>/scripts/improve_find.py --days 3
```

`<plugin root>` is the `installPath` of the `devenv@<marketplace>` entry in `~/.claude/plugins/installed_plugins.json`; `<python>` is your configured interpreter. Options: `--days N` (default 14), or `--since WHEN [--until WHEN]` (UTC, `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SS`, both ends included), `--top N` (table rows, default 12), `--pointers FILE`, `--no-ask`, and `--skip TEXT` (repeatable: leaves out record folders whose name holds TEXT; temporary folders are left out already). Exit 0: a report, also with nothing to count. Exit 2: a wrong argument or a record folder that cannot be read.

- Reading it: the table is sorted by the estimated tokens that reached main sessions, so its first row is where they lost most; rows marked `by design` stand last. `here` is the repository you call it from (a linked worktree or a subfolder counts as others). `passes now` means the present hook lets that call through, which is no proof that anything got better.
- `--pointers FILE` writes where each signal stands (session, call, transcript path, line; no text) to a new file; the paths hold your home folder and project names, so write it in a folder git ignores. A file that exists or lies under `~/.claude` is refused.
- Limits: an answer asked again is the present state's answer; transcripts are deleted after a while, so only what is still there is counted; time lost without a refusal is not seen; commands typed in a shell are in no transcript; records are read from `~/.claude/projects` only, so with `CLAUDE_CONFIG_DIR` moved the report shows 0.

## Reading the Doctor Output
`/devenv:doctor` prints one `DOCTOR <id> PASS|WARN|FAIL|SKIP <evidence>` line per check and ends with `DOCTOR summary pass=N warn=N fail=N skip=N`. PASS lines are folded into the summary; `/devenv:doctor verbose` prints them too. The doctor never changes a file, and FAIL marks only what a machine checked.

```
DOCTOR plugin-version PASS CHANGELOG.md=<version> plugin.json=<version> run_log.VERSION=<version>
DOCTOR replay-bash PASS replace large output, pass small output, pass large output with lean off, record bash_replace (proves: script, interpreter, registered command line)
DOCTOR live-bash SKIP (no live firing recorded) bash_replace in version <version>; developer mode off; …
DOCTOR summary pass=17 warn=0 fail=0 skip=8
```

| Lines | What a PASS proves | What it does not prove |
|---|---|---|
| Static (`python-version`, `plugin-version`, `hook-scripts`, `skill-description`, `lean-state`, `dev-state`, `rules-*`, `paths`, `settings-names`, `legacy-*`, `start-load`, `hook-errors`, `context-guard`, `baseline-drift`, `worker-rules`, `priority`, `work-paths`, `project-hook-scripts`, `dispatch-check`) | The files and values on this machine, as the doctor read them | Anything about a running session |
| `replay-*` | The registered command line, the interpreter, and the script deny, replace, or pass the test inputs as they should, in a temporary folder | That Claude Code calls the hook |
| `live-*` | Claude Code really fired that hook in this version, as recorded while developer mode was on | That a Bash replacement had the right shape (only the harness debug file records a wrong shape) |

`replay` and `live` answer different questions. A `replay` line runs each registered hook command with violating, clean, and lean-off inputs and with temporary state, so it never touches the real state files. A `live` line reads `events.jsonl`. It is `SKIP (no live firing recorded)` until developer mode is on and the hook has fired in the current version.

Exit 0 means no FAIL and no replay SKIP. Exit 1 means a FAIL or a replay SKIP. Exit 2 means the doctor itself failed. A live SKIP does not change the exit code. Evidence names keys, paths, and counts, never a settings value.

## Moving from the Older Standalone Install
The older standalone handoff install placed two command files in `~/.claude/commands/` and four scripts in `~/.claude/scripts/` (`handoff_state.py`, `check_handoff.py`, `run_log.py`, `run_report.py`). Both can stay installed while you move.

Do not keep using the older lean skill or the older scripts alongside the plugin. The older lean skill rewrites the whole state file, so the lean entries of other projects are lost. Clean up in this order:

- Stop using the older lean skill from step 2 on.
- Back up and remove the older files in step 5.
- Confirm with step 6.

1. Before installing, note the running Claude Code processes (`pgrep -fl claude`) and the free disk space.
2. Install the plugin (see "Install") and run `/devenv:doctor` in a new session. `legacy-install` and `legacy-budget-hook` warn while the older files are present.
3. Run `/devenv:doctor dev on`, then `/devenv:handoff` once. The last line of `runs.jsonl` carries the plugin version, which tells it apart from the older command.
4. In a test project (lean mode is on by default), check one refused Read, one replaced Bash output, and one returned subagent reply. Then `/devenv:doctor` shows `live` PASS lines. Type `/devenv:lean-off` to end the test.
5. Back up, then remove the older files: copy the four scripts, any lean skill you installed under `~/.claude/skills/`, and `~/.claude/settings.json` to a backup folder such as `~/devenv-migration-backup/<date>/`. Then remove the four scripts, that lean skill, and a SessionStart entry that runs `context_budget.py`. Remove the two command files too: the plugin skills `/devenv:handoff` and `/devenv:resume-handoff` replace them (see "Handoff and Resume").
6. Run `/devenv:doctor` again. `legacy-install` and `legacy-budget-hook` must pass.

### Roll Back
1. Run `claude plugin disable devenv@devenv`, or `claude plugin uninstall devenv@devenv --keep-data`.
2. Run `claude plugin marketplace remove devenv`.
3. If step 5 was done, restore the files from the backup folder to the same paths under `~/.claude/`.

## Limits
- devenv places the baseline files (see "Baseline") only after your consent through `/devenv:setup`, and never overwrites a file you changed or one that existed before without a record. It installs no settings. Files it placed are not removed when they leave the bundle or when the plugin is uninstalled.
- Large output of tools whose output format is not documented (an agent listing, for example) is not stopped.
- The task gate judges a call only when it is made: a long subject already saved stays as it is until it is changed, and a task list already over the limit stays as it is until the next `TaskCreate`. When the hook does not end within its 10-second `timeout`, the call goes ahead, long subject included.
- The task gate counts what the main transcript shows. `TaskCreate` calls of one message do not count each other, so the list can pass the limit by that many; a `TaskCreate` sent in one message with the deletions that make room is refused again; a row a subagent added or deleted counts from the next task reminder. The rows are not counted, and the call passes, before the session's first task reminder, when the last reminder lies more than 1 MiB back in the transcript, and from the moment every task is completed until the next reminder. A transcript that cannot be read, or a last reminder of another shape, lets the call through with one stderr line (none while lean mode is off); a subject over 80 characters is refused all the same, because the transcript is not opened for it. So a new task with a long subject on a full list is refused twice: for the subject, and for the rows when it is sent again with a shorter one.
- Sending a refused `TaskUpdate` without a description again takes one more call (`TaskGet`), and a task whose subject is changed many times gathers old text in its description.
- An update that guesses the number of a task created in the same message can land on another task when an earlier create in that message is refused.
- The lean state file guard does not refuse the forms listed under "What the Hooks Do Not Stop" (a relative name after changing into the folder, `..` or a glob, a link, an output file given as an option or an edit in place, code written out for an interpreter, a command built at run time); a redirection, `rm`, `mv`, `cp` and a copy into the state folder written in the command are refused.
- The lean state file guard refuses a write to its full path and a copy, move, install, sync or unpack aimed at the state folder itself, written as the last word or as a leading `-C`, `-d` or `--directory`. It does not refuse an unpack tool's bundled or long option forms (`-xC`, `--cd`, `-od`) or an unpack tool outside its list, the same kind of limit as the other hook state guards. So an off is shown as well as guarded: while lean mode is off for a project, every session start tells the user on screen (`lean-mode: off (by the user, since …)`).
- The state tool still takes `--session` with `lean off` (an off for one session); in a session the word guard refuses that call.
- A Bash command that names the state tool together with the words `lean` and `off` is refused in every project, lean mode on or off, even when it would change nothing (a `grep` of the state tool, for example).
- When the working folder moves to another project during a session, the lean judgment follows that folder: the hooks decide the project by the call's working folder, so a call that changes folder (`cd`) out of a repository that is off is judged in the folder it runs in, which is on by default.
- An older install's off removes the `on: false` entry, so a project turned off by an older version is on in this version until `/devenv:lean-off` is typed again.
- The return gate sends a return back once per agent (in auto mode it refuses the report once), and that one send-back names every reason: lines, characters and a missing check mark.
- The return gate counts only `\n` and `\r` as line breaks. Text split only by U+2028, U+0085 or `\x0b` counts as one line. Line length is not checked; the character limit that holds (`return_chars`, the core rule's or a peer handoff turn's) counts the whole return.
- Saved returns (`~/.claude/state/returns/`, removed after 14 days) and the head of each return record in the lane ledger hold the return masked, in every project, lean mode on or off: provider token forms, the BEGIN and END markers of a private key, and after a BEGIN marker each base64 part of 40 or more characters that holds an upper case letter, a lower case letter and a digit. A key body written without its BEGIN marker, or cut into parts under 40 characters, is not masked, and neither is any other secret (an arbitrary password, for one); a long hash or path part after a BEGIN marker may be masked. In an excerpt with line numbers, the short last body line stays.
- `--from-file` refuses a saved return when an earlier saved return of the same agent has the same second line and more bytes, even when the earlier one is an older round; record such a verdict without `--from-file`.
- The reply saved right after this gate sent the same agent back for its length is named as a rewrite and is never copied by `--from-file`; record such a verdict without `--from-file`.
- In a review type's verdict-file reply the two lines after the path line are not read, so up to two finding lines there pass without a check mark.
- The verdict line of a judge type's verdict-file reply is not read, so a finding written in its place passes without a check mark.
- A verdict-file reply whose path does not resolve from the subagent's working folder to a regular file with `-verdict` in its name is sent back once for a check mark.
- `--from-file` refuses a saved return in which any line starts with `full text:`, a full verdict that quotes that phrase included; record such a verdict without `--from-file`.
- The check mark test looks for one mark anywhere in the return. It does not check each result line.
- The check mark test is off for a type until its installed definition has the mark paragraph: run `/devenv:setup` to bring the baseline definitions up to date.
- A reply from a type whose definition has the pointer rule is limited to 8 lines and 1,200 characters, or to `return_lines` and `return_chars` when those are smaller, only when it has a line starting with `return file:`; a reply without that line keeps the limits `return_lines` and `return_chars` (30 lines and 2,500 characters by default), and at SubagentStop, outside a peer handoff turn, the character limit of a saved reply is 1,200, or `return_chars` when that is smaller, when the definition has the core rule.
- The core rule is the frontmatter line `devenv-return-core: 1200` of a definition; every baseline definition has it, and `1200` is the only value that counts. It works only after `/devenv:setup` has brought the installed definitions up to date. A type whose definition lacks the line, gives another value or cannot be read keeps `return_chars`; the text under the frontmatter never changes the limit. A `return_chars` over 1,200 does not raise the core limit: take the line out of the definition for that. Wherever this file gives a type with the core rule 1,200 characters, it means a reply the gate has saved at SubagentStop outside a peer handoff turn: one it could not save keeps `return_chars`, and a peer handoff turn has `peer_return_chars`.
- The length of a rewritten return is not checked, so one over 1,200 characters passes. `lanes return` prints that rewritten core; the whole is in the file its `full text:` line names.
- The core limit does not cover a SubagentHandback report (auto permission mode): it keeps `return_lines` and `return_chars`, and the later reports of an agent refused once pass unchecked, as before.
- The session start notice says `30 lines/2500 characters`, the layer values. It does not name the limits of the core rule and of a peer handoff turn, which can be smaller.
- The gate checks that the `return file:` path is a non-empty regular file, in the same send-back as the other reasons, and not that the file holds this round's return. A pointer has exactly one line starting with `return file:`, and a second one is sent back. That line holds the path only, but a check mark after it, such as `(read)`, is dropped before the check. A pointer sent back for length is not checked for its path or for a second line, so the rewritten pointer is not checked for them again. A reply that only quotes `return file:` at the start of a line is read as a pointer too.
- With a pointer return the whole return is in the return file; the saved reply holds only the pointer and is removed after 14 days. The pointer rule works only after `/devenv:setup` has brought the installed definitions up to date.
- At SubagentStop, a return with an empty `agent_type` is judged as the `customAgentType` of its meta file when that names an installed definition; otherwise it passes unchecked. SubagentHandback does not pass a report for an empty `agent_type`: when no installed definition is found, its length is still checked against `return_lines` and `return_chars`.
- A path on a mount that does not answer holds the hook: the gate calls `stat` on the `return file:` path with no time limit of its own, so the hook ends at its own time limit and the reply goes through without the check mark test.
- A subagent started or woken in a report turn keeps the main thread's Read restriction until the turn that receives its return notice ends, even when it has nothing to do with the table (at most 60 minutes).
- A digest or a part limit covers one Read or one `cat <file>`. Any other Bash read of the same text (`sed`, `head`,
  `grep`, a pipe, a joined command) whose stdout is over 4,000 characters, with the text's name recognized, gets its
  start and its end. A Grep, the sum of several parts, a command that runs `python` or `uv` and a command whose name of
  the text is not recognized come under the general limits only.
- A name made from a variable, or one with a space, is not recognized in such a command. A `git diff` or another output
  printed by the same command is shortened with the text. Only the newest 50 saved outputs stay.
- A text a subagent wrote through a shell command is known only by a verdict's name (`-verdict`, `-xv-codex-<n>`,
  `-xv-claude-<n>`).
- A path the hook does not recognize brings the text whole, as before: another spelling of the path on a volume that
  ignores case, or a variable in the `cat` (`cat "$PWD/memo.md"`).
- By its name alone, an untracked file of your own with `-verdict` in its name gets a digest too. So does every file
  behind `~/.claude/state/returns` when that folder is a link to another place.
- In a folder with a git repository of its own inside another repository, a text the outer one tracks can get a digest:
  only the inner one is asked.
- A digest picks lines by how they start and does not know what they mean: it may show a closed finding and leave out an
  important line, which is then among the lines it names. What lies in the cut part of a line, such as the number of
  failed tests, may not be seen; only the number of characters is given. A failure is caught by the closing check of the
  order (`dispatch close`), which runs the rows again.
- The command that goes on through one very long line counts characters with `cut -c`. GNU `cut` counts bytes there, so
  on Linux the pieces of a line that is not ASCII overlap, and a character can be split.
- A file name with a newline in it can make a digest longer than its limit.
- The path of a text is noted after the time limit of the judgment: when the state folder is on a mount that does not
  answer, the answer to a Write that passed comes late. Under a state folder that is itself a link nothing is noted.
- A text in a `.claude` folder comes whole, so the records a project keeps in the default `.claude/reports` get no digest.
- For a text over 28,000 bytes whose whole Read is refused there is no digest: the refusal gives its outline and its end.
- The marker of a turn that asked for a whole text stays until the user's next message, at most 60 minutes, also through
  the turns that subagents' notices open. A marker that cannot be removed holds for the rest of the 60 minutes.
- A Write or Edit passes after a digest alone, as it does after a Read of a part.
- When the report-turn marker folder `~/.claude/state/report-turn` is a link, the Stop hook does not remove the marker, so it stays for up to 60 minutes.
- At SubagentStop, a teammate's turn is a peer handoff turn only when its transcript shows all of this: every message it received in the turn came in `teammate-message` tags from a known peer (a name it has sent to, other than `main` and `team-lead`) with nothing outside the tags and exactly one `teammate_id` a tag, every message it sent in the turn named a recipient other than `main` and `team-lead` and was delivered (a tool result without an error), and it sent to a known peer after the last one. Such a return is limited to `peer_return_lines` and `peer_return_chars` (5 lines and 300 characters by default, or `return_lines` and `return_chars` when smaller) without the check mark and pointer tests, and is sent back once over them with the request to say only whom it handed what and to send what the main session must know with SendMessage. A return with a `return file:` line, an unreadable lean state, a transcript that cannot be found or read, and any other doubt keep the usual limits. SubagentHandback does not do this, so in auto permission mode it never acts. `/devenv:doctor` does not report a cut or invalid `peer_return_*` value; the hook's stderr line does.
- The return gate acts at SubagentStop and SubagentHandback only. The same return can reach the main thread again as an idle notification's `result` (up to four times when an agent is woken again); the gate neither saves nor limits those copies.
- Prompt records count as a lane's activity whoever sent them: a teammate woken by another teammate's message after the report turn began keeps the main thread's Read restriction until the turn that receives its return notice ends (at most 60 minutes), though the main thread neither started nor woke it.
- When another plugin's Stop hook blocks the same stop, this hook has already removed the report-turn marker, so the turn that goes on has no report-turn Read restriction.
- With lean mode off the return gate judges nothing, but its events still carry the character count (`chars`, developer mode only).
- A return from an agent id that holds a dot (or any character other than letters, digits, `_` and `-`) is judged but not saved.
- An empty return is saved as an empty file, and a session folder under `returns/` whose saved returns were all pruned stays as an empty folder.
- A review type's ordinary return with zero findings has no result line, yet without a check mark it is sent back once: the gate does not exempt a return for its `H n · M n · L n` line alone.
- Up to 32 this-session-only entries are kept. The oldest is dropped first.
- The length of the main session's own reports stays a convention.
- An `allowed-tools` match may fail when the plugin path holds a space.
- Whether a skill's script line opens an approval prompt in an interactive session has not been checked. Headless runs were checked.
- Windows is not supported, because `bin/devenv-py` is a POSIX shell script.
- How much context the enforcement saves has not been measured. Developer mode records how many times enforcement acted, not what it saved.
- The release test checks that the top `CHANGELOG.md` version, the `plugin.json` version, and `run_log.VERSION` are equal. It does not catch a release whose content changed while its version did not.
- The context stop hook guesses the context window when `window` is not set: Claude Code 2.1.321 reports a 1,000,000-token context window (`modelUsage.contextWindow`) for the 5-generation sonnet, haiku, opus and top models, and the 4.6-and-later rule follows the published model table. A model with another window needs `window:` in `## context-guard`. The compaction point is read from `~/.claude/settings.json` only. Not read: project settings, the `CLAUDE_CODE_AUTO_COMPACT_WINDOW` and `CLAUDE_CODE_MAX_CONTEXT_TOKENS` environment variables, the per-model window Claude Code tunes for `auto` and caches, and experimental windows of some models. When one of those makes your window smaller, write `window:` in `## context-guard` yourself. A model with a max output under 20,000 tokens compacts slightly later than the hook assumes.
- The guard measures at the end of a turn (Stop); Claude Code can compact in the middle of a turn. On a 200,000-token window the 2-point margin is about 6,000 tokens, so a turn that grows by more than that can be compacted before the guard sees it. To widen the margin, set a lower `block`.
- Claude Code 2.1.321 calls Stop before the turn's last assistant record is in the transcript (measured headless; it appeared within 1.5 s). The hook re-reads the transcript every 0.1 s, for at most 2 s, until its last assistant text equals the Stop input's `last_assistant_message`. When it never does, the hook judges on what it read, one request behind, and prints one `transcript stale` line on stderr.
- Measured in headless runs of 2.1.321: both hooks fire; `context N%` is shown as `Stop says: context N%`; a block is taken, the model gets the reason as `Stop hook feedback:` and runs one more turn, and the next Stop has `stop_hook_active`; a subagent's end calls `SubagentStop` only; the lean notes reach the model. Not yet checked: when an interactive session writes the transcript, whether the paste markers reach the interactive `UserPromptSubmit` input, the Stop of in-process teammates, and how Claude Code merges two Stop hooks that block at once.
- Another plugin's Stop hook that blocks for context usage can be installed next to devenv's; then both can block. In a turn where the other hook blocked first, the next Stop arrives with `stop_hook_active` and the devenv guard passes it.
- The `context N%` notice is shown to the user. Whether the model sees it was not measured.
- In a report turn a file read through Bash is not refused: the report turn judges Read calls only.
- A report phrase anywhere in a message starts a report turn, even in a message that mainly hands over work (for example "carry on and give the full report at the end"). A subagent started or woken in that turn keeps it, so until the turn that receives the subagent's return notice ends, or for up to 60 minutes, the main thread can Read only the read plan. The refusal says so.
- Measured once with `claude -p` (Claude Code 2.1.321): a subagent's SendMessage to the main thread fires PreToolUse inside the subagent and reaches the main thread as a UserPromptSubmit prompt (`<agent-message …>`), and a background task's completion notice reaches it as a UserPromptSubmit prompt (`<task-notification>`). No hook limits their length. Whether a hook fires for an idle notification's `result` was not measured.
- The full-answer keyword and question checks are word matches. An instruction that holds `status` or `remaining` counts as a question, and a question with neither a listed word nor a question mark is missed.
- A Write, Edit or Bash call that changes the `## context-guard` section is refused, but a `cp` or `mv` that replaces `~/.claude/devenv.local.md` can still put `off: true` there. The doctor shows it.
- The cross-verify read judgement (`judge_command_text`) admits only the commands, flags and characters of its closed tables. Reading a file whose name holds a character outside ASCII (a Korean name, for example) or a tab inside quotes is not admitted even inside the work folder (an accepted false refusal), and neither is a glob, a variable, a loop, an interpreter or a command outside the table. The `rg` command also reads, by itself, the ignore files of the folders above the searched path and the global git exclude file (their content is not printed, so the command table is unchanged).
- A review round exemption row, a round ledger row or a transcript line can still be written by a path the evidence guard does not read (a path built at run time, a script file). `--verify-transcript` and settings deny rules narrow this; see "Evidence Guard".
- The model can still delete the review round reservation file through a path built at run time, a glob in the folder part or a script file (a glob of the name, `find -delete`, `git clean`, `git stash -a`, `xargs` and `rsync` over the state folder are refused; see the evidence guard).
- A file the hooks read that is not a regular file (a FIFO, device, socket or folder, or a link to one) is not opened, so the hook does not hang on it: it reads as an unreadable file, and an evidence seal of this kind is a damaged seal that blocks the stop with `seal lost`. The lean state file is checked by path before it is read, so a file swapped for a FIFO in between can still make a hook wait. The review round ledgers and a few other files are not checked this way yet.
- `lanes return` prints at most 30 lines and 2,500 characters a page, whatever `return_lines` and `return_chars` say. A subagent's `lanes return` is refused with the message that a subagent may not change the lane ledger.
- A teammate whose meta file is missing or unreadable is not typed by the PreToolUse guard, so the verdict-write refusals for implementation tiers do not reach it and a review teammate gets no verdict heredoc exemption. The guard reads that file only when the `agent_type` finds no definition, as for a teammate whose `agent_type` is its lane name, and the file is written a fraction of a second after the subagent starts, so a call made before then is not typed either.
- `dispatch plan` matches a write-list file in a test file's raw text only: a test that spells the path with an escape inside a string (`"lib\x2ffoo.py"`) is not added to C1.
- `dispatch plan` matches the name of the write-list path as given: a test that names the file a link in the list points to, and not the link, is not added to C1.
- `dispatch plan` reads each test file whole to match names, so a very large test file (gigabytes) can exhaust memory and stop the plan.
- The C1 file set of `dispatch plan` is the template's proposal only: `dispatch order` and `dispatch close` do not compute it again, so an order whose C1 was written or shortened by hand is sealed and closed without the files it leaves out.
- `dispatch plan` adds only the tests that name a write-list file: a test that runs a script importing the changed module, or that reads a whole folder other than `scripts` with a glob, is not added to C1.

## License
MIT. See [LICENSE](LICENSE).
