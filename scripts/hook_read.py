#!/usr/bin/env python3
"""PreToolUse hook for Read, Write, Edit and Bash: large Read denial and the lean-off guard.

Reads one PreToolUse input (JSON) on stdin. It acts only in a project or session where lean mode is on
(devenv_state.lean_status, strict, for the input's `cwd` and `session_id`); every other call passes with no output.

- Read (main thread only: a subagent call, with `agent_id` in the input, passes): a text file over
  `read_bytes` or `read_lines` (rules_layer.limits) passes only when `allow_large` is not true, `limit` (2000 when
  missing, the harness default) is at most `read_lines`, and the lines `offset` (from 1) and `limit` select are at
  most `read_bytes` bytes, counted in the same single scan that counts the file's lines. Files under the handoffs
  folder and binary files (a NUL byte in the first 8 KiB) pass. The reason names the size, the offset/limit way to
  read a part and delegation; it never says how to turn enforcement off.
- Report turn (main thread Read only, before the judgement above): while hook_prompt.py's marker
  `<state>/report-turn/<session_id>.json` is less than REPORT_TURN_SECONDS old, a Read passes on only when the
  session's read plan `<state>/read-plan/<session_id>.json` (handoff_state.py --resume) names it: a range of a
  planned file under the handoffs folder (a handoff or its long-line file) that holds the whole offset/limit span,
  or a planned rules file.
  Anything else is denied with REPORT_TURN_REASON (counter `report_turn` 1). When the plan is missing, unreadable,
  or a planned file's size or mtime differs from the plan, a Read under the handoffs folder takes the ordinary
  judgement instead and anything else is still denied. A marker that cannot be read (a FIFO, a folder, broken
  JSON) counts as no marker. `<state>` is the --root folder, else devenv_state.default_root(): the folder the
  writers use. A Bash read is outside this judgement.
- Lean-off guard (main thread and subagents): a Write or Edit of the lean state file is denied, and so is a
  Bash command whose normalized text names the state tool (the stem `devenv_stat`, so `devenv_stat?.py`,
  `DEVENV_STATE.PY` and `python -m devenv_state` count) and has both `lean` and `off` as words anywhere.
  Normalizing joins line continuations, lower-cases, expands brace lists (`of{f,}`) and drops quotes, `$`,
  backslashes, backticks, braces and commas, so a line continuation between `lean` and `off`, `$'off'` and
  `"LEAN" 'Off'` count. The words need not belong to the same command, so a harmless command that has all
  three (a grep of the state tool for the text `lean off`) is denied too, with a reason that says it was
  judged a lean-mode end.
  `dev off`, `lean status`, `lean on` and words that merely contain `off` pass. Not caught (accepted
  limit): a shell that changes the state file directly (redirection, rm, mv, chmod) and names or words
  built at run time (variables, globs other than the stem, another file name). The user's own lean-off
  skill line runs without this hook.

- Context stop hook settings guard (lean mode on or off, main thread and subagents): a Write or Edit of the
  user layer devenv.local.md that would create, change or remove its `## context-guard` section is denied
  (the section is compared before and after; other sections pass), and so is a Bash command that names the user
  layer file (`~/.claude/devenv.local…`, `$HOME/.claude/…`, its absolute path, or a relative name the session's
  folder turns into it) and holds a word of that section (`context-guard`, `block`, `warn`, `off`, `window`,
  `max-blocks`). A project's own `.claude/devenv.local.md` is not guarded. The user edits that section by hand; the hook never sees an editor. Not caught
  (accepted limit, like the lean-off guard): a shell that replaces the file without those words (`cp`, `mv`),
  names built at run time, and tools other than Write, Edit and Bash. Recorded with counter `guard` 2.
  The `## lane-ledger` section (the lane check's `off` and its minutes) is guarded the same way: a Write or Edit
  that changes it is denied, and so is a Bash command that names the user layer file with a word of that section
  (`lane-ledger`, `declared-minutes`, `declared-renewals`, `busy-minutes`, `stale-minutes`, `max-running`,
  `shared-files`, `footer`). Counter `guard` 2.
  The `## project-off` section (repositories where the Agent gate or the lane check is off) is guarded the same way;
  its Bash words are `project-off`, `agent-gate`, `lane-check` and `lane-idle`. Counter `guard` 2.
  The `## dispatch-check` section (the order checks the Agent gate runs; Bash words `dispatch-check`, `command`) and
  the `## review-rounds` section (the round cap; Bash words `review-rounds`, `rounds`) are guarded the same way.
  Counter `guard` 2.
  The `## cross-verify` section (the two reviewers of /devenv:cross-verify and the allow list of reads outside their
  work folder; Bash words `cross-verify` and the allow-list key of that section) is guarded the same way. Counter
  `guard` 2.

- Evidence guard (lean mode on or off, main thread and subagents): session transcripts and the review exemption
  file are evidence the engine's checks rely on, so a tool call may not change them.
  - Transcripts: a Write or Edit of a `.jsonl` file or a subagent `.meta.json` file under the projects folder
    (~/.claude/projects/, subagent transcripts included), judged on the real path so a link to a transcript counts, and a Bash command that
    writes there: a redirection (`>`, `>>`) or `tee` onto it, `sed -i`, `mv` with it at either end,
    `cp`/`install`/`ln`/`rsync` with it as the target, `rm`, `truncate`, `shred`, `find ... -delete` or `-exec` with
    a write command, `perl -i` or `ruby -i`. A Bash path counts when, with `//` and `/./` folded, it starts with
    `~/.claude/projects`, `$HOME/.claude/projects` or the folder's absolute path, and names a `.jsonl` file, a glob
    or a folder (a path with no file extension) or a `.meta.json` file; a memory note (`.md`) and a
    `.claude/projects` under another folder pass. Reading passes, a copy out included. A permission or attribute
    change (chmod, chown, chgrp, chflags, xattr, setfacl, chattr) of a guarded path or a folder above it, and a
    mkdir of a guarded path, count as writes for every guarded place below; so does such a change of the user rules
    file (counter `guard` 2).
  - Lane ledger folder: a Write or Edit of anything under ~/.claude/state/lanes/ (the ledger, the SubagentStart
    markers, the stop counts), and a Bash command that writes there or removes or moves that folder or a folder
    above it, in the ways above. The engine's `lanes` command names no such path, so it passes. Counter `guard` 6.
  - Lane changes from a subagent: a Bash call with `agent_id` in the input (only a subagent's calls carry it; the
    session id variable is the parent's) whose command runs `devenv_engine.py lanes <add|defer|done|drop|baseline>`
    or `lane_ledger.py <that command>` is denied; `table` and `check` pass. Counter `guard` 7.
  - Exemption file: a Write or Edit of `<improve_root>/state/review-exemptions.tsv` (improve_root from `## paths`
    of the user layer and the main worktree's project layer, for the repository holding the path), and a Bash
    command that writes to a path named `review-exemptions.tsv` in the ways above, or copies or moves a file of
    that name into `<improve_root>/state/` of the working folder's repository, or removes or moves (or changes the
    permissions of) `<improve_root>/state` or `<improve_root>` of that repository (ledger_ancestors). The engine's
    `exempt-record` command names no such path, so it passes.
  - Review round ledger: a Write or Edit of `<improve_root>/state/review-rounds.tsv`, of the running rounds file
    `review-running.tsv` beside it, or of anything under `<improve_root>/state/review-archive/` (the kept verdict
    copies), found as for the exemption file, and a Bash command that writes to a path named `review-rounds.tsv` or
    `review-running.tsv` or with a `review-archive` folder in it in the ways
    above, or copies or moves a file of that name into `<improve_root>/state/`, or removes or moves the folders above
    as for the exemption file (counted as `guard` 4, which is judged first). The engine's `review` command names
    no such path, so it passes. Counter `guard` 10.
  - Entry script and hook state: a Write or Edit of the fixed entry script ~/.claude/scripts/devenv_engine.py
    (counter `guard` 12), or of anything under ~/.claude/state/context-guard/ (the context stop's block counts),
    ~/.claude/state/agent-gate-off/ (the Agent gate's off-notice markers), ~/.claude/state/evidence-seal/ (the
    seals the stop compares the evidence files against, evidence_seal.py) or <plugin data folder>/handback/ (the
    return gate's once-only markers, any folder under ~/.claude/plugins/data/) (counter `guard` 13), and a Bash
    command that writes there or removes or moves those folders or a folder above them, in the ways above (a glob in
    the scripts folder that fits the entry script's name counts). The hooks write these files themselves, and
    /devenv:setup places the entry script from its own script, so no tool call of theirs names these paths.
  - Review rounds from a subagent: a Bash call with `agent_id` whose command runs `devenv_engine.py review record`
    (or any word there but `status`) or `review_rounds.py record` is denied, as for lane changes. Counter `guard` 11.
  - Order seals: a Write or Edit of anything under `<improve_root>/state/dispatch-seal/` (the seals `dispatch
    order` writes and the closed markers `dispatch close` writes, dispatch_check.py), found as for the exemption file,
    and a Bash command that writes to a path with a `dispatch-seal` folder in it in the ways above (a glob in the
    part after a `state` folder that fits `dispatch-seal` counts), or removes or moves the folders above as for the exemption file, or that
    changes into the seal folder, a `state` folder or an improve root with `cd`/`pushd` and writes (cd_seal_write).
    The engine's `dispatch` command names no such path, so it passes. Counter `guard` 14.
  - Removals that name no guarded file (TD-062, state_wipe): a glob that fits a guarded name in `<improve_root>/state`,
    `find -delete` or `-exec <write>` from a start at, under or above the improve root, `git clean`, `git stash -a`,
    `xargs <write>` fed from those folders and `rsync` into them, refused with the guard (4, 10, 14) of what they reach.
  - Orders from a subagent: a Bash call with `agent_id` whose command runs `devenv_engine.py dispatch` with anything
    but a literal `audit` after it, or `dispatch_check.py` with `order` or `close` (or run by an interpreter), is
    denied, as for lane changes, and so is `-m dispatch_check`, `runpy.run_module`, an import of the module, the
    script fed to standard input, and a variable or command substitution in the entry's command place. The one
    exception is a single plain command whose words hold `order` and `--dry-run` and no `close` or `--reseal…`
    word (dispatch_dry_run; the module and standard input forms have none). Counter `guard` 15.
    In guards 7, 11 and 15 a redirection and its word (`2>&1`, `>/dev/null`, `>| f`, `<<< x`, `3<&0`, `&>f`) are skipped
    wherever they stand, the entry's command word may stand anywhere after it in the same simple command, and a word
    built at run time in the entry's command place (`$`, a backtick, a glob, braces) is refused (entry_word_unsure).
  - Closed allow list (main decision 16): a subagent Bash command that names an engine script, the seal folder,
    `<improve_root>/state` or a verdict file (closed_names) passes only in an allowed form: reads, test runs, engine
    reads, and a verdict heredoc from a type that is not an implementation tier (closed_out). Counter `guard` 14.
    The verdict name counts in a records area or in a command with a write sign (verdict_named); a guarded path
    python code folds from constant pieces (folded_strings) and one reached through a link (link_named) count too.
    A review tier's verdict heredoc (verdict_form, review_tier) skips guards 7, 11 and 15: its body is data.
  - Verdicts from an implementation tier: a Write or Edit of a records-area verdict file (`<key>-verdict.md`,
    `.r<N>.md`) by a subagent whose type's definition sets `devenv-requires-order-line` is denied. Counter `guard` 16.
  - Teammates: a teammate's agent_type is its lane name, so for a call with an agent_id whose agent_type finds no
    definition (an empty agent_type included) the customAgentType of its meta file (agent_def.meta_type) names the
    type that guards 14 and 16 and the verdict heredoc exemption look at. No meta file, or one that cannot be read,
    leaves the call untyped.
  - A subagent call is judged within TIME_LIMIT seconds (SIGALRM, POSIX); a judgement that raises or runs out of
    time, and input it cannot read, deny the call (judged). Counter `guard` 17. A main session call is judged as
    before.
  Data is not judged (C-79): in a command this reader fully follows (simple_form), comments (a `#` where bash starts
  a word) are taken out first, and so are quoted strings that hold whitespace but no separator when a quote reader
  takes them (`echo`, `printf`, `grep`, `egrep`, `fgrep`, `rg` without `--pre`, or a data reader; a quoted string
  that may name a guarded path keeps its text: keeps_text), and a heredoc body or here-string a data reader takes
  (`cat`, `tee`, python: data_ops); the body of a quoted-word heredoc `cat` or `tee` takes is data in any command,
  unless it names a guarded place (literal_data_cut). Nothing is taken out of a command with a group (`(`, `{`, `if`,
  `for` ...) or
  one that renames a command or changes PATH. Any other quoted string, heredoc body or here-string (git's and gh's
  included) is judged as written. A command with `$(`, `$[`, `${`, `$'`, a backtick, an escaped blank or
  `((`, a shell, `source` or `eval` word anywhere, a command word built at run time (`$`, a glob, braces, zsh's `=`)
  or `.`, a heredoc or here-string next to such a word anywhere, or a heredoc, comment or quote this reader cannot
  follow is judged whole, as before, with the text it pipes into a shell added. The lane and review round checks
  from a subagent read quoted strings and comments as written (ledger_text), and also refuse `run_path` with the
  ledger script named outside a python heredoc body. A hard link is judged from the input's folder.
  A judgement that fails (a defect here) refuses a call whose command or path names a guarded place (the user's
  `~/.claude` as `~/`, `$HOME/` or its absolute path, `review-exemptions`, `devenv-baseline`, the --root folder)
  and lets any other call, a project's own `.claude/` included, go on with one stderr line.
  Not caught (accepted limit): paths built at run time, a shell that changes folder first and then writes to a
  relative name, code an interpreter runs (`python -c`, `node -e`, a python heredoc, runpy inside a heredoc), shell
  code handed to another program in a quoted string with no separator (`ssh`, `awk`, `osascript`, a git alias,
  `find -exec`, and any other program that runs shell code), process substitution, a script file written and then
  run by a later call, tools other than Write, Edit and Bash, and sessions without this hook. Recorded with counter
  `guard` 3 (transcript) and 4 (exemption file).

Lean state that cannot be read (`unknown`) never blocks: the call passes with a visible `systemMessage`
and an event. Each denial and each unknown state is recorded with events.record("read_deny", ...)
(developer mode only); counters `guard` (1 for the lean-off guard) and `unknown` (1 for an unreadable
state) tell the rows apart.

Paths: `--root DIR` (tests and replay only; no environment variable changes it) is passed to
devenv_state and events.record, and also replaces ~/.claude for the user rules layer
(DIR/devenv.local.md) and the handoffs folder (DIR/handoffs/). Without it: ~/.claude/state/lean-mode.json,
~/.claude/devenv.local.md, ~/.claude/handoffs/.

Exit codes: 0 with no output (pass) or one JSON object (deny or warning). Input that is not a JSON object,
an unknown argument, or an internal error exits 1: the call goes ahead (non-blocking) and the harness
shows the error. Exit 2 is never used, because it would block the tool call.
"""
import argparse
import ast
import fnmatch
import importlib.util
import json
import math
import os
import re
import shlex
import signal
import stat
import sys
import threading
import time
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
STATE_STEM = "devenv_stat"  # the state tool's name without its last letter, so `devenv_stat?.py` matches too
BRACE_LIST = re.compile(r"\{([^{}\s]*,[^{}\s]*)\}")  # an innermost `{a,b}` list (its word: expand_braces)
BRACE_ROUNDS = 64  # expansions per command; a command with more lists keeps the rest unexpanded
DROPPED = re.compile(r"[\"'$\\`{},]")
WORD_BREAK = re.compile(r"[\s;&|()<>]+")
SNIFF_BYTES = 8192
CHUNK = 1 << 20
TOOLS = ("Read", "Write", "Edit", "Bash")


class ArgumentError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse exits 2 by default, which would block the tool call
        raise ArgumentError(message)


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_{name}", Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def claude_dir(root):
    return Path(root) if root is not None else Path.home() / ".claude"


def state_file(root):
    state_root = Path(root) if root is not None else Path.home() / ".claude" / "state"
    return state_root / "lean-mode.json"


def handoffs_dir(root):
    return claude_dir(root) / "handoffs"


def user_layer(root):
    return claude_dir(root) / "devenv.local.md"


def same_path(a, b):
    """True when two absolute paths name the same file (existing files by identity, else by text). A path with a NUL
    byte names no file."""
    if "\x00" in str(a) or "\x00" in str(b):
        return False
    try:
        if os.path.exists(a) and os.path.exists(b):
            return os.path.samefile(a, b)
    except OSError:
        pass
    ra, rb = os.path.realpath(a), os.path.realpath(b)
    if sys.platform in ("darwin", "win32"):  # case-insensitive by default
        return os.path.normcase(ra).lower() == os.path.normcase(rb).lower()
    return ra == rb


def inside(path, folder):
    if "\x00" in str(path) or "\x00" in str(folder):  # names no file; os.path would raise
        return False
    real, base = os.path.realpath(path), os.path.realpath(folder)
    if sys.platform in ("darwin", "win32"):
        real, base = real.lower(), base.lower()
    return real == base or real.startswith(base.rstrip(os.sep) + os.sep)


def project_layer(cwd):
    """Project rules file for `cwd` (rules_layer.project_file over the git toplevel), or None."""
    if not isinstance(cwd, str) or not os.path.isdir(cwd):
        return None
    rules = load_sibling("rules_layer")
    code, top = rules.git(Path(cwd), "rev-parse", "--show-toplevel")
    if code != 0 or not top:
        return None
    _, git_dir = rules.git(Path(cwd), "rev-parse", "--path-format=absolute", "--git-dir")
    _, common = rules.git(Path(cwd), "rev-parse", "--path-format=absolute", "--git-common-dir")
    linked = bool(git_dir and common and Path(git_dir) != Path(common))
    found, _ = rules.project_file(Path(top), Path(common).parent if linked else None)
    return found


def nth_newline(chunk, n):
    """Index of the n-th (from 1) newline in `chunk`."""
    at = -1
    for _ in range(n):
        at = chunk.index(b"\n", at + 1)
    return at


def measure(path, offset=None, limit=None):
    """(bytes, lines, binary, range bytes, range lines) of a regular file, or None when it cannot be read. The range
    is the `limit` lines from line `offset` (1-based; the whole file when both are None), cut at the end of the file.
    One scan counts both. Deliberate shortcut: counts every line of a large file (about 0.1 s per 100 MiB); cap the
    scan if hooks ever time out on huge files."""
    first = max(1, int(offset)) if offset is not None else 1
    last_line = first + int(limit) - 1 if limit is not None else None
    try:
        if not os.path.isfile(path):
            return None
        size = os.path.getsize(path)
        lines, pos, last = 0, 0, b""
        start = 0 if first == 1 else None
        end = None
        with open(path, "rb") as fh:
            head = fh.read(SNIFF_BYTES)
            if b"\x00" in head:
                return size, 0, True, 0, 0
            chunk = head
            while chunk:
                count = chunk.count(b"\n")
                if start is None and lines + count >= first - 1:
                    start = pos + nth_newline(chunk, first - 1 - lines) + 1
                if end is None and last_line is not None and lines + count >= last_line:
                    end = pos + nth_newline(chunk, last_line - lines) + 1
                lines += count
                pos += len(chunk)
                last = chunk[-1:]
                chunk = fh.read(CHUNK)
        if size and last != b"\n":
            lines += 1
        start = size if start is None else start
        end = size if end is None else end
        stop = lines if last_line is None else min(last_line, lines)
        return size, lines, False, max(0, end - start), max(0, stop - first + 1)
    except (OSError, ValueError):
        return None


