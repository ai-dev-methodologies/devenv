#!/usr/bin/env python3
"""The call runner of /devenv:cross-verify: one call of the outside reviewer of a stage, run under a deadline, its
end sorted into one closed outcome and recorded in a hash-chained ledger.

Supported on POSIX only (macOS and Linux): the reviewer runs in a process group of its own and the group is ended
with os.killpg; Windows is not supported.

  cross_verify_run.py start --area DIR --name STEM
    Writes the run-start line of the ledger DIR/STEM-xv-ledger.jsonl once (the default settings and the version of
    the tool); a second start writes nothing.
  cross_verify_run.py open --area DIR --name STEM --stage K --work-folder PATH --file NAME=SOURCE [--file ...]
    Writes the stage-open line of stage K (the work folder, every file with its source and sha256, and their list
    hash). An unfinished attempt of the stage whose runner died is closed first by an abandoned line, its process
    group ended when its leader started with the attempt; a stage that already has ended attempts gets a resume line
    first, so its retries count again. The work folder is not made here: call makes it from the sources.
  cross_verify_run.py call --area DIR --name STEM --stage K --model M --effort E
    Reads the ledger (its run-start line and the last stage-open line of stage K), runs the outside reviewer read
    only with a fixed argument list, keeps its JSON events (stdout) and its stderr in two files of DIR, ends its whole
    process group at the deadline, and sorts the end of the attempt into an outcome and a reason word from the
    measured channels only: the exit code, the last top-level event, the text of the top-level `error` and
    `turn.failed` events, the stderr lines and the answer file. The body of an item is never searched. The answer
    of a clean turn passes three checks (not empty, the shape of its stage, its context) before it counts as
    completed, and only then is it written to the output file of the stage. A transient end, an answer that fails a
    check, and an unknown end after one quota check are called again by the script itself after its wait, within the
    retries of the stage; a wait that would pass the run time limit is handed to the next call.
    stdout: exactly one result line (start and open print it too)
      outcome=<outcome> reason=<word> stage=<k|none> attempt=<a<n>|none> exit=<code|deadline|cutoff|signal-NAME|none>
      next=<call|none>
    stderr: notice lines, `notice: <text>`; the ledger's notice line holds the same text (a relative or missing
      `--area` has no ledger, and its one notice line names the value and why).
Exit: 0 the end is written in the ledger · 2 usage, a refusal that writes nothing, or no ledger to write to · 3 the
ledger could not be read or written. The skill /devenv:cross-verify runs start once for a stem, open once for a stage
in each of its runs, and call.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

SCRIPTS = Path(__file__).resolve().parent


def load_cross_critic():
    """cross_critic.py by its path (an isolated run does not put this folder on sys.path)."""
    spec = importlib.util.spec_from_file_location("devenv_cross_verify_run_cross_critic", SCRIPTS / "cross_critic.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CRITIC = load_cross_critic()
TOOL = CRITIC.TOOL
MODEL_RE = CRITIC.MODEL_RE
TOOL_EFFORT_RE = CRITIC.TOOL_EFFORT_RE
QUOTA_SCRIPT = CRITIC.QUOTA_SCRIPT

OUTCOMES = ("completed", "transient", "quota", "user-action", "engine-unknown", "content-problem")
REASONS = (
    "ok", "network", "workdir-missing", "exhausted", "unauthorized", "model-unsupported", "cli-missing",
    "no-run-start", "no-stage-open", "usage", "attempts-cap", "source-changed", "empty-answer", "no-end-line",
    "bad-shape", "wrong-context", "exit-nonzero", "deadline", "unrecognized", "same-fingerprint", "retries-exhausted", "attempt-unfinished",
    "workdir-mismatch", "runner-error", "interrupted", "ledger-write",
)
QUOTA_REASONS = ("ok", "exhausted", "cli-missing", "error-response", "no-response", "parse", "shape", "runner")
CAP_KEY = "xv_" + TOOL + "_attempts_per_name"
SETTINGS_DEFAULTS = {
    "xv_call_deadline_minutes": 30,
    "xv_transient_retries": 2,
    "xv_transient_retry_delays": [60, 300],
    "xv_network_wait_cutoff_minutes": 5,
    "xv_ignore_user_config": True,
    CAP_KEY: 12,
}
INSTRUCTION_BASE = (
    "You are the " + TOOL + " lane of a cross verification. The brief is on standard input in every stage and stays "
    "in force; your task is the brief itself in stage 1 and the file stage-<k>.md in your working folder from stage 2 "
    "on. Read every file with shell commands such as cat or sed -n and with no other tool, so that your log shows what "
    "you read. Read nothing outside your working folder and write no file: your last message is the whole text of "
    "your output file."
)
END_MARK = re.compile(r"^end S([0-9]+) a([0-9]+)$")
# A background command was measured to run 6,600 s (main's probe). The longest call is three attempts of 30 minutes,
# three kill graces of 10 s and the waits of 60 s and 300 s, 5,790 s; this value adds a margin of 300 s. Set low,
# hand-offs only become more frequent; the outcome is never wrong.
CALL_LIFETIME_SECONDS = 6090
KILL_GRACE_SECONDS = 10
LOCK_WAIT_SECONDS = 10  # how long ledger_append retries a held lock before LedgerError
EMPTY_GROUP_WAIT_SECONDS = 2

STAGES = (1, 2, 3, 5, 6)
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
QUOTA_LINE_RE = re.compile(r"^reason=([a-z-]+)(?: resets_at=([0-9]+|none))?$")
UNAUTHORIZED_RE = re.compile(r"^Reconnecting\.\.\. [0-9]+/5 \(unexpected status 401 Unauthorized: Missing bearer or "
                             r"basic authentication")
MODEL_REFUSED_RE = re.compile(r"^The '[^']+' model is not supported when using " + re.escape(TOOL.capitalize())
                              + r" with a ChatGPT account\.$")
REFUSED_RE = re.compile(r"^Reconnecting\.\.\. [0-9]+/5 \(stream disconnected before completion: Connection refused")
NETWORK_WAIT = "waiting for network"
WORKDIR_MISSING = "Error: No such file or directory (os error 2)"
HANDLED_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
COUNTED = ("transient", "engine-unknown", "content-problem")
WHOLE_KEYS = ("xv_transient_retries", CAP_KEY)
ZERO = "0" * 64
TAIL_LINES = 20
SIGNAL_WORD = re.compile(r"[A-Z]+")


class LedgerError(Exception):
    """The ledger could not be read or written."""


class End(Exception):
    """How a call ends: its outcome, its reason word, the exit code of the script and whether it hands off."""

    def __init__(self, outcome, reason, code=0, handoff=False):
        super().__init__(reason)
        self.outcome, self.reason, self.code, self.handoff = outcome, reason, code, handoff


class UsageError(Exception):
    """A wrong command line."""


class Parser(argparse.ArgumentParser):
    """An argparse parser whose errors end the call with a result line instead of exiting."""

    def error(self, message): raise UsageError(message)


# --- ledger ----------------------------------------------------------------------------------------------
def ledger_file(area, stem):
    return Path(area) / f"{stem}-xv-ledger.jsonl"


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def take_lock(lock):
    give_up = time.monotonic() + LOCK_WAIT_SECONDS
    while True:
        try:
            with open(lock, "x", encoding="utf-8", newline="\n"):  # mode x: O_CREAT | O_EXCL
                pass
        except FileExistsError:
            if time.monotonic() >= give_up:
                raise LedgerError(f"{lock.name} is held") from None
            time.sleep(0.05)
        except OSError as exc:
            raise LedgerError(f"{lock.name}: {exc}") from None
        else:
            return


def ledger_append(area, stem, record):
    """Append one line to <area>/<stem>-xv-ledger.jsonl under the lock file and return it (seq, prev, time added)."""
    path = ledger_file(area, stem)
    lock = path.with_name(f"{stem}-xv-ledger.lock")
    take_lock(lock)
    try:
        data = path.read_bytes() if path.exists() else b""
        if data and not data.endswith(b"\n"):
            raise LedgerError(f"{path.name} ends inside a line")
        lines = [line for line in data.split(b"\n") if line]
        last = lines[-1] if lines else b""
        line = dict(record)
        line["seq"] = len(lines) + 1
        line["prev"] = hashlib.sha256(last).hexdigest() if last else ZERO
        line["time"] = utc_now()
        text = json.dumps(line, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        with open(path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(text + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return line
    except (OSError, ValueError, TypeError) as exc:
        raise LedgerError(f"{path.name}: {exc}") from None
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def ledger_read(area, stem):
    """The lines of the ledger as dicts; [] when there is no ledger. The chain is not checked here."""
    path = ledger_file(area, stem)
    if not path.exists():
        return []
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise LedgerError(f"{path.name}: {exc}") from None
    records = []
    for number, line in enumerate(text.split("\n"), 1):
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            raise LedgerError(f"{path.name} line {number} is not JSON") from None
        if not isinstance(record, dict):
            raise LedgerError(f"{path.name} line {number} is not an object")
        records.append(record)
    return records


# --- the answer check -----------------------------------------------------------------------------------
# The stage table of the answer check: the first lines, the second line, the item lines that line counts, and the
# limits of the body (the lines above the end line). <id> is [HML][0-9]+.
SHAPES = {
    1: (("pass", "needs changes"), re.compile(r"H ([0-9]+) · M ([0-9]+) · L ([0-9]+)"), 60, 6000),
    2: (("reply 1",), re.compile(r"agree ([0-9]+) · disagree ([0-9]+) · conditional ([0-9]+)"), 60, 6000),
    3: (("agreed", "open"), re.compile(r"agreed ([0-9]+) · open ([0-9]+)"), 100, 10000),
    5: (("confirmed", "objections"), re.compile(r"confirmed ([0-9]+) · objections ([0-9]+)"), 60, 6000),
    6: (("confirmed", "objections"), re.compile(r"confirmed ([0-9]+) · objections ([0-9]+)"), 60, 6000),
}
# A finding line of a first verdict: its head and number (group 1). An H line may carry one round tag of the review
# and judge definitions, right after its head (`H1 [H same cause] · `) or at the very start of the line
# (`[H new] H1 · `); the lookahead admits only those shapes, so an M or L line with a tag is no finding line.
ROUND_TAG = r"\[H (?:new|not closed|same cause)\]"
FINDING_RE = re.compile(rf"^(?=[HML][0-9]+ · |{ROUND_TAG} H[0-9]+ · |H[0-9]+ {ROUND_TAG} · )"
                        rf"(?:{ROUND_TAG} )?([HML][0-9]+)(?: {ROUND_TAG})? · ")
REPLY_RE = re.compile(r"^claude#([HML][0-9]+) · (agree|disagree|conditional) · ")
AGREED_ITEM_RE = re.compile(r"^A[0-9]+ · ")
OPEN_ITEM_RE = re.compile(r"^O[0-9]+ · ")
ITEM_RE = re.compile(r"^([AO][0-9]+) · ")
CONFIRMED_RE = re.compile(r"^[AO][0-9]+ · confirmed · ")
OBJECTION_RE = re.compile(r"^[AO][0-9]+ · objection · ")
ANSWERED_ITEM_RE = re.compile(r"^([AO][0-9]+) · (confirmed|objection) · ")
DROPPED_OBJECTION_RE = re.compile(r"^dropped [a-z]+#[HML][0-9]+ · objection · ")
DROPPED_ENTRY_RE = re.compile(r"^- ([a-z]+#[HML][0-9]+) · ")
# The files of the work folder that the context column reads (<stem>-xv-<part>.md), and the stage output files.
CONTEXT_PARTS = {1: (), 2: ("claude-1",), 3: ("claude-1", TOOL + "-1"), 5: ("agreed",), 6: ("agreed.r2",)}
OUTPUT_PARTS = {1: TOOL + "-1", 2: TOOL + "-2", 3: "draft", 5: "confirm-1", 6: "confirm-2"}


def context_names(stem, k):
    return [f"{stem}-xv-{part}.md" for part in CONTEXT_PARTS[k]]


def context_text(work, name):
    """A context file of the work folder as UTF-8 text; OSError or ValueError when it is not a regular file or cannot
    be read."""
    path = Path(work) / name
    if path.is_symlink() or not path.is_file():
        raise OSError(f"{name} is not a regular file of the work folder")
    return path.read_bytes().decode("utf-8")


def context_missing(stem, k, work):
    """True when a context file of stage k is missing from the work folder or cannot be read."""
    try:
        for name in context_names(stem, k):
            context_text(work, name)
    except (OSError, ValueError):
        return True
    return False


def count(pattern, lines):
    return sum(1 for text in lines if pattern.match(text))


def shape_holds(k, body):
    """The shape column of the stage table: the first line, the second line, the item lines it counts, the limits."""
    first_lines, second_re, max_lines, max_chars = SHAPES[k]
    if len(body) < 2 or body[0] not in first_lines or len(body) > max_lines or len("\n".join(body)) > max_chars:
        return False
    second = second_re.fullmatch(body[1])
    if second is None:
        return False
    numbers = [int(value) for value in second.groups()]
    if k == 1:
        found = [m for m in map(FINDING_RE.match, body) if m]
        if any(m.group(0) != m.group(1) + " · " for m in found):  # a tagged line: each grade matches line 2
            return [sum(m.group(1)[0] == grade for m in found) for grade in "HML"] == numbers
        return len(found) == sum(numbers)
    if k == 2:
        return count(REPLY_RE, body) == sum(numbers)
    if k == 3:
        agreed, still_open = numbers
        if body[0] == "agreed" and still_open:
            return False
        return count(AGREED_ITEM_RE, body) == agreed and count(OPEN_ITEM_RE, body) == still_open
    confirmed, objections = numbers
    if body[0] == "confirmed" and objections:
        return False
    if body[0] == "confirmed" and any(DROPPED_OBJECTION_RE.match(text) for text in body):
        return False
    return count(CONFIRMED_RE, body) == confirmed and count(OBJECTION_RE, body) == objections


def finding_ids(text):
    return [found.group(1) for found in map(FINDING_RE.match, text.split("\n")) if found]


def context_holds(stem, k, body, work):
    """The context column of the stage table, read from the copies in the work folder."""
    texts = [context_text(work, name) for name in context_names(stem, k)]
    if k == 2:
        return [found.group(1) for found in map(REPLY_RE.match, body) if found] == finding_ids(texts[0])
    if k == 3:
        wanted = ["claude#" + i for i in finding_ids(texts[0])] + [TOOL + "#" + i for i in finding_ids(texts[1])]
        closed, dropped = set(), set()
        for text in body:
            if text.startswith(("closes:", "- closes:")):
                closed.update(part.strip() for part in text.split("closes:", 1)[1].split(","))
            entry = DROPPED_ENTRY_RE.match(text)
            if entry:
                dropped.add(entry.group(1))
        for name in wanted:
            if name not in closed and name not in dropped:
                return False
            if name in closed and name in dropped:
                return False
        return True
    if k in (5, 6):
        agreed = texts[0].split("\n")
        if [found.group(1) for found in map(ANSWERED_ITEM_RE.match, body) if found] != [
                found.group(1) for found in map(ITEM_RE.match, agreed) if found]:
            return False
        for entry in filter(None, map(DROPPED_ENTRY_RE.match, agreed)):
            line = re.compile("^dropped " + re.escape(entry.group(1)) + " · (confirmed|objection) · ")
            if count(line, body) != 1:
                return False
    return True


def check_answer(stem, k, n, text, work):
    """None when the answer of stage k, attempt n passes its three checks, else the first reason word in the order
    empty-answer, no-end-line, bad-shape, wrong-context. text is the answer file read as UTF-8 (None when it is
    missing or cannot be read) and work the work folder whose copies the context column reads. The meaning of an
    answer of the right shape and numbers is not checked here: that is the confirmation stages' part."""
    if not text:
        return "empty-answer"
    lines = text.rstrip().split("\n")
    end = END_MARK.match(lines[-1].rstrip())
    if end is None:
        return "no-end-line"
    body = lines[:-1]
    if not shape_holds(k, body):
        return "bad-shape"
    if (int(end.group(1)), int(end.group(2))) != (k, n):
        return "wrong-context"
    if not context_holds(stem, k, body, work):
        return "wrong-context"
    return None


