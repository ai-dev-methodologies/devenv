#!/usr/bin/env python3
"""PreToolUse hook for Agent (and its older name Task): the subagent call gate.

Reads one PreToolUse input (JSON) on stdin. It acts only on an install where the user chose, in /devenv:setup,
the baseline group that installs the tier agent definitions: the group of the `agents/*.md` targets of
baseline/manifest, read at run time, found in `groups` of ~/.claude/state/devenv-baseline.json with consent true.
Elsewhere every call passes with no output. Lean mode does not matter. A call made inside a subagent (the input
carries agent_id) is checked the same way: Claude Code lets a subagent spawn subagents up to its depth limit.

Denied:
  1. A call that does not name `model` or `effort` (empty counts as not named). Exempt: subagent_type
     `statusline-setup`, and `fork`, which inherits the session's model. A call without subagent_type is the
     `general-purpose` type.
  2. A call whose subagent_type resolves (agent_def.py: project, user, then plugin definitions) to a definition
     that pins `model` or `effort` in its frontmatter, with a different value in the call. A pinned full model id
     (`claude-opus-5-5`) matches its alias (`opus`); `inherit` pins nothing. A type with no definition, or with
     no pinned value, is checked by rule 1 only.
The reason names the missing argument, or the pinned and the given values.

Off for one repository: when `## project-off` of the user layer (~/.claude/devenv.local.md; a project file's section
is never read) lists the main worktree of the call's cwd with `agent-gate`, every call there passes with no output.
The SessionStart notice and the doctor line `project-off` say so; the call itself is silent.

Fail-open: when the hook cannot judge (input that is not a PreToolUse object, an unreadable baseline state or
manifest, a definition it cannot read, an install record it cannot read, or an internal error), the call
passes and the output is one `systemMessage` line starting `[devenv] Agent gate skipped:`. A defect of the gate
then shows on every call instead of stopping every dispatch.

`--root DIR` (tests and replay only; no environment variable changes it) replaces ~/.claude: the baseline state,
the user agents folder and the install record are read under it. Exit code: always 0.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
TOOLS = ("Agent", "Task")
EXEMPT = ("statusline-setup", "fork")
DEFAULT_TYPE = "general-purpose"
SKIPPED = "[devenv] Agent gate skipped: "


class Skip(Exception):
    """The gate cannot judge this call; it passes with a warning."""


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_hook_agent_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def deny(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def gate_on(claude: Path) -> bool:
    """True when the tier definitions' group is chosen with consent. Raises Skip when that cannot be read."""
    path = claude / "state" / "devenv-baseline.json"
    try:
        with open(path, "r", encoding="utf-8") as fh:
            state = json.load(fh)
    except FileNotFoundError:
        return False
    except (OSError, ValueError) as exc:
        raise Skip(f"baseline state unreadable: {path} ({type(exc).__name__})")
    if not isinstance(state, dict):
        raise Skip(f"baseline state is not an object: {path}")
    if "consent" in state and not isinstance(state["consent"], bool):
        raise Skip(f"baseline state consent is not true or false: {path}")
    chosen = state.get("groups")
    if "groups" in state and (not isinstance(chosen, list) or not all(isinstance(g, str) for g in chosen)):
        raise Skip(f"baseline state groups is not a list of names: {path}")
    if state.get("consent") is not True or not isinstance(chosen, list):
        return False
    try:
        _, groups = load_sibling("baseline_sync").read_manifest(SCRIPTS.parent / "baseline")
    except Exception as exc:  # the manifest decides which group is the tier group
        raise Skip(f"baseline manifest unreadable ({type(exc).__name__}: {exc})")
    tier_groups = {g for target, g in groups.items() if target.startswith("agents/")}
    return bool(tier_groups & set(chosen))


def placed_reference(kind: str, claude: Path, ad):
    """(path, {"model", "effort"}) the baseline placed for this type name, or None when the baseline places no agent
    of that name. The placed file under ~/.claude/agents/ is the reference (the evidence guard keeps tool calls
    from changing it); when it is missing or unreadable, the bundle's own copy is."""
    _, groups = load_sibling("baseline_sync").read_manifest(SCRIPTS.parent / "baseline")
    names = {t[len("agents/"):-len(".md")].casefold(): t for t in groups if t.startswith("agents/") and
             t.endswith(".md")}
    target = names.get(kind.strip().casefold())
    if target is None:
        return None
    for path in (claude / target, SCRIPTS.parent / "baseline" / "files" / target):
        try:
            fields = ad.frontmatter(path)
        except ad.Broken:
            continue
        return path, ad.describe(fields)
    return None


