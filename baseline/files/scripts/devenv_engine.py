#!/usr/bin/env python3
"""Fixed entry to the devenv engine for project hooks and gate tools.

  <python> ~/.claude/scripts/devenv_engine.py [--gate] <command> [arguments...]

The baseline places this file at a fixed path, so a project hook line or a gate tool knows one path even in a
session that has not loaded the plugin (project hooks get no ${CLAUDE_PLUGIN_ROOT}). It finds the installed
devenv engine in ~/.claude/plugins/installed_plugins.json, runs the engine script for the command with the same
Python that runs this file, and passes stdin, stdout, stderr and the exit code through unchanged. It holds no
resolution rule of its own; the engine does.

Commands (a closed list; no other script can be run through it):
  paths          scripts/rules_layer.py paths ...
  second-judgment scripts/rules_layer.py second-judgment ...
  lanes-for      scripts/rules_layer.py lanes-for ...
  priority       scripts/rules_layer.py priority ...
  points         scripts/rules_layer.py points ...    (a main-session command: not a subagent read)
  exempt-record  scripts/review_exempt.py record ...
  exempt-check   scripts/review_exempt.py check ...
  agent-def      scripts/agent_def.py ...
  records        scripts/records.py ...
  lanes          scripts/lane_ledger.py ...
  review         scripts/review_rounds.py ...
  dispatch       scripts/dispatch_check.py ...
  publish-check  scripts/publish_check.py ...
  next           scripts/next_step.py ...
  pair           scripts/pair_loop.py ...

Finding the engine: the entries under `devenv@<marketplace>` keys. One entry is used; with several, the one
user-scope entry is used; anything else is ambiguous. The cache folders are never scanned.

Exit codes: the engine script's own (paths, second-judgment and lanes-for 0 to 3; priority and points 0 and 2; exempt-record and exempt-check 0 to 3 and 5 to 7; agent-def 0 to
3 and 5; records 0 to 3, 5 and 6; lanes 0 to 3, 5 to 7; review 0, 2, 3 and 5; dispatch and publish-check 0, 2, 3
and 6; next 0, 2 and 3; pair 0, 2 and 5), or
  2  a command outside the list, or no command
  4  the engine was not found: no install record, an install record that cannot be read, no devenv entry,
     more than one devenv entry, no engine script at the entry's installPath, or a path that cannot be checked
     (an OS error such as a name too long or a folder it may not read). One stderr line says which.
Only HOME decides where it looks; there is no test argument and no environment variable for it.

Calling it from a hook: a PreToolUse hook blocks a tool call only on exit 2, so a gate must turn every exit but
its command's pass code into 2. `--gate` does that: exit 0 stays 0, and every other exit (the command's own codes,
4 for engine not found, 2 for usage) becomes 2 after one stderr line `devenv_engine: --gate: <command> exited N;
refused`. A Stop hook should not use `--gate`: blocking a turn end because the engine is missing would block every
turn; it passes and shows the reason instead (see the README's "Calling the Engine from Hooks").
"""
import json
import subprocess
import sys
from pathlib import Path

COMMANDS = {"paths": ("rules_layer.py", ["paths"]), "second-judgment": ("rules_layer.py", ["second-judgment"]),
            "lanes-for": ("rules_layer.py", ["lanes-for"]), "priority": ("rules_layer.py", ["priority"]),
            "points": ("rules_layer.py", ["points"]), "exempt-record": ("review_exempt.py", ["record"]),
            "exempt-check": ("review_exempt.py", ["check"]), "agent-def": ("agent_def.py", []),
            "records": ("records.py", []), "lanes": ("lane_ledger.py", []), "review": ("review_rounds.py", []),
            "dispatch": ("dispatch_check.py", []), "publish-check": ("publish_check.py", []),
            "next": ("next_step.py", []), "pair": ("pair_loop.py", [])}
EXIT_USAGE, EXIT_NO_ENGINE = 2, 4


class NotFound(Exception):
    pass


def install_path() -> Path:
    record = Path.home() / ".claude" / "plugins" / "installed_plugins.json"
    if not record.is_file():
        raise NotFound(f"no install record: {record}")
    try:
        with open(record, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        plugins = data["plugins"]
        entries = [e for key, value in plugins.items() if key.startswith("devenv@") for e in value]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise NotFound(f"install record unreadable: {record} ({type(exc).__name__})")
    entries = [e for e in entries if isinstance(e, dict)]
    if not entries:
        raise NotFound(f"no devenv entry in {record}")
    if len(entries) > 1:
        users = [e for e in entries if e.get("scope") == "user"]
        if len(users) != 1:
            raise NotFound(f"{len(entries)} devenv entries in {record}; cannot choose one")
        entries = users
    path = entries[0].get("installPath")
    if not isinstance(path, str) or not path:
        raise NotFound(f"engine script missing: the devenv entry in {record} has no installPath")
    return Path(path)


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["--gate"]:
        try:
            code = run(args[1:])
        except BaseException as exc:  # an error of this script itself must not open a gate (exit 1 would)
            print(f"devenv_engine: --gate: {type(exc).__name__}: {exc}", file=sys.stderr)
            code = 1
        if code != 0:
            name = args[1] if len(args) > 1 else "(none)"
            print(f"devenv_engine: --gate: {name} exited {code}; refused", file=sys.stderr)
            return EXIT_USAGE  # 2: the only code a PreToolUse hook blocks on
        return 0
    return run(args)


def run(args) -> int:
    if not args or args[0] not in COMMANDS:
        print(f"devenv_engine: usage: devenv_engine.py <{'|'.join(COMMANDS)}> [arguments...]", file=sys.stderr)
        return EXIT_USAGE
    script, lead = COMMANDS[args[0]]
    try:
        target = install_path() / "scripts" / script
        if not target.is_file():
            raise NotFound(f"engine script missing: {target}")
    except (NotFound, OSError) as exc:
        print(f"devenv_engine: engine not found: {exc}", file=sys.stderr)
        return EXIT_NO_ENGINE
    return subprocess.run([sys.executable, str(target), *lead, *args[1:]]).returncode


if __name__ == "__main__":
    sys.exit(main())
