#!/usr/bin/env python3
"""Lane ledger: the waiting rows of the main session's remaining-work table, each with the blocker that keeps it
from being dispatched and the evidence the engine checks, and the running and returned lanes read from the
session folder.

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
- stale: at a stop that has a `background_tasks` list, a running background lane that is not a teammate is
  running only while that list holds its id with status running. Every other running lane (and every running
  lane outside a stop) is stale once its transcript has not changed for stale-minutes.
- unjudged: a SubagentStart marker (record_start) over START_GRACE seconds old with no meta, a meta that cannot
  be read, or a meta with no agentType. A row that may rest on such a lane is not blocked; a notice says why.
A lane is found by its meta name, then the agent id prefix a<name>-, then its meta description, then its agent id
(a running lane before others in each step). A waiting row is bound to the newest lane found by the row's name
that started at or after the row was added; from then on the row is that lane.

Blockers (a row may carry several; it is blocked while one of them holds):
  lane      evidence: a lane or a waiting row, optional needs: a path. The lane is running and not stale, or the
            waiting row's own blockers hold (at most MAX_DEPTH steps, no cycle, not the row itself). With needs, the
            path must be in the lane's first prompt (a waiting row has none).
  files     evidence: a lane, plus the row's files. The lane is running and not stale, and the row's files meet the
            lane's files (paths in its first prompt and the file_path of its Write and Edit calls; a folder covers
            what is under it; the project toplevel and the folders above it are no path), less shared-files.
  user      evidence: the question. At least MIN_TEXT characters once normalized (whitespace folded, 「」 and ** and
            leading list numbers dropped). A user input after the row's last add or defer ends it. At a stop it also
            needs the question in this turn's main assistant text, the last message, or an AskUserQuestion input.
  busy      evidence: a log file that changed within busy-minutes.
  declared  evidence: a sentence of at least MIN_TEXT characters. It holds for declared-minutes after the row's last
            add or defer. One session gives one name a declared blocker at most 1 + declared-renewals times, a drop
            included; after that only the user kind keeps the row.
  none      never holds.

A return not handled: a background lane (teammates included) that returned after its last `done` and after the
last `baseline` of this session. Foreground lanes are not counted.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import re
import sys
import time
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
KINDS = ("lane", "files", "user", "busy", "declared", "none")
MUTATING = ("add", "defer", "done", "drop", "baseline")
COMMANDS = MUTATING + ("table", "check")
SESSION_ID = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")
START_GRACE = 120          # seconds a SubagentStart marker may wait for its meta (meta comes before the first tool call)
TAIL_BYTES = 256 * 1024    # a lane transcript is read as its first record and this tail
MAIN_TAIL_BYTES = 4 * 1024 * 1024  # the main transcript tail read for this turn's text and the user inputs
MAX_DEPTH = 10
MIN_TEXT = 15
WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
RUNNING, STALE, RETURNED, UNJUDGED = "running", "stale", "returned", "unjudged"
WAYS_OUT = ("Ways out: dispatch the row now; `devenv_engine.py lanes defer <name> --blocker <kind> --evidence <...>` "
            "with evidence that holds; or `devenv_engine.py lanes drop <name> --note <why>`. A returned lane: handle "
            "its result, then `devenv_engine.py lanes done <lane>`. A table: paste the `devenv_engine.py lanes table` "
            "output.")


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
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    try:
        if os.write(fd, data) != len(data):
            raise OSError(f"short write to {path}")
    finally:
        os.close(fd)


def append_event(path: Path, event: dict) -> None:
    append_line(Path(path), event)


def read_events(path) -> list[tuple[dict, bytes]]:
    """[(event, raw line)] in file order; lines that are not an event object with a session and an op are skipped.
    A missing file is an empty ledger. Other OSErrors propagate."""
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return []
    out = []
    for line in raw.split(b"\n"):
        if not line.strip():
            continue
        try:
            ev = json.loads(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(ev, dict) and isinstance(ev.get("session"), str) and isinstance(ev.get("op"), str) \
                and isinstance(ev.get("ts"), (int, float)):
            out.append((ev, line))
    return out


def ledger_hash(events, sid: str) -> str:
    """12 hex characters over this session's event lines only, so other sessions and returning lanes never move it."""
    h = hashlib.sha256()
    for ev, raw in events:
        if ev["session"] == sid:
            h.update(raw + b"\n")
    return h.hexdigest()[:12]