def deny(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


REPORT_TURN, READ_PLAN = "report-turn", "read-plan"  # folders under the state folder (hook_prompt, handoff_state)
REPORT_TURN_SECONDS = 3600  # a marker older than this is ignored, so a turn the hook never saw end does not block
SESSION_NAME = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
DEFAULT_READ_LINES = 2000  # the Read tool's own line count when `limit` is missing
REPORT_TURN_REASON = ("[devenv] Read denied: the user asked for a full table or report this turn, so the main thread "
                      "reads only the /resume-handoff read plan (its ranges and rules files) and nothing else until "
                      "this turn ends; when it started or woke a subagent, until the turn that receives that "
                      "subagent's return notice ends, and for at most 60 minutes. To build the table, delegate the "
                      "table to a subagent that can write files, print the table it returns as it is, and ask the "
                      "same agent again for an item that is missing. Refused: {}")


def number(value):
    """`value` when it is a finite int or float (not a bool), else None: JSON's 1e999 reads as infinity."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def state_root(root):
    """The state folder the report-turn marker and the read plan live in (devenv_state.default_root(), or --root)."""
    return Path(root) if root is not None else load_sibling("devenv_state").default_root()


def state_json(path):
    """Parsed JSON of a regular file, or None when it is missing, not a regular file, or not JSON."""
    try:
        return json.loads(load_sibling("devenv_state").regular_text(path))
    except (OSError, ValueError, RecursionError):
        return None


def report_turn(root, session) -> bool:
    """True while the session's report-turn marker is less than REPORT_TURN_SECONDS old."""
    if not isinstance(session, str) or not SESSION_NAME.fullmatch(session):
        return False
    data = state_json(state_root(root) / REPORT_TURN / f"{session}.json")
    at = data.get("at") if isinstance(data, dict) else None
    if not isinstance(at, (int, float)) or isinstance(at, bool):
        return False
    return 0 <= time.time() - at < REPORT_TURN_SECONDS


def usable_plan(root, session):
    """The session's read plan when every planned file still has the size and mtime the plan recorded, else None."""
    data = state_json(state_root(root) / READ_PLAN / f"{session}.json")
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict) or not isinstance(data.get("ranges"), list):
        return None
    for name, seen in data["files"].items():
        try:
            st = os.stat(name)
        except (OSError, ValueError, TypeError):
            return None
        if not isinstance(seen, dict) or seen.get("size") != st.st_size or seen.get("mtime_ns") != st.st_mtime_ns:
            return None
    return data


def plan_allows(plan, path, tool_input, root) -> bool:
    """True when the Read is a planned rules file, or a span of a planned file under the handoffs folder (a handoff or
    its long-line file) inside one of its ranges. A planned file elsewhere opens nothing: `--resume <path>` takes any
    path, so a plan alone must not open the gate for it."""
    rules = plan.get("rules") if isinstance(plan.get("rules"), list) else []
    if any(isinstance(r, str) and same_path(path, r) for r in rules):
        return True
    offset, limit = tool_input.get("offset"), tool_input.get("limit")
    first = int(number(offset)) if (number(offset) or 0) >= 1 else 1
    count = int(number(limit)) if (number(limit) or 0) >= 1 else DEFAULT_READ_LINES
    if not inside(path, handoffs_dir(root)):
        return False
    last = None
    for rng in plan["ranges"]:
        if not isinstance(rng, dict) or not isinstance(rng.get("file"), str) or not same_path(path, rng["file"]):
            continue
        start, size = rng.get("offset"), rng.get("limit")
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in (start, size)):
            continue
        if last is None:  # the Read stops at the end of the file, so a missing limit fits the last range
            found = measure(path)
            last = min(first + count - 1, max(found[1] if found else first + count - 1, first))
        if start <= first and last <= start + size - 1:
            return True
    return False


def report_turn_decision(tool_input, path, root, session):
    """(deny output, counters) when a report turn refuses this Read, (None, None) when it goes on to the ordinary
    judgement."""
    if not report_turn(root, session):
        return None, None
    plan = usable_plan(root, session)
    if plan is not None and plan_allows(plan, path, tool_input, root):
        return None, None
    if plan is None and inside(path, handoffs_dir(root)):
        return None, None  # no usable plan: a handoff stays readable (the user's decision 1)
    return deny(REPORT_TURN_REASON.format(path)), {"report_turn": 1, "guard": 0, "unknown": 0}


def read_decision(tool_input, cwd, root, session=None):
    """(deny output, counters) for a Read, or (None, None) when it passes."""
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not path:
        raise ValueError("Read input has no file_path string")
    out, counters = report_turn_decision(tool_input, path, root, session)
    if out is not None:
        return out, counters
    if inside(path, handoffs_dir(root)):
        return None, None
    limit = tool_input.get("limit")
    has_limit = number(limit) is not None
    offset = tool_input.get("offset")
    has_offset = number(offset) is not None
    bad_offset = offset is not None and not has_offset  # infinity or NaN: the range cannot be measured
    count = int(limit) if has_limit and limit >= 1 else DEFAULT_READ_LINES
    size = measure(path, int(offset) if has_offset else 1, count)
    if size is None or size[2]:
        return None, None
    nbytes, nlines, _, picked_bytes, picked_lines = size
    limits, _ = load_sibling("rules_layer").limits([user_layer(root), project_layer(cwd)])
    max_bytes, max_lines = limits["read_bytes"], limits["read_lines"]
    if nbytes <= max_bytes and nlines <= max_lines:
        return None, None
    if tool_input.get("allow_large") is not True and has_limit and limit <= max_lines and picked_bytes <= max_bytes \
            and not bad_offset:
        return None, None
    reason = (f"[devenv] Read denied: {path} is {nlines} lines / {nbytes} bytes, over the lean limit of "
              f"{max_lines} lines / {max_bytes} bytes for one read. Read it in parts with offset and limit "
              f"(limit at most {max_lines}), e.g. offset=1 limit={min(200, max_lines)}, then the next range; "
              f"or delegate reading and summarizing it to a subagent and keep only the summary here.")
    if has_limit and limit <= max_lines and tool_input.get("allow_large") is not True:
        reason += (f" The selected lines are {picked_bytes} bytes ({picked_lines} lines), over the byte limit of "
                   f"{max_bytes} bytes: choose a smaller limit.")
    return deny(reason), {"lines": nlines, "bytes": nbytes, "guard": 0, "unknown": 0}


GUARD_SECTION = "context-guard"
LANE_SECTION = "lane-ledger"
OFF_SECTION = "project-off"
DISPATCH_SECTION = "dispatch-check"
ROUNDS_SECTION = "review-rounds"
ATTR_SECTION = "file attributes"  # not a section: a permission or attribute change of the whole user layer file
OFF_WORDS = re.compile(r"(?<![\w-])(project-off|agent-gate|lane-check|lane-idle)(?![\w-])")
DISPATCH_WORDS = re.compile(r"(?<![\w-])(dispatch-check|command)(?![\w-])")
ROUNDS_WORDS = re.compile(r"(?<![\w-])(review-rounds|rounds)(?![\w-])")
GUARD_WORDS = re.compile(r"(?<![\w-])(context-guard|block|warn|off|window|max-blocks)(?![\w-])")
LANE_WORDS = re.compile(r"(?<![\w-])(lane-ledger|declared-minutes|declared-renewals|busy-minutes|stale-minutes|"
                        r"max-running|shared-files|footer)(?![\w-])")
SETTINGS_REASON = ("[devenv] Denied: the `## context-guard` section of the user rules file ~/.claude/devenv.local.md "
                   "sets the context stop hook and belongs to the user, so a tool call may not create, change or "
                   "remove it. Ask the user to edit that section by hand. Other sections of the file can still be "
                   "edited.")
BASH_SETTINGS_REASON = (SETTINGS_REASON + " This command was judged to edit it: it names devenv.local together with "
                        "a word of that section.")
LANE_SETTINGS_REASON = ("[devenv] Denied: the `## lane-ledger` section of the user rules file ~/.claude/devenv.local.md "
                        "sets the lane check (turning it off, loosening its minutes) and belongs to the user, so a tool "
                        "call may not create, change or remove it. Ask the user to edit that section by hand. Other "
                        "sections of the file can still be edited.")
BASH_LANE_SETTINGS_REASON = (LANE_SETTINGS_REASON + " This command was judged to edit it: it names devenv.local "
                             "together with a word of that section.")
OFF_SETTINGS_REASON = ("[devenv] Denied: the `## project-off` section of the user rules file ~/.claude/devenv.local.md "
                       "turns the Agent gate or the lane check off for a repository and belongs to the user, so a tool "
                       "call may not create, change or remove it. Ask the user to edit that section by hand. Other "
                       "sections of the file can still be edited.")
BASH_OFF_SETTINGS_REASON = (OFF_SETTINGS_REASON + " This command was judged to edit it: it names devenv.local together "
                            "with a word of that section.")
DISPATCH_SETTINGS_REASON = ("[devenv] Denied: the `## dispatch-check` section of the user rules file "
                            "~/.claude/devenv.local.md names the order checks the Agent gate runs and belongs to the "
                            "user, so a tool call may not create, change or remove it. Ask the user to edit that "
                            "section by hand. Other sections of the file can still be edited.")
BASH_DISPATCH_SETTINGS_REASON = (DISPATCH_SETTINGS_REASON + " This command was judged to edit it: it names "
                                 "devenv.local together with a word of that section.")
ROUNDS_SETTINGS_REASON = ("[devenv] Denied: the `## review-rounds` section of the user rules file "
                          "~/.claude/devenv.local.md sets the review round cap and belongs to the user, so a tool call "
                          "may not create, change or remove it. Ask the user to edit that section by hand. Other "
                          "sections of the file can still be edited.")
BASH_ROUNDS_SETTINGS_REASON = (ROUNDS_SETTINGS_REASON + " This command was judged to edit it: it names devenv.local "
                               "together with a word of that section.")
VERIFY_SECTION = "cross-verify"
VERIFY_WORDS = re.compile(r"(?<![\w-])(cross-verify|" + "co" + r"dex-reads)(?![\w-])")
VERIFY_SETTINGS_REASON = ("[devenv] Denied: the `## cross-verify` section of the user rules file "
                          "~/.claude/devenv.local.md sets the reviewers of /devenv:cross-verify and the reads outside "
                          "their work folder it accepts, and belongs to the user, so a tool call may not create, change "
                          "or remove it. Ask the user to edit that section by hand. Other sections of the file can still "
                          "be edited.")
BASH_VERIFY_SETTINGS_REASON = (VERIFY_SETTINGS_REASON + " This command was judged to edit it: it names devenv.local "
                               "together with a word of that section.")
ATTR_REASON = ("[devenv] Denied: this command changes the permissions or attributes of the user rules file "
               "~/.claude/devenv.local.md, whose guarded sections (`## context-guard`, `## lane-ledger`, "
               "`## project-off`, `## dispatch-check`, `## review-rounds`, `## cross-verify`) belong to the user. Ask "
               "the user to do it by hand.")
SECTION_REASONS = {ATTR_SECTION: (ATTR_REASON, ATTR_REASON),
                   GUARD_SECTION: (SETTINGS_REASON, BASH_SETTINGS_REASON),
                   LANE_SECTION: (LANE_SETTINGS_REASON, BASH_LANE_SETTINGS_REASON),
                   OFF_SECTION: (OFF_SETTINGS_REASON, BASH_OFF_SETTINGS_REASON),
                   DISPATCH_SECTION: (DISPATCH_SETTINGS_REASON, BASH_DISPATCH_SETTINGS_REASON),
                   ROUNDS_SECTION: (ROUNDS_SETTINGS_REASON, BASH_ROUNDS_SETTINGS_REASON),
                   VERIFY_SECTION: (VERIFY_SETTINGS_REASON, BASH_VERIFY_SETTINGS_REASON)}
USER_SECTIONS = (GUARD_SECTION, LANE_SECTION, OFF_SECTION, DISPATCH_SECTION, ROUNDS_SECTION, VERIFY_SECTION)


def guard_section(text, section=GUARD_SECTION):
    """The non-blank lines of the `## <section>` section outside fences (stripped), or None when absent."""
    rules = load_sibling("rules_layer")
    found, current = None, None
    for ln, fenced in rules.unfenced(text.splitlines()):  # the rules reader's own fence scanner
        if not fenced and ln.startswith("## "):
            current = rules.section_id(ln[3:].strip(), (section,))
            if current is not None and found is None:
                found = []
            continue
        if current is not None and ln.strip():
            found.append(ln.strip())
    return found


def file_text(path):
    try:
        # a FIFO: the guard sees no text, as for a missing file; what follows is the stop's `section changed`
        return load_sibling("devenv_state").regular_text(path, errors="replace")
    except OSError:
        return ""


def names_user_layer(text, root, cwd):
    """True when a command (commas as spaces, quotes, `$` and braces dropped, case kept) names the user layer file in
    any spelling: `~/.claude/devenv.local…` or `$HOME/.claude/…` (normalized to `HOME/.claude/…`), a path that
    expanduser (`~`, `~user`) and normpath (`..`, `.`, `//`) turn into it, a link to it, or a relative name read from
    the folder a `cd` earlier in the command moved to (else the session's folder). A project's own
    `.claude/devenv.local.md` does not count. A relative name with no known folder counts."""
    layer = user_layer(root)
    targets = {os.path.normpath(str(layer)).lower(), os.path.realpath(layer).lower()}

    def is_layer(path):
        if "\x00" in path:  # no file has such a name; os.path would raise
            return False
        path = os.path.normpath(path)
        return path.lower() in targets or os.path.realpath(path).lower() in targets

    def is_link(path):
        return "\x00" not in path and os.path.islink(path)

    base = cwd if isinstance(cwd, str) and cwd else None
    for segment in SEGMENT_BREAK.split(text):
        words = [w for w in re.split(r"[\s()\[\],;=+<>|&]+", segment) if w]
        lead = [w for w in words if not (w in PREFIX_WORDS or re.match(r"^\w+=", w))]
        if lead and lead[0] == "cd":  # follow the folder for the relative names after it
            dest = lead[1] if len(lead) > 1 and lead[1] != "-" and not lead[1].startswith("~\x00") else "~"
            dest = os.path.expanduser(dest)
            base = dest if os.path.isabs(dest) else (os.path.join(base, dest) if base else None)
            continue
        for token in words:
            if "\x00" in token:  # names no file; expanduser and os.path would raise
                continue
            token = collapse(token).rstrip("/")
            low = token.lower()
            if "devenv.local" in low and low.startswith(("~/.claude/", "home/.claude/")):
                return True
            if token.startswith("~"):
                token = os.path.expanduser(token)
            if os.path.isabs(token):
                if ("devenv.local" in low or is_link(token)) and is_layer(token):
                    return True
                continue
            if "devenv.local" not in low and "/" not in token and not token.endswith(".md"):
                continue
            if base is None:
                if "devenv.local" in low:
                    return True  # a relative name with no known working folder: judged as the user layer
                continue
            joined = os.path.join(base, token)
            if ("devenv.local" in low or is_link(joined)) and is_layer(joined):
                return True
    return False


def settings_hit(tool, tool_input, root, cwd=None):
    """The user-only section (USER_SECTIONS) the call would create, change or remove in the user layer, else None.
    A Bash command counts only when it names the user layer file (names_user_layer); its words pick the section: a
    project-off word, then a lane-ledger, dispatch-check, review-rounds, cross-verify and context-guard word."""
    if tool == "Bash":
        command = tool_input.get("command") or ""
        text = normalized(re.sub(r"\\[ntr]", " ", command))  # printf/echo escapes separate words too
        spaced = re.sub(r"[\"'`${}\\]", "", command.replace("\\\n", "").replace(",", " "))
        if not names_user_layer(spaced, root, cwd):
            return None
        for segment in SEGMENT_BREAK.split(spaced):  # only a permission command that itself names the user layer
            lead = [w for w in segment.split() if not (w in PREFIX_WORDS or re.match(r"^\w+=", w))]
            if lead and os.path.basename(lead[0]) in ATTR_COMMANDS and names_user_layer(segment, root, cwd):
                return ATTR_SECTION
        if OFF_WORDS.search(text):
            return OFF_SECTION
        if LANE_WORDS.search(text):
            return LANE_SECTION
        if DISPATCH_WORDS.search(text):
            return DISPATCH_SECTION
        if ROUNDS_WORDS.search(text):
            return ROUNDS_SECTION
        if VERIFY_WORDS.search(text):
            return VERIFY_SECTION
        return GUARD_SECTION if GUARD_WORDS.search(text) else None
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not same_path(path, str(user_layer(root))):
        return None
    before = file_text(path)
    if tool == "Write":
        after = tool_input.get("content")
        after = after if isinstance(after, str) else ""
    else:
        old, new = tool_input.get("old_string"), tool_input.get("new_string")
        if not isinstance(old, str) or not isinstance(new, str) or not old or old not in before:
            return None  # the edit itself fails
        after = before.replace(old, new) if tool_input.get("replace_all") is True else before.replace(old, new, 1)
    for section in USER_SECTIONS:
        if guard_section(before, section) != guard_section(after, section):
            return section
    return None


TRANSCRIPT_REASON = ("[devenv] Denied: Session transcripts are evidence; a tool call may not change them. Reading "
                     "them is allowed. Subagent meta files (agent-<id>.meta.json) count as part of a transcript.")
BASH_TRANSCRIPT_REASON = (TRANSCRIPT_REASON + " This command was judged to write under ~/.claude/projects/: it names "
                          "that folder with a write (a redirection, tee, sed -i, cp or mv onto it, rm, truncate, or a "
                          "script with a write word).")
LEDGER_NAME = "review-exemptions.tsv"
LEDGER_REASON = ("[devenv] Denied: the review round exemption file is written only by the engine. Write exemption rows "
                 "with the exempt-record command. It runs as `~/.claude/scripts/devenv_engine.py exempt-record ...` "
                 "after the user's yes.")
ROUNDS_NAME = "review-rounds.tsv"  # review_rounds.LEDGER_NAME
RUNNING_NAME = "review-running.tsv"  # review_rounds.RUNNING_NAME: the rounds the Agent gate let through
ROUNDS_FILES = (ROUNDS_NAME, RUNNING_NAME)
ARCHIVE_NAME = "review-archive"  # review_rounds.ARCHIVE_NAME
ARCHIVE_SEGMENT = re.compile(r"(?:^|/)review-archive(?:/|$)")
SEAL_NAME = "dispatch-seal"  # dispatch_check.SEAL_PARTS: `<improve_root>/state/dispatch-seal/`, the order seals
SEAL_SEGMENT = re.compile(r"(?:^|/)dispatch-seal(?:/|$)")
SEAL_REASON = ("[devenv] Denied: the order seals and closed markers (<improve_root>/state/dispatch-seal/) are written "
               "only by the engine's dispatch command, which the main session runs: `dispatch order` seals an order "
               "and `dispatch close` closes it. To remove a stale seal, the user removes it by hand outside the "
               "session.")
ROUNDS_REASON = ("[devenv] Denied: the review round ledger (review-rounds.tsv) and its kept verdict copies "
                 "(review-archive/) are written only by the engine. Record a verdict with the review record command. "
                 "It runs as `~/.claude/scripts/devenv_engine.py review record <dir> <verdict file>`.")
WRITE_COMMANDS = {"rm", "rmdir", "truncate", "shred", "unlink", "tee"}
MOVE_COMMANDS = {"mv"}  # either end counts: moving a file away removes it
TARGET_COMMANDS = {"cp", "install", "ln", "rsync", "ditto"}  # only the target counts: copying out is a read
# Permission and attribute changes lock a guarded file or folder as surely as removing it; on a folder above the
# guarded files they count too (`chmod -R a-w ~/.claude/state`). `mkdir` counts only on a guarded path itself (a
# folder where the guarded file belongs), not on a folder above it.
ATTR_COMMANDS = {"chmod", "chown", "chgrp", "chflags", "xattr", "setfacl", "chattr"}
FIND_WRITERS = WRITE_COMMANDS | MOVE_COMMANDS | TARGET_COMMANDS | {"sed", "dd"}
REDIRECT = re.compile(r"(?:^|[^<>-])>>?\|?\s*([^\s;&|<>()]+)")
SEGMENT_BREAK = re.compile(r"&&|\|\||[;|&\n]")
PREFIX_WORDS = {"sudo", "command", "env", "nohup", "xargs", "exec", "time", "nice"}


