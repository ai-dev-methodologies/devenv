#!/usr/bin/env python3
"""Lane ledger: the waiting rows of the main session's remaining-work table, each with the blocker that keeps it
from being dispatched and the evidence the engine checks, and the running and returned lanes read from the
session folder.

  <python> ~/.claude/scripts/devenv_engine.py lanes <command> ...   (the fixed entry; or this script directly)
  add <name> --blocker <kind> --evidence <text> [--needs <path>] [--blocker ...] [--files <path>...] [--eta-min N]
        a waiting row; written only when one of its blockers holds (a user blocker: its length and no later user
        input). A name already open is refused unless its lane was handled. A name with →, -> or => is refused:
        one row is one dispatch.
  defer <name> (the same arguments)   new blockers for a waiting row of this session, judged the same way
  done <lane>      a returned lane's result was handled; it also closes a pending lane or a stale one
  done <lane> --stopped --note <why>   a running lane of this session that never returned, which a TaskStop of this
                   session's main transcript stopped after the lane's last prompt record (stop_proof: the call names
                   its agent id, or its name when no other lane of the session has it; a success by name counts only
                   when its command is the lane's description; a `No task found` answer counts for a teammate's name
                   only; with two or more main transcripts of the session in the projects folder of the one read, or
                   with that one not among them, it is refused). It is handled up to that
                   TaskStop: a prompt to the lane after it opens the lane again, a return after it is a return to
                   handle, and the next stop shows the note.
  settle <lane> [--verdict <path> [--from-file <saved return> --line2 <text>]]   one returned lane handled in one
                   command (cmd_settle): the round of its verdict as `review record <folder of the verdict> <path>`
                   writes it, then its `done` mark, then the names of the waiting rows whose lane or files blocker
                   names it (no row is changed). What `done` or `review record` refuses is refused with their reason,
                   and `done` is judged before the round is written. Run again, it writes nothing twice. At most six
                   lines: `settled:`, `<key> r<round>: H n · M n · L n`, `next:`, `waiting on it:`, one reason and one
                   line of warnings. Without --verdict it looks for the verdict file itself: for a lane of a loop
                   (`pair start`) it records every round of the loop in order and marks both lanes (settle_loop); for
                   another lane it records the file its prompt's one `Verdict file:` line names, or the next one of
                   that key, when it is there and not recorded (next_verdict); else it only marks the lane.
  pending <lane> --note <why>   a returned lane that will be woken again: running for blockers, not a return to
                   handle, until it returns again; run again on a pending lane gone stale, it renews it. A lane that
                   rests while its loop runs needs no mark: nothing is written.
  drop <name> --note <why>   the row leaves the table; the next stop shows the note
  baseline         every return so far counts as handled
  table            the remaining-work table: `| # | lane | state | blocker | evidence | verdict | started | eta |
                   done by |`, one row per open lane (by agent id) and per waiting row, then notices, `other
                   sessions: N open rows`, and the end line `<footer> · ledger <hash>` (footer `remaining N min ·
                   done by HH:MM` in local time unless the user layer sets one). A stop compares that hash with the
                   ledger, so a table is pasted from this output, not written by hand.
  check            the stop's row and return judgment without this turn's text (a return alone blocks no stop)
  watch [--timeout-min N]   wait for a background lane of this session to return (default 40 min); prints each
                   as `<label> (<agent id>)`; exit 7 when none returned in time. Run it in the background.
  table --if-changed   the table, or, when its rows match the table of an earlier report of this session, the notice
                   lines and one end line `<footer> · unchanged since HH:MM · rows N · ledger <hash>`.
  return <agent id or row name> [--lines A-B] [--page N]   the text of the lane's last round as it is, 30 lines and
                   2,500 characters a page; the last line of a cut page names the next page
Close lines (text_closes), for where the commands cannot run: a line of its own in this turn's main text that starts
with `lane-close: ` and goes on with the arguments of done, pending, add, defer or drop (the full agent id for done
and pending), outside code blocks, quotes and backticks, at most CLOSE_MAX a stop. The Stop hook runs each through
the checks the command uses (done and pending also refuse a lane woken again after this turn started, except done
--stopped when that TaskStop came after the wake) and writes the same event with `via` `stop-text`, `turn` and
`line`; a refused line blocks the stop with the reason.
Idle check (idle_problem), at the stop only: a background run (a background_tasks entry with type shell and status
running) while no lane of this session is running (running_lanes) and its ledger holds no waiting record (a waiting
row that is not invalid, a pending lane that is not stale) blocks the stop as `main idle`, judged after the close
lines are written; its ways out include a row that waits for the run (`add <name> --blocker run --evidence <run
id>`); `lane-idle` in the user layer's `## project-off` turns only this check off for a repository.
Cite notice (cite_notices), at the stop only: a rules file line the last message cites as path.md:line outside code
fences (the files and forms of the premise check, rules_layer.rule_cites and read_cite) while the message does not
hold that whole line shows the notice `lane check: cite: <path>:<line> ...`, at most three a stop, read from the
first 100 cites. A repository path is read under the git toplevel only: none outside git, none whose way passes
~/.claude (the folder by identity, links followed) or cannot be compared.
It never blocks and is never counted as a block or an unresolved name; it shows in a session with
no lane signal too, and a subagent stop, `off` in `## lane-ledger` and `lane-check` in `## project-off` turn it off.
The session is CLAUDE_CODE_SESSION_ID (a UUID). The project is the session's working folder (the newest `cwd` in
its main transcript, the folder the Stop hook judges), else the folder the command runs in. The home is HOME.
Exit: 0 done · 1 the ledger could not be written · 2 usage, or a `done` or `pending` target that lanes share as
their description · 3 no session id · 5 no such row or lane, or `done` on a
lane that has not returned, or a refused `done --stopped` · 6 no blocker holds (add, defer), or check found a row or a
return to fix, or settle could not judge whether a row waited on the lane · 7 watch timed out. A verdict that
`review record` refuses ends settle with that command's code (2, 3 or 5).
Exit 8 (return): the lane returned but its text cannot be printed whole.

Ledger: <state folder>/lanes/<project folder>-<sha1(project key)[:8]>.jsonl (state folder ~/.claude/state), one
JSON event per line, each appended with one write. The project key is devenv_state.git_project's (the main
worktree of a linked worktree, so every worktree of a repository shares one file). Every event carries the
session id; a session reads and blocks on its own events only. No setting moves the file.

Lanes come from the session folder: subagents/agent-<id>.meta.json and agent-<id>.jsonl next to the main
transcript. A meta with parentAgentId is a nested lane and is left out.
- running or returned: a meta with a `finished` key is returned when it is true; without the key the lane is
  running (a woken lane loses the key until it returns again). A teammate meta (taskKind in_process_teammate)
  has no such key: it is returned when an assistant record with stop_reason end_turn follows the last prompt
  record (a user record with string content, or with origin.kind coordinator) in the transcript tail.
- a loop (the two lanes of `pair start`): known by the `Loop text:` line of the lanes' first prompts, the newest lane
  of each part since the last `pair start` of that order (loop_mates). While one lane runs and the implementation lane gave no last return (a `return file:`
  line, loop_open), the other one's return is a rest between two rounds: it is read as pending, without a mark. Both
  returned and no last return: the loop stopped (stopped_loops), and the stop blocks once as `pair loop <order>`.
- stale: at a stop that has a `background_tasks` list, a running background lane that is not a teammate is
  running only while that list holds its id with status running. Every other running lane (and every running
  lane outside a stop) is stale once its transcript has not changed for stale-minutes.
- unjudged: a SubagentStart marker (record_start) over START_GRACE seconds old with no meta, a meta that cannot
  be read, or a meta with no agentType. A row naming such a lane by agent id is not blocked; a notice says why.
  A marker whose agent has a record right under subagents/workflows/<run>/ (a workflow's inner agent, workflow_agents)
  gives no notice for its missing meta; it is unjudged all the same.
  While a marker is inside its START_GRACE with no meta yet (a lane dispatched this turn has no name yet), a row
  naming a lane found nowhere is not blocked either; after the grace it is.
A lane is found by its agent id, then its meta name, then the agent id prefix a<name>-, then its meta description
(lane_match with MATCH_STEPS, the order `return` uses too; a running lane before others in each step). A waiting row
is bound to the newest lane found by the row's name that started at or after the row was added, by meta name, then
prefix, then agent id, then description (BIND_STEPS); from then on the row is that lane.
Two or more lanes found by their description alone (after that start time, whatever their state) are ambiguous
(lane_match): the row is bound to none of them and a block on it says so with the ways out, a lane or files blocker naming that description does
not hold (a lane blocker naming a waiting row follows that row first), `done` and `pending` refuse it (exit 2), and a message to it wakes none of them.
The session folder is looked for in `projects/` of CLAUDE_CONFIG_DIR when it names a folder, else in, or when it
holds none of the session, ~/.claude/projects (projects_folders; never both). The Stop hook reads the folder next
to its transcript_path.

Blockers (a row may carry several; it is blocked while one of them holds):
  lane      evidence: a lane or a waiting row, optional needs: a path. The lane is running and not stale, or the
            waiting row's own blockers hold (at most MAX_DEPTH steps, no cycle, not the row itself). With needs, the
            path must be in the lane's first prompt (a waiting row has none).
  files     evidence: a lane, plus the row's files. The lane is running and not stale, and the row's files meet the
            lane's files (paths in its first prompt and the file_path of its Write and Edit calls; a folder covers
            what is under it; the project toplevel and the folders above it are no path), less shared-files.
  user      evidence: the question. At least MIN_TEXT characters once normalized (whitespace folded, 「」 and ** and
            leading list numbers dropped). A user input after the row's last add or defer ends it. At a stop it also
            needs the question in this turn's main assistant text or the last message outside a table (a table line
            inside a code fence too), or in an AskUserQuestion input.
  busy      evidence: a log file that changed within busy-minutes; never a file under ~/.claude or the projects folder
            of CLAUDE_CONFIG_DIR (session records).
  capacity  no evidence needed. Holds while the running background lanes reach max-running: at a stop, the stop input's
            background_tasks entries with status running; in the commands (no stop input), the session folder's
            running main-thread lanes. A larger max-running is the stricter value.
  declared  evidence: a sentence of at least MIN_TEXT characters. It holds for declared-minutes after the row's last
            add or defer. One session gives one name a declared blocker at most 1 + declared-renewals times, a drop
            included; a declared event past that never holds (at add, check and the stop), even when another blocker
            carried it into the ledger. After that only the user kind keeps the row.
  run       evidence: the id of a background run (a background_tasks id; empty or with whitespace is invalid). Judged
            at the stop only: with a background_tasks list it holds while the list has a shell entry with that id and
            status running (no end, no renewal count; a subagent or teammate entry with the id does not count);
            without the list it is not judged, with a notice (a row whose lane blocker follows it too), for
            declared-minutes after the name's first run add of this session (a defer, or an add after a drop, does
            not start it again), then it is invalid. The commands (add, defer, table, check) do not judge it; check
            names such a row and a row following it as unjudged and leaves them out of the rows that hold.
  none      never holds.

A return not handled: a background lane (teammates included) that returned after its last `done` and after the
last `baseline` of this session (returns_open), unless its return has a record and every record of it was shown
(return_records). Foreground lanes are not counted. Such returns alone block no stop (returned_notice).
Return and shown records (ops RETURN_OP and SHOWN_OP): the return gate (hook_return.py) writes a return record for
each reply it takes (record_return: an id the engine makes, the agent id, the head, the saved path or null, the lines
masking changed and the mask-failed note). A stop that blocks shows the heads of the HEAD_RETURNS oldest records not
handled yet (return_items), each with one fixed line when lines were masked and one when masking failed, and writes a
shown record for each right before the block goes out (hook_context.py); a shown record handles its return from the next
stop on (one written after a stop's lane check started does not count in it). A return of a stopped loop whose head did
not fit in the block gets a shown record under STOP_TOLD and its id: the loop was told of, the return is still not
shown. A lane whose return now has no record
written after its last prompt is handled by a hand mark only, as before; a record whose head is missing or not a text
(shown_head) never blocks and gets one notice line, at the stop and in `check` alike, and the table leaves a lane with
only such records out; a text head is shown whatever it holds (an empty reply gives an empty quote). The records are left out of the hash, the activity signal and the rows; with the
lane check off (`off`, `## project-off` lane-check) the commands read the hand marks only.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import math
import os
import re
import secrets
import shlex
import sys
import time
import unicodedata
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
KINDS = ("lane", "files", "user", "busy", "declared", "capacity", "run", "none")
MUTATING = ("add", "defer", "done", "drop", "baseline", "pending", "settle")
COMMANDS = MUTATING + ("table", "check", "watch", "return")
WATCH_TIMEOUT_MIN, WATCH_POLL_SECONDS = 40, 15
SESSION_ID = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")
START_GRACE = 120          # seconds a SubagentStart marker may wait for its meta (meta comes before the first tool call)
TAIL_BYTES = 256 * 1024    # a lane transcript is read as its first record and this tail
MAIN_TAIL_BYTES = 4 * 1024 * 1024  # the main transcript tail read for this turn's text and the user inputs
MAX_DEPTH = 10
MIN_TEXT = 15
WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
RUNNING, STALE, RETURNED, UNJUDGED, PENDING = "running", "stale", "returned", "unjudged", "pending"
RETURN_OP, SHOWN_OP = "returned", "shown"  # the return gate's return records and the stop's shown records
UNHASHED = (RETURN_OP, SHOWN_OP)  # left out of the hash and the activity signal; fold never reads them
HEAD_LINES, HEAD_CHARS, HEAD_RETURNS = 10, 800, 3  # a return record's head, and the heads one block shows
NOTICE_LANES = 10  # the lanes returned_notice names with their command
RECORD_ID = re.compile(r"[A-Za-z0-9_.-]{1,300}")  # a record id the ledger reads (record_return makes such ids)
SHOWN_SENTENCE = "a return shown here does not block the next stop"
# A return record's save_note when the gate's masking failed (nothing saved), the fixed head it then carries, and the
# fixed lines a block shows under a record's head for its two masking fields
MASK_FAILED, MASK_FAILED_HEAD = "mask failed", "| (head not recorded: masking failed)"
MASKED_LINE = ("{n} line(s) of the whole return masked as secret-like (this head and the full text, when one was saved, "
               "hold them masked)")
MASK_FAILED_LINE = "not saved: masking failed (so `--from-file` cannot use this return)"
RECORD_WAY = "A return with a record needs no mark: a return a block has shown does not block the next stop."


def lanes_command(home) -> str:
    """The command a block message names, ready to run: this script with the interpreter that runs it
    (`<python> <engine>/scripts/lane_ledger.py`). Not the fixed entry script: it runs the engine the install record
    names, which may be missing (exit 4) or another version than the one judging this stop."""
    return f"{shlex.quote(sys.executable)} {shlex.quote(str(Path(__file__).resolve()))}"


def ways_out(cmd: str) -> str:
    return (f"Ways out: dispatch the row now; `{cmd} defer <name> --blocker <kind> --evidence <...>` with evidence "
            f"that holds; or `{cmd} drop <name> --note <why>`. A returned lane: handle its result, then "
            f"`{cmd} done <agent id>`, or `{cmd} baseline` to mark every return so far handled. A table: paste the "
            f"`{cmd} table` output. Where the ledger command cannot run, write `lane-close: ` "
            "and the same arguments (done, pending, add, defer, drop; a full agent id) on a line of its own in the "
            "report, outside code blocks, quotes and backticks; the stop records it.")


def sibling(name):
    spec = importlib.util.spec_from_file_location(f"lane_ledger_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def default_settings() -> dict:
    return sibling("rules_layer").lane_ledger(None, None)[0]


def load_settings(cwd, home) -> tuple[dict, list[str]]:
    """`## lane-ledger` values for the project holding `cwd` and the user layer under `home`."""
    rl = sibling("rules_layer")
    user, uw = rl.user_file(home)
    top, main_tree = rl.git_layers(Path(cwd))
    project, pw = rl.project_file(top, main_tree) if top else (None, [])
    values, warns = rl.lane_ledger(user, project)
    return values, uw + pw + warns


# --- time ------------------------------------------------------------------------------------------------
def parse_ts(value) -> float | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        return datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text).timestamp()
    except ValueError:
        return None


def clock(ts: float) -> str:
    """Local wall-clock HH:MM (the system time zone; none is fixed here)."""
    return time.strftime("%H:%M", time.localtime(ts))


# --- ledger file -----------------------------------------------------------------------------------------
def project_key(cwd) -> str:
    return sibling("devenv_state").git_project(cwd)["project"]


def ledger_root(home=None) -> Path:
    """The folder that holds every ledger and marker (the evidence guard protects it)."""
    return (Path(home) if home is not None else Path.home()) / ".claude" / "state" / "lanes"


def ledger_file(root, key: str) -> Path:
    name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(key).name) or "root"
    return Path(root) / "lanes" / f"{name}-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:8]}.jsonl"


def append_line(path: Path, obj: dict) -> None:
    """One JSON line with one O_APPEND write. Raises OSError."""
    data = (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    ds = sibling("devenv_state")  # a FIFO or another file that is not a regular file raises OSError, never blocks
    try:  # a cut last line (a full disk, a short write) would swallow this event: end it first
        with ds.regular_open(path) as fh:
            size = fh.seek(0, 2)
            if size:
                fh.seek(size - 1)
                if fh.read(1) != b"\n":
                    data = b"\n" + data
    except FileNotFoundError:
        pass
    if ds.regular_write(path, data, append=True, mode=0o600) != len(data):
        raise OSError(f"short write to {path}")


def append_event(path: Path, event: dict) -> None:
    append_line(Path(path), event)


def read_events(path, damaged=None) -> list[tuple[dict, bytes]]:
    """[(event, raw line)] in file order; lines that are not an event object with a session and an op are skipped,
    and their line numbers go to `damaged` (a list) so the caller can say so. A missing file is an empty ledger.
    Other OSErrors propagate."""
    try:
        raw = sibling("devenv_state").regular_bytes(path)  # a FIFO raises OSError instead of blocking
    except FileNotFoundError:
        return []
    out = []
    for number, line in enumerate(raw.split(b"\n"), 1):
        if not line.strip():
            continue
        try:
            ev = json.loads(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            ev = None
        if isinstance(ev, dict) and isinstance(ev.get("session"), str) and isinstance(ev.get("op"), str) \
                and isinstance(ev.get("ts"), (int, float)):
            out.append((ev, line))
        elif damaged is not None:
            damaged.append(number)
    return out


def ledger_hash(events, sid: str) -> str:
    """12 hex characters over the session id, the number of this session's events and their lines: other sessions,
    returning lanes and the return and shown records (UNHASHED) never move it, and an empty ledger gives each session
    its own value, never one fixed string."""
    mine = [raw for ev, raw in events if ev["session"] == sid and ev["op"] not in UNHASHED]
    h = hashlib.sha256(f"{sid}\n{len(mine)}\n".encode("utf-8"))
    for raw in mine:
        h.update(raw + b"\n")
    return h.hexdigest()[:12]


def fold(events, sid: str) -> dict:
    """This session's ledger: open rows by name, done times by agent id, the last baseline, declared counts by name,
    and the drop events. done --stopped closes by agent id with their TaskStop times, and those events."""
    rows, done, declared, drops, baselines, baseline, pending = {}, {}, {}, [], [], 0.0, {}
    stopped, stops, run_since = {}, [], {}
    for ev, _ in events:
        if ev["session"] != sid:
            continue
        op, name, ts = ev["op"], ev.get("name"), float(ev["ts"])
        if op in ("add", "defer") and isinstance(name, str):
            blockers = [b for b in ev.get("blockers") or [] if isinstance(b, dict)]
            row = rows.get(name)
            if row is None or op == "add":  # an add always starts a new row: it binds only to lanes started after it
                row = rows[name] = {"name": name, "created": ts, "files": [], "eta": None}
            row.update(last=ts, blockers=blockers)
            if "files" in ev:
                row["files"] = [f for f in ev.get("files") or [] if isinstance(f, str)]
            if "eta_min" in ev:
                row["eta"] = ev["eta_min"] if isinstance(ev["eta_min"], int) else None
            if any(b.get("kind") == "declared" for b in blockers):
                declared[name] = declared.get(name, 0) + 1
                row["declared_n"] = declared[name]  # the order of this declared among the name's declared events
            if any(b.get("kind") == "run" for b in blockers):
                run_since.setdefault(name, ts)  # the name's first run event: a defer or a drop and add keep it
            if name in run_since:
                row["run_since"] = run_since[name]
        elif op == "drop" and isinstance(name, str):
            rows.pop(name, None)
            drops.append(ev)
        elif op in ("done", "pending") and isinstance(ev.get("agent_id"), str):
            # the return it handled, at least: a return read after the command started is still that return
            at = max(ts, float(ev["returned_at"]) if isinstance(ev.get("returned_at"), (int, float)) else 0.0)
            if op == "done" and ev.get("stopped") is True and isinstance(ev.get("stopped_at"), (int, float)):
                at = float(ev["stopped_at"])  # done --stopped: handled up to that TaskStop, so a later return is new
                stopped[ev["agent_id"]] = at
                stops.append(ev)
            target = done if op == "done" else pending
            target[ev["agent_id"]] = max(target.get(ev["agent_id"], 0.0), at)
            if op == "done":
                pending.pop(ev["agent_id"], None)
        elif op == "baseline":
            baseline = max(baseline, ts)
            baselines.append(ev)
    return {"rows": rows, "done": done, "baseline": baseline, "declared": declared, "drops": drops,
            "baselines": baselines, "pending": pending, "stopped": stopped, "stops": stops, "run_since": run_since}


def other_open_rows(events, sid: str) -> int:
    return sum(len(fold(events, s)["rows"]) for s in {ev["session"] for ev, _ in events} - {sid})


# --- return and shown records (the return gate writes one per reply it takes; the stop one per head it showed) ------
def return_head(text) -> str:
    """The head a return record carries: every line boundary (str.splitlines) becomes one LF, every control, format
    and surrogate character but the tab is dropped, then the first HEAD_LINES lines of the first HEAD_CHARS
    characters, a `…` line when that cut anything, each line behind `| `. So no line of a return stands unquoted in a
    block, and the head can be written as UTF-8."""
    lines = ["".join(c for c in line if c == "\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs"))
             for line in str(text).splitlines()]
    whole = "\n".join(lines)
    cut = whole[:HEAD_CHARS].split("\n")
    kept = cut[:HEAD_LINES] + (["…"] if len(whole) > HEAD_CHARS or len(cut) > HEAD_LINES else [])
    return "\n".join(f"| {line}" for line in kept)


def one_line(text) -> str:
    """`text` for one line of a block: control and format characters and line and paragraph separators written as
    escapes, so a lane name never starts another line or hides itself."""
    return "".join(c.encode("unicode_escape").decode("ascii") if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp")
                   else c for c in str(text))


def record_return(root, payload, text, saved, masked=0, save_note=None, mask=None) -> dict | None:
    """Appends one return record to the ledger of the input `cwd`'s project (the hook input of a reply the return
    gate took) and returns it: {"op": RETURN_OP, "session", "ts", "id" (the agent id, the time in nanoseconds and
    8 random hex characters, never taken from a file), "agent_id", "head" (return_head of `text`, the gate's masked
    text), "saved" (the saved reply's path or None), "masked" (the lines masking changed), "save_note" (MASK_FAILED
    when masking failed, else None)}. With MASK_FAILED the head is MASK_FAILED_HEAD and `text` is not read. `mask`
    (the gate's masking) runs once more on the head after return_head drops its invisible characters, so a token
    form they split never shows in it; a head with nothing to mask stays as it is. A record
    without the last two fields (written before them) reads as one with 0 and None. None, writing nothing, without a
    session id this ledger reads (a UUID), a usable agent id or a `cwd` folder. Raises OSError when the ledger cannot
    be written."""
    sid, aid, cwd = payload.get("session_id"), payload.get("agent_id"), payload.get("cwd")
    if not (isinstance(sid, str) and SESSION_ID.fullmatch(sid) and isinstance(aid, str)
            and re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", aid) and isinstance(cwd, str) and cwd and Path(cwd).is_dir()):
        return None
    head = MASK_FAILED_HEAD if save_note == MASK_FAILED else return_head(text)
    if mask is not None and save_note != MASK_FAILED:
        head = mask(head)
    event = {"op": RETURN_OP, "session": sid, "ts": time.time(), "id": f"{aid}-{time.time_ns()}-{secrets.token_hex(4)}",
             "agent_id": aid, "head": head, "saved": str(saved) if saved is not None else None, "masked": masked,
             "save_note": save_note}
    append_event(ledger_file(root, project_key(cwd)), event)
    return event


def record_shown(ledger, sid: str, ids, started: float) -> None:
    """Appends one shown record {"op": SHOWN_OP, "session", "ts" (now), "id", "stop" (`started`, the stop's start)}
    per return record id. Raises OSError at the first that cannot be written."""
    for rid in ids:
        append_event(Path(ledger), {"op": SHOWN_OP, "session": sid, "ts": time.time(), "id": rid, "stop": started})


# --- markers ---------------------------------------------------------------------------------------------
def marker_file(root, sid: str) -> Path:
    return Path(root) / "lanes" / "started" / sid


def record_start(root, session_id: str, agent_id: str, now: float | None = None) -> None:
    """Append one SubagentStart marker line (the SubagentStart hook calls this). Raises OSError and ValueError."""
    if not isinstance(session_id, str) or not isinstance(agent_id, str) or not SESSION_ID.fullmatch(session_id) \
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", agent_id):
        raise ValueError("session id or agent id not usable")
    append_line(marker_file(root, session_id), {"agent_id": agent_id, "ts": time.time() if now is None else now})


def read_markers(root, sid: str, errors=None) -> dict:
    """{agent id: first start time} from this session's marker file. A missing file is no marker; another read error,
    and a line that does not parse as {"agent_id": text, "ts": number}, go to `errors` (a list) so the caller can say
    so instead of treating it as no marker."""
    out = {}
    try:
        lines = sibling("devenv_state").regular_text(marker_file(root, sid), errors="replace").splitlines()
    except FileNotFoundError:
        return out
    except OSError as exc:
        if errors is not None:
            errors.append(f"{type(exc).__name__}: {exc}")
        return out
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            rec = None
        ts = rec.get("ts") if isinstance(rec, dict) else None
        if isinstance(rec, dict) and isinstance(rec.get("agent_id"), str) and isinstance(ts, (int, float)) \
                and not isinstance(ts, bool):
            out.setdefault(rec["agent_id"], float(ts))
        elif errors is not None:
            errors.append(f"line {n} does not parse")
    return out


# --- transcripts -----------------------------------------------------------------------------------------
def first_record(path) -> dict | None:
    try:
        with sibling("devenv_state").regular_open(path) as fh:  # a FIFO raises OSError instead of blocking
            line = fh.readline(4 * 1024 * 1024)
        rec = json.loads(line.decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def tail_records(path, size: int = TAIL_BYTES) -> list[dict]:
    return tail_window(path, size)[0]


def tail_window(path, size: int) -> tuple[list[dict], bool]:
    """(the records in the last `size` bytes, whether that was the whole file)."""
    try:
        with sibling("devenv_state").regular_open(path) as fh:  # a FIFO raises OSError instead of blocking
            start = max(0, fh.seek(0, 2) - size)
            fh.seek(start)
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return [], True
    return parse_lines(lines, start), start == 0


def parse_lines(lines, start) -> list[dict]:
    out = []
    for line in lines[1:] if start else lines:  # a cut first line is not a record
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def content_of(rec: dict):
    msg = rec.get("message")
    return msg.get("content") if isinstance(msg, dict) else None


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and isinstance(b.get("text"), str))
    return ""


def origin_kind(rec: dict):
    origin = rec.get("origin")
    return origin.get("kind") if isinstance(origin, dict) else None


def is_prompt(rec: dict) -> bool:
    """A lane prompt record: the first prompt, a wake-up, a teammate message (not a tool result)."""
    return rec.get("type") == "user" and (isinstance(content_of(rec), str) or origin_kind(rec) == "coordinator")


def is_end_turn(rec: dict) -> bool:
    msg = rec.get("message")
    return rec.get("type") == "assistant" and isinstance(msg, dict) and msg.get("stop_reason") == "end_turn"


# Records of type user that nobody typed: a stop hook's feedback, a teammate's or another session's message.
NOT_TYPED = ("<task-notification>", "Stop hook feedback:", "<teammate-message", "Another Claude session sent a message")


def is_user_input(rec: dict) -> bool:
    """A record of the user typing: not meta, not a sidechain, not a tool result, not a notification, not a stop
    hook's feedback, not a message from another agent or session."""
    if rec.get("type") != "user" or rec.get("isMeta") is True or rec.get("isSidechain") is True:
        return False
    turn = rec.get("turnOrigin")
    if origin_kind(rec) not in (None, "human") or (isinstance(turn, str) and turn not in ("", "human")):
        return False
    content = content_of(rec)
    if isinstance(content, list) and not any(isinstance(b, dict) and b.get("type") == "text" for b in content):
        return False
    text = text_of(content).lstrip()
    return bool(text) and not text.startswith(NOT_TYPED)


def queued_command(rec: dict) -> dict | None:
    """The attachment of a queued message record (a message delivered to the main thread while it works), else None."""
    att = rec.get("attachment")
    if rec.get("type") != "attachment" or rec.get("isSidechain") is True or not isinstance(att, dict) \
            or att.get("type") != "queued_command":
        return None
    return att


def is_user_answer(rec: dict) -> bool:
    """The user answered: a typed input (is_user_input), an answer in a question dialog (a tool result whose
    toolUseResult carries `answers`), or a queued message the user typed (origin `human`)."""
    if is_user_input(rec):
        return True
    att = queued_command(rec)
    if att is not None:
        origin = att.get("origin")
        text = text_of(att.get("prompt")).lstrip()
        return isinstance(origin, dict) and origin.get("kind") == "human" and bool(text) and \
            not text.startswith(NOT_TYPED)
    if rec.get("type") != "user" or rec.get("isSidechain") is True or rec.get("isMeta") is True:
        return False
    result = rec.get("toolUseResult")
    answers = result.get("answers") if isinstance(result, dict) else None
    return isinstance(answers, dict) and any(
        (isinstance(v, str) and v.strip()) or (isinstance(v, list) and any(isinstance(x, str) for x in v))
        for v in answers.values())


def is_lane_feedback(rec: dict) -> bool:
    """A stop hook's feedback record that carries a lane check block (it continues the turn it blocked)."""
    if rec.get("type") != "user" or rec.get("isSidechain") is True:
        return False
    text = text_of(content_of(rec)).lstrip()
    return text.startswith("Stop hook feedback:") and "[devenv] lane check:" in text


def is_turn_start(rec: dict) -> bool:
    """A record that opens a main-thread turn: a user input, a task notification (a user record, or a queued message
    attachment), a scheduled or peer prompt, a teammate message (a `turnOrigin` field marks them on current
    versions). A stop hook's feedback continues the turn it blocked; a question dialog's answer is part of its turn."""
    att = queued_command(rec)
    if att is not None:
        origin = att.get("origin")
        return isinstance(origin, dict) and origin.get("kind") in ("task-notification", "peer")
    if rec.get("type") != "user" or rec.get("isSidechain") is True:
        return False
    text = text_of(content_of(rec)).lstrip()
    if text.startswith("Stop hook feedback:"):
        return False
    if isinstance(rec.get("turnOrigin"), str) and rec["turnOrigin"]:
        return True
    return is_user_input(rec) or origin_kind(rec) in ("task-notification", "peer") or \
        text.startswith(NOT_TYPED[:1] + NOT_TYPED[2:])


def strings_in(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings_in(v)]
    if isinstance(value, list):
        return [s for v in value for s in strings_in(v)]
    return []


LIST_LEAD = re.compile(r"^\s*(?:[-*]\s+|\d+[.)]\s*|[①-⑳]\s*)+")


def normalize(text: str) -> str:
    """Whitespace folded, 「」 and ** dropped, leading list numbers or bullets dropped from every line."""
    lines = [LIST_LEAD.sub("", ln.replace("「", "").replace("」", "").replace("**", "")) for ln in text.splitlines()]
    return " ".join(" ".join(lines).split())


def turn_facts(transcript, last_message, since=None) -> dict:
    """{"inputs": [the times the user answered (is_user_answer)], "key": the turn start record's id or None, "texts": [raw main assistant texts
    of this turn, the last message last], "text": those texts normalized with the AskUserQuestion inputs, "prose": the
    same less every table line, inside code fences or not (table_flags with fences=False), "recent": the texts after
    the turn's last lane block (is_lane_feedback), all of them when it had none}. This
    turn is everything after the last turn start record (is_turn_start). The transcript is read from its end, a
    larger window each time, until the window holds a turn start and reaches back to `since` (the oldest time the
    caller needs user inputs from), or the whole file is read."""
    recs, size = [], MAIN_TAIL_BYTES
    while transcript:
        recs, whole = tail_window(transcript, size)
        times = [parse_ts(r.get("timestamp")) for r in recs]
        oldest = min((x for x in times if x is not None), default=None)
        if whole or (any(is_turn_start(r) for r in recs) and (since is None or (oldest is not None and oldest <= since))):
            break
        size *= 4
    inputs, last = [], -1
    for i, rec in enumerate(recs):
        if is_user_answer(rec):
            ts = parse_ts(rec.get("timestamp"))
            if ts is not None:
                inputs.append(ts)
        if is_turn_start(rec):
            last = i
    key = None
    if last >= 0:
        start = recs[last]
        key = start.get("uuid") if isinstance(start.get("uuid"), str) and start["uuid"] else \
            f"{start.get('timestamp')}:{hashlib.sha1(text_of(content_of(start)).encode('utf-8')).hexdigest()[:12]}"
    texts, asked, recent = [], [], []
    for rec in recs[last + 1:]:
        if is_lane_feedback(rec):  # the turn goes on after a lane block; the tables after it are judged
            recent = []
            continue
        if rec.get("type") != "assistant" or rec.get("isSidechain") is True:
            continue
        content = content_of(rec)
        texts.append(text_of(content))
        recent.append(texts[-1])
        for block in content if isinstance(content, list) else ():
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "AskUserQuestion":
                asked += strings_in(block.get("input"))
    if isinstance(last_message, str):
        texts.append(last_message)
        recent.append(last_message)
    prose = ["\n".join(ln for ln, table in zip(t.splitlines(), table_flags(t.splitlines(), fences=False)) if not table)
             for t in texts]
    return {"inputs": inputs, "key": key, "texts": texts, "text": normalize("\n".join(texts + asked)),
            "prose": normalize("\n".join(prose + asked)), "recent": recent}


# --- lanes -----------------------------------------------------------------------------------------------
def mtime(path) -> float | None:
    try:
        return Path(path).stat().st_mtime
    except OSError:
        return None


AGENT_ID = re.compile(r"a(?:[A-Za-z0-9_.]+(?:-[A-Za-z0-9_.]+)*-)?[0-9a-f]{16}")


def transcript_state(transcript) -> tuple[str, float | None]:
    """(running or returned, the return time) from a lane transcript's tail: returned when an assistant record with
    stop_reason end_turn follows the last prompt record (a wake-up reopens the lane)."""
    state, returned_at = RUNNING, None
    for rec in tail_records(transcript):
        if is_prompt(rec):
            state, returned_at = RUNNING, None
        elif is_end_turn(rec):
            state, returned_at = RETURNED, parse_ts(rec.get("timestamp"))
    return state, returned_at


WORKFLOW_RECORD = re.compile(r"agent-(.+)\.(?:meta\.json|jsonl)")


def workflow_agents(folder) -> set:
    """The agent ids with a record (meta or transcript) right under a run folder of `subagents/workflows/`, where the
    harness keeps a workflow's inner agents. Only a regular file counts, at that depth only, and no link is followed;
    a folder that cannot be read holds no record and an entry whose type cannot be read is none, so the notice stays."""
    def of_kind(entry, kind):
        try:
            return getattr(entry, kind)(follow_symlinks=False)
        except OSError:
            return False

    def entries(path, kind):
        try:
            with os.scandir(path) as found:
                return [e for e in found if of_kind(e, kind)]
        except (OSError, ValueError):
            return []

    if folder is None or os.path.islink(folder / "workflows"):
        return set()
    names = (WORKFLOW_RECORD.fullmatch(e.name) for run in entries(folder / "workflows", "is_dir")
             for e in entries(run.path, "is_file"))
    return {m.group(1) for m in names if m}


def read_lanes(session_dir, *, now: float, stale_minutes: int, markers=None, at_stop=False,
               background_tasks=None, adopted=()) -> tuple[list[dict], list[str]]:
    """(lanes of this session's main thread, notices). Each lane: agent_id, name, description, teammate, shape,
    state (running, stale, returned, unjudged), reason, started, returned_at, transcript, other_session.
    `adopted` agent ids (named by this session's ledger) not in this session's folder are looked up in the other
    session folders of the same project, so a lane that outlived a session change is still judged."""
    lanes, notices, metas, others = [], [], {}, set()
    folder = Path(session_dir) if session_dir else None
    if folder is not None and folder.is_dir():
        for meta_path in sorted(folder.glob("agent-*.meta.json")):
            metas[meta_path.name[len("agent-"):-len(".meta.json")]] = meta_path
    if folder is not None:
        for aid in sorted(set(adopted) - set(metas)):
            if not AGENT_ID.fullmatch(aid):
                continue
            found = sorted(folder.parent.parent.glob(f"*/subagents/agent-{aid}.meta.json"))
            if found:
                metas[aid] = found[0]
                others.add(aid)
    running_ids = None
    if at_stop:
        if isinstance(background_tasks, list):
            running_ids = {t.get("id") for t in background_tasks if isinstance(t, dict) and t.get("status") == "running"
                           and isinstance(t.get("id"), str)}  # an id that is no text (a list, a dict) names no lane
        else:
            notices.append("lane check could not judge: the stop input has no background_tasks list; running "
                           "background lanes are judged by their transcripts")
    for aid, meta_path in metas.items():
        transcript = meta_path.with_name(f"agent-{aid}.jsonl")
        lane = {"agent_id": aid, "name": None, "description": None, "teammate": False, "shape": None,
                "state": UNJUDGED, "reason": "", "started": None, "returned_at": None, "transcript": transcript,
                "other_session": aid in others, "loop": None}
        try:
            meta = json.loads(sibling("devenv_state").regular_text(meta_path))  # a FIFO raises OSError
        except (OSError, ValueError, UnicodeDecodeError):
            meta = None
        if isinstance(meta, dict) and meta.get("parentAgentId"):
            continue
        if isinstance(meta, dict):
            lane["name"] = meta.get("name") if isinstance(meta.get("name"), str) else None
            lane["description"] = meta.get("description") if isinstance(meta.get("description"), str) else None
        if not isinstance(meta, dict) or not isinstance(meta.get("agentType"), str):
            lane["reason"] = "meta unreadable" if not isinstance(meta, dict) else "meta without agentType"
            notices.append(f"lane check could not judge: {aid}: {lane['reason']}")
            lanes.append(lane)
            continue
        lane["teammate"] = meta.get("taskKind") == "in_process_teammate"
        lane["shape"] = meta.get("requestShape")
        first = first_record(transcript)
        lane["started"] = parse_ts(first.get("timestamp")) if first else None
        loops = LOOP_LINE.findall(text_of(content_of(first))) if first else []
        lane["loop"] = loops[0] if len(loops) == 1 else None
        if lane["teammate"] or "finished" not in meta:  # no `finished` key: the transcript decides
            lane["state"], lane["returned_at"] = transcript_state(transcript)
        elif meta.get("finished") is True:
            lane["state"], lane["returned_at"] = RETURNED, mtime(meta_path)
        else:
            lane["state"] = RUNNING
        if lane["state"] == RUNNING:
            if running_ids is not None and not lane["teammate"] and lane["shape"] == "background":
                if aid not in running_ids:
                    lane["state"], lane["reason"] = STALE, "not in the stop's background_tasks"
            else:
                changed = mtime(transcript) or mtime(meta_path) or now
                if now - changed > stale_minutes * 60:
                    lane["state"], lane["reason"] = STALE, f"transcript still for {int((now - changed) // 60)} min"
        lanes.append(lane)
    inner = None  # read once, and only when a marker is past its grace
    for aid, ts in (markers or {}).items():
        if aid in metas:
            continue
        lane = {"agent_id": aid, "name": None, "description": None, "teammate": False, "shape": None,
                "state": UNJUDGED, "reason": "starting", "started": ts, "returned_at": None, "transcript": None}
        if now - ts > START_GRACE:
            lane["reason"] = f"no meta {int((now - ts) // 60)} min after SubagentStart"
            inner = workflow_agents(folder) if inner is None else inner
            if aid not in inner:  # a workflow's inner agent gives no notice, only a lane
                notices.append(f"lane check could not judge: {aid}: {lane['reason']}")
        lanes.append(lane)
    return lanes, notices


FIND_STEPS = ("name", "prefix", "description", "agent id")  # find_lane's order (hook_context reads it so)
MATCH_STEPS = ("agent id", "name", "prefix", "description")  # lane_match for a lane named on purpose, as `return`
BIND_STEPS = ("name", "prefix", "agent id", "description")  # lane_match for a waiting row: its name, as it was added


def lane_hits(lanes, target: str, after: float | None = None, steps=FIND_STEPS) -> tuple[str | None, list]:
    """(the step that found lanes, those lanes) for `target`: of `steps` (meta name, agent id prefix a<name>-,
    description, agent id), the first with a hit; (None, []) for none. With `after`, only lanes that started then or
    later."""
    if not target:
        return None, []
    pool = [l for l in lanes if after is None or (l["started"] is not None and l["started"] >= after)]
    tests = {"name": lambda l: l["name"] == target,
             "prefix": lambda l: l["agent_id"].startswith(f"a{target}-"),
             "description": lambda l: l["description"] == target,
             "agent id": lambda l: l["agent_id"] == target}
    for step in steps:
        hits = [l for l in pool if tests[step](l)]
        if hits:
            return step, hits
    return None, []


def find_lane(lanes, target: str, after: float | None = None):
    """The lane `target` names: meta name, agent id prefix a<name>-, description, agent id; a running lane first,
    then the newest start. With `after`, only lanes that started then or later. Lanes that share a description give
    one lane here too (hook_context reads it so); the ledger's own lookups use lane_match."""
    return pick_lane(lane_hits(lanes, target, after)[1])


def pick_lane(hits):
    return max(hits, key=lambda l: (l["state"] == RUNNING, l["started"] or 0.0)) if hits else None


def lane_match(lanes, target: str, after: float | None = None, steps=MATCH_STEPS) -> tuple:
    """(the lane `target` names, []): the first of `steps` with a hit, a running lane first, then the newest start;
    or (None, the lanes, oldest start first) when they were found by their description alone and are two or more
    after `after`, whatever their state: such a target is ambiguous. MATCH_STEPS (a lane named on purpose: done,
    pending, a blocker, a message) takes an exact agent id before a name, a prefix or a description equal to it, as
    return_lane does; BIND_STEPS (a waiting row's own name) takes the name and the prefix before an agent id."""
    step, hits = lane_hits(lanes, target, after, steps)
    if step == "description" and len(hits) > 1:
        return None, sorted(hits, key=lambda l: l["started"] or 0.0)
    return pick_lane(hits), []


def ambiguous_text(target: str, hits) -> str:
    """`'<target>' is ambiguous: N lanes share that description; name the agent id (<id> <state>, ...)`, on one line
    (one_line)."""
    return (f"'{one_line(target)}' is ambiguous: {len(hits)} lanes share that description; name the agent id ("
            + ", ".join(f"{one_line(l['agent_id'])} {l['state']}" for l in hits) + ")")


def lane_label(lane: dict) -> str:
    return lane["name"] or lane["description"] or lane["agent_id"]


# --- wake-ups (the stop hook's report turn and `return` read them here, one home) ---------------------------
STOP_DONE = "Successfully stopped task: "
STOP_GONE = re.compile(r"No task found with ID: ([A-Za-z0-9_-]+)")


def last_prompt(lane) -> float | None:
    """The time of the lane's last prompt record (its first prompt or the latest wake, is_prompt), read from the end
    of its transcript in windows four times larger each time until one holds a prompt record or is the whole file.
    None when there is no transcript, no prompt record, or a prompt record of that window has no readable time."""
    path, size = lane.get("transcript"), TAIL_BYTES
    while path is not None:
        recs, whole = tail_window(path, size)
        times = [parse_ts(rec.get("timestamp")) for rec in recs if is_prompt(rec)]
        if times or whole:
            return None if not times or None in times else max(times)
        size *= 4
    return None


def stop_proof(ctx, lane) -> tuple:
    """(the time of the last TaskStop of this session's main transcript that stopped `lane` after its last prompt
    (last_prompt), or None, why not). A TaskStop counts when its tool_use is in a main-thread assistant record whose
    time is at or after the last prompt and names the lane by its agent id, or by its meta name when no other lane of
    this session has that name, and its tool_result is in a main-thread user record whose time is at or after the last
    prompt: a result whose JSON message starts with STOP_DONE (for the name, only when its JSON command is the lane's
    meta description, so a lane without one is never closed by name), or, for the name only, the error
    `No task found with ID: <that name>` (STOP_GONE) when the lane is a teammate. It is refused unless the main
    transcript read (the Stop hook's transcript_path, or the one find_session found) is the one main transcript of
    this session in its projects folder (main_transcripts: regular files `*/<session id>.jsonl`), so with two or more
    there it is refused.
    The main transcript is read from its end in windows four times larger each time until one holds a record older
    than the last prompt or is the whole file, so every record since that prompt is read."""
    wake = last_prompt(lane)
    if wake is None:
        return None, "the lane's transcript has no prompt record with a time"
    if ctx.transcript is None:
        return None, "this session's main transcript is not found"
    copies = main_transcripts(Path(ctx.transcript).parent.parent, ctx.sid)  # beside the transcript read, not elsewhere
    if len(copies) > 1:
        return None, f"this session has {len(copies)} main transcripts, so none of them is trusted"
    if copies != [Path(ctx.transcript)]:
        return None, (f"the main transcript read ({one_line(ctx.transcript)}) is not this session's one main "
                      f"transcript in its projects folder")
    name = lane["name"] if lane["name"] and [l["name"] for l in ctx.lanes].count(lane["name"]) == 1 else None
    size = MAIN_TAIL_BYTES
    while True:
        recs, whole = tail_window(ctx.transcript, size)
        if whole or any(t is not None and t < wake for t in (parse_ts(rec.get("timestamp")) for rec in recs)):
            break
        size *= 4
    calls, found = {}, None
    for rec in recs:
        content = content_of(rec)
        if rec.get("isSidechain") is True or not isinstance(content, list):
            continue
        for b in content:
            if not isinstance(b, dict):
                continue
            if rec.get("type") == "assistant" and b.get("type") == "tool_use" and b.get("name") == "TaskStop" \
                    and isinstance(b.get("id"), str) and isinstance(b.get("input"), dict):
                target = b["input"].get("task_id")
                used = parse_ts(rec.get("timestamp"))
                if isinstance(target, str) and target in (lane["agent_id"], name) and used is not None and used >= wake:
                    calls[b["id"]] = target
            elif rec.get("type") == "user" and b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                target, at, text = calls[b["tool_use_id"]], parse_ts(rec.get("timestamp")), text_of(b.get("content"))
                if at is None or at < wake:
                    continue
                try:
                    said = json.loads(text) if b.get("is_error") is not True else None
                except ValueError:
                    said = None
                said = said if isinstance(said, dict) else {}
                m = STOP_GONE.search(text)
                ok = isinstance(said.get("message"), str) and said["message"].startswith(STOP_DONE)
                ok = ok and (target != name or (bool(lane["description"]) and said.get("command") == lane["description"]))
                gone = b.get("is_error") is True and target == name and lane["teammate"] and m is not None and m.group(1) == target
                if ok or gone:
                    found = at if found is None else max(found, at)
    return (found, "") if found is not None else (None, "no such TaskStop after its last prompt")


def lane_activity(lane):
    """The latest of the lane's `started` and the prompt records' times in its transcript tail, or None."""
    times = [lane.get("started")]
    if lane.get("transcript") is not None:
        times += [parse_ts(rec.get("timestamp")) for rec in tail_records(lane["transcript"]) if is_prompt(rec)]
    known = [t for t in times if not isinstance(t, bool) and isinstance(t, (int, float)) and math.isfinite(t)]
    return max(known) if known else None


def sent_to(rec):
    """The `to` of each SendMessage tool use in a main-thread assistant record."""
    message = rec.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if rec.get("type") != "assistant" or rec.get("isSidechain") is True or not isinstance(content, list):
        return []
    return [b["input"]["to"] for b in content if isinstance(b, dict) and b.get("type") == "tool_use"
            and b.get("name") == "SendMessage" and isinstance(b.get("input"), dict)
            and isinstance(b["input"].get("to"), str)]


# --- pair loops (the two lanes `pair start` prints) ---------------------------------------------------------
# The line pair_loop.py puts in each lane's call: (the loop's text place, the lane's part). A drive path is read too.
LOOP_LINE = re.compile(r"^Loop text: ((?:/|[A-Za-z]:[\\/]).*[\\/]state[\\/]pair[\\/][^\\/\n]+)-(impl|review)\.md$", re.M)
LAST_RETURN = re.compile(r"^[ \t>*`-]*return file[*`]*\s*:", re.M | re.I)  # a loop's last return (pair_loop.impl_text, 5)
LOOP_RUNS = "its loop runs, so it needs no mark"
STOP_TOLD = "loop-stop."  # before a return record's id in a shown record: the stop told of its loop, not of its head


def loop_name(lane) -> str:
    """The order name of the loop `lane` was started for."""
    return re.split(r"[\\/]", lane["loop"][0])[-1]


def loop_mates(lanes) -> dict:
    """{agent id: the other lane of its loop}, both ways: the newest implementation lane and the newest review lane
    whose first prompts name one loop's texts, of those that started after the last `pair start` wrote these texts (the
    time of the implementation text, which every run writes): an earlier lane belongs to an earlier loop and is no
    pair with a new one. A lane without the other one, or whose text is not there, is in no loop."""
    newest, launched = {}, {}
    for lane in sorted((l for l in lanes if l.get("loop")), key=lambda l: l["started"] or 0.0):
        place, part = lane["loop"]
        if place not in launched:
            launched[place] = mtime(f"{place}-impl.md")
        if launched[place] is None or (lane["started"] or 0.0) < launched[place]:
            continue
        newest.setdefault(place, {})[part] = lane
    return {pair[one]["agent_id"]: pair[other] for pair in newest.values() if len(pair) == 2
            for one, other in (("impl", "review"), ("review", "impl"))}


def loop_open(ctx, impl) -> bool:
    """False once the implementation lane `impl` of a loop gave its last return: its last text holds a `return file:`
    line. A return that left no text (SubagentHandback) is read from the head of its return record, the last one after
    the lane's last prompt; with no such record, a head cut at its end or one whose masking failed it is not known, and
    the loop reads as ended, so an ended loop is never called stopped."""
    if impl["state"] == RUNNING:
        return True
    code, text = lane_return(ctx, impl)
    if code != EXIT_INCOMPLETE:  # not returned, or woken and not back yet: open
        return code != 0 or LAST_RETURN.search(text) is None
    wake = last_prompt(impl)
    after = [ev for ev in ctx.returns.get(impl["agent_id"], ()) if wake is not None and float(ev["ts"]) > wake]
    last = max(after, key=lambda ev: float(ev["ts"]), default={})
    head = shown_head(last)
    if head is None or last.get("save_note") == MASK_FAILED or head.split("\n")[-1] == "| …":
        return False
    return LAST_RETURN.search(re.sub(r"^\| ", "", head, flags=re.M)) is None


def unjudged_loop(ctx, lane, exc) -> str:
    """Takes the loop of `lane`, whose judgment raised `exc`, out of ctx.mates, so both lanes are judged as lanes of no
    loop, and gives the notice. Their return records are read again: as a loop's they leave the earlier rests out."""
    mate = ctx.mates.pop(lane["agent_id"])
    ctx.mates.pop(mate["agent_id"], None)
    for one in (lane, mate):
        ctx._records.pop(one["agent_id"], None)
    return (f"lane check could not judge: the loop of {one_line(loop_name(lane))} ({type(exc).__name__}); its lanes are "
            f"judged as lanes of no loop")


def stopped_loops(ctx, notices) -> list:
    """[(implementation lane, review lane)] of each loop that stopped: both lanes returned with no hand mark, no last
    return came (loop_open), no message to either is on its way (woken_at), and one of them has a return record that
    was neither shown nor told of (STOP_TOLD), so a stop says it once. A loop whose judgment raises gives a line in
    `notices`."""
    back, out = {lane["agent_id"] for lane in returns_open(ctx)}, []
    for lane in ctx.lanes:
        mate = ctx.mates.get(lane["agent_id"])
        if mate is None or lane["loop"][1] != "impl" or not {lane["agent_id"], mate["agent_id"]} <= back:
            continue
        pair = (lane, mate)
        try:
            untold = [ev for one in pair for ev in return_records(ctx, one)[0] if STOP_TOLD + ev["id"] not in ctx.shown]
            if untold and loop_open(ctx, lane) and not any(
                    woken_at(ctx, one, transcript_state(one["transcript"])[1] or one["returned_at"]) for one in pair):
                out.append(pair)
        except Exception as exc:  # one loop never ends the check of the others
            notices.append(unjudged_loop(ctx, lane, exc))
    return out


# --- context ---------------------------------------------------------------------------------------------
class Context:
    """Everything a judgment reads, gathered once: this session's ledger, its lanes, and (for user blockers) the
    main transcript facts."""

    def __init__(self, sid, *, cwd, root, home, settings, now=None, session_dir=None, transcript=None,
                 at_stop=False, background_tasks=None, last_message=None, events=None, damaged=None, seen_check=True):
        self.sid, self.root, self.home = sid, Path(root), Path(home)
        self.settings = settings
        self.now = time.time() if now is None else now
        self.at_stop = at_stop
        self.seen_check = seen_check  # False where the lane check is off: the hand marks alone (return_records)
        self._records = {}
        top = sibling("rules_layer").git_layers(Path(cwd))[0]
        self.cwd = Path(cwd)
        self.top = Path(top) if top else Path(cwd)
        self.key = project_key(cwd)
        self.ledger = ledger_file(self.root, self.key)
        self.damaged = [] if damaged is None else damaged
        self.events = read_events(self.ledger, self.damaged) if events is None else events
        self.folded = fold(self.events, sid)
        self.rows = self.folded["rows"]
        self.returns = {}  # agent id: this session's return records with a text id, in file order
        self.shown = set()  # the return record ids of this session's shown records written before `now` (V3)
        for ev, _ in self.events:
            if ev["session"] != sid or not isinstance(ev.get("id"), str) or not RECORD_ID.fullmatch(ev["id"]):
                continue
            if ev["op"] == RETURN_OP and isinstance(ev.get("agent_id"), str):
                self.returns.setdefault(ev["agent_id"], []).append(ev)
            elif ev["op"] == SHOWN_OP and float(ev["ts"]) < self.now:
                self.shown.add(ev["id"])
        marker_errors = []
        self.markers = read_markers(self.root, sid, marker_errors)
        self.markers_unreadable = bool(marker_errors)
        adopted = set(self.folded["done"]) | {a for ev in self.folded["baselines"] for a in ev.get("agent_ids") or []
                                              if isinstance(a, str)}
        adopted |= {b.get("evidence") for row in self.rows.values() for b in row.get("blockers") or []
                    if isinstance(b.get("evidence"), str) and AGENT_ID.fullmatch(b["evidence"])}
        self.lanes, self.notices = read_lanes(session_dir, now=self.now, stale_minutes=settings["stale-minutes"],
                                              markers=self.markers, at_stop=at_stop,
                                              background_tasks=background_tasks, adopted=adopted)
        if self.damaged:
            self.notices.append(f"lane check: {len(self.damaged)} damaged ledger line(s) in {self.ledger} skipped "
                                f"(line {', '.join(map(str, self.damaged[:5]))})")
        if marker_errors:
            self.notices.append(f"lane check could not judge: start markers unreadable ({marker_errors[0]})")
        for lane in self.lanes:  # a stale lane closed with `done` (it never returned) is a handled return
            closed = self.folded["done"].get(lane["agent_id"])
            if lane["state"] == STALE and lane["returned_at"] is None and closed is not None \
                    and closed >= (mtime(lane["transcript"]) or 0.0):
                lane["state"], lane["returned_at"], lane["reason"] = RETURNED, closed, ""
        for lane in self.lanes:  # closed with `done --stopped`: closed until a prompt record comes after that TaskStop
            shut = self.folded["stopped"].get(lane["agent_id"])
            if shut is not None and lane["state"] in (RUNNING, STALE) and lane["returned_at"] is None \
                    and (last_prompt(lane) or math.inf) <= shut:
                lane["state"], lane["returned_at"], lane["reason"] = RETURNED, shut, ""
        for lane in self.lanes:  # a return marked pending (`lanes pending`) waits to be woken: running for blockers
            at = self.folded["pending"].get(lane["agent_id"])
            if lane["state"] == RETURNED and at is not None and lane["returned_at"] is not None \
                    and at >= lane["returned_at"]:
                still = self.now - max(at, mtime(lane["transcript"]) or 0.0) if lane["transcript"] else 0.0
                lane["state"] = STALE if still > settings["stale-minutes"] * 60 else PENDING
                lane["reason"] = "pending, not woken again" if lane["state"] == STALE else ""
                lane["pending"] = True  # `done` closes it
                if lane["state"] == STALE:
                    cmd = lanes_command(self.home)
                    self.notices.append(f"lane check: pending lane {lane_label(lane)} ({lane['agent_id']}) not woken "
                                        f"again for {int(still // 60)} min; `{cmd} done {lane['agent_id']}` closes it "
                                        f"when it is finished, `{cmd} pending {lane['agent_id']} --note \"<why>\"` "
                                        f"renews it while it will still be woken")
        self.transcript, self.last_message = transcript, last_message
        self.mates = loop_mates(self.lanes)  # {agent id: the other lane of its loop}
        self.stopped = set()  # the agent ids of the stopped loops (evaluate)
        for lane in self.lanes:  # a lane that rests while the other lane of its open loop runs has not returned
            mate = self.mates.get(lane["agent_id"])
            if mate is None or lane["state"] != RETURNED or mate["state"] != RUNNING \
                    or self.folded["done"].get(lane["agent_id"], 0.0) >= (lane["returned_at"] or 0.0):
                continue
            try:
                if loop_open(self, lane if lane["loop"][1] == "impl" else mate):
                    lane["state"], lane["pending"], lane["held"] = PENDING, True, True
            except Exception as exc:  # the check goes on without this loop
                self.notices.append(unjudged_loop(self, lane, exc))
        self.bound, self.waiting, self.ambiguous = {}, {}, {}
        for name, row in self.rows.items():
            # dispatched after the row, never before; by the row's name first (BIND_STEPS)
            lane, shared = lane_match(self.lanes, name, after=row["created"], steps=BIND_STEPS)
            if lane is not None:
                self.bound[name] = lane
            else:
                self.waiting[name] = row
                if shared:  # bound to none of them: the row waits, and its block says why
                    self.ambiguous[name] = shared
        self.background_tasks = background_tasks
        self._turn = None
        self._prompts = {}

    @property
    def turn(self) -> dict:
        if self._turn is None:
            users = [row["last"] for row in self.rows.values()
                     if any(b.get("kind") == "user" for b in row.get("blockers") or [])]
            self._turn = turn_facts(self.transcript, self.last_message, min(users) if users else None)
        return self._turn

    def lane_files(self, lane) -> tuple[str, list[str]]:
        """(first prompt text, [absolute paths written by Write or Edit]) of a lane, read once."""
        aid = lane["agent_id"]
        if aid not in self._prompts:
            first = first_record(lane["transcript"]) if lane["transcript"] else None
            prompt = text_of(content_of(first)) if first else ""
            written = []
            for rec in tail_records(lane["transcript"]) if lane["transcript"] else []:
                content = content_of(rec) if rec.get("type") == "assistant" else None
                for block in content if isinstance(content, list) else ():
                    if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") in WRITE_TOOLS:
                        inp = block.get("input") if isinstance(block.get("input"), dict) else {}
                        path = inp.get("file_path") or inp.get("notebook_path")
                        if isinstance(path, str) and "\x00" not in path:
                            written.append(canon(path))
            self._prompts[aid] = (prompt, written)
        return self._prompts[aid]

    def unjudged_lanes(self) -> list[dict]:
        return [l for l in self.lanes if l["state"] == UNJUDGED]


# --- paths -----------------------------------------------------------------------------------------------
PATH_TOKEN = re.compile(r"[^\s`'\"()<>\[\]{},;|*]+")
BARE_FILE = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z][A-Za-z0-9]{0,7}")


FOLD_CASE = sys.platform in ("darwin", "win32")  # the default file systems there ignore case


def canon(path: str) -> str:
    """One form per file: links resolved (`/tmp` and `/private/tmp` meet), case folded where the system ignores it.
    On POSIX a backslash stays part of a name."""
    path = os.path.realpath(path)
    path = path.replace("\\", "/") if os.sep == "\\" else path
    return path.lower() if FOLD_CASE else path


def absolute(ctx, text: str) -> str:
    text = text.strip()
    if text.startswith("~/"):
        p = ctx.home / text[2:]
    else:
        p = Path(text)
        if not p.is_absolute():
            p = ctx.top / p
    return canon(str(p))


QUOTED = re.compile(r"`([^`\n]+)`|\"([^\"\n]+)\"|'([^'\n]+)'")


def prompt_paths(ctx, prompt: str) -> list[str]:
    """Paths a prompt names: a quoted or backticked span that looks like a path is one path, spaces included; the
    rest is split into words and a word with `/` or a file extension is a path."""
    out, rest = [], prompt
    for m in QUOTED.finditer(prompt):
        span = next(g for g in m.groups() if g is not None).strip()
        if "://" not in span and ("/" in span or BARE_FILE.fullmatch(span) or BARE_FILE.search(span)) \
                and " " in span:
            out.append(absolute(ctx, span))
            rest = rest.replace(m.group(0), " ")
    for tok in PATH_TOKEN.findall(rest):
        tok = tok.rstrip(".:!?")
        if "://" in tok or not tok:
            continue
        if "/" in tok or BARE_FILE.fullmatch(tok):
            out.append(absolute(ctx, tok))
    return out


def inside(outer: str, inner: str) -> bool:
    return inner == outer or inner.startswith(outer.rstrip("/") + "/")


def needs_met(ctx, needs: str, prompt: str) -> bool:
    """True when the lane's prompt names the --needs path itself, or a folder that holds it (whole paths compared)."""
    want = absolute(ctx, needs)
    return any(p == want or (inside(p, want) and not too_broad(ctx, p)) for p in prompt_paths(ctx, prompt))


def too_broad(ctx, path: str) -> bool:
    """The project toplevel, a folder above it, the home folder or the root: no path at all."""
    top, home = canon(str(ctx.top)), canon(str(ctx.home))
    return inside(path, top) or path in (home, "/")


def shared(ctx, path: str) -> bool:
    top = canon(str(ctx.top))
    rel = path[len(top) + 1:] if inside(top, path) and path != top else path
    return any(fnmatch(rel, glob) or fnmatch(path, glob) for glob in ctx.settings["shared-files"])


def overlap(ctx, row_files, lane_paths) -> list[str]:
    """The concrete paths where a row file and a lane path meet (the deeper of the two), less shared-files."""
    mine = [p for p in (absolute(ctx, f) for f in row_files) if not too_broad(ctx, p)]
    theirs = [p for p in lane_paths if not too_broad(ctx, p)]
    met = {b if inside(a, b) else a for a in mine for b in theirs if inside(a, b) or inside(b, a)}
    return sorted(p for p in met if not shared(ctx, p))


# --- judging ---------------------------------------------------------------------------------------------
OK, INVALID = "ok", "invalid"


def best(results):
    """(status, reason, until) of one row from its blockers' results: an indefinite hold first, then the latest."""
    holds = [r for r in results if r[0] == OK]
    if holds:
        return max(holds, key=lambda r: math.inf if r[2] is None else r[2])
    if any(r[0] == UNJUDGED for r in results):
        return next(r for r in results if r[0] == UNJUDGED)
    return INVALID, "; ".join(r[1] for r in results) or "no blocker", None


def judge_row(ctx, row, depth=0, seen=()) -> tuple[str, str, float | None]:
    """(ok | invalid | unjudged, reason, held until or None) of a waiting row."""
    blockers = row.get("blockers") or []
    if not blockers:
        return INVALID, "no blocker", None
    return best([judge_blocker(ctx, row, b, depth, seen) for b in blockers])


def judge_blocker(ctx, row, b, depth=0, seen=()) -> tuple[str, str, float | None]:
    kind, ev = b.get("kind"), b.get("evidence") if isinstance(b.get("evidence"), str) else ""
    s = ctx.settings
    if kind not in KINDS or kind == "none":
        return INVALID, "none: never a blocker", None
    if kind == "run":
        return judge_run(ctx, row, ev)
    if kind == "declared":
        if len(normalize(ev)) < MIN_TEXT:
            return INVALID, f"declared: shorter than {MIN_TEXT} characters", None
        nth = row.get("declared_n", 1)
        if nth > 1 + s["declared-renewals"]:  # the cap holds at every judgment, whatever blocker came with it
            return INVALID, (f"declared: renewal {nth - 1} is past declared-renewals {s['declared-renewals']}; ask "
                             f"the user and use --blocker user"), None
        until = row["last"] + s["declared-minutes"] * 60
        if ctx.now > until:
            return INVALID, f"declared: expired at {clock(until)} ({s['declared-minutes']} min)", None
        return OK, "", until
    if kind == "busy":
        if ev and inside(canon(str(ctx.home / ".claude")), canon(ev)):  # one form per file, as for every path
            return INVALID, f"busy: files under ~/.claude are session records, not a runner log ({ev})", None
        for projects in projects_folders(ctx.home)[:-1]:  # the CLAUDE_CONFIG_DIR one, when it names a folder
            if ev and inside(canon(str(projects)), canon(ev)):
                return INVALID, f"busy: files under {projects} are session records, not a runner log ({ev})", None
        changed = mtime(ev) if ev else None
        if changed is None or not Path(ev).is_file():
            return INVALID, f"busy: no such log file {ev!r}", None
        until = changed + s["busy-minutes"] * 60
        if ctx.now > until:
            return INVALID, f"busy: {ev} unchanged for {int((ctx.now - changed) // 60)} min", None
        return OK, "", until
    if kind == "capacity":
        running = running_count(ctx)
        if running < s["max-running"]:
            return INVALID, f"capacity: {running} running, under max-running {s['max-running']}", None
        return OK, "", None
    if kind == "user":
        if len(normalize(ev)) < MIN_TEXT:
            return INVALID, f"user: the question is shorter than {MIN_TEXT} characters", None
        if any(t > row["last"] for t in ctx.turn["inputs"]):
            return INVALID, "user: the user answered after it; defer it again with the next question", None
        if ctx.at_stop and normalize(ev) not in ctx.turn["prose"]:  # a table cell (the ledger's own) is no question
            quoted = ev if len(ev) <= 200 else ev[:199] + "…"
            return INVALID, (f"user: the question is not in this turn's report outside a table, or in AskUserQuestion; "
                             f"ask it again word for word: 「{quoted}」"), None
        return OK, "", None
    # lane, files
    if ev == row["name"]:
        return INVALID, f"{kind}: the row names itself", None
    lane, shared = lane_match(ctx.lanes, ev)
    if (lane is None or lane["state"] != RUNNING) and ev in ctx.waiting and kind == "lane":
        mine = sorted((l for l in ctx.lanes if l["description"] == ev), key=lambda l: l["started"] or 0.0)
        ids = ("; lanes with that description, by agent id: "
               + ", ".join(f"{one_line(l['agent_id'])} {l['state']}" for l in mine)) if mine else ""
        if b.get("needs"):
            return INVALID, f"lane: --needs needs a dispatched lane; {ev} is a waiting row{ids}", None
        if ev in seen:
            return INVALID, f"lane: cycle through {ev}{ids}", None
        if depth + 1 > MAX_DEPTH:
            return INVALID, f"lane: chain deeper than {MAX_DEPTH}{ids}", None
        status, why, until = judge_row(ctx, ctx.waiting[ev], depth + 1, seen + (row["name"],))
        if status == OK:
            return OK, "", until
        return status, f"lane: waiting row {ev} does not hold ({why}){ids}", None
    if shared:  # after the waiting row's chain: a waiting row's name is judged by the row, never as ambiguous
        return INVALID, f"{kind}: {ambiguous_text(ev, shared)}", None
    starting =[l["agent_id"] for l in ctx.unjudged_lanes() if l["reason"] == "starting"]
    if lane is None and ctx.markers_unreadable:  # a starting lane may be there, unseen
        return UNJUDGED, f"{kind}: {ev} is found nowhere and the start markers cannot be read", None
    if lane is None and starting:  # a lane dispatched this turn has no meta (and no name) for up to START_GRACE
        return UNJUDGED, (f"{kind}: {ev} is found nowhere yet; lanes started less than {START_GRACE // 60} min ago "
                          f"have no meta yet ({', '.join(starting)})"), None
    if lane is None:  # a name found nowhere is invalid; an unjudged lane is named by its agent id (M1)
        hint = (f" (lanes that could not be judged are named by agent id: "
                f"{', '.join(l['agent_id'] for l in ctx.unjudged_lanes())})" if ctx.unjudged_lanes() else "")
        return INVALID, f"{kind}: no lane or waiting row named {ev!r} in this session{hint}", None
    if lane["state"] == UNJUDGED:
        return UNJUDGED, f"{kind}: {ev} could not be judged ({lane['reason']})", None
    if lane["state"] not in (RUNNING, PENDING):
        why = f" ({lane['reason']})" if lane["reason"] else ""
        return INVALID, f"{kind}: {ev} is {lane['state']}{why}", None
    prompt, written = ctx.lane_files(lane)
    if kind == "lane":
        needs = b.get("needs")
        if needs and not needs_met(ctx, needs, prompt):
            return INVALID, f"lane: --needs {needs} is not in {ev}'s prompt", None
        return OK, "", None
    met = overlap(ctx, row.get("files") or [], prompt_paths(ctx, prompt) + written)
    if not met:
        return INVALID, f"files: none of the row's files meets {ev}'s files (shared files left out)", None
    return OK, "", None


RUN_SHAPE = "run: the evidence is the id of a background run (a background_tasks id, no whitespace)"
RUN_AT_STOP = "run: judged at the stop, from the stop input's background_tasks"  # a command's reason for a run
RUN_UNLISTED = "run: the stop input has no background_tasks list"  # the start of an unjudged run's reason at a stop
RUN_SHOWN = 5  # the running ids a reason names at most


def judge_run(ctx, row, ev) -> tuple[str, str, float | None]:
    """A run blocker: its evidence is the id of a background run. At a stop with a background_tasks list it holds,
    with no end and no renewal count, while the list has a shell entry with that id and status running; a subagent or
    teammate entry with the id does not count. At a stop without the list it is not judged (RUN_UNLISTED) for
    declared-minutes after the name's first run event of this session (`run_since` of fold: a defer, or an add after
    a drop, does not start it again), then invalid. The commands have no stop input: not judged (RUN_AT_STOP)."""
    if not ev or any(c.isspace() for c in ev):
        return INVALID, RUN_SHAPE, None
    if not ctx.at_stop:
        return UNJUDGED, RUN_AT_STOP, None
    if not isinstance(ctx.background_tasks, list):
        minutes = ctx.settings["declared-minutes"]
        until = row.get("run_since", row["last"]) + minutes * 60
        if ctx.now > until:
            return INVALID, f"{RUN_UNLISTED}, and {minutes} min passed at {clock(until)}", None
        return UNJUDGED, f"{RUN_UNLISTED}, so run {ev} is not judged until {clock(until)} ({minutes} min)", None
    tasks = [t for t in ctx.background_tasks if isinstance(t, dict)]
    shells = [t for t in tasks if t.get("type") == "shell"]
    mine = [t for t in shells if t.get("id") == ev]
    if any(t.get("status") == "running" for t in mine):
        return OK, "", None
    if mine:
        return INVALID, (f"run {ev} ended ({idle_word(mine[0].get('status')) or '?'}); handle its result, then "
                         f"dispatch or drop the row"), None
    running = [idle_word(t.get("id")) or "?" for t in shells if t.get("status") == "running"]
    more = f" and {len(running) - RUN_SHOWN} more" if len(running) > RUN_SHOWN else ""
    now = f"running now: {', '.join(running[:RUN_SHOWN])}{more}" if running else "no background run is running now"
    others = list(dict.fromkeys(idle_word(t.get("type")) or "?" for t in tasks if t.get("id") == ev))
    if others:  # the id is listed, but not as a shell entry
        return INVALID, (f"run {ev}: the stop input's background_tasks has no shell entry with that id (an entry of "
                         f"type {', '.join(others)} has it); {now}"), None
    return INVALID, f"run {ev} is not in the stop input's background_tasks: it ended or the id is wrong; {now}", None


def run_unjudged(why: str, starts=(RUN_AT_STOP, RUN_UNLISTED)) -> bool:
    """True for the reason of a row unjudged because of a run blocker (`starts`): its own, or a lane blocker's that
    follows waiting rows to one (`lane: waiting row <name> does not hold (` before it, once per step)."""
    while True:
        step = re.match(r"lane: waiting row .*? does not hold \(", why)
        if step is None:
            return why.startswith(starts)
        why = why[step.end():]


def running_count(ctx) -> int:
    """Running background lanes: at a stop with a background_tasks list, its entries with status running (teammates
    included when the harness lists them); elsewhere (the commands have no stop input), the main-thread lanes of the
    session folder whose state is running (stale and returned lanes are not counted)."""
    if ctx.at_stop and isinstance(ctx.background_tasks, list):
        return sum(1 for t in ctx.background_tasks if isinstance(t, dict) and t.get("type") == "subagent"
                   and t.get("status") == "running")  # subagents only: a background shell is no lane
    return sum(1 for lane in ctx.lanes if lane["state"] == RUNNING and lane["shape"] != "foreground")


def judge_new(ctx, name: str, blockers, files=None) -> tuple[str, str]:
    """(ok | invalid | unjudged, reason) of an add or defer before it is written: the same judgment, with a declared
    blocker past its renewals invalid."""
    row = {"name": name, "created": ctx.now, "last": ctx.now, "blockers": list(blockers), "files": list(files or []),
           "run_since": ctx.folded["run_since"].get(name, ctx.now)}
    count = ctx.folded["declared"].get(name, 0)
    limit = 1 + ctx.settings["declared-renewals"]
    results = []
    for b in row["blockers"]:
        if b.get("kind") == "declared" and count >= limit:
            results.append((INVALID, f"declared: {name} was declared {count} times in this session (renewals "
                                     f"{ctx.settings['declared-renewals']}); ask the user and use --blocker user", None))
        else:
            results.append(judge_blocker(ctx, row, b))
    if not results:
        return INVALID, "no blocker"
    status, why, _ = best(results)
    return status, why


def returns_open(ctx) -> list[dict]:
    """Background lanes that returned after their last done and the last baseline."""
    out = []
    for lane in ctx.lanes:
        if lane["state"] != RETURNED or lane["shape"] == "foreground" or lane["returned_at"] is None:
            continue
        handled = max(ctx.folded["done"].get(lane["agent_id"], 0.0), ctx.folded["baseline"])
        if lane["returned_at"] > handled:
            out.append(lane)
    return out


def return_records(ctx, lane) -> tuple[list[dict], bool]:
    """(the lane's return records not handled yet, oldest first; whether its return now has a record). The return now
    has one when a return record of the lane was written after its last prompt (last_prompt); a lane whose last prompt
    has no readable time has none. A record is handled when a hand mark covers it (written at or before the lane's
    last done, its last pending or the last baseline) or a shown record written before `ctx.now` names it; of a lane
    of a loop only the records after its last prompt are left: an earlier one was a rest between two rounds. With
    `ctx.seen_check` False (the lane check off) every lane has none: the hand marks alone decide."""
    aid = lane["agent_id"]
    if not ctx.seen_check or aid not in ctx.returns:
        return [], False
    if aid not in ctx._records:
        wake = last_prompt(lane)
        records = ctx.returns[aid]
        hand = max(ctx.folded["done"].get(aid, 0.0), ctx.folded["pending"].get(aid, 0.0), ctx.folded["baseline"],
                   (wake or 0.0) if aid in ctx.mates else 0.0)
        left = [ev for ev in records if float(ev["ts"]) > hand and ev["id"] not in ctx.shown]
        ctx._records[aid] = (sorted(left, key=lambda ev: float(ev["ts"])),
                             wake is not None and any(float(ev["ts"]) > wake for ev in records))
    return ctx._records[aid]


def unhandled(ctx) -> list[dict]:
    """The lanes of returns_open whose return now has no record (handled by a hand mark only, as before), or has
    return records not handled yet (return_records): a lane whose every record was shown is handled."""
    out = []
    for lane in returns_open(ctx):
        left, current = return_records(ctx, lane)
        if not current or left:
            out.append(lane)
    return out


def ambiguous_row(name: str, hits, cmd: str) -> str:
    """What a block on a waiting row adds when lanes that started after it share its name as their description (one
    lane of them is not picked): the lanes and the ways out, as commands that run (`cmd`, lanes_command; the row name
    shell-quoted). A lane blocker holds only while its lane runs or is pending, so a returned lane is closed with done
    and the row with drop."""
    row = shlex.quote(name)
    return (f"; ambiguous: {len(hits)} lanes started after the row share its name as their description ("
            + ", ".join(f"{one_line(l['agent_id'])} {l['state']}" for l in hits)
            + f"), so it is bound to none; for a running lane `{cmd} defer {row} --blocker lane --evidence <agent id>`"
            f" holds the row only while that lane runs (once it returns the row is blocked again), for a returned one "
            f"`{cmd} done <agent id>` closes the lane and `{cmd} drop {row} --note <why>` the row")


def evaluate(ctx) -> dict:
    """{"invalid": [(row name, reason)], "unhandled": [lane], "notices": [text], "run_unjudged": [(row name, reason)]}
    for this session; run_unjudged holds the rows unjudged because of a run blocker (run_unjudged), and each of them a
    stop without the background_tasks list cannot judge gets a notice. A stopped loop (stopped_loops) is one more
    invalid row, `pair loop <order>`."""
    invalid, cmd, notices, waits = [], lanes_command(ctx.home), list(ctx.notices), []
    for name, row in ctx.waiting.items():
        status, why, _ = judge_row(ctx, row)
        if status == INVALID:
            invalid.append((name, why + (ambiguous_row(name, ctx.ambiguous[name], cmd) if name in ctx.ambiguous
                                         else "")))
        elif status == UNJUDGED and run_unjudged(why):
            waits.append((name, why))
            if run_unjudged(why, (RUN_UNLISTED,)):  # a run row, or one that follows it, a stop without the list
                notices.append(f"lane check could not judge: waiting row {name}: {why}")
    for pair in stopped_loops(ctx, notices):
        ctx.stopped |= {lane["agent_id"] for lane in pair}
        ids = " and ".join(f"{one_line(lane_label(lane))} ({one_line(lane['agent_id'])})" for lane in pair)
        invalid.append((f"pair loop {one_line(loop_name(pair[0]))}",
                        f"stopped: both lanes rest and no last return (a `return file:` line) came; send the lane whose "
                        f"turn it is a message by its id: {ids}; or end the loop here: `{cmd} settle "
                        f"{one_line(pair[0]['agent_id'])}` records its rounds and marks both lanes; or, for a lane that "
                        f"will wake by itself (its own background run goes on), `{cmd} pending <agent id> --note "
                        f"\"<why>\"`"))
    return {"invalid": invalid, "unhandled": unhandled(ctx), "notices": notices, "run_unjudged": waits}


# --- the table's end line ----------------------------------------------------------------------------------
GAP = r"[\W_]*(?:\w{1,4}[\W_]+)?"  # separators, and at most one short word, between two words of an end line; LoosePattern scans this form


NUMBER = r"(?:~?\s*\d+\+?|\?)"  # `30`, `~30`, `30+` (at least: some rows have no eta), `?` (no row has one)
TIME = r"(?:\d{1,2}:\d{2}\+?|\?)"


LOOSE_MAX_CHARS = 300  # a longer line is never a loose end line (its exact and hand forms still count)
WORD_CHAR = re.compile(r"\w")


def footer_pattern(template: str):
    """A template as a loose pattern: its words in order, each allowed a suffix (min, mins), with any separators and
    at most one short word between them (GAP), `{N}` as a number (`~30` too), `{HH:MM}` as a time, case ignored. So an
    end line written by hand with small changes is still an end line. Returns an object with `search(line)`: a
    scan that keeps the set of positions each part can end at, so a template of many words never makes a line slow
    to judge (a regular expression of this shape backtracks without bound); lines over LOOSE_MAX_CHARS do not match."""
    return LoosePattern(re.findall(r"\{N\}|\{HH:MM\}|\w+", template))


class LoosePattern:
    def __init__(self, parts):
        self.parts = [p if p in ("{N}", "{HH:MM}") else p.lower() for p in parts]

    def search(self, line: str) -> bool:
        if not self.parts or len(line) > LOOSE_MAX_CHARS:
            return False
        low = "".join(c.lower() if len(c.lower()) == 1 else c for c in line)
        word = [WORD_CHAR.match(c) is not None for c in line]
        n = len(line)

        def run(pos, test):  # the end of the run of characters from pos that pass test
            while pos < n and test(pos):
                pos += 1
            return pos

        def ends_of(part, pos):
            if part == "{N}":
                at = pos + 1 if pos < n and line[pos] == "~" else pos
                at = run(at, lambda i: line[i].isspace())
                return range(at + 1, run(at, lambda i: line[i].isdecimal()) + 1)
            if part == "{HH:MM}":
                found = []
                for k in (1, 2):
                    if run(pos, lambda i: line[i].isdecimal()) >= pos + k and low[pos + k:pos + k + 1] == ":" \
                            and run(pos + k + 1, lambda i: line[i].isdecimal()) >= pos + k + 3:
                        found.append(pos + k + 3)
                return found
            if not low.startswith(part, pos):
                return ()
            return range(pos + len(part), run(pos + len(part), lambda i: word[i]) + 1)

        def gap_ends(pos):  # [\W_]*(?:\w{1,4}[\W_]+)?
            sep = run(pos, lambda i: not word[i] or line[i] == "_")
            found = set(range(pos, sep + 1))
            for e in range(pos, sep + 1):
                for k in range(1, 5):
                    if e + k > n or not all(word[e:e + k]):
                        break
                    after = run(e + k, lambda i: not word[i] or line[i] == "_")
                    found.update(range(e + k + 1, after + 1))
            return found

        here = set(range(n + 1))
        for i, part in enumerate(self.parts):
            if i:
                here = {e for pos in here for e in gap_ends(pos)}
            here = {e for pos in here for e in ends_of(part, pos)}
            if not here:
                return False
        return True


def exact_pattern(template: str):
    """A template as written (separators and case included), `{N}` a number, `{HH:MM}` a time."""
    parts = re.split(r"(\{N\}|\{HH:MM\})", template)
    return re.compile("".join(NUMBER if p == "{N}" else TIME if p == "{HH:MM}" else re.escape(p) for p in parts))


def end_lines(text, templates, hand=(), ledger=("ledger",)) -> tuple[list[str], list[int]]:
    """(the lines of `text`, the indexes of its table end lines), outside code fences: a line in a footer template's
    exact form, a line holding a `hand-footer` phrase, the one end line of `table --if-changed` with or without its
    footer (one_line_mark; `ledger` the words of its `ledger <hash>`), or a line in a template's loose form right under
    a table (so a sentence like `remaining time 20 min, done by 15:10` in prose is not an end line)."""
    if not isinstance(text, str) or not text:
        return [], []
    loose = [footer_pattern(t) for t in templates]
    exact = [exact_pattern(t) for t in templates]
    lines, found = text.splitlines(), []
    fences = sibling("rules_layer").fence_flags([unquote(ln) for ln in lines])
    tables = None
    for i, line in enumerate(lines):
        if fences[i]:
            continue
        if any(p.search(line) for p in exact) or any(h in line for h in hand) or one_line_mark(line, ledger):
            found.append(i)
        elif any(p.search(line) for p in loose):
            tables = table_flags(lines) if tables is None else tables
            if table_start(lines, i, tables) is not None:
                found.append(i)
    return lines, found


def one_line_mark(line: str, ledger=("ledger",)) -> bool:
    """The one end line (B17): `unchanged since H:MM` and `<ledger word> <12 hex>` on one line, footer or not. A line
    with `unchanged since` and no `ledger <hash>` is prose; both marks are read in any letter case (`Unchanged`,
    `LEDGER`), the hash in lower case hex only."""
    words = "|".join(re.escape(w) for w in ledger)
    return UNCHANGED_LINE.search(line) is not None and \
        re.search(rf"(?<!\w)(?i:{words}) [0-9a-f]{{12}}\b", line) is not None


def footer_lines(text, templates, hand=(), ledger=("ledger",)) -> list[str]:
    lines, found = end_lines(text, templates, hand, ledger)
    return [lines[i] for i in found]


DELIMITER_CELL = re.compile(r"\s*:?-+:?\s*")
TABLE_NOTICES = ("lane check could not judge", "lane check: ", "other sessions:")  # the table's own notice lines


def table_cells(line: str) -> list[str]:
    """The cells of a pipe table line, its leading and trailing pipe optional."""
    text = line.strip()
    text = text[1:] if text.startswith("|") else text
    text = text[:-1] if text.endswith("|") and not text.endswith("\\|") else text
    return text.split("|")


def is_delimiter(line: str) -> bool:
    """A pipe table's delimiter row (`|---|:-:|`, `--- | ---`): it holds a pipe and each cell is dashes with optional
    colons."""
    return "|" in line and all(DELIMITER_CELL.fullmatch(c) for c in table_cells(line))


def table_flags(lines, fences=True) -> list[bool]:
    """flags[i] is True for a table line outside code fences (rules_layer.fence_flags): a line that starts with `|`,
    or a line of a pipe table whose outer pipes are left out (a header line holding `|` right above a delimiter row
    of as many cells, the delimiter row, and the lines under it that hold `|`). With fences=False a table inside a
    code fence counts too."""
    lines = [unquote(ln) for ln in lines]  # a quoted table, and a quoted code fence, read as the plain ones
    fences = sibling("rules_layer").fence_flags(lines) if fences else [False] * len(lines)
    flags = [not f and ln.lstrip().startswith("|") for ln, f in zip(lines, fences)]
    i = 0
    while i + 1 < len(lines):
        if not fences[i] and not fences[i + 1] and "|" in lines[i] and is_delimiter(lines[i + 1]) \
                and len(table_cells(lines[i])) == len(table_cells(lines[i + 1])):
            flags[i] = flags[i + 1] = True
            j = i + 2
            while j < len(lines) and not fences[j] and lines[j].strip() and "|" in lines[j]:
                flags[j] = True
                j += 1
            i = j
        else:
            i += 1
    return flags


def table_start(lines, i, tables=None):
    """Index of the last table line (table_flags) above line `i`, or None. Blank lines and the table's own notice
    lines (TABLE_NOTICES) may sit between; any other line means no table."""
    tables = table_flags(lines) if tables is None else tables
    j = i - 1
    while j >= 0 and not tables[j]:
        text = unquote(lines[j]).strip()
        if text and not text.startswith(TABLE_NOTICES):
            return None
        j -= 1
    return j if j >= 0 else None


def table_above(lines, i) -> bool:
    return table_start(lines, i) is not None


def rows_above(lines, i) -> int:
    """Rows of the table right above line `i` (header and separator not counted). Blank lines and the table's own
    notice lines may sit between; any other line means no table."""
    tables = table_flags(lines)
    j = table_start(lines, i, tables)
    if j is None:
        return 0
    k = j
    while k >= 0 and tables[k]:
        k -= 1
    block = [unquote(ln).strip() for ln in lines[k + 1:j + 1]]
    has_header = len(block) >= 2 and is_delimiter(block[1])
    return len(block) - 2 if has_header else len(block)


# Column names of a remaining-work table (ledger_headers), compared with a whole header cell or one of its
# parenthesized pieces; the user layer's `label-state` and `label-blocker` add one name each.
KO_STATE_WORDS = ("상태",)  # Korean input literal: state
KO_BLOCKER_WORDS = ("대기 근거", "대기 사유", "대기 이유", "차단 사유", "막는 것", "막힌 이유", "블로커")  # Korean input literals: wait evidence, wait reason (two words), block reason, what blocks, why blocked, blocker
STATE_WORDS = frozenset(("state", "status") + KO_STATE_WORDS)
BLOCKER_WORDS = frozenset(("blocker", "blockers", "blocked", "blocked by", "blocked on", "blocking", "waiting on",
                           "waiting for") + KO_BLOCKER_WORDS)
PIECES = re.compile(r"[()（）\[\]/]")
QUOTE_LEAD = re.compile(r"^\s*(?:>\s?)+")


def unquote(line: str) -> str:
    """A line without its blockquote marks (`> `): a table pasted as a quote is still a table."""
    return QUOTE_LEAD.sub("", line)


def name_key(name: str) -> str:
    """A column name as compared: no space or zero-width character at all, no `*`, `_` or backtick, no `:` at the
    end, lower case."""
    return re.sub(r"[\s*_`\u200b\u200c\u200d\ufeff]", "", name).rstrip(":").lower()


def cell_names(cell: str) -> set[str]:
    """A header cell and each of its pieces split at `()`, `（）`, `[]` or `/`, as name_key gives them:
    `Waiting (blocker)` gives `waiting(blocker)`, `waiting` and `blocker`."""
    return ({name_key(cell)} | {name_key(piece) for piece in PIECES.split(cell)}) - {""}


def ledger_headers(text, settings) -> tuple[list[str], list[int]]:
    """(the lines of `text`, the indexes of the remaining-work table headers outside code fences): a table line right
    above a delimiter row of as many cells, where one cell names the state column and another cell names the blocker
    column. A cell names a column when the whole cell or one of its parenthesized pieces (cell_names) is one of
    STATE_WORDS or BLOCKER_WORDS, or the `label-state` or `label-blocker` value (compared by name_key). The first
    line of a table also counts as a header without a delimiter row under it. Other data rows are never headers, and
    a word inside a longer cell (`exit status`) names nothing: any other table is another kind of table."""
    if not isinstance(text, str) or not text:
        return [], []
    labels = settings.get("labels", {})
    states = {name_key(w) for w in STATE_WORDS | {str(labels.get("state", "state"))}}
    blockers = {name_key(w) for w in BLOCKER_WORDS | {str(labels.get("blocker", "blocker"))}}
    lines, found = text.splitlines(), []
    tables = table_flags(lines)
    plain = [unquote(ln) for ln in lines]
    for i, line in enumerate(plain):
        first = tables[i] and (i == 0 or not tables[i - 1])
        above = tables[i] and i + 1 < len(plain) and tables[i + 1] and is_delimiter(plain[i + 1])
        if not (first or above) or is_delimiter(line):
            continue
        names = [cell_names(c) for c in table_cells(line)]
        state_at = {k for k, n in enumerate(names) if n & states}
        blocker_at = {k for k, n in enumerate(names) if n & blockers}
        if any(a != b for a in state_at for b in blocker_at):
            found.append(i)
    return lines, found


def hand_table_problem(text, settings, command="devenv_engine.py lanes") -> str | None:
    """Why the last remaining-work table in `text` (ledger_headers) is not the ledger's output: no table end line right
    under it. A table with its end line is judged by footer_problem."""
    lines, headers = ledger_headers(text, settings)
    if not headers:
        return None
    k = headers[-1]
    tables = table_flags(lines)
    while k + 1 < len(lines) and tables[k + 1]:
        k += 1
    _, ends = end_lines(text, settings["footers"], settings.get("hand-footers", ()), end_marks(settings)["ledger"])
    if any(e > k and table_start(lines, e) == k for e in ends):
        return None
    return (f"a remaining-work table (state and blocker columns) without the ledger's end line: paste the "
            f"`{command} table` output instead of a hand-written table; if it is not a remaining-work table, rename "
            f"its state or blocker column, or put it in a code block")


def footer_problem(text, current: str, templates, hand=(), command="devenv_engine.py lanes",
                   marks=None, unchanged=None, settings=None) -> str | None:
    """None, or why the latest table end line in `text` (outside code fences) is not the ledger's current output: no
    or another `ledger <hash>`, no `rows N`, or a table above it with another number of rows. When `text` holds the
    one end line of `table --if-changed` (UNCHANGED_LINE), every end line of `text` is judged, and with `unchanged`
    (a function giving the current table's rows, the earlier report's rows or None, and that report's time) that line
    is judged by unchanged_problem; `settings` lets it read a table right above it (B18)."""
    marks = marks or {}
    lines, found = end_lines(text, templates, hand, marks.get("ledger", ["ledger"]))
    if not found:
        return None
    one = [i for i in found if UNCHANGED_LINE.search(lines[i])]
    for i in found if one else found[-1:]:  # one end line beside other end lines: each of them is judged
        problem = end_line_problem(lines, i, current, command, marks, unchanged, settings)
        if problem:
            return problem
    return None


def end_line_problem(lines, i, current: str, command, marks, unchanged, settings=None) -> str | None:
    line = lines[i]
    ledger_words = "|".join(re.escape(w) for w in marks.get("ledger", ["ledger"]))
    rows_words = "|".join(re.escape(w) for w in marks.get("rows", ["rows"]))
    since = UNCHANGED_LINE.search(line)
    case = "?i:" if since else "?:"  # the one end line's ledger word in any letter case (B17); other end lines as before
    m = re.search(rf"(?<!\w)({case}{ledger_words}) ([0-9a-f]{{12}})\b", line)
    if not m:
        return (f"the remaining-work table end line has no `ledger <hash>`: paste the `{command} table` output "
                f"instead of a hand-written table")
    if since and unchanged is not None:  # the one end line: the current table, not the table above it
        return unchanged_problem(lines, i, m.group(1), since.group(1), current, command, rows_words, unchanged,
                                 settings)
    if m.group(1) != current:
        return f"the table end line's ledger {m.group(1)} is not the current {current}: run `{command} table` again and paste it"
    r = re.search(rf"(?<!\w)(?:{rows_words}) (\d+)\b", line)
    seen = rows_above(lines, i)
    if not r:
        return f"the table end line has no `rows N`: paste the `{command} table` output unchanged"
    if seen != int(r.group(1)):
        return (f"the table above the end line has {seen} rows and the end line says {r.group(1)}: paste the "
                f"`{command} table` output unchanged (a row added by hand is not in the ledger)")
    return None


# --- `table --if-changed`: the one end line and the earlier report's table ---------------------------------------
UNCHANGED = "unchanged since"
UNCHANGED_LINE = re.compile(r"(?<!\w)(?i:unchanged since) (\d{1,2}:\d{2})(?!\d)")
CELL_PIPE = re.compile(r"(?<!\\)\|")  # a cell's own `|` is written `\|` (cell)


def unchanged_problem(lines, i, found: str, since: str, current: str, command, rows_words, unchanged,
                      settings=None) -> str | None:
    """Why the one end line `lines[i]` (`<footer> · unchanged since HH:MM · rows N · ledger <hash>`) is not true, in
    this order: its hash is not the ledger's (B6), it has no `rows N` of at most 9 digits (B7), N is not the current
    table's row count (B8), a remaining-work table right above it has another row count or other rows than the
    current table (B18), no earlier report holds the table (B9), a row of that table differs from the current table
    (B10, compared_row), or HH:MM is not that report's time (B16)."""
    if found != current:
        return f"the table end line's ledger {found} is not the current {current}: run `{command} table` again and paste it"
    r = re.search(rf"(?<!\w)(?:{rows_words}) (\d{{1,9}})\b", lines[i])
    if not r:
        return f"the table end line has no `rows N`: paste the `{command} table` output unchanged"
    now_rows, earlier, reported = unchanged()
    if int(r.group(1)) != len(now_rows):
        return (f"the table end line says rows {r.group(1)} but the current table has {len(now_rows)} rows: run "
                f"`{command} table` again and paste it")
    above = table_right_above(lines, i, settings) if settings is not None else None
    if above is not None:  # a table pasted right above the line in this report is judged too
        seen = rows_above(lines, i)
        if seen != int(r.group(1)):
            return (f"the table above the end line has {seen} rows and the end line says {r.group(1)}: paste the "
                    f"`{command} table` output unchanged (a row added by hand is not in the ledger)")
        if above[0] != now_rows:
            return (f"the table above the end line differs from the current table: paste the `{command} table` "
                    f"output")
    if earlier is None:
        return (f"the table end line says unchanged since {since} but no earlier report of this session holds the "
                f"table: paste the `{command} table` output")
    if earlier != now_rows:
        return (f"the table end line says unchanged since {since} but a row differs from the current table: paste "
                f"the `{command} table` output")
    if clock(reported) != since.zfill(5):
        return (f"the table end line says unchanged since {since} but the earlier table was reported at "
                f"{clock(reported)}: paste the `{command} table` output")
    return None


def table_right_above(lines, i, settings) -> tuple | None:
    """(rows as compared, or None when they are not the ledger's nine columns,) of the remaining-work table
    (ledger_headers) right above line `i`, blank lines and the table's notice lines between; None without one."""
    tables = table_flags(lines)
    j = table_start(lines, i, tables)
    if j is None:
        return None
    k = j
    while k > 0 and tables[k - 1]:
        k -= 1
    block = [unquote(ln).strip() for ln in lines[k:j + 1]]
    if not ledger_headers("\n".join(block), settings)[1]:
        return None
    return (block_rows(block, settings),)


def end_marks(settings) -> dict:
    """The words of an end line's `rows N` and `ledger <hash>`: the plain ones and the user layer's labels."""
    return {w: sorted({w, settings.get("labels", {}).get(w, w)}) for w in ("rows", "ledger")}


def unchanged_ends(text, settings) -> list[int]:
    """Indexes of the end lines of `text` that are one end lines (`unchanged since HH:MM`)."""
    lines, ends = end_lines(text, settings["footers"], settings.get("hand-footers", ()), end_marks(settings)["ledger"])
    return [i for i in ends if UNCHANGED_LINE.search(lines[i])]


def pasted_table(text, settings) -> list[str] | None:
    """The lines (header to last row) of the last remaining-work table in `text` (ledger_headers, outside code fences)
    that has the ledger's end line right under it: an end line with `rows N` and `ledger <hash>`. None without one."""
    lines, headers = ledger_headers(text, settings)
    if not headers:
        return None
    marks = end_marks(settings)
    _, ends = end_lines(text, settings["footers"], settings.get("hand-footers", ()), marks["ledger"])
    rows_re = re.compile(rf"(?<!\w)(?:{'|'.join(re.escape(w) for w in marks['rows'])}) \d+\b")
    ledger_re = re.compile(rf"(?<!\w)(?:{'|'.join(re.escape(w) for w in marks['ledger'])}) [0-9a-f]{{12}}\b")
    tables = table_flags(lines)
    found = None
    for h in headers:
        k = h
        while k + 1 < len(lines) and tables[k + 1]:
            k += 1
        if any(e > k and table_start(lines, e, tables) == k and rows_re.search(lines[e]) and ledger_re.search(lines[e])
               for e in ends):
            found = [unquote(ln).strip() for ln in lines[h:k + 1]]
    return found


def table_rows(text, settings) -> list[tuple] | None:
    """The rows of pasted_table(text) as compared (compared_row), or None: no such table, no delimiter row under the
    header, or a line without the table's nine cells."""
    return block_rows(pasted_table(text, settings), settings)


def block_rows(block, settings) -> list[tuple] | None:
    """The rows of a table's lines (header, delimiter, rows) as compared, or None: no delimiter row under the header,
    or a line without the table's nine cells."""
    if block is None or len(block) < 2 or not is_delimiter(block[1]):
        return None
    cells = [split_cells(ln) for ln in block]
    if any(len(c) != len(DEFAULT_LABELS) for c in cells):
        return None
    return [compared_row(c, settings) for c in cells[2:]]


def split_cells(line: str) -> list[str]:
    text = line.strip()
    text = text[1:] if text.startswith("|") else text
    text = text[:-1] if text.endswith("|") and not text.endswith("\\|") else text
    return [c.strip() for c in CELL_PIPE.split(text)]


def compared_row(cells, settings) -> tuple:
    """A row as two tables are compared (D38): its lane, state, blocker, evidence and verdict cells (the number,
    started, eta and done-by cells left out), the verdict's `ok until HH:MM` without the time and its
    `<stale>: transcript still for N min` without the minutes, and an `<unjudged>: ...` cell cut at its `no meta N min
    after SubagentStart` minutes (the cell may be cut short at CELL_CHARS; the user layer's `label-ok-until`,
    `label-stale` and `label-unjudged` words too)."""
    kept = list(cells[1:6])
    labels = settings.get("labels", {})
    until, stale = re.escape(labels.get("ok-until", "ok until")), re.escape(labels.get("stale", "stale"))
    unjudged = re.escape(labels.get("unjudged", "unjudged"))
    kept[-1] = re.sub(rf"^({until}) \d{{1,2}}:\d{{2}}$", r"\1", kept[-1])
    kept[-1] = re.sub(rf"^({stale}: transcript still) for \d+ min$", r"\1", kept[-1])
    kept[-1] = re.sub(rf"^({unjudged}: .*\bno meta) \d.*$", r"\1", kept[-1])
    return tuple(kept)


def earlier_table(transcript, settings) -> tuple[list[tuple], float] | None:
    """(rows, record time) of the table the latest earlier report pasted (D36, D37, E1): the last MAIN_TAIL_BYTES of
    the main transcript, read once (a cut first line is no record), give the main assistant records (not user records,
    not sidechain records); the latest one whose text holds a remaining-work table with the ledger's end line
    (pasted_table) and no one end line (unchanged_ends) is that report. The text a stop judges holds a one end line, so
    it is never that report whether or not it is in the transcript yet. None when there is no such record, or when its
    table is not the ledger's nine columns (table_rows) or its time does not read: a table outside the window is never
    looked for."""
    if not transcript:
        return None
    texts = [(rec, text_of(content_of(rec))) for rec in tail_window(transcript, MAIN_TAIL_BYTES)[0]
             if rec.get("type") == "assistant" and rec.get("isSidechain") is not True]
    for rec, text in reversed(texts):
        if pasted_table(text, settings) is None or unchanged_ends(text, settings):
            continue
        rows, ts = table_rows(text, settings), parse_ts(rec.get("timestamp"))
        return (rows, ts) if rows is not None and ts is not None else None
    return None


# --- close lines: a ledger change a report writes on a line of its own (text_closes) ------------------------------
CLOSE_HEAD = "lane-close: "
CLOSE_VERBS = ("done", "pending", "add", "defer", "drop")
CLOSE_MAX = 20  # close lines read in one stop
STOP_TEXT = "stop-text"  # the `via` of an event a close line wrote
FULL_ID = "a close line names the full agent id exactly as the lane list shows it, not a name or a part of it"


BACKTICKS = re.compile(r"`+")


def span_flags(lines, fences) -> list:
    """flags[i] is True for a line between the first and the last line of a code span that runs over several lines:
    within one paragraph (lines that are not blank and not inside a code fence, `fences`), a run of backticks pairs
    with the next run of the same length after it (CommonMark's code span); a run with no such pair is plain text
    and the next run may open one."""
    flags = [False] * len(lines)
    i = 0
    while i < len(lines):
        j = i
        while j < len(lines) and lines[j].strip() and not fences[j]:
            j += 1
        runs = [(k, len(m.group())) for k in range(i, j) for m in BACKTICKS.finditer(lines[k])]
        a = 0
        while a < len(runs):
            b = next((b for b in range(a + 1, len(runs)) if runs[b][1] == runs[a][1]), None)
            if b is None:  # no pair: literal backticks
                a += 1
                continue
            for k in range(runs[a][0] + 1, runs[b][0]):
                flags[k] = True
            a = b + 1
        i = max(j, i + 1)
    return flags


def close_candidates(text) -> list:
    """[(line, whether it holds a backtick)] for each line of `text` (trailing spaces cut) that starts with CLOSE_HEAD
    and more once its blockquote marks are left out (so no leading space, list mark or table pipe), lies outside a
    code fence and is no quoted line. A line is inside a code fence when rules_layer.fence_flags says so over the
    unquoted lines (as end_lines reads) or over the lines as written: a quoted fence line inside a fence does not
    close it. A line between the first and the last line of a code span over several lines (span_flags) is inside
    code too."""
    if not isinstance(text, str):
        return []
    lines = [ln.rstrip() for ln in text.splitlines()]
    flags = sibling("rules_layer").fence_flags
    fences = [a or b for a, b in zip(flags([unquote(ln) for ln in lines]), flags(lines))]  # either reading: inside
    fences = [f or s for f, s in zip(fences, span_flags(lines, fences))]  # a code span over several lines (RA4)
    out = []
    for line, fenced in zip(lines, fences):
        plain = unquote(line)
        if not plain.startswith(CLOSE_HEAD) or not plain[len(CLOSE_HEAD):].strip():
            continue
        if fenced:  # inside a code block
            continue
        if QUOTE_LEAD.match(line):  # a quoted line: a returned lane's text quoted in the report
            continue
        out.append((line, "`" in line))
    return out


def close_lines(text):
    """The close lines of `text` in order: close_candidates without a backtick (a line naming a command in backticks
    is prose about the command, never the command)."""
    return [line for line, ticked in close_candidates(text) if not ticked]


def quote_fenced(text) -> list:
    """The lines close_candidates leaves out only because a code fence opened inside a quote and never closed there
    covers them: a line of `text` (trailing spaces cut) that starts with CLOSE_HEAD and more, holds no backtick and is
    no quoted line, inside a code fence by rules_layer.fence_flags over the unquoted lines but outside one over the
    lines as written. In Markdown a fence inside a quote ends where the quote ends, so such a line is outside any code
    block (CommonMark); it is still not read (close_candidates is not widened), and text_closes refuses it with the
    reason instead of leaving it out without a word. The two readings also disagree after a quoted fence line inside a
    code block. A line inside a code span over several lines (span_flags over the lines as written) is code and not
    given."""
    if not isinstance(text, str):
        return []
    lines = [ln.rstrip() for ln in text.splitlines()]
    flags = sibling("rules_layer").fence_flags
    written = flags(lines)
    spans = span_flags(lines, written)  # the reading as written: the merged one has no paragraph after the fence
    return [line for line, unquoted, fenced, spanned in zip(lines, flags([unquote(ln) for ln in lines]), written, spans)
            if unquoted and not fenced and not spanned and line.startswith(CLOSE_HEAD)
            and line[len(CLOSE_HEAD):].strip() and "`" not in line]


def parse_close(line):
    """(verb, what parse gives for the command's arguments) of a close line: the words after CLOSE_HEAD (shlex.split,
    POSIX rules, no comments) are the command's arguments. Raises Usage with the reason: a line that cannot be split
    into words, a verb other than CLOSE_VERBS, or the command's own usage error. The target of done and pending is
    the word as written (text_closes matches it with the lanes' agent ids)."""
    if not isinstance(line, str) or not line.startswith(CLOSE_HEAD):
        raise Usage("not a close line")
    try:
        words = shlex.split(line[len(CLOSE_HEAD):])
    except ValueError as exc:
        raise Usage(f"the line cannot be split into words ({exc})")
    if not words or words[0] not in CLOSE_VERBS:
        raise Usage(f"unknown verb {(words[0] if words else '')!r}; a close line is done, pending, add, defer or drop")
    return words[0], parse(words[0], words[1:])


def start_key(rec) -> str:
    """The key turn_facts gives a turn start record: its uuid, else `timestamp:sha1(text)[:12]`."""
    return rec.get("uuid") if isinstance(rec.get("uuid"), str) and rec["uuid"] else \
        f"{rec.get('timestamp')}:{hashlib.sha1(text_of(content_of(rec)).encode('utf-8')).hexdigest()[:12]}"


def find_turn_start(transcript, key) -> tuple:
    """(the records read, the index among them of the last turn start record (is_turn_start) whose key (start_key) is
    `key`, or -1). The main transcript is read from its end, a window four times larger each time, until the window
    holds that record or the whole file is read: a turn start record added after turn_facts read never moves it."""
    recs, size = [], MAIN_TAIL_BYTES
    while transcript:
        recs, whole = tail_window(transcript, size)
        at = max((i for i, r in enumerate(recs) if is_turn_start(r) and start_key(r) == key), default=-1)
        if at >= 0 or whole:
            return recs, at
        size *= 4
    return recs, -1


def earlier_turn_text(recs, at, last) -> bool:
    """True when `last` (the stop input's last message) is a text an earlier stop already read: the base is this
    turn's last lane block feedback (is_lane_feedback) after its start record recs[at], else that start record; no
    main-thread assistant record after the base holds text, and `last` is the text of the last main-thread
    assistant record before the base that holds text (strip compared). False when no such record is in `recs`."""
    if at < 0 or not isinstance(last, str):
        return False
    base = max([at] + [i for i in range(at + 1, len(recs)) if is_lane_feedback(recs[i])])  # the last lane block
    said = [text_of(content_of(r)).strip() if r.get("type") == "assistant" and r.get("isSidechain") is not True
            else "" for r in recs]
    before = [t for t in said[:base] if t]
    return not any(said[base + 1:]) and bool(before) and before[-1] == last.strip()


def wake_time(lane, start):
    """lane_activity's value (the latest of `started` and the prompt records' times, finite numbers only, or None) as
    far as it decides a wake after `start`, this turn's start time. A lane that did not start before `start` (or has
    no readable `started`) is never woken after it, so its transcript is not read and `started` alone is given. Else
    the transcript is read from its end: the last TAIL_BYTES first, then a window four times larger each time until
    one holds a prompt record, holds a record older than `start` (every record since `start` is then in it, so a
    window without a prompt record means no wake since), or is the whole file (a lane writes far past the tail
    after a wake). The window ends at the file's end, so its latest prompt record is the last one; the reading is
    bounded by what the lane wrote in this turn. An unreadable transcript gives `started` alone."""
    started = lane.get("started")
    times, path, size = [started], lane.get("transcript"), TAIL_BYTES
    readable = isinstance(started, (int, float)) and not isinstance(started, bool) and math.isfinite(started)
    if not readable or started >= start:  # started in this turn or unknown: never woken after it, nothing to read
        path = None
    while path is not None:
        recs, whole = tail_window(path, size)
        prompts = [parse_ts(rec.get("timestamp")) for rec in recs if is_prompt(rec)]
        if prompts or whole or any(t is not None and t < start for t in (parse_ts(r.get("timestamp")) for r in recs)):
            times += prompts
            break
        size *= 4
    known = [t for t in times if not isinstance(t, bool) and isinstance(t, (int, float)) and math.isfinite(t)]
    return max(known) if known else None


def close_target(line):
    """The lane or row a close line names: (True, the agent id word) for done and pending, (False, the row name) for
    add, defer and drop; None when the line does not parse (parse_close)."""
    try:
        verb, parsed = parse_close(line)
    except Usage:
        return None
    return verb in ("done", "pending"), parsed[0]


def skipped_target(line):
    """close_target of a line skipped as applied, under the same per-line guard as a line judged: an error of any kind
    while it is resolved (parse_row resolves a relative path from the working folder, which may be gone) leaves the
    line without a target (None), never fails the stop."""
    try:
        return close_target(line)
    except Exception:
        return None


def close_paths(line, cwd, parsed) -> tuple:
    """`parsed` (parse_row's value for the add or defer close line `line`) with its paths resolved as the command run
    in `cwd`, the stop input's working folder, resolves them: each busy blocker's --evidence and the last --files
    words, read again from the line's words (shlex, as parse_close splits) and joined to `cwd` after expanduser when
    relative. parse_row resolves them from the stop process's own folder; absolute and `~` paths come out the same."""
    name, blockers, files, eta = parsed
    args, raws, listed, i = shlex.split(line[len(CLOSE_HEAD):])[2:], [], [], 0
    while i < len(args):  # the arguments passed parse_row already: each option but --files has one value
        if args[i] == "--files":
            j = i + 1
            while j < len(args) and not args[j].startswith("--"):
                j += 1
            listed, i = args[i + 1:j], j
            continue
        if args[i] == "--blocker":
            raws.append(None)
        elif args[i] == "--evidence":
            raws[-1] = args[i + 1]
        i += 2
    blockers = [dict(b, evidence=os.path.abspath(os.path.join(cwd, os.path.expanduser(raw))))
                if b["kind"] == "busy" else b for b, raw in zip(blockers, raws)]
    files = [os.path.abspath(os.path.join(cwd, os.path.expanduser(f))) for f in listed] if files is not None else None
    return name, blockers, files, eta


def without_close_lines(turn) -> dict:
    """turn facts (turn_facts) whose `prose` leaves out each close line of the turn's texts (normalized), so a close
    line's own --evidence never answers the question check of a user blocker."""
    prose = turn["prose"]
    for line in sorted({ln for text in turn["texts"] for ln in close_lines(text)}, key=len, reverse=True):
        prose = prose.replace(normalize(line), " ")
    return dict(turn, prose=" ".join(prose.split()))


def close_one(ctx, line, start, seen) -> tuple:
    """One close line judged on the context before the stop wrote: ("refused", reason), ("woken", reason) for a done
    or pending line on a lane woken again after this turn's start `start` (a time, or None when it has none) and
    running, or ("ok", the event to write, what the notice says). `seen` holds the lanes and rows named by earlier
    lines of this stop and by the lines skipped as applied. The paths of add and defer resolve from the stop input's
    folder (close_paths); the wake of done and pending is read past the lane transcript's tail, back to this turn's
    start (wake_time)."""
    try:
        verb, parsed = parse_close(line)
    except Usage as exc:
        return "refused", str(exc)
    target = close_target(line)
    if target in seen:  # one line per lane or row, judged before any state check
        return "refused", "one close line per lane or row in a report"
    seen.add(target)
    if verb in ("add", "defer"):
        parsed = close_paths(line, ctx.cwd, parsed)  # relative paths from the session's folder, as the command there
        event, why, _ = row_check(ctx, verb, parsed)
        if event is None:
            return "refused", why
        said = f"{'added' if verb == 'add' else 'deferred'} {parsed[0]} ({', '.join(b['kind'] for b in parsed[1])})"
        return "ok", event, said + (f"; a target could not be judged: {why}" if why else "")
    if verb == "drop":
        event, why = drop_check(ctx, *parsed)
        return ("refused", why) if event is None else ("ok", event, f"dropped {parsed[0]}")
    word = parsed[0]
    lane = next((l for l in ctx.lanes if l["agent_id"] == word), None)  # the full agent id exactly, never find_lane
    if lane is None:
        return "refused", f"no lane named {word!r} in this session" if AGENT_ID.fullmatch(word) else FULL_ID
    if verb == "pending" and lane.get("held"):  # as cmd_pending: nothing to write and nothing to refuse
        return "woken", f"{word}: {LOOP_RUNS}"
    if start is None:  # (T3) without the turn's start time a later return cannot be told from one seen before
        return "refused", "this turn's start has no readable time in the transcript"
    activity = wake_time(lane, start)
    woken = lane["started"] is not None and activity is not None and lane["started"] < start <= activity
    stopped = verb == "done" and parsed[1] is not None  # done --stopped: stop_proof judges the wake itself
    if woken and lane["returned_at"] is not None and lane["returned_at"] >= activity:  # (T1) back after that wake
        return "refused", f"{word} returned after this turn started, so this report cannot have handled it"
    if woken and lane["returned_at"] is None and lane["state"] in (RUNNING, STALE) and not stopped:  # (T2) still on that wake
        return "woken", f"{word} was woken again after this turn started and is running; nothing was recorded for it"
    if verb == "done":
        event, why = done_check(lane, word, parsed[1], ctx)
        said = f"done {lane_label(lane)} ({word})" + (f" as stopped: {parsed[1]}" if parsed[1] is not None else "")
        return ("refused", why) if event is None else ("ok", event, said)
    event, why = pending_check(lane, word, parsed[1])
    return ("refused", why) if event is None else ("ok", event, f"pending {lane_label(lane)} ({word}): {parsed[1]}")


QUOTE_FENCE_WHY = ("it follows a code fence that was opened inside a quote and never closed"
                   ", or a quoted fence line inside a code block"  # the other cause of the two readings disagreeing
                   "; close that fence or move the line out of the block")


def text_closes(ctx) -> tuple:
    """(events written, block lines, notices) of the close lines in this turn's main text after its last lane block
    (ctx.turn["recent"], the last message included), read on `ctx`, the stop's context before it writes. Without a
    turn start record nothing is read (a notice says so). The last message is left out when an earlier stop read it
    already (earlier_turn_text: an earlier turn's text, or the text before this turn's last lane block); a notice
    says so when that text holds a close line. A line is read once per stop and once per turn (an event of this
    session with `via` STOP_TEXT, this `turn` and this `line`), at most CLOSE_MAX lines; a line skipped as applied
    still names its lane or row for one line per lane or row when it is in this stop's last text (the last text of
    ctx.turn["recent"] that is not blank, and none when the last message is left out), so a line of an earlier text
    never blocks a new text's line; a skipped line whose target cannot be resolved names nothing. Every line is judged
    on `ctx`, so no line sees another line's event. An applied line is appended with append_event and gives a notice;
    a refused line, one the ledger could not take (any error while writing), or one whose judgment raised, gives a
    block line `close line not applied (<its first 40 characters>): <why>`. A line the two fence readings disagree on
    (quote_fenced: a fence opened inside a quote and never closed, or a quoted fence line inside a code block) is not
    read: it gives a block line with QUOTE_FENCE_WHY, once per line text, outside the CLOSE_MAX count, without an
    event, and not for a line applied in this turn; without a turn start it gets the not-read notice."""
    texts = list(ctx.turn["recent"])
    if not any(close_candidates(text) or quote_fenced(text) for text in texts):
        return [], [], []
    key = ctx.turn["key"]
    if key is None:  # no turn start: a line read at an earlier stop could not be told from a new one
        said = ["lane check: close lines not read: this turn's start is not in the transcript"]
        return [], [], said if any(close_lines(text) or quote_fenced(text) for text in texts) else []  # backticks: none
    recs, at = find_turn_start(ctx.transcript, key)
    start = parse_ts(recs[at].get("timestamp")) if at >= 0 else None
    final = next((text for text in reversed(texts) if isinstance(text, str) and text.strip()), "")  # the last text
    said = []  # a last message left out as read before says so when it holds a close line: never silently
    if earlier_turn_text(recs, at, ctx.last_message):  # an earlier turn's text in the stop input is not read again
        said = ["lane check: close lines in the last message were not read again: an earlier stop already read that "
                "text (to write a close line again, change the text of the report)"] if close_lines(texts[-1]) else []
        texts = texts[:-1]
        final = ""  # this stop reads no last text: no skipped line names a target
    notices = said + (["lane check: a close line holding a backtick was not read"] if any(
        ticked for text in texts for _, ticked in close_candidates(text)) else [])
    applied = {ev.get("line") for ev, _ in ctx.events
               if ev["session"] == ctx.sid and ev.get("via") == STOP_TEXT and ev.get("turn") == key}
    lines, skipped = [], []
    for line in (ln for text in texts for ln in close_lines(text)):
        if line in lines:  # the last message may be in this turn's text twice
            continue
        if line in applied:  # applied at an earlier stop of this turn
            skipped.append(line)
            continue
        lines.append(line)
    written, blocks, seen = [], [], set()
    fenced = list(dict.fromkeys(ln for text in texts for ln in quote_fenced(text)))  # read nowhere: refused with why
    fenced = [line for line in fenced if line not in applied]  # a line applied in this turn is never refused again
    for line in fenced:
        rest = line[len(CLOSE_HEAD):]
        blocks.append(f"close line not applied ({rest if len(rest) <= 40 else rest[:40] + '…'}): {QUOTE_FENCE_WHY}")
    in_final = set(close_lines(final))
    named = [line for line in skipped if line in in_final]  # skipped lines of the stop's last text only
    seen.update(target for target in map(skipped_target, named) if target is not None)  # still one line per lane
    for line in lines[:CLOSE_MAX]:
        rest = line[len(CLOSE_HEAD):]
        paren = rest if len(rest) <= 40 else rest[:40] + "…"
        try:
            verdict = close_one(ctx, line, start, seen)
        except Exception as exc:  # an error judging one line blocks that line, never passes the whole stop
            verdict = ("refused", f"the line could not be judged ({exc})")
        if verdict[0] == "refused":
            blocks.append(f"close line not applied ({paren}): {verdict[1]}")
        elif verdict[0] == "woken":
            notices.append(f"lane check: close line not applied ({paren}): {verdict[1]}")
        else:
            event = dict(verdict[1], via=STOP_TEXT, turn=key, line=line, session=ctx.sid, ts=ctx.now)
            try:
                append_event(ctx.ledger, event)
            except Exception as exc:  # any error writing one line blocks that line, never passes the whole stop
                blocks.append(f"close line not applied ({paren}): the ledger could not be written ({exc})")
                continue
            written.append(event)
            notices.append(f"lane check: recorded from the report: {verdict[2]}")
    if len(lines) > CLOSE_MAX:
        blocks.append(f"close lines past {CLOSE_MAX} in this report were not read")
    return written, blocks, notices


# --- the idle check: a background run with no running lane and no waiting row (idle_problem) -----------------------
IDLE_NAME = "main idle"
IDLE_KINDS = ("shell", "teammate", "subagent")  # the background_tasks types the idle check knows
IDLE_OFF = ("lane check: idle: off for this repository (## project-off lane-idle); the end of a turn is not blocked for "
            "a background run with no lane and no waiting row")
IDLE_STOPPED = ("; when the user told you to stop or the turn waits for an answer, start no lane and only record the "
                "waiting row with --blocker user")


def idle_word(value) -> str:
    """A text of a background_tasks entry as the idle check shows it: each run of whitespace (newlines and tabs too)
    one space, then its first 40 characters; empty for anything but a text."""
    if not isinstance(value, str):
        return ""
    value = " ".join(value.split())  # one line: a heredoc or a loop never splits a block line
    return value[:40]


def teammate_alive(ctx, lane) -> bool:
    """A teammate lane shows it is alive when the stop input lists exactly one running teammate entry whose description
    is the lane's meta description and no other teammate lane of this session has that description. An entry's id
    changes at each wake and is not used; a signal that cannot tell lanes apart counts for none of them."""
    tasks = ctx.background_tasks if isinstance(ctx.background_tasks, list) else []
    entries = [t for t in tasks if isinstance(t, dict) and t.get("type") == "teammate" and t.get("status") == "running"
               and t.get("description") == lane["description"]]
    lanes = [l for l in ctx.lanes if l["teammate"] and l["description"] == lane["description"]]
    return (isinstance(lane["description"], str)
            and len(entries) == 1  # one running entry with that description
            and len(lanes) == 1)  # and one teammate lane with it


def stale_at_work(ctx, lane) -> bool:
    """A lane gone stale from running that still counts as running: not one marked with `lanes pending`; a teammate
    while it shows it is alive (the caller checks), any other lane while its transcript, else its meta, changed within
    stale-minutes of ctx.now (neither readable: no)."""
    if lane["state"] != STALE:
        return False
    if lane.get("pending"):  # stale from `lanes pending`: a wait marked, not a lane at work
        return False
    if lane["teammate"]:
        return True
    path = lane["transcript"]
    changed = (mtime(path) or mtime(path.with_name(f"agent-{lane['agent_id']}.meta.json"))) if path is not None else None
    return changed is not None and ctx.now - changed <= ctx.settings["stale-minutes"] * 60


def running_lanes(ctx, stale=False) -> list:
    """The lanes of this session that are running: (2) a lane whose state is running, a teammate only while it shows
    it is alive (teammate_alive); (3) with `stale`, a lane gone stale from running that is still at work
    (stale_at_work); (4) a lane whose SubagentStart marker is inside START_GRACE and has no meta yet. A lane adopted
    from another session's folder (other_session) is never counted. A background_tasks entry of type subagent is no
    running lane: a lane that returned may stay listed as running."""
    out = []
    for lane in ctx.lanes:
        if lane.get("other_session"):  # adopted from another session's folder
            continue
        if lane["teammate"] and not teammate_alive(ctx, lane):  # a teammate counts only with its running entry
            continue
        counted = lane["state"] == RUNNING  # (2)
        counted = counted or (lane["state"] == UNJUDGED and lane["reason"] == "starting")  # (4)
        counted = counted or (stale and stale_at_work(ctx, lane))  # (3)
        if counted:
            out.append(lane)
    return out


def waiting_records(ctx) -> list:
    """The names of what this session's ledger says waits: a waiting row (not bound to a lane) that holds (ok), or one
    that could not be judged for a reason that ends (the start markers cannot be read, or a lane is inside its start
    grace with no meta yet), and a lane marked pending that is not stale. A row unjudged for a reason with no end (a
    marker past its grace, a meta that cannot be read) is no record, and neither is a lane that rests in a running loop
    (`held`): the loop's other lane counts in running_lanes, or nothing does. So a row that holds only through such a
    lane counts only while that other lane is in running_lanes: here the lane is judged as returned without it."""
    ending = ctx.markers_unreadable or any(l["state"] == UNJUDGED and l["reason"] == "starting" for l in ctx.lanes)
    counted = (OK, UNJUDGED) if ending else (OK,)  # an unjudged row counts only while its reason can end
    running = {l["agent_id"] for l in running_lanes(ctx)}
    alone = [l for l in ctx.lanes if l.get("held") and ctx.mates[l["agent_id"]]["agent_id"] not in running]
    try:
        for lane in alone:
            lane["state"] = RETURNED
        rows = [name for name, row in ctx.waiting.items() if judge_row(ctx, row)[0] in counted]
    finally:
        for lane in alone:
            lane["state"] = PENDING
    pending = [lane_label(l) for l in ctx.lanes if l["state"] == PENDING and not l.get("held")]
    return rows + pending


def shared_mates(ctx) -> list:
    """The running teammate lanes left out because the stop input cannot tell them apart (teammate_alive false and
    their description shared by another teammate lane or by two running teammate entries), by agent id, three at
    most. A teammate with no running entry at all is not one of them."""
    tasks = ctx.background_tasks if isinstance(ctx.background_tasks, list) else []
    entries = [t for t in tasks if isinstance(t, dict) and t.get("type") == "teammate" and t.get("status") == "running"]
    out = []
    for lane in ctx.lanes:
        if not lane["teammate"] or lane["state"] != RUNNING or teammate_alive(ctx, lane):
            continue
        same = [l for l in ctx.lanes if l["teammate"] and l["description"] == lane["description"]]
        listed = [t for t in entries if t.get("description") == lane["description"]]
        if len(same) > 1 or len(listed) > 1:  # shared: one running entry cannot tell which lane it is
            out.append(lane)
    return sorted(out, key=lambda l: l["agent_id"])[:3]


def idle_runs(runs) -> str:
    """The runs a block line names: `background run <id> (<command>) is`, or up to three of them and `and N more` with
    `are`. The command is the entry's command, else its description, else `?`."""
    shown = runs[:3]  # three at most
    names = []
    for task in shown:
        what = idle_word(task.get("command")) or idle_word(task.get("description"))
        names.append(f"{idle_word(task.get('id')) or '?'} ({what or '?'})")
    if len(runs) == 1:
        return f"background run {names[0]} is"
    more = f" and {len(runs) - len(shown)} more" if len(runs) > len(shown) else ""
    return f"background runs {', '.join(names)}{more} are"


def idle_problem(ctx):
    """(the block line or None, notices) of the idle check on `ctx`, the stop's context after its close lines. A run is
    a background_tasks entry with type shell and status running. With a run, no running lane (running_lanes with
    stale) and no waiting record (waiting_records), the block line names the runs and the ways out; when lanes gone
    stale alone let it pass, a notice says so. A running entry of a type the check does not know gives a notice per
    type, only at a stop with a run (where the check judged). The block line also says what a turn the user stopped or
    that waits for an answer records (IDLE_STOPPED), and names the teammate lanes shared_mates leaves out with the lane
    row that waits for one. No list: (None, [])."""
    if not isinstance(ctx.background_tasks, list):
        return None, []
    tasks = [t for t in ctx.background_tasks if isinstance(t, dict)]
    runs = [t for t in tasks if t.get("type") == "shell" and t.get("status") == "running"]
    kinds = dict.fromkeys(idle_word(t.get("type")) or "?" for t in tasks
                          if t.get("status") == "running" and t.get("type") not in IDLE_KINDS)
    notices = [f"lane check: idle: background task type {kind} not judged" for kind in kinds]
    if not runs:  # nothing runs in the background: nothing waits idle
        return None, []
    if waiting_records(ctx):
        return None, notices
    lanes = running_lanes(ctx, stale=True)
    if lanes and not running_lanes(ctx):  # lanes gone stale alone let it pass
        why = f"record changed within {ctx.settings['stale-minutes']} min"  # only the condition seen is named
        mates = any(l["teammate"] for l in lanes)
        why = f"a teammate while its running entry is listed, any other lane while its {why}" if mates else why
        notices.append(f"lane check: idle: {len(lanes)} stale lane(s) counted as running ({why}): "
                       f"{', '.join(lane_label(l) for l in lanes)}")
    if lanes:
        return None, notices
    cmd = lanes_command(ctx.home)
    # `pending` writes nothing for a lane that rests in a loop, so it is no way out beside one
    wait = "" if any(l.get("held") for l in ctx.lanes) else \
        f"; a lane that waits for it: `{cmd} pending <agent id> --note \"<why>\"`"
    line = (f"main idle: {idle_runs(runs)} running, no lane is running, and the ledger has no waiting row; dispatch a "
            f"lane for work that does not need its result, or record what waits for it: `{cmd} add <name> --blocker "
            f"<kind> --evidence <...>` (a row that waits for the run: `{cmd} add <name> --blocker run --evidence <run "
            f"id>`{wait}); where "
            f"the command cannot run, write `lane-close: ` and the same arguments on a line of its own")
    line += IDLE_STOPPED
    mates = shared_mates(ctx)
    names = ", ".join(f"{idle_word(lane_label(l))} ({idle_word(l['agent_id'])})" for l in mates)
    if mates:  # running teammates no entry tells apart: named, with the row that waits for one
        line += (f"; teammate lane(s) {names} not counted: the description is shared, so a running entry cannot tell "
                 f"them apart (to wait for one: `{cmd} add <name> --blocker lane --evidence <agent id>`)")
    return line, notices


# --- the stop --------------------------------------------------------------------------------------------
def in_user_layer(top, home, cite):
    """True when the repository path of `cite` (a "rule" cite of rules_layer.rule_cites) under the git toplevel `top`
    passes the user layer folder `home`/.claude on its way, judged by identity (st_dev and st_ino), not by name: every
    folder of the path as written is compared, and each link met is walked again as its target with the rest of the
    path, so another case of the name, a link to the folder and a link that passes through it and leaves again are
    caught. True too when it cannot be compared (no user layer folder, a missing part, a link loop, a path the system
    refuses): such a file is read only as a ~/ cite, under the closed list and the link rule of the user layer."""
    try:
        want = Path(home, ".claude").stat()
        todo = [Path(top) / cite["path"]]
        while todo:
            path = todo.pop()
            here = Path(path.anchor)
            parts = path.parts[1:]
            for i, part in enumerate(parts, 1):
                here = here / part
                got = here.stat()
                if (got.st_dev, got.st_ino) == (want.st_dev, want.st_ino):  # the same folder, however it is spelled
                    return True
                if here.is_symlink():
                    todo.append(Path(here.parent, os.readlink(here), *parts[i:]))  # a link met on the way: its target and the rest of the path are walked the same way
                    break  # the rest of this path is walked behind the link
    except (OSError, RuntimeError, ValueError):
        return True  # no folder to compare with, a link loop or a path the system refuses: not read
    return False


def cite_notices(last, cwd, home):
    """The cite notice lines of a stop ([] when there are none): each rules file line the last message `last` cites
    as path.md:line outside code fences (rules_layer.rule_cites, the rules files of the premise check with the
    `rule-files` of the user and project layers' `## premise`) whose whole line, spaces around it dropped, the
    message does not hold anywhere. It reads the first 100 cites (read_cite: a line it cannot read gives no notice)
    and stops at three notices; past 100 cites one notice says the rest was not read. A text with no path.md:line
    reads no file. A repository path is read under the git toplevel only (git_layers and the project layer file the
    settings read, the main worktree's in a linked worktree): outside git, or when ~/.claude lies on its way by
    identity, links followed, or the way cannot be compared (in_user_layer), it is not read. Never raises: an error
    anywhere is the one notice `lane check: cite: not judged (<error name>)`, with the error's name and message once
    on stderr."""
    out = []
    try:
        rl = sibling("rules_layer")
        if not rl.RULE_CITE.search(last):  # a text without path.md:line reads no file
            return []
        top, main_tree = rl.git_layers(Path(cwd))  # the same toplevel and main worktree the settings read of this stop use
        layer, _ = rl.premise(rl.user_file(home)[0], rl.project_file(top, main_tree)[0] if top else None)
        cites = rl.rule_cites(last, layer["rule-files"])
        for cite in cites[:100]:  # a stop reads at most 100 cites
            if cite["kind"] == "rule" and (top is None or in_user_layer(top, home, cite)):  # no git toplevel or a user layer path is not read as a repository file
                continue
            got, _ = rl.read_cite(top, home, cite)
            if got is not None:
                line = got["line"]
                if line.strip() not in last:
                    out.append(f"lane check: cite: {cite['cite']} "
                               "is cited without its whole line in this message; the whole line, what it protects and what this action touches should be shown")
            if len(out) >= 3:  # three notices are enough, read no more
                break
        if len(cites) > 100 and len(out) < 3:  # tell that the rest was not read
            out.append("lane check: cite: more than 100 citations in this message; only the first 100 were checked")
        return out
    except Exception as exc:  # a warning check must not break the stop
        try:  # the name and the message, once, where the stop's error output goes
            print(f"lane_ledger: cite notice not judged ({type(exc).__name__}: {str(exc)!a})", file=sys.stderr)
        except Exception:  # an error output that cannot be written leaves the notice and the stop as they are
            pass
        return [f"lane check: cite: not judged ({type(exc).__name__})"]


def head_form(head: str) -> str:
    """`head` as a block shows it: as it is when it has return_head's form (at most HEAD_LINES + 1 lines, each behind
    `| `, at most HEAD_CHARS + 1 characters after the marks, no control, format, surrogate or line separator character
    but the tab), else return_head of it, so a record written by another hand never puts an unquoted line in a block."""
    lines = head.split("\n")
    plain = all(c == "\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Zl", "Zp") for c in head.replace("\n", ""))
    if plain and len(lines) <= HEAD_LINES + 1 and all(line.startswith("| ") for line in lines) \
            and sum(len(line) - 2 for line in lines) <= HEAD_CHARS + 1:
        return head
    return return_head(head)


def shown_head(ev):
    """The head a block shows for return record `ev` (head_form), or None only when the head is missing or not a text.
    A text head is shown whatever it holds (an empty reply gives an empty quote): what it says is not read. The one
    classification the stop, `check` and the table use (lane_returns)."""
    head = ev.get("head")
    return head_form(head) if isinstance(head, str) else None


def lane_returns(ctx, lane) -> tuple:
    """(whether the lane's return now has a record, its records not handled that have a head to show, those that have
    none) for a lane of unhandled: return_records split by shown_head, for the stop (return_items), `check` and the
    table."""
    left, current = return_records(ctx, lane)
    return current, [ev for ev in left if shown_head(ev) is not None], [ev for ev in left if shown_head(ev) is None]


def unread_line(lane, ev) -> str:
    return (f"lane check: lane {one_line(lane_label(lane))}: return {ev['id']} has no readable text, so it was not "
            "shown")


def return_items(ctx, lanes, cmd) -> tuple:
    """The returned-lane part of a stop's block for `lanes` (unhandled at the stop): ([(unresolved name, block item)],
    [ids of the return records whose heads the items show], [ids of the records without a readable head], [the notice
    line of each]). A lane whose return now has no record (return_records) gets the item it always had. A lane with
    records not handled gets `returned lane <name> (<agent id>): N return(s) not shown yet; ` SHOWN_SENTENCE; the
    HEAD_RETURNS oldest readable records of all lanes each add `return <id>` (and ` · full text: <saved path>`) and the
    head (head_form) under their lane's item, then MASKED_LINE when the record's `masked` is an int above 0 and
    MASK_FAILED_LINE when its `save_note` is MASK_FAILED, and one line `the other N return(s) are shown at the next
    stop` ends the last such item when more are left; the records of a stopped loop's lanes come first, so its one block
    shows them. An item whose settle command is known to do more than mark the lane (settle_words) names that command
    on a line of its own. A record with no head to show (shown_head) never blocks: it gives the line unread_line,
    `lane check: lane <name>: return <id> has no readable text, so it was not shown`. Names pass through one_line."""
    per_lane, readable_all, unread, unread_lines = [], [], [], []
    for lane in lanes:
        current, readable, nothing = lane_returns(ctx, lane)
        if not current:
            per_lane.append((lane, None))
            continue
        unread += [ev["id"] for ev in nothing]
        unread_lines += [unread_line(lane, ev) for ev in nothing]
        if readable:
            per_lane.append((lane, readable))
            readable_all += readable
    order = sorted(readable_all, key=lambda ev: (ev["agent_id"] not in ctx.stopped, float(ev["ts"])))
    shown = [ev["id"] for ev in order[:HEAD_RETURNS]]
    items = []
    for lane, readable in per_lane:
        aid = lane["agent_id"]
        way = settle_words(ctx, lane) if readable is None or any(ev["id"] in shown for ev in readable) else ""
        way = f"\n  handle it: `{cmd} {way}`" if way and (aid in ctx.mates or " --verdict " in way) else ""
        if readable is None:
            items.append((lane_label(lane), f"returned lane {lane_label(lane)} ({aid}): not handled (`{cmd} done {aid}` "
                                            f"after handling it; `{cmd} pending {aid} --note \"<why>\"` when the lane "
                                            f"will be woken again){way}"))
            continue
        name = one_line(lane_label(lane))
        text = f"returned lane {name} ({aid}): {len(readable)} return(s) not shown yet; {SHOWN_SENTENCE}"
        for ev in readable:
            if ev["id"] in shown:
                saved = ev.get("saved")
                text += f"\n  return {ev['id']}" + (f" · full text: {one_line(saved)}" if isinstance(saved, str) else "")
                text += "".join(f"\n  {line}" for line in shown_head(ev).split("\n"))
                masked = ev.get("masked")
                if isinstance(masked, int) and not isinstance(masked, bool) and masked > 0:
                    text += "\n  " + MASKED_LINE.format(n=masked)
                if ev.get("save_note") == MASK_FAILED:
                    text += "\n  " + MASK_FAILED_LINE
        items.append((name, text + way))
    rest = len(readable_all) - len(shown)
    if rest:
        last = max(i for i, (_, readable) in enumerate(per_lane) if readable)
        items[last] = (items[last][0], items[last][1] + f"\n  the other {rest} return(s) are shown at the next stop")
    return items, shown, unread, unread_lines


def returned_notice(ctx, lanes, cmd) -> str | None:
    """The one line of a stop whose only problem is the returns of `lanes` (unhandled at the stop): each lane's name
    (one_line) and the command that handles its return (settle_words), for the first NOTICE_LANES lanes, then how many
    more `lanes check` names; never a word of a return. None without lanes."""
    named = ", ".join(f"{one_line(lane_label(lane))} (`lanes {settle_words(ctx, lane)}`)"
                      for lane in lanes[:NOTICE_LANES])
    named += f" and {len(lanes) - NOTICE_LANES} more (`lanes check`)" if len(lanes) > NOTICE_LANES else ""
    return (f"[devenv] lane check: {len(lanes)} finished lane(s) whose return was neither shown nor marked handled (no "
            f"block): {named}; `lanes` is `{cmd}`") if lanes else None


def stop_verdict(data: dict, *, root, home, settings=None, now=None, since=None) -> dict:
    """The lane part of a main-session Stop. Returns {"active", "block": [lines], "reason": text or None, "notices":
    [lines], "hash", "unresolved": [row and lane names, `main idle`, `table end line`], "turn": this turn's start
    record id or None}. The table end line and the remaining-work table judged are the latest ones in this turn's main text (the
    last message included) written after the turn's last lane block, or anywhere in the turn when it had none, so a
    table pasted after a blocked one, another column name, a code block or a report without the table clears it;
    both table problems are named when both hold. Inactive (nothing read beyond the signals and the cite notice, nothing written) for a
    subagent stop, `off`, a repository the user layer's `## project-off` lists with `lane-check`, or when none of
    these holds: a SubagentStart marker of this session, a meta of a main-thread lane, a ledger event of this
    session, a table end line or a close line in the last message. A stop inactive for that last reason still
    returns the cite notice (cite_notices), which reads the last message and the rules files it cites and writes
    nothing. `since` (the previous stop's time) picks the
    drops to show. Close lines (text_closes) are written first: the rows and returns are judged on the ledger with
    their events (added to the events read, never read again), the table end line on the ledger as it was before
    (the hash a table pasted in this turn can carry), and "hash" is the ledger's hash after them; their blocks come
    first, with `close line` first in "unresolved". The idle check (idle_problem) is judged on the context after the
    close lines too; its block line comes after the returns and before the table end line, and `lane-idle` in
    `## project-off` turns it into one notice where it would have blocked. The texts returned ("block", "notices",
    "reason", "unresolved") pass through writable. "codes" has the fixed reason code (usage_log.REASONS) of each kind
    of problem in "block", never a name the user gave. "returned" is the line (returned_notice) the stop shows in place
    of the block when `returned-lane` is the only code and the evidence check does not block. Raises on unexpected
    input; the caller keeps its own output."""
    out = {"active": False, "block": [], "reason": None, "notices": [], "hash": None, "unresolved": [], "turn": None,
           "shown": [], "unread": [], "ledger": None, "codes": [], "returned": None}
    path = str(data.get("transcript_path") or "")
    if data.get("agent_id") or re.search(r"/subagents/agent-[^/]+\.jsonl$", path.replace("\\", "/")):
        return out
    sid = data.get("session_id")
    cwd = data.get("cwd")
    if not isinstance(sid, str) or not SESSION_ID.fullmatch(sid) or not path or not isinstance(cwd, str):
        return out
    if settings is None:
        settings = load_settings(cwd, home)[0]
    if settings["off"]:
        return out
    rl = sibling("rules_layer")
    if "lane-check" in rl.project_off_here(rl.user_file(home)[0], cwd)[0]:  # `## project-off`, user layer only
        out["notices"] = ["[devenv] project-off: lane-check off for this repository (`## project-off` in "
                          "~/.claude/devenv.local.md); the lane check does not judge this stop"]
        return out  # inactive, but never silent: the stop hook shows the notice every stop
    idle_off = "lane-idle" in rl.project_off_here(rl.user_file(home)[0], cwd)[0]
    now = time.time() if now is None else now
    last = data.get("last_assistant_message") if isinstance(data.get("last_assistant_message"), str) else ""
    cite_notes = cite_notices(last, cwd, home)
    transcript = Path(path)
    session_dir = transcript.with_suffix("") / "subagents"
    damaged = []
    events = read_events(ledger_file(root, project_key(cwd)), damaged)
    mine = any(ev["session"] == sid and ev["op"] not in UNHASHED for ev, _ in events)  # records alone: no signal
    lane_meta = False
    if session_dir.is_dir():
        for meta_path in session_dir.glob("agent-*.meta.json"):
            try:
                meta = json.loads(sibling("devenv_state").regular_text(meta_path))  # a FIFO raises OSError
            except (OSError, ValueError, UnicodeDecodeError):
                lane_meta = True
                break
            if not (isinstance(meta, dict) and meta.get("parentAgentId")):
                lane_meta = True
                break
    footer_seen = bool(end_lines(last, settings["footers"], settings.get("hand-footers", ()),
                                 end_marks(settings)["ledger"])[1]
                       or ledger_headers(last, settings)[1])  # an end line, or a remaining-work table, turns it on
    close_seen = bool(close_lines(last))  # a close line in the last message turns it on too
    marker_errors = []
    if not (read_markers(root, sid, marker_errors) or marker_errors or lane_meta or mine or footer_seen or close_seen
            or damaged):
        out["notices"] = writable(cite_notes)  # inactive, but a cite notice still shows
        return out
    ctx = Context(sid, cwd=cwd, root=root, home=home, settings=settings, now=now, session_dir=session_dir,
                  transcript=transcript, at_stop=True, background_tasks=data.get("background_tasks"),
                  last_message=last, events=events, damaged=damaged)
    current = ledger_hash(events, sid)  # before the close lines: the hash a table pasted in this turn can carry
    ctx._turn = without_close_lines(ctx.turn)  # a close line's own --evidence is no question asked in the report
    written, close_block, close_notices = text_closes(ctx)
    added = [json.dumps(ev, ensure_ascii=False, separators=(",", ":")).encode("utf-8") for ev in written]  # as written
    grown = events + [(json.loads(raw), raw) for raw in added]  # the ledger after them, never read again
    after = Context(sid, cwd=cwd, root=root, home=home, settings=settings, now=now, session_dir=session_dir,
                    transcript=transcript, at_stop=True, background_tasks=data.get("background_tasks"),
                    last_message=last, events=grown, damaged=list(damaged)) if written else ctx
    after._turn = ctx._turn  # this turn's text is read once
    found = evaluate(after)
    cmd = lanes_command(home)
    block = close_block + [f"waiting row {name}: {why}" for name, why in found["invalid"]]
    items, shown, unread, unread_lines = return_items(after, found["unhandled"], cmd)
    # a stopped loop whose head did not fit in this block is told of all the same; that return itself stays not shown
    told = [STOP_TOLD + ev["id"] for lane in found["unhandled"] if lane["agent_id"] in after.stopped
            for ev in return_records(after, lane)[0] if ev["id"] not in shown + unread]
    block += [text for _, text in items]
    unresolved = (["close line"] if close_block else []) + [name for name, _ in found["invalid"]] + \
        [label for label, _ in items]
    codes = [code for code, there in (("close-line", close_block), ("waiting-row", found["invalid"]),
                                      ("returned-lane", items)) if there]
    idle_line, idle_notices = idle_problem(after)  # after the close lines: a row or a pending they wrote is a record
    if idle_off:  # `## project-off` lane-idle: never blocks, and says so only where it would have
        idle_notices = []  # the other idle notices stay out too
        idle_notices += [IDLE_OFF] if idle_line else []
        idle_line = None
    if idle_line:
        block.append(idle_line)
        unresolved.append(IDLE_NAME)
        codes.append("main-idle")
    hand = settings.get("hand-footers", ())
    since_block = ctx.turn["recent"]  # a block's way out (another table, no table) is judged after that block
    marks = end_marks(settings)
    with_ends = [text for text in since_block if end_lines(text, settings["footers"], hand, marks["ledger"])[1]]

    def compared():  # the one end line's facts, read only when the judged text holds one
        plain = Context(sid, cwd=cwd, root=root, home=home, settings=settings, now=now, session_dir=session_dir,
                        transcript=transcript, events=events, damaged=list(damaged))  # the command's context (E2)
        earlier = earlier_table(transcript, settings)
        return (table_rows(render_table(plain), settings) or [], earlier[0] if earlier else None,
                earlier[1] if earlier else None)

    problems = [footer_problem(with_ends[-1], current, settings["footers"], hand, cmd, marks, compared, settings)
                if with_ends else None]
    with_tables = [text for text in since_block if ledger_headers(text, settings)[1]]
    problems.append(hand_table_problem(with_tables[-1], settings, cmd) if with_tables else None)
    problems = [p for p in problems if p]  # both, so a hand table is named even when an end line is wrong too
    if problems:
        block += problems
        unresolved.append("table end line")
        codes.append("table-end-line")
    notices = found["notices"] + close_notices + idle_notices
    if since is not None:
        notices += [f"lane dropped: {ev.get('name')} ({ev.get('note') or 'no note'})"
                    for ev in after.folded["drops"] if float(ev["ts"]) > since]
        notices += [f"lane closed as stopped: {ev.get('name')} ({ev.get('agent_id')}): {ev.get('note') or 'no note'}"
                    for ev in after.folded["stops"] if float(ev["ts"]) > since]
        notices += [baseline_text(ev) for ev in after.folded["baselines"] if float(ev["ts"]) > since]
    if not block:  # an unreadable return blocks nothing: its line is a notice (V5); with a block it rides in it
        notices += unread_lines
    notices += cite_notes  # the cite notice comes last
    out.update(active=True, block=block, notices=notices, hash=ledger_hash(grown, sid), unresolved=unresolved,
               turn=ctx.turn["key"], shown=shown + told, unread=unread, ledger=str(ctx.ledger), codes=codes)
    if block:
        out["reason"] = (f"[devenv] lane check: {len(block)} problem(s) before this turn can end:\n"
                         + "\n".join(f"- {line}" for line in block) + "\n"
                         + "".join(f"{line}\n" for line in unread_lines) + ways_out(cmd)
                         + (f"\n{RECORD_WAY}" if shown else ""))  # a block that shows a recorded return
    out["returned"] = writable(returned_notice(after, found["unhandled"], cmd))
    out.update({key: writable(out[key]) for key in ("block", "notices", "reason", "unresolved")})  # any text prints
    return out


def writable(value):
    """`value` (a text or a list of texts; anything else as it is) with each character UTF-8 cannot write (a lone
    surrogate a stop input or a report can carry) as `?`: the hook prints the lane check's texts as UTF-8, and a text
    it cannot print would end the hook and pass the stop. The judgment is not changed."""
    if isinstance(value, list):
        return [writable(v) for v in value]
    return value.encode("utf-8", "replace").decode("utf-8") if isinstance(value, str) else value


# --- the table -------------------------------------------------------------------------------------------
DEFAULT_LABELS = {"number": "#", "lane": "lane", "state": "state", "blocker": "blocker", "evidence": "evidence",
                  "verdict": "verdict", "started": "started", "eta": "eta", "done-by": "done by"}
CELL_CHARS = 80


def cell(text) -> str:
    text = " ".join(str(text).split()).replace("|", "\\|")
    return text if len(text) <= CELL_CHARS else text[:CELL_CHARS - 1] + "…"


def verdict_text(status, why, until, labels=None) -> str:
    """The verdict cell; `labels` (`## lane-ledger` `label-<value>`) may rename ok, ok-until, unjudged, no-blocker."""
    say_ = (labels or {}).get
    if status == OK:
        return f"{say_('ok-until', 'ok until')} {clock(until)}" if until is not None else say_("ok", "ok")
    if status == UNJUDGED:
        return f"{say_('unjudged', 'unjudged')}: {why}"
    return f"{say_('no-blocker', 'NO BLOCKER')}: {why}"


def render_table(ctx) -> str:
    """The remaining-work table: one row per open lane (its agent id) and per waiting row, then the notices, the
    other sessions' count, and the end line with the ledger hash."""
    labels = dict(DEFAULT_LABELS, **ctx.settings["labels"])
    lines = ["| " + " | ".join(labels[c] for c in DEFAULT_LABELS) + " |", "|" + "---|" * len(DEFAULT_LABELS)]
    left = unhandled(ctx)
    by_lane = {lane["agent_id"]: name for name, lane in ctx.bound.items()}
    remaining, n, unknown = [0.0], 0, False  # unknown: an open row without an eta
    for lane in sorted(ctx.lanes, key=lambda l: l["started"] or 0.0):
        if lane["state"] == UNJUDGED or (lane["state"] == RETURNED and lane not in left):
            continue
        name = by_lane.get(lane["agent_id"])
        eta = ctx.rows[name]["eta"] if name else None
        label = name or lane_label(lane)
        started = clock(lane["started"]) if lane["started"] else "-"
        done_by = "-"
        state = labels.get(lane["state"], lane["state"])
        if lane["state"] == RETURNED:
            verdict = f"{labels.get('not-done', 'NOT DONE')}: lanes done {lane['agent_id']} or pending"
            current, readable, _ = lane_returns(ctx, lane)  # `left` above is the lanes not handled: kept as it is
            if current and not readable:  # only records with no head (V5): the stop never blocks on them
                continue
            if current:  # its returns with a record: the ones the stop shows and has not shown yet
                state += f" ({len(readable)} not shown)"
        else:
            verdict = f"{labels.get('stale', 'stale')}: {lane['reason']}" if lane["state"] == STALE else "-"
            if eta is not None and lane["started"]:
                end = lane["started"] + eta * 60
                done_by = clock(end)
                remaining.append(max(0.0, end - ctx.now))
            else:
                unknown = True
        n += 1
        lines.append("| " + " | ".join(cell(x) for x in (n, label, state, "-",
                                                           lane["agent_id"], verdict,
                                                           started, f"{eta} min" if eta is not None else "-",
                                                           done_by)) + " |")
    for name, row in ctx.waiting.items():
        blockers = row.get("blockers") or []
        kinds = ", ".join(b.get("kind", "?") for b in blockers) or "none"
        evidence = "; ".join(
            (b.get("evidence") or "-") + (f" needs {b['needs']}" if b.get("needs") else "")
            + (f" files {len(row.get('files') or [])}" if b.get("kind") == "files" else "") for b in blockers) or "-"
        if row["eta"] is not None:
            remaining.append(row["eta"] * 60.0)
        else:
            unknown = True
        n += 1
        lines.append("| " + " | ".join(cell(x) for x in (
            n, name, labels.get("waiting", "waiting"), kinds, evidence, verdict_text(*judge_row(ctx, row), labels), "-",
            f"{row['eta']} min" if row["eta"] is not None else "-", "-")) + " |")
    lines += ctx.notices
    others = other_open_rows(ctx.events, ctx.sid)
    if others:
        lines.append(f"other sessions: {others} open rows")
    minutes = math.ceil(max(remaining) / 60)
    count, finish = str(minutes), clock(ctx.now + minutes * 60)
    if unknown:  # a row without an eta: never print 0 as if nothing were left
        count, finish = (f"{count}+", f"{finish}+") if len(remaining) > 1 else ("?", "?")
    foot = ctx.settings["footer"].replace("{N}", count).replace("{HH:MM}", finish)
    lines.append(f"{foot} · {labels.get('rows', 'rows')} {n} · {labels.get('ledger', 'ledger')} "
                 f"{ledger_hash(ctx.events, ctx.sid)}")
    return "\n".join(lines)


def table_if_changed(ctx) -> str:
    """The `table --if-changed` output: render_table's output, or, when the earlier report's table (earlier_table)
    has the current table's rows (compared_row), its notice lines, its `other sessions` line and one end line
    `<footer> · unchanged since HH:MM · rows N · ledger <hash>` (HH:MM the earlier report's time). Writes nothing."""
    full = render_table(ctx)
    now_rows = table_rows(full, ctx.settings)
    earlier = earlier_table(ctx.transcript, ctx.settings)
    if earlier is None or now_rows is None:
        return full
    if earlier[0] != now_rows:
        return full
    lines = full.split("\n")
    rest = lines[2 + len(now_rows):-1]
    notices = [ln for ln in rest if not ln.startswith("other sessions: ")]
    others = [ln for ln in rest if ln.startswith("other sessions: ")]
    return "\n".join(notices + others + [unchanged_line(lines[-1], clock(earlier[1]), ctx.settings)])


def unchanged_line(end: str, hhmm: str, settings) -> str:
    """The table's end line with `unchanged since HH:MM` before its `rows N`."""
    mark = f" · {settings.get('labels', {}).get('rows', 'rows')} "
    head, tail = end.rsplit(mark, 1)
    return f"{head} · {UNCHANGED} {hhmm}{mark}{tail}"


# --- commands --------------------------------------------------------------------------------------------
USAGE = ("usage: lane_ledger.py add|defer <name> --blocker <kind> --evidence <text> [--needs <path>] [--blocker ...] "
         "[--files <path>...] [--eta-min N]\n"
         "       lane_ledger.py done <lane> [--stopped --note <text>] | pending <lane> --note <text> "
         "| drop <name> --note <text>\n"
         "       lane_ledger.py settle <lane> [--verdict <path> [--from-file <saved return> --line2 <text>]]\n"
         "       lane_ledger.py baseline | table | check | watch [--timeout-min N]\n"
         "       lane_ledger.py table [--if-changed] | return <agent id or row name> [--lines A-B] [--page N]\n"
         f"       kinds: {', '.join(KINDS)}")
EXIT_WRITE, EXIT_USAGE, EXIT_SESSION, EXIT_NOT_FOUND, EXIT_INVALID, EXIT_TIMEOUT = 1, 2, 3, 5, 6, 7
EXIT_INCOMPLETE = 8
RETURN_LINES, RETURN_CHARS = 30, 2500  # one `return` page, head and tail lines included; not the layer's return limits
CUT_MARK = "[line cut here, it continues on the next page]"
NAME_CHARS, EVIDENCE_CHARS, NOTE_CHARS = 80, 500, 300
BUNDLE_MARKS = ("→", "->", "=>")


class Usage(Exception):
    pass


def check_name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > NAME_CHARS or any(ord(c) < 32 for c in name):
        raise Usage(f"a name is 1 to {NAME_CHARS} characters on one line")
    if any(mark in name for mark in BUNDLE_MARKS):
        raise Usage(f"{name!r}: one row is one dispatch; give each step its own row (no →, -> or =>)")
    return name


def parse_row(args) -> tuple:
    """(name, blockers, files or None, eta or None) of add and defer arguments. Raises Usage."""
    if not args or args[0].startswith("--"):
        raise Usage("the row name comes first")
    name, blockers, files, eta, i = check_name(args[0]), [], None, None, 1
    while i < len(args):
        arg = args[i]
        if arg == "--files":
            files, i = [], i + 1
            while i < len(args) and not args[i].startswith("--"):
                files.append(args[i])
                i += 1
            if not files:
                raise Usage("--files needs at least one path")
            continue
        if arg not in ("--blocker", "--evidence", "--needs", "--eta-min") or i + 1 >= len(args):
            raise Usage(f"unexpected argument {arg!r}")
        value, i = args[i + 1], i + 2
        if arg == "--blocker":
            if value not in KINDS:
                raise Usage(f"--blocker is one of {', '.join(KINDS)}")
            blockers.append({"kind": value})
        elif arg == "--eta-min":
            if not re.fullmatch(r"[0-9]{1,4}", value) or int(value) > 1440:
                raise Usage("--eta-min is whole minutes from 0 to 1440")
            eta = int(value)
        else:
            key = arg[2:]
            if not blockers or key in blockers[-1]:
                raise Usage(f"one {arg} after each --blocker")
            if key == "needs" and blockers[-1]["kind"] != "lane":
                raise Usage("--needs goes with --blocker lane")
            if len(value) > EVIDENCE_CHARS:
                raise Usage(f"{arg} is at most {EVIDENCE_CHARS} characters")
            blockers[-1][key] = value
    if not blockers:
        raise Usage("give at least one --blocker")
    for b in blockers:
        if b["kind"] in ("none", "capacity"):
            b.setdefault("evidence", "")
        elif not b.get("evidence", "").strip():
            raise Usage(f"--blocker {b['kind']} needs --evidence")
    if any(b["kind"] == "files" for b in blockers) and not files:
        raise Usage("--blocker files needs --files")
    for b in blockers:
        if b["kind"] == "busy":
            b["evidence"] = os.path.abspath(os.path.expanduser(b["evidence"]))
    files = [os.path.abspath(os.path.expanduser(f)) for f in files] if files is not None else None
    return name, blockers, files, eta


def parse(cmd: str, args: list) -> tuple:
    if cmd in ("add", "defer"):
        return parse_row(args)
    if cmd == "done":
        if "--stopped" in args[1:]:
            if len(args) != 4 or args[1:3] != ["--stopped", "--note"] or not args[3].strip() or len(args[3]) > NOTE_CHARS:
                raise Usage(f"done <lane> --stopped --note <why, 1 to {NOTE_CHARS} characters>")
            return args[0], args[3].strip()
        if len(args) != 1:
            raise Usage("done takes one lane")
        return args[0], None
    if cmd == "watch":
        if not args:
            return (WATCH_TIMEOUT_MIN,)
        if len(args) != 2 or args[0] != "--timeout-min" or not re.fullmatch(r"[0-9]{1,4}", args[1]):
            raise Usage("watch [--timeout-min N] (whole minutes)")
        return (int(args[1]),)
    if cmd in ("drop", "pending"):
        if len(args) != 3 or args[1] != "--note" or not args[2].strip() or len(args[2]) > NOTE_CHARS:
            raise Usage(f"{cmd} <name> --note <why, 1 to {NOTE_CHARS} characters>")
        return (check_name(args[0]) if cmd == "drop" else args[0]), args[2].strip()
    if cmd == "table":
        if args and args != ["--if-changed"]:
            raise Usage("table takes only --if-changed")
        return (bool(args),)
    if cmd == "return":
        return parse_return(args)
    if cmd == "settle":
        return parse_settle(args)
    if args:
        raise Usage(f"{cmd} takes no arguments")
    return ()


def parse_return(args) -> tuple:
    """(target, (A, B) or None, page or None) of `return <agent id or row name> [--lines A-B] [--page N]`."""
    if not args or args[0].startswith("--"):
        raise Usage("return takes an agent id or a row name first")
    found, i = {}, 1
    while i < len(args):
        arg = args[i]
        if arg not in ("--lines", "--page"):
            raise Usage(f"unexpected argument {arg!r}")
        if arg in found:
            raise Usage(f"{arg} is given twice")
        if i + 1 >= len(args):
            raise Usage(f"{arg} needs a value")
        value = args[i + 1]
        if arg == "--lines":
            m = re.fullmatch(r"([0-9]{1,9})-([0-9]{1,9})", value)  # 9 digits at most: never a huge int()
            if not m or int(m.group(1)) == 0 or int(m.group(1)) > int(m.group(2)):
                raise Usage(f"--lines {value[:40]}: give A-B, whole line numbers from 1 with A not above B")
            found[arg] = (int(m.group(1)), int(m.group(2)))
        else:
            if not re.fullmatch(r"[0-9]{1,9}", value) or int(value) == 0:
                raise Usage(f"--page {value[:40]}: give a page number from 1")
            found[arg] = int(value)
        i += 2
    return args[0], found.get("--lines"), found.get("--page")


def parse_settle(args) -> tuple:
    """(target, verdict path or None, saved return or None, its second line or None) of `settle`. That --from-file and
    --line2 go together is `review record`'s own check."""
    if not args or args[0].startswith("--"):
        raise Usage("settle takes one lane first")
    found = {}
    for i in range(1, len(args), 2):
        if args[i] not in ("--verdict", "--from-file", "--line2") or args[i] in found or i + 1 >= len(args):
            raise Usage(f"settle: {args[i]!r} is no option of it, is given twice or has no value")
        found[args[i]] = args[i + 1]
    if found and "--verdict" not in found:
        raise Usage("settle: --from-file and --line2 go with --verdict")
    return args[0], found.get("--verdict"), found.get("--from-file"), found.get("--line2")


def projects_folders(home) -> list[Path]:
    """The `projects` folders a session is looked for in, in order (check_handoff.projects_folders, the rule of the
    handoff gates): CLAUDE_CONFIG_DIR's when it names a folder, read at every call, then `home`'s ~/.claude one. A
    search takes the first that holds the session and never joins two."""
    return sibling("check_handoff").projects_folders(Path(home))


def main_transcripts(projects, sid: str) -> list[Path]:
    """The main transcripts `<projects>/*/<sid>.jsonl` that are files (a link counts when it reaches one, as in
    check_handoff), in glob order: a folder of that name is no transcript."""
    return [p for p in Path(projects).glob(f"*/{sid}.jsonl") if p.is_file()]


def find_session(home: Path, sid: str):
    """(subagents folder, main transcript) of the session, newest copy, in the first projects folder
    (projects_folders) that holds its main transcript (a file) or its subagents folder (a folder); (None, None)."""
    for projects in projects_folders(home):
        found = [(mtime(path) or 0.0, path) for path in main_transcripts(projects, sid)]
        if found:
            transcript = max(found)[1]
            return transcript.with_suffix("") / "subagents", transcript
        folders = [(mtime(p) or 0.0, p) for p in projects.glob(f"*/{sid}/subagents") if p.is_dir()]
        if folders:
            return max(folders)[1], None
    return None, None


def session_cwd(transcript):
    """The session's working folder: the `cwd` of the newest record in the main transcript tail that names an
    existing folder, or None. The Stop hook gets the same folder as its input `cwd`, so the command and the hook use
    one project key (one ledger) even when the command runs from another folder."""
    for rec in reversed(tail_records(transcript) if transcript else []):
        cwd = rec.get("cwd")
        if isinstance(cwd, str) and cwd and Path(cwd).is_dir():
            return Path(cwd)
    return None


def say(text: str, err: bool = False) -> None:
    (sys.stderr if err else sys.stdout).write(text + "\n")


def write(ctx, event: dict) -> bool:
    try:
        append_event(ctx.ledger, dict(event, session=ctx.sid, ts=ctx.now))
    except OSError as exc:
        say(f"lanes: cannot write {ctx.ledger}: {exc}", err=True)
        return False
    return True


def terminal(ctx, lane) -> bool:
    return lane["state"] == RETURNED and lane not in unhandled(ctx)


# The checks of add, defer, done, pending and drop, shared by the commands and the close lines (text_closes): each
# gives the event to write or None, and the refusal (the command's stderr line without `lanes: `).
def row_check(ctx, cmd, parsed) -> tuple:
    """(the add or defer event or None, the refusal or an unjudged target's reason or "", the command's exit code).
    The refusal of no holding blocker is `no blocker holds: <why>` (cmd_row puts the row name before it)."""
    name, blockers, files, eta = parsed
    if cmd == "add" and name in ctx.rows and not (name in ctx.bound and terminal(ctx, ctx.bound[name])):
        return None, f"{name} is already a row; use defer to change its blockers", EXIT_USAGE
    if cmd == "defer" and name not in ctx.waiting:
        return None, f"{name} is not a waiting row of this session", EXIT_NOT_FOUND
    status, why = judge_new(ctx, name, blockers, files)
    if status == INVALID:
        return None, f"no blocker holds: {why}", EXIT_INVALID
    event = {"op": cmd, "name": name, "blockers": blockers}
    if files is not None:
        event["files"] = files
    if eta is not None:
        event["eta_min"] = eta
    return event, why if status == UNJUDGED else "", 0


def done_check(lane, target, note=None, ctx=None) -> tuple:
    """(the done event or None, the refusal) for `lane`, the lane `target` names (None: no such lane). With `note`
    (done --stopped): a lane of this session's folder that is running or stale, never returned and not pending,
    which a TaskStop of this session stopped after its last prompt (stop_proof); its event carries `stopped`, the
    note and that TaskStop's time `stopped_at`."""
    if lane is None:
        return None, f"no lane named {target!r} in this session"
    if note is not None:
        if lane.get("other_session"):
            return None, f"{target} is a lane of another session's folder; --stopped closes a lane of this session only"
        if lane["state"] not in (RUNNING, STALE) or lane["returned_at"] is not None or lane.get("pending"):
            return None, f"{target} is {lane['state']}, not a running lane that never returned; close it with done alone"
        at, why = stop_proof(ctx, lane)
        if at is None:
            return None, f"{target} is {lane['state']}, not returned, and no TaskStop of this session stopped it ({why})"
        return {"op": "done", "name": lane_label(lane), "agent_id": lane["agent_id"], "returned_at": None,
                "stopped": True, "stopped_at": at, "note": note}, ""
    if lane["state"] not in (RETURNED, STALE) and not lane.get("pending"):  # pending or stale lanes close too
        return None, f"{target} is {lane['state']}, not returned"
    return {"op": "done", "name": lane_label(lane), "agent_id": lane["agent_id"], "returned_at": lane["returned_at"]}, ""


def pending_check(lane, target, note) -> tuple:
    """(the pending event or None, the refusal) for `lane`, the lane `target` names (None: no such lane)."""
    if lane is None:
        return None, f"no lane named {target!r} in this session"
    if lane["state"] != RETURNED and not (lane["state"] == STALE and lane.get("pending")):  # renews a stale pending
        return None, f"{target} is {lane['state']}, not returned"
    return {"op": "pending", "name": lane_label(lane), "agent_id": lane["agent_id"], "note": note,
            "returned_at": lane["returned_at"]}, ""


def drop_check(ctx, name, note) -> tuple:
    """(the drop event or None, the refusal)."""
    if name not in ctx.rows:
        return None, f"{name} is not a row of this session"
    return {"op": "drop", "name": name, "note": note}, ""


def cmd_row(ctx, cmd, parsed) -> int:
    name, blockers = parsed[0], parsed[1]
    event, why, code = row_check(ctx, cmd, parsed)
    if event is None:
        say(f"lanes: {name}: {why}" if code == EXIT_INVALID else f"lanes: {why}", err=True)
        return code
    if not write(ctx, event):
        return EXIT_WRITE
    if why:
        say(f"lanes: {name}: written; a target could not be judged: {why}", err=True)
    say(f"lanes: {'added' if cmd == 'add' else 'deferred'} {name} ({', '.join(b['kind'] for b in blockers)})")
    return 0


def cmd_done(ctx, target, note=None) -> int:
    lane, shared = lane_match(ctx.lanes, target)
    if shared:
        say(f"lanes: {ambiguous_text(target, shared)}", err=True)
        return EXIT_USAGE
    event, why = done_check(lane, target, note, ctx)
    if event is None:
        say(f"lanes: {why}", err=True)
        return EXIT_NOT_FOUND
    if not write(ctx, event):
        return EXIT_WRITE
    say(f"lanes: done {lane_label(lane)} ({lane['agent_id']})" + (f" as stopped: {note}" if note is not None else ""))
    return 0


def cmd_pending(ctx, target, note) -> int:
    """A return that is not the end: the lane will be woken again (it waits for its own background work). Until it
    returns again it counts as running (pending) for blockers and is not a return to handle."""
    lane, shared = lane_match(ctx.lanes, target)
    if shared:
        say(f"lanes: {ambiguous_text(target, shared)}", err=True)
        return EXIT_USAGE
    if lane is not None and lane.get("held"):
        say(f"lanes: pending {lane_label(lane)} ({lane['agent_id']}): {LOOP_RUNS}")
        return 0
    event, why = pending_check(lane, target, note)
    if event is None:
        say(f"lanes: {why}", err=True)
        return EXIT_NOT_FOUND
    if not write(ctx, event):
        return EXIT_WRITE
    say(f"lanes: pending {lane_label(lane)} ({lane['agent_id']}): {note}")
    return 0


def cmd_drop(ctx, name, note) -> int:
    event, why = drop_check(ctx, name, note)
    if event is None:
        say(f"lanes: {why}", err=True)
        return EXIT_NOT_FOUND
    if not write(ctx, event):
        return EXIT_WRITE
    say(f"lanes: dropped {name}")
    return 0


# --- `settle`: one returned lane handled in one command --------------------------------------------------------
RECORDED = re.compile(r"(already )?recorded: (\S+) round (\d+): (H \d+ · M \d+ · L \d+)")  # `review record`, line 1


def settled_row(rr, verdict: Path, saved, line2, state: Path, top: Path):
    """(the round ledger row, every row) when the verdict file's bytes already have a row of its key and are the bytes
    of the saved return `saved`, whose second line is `line2`; else None, and `review record` judges the call. Without
    this a run that made the verdict file and then failed could not be run again: --from-file never takes a file that
    is there. Raises review_rounds.Stop for a round ledger that cannot be read."""
    ds = sibling("devenv_state")
    try:
        data = ds.regular_bytes(verdict)
        if ds.regular_bytes(Path(saved).expanduser()) != data:
            return None
        lines = data.decode("utf-8").splitlines()
    except (OSError, RuntimeError, UnicodeDecodeError):
        return None
    if len(lines) < 2 or lines[1].strip() != line2.strip():
        return None
    rows, digest = rr.read_rows(state / rr.LEDGER_NAME, top), hashlib.sha256(data).hexdigest()
    row = next((r for r in rows if r[0] == rr.key_of(verdict) and r[5] == digest), None)
    return None if row is None else (row, rows)


def settle_round(rr, verdict: str, saved, line2) -> list[str]:
    """[`<key> r<round>: H n · M n · L n`, the `next:` line] of the verdict file `verdict` (read from the current
    folder), recorded by review_rounds.record in the repository that holds it; ` (already recorded)` ends the first
    line when this call wrote no row. The structure review line names the command that prints its return rules in
    place of the rules. Raises review_rounds.Stop for what `review record` refuses, or OSError."""
    path = Path.cwd() / verdict
    call = ["record", str(path.parent), str(path)]
    args = rr.parse(call + [w for flag, value in (("--from-file", saved), ("--line2", line2)) if value is not None
                            for w in (flag, value)])
    top, state = rr.state_location(Path(args.dir), args.home)
    known = settled_row(rr, path, saved, line2, state, top) if saved is not None else None
    if known is not None:
        (key, rnd, h, m, l, *_), rows = known
        if key.endswith(rr.STRUCTURE_ENDING):  # `review record` refuses it without --from-file: the row answers
            now = rr.unit_state(rows, key)
            return [f"{key} r{rnd}: H {h} · M {m} · L {l} (already recorded)",
                    f"next: before the next order or review of {now['unit']}, write the chosen option in "
                    f"main-{now['unit']}.md as the line `{rr.KO_STRUCTURE['chosen']} {key} r{rnd} · <option> · <reason>`"
                    + (" and record the user's decision" if now["structures"] >= 2 else "")]
        args = rr.parse(call)
    first, step = rr.record(args, state, top).split("\n")[:2]
    again, key, rnd, counts = RECORDED.match(first).groups()
    if step.startswith("next: structure review"):
        rules = rr.structure_rules_tail(path.resolve(strict=False).parent, rr.unit_state([], key)["unit"], top)
        command = re.search(r"`(cd .+? && )?dispatch_check\.py (plan .+? --role structure)`", rules)
        if command is not None and step.endswith(rules):  # none for a unit no structure verdict can be ordered for
            step = f"{step[:-len(rules)]} (rules: {command.group(1) or ''}dispatch {command.group(2)})"
    return [f"{key} r{rnd}: {counts}" + (" (already recorded)" if again else ""), step]


def waited_on(ctx, lane) -> tuple[list[str], list[str]]:
    """(the waiting rows with a lane or files blocker that names `lane`, found as judge_blocker finds it; `<row>: <why
    not judged>` for each row whose evidence is a description `lane` shares with other lanes)."""
    names, unclear = [], {}
    for name, row in ctx.waiting.items():
        for b in row["blockers"]:
            ev = b.get("evidence")
            if b.get("kind") not in ("lane", "files") or not isinstance(ev, str):
                continue
            found, shared = lane_match(ctx.lanes, ev)
            if b["kind"] == "lane" and ev in ctx.waiting and (found is None or found["state"] != RUNNING):
                continue  # judge_blocker follows the waiting row of that name
            if found is not None and found["agent_id"] == lane["agent_id"]:
                names.append(name)
                break
            if any(l["agent_id"] == lane["agent_id"] for l in shared):
                unclear[name] = f"{one_line(name)}: {ambiguous_text(ev, shared)}"
    return names, [why for name, why in unclear.items() if name not in names]


VERDICT_NAME = re.compile(r"(.+)-verdict(?:\.r([1-9][0-9]*))?\.md")  # a review round's file: (key, number or None)


def verdict_named(ctx, lane):
    """The verdict file the first prompt of `lane` names, as the Agent gate reads the line (hook_agent.field_values):
    its one `Verdict file:` value, a relative one under the session's folder. None for another number of such lines or
    a name that is no round's."""
    first = first_record(lane["transcript"]) if lane.get("transcript") else None
    prompt = text_of(content_of(first)) if first else ""
    named = sibling("hook_agent").field_values(prompt, "Verdict file") if "Verdict file:" in prompt else []
    path = ctx.cwd / Path(named[0]).expanduser() if len(named) == 1 else None
    return path if path is not None and VERDICT_NAME.fullmatch(path.name) else None


def next_verdict(ctx, lane) -> tuple:
    """(the verdict file `settle` records for the returned `lane` when no --verdict names one, or None; why a file that
    is there is not taken, or None; whether that reason stops settle). The file is the one the lane's prompt names
    (verdict_named) or, when the round ledger has that one, the next file of its key the ledger has not. None is looked
    for when the lane is not returned (a stale one too), is a loop's lane, or names a structure verdict. A file is not
    taken while another lane that names its key has not returned, since that lane may be writing it, nor when it is the
    file of another returned lane (one whose prompt names a later round of the key than this lane's, up to that file),
    nor when the ledger cannot be read; and with an earlier round's file that is not in the ledger settle stops: the later one would be
    recorded in its place, and the earlier round would be gone unseen."""
    named = verdict_named(ctx, lane) if lane["state"] == RETURNED and lane["loop"] is None else None
    if named is None:
        return None, None, False
    rr, (key, at) = sibling("review_rounds"), VERDICT_NAME.fullmatch(named.name).groups()
    if key.endswith(rr.STRUCTURE_ENDING):  # recorded from the saved return only
        return None, None, False
    try:
        found = [(VERDICT_NAME.fullmatch(p.name), p) for p in named.parent.iterdir()] if named.is_file() else []
        there = {int(m[2] or 1): p for m, p in found if m and m[1] == key and p.is_file()}
        top, state = rr.state_location(named.parent)
        rows = [r[5] for r in rr.read_rows(state / rr.LEDGER_NAME, top) if r[0] == key]
        new = sorted(n for n, p in there.items() if rr.file_digest(p) not in rows)
    except (rr.Stop, OSError) as exc:
        return None, f"{named} is not recorded: {getattr(exc, 'reason', exc)}", False
    mine = next((n for n in new if n >= int(at or 1)), None)
    if mine is None:
        return None, None, False
    folder, theirs = os.path.realpath(named.parent), None
    for other in ctx.lanes:
        path = verdict_named(ctx, other) if other is not lane else None
        if path is None or os.path.realpath(path.parent) != folder or rr.key_of(path) != key:  # `..` and links resolved
            continue
        if other["state"] != RETURNED:
            return None, (f"{there[mine]} is not recorded: {lane_label(other)} ({other['agent_id']}), which names {key} "
                          f"too, is {other['state']}"), False
        if int(at or 1) < int(VERDICT_NAME.fullmatch(path.name)[2] or 1) <= mine:
            theirs = other
    if theirs is not None:  # a lane sent for a later round of the key: this file, or one before it, is its own
        return None, (f"{there[mine]} is not recorded: it is the file of {lane_label(theirs)}; `lanes settle "
                      f"{theirs['agent_id']}` handles that lane"), False
    # an earlier file that is not there counts as recorded while the ledger holds that many rounds
    lost = next((n for n in range(1, mine) if n in new or (n not in there and n > len(rows))), None)
    if lost is None:
        return there[mine], None, False
    name = f"{key}-verdict.md" if lost == 1 else f"{key}-verdict.r{lost}.md"
    return None, (f"{named.with_name(name)} {'is not in the round ledger' if lost in there else 'is not there'}, and "
                  f"{there[mine].name} comes after it"), True


def settle_words(ctx, lane) -> str:
    """`settle <agent id>`, with `--verdict <path>` when the lane's verdict is known (next_verdict), on one line: what
    the stop and `check` name for a returned lane. For a lane of a loop it settles the whole loop."""
    words = f"settle {lane['agent_id']}"
    try:
        found = None if lane["agent_id"] in ctx.mates else next_verdict(ctx, lane)[0]
    except Exception:  # the command without it still handles the lane, and says what is wrong
        found = None
    return one_line(words if found is None else f"{words} --verdict {shlex.quote(str(found))}")


def mark_done(ctx, lane, event):
    """True when the lane's return has its done mark already, False when `event` was written now, None when it could
    not be written."""
    closed, back = ctx.folded["done"].get(lane["agent_id"]), lane["returned_at"]
    if (lane["state"] == RETURNED or lane.get("held")) and None not in (closed, back) and closed >= back:
        return True  # this return, no earlier one
    return False if write(ctx, event) else None


def settled_lines(marks, out, names, unclear) -> tuple[int, list[str], list[str]]:
    """What settle gives once its done marks are written: the lanes, `out`, the rows that waited on them."""
    out = [f"settled: {', '.join(marks)}", *out]
    if names:
        out.append(f"waiting on it: {', '.join(map(one_line, dict.fromkeys(names)))}")
    if unclear:
        return EXIT_INVALID, out, [f"lanes: settle: not judged whether it waited on the lane: "
                                   f"{'; '.join(dict.fromkeys(unclear))}"]
    return 0, out, []


def loop_rounds(rr, place: str, name: str):
    """[(round, verdict file)] of the list in the review lane's text of the loop at `place`, or a text saying why it
    cannot be used: every line of the list is read, and the list holds the rounds the text's `First round` line names,
    so a round that cannot be read is never left out unseen."""
    text = f"{place}-review.md"
    try:
        whole = sibling("devenv_state").regular_text(Path(text))
    except (OSError, UnicodeDecodeError) as exc:
        return f"{text} cannot be read ({type(exc).__name__})"
    files = []
    for line in re.findall(r"^-.*$", whole, re.M):  # the text's only list (pair_loop.review_text)
        m = re.fullmatch(r"- round ([1-9][0-9]{0,5}): (.+)", line)
        if m is None or not Path(m[2]).is_absolute() or rr.key_of(Path(m[2])) != name:
            return f"{text}: the line `{one_line(line)}` names no verdict file of {name}"
        files.append((int(m[1]), Path(m[2])))
    span = re.search(r"^First round of this run: ([0-9]{1,6})\. Last round: ([0-9]{1,6})\.$", whole, re.M)
    if not files or span is None:
        return f"{text} holds no list of verdict files of {name}"
    wanted = list(range(int(span[1]), int(span[2]) + 1))
    if [n for n, _ in files] != wanted:
        lost = next((n for n in wanted if n not in dict(files)), None)
        return f"{text}: its list is not the rounds {span[1]} to {span[2]}" + (f": round {lost} has no line" if lost else "")
    return files


def settle_loop(ctx, pair) -> tuple[int, list[str], list[str]]:
    """settle for the two lanes of a loop, whichever was named: the rounds the review lane's text lists, recorded in
    order by settle_round, then both done marks. Nothing is written while a lane runs or is stale, when the list cannot
    be used, when a round before another one has no file, or when the ledger's rounds are not this loop's; a round
    `review record` refuses ends it there with the lanes unmarked. Run again, it writes nothing twice."""
    name = loop_name(pair[0])
    labels = [f"{one_line(lane_label(lane))} ({lane['agent_id']})" for lane in pair]
    apart = " and ".join(f"`lanes done {lane['agent_id']}`" for lane in pair)
    for lane, label in zip(pair, labels):
        if lane["state"] == STALE:
            return EXIT_NOT_FOUND, [], [f"lanes: settle: {name}: {label} is stale, so it may still run; nothing written: "
                                        f"once it is finished, close it first with `lanes done {lane['agent_id']}`, then "
                                        f"run the same command again"]
    for lane, label in zip(pair, labels):
        if lane["state"] == RUNNING:
            return EXIT_NOT_FOUND, [], [f"lanes: settle: the loop of {name} still runs ({label}); nothing written: settle "
                                        f"it after its last return"]
    rr = sibling("review_rounds")
    files = loop_rounds(rr, pair[0]["loop"][0], name)
    if isinstance(files, str):
        return EXIT_NOT_FOUND, [], [f"lanes: settle: {files}; nothing written: record each verdict in round order with "
                                    f"`review record <dir> <verdict file>`, then mark the lanes: {apart}"]
    there = [n for n, file in files if file.is_file()]
    gap = next(((n, file) for n, file in files if n not in there and n < max(there, default=0)), None)
    if gap is not None:
        return EXIT_USAGE, [], [f"lanes: settle: round {gap[0]} has no verdict file {gap[1]}, and round {max(there)} has "
                                f"one; nothing written. A review lane that cannot write its verdict sends it to you "
                                f"whole: save that message as the file, then run the same command again"]
    try:
        folder = files[0][1].parent
        top, state = rr.state_location(folder)
        held = {r[5]: r[1] for r in rr.read_rows(state / rr.LEDGER_NAME, top) if r[0] == name}
        rounds, first = len(held), files[0][0]
        if rounds < first - 1:  # also with no verdict file there: the rounds before the loop are in no ledger
            return EXIT_USAGE, [], [f"lanes: settle: the round ledger holds {rounds} round(s) of {name}, and the loop "
                                    f"starts at round {first}; nothing written. Look at the ledger with `review status "
                                    f"{folder} --key {name}`, record the rounds before it, then run the same command "
                                    f"again; or mark the lanes: {apart}"]
        for n, file in files:
            if n not in there:
                continue
            at = held.setdefault(rr.file_digest(file), len(held) + 1)  # its round there, or the one it would become
            if at != n:
                return EXIT_USAGE, [], [f"lanes: settle: the round ledger holds {rounds} round(s) of {name}, and "
                                        f"{file}, round {n} of the loop, is round {at} there; nothing written. The "
                                        f"ledger is only added to: look at it with `review status {folder} --key "
                                        f"{name}`, then mark the lanes: {apart}"]
    except (rr.Stop, OSError) as exc:
        return getattr(exc, "code", EXIT_WRITE), [], [f"lanes: settle: the rounds of {name} cannot be compared with the "
                                                      f"round ledger ({one_line(getattr(exc, 'reason', exc))}); nothing "
                                                      f"written: fix that, then run the same command again"]
    said, step, left = [], [], True  # left: the last round recorded still had H, or there is none
    for n, file in files:
        if n not in there:  # and none after it
            said.append(f"r{n}: no file" + (f" (when its verdict came to you as a message, save it as {file} and run the "
                                            f"same command again)" if left else ""))
            break
        try:
            line, *step = settle_round(rr, str(file), None, None)
        except (rr.Stop, OSError) as exc:
            return getattr(exc, "code", EXIT_WRITE), [f"{name} {', '.join(said)}"] if said else [], [
                f"lanes: settle: round {n} is not recorded: {one_line(getattr(exc, 'reason', exc))}; the lanes are not "
                f"marked done. Put {file} right, then run the same command again"]
        said.append(line.removeprefix(f"{name} "))
        left = " H 0 " not in line
    if left and len(there) < len(files):  # the next step after an H is a round this loop may have run already
        step = []
    marks, names, unclear, out = [], [], [], [f"{name} {', '.join(said)}", *step]
    for lane, label in zip(pair, labels):
        marked = mark_done(ctx, lane, done_check(lane, lane["agent_id"])[0])
        if marked is None:
            return EXIT_WRITE, out, [f"lanes: settle: not written: the done mark of {label}; run the same command again"]
        marks.append(label + (" (already marked done)" if marked else ""))
        more, why = waited_on(ctx, lane)
        names, unclear = names + more, unclear + why
    return settled_lines(marks, out, names, unclear)


def settle(ctx, target, verdict, saved, line2) -> tuple[int, list[str], list[str]]:
    """(the exit code, the lines for stdout, the lines for stderr) of cmd_settle."""
    lane, shared = lane_match(ctx.lanes, target)
    if shared:
        return EXIT_USAGE, [], [f"lanes: {ambiguous_text(target, shared)}"]
    if verdict is None and lane is not None and lane["agent_id"] in ctx.mates:
        return settle_loop(ctx, sorted((lane, ctx.mates[lane["agent_id"]]), key=lambda l: l["loop"][1]))
    event, why = done_check(lane, target)  # before the round is written: a refused lane leaves no round
    if event is None:
        return EXIT_NOT_FOUND, [], [f"lanes: {why}"]
    label, out = f"{one_line(lane_label(lane))} ({lane['agent_id']})", []
    unmarked = f"lanes: settle: not written: the done mark of {label}"
    if verdict is None:
        verdict, why, stops = next_verdict(ctx, lane)
        if stops:
            return EXIT_USAGE, [], [f"lanes: settle: {one_line(why)}; nothing written. Record the earlier round first "
                                    f"(`review record <dir> <verdict file>`; a verdict that came as a message is saved "
                                    f"as that file), then run the same command again; or name the file to record with "
                                    f"--verdict; `lanes done {lane['agent_id']}` marks the lane alone"]
        out = [one_line(why)] if why else []
        unmarked += f" (`lanes done {lane['agent_id']}` marks the lane alone)" if verdict else ""
    if verdict is not None:
        rr = sibling("review_rounds")
        try:
            out = settle_round(rr, str(verdict), saved, line2)
        except rr.Stop as exc:
            return exc.code, [], [f"lanes: settle: the verdict is not recorded: {one_line(exc.reason)}", unmarked]
        except OSError as exc:
            return EXIT_WRITE, [], [f"lanes: settle: the record ended in an error: {one_line(exc)}", unmarked]
    marked = mark_done(ctx, lane, event)
    if marked is None:
        return EXIT_WRITE, out, [f"lanes: settle: written: {line}" for line in out[:1]] + [
            f"{unmarked}; run the same command again"]
    return settled_lines([label + (" (already marked done)" if marked else "")], out, *waited_on(ctx, lane))


def cmd_settle(ctx, parsed, warns) -> int:
    """A returned lane handled in one command: its verdict's round, its done mark, the rows that waited on it. The
    layer warnings (`warns`, and those of the record) and a failed write's reason come as one line."""
    notes = io.StringIO()
    with contextlib.redirect_stderr(notes):
        code, out, err = settle(ctx, *parsed)
    joined = " | ".join(dict.fromkeys([*warns, *notes.getvalue().splitlines()]))
    for line in out:
        say(line)
    for line in ([joined] if joined else []) + err:
        say(line, err=True)
    return code


def baseline_text(ev) -> str:
    """`lane baseline: N returned lane(s) marked handled: name (agent id), ...` for a baseline event."""
    ids = [a for a in ev.get("agent_ids") or [] if isinstance(a, str)]
    names = ev.get("names") if isinstance(ev.get("names"), list) else []
    named = ", ".join(f"{names[i] if i < len(names) else a} ({a})" for i, a in enumerate(ids))
    return f"lane baseline: {len(ids)} returned lane(s) marked handled" + (f": {named}" if named else "")


def cmd_baseline(ctx) -> int:
    left = unhandled(ctx)
    event = {"op": "baseline", "agent_ids": [l["agent_id"] for l in left], "names": [lane_label(l) for l in left]}
    if not write(ctx, event):
        return EXIT_WRITE
    say(f"lanes: {baseline_text(event)}")  # the next stop shows it to the user too
    return 0


def cmd_watch(make_ctx, timeout_min: int) -> int:
    """Wait until a background lane of this session returns and is not handled yet; print each as `<label>
    (<agent id>)`. Exit 0 on a return, EXIT_TIMEOUT after `timeout_min` minutes with none. Polls every
    WATCH_POLL_SECONDS; run it in the background."""
    deadline = time.monotonic() + timeout_min * 60
    while True:
        left = unhandled(make_ctx())
        if left:
            for lane in left:
                say(f"{lane_label(lane)} ({lane['agent_id']})")
            return 0
        if time.monotonic() >= deadline:
            say(f"lanes: watch: no return within {timeout_min} min", err=True)
            return EXIT_TIMEOUT
        time.sleep(min(WATCH_POLL_SECONDS, max(0.0, deadline - time.monotonic())))


def cmd_check(ctx) -> int:
    found = evaluate(ctx)
    for name, why in found["invalid"]:
        say(f"lanes: waiting row {name}: {why}")
    problems = 0
    for lane in found["unhandled"]:
        current, readable, nothing = lane_returns(ctx, lane)  # the stop's classification (return_items)
        for ev in nothing if current else ():
            say(f"lanes: {unread_line(lane, ev)}")
        if current and not readable:  # only records with no head (V5): the stop notices them and never blocks
            continue
        problems += 1
        target = lane["agent_id"]  # never the label: a name or a description can name another lane, or several
        say(f"lanes: returned lane {lane_label(lane)}: not handled (lanes done {target}, or lanes pending "
            f"{target} --note \"<why>\" when it will be woken again)"
            + (f" · {len(readable)} return(s) not shown yet" if current else "")
            + f" · handle it: lanes {settle_words(ctx, lane)}")
    for lane in returns_open(ctx):  # handled by the shown records alone: the same state as a hand mark, marked
        if lane not in found["unhandled"]:
            say(f"lanes: returned lane {lane_label(lane)} ({lane['agent_id']}): shown")
    for notice in found["notices"]:
        say(f"lanes: {notice}")
    for name, why in found["run_unjudged"]:  # a run is judged at the stop only: named, not counted as holding
        say(f"lanes: waiting row {name}: unjudged: {why}")
    if found["invalid"] or problems:
        return EXIT_INVALID
    waits = len(found["run_unjudged"])
    say(f"lanes: check ok ({len(ctx.waiting) - waits} waiting rows hold" + (f", {waits} unjudged)" if waits else ")"))
    return 0


# --- `return`: a lane's last text ------------------------------------------------------------------------------
def return_lane(ctx, target):
    """(the lane `return` reads, None) or (None, (exit code, message)): the lane whose agent id is `target`; else, for
    a ledger row name, the lane the row is bound to (exit 5 while it has none, exit 2 with each agent id while lanes
    after it share its name as their description); else the one lane found by meta name,
    then agent id prefix a<name>-, then description. Two or more in one step is exit 2 with each agent id: unlike
    find_lane, no lane is picked for the caller."""
    by_id = [l for l in ctx.lanes if l["agent_id"] == target]
    if by_id:
        return by_id[0], None
    if target in ctx.rows:
        if target in ctx.bound:
            return ctx.bound[target], None
        if target in ctx.ambiguous:  # lanes after the row share its name: it is bound to none of them
            return None, (EXIT_USAGE, f"lanes: row {target} is bound to no lane: "
                                      f"{ambiguous_text(target, ctx.ambiguous[target])}")
        return None, (EXIT_NOT_FOUND, f"lanes: row {target} has no lane yet")
    for test in (lambda l: l["name"] == target, lambda l: l["agent_id"].startswith(f"a{target}-"),
                 lambda l: l["description"] == target):
        hits = sorted((l for l in ctx.lanes if test(l)), key=lambda l: l["started"] or 0.0)
        if len(hits) > 1:
            return None, (EXIT_USAGE, "\n".join(
                [f"lanes: '{target}' matches {len(hits)} lanes, give one agent id:"]
                + [f"  {l['agent_id']} {l['state']} started {clock(l['started']) if l['started'] else '-'}"
                   for l in hits]))
        if hits:
            return hits[0], None
    return None, (EXIT_NOT_FOUND, f"lanes: no lane named '{target}' in this session")


def lane_meta(lane) -> dict:
    """The lane's meta, read again for its `finished` key ({} when it is missing, a FIFO or unreadable)."""
    if not lane.get("transcript"):
        return {}
    path = Path(lane["transcript"]).with_name(f"agent-{lane['agent_id']}.meta.json")
    try:
        meta = json.loads(sibling("devenv_state").regular_text(path))  # a FIFO raises OSError
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    return meta if isinstance(meta, dict) else {}


def woken_at(ctx, lane, back) -> float | None:
    """The time of the latest SendMessage in the main transcript tail that names this lane (sent_to, find_lane), sent
    after its last return at `back` and after the lane's own activity (lane_activity): a wake-up whose prompt is not
    in the lane transcript yet. None when there is none."""
    if not ctx.transcript:
        return None
    activity, found = lane_activity(lane), None
    for rec in tail_window(ctx.transcript, MAIN_TAIL_BYTES)[0]:
        sent = parse_ts(rec.get("timestamp"))
        if sent is None or (back is not None and sent <= back):
            continue
        for to in sent_to(rec):
            hit = lane_match(ctx.lanes, to)[0]  # a description lanes share names none of them
            if hit is not None and hit["agent_id"] == lane["agent_id"] and (activity is None or activity < sent):
                found = sent
    return found


def return_text(records, end) -> str:
    """The text blocks (type text) of the assistant records among `records` that carry the message id of `end` (the
    last end_turn record; the harness splits one message into records of one id), in file order and joined by line
    breaks; `end` alone when it has no id. Thinking and tool use blocks are left out (D42)."""
    msg = end.get("message")
    mid = msg.get("id") if isinstance(msg, dict) else None
    same = [r for r in records if r.get("type") == "assistant" and isinstance(r.get("message"), dict)
            and r["message"].get("id") == mid] if mid is not None else [end]
    texts = []
    for rec in same:
        content = content_of(rec)
        blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
        texts += [b["text"] for b in blocks if isinstance(b, dict) and b.get("type") == "text"
                  and isinstance(b.get("text"), str)]
    return "\n".join(texts)


def lane_return(ctx, lane) -> tuple[int, str]:
    """(0, the text of the lane's last round) or (exit code, message), from the lane transcript's tail (TAIL_BYTES,
    its records never filtered by isSidechain): the records after its last prompt must hold an end_turn record, and no
    SendMessage to the lane may be newer than that record and the lane's own activity (exit 5). A lane counts as
    returned only by that end_turn record or, for a lane that is not a teammate, a meta `finished: true`; with
    neither in the tail it is running (exit 5, the tail is never widened). Exit 8 only for a returned lane whose text
    cannot be printed whole: a finished lane whose tail holds no whole record or no end_turn record, or an end_turn
    record without text."""
    aid, label, path = lane["agent_id"], lane_label(lane), lane.get("transcript")
    recs, whole = tail_window(path, TAIL_BYTES) if path else ([], True)
    meta = lane_meta(lane)
    finished = not lane["teammate"] and meta.get("finished") is True
    last = max((i for i, rec in enumerate(recs) if is_prompt(rec)), default=-1)
    after = recs[last + 1:]
    ends = [rec for rec in after if is_end_turn(rec)]

    def incomplete(why):
        try:
            size = f"{Path(path).stat().st_size} bytes"
        except (OSError, TypeError):
            size = "size unknown"
        return EXIT_INCOMPLETE, f"lanes: {label} ({aid}) return incomplete: {why}; transcript {path} ({size})"

    def unreadable():  # returned (meta finished, or an end_turn record), but no text to print
        said = [rec for rec in after if rec.get("type") == "assistant"]
        content = content_of(said[-1]) if said else None
        if any(isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "SubagentHandback"
               for b in (content if isinstance(content, list) else ())):
            return EXIT_INCOMPLETE, (f"lanes: {label} ({aid}) returned through SubagentHandback; read the saved "
                                     f"return in {ctx.root / 'returns' / ctx.sid}")
        return incomplete("no end_turn text after the last prompt")

    if not recs and whole and not finished:
        return EXIT_NOT_FOUND, f"lanes: {label} ({aid}) not returned"
    if not whole and not recs and finished:  # returned by its meta, its last record larger than the tail
        return incomplete(f"no whole record in the last {TAIL_BYTES // 1024} KiB (the last record is larger)")
    if not ends and not finished:  # no evidence of a return in the tail, teammates included: running
        done = " (closed with done)" if aid in ctx.folded["done"] else ""
        return EXIT_NOT_FOUND, f"lanes: {label} ({aid}) not returned{done}"
    if not ends:
        return unreadable()
    woken = woken_at(ctx, lane, parse_ts(ends[-1].get("timestamp")))
    if woken is not None:
        return EXIT_NOT_FOUND, f"lanes: {label} ({aid}) woken at {clock(woken)}, not back yet"
    text = return_text(after, ends[-1])
    return (0, text) if text else unreadable()


def return_page(text, page, *, aid, command, span, transcript) -> str:
    """One page of `text` (its lines `span` A-B when given). Within RETURN_LINES and RETURN_CHARS it is the text as
    it is; else pages (cut_pages) of at most RETURN_LINES lines and RETURN_CHARS characters, their head line, a cut
    line's mark, the `next:` command and the `transcript:` line included. Raises Usage for a range or page outside
    the text."""
    lines = text.split("\n")
    if span is not None:
        if span[1] > len(lines):
            raise Usage(f"--lines {span[0]}-{span[1]}: the text has {len(lines)} lines")
        lines = lines[span[0] - 1:span[1]]
    body = "\n".join(lines)
    fits = len(lines) <= RETURN_LINES and len(body) <= RETURN_CHARS
    again = f" --lines {span[0]}-{span[1]}" if span is not None else ""
    tail = f"transcript: {transcript}"
    digits, pages = 1, [(lines, False)]
    while not fits:  # the head and next lines grow with the page count: plan for the widest numbers first
        most = 10 ** digits - 1
        head = f"lanes return {aid}: {len(lines)} lines · {len(body)} characters · page {most} of {most}"
        nxt = f"next: {command} return {shlex.quote(aid)}{again} --page {most}"
        fixed = len(head) + len(nxt) + len(tail) + len(CUT_MARK) + 3  # four fixed lines and the breaks between
        # ceiling: a command and transcript path over about 2,000 characters together break the 2,500 limit (the
        # 200 floor keeps the pages moving); upgrade to a shorter `next:` form if such paths ever occur
        pages = cut_pages(lines, max(RETURN_CHARS - fixed, 200), RETURN_LINES - 4)
        if len(pages) <= most:
            break
        digits += 1
    page = page or 1
    if page > len(pages):
        raise Usage(f"--page {page}: the text has {len(pages)} page(s)")
    if fits:
        return body
    shown, cut = pages[page - 1]
    out = [f"lanes return {aid}: {len(lines)} lines · {len(body)} characters · page {page} of {len(pages)}", *shown]
    if cut:
        out.append(CUT_MARK)
    if page < len(pages):
        out.append(f"next: {command} return {shlex.quote(aid)}{again} --page {page + 1}")
    return "\n".join(out + [tail])


def cut_pages(lines, budget: int, room: int) -> list[tuple[list[str], bool]]:
    """[(page lines, whether the page ends inside a line)]: at most `room` lines and `budget` characters a page (each
    line counted with its line break). A line that does not fit the rest of a page starts the next page; a line longer
    than a whole page is cut, and its rest starts the next page as it is."""
    pages, shown, used, k, at = [], [], 0, 0, 0
    while k < len(lines):
        rest = lines[k][at:]
        if len(shown) < room and used + len(rest) + 1 <= budget:
            shown.append(rest)
            used, k, at = used + len(rest) + 1, k + 1, 0
            continue
        take = budget - used - 1
        if len(shown) < room and (not shown or len(rest) + 1 > budget) and take >= 1:
            shown.append(rest[:take])
            pages.append((shown, True))
            shown, used, at = [], 0, at + take
            continue
        pages.append((shown, False))
        shown, used = [], 0
    if shown or not pages:
        pages.append((shown, False))
    return pages


def cmd_return(ctx, target, span, page) -> int:
    lane, refused = return_lane(ctx, target)
    if refused:
        say(refused[1], err=True)
        return refused[0]
    code, text = lane_return(ctx, lane)
    if code:
        say(text, err=True)
        return code
    try:
        out = return_page(text, page, aid=lane["agent_id"], command=lanes_command(ctx.home), span=span,
                          transcript=lane["transcript"])
    except Usage as exc:
        say(f"lanes: {exc}\n{USAGE}", err=True)
        return EXIT_USAGE
    say(out)
    return 0


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in COMMANDS:
        say(USAGE, err=True)
        return EXIT_USAGE
    cmd = args[0]
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not SESSION_ID.fullmatch(sid):
        say("lanes: no session id (CLAUDE_CODE_SESSION_ID is not a UUID); run it from the Claude Code session",
            err=True)
        return EXIT_SESSION
    try:
        parsed = parse(cmd, args[1:])
    except Usage as exc:
        say(f"lanes: {exc}\n{USAGE}", err=True)
        return EXIT_USAGE
    home = Path.home()
    session_dir, transcript = find_session(home, sid)
    cwd = session_cwd(transcript) or Path.cwd()  # the folder the Stop hook judges, wherever the command runs
    settings, warns = load_settings(cwd, home)
    for w in warns if cmd != "settle" else ():  # cmd_settle keeps them to one line
        say(w, err=True)
    rl = sibling("rules_layer")  # with the lane check off here, the commands keep the hand marks alone
    judged = not (settings["off"] or "lane-check" in rl.project_off_here(rl.user_file(home)[0], cwd)[0])
    if cmd == "watch":
        return cmd_watch(lambda: Context(sid, cwd=cwd, root=home / ".claude" / "state", home=home, settings=settings,
                                         session_dir=session_dir, transcript=transcript, seen_check=judged), *parsed)
    ctx = Context(sid, cwd=cwd, root=home / ".claude" / "state", home=home, settings=settings,
                  session_dir=session_dir, transcript=transcript, seen_check=judged)
    if cmd in ("add", "defer"):
        return cmd_row(ctx, cmd, parsed)
    if cmd == "done":
        return cmd_done(ctx, *parsed)
    if cmd == "settle":
        return cmd_settle(ctx, parsed, warns)
    if cmd == "drop":
        return cmd_drop(ctx, *parsed)
    if cmd == "pending":
        return cmd_pending(ctx, *parsed)
    if cmd == "baseline":
        return cmd_baseline(ctx)
    if cmd == "check":
        return cmd_check(ctx)
    if cmd == "return":
        return cmd_return(ctx, *parsed)
    say(table_if_changed(ctx) if parsed[0] else render_table(ctx))
    return 0


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("lane_ledger.py", main) if usage_log else main())
