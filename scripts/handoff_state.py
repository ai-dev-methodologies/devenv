#!/usr/bin/env python3
"""One command shared by the /handoff · /resume-handoff pair.

Both commands start with the same bounded state block, so what /handoff writes into
`Session State` and what /resume-handoff compares against come from one source.

Usage:
  python3 ~/.claude/scripts/handoff_state.py <cwd>
      /handoff Step 0+2: state block (user rules file, toplevel, linked worktree, project key,
      handoff folder, previous handoff, history file, project rules file, branch, head, upstream ahead/behind,
      status summary + status file, lockfile-changed, diffstat).
  python3 ~/.claude/scripts/handoff_state.py <cwd> --resume [<arg> ...] [--after-all]
      /resume-handoff Step 0+1: the same state block (without previous handoff, history file and
      diffstat), then a `continue:` line, the handoff file resolved from <arg> (path | YYYY-MM-DD |
      slug | nothing = newest), its age, whether its recorded branch matches the current branch,
      how many commits and files changed since its recorded HEAD, one `live subagent:` line per
      Live subagents item, and the checker result.
  python3 ~/.claude/scripts/handoff_state.py <cwd> --append-history
      /handoff history step: reads `<YYYY-MM-DD> · <key> · <what ended> · <result or evidence path>` lines
      from stdin and appends them to the `history file:` of the project key; a key already in the file, or
      repeated in the input, is skipped. A malformed line (not four ` · ` fields, date not YYYY-MM-DD, empty
      key) writes nothing: exit 2 and `line N: <reason>` on stderr. Last stdout line:
      `history: appended N · skipped M · <path>`. While the handoff folder is refused (below) it writes nothing:
      exit 2 and `history: handoff folder refused (<reason>); nothing written` on stderr.
  python3 ~/.claude/scripts/handoff_state.py <cwd> --carry <handoff file>
      /handoff compaction, keeping half: the file must be a regular file inside the sessions/ folder of the project's
      handoff folder while its state is ok, or inside ~/.claude/handoffs/ (links followed). While the handoff folder is
      refused it writes nothing at all: exit 2 and `carry: handoff folder refused (<reason>); nothing written`.
      Reads the items (`- ` lines; indented lines under one are the rest of it, joined with one space) of the
      `## What Did NOT Work` and `## Discarded Hypotheses` sections, up to the next `## ` or `---` line. Any other line
      in a section that has items (a sentence, a lone indented line, a CR) is an exit 2 with `line N`. Each item
      without a pointer (the ` · L<n>` ending is one only in a section that has a History line) goes whole to the
      project's history file as one line
      `<YYYY-MM-DD> · <kind>-<8 hex of sha1 of the item text> · <kind> · <item text>` (kind `did-not-work` or `discarded`;
      the last field runs to the end of the line and may hold ` · `), unless a valid line with that key and text is
      there already: a line is valid when its date, key, kind and the key's hash of its last field all agree; any
      other line is ignored. A key with a valid line of another text is an exit 2. A secret-like value anywhere in the
      file, or a checker that cannot be loaded, is an exit 2 before anything is written. Then the history file is read
      again and each stored item ends in ` · L<n>`, its line number there (lines split on newline bytes), and the first
      item of the section is preceded by one `History: <history file> · <N> entries` line (N = items in the section).
      The history file is written first and the handoff file last, by a temporary file in its folder; if any step
      fails nothing in the handoff file changed. A History line naming the project's older history file under
      ~/.claude/handoffs/history/ names the same file while that file's bytes start the history file (its copy, below).
      Run it again on the same file and nothing changes. Last stdout line:
      `carry: did-not-work new=<a> kept=<b> stored=<c> ignored=<d> · discarded new=… · <history file>` (new = items
      without a pointer, kept = items with one, stored = lines added, ignored = unusable history lines of a key of
      this file). Exit 0, or 2 with `carry: <reason>` on stderr.
      With `**Continues:** <previous handoff>` in the head (found as the checker finds it; the previous file is only
      read) the items of its two sections without a pointer, and the `Constraints` and `Changes` entries of its
      `## Goal (carried)` (read as the checker reads them; kind `constraint` or `change`), are stored the same way,
      once (a previous handoff of the old format is converted this way); so is each other line of its two sections
      that is not blank, a none word or its History line, as it is, with the kind of its section. None of them is written back into this
      file: each section holds its History line and this file's items, and a section without items of this file
      becomes its History line with `0 entries`. A pointer counts only when its history line holds the item whole
      or shortened, else exit 2 with `pointer does not match`. Exit 2 also for a previous handoff that is outside
      the handoffs folder, is not UTF-8 text, is this file, names another history file, has items in a section this
      file lacks or has a secret-like value in its two sections or its Goal (carried), and for a section head that
      comes twice in either file (also without a previous handoff). The last stdout line then has
      ` · chain taken=<a> merged=<c>` (a = items by key, c = repeats merged), then ` · constraint L<first>-L<last>`
      and ` · change L<first>-L<last>` for each kind that has entries (the lowest and the highest history line
      number of its entries), before the history file.

The project key is the main worktree of a linked worktree, else the toplevel, else (outside
git) the cwd. Without a path argument, only handoffs whose `**Toplevel:**` line (or, in older
files, the first path of `**Project:**`) equals the project key are candidates. A path argument
is used as given; when its project differs, `continue:` is forced to no.

An argument that is an existing file path is the selector as written, spaces included. The
other arguments are split on whitespace. `--continue`, `--c`, or a token that is exactly
CONTINUE_WORD, the legacy Korean continue word (surrounding punctuation and quotes removed), sets
`continue: yes`. Of the remaining words, the first date, path, or slug that names a handoff file is
the selector; the rest are reported on one `WARNING: ignored argument words:` line. The handoff
body is never evidence for `continue:`.

In the default mode, when CLAUDE_CODE_SESSION_ID is a UUID, `session id: <id>` and
`transcript: <path | none (not found)>` follow the state block (also outside git); the path is the
newest <CLAUDE_CONFIG_DIR>/projects/*/<id>.jsonl, or ~/.claude/projects/*/<id>.jsonl when that has none. Without the
variable there are no such lines.

In resume mode, when the chosen handoff's head carries `**Session:** <UUID>`, that session's transcript
is read again: the messages the user gave it after its baseline /handoff input (below) that the file's
`## After Handoff` section does not quote make `continue: no (unrecorded messages after handoff)`, unless
a continue argument is given (then `continue: yes (<token>)`; the resume handles them as the user's latest words).
A `project mismatch`, `handoff folder refused` or `newer handoff skipped` reason wins over it, even with a continue argument, and either way
`WARNING: N user message(s) after the last /handoff are not in the handoff file` and one indented
`「<message>」 (HH:MM:SSZ)` line per message (at most 5, then `… and N more`) follow the `handoff:` line.
When the transcript cannot be judged, `WARNING: after-handoff messages not checked: <reason>` takes that
place and `continue:` is unchanged. A file without the line, or with `none`, prints neither.

The same transcript gives the work the session did after its baseline /handoff input (the checker's
handoff_baseline: the last one a whole write of the file follows, by the session or a lane it dispatched, an Edit
or an append not counting; without one, the one before the first call naming the file's full path; without that
either, the last one, with `WARNING: after-handoff work: baseline not confirmed, last /handoff input used` when
there were two or more; so a later /handoff that wrote nothing does not move it; and its work_after_handoff:
returns, dispatches, writes, runners and schedules the file's Live fields and `## Work After Handoff` do not
record). Any such work makes `continue: no (unrecorded work after handoff)`, after the three
reasons above and unless a continue argument is given (then `continue: yes (<token>)`); `WARNING: N work item(s) after the last /handoff are not in the handoff file` and one indented
`<kind> <key> (HH:MM:SSZ)` line per item (a lane or runner as `<name> (<id>)`, the key cut to 120 characters, at
most 5 lines, then `… and N more`) follow the after-handoff message lines. When it cannot be judged,
`WARNING: after-handoff work not checked: <reason>` takes that place and `continue:` is unchanged; a reason equal
to the messages one is printed once, as the messages line. `--after-all` lists every message and work line
without `… and N more`; it is read with `--resume` wherever it stands, and without `--resume` it is a usage error.

That transcript also gives the BEFORE block, printed after those lines and before `handoff age:`:
`before handoff: N user message(s)` and one indented `「<message>」 (HH:MM:SSZ)` line per message the user gave
right before the baseline /handoff input (the last 5, plus the input's arguments; at most 6). A
`WARNING: N user message(s) before the last /handoff are not in the handoff file` follows when the file's
`## Before Handoff` does not record them all. The block is display only: `continue:` stays what the after-handoff
messages decide, and a checker without these functions prints `checker unavailable` in the not-checked WARNING.
In the default mode the run record's `handoff` field is the `previous handoff:` path.

In the default mode, when a budget script exists (context_budget.py next to this file, else the older
install's ~/.claude/scripts/context_budget.py), its `--line` output is
printed as `context-budget: <first line, cut to 200 chars>`. Exit 0 and 2 both count as output
(2 means over budget); any other exit code or empty output prints a `WARNING: context-budget ...`
line instead. The exit code of this script never changes. No file, no line, no warning.

`handoff folder:` follows `project key:` in both modes (devenv_state.handoff_place). In a git repository the handoff
folder is the fixed folder <main worktree>/.devenv-handoff/ (sessions/ for the handoff files, history.md, results/;
in a bare repository's layout, which has no main worktree, the folder of the worktree itself, whose toplevel is then
the project key),
and git must ignore it: `handoff folder: <folder> (ok)` and `handoff file folder: <folder>/sessions`, or
`handoff folder: <folder> (refused: <reason>)` (not ignored, tracked files, unsafe link, main worktree not found,
git check failed, not the fixed place) with one fixing line for `not ignored` and `tracked files`; the script never
adds the ignore line itself. Outside git (no .git in the cwd or above it) it is
`handoff folder: ~/.claude/handoffs (home: not a git repository)` and `handoff file folder:` names the same folder,
as before. Candidates are the files of ~/.claude/handoffs/ and, unless the state is home, of the project's sessions/
folder (older files are not moved). In resume mode a chosen file inside the sessions/ folder of a refused handoff
folder makes `continue: no (handoff folder refused: <reason>)`, even with `--c`, after `project mismatch` and before
`newer handoff skipped`.

`previous handoff:` is the newest handoff of the project key (a candidate for the new file's
`**Continues:**`). `history file:` is the project's append-only record of closed items, history.md of the handoff
folder (outside git ~/.claude/handoffs/history/<project folder>-<sha1(project key)[:8]>.md, as before), printed with
`(exists)` or `(new)` so the model knows whether to create it or append to it. When it does not exist and the older
file ~/.claude/handoffs/history/<project folder>-<sha1(project key)[:8]>.md does, a
`history file (older place): <path> (exists; copied to the new place on the first history write)` line follows: the
first `--append-history` or `--carry` copies it byte for byte (it stays as it was), so older line numbers hold.

`head:` is the short sha of HEAD, or none. In resume mode, when the chosen handoff records a
`- **HEAD:**` commit that exists in this repository, `since handoff: <N> commits · <M> files changed`
follows (N of 10 or more adds a WARNING); an unknown commit prints `since handoff: unknown (commit not found)`.

The changed-file list is written to
~/.claude/handoffs/.state/<toplevel folder>-<sha1(toplevel)[:8]>.status.txt and never printed,
so a resume does not start by paying for a long listing.

`live subagent: <name> -> <state> (<reason>)` judges each Live subagents item from the newest copy of
<CLAUDE_CONFIG_DIR>/projects/*/*/subagents/agent-<id>.jsonl (or */subagents/; ~/.claude/projects when that folder has
none; or a `result` that is a .jsonl file),
reading only its last 256 KiB: a final stop_reason end_turn, stop_sequence, max_tokens or refusal is
`returned`; otherwise `running?` while the copy changed in the last 15 minutes, `lost` once `expected-by`
(an ISO time) has passed or it has been still for over 60 minutes, else `running? (idle)`. No copy is
`lost (no transcript)`; an id outside [A-Za-z0-9_.:-] is `unknown (id not usable)`. At most 5 lines.

In resume mode, a file as new as or newer than the chosen one (or, when none is chosen, any file) that
is empty, names no project (Toplevel and Project both missing or placeholders), is not valid UTF-8
while its head (read with errors="replace") names this project or none, or is this project's but has
no usable Exact Next Step is named on a `WARNING: newer handoff skipped (<reason>): <file name>` line
(reason `empty file` · `project unknown` · `not valid UTF-8` · `no usable Exact Next Step`), and
`continue:` becomes `no (newer handoff skipped)` even with `--c`. An undecodable file keeps its
`WARNING: unreadable handoff skipped:` line too. A path argument and files confirmed to belong to
another project are not affected. The checker's `WARNING: handoff file is … KiB` line is left out of
the resume excerpt (a resume cannot shrink the file); the checker's own run record keeps it.

In resume mode, after those lines and before `handoff age:`, the read plan of the chosen file: one
`read plan: <k>/<n> file=<path> offset=<o> limit=<l> (~<T> tokens, <section heading | head | long line>)` line per
range, then `read plan: <n> ranges, ~<T> tokens`, then one `WARNING: long line <n> (...)` line per line planned on
its own. /resume-handoff reads each range once, in order. Tokens are estimated (line_tokens): a Hangul syllable, kana,
Latin, Greek, Cyrillic or Arabic letter, punctuation or symbol up to U+2BFF is two tokens, any other non-ASCII
character four, two ASCII characters one (rounded up), and each line two more (its number and newline). Ranges cover the file
from line 1 to its end without gaps or overlaps; a range holds at most PLAN_TOKENS tokens, is cut at a `## ` heading
when the next section does not fit, else at a line. A line over 2000 characters that the checker warns about
(check_handoff.long_lines) or over PLAN_TOKENS tokens is a range of its own; a line over SPLIT_TOKENS tokens is cut
into pieces of at most PLAN_TOKENS tokens, written in order with one newline between them to
~/.claude/handoffs/.state/<handoff file name>.long.txt (replaced on each run; the pieces joined give the line's bytes),
and its ranges name that file instead; the handoff itself is never changed. The checker's
`WARNING: handoff line …` lines are left out of the excerpt, as the size WARNING is. When CLAUDE_CODE_SESSION_ID is a
UUID and the file is inside ~/.claude/handoffs/ or the sessions/ folder of an ok handoff folder the plan is also written to <state folder>/read-plan/<session id>.json (devenv_state.default_root(), read by
hook_read.py in a report turn): {"version", "session", "handoff", "files": {path: {"size", "mtime_ns"}}, "ranges":
[{"file", "offset", "limit"}], "rules": [the `user rules file:` and `rules file:` paths]}; otherwise nothing is
written and nothing is printed about it. Every resume first removes the session's older plan file, so a resume
that stores none (no handoff found, no plan made, a path outside both folders) leaves none.

Each kind of WARNING line is capped at 3 lines; the third then says how many more there were.
Every run appends one record to the run log (run_log.py next to this file).

Exit codes: 0 ok · 1 resume found no handoff for this project · 2 usage, Python older
than 3.9, or --carry / --append-history refused (a refused handoff folder among the reasons) · 3 checker missing
or crashed (a `WARNING: checker ...` line says which) · 4 internal
error (traceback tail on stderr).
A --resume or --carry run ends with one `read step: <path> offset=<o> limit=<l> (<title>)` line (or `(whole file)`) for
each section of a step file of the two handoff skills that its warnings need, none when they need none
(step_parts.py). The checker's own lines of this kind are left out of the excerpt.

Set HANDOFF_CHECKER to use a checker other than check_handoff.py next to this file.
"""
from __future__ import annotations