def fold(events, sid: str) -> dict:
    """This session's ledger: open rows by name, done times by agent id, the last baseline, declared counts by name,
    and the drop events."""
    rows, done, declared, drops, baseline = {}, {}, {}, [], 0.0
    for ev, _ in events:
        if ev["session"] != sid:
            continue
        op, name, ts = ev["op"], ev.get("name"), float(ev["ts"])
        if op in ("add", "defer") and isinstance(name, str):
            blockers = [b for b in ev.get("blockers") or [] if isinstance(b, dict)]
            row = rows.get(name)
            if row is None:
                row = rows[name] = {"name": name, "created": ts, "files": [], "eta": None}
            row.update(last=ts, blockers=blockers)
            if "files" in ev:
                row["files"] = [f for f in ev.get("files") or [] if isinstance(f, str)]
            if "eta_min" in ev:
                row["eta"] = ev["eta_min"] if isinstance(ev["eta_min"], int) else None
            if any(b.get("kind") == "declared" for b in blockers):
                declared[name] = declared.get(name, 0) + 1
        elif op == "drop" and isinstance(name, str):
            rows.pop(name, None)
            drops.append(ev)
        elif op == "done" and isinstance(ev.get("agent_id"), str):
            done[ev["agent_id"]] = max(done.get(ev["agent_id"], 0.0), ts)
        elif op == "baseline":
            baseline = max(baseline, ts)
    return {"rows": rows, "done": done, "baseline": baseline, "declared": declared, "drops": drops}


def other_open_rows(events, sid: str) -> int:
    return sum(len(fold(events, s)["rows"]) for s in {ev["session"] for ev, _ in events} - {sid})


# --- markers ---------------------------------------------------------------------------------------------
def marker_file(root, sid: str) -> Path:
    return Path(root) / "lanes" / "started" / sid


def record_start(root, session_id: str, agent_id: str, now: float | None = None) -> None:
    """Append one SubagentStart marker line (the SubagentStart hook calls this). Raises OSError and ValueError."""
    if not SESSION_ID.fullmatch(session_id or "") or not re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", agent_id or ""):
        raise ValueError("session id or agent id not usable")
    append_line(marker_file(root, session_id), {"agent_id": agent_id, "ts": time.time() if now is None else now})


def read_markers(root, sid: str) -> dict:
    """{agent id: first start time} from this session's marker file (missing: empty)."""
    out = {}
    try:
        lines = marker_file(root, sid).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and isinstance(rec.get("agent_id"), str) and isinstance(rec.get("ts"), (int, float)):
            out.setdefault(rec["agent_id"], float(rec["ts"]))
    return out


# --- transcripts -----------------------------------------------------------------------------------------
def first_record(path) -> dict | None:
    try:
        with open(path, "rb") as fh:
            line = fh.readline(4 * 1024 * 1024)
        rec = json.loads(line.decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def tail_records(path, size: int = TAIL_BYTES) -> list[dict]:
    try:
        with open(path, "rb") as fh:
            start = max(0, fh.seek(0, 2) - size)
            fh.seek(start)
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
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


def is_user_input(rec: dict) -> bool:
    """A record of the user typing: not meta, not a sidechain, not a tool result, not a notification."""
    if rec.get("type") != "user" or rec.get("isMeta") is True or rec.get("isSidechain") is True:
        return False
    if origin_kind(rec) not in (None, "human"):
        return False
    content = content_of(rec)
    if isinstance(content, str):
        return not content.lstrip().startswith("<task-notification>")
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "text" for b in content)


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


