#!/usr/bin/env python3
"""Rule layers for devenv: engine defaults (constants here), then the user layer, then the project layer.

Files:
  user layer     ~/.claude/devenv.local.md, else ~/.claude/handoff-rules.local.md (the older name)
  project layer  <toplevel>/.claude/devenv.local.md, then the main worktree's when the toplevel is a linked
                 worktree; when neither exists, .claude/handoff-rules.local.md in the same order
When both names exist in one layer, the new one is used and a `WARNING: both ...` line says so.

A `## <id>` section is an override point. A project file named devenv.local.md may hold any id in
KNOWN_SECTIONS; a file with the older name keeps the four handoff ids only (so its output does not change).
Any other `## ` section prints `WARNING: rules file section outside override points: <title>` and is not
applied. The user layer has no section restriction. Sections inside ``` or ~~~ fences are not sections.

`## lean-limits` holds `key: positive integer` lines (keys in DEFAULT_LIMITS). A later layer wins; a bad
value keeps the value from the layer below it (the engine default when no layer set it) and warns. A value
over LIMIT_CAP_FACTOR times the engine default is cut to that cap and warns: the model can write these
files while lean mode is on, so without a cap one large value would turn the limits off.

`## paths` holds `key: relative path` lines. The engine sets the structure and three defaults (PATH_DEFAULTS:
improve_root, artifacts_root, records_root); any other key is the project's own (a ledger, a backlog, ...) and the engine
neither names nor defaults it. A key name is PATH_KEY ([a-z][a-z0-9_]*, at most 40 characters); a later layer
wins; a value that is not a relative path inside the project (empty, a leading / or ~, or a .. part) keeps the
value from the layer below it and warns. A value never refers to another key.

`## lane-ledger` (lane_ledger) holds `key: value` lines the lane ledger (lane_ledger.py) reads. The user layer
sets each value within LANE_LEDGER_RANGES and may set `off: true`; the project layer may only make the check
stricter (LANE_LEDGER_TIGHTER: lower the minutes and renewals down to the range floor, raise `max-running`), add
`shared-files` globs, `footer` patterns and `hand-footer` phrases to look for, and rename columns
(`label-<column>`). A project value
that loosens, `off` in a project file, and an unknown key warn and are not applied: the project file is in the
repository the model edits every day.

`## project-off` (project_off, project_off_here; user layer only) holds `<absolute path>: <device>, ...` lines: the
repository whose main worktree is that path (its linked worktrees and subfolders included) runs without the listed
devices. Devices are a closed list (PROJECT_OFF_DEVICES: `agent-gate`, the Agent call gate; `lane-check`, the Stop
hook's lane check; `lane-idle`, only the idle check inside the lane check). The evidence guard and the user layer's
guarded sections are never devices. A path that is not absolute (a relative path, a leading ~, a .. part), a line
without devices, and a line naming an unknown device warn and are dropped whole. Paths are compared in
devenv_state.path_key form (`/` separators, no trailing slash, Windows forms lower-cased), the same form as the project
key.

`## premise` (premise) holds `rule-files: <path or glob>, ...` lines: rules files the premise check reads cited
lines of (rule_cites, read_cite; dispatch_check.py reads them at the order check), added to the engine's list (a file
in a folder named rules, a file named CLAUDE.md, and the user layer's closed list USER_RULE_PATHS). Both layers only
add: each takes its first PREMISE_FILES relative paths of at most PREMISE_ITEM_CHARS characters, and any other key
(`off`, a key that removes a file) and every item left out warns and is not applied.

`## second-judgment` (second_judgment; project layer only) holds one `lane:` line naming the agent type that runs
the second judgment of a unit after implementation: one of SECOND_JUDGMENT_LANES, SECOND_JUDGMENT_DEFAULT when no
project file sets it. The section in the user layer is not read and warns. A value outside the list
(SECOND_JUDGMENT_CLOSED, the lane of the outside review tool, included), no or a second `lane:` line, any other key
or line, the section in the older file name and an unreadable project file are problems: the `second-judgment`
command exits 3 and never falls back to the default.

`## grade-gates` (grade_gates; project layer only) holds `gate: <glob>` lines, one gate path glob of the repository per
line (relative to the repository root; `*` and `?` stay within one path part, `**` crosses them; a value ending in
`/` names everything under that folder). dispatch_check.py proposes grade ④ for an implementation order whose write
list holds a path one of them matches. The user layer's section is not read and gives a note. Any other line in the
section, an empty, absolute or `..` value, a value with a space, an unreadable
project file and the section in the older file name are problems with the line number: the order check of an
implementation order fails on them.

`## lanes` (lanes; project layer only) holds `<role>[@<grade>]: <type>` lines (LANE_LINE: a role of LANE_ROLES, an
optional grade 1 to 4, one type name). It replaces only the keys it writes in the engine's default table, which holds
the same lines and is read from ~/.claude/LANE_TABLE when setup placed it there, else from the plugin's
baseline/files/LANE_TABLE (LANE_SOURCE). For a grade, `<role>@<grade>` beats `<role>`. A type is taken when its
definition (agent_def.py) pins both model and effort (lane_pins, the Agent gate's rule, and an `inherit` effort pins
nothing here either) in values the order's role line takes. A project key without a grade does not replace a table key
with one. The user layer's section is not read and warns. Any other line of the section or the table (blank lines and
`#` comments aside), a key given twice, the second-judgment key, a line that only looks like the heading `## lanes`
(two or more `#` and a title starting with `lane` that is not another override point's, or one `#` and the word
`lanes` alone, LANES_LOOKALIKE; any other one-`#` line is a comment), a code fence the section never closes, a type
that cannot be used (in the table too: a table without a plain key for each of the four roles is an old placed table;
that is the only staleness check), the section in the older file name, an unreadable file and a placed table that
cannot be checked are problems with the line number: `lanes-for` exits 3 and never falls back to the default.

`## context-guard` (context_guard: `warn`, `block`, `max-blocks`, `off` and `window` lines),
`## lean-full-keywords` (lean_full_keywords: `- <keyword>` lines and `defaults: on|off`), `## doctor-settings`
(USER_ONLY_IDS, read by doctor.py) and `## project-off` are read from the user layer only. They are not override
points, so a project file that holds them gets the outside-override-points warning and the section is not applied.

CLI (exit 0 done, 1 write failure or the line was appended but the file is still not ignored, 2 usage):
  rules_layer.py init-project <top> [--append-gitignore]
    Creates <toplevel>/.claude/devenv.local.md as a sample with no live section, never over an existing
    file. When git does not ignore the file, prints the .gitignore line and a `git check-ignore -v`
    command to confirm it; `--append-gitignore` appends the line instead.
  rules_layer.py paths <dir> [--key <key> | --json] [--relative] [--strict] [--require <key>,...]
                      [--main-worktree] [--home <dir>]
    Resolves `## paths` for the project holding <dir> (the git toplevel, else <dir> itself, shown as
    `(not a git repository)`) and prints `toplevel: <path>`, then `<key>: <absolute path> (<layer>)` per key.
    --key prints one path; --relative prints root-relative values; --json prints toplevel, git, main_worktree,
    linked_worktree, keys {value, path, layer} and warnings in one call. --strict stops (exit 3, one stderr
    line, no stdout) on a problem in the asked range: a bad value, key name or repeated key, a line that is not
    `key: value`, an unreadable layer file, `## paths` in the older file name, overlapping improve_root and
    artifacts_root (the last four always count); a records_root problem stops only a call for records_root or
    one without --key. --require: each listed key must be set by a layer (exit 3).
    --main-worktree: the main worktree is both the base folder and the project file. --home <dir> replaces the
    user layer's home; no environment variable changes it. Exit: 0 done, 1 --key not set, 2 usage, 3 config.
  rules_layer.py priority <dir> [--home <dir>]
    Prints `layer: <user|project>` and the `## priority` classes as `N. <id>: <description>`, highest first,
    or `none` (exit 0). The project layer's section wins whole. Warnings go to stderr; usage errors exit 2.
  rules_layer.py second-judgment <dir> [--home <dir>]
    Prints `lane: <type> (<engine|project>)` for the project holding <dir> (exit 0); warnings go to stderr.
    A problem prints one stderr line `second-judgment: <reason>` and nothing on stdout (exit 3); usage errors exit 2.
  rules_layer.py lanes-for <dir> [--grade <1-4>] [--home <dir>]
    Prints one line per role, `<key>: <type> · <model> · <effort> · <default|project>`, for the project holding <dir>
    (exit 0); with --grade the key of that grade where one is written. Warnings go to stderr. A problem prints one
    stderr line `lanes-for: <reason>` and nothing on stdout (exit 3); usage errors exit 2.
"""
from __future__ import annotations

import fnmatch
import importlib.util
import json
import os
import posixpath
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

NEW_NAME = "devenv.local.md"
LEGACY_NAME = "handoff-rules.local.md"
HANDOFF_IDS = ("runner-completion", "state-files", "forbidden-writes", "values")
CYCLE_IDS = ("plan-lane", "approval-points", "critic-lanes", "external-critic", "judge-conditions",
             "review-rounds", "grading", "ledger", "dispatch-check", "priority-queue", "lane-ledger",
             "limits", "naming", "adapters")
ENGINE_IDS = ("lean-limits", "paths", "worker-rules", "priority", "premise", "second-judgment", "grade-gates",
              "lanes")
GATE_LINE = re.compile(r"gate:(.*)")  # `## grade-gates` (grade_gates): one `gate: <glob>` per line, nothing else
# `## lanes` (lanes; project layer only) and the engine's default table: `<role>[@<grade>]: <type>` lines. The type
# names live only in the default table of the baseline bundle, which setup places at LANE_TABLE under ~/.claude.
LANE_ROLES = ("implement", "review", "goal-review", "plan")
LANE_KEY = re.compile(r"(implement|review|goal-review|plan)(?:@([1-4]))?")
LANE_LINE = re.compile(r"^(implement|review|goal-review|plan)(?:@([1-4]))?:\s*(\S+)$")
LANE_TABLE = "scripts/devenv_lanes.txt"
LANE_SOURCE = Path(__file__).resolve().parent.parent / "baseline" / "files" / LANE_TABLE
LANE_PART = re.compile(r"[^·\s]+")  # one part of the order's role line `<id> · <model> · <effort>` (O5)
# Read from the user layer only (doctor.py); not an override point, so a project file gets the warning.
USER_ONLY_IDS = ("doctor-settings", "project-off")
KNOWN_SECTIONS = HANDOFF_IDS + CYCLE_IDS + ENGINE_IDS
# The outside review tool's lane is known and refused until the unit that defines its call and verdict opens it.
SECOND_JUDGMENT_DEFAULT = "judge-xhigh"
SECOND_JUDGMENT_LANES = ("judge-xhigh", "judge-med", "judge-unit-max")
SECOND_JUDGMENT_CLOSED = "cross-critic"
DEFAULT_LIMITS = {"read_bytes": 32768, "read_lines": 400, "bash_bytes": 16384, "bash_lines": 200,
                  "bash_head_lines": 40, "return_lines": 30, "return_chars": 2500}
