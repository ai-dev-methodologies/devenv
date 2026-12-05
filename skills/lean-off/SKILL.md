---
name: lean-off
description: Turn devenv lean mode, on by default, off for this project (recorded in the state file), including the this-session-only entries set in it. Only the user can run it, by typing /devenv:lean-off; the model cannot invoke it.
disable-model-invocation: true
allowed-tools: Bash(devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/devenv_state.py *)
---

# Lean Mode Off

Lean mode is on by default. The line below has already turned it off for this project: it recorded
`on: false` for the project in the state file and removed the this-session-only entries set in it. A
project inside it with its own entry, such as a nested repository, keeps its own state. `/devenv:lean`
turns it back on:

!`devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/devenv_state.py lean off --cwd ${CLAUDE_PROJECT_DIR} --py ${user_config.python}`

Report the result in one line: `lean off (<scope>)` from the printed JSON line, or the printed
error text as it is. Run nothing else. When a folder above this project still has lean mode on, the
script keeps it on there and records this project as off.

While the project is off, every session start shows `lean-mode: off (by the user, since …)` to the user
on screen. The state file guard refuses a write to the file's full path and a copy, move, install, sync or
unpack aimed at the state folder itself, but not an unpack tool's bundled or long option forms (`-xC`,
`--cd`, `-od`) or an unpack tool outside its list, so an off is shown as well as guarded.
