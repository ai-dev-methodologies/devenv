#!/usr/bin/env python3
"""Moves the records of a linked worktree into the main worktree when its branch is merged.

  records_move.py check <worktree>
  records_move.py apply <worktree>

Records under an ignored records_root (`rules_layer.py paths`) stay in the worktree that wrote them, and git does not
carry ignored files. This tool copies them into the main worktree's records_root after the branch is merged, and
leaves them behind when it is not. It never runs git commands that change anything, never deletes or moves a record
of the worktree, and never overwrites a file of the main worktree. Run `check` before `git merge --no-ff`, and
`apply` after it.

check  Prints the plan, one line per item, and writes nothing:
         copy <area>/<path>                     a file the main worktree does not have
         copy <area>/_registry.md (new area)    the pair of an area the main worktree does not have; its open TD-NEW
                                                lines are numbered after the highest TD number in that file (from 1
                                                when it has none; `number ...` lines follow), and a closed TD-NEW line
                                                there is a conflict
         skip <area>/<path> (same)              the same bytes are there already
         skip <area>/<path> (changed in main only)
                                                copied before from this branch (records-move.tsv) and changed in the
                                                main worktree since; the worktree copy still has the moved bytes
         skip <area>/<path> (moved before; gone from the main worktree)
                                                copied before from this branch with these bytes, then removed or
                                                archived in the main worktree; it is not brought back
         skip <path> (not a record)             `.DS_Store`, or a temporary file of this tool or of records.py
         skip <path>                            the folder <improve_root>/state, never moved
         append <area>/_registry.md <n> rows    table rows the main registry does not hold, appended at its end
         number <area>/_tech-debt.md TD-NEW -> TD-031
                                                an open TD-NEW line, numbered after the highest TD number of the main
                                                file and put above `## Resolved`
         add <area>/_tech-debt.md TD-NNN [(resolved)]
                                                a numbered line the main file does not hold (open lines above
                                                `## Resolved`, closed lines at the end of the Resolved section); a
                                                main line with the same number and state but another text is a
                                                conflict
         conflict <area>/<path> (<why>)         nothing is written while one is left
         stale <area>/<name> (apply removes it) a temporary file this tool left behind in a process that is gone
       Exit 5 when there is a conflict.
apply  Checks that the branch is merged, then writes the plan. Merged means all of these:
         - `git status --porcelain --untracked-files=normal` of the worktree is empty;
         - the main worktree has no merge in progress (MERGE_HEAD);
         - a merge commit M on the first-parent line of the main worktree's HEAD has the worktree HEAD as its second
           parent (a fast-forward, squash, cherry-pick or rebase onto the main branch, or commits after the merge,
           leave the records behind);
         - the branch has commits of its own: an entry of the branch reflog or of the worktree's HEAD reflog whose
           subject starts with `commit`, `revert`, `cherry-pick` (not `cherry-pick: fast-forward`), or
           `rebase` or `pull ...` followed by `(pick|continue|reword|edit|squash|fixup)` names a commit in
           `git rev-list M^1..M^2`. An empty or unreadable reflog is not merged. The reason line tells no entry at all
           (`no commits of its own`) from entries outside the merge (`... inside the merge <M>`).
       Before it writes, it removes `.records-move-<pid>-*.tmp` files of processes that are gone from the target
       folders (`removed stale ...`). It appends one line per file copied, or found there with the same bytes, to
       `<improve_root>/state/records-move.tsv` of the main worktree:
       `<refs/heads/branch>\\t<area>/<path>\\t<sha256>\\t<YYYY-MM-DD HH:MM>`.
       It prints the lines of what it wrote when it finishes, or when it stops.

Judged before anything is written, in this order: the argument is a linked worktree (exit 2) on a branch (a detached
HEAD is exit 6); records_root resolves without a problem for the worktree and for the main worktree, to the same value
(exit 3); no `<records_root>/` in the worktree is `nothing to move` (exit 0); records_root not ignored by git in the
main worktree is `tracked records root; git merge carries it` (exit 0), unless a file under it is ignored in the
worktree (exit 3: ignore the whole records_root or none of it); records_root ignored in the main worktree but not in
the worktree's branch is exit 3; a tracked file under it is exit 3; records-move.tsv outside the main worktree is
exit 3; every folder right under it but `<improve_root>/state` is an area with `_registry.md` and `_tech-debt.md` and
a name records.py accepts (`[a-z][a-z0-9_-]`), and a file right under it (other than one that is not a record), a
link, a tab or line break in a name, or anything else that is not a plain file or folder is exit 3; a folder that
cannot be read is exit 1; a pair file that is not UTF-8 is exit 3; a main `_tech-debt.md` that must take lines but has
no `## Resolved` heading is exit 3.

Writing: a new file is written to a temporary file in the target folder, fsynced, and hard-linked to its name, which
fails instead of overwriting when the name appeared meanwhile (then it is judged again: same bytes are skipped,
other bytes are a conflict, exit 5). The registry pair and records-move.tsv are written under the lock of records.py
(the same lock, the same check that the locked file is still the one at the path); the pair is read again under the
lock and replaced through a temporary file (records.py replace_text), records-move.tsv is appended to. An OS error
while writing stops with the written lines printed (exit 1): the main worktree's file that failed is left whole, and
running the same apply again writes only what is left. A file system without hard links is exit 3.

Limits: the unit is the worktree, so the records of work dropped after a merge (a reset, or a switch to another
branch) move with the next apply; remove such records from the worktree, after the user confirms, before running it.
A branch whose reflog was copied (`git branch -c`) or written by hand passes the judgement; an expired (90 days) or
disabled reflog, commits made by a tool that sets its own GIT_REFLOG_ACTION, and a branch that came in only through
an inner merge are exit 6. A reverted merge still passes. Only the TD line itself moves, not lines that continue it.
A TD-NEW line is skipped on a second merge only when the main file holds the numbered line unchanged; an edited line
is numbered again.

Exit codes (one `records_move: <reason>` line on stderr for every code but 0):
  0  done or nothing to do   1  an OS error while reading or writing   2  usage, or not a linked worktree
  3  configuration: records_root (not ignored in the worktree's branch, or ignored only in part), a tracked record,
     a pair missing in the worktree, a file right under records_root, a folder that is not an area name, a link, a
     tab or line break in a name, a pair that is not UTF-8, no `## Resolved` heading, records-move.tsv outside the
     main worktree, no hard links   5  conflict   6  not merged, or a detached HEAD
Exit 4 is left out: the fixed entry script ~/.claude/scripts/devenv_engine.py uses it for "engine not found".
"""
from __future__ import annotations