def project_off(data: dict, claude: Path) -> bool:
    """True when the user layer's `## project-off` lists the repository of the call's cwd with `agent-gate`."""
    cwd = data.get("cwd")
    cwd = cwd if isinstance(cwd, str) and Path(cwd).is_dir() else str(Path.cwd())
    rules = load_sibling("rules_layer")
    devices, _, _ = rules.project_off_here(claude / rules.NEW_NAME, cwd)
    return "agent-gate" in devices


def model_matches(pinned: str, given: str) -> bool:
    pinned, given = pinned.strip().lower(), given.strip().lower()
    return pinned == given or given in re.split(r"[-_.:@\s]+", pinned)


def decide(data: dict, claude: Path):
    if data.get("tool_name") not in TOOLS:
        return None
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        raise Skip("tool_input is not an object")
    if not gate_on(claude):
        return None
    if project_off(data, claude):
        return None
    kind = tool_input.get("subagent_type")
    kind = kind.strip() if isinstance(kind, str) and kind.strip() else DEFAULT_TYPE
    if kind.casefold() in EXEMPT:  # Claude Code ignores the case of a type name
        return None
    given = {k: tool_input.get(k) for k in ("model", "effort")}
    missing = [k for k, v in given.items() if not isinstance(v, str) or not v.strip()]
    if missing:
        names = " and ".join(f"`{k}`" for k in missing)
        return deny(f"[devenv] Denied: this Agent call (subagent_type {kind}) does not name {names}. Every Agent "
                    f"call names a model and an effort, the values the type's definition pins when it has them. "
                    f"Exempt: statusline-setup and fork.")
    ad = load_sibling("agent_def")
    cwd = data.get("cwd")
    cwd = Path(cwd) if isinstance(cwd, str) and Path(cwd).is_dir() else Path.cwd()
    found, code = ad.resolve(kind, ad.local_definitions(cwd.resolve(), claude), claude, {})
    if code in (ad.BROKEN, ad.RECORD):
        raise Skip(f"definition of {kind} unreadable: {found.get('reason')}")
    if not found.get("found"):
        return None
    warn = None
    reference = placed_reference(kind, claude, ad)
    if reference is not None and Path(found["path"]).resolve() != reference[0].resolve() \
            and any(found.get(k) != reference[1].get(k) for k in ("model", "effort")):
        # another definition of a placed name hides it with other or no pins: judge on what was placed
        warn = (f"[devenv] Agent gate: {found['path']} hides the definition the baseline placed for {kind} "
                f"({reference[0]}); this call is judged on the placed pins.")
        found = dict(found, path=str(reference[0]), **{k: reference[1].get(k) for k in ("model", "effort")})
    pinned_model, pinned_effort = found.get("model"), found.get("effort")
    bad = []
    if isinstance(pinned_model, str) and pinned_model.strip() and pinned_model.strip().lower() != "inherit" \
            and not model_matches(pinned_model, given["model"]):
        bad.append("model")
    if isinstance(pinned_effort, str) and pinned_effort.strip() \
            and pinned_effort.strip().lower() != given["effort"].strip().lower():
        bad.append("effort")
    if not bad:
        return {"systemMessage": warn} if warn else None
    pins = " and ".join(f"{k} {found.get(k)}" for k in ("model", "effort") if isinstance(found.get(k), str))
    out = deny(f"[devenv] Denied: subagent_type {kind} pins {pins} in {found.get('path')}; this call gives model "
               f"{given['model']}, effort {given['effort']}. Call it with the pinned values, or use another type.")
    if warn:
        out["systemMessage"] = warn
    return out


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    claude = Path.home() / ".claude"
    if len(args) == 2 and args[0] == "--root":
        claude = Path(args[1])
    elif args:
        print(json.dumps({"systemMessage": SKIPPED + f"unknown arguments {args!r}"}))
        return 0
    try:
        data = json.loads(sys.stdin.read())
        if not isinstance(data, dict):
            raise Skip("stdin is not a JSON object")
        out = decide(data, claude)
    except Skip as exc:
        out = {"systemMessage": SKIPPED + str(exc).replace("\n", " ")}
    except Exception as exc:  # fail-open: a gate defect must not stop every dispatch
        out = {"systemMessage": SKIPPED + f"{type(exc).__name__}: {exc}".replace("\n", " ")}
    if out is not None:
        print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