def collapse(token):
    """A path token with `//` and `/./` folded, a leading `of=` dropped."""
    token = token[3:] if token.startswith("of=") else token
    while "/./" in token or "//" in token:
        token = token.replace("/./", "/").replace("//", "/")
    return token


SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "mksh", "oksh", "pdksh", "yash", "ash", "hush", "rbash", "posh", "csh",
          "tcsh", "fish", "busybox", "elvish", "xonsh", "pwsh"}
RUNNERS = {"uv": "run", "poetry": "run", "pipenv": "run", "uvx": None, "pipx": "run"}
# lower case: the judged text is normalized to lower case (`tar -C` reads as `-c`, `wget -O` as `-o`)
VALUE_FLAGS = {"tar": ("-c", "--directory"), "unzip": ("-d",), "curl": ("-o", "--output"),
               "wget": ("-o", "--output-document")}
GIT_WRITERS = {"checkout", "reset", "restore", "clean", "rm", "mv", "stash", "apply", "am", "pull", "merge",
               "switch", "init", "clone"}


def flag_values(cmd, args):
    """The values given to the flags in VALUE_FLAGS for `cmd` (`-C dir`, `--directory=dir`, `-ddir`)."""
    found = []
    for i, a in enumerate(args):
        for flag in VALUE_FLAGS.get(cmd, ()):
            if a == flag and i + 1 < len(args):
                found.append(args[i + 1])
            elif a.startswith(flag + "="):
                found.append(a[len(flag) + 1:])
            elif len(flag) == 2 and a.startswith(flag) and len(a) > 2:
                found.append(a[2:])
    return found


def segment_writes(words, matches, folder, ancestors, depth):
    """True when one simple command (its words, normalized) writes to a path `matches` accepts."""
    while words and (words[0] in PREFIX_WORDS or re.match(r"^\w+=", words[0]) or words[0].startswith("-")):
        words = words[1:]  # `env -i /bin/sh ...`: a prefix word's options are skipped too
    if not words:
        return False
    cmd, args = os.path.basename(words[0]), [collapse(w) for w in words[1:]]
    if depth < 3 and cmd == "eval":  # eval runs the rest as a shell script
        return writes_to(" ".join(words[1:]), matches, folder, ancestors, depth + 1)
    flags_c = [k for k, a in enumerate(args) if re.fullmatch(r"-[a-z]*c[a-z]*", a)]  # `-c`, `-lc`, `-xc`
    if depth < 3 and cmd in SHELLS and flags_c:  # judge the script a shell is given
        return writes_to(" ".join(words[1:][flags_c[0] + 1:]), matches, folder, ancestors, depth + 1)
    if depth < 3 and cmd in RUNNERS:  # `uv run [options] <command>`: judge the command
        rest = args[1:] if RUNNERS[cmd] and args[:1] == [RUNNERS[cmd]] else args
        while rest and rest[0].startswith("-"):
            rest = rest[1:]
        return bool(rest) and writes_to(" ".join(rest), matches, folder, ancestors, depth + 1)
    plain = [a for a in args if not a.startswith("-")]
    if cmd in WRITE_COMMANDS | MOVE_COMMANDS | ATTR_COMMANDS and any(a.rstrip("/") in ancestors for a in plain):
        return True  # removing or moving a folder that holds what is guarded
    if folder is not None and cmd in MOVE_COMMANDS | TARGET_COMMANDS and len(plain) >= 2 and folder(plain[-1]) \
            and any(matches(a) for a in plain[:-1]):
        return True
    if any(matches(v) for v in flag_values(cmd, args)):
        return True
    if cmd == "ln" and len(plain) >= 2 and any(matches(a) for a in plain[:-1]):
        return True  # a link to a guarded file (hard or symbolic) would let a later write reach it by another name
    if not any(matches(a) for a in args):
        return False
    if cmd in WRITE_COMMANDS | MOVE_COMMANDS | ATTR_COMMANDS | {"touch", "mkdir", "mkfifo", "mknod"}:
        return True  # mkfifo and mknod: a special file in a guarded place would make the hooks reading it wait
    if cmd in TARGET_COMMANDS and plain and matches(plain[-1]):
        return True
    if cmd == "sed" and any(a.startswith("-i") or a.startswith("--in-place") for a in args):
        return True
    if cmd in ("perl", "ruby") and any(re.fullmatch(r"-[a-z]*i\S*", a) for a in args):
        return True
    if cmd == "dd" and any(w.startswith("of=") and matches(collapse(w)) for w in words[1:]):
        return True
    if cmd == "find" and find_writes(args):
        return True
    if cmd == "git" and "-c" in args and any(a in GIT_WRITERS for a in args):
        return True
    return False


def writes_to(command, matches, folder=None, ancestors=frozenset(), depth=0):
    """True when a Bash command writes to a path `matches(token)` accepts (the text is normalized first).
    `folder(token)`, when given, also accepts a cp/mv/install target folder holding a source with the file name
    `matches` looks for; `ancestors` are folders whose removal or move removes what is guarded."""
    text = normalized(re.sub(r"\\[ntr]", " ", command)) if depth == 0 else command
    if any(matches(collapse(m.group(1))) for m in REDIRECT.finditer(text)):
        return True
    for seg in SEGMENT_BREAK.split(text):
        if segment_writes(seg.split(), matches, folder, ancestors, depth):
            return True
    return False


FIND_ACTIONS = ("-exec", "-execdir", "-ok", "-okdir")


def find_writes(args):
    """True for `find ... -delete`, or an -exec/-execdir/-ok/-okdir whose command is a write command."""
    if "-delete" in args:
        return True
    for i, a in enumerate(args):
        if a in FIND_ACTIONS and i + 1 < len(args) and os.path.basename(args[i + 1]) in FIND_WRITERS:
            return True
    return False


def projects_dir(root):
    return claude_dir(root) / "projects"


def transcript_token(root):
    """Accepts a normalized path token inside the real projects folder that names a `.jsonl` file, a glob or a
    folder (no file extension): `~/.claude/projects`, `$HOME/.claude/projects` (normalized to `home/...`), or the
    folder's absolute path. A `.claude/projects` under another folder is not the real one."""
    base = projects_dir(root)
    prefixes = {"~/.claude/projects", "home/.claude/projects", str(base).lower(), os.path.realpath(base).lower()}

    def matches(token):
        token = collapse(token)
        if not any(token == p or token.startswith(p + "/") for p in prefixes):
            return False
        tail = token.rstrip("/").rsplit("/", 1)[-1]
        return ".jsonl" in token or token.endswith(".meta.json") or "*" in token or \
            not re.search(r"\.[a-z0-9]{1,8}$", tail)
    return matches


def ledger_folder(cwd, root):
    """Accepts a target folder token that is `<improve_root>/state` of the repository at `cwd`."""
    rel = None
    if isinstance(cwd, str) and os.path.isdir(cwd):
        rules = load_sibling("rules_layer")
        top, main_tree = rules.git_layers(Path(cwd))
        if top is not None:
            project, _ = rules.project_file(main_tree or top)
            values, _ = rules.paths([user_layer(root), project])
            rel = (values["improve_root"][0].rstrip("/") + "/state").lower()

    def matches(token):
        token = collapse(token).rstrip("/")
        return rel is not None and (token == rel or token.endswith("/" + rel))
    return matches


def ledger_ancestors(cwd, root):
    """Folder spellings whose removal or move takes `<improve_root>/state` of the repository at `cwd` with it:
    `<improve_root>/state` and `<improve_root>`, relative, with `./`, and under the main worktree and the toplevel,
    each spelled as git reports it, as the call's working folder spells it (a linked folder) and with `~` for the
    home. The toplevel itself is left out (a scratch repository removed whole is not a ledger removal). Empty outside
    a git repository."""
    if not (isinstance(cwd, str) and os.path.isdir(cwd)):
        return frozenset()
    rules = load_sibling("rules_layer")
    top, main_tree = rules.git_layers(Path(cwd))
    if top is None:
        return frozenset()
    project, _ = rules.project_file(main_tree or top)
    values, _ = rules.paths([user_layer(root), project])
    improve = values["improve_root"][0].strip("/").lower()
    bases = {str(base).rstrip("/") for base in (top, main_tree) if base is not None}
    here, real = cwd.rstrip("/"), os.path.realpath(cwd)
    for base in list(bases):  # the toplevel as the working folder spells it: its real path's tail taken off
        tail = real[len(os.path.realpath(base)):]
        if (real + "/").startswith(os.path.realpath(base) + "/") and here.endswith(tail):
            bases.add(here[:len(here) - len(tail)] if tail else here)
    for home in {str(Path.home()).rstrip("/"), os.path.realpath(Path.home())}:
        bases |= {"~" + b[len(home):] for b in list(bases) if (b + "/").startswith(home + "/")}
    found = set()
    for rel in (improve, improve + "/state"):
        found |= {rel, "./" + rel}
        found |= {base.lower() + "/" + rel for base in bases}
    return frozenset(found)


def state_folders(path, root):
    """The `<improve_root>/state` folders for the repository that holds `path`: from its main worktree and its own
    toplevel, with improve_root from the user layer and the main worktree's project layer."""
    here = Path(path).parent
    while not here.exists() and here.parent != here:
        here = here.parent
    rules = load_sibling("rules_layer")
    top, main_tree = rules.git_layers(here)
    if top is None:
        return []
    base = main_tree or top
    project, _ = rules.project_file(base)
    values, _ = rules.paths([user_layer(root), project])
    rel = Path(values["improve_root"][0]) / "state"
    return [base / rel, top / rel]


def ledger_files(path, root):
    """The exemption file paths for the repository that holds `path` (state_folders)."""
    return [str(folder / LEDGER_NAME) for folder in state_folders(path, root)]


def rounds_token(token):
    """Accepts a normalized path token naming the review round ledger or the kept copies folder (or a file in it)."""
    token = collapse(token).rstrip("/")
    return any(name in token for name in ROUNDS_FILES) or ARCHIVE_SEGMENT.search(token) is not None


def rounds_path(real, root):
    """True when the real path is the round ledger or inside the kept copies folder of its repository."""
    low = real.lower()
    if os.path.basename(low) not in ROUNDS_FILES and ARCHIVE_SEGMENT.search(low.replace(os.sep, "/")) is None:
        return False
    return any(any(same_path(real, str(f / n)) for n in ROUNDS_FILES) or inside(real, str(f / ARCHIVE_NAME))
               for f in state_folders(real, root))


JUDGEMENT_REASON = ("[devenv] Denied: this call names a guarded path (a session transcript, the review exemption "
                    "file or round ledger, the baseline state, an agent definition or the lane ledger) and could not be judged, so it "
                    "is refused. "
                    "Report the command to the user; a defect of the guard is not a reason to work around it.")
# The user's ~/.claude spelled as a command may spell it, and the names of the guarded files that live elsewhere.
GUARDED_NEEDLES = ("~/.claude", "$home/.claude", "${home}/.claude", "review-exemptions", "devenv-baseline",
                   ROUNDS_NAME, RUNNING_NAME, ARCHIVE_NAME, SEAL_NAME)


SEAL_GLOB = re.compile(r"(?:^|/)state/([^/]*[*?\[][^/]*)(?=/|$)")  # `state/*/x`, `state/dispatch-sea?/x`
# A glob fnmatch reads as bash and zsh do, in the lower case the judged text has: name characters, `*`, `?`, a set of
# name characters or digit ranges, a negated set without letters (`[!L]` would read as `[!l]`). Any other glob may
# name a guarded file however fnmatch reads it (`?(n)`, `[^x]`, `[[:alpha:]]`, `[b-c]`), so it counts.
SHELL_ALIKE = re.compile(r"(?:[a-z0-9._-]|[*?]|\[(?:[0-9]-[0-9]|[a-z0-9._])+\]|\[!(?:[0-9]-[0-9]|[0-9._])+\])+")
CD_TARGET = re.compile(r"(?:^|[\s;&|(])(?:cd|pushd)\s+([^\s;&|()<>]+)")
CD_READS = {"cd", "pushd", "popd", "ls", "cat", "head", "tail", "wc", "grep", "rg", "jq", "stat", "file", "pwd",
            "echo", "printf", "test", "true", "diff", "cmp", "shasum", "sha256sum", "md5", "less", "more"}


def seal_token(token, names=((SEAL_NAME, 14),)):
    """Accepts a normalized path token naming the order seal folder or a file in it, or a glob in the part after a
    `state` folder that fits one of `names` (`state/*`, `state/dispatch-sea?/x`; `state/other-*.log` does not), or
    that fnmatch may misread (not SHELL_ALIKE: `state/dispatch-sea?(n)`), as every glob there counted before."""
    token = collapse(token).rstrip("/")
    return SEAL_SEGMENT.search(token) is not None or any(
        not SHELL_ALIKE.fullmatch(m.group(1)) or any(fnmatch.fnmatchcase(n, m.group(1)) for n, _ in names)
        for m in SEAL_GLOB.finditer(token))


def cd_seal_write(command, cwd):
    """True when a Bash command changes into the order seal folder, a `state` folder, or a folder holding
    `state/dispatch-seal` (an improve root; relative to `cwd`) with `cd` or `pushd`, and also writes: a
    redirection, or a simple command other than a read (CD_READS, `find` without -delete or -exec). File names
    written after such a `cd` hold no guarded word, so the folder decides."""
    text = normalized(command)
    guarded = False
    for m in CD_TARGET.finditer(text):
        target = collapse(m.group(1)).rstrip("/")
        base = os.path.join(cwd, target) if isinstance(cwd, str) and cwd else target
        if SEAL_SEGMENT.search(target) or target.split("/")[-1] == "state" or \
                os.path.isdir(os.path.join(os.path.expanduser(base), "state", SEAL_NAME)):
            guarded = True
    if not guarded:
        return False
    if REDIRECT.search(text):
        return True
    for seg in SEGMENT_BREAK.split(text):
        words = [w for w in seg.split() if w]
        while words and (words[0] in PREFIX_WORDS or re.match(r"^\w+=", words[0])):
            words = words[1:]
        if not words:
            continue
        cmd = os.path.basename(words[0])
        if cmd == "find" and not find_writes(words[1:]):
            continue
        if cmd not in CD_READS:
            return True
    return False


WIPE_GLOB = re.compile(r"[*?\[]")
WIPE_PIECES = re.compile(r"(\|\||&&|\|&|[;|&\n])")
# A guarded name in `<improve_root>/state` and the guard that refuses its removal (judged in this order).
WIPE_NAMES = ((LEDGER_NAME, 4), (ROUNDS_NAME, 10), (RUNNING_NAME, 10), (ARCHIVE_NAME, 10), (SEAL_NAME, 14))
WIPE_WRITERS = FIND_WRITERS | ATTR_COMMANDS  # what `xargs` may run with names fed from a guarded folder


def key_path(path):
    """A real path compared as the file system compares it (lower case where names ignore case). A path the system
    cannot resolve (a name too long, a NUL byte) is compared as written."""
    try:
        real = os.path.realpath(path)
    except (OSError, ValueError):
        real = os.path.normpath(path)
    return real.lower() if sys.platform in ("darwin", "win32") else real


def under(path, folder):
    """True when `path` is `folder` or inside it, both already key_path."""
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def wipe_layout(cwd, root):
    """The improve roots (absolute, key_path) of the repository at `cwd`, from its main worktree and its own
    toplevel, with improve_root from the user layer and the main worktree's project layer (as ledger_ancestors);
    an empty list outside a repository."""
    if not (isinstance(cwd, str) and os.path.isdir(cwd)):
        return []
    rules = load_sibling("rules_layer")
    top, main_tree = rules.git_layers(Path(cwd))
    if top is None:
        return []
    project, _ = rules.project_file(main_tree or top)
    values, _ = rules.paths([user_layer(root), project])
    improve = values["improve_root"][0].strip("/")
    return sorted({key_path(base / improve) for base in (top, main_tree) if base is not None})


def wipe_text(command):
    """The command as the removal checks read it: lines joined, lower case, `{a,b}` lists expanded, a brace word
    left (`{a..z}`) read as a glob, an empty `{}` (find and xargs placeholders), quotes, backslashes and commas
    dropped, redirections taken out (writes_to judges those)."""
    text = command.replace("\\\r\n", "").replace("\\\n", "").lower()
    text = re.sub(r"\{[^{}\s]*\}", "*", expand_braces(text).replace("{}", ""))
    return REDIRECTION.sub(" ", re.sub(r"[\"'\\,]", "", text))


def state_wipe(command, cwd, root):
    """4, 10 or 14 when a Bash command removes or replaces what is guarded in `<improve_root>/state` without naming
    it (TD-062): a glob of a write, move or attribute command (or the target of a copy command) whose folder part is
    the state folder and whose last part fits a guarded name (or whose folder is the improve root and whose last
    part fits `state`), relative names read from the call's folder; `find` from a start at, under or above the
    improve root (`.`, the toplevel, `..`, `~`, `/` or no start) with `-delete` or a write command after `-exec`;
    `git clean` and `git stash -a` (git_wipe); `xargs` running a write command with names fed from such a folder;
    `rsync` into such a folder or above it, or out of it with `--remove-source-files`. A glob in the folder part
    and a path built at run time (`$`, a backtick) are not judged. 0 when none."""
    imps = wipe_layout(cwd, root)
    if not imps:
        return 0
    pieces = WIPE_PIECES.split(wipe_text(command))
    fed = None
    for k in range(0, len(pieces), 2):
        words = pieces[k].split()
        piped = k > 0 and pieces[k - 1] in ("|", "|&")
        hit = wipe_segment(words, fed if piped else None, cwd, imps, 0)
        if hit:
            return hit
        fed = words
    return 0


def wipe_resolve(word, base):
    word = collapse(word)
    word = os.path.expanduser(word) if word.startswith("~") else word
    return os.path.join(base, word) if not os.path.isabs(word) else word


def wipe_name(word, cwd, imps, folders=True):
    """The guard for one path word of a write: a name or glob in the state folder that fits a guarded name; and, when
    `folders` (a removal, move or attribute change, not the target of a copy, which writes into a folder), the
    improve root or its state folder itself, or a name or glob in the improve root that fits `state`."""
    if "$" in word or "`" in word or not word:
        return 0
    full = wipe_resolve(word.rstrip("/") or "/", cwd)
    folder, name = os.path.split(full)
    if WIPE_GLOB.search(folder):
        return 0  # the folder part is built by the shell: not judged (README "Not refused")
    real, place = key_path(full), key_path(folder)
    for imp in imps:
        state = os.path.join(imp, "state")
        if folders and real in (imp, state):
            return 4
        if place == state:
            for guarded, guard in WIPE_NAMES:
                if fnmatch.fnmatchcase(guarded, name):
                    return guard
            if WIPE_GLOB.search(name) and not SHELL_ALIKE.fullmatch(name):  # fnmatch may misread it (seal_token)
                return 14  # as every glob after the state folder counted for guard 14 before
        if folders and place == imp and fnmatch.fnmatchcase("state", name):
            return 4
        top, base = os.path.split(imp)  # `rm -rf .impro*`: a glob beside the improve root that fits its name
        if folders and place == top and fnmatch.fnmatchcase(base, name) and (
                name.startswith(".") or not base.startswith(".")):  # a plain `*` skips a dot folder (no dotglob)
            return 4
    return 0


def wipe_start(word, cwd, imps):
    """True when a path word is at, under or above an improve root, or is the home folder or `/`."""
    if "$" in word or "`" in word or not word:
        return False
    real = key_path(wipe_resolve(word, cwd))
    if real in (key_path(os.path.expanduser("~")), key_path(os.sep)):
        return True
    return any(under(real, imp) or under(imp, real) for imp in imps)