def turn_facts(transcript, last_message) -> dict:
    """{"inputs": [user input times], "text": normalized main assistant text of this turn (after the last user
    input), with the AskUserQuestion inputs and the last message}."""
    recs = tail_records(transcript, MAIN_TAIL_BYTES) if transcript else []
    inputs, last = [], -1
    for i, rec in enumerate(recs):
        if is_user_input(rec):
            last = i
            ts = parse_ts(rec.get("timestamp"))
            if ts is not None:
                inputs.append(ts)
    texts = []
    for rec in recs[last + 1:]:
        if rec.get("type") != "assistant" or rec.get("isSidechain") is True:
            continue
        content = content_of(rec)
        texts.append(text_of(content))
        for block in content if isinstance(content, list) else ():
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "AskUserQuestion":
                texts += strings_in(block.get("input"))
    if isinstance(last_message, str):
        texts.append(last_message)
    return {"inputs": inputs, "text": normalize("\n".join(texts))}


# --- lanes -----------------------------------------------------------------------------------------------
def mtime(path) -> float | None:
    try:
        return Path(path).stat().st_mtime
    except OSError:
        return None


def read_lanes(session_dir, *, now: float, stale_minutes: int, markers=None, at_stop=False,
               background_tasks=None) -> tuple[list[dict], list[str]]:
    """(lanes of this session's main thread, notices). Each lane: agent_id, name, description, teammate, shape,
    state (running, stale, returned, unjudged), reason, started, returned_at, transcript."""
    lanes, notices, metas = [], [], {}
    folder = Path(session_dir) if session_dir else None
    if folder is not None and folder.is_dir():
        for meta_path in sorted(folder.glob("agent-*.meta.json")):
            metas[meta_path.name[len("agent-"):-len(".meta.json")]] = meta_path
    running_ids = None
    if at_stop:
        if isinstance(background_tasks, list):
            running_ids = {t.get("id") for t in background_tasks if isinstance(t, dict) and t.get("status") == "running"}
        else:
            notices.append("lane check could not judge: the stop input has no background_tasks list; running "
                           "background lanes are judged by their transcripts")
    for aid, meta_path in metas.items():
        transcript = meta_path.with_name(f"agent-{aid}.jsonl")
        lane = {"agent_id": aid, "name": None, "description": None, "teammate": False, "shape": None,
                "state": UNJUDGED, "reason": "", "started": None, "returned_at": None, "transcript": transcript}
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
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
        if lane["teammate"]:
            state, returned_at = RUNNING, None
            for rec in tail_records(transcript):
                if is_prompt(rec):
                    state, returned_at = RUNNING, None
                elif is_end_turn(rec):
                    state, returned_at = RETURNED, parse_ts(rec.get("timestamp"))
            lane["state"], lane["returned_at"] = state, returned_at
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
    for aid, ts in (markers or {}).items():
        if aid in metas:
            continue
        lane = {"agent_id": aid, "name": None, "description": None, "teammate": False, "shape": None,
                "state": UNJUDGED, "reason": "starting", "started": ts, "returned_at": None, "transcript": None}
        if now - ts > START_GRACE:
            lane["reason"] = f"no meta {int((now - ts) // 60)} min after SubagentStart"
            notices.append(f"lane check could not judge: {aid}: {lane['reason']}")
        lanes.append(lane)
    return lanes, notices


def find_lane(lanes, target: str, after: float | None = None):
    """The lane `target` names: meta name, agent id prefix a<name>-, description, agent id; a running lane first,
    then the newest start. With `after`, only lanes that started then or later."""
    if not target:
        return None
    pool = [l for l in lanes if after is None or (l["started"] is not None and l["started"] >= after)]
    for test in (lambda l: l["name"] == target, lambda l: l["agent_id"].startswith(f"a{target}-"),
                 lambda l: l["description"] == target, lambda l: l["agent_id"] == target):
        hits = [l for l in pool if test(l)]
        if hits:
            return max(hits, key=lambda l: (l["state"] == RUNNING, l["started"] or 0.0))
    return None