# --- sorting an attempt ---------------------------------------------------------------------------------
def answer_state(size, last_line):
    if not size: return "empty"
    if last_line is None or not END_MARK.match(last_line): return "no-end-line"
    return "end-mark"


# Facts built by hand without the answer check (the priority table of the tests) read the end line only; the facts
# of a real attempt always carry the check (observe).
END_ONLY = {"empty": "empty-answer", "no-end-line": "no-end-line", "end-mark": None}


def classify_attempt(facts):
    """(outcome, reason) of one attempt from its facts only; the order is R10, R11, R12, then unknown. A clean turn is
    completed only when its answer passes the check of its stage (facts["answer_check"]); otherwise it is a content
    problem named by the check."""
    exit_code, ended_by = facts.get("exit"), facts.get("ended_by")
    errors = list(facts.get("error_messages") or [])
    failed_texts = list(facts.get("failed_messages") or [])
    turn_failed = bool(failed_texts) or "turn.failed" in (facts.get("types") or [])
    answer = answer_state(facts.get("answer_size"), facts.get("answer_last_line"))
    clean_turn = (
        exit_code == 0
        and not ended_by
        and facts.get("last_type") == "turn.completed"
        and not turn_failed
    )
    if clean_turn:
        found = facts["answer_check"]() if "answer_check" in facts else END_ONLY[answer]
        return ("completed", "ok") if found is None else ("content-problem", found)
    failed_exit = exit_code is not None and exit_code != 0
    if failed_exit and turn_failed and any(UNAUTHORIZED_RE.match(t) for t in errors): return "user-action", "unauthorized"
    if failed_exit and turn_failed and any(MODEL_REFUSED_RE.match(t) for t in errors + failed_texts): return "user-action", "model-unsupported"
    if ended_by and not turn_failed and any(NETWORK_WAIT in t or REFUSED_RE.match(t) for t in errors): return "transient", "network"
    if not ended_by and exit_code == 1 and facts.get("event_lines") == 0 and facts.get("answer_size") is None and any(line.strip() == WORKDIR_MISSING for line in facts.get("stderr_lines") or []): return "transient", "workdir-missing"
    if ended_by: return "engine-unknown", "deadline"
    if exit_code != 0: return "engine-unknown", "exit-nonzero"
    return "engine-unknown", "unrecognized"


