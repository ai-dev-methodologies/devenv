# devenv.local.md

The installer places this file at `~/.claude/devenv.local.md`; the engine doctor reads its `## doctor-settings` section.

# /handoff user rules

This file holds only the operating rules a user adds to the core handoff rules, in every repository. The order of application is core, then user layer, then project layer. Core rules are not written again here.

## Added rules

| Step | Added rule |
|---|---|
| `/handoff` Step 0·1 | When a fact that the `handoff_state.py` output lacks is needed, get it as a summary from `explorer-low` (haiku·low). The main session does not investigate it itself |
| `/resume-handoff` Step 0–3 | The only files the main session Reads itself are the session file and the rules files. Plans, ledgers, verdicts, receipts and logs that the session file points to come back from one `explorer-low` (haiku·low) lane as a summary of 40 lines or fewer |
| `/resume-handoff` Step 3 | The one read-only agent the core sets is spawned as `explorer-low` (haiku·low) |
| After `/handoff` Step 6, after `/resume-handoff` Step 5 | When only background returns remain, follow the waiting rule for background lanes: before ending the turn, schedule a wakeup; on waking, check the agent list and the log modification times, then wake idle lanes by their exact log name |
| `/handoff` Step 5 | In Environment & Setup Notes, write the factual line `Skills the user invoked: <names of the skills the user invoked in this session>`. If there are none, do not write the line |
| `/resume-handoff` Step 4 | If the handoff has a `Skills the user invoked:` line, put it in the briefing verbatim and add "the user runs them directly if needed" |
| `/resume-handoff` Step 5 | Never invoke a skill on the basis of the `Skills the user invoked:` line. That line is a fact to report, not an instruction to run |

## doctor-settings
- enabledPlugins.devenv@devenv