import contextlib
import errno
import hashlib
import importlib.util
import os
import re
import stat
import sys
import tempfile
from datetime import datetime
from pathlib import Path, PurePosixPath

SCRIPTS = Path(__file__).resolve().parent
OK, FAIL, USAGE, CONFIG, CONFLICT, NOT_MERGED = 0, 1, 2, 3, 5, 6
TSV = "records-move.tsv"
TMP_PREFIX = ".records-move-"
TMP_NAME = re.compile(r"\.records-move-(\d+)-.*\.tmp")
TD_ANY = re.compile(r"\s*[-*]\s+\[([ xX])\]\s+\*\*TD-(NEW|\d+)\*\*")
SEPARATOR = re.compile(r"\s*\|?(\s*:?-+:?\s*\|)+\s*:?-*:?\s*")
OWN_COMMIT = re.compile(r"commit\b|revert\b|cherry-pick\b(?!: fast-forward$)|"
                        r"(?:rebase(?: -[im])?|pull\b[^()]*) \((?:pick|continue|reword|edit|squash|fixup)\)")
# Files that are never records: macOS folder data, and temporary files of this tool and of records.py.
NOT_RECORD = re.compile(r"\.DS_Store|\.records-move-\d+-.*\.tmp|\.(?:_registry|_tech-debt)\.md\..*\.tmp")
BAD_NAME = re.compile(r"[\t\n\r]")
LINK_UNSUPPORTED = {errno.EPERM, errno.ENOTSUP, getattr(errno, "EOPNOTSUPP", errno.ENOTSUP)}


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_records_move_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rec = load_sibling("records")
rl = load_sibling("rules_layer")


class Stop(Exception):
    def __init__(self, code: int, reason: str, lines=None):
        super().__init__(reason)
        self.code, self.reason, self.lines = code, reason, list(lines or [])


