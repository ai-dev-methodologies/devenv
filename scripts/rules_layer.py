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

`## lean-limits` holds `key: positive integer` lines (keys in DEFAULT_LIMITS, read by limits, in PEER_LIMITS, read
by peer_limits, in LANE_LIMITS, read by lane_limits, and in TASK_LIMITS, read by task_limits). A later layer wins; a bad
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

`## review-rounds` (rounds_cap) holds the review round cap: `rounds: <n>` in the user layer for every repository,
`<absolute path>: rounds <n>` there for the one repository whose main worktree is that path (the path rules of
`## project-off`), and `rounds: <n>` in the project layer, which may only lower it. A line for one repository that is
wrong warns and is dropped; more than one for the same repository warns and may only lower the cap (rounds_by_path); in
a project file it warns and is not read.

`## premise` (premise) holds `rule-files: <path or glob>, ...` lines: rules files the premise check reads cited
lines of (rule_cites, read_cite; dispatch_check.py reads them at the order check), added to the engine's list (a file
in a folder named rules, a file named CLAUDE.md, and the user layer's closed list USER_RULE_PATHS). Both layers only
add: each takes its first PREMISE_FILES relative paths of at most PREMISE_ITEM_CHARS characters, and any other key
(`off`, a key that removes a file) and every item left out warns and is not applied.

`## second-judgment` (second_judgment; project layer only) holds one `lane:` line naming the agent type that runs
the second judgment of a unit after implementation: one of SECOND_JUDGMENT_LANES, or SECOND_JUDGMENT_OUTSIDE (the
outside review tool: no Agent call runs it, the cross-verify runner does and review_rounds.py records its answer),
SECOND_JUDGMENT_DEFAULT when no project file sets it. The section in the user layer is not read and warns. Any other
value, no or a second `lane:` line, any other key or line, the section in the older file name and an unreadable
project file are problems: the `second-judgment` command exits 3 and never falls back to the default.

`## grade-gates` (grade_gates; project layer only) holds `gate: <glob>` lines, one gate path glob of the repository per
line (relative to the repository root; `*` and `?` stay within one path part, `**` crosses them; a value ending in
`/` names everything under that folder). dispatch_check.py proposes grade ④ for an implementation order whose write
list holds a path one of them matches. The user layer's section is not read and gives a note. Any other line in the
section, an empty, absolute or `..` value, a value with a space, an unreadable
project file and the section in the older file name are problems with the line number: the order check of an
implementation order fails on them.

`## live-gate` (live_gates; project layer only) holds `live: <glob>` lines under the rules of `## grade-gates`: an
implementation order whose write list holds a path one of them matches needs a `live` closure row (dispatch_check.py).
A section without such a line asks for nothing and gives a note.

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

`## naming` is the cycle skill's text, except one key (naming; project layer only): a `description: required` line
makes the Agent gate hold a call without a name to the naming rule through its description. That key in the user
layer, or with another value, warns and is not applied.

`## context-guard` (context_guard: `warn`, `block`, `max-blocks`, `off` and `window` lines),
`## lean-full-keywords` (lean_full_keywords: `- <keyword>` lines and `defaults: on|off`), `## doctor-settings`
(USER_ONLY_IDS, read by doctor.py) and `## project-off` are read from the user layer only. They are not override
points, so a project file that holds them gets the outside-override-points warning and the section is not applied.
So is `## live-install` (live_install; user layer only): one line `install: <clone> <repository>`, the installed clone
hook_read.py lets a call move only to a commit with a green live record, and the repository that keeps the records.

CLI (exit 0 done, 1 write failure or the line was appended but the file is still not ignored, 2 usage):
  rules_layer.py init-project <top> [--append-gitignore] [--home <dir>]
    Creates <toplevel>/.claude/devenv.local.md as a sample with no live section, never over an existing
    file. When git does not ignore the file, prints the .gitignore line and a `git check-ignore -v`
    command to confirm it; `--append-gitignore` appends the line instead. Every exit-0 path ends with the
    `points` table.
  rules_layer.py points <dir> [--home <dir>]
    Prints POINTS_HEADER and POINTS_SET_LINE, then `<point> · <value> · project: <mark> · user: <mark> · <if left
    alone>` per override point and one `user-only` line per USER_ONLY_POINTS row (points): the value is the reader's
    answer, a mark is none, set, `set (not read here)` or `unreadable` (that layer only) and never says which layer's
    value applied. A point whose own command stops shows `invalid: <reason>`, a reader that raises `invalid: reader
    failed`; the rest goes on, and the last line `points: <n> invalid` counts them and the lines with an unreadable
    mark (0 too). Reads only; exit 0, usage errors exit 2.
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
import shlex
import subprocess
import sys
from pathlib import Path, PurePosixPath

NEW_NAME = "devenv.local.md"
LEGACY_NAME = "handoff-rules.local.md"
# The tracked project file (C-45): `.claude/devenv.md` of the main worktree, which git tracks, holds the repository's
# facts. Only TRACKED_IDS are read from it, each only when the local project file holds no such section.
TRACKED_NAME = "devenv.md"
TRACKED_IDS = ("paths", "grade-gates", "live-gate")
HANDOFF_IDS = ("runner-completion", "state-files", "forbidden-writes", "values")
CYCLE_IDS = ("plan-lane", "approval-points", "critic-lanes", "external-critic", "judge-conditions",
             "review-rounds", "grading", "ledger", "dispatch-check", "priority-queue", "lane-ledger",
             "limits", "naming", "adapters")
ENGINE_IDS = ("lean-limits", "paths", "worker-rules", "priority", "premise", "second-judgment", "grade-gates",
              "live-gate", "lanes")
# A line that reads as the `## live-gate` heading and may not be one (live_gates).
LIVE_LOOKALIKE = re.compile(r"[\s\ufeff]*#+\s*live[-_ ]?gates?\s*(?::.*)?", re.IGNORECASE)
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
# The Claude lane types of the second judgment, and apart from them the outside review tool's value: it names no agent
# type, so no Agent call of that type runs and the Agent gate reserves no round for it (hook_agent.py rule 6).
SECOND_JUDGMENT_DEFAULT = "judge-xhigh"
SECOND_JUDGMENT_LANES = ("judge-xhigh", "judge-med", "judge-unit-max")
SECOND_JUDGMENT_OUTSIDE = "cross-critic"
DEFAULT_LIMITS = {"read_bytes": 32768, "read_lines": 400, "bash_bytes": 16384, "bash_lines": 200,
                  "bash_head_lines": 40, "return_lines": 30, "return_chars": 2500}
