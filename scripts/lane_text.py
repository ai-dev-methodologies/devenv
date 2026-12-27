"""Texts a subagent wrote (return files, saved returns, verdicts, memos): their list, the test for one, its stand-ins.

hook_read.py notes each `.md` or `.txt` file a subagent's Write or Edit may change (note) and puts one sentence before
the refusal of such a file (refusal). hook_bash.py asks whether the file the main thread opened is one (lane_file) and
replaces what came back: a whole open by a digest that carries the line numbers of the file (digest), a part by its
first lines up to the limit (part). A command that opens such a text among other words (names_lane_file) keeps the
start and the end of its output, and the numbers of the lines between (joined). A hook that cannot load this module, or
that gets an exception from it, answers as it did before the module was there; `OutOfTime` (hook_read.py, a
BaseException) is never caught here.

The list: `<state folder>/lane-files/<YYYY-MM-DD>.txt` (UTC), one JSON string per line, the path with every link
resolved. A folder or a day file that is a link is not used, and under a state folder that is itself a link nothing is
written or removed. The list is that of KEEP_DAYS days, today among them: the first note of a day removes the files of
the days before them, and the file of a day to come is neither read nor removed. A Write the harness refuses, or the
user declines, after the hook passed it is noted too: its cost is a digest where the whole text would have come, and the
digest names the way to the text.

Lines are counted by the newline only, as `sed -n` counts them (str.splitlines also breaks at \\f and \\x85). A limit
counts what the main thread gets: the notice, the newlines, and NUMBER_WIDTH characters per line for the number the
harness puts before each line of a Read. A digest is made of the text the tool returned; of the file, only the blank
lines at its start are read again, for a `cat`, whose output comes without them (dropped_lines).

A digest saves room and is no gate. It does not read what a line means: not whether a finding is closed, a row failed or
a table holds a finding. It picks lines by how they start (places) and keeps two promises: the lines it shows and the
lines its last row names (not_shown) are together every text line of the file, none of them twice; and a row is its line
as it is, or says how many characters it leaves out (cut). Which lines it picks, and what lies in a cut, is no promise;
a failure is caught by the closing check of an order, which runs the rows again. The commands and the words in a digest,
a part and a refusal hold the path as the call gave it (shell_word), never the resolved one.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import stat
import subprocess
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

LANE_FILES = "lane-files"  # folder under the state folder; hook_read.HOOK_STATE_FOLDERS guards it
RETURNS = "returns"  # hook_return.RETURNS: the saved returns
KEEP_DAYS = 14
DAY_NAME = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})\.txt")
SUFFIXES = (".md", ".txt")
# A verdict's name, in lower case: the first, or the second with a lane of cross_verify.LANES (verdict_name).
VERDICT_NAME = re.compile(r".*-verdict.*\.md", re.S)
RUNNER_NAME = re.compile(r".+-xv-([a-z]+)-[0-9]+\.md", re.S)
# Texts the main thread follows as instructions or resumes from: it needs all of them, whoever wrote them.
NEVER_NAMES = ("claude.md", "claude.local.md", "agents.md", "memory.md", "skill.md")
REQUIREMENTS = re.compile(r"requirements.*\.txt")
NEVER_FOLDERS = (".claude", ".devenv-handoff")  # the second: devenv_state.PLACE_PARTS
GIT_SECONDS = 2
FULL_SECONDS = 3600  # as hook_read.REPORT_TURN_SECONDS: an older full-text marker counts as none
SESSION_NAME = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
SMALL = (10, 1000)  # lines, characters: within every limit (rules_layer.LANE_FLOORS), so nothing more is asked
NUMBER_WIDTH = 7
CAT_BYTES = 28000  # the harness cuts a Bash output near 30,000 bytes, so a `cat` of a larger text gives no digest
END_LINES, END_BYTES = 60, 1 << 16
LINE_STEP = 4000  # characters per step through one line over the limit by itself: at four bytes each under bash_bytes
START_BYTES = 4096  # of a file, read for the blank lines at its start
# A shell output that opens such a text among other commands: shortened over JOINED_CHARS characters, to at most
# JOINED_ROOM. No layer key: when a project wants other values, move both to rules_layer.LANE_LIMITS.
JOINED_CHARS, JOINED_ROOM = 4000, 3000
# Read from the command's own letters, no shell is parsed: a name that is read nowhere costs no line (joined).
# The look-behind starts a match at the start of a run only: the same matches, without the quadratic retries.
NAME = re.compile(r"(?<![\w./~@+-])[\w./~@+-]*[\w-]\.(?:md|txt)\b")
CD = re.compile(r"(?:^|[;&(\n])[ \t]*cd[ \t]+(\"[^\"\n]*\"|'[^'\n]*'|[^\s;&|()<>\"']+)")
INTERPRETER = re.compile(r"""(?:^|[\s;&|()"'`=/])(?:python[\d.]*|uv)(?=[\s"'`;&|)<>]|$)""")
NAMES, FOLDERS = 8, 3

# How a line starts, the one thing a digest picks lines by. LEAD: the number and the marks (list, brace, bracket, table,
# bold) before a head.
LEAD = r"(?:\d+[.)])?[\W_]*"
GRADE = re.compile(LEAD + r"([HML])(?=\d|[\s\],:|\u00b7])")  # H1, [H], {H, H |
ROW = re.compile(LEAD + r"C\d+\b")  # a closing row
HEADING = re.compile(r"#{1,6}\s")
WIDTHS = (400, 300, 200, 130)  # of a row: the widest at which every picked line fits, else the last



def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_{name}", Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def state_folder(root) -> Path:
    return Path(root) if root is not None else load_sibling("devenv_state").default_root()


# --- the list ------------------------------------------------------------------------------------------
def resolved(path, cwd) -> str:
    """`path` (relative to `cwd`) with every link resolved."""
    return os.path.realpath(os.path.join(cwd, path) if isinstance(cwd, str) else path)


def own_folder(folder: Path) -> bool:
    """True when `folder` is there and is a folder itself, not a link to one."""
    try:
        return stat.S_ISDIR(os.lstat(folder).st_mode)
    except OSError:
        return False


def day_files(folder: Path) -> list:
    """[(date, path)] of the regular files (no links) of `folder` named like a day."""
    found = []
    for name in os.listdir(folder):
        m = DAY_NAME.fullmatch(name)
        try:
            if m and stat.S_ISREG(os.lstat(folder / name).st_mode):
                found.append((date.fromisoformat(m.group(1)), folder / name))
        except (OSError, ValueError):  # removed by another hook just now; 2026-02-30 is no day
            pass
    return found


def open_flags(flags) -> int:
    return flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)


def note(path, cwd, root) -> None:
    """Add the file a subagent's Write or Edit is about to change to today's list, when it is a `.md` or `.txt`."""
    real = resolved(path, cwd)
    if not real.lower().endswith(SUFFIXES):
        return
    state = state_folder(root)
    if os.path.islink(state):  # what lies behind it may be somebody else's
        return
    folder = state / LANE_FILES
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not own_folder(folder):
        return
    today = datetime.now(timezone.utc).date()
    day = folder / f"{today.isoformat()}.txt"
    new = not os.path.lexists(day)
    if not new and not stat.S_ISREG(os.lstat(day).st_mode):
        return
    fd = os.open(day, open_flags(os.O_RDWR | os.O_APPEND | os.O_CREAT), 0o600)
    try:
        broken = os.lseek(fd, 0, os.SEEK_END) and (os.lseek(fd, -1, os.SEEK_END), os.read(fd, 1))[1] != b"\n"
        line = ("\n" if broken else "") + json.dumps(real) + "\n"
        os.write(fd, line.encode("ascii"))  # one call: lines of hooks that run at once stay whole
    finally:
        os.close(fd)
    if new:
        for found, old in day_files(folder):
            if found < first_day(today):
                old.unlink(missing_ok=True)


def first_day(today) -> date:
    """The first of the KEEP_DAYS days that end with `today`."""
    return today - timedelta(days=KEEP_DAYS - 1)


def listed(real, root) -> bool:
    """True when `real` is in the list of the last KEEP_DAYS days."""
    folder = state_folder(root) / LANE_FILES
    if not own_folder(folder):
        return False
    today = datetime.now(timezone.utc).date()
    line = b"\n" + json.dumps(real).encode("ascii") + b"\n"
    for found, day in day_files(folder):
        if first_day(today) <= found <= today:
            with os.fdopen(os.open(day, open_flags(os.O_RDONLY)), "rb") as fh:
                if line in b"\n" + fh.read():
                    return True
    return False


# --- is it one -----------------------------------------------------------------------------------------
def tracked(real) -> bool:
    """False when git does not track the file, or when no folder above it holds a `.git`. One git call; anything but
    git's own "no such file in the index" (exit 1) counts as tracked, so the text comes whole."""
    folder = here = os.path.dirname(real)
    while not os.path.lexists(os.path.join(here, ".git")):
        if os.path.dirname(here) == here:
            return False
        here = os.path.dirname(here)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    try:
        return subprocess.run(["git", "--literal-pathspecs", "-C", folder, "ls-files", "--error-unmatch", "--",
                               os.path.basename(real)], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=GIT_SECONDS).returncode != 1
    except (OSError, subprocess.SubprocessError):
        return True


def followed(path) -> bool:
    """True for the name or a folder of a text the main thread follows (NEVER_NAMES, NEVER_FOLDERS)."""
    parts = path.lower().split(os.sep)
    return parts[-1] in NEVER_NAMES or bool(REQUIREMENTS.fullmatch(parts[-1])) or any(p in NEVER_FOLDERS for p in parts)


def verdict_name(name) -> bool:
    """True for the file name of a verdict: `-verdict` in a `.md`, or a lane's verdict of the cross-verify runner."""
    runner = RUNNER_NAME.fullmatch(name.lower())
    return bool(VERDICT_NAME.fullmatch(name.lower())
                or runner and runner.group(1) in load_sibling("cross_verify").LANES)


def lane_file(path, cwd, root):
    """The real path of `path` when it is a text a subagent wrote, else None: a saved return, a verdict by its name
    (verdict_name), or a file of the list; never one git tracks, or one the main thread follows by the path given or by
    the real one (followed). The folder of the saved returns lies in `.claude`, so a path in it is not asked that."""
    real = resolved(path, cwd)
    if not os.path.isfile(real):
        return None
    given = os.path.normpath(os.path.join(cwd, path) if isinstance(cwd, str) else path)
    returns = state_folder(root) / RETURNS
    saved, named = os.path.realpath(returns) + os.sep, os.path.abspath(returns) + os.sep
    if not given.startswith((saved, named)) and followed(given):
        return None
    if not real.startswith(saved) and (followed(real) or not verdict_name(os.path.basename(real))
                                       and not listed(real, root)):
        return None
    return None if tracked(real) else real


def opened(data):
    """(path as the call gives it, whole) of the one file a Read or a Bash `cat <file>` opened, or None for any other
    call. A `~` at the start of a `cat`'s path is left for the caller to expand."""
    given = data.get("tool_input")
    if not isinstance(given, dict):
        return None
    if data.get("tool_name") == "Read":
        path = given.get("file_path")
        whole = given.get("offset") is None and given.get("limit") is None
    else:
        command, whole = given.get("command"), True
        try:
            words = shlex.split(command) if isinstance(command, str) else []
        except ValueError:  # an open quote
            words = []
        path = words[1] if len(words) == 2 and words[0] == "cat" else None
    return (path, whole) if isinstance(path, str) and path else None


def shell_word(path) -> str:
    """`path` as one word of a shell command; the `~` or `~name` it starts with stays outside the quotes."""
    home, slash, rest = path.partition("/")
    if slash and re.fullmatch(r"~[\w.-]*", home):
        return home + slash + (shlex.quote(rest) if rest else "")
    return shlex.quote(path)


def dropped_lines(real, text) -> str:
    """The blank lines at the start of the file `real` that `text`, the output of a `cat` of it, came without: the
    harness drops them, and the digest names the file's own line numbers. Raises ValueError when the first START_BYTES
    bytes hold no other line, OSError when the file cannot be read."""
    with open(real, "rb") as fh:
        lines = fh.read(START_BYTES).decode("utf-8", "replace").split("\n")
    in_file, came = (next((n for n, line in enumerate(rows) if line.strip()), None)
                     for rows in (lines, text.split("\n")))
    if in_file is None or came is None or came > in_file:
        raise ValueError("the lines before the text cannot be counted")
    return "".join(line + "\n" for line in lines[:in_file - came])


def full_turn(root, session) -> bool:
    """True while the user's request for a whole text (hook_prompt.py's marker) is less than FULL_SECONDS old."""
    if not isinstance(session, str) or not SESSION_NAME.fullmatch(session):
        return False
    try:
        at = json.loads(load_sibling("devenv_state").regular_text(
            state_folder(root) / "report-turn" / f"{session}.full.json")).get("at")
    except (OSError, ValueError, AttributeError, RecursionError):
        return False
    return isinstance(at, (int, float)) and not isinstance(at, bool) and 0 <= time.time() - at < FULL_SECONDS


# --- a command that opens one among other words ---------------------------------------------------------
def names_lane_file(command, cwd, root) -> bool:
    """True when one of the first NAMES `.md` or `.txt` words of `command` is a text a subagent wrote (lane_file), read
    from `cwd` or from one of the first FOLDERS `cd` folders written in it. False for a command that runs `python` or
    `uv`: the engine's runners and tests are called so, and a failed row in their middle must not be left out."""
    if not isinstance(command, str) or INTERPRETER.search(command):
        return False
    folders = [""] + [os.path.expanduser(word.strip("\"'")) for word in CD.findall(command)[:FOLDERS]]
    names = [os.path.expanduser(name) for name in list(dict.fromkeys(NAME.findall(command)))[:NAMES]]
    paths = dict.fromkeys(os.path.join(folder, name) for name in names for folder in folders)
    return any(lane_file(path, cwd, root) for path in paths)  # a relative one is read from `cwd`


def joined(text, path, read_lines) -> str:
    """The start and the end of the output `text` (over JOINED_CHARS characters) within JOINED_ROOM: two thirds of the
    room to whole lines from the start, the rest to whole lines from the end; the first line of a side that does not fit
    is cut to it. The promise: the lines shown and the lines the notice names are every line of `text`, none twice.
    `path` holds the full output, `text` first, so its line numbers are those of `text`; one Read of it takes up to
    `read_lines` lines. A count of the session records looks for `[devenv] lines ` and `not shown; full output:`: do not
    change them. Raises ValueError when the notice leaves no room."""
    lines = file_lines(text)
    count = len(lines)

    def notice(first, last, limit):
        return (f"[devenv] lines {first}-{last} of {count} not shown; full output: {path} "
                f"(Read it with offset={first} limit={limit})")

    def side(rows, room):
        taken, used = [], 0
        for line in rows:
            if used + len(line) + 1 > room:
                return taken or [cut(line, room - 1)]
            taken.append(line)
            used += len(line) + 1
        return taken
    room = JOINED_ROOM - len(notice(count, count, count))  # the widest the notice can be
    if room < 300:
        raise ValueError("no room for the start and the end")
    head = side(lines, room * 2 // 3)
    tail = side(reversed(lines[len(head):]), room - room * 2 // 3)[::-1]
    first, last = len(head) + 1, count - len(tail)
    if first <= last:
        rows = head + [notice(first, last, min(last - first + 1, read_lines))] + tail
    else:
        rows = head + tail + [f"[devenv] {count} lines, cut where marked; full output: {path}"]
    return "\n".join(rows)


# --- the digest ----------------------------------------------------------------------------------------
def file_lines(text) -> list:
    """The lines of `text` as `sed -n` counts them; the end of the last line opens no line."""
    lines = text.split("\n")
    return lines[:-1] if lines[-1] == "" else lines


def size(rows) -> int:
    """The characters the main thread gets for `rows`: the newlines and the harness's own line numbers included."""
    return sum(len(row) + 1 + NUMBER_WIDTH for row in rows)


def cut(line, width) -> str:
    """`line` when it has at most `width` characters, else its first and its last half of them, and between the two how
    many characters are left out."""
    if len(line) <= width:
        return line

    def mark(count):
        return f" \u2026 [{count} characters] \u2026 "
    room = width - len(mark(len(line)))
    front, back = room // 2, room - room // 2
    return line[:front] + mark(len(line) - room) + line[-back:]


def places(lines, full, labels) -> tuple:
    """(the numbers of the lines that get a place, in the order they get it, those that fill the room left over): the
    first three text lines and the last two, the lines that start with one of `labels`, the severity heads (GRADE), H
    before M before L, the `C<n>` rows (ROW) from the last one back, the headings; then the line after each heading.
    `full` are the numbers of the text lines."""
    starts = {no: lines[no - 1].strip() for no in full}
    grades = {no: m.group(1) for no, m in ((no, GRADE.match(start)) for no, start in starts.items()) if m}
    headings = [no for no in full if HEADING.match(starts[no])]
    order = full[:3] + full[-2:] + [no for label in labels for no in full if starts[no].startswith(label)]
    order += [no for k in "HML" for no in full if grades.get(no) == k]
    order += [no for no in reversed(full) if ROW.match(starts[no])] + headings
    after = dict(zip(full, full[1:]))
    return list(dict.fromkeys(order)), [after[no] for no in headings if no in after]


def not_shown(full, shown) -> str:
    """The last row of a digest: every text line (`full`) that is not in `shown`. A range holds no shown line; the blank
    lines between two of its lines are in it."""
    ranges, going = [], False
    for no in full:
        if no in shown:
            going = False
        elif going:
            ranges[-1][1] = no
        else:
            ranges.append([no, no])
            going = True
    if not ranges:
        return "not shown: no line"
    named = ", ".join(f"{first}" if first == last else f"{first}-{last}" for first, last in ranges)
    return f"not shown: lines {named} (picked by how a line starts, not by what it says)"


def digest(path, text, limits) -> str:
    """The digest of a whole text, within `lane_file_lines` lines and `lane_file_chars` characters: two notices, the
    picked lines (places) in the order of the text, and not_shown's row. A line that finds no room is passed over, the
    next one may still fit. `path` is the one the call gave. Raises ValueError when the limits leave no room for the
    notices and the last row. A count of the session records looks for `[devenv] lane file` at the start: do not change
    it."""
    lines, most, chars = file_lines(text), limits["lane_file_lines"], limits["lane_file_chars"]
    full = [no for no, line in enumerate(lines, 1) if line.strip()]
    structure = load_sibling("review_rounds").KO_STRUCTURE
    order, fill = places(lines, full, [structure[k] for k in ("pick", "cause", "option")])
    example = next((no for no in full if no > 2 and GRADE.match(lines[no - 1].strip())), (full or [1])[0])
    top = [f"[devenv] lane file: {len(lines)} lines, {len(text)} characters. This is a digest, not the whole file: "
           '"line 17" is line 17 of the file, the number to its left is not.',
           f"[devenv] a part: Read with offset and limit, up to {limits['lane_range_lines']} lines or "
           f"{limits['lane_range_chars']:,} characters \u00b7 one line whole: sed -n '{example}p' {shell_word(path)}"]

    def row(no, width):
        return f"line {no}: {cut(lines[no - 1], width)}"

    def fitting(wanted, width):
        shown, used = set(), size(top)
        for no in dict.fromkeys(wanted):
            if len(top) + len(shown) + 2 > most:
                break
            more = used + size([row(no, width)])
            if more < chars and more + size([not_shown(full, shown | {no})]) <= chars:
                shown.add(no)
                used = more
        return shown
    width = next((w for w in WIDTHS if len(fitting(order, w)) == len(order)), WIDTHS[-1])
    shown = fitting(order + fill, width)
    rows = top + [row(no, width) for no in sorted(shown)] + [not_shown(full, shown)]
    if len(rows) > most or size(rows) > chars:
        raise ValueError("no room for a digest")
    return "\n".join(rows)


# --- a part --------------------------------------------------------------------------------------------
def part(path, text, start, total, limits) -> str:
    """The first lines of a part that is over the limit, up to the limit, and where the next one starts. `path` is the
    one the call gave, `start` the file's number of the part's first line, `total` the number of the file's lines."""
    lines, most = file_lines(text), limits["lane_range_chars"]

    def cut_at(count):
        return f"[devenv] cut at the limit of one part; next: offset={start + count}"
    kept = []
    for line in lines[:limits["lane_range_lines"] - 1]:
        if size(kept + [line, cut_at(len(kept) + 1)]) > most:
            break
        kept.append(line)
    if kept:
        return "\n".join(kept + [cut_at(len(kept))])

    def way(shown):
        after = f"; after the line's end, offset={start + 1}" if start < total else ""
        return (f"[devenv] line {start} is longer than one part; next: sed -n '{start}p' {shell_word(path)} | "
                f"cut -c {shown + 1}-{shown + LINE_STEP}, then add {LINE_STEP} to both numbers{after}")
    shown = most - size(["", way(most)])
    if shown < 1:
        raise ValueError("no room for a part")
    return lines[0][:shown] + "\n" + way(shown)


# --- the refusal of a whole open -----------------------------------------------------------------------
def refusal(path, real, nlines, nbytes, limits, read_lines) -> str:
    """The sentence hook_read.py puts first when it refuses to open a lane file whole: the way to its digest, or, for a
    text a `cat` would cut, to its outline and its end. It holds the engine's words, the path as the call gave it and
    numbers only; no part it names is over `read_lines` lines, the limit of one Read."""
    path, chars = shlex.quote(path), limits["lane_range_chars"]
    lines = min(limits["lane_range_lines"], read_lines)
    if nbytes <= CAT_BYTES:
        return f"A subagent wrote this file: cat {path} gives its digest with line numbers."
    with open(real, "rb") as fh:
        fh.seek(max(0, nbytes - END_BYTES))
        tail = file_lines(fh.read(END_BYTES).decode("utf-8", "replace"))
    count = used = 0
    for line in reversed(tail[-min(END_LINES, lines):]):
        used += len(line) + 1
        if used > chars:
            break
        count += 1
    end = f"Read with offset={nlines - count + 1} limit={count}" if count else f"tail -c {chars} {path}"
    return (f"A subagent wrote this file ({nlines} lines). Its outline: grep -nE '^(#|- C[0-9]|[-{{[ ]*H[] 0-9,])' "
            f"{path} | cut -c1-160 \u00b7 its end: {end} \u00b7 any other part: up to {lines} lines or {chars:,} "
            "characters.")