def exit_word(facts):
    """The exit field of the result line and of the fingerprint: deadline, cutoff, signal-NAME (signal-OTHER for a
    name outside [A-Z]+ and for an end whose exit code was not collected) or the exit code."""
    if facts.get("ended_by"):
        return facts["ended_by"]
    if facts.get("signal"):
        return "signal-" + (facts["signal"] if SIGNAL_WORD.fullmatch(facts["signal"]) else "OTHER")
    return "signal-OTHER" if facts.get("exit") is None else str(facts["exit"])


def record_word(text):
    """A word of the reviewer's output as the ledger keeps it: 64 characters at most, others than [A-Za-z0-9._-]
    turned into ?. Sorting uses the text as it came."""
    return re.sub(r"[^A-Za-z0-9._-]", "?", str(text)[:64])


def fingerprint_of(facts):
    errors = facts.get("error_messages") or []
    error_part = hashlib.sha256(errors[-1].encode("utf-8")).hexdigest() if errors else "none"
    last = record_word(facts["last_type"]) if facts.get("last_type") else "none"
    return f"{exit_word(facts)}:{last}:{error_part}"


# --- reading the files of an attempt ---------------------------------------------------------------------
def read_bytes(path):
    try:
        return path.read_bytes()
    except OSError:
        return b""


def read_events(path):
    """The top-level events of the events file. An item's body is never read; only its type is counted."""
    found = {"types": [], "errors": [], "failed": [], "lines": [], "counts": {}, "non_json": 0, "item_errors": 0}
    for raw in read_bytes(path).decode("utf-8", errors="replace").splitlines():
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            obj = None
        if not isinstance(obj, dict) or not isinstance(obj.get("type"), str):
            found["non_json"] += 1
            continue
        kind = obj["type"]
        found["types"].append(kind)
        found["lines"].append(raw)
        found["counts"][kind] = found["counts"].get(kind, 0) + 1
        if kind == "error" and isinstance(obj.get("message"), str): found["errors"].append(obj["message"])
        if kind == "turn.failed" and isinstance(obj.get("error"), dict) and isinstance(obj["error"].get("message"), str): found["failed"].append(obj["error"]["message"])
        if kind == "item.completed" and isinstance(obj.get("item"), dict) and obj["item"].get("type") == "error": found["item_errors"] += 1
    return found


def read_answer(path):
    """(size or None, last line or None, sha256 | "empty" | "none") of the answer file."""
    if path.is_symlink() or not path.is_file():
        return None, None, "none"
    data = read_bytes(path)
    if not data:
        return 0, None, "empty"
    text = data.decode("utf-8", errors="replace").rstrip()
    last = text.split("\n")[-1].rstrip() if text else ""
    return len(data), last, hashlib.sha256(data).hexdigest()


def answer_text(path):
    """The answer file as UTF-8 text for the answer check; None when it is missing, not a regular file, or cannot be
    read or decoded."""
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def remove_quietly(path):
    try:
        path.unlink()
    except OSError:
        pass


def exit_and_signal(returncode):
    """(exit code or None, signal name or None) of a collected return code."""
    if returncode is None or returncode >= 0:
        return returncode, None
    try:
        return None, signal.Signals(-returncode).name
    except ValueError:
        return None, "SIGUNKNOWN"


def empty_facts(returncode):
    """The facts of an attempt whose files could not be read: only how the process ended."""
    exit_code, signal_name = exit_and_signal(returncode)
    return {"exit": exit_code, "signal": signal_name, "ended_by": None, "last_type": None, "types": [],
            "error_messages": [], "failed_messages": [], "stderr_lines": [], "event_lines": 0, "answer_size": None,
            "answer_last_line": None}


def gather_facts(returncode, how, paths):
    """The facts of one ended attempt (R9) and the parts the attempt-end line counts."""
    events = read_events(paths["events"])
    size, last_line, answer_digest = read_answer(paths["answer"])
    exit_code, signal_name = exit_and_signal(returncode)
    facts = {
        "exit": exit_code,
        "signal": signal_name,
        "ended_by": how if how in ("deadline", "cutoff") else None,
        "last_type": events["types"][-1] if events["types"] else None,
        "types": events["types"],
        "error_messages": events["errors"],
        "failed_messages": events["failed"],
        "stderr_lines": read_bytes(paths["stderr"]).decode("utf-8", errors="replace").splitlines(),
        "event_lines": len(events["lines"]),
        "answer_size": size,
        "answer_last_line": last_line,
    }
    return facts, events, answer_digest


def write_tail(path, stderr_lines, event_lines):
    """The last twenty stderr lines and top-level event lines in one file; its name, or None if it cannot be written."""
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(f"stderr, last {TAIL_LINES} lines:\n")
            fh.writelines(line + "\n" for line in stderr_lines[-TAIL_LINES:])
            fh.write(f"top-level events, last {TAIL_LINES} lines:\n")
            fh.writelines(line + "\n" for line in event_lines[-TAIL_LINES:])
    except OSError:
        return None
    return path.name


