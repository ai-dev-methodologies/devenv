#!/usr/bin/env python3
"""Dispatch-time check of an order file, and the audit of one records area.

  dispatch_check.py order <order file> [--dry-run] [--home <dir>]
  dispatch_check.py audit <area folder> [--home <dir>]

An order is `<records_root>/<area>/<name>-order.md` in the main worktree (records_root from `rules_layer.py paths`
of the main worktree, `--strict` for records_root). Its labels are the Korean line heads in KO_LABELS and KO_WORDS;
lines inside ``` fences are not read. `order` runs these checks and prints one `order: <reason>` line per failure:

  O1   line 1 is the title; the header, goal, grade reason, ambiguity, role and write list lines appear once each;
       the closure section has at least one `- ` row; the goal line holds the clause mark (`C-`). The name does
       not end with a reserved ending (RESERVED_ENDINGS: those files are verdicts and main notes) and does not
       start with `main-` (MAIN_NOTE_PREFIX: `main-<order>.md` is a main note).
  O2   the area folder `<records_root>/<area>/` is a folder and holds the order directly.
  O3   the ambiguity line has a value.
  O4   the header is `<area label> <area> · <grade label> <①..④> · <stage label> <stage>`, nothing else.
  O5   the role line is `<id> · <model> · <effort>`.
  O6   each closure row is `- C<n> · <kind>: <body> → <expectation>` with a kind of KINDS, numbers unique; run and
       grep0 bodies are one command in one pair of backticks; run expectations follow RUN_EXPECT; grep0 expects
       zero lines, files0 lists backticked paths and expects 0, verdict expects H 0, registry names a file and a row
       head and expects a row count.
  O7   run and grep0 commands: no text outside the backticks, no shell connector token (CONNECTORS), not `cd`, not
       `bash -c`/`sh -c`, a program from PROGRAMS (git with read subcommands only, `-C <dir>` and `--no-pager`
       as its only options, no `--output`), the tree named when the order has a tree line (a row whose path
       arguments all sit under records_root is exempt), `unittest discover` without `-t`, and no `tests.<module>`
       whose module imports a sibling test module. The check stops connectors only: what an allowed program does
       when it runs is not judged.
  O8   grade ① has no judgement rows; implementation at grade ②, ③, ④ has 1, 1, 2 distinct verdict paths; a
       verdict path is `<area>/<name>-verdict.md`, at grade ④ also `<area>/<name>-judge-verdict.md`; a `main-*`
       file is a main note and never a verdict.
  O9   implementation at grade ③ or ④: an inherits line names, by its name alone, an order of the same area that
       passes O9 (no loop), or the prior line names goal verdicts of the area folder itself (a name ending in
       `-goal-verdict.md` or `-goal-verdict.r<N>.md`), each of whose latest file (the largest `.r<N>`, the plain
       file being 1) has line 2 `H 0 · M <n> · L <n>`. A latest file with H above 0 passes only when the round cap
       closed it (policy 4b: the main session closes what is left at the cap): the area holds the main note
       `main-<order>.md` of that verdict's order, and the round ledger (review_rounds.py) holds that file's bytes
       under its key with at least as many rounds as the cap.
  O10  the write list follows the grammar (fragments split by `;`, an optional tree head, items split by ` · `:
       a backticked path with an optional memo, a branch with its action, a new worktree) and lists the return
       file `<area>/<name>-return.md` in an engine repository fragment (or as an absolute path).
  O11  an order under improve_root needs the project layer file, and git ignoring both it and the order
       (improve_layer_ok). A records_root outside improve_root (tracked records) skips this.
  O12  a closed marker `<improve_root>/state/dispatch-seal/<name>.closed` of an order in this area needs a
       registry row whose first cell is `<name>` or `<name>-order`.

Repository: the Agent gate runs the check in the calling repository's toplevel, so the order's main worktree
(`git rev-parse --git-common-dir`) must be the current folder's. An order of another repository, or a current
folder outside git, fails (exit 6) before the checks are read: a decoy order elsewhere would hold none of this
repository's records. With `--dry-run` this is one `order: note:` line and does not fail.

`--dry-run` gives the same verdict and writes nothing; this version writes nothing either way (the seal is a
later step). `audit` lists, for one area folder, the closed orders without a registry row (each a failure) and
the sealed orders not closed yet (shown only).

`--home <dir>` replaces the home whose `.claude/devenv.local.md` is the user layer (tests and replay only).

Exit codes: 0 pass, 2 usage, 3 configuration or file (the order cannot be read, records_root does not resolve),
6 a check failed. Exit 4 is left out: the fixed entry script uses it for "engine not found".
"""
from __future__ import annotations

