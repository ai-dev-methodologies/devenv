#!/usr/bin/env python3
"""Stop hook: a `context N%` notice from the warn level, and a stop block that asks for a handoff from the block
level, so a session hands off before the harness compacts it; then the lane check (see `Lane check`). It works
whether lean mode is on or off.

  hook_context.py [--root DIR]

Reads one Stop input (JSON object) on stdin.

Usage: the last main-thread assistant record with a `usage` object in the transcript tail (`transcript_path`;
sidechain records and the `<synthetic>` model are skipped) gives
input_tokens + cache_creation_input_tokens + cache_read_input_tokens, the same sum Claude Code divides by the
window for its own context percentage, rounded half up. The Stop input carries no window size, so the window
is, in order: `window` from the user layer; LARGE_WINDOW when the model id has `[1m]`, when any usage in the
read tail is over STANDARD_WINDOW, or when the canonical model id (canonical_model: no provider prefix or suffix)
is `claude-<family>-<major>` with a major version of 5 or more, or opus or sonnet from 4.6 on; else
STANDARD_WINDOW. When the usage cannot be found (no path, no file, no usage record in the tail),
the stop passes and one `hook_context: context usage unknown (...)` line goes to stderr.

Levels (rules_layer.context_guard, `## context-guard` in ~/.claude/devenv.local.md; user layer only):
- under `warn` (70): nothing. A remembered notice step is cleared, and so are the block count and the record of the
  last block (a new fill cycle starts, see below), so the next rise notices and blocks again.
- `warn` up to `block`: `{"systemMessage": "context N%"}` once per 10% step (70, 80, 90); never a block.
- `block` (94 by default, lowered by levels() to COMPACT_MARGIN points before Claude Code's auto-compaction:
  window - min(max output, 20000) - 13000, the window narrowed by `autoCompactWindow` from ~/.claude/settings.json
  `modelSettings.<model>` or its top level; 94 on a 1,000,000-token window, 81 on 200,000; `warn` moves 10 points
  below a lowered block; an unreadable settings file or a value not understood uses the window's own
  compaction point and warns on stderr) and over:
  `{"decision": "block", "reason": ...}` naming the level used and asking for /devenv:handoff and the end of the
  turn, at most `max-blocks` (2) times per fill cycle. No block when a handoff file of this session
  (*-session.tmp in sessions/ of the handoff folder of the input's `cwd` while that folder's state is `ok`, none
  while it is refused, ~/.claude/handoffs/*-session.tmp outside git or without a `cwd`, with
  `**Session:** <session_id>` in its head) was written in the last
  FRESH_SECONDS before the first block, or after the last block while usage is less than RISE_POINTS above the
  blocked level. The stop of a turn after the blocked one that such a handoff lets pass says so once per block, as
  `{"systemMessage": "context N%: ..."}` with the usage that blocks again; a pass at `max-blocks` says nothing.
- `off: true`: nothing at all.
A fill cycle ends when a stop reads usage under the warn level in effect (`warn`, moved below a lowered `block` by
levels(); a compaction or /clear emptied the context): the cycle's state (blocks, blocked_at, blocked_pct, step) is
then cleared, so `max-blocks` and the handoff check count per fill cycle, not per session. A read from the warn level
up to `block`, a read that cannot be made, and a stop that passes before the context part reads its state (`agent_id`,
an abort, a context-limit end, `off: true`, `stop_hook_active`) leave the state as it was.
Always passed: an `agent_id` (a subagent or an in-process teammate; the stop is for the main session), and a stop
whose reason fields name a user abort or a context-limit end (they are read when present, as the reference hook
does). `stop_hook_active` true (the turn already continues because of a Stop hook) passes the context part; the
usage is still read so the lane check below stays out at the block level. Measured
on Claude Code 2.1.321 (headless): the main Stop input holds session_id, transcript_path, cwd, prompt_id,
permission_mode, effort, hook_event_name, stop_hook_active, last_assistant_message, background_tasks and
session_crons; `agent_id` and abort or limit fields do not come, and a subagent's end calls SubagentStop only.

The turn's last assistant record is written after Stop starts (measured, 2.1.321 headless). When
`last_assistant_message` is set, the hook re-reads the transcript tail every WAIT_STEP seconds, for at most
WAIT_MAX, until its last assistant text equals that message; if it never does, it judges on what it read and
prints one `transcript stale` line on stderr. Without that field it reads once.

State: <state folder>/context-guard/<session key>.json {"blocks", "blocked_at", "blocked_pct", "step"}, one file per
session so parallel sessions never write the same file; files older than PRUNE_SECONDS are removed on write. The
session key is the session id when it is a safe file name, else a digest of the transcript path. When the
state cannot be written the stop is not blocked (stderr says so), so a broken state folder can never block
every turn. The line of a pass after a block is recorded apart, in <session key>.told beside it (the `blocked_at` of
the block it was said for), so such a pass writes no state file; that write removes only `.told` files older than
PRUNE_SECONDS whose session has no state file, and a record that cannot be read or written changes no answer: the line
may repeat. A block whose state cannot be written removes every `.told` file and writes once more, so the records never
take the room a block needs.

Lane check (lane_ledger.stop_verdict), after the context part and only when usage is under the block level: the
waiting rows of this session without a holding blocker, the background lanes that returned and were not marked
done (a return the return gate recorded counts until a stop showed its head: such a block carries the heads of up
to three returns and, right before it goes out, writes a shown record for each, lane_ledger.record_shown; a stop past
the cap or without a count file writes none), and a table end line in this turn's main text without the ledger's
current hash block the stop. Such returns alone do not: when they are the only problem and the evidence check found no
reason to block, the stop passes with one notice line (lane_ledger.returned_notice), no shown record and the turn's
count as it was, and a count file it cannot read or write is not named. It is on
only when the session has a SubagentStart marker, a main-thread lane meta, a ledger event, or a table end line in
the last message; `## lane-ledger` `off: true` in the user layer turns it off (`## context-guard` `off` does
not). A block is `{"decision": "block", "reason": ...}` ending in `(lane block N of 3 this turn)`; a context notice
in the same stop goes into the same object as `systemMessage`. Per turn it blocks at most LANE_BLOCKS times; the
next stop passes with `[devenv] lane check blocked 3 times this turn; unresolved: <names>. It blocks again next
turn.` The turn is the transcript's last turn start record (a user input, a task notification, a scheduled, peer
or teammate prompt; a stop hook's feedback continues the turn), so the count holds whether `stop_hook_active`
stays true or not after the model calls tools; without such a record in the tail, a chained stop or one within
LANE_TURN_SECONDS of a counted block is the same turn. Count file: <state folder>/lanes/stop/<session id>.json
{"turn", "count", "last_stop"}; when it cannot be written the lane check does not block. Drops since the last
stop and the lane check's own `lane check could not judge: ...` lines are notices. An error inside the lane
check prints one `hook_context: lane check error ...` line on stderr and a `[devenv] lane check error ...`
systemMessage, and keeps the context output; a count file that cannot be written passes a stop it would block with a
`[devenv] lane check could not record its block count ...` systemMessage. Both repeat on every such stop. Close lines
(lane_ledger.text_closes: a line of its own in this turn's main text that starts with `lane-close: ` and goes on with
the arguments of done, pending, add, defer or drop) are written to the ledger before the lane check judges, and one
in the last message also turns the check on: an applied line is a notice, a refused one blocks like a row, a close
is never counted as a block, and the stop after the cap still reads them. The idle check (lane_ledger.idle_problem: a
background shell running while no lane runs and the ledger holds no waiting record) blocks as `main idle` and counts
in the same LANE_BLOCKS per turn.
The cite notice (lane_ledger.cite_notices: a rules file line the last message cites as path.md:line without holding
that whole line) is a `lane check: cite: ` notice in `systemMessage`, shown in a session with no lane signal too. It
never blocks and is never counted.

Evidence check (evidence_seal.check, see that module for the files and how they are compared), after the context
part and before the lane check, only when usage is under the block level and the context part did not block (a
subagent, an abort or a context-limit end skips it too); the seal is then left as it was and the next stop
compares, so a session that ends in that state is never compared again. A change since the seal blocks the stop
once: `{"decision": "block", "reason": ...}` naming each change, before a lane block's reason when both block;
notices go into one `systemMessage` in context, evidence, lane order. At most one evidence block per turn: a change
found after the check blocked a stop of the same turn is a notice, and that stop keeps the seal (but for a digest of
the user layer the seal did not know), so the next turn's first stop blocks on it; a lost seal is outside this cap.
Every other compared stop writes a new seal (<state
folder>/evidence-seal/<session id>.json), so a change is reported once. A seal that is gone or damaged is itself a
change; a session whose start could not write one (its `.unsealed` marker) or whose seal another session pruned
gets a `could not compare` notice instead, and the removal of a transcript whose sealed mtime is near the cleanup
period (Claude Code's cleanup) is a notice. A seal that cannot be written turns the block into a notice, so one
change never blocks every stop; an error inside the check prints one `hook_context: evidence check error ...`
line on stderr and a systemMessage, and keeps the seal.
Either notice says `this stop passes` only when the lane check does not block it. A stop with a change or a notice
is recorded with events.record("evidence_change", changes, blocked, capped, lost, cleanup, unwritten, and one
count per change name and per watched kind, such as removed, seal_lost or fixed_kind) (developer mode only).

Report turn (end_report_turn), after the parts above, only when they did not block, without an `agent_id`, and lean
mode on or off: the stop removes this session's report-turn marker (<state folder>/report-turn/<session id>.json,
written by hook_prompt.py, read by hook_read.py), so the main thread's Read restriction of a report turn ends with the
turn, unless the turn is not over yet. A marker whose `at` (T) is not a finite number, or is REPORT_TURN_SECONDS old or
more, is removed without judging. Otherwise it stays when a lane of this session (lane_ledger.read_lanes at the stop,
with the SubagentStart markers and `background_tasks`) is active at or after T (the latest of its `started`, the first
record or, without a meta, the SubagentStart marker, and its transcript's prompt records) and is running, stale or
unjudged; or is active at or after
T, returned, is not a foreground lane, and no turn start record of the main transcript (lane_ledger.is_turn_start)
comes at or after its return; or was named in a SendMessage `to` of a main-thread assistant record at or after T that
is later than the lane's activity (woken, its prompt not written yet), unless the lane returned at or after that
record and a turn start record comes at or after its return; or when `background_tasks` lists a running
subagent that is no lane. It stays with one `hook_context: report-turn ...` stderr line when the stop cannot be judged:
no `transcript_path`, an unreadable SubagentStart marker file, an error while reading the lanes, a lane that is not
returned and has no activity time, or a main transcript tail that does not reach back to T. The `## lane-ledger` and
`## project-off` settings do not change this judgement. A marker is removed only when its folder is a real folder and
it is a regular file (both seen with lstat); any other place is left with one stderr line, and a missing one is
silence. An error inside this part prints one stderr line and keeps the stop's output and exit code.

While developer mode is on, each stop judged here leaves one line with its reason codes (usage_log.verdict) once the
answer is out; a stop with `stop_hook_active` true has `retry` in it, whether it passes or blocks. A stop no check
judged leaves none: the context check is off, the evidence check skipped it and the lane check was not active.

`--home DIR` (tests and replay only) replaces the home folder for the user rules layer, the handoffs folder,
settings.json, the lane check (its `## lane-ledger` and `## project-off` values and the session folder search) and
the evidence check's home folder.
`--root DIR` (tests and replay only; no environment variable changes it) replaces the state folder
~/.claude/state. The user rules layer and the handoffs folder follow the home folder.
Exit codes: 0 with no output (pass) or one JSON object. Input that is not a JSON object or an internal error
prints one `hook_context: ...` line on stderr and exits 1: a non-blocking error the harness shows, so the
stop goes ahead and the failure is visible. Exit 2 is never used (it would block the stop).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import stat
import sys
import tempfile
import time
from pathlib import Path

LANE_BLOCKS = 3  # lane blocks per turn (user decision D2); the next one passes with a notice
LANE_TURN_SECONDS = 600  # without a turn start record, stops this close together count as one turn
STANDARD_WINDOW = 200_000
LARGE_WINDOW = 1_000_000
# Measured on Claude Code 2.1.321: `modelUsage.contextWindow` is 1,000,000 for the 5-generation sonnet, haiku,
# opus and top models, with `maxOutputTokens` 128,000 (so min(max output, 20000) in the compaction point is 20000).
LARGE_MAJOR = 5
# 4-generation models with a 1,000,000-token window (claude-api model table): opus and sonnet from 4.6 on.
LARGE_FOUR = {"opus": 6, "sonnet": 6}
MODEL_RE = re.compile(r"^claude-([a-z]+)-(\d+)(?:-(\d+))?$")
PROVIDER_RE = re.compile(r"^(?:[a-z]{2,6}\.)?anthropic\.")  # Bedrock: anthropic.<id>, us.anthropic.<id>, ...
# Claude Code compacts at window - min(max output tokens, COMPACT_OUTPUT) - COMPACT_RESERVE (read in the 2.1.321
# executable). The hook does not know the max output; 20,000 or more is the case for current models, and a
# smaller one only moves compaction later. The block stays COMPACT_MARGIN points before that point.
COMPACT_OUTPUT = 20_000
COMPACT_RESERVE = 13_000
COMPACT_MARGIN = 2
AUTO_COMPACT_RANGE = (100_000, 1_000_000)
RISE_POINTS = 5  # a handoff after a block covers usage up to this many points above the blocked one
# Measured on Claude Code 2.1.321 (headless): Stop runs before the turn's last assistant record is written; it
# appeared within 1.5 s. The hook re-reads every WAIT_STEP seconds for at most WAIT_MAX seconds, far under the
# command hook timeout (hooks.json sets none, so Claude Code's default applies).
WAIT_STEP = 0.1
WAIT_MAX = 2.0
TAIL_FIRST = 256 * 1024
TAIL_MAX = 8 * 1024 * 1024
HEAD_BYTES = 8192
FRESH_SECONDS = 600
PRUNE_SECONDS = 7 * 24 * 3600
SAFE_KEY = re.compile(r"[A-Za-z0-9_-]{1,128}")
SESSION_LINE = re.compile(r"^\*\*Session:\*\*\s*`?([^`\s]+)`?\s*$")
ABORT_EXACT = ("aborted", "abort", "cancel", "interrupt")
ABORT_PARTS = ("user_cancel", "user_interrupt", "ctrl_c", "manual_stop")
LIMIT_PARTS = ("context_limit", "context_window", "context_exceeded", "context_full", "max_context",
               "token_limit", "max_tokens", "conversation_too_long", "input_too_long")
REASON_FIELDS = ("stop_reason", "stopReason", "end_turn_reason", "endTurnReason", "reason")


class ArgumentError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse exits 2 by default, which would block the stop
        raise ArgumentError(message)


class Refusal(str):
    codes = ()  # its reason codes (usage_log.REASONS), read at the exit; the text prints as it is


def coded(codes, text):
    """`text` with the reason codes `codes`."""
    text = Refusal(text)
    text.codes = tuple(codes)
    return text


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_{name}", Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def warn(text):
    print(f"hook_context: {text}", file=sys.stderr)


# --- stop reasons --------------------------------------------------------------------------------------
def reasons(data):
    return [re.sub(r"[\s-]+", "_", v.strip().lower()) for v in (data.get(k) for k in REASON_FIELDS)
            if isinstance(v, str) and v.strip()]


def user_abort(data):
    if data.get("user_requested") is True or data.get("userRequested") is True:
        return True
    return any(r in ABORT_EXACT or any(p in r for p in ABORT_PARTS) for r in reasons(data))


def context_limit_stop(data):
    return any(p in r for r in reasons(data) for p in LIMIT_PARTS)


# --- usage ---------------------------------------------------------------------------------------------
def usage_tokens(record):
    """(tokens, model) of a main-thread assistant record with usage, else None."""
    if not isinstance(record, dict) or record.get("type") != "assistant" or record.get("isSidechain") is True:
        return None
    message = record.get("message")
    if not isinstance(message, dict) or message.get("model") == "<synthetic>":
        return None
    usage = message.get("usage")
    if not isinstance(usage, dict):
        return None
    parts = [usage.get(k, 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")]
    if "input_tokens" not in usage or not all(isinstance(p, int) and not isinstance(p, bool) and p >= 0
                                              for p in parts):
        return None
    model = message.get("model")
    return sum(parts), model if isinstance(model, str) else ""


def record_text(record):
    """The text of a main-thread assistant record (its text blocks joined), else None."""
    if not isinstance(record, dict) or record.get("type") != "assistant" or record.get("isSidechain") is True:
        return None
    message = record.get("message")
    if not isinstance(message, dict) or message.get("model") == "<synthetic>":
        return None
    content = message.get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    parts = [b.get("text") for b in content if isinstance(b, dict) and b.get("type") == "text"
             and isinstance(b.get("text"), str)]
    return "\n".join(parts) if parts else None  # Claude Code joins text blocks with a newline


def last_text(path):
    """The text of the last main-thread assistant record with text in the transcript tail, or None."""
    try:
        size = os.path.getsize(path)
        with load_sibling("devenv_state").regular_open(path) as fh:  # a FIFO raises OSError instead of blocking
            start = max(0, size - TAIL_FIRST)
            fh.seek(start)
            lines = fh.read(size - start).decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for ln in reversed(lines[1:] if start else lines):
        try:
            text = record_text(json.loads(ln))
        except (ValueError, RecursionError):
            continue
        if text is not None:
            return text
    return None


def turn_written(path, expected, sleep=time.sleep, clock=time.monotonic):
    """True once the transcript's last assistant text is `expected` (Stop's last_assistant_message); re-reads
    every WAIT_STEP for at most WAIT_MAX seconds. False when it never appears."""
    want = expected.strip()
    deadline = clock() + WAIT_MAX
    while True:
        text = last_text(path) if isinstance(path, str) and path else None
        if text is not None and text.strip() == want:
            return True
        if clock() >= deadline:
            return False
        sleep(WAIT_STEP)


def tail_usage(path):
    """(last tokens, last model, largest tokens in the read tail) or a reason string. Reads a growing tail
    (TAIL_FIRST doubling up to TAIL_MAX) until a usage record is found."""
    if not isinstance(path, str) or not path:
        return "no transcript_path"
    try:
        size = os.path.getsize(path)
        with load_sibling("devenv_state").regular_open(path) as fh:  # a FIFO raises OSError instead of blocking
            want = TAIL_FIRST
            while True:
                start = max(0, size - want)
                fh.seek(start)
                lines = fh.read(size - start).decode("utf-8", "replace").splitlines()
                if start:
                    lines = lines[1:]  # a cut first line is not a record
                found = []
                for ln in lines:
                    try:
                        hit = usage_tokens(json.loads(ln))
                    except (ValueError, RecursionError):
                        continue
                    if hit is not None:
                        found.append(hit)
                if found:
                    return found[-1][0], found[-1][1], max(t for t, _ in found)
                if start == 0 or want >= TAIL_MAX:
                    return f"no usage record in the last {size - start} bytes"
                want *= 2
    except OSError as exc:
        return f"transcript unreadable ({type(exc).__name__})"


def canonical_model(model):
    """The model name Claude Code keys `modelSettings` with: no provider prefix (`us.anthropic.`), no Vertex
    `@version`, no `[1m]`, no Bedrock `-v1:0` and no date suffix."""
    text = PROVIDER_RE.sub("", model.strip().lower()).split("@", 1)[0]
    text = re.sub(r"\[1m\]$", "", text)
    text = re.sub(r"-v\d+(?::\d+)?$", "", text)
    return re.sub(r"-\d{8}$", "", text)


def window_for(model, largest, setting):
    if setting:
        return setting
    m = MODEL_RE.match(canonical_model(model))
    large = "[1m]" in model.lower() or largest > STANDARD_WINDOW
    if m:
        family, major, minor = m.group(1), int(m.group(2)), int(m.group(3) or 0)
        large = large or major >= LARGE_MAJOR or (major == 4 and minor >= LARGE_FOUR.get(family, 99))
    return LARGE_WINDOW if large else STANDARD_WINDOW


def auto_compact_window(model, home=None):
    """(tokens or None, problem or None) from ~/.claude/settings.json: `modelSettings.<model>.autoCompactWindow`
    (the key is the canonical model name), else the top-level `autoCompactWindow`. `"auto"`, a missing file or
    no such key is (None, None). Other settings files and the environment are not read."""
    path = (Path(home) if home is not None else Path.home()) / ".claude" / "settings.json"
    try:
        data = json.loads(load_sibling("devenv_state").regular_text(path))  # a FIFO raises OSError, not blocks
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as exc:
        return None, f"{path.name} unreadable ({type(exc).__name__})"
    if not isinstance(data, dict):
        return None, f"{path.name} is not an object"
    value, canon = None, canonical_model(model)
    entries = data.get("modelSettings")
    if isinstance(entries, dict):
        for key, entry in entries.items():
            if isinstance(key, str) and canonical_model(key) == canon and isinstance(entry, dict):
                value = entry.get("autoCompactWindow", value)
    if value is None:
        value = data.get("autoCompactWindow")
    return parse_window(value)


SHORT_WINDOW = re.compile(r"(\d+(?:\.\d+)?)\s*([km]?)")


def parse_window(value):
    """(tokens or None, problem or None) for an autoCompactWindow value. Read the way Claude Code 2.1.321 words
    it ("It must be 'auto', or between 100k and 1M (e.g. 500k, 200000, or 200 as shorthand)"): an integer, an
    integral float, or a string with `k` or `m`, or a bare number up to 1000 meaning thousands. `auto` or no value
    is no override. Its settings schema takes integers only and drops anything else, so reading a string here
    can only move the block earlier, never later."""
    if value is None or (isinstance(value, str) and value.strip().lower() == "auto"):
        return None, None
    tokens = None
    if isinstance(value, bool):
        tokens = None
    elif isinstance(value, (int, float)):
        tokens = value * 1000 if value <= 1000 else value
    elif isinstance(value, str):
        m = SHORT_WINDOW.fullmatch(value.strip().lower())
        if m:
            number, unit = float(m.group(1)), m.group(2)
            tokens = number * {"k": 1000, "m": 1_000_000, "": 1000 if number <= 1000 else 1}[unit]
    low, high = AUTO_COMPACT_RANGE
    if tokens is not None and float(tokens).is_integer() and low <= tokens <= high:
        return int(tokens), None
    return None, f"autoCompactWindow {str(value)[:20]!r} not understood"


def levels(settings, window, model, home=None):
    """(warn, block, compaction percent, problem or None). The block is the set level, lowered to COMPACT_MARGIN
    points before Claude Code's auto-compaction; warn moves 10 points below a lowered block when it would reach
    it. When the settings file cannot be read or its value is not understood (the problem), the window's own
    compaction point is used, fail-safe: the block never moves past that point."""
    warn, block = settings["warn"], settings["block"]
    override, problem = auto_compact_window(model, home)
    compact_window = min(window, override) if override else window
    compact = (compact_window - COMPACT_OUTPUT - COMPACT_RESERVE) * 100 / window
    block = max(1, min(block, int(compact) - COMPACT_MARGIN))
    if warn >= block:
        warn = max(1, block - 10)
    return warn, block, compact, problem


def percent(tokens, window):
    return max(0, min(100, (tokens * 100 * 2 + window) // (window * 2)))  # half up, like Math.round


# --- state ---------------------------------------------------------------------------------------------
def session_key(data):
    sid = data.get("session_id")
    if isinstance(sid, str) and SAFE_KEY.fullmatch(sid):
        return sid
    return "t-" + hashlib.sha1(str(data.get("transcript_path")).encode("utf-8")).hexdigest()[:16]


def state_dir(root):
    return (Path(root) if root is not None else Path.home() / ".claude" / "state") / "context-guard"


def load_state(folder, key):
    try:
        data = json.loads(load_sibling("devenv_state").regular_text(folder / f"{key}.json"))
    except (OSError, ValueError):
        return {"blocks": 0, "blocked_at": None, "blocked_pct": None, "step": None}
    blocks = data.get("blocks") if isinstance(data, dict) else None
    return {"blocks": blocks if isinstance(blocks, int) and blocks >= 0 else 0,
            "blocked_at": data.get("blocked_at") if isinstance(data.get("blocked_at"), (int, float)) else None,
            "blocked_pct": data.get("blocked_pct") if isinstance(data.get("blocked_pct"), int) else None,
            "step": data.get("step") if isinstance(data.get("step"), int) else None}


def save_state(folder, key, state):
    """True when written. Old files of other sessions are pruned on the way."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{key}.", suffix=".tmp", dir=str(folder))
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        os.replace(tmp, folder / f"{key}.json")
    except OSError as exc:
        warn(f"state not written ({type(exc).__name__}: {exc}); stop not blocked")
        return False
    cutoff = time.time() - PRUNE_SECONDS
    for old in folder.glob("*.json"):
        try:
            if old.stat().st_mtime < cutoff:
                old.unlink()
        except OSError:
            pass
    return True