# The return gate's limits for a teammate's peer handoff turn (hook_return.py): read from `## lean-limits` by
# peer_limits under the same rule, kept out of DEFAULT_LIMITS so limits() and the `points` table stay as they are.
PEER_LIMITS = {"peer_return_lines": 5, "peer_return_chars": 300}
# What the main thread gets of a text a subagent wrote (lane_text.py): opened whole, and in one part. Read by lane_limits
# under the same rule; a value under LANE_FLOORS is raised to it, since a digest needs room for its two notices.
LANE_LIMITS = {"lane_file_lines": 30, "lane_file_chars": 2500, "lane_range_lines": 100, "lane_range_chars": 6000}
LANE_FLOORS = {"lane_file_lines": 10, "lane_file_chars": 1000, "lane_range_lines": 10, "lane_range_chars": 1000}
# The rows a task list may hold before the task gate (hook_tasks.py) refuses a new task: read by task_limits, kept
# out of DEFAULT_LIMITS as PEER_LIMITS is.
TASK_LIMITS = {"task_rows": 12}
# `## paths`: relative to the project toplevel. Only the structure keys have engine defaults; a project adds
# its own keys (a ledger, a backlog) in its layer, and the engine never names them.
PATH_DEFAULTS = {"improve_root": ".improve", "artifacts_root": "scratch", "records_root": ".claude/reports"}
# What each override point does when no layer sets it: the one source of the `points` table, the sample's list, the
# README tables' last column (the Korean one says the same in Korean) and, for the cycle points, the cycle skill's
# default column (the tests compare them). A phrase holds no `|`, backtick or ` · `.
LEFT_ALONE = {
    "runner-completion": "a runner item is returned when what its done-when names shows completion",
    "state-files": "no extra state or design file is read",
    "forbidden-writes": "no project path is closed to the handoff; the skill's own limits stay",
    "values": "the skill's item names, a 24 KiB session file cap and its short-id rules",
    "plan-lane": "the planner role, one run",
    "approval-points": "plan approval only",
    "critic-lanes": "1 lane, opus, high",
    "external-critic": "off",
    "judge-conditions": "never",
    "review-rounds": "1 round (plus one confirmation round after H at the cap), H blocks, M and L asked once at the end",
    "grading": "one grade, one verifier lane, no move",
    "ledger": "none",
    "dispatch-check": "none",
    "priority-queue": "none",
    "lane-ledger": "60, 2, 10, 30, 10, none",
    "limits": "10, 2",
    "naming": "names checked by the Agent gate there, not elsewhere; a call without a name passes whatever its description",
    "adapters": "none",
    "lean-limits": "the engine limits: " + ", ".join(f"{k} {v}" for k, v in DEFAULT_LIMITS.items()),
    "paths": ", ".join(f"{k} {v}" for k, v in PATH_DEFAULTS.items()),
    "worker-rules": "a worker that loads no CLAUDE.md gets no extra rules",
    "priority": "no priority classes; the priority command prints none",
    "premise": "the premise check reads only the engine's rules files",
    "second-judgment": "the engine's default second-judgment lane runs the second judgment",
    "grade-gates": "no gate path, so no write list is proposed grade 4 for one",
    "live-gate": "no path asks for a live row, so an order closes without a recorded live result",
    "lanes": "every role takes the engine's default lane table",
}
# What `points` shows of the user layer's own switches and settings, which a project file cannot set.
USER_ONLY_POINTS = (
    ("context-guard", "warn at 70 % and block at 94 % of the context window, at most 2 blocks"),
    ("lean-full-keywords", "only the engine's full-answer keywords count"),
    ("doctor-settings", "the doctor's settings-names line is skipped"),
    ("project-off", "every device runs in this repository"),
    ("cross-critic", "not chosen; the user is asked once when a cross critic is called"),
    ("cross-verify", "each reviewer of cross-verify runs its engine default"),
    ("live-install", "a session may move an installed clone to any commit"),
    ("lane-ledger (off)", "the lane check runs"),
    ("worker-rules (project: off)", "the project layer's worker rules reach the workers"),
)
POINTS_HEADER = "point · value · project · user · if left alone"
NOT_SET = "(not set)"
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
RESERVED_ROOTS = (".git", ".claude")  # improve_root and artifacts_root may not be these folders or inside them
# records_root may sit inside .claude (its default does) but not in a folder Claude Code reads or manages there.
CLAUDE_TOOL_FOLDERS = ("agents", "commands", "skills", "rules", "hooks", "output-styles", "agent-memory",
                       "agent-memory-local", "worktrees", "workflows", "routines", "plugins", "checkpoints",
                       "mailbox")
PATH_KEY = re.compile(r"[a-z][a-z0-9_]{0,39}")
KEYWORD_CHARS = (2, 40)  # `## lean-full-keywords` (user layer only): one keyword per `- ` line
EXIT_FAIL, EXIT_USAGE, EXIT_CONFIG = 1, 2, 3

# The list of what each point does when left alone sits outside the block, before it, so a heading copied out of the
# block carries no comment into the section and a section added at the end of the file does not take the list in.
SAMPLE = """# devenv project rules

Project layer of the devenv rules. Each override is a `## <id>` section; a section whose title is not
an override point is reported and not applied. This file is local: keep it out of git with the line
`.claude/devenv.local.md` in `.gitignore`.

What each point does when no layer sets it (`devenv_engine.py points <toplevel>` prints the values in use):

""" + "".join(f"- {sid}: {phrase}\n" for sid, phrase in LEFT_ALONE.items()) + """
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
## live-gate
live: scripts/**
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
`doctor-settings`, `project-off` (the repositories where the Agent gate or the lane check is off), `cross-critic`,
`cross-verify`, the lane check's `off`, and the `project: off` line of `worker-rules`.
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


def tracked_file(top, main_tree=None) -> Path | None:
    """The tracked project file `.claude/devenv.md` of the main worktree (of `top` when there is no separate main
    worktree), or None when it is not a file. A linked worktree's own copy is never read, so a unit that changes the
    file on its branch does not change its own records place or grade proposal."""
    path = Path(main_tree if main_tree is not None else top) / ".claude" / TRACKED_NAME
    return path if path.is_file() else None


def project_source(section: str, local, tracked):
    """The file the project layer's `## <section>` (one of TRACKED_IDS) is read from: the local project file when it
    holds that section, else the tracked file. A local file that cannot be read counts as holding it, so its problem
    is reported and not passed over."""
    if tracked is None:
        return local
    try:
        if section in present(local, (section,)):
            return local
    except (OSError, UnicodeDecodeError):
        return local
    return tracked


def hidden_note(section: str, local, tracked) -> str | None:
    """The one line saying that the local project file's `## <section>` (an empty one too) hides the tracked file's,
    or None: the local section still wins whole (project_source); this only says so. A file that cannot be read gives
    no line, since its reader reports it."""
    if tracked is None or local is None:
        return None
    try:
        if section not in present(tracked, (section,)) or section not in present(local, (section,)):
            return None
    except (OSError, UnicodeDecodeError):
        return None
    return f"`## {section}` in {tracked} is not read; {local} holds the section"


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
    named devenv.local.md can set them. The PEER_LIMITS, LANE_LIMITS and TASK_LIMITS keys are peer_limits', lane_limits'
    and task_limits' own: not warned about, not returned."""
    return read_limits(paths, DEFAULT_LIMITS, {**PEER_LIMITS, **LANE_LIMITS, **TASK_LIMITS}, True)


def peer_limits(paths) -> tuple[dict, list[str]]:
    """The PEER_LIMITS values from the same layer files under the same rule as limits() (a later layer wins, a bad
    value keeps the one below it, LIMIT_CAP_FACTOR caps); it warns only about its own keys, since limits() reads the
    same files and gives the unknown-key and unreadable-file warnings."""
    return read_limits(paths, PEER_LIMITS, DEFAULT_LIMITS, False)


def lane_limits(paths) -> tuple[dict, list[str]]:
    """The LANE_LIMITS values, read as peer_limits reads its own; a value under LANE_FLOORS is raised to that floor."""
    values, warns = read_limits(paths, LANE_LIMITS, DEFAULT_LIMITS, False)
    return {key: max(value, LANE_FLOORS[key]) for key, value in values.items()}, warns


def task_limits(paths) -> tuple[dict, list[str]]:
    """The TASK_LIMITS value, read and warned about as peer_limits does for its own keys."""
    return read_limits(paths, TASK_LIMITS, DEFAULT_LIMITS, False)