import hashlib
import importlib.util
import re
import shlex
import subprocess
import sys
from pathlib import Path, PurePosixPath

SCRIPTS = Path(__file__).resolve().parent
EXIT_USAGE, EXIT_CONFIG, EXIT_FAIL = 2, 3, 6
ORDER_SUFFIX, RETURN_SUFFIX = "-order.md", "-return.md"
RESERVED_ENDINGS = ("-judge", "-goal", "-main")  # verdict and main-note names, never an order name
MAIN_NOTE_PREFIX = "main-"  # `main-<order>.md`: the main session's notes, never a verdict nor an order
GOAL_VERDICT = re.compile(r"(.+)-goal-verdict(?:\.r[1-9][0-9]*)?\.md")  # a goal review verdict, group 1 its order
SEAL_PARTS = ("state", "dispatch-seal")  # under improve_root: `<name>.json` seals, `<name>.closed` markers
REGISTRY = "_registry.md"
LAYER_FILE = (".claude", "devenv.local.md")
GRADES = "①②③④"
VERDICTS_NEEDED = {"②": 1, "③": 1, "④": 2}
CONNECTORS = ("&&", "||", ";", "|", ">", ">>", "<")
GIT_READ = ("status", "diff", "log", "show", "rev-parse", "ls-files", "ls-tree", "check-ignore")
UV_VALUE_OPTIONS = ("--directory", "--project", "--with", "--python", "-p", "--with-requirements",
                    "--with-editable", "--env-file", "--extra", "--group", "--package", "--index", "--default-index",
                    "--index-url", "--extra-index-url")
PROGRAMS = ("test", "grep", "python", "git")  # and `uv run` before one of them
SIBLING_IMPORT = re.compile(r"^\s*(?:import|from)\s+test_\w+", re.M)
# The Korean line heads and words of the order format (one line each: tests/test_docs.py LEGACY_INPUT_LINES).
KO_LABELS = {"title": "# 발주:", "header": "영역:", "goal": "목표:", "grade_reason": "등급 사유:", "ambiguity": "등급 애매:", "role": "역할:", "write_list": "쓰기 목록:", "tree": "작업 트리:", "prior": "선행:", "inherits": "이어받음:", "closure": "## 종결 조건", "grade": "등급:", "stage": "단계:", "clause": "조항: C-"}
KO_WORDS = {"stages": ("탐색", "계획", "구현", "검증", "운영"), "implementation": "구현", "judged": "판단", "lines": "줄", "rows": "행", "new": "새로 생김", "commit": "커밋", "merge": "합치기", "count": "개", "branch": "브랜치", "inside": "안", "engine_repo": "엔진 저장소 안"}
REQUIRED = ("title", "header", "goal", "grade_reason", "ambiguity", "role", "write_list", "closure")
KINDS = ("run", "files0", "grep0", "verdict", "registry", KO_WORDS["judged"])
ROW = re.compile(r"^- C(\d+) · (" + "|".join(map(re.escape, KINDS)) + r"): (.+) → (.+)$")
ONE_COMMAND = re.compile(r"`([^`]+)`")
RUN_EXPECT = re.compile(r"^(?:exit \d+|OK|OK · Ran >= \d+|\d+" + KO_WORDS["lines"] + r"|\d+|`[^`]+`)$")
ROLE = re.compile(r"^([^·\s]+) · ([^·\s]+) · ([^·\s]+)$")
COUNT_LINE = re.compile(r"^H (\d+) · M \d+ · L \d+\s*$")
TREE_HEAD = re.compile(r"^\((?:worktree `([^`]+)` " + re.escape(KO_WORDS["inside"]) + "|("
                       + re.escape(KO_WORDS["engine_repo"]) + r"))\)\s*")
PATH_ITEM = re.compile(r"^`([^`]+)`(?:\([^()`]*\))?$")
ACTION = "(?:{new}|(?:{commit}|{merge}) \\d+{count})".format(
    **{k: re.escape(KO_WORDS[k]) for k in ("new", "commit", "merge", "count")})