def handoff_written(session, since, home=None, cwd=None):
    """True when the handoff folder of `cwd` holds a handoff of this session modified at or after `since`: the
    sessions/ folder of the project's handoff folder while its state is `ok` (devenv_state.handoff_place), nothing
    while it is refused, and ~/.claude/handoffs when the state is `home` (outside git), when `cwd` is not given, or
    when the state cannot be judged. A new handoff of a git repository written to ~/.claude/handoffs does not count."""
    if not isinstance(session, str) or not session:
        return False
    home_folder = (Path(home) if home is not None else Path.home()) / ".claude" / "handoffs"
    folders = [home_folder]
    if isinstance(cwd, str) and cwd:
        try:
            state = load_sibling("devenv_state")
            place = state.handoff_place(cwd)
            if place["state"] == "ok":
                folders = [place["place"] / state.PLACE_SESSIONS]
            elif place["state"] != "home":
                folders = []
        except Exception:  # the folder cannot be judged: the home folder counts, as before
            folders = [home_folder]
    candidates = []
    for folder in folders:
        try:
            candidates += [p for p in folder.glob("*-session.tmp") if p.stat().st_mtime >= since]
        except OSError:
            continue
    for path in candidates:
        try:
            with load_sibling("devenv_state").regular_open(path) as fh:  # a FIFO raises OSError instead of blocking
                head = fh.read(HEAD_BYTES).decode("utf-8", "replace")
        except OSError:
            continue
        for ln in head.splitlines():
            if ln.startswith("## "):
                break
            m = SESSION_LINE.match(ln.strip())
            if m and m.group(1) == session:
                return True
    return False