def wipe_segment(words, fed, cwd, imps, depth):
    """The guard state_wipe gives one simple command (its words, wipe_text), 0 when none; `fed` holds the words of
    the command piped into it."""
    i = 0
    while i < len(words) and (words[i] in PREFIX_WORDS - {"xargs"} or re.match(r"^\w+=", words[i])
                              or words[i].startswith("-") or words[i].isdigit()):
        i += 1
    if i >= len(words):
        return 0
    cmd, args = os.path.basename(words[i]), words[i + 1:]
    plain = [a for a in args if not a.startswith("-")]
    if depth < 3 and cmd == "eval":
        return wipe_segment(args, None, cwd, imps, depth + 1)
    flags_c = [k for k, a in enumerate(args) if re.fullmatch(r"-[a-z]*c[a-z]*", a)]
    if depth < 3 and cmd in SHELLS and flags_c:
        for k in range(0, len(parts := WIPE_PIECES.split(" ".join(args[flags_c[0] + 1:]))), 2):
            hit = wipe_segment(parts[k].split(), None, cwd, imps, depth + 1)
            if hit:
                return hit
        return 0
    if cmd == "xargs":
        if fed is not None and any(os.path.basename(a) in WIPE_WRITERS for a in args):
            lead = [w for w in fed if not (w in PREFIX_WORDS or re.match(r"^\w+=", w))]
            starts = [a for a in lead[1:] if not a.startswith("-")]
            if not starts or (lead and os.path.basename(lead[0]) == "find" and not any(
                    not a.startswith("-") for a in lead[1:2])):
                starts.append(".")  # `ls`, `find` with no start: the working folder
            if any(wipe_start(a, cwd, imps) for a in starts):
                return 4
        return wipe_segment(args, None, cwd, imps, depth) if args else 0
    if cmd in WRITE_COMMANDS | MOVE_COMMANDS | ATTR_COMMANDS:
        for a in plain:
            hit = wipe_name(a, cwd, imps)
            if hit:
                return hit
    if cmd in TARGET_COMMANDS - {"rsync"} and len(plain) >= 2:
        hit = wipe_name(plain[-1], cwd, imps, folders=False)
        if hit:
            return hit
    if cmd == "rsync" and len(plain) >= 2:
        if wipe_start(plain[-1], cwd, imps) or ("--remove-source-files" in args and any(
                wipe_start(a, cwd, imps) and not any(under(imp, key_path(wipe_resolve(a, cwd))) for imp in imps)
                for a in plain[:-1])):
            return 4
    if cmd == "find" and find_writes(args):
        k = 0
        while k < len(args) and (args[k] in ("-h", "-l", "-p") or re.fullmatch(r"-o\d*", args[k]) or args[k] == "-d"):
            k += 2 if args[k] == "-d" else 1
        starts = []
        while k < len(args) and not args[k].startswith("-") and args[k] not in ("(", "!"):
            starts.append(args[k])
            k += 1
        if any(wipe_start(s, cwd, imps) for s in starts or ["."]):
            return 4
    if cmd == "git":
        return git_wipe(args, cwd, imps)
    return 0


def git_wipe(args, cwd, imps):
    """4 for `git clean` without `-n`/`--dry-run` over a start at, under or above an improve root (or no path) with
    `-x`/`-X`, or with the state folder not ignored by git (`git check-ignore`; a check that fails counts as not
    ignored), and for `git stash [push|save]` with `-a`/`--all` (or `-u` with the state folder not ignored) over
    such a path or none. `git -C <dir>` is followed; one built at run time counts as such a path."""
    here, k = cwd, 0
    while k < len(args) and args[k].startswith("-"):
        if args[k] == "-c" and k + 1 < len(args):
            value = args[k + 1]  # wipe_text is lower case: `-c name=value` is a setting, any other value a `-C` folder
            if "=" not in value:
                if "$" in value or "`" in value:
                    return 4 if args[k + 2:k + 3] in (["clean"], ["stash"]) else 0
                here = wipe_resolve(value, here)
            k += 2
            continue
        k += 1
    if k >= len(args) or args[k] not in ("clean", "stash"):
        return 0
    sub, rest = args[k], args[k + 1:]
    if sub == "stash":
        if rest[:1] and not rest[0].startswith("-"):
            if rest[0] not in ("push", "save"):
                return 0
            rest = rest[1:]
    flags, paths, k = set(), [], 0
    while k < len(rest):
        a = rest[k]
        if a == "--":
            paths += rest[k + 1:]
            break
        if a in ("-e", "-m", "--exclude", "--message", "--pathspec-from-file"):
            k += 2
            continue
        if a.startswith("--"):
            flags.add(a.split("=", 1)[0])
        elif a.startswith("-"):
            flags |= {"-" + c for c in a[1:]}
        else:
            paths.append(a)
        k += 1
    if not (not paths or any(wipe_start(p, here, imps) for p in paths)):
        return 0
    if sub == "clean":
        if flags & {"-n", "--dry-run"}:
            return 0
        if "-x" in flags or not state_ignored(here, imps):
            return 4
        return 0
    if flags & {"-a", "--all"}:
        return 4
    if flags & {"-u", "--include-untracked"} and not state_ignored(here, imps):
        return 4
    return 0


def state_ignored(here, imps):
    """True when each existing `<improve_root>/state` folder inside the work tree at `here` (the one git clean and
    git stash reach) is ignored by git; a folder or a check that cannot be read counts as not ignored."""
    if not os.path.isdir(here):
        return False
    rules = load_sibling("rules_layer")
    code, top = rules.git(Path(here), "rev-parse", "--show-toplevel")
    if code != 0 or not top:
        return False
    for imp in imps:
        state = os.path.join(imp, "state")
        if not os.path.isdir(state) or not under(key_path(state), key_path(top)):
            continue
        code, _ = rules.git(Path(here), "check-ignore", "-q", "--", state)
        if code != 0:
            return False
    return True


SEAL_SCAN = 1024  # first-level folders of a toplevel looked at for `<folder>/state/dispatch-seal`


def seal_at(folder):
    """True when anything stands at `<folder>/state/dispatch-seal` (a folder, a link, a FIFO, a file), or when that
    name cannot be checked (any error but a missing name)."""
    try:
        os.lstat(os.path.join(folder, "state", SEAL_NAME))
        return True
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError):
        return True


def repo_sealed(top, main_tree, root):
    """True when a repository (its toplevel and main worktree) holds a seal folder (seal_at): under improve_root from
    the user layer and the project layers of both, under the engine default `.improve`, or under any first-level
    folder, so a settings change does not hide one; a toplevel that cannot be listed, or one with more than
    SEAL_SCAN entries, counts as holding one."""
    rules = load_sibling("rules_layer")
    bases = [b for b in (top, main_tree) if b is not None]
    rels = {DEFAULT_RECORDS[1]}
    for base in bases:
        project, _ = rules.project_file(base)
        values, _ = rules.paths([user_layer(root), project])
        rels.add(values["improve_root"][0].strip("/"))
    for base in bases:
        if any(seal_at(os.path.join(base, rel)) for rel in rels):
            return True
        try:
            with os.scandir(base) as entries:
                for n, entry in enumerate(entries):
                    if n >= SEAL_SCAN or seal_at(entry.path):
                        return True
        except OSError:
            return True
    return False


def seal_scope(command, cwd, root):
    """True when the guard 14 evidence judgments (the seal writes, cd_seal_write, state_wipe, the closed allow list)
    apply to a call (change after order tda, choice a): the repository of the call's folder holds a seal folder
    (repo_sealed; a folder change in the command does not move it), the call's folder is not an existing absolute
    folder, or a path word of the command reaches a repository that holds one. Path words: every word and the value
    after its `=`, the part before a glob, `$`, backtick or brace, read from the call's folder and from every folder
    a literal `cd`, `pushd`, `-C`, `--directory`, `--git-dir`, `--work-tree` or `--chdir` names, as written and
    through links; a bare name only from such a folder. A command with a word built at run time or a folder change
    this reader cannot follow counts when it names the seal folder or a state folder. More than MAX_LOOKUPS other
    repositories, or a check that fails, count."""
    try:
        if not (isinstance(cwd, str) and os.path.isabs(cwd) and os.path.isdir(cwd)) or not isinstance(command, str):
            return True
        rules = load_sibling("rules_layer")
        top, main_tree = rules.git_layers(Path(cwd))
        if top is not None and repo_sealed(top, main_tree, root):
            return True
        local = [key_path(b) for b in (top, main_tree) if b is not None]
        text = command.replace("\\\r\n", "").replace("\\\n", "")
        parsed = parse(text)
        unsure = parsed is None or re.search(r"[()]", parsed["skel"]) is not None
        spans = [text[a:b] for a, b, _ in segments(parsed["skel"])] if parsed is not None else SEGMENT_BREAK.split(text)
        bases, words = [cwd], set()
        for span in spans:
            raws = SHELL_WORD.findall(span)
            plain = [unquote(w) for w in raws]
            for k, (raw, w) in enumerate(zip(raws, plain)):
                unsure = unsure or "$" in raw or "`" in raw or w == "popd"
                value = None
                if w in ("cd", "pushd") or w in BASE_FLAGS:
                    value = plain[k + 1] if k + 1 < len(plain) else ""
                    if not value or value.startswith("-") or re.search(r"[$`*?\[{]", raws[k + 1]):
                        unsure = True
                        value = None
                elif any(w.startswith(f + "=") for f in BASE_FLAGS[1:]):
                    value = w.split("=", 1)[1]
                elif w.startswith("-C") and len(w) > 2:
                    value = w[2:]
                if value:
                    value = os.path.expanduser(value)
                    for base in list(bases):
                        if len(bases) < MAX_BASES:
                            bases.append(os.path.normpath(os.path.join(base, value)))
                for part in {w, w.split("=", 1)[1] if "=" in w else w}:
                    part = re.split(r"[$`*?\[{]", part, maxsplit=1)[0]
                    if part and not part.startswith("-"):
                        words.add(part)
        found = {}
        for word in words:
            word = os.path.expanduser(word)
            bare = "/" not in word
            for base in ([word] if os.path.isabs(word) else bases[1:] if bare else bases):
                full = os.path.normpath(os.path.join(base, word))
                for path in {full, os.path.realpath(full)}:
                    real = key_path(path)
                    if any(under(real, t) for t in local):
                        continue
                    here = path
                    while not os.path.isdir(here) and os.path.dirname(here) != here:
                        here = os.path.dirname(here)
                    while not os.path.lexists(os.path.join(here, ".git")) and os.path.dirname(here) != here:
                        here = os.path.dirname(here)
                    if not os.path.lexists(os.path.join(here, ".git")):
                        continue
                    if here not in found:
                        if len(found) >= MAX_LOOKUPS:
                            return True
                        t, m = rules.git_layers(Path(here))
                        found[here] = t is not None and repo_sealed(t, m, root)
                    if found[here]:
                        return True
        if unsure:
            norm = normalized(text)
            state = state_rel(cwd, root)
            return SEAL_NAME in norm or state in norm or DEFAULT_RECORDS[1] + "/state" in norm
        return False
    except Exception:  # a defect here must not take the seals out of the judgement
        return True


def seal_path(real, root):
    """True when the real path is inside the order seal folder `<improve_root>/state/dispatch-seal/` of its
    repository."""
    if SEAL_SEGMENT.search(real.lower().replace(os.sep, "/")) is None:
        return False
    return any(inside(real, str(f / SEAL_NAME)) for f in state_folders(real, root))


def guarded_text(tool, tool_input, root=None):
    """True when the call's command or path names something the evidence guard watches: the user's ~/.claude
    (`~/`, `$HOME/`, its absolute path), the review exemption file or the baseline state. A refusal on a failed
    judgement is kept to these, so a project's own `.claude/` folder and plain commands elsewhere are never stopped
    by a defect of the guard."""
    text = tool_input.get("command") if tool == "Bash" else tool_input.get("file_path")
    text = text if isinstance(text, str) else ""
    claude = claude_dir(root)
    needles = GUARDED_NEEDLES + ("home/.claude", str(claude).lower(), os.path.realpath(claude).lower())
    # also the text with quotes, `$` and braces dropped, so `"$HOME"/.claude` and `~/".claude"` are seen
    return any(n in variant for variant in (text.lower(), normalized(text)) for n in needles)


GATE_FILES_REASON = ("[devenv] Denied: the Agent gate reads the baseline state and the agent definitions the "
                     "baseline placed, so a tool call may not change them. Change them with /devenv:setup, or by "
                     "hand outside the session.")
BASELINE_STATE = "devenv-baseline.json"


def claude_prefixes(root):
    claude = claude_dir(root)
    return {"~/.claude", "home/.claude", str(claude).lower(), os.path.realpath(claude).lower()}


def ancestors_of(root, *parts):
    """Folder spellings whose removal or move takes `<claude>/<parts>` with it: the home, the claude folder and
    the folders down to it."""
    found = {"~", "home", str(Path.home()).lower()}
    for prefix in claude_prefixes(root):
        found.add(prefix)
        here = prefix
        for part in parts:
            here = here + "/" + part
            found.add(here)
    return frozenset(found)


def gate_agents(root):
    """The file names of the agent definitions the baseline placed, when the Agent gate is on (an unreadable
    state counts as on); else an empty set."""
    hook_agent = load_sibling("hook_agent")
    try:
        on = hook_agent.gate_on(claude_dir(root))
    except hook_agent.Skip:
        on = True
    if not on:
        return set()
    _, groups = load_sibling("baseline_sync").read_manifest(SCRIPTS_DIR.parent / "baseline")
    return {t.split("/", 1)[1].lower() for t in groups if t.startswith("agents/") and t.endswith(".md")}


def gate_token(root, names):
    prefixes = claude_prefixes(root)

    def matches(token):
        token = collapse(token).rstrip("/")
        if BASELINE_STATE in token:
            return True
        return any(token == f"{p}/agents/{n}" for p in prefixes for n in names)
    return matches


LINK_REASON = ("[devenv] Denied: this path is a hard link to a guarded file (the baseline state, an agent definition "
               "the baseline placed, the plugin install record, the user rules file or the lane ledger), so writing "
               "it changes that file. Remove the link outside the session.")


def guarded_inodes(root) -> set:
    """(device, inode) of the small guarded files a hard link could reach: the baseline state, the agent definitions
    the baseline placed, the plugin install record, the user rules file, and the lane ledger folder's files."""
    claude = claude_dir(root)
    files = [claude / "state" / BASELINE_STATE, claude / "plugins" / "installed_plugins.json", user_layer(root),
             claude / "scripts" / ENGINE_NAME]
    lanes = lanes_dir(root)
    if lanes.is_dir():
        files += [p for p in lanes.rglob("*") if p.is_file()]
    try:
        files += [claude / "agents" / name for name in gate_agents(root)]
    except Exception:  # the gate's state cannot be read: the other files still count
        pass
    found = set()
    for path in files:
        try:
            st = os.stat(path)
        except OSError:
            continue
        found.add((st.st_dev, st.st_ino))
    return found


def linked_to_guarded(path, root, cache, cwd=None) -> bool:
    """True when `path` is an existing regular file with more than one name whose inode is a guarded file's: a
    hard link made before the guard saw it. A relative path is taken from the input's folder `cwd` (not the hook
    process's own). `cache` keeps the guarded set for one call."""
    if not isinstance(path, str) or not path or "\x00" in path:
        return False
    full = os.path.expanduser(collapse(path))
    if not os.path.isabs(full) and isinstance(cwd, str) and cwd and "\x00" not in cwd:
        full = os.path.join(cwd, full)
    try:
        st = os.stat(full)
    except (OSError, ValueError):
        return False
    if st.st_nlink < 2 or not stat.S_ISREG(st.st_mode):
        return False
    if "inodes" not in cache:
        cache["inodes"] = guarded_inodes(root)
    return (st.st_dev, st.st_ino) in cache["inodes"]


PLUGINS_REASON = ("[devenv] Denied: the plugin install record ~/.claude/plugins/installed_plugins.json and the "
                  "installed plugin code under ~/.claude/plugins/cache/ are what every hook and the entry script run, "
                  "so a tool call may not change them. Use `claude plugin install`, `update` or `uninstall`.")


def plugin_token(root):
    """Accepts a normalized path token naming the install record or anything in the plugin cache."""
    bases = {p + "/plugins" for p in claude_prefixes(root)}

    def matches(token):
        token = collapse(token).rstrip("/")
        return any(token == b + "/installed_plugins.json" or token == b + "/cache" or token.startswith(b + "/cache/")
                   for b in bases)
    return matches


LANES_REASON = ("[devenv] Denied: the lane ledger folder ~/.claude/state/lanes (the ledger, the start markers and the "
                "stop counts) is evidence the Stop hook's lane check reads, written only by the engine. Change rows "
                "with `~/.claude/scripts/devenv_engine.py lanes add|defer|done|drop`.")
SUBAGENT_LANES_REASON = ("[devenv] Denied: a subagent may not change the lane ledger; the main session adds, defers, "
                         "drops, marks done and sets the baseline. `lanes table` and `lanes check` are allowed here.")


def lanes_dir(root):
    return claude_dir(root) / "state" / "lanes"


def lanes_token(root):
    """Accepts a normalized path token in the lane ledger folder (or the folder itself)."""
    bases = {p + "/state/lanes" for p in claude_prefixes(root)}

    def matches(token):
        token = collapse(token).rstrip("/")
        return any(token == b or token.startswith(b + "/") for b in bases)
    return matches


ENGINE_REASON = ("[devenv] Denied: the fixed entry script ~/.claude/scripts/devenv_engine.py runs every project's gates "
                 "and checks, so a tool call may not change it. /devenv:setup places it; change it by hand outside "
                 "the session.")
HOOK_STATE_REASON = ("[devenv] Denied: the hooks' own state is written only by the hooks, so a tool call may not change "
                     "it: the context stop's block counts (~/.claude/state/context-guard), the Agent gate's off-notice "
                     "markers (~/.claude/state/agent-gate-off), the evidence check's seals "
                     "(~/.claude/state/evidence-seal), the report-turn markers and read plans "
                     "(~/.claude/state/report-turn, ~/.claude/state/read-plan), the return gate's saved returns "
                     "(~/.claude/state/returns) and its once-only markers (the plugin data folder's handback/).")
ENGINE_NAME = "devenv_engine.py"
HOOK_STATE_FOLDERS = ("context-guard", "agent-gate-off", "evidence-seal", "report-turn", "read-plan",
                      "returns")  # <claude>/state
HANDBACK = "handback"  # under <claude>/plugins/data/<plugin data folder>


def engine_token(root):
    """Accepts a normalized path token naming the fixed entry script (a glob in its folder that it fits too)."""
    bases = {p + "/scripts" for p in claude_prefixes(root)}

    def matches(token):
        token = collapse(token).rstrip("/")
        return any(token.startswith(b + "/") and "/" not in token[len(b) + 1:]
                   and fnmatch.fnmatch(ENGINE_NAME, token[len(b) + 1:]) for b in bases)
    return matches


def data_folders(root) -> list:
    """The names (lower case) of the plugin data folders that hold a handback folder."""
    data = claude_dir(root) / "plugins" / "data"
    try:
        return [d.name.lower() for d in data.iterdir() if (d / HANDBACK).is_dir()]
    except OSError:
        return []


def hook_state_token(root):
    """Accepts a normalized path token in a hook state folder: <claude>/state/context-guard, <claude>/state/
    agent-gate-off, or <claude>/plugins/data/<folder>/handback (or the folder itself)."""
    bases = {p + "/state/" + f for p in claude_prefixes(root) for f in HOOK_STATE_FOLDERS}
    data = {p + "/plugins/data" for p in claude_prefixes(root)}

    def matches(token):
        token = collapse(token).rstrip("/")
        if any(token == b or token.startswith(b + "/") for b in bases):
            return True
        for d in data:
            if token.startswith(d + "/"):
                parts = token[len(d) + 1:].split("/")
                if len(parts) >= 2 and parts[1] == HANDBACK:
                    return True
        return False
    return matches


def hook_state_ancestors(root):
    """Folders whose removal or move takes a hook state folder or the entry script with it."""
    found = set(ancestors_of(root, "plugins", "data")) | ancestors_of(root, "scripts")
    for f in HOOK_STATE_FOLDERS:
        found |= ancestors_of(root, "state", f)
    found |= {p + "/plugins/data/" + d for p in claude_prefixes(root) for d in data_folders(root)}
    return frozenset(found)


