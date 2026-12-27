#!/usr/bin/env python3
"""devenv doctor: checks of this install, a replay of every registered hook, live hook firing, developer mode.

Usage (skills call it through bin/devenv-py, which runs it with the interpreter after the trailing --py):
  doctor.py [--cwd DIR] [--python PATH] [--home DIR] [--verbose]
  doctor.py dev on|off|status|report [--home DIR]
  doctor.py init-project [--cwd DIR] [--append-gitignore]

A check run prints one `DOCTOR <id> PASS|WARN|FAIL|SKIP <evidence>` line per check and a last line
`DOCTOR summary pass=N warn=N fail=N skip=N`. PASS lines are folded into the summary unless --verbose.
FAIL is used only for what a machine check confirmed; SKIP always says why; nothing is fixed
automatically. Evidence names keys, paths and counts only, never a settings value.

Exit: 0 no FAIL and no replay SKIP · 1 a FAIL or a replay SKIP (a live SKIP does not count) · 2 the doctor
itself failed (a usage error, or a check that raised: its line is SKIP with `internal error`).

Checks:
  static   python-version (the --python interpreter is 3.10 or later), plugin-version (CHANGELOG top,
           plugin.json and run_log.VERSION are equal), hook-scripts (every registered script exists),
           skill-description (300 characters at most), lean-state and dev-state (the state files can be
           read), rules-both-files, rules-sections, rules-limits, rules-ignored (rules_layer), paths
           (`~/.claude/` paths in the rules and instruction files exist; fenced code and `<…>`, `{…}`, `$`
           placeholders are left out; globs must match), settings-names (names listed under
           `## doctor-settings` in the user rules layer exist in settings.json or settings.local.json;
           one dotted name per list line, a key holding a dot is found too, other list lines warn),
           legacy-install (the older scripts in ~/.claude/scripts/), legacy-budget-hook (an older
           SessionStart context_budget.py entry in settings next to the engine's SessionStart hook writes
           the start load twice), start-load (over 48 KiB fails, with the three largest files), hook-errors
           (devenv `hook_non_blocking_error` lines in the newest three transcripts of this project),
           context-guard (the Stop hook hook_context.py is registered; FAIL when not; WARN for a bad
           `## context-guard` value in the user layer, for `off: true`, and for that section in a project file,
           where it is not applied), lane-ledger (the `## lane-ledger` values in effect; WARN for `off: true` in the
           user layer, for a bad value, and for a project value that would loosen the check, which is not
           applied), project-off (the repositories the user layer's `## project-off` lists with their devices;
           WARN when this repository is listed, for a dropped line, and for that section in a project file, where it
           is not applied), dispatch-check (the `## dispatch-check` commands of both layers on one line, which the
           Agent gate runs on a call with an `Order file:` line; WARN for an unreadable file, a command that cannot be
           split or one the repository may have brought), worker-rules (the SubagentStart hook hook_subagent_start.py is
           registered; WARN when the `## worker-rules` sections of both layers are over the 4000-character cap),
           priority (the `## priority` section that applies, its layer and classes; WARN for dropped lines or
           a section over 2000 characters), baseline-drift (baseline_sync.drift: SKIP for an empty bundle; WARN when
           the baseline is not set up, was declined, was applied for another plugin version, has open
           conflicts, has block items added since the last choice, or has writes pending (a placed file older than
           the bundle at the same version, and one more WARN line for each copy in a moved configuration folder that is
           missing, differs, is older than the bundle or is skipped, for a recorded folder that is gone or no longer
           passes the copy folder check, and for an earlier folder that still holds copies or the block, read from
           the folder setup recorded, never from CLAUDE_CONFIG_DIR); FAIL when the sync would refuse, an
           unusable CLAUDE.md for one), work-paths (`## paths` resolved through the layers; WARN for a bad
           value, when the improve_root folder exists but git does not ignore it, and when the engine default
           records_root folder exists but git ignores it; a records_root a layer wrote is not judged),
           project-hook-scripts
           (script paths in the hook commands of the project's .claude/settings*.json exist; a path behind a
           variable other than CLAUDE_PROJECT_DIR is not judged).
  replay   One line per registered hook. The command line from hooks/hooks.json runs as registered, with
           only `${user_config.python}` (the --python value, the interpreter the hooks get),
           `${CLAUDE_PLUGIN_ROOT}` and `${CLAUDE_PLUGIN_DATA}` (a temporary folder) filled in, plus the
           isolation arguments `--root <temporary folder>` (and `--log` for SessionStart, `--home <temporary
           folder>` for the Stop replay's lane cases). Violating inputs must be denied or replaced, clean and
           lean-off inputs must pass, SubagentStop must pass `stop_hook_active: true`, and the Bash replacement
           object is checked key by key here. The Stop (replay-context), UserPromptSubmit (replay-prompt) and
           SubagentStart (replay-subagent-start) replays must exit 0 with no output on a low-usage transcript, with
           lean off, and for a type that is not a baseline tier or a tier with no worker-rules. The Stop replay
           also writes a lane ledger under --root: a waiting row whose blocker holds passes, a row without a
           holding blocker and a table end line without the ledger hash block, and the blocking row passes once
           `## project-off` in the temporary home lists the repository with lane-check. The PreToolUse replay
           (replay-read) also checks, with lean off, that a Write of a session transcript under --root, of the
           review exemption file, the review round ledger and the lane ledger, a removal of the ledger folder, and a
           Write that adds `## dispatch-check` or `## review-rounds` to the user layer, are denied, that the
           exempt-record, review record and lanes commands pass, and that a lanes change or a review record from a
           subagent is denied. The Agent gate
           replay (replay-agent) turns the gate on under --root with a made-up type that pins opus and xhigh: a
           call without effort and a cheaper call are denied, the pinned call and a fork with its reason line pass,
           a fork without it is denied, a name with the pinned values passes while a name with other tokens or on a
           type without both pins is denied, a type whose definition requires a prompt line is denied without it and
           passes with it, a call it cannot judge is denied, and in the project made a git repository an unrecorded
           verdict file and an order whose `## dispatch-check` command exits 3 are denied; a `## project-off` list
           under --root naming another repository still denies, and one naming this repository passes. The task
           replay (replay-tasks): a TaskCreate and a TaskUpdate with a subject over 80 characters are denied, one of
           80 passes, and with lean off a long one passes; with a made-up transcript whose task list holds 12 rows a
           TaskCreate is denied and a TaskUpdate passes, and with 11 rows the TaskCreate passes. The two
           skill replays (replay-skill-typed for UserPromptExpansion, replay-skill-model for the Skill tool) run with
           DEVENV_USAGE_LOG set to a folder inside the replay's temporary folder: a call of a skill of this plugin
           passes with no output and leaves one usage line under --root while developer mode is on there, and none
           while it is off. A replay line proves the script, the interpreter and the registered command line only.
  live     One line per hook: a firing of the current version in the developer mode record
           (events.jsonl), else `SKIP (no live firing recorded)`.

--python  the interpreter the hooks run with (the userConfig `python` value); default this interpreter.
--home    replaces the home folder for every file the doctor reads (tests). The replay writes only inside
          its own temporary folder; isolation goes through command line arguments. The skill replays also set
          DEVENV_USAGE_LOG to a folder there: --root overrides it, and a hook that misses --root writes only there.
`dev report` summarizes events.jsonl (counts per version and kind, returned bytes) and the run log
(run_report.py). Turning developer mode off is not guarded by the lean-off guard.
"""
from __future__ import annotations

import argparse
import functools
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections import namedtuple
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
PLUGIN_ROOT = SCRIPTS.parent
Result = namedtuple("Result", "id status evidence")
STATUSES = ("PASS", "WARN", "FAIL", "SKIP")
SCOPE = "(proves: script, interpreter, registered command line)"
NO_LIVE = "(no live firing recorded)"
NOT_RUN = "not run:"  # starts the problem of a replay case this machine cannot set up: SKIP, not FAIL
MIN_PYTHON = (3, 10)
DESCRIPTION_MAX = 300
EVIDENCE_CHARS = 600
TIMEOUT = 30
LEGACY_SCRIPTS = ("handoff_state.py", "check_handoff.py", "run_log.py", "run_report.py")
CONTEXT_HOOK = "hook_context.py"
WORKER_HOOK = "hook_subagent_start.py"
AGENT_HOOK = "hook_agent.py"
HOOK_SCRIPTS = ("hook_session_start.py", "hook_read.py", "hook_return.py", "hook_bash.py", CONTEXT_HOOK, WORKER_HOOK,
                AGENT_HOOK, "hook_usage.py", "hook_tasks.py")
HANDBACK_TOOL = "SubagentHandback"
READ_TOOLS = ("Read", "Write", "Edit", "Bash")
# The Bash output shape the harness accepts (measured): these keys with these types, every original key kept.
BASH_KEYS = {"stdout": str, "stderr": str, "interrupted": bool, "isImage": bool}
REPLAYS = ("replay-session-start", "replay-read", "replay-handback", "replay-bash", "replay-stop", "replay-context",
           "replay-prompt", "replay-subagent-start", "replay-agent", "replay-tasks", "replay-skill-typed",
           "replay-skill-model")
LIVE = (("live-session-start", "session_start"), ("live-read", "read_deny"), ("live-handback", "handback_deny"),
        ("live-bash", "bash_replace"), ("live-stop", "return_block"))
PATH_RE = re.compile(r"~/\.claude(?:/[A-Za-z0-9._\-*?<>{}$@+=%~/]*)?")
PLACEHOLDER = set("<>{}$")
GLOB = set("*?[")
SESSION = "00000000-0000-4000-8000-00000000d0c7"


class DoctorError(Exception):
    """A check input that cannot be used (the message becomes the evidence)."""


class Context:
    def __init__(self, home, cwd, python, plugin_root=PLUGIN_ROOT):
        self.home = Path(home)
        self.claude = self.home / ".claude"
        self.cwd = Path(cwd).resolve()
        self.python = str(python)
        self.plugin_root = Path(plugin_root)

    @property
    def state_root(self):
        return self.claude / "state"

    @property
    def events_file(self):
        return self.claude / "handoffs" / ".state" / "events.jsonl"

    def shown(self, path) -> str:
        text = str(path)
        home = str(self.home)
        return "~" + text[len(home):] if text == home or text.startswith(home + os.sep) else text


def sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_doctor_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def one_line(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= EVIDENCE_CHARS else text[:EVIDENCE_CHARS - 1] + "…"


def guarded(check_id, fn):
    """(results, internal error) of fn(), which returns a Result list or one (status, evidence) pair. A check
    that raises becomes one SKIP line with `internal error` (and the run exits 2)."""
    try:
        out = fn()
    except Exception as exc:  # a doctor bug must not hide the other checks
        return [Result(check_id, "SKIP", one_line(f"internal error: {type(exc).__name__}: {exc}"))], True
    if isinstance(out, tuple):
        out = [Result(check_id, out[0], one_line(out[1]))]
    return out, False


# --- shared inputs ---------------------------------------------------------------------------------------
def registrations(plugin_root: Path):
    """[(event, matcher or None, handler dict)] from hooks/hooks.json. Raises DoctorError."""
    path = Path(plugin_root) / "hooks" / "hooks.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        found = []
        for event, groups in data["hooks"].items():
            for group in groups:
                for handler in group["hooks"]:
                    if not isinstance(handler, dict):
                        raise TypeError("a handler is not an object")
                    found.append((event, group.get("matcher"), handler))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise DoctorError(f"hooks/hooks.json unusable ({type(exc).__name__}: {exc})")
    return found


def fill(text: str, ctx, data_dir) -> str:
    out = (text.replace("${user_config.python}", ctx.python)
           .replace("${CLAUDE_PLUGIN_ROOT}", str(ctx.plugin_root))
           .replace("${CLAUDE_PLUGIN_DATA}", str(data_dir)))
    if "${" in out:
        raise DoctorError(f"unknown placeholder in registration: {text}")
    return out


def command_line(handler, ctx, data_dir) -> list:
    """The registered command line with the three placeholders filled in. Raises DoctorError."""
    if handler.get("type") != "command" or not isinstance(handler.get("command"), str):
        raise DoctorError("handler is not a command hook")
    args = handler.get("args")
    if args is None:
        return shlex.split(fill(handler["command"], ctx, data_dir))
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise DoctorError("handler args is not a list of strings")
    return [fill(handler["command"], ctx, data_dir)] + [fill(a, ctx, data_dir) for a in args]


def script_of(handler, ctx) -> Path | None:
    """The first argument that names a .py file, with the plugin root filled in."""
    argv = command_line(handler, ctx, ctx.claude / "plugin-data")
    return next((Path(a) for a in argv[1:] if a.endswith(".py")), None)


def bounded_rules():
    """rules_layer for the doctor: finding a repository has a time limit here, which a hook's call does not have."""
    rl = sibling("rules_layer")
    rl.git_layers = functools.partial(rl.git_layers, timeout=rl.CHECK_IGNORE_SECONDS)
    return rl


def git_layers(cwd: Path):
    """(toplevel, main worktree or None) for cwd, or (None, None) outside git."""
    return bounded_rules().git_layers(cwd)


def rule_files(ctx, user_home=None):
    """(user file, project file, warnings) of the rules layers for ctx.cwd."""
    rl = sibling("rules_layer")
    user, uw = rl.user_file(ctx.home if user_home is None else user_home)
    top, main_tree = git_layers(ctx.cwd)
    project, pw = rl.project_file(top, main_tree) if top else (None, [])
    return user, project, uw + pw


def silent_git(cwd: Path) -> str | None:
    """Why git does not say which repository holds `cwd`, or None: git_layers reads that as outside git."""
    rl = sibling("rules_layer")
    return rl.git_silence(rl.git(cwd, "rev-parse", "--show-toplevel", timeout=rl.CHECK_IGNORE_SECONDS)[0])


def no_project(ctx) -> str:
    """The evidence for no project file in rule_files, which looks through git only."""
    silence = silent_git(ctx.cwd)
    return "no project rules file found through git" + (f" ({silence})" if silence else "")


def read_json_file(path: Path):
    """Parsed JSON, None when missing. Raises DoctorError naming the file only (never its content)."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise DoctorError(f"{path.name} unreadable ({type(exc).__name__})")


def settings_files(ctx):
    return [ctx.claude / "settings.json", ctx.claude / "settings.local.json"]


# --- static checks ---------------------------------------------------------------------------------------
def check_python(ctx):
    code = "import sys; print('%d.%d.%d' % sys.version_info[:3])"
    try:
        proc = subprocess.run([ctx.python, "-c", code], capture_output=True, text=True, timeout=TIMEOUT)
    except FileNotFoundError:
        return "FAIL", f"interpreter not found: {ctx.python}"
    except (OSError, subprocess.SubprocessError) as exc:
        return "FAIL", f"interpreter cannot run: {ctx.python} ({type(exc).__name__})"
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", proc.stdout.strip())
    if proc.returncode != 0 or not m:
        return "FAIL", f"{ctx.python} printed no version (exit {proc.returncode})"
    version = tuple(int(g) for g in m.groups())
    shown = ".".join(m.groups())
    if version[:2] < MIN_PYTHON:
        return "FAIL", f"{ctx.python} is {shown}; the hooks need 3.10 or later"
    return "PASS", f"{ctx.python} {shown}"


def check_plugin_version(ctx):
    root = ctx.plugin_root
    values = {}
    try:
        m = re.search(r"^## \[([^\]]+)\]", (root / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
        values["CHANGELOG.md"] = m.group(1) if m else None
    except OSError:
        values["CHANGELOG.md"] = None
    try:
        manifest = (root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
        values["plugin.json"] = json.loads(manifest).get("version")
    except (OSError, ValueError, AttributeError):
        values["plugin.json"] = None
    try:
        m = re.search(r'^VERSION = "([^"]+)"', (root / "scripts" / "run_log.py").read_text(encoding="utf-8"), re.M)
        values["run_log.VERSION"] = m.group(1) if m else None
    except OSError:
        values["run_log.VERSION"] = None
    shown = " ".join(f"{k}={v if v is not None else '(none)'}" for k, v in values.items())
    if None in values.values() or len(set(values.values())) != 1:
        return "FAIL", f"versions differ or are missing: {shown}"
    return "PASS", shown


def check_hook_scripts(ctx):
    regs = registrations(ctx.plugin_root)
    missing, bad, n = [], [], 0
    for event, _, handler in regs:
        try:
            script = script_of(handler, ctx)
        except DoctorError as exc:
            bad.append(f"{event}: {exc}")
            continue
        if script is None:
            bad.append(f"{event}: no script argument")
        elif not script.is_file():
            missing.append(f"{event}: {ctx.shown(script)}")
        n += 1
    if missing or bad:
        return "FAIL", "; ".join(bad + [f"missing {m}" for m in missing])
    return "PASS", f"{n} registered scripts exist"


def frontmatter(text: str):
    m = re.match(r"---\n(.*?)\n---\n", text.replace("\r\n", "\n"), re.S)
    if m is None:
        return None
    fields = {}
    for line in m.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip()] = value.strip()
    return fields


def check_skill_descriptions(ctx):
    paths = sorted((ctx.plugin_root / "skills").glob("*/SKILL.md"))
    if not paths:
        return "FAIL", "no skills/*/SKILL.md"
    bad = []
    for path in paths:
        fields = frontmatter(path.read_text(encoding="utf-8"))
        desc = (fields or {}).get("description")
        if not desc:
            bad.append(f"{path.parent.name} (no description)")
        elif len(desc) > DESCRIPTION_MAX:
            bad.append(f"{path.parent.name} ({len(desc)} characters)")
    if bad:
        return "FAIL", f"over {DESCRIPTION_MAX} characters or missing: " + ", ".join(bad)
    return "PASS", f"{len(paths)} skills, {DESCRIPTION_MAX} characters or fewer"


def check_lean_state(ctx):
    ds = sibling("devenv_state")
    path = ctx.state_root / ds.LEAN_NAME
    try:
        data = ds.load_lean(ctx.state_root)
    except ds.StateError as exc:
        return "FAIL", f"{ctx.shown(path)}: {exc}"
    st = ds.lean_status(str(ctx.cwd), None, root=ctx.state_root, strict=True)
    if st["scope"] == "unknown":  # changed between the two reads
        return "FAIL", f"{ctx.shown(path)}: {st['error']}"
    return "PASS", (f"{ctx.shown(path)} " + ("not present" if data is None else "readable")
                    + f"; lean mode here: {ds.lean_label(st)}")


def check_dev_state(ctx):
    ds = sibling("devenv_state")
    path = ctx.state_root / ds.DEV_NAME
    st = ds.dev_status(root=ctx.state_root)
    if st["state"] == "unknown":
        return "FAIL", f"{ctx.shown(path)}: {st['error']}"
    return "PASS", f"{ctx.shown(path)}: developer mode {st['state']}"


def check_both_files(ctx):
    user, project, warns = rule_files(ctx)
    if warns:
        return "WARN", "; ".join(warns)
    names = [f"user {ctx.shown(user or '(none)')}", f"project {ctx.shown(project)}" if project else no_project(ctx)]
    return "PASS", ", ".join(names)


def check_sections(ctx):
    rl = sibling("rules_layer")
    user, project, _ = rule_files(ctx)
    problems = []
    if user is not None and user.name == rl.LEGACY_NAME:
        try:
            titles = [title for title, _ in rl.sections(user)]
        except (OSError, UnicodeDecodeError):
            titles = []
        later = [t for t in titles if rl.section_id(t, rl.HANDOFF_IDS) is None]
        if later:  # the user layer has no section limit, but only devenv.local.md applies the later sections
            problems.append(f"{ctx.shown(user)}: sections read from {rl.NEW_NAME} only, not applied here: "
                            + ", ".join(later))
    if project is not None:
        warns = rl.section_warnings(project)
        if warns:
            problems.append(f"{ctx.shown(project)}: " + "; ".join(warns))
    if problems:
        return "WARN", "; ".join(problems)
    if project is None:
        return "PASS", no_project(ctx)
    return "PASS", f"{ctx.shown(project)}: every section is an override point"


def check_limits(ctx):
    user, project, _ = rule_files(ctx)
    _, warns = sibling("rules_layer").limits([user, project])
    if warns:
        return "WARN", "; ".join(ctx.shown(w) for w in warns)
    return "PASS", "lean-limits values are positive integers within the cap (or not set)"


def check_ignored(ctx):
    _, project, _ = rule_files(ctx)
    if project is None:
        return "SKIP", no_project(ctx)
    rl = sibling("rules_layer")
    state, evidence = rl.ignore_state(project)
    rel = f".claude/{project.name}"
    if state == rl.IGNORED:
        return "PASS", f"{rel} ignored ({evidence})"
    if state == rl.NOT_IGNORED:
        return "WARN", f"{rel} is not ignored by git: add `{rel}` to .gitignore"
    return "SKIP", evidence


def instruction_files(ctx):
    budget = sibling("context_budget")
    user, project, _ = rule_files(ctx)
    seen, out = set(), []
    for path in [p for p, _ in budget.measure(ctx.cwd, home=ctx.home)] + [user, project]:
        if path is not None and Path(path).is_file() and str(path) not in seen:
            seen.add(str(path))
            out.append(Path(path))
    return out


def path_exists(ctx, text: str) -> bool:
    rel = text[2:].rstrip("/") if text != "~/.claude" else ".claude"
    if set(rel) & GLOB:
        return any(ctx.home.glob(rel))
    return (ctx.home / rel).exists()


def check_paths(ctx):
    files = instruction_files(ctx)
    missing, total = [], 0
    for path in files:
        fenced = False
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if line.lstrip().startswith(("```", "~~~")):
                fenced = not fenced
                continue
            if fenced:
                continue
            for m in PATH_RE.finditer(line):
                text = m.group(0).rstrip(".,:;")
                if set(text) & PLACEHOLDER:
                    continue
                total += 1
                if not path_exists(ctx, text):
                    missing.append(f"{ctx.shown(path)}:{n} {text}")
    if missing:
        more = f" (+{len(missing) - 5} more)" if len(missing) > 5 else ""
        return "WARN", f"{len(missing)} missing: " + ", ".join(missing[:5]) + more
    return "PASS", f"{total} paths in {len(files)} files exist"


SETTINGS_NAME_RE = re.compile(r"(?:[-*]\s+)?`?([A-Za-z0-9_.\-@/]+)`?")  # one dotted name per line, no file name
DROPPED_SHOWN = 40  # characters of the first unreadable line shown: the line may hold a value


def doctor_settings_names(user: Path | None):
    """(names, unreadable list lines) under `## doctor-settings` of the user layer, or None when there is no such
    section. A list line (`- ` or `* `) that is not one name is unreadable; other prose lines are skipped."""
    if user is None:
        return None
    rl = sibling("rules_layer")
    found = None
    for title, body in rl.sections(user):
        if rl.section_id(title, ("doctor-settings",)) is None:
            continue
        found = ([], []) if found is None else found
        fenced = False
        for line in body:
            if line.lstrip().startswith(("```", "~~~")):
                fenced = not fenced
                continue
            if fenced:
                continue
            m = SETTINGS_NAME_RE.fullmatch(line.strip())
            if m:
                found[0].append(m.group(1))
            elif re.match(r"[-*]\s", line.strip()):
                found[1].append(line.strip())
    return found


def has_name(data, dotted: str) -> bool:
    """`dotted` names a path of keys in `data`: the pieces between dots, left to right, where a key that itself holds
    dots is matched by joining the next pieces (`a.b.c` finds data["a"]["b.c"] as well as data["a"]["b"]["c"])."""
    def walk(node, rest) -> bool:
        if not rest:
            return True
        if not isinstance(node, dict):
            return False
        return any(".".join(rest[:k]) in node and walk(node[".".join(rest[:k])], rest[k:])
                   for k in range(1, len(rest) + 1))
    return walk(data, dotted.split("."))


def check_settings_names(ctx):
    user, _, _ = rule_files(ctx)
    names, dropped = doctor_settings_names(user) or ([], [])
    if not names and not dropped:
        return "SKIP", "no names listed under ## doctor-settings in the user rules layer"
    loaded = []
    for path in settings_files(ctx):
        data = read_json_file(path)
        if isinstance(data, dict):
            loaded.append(data)
    missing = [n for n in names if not any(has_name(d, n) for d in loaded)]
    warn = []
    if missing:
        warn.append(f"{len(missing)} of {len(names)} expected names missing from settings: " + ", ".join(missing))
    if dropped:
        warn.append(f"{len(dropped)} unreadable list line(s) under ## doctor-settings skipped "
                    f"(one dotted name per line, no file name; first: {dropped[0][:DROPPED_SHOWN]})")
    if warn:
        return "WARN", "; ".join(warn)
    return "PASS", f"{len(names)} expected names present"


def check_legacy_install(ctx):
    left = [n for n in LEGACY_SCRIPTS if (ctx.claude / "scripts" / n).is_file()]
    if left:
        return "WARN", "older install still in ~/.claude/scripts/: " + ", ".join(left)
    return "PASS", "no older scripts in ~/.claude/scripts/"


def check_legacy_budget_hook(ctx):
    found = []
    for path in settings_files(ctx):
        data = read_json_file(path)
        groups = ((data or {}).get("hooks") or {}).get("SessionStart") if isinstance(data, dict) else None
        n = 0
        for group in groups if isinstance(groups, list) else []:
            for handler in (group.get("hooks") or []) if isinstance(group, dict) else []:
                if isinstance(handler, dict) and "context_budget.py" in str(handler.get("command", "")):
                    n += 1
        if n:
            found.append(f"{path.name} {n}")
    engine = any(event == "SessionStart" and "hook_session_start.py" in json.dumps(handler)
                 for event, _, handler in registrations(ctx.plugin_root))
    if found and engine:
        return "WARN", (f"duplicate start load record: SessionStart context_budget.py entries ({', '.join(found)}) "
                        f"and the engine's hook_session_start.py both write the context-budget log")
    if found:
        return "PASS", f"older SessionStart context_budget.py entries only ({', '.join(found)})"
    return "PASS", "no older SessionStart context_budget.py entry"


def check_start_load(ctx):
    rows = sibling("context_budget").measure(ctx.cwd, home=ctx.home)
    verdict = sibling("hook_session_start").start_verdict(rows)
    head = f"total={verdict['total']} cap={verdict['cap']}"
    if verdict["status"] == "FAIL":
        big = ", ".join(f"{ctx.shown(p)} {s}" for p, s in verdict["largest"])
        return "FAIL", f"{head}; largest: {big}"
    return "PASS", f"{head} files={sum(1 for _, s in rows if s is not None)}"


def check_hook_errors(ctx):
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(ctx.cwd))
    folder = ctx.claude / "projects" / slug
    files = sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:3] if folder.is_dir() else []
    if not files:
        return "SKIP", f"no transcripts in {ctx.shown(folder)}"
    try:
        names = sorted({p.name for p in (script_of(h, ctx) for _, _, h in registrations(ctx.plugin_root)) if p})
    except DoctorError:
        names = list(HOOK_SCRIPTS)
    needles = ["/scripts/" + n for n in names] or ["/scripts/" + n for n in HOOK_SCRIPTS]
    count = 0
    for path in files:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if "hook_non_blocking_error" not in line:
                    continue
                try:
                    att = json.loads(line).get("attachment")
                except (ValueError, AttributeError):
                    continue
                if isinstance(att, dict) and att.get("type") == "hook_non_blocking_error":
                    blob = f"{att.get('command', '')}\n{att.get('stderr', '')}"
                    if any(n in blob for n in needles):
                        count += 1
    if count:
        return "WARN", f"{count} devenv hook errors (hook_non_blocking_error) in the newest {len(files)} transcripts"
    return "PASS", f"no devenv hook errors in the newest {len(files)} transcripts"


def model_windows(ctx):
    """[(model, autoCompactWindow value)] from modelSettings in ~/.claude/settings.json (none when unreadable)."""
    try:
        data = json.loads((ctx.claude / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    entries = data.get("modelSettings") if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        return []
    return [(m, e["autoCompactWindow"]) for m, e in sorted(entries.items())
            if isinstance(e, dict) and "autoCompactWindow" in e]


def check_context_guard(ctx):
    regs = registrations(ctx.plugin_root)
    if not any(event == "Stop" and any(str(a).endswith("/scripts/" + CONTEXT_HOOK) for a in handler.get("args") or [])
               for event, _, handler in regs):
        return "FAIL", f"Stop hook scripts/{CONTEXT_HOOK} not registered in hooks/hooks.json"
    rl = sibling("rules_layer")
    user, project, _ = rule_files(ctx)
    values, warns = rl.context_guard(user)
    problems = [ctx.shown(w) for w in warns]
    if values["off"]:
        problems.append(f"turned off by `off: true` in {ctx.shown(user)}")
    if project is not None and project.name == rl.NEW_NAME:
        try:
            titles = [title for title, _ in rl.sections(project)]
        except (OSError, UnicodeDecodeError):
            titles = []
        if any(rl.section_id(t, ("context-guard",)) for t in titles):
            problems.append(f"{ctx.shown(project)}: `## context-guard` is read from the user layer only; "
                            "this section is not applied")
    hook = sibling("hook_context")
    per_model = []
    windows = [values["window"]] if values["window"] is not None else [hook.LARGE_WINDOW, hook.STANDARD_WINDOW]
    effective = []
    for size in windows:
        _, block, _, problem = hook.levels(values, size, "", home=ctx.home)
        if problem and not any(problem in x for x in problems):
            problems.append(f"{problem}; the hook stays before each window's own auto-compaction point")
        effective.append((size, block))
    for model, value in model_windows(ctx):
        size = hook.window_for(model, 0, values["window"])
        _, problem = hook.parse_window(value)
        if problem:
            problems.append(f"{model}: {problem}; the hook stays before that model's own auto-compaction point")
        else:
            _, block, _, _ = hook.levels(values, size, model, home=ctx.home)
            per_model.append(f"{model}: block {block} (autoCompactWindow {value})")
    if effective and values["block"] > effective[0][1]:
        problems.append(f"block {values['block']} is lowered to {effective[0][1]} to stay before auto-compaction "
                        f"on a {effective[0][0]}-token window")
    window = values["window"] if values["window"] is not None else "automatic"
    shown = f"warn={values['warn']} block={values['block']} max-blocks={values['max-blocks']} window={window}"
    if effective:
        shown += "; effective block: " + ", ".join(
            f"{b} on a {w}-token window" if i == 0 else f"{b} on {w}" for i, (w, b) in enumerate(effective))
    if per_model:
        shown += "; " + "; ".join(per_model)
    if problems:
        return "WARN", "; ".join(problems) + f" ({shown})"
    return "PASS", f"Stop hook registered; {shown}"


def check_lane_ledger(ctx):
    rl = sibling("rules_layer")
    user, project, _ = rule_files(ctx)
    values, warns = rl.lane_ledger(user, project)
    problems = [ctx.shown(w) for w in warns]
    if values["off"]:
        problems.append(f"turned off by `off: true` in {ctx.shown(user)}")
    shown = " ".join(f"{k}={values[k]}" for k in rl.LANE_LEDGER_DEFAULTS if k != "off")
    if values["shared-files"]:
        shown += f"; shared-files {len(values['shared-files'])}"
    if problems:
        return "WARN", "; ".join(problems) + f" ({shown})"
    return "PASS", shown


def check_project_off(ctx):
    """`## project-off` of the user layer: the repositories listed and their devices; WARN when this repository is
    listed, for a dropped line, and for the section in a project file (not applied)."""
    rl = sibling("rules_layer")
    user, project, _ = rule_files(ctx)
    off, _ = rl.project_off(user)
    devices, _, warns = rl.project_off_here(user, ctx.cwd, timeout=rl.CHECK_IGNORE_SECONDS)
    problems = [ctx.shown(w) for w in warns]
    if devices:
        problems.insert(0, f"this repository: {', '.join(d for d in rl.PROJECT_OFF_DEVICES if d in devices)} off")
    if project is not None and project.name == rl.NEW_NAME:
        try:
            titles = [title for title, _ in rl.sections(project)]
        except (OSError, UnicodeDecodeError):
            titles = []
        if any(rl.section_id(title, ("project-off",)) for title in titles):
            problems.append(f"{ctx.shown(project)}: `## project-off` is read from the user layer only; this section is "
                            "not applied")
    ds = sibling("devenv_state")
    for key in sorted(off):  # a line that names no repository's main worktree turns nothing off
        try:
            real = (ds.usable_key(ds.git_project(key, timeout=rl.CHECK_IGNORE_SECONDS)["project"])
                    if Path(key).is_dir() else None)
        except Exception:
            real = None
        if real != key:
            problems.append(f"{ctx.shown(key)} matches no repository's main worktree; it turns nothing off")
    if off:
        shown = (f"{len(off)} repositor{'y' if len(off) == 1 else 'ies'} listed: "
                 + "; ".join(f"{ctx.shown(k)} ({', '.join(d for d in rl.PROJECT_OFF_DEVICES if d in v)})"
                             for k, v in sorted(off.items())))
    else:
        shown = "no repository listed"
    if problems:
        return "WARN", "; ".join(problems) + f" ({shown})"
    return "PASS", shown


def check_dispatch_check(ctx):
    """The `## dispatch-check` commands the Agent gate runs on a call with an `Order file:` line, both layers on one
    line; WARN for a command that cannot be split into a program and its arguments, one with a `~` argument (no
    shell expands it), a layer file that cannot be read, or a project file the gate takes as the repository's."""
    gate, bounded = sibling("hook_agent"), bounded_rules()
    gate.load_sibling = lambda name: bounded  # layer_files loads rules_layer only: it gets the one with the limit
    rl, _, layers = gate.layer_files(ctx.claude, ctx.cwd)  # the gate's own files and answer, so the two cannot differ
    try:
        commands = gate.dispatch_commands(rl, layers)
    except gate.NotOwn as exc:  # what to do stands first: a long path or reason may be cut at EVIDENCE_CHARS
        todo = ("make git answer, then run the doctor again" if exc.why.startswith(rl.NO_ANSWER) else
                "read its `## dispatch-check`, then delete it or make the file your own (untracked, one line changed)")
        return "WARN", f"order check not run, {todo}: {exc.why} (file {ctx.shown(exc.path)})"
    except Exception as exc:  # hook_agent.Skip: a rules file it cannot read
        return "WARN", f"cannot read the commands: {exc}"
    if not commands:
        return "PASS", "no command: no order is checked"
    problems, shown = [], []
    for layer, _path, raw in commands:
        shown.append(f"{layer}: `{raw}`")
        try:
            argv = shlex.split(raw)
            if not argv:
                raise ValueError("empty")
        except ValueError as exc:
            problems.append(f"{layer}: `{raw}` cannot run ({exc}); every call with an Order file line is refused")
            continue
        if any(a.startswith("~") for a in argv):  # no shell runs it: `~` stays a folder name and the check fails
            problems.append(f"{layer}: `{raw}` holds `~`, which nothing expands (the gate runs the command without a "
                            f"shell); write the absolute path, else every call with an Order file line is refused")
    text = "; ".join(shown) + " (run on a call with one `Order file:` line"
    if any(layer == "project" for layer, _, _ in commands):
        text += "; a project layer command is in a file the model can change"
    text += ")"
    if problems:
        return "WARN", "; ".join(problems) + f"; {text}"
    return "PASS", text


def check_work_paths(ctx):
    rl = bounded_rules()
    top, values, warns = rl.resolve_paths(ctx.cwd, ctx.home)
    git = functools.partial(rl.git, top, timeout=rl.CHECK_IGNORE_SECONDS)
    problems = [ctx.shown(w) for w in warns]
    silence = silent_git(ctx.cwd)
    if silence:  # the paths were then read from the folder itself and the ignore questions below say nothing
        problems.append(f"{rl.NO_ANSWER} ({silence}), so the repository's paths and ignore rules are not checked")
    def unsaid(rel, *codes) -> bool:
        """True, with the problem added, when git gave no answer to one of these questions about `rel`."""
        silence = next(filter(None, map(rl.git_silence, codes)), None)
        if silence:
            problems.append(f"{rl.NO_ANSWER} ({silence}), so whether git ignores {rel} is not checked")
        return silence is not None

    root = values["improve_root"][0]
    rel = root.relative_to(top).as_posix()
    if root.is_dir():
        code, _ = git("rev-parse", "--is-inside-work-tree")
        if not unsaid(rel, code) and code == 0:
            code, _ = git("check-ignore", "-q", "--", rel + "/")
            listed, tracked = git("ls-files", "--", rel)
            if not unsaid(rel, code, listed) and (code != 0 or tracked):
                problems.append(f"{rel} is not ignored by git: add `{rel}/` to .gitignore")
    records, records_layer = values["records_root"]
    if records_layer == "engine" and records.is_dir():  # a layer's own records_root is a choice; not judged
        rrel = records.relative_to(top).as_posix()
        code, _ = git("rev-parse", "--is-inside-work-tree")
        if not unsaid(rrel, code) and code == 0:
            code, _ = git("check-ignore", "-q", "--", rrel + "/")
            if not unsaid(rrel, code) and code == 0:
                problems.append(f"{rrel} is ignored by git: records_root is the engine default, so records are meant "
                                f"to be tracked; set records_root in a layer to keep them local")
    shown = "; ".join(f"{key} {v.relative_to(top).as_posix()} ({layer})" for key, (v, layer) in values.items())
    if problems:
        return "WARN", "; ".join(problems) + f" ({shown})"
    return "PASS", shown


SCRIPT_SUFFIXES = (".py", ".sh", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl")


def hook_commands(data):
    """Every hook handler's command words (`command` split as a shell would, then `args`) in a settings object."""
    hooks = data.get("hooks") if isinstance(data, dict) else None
    for groups in (hooks.values() if isinstance(hooks, dict) else ()):
        for group in groups if isinstance(groups, list) else ():
            for handler in (group.get("hooks") or []) if isinstance(group, dict) else ():
                if not isinstance(handler, dict) or not isinstance(handler.get("command"), str):
                    continue
                try:
                    words = shlex.split(handler["command"])
                except ValueError:
                    words = handler["command"].split()
                yield words + [a for a in handler.get("args") or [] if isinstance(a, str)]


def check_project_hook_scripts(ctx):
    """Script paths in the project's own hook commands exist. A hook whose script moved (a folder renamed or
    cleaned up) stops its gate without any message, so this is where a moved folder shows."""
    top = git_layers(ctx.cwd)[0] or ctx.cwd
    missing, seen = [], 0
    for path in (top / ".claude" / "settings.json", top / ".claude" / "settings.local.json"):
        data = read_json_file(path)
        if data is None:
            continue
        for words in hook_commands(data):
            for word in words:
                for var in ("${CLAUDE_PROJECT_DIR}", "$CLAUDE_PROJECT_DIR"):
                    word = word.replace(var, str(top))
                if "$" in word or not word.endswith(SCRIPT_SUFFIXES):
                    continue
                seen += 1
                target = ctx.home / word[2:] if word.startswith("~/") else Path(word)
                target = target if target.is_absolute() else top / target
                if not target.is_file():
                    missing.append(f".claude/{path.name}: {ctx.shown(target)}")
    if missing:
        return "WARN", f"{len(missing)} hook script(s) missing: " + ", ".join(missing)
    return "PASS", f"{seen} script path(s) in project hook commands exist" if seen else "no project hook scripts"


def check_priority(ctx):
    rl = sibling("rules_layer")
    user, project, _ = rule_files(ctx)
    layer, classes, warns = rl.priority(user, project)
    if layer is None:
        return "PASS", "no priority section"
    head = f"{layer} layer, {len(classes)} classes" + (f": {', '.join(cid for cid, _ in classes)}" if classes else "")
    if warns:
        return "WARN", f"{head}; " + "; ".join(ctx.shown(w) for w in warns)
    return "PASS", head


def check_worker_rules(ctx):
    regs = registrations(ctx.plugin_root)
    if not any(event == "SubagentStart" and any(str(a).endswith("/scripts/" + WORKER_HOOK) for a in h.get("args") or [])
               for event, _, h in regs):
        return "FAIL", f"SubagentStart hook scripts/{WORKER_HOOK} not registered in hooks/hooks.json"
    rl, hook = sibling("rules_layer"), sibling("hook_subagent_start")
    user, project, _ = rule_files(ctx)
    found, warns = rl.worker_rule_layers(user, project)
    text = found["user"] + found["project"]
    if warns:
        return "WARN", "; ".join(ctx.shown(w) for w in warns)
    if not text:
        return "PASS", ("SubagentStart hook registered; no worker-rules section"
                        "; whether the hook attaches: replay-subagent-start")
    if len(text) > hook.WORKER_CAP:
        return "WARN", (f"worker-rules are {len(text)} characters, over the {hook.WORKER_CAP} cap: not injected into "
                        f"tier subagents; shorten them")
    return "PASS", (f"SubagentStart hook registered; worker-rules {len(text)} of {hook.WORKER_CAP} characters"
                    "; whether the hook attaches: replay-subagent-start")


def check_baseline_drift(ctx):
    sync = sibling("baseline_sync")
    bundle = ctx.plugin_root / "baseline"
    try:
        found = sync.drift(ctx.home, bundle)
    except sync.SyncError as exc:
        return "FAIL", f"baseline sync would refuse: {exc}"
    try:
        copies = sync.copy_drift(ctx.home, bundle)  # the recorded folder only; the variable is never read here
    except sync.SyncError:
        copies = []
    if not copies:
        return found
    # one WARN result for each copy that is missing, differs or is old, so that none folds away or is cut
    return [Result("baseline-drift", found[0], one_line(found[1]))] + [
        Result("baseline-drift", "WARN", one_line(line)) for line in copies]


STATIC = (("python-version", check_python), ("plugin-version", check_plugin_version),
          ("hook-scripts", check_hook_scripts), ("skill-description", check_skill_descriptions),
          ("lean-state", check_lean_state), ("dev-state", check_dev_state),
          ("rules-both-files", check_both_files), ("rules-sections", check_sections),
          ("rules-limits", check_limits), ("rules-ignored", check_ignored), ("paths", check_paths),
          ("settings-names", check_settings_names), ("legacy-install", check_legacy_install),
          ("legacy-budget-hook", check_legacy_budget_hook), ("start-load", check_start_load),
          ("hook-errors", check_hook_errors), ("context-guard", check_context_guard),
          ("lane-ledger", check_lane_ledger), ("project-off", check_project_off),
          ("dispatch-check", check_dispatch_check),
          ("baseline-drift", check_baseline_drift), ("worker-rules", check_worker_rules), ("priority", check_priority), ("work-paths", check_work_paths),
          ("project-hook-scripts", check_project_hook_scripts))


def run_group(pairs, ctx):
    results, internal = [], False
    for check_id, fn in pairs:
        def call(fn=fn):
            try:
                return fn(ctx)
            except DoctorError as exc:  # an unusable input is a finding, not a doctor failure
                return "FAIL", str(exc)
        out, err = guarded(check_id, call)
        results += out
        internal = internal or err
    return results, internal


def static_checks(ctx):
    return run_group(STATIC, ctx)[0]


# --- replay ----------------------------------------------------------------------------------------------
class ReplayError(Exception):
    pass


def matches(matcher, tool: str) -> bool:
    if matcher in (None, "", "*"):
        return True
    try:
        return re.fullmatch(matcher, tool) is not None
    except re.error:
        return False


def replay_of(event, matcher):
    if event == "SessionStart":
        return "replay-session-start"
    if event == "Stop":
        return "replay-context"
    if event == "UserPromptSubmit":
        return "replay-prompt"
    if event == "SubagentStart":
        return "replay-subagent-start"
    if event == "SubagentStop":
        return "replay-stop"
    if event == "PostToolUse" and matches(matcher, "Bash"):
        return "replay-bash"
    if event == "PreToolUse" and matches(matcher, "Agent"):
        return "replay-agent"
    if event == "PreToolUse" and matches(matcher, "TaskCreate"):
        return "replay-tasks"
    if event == "PreToolUse" and matches(matcher, "Read"):
        return "replay-read"
    if event == "PreToolUse" and matches(matcher, HANDBACK_TOOL):
        return "replay-handback"
    if event == "UserPromptExpansion":
        return "replay-skill-typed"
    if event == "PreToolUse" and matches(matcher, "Skill"):
        return "replay-skill-model"
    return None


def over(lines: int, size: int) -> str:
    """The shorter of two texts: one over `lines` lines, one over `size` bytes."""
    by_lines = "x\n" * (lines + 5)
    by_bytes = "x" * (size + 5) + "\n"
    return by_lines if len(by_lines) <= len(by_bytes) else by_bytes


def text_lines(n: int) -> str:
    return "".join(f"line {i}\n" for i in range(1, n + 1))


def run_hook(argv, payload, cwd, env=None):
    try:
        proc = subprocess.run(argv, input=json.dumps(payload).encode("utf-8"), capture_output=True,
                              timeout=TIMEOUT, cwd=str(cwd), env=env)
    except FileNotFoundError:
        raise ReplayError(f"interpreter not found: {argv[0]}")
    except subprocess.TimeoutExpired:
        raise ReplayError(f"timed out after {TIMEOUT} s")
    except OSError as exc:
        raise ReplayError(f"cannot run {argv[0]} ({type(exc).__name__})")
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ReplayError(f"exit {proc.returncode}: {err[-1] if err else '(no stderr)'}")
    out = proc.stdout.decode("utf-8", "replace").strip()
    if not out:
        return None
    try:
        data = json.loads(out)
    except ValueError:
        raise ReplayError("stdout is not one JSON object")
    if not isinstance(data, dict):
        raise ReplayError("stdout is not one JSON object")
    return data


def denied(out) -> bool:
    spec = (out or {}).get("hookSpecificOutput") or {}
    return spec.get("hookEventName") == "PreToolUse" and spec.get("permissionDecision") == "deny"


def blocked(out) -> bool:
    return (out or {}).get("decision") == "block" or denied(out)


def bash_shape_problems(updated, original) -> list:
    """The doctor's own check of a Bash replacement object (independent of the hook's code)."""
    if not isinstance(updated, dict):
        return ["replacement is not an object"]
    problems = []
    for key, kind in BASH_KEYS.items():
        if key not in updated:
            problems.append(f"missing key {key}")
        elif type(updated[key]) is not kind:
            problems.append(f"{key} is {type(updated[key]).__name__}, not {kind.__name__}")
    problems += [f"original key dropped: {k}" for k in original if k not in updated]
    return problems


def limits_for(user_file, cwd: Path):
    rl = sibling("rules_layer")
    top, main_tree = git_layers(cwd)
    project = rl.project_file(top, main_tree)[0] if top else None
    return rl.limits([user_file, project])[0]


def event_rows(root: Path):
    return event_rows_of(root / "events.jsonl")


def event_rows_of(path: Path):
    rows = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    return rows


class Replay:
    """One registration replayed in its own temporary folder."""

    def __init__(self, ctx, handler, base: Path):
        self.ctx = ctx
        self.base = base
        self.root = base / "state"
        self.data = base / "data"
        self.proj = base / "project"
        for folder in (self.root, self.data, self.proj):
            folder.mkdir(parents=True)
        self.argv = command_line(handler, ctx, self.data) + ["--root", str(self.root)]
        self.ds = sibling("devenv_state")
        self.ds.dev_set(True, root=self.root)  # the replay checks that its own events are recorded
        self.lean(True)
        self.env = None  # the doctor's own
        self.cases = []

    def lean(self, on: bool):
        self.ds.lean_set(on, str(self.proj), root=self.root)

    def payload(self, event, **fields):
        base = {"session_id": SESSION, "transcript_path": str(self.base / "transcript.jsonl"),
                "cwd": str(self.proj), "permission_mode": "default", "hook_event_name": event}
        base.update(fields)
        return base

    def case(self, name, payload, expect, extra=()):
        """Run one input; `expect(out)` returns None when right, else the problem."""
        try:
            out = run_hook(self.argv + list(extra), payload, self.proj, self.env)
            problem = expect(out)
        except ReplayError as exc:
            problem = str(exc)
        self.cases.append((name, problem))

    def events(self, name, test):
        if not any(test(r) for r in event_rows(self.root)):
            self.cases.append((name, "no matching event in events.jsonl"))
        else:
            self.cases.append((name, None))


def init_repo(folder) -> str | None:
    """None after `git init` in `folder`, else the problem of the replay cases that need a repository there."""
    rl = sibling("rules_layer")
    code, _ = rl.git(folder, "init", "-q", timeout=rl.CHECK_IGNORE_SECONDS)
    if code == 0:
        return None
    silent = rl.git_silence(code)
    return f"{NOT_RUN} git init: {silent}" if silent else f"{NOT_RUN} git init exited {code}"


def expect_deny(out):
    return None if denied(out) else f"not denied ({json.dumps(out)[:120] if out else 'no output'})"


def expect_check_exit_3(out):
    """The order check's own exit 3 refused the call, not another problem before the check ran."""
    return None if denied(out) and " exited 3 for " in json.dumps(out) else f"not its exit 3: {json.dumps(out)[:120]}"


def expect_pass(out):
    return f"blocked: {json.dumps(out)[:120]}" if blocked(out) else None


def expect_silent(out):
    return None if out is None else f"output where none was expected: {json.dumps(out)[:120]}"


def replay_read(ctx, handler, base, matcher):
    uncovered = [t for t in READ_TOOLS if not matches(matcher, t)]
    if uncovered:
        return [("matcher covers Read, Write, Edit, Bash", f"matcher {matcher!r} misses " + ", ".join(uncovered))]
    r = Replay(ctx, handler, base)
    limits = limits_for(r.root / "devenv.local.md", r.proj)  # hook_read reads the user layer under --root
    big = r.proj / "big.txt"
    big.write_text(over(limits["read_lines"], limits["read_bytes"]), encoding="utf-8")
    small = r.proj / "small.txt"
    small.write_text("ok\n", encoding="utf-8")

    def tool(name, **tool_input):
        return r.payload("PreToolUse", tool_name=name, tool_input=tool_input, tool_use_id="toolu_doctor")

    state_tool = f"devenv-py {ctx.plugin_root}/scripts/devenv_state.py"
    r.case("deny large Read", tool("Read", file_path=str(big)), expect_deny)
    r.case("pass small Read", tool("Read", file_path=str(small)), expect_pass)
    r.case("deny lean off command", tool("Bash", command=f"{state_tool} lean off --cwd {r.proj} --py {ctx.python}"),
           expect_deny)
    r.case("deny Write of the lean state file",
           tool("Write", file_path=str(r.root / "lean-mode.json"), content="{}"), expect_deny)
    dev_off = f"devenv-py {ctx.plugin_root}/scripts/doctor.py dev off --py {ctx.python}"
    r.case("pass dev off", tool("Bash", command=dev_off),
           expect_pass)
    r.lean(False)
    r.case("pass large Read with lean off", tool("Read", file_path=str(big)), expect_pass)
    r.case("deny Write of a session transcript with lean off",
           tool("Write", file_path=str(r.root / "projects" / "-doctor" / f"{SESSION}.jsonl"), content="{}"),
           expect_deny)
    not_run = init_repo(r.proj)
    if not_run:
        r.cases.append(("deny Write of the review exemption file with lean off, deny Write of the round ledger",
                        not_run))
    else:
        r.case("deny Write of the review exemption file with lean off",
               tool("Write", file_path=str(r.proj / ".improve" / "state" / "review-exemptions.tsv"), content="x"),
               expect_deny)
        r.case("deny Write of the round ledger",
               tool("Write", file_path=str(r.proj / ".improve" / "state" / "review-rounds.tsv"), content="x"),
               expect_deny)
    review = f"{ctx.python} ~/.claude/scripts/devenv_engine.py review record {r.proj} doctor-verdict.md"
    r.case("pass review record", tool("Bash", command=review), expect_pass)
    sub = tool("Bash", command=review)
    sub["agent_id"] = "a0123456789abcdef"
    r.case("deny review record in a subagent", sub, expect_deny)
    for section, body in (("dispatch-check", "command: true"), ("review-rounds", "rounds: 10")):
        r.case(f"deny user {section} edit",
               tool("Write", file_path=str(r.root / "devenv.local.md"), content=f"## {section}\n{body}\n"),
               expect_deny)
    r.case("pass exempt-record", tool("Bash", command=f"{ctx.python} ~/.claude/scripts/devenv_engine.py exempt-record "
                                                      f"{r.proj} --key k --round 4 --quote yes --session {SESSION}"),
           expect_pass)
    lanes = f"{ctx.python} ~/.claude/scripts/devenv_engine.py lanes"
    r.case("deny Write of the lane ledger", tool("Write", file_path=str(r.root / "state" / "lanes" / "doctor.jsonl"),
                                                   content="{}"), expect_deny)
    r.case("deny removing the lane ledger folder", tool("Bash", command=f"rm -rf {r.root / 'state' / 'lanes'}"),
           expect_deny)
    r.case("pass the lanes command", tool("Bash", command=f"{lanes} add doctor-row --blocker lane --evidence x"),
           expect_pass)
    sub = tool("Bash", command=f"{lanes} done doctor-row")
    sub["agent_id"] = "a0123456789abcdef"
    r.case("deny a lanes change from a subagent", sub, expect_deny)
    r.events("record read_deny", lambda e: e.get("kind") == "read_deny" and e.get("guard") == 0)
    return r.cases


def replay_bash(ctx, handler, base, matcher):
    if not matches(matcher, "Bash"):
        return [("matcher covers Bash", f"matcher {matcher!r} misses Bash")]
    r = Replay(ctx, handler, base)
    limits = limits_for(sibling("rules_layer").user_file()[0], r.proj)  # hook_bash reads the home's user layer
    big = over(limits["bash_lines"], limits["bash_bytes"])

    def post(stdout):
        response = {"stdout": stdout, "stderr": "", "interrupted": False, "isImage": False,
                    "noOutputExpected": False}
        return r.payload("PostToolUse", tool_name="Bash", tool_input={"command": "doctor replay"},
                         tool_response=response, tool_use_id="toolu_doctor"), response

    payload, original = post(big)

    def replaced(out):
        spec = (out or {}).get("hookSpecificOutput") or {}
        if spec.get("hookEventName") != "PostToolUse" or "updatedToolOutput" not in spec:
            return f"not replaced ({json.dumps(out)[:120] if out else 'no output'})"
        problems = bash_shape_problems(spec["updatedToolOutput"], original)
        if problems:
            return "bad replacement shape: " + "; ".join(problems)
        if spec["updatedToolOutput"]["stdout"] == big:
            return "stdout not shortened"
        return None

    def untouched(out):
        spec = (out or {}).get("hookSpecificOutput") or {}
        return "replaced" if "updatedToolOutput" in spec else None

    r.case("replace large output", payload, replaced)
    r.case("pass small output", post("ok\n")[0], untouched)
    r.lean(False)
    r.case("pass large output with lean off", payload, untouched)
    r.events("record bash_replace", lambda e: e.get("kind") == "bash_replace" and e.get("replaced") == 1)
    return r.cases


def replay_stop(ctx, handler, base, matcher):
    r = Replay(ctx, handler, base)
    limit = limits_for(sibling("rules_layer").user_file()[0], r.proj)["return_lines"]
    long_text = text_lines(limit + 1)

    def stop(text, active=False):
        return r.payload("SubagentStop", stop_hook_active=active, agent_id="adoctorreplay",
                         agent_type="general-purpose", last_assistant_message=text,
                         agent_transcript_path=str(r.base / "agent.jsonl"))

    def expect_block(out):
        return None if (out or {}).get("decision") == "block" else "not blocked"

    r.case(f"block {limit + 1}-line return", stop(long_text), expect_block)
    r.case("pass short return", stop("done"), expect_pass)
    r.case("pass stop_hook_active", stop(long_text, active=True), expect_pass)
    r.lean(False)
    r.case("pass long return with lean off", stop(long_text), expect_pass)
    r.events("record return_block", lambda e: e.get("kind") == "return_block")
    return r.cases


def replay_handback(ctx, handler, base, matcher):
    if not matches(matcher, HANDBACK_TOOL):
        return [(f"matcher covers {HANDBACK_TOOL}", f"matcher {matcher!r} misses {HANDBACK_TOOL}")]
    r = Replay(ctx, handler, base)
    limit = limits_for(sibling("rules_layer").user_file()[0], r.proj)["return_lines"]
    long_text = text_lines(limit + 1)

    def handback(agent, text):
        return r.payload("PreToolUse", tool_name=HANDBACK_TOOL, tool_input={"message": text}, agent_id=agent,
                         agent_type="general-purpose", tool_use_id="toolu_doctor")

    r.case(f"deny {limit + 1}-line report", handback("adoctor1", long_text), expect_deny)
    r.case("pass the retry", handback("adoctor1", long_text), expect_pass)
    r.case("pass short report", handback("adoctor2", "done"), expect_pass)
    r.lean(False)
    r.case("pass long report with lean off", handback("adoctor3", long_text), expect_pass)
    r.events("record handback_deny", lambda e: e.get("kind") == "handback_deny")
    return r.cases


def replay_session_start(ctx, handler, base, matcher):
    r = Replay(ctx, handler, base)
    extra = ["--log", str(r.base / "context-budget.log")]
    payload = r.payload("SessionStart", source="startup")

    def context(out):
        return ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext")

    def notice(out):
        text = context(out)
        return None if isinstance(text, str) and text.startswith("lean-mode: on") else "no lean-mode notice"

    def off_notice(out):  # an off is shown to the model and the user at every start (leanon fix pass 3)
        text, shown = context(out), (out or {}).get("systemMessage") or ""
        if isinstance(text, str) and text.startswith("lean-mode: off") and "lean-mode: off" in shown:
            return None
        return f"no off notice with lean off: {(text or '')[:80]}"

    r.case("lean notice", payload, notice, extra)
    r.lean(False)
    r.case("off notice with lean off", payload, off_notice, extra)
    r.events("record session_start", lambda e: e.get("kind") == "session_start")
    return r.cases


def replay_context(ctx, handler, base, matcher):
    """Stop: a transcript at 10% of a 1,000,000-token window whose last text is the turn's message passes silently.
    Only the state folder under --root is written; settings and the user layer are read, never written."""
    r = Replay(ctx, handler, base)
    transcript = r.base / "transcript.jsonl"
    record = {"type": "assistant", "isSidechain": False, "sessionId": SESSION,
              "message": {"model": "claude-opus-5-5", "role": "assistant", "content": [{"type": "text", "text": "done"}],
                          "usage": {"input_tokens": 100000, "cache_creation_input_tokens": 0,
                                    "cache_read_input_tokens": 0, "output_tokens": 5}}}
    with transcript.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(record) + "\n")
    payload = r.payload("Stop", stop_hook_active=False, last_assistant_message="done", background_tasks=[],
                        session_crons=[])
    r.case("pass low usage", payload, expect_silent)
    r.cases += replay_lanes(ctx, handler, base, payload, transcript)
    return r.cases


def expect_lane_block(text):
    def expect(out):
        if (out or {}).get("decision") != "block" or text not in str(out.get("reason")):
            return f"no lane block naming {text!r} ({json.dumps(out)[:120] if out else 'no output'})"
        return None
    return expect


def expect_off_notice(out):
    if blocked(out) or "project-off" not in str((out or {}).get("systemMessage")):
        return f"no pass with a project-off notice ({json.dumps(out)[:120] if out else 'no output'})"
    return None


def replay_lanes(ctx, handler, base, payload, transcript):
    """The Stop lane check under --root and --home <temporary folder>: a waiting row whose declared blocker holds
    passes, a row without a holding blocker blocks, the same row passes once the user layer's `## project-off` lists
    the repository with lane-check, and (in a second state folder) a table end line without the ledger hash blocks."""
    ll = sibling("lane_ledger")
    home = base / "lanes-home"
    (home / ".claude").mkdir(parents=True)
    extra = ("--home", str(home))
    r = Replay(ctx, handler, base / "lanes-rows")
    shutil.copyfile(transcript, r.base / "transcript.jsonl")
    ledger = ll.ledger_file(r.root, ll.project_key(r.proj))
    row = {"op": "add", "session": SESSION, "ts": time.time(), "name": "replay-held",
           "blockers": [{"kind": "declared", "evidence": "waiting for an outside reply in the replay"}]}
    ll.append_event(ledger, row)
    lane_payload = dict(payload, cwd=str(r.proj), transcript_path=str(r.base / "transcript.jsonl"))
    r.case("pass a waiting row whose blocker holds", lane_payload, expect_silent, extra)
    ll.append_event(ledger, dict(row, name="replay-open", blockers=[{"kind": "none", "evidence": ""}]))
    r.case("block a waiting row without a holding blocker", lane_payload, expect_lane_block("replay-open"), extra)
    (home / ".claude" / "devenv.local.md").write_text(f"## project-off\n{r.proj}: lane-check\n", encoding="utf-8")
    r.case("pass a row without a blocker in a repository on the project-off list, with a notice", lane_payload,
           expect_off_notice, extra)
    t = Replay(ctx, handler, base / "lanes-table")
    shutil.copyfile(transcript, t.base / "transcript.jsonl")
    t.case("block a table end line without the ledger hash",
           dict(payload, cwd=str(t.proj), transcript_path=str(t.base / "transcript.jsonl"),
                last_assistant_message="| 1 | x |\nremaining 1 min · done by 00:00"),
           expect_lane_block(" table` output"), extra)
    return r.cases + t.cases


def replay_prompt(ctx, handler, base, matcher):
    """UserPromptSubmit: a full-answer keyword with lean off passes silently."""
    r = Replay(ctx, handler, base)
    r.lean(False)
    r.case("pass with lean off", r.payload("UserPromptSubmit", prompt="give me the full report"), expect_silent)
    return r.cases


def replay_tasks(ctx, handler, base, matcher):
    """PreToolUse of TaskCreate and TaskUpdate under --root: a subject over 80 characters is denied, one of 80 passes
    silently, and with lean off a long one passes silently. On a task list of 12 rows a TaskCreate is denied and a
    TaskUpdate passes silently; on one of 11 rows the TaskCreate passes silently."""
    uncovered = [t for t in ("TaskCreate", "TaskUpdate") if not matches(matcher, t)]
    if uncovered:
        return [("matcher covers TaskCreate and TaskUpdate", f"matcher {matcher!r} misses " + ", ".join(uncovered))]
    r = Replay(ctx, handler, base)
    # a repository of its own: the gate would read `task_rows` of one around the temporary folder
    init_repo(r.proj)
    rl = sibling("rules_layer")
    top = rl.git_layers(r.proj, timeout=rl.CHECK_IGNORE_SECONDS)[0]
    if top is not None and not os.path.samefile(top, r.proj):
        return [("judge task calls", f"{NOT_RUN} the temporary folder is inside another repository")]

    def call(tool, length):
        return r.payload("PreToolUse", tool_name=tool, tool_input={"subject": "x" * length}, tool_use_id="toolu_doctor")

    def task_list(rows):
        content = [{"id": str(i), "subject": "x", "status": "pending"} for i in range(1, rows + 1)]
        record = {"type": "attachment", "attachment": {"type": "task_reminder", "content": content, "itemCount": rows}}
        (r.base / "transcript.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")

    task_list(11)
    for tool in ("TaskCreate", "TaskUpdate"):
        r.case(f"deny a long {tool} subject", call(tool, 81), expect_deny)
        r.case(f"pass a short {tool} subject", call(tool, 80), expect_silent)
    r.case("pass a TaskCreate at 11 rows", call("TaskCreate", 1), expect_silent)
    task_list(12)
    r.case("deny a TaskCreate at 12 rows", call("TaskCreate", 1), expect_deny)
    r.case("pass a TaskUpdate at 12 rows", call("TaskUpdate", 1), expect_silent)
    r.lean(False)
    r.case("pass a long subject with lean off", call("TaskCreate", 81), expect_silent)
    return r.cases


DOCTOR_RULE = "doctor replay rule"


def replay_subagent_start(ctx, handler, base, matcher):
    """SubagentStart under --root: a type with no definition passes silently; a definition that sets
    `omitClaudeMd: true` gets the user layer's `## worker-rules` by its type name and by a lane name made of its
    pins; a lane name no such definition pins passes silently."""
    r = Replay(ctx, handler, base)
    agents = r.root / "agents"
    agents.mkdir(exist_ok=True)
    (agents / "doctor-replay-tier.md").write_text(
        "---\nname: doctor-replay-tier\ndescription: replay\nmodel: haiku\neffort: low\nomitClaudeMd: true\n---\n"
        "Replay.\n", encoding="utf-8")

    def start(agent_type):
        return r.payload("SubagentStart", agent_id="adoctorstart", agent_type=agent_type)

    def expect_rules(out):
        text = ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext")
        if isinstance(text, str) and DOCTOR_RULE in text:
            return None
        return f"no worker rules in the output ({json.dumps(out)[:120] if out else 'no output'})"

    r.case("pass a type that is not a tier", start("general-purpose"), expect_silent)
    r.case("pass a tier without worker-rules", start("doctor-replay-tier"), expect_silent)
    (r.root / "devenv.local.md").write_text(f"## worker-rules\n- {DOCTOR_RULE}\n", encoding="utf-8")
    r.case("inject worker-rules by type name", start("doctor-replay-tier"), expect_rules)
    r.case("inject worker-rules by lane name", start("doctor-replay-lane-haiku-low"), expect_rules)
    r.case("pass a lane name no omitting definition pins", start("doctor-replay-lane-opus-max"), expect_silent)
    return r.cases


def replay_agent(ctx, handler, base, matcher):
    """The Agent gate under --root: on with the tier group of the manifest chosen, a made-up type that pins its
    model and effort, a call without effort and a cheaper call denied, the pinned call and a fork with its reason line
    passed; the name rule, a required prompt line, a call it cannot judge, an unrecorded verdict and a failing
    dispatch-check command; then the project-off list."""
    uncovered = [t for t in ("Agent", "Task") if not matches(matcher, t)]
    if uncovered:
        return [("matcher covers Agent and Task", f"matcher {matcher!r} misses " + ", ".join(uncovered))]
    r = Replay(ctx, handler, base)
    _, groups = sibling("baseline_sync").read_manifest(ctx.plugin_root / "baseline")
    tier = sorted({g for t, g in groups.items() if t.startswith("agents/")})
    state = r.root / "state"
    state.mkdir(exist_ok=True)
    (state / "devenv-baseline.json").write_text(json.dumps({"consent": True, "groups": tier}), encoding="utf-8")
    agents = r.root / "agents"
    agents.mkdir(exist_ok=True)
    (agents / "doctor-replay-agent.md").write_text("---\nname: doctor-replay-agent\ndescription: replay\nmodel: opus\n"
                                                   "effort: xhigh\n---\nReplay.\n", encoding="utf-8")

    def call(**tool_input):
        return r.payload("PreToolUse", tool_name="Agent", tool_use_id="toolu_doctor",
                         tool_input=dict({"description": "d", "prompt": "p"}, **tool_input))

    r.case("deny a call without effort", call(subagent_type="general-purpose", model="opus"), expect_deny)
    r.case("deny a call below the pinned model and effort",
           call(subagent_type="doctor-replay-agent", model="haiku", effort="low"), expect_deny)
    r.case("pass the pinned model and effort", call(subagent_type="doctor-replay-agent", model="opus",
                                                    effort="xhigh"), expect_silent)
    r.case("pass a fork with its reason", call(subagent_type="fork",
                                                    prompt="FORK_REASON: conversation-context\nGo on."), expect_silent)
    r.case("deny a bare fork", call(subagent_type="fork"), expect_deny)
    r.case("pass a pinned name", call(subagent_type="doctor-replay-agent", model="opus",
                                                      effort="xhigh", name="replay-opus-xhigh"), expect_silent)
    r.case("deny other name tokens",
           call(subagent_type="doctor-replay-agent", model="opus", effort="xhigh", name="replay-haiku-low"),
           expect_deny)
    r.case("deny a name on an unpinned type",
           call(subagent_type="general-purpose", model="opus", effort="high", name="replay-opus-high"), expect_deny)
    (agents / "doctor-replay-upper.md").write_text("---\nname: doctor-replay-upper\ndescription: replay\nmodel: opus\n"
                                                   "effort: high\ndevenv-requires-line: Replay basis\n---\nReplay.\n",
                                                   encoding="utf-8")
    r.case("deny a missing required line",
           call(subagent_type="doctor-replay-upper", model="opus", effort="high"), expect_deny)
    r.case("pass a required line",
           call(subagent_type="doctor-replay-upper", model="opus", effort="high", prompt="- Replay basis: 1"),
           expect_silent)
    r.case("deny what it cannot judge", r.payload("PreToolUse", tool_name="Agent", tool_use_id="toolu_doctor",
                                                          tool_input="not an object"), expect_deny)
    not_run = init_repo(r.proj)
    if not_run:
        r.cases.append(("deny an unrecorded verdict, deny a failing order check", not_run))
    else:
        verdict = r.proj / "replay-review-verdict.md"
        verdict.write_text("line 1\nH 1 · M 0 · L 0\n", encoding="utf-8")
        r.case("deny an unrecorded verdict",
               call(subagent_type="general-purpose", model="opus", effort="high", prompt=f"Verdict file: {verdict}"),
               expect_deny)
        verdict.unlink()
        order = r.proj / "replay-order.md"
        order.write_text("order\n", encoding="utf-8")
        (r.proj / ".claude").mkdir(exist_ok=True)
        layer = r.proj / ".claude" / "devenv.local.md"
        check = f"{shlex.quote(ctx.python)} -c {shlex.quote('import sys; sys.exit(3)')}"
        layer.write_text(f"## dispatch-check\ncommand: {check}\n", encoding="utf-8")
        r.case("deny a failing order check",
               call(subagent_type="general-purpose", model="opus", effort="high", prompt=f"Order file: {order}"),
               expect_check_exit_3)
        layer.unlink()
    user = r.root / "devenv.local.md"  # the user layer under --root
    user.write_text(f"## project-off\n{base / 'elsewhere'}: agent-gate\n", encoding="utf-8")
    r.case("deny when the project-off list names another repository",
           call(subagent_type="general-purpose", model="opus"), expect_deny)
    user.write_text(f"## project-off\n{r.proj}: agent-gate\n", encoding="utf-8")
    r.case("pass a denied call in a repository on the project-off list",
           call(subagent_type="general-purpose", model="opus"), expect_pass)
    return r.cases


def replay_skill(ctx, handler, base, mode):
    """A skill call under --root with DEVENV_USAGE_LOG set to a temporary folder (a hook that misses --root cannot reach
    the real record): no output, one usage line of the skill in the folder where developer mode is on, none where it is
    off."""
    skills = sorted(p.parent.name for p in (ctx.plugin_root / "skills").glob("*/SKILL.md"))
    if not skills:
        return [("a skill to call", "no skills/*/SKILL.md in the plugin")]
    cases = []
    for on, name in ((True, "leave one line while developer mode is on"),
                     (False, "leave no line while developer mode is off")):
        r = Replay(ctx, handler, base / ("on" if on else "off"))
        r.ds.dev_set(on, root=r.root)
        r.env = {**os.environ, "DEVENV_USAGE_LOG": str(r.base / "stray-usage")}
        called = "devenv:" + skills[0]
        if mode == "typed":
            payload = r.payload("UserPromptExpansion", expansion_type="slash_command", command_name=called,
                                command_source="plugin", command_args="", prompt="/" + called)
        else:
            payload = r.payload("PreToolUse", tool_name="Skill", tool_use_id="toolu_doctor",
                                tool_input={"skill": called})

        def expect(out, root=r.root, want=[("skill", skills[0], mode)] if on else []):
            found = [(row.get("kind"), row.get("name"), row.get("mode"))
                     for path in sorted((root / "usage").glob("*.jsonl")) for row in event_rows_of(path)]
            if found != want:
                return f"usage lines {found}, not {want}"
            return expect_silent(out)

        r.case(name, payload, expect)
        cases += r.cases
    return cases


def replay_skill_typed(ctx, handler, base, matcher):
    return replay_skill(ctx, handler, base, "typed")


def replay_skill_model(ctx, handler, base, matcher):
    return replay_skill(ctx, handler, base, "model")


REPLAY_FN = {"replay-session-start": replay_session_start, "replay-read": replay_read,
             "replay-handback": replay_handback, "replay-bash": replay_bash, "replay-stop": replay_stop,
             "replay-context": replay_context, "replay-prompt": replay_prompt,
             "replay-subagent-start": replay_subagent_start, "replay-agent": replay_agent, "replay-tasks": replay_tasks,
             "replay-skill-typed": replay_skill_typed, "replay-skill-model": replay_skill_model}


def replay_checks(ctx, only=None):
    wanted = [cid for cid in REPLAYS if only is None or cid in only]
    try:
        regs = registrations(ctx.plugin_root)
    except DoctorError as exc:
        return [Result(cid, "FAIL", one_line(str(exc)) + " " + SCOPE) for cid in wanted]
    try:
        tmp = Path(tempfile.mkdtemp(prefix="devenv-doctor-")).resolve()  # hooks may resolve cwd symlinks
    except OSError as exc:
        return [Result(cid, "SKIP", f"no temporary folder ({type(exc).__name__}) {SCOPE}")
                for cid in wanted]
    results = []
    try:
        for cid in wanted:
            mine = [(m, h) for e, m, h in regs if replay_of(e, m) == cid]
            if not mine:
                results.append(Result(cid, "FAIL", f"not registered in hooks/hooks.json {SCOPE}"))
                continue
            cases = []
            for i, (matcher, handler) in enumerate(mine):
                try:
                    cases += REPLAY_FN[cid](ctx, handler, tmp / f"{cid}-{i}", matcher)
                except DoctorError as exc:
                    cases.append(("registration", str(exc)))
            failed = [f"{name}: {problem}" for name, problem in cases if problem]
            if failed:
                skip = all(problem.startswith(NOT_RUN) for _, problem in cases if problem)
                results.append(Result(cid, "SKIP" if skip else "FAIL", one_line("; ".join(failed)) + " " + SCOPE))
            else:
                results.append(Result(cid, "PASS", one_line(", ".join(n for n, _ in cases)) + " " + SCOPE))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return results


# --- live ------------------------------------------------------------------------------------------------
def current_version(ctx):
    m = re.search(r'^VERSION = "([^"]+)"', (ctx.plugin_root / "scripts" / "run_log.py").read_text(encoding="utf-8"),
                  re.M)
    return m.group(1) if m else None


def load_events(path: Path):
    """(rows, unreadable line count)."""
    rows, bad = [], 0
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                row = None
            if isinstance(row, dict):
                rows.append(row)
            else:
                bad += 1
    return rows, bad


def live_checks(ctx):
    version = current_version(ctx)
    rows, _ = load_events(ctx.events_file)
    rows = [r for r in rows if r.get("version") == version]
    mode = sibling("devenv_state").dev_status(root=ctx.state_root)["state"]
    results = []
    for cid, kind in LIVE:
        mine = [r for r in rows if r.get("kind") == kind]
        note = ""
        if kind == "read_deny":
            guard = sum(1 for r in mine if r.get("guard") == 1)
            unknown = sum(1 for r in mine if r.get("unknown") == 1)
            fired = sum(1 for r in mine if r.get("guard") in (0, None) and r.get("unknown") in (0, None))
            note = f"; guard={guard} unknown={unknown} (counted apart)"
        elif kind == "bash_replace":
            fired = sum(1 for r in mine if r.get("replaced") == 1)
            note = (f"; not replaced={len(mine) - fired}; a replacement of the wrong shape is logged only in the "
                    "harness debug file, which live cannot read")
        else:
            fired = len(mine)
        if fired:
            results.append(Result(cid, "PASS", one_line(f"{kind}={fired} in version {version}{note}")))
        else:
            results.append(Result(cid, "SKIP", one_line(f"{NO_LIVE} {kind} in version {version}; "
                                                        f"developer mode {mode}{note}")))
    return results


# --- run, render, exit -----------------------------------------------------------------------------------
def run_all(ctx):
    results, internal = run_group(STATIC, ctx)
    for check_id, fn in (("replay", lambda: replay_checks(ctx)), ("live", lambda: live_checks(ctx))):
        out, err = guarded(check_id, fn)
        results += out
        internal = internal or err
    return results, internal


def render(results, verbose=False):
    lines = [f"DOCTOR {r.id} {r.status} {r.evidence}" for r in results if verbose or r.status != "PASS"]
    counts = {s: sum(1 for r in results if r.status == s) for s in STATUSES}
    lines.append("DOCTOR summary " + " ".join(f"{s.lower()}={counts[s]}" for s in STATUSES))
    return lines


def exit_code(results, internal):
    if internal:
        return 2
    if any(r.status == "FAIL" or (r.status == "SKIP" and r.id.startswith("replay")) for r in results):
        return 1
    return 0


# --- dev and init-project --------------------------------------------------------------------------------
def dev_line(st) -> str:
    since = f" (since {st['since']})" if st.get("since") else ""
    error = f" ({st['error']})" if st.get("error") else ""
    return f"developer mode: {st['state']}{since}{error}"


def dev_report(ctx) -> int:
    st = sibling("devenv_state").dev_status(root=ctx.state_root)
    if st["state"] == "off":
        print("developer mode is off, so no runs or hook events are being recorded "
              "(turn it on with /devenv:doctor dev on); older records follow if any")
    elif st["state"] == "unknown":
        print(f"developer mode is unknown ({st['error']}), so nothing is being recorded")
    else:
        print(dev_line(st))
    rows, bad = load_events(ctx.events_file)
    if not rows and not bad:
        print(f"events: none at {ctx.shown(ctx.events_file)}")
    else:
        print(f"events: {ctx.shown(ctx.events_file)} ({len(rows)} lines, {bad} unreadable)")
        for version in sorted({str(r.get("version")) for r in rows}):
            mine = [r for r in rows if str(r.get("version")) == version]
            parts = []
            for kind in sorted({str(r.get("kind")) for r in mine}):
                of_kind = [r for r in mine if str(r.get("kind")) == kind]
                part = f"{kind}={len(of_kind)}"
                if kind == "read_deny":
                    part += (f" (guard={sum(1 for r in of_kind if r.get('guard') == 1)} "
                             f"unknown={sum(1 for r in of_kind if r.get('unknown') == 1)})")
                if kind == "bash_replace":
                    part += f" (replaced={sum(1 for r in of_kind if r.get('replaced') == 1)})"
                parts.append(part)
            returned = sum(r.get("bytes") for r in mine if r.get("kind") in ("return_block", "handback_deny",
                                                                             "return_pass")
                           and isinstance(r.get("bytes"), int))
            print(f"version {version}: {' '.join(parts)} return_bytes={returned}")
    value = os.environ.get("HANDOFF_LOG")
    if value == "off":
        print("run log: off (HANDOFF_LOG=off)")
        return 0
    log = Path(value) if value else ctx.claude / "handoffs" / ".state" / "runs.jsonl"
    if not log.is_file() and not Path(str(log) + ".1").is_file():
        print(f"run log: none at {ctx.shown(log)}")
        return 0
    print(f"run log: {ctx.shown(log)}")
    sys.stdout.flush()
    return sibling("run_report").main(["--log", str(log)])


def dev_command(action, ctx) -> int:
    if action == "report":
        return dev_report(ctx)
    ds = sibling("devenv_state")
    try:
        st = ds.dev_status(root=ctx.state_root) if action == "status" else ds.dev_set(action == "on",
                                                                                       root=ctx.state_root)
    except OSError as exc:
        print(f"doctor: developer mode not changed: {exc}", file=sys.stderr)
        return 1
    print(dev_line(st))
    return 1 if st["state"] == "unknown" else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="doctor.py", description="devenv doctor")
    parser.add_argument("command", nargs="*", help="nothing (checks) | dev on|off|status|report | init-project")
    parser.add_argument("--cwd", default=None, help="project folder (default: the current folder)")
    parser.add_argument("--python", default=None, help="interpreter the hooks run with (default: this one)")
    parser.add_argument("--home", default=None, help="home folder stand-in for tests")
    parser.add_argument("--verbose", action="store_true", help="print PASS lines too")
    parser.add_argument("--append-gitignore", action="store_true", help="init-project: append the line")
    args = parser.parse_intermixed_args(argv)
    try:
        ctx = Context(home=args.home or Path.home(), cwd=args.cwd or os.getcwd(),
                      python=args.python or sys.executable)
        cmd = args.command
        if cmd[:1] == ["dev"] and len(cmd) == 2 and cmd[1] in ("on", "off", "status", "report"):
            return dev_command(cmd[1], ctx)
        if cmd == ["init-project"]:
            rules = sibling("rules_layer")
            code, lines = rules.init_project(ctx.cwd, append_gitignore=args.append_gitignore, home=ctx.home)
            rules.write_init_lines(lines)
            return code
        if cmd:
            parser.print_usage(sys.stderr)
            print(f"doctor.py: error: unknown command: {' '.join(cmd)}", file=sys.stderr)
            return 2
        results, internal = run_all(ctx)
        for line in render(results, verbose=args.verbose):
            print(line)
        return exit_code(results, internal)
    except Exception as exc:  # the doctor's own failure is exit 2, with one line
        print(f"doctor.py: internal error ({type(exc).__name__}: {exc})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("doctor.py", main) if usage_log else main())