def git(cwd: Path, *args: str) -> tuple:
    return rl.git(cwd, *args)


# --- where -----------------------------------------------------------------------------------------------
class Trees:
    """The worktree, the main worktree, the branch, and the records_root and improve_root of both."""

    def __init__(self, target: Path):
        top, main_tree = rl.git_layers(target)
        if top is None:
            raise Stop(USAGE, f"not a git worktree: {target}")
        if main_tree is None:
            raise Stop(USAGE, f"not a linked worktree: {top} (give the path of a worktree made by `git worktree add`)")
        self.wt, self.main = Path(top), Path(main_tree)
        code, ref = git(self.wt, "symbolic-ref", "-q", "HEAD")
        if code != 0 or not ref.startswith("refs/heads/"):
            raise Stop(NOT_MERGED, "the worktree is on a detached HEAD")
        self.ref = ref
        values = {}
        for name, tree in (("worktree", self.wt), ("main", self.main)):
            found = rl.describe_paths(tree)
            problem = rl.strict_problem(found, tree, "records_root")
            if problem:
                raise Stop(CONFIG, f"paths ({name}): {problem}")
            values[name] = found["values"]
        self.records = values["worktree"]["records_root"][0]
        main_records = values["main"]["records_root"][0]
        if self.records != main_records:
            raise Stop(CONFIG, f"records_root differs: worktree {self.records}, main {main_records}")
        self.improve = values["main"]["improve_root"][0]
        self.artifacts = values["main"]["artifacts_root"][0]
        self.state = f"{values['worktree']['improve_root'][0]}/state"
        self.source = self.wt / self.records
        self.target = self.main / self.records
        self.tsv = self.main / self.improve / "state" / TSV

    def rule(self, rel: str):
        return rl.records_root_problem(rel, self.improve, self.artifacts)

    def place(self, area: str):
        return rec.Place(self.main, self.records, area, True, False, rule=self.rule)


def inside(top: Path, path: Path, rule=None) -> None:
    try:
        rec.inside(top, path, rule)
    except rec.Stop as exc:
        raise Stop(CONFIG, exc.reason)


# --- reading ---------------------------------------------------------------------------------------------
def read_bytes(path: Path) -> bytes:
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError as exc:
        raise Stop(FAIL, f"cannot read {path} ({type(exc).__name__})")


def decode(data: bytes, path: Path) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise Stop(CONFIG, f"not UTF-8 text: {path}")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def plain_file(path: Path, shown: str) -> bool:
    """True for a plain file, False when nothing is there; Stop(CONFIG) for a link or anything else."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise Stop(FAIL, f"cannot read {path} ({type(exc).__name__})")
    if stat.S_ISLNK(mode):
        raise Stop(CONFIG, f"{shown}: a link; records are moved only as plain files")
    if not stat.S_ISREG(mode):
        raise Stop(CONFIG, f"{shown}: not a plain file")
    return True


def areas(trees: Trees, out: list) -> dict:
    """{area: [relative paths of its files]} of the worktree's records_root; `skip` lines go to `out`."""
    found = {}
    state = trees.state.casefold()
    for entry in sorted(trees.source.iterdir(), key=lambda p: p.name):
        rel = f"{trees.records}/{entry.name}"
        if entry.is_symlink():
            raise Stop(CONFIG, f"{rel}: a link; records are moved only as plain files")
        if entry.is_dir() and rel.casefold() == state:
            out.append(f"skip {entry.name}")
            continue
        if not entry.is_dir():
            if NOT_RECORD.fullmatch(entry.name):
                out.append(f"skip {entry.name} (not a record)")
                continue
            raise Stop(CONFIG, f"{rel}: a file right under records_root; move it into an area folder")
        if not rec.AREA_RE.fullmatch(entry.name):
            raise Stop(CONFIG, f"{rel}: not an area name ([a-z][a-z0-9_-], at most 40 characters)")
        files = []
        for folder, dirs, names in os.walk(entry, onerror=unreadable):
            here = Path(folder)
            for name in sorted(dirs):
                sub = here / name
                if sub.is_symlink():
                    raise Stop(CONFIG, f"{trees.records}/{sub.relative_to(trees.source).as_posix()}: a link; records "
                                       f"are moved only as plain files")
                if f"{trees.records}/{sub.relative_to(trees.source).as_posix()}".casefold() == state:
                    out.append(f"skip {sub.relative_to(trees.source).as_posix()}")
                    dirs.remove(name)
            dirs.sort()
            for name in sorted(names):
                path = here / name
                shown = path.relative_to(trees.source).as_posix()
                if NOT_RECORD.fullmatch(name):
                    out.append(f"skip {shown} (not a record)")
                    continue
                if BAD_NAME.search(shown):
                    raise Stop(CONFIG, f"{trees.records}/{shown!r}: a tab or line break in the name; rename it "
                                       f"(records-move.tsv rows are tab-separated lines)")
                plain_file(path, f"{trees.records}/{shown}")
                files.append(path.relative_to(entry).as_posix())
        if rec.REGISTRY not in files or rec.DEBT not in files:
            raise Stop(CONFIG, f"{entry.name}: no registry pair; run records init in the worktree")
        found[entry.name] = files
    return found