def hook_state_path(real, root) -> bool:
    """True when the real path is in a hook state folder (hook_state_token's places)."""
    claude = claude_dir(root)
    if any(inside(real, str(claude / "state" / f)) for f in HOOK_STATE_FOLDERS):
        return True
    data = claude / "plugins" / "data"
    if not inside(real, str(data)):
        return False
    rel = os.path.realpath(real)[len(os.path.realpath(data).rstrip(os.sep)) + 1:].split(os.sep)
    return len(rel) >= 2 and rel[1].lower() == HANDBACK


LANES_READS = {"table", "check", "watch"}
RUNS_CODE = re.compile(r"^(python[0-9.]*|uv|uvx|pipx|poetry|pipenv)$")


SUBAGENT_REVIEW_REASON = ("[devenv] Denied: a subagent may not record a review round; the main session records each "
                          "verdict. `review status` is allowed here.")
REVIEW_READS = {"status"}


def lanes_change(command):
    """True when a Bash command may run a lane ledger change (engine_change with the `lanes` command, or
    runpy_names), judged on ledger_text: quoted strings and comments as written."""
    return engine_change(ledger_text(command), "lanes", "lane_ledger", set(load_sibling("lane_ledger").MUTATING),
                         LANES_READS) or runpy_names(command, "lane_ledger")


def review_change(command):
    """True when a Bash command may record a review round (engine_change with the `review` command, or runpy_names),
    judged on ledger_text."""
    return engine_change(ledger_text(command), "review", "review_rounds", {"record"}, REVIEW_READS) \
        or runpy_names(command, "review_rounds")


SUBAGENT_DISPATCH_REASON = ("[devenv] Denied: dispatch order/close runs in the main session only: `order` writes the "
                            "order's seal and `close` its closed marker. A subagent may run `dispatch order --dry-run` "
                            "(without --reseal) and `dispatch audit`.")
DISPATCH_READS = {"audit", "--help", "-h"}


DISPATCH_MODULE = re.compile(r"(?:^|[\s;&|(])-m\s*(?:\S*[./])?dispatch_check(?:\.py)?(?=[\s;&|)<>]|$)"
                             r"|run_module.*dispatch_check|import\s+dispatch_check|from\s+dispatch_check\s", re.S)
# Written so that no part can match the same text two ways (judge M6: `.*` and `\S*` made it backtrack with the cube
# of the length): between the script and the pipe, any character but a line break, `|`, `;` and `&`, or the `&` and
# `|` of a redirection (`2>&1`, `&>`, `>|`).
DISPATCH_STDIN = re.compile(r"<\s*[^\s<]*dispatch_check\.py|dispatch_check\.py(?:[^\n|;&]|(?<=[<>])&|&(?=>)|(?<=>)\|)*"
                            r"\|&?\s*(?:[^\s|]*/)?(?:python[0-9.]*|uv|uvx|pipx|poetry|pipenv)(?=[\s;&|)]|$)")
DISPATCH_VARIABLE = re.compile(r"devenv_engine\S*(?:\s+-\S+)*\s+[\"']?(?:\$|`)")  # `devenv_engine.py $X order`
REDIRECT_AMP = re.compile(r"[0-9]*>&[0-9-]+|&>>?")  # `2>&1`, `>&2`, `&>file`: an `&` that joins no command
# A redirection operator (a descriptor number before it included) and its word: `2>&1`, `>| f`, `<<< x`, `3<&0`,
# `&>/dev/null`, `<> f`. Neither is an argument of the command, wherever it stands (main decision 1).
REDIRECTION = re.compile(r"\d*(?:<<<|<<-?|<>|>>|>\||>&|<&|&>>|&>|>|<)[ \t]*[^\s;&|()<>]*")
UNSURE_WORD = re.compile(r"[$`*?\[{\\]")  # a word the shell builds at run time: a variable, a substitution, a glob


DISPATCH_VALUE_OPTIONS = ("--home", "--reseal", "--judged", "--timeout", "--sorted", "--reason")  # main() reads


def dispatch_dry_run(command):
    """True for the one subagent form of an order check that writes nothing: a single plain command (no `;`, `&`,
    `|`, line break, `#`, `$`, backtick or `<`; `2>&1`-style redirections aside, no `NAME=value` word) that runs
    `devenv_engine.py dispatch` or `dispatch_check.py` with arguments that dispatch_check.main reads as `order
    --dry-run <order file>`: an option that takes a value takes the next word (`--home --dry-run` is a home), and
    only `--home` may be given."""
    text = REDIRECT_AMP.sub(" ", command)
    if re.search(r"[;&|\n\r#$`<]", text):
        return False
    try:
        words = shlex.split(re.sub(r"[0-9]*>>?\s*\S+", " ", text))  # an output redirection is no argument
    except ValueError:
        return False
    if any(re.match(r"^\w+=", w) for w in words):
        return False
    args = None
    for i, word in enumerate(words):
        name = os.path.basename(word).lower()
        if name.startswith("devenv_engine"):
            j = i + 1
            while j < len(words) and words[j].startswith("-"):
                j += 1
            if words[j:j + 1] != ["dispatch"]:
                return False
            args = words[j + 1:]
            break
        if name == "dispatch_check.py":
            args = words[i + 1:]
            break
    if args is None:
        return False
    rest, dry, i = [], False, 0
    while i < len(args):
        arg = args[i]
        if arg in DISPATCH_VALUE_OPTIONS:
            if arg != "--home":
                return False
            i += 2
            continue
        if arg == "--dry-run":
            dry = True
        elif arg.startswith("-"):
            return False
        else:
            rest.append(arg)
        i += 1
    return dry and len(rest) == 2 and rest[0] == "order"


def dispatch_change(command):
    """True when a Bash command may run `dispatch order` or `dispatch close`: engine_change with the `dispatch`
    command or runpy_names (judged on ledger_text), the module run as `-m dispatch_check` or through
    `runpy.run_module` or an import, the script fed to an interpreter's standard input, or the entry with a variable
    or command substitution in its command place (`devenv_engine.py $X order`). The one exception is
    dispatch_dry_run (the module and standard input forms have none): it writes nothing. The entry with a word built
    at run time in its command place, after its flags and redirections (entry_word_unsure), counts too."""
    text, base = ledger_text(command), literal_data_cut(command)
    if DISPATCH_MODULE.search(normalized(base)) or DISPATCH_STDIN.search(normalized(base)) \
            or DISPATCH_VARIABLE.search(base) or entry_word_unsure(base):
        return True
    if not (engine_change(text, "dispatch", "dispatch_check", {"order", "close"}, DISPATCH_READS)
            or runpy_names(command, "dispatch_check")):
        return False
    return not dispatch_dry_run(command)


def entry_word_unsure(command):
    """True when the word after the fixed entry `devenv_engine*` (its flags and redirections skipped) is built at run
    time: it holds `$`, a backtick, a glob character, a brace or a backslash, so this reader cannot name the engine
    command it runs (main decision 1, fail-closed)."""
    text = re.sub(r"[\"']", "", command.replace("\\\r\n", "").replace("\\\n", "").lower())
    for fragment in SEGMENT_BREAK.split(REDIRECTION.sub(" ", text)):
        words = [w for w in re.split(r"[\s()]+", fragment) if w]
        for i, word in enumerate(words):
            if os.path.basename(word).startswith("devenv_engine"):
                j = i + 1
                while j < len(words) and words[j].startswith("-"):
                    j += 1
                if j < len(words) and UNSURE_WORD.search(words[j]):
                    return True
    return False


def ledger_text(command):
    """The text the subagent ledger guards judge: a simple form with only the heredoc bodies a data reader takes
    taken out (python's included, C-79), quoted strings and comments as written; any other command whole, without
    the bodies literal_data_cut takes out."""
    command = literal_data_cut(command)
    text = scan(command, bodies_only=True) if simple_form(command) else None
    return command if text is None else text


def literal_data_cut(command):
    """The command with the body of each heredoc that is data whatever else the command holds taken out: its word is
    quoted (bash expands nothing in the body), a data reader takes it (data_ops: `cat`, `tee`, and no shell or other
    program after a pipe), python does not (python runs its input) and the body names no guarded place
    (GUARDED_NEEDLES, or `.claude/`; such a body is judged as before). So backticks and script names in a verdict
    written with `cat > <path> <<'DEVENV_VERDICT_EOF'` are not commands (main decision 2, TD-057); the target path
    stays. Any other heredoc, and a command this reader cannot parse, is left as written."""
    if not isinstance(command, str) or "<<" not in command:
        return command
    parsed = parse(command)
    if parsed is None:
        return command
    allowed = data_ops(command, parsed)
    skel = parsed["skel"]
    segs = segments(skel)
    cuts = []
    for op, start, stop in parsed["bodies"]:
        m = HEREDOC_OPEN.match(command, parsed["ops"][op][1])
        if op not in allowed or m is None or m.group(4) is not None:
            continue
        pos = parsed["ops"][op][1]
        chain = [next(k for k, (a, b, _) in enumerate(segs) if a <= pos < b)]
        while segs[chain[-1]][2] in ("|", "|&"):
            chain.append(chain[-1] + 1)
        names = [skel[segs[k][0]:segs[k][1]].split()[:2] for k in chain]
        if any(w and (PYTHON.fullmatch(w[0]) or w == ["uv", "run"]) for w in names):
            continue
        body = command[start:stop].lower()
        if any(n in variant for variant in (body, normalized(body)) for n in GUARDED_NEEDLES + ("home/.claude",
                                                                                                ".claude/")):
            continue
        cuts.append((start, stop))
    out, at = [], 0
    for start, stop in cuts:
        out.append(command[at:start])
        at = stop
    return "".join(out) + command[at:]


def runpy_names(command, script):
    """True when ledger_text names `run_path` and the script: a `python -c` that runs the ledger script through
    runpy. Code inside a python heredoc body is not judged (C-79), so `python3 - <<'EOF'` with runpy in its body
    passes (a known limit)."""
    text = ledger_text(command).lower()
    return "run_path" in text and script in text


SCRIPT_RUNNERS = {"runpy", "pdb", "trace", "cprofile", "profile"}  # `python -m <these> <file>` runs the file


def engine_change(command, entry_command, script, mutating, reads):
    """True when a Bash command may run a change of the engine command `entry_command`. Through the fixed entry
    (`devenv_engine.py [--gate ...] <entry_command> <command>`, its flags skipped) only a literal read command passes,
    so a variable, a command substitution or an xargs placeholder in that place is refused. The script itself
    (`<script>.py`, a file name starting with `test_` aside, or `-m <script>`) is refused when any later word of the
    same simple command is a change command, or when the command runs it (`-m`, the script as the program, or an
    interpreter, shell, `run_path` or `devenv-py` word anywhere before it in that command, its options included,
    unless a `-m <module>` there runs another module than SCRIPT_RUNNERS, as `python3 -m py_compile <file>` does)
    and no read command follows it at once. Not caught: a whole command held in a variable or built in a script
    file."""
    def runs(word):  # a word that runs a script given later in the same command
        base = os.path.basename(word)
        return bool(RUNS_CODE.match(base)) or "run_path" in word or base in SHELLS or base.startswith("devenv-py")
    # a redirection and its word are no argument wherever they stand, and the `&` of `2>&1` joins no command
    for fragment in SEGMENT_BREAK.split(REDIRECTION.sub(" ", normalized(command))):
        words = [w for w in WORD_BREAK.split(fragment) if w]
        lead = 0
        while lead < len(words) and (words[lead] in PREFIX_WORDS or re.match(r"^\w+=", words[lead])):
            lead += 1  # `env X=1 <program>`: the program is the first other word
        for i, word in enumerate(words):
            name = os.path.basename(word)
            if name.startswith("devenv_engine"):
                # wherever `entry_command` stands after the entry in this command, the word after it is a read
                if any(w == entry_command and (words[k + 1] if k + 1 < len(words) else "") not in reads
                       for k, w in enumerate(words) if k > i):
                    return True
                continue
            module = word == "-m" + script or (i > 0 and words[i - 1] == "-m" and name in (script, script + ".py"))
            if not (module or (script in name and name.endswith(".py") and not name.startswith("test_"))):
                continue
            after = words[i + 1:]
            if any(w in mutating for w in after):
                return True
            other = [words[k + 1] for k in range(i - 1) if words[k] == "-m" and words[k + 1] not in SCRIPT_RUNNERS]
            if (module or i == lead or (any(runs(w) for w in words[:i]) and not other)) and \
                    (after[:1] or [""])[0] not in reads:
                return True
    return False


# C-79, the evidence guard's second layer: in a command this reader fully follows (a simple form), comments, quoted
# strings holding whitespace, and heredoc bodies and here-strings a data reader takes are data and are taken out
# before the evidence judgement. Any other command is judged whole, as before, with the text it feeds a shell added
# (without_data).
SHELL_WORDS = SHELLS | {"source", "eval"}
UNSURE = re.compile(r"\$[(\[{']|`|\\[ \t]|\(\(")  # $( $[ ${ $' and backticks, an escaped blank, ((
HEREDOC_OPEN = re.compile(r"<<(-?)[ \t]*(?:'([A-Za-z_][\w-]*)'|\"([A-Za-z_][\w-]*)\"|([A-Za-z_][\w-]*))"
                          r"(?=[\s;&|()<>]|$)")
PATH_LIKE = re.compile(r"[/~$.]")
SEPARATOR = re.compile(r"[;&|\n]")
# a quoted string with a blank keeps its text when it may name a guarded path: it holds `/` or a guarded name
KEEP_NAMES = ("/", "review-", ".jsonl", ".claude", ".improve")
RESERVED = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "for", "case", "esac", "select",
            "function", "coproc", "!", "{", "}", "[[", "]]", "repeat", "foreach"}
RUNS_NEXT = PREFIX_WORDS | {"doas", "builtin", "noglob", "nocorrect", "-"}  # a word that runs the words after it
ODD_WORD = re.compile(r"[$*?\[{]")
SHELL_NAMES = "|".join(sorted(SHELLS))
PIPE_SHELL = re.compile(r"\|&?\s*(?:\S*/)?(?:" + SHELL_NAMES + r")(?=[\s;&|)]|$)|(?:^|[\s;&|(])(?:\S*/)?(?:"
                        + SHELL_NAMES + r"|source|\.)(?=[\s;&|)]|$)[^\n;&|]*?<<<")
QUOTED = re.compile(r"'([^']*)'|\"((?:[^\"\\]|\\.)*)\"")
# Data readers: the programs whose heredoc body or here-string is data, matched by their literal name and flags.
PYTHON = re.compile(r"python[0-9.]*")
# Quote readers: the programs whose quoted arguments are data, the data readers included.
QUOTE_READERS = {"echo", "printf", "grep", "egrep", "fgrep", "rg"}
# Commands that run nothing they are given: next to a data reader that writes a file, only these may run.
PLAIN_COMMANDS = {"echo", "printf", "ls", "cat", "wc", "head", "tail", "mkdir", "chmod", "touch", "pwd", "true",
                  "test", "date", "sleep", "cd", "rm", "mv", "cp"}
# Shell builtins, which no file on PATH can stand in for: after a data reader writes a file, only these may run.
BUILTINS = {"echo", "printf", "cd", "pwd", "true", "test", ":"}
# Commands that place no program on PATH (with no output to a file and `rg` with no `--pre`): next to a reader
# other than python, only these may run, so no other program can take the reader's name in the same call.
NO_INSTALL = (PLAIN_COMMANDS - {"cp", "mv", "chmod"}) | BUILTINS | {"grep", "rg", "set"}
# Words that open or close a group: with any of them the input's output order is not the order this reader follows.
GROUP_WORDS = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "for", "case", "esac", "select",
               "repeat", "foreach"}
# Words that rename or rewire a command or a descriptor: with any of them a heredoc body is not data.
REWIRE_WORDS = {"alias", "function", "hash", "enable", "disable", "autoload", "exec", "coproc", "read", "mapfile",
                "readarray", "getopts", "vared", "declare", "typeset", "local"}
REWIRE_TEXT = re.compile(r"[<>]\(|\(\s*\)|/dev/fd|/dev/tcp|/dev/udp|/proc/")
PATH_SET = re.compile(r"^(?:path|fpath)\+?=")
REDIR = re.compile(r"\d*(?:<<<|<<-?|<>|>>|>\||>&|<&|&>>|&>|>|<)")
TOKEN = re.compile(r"\d*(?:<<<|<<-?|<>|>>|>\||>&|<&|&>>|&>|>|<)|[^\s<>]+")
SAFE_EQUALS = re.compile(r"^-{0,2}[a-z_][\w.-]*\+?=(?!=)")  # an assignment or an option value, not zsh's `==x`


def parse(command):
    """The command read left to right as bash and zsh read it: a dict with the spans of its quoted strings,
    comments, heredoc bodies (op index, start, end) and heredoc and here-string operators (kind, position, word span),
    and a skeleton of the same length (quoted strings as Q, escapes as QQ, joined lines, comments, heredoc bodies and
    their end lines as blanks, heredoc words as H). None when this reader cannot follow it: a heredoc word it does
    not know, a heredoc end line it cannot find, a continued line in an unquoted heredoc body, an unclosed quote, a
    `#` after `(`, `<` or `>` (zsh may read it as part of a word), a here-string with no word."""
    n = len(command)
    skel, quotes, comments, bodies, ops, pending = list(command), [], [], [], [], []
    i, prev, end = 0, None, 0

    def blank(start, stop):
        skel[start:stop] = " " * (stop - start)
    while i < n:
        ch = command[i]
        if ch == "\\" and i + 1 < n:
            if command[i + 1] == "\n":
                blank(i, i + 2)  # a joined line: the shell reads on as if the break were not there
            else:
                skel[i:i + 2], prev = "QQ", "Q"
            i += 2
            continue
        if ch == "#" and (prev is None or prev in " \t\n;&|)"):  # a word starts here: a comment to the line end
            end = command.find("\n", i)
            end = n if end < 0 else end
            comments.append((i, end))
            blank(i, end)
            i = end
            continue
        if ch == "#" and prev in "(<>":
            return None
        if command.startswith("<<<", i):
            ops.append(["hs", i, None])
            i, prev = i + 3, "<"
            continue
        if command.startswith("<<", i):
            m = HEREDOC_OPEN.match(command, i)
            if m is None:
                return None
            dash = m.group(1) == "-"
            pending.append((len(ops), dash, m.group(2) or m.group(3) or m.group(4), m.group(4) is not None))
            ops.append(["hd", i, None])
            skel[i + 2 + dash:m.end()] = ["H" if c not in " \t" else c for c in command[i + 2 + dash:m.end()]]
            i, prev = m.end(), "H"
            continue
        if ch == "\n" and pending:
            i += 1
            for k, (op, dash, word, unquoted) in enumerate(pending):
                if k:
                    if end >= n:
                        return None
                    i = end + 1
                start = i
                while True:  # the body ends at a line that is exactly the word (leading tabs dropped for `<<-`)
                    if i >= n:
                        return None
                    end = command.find("\n", i)
                    end = n if end < 0 else end
                    line = command[i:end]
                    if (line.lstrip("\t") if dash else line) == word:
                        break
                    if unquoted and line.endswith("\\"):
                        return None  # bash joins a continued body line with the next before it looks for the end
                    i = end + 1
                bodies.append((op, start, i))
                blank(start, end)
            i, pending, prev = end, [], "\n"
            continue
        if ch in "'\"":
            j = i + 1
            while j < n and command[j] != ch:
                j += 2 if (ch == '"' and command[j] == "\\") else 1
            if j >= n:
                return None
            quotes.append((i, j + 1))
            skel[i:j + 1] = "Q" * (j + 1 - i)
            i, prev = j + 1, "Q"
            continue
        i, prev = i + 1, ch
    if pending:
        return None
    for op in ops:
        if op[0] == "hs":  # the here-string word: up to a blank or an operator
            start = op[1] + 3
            while start < n and skel[start] in " \t":
                start += 1
            stop = start
            while stop < n and skel[stop] not in " \t\n;&|()<>":
                stop += 1
            if stop == start:
                return None
            op[2] = (start, stop)
    return {"skel": "".join(skel), "quotes": quotes, "comments": comments, "bodies": bodies, "ops": ops}


