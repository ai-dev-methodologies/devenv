# devenv Blueprint

English | [Korean](blueprint.ko.md)

This document owns the overall design of devenv: what it is for, how its parts fit together, and the order in which you use them. Arguments, exit codes and settings ranges stay in the [reference](reference.md); this document links to them instead of repeating them. Four things are repeated on purpose: the goal sentence, the four jobs, the states in the goal-to-device table of section 1, and the one-line principles of section 3. This document owns them, and the reference and `CLAUDE.md` carry the same text; `CLAUDE.md` carries the states only as a summary of what is not built yet. Why devenv works this way is told in [docs/article.md](article.md).

## 1. Summary: One Plugin Sets Up Claude Code the Same Way Everywhere and Enforces Its Rules with Devices

**devenv builds the foundation for a main session that dispatches work and keeps subagents running without stalls. A large project builds its own harness and multi-agent rules on this foundation and does not carve them out from scratch.**

The foundation does four jobs:

1. **Dispatch**: a request gets a grade, and the procedure of that grade produces the order that delegates it.
2. **Keep running**: subagents run in parallel, meet no dead end, and do not need the main session to hold them. Returns, reviews and closes are settled by machine checks. In a unit the main session starts as a loop, the review lane and the implementation lane pass findings and fixes to each other directly, and the main session takes the one last return and records the rounds; whether this becomes the default procedure is decided after five units are measured. One judgment from outside the loop still follows it.
3. **Carry the session**: when the context fills, a handoff passes the same work to the next session.
4. **A place for projects to stand**: what is common is an engine default, and a project changes values, adds items at places the engine names, and replaces a device with its own tool that keeps the same contract.

This section owns the goal sentence and the states in the table below. `docs/reference.md` and `CLAUDE.md` carry the same text.

