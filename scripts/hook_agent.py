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
  3. A call with a `name` (blank counts as none) whose type's definition does not pin both `model` and `effort`
     (no definition, one pin, or `model: inherit`): such a type is spawned without a name. With both pins, a name
     that is not `<task>-<model>-<effort>` (NAME_RE, at most NAME_MAX characters) or whose tokens are not the pinned
     values (the model token is the alias, `opus` for `claude-opus-5-5`).
  4. Review rounds: a call whose prompt has a `Verdict file: <path>` line (relative to the call's folder) is a round
     of the review key that file names (review_rounds.key_of). Denied: two such lines, a name that is no key, a
     verdict already at that path whose bytes have no row in the round ledger (review_rounds.py; record it first),
     and a round past the cap of `## review-rounds` unless review_exempt.py check --require-key-in-question exempts
     that round number.
  5. Order check: when `## dispatch-check` holds `command: <command line>` lines (user layer ~/.claude/devenv.local.md,
     then the project layer's devenv.local.md; every layer's commands run, so the project layer adds a check and cannot
     drop the user's) and the prompt has an `Order file: <path>` line (a `- ` marker and backticks allowed), a call
     whose prompt has two such lines, a path that is not absolute or not a file, or any command that exits other than
     0 is denied. Each command is split like a POSIX shell line (no shell runs it), gets the order path as its last
     argument, runs in the project toplevel with no stdin, and all of them together get CHECK_SECONDS; a command that
     cannot start or does not finish in time is a refusal too. The reason quotes the first CHECK_LINES output lines.
     A prompt without the line runs no check (the engine owns no order format, so it cannot tell an order from any
     other prompt).
The reason names the missing argument, the pinned and the given values, or the name and the values it should carry.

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

import contextlib
import hashlib
import importlib.util
import io
import json
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
TOOLS = ("Agent", "Task")
EXEMPT = ("statusline-setup", "fork")
DEFAULT_TYPE = "general-purpose"
SKIPPED = "[devenv] Agent gate skipped: "
NAME_MAX = 64
ORDER_FIELD = "Order file"  # the prompt line naming the order a `## dispatch-check` command checks
DISPATCH_SECTION = "dispatch-check"
CHECK_SECONDS = 300  # for all the commands of one call together
CHECK_LINES = 3  # output lines of a failing check shown in the reason
VERDICT_FIELD = "Verdict file"  # the prompt line naming the file a review role writes its verdict to
ACCOUNT_HOME = None  # the account's home for the exemption check; None reads it from the account database (tests set it)
# `<task>-<model>-<effort>`: the model token is a family word (checked against the pin), the effort one of Claude
# Code's levels. The task is lower-case words joined by single hyphens.
NAME_RE = re.compile(r"(?P<task>[a-z0-9]+(?:-[a-z0-9]+)*)-(?P<model>[a-z]+)-(?P<effort>low|medium|high|xhigh|max)")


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


def pinned_values(found: dict) -> dict:
    """{"model", "effort"}: the value a definition pins, or None (absent, empty, or `inherit` for the model)."""
    out = {}
    for key in ("model", "effort"):
        value = found.get(key)
        value = value.strip() if isinstance(value, str) else ""
        out[key] = value if value and not (key == "model" and value.lower() == "inherit") else None
    return out


def model_alias(pinned: str) -> str:
    """The family word a name carries for a pinned model: the alias itself, or the word after `claude-` of a
    full id (`claude-opus-5-5` -> `opus`)."""
    pinned = pinned.strip().lower()
    m = re.fullmatch(r"claude-([a-z]+)(?:[-_.@].*)?", pinned)
    return m.group(1) if m else pinned


def name_problem(name, kind: str, pins: dict, where) -> str | None:
    """The reason a call's `name` is refused, or None. No name (absent or blank) is fine. A name only goes on a type
    whose definition pins both model and effort, as `<task>-<model>-<effort>` with those values."""
    if name is None or (isinstance(name, str) and not name.strip()):
        return None
    if not isinstance(name, str):
        return f"[devenv] Denied: this Agent call's `name` is not a string (subagent_type {kind})."
    name = name.strip()
    if not (pins["model"] and pins["effort"]):
        return (f"[devenv] Denied: this Agent call names `{name}`, but subagent_type {kind} pins no model and effort "
                f"(both are needed). A named spawn of such a type is not held to the call's effort; spawn it without "
                f"a name, or use a type whose definition pins both.")
    m = NAME_RE.fullmatch(name)
    if m is None or len(name) > NAME_MAX:
        return (f"[devenv] Denied: the name `{name}` is not `<task>-<model>-<effort>` (lower-case letters, digits "
                f"and single hyphens, at most {NAME_MAX} characters). Example: `fix-auth-"
                f"{model_alias(pins['model'])}-{pins['effort'].lower()}`.")
    model, effort = model_alias(pins["model"]), pins["effort"].lower()
    if m.group("model") != model or m.group("effort") != effort:
        return (f"[devenv] Denied: the name `{name}` says model {m.group('model')}, effort {m.group('effort')}; "
                f"subagent_type {kind} runs with model {model}, effort {effort} ({where}). The name carries the "
                f"values that run.")
    return None


def field_values(prompt, field: str) -> list:
    """The values of the prompt's `<field>: <value>` lines (a `- ` or `* ` list marker allowed; backticks around the
    value dropped)."""
    if not isinstance(prompt, str):
        return []
    pattern = re.compile(rf"^\s*(?:[-*]\s+)?{re.escape(field)}:(.*)$")
    return [m.group(1).strip().strip("`").strip() for m in map(pattern.match, prompt.splitlines()) if m]


def layer_files(claude: Path, cwd: Path):
    """(rules_layer module, project toplevel or cwd, [(layer, rules file or None)]): the user layer under `claude`
    (as `## project-off` reads it), then the project layer of the cwd's repository."""
    rules = load_sibling("rules_layer")
    top, main = rules.git_layers(cwd)
    project, _ = rules.project_file(top, main) if top is not None else rules.project_file(cwd)
    return rules, (top or cwd), [("user", claude / rules.NEW_NAME), ("project", project)]


def dispatch_commands(rules, layers) -> list:
    """[(layer, file, command)] for every `command:` line of `## dispatch-check`, user layer first. Every layer's
    commands run: the project layer adds a check and cannot drop the user's. Raises Skip for an unreadable file."""
    out = []
    for layer, path in layers:
        if path is None or not Path(path).is_file() or Path(path).name != rules.NEW_NAME:
            continue
        try:
            found = rules.section_lines(path, DISPATCH_SECTION)
        except (OSError, UnicodeDecodeError) as exc:
            raise Skip(f"rules file unreadable: {path} ({type(exc).__name__})")
        out += [(layer, path, raw) for key, raw, _ in found if key == "command"]
    return out


def run_checks(commands, order: Path, top: Path) -> str | None:
    """Runs each command (split like a POSIX shell line, no shell) with the order path as its last argument in the
    project toplevel, within CHECK_SECONDS for all of them. The refusal reason, or None when every one exits 0."""
    deadline = time.monotonic() + CHECK_SECONDS
    for layer, path, raw in commands:
        where = f"`## {DISPATCH_SECTION}` of the {layer} layer ({path})"
        try:
            argv = shlex.split(raw)
            if not argv:
                raise ValueError("the command is empty")
            left = deadline - time.monotonic()
            if left <= 0:
                raise subprocess.TimeoutExpired(argv, CHECK_SECONDS)
            proc = subprocess.run(argv + [str(order)], cwd=str(top), stdin=subprocess.DEVNULL, capture_output=True,
                                  timeout=left)
        except subprocess.TimeoutExpired:
            return (f"[devenv] Denied: could not run the order check `{raw}` from {where}: no exit within "
                    f"{CHECK_SECONDS} s. A check that does not finish does not pass.")
        except (OSError, ValueError) as exc:
            return (f"[devenv] Denied: could not run the order check `{raw}` from {where} ({type(exc).__name__}: "
                    f"{exc}). A configured check that cannot run does not pass; fix the command.")
        if proc.returncode != 0:
            text = (proc.stdout + proc.stderr).decode("utf-8", errors="replace")
            shown = [ln.strip()[:200] for ln in text.splitlines() if ln.strip()][:CHECK_LINES]
            return (f"[devenv] Denied: the order check `{raw}` from {where} exited {proc.returncode} for {order}: "
                    f"{' / '.join(shown) or '(no output)'}. Fix the order, then call again.")
    return None


def exempt_problem(top: Path, key: str, rnd: int) -> str | None:
    """None when review_exempt.py check (with --require-key-in-question) exempts this round, else its reason."""
    ex = load_sibling("review_exempt")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ex.main(["check", str(top), "--key", key, "--round", str(rnd), "--require-key-in-question"],
                       account_home=ACCOUNT_HOME)
    return None if code == 0 else (err.getvalue().strip().replace("\n", " ") or f"exit {code}") + f" (exit {code})"


def review_problem(prompt, claude: Path, cwd: Path) -> str | None:
    """The refusal reason for a review round (a prompt with a `Verdict file:` line), or None. Raises Skip when the
    round ledger or the paths cannot be read."""
    verdicts = field_values(prompt, VERDICT_FIELD)
    if not verdicts:
        return None
    if len(verdicts) != 1:
        return (f"[devenv] Denied: the prompt has {len(verdicts)} `{VERDICT_FIELD}:` lines; one review round writes "
                f"one verdict file.")
    rr = load_sibling("review_rounds")
    path = Path(verdicts[0]).expanduser()
    path = path if path.is_absolute() else cwd / path
    key = rr.key_of(path)
    if not verdicts[0] or not rr.KEY_RE.fullmatch(key):
        return (f"[devenv] Denied: the verdict file `{verdicts[0]}` does not name a review key (letters, digits and "
                f"._:/@+-, at most 200 characters, from the file name without .md and -verdict).")
    try:
        state = rr.state_folder(cwd)
        rows = rr.read_rows(state / rr.LEDGER_NAME)
    except rr.Stop as exc:
        raise Skip(f"review round ledger: {exc.reason}")
    entry = "<python> ~/.claude/scripts/devenv_engine.py review record"
    if path.is_file():
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as exc:
            raise Skip(f"verdict file unreadable: {path} ({type(exc).__name__})")
        if digest not in {r[5] for r in rows}:
            return (f"[devenv] Denied: the verdict file {path} is not recorded in the review round ledger, so the "
                    f"rounds of {key} cannot be counted. Record it first: `{entry} {cwd} {path}`, then call again.")
    done = sum(1 for r in rows if r[0] == key)
    _, top, layers = layer_files(claude, cwd)
    cap, _ = rr.rounds_cap(layers[0][1], layers[1][1])
    if done < cap:
        return None
    why = exempt_problem(top, key, done + 1)
    if why is None:
        return None
    return (f"[devenv] Denied: review target {key} has used its {cap} review round{'s' if cap != 1 else ''} "
            f"(`## review-rounds`); round {done + 1} runs only with the user's exemption for that round "
            f"(/devenv:cycle \"Review rounds past the cap\"), and the exempt check says: {why}")


def prompt_problem(prompt, claude: Path, cwd: Path) -> str | None:
    """The refusal reason from the review round count or the order check (`## dispatch-check`), or None."""
    problem = review_problem(prompt, claude, cwd)
    if problem:
        return problem
    orders = field_values(prompt, ORDER_FIELD)
    if not orders:
        return None
    rules, top, layers = layer_files(claude, cwd)
    commands = dispatch_commands(rules, layers)
    if not commands:
        return None
    if len(orders) != 1:
        return (f"[devenv] Denied: the prompt has {len(orders)} `{ORDER_FIELD}:` lines; an order check reads one "
                f"order.")
    order = Path(orders[0])
    if not orders[0] or not order.is_absolute():
        return (f"[devenv] Denied: `{ORDER_FIELD}: {orders[0]}` is not an absolute path; the order check is given "
                f"the order's absolute path.")
    if not order.is_file():
        return f"[devenv] Denied: `{ORDER_FIELD}: {orders[0]}` is not a file; write the order before dispatching it."
    return run_checks(commands, order, top)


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
    warn = None
    if found.get("found"):
        reference = placed_reference(kind, claude, ad)
        if reference is not None and Path(found["path"]).resolve() != reference[0].resolve() \
                and any(found.get(k) != reference[1].get(k) for k in ("model", "effort")):
            # another definition of a placed name hides it with other or no pins: judge on what was placed
            warn = (f"[devenv] Agent gate: {found['path']} hides the definition the baseline placed for {kind} "
                    f"({reference[0]}); this call is judged on the placed pins.")
            found = dict(found, path=str(reference[0]), **{k: reference[1].get(k) for k in ("model", "effort")})
    pins = pinned_values(found) if found.get("found") else {"model": None, "effort": None}
    bad = []
    if pins["model"] and not model_matches(pins["model"], given["model"]):
        bad.append("model")
    if pins["effort"] and pins["effort"].lower() != given["effort"].strip().lower():
        bad.append("effort")
    if bad:
        shown = " and ".join(f"{k} {found.get(k)}" for k in ("model", "effort") if isinstance(found.get(k), str))
        out = deny(f"[devenv] Denied: subagent_type {kind} pins {shown} in {found.get('path')}; this call gives "
                   f"model {given['model']}, effort {given['effort']}. Call it with the pinned values, or use another "
                   f"type.")
    else:
        problem = name_problem(tool_input.get("name"), kind, pins, found.get("path"))
        problem = problem or prompt_problem(tool_input.get("prompt"), claude, cwd.resolve())
        out = deny(problem) if problem else None
    if warn:
        out = dict(out or {}, systemMessage=warn)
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