def read_limits(paths, table, others, loud) -> tuple[dict, list[str]]:
    """The `## lean-limits` values of the keys in `table` (limits, peer_limits, lane_limits, task_limits). A key in
    `others` is skipped without a word; another key, and a file that cannot be read, warn only when `loud`."""
    values, warns = dict(table), []
    for path in paths:
        if path is None or not Path(path).is_file() or Path(path).name != NEW_NAME:
            continue
        try:
            found = sections(path)
        except (OSError, UnicodeDecodeError):
            if loud:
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
                if key in others:
                    continue
                if key not in table:
                    if loud:
                        warns.append(f"WARNING: lean-limits unknown key in {path}: {key}")
                elif re.fullmatch(r"[0-9]{1,9}", raw) and int(raw) > 0:
                    cap = LIMIT_CAP_FACTOR * table[key]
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


NAMING_KEY, NAMING_REQUIRED = "description", "required"


def naming(user, project) -> tuple[bool, list[str]]:
    """(True when the project layer's `## naming` holds a `description: required` line, warnings): the one key of
    that section the Agent gate reads. A `description:` line in the user layer and a value other than `required` warn
    and are not applied; every other line of the section is the cycle skill's text and is left alone. Only files named
    devenv.local.md are read. Raises OSError or UnicodeDecodeError for a file it cannot read."""
    required, warns = False, []
    for path, layer in ((user, "user"), (project, "project")):
        if path is None or not Path(path).is_file() or Path(path).name != NEW_NAME:
            continue
        for key, raw, _ in section_lines(path, "naming"):
            if key != NAMING_KEY:
                continue
            if layer == "user":
                warns.append(f"WARNING: naming {NAMING_KEY} in {path}: only the project layer sets it; not applied")
            elif raw == NAMING_REQUIRED:
                required = True
            else:
                warns.append(f"WARNING: naming {NAMING_KEY} in {path}: unknown value {raw!r} (the one value is "
                             f"{NAMING_REQUIRED}); not applied")
    return required, warns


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


def paths(layer_files, issues=None, tracked=None) -> tuple[dict, list[str]]:
    """{key: (relative path or None, "engine" | "user" | "project")} from `## paths` in the given files
    (user layer first, then project layer; None, missing files and the older file name are skipped).
    `tracked`, the tracked project file (tracked_file), stands in for the project layer file when that holds no
    `## paths` (project_source); its values are the project layer's.
    `issues`, when a list, receives (layer, file, key or None, reason) for every problem, the ones the default
    mode only warns about and lines that are not `key: value` lines (`paths --strict` stops on them)."""
    values = {key: (value, "engine") for key, value in PATH_DEFAULTS.items()}
    warns = []
    issues = [] if issues is None else issues
    layer_files = list(layer_files)
    if tracked is not None:
        layer_files[1] = project_source("paths", layer_files[1], tracked)
    for path, layer in zip(layer_files, ("user", "project")):
        if path is None or not Path(path).is_file() or (Path(path).name != NEW_NAME and path != tracked):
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
    names the agent type of the second judgment of a unit, or SECOND_JUDGMENT_OUTSIDE, the outside review tool; the
    engine default when no project file sets it. The user layer's section is not read and warns. Every other case (a
    value outside SECOND_JUDGMENT_LANES and SECOND_JUDGMENT_OUTSIDE, a heading that only looks like the section, the
    older file name, a line that is not `key: value`, another key, no or a second `lane:` line, an unreadable file) is
    a problem with lane None: the caller stops and never falls back to the default."""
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
    if value not in SECOND_JUDGMENT_LANES + (SECOND_JUDGMENT_OUTSIDE,):
        return problem(f"lane {value!r} in {project} is not one of "
                       f"{', '.join(SECOND_JUDGMENT_LANES + (SECOND_JUDGMENT_OUTSIDE,))}")
    return value, "project", warns, None


def grade_gates(user, project, tracked=None) -> tuple:
    """glob_section of `## grade-gates` (`gate: <glob>` lines): the gate paths of the repository."""
    return glob_section("grade-gates", "gate", user, project, tracked)


def live_gates(user, project, tracked=None) -> tuple:
    """glob_section of `## live-gate` (`live: <glob>` lines): the paths an implementation order writes only with a
    `live` closure row. A section without a `live:` line asks for nothing, and one more note says so. A line that only
    looks like the heading (LIVE_LOOKALIKE: indented, another level, `live-gates`) is a problem with its line number,
    since the gate would be off without a word. A tracked file that cannot be read declares no live path: the readers
    of its other sections report it where they need it."""
    looks = []
    for path in (project, tracked):
        try:
            lines = devenv_state().regular_text(path).splitlines() if path is not None and Path(path).is_file() else []
        except (OSError, UnicodeDecodeError):
            tracked = None if path == tracked else tracked
            continue
        looks += [f"{ln.strip()[:40]!r} in {path} line {n} is not a `## live-gate` heading; write the heading exactly "
                  f"`## live-gate` at the start of the line" for n, (ln, fenced) in enumerate(unfenced(lines), 1)
                  if not fenced and LIVE_LOOKALIKE.fullmatch(ln)
                  and not (ln.startswith("## ") and section_id(ln[3:].strip(), ("live-gate",)))]
    globs, notes, problems = glob_section("live-gate", "live", user, project, tracked)
    if looks:
        return [], notes, problems + looks
    source = project_source("live-gate", project, tracked)
    if not globs and not problems and "live-gate" in present(source, ("live-gate",)):
        notes.append(f"`## live-gate` in {source} holds no `live: <glob>` line; no order is asked for a live row")
    return globs, notes, problems


def glob_section(section: str, word: str, user, project, tracked) -> tuple:
    """(globs, notes, problems) of `## <section>`: the project layer's `<word>: <glob>` lines (one per line, the glob
    relative to the repository root with `/` separators; a leading `./` is dropped, a value ending in `/` reads as
    `<value>**`) in file order. The user layer's section is not read and gives one note. Any other non-blank line of
    the section (a list marker included), an empty value, an absolute value, a value with a `..` part and a value
    with a space is a problem naming its line number; so are an
    unreadable project file and the section in the older file name. No file or no section is no glob. `tracked`, the
    tracked project file (tracked_file), is read instead when the project file holds no section (project_source); when
    both hold one, a note says the tracked file's is not read (hidden_note)."""
    notes, problems = [], []
    hidden = hidden_note(section, project, tracked)
    notes += [hidden] if hidden else []
    project = project_source(section, project, tracked)
    if user is not None and Path(user).is_file():
        try:
            if any(section_id(title, (section,)) is not None for title, _ in sections(user)):
                notes.append(f"`## {section}` in {user} is not read; only the project layer declares {word} paths")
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
            inside = section_id(ln[3:].strip(), (section,)) is not None
            if inside and Path(project).name != NEW_NAME and project != tracked:
                return [], notes, [f"`## {section}` is not read from the older file name; rename {project} to "
                                   f"{NEW_NAME}"]
            continue
        if not inside or not ln.strip():
            continue
        m = re.fullmatch(f"{word}:(.*)", ln.strip())
        raw = m.group(1).strip() if m else None
        where = f"`## {section}` in {project} line {n}"
        glob = "/".join(p for p in (raw or "").split("/") if p not in ("", "."))
        if m is None:
            problems.append(f"{where}: not a `{word}: <glob>` line")
        elif re.match(r"^(?:[/\\~]|[A-Za-z]:)", raw):
            problems.append(f"{where}: the glob is an absolute path; write it relative to the repository root")
        elif ".." in re.split(r"[/\\]", raw):
            problems.append(f"{where}: the glob has a .. part")
        elif not glob:
            problems.append(f"{where}: the glob is empty")
        elif word == "live" and "\\" in raw:  # `gate:` lines take it as before, though it matches no path
            problems.append(f"{where}: the glob holds a backslash; write its parts with /")
        elif re.search(r"\s", raw):
            problems.append(f"{where}: the glob holds a space; write one glob without spaces or comments")
        else:  # a glob that ends in `/` names everything under that folder
            globs.append(glob + "/**" if raw.endswith("/") else glob)
    return ([] if problems else globs), notes, problems