def unreadable(exc: OSError) -> None:
    raise Stop(FAIL, f"cannot read {exc.filename} ({type(exc).__name__})")


def moved_rows(trees: Trees) -> set:
    """{(branch ref, area/path, sha256)} of records-move.tsv."""
    if not plain_file(trees.tsv, f"{trees.improve}/state/{TSV}"):
        return set()
    rows = set()
    for line in decode(read_bytes(trees.tsv), trees.tsv).splitlines():
        cells = line.split("\t")
        if len(cells) >= 3:
            rows.add(tuple(cells[:3]))
    return rows


# --- the registry and the tech debt file ---------------------------------------------------------------
def registry_rows(text: str) -> list:
    """The table rows of a registry, header and separator rows left out, each once, in order."""
    lines = [ln.rstrip("\r\n") for ln in text.splitlines()]
    out = []
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("|") or SEPARATOR.fullmatch(line):
            continue
        if i + 1 < len(lines) and SEPARATOR.fullmatch(lines[i + 1]):
            continue
        if line not in out:
            out.append(line)
    return out


def registry_merge(source: str, target: str) -> tuple:
    """(new target text, number of rows appended)."""
    have = {ln.rstrip("\r\n") for ln in target.splitlines()}
    rows = [r for r in registry_rows(source) if r not in have]
    if not rows:
        return target, 0
    sep = "\n" if target and not target.endswith("\n") else ""
    return target + sep + "".join(r + "\n" for r in rows), len(rows)


def as_new(line: str) -> str:
    """The line with its leading TD number put back to TD-NEW (the rest of the line unchanged)."""
    m = TD_ANY.match(line)
    return line[:m.start(2)] + "NEW" + line[m.end(2):] if m else line


def next_number(text: str) -> int:
    return max((int(n) for n in rec.TD_NUMBER.findall(text)), default=0) + 1


def closed_new_conflict(shown: str, line: str) -> str:
    return f"conflict {shown} (a closed TD-NEW line has no number to close: {line[:60]})"


