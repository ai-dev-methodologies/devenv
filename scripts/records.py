#!/usr/bin/env python3
"""Records of one area: the report registry `_registry.md` and the tech debt file `_tech-debt.md`.

  records.py init <dir> <area> [--append-gitattributes]
  records.py add <dir> <area> <report> <status> <summary>
  records.py debt <dir> <area> <text> --impact <text> --source <text>
  records.py resolve <dir> <area> <TD-NNN> <note>
  records.py check <dir> <area> [--row <report>]
  records.py units <dir> <area> [--last <n>]

The area folder is `<records_root>/<area>/`, with records_root from `rules_layer.py paths` of the project holding <dir>
(`--strict` for records_root: a problem is exit 3). The base is the toplevel of <dir>: a linked worktree keeps its own
records. An area is [a-z][a-z0-9_-]{0,39}; an area folder that overlaps `<improve_root>/state` (the review ledger,
compared with casefold) is exit 2. Before anything is read or written, the real path (links followed) of the area
folder, or of its closest existing folder with the rest of the path, and of each file must be the toplevel or inside
it, not inside a `.git` folder, and, for the area folder and its files, allowed as a records_root value (exit 3): a
link cannot send a record outside the project, into git's own folder, a Claude Code folder or the state folder. A
toplevel that is a `.git` folder or inside one is exit 3 as well.

init     Makes the area folder and the empty pair (English headings); an existing file is never overwritten
         (`exists: <path> (not overwritten)`). Then the `.gitattributes` lines that merge the pair with `merge=union`
         (`<records_root>/*/_registry.md merge=union` and the same for `_tech-debt.md`) and a `git check-attr`
         command to confirm them. `--append-gitattributes` appends the missing lines (a second run adds nothing) and
         exits 1 when git still does not report `union`. Nothing is suggested when git ignores the records folder
         (`gitattributes: not applicable (ignored by git)`), and nothing is appended when records_root holds a
         character that changes a .gitattributes pattern (whitespace, # ! \\ * ? [): the lines are shown with the
         reason.
add      Appends `| <report> | <status> <YYYY-MM-DD HH:MM> | <summary> |` with the local time. <status> is Active,
         Completed or Superseded. Refused (exit 6) when a row of the same report has a time at or after now: a
         report's latest row is its state. Rows whose status cell is not `<status> <time>` are not compared. A cell
         that is empty or holds `|` or a line break is exit 2. A Completed row of an order the order check sealed
         for this area (`<improve_root>/state/dispatch-seal/<name>.json` of the main worktree; the report `<name>`,
         `<name>-order` or `<name>-order.md`, backticks dropped) is refused (exit 6) until `dispatch close` wrote its
         closed marker `<name>.closed` (a JSON object naming the order), and for good when that marker says the
         order was abandoned (`close --abandon`: its row is Superseded). It is also refused while the marker is
         `undone`: a later close of the order began and did not pass (dispatch_check.undo_close). A Completed row
         written before that stays as it is, and `dispatch audit` does not list it. Active and Superseded rows are
         taken without a marker. A row written into the registry file directly is not judged here (`dispatch audit`
         lists it). After a Completed or Superseded row of an order of this area (`<name>-order.md` in the area
         folder) one more line, `next: open debt: ...`, names the open debt numbers the order's text names and the
         open ones of impact high, eight of each at most, with the `resolve` command that closes one (number and
         note to fill in). No line when there is none. Open: a `- [ ]` line whose number has no `- [x]` line. When
         the debt file or the order cannot be read, the line says so and the exit stays 0: the row is written.
debt     Puts `- [ ] **TD-NNN**: <text> <em dash> Impact: <t> · Source: <t> · Created: <YYYY-MM-DD>` after the last
         line above `## Resolved`. NNN is one more than the highest TD-<number> in the file (three digits at least);
         a linked worktree writes TD-NEW instead, so two branches never take one number. No `## Resolved` heading
         is exit 5.
resolve  Puts `- [x] **TD-NNN**: <note> <em dash> Resolved: <YYYY-MM-DD HH:MM>` at the end of the Resolved section.
         Refused (exit 6) when the file has no open `- [ ] **TD-NNN**` line or the Resolved section already has one
         for it. TD-NEW is exit 2.
check    Exit 0 when the area folder and both files are there, 5 when not; with `--row`, 6 when no registry row has
         <report> as its first cell. Nothing is written; stdout stays empty.
units    One line per closed implementation order of the area, the last <n> (20) by the time of the first close:
         the grade of the sealed header, the grade of the files its merge records hold (`same`, `over`, `under`,
         `lowered` when the order has a lowered-grade line above its first `## `, `unknown` without a merge record or
         with a wrong `## grade-gates` line), the time from the first seal to the first close (waiting included),
         the H of each round of the goal, review and judge lanes, and the M and L left in the last review and judge
         round. Then one line per grade over all the units, and one with the count of what is not listed (abandoned,
         undone, not read). The seals, markers, merge records and round ledger are the main worktree's; a tree
         without the area folder is exit 5. Nothing is written.

Writing: every writer opens the file, takes an exclusive lock (fcntl.flock, as review_rounds.py does), and checks
that the locked file is still the one at the path (same device and inode, the path itself not followed); when
another writer replaced it, it opens and locks again. A record file that is a link is exit 5, and the real path is
checked once more before the write. Under the lock it reads the file, then `add` appends and `debt`/`resolve` write
the new text
to a temporary file in the same folder, fsync it and os.replace it over the file, so a crash leaves the old file
whole. After a write one line says `wrote: <path> (tracked | ignored | not in git)`: tracked means git does not
ignore it. The tool shows where a record went; it does not stop a write.

Lines are read by their `**TD-<number>**` and check box only, so either separator in an older line is read. The
time is this PC's local time; the command line has no time argument (tests pass a clock to main()).

Exit codes (one `records: <reason>` line on stderr for every code but 0 and 1):
  0  done   1  --append-gitattributes and git still does not report union   2  usage
  3  configuration: paths --strict for records_root, or a real path outside the toplevel or inside .git
  5  file: missing, unreadable, a link, or without its heading; an OS error while reading or writing
  6  refused: a time not later, no open TD line, a TD already resolved, no such row
Exit 4 is left out: the fixed entry script ~/.claude/scripts/devenv_engine.py uses it for "engine not found".
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import re
import shlex
import stat
import sys
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

SCRIPTS = Path(__file__).resolve().parent
REGISTRY, DEBT = "_registry.md", "_tech-debt.md"
SEAL_PARTS = ("state", "dispatch-seal")  # dispatch_check.SEAL_PARTS: under improve_root, the order seals and markers
STATE_PART = "state"
AREA_RE = re.compile(r"[a-z][a-z0-9_-]{0,39}")
STATUSES = ("Active", "Completed", "Superseded")
ROW_STATUS = re.compile(r"(?:Active|Completed|Superseded|Archived) (\d{4}-\d\d-\d\d \d\d:\d\d)")
TD_NUMBER = re.compile(r"\bTD-(\d+)\b")
TD_LINE = re.compile(r"\s*[-*]\s+\[([ xX])\]\s+\*\*TD-(\d+)\*\*")
TD_ARG = re.compile(r"TD-(\d+)")
RESOLVED = re.compile(r"##\s+Resolved\s*")
SECTION = re.compile(r"#{1,2}\s")
DASH = "\u2014"  # the separator of the older lines; README files may not hold the character itself
PATTERN_CHARS = "#!\\*?["  # with whitespace, these change what a .gitattributes pattern matches
REGISTRY_TEMPLATE = "# Report registry ({area})\n\n| Report | Status | Summary |\n|---|---|---|\n"
DEBT_TEMPLATE = "# Tech debt ({area})\n\n## Priority\n\n## Resolved\n"
HIGH = re.compile(rf"{DASH} Impact: *high(?![A-Za-z])", re.IGNORECASE)  # the impact as `debt` writes its field
ENTRY = "~/.claude/scripts/devenv_engine.py"  # unquoted in a printed command, so the shell reads the `~`
SHOWN = 8  # debt numbers named in one group of the line after a row
LAST = 20  # unit lines `units` shows without --last
LOCK_TRIES = 50  # a file replaced this many times while we wait for its lock is reported, not chased forever
OK, FAIL, USAGE, CONFIG, FILE_ERROR, REFUSED = 0, 1, 2, 3, 5, 6


class Stop(Exception):
    def __init__(self, code: int, reason: str):
        super().__init__(reason)
        self.code, self.reason = code, reason


class Place:
    """Where one area's records live: toplevel, records_root and the area folder relative to the toplevel."""

    def __init__(self, top: Path, records: str, area: str, git: bool, linked: bool, rule=None):
        self.top, self.records, self.area, self.git, self.linked = top, records, area, git, linked
        self.rel = f"{records}/{area}"
        self.folder = top / records / area
        self.rule = rule  # relative real path -> why records may not be there, or None

    def file(self, name: str) -> Path:
        return self.folder / name

    def show(self, path: Path) -> str:
        return path.relative_to(self.top).as_posix()


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_records_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def locate(folder: Path, area: str, rl) -> Place:
    """The area's Place for the project holding `folder`. Raises Stop(USAGE) for a bad area or one that overlaps
    `<improve_root>/state`, Stop(CONFIG) for a records_root problem."""
    if not AREA_RE.fullmatch(area):
        raise Stop(USAGE, f"not an area name {area!r} ([a-z][a-z0-9_-], at most 40 characters)")
    found = rl.describe_paths(folder)
    problem = rl.strict_problem(found, folder, "records_root")
    if problem:
        raise Stop(CONFIG, f"paths: {problem}")
    values = found["values"]
    records, improve = values["records_root"][0], values["improve_root"][0]
    artifacts = values["artifacts_root"][0]
    place = Place(Path(found["toplevel"]), records, area, found["git"], found["linked_worktree"],
                  rule=lambda rel: rl.records_root_problem(rel, improve, artifacts))
    state = f"{improve}/{STATE_PART}"
    if rl.roots_overlap(place.rel.casefold(), state.casefold()):
        raise Stop(USAGE, f"the area folder {place.rel} overlaps {state}, which holds the review ledger")
    return place


