#!/usr/bin/env python3
"""SubagentStart hook: hands the `## worker-rules` sections of devenv.local.md to a subagent that loads no CLAUDE.md.

  hook_subagent_start.py [--root DIR]

An agent definition that sets `omitClaudeMd: true` (the baseline's tier definitions do) starts its subagents with no
CLAUDE.md and no user rules files. The rules a project or the user still wants every worker to follow (a toolchain
manager, a word never to write) go in `## worker-rules` of ~/.claude/devenv.local.md (user layer) and
<toplevel>/.claude/devenv.local.md (project layer). This hook joins them, user layer first, and returns them as
SubagentStart `additionalContext` under WORKER_HEADER, the user layer's rules under USER_LABEL and the project
layer's under PROJECT_LABEL. A `project: off` line in the user layer's section drops the project layer's (the
project layer can be committed to a repository and edited by the model, so in an untrusted repository it is a
prompt injection path); the project layer cannot switch anything.

Reads one SubagentStart input (JSON object) on stdin: `cwd` finds the project layer and the project definitions,
`agent_type` picks the agent. The rules go to a subagent whose agent_type is the name of a project or user definition
(agent_def.py) with `omitClaudeMd: true` (one readable definition of that name that sets it is enough), and to a lane
started with a `name`: Claude Code reports that name as the agent_type, and where the Agent gate is on it lets a name
through only on a type that pins model and effort, as `<task>-<model>-<effort>` with those pins, so a lane named
that way gets the rules when such a definition pins the same model and effort, whatever type the lane runs. By its
type name nothing else gets them (built-in and plugin-defined types, a definition that reads CLAUDE.md, a name of
another shape passes with no output). A definition whose frontmatter cannot be read
does not withhold the rules from its own type name or from a lane name; one stderr line says so, and the definition
is matched by its file name, not by its `name:` line. If the definition folders cannot be listed at all, every agent
type gets the rules and one stderr line says so. Where the Agent gate is off for a repository a name is not held to
that shape, so a lane gets the rules there only when its name happens to have it. The registration has no matcher for
the same reason.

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
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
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


NAME_RE = re.compile(r"(?P<task>[a-z0-9]+(?:-[a-z0-9]+)*)-(?P<model>[a-z]+)-(?P<effort>low|medium|high|xhigh|max)")  # hook_agent.NAME_RE: a lane name the Agent gate lets through


def pin_matches(pinned: str, token: str) -> bool:
    pinned, token = pinned.strip().lower(), token.strip().lower()
    return pinned == token or token in re.split(r"[-_.:@\s]+", pinned)  # hook_agent.model_matches


def omits_claude_md(kind, cwd, claude):
    """True when a subagent of this agent type loads no CLAUDE.md: its type is the name of a project or user
    definition (agent_def.local_definitions: project folders first, then the user's) of which one readable
    definition sets `omitClaudeMd: true`, or its type is a lane name `<task>-<model>-<effort>` and such a definition
    pins that model and effort (a lane name is looked at even when a definition of the same name does not set it).
    A definition that cannot be read answers True (the rules are guidance and harm nothing where CLAUDE.md is read
    too), with one stderr line: the first definition of the type itself, or, for a lane name no readable definition
    pins, an unreadable definition of any name (it may be the one the name points at). So does a definitions list
    that cannot be made at all (an entry of a definitions folder the hook may not stat): True for every type, with one
    stderr line. Plugin definitions are not read: a plugin type gets nothing, as before."""
    ad = load_sibling("agent_def")
    try:
        local = ad.local_definitions(cwd, claude)
    except Exception as exc:  # an entry the hook may not stat (a link into a locked folder) must not end the hook
        print(f"hook_subagent_start: definitions unreadable ({type(exc).__name__}); worker rules not withheld",
              file=sys.stderr)
        return True
    same = [d for d in local if ad.fold(d.name) == ad.fold(kind)]
    if same:
        if same[0].problem:
            print(f"hook_subagent_start: definition of {kind} unreadable ({same[0].problem}); worker rules not "
                  f"withheld", file=sys.stderr)
            return True
        if any(not d.problem and ad.describe(d.fields)["omitClaudeMd"] is True for d in same):
            return True
    named = NAME_RE.fullmatch(kind)
    if named is None:
        return False
    seen, broken = set(), []
    for d in local:  # the first readable definition of a name is the active one
        if d.problem:
            broken.append(d)
            continue
        key = ad.fold(d.name)
        if key in seen:
            continue
        seen.add(key)
        pins = ad.describe(d.fields)
        if (pins["omitClaudeMd"] is True and isinstance(pins["model"], str) and isinstance(pins["effort"], str)
                and pin_matches(pins["model"], named["model"]) and pins["effort"].strip().lower() == named["effort"]):
            return True
    if broken:  # an unreadable definition may be the one this lane name points at
        print(f"hook_subagent_start: definition of {broken[0].name} unreadable ({broken[0].problem}); worker rules "
              f"not withheld for lane {kind}", file=sys.stderr)
        return True
    return False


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
    kind = data.get("agent_type")
    if not isinstance(kind, str) or not kind.strip():
        return None
    cwd = data.get("cwd")
    cwd = Path(cwd) if isinstance(cwd, str) and Path(cwd).is_dir() else Path.cwd()
    claude = Path(root) if root is not None else Path.home() / ".claude"
    if not omits_claude_md(kind.strip(), cwd.resolve(), claude):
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
    load_sibling("devenv_state").utf8_stdin()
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
        # ASCII escapes: a character the stdout encoding cannot write (a lone surrogate from a file name, a narrow locale) must not end the hook and drop the decision
        print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