INSTALL_LINE = "`install: <clone> <repository>` line"
INSTALL_WORD = re.compile(r'"([^"]*)"|(\S+)')  # a path that holds a blank stands in double quotes


def live_install(text: str) -> tuple | None:
    """`## live-install` in the text of the user layer: None without the section, else (clones, repository, problem).
    The section holds one line `install: <clone> <repository>` (a list marker allowed), two absolute paths: the
    installed clone and the repository that keeps the live ledger. `clones` then holds that clone, and `problem` is
    None. Anything else in the section is a problem with its line number, never a gate that is off without a word:
    `clones` then holds the first path of each `install:` line as written, a relative one too, and the first absolute
    one of any other line, so a caller can tell the clone meant, and `repository` the last absolute one or None. A
    problem names no path (the `points` table shows it)."""
    clones, repository, problem, held, inside = [], None, None, False, False
    for n, (ln, fenced) in enumerate(unfenced(text.splitlines()), 1):
        if not fenced and ln.startswith("## "):
            inside = section_id(ln[3:].strip(), ("live-install",)) is not None
            held = held or inside
            continue
        if not inside or not ln.strip():
            continue
        m = re.fullmatch(r"(?:[-*]\s+)?install\s*:(.*)", ln.strip())
        found = [a or b for a, b in INSTALL_WORD.findall(m.group(1) if m else ln)]
        if m is None:
            found = [w for w in found if Path(w).is_absolute()]
            wrong = f"not an {INSTALL_LINE}"
        elif clones:
            wrong = "a second `install:` line"
        elif len(found) != 2:
            wrong = f"it takes two paths and holds {len(found)} (a path with a blank stands in double quotes)"
        else:
            wrong = None if all(Path(w).is_absolute() for w in found) else "a path is not absolute"
        problem = problem or (f"line {n}: {wrong}" if wrong else None)
        clones += found[:1]
        repository = next((w for w in found[1:] if Path(w).is_absolute()), repository)
    return (clones, repository, problem or (None if clones else f"no {INSTALL_LINE}")) if held else None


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
        home = expand(args[2])
        if home is None:
            sys.stderr.write(f"rules_layer: {args[2]} cannot be expanded (no such user)\n")
            return EXIT_USAGE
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
    lane, layer, warns, problem = second_judgment_here(folder, home)
    for w in warns:
        sys.stderr.write(w + "\n")
    if problem is not None:
        sys.stderr.write(f"second-judgment: {problem}\n")
        return EXIT_CONFIG
    sys.stdout.write(f"lane: {lane} ({layer})\n")
    return 0


def second_judgment_here(folder: Path, home: Path | None = None) -> tuple:
    """(lane or None, layer, warnings, problem or None) for the project holding `folder`, as the `second-judgment`
    command judges it (the Agent gate runs that command; `points` calls this): the layer files' own warnings first,
    then second_judgment, with two problems the bare reader does not see: a place of the project file that is not a
    regular file, and the section in an older-name file that `pick` left aside."""
    folder = Path(folder).resolve()
    top, main_tree = git_layers(folder)
    project, pw = project_file(top, main_tree) if top else project_file(folder)
    user, uw = user_file(home)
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
    return lane, layer, uw + pw + warns, problem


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


def written_key(path: str, ds) -> str | None:
    """The repository key a path written in a user layer line names (`## project-off`, `## review-rounds`), or None
    when it is not an absolute path without `~` and `..`, or cannot be resolved (a link loop). `ds` is
    devenv_state()."""
    if path.startswith("/") and "\x00" not in path and ".." not in PurePosixPath(path).parts:
        # a link (/tmp on macOS) names its real folder; a `..` path stays refused below
        try:
            real = Path(path).resolve()
        except (OSError, RuntimeError):
            return None
        try:  # top down, so a link is seen before what is under it raises; Python 3.13+ returns a loop unresolved
            if any(p.is_symlink() for p in (*reversed(real.parents), real)):
                return None
        except OSError:
            pass
        path = str(real)
    return ds.usable_key(path) if ABSOLUTE.match(path) else None


def repository_key(cwd, timeout=None) -> str | None:
    """The key of the repository holding `cwd`: its main worktree (devenv_state.git_project)."""
    ds = devenv_state()
    return ds.usable_key(ds.git_project(str(cwd), timeout=timeout)["project"])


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
            key = written_key(path, ds)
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


def project_off_here(user, cwd, timeout=None) -> tuple[set, str | None, list[str]]:
    """(devices off, the repository key, warnings) for the repository holding `cwd` (its main worktree)."""
    off, warns = project_off(user)
    key = repository_key(cwd, timeout) if cwd is not None else None
    return (set(off.get(key, set())) if key else set()), key, warns


ROUNDS_DEFAULT = 1  # the engine default of `## review-rounds` (skills/cycle/SKILL.md)
ROUNDS_RANGE = (1, 10)
ROUNDS_VALUE = re.compile(r"rounds\s+([0-9]{1,2})")
ROUNDS_FIELD = re.compile(r"(.*?):\s*round")


def rounds_path_line(text: str) -> list[tuple[str, int | None]]:
    """The readings of a `## review-rounds` line written for one repository, `<absolute path>: rounds <n>`: each (the
    path as written, the rounds or None for a value that is not one of ROUNDS_RANGE); [] for any other line
    (`rounds:`, `user-open:`, free text). Such a line has text before its last colon and `rounds` after it. A line
    that starts with an absolute path is also read at its first colon with `round` after it, as a wrong value; when
    that names a shorter path the line has two readings, the shorter path's first. Spaces around a colon are free."""
    text = re.sub(r"^[-*]\s+", "", text)
    path, _, value = (part.strip() for part in text.rpartition(":"))
    found = []
    if path and value.startswith("rounds"):
        m = ROUNDS_VALUE.fullmatch(value)
        n = int(m.group(1)) if m else None
        found.append((path, n if n is not None and ROUNDS_RANGE[0] <= n <= ROUNDS_RANGE[1] else None))
    first = ROUNDS_FIELD.match(text) if ABSOLUTE.match(text) else None
    if first and first.group(1).strip() not in [written for written, _ in found]:
        found.insert(0, (first.group(1).strip(), None))
    return found