# --- decision ------------------------------------------------------------------------------------------
def block_reason(pct, window, block, count, limit, configured, compact):
    level = f"block level {block}%"
    if block < configured:
        level += f", set to {configured}% and lowered to stay before auto-compaction at about {int(compact)}%"
    else:
        level += f"; auto-compaction at about {int(compact)}%"
    return (f"[devenv] Context is at {pct}% of a {window}-token window ({level}). Run "
            f"/devenv:handoff now and end the turn. Run /compact "
            f"only when the user asks for it. Do not stop running subagents or runners: list them in the "
            f"handoff. This is block {count} of {limit} for this fill cycle.")


def passed_notice(pct, blocked_pct, compact):
    """The line of a stop that a handoff written after a block lets pass: why, and when the next block comes."""
    again = None if blocked_pct is None else blocked_pct + RISE_POINTS
    if again is None or again > 100:
        then = "no further block in this fill cycle"
    else:
        then = f"blocks again at {again}%"
        if again > compact:
            then += f" (auto-compaction at about {int(compact)}% may come first)"
    return f"context {pct}%: passed, a handoff was saved after the block; {then}"


def told_before(folder, key, blocked_at):
    """True when the line of the block made at `blocked_at` is on record. The record only says whether to print the
    line; no stop passes or blocks on it."""
    try:
        return float(load_sibling("devenv_state").regular_text(folder / f"{key}.told")) == blocked_at
    except Exception:  # none, or one that cannot be read: the line is printed
        return False


