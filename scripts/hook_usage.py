#!/usr/bin/env python3
"""UserPromptExpansion and PreToolUse(Skill) hook: one usage line per call of a skill of this plugin.

  hook_usage.py [--root DIR]

A skill the user types (`/devenv:<skill>`, the input's `command_name`, when its `command_source` is `plugin`) is a line
with mode `typed`, a skill the model calls (the Skill tool, `tool_input.skill`; in a subagent too) one with mode
`model`. Only the full name `devenv:<skill>` counts, where <skill> is a folder under skills/ that holds a SKILL.md, read
when the hook runs: a new skill needs nothing here. The line's name is taken from that list, never from the input, and
of the input only the session id and `cwd` go with it (the format: usage_log.py). A name without the prefix is not
recorded: a command of the user with the same name sends the same input.

`--root DIR` (tests and replay only) is the state folder developer mode is read in and the record is written under.

The hook says nothing and exits 0 whatever happens (unreadable input, another event or argument, a record module that
does not load): another exit code or any output could block or change the skill call.
"""
import importlib.util
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
PREFIX = "devenv:"  # the name in .claude-plugin/plugin.json


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def called(data):
    """(the name the call gives, mode), or (None, None) for another event or tool, or a typed name not of a plugin."""
    event = data.get("hook_event_name")
    if event == "UserPromptExpansion" and data.get("command_source") == "plugin":
        return data.get("command_name"), "typed"
    if event == "PreToolUse" and data.get("tool_name") == "Skill":
        return data["tool_input"].get("skill"), "model"
    return None, None


def note(argv):
    if argv and not (len(argv) == 2 and argv[0] == "--root" and argv[1]):
        return  # an argument this hook does not know: a record must not land in the real state folder by mistake
    data = json.loads(sys.stdin.buffer.read())
    name, mode = called(data)
    skills = (p.name for p in sorted((SCRIPTS.parent / "skills").iterdir()) if (p / "SKILL.md").is_file())
    skill = next((s for s in skills if name == PREFIX + s), None)
    if skill is None:
        return
    cwd = data.get("cwd")
    load_sibling("usage_log").record("skill", skill, mode=mode, session_id=data.get("session_id"),
                                     cwd=cwd if isinstance(cwd, str) else None, root=argv[1] if argv else None)


def main(argv=None) -> int:
    try:
        note(sys.argv[1:] if argv is None else argv)
    except BaseException:  # whatever happens, the skill call goes on as it was
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
