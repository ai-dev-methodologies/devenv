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

  cross_verify_run.py judge ORDER [--also PATH] [--leave-out PATH] [--round N] [--model M] [--effort E] [--dry-run]
    The second judgment of a unit whose project runs it on the outside review tool (lane `cross-critic`), prepared from
    its sealed order file and called in this one process; the main session runs it in the background. In this order:
    1 the unit's name, round (the recorded rounds of `<name>-judge` plus one; another --round is refused), tree, base
      (where the tree left the repository's HEAD) and tip (the tree's HEAD). Refused: another lane, a user choice that
      is not the tool, a round `review record` would not take, a change not committed, an empty change, two trees.
    2 `.xv/<name>-judge-ask.md` beside the order, the one file a person writes (purpose, decided limits, at most three
      questions); every round reads it. When it is not there a template is written and the run ends.
    3 the files `<stem>-files/` under `.xv`, <stem> being `<name>-judge` or `<name>-judge-r<N>`: the brief, the patch of
      the unit and the full text at the tip of its changed code and tests; --also adds a file of the tip commit and
      --leave-out takes a changed file out of the patch too. A round after the first also gets the patch of the fix
      since the tip the round before judged and, as fixed findings, the H of that round's verdict file.
    4 a search of every byte that would be sent, once more without the mark a patch puts before a line: home folder path
      (with `-` for `/` too), git user name and mail, the secret forms of check_handoff.py, a NUL, text that is not
      UTF-8. A hit names the file and the kind; a setting that cannot be read refuses too. It does not know the name of another project, words of the user or a session id.
    5 the quota, then start, a `judge-prep` line (the full ids of base and tip, which the next round reads), open and
      call. `call` runs only when the sha256 values `open` wrote are the ones that were searched. After a hand-off
      (next=call) with the same files it goes on without another open.
    A round whose answer is there is not asked for again. stdout ends with `next: <what to do>` and the result line; a
    completed answer has its place, the questions it left open and what the reviewer read before them, and `next:` is
    the `review record` command, or, after a read outside the work folder or when a fixed finding is neither closed nor
    carried on by an H line, a word to show it to the user. --dry-run ends after 4 and writes no ledger line. A
    refusal exits 2 with its reason on stderr (`judge: <reason>`).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import platform
import re
import shlex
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


# --- judge -----------------------------------------------------------------------------------------------
# `judge <order file>`: the second judgment of a unit prepared from its order and called in this process. Every other
# script it needs is loaded inside Judge, so start, open and call need only this file and cross_critic.py.
JUDGE_USAGE = ("usage: cross_verify_run.py judge <order file> [--also PATH] [--leave-out PATH] [--round N] [--model M] "
               "[--effort E] [--dry-run]")
AGAIN = "run the same command again"
PREP = "judge-prep"  # the ledger line `judge` writes before `open`: the full commit ids it prepared from
FIXED_QUESTIONS = ("Q1", "Q2", "Q3", "Q4")
CONFIRM_QUESTIONS = ("Q1", "Q2")
ASK_SECTIONS = ("Purpose", "Decided limits", "Questions")
ASK_COMMENT = re.compile(r"<!--.*?-->", re.S)
UNFILLED = re.compile(r"<<[^<>\n]*>>")
OWN_QUESTIONS = 3  # the questions of its own a unit may ask beside the fixed ones
# every mark at the head of a line but a `+` right before the text: it may be the first character of a key body, whose
# line is known by its length, and no secret form is hidden by a `+` before it
LINE_MARK = re.compile(r"(?m)^[+\-> ]*[\-> ]")
ANSWER_LINE = re.compile(r"^(?:- )?([QF][0-9]+)(?: ·|:)[ \t]*(.*)$")
SHELL_CALL = re.compile(r"-l?c")
COMMIT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
ASK_TEMPLATE = """# Ask {key}

<!-- The part of the brief only a person can give, in English. Every round of {key} reads this one file. Fill in each
<<...>>, then run the same command again. Name no other project, quote no person, write no path of this machine. -->

## Purpose
{purpose}
<<check the lines above against the order and correct them, then remove this line>>

## Decided limits
<<one line per decided limit: a behavior that is meant, so no finding; or `- none`>>

## Questions
<!-- At most three questions of this unit beside the fixed ones. For a guard ask what it refuses wrongly, never for a
way past it. -->
<<one line `- <question>` each, or `- none`>>
"""
BRIEF_HEAD = """# Second judgment brief {stem}

## 0. Nature
- Read only. You read the files of your working folder and change nothing. Your last message is the whole text of your verdict.
- The aim is to break the change, not to pass it. Judge only what breaks when this change is merged.
- Do not look for another verdict of this unit. Do not run tests or scripts of the target: read both versions of the code and follow the input through them.
- Commands the unit talks about run in {shell} on {system}. A finding that needs another shell or a tool option this system lacks says so and is M.

## 1. What the unit is for (from its order)
{purpose}

## 2. What to read, and the fixed values
- base {base}, tip {tip}, tip-tree {tree}, {commits} commit(s), {changed} changed files
- Sent: {count} files beside this brief: {patches}, and the full text at the tip of {full}
- Not sent in full: {rest}. A finding that rests on code you could not read is marked (inferred).
- Left out on purpose, of the patches too: {left}
- The base version of a changed line is in the patch: a line that starts with `-` or with a space.
"""
ASK_FIRST = """
## 3. What to break
Decided limits, not findings:
{limits}

Questions. An ordinary input is a call, a file or a state that daily work with this tool makes.
Q1. Both versions: an ordinary input that the base and the tip answer differently although section 1 does not ask for it. Look in both directions: what the base took and the tip refuses, and what the base refused and the tip takes.
Q2. Loss: an ordinary input after which data, a record or a setting is gone, overwritten or written twice.
Q3. Dead end: a state daily work reaches that the tool neither finishes nor leaves by the next step it names.
Q4. Purpose: a sentence of section 1 that the tip does not keep for an ordinary input.
{own}"""
ASK_CONFIRM = """
## 3. What to check
This is confirmation round {round}. Round {before} judged the tip {old}, and a fix followed. Do not search the unit anew. Answer two closed questions only.
Q1. Is each fixed H finding below closed at the tip: does its input now give the right answer? Follow the code to its end.
Q2. Does a place the fix patch changes or adds make a new H in the sense of section 4?

Fixed H findings, as round {before} wrote them. Expected for each: at its input the tip no longer gives the answer the finding calls wrong, and gives what its fix part asks for.
{fixed}

The fix patch: {fix}

Decided limits, not findings:
{limits}

Write one line per fixed finding: F1 · closed (<path:line>), F1 · not closed (H1) or F1 · not answered: <why>. Tag every H that remains, right after its location field, with one of
- [H not closed]: a fixed finding that is still open at its own input
- [H same cause]: another input of the cause of a fixed finding
- [H new]: made by the fix; it is H only when its line holds `regress:`, or `class:` with `origin:`
"""
BRIEF_GRADES = """
## 4. H, M and L
- H: an answer to one of the questions that you followed to its end in both versions, with all of this in its line: the input as it is typed or written, what the base answers, what the tip answers, and either `regress:` or `class:` (one of data loss, secret, gate opens wrongly, stall) with `origin:` (the place the input comes from: a call site, a line of a record, or the common retry a refused model makes next; the code line that mishandles the input is where to fix it and is not an origin).
- M: every other real defect: one you did not follow to its end in both versions, an input someone has to build on purpose, a record edited by hand, two sessions writing at the same time, a gap in the tests, a difference in the wording of documents.
- L: wording, naming, a preference. Write no L.

## 5. The shape of your verdict (at most 60 lines and 6,000 characters, or it is not read at all)
- Line 1: pass or needs changes.
- Line 2: H n · M n · L 0. The numbers count the numbered finding lines.
- From line 3, one line per cause, not per input: H1 · <path:line> · {tag}class: <value> · origin: <place> · <input> -> base: <answer>, tip: <answer> · <how to fix it> (read). When other inputs have the same cause, add their number. At most 300 characters for an H, 160 for an M, and at most eight M. End each line with (read) or (inferred).
- Then one line per question of section 3{fixed}: Q1 · H1, M2 or Q1 · none or Q1 · not answered: <why>. These lines are not counted.
- No other line: no preface, no summary, no closing. The runner's end line is the last line.
"""