def lane_label(lane: dict) -> str:
    return lane["name"] or lane["description"] or lane["agent_id"]


# --- context ---------------------------------------------------------------------------------------------
class Context:
    """Everything a judgment reads, gathered once: this session's ledger, its lanes, and (for user blockers) the
    main transcript facts."""

    def __init__(self, sid, *, cwd, root, home, settings, now=None, session_dir=None, transcript=None,
                 at_stop=False, background_tasks=None, last_message=None, events=None):
        self.sid, self.root, self.home = sid, Path(root), Path(home)
        self.settings = settings
        self.now = time.time() if now is None else now
        self.at_stop = at_stop
        top = sibling("rules_layer").git_layers(Path(cwd))[0]
        self.cwd = Path(cwd)
        self.top = Path(top) if top else Path(cwd)
        self.key = project_key(cwd)
        self.ledger = ledger_file(self.root, self.key)
        self.events = read_events(self.ledger) if events is None else events
        self.folded = fold(self.events, sid)
        self.rows = self.folded["rows"]
        self.markers = read_markers(self.root, sid)
        self.lanes, self.notices = read_lanes(session_dir, now=self.now, stale_minutes=settings["stale-minutes"],
                                              markers=self.markers, at_stop=at_stop,
                                              background_tasks=background_tasks)
        self.bound, self.waiting = {}, {}
        for name, row in self.rows.items():
            lane = find_lane(self.lanes, name, after=row["created"] - 1)
            if lane is not None:
                self.bound[name] = lane
            else:
                self.waiting[name] = row
        self.transcript, self.last_message = transcript, last_message
        self._turn = None
        self._prompts = {}

    @property
    def turn(self) -> dict:
        if self._turn is None:
            self._turn = turn_facts(self.transcript, self.last_message)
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
                        if isinstance(path, str):
                            written.append(path)
            self._prompts[aid] = (prompt, written)
        return self._prompts[aid]

    def unjudged_lanes(self) -> list[dict]:
        return [l for l in self.lanes if l["state"] == UNJUDGED]


# --- paths -----------------------------------------------------------------------------------------------
PATH_TOKEN = re.compile(r"[^\s`'\"()<>\[\]{},;|*]+")
BARE_FILE = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z][A-Za-z0-9]{0,7}")


def absolute(ctx, text: str) -> str:
    text = text.strip()
    if text.startswith("~/"):
        p = ctx.home / text[2:]
    else:
        p = Path(text)
        if not p.is_absolute():
            p = ctx.top / p
    return os.path.normpath(str(p)).replace("\\", "/")


def prompt_paths(ctx, prompt: str) -> list[str]:
    out = []
    for tok in PATH_TOKEN.findall(prompt):
        tok = tok.rstrip(".:!?")
        if "://" in tok or not tok:
            continue
        if "/" in tok or BARE_FILE.fullmatch(tok):
            out.append(absolute(ctx, tok))
    return out


def inside(outer: str, inner: str) -> bool:
    return inner == outer or inner.startswith(outer.rstrip("/") + "/")


def too_broad(ctx, path: str) -> bool:
    """The project toplevel, a folder above it, the home folder or the root: no path at all."""
    top = os.path.normpath(str(ctx.top)).replace("\\", "/")
    home = os.path.normpath(str(ctx.home)).replace("\\", "/")
    return inside(path, top) or path in (home, "/")