def debt_merge(source: str, target: str, area: str, shown: str) -> tuple:
    """(new target text, plan lines, conflict lines) for putting the source's TD lines into the target."""
    lines = target.splitlines(keepends=True)
    have = {ln.rstrip("\r\n") for ln in lines}
    numbered_as_new = {as_new(ln.rstrip("\r\n")) for ln in lines if TD_ANY.match(ln)}
    numbers = {(int(m.group(2)), m.group(1) != " ") for m in map(TD_ANY.match, lines) if m and m.group(2) != "NEW"}
    plan, conflicts, opened, closed, taken = [], [], [], [], set()
    number = None
    for raw in source.splitlines():
        line = raw.rstrip("\r\n")
        m = TD_ANY.match(line)
        if m is None or line in taken:
            continue
        taken.add(line)
        done = m.group(1) != " "
        if m.group(2) == "NEW":
            if done:
                conflicts.append(closed_new_conflict(shown, line))
            elif line not in numbered_as_new:
                number = next_number(target) if number is None else number + 1
                new_id = f"TD-{number:03d}"
                opened.append(line[:m.start(2)] + new_id[3:] + line[m.end(2):])
                plan.append(f"number {shown} TD-NEW -> {new_id}")
        elif line not in have:
            if (int(m.group(2)), done) in numbers:
                conflicts.append(f"conflict {shown} (TD-{m.group(2)} is another line in the main worktree)")
                continue
            (closed if done else opened).append(line)
            plan.append(f"add {shown} TD-{m.group(2)}" + (" (resolved)" if done else ""))
    if not (opened or closed) or conflicts:
        return target, plan, conflicts
    at = None
    for i, ln in enumerate(lines):
        if rec.RESOLVED.fullmatch(ln.rstrip("\r\n")):
            at = i
            break
    if at is None:
        raise Stop(CONFIG, f"{area}/{rec.DEBT} in the main worktree has no `## Resolved` heading")
    for line in opened:
        lines = rec.insert(lines, rec.after_last_line(lines, 0, at), line + "\n").splitlines(keepends=True)
        at += 1
    for line in closed:
        end = next((i for i in range(at + 1, len(lines)) if rec.SECTION.match(lines[i])), len(lines))
        lines = rec.insert(lines, rec.after_last_line(lines, at + 1, end), line + "\n").splitlines(keepends=True)
    return "".join(lines), plan, conflicts


def number_new_area(source: str) -> tuple:
    """(text, plan numbers) of a tech debt file copied into an area the main worktree does not have: its open
    TD-NEW lines numbered from one more than the highest TD number in it."""
    number, out, numbers = next_number(source) - 1, [], []
    for line in source.splitlines(keepends=True):
        m = TD_ANY.match(line)
        if m and m.group(2) == "NEW" and m.group(1) == " ":
            number += 1
            numbers.append(f"TD-{number:03d}")
            line = line[:m.start(2)] + f"{number:03d}" + line[m.end(2):]
        out.append(line)
    return "".join(out), numbers


# --- the plan --------------------------------------------------------------------------------------------
class Item:
    """One write: kind is copy, pair-new, registry, debt; `lines` are its plan lines."""

    def __init__(self, kind: str, area: str, rel: str, lines: list, data: bytes = b"", record: bool = False):
        self.kind, self.area, self.rel, self.lines, self.data, self.record = kind, area, rel, lines, data, record

    @property
    def shown(self) -> str:
        return f"{self.area}/{self.rel}"


def plan_file(trees: Trees, area: str, rel: str, data: bytes, moved: set) -> tuple:
    """(Item or None, plan lines, conflict lines) for one file that is not part of the registry pair."""
    shown = f"{area}/{rel}"
    target = trees.target / area / rel
    inside(trees.main, target, trees.rule)
    key = (trees.ref, shown, digest(data))
    if not plain_file(target, f"{trees.records}/{shown} in the main worktree"):
        if key in moved:  # moved before, then removed or archived in the main worktree: not brought back
            return None, [f"skip {shown} (moved before; gone from the main worktree)"], []
        return Item("copy", area, rel, [f"copy {shown}"], data, record=True), [f"copy {shown}"], []
    have = read_bytes(target)
    if have == data:
        line = f"skip {shown} (same)"
        return (Item("record", area, rel, [], data, record=True) if key not in moved else None), [line], []
    if key in moved:
        return None, [f"skip {shown} (changed in main only)"], []
    line = f"conflict {shown} (different bytes in the main worktree and in the worktree)"
    return None, [line], [line]


def plan_pair(trees: Trees, area: str, name: str, data: bytes) -> tuple:
    shown = f"{area}/{name}"
    source = decode(data, trees.source / area / name)
    target = trees.target / area / name
    inside(trees.main, target, trees.rule)
    if not plain_file(target, f"{trees.records}/{shown} in the main worktree"):
        if name == rec.DEBT:
            closed = [ln for ln in source.splitlines()
                      if (m := TD_ANY.match(ln)) and m.group(2) == "NEW" and m.group(1) != " "]
            if closed:
                lines = [closed_new_conflict(shown, ln.rstrip("\r\n")) for ln in closed]
                return None, lines, lines
            text, numbers = number_new_area(source)
            lines = [f"copy {shown} (new area)"] + [f"number {shown} TD-NEW -> {n}" for n in numbers]
            return Item("pair-new", area, name, lines, text.encode("utf-8")), lines, []
        lines = [f"copy {shown} (new area)"]
        return Item("pair-new", area, name, lines, data), lines, []
    have = decode(read_bytes(target), target)
    if name == rec.REGISTRY:
        _, count = registry_merge(source, have)
        lines = [f"append {shown} {count} rows"] if count else []
        return (Item("registry", area, name, lines, data) if count else None), lines, []
    _, lines, conflicts = debt_merge(source, have, area, shown)
    return (Item("debt", area, name, lines, data) if lines and not conflicts else None), lines + conflicts, conflicts