class Refuse(Exception):
    """`judge` sends nothing: why, the next step, and the words of its result line."""

    def __init__(self, why, then, outcome="user-action", reason="usage"):
        super().__init__(why)
        self.why, self.then, self.outcome, self.reason = why, then, outcome, reason


def judge_parser():
    parser = Parser(prog="cross_verify_run.py judge", add_help=False, allow_abbrev=False)
    parser.add_argument("order")
    parser.add_argument("--also", action="append", default=[])
    parser.add_argument("--leave-out", action="append", default=[])
    parser.add_argument("--round", type=int)
    parser.add_argument("--model")
    parser.add_argument("--effort")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--deadline-seconds", help=argparse.SUPPRESS)
    parser.add_argument("--retry-delays", help=argparse.SUPPRESS)
    return parser


def sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_cross_verify_run_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def say(line):
    quietly(lambda: print(line, flush=True))


def listed(names, none="none", shown=None):
    names = list(names)
    more = f" and {len(names) - shown} more" if shown and len(names) > shown else ""
    return (", ".join(names[:shown]) + more) or none


def section_of(text, head):
    found = re.search(rf"(?ms)^## {re.escape(head)}[ \t]*\n(.*?)(?=^## |\Z)", text)
    return found.group(1).strip() if found else ""


def readings(text):
    """The two texts the search reads for every file that would be sent, a patch or not: the text as it is, then without
    the marks at the head of each line (LINE_MARK). A patch puts `+`, `-` or a space there, a patch that is quoted,
    indented or itself a file of the unit more of them, and a form that looks at what stands left of it, or at a whole
    line, misses a secret behind them. A hit in either text counts."""
    return text, LINE_MARK.sub("", text)


def command_text(command):
    """The text of a shell call as the events file spells it (`<shell> -lc '<text>'`), else the command as it is."""
    try:
        words = shlex.split(command)
    except ValueError:
        return command
    return words[2] if len(words) == 3 and SHELL_CALL.fullmatch(words[1]) else command


