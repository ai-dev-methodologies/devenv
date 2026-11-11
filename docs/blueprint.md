# devenv Blueprint

English | [Korean](blueprint.ko.md)

This document owns the overall design of devenv: what it is for, how its parts fit together, and the order in which you use them. Arguments, exit codes and settings ranges stay in the [README](../README.md); this document links to them instead of repeating them. Why devenv works this way is told in [docs/article.md](article.md).

## 1. Summary: One Plugin Sets Up Claude Code the Same Way Everywhere and Enforces Its Rules with Devices

devenv is a Claude Code plugin with 7 skills and 9 hook registrations. It is for people who run Claude Code on several machines and in several projects and want the same working environment in each. It does three things:

- It places one shared baseline (rules files, agent definitions, link commands, an entry script, a marked block of `CLAUDE.md`) under `~/.claude`, only after your consent, and keeps it current with each plugin version.
- It turns working rules into devices: hooks that refuse or block, and scripts that check. A rule that exists only as a sentence in an instruction file is not counted on.
- It carries what a session knew into the next session through a handoff file, so a session can end without losing its decisions.

Each project changes values, not the engine: a user layer and a project layer override named points of the engine defaults.

## 2. Problems: A Rule Kept Only as a Sentence Fails, So Each Problem Gets a Device

| Problem | What goes wrong | Device |
|---|---|---|
| A rule written only as a sentence is not kept | A rule such as "read only the lines you need" is mostly followed, then broken at the moment it costs the most | Hooks that refuse or replace (large Read, large Bash output, long subagent reply), turned on by lean mode |
| A session that ends loses its context | Decisions, their reasons, rejected approaches and the state of running work go missing in the next session | `/devenv:handoff` writes one checked handoff file; `/devenv:resume-handoff` reads it, checks running work and briefs |
| Compaction comes before the handoff | Claude Code compacts the conversation when the context fills, and the session loses detail before it hands off | The context stop hook blocks the end of a turn before the compaction point and asks for `/devenv:handoff` |
| The main session does the work itself and its context fills | File dumps and long reports stay in the main conversation for the rest of the session | Tier agent definitions that start without instruction files, the Agent gate that makes every subagent call name a model and an effort, and the return length gate |
| Waiting work stands without a reason | A remaining-work table lists rows that wait "for later" with nothing behind the wait | The lane ledger: each waiting row names a blocker with evidence the engine checks, and the Stop hook blocks while the evidence does not hold |
| Each machine drifts | Rules files, agent definitions and commands differ from machine to machine | The baseline bundle, applied by `/devenv:setup` and kept current at session start; `/devenv:doctor` checks the install |
| Evidence can be rewritten by the model it is evidence about | A transcript, an exemption row or a ledger line changed by a tool call would let a check pass on false grounds | The evidence guard refuses tool calls that change them; exemption rows and ledger lines are written by engine commands |

## 3. Design Principles: The Engine Owns the Rules, the Layers Own the Values

Each principle below is kept by code in this repository.

- **Common behavior lives in the engine; a project overrides values only.** The project layer may hold only the listed override points (`scripts/rules_layer.py`: the four handoff points, the 14 cycle points, `lean-limits`, `paths`, `worker-rules`, `priority`). Any other `## ` section prints `WARNING: rules file section outside override points` and is not applied.
- **Three layers, and the later layer wins.** Engine defaults, then the user layer `~/.claude/devenv.local.md`, then the project layer `<toplevel>/.claude/devenv.local.md`. What a later layer does not write follows the earlier one. Some points combine differently, and each says so:

| Point | How the layers combine |
|---|---|
| `worker-rules` | Both layers are joined, user layer first and marked as taking precedence |
| `priority` | The project layer's section wins whole |
| `lane-ledger` | The project layer may only make values stricter |
| `lean-limits` | A value can be raised to at most 4 times its default |

- **A setting that turns a guard off or loosens it is read from the user layer only.** `## context-guard`, `## project-off`, `## lean-full-keywords`, `## doctor-settings`, `## cross-critic`, `off: true` of `## lane-ledger`, and `project: off` of `## worker-rules` are never taken from a project file. The project file sits in the repository the model edits every day. Three of these sections (`context-guard`, `lane-ledger`, `project-off`) are also refused to the model's Write, Edit and Bash calls.
- **Evidence is written by engine commands only.** Review round exemption rows are written by `exempt-record`, lane ledger lines by the `lanes` commands, the baseline state by the baseline scripts. Session transcripts are written by Claude Code. The evidence guard refuses tool calls that change any of them.
- **When a device cannot judge, it says so; it never goes silent.** What it does depends on what a wrong pass would cost:

| Device | When it cannot judge |
|---|---|
| Evidence guard | Refuses the call when it names a guarded place (the user's `~/.claude`, the exemption file, the baseline state); any other call goes on with one stderr line |
| Agent gate | Lets the call go ahead with one `[devenv] Agent gate skipped: <reason>` line |
| Context stop hook | Lets the stop go ahead with one stderr line |
| Lane check | Lets the stop go ahead and shows `[devenv] lane check error …` on every stop until it is fixed |
| Lean hooks | A lean state file that cannot be read is `unknown`, not off; the call goes ahead with a visible warning |
| Entry script in a gate | Exit 4 (engine not found) is a block |

- **The engine carries no project's own names.** The engine knows two path keys (`improve_root`, `artifacts_root`); a project names its other files in its own layer. The tier agent names are read from the bundle manifest at run time, so no tier name is written into the engine code. A test scans every file that would be published for names and paths that belong to one person or one project.

## 4. Diagrams: Six Views of the Same System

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
    subgraph SKILLS["Skills (7)"]
        SH["handoff · resume-handoff"]
        SL["lean · lean-off"]
        SC["cycle"]
        SD["doctor"]
        SS["setup"]
    end
    subgraph HOOKS["Hook scripts (8)"]
        HR["hook_read"]
        HB["hook_bash"]
        HRT["hook_return"]
        HSS["hook_session_start"]
        HP["hook_prompt"]
        HC["hook_context"]
        HSA["hook_subagent_start"]
        HA["hook_agent"]
    end
    subgraph SCRIPTS["Engine scripts"]
        ST["handoff_state · check_handoff · run_log"]
        DS["devenv_state"]
        RL["rules_layer"]
        LL["lane_ledger"]
        RE["review_exempt"]
        AD["agent_def"]
        BS["baseline_sync"]
        DR["doctor"]
        CC["cross_critic"]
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
    HOOKS --> RL
```

- Skills call engine scripts through `bin/devenv-py` with the interpreter you named at install.
- Every hook reads its settings through `rules_layer`; the Stop hook runs the lane check of `lane_ledger`.
- Each state file has its writer script; the evidence guard and the lean-off guard refuse tool calls that change the guarded ones.

### 4.3 One Turn: Which Hook Looks at What

```mermaid
flowchart TD
    IN["User message"] --> P["UserPromptSubmit: hook_prompt<br/>lean on: full-answer keyword or question lifts the line cap"]
    P --> T{"Tool call"}
    T -->|"Read, Write, Edit, Bash"| R["PreToolUse: hook_read<br/>lean: large Read, lean-off<br/>always: evidence guard, guarded sections"]
    R --> B["PostToolUse Bash: hook_bash<br/>lean: replace a large output with its head and a file path"]
    T -->|"Agent, Task"| A["PreToolUse: hook_agent<br/>delegation group chosen: model and effort named and matching the pins"]
    A --> S["SubagentStart: hook_subagent_start<br/>lane marker, worker-rules for tier agents"]
    S --> E["SubagentStop or SubagentHandback: hook_return<br/>lean: a reply over 30 lines goes back once"]
    B --> T
    E --> T
    T -->|"turn ends"| ST["Stop: hook_context"]
    ST --> CX["Context check<br/>notice from 70 percent, block at the block level"]
    CX --> LC["Lane check<br/>waiting rows, unhandled returns, table hash"]
    LC --> DONE["Turn ends or is blocked with the reason"]
```

- A diamond is a decision point; each box names the event, the script, and what it acts on.
- "lean" means the check acts only where lean mode is on; the evidence guard, the Agent gate, the worker rules and the Stop hook do not depend on lean mode.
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
    C -->|"yes: --c given, nothing unrecorded"| GO["Brief, then run Exact Next Step"]
    C -->|"no"| WAIT["Brief, then wait for the user"]
```

- The block level is 94% by default, lowered to 2 points before Claude Code's auto-compaction point when that comes earlier; at most 2 blocks per session.
- Only the argument (`--c`, `--continue`) can make `continue: yes`; a sentence in the handoff body never does.
- Messages the user sent after `/handoff` started and that the file does not quote turn `continue` to no.

### 4.5 Lane Life: Every Waiting Row Carries Evidence

```mermaid
flowchart TD
    REQ["Work to dispatch"] --> Q{"Dispatch now?"}
    Q -->|"yes"| AG["Agent call passes the Agent gate"]
    AG --> RUN["Running lane<br/>SubagentStart marker, meta file in the session folder"]
    RUN --> RET["Returned<br/>reply within the return length"]
    RET --> HAN["lanes done: return handled"]
    Q -->|"not yet"| ADD["lanes add with a blocker and evidence"]
    ADD --> J{"Blocker holds at Stop?"}
    J -->|"yes"| TAB["Row stays in the lanes table"]
    TAB --> J
    J -->|"no"| BLK["Stop blocked: dispatch, defer with new evidence, or drop"]
    BLK --> Q
    RET -->|"not handled at Stop"| BLK2["Stop blocked: lanes done or lanes baseline"]
    BLK2 --> HAN
```

- The seven blocker kinds are `lane`, `files`, `user`, `busy`, `declared`, `capacity` and `none`; the main session being busy is not one of them.
- Running and returned lanes come from the session folder; only waiting rows are added by hand.
- The Stop hook blocks at most three times per turn and then lets the turn end with the unresolved names shown.

### 4.6 Install and Update: Nothing Is Written Without Consent

```mermaid
flowchart TD
    I1["claude plugin marketplace add"] --> I2["claude plugin install with the python option"]
    I2 --> I3["New session: /devenv:doctor, last line fail=0"]
    I3 --> S1["/devenv:setup: four questions"]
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

- The four questions are the delegation group, the main-session group, the `CLAUDE.md` block sections, and the cross critic.
- What the engine itself relies on (link commands, the context stop rule, the entry script, the user rules file when missing) is installed without a question once you consent.
- A file you changed, or one that existed before without a record, is a conflict and is overwritten only when you pick it in `/devenv:setup`.

## 5. Components: Seven Skills, Nine Hook Registrations, One Bundle, and State Files

### 5.1 Skills

| Skill | Who runs it | Purpose | When to use it |
|---|---|---|---|
| `/devenv:handoff` | The user or the model | Writes one checked handoff file, never stopping running work | Before handing the session over, or when the context stop hook asks |
| `/devenv:resume-handoff [--c]` | The user or the model | Reads this project's newest handoff, checks running work, briefs, then waits or continues | At the start of the next session |
| `/devenv:lean` · `session` · `status` | The user or the model | Turns lean mode on for this project or this session, or reports its state | Where you want the lean hooks to act |
| `/devenv:lean-off` | The user only, by typing it | Turns lean mode off for this project | When lean mode should stop; the model cannot call it |
| `/devenv:cycle <task>` | The user only | Runs the default cycle: plan, one critic lane, a revision, execution, one adversarial verify pass | For a task that should go through plan, review and verification |
| `/devenv:doctor` | The user only | Checks the install, switches developer mode, or creates the project rules file | After install, after an update, and when something does not act |
| `/devenv:setup` · `decline` | The user only | Reviews and applies the baseline after your consent, or records a no for this version | Once after install, and when a conflict or a new group needs your answer |

Full table: [Skills](../README.md#skills).

### 5.2 Hooks

| Event (matcher) | Script | Looks at | Blocks or changes | Where it is turned off |
|---|---|---|---|---|
| UserPromptSubmit | `hook_prompt.py` | The user's message, pasted text left out | Adds a note that lifts the report line cap for the turn | Lean mode off |
| SessionStart | `hook_session_start.py` | Start load of instruction files, lean state, baseline version, `## priority`, `## project-off` | Writes conflict-free baseline updates; adds notices | Not turned off; it blocks nothing |
| PreToolUse (Read, Write, Edit, Bash) | `hook_read.py` | File paths and command text | Large Read (lean), lean-off by the model (lean), changes to evidence and to guarded user-layer sections (always) | Lean parts: lean mode off. The always parts cannot be turned off |
| PreToolUse (Agent, Task) | `hook_agent.py` | `subagent_type`, `model`, `effort`, the definition pins | A call without `model` or `effort`, or with values other than the pins | `## project-off` `agent-gate`, or the delegation group not chosen |
| PreToolUse (SubagentHandback) | `hook_return.py handback` | The subagent's report | A report over `return_lines` (30), once per agent | Lean mode off |
| PostToolUse (Bash) | `hook_bash.py` | Bash output size | Replaces output over 16 KiB or 200 lines with its first 40 lines and a file path | Lean mode off |
| Stop | `hook_context.py` | Context usage, the lane ledger, the session folder, the turn's table end line | The end of a turn at the block level, and while a lane problem is open | `## context-guard` `off: true`; `## lane-ledger` `off: true` or `## project-off` `lane-check` (user layer) |
| SubagentStop | `hook_return.py stop` | The subagent's last reply | A reply over `return_lines`, sent back once | Lean mode off |
| SubagentStart | `hook_subagent_start.py` | The agent type and both `## worker-rules` sections | Blocks nothing; adds worker rules to tier agents and leaves a lane marker | `project: off` in the user layer drops the project part |

Details: [What the Hooks Enforce](../README.md#what-the-hooks-enforce).

### 5.3 What the Bundle Places

| Kind | Items | Placed at | Installed |
|---|---|---|---|
| Link commands | `/handoff`, `/resume-handoff`, `/lean` | `~/.claude/commands/` | Always |
| Rule for the context stop | `context-stop-handoff.md` | `~/.claude/rules/` | Always |
| Fixed entry script | `devenv_engine.py` | `~/.claude/scripts/` | Always |
| User rules file | `devenv.local.md` with the handoff additions and `## doctor-settings` | `~/.claude/` | Always, only when missing, never tracked |
| Delegation group | Seven tier agent definitions (one exploration, three implementation, two review, one adjudication tier), `subagent-model-routing.md`, `main-session-scope.md`, three block items | `~/.claude/agents/`, `~/.claude/rules/`, the block | When chosen; also turns on the Agent gate |
| Main-session group | `parallel-first-main-role.md`, `user-input-visibility.md` | `~/.claude/rules/` | When chosen |
| `CLAUDE.md` block | 49 items in 10 sections, between the `DEVENV:START` and `DEVENV:END` markers | `~/.claude/CLAUDE.md` | Only the sections and items you choose |
| Cross critic quota script | One script for the outside review tool the cross critic may name | `~/.claude/scripts/` | Only with that tool chosen |

Details: [Baseline](../README.md#baseline).

### 5.4 State Files

| Where | What | Written by |
|---|---|---|
| `~/.claude/handoffs/` | Handoff files, `history/` lines, `.state/` status files and developer-mode logs | `/devenv:handoff`, `handoff_state.py`, the run log and event scripts |
| `~/.claude/state/lean-mode.json` · `devenv-dev.json` | Lean mode per project or session, developer mode | `devenv_state.py` |
| `~/.claude/state/lanes/` | The lane ledger, subagent start markers, block counts | `lane_ledger.py`, the SubagentStart hook, the Stop hook |
| `~/.claude/state/devenv-baseline.json` | Applied version, consent, chosen groups and items, file hashes | `baseline_sync.py` |
| `~/.claude/backups/devenv-baseline/` | Copies of files a baseline run overwrote | `baseline_sync.py` |
| `<improve_root>/state/review-exemptions.tsv` | Review round exemption rows | `exempt-record` |
| `<plugin data>/bash-out/` | Full Bash outputs that were replaced | `hook_bash.py` |

Full list: [Files Created at Run Time](../README.md#files-created-at-run-time).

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

macOS and Linux are supported; Windows is not, because `bin/devenv-py` is a POSIX shell script. Details: [Install](../README.md#install).

### 6.2 Setup: What You Choose and What It Changes

Run `/devenv:setup` in a session. It asks four questions, each with its recommendation:

| Question | Recommended | What a yes changes |
|---|---|---|
| 1. Delegation | Yes | Places the seven tier agent definitions and the routing rules, adds three block items, and turns on the Agent gate for every session |
| 2. Main session | Yes | Places the work order rule and the user-input visibility rule |
| 3. Block sections | Operating rules, Git hygiene, Coding guidelines | Writes the chosen items into the marked block of `~/.claude/CLAUDE.md`; with nothing chosen, `CLAUDE.md` is never opened |
| 4. Cross critic | The one you already use, else none | Saves the tool, model and effort in `## cross-critic` of the user layer; `none` means no cross critic |

Then the dry-run shows each write. Existing files and lines outside the block that say the same as a chosen item are asked about only when there are any. Nothing is written before your yes. `/devenv:setup decline` records a no for this version.

### 6.3 Daily Use

1. Turn lean mode on where the hooks should act: `/devenv:lean` (this project) or `/devenv:lean session` (this session). Check it with `/devenv:lean status`.
2. Dispatch work to subagents. With the delegation group, every Agent call names `model` and `effort`, matching the type's pins.
3. Put each waiting row into the lane ledger with its blocker and evidence. `<python>` is the interpreter named at install:

   ```sh
   <python> ~/.claude/scripts/devenv_engine.py lanes add <name> --blocker <kind> --evidence <text>
   ```

4. Show the remaining-work table from the ledger, not by hand:

   ```sh
   <python> ~/.claude/scripts/devenv_engine.py lanes table
   ```

5. After you handle a returned lane, mark it:

   ```sh
   <python> ~/.claude/scripts/devenv_engine.py lanes done <agent id>
   ```

6. When the Stop hook blocks the end of a turn, read the reason. It names each problem and a command that runs as written: dispatch the row, `lanes defer` it with evidence that holds, `lanes drop` it, or `lanes done` the return. When it blocks for context, run `/devenv:handoff`.

Details: [Lane Ledger](../README.md#lane-ledger), [Work Order](../README.md#work-order).

### 6.4 Handing a Session Over

1. In session A, run `/devenv:handoff` (or `/handoff` through the link command). It reports the file path and whether it is `Resume: ready`.
2. Answer anything the session asks while it writes. Each message you send after `/handoff` starts must be quoted in the file's `## After Handoff`; when the checker can read this session's transcript, it fails the file otherwise.
3. In session B, in the same project, run `/devenv:resume-handoff` to brief and wait, or `/devenv:resume-handoff --c` to continue with `Exact Next Step` after the briefing.

Call the skill as `/handoff` through the link command: the after-handoff and before-handoff gates find the `/handoff` input in the transcript and do not see `/devenv:handoff`. Details: [Handoff and Resume](../README.md#handoff-and-resume).

### 6.5 Fitting a Project

1. Create the project rules file. `/devenv:doctor init-project` writes it with every point as a sample heading.
2. Put `.claude/devenv.local.md` in `.gitignore`. The doctor line `rules-ignored` warns until git ignores it.
3. Write only the override points the project needs, each as a `## <id>` section.

| The project layer can change | The project layer cannot change |
|---|---|
| The four handoff points (`runner-completion`, `state-files`, `forbidden-writes`, `values`) | `## context-guard`, `## project-off`, `## lean-full-keywords`, `## doctor-settings`, `## cross-critic` |
| The 14 cycle points, `lane-ledger` stricter only | `off: true` of `## lane-ledger`, or a value that loosens it |
| `lean-limits`, up to 4 times each default | Any section outside the listed points |
| `paths`, `worker-rules`, `priority` | The rule that every Agent call names a model and an effort |

Details: [Which Points the Project Layer Overrides](../README.md#which-points-the-project-layer-overrides).

### 6.6 Repositories with Their Own Gates

A repository that still runs its own Agent gate or lane check turns the engine's device off for that repository only, in the user layer:

```
## project-off
/abs/path/of/main-worktree: agent-gate, lane-check
```

The session start then shows `[devenv] project-off: <devices> off for this repository`, and `/devenv:doctor` lists it. The evidence guard and the guarded sections stay on.

A project hook or gate tool calls the engine through the fixed entry script, never through the plugin folder:

```sh
<python> ~/.claude/scripts/devenv_engine.py --gate <command> [arguments...]
```

- The commands are a closed list: `paths`, `exempt-record`, `exempt-check`, `agent-def`, `lanes`.
- `--gate` keeps exit 0 and turns every other exit into 2, which a PreToolUse hook reads as a block. Exit 4 (engine not found) is always a block in a gate.
- A Stop hook does not use `--gate`, and it passes on exit 4 with a message to the user: blocking there would block every turn end.

To move onto the engine's device, remove the repository's line from `## project-off` and the repository's own hook in the same step. Details: [project-off](../README.md#project-off), [Calling the Engine from Hooks](../README.md#calling-the-engine-from-hooks), [Moving From Your Own Lane Tool](../README.md#moving-from-your-own-lane-tool).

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

Details: [Reading the Doctor Output](../README.md#reading-the-doctor-output).

### 6.8 Turning Off and Removing

| To turn off | How |
|---|---|
| Lean mode | Type `/devenv:lean-off` |
| The context stop | `off: true` in `## context-guard` of the user layer, edited by hand |
| The lane check | `off: true` in `## lane-ledger` of the user layer, or `lane-check` in `## project-off` for one repository |
| The Agent gate | `agent-gate` in `## project-off` for one repository |
| Worker rules from a project | `project: off` in `## worker-rules` of the user layer |
| One baseline file | `- file: <path under ~/.claude>` under `## baseline-skip` of the user layer |

To remove the plugin, run these in order:

```sh
claude plugin disable devenv@devenv
claude plugin uninstall devenv@devenv --keep-data
claude plugin marketplace remove devenv
```

The files under `~/.claude/state/` and `~/.claude/handoffs/`, and the baseline files and block placed under `~/.claude/`, stay. Remove them by hand; the backup folder holds earlier contents. Details: [Update and Remove](../README.md#update-and-remove).

## 7. Guards: When Each Acts, What It Blocks, and What It Misses

| Device | Acts when | Blocks | When it cannot judge | Turned off by | Known limits |
|---|---|---|---|---|---|
| Large Read refusal (`hook_read.py`) | Lean mode on, main thread | A Read of a text file over 32 KiB or 400 lines without a line range within the limit | Unreadable lean state is `unknown`: the call goes ahead with a warning | `/devenv:lean-off` | Binary files and `~/.claude/handoffs/` are not refused; subagents read freely; large output of tools whose output format is not documented is not stopped |
| Bash output replacement (`hook_bash.py`) | Lean mode on, main thread | Replaces output over 16 KiB or 200 lines with its first 40 lines and a file path | Unreadable lean state: nothing replaced, a warning shown | `/devenv:lean-off` | A replacement of the wrong shape is ignored by Claude Code and recorded only in its debug file |
| Return length gate (`hook_return.py`) | Lean mode on | A subagent reply or handback report over 30 lines, sent back once | Unreadable lean state passes with a warning; a marker it cannot write does not deny | `/devenv:lean-off`; `return_lines` raised up to 4 times | It sends a reply back once only; in auto mode it refuses a long report once per agent |
| Lean-off guard (`hook_read.py`, the skill setting) | Lean mode on | A Write or Edit of the lean state file and a Bash command that runs the state tool's `lean off`; the model cannot invoke `/devenv:lean-off` | Same as the large Read refusal | Not turned off | A redirection, `rm`, `mv` or `chmod` of the state file is not refused (the state then reads `unknown`); a command built at run time through one more shell; a harmless Bash command that names the state tool with `lean` and `off` is refused |
| Evidence guard (`hook_read.py`) | Always, in subagents too | Changes to session transcripts, the review exemption file, the lane ledger folder, the baseline state and, while the Agent gate is on, the placed agent definitions; lane ledger changes from a subagent | Refuses a call that names a guarded place; any other call goes on with one stderr line | Not turned off | A path built at run time, a write to a relative name after `cd`, a script file, other interpreters and tools, a session where the hook is not loaded; a cleanup you asked for is refused too |
| Guarded user-layer sections (`hook_read.py`) | Always, in subagents too | A Write or Edit that changes `## context-guard`, `## lane-ledger` or `## project-off`, and a Bash command that names the user layer file with a word of them | Same as the evidence guard | Not turned off; you edit by hand | A `cp` or `mv` that replaces the file, a name built at run time and other tools are not refused; a Bash read that names such a word is refused (accepted false positive) |
| Agent gate (`hook_agent.py`) | The delegation group chosen in `/devenv:setup` | A subagent call without `model` or `effort`, or with values other than the definition pins | The call goes ahead with `[devenv] Agent gate skipped: <reason>` | `## project-off` `agent-gate` (one repository) | Managed settings and the `--agents` flag are not read; whether the named model is the one that ran is not checked |
| Context stop (`hook_context.py`) | Every main-session Stop, lean mode on or off | The end of a turn at the block level, at most `max-blocks` (2) per session | Usage unknown: the stop goes ahead with a stderr line. Unreadable settings: the window's own compaction point, and the doctor warns | `## context-guard` `off: true` (user layer) | It measures at the end of a turn while Claude Code can compact in the middle of one; the window is guessed when `window` is not set; a `cp` or `mv` of the user layer file can set `off: true` (the doctor shows it) |
| Lane check (`hook_context.py`) | A main-session Stop in a session that started a subagent, has a lane meta file or ledger line, or ends with a table end line | A waiting row with no holding blocker, a return not marked handled, a table end line without the current hash; at most three blocks per turn | An error lets the stop go ahead and shows `[devenv] lane check error …` on every stop; a lane with no meta file after two minutes is reported as not judged | `## lane-ledger` `off: true`, or `## project-off` `lane-check` (user layer) | Work written nowhere; a false `declared` reason holds for its minutes; evidence that holds but is not the real reason; a hand-written table that keeps the row count; rows of an earlier session are not carried |
| Worker rules (`hook_subagent_start.py`) | A tier agent type the bundle placed starts | Blocks nothing; adds the user and project `## worker-rules` | Over 4000 characters: nothing added, a stderr line, and the doctor warns | `project: off` in the user layer drops the project part | Built-in and plugin agent types get nothing; `omitClaudeMd` is ignored for an agent run as the main session |
| Handoff gates (`check_handoff.py`, `handoff_state.py --resume`) | `CLAUDE_CODE_SESSION_ID` or the file's `**Session:**` is a UUID | A handoff file that leaves out a user message sent after `/handoff`, a Before Handoff line or a review row; `continue: yes` while messages are unrecorded | `WARNING: … not checked: <reason>`; exit codes and `continue:` do not change | No switch | A call by the plugin name `/devenv:handoff` is not seen; a decision reached but never typed is not caught |
| Review round exemption (`exempt-check`) | A gate or the main session asks before a round past the cap | A round with no exactly matching row (with a transcript check, no matching user answer) | Exit 3, 5 or 7; a gate turns it into a block | The project's gate decides whether to call it | The file sits in a folder the model can write: a path the evidence guard does not read can still add a row; the same answer could back a row in another repository |

Every row's limits come from [What the Hooks Do Not Stop](../README.md#what-the-hooks-do-not-stop), [What the Lane Check Does Not Catch](../README.md#what-the-lane-check-does-not-catch) and [Limits](../README.md#limits), which hold the full sentences.

## 8. Out of Scope and Next: What devenv Does Not Do and What Is Not Checked

What devenv does not do:

- It installs no settings (permissions, environment variables). The doctor only reports the names of settings keys you list in `## doctor-settings`.
- It does not remove files it placed when they leave the bundle or when the plugin is uninstalled.
- It picks no model and no effort for the cross critic, and it never calls the outside review tool itself; the project names that command.
- It does not run on Windows.
- It does not measure how much context the enforcement saves; developer mode counts how often enforcement acted.

What has not been checked (from the README):

- Whether a skill's script line opens an approval prompt in an interactive session; headless runs were checked.
- When an interactive session writes the transcript, and whether the paste markers reach the interactive `UserPromptSubmit` input.
- The Stop of in-process teammates, and whether in-process teammates honor `omitClaudeMd`.
- How Claude Code merges two Stop hooks that block at once.
- Whether the model sees the `context N%` notice.

Relation to other plugins:

- Another plugin's Stop hook that blocks for context usage can run next to devenv's. In a turn where the other hook blocked first, the next Stop arrives with `stop_hook_active` and devenv's context check passes it.
- Agent types defined by other plugins keep loading the instruction files, and the SubagentStart hook adds no worker rules to them. `agent-def` looks them up in the plugin's install path.
- The Agent gate checks calls to any type, a plugin's included: a type whose definition pins a model or an effort must be called with those values.
</content>
</invoke>
