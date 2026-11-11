#!/usr/bin/env python3
"""Review round exemptions: the user's approval of one review round past `review-rounds`, as a row a gate can check.

  review_exempt.py record <dir> --key K --round N --quote "<the user's answer>" --session <id>
                          [--verify-transcript] [--require-key-in-question] [--home DIR]
  review_exempt.py check  <dir> --key K --round N [--verify-transcript] [--require-key-in-question] [--home DIR]

The ledger is `<improve_root>/state/review-exemptions.tsv`, with improve_root from `rules_layer.py paths` in
strict mode and from the main worktree, so a linked worktree reads and writes the same file. One row per
exemption, tab-separated, after a `#` header line:

  <key> TAB <round> TAB <quote as a JSON string> TAB <session id> TAB <UTC time YYYY-MM-DDTHH:MM:SSZ>

The key names the review target (letters, digits and `._:/@+-`, at most 200 characters), the round is the round
number the row exempts (1 or more, no leading zero), and the quote is the user's answer: JSON keeps tabs and line
breaks inside the one row. `record` refuses a second row for the same key and round, an empty quote and a quote
over 1000 characters. `check` exempts the round only when exactly one row has that key and that round: one row
exempts one round. Any line that does not parse makes the whole file an error (fail-closed), and so do two or
more rows for the asked key and round.

`--verify-transcript` looks for the quote among the user's own messages in the session transcript
(~/.claude/projects/*/<session>.jsonl, found as check_handoff.py finds it): a typed message, a queued message, or
an answer to a question dialog. Whitespace runs count as one space. The model's own text and meta records do not
count. With `record`, nothing is written unless the quote is found; with `check`, the row's session is read.
`--require-key-in-question` (it reads the transcript by itself) narrows that to an answer in a question dialog
whose question text holds the key: in the transcript the answer record carries toolUseResult.answers as
{question text: answer}.

Exit codes (one `review_exempt: <reason>` line on stderr for every code but 0):
  0  record: written · check: exactly one row exempts this round (and its quote was found when asked)
  1  record: a row for this key and round already exists · check: no row for this key and round
  2  usage: a missing or unknown argument, a bad key, round, quote or session id, a folder that does not exist
  3  configuration: the paths do not resolve (rules_layer.py paths --strict --main-worktree), or not in git
  5  ledger file: unreadable, a line that does not parse, or (check) two or more rows for this key and round
  6  --verify-transcript: the quote is not among the user's messages of that session (with
     --require-key-in-question: not in a dialog answer whose question names the key)
  7  --verify-transcript: could not check: no transcript, unreadable, too large, or no user record in it
Exit 4 is left out: the fixed entry script ~/.claude/scripts/devenv_engine.py uses it for "engine not found".
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
LEDGER_PARTS = ("state", "review-exemptions.tsv")
HEADER = "# devenv review exemptions: key, round, quote (JSON string), session id, UTC time; one round per row\n"
KEY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}")
ROUND_RE = re.compile(r"[1-9][0-9]{0,5}")
UTC_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
QUOTE_MAX = 1000
OK, NO_ROW, USAGE, CONFIG, FILE_ERROR, NOT_FOUND, UNREADABLE = 0, 1, 2, 3, 5, 6, 7


class Stop(Exception):
    def __init__(self, code: int, reason: str):
        super().__init__(reason)
        self.code, self.reason = code, reason


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_exempt_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Stop(USAGE, message)


def parse(argv: list[str]) -> argparse.Namespace:
    parser = Parser(prog="review_exempt.py")
    sub = parser.add_subparsers(dest="command")
    for name in ("record", "check"):
        p = sub.add_parser(name)
        p.error = parser.error
        p.add_argument("dir")
        p.add_argument("--key", required=True)
        p.add_argument("--round", required=True)
        if name == "record":
            p.add_argument("--quote", required=True)
            p.add_argument("--session", required=True)
        p.add_argument("--verify-transcript", action="store_true")
        p.add_argument("--require-key-in-question", action="store_true")
        p.add_argument("--home", default=None)
    args = parser.parse_args(argv)
    if args.command is None:
        raise Stop(USAGE, "usage: review_exempt.py <record|check> <dir> --key K --round N ...")
    if not KEY_RE.fullmatch(args.key):
        raise Stop(USAGE, f"not a key {args.key!r} (letters, digits and ._:/@+-, at most 200 characters)")
    if not ROUND_RE.fullmatch(args.round):
        raise Stop(USAGE, f"not a round number {args.round!r} (1 or more, no leading zero)")
    if args.command == "record":
        if not args.quote.strip():
            raise Stop(USAGE, "the quote is empty: record the user's answer as written")
        if len(args.quote) > QUOTE_MAX:
            raise Stop(USAGE, f"the quote is over {QUOTE_MAX} characters")
        if not load_sibling("check_handoff").SESSION_ID.fullmatch(args.session):
            raise Stop(USAGE, f"not a session id {args.session!r}")
    if not Path(args.dir).expanduser().is_dir():
        raise Stop(USAGE, f"not a folder: {args.dir}")
    return args


def ledger_path(folder: Path, home: Path | None) -> Path:
    rl = load_sibling("rules_layer")
    found = rl.describe_paths(folder, home, main_worktree=True)
    problem = rl.strict_problem(found, folder, "improve_root", main_worktree=True)
    if problem:
        raise Stop(CONFIG, f"paths: {problem}")
    return Path(found["toplevel"]) / found["values"]["improve_root"][0] / Path(*LEDGER_PARTS)


def read_rows(path: Path) -> list[tuple]:
    """[(key, round, quote, session, utc)]; [] when the file is missing. Raises Stop(FILE_ERROR)."""
    try:
        with open(path, "r", encoding="utf-8", newline="") as fh:
            text = fh.read()
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as exc:
        raise Stop(FILE_ERROR, f"ledger unreadable: {path} ({type(exc).__name__})")
    session_re = load_sibling("check_handoff").SESSION_ID
    rows = []
    for n, line in enumerate(text.split("\n"), 1):
        line = line[:-1] if line.endswith("\r") else line
        if not line or line.startswith("#"):
            continue
        cells = line.split("\t")
        try:
            quote = json.loads(cells[2]) if len(cells) == 5 else None
        except ValueError:
            quote = None
        if (len(cells) != 5 or not KEY_RE.fullmatch(cells[0]) or not ROUND_RE.fullmatch(cells[1])
                or not isinstance(quote, str) or not quote.strip() or not session_re.fullmatch(cells[3])
                or not UTC_RE.fullmatch(cells[4])):
            raise Stop(FILE_ERROR, f"ledger line {n} does not parse: {path} (expected key, round, JSON quote, "
                                   f"session id and UTC time, tab-separated)")
        rows.append((cells[0], cells[1], quote, cells[3], cells[4]))
    return rows


def find_transcript(ch, session: str, home: Path | None) -> Path | None:
    """check_handoff.find_transcript (the newest ~/.claude/projects/*/<id>.jsonl) under `home` when it is given."""
    if home is None:
        return ch.find_transcript(session)
    try:
        found = sorted((home / ".claude" / "projects").glob(f"*/{session}.jsonl"))
    except OSError:
        return None
    return max(found, key=lambda p: p.stat().st_mtime if p.exists() else 0.0, default=None)


def dialog_answers(rec: dict) -> list:
    """[(question text, answer text)] of a question dialog answer record."""
    result = rec.get("toolUseResult")
    answers = result.get("answers") if isinstance(result, dict) else None
    pairs = []
    for question, value in (answers.items() if isinstance(answers, dict) else ()):
        if isinstance(value, list):
            value = ", ".join(v for v in value if isinstance(v, str))
        if isinstance(question, str) and isinstance(value, str):
            pairs.append((question, value))
    return pairs


def quote_in_transcript(quote: str, session: str, home: Path | None, key: str | None = None) -> None:
    """Returns when the quote is among the user's messages of the session; with `key`, only an answer to a question
    dialog whose question text holds the key counts. Raises Stop(NOT_FOUND | UNREADABLE)."""
    ch = load_sibling("check_handoff")
    path = find_transcript(ch, session, home)
    if path is None:
        raise Stop(UNREADABLE, f"could not check the transcript: none found for session {session}")
    wanted = ch.normalize(quote)
    user_records = False
    try:
        if path.stat().st_size > ch.TRANSCRIPT_MAX_BYTES:
            raise Stop(UNREADABLE, f"could not check the transcript: too large: {path}")
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not any(key in line for key in ch.TRANSCRIPT_KEYS):
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                pairs = dialog_answers(rec)
                user_records = user_records or (rec.get("type") == "user" and (isinstance(rec.get("origin"), dict)
                                                                                  or bool(pairs)))
                if ch.classify_record(rec) != "message":
                    continue
                if key is None and wanted in ch.normalize(ch.record_text(rec)):
                    return
                if key is not None and any(key in q and wanted in ch.normalize(a) for q, a in pairs):
                    return
    except OSError as exc:
        raise Stop(UNREADABLE, f"could not check the transcript: unreadable: {path} ({type(exc).__name__})")
    if not user_records:
        raise Stop(UNREADABLE, f"could not check the transcript: no user record in {path}")
    if key is not None:
        raise Stop(NOT_FOUND, f"quote not found in a question dialog answer whose question names {key} "
                              f"(session {session})")
    raise Stop(NOT_FOUND, f"quote not found among the user's messages of session {session}")


def record(args, path: Path, home: Path | None) -> str:
    if args.verify_transcript or args.require_key_in_question:
        quote_in_transcript(args.quote, args.session, home, args.key if args.require_key_in_question else None)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        try:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX)  # two records at once: the second sees the first row
        except ImportError:  # no lock on Windows (not supported by devenv)
            pass
        rows = read_rows(path)
        if any(r[0] == args.key and r[1] == args.round for r in rows):
            raise Stop(NO_ROW, f"a row for {args.key} round {args.round} already exists in {path}")
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        quote = json.dumps(args.quote, ensure_ascii=False)
        fh.write(("" if fh.tell() else HEADER) + "\t".join((args.key, args.round, quote, args.session, stamp)) + "\n")
    return f"recorded: {args.key} round {args.round} in {path}"


def check(args, path: Path, home: Path | None) -> str:
    rows = [r for r in read_rows(path) if r[0] == args.key and r[1] == args.round]
    if not rows:
        raise Stop(NO_ROW, f"no exemption: no row for {args.key} round {args.round} in {path}")
    if len(rows) > 1:
        raise Stop(FILE_ERROR, f"{len(rows)} rows for {args.key} round {args.round} in {path}; one row exempts "
                               f"one round, so none is used")
    if args.verify_transcript or args.require_key_in_question:
        quote_in_transcript(rows[0][2], rows[0][3], home, args.key if args.require_key_in_question else None)
    return f"exempt: {args.key} round {args.round} (session {rows[0][3]}, {rows[0][4]})"


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        args = parse(list(sys.argv[1:] if argv is None else argv))
        home = Path(args.home).expanduser() if args.home else None
        path = ledger_path(Path(args.dir).expanduser(), home)
        print((record if args.command == "record" else check)(args, path, home))
        return OK
    except Stop as exc:
        print(f"review_exempt: {exc.reason}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