# A layer may raise a limit to at most 4 x its default (read_lines 1600, return_lines 120, ...). The rules files
# are not guarded while lean mode is on, so this cap is what keeps a written value from switching enforcement
# off; 4 x leaves room for a project with long files while one read still stays a bounded part of the context.
LIMIT_CAP_FACTOR = 4
OUTSIDE_WARNING = "WARNING: rules file section outside override points:"
GITIGNORE_LINE = ".claude/" + NEW_NAME
IGNORED, NOT_IGNORED, NOT_APPLICABLE = "ignored", "not ignored", "not applicable"
LIMIT_LINE = re.compile(r"^(?:[-*]\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*?)\s*$")
KEY_LINE = re.compile(r"^(?:[-*]\s+)?([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*?)\s*$")
# `## context-guard` (user layer only): percentages of the context window and blocks per fill cycle. `window`
# None means the hook works the window out itself. Ranges bound what a written value can do; the hook lowers
# `block` further to stay before Claude Code's auto-compaction (hook_context.levels), so a set 97 still blocks
# in time. `max-blocks` 0 would be `off` in disguise, so `off: true` is the one visible way to turn it off.
CONTEXT_GUARD_DEFAULTS = {"warn": 70, "block": 94, "max-blocks": 2, "off": False, "window": None}
CONTEXT_GUARD_RANGES = {"warn": (1, 96), "block": (50, 97), "max-blocks": (1, 5), "window": (100_000, 2_000_000)}
# `## lane-ledger`: values the lane ledger reads (lane_ledger.py). `footer` is the table's end line template
# ({N} the remaining minutes, {HH:MM} the local finish time); `footers` lists every template the stop looks for.
LANE_FOOTER = "remaining {N} min · done by {HH:MM}"
LANE_LEDGER_DEFAULTS = {"declared-minutes": 60, "declared-renewals": 2, "busy-minutes": 10, "stale-minutes": 30,
                        "max-running": 10, "off": False}
LANE_LEDGER_RANGES = {"declared-minutes": (10, 240), "declared-renewals": (0, 5), "busy-minutes": (2, 60),
                      "stale-minutes": (10, 120), "max-running": (1, 40)}
# The direction a project value may move a value (stricter only): every key lowers except max-running, which a
# capacity blocker compares against, so a lower cap would make that blocker easier to claim.
LANE_LEDGER_TIGHTER = {"declared-minutes": "lower", "declared-renewals": "lower", "busy-minutes": "lower",
                       "stale-minutes": "lower", "max-running": "higher"}
LANE_COLUMNS = ("number", "lane", "state", "blocker", "evidence", "verdict", "started", "eta", "done-by")
# Values in the table cells a `label-<value>` line may rename too (display only, never judged).
LANE_VALUES = ("waiting", "running", "stale", "returned", "pending", "ok", "ok-until", "no-blocker", "not-done",
               "unjudged", "rows", "ledger")
LANE_TEXT_CHARS = 120
LANE_FOOTER_WORDS = 10  # the stop matches a footer loosely; more words would let one line take seconds to judge
# `## paths`: relative to the project toplevel. Only the structure keys have engine defaults; a project adds
# its own keys (a ledger, a backlog) in its layer, and the engine never names them.
PATH_DEFAULTS = {"improve_root": ".improve", "artifacts_root": "scratch", "records_root": ".claude/reports"}
RESERVED_ROOTS = (".git", ".claude")  # improve_root and artifacts_root may not be these folders or inside them
# records_root may sit inside .claude (its default does) but not in a folder Claude Code reads or manages there.
CLAUDE_TOOL_FOLDERS = ("agents", "commands", "skills", "rules", "hooks", "output-styles", "agent-memory",
                       "agent-memory-local", "worktrees", "workflows", "routines", "plugins", "checkpoints",
                       "mailbox")
PATH_KEY = re.compile(r"[a-z][a-z0-9_]{0,39}")
KEYWORD_CHARS = (2, 40)  # `## lean-full-keywords` (user layer only): one keyword per `- ` line
EXIT_FAIL, EXIT_USAGE, EXIT_CONFIG = 1, 2, 3

SAMPLE = """# devenv project rules

Project layer of the devenv rules. Each override is a `## <id>` section; a section whose title is not
an override point is reported and not applied. This file is local: keep it out of git with the line
`.claude/devenv.local.md` in `.gitignore`.

Override points (copy a heading out of the block to use it):

```
## runner-completion
## state-files
## forbidden-writes
## values
## plan-lane
## approval-points
## critic-lanes
## external-critic
## judge-conditions
## review-rounds
## grading
## ledger
## dispatch-check
## priority-queue
## lane-ledger
## limits
## naming
## adapters
## worker-rules
## priority
## premise
## second-judgment
lane: judge-xhigh
## grade-gates
gate: scripts/check_*.py
## lanes
# implement@4: <type name>
# review: <type name>
## paths
improve_root: .improve
artifacts_root: scratch
records_root: .claude/reports
## lean-limits
read_bytes: 32768
read_lines: 400
bash_bytes: 16384
bash_lines: 200
bash_head_lines: 40
return_lines: 30
return_chars: 2500
```

Read from ~/.claude/devenv.local.md only, never from this file: `context-guard`, `lean-full-keywords`,
`doctor-settings`, `project-off` (the repositories where the Agent gate or the lane check is off), and the
lane check's `off`.
"""


# --- finding the files ---------------------------------------------------------------------------------
def pick(new: list[Path], legacy: list[Path], label_new: str, label_legacy: str) -> tuple[Path | None, list[str]]:
    """The first existing new-name file, else the first existing old-name file; warn when both exist."""
    found_new = next((p for p in new if p.is_file()), None)
    found_legacy = next((p for p in legacy if p.is_file()), None)
    if found_new is None:
        return found_legacy, []
    warns = [f"WARNING: both {label_new} and {label_legacy} exist; using {NEW_NAME}"] if found_legacy else []
    return found_new, warns


def user_file(home: Path | None = None) -> tuple[Path | None, list[str]]:
    base = (Path(home) if home is not None else Path.home()) / ".claude"
    return pick([base / NEW_NAME], [base / LEGACY_NAME], f"~/.claude/{NEW_NAME}", f"~/.claude/{LEGACY_NAME}")


def project_file(top: Path, main_tree: Path | None = None) -> tuple[Path | None, list[str]]:
    """`top` is the toplevel; `main_tree` is the main worktree when `top` is a linked worktree."""
    tops = [Path(top)]
    if main_tree is not None and Path(main_tree) != Path(top):
        tops.append(Path(main_tree))
    return pick([t / ".claude" / NEW_NAME for t in tops], [t / ".claude" / LEGACY_NAME for t in tops],
                f".claude/{NEW_NAME}", f".claude/{LEGACY_NAME}")


# --- reading sections ----------------------------------------------------------------------------------
def known_ids(path: Path) -> tuple:
    return HANDOFF_IDS if Path(path).name == LEGACY_NAME else KNOWN_SECTIONS


def section_id(title: str, ids: tuple) -> str | None:
    """The id a `## ` title names (`id` or `id: free text`), or None."""
    m = re.match(r"^(" + "|".join(re.escape(i) for i in ids) + r")\s*(?::|$)", title)
    return m.group(1) if m else None


FENCE_OPEN = re.compile(r"(`{3,})[^`]*|(~{3,}).*")


def fence_flags(lines) -> list[bool]:
    """flags[i] is True for a fence line or a line inside a fenced code block. A fence opens with three or more
    backticks or tildes after any indent (a backtick fence's info text holds no backtick) and closes only with a
    line of the same character, at least as long, with nothing after it; a fence never closed runs to the end.
    The one scanner for the rules files (sections, their key lines) and for the tables of a report (lane_ledger)."""
    flags, opener = [], None
    for ln in lines:
        text = ln.strip()
        if opener is None:
            m = FENCE_OPEN.fullmatch(text)
            opener = (m.group(1) or m.group(2)) if m else None
            flags.append(opener is not None)
        else:
            flags.append(True)
            if text and set(text) == {opener[0]} and len(text) >= len(opener):
                opener = None
    return flags


def unfenced(lines):
    """(line, inside a fence) for each line (fence_flags)."""
    return zip(lines, fence_flags(lines))


def sections(path: Path) -> list[tuple[str, list[str]]]:
    """[(title, body lines)] for every `## ` section outside fences (fence_flags). Raises OSError (a FIFO or another
    file that is not a regular file included, devenv_state.regular_text) or UnicodeDecodeError."""
    text = devenv_state().regular_text(path)
    out = []
    for ln, fenced in unfenced(text.splitlines()):
        if fenced:
            if out:
                out[-1][1].append(ln)
        elif ln.startswith("## "):
            out.append((ln[3:].strip(), []))
        elif out:
            out[-1][1].append(ln)
    return out


def section_warnings(path: Path) -> list[str]:
    """One warning per `## ` section that is not an override point of this file (not capped). For a project layer file
    only: the user layer has no section limit, and its engine-read sections (`project-off`, `context-guard`, ...)
    would be reported here as outside the override points."""
    try:
        found = sections(path)
    except (OSError, UnicodeDecodeError):
        return [f"WARNING: rules file unreadable: {path}"]
    ids = known_ids(path)
    return [f"{OUTSIDE_WARNING} {title}" for title, _ in found if section_id(title, ids) is None]