| Job | Devices | State | Read |
|---|---|---|---|
| 1. Dispatch | The order template (`dispatch plan`), the order check and seal (`dispatch order`), the Agent gate, the closing check (`dispatch close`), the merge (`dispatch merge`), the registry (`records`) | Partly. A grade is proposed from the write list, the steps of its procedure and the lane of each role are printed and the frame of an implementation order is written with its role line filled, the review structure it needs is checked, and a closed order is merged and recorded. Not built: a grade chosen from a request, a check that a call's type matches the role line of its order, a check that asks for the basis of a raised grade, and a record of a decision that several units rest on | Section 6.9, and section 8 ("What is not built yet"); [Order Check](reference.md#order-check) |
| 2. Keep running | The lane ledger and the Stop hook's lane check, the review round ledger and the structure review, the return length gate | Partly. The lane check, the round ledger, the structure review and the start of a loop between the implementation and review lanes (`pair start`; `next` says where it stands) work, and the return length gate acts only while lean mode is on. Not built: a record of work sent to a lane by message, handling of a return by the engine, and a wait for a long run | Sections 4.5 and 4.7; [Lane Ledger](reference.md#lane-ledger), [Review Rounds](reference.md#review-rounds) |
| 3. Carry the session | `/devenv:handoff`, `/devenv:resume-handoff`, the context stop hook | Works, with lean mode on or off | Sections 4.4 and 6.4; [Handoff and Resume](reference.md#handoff-and-resume) |
| 4. A place for projects to stand | The rule layers and their override points, the baseline bundle placed by `/devenv:setup`, `## project-off`, the entry script | Partly. The layers, the bundle, the machine setup and the `points` table (every override point with its value in use and what happens when it is left alone) work. Not built: a project setup that asks for a value and writes it, adding items at further places, and replacing a device with the project's own tool | Sections 3, 6.2, 6.5 and 6.6; [Rule Layers](reference.md#rule-layers), [Baseline](reference.md#baseline) |

A request flows along one line: request, grade, procedure, order, run, return, verify, record, merge. Three things stand beside the line: the handoff carries the session, lean mode keeps the main session's context small (on by default; it stops only where the user turned it off), and the lane ledger keeps a lane from being forgotten. Section 6.9 gives each stage what the engine makes or checks, what the main session decides, and what is built now. The main session plans, decides and writes orders. Work that is long or costs many tokens goes to a lane whose model and effort fit it, and a lane that fails moves up one tier at a time. That is a rule in the routing sentences: no hook stops the main session from doing the work itself.

The engine default is a frame that is complete without anything outside it: the main session dispatches and records in the registry, the round ledger counts the feedback loops, scripts check and verify mechanically, and the second lane rises with the grade. An outside tool, such as a reviewer from another vendor or an outside orchestration tool, has a place in that frame and a guide, and nothing more. It is not part of the default. The user or the project picks each one in setup, and the default is none. What a project builds stands on this default and does not fill gaps in it.

devenv is a Claude Code plugin with 8 skills and 12 hook registrations. It is for people who run Claude Code on several machines and in several projects and want the same working environment in each. It reaches the four jobs by three means:

- It places one shared baseline (rules files, agent definitions, a link command, an entry script, a marked block of `CLAUDE.md`) under `~/.claude`, only after your consent, and keeps it current with each plugin version. This is the means of the fourth job.
- It turns working rules into devices: hooks that refuse or block, and scripts that check. A rule that exists only as a sentence in an instruction file is not counted on. These devices are the means of the first and second jobs.
- It carries what a session knew into the next session through a handoff file, so a session can end without losing its decisions. This is the means of the third job.

Each project changes its layers, not the engine: a user layer and a project layer override named points of the engine defaults, and some of those points take added items. Adding at further places and replacing a device with a project's own tool are not built (section 8).

## 2. Problems: A Rule Kept Only as a Sentence Fails, So Each Problem Gets a Device

| Problem | What goes wrong | Device |
|---|---|---|
| A rule written only as a sentence is not kept | A rule such as "read only the lines you need" is mostly followed, then broken at the moment it costs the most | Hooks that refuse or replace (large Read, large Bash output, long subagent reply), turned on by lean mode |
| A session that ends loses its context | Decisions, their reasons, rejected approaches and the state of running work go missing in the next session | `/devenv:handoff` writes one checked handoff file; `/devenv:resume-handoff` reads it, checks running work and briefs |
| Compaction comes before the handoff | Claude Code compacts the conversation when the context fills, and the session loses detail before it hands off | The context stop hook blocks the end of a turn before the compaction point and asks for `/devenv:handoff` |
| The main session does the work itself and its context fills | File dumps and long reports stay in the main conversation for the rest of the session | Tier agent definitions that start without instruction files, the Agent gate that makes every subagent call name a model and an effort (and a name that carries them), and the return length gate |
| Reviews run past the rounds agreed | A fix pass and another review repeat while nothing records how many rounds ran or what each one found | The review round ledger: `review record` counts each verdict, and the Agent gate refuses the next review call while a verdict is unrecorded, or past the cap without the user's recorded yes |
| An order goes out without its check | A dispatch order skips the project's own check, because nothing runs the check at the moment of the call | The order check: on a call whose prompt names its order file, the Agent gate runs the `## dispatch-check` commands and refuses on any exit but 0 |
| Waiting work stands without a reason | A remaining-work table lists rows that wait "for later" with nothing behind the wait | The lane ledger: each waiting row names a blocker with evidence the engine checks, and the Stop hook blocks while the evidence does not hold |
| A hand-written table drifts from the ledger | A table copied by hand keeps rows that ended, or drops rows that still wait | The Stop hook blocks a remaining-work table that does not end in the ledger's current end line, or whose row count differs from it |
| Each machine drifts | Rules files, agent definitions and commands differ from machine to machine | The baseline bundle, applied by `/devenv:setup` and kept current at session start; `/devenv:doctor` checks the install |
| Evidence can be rewritten by the model it is evidence about | A transcript, an exemption row, a round ledger row, a lane ledger line or the installed plugin code changed by a tool call would let a check pass on false grounds | The evidence guard refuses tool calls that change them, links and permission changes included; rows and lines are written by engine commands, and only the main session runs the commands that change the ledgers |
| A repository with its own gates is judged twice | A repository that still runs its own Agent gate or lane check gets two verdicts for one call or one stop | `## project-off` in the user layer turns the engine's Agent gate or lane check off for that repository only, and says so at every point where it would have acted |

## 3. Design Principles: The Engine Owns the Rules, the Layers Own the Values

**The frame and direction of the harness are controlled, and inside them the model works on its own judgment.** Do not control and tighten everything: a control device must not grow larger than the work it guards. What is controlled is set by checklists and scripts that verify mechanically, not by sentences.

Each principle below is kept by code in this repository.

- **Common behavior lives in the engine; a project changes values, adds items and replaces a device only at places the engine names.** The project layer may hold only the listed override points (`scripts/rules_layer.py`: the four handoff points, the 14 cycle points, `lean-limits`, `paths`, `worker-rules`, `priority`, `premise`, `second-judgment`, `grade-gates`, `live-gate`, `lanes`). Any other `## ` section prints `WARNING: rules file section outside override points` and is not applied. Some points take added items: the commands of `dispatch-check`, the rules of `worker-rules`, the `rule-files:` lines of `premise`, and the paths of `grade-gates` and `live-gate`. An addition that tightens or does not touch a verdict belongs to the project layer; an addition that lets through what was blocked, and a replacement, belong to the user layer. This boundary is the rule for the places still to be built, and no code holds it yet; choosing the lane of a role (`second-judgment`, `lanes`) is a value, not a replacement. No named place replaces a device with a project's own tool yet (section 8).
- **Three layers, and the later layer wins.** Engine defaults, then the user layer `~/.claude/devenv.local.md`, then the project layer `<toplevel>/.claude/devenv.local.md`. What a later layer does not write follows the earlier one. Some points combine differently, and each says so:

| Point | How the layers combine |
|---|---|
| `worker-rules` | Both layers are joined, user layer first and marked as taking precedence |
| `priority` | The project layer's section wins whole |
| `lane-ledger` | The project layer may only make values stricter |
| `review-rounds` | The user layer sets the round cap (`rounds:`, or `<absolute path>: rounds <n>` for one repository); the project layer may only lower it. `judge-triage: on`, which opens `dispatch close --triage`, is read from the user layer only |
| `dispatch-check` | Every layer's `command:` lines run: the project layer adds a check and cannot drop the user's |
| `lean-limits` | A value can be raised to at most 4 times its default |
| `premise` | The project layer can only add `rule-files:` lines |
| `second-judgment` | Read from the project layer only; the user layer's section is not read and warns |
| `grade-gates`, `live-gate` | Read from the project layer only; the user layer's section is not read and gives a note |
| `lanes` | Read from the project layer only, over the engine's default table of the baseline bundle; the user layer's section is not read and warns |
| `live-install` | Read from the user layer only; the project layer's section is not read |

- **Three project sections may stand in a tracked file.** The project layer's `## paths`, `## grade-gates` and `## live-gate` may also stand in `.claude/devenv.md`, a file git tracks, so every clone gets the repository's records place, gate paths and live paths. It is read from the main worktree, also from a linked worktree, and not outside git. Each of the three is read from it only when the local `.claude/devenv.local.md` holds no such section; no other section of it is read.
- **A setting that turns a guard off or loosens it is read from the user layer only.** `## context-guard`, `## project-off`, `## lean-full-keywords`, `## doctor-settings`, `## cross-critic`, `off: true` of `## lane-ledger`, and `project: off` of `## worker-rules` are never taken from a project file. The project file sits in the repository the model edits every day. One exception: `lean-limits`, which the project layer may raise to at most 4 times each default.
- **The user layer's guard settings are edited by hand only.** Eight of its sections (`context-guard`, `lane-ledger`, `project-off`, `dispatch-check`, `review-rounds`, `cross-verify`, `baseline-skip`, `live-install`) are refused to the model's Write and Edit calls, and to a Bash command that names the user layer file with a word of the section, in subagents too. A project's own `.claude/devenv.local.md` stays writable.
- **Evidence is written by engine commands only.** Review round exemption rows are written by `exempt-record`, round ledger rows and the kept verdict copies by `review record`, lane ledger lines by the `lanes` commands, the return length hook and the Stop hook, the baseline state by the baseline scripts. Session transcripts are written by Claude Code. The evidence guard refuses tool calls that change any of them. A subagent may read the ledgers but not change them: only the main session records a round or changes the lane ledger.
- **When a device cannot judge, it says so; it never goes silent.** What it does depends on what a wrong pass would cost:

| Device | When it cannot judge |
|---|---|
| Evidence guard | Refuses the call when it names a guarded place (the user's `~/.claude`, the exemption file, the round ledger and its kept copies, the baseline state); any other call goes on with one stderr line. A subagent call is refused whatever it names when the hook fails elsewhere or runs out of time |
| Agent gate | Refuses the call with `the Agent gate cannot judge this call:` and what broke. A call goes ahead unjudged only where the gate is off, or where the baseline state file does not exist |
| Review round count (part of the Agent gate) | An unreadable round ledger or verdict is a refusal. Outside a git repository the ledger has no place: the round is not counted and the call goes ahead with one notice |
| Order check (part of the Agent gate) | A command that cannot start, or that has not ended 300 seconds after the hook started, is a refusal. The hook is registered with a 360-second timeout, because Claude Code lets a call through when a PreToolUse hook itself times out |
| Context stop hook | Lets the stop go ahead with one stderr line |
| Lane check | Lets the stop go ahead and shows `[devenv] lane check error …` on every stop until it is fixed. A damaged ledger line or an unreadable marker is named in a notice, never read as empty |
| Lean hooks | A lean state file that cannot be read is `unknown`, not off; the hooks judge it as on, with a visible warning. The return length gate counts an agent whose definition cannot be read as able to write a file |
| Entry script in a gate | Exit 4 (engine not found) is a block; `--gate` turns every exit but 0 into 2, the code a PreToolUse hook blocks on |

- **The engine carries no project's own names.** The engine knows three path keys (`improve_root`, `artifacts_root`, `records_root`); a project names its other files in its own layer. The tier agent files are read from the bundle manifest at run time; the tier names written into the engine code are the second judgment lanes (`judge-xhigh`, `judge-med`, `judge-unit-max`). A test scans every file that would be published for names and paths that belong to one person or one project.
- **The engine default is complete without outside tools; an outside tool has a place in it, the user or the project turns it on, and the default is none.** `## cross-critic` has no default and the engine asks when it is unset; the `external-critic` point of the cycle is off until a layer turns it on; `/devenv:cross-verify` runs only when the user asks for it. A project may name the outside review tool as its second judgment (`lane: cross-critic` in `## second-judgment`): the cross-verify runner's stage 1 then answers each round (`--area <verdict folder>/.xv`, `--name <name>-judge`, later rounds `<name>-judge-r<N>`), `review record` takes that answer only as the runner's ledger holds it and only under the same cap, exemption and structure-review judgment as a judge lane's round, and when the runner gives no answer the engine falls back to no other lane.

## 4. Diagrams: Seven Views of the Same System

### 4.1 Layers and File Locations

```mermaid
flowchart TD
    subgraph PLUG["Plugin folder (CLAUDE_PLUGIN_ROOT)"]
        ENG["Engine defaults<br/>scripts/rules_layer.py · skills/*/SKILL.md"]
        BUN["Bundle<br/>baseline/manifest · baseline/files/ · claude-md-block.md"]
        HKS["hooks/hooks.json · scripts/ · bin/devenv-py"]
    end
    subgraph HOME["User folder ~/.claude"]
        UL["User layer<br/>devenv.local.md"]
        PLACED["Placed by the bundle<br/>rules/ · agents/ · commands/ · scripts/devenv_engine.py<br/>CLAUDE.md block"]
        STATE["state/ · handoffs/ · backups/ · logs/"]
    end
    subgraph PROJ["Project toplevel"]
        PL["Project layer<br/>.claude/devenv.local.md"]
        PH["Project hooks and gate tools<br/>.claude/settings.json"]
    end
    ENG -->|"overridden by"| UL
    UL -->|"overridden by"| PL
    BUN -->|"/devenv:setup, then SessionStart"| PLACED
    HKS -->|"write"| STATE
    PH -->|"call"| PLACED
```

- Solid arrows marked "overridden by" are the layer order: a later layer wins where it writes a value.
- The bundle is copied into `~/.claude` only after consent; a file you changed after that stays yours.
- Project hooks reach the engine only through the placed entry script `devenv_engine.py`.

### 4.2 Component Map

```mermaid
flowchart LR
    subgraph SKILLS["Skills (8)"]
        SH["handoff · resume-handoff"]
        SL["lean · lean-off"]
        SC["cycle · cross-verify"]
        SD["doctor"]
        SS["setup"]
    end
    subgraph HOOKS["Hook scripts (10)"]
        HR["hook_read"]
        HB["hook_bash"]
        HRT["hook_return"]
        HSS["hook_session_start"]
        HP["hook_prompt"]
        HC["hook_context"]
        HSA["hook_subagent_start"]
        HA["hook_agent"]
        HU["hook_usage"]
        HT["hook_tasks"]
    end
    subgraph SCRIPTS["Engine scripts"]
        ST["handoff_state · check_handoff · run_log"]
        DS["devenv_state"]
        RL["rules_layer"]
        LL["lane_ledger"]
        RE["review_exempt"]
        RR["review_rounds"]
        AD["agent_def"]
        BS["baseline_sync"]
        DR["doctor"]
        CC["cross_critic"]
        DC["dispatch_check"]
    end
    subgraph FILES["State files"]
        F1["handoffs/ files"]
        F2["state/lean-mode.json"]
        F3["state/lanes/"]
        F4["state/devenv-baseline.json"]
    end
    SH --> ST
    SL --> DS
    SC --> CC
    SC --> RE
    SD --> DR
    SS --> BS
    SS --> CC
    ST --> F1
    DS --> F2
    LL --> F3
    BS --> F4
    HSS --> BS
    HC --> LL
    HA --> AD
    HA --> RR
    HA --> RE
    HA --> DC
    DC --> RR
    DC --> RL
    SC --> RR
    HOOKS --> RL
```

- Skills call engine scripts through `bin/devenv-py` with the interpreter you named at install.
- Every hook reads its settings through `rules_layer`, except `hook_usage`, which reads no settings; `hook_tasks` reads only `task_rows` of `## lean-limits`. The Stop hook runs the lane check of `lane_ledger`.
- Each state file has its writer script; the evidence guard and the lean-off guard refuse tool calls that change the guarded ones.
- `dispatch_check` holds `dispatch order`, `close`, `merge`, `live record` and `audit`. It reads the round ledger and the layers (the `## grade-gates` and `## live-gate` lines among them). The Agent gate runs it through the `## dispatch-check` commands a layer lists (`dispatch order` is one), and loads it itself for the seal check (rule 5b) and the warning lines it hands on.

### 4.3 One Turn: Which Hook Looks at What

```mermaid
flowchart TD
    IN["User message"] --> P["UserPromptSubmit: hook_prompt<br/>lean on: full-answer keyword or question lifts the line cap<br/>a return notice or another agent's message is not read"]
    P --> T{"Tool call"}
    T -->|"Read, Write, Edit, Bash"| R["PreToolUse: hook_read<br/>lean: large Read<br/>always: lean-off guard, evidence guard, seven guarded sections, ledger changes from a subagent"]
    R --> B["PostToolUse Bash, Read: hook_bash<br/>lean: replace a large output with its head and a file path,<br/>a text a subagent wrote with its digest"]
    T -->|"TaskCreate, TaskUpdate"| TK["PreToolUse: hook_tasks<br/>lean: refuse a task subject over 80 characters,<br/>a new task at 12 rows"]
    TK --> T
    T -->|"Agent, Task"| A["PreToolUse: hook_agent<br/>delegation group chosen: model, effort, name, fork line, upgrade line"]
    A --> RV["Same hook: review round<br/>Verdict file line: verdict recorded, round within the cap or exempted"]
    RV --> OC["Same hook: order check<br/>Order file line: every dispatch-check command exits 0"]
    OC --> S["SubagentStart: hook_subagent_start<br/>lane marker, worker-rules for agents that omit CLAUDE.md"]
    S --> E["SubagentStop or SubagentHandback: hook_return<br/>lean: a reply over its line or character limit goes back once"]
    B --> T
    E --> T
    T -->|"turn ends"| ST["Stop: hook_context"]
    ST --> CX["Context check<br/>notice from 70 percent, block at the block level"]
    CX --> LC["Under the block level: evidence check and lane check<br/>waiting rows, unhandled returns (alone: a notice only), idle background run, end line hash and row count, hand-written table"]
    LC --> DONE["Turn ends or is blocked with the reason"]
```

- A diamond is a decision point; each box names the event, the script, and what it acts on.
- "lean" means the check acts only where lean mode is on; the evidence guard, what the Agent gate refuses and lets through, the worker rules and the Stop hook do not depend on lean mode. The Agent gate's note on the length of a call's prompt comes only where lean mode is on.
- The fork line is the prompt line a `fork` call (a subagent that inherits the session's conversation) must carry. The upgrade line is the line the upgrade tier's definition asks for.
- The three `hook_agent` boxes are one hook run: a refusal at any of them stops the call before the subagent starts. The review round step acts only on a prompt with a `Verdict file: <path>` line, the order check only on one with an `Order file: <absolute path>` line.
- A return notice or another agent's message that reopens the turn is not the user typing, so it never lifts the line cap.
- The SessionStart hook runs once before the first turn and is shown in 4.6.

### 4.4 Session Life: Hand Off Before Compaction

```mermaid
flowchart TD
    W["Session A works"] --> U{"Context usage at Stop"}
    U -->|"under warn"| W
    U -->|"warn up to block"| N["context N% notice, once per 10 points"]
    N --> W
    U -->|"block level"| BL["Stop blocked: run /devenv:handoff"]
    BL --> H["/devenv:handoff<br/>handoff_state.py, write the file, check_handoff.py"]
    W -->|"user hands over"| H
    H --> F["handoff file, history line, status file"]
    F --> RS["Session B: /devenv:resume-handoff"]
    RS --> HS["handoff_state.py --resume<br/>picks this project's newest file, prints continue"]
    HS --> C{"continue"}
    C -->|"yes: --c given, even with unrecorded lines"| GO["Brief, then run Exact Next Step"]
    C -->|"no"| WAIT["Brief, then wait for the user"]
```

- The block level is 94% by default, lowered to 2 points before Claude Code's auto-compaction point when that comes earlier; at most 2 blocks per fill cycle, which ends at a stop that reads usage under the `warn` level (after `/compact` or `/clear`).
- Only the argument (`--c`, `--continue`) can make `continue: yes`; a sentence in the handoff body never does.
- Messages the user sent after `/handoff` started and that the file does not quote, or work done after it that the file does not hold, turn `continue` to no only without a continue argument; with one, `continue` stays `yes (<token>)` and the resume handles those lines first.

### 4.5 Lane Life: Every Waiting Row Carries Evidence

```mermaid
flowchart TD
    REQ["Work to dispatch"] --> Q{"Dispatch now?"}
    Q -->|"yes"| AG["Agent call passes the Agent gate"]
    AG --> RUN["Running lane<br/>SubagentStart marker, meta file in the session folder"]
    RUN -->|"background lane"| WA["lanes watch<br/>waits for its return"]
    WA --> RET
    RUN --> RET["Returned<br/>reply within the return length"]
    RET --> HAN["lanes done: return handled"]
    RET -->|"not the end, will be woken again"| PEN["lanes pending with a note<br/>counts as running again"]
    PEN --> RUN
    Q -->|"not yet"| ADD["lanes add with a blocker and evidence"]
    ADD --> J{"Blocker holds at Stop?"}
    J -->|"yes"| TAB["Row stays in the lanes table"]
    TAB --> J
    J -->|"no"| BLK["Stop blocked: dispatch, defer with new evidence, or drop"]
    BLK --> Q
    RET -->|"not handled, the only problem at Stop"| ALONE["Stop passes<br/>one notice line on the user's screen"]
    RET -->|"not handled, no record, beside another problem at Stop"| BLK2["Stop blocked: lanes done or lanes baseline"]
    BLK2 --> HAN
    RET -->|"recorded by the return length hook, beside another problem at Stop"| SHW["Stop blocked: the block shows its head once<br/>and writes a shown record"]
    SHW --> PASS["Return handled without a mark<br/>it does not block the next Stop"]
    TAB --> FT["Report shows the lanes table output<br/>end line with rows R and the ledger hash"]
    FT --> K{"Latest end line current at Stop?"}
    K -->|"yes"| FIN["Turn may end"]
    K -->|"no, or a table with no end line"| BLK3["Stop blocked: show the current lanes table"]
```

- The eight blocker kinds are `lane`, `files`, `user`, `busy`, `declared`, `capacity`, `run` and `none`; the main session being busy is not one of them. `capacity` holds while the running background lanes reach `max-running` (10): at a stop they are the running `subagent` entries of the stop input's `background_tasks`.
- Running and returned lanes come from the session folder; only waiting rows are added by hand. A lane that this session's ledger names by agent id is also read from the project's other session folders, so a lane that outlived a session change is still judged.
- `lanes pending` marks a return that is not the end: the lane waits for its own background work and will be woken again. Until it returns again it holds blockers like a running lane and is no return to handle. A lane that rests while the other lane of its loop runs (section 4.7) is read the same way without a mark. `lanes watch` waits for a background lane to return, and for the lanes of a loop until the loop ends or stops; run it in the background.
- The end line reads `remaining N min · done by HH:MM · rows R · ledger <hash>`. When no open row has an expected duration, it reads `remaining ? min · done by ?`.
- A remaining-work table is a table whose header has both the state column and the blocker column. Without the ledger's end line right under it, it blocks even in a session that never started a subagent; so does an end line whose `rows R` differs from the rows above it. A `hand-footer` phrase marks the words your own report rule uses as an end line, and `label-<column>` and `label-<value>` rename the table's columns and values; the stop reads both the engine word and the label.
- The Stop hook blocks at most three times per turn and then lets the turn end with the unresolved names shown.

### 4.6 Install and Update: Nothing Is Written Without Consent

```mermaid
flowchart TD
    I1["claude plugin marketplace add"] --> I2["claude plugin install with the python option"]
    I2 --> I3["New session: /devenv:doctor, last line fail=0"]
    I3 --> S1["/devenv:setup: five questions"]
    S1 --> S2["Dry-run with your answers"]
    S2 --> S3{"Existing files or overlapping lines?"}
    S3 -->|"yes"| S4["One question each: take, choose, or keep"]
    S3 -->|"no"| S5["Apply after your yes, consent recorded"]
    S4 --> S5
    S5 --> U1["Later: marketplace update, plugin update, restart"]
    U1 --> U2{"SessionStart: version changed?"}
    U2 -->|"no conflict"| U3["Backup, write, one line names the files"]
    U2 -->|"a conflict is open"| U4["Nothing written, one line points at /devenv:setup"]
    U3 --> I3
    U4 --> S1
```

- The five questions are the delegation group, the main-session group, the `CLAUDE.md` block sections, the cross critic, and the second judgment lane.
- What the engine itself relies on (the `/lean` link command, the context stop rule, the entry script, the user rules file when missing) is installed without a question once you consent.
- A file you changed, or one that existed before without a record, is a conflict and is overwritten only when you pick it in `/devenv:setup`.

### 4.7 Review Rounds: Each Verdict Is Counted Before the Next Review

```mermaid
flowchart TD
    D["Review call with a Verdict file line"] --> G1{"A verdict at that path without a ledger row?"}
    G1 -->|"yes"| R1["Refused: record that verdict first"]
    R1 --> REC
    G1 -->|"no"| G2{"Next round within the cap, or its one confirmation round?"}
    G2 -->|"yes"| RUN["Reviewer runs and writes the verdict file"]
    G2 -->|"no"| X{"exempt-check: the user's yes for this round?"}
    X -->|"exit 0"| RUN
    X -->|"any other exit"| R2["Refused: ask the user, exempt-record the answer"]
    R2 --> D
    RUN --> REC["review record<br/>reads H n · M n · L n, writes one row, keeps a copy"]
    REC --> NX{"Next step printed"}
    NX -->|"H 0"| P["Proceed"]
    NX -->|"H above 0, rounds left"| FIX["Fix pass, then the next round"]
    FIX --> D
    NX -->|"H above 0, in the round that reaches the cap"| CONF["One confirmation round: it checks only that the findings are closed"]
    CONF --> D
    NX -->|"H above 0, past the cap"| ASK["Not closed: one more round needs the user's yes"]
    ASK --> R2
```

- The round key is the verdict file's name without `.md` and without a `-verdict` ending: `plan-review-verdict.md` is `plan-review`. The round is the number of rows with that key plus one.
- `review record` reads `H n · M n · L n` from the verdict's second line (the count of findings per severity; an H finding blocks the next step), writes one row to `<improve_root>/state/review-rounds.tsv`, and keeps a copy under `<improve_root>/state/review-archive/`. The same verdict recorded twice is one round. An H finding is one `{H, …}` line with an evidence field (`regress:`, `class:` with `origin:`, or `quote:`): the return gate can send a review lane back once when its verdict file's H lines lack a field or are not as many as line 2's H, giving the line numbers, and `review record` writes line 2 as it is, so an H left without a field stays H. A confirm round answers whether the fixed list of earlier H is closed.
- The cap is `rounds:` of `## review-rounds`, 1 to 10, 1 by default. The user layer may set another cap for one repository with the line `<absolute path>: rounds <n>`; other repositories keep theirs. When the round that reaches the cap is recorded with H above 0, the next round is its one confirmation round: it checks only that those findings are closed, is not counted against the cap and needs no exemption. If H remains after it, the unit is not closed (the `verdict` closure row expects H 0), and another round needs the user's yes. Past the cap, the Agent gate runs `exempt-check --require-key-in-question` for the next round. Only an answer in a question dialog whose question names the key and the round counts, and the yes is the fixed label `Run round <N> once`. `/devenv:cycle` asks that question and writes the row.
- Only the main session records a round: `review record` from a subagent is refused, and the ledger and its kept copies are evidence. Outside a git repository the round is not counted.
- In a unit the main session starts as a loop, the review lane and the implementation lane pass findings and fixes to each other directly, and the main session takes the one last return and records the rounds; whether this becomes the default procedure is decided after five units are measured. A lane that rests while the other one runs is not finished, and the engine reads that rest as `pending`, not as a return. When both lanes rest and the last return did not come, the Stop hook blocks the main session once with both agent ids, since nothing else would wake the loop. After the last return `lanes settle` records every round in order and marks both lanes. One judgment from outside the loop still follows it; the engine does not check this beyond the verdict paths the grade asks for. The round cap does not hold a reviewer woken again by SendMessage (section 7). `pair start` writes the two lanes' texts and calls for a loop, and `next` says where the unit stands (reference, "The Loop of Two Lanes").
- Three verdicts with H above 0 of one unit (a key without its `-goal`, `-judge` or `-structure` ending) since its last structure verdict require a structure review: until that verdict is recorded and the chosen option is written in `main-<unit>.md` (from the second structure review on, with the user's decision too), no order, review round or exemption of the unit goes ahead. The user's answer in a question dialog can open the unit, unless the project layer turns that way off.

## 5. Components: Eight Skills, Twelve Hook Registrations, One Bundle, and State Files

### 5.1 Skills

| Skill | Who runs it | Purpose | When to use it |
|---|---|---|---|
| `/devenv:handoff` | The user or the model | Writes one checked handoff file, never stopping running work | Before handing the session over, or when the context stop hook asks |
| `/devenv:resume-handoff [--c]` | The user or the model | Reads this project's newest handoff, checks running work, briefs, then waits or continues | At the start of the next session |
| `/devenv:lean` · `session` · `status` | The user or the model | Turns lean mode (on by default) back on for this project, or on for this session in a project that is off, or reports its state | Where the user turned lean mode off and wants it back |
| `/devenv:lean-off` | The user only, by typing it | Turns lean mode off for this project and records the off (`on: false`) | When lean mode should stop; the model cannot call it |
| `/devenv:cycle <task>` | The user only | Runs the default cycle: plan, one critic lane, a revision, execution, one adversarial verify pass. Its points, including `grading` and `external-critic`, are the cycle's own: its `grading` is not the grade ① to ④ of an order, and its `external-critic` is the cycle's place for an outside critic | For a task that should go through plan, review and verification |
| `/devenv:cross-verify` | On the user's request | Has two reviewers on different tools judge a target on their own, answer each other, and agree on one text | When a design document or a code change needs two independent judgements |
| `/devenv:doctor` | The user only | Checks the install, switches developer mode, or creates the project rules file | After install, after an update, and when something does not act |
| `/devenv:setup` · `decline` | The user only | Sets up this machine's `~/.claude`: reviews and applies the baseline after your consent, or records a no for this version. It asks nothing about a project | Once after install, and when a conflict or a new group needs your answer |

Full table: [Skills](reference.md#skills).

### 5.2 Hooks

| Event (matcher) | Script | Looks at | Blocks or changes | Where it is turned off |
|---|---|---|---|---|
| UserPromptSubmit | `hook_prompt.py` | The user's message, pasted text left out; a return notice or another agent's message that reopens the turn is not read | Adds a note that lifts the report line cap for the turn; marks a turn that asks for a whole text | Lean mode off |
| SessionStart | `hook_session_start.py` | Start load of instruction files, lean state, baseline version, `## priority`, `## project-off` | Writes conflict-free baseline updates; adds notices | Not turned off; it blocks nothing |
| PreToolUse (Read, Write, Edit, Bash) | `hook_read.py` | File paths and command text | Large Read (lean). Always: lean-off by the model, changes to evidence (links and permission changes included), changes to the seven guarded user-layer sections, `lanes` change commands and `review record` from a subagent, and the other refusals of section 7 | Lean parts: lean mode off. The always parts cannot be turned off |
| PreToolUse (Agent, Task, SendMessage), `timeout` 360 seconds | `hook_agent.py` | `subagent_type`, `model`, `effort`, `name`, the definition pins, the prompt's `Verdict file:` and `Order file:` lines, the recipient of a message | A call without `model` or `effort` or with values other than the pins; a name or fork that breaks its rule; a missing upgrade line; an unrecorded verdict or a round past the cap without its exemption; an order whose check fails; a second judgment on the wrong lane; a call it cannot judge; a message of the main session to a lane whose unit needs a structure review | `## project-off` `agent-gate`, or the delegation group not chosen |
| PreToolUse (SubagentHandback) | `hook_return.py handback` | The subagent's report, and whether its type's definition lists a tool that writes files | A report over `return_lines` (30) or `return_chars` (2,500), one without a check mark where the definition asks for one, or a pointer reply over 8 lines or 1,200 characters or naming no file; once per agent | Lean mode off |
| PostToolUse (Bash, Read) | `hook_bash.py` | Bash output size; the size of a text a subagent wrote that a Read or a `cat` opened; the size of a Bash output of a command that names one | Replaces output over 16 KiB or 200 lines with its first 40 lines and a file path, and such a text over 30 lines or 2,500 characters with a digest that carries its line numbers (a part of it is cut at 100 lines or 6,000 characters); a stdout over 4,000 characters of a command that names one among other words keeps its start and its end within 3,000 characters and names the lines between | Lean mode off |
| Stop | `hook_context.py` | Context usage, the lane ledger, the session folder, the stop input's `background_tasks`, the turn's remaining-work table and its end line, the evidence files | The end of a turn at the block level; under it, while a lane problem other than unhandled returns alone or an idle background run stands, and once per turn after an evidence file changed | `## context-guard` `off: true`; `## lane-ledger` `off: true` or `## project-off` `lane-check`, `lane-idle` (user layer). The evidence check has no switch |
| SubagentStop | `hook_return.py stop` | The subagent's last reply, its verdict file, and whether its type can write files | The same replies as the handback row, a saved reply that is neither a pointer nor a peer handoff turn's and is over 1,200 characters from a type whose definition sets `devenv-return-core: 1200`, and a verdict-file reply whose H lines lack an evidence field or are not as many as its H count; sent back once. A type with no tool that writes files is asked to shorten only | Lean mode off |
| SubagentStart | `hook_subagent_start.py` | The agent type and both `## worker-rules` sections | Blocks nothing; adds worker rules to agents whose definition sets omitClaudeMd and leaves a lane marker | `project: off` in the user layer drops the project part |
| UserPromptExpansion, PreToolUse (Skill) | `hook_usage.py` | The name of the skill the user typed or the model called | Blocks and changes nothing; in developer mode, one usage line per call of a devenv skill | Developer mode off, or `DEVENV_USAGE_LOG=off` |
| PreToolUse (TaskCreate, TaskUpdate), `timeout` 10 seconds | `hook_tasks.py` | The length of the task's `subject`; for a `TaskCreate` of the main session, the rows of the task list, counted in the main transcript | A call whose subject is over 80 characters, from the main session or a subagent; the same call with a shorter subject passes. A `TaskCreate` of the main session while the list holds `task_rows` rows (12) or more; the same call passes once rows are off the list | Lean mode off; `task_rows` up to 48 |

Details: [What the Hooks Enforce](reference.md#what-the-hooks-enforce).

### 5.3 What the Bundle Places

| Kind | Items | Placed at | Installed |
|---|---|---|---|
| Link command | `/lean` | `~/.claude/commands/` | Always |
| Rule for the context stop | `context-stop-handoff.md` | `~/.claude/rules/` | Always |
| Fixed entry script | `devenv_engine.py` | `~/.claude/scripts/` | Always |
| User rules file | `devenv.local.md` with the handoff additions and `## doctor-settings` | `~/.claude/` | Always, only when missing, never tracked |
| Delegation group | Ten tier agent definitions (one exploration, three implementation, two review, four adjudication tiers), `subagent-model-routing.md`, `main-session-scope.md`, the default lane table `devenv_lanes.txt`, three block items | `~/.claude/agents/`, `~/.claude/rules/`, `~/.claude/scripts/`, the block | When chosen; also turns on the Agent gate |
| Main-session group | `parallel-first-main-role.md`, `user-input-visibility.md` | `~/.claude/rules/` | When chosen |
| `CLAUDE.md` block | 49 items in 10 sections, between the `DEVENV:START` and `DEVENV:END` markers | `~/.claude/CLAUDE.md` | Only the sections and items you choose |
| Cross critic quota script | One script for the outside review tool the cross critic may name | `~/.claude/scripts/` | Only with that tool chosen |

Details: [Baseline](reference.md#baseline).

### 5.4 State Files

| Where | What | Written by |
|---|---|---|
| `<main worktree>/.devenv-handoff/` (outside git `~/.claude/handoffs/`) | Handoff files, history lines, saved results | `/devenv:handoff` |
| `~/.claude/handoffs/.state/` | Status files and developer-mode logs | `handoff_state.py`, the run log and event scripts |
| `~/.claude/state/lean-mode.json` · `devenv-dev.json` | Lean mode per project or session, developer mode | `devenv_state.py` |
| `~/.claude/state/usage/<YYYY-MM>.jsonl` | The usage record of developer mode: one line per engine script run (`improve_find.py` leaves none), per devenv skill call and per call the Agent gate, the return gate and the Stop hook judge, with the reason codes of a refusal | `usage_log.py`, `hook_usage.py`, `hook_agent.py`, `hook_return.py`, `hook_context.py` |
| `~/.claude/state/lanes/` | The lane ledger, subagent start markers, block counts | `lane_ledger.py`, the SubagentStart hook, the Stop hook, the return length hook |
| `~/.claude/state/returns/` | Each subagent return in full, secrets masked | `hook_return.py` |
| `~/.claude/state/evidence-seal/` | Fingerprints of a session's evidence files | The SessionStart and Stop hooks |
| `~/.claude/state/context-guard/` | The context stop's block counts | `hook_context.py` |
| `~/.claude/state/lane-files/` | The paths of the `.md` and `.txt` files subagents wrote, one file per day, kept 14 days | `hook_read.py` |
| `~/.claude/state/report-turn/` · `read-plan/` | Report turn and whole-text turn markers, and resume read plans | `hook_prompt.py` · `handoff_state.py` |
| `~/.claude/state/agent-naming-off/` | One marker per session that has seen the notice that the naming rule holds no call | `hook_agent.py` |
| `<improve_root>/state/dispatch-seal/` | Order seals, closed markers, failed close records, run rows a close kept, merge records, live results with a copy of each result file | `dispatch order`, `dispatch close`, `dispatch merge`, `dispatch live record` |
| `<improve_root>/state/review-running.tsv` · `lane-units.tsv` | Reserved review rounds, and the unit of each named lane | The Agent gate |
| `~/.claude/state/devenv-baseline.json` | Applied version, consent, chosen groups and items, file hashes; where `CLAUDE_CONFIG_DIR` moves the configuration folder, the copy folder and the hashes of the copies (`copies`, and `old_copies` after a change of folder) | `baseline_sync.py` |
| `~/.claude/backups/devenv-baseline/` | Copies of files a baseline run overwrote | `baseline_sync.py` |
| `<improve_root>/state/review-exemptions.tsv` | Review round exemption rows | `exempt-record` |
| `<improve_root>/state/review-rounds.tsv` · `review-archive/` | The review round ledger, one row per recorded verdict, and a kept copy of each verdict | `review record` |
| `~/.claude/state/agent-gate-off/` | One marker per session that has seen the notice that the Agent gate is off in a repository | `hook_agent.py` |
| `<plugin data>/bash-out/` | Full Bash outputs that were replaced | `hook_bash.py` |
| `<plugin data>/handback/` | One empty marker per subagent whose report was sent back once | `hook_return.py` |

More detail: [Files Created at Run Time](reference.md#files-created-at-run-time).

## 6. Procedures: Commands in the Order You Run Them

### 6.1 First Install

1. Add the marketplace:

   ```sh
   claude plugin marketplace add ai-dev-methodologies/devenv
   ```

2. Install with the stable absolute path of a Python 3.10 or later interpreter. An interpreter inside a virtual environment stops working when that environment is recreated:

   ```sh
   claude plugin install devenv@devenv --scope user --config python=/path/to/python3
   ```

3. Start a new session and run `/devenv:doctor`. The last line must show `fail=0`.

macOS and Linux are supported; Windows is not, because `bin/devenv-py` is a POSIX shell script. Details: [Install](reference.md#install).

### 6.2 Setup: What You Choose and What It Changes

Setup has two parts. `/devenv:setup` sets up this machine once, and the project's own choices are the six groups below. Run `/devenv:setup` in a session. It asks five questions, each with its recommendation:

| Question | Recommended | What a yes changes |
|---|---|---|
| 1. Delegation | Yes | Places the ten tier agent definitions and the routing rules, adds three block items, and turns on the Agent gate for every session |
| 2. Main session | Yes | Places the work order rule and the user-input visibility rule |
| 3. Block sections | Operating rules, Git hygiene, Coding guidelines | Writes the chosen items into the marked block of `~/.claude/CLAUDE.md`; with nothing chosen, `CLAUDE.md` is never opened |
| 4. Cross critic | The one you already use, else none | Saves the tool, model and effort in `## cross-critic` of the user layer; `none` means no cross critic |
| 5. Second judgment lane | The engine default lane | Writes nothing; another lane is shown as two lines for the project's own `.claude/devenv.local.md`, which setup never edits |

Then the dry-run shows each write. Existing files and lines outside the block that say the same as a chosen item are asked about only when there are any. Nothing is written before your yes. `/devenv:setup decline` records a no for this version.

A project chooses in six groups. Each point has a line for what happens when it is left alone, and the grade table itself is fixed by the engine, so it is not a choice:

| Group | Where the choice is made today | When it is left alone |
|---|---|---|
| 1. Grade | `## grade-gates` of the project layer: the paths that are gates, which raise an order to ④ | No path is a gate, so ④ comes only when the main session raises the grade |
| 2. Lanes | `## lanes` (project layer) for the agent type of each role, over the engine's default table; `## second-judgment` (project layer) for the second judgment lane; `rounds:` of `## review-rounds` (the user layer sets it, for every repository or with `<absolute path>: rounds <n>` for one, and the project layer only lowers it) | The engine's default table of role lanes and its default second judgment lane; one review round and one confirmation round |
| 3. Outside tools | `## cross-critic` (user layer, question 4), `external-critic` of the cycle, `## cross-verify` (user layer), `lane: cross-critic` of `## second-judgment` (project layer) | None: no outside tool runs in any procedure |
| 4. Verification | `## dispatch-check` commands of either layer, which add a check to each dispatch that names an order file; the `run` rows of an order for the project's own tests; `## live-gate` of the project layer: the paths whose orders close only with a green live result | No added check beyond the engine's closure rows |
| 5. Record | `## paths` (`records_root`, `.claude/reports` by default) and `/devenv:lean` with its `## lean-limits`; the handoff folder has no setting | Records under `.claude/reports`, the fixed handoff folder, lean mode on |
| 6. Switching off | `## project-off` of the user layer, per repository, for a repository that has its own gates | Nothing is switched off |

No command shows these groups together and asks. The project layer is written by hand from the sample `/devenv:doctor init-project` creates (6.5), and what loosens a guard (a higher round cap, `## project-off`) is written in the user layer only. `devenv_engine.py points <toplevel>` shows every override point with the answer its reader gives, whether each layer holds a section for it that it reads, and what happens when it is left alone; it does not say which layer a value came from, and nothing asks for a value or writes one.

### 6.3 Daily Use

1. Lean mode is on by default; each session start shows `lean-mode: on (default)` with the limits. Turn it off for a project with `/devenv:lean-off`, back on with `/devenv:lean` (this project) or `/devenv:lean session` (this session). Check it with `/devenv:lean status`.
2. Dispatch work to subagents. With the delegation group, every Agent call follows the gate's rules:
   - It names `model` and `effort`, matching the type's pins.
   - A `name` goes only on a type that pins both, as `<task>-<model>-<effort>` with the pinned values.
   - A `fork` call carries the prompt line `FORK_REASON: conversation-context`.
   - A type whose definition sets `devenv-requires-line: <label>` needs one prompt line `<label>: <number>`; the bundle sets it on its upgrade tier with the label `Upgrade basis`. The order line has a key of its own, `devenv-requires-order-line` (step 3).
3. Where a layer holds `## dispatch-check` commands, put one line `Order file: <absolute path>` in the prompt. A type whose definition sets `devenv-requires-order-line: Order file` (the bundle's three implementation tiers) is refused there without it, and a subagent's call that carries it is refused. The gate runs every command with that path as the last argument and refuses the call on any exit but 0; fix the order and call again.
4. Give each review call one line `Verdict file: <path>`. When the verdict is back, record it before the next review with the same file. `<python>` is the interpreter named at install:

   ```sh
   <python> ~/.claude/scripts/devenv_engine.py review record <dir> <verdict file>
   ```

   It prints the next step: proceed, a fix pass and the next round, or the cap. Past the cap, one more round needs the user's yes; `/devenv:cycle` asks for it and records it with `exempt-record`.
5. Put each waiting row into the lane ledger with its blocker and evidence:

   ```sh
   <python> ~/.claude/scripts/devenv_engine.py lanes add <name> --blocker <kind> --evidence <text>
   ```

6. Show the remaining-work table from the ledger, not by hand:

   ```sh
   <python> ~/.claude/scripts/devenv_engine.py lanes table
   ```

7. After you handle a returned lane, mark it. `lanes settle` records its review verdict (step 4), marks the lane and names the waiting rows that waited on it, in one command. Without `--verdict` it takes the verdict file the lane's prompt names when that file is there, and for a lane of a loop it settles the whole loop. A return that is not the end (the lane waits for its own background work) is marked `pending` with a note instead. To wait for a background lane, run `lanes watch` in the background:

   ```sh
   <python> ~/.claude/scripts/devenv_engine.py lanes settle <agent id> [--verdict <verdict file>]
   <python> ~/.claude/scripts/devenv_engine.py lanes done <agent id>
   <python> ~/.claude/scripts/devenv_engine.py lanes pending <agent id> --note <why>
   <python> ~/.claude/scripts/devenv_engine.py lanes watch
   ```

8. When the Stop hook blocks the end of a turn, read the reason. It names each problem and a command that runs as written: dispatch the row, `lanes defer` it with evidence that holds, `lanes drop` it, or `lanes done` the return. A return alone does not block; it is named beside another problem. A return the return length hook recorded needs no mark: once a block has shown its head, it counts as handled from the next stop on; a return without a record still needs `lanes done`. When it blocks for context, run `/devenv:handoff`.

When the Stop hook blocks a table you wrote by hand:

- Replace the table with the `lanes table` output. A table whose header has both the state and the blocker column needs the ledger's current end line right under it, with the same row count.
- If your own report rule uses other words for the end line, add them as `hand-footer: <phrase>` in `## lane-ledger`.
- A quoted end line outside a code block is read as a table. Put the quote in a code block.
- A sentence in prose such as `remaining time 20 min, done by 15:10` is not an end line and is not judged.

Details: [Lane Ledger](reference.md#lane-ledger), [Review Rounds](reference.md#review-rounds), [Order Check](reference.md#order-check), [Work Order](reference.md#work-order).

### 6.4 Handing a Session Over

1. In session A, run `/devenv:handoff`. It reports the file path and whether it is `Resume: ready`. In a git repository it writes into `<main worktree>/.devenv-handoff/`, which git must ignore (add `.devenv-handoff/` to `.gitignore`), and writes nothing while git does not; outside git it writes into `~/.claude/handoffs/`.
2. Answer anything the session asks while it writes. Each message you send after `/handoff` starts must be quoted in the file's `## After Handoff`; when the checker can read this session's transcript, it fails the file otherwise.
3. In session B, in the same project, run `/devenv:resume-handoff` to brief and wait, or `/devenv:resume-handoff --c` to continue with `Exact Next Step` after the briefing.

Call the skills by their plugin names, `/devenv:handoff` and `/devenv:resume-handoff`: the after-handoff and before-handoff gates read both the `/handoff` and the `/devenv:handoff` input in the transcript as a handoff call. The only link command is `/lean`. Details: [Handoff and Resume](reference.md#handoff-and-resume).

### 6.5 Fitting a Project

A project's setup is the six groups of 6.2, written by hand as `## <id>` sections. Only the listed points count, and the project layer may change them only as the table below says.

1. Create the project rules file. `/devenv:doctor init-project` writes it with every point as a sample heading.
2. Put `.claude/devenv.local.md` in `.gitignore`. The doctor line `rules-ignored` warns until git ignores it.
3. Write only the override points the project needs, each as a `## <id>` section.

| The project layer can change | The project layer cannot change |
|---|---|
| The four handoff points (`runner-completion`, `state-files`, `forbidden-writes`, `values`) | `## context-guard`, `## project-off`, `## lean-full-keywords`, `## doctor-settings`, `## cross-critic` |
| The 14 cycle points, `lane-ledger` stricter only | `off: true` of `## lane-ledger`, or a value that loosens it |
| `lean-limits`, up to 4 times each default | Any section outside the listed points |
| `paths`, `worker-rules`, `priority`, `premise`, `second-judgment`, `grade-gates`, `live-gate`, `lanes` | The rule that every Agent call names a model and an effort |
| `rounds:` of `review-rounds` (lower only) and `dispatch-check` (commands added) | A higher round cap, or dropping a user-layer `dispatch-check` command |

Details: [Which Points the Project Layer Overrides](reference.md#which-points-the-project-layer-overrides).

### 6.6 Repositories with Their Own Gates

A repository that still runs its own Agent gate or lane check turns the engine's device off for that repository only, in the user layer:

```
## project-off
/abs/path/of/main-worktree: agent-gate, lane-check
```

- `agent-gate` turns off every check of the Agent gate there, the review round count and the order check included. `lane-check` turns off the Stop hook's lane check; the `lanes` commands and the SubagentStart markers keep working. `lane-idle` turns off only the idle check inside the lane check.
- The evidence guard and the seven guarded sections stay on. Nothing else can be turned off here.
- A switched-off device is never silent. The session start shows `[devenv] project-off: <devices> off for this repository`. Every stop there shows a lane-check notice while the lane check is off. The first Agent call the gate skips in a session shows one notice, and a marker under `~/.claude/state/agent-gate-off/` remembers it for the session. `/devenv:doctor` lists the repositories on its `project-off` line.

A project hook or gate tool calls the engine through the fixed entry script, never through the plugin folder:

```sh
<python> ~/.claude/scripts/devenv_engine.py --gate <command> [arguments...]
```

- The commands are a closed list: `paths`, `second-judgment`, `lanes-for`, `priority`, `points`, `exempt-record`, `exempt-check`, `agent-def`, `records`, `lanes`, `review`, `dispatch`, `publish-check`, `next`, `pair`.
- `--gate` keeps exit 0 and turns every other exit into 2, which a PreToolUse hook reads as a block. Exit 4 (engine not found) is always a block in a gate.
- A hook that needs another pass code (`agent-def` exit 1, no definition) calls without `--gate` and folds the codes itself.
- A Stop hook does not use `--gate`, and it passes on exit 4 with a message to the user: blocking there would block every turn end.

A repository may also leave the engine's device on beside its own gate: each call is then judged by both. The engine reserves the round when its own gate passes, whatever another gate answers. A reservation left by a call another gate or the user refused does not block the next call of the same round when the session record shows that the call failed and no lane of it exists: the next call of the key lets it go. Where the record cannot show that, the reservation still holds the key while no verdict is written: for an hour, and past the round cap until the user deletes the running rounds file.

To move onto the engine's device, remove the repository's line from `## project-off` and the repository's own hook in the same step. Details: [project-off](reference.md#project-off), [Calling the Engine from Hooks](reference.md#calling-the-engine-from-hooks), [Moving From Your Own Lane Tool](reference.md#moving-from-your-own-lane-tool).

### 6.7 Updating and Diagnosing

1. Fetch the marketplace again, then update the plugin:

   ```sh
   claude plugin marketplace update devenv
   claude plugin update devenv@devenv
   ```

2. Restart Claude Code. The first session start applies the conflict-free baseline writes and names them in one line, or points at `/devenv:setup` when a conflict is open.
3. Run `/devenv:doctor`. Each line reads `DOCTOR <id> PASS|WARN|FAIL|SKIP <evidence>`; the last line must show `fail=0`.

| Doctor lines | What a PASS proves |
|---|---|
| Static lines | The files and values on this machine, as the doctor read them |
| `replay-*` | The registered command line, the interpreter and the script act correctly on test inputs, in a temporary folder |
| `live-*` | Claude Code really fired that hook in this version, recorded while developer mode was on |

Details: [Reading the Doctor Output](reference.md#reading-the-doctor-output).

`improve_find.py` counts from the session records of a window where the hooks stopped a session and asks the present hook again about refused calls; it prints kinds and counts, never a text of a record ([Counting Where Hooks Stopped Sessions](reference.md#counting-where-hooks-stopped-sessions)). Its limit: an answer asked again is the present state's answer, so a call that passes now is no proof that anything got better.

### 6.8 Turning Off and Removing

| To turn off | How |
|---|---|
| Lean mode | Type `/devenv:lean-off` |
| The context stop | `off: true` in `## context-guard` of the user layer, edited by hand |
| The lane check | `off: true` in `## lane-ledger` of the user layer, or `lane-check` in `## project-off` for one repository |
| The Agent gate, its review round count and order check included | `agent-gate` in `## project-off` for one repository |
| Worker rules from a project | `project: off` in `## worker-rules` of the user layer |
| One baseline file | `- file: <path under ~/.claude>` under `## baseline-skip` of the user layer; the evidence check then blocks only when that file changes during the session |

To remove the plugin, run these in order:

```sh
claude plugin disable devenv@devenv
claude plugin uninstall devenv@devenv --keep-data
claude plugin marketplace remove devenv
```

The files under `~/.claude/state/` and `~/.claude/handoffs/`, and the baseline files and block placed under `~/.claude/`, stay. Remove them by hand; the backup folder holds earlier contents. Details: [Update and Remove](reference.md#update-and-remove).

### 6.9 From Order to Close

One unit of delegated work flows through the stages below in this order, and a different script judges each stage. This section gives the order of the stages and who does what in each; arguments, exit codes and every check are in the reference sections it links. The line starts at the user's request, which the main session turns into a write list by hand.

| Stage | The engine makes or checks | The main session decides | Built now |
|---|---|---|---|
| Grade | A grade and its reason from the paths of the write list | Whether to raise it; to lower it, a reason line | `dispatch order` proposes it and refuses a lower header grade without the reason. Not built: a grade from the request itself |
| Procedure | The lanes of that grade (type, model, effort), the number of reviews, the second lane, the place of a chosen outside tool, the closure rows | Whether there is a reason to change that structure | `dispatch plan` prints the steps of an implementation order's grade (role words, the confirming rounds, the second-judgment lane the project names) and the lane of each role that `lanes-for` reads from the bundle's default table and the project's `## lanes`; the tier agent definitions pin the model and effort of each lane, and the engine checks the verdict paths a grade needs and the goal review before an implementation at ③ and ④. A project that names the outside review tool as its second judgment gets it at ④ (the runner's stage 1, recorded from the runner's ledger). Not built: the place of a chosen outside tool in the other steps |
| Order | The frame of the order (header lines, write list frame, closure rows, return format) and the seal | The goal, the decisions and the context (three results chosen from the registry) | `dispatch plan` writes the frame of an implementation order and checks it before it writes it; `dispatch order` checks the format, refuses a placeholder left, and seals. Not built: the frame of an order at another stage |
| Run | The check of each lane call (model, effort, name, order line, seal) and a guide for resuming a lane that was cut | Whether to move a lane up a tier | The Agent gate, once the delegation group is chosen in `/devenv:setup`; the upgrade basis line is checked on a call of the type that asks for it. `next` names the lane an order still waits for and how to wake it. Not built: a record of work sent to a lane by message, so a fix sent that way is seen only while its lane runs in this session. Moving up one tier at a time is a sentence in the routing rule |
| Return | The saved return, the verdict copied into the round ledger with its round, the lane marked as handled | Reading the return and judging its cause | The return is saved in every project (the length check acts only while lean mode is on) with provider token forms and private key parts masked, and `review record --from-file` copies a saved return. The return length hook records each return it takes, and a Stop hook block for another reason shows its head once and then counts it as handled. By hand: the main session types `lanes settle`, which records the verdict (every round of a loop) and marks the lane in one command and which the Stop hook's notice and `lanes check` fill in, or `review record`, and `lanes done` for a return without a record |
| Verify | The tests the change touches, a comparison of the changes with the write list, a mutation sample, a call to a chosen outside judge | Whether to accept an H, and whether to go on to the next stage | Where the tree holds `scripts/test_runner.py`, `dispatch plan` picks the C1 test files from the write list. `dispatch close` reruns the `run`, `grep0` and `files0` rows and compares what changed since the seal; `scripts/test_runner.py --only` runs named test files, and `--changed <base commit>`, run by hand, those that reach what changed since that commit; `/devenv:cross-verify` has a Claude reviewer and one outside reviewer judge on their own when the user asks. Not built: an engine step that chooses the tests from the changes actually made, the mutation sample, the brief for an outside judge |
| Record | A registry row and the closed marker | One line of summary | `records add` and `records debt`; a Completed row of a sealed order is refused until the closed marker exists, and while a later close of it has not passed |
| Merge | The merge and its record | Whether to merge | `dispatch merge` for a closed order with one branch and no conflict; the rest goes through `--sorted` |

The steps below are the commands of the built stages in the order you run them.

1. **Grade and order.** For an implementation order, `dispatch plan <area folder> <name> --tree <worktree> --paths <paths>` prints the proposed grade and the steps of its procedure and writes the frame of the order file, leaving placeholders for the goal, the decisions and the context; see [Writing an Order Template](reference.md#writing-an-order-template). The main session writes or fills the order file `<records_root>/<area>/<name>-order.md`. Its header line names the area, the grade (① to ④) and the stage. For an implementation order, `dispatch order` proposes a grade from the kinds of paths in the write list and its widening lines (documents ①, one code path or tests only ②, two code paths or more ③, a gate path the project declares in `## grade-gates` ④) and refuses a header grade below it unless the header block holds the lowered-grade line with a reason. The names of the header lines are Korean words held in `KO_LABELS` of `scripts/dispatch_check.py`.
2. **Order.** `dispatch order <order>` checks the format and the review structure the grade needs, and seals the order. The seal records the state of the area folder's files, the trees of the write list, the local branches and the worktrees. `--dry-run` gives the same verdict and writes no seal. See [Order Check](reference.md#order-check).
3. **Run.** The main session dispatches the lane with one prompt line `Order file: <absolute path>`. At each call the Agent gate reads `model`, `effort` and the name, the order line, whether the seal exists, and whether the unit needs a structure review. See [Agent Gate](reference.md#agent-gate).
4. **Return.** The lane writes its return file `<name>-return.md`, and a review lane writes a verdict `<name>-verdict.md`. An implementation order lists the verdict paths its grade needs: one at ② and ③, two at ④. An implementation at ③ or ④ starts only after the goal review of its order says H 0 and the round ledger holds that verdict as the last round of its key; at ③ a review with H left also lets it start when that review's main note `main-<order>.md` exists and the round ledger records its latest round. While H is left, `dispatch plan` still writes the frame of the order, as the next goal review needs it, and a note says what opens the seal.
5. **Return.** `review record <dir> <verdict file>` writes the verdict into the round ledger. The close check does not accept a verdict the ledger does not hold. When verdicts with H pile up, the unit needs a structure review, and only a new lane that never wrote a verdict of that unit can record the structure verdict. See [Review Rounds](reference.md#review-rounds).
6. **Verify.** `dispatch close <order>` checks the closure rows (`run`, `verdict` and the other kinds) and what changed after the seal: files and branches outside the write list. A `live` row, which an implementation order needs for a path the project names in `## live-gate`, passes only when `dispatch live record` recorded a green result of every scenario for the branch's tip; no answer accepts a red one or a scenario not run. See [Live Results](reference.md#live-results). When the second judgment came from the outside review tool and left H, `close --triage`, once the user has opened it, takes each H as fixed by a commit, with the last round of the first review recorded after it at H 0, or as an open debt line; an H other than a stall or a document mismatch goes to the debt only on the user's answer. `close --dry-run` shows the return, seal and verdict checks before the long rows run. After `close: PASS` the closed marker exists. See [Closing an Order](reference.md#closing-an-order).
7. **Record.** `records add <dir> <area> <report> <status> <summary>` writes the result into the registry. A Completed row of a sealed order is refused until the closed marker exists, and again while a later close of the order has not passed; a row already written stays. A close of a closed order undoes the marker first and only a pass writes it anew, so one that was cut off counts as failed too, until the order closes again. See [Records](reference.md#records).
8. **Merge.** `dispatch merge <order>` merges the closed order's one branch with a merge commit the engine makes itself and moves the branch to only from the tip it previewed, checked against the tip and the paths its closed marker recorded, and writes a merge record. It refuses an order whose last close did not pass after that marker was written. Limit: the main session runs these commands one after another, so a goal verdict replaced in the same moment as the seal, or a close that fails in the same moment as a merge or a registry write, is not caught. The close of an order open since before that merge confirms on its own the branch and path lines the merge brought, and the line of the merged order's lane worktree; a merge with a conflict, an order with several branches and a merge by hand still go through `--sorted`. See [Merging a Closed Order](reference.md#merging-a-closed-order).

In a unit run as a loop (section 4.7), step 4 repeats between the two lanes, and when the last return arrives the main session runs step 5 once, as `lanes settle <lane>`, for all verdicts.

The grades are the engine's own, from ① to ④. A project does not change the table; it declares only which paths are gates. The table says what each grade asks for before and after implementation, and the last column what the engine checks now:

| Grade | What makes it | Before implementation | Implementation and review | The engine checks now |
|---|---|---|---|---|
| ① | A change that leaves behavior alone (documents, comments, format); the engine proposes ① from document paths only, and a change in code that leaves behavior alone is proposed higher, so the main session judges it ① and writes the lowered-grade line with its reason | Nothing | One execution lane; the closing rows decide | No judged row (a closing row a person judges) is allowed |
| ② | A behavior change in one code path, or tests only | Nothing; the order is the plan | One execution lane, one review | One verdict path |
| ③ | A behavior change in two code paths or more | A plan lane and one goal review (an H goes into the plan, with no second review) | One execution lane, one review | One verdict path, and the goal review at H 0 or its main note with the ledger's latest round |
| ④ | A gate, hook or state transition: a path the project declared in `## grade-gates`, or a grade the main session raised | A design memo by the main session and one goal review (once, and once more to confirm; an H left after that means no implementation) | An upgraded execution lane, one review and one second judgment | Two verdict paths and the goal review at H 0; the second judgment lane type and the upgrade basis line only on a call that is a second judgment or whose type asks for the line |

A plan lane at ③ and a design memo at ④ are rules in the routing sentences, not checks. A cost cap per grade (main turns, lanes, review rounds) is not set, and nothing measures it.

## 7. Guards: When Each Acts, What It Blocks, and What It Misses

What the closing check and the lane check guard against: mistakes, work another lane or session does at the same time, and states the engine cannot judge. A deliberate rearrangement by the session that can already confirm a failure by hand (`--sorted`, a hand mark) is outside what they guard: files, refs, links or names made on purpose to pass for another. Such a path is written down as a limit and is not closed one by one.

| Device | Acts when | Blocks | When it cannot judge | Turned off by | Known limits |
|---|---|---|---|---|---|
| Large Read refusal (`hook_read.py`) | Lean mode on, main thread | A Read of a text file over 32 KiB or 400 lines without a line range within the limit | Unreadable lean state is `unknown`: judged as on, with a warning | `/devenv:lean-off` | Binary files and `~/.claude/handoffs/` are not refused; subagents read freely; large output of tools whose output format is not documented is not stopped |
| Bash output replacement (`hook_bash.py`) | Lean mode on, main thread | Replaces output over 16 KiB or 200 lines with its first 40 lines and a file path | Unreadable lean state: judged as on (replaced), a warning shown | `/devenv:lean-off` | A replacement of the wrong shape is ignored by Claude Code and recorded only in its debug file |
| Digest of a text a subagent wrote (`hook_bash.py` · `lane_text.py`) | Lean mode on, main thread; a saved return, a `-verdict` file, a cross-verify verdict or a listed `.md` or `.txt` that git does not track, opened by one Read or one `cat <file>`, or named by a Bash command among other words (none that runs `python` or `uv`) | Among other words, a stdout over 4,000 characters: its start and its end within 3,000 characters, the numbers of the lines between and the saved full output. One Read or `cat`: over 30 lines or 2,500 characters: a digest of lines picked by how they start, with their line numbers, that always names the lines it leaves out. A part over 100 lines or 6,000 characters: cut, with the next `offset` | Unreadable lean state: judged as on, a warning shown. No answer from git within 2 seconds, or a digest that fails: the general limits | `/devenv:lean-off`, or a message that asks for the `full text` | A Grep, the sum of several parts, another Bash read of the text that runs `python` or `uv` or whose name of the text is not recognized (a variable, a space, past the eighth name or the third `cd`), a diff printed by the same command is shortened with it, a text written through a shell command, a text in a `.claude` folder; it does not know what a line means, and what lies in the cut part of a line (a count of failed tests) may not be seen, so a failure is caught by the closing check of the order; a path it does not recognize (another spelling on a volume that ignores case, a variable in the `cat`) brings the text whole; your own untracked file with `-verdict` in its name, every file behind a `returns/` folder that is a link, and in a repository inside another one a text the outer one tracks can get a digest; GNU `cut -c` counts bytes in the command that goes on through a long line; a file name with a newline can make the digest longer; the note of a path runs outside the judgment's time limit, so a mount that does not answer delays a Write; a whole-text marker that cannot be removed holds for 60 minutes |
| Return length gate (`hook_return.py`) | Lean mode on | A subagent reply or handback report over 30 lines or 2,500 characters, at SubagentStop a saved reply that is neither a pointer nor a peer handoff turn's and is over 1,200 characters from a type whose definition sets `devenv-return-core: 1200`, one without a check mark where its definition asks for one, a pointer reply over 8 lines or 1,200 characters or naming no non-empty file, and at SubagentStop a verdict-file reply whose H lines lack an evidence field or are not as many as its H count; sent back once. A type whose definition lists no tool that writes files is asked to shorten only, not to put the rest in a file | Unreadable lean state is judged as on, with a warning; a marker it cannot write does not deny; a definition it cannot read counts as able to write; a reply it could not save keeps `return_chars` | `/devenv:lean-off`; `return_lines` and `return_chars` raised up to 4 times | It sends a reply back once only; in auto mode it refuses a long report once per agent. A teammate's peer handoff turn (every received message from a known peer, every send delivered and none to the main session, sent on to a known peer after the last) gets 5 lines and 300 characters at SubagentStop only when its transcript shows it; any doubt keeps the usual limits |
| Task gate (`hook_tasks.py`) | Lean mode on; the subject in subagents too, the rows in the main session only | A `TaskCreate` or `TaskUpdate` call whose subject is over 80 characters, whatever other fields it has; nothing of the call is saved, and the refusal says how to send it again. A `TaskCreate` while the task list holds 12 rows or more, finished ones included; the refusal says how many rows to take off, and no `TaskUpdate` is refused for the rows | Unreadable lean state: judged as on, with a warning. Input or a transcript it cannot read, or an internal error: a non-blocking error, and the call goes ahead; a long subject is refused before the rows are counted, and rows not counted are not reported while lean mode is off | `/devenv:lean-off`; `task_rows` in `## lean-limits`, up to 48 | A long subject already saved stays; a list already long stays until the next `TaskCreate`; `TaskCreate` calls of one message do not count each other, and one sent with the deletions is refused again; the rows are not counted before the session's first task reminder, nor from the moment every task is completed until the next one; a subagent's changes count from the next reminder; a hook that outruns its 10-second `timeout` lets the call through |
| Lean-off guard (`hook_read.py`, the skill setting) | Always, in subagents too (lean mode on or off) | A Write or Edit of the lean state file, a Bash redirection, `rm`, `mv` or `cp` onto it, and a copy, move, install, sync or unpack aimed at the state folder itself (the hook state guard), and a Bash command that runs the state tool's `lean off`; the model cannot invoke `/devenv:lean-off`; the state tool's `lean on` passes. An off is also shown to the user at every session start while it lasts | Refuses | Not turned off | A command an interpreter or one more shell builds at run time; an unpack tool's bundled or long option forms (`-xC`, `--cd`, `-od`) or a tool outside the list (hence the notice); a harmless Bash command that names the state tool with `lean` and `off` is refused in every project; the hooks decide the project by the call's working folder, so a call that changes folder out of a repository that is off does not follow its off |
| Evidence guard (`hook_read.py`) | Always, in subagents too | Changes to session transcripts and subagent meta files, the review exemption file, the review round ledger and its kept copies, the lane ledger folder, the plugin install record `installed_plugins.json` and the installed plugin code, the baseline state and, while the Agent gate is on, the placed agent definitions. Permission and attribute changes (`chmod` and the like), `mkdir` and links (`ln`) on them count as changes. A call the rules pass is asked once more for the commands read for certain: a folder the call stands in for certain, a write redirection or one of 15 programs with options of a closed table (`trash`, `sort -o`, `gzip` and others beside `rm`, `mv`, `cp`), and a `cp -R` by where its content lands (`<improve_root>/state` included); anything outside the table is not asked. A command run through `run_detached.py start … -- <command>` is judged as the plain command, with its `--log` as a write and its `--cwd` as a `cd`, and then as written. From a subagent (a call with `agent_id`): `lanes` change commands and `review record` | Refuses a call that names a guarded place; any other call goes on with one stderr line. A subagent call is refused whatever it names when the hook fails elsewhere or runs out of time | Not turned off | A path built at run time, a relative name behind a `cd` that is not certain (a loop, `||`, a variable), names handed over by a pipe (`xargs rm`), a tree copied with `rsync` or `ditto`, a program or option outside the table, a script file, a whole command held in a variable, other interpreters and tools, a session where the hook is not loaded; a cleanup you asked for is refused too |
| Guarded user-layer sections (`hook_read.py`) | Always, in subagents too | A Write or Edit that changes `## context-guard`, `## lane-ledger`, `## project-off`, `## dispatch-check`, `## review-rounds`, `## cross-verify`, `## baseline-skip` or `## live-install`, and a Bash command that names the user layer file with a word of them | Same as the evidence guard | Not turned off; you edit by hand | A `cp` or `mv` that replaces the file, a name built at run time and other tools are not refused; a Bash read that names such a word is refused (accepted false positive); a project's own `.claude/devenv.local.md` is not guarded |
| Install gate (`hook_read.py`) | A Bash command, main session and subagents, while the user layer holds `## live-install` | A git command that moves the installed clone, or a plugin command that installs from it, unless it is `checkout --detach <commit>` alone (for a plugin command, the clone's HEAD) and the live ledger holds a green result of that commit (counter `guard` 23). Reads and `fetch` pass | A ledger it cannot read or a wrong `install:` line: the move is refused with the reason, reads pass. A command not known to aim at the clone goes on | Removing the section by hand | A command typed with `!`, the `/plugin` screen, a clone reached through a subshell `cd`, `pushd`, `GIT_DIR=` or a value built at run time, a direct write in the clone, changes not committed, a git or github marketplace |
| Subagent background Bash refusal (`hook_read.py`) | Always in subagents (a call with `agent_id`), lean mode on or off | A Bash call with `run_in_background` set to a true value (`true` or any other value that reads as true), counter `guard` 20: a lane that ends its turn while its own background command runs is not woken when that command ends. The reason says to run the command in the foreground and wait, split the run so that each call ends inside the tool's timeout, and start a process that must stay up inside a foreground command and end it before returning | The subagent call is refused as `could not be judged` (counter `guard` 17) | Not turned off | The Monitor tool and a shell `&` or `nohup` inside a foreground command are not refused; a foreground call that outruns the tool's timeout is moved to the background by the harness and is not stopped by this refusal; a main session call is not judged |
| Subagent closed list (`hook_read.py`) | Always in subagents: a Bash command, in a repository that holds an order seal folder or through a path that reaches one, where a guarded name is run or written: an evidence name (the order seal folder, `<improve_root>/state`, a verdict file) or an engine script name | A guarded name in what the call runs (a command word, the script or module an interpreter runs, code, a body saved beside a command that is no reader), in what it writes (a redirection, the words of a program outside the table of readers, an assignment handed to one), or in text that a pipe, `< <(...)`, a here-string or a heredoc hands to such a program. A verdict name in the program's own words counts only as a path that may reach a records area, as the value of a `name=value` word, as a word built at run time, or when the program redirects to a file or is known to write or to run code. An engine script runs only as a test run or an engine read, and its name counts where it is written only when the call names a path under `~/.claude`. What cannot be judged is refused in a call that names a guarded place. An implementation tier's verdict heredoc is refused in any repository | Refused | Not turned off | Not counted: a reader's words, a commit message, a search text, a comment, a glob that reaches no guarded place. Missed: a saved file run by a later call, a program's output received in a file and run in the same call, a change of the engine source in the repository. False refusals: a word built at run time in a call that names a guarded place, `awk` and other programs outside the table on an evidence file, python code that only reads one |
| Verdict removal refusal (`hook_read.py`) | Always in subagents: a Bash command with an `rm`, a `mv` or a plain `trash`, in the repositories of the closed list, when no other refusal came first | A folder that holds a verdict file of a records area of the call's repository or its main worktree, a folder over such an area, or a glob of `*` and `?` that gives one, removed or moved with no verdict named (counter `guard` 22). Only the forms read for certain are judged: a relative path before the first folder change or after a leading `cd` to a literal folder, one from a folder that is certain, and an absolute path. Only the part of a folder that lies in an area is searched; past 5,000 entries the command is refused | Refused | Not turned off | Not counted: a folder with no verdict, a copy of the repository, another repository, a move into a records area. Passed as not certain: a relative path after any other folder change that is not certain, a brace list, `[ ]`, a glob with a quoted part, a word with `~` or `$`. Missed: a name handed to `xargs`, `ln -sfn`, code (`shutil.rmtree`), `git rm` and `git checkout`, the same program under another name |
| Subagent dispatch refusal (`hook_read.py`) | Always in subagents | `dispatch order`, `close`, `merge` and `plan`; `order --dry-run` without `--reseal`, `plan --dry-run` and `audit` pass | Refused | Not turned off | A command held whole in a variable or built in a script file is not caught |
| Verdict write refusal (`hook_read.py`) | Always, a subagent of an implementation tier (its definition asks for an order line) | A Write or Edit of a verdict file in a records area (the records root and the improve root as set, and the default of each); in Bash the closed list refuses it | Refused | Not turned off | A verdict outside the records areas is not refused; a teammate whose meta file cannot be read is not typed |
| Placed file guard (`hook_read.py`) | Always, main session and subagents | A Write, Edit or Bash write of a file `/devenv:setup` places under `~/.claude`, and a change of the devenv block of `~/.claude/CLAUDE.md` | Same as the evidence guard | Not turned off; change the bundle file and run `/devenv:setup` | A Bash command that writes `CLAUDE.md` is refused whole; a change the call does not show is found only by the evidence check |
| Entry script guard (`hook_read.py`) | Always, main session and subagents | A tool call that would change `~/.claude/scripts/devenv_engine.py` | Same as the evidence guard | Not turned off; `/devenv:setup` places it | A command that names the script and cannot be read exactly (a variable before the command word, `find -exec`) is refused even if harmless |
| Cross-verify ledger guard (`hook_read.py`) | Always, main session and subagents | A Write, Edit or Bash write of a `*-xv-ledger.jsonl` file in any folder | Same as the evidence guard | Not turned off | The runner's stage outputs are not guarded |
| Report turn Read refusal (`hook_read.py`) | Lean mode on, main thread, a turn whose typed message holds a report phrase | A Read outside the read plan of `/devenv:resume-handoff` (with no usable plan, outside `~/.claude/handoffs/` and outside the `.devenv-handoff/sessions/` of the project the session's folder is in), until the turn ends (or the turn that receives the notice of a subagent it started or woke), at most 60 minutes | Unreadable lean state is judged as on | `/devenv:lean-off`; your next message ends it | A read through Bash is not refused; a report phrase anywhere in a message starts it |
| Agent gate (`hook_agent.py`) | The delegation group chosen in `/devenv:setup`; calls from the main session and from subagents | A call without `model` or `effort`, or with values other than the definition pins; a `name` on a type that does not pin both, or one that is not `<task>-<model>-<effort>` with the pinned values; a `fork` without `FORK_REASON: conversation-context`; a missing `devenv-requires-line: <label>` line | Refuses with `the Agent gate cannot judge this call:` and what broke; only a missing baseline state file lets a call through unjudged | `## project-off` `agent-gate` (one repository) | Managed settings and the `--agents` flag are not read; whether the named model is the one that ran is not checked. When the interpreter is missing, every hook (this gate too) ends in a non-blocking error and the call goes ahead |
| Second judgment lane check (`hook_agent.py`) | Where the Agent gate acts, a second judgment call: a type of the second judgment list, or a `Verdict file:` whose key ends in `-judge` | A type that is not the project's lane, every such call when the lane is the outside review tool, and a list type's call without exactly one such line | Refused; it never falls back to the default lane | `## project-off` `agent-gate` | A second judgment by another type under a verdict name without `-judge` is not recognized |
| Review round count (`hook_agent.py`, `review_rounds.py`) | Where the Agent gate acts, a call with one `Verdict file: <path>` line, inside a git repository | A verdict at that path with no ledger row; a round past the cap of `## review-rounds` (the one confirmation round after a cap round that left H above 0 is not past it) unless `exempt-check --require-key-in-question` passes; a unit that needs a structure review | An unreadable ledger or verdict is a refusal; outside git the round is not counted and the call goes ahead with one notice | `## project-off` `agent-gate` | A review call without the line is not counted; a ledger row can still be written by a path the evidence guard does not read; the counts are what the verdict's second line says; a reviewer woken again by SendMessage is not held to the round cap, and a message whose ledger cannot be judged passes with no notice |
| Order check (`hook_agent.py`, `## dispatch-check`) | Where the Agent gate acts, a call with an `Order file: <absolute path>` line: the commands while a layer holds `command:` lines; the path, structure and seal checks with or without one | With a command: any exit but 0, a command that cannot start or has not ended within 300 seconds, two order lines, a path that is not absolute or not a file, and a project layer file with a command that may come from the repository and not from the user (no command runs); with or without one, an `-order.md` value that names no readable file, an order whose unit needs a structure review, and an order in an area folder of the records root without a seal | A refusal, before the hook's own 360-second timeout; where lean mode is on, a main session's call that goes ahead with a prompt over 800 characters gets a note to keep the next one short, never a refusal | Remove the `command:` lines (the three checks stay); `## project-off` `agent-gate` | A call without the line runs no check; the model can replace or remove a command in the project layer file, so a check that must hold belongs in the user layer; a file that did not come through git, or whose content a filter changed on the way, is taken as the user's own |
| Context stop (`hook_context.py`) | Every main-session Stop, lean mode on or off | The end of a turn at the block level, at most `max-blocks` (2) per fill cycle (a stop that reads usage under `warn` starts a new cycle) | Usage unknown: the stop goes ahead with a stderr line. Unreadable settings: the window's own compaction point, and the doctor warns | `## context-guard` `off: true` (user layer) | It measures at the end of a turn while Claude Code can compact in the middle of one; the window is guessed when `window` is not set; a `cp` or `mv` of the user layer file can set `off: true` (the doctor shows it) |
| Lane check (`hook_context.py`) | A main-session Stop in a session that started a subagent, has a lane meta file or ledger line, or ends with a table end line or a remaining-work table | A waiting row with no holding blocker, a table end line without the current hash or with another row count, a remaining-work table without the end line; at most three blocks per turn. A return not marked handled and not shown yet never blocks alone: that stop passes with one notice line on the user's screen, and a block for another reason shows the head of a recorded return once (a return without a record needs a hand mark) | An error lets the stop go ahead and shows `[devenv] lane check error …` on every stop; a damaged ledger line is named in a notice; a lane with no meta file after two minutes is reported as not judged; a recorded return whose head cannot be read is not blocked and gets one notice | `## lane-ledger` `off: true`, or `## project-off` `lane-check` (user layer) | Work written nowhere; a false `declared` reason holds for its minutes; evidence that holds but is not the real reason; a hand-written table that keeps the row count; rows of an earlier session are not carried; a block the harness loses after its shown records were written leaves those returns handled unseen; the notice line of a stop with returns alone goes to the user, not to the main session; at or over the context block level the check does not run, so once `max-blocks` is used up or a handoff is written such a stop passes with no notice |
| Idle check (`hook_context.py`) | A main-session Stop the lane check judges, while a background shell command runs | The end of a turn with no running lane and no waiting row; counted in the lane check's three blocks | A stop input without the background task list is not judged | `## project-off` `lane-idle` or `lane-check`, or `## lane-ledger` `off: true` (user layer) | Only `shell` entries count as runs; a stale lane whose record still changes counts as running |
| Evidence check (`hook_context.py`) | A main-session Stop under the context block level | An evidence file changed, shrunk or removed since the last compare, or a placed file that differs from the install record (one under `## baseline-skip`: only when it changed during the session); at most one block per turn | An error or a seal that cannot be written gives a notice and does not block | Not turned off | A stop at or over the block level (with no notice once `max-blocks` is used up), a user abort and a context-limit end are not compared; forged appended lines, new files and a same-length change in the middle of a file are not seen |
| Worker rules (`hook_subagent_start.py`) | A subagent whose definition sets `omitClaudeMd: true`, or a lane named `<task>-<model>-<effort>` after the pins of such a definition, starts | Blocks nothing; adds the user and project `## worker-rules` | Over 4000 characters: nothing added, a stderr line, and the doctor warns | `project: off` in the user layer drops the project part | Built-in and plugin agent types get nothing by their type name, and a lane is judged by the tokens of its name whatever type it runs; a lane whose name has another shape gets nothing; `omitClaudeMd` is ignored for an agent run as the main session |
| Handoff gates (`check_handoff.py`, `handoff_state.py --resume`) | `CLAUDE_CODE_SESSION_ID` or the file's `**Session:**` is a UUID | A handoff file that leaves out a user message sent after `/handoff`, a Before Handoff line or a review row; `continue: yes` while messages are unrecorded, unless a continue argument was given | `WARNING: … not checked: <reason>`; exit codes and `continue:` do not change | No switch | A decision reached but never typed is not caught |
| Review round exemption (`exempt-check`) | The Agent gate, for a review call past the cap; a project gate or the main session that calls it | A round with no exactly matching row (the Agent gate asks for none on the one confirmation round after a cap round that left H above 0); with the gate's `--require-key-in-question`, no dialog answer `Run round <N> once` to a question naming the key and the round | Exit 3, 5 or 7; the Agent gate refuses, and a project gate turns it into a block | `## project-off` `agent-gate` for the Agent gate's call; a project gate decides its own | The file sits in a folder the model can write: a path the evidence guard does not read can still add a row; the same answer could back a row in another repository |

Every row's limits come from [What the Hooks Do Not Stop](reference.md#what-the-hooks-do-not-stop), [What the Lane Check Does Not Catch](reference.md#what-the-lane-check-does-not-catch), [Agent Gate](reference.md#agent-gate), [Order Check](reference.md#order-check) and [Limits](reference.md#limits), which hold the full sentences.

## 8. Out of Scope and Next: What devenv Does Not Do and What Is Not Checked

What devenv does not do:

- It installs no settings (permissions, environment variables). The doctor only reports the names of settings keys you list in `## doctor-settings`.
- It does not remove files it placed when they leave the bundle or when the plugin is uninstalled.
- It picks no outside tool, model or effort for the cross critic: the answer is the user's, and the default is none. No procedure of a grade calls an outside review tool unless the project names it as its second judgment; `/devenv:cross-verify` calls one only when the user asks.
- It does not run on Windows.
- It works from the home of the person who opens the session and does not reach another person who gets the repository: only the files the repository holds travel with it, and no device of the engine acts for that person unless they install the plugin.
- It does not measure how much context the enforcement saves; developer mode counts how often enforcement acted.
- The gate judges no order content. What an order is, and what it must hold, is decided by the command a layer puts in `## dispatch-check` (the engine's own format is judged by `dispatch order`, one such command); a call without the `Order file:` line runs no check. A value ending in `-order.md` is also checked without any command (the file, its unit's structure review and, in an area folder of the records root, its seal), so a project's own order stored there needs an engine seal.
- It does not read what a verdict or an answer means. A verdict counts by its `H n · M n · L n` line, and a yes for one more review round is only the fixed label `Run round <N> once`.
- It does not carry an earlier session's waiting rows into a new session. The new table shows `other sessions: N open rows`; add the rows again with `lanes add` to carry them.

What is not built yet (the goal in section 1 includes all of it; the table there marks the first, second and fourth job as partly done and names some of the items; this list holds the items known in this version). The list follows the stages of 6.9, front to back, and then the project's side:

- Choosing a grade from a request. The main session writes the write list and the grade on the order's header line; `dispatch order` proposes a grade from the paths of an implementation order's write list and refuses a lower header grade without a reason, but nothing turns a request into a write list. The `grading` point of `/devenv:cycle` is another scale: it holds a project's risk grades and verifier lanes, and an order's grades ① to ④ are not those.
- A check that asks for the basis of a raised grade. `dispatch order` refuses a header grade below its proposal without a reason, but takes a grade above it without checking that the required grade reason line says why it was raised.
- The procedure and the order frame for a stage other than implementation. `dispatch plan` prints the steps of an implementation order's grade and writes its frame (header lines with the role line, write list, closure rows, return format), leaving the goal, the decisions and the context to the main session. With `--role review|judge|goal` it prints the `Verdict file:` line of a review lane's order, the round chosen by the engine, and one fixed line on the return; the main session still writes the rest of a review lane's order, and writes an order of the exploration, plan, verification or operation stage whole. With `--role structure` (main session only) it prints, for a unit that needs a structure review, the `Verdict file:` line read from the round ledger, the return rules of a structure verdict (kept in one place, which the structure gate's refusal and the `next: structure review` line print as well) and a return template with a finding line per H of each counted verdict.
- A record of a decision that several units rest on. The registry has rows of reports and debt, and nothing ties one decision to the units that rest on it. Not built: the records of this repository show no time lost to a decision that could not be found, and decisions already have three places (the main session's notes of a unit, the handoff, the review collection). It is taken up again when two records of time lost that way exist.
- Checking that a call's type matches the role line of its order. `lanes-for` gives the lane of each role (type, model, effort) from the bundle's default table and the project's `## lanes`, and `dispatch plan` writes the grade's implementation lane into the role line, but the Agent gate does not compare a call with that line.
- A wait for a long run (being built). A subagent's background command is refused (section 7), a foreground call that outruns the tool's time limit is moved to the background by the harness and a lane that ends its turn then is not woken when it ends, and no engine command starts a long run detached and waits for it.
- Handling a return by the engine. The main session starts it itself: `lanes settle` records the verdict (with `--from-file` for a saved return; of a loop every round), marks the lane and names the rows that waited on it in one command, and changing those rows is a command of its own. `review record` and `lanes done` do the two writes apart, the second needed for a return the return length hook did not record (the Stop hook counts a recorded return as handled once it has shown its head). `next` names the lane an order still waits for, but work sent to a lane by message is in no record, so it is seen only while that lane runs in this session.
- Listing the findings left over (the M and L, and an unreproduced one) as deferred work by the engine. Not built: over ten units it would have added 94 lines where the main session moved 8, none of which became work, and the loss seen was lines never closed, which `records add` now names (the reference, "Records", says which findings move). It is taken up again when a finding the main session left out of the debt file turns into a defect.
- Verification by the engine beyond the closing check: choosing the tests from the changes actually made (`scripts/test_runner.py --changed` does it when run by hand, but no engine step runs it; `dispatch plan` picks the C1 test files from the write list only, where the tree holds `scripts/test_runner.py`), a mutation sample, and the brief and call of an outside judge, with its stop rule (once per slot and one confirmation; what remains afterwards goes to the follow-up list, and the closing condition is that the list holds it).
- An engine step that runs, on the merged tree, the tests picked from what the merge changed.
- A field that records the unit and grade that caused a defect found later.
- A count of a refused call that soon passed in another shape, the question a new refusing rule must answer (`CLAUDE.md`, Goal). One refusal that reads words today is a Bash read that names the user layer file with a word of a guarded section.
- Stopping a merge by hand of a commit without a green live result, or an install outside the clone the user names in `## live-install`. The `live` closure row holds only the close and `dispatch merge`, and the install gate only that clone. The engine neither runs the scenarios nor checks that a session ran them; it records what was reported.
- A repository where a person commits by hand while units run. The closing check compares trees and branches with what was there at the seal and does not tell who made a change, so a person's commit can show as a change to sort by hand (`--sorted`).
- A place for an outside tool in the procedure of each grade, other than the second judgment. The cycle's `external-critic` point, the `## cross-critic` answer and `/devenv:cross-verify` exist; no grade's procedure calls them, and only the second judgment can run on the outside review tool (`lane: cross-critic`).
- A cost cap per grade (main turns, lanes, review rounds), and anything that measures it.
- A project setup that asks for a value and writes it. `points` (and `init-project` after the sample) shows every override point with the answer its reader gives, whether each layer holds a section for it, and what happens when it is left alone, but not which layer a value came from; it does not show the six groups of 6.2 as groups, and it neither asks nor writes.
- Adding items at places beyond the points that take them today (section 3), and replacing a device with a project's own tool that keeps the same contract.
- Every tool being safe to run again and giving the same answer. `next` names the next step (reference, "The Next Step of an Order"), but a second `dispatch order` of a sealed order exits 6.
- A hook that stops the main session from doing the work itself. The main-session rule file holds it as a sentence only; the Agent gate acts only where the delegation group is chosen.

What has not been checked (from the reference):

- Whether a skill's script line opens an approval prompt in an interactive session; headless runs were checked.
- When an interactive session writes the transcript, and whether the paste markers reach the interactive `UserPromptSubmit` input.
- The Stop of in-process teammates, and whether in-process teammates honor `omitClaudeMd`.
- How Claude Code merges two Stop hooks that block at once.
- Whether the model sees the `context N%` notice.

Relation to other plugins:

- Another plugin's Stop hook that blocks for context usage can run next to devenv's. In a turn where the other hook blocked first, the next Stop arrives with `stop_hook_active` and devenv's context check passes it.
- Agent types defined by other plugins keep loading the instruction files, and the SubagentStart hook adds no worker rules to them. `agent-def` looks them up in the plugin's install path.
- The Agent gate checks calls to any type, a plugin's included: a type whose definition pins a model or an effort must be called with those values.