BRANCH_ITEM = re.compile("^" + re.escape(KO_WORDS["branch"]) + r" `[^`]+`\(" + ACTION + r"(?: \+ " + ACTION
                         + r")*\)$")
WORKTREE_ITEM = re.compile(r"^worktree `[^`]+`\(" + re.escape(KO_WORDS["new"]) + r"\)$")


class Stop(Exception):
    """A configuration or file error: exit 3 with the reason."""


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_dispatch_check_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def label(key: str) -> str:
    """A label as reasons name it: the line head without its colon."""
    return KO_LABELS[key].rstrip(":")


def git_quiet(top: Path, *args) -> int:
    try:
        return subprocess.run(["git", "-C", str(top), *args], stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=60).returncode
    except (OSError, subprocess.TimeoutExpired):
        return 127


def improve_layer_ok(top, *paths) -> bool:
    """True when `<top>/.claude/devenv.local.md` is a file and git ignores it and every path given (absolute, or
    relative to top). Records of the improve layer are written only where this holds."""
    top = Path(top)
    layer = top.joinpath(*LAYER_FILE)
    if not layer.is_file():
        return False
    return all(git_quiet(top, "check-ignore", "-q", "--", str(p)) == 0 for p in (layer, *paths))


def visible(lines):
    """(index, line) of the lines outside ``` fences."""
    fenced = False
    for n, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced:
            yield n, line


def split_outside(text: str, sep: str) -> list:
    """`text` split on `sep` where it is not inside backticks."""
    parts, cur, inside, i = [], [], False, 0
    while i < len(text):
        if text[i] == "`":
            inside = not inside
        if not inside and text.startswith(sep, i):
            parts.append("".join(cur))
            cur, i = [], i + len(sep)
            continue
        cur.append(text[i])
        i += 1
    return parts + ["".join(cur)]


class Order:
    """One order file read for the checks."""

    def __init__(self, path: Path, home):
        self.path, self.home = path, home
        try:
            self.text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise Stop(f"order: cannot read {path} ({type(exc).__name__})")
        self.lines = self.text.splitlines()
        rules = load_sibling("rules_layer")
        found = rules.describe_paths(path.parent, home, main_worktree=True)
        problem = rules.strict_problem(found, path.parent, key="records_root", main_worktree=True)
        if problem:
            raise Stop(f"order: records_root does not resolve for {path}: {problem}")
        self.top = Path(found["toplevel"]).resolve()
        self.records_rel = found["values"]["records_root"][0]
        self.improve_rel = found["values"]["improve_root"][0]
        self.records = self.top / self.records_rel
        self.improve = self.top / self.improve_rel
        self.name = path.name[:-len(ORDER_SUFFIX)] if path.name.endswith(ORDER_SUFFIX) else None
        self.heads = {}
        for _, line in visible(self.lines):
            for key, head in KO_LABELS.items():
                if key != "closure" and line.startswith(head):
                    self.heads.setdefault(key, []).append(line[len(head):].strip())
        self.rows, self.closure = [], False
        section = False
        for _, line in visible(self.lines):
            if line.startswith("## "):
                section = line.strip() == KO_LABELS["closure"]
                self.closure = self.closure or section
                continue
            if section and line.startswith("- "):
                self.rows.append(line.rstrip())
        self.area = self.grade = self.stage = None

    def value(self, key):
        found = self.heads.get(key, [])
        return found[0] if len(found) == 1 else None