import contextlib
import errno
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import traceback
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date, datetime, timezone
from pathlib import Path

CHECK_CAP = 8
WARN_CAP = 3
STDERR_LINES = 20
STDERR_CHARS = 2000
BUDGET_TIMEOUT = 10
BUDGET_CHARS = 200
OLD_DAYS = 7
HOME = Path.home()
HANDOFF_DIR = HOME / ".claude" / "handoffs"
STATE_DIR = HANDOFF_DIR / ".state"
CHECKER = Path(__file__).with_name("check_handoff.py")
RULES_LAYER = Path(__file__).with_name("rules_layer.py")
BUDGET_SCRIPTS = (Path(__file__).with_name("context_budget.py"), HOME / ".claude" / "scripts" / "context_budget.py")
LOCKFILES = {
    "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb",
    "poetry.lock", "uv.lock", "Pipfile.lock", "Cargo.lock", "Gemfile.lock", "go.sum",
    "composer.lock", "gradle.lockfile",
}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHA_RE = re.compile(r"^[0-9a-fA-F]{4,40}$")
SINCE_WARN = 10
SUBAGENT_CAP = 5
RESUME_WARN_CAP = 3  # `WARNING:` lines for lost subagents that carry resume-from; the rest are counted on one line
TAIL_BYTES = 256 * 1024
ACTIVE_SECONDS = 15 * 60
STALE_SECONDS = 60 * 60
RETURNED_STOPS = ("end_turn", "stop_sequence", "max_tokens", "refusal")
NAME_ID_RE = re.compile(r"\(([^()]*)\)\s*$")
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")
LEAN_FILE = HOME / ".claude" / "state" / "lean-mode.json"
INTERNAL_ERROR = 4
CONTINUE_FLAGS = ("--continue", "--c")
CONTINUE_WORD = "계속"  # the Korean continue word users type; accepted input (CHANGELOG 2026.11.10-5)
TOKEN_PUNCT = ".,!?\"'「」"
DETACHED_RE = re.compile(r"^detached\s+([0-9a-f]{7,40})\b")
HEAD_FIELD_RE = re.compile(r"^\*\*([^*]+):\*\*\s*(.*)$")
OUTSIDE_WARNING = "WARNING: rules file section outside override points:"
UNREADABLE_WARNING = "WARNING: unreadable handoff skipped:"
SKIPPED_WARNING = "WARNING: newer handoff skipped"
SIZE_WARNING = "WARNING: handoff file is "
LONG_LINE_WARNING = "WARNING: handoff line "  # = check_handoff.LONG_LINE_WARNING; the plan carries these lines
READ_STEP = "read step: "  # = step_parts.PREFIX
PLAN_TOKENS = 20000  # one Read range, below the Read tool's 25,000-token output cap
SPLIT_TOKENS = 25000  # a line over this cannot be read in one Read: its pieces go to the long-line file
COMMON_TOKENS = 2  # estimated tokens of a Hangul syllable, kana, Latin, Greek, Cyrillic, Arabic letter or symbol (COMMON_RE); basis in CHANGELOG
OTHER_TOKENS = 4  # estimated tokens of any other non-ASCII character, the UTF-8 byte maximum; basis in CHANGELOG
ASCII_PER_TOKEN = 2  # ASCII characters per estimated token; basis in CHANGELOG
LINE_TOKENS = 2  # estimated tokens one line adds (its number and newline); basis in CHANGELOG
READ_PLAN = "read-plan"  # folder under the state folder; hook_read.py reads the same name
LONG_SUFFIX = ".long.txt"
COMMON_RE = re.compile("[\u0080-\u024f\u0370-\u06ff\u2000-\u2bff\u3000-\u30ff\u31f0-\u31ff\uac00-\ud7a3]")
SESSION_ID = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")  # = run_log.SESSION_ID
NOT_READ = "(not read)"
UNRECORDED = "no (unrecorded messages after handoff)"
NOT_CHECKED_WARNING = "WARNING: after-handoff messages not checked:"
UNRECORDED_WORK = "no (unrecorded work after handoff)"
WORK_NOT_CHECKED_WARNING = "WARNING: after-handoff work not checked:"
WORK_KEY_CHARS = 120  # a shown work key is cut here; the checker's own lines are not cut
AFTER_ALL = "--after-all"  # resume: every after-handoff message and work line, no `… and N more`
BEFORE_SHOWN = 6  # the 5 messages before the last /handoff input plus its arguments
WORKTREE_TOTAL_BUDGET = 2.6  # seconds for the whole `worktrees:` clause; a tree not read by then is stale or not read
WORKTREE_TREE_BUDGET = 1.9  # seconds one tree may take
WORKTREE_GIT_TIMEOUT = 4  # seconds one git call may take, and never past the two budgets above
WORKTREE_WORKERS = 8
WORKTREE_FOLD = 40  # above this many trees the clean ones that were read now fold into one line
WORKTREE_CACHE = ".worktrees.json"  # <state folder>/<project folder>-<digest>.worktrees.json
RETURNS_SHOWN = 10
FACTS_MAX_LINES = 60  # the two clauses together, with FACTS_MAX_BYTES; over it the worktree rows end in `… and N more`
FACTS_MAX_BYTES = 6000  # lean mode cuts a Bash output past 200 lines or 16384 bytes and shows 40 lines of it
FD_OPEN = os.open  # a file descriptor, not a text file: under another name so tests/test_crossplatform.py does not read it as open()
CACHE_MAX_BYTES = 1024 * 1024  # a worktree cache file over this is not read
RETURNS_SCAN = 2000  # entries of the returns folder looked at
NAME_CHARS = 120  # a return's file name is cut here when shown
COUNT_FIELDS = ("staged", "unstaged", "untracked")
COUNT_MAX = 10 ** 9  # a cached count above this is not a record
TIME_MAX = 1e12  # a cached time above this is not a record
READ_FIELDS = frozenset(("branch", "head", "tree", "at", "ts") + COUNT_FIELDS)
TREE_ID = re.compile(r"[0-9a-f]{7,64}")
DIGEST_RE = re.compile(r"[0-9a-f]{64}")
STAMP_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\dZ")
STAMP = "%Y-%m-%dT%H:%MZ"
RUN: dict = {}  # facts for the run log, filled while the script runs


