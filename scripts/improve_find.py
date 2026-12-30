#!/usr/bin/env python3
"""Count from the session records of a window where the hooks stopped a session.

  improve_find.py [--days N | --since WHEN [--until WHEN]] [--top N] [--pointers FILE] [--no-ask] [--skip TEXT]...

WHEN is UTC, `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SS`; a date alone as --until runs to the end of that day, and both ends
are in the window. The default window is the last DAYS days, the default table TOP rows.

It reads every `.jsonl` under ~/.claude/projects once (main and subagent transcripts), leaving out the projects whose
folder name holds `-tmp` or `-var-folders` or a --skip text, and counts four signals: a devenv refusal of PreToolUse,
a Stop block, a SubagentStop send-back and a Bash call of an engine script that ended in an error. A refused Bash,
Read, Write or Edit call is asked of the present hook_read.py again (judged() only, with the present user layer and
state; no command of a record is run). The report holds kinds, counts and estimated tokens, never a text of a record. --pointers
writes where each signal stands (session, call, file and line; no text) to a new file outside ~/.claude, mode 0600.

Nothing is written under ~/.claude: no bytecode and, unlike the other engine scripts, no usage record.

Exit: 0 a report (also with nothing to count), 2 a wrong argument or a record folder that cannot be read.

Limits: an answer asked again is the answer of the present state; transcripts are deleted after a while, so only what
is still there is counted; time lost without a refusal is not seen; a command typed in a shell is in no transcript;
records moved with CLAUDE_CONFIG_DIR are not read.
"""
import sys

sys.dont_write_bytecode = True  # before a sibling is loaded: an installed copy lies under ~/.claude/plugins

import argparse
import collections
import contextlib
import functools
import importlib.util
import io
import json
import os
import re
import stat
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

DAYS, TOP, MAX_DAYS = 14, 12, 36500
STAMP, DAY = "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"
TEMPORARY = ("-tmp", "-var-folders")  # in the folder name of a project that ran in a temporary folder
ASKED = ("Bash", "Read", "Write", "Edit")
STATE_GUARDS = (4, 14, 17)  # with a gone folder and a Read, answers that hang on the state of now
MARK = re.compile(r"\[devenv[\] ]")
RETURN_LENGTH = re.compile(r"\d-(?:line|character) return;")
POINTER_SENTENCES = ("More than one line starts with `return file:`", "The path in the `return file:` line")
STOP_LINES = (("returned-lane", ("- returned lane",)), ("waiting-row", ("- waiting row",)),
              ("main-idle", ("- main idle",)), ("close-line", ("- close line",)),
              ("table-end-line", ("- the table ", "- the remaining-work table ", "- a remaining-work table")))
# What the engine means to do, each with the document that says so: listed last, marked `by design`.
BY_DESIGN = {
    ("refused", "guard 0"): ("docs/reference.md","Refuses a Read of a text file over 32 KiB or 400 lines unless it asks for a "
                                          "line range within the limit"),
    ("refused", "guard 20"): ("docs/reference.md","A subagent may not start a Bash command in the background"),
    ("blocked", "context"): ("docs/reference.md","Blocks the end of the turn and asks for `/devenv:handoff` and the end of the "
                                          "turn"),
}
SIDES = (("here", "main"), ("here", "sub"), ("others", "main"), ("others", "sub"))
SCRIPTS = Path(__file__).resolve().parent