def limits(paths) -> tuple[dict, list[str]]:
    """Lean limits from the given layer files in order (None and missing files are skipped). Only a file
    named devenv.local.md can set them."""
    values, warns = dict(DEFAULT_LIMITS), []
    for path in paths:
        if path is None or not Path(path).is_file() or Path(path).name != NEW_NAME:
            continue
        try:
            found = sections(path)
        except (OSError, UnicodeDecodeError):
            warns.append(f"WARNING: rules file unreadable: {path}")
            continue
        for title, body in found:
            if section_id(title, ("lean-limits",)) is None:
                continue
            for ln, fenced in unfenced(body):
                m = None if fenced else LIMIT_LINE.match(ln.strip())
                if not m:
                    continue
                key, raw = m.group(1), m.group(2)
                if key not in DEFAULT_LIMITS:
                    warns.append(f"WARNING: lean-limits unknown key in {path}: {key}")
                elif re.fullmatch(r"[0-9]{1,9}", raw) and int(raw) > 0:
                    cap = LIMIT_CAP_FACTOR * DEFAULT_LIMITS[key]
                    if int(raw) > cap:
                        warns.append(f"WARNING: lean-limits {key} in {path}: {int(raw)} is over the cap {cap} "
                                     f"({LIMIT_CAP_FACTOR} x the default); using {cap}")
                    values[key] = min(int(raw), cap)
                else:
                    warns.append(f"WARNING: lean-limits {key} in {path}: not a positive integer ({raw!r}); "
                                 f"keeping {values[key]}")
    return values, warns


def section_lines(path, section):
    """(key, raw value, line) for each `key: value` line (a list marker allowed) outside fences in the
    `## <section>` sections of a devenv.local.md file. Raises OSError or UnicodeDecodeError."""
    out = []
    for title, body in sections(path):
        if section_id(title, (section,)) is None:
            continue
        for ln, fenced in unfenced(body):
            m = None if fenced else KEY_LINE.match(ln.strip())
            if m:
                out.append((m.group(1), m.group(2), ln))
    return out


def relative_path(raw: str) -> str | None:
    """`raw` as a normalized relative POSIX path inside the project, or None (empty, absolute, ~, ..)."""
    if not raw or raw.startswith(("/", "~", "\\")) or "\0" in raw:
        return None
    parts = [p for p in PurePosixPath(raw).parts if p != "."]
    if not parts or ".." in parts:
        return None
    return "/".join(parts)


def stray_lines(path, section):
    """Non-blank lines outside fences in the `## <section>` sections that are not `key: value` lines."""
    out = []
    for title, body in sections(path):
        if section_id(title, (section,)) is None:
            continue
        for ln, fenced in unfenced(body):
            if not fenced and ln.strip() and not KEY_LINE.match(ln.strip()):
                out.append(ln.strip())
    return out


def paths(layer_files, issues=None) -> tuple[dict, list[str]]:
    """{key: (relative path or None, "engine" | "user" | "project")} from `## paths` in the given files
    (user layer first, then project layer; None, missing files and the older file name are skipped).
    `issues`, when a list, receives (layer, file, key or None, reason) for every problem, the ones the default
    mode only warns about and lines that are not `key: value` lines (`paths --strict` stops on them)."""
    values = {key: (value, "engine") for key, value in PATH_DEFAULTS.items()}
    warns = []
    issues = [] if issues is None else issues
    for path, layer in zip(layer_files, ("user", "project")):
        if path is None or not Path(path).is_file() or Path(path).name != NEW_NAME:
            continue
        try:
            found = section_lines(path, "paths")
            stray = stray_lines(path, "paths")
        except (OSError, UnicodeDecodeError):
            warns.append(f"WARNING: rules file unreadable: {path}")
            issues.append((layer, path, None, "rules file unreadable"))
            continue
        issues += [(layer, path, None, f"not a key: value line ({ln[:40]!r})") for ln in stray]
        seen = set()
        for key, raw, _ in found:
            if not PATH_KEY.fullmatch(key):
                warns.append(f"WARNING: paths {key} in {path}: not a key name ([a-z][a-z0-9_]*, at most 40 "
                             f"characters)")
                issues.append((layer, path, key, "not a key name ([a-z][a-z0-9_]*, at most 40 characters)"))
                continue
            if key in seen:
                warns.append(f"WARNING: paths {key} given twice in {path}; the last one is used")
                issues.append((layer, path, key, "given twice"))
            seen.add(key)
            value = relative_path(raw)
            if value is None:
                issues.append((layer, path, key, f"not a relative path inside the project ({raw!r})"))
                kept = values[key][0] if key in values else None
                warns.append(f"WARNING: paths {key} in {path}: not a relative path inside the project (no "
                             f"leading / or ~, no ..) ({raw!r}); keeping {kept or 'not set'}")
            else:
                values[key] = (value, layer)
    return values, warns


PRIORITY_LINE = re.compile(r"(\d+)\.\s+([a-z][a-z0-9-]{0,39}):\s*(.*)")
PRIORITY_MAX, PRIORITY_CHARS = 9, 2000


def priority(user, project) -> tuple:
    """(layer or None, [(id, description)] highest first, warnings) of `## priority`: the project layer's section
    wins whole when it exists, else the user layer's. A line `N. <id>: <description>` (id [a-z][a-z0-9-]*, at
    most 40 characters) is a class; a bad, repeated or empty one is dropped with a warning, at most PRIORITY_MAX
    are kept, and a section over PRIORITY_CHARS is not used. Fenced lines are left out."""
    for layer, path in (("project", project), ("user", user)):
        if path is None or not Path(path).is_file() or Path(path).name != NEW_NAME:
            continue
        try:
            found = [body for title, body in sections(path) if section_id(title, ("priority",)) is not None]
        except (OSError, UnicodeDecodeError):
            return layer, [], [f"WARNING: rules file unreadable: {path}"]
        if not found:
            continue
        lines = []
        for ln, fenced in unfenced([ln for body in found for ln in body]):
            if not fenced and ln.strip():
                lines.append(ln.strip())
        if len("\n".join(lines)) > PRIORITY_CHARS:
            return layer, [], [f"WARNING: priority in {path}: over {PRIORITY_CHARS} characters; not used"]
        classes, warns = [], []
        for ln in lines:
            m = PRIORITY_LINE.fullmatch(ln)
            if not m or not m.group(3).strip():
                warns.append(f"WARNING: priority in {path}: not `N. <id>: <description>` ({ln[:40]!r}); dropped")
            elif any(m.group(2) == cid for cid, _ in classes):
                warns.append(f"WARNING: priority in {path}: {m.group(2)} given twice; dropped")
            elif len(classes) >= PRIORITY_MAX:
                warns.append(f"WARNING: priority in {path}: at most {PRIORITY_MAX} classes; {m.group(2)} dropped")
            else:
                classes.append((m.group(2), m.group(3).strip()))
        return layer, classes, warns
    return None, [], []


def second_judgment(user, project) -> tuple:
    """(lane or None, layer, warnings, problem or None) of `## second-judgment`: the project layer's one `lane:` line
    names the agent type of the second judgment of a unit, the engine default when no project file sets it. The user
    layer's section is not read and warns. Every other case (a value outside SECOND_JUDGMENT_LANES, the closed
    outside-tool value included, a heading that only looks like the section, the older file name, a line that is
    not `key: value`, another key, no or a second `lane:` line, an unreadable file) is a problem with lane None:
    the caller stops and never falls back to the default."""
    warns = []
    if user is not None and Path(user).is_file():
        try:
            if any(section_id(title, ("second-judgment",)) is not None for title, _ in sections(user)):
                warns.append(f"WARNING: `## second-judgment` in {user} is not read; only the project layer sets the "
                             f"second-judgment lane")
        except (OSError, UnicodeDecodeError):
            warns.append(f"WARNING: rules file unreadable: {user}")
    if project is None or not Path(project).is_file():
        return SECOND_JUDGMENT_DEFAULT, "engine", warns, None

    def problem(reason):
        return None, "project", warns, reason

    try:
        found = sections(project)
        text = devenv_state().regular_text(project)
        stray = stray_lines(project, "second-judgment")
        lines = section_lines(project, "second-judgment")
    except (OSError, UnicodeDecodeError):
        return problem(f"rules file unreadable: {project}")
    all_lines = text.splitlines()
    flags = fence_flags(all_lines)
    tail = len(all_lines)  # first line of the run of fenced lines that reaches the end of a fence never closed
    if fence_flags(all_lines + ["x"])[-1]:
        while tail > 0 and flags[tail - 1]:
            tail -= 1
    for i, ln in enumerate(all_lines):
        if flags[i] and i < tail:
            continue
        norm = ln.lstrip(" \t" + chr(0xFEFF))  # an indented or BOM-led heading is not a section to sections()
        head = norm.lstrip("#").strip().lower()
        if not norm.startswith("#") or not head.startswith("second") or "judg" not in head:
            continue
        if flags[i]:
            return problem(f"{ln.strip()[:40]!r} in {project} sits in a code fence that is never closed; close the "
                           f"fence or remove the heading")
        if not (ln.startswith("## ") and section_id(ln[3:].strip(), ("second-judgment",)) is not None):
            return problem(f"{ln.strip()[:40]!r} in {project} looks like a `## second-judgment` heading but is not "
                           f"one; write the heading exactly `## second-judgment`")
    if not any(section_id(title, ("second-judgment",)) is not None for title, _ in found):
        return SECOND_JUDGMENT_DEFAULT, "engine", warns, None
    if Path(project).name != NEW_NAME:
        return problem(f"`## second-judgment` is not read from the older file name; rename {project} to {NEW_NAME}")
    if stray:
        return problem(f"`## second-judgment` in {project} holds a line that is not `key: value`: {stray[0][:40]!r}")
    for key, _, _ in lines:
        if key != "lane":
            return problem(f"`## second-judgment` in {project} holds an unknown key {key!r}; only `lane:` is read")
    if len(lines) != 1:
        return problem(f"`## second-judgment` in {project} holds {len(lines)} `lane:` lines; write exactly one")
    value = lines[0][1]
    if value == SECOND_JUDGMENT_CLOSED:
        return problem(f"lane {value!r} in {project} is the outside review tool, which is not open as a "
                       f"second-judgment lane yet; set one of {', '.join(SECOND_JUDGMENT_LANES)} or remove the section")
    if value not in SECOND_JUDGMENT_LANES:
        return problem(f"lane {value!r} in {project} is not one of {', '.join(SECOND_JUDGMENT_LANES)}")
    return value, "project", warns, None