def segments(skel):
    """(start, end, separator after) of each simple command in a skeleton: split at `;`, `&`, `|`, `&&`, `||`, `|&`,
    a line break, `(` and `)`. `>&`, `<&`, `&>` and `>|` are redirections; a line break after `|`, `&&` or `||` goes
    on with the same list."""
    found, start, i, n = [], 0, 0, len(skel)
    while i < n:
        c = skel[i]
        if c not in ";&|()\n" or (c == "&" and ((i and skel[i - 1] in "<>") or skel[i + 1:i + 2] == ">")) \
                or (c == "|" and i and skel[i - 1] == ">"):
            i += 1
            continue
        two = skel[i:i + 2]
        sep = two if two in ("&&", "||", "|&", ";;", ";&", "&|") else c
        found.append((start, i, sep))
        i += len(sep)
        if sep in ("|", "|&", "&&", "||"):
            while i < n and skel[i] in " \t\n":
                i += 1
        start = i
    found.append((start, n, ""))
    return found


def data_reader(text, raw=None):
    """(reads its input as data, writes a file) for one simple command of a skeleton. A data reader is `cat`, `tee` or
    python (also through `uv run`), named literally as the first word. With `raw` (the command's own text) a quote
    reader counts too: `echo`, `printf`, `grep`, `egrep`, `fgrep`, or `rg` with no `--pre` in `raw`. Its
    redirections are its own heredoc or here-string, output to a file, and `2>&1`, `>&2` or `1>&2`; anything else
    (another descriptor, input from a file) makes it no reader."""
    tokens, words, writes, k = TOKEN.findall(text), [], False, 0
    while k < len(tokens):
        t = tokens[k]
        if not REDIR.fullmatch(t):
            words.append(t)
            k += 1
            continue
        core = t.lstrip("0123456789")
        fd, after = t[:len(t) - len(core)], tokens[k + 1] if k + 1 < len(tokens) else ""
        if not after or REDIR.fullmatch(after):
            return False, False
        if core in ("<<", "<<-", "<<<") and fd in ("", "0"):
            pass
        elif core in (">", ">>", ">|", "&>", "&>>") and fd in ("", "1", "2"):
            writes = writes or (fd != "2" and after != "/dev/null")
        elif not (core == ">&" and (fd, after) in (("", "2"), ("1", "2"), ("2", "1"))):
            return False, False
        k += 2
    if not words:
        return False, False
    name, args = words[0], words[1:]
    if name == "uv" and args[:1] == ["run"]:  # `uv run [flags] python ...`; a flag value ends the match
        k = 1
        while k < len(args) and args[k].startswith("-"):
            k += 1
        return k < len(args) and bool(PYTHON.fullmatch(args[k])), writes
    if name == "tee":
        return True, writes or any(a != "-" and not a.startswith("-") for a in args)
    if raw is not None and name in QUOTE_READERS:
        return name != "rg" or "--pre" not in raw, writes
    return name == "cat" or bool(PYTHON.fullmatch(name)), writes


def rewired(command, parsed):
    """True when nothing in the input is data: it has a group (`(`, `)`, `{`, `}`, or a GROUP_WORDS word in command
    position; the group's output may go on into another program), renames a command or rewires a descriptor (REWIRE_WORDS, REWIRE_TEXT), or
    changes PATH (an assignment, `printf -v`, zsh's `set -A`)."""
    skel = parsed["skel"]
    plain = list(command)
    for _, start, stop in parsed["bodies"]:
        plain[start:stop] = " " * (stop - start)
    plain = re.sub(r"[\"'\\]", "", "".join(plain).lower())
    words = [w for w in WORD_BREAK.split(plain) if w]
    if REWIRE_TEXT.search(plain) or any(w in REWIRE_WORDS or PATH_SET.match(w) for w in words):
        return True
    if re.search(r"[(){}]", skel):
        return True
    for a, b, _ in segments(skel.lower()):  # a keyword counts in command position, after `!`, `time` and the like
        w = skel[a:b].lower().split()
        while w and w[0] in ("!", "time", "-p", "noglob", "nocorrect"):
            w = w[1:]
        if w[:1] and w[0] in GROUP_WORDS:
            return True
    for seg in SEPARATOR.split(plain):
        w = seg.split()
        if w[:1] == ["printf"] and any(a.startswith("-v") for a in w[1:]):
            return True
        if w[:1] == ["set"] and any(a[:1] in "-+" and "a" in a for a in w[1:]):
            return True
    return False


def writes_file(text):
    """True when a simple command of a skeleton sends output to a file: `>`, `>>`, `>|`, `&>`, `&>>`, `<>` or `>&`
    with a name, to anything but /dev/null."""
    tokens = TOKEN.findall(text)
    for k, t in enumerate(tokens):
        core, after = t.lstrip("0123456789"), tokens[k + 1] if k + 1 < len(tokens) else ""
        if core in (">", ">>", ">|", "&>", "&>>", "<>") or (core == ">&" and not re.fullmatch(r"\d+|-", after)):
            if after != "/dev/null":
                return True
    return False


def data_chain(command, skel, segs, s, quotes):
    """True when the input of simple command `s` is data: `s` and every command it pipes into is a data reader (a
    quote reader too when `quotes`); when one of them is not python, every other command is one that places no
    program on PATH (NO_INSTALL, with no output to a file and `rg` with no `--pre`), so no other program takes the
    reader's name; and, when one of them writes a file, every command before them is a plain one (PLAIN_COMMANDS
    or `tee`) and every command after them, or any command at all when one runs in the background, is a shell
    builtin (BUILTINS), so the file is not run, nor found on PATH, in the same call."""
    chain = [s]
    while segs[chain[-1]][2] in ("|", "|&"):
        chain.append(chain[-1] + 1)
    reads = [data_reader(skel[segs[k][0]:segs[k][1]], command[segs[k][0]:segs[k][1]] if quotes else None)
             for k in chain]
    if not all(ok for ok, _ in reads):
        return False
    names = [skel[segs[k][0]:segs[k][1]].split()[:2] for k in chain]
    if not all(PYTHON.fullmatch(w[0]) or w == ["uv", "run"] for w in names):
        for k, (a, b, _) in enumerate(segs):
            w = skel[a:b].split()
            if k in chain or not w:
                continue
            if w[0] not in NO_INSTALL or writes_file(skel[a:b]) or (w[0] == "rg" and "--pre" in command[a:b]):
                return False
    if any(writes for _, writes in reads):
        background = any(sep in ("&", "&|") for _, _, sep in segs)
        for k, (a, b, _) in enumerate(segs):
            w = skel[a:b].split()
            if k in chain or not w:
                continue
            if w[0] not in (BUILTINS if background or k > chain[-1] else PLAIN_COMMANDS | {"tee"}):
                return False
    return True


def data_ops(command, parsed):
    """The indexes of the heredoc and here-string operators whose input is data (data_chain with data readers
    only). None at all when the input is rewired."""
    if rewired(command, parsed):
        return set()
    skel = parsed["skel"]
    segs = segments(skel)
    allowed = set()
    for index, (_, pos, _) in enumerate(parsed["ops"]):
        s = next(k for k, (a, b, _) in enumerate(segs) if a <= pos < b)
        if data_chain(command, skel, segs, s, False):
            allowed.add(index)
    return allowed


def keeps_text(body):
    """True when a quoted string may name a guarded path: one path (it starts with `/`, `~`, `$` or `.`), or it holds
    `/` or a guarded name, and it has no `<`, `>`, `|`, `;`, `&` or line break."""
    return not re.search(r"[<>|;&\n]", body) and (bool(PATH_LIKE.match(body)) or any(
        name in body.lower() for name in KEEP_NAMES))


def scan(command, bodies_only=False):
    """The command with the heredoc bodies a data reader takes (data_ops) taken out and, unless `bodies_only`,
    comments taken out and quoted strings that hold whitespace but no separator (`;`, `&`, `|`, a line break) replaced
    by `Q` when a quote reader takes them (data_chain with `quotes`), except a string keeps_text keeps and the word of
    a here-string that is not data. Any other heredoc body or quoted string is left as written, to be judged as
    commands. None when parse cannot follow the command."""
    parsed = parse(command)
    if parsed is None:
        return None
    allowed = data_ops(command, parsed)
    cuts = [(start, stop, "") for op, start, stop in parsed["bodies"] if op in allowed]
    if not bodies_only:
        cuts += [(start, stop, "") for start, stop in parsed["comments"]]
        raw = [op[2] for k, op in enumerate(parsed["ops"]) if op[0] == "hs" and k not in allowed]
        skel, quiet = parsed["skel"], not rewired(command, parsed)
        segs, readers = segments(skel), {}
        for start, stop in parsed["quotes"]:
            body = command[start + 1:stop - 1]
            if not quiet or any(a <= start < b for a, b in raw) or not re.search(r"\s", body) \
                    or SEPARATOR.search(body) or keeps_text(body):
                continue
            s = next(k for k, (a, b, _) in enumerate(segs) if a <= start < b)
            if s not in readers:
                readers[s] = data_chain(command, skel, segs, s, True)
            if readers[s]:
                cuts.append((start, stop, command[start] + "Q" + command[start]))
    out, at = [], 0
    for start, stop, put in sorted(cuts):
        out.append(command[at:start] + put)
        at = stop
    return "".join(out) + command[at:]


def unsure_command_word(text):
    """True when a word in command position may run a program this reader cannot name: it holds `$`, `*`, `?`, `[`
    or `{`, starts with `=` (zsh's path lookup) or is `.`. Keywords and assignments before it are skipped; after a
    word that runs the next one (`sudo`, `env`, `xargs` ...) and in a command that opens a heredoc, every word
    counts."""
    for seg in re.split(r"[;&|()\n]", re.sub(r"[\"'\\]", "", text.lower())):
        every = "<<" in seg
        for word in seg.split():
            odd = word == "." or word.startswith("=") or (ODD_WORD.search(word) and word not in ("[", "[[", "{"))
            if every:
                if odd:
                    return True
            elif word in RESERVED or re.match(r"^\w+=", word):
                continue
            elif word in RUNS_NEXT:
                every = True
            else:
                if odd:
                    return True
                break
    return False


def built_word(command, parsed):
    """True when the input has a heredoc or a here-string and any word outside the heredoc bodies (quotes and
    backslashes taken off) holds `$`, `*`, `?`, `[` or `{`, or a `=` that is not an assignment or an option value
    (`NAME=x`, `--flag=x`), so `=bash` and zsh's `--x==bash` count."""
    if not parsed["ops"]:
        return False
    bare = list(command)
    for _, start, stop in parsed["bodies"]:
        bare[start:stop] = " " * (stop - start)
    for word in WORD_BREAK.split(re.sub(r"[\"'\\]", "", "".join(bare).lower())):
        if ODD_WORD.search(word) or ("=" in word and not SAFE_EQUALS.match(word)):
            return True
    return False


def simple_form(command):
    """True only for a command this reader fully follows: no `$(`, `$[`, `${`, `$'`, backtick, escaped blank or
    `((`; no shell, `source` or `eval` word anywhere (quotes and backslashes taken off, any case, zsh's `=` too);
    quotes, comments and heredocs parse can read; with a heredoc or a here-string, no built_word; and no command word
    unsure_command_word refuses."""
    if UNSURE.search(command):
        return False
    bare = re.sub(r"[\"'\\]", "", command.lower())
    if any(os.path.basename(w.lstrip("=")) in SHELL_WORDS for w in WORD_BREAK.split(bare) if w):
        return False
    parsed = parse(command)
    if parsed is None or built_word(command, parsed):
        return False
    return not unsure_command_word(scan(command))


def without_data(command):
    """A simple form without its heredoc bodies, comments and whitespace-holding quoted strings (scan). Any other
    command whole and unchanged, followed by the quoted text it pipes or here-string feeds into a shell (as script
    lines) and by a copy with command substitutions turned into line breaks, so the commands inside are judged on
    their own. The parts are joined by a `:` line, so the added text only adds commands to judge. The bodies
    literal_data_cut takes out are data in either case."""
    command = literal_data_cut(command)
    if simple_form(command):
        return scan(command)
    parts = [command]
    for m in PIPE_SHELL.finditer(command):
        fed = command[m.end():].split("\n", 1)[0] if m.group(0).endswith("<<<") else command[:m.start()]
        for q in QUOTED.finditer(fed):
            parts.append((q.group(1) if q.group(1) is not None else q.group(2)).replace("\\n", "\n"))
    parts.append(command.replace("$(", "\n").replace("`", "\n").replace(")", "\n"))
    return "\n:\n".join(parts)


def evidence_hit(tool, tool_input, root, cwd=None):
    """3 for a change to a session transcript (a subagent meta file included), 4 for a change to the review exemption
    file, 5 for a change to what the Agent gate reads (the baseline state, the agent definitions the baseline
    placed), 6 for a change in the lane ledger folder, 10 for a change to the review round ledger or its kept copies,
    else 0."""
    if tool == "Bash":
        command = without_data(tool_input.get("command") or "")  # C-79: data in a simple form is not judged
        if writes_to(command, transcript_token(root), ancestors=ancestors_of(root, "projects")):
            return 3
        if writes_to(command, lanes_token(root), ancestors=ancestors_of(root, "state", "lanes")):
            return 6
        if writes_to(command, plugin_token(root), ancestors=ancestors_of(root, "plugins")):
            return 8
        anc = hook_state_ancestors(root)
        if writes_to(command, engine_token(root), ancestors=anc - ancestors_of(root, "plugins", "data")):
            return 12
        if writes_to(command, hook_state_token(root), ancestors=anc):
            return 13
        cache = {}
        if writes_to(command, lambda token: linked_to_guarded(token, root, cache, cwd)):
            return 9
        ledger_anc = ledger_ancestors(cwd, root)
        if writes_to(command, lambda token: LEDGER_NAME in token, ledger_folder(cwd, root), ledger_anc):
            return 4
        if writes_to(command, rounds_token, ledger_folder(cwd, root), ledger_anc):
            return 10
        whole = tool_input.get("command") or ""
        marked = re.sub(r"[$`{}]", "#", command)  # a glob built at run time or by braces stays unlike the shell's
        if any(writes_to(c, seal_token, ledger_folder(cwd, root), ledger_anc) for c in (command, marked)) or \
                cd_seal_write(command, cwd) or marked != command and writes_to(
                    command, lambda t: SEAL_GLOB.search(collapse(t)) is not None, ledger_folder(cwd, root), ledger_anc):
            # a write naming the seal folder is refused in any project (a first seal is not forged), the rest only in
            # the scope of the seals (seal_scope)
            if writes_to(command, lambda token: SEAL_SEGMENT.search(collapse(token)) is not None) or \
                    seal_scope(whole, cwd, root):
                return 14
        hit = state_wipe(command, cwd, root)  # TD-062: removals that name no guarded file
        if hit and seal_scope(whole, cwd, root):
            return hit
        # a glob fitting another guarded name in a write state_wipe does not read (a redirection, `sed -i`, `touch`)
        if any(writes_to(c, lambda token: seal_token(token, WIPE_NAMES), ledger_folder(cwd, root), ledger_anc)
               for c in (command, marked)) and seal_scope(whole, cwd, root):
            return 14
        names = gate_agents(root)
        anc = ancestors_of(root, "state") | (ancestors_of(root, "agents") if names else frozenset())
        return 5 if writes_to(command, gate_token(root, names), ancestors=anc) else 0
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not path or "\x00" in path:  # no file has a NUL in its name
        return 0
    real = os.path.realpath(path)  # a link to a transcript is the transcript
    if real.lower().endswith((".jsonl", ".meta.json")) and inside(real, str(projects_dir(root))):
        return 3
    if inside(real, str(lanes_dir(root))):
        return 6
    if same_path(real, str(claude_dir(root) / "scripts" / ENGINE_NAME)):
        return 12
    if hook_state_path(real, root):
        return 13
    if linked_to_guarded(path, root, {}, cwd):
        return 9
    plugins = claude_dir(root) / "plugins"
    if same_path(real, str(plugins / "installed_plugins.json")) or inside(real, str(plugins / "cache")):
        return 8
    if LEDGER_NAME in (os.path.basename(path).lower(), os.path.basename(real).lower()) and any(
            same_path(real, f) for f in ledger_files(real, root)):
        return 4
    if rounds_path(real, root):
        return 10
    if seal_path(real, root):
        return 14
    claude = claude_dir(root)
    if same_path(real, str(claude / "state" / BASELINE_STATE)):
        return 5
    if inside(real, str(claude / "agents")) and os.path.basename(real).lower() in gate_agents(root) \
            and same_path(os.path.dirname(real), str(claude / "agents")):
        return 5
    return 0


GUARD_REASON = ("[devenv] Denied: lean mode state belongs to the user and this call would change it. "
                "Keep working within the lean limits.")
BASH_GUARD_REASON = (GUARD_REASON + " This command was judged to end lean mode: it names the state tool "
                     "together with the words for that.")


def expand_braces(text):
    """`pre{a,b}post` -> `preapost prebpost`, innermost lists first, at most BRACE_ROUNDS lists."""
    for _ in range(BRACE_ROUNDS):
        m = BRACE_LIST.search(text)
        if m is None:
            break
        # the word around the list, found by hand: a lazy `\S*?` before the list made each search scan the rest of
        # a long word from every position (seconds for a 14 KB word, judge M6)
        start, end = m.start(), m.end()
        while start and not text[start - 1].isspace():
            start -= 1
        while end < len(text) and not text[end].isspace():
            end += 1
        pre, post = text[start:m.start()], text[m.end():end]
        text = text[:start] + " ".join(pre + alt + post for alt in m.group(1).split(",")) + text[end:]
    return text


def normalized(command):
    """Command text with line continuations joined, lower case, brace lists expanded, and quotes, `$`,
    backslashes, backticks, braces and commas dropped."""
    text = command.replace("\\\r\n", "").replace("\\\n", "").lower()
    return DROPPED.sub("", expand_braces(text))


def lean_off_command(command):
    """True when the normalized command names the state tool and has the words `lean` and `off`. Deliberately
    coarse: the words may sit in another command of the same line (accepted false positive)."""
    text = normalized(command)
    words = set(WORD_BREAK.split(text))
    return STATE_STEM in text and "lean" in words and "off" in words


def guard_hit(tool, tool_input, root):
    if tool == "Bash":
        command = tool_input.get("command")
        if not isinstance(command, str):
            raise ValueError("Bash input has no command string")
        # known limit: a shell that changes the state file directly is not recognized here (docstring)
        return lean_off_command(command)
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not path:
        raise ValueError(f"{tool} input has no file_path string")
    return same_path(path, str(state_file(root)))


CLOSED_REASON = ("[devenv] Denied: engine name in a subagent command outside the allowed forms. A subagent command "
                 "that names an engine script, the order seal or state folder (dispatch-seal, <improve_root>/state/) or "
                 "a verdict file (-verdict) runs only as a read (cat, head, tail, grep, rg, sed -n, wc, ls, jq, find, "
                 "git diff/log/show/status), a test run (python -m unittest), an engine read (dispatch order --dry-run, "
                 "dispatch audit, review status, lanes table/check) or a review lane's verdict heredoc, with no `$`, "
                 "backtick, other heredoc or write into those places. Say in your return what should be run.")
ORDER_KEY = "devenv-requires-order-line"  # hook_agent.ORDER_KEY: the definition key of the implementation tiers
VERDICT_FILE = re.compile(r".+-verdict(?:\.r\d+)?\.md")  # the names review_rounds.key_of reads
VERDICT_REASON = ("[devenv] Denied: an implementation tier (its definition sets `devenv-requires-order-line`) does not "
                  "write a verdict file (`<key>-verdict.md`, `.r<N>.md`) in a records area: a verdict is written by the "
                  "review lane the main session called for it. Put what you found in your return.")
SUBAGENT_UNJUDGED_REASON = ("[devenv] Denied: this subagent call could not be judged ({}), so it does not go ahead. "
                            "Report the command in your return; a defect of the guard is not a reason to work around "
                            "it.")
