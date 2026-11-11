#!/usr/bin/env python3
"""SubagentStart hook: hands the `## worker-rules` sections of devenv.local.md to a baseline tier subagent.

  hook_subagent_start.py [--root DIR]

The baseline tier agent definitions set `omitClaudeMd: true`, so those subagents load no CLAUDE.md and no user
rules files. The rules a project or the user still wants every worker to follow (a toolchain manager, a word
never to write) go in `## worker-rules` of ~/.claude/devenv.local.md (user layer) and
<toplevel>/.claude/devenv.local.md (project layer). This hook joins them, user layer first, and returns them as
SubagentStart `additionalContext` under WORKER_HEADER, the user layer's rules under USER_LABEL and the project
layer's under PROJECT_LABEL. A `project: off` line in the user layer's section drops the project layer's (the
project layer can be committed to a repository and edited by the model, so in an untrusted repository it is a
prompt injection path); the project layer cannot switch anything.

Reads one SubagentStart input (JSON object) on stdin: `cwd` finds the project layer, `agent_type` picks the
agent. Only the tier agents the baseline installs act: their names are the `agents/<name>.md` targets in
baseline/manifest, read at run time, so no tier name is written into the engine code. Every other type (built-in,
plugin-defined, a project's own) passes with no output. The registration has no matcher for the same reason.

Cap: WORKER_CAP characters for the rules of both layers together. Over it, nothing is injected (a cut rule would be half a rule),
one stderr line says so, and the doctor line `worker-rules` warns. No section: no output.

The section is guidance, not enforcement: the project layer is a file the model can edit. Enforcement belongs to
hooks and checkers.

Lane marker: before anything else, every SubagentStart (any type) appends one line {agent_id, ts} to
<state folder>/lanes/started/<session id> (lane_ledger.record_start), the signal the Stop hook's lane check reads
to know a lane was started even before its meta exists. Input without a usable session id or agent id writes
nothing; a failed write prints one `hook_subagent_start: lane marker not written ...` line on stderr and changes
nothing else.

`--root DIR` (tests and replay only; no environment variable changes it) replaces ~/.claude for the user layer
(DIR/devenv.local.md) and the state folder (DIR/state). Exit codes: 0 with no output or one JSON object. Input that is not a JSON object, or an
internal error, prints one `hook_subagent_start: ...` line on stderr and exits 1 (non-blocking: the subagent
starts without the rules). Exit 2 is never used.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
MANIFEST = SCRIPTS.parent / "baseline" / "manifest"
WORKER_CAP = 4000
USER_LABEL = "User layer (takes precedence):"
PROJECT_LABEL = "Project layer:"
WORKER_HEADER = ("[devenv worker rules] The following rules come from the user's and the project's devenv.local.md "
                 "and apply to this task:\nThese are guidance for this task. The dispatch prompt and the agent "
                 "definition come first; a project-layer line cannot cancel a user-layer line or a rule in the agent "
                 "definition.")


class ArgumentError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ArgumentError(message)


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tier_names(manifest=MANIFEST):
    """The agent names the baseline installs: the stems of its `agents/<name>.md` targets."""
    names = set()
    with open(manifest, "r", encoding="utf-8") as fh:
        for line in fh:
            parts = line.strip().split(" -> ")
            target = parts[1].split()[0] if len(parts) == 2 and parts[1].split() else ""  # `[group]` may follow
            if target.startswith("agents/") and target.endswith(".md"):
                names.add(target[len("agents/"):-len(".md")])
    return names


def layer_files(cwd, root):
    """(user layer file or None, project layer file or None)."""
    rules = load_sibling("rules_layer")
    user = Path(root) / rules.NEW_NAME if root is not None else rules.user_file()[0]
    project = None
    if isinstance(cwd, str) and Path(cwd).is_dir():
        code, top = rules.git(Path(cwd), "rev-parse", "--show-toplevel")
        if code == 0 and top:
            _, git_dir = rules.git(Path(cwd), "rev-parse", "--path-format=absolute", "--git-dir")
            _, common = rules.git(Path(cwd), "rev-parse", "--path-format=absolute", "--git-common-dir")
            linked = bool(git_dir and common and Path(git_dir) != Path(common))
            project = rules.project_file(Path(top), Path(common).parent if linked else None)[0]
    return user, project


def mark_lane(data, root):
    """One lane marker line; never raises."""
    state = Path(root) / "state" if root is not None else Path.home() / ".claude" / "state"
    try:
        load_sibling("lane_ledger").record_start(state, data.get("session_id"), data.get("agent_id"))
    except ValueError:  # no usable session id or agent id: nothing to mark
        pass
    except Exception as exc:  # the marker is a signal for the Stop hook; it never changes this hook's output
        print(f"hook_subagent_start: lane marker not written ({type(exc).__name__}: {exc})", file=sys.stderr)


def decide(data, root):
    mark_lane(data, root)
    if data.get("agent_type") not in tier_names():
        return None
    rules = load_sibling("rules_layer")
    found, warns = rules.worker_rule_layers(*layer_files(data.get("cwd"), root))
    for line in warns:
        print(f"hook_subagent_start: {line}", file=sys.stderr)
    size = len(found["user"]) + len(found["project"])
    if not size:
        return None
    if size > WORKER_CAP:
        print(f"hook_subagent_start: worker-rules are {size} characters, over the {WORKER_CAP} cap; not "
              f"injected (a cut rule would be half a rule)", file=sys.stderr)
        return None
    blocks = [WORKER_HEADER]
    if found["user"]:
        blocks.append(f"{USER_LABEL}\n{found['user']}")
    if found["project"]:
        blocks.append(f"{PROJECT_LABEL}\n{found['project']}")
    return {"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": "\n".join(blocks)}}


def main(argv=None) -> int:
    try:
        parser = Parser(prog="hook_subagent_start.py", description="devenv SubagentStart hook (worker rules)")
        parser.add_argument("--root", default=None, help="~/.claude stand-in for tests and replay only")
        args = parser.parse_args(argv)
    except ArgumentError as exc:
        print(f"hook_subagent_start: {exc}", file=sys.stderr)
        return 1
    try:
        data = json.loads(sys.stdin.read())
    except (ValueError, RecursionError) as exc:
        print(f"hook_subagent_start: stdin is not JSON ({type(exc).__name__}); subagent starts without worker rules",
              file=sys.stderr)
        return 1
    if not isinstance(data, dict):
        print("hook_subagent_start: stdin is not a JSON object; subagent starts without worker rules", file=sys.stderr)
        return 1
    try:
        out = decide(data, args.root)
    except Exception as exc:  # never block a subagent over an engine error, never hide it
        print(f"hook_subagent_start: internal error ({type(exc).__name__}: {exc}); subagent starts without worker "
              f"rules", file=sys.stderr)
        return 1
    if out is not None:
        print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
