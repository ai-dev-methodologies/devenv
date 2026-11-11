#!/usr/bin/env python3
"""Review round ledger: one row per review verdict, so a gate can count the rounds of each review target.

  review_rounds.py record <dir> <verdict file> [--key K] [--home DIR]
  review_rounds.py status <dir> [--key K] [--home DIR]

The ledger is `<improve_root>/state/review-rounds.tsv`, with improve_root from `rules_layer.py paths` in strict mode
and from the main worktree (as review_exempt.py finds its file), so a linked worktree reads and writes the same file.
One row per recorded verdict, tab-separated, after a `#` header line:

  <key> TAB <round> TAB <H> TAB <M> TAB <L> TAB <sha256 of the verdict> TAB <UTC time YYYY-MM-DDTHH:MM:SSZ> TAB <copy>

`record` reads the counts from the verdict's second line, `H <n> · M <n> · L <n>` (the line every review role
returns), and refuses a verdict without it. The key is the verdict file's name without `.md` and without a
`-verdict` ending (`plan-review-verdict.md` is `plan-review`), or `--key`; it uses the exemption keys' characters
(letters, digits and `._:/@+-`, at most 200). The round is the number of rows with that key plus one. A verdict whose
bytes already have a row (any key) writes nothing: the same file recorded twice is one round. Each new row keeps a
copy of the verdict bytes at `<improve_root>/state/review-archive/<key>-r<round>.md` (the key percent-encoded; the
row's last cell is that path under the state folder), so the next round overwriting the verdict file loses nothing;
a copy that is already there with other bytes is never overwritten (exit 5, no row).

After recording it prints the next step: `next: proceed` (H 0), `next: fix pass, then review round <r+1> of <cap>`
(H above 0, rounds left), or the cap line (H above 0, the cap reached): another round needs the user's yes, kept with
review_exempt.py for round <r+1>. The cap is `rounds: <n>` in `## review-rounds` (ROUNDS_RANGE, engine default
ROUNDS_DEFAULT): the user layer sets it, the project layer may only lower it (a project file is in the repository the
model edits), and a bad value keeps the layer below with a warning on stderr. The Agent gate (hook_agent.py) reads
the same ledger and cap.

`status` prints `<key> TAB <rounds> TAB r1 H h · M m · L l, ...` per key, then `cap: <n>`.

Exit codes (one `review_rounds: <reason>` line on stderr for every code but 0):
  0  record: written, or already recorded · status: printed
  2  usage: a missing or unknown argument, a folder that does not exist, a verdict that cannot be read as UTF-8 or
     has no `H <n> · M <n> · L <n>` second line, or a key that is not a key
  3  configuration: the paths do not resolve (rules_layer.py paths --strict --main-worktree), or not in git
  5  ledger: unreadable, a line that does not parse, or a kept copy with other bytes
Exit 4 is left out: the fixed entry script ~/.claude/scripts/devenv_engine.py uses it for "engine not found".
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

SCRIPTS = Path(__file__).resolve().parent
STATE_PART = "state"
LEDGER_NAME = "review-rounds.tsv"
ARCHIVE_NAME = "review-archive"
HEADER = "# devenv review rounds: key, round, H, M, L, sha256 of the verdict, UTC time, kept copy; one row per verdict\n"
KEY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}")  # the exemption keys (review_exempt.KEY_RE)
COUNT_RE = re.compile(r"H (\d+) · M (\d+) · L (\d+)")
ROUND_RE = re.compile(r"[1-9][0-9]{0,5}")
NUMBER_RE = re.compile(r"0|[1-9][0-9]{0,5}")
SHA_RE = re.compile(r"[0-9a-f]{64}")
UTC_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
VERDICT_SUFFIX = "-verdict"
SECTION = "review-rounds"
ROUNDS_DEFAULT = 1  # the engine default of `## review-rounds` (skills/cycle/SKILL.md)
ROUNDS_RANGE = (1, 10)
OK, USAGE, CONFIG, FILE_ERROR = 0, 2, 3, 5


class Stop(Exception):
    def __init__(self, code: int, reason: str):
        super().__init__(reason)
        self.code, self.reason = code, reason


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_rounds_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def key_of(verdict: Path) -> str:
    stem = Path(verdict).name
    stem = stem[:-3] if stem.endswith(".md") else stem
    return stem[:-len(VERDICT_SUFFIX)] if stem.endswith(VERDICT_SUFFIX) and len(stem) > len(VERDICT_SUFFIX) else stem


def state_folder(folder: Path, home: Path | None = None) -> Path:
    """`<improve_root>/state` of the repository holding `folder`, from its main worktree. Raises Stop(CONFIG)."""
    rl = load_sibling("rules_layer")
    found = rl.describe_paths(folder, home, main_worktree=True)
    problem = rl.strict_problem(found, folder, "improve_root", main_worktree=True)
    if problem:
        raise Stop(CONFIG, f"paths: {problem}")
    return Path(found["toplevel"]) / found["values"]["improve_root"][0] / STATE_PART


def read_rows(path: Path) -> list:
    """[(key, round, h, m, l, sha256, utc, copy)] with the numbers as int; [] when the file is missing.
    Raises Stop(FILE_ERROR)."""
    try:
        with open(path, "r", encoding="utf-8", newline="") as fh:
            text = fh.read()
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as exc:
        raise Stop(FILE_ERROR, f"ledger unreadable: {path} ({type(exc).__name__})")
    rows = []
    for n, line in enumerate(text.split("\n"), 1):
        line = line[:-1] if line.endswith("\r") else line
        if not line or line.startswith("#"):
            continue
        c = line.split("\t")
        if (len(c) != 8 or not KEY_RE.fullmatch(c[0]) or not ROUND_RE.fullmatch(c[1])
                or not all(NUMBER_RE.fullmatch(x) for x in c[2:5]) or not SHA_RE.fullmatch(c[5])
                or not UTC_RE.fullmatch(c[6]) or not c[7].startswith(ARCHIVE_NAME + "/")):
            raise Stop(FILE_ERROR, f"ledger line {n} does not parse: {path} (expected key, round, H, M, L, sha256, "
                                   f"UTC time and kept copy, tab-separated)")
        rows.append((c[0], int(c[1]), int(c[2]), int(c[3]), int(c[4]), c[5], c[6], c[7]))
    return rows


def rounds_cap(user, project) -> tuple:
    """(cap, warnings) from `rounds:` in `## review-rounds` of the user layer file, then the project layer file
    (None, a missing file or the older file name: skipped). The project layer may only lower the cap."""
    rl = load_sibling("rules_layer")
    cap, warns = ROUNDS_DEFAULT, []
    low, high = ROUNDS_RANGE
    for path, layer in ((user, "user"), (project, "project")):
        if path is None or not Path(path).is_file() or Path(path).name != rl.NEW_NAME:
            continue
        try:
            found = rl.section_lines(path, SECTION)
        except (OSError, UnicodeDecodeError):
            warns.append(f"WARNING: rules file unreadable: {path}")
            continue
        for key, raw, _ in found:
            if key != "rounds":
                continue
            head = f"WARNING: review-rounds rounds in {path}:"
            if not re.fullmatch(r"[0-9]+", raw) or not low <= int(raw) <= high:
                warns.append(f"{head} not an integer from {low} to {high} ({raw!r}); keeping {cap}")
            elif layer == "project" and int(raw) > cap:
                warns.append(f"{head} the project layer can only lower it ({raw} > {cap}); keeping {cap}")
            else:
                cap = int(raw)
    return cap, warns


def layer_files(folder: Path, home: Path | None) -> tuple:
    """(user layer file, project layer file) for the repository holding `folder`."""
    rl = load_sibling("rules_layer")
    user, _ = rl.user_file(home)
    top, main = rl.git_layers(Path(folder).resolve())
    project, _ = rl.project_file(top, main) if top is not None else (None, [])
    return user, project


def next_step(h: int, rnd: int, cap: int) -> str:
    if h == 0:
        return "next: proceed"
    if rnd < cap:
        return f"next: fix pass, then review round {rnd + 1} of {cap}"
    return (f"next: the cap of {cap} round{'s' if cap != 1 else ''} is reached with H {h}; another round needs the "
            f"user's yes, recorded for round {rnd + 1} (exempt-record), else carry the open findings to the user")


def read_verdict(path: Path) -> tuple:
    """(bytes, h, m, l). Raises Stop(USAGE)."""
    try:
        data = Path(path).read_bytes()
        lines = data.decode("utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise Stop(USAGE, f"verdict unreadable: {path} ({type(exc).__name__})")
    m = COUNT_RE.fullmatch(lines[1].strip()) if len(lines) >= 2 else None
    if m is None:
        raise Stop(USAGE, f"the verdict's second line is not `H <n> · M <n> · L <n>`: {path}")
    return data, int(m.group(1)), int(m.group(2)), int(m.group(3))


def keep_copy(target: Path, data: bytes) -> None:
    """Writes the round's copy once; an existing copy with the same bytes stays, other bytes are an error."""
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(target, "xb") as fh:
            fh.write(data)
    except FileExistsError:
        if target.read_bytes() != data:
            raise Stop(FILE_ERROR, f"a kept copy with other bytes is already there: {target}; it is never "
                                   f"overwritten")