def drop_records(folder):
    """Removes every `.told` record: each only keeps a line from repeating, and a block record that could not be written
    may need the room."""
    try:
        for old in folder.glob("*.told"):
            try:
                old.unlink()
            except OSError:
                pass
    except OSError:  # a folder that cannot be listed: nothing is removed
        pass


def record_told(folder, key, blocked_at):
    """Records `blocked_at` in <key>.told and removes the records past PRUNE_SECONDS whose session has no state file;
    a failure only repeats the line."""
    try:
        fd, tmp = tempfile.mkstemp(prefix=f".{key}.", suffix=".tmp", dir=str(folder))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(repr(blocked_at))
            os.replace(tmp, folder / f"{key}.told")  # a link is replaced, never written through
        except OSError:
            os.unlink(tmp)
            raise
        cutoff = time.time() - PRUNE_SECONDS
        for old in folder.glob("*.told"):
            try:
                if old.lstat().st_mtime < cutoff and not old.with_suffix(".json").exists():
                    old.unlink()
            except OSError:
                pass
    except Exception as exc:  # the stop's answer and exit code stay as decided
        warn(f"pass line not recorded ({type(exc).__name__}: {exc}); it may repeat")


def context_part(data, root, settings, home=None):
    """(output or None, usage at or over the block level). Usage is read even when `stop_hook_active` is true, so
    the lane check stays out at that level; the context output itself passes such a stop."""
    if settings["off"]:
        return None, False
    expected = data.get("last_assistant_message")
    path = data.get("transcript_path")
    waitable = isinstance(expected, str) and expected.strip() and isinstance(path, str) and os.path.isfile(path)
    if waitable and not turn_written(path, expected):
        warn(f"transcript stale: this turn's last assistant message was not in it after {WAIT_MAX:g} s; "
             "judged on the records read")
    usage = tail_usage(data.get("transcript_path"))
    if isinstance(usage, str):
        if data.get("stop_hook_active") is not True:
            warn(f"context usage unknown ({usage}); stop passed")
        return None, False
    tokens, model, largest = usage
    window = window_for(model, largest, settings["window"])
    warn_level, block, compact, problem = levels(settings, window, model, home=home)
    pct = percent(tokens, window)
    if data.get("stop_hook_active") is True:
        return None, pct >= block
    if problem:
        warn(f"{problem}; the block stays before the window's own auto-compaction point")
    folder, key = state_dir(root), session_key(data)
    state = load_state(folder, key)
    if pct >= block:
        if state["blocks"] >= settings["max-blocks"]:
            return None, True
        now = time.time()
        if state["blocked_at"] is None:  # no block yet: a handoff of the last minutes counts
            handed_off = handoff_written(data.get("session_id"), now - FRESH_SECONDS, home, data.get("cwd"))
        else:  # after a block: a later handoff counts until usage rises RISE_POINTS above the blocked level
            rose = state["blocked_pct"] is not None and pct >= state["blocked_pct"] + RISE_POINTS
            handed_off = not rose and handoff_written(data.get("session_id"), state["blocked_at"], home, data.get("cwd"))
        if handed_off:
            if state["blocked_at"] is None or state["blocks"] < 1 or told_before(folder, key, state["blocked_at"]):
                return None, True
            record_told(folder, key, state["blocked_at"])
            return {"systemMessage": passed_notice(pct, state["blocked_pct"], compact)}, True
        state.update(blocks=state["blocks"] + 1, blocked_at=now, blocked_pct=pct)
        if not save_state(folder, key, state):
            drop_records(folder)  # they may hold the room the block record needs
            if not save_state(folder, key, state):
                return None, True
            warn("state written once the pass records were removed; stop blocked")
        return {"decision": "block",
                "reason": coded(["context"], block_reason(pct, window, block, state["blocks"], settings["max-blocks"],
                                                          settings["block"], compact))}, True
    if pct >= warn_level:
        step = pct // 10
        if state["step"] == step:
            return None, False
        state["step"] = step
        save_state(folder, key, state)  # a failed write repeats the notice next turn; it never blocks
        return {"systemMessage": f"context {pct}%"}, False
    # Under warn the fill cycle is over (a compaction or /clear emptied the context): the block count and the record of
    # the last block go with the notice step, so `max-blocks` counts per fill cycle. A failed write changes nothing.
    fresh = {"blocks": 0, "blocked_at": None, "blocked_pct": None, "step": None}
    if state != fresh:
        save_state(folder, key, fresh)
    return None, False