def check_required(o: Order, out: list):
    if o.name is None:
        out.append(f"order: file name must end with {ORDER_SUFFIX}")
    elif o.name.endswith(RESERVED_ENDINGS):
        out.append(f"order: order name {o.name} ends with one of {', '.join(RESERVED_ENDINGS)} (reserved for "
                   f"verdicts and main notes)")
    if o.name is not None and o.name.startswith(MAIN_NOTE_PREFIX):
        out.append(f"order: order name {o.name} starts with {MAIN_NOTE_PREFIX} (reserved for main notes "
                   f"{MAIN_NOTE_PREFIX}<order>.md)")
    if not o.lines or not o.lines[0].startswith(KO_LABELS["title"]):
        out.append(f"order: missing line {label('title')}")
    for key in REQUIRED[1:-1]:
        count = len(o.heads.get(key, []))
        if count == 0:
            out.append(f"order: missing line {label(key)}")
        elif count > 1:
            out.append(f"order: line {label(key)} appears {count} times")
    if not o.closure:
        out.append(f"order: missing line {KO_LABELS['closure']}")
    elif not o.rows:
        out.append(f"order: {KO_LABELS['closure']} has no - C<n> rows")
    goal = o.value("goal")
    if goal is not None and KO_LABELS["clause"] not in goal:
        out.append(f"order: missing line {label('goal')} ({KO_LABELS['clause']})")
    ambiguity = o.value("ambiguity")
    if ambiguity is not None and not ambiguity:
        out.append(f"order: line {label('ambiguity')} is empty")
    role = o.value("role")
    if role is not None and not ROLE.match(role):
        out.append('order: role line must be "<id> · <model> · <effort>"')


def check_header(o: Order, out: list):
    header = o.value("header")
    if header is None:
        return
    parts = header.split(" · ")
    shape = (f'order: header line must be "{KO_LABELS["header"]} <area> · {KO_LABELS["grade"]} <grade> · '
             f'{KO_LABELS["stage"]} <stage>"')
    if len(parts) != 3 or not parts[1].startswith(KO_LABELS["grade"]) or not parts[2].startswith(KO_LABELS["stage"]):
        out.append(shape)
        return
    area, grade = parts[0].strip(), parts[1][len(KO_LABELS["grade"]):].strip()
    stage = parts[2][len(KO_LABELS["stage"]):].strip()
    if grade not in tuple(GRADES):
        out.append(f"order: grade must be one of {GRADES}")
    if stage not in KO_WORDS["stages"]:
        out.append(f"order: stage must be one of {', '.join(KO_WORDS['stages'])}")
    if not load_sibling("records").AREA_RE.fullmatch(area):
        out.append(f"order: area {area!r} is not [a-z][a-z0-9_-]{{0,39}}")
        return
    o.area = o.records / area
    o.grade = grade if grade in tuple(GRADES) else None
    o.stage = stage if stage in KO_WORDS["stages"] else None
    state = o.improve / "state"
    if o.area.resolve() == state.resolve() or state.resolve() in o.area.resolve().parents:
        out.append(f"order: area folder {o.area} is the state folder of improve_root")
    elif not o.area.is_dir():
        out.append(f"order: area folder {o.area} does not exist")
    elif o.path.resolve().parent != o.area.resolve():
        out.append("order: order is not in its area folder")


def tree_of(o: Order):
    """The tree the tree line names (its first backticked text, one path without spaces), '' when the line names
    none, None without the line."""
    line = o.value("tree")
    if line is None:
        return None
    m = re.search(r"`([^`]+)`", line)
    return m.group(1).rstrip("/") if m and not re.search(r"\s", m.group(1)) else ""


def program_problem(tokens: list) -> str | None:
    """Why the command's program is not allowed, or None."""
    if not tokens:
        return "the command is empty"
    if tokens[0] == "cd":
        return "cd is not allowed (the row runs in the toplevel; name the tree in the command)"
    if tokens[0] in ("bash", "sh", "zsh") and "-c" in tokens[1:2]:
        return f"{tokens[0]} -c is not allowed"
    if tokens[0] == "uv":
        if tokens[1:2] != ["run"]:
            return f"uv {tokens[1] if len(tokens) > 1 else ''} is not allowed (only uv run)".replace("  ", " ")
        i = 2
        while i < len(tokens) and tokens[i].startswith("-"):
            i += 2 if tokens[i] in UV_VALUE_OPTIONS else 1
        tokens = tokens[i:]
        if not tokens:
            return "uv run names no program"
    if tokens[0] not in PROGRAMS:
        return f"program {tokens[0]} is not allowed (allowed: {', '.join(PROGRAMS)}, uv run)"
    if tokens[0] == "git":
        i = 1
        while i < len(tokens) and tokens[i].startswith("-"):
            if tokens[i] == "-C" and i + 1 < len(tokens):
                i += 2
            elif tokens[i] == "--no-pager":
                i += 1
            else:
                return f"git option {tokens[i]} is not allowed (only -C <dir> and --no-pager)"
        sub, rest = (tokens[i], tokens[i + 1:]) if i < len(tokens) else ("", [])
        if sub == "branch":
            if rest != ["--show-current"]:
                return "git branch is allowed only as branch --show-current"
        elif sub not in GIT_READ:
            return f"git {sub} is not allowed (read subcommands: {', '.join(GIT_READ)}, branch --show-current)"
        if any(t.startswith("--output") for t in rest):
            return "git --output writes a file"
    if "discover" in tokens and ("-t" in tokens or any(t.startswith("--top-level-directory") for t in tokens)):
        return "unittest discover -t is not allowed"
    return None