def record(args, state: Path) -> str:
    data, h, m, l = read_verdict(Path(args.verdict))
    key = args.key if args.key is not None else key_of(Path(args.verdict))
    if not KEY_RE.fullmatch(key):
        raise Stop(USAGE, f"not a key {key!r} (letters, digits and ._:/@+-, at most 200 characters); give one with "
                          f"--key")
    digest = hashlib.sha256(data).hexdigest()
    ledger = state / LEDGER_NAME
    user, project = layer_files(Path(args.dir), args.home)
    cap, warns = rounds_cap(user, project)
    for w in warns:
        print(w, file=sys.stderr)
    state.mkdir(parents=True, exist_ok=True)
    with open(ledger, "a+", encoding="utf-8", newline="\n") as fh:
        try:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX)  # two records at once: the second counts the first row
        except ImportError:  # no lock on Windows (not supported by devenv)
            pass
        rows = read_rows(ledger)
        same = next((r for r in rows if r[5] == digest), None)
        if same is not None:
            return (f"already recorded: {same[0]} round {same[1]}: H {same[2]} · M {same[3]} · L {same[4]}\n"
                    + next_step(same[2], same[1], cap))
        rnd = sum(1 for r in rows if r[0] == key) + 1
        copy = f"{ARCHIVE_NAME}/{quote(key, safe='')}-r{rnd}.md"
        keep_copy(state / copy, data)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        fh.seek(0, 2)
        size = fh.tell()
        lead = HEADER if not size else ""
        if size:
            fh.seek(size - 1)
            lead = "" if fh.read(1) == "\n" else "\n"  # a file that lost its final line break keeps its last row
            fh.seek(0, 2)
        fh.write(lead + "\t".join((key, str(rnd), str(h), str(m), str(l), digest, stamp, copy)) + "\n")
    return f"recorded: {key} round {rnd}: H {h} · M {m} · L {l} in {ledger}\n" + next_step(h, rnd, cap)