def stale_files(trees: Trees, names: list) -> list:
    """`.records-move-<pid>-*.tmp` files in the target area folders whose process is gone."""
    out = []
    for area in names:
        folder = trees.target / area
        if not folder.is_dir() or folder.is_symlink():
            continue
        for path in sorted(folder.rglob(f"{TMP_PREFIX}*")):
            m = TMP_NAME.fullmatch(path.name)
            if m and not path.is_symlink() and path.is_file() and not alive(int(m.group(1))):
                out.append(path)
    return out


def alive(pid: int) -> bool:
    if pid == os.getpid():
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OverflowError, OSError):
        return True
    return True


def make_plan(trees: Trees) -> tuple:
    """(items, plan lines, conflict lines, stale temporary files)."""
    out = []
    found = areas(trees, out)
    moved = moved_rows(trees)
    items, conflicts = [], []
    for area, files in found.items():
        for rel in files:
            data = read_bytes(trees.source / area / rel)
            if rel in (rec.REGISTRY, rec.DEBT):
                item, lines, bad = plan_pair(trees, area, rel, data)
            else:
                item, lines, bad = plan_file(trees, area, rel, data, moved)
            out += lines
            conflicts += bad
            if item is not None:
                items.append(item)
    stale = stale_files(trees, list(found))
    out += [f"stale {p.relative_to(trees.target).as_posix()} (apply removes it)" for p in stale]
    order = {"copy": 0, "record": 0, "pair-new": 0, "registry": 1, "debt": 2}
    items.sort(key=lambda x: order[x.kind])
    return items, out, conflicts, stale


# --- merged ----------------------------------------------------------------------------------------------
def merged(trees: Trees) -> None:
    """Stop(NOT_MERGED) with the reason unless the worktree's branch is merged (see the module text)."""
    code, status = git(trees.wt, "status", "--porcelain", "--untracked-files=normal")
    if code != 0 or status:
        raise Stop(NOT_MERGED, "uncommitted or untracked files in the worktree")
    code, _ = git(trees.main, "rev-parse", "-q", "--verify", "MERGE_HEAD")
    if code == 0:
        raise Stop(NOT_MERGED, "a merge is in progress in the main worktree")
    own = set()
    for cwd, ref in ((trees.main, trees.ref), (trees.wt, "HEAD")):
        code, text = git(cwd, "log", "-g", "--format=%H%x09%gs", ref, "--")
        if code != 0:
            continue
        for line in text.splitlines():
            commit, _, subject = line.partition("\t")
            if OWN_COMMIT.match(subject):
                own.add(commit)
    no_own = "the branch has no commits of its own (by the branch and worktree reflogs)"
    if not own:
        raise Stop(NOT_MERGED, no_own)
    code, head = git(trees.wt, "rev-parse", "HEAD")
    code2, merges = git(trees.main, "rev-list", "--first-parent", "--merges", "--parents", "HEAD", "--")
    merge = None
    if code == 0 and code2 == 0:
        for line in merges.splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[2] == head:
                merge = parts
                break
    if merge is None:
        _, branch = git(trees.main, "symbolic-ref", "-q", "--short", "HEAD")
        raise Stop(NOT_MERGED, f"not merged: no --no-ff merge commit of {head[:7]} on the first-parent line of "
                               f"{branch or 'HEAD'}; fast-forward, squash, cherry-pick, rebase, or commits after the "
                               f"merge leave the records behind")
    code, inside_merge = git(trees.main, "rev-list", f"{merge[1]}..{merge[2]}", "--")
    if code != 0 or not own & set(inside_merge.split()):
        raise Stop(NOT_MERGED, f"the branch has no commits of its own inside the merge {merge[0][:7]} (by the branch "
                               f"and worktree reflogs)")