def load_lane_state(folder, key):
    """The lane block count of this session; a missing file is no count yet. A file that cannot be read, holds no
    object, or holds one whose fields are not what the stop writes (`turn` text or null, `count` a whole number 0 or
    more, `last_stop` a number) sets "damaged", so a stop that would block says so instead of starting the count again;
    any other stop, one with returns alone too, starts it again without a word."""
    damaged, found = False, True
    try:
        data = json.loads(load_sibling("devenv_state").regular_text(folder / f"{key}.json"))  # a FIFO: damaged
    except (FileNotFoundError, NotADirectoryError):  # no count yet (a save that fails at a block then says so)
        data, found = {}, False
    except (OSError, ValueError):
        data, damaged = {}, True
    damaged = damaged or not isinstance(data, dict)
    data = data if isinstance(data, dict) else {}
    count, last, turn = data.get("count"), data.get("last_stop"), data.get("turn")
    good_count = isinstance(count, int) and not isinstance(count, bool) and count >= 0
    good_last = isinstance(last, (int, float)) and not isinstance(last, bool)
    if found and not damaged and (not good_count or not good_last or not (turn is None or isinstance(turn, str))):
        damaged = True
    return {"turn": turn if isinstance(turn, str) else None, "count": count if good_count else 0,
            "last_stop": last if good_last else None, "damaged": damaged}


