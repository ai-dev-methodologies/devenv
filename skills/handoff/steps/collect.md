# Handoff step file: collect

Read at Step 0 of SKILL.md, once, after the rules files. It explains the lines the Step 0 script prints and covers Steps 1 and 2.

## Step 0 output lines and rules layers

It prints toplevel, the `project key:` (the main worktree's top level for a linked worktree, the
top level for a git repository, the cwd outside git), whether the cwd is a linked worktree, the two
rules file paths, branch, upstream ahead/behind, a one-line git status summary, the
lockfile-changed flag, a `diffstat:` line, a `head:` line (the short commit id, or `none`), a
`previous handoff:` line (the most recent handoff of the same project key, or `none`; a candidate
for the `**Continues:**` header), a `history file:` line (the path of this project's history file
followed by `(exists)` or `(new)`, printed even when the file does not exist yet), a `handoff folder:` line (the handoff folder and its state: `ok`, `home` outside git, or `refused: <reason>`) and, when it is not refused, a `handoff file folder:` line, and optionally a
`context-budget:` line. The status block never lists file names: the full list goes to the file
named on the `status file:` line.

When `CLAUDE_CODE_SESSION_ID` is set to a UUID, it also prints two lines after the state block, git
or not: `session id: <uuid>` and `transcript: <absolute path | none (not found)>`. The `session id:`
value goes into the `**Session:**` header (Step 5). The `transcript:` path is this session's
transcript file; Step 2 derives the subagent result paths from it. Without the variable neither line
is printed, and the header reads `**Session:** none`.

The script also prints one `lean-mode:` line from the lean skill's state file `~/.claude/state/lean-mode.json`
(`on (default)` when the file is missing or holds no entry for this project, `on (since <UTC time>)`, `on` (when
`since` is not a strict UTC time), `off (by the user, since <UTC time>)` after `/devenv:lean-off`, or `unknown`)
before the `context-budget:` line; the resumed session reads the same file again, so the file does not record it.

Read the rules files it names, in this order, with the `Read` tool before anything else:

1. `user rules file: <path|none>`: `~/.claude/devenv.local.md`, falling back to
   `~/.claude/handoff-rules.local.md`, the user's own operating rules. It has no section restriction.
2. `rules file: <path|none>`: `<toplevel>/.claude/devenv.local.md` (then the main worktree's),
   falling back to `.claude/handoff-rules.local.md` in the same order, the project's rules.

When both names exist in one layer the script uses `devenv.local.md` and prints
`WARNING: both .claude/devenv.local.md and .claude/handoff-rules.local.md exist; using devenv.local.md`
(`~/.claude/` paths for the user layer). The project file is local: put the line
`.claude/devenv.local.md` in `.gitignore` (`/devenv:doctor init-project` creates the file and shows
the line). In `devenv.local.md`, sections that belong to other devenv parts (the cycle override ids,
`lean-limits`) print no warning; this command does not apply them.

**Rules apply in the order core, then user, then project.** A later layer wins wherever it
differs from an earlier one; everything it does not change still follows this file. The project
layer may change only the four override points below, each as a `## <id>` section. For any other
`## ` section the script prints `WARNING: rules file section outside override points: <title>`;
that section is not applied.

| Override point | What the project layer decides |
|---|---|
| `runner-completion` | How a running runner's completion is judged (read by `/resume-handoff`) |
| `state-files` | Extra state or design files to read |
| `forbidden-writes` | Paths this command must never write |
| `values` | Item-unit name, session file size cap, short-id format |

`/resume-handoff` runs the same script with `--resume`. Whatever this step prints is what the next
session will compare against, so `Session State` is written from this output and nothing else.

## Step 1 details

Before writing, collect:

- Files modified this session (recall from the conversation; the `status:` and `diffstat:` lines
  from Step 0 give the totals; when the names are needed, Read the file named on `status file:`)
- What was attempted, what failed, and the exact reason each failure happened
- Approaches that were consciously rejected, and why they were rejected
- Claims the user made about the system that are not visible in the code
- The goal chain. When this session started with `/resume-handoff`, take `Goal (carried)` from
  that handoff's section and copy it verbatim; Read that file again if it is no longer in context.
  Do not re-summarize it. Change `Goal` or `Done-when` only when the user said to change them, and
  keep the user's quote. Carry only the constraints that open work still depends on into `Constraints`, each with the name of the decision or document that is its basis on the same line; the rest of the previous `Constraints` and `Changes` is stored in the history file by the command in Step 5 and is not copied here.
  When the session did not start from a handoff,
  the user's own words in this session become `Goal` (quote them), `Done-when`, and `Constraints`
- Whether the requirement changed during the session, and in what order
- The unresolved `Live` items of the previous handoff (the file `**Continues:**` will name; Read it
  again if needed). Each one is copied into this handoff or closed into the history file (key = its
  id), so it never drops out of the chain silently
- Work still running in the background: call `ListAgents` to see which subagents are running now
  (skip the call when the tool is not available), then collect each subagent, runner, and scheduled
  wait (monitor, cron, wakeup): its id, what it is doing, when it was spawned and when it should
  return (`started`, `expected-by`), and where its result will land (transcript, output file, or
  log path). Record only; do not stop or restart anything
- For every open work item and every decision, three lines: **what** (the end state), **why**
  (the user's own words, quoted), **how** (the mechanism and files). A title or action list alone
  is incomplete; the next session will shrink it into a smaller task than the one decided. In the
  `Why` cell of Decisions Made and the why line of an open item, quote the user's words as they were
  said; a reason that is the agent's own judgment starts with `agent:`
- A design the user settled in conversation that is not yet in a durable project file (plan or
  design note): write it to that file first, then point the handoff at the path. Designs that live
  only in the conversation are what a handoff loses

**Which items go in the file (every section, not only live work):** write an item when the next session needs it to carry on the work now in progress or to understand a decision that work depends on. An item that has finished and that no open work leans on is not written, not even as a pointer line; it stays in the history file. Never write an item only because the previous handoff had it.

An item that fails that test is forgotten with a record: take it out of the handoff body and append one line to the history file (Step 5). `What Did NOT Work`, `Discarded Hypotheses`, `Constraints` and `Changes` are not moved to the history file by hand: after the file is written, one command stores the items of the previous handoff there, and none of them is written back into this file (end of Step 5).

Read a file before asserting its state when the session has been compacted three or more times
(for the Uncommitted field, that file is the one named on `status file:`). Degraded memory is the
main source of wrong handoffs.

## Step 2 details

No further shell command. Map the Step 0 lines onto the fields:

| Step 0 line | Session State field |
|---|---|
| `toplevel: not a git repository` | keep Session State; write `n/a` in **Branch**, **Uncommitted changes**, **Unpushed commits**, **Lockfile changed**, and **HEAD** |
| `branch:` | **Branch** |
| `upstream: … ahead N behind M` / `upstream: none` | **Unpushed commits** (`N` · "none" · "no upstream configured") |
| `status:` + `status file:` + `diffstat:` | **Uncommitted changes**: names of the files this session changed, then the count of the rest (`status:` gives the total; the full list is in `status file:`) |
| `lockfile changed:` | **Lockfile changed** |
| `head:` | **HEAD** (`none` when it prints `none`) |

Never invent a value. Do not collect listening ports, Docker state, migration status, or CI
results; they cost network and database calls, and several of the usual commands are Linux-only.