def inside(top: Path, path: Path, rule=None) -> None:
    """Raises Stop(CONFIG) unless the real path of `path` (of its closest existing folder, with the rest of the path,
    when it is missing) is the toplevel or inside it, the toplevel and the path are not inside a `.git` folder
    (compared with casefold), and `rule`, when given, has no problem with the path relative to the toplevel."""
    try:
        probe = path
        while not probe.is_symlink() and not probe.exists() and probe != probe.parent:
            probe = probe.parent
        real, real_top = probe.resolve() / path.relative_to(probe), top.resolve()
    except (OSError, RuntimeError) as exc:
        raise Stop(CONFIG, f"cannot check the real path of {path} ({type(exc).__name__})")
    if any(p.casefold() == ".git" for p in real_top.parts):
        raise Stop(CONFIG, f"the toplevel {real_top} is inside a .git folder")
    try:
        parts = real.relative_to(real_top).parts
    except ValueError:
        raise Stop(CONFIG, f"{path} leads to {real}, outside the toplevel {real_top}; records are never written "
                           f"through a link out of the project")
    if any(p.casefold() == ".git" for p in parts):
        raise Stop(CONFIG, f"{path} leads to {real}, inside a .git folder")
    problem = rule("/".join(parts)) if rule and parts else None
    if problem:
        raise Stop(CONFIG, f"{path} leads to {real}: {problem}")