def status(args, state: Path) -> str:
    rows = [r for r in read_rows(state / LEDGER_NAME) if args.key is None or r[0] == args.key]
    user, project = layer_files(Path(args.dir), args.home)
    cap, warns = rounds_cap(user, project)
    for w in warns:
        print(w, file=sys.stderr)
    out = []
    for key in dict.fromkeys(r[0] for r in rows):
        own = [r for r in rows if r[0] == key]
        out.append(f"{key}\t{len(own)}\t" + ", ".join(f"r{r[1]} H {r[2]} · M {r[3]} · L {r[4]}" for r in own))
    return "\n".join(out + [f"cap: {cap}"])


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Stop(USAGE, message)


def parse(argv: list) -> argparse.Namespace:
    parser = Parser(prog="review_rounds.py")
    sub = parser.add_subparsers(dest="command")
    for name in ("record", "status"):
        p = sub.add_parser(name)
        p.error = parser.error
        p.add_argument("dir")
        if name == "record":
            p.add_argument("verdict")
        p.add_argument("--key", default=None)
        p.add_argument("--home", default=None)
    args = parser.parse_args(argv)
    if args.command is None:
        raise Stop(USAGE, "usage: review_rounds.py <record|status> <dir> ...")
    if not Path(args.dir).expanduser().is_dir():
        raise Stop(USAGE, f"not a folder: {args.dir}")
    args.home = Path(args.home).expanduser() if args.home else None
    return args


def main(argv: list | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        args = parse(list(sys.argv[1:] if argv is None else argv))
        state = state_folder(Path(args.dir).expanduser(), args.home)
        print((record if args.command == "record" else status)(args, state))
        return OK
    except Stop as exc:
        print(f"review_rounds: {exc.reason}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