def shown(lanes, verdict, session, ids, started):
    """Writes a shown record for each return record id in `ids` (lane_ledger.record_shown) right before the output
    that holds them goes out; a failure gives one stderr line, and those returns stay not shown."""
    if not ids:
        return
    try:
        lanes.record_shown(verdict["ledger"], session, ids, started)
    except Exception as exc:  # the stop's output stays as decided; the next block shows them again
        warn(f"lane check could not record a shown return ({type(exc).__name__}: {exc})")


def lane_part(data, root, home=None, started=None):
    """The lane check's output (a block and/or notices) or None. See the docstring's `Lane check` part. `started` is
    the time the lane check of this stop started, read once before the ledger (now when not given): a shown record
    written after it does not count here."""
    started = time.time() if started is None else started
    state_root = Path(root) if root is not None else Path.home() / ".claude" / "state"
    lanes = load_sibling("lane_ledger")
    session = data.get("session_id")
    if not isinstance(session, str) or not lanes.SESSION_ID.fullmatch(session):
        return None
    folder = state_root / "lanes" / "stop"
    state = load_lane_state(folder, session)
    verdict = lanes.stop_verdict(data, root=state_root, home=Path(home) if home is not None else Path.home(),
                                 since=state["last_stop"] or 0.0, now=started)
    if not verdict["active"]:
        return {"systemMessage": "\n".join(verdict["notices"])} if verdict["notices"] else None
    data["devenv_judged"] = True
    now, notices, out = time.time(), list(verdict["notices"]), None
    if verdict["codes"] == ["returned-lane"] and not data.get("devenv_evidence_blocks"):
        # finished lanes' returns are the only problem: one line, no shown record, and the turn's count as it was
        key = verdict["turn"]
        if key is not None:  # the same turn as the block below counts it
            same = state["turn"] == key
        else:
            same = data.get("stop_hook_active") is True or (
                state["turn"] is None and state["count"] > 0 and state["last_stop"] is not None
                and now - state["last_stop"] < LANE_TURN_SECONDS)
        count = state["count"] if same and not state["damaged"] else 0
        save_state(folder, session, {"turn": key, "count": count, "last_stop": now})
        return {"systemMessage": "\n".join(notices + [verdict["returned"]])}
    if verdict["block"]:
        key = verdict["turn"]
        if key is not None:  # the turn is the transcript's last turn start record, whatever stop_hook_active says
            same = state["turn"] == key
        else:  # no turn start in the read tail: chained stops, or stops close together, are one turn
            same = data.get("stop_hook_active") is True or (
                state["turn"] is None and state["count"] > 0 and state["last_stop"] is not None
                and now - state["last_stop"] < LANE_TURN_SECONDS)
        count = (state["count"] if same else 0) + 1
        if state["damaged"]:  # a broken count cannot cap the blocks: pass, say so, and start a clean file
            save_state(folder, session, {"turn": key, "count": 0, "last_stop": now})
            notices.append(f"[devenv] lane check could not read its block count in {folder}; this stop passes. "
                           f"unresolved: {', '.join(verdict['unresolved'])}")
            return {"systemMessage": "\n".join(notices)}
        if not save_state(folder, session, {"turn": key, "count": count, "last_stop": now}):
            # never a silent pass: without a count the stop cannot be capped, so it passes and says so every turn
            notices.append(f"[devenv] lane check could not record its block count in {folder}; this stop passes. "
                           f"unresolved: {', '.join(verdict['unresolved'])}")
            return {"systemMessage": "\n".join(notices)}
        if count <= LANE_BLOCKS:
            out = {"decision": "block",
                   "reason": coded(verdict["codes"],
                                   f"{verdict['reason']}\n(lane block {count} of {LANE_BLOCKS} this turn)")}
            shown(lanes, verdict, session, verdict["shown"] + verdict["unread"], started)  # the block goes out next
        else:  # past the cap nothing is shown, so nothing is recorded as shown
            notices.append(f"[devenv] lane check blocked {LANE_BLOCKS} times this turn; unresolved: "
                           f"{', '.join(verdict['unresolved'])}. It blocks again next turn.")
    else:
        shown(lanes, verdict, session, verdict["unread"], started)  # their notice lines go out with this pass
        # a failed write only repeats a drop notice next time
        save_state(folder, session, {"turn": verdict["turn"], "count": 0, "last_stop": now})
    if notices:
        out = dict(out or {}, systemMessage="\n".join(notices))
    return out


