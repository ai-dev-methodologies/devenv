#!/usr/bin/env python3
"""Review round exemptions: the user's approval of one review round past `review-rounds`, as a row a gate can check.

  review_exempt.py record <dir> --key K --round N --quote "<the user's answer>" --session <id>
                          [--verify-transcript] [--require-key-in-question] [--home DIR]
  review_exempt.py check  <dir> --key K --round N [--verify-transcript] [--require-key-in-question] [--home DIR]

The ledger is `<improve_root>/state/review-exemptions.tsv`, with improve_root from `rules_layer.py paths` in
strict mode and from the main worktree, so a linked worktree reads and writes the same file. One row per
exemption, tab-separated, after a `#` header line:

  <key> TAB <round> TAB <quote as a JSON string> TAB <session id> TAB <UTC time YYYY-MM-DDTHH:MM:SSZ> TAB <evidence>

The key names the review target (letters, digits and `._:/@+-`, at most 200 characters), the round is the round
number the row exempts (1 or more, no leading zero), and the quote is the user's answer: JSON keeps tabs and line
breaks inside the one row. The evidence is the `uuid` of the transcript record the transcript check matched
(`line<N>` when the record has none), or `-` when the row was written without a transcript check. `record` refuses a second row for the same key and round, an empty quote and a quote
over 1000 characters. `check` exempts the round only when exactly one row has that key and that round: one row
exempts one round. Any line that does not parse makes the whole file an error (fail-closed), and so do two or
more rows for the asked key and round.

`--verify-transcript` looks for the engine's accept label `Run round <N> once` (ACCEPT_LABEL, N the round of the
row) among the user's own messages in the session transcript (the one ~/.claude/projects/<folder>/<session>.jsonl;
two or more copies close the check with exit 7): a typed message, a queued message, or an answer to a question dialog, chosen or typed
(a typed answer that is exactly the label is the user's own words too). It must equal the whole message or the
whole answer (runs of whitespace count as one space). With a transcript check `--quote` must be that label
exactly (else exit 2), so a decline can never back a row and the engine never reads the meaning of an answer;
without one, `--quote` holds any answer, for rows moved from older records. The model's own text and meta records do not count. One record backs
one row: a record that is already another row's evidence is not used again. A record is the pair of its session
and its evidence (`line3` of one session is not `line3` of another), and `record` picks it again under the file
lock, so two records at once take two answers when there are two. With `record`, nothing is written
unless the quote is found; with `check`, the row's session is read and the match must be the row's evidence.
`--require-key-in-question` (it reads the transcript by itself) narrows that to an answer in a question dialog
whose question text holds the key as a whole word (`t-1` is not found in `t-12`, `pre.t-1` or `t-1.2`: a key
character next to it makes another key) and `round <N>`: in the transcript the answer record carries
toolUseResult.answers as {question text: answer}. A row written without a transcript check is never backed by a
check with one. One record backs one row within one exemption file only (each repository has its own file).
The file is opened below the repository's toplevel one folder at a time without following a link
(review_rounds.open_nofollow): a link anywhere in `<improve_root>/state/review-exemptions.tsv` is a ledger error
(exit 5), and nothing is read or written through it.
`--home` replaces the home folder for the user rules layer only; it is refused together with a transcript check,
and a transcript check refuses to run (exit 7) when HOME is not the account's own home (the account database),
so a transcript is only ever read from the account's home.

Exit codes (one `review_exempt: <reason>` line on stderr for every code but 0):
  0  record: written · check: exactly one row exempts this round (and its quote was found when asked)
  1  record: a row for this key and round already exists · check: no row for this key and round
  2  usage: a missing or unknown argument, a bad key, round, quote or session id, a folder that does not exist,
     --home together with a transcript check
  3  configuration: the paths do not resolve (rules_layer.py paths --strict --main-worktree), or not in git
  5  ledger file: unreadable, a line that does not parse, or (check) two or more rows for this key and round
  6  --verify-transcript: no whole user message or answer of that session equals the quote (with
     --require-key-in-question: no whole answer to a question naming the key and the round), every match already
     backs another row, or (check) the match is not the row's evidence
  7  --verify-transcript: could not check: no transcript, two or more copies of it, unreadable, too large, or no
     user record in it
Exit 4 is left out: the fixed entry script ~/.claude/scripts/devenv_engine.py uses it for "engine not found".
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
LEDGER_PARTS = ("state", "review-exemptions.tsv")
HEADER = "# devenv review exemptions: key, round, quote (JSON string), session id, UTC time, evidence; one round per row\n"
KEY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}")
ROUND_RE = re.compile(r"[1-9][0-9]{0,5}")
UTC_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
ACCEPT_LABEL = "Run round {round} once"
EVIDENCE_RE = re.compile(r"-|[A-Za-z0-9][A-Za-z0-9._:-]{0,99}")
KEY_EDGE = r"A-Za-z0-9_\-"  # characters that continue a key
KEY_PUNCT = r"._:/@+"  # key characters that also end a sentence: after the key only when no key character follows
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
    if args.command and args.home and (args.verify_transcript or args.require_key_in_question):
        raise Stop(USAGE, "--home cannot go with a transcript check: a transcript is read from the real home only")
    if args.command == "record" and (args.verify_transcript or args.require_key_in_question) \
            and args.quote != accept_label(args.round):
        raise Stop(USAGE, f"with a transcript check the quote is the accept label {accept_label(args.round)!r} "
                          f"exactly, the option the question offered")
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
    path = Path(found["toplevel"]) / found["values"]["improve_root"][0] / Path(*LEDGER_PARTS)
    TOPS[path] = Path(found["toplevel"])
    return path


TOPS = {}  # ledger path -> its repository toplevel, the folder no link below which is followed (review_rounds)


def nofollow(path: Path, flags: int, make_dirs: bool = False) -> int:
    """review_rounds.open_nofollow from the ledger's toplevel: no link below the toplevel is followed. Raises
    Stop(FILE_ERROR) for a link on the way, FileNotFoundError for a missing part."""
    rr = load_sibling("review_rounds")
    try:
        return rr.open_nofollow(path, flags, TOPS[path], make_dirs=make_dirs)
    except rr.Stop as exc:
        raise Stop(FILE_ERROR, exc.reason)


def read_rows(path: Path) -> list[tuple]:
    """[(key, round, quote, session, utc, evidence)]; [] when the file is missing. Raises Stop(FILE_ERROR)."""
    try:
        with os.fdopen(nofollow(path, os.O_RDONLY), "r", encoding="utf-8", newline="") as fh:
            text = fh.read()
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as exc:
        raise Stop(FILE_ERROR, f"ledger unreadable: {path} ({type(exc).__name__})")
    return parse_rows(text, path)


def parse_rows(text: str, path: Path) -> list[tuple]:
    session_re = load_sibling("check_handoff").SESSION_ID
    rows = []
    for n, line in enumerate(text.split("\n"), 1):
        line = line[:-1] if line.endswith("\r") else line
        if not line or line.startswith("#"):
            continue
        cells = line.split("\t")
        try:
            quote = json.loads(cells[2]) if len(cells) == 6 else None
        except ValueError:
            quote = None
        if (len(cells) != 6 or not KEY_RE.fullmatch(cells[0]) or not ROUND_RE.fullmatch(cells[1])
                or not isinstance(quote, str) or not quote.strip() or not session_re.fullmatch(cells[3])
                or not UTC_RE.fullmatch(cells[4]) or not EVIDENCE_RE.fullmatch(cells[5])):
            raise Stop(FILE_ERROR, f"ledger line {n} does not parse: {path} (expected key, round, JSON quote, "
                                   f"session id, UTC time and evidence, tab-separated)")
        rows.append((cells[0], cells[1], quote, cells[3], cells[4], cells[5]))
    return rows


def accept_label(rnd: str) -> str:
    """The accept option every round exemption question offers; its text, round number included, is the evidence."""
    return ACCEPT_LABEL.format(round=rnd)


def names_key(question: str, key: str) -> bool:
    """True when the key stands in the question as a whole word: no key character right before or after it."""
    after = rf"(?![{KEY_EDGE}]|[{KEY_PUNCT}]+[{KEY_EDGE}])"
    return re.search(rf"(?<![{KEY_EDGE}{KEY_PUNCT}]){re.escape(key)}{after}", question) is not None


def names_round(question: str, rnd: str) -> bool:
    return re.search(rf"(?i)\bround\s+{rnd}(?!\d)", question) is not None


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


def session_transcript(session: str) -> Path:
    """The one ~/.claude/projects/<folder>/<session>.jsonl. Unlike check_handoff.find_transcript (the newest of
    several), two or more copies close the check: a copy placed in another folder must not become the evidence.
    Raises Stop(UNREADABLE)."""
    found = load_sibling("check_handoff").transcript_copies(session)
    if not found:
        raise Stop(UNREADABLE, f"could not check the transcript: none found for session {session}")
    if len(found) > 1:
        raise Stop(UNREADABLE, f"could not check the transcript: {len(found)} transcripts for session {session} "
                               f"({', '.join(p.parent.name for p in found)}); one session has one")
    return found[0]


def transcript_matches(quote: str, session: str, key: str | None = None, rnd: str | None = None) -> list:
    """The evidence ids of the user's records in the session's transcript whose whole text (or whole dialog answer)
    equals the quote; with `key`, only whole answers to a question naming the key and `round <rnd>`. Raises
    Stop(UNREADABLE) when the transcript cannot be judged."""
    ch = load_sibling("check_handoff")
    path = session_transcript(session)
    wanted = ch.normalize(quote)
    user_records, found = False, []
    try:
        if path.stat().st_size > ch.TRANSCRIPT_MAX_BYTES:
            raise Stop(UNREADABLE, f"could not check the transcript: too large: {path}")
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for n, line in enumerate(fh, 1):
                if not any(k in line for k in ch.TRANSCRIPT_KEYS):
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
                if key is None:
                    texts = [ch.record_text(rec)] + [a for _, a in pairs]
                    hit = any(ch.normalize(t) == wanted for t in texts)
                else:
                    hit = any(names_key(q, key) and names_round(q, rnd) and ch.normalize(a) == wanted
                              for q, a in pairs)
                if hit:
                    uuid = rec.get("uuid")
                    found.append(uuid if isinstance(uuid, str) and EVIDENCE_RE.fullmatch(uuid) and uuid != "-"
                                 else f"line{n}")
    except OSError as exc:
        raise Stop(UNREADABLE, f"could not check the transcript: unreadable: {path} ({type(exc).__name__})")
    if not user_records:
        raise Stop(UNREADABLE, f"could not check the transcript: no user record in {path}")
    return found


def not_found(key, rnd, session, strict, used=False) -> Stop:
    if used:
        return Stop(NOT_FOUND, f"the matching answer already backs another row; one answer backs one row "
                               f"(session {session})")
    if strict:
        return Stop(NOT_FOUND, f"no whole answer to a question dialog that names {key} and round {rnd} equals the "
                               f"quote (session {session})")
    return Stop(NOT_FOUND, f"quote not found as a whole user message or answer of session {session}")


def record(args, path: Path, home: Path | None) -> str:
    def duplicate(rows):
        if any(r[0] == args.key and r[1] == args.round for r in rows):
            raise Stop(NO_ROW, f"a row for {args.key} round {args.round} already exists in {path}")

    def free(rows, matches):
        """The matches no row uses yet. An answer is the pair (session, evidence): a `line<N>` of one session is not
        the same answer as the `line<N>` of another."""
        used = {(r[3], r[5]) for r in rows if r[5] != "-"}
        return [m for m in matches if (args.session, m) not in used]

    rows = read_rows(path)
    duplicate(rows)
    evidence, strict, matches = "-", args.require_key_in_question, []
    checked = args.verify_transcript or strict
    if checked:  # judged before the file is touched: a refusal writes nothing
        matches = transcript_matches(args.quote, args.session, args.key if strict else None, args.round)
        if not free(rows, matches):
            raise not_found(args.key, args.round, args.session, strict, used=bool(matches))
    try:
        fd = nofollow(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, make_dirs=True)
    except OSError as exc:
        raise Stop(FILE_ERROR, f"ledger unreadable: {path} ({type(exc).__name__})")
    with os.fdopen(fd, "a+", encoding="utf-8", newline="\n") as fh:
        try:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX)  # two records at once: the second sees the first row
        except ImportError:  # no lock on Windows (not supported by devenv)
            pass
        fh.seek(0)
        try:
            rows = parse_rows(fh.read(), path)
        except UnicodeDecodeError as exc:
            raise Stop(FILE_ERROR, f"ledger unreadable: {path} ({type(exc).__name__})")
        duplicate(rows)
        if checked:  # picked again under the lock: another record may have taken the first match meanwhile
            left = free(rows, matches)
            if not left:
                raise not_found(args.key, args.round, args.session, strict, used=True)
            evidence = left[0]
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        quote = json.dumps(args.quote, ensure_ascii=False)
        fh.seek(0)
        current = fh.read()  # text, not a byte offset: a last line that ends in a wide character stays whole
        lead = HEADER if not current else ("" if current.endswith("\n") else "\n")
        fh.seek(0, 2)
        fh.write(lead + "\t".join((args.key, args.round, quote, args.session, stamp, evidence)) + "\n")
    return f"recorded: {args.key} round {args.round} in {path}"


def check(args, path: Path, home: Path | None) -> str:
    every = read_rows(path)
    rows = [r for r in every if r[0] == args.key and r[1] == args.round]
    if not rows:
        raise Stop(NO_ROW, f"no exemption: no row for {args.key} round {args.round} in {path}")
    if len(rows) > 1:
        raise Stop(FILE_ERROR, f"{len(rows)} rows for {args.key} round {args.round} in {path}; one row exempts "
                               f"one round, so none is used")
    row = rows[0]
    if args.verify_transcript or args.require_key_in_question:
        if row[2] != accept_label(args.round):
            raise Stop(NOT_FOUND, f"the row's quote is not the accept label {accept_label(args.round)!r}, so no "
                                  f"transcript answer can back it")
        strict = args.require_key_in_question
        matches = transcript_matches(row[2], row[3], args.key if strict else None, args.round)
        others = {(r[3], r[5]) for r in every if r is not row and r[5] != "-"}
        if row[5] == "-":
            raise Stop(NOT_FOUND, "the row was written without a transcript check, so no transcript answer backs it")
        if row[5] != "-":
            if (row[3], row[5]) in others:
                raise not_found(args.key, args.round, row[3], strict, used=True)
            if row[5] not in matches:
                raise Stop(NOT_FOUND, f"the answer this row names ({row[5]}) is not a matching answer in session "
                                      f"{row[3]}")
        elif not [m for m in matches if (row[3], m) not in others]:
            raise not_found(args.key, args.round, row[3], strict, used=bool(matches))
    return f"exempt: {args.key} round {args.round} (session {row[3]}, {row[4]})"


def account_home() -> Path | None:
    """The home folder of the account running this process, from the account database (not the HOME variable)."""
    try:
        import pwd
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError, OSError):
        return None


def main(argv: list[str] | None = None, account_home: Path | None = None) -> int:
    """`account_home` is for tests run in process; the command line has no way to set it."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        args = parse(list(sys.argv[1:] if argv is None else argv))
        if args.verify_transcript or args.require_key_in_question:
            real = account_home if account_home is not None else globals()["account_home"]()
            if real is None or Path.home().resolve() != Path(real).resolve():
                raise Stop(UNREADABLE, "could not check the transcript: HOME is not this account's home folder; a "
                                       "transcript is read from the account's own home only")
        home = Path(args.home).expanduser() if args.home else None
        path = ledger_path(Path(args.dir).expanduser(), home)
        print((record if args.command == "record" else check)(args, path, home))
        return OK
    except Stop as exc:
        print(f"review_exempt: {exc.reason}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("review_exempt.py", main) if usage_log else main())