def shared(ctx, path: str) -> bool:
    top = os.path.normpath(str(ctx.top)).replace("\\", "/")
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
    if kind == "declared":
        if len(normalize(ev)) < MIN_TEXT:
            return INVALID, f"declared: shorter than {MIN_TEXT} characters", None
        until = row["last"] + s["declared-minutes"] * 60
        if ctx.now > until:
            return INVALID, f"declared: expired at {clock(until)} ({s['declared-minutes']} min)", None
        return OK, "", until
    if kind == "busy":
        changed = mtime(ev) if ev else None
        if changed is None or not Path(ev).is_file():
            return INVALID, f"busy: no such log file {ev!r}", None
        until = changed + s["busy-minutes"] * 60
        if ctx.now > until:
            return INVALID, f"busy: {ev} unchanged for {int((ctx.now - changed) // 60)} min", None
        return OK, "", until
    if kind == "user":
        if len(normalize(ev)) < MIN_TEXT:
            return INVALID, f"user: the question is shorter than {MIN_TEXT} characters", None
        if any(t > row["last"] for t in ctx.turn["inputs"]):
            return INVALID, "user: the user answered after it; defer it again with the next question", None
        if ctx.at_stop and normalize(ev) not in ctx.turn["text"]:
            return INVALID, "user: the question is not in this turn's report or AskUserQuestion", None
        return OK, "", None
    # lane, files
    if ev == row["name"]:
        return INVALID, f"{kind}: the row names itself", None
    lane = find_lane(ctx.lanes, ev)
    if (lane is None or lane["state"] != RUNNING) and ev in ctx.waiting and kind == "lane":
        if b.get("needs"):
            return INVALID, f"lane: --needs needs a dispatched lane; {ev} is a waiting row", None
        if ev in seen:
            return INVALID, f"lane: cycle through {ev}", None
        if depth + 1 > MAX_DEPTH:
            return INVALID, f"lane: chain deeper than {MAX_DEPTH}", None
        status, why, until = judge_row(ctx, ctx.waiting[ev], depth + 1, seen + (row["name"],))
        if status == OK:
            return OK, "", until
        return status, f"lane: waiting row {ev} does not hold ({why})", None
    if lane is None:
        if ctx.unjudged_lanes():
            return UNJUDGED, f"{kind}: {ev} may be a lane that could not be judged", None
        return INVALID, f"{kind}: no lane or waiting row named {ev!r} in this session", None
    if lane["state"] == UNJUDGED:
        return UNJUDGED, f"{kind}: {ev} could not be judged ({lane['reason']})", None
    if lane["state"] != RUNNING:
        why = f" ({lane['reason']})" if lane["reason"] else ""
        return INVALID, f"{kind}: {ev} is {lane['state']}{why}", None
    prompt, written = ctx.lane_files(lane)
    if kind == "lane":
        needs = b.get("needs")
        if needs and needs not in prompt:
            return INVALID, f"lane: --needs {needs} is not in {ev}'s prompt", None
        return OK, "", None
    met = overlap(ctx, row.get("files") or [], prompt_paths(ctx, prompt) + written)
    if not met:
        return INVALID, f"files: none of the row's files meets {ev}'s files (shared files left out)", None
    return OK, "", None


def judge_new(ctx, name: str, blockers, files=None) -> tuple[str, str]:
    """(ok | invalid | unjudged, reason) of an add or defer before it is written: the same judgment, with a declared
    blocker past its renewals invalid."""
    row = {"name": name, "created": ctx.now, "last": ctx.now, "blockers": list(blockers), "files": list(files or [])}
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


def unhandled(ctx) -> list[dict]:
    """Background lanes that returned after their last done and the last baseline."""
    out = []
    for lane in ctx.lanes:
        if lane["state"] != RETURNED or lane["shape"] != "background" or lane["returned_at"] is None:
            continue
        handled = max(ctx.folded["done"].get(lane["agent_id"], 0.0), ctx.folded["baseline"])
        if lane["returned_at"] > handled:
            out.append(lane)
    return out


def evaluate(ctx) -> dict:
    """{"invalid": [(row name, reason)], "unhandled": [lane], "notices": [text]} for this session."""
    invalid = []
    for name, row in ctx.waiting.items():
        status, why, _ = judge_row(ctx, row)
        if status == INVALID:
            invalid.append((name, why))
    return {"invalid": invalid, "unhandled": unhandled(ctx), "notices": list(ctx.notices)}


# --- the table's end line ----------------------------------------------------------------------------------
def footer_pattern(template: str):
    parts = re.split(r"(\{N\}|\{HH:MM\})", template)
    return re.compile("".join(r"\d+" if p == "{N}" else r"\d{1,2}:\d{2}" if p == "{HH:MM}" else re.escape(p)
                              for p in parts))