def rounds_by_path(user) -> tuple[dict, list[str]]:
    """({repository key: (rounds, whether they may raise the cap)}, warnings) from the `<absolute path>: rounds <n>`
    lines of `## review-rounds` in the user layer file `user`. Only the one clear line of a repository may raise its
    cap. More than one line, a wrong one included, warns and leaves the lowest valid value, which may only lower the
    cap, as may a line with two readings (rounds_path_line). A wrong line alone is dropped with a warning. Raises
    OSError or UnicodeDecodeError."""
    found, unclear, warns, ds = {}, set(), [], devenv_state()
    head = f"WARNING: review-rounds line in {user}:"
    for line in section_body(user, "review-rounds"):
        readings = rounds_path_line(line)
        keys = [(written_key(path, ds), n) for path, n in readings]
        if not keys:
            continue
        if all(key is None for key, _ in keys):
            warns.append(f"{head} {readings[0][0][:60]!r} is not an absolute path (no ~, no ..); dropped")
            continue
        if len(keys) > 1 or keys[0][1] is None:
            warns.append(f"{head} not `<absolute path>: rounds <n>` with n from {ROUNDS_RANGE[0]} to "
                         f"{ROUNDS_RANGE[1]} ({line[:200]!r}); dropped"
                         f"{', but it may still lower a cap: it reads as two paths' if len(keys) > 1 else ''}")
        for key, n in keys:
            if key is not None:
                found.setdefault(key, []).append(n)
                if len(keys) > 1:
                    unclear.add(key)
    by_path = {}
    for key, values in found.items():
        if len(values) > 1:
            warns.append(f"{head} {len(values)} lines name the repository {key[:200]!r}; the lowest of their valid "
                         f"values and of `rounds:` is used")
        valid = [n for n in values if n is not None]
        if valid:
            by_path[key] = (min(valid), len(values) == 1 and key not in unclear)
    return by_path, warns


def rounds_cap(user, project, cwd=None, strict: bool = False) -> tuple[int, list[str]]:
    """(review round cap, warnings) from `## review-rounds`: ROUNDS_DEFAULT, then `rounds:` of the user layer file,
    then the user layer's line for the repository holding `cwd` (rounds_by_path; None: no such line is read), then
    `rounds:` of the project layer file, which may only lower the cap. A file that is None, missing or has the older
    name is skipped. A line for one repository in the project file is never read and warns: that file is in the
    repository the model edits. A file that cannot be read warns, or with `strict` raises OSError or
    UnicodeDecodeError."""
    cap, warns = ROUNDS_DEFAULT, []
    low, high = ROUNDS_RANGE
    for path, layer in ((user, "user"), (project, "project")):
        if path is None or not Path(path).is_file() or Path(path).name != NEW_NAME:
            continue
        try:
            found = section_lines(path, "review-rounds")
            lines = section_body(path, "review-rounds") if cwd is not None and layer == "project" else []
            by_path, dropped = rounds_by_path(path) if cwd is not None and layer == "user" else ({}, [])
        except (OSError, UnicodeDecodeError):
            if strict:
                raise
            warns.append(f"WARNING: rules file unreadable: {path}")
            continue
        for key, raw, _ in found:
            if key != "rounds":
                continue
            head = f"WARNING: review-rounds rounds in {path}:"
            if not re.fullmatch(r"[0-9]+", raw) or not low <= int(raw) <= high:
                warns.append(f"{head} not an integer from {low} to {high} ({raw!r}); keeping {cap}")
            elif layer == "project" and int(raw) > cap:
                warns.append(f"{head} the project layer can only lower it ({raw} > {cap}); keeping {cap}")
            else:
                cap = int(raw)
        warns += dropped
        if by_path:
            n, may_raise = by_path.get(repository_key(cwd), (cap, True))
            cap = n if may_raise else min(n, cap)
        warns += [f"WARNING: review-rounds line in {path}: a cap for one repository is read from the user layer only "
                  f"({line[:200]!r}); not read" for line in lines if rounds_path_line(line)]
    return cap, warns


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
NO_ANSWER = "git did not answer"  # starts local_is_own's reason when git answers nothing: no edit of the file helps


def git(cwd: Path, *args: str, timeout: float | None = None, env=None, stdin: bytes | None = None) -> tuple[int, str]:
    """(exit code, stripped stdout); exit 127 when git cannot be run, 124 when it ran past `timeout` seconds. `stdin`
    goes to git byte for byte (text would change the line ends on Windows)."""
    try:
        proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, timeout=timeout, env=env,
                              input=stdin)
    except subprocess.TimeoutExpired:
        return 124, ""
    except OSError:
        return 127, ""
    return proc.returncode, (proc.stdout or b"").decode("utf-8", "replace").replace("\r\n", "\n").strip()


def git_silence(code) -> str | None:
    """Why git gave no answer where `code` is git()'s own (124, 127), or None for an exit code of git."""
    return {124: f"timed out after {CHECK_IGNORE_SECONDS} s", 127: "git could not be started"}.get(code)


def local_is_own(path, why: list | None = None) -> bool:
    """True when the project layer file `path` (`<folder>/.claude/<name>`) is the user's own and not one a repository
    brought: no `.git` in its `.claude` folder, in `<folder>` or above it (git is not asked), or a `.git` in
    `<folder>` and none in its `.claude` folder, no link, a name git does not track in any case, and content the
    repository does not hold (a file a clone brought stays when only the index drops it), as it is or with LF for
    CRLF. False for everything else, an answer git does not give included; `why`, a list, then receives the reason.
    One answer and no tuple: a tuple is always true. git runs no program of the repository's configuration here (no
    fsmonitor, no filter, no fetch of a missing object where git knows GIT_NO_LAZY_FETCH) and gets no GIT_*
    variable, which can name another index or repository."""
    path = Path(path)
    claude, folder = path.parent, path.parent.parent.resolve()
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env["GIT_NO_LAZY_FETCH"] = "1"

    def ask(*args, **more):
        return git(folder, "-c", "core.fsmonitor=false", *args, timeout=CHECK_IGNORE_SECONDS, env=env, **more)

    def silent(code, *args, note="", hint=""):
        shown = " ".join(shlex.quote(str(a)) for a in (folder, "-c", "core.fsmonitor=false", *args))
        return (f"{NO_ANSWER} ({git_silence(code) or code}){note}; run git -C {shown} to see why (the check runs it "
                f"without your GIT_* variables and with GIT_NO_LAZY_FETCH=1){hint}")

    def reason():
        nearest = next((p for p in (claude, folder, *folder.parents)
                        if (p / ".git").exists() or (p / ".git").is_symlink()), None)
        if nearest is None:
            return None
        if nearest != folder:  # git may take such a folder for a repository of its own, by files the outer one tracks
            return f"the nearest .git is in {nearest} and not beside its .claude folder"
        if claude.is_symlink() or path.is_symlink():
            return "it or its .claude folder is a link inside a git repository"
        args = ("ls-files", "--", f":(top,icase).claude/{path.name}")
        code, found = ask(*args)
        if code != 0:
            return silent(code, *args)
        if found:
            return "git tracks it"
        try:
            data = path.read_bytes()
        except OSError as exc:
            return f"it cannot be read ({type(exc).__name__})"
        unanswered = None
        for content in dict.fromkeys((data, data.replace(b"\r\n", b"\n"))):
            note = "" if content == data else " for its content with LF line ends"
            code, name = ask("hash-object", "--no-filters", "--stdin", stdin=content)
            if code != 0:
                unanswered = unanswered or silent(code, "hash-object", "--no-filters", path, note=note,
                                                  hint=" (this command reads the file as it is)" if note else "")
                continue
            code, _ = ask("cat-file", "-e", name)
            if code == 0:
                return "the repository holds a file with the same content"
            if code != 1:  # 1 is git's answer that it has no such object
                unanswered = unanswered or silent(code, "cat-file", "-e", name, note=note)
        return unanswered

    found = reason()
    if found and why is not None:
        why.append(found)
    return found is None


def same_file(path, other) -> bool:
    """True when both name one file on disk (a link or another path to it); False when one is missing."""
    try:
        return path is not None and other is not None and Path(path).samefile(other)
    except OSError:
        return False