# --- quota check -----------------------------------------------------------------------------------------
# The quota script prints a table (bucket, window, usedPercent, windowMins, resetsAt) and the line below when no
# call is possible; a resetsAt cell is the epoch value and the local time in parentheses.
NO_QUOTA_LINE = "exit=2 (no quota left)"
QUOTA_ROW_RE = re.compile(r"^\S+\s+\S+\s+([0-9.]+)\s+\S+\s+([0-9]+) \(")


def earliest_reset(text):
    """The earliest resetsAt, in seconds, of the table rows whose usedPercent is 100 or more (a value over 1e12 is in
    milliseconds); None when there is no such row."""
    found = []
    for line in text.splitlines():
        row = QUOTA_ROW_RE.match(line)
        if row is None:
            continue
        try:
            used = float(row.group(1))
        except ValueError:
            continue
        if used >= 100:
            value = int(row.group(2))
            found.append(value // 1000 if value > 1e12 else value)
    return min(found) if found else None


def check_quota(script=None, timeout=60):
    """(reason, resets_at) from the quota script: ("ok", None) on exit 0; ("exhausted", the earliest reset of a full
    window or None) when its stdout has the no-quota line; else the first reason line of its stdout, then its stderr;
    ("runner", None) when there is none (an ERROR: line included), the word is unknown or the script does not end in
    time."""
    script = QUOTA_SCRIPT if script is None else script
    try:
        proc = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return "runner", None
    if proc.returncode == 0:
        return "ok", None
    if NO_QUOTA_LINE in [line.strip() for line in proc.stdout.splitlines()]:
        return "exhausted", earliest_reset(proc.stdout)
    for line in proc.stdout.splitlines() + proc.stderr.splitlines():
        found = QUOTA_LINE_RE.match(line.strip())
        if found:
            if found.group(1) not in QUOTA_REASONS:
                return "runner", None
            resets = found.group(2)
            return found.group(1), int(resets) if resets and resets != "none" else None
    return "runner", None


# --- settings --------------------------------------------------------------------------------------------
def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def clamp_delays(value, default):
    if not isinstance(value, list) or not value or not all(is_number(v) and v >= 0 for v in value):
        return list(default)
    return [min(v, default[min(i, len(default) - 1)]) for i, v in enumerate(value)]


def clamp_settings(values):
    """Every number cut to its default at most, and xv_ignore_user_config true: no setting can lengthen a wait."""
    out = {}
    for key, default in SETTINGS_DEFAULTS.items():
        value = values.get(key, default)
        if key == "xv_ignore_user_config":
            out[key] = True
        elif key == "xv_transient_retry_delays":
            out[key] = clamp_delays(value, default)
        elif key in WHOLE_KEYS:
            out[key] = value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= default else default
        else:
            out[key] = value if is_number(value) and 0 < value <= default else default
    return out


def effective_settings(raw):
    merged = {key: (list(value) if isinstance(value, list) else value) for key, value in SETTINGS_DEFAULTS.items()}
    if isinstance(raw, dict):
        merged.update({key: raw[key] for key in SETTINGS_DEFAULTS if key in raw})
    merged = clamp_settings(merged)
    return merged


def delay_at(delays, index):
    return delays[min(index, len(delays) - 1)]


# --- process group ---------------------------------------------------------------------------------------
def signal_group(pgid, sig):
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def send_signal(pid, sig):
    try:
        os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def group_alive(proc, pgid):
    """True while the group pgid has a member; proc, when given, is collected first so it does not count as one."""
    if proc is not None:
        proc.poll()
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_group(proc, pgid, seconds):
    give_up = time.monotonic() + seconds
    while group_alive(proc, pgid) and time.monotonic() < give_up:
        time.sleep(0.05)


def ps_lines(columns):
    try:
        return subprocess.run(["ps", "-A", "-o", columns], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=10).stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        return []


def process_table():
    """{pid: (ppid, start time text)} of every process; empty when ps cannot run."""
    table = {}
    for line in ps_lines("pid=,ppid=,lstart="):
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            table[int(parts[0])] = (int(parts[1]), parts[2].strip())
    return table


def descendants_of(pid):
    """{pid: start time} of every descendant of pid, gathered before any signal is sent."""
    table = process_table()
    children = {}
    for child, (parent, _) in table.items():
        children.setdefault(parent, []).append(child)
    found, todo = {}, list(children.get(pid, []))
    while todo:
        current = todo.pop()
        if current in found:
            continue
        found[current] = table[current][1]
        todo.extend(children.get(current, []))
    return found


def living(found):
    """The pids of found that still run with the same start time (a reused pid is not ours)."""
    table = process_table()
    return [pid for pid, started in found.items() if table.get(pid, (None, None))[1] == started]


def runner_alive(pid):
    """Whether the runner pid of an attempt-start line may still run: False only for a positive whole number that no
    process has (a malformed pid, and a pid this user may not signal, count as alive)."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def leader_start(pgid):
    """The start time, in whole seconds from ps, of the process pgid (the leader of its group); None when no process
    has that number. A ps that cannot run raises."""
    out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pgid)], capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=10, env=dict(os.environ, LC_ALL="C")).stdout
    text = " ".join(out.split())
    return time.mktime(time.strptime(text, "%a %b %d %H:%M:%S %Y")) if text else None


def count_group(pgid, proc):
    lines = ps_lines("pgid=")
    if not lines:
        return int(group_alive(proc, pgid))
    return sum(1 for line in lines if line.strip() == str(pgid))


def kill_descendants(found):
    table = process_table()
    for pid in (p for p, started in found.items() if table.get(p, (None, None))[1] == started): send_signal(pid, signal.SIGKILL)
    give_up = time.monotonic() + 1
    while living(found) and time.monotonic() < give_up:
        time.sleep(0.05)
    return len(living(found))


# --- work folder -----------------------------------------------------------------------------------------
def file_sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def worklist_hash(rows):
    return hashlib.sha256("".join(f"{name}\t{digest}\n" for name, digest in sorted(rows)).encode("utf-8")).hexdigest()


def folder_list_hash(folder):
    """The list hash of the files in folder (names relative to it); a link or a special file never matches."""
    rows = []
    for root, dirs, files in os.walk(folder):
        base = Path(root)
        for name in list(dirs):
            if (base / name).is_symlink():
                rows.append(((base / name).relative_to(folder).as_posix(), "not-a-regular-file"))
                dirs.remove(name)
        for name in files:
            path = base / name
            regular = path.is_file() and not path.is_symlink()
            rows.append((path.relative_to(folder).as_posix(), file_sha256(path) if regular else "not-a-regular-file"))
    return worklist_hash(rows)


def safe_work_folder(value):
    """The work folder when it is an absolute path, not a link, under the temp folder and outside the home folder."""
    if not isinstance(value, str) or not value:
        return None
    folder = Path(value)
    if not folder.is_absolute() or folder.is_symlink():
        return None
    real = folder.resolve()
    temp = Path(tempfile.gettempdir()).resolve()
    home = Path.home().resolve()
    if real == temp or temp not in real.parents or real == home or home in real.parents:
        return None
    return real


def valid_name(name):
    if not isinstance(name, str) or not name:
        return False
    rel = PurePosixPath(name)
    return not rel.is_absolute() and all(part not in ("", ".", "..") for part in rel.parts)


def read_sources(work_files):
    """{name: bytes} when every source is a regular file, not a link, with its recorded hash; None otherwise."""
    if not isinstance(work_files, list) or not work_files:
        return None
    out = {}
    for entry in work_files:
        if not isinstance(entry, dict):
            return None
        source = entry.get("source")
        if not isinstance(source, str) or not Path(source).is_absolute():
            return None
        path = Path(source)
        if path.is_symlink() or not path.is_file():
            return None
        data = read_bytes(path)
        if hashlib.sha256(data).hexdigest() != entry.get("sha256"):
            return None
        out[entry.get("name")] = data
    return out


def build_work_folder(folder, files):
    folder.mkdir(parents=True, mode=0o700)
    for name, data in files.items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "wb") as fh:
            fh.write(data)


def before_attempt(stage_open):
    """Check, and rebuild when it is missing or differs, the work folder before every attempt: None when it is
    ready, else (outcome, reason). The one place a later unit adds the quota check before a call."""
    folder = safe_work_folder(stage_open.get("work_folder"))
    work_files = stage_open.get("work_files")
    if folder is None or not isinstance(work_files, list) or not all(isinstance(e, dict) and valid_name(e.get("name")) for e in work_files):
        return "engine-unknown", "workdir-mismatch"
    expected = (stage_open.get("input_sha256") or {}).get("worklist")
    if not folder.exists():
        files = read_sources(work_files)
        if files is None:
            return "user-action", "source-changed"
        build_work_folder(folder, files)
        return None
    if folder.is_dir() and folder_list_hash(folder) == expected: return None
    files = read_sources(work_files)
    if files is None:
        return "user-action", "source-changed"
    if folder.is_dir():
        shutil.rmtree(folder)
    else:
        folder.unlink()
    build_work_folder(folder, files)
    if folder_list_hash(folder) != expected:
        return "engine-unknown", "workdir-mismatch"
    return None


# --- one attempt -----------------------------------------------------------------------------------------
class Watch(threading.Thread):
    """Copies the reviewer's stdout line by line to the events file and keeps the progress clock of R8."""

    def __init__(self, stream, path, started):
        super().__init__(daemon=True)
        self.stream, self.path = stream, path
        self.network_seen = False
        self.quiet_since = started

    def run(self):
        try:
            with open(self.path, "wb") as out:
                for raw in iter(self.stream.readline, b""):
                    out.write(raw)
                    out.flush()
                    self.note(raw)
        except (OSError, ValueError):
            pass

    def note(self, raw):
        try:
            obj = json.loads(raw)
        except ValueError:
            return
        if not isinstance(obj, dict) or not isinstance(obj.get("type"), str):
            return
        if obj["type"] == "error" and not self.network_seen and isinstance(obj.get("message"), str) and NETWORK_WAIT in obj["message"]: self.network_seen, self.quiet_since = True, time.monotonic()
        if obj["type"] != "error": self.quiet_since = time.monotonic()


def feed(stream, data):
    try:
        stream.write(data)
        stream.close()
    except (OSError, ValueError):
        pass


def quietly(write):
    """Run one output write; a closed or broken stream changes no outcome, exit code or ledger line."""
    try:
        write()
    except (OSError, ValueError):
        pass


def reset_text(resets_at):
    """The local reset time for the quota notice, or "no reset time given" when there is none or it cannot be shown."""
    if resets_at is None:
        return "no reset time given"
    try:
        return time.strftime("%Y-%m-%d %H:%M %Z", time.localtime(resets_at))
    except (OverflowError, ValueError, OSError):
        return "no reset time given"


def instruction_for(k, n):
    return f"{INSTRUCTION_BASE} This is stage {k}, attempt {n}; end your last message with the line end S{k} a{n}."


def cli_version(exe):
    try:
        proc = subprocess.run([exe, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=20, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    text = proc.stdout.strip()
    return text.splitlines()[0][:200] if proc.returncode == 0 and text else "unknown"


class Stop:
    """The signal handler: it only records the first signal; the call checks it between steps."""

    def __init__(self):
        self.name = None

    def __call__(self, signum, frame):
        if self.name is None:
            self.name = signal.Signals(signum).name


def positive_seconds(text):
    value = float(text)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(text)
    return value


def delay_list(text):
    values = [float(part) for part in text.split(",")]
    if not values or not all(math.isfinite(v) and v >= 0 for v in values):
        raise ValueError(text)
    return values


def build_parser():
    parser = Parser(prog="cross_verify_run.py", add_help=False, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command")
    call = commands.add_parser("call", add_help=False, allow_abbrev=False)
    call.add_argument("--area", required=True)
    call.add_argument("--name", required=True)
    call.add_argument("--stage", required=True, type=int, choices=STAGES)
    call.add_argument("--model", required=True)
    call.add_argument("--effort", required=True)
    call.add_argument("--deadline-seconds", type=positive_seconds, help=argparse.SUPPRESS)
    call.add_argument("--retry-delays", type=delay_list, help=argparse.SUPPRESS)
    start = commands.add_parser("start", add_help=False, allow_abbrev=False)
    start.add_argument("--area", required=True)
    start.add_argument("--name", required=True)
    opened = commands.add_parser("open", add_help=False, allow_abbrev=False)
    opened.add_argument("--area", required=True)
    opened.add_argument("--name", required=True)
    opened.add_argument("--stage", required=True, type=int, choices=STAGES)
    opened.add_argument("--work-folder", required=True)
    opened.add_argument("--file", required=True, action="append")
    return parser


class Call:
    """One `call`: the checks before the first attempt, the attempts, the waits between them and the end."""

    def __init__(self, stop):
        self.stop = stop
        self.started = time.monotonic()
        self.area = self.stem = self.k = self.stage = self.label = None
        self.exit = "none"

    # --- ledger and notices -----------------------------------------------------------------------------
    def append(self, record):
        line = {"stage": self.stage, "lane": TOOL}
        line.update(record)
        return ledger_append(self.area, self.stem, line)

    def records(self):
        return ledger_read(self.area, self.stem)

    def mine(self, record, kind):
        return record.get("kind") == kind and record.get("stage") == self.stage and record.get("lane") == TOOL

    def notice(self, outcome, reason, text, kept=None):
        self.append({"kind": "notice", "attempt": self.label, "outcome": outcome, "reason": reason, "text": text,
                     "kept": kept})
        if sys.stderr is not None: quietly(lambda: print("notice: " + text, file=sys.stderr, flush=True))

    def end(self, outcome, reason, text, kept=None):
        self.notice(outcome, reason, text, kept)
        raise End(outcome, reason)

    def refuse(self, outcome, reason, kept=None):
        self.end(outcome, reason, f"{self.stage or 'start'} {TOOL} {outcome} ({reason}); kept: {kept or 'none'}; call "
                 "the skill again with the same name", kept)

    def refuse_before(self, outcome, reason):
        """A refusal before an attempt (R15, R16, R17, R18): its result line names no attempt even after one ran."""
        self.label, self.exit = None, "none"
        self.refuse(outcome, reason)

    def check_stop(self):
        if self.stop.name:
            self.refuse("engine-unknown", "interrupted")

    def missing_cli(self):
        self.end("user-action", "cli-missing", f"action needed: the {TOOL} command was not found; install it, then "
                 "call the skill again with the same name")

    def finish(self, end):
        next_word = "call" if end.handoff else "none"
        stage = "none" if self.k is None else str(self.k)
        line = (f"outcome={end.outcome} reason={end.reason} stage={stage} attempt={self.label or 'none'} "
                f"exit={self.exit} next={next_word}")
        quietly(lambda: print(line, flush=True))
        return end.code

    def crash(self):
        try:
            self.refuse("engine-unknown", "runner-error")
        except End as end:
            return end
        except Exception:
            return End("engine-unknown", "runner-error", code=3)

    # --- before the first attempt -----------------------------------------------------------------------
    def read_command_line(self, argv):
        try:
            args = build_parser().parse_args(argv)
        except (UsageError, ValueError):
            raise End("user-action", "usage", code=2) from None
        if args.command not in ("call", "start", "open") or not NAME_RE.fullmatch(args.name):
            raise End("user-action", "usage", code=2)
        if args.command == "call" and (not MODEL_RE.fullmatch(args.model) or not TOOL_EFFORT_RE.fullmatch(args.effort)):
            raise End("user-action", "usage", code=2)
        area = Path(args.area)
        if not area.is_absolute() or not area.is_dir():
            # a refusal that writes nothing: the reason goes to stderr only, never to a ledger
            why = ("is not an absolute path; give the absolute path of the folder" if not area.is_absolute() else
                   "is not an existing folder; create it first, then run the command again")
            if sys.stderr is not None:
                quietly(lambda: print(f"notice: --area {args.area} {why}", file=sys.stderr, flush=True))
            raise End("user-action", "usage", code=2)
        self.area, self.stem = area, args.name
        if args.command != "start":
            self.k, self.stage = args.stage, f"S{args.stage}"
        if args.command == "call":
            self.model, self.effort = args.model, args.effort
        return args

    def settle(self, args, raw):
        settings = effective_settings(raw)
        deadline = settings["xv_call_deadline_minutes"] * 60
        delays = list(settings["xv_transient_retry_delays"])
        retries = settings["xv_transient_retries"]
        within = (args.deadline_seconds is None or args.deadline_seconds <= deadline) and (args.retry_delays is None or (len(args.retry_delays) <= retries and all(v <= delay_at(delays, i) for i, v in enumerate(args.retry_delays))))
        if not within:
            raise End("user-action", "usage", code=2)
        self.deadline = deadline if args.deadline_seconds is None else args.deadline_seconds
        self.delays = delays if args.retry_delays is None else args.retry_delays
        self.retries = retries
        self.cutoff = settings["xv_network_wait_cutoff_minutes"] * 60
        self.ignore_user_config = settings["xv_ignore_user_config"]
        self.cap = settings[CAP_KEY]
        if self.deadline + max(self.delays) + 1 >= CALL_LIFETIME_SECONDS: raise End("user-action", "usage", code=2)

    def stage_open(self, lines):
        found = [r for r in lines if self.mine(r, "stage-open")]
        return found[-1] if found else None

    def b1_spent(self, lines):
        start = max((i + 1 for i, r in enumerate(lines) if r.get("kind") == "resume" and r.get("stage") == self.stage), default=0)
        return sum(1 for r in lines[start:] if self.mine(r, "attempt-end") and r.get("outcome") in COUNTED)

    def unfinished(self, lines):
        """The attempt-start lines of this stage and lane left open, paired by ledger line: each attempt-end or
        abandoned line closes one earlier start of its label (the latest), so two starts of one label and one end
        leave one open."""
        starts = {}
        for r in lines:
            label = r.get("attempt")
            if self.mine(r, "attempt-start"):
                starts.setdefault(label, []).append(r)
            elif (self.mine(r, "attempt-end") or self.mine(r, "abandoned")) and starts.get(label):
                starts[label].pop()
        return [r for group in starts.values() for r in group]

    def open_starts(self, lines):
        return len(self.unfinished(lines))

    def refuse_unfinished(self, lines):
        if self.open_starts(lines): self.refuse_before("engine-unknown", "attempt-unfinished")

    def cap_check(self, lines):
        """B5: the name has used all its calls. Calling again with the same name is always refused, so the notice
        asks for a new name."""
        if sum(1 for r in lines if r.get("kind") == "attempt-start" and r.get("lane") == TOOL) >= self.cap:
            self.label, self.exit = None, "none"
            self.end("user-action", "attempts-cap", f"{self.stage} {TOOL} user-action (attempts-cap); kept: none; the "
                     "name has used all its calls; start again under a new name")

    def refusals(self, lines):
        """The refusals checked right before every attempt: an unfinished attempt (R17), B1 spent (R15), B5 (R16)."""
        self.refuse_unfinished(lines)
        if self.b1_spent(lines) >= self.retries + 1:
            self.refuse_before("engine-unknown", "retries-exhausted")
        self.cap_check(lines)

    def handoff_wait(self, lines):
        last_end = max((i for i, r in enumerate(lines) if self.mine(r, "attempt-end")), default=-1)
        waits = [r for r in lines[last_end + 1:] if self.mine(r, "wait")]
        return waits[-1] if waits and waits[-1].get("handoff") is True else None

    def pause(self, seconds):
        """Sleep seconds on the monotonic clock in short slices, ending the call on a signal."""
        end = time.monotonic() + max(0, seconds)
        while True:
            self.check_stop()
            left = end - time.monotonic()
            if left <= 0:
                return
            time.sleep(min(0.1, left))

    def start(self, argv):
        args = self.read_command_line(argv)
        if args.command == "start":
            self.begin_run()
        if args.command == "open":
            self.open_stage(args)
        if not ledger_file(self.area, self.stem).is_file():
            raise End("user-action", "no-run-start", code=2)
        lines = self.records()
        run_starts = [r for r in lines if r.get("kind") == "run-start"]
        if not run_starts:
            self.refuse("user-action", "no-run-start")
        self.settle(args, run_starts[-1].get("settings"))
        if self.stage_open(lines) is None:
            self.refuse("user-action", "no-stage-open")
        self.refusals(lines)
        self.exe = shutil.which(TOOL)
        if self.exe is None:
            self.missing_cli()
        self.cli_version = cli_version(self.exe)
        handoff_wait = self.handoff_wait(lines)
        left = handoff_wait["until"] - time.time() if handoff_wait and is_number(handoff_wait.get("until")) else 0
        left = min(left, max(self.delays) + 1)
        if handoff_wait: self.pause(left)
        self.loop()

    # --- start and open ---------------------------------------------------------------------------------
    def begin_run(self):
        """`start`: the run-start line of the stem, once; when one is there nothing is written."""
        if any(r.get("kind") == "run-start" for r in self.records()):
            raise End("completed", "ok")
        exe = shutil.which(TOOL)
        if exe is None:
            self.missing_cli()
        ledger_append(self.area, self.stem, {"kind": "run-start", "ledger_version": 1,
                                             "settings": dict(SETTINGS_DEFAULTS), "cli_version": cli_version(exe)})
        raise End("completed", "ok")

    def open_sources(self, args):
        """[{name, source, sha256}] of the --file values. Usage for a bad name or work folder, a name given twice or no
        brief; source-changed for a source that is not a regular file at an absolute path. A refusal writes nothing."""
        entries = []
        for value in args.file:
            name, sep, source = value.partition("=")
            if not sep or not valid_name(name):
                raise End("user-action", "usage", code=2)
            entries.append((name, Path(source)))
        names = [name for name, _ in entries]
        if len(set(names)) != len(names) or f"{self.stem}-xv-brief.md" not in names or safe_work_folder(args.work_folder) is None:
            raise End("user-action", "usage", code=2)
        files = []
        for name, path in entries:
            if not path.is_absolute() or path.is_symlink() or not path.is_file():
                raise End("user-action", "source-changed", code=2)
            try:
                digest = file_sha256(path)
            except OSError:
                raise End("user-action", "source-changed", code=2) from None
            files.append({"name": name, "source": str(path), "sha256": digest})
        return files

    def open_stage(self, args):
        """`open`, in this order: (1) the run-start line and the sources; (2) an unfinished attempt of this stage and
        lane: refused while its runner lives, otherwise its group is ended (when the leader started with the attempt)
        and an abandoned line written; (3) a resume line when the stage has ended attempts; (4) the stage-open line."""
        if not ledger_file(self.area, self.stem).is_file():
            raise End("user-action", "no-run-start", code=2)
        lines = self.records()
        if not any(r.get("kind") == "run-start" for r in lines):
            self.refuse("user-action", "no-run-start")
        files = self.open_sources(args)
        left_open = self.unfinished(lines)
        if any(runner_alive(r.get("pid")) for r in left_open):
            raise End("engine-unknown", "attempt-unfinished", code=2)
        for record in left_open:
            self.end_left_group(record)
            self.append({"kind": "abandoned", "attempt": record.get("attempt")})
        if any(self.mine(r, "attempt-end") for r in lines):
            self.append({"kind": "resume"})
        self.append({"kind": "stage-open", "work_folder": args.work_folder, "work_files": files,
                     "input_sha256": {"worklist": worklist_hash([(f["name"], f["sha256"]) for f in files])}})
        raise End("completed", "ok")

    def end_left_group(self, record):
        """End the process group of an attempt whose runner died (TERM, then KILL after the grace), unless its leader
        is gone or started more than 2 s before or 30 s after the attempt's proc_start: then the number belongs to
        another process. Never this process's own group."""
        pgid, started = record.get("pgid"), record.get("proc_start")
        if not isinstance(pgid, int) or isinstance(pgid, bool) or pgid <= 1 or pgid == os.getpgrp() or not is_number(started):
            return
        leader = leader_start(pgid)
        if leader is None or leader < started - 2 or leader > started + 30:
            return
        signal_group(pgid, signal.SIGTERM)
        wait_group(None, pgid, KILL_GRACE_SECONDS)
        if group_alive(None, pgid): signal_group(pgid, signal.SIGKILL)
        wait_group(None, pgid, EMPTY_GROUP_WAIT_SECONDS)

    # --- the attempts -----------------------------------------------------------------------------------
    def loop(self):
        while True:
            self.check_stop()
            lines = self.records()
            self.refusals(lines)
            stage_open = self.stage_open(lines)
            found = before_attempt(stage_open)
            if found:
                self.refuse_before(*found)
            if context_missing(self.stem, self.k, Path(stage_open["work_folder"])):
                self.refuse_before("engine-unknown", "workdir-mismatch")
            n = 1 + sum(1 for r in self.records() if self.mine(r, "attempt-start"))
            outcome, reason, record = self.attempt(n, stage_open)
            self.after(outcome, reason, record)

    def after(self, outcome, reason, record):
        if reason in ("interrupted", "runner-error", "attempt-unfinished"):
            self.refuse(outcome, reason, record["kept"])
        if outcome == "completed":
            raise End(outcome, reason)
        if outcome == "user-action":
            self.user_action(reason)
        if outcome == "engine-unknown":
            self.unknown_checks(outcome, reason, record)
        self.retry_or_end(outcome, reason, record)

    def user_action(self, reason):
        if reason == "unauthorized":
            self.end("user-action", reason, f"action needed: {TOOL} is not logged in (401 Unauthorized); run {TOOL} "
                     "login, then call the skill again with the same name")
        if reason == "model-unsupported":
            self.end("user-action", reason, "action needed: the model name was not accepted; fix the model name in "
                     "the candidate list, then call the skill again with the same name")
        self.refuse("user-action", reason)

    def unknown_checks(self, outcome, reason, record):
        quota_reason, resets_at = "ok", None
        quota_reason, resets_at = check_quota()
        self.append({"kind": "quota", "quota_reason": quota_reason, "resets_at": "none" if resets_at is None else resets_at})
        if quota_reason == "exhausted": self.quota_end(resets_at)
        if self.same_as_before(record): self.end(outcome, "same-fingerprint", f"{self.stage} {TOOL} attempt {self.label} ended unknown twice with the same fingerprint; kept: {record['files']['events']}; last 20 lines in {record['kept']}", record["kept"])

    def same_as_before(self, record):
        ends = [r for r in self.records() if self.mine(r, "attempt-end")]
        return len(ends) >= 2 and ends[-2].get("outcome") == "engine-unknown" and ends[-2].get("fingerprint") == record["fingerprint"]

    def quota_end(self, resets_at):
        now = int(time.time())
        until = now if resets_at is None else resets_at
        self.append({"kind": "wait", "attempt": self.label, "reason": "exhausted", "delay_seconds": max(0, until - now),
                     "until": until, "resets_at": "none" if resets_at is None else resets_at,
                     "quota_reason": "exhausted"})
        when = reset_text(resets_at)
        self.end("quota", "exhausted", f"{TOOL} quota exhausted; resets at {when}; call the skill again with the same "
                 "name after that")

    def retry_or_end(self, outcome, reason, record):
        spent = self.b1_spent(self.records())
        if spent >= self.retries + 1:
            kept, text = record["kept"], f"{self.stage} {TOOL} attempt {self.label} {outcome} ({reason}); retries {spent - 1} of {self.retries} used; "
            if outcome == "content-problem":
                kept = record["files"]["answer"] if (self.area / record["files"]["answer"]).is_file() else None
                text += f"kept: {kept or 'none'}; "
            self.end(outcome, reason, text + "resume with the same name", kept)
        delay = delay_at(self.delays, spent - 1)
        if time.monotonic() - self.started + delay + self.deadline > CALL_LIFETIME_SECONDS: self.hand_off(outcome, reason, delay)
        until = math.ceil(time.time() + delay)
        self.append({"kind": "wait", "attempt": self.label, "reason": reason, "delay_seconds": delay, "until": until})
        self.pause(delay)

    def hand_off(self, outcome, reason, delay):
        until = math.ceil(time.time() + delay)
        self.append({"kind": "wait", "attempt": self.label, "reason": reason, "delay_seconds": delay, "until": until,
                     "handoff": True})
        self.notice(outcome, reason, f"{self.stage} {TOOL} attempt {self.label} {outcome} ({reason}); handed off "
                    "before the run time limit; call again with the same arguments")
        raise End(outcome, reason, handoff=True)

    def command_line(self, work, answer, instruction):
        argv = [self.exe, "exec", "--json"]
        if self.ignore_user_config:
            argv.append("--ignore-user-config")
        argv += [
            "-m", self.model,
            "-c", "model_reasoning_effort=" + self.effort,
            "-s", "read-only",
            "--skip-git-repo-check",
            "-C", str(work),
            "-o", str(answer),
            instruction,
        ]
        return argv

    def not_alone(self, seq, label):
        """True when the ledger, read after this attempt's attempt-start line (found by the seq ledger_append gave
        it), holds an open attempt-start of this stage and lane before that line: another call started an attempt at
        the same time. label is the attempt's own label."""
        lines = self.records()
        earlier = [r for r in lines if isinstance(r.get("seq"), int) and r["seq"] < seq]
        return self.open_starts(earlier) > 0

    def attempt(self, n, stage_open):
        """Run attempt n. From the moment the group exists every way out, an exception included, ends the group,
        and an attempt whose attempt-start line was written always leaves an attempt-end line."""
        label = f"a{n}"
        base = f"{self.stem}-xv-{self.stage}-{TOOL}-{label}"
        files = {"events": base + "-events.jsonl", "stderr": base + "-err.log", "answer": base + "-answer.md"}
        paths = {key: self.area / name for key, name in files.items()}
        work = Path(stage_open["work_folder"])
        brief_path = work / f"{self.stem}-xv-brief.md"
        if brief_path.is_symlink() or not brief_path.is_file():
            self.refuse("engine-unknown", "workdir-mismatch")
        brief = brief_path.read_bytes()
        instruction = instruction_for(self.k, n)
        argv = self.command_line(work, paths["answer"], instruction)
        try:
            if paths["answer"].exists() or paths["answer"].is_symlink(): paths["answer"].unlink()
            err = open(paths["stderr"], "wb")
        except OSError: self.refuse("engine-unknown", "runner-error")
        proc_start = time.time()
        try:
            proc = subprocess.Popen([*argv], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, start_new_session=True)
        except FileNotFoundError: self.missing_cli()
        except OSError: self.refuse("engine-unknown", "runner-error")
        finally:
            err.close()
        self.label = label
        state = {"label": label, "n": n, "base": base, "files": files, "paths": paths, "spawned": time.monotonic(),
                 "started": False, "ended": None}
        try:
            return self.observe(proc, state, stage_open, instruction, brief, proc_start)
        except (End, LedgerError):
            if state["ended"] is None: self.end_group(proc)
            raise
        except Exception:
            if not state["started"]: self.end_group(proc)
            if not state["started"]: self.refuse("engine-unknown", "runner-error")
            if state["ended"] is None: state["ended"] = self.end_group(proc)
            try:
                gathered = gather_facts(proc.returncode, None, paths)
            except Exception:
                gathered = None
            return self.record_end(proc, state, "engine-unknown", "runner-error", gathered)

    def observe(self, proc, state, stage_open, instruction, brief, proc_start):
        paths, label = state["paths"], state["label"]
        watch = Watch(proc.stdout, paths["events"], state["spawned"])
        feeder = threading.Thread(target=feed, args=(proc.stdin, brief), daemon=True)
        watch.start()
        start = {"kind": "attempt-start", "attempt": label, "pid": os.getpid(), "pgid": proc.pid,
                 "proc_start": proc_start, "cli_version": self.cli_version, "files": state["files"],
                 "input_sha256": {"instruction": hashlib.sha256(instruction.encode("utf-8")).hexdigest(),
                                  "stdin": hashlib.sha256(brief).hexdigest(),
                                  "worklist": (stage_open.get("input_sha256") or {}).get("worklist")},
                 "deadline_seconds": self.deadline, "kill_grace_seconds": KILL_GRACE_SECONDS,
                 "retry_delays": self.delays, "network_cutoff_seconds": self.cutoff}
        written = self.append(start)
        state["started"] = True
        if self.not_alone(written["seq"], label): return self.give_way(proc, state, watch)
        feeder.start()
        how, crashed = None, False
        try:
            how = self.wait_for(proc, watch, state["spawned"])
        except Exception:
            crashed = True
        state["ended"] = self.end_group(proc)
        watch.join(2)
        feeder.join(1)
        for stream, thread in ((proc.stdout, watch), (proc.stdin, feeder)):
            if not thread.is_alive():
                try:
                    stream.close()
                except OSError:
                    pass
        facts, events, answer_digest = gather_facts(proc.returncode, how, paths)
        work = Path(stage_open["work_folder"])
        facts["answer_check"] = lambda: check_answer(self.stem, self.k, state["n"], answer_text(paths["answer"]), work)
        try:
            outcome, reason = classify_attempt(facts)
        except Exception:
            crashed = True
        if crashed: outcome, reason = "engine-unknown", "runner-error"
        if how == "signal": outcome, reason = "engine-unknown", "interrupted"
        return self.record_end(proc, state, outcome, reason, (facts, events, answer_digest))

    def give_way(self, proc, state, watch):
        """Another call's attempt of this stage started first: end this group before the brief is given."""
        state["ended"] = self.end_group(proc)
        watch.join(2)
        gathered = gather_facts(proc.returncode, None, state["paths"])
        return self.record_end(proc, state, "engine-unknown", "attempt-unfinished", gathered)

    def write_output(self, answer, digest):
        """Copy the answer file byte for byte to the output file of the stage, through a temporary name in the output
        folder and os.replace. The path written, or None (no file left behind) when it cannot be written or its bytes
        are not the ones hashed for the attempt-end line."""
        target = self.area / f"{self.stem}-xv-{OUTPUT_PARTS[self.k]}.md"
        temp = None
        try:
            data = answer.read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                return None
            handle, temp = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(self.area))
            with os.fdopen(handle, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(temp, target)
            return target
        except OSError:
            if temp is not None:
                remove_quietly(Path(temp))
            return None

    def record_end(self, proc, state, outcome, reason, gathered):
        """Write the attempt-end line (empty facts when they could not be gathered) and its notices. A completed
        attempt first writes the output file of its stage (runner-error when it cannot), so a completed line means
        the file is there; when the attempt-end line cannot be written that file is removed again."""
        if gathered is None:
            gathered = (empty_facts(proc.returncode), {"counts": {}, "item_errors": 0, "non_json": 0, "lines": []}, "none")
        facts, events, answer_digest = gathered
        output = None
        if outcome == "completed":
            output = self.write_output(state["paths"]["answer"], answer_digest)
            if output is None:
                outcome, reason = "engine-unknown", "runner-error"
        leftover_procs, leftover_descendants = state["ended"] or (0, 0)
        label, files = state["label"], state["files"]
        self.exit = exit_word(facts)
        errors = facts["error_messages"]
        counts = {}
        for kind, count in events["counts"].items():
            counts[record_word(kind)] = counts.get(record_word(kind), 0) + count
        record = {
            "kind": "attempt-end", "attempt": label, "exit": facts["exit"], "signal": facts["signal"],
            "ended_by": facts["ended_by"], "outcome": outcome, "reason": reason, "answer_sha256": answer_digest,
            "last_event_type": record_word(facts["last_type"]) if facts["last_type"] else "none", "event_counts": counts,
            "item_error_count": events["item_errors"], "non_json_lines": events["non_json"],
            "error_text_sha256": hashlib.sha256(errors[-1].encode("utf-8")).hexdigest() if errors else "none",
            "fingerprint": fingerprint_of(facts), "leftover_procs": leftover_procs,
            "leftover_descendants": leftover_descendants,
            "duration_seconds": round(time.monotonic() - state["spawned"], 3),
            "kept": None,
        }
        if outcome == "engine-unknown": record["kept"] = write_tail(self.area / (state["base"] + "-tail.txt"), facts["stderr_lines"], events["lines"])
        try:
            self.append(record)
            record["files"] = files
            if leftover_procs:
                self.notice(outcome, reason, f"{self.stage} {TOOL} attempt {label} left {leftover_procs} processes "
                            "in its process group after it was ended", record["kept"])
            if leftover_descendants:
                self.notice(outcome, reason, f"{self.stage} {TOOL} attempt {label} left {leftover_descendants} "
                            "descendant processes outside its group after it was ended", record["kept"])
        except LedgerError:
            if output is not None:
                remove_quietly(output)
            raise
        return outcome, reason, record

    def wait_for(self, proc, watch, spawned):
        """How the attempt ended: None (it exited), "deadline", "cutoff" or "signal"."""
        while proc.poll() is None:
            now = time.monotonic()
            if self.stop.name:
                return "signal"
            if now - spawned >= self.deadline: return "deadline"
            if watch.network_seen and now - watch.quiet_since > self.cutoff: return "cutoff"
            time.sleep(0.05)
        return None

    def end_group(self, proc):
        """End the reviewer's whole group (TERM, then KILL after the grace), count what is left, then kill the
        descendants that left the group (R29). Returns (leftover_procs, leftover_descendants)."""
        pgid = proc.pid
        descendants = descendants_of(proc.pid) if proc.poll() is None else {}
        if group_alive(proc, pgid):
            signal_group(pgid, signal.SIGTERM)
            wait_group(proc, pgid, KILL_GRACE_SECONDS)
            if group_alive(proc, pgid): signal_group(pgid, signal.SIGKILL)
        wait_group(proc, pgid, EMPTY_GROUP_WAIT_SECONDS)
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        leftover = count_group(pgid, proc)
        return leftover, kill_descendants(descendants)


def run(argv, stop):
    call = Call(stop)
    try:
        call.start(argv)
        end = End("engine-unknown", "runner-error", code=3)
    except End as found:
        end = found
    except LedgerError:
        end = End("engine-unknown", "ledger-write", code=3)
    except Exception:
        end = call.crash()
    return call.finish(end)


def install_handler(sig, handler, previous):
    """Install handler for sig and keep the one it replaces; off the main thread (ValueError) or on an OSError the
    signal is skipped and the call runs without it."""
    try:
        previous[sig] = signal.signal(sig, handler)
    except (ValueError, OSError):
        pass


def main(argv=None):
    stop = Stop()
    previous = {}
    try:
        for sig in HANDLED_SIGNALS: install_handler(sig, stop, previous)
        return run(argv, stop)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("cross_verify_run.py", main) if usage_log else main())