def footer_problem(text, current: str, templates) -> str | None:
    """None, or why the table end line in `text` (outside code fences) is not the ledger's current output."""
    if not isinstance(text, str) or not text:
        return None
    patterns = [footer_pattern(t) for t in templates]
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced or not any(p.search(line) for p in patterns):
            continue
        m = re.search(r"\bledger ([0-9a-f]{12})\b", line)
        if not m:
            return ("the remaining-work table end line has no `ledger <hash>`: paste the `devenv_engine.py lanes "
                    "table` output instead of a hand-written table")
        if m.group(1) != current:
            return (f"the table end line's ledger {m.group(1)} is not the current {current}: run "
                    f"`devenv_engine.py lanes table` again and paste it")
    return None


# --- the stop --------------------------------------------------------------------------------------------
def stop_verdict(data: dict, *, root, home, settings=None, now=None, since=None) -> dict:
    """The lane part of a main-session Stop. Returns {"active", "block": [lines], "reason": text or None,
    "notices": [lines], "hash"}. Inactive (nothing read beyond the signals, nothing written) for a subagent stop,
    `off`, or when none of these holds: a SubagentStart marker of this session, a meta of a main-thread lane, a
    ledger event of this session, a table end line in the last message. `since` (the previous stop's time) picks
    the drops to show. Raises on unexpected input; the caller keeps its own output."""
    out = {"active": False, "block": [], "reason": None, "notices": [], "hash": None}
    path = str(data.get("transcript_path") or "")
    if data.get("agent_id") or "/subagents/" in path.replace("\\", "/"):
        return out
    sid = data.get("session_id")
    cwd = data.get("cwd")
    if not isinstance(sid, str) or not SESSION_ID.fullmatch(sid) or not path or not isinstance(cwd, str):
        return out
    if settings is None:
        settings = load_settings(cwd, home)[0]
    if settings["off"]:
        return out
    now = time.time() if now is None else now
    last = data.get("last_assistant_message") if isinstance(data.get("last_assistant_message"), str) else ""
    transcript = Path(path)
    session_dir = transcript.with_suffix("") / "subagents"
    events = read_events(ledger_file(root, project_key(cwd)))
    mine = any(ev["session"] == sid for ev, _ in events)
    lane_meta = False
    if session_dir.is_dir():
        for meta_path in session_dir.glob("agent-*.meta.json"):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeDecodeError):
                lane_meta = True
                break
            if not (isinstance(meta, dict) and meta.get("parentAgentId")):
                lane_meta = True
                break
    footer_seen = footer_problem(last, "", settings["footers"]) is not None
    if not (read_markers(root, sid) or lane_meta or mine or footer_seen):
        return out
    ctx = Context(sid, cwd=cwd, root=root, home=home, settings=settings, now=now, session_dir=session_dir,
                  transcript=transcript, at_stop=True, background_tasks=data.get("background_tasks"),
                  last_message=last, events=events)
    found = evaluate(ctx)
    current = ledger_hash(events, sid)
    block = [f"waiting row {name}: {why}" for name, why in found["invalid"]]
    block += [f"returned lane {lane_label(l)}: not handled (`devenv_engine.py lanes done {lane_label(l)}` after "
              f"handling it)" for l in found["unhandled"]]
    problem = footer_problem(last, current, settings["footers"])
    if problem:
        block.append(problem)
    notices = found["notices"]
    if since is not None:
        notices += [f"lane dropped: {ev.get('name')} ({ev.get('note') or 'no note'})"
                    for ev in ctx.folded["drops"] if float(ev["ts"]) > since]
    out.update(active=True, block=block, notices=notices, hash=current)
    if block:
        out["reason"] = (f"[devenv] lane check: {len(block)} problem(s) before this turn can end:\n"
                         + "\n".join(f"- {line}" for line in block) + "\n" + WAYS_OUT)
    return out