def evidence_part(data, root, home=None):
    """(result of evidence_seal.check or None, notice or None). See the docstring's `Evidence check` part."""
    state_root = Path(root) if root is not None else Path.home() / ".claude" / "state"
    try:
        seal = load_sibling("evidence_seal")
        return seal.check(data, state_root, Path(home) if home is not None else Path.home()), None
    except Exception as exc:  # the seal stays as it was; the next stop compares again
        warn(f"evidence check error ({type(exc).__name__}: {exc}); seal kept")
        return None, f"[devenv] evidence check error ({type(exc).__name__}: {exc}); seal kept"


def evidence_commit(found, root):
    """Writes the new seal; None when written, else a notice."""
    state_root = Path(root) if root is not None else Path.home() / ".claude" / "state"
    try:
        error = load_sibling("evidence_seal").commit(state_root, found["session"], found["files"],
                                                      found.get("blocked"), found.get("cleanup_days"))
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    if error is None:
        return None
    warn(f"evidence seal not written ({error})")
    return f"[devenv] evidence check could not write its seal ({error})"


def decide(data, root, home=None):
    """One output object, or None to pass. It marks `data` for the usage line (note): `devenv_judged` once a check
    judged the stop (the context check is on, the evidence check compared or failed, the lane check was active or
    failed), and `devenv_retry` when the input's `stop_hook_active` is true."""
    rules = load_sibling("rules_layer")
    settings, warns = rules.context_guard(rules.user_file(home)[0])
    for line in warns:
        warn(line)
    agent = data.get("agent_id")
    if (isinstance(agent, str) and agent) or user_abort(data) or context_limit_stop(data):
        return None
    data["devenv_judged"], data["devenv_retry"] = not settings["off"], data.get("stop_hook_active") is True
    out, high = context_part(data, root, settings, home)
    if high or (out is not None and out.get("decision") == "block"):
        return out
    found, evidence_notice = evidence_part(data, root, home)
    if found is not None or evidence_notice is not None:
        data["devenv_judged"] = True
    data["devenv_evidence_blocks"] = bool(found and found["reason"])  # as found, before the seal is written
    try:
        lane = lane_part(data, root, home)
    except Exception as exc:  # a lane check failure never removes the context output, and the user sees it
        data["devenv_judged"] = True
        warn(f"lane check error ({type(exc).__name__}: {exc}); context output kept")
        lane = {"systemMessage": f"[devenv] lane check error ({type(exc).__name__}: {exc}); this stop passes"}
    lane_blocks = (lane or {}).get("decision") == "block"
    passes = "; the evidence check does not block this stop" if lane_blocks else "; this stop passes"
    evidence_reason = None
    if found is None and evidence_notice is not None:  # an error inside the check
        evidence_notice += passes
    if found is not None:
        evidence_reason, evidence_notice = found["reason"], found["message"]
        failed = None if found["files"] is None else evidence_commit(found, root)  # None: a capped stop keeps the seal
        if failed is not None:  # without a new seal the same change would block every stop: show it, do not block
            evidence_notice = "\n".join(t for t in (failed + passes, evidence_notice, evidence_reason) if t)
            evidence_reason = None
        if found["changes"] or found["message"] or failed is not None:
            evidence_event(found, failed, root)
        if evidence_reason is not None:
            evidence_reason = coded(evidence_codes(found), evidence_reason)
    if evidence_reason is not None or evidence_notice is not None:  # context, evidence, lane: one object
        return joined(out, evidence_reason, evidence_notice, lane or {})
    if lane is None:
        return out
    if out is None:
        return lane
    merged = dict(lane)
    merged["systemMessage"] = out["systemMessage"] + ("\n" + lane["systemMessage"] if lane.get("systemMessage") else "")
    return merged


def evidence_event(found, failed, root):
    """events.record("evidence_change", ...) for the false alarm count (developer mode only); never raises."""
    counts = dict(found.get("counts") or {}, unwritten=int(failed is not None))
    if failed is not None:
        counts["blocked"] = 0
    problem = load_sibling("events").record("evidence_change", lean_on=None, root=root, **counts)
    if problem is not None:
        warn(f"evidence event not recorded ({problem})")


def evidence_codes(found):
    """The reason codes of an evidence block, every one that fits its changes: a placed file the user's baseline-skip
    list judged, any other placed file or the block of CLAUDE.md, and any other evidence file."""
    kinds = (("evidence", len(found["changes"]) > len(found["placed"])),
             ("placed-record", len(found["placed"]) > len(found["renewed"])), ("placed-listed", found["renewed"]))
    return [code for code, there in kinds if there]


def joined(out, evidence_reason, evidence_notice, lane):
    """The evidence change first, then a lane block, as one block; notices in context, evidence, lane order."""
    merged = {}
    reasons = [r for r in (evidence_reason, lane.get("reason") if lane.get("decision") == "block" else None) if r]
    if reasons:
        merged.update(decision="block", reason=coded([c for r in reasons for c in r.codes], "\n\n".join(reasons)))
    notices = [m for m in ((out or {}).get("systemMessage"), evidence_notice, lane.get("systemMessage")) if m]
    if notices:
        merged["systemMessage"] = "\n".join(notices)
    return merged


# --- report turn ---------------------------------------------------------------------------------------
LIVE_STATES = ("running", "stale", "unjudged")