def grade_gates(user, project) -> tuple:
    """(globs, notes, problems) of `## grade-gates`: the project layer's `gate: <glob>` lines (one per line, the glob
    relative to the repository root with `/` separators; a leading `./` is dropped, a value ending in `/` reads as
    `<value>**`) in file order. The user layer's section is not read and gives one note. Any other non-blank line of
    the section (a list marker included), an empty value, an absolute value, a value with a `..` part and a value
    with a space is a problem naming its line number; so are an
    unreadable project file and the section in the older file name. No file or no section is no gate."""
    notes, problems = [], []
    if user is not None and Path(user).is_file():
        try:
            if any(section_id(title, ("grade-gates",)) is not None for title, _ in sections(user)):
                notes.append(f"`## grade-gates` in {user} is not read; only the project layer declares gate paths")
        except (OSError, UnicodeDecodeError):
            notes.append(f"rules file unreadable: {user}")
    if project is None or not Path(project).is_file():
        return [], notes, problems
    try:
        lines = devenv_state().regular_text(project).splitlines()
    except (OSError, UnicodeDecodeError):
        return [], notes, [f"rules file unreadable: {project}"]
    globs, inside = [], False
    for n, (ln, fenced) in enumerate(unfenced(lines), 1):
        if not fenced and ln.startswith("## "):
            inside = section_id(ln[3:].strip(), ("grade-gates",)) is not None
            if inside and Path(project).name != NEW_NAME:
                return [], notes, [f"`## grade-gates` is not read from the older file name; rename {project} to "
                                   f"{NEW_NAME}"]
            continue
        if not inside or not ln.strip():
            continue
        m = GATE_LINE.fullmatch(ln.strip())
        raw = m.group(1).strip() if m else None
        where = f"`## grade-gates` in {project} line {n}"
        glob = "/".join(p for p in (raw or "").split("/") if p not in ("", "."))
        if m is None:
            problems.append(f"{where}: not a `gate: <glob>` line")
        elif re.match(r"^(?:[/\\~]|[A-Za-z]:)", raw):
            problems.append(f"{where}: the glob is an absolute path; write it relative to the repository root")
        elif ".." in re.split(r"[/\\]", raw):
            problems.append(f"{where}: the glob has a .. part")
        elif not glob:
            problems.append(f"{where}: the glob is empty")
        elif re.search(r"\s", raw):
            problems.append(f"{where}: the glob holds a space; write one glob without spaces or comments")
        else:  # a glob that ends in `/` names everything under that folder
            globs.append(glob + "/**" if raw.endswith("/") else glob)
    return ([] if problems else globs), notes, problems


def lane_pins(found: dict) -> dict:
    """{"model", "effort"}: the value a definition pins, or None (absent, empty, or `inherit` for the model). The rule
    of the Agent gate (hook_agent.pinned_values), kept here so this module does not load the gate."""
    out = {}
    for key in ("model", "effort"):
        value = found.get(key)
        value = value.strip() if isinstance(value, str) else ""
        out[key] = value if value and not (key == "model" and value.lower() == "inherit") else None
    return out


def lane_line_problem(text: str) -> str:
    """Why LANE_LINE refuses the stripped line `text`."""
    m = re.match(r"([^\s:@]+)(?:@(\S*?))?\s*:", text)
    if m and m.group(1) == "second-judgment":
        return "the second-judgment lane is not set here; `## second-judgment` sets it"
    if m and m.group(1) not in LANE_ROLES:
        return f"unknown role key {m.group(1)[:40]!r}; a key is {', '.join(LANE_ROLES)}, each with an optional @<grade>"
    if m and m.group(2) is not None and m.group(2) not in ("1", "2", "3", "4"):
        return f"grade {m.group(2)[:10]!r} is not one of 1 to 4"
    return f"not a `<role>[@<grade>]: <type>` line with one type name ({text[:40]!r})"


def lane_entries(numbered, where: str) -> tuple:
    """({key: (type, line number)}, problem or None) of `(line number, line)` pairs: blank lines and `#` lines are
    skipped, every other line is one LANE_LINE, each key once."""
    found = {}
    for n, ln in numbered:
        text = ln.strip()
        if not text or text.startswith("#"):
            continue
        m = LANE_LINE.fullmatch(text)
        if m is None:
            return None, f"{where} line {n}: {lane_line_problem(text)}"
        key = m.group(1) + (f"@{m.group(2)}" if m.group(2) else "")
        if key in found:
            return None, f"{where} line {n}: {key} is given twice (first on line {found[key][1]})"
        found[key] = (m.group(3), n)
    return found, None


LANES_LOOKALIKE = re.compile(r"lanes\s*:?", re.I)  # the text after the `#` marks: the word `lanes` alone, one `:`


def lanes_section(project) -> tuple:
    """({key: (type, line number)}, problem or None) of `## lanes` in the project layer file (None or missing: {}).
    A line that looks like the heading but is not `## lanes` (spaces and a byte order mark before the marks make it
    one) is a problem: with two or more `#`, a title (white space of any kind stripped) that starts with `lane` and is
    not another override point's; with one `#`, a text that is LANES_LOOKALIKE (any other one-`#` line is a comment).
    So are a heading of the section or such a line in a code fence that is never closed, a fence the section opens and
    never closes, the section in the older file name and an unreadable file."""
    if project is None or not Path(project).is_file():
        return {}, None
    where = f"`## lanes` in {project}"
    try:
        lines = devenv_state().regular_text(project).splitlines()
    except (OSError, UnicodeDecodeError):
        return None, f"rules file unreadable: {project}"
    flags = fence_flags(lines)
    tail = len(lines)  # the line that opens the fence never closed: it and every line after it are in that fence
    if fence_flags(lines + ["x"])[-1]:
        # the last line that opens a fence: fenced itself, outside any fence just before it (an earlier fence closed)
        tail = max(i for i in range(len(lines)) if flags[i] and not fence_flags(lines[:i] + ["x"])[-1])
    others = tuple(i for i in KNOWN_SECTIONS + USER_ONLY_IDS if i != "lanes")
    for i, ln in enumerate(lines):
        if flags[i] and i < tail:
            continue
        norm = ln.lstrip(" \t" + chr(0xFEFF))  # an indented or BOM-led heading is not a section to sections()
        real = ln.startswith("## ") and section_id(ln[3:].strip(), ("lanes",)) is not None
        head = norm.lstrip("#").strip()
        if norm.startswith("##"):  # the shape of a heading: any `lane…` title but another override point's
            alike = head.lower().startswith("lane") and section_id(head.lower(), others) is None
        else:  # one `#`: a comment, unless its text is the word `lanes` alone
            alike = norm.startswith("#") and LANES_LOOKALIKE.fullmatch(head) is not None
        if not alike and not (real and flags[i]):
            continue
        if flags[i]:
            return None, (f"{where} line {i + 1}: {ln.strip()[:40]!r} sits in a code fence that is never closed; close "
                          f"the fence or remove the `## lanes` heading")
        if not real:
            return None, (f"{where} line {i + 1}: {ln.strip()[:40]!r} looks like a `## lanes` heading but is not one; "
                          f"write the heading exactly `## lanes`")
    numbered, inside = [], False
    for n, (ln, fenced) in enumerate(zip(lines, flags), 1):
        if not fenced and ln.startswith("## "):
            inside = section_id(ln[3:].strip(), ("lanes",)) is not None
            if inside and Path(project).name != NEW_NAME:
                return None, (f"`## lanes` on line {n} of {project} is not read from the older file name; rename it to "
                              f"{NEW_NAME}")
            continue
        if inside and n - 1 == tail:  # the fence that opens here runs to the end: every line after it would be lost
            return None, (f"{where} line {n}: a code fence opens here and is never closed, so the lines after it are "
                          f"not read; close the fence")
        if inside and not fenced:
            numbered.append((n, ln))
    return lane_entries(numbered, where)