class Judge:
    """One `judge`: the order and the ledgers read, the files made and searched, then start, open and call in this
    process. Nothing is written to the runner's ledger before every byte was searched and the quota was asked."""

    def __init__(self, args, stop):
        self.args, self.stop = args, stop
        self.call = Call(stop)  # it names the stage and the attempt of the result line
        self.dc, self.rr, self.rl = sibling("dispatch_check"), sibling("review_rounds"), sibling("rules_layer")
        self.stage = self.rr.XV_STAGE
        self.call.k, self.call.stage = self.stage, f"S{self.stage}"

    def ask(self, what, then, function, *args):
        """What another script's function returns; an error of it is a refusal that says what could not be read."""
        try:
            return function(*args)
        except Exception as exc:
            why = getattr(exc, "reason", None) or str(exc) or type(exc).__name__
            raise Refuse(f"{what} cannot be read ({why})", then) from None

    def git(self, *args):
        """The output bytes of a git command in the unit's tree; a refusal when git gives none."""
        out = self.dc.git_bytes(self.where, *args)
        if out is None:
            raise Refuse(f"git {args[0] if args[0] != '-c' else args[2]} failed in {self.where}", AGAIN)
        return out

    def by_hand(self):
        """The three commands `judge` stands for, for a unit it does not prepare."""
        at = f"--area {self.xv} --name {self.stem}"
        return (f"prepare this round by hand and search every file for traces before it is sent: cross_verify_run.py "
                f"start {at}; cross_verify_run.py open {at} --stage {self.stage} --work-folder <a new folder under the "
                f"temp folder> --file {self.stem}-xv-brief.md=<brief> --file <name>=<file>; cross_verify_run.py call "
                f"{at} --stage {self.stage} --model <model> --effort <effort>")

    # --- the order, the lane and the round --------------------------------------------------------------
    def read_order(self):
        dc, path = self.dc, Path(self.args.order).expanduser().absolute()
        o = self.o = self.ask(f"the order {path}", "give the path of the unit's order file", dc.Order, path, None)
        faults = []
        dc.check_header(o, faults)
        if o.name is None:
            faults.append(f"order: file name must end with {dc.ORDER_SUFFIX}")
        if faults:
            raise Refuse(faults[0], f"fix the order, then {AGAIN}")
        seal = dc.read_seal(dc.seal_dir(o) / f"{o.name}.json")
        if not isinstance(seal, dict):
            raise Refuse(f"the order {o.name} has no seal that can be read",
                         f"`{dc.ENTRY} dispatch order {shlex.quote(str(o.path))}`, then {AGAIN}")
        self.sealed = seal["entries"][0]
        lane, _, _, problem = self.rl.second_judgment_here(o.top)
        if problem:
            raise Refuse(f"the second-judgment lane of {o.top} cannot be read: {problem}",
                         "show this line to the user, who sets `## second-judgment`")
        if lane != self.rl.SECOND_JUDGMENT_OUTSIDE:
            raise Refuse(f"the second judgment of this project runs on the lane {lane}, not on the outside review tool",
                         f"`{dc.ENTRY} dispatch plan {shlex.quote(str(o.area))} {o.name} --role judge`")

    def read_round(self):
        rr, o = self.rr, self.o
        self.key = o.name + rr.JUDGE_SUFFIX
        then = "show this line to the user"
        self.top, self.state = self.ask("the folder of the round ledger", then, rr.state_location, o.top)
        self.rows = self.ask("the round ledger", then, rr.read_rows, self.state / rr.LEDGER_NAME, self.top)
        self.mine = [r for r in self.rows if r[0] == self.key]
        self.round = len(self.mine) + 1
        if self.args.round is not None and self.args.round != self.round:
            raise Refuse(f"{self.key} has {len(self.mine)} recorded round(s), so the next one is round {self.round}, "
                         f"not {self.args.round}", f"run the same command with --round {self.round}, or without it")
        self.xv = o.area / rr.XV_AREA
        self.stem = self.stem_of(self.round)
        if not NAME_RE.fullmatch(self.stem):
            raise Refuse(f"the runner takes only names of the form {NAME_RE.pattern}, and this round maps to "
                         f"{self.stem}", "name the unit in that form")

    def stem_of(self, rnd):
        return self.key if rnd == 1 else f"{self.key}-r{rnd}"

    def verdict_of(self, rnd):
        return self.o.area / f"{self.key}{self.rr.VERDICT_SUFFIX}{'' if rnd == 1 else f'.r{rnd}'}.md"

    def check_round(self):
        """What `review record` asks before it takes the round (review_rounds.outside_judge_problem), asked first."""
        rr, ha, o = self.rr, sibling("hook_agent"), self.o
        why = self.ask("the state of the round", "show this line to the user", lambda: rr.gate_problem(
            self.rows, self.state, self.top, self.key, o.area, lambda k, r: ha.exempt_problem(self.top, k, r), True)
            or ha.cap_problem(self.mine, rr.rounds_cap(*rr.layer_files(o.top, None), o.top)[0], self.top, self.key, "-"))
        if why:
            raise Refuse(f"round {self.round} would not be recorded: {why}", f"do what the reason above says, then {AGAIN}")

    def read_choice(self):
        code, line, warns = CRITIC.get(None)
        for warn in warns:
            say(f"notice: {warn}")
        choice = dict(part.split("=", 1) for part in line.split(" ") if "=" in part)
        if code or choice.get("provider") != TOOL:
            raise Refuse(f"the user's choice of the outside review tool is not {TOOL}: {line}",
                         "show this line to the user, who changes `## cross-critic` or `## second-judgment`")
        self.model, self.effort = self.args.model or choice["model"], self.args.effort or choice["effort"]

    # --- the commits --------------------------------------------------------------------------------------
    def apart(self):
        """The folders of the project's records, which are no part of the unit: relative paths of the tree."""
        return [rel.strip("/") for rel in dict.fromkeys((self.o.records_rel, self.o.improve_rel))
                if valid_name(rel.strip("/")) and PurePosixPath(rel).parts]

    def own_paths(self, paths):
        return [p for p in paths if not any(p == a or p.startswith(a + "/") for a in self.apart())]

    def beside(self, frags):
        """The paths outside the records that the write list names in the repository itself and that changed there
        since the first seal."""
        dc, o = self.dc, self.o
        named = [t for tree, items in frags if dc.tree_path(o, tree) == o.top for t in map(dc.item_text, items) if t]
        places = [dc.item_places(o, ".", text)[1] for text in named]
        places = self.own_paths([p.rstrip("/") for p in places if p])
        head = self.sealed_head(o.top)
        if not places or head is None:
            return []
        found = dc.git_out(o.top, "diff", "--name-only", head, "--", *(f":(literal){p}" for p in places))
        return found.splitlines() if found else []

    def sealed_head(self, where):
        trees = self.sealed.get("trees")
        for tree in trees.values() if isinstance(trees, dict) else ():
            if isinstance(tree, dict) and tree.get("path") == str(where) and isinstance(tree.get("head"), str):
                return tree["head"]
        return None

    def start_of(self, where):
        """(base, tip) of the unit in `where`: the tip is its HEAD; the base is where it left the repository's own
        HEAD, so a merged-in integration branch adds nothing, or in the repository itself the first seal's HEAD."""
        dc, top = self.dc, self.o.top
        tip = (dc.git_out(where, "rev-parse", "--verify", "-q", "HEAD") or "").strip()
        other = self.sealed_head(where) if where == top else (
            dc.git_out(top, "rev-parse", "--verify", "-q", "HEAD") or "").strip()
        base = (dc.git_out(where, "merge-base", other, tip) or "").strip() if other and tip else ""
        return base, tip

    def read_commits(self):
        dc, o = self.dc, self.o
        frags = dc.fragments(o)
        trees = [w for w in dc.named_trees(o, frags) if w != o.top] or [o.top]
        here = dc.common_dir(o.top)
        found = []
        for where in trees:
            if not where.is_dir() or dc.common_dir(where) != here:
                raise Refuse(f"the tree {where} the order names is not a worktree of {o.top} that is there",
                             self.by_hand())
            base, tip = self.start_of(where)
            if not (COMMIT_ID.fullmatch(base) and COMMIT_ID.fullmatch(tip)):
                raise Refuse(f"the commit the unit in {where} started from cannot be read", self.by_hand())
            found.append((where, base, tip))
        moved = [f for f in found if f[1] != f[2] or dc.status_paths(f[0], submodules=True)]
        both = [str(f[0]) for f in moved]
        if trees != [o.top] and self.beside(frags):
            both.append(str(o.top))
        if len(both) > 1:
            raise Refuse(f"the unit changed two trees ({listed(both)}), and one patch cannot hold both", self.by_hand())
        self.where, self.base, self.tip = (moved or found)[0]
        dirty = dc.status_paths(self.where, submodules=True)
        if dirty is None:
            raise Refuse(f"git status failed in {self.where}", AGAIN)
        dirty = self.own_paths(sorted(dirty))
        if dirty:
            raise Refuse(f"{self.where} holds changes that are not committed: {listed(dirty, shown=5)}",
                         f"commit them, then {AGAIN}; where the unit is never committed, {self.by_hand()}")
        self.changed = self.names(self.base, self.tip)
        if not self.changed:
            raise Refuse(f"the unit changed nothing: {self.base[:12]}..{self.tip[:12]} in {self.where} is empty"
                         f"{self.without_records(self.base)} (a unit that is merged already is empty too)",
                         f"commit the unit's work, then {AGAIN}")

    def records_since(self, start):
        """The records folders the commits from `start` to the tip changed."""
        return [a for a in self.apart() if self.git("diff", "--name-only", start, self.tip, "--", f":(literal){a}")]

    def without_records(self, start):
        """The words of an empty change that is empty only because the records are no part of a unit, else none."""
        found = self.records_since(start)
        return f" without the project's records, which it did change ({listed(a + '/' for a in found)})" if found else ""

    def names(self, start, end):
        out = self.diff(start, end, "--name-only", "-z").decode("utf-8", "surrogateescape")
        return [n for n in out.split("\0") if n]

    def diff(self, start, end, *options, left=()):
        """`git diff start end` without the records folders and the paths of `left`; no setting of the repository
        runs a program for it or hides a byte of a name."""
        aside = [f":(exclude,literal){p}" for p in (*self.apart(), *left)]
        return self.git("-c", "core.quotePath=false", "diff", "--no-ext-diff", "--no-textconv", "--no-color",
                        "--no-renames", *options, start, end, "--", ".", *aside)

    def read_before(self):
        """Of a confirmation round: the tip the round before judged, its H lines, and where the fix starts."""
        self.old = self.fixed = self.fix_from = None
        self.fix_note = ""
        if self.round == 1:
            return
        before, stem = self.round - 1, self.stem_of(self.round - 1)
        lines = ledger_read(self.xv, stem)
        ends = [i for i, r in enumerate(lines) if self.call.mine(r, "attempt-end") and r.get("outcome") == "completed"]
        preps = [r for r in lines[:ends[-1]] if r.get("kind") == PREP] if ends else []
        old = preps[-1].get("tip") if preps else None
        if not isinstance(old, str) or not COMMIT_ID.fullmatch(old) or self.dc.git_out(
                self.where, "rev-parse", "--verify", "-q", old + "^{commit}") is None:
            raise Refuse(f"the commit round {before} judged cannot be read: {ledger_file(self.xv, stem)} holds no "
                         f"{PREP} line of a commit that is there (a round called by hand leaves none)", self.by_hand())
        verdict = self.verdict_of(before)
        data = read_bytes(verdict)
        if hashlib.sha256(data).hexdigest() != self.mine[-1][5]:
            raise Refuse(f"{verdict} is not the verdict round {before} recorded, so its H cannot be read from it",
                         f"put back the recorded text, then {AGAIN}; or {self.by_hand()}")
        self.fixed = [ln for ln in data.decode("utf-8", "replace").split("\n")
                      if FINDING_RE.match(ln) and FINDING_RE.match(ln).group(1).startswith("H")]
        self.old = self.fix_from = old
        if self.dc.git_quiet(self.where, "merge-base", "--is-ancestor", self.base, old) != 0:
            # the integration branch came in since: git merges the unit's new base into the old tip on its own (it
            # writes the merged tree as loose objects, no ref), and what the tip has beyond that is the unit's
            merged = (self.dc.git_out(self.where, "merge-tree", "--write-tree", old, self.base) or "").strip()
            if COMMIT_ID.fullmatch(merged):
                self.fix_from = merged
                self.fix_note = (" The integration branch was merged in between; what it brought was taken out of this "
                                 "patch.")
            else:
                self.fix_note = (f" It also holds what a merge of the integration branch brought in, and the two could "
                                 f"not be told apart: a changed place that is not in {self.stem}-diff.patch came with "
                                 f"the merge and is no finding.")
        if not self.names(self.fix_from, self.tip):
            raise Refuse(f"the unit changed nothing since round {before} judged {old[:12]}"
                         f"{self.without_records(self.fix_from)}",
                         f"commit the fix, then {AGAIN}")

    # --- the files ----------------------------------------------------------------------------------------
    def read_ask(self):
        """The one file a person writes; it is made as a template when it is not there."""
        path = self.ask_file = self.xv / f"{self.key}-ask.md"
        if not path.is_file():
            purpose = (self.o.value("goal") or "").split(self.dc.KO_LABELS["clause"])[0].strip()
            try:
                self.xv.mkdir(exist_ok=True)
                with open(path, "x", encoding="utf-8", newline="\n") as fh:
                    fh.write(ASK_TEMPLATE.format(key=self.key, purpose=purpose))
            except OSError as exc:
                raise Refuse(f"{path} cannot be written ({type(exc).__name__})", AGAIN) from None
            raise Refuse(f"{path.name} was not there; a template was written", f"fill in {path}, then {AGAIN}")
        self.asked_text = self.ask(f"{path}", AGAIN, lambda: path.read_bytes().decode("utf-8")).replace("\r\n", "\n")
        text = ASK_COMMENT.sub("", self.asked_text)
        left = UNFILLED.findall(re.sub(r"`[^`\n]*`", "", text))  # `<<x>>` in backticks is quoted, not left open
        if left:
            raise Refuse(f"{path.name} is not filled in: {listed(left, shown=3)}", f"fill in {path}, then {AGAIN}")
        parts = [section_of(text, head) for head in ASK_SECTIONS]
        empty = [head for head, part in zip(ASK_SECTIONS, parts) if not part]
        if empty:
            raise Refuse(f"{path.name} has nothing under {listed('`## ' + head + '`' for head in empty)} (`- none` when "
                         f"there is none)", f"fill in {path}, then {AGAIN}")
        self.purpose, self.limits = parts[:2]
        own = [" ".join(q.split()) for q in re.split(r"(?m)^[-*] ", parts[2])]  # a question may go on over lines
        self.own = [q for q in own if q and q.lower().rstrip(".") != "none"]
        if len(self.own) > OWN_QUESTIONS:
            raise Refuse(f"{path.name} asks {len(self.own)} questions of its own; three is the most",
                         f"leave the {OWN_QUESTIONS} that matter in {path}, then {AGAIN}")

    def blob(self, rel):
        """The bytes of the regular file `rel` of the tip commit, or None when the commit holds no such file."""
        entries = [e for e in self.git("ls-tree", "-z", self.tip, "--", rel).split(b"\0") if e]
        meta, _, name = entries[0].partition(b"\t") if len(entries) == 1 else (b"", b"", b"")
        if not meta.startswith(b"100") or name != os.fsencode(rel):
            return None
        return self.git("cat-file", "blob", meta.split()[2].decode("ascii"))

    def make_files(self):
        """{name: bytes} of everything that would be sent, in self.files; the brief is first."""
        args, left = self.args, self.args.leave_out
        fixed = self.names(self.fix_from, self.tip) if self.old else []
        every = list(dict.fromkeys(self.changed + fixed))
        for name in left:
            if name not in every:
                raise Refuse(f"--leave-out {name} is no changed file of the unit (a path from the top of the "
                             f"repository, as git diff --name-only prints it)", "run the same command with a changed file")
        self.left = [*left, *(f"{a}/ (the project's records)" for a in self.records_since(self.base))]
        patches = {f"{self.stem}-diff.patch": (self.base, "the whole unit, git diff base..tip")}
        if self.old:
            patches = {f"{self.stem}-fix.patch": (self.fix_from, f"the fix since {self.old[:12]}"), **patches}
        brief = f"{self.stem}-xv-brief.md"
        taken = {brief, *patches} & {*every, *args.also}
        if taken:
            raise Refuse(f"a file of the unit has a name the runner uses: {listed(sorted(taken))}", self.by_hand())
        files = {name: self.diff(start, self.tip, left=left) for name, (start, _) in patches.items()}
        if not all(files.values()):
            raise Refuse(f"nothing is left of a patch without {listed(left)}", self.by_hand())
        full = []
        for name in self.changed:  # not `every`: a fix patch a merge is mixed into names files of other units
            kind = self.dc.path_class(name, False)
            data = self.blob(name) if name not in left and (kind["code"] or kind["test"]) else None
            if data is not None:
                full.append(name)
                files[name] = data
        split = [n for n in full if "=" in n]  # `open` takes NAME=SOURCE and cuts at the first `=`
        if split:
            raise Refuse(f"the runner takes no file with `=` in its name: {listed(split)}", "run the same command with "
                         + " ".join(f"--leave-out {shlex.quote(n)}" for n in split)
                         + " (the brief then names what was left out)")
        for name in args.also:
            data = self.blob(name) if valid_name(name) and name not in left and self.own_paths([name]) else None
            if data is None:
                raise Refuse(f"--also {name} is no file of the commit {self.tip[:12]} (a path from the top of the "
                             f"repository; a file outside a commit, a left-out one or a record is never sent)",
                             "run the same command without it")
            if "=" in name:
                raise Refuse(f"the runner takes no file with `=` in its name: --also {name}",
                             "run the same command without it")
            full += [name] if name not in files else []
            files[name] = data
        self.asked = [*CONFIRM_QUESTIONS] if self.old else [*FIXED_QUESTIONS]
        if self.old:
            self.asked = [f"F{n}" for n in range(1, len(self.fixed) + 1)] + self.asked
        else:
            self.asked += [f"Q{n}" for n in range(5, 5 + len(self.own))]
        text = self.brief_text(files, patches, full, [n for n in every if n not in full and n not in left])
        self.files = {brief: text.encode("utf-8", "surrogateescape"), **files}

    def brief_text(self, files, patches, full, rest):
        about = [f"{name} ({what}, {files[name].count(chr(10).encode())} lines, sha256 "
                 f"{hashlib.sha256(files[name]).hexdigest()[:12]})" for name, (_, what) in patches.items()]
        shell = os.environ.get("SHELL")
        head = BRIEF_HEAD.format(
            stem=self.stem, shell=shell_version(shell), system=f"{platform.system()} {platform.release()}",
            purpose=self.purpose, base=self.base[:12], tip=self.tip[:12],
            tree=self.git("rev-parse", self.tip + "^{tree}").decode("ascii").strip()[:12],
            commits=self.git("rev-list", "--count", f"{self.base}..{self.tip}").decode("ascii").strip(),
            changed=len(self.changed), count=len(files), patches=listed(about), full=listed(full, "no file"),
            rest=listed(rest, "nothing"), left=listed(self.left, "nothing"))
        if not self.old:
            own = "".join(f"Q{n}. {q}\n" for n, q in enumerate(self.own, 5))
            return head + ASK_FIRST.format(limits=self.limits, own=own) + BRIEF_GRADES.format(tag="", fixed="")
        fixed = "\n".join(f"F{n}. {line}" for n, line in enumerate(self.fixed, 1)) or "- none"
        return head + ASK_CONFIRM.format(
            round=self.round, before=self.round - 1, old=self.old[:12], fixed=fixed, limits=self.limits,
            fix=f"{self.stem}-fix.patch.{self.fix_note}") + BRIEF_GRADES.format(
                tag="[H new] ", fixed=" and per fixed finding")

    # --- the search ---------------------------------------------------------------------------------------
    def read_traces(self):
        """What is searched for: the home folder, the git name and mail of the unit's tree, and the secret forms. A
        value git says is not set is nothing to search for; a value that cannot be read refuses."""
        self.handoff = sibling("check_handoff")
        home = self.ask("the home folder", AGAIN, Path.home)
        homes = {str(home), str(home.resolve())}
        if any(len(Path(h).parts) < 2 for h in homes):
            raise Refuse("the home folder is the root folder, so its path cannot be searched for",
                         "set HOME to the home folder, then " + AGAIN)
        # tools name a folder after a path with `-` for `/`; a home right under the root (`-root`) is an option's name
        homes |= {h.replace("/", "-") for h in homes if len(Path(h).parts) > 2}
        self.traces = [("home folder path", re.compile(re.escape(h) + r"(?![A-Za-z0-9_])")) for h in sorted(homes)]
        for key, kind in (("user.name", "git user name"), ("user.email", "git user email")):
            try:
                proc = subprocess.run(["git", "-C", str(self.where), "config", key], stdin=subprocess.DEVNULL,
                                      capture_output=True, timeout=60)
                value = proc.stdout.decode("utf-8").strip()
                code = proc.returncode
            except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
                value, code = "", None
            if code not in (0, 1):
                raise Refuse(f"the git setting {key} cannot be read, so the files cannot be searched for it",
                             f"repair `git config {key}`, then {AGAIN}")
            if not value:
                say(f"notice: git {key} is not set, so there is no {kind} to search for")
                continue
            word = re.escape(value) if key == "user.email" else rf"(?<![A-Za-z0-9_]){re.escape(value)}(?![A-Za-z0-9_])"
            self.traces.append((kind, re.compile(word, re.I)))

    def hits(self, data):
        """The kinds of trace in `data`, never a value."""
        if b"\0" in data:
            return ["not text (a NUL byte)"]
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return ["not text (not UTF-8), so it cannot be searched"]
        found = []
        for reading in readings(text):
            found += [kind for kind, rx in (*self.traces, *self.handoff.SECRET_PATTERNS) if rx.search(reading)]
            found += [self.handoff.KEY_KIND] if self.handoff.key_blocks(reading.split("\n")) else []
        return list(dict.fromkeys(found))

    def search(self):
        """Every byte that would be sent; a hit names the file it came from and the kind."""
        left, bad, ask_hit, other = self.args.leave_out, {}, False, False
        for name, data in self.files.items():
            kinds = self.hits(data)
            if not kinds:
                continue
            if name == f"{self.stem}-xv-brief.md":
                ask_hit = bool(self.hits(self.asked_text.encode("utf-8")))
                other = other or not ask_hit
                bad[self.ask_file.name if ask_hit else "the brief (a file name, or a fixed finding)"] = kinds
            elif name.endswith(".patch") and name.startswith(self.stem + "-"):
                start = self.fix_from if name == f"{self.stem}-fix.patch" else self.base
                own = {n: self.hits(self.git_one(start, n)) for n in self.names(start, self.tip) if n not in left}
                own = {n: k for n, k in own.items() if k}
                other = other or not own
                for n, k in (own or {name: kinds}).items():
                    bad[n] = list(dict.fromkeys(bad.get(n, []) + k))
            else:
                bad[name] = list(dict.fromkeys(bad.get(name, []) + kinds))
        if not bad:
            return
        then = [f"correct {self.ask_file}"] if ask_hit else []
        out = [n for n in bad if n in self.changed or (self.old and n in self.names(self.fix_from, self.tip))]
        if out:
            then.append("run the same command with " + " ".join(f"--leave-out {shlex.quote(n)}" for n in out)
                        + " (the brief then names what was left out), or commit the file without it")
        if [n for n in bad if n in self.args.also and n not in out]:
            then.append("leave out the --also of that file")
        if other or not then:
            then.append(self.by_hand())
        raise Refuse("; ".join(f"{name}: {listed(kinds)}" for name, kinds in bad.items())
                     + " (found by the search before sending; the value is not shown)", "; ".join(then))

    def git_one(self, start, name):
        """The part of the patch from `start` that is about the one file `name`."""
        return self.git("-c", "core.quotePath=false", "diff", "--no-ext-diff", "--no-textconv", "--no-color",
                        "--no-renames", start, self.tip, "--", f":(literal){name}")

    def write_files(self):
        """The searched bytes in `<stem>-files/`, the folder `open` and `call` copy from, and the sent list."""
        self.folder = self.xv / f"{self.stem}-files"
        self.shas = {name: hashlib.sha256(data).hexdigest() for name, data in self.files.items()}
        try:
            if self.folder.is_dir() and not self.folder.is_symlink():
                shutil.rmtree(self.folder)
            for name, data in self.files.items():
                target = self.folder / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with open(target, "wb") as fh:
                    fh.write(data)
            sent = [f"# Sent list {self.stem}", "", f"## S{self.stage} call (work folder files: {len(self.files)})"]
            sent += [f"- {name} (sha256 {digest[:12]})" for name, digest in self.shas.items()]
            sent.append(f"- held back: {listed(self.left)}")
            with open(self.xv / f"{self.stem}-xv-sent.md", "wb") as fh:
                fh.write(("\n".join(sent) + "\n").encode("utf-8", "surrogateescape"))
        except OSError as exc:
            raise Refuse(f"the files cannot be written under {self.xv} ({type(exc).__name__})",
                         f"make room for {self.folder}, then {AGAIN}") from None
        say(f"sends to {TOOL}: {self.key}: {len(self.files)} files, {sum(map(len, self.files.values()))} bytes "
            f"(round {self.round}, {self.base[:12]}..{self.tip[:12]} of {self.where}) with {self.model} · "
            f"{self.effort}: {listed(self.files, shown=12)}")

    # --- the call -----------------------------------------------------------------------------------------
    def check_quota(self):
        reason, resets_at = check_quota()
        if reason == "exhausted":
            raise Refuse(f"{TOOL} has no quota left; resets at {reset_text(resets_at)}", f"after that {AGAIN}",
                         "quota", "exhausted")
        if reason != "ok":
            raise Refuse(f"the quota of {TOOL} cannot be read ({reason})", f"check that {TOOL} runs and is logged in, "
                                                                           f"then {AGAIN}")

    def step(self, command, *argv):
        """start, open or call in this process: (its Call, how it ended)."""
        return ended([command, "--area", str(self.xv), "--name", self.stem, *argv], self.stop)

    def opened(self, lines):
        """True when the last stage-open line of `lines` holds the files that were searched, and no other."""
        record = self.call.stage_open(lines) or {}
        files = record.get("work_files") if isinstance(record.get("work_files"), list) else []
        return len(files) == len(self.shas) and {f.get("name"): f.get("sha256") for f in files} == self.shas

    def send(self):
        """(the Call, how it ended). A run that handed off with the same files goes on without another `open`, whose
        resume line would give it its retries again and drop its wait."""
        lines = ledger_read(self.xv, self.stem)
        # the brief names the base and the tip, so the same files are the same commits
        goes_on = self.call.handoff_wait(lines) is not None and not self.call.unfinished(lines) and self.opened(lines)
        if not goes_on:
            work = Path(tempfile.gettempdir()).resolve() / (
                f"{self.stem}-S{self.stage}-" + hashlib.sha256(str(self.xv).encode("utf-8", "surrogateescape")).hexdigest()[:8])
            if safe_work_folder(str(work)) is None:
                raise Refuse(f"the work folder {work} is not outside the home folder",
                             f"set TMPDIR to a folder outside it, then {AGAIN}")
            call, end = self.step("start")
            if end.reason != "ok":
                return call, end
            ledger_append(self.xv, self.stem, {"kind": PREP, "stage": self.call.stage, "lane": TOOL, "base": self.base,
                                               "tip": self.tip, "asked": self.asked})
            sources = [part for name in self.files for part in ("--file", f"{name}={self.folder / name}")]
            call, end = self.step("open", "--stage", str(self.stage), "--work-folder", str(work), *sources)
            if end.reason != "ok":
                return call, end
            if not self.opened(ledger_read(self.xv, self.stem)):
                raise Refuse(f"the files under {self.folder} are not the ones that were searched any more", AGAIN,
                             reason="source-changed")
        more = [part for flag, value in (("--deadline-seconds", self.args.deadline_seconds),
                                         ("--retry-delays", self.args.retry_delays)) if value for part in (flag, value)]
        return self.step("call", "--stage", str(self.stage), "--model", self.model, "--effort", self.effort, *more)

    # --- the end ------------------------------------------------------------------------------------------
    def completed(self, lines):
        """The completed attempt-end line of this round's name, or None; two are the user's to see."""
        ends = [r for r in lines if self.call.mine(r, "attempt-end") and r.get("outcome") == "completed"]
        if len(ends) > 1:
            raise Refuse(f"{ledger_file(self.xv, self.stem)} holds {len(ends)} completed answers of one name, and none "
                         f"of them is recorded", "show this line to the user")
        return ends[0] if ends else None

    def outside_reads(self, lines, end):
        """(reads outside the work folder, commands that cannot be judged, commands) of the completed attempt's events
        file, or None when that file cannot be read."""
        label = end.get("attempt")
        start = next((r for r in reversed(lines) if self.call.mine(r, "attempt-start") and r.get("attempt") == label), {})
        name = (start.get("files") or {}).get("events")
        opened = self.call.stage_open(lines[:lines.index(end)])
        try:
            data = (self.xv / name).read_bytes()
            work, home, commands, unread = opened["work_folder"], str(Path.home()), {}, 0
        except (OSError, TypeError, KeyError, RuntimeError):
            return None
        for n, raw in enumerate(data.split(b"\n")):
            try:
                event = json.loads(raw) if raw.strip() else {}
                item = event.get("item") or {}
                if item.get("type") == "command_execution":
                    commands[item.get("id") or n] = item["command"]
            except (ValueError, AttributeError, KeyError):
                unread += 1
        judge, outside = sibling("cross_verify").judge_command_text, 0
        for command in commands.values():
            try:
                found = judge(command_text(command), work, home, self.stem, str(self.xv), (), self.stage)[2]
            except ValueError:
                found = [("hidden", "command")]
            outside += sum(f[0] == "outside" for f in found)
            unread += any(f[0] in ("hidden", "unknown") for f in found)
        return outside, unread, len(commands)

    def report(self, lines, end):
        """What the main session needs of a completed answer, never its text: where it is, the questions it left
        open, what the reviewer read, and the next step."""
        answer = self.xv / f"{self.stem}-xv-{OUTPUT_PARTS[self.stage]}.md"
        say(f"answer: {answer}")
        preps = [r for r in lines[:lines.index(end)] if r.get("kind") == PREP]
        asked = preps[-1].get("asked") if preps else None
        text = answer_text(answer)  # None: moved or gone since, which `review record` judges
        plain = re.sub(r"[*`]", "", text or "")  # an answer may set its words in bold or as code
        given = dict(m.groups() for m in map(ANSWER_LINE.match, plain.split("\n")) if m)
        missing = [q for q in asked if given.get(q, "not answered").lower().startswith("not answered")] \
            if isinstance(asked, list) and text is not None else []
        if missing:
            say(f"notice: not answered: {listed(missing)}")
        reads = self.outside_reads(lines, end)
        if reads and reads[1]:
            say(f"notice: {reads[1]} of the reviewer's {reads[2]} commands cannot be judged as reads of the work folder "
                f"only; they are in the events file of attempt {end.get('attempt')}")
        if reads is None or reads[0]:
            what = "what the reviewer read cannot be read from its events file" if reads is None else (
                f"{reads[0]} read(s) outside the work folder, listed in the events file of attempt {end.get('attempt')}")
            say(f"next: show this to the user and record nothing: {what} under {self.xv}")
            return
        held = {m.group(1) for m in map(FINDING_RE.match, (text or "").split("\n")) if m}
        fixed = [q for q in asked if q.startswith("F")] if isinstance(asked, list) else []
        still = [q for q in fixed if q in missing or not (  # closed, or an H line of the answer carries it on
            given.get(q, "").lower().startswith("closed") or held & set(re.findall(r"\bH[0-9]+\b", given.get(q, ""))))]
        if still:
            say(f"next: show this to the user before anything is recorded: the answer neither says that {listed(still)} "
                f"of the fixed findings is closed nor has an H line for it, so a record would drop it")
            return
        say(f"next: `{self.dc.ENTRY} review record {shlex.quote(str(self.o.top))} "
            f"{shlex.quote(str(self.verdict_of(self.round)))}`")

    def finish(self, lines, end):
        self.report(lines, end)
        self.call.label = end.get("attempt")
        self.call.exit = str(end.get("exit"))
        return self.call.finish(End("completed", "ok"))

    def go(self):
        self.read_order()
        self.read_round()
        lines = ledger_read(self.xv, self.stem)
        end = self.completed(lines)
        if end:
            say(f"notice: {self.key} round {self.round} has its answer already; nothing was sent")
            return self.finish(lines, end)
        if any(runner_alive(r.get("pid")) for r in self.call.unfinished(lines)):
            raise Refuse(f"a call of {self.stem} still runs", f"wait for it, then {AGAIN}", "engine-unknown",
                         "attempt-unfinished")
        self.check_round()
        self.read_choice()
        self.read_commits()
        self.read_before()
        self.read_ask()
        self.read_traces()
        self.make_files()
        self.search()
        self.write_files()
        if self.args.dry_run:
            say("next: run the same command without --dry-run; nothing was sent")
            self.call.k = None
            return self.call.finish(End("completed", "ok"))
        self.check_quota()
        call, end = self.send()
        if end.outcome == "completed":
            lines = ledger_read(self.xv, self.stem)
            return self.finish(lines, self.completed(lines))
        if end.reason == "attempts-cap":
            say(f"next: show this to the user: {self.stem} has used all its calls without an answer, and this round has "
                f"no other name")
        else:
            say(f"next: {AGAIN}" + ("" if end.handoff else ", once what the notice says is done"))
        return call.finish(end)