def check_command(o: Order, n: str, body: str, tree, out: list):
    m = re.fullmatch(r"`([^`]+)`", body.strip())
    if not m:
        out.append(f"order: C{n}: text outside the backticks (one command in one pair of backticks)")
        return
    try:
        tokens = shlex.split(m.group(1))
    except ValueError as exc:
        out.append(f"order: C{n}: the command does not split like a shell line ({exc})")
        return
    bad = [t for t in tokens if t in CONNECTORS]
    if bad:
        out.append(f"order: C{n}: shell connector {bad[0]} (no shell runs the row; the check stops connectors "
                   f"only)")
    why = program_problem(tokens)
    if why:
        out.append(f"order: C{n}: {why}")
    if tree is not None and tree:
        named = any(t == tree or t.startswith(tree + "/") or t.split("=", 1)[-1] in (tree,)
                    or t.split("=", 1)[-1].startswith(tree + "/") for t in tokens)
        paths = [t for t in tokens if "/" in t or t.endswith(".md")]
        records = PurePosixPath(o.records_rel).as_posix().rstrip("/") + "/"
        if not named and not (paths and all(p.startswith(records) for p in paths)):
            out.append(f"order: C{n}: the command does not name the tree {tree} (the row runs in the toplevel "
                       f"{o.top})")
    base = o.top
    if "--directory" in tokens[:-1]:
        base = o.top / tokens[tokens.index("--directory") + 1]
    for t in tokens:
        mm = re.fullmatch(r"tests\.(test_\w+)(?:\..*)?", t)
        if not mm:
            continue
        module = base / "tests" / f"{mm.group(1)}.py"
        try:
            text = module.read_text(encoding="utf-8") if module.is_file() else ""
        except (OSError, UnicodeDecodeError):
            text = ""
        if SIBLING_IMPORT.search(text):
            out.append(f"order: C{n}: tests.{mm.group(1)} imports a sibling test module; write "
                       f"discover -s tests -p {mm.group(1)}.py")


def verdict_paths(o: Order) -> dict:
    """{'first' | 'judge': absolute path} of the verdict files an order of this grade may name."""
    if o.area is None or o.name is None:
        return {}
    out = {"first": o.area / f"{o.name}-verdict.md"}
    if o.grade == "④":
        out["judge"] = o.area / f"{o.name}-judge-verdict.md"
    return out


def under_top(o: Order, text: str) -> Path:
    p = Path(text).expanduser()
    return p if p.is_absolute() else o.top / p