def ignore_state(path: Path | None, timeout: float | None = CHECK_IGNORE_SECONDS) -> tuple[str, str]:
    """(IGNORED | NOT_IGNORED | NOT_APPLICABLE, evidence) for a project rules file. Not applicable when
    there is no file, it is not inside a git work tree or git does not answer. A tracked file is not ignored
    (git publishes it whatever .gitignore says)."""
    if path is None or not Path(path).is_file():
        return NOT_APPLICABLE, "no project rules file"
    path = Path(path)
    code, inside = git(path.parent, "rev-parse", "--is-inside-work-tree", timeout=timeout)
    if git_silence(code):
        return NOT_APPLICABLE, f"{NO_ANSWER} ({git_silence(code)})"
    if code != 0 or inside != "true":
        return NOT_APPLICABLE, f"not a git repository ({path.parent})"
    # git reads every .gitignore on the way; one that is a FIFO would hold it (and init-project, doctor) forever
    code, out = git(path.parent, "check-ignore", "-v", "--", path.name, timeout=CHECK_IGNORE_SECONDS)
    if code == 0:
        return IGNORED, out
    if code == 1:
        return NOT_IGNORED, f"{path} is not ignored"
    if git_silence(code):
        return NOT_APPLICABLE, f"{NO_ANSWER} ({git_silence(code)})"
    return NOT_APPLICABLE, f"git check-ignore exited {code}"


def git_layers(cwd: Path, timeout: float | None = None):
    """(toplevel, main worktree or None) for cwd, or (None, None) outside git."""
    code, out = git(cwd, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir", "--git-common-dir",
                    timeout=timeout)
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
    both the base folder and the project file are the main worktree's, even from a linked one. The tracked project
    file is always the main worktree's, and none outside git."""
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
    tracked = tracked_file(top, main_tree) if git_ok else None
    values, vw = paths([user, project], issues, tracked)
    warns = uw + pw + vw
    hidden = hidden_note("paths", project, tracked)
    warns += [f"WARNING: paths: {hidden}"] if hidden else []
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


# --- points --------------------------------------------------------------------------------------------
# The fixed reason of an `invalid:` row: the point's own command names the file and the line.
INVALID_REASONS = {"paths": "paths --strict stops on this project; run it for the reason",
                   "second-judgment": "second-judgment stops on this project; run it for the reason",
                   "grade-gates": "the order check fails on this section; dispatch order names the line",
                   "live-gate": "the order check fails on this section; dispatch order names the line",
                   "lanes": "lanes-for stops on this project; run it for the reason"}
READER_FAILED = "invalid: reader failed"  # a reader that raised: only its row says so
SKILL_ONLY_IDS = tuple(i for i in HANDOFF_IDS + CYCLE_IDS if i not in ("review-rounds", "dispatch-check", "lane-ledger"))
PROJECT_ONLY_IDS = ("second-judgment", "grade-gates", "live-gate", "lanes")
USER_ONLY_SECTIONS = ("context-guard", "lean-full-keywords", "doctor-settings", "project-off", "cross-critic",
                      "cross-verify", "live-install")
# Readers that skip a layer file with the older name (the skill text, `doctor-settings` and the project-only points,
# which refuse the section there, read either name).
NEW_NAME_ONLY = ("review-rounds", "dispatch-check", "lane-ledger", "lean-limits", "paths", "worker-rules", "priority",
                 "premise")
# Each point's reference consumer (the command or gate that reads and judges it) and the project file it reads, which
# `points` picks the same way: "tree" is project_file(top, main worktree), the worktree's file and else the main
# worktree's; "main" is the main worktree's file only (the order check reads the toplevel describe_paths gives with
# main_worktree).
READ_BY = {**{sid: ("the handoff skills, through handoff_state.py", "tree") for sid in HANDOFF_IDS},
           **{sid: ("the cycle skill", "tree") for sid in CYCLE_IDS},
           "review-rounds": ("review record (review_rounds.py)", "tree"),
           "dispatch-check": ("the Agent gate", "tree"),
           "naming": ("the cycle skill and the Agent gate (description: required)", "tree"),
           "lane-ledger": ("the lane ledger (lane_ledger.py)", "tree"),
           "lean-limits": ("the lean hooks", "tree"),
           "paths": ("paths", "tree"),
           "worker-rules": ("the SubagentStart hook", "tree"),
           "priority": ("priority", "tree"),
           "premise": ("dispatch order (the premise check)", "main"),
           "second-judgment": ("second-judgment", "tree"),
           "grade-gates": ("dispatch order (the grade proposal)", "main"),
           "live-gate": ("dispatch order (the live row)", "main"),
           "lanes": ("lanes-for", "tree")}
POINTS_SET_LINE = "set: the layer holds a section for the point and the point reads that layer; not that its lines apply"
POINTS_BOTH_FILES = ("project file: this worktree's; the main worktree holds one too, read where a line says "
                     "(read from the main worktree)")
# In a linked worktree that holds only an older-name file, `pick` takes the main worktree's newer-name file instead.
POINTS_MAIN_FILE = "project file: the main worktree's; this worktree holds one too, under the older name"
MAIN_NOTE = "(read from the main worktree)"
TRACKED_MARK = ", tracked: "  # added inside the `project:` cell of TRACKED_IDS (tracked_mark)
UNREADABLE = "unreadable"  # a layer whose mark cannot be read: its row counts in `points: <n> invalid`
TABLE_FAILED = "init-project: the points table could not be printed"


def set_lines(n: int) -> str:
    return f"set ({n} line{'' if n == 1 else 's'})"


def present(path, ids) -> set:
    """The ids of `ids` that head a section of `path` (None or a missing file: none). Raises OSError or
    UnicodeDecodeError for a file it cannot read."""
    if path is None or not Path(path).is_file():
        return set()
    return {sid for sid in (section_id(title, ids) for title, _ in sections(path)) if sid is not None}


def section_body(path, section, fenced_too: bool = False) -> list[str]:
    """The stripped non-blank lines of the `## <section>` sections of `path`, fenced lines left out unless
    `fenced_too` (None or a missing file: none). Raises OSError or UnicodeDecodeError."""
    if path is None or not Path(path).is_file():
        return []
    return [ln.strip() for title, body in sections(path) if section_id(title, (section,)) is not None
            for ln, fenced in unfenced(body) if ln.strip() and (fenced_too or not fenced)]


def point_layers(folder: Path, home: Path | None) -> dict:
    """The files `points` reads for the project holding `folder`: the user layer file, the project file each kind of
    consumer reads ("tree", "main"), whether `folder` is in a linked worktree, the head line that says which
    worktree's file the "tree" readers picked when that worktree and the main worktree each hold one (else None), and
    the tracked project file (tracked_file; None outside git)."""
    folder = Path(folder).resolve()
    top, main_tree = git_layers(folder)
    main_top = (main_tree or top) if top else folder
    tree, _ = project_file(top, main_tree) if top else project_file(folder)
    main = project_file(main_top)[0]
    linked = bool(top and main_tree is not None and main_tree != top)
    both = linked and project_file(top)[0] is not None and main is not None
    tree_in_main = tree is not None and Path(tree).parent.parent == Path(main_top)
    return {"folder": folder, "home": home, "top": top, "main_top": main_top, "user": user_file(home)[0],
            "tree": tree, "main": main, "linked": linked, "tracked": tracked_file(top, main_tree) if top else None,
            "head": (POINTS_MAIN_FILE if tree_in_main else POINTS_BOTH_FILES) if both else None}