def shell_version(shell):
    """The first line of `<shell> --version`, for the brief; without one, the name of the shell."""
    if not shell:
        return "an unknown shell"
    found = cli_version(shell)
    return found if found != "unknown" else PurePosixPath(shell).name


def judge(argv, stop):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        args = judge_parser().parse_args(argv)
        if (args.model is not None and not MODEL_RE.fullmatch(args.model)) or (
                args.effort is not None and not TOOL_EFFORT_RE.fullmatch(args.effort)):
            raise UsageError("--model and --effort take one name each")
        return Judge(args, stop).go()
    except UsageError as exc:
        why, then, end = f"{exc}", JUDGE_USAGE, End("user-action", "usage", code=2)
    except Refuse as exc:
        why, then, end = f"nothing is sent: {exc.why}", exc.then, End(exc.outcome, exc.reason, code=2)
    except LedgerError as exc:
        why, then, end = f"the runner's ledger cannot be used ({exc})", "show this line to the user", End(
            "engine-unknown", "ledger-write", code=3)
    except Exception as exc:
        why, then, end = f"{type(exc).__name__}: {exc}", "show this line to the user", End(
            "engine-unknown", "runner-error", code=3)
    quietly(lambda: print(f"judge: {why}", file=sys.stderr, flush=True))
    say(f"next: {then}")
    return Call(stop).finish(end)


def ended(argv, stop):
    """(the Call, how it ended) of one start, open or call."""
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
    return call, end


def run(argv, stop):
    call, end = ended(argv, stop)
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
        given = sys.argv[1:] if argv is None else list(argv)
        return judge(given[1:], stop) if given[:1] == ["judge"] else run(argv, stop)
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