# --- writing ---------------------------------------------------------------------------------------------
def create(target: Path, data: bytes, mode: int) -> bool:
    """Writes `data` as the new file `target`: temporary file, fsync, hard link. False when `target` appeared
    meanwhile (nothing written). Stop(CONFIG) when the file system has no hard links; OSError otherwise."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f"{TMP_PREFIX}{os.getpid()}-", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(tmp, mode)
        try:
            os.link(tmp, target)
        except FileExistsError:
            return False
        except OSError as exc:
            if exc.errno in LINK_UNSUPPORTED:
                raise Stop(CONFIG, f"hard links unsupported on the file system of {target.parent} "
                                   f"({errno.errorcode.get(exc.errno, exc.errno)}); records are never written over "
                                   f"a file, so they need a hard link")
            raise
        return True
    finally:
        with contextlib.suppress(OSError):
            os.unlink(tmp)


@contextlib.contextmanager
def locked(path: Path, place):
    try:
        with rec.locked(path, place) as fh:
            yield fh
    except rec.Stop as exc:
        raise Stop(CONFIG if exc.code == rec.CONFIG else FAIL, exc.reason)


def write_pair(trees: Trees, item: Item) -> list:
    """Merges the worktree's registry or tech debt file into the main one under its lock; the plan lines done."""
    path = trees.target / item.area / item.rel
    source = decode(item.data, trees.source / item.area / item.rel)
    with locked(path, trees.place(item.area)) as fh:
        have = rec.read_handle(fh, path)
        if item.kind == "registry":
            text, count = registry_merge(source, have)
            lines = [f"append {item.shown} {count} rows"] if count else []
        else:
            text, lines, conflicts = debt_merge(source, have, item.area, item.shown)
            if conflicts:
                raise Stop(CONFLICT, conflicts[0])
        if text != have:
            rec.replace_text(path, text)
    return lines


def write_new(trees: Trees, item: Item, done: list) -> list:
    """Copies one file the main worktree did not have; the plan lines done."""
    target = trees.target / item.area / item.rel
    inside(trees.main, target.parent, trees.rule)
    inside(trees.main, target, trees.rule)
    source = trees.source / item.area / item.rel
    try:
        mode = stat.S_IMODE(os.stat(source).st_mode) & 0o777
    except OSError:
        mode = 0o644
    if create(target, item.data, mode):
        return item.lines
    if item.kind == "pair-new":  # the pair appeared meanwhile: merge into it like any other pair
        kind = "registry" if item.rel == rec.REGISTRY else "debt"
        return write_pair(trees, Item(kind, item.area, item.rel, [], read_bytes(source)))
    if read_bytes(target) == item.data:
        return [f"skip {item.shown} (same)"]
    raise Stop(CONFLICT, f"conflict {item.shown} (appeared in the main worktree while copying)", done)


def record(trees: Trees, rows: list, now: datetime) -> list:
    """Appends the rows not there yet to records-move.tsv under its lock."""
    if not rows:
        return []
    path = trees.tsv
    inside(trees.main, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileExistsError):
        with open(path, "x", encoding="utf-8", newline="\n"):
            pass
    place = rec.Place(trees.main, trees.improve, "state", True, False, rule=None)
    stamp = now.strftime("%Y-%m-%d %H:%M")
    with locked(path, place) as fh:
        text = rec.read_handle(fh, path)
        have = {tuple(ln.split("\t")[:3]) for ln in text.splitlines()}
        new = [r for r in rows if r not in have]
        if new:
            fh.write(("\n" if text and not text.endswith("\n") else "") + "".join("\t".join(r + (stamp,)) + "\n"
                                                                              for r in new))
            fh.flush()
            os.fsync(fh.fileno())
    return [f"recorded {len(new)} row(s) in {trees.improve}/state/{TSV}"] if new else []