def project_off_read(user) -> bool:
    """True when worker_rule_layers finds a `project: off` line in the user layer's `## worker-rules`, fenced lines
    included as it reads them; a user file it cannot read leaves the project layer read, as there."""
    try:
        return any(PROJECT_OFF.fullmatch(ln) for ln in section_body(new_only(user), "worker-rules", fenced_too=True))
    except (OSError, UnicodeDecodeError):
        return False


def reads(sid: str, path, layer: str, other=None) -> bool:
    """True when point `sid` reads the layer file `path` (`layer` "user" or "project"); `other` is the other layer's
    file, for the two readers that skip a layer by what the other holds: worker_rule_layers skips the project layer
    after a `project: off` line in the user layer, and priority answers from a project section without opening the
    user file."""
    if layer == "user" and sid in PROJECT_ONLY_IDS:
        return False
    if (sid in NEW_NAME_ONLY or (layer == "project" and sid in CYCLE_IDS)) and Path(path).name != NEW_NAME:
        return False
    if sid == "worker-rules" and layer == "project":
        return not project_off_read(other)
    if sid == "priority" and layer == "user":
        return priority(None, other)[0] != "project"
    return True


def mark(sid: str, path, layer: str, other=None) -> str:
    """`none`, `set` or `set (not read here)`: whether the layer file holds a `## <sid>` section and the point reads
    that layer (reads). Set never says the section's lines were applied."""
    if sid not in present(path, (sid,)):
        return "none"
    return "set" if reads(sid, path, layer, other) else "set (not read here)"


def read_lines(ctx: dict, sid: str, project) -> int | None:
    """The non-blank lines the reader takes from the `## <sid>` sections in the layers the point reads, or None when no
    such layer holds the section: lines outside fences, except for worker_rule_layers, which keeps fenced text and
    drops the user layer's `project: off` switch."""
    found = []
    for path, layer, other in ((ctx["user"], "user", project), (project, "project", ctx["user"])):
        if mark(sid, path, layer, other) != "set":
            continue
        if sid == "worker-rules":
            found.append([ln for ln in section_body(path, sid, fenced_too=True)
                          if not (layer == "user" and PROJECT_OFF.fullmatch(ln))])
        else:
            found.append(section_body(path, sid))
    if tracked_mark(sid, ctx["tracked"], project) == TRACKED_MARK + "set":
        found.append(section_body(ctx["tracked"], sid))
    return sum(len(lines) for lines in found) if found else None


def tracked_mark(sid: str, tracked, project) -> str:
    """What the `project:` cell of point `sid` adds for the tracked project file: nothing unless the point is one of
    TRACKED_IDS and the tracked file holds its section, else `, tracked: set` when the reader takes it (the project
    file `project` holds no such section, project_source) or `, tracked: set (not read here)`."""
    if sid not in TRACKED_IDS or sid not in present(tracked, (sid,)):
        return ""
    return TRACKED_MARK + ("set" if project_source(sid, project, tracked) == tracked else "set (not read here)")


def tracked_outside(tracked) -> str | None:
    """The `points` head line for the sections of the tracked project file outside TRACKED_IDS, or None."""
    if tracked is None:
        return None
    try:
        n = sum(1 for title, _ in sections(tracked) if section_id(title, TRACKED_IDS) is None)
    except (OSError, UnicodeDecodeError):
        return None  # the rows that read the file say it is unreadable
    return (f"tracked file .claude/{TRACKED_NAME}: {n} section{'' if n == 1 else 's'} not read from this file; only "
            f"{', '.join(TRACKED_IDS[:-1])} and {TRACKED_IDS[-1]} are read there") if n else None


def new_only(path):
    return path if path is not None and Path(path).name == NEW_NAME else None


def point_value(sid: str, ctx: dict) -> str:
    """The answer the reader of point `sid` gives for the files of `ctx` (point_layers), as `points` shows it. Raises
    whatever the reader raises."""
    user = ctx["user"]
    project = ctx[READ_BY[sid][1]]
    if sid == "review-rounds":  # this repository's value only: another one's path is never shown
        return f"rounds {rounds_cap(user, project, ctx['folder'], strict=True)[0]}"
    if sid == "lane-ledger":
        values = lane_ledger(user, project)[0]
        return ", ".join(f"{k} {values[k]}" for k in LANE_LEDGER_RANGES)
    if sid == "lean-limits":
        values = limits([user, project])[0]
        return ", ".join(f"{k} {values[k]}" for k in DEFAULT_LIMITS)
    if sid == "paths":
        if describe_paths(ctx["folder"], ctx["home"])["issues"]:  # what `paths --strict` stops on
            return f"invalid: {INVALID_REASONS[sid]}"
    elif sid == "priority":
        layer, classes, _ = priority(user, project)
        return NOT_SET if layer is None else f"{len(classes)} class{'' if len(classes) == 1 else 'es'} ({layer})"
    elif sid == "second-judgment":
        lane, layer, _, problem = second_judgment_here(ctx["folder"], ctx["home"])
        return f"invalid: {INVALID_REASONS[sid]}" if problem is not None else f"{lane} ({layer})"
    elif sid in ("grade-gates", "live-gate"):
        if (grade_gates if sid == "grade-gates" else live_gates)(user, project, ctx["tracked"])[2]:
            return f"invalid: {INVALID_REASONS[sid]}"
    elif sid == "lanes":
        rows, _, problem = lanes(ctx["folder"], ctx["home"])
        if problem is not None:
            return f"invalid: {INVALID_REASONS[sid]}"
        return ", ".join(f"{key} {kind} ({layer})" for key, kind, _, _, layer in rows)
    elif sid == "naming" and naming(user, project)[0]:  # the Agent gate's one key; other lines are the skill's text
        return f"{NAMING_KEY} {NAMING_REQUIRED} (project)"
    # a point that can hold a path, a command or free text: the lines of the sections it reads
    n = read_lines(ctx, sid, project)
    return NOT_SET if n is None else set_lines(n)


def user_only_value(name: str, ctx: dict) -> str:
    """The answer of the user layer's own row `name`. Raises whatever the reader raises."""
    unew = new_only(ctx["user"])
    if name == "context-guard":
        return ", ".join(f"{k} {'automatic' if v is None else str(v).lower()}" for k, v in context_guard(unew)[0].items())
    if name == "project-off":  # this repository's devices only: another one's path is never shown
        return ", ".join(sorted(project_off_here(unew, ctx["folder"])[0])) or "none"
    if name == "lane-ledger (off)":
        return str(lane_ledger(unew, None)[0]["off"]).lower()
    if name == "worker-rules (project: off)":  # raises on a file it cannot read, unlike project_off_read
        return str(any(PROJECT_OFF.fullmatch(ln) for ln in section_body(unew, "worker-rules", fenced_too=True))).lower()
    path = ctx["user"] if name == "doctor-settings" else unew  # the doctor reads either name
    if name not in present(path, (name,)):
        return NOT_SET
    if name == "live-install":  # its reader refuses every move of the clone until the line is right
        problem = live_install(devenv_state().regular_text(path))[2]
        if problem:
            return f"invalid: {problem}"
    shown = set_lines(len(section_body(path, name)))
    return shown + (", defaults off" if name == "lean-full-keywords" and not lean_full_keywords(unew)[1] else "")


def user_only_held(name: str, project) -> bool:
    """True when the project file holds what row `name` reads from the user layer only."""
    if name == "lane-ledger (off)":
        return project is not None and Path(project).is_file() and any(
            key == "off" for key, _, _ in section_lines(project, "lane-ledger"))
    if name == "worker-rules (project: off)":
        return any(PROJECT_OFF.fullmatch(ln) for ln in section_body(project, "worker-rules", fenced_too=True))
    return name in present(project, (name,))