class Wrong(Exception):
    """Exit 2 with this one line."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Wrong(message)


def load(path):
    spec = importlib.util.spec_from_file_location(f"devenv_find_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def arguments(argv):
    parser = Parser(prog="improve_find.py", description="count where the hooks stopped sessions")
    parser.add_argument("--days", help=f"the last N days (default {DAYS})")
    parser.add_argument("--since", help="UTC, YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS")
    parser.add_argument("--until", help="as --since; with it only")
    parser.add_argument("--top", default=str(TOP), help=f"table rows (default {TOP})")
    parser.add_argument("--pointers", help="a new file outside ~/.claude for where each signal stands")
    parser.add_argument("--no-ask", action="store_true", help="do not ask the present hook about refused calls")
    parser.add_argument("--skip", action="append", default=[], help="leave out projects whose folder name holds TEXT")
    args = parser.parse_args(argv)
    args.top = positive("--top", args.top)
    now = datetime.now(timezone.utc)
    if args.since is None:
        if args.until is not None:
            raise Wrong("--until needs --since")
        days = DAYS if args.days is None else positive("--days", args.days)
        if days > MAX_DAYS:
            raise Wrong(f"--days takes at most {MAX_DAYS}")
        args.since, args.until = (now - timedelta(days=days)).strftime(STAMP), now.strftime(STAMP)
    else:
        if args.days is not None:
            raise Wrong("--days and --since do not go together")
        args.since = moment("--since", args.since, "T00:00:00")
        args.until = now.strftime(STAMP) if args.until is None else moment("--until", args.until, "T23:59:59")
        if args.since > args.until:
            raise Wrong("--since is after --until")
    return args


def positive(option, text):
    if not re.fullmatch(r"\d{1,9}", text) or int(text) < 1:
        raise Wrong(f"{option} takes a whole number from 1")
    return int(text)


def moment(option, text, day_end):
    for form in (STAMP, DAY):
        with contextlib.suppress(ValueError):
            value = datetime.strptime(text, form)
            return value.strftime(STAMP) if form == STAMP else value.strftime(DAY) + day_end
    raise Wrong(f"{option} takes YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS")


def pointer_place(text):
    """Where --pointers may write: a new file whose folder is there and is not ~/.claude or below it."""
    target = Path(os.path.realpath(text))
    claude = Path(os.path.realpath(Path.home() / ".claude"))
    if os.path.lexists(text) or target.exists():
        raise Wrong("--pointers: the file exists")
    if not target.parent.is_dir():
        raise Wrong("--pointers: its folder is not there")
    lower = [str(p).casefold() for p in target.parents]
    if str(claude).casefold() in lower or \
            (claude.is_dir() and any(os.path.samefile(p, claude) for p in target.parents)):
        raise Wrong("--pointers: not under ~/.claude")
    return target


def here_key():
    """The record folder name of the repository the command is called from, or None outside git."""
    try:
        proc = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    top = proc.stdout.strip() if proc.returncode == 0 else ""
    return re.sub(r"[^A-Za-z0-9]", "-", top) if top else None


def tokens(text):
    """An estimate: 0.413 tokens per ASCII character, 1.674 per other one."""
    other = sum(ord(c) > 127 for c in text)
    return round(1.674 * other + 0.413 * (len(text) - other))


def said_of(content):
    if isinstance(content, str):
        return content
    return "\n".join(str(b.get("text") or "") for b in content or [] if isinstance(b, dict))


def stop_kinds(text):
    if "Context is at" in text[:60]:
        return ["context"]
    kinds = ["evidence"] if "Evidence files changed" in text[:60] else []
    for line in text.split("\nWays out")[0].split("\n"):
        kinds += [name for name, starts in STOP_LINES if line.startswith(starts)]
    return list(dict.fromkeys(kinds)) or ["other"]


def back_kinds(text):
    found = (("length", RETURN_LENGTH.search(text)), ("mark", "No result line says how it was checked." in text),
             ("pointer", any(s in text for s in POINTER_SENTENCES)), ("evidence field", "regress:" in text))
    return [name for name, there in found if there] or ["other"]


class Records:
    """What one pass over the record files finds."""

    def __init__(self, since, until):
        self.since, self.until = since, until
        self.signals, self.seen = [], []
        self.bash, self.stops, self.subs = collections.Counter(), collections.Counter(), collections.Counter()
        self.files = self.bad_files = self.bad_lines = 0
        usage = load(SCRIPTS / "usage_log.py")
        entry = load(SCRIPTS.parent / "baseline" / "files" / "scripts" / "devenv_engine.py")
        self.entry = {name: script[:-3] for name, (script, _) in entry.COMMANDS.items()}
        names = "|".join(sorted(script[:-3] for script in usage.MODES))
        self.engine = re.compile(r"(?:devenv_engine\.py\"?\s+(?:--gate\s+)?([a-z-]+)|/scripts/(" + names + r")\.py)")

    def read(self, base, skip, here):
        if not base.exists():
            return  # no records yet: not an unreadable folder
        floor = datetime.strptime(self.since, STAMP).replace(tzinfo=timezone.utc).timestamp() - 2 * 86400

        def unread(_error):
            self.bad_files += 1

        for folder, folders, names in os.walk(base, onerror=unread):
            if Path(folder) == base:
                folders[:] = [f for f in folders if not any(t in f for t in (*TEMPORARY, *skip))]
            folders.sort()
            for name in sorted(names):
                if not name.endswith(".jsonl"):
                    continue
                path = Path(folder) / name
                try:
                    found = path.stat()
                    if found.st_mtime < floor:
                        continue
                    if not stat.S_ISREG(found.st_mode):
                        raise OSError("not a regular file")
                    with path.open(encoding="utf-8", errors="replace") as fh:
                        self.one(path, path.relative_to(base).parts, here, fh)
                    self.files += 1
                except OSError:
                    self.bad_files += 1

    def one(self, path, parts, here, lines):
        sub = path.name.startswith("agent-")
        side = ("here" if parts[0] == here else "others", "sub" if sub else "main")
        state = {"uses": {}, "done": set(), "cwd": None, "lived": False}
        base = {"side": side, "file": str(path), "session": parts[1] if len(parts) > 2 else path.stem,
                "project": parts[0]}
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                self.record(json.loads(line), dict(base, line=number), state)
            except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
                self.bad_lines += 1
        if sub and state["lived"]:
            self.subs[side] += 1

    def record(self, data, base, state):
        stamp = (data.get("timestamp") or "")[:19]
        if stamp and not self.since <= stamp <= self.until:
            return
        state["cwd"] = data.get("cwd") or state["cwd"]
        if stamp:
            state["lived"] = True
            self.seen = [min([stamp, *self.seen[:1]]), max([stamp, *self.seen[1:]])]
        base["ts"] = stamp
        kind, message = data.get("type"), data.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if kind == "assistant":
            for block in content if isinstance(content, list) else []:
                if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("id") not in state["uses"]:
                    state["uses"][block["id"]] = {"tool": block.get("name"), "input": block.get("input") or {},
                                                  "cwd": data.get("cwd") or state["cwd"]}
                    self.bash[base["side"]] += block.get("name") == "Bash"
        elif kind == "user" and isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("is_error"):
                    self.error_result(block, base, state)
        elif kind == "attachment":
            attached = data.get("attachment") or {}
            event = attached.get("hookEvent")
            if attached.get("type") != "hook_blocking_error" or event not in ("Stop", "SubagentStop"):
                return
            error = attached.get("blockingError")
            text = str((error.get("blockingError") if isinstance(error, dict) else error) or "")
            signal, kinds = ("blocked", stop_kinds(text)) if event == "Stop" else ("sent back", back_kinds(text))
            self.signals.append(dict(base, signal=signal, kinds=kinds, call=attached.get("toolUseID"),
                                     cost=tokens(text)))
        elif kind == "system" and data.get("subtype") == "stop_hook_summary" and base["side"][1] == "main":
            self.stops[base["side"]] += 1

    def error_result(self, block, base, state):
        call = block.get("tool_use_id")
        used = state["uses"].get(call)
        if used is None or call in state["done"]:
            return
        said = said_of(block.get("content"))
        mark = MARK.search(said, 0, 200)
        command = used["input"].get("command") if used["tool"] == "Bash" else None
        if mark and said.lstrip().startswith("PreToolUse"):
            cost = tokens(said) + tokens(json.dumps(used["input"], ensure_ascii=False))
            self.signals.append(dict(base, signal="refused", call=call, cost=cost, **used))
        elif isinstance(command, str) and (hit := self.engine.search(command)):
            name = self.entry.get(hit.group(1), "entry") if hit.group(1) else hit.group(2)
            self.signals.append(dict(base, signal="error", kinds=[name], call=call,
                                     cost=tokens(said) + tokens(command)))
        else:
            return
        state["done"].add(call)


@contextlib.contextmanager
def remembered_git():
    """Each different git question is asked once in this run: the hook asks the same ones for every call."""
    real, answers = subprocess.run, {}

    def run(args, *rest, **kwargs):
        if not isinstance(args, list) or args[:1] != ["git"]:
            return real(args, *rest, **kwargs)
        key = repr((args, rest, sorted(kwargs.items())))
        if key not in answers:
            answers[key] = real(args, *rest, **kwargs)
        return answers[key]

    subprocess.run = run
    try:
        yield
    finally:
        subprocess.run = real


def ask(signals, base):
    """Puts `answer`, `kinds` and `state` on every refused signal by asking the present hook_read.py."""
    hook = load(SCRIPTS / "hook_read.py")
    # Each load compiles the file again (no bytecode). Ceiling: a sibling keeps its module state between calls; drop
    # this when one holds state that a judgement changes.
    hook.load_sibling = functools.lru_cache(None)(hook.load_sibling)
    with remembered_git():
        for signal in signals:
            if signal["signal"] != "refused" or signal["tool"] not in ASKED:
                continue
            ask_one(hook, signal, base)


def ask_one(hook, signal, base):
    cwd = signal["cwd"]
    gone = not (isinstance(cwd, str) and os.path.isdir(cwd))
    data = {"tool_name": signal["tool"], "tool_input": signal["input"], "cwd": os.getcwd() if gone else cwd,
            "session_id": signal["session"], "permission_mode": "default",
            "transcript_path": str(base / signal["project"] / (signal["session"] + ".jsonl"))}
    if signal["side"][1] == "sub":
        path = Path(signal["file"])
        meta = {}
        with contextlib.suppress(OSError, ValueError):
            meta = json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8"))
        meta = meta if isinstance(meta, dict) else {}
        data.update(agent_id=path.stem[len("agent-"):],
                    agent_type=meta.get("customAgentType") or meta.get("agentType") or "")
    # what the hook prints while judging can hold a path or a piece of a command
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            out, counters, _ = hook.judged(data, None)
            denied = ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"
        except Exception:
            signal.update(answer="could not ask", kinds=["could not ask"])
            return
    guard = (counters or {}).get("guard") if denied else None
    signal.update(answer="still" if denied else "passes", kinds=[f"guard {guard}" if denied else "passes now"],
                  state=gone or signal["tool"] == "Read" or guard in STATE_GUARDS)


def rate(count, of, per, digits):
    return f"{per * count / of:.{digits}f}" if of else "-"


def report(records, args, read_seconds, ask_seconds):
    signals = records.signals
    refused = [s for s in signals if s["signal"] == "refused"]
    answers = collections.Counter(s["answer"] for s in refused)
    asked = "-" if args.no_ask else None
    seen = records.seen or ["-", "-"]
    of = {name: sum(s["signal"] == name for s in signals) for name in ("blocked", "sent back", "error")}
    out = [f"improve_find: asked {args.since} .. {args.until} UTC, records from {seen[0]} to {seen[1]}, files read "
           f"{records.files}, unreadable files {records.bad_files}, unreadable lines {records.bad_lines}, took "
           f"{read_seconds:.0f} s to read and {ask_seconds:.0f} s to ask",
           f"refused {len(refused)}: refused again if asked now {asked or answers['still']}, passes now "
           f"{asked or answers['passes']}, not asked {answers['not asked']}, could not ask "
           f"{asked or answers['could not ask']}; answers that hang on the present state "
           f"{asked or sum(bool(s.get('state')) for s in refused)}",
           f"stops {sum(records.stops.values())}, blocked {of['blocked']}; subagents {sum(records.subs.values())}, "
           f"sent back {of['sent back']}; engine commands ended in error {of['error']}"]

    def line(label, cells):
        out.append(f"{label:<30}" + "".join(f"{cell:>12}" for cell in cells))

    def per_side(name, keep=lambda s: True):
        return [sum(s["signal"] == name and s["side"] == side and keep(s) for s in signals) for side in SIDES]

    line("rate", [" ".join(side) for side in SIDES])
    line("refused per 1000 Bash calls", [rate(n, records.bash[side], 1000, 1)
                                         for n, side in zip(per_side("refused"), SIDES)])
    line("refused again if asked now", ["-" if args.no_ask else rate(n, records.bash[side], 1000, 1)
                                        for n, side in zip(per_side("refused", lambda s: s["answer"] == "still"), SIDES)])
    line("blocked per stop", [rate(n, records.stops[side], 1, 2) for n, side in zip(per_side("blocked"), SIDES)])
    line("sent back per subagent", [rate(n, records.subs[side], 1, 2) for n, side in zip(per_side("sent back"), SIDES)])

    table = collections.defaultdict(lambda: [collections.Counter(), 0])
    for signal in signals:
        for kind in signal["kinds"]:
            row = table[(signal["signal"], kind)]
            row[0][signal["side"]] += 1
            row[1] += signal["cost"] if signal["side"][1] == "main" else 0
    ordered = sorted(table.items(), key=lambda item: (item[0] in BY_DESIGN, -item[1][1], -sum(item[1][0].values()),
                                                      item[0]))
    out.append(f"{'signal':<10}{'kind':<28}{'here m':>7}{'sub':>5}{'oth m':>7}{'sub':>5}{'m-tokens':>9}")
    for key, (counts, cost) in ordered[:args.top]:
        kind = key[1] + (" by design" if key in BY_DESIGN else "")
        cells = "".join(f"{counts[side]:>{width}}" for side, width in zip(SIDES, (7, 5, 7, 5)))
        out.append(f"{key[0]:<10}{kind:<28}{cells}{cost:>9}")
    if len(ordered) > args.top:
        out.append(f"rows not shown: {len(ordered) - args.top} (--top)")
    out.append("here = this repository; -m main, -s subagent; m-tokens: estimate of what reached main sessions.")
    out.append("error = an engine command that ended with an error code, which can be a normal answer.")
    out.append("A call that passes now is the present state's answer, not proof that anything got better.")
    return "\n".join(out)


def pointers(signals):
    return [{"signal": s["signal"], "kinds": s["kinds"], "answer": s.get("answer"), "side": "/".join(s["side"]),
             "ts": s["ts"], "session": s["session"], "call": s["call"], "file": s["file"], "line": s["line"]}
            for s in signals]


def run(argv):
    args = arguments(argv)
    target = None if args.pointers is None else pointer_place(args.pointers)
    base = Path.home() / ".claude" / "projects"
    try:
        os.listdir(base)
    except FileNotFoundError:
        pass  # no records yet: nothing to count
    except OSError:
        raise Wrong("the record folder ~/.claude/projects cannot be read")
    started = time.monotonic()
    records = Records(args.since, args.until)
    records.read(base, args.skip, here_key())
    read = time.monotonic()
    for signal in records.signals:
        if signal["signal"] == "refused":
            signal.update(answer="not asked", kinds=["not asked"])
    if not args.no_ask:
        ask(records.signals, base)
    text = report(records, args, read - started, time.monotonic() - read)
    if target is not None:
        try:
            with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as fh:
                json.dump(pointers(records.signals), fh, indent=0)
        except OSError:
            raise Wrong("--pointers: the file cannot be written")
    print(text)


def main(argv=None):
    try:
        run(argv)
    except Wrong as exc:
        print(f"improve_find: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