def apply(trees: Trees, items: list, stale: list, now: datetime) -> list:
    done, rows = [], []
    try:
        for path in stale:
            os.unlink(path)
            done.append(f"removed stale {path.relative_to(trees.target).as_posix()}")
        for item in items:
            if item.kind == "record":
                rows.append((trees.ref, item.shown, digest(item.data)))
            elif item.kind in ("copy", "pair-new"):
                done += write_new(trees, item, done)
                if item.record:  # copied, or the same bytes found there
                    rows.append((trees.ref, item.shown, digest(item.data)))
            else:
                done += write_pair(trees, item)
        done += record(trees, rows, now)
    except Stop as exc:  # the files copied so far are recorded, so a later merge can tell main-only changes
        with contextlib.suppress(Stop, OSError):
            done += record(trees, rows, now)
        raise Stop(exc.code, exc.reason, done)
    except OSError as exc:
        with contextlib.suppress(Stop, OSError):
            done += record(trees, rows, now)
        raise Stop(FAIL, f"{exc} ({type(exc).__name__}); the file that failed is left as it was, run the same "
                         f"apply again", done)
    return done


# --- command line ----------------------------------------------------------------------------------------
USAGE_TEXT = "usage: records_move.py <check|apply> <worktree>"


def run(command: str, target: Path, now: datetime) -> tuple:
    trees = Trees(target)
    if not trees.source.is_dir() and not trees.source.is_symlink():
        return OK, [f"nothing to move: no {trees.records}/ in the worktree"]
    inside(trees.wt, trees.source)
    if trees.source.is_symlink():
        raise Stop(CONFIG, f"{trees.records}: a link; records are moved only as plain files")
    code, _ = git(trees.main, "check-ignore", "-q", "--no-index", "--", f"{trees.records}/")
    if code == 1:
        code, ignored = git(trees.wt, "ls-files", "--others", "--ignored", "--exclude-standard", "--", trees.records)
        if code != 0 or ignored:
            first = ignored.splitlines()[0] if ignored else f"git ls-files exited {code}"
            raise Stop(CONFIG, f"{trees.records}/ is not ignored as a whole in the main worktree, but {first} is "
                               f"ignored in the worktree; ignore {trees.records}/ itself, or none of it")
        return OK, [f"tracked records root; git merge carries it ({trees.records}/ is not ignored in the main "
                    f"worktree)"]
    if code != 0:
        raise Stop(CONFIG, f"git check-ignore exited {code} for {trees.records}/ in the main worktree")
    code, _ = git(trees.wt, "check-ignore", "-q", "--no-index", "--", f"{trees.records}/")
    if code != 0:
        raise Stop(CONFIG, f"{trees.records}/ is ignored in the main worktree but not ignored in the worktree's branch "
                           f"(git check-ignore exited {code}); bring the ignore rule into the branch first")
    for name, tree in (("worktree", trees.wt), ("main worktree", trees.main)):
        code, files = git(tree, "ls-files", "--", trees.records)
        if code != 0 or files:
            first = files.splitlines()[0] if files else f"git ls-files exited {code}"
            raise Stop(CONFIG, f"{first}: tracked in the {name} although {trees.records}/ is ignored; records "
                               f"under an ignored records_root are not tracked")
    inside(trees.main, trees.tsv)  # where apply records its copies, judged before anything is written
    if command == "apply":
        areas(trees, [])  # configuration stops come before the merged judgement
        merged(trees)
    items, lines, conflicts, stale = make_plan(trees)
    if conflicts:
        raise Stop(CONFLICT, f"{len(conflicts)} conflict(s); nothing written", lines)
    if command == "check":
        return OK, lines
    skips = [ln for ln in lines if ln.startswith("skip ")]
    return OK, skips + apply(trees, items, stale, now)


def main(argv: list | None = None, clock=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2 or args[0] not in ("check", "apply"):
        print(f"records_move: {USAGE_TEXT}", file=sys.stderr)
        return USAGE
    target = Path(args[1]).expanduser()
    if not target.is_dir():
        print(f"records_move: not a folder: {args[1]}", file=sys.stderr)
        return USAGE
    try:
        code, out = run(args[0], target, (clock or datetime.now)())
    except Stop as exc:
        if exc.lines:
            print("\n".join(exc.lines))
        print(f"records_move: {exc.reason}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"records_move: {exc} ({type(exc).__name__})", file=sys.stderr)
        return FAIL
    if out:
        print("\n".join(out))
    return code


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("records_move.py", main) if usage_log else main())