def git_state(place: Place, path: Path, rl) -> str:
    if not place.git:
        return "not in git"
    code, _ = rl.git(place.top, "check-ignore", "-q", "--", place.show(path))
    return {0: "ignored", 1: "tracked"}.get(code, "not in git")


def cell(name: str, value: str, pipe: bool) -> str:
    """`value` unchanged, or Stop(USAGE) when it is blank or holds a line break (or `|` when `pipe`)."""
    if not value.strip():
        raise Stop(USAGE, f"{name} is empty")
    if value.splitlines() != [value] or "\0" in value:
        raise Stop(USAGE, f"{name} holds a line break")
    if pipe and "|" in value:
        raise Stop(USAGE, f"{name} holds `|`, which would split the table cell")
    return value


def read_handle(fh, path: Path) -> str:
    fh.seek(0)
    try:
        return fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise Stop(FILE_ERROR, f"unreadable: {path} ({type(exc).__name__})")


def lock(fh) -> None:
    try:
        import fcntl
    except ImportError:  # no lock on Windows (not supported by devenv)
        return
    fcntl.flock(fh, fcntl.LOCK_EX)


@contextlib.contextmanager
def locked(path: Path, place: Place):
    """`path` opened for appending and locked, after making sure the locked file is still the one at the path (a
    writer that replaced it while we waited left our handle on the old file) and the path is not a link (lstat: a
    link swapped in after the first check would send the write elsewhere). Raises Stop(FILE_ERROR), or Stop(CONFIG)
    from the second real path check."""
    for _ in range(LOCK_TRIES):
        inside(place.top, path, place.rule)
        if not path.is_file():
            raise Stop(FILE_ERROR, f"missing: {path}")
        try:
            fh = open(path, "a+", encoding="utf-8", newline="\n")
        except OSError as exc:
            raise Stop(FILE_ERROR, f"unreadable: {path} ({type(exc).__name__})")
        try:
            lock(fh)
            held, now = os.fstat(fh.fileno()), os.lstat(path)
            if stat.S_ISLNK(now.st_mode):
                raise Stop(FILE_ERROR, f"{path} is a link; records are written only to a plain file")
            same = (held.st_dev, held.st_ino) == (now.st_dev, now.st_ino)
            if same:
                inside(place.top, path, place.rule)  # the folders above may have changed while we waited
        except FileNotFoundError:
            same = False
        except BaseException:
            fh.close()
            raise
        if same:
            try:
                yield fh
            finally:
                fh.close()
            return
        fh.close()
    raise Stop(FILE_ERROR, f"{path} was replaced {LOCK_TRIES} times while waiting for its lock")