def finite_number(value):
    """`value` when it is a finite int or float (not a bool), else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def report_turn_holds(data, at, state_root, now):
    """(holds, why): holds is True while the turn that set the marker at `at` is not over (see the docstring's
    `Report turn` part); why is the reason when the stop cannot be judged (holds is then True)."""
    lanes = load_sibling("lane_ledger")
    transcript = data.get("transcript_path")
    if not isinstance(transcript, str) or not transcript:
        return True, "no transcript_path"
    errors = []
    markers = lanes.read_markers(state_root, data["session_id"], errors)
    if errors:
        return True, f"SubagentStart markers unreadable ({errors[0]})"
    tasks = data.get("background_tasks")
    try:
        found, _ = lanes.read_lanes(Path(transcript).with_suffix("") / "subagents", now=now,
                                    stale_minutes=lanes.default_settings()["stale-minutes"], markers=markers,
                                    at_stop=True, background_tasks=tasks)
        activity = {lane["agent_id"]: lanes.lane_activity(lane) for lane in found}
    except Exception as exc:  # a lane that cannot be read keeps the marker
        return True, f"lanes unreadable ({type(exc).__name__}: {exc})"
    why = None
    for lane in found:
        when = activity[lane["agent_id"]]
        if when is None and lane["state"] != "returned":
            why = f"lane {lane['agent_id']} has no activity time"
        elif when is not None and when >= at and lane["state"] in LIVE_STATES:
            return True, None  # (1) started or woken in the report turn and not back
    ids = {lane["agent_id"] for lane in found}
    if isinstance(tasks, list) and any(isinstance(t, dict) and t.get("type") == "subagent"
                                       and t.get("status") == "running" and t.get("id") not in ids for t in tasks):
        return True, None  # (4) a running subagent with no lane: its time is unknown
    records, whole = lanes.tail_window(transcript, lanes.MAIN_TAIL_BYTES)
    stamps = [t for t in (lanes.parse_ts(r.get("timestamp")) for r in records) if t is not None]
    starts = [lanes.parse_ts(r.get("timestamp")) for r in records if lanes.is_turn_start(r)]
    for lane in found:
        when = activity[lane["agent_id"]]
        if lane["state"] != "returned" or lane["shape"] == "foreground" or when is None or when < at:
            continue
        back = lane["returned_at"]
        if back is None or not any(s is not None and s >= back for s in starts):
            return True, None  # (2) its return notice has not opened a main turn yet
    for rec in records:
        sent = lanes.parse_ts(rec.get("timestamp"))
        if sent is None or sent < at:
            continue
        for to in lanes.sent_to(rec):
            lane = lanes.find_lane(found, to)
            if lane is None:
                continue
            back = lane["returned_at"]
            if lane["state"] == "returned" and back is not None and back >= sent \
                    and any(s is not None and s >= back for s in starts):
                continue  # back after the message and its notice opened a turn (its prompt may be past the tail)
            if activity[lane["agent_id"]] is None or activity[lane["agent_id"]] < sent:
                return True, None  # (3) woken by a message whose prompt is not in its transcript yet
    if not whole and (not stamps or min(stamps) > at):
        why = "the main transcript tail does not reach back to the marker"
    return (True, why) if why else (False, None)


def drop_report_marker(marker: Path) -> None:
    """Removes the marker when its folder is a real folder and it is a regular file (both lstat); a missing one is
    silence, any other place one stderr line."""
    try:
        folder = os.lstat(marker.parent)
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(folder.st_mode):
        warn(f"report-turn marker not removed: {marker.parent} is not a folder (a link, FIFO or file)")
        return
    try:
        found = os.lstat(marker)
    except FileNotFoundError:
        return
    if not stat.S_ISREG(found.st_mode):
        warn(f"report-turn marker not removed: {marker} is not a regular file")
        return
    try:
        os.unlink(marker)
    except FileNotFoundError:
        pass
    except OSError as exc:
        warn(f"report-turn marker not removed ({type(exc).__name__}: {exc})")


def end_report_turn(data, root, home=None):
    """At the end of a main-thread turn: removes this session's report-turn marker unless the turn is not over (see
    the docstring's `Report turn` part). `home` is not read: the marker and the lanes live in the state folder and the
    session folder, and the `## lane-ledger` settings do not change this judgement."""
    marker = load_sibling("hook_prompt").marker_path(data.get("session_id"), root)
    if marker is None:
        return
    state = load_sibling("devenv_state")
    try:
        text = state.regular_text(marker)
    except FileNotFoundError:
        return
    except (OSError, UnicodeDecodeError):  # not a regular file or not text: the removal rule decides
        drop_report_marker(marker)
        return
    try:
        found = json.loads(text)
    except (ValueError, RecursionError):
        found = None
    at = finite_number(found.get("at")) if isinstance(found, dict) else None
    now = time.time()
    if at is None or not 0 <= now - at < load_sibling("hook_read").REPORT_TURN_SECONDS:
        drop_report_marker(marker)  # hook_read does not count this marker either
        return
    holds, why = report_turn_holds(data, at, Path(root) if root is not None else state.default_root(), now)
    if why:
        warn(f"report-turn marker kept: this stop cannot be judged ({why})")
    if not holds:
        drop_report_marker(marker)


def note(data, out, root):
    """The usage line of a stop this hook judged (usage_log.verdict)."""
    try:
        sys.stdout.flush()  # the answer leaves first: a record module that ends the process loses no block
        load_sibling("usage_log").verdict("hook_context.py", data, out, root=root)
    except BaseException:  # a broken record module, even one that exits, never changes the answer
        pass


def main(argv=None):
    try:
        parser = Parser(prog="hook_context.py", description="devenv Stop hook (context usage)")
        parser.add_argument("--root", default=None, help="state folder for tests and replay only")
        parser.add_argument("--home", default=None, help="home folder for tests and replay only")
        args = parser.parse_args(argv)
    except ArgumentError as exc:
        warn(str(exc))
        return 1
    load_sibling("devenv_state").utf8_stdin()
    try:
        data = json.loads(sys.stdin.read())
    except (ValueError, RecursionError) as exc:
        warn(f"stdin is not JSON ({type(exc).__name__}); stop not blocked")
        return 1
    if not isinstance(data, dict):
        warn("stdin is not a JSON object; stop not blocked")
        return 1
    try:
        out = decide(data, args.root, args.home)
    except Exception as exc:  # report every engine error; never exit 0 over it, never 2
        warn(f"internal error ({type(exc).__name__}: {exc}); stop not blocked")
        return 1
    agent = data.get("agent_id")
    if (out is None or out.get("decision") != "block") and not (isinstance(agent, str) and agent):
        try:
            end_report_turn(data, args.root, args.home)
        except Exception as exc:  # the stop's output and exit code stay as decided
            warn(f"report-turn error ({type(exc).__name__}: {exc}); marker kept")
    if out is not None:
        # ASCII escapes: a character the stdout encoding cannot write (a lone surrogate from a file name, a narrow locale) must not end the hook and drop the block
        print(json.dumps(out))
    note(data, out, args.root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