def points(folder: Path, home: Path | None = None) -> tuple[list[tuple], list[str]]:
    """([(name, value, project mark, user mark, phrase, note)], head lines) for the project holding `folder`: one row
    per override point in KNOWN_SECTIONS order, then one per USER_ONLY_POINTS row. The value is the answer the point's
    reader gives (with the layer it names, for a reader that names one); a point whose own command stops shows
    `invalid: <reason>`, and anything that can hold a path, a command or free text (the points only the skill text
    reads included) shows only `set (n lines)`. The marks say, for each layer, whether it holds a section for the point
    and whether the point reads that layer (mark); they never say which layer's value applied. For TRACKED_IDS the
    `project:` cell also marks the tracked project file when it holds the section (tracked_mark), and a head line counts
    its sections that are not read (tracked_outside). The project file is the
    one the point's reference consumer reads (READ_BY); in a linked worktree where both worktrees hold one, a head line
    names the file the worktree's readers picked, and when that is this worktree's, a row read from the main
    worktree's says MAIN_NOTE. Each row and each mark is read on its own: a reader that raises gives READER_FAILED on
    its row only, a layer that cannot be read UNREADABLE on its side only. Reads only."""
    try:
        ctx = point_layers(folder, home)
    except Exception:  # every row then says its reader failed
        ctx = None

    def guarded(read, failed):
        try:
            return read()
        except Exception:
            return failed

    out = []
    for sid in KNOWN_SECTIONS:
        value = guarded(lambda: point_value(sid, ctx), READER_FAILED)
        project = guarded(lambda: ctx[READ_BY[sid][1]], None)
        # each layer's mark on its own: a layer that cannot be read leaves the other's mark as it is
        pmark = guarded(lambda: mark(sid, project, "project", ctx["user"])
                        + tracked_mark(sid, ctx["tracked"], project), UNREADABLE)
        umark = guarded(lambda: mark(sid, ctx["user"], "user", project), UNREADABLE)
        # a row read from the main worktree while the head line names this worktree's file
        note = guarded(lambda: MAIN_NOTE if ctx["head"] == POINTS_BOTH_FILES and project is not None
                       and Path(project).parent.parent == Path(ctx["main_top"]) else "", "")
        out.append((sid, value, f"project: {pmark}", f"user: {umark}", LEFT_ALONE[sid], note))
    for name, phrase in USER_ONLY_POINTS:
        value = guarded(lambda: user_only_value(name, ctx), READER_FAILED)
        held = guarded(lambda: "set (not read here)" if user_only_held(name, ctx["tree"]) else "none", UNREADABLE)
        out.append((name, value, f"project: {held}", "user-only", phrase, ""))
    head = [ctx["head"]] if ctx is not None and ctx["head"] else []
    outside = guarded(lambda: tracked_outside(ctx["tracked"]), None)
    return out, head + ([outside] if outside else [])


def point_lines(folder: Path, home: Path | None = None) -> list[str]:
    """The `points` output: POINTS_HEADER, POINTS_SET_LINE, the head lines, one
    `name · value · project mark · user mark · phrase[ · note]` line per row, then `points: <n> invalid` (n 0 too, so a
    cut output shows)."""
    rows, head = points(folder, home)
    lines = [POINTS_HEADER, POINTS_SET_LINE] + head + [" · ".join(part for part in row if part) for row in rows]
    bad = sum(1 for row in rows
              if row[1].startswith("invalid: ") or any(m.endswith(": " + UNREADABLE) for m in row[2:4]))
    return lines + [f"points: {bad} invalid"]


def expand(raw: str) -> Path | None:
    """`raw` with a leading `~` expanded, or None when it cannot be (`~name` of no user)."""
    try:
        return Path(raw).expanduser()
    except RuntimeError:
        return None


def points_command(args: list[str]) -> int:
    usage = "usage: rules_layer.py points <dir> [--home <dir>]\n"
    home = None
    if len(args) == 3 and args[1] == "--home":
        home = expand(args[2])
        if home is None:
            sys.stderr.write(f"rules_layer: {args[2]} cannot be expanded (no such user)\n")
            return EXIT_USAGE
    elif len(args) != 1:
        sys.stderr.write(usage)
        return EXIT_USAGE
    folder = expand(args[0])
    if folder is None or not folder.is_dir():
        sys.stderr.write(f"rules_layer: not a folder: {args[0]}\n")
        return EXIT_USAGE
    sys.stdout.write("".join(ln + "\n" for ln in point_lines(folder, home)))
    return 0


# --- init-project --------------------------------------------------------------------------------------
def append_line(gitignore: Path, line: str) -> None:
    try:
        old = devenv_state().regular_bytes(gitignore)  # a FIFO raises OSError instead of blocking
    except FileNotFoundError:
        old = b""
    with gitignore.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(("\n" if old and not old.endswith(b"\n") else "") + line + "\n")


def init_project(top: Path, append_gitignore: bool = False, home: Path | None = None) -> tuple[int, list[str]]:
    """(exit code, output lines) of `init-project`: create_project_file, then, on every exit-0 path, the `points` table
    of the project (point_lines; `home` replaces the user layer's home). A table that cannot be made leaves the lines
    and the exit code as they were and prints TABLE_FAILED on stderr; write_init_lines does the same for a table the
    output cannot take."""
    code, lines = create_project_file(top, append_gitignore)
    if code != 0:
        return code, lines
    try:
        return code, lines + point_lines(Path(top).expanduser(), home)
    except Exception:  # the file is made and the .gitignore step done: the table is only shown
        sys.stderr.write(TABLE_FAILED + "\n")
        return code, lines


def write_init_lines(lines: list[str], out=None) -> None:
    """Writes init_project's lines to `out` (stdout): the lines before the table one by one, as they were written before
    the table existed, then the table (from POINTS_HEADER on) in one write, so an output whose encoding cannot take a
    character of it takes none of it and stderr gets TABLE_FAILED once. Both callers (this script and the doctor) use
    it."""
    out = sys.stdout if out is None else out
    cut = lines.index(POINTS_HEADER) if POINTS_HEADER in lines else len(lines)
    for ln in lines[:cut]:
        out.write(ln + "\n")
    if cut < len(lines):
        try:
            out.write("".join(ln + "\n" for ln in lines[cut:]))
        except UnicodeEncodeError:
            sys.stderr.write(TABLE_FAILED + "\n")


def create_project_file(top: Path, append_gitignore: bool = False) -> tuple[int, list[str]]:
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
    if args[:1] == ["points"]:
        return points_command(args[1:])
    append = "--append-gitignore" in args
    args = [a for a in args if a != "--append-gitignore"]
    home = None
    if "--home" in args:
        i = args.index("--home")
        if i + 1 < len(args) and expand(args[i + 1]) is None:
            sys.stderr.write(f"rules_layer: {args[i + 1]} cannot be expanded (no such user)\n")
            return EXIT_USAGE
        home = expand(args[i + 1]) if i + 1 < len(args) else None
        args = args[:i] + args[i + 2:] if home is not None else []
    if len(args) != 2 or args[0] != "init-project":
        sys.stderr.write("usage: rules_layer.py init-project <top> [--append-gitignore] [--home <dir>]\n")
        return EXIT_USAGE
    code, lines = init_project(Path(args[1]), append_gitignore=append, home=home)
    write_init_lines(lines, sys.stderr if code == EXIT_USAGE else sys.stdout)
    return code


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("rules_layer.py", main) if usage_log else main())