def check_rows(o: Order, out: list):
    tree = tree_of(o)
    if tree == "":
        out.append(f"order: line {label('tree')} names no path in backticks")
    seen, verdicts, judged = set(), set(), 0
    allowed = verdict_paths(o)
    for row in o.rows:
        m = ROW.match(row)
        if not m:
            out.append(f"order: closure row \"{row[:60]}\" is not \"- C<n> · <kind>: <body> → <expectation>\" "
                       f"(kinds: {', '.join(KINDS)})")
            continue
        n, kind, body, expect = m.group(1), m.group(2), m.group(3).strip(), m.group(4).strip()
        if n in seen:
            out.append(f"order: C{n}: number used twice")
        seen.add(n)
        if kind in ("run", "grep0"):
            check_command(o, n, body, tree, out)
            if kind == "grep0" and expect != "0" + KO_WORDS["lines"]:
                out.append(f"order: C{n}: grep0 expects 0{KO_WORDS['lines']}")
            if kind == "run" and not RUN_EXPECT.match(expect):
                out.append(f"order: C{n}: expectation \"{expect}\" is not one of exit <n>, OK, OK · Ran >= <n>, "
                           f"<n>{KO_WORDS['lines']}, <n>, `<text>`")
        elif kind == "files0":
            if not re.fullmatch(r"(?:`[^`]+`\s*)+", body) or expect != "0":
                out.append(f"order: C{n}: files0 is backticked paths and the expectation 0")
        elif kind == "verdict":
            pm = re.match(r"`([^`]+)`", body)
            if expect != "H 0":
                out.append(f"order: C{n}: verdict expects H 0")
            if not pm:
                out.append(f"order: C{n}: verdict names no path in backticks")
                continue
            path = under_top(o, pm.group(1))
            if path.name.startswith(MAIN_NOTE_PREFIX):
                out.append(f"order: C{n}: {path.name} is a main note ({MAIN_NOTE_PREFIX}*.md), not a verdict")
            elif not any(path.resolve() == p.resolve() for p in allowed.values()):
                shown = " or ".join(str(p.relative_to(o.top)) if o.top in p.parents else str(p)
                                    for p in allowed.values()) or f"<area>/{o.name}-verdict.md"
                out.append(f"order: C{n}: verdict path must be {shown}")
            else:
                verdicts.add(path.resolve())
        elif kind == "registry":
            if len(re.findall(r"`[^`]+`", body)) < 2 or not re.fullmatch(r"\d+" + KO_WORDS["rows"], expect):
                out.append(f"order: C{n}: registry names the file and the row head in backticks and expects "
                           f"<n>{KO_WORDS['rows']}")
        else:
            judged += 1
    if o.grade == "①" and judged:
        out.append(f"order: grade ① takes no {KO_WORDS['judged']} rows, found {judged}")
    if o.stage == KO_WORDS["implementation"] and o.grade in VERDICTS_NEEDED and len(verdicts) < VERDICTS_NEEDED[o.grade]:
        need = VERDICTS_NEEDED[o.grade]
        out.append(f"order: grade {o.grade} implementation needs {need} verdict row{'s' if need > 1 else ''}, found "
                   f"{len(verdicts)}")


def latest(path: Path):
    """The latest file of a verdict family (`x.md`, `x.r2.md`, ...: the largest N, the plain file being 1)."""
    stem = re.sub(r"(?:\.r\d+)?\.md$", "", path.name)
    best, best_n = None, 0
    if path.parent.is_dir():
        for p in path.parent.iterdir():
            m = re.fullmatch(re.escape(stem) + r"(?:\.r(\d+))?\.md", p.name)
            if m and p.is_file() and int(m.group(1) or 1) > best_n:
                best, best_n = p, int(m.group(1) or 1)
    return best


def prior_problem(o: Order, seen: tuple = ()) -> str | None:
    """O9 for this order: None, or the reason."""
    inherits = o.value("inherits")
    if inherits is not None:
        parent = inherits.strip().strip("`").strip()
        if not parent or "/" in parent or parent.startswith(".") or Path(parent).is_absolute():
            return (f"{label('inherits')} {parent}: names an order of the same area by its name alone (`<name>` of "
                    f"`<area>/<name>{ORDER_SUFFIX}`)")
        where = (o.area or o.path.parent) / f"{parent}{ORDER_SUFFIX}"
        chain = seen + (o.name,)
        if parent in chain:
            return f"{label('inherits')} {parent}: the chain loops ({' -> '.join(chain + (parent,))})"
        if not parent or not where.is_file():
            return f"{label('inherits')} {parent}: no order {where}"
        try:
            up = Order(where, o.home)
        except Stop as exc:
            return f"{label('inherits')} {parent}: {exc}"
        up.area = o.area
        why = prior_problem(up, chain)
        return f"{label('inherits')} {parent}: {why}" if why else None
    found = [p for p in re.findall(r"`([^`]+)`", o.value("prior") or "")
             if GOAL_VERDICT.fullmatch(Path(p).name) and not Path(p).name.startswith(MAIN_NOTE_PREFIX)]
    if not found:
        return f"no goal review verdict in {label('prior')}"
    for text in found:
        path = under_top(o, text)
        if o.area is None or path.parent.resolve() != o.area.resolve():
            return f"{text} is not in the area folder {o.area if o.area is not None else '(no area)'}"
        last = latest(path)
        if last is None:
            return f"{text} does not exist"
        try:
            lines = last.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            return f"{last} cannot be read ({type(exc).__name__})"
        m = COUNT_LINE.match(lines[1]) if len(lines) > 1 else None
        shown = last.relative_to(o.top) if o.top in last.parents else last
        if m is None:
            return f'{shown} line 2 is not "H n · M n · L n"'
        if m.group(1) != "0":
            why = cap_problem(o, last)
            if why:
                return f"{shown} line 2 says H {m.group(1)} (not closed at the round cap: {why})"
    return None


