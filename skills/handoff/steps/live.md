# Handoff step file: live

Read at Step 2 of SKILL.md, once, when a subagent, a runner or a scheduled wait is running or was spawned in this session.

## Step 2 Live fields

Live work comes from the conversation, not from the script, and the three Live fields are always
written, inside a git repository or not. Write `Live subagents`, `Live
runners`, and `Live scheduled` (monitor, cron, and wakeup waits that have no result path) as three
separate fields, each `none` or a list of items. Subagent and runner items have six keys; a
scheduled item has the same keys with `fires-at` in place of `result`:

| Key | Value |
|---|---|
| `name` | Subagent and runner: `<name> (<id>)`, the id in parentheses being the agent id, task id, shell id, or PID (required; the checker looks for it, and the next session finds the subagent transcript `agent-<id>.jsonl` by it). Scheduled: the name of the wait |
| `does` | What it is doing |
| `decision` | The decision it serves: a `What` value from the Decisions table, or a design file path |
| `result` | Absolute path where the result lands (subagent: its transcript `subagents/agent-<id>.jsonl` inside the folder named by the `transcript:` path without `.jsonl`, or the file it writes its result to; runner: log file) |
| `fires-at` | Scheduled only: the time or trigger at which it fires |
| `done-when` | The one observation that means it has returned (a log's last line, a marker file, a transcript stop reason) |
| `after-return` | What to do once it has returned |
| `started`, `expected-by` | Optional: spawn time and expected return time. Not checked |

`result` must be an absolute path (`/…`, `~/…`, or a Windows `C:\…`, `C:/…`, `/c/…`, `/mnt/c/…`
path), never a sentence. A `result` under `.claude/jobs/` fails the checker, because that location
is cleaned up automatically. A `result` under `/tmp/claude-` or `/private/tmp/claude-` (background
task output) fails the same way. For a finished item whose result sits there, copy the result to a
durable location (for example `<handoff folder>/results/<short-id>-<name>.md`, written with Write while the `handoff folder:` line says `ok` or `home`)
and put the copy's path in `result`. For an item still running whose output will land there, put
the jobs path in `done-when` (where to watch), put the durable destination in `result`, and make
the first step of `after-return` "copy the jobs result to `result`". The next session judges live
work from those paths alone.

A subagent transcript path is built from the `transcript:` line of Step 0: the folder is that path
without `.jsonl`, and the file is `subagents/agent-<id>.jsonl` inside it. Never guess the folder. When
the line reads `none (not found)` or is absent, have the subagent write its result to an absolute
path, and record that path as `result`.

A `Live subagents` item also has a required seventh key, `resume-from`; runner and scheduled items do not. Its
value is three cells joined by ` · `: the absolute path of the working tree the lane works in (`tree=none` when it
has none), the absolute path of the file it has written so far (`none` when there is none; never under
`.claude/jobs/` or `/tmp/claude-`), and the steps that remain. The third cell may hold ` ·` itself. When a lane is
cut off with no return, the next session re-dispatches it from this value instead of starting over. The checker
fails a `Live subagents` item without it when the handoff is written, and prints the form
`resume-from: <tree absolute path or tree=none> · <return file absolute path or none> · <remaining steps>`; an item
carried over from the previous handoff needs it too. Example:

```
  - name: review-high (a1b2c3d4)
    ...
    after-return: fold the findings into the Decisions table
    resume-from: /work/trees/review-a · /work/results/review-a-part1.md · rerun the second half, then fold it in
```