TIME_LIMIT = 5.0  # seconds for the judgement of one subagent call (main decision 6); POSIX only (SIGALRM)
# The names that close a subagent command (main decision 16): the engine scripts, the seal folder, a verdict file.
ENGINE_SCRIPTS = ("devenv_engine.py", "dispatch_check.py", "review_rounds.py", "lane_ledger.py", "records.py",
                  "evidence_seal.py", "publish_check.py", "test_runner.py")
CLOSED_NAMES = ("devenv_engine", "dispatch_check", "review_rounds", "lane_ledger", "records.py", "evidence_seal",
                "publish_check", "test_runner", SEAL_NAME, "-verdict")
VERDICT_DELIM = "DEVENV_VERDICT_EOF"
VERDICT_HEAD = re.compile(r"cat[ \t]+>[ \t]*([^\s;&|<>()$`'\"*?\[{\\]+)[ \t]+<<[ \t]*'" + VERDICT_DELIM + "'")
PLAIN_READS = {"cat", "head", "tail", "wc", "ls", "jq", "pwd", "cd", "pushd", "popd", "diff", "cmp", "stat", "file",
               "true", "grep", "egrep", "fgrep"}
GIT_READS = {"diff", "log", "show", "status", "blame", "grep", "ls-files", "rev-parse"}
FIND_WRITES = {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"}
SED_WRITE = re.compile(r"(?:^|[;{}\s/0-9,$])[wWe](?:\s|$)")  # a `w`, `W` or `e` command in a sed script
PY_PROGRAM = re.compile(r"^(?:python[0-9.]*|devenv-py\S*)$")
VALUE_OPTIONS = {"--home", "--py", "--timeout", "--root", "--jobs", "--key", "--base", "--email", "--forbidden",
                 "--since"}
ENGINE_READS = {"dispatch": None, "review": {"status"}, "lanes": {"table", "check", "watch"}, "doctor": None,
                "paths": None, "publish-check": None}
REDIR_WORD = re.compile(r"^(\d*)(<<<|<<-?|<>|>>|>\||>&|<&|&>>|&>|>|<)(.*)$")


class OutOfTime(BaseException):
    """SIGALRM past TIME_LIMIT. A BaseException, so no `except Exception` inside a judgement takes it for a failed
    judgement and goes on."""


def state_rel(cwd, root):
    """`<improve_root>/state` (lower case) for the repository at `cwd` (user layer and the main worktree's project
    layer), or from the user layer alone outside a repository."""
    rules = load_sibling("rules_layer")
    project = None
    if isinstance(cwd, str) and os.path.isdir(cwd):
        top, main_tree = rules.git_layers(Path(cwd))
        if top is not None:
            project, _ = rules.project_file(main_tree or top)
    values, _ = rules.paths([user_layer(root), project])
    return values["improve_root"][0].strip("/").lower() + "/state"


def verdict_form(command):
    """True for one verdict heredoc and nothing else: `cat > <path> <<'DEVENV_VERDICT_EOF'`, the body, then a line
    `DEVENV_VERDICT_EOF` that is the first such line and the last line, where <path> is a plain word whose file name
    holds `-verdict` and ends in `.md`."""
    if not isinstance(command, str):
        return False
    lines = command.rstrip("\n").split("\n")
    m = VERDICT_HEAD.fullmatch(lines[0].strip())
    if m is None or len(lines) < 2 or lines[-1] != VERDICT_DELIM or VERDICT_DELIM in lines[1:-1]:
        return False
    name = os.path.basename(m.group(1)).lower()
    return "-verdict" in name and name.endswith(".md")


def type_fields(kind, data, root):
    """The frontmatter of the definitions the type name `kind` names: the one it resolves to (agent_def),
    the one the baseline placed under ~/.claude/agents/ and the bundle's copy, those that exist. A definition that
    cannot be read raises, and the subagent call is refused (judged)."""
    if not isinstance(kind, str) or not kind.strip():
        return []
    kind, ad, claude = kind.strip(), load_sibling("agent_def"), claude_dir(root)
    cwd = data.get("cwd")
    cwd = Path(cwd) if isinstance(cwd, str) and os.path.isdir(cwd) else Path.cwd()
    found, _ = ad.resolve(kind, ad.local_definitions(cwd.resolve(), claude), claude, {})
    paths = [Path(found["path"])] if found.get("found") and found.get("path") else []
    if re.fullmatch(r"[A-Za-z0-9_.-]+", kind):
        paths += [claude / "agents" / f"{kind}.md", SCRIPTS_DIR.parent / "baseline" / "files" / "agents" / f"{kind}.md"]
    return [ad.frontmatter(p) for p in paths if p.is_file()]


META_KIND_MAX = 252  # a longer meta type is no file name (255 bytes with .md): untyped, the same on every Python


def tier_fields(data, root):
    """The frontmatter of the definitions the subagent's type names (type_fields): its agent_type, and for a call with
    an agent_id whose agent_type finds none, the customAgentType of its meta file (agent_def.meta_type), since a
    teammate's agent_type is its lane name. No meta file, one that cannot be read, or a type over META_KIND_MAX
    characters (no file has that name, and Path.is_file raises for it on some Pythons) leaves the call untyped ([])."""
    fields = type_fields(data.get("agent_type"), data, root)
    agent = data.get("agent_id")
    if fields or not (isinstance(agent, str) and agent):
        return fields
    kind = load_sibling("agent_def").meta_type(data)
    if isinstance(kind, str) and len(kind.strip()) > META_KIND_MAX:
        return []
    return type_fields(kind, data, root)


def review_tier(data, root):
    """True when the subagent's type is a review tier: a definition of it denies Write (`disallowedTools`) and none
    sets ORDER_KEY."""
    fields = tier_fields(data, root)
    return bool(fields) and not any(f.get(ORDER_KEY) for f in fields) and any(
        "write" in re.split(r"[\s,]+", " ".join(f.get("disallowedTools") if isinstance(f.get("disallowedTools"), list)
                                               else [str(f.get("disallowedTools") or "")]).lower()) for f in fields)


def writes_verdict(tool_input, root):
    """True when a Write or Edit path is a verdict file (VERDICT_FILE) inside an improve root of its repository."""
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not path or "\x00" in path or not VERDICT_FILE.fullmatch(os.path.basename(path)):
        return False
    real = os.path.realpath(path)
    return any(inside(real, str(folder.parent)) for folder in state_folders(real, root))


VERDICT_MARK = "-verdict"  # the closed name of a verdict file, scoped to the records areas (order decision 0)
DEFAULT_RECORDS = (".claude/reports", ".improve")  # rules_layer.PATH_DEFAULTS records_root and improve_root
INTERPRETER_WORDS = {"node", "perl", "ruby", "awk", "gawk", "mawk", "nawk", "eval", "source"}
NULL_SINKS = ("/dev/null", "/dev/stdout", "/dev/stderr")
SHELL_WORD = re.compile(r"""(?:[^\s;&|()<>'"\\]|\\.|'[^']*'|"(?:[^"\\]|\\.)*")+""", re.S)
BASE_FLAGS = ("-C", "--directory", "--git-dir", "--work-tree", "--chdir")
MAX_BASES = 32  # folders a command may change into before its relative words count as named
MAX_LOOKUPS = 8  # repositories other than the call's that a command's verdict words may reach
LINK_WORDS, LINK_LENGTH = 64, 4096  # path words the link check resolves, and the longest one (order decision 4)
FOLD_STRINGS, FOLD_LENGTH = 5000, 10000  # folded strings kept per command, and the longest one
GUARDED_STRINGS = tuple(n for n in CLOSED_NAMES) + (LEDGER_NAME, ROUNDS_NAME, RUNNING_NAME, ARCHIVE_NAME)


def unquote(word):
    """A shell word with its quotes and backslashes taken off as bash reads them (no expansion)."""
    out, i, n = [], 0, len(word)
    while i < n:
        c = word[i]
        if c == "'":
            j = word.find("'", i + 1)
            j = n if j < 0 else j
            out.append(word[i + 1:j])
            i = j + 1
        elif c == '"':
            i += 1
            while i < n and word[i] != '"':
                if word[i] == "\\" and i + 1 < n and word[i + 1] in '"\\$`':
                    i += 1
                out.append(word[i])
                i += 1
            i += 1
        elif c == "\\" and i + 1 < n:
            out.append(word[i + 1])
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def write_sign(command):
    """True when a Bash command may write a file in a way the closed list cannot follow to a folder (order decision
    0): writes_to with any target but a null sink (a redirection, a write, move, target or attribute command,
    touch, mkdir, mkfifo, mknod, dd of=, sed -i, find -exec with a write command), a redirection to a file in any
    spelling (`>|`, `<>`, `>&`, `&>`), an interpreter or shell word (python, a shell, node, perl, ruby, awk, eval,
    source), a sed `w`/`W`/`e` command, a find write action, `--output`, `-o <x>`, `of=`, or `git -c`."""
    if writes_to(command, lambda token: token not in NULL_SINKS and not re.fullmatch(r"&?\d*-?", token)):
        return True
    parsed = parse(command)
    if writes_file(parsed["skel"] if parsed is not None else command):
        return True
    norm = normalized(command)
    for seg in SEGMENT_BREAK.split(norm):
        words = [w for w in WORD_BREAK.split(seg) if w]
        names = [os.path.basename(w) for w in words]
        for k, (w, name) in enumerate(zip(words, names)):
            if PY_PROGRAM.match(name) or name in SHELLS or name in INTERPRETER_WORDS:
                return True
            if w.startswith("--output") or w.startswith("of=") or (w == "-o" and k + 1 < len(words)):
                return True
        if "sed" in names and any(SED_WRITE.search(w) for w in words[names.index("sed") + 1:]):
            return True
        if "find" in names and FIND_WRITES & set(words):
            return True
        if "git" in names and "-c" in words[names.index("git") + 1:]:
            return True
    return False


def repo_records(path, root, cache):
    """The records areas (key_path) of the repository holding `path`: records_root and improve_root from the user
    layer and the project layers of the main worktree and the toplevel, and the engine defaults (DEFAULT_RECORDS),
    under the main worktree and the toplevel. Empty outside a repository. None past MAX_LOOKUPS repositories."""
    here = Path(path)
    while not os.path.isdir(here) and here.parent != here:  # os.path.isdir: a name too long is no folder
        here = here.parent
    real = key_path(here)
    for top, areas in cache.get("repos", []):
        if under(real, top):
            return areas
    if len(cache.setdefault("repos", [])) >= MAX_LOOKUPS:
        return None
    rules = load_sibling("rules_layer")
    top, main_tree = rules.git_layers(here)
    if top is None:
        cache["repos"].append((real, []))
        return []
    rels = set(DEFAULT_RECORDS)
    for base in {top, main_tree or top}:
        project, _ = rules.project_file(base)
        values, _ = rules.paths([user_layer(root), project])
        rels |= {values["records_root"][0], values["improve_root"][0]}
    areas = sorted({key_path(base / rel.strip("/")) for base in (top, main_tree) if base is not None for rel in rels})
    cache["repos"].append((key_path(top), areas))
    if main_tree is not None:
        cache["repos"].append((key_path(main_tree), areas))
    return areas


def in_records(path, root, cache):
    """True (or None past the lookup cap) when a path is in a records area of its repository or of the call's, or
    passes through a folder named as an engine default (`.improve`, `.claude/reports`) anywhere."""
    plain = os.path.normpath(path)
    low = plain.lower().replace(os.sep, "/") + "/"
    if any("/" + rel + "/" in low for rel in DEFAULT_RECORDS):
        return True
    found = False
    for where in (path, cache["cwd"]):
        areas = repo_records(where, root, cache)
        if areas is None:
            return None
        real = key_path(path)
        found = found or any(under(real, a) or under(key_path(plain), a) for a in areas)
    return found


def verdict_named(command, cwd, root):
    """True when the `-verdict` name in a subagent command counts as naming a verdict file (order decision 0): the
    command has a write sign (write_sign); or a word holding the name is built at run time (`$`, a backtick, a
    brace), has a `=`, has a glob in its folder part, or, resolved from the call's folder and from every folder a
    literal `cd`, `pushd`, `-C`, `--directory`, `--git-dir`, `--work-tree` or `--chdir` names (all of them, in any
    order: a folder change that ends with its command is still followed), is in a records area (in_records); or a
    folder change this reader cannot follow (`cd $X`, `cd -`, `cd` with no folder, `popd`, a subshell) stands in the
    command; or the command cannot be read."""
    text = command.replace("\\\r\n", "").replace("\\\n", "")
    if write_sign(text) or not (isinstance(cwd, str) and os.path.isdir(cwd)):
        return True
    parsed = parse(text)
    if parsed is None or re.search(r"[()]", parsed["skel"]):
        return True
    bases, unsure, marked = {cwd}, False, []
    for a, b, _ in segments(parsed["skel"]):
        raws = SHELL_WORD.findall(text[a:b])
        words = [unquote(w) for w in raws]
        for k, w in enumerate(words):
            value = None
            if w in ("cd", "pushd") or w in BASE_FLAGS:
                value = words[k + 1] if k + 1 < len(words) else ""
                if w in ("cd", "pushd") and (not value or value.startswith("-")):
                    unsure = True
                    continue
            elif w == "popd":
                unsure = True
            elif any(w.startswith(f + "=") for f in BASE_FLAGS[1:]):
                value = w.split("=", 1)[1]
            elif w.startswith("-C") and len(w) > 2:
                value = w[2:]
            if value is None:
                if VERDICT_MARK in normalized(raws[k]) or VERDICT_MARK in w.lower():
                    marked.append((raws[k], w))
                continue
            if not value or value.startswith("-") or re.search(r"[$`*?\[{]", value):
                unsure = True
                continue
            value = os.path.expanduser(value)
            bases |= {os.path.normpath(os.path.join(base, value)) for base in bases}
            if len(bases) > MAX_BASES:
                return True
    if not marked:
        return VERDICT_MARK in normalized(text)  # the name only where no word shows it: built by the shell
    if unsure:
        return True
    cache = {"cwd": cwd}
    for raw, word in marked:
        if re.search(r"[$`{}]", raw) or "=" in word:
            return True
        folder = os.path.dirname(word)
        if WIPE_GLOB.search(folder):
            return True
        word = os.path.expanduser(word)
        for full in [word] if os.path.isabs(word) else [os.path.join(base, word) for base in bases]:
            hit = in_records(full, root, cache)
            if hit is None or hit:
                return True
    return False


def python_code(command):
    """The python code a command hands an interpreter: `-c` arguments of a python word (also after `uv run`),
    heredoc bodies and here-string words when a python word stands in the command. At most 200 000 characters."""
    if not any(PY_PROGRAM.match(os.path.basename(w)) for w in WORD_BREAK.split(normalized(command)) if w):
        return []
    found = []
    parsed = parse(command)
    if parsed is not None:
        found += [command[start:stop] for _, start, stop in parsed["bodies"]]
        found += [unquote(command[op[2][0]:op[2][1]]) for op in parsed["ops"] if op[0] == "hs"]
        spans = [command[a:b] for a, b, _ in segments(parsed["skel"])]
    else:
        spans = SEGMENT_BREAK.split(command)
    for span in spans:
        try:
            words = shlex.split(span)
        except ValueError:
            continue
        for k, w in enumerate(words):
            if PY_PROGRAM.match(os.path.basename(w)):
                j = k + 1
                while j < len(words) and words[j].startswith("-") and words[j] != "-":
                    if re.fullmatch(r"-[A-Za-z]*c", words[j]) and j + 1 < len(words):
                        found.append(words[j + 1])
                        break
                    if words[j].startswith("-c") and len(words[j]) > 2:
                        found.append(words[j][2:])
                        break
                    j += 1
    out, size = [], 0
    for code in found:
        size += len(code)
        if size > 200000:
            break
        out.append(code)
    return out


PATH_CALLS = {"Path", "PurePath", "PosixPath", "PurePosixPath", "WindowsPath", "PureWindowsPath"}


def fold(node, env, depth=0):
    """The string a python expression makes from constants alone, or None: a string constant, a name bound to one,
    `+`, adjacent literals, an f-string of foldable parts, `sep.join([...])`, `os.path.join(...)`, `Path(...)`,
    `/` between them, `'%s' % (...)`, `'{}'.format(...)` and `str(...)`. No width or format spec is folded."""
    if depth > 40:
        return None
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.Name):
        return env.get(node.id)
    if isinstance(node, ast.JoinedStr):
        parts = []
        for v in node.values:
            if isinstance(v, ast.FormattedValue):
                if v.format_spec is not None:
                    return None
                v = v.value
            s = fold(v, env, depth + 1)
            if s is None:
                return None
            parts.append(s)
        return "".join(parts)
    result = None
    if isinstance(node, ast.BinOp):
        left, right = fold(node.left, env, depth + 1), None
        if isinstance(node.op, ast.Mod) and left is not None and not re.search(r"%[-+ #0]*[\d*]", left):
            items = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
            values = [fold(e, env, depth + 1) for e in items]
            if all(v is not None for v in values):
                try:
                    result = left % tuple(values)
                except (TypeError, ValueError):
                    return None
        else:
            right = fold(node.right, env, depth + 1)
            if left is None or right is None:
                return None
            if isinstance(node.op, ast.Add):
                result = left + right
            elif isinstance(node.op, ast.Div):
                result = left.rstrip("/") + "/" + right
    elif isinstance(node, ast.Call) and not node.keywords:
        func, args = node.func, [fold(a, env, depth + 1) for a in node.args]
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
        if any(a is None for a in args):
            return None
        owner = fold(func.value, env, depth + 1) if isinstance(func, ast.Attribute) else None
        if name == "join" and owner is not None and len(node.args) == 1 and isinstance(
                node.args[0], (ast.List, ast.Tuple)):
            items = [fold(e, env, depth + 1) for e in node.args[0].elts]
            result = owner.join(items) if all(i is not None for i in items) else None
        elif name == "join" and owner is None and args:
            result = "/".join(args)
        elif name == "format" and owner is not None:
            import string
            try:
                if any(spec or conv for _, _, spec, conv in string.Formatter().parse(owner)):
                    return None
                result = owner.format(*args)
            except (IndexError, KeyError, ValueError):
                return None
        elif name in PATH_CALLS and args:
            result = "/".join(args)
        elif name == "joinpath" and isinstance(func, ast.Attribute):
            base = fold(func.value, env, depth + 1)
            result = "/".join([base] + args) if base is not None else None
        elif name == "str" and len(args) == 1:
            result = args[0]
    return result if result is None or len(result) <= FOLD_LENGTH else None


def folded_strings(command):
    """Every string fold makes from the python code of a command (python_code); code that does not parse adds
    nothing (judged as before)."""
    out = []
    for code in python_code(command):
        try:
            tree = ast.parse(code)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            continue
        env = {}
        for _ in range(2):  # a name bound after its use in the text, as `b = a + 'x'` before `a = ...` in a loop
            for node in ast.walk(tree):
                target = node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1 else \
                    node.target if isinstance(node, ast.AnnAssign) and node.value is not None else None
                if isinstance(target, ast.Name):
                    value = fold(node.value, env)
                    if value is not None:
                        env[target.id] = value
        for node in ast.walk(tree):
            if isinstance(node, ast.expr):
                value = fold(node, env)
                if value is not None:
                    out.append(value)
                    if len(out) >= FOLD_STRINGS:
                        return out
    return out