def agent_def():
    spec = importlib.util.spec_from_file_location("rules_layer_agent_def", Path(__file__).with_name("agent_def.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def lanes(folder: Path, home: Path | None = None, grade: str | None = None) -> tuple:
    """([(key, type, model, effort, "default" | "project")] one per role of LANE_ROLES, warnings, problem or None) for
    the project holding `folder`. The default table is the placed one (~/.claude/LANE_TABLE) when it is there, else
    LANE_SOURCE; the project layer's `## lanes` replaces the keys it writes; the key `<role>@<grade>` beats `<role>`.
    Every value used (each key the project writes and each table key it does not) must name a type whose definition
    pins both model and effort (lane_pins) in values a role line takes. Any problem leaves no rows: the caller stops
    and never falls back to the default."""
    folder = Path(folder).resolve()
    claude = (Path(home) if home is not None else Path.home()) / ".claude"
    top, main_tree = git_layers(folder)
    project, pw = project_file(top, main_tree) if top else project_file(folder)
    user, uw = user_file(home)
    warns = uw + pw
    if user is not None and Path(user).is_file():
        try:
            if any(section_id(title, ("lanes",)) is not None for title, _ in sections(user)):
                warns.append(f"WARNING: `## lanes` in {user} is not read; only the project layer sets lanes")
        except (OSError, UnicodeDecodeError):
            warns.append(f"WARNING: rules file unreadable: {user}")
    tops = ([top] + ([main_tree] if main_tree is not None and main_tree != top else [])) if top else [folder]
    # `pick` skips a place that is not a regular file (a folder, a FIFO, a broken link); here that is a problem, up to
    # the first regular file, which wins over the places after it
    for candidate in (t / ".claude" / NEW_NAME for t in tops):
        if candidate.is_file():
            break
        if candidate.is_symlink() or candidate.exists():
            return [], warns, f"rules file unreadable: {candidate}"
    placed = claude / LANE_TABLE
    try:  # only a table that is not there falls back to the bundle's; a place that cannot be checked stops
        os.lstat(placed)
        table = placed
    except FileNotFoundError:
        table = LANE_SOURCE
    except OSError as exc:
        return [], warns, f"default table unreadable: {placed} ({type(exc).__name__})"
    try:
        text = devenv_state().regular_text(table)
    except (OSError, UnicodeDecodeError):
        return [], warns, f"default table unreadable: {table}"
    defaults, problem = lane_entries(enumerate(text.splitlines(), 1), f"default table {table}")
    if problem:
        return [], warns, problem
    missing = [role for role in LANE_ROLES if role not in defaults]
    if missing:
        return [], warns, (f"default table {table} has no `{missing[0]}:` line; a placed table older than the engine "
                           f"is replaced by /devenv:setup")
    written, problem = lanes_section(project)
    if problem:
        return [], warns, problem
    merged = {key: (kind, f"default table {table} line {n}", "default") for key, (kind, n) in defaults.items()}
    merged.update({key: (kind, f"`## lanes` in {project} line {n}", "project") for key, (kind, n) in written.items()})
    ad = agent_def()
    local = ad.local_definitions(top or folder, claude)
    values = {}
    for key, (kind, where, layer) in merged.items():
        if not ad.TYPE_RE.fullmatch(kind):
            return [], warns, f"{where}: {kind[:40]!r} is not a subagent type name"
        found, code = ad.resolve(kind, local, claude, {})
        if code != ad.FOUND:
            return [], warns, f"{where}: type {kind} has no definition that can be read ({found.get('reason')})"
        pins = lane_pins(found)
        # stricter than the gate's rule on one point: an `inherit` effort pins nothing here either
        if pins["model"] is None or pins["effort"] is None or pins["effort"].lower() == "inherit":
            return [], warns, (f"{where}: type {kind} does not pin both model and effort in its definition "
                               f"({found.get('path')}; `inherit` pins nothing)")
        if not all(LANE_PART.fullmatch(v) for v in pins.values()):
            return [], warns, (f"{where}: type {kind} pins {pins['model']!r} and {pins['effort']!r}, which the role "
                               f"line `<id> · <model> · <effort>` does not take (no space or ·)")
        values[key] = (kind, pins["model"], pins["effort"], layer)
    rows = []
    for role in LANE_ROLES:
        key = f"{role}@{grade}" if grade is not None and f"{role}@{grade}" in values else role
        rows.append((key, *values[key]))
    return rows, warns, None


def lane_row(row) -> str:
    """One `lanes-for` output line."""
    return f"{row[0]}: {row[1]} · {row[2]} · {row[3]} · {row[4]}"


def lanes_command(args: list[str]) -> int:
    usage = "usage: rules_layer.py lanes-for <dir> [--grade <1-4>] [--home <dir>]\n"
    opts, positional, i = {"--grade": None, "--home": None}, [], 0
    while i < len(args):
        if args[i] in opts:
            if i + 1 >= len(args) or opts[args[i]] is not None:
                sys.stderr.write(usage)
                return EXIT_USAGE
            opts[args[i]] = args[i + 1]
            i += 2
        elif args[i].startswith("--"):
            sys.stderr.write(usage)
            return EXIT_USAGE
        else:
            positional.append(args[i])
            i += 1
    if len(positional) != 1 or (opts["--grade"] is not None and opts["--grade"] not in ("1", "2", "3", "4")):
        sys.stderr.write(usage)
        return EXIT_USAGE
    expanded = []
    for raw in (positional[0], opts["--home"]):
        try:
            expanded.append(Path(raw).expanduser() if raw is not None else None)
        except RuntimeError:  # `~name` of no user
            sys.stderr.write(f"rules_layer: {raw} cannot be expanded (no such user)\n")
            return EXIT_USAGE
    folder, home = expanded
    if not folder.is_dir():
        sys.stderr.write(f"rules_layer: not a folder: {folder}\n")
        return EXIT_USAGE
    rows, warns, problem = lanes(folder, home, opts["--grade"])
    for w in warns:
        sys.stderr.write(w + "\n")
    if problem is not None:
        sys.stderr.write(f"lanes-for: {problem}\n")
        return EXIT_CONFIG
    sys.stdout.write("".join(lane_row(r) + "\n" for r in rows))
    return 0


def resolve_priority(folder: Path, home: Path | None = None) -> tuple:
    """(layer or None, classes, warnings) for the project holding `folder`."""
    folder = Path(folder).resolve()
    top, main_tree = git_layers(folder)
    project, pw = project_file(top, main_tree) if top else project_file(folder)
    user, uw = user_file(home)
    layer, classes, warns = priority(user, project)
    return layer, classes, uw + pw + warns


def priority_command(args: list[str]) -> int:
    usage = "usage: rules_layer.py priority <dir> [--home <dir>]\n"
    home = None
    if len(args) == 3 and args[1] == "--home":
        home = Path(args[2]).expanduser()
    elif len(args) != 1:
        sys.stderr.write(usage)
        return EXIT_USAGE
    folder = Path(args[0]).expanduser()
    if not folder.is_dir():
        sys.stderr.write(f"rules_layer: not a folder: {folder}\n")
        return EXIT_USAGE
    layer, classes, warns = resolve_priority(folder, home)
    for w in warns:
        sys.stderr.write(w + "\n")
    if not classes:
        sys.stdout.write("none\n")
        return 0
    sys.stdout.write(f"layer: {layer}\n" + "".join(f"{i}. {cid}: {text}\n" for i, (cid, text) in enumerate(classes, 1)))
    return 0


def second_judgment_command(args: list[str]) -> int:
    usage = "usage: rules_layer.py second-judgment <dir> [--home <dir>]\n"
    home = None
    if len(args) == 3 and args[1] == "--home":
        home = Path(args[2]).expanduser()
    elif len(args) != 1:
        sys.stderr.write(usage)
        return EXIT_USAGE
    folder = Path(args[0]).expanduser()
    if not folder.is_dir():
        sys.stderr.write(f"rules_layer: not a folder: {folder}\n")
        return EXIT_USAGE
    folder = folder.resolve()
    top, main_tree = git_layers(folder)
    project, pw = project_file(top, main_tree) if top else project_file(folder)
    user, uw = user_file(home)
    for w in uw + pw:
        sys.stderr.write(w + "\n")
    tops = [top] + ([main_tree] if main_tree is not None and main_tree != top else []) if top else [folder]
    # `pick` skips a place that is not a regular file (a folder, a FIFO, a broken link); here that is a problem
    blocked = next((p for p in (t / ".claude" / NEW_NAME for t in tops) if (p.is_symlink() or p.exists())
                    and not p.is_file()), None)
    if blocked is not None:
        lane, layer, warns, problem = None, "project", [], f"rules file unreadable: {blocked}"
    else:
        lane, layer, warns, problem = second_judgment(user, project)
        if problem is None:
            # `pick` leaves an older-name file aside when the new name exists; a section there is still a problem
            for t in tops:
                legacy = t / ".claude" / LEGACY_NAME
                if legacy.is_file() and legacy != project:
                    problem = second_judgment(None, legacy)[3]
                    if problem is not None:
                        lane = None
                        break
    for w in warns:
        sys.stderr.write(w + "\n")
    if problem is not None:
        sys.stderr.write(f"second-judgment: {problem}\n")
        return EXIT_CONFIG
    sys.stdout.write(f"lane: {lane} ({layer})\n")
    return 0


PROJECT_OFF = re.compile(r"(?:[-*]\s+)?project\s*:\s*off", re.I)


def worker_rule_layers(user, project) -> tuple[dict, list[str]]:
    """({"user": text, "project": text}, warnings) of the `## worker-rules` sections of the user layer file and the
    project layer file (None, missing files and the older file name give ""). Each section's body is kept as
    written, without its leading and trailing blank lines. A `project: off` line in the user layer's section is
    a switch, not a rule: it is left out of the text and drops the project layer's section. The project layer
    cannot switch anything."""
    found, warns = {"user": "", "project": ""}, []
    project_off = False
    for layer, path in (("user", user), ("project", project)):
        if layer == "project" and project_off:
            continue
        if path is None or not Path(path).is_file() or Path(path).name != NEW_NAME:
            continue
        try:
            secs = sections(path)
        except (OSError, UnicodeDecodeError):
            warns.append(f"WARNING: rules file unreadable: {path}")
            continue
        parts = []
        for title, body in secs:
            if section_id(title, ("worker-rules",)) is None:
                continue
            if layer == "user":
                kept = [ln for ln in body if not PROJECT_OFF.fullmatch(ln.strip())]
                project_off = project_off or len(kept) != len(body)
                body = kept
            text = "\n".join(body).strip("\n")
            if text.strip():
                parts.append(text)
        found[layer] = "\n".join(parts)
    return found, warns


def context_guard(path) -> tuple[dict, list[str]]:
    """Context stop hook values from the user layer file `path` (None, a missing file or the older file name:
    defaults). User layer only: a project file is in the repository the model edits every day, so a value
    there could switch the stop off. Each bad value keeps its default and warns; `warn` not below `block`
    puts both back to their defaults."""
    values, warns = dict(CONTEXT_GUARD_DEFAULTS), []
    if path is None or not Path(path).is_file() or Path(path).name != NEW_NAME:
        return values, warns
    try:
        found = section_lines(path, "context-guard")
    except (OSError, UnicodeDecodeError):
        return values, [f"WARNING: rules file unreadable: {path}"]
    seen = set()
    for key, raw, _ in found:
        if key in seen:
            warns.append(f"WARNING: context-guard {key} given twice in {path}; the last one is used")
        seen.add(key)
        if key not in CONTEXT_GUARD_DEFAULTS:
            warns.append(f"WARNING: context-guard unknown key in {path}: {key}")
        elif key == "off":
            if raw.lower() in ("true", "false"):
                values["off"] = raw.lower() == "true"
            else:
                values["off"] = CONTEXT_GUARD_DEFAULTS["off"]  # the default the warning names, not an earlier line's
                warns.append(f"WARNING: context-guard off in {path}: not true or false ({raw!r}); using false")
        else:
            low, high = CONTEXT_GUARD_RANGES[key]
            if re.fullmatch(r"[0-9]{1,9}", raw) and low <= int(raw) <= high:
                values[key] = int(raw)
            else:
                values[key] = CONTEXT_GUARD_DEFAULTS[key]  # the default the warning names, not an earlier line's
                shown = "automatic" if CONTEXT_GUARD_DEFAULTS[key] is None else CONTEXT_GUARD_DEFAULTS[key]
                warns.append(f"WARNING: context-guard {key} in {path}: not an integer from {low} to {high} "
                             f"({raw!r}); using {shown}")
    if values["warn"] >= values["block"]:
        warns.append(f"WARNING: context-guard in {path}: warn must be below block ({values['warn']} >= "
                     f"{values['block']}); using warn {CONTEXT_GUARD_DEFAULTS['warn']} and block "
                     f"{CONTEXT_GUARD_DEFAULTS['block']}")
        values["warn"], values["block"] = CONTEXT_GUARD_DEFAULTS["warn"], CONTEXT_GUARD_DEFAULTS["block"]
    return values, warns


def lane_ledger(user, project) -> tuple[dict, list[str]]:
    """Lane ledger values from `## lane-ledger` in the user layer file, then the project layer file (None, a
    missing file or the older file name: skipped). Returns ({the numeric keys, "off", "shared-files" [globs],
    "footer" (output template), "footers" [templates to look for], "labels" {column: text}}, warnings)."""
    values = dict(LANE_LEDGER_DEFAULTS)
    values.update({"shared-files": [], "footer": LANE_FOOTER, "footers": [LANE_FOOTER], "labels": {},
                   "hand-footers": []})
    warns = []
    for path, layer in ((user, "user"), (project, "project")):
        if path is None or not Path(path).is_file() or Path(path).name != NEW_NAME:
            continue
        try:
            found = section_lines(path, "lane-ledger")
        except (OSError, UnicodeDecodeError):
            warns.append(f"WARNING: rules file unreadable: {path}")
            continue
        for key, raw, _ in found:
            head = f"WARNING: lane-ledger {key} in {path}:"
            if key == "shared-files":
                if raw and len(raw) <= LANE_TEXT_CHARS:
                    values["shared-files"].append(raw)
                else:
                    warns.append(f"{head} not a glob of 1 to {LANE_TEXT_CHARS} characters ({raw[:40]!r})")
            elif key == "hand-footer":  # a phrase that marks a hand-written end line: stricter, both layers add
                if 2 <= len(raw) <= 80 and "|" not in raw:
                    if raw not in values["hand-footers"]:
                        values["hand-footers"].append(raw)
                else:
                    warns.append(f"{head} not a phrase of 2 to 80 characters without | ({raw[:40]!r})")
            elif key == "footer":
                words = re.findall(r"\w+", raw.replace("{N}", " ").replace("{HH:MM}", " "))
                if raw.count("{N}") != 1 or raw.count("{HH:MM}") != 1 or "|" in raw or len(raw) > LANE_TEXT_CHARS \
                        or len(words) > LANE_FOOTER_WORDS:
                    warns.append(f"{head} not a template with {{N}} and {{HH:MM}} once each, at most "
                                 f"{LANE_FOOTER_WORDS} words, no |, at most {LANE_TEXT_CHARS} characters "
                                 f"({raw[:40]!r}); not used")
                    continue
                if layer == "user":
                    values["footer"] = raw
                if raw not in values["footers"]:
                    values["footers"].append(raw)
            elif key.startswith("label-") and key[6:] in LANE_COLUMNS + LANE_VALUES:
                if raw and "|" not in raw and len(raw) <= 30:
                    values["labels"][key[6:]] = raw
                else:
                    warns.append(f"{head} not a label of 1 to 30 characters without | ({raw[:40]!r})")
            elif key == "off":
                if layer == "project":
                    warns.append(f"{head} the project layer cannot turn the lane check off; not applied")
                elif raw.lower() in ("true", "false"):
                    values["off"] = raw.lower() == "true"
                else:
                    warns.append(f"{head} not true or false ({raw!r}); keeping {str(values['off']).lower()}")
            elif key in LANE_LEDGER_RANGES:
                low, high = LANE_LEDGER_RANGES[key]
                current = values[key]
                if not re.fullmatch(r"[0-9]{1,9}", raw) or not low <= int(raw) <= high:
                    warns.append(f"{head} not an integer from {low} to {high} ({raw!r}); keeping {current}")
                elif layer == "project" and LANE_LEDGER_TIGHTER[key] == "lower" and int(raw) > current:
                    warns.append(f"{head} the project layer can only lower it ({raw} > {current}); keeping {current}")
                elif layer == "project" and LANE_LEDGER_TIGHTER[key] == "higher" and int(raw) < current:
                    warns.append(f"{head} the project layer can only raise it ({raw} < {current}); keeping {current}")
                else:
                    values[key] = int(raw)
            else:
                warns.append(f"WARNING: lane-ledger unknown key in {path}: {key}")
    return values, warns


PROJECT_OFF_DEVICES = ("agent-gate", "lane-check", "lane-idle")
ABSOLUTE = re.compile(r"^(?:/|[A-Za-z]:[\\/])")


def devenv_state():
    spec = importlib.util.spec_from_file_location("rules_layer_devenv_state", Path(__file__).with_name("devenv_state.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def project_off(user) -> tuple[dict, list[str]]:
    """({repository key: {devices}}, warnings) from `## project-off` in the user layer file `user` (None, a missing
    file or the older file name: nothing). A project file is never read here."""
    off, warns = {}, []
    if user is None or not Path(user).is_file() or Path(user).name != NEW_NAME:
        return off, warns
    try:
        found = sections(user)
    except (OSError, UnicodeDecodeError):
        return off, [f"WARNING: rules file unreadable: {user}"]
    ds = devenv_state()
    for title, body in found:
        if section_id(title, ("project-off",)) is None:
            continue
        for ln, fenced in unfenced(body):
            text = ln.strip()
            if fenced or not text:
                continue
            text = re.sub(r"^[-*]\s+", "", text)
            head = f"WARNING: project-off line in {user}:"
            if ":" not in text:
                warns.append(f"{head} not `<absolute path>: <device>, ...` ({text[:60]!r}); dropped")
                continue
            path, _, listed = text.rpartition(":")
            path, devices = path.strip(), [d.strip() for d in listed.split(",") if d.strip()]
            if path.startswith("/") and "\x00" not in path and ".." not in PurePosixPath(path).parts:
                # a link (/tmp on macOS) names its real folder; a `..` path stays refused below
                path = str(Path(path).resolve())
            key = ds.usable_key(path) if ABSOLUTE.match(path) else None
            if key is None:
                warns.append(f"{head} {path[:60]!r} is not an absolute path (no ~, no ..); dropped")
            elif not devices:
                warns.append(f"{head} {path[:60]!r} names no device ({', '.join(PROJECT_OFF_DEVICES)}); dropped")
            elif any(d not in PROJECT_OFF_DEVICES for d in devices):
                bad = ", ".join(d for d in devices if d not in PROJECT_OFF_DEVICES)
                warns.append(f"{head} unknown device {bad} (devices: {', '.join(PROJECT_OFF_DEVICES)}); dropped")
            else:
                off.setdefault(key, set()).update(devices)
    return off, warns


def project_off_here(user, cwd) -> tuple[set, str | None, list[str]]:
    """(devices off, the repository key, warnings) for the repository holding `cwd` (its main worktree)."""
    off, warns = project_off(user)
    ds = devenv_state()
    key = ds.usable_key(ds.git_project(str(cwd))["project"]) if cwd is not None else None
    return (set(off.get(key, set())) if key else set()), key, warns


def lean_full_keywords(path) -> tuple[list[str], bool, list[str]]:
    """(added keywords, keep the engine defaults, warnings) from `## lean-full-keywords` in the user layer file
    `path` (None, a missing file or the older file name: nothing added, defaults kept). `- <keyword>` list
    lines add a keyword (KEYWORD_CHARS characters, quotes and backticks around it dropped); `defaults: off`
    drops the engine defaults so the list replaces them. Any other non-blank line warns."""
    added, keep, warns = [], True, []
    if path is None or not Path(path).is_file() or Path(path).name != NEW_NAME:
        return added, keep, warns
    try:
        found = sections(path)
    except (OSError, UnicodeDecodeError):
        return added, keep, [f"WARNING: rules file unreadable: {path}"]
    for title, body in found:
        if section_id(title, ("lean-full-keywords",)) is None:
            continue
        for ln, fenced in unfenced(body):
            text = ln.strip()
            if fenced or not text:
                continue
            m = re.fullmatch(r"defaults\s*:\s*(\S+)", text)
            if m and m.group(1).lower() in ("on", "off"):
                keep = m.group(1).lower() == "on"
            elif m:
                warns.append(f"WARNING: lean-full-keywords defaults in {path}: not on or off ({m.group(1)!r})")
            elif text[:2] in ("- ", "* "):
                word = text[2:].strip().strip("`\"'").strip()
                low, high = KEYWORD_CHARS
                if low <= len(word) <= high:
                    added.append(word)
                else:
                    warns.append(f"WARNING: lean-full-keywords in {path}: keyword not {low} to {high} "
                                 f"characters ({word!r})")
            else:
                warns.append(f"WARNING: lean-full-keywords line in {path} is not `- <keyword>` or "
                             f"`defaults: on|off`: {text[:40]!r}")
    return added, keep, warns


# --- premise: the rules file lines a text cites ----------------------------------------------------------
PREMISE_FILES = 20  # `rule-files` items taken per layer, all its lines together
PREMISE_ITEM_CHARS = 120
CITE_LINE_CHARS = 4000  # a longer cited line is not read: the seal and the question file would carry it whole
CITE_FILE_BYTES = 2 * 1024 * 1024  # a larger rules file is not read (a bound on what one order check reads)
# Characters str.splitlines ends a line at besides the line feed (the closing check reads a question file that way):
# a cited line holding one in its middle could not be shown on one line, so it is not read.
LINE_BREAK_CHARS = "\r\x0b\x0c\x1c\x1d\x1e\x85" + chr(0x2028) + chr(0x2029)
# The user layer's closed list: a rules file directly in ~/.claude/rules, and ~/.claude/CLAUDE.md.
USER_RULE_PATHS = re.compile(r"~/\.claude/(?:rules/[A-Za-z0-9_.-]+\.md|CLAUDE\.md)")
# `<path>.md:<line>`. The edges are judged on ASCII only, since \w holds Hangul: a particle right after the number
# or a Hangul word right before the path still leaves the citation readable. Ceiling: a path of at most 400
# characters after its first (a longer run is not read as one); raise it when a real path is longer.
RULE_CITE = re.compile(r"(?<![A-Za-z0-9_./-])([A-Za-z0-9_.~/-][\w./-]{0,400}\.md):([1-9][0-9]{0,5})"
                       r"(?![0-9A-Za-z_:])")
# The reasons read_cite gives for a path that resolves outside its layer, each with the way to have the line read.
CITE_LEAVES_REPOSITORY = ("the path leaves the repository because the file or a folder above it links to a place "
                          "outside it, so keep the file and its folders as plain ones inside the repository")
CITE_LEAVES_CLAUDE = ("the path leaves ~/.claude because the file or a folder above it links to a place outside that "
                      "folder, so keep the file and its folders as plain ones inside it, "
                      "or cite the file it links to by its path in the repository when that is a rules file there")


def rule_file(text: str, extra=()) -> bool:
    """True when the normalized cited path `text` is a rules file: a file named CLAUDE.md, a file directly in a folder
    named rules, a path that matches a glob of `extra` (the premise section), or a file under ~/.claude/rules (the
    closed list then decides whether it is read)."""
    name, parent = PurePosixPath(text).name, PurePosixPath(text).parent.name
    if text.startswith("~/.claude/rules/"):
        return True
    return name == "CLAUDE.md" or parent == "rules" or any(fnmatch.fnmatchcase(text, g) for g in extra)


def rule_cites(text, extra=()):
    """[{"cite": "<path>:<line>", "path", "line", "kind"}] of the rules file lines `text` cites outside code fences,
    in first seen order, each cite once. kind: "user" for a path of USER_RULE_PATHS, "outside" for any other path
    that starts with ~, an absolute path or a path with a .. part, else "rule" (a file of the repository). A cited
    path that is not a rules file (rule_file) is left out. Reads no file."""
    lines = text.splitlines()
    kept = [ln for ln, fenced in zip(lines, fence_flags(lines)) if not fenced]
    out, seen = [], set()
    for ln in kept:
        for m in RULE_CITE.finditer(ln):
            raw, number = m.group(1), int(m.group(2))
            path = posixpath.normpath(raw)
            cite = f"{path}:{number}"
            if cite in seen or not rule_file(path, extra):
                continue
            seen.add(cite)
            if ".." in PurePosixPath(raw).parts or path.startswith("/"):
                kind = "outside"
            elif path.startswith("~"):
                kind = "user" if USER_RULE_PATHS.fullmatch(path) else "outside"
            else:
                kind = "rule"
            out.append({"cite": cite, "path": path, "line": number, "kind": kind})
    return out


def read_cite(top, home, cite) -> tuple:
    """({"line": <text>}, None) for the line a cite of rule_cites names, or (None, <reason>). A "rule" path is read
    under the repository `top`, a "user" path under `home` (a path that resolves outside the repository, or outside
    ~/.claude, is not read); an "outside" path is never read, nor a file over CITE_FILE_BYTES. The line is the file
    split at line feeds (a carriage return at its end dropped), with the spaces around it dropped; a line that still
    holds a character of LINE_BREAK_CHARS is not read. A byte order mark at the start of the file is not part of its
    first line: only the first one is dropped (a second one, or one in the middle of a line, stays in it). The reason
    for a path that leaves its layer says how a linked rules file gets read."""
    if cite.get("kind") == "rule":
        target, root = Path(top) / cite["path"], Path(top)
        leaves = CITE_LEAVES_REPOSITORY
    elif cite.get("kind") == "user":
        target, root = Path(home) / cite["path"][2:], Path(home) / ".claude"
        leaves = CITE_LEAVES_CLAUDE
    else:
        return None, "the path is outside the closed list"
    try:
        if root is not None:
            real, base = target.resolve(), root.resolve()
            if real != base and base not in real.parents:
                return None, leaves
        if not target.exists():
            return None, "the file is missing"
        if target.stat().st_size > CITE_FILE_BYTES:
            return None, f"the file is larger than {CITE_FILE_BYTES} bytes"
        text = devenv_state().regular_bytes(target).decode("utf-8-sig")
    except (OSError, RuntimeError, ValueError):  # a folder, a link loop, a read or decode failure
        return None, "the file cannot be read"
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if cite["line"] > len(lines):
        return None, "the line is past the end of the file"
    line = lines[cite["line"] - 1]
    line = (line[:-1] if line.endswith("\r") else line).strip()
    if not line:
        return None, "the line is empty"
    if any(ch in line for ch in LINE_BREAK_CHARS):
        return None, "the line holds a character that ends a line in a question file"
    if len(line) > CITE_LINE_CHARS:
        return None, f"the line is longer than {CITE_LINE_CHARS} characters"
    return {"line": line}, None


def premise(user, project) -> tuple[dict, list[str]]:
    """({"rule-files": (path or glob, ...)}, warnings) from `## premise` in the user layer file, then the project layer
    file (None, a missing file or the older file name: skipped). `rule-files:` lines (comma separated) add rules
    files; each layer takes its first PREMISE_FILES items of at most PREMISE_ITEM_CHARS characters that are relative
    paths inside the project (relative_path), and the two layers are joined in order without repeats. Any other key
    and every item left out warns: nothing removes a file from the list or turns the check off."""
    taken, warns = {"user": [], "project": []}, []
    for path, layer in ((user, "user"), (project, "project")):
        if path is None or not Path(path).is_file() or Path(path).name != NEW_NAME:
            continue
        try:
            found = section_lines(path, "premise")
        except (OSError, UnicodeDecodeError):
            warns.append(f"WARNING: premise: rules file unreadable: {path}")
            continue
        kept = taken[layer]
        for key, raw, _ in found:
            head = f"WARNING: premise: {key} in {path}:"
            if key != "rule-files":
                warns.append(f"{head} not a key of this section (rule-files only adds rules files); not applied")
                continue
            for item in (x.strip() for x in raw.split(",")):
                rel = relative_path(item)
                if not item or rel in kept:
                    continue
                if len(kept) >= PREMISE_FILES:
                    warns.append(f"{head} more than {PREMISE_FILES} items in this layer; {item[:40]!r} dropped")
                elif len(item) > PREMISE_ITEM_CHARS:
                    warns.append(f"{head} longer than {PREMISE_ITEM_CHARS} characters ({item[:40]!r}); dropped")
                elif rel is None:
                    warns.append(f"{head} not a relative path inside the project ({item[:40]!r}); dropped")
                else:
                    kept.append(rel)
    user_files, project_files = taken["user"], taken["project"]
    merged = {}
    merged["rule-files"] = tuple(dict.fromkeys(user_files + project_files))
    return merged, warns


# --- git -----------------------------------------------------------------------------------------------
CHECK_IGNORE_SECONDS = 10


def git(cwd: Path, *args: str, timeout: float | None = None) -> tuple[int, str]:
    """(exit code, stripped stdout); exit 127 when git cannot be run, 124 when it ran past `timeout` seconds."""
    try:
        proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, ""
    except OSError:
        return 127, ""
    return proc.returncode, (proc.stdout or "").strip()


def ignore_state(path: Path | None) -> tuple[str, str]:
    """(IGNORED | NOT_IGNORED | NOT_APPLICABLE, evidence) for a project rules file. Not applicable when
    there is no file or it is not inside a git work tree. A tracked file is not ignored (git publishes it
    whatever .gitignore says)."""
    if path is None or not Path(path).is_file():
        return NOT_APPLICABLE, "no project rules file"
    path = Path(path)
    code, inside = git(path.parent, "rev-parse", "--is-inside-work-tree")
    if code != 0 or inside != "true":
        return NOT_APPLICABLE, f"not a git repository ({path.parent})"
    # git reads every .gitignore on the way; one that is a FIFO would hold it (and init-project, doctor) forever
    code, out = git(path.parent, "check-ignore", "-v", "--", path.name, timeout=CHECK_IGNORE_SECONDS)
    if code == 0:
        return IGNORED, out
    if code == 1:
        return NOT_IGNORED, f"{path} is not ignored"
    return NOT_APPLICABLE, f"git check-ignore exited {code}"


def git_layers(cwd: Path):
    """(toplevel, main worktree or None) for cwd, or (None, None) outside git."""
    code, out = git(cwd, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir", "--git-common-dir")
    parts = out.splitlines()
    if code != 0 or len(parts) != 3:
        return None, None
    top, git_dir, common = (Path(p) for p in parts)
    return top, (common.parent if git_dir != common else None)


def roots_overlap(a: str, b: str) -> bool:
    """True when two relative folders are the same or one holds the other (`work` and `workout` do not)."""
    pa, pb = PurePosixPath(a), PurePosixPath(b)
    return pa == pb or pa in pb.parents or pb in pa.parents


def records_root_problem(value: str, improve: str, artifacts: str) -> str | None:
    """Why `records_root` may not be `value`, or None. Compared with casefold: the file system of a PC may not tell
    `.Claude/agents` from `.claude/agents`. `.git` and the Claude Code folders hold no records, artifacts_root is
    for regenerable files, and improve_root/state holds the review ledger; the rest of improve_root is allowed."""
    low = value.casefold()
    parts = PurePosixPath(low).parts
    if parts and parts[0] == ".git":
        return f"records_root ({value}) is inside .git"
    if parts == (".claude",):
        return f"records_root ({value}) is the .claude folder itself"
    if len(parts) >= 2 and parts[0] == ".claude" and parts[1] in CLAUDE_TOOL_FOLDERS:
        return f"records_root ({value}) is a folder Claude Code reads or manages inside .claude"
    if roots_overlap(low, artifacts.casefold()):
        return f"records_root ({value}) and artifacts_root ({artifacts}) overlap"
    state = PurePosixPath(improve.casefold()) / "state"
    if state == PurePosixPath(low) or state in PurePosixPath(low).parents:
        return f"records_root ({value}) is {improve}/state or inside it"
    return None


def describe_paths(folder: Path, home: Path | None = None, main_worktree: bool = False) -> dict:
    """Everything `paths` knows for the project holding `folder`: {"toplevel", "git", "main_worktree",
    "linked_worktree", "values": {key: (relative value, layer)}, "warnings", "issues"}. With `main_worktree`,
    both the base folder and the project file are the main worktree's, even from a linked one."""
    folder = Path(folder).resolve()
    top, main_tree = git_layers(folder)
    git_ok = top is not None
    main_top = (main_tree or top) if git_ok else None
    if not git_ok:
        project, pw = project_file(folder)
    elif main_worktree:
        project, pw = project_file(main_top)
    else:
        project, pw = project_file(top, main_tree)
    base = (main_top if main_worktree else top) if git_ok else folder
    user, uw = user_file(home)
    issues = []
    values, vw = paths([user, project], issues)
    warns = uw + pw + vw
    for layer, path in (("user", user), ("project", project)):
        if path is None or Path(path).name != LEGACY_NAME:
            continue
        try:
            has_paths = any(section_id(title, ("paths",)) for title, _ in sections(path))
        except (OSError, UnicodeDecodeError):
            has_paths = False
        if has_paths:
            reason = f"`## paths` is not read from the older file name; rename it to {NEW_NAME}"
            warns.append(f"WARNING: paths in {path}: {reason}")
            issues.append((layer, path, None, reason))
    improve, artifacts = values["improve_root"][0], values["artifacts_root"][0]
    for key, value in (("improve_root", improve), ("artifacts_root", artifacts)):
        parts = PurePosixPath(value).parts
        if parts and parts[0] in RESERVED_ROOTS:  # git's own folder and the Claude Code folder hold no work files
            reason = f"{key} ({value}) is inside .git or .claude"
            warns.append(f"WARNING: paths: {reason}")
            issues.append((values[key][1], None, key, reason))
    if roots_overlap(improve, artifacts):
        reason = f"improve_root ({improve}) and artifacts_root ({artifacts}) overlap"
        warns.append(f"WARNING: paths: {reason}")
        issues.append(("resolved", None, None, reason))
    reason = records_root_problem(values["records_root"][0], improve, artifacts)
    if reason:  # always named records_root: an unnamed issue would stop `--key improve_root` (the Agent gate)
        warns.append(f"WARNING: paths: {reason}")
        issues.append((values["records_root"][1], None, "records_root", reason))
    return {"toplevel": base, "git": git_ok, "main_worktree": main_top,
            "linked_worktree": bool(git_ok and main_tree is not None), "values": values, "warnings": warns,
            "issues": issues}


def resolve_paths(folder: Path, home: Path | None = None, main_worktree: bool = False,
                  issues=None) -> tuple[Path, dict, list[str]]:
    """(toplevel, {key: (absolute path, layer)}, warnings) for the project holding `folder`."""
    found = describe_paths(folder, home, main_worktree)
    if issues is not None:
        issues += found["issues"]
    top = found["toplevel"]
    return top, {k: (top / v, layer) for k, (v, layer) in found["values"].items()}, found["warnings"]


# --- init-project --------------------------------------------------------------------------------------
def append_line(gitignore: Path, line: str) -> None:
    try:
        old = devenv_state().regular_bytes(gitignore)  # a FIFO raises OSError instead of blocking
    except FileNotFoundError:
        old = b""
    with gitignore.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(("\n" if old and not old.endswith(b"\n") else "") + line + "\n")


def init_project(top: Path, append_gitignore: bool = False) -> tuple[int, list[str]]:
    top = Path(top).expanduser()
    if not top.is_dir():
        return EXIT_USAGE, [f"rules_layer: not a folder: {top}"]
    top = top.resolve()
    code, toplevel = git(top, "rev-parse", "--show-toplevel")
    in_git = code == 0 and bool(toplevel)
    if in_git:
        top = Path(toplevel)
    target = top / ".claude" / NEW_NAME
    lines = []
    if target.exists():
        lines.append(f"exists: {target} (not overwritten)")
    else:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("x", encoding="utf-8", newline="\n") as fh:
                fh.write(SAMPLE)
        except OSError as exc:
            return EXIT_FAIL, lines + [f"rules_layer: cannot create {target}: {exc}"]
        lines.append(f"created: {target}")
        if (top / ".claude" / LEGACY_NAME).is_file():
            lines.append(f"WARNING: .claude/{LEGACY_NAME} exists; the new file now takes its place, "
                         f"so move its sections into .claude/{NEW_NAME}")
    if not in_git:
        lines.append("gitignore: not a git repository")
        return 0, lines
    state, evidence = ignore_state(target)
    if state == IGNORED:
        lines.append(f"gitignore: ignored ({evidence})")
        return 0, lines
    if state != NOT_IGNORED:
        lines.append(f"gitignore: unknown ({evidence})")
        return 0, lines
    check = f"check: git -C {top} check-ignore -v {GITIGNORE_LINE}"
    if not append_gitignore:
        lines += ["gitignore: not ignored", f"suggest: add this line to {top / '.gitignore'}:",
                  f"  {GITIGNORE_LINE}", check]
        return 0, lines
    try:
        append_line(top / ".gitignore", GITIGNORE_LINE)
    except OSError as exc:
        return EXIT_FAIL, lines + [f"rules_layer: cannot append to {top / '.gitignore'}: {exc}"]
    lines.append(f"gitignore: appended {GITIGNORE_LINE} to {top / '.gitignore'}")
    state, evidence = ignore_state(target)
    if state != IGNORED:
        lines += [f"WARNING: still not ignored ({evidence}); a tracked file or a later rule keeps it in git",
                  check]
        return EXIT_FAIL, lines
    return 0, lines


def strict_problem(found: dict, folder: Path, key: str | None = None, main_worktree: bool = False) -> str | None:
    """The `--strict` stop for a describe_paths result as one line, or None. With `key`, only that key is judged;
    file-level problems and the root overlap always count. Shared by `paths --strict` and review_exempt.py."""
    if main_worktree and not found["git"]:
        return f"--main-worktree: not a git repository: {folder}"
    hits = [x for x in found["issues"] if key is None or x[2] in (None, key)]
    if not hits:
        return None
    layer, path, name, reason = hits[0]
    more = f" (and {len(hits) - 1} more)" if len(hits) > 1 else ""
    where = f"{layer} layer {path}" if path is not None else layer
    return f"--strict: {where}: {name + ': ' if name else ''}{reason}{more}"


PATHS_USAGE = ("usage: rules_layer.py paths <dir> [--key <key> | --json] [--relative] [--strict] "
               "[--require <key>,<key>...] [--main-worktree] [--home <dir>]\n")


def paths_command(args: list[str]) -> int:
    """Exit codes: 0 done · 1 the --key key is not set · 2 usage · 3 a configuration error (--strict, --require,
    --strict with --main-worktree outside git): one stderr line, nothing on stdout."""
    opts = {"--key": None, "--home": None, "--require": None}
    flags = {"--strict": False, "--main-worktree": False, "--json": False, "--relative": False}
    positional, i = [], 0
    while i < len(args):
        arg = args[i]
        if arg in opts:
            if i + 1 >= len(args):
                sys.stderr.write(PATHS_USAGE)
                return EXIT_USAGE
            opts[arg] = args[i + 1]
            i += 2
            continue
        if arg in flags:
            flags[arg] = True
        elif arg.startswith("--"):
            sys.stderr.write(PATHS_USAGE)
            return EXIT_USAGE
        else:
            positional.append(arg)
        i += 1
    key, strict, as_json, relative = opts["--key"], flags["--strict"], flags["--json"], flags["--relative"]
    required = [k.strip() for k in opts["--require"].split(",")] if opts["--require"] is not None else []
    if len(positional) != 1 or (as_json and (key is not None or relative)):
        sys.stderr.write(PATHS_USAGE)
        return EXIT_USAGE
    for name in ([key] if key is not None else []) + required:
        if not PATH_KEY.fullmatch(name):
            sys.stderr.write(f"rules_layer: not a key name {name!r} ([a-z][a-z0-9_]*, at most 40 characters)\n")
            return EXIT_USAGE
    folder = Path(positional[0]).expanduser()
    if not folder.is_dir():
        sys.stderr.write(f"rules_layer: not a folder: {folder}\n")
        return EXIT_USAGE
    found = describe_paths(folder, Path(opts["--home"]).expanduser() if opts["--home"] else None,
                           flags["--main-worktree"])
    problem = strict_problem(found, folder, key, flags["--main-worktree"]) if strict else None
    if problem:
        sys.stderr.write(f"rules_layer: {problem}\n")
        return EXIT_CONFIG
    values, top = found["values"], found["toplevel"]
    for name in required:
        if name not in values:
            sys.stderr.write(f"rules_layer: --require: {name} is not set by any layer\n")
            return EXIT_CONFIG
        if values[name][1] == "engine":
            sys.stderr.write(f"rules_layer: --require: {name} is the engine default ({values[name][0]}); a layer "
                             f"must set it\n")
            return EXIT_CONFIG
    for w in found["warnings"]:
        sys.stderr.write(w + "\n")
    if as_json:
        out = {"toplevel": str(top), "git": found["git"],
               "main_worktree": str(found["main_worktree"]) if found["main_worktree"] is not None else None,
               "linked_worktree": found["linked_worktree"],
               "keys": {k: {"value": v, "path": str(top / v), "layer": layer} for k, (v, layer) in values.items()},
               "warnings": found["warnings"]}
        sys.stdout.write(json.dumps(out, indent=1) + "\n")
        return 0
    if key is not None:
        if key not in values:
            sys.stderr.write(f"rules_layer: {key} is not set\n")
            return EXIT_FAIL
        sys.stdout.write(f"{values[key][0] if relative else top / values[key][0]}\n")
        return 0
    sys.stdout.write(f"toplevel: {top}{'' if found['git'] else ' (not a git repository)'}\n")
    for name, (value, layer) in values.items():
        sys.stdout.write(f"{name}: {value if relative else top / value} ({layer})\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["paths"]:
        return paths_command(args[1:])
    if args[:1] == ["priority"]:
        return priority_command(args[1:])
    if args[:1] == ["second-judgment"]:
        return second_judgment_command(args[1:])
    if args[:1] == ["lanes-for"]:
        return lanes_command(args[1:])
    append = "--append-gitignore" in args
    args = [a for a in args if a != "--append-gitignore"]
    if len(args) != 2 or args[0] != "init-project":
        sys.stderr.write("usage: rules_layer.py init-project <top> [--append-gitignore]\n")
        return EXIT_USAGE
    code, lines = init_project(Path(args[1]), append_gitignore=append)
    for ln in lines:
        (sys.stderr if code == EXIT_USAGE else sys.stdout).write(ln + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
