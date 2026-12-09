# Resume-handoff step file: live

Read at Step 3 of SKILL.md, once, when a `live subagent:` line was printed or the file read in Step 2 lists a Live subagents or Live runners item. The Read is outside the call list and the read bound of the Steps 0–3 table and counts in `read N` of the `TOOLS USED` line. A file the read-only agent reports missing is a briefing warning: `WARNING: <path> not found`.

## Step 3 Judging the live work

For each item under `Live subagents` and `Live runners`, take one status:

- `running`: still in progress
- `running?`: possibly still in progress; not confirmed
- `returned`: finished, and its result is at the recorded location
- `lost`: neither running nor returned

Judge by these rules:

| Item | Rule |
|---|---|
| Subagent | `ListAgents` shows it running: `running`. Otherwise the status on the item's `live subagent:` line (`returned`, `running?`, or `lost`) is used as printed; no agent judges a subagent again. A `running?` item is never re-dispatched |
| Runner or jobs item | The project layer's `runner-completion` decides. Without it: `returned` when the observation `done-when` points at (a log's last line, a state file, a jobs result file) shows completion; `result` existing is not a condition, because `after-return` is what creates it. Otherwise `running` if the item's own evidence shows it still progressing (for example a recently modified log), else `lost` |

An item under `Live scheduled` (monitor, cron, wakeup) has no result path, so Step 3 does not judge
it; the briefing lists it with its `fires-at` and `done-when`.

Use only read-only checks: the `live subagent:` lines and `ListAgents` for subagents; for runners,
the one read-only agent from the Step 0 table reads the recorded output file, marker, or log path
and reports each item's status with the line that decides it. Never stop, restart, or
re-dispatch anything in this step.