def replace_text(path: Path, text: str) -> None:
    """Writes `text` to a temporary file next to `path`, fsyncs it and replaces `path` with it."""
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(tmp, os.stat(path).st_mode & 0o7777)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def need_pair(place: Place) -> None:
    for name in (REGISTRY, DEBT):
        if not place.file(name).is_file():
            raise Stop(FILE_ERROR, f"missing: {place.show(place.file(name))}; run `records.py init` first")


def table_rows(text: str) -> list:
    """[cells] of each `|` line, cells stripped."""
    return [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in text.splitlines()
            if ln.lstrip().startswith("|")]


def resolved_at(lines: list, path: Path) -> int:
    for i, ln in enumerate(lines):
        if RESOLVED.fullmatch(ln.rstrip("\r\n")):
            return i
    raise Stop(FILE_ERROR, f"no `## Resolved` heading: {path}")


def after_last_line(lines: list, start: int, end: int) -> int:
    """The index after the last non-blank line in lines[start:end] (start when all are blank)."""
    j = end
    while j > start and not lines[j - 1].strip():
        j -= 1
    return j


def insert(lines: list, at: int, line: str) -> str:
    if at > 0 and not lines[at - 1].endswith("\n"):
        lines[at - 1] += "\n"
    return "".join(lines[:at] + [line] + lines[at:])


# --- commands ------------------------------------------------------------------------------------------
def init(place: Place, append: bool, rl) -> tuple:
    inside(place.top, place.folder, place.rule)
    out = []
    try:
        place.folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise Stop(FILE_ERROR, f"cannot make {place.rel} ({type(exc).__name__})")
    for name, template in ((REGISTRY, REGISTRY_TEMPLATE), (DEBT, DEBT_TEMPLATE)):
        path = place.file(name)
        inside(place.top, path, place.rule)
        if path.exists() or path.is_symlink():
            out.append(f"exists: {place.show(path)} (not overwritten)")
            continue
        try:
            with open(path, "x", encoding="utf-8", newline="\n") as fh:
                fh.write(template.format(area=place.area))
        except FileExistsError:
            out.append(f"exists: {place.show(path)} (not overwritten)")
            continue
        except OSError as exc:
            raise Stop(FILE_ERROR, f"cannot create {place.show(path)} ({type(exc).__name__})")
        out.append(f"wrote: {place.show(path)} ({git_state(place, path, rl)})")
    code, lines = attributes(place, append, rl)
    return code, out + lines


def union(place: Place, rl) -> bool:
    for name in (REGISTRY, DEBT):
        code, text = rl.git(place.top, "check-attr", "merge", "--", place.show(place.file(name)))
        if code != 0 or not text.endswith(": merge: union"):
            return False
    return True


