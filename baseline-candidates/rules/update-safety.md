# Updating programs that are running (macOS 26 kernel leak)

macOS only: applies only on macOS 26. Gist: a process that keeps running after its executable file was deleted leaks kernel memory every time it handles files.

- **Before** `npm i -g`, `npm update -g`, `brew upgrade`, or running an install script, check whether a process that uses that program is running (`pgrep -fl <name>`). If one is, tell the user and plan the restart after the update together.
- **After** the update, check that no process is running with a deleted executable:
  `/bin/zsh ~/.claude/scripts/kalloc-watch.zsh; tail -1 ~/Library/Logs/kalloc-watch.log`
  If the count is not 0, ask the user to restart those processes (a session resumes with `claude --resume <ID>`).
- Keep the previous keg during upgrades (`HOMEBREW_NO_INSTALL_CLEANUP=1`), and run `brew cleanup` only right after a reboot.
- When Claude Code is a native install, do not reinstall `@anthropic-ai/claude-code` with npm; update with `claude update`.
- Caution: `claude install` in the official install script deletes the npm global copy at once. Switching to another install method carries the same risk.
- Hooks and launchd jobs that run periodically never execute a `#!` script directly; put the interpreter in front (`bash <script>`). Each `#!` execution leaks 1 KB.