def cap_problem(o: Order, last: Path) -> str | None:
    """None when the round cap closed the goal verdict `last` (H above 0): the area holds `main-<order>.md` of its
    order, and the round ledger holds `last`'s bytes under its key with at least as many rounds as the cap."""
    note = o.area / f"{MAIN_NOTE_PREFIX}{GOAL_VERDICT.fullmatch(last.name).group(1)}.md"
    if not note.is_file():
        return f"no main note {note.name} in the area"
    rr = load_sibling("review_rounds")
    key = rr.key_of(last)
    try:
        top, state = rr.state_location(o.path.parent, o.home)
        rows = [r for r in rr.read_rows(state / rr.LEDGER_NAME, top) if r[0] == key]
        cap, _ = rr.rounds_cap(*rr.layer_files(o.path.parent, o.home))
        digest = hashlib.sha256(last.read_bytes()).hexdigest()
    except Exception as exc:  # review_rounds.Stop or an OS error: a ledger that cannot be read closes nothing
        return f"the round ledger cannot be read ({type(exc).__name__}: {exc})"
    if not any(r[5] == digest for r in rows):
        return f"{last.name} is not recorded under key {key} in the round ledger"
    if len(rows) < cap:
        return f"the round ledger holds {len(rows)} of {cap} rounds of {key}"
    return None


def check_prior(o: Order, out: list):
    if o.stage != KO_WORDS["implementation"] or o.grade not in ("③", "④"):
        return
    why = prior_problem(o)
    if why:
        out.append(f"order: {why}")


def check_write_list(o: Order, out: list):
    line = o.value("write_list")
    if line is None:
        return
    found = False
    ret = (o.area / f"{o.name}{RETURN_SUFFIX}") if o.area is not None and o.name else None
    for fragment in split_outside(line, ";"):
        fragment = fragment.strip()
        head = TREE_HEAD.match(fragment)
        tree = head.group(1) if head else None
        if head:
            fragment = fragment[head.end():]
        for item in (x.strip() for x in split_outside(fragment, " · ")):
            path = PATH_ITEM.match(item)
            if not (path or BRANCH_ITEM.match(item) or WORKTREE_ITEM.match(item)):
                out.append(f"order: write list item \"{item[:60]}\" is outside the grammar")
                continue
            if path and ret is not None:
                p = Path(path.group(1)).expanduser()
                if (p.is_absolute() and p.resolve() == ret.resolve()) or \
                        (not p.is_absolute() and tree is None and (o.top / p).resolve() == ret.resolve()):
                    found = True
    if ret is not None and not found:
        out.append(f"order: write list lacks the return file {ret.relative_to(o.top) if o.top in ret.parents else ret}")


def check_layer(o: Order, out: list):
    improve = o.improve.resolve()
    order = o.path.resolve()
    if improve not in order.parents:
        return
    layer = o.top.joinpath(*LAYER_FILE)
    for path in (layer, order):
        if not improve_layer_ok(o.top, path):
            out.append(f"order: improve layer is not ignored here ({path}); do not write records, tell the user")
            return


def registry_heads(area: Path) -> set:
    """The first cells of the area registry's rows (backticks dropped)."""
    try:
        text = (area / REGISTRY).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return set()
    heads = set()
    for line in text.splitlines():
        if line.startswith("|"):
            cells = line.strip().strip("|").split("|")
            heads.add(cells[0].strip().strip("`").strip())
    return heads


def closed_without_row(seal: Path, area: Path) -> list:
    """Names of the orders of `area` with a closed marker in `seal` and no registry row."""
    if not seal.is_dir():
        return []
    heads = registry_heads(area)
    names = sorted(p.name[:-len(".closed")] for p in seal.iterdir() if p.name.endswith(".closed"))
    return [n for n in names if (area / f"{n}{ORDER_SUFFIX}").is_file()
            and n not in heads and f"{n}-order" not in heads]