def attributes(place: Place, append: bool, rl) -> tuple:
    if not place.git:
        return OK, ["gitattributes: not a git repository"]
    code, _ = rl.git(place.top, "check-ignore", "-q", "--", place.show(place.file(REGISTRY)))
    if code == 0:
        return OK, ["gitattributes: not applicable (ignored by git)"]
    if union(place, rl):
        return OK, ["gitattributes: merge=union is set"]
    wanted = [f"{place.records}/*/{name} merge=union" for name in (REGISTRY, DEBT)]
    target = place.top / ".gitattributes"
    check = f"check: git -C {place.top} check-attr merge -- {place.show(place.file(REGISTRY))}"
    bad = sorted({c for c in place.records if c.isspace() or c in PATTERN_CHARS})
    out = []
    if bad:
        out.append(f"gitattributes: not appended: records_root ({place.records}) holds {' '.join(map(repr, bad))}, "
                   f"which changes what a .gitattributes pattern matches; write the lines by hand with it escaped")
    if bad or not append:
        return OK, out + [f"suggest: add these lines to {target}:"] + [f"  {ln}" for ln in wanted] + [check]
    inside(place.top, target)
    try:
        with open(target, "rb") as fh:
            old = fh.read()
    except FileNotFoundError:
        old = b""
    except OSError as exc:
        raise Stop(FILE_ERROR, f"unreadable: {target} ({type(exc).__name__})")
    have = {ln.strip() for ln in old.decode("utf-8", errors="replace").splitlines()}
    missing = [ln for ln in wanted if ln not in have]
    if missing:
        try:
            with open(target, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(("\n" if old and not old.endswith(b"\n") else "") + "".join(ln + "\n" for ln in missing))
        except OSError as exc:
            raise Stop(FILE_ERROR, f"cannot append to {target} ({type(exc).__name__})")
        out.append(f"gitattributes: appended {len(missing)} line(s) to {target}")
    if not union(place, rl):
        return FAIL, out + ["WARNING: git still does not report merge=union; a later line or another attributes "
                            "file wins", check]
    return OK, out


def unclosed(place: Place, report: str, rl) -> str | None:
    """Why a Completed row of `report` is refused, or None. The report names an order as the registry reads its
    first cell (backticks, a `.md` and an `-order` ending dropped, as dispatch_check.report_name), and as it is
    written (an order whose own name ends in `-order`); each of the two that is sealed is judged (unclosed_order)."""
    found = (unclosed_order(place, report, n, rl) for n in order_names(report))
    return next((why for why in found if why), None)


def order_names(report: str) -> list:
    """The order names `report` may stand for (unclosed)."""
    written = report.strip().strip("`").strip()
    name = written[:-len(".md")] if written.endswith(".md") else written
    name = name[:-len("-order")] if name.endswith("-order") else name
    return list(dict.fromkeys((name, written)))


def main_places(place: Place, rl) -> tuple:
    """(the main worktree's order seal folder, this area as a seal made there names it)."""
    main = rl.describe_paths(place.top, main_worktree=True)
    main_top = Path(main["toplevel"])
    return (main_top / main["values"]["improve_root"][0] / Path(*SEAL_PARTS),
            (main_top / main["values"]["records_root"][0] / place.area).resolve())


def unclosed_order(place: Place, report: str, name: str, rl) -> str | None:
    """Why a Completed row of `report` is refused for the order `name`, or None. The seals are the main worktree's
    (`<improve_root>/state/dispatch-seal/`, as the order check writes them, from a linked worktree too). Refused: a
    seal of this area (its area is `<main toplevel>/<records_root>/<area>`; a seal that cannot be read counts when
    the order file is in the area) and no closed marker, a marker that is not a JSON object naming this order, an
    abandoned one, or one a later close undid (dispatch_check.undo_close)."""
    if not name or "/" in name or "\\" in name:
        return None
    folder, area = main_places(place, rl)
    seal = folder / f"{name}.json"
    if not (seal.exists() or seal.is_symlink()):
        return None
    try:
        ours = Path(json.loads(seal.read_text(encoding="utf-8")).get("area")).resolve() == area
    except (OSError, UnicodeDecodeError, ValueError, AttributeError, TypeError):  # an unreadable seal counts
        ours = (area / f"{name}-order.md").is_file() or (place.folder / f"{name}-order.md").is_file()
    if not ours:
        return None
    marker = folder / f"{name}.closed"
    if not marker.exists() and not marker.is_symlink():
        return (f"{report}: the order {name} is sealed and has no closed marker; run dispatch close on it first "
                f"(Active and Superseded rows are taken)")
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        data = None
    if not isinstance(data, dict) or data.get("order") != name:
        return f"{report}: the closed marker of {name} is not one dispatch close wrote; report it to the user"
    if data.get("abandoned") is True:
        return f"{report}: the order {name} was abandoned (close --abandon); write its row as Superseded"
    if "undone" in data:
        return (f"{report}: the last closing check of {name} did not pass after its closed marker was written; fix "
                f"what it named and close it again (Active and Superseded rows are taken)")
    return None


def add(place: Place, report: str, status: str, summary: str, now: datetime, rl) -> list:
    cell("report", report, pipe=True)
    cell("summary", summary, pipe=True)
    if status not in STATUSES:
        raise Stop(USAGE, f"status must be one of {', '.join(STATUSES)}: {status!r}")
    why = unclosed(place, report, rl) if status == "Completed" else None
    if why:
        raise Stop(REFUSED, why)
    need_pair(place)
    stamp = now.strftime("%Y-%m-%d %H:%M")
    path = place.file(REGISTRY)
    with locked(path, place) as fh:
        text = read_handle(fh, path)
        for row in table_rows(text):
            m = ROW_STATUS.fullmatch(row[1]) if len(row) > 1 and row[0] == report.strip() else None
            if m and m.group(1) >= stamp:
                raise Stop(REFUSED, f"{report}: a row at {m.group(1)} is not later than now ({stamp}); a report's "
                                    f"rows go forward in time, so add the next state in a later minute")
        fh.write(("\n" if text and not text.endswith("\n") else "") + f"| {report} | {status} {stamp} | {summary} |\n")
        fh.flush()
        os.fsync(fh.fileno())
    return [f"wrote: {place.show(path)} ({git_state(place, path, rl)})"]


def open_debt(text: str) -> dict:
    """{number: its impact is high} of the open debt: a `[ ]` line whose number has no `[x]` line (`resolve` leaves
    the open line where it was)."""
    rows, closed = {}, set()
    for line in text.splitlines():
        m = TD_LINE.match(line)
        if m and m.group(1) == " ":
            rows[int(m.group(2))] = bool(HIGH.search(line))
        elif m:
            closed.add(int(m.group(2)))
    return {n: high for n, high in rows.items() if n not in closed}


def numbers(found) -> str:
    found = sorted(found)
    more = f" and {len(found) - SHOWN} more" if len(found) > SHOWN else ""
    return ", ".join(f"TD-{n:03d}" for n in found[:SHOWN]) + more


def debt_line(place: Place, report: str) -> list:
    """The `next:` line after the Completed or Superseded row of an order of this area: the open debt the order's
    text names and the open debt of impact high. [] when the report is no order here or there is none. The row is
    written already, so what cannot be read is said in the line and nothing is raised."""
    try:
        orders = (place.folder / f"{n}-order.md" for n in order_names(report) if n and "/" not in n and "\\" not in n)
        order = next((p for p in orders if p.is_file()), None)
        if order is None:
            return []
        for path in (order, place.file(DEBT)):
            inside(place.top, path, place.rule)
        rows = open_debt(place.file(DEBT).read_text(encoding="utf-8"))
        named = {int(n) for n in TD_ARG.findall(order.read_text(encoding="utf-8"))} & rows.keys()
    except Stop as exc:
        return [f"next: the open debt cannot be read ({exc.reason})"]
    except (OSError, ValueError) as exc:  # not UTF-8, or a number too long for int()
        return [f"next: the open debt cannot be read ({type(exc).__name__})"]
    high = {n for n, is_high in rows.items() if is_high} - named
    parts = ([f"named by the order {numbers(named)}"] if named else []) + ([f"high {numbers(high)}"] if high else [])
    if not parts:
        return []
    command = (f"{shlex.quote(sys.executable)} {ENTRY} records resolve {shlex.quote(str(place.top))} {place.area} "
               f"TD-NNN '<commit>'")
    return [f"next: open debt: {'; '.join(parts)}; for each one this unit fixed, run {command}"]


def debt(place: Place, text: str, impact: str, source: str, now: datetime, rl) -> list:
    for name, value in (("text", text), ("--impact", impact), ("--source", source)):
        cell(name, value, pipe=False)
    need_pair(place)
    path = place.file(DEBT)
    with locked(path, place) as fh:
        lines = read_handle(fh, path).splitlines(keepends=True)
        at = resolved_at(lines, path)
        if place.linked:
            number = "TD-NEW"
        else:
            number = f"TD-{max((int(n) for n in TD_NUMBER.findall(''.join(lines))), default=0) + 1:03d}"
        line = (f"- [ ] **{number}**: {text} {DASH} Impact: {impact} \u00b7 Source: {source} \u00b7 "
                f"Created: {now.strftime('%Y-%m-%d')}\n")
        replace_text(path, insert(lines, after_last_line(lines, 0, at), line))
    return [f"added: {number}", f"wrote: {place.show(path)} ({git_state(place, path, rl)})"]


def resolve(place: Place, td: str, note: str, now: datetime, rl) -> list:
    m = TD_ARG.fullmatch(td)
    if m is None:
        raise Stop(USAGE, f"not a TD number: {td!r} (TD-NNN; a TD-NEW line has no number to close yet)")
    cell("note", note, pipe=False)
    need_pair(place)
    want = int(m.group(1))
    path = place.file(DEBT)
    with locked(path, place) as fh:
        lines = read_handle(fh, path).splitlines(keepends=True)
        at = resolved_at(lines, path)
        end = next((i for i in range(at + 1, len(lines)) if SECTION.match(lines[i])), len(lines))
        found = [(i, TD_LINE.match(ln)) for i, ln in enumerate(lines)]
        hits = [(i, x) for i, x in found if x and int(x.group(2)) == want]
        if any(at < i < end and x.group(1) != " " for i, x in hits):
            raise Stop(REFUSED, f"TD-{want:03d} is already in the Resolved section")
        opened = [x for i, x in hits if x.group(1) == " "]
        if not opened:
            raise Stop(REFUSED, f"no open `- [ ] **TD-{want:03d}**` line in {place.show(path)}")
        number = f"TD-{opened[0].group(2)}"
        line = f"- [x] **{number}**: {note} {DASH} Resolved: {now.strftime('%Y-%m-%d %H:%M')}\n"
        replace_text(path, insert(lines, after_last_line(lines, at + 1, end), line))
    return [f"wrote: {place.show(path)} ({git_state(place, path, rl)})"]


def check(place: Place, row: str | None) -> list:
    inside(place.top, place.folder, place.rule)
    if not place.folder.is_dir():
        raise Stop(FILE_ERROR, f"no area folder: {place.rel}")
    need_pair(place)
    if row is not None:
        path = place.file(REGISTRY)
        inside(place.top, path, place.rule)
        try:
            with open(path, "r", encoding="utf-8", newline="") as fh:
                rows = table_rows(fh.read())
        except (OSError, UnicodeDecodeError) as exc:
            raise Stop(FILE_ERROR, f"unreadable: {place.show(path)} ({type(exc).__name__})")
        if not any(r and r[0] == row for r in rows):
            raise Stop(REFUSED, f"no registry row for {row!r} in {place.show(path)}")
    return []


def changed_counts(dc, paths, globs) -> dict:
    """dispatch_check.propose's input for the files a merge changed (paths relative to the repository)."""
    found = {"code": 0, "test": 0, "doc": 0, "gate": 0, "unresolved": []}
    for rel in paths:
        facts = dc.path_class(rel, False)
        kind = "test" if facts["test"] or dc.TEST_NAME.fullmatch(facts["name"]) else \
            "doc" if facts["doc"] and not facts["code"] else "code"
        found[kind] += 1
        found["gate"] += dc.is_gate(rel, False, globs)
    return found


def units(place: Place, last: int, rl) -> list:
    """The lines of `units` (module docstring)."""
    inside(place.top, place.folder, place.rule)
    if not place.folder.is_dir():
        raise Stop(FILE_ERROR, f"no area folder: {place.rel}")
    dc, rr = load_sibling("dispatch_check"), load_sibling("review_rounds")
    seals, area = main_places(place, rl)
    rounds, paths = {}, {}
    try:
        top, state = rr.state_location(place.folder)
        for row in rr.read_rows(state / rr.LEDGER_NAME, top):
            rounds.setdefault(row[0], []).append(row[2:5])  # (H, M, L)
    except rr.Stop as exc:
        raise Stop(FILE_ERROR, exc.reason)
    globs, _, problems = rl.grade_gates(None, rl.project_file(top)[0], rl.tracked_file(top))
    merges = seals / dc.MERGES
    records, broken = dc.written_records(merges) if merges.is_file() else ([], 0)
    for record in records:
        paths.setdefault(record["order"], set()).update(record["paths"])

    found, dropped, undone, unread = [], 0, 0, 0
    for marker in seals.glob("*.closed"):
        name = marker.name[:-len(".closed")]
        seal = dc.read_seal(seals / f"{name}.json")
        if not isinstance(seal, dict) or not isinstance(seal.get("area"), str):
            unread += 1
            continue
        if Path(seal["area"]).resolve() != area:
            continue
        data, end = dc.first_close(marker)
        first, latest = seal["entries"][0], seal["entries"][-1]
        texts = latest.get("texts") if isinstance(latest.get("texts"), dict) else {}
        text = next((t for k, t in texts.items()
                     if Path(k).name == f"{name}{dc.ORDER_SUFFIX}" and isinstance(t, str)), "")
        lines = text.splitlines()
        head = next((ln for _, ln in dc.visible(lines) if ln.startswith(dc.KO_LABELS["header"])), "")
        grade = next((g for g in dc.GRADES if f"{dc.KO_LABELS['grade']} {g}" in head), None)
        if not data or data.get("order") != name or grade is None:
            unread += 1
        elif head.split(dc.KO_LABELS["stage"])[-1].split(" \u00b7 ")[0].strip() != dc.KO_WORDS["implementation"]:
            continue
        elif data.get("abandoned"):
            dropped += 1
        elif "undone" in data:
            undone += 1
        else:
            lowered = any(dc.line_after(ln, dc.KO_LABELS["lowered"])
                          for ln in dc.header_lines(SimpleNamespace(lines=lines)))
            found.append((end, name, grade, first.get("made_ns"), lowered))

    out, totals = [], {}
    for end, name, grade, made, lowered in sorted(found, key=lambda unit: unit[:2]):
        real = dc.propose(changed_counts(dc, paths[name], globs))[0] if name in paths and not problems else None
        if real is None:
            word = "unknown"
        elif real == grade:
            word = "same"
        elif dc.GRADES.index(grade) > dc.GRADES.index(real):
            word = "over"
        else:
            word = "lowered" if lowered else "under"
        hours = f"{(end - made) / 3.6e12:.1f}h" if end and type(made) is int else "?h"
        lanes = {lane: rounds.get(name + ending, [])
                 for lane, ending in (("goal", "-goal"), ("review", ""), ("judge", "-judge"))}
        out.append(f"{name} {grade} changed {real or '-'} {word} {hours} "
                   + " ".join(f"{lane} H {'>'.join(str(r[0]) for r in rs) or '-'}" for lane, rs in lanes.items())
                   + "".join(f" {lane} left M {rs[-1][1]} L {rs[-1][2]}" for lane, rs in lanes.items()
                             if lane != "goal" and rs and (rs[-1][1] or rs[-1][2])))
        total = totals.setdefault(grade, Counter())
        total.update(["units", word])
        for lane, rs in lanes.items():
            total[lane] += bool(rs)
            total[f"{lane} H"] += any(r[0] for r in rs)

    out = out[-last:]
    for grade, total in sorted(totals.items()):
        out.append(f"{grade} {dc.plural(total['units'], 'unit')}: "
                   + " ".join(f"{w} {total[w]}" for w in ("same", "over", "under", "lowered", "unknown"))
                   + "; units with H: "
                   + ", ".join(f"{lane} {total[f'{lane} H']} of {total[lane]}" for lane in ("goal", "review", "judge")))
    if problems:
        out.append(f"grade-gates not read: {dc.one_line('; '.join(problems))}; every changed grade is unknown")
    if broken:
        out.append(f"{dc.plural(broken, 'merge record line')} not read")
    return out + [f"not listed: {dropped} abandoned, {undone} undone, {unread} not read"]


# --- command line --------------------------------------------------------------------------------------
class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Stop(USAGE, message)


def parse(argv: list) -> argparse.Namespace:
    parser = Parser(prog="records.py")
    sub = parser.add_subparsers(dest="command")
    specs = {"init": [], "add": ["report", "status", "summary"], "debt": ["text"], "resolve": ["td", "note"],
             "check": [], "units": []}
    for name, extra in specs.items():
        p = sub.add_parser(name)
        p.error = parser.error
        p.add_argument("dir")
        p.add_argument("area")
        for arg in extra:
            p.add_argument(arg)
        if name == "init":
            p.add_argument("--append-gitattributes", action="store_true")
        if name == "debt":
            p.add_argument("--impact", required=True)
            p.add_argument("--source", required=True)
        if name == "check":
            p.add_argument("--row", default=None)
        if name == "units":
            p.add_argument("--last", type=int, default=LAST)
    args = parser.parse_args(argv)
    if args.command is None:
        raise Stop(USAGE, "usage: records.py <init|add|debt|resolve|check|units> <dir> <area> ...")
    if args.command == "units" and args.last < 1:
        raise Stop(USAGE, "--last must be 1 or more")
    if not Path(args.dir).expanduser().is_dir():
        raise Stop(USAGE, f"not a folder: {args.dir}")
    return args


def main(argv: list | None = None, clock=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        args = parse(list(sys.argv[1:] if argv is None else argv))
        rl = load_sibling("rules_layer")
        place = locate(Path(args.dir).expanduser(), args.area, rl)
        now = (clock or datetime.now)()
        code = OK
        if args.command == "init":
            code, out = init(place, args.append_gitattributes, rl)
        elif args.command == "add":
            out = add(place, args.report, args.status, args.summary, now, rl)
            if args.status != "Active":
                out += debt_line(place, args.report)
        elif args.command == "debt":
            out = debt(place, args.text, args.impact, args.source, now, rl)
        elif args.command == "resolve":
            out = resolve(place, args.td, args.note, now, rl)
        elif args.command == "units":
            out = units(place, args.last, rl)
        else:
            out = check(place, args.row)
        if out:
            print("\n".join(out))
        return code
    except Stop as exc:
        print(f"records: {exc.reason}", file=sys.stderr)
        return exc.code
    except OSError as exc:  # a file error like any other (exit 5); exit 1 stays for the union check only
        print(f"records: {exc} ({type(exc).__name__})", file=sys.stderr)
        return FILE_ERROR


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("records.py", main) if usage_log else main())
