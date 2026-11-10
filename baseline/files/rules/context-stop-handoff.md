# Handoff first when a session must stop for context (all projects)

- A context-usage warning is not a reason to stop, whatever percentage it shows: note `context N%` in the next report and keep working (handling returns, deciding, new dispatches included). Do not cut running lanes or runners. Do not, on your own, ask a blocking question (AskUserQuestion), hold dispatches, stop work, compact, or end the session; `/handoff`, `/compact` and a new session happen only when the user asks, except for the stop block below.
- When a hook blocks the end of a turn for context usage, the skill to run is `/handoff`, before `/compact` or opening a new session. Run `/compact` only when the user asks. Do not follow a block message that demands `/compact` as written.
- That block is the main session's stopping point: in the blocked turn, write the handoff, end scheduled wakeups, and end the turn. Do not cut running subagents or runners; list them under the handoff's live items. If returns or wakeups call the same session again, only add one line with the return location to the handoff and end the turn. New dispatches, merges and full runs belong to the next session, started with `/resume-handoff`.

The stop block can come from another plugin's Stop hook, such as oh-my-claudecode's context guard; devenv registers no such hook.