def check_registry(o: Order, out: list):
    if o.area is None or not o.area.is_dir():
        return
    for name in closed_without_row(o.improve.joinpath(*SEAL_PARTS), o.area):
        out.append(f"order: {name} closed without a registry row; write it first")


def check_order(path: Path, home) -> list:
    o = Order(path, home)
    out = []
    check_required(o, out)
    check_header(o, out)
    check_rows(o, out)
    check_prior(o, out)
    check_write_list(o, out)
    check_layer(o, out)
    check_registry(o, out)
    return list(dict.fromkeys(out)), o


def common_dir(folder: Path):
    """The git common folder (shared by a main worktree and its linked worktrees) of `folder`, or None."""
    try:
        proc = subprocess.run(["git", "-C", str(folder), "rev-parse", "--git-common-dir"], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = proc.stdout.strip()
    return (Path(folder) / out).resolve() if proc.returncode == 0 and out else None


def repository_problem(o: Order, cwd: Path) -> str | None:
    """Why the order is not one of the current folder's repository, or None."""
    here = common_dir(cwd)
    if here is None:
        return (f"the current folder is not in a git repository ({cwd}); the check runs from the toplevel of the "
                f"repository that dispatches the order")
    if common_dir(o.path.parent) != here:
        return (f"the order is in another repository ({o.top}) than the current folder ({cwd}); an order is checked "
                f"from its own repository")
    return None


def audit(folder: Path, home) -> tuple:
    rules = load_sibling("rules_layer")
    found = rules.describe_paths(folder, home, main_worktree=True)
    problem = rules.strict_problem(found, folder, key="records_root", main_worktree=True)
    if problem:
        raise Stop(f"audit: records_root does not resolve for {folder}: {problem}")
    top = Path(found["toplevel"]).resolve()
    records = (top / found["values"]["records_root"][0]).resolve()
    if folder.resolve().parent != records:
        return EXIT_USAGE, [f"audit: {folder} is not an area folder under records_root ({records})"]
    seal = top / found["values"]["improve_root"][0]
    seal = seal.joinpath(*SEAL_PARTS)
    lines = [f"audit: {n} closed without a registry row; write it first" for n in closed_without_row(seal, folder)]
    failed = len(lines)
    if seal.is_dir():
        for p in sorted(seal.iterdir()):
            name = p.name[:-len(".json")]
            if p.name.endswith(".json") and (folder / f"{name}{ORDER_SUFFIX}").is_file() \
                    and not (seal / f"{name}.closed").exists():
                lines.append(f"audit: open order {name} (sealed, not closed)")
    lines.append(f"audit: FAIL {failed}" if failed else "audit: PASS")
    return (EXIT_FAIL if failed else 0), lines


USAGE = ("usage: dispatch_check.py order <order file> [--dry-run] [--home <dir>]\n"
         "       dispatch_check.py audit <area folder> [--home <dir>]")


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    home, rest, dry = None, [], False
    i = 0
    while i < len(args):
        if args[i] == "--home" and i + 1 < len(args):
            home, i = Path(args[i + 1]), i + 2
            continue
        if args[i] == "--dry-run":
            dry = True
        elif args[i].startswith("-"):
            print(f"dispatch_check: unknown option {args[i]}\n{USAGE}", file=sys.stderr)
            return EXIT_USAGE
        else:
            rest.append(args[i])
        i += 1
    if len(rest) != 2 or rest[0] not in ("order", "audit") or (dry and rest[0] != "order"):
        print(USAGE, file=sys.stderr)
        return EXIT_USAGE
    target = Path(rest[1]).expanduser()
    target = target if target.is_absolute() else Path.cwd() / target
    try:
        if rest[0] == "audit":
            if not target.is_dir():
                print(f"audit: not a folder: {target}", file=sys.stderr)
                return EXIT_USAGE
            code, lines = audit(target, home)
            print("\n".join(lines))
            return code
        failures, o = check_order(target, home)
    except Stop as exc:
        print(str(exc))
        return EXIT_CONFIG
    elsewhere = repository_problem(o, Path.cwd())
    if elsewhere and dry:
        print(f"order: note: {elsewhere} (without --dry-run this fails)")
    elif elsewhere:
        failures.insert(0, f"order: {elsewhere}")
    if failures:
        print("\n".join(failures))
        return EXIT_FAIL
    print(f"order: PASS {o.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
