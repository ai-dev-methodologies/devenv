#!/usr/bin/env python3
"""Stop hook: a `context N%` notice from the warn level, and a stop block that asks for a handoff from the block
level, so a session hands off before the harness compacts it. It works whether lean mode is on or off.

  hook_context.py [--root DIR]

Reads one Stop input (JSON object) on stdin.

Usage: the last main-thread assistant record with a `usage` object in the transcript tail (`transcript_path`;
sidechain records and the `<synthetic>` model are skipped) gives
input_tokens + cache_creation_input_tokens + cache_read_input_tokens, the same sum Claude Code divides by the
window for its own context percentage, rounded half up. The Stop input carries no window size, so the window
is, in order: `window` from the user layer; LARGE_WINDOW when the model id has `[1m]`, when any usage in the
read tail is over STANDARD_WINDOW, or when the model id is `claude-<family>-<major>` with a major version of 5
or more; else STANDARD_WINDOW. When the usage cannot be found (no path, no file, no usage record in the tail),
the stop passes and one `hook_context: context usage unknown (...)` line goes to stderr.

Levels (rules_layer.context_guard, `## context-guard` in ~/.claude/devenv.local.md; user layer only):
- under `warn` (70): nothing. A remembered notice step is cleared, so the next rise notices again.
- `warn` up to `block`: `{"systemMessage": "context N%"}` once per 10% step (70, 80, 90); never a block.
- `block` (94) and over: `{"decision": "block", "reason": ...}` asking for /devenv:handoff and the end of the
  turn, at most `max-blocks` (2) times per session. No block when a handoff file of this session
  (~/.claude/handoffs/*-session.tmp with `**Session:** <session_id>` in its head) was written after this
  session's last block or in the last FRESH_SECONDS.
- `off: true`: nothing at all.
Always passed: `stop_hook_active` true (the turn already continues because of a Stop hook), an `agent_id`
(a subagent or an in-process teammate; the stop is for the main session), and a stop whose reason fields
name a user abort or a context-limit end (the documented Stop input has no such field; they are read when
present, as the reference hook does, so the hook never fights an abort or a compaction).

State: <state folder>/context-guard/<session key>.json {"blocks", "blocked_at", "step"}, one file per session
so parallel sessions never write the same file; files older than PRUNE_SECONDS are removed on write. The
session key is the session id when it is a safe file name, else a digest of the transcript path. When the
state cannot be written the stop is not blocked (stderr says so), so a broken state folder can never block
every turn.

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
import os
import re
import sys
import tempfile
import time
from pathlib import Path

STANDARD_WINDOW = 200_000
LARGE_WINDOW = 1_000_000
LARGE_MAJOR = 5  # measured: 5-generation models report usage near 1,000,000 tokens without the [1m] suffix
MODEL_RE = re.compile(r"^claude-[a-z]+-(\d+)(?:-|$)")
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


def tail_usage(path):
    """(last tokens, last model, largest tokens in the read tail) or a reason string. Reads a growing tail
    (TAIL_FIRST doubling up to TAIL_MAX) until a usage record is found."""
    if not isinstance(path, str) or not path:
        return "no transcript_path"
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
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


def window_for(model, largest, setting):
    if setting:
        return setting
    m = MODEL_RE.match(model)
    if "[1m]" in model.lower() or largest > STANDARD_WINDOW or (m and int(m.group(1)) >= LARGE_MAJOR):
        return LARGE_WINDOW
    return STANDARD_WINDOW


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
        data = json.loads((folder / f"{key}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"blocks": 0, "blocked_at": None, "step": None}
    blocks = data.get("blocks") if isinstance(data, dict) else None
    return {"blocks": blocks if isinstance(blocks, int) and blocks >= 0 else 0,
            "blocked_at": data.get("blocked_at") if isinstance(data.get("blocked_at"), (int, float)) else None,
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


def handoff_written(session, since):
    """True when ~/.claude/handoffs holds a handoff of this session modified at or after `since`."""
    if not isinstance(session, str) or not session:
        return False
    folder = Path.home() / ".claude" / "handoffs"
    try:
        candidates = [p for p in folder.glob("*-session.tmp") if p.stat().st_mtime >= since]
    except OSError:
        return False
    for path in candidates:
        try:
            with path.open("rb") as fh:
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
def block_reason(pct, window, block, count, limit):
    return (f"[devenv] Context is at {pct}% of a {window}-token window (block level {block}%). Run "
            f"/devenv:handoff now (the /handoff link command is the same skill) and end the turn. Run /compact "
            f"only when the user asks for it. Do not stop running subagents or runners: list them in the "
            f"handoff. This is block {count} of {limit} for this session.")


def decide(data, root):
    """One output object, or None to pass."""
    rules = load_sibling("rules_layer")
    settings, warns = rules.context_guard(rules.user_file()[0])
    for line in warns:
        warn(line)
    if settings["off"] or data.get("stop_hook_active") is True:
        return None
    agent = data.get("agent_id")
    if (isinstance(agent, str) and agent) or user_abort(data) or context_limit_stop(data):
        return None
    usage = tail_usage(data.get("transcript_path"))
    if isinstance(usage, str):
        warn(f"context usage unknown ({usage}); stop passed")
        return None
    tokens, model, largest = usage
    window = window_for(model, largest, settings["window"])
    pct = percent(tokens, window)
    folder, key = state_dir(root), session_key(data)
    state = load_state(folder, key)
    if pct >= settings["block"]:
        if state["blocks"] >= settings["max-blocks"]:
            return None
        now = time.time()
        since = now - FRESH_SECONDS if state["blocked_at"] is None else min(state["blocked_at"], now - FRESH_SECONDS)
        if handoff_written(data.get("session_id"), since):
            return None
        state.update(blocks=state["blocks"] + 1, blocked_at=now)
        if not save_state(folder, key, state):
            return None
        return {"decision": "block",
                "reason": block_reason(pct, window, settings["block"], state["blocks"], settings["max-blocks"])}
    if pct >= settings["warn"]:
        step = pct // 10
        if state["step"] == step:
            return None
        state["step"] = step
        save_state(folder, key, state)  # a failed write repeats the notice next turn; it never blocks
        return {"systemMessage": f"context {pct}%"}
    if state["step"] is not None:
        state["step"] = None
        save_state(folder, key, state)
    return None


def main(argv=None):
    try:
        parser = Parser(prog="hook_context.py", description="devenv Stop hook (context usage)")
        parser.add_argument("--root", default=None, help="state folder for tests and replay only")
        args = parser.parse_args(argv)
    except ArgumentError as exc:
        warn(str(exc))
        return 1
    try:
        data = json.loads(sys.stdin.read())
    except (ValueError, RecursionError) as exc:
        warn(f"stdin is not JSON ({type(exc).__name__}); stop not blocked")
        return 1
    if not isinstance(data, dict):
        warn("stdin is not a JSON object; stop not blocked")
        return 1
    try:
        out = decide(data, args.root)
    except Exception as exc:  # report every engine error; never exit 0 over it, never 2
        warn(f"internal error ({type(exc).__name__}: {exc}); stop not blocked")
        return 1
    if out is not None:
        print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