def link_named(command, cwd, root, extra=()):
    """True when a path word of a subagent command (no `$` or backtick; `extra` adds folded strings) resolves, from
    the call's folder and through links, into a `<improve_root>/state` folder (of the call's repository, or one
    named so under any folder), or when a `ln` in the same command takes a source at, inside or above such a folder
    (the link it makes does not exist yet when this runs). More than LINK_WORDS path words, or one longer than
    LINK_LENGTH, count as named (order decision 4)."""
    if not (isinstance(cwd, str) and os.path.isdir(cwd)):
        return False
    rel = state_rel(cwd, root)
    states = []
    for imp in wipe_layout(cwd, root):
        states.append(os.path.join(imp, "state"))
    rels = {rel, ".improve/state"}

    def guarded(path, above=False):
        real = key_path(path)
        if any(under(real, s) or (above and under(s, real)) for s in states):
            return True
        low = real.replace(os.sep, "/").lower() + "/"
        return any("/" + r + "/" in low for r in rels)

    text = command.replace("\\\r\n", "").replace("\\\n", "")
    parsed = parse(text)
    spans = [text[a:b] for a, b, _ in segments(parsed["skel"])] if parsed is not None else SEGMENT_BREAK.split(text)
    seen, count = set(), 0
    for span in spans:
        raws = SHELL_WORD.findall(span)
        words = [unquote(w) for w in raws]
        lead = [w for w in words if not (w in PREFIX_WORDS or re.match(r"^\w+=", w))]
        if lead and os.path.basename(lead[0]) == "ln":
            plain = [w for w in lead[1:] if not w.startswith("-") and "$" not in w and "`" not in w]
            sources = plain[:-1] if len(plain) >= 2 else plain
            target = wipe_resolve(plain[-1], cwd) if len(plain) >= 2 else cwd
            places = [cwd, target, os.path.dirname(target)]
            if any(guarded(wipe_resolve(s, p), above=True) for s in sources for p in places):
                return True
        for raw, word in zip(raws, words):
            if "$" in raw or "`" in raw or word.startswith("-") or not word or word in seen:
                continue
            seen.add(word)
            if len(word) > LINK_LENGTH:
                return True
            if "/" not in word and not word.startswith("~") and not os.path.islink(os.path.join(cwd, word)):
                continue
            count += 1
            if count > LINK_WORDS:
                return True
            if guarded(wipe_resolve(word, cwd)):
                return True
    roots = {key_path(p) for s in states for p in (s, os.path.dirname(s))}
    for s in extra:
        if s and len(s) <= LINK_LENGTH and key_path(wipe_resolve(s, cwd)) in roots:
            return True  # python code naming the improve root or its state folder itself (`os.rename('.improve', x)`)
        if "/" in s and len(s) <= LINK_LENGTH and s not in seen:
            seen.add(s)
            count += 1
            if count > LINK_WORDS * 2:
                return True
            if guarded(wipe_resolve(s, cwd)):
                return True
    return False


def closed_names(command, cwd, root, writing=False):
    """True when the command names what the closed allow list guards: an engine script (a glob word that fits one
    counts), the seal folder, `<improve_root>/state`, in its text as written or normalized; a verdict file name
    (`-verdict`) when the command writes (`writing`, a redirection target or a log path) or verdict_named counts it;
    a guarded name or path that its python code folds from constant pieces (folded_strings, TD-066); a path that
    reaches the state folder through a link (link_named, TD-066); or an interpreter whose script word is built at
    run time (`python3 "$E" review record`). Full-line `#` comments of a python heredoc body are not read (a comment
    runs nothing)."""
    text = command
    parsed = parse(command)
    if parsed is not None:
        skel, segs = parsed["skel"], segments(parsed["skel"])
        cuts = []
        for op, start, stop in parsed["bodies"]:
            pos = parsed["ops"][op][1]
            first = skel[next(a for a, b, _ in segs if a <= pos < b):pos].split()[:2]
            if first and (PYTHON.fullmatch(first[0]) or first == ["uv", "run"]):
                cuts.append((start, stop))
        for start, stop in reversed(cuts):
            body = "\n".join(ln for ln in command[start:stop].split("\n") if not ln.lstrip().startswith("#"))
            text = text[:start] + body + text[stop:]
    state = re.compile(r"(?:^|[^\w.-])" + re.escape(state_rel(cwd, root)) + r"(?![\w.-])")
    verdict = False
    for variant in (text.lower(), normalized(text)):
        if any(n in variant for n in CLOSED_NAMES if n != VERDICT_MARK) or state.search(variant):
            return True
        verdict = verdict or VERDICT_MARK in variant
    words = [w for w in re.split(r"[\s;&|()<>'\"]+", text.lower()) if w]
    for i, word in enumerate(words):
        if any(c in word for c in "*?[") and any(fnmatch.fnmatch(n, os.path.basename(word))
                                                 for n in ENGINE_SCRIPTS + (SEAL_NAME,)):
            return True
        if PY_PROGRAM.match(os.path.basename(word)):
            j = i + 1
            while j < len(words) and words[j].startswith("-") and words[j] not in ("-m", "-c", "-"):
                j += 1
            if j < len(words) and re.search(r"[$`*?\[{]", words[j]):
                return True
    if verdict and (writing or verdict_named(command, cwd, root)):
        return True
    folded = folded_strings(command)
    if any(n in s.lower() for s in folded for n in GUARDED_STRINGS) or any(state.search(s.lower()) for s in folded):
        return True
    return link_named(command, cwd, root, folded)


def sensitive_target(word, cwd, root):
    """True for a redirection target or log path that names a guarded place; a verdict name counts as written."""
    return closed_names(word, cwd, root, writing=True) or "$" in word or "`" in word


def engine_read(script, args):
    """True when the words after an engine script are a read: the entry with dispatch order --dry-run (no --reseal,
    no close), dispatch audit, review status, lanes table/check/watch, doctor, paths or publish-check; dispatch_check
    with order --dry-run, audit or help; review_rounds status; lane_ledger table/check/watch; test_runner with no
    `--log` into a guarded place (checked by the caller)."""
    words, i = [], 0
    while i < len(args):
        if args[i] in VALUE_OPTIONS:
            i += 2
            continue
        if not args[i].startswith("-"):
            words.append(args[i])
        i += 1
    flags = [a for a in args if a.startswith("-")]
    if any(a.startswith("--reseal") or a in ("--judged", "--sorted", "--reason") for a in args):
        return False
    if script == "devenv_engine.py":
        if not words:
            return False
        cmd, rest = words[0], words[1:]
        if cmd not in ENGINE_READS:
            return False
        if cmd == "dispatch":
            return rest[:1] == ["audit"] or (rest[:1] == ["order"] and "--dry-run" in flags and "close" not in rest) \
                or (not rest and bool({"--help", "-h"} & set(flags)))
        return ENGINE_READS[cmd] is None or bool(rest[:1] and rest[0] in ENGINE_READS[cmd])
    if script == "dispatch_check.py":
        return (words[:1] == ["order"] and "--dry-run" in flags and "close" not in words) or words[:1] == ["audit"] \
            or (not words and bool({"--help", "-h"} & set(flags)))
    if script == "review_rounds.py":
        return words[:1] == ["status"]
    if script == "lane_ledger.py":
        return bool(words[:1]) and words[0] in ("table", "check", "watch")
    return script == "test_runner.py"


def python_form(argv, cwd, root):
    """True for an interpreter call the closed list allows: `-m unittest`, `-m py_compile`, `-m json.tool`, a test
    file (`test_*.py`), or an engine script (or `-m` module) with a read (engine_read)."""
    i = 0
    while i < len(argv) and argv[i].startswith("-") and argv[i] not in ("-m", "-c", "-") \
            and not argv[i].startswith("-m"):
        i += 1
    if i >= len(argv):
        return False
    if argv[i].startswith("-m"):
        module = argv[i][2:] or (argv[i + 1] if i + 1 < len(argv) else "")
        rest = argv[i + 1:] if argv[i][2:] else argv[i + 2:]
        if module in ("unittest", "py_compile", "json.tool"):
            return True
        script = module.rsplit(".", 1)[-1] + ".py"
        return script in ENGINE_SCRIPTS and engine_read(script, rest)
    if argv[i] in ("-c", "-"):
        return False
    script, rest = os.path.basename(argv[i]), argv[i + 1:]
    if re.fullmatch(r"test_\w*\.py", script) and "/tests/" in "/" + argv[i]:
        return True
    if script == "test_runner.py":
        return not any(a.startswith("--log") and sensitive_target(a, cwd, root) for a in rest) and not any(
            rest[k] == "--log" and k + 1 < len(rest) and sensitive_target(rest[k + 1], cwd, root)
            for k in range(len(rest)))
    return script in ENGINE_SCRIPTS and engine_read(script, rest)


def segment_allowed(text, skel, cwd, root):
    """True when one simple command is an allowed form: its redirections only duplicate a descriptor, read a file or
    write outside the guarded places, and its words are a read, a test run or an engine read. `skel` is the command's
    skeleton (parse): an operator outside quotes is set apart first, so `->file` is `-` and `>file` as bash reads it."""
    spaced, at = [], 0
    for m in REDIR.finditer(skel):
        spaced += [text[at:m.start()], " ", text[m.start():m.end()], " "]
        at = m.end()
    try:
        words = shlex.split("".join(spaced) + text[at:])
    except ValueError:
        return False
    argv, k = [], 0
    while k < len(words):
        m = REDIR_WORD.match(words[k])
        if m is None:
            argv.append(words[k])
            k += 1
            continue
        target = m.group(3) or (words[k + 1] if k + 1 < len(words) else "")
        k += 1 if m.group(3) else 2
        op = m.group(2)
        if op in ("<<", "<<-", "<<<") or not target:
            return False
        if op in (">&", "<&") and re.fullmatch(r"\d+|-", target):
            continue
        if op == "<" or not sensitive_target(target, cwd, root):
            continue
        return False
    if argv[:1] == ["nice"]:  # `nice [-n N]` runs the rest unchanged
        argv = argv[3:] if argv[1:2] == ["-n"] else argv[2:] if re.fullmatch(r"-n?-?\d+", "".join(argv[1:2])) \
            else argv[1:]
    if not argv or re.match(r"^\w+=", argv[0]):
        return False
    prog, args = os.path.basename(argv[0]), argv[1:]
    if prog in PLAIN_READS:
        return True
    if prog == "rg":
        return not any(a.startswith("--pre") for a in args)
    if prog == "sed":
        return "-n" in args and not any(a.startswith("-i") or a.startswith("--in-place") or SED_WRITE.search(a)
                                        for a in args)
    if prog == "find":
        return not FIND_WRITES & set(args)
    if prog == "git":
        while args[:1] in (["--no-pager"], ["-C"]):
            args = args[2:] if args[0] == "-C" else args[1:]
        return bool(args) and args[0] in GIT_READS and not any(a.startswith("--output") for a in args)
    if prog == "uv" and args[:1] == ["run"]:
        args = args[1:]
        while args and args[0].startswith("-"):
            args = args[2:] if args[0] in ("--directory", "--with", "--python", "--project") else args[1:]
        if not args or not PY_PROGRAM.match(os.path.basename(args[0])):
            return False
        return python_form(args[1:], cwd, root)
    if PY_PROGRAM.match(prog):
        return python_form(args, cwd, root)
    if prog in ENGINE_SCRIPTS:  # a script run as the program itself
        return engine_read(prog, args)
    return False


def closed_out(command, data, root):
    """True when a subagent's Bash command names what the closed allow list guards (closed_names) and is not an
    allowed form: a verdict heredoc (not from an implementation tier), or simple commands joined by `;`, `&&`, `||`
    or `|`, each one an allowed form (segment_allowed), with no `$`, backtick, group, background job, heredoc or
    here-string. Main decision 16."""
    if not isinstance(command, str):
        return True
    cwd = data.get("cwd")
    if not closed_names(command, cwd, root):
        return False
    if verdict_form(command):
        return implementation_tier(data, root)
    if "$" in command or "`" in command:
        return True
    parsed = parse(command)
    if parsed is None or parsed["ops"] or re.search(r"[(){}]", parsed["skel"]):
        return True
    for a, b, sep in segments(parsed["skel"]):
        if sep in ("&", "&|", ";;", ";&"):
            return True
        stop = next((c for c, _ in parsed["comments"] if a <= c < b), b)  # a comment is no word
        if command[a:stop].strip() and not segment_allowed(command[a:stop], parsed["skel"][a:stop], cwd, root):
            return True
    return False


def implementation_tier(data, root):
    """True when the subagent's type is an implementation tier: a definition of it (tier_fields) sets ORDER_KEY."""
    return any(f.get(ORDER_KEY) for f in tier_fields(data, root))


def judged(data, root):
    """decide() with a time limit and fail-closed for a subagent call (`agent_id`): a judgement that raises, or that
    does not end within TIME_LIMIT seconds (SIGALRM on the main thread; none on Windows), refuses the call (counter
    `guard` 17). A main session call is decided as before, its errors raised to main()."""
    agent = data.get("agent_id")
    if not (isinstance(agent, str) and agent):
        return decide(data, root)
    timer = hasattr(signal, "setitimer") and threading.current_thread() is threading.main_thread()
    judging = [True]

    def expired(signum, frame):
        if judging[0]:
            raise OutOfTime()
    old = signal.signal(signal.SIGALRM, expired) if timer else None
    try:
        if timer:
            signal.setitimer(signal.ITIMER_REAL, TIME_LIMIT)
        result = decide(data, root)
        judging[0] = False
        return result
    except OutOfTime:
        why = f"no decision within {TIME_LIMIT:g} s"
    except Exception as exc:  # a defect here must not let a subagent call through unjudged
        why = type(exc).__name__
    finally:
        judging[0] = False
        if timer:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, old)
    return deny(SUBAGENT_UNJUDGED_REASON.format(why)), {"guard": 17, "unknown": 0}, None


def decide(data, root):
    """(output dict or None, event counters or None, lean_on) for one PreToolUse input."""
    tool = data.get("tool_name")
    if tool not in TOOLS:
        return None, None, None
    agent = data.get("agent_id")
    if tool == "Read" and isinstance(agent, str) and agent:  # the lean-off guard covers subagents too
        return None, None, None
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        raise ValueError("tool_input is not an object")
    if tool == "Bash" and isinstance(agent, str) and agent and not isinstance(tool_input.get("command"), str):
        raise ValueError("Bash input has no command string")  # judged() refuses it
    # transcripts and the exemption file are guarded whether lean mode is on or off, in subagents too
    try:
        hit = evidence_hit(tool, tool_input, root, data.get("cwd")) if tool != "Read" else 0
    except Exception as exc:  # a judgement that fails on a guarded path refuses; anything else goes on
        if guarded_text(tool, tool_input, root):
            return deny(JUDGEMENT_REASON + f" ({type(exc).__name__})"), {"guard": 3, "unknown": 0}, None
        print(f"hook_read: evidence judgement failed ({type(exc).__name__}: {exc}); the call names no guarded "
              f"path and goes on", file=sys.stderr)
        hit = 0
    if hit == 3:
        return deny(BASH_TRANSCRIPT_REASON if tool == "Bash" else TRANSCRIPT_REASON), {"guard": 3, "unknown": 0}, None
    if hit == 4:
        return deny(LEDGER_REASON), {"guard": 4, "unknown": 0}, None
    if hit == 5:
        return deny(GATE_FILES_REASON), {"guard": 5, "unknown": 0}, None
    if hit == 6:
        return deny(LANES_REASON), {"guard": 6, "unknown": 0}, None
    if hit == 8:
        return deny(PLUGINS_REASON), {"guard": 8, "unknown": 0}, None
    if hit == 9:
        return deny(LINK_REASON), {"guard": 9, "unknown": 0}, None
    if hit == 10:
        return deny(ROUNDS_REASON), {"guard": 10, "unknown": 0}, None
    if hit == 12:
        return deny(ENGINE_REASON), {"guard": 12, "unknown": 0}, None
    if hit == 13:
        return deny(HOOK_STATE_REASON), {"guard": 13, "unknown": 0}, None
    if hit == 14:
        return deny(SEAL_REASON), {"guard": 14, "unknown": 0}, None
    sub_bash = tool == "Bash" and isinstance(agent, str) and bool(agent)
    # a review lane's verdict heredoc (one `cat > <name>-verdict*.md <<'DEVENV_VERDICT_EOF'`): its body is data, so the
    # subagent guards below do not read it (main decision 17); the target path was judged above
    if sub_bash and verdict_form(tool_input.get("command")) and review_tier(data, root):
        sub_bash = False
    # a subagent may read the lane ledger but not change it (agent_id is the only sign of a subagent call)
    if sub_bash and lanes_change(tool_input.get("command") or ""):
        return deny(SUBAGENT_LANES_REASON), {"guard": 7, "unknown": 0}, None
    # only the main session records a review round, as only it adds lane rows; `review status` is a read
    if sub_bash and review_change(tool_input.get("command") or ""):
        return deny(SUBAGENT_REVIEW_REASON), {"guard": 11, "unknown": 0}, None
    # only the main session seals and closes an order; a subagent may check one with --dry-run (O14 2)
    if sub_bash and dispatch_change(tool_input.get("command") or ""):
        return deny(SUBAGENT_DISPATCH_REASON), {"guard": 15, "unknown": 0}, None
    # closed allow list (main decision 16): a subagent command that names an engine script, the seal or state folder
    # or a verdict file passes only in an allowed form
    # an implementation tier's verdict heredoc is refused outside the scope of the seals too (E4)
    if sub_bash and closed_out(tool_input.get("command"), data, root) and (
            verdict_form(tool_input.get("command")) or
            seal_scope(tool_input.get("command"), data.get("cwd"), root)):
        return deny(CLOSED_REASON), {"guard": 14, "unknown": 0}, None
    # a verdict is the review lane's: an implementation tier does not write one with Write or Edit (decision 12)
    if tool in ("Write", "Edit") and isinstance(agent, str) and agent and writes_verdict(tool_input, root) \
            and implementation_tier(data, root):
        return deny(VERDICT_REASON), {"guard": 16, "unknown": 0}, None
    # the context stop hook's settings are guarded whether lean mode is on or off, in subagents too
    section = settings_hit(tool, tool_input, root, data.get("cwd")) if tool != "Read" else None
    if section is not None:
        plain, bash = SECTION_REASONS[section]
        return deny(bash if tool == "Bash" else plain), {"guard": 2, "unknown": 0}, None
    if tool != "Read" and not guard_hit(tool, tool_input, root):
        return None, None, None
    cwd, session = data.get("cwd"), data.get("session_id")
    status = load_sibling("devenv_state").lean_status(cwd, session if isinstance(session, str) else None,
                                                      root=root, strict=True)
    if status.get("scope") == "unknown":
        message = (f"[devenv] lean mode state unreadable ({status.get('error')}); lean enforcement skipped "
                   f"for this {tool} call.")
        return {"systemMessage": message}, {"guard": 0, "unknown": 1}, None
    if status.get("on") is not True:
        return None, None, False
    if tool == "Read":
        out, counters = read_decision(tool_input, cwd, root, session)
        return out, counters, True
    return deny(BASH_GUARD_REASON if tool == "Bash" else GUARD_REASON), {"guard": 1, "unknown": 0}, True


def main(argv=None):
    try:
        parser = Parser(prog="hook_read.py", description="devenv PreToolUse hook (Read, Write, Edit, Bash)")
        parser.add_argument("--root", default=None, help="state and ~/.claude stand-in for tests and replay")
        args = parser.parse_args(argv)
    except ArgumentError as exc:
        print(f"hook_read: {exc}", file=sys.stderr)
        return 1
    try:
        load_sibling("devenv_state").utf8_stdin()
    except Exception:  # input preparation must not end the hook, so the plain read goes on and judged() keeps a subagent call closed
        pass
    raw = sys.stdin.read()
    try:
        data = json.loads(raw)
    except ValueError as exc:
        print(f"hook_read: stdin is not JSON ({exc}); call passed unchecked", file=sys.stderr)
        return 1
    if not isinstance(data, dict):
        print("hook_read: stdin is not a JSON object; call passed unchecked", file=sys.stderr)
        return 1
    try:
        out, counters, lean_on = judged(data, args.root)
    except ValueError as exc:
        print(f"hook_read: unexpected input ({exc}); call passed unchecked", file=sys.stderr)
        return 1
    if counters is not None:
        load_sibling("events").record("read_deny", lean_on=lean_on, root=args.root, **counters)
    if out is not None:
        # ASCII escapes: a character the stdout encoding cannot write (a lone surrogate from a file name, a narrow locale) must not end the hook and drop the decision
        print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