def git(cwd: Path, *args: str, strip: bool = True) -> tuple[int, str]:
    proc = subprocess.run(
        ["git", "-C", str(cwd), "--no-optional-locks", *args],  # never rewrite an index file to refresh it
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = proc.stdout or ""
    return proc.returncode, out.strip() if strip else out


def branch_key(value: str) -> str:
    """Shared by writing (state block) and comparing (resume): `detached <sha>` keeps its sha."""
    value = value.strip()
    m = DETACHED_RE.match(value)
    if m:
        return f"detached {m.group(1)}"
    return re.split(r"[\s(（·]", value, maxsplit=1)[0]


def same_branch(recorded: str, current: str) -> bool:
    if recorded == current:
        return True
    if recorded.startswith("detached ") and current.startswith("detached "):
        a, b = recorded.split(" ", 1)[1], current.split(" ", 1)[1]
        return a.startswith(b) or b.startswith(a)  # short sha length can differ between runs
    return False


def parse_porcelain(raw: str) -> list[tuple[str, str, str | None]]:
    """`status --porcelain=v1 -z` -> [(XY, path, original path or None)]."""
    parts = raw.split("\0")
    entries, i = [], 0
    while i < len(parts):
        rec = parts[i]
        i += 1
        if len(rec) < 4:
            continue
        xy, path, orig = rec[:2], rec[3:], None
        if "R" in xy or "C" in xy:
            orig = parts[i] if i < len(parts) else None
            i += 1
        entries.append((xy, path, orig))
    return entries


def capped(lines: list[str], kind: str) -> list[str]:
    """At most WARN_CAP lines of one warning kind; the last one then counts the rest."""
    if len(lines) <= WARN_CAP:
        return lines
    return lines[:WARN_CAP - 1] + [f"{kind} … and {len(lines) - WARN_CAP + 1} more"]


_rules_mod = None


def rules_layer():
    """rules_layer.py next to this script, loaded once (part of the engine: a load failure is internal)."""
    global _rules_mod
    if _rules_mod is None:
        spec = importlib.util.spec_from_file_location("rules_layer", RULES_LAYER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _rules_mod = mod
    return _rules_mod


_state_mod = None


def devenv_state():
    """devenv_state.py next to this script, loaded once (part of the engine: a load failure is internal)."""
    global _state_mod
    if _state_mod is None:
        spec = importlib.util.spec_from_file_location("devenv_state", Path(__file__).with_name("devenv_state.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _state_mod = mod
    return _state_mod


def rules_warnings(path: Path) -> list[str]:
    """One warning per `## ` section that is not an override point of this file (rules_layer decides)."""
    return capped(rules_layer().section_warnings(path), OUTSIDE_WARNING)


def project_digest(project: str) -> str:
    return hashlib.sha1(project.encode("utf-8")).hexdigest()[:8]


def write_status_file(top: Path, entries: list[tuple[str, str, str | None]]) -> str:
    """Keyed by the toplevel, so two linked worktrees with one folder name do not share a file."""
    lines = [f"{xy} {orig} -> {path}" if orig else f"{xy} {path}" for xy, path, orig in entries]
    target = STATE_DIR / f"{top.name}-{project_digest(top.as_posix())}.status.txt"
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8", newline="\n") as f:
            f.write("".join(f"{ln}\n" for ln in lines))
    except OSError as exc:
        return f"not written ({exc})"
    return str(target)


def legacy_history_path(project: str) -> Path:
    """The history file of the project in the older home folder (outside git it is still the history file)."""
    return HANDOFF_DIR / "history" / f"{Path(project).name}-{project_digest(project)}.md"


def history_path(project: str) -> Path:
    """The project's history file: history.md of its handoff folder, or the older home file when the folder state
    of this run (RUN["handoff_folder"], set before any caller) is `home` (outside git)."""
    if RUN.get("handoff_folder", {}).get("state") == "home":
        return legacy_history_path(project)
    return devenv_state().place_path(project) / devenv_state().PLACE_HISTORY


def history_read_path(project: str) -> Path:
    """The history file a read-only caller reads: the new one when it exists, else the older home one when that
    exists, else the new one."""
    new = history_path(project)
    if new.is_file():
        return new
    old = legacy_history_path(project)
    return old if old.is_file() else new


def same_history_file(named: str, history: Path, project: str) -> bool:
    """True when a History line naming `named` names `history`: the same path, or the older home history file of
    the project while it is a regular file whose bytes start `history` (its copy, so its line numbers hold)."""
    if named == str(history):
        return True
    old = legacy_history_path(project)
    if named != str(old):
        return False
    try:
        if old.is_symlink() or not old.is_file():
            return False
        return history.read_bytes().startswith(old.read_bytes())
    except OSError:
        return False


def adopt_older_history(project: str) -> str | None:
    """Copy the older home history file of the project, byte for byte, to the new history file once: nothing when
    the new file exists or the older one is not a regular file. The copy is written to a temporary file in the
    folder and linked into place, so an existing file is never written over and the older file is left as it was;
    where the file system allows no hard links the bytes go in one exclusive create instead (removed again when the
    write fails). Returns None, or why the copy failed (the caller then writes nothing)."""
    new, old = history_path(project), legacy_history_path(project)
    if new == old:
        return None
    temp = None
    try:
        if new.exists() or new.is_symlink() or old.is_symlink() or not old.is_file():
            return None
        data = old.read_bytes()
        new.parent.mkdir(parents=True, exist_ok=True)
        temp = new.with_name(f".{new.name}.{os.urandom(6).hex()}.adopt")
        with temp.open("xb") as f:
            f.write(data)
        try:
            os.link(temp, new)
        except FileExistsError:
            pass  # written meanwhile: that file stays
        except OSError as exc:  # no hard links on this file system: one exclusive write, never over a file
            if exc.errno not in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP):
                raise
            try:
                out = new.open("xb")
            except FileExistsError:
                return None
            try:
                with out:
                    out.write(data)
            except OSError:
                with contextlib.suppress(OSError):
                    os.unlink(new)
                raise
        return None
    except OSError as exc:
        return f"older history file not copied ({type(exc).__name__}: {exc})"
    finally:
        if temp is not None:
            with contextlib.suppress(OSError):
                os.unlink(temp)


def candidate_folders(project: str) -> list[Path]:
    """The folders whose handoff files are candidates: the older home folder and, unless the folder state of this
    run is `home` (outside git), the project's sessions/ folder."""
    if RUN.get("handoff_folder", {}).get("state") == "home":
        return [HANDOFF_DIR]
    ds = devenv_state()
    return [HANDOFF_DIR, ds.place_path(project) / ds.PLACE_SESSIONS]


def handoff_folder_lines(place: dict) -> list[str]:
    """The `handoff folder:` line of the state block (devenv_state.handoff_place), with the `handoff file folder:`
    line when it is not refused, or the fixing line of a refusal git can be told about."""
    if place["state"] == "home":
        return [f"handoff folder: {HANDOFF_DIR} (home: {place['reason']})", f"handoff file folder: {HANDOFF_DIR}"]
    if place["state"] == "ok":
        return [f"handoff folder: {place['place']} (ok)",
                f"handoff file folder: {place['place'] / devenv_state().PLACE_SESSIONS}"]
    lines = [f"handoff folder: {place['place']} (refused: {place['reason']})"]
    if place["reason"] == "not ignored":
        name = "/" + "/".join(devenv_state().PLACE_PARTS) + "/"
        lines.append(f"  add the line {name} to .gitignore (or .git/info/exclude); nothing is written until git ignores the folder")
    elif place["reason"] == "tracked files":
        lines.append("  git tracks a file in it; untrack it (the folder must hold only ignored files)")
    return lines


def chain_lines() -> None:
    """`previous handoff:` and `history file:` for the project key (default mode)."""
    previous, warns, _, _ = resolve_handoff(None, RUN["project"])
    for warn in warns:
        print(warn)
    print(f"previous handoff: {previous if previous else 'none'}")
    RUN["handoff"] = str(previous) if previous else None
    history = history_path(RUN["project"])
    print(f"history file: {history} ({'exists' if history.is_file() else 'new'})")
    old = legacy_history_path(RUN["project"])
    if RUN.get("handoff_folder", {}).get("state") in ("ok", "refused") and not history.is_file() and old.is_file():
        print(f"history file (older place): {old} (exists; copied to the new place on the first history write)")


def timed_git(cwd: Path, args: tuple, timeout: float, env_extra: dict | None = None) -> tuple[int, str]:
    """One read-only git call that ends within `timeout` seconds (subprocess.TimeoutExpired otherwise); stdout as it is."""
    if timeout <= 0:
        raise subprocess.TimeoutExpired("git", 0)
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", **(env_extra or {}))
    proc = subprocess.run(
        ["git", "-C", str(cwd), "--no-optional-locks", *args], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout, env=env,
    )
    return proc.returncode, proc.stdout or ""


class TreeReadError(Exception):
    """A tree whose write-tree failed: not counted as read, shown as stale or not read."""


def plain(text: object) -> str:
    """`text` with every character that is not printable (a newline, an escape, U+2028, a lone surrogate) written as an
    escape, so one value never spans two lines of the block."""
    return "".join(c if c == " " or c.isprintable() else c.encode("unicode_escape", "backslashreplace").decode("ascii")
                   for c in str(text))


def finite(value: object) -> bool:
    """A real number in 0 .. TIME_MAX (a time): not a bool, not NaN or infinite, and a number too large for a float is
    False, not an error."""
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= TIME_MAX
    except (OverflowError, ValueError, TypeError):
        return False


def list_worktrees(top: Path, left: float) -> list[dict]:
    """`git worktree list --porcelain` as [{path, head, branch}] without the bare entry, within `left` seconds; raises
    OSError when git fails."""
    code, out = timed_git(top, ("worktree", "list", "--porcelain"), min(WORKTREE_GIT_TIMEOUT, left))
    if code != 0:
        raise OSError(f"git worktree list exited {code}")
    trees, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line:
            if cur.get("path") and not cur.get("bare"):
                trees.append(cur)
            cur = {}
        elif line.startswith("worktree "):
            cur["path"] = line[9:]
        elif line.startswith("HEAD "):
            cur["head"] = line[5:12]
        elif line.startswith("branch "):
            cur["branch"] = line[7:].removeprefix("refs/heads/")
        elif line == "detached":
            cur["branch"] = "(detached)"
        elif line == "bare":
            cur["bare"] = True
    return trees


def git_dirs(where: Path, call) -> tuple[Path, Path]:
    """(git folder, common git folder) of the tree at `where`: `.git` itself, the `gitdir:` of a linked tree's `.git`
    file with its `commondir` file, else what `git rev-parse --git-dir --git-common-dir` says."""
    dot = where / ".git"
    if dot.is_dir():
        return dot, dot
    try:
        first = dot.read_text(encoding="utf-8").splitlines()[0]
        if first.startswith("gitdir: "):
            gitdir = where / first[8:].strip()
            common = gitdir
            if (gitdir / "commondir").is_file():
                common = gitdir / (gitdir / "commondir").read_text(encoding="utf-8").strip()
            return gitdir, common
    except (OSError, IndexError):
        pass
    code, out = call("rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    names = out.split("\n")
    if code != 0 or len(names) < 2 or not names[0].strip() or not names[1].strip():
        raise OSError("no git folder")
    return Path(names[0].strip()), Path(names[1].strip())


def write_tree_id(where: Path, scratch_dir: Path, objects: Path, deadline: float) -> str:
    """Short id of the tree the copy of the index file in `scratch_dir` would write. `git write-tree` on the index
    itself stores a cache-tree entry in it and writes tree objects into the repository, so it runs on the copy with an
    object folder of its own (the repository's objects are only read, as an alternate); a state run leaves both as it
    found them."""
    if os.pathsep in str(objects):
        raise OSError("object folder path holds a path separator")
    (scratch_dir / "objects").mkdir()
    code, out = timed_git(where, ("write-tree",), min(WORKTREE_GIT_TIMEOUT, deadline - time.monotonic()), {
        "GIT_INDEX_FILE": str(scratch_dir / "index"), "GIT_OBJECT_DIRECTORY": str(scratch_dir / "objects"),
        "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(objects)})
    if code != 0 or not out.strip():
        raise TreeReadError("git write-tree failed")
    return out.strip()[:7]


def probe_tree(tree: dict, deadline: float, prev: dict | None = None) -> dict:
    """Counts and write-tree id of one tree; `deadline` is a time.monotonic() value and `prev` the cached record. The
    index file is copied once; the write-tree id of the cached record is reused only when the SHA-256 of that copy is
    the one stored with it (same content, whatever the size and mtime say). Raises on a failed or late git call."""
    where = Path(tree["path"])

    def call(*args):
        return timed_git(where, args, min(WORKTREE_GIT_TIMEOUT, deadline - time.monotonic()))

    code, raw = call("status", "--porcelain=v1", "-z")
    if code != 0:
        raise OSError("git status failed")
    entries = parse_porcelain(raw)
    gitdir, common = git_dirs(where, call)
    with tempfile.TemporaryDirectory(prefix="handoff-index-") as scratch:
        scratch_dir = Path(scratch)
        shutil.copyfile(gitdir / "index", scratch_dir / "index")
        digest = hashlib.sha256((scratch_dir / "index").read_bytes()).hexdigest()
        if prev is not None and valid_record(prev) and "tree" in prev and prev.get("idx") == digest:
            tree_id = prev["tree"]
        else:
            tree_id = write_tree_id(where, scratch_dir, common / "objects", deadline)
    return {
        "branch": tree.get("branch", "?"), "head": tree.get("head", "?"),
        "staged": sum(1 for xy, _, _ in entries if xy[0] not in " ?!"),
        "unstaged": sum(1 for xy, _, _ in entries if xy[1] not in " ?!"),
        "untracked": sum(1 for xy, _, _ in entries if xy == "??"),
        "tree": tree_id, "idx": digest,
    }


def worktree_cache_path(project: str) -> Path:
    return STATE_DIR / f"{Path(project).name}-{project_digest(project)}{WORKTREE_CACHE}"


def valid_record(rec: object) -> bool:
    """The one check of a cache record, used for every record that is read from the cache file (the run's own, the
    merge's and the one a tree id is reused from). Either a tried-only record, exactly `{"tried": <time>}` (a tree whose
    attempt did not finish and that was never read), or a read record with exactly the fields branch, head, staged,
    unstaged, untracked (counts), tree (7 to 64 lowercase hex digits), at (a UTC minute), ts (a time), and optionally
    idx (a SHA-256 hex digest) and tried (a time). Anything else, a number too large for a float included, is not a
    record."""
    if not isinstance(rec, dict):
        return False
    try:
        keys = set(rec)
        if keys == {"tried"}:
            return finite(rec["tried"])
        if not (READ_FIELDS <= keys <= READ_FIELDS | {"idx", "tried"}):
            return False
        for name in ("branch", "head"):
            if not isinstance(rec[name], str) or len(rec[name]) > 4096 or not rec[name].encode("utf-8", "strict"):
                return False
        if not (isinstance(rec["tree"], str) and TREE_ID.fullmatch(rec["tree"])
                and isinstance(rec["at"], str) and STAMP_RE.fullmatch(rec["at"])):
            return False
        if not all(isinstance(rec[n], int) and not isinstance(rec[n], bool) and 0 <= rec[n] <= COUNT_MAX
                   for n in COUNT_FIELDS):
            return False
        if "idx" in rec and not (isinstance(rec["idx"], str) and DIGEST_RE.fullmatch(rec["idx"])):
            return False
        return finite(rec["ts"]) and ("tried" not in rec or finite(rec["tried"]))
    except (UnicodeError, OverflowError, ValueError, TypeError):  # a lone surrogate, a number too large
        return False


def read_worktree_cache(path: Path, warnings: list[str]) -> dict:
    """{tree path: record} from the cache file. A missing file is empty; a file that is not a regular file, is over
    CACHE_MAX_BYTES, or is not the expected JSON adds one warning and is empty; a bad record is dropped (one warning
    for all of them). The file is opened without blocking, so a FIFO there cannot stop the run."""
    try:
        fd = FD_OPEN(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except FileNotFoundError:
        return {}
    except OSError as exc:
        warnings.append(f"WARNING: worktree cache unreadable ({type(exc).__name__}); read again without it")
        return {}
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > CACHE_MAX_BYTES:
            warnings.append("WARNING: worktree cache unusable (not a regular file or over 1 MB); read again without it")
            return {}
        raw = b""
        while True:
            chunk = os.read(fd, 65536)
            if not chunk or len(raw) > CACHE_MAX_BYTES:
                break
            raw += chunk
        trees = json.loads(raw.decode("utf-8"))["trees"]
        if not isinstance(trees, dict):
            raise ValueError("trees is not a table")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        warnings.append(f"WARNING: worktree cache unreadable ({type(exc).__name__}); read again without it")
        return {}
    finally:
        os.close(fd)
    good = {key: rec for key, rec in trees.items() if valid_record(rec)}
    if len(good) < len(trees):
        warnings.append(f"WARNING: worktree cache had {len(trees) - len(good)} bad records; they are read again")
    return good


def newer(rec: dict) -> float:
    return max(rec.get("ts", 0), rec.get("tried", 0))


def merge_records(ours: dict | None, theirs: dict | None) -> dict:
    """Two valid records of one tree: the values are those of the read with the larger `ts`, `tried` the larger of
    the two attempt times, so a failed attempt never hides a newer read and a read never hides a later attempt."""
    reads = [r for r in (ours, theirs) if r is not None and "head" in r]
    merged = dict(max(reads, key=lambda r: r["ts"])) if reads else {}
    tried = [r["tried"] for r in (ours, theirs) if r is not None and "tried" in r]
    if tried:
        merged["tried"] = max(tried)
    return merged


def write_worktree_cache(path: Path, trees: dict, warnings: list[str], current: set) -> None:
    """Whole file or nothing: serialized first, written beside the target and moved over it. The file is read again
    just before and merged with `trees` (merge_records) for every tree in `current`, the trees the repository has now,
    whichever side has a record of it; another run that ended meanwhile keeps what it wrote. Two runs that both read
    the file before either writes can still lose one update: it shows as stale and is read again next run."""
    temp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        latest = read_worktree_cache(path, [])
        merged = {}
        for key in (set(trees) | set(latest)) & current:
            record = merge_records(trees.get(key), latest.get(key))
            if record:
                merged[key] = record
        data = json.dumps({"trees": merged}, sort_keys=True).encode("ascii")  # ASCII escapes: nothing to fail encoding
        path.parent.mkdir(parents=True, exist_ok=True)
        temp.write_bytes(data)
        os.replace(temp, path)
    except (OSError, TypeError, ValueError) as exc:
        warnings.append(f"WARNING: worktree cache not written ({type(exc).__name__})")
    finally:
        with contextlib.suppress(OSError):
            temp.unlink(missing_ok=True)


def tree_line(path: str, rec: dict, mark: str = "") -> str:
    return plain(f"  {path} · {rec.get('branch', '?')} · {rec.get('head', '?')} · {rec.get('staged', '?')} staged · "
                 f"{rec.get('unstaged', '?')} unstaged · {rec.get('untracked', '?')} untracked · "
                 f"tree {rec.get('tree', '?')}{mark}")


def worktree_facts(top: Path, project: str, total_budget: float | None = None, tree_budget: float | None = None, *,
                   clock=time.monotonic, workers: int | None = None, probe=None) -> list[str]:
    """The `worktrees:` clause (empty when the repository has one tree), warnings last. Every tree is read at once by a
    few workers under `total_budget` seconds (the tree list included), one tree under `tree_budget` (None: the module's
    WORKTREE_TOTAL_BUDGET and WORKTREE_TREE_BUDGET); a tree not read in time shows its cached value with
    ` (stale <time>)` or, with no cached value, ` (not read)`. The tree tried least recently goes first, and a tree
    whose try did not finish goes behind the ones not yet tried, so the next run reaches the rest. `clock`, `workers`
    and `probe` (called as probe(tree, deadline, cached record)) are for tests: a probe that moves a fake clock
    simulates a slow tree, so what is stale and what is not read does not depend on the speed of the machine.
    Deliberate shortcut: one cache file per project holds every tree; split it by tree if projects with thousands of
    trees appear."""
    total_budget = WORKTREE_TOTAL_BUDGET if total_budget is None else total_budget
    tree_budget = WORKTREE_TREE_BUDGET if tree_budget is None else tree_budget
    probe = probe_tree if probe is None else probe
    stop = clock() + total_budget
    trees = list_worktrees(top, stop - clock())
    if len(trees) < 2:
        return []
    warnings: list[str] = []
    cache_path = worktree_cache_path(project)
    cache = read_worktree_cache(cache_path, warnings)

    started: set = set()  # trees whose read began while there was time left

    def work(tree: dict) -> dict:
        if clock() >= stop:
            raise TimeoutError("no time left")
        started.add(tree["path"])
        return probe(tree, min(stop, clock() + tree_budget), cache.get(tree["path"]))

    order = sorted(trees, key=lambda t: newer(cache.get(t["path"], {})))
    pool = ThreadPoolExecutor(max_workers=workers or WORKTREE_WORKERS)
    futures = {pool.submit(work, t): t for t in order}
    wait(futures, timeout=max(0.0, stop - clock()))
    pool.shutdown(wait=False, cancel_futures=True)  # a running call ends at `stop` on its own timeout
    now = datetime.now(timezone.utc)
    stamp = now.timestamp()
    fresh, new_cache, failed_write_tree = {}, {}, 0
    for fut, tree in futures.items():
        key, rec = tree["path"], None
        if fut.done() and not fut.cancelled():
            if fut.exception() is None:
                rec = fut.result()
            elif isinstance(fut.exception(), TreeReadError):
                failed_write_tree += 1
        if rec is not None:
            fresh[key] = rec
            new_cache[key] = {**rec, "ts": stamp, "at": now.strftime(STAMP), "tried": stamp}
        else:
            kept = dict(cache.get(key, {}))
            if key in started:  # it was tried and did not finish: behind the trees not yet tried next time
                kept["tried"] = stamp
            if kept:
                new_cache[key] = kept
    rows = []
    for tree in trees:
        key = tree["path"]
        if key in fresh:
            rows.append((key, fresh[key], ""))
        elif "head" in cache.get(key, {}):
            rows.append((key, cache[key], f" (stale {cache[key]['at']})"))
        else:
            rows.append((key, {"branch": tree.get("branch", "?"), "head": tree.get("head", "?")}, None))
    if failed_write_tree:
        warnings.append(f"WARNING: git write-tree failed in {failed_write_tree} worktrees; they show as stale or not read")
    write_worktree_cache(cache_path, new_cache, warnings, {t["path"] for t in trees})
    stale = sum(1 for _, _, m in rows if m and m.startswith(" (stale"))
    unread = sum(1 for _, _, m in rows if m is None)
    out = [f"worktrees: {len(rows)} (read {len(fresh)} · stale {stale} · not read {unread})"]
    fold = {}
    for key, rec, mark in rows:
        clean = mark == "" and not (rec["staged"] or rec["unstaged"] or rec["untracked"])
        if clean and len(rows) > WORKTREE_FOLD:
            fold[(rec["head"], rec["tree"])] = fold.get((rec["head"], rec["tree"]), 0) + 1
        elif mark is None:
            out.append(plain(f"  {key} · {rec['branch']} · {rec['head']} {NOT_READ}"))
        else:
            out.append(tree_line(key, rec, mark))
    if fold:
        groups = sorted(fold.items(), key=lambda kv: (-kv[1], kv[0]))
        shown = ", ".join(f"{head}/{tree} x{n}" for (head, tree), n in groups[:8])
        out.append(plain(f"  {sum(fold.values())} clean worktrees folded ({shown}{', …' if len(groups) > 8 else ''})"))
    return out + warnings


def returns_facts(left: float | None = None, clock=time.monotonic) -> list[str]:
    """The `recent returns:` clause: the newest saved returns of this session by name, bytes and time (UTC minute of the
    file's mtime), never their content. At most RETURNS_SCAN entries of the folder are looked at and, when `left`
    seconds are given, only until they have passed on `clock`; a scan that did not reach the end says so (a `+` after
    the count, and for the time limit a note), also when it found no return. Empty without a session id (a UUID),
    without the folder, or when the whole folder holds no return."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not SESSION_ID.fullmatch(sid):
        return []
    folder = devenv_state().default_root() / "returns" / sid
    end = None if left is None else clock() + left
    files, seen, timed_out = [], 0, False
    try:
        if folder.is_symlink() or not folder.is_dir():
            return []
        with os.scandir(folder) as entries:
            for entry in entries:
                if end is not None and clock() >= end:
                    timed_out = True
                    break
                seen += 1
                if seen > RETURNS_SCAN:
                    break
                if entry.name.endswith(".md") and entry.is_file(follow_symlinks=False):
                    info = entry.stat(follow_symlinks=False)
                    files.append((info.st_mtime, entry.name, info.st_size))
    except OSError as exc:
        return [f"WARNING: recent returns not read ({type(exc).__name__})"]
    capped = seen > RETURNS_SCAN
    if not files:
        if timed_out:
            return ["recent returns: scan stopped at the time limit; none found in the part scanned"]
        return [f"recent returns: none found in the first {RETURNS_SCAN} entries"] if capped else []
    files.sort(key=lambda f: (-f[0], f[1]))
    more = "+" if capped or timed_out else ""
    head = f"recent returns: {min(len(files), RETURNS_SHOWN)} of {len(files)}{more}"
    if timed_out:
        head += " (scan stopped at the time limit)"
    return [head] + [f"  {plain(name)[:NAME_CHARS]} · {size} bytes · "
                     f"{datetime.fromtimestamp(mtime, timezone.utc).strftime(STAMP)}"
                     for mtime, name, size in files[:RETURNS_SHOWN]]


def line_bytes(lines: list[str]) -> int:
    return sum(len(ln.encode("utf-8", "replace")) + 1 for ln in lines)


def facts_lines(top: Path, project: str, max_lines: int = FACTS_MAX_LINES, max_bytes: int = FACTS_MAX_BYTES, *,
                clock=time.monotonic, **budgets) -> list[str]:
    """Both clauses within `max_lines` lines and `max_bytes` UTF-8 bytes (lean mode cuts a Bash output past 200 lines
    or 16384 bytes and shows its first 40 lines only). The worktree clause and the returns scan share the total
    budget (`total_budget`, else WORKTREE_TOTAL_BUDGET): the scan gets what the clause left. The warnings and the
    `recent returns:` clause stay whole (its rows are short by construction); the worktree rows are cut from the
    end, as many as fit together with the one `… and N more` line, measured as it is written. A failure of either
    clause gives one WARNING line and never raises."""
    total = budgets.get("total_budget")
    total = WORKTREE_TOTAL_BUDGET if total is None else total
    begin = clock()
    try:
        wt = worktree_facts(top, project, clock=clock, **budgets)
    except Exception as exc:  # git missing, a late git call, an unreadable cache: the block goes on without it
        wt = [f"WARNING: worktree facts not collected ({type(exc).__name__})"]
    try:
        ret = returns_facts(max(0.0, total - (clock() - begin)), clock)
    except Exception as exc:
        ret = [f"WARNING: recent returns not read ({type(exc).__name__})"]
    warnings = [ln for ln in wt + ret if ln.startswith("WARNING:")]
    wt = [ln for ln in wt if not ln.startswith("WARNING:")]
    ret = [ln for ln in ret if not ln.startswith("WARNING:")]
    fixed_lines, fixed_bytes = len(ret) + len(warnings), line_bytes(ret) + line_bytes(warnings)
    prefix = [0]
    for ln in wt:
        prefix.append(prefix[-1] + len(ln.encode("utf-8", "replace")) + 1)
    kept = 0
    for fit in range(len(wt), -1, -1):  # the most rows that fit with the omission line
        omitted = len(wt) - fit
        more_bytes = len(f"… and {omitted} more".encode("utf-8")) + 1 if omitted else 0
        if fit + (1 if omitted else 0) + fixed_lines <= max_lines and prefix[fit] + more_bytes + fixed_bytes <= max_bytes:
            kept = fit
            break
    omitted = len(wt) - kept
    return wt[:kept] + ([f"… and {omitted} more"] if omitted else []) + ret + warnings


def state_block(cwd: Path, with_diffstat: bool) -> tuple[bool, str | None]:
    """Print the state block. Returns (inside a git repository, current branch or None)."""
    user_rules, user_warns = rules_layer().user_file(HOME)
    print(f"user rules file: {user_rules if user_rules else 'none'}")
    RUN["rules_files"] = [str(user_rules)] if user_rules else []
    for warn in user_warns:
        print(warn)
    found = devenv_state().git_project(cwd)  # the one place the project key is computed
    if found["toplevel"] is None:
        print(f"toplevel: not a git repository ({cwd})")
        RUN["project"] = found["project"]
        print(f"project key: {RUN['project']}")
        RUN["handoff_folder"] = devenv_state().handoff_place(cwd)
        print("\n".join(handoff_folder_lines(RUN["handoff_folder"])))
        if with_diffstat:
            chain_lines()
        print("head: none")
        return False, None
    top = Path(found["toplevel"])
    RUN["toplevel"] = str(top)
    print(f"toplevel: {top}")

    linked = found["linked"]
    main_tree = Path(found["project"])
    print(f"linked worktree: {'yes' if linked else 'no'}" + (f" (main: {main_tree})" if linked else ""))
    RUN["handoff_folder"] = devenv_state().handoff_place(cwd)
    RUN["project"] = RUN["handoff_folder"]["project"]  # the main worktree; a bare repository's worktree itself
    print(f"project key: {RUN['project']}")
    print("\n".join(handoff_folder_lines(RUN["handoff_folder"])))
    if with_diffstat:
        chain_lines()

    rules, both_warns = rules_layer().project_file(top, main_tree if linked else None)
    print(f"rules file: {rules if rules else 'none'}")
    if rules:
        RUN["rules_files"] = RUN.get("rules_files", []) + [str(rules)]
    for warn in both_warns:
        print(warn)
    if rules:
        for warn in rules_warnings(rules):
            print(warn)

    code, branch = git(cwd, "rev-parse", "--abbrev-ref", "HEAD")
    if code != 0 or not branch:
        code, branch = git(cwd, "symbolic-ref", "--short", "-q", "HEAD")  # a branch with no commits yet
        branch = branch if code == 0 and branch else "unknown"
    if branch == "HEAD":
        _, sha = git(cwd, "rev-parse", "--short", "HEAD")
        branch = branch_key(f"detached {sha}")
    print(f"branch: {branch}")
    code, sha = git(cwd, "rev-parse", "--short", "HEAD")
    print(f"head: {sha if code == 0 and sha else 'none'}")

    code, upstream = git(cwd, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if code == 0 and upstream:
        _, counts = git(cwd, "rev-list", "--left-right", "--count", "@{u}...HEAD")
        behind, ahead = (counts.split() + ["?", "?"])[:2]
        print(f"upstream: {upstream} ahead {ahead} behind {behind}")
    else:
        print("upstream: none")

    code, raw = git(cwd, "status", "--porcelain=v1", "-z", strip=False)
    if code != 0:
        print("status: unavailable (git status failed)")
        entries = []
    else:
        entries = parse_porcelain(raw)
        if not entries:
            print("status: clean")
        else:
            counts = Counter(xy.strip() for xy, _, _ in entries)
            summary = " · ".join(f"{c} {n}" for c, n in counts.most_common())
            print(f"status: {len(entries)} changed ({summary})")
        print(f"status file: {write_status_file(top, entries)}")

    for line in facts_lines(top, RUN["project"]):
        print(line)

    names = {Path(p).name for _, path, orig in entries for p in (path, orig) if p}
    changed = sorted(names & LOCKFILES)
    print("lockfile changed: " + (", ".join(changed) if changed else "no"))

    if with_diffstat:
        # diff-index, not diff: `git diff` refreshes (rewrites) the index file even under --no-optional-locks
        code, stat = git(cwd, "diff-index", "--shortstat", "-M", "HEAD")
        print(f"diffstat: {stat if stat else 'none'}" if code == 0 else "diffstat: unavailable")
    return True, branch


def budget_line(cwd: Path) -> None:
    """Print the optional `context-budget:` line from the first budget script found, if there is one."""
    script = next((p for p in BUDGET_SCRIPTS if p.is_file()), None)
    if script is None:
        return
    try:
        proc = subprocess.run(
            [sys.executable, str(script), "--line"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=BUDGET_TIMEOUT, cwd=str(cwd),
            env={**os.environ, "DEVENV_USAGE_CALLER": "handoff_state.py"},  # `caller` of its usage line
        )
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"WARNING: context-budget not run ({type(exc).__name__})")
        return
    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    if proc.returncode not in (0, 2) or not lines:
        print(f"WARNING: context-budget gave no line (exit {proc.returncode})")
        return
    print(f"context-budget: {lines[0][:BUDGET_CHARS]}")


def lean_line() -> None:
    """Print `lean-mode:` with devenv_state.lean_status's verdict for this run's cwd (and session, when
    CLAUDE_CODE_SESSION_ID is a UUID), in devenv_state.lean_label's words: `on (default)` when the state file is
    missing or holds no entry for this project (entries of other projects only included; the path is never
    printed), `on (since …)`, `off (by the user, since …)` or `unknown` when it cannot be read. `since` is printed
    only when it is a strict UTC timestamp."""
    ds = devenv_state()
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    st = ds.lean_status(RUN["cwd"], sid if SESSION_ID.fullmatch(sid) else None, root=LEAN_FILE.parent)
    print(f"lean-mode: {ds.lean_label(st)}")


def session_lines() -> None:
    """`session id:` and `transcript:` for /handoff Step 0, only when CLAUDE_CODE_SESSION_ID is a UUID."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not SESSION_ID.fullmatch(sid):
        return
    print(f"session id: {sid}")
    find = getattr(checker_module(), "find_transcript", None)
    found = find(sid) if find else None
    print(f"transcript: {found if found else 'none (not found)'}")


def continue_hit(tok: str) -> str | None:
    """The continue token `tok` stands for, or None."""
    if tok in CONTINUE_FLAGS:
        return tok
    return CONTINUE_WORD if tok.strip(TOKEN_PUNCT) == CONTINUE_WORD else None


def is_selector_word(word: str) -> bool:
    """A date, a path, or a slug that names at least one handoff file."""
    if DATE_RE.match(word) or "/" in word or "\\" in word or word.endswith(".tmp"):
        return True
    folders = candidate_folders(RUN["project"]) if "project" in RUN else [HANDOFF_DIR]
    return any(any(folder.glob(f"????-??-??-{word}*-session.tmp")) for folder in folders)


def parse_args(args: list[str]) -> tuple[str | None, str | None, list[str]]:
    """(continue token, handoff selector, ignored words). Only argument tokens count."""
    token, selector, words, ignored = None, None, [], []
    for arg in args:
        if selector is None and arg.strip() and not continue_hit(arg.strip()) and Path(arg).expanduser().is_file():
            selector = arg  # an existing file keeps its exact spelling, spaces included
        else:
            words.extend(arg.split())
    for word in words:
        hit = continue_hit(word)
        if hit:
            token = token or hit
        elif selector is None and is_selector_word(word):
            selector = word
        else:
            ignored.append(word)
    return token, selector, ignored


_checker_mod = False  # False = not loaded yet, None = could not be loaded


def checker_module():
    """check_handoff.py next to this script, loaded once, or None when it cannot be loaded."""
    global _checker_mod
    if _checker_mod is False:
        try:
            spec = importlib.util.spec_from_file_location("check_handoff", CHECKER)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _checker_mod = mod
        except Exception as exc:  # keep resume usable; say that the check is weaker
            print(f"WARNING: placeholder check unavailable, only empty text counts as placeholder ({exc})")
            _checker_mod = None
    return _checker_mod


def is_placeholder(text: str) -> bool:
    """Same rule as check_handoff.is_placeholder."""
    mod = checker_module()
    return mod.is_placeholder(text) if mod else not text.strip()


def path_key(text: str) -> str:
    """Same comparison form as check_handoff.path_key."""
    mod = checker_module()
    return mod.path_key(text) if mod else text.strip().replace("\\", "/").rstrip("/")


def handoff_project(text: str) -> tuple[str | None, str | None]:
    """(comparable project key, value as written) from the head's Toplevel line, else the first path of Project."""
    head: dict = {}
    for ln in text.splitlines():
        if ln.startswith("## "):
            break
        m = HEAD_FIELD_RE.match(ln.strip())
        if m:
            head.setdefault(m.group(1).strip(), m.group(2).strip())
    top = head.get("Toplevel", "").strip("`")
    if top and not is_placeholder(top):
        return path_key(Path(top).expanduser().as_posix()), top
    project = head.get("Project", "")
    if project and not is_placeholder(project):
        first = project.split()[0].strip("`,;")
        return path_key(Path(first).expanduser().as_posix()), project
    return None, None


def has_next_step(text: str) -> bool:
    """A candidate carries a real Exact Next Step (check_handoff.next_step_missing): a template whose head
    or other sections were filled in is still not a handoff to resume."""
    lines = text.split("\n")
    mod = checker_module()
    if mod:
        return not mod.next_step_missing(lines)
    return any(ln.strip() == "## Exact Next Step" for ln in lines)


def resolve_handoff(selector: str | None, project: str) -> tuple[Path | None, list[str], str | None, list[str]]:
    """Implements /resume-handoff Step 1.

    Returns (handoff path or None, warnings, project of the newest other-project file when none matched,
    warnings for files that may be this project's, could not be used, and are as new as or newer than
    the chosen one).
    """
    if selector:
        direct = Path(selector).expanduser()
        if direct.is_file():
            return direct, [], None, []
        if "/" in selector or "\\" in selector or selector.endswith(".tmp"):
            return None, [], None, []
        if DATE_RE.match(selector):
            pattern = f"{selector}-*-session.tmp"
        else:
            pattern = f"????-??-??-{selector}*-session.tmp"
    else:
        pattern = "*-session.tmp"
    key = path_key(project)
    found, skipped, unreadable = [], [], []
    for p in [hit for folder in candidate_folders(project) for hit in folder.glob(pattern)]:
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:  # often a write cut inside a multibyte character: the head survives
            unreadable.append(f"{UNREADABLE_WARNING} {p.name}")
            try:
                owner_key = handoff_project(p.read_text(encoding="utf-8", errors="replace"))[0]
            except OSError:
                owner_key = None
            if owner_key in (key, None):
                skipped.append((p, "not valid UTF-8"))
            continue
        except OSError:
            unreadable.append(f"{UNREADABLE_WARNING} {p.name}")
            continue
        if not text:
            skipped.append((p, "empty file"))
            continue
        owner, usable = handoff_project(text), has_next_step(text)
        if usable:
            found.append((p, owner))
        if owner[0] is None:
            skipped.append((p, "project unknown"))
        elif owner[0] == key and not usable:
            skipped.append((p, "no usable Exact Next Step"))
    warns = capped(sorted(unreadable), UNREADABLE_WARNING)
    found.sort(key=lambda f: (-f[0].stat().st_mtime, -f[0].stat().st_size, str(f[0])))
    mine = [p for p, (k, _) in found if k == key]
    chosen = mine[0] if mine else None
    floor = chosen.stat().st_mtime if chosen else float("-inf")
    newer = sorted(((p, why) for p, why in skipped if p.stat().st_mtime >= floor),
                   key=lambda s: (-s[0].stat().st_mtime, s[0].name))
    rest = ", ".join(dict.fromkeys(why for _, why in newer[WARN_CAP - 1:]))  # reasons behind "… and N more"
    skip_warns = capped([f"{SKIPPED_WARNING} ({why}): {p.name}" for p, why in newer], f"{SKIPPED_WARNING} ({rest}):")
    if chosen:
        return chosen, warns, None, skip_warns
    return None, warns, (found[0][1][1] or "unknown") if found else None, skip_warns


def handoff_session(text: str) -> str | None:
    """The head's `**Session:**` value when it is a UUID, else None (no line, `none`, anything else)."""
    for ln in text.splitlines():
        if ln.startswith("## "):
            break
        m = HEAD_FIELD_RE.match(ln.strip())
        if m and m.group(1).strip() == "Session":
            value = m.group(2).strip().strip("`")
            return value if SESSION_ID.fullmatch(value) else None
    return None


def handoff_gate_lines(path: Path, after_all: bool = False) -> tuple[bool, list[str], list[str]]:
    """Resume gates on the writing session's transcript: (some message the session got after its last /handoff is
    not quoted in the file, the after-handoff WARNING line and its indented quotes, the BEFORE block: the
    `before handoff:` line, the messages right before that /handoff, and a WARNING when the file's Before Handoff
    does not record them all). Nothing for a file whose head names no session. The block is display only. With
    `after_all`, every message is listed (no `… and N more`)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    sid = handoff_session(text)
    if sid is None:
        return False, [], []
    mod = checker_module()
    try:
        try:
            gates = mod.handoff_gates(sid, text.split("\n"), path)
        except TypeError:  # a checker from before the baseline function
            gates = mod.handoff_gates(sid, text.split("\n"))
        reason, missing = gates["msg_reason"], gates["after"]
        shown = [mod.quote_line(msg, ts) for msg, ts in missing] if after_all else mod.shown_quotes(missing)
        targets = []
        if not reason and gates["before_lines"]:
            pool = gates.get("targets")
            if pool is None:  # an older checker counts these messages but does not return them: a second read
                got = mod.read_session(mod.find_transcript(sid))
                pool = got["before"] + got["args"]
            targets = [mod.quote_line(msg, ts) for msg, _, ts in pool][:BEFORE_SHOWN]
    except Exception:  # no checker, or one without the transcript functions (a mixed install)
        reason, missing, targets = "checker unavailable", [], []
    if reason:
        return False, [f"{NOT_CHECKED_WARNING} {reason}"], []
    after = []
    if missing:
        after = [f"WARNING: {len(missing)} user message(s) after the last /handoff are not in the handoff file"]
        after += [f"  {ln}" for ln in shown]
    before = []
    if targets:
        before = [f"before handoff: {gates['before_lines']} user message(s)"] + [f"  {ln}" for ln in targets]
        if gates["before"]:
            before.append(f"WARNING: {len(gates['before'])} user message(s) before the last /handoff are not in the handoff file")
    return bool(missing), after, before


def unrecorded_work_lines(path: Path, after_all: bool = False) -> tuple[bool, list[str]]:
    """Resume gate on the work the writing session did after its baseline /handoff input (the checker's
    work_after_handoff): (some work is not recorded in the file, the WARNING line and one indented
    `<kind> <key> (HH:MM:SSZ)` line per item, a lane or runner shown as `<name> (<id>)`, at most SHOWN_MAX, then
    `… and N more`; every item with `after_all`). Nothing for a file whose head names no session."""
    text = path.read_text(encoding="utf-8", errors="replace")
    sid = handoff_session(text)
    if sid is None:
        return False, []
    mod = checker_module()
    notes: list[str] = []
    try:
        try:
            items, reason = mod.work_after_handoff(sid, path, text.split("\n"), labels=True, notes=notes)
        except TypeError:  # a checker from before the labels or the baseline note
            items, reason = mod.work_after_handoff(sid, path, text.split("\n"))
        cap = len(items) if after_all else mod.SHOWN_MAX
        shown = []
        for kind, key, ts in items[:cap]:
            m = mod.TIME_RE.search(ts or "")
            shown.append(f"  {kind} {mod.redact(key)[:WORK_KEY_CHARS]}" + (f" ({m.group(1)}Z)" if m else ""))
    except Exception:  # no checker, or one without work_after_handoff (a mixed install)
        reason, items = "checker unavailable", []
    if reason:
        return False, [f"{WORK_NOT_CHECKED_WARNING} {reason}"]
    noted = [f"WARNING: after-handoff work: {note}" for note in notes]
    if not items:
        return False, noted
    lines = [f"WARNING: {len(items)} work item(s) after the last /handoff are not in the handoff file"] + shown
    if len(items) > cap:
        lines.append(f"  … and {len(items) - cap} more")
    return True, lines + noted


def recorded_field(path: Path, label: str) -> str | None:
    """Value of the first `- **<label>:**` line in the file, its indented continuation lines joined with one space
    (a wrapped value reads as the one-line value, as check_handoff.session_fields reads it), or None when absent or
    empty."""
    prefix = f"- **{label}:**"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith(prefix):
            parts = [ln.split(prefix, 1)[1].strip()]
            for more in lines[i + 1:]:
                if not more.startswith((" ", "\t")) or not more.strip():
                    break
                parts.append(more.strip())
            return " ".join(part for part in parts if part) or None
    return None


def recorded_branch(path: Path) -> str | None:
    value = recorded_field(path, "Branch")
    return branch_key(value) if value and not is_placeholder(value) else None  # n/a outside git


def since_handoff(path: Path) -> None:
    """Print how far HEAD moved since the handoff's recorded HEAD (nothing when it recorded none)."""
    value = recorded_field(path, "HEAD")
    words = value.split() if value else []
    sha = words[0].strip("`") if words else ""
    if not sha or is_placeholder(sha) or sha.lower() == "none":
        return
    cwd = Path(RUN["cwd"])
    if SHA_RE.match(sha):  # a hex word only: anything else could be read as a git option
        verify_code, _ = git(cwd, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}")
        count_code, count = git(cwd, "rev-list", "--count", f"{sha}..HEAD")
        files_code, files = git(cwd, "diff", "--name-only", sha, "HEAD", "--")
        if verify_code == 0 and count_code == 0 and files_code == 0 and count.isdigit():
            changed = len(files.splitlines())
            print(f"since handoff: {count} commits · {changed} files changed")
            if int(count) >= SINCE_WARN:
                print(f"WARNING: {count} commits since the handoff")
            return
    print("since handoff: unknown (commit not found)")


def last_stop_reason(path: Path) -> str | None:
    """stop_reason of the last assistant record in the final TAIL_BYTES of a transcript, or None."""
    try:
        with path.open("rb") as f:
            start = max(0, f.seek(0, 2) - TAIL_BYTES)
            f.seek(start)
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for ln in reversed(lines[1:] if start else lines):  # a cut first line is not a record
        try:
            rec = json.loads(ln)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("type") == "assistant":
            msg = rec.get("message")
            return msg.get("stop_reason") if isinstance(msg, dict) else None
    return None


def is_past(value: str) -> bool:
    """True when `value` reads as an ISO time that has passed; anything else is not a time."""
    text = value.strip()
    try:
        when = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError:
        return False
    return when < datetime.now(when.tzinfo)


def claude_home() -> Path:
    """The configuration folder: CLAUDE_CONFIG_DIR as an absolute folder (a `~` is expanded, a relative value is taken
    from the current folder) when it is set to a folder that exists, else ~/.claude. Read at every call.
    check_handoff.py holds the same rule (the two files do not import each other; tests/test_cfgdir.py pins it)."""
    raw = os.environ.get("CLAUDE_CONFIG_DIR", "")
    if raw:
        try:
            folder = Path(raw).expanduser().absolute()
            if folder.is_dir():
                return folder
        except (OSError, RuntimeError, KeyError):  # an unreadable value or no home: the default folder
            pass
    return Path.home() / ".claude"


def subagent_copies(sid: str) -> "list[Path]":
    """The copies of agent-<sid>.jsonl under <CLAUDE_CONFIG_DIR>/projects, or under ~/.claude/projects when that has
    none (never both; once when both are the same folder)."""
    first, second = claude_home() / "projects", Path.home() / ".claude" / "projects"
    try:
        same = first.resolve() == second.resolve()
    except (OSError, RuntimeError):
        same = first == second
    for base in ([first] if same else [first, second]):
        found = [*base.glob(f"*/*/subagents/agent-{sid}.jsonl"), *base.glob(f"*/subagents/agent-{sid}.jsonl")]
        if found:
            return found
    return []


def subagent_state(item: dict) -> str:
    """`<state> (<reason>)` of one Live subagents item, judged from the newest copy of its transcript."""
    m = NAME_ID_RE.search(item.get("name", ""))
    sid = m.group(1).strip() if m else ""
    if not ID_RE.match(sid):
        return "unknown (id not usable)"
    copies = subagent_copies(sid)
    result = item.get("result", "").strip("` ")
    if result.endswith(".jsonl"):
        copies.append(Path(result).expanduser())
    dated = []
    for copy in copies:
        try:
            dated.append((copy.stat().st_mtime, copy))
        except OSError:
            continue
    if not dated:
        return "lost (no transcript)"
    mtime, newest = max(dated)
    stop = last_stop_reason(newest)
    if stop in RETURNED_STOPS:
        return f"returned ({stop})"
    age = time.time() - mtime
    if age <= ACTIVE_SECONDS:
        return f"running? (active {int(age // 60)}m ago)"
    if is_past(item.get("expected-by", "")):
        return "lost (past expected-by)"
    if age > STALE_SECONDS:
        return f"lost (stale {int(age // 60)}m)"
    return f"running? (idle {int(age // 60)}m)"


def shown(mod, text: str) -> str:
    """`text` for a line this script adds (the resume-from value and its warning): secret-like values redacted, and
    every control character and line or paragraph separator written as \\uXXXX, so no value can start another line."""
    text = mod.redact(text)
    return "".join(f"\\u{ord(ch):04x}" if unicodedata.category(ch) in ("Cc", "Zl", "Zp") else ch for ch in text)


def live_subagent_lines(path: Path) -> None:
    """One `live subagent:` line per Live subagents item of the handoff (at most SUBAGENT_CAP lines)."""
    mod = checker_module()
    if mod is None:
        return
    body = mod.section_body(path.read_text(encoding="utf-8", errors="replace").split("\n"), "Session State")
    field = mod.session_fields(body).get("Live subagents") if body else None
    items = mod.live_items(field[1]) if field else []
    out, warn = [], []  # out: (line, resume-from value); only a `lost` line shows the value, one line under it
    for item in items:
        state = subagent_state(item)
        name = item.get("name", "").strip()
        resume = shown(mod, item.get("resume-from", "").strip()) if state.startswith("lost") else ""
        out.append((f"live subagent: {name} -> {state}", resume))
        if resume:
            warn.append(f"WARNING: lost subagent {shown(mod, name)} has resume-from: "
                        "continue it from there, not from the start")
    if len(out) > SUBAGENT_CAP:
        out = out[:SUBAGENT_CAP - 1] + [(f"live subagent: … and {len(out) - SUBAGENT_CAP + 1} more", "")]
    for ln, resume in out:
        print(ln)
        if resume:
            print(f"  resume-from: {resume}")
    # the warning makes the resume skill read steps/exceptions.md (its Step 4 reads it when a WARNING: line is there)
    for ln in warn[:RESUME_WARN_CAP]:
        print(ln)
    if len(warn) > RESUME_WARN_CAP:
        print(f"WARNING: … and {len(warn) - RESUME_WARN_CAP} more lost subagent(s) with resume-from")


def line_tokens(line: str) -> int:
    """Estimated tokens of one line: two per Hangul syllable, kana or common symbol, four per other non-ASCII character, one per two ASCII characters, and two for the line itself."""
    ascii_n = len(line.encode("ascii", "ignore"))
    common = len(COMMON_RE.findall(line))
    return (COMMON_TOKENS * common + OTHER_TOKENS * (len(line) - ascii_n - common)
            + -(-ascii_n // ASCII_PER_TOKEN) + LINE_TOKENS)


def line_pieces(line: str) -> list[str]:
    """`line` cut, in order, into pieces of at most PLAN_TOKENS tokens by line_tokens; the pieces joined are the line."""
    pieces, start, common, other, ascii_n = [], 0, 0, 0, 0
    for i, char in enumerate(line):
        is_ascii = char.isascii()
        is_common = bool(COMMON_RE.match(char))
        is_other = not (is_ascii or is_common)
        if (COMMON_TOKENS * (common + is_common) + OTHER_TOKENS * (other + is_other)
                + -(-(ascii_n + is_ascii) // ASCII_PER_TOKEN) + LINE_TOKENS) > PLAN_TOKENS:
            pieces.append(line[start:i])
            start, common, other, ascii_n = i, 0, 0, 0
        common, other, ascii_n = common + is_common, other + is_other, ascii_n + is_ascii
    pieces.append(line[start:])
    return pieces


def plan_ranges(path: Path, long_path: Path) -> tuple[list[dict], list[str], list[str]]:
    """(ranges, WARNING lines, long-line pieces) of the read plan for `path` (module docstring). A range is
    {"file", "offset", "limit", "tokens", "label"}; the pieces are what the long-line file must hold."""
    lines = path.read_bytes().decode("utf-8").split("\n")
    if lines[-1] == "":
        lines.pop()  # the file's final newline ends the last line; it starts none
    long_fn = getattr(checker_module(), "long_lines", None)
    warned = {n for n, _ in long_fn(lines)} if long_fn else set()
    cost = [line_tokens(ln) for ln in lines]
    alone = {n for n in range(1, len(lines) + 1) if n in warned or cost[n - 1] > PLAN_TOKENS}
    title, titles = "head", []  # the heading each line sits under
    for ln in lines:
        if ln.startswith("## "):
            title = ln[3:].strip()
        titles.append(title)
    ranges, warns, pieces, cur = [], [], [], None

    def heading(n):
        return "head" if titles[n - 1] == "head" else f"## {titles[n - 1]}"

    def close():
        nonlocal cur
        if cur is not None:
            cur["label"] = cur["label"] or heading(cur["offset"])
            ranges.append(cur)
            cur = None
    sections = {}  # first line of a section -> tokens of its lines that are not planned alone
    start = 1
    for n, ln in enumerate(lines, 1):
        if ln.startswith("## "):
            start = n
        if n not in alone:
            sections[start] = sections.get(start, 0) + cost[n - 1]
    for n, ln in enumerate(lines, 1):
        if ln.startswith("## "):
            if cur is not None and cur["tokens"] + sections.get(n, 0) > PLAN_TOKENS:
                close()
        if n in alone:
            close()
            warns.append(f"WARNING: long line {n} ({len(ln)} characters, ~{cost[n - 1]} tokens)")
            if cost[n - 1] <= SPLIT_TOKENS:
                ranges.append({"file": str(path), "offset": n, "limit": 1, "tokens": cost[n - 1], "label": "long line"})
                continue
            parts = line_pieces(ln)
            first = len(pieces) + 1
            pieces.extend(parts)
            for k, part in enumerate(parts, 1):
                ranges.append({"file": str(long_path), "offset": first + k - 1, "limit": 1,
                               "tokens": line_tokens(part), "label": f"long line {n}, part {k}/{len(parts)}"})
            continue
        if cur is not None and cur["tokens"] + cost[n - 1] > PLAN_TOKENS:
            close()
        if cur is None:
            cur = {"file": str(path), "offset": n, "limit": 0, "tokens": 0, "label": None}
        if cur["label"] is None and (ln.strip() or cur["limit"]):  # named by its first line that is not blank
            cur["label"] = heading(n)
        cur["limit"] += 1
        cur["tokens"] += cost[n - 1]
    close()
    return ranges, warns, pieces


def drop_plan() -> None:
    """Remove this session's stored read plan (a UUID session only), so a resume that stores none leaves no older plan
    behind for hook_read.py to judge the new handoff by."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not SESSION_ID.fullmatch(sid):
        return
    try:
        (devenv_state().default_root() / READ_PLAN / f"{sid}.json").unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        print(f"WARNING: old read plan file not removed ({type(exc).__name__})")


def under_handoffs(path: Path) -> bool:
    """True when `path` (links followed) is inside the older home handoffs folder or, when the folder state of this
    run is `ok`, inside the sessions/ folder of the project's handoff folder."""
    folders = [HANDOFF_DIR]
    if RUN.get("handoff_folder", {}).get("state") == "ok" and RUN.get("project"):
        folders.append(devenv_state().place_path(RUN["project"]) / devenv_state().PLACE_SESSIONS)
    for folder in folders:
        try:
            path.resolve().relative_to(folder.resolve())
        except (OSError, ValueError, RuntimeError):
            continue
        return True
    return False


def read_plan_lines(path: Path) -> None:
    """Print the read plan of the chosen handoff, write its long-line file when a line needs one, and write the
    plan file for a UUID session (module docstring)."""
    long_path = STATE_DIR / f"{path.name}{LONG_SUFFIX}"
    try:
        ranges, warns, pieces = plan_ranges(path, long_path)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"WARNING: read plan not made ({type(exc).__name__}); read the file in parts")
        return
    ds = devenv_state()
    if pieces:
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            data = "\n".join(pieces).encode("utf-8")
            if ds.regular_write(long_path, data) != len(data):
                raise OSError("short write")
        except OSError as exc:
            print(f"WARNING: long-line file not written ({type(exc).__name__}); read the long lines in parts")
            return
    total = sum(r["tokens"] for r in ranges)
    for k, r in enumerate(ranges, 1):
        print(f"read plan: {k}/{len(ranges)} file={r['file']} offset={r['offset']} limit={r['limit']} "
              f"(~{r['tokens']} tokens, {r['label']})")
    print(f"read plan: {len(ranges)} ranges, ~{total} tokens")
    for warn in capped(warns, "WARNING: long line"):
        print(warn)
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not SESSION_ID.fullmatch(sid) or not under_handoffs(path):
        return  # a path argument outside the handoffs folder is planned on screen only: no stored plan opens it
    files = {}
    for name in dict.fromkeys(r["file"] for r in ranges):
        st = Path(name).stat()
        files[name] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns}
    plan = {"version": 1, "session": sid, "handoff": str(path), "files": files,
            "ranges": [{"file": r["file"], "offset": r["offset"], "limit": r["limit"]} for r in ranges],
            "rules": RUN.get("rules_files", [])}
    try:
        ds.write_json(ds.default_root() / READ_PLAN / f"{sid}.json", plan)
    except OSError as exc:
        print(f"WARNING: read plan file not written ({type(exc).__name__})")


def cut_stderr(text: str) -> list[str]:
    lines = text[:STDERR_CHARS].splitlines()[:STDERR_LINES]
    if len(text) > STDERR_CHARS or len(text.splitlines()) > STDERR_LINES:
        lines.append("... stderr truncated")
    return lines


def run_checker(path: Path, in_git: bool) -> int:
    """Print the checker result. Returns 0, or 3 when the checker is missing or crashed."""
    checker = Path(os.environ.get("HANDOFF_CHECKER") or CHECKER)
    if not checker.is_file():
        print(f"WARNING: checker missing ({checker}); the handoff was not validated")
        return 3
    proc = subprocess.run(
        [sys.executable, str(checker), str(path), "--git", "yes" if in_git else "no"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "HANDOFF_CALLER": "handoff_state.py",  # marks the checker's run log record only
             "DEVENV_USAGE_CALLER": "handoff_state.py"},  # `caller` of its usage line
    )
    RUN["checker"] = proc.returncode
    out = [ln for ln in (proc.stdout or "").splitlines() if ln.strip()]
    # a resume cannot shrink the file, and the read plan carries the long lines; it fixes nothing, so it reads no
    # part of the handoff step files either
    out = [ln for ln in out if not ln.lstrip().startswith((SIZE_WARNING, LONG_LINE_WARNING))
           and not ln.startswith(READ_STEP)]
    crashed_1 = proc.returncode == 1 and not any(ln.startswith("[FAIL]") for ln in out)
    if proc.returncode not in (0, 1) or crashed_1:
        why = " without a [FAIL] line" if crashed_1 else ""
        print(f"WARNING: checker exited {proc.returncode}{why}; the handoff was not validated")
        for ln in cut_stderr(proc.stderr or ""):
            print(f"  {ln}")
        return 3
    print(f"handoff check: exit {proc.returncode}")
    for ln in out[:CHECK_CAP]:
        print(f"  {ln}")
    if len(out) > CHECK_CAP:
        print(f"  ... +{len(out) - CHECK_CAP} more")
    return 0


def resume_block(args: list[str], branch: str | None, in_git: bool) -> int:
    drop_plan()  # read_plan_lines stores the new one; a resume that stores none keeps no older one
    after_all = AFTER_ALL in args
    token, selector, ignored = parse_args([arg for arg in args if arg != AFTER_ALL])
    explicit = bool(selector) and Path(selector).expanduser().is_file()
    path, warns, other, skipped = resolve_handoff(selector, RUN["project"])
    mismatch = None
    if path is not None and explicit:  # a path argument is not filtered, only compared
        key, shown = handoff_project(path.read_text(encoding="utf-8", errors="replace"))
        if key != path_key(RUN["project"]):
            mismatch = shown or "unknown"
    folder = RUN.get("handoff_folder", {})
    refused = None  # a file chosen from the project's handoff folder while that folder is refused
    if path is not None and folder.get("state") == "refused":
        try:
            path.resolve().relative_to((devenv_state().place_path(RUN["project"]) / "sessions").resolve())
            refused = folder["reason"]
        except (OSError, ValueError, RuntimeError):
            pass
    unrecorded, gate, before = handoff_gate_lines(path, after_all) if path is not None else (False, [], [])
    unrecorded_work, work = unrecorded_work_lines(path, after_all) if path is not None else (False, [])
    if work[:1] and gate[:1] and work[0].startswith(WORK_NOT_CHECKED_WARNING) and \
            gate[0] == NOT_CHECKED_WARNING + work[0][len(WORK_NOT_CHECKED_WARNING):]:
        work = []  # the same transcript failed the same way: the messages WARNING says it
    if mismatch:
        RUN["continue"] = "no (project mismatch)"
    elif refused:
        RUN["continue"] = f"no (handoff folder refused: {refused})"
    elif skipped:
        RUN["continue"] = "no (newer handoff skipped)"
    elif token:  # a continue argument says "continue here": unrecorded messages and work are handled, not a stop
        RUN["continue"] = f"yes ({token})"
    elif unrecorded:
        RUN["continue"] = UNRECORDED
    elif unrecorded_work:
        RUN["continue"] = UNRECORDED_WORK
    else:
        RUN["continue"] = "no"
    print(f"continue: {RUN['continue']}")
    if ignored:
        print(f"WARNING: ignored argument words: {' '.join(ignored)}")
    for warn in warns + skipped:
        print(warn)
    if path is None:
        print("handoff: none found for this project" + (f" matching {selector!r}" if selector else ""))
        if other:
            print(f"WARNING: newest handoff belongs to another project: {other}")
        return 1
    RUN["handoff"] = str(path)
    print(f"handoff: {path}")
    if mismatch:
        print(f"WARNING: handoff project differs: {mismatch}")
    for ln in gate + work + before:
        print(ln)
    read_plan_lines(path)
    age_days = (time.time() - path.stat().st_mtime) / 86400
    warn = "  WARNING: handoff is older than 7 days" if age_days > OLD_DAYS else ""
    print(f"handoff age: {age_days:.1f} days{warn}")
    rec = recorded_branch(path)
    if rec is None:
        print("handoff branch: not recorded")
    elif branch is None:
        print(f"handoff branch: {rec} (current unknown)")
    else:
        same = same_branch(rec, branch)
        print(f"handoff branch: {rec} -> {'same' if same else 'changed  WARNING: branch changed'}")
    if in_git:
        since_handoff(path)
    live_subagent_lines(path)
    return run_checker(path, in_git)


def valid_date(text: str) -> bool:
    try:
        return bool(DATE_RE.match(text)) and bool(date.fromisoformat(text))
    except ValueError:
        return False


def append_history(cwd: Path) -> int:
    """`--append-history`: stdin lines to the project's history file. All or nothing; known keys are skipped.
    Nothing is written while the project's handoff folder is refused."""
    RUN["handoff_folder"] = place = devenv_state().handoff_place(cwd)
    if place["state"] == "refused":
        sys.stderr.write(f"history: handoff folder refused ({place['reason']}); nothing written\n")
        return 2
    project = place["project"]
    RUN["project"] = project
    path = history_path(project)
    try:
        text = sys.stdin.buffer.read().decode("utf-8")
    except UnicodeDecodeError as exc:
        sys.stderr.write(f"history input is not valid UTF-8: {exc}\n")
        return 2
    rows: list[tuple[str, str]] = []
    for number, line in enumerate(text.split("\n"), 1):
        line = line.rstrip("\r")
        if not line.strip():
            continue
        fields = line.split(" · ")
        if len(fields) != 4:
            reason = f"expected 4 fields separated by ' · ', got {len(fields)}; use ',' inside a field"
        elif not valid_date(fields[0]):
            reason = "date is not YYYY-MM-DD"
        elif not fields[1].strip():
            reason = "empty key"
        else:
            rows.append((fields[1].strip(), line))
            continue
        sys.stderr.write(f"line {number}: {reason}\n")
        return 2
    problem = adopt_older_history(project) if place["state"] == "ok" else None
    if problem:
        sys.stderr.write(f"history: {problem}; nothing written\n")
        return 2
    try:
        existing = path.read_bytes() if path.is_file() else b""
    except OSError as exc:
        sys.stderr.write(f"history file not readable: {exc}\n")
        return 2
    seen = set()
    for old in existing.decode("utf-8", errors="replace").split("\n"):
        fields = old.split(" · ")
        if len(fields) >= 2:
            seen.add(fields[1].strip())
    fresh = []
    for key, line in rows:
        if key not in seen:
            seen.add(key)
            fresh.append(line)
    if fresh:
        lead = b"\n" if existing and not existing.endswith(b"\n") else b""
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("ab") as f:
                f.write(lead + "".join(f"{ln}\n" for ln in fresh).encode("utf-8"))
        except OSError as exc:
            sys.stderr.write(f"history file not written: {exc}\n")
            return 2
    print(f"history: appended {len(fresh)} · skipped {len(rows) - len(fresh)} · {path}")
    return 0


# --- `--carry`: the items of the two accumulated handoff sections go to the history file ---------------------
CARRY_SECTIONS = (("did-not-work", "What Did NOT Work"), ("discarded", "Discarded Hypotheses"))
CARRY_KEY_RE = re.compile(r"^(did-not-work|discarded|constraint|change)-[0-9a-f]{8}$")
CARRY_GOAL_KINDS = ("constraint", "change")  # the Constraints and Changes entries of the previous Goal (carried)
CARRY_POINTER_RE = re.compile(r" · L[1-9][0-9]*$")
CARRY_HISTORY_RE = re.compile(r"^History: (.+) · [0-9]+ entries$")
# the Korean word for "user" and the mark " (user decision)" built from it, spelled as code points
CARRY_USER_WORD = chr(0xC0AC) + chr(0xC6A9) + chr(0xC790)
CARRY_USER_MARK = " (" + CARRY_USER_WORD + " " + chr(0xACB0) + chr(0xC815) + ")"


def carry_key(kind: str, text: str) -> str:
    """The key of an item: its kind and 8 hex digits of the sha1 of its whole joined text (the one place that
    makes a key, for a new line and for the validity of an old one)."""
    return f"{kind}-{hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]}"


def carry_append(path: Path, payload: bytes) -> None:
    """The one place the history file is written: one O_APPEND write of all the bytes (a short write is an error)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab", buffering=0) as f:  # unbuffered append: one write call, which may come back short
        if f.write(payload) != len(payload):
            raise OSError("short write")


def carry_replace(path: Path, text: str) -> None:
    """Replace the file (links followed) by `text` in one step: a uniquely named temporary file in its folder, the
    permission bits copied, then os.replace. The temporary name does not end in the handoff candidates' suffix."""
    real = path.resolve()
    mode = os.stat(real).st_mode & 0o7777
    temp = real.with_name(f".{real.name}.{os.urandom(6).hex()}.carry")
    try:
        quiet = os.umask(0o077)  # the exclusive create below starts owner-only: no gap before the chmod
        try:
            stream = temp.open("xb")
        finally:
            os.umask(quiet)
        with stream as f:
            f.write(text.encode("utf-8"))
        os.chmod(temp, mode)
        os.replace(temp, real)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise


def carry_bounds(lines: list[str], name: str):
    """(first body line, end) of the first `## <name>...` section: its lines run to the next `## ` line or a
    line that is exactly `---` (or the end). None when the file has no such section."""
    for i, line in enumerate(lines):
        if line.startswith("## ") and line[3:].startswith(name):
            end = i + 1
            while end < len(lines) and not lines[end].startswith("## ") and lines[end] != "---":
                end += 1
            return i + 1, end
    return None


def carry_read(lines: list[str], start: int, end: int):
    """(items, History line index or None, first unknown line index or None) of one section body. An item is
    (first line, last line, joined text, has a pointer): the `- ` line plus the lines that follow it with exactly two
    spaces, each as a space and the line from its third character. Known lines: blank, items, their folded parts and
    one History line before the first item. The pointer flag is set only in a section that has a History line: the
    same ending in a section without one is part of the item text. Splitting is on newline only: a line with a CR
    is unknown."""
    spans, hist, bad, _ = carry_scan(lines, start, end)
    return [(a, b, t, hist is not None and CARRY_POINTER_RE.search(t) is not None) for a, b, t in spans], hist, bad


def carry_scan(lines: list[str], start: int, end: int):
    """carry_read's reading of one section body: ([first line, last line, joined text] of each item, History line
    index or None, first unknown line index or None, the indexes of the lines that are no item, no folded part of one
    and no History line)."""
    spans, hist, bad, prev, loose = [], None, None, "blank", []
    for i in range(start, end):
        line = lines[i]
        if line == "":
            kind = "blank"
        elif line.startswith("- "):
            kind = "item"
        elif prev in ("item", "cont") and line.startswith("  ") and len(line) > 2 and not line[2].isspace():
            kind = "cont"
        elif not spans and hist is None and CARRY_HISTORY_RE.match(line):
            kind = "history"
        else:
            kind = "bad"
        if kind == "bad" or "\r" in line:  # a CR makes any line unknown, an item line with a CR still counts as an item
            if bad is None:
                bad = i
        if kind == "item":
            spans.append([i, i, line])
        elif kind == "cont":
            spans[-1][1] = i
            spans[-1][2] += " " + line[2:]
        elif kind == "history":
            hist = i
        elif kind == "bad":
            loose.append(i)
        prev = kind
    return spans, hist, bad, loose


def carry_rows(data: bytes):
    """({key: [(line number, text)]} of the valid history lines, the second field of each other line). Lines are the
    pieces between newline bytes, numbered from 1; a valid one is UTF-8 with four ` · ` fields (the last runs to the
    end of the line) whose date is real, whose key is `<kind>-<8 hex>` with the kind of the third field, whose last
    field is not empty and hashes to the key."""
    pieces = data.split(b"\n")
    if pieces and pieces[-1] == b"":
        pieces.pop()
    valid, broken = {}, []
    for number, piece in enumerate(pieces, 1):
        try:
            row, strict = piece.decode("utf-8"), True
        except UnicodeDecodeError:
            row, strict = piece.decode("utf-8", errors="replace"), False
        cols = row.split(" · ", 3)
        match = CARRY_KEY_RE.match(cols[1]) if len(cols) == 4 else None
        if strict and match and valid_date(cols[0]) and match.group(1) == cols[2] and cols[3] \
                and carry_key(cols[2], cols[3]) == cols[1]:
            valid.setdefault(cols[1], []).append((number, cols[3]))
        elif len(cols) > 1:
            broken.append(cols[1])
    return valid, broken


def carry_find(valid: dict, key: str, text: str):
    """The number of the first valid history line with this key and text, or None."""
    return next((number for number, found in valid.get(key, []) if found == text), None)


def carry_short(text: str, quote) -> str | None:
    """The one-line form of an item text, to which the caller adds its pointer: `- **title**`, followed by the
    user-decision mark when the text holds a quotation (`quote` is the checker's QUOTE_RE) and the word for user.
    None when the text does not start with a bold title of 1 to 80 characters: such an item is not shortened."""
    if not text.startswith("- **"):
        return None
    end = text.find("**", 4)
    if not 4 < end <= 84:
        return None
    marked = quote.search(text) is not None and CARRY_USER_WORD in text
    return text[:end + 2] + (CARRY_USER_MARK if marked else "")


def carry_confirm(kind: str, joined: str, rows: dict, quote):
    """(key, whole text, line number) of the history line that the pointer ending `joined` names, or None when that
    line is not a valid one, has another kind or key, or holds a text that is neither what stands before the pointer
    nor shortens to it. `rows` maps the number of each valid history line to its (key, text)."""
    pointer = CARRY_POINTER_RE.search(joined)
    number = int(pointer.group(0)[4:])
    row = rows.get(number)
    if row is None:
        return None
    key, whole = row
    if carry_key(kind, whole) != key or joined[:pointer.start()] not in (whole, carry_short(whole, quote)):
        return None
    return key, whole, number


def carry_second(lines: list[str], name: str, after: int):
    """The index of the next `## <name>...` heading from index `after` on, or None (carry_bounds finds the first)."""
    return next((i for i in range(after, len(lines)) if lines[i].startswith("## ") and lines[i][3:].startswith(name)), None)


def carry_previous(lines: list[str], target: Path, find):
    """(the lines of the previous handoff, None) when the head of `lines` names one (`find` is the checker's
    continues_path); (None, None) when it names none; (None, message) when the file it names cannot be used."""
    try:
        prev = find(lines)
        if prev is None:
            return None, None
        if not under_handoffs(prev):
            return None, "chain: previous handoff is not under the handoffs folder"
        if prev.resolve() == target.resolve():
            return None, "chain: previous handoff is this file"
        return prev.read_bytes().decode("utf-8").split("\n"), None
    except (OSError, UnicodeDecodeError):
        return None, "chain: previous handoff cannot be read as UTF-8 text"


def carry_fail(message: str) -> int:
    sys.stderr.write(f"carry: {message}\n")
    return 2


def carry_chain_line(number: int, name: str, which: str, why: str) -> int:
    return carry_fail(f"chain: line {number} in the {name} section of {which} {why}; nothing written")


def carry_unknown(number: int, name: str) -> int:
    return carry_fail(f"line {number} in the {name} section is not an item, a folded part of one or the one History "
                      "line before the items; nothing written")


def carry(cwd: Path, target: str) -> int:
    """`--carry <handoff file>`: store the items of the two accumulated sections in the history file, then mark
    them in the file with their history line numbers; with a previous handoff, also store its items and the
    Constraints and Changes entries of its Goal (carried), without writing them back (module docstring). Exit 2
    with nothing changed in the handoff file on any failure, and with nothing written at all while the project's
    handoff folder is refused."""
    RUN["handoff_folder"] = place = devenv_state().handoff_place(cwd)
    if place["state"] == "refused":
        return carry_fail(f"handoff folder refused ({place['reason']}); nothing written")
    project = place["project"]
    RUN["project"] = project
    history = history_path(project)
    path = Path(target).expanduser()
    try:
        is_file = path.is_file()
    except OSError:
        is_file = False
    if not is_file:
        return carry_fail("the argument is not a file")
    if not under_handoffs(path):
        return carry_fail("the file is outside the handoffs folder")
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return carry_fail("the file is not valid UTF-8")
    except OSError as exc:
        return carry_fail(f"the file is not readable ({type(exc).__name__})")
    lines = text.split("\n")
    sections = []  # (kind, name, bounds, items, History line index, first unknown line index) of this file
    for kind, name in CARRY_SECTIONS:
        bounds = carry_bounds(lines, name)
        second = carry_second(lines, name, bounds[0]) if bounds else None
        if second is not None:
            return carry_chain_line(second + 1, name, "this file", "is a second heading of this name")
        items, hist, bad = carry_read(lines, *bounds) if bounds else ([], None, None)
        if items and bad is not None:
            return carry_unknown(bad + 1, name)
        sections.append((kind, name, bounds, items, hist, bad))
    # a secret-like value must not reach a history file that is only ever appended to: no check, no write
    checker = checker_module()
    check = getattr(checker, "secret_parts", None)
    quote = getattr(checker, "QUOTE_RE", None)
    find = getattr(checker, "continues_path", None)
    goal_of = getattr(checker, "goal_fields", None)
    goal_title = getattr(checker, "GOAL_SECTION", None)
    none_words = getattr(checker, "NONE_WORDS", None)
    split_goal = {"constraint": getattr(checker, "constraint_entries", None), "change": getattr(checker, "change_entries", None)}
    if check is None or quote is None or find is None or goal_of is None or goal_title is None or none_words is None \
            or None in split_goal.values():
        return carry_fail("secret check unavailable (check_handoff.py did not load); nothing written")
    prev, problem = carry_previous(lines, path, find)
    if problem is not None:
        return carry_fail(problem)
    earlier, masked = {}, [""] * len(prev or [])  # earlier: kind -> (items, History line index) of the previous file
    loose_entries = []  # (kind, line) of each line of the previous sections that is no item, stored as it is
    for kind, name, bounds, _, _, bad in sections:
        old_items, old_hist, old_bounds = [], None, carry_bounds(prev, name) if prev is not None else None
        if old_bounds is not None:
            second = carry_second(prev, name, old_bounds[0])
            if second is not None:
                return carry_chain_line(second + 1, name, "the previous handoff", "is a second heading of this name")
            old_items, old_hist, _ = carry_read(prev, *old_bounds)
            for i in carry_scan(prev, *old_bounds)[3]:  # not blank, a none word or the History line
                word = prev[i].strip()
                if word and (word[:-1] if word.endswith(".") else word).lower() not in none_words:
                    loose_entries.append((kind, prev[i]))
            masked[old_bounds[0]:old_bounds[1]] = prev[old_bounds[0]:old_bounds[1]]
            if old_items and bounds is None:
                return carry_fail(f"chain: section missing for {name}; nothing written")
            if old_items and bad is not None:
                return carry_unknown(bad + 1, name)
        earlier[kind] = (old_items, old_hist)
    # the Constraints and Changes entries of the previous Goal (carried), read as the checker reads them; its section
    # (heading to the next `## `) joins the masked lines, so a secret-like value there writes nothing either
    goal_entries = []  # (kind, entry text)
    goal_at = next((i for i, line in enumerate(prev or []) if line.strip() == f"## {goal_title}"), None)
    if goal_at is not None:
        goal_end = next((i for i in range(goal_at + 1, len(prev)) if prev[i].startswith("## ")), len(prev))
        masked[goal_at:goal_end] = prev[goal_at:goal_end]
        fields = goal_of(prev) or {}
        goal_entries = [(kind, entry) for kind, label in zip(CARRY_GOAL_KINDS, ("Constraints", "Changes"))
                        for entry in split_goal[kind](fields.get(label, "none"))]
    problems = check(lines + [f"History: {history} · {len(items)} entries" for _, _, _, items, _, _ in sections if items])
    if problems:
        for _, message in problems:
            sys.stderr.write(f"carry: {message}\n")
        return carry_fail("nothing written")
    problems = check(masked) if prev is not None else []  # the sections of the previous handoff, other lines blank
    if problems:
        for _, message in problems:
            sys.stderr.write(f"carry: chain: {message}\n")
        return carry_fail("nothing written")
    problem = adopt_older_history(project) if place["state"] == "ok" else None  # before the History lines are compared
    if problem:
        return carry_fail(f"{problem}; nothing written")
    for _, _, _, items, hist, _ in sections:
        if hist is not None and any(item[3] for item in items) \
                and not same_history_file(CARRY_HISTORY_RE.match(lines[hist]).group(1), history, project):
            return carry_fail("a History line names another history file than this project's; nothing written")
    for old_items, old_hist in earlier.values():
        if old_hist is not None and any(item[3] for item in old_items) \
                and not same_history_file(CARRY_HISTORY_RE.match(prev[old_hist]).group(1), history, project):
            return carry_fail("chain: previous handoff names another history file; nothing written")
    try:
        old = history.read_bytes() if history.is_file() else b""
    except OSError as exc:
        return carry_fail(f"history file not readable ({type(exc).__name__})")
    valid, broken = carry_rows(old)
    by_number = {number: (key, row) for key, found_rows in valid.items() for number, row in found_rows}
    # members[which, kind]: (first line, last line, key, whole text, has a confirmed pointer) per item; the number of
    # an item's history line goes to numbers[which, first line]
    here, there = "this file", "the previous handoff"
    members, numbers = {}, {}
    for which, groups in ((here, [(s[0], s[3]) for s in sections]), (there, [(k, v[0]) for k, v in earlier.items()])):
        for kind, items in groups:
            members[which, kind] = []
            for first, last, joined, pointed in items:
                if not pointed:
                    members[which, kind].append((first, last, carry_key(kind, joined), joined, False))
                    continue
                sure = carry_confirm(kind, joined, by_number, quote)
                if sure is None:
                    return carry_fail(f"pointer does not match: line {last + 1} of {which}; nothing written")
                numbers[which, first] = sure[2]
                members[which, kind].append((first, last, sure[0], sure[1], True))
    pending, fresh, targets, counts = {}, {}, [], {}

    def keep(kind, text):  # stored once, like an item: a key with a valid line of this text is not added again
        key = carry_key(kind, text)
        stored = valid.get(key, [])
        if pending.setdefault(key, text) != text or (stored and not any(t == text for _, t in stored)):
            return carry_fail(f"same key, different text for {key}; nothing written")
        if not stored:
            fresh.setdefault(key, (kind, text))
        return None

    for kind, _ in CARRY_SECTIONS:
        keys = set()
        for which in (there, here):
            for first, _, key, joined, pointed in members[which, kind]:
                if pointed:
                    continue
                keys.add(key)
                stored = valid.get(key, [])
                if pending.setdefault(key, joined) != joined or (stored and not any(t == joined for _, t in stored)):
                    return carry_fail(f"same key, different text for {key}; nothing written")
                targets.append((which, first, key, joined))
                if not stored:
                    fresh.setdefault(key, (kind, joined))
        for line_kind, line in loose_entries:  # a line of the previous section that is no item, as it is
            if line_kind == kind and keep(kind, line) is not None:
                return 2
        counts[kind] = (sum(1 for item in members[here, kind] if not item[4]),
                        sum(1 for item in members[here, kind] if item[4]),
                        sum(1 for added, _ in fresh.values() if added == kind),
                        sum(1 for other in broken if other in keys))
    for kind, entry in goal_entries:
        if keep(kind, entry) is not None:
            return 2
    rows =[f"{date.today().isoformat()} · {key} · {kind} · {joined}\n" for key, (kind, joined) in fresh.items()]
    if rows:
        lead = b"\n" if old and not old.endswith(b"\n") else b""
        try:
            carry_append(history, lead + "".join(rows).encode("utf-8"))
        except OSError as exc:
            return carry_fail(f"history file not written ({exc})")
    ranges = {}  # kind -> the history line numbers of the stored Constraints or Changes entries
    if targets or goal_entries or loose_entries:
        try:
            again, _ = carry_rows(history.read_bytes())
        except OSError as exc:
            return carry_fail(f"history file not readable ({type(exc).__name__})")
        for which, first, key, joined in targets:
            numbers[which, first] = carry_find(again, key, joined)
            if numbers[which, first] is None:
                return carry_fail("an item has no valid history line after the write; the handoff file is unchanged")
        for kind, entry in goal_entries + loose_entries:
            number = carry_find(again, carry_key(kind, entry), entry)
            if number is None:
                return carry_fail("an item has no valid history line after the write; the handoff file is unchanged")
            if kind in CARRY_GOAL_KINDS:
                ranges.setdefault(kind, []).append(number)
    # each section body: the lines before the first item of this file (History line replaced or added), then the items
    # of this file in their order, then the blank lines after the last one; an item of this file keeps the blank lines
    # that follow it. The items of the previous handoff are only in the history file and are not written back: a
    # section without items of this file is its History line between blank lines.
    bodies, taken, merged = {}, 0, 0
    for kind, name, bounds, _, hist, _ in sections:
        new, old_ones = members[here, kind], members[there, kind]
        keys = {member[2] for member in old_ones}  # items of one key are one item
        taken += len(keys)
        merged += len(old_ones) - len(keys)
        if not new and not old_ones:
            continue
        start, end = bounds
        entries = []
        for index, (first, last, _, _, pointed) in enumerate(new):
            chunk = lines[first:new[index + 1][0] if index + 1 < len(new) else last + 1]
            if not pointed:
                chunk[last - first] += f" · L{numbers[here, first]}"
            entries.append(chunk)
        head = f"History: {history} · {len(entries)} entries"
        flat = [line for entry in entries for line in entry]
        if new:
            before = lines[start:new[0][0]]
            if hist is not None:
                before[hist - start] = head
            else:
                before.append(head)
            bodies[start] = (end, before + flat + lines[new[-1][1] + 1:end])
        else:
            bodies[start] = (end, ["", head] + flat + [""])
    new_lines, at = [], 0
    for start in sorted(bodies):
        new_lines += lines[at:start] + bodies[start][1]
        at = bodies[start][0]
    new_lines += lines[at:]
    if "\n".join(new_lines) != text:
        try:
            carry_replace(path, "\n".join(new_lines))
        except OSError as exc:
            return carry_fail(f"handoff file not written ({exc})")
    chain = f" · chain taken={taken} merged={merged}" if prev is not None else ""
    chain += "".join(f" · {kind} L{min(ranges[kind])}-L{max(ranges[kind])}" for kind in CARRY_GOAL_KINDS if kind in ranges)
    print("carry: " + " · ".join(f"{kind} new={counts[kind][0]} kept={counts[kind][1]} stored={counts[kind][2]} "
                                 f"ignored={counts[kind][3]}" for kind, _ in CARRY_SECTIONS) + chain + f" · {history}")
    return 0


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    cwd = Path(argv[0]).expanduser().resolve()
    RUN["cwd"] = str(cwd)
    rest = argv[1:]
    if AFTER_ALL in rest:  # read with --resume wherever it stands; without --resume it is a usage error
        if "--resume" not in rest:
            print(__doc__)
            return 2
        rest.remove("--resume")
        rest.insert(0, "--resume")
    if rest[:1] == ["--append-history"]:
        if len(rest) > 1:
            print(__doc__)
            return 2
        return append_history(cwd)
    if rest[:1] == ["--carry"]:
        if len(rest) != 2:
            print(__doc__)
            return 2
        RUN["steps"] = "carry"
        return carry(cwd, rest[1])
    resume = bool(rest) and rest[0] == "--resume"
    if resume:
        RUN["steps"] = "resume"
    in_git, branch = state_block(cwd, with_diffstat=not resume)
    if not resume:
        session_lines()
        lean_line()
        budget_line(cwd)
        return 0
    lean_line()
    return resume_block(rest[1:], branch, in_git)


class _Tee:
    """Writes through to a stream and keeps a copy, so the run log gets the exact stdout lines."""

    def __init__(self, stream):
        self.stream, self.parts = stream, []

    def write(self, s):
        self.parts.append(s)
        return self.stream.write(s)

    def flush(self):
        self.stream.flush()

    def lines(self) -> list[str]:
        """Split on "\\n" only: splitlines() would also split on U+2028 and the like inside an indented line."""
        lines = "".join(self.parts).split("\n")
        return lines[:-1] if lines[-1] == "" else lines


def run_mode(argv: list[str]) -> str:
    """The run record's mode: `resume` for `--resume` first, or anywhere with `--after-all`; `append-history`;
    else `handoff`."""
    rest = argv[1:]
    if rest[:1] == ["--resume"] or (AFTER_ALL in rest and "--resume" in rest):
        return "resume"
    return "append-history" if rest[:1] == ["--append-history"] else "handoff"


def step_lines(printed: list[str], mode: str | None, code: int) -> list[str]:
    """The `read step:` lines of a --resume or --carry run (step_parts.py). Without that module they name the whole
    step file: when a line the module would look at was printed, or --carry wrote nothing."""
    if mode is None:
        return []
    carry_failed = mode == "carry" and code == 2
    try:
        spec = importlib.util.spec_from_file_location("step_parts", Path(__file__).with_name("step_parts.py"))
        parts = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(parts)
        return parts.resume_lines(printed) if mode == "resume" else parts.check_lines(printed, carry_failed)
    except Exception:
        seen = ("WARNING:", "continue: no (", "handoff check: exit 1") if mode == "resume" else ("WARNING:",)
        if not (carry_failed or any(ln.startswith(seen) for ln in printed)):
            return []
        skill, name = ("resume-handoff", "exceptions.md") if mode == "resume" else ("handoff", "fix.md")
        root = Path(__file__).absolute().parent.parent  # no resolve(): the path the skill's Read rule names
        return [f"{READ_STEP}{root / 'skills' / skill / 'steps' / name} (whole file)"]


def log_run(argv: list[str], code: int, lines: list[str]) -> None:
    """Append one run record; a failure only prints a WARNING line on stderr. The recorded lines go through the
    checker's redact (a Live subagents name can hold a token); without the checker the record keeps no line."""
    try:
        with contextlib.redirect_stdout(sys.stderr):  # stdout is already final; a load WARNING goes to stderr
            mod = checker_module()
        lines = mod.redact("\n".join(lines)).split("\n") if mod and lines else []
        spec = importlib.util.spec_from_file_location("run_log", Path(__file__).with_name("run_log.py"))
        run_log = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(run_log)
        reason = run_log.append_run(run_log.build_record(
            script="handoff_state.py", mode=run_mode(argv),
            cwd=RUN.get("cwd", str(Path.cwd())), toplevel=RUN.get("toplevel"), args=argv, exit_code=code,
            stdout_lines=lines, handoff=RUN.get("handoff"), cont=RUN.get("continue"), checker=RUN.get("checker"),
            project=RUN.get("project"),
        ))
    except Exception as exc:  # a missing or broken run_log.py never changes the result
        reason = f"{type(exc).__name__}: {exc}"
    if reason:
        sys.stderr.write(f"WARNING: run log not written: {reason}\n")


def run(argv: list[str]) -> int:
    """main() plus the `read step:` lines and the run log. An unexpected exception prints its traceback tail on
    stderr and exits 4."""
    RUN.pop("steps", None)
    tee = _Tee(sys.stdout)
    sys.stdout, code = tee, INTERNAL_ERROR
    try:
        code = main(argv)
    except Exception:
        tail = traceback.format_exc().rstrip("\n").splitlines()[-5:]
        sys.stderr.write("\n".join(tail) + "\n")
        code = INTERNAL_ERROR
    finally:
        sys.stdout = tee.stream
        for line in step_lines(tee.lines(), RUN.get("steps"), code):
            tee.write(line + "\n")
        log_run(argv, code, tee.lines())
    return code


if __name__ == "__main__":
    if sys.version_info < (3, 9):
        sys.stderr.write("handoff_state.py needs Python 3.9 or newer\n")
        raise SystemExit(2)
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    raise SystemExit(usage_log.command("handoff_state.py", lambda: run(sys.argv[1:])) if usage_log
                     else run(sys.argv[1:]))
