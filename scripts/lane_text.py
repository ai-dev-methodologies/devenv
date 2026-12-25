"""Texts a subagent wrote (return files, saved returns, verdicts, memos): their list, the test for one, its digest.

hook_read.py notes each `.md` or `.txt` file a subagent's Write or Edit may change (note) and puts one sentence before
the refusal of such a file (refusal). hook_bash.py asks whether the file the main thread opened is one (lane_file) and
replaces what came back: a whole open by a digest that carries the line numbers of the file (digest), a part by its
first lines up to the limit (part). A hook that cannot load this module, or that gets an exception from it, answers as
it did before the module was there; `OutOfTime` (hook_read.py, a BaseException) is never caught here.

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

A digest saves room and is no gate: a verdict in a shape it does not read is not read further, the digest says that it
may be incomplete and names the lines (incomplete). The commands and the words in a digest, a part and a refusal hold
the path as the call gave it (shell_word), never the resolved one.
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
# A verdict's name, in lower case. The second is `<stem>-xv-<lane>-<n>.md` of cross_verify.py; its `confirm` and `stage`
# files are named alike and are no lane's verdict.
VERDICT_NAME = re.compile(r".*-verdict.*\.md|.+-xv-(?!confirm-|stage-)[a-z]+-[0-9]+\.md", re.S)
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

# The words of a line worth showing, in English and in Korean (input data). Conclusion lines come before the others.
CONCLUSION = re.compile(r"(?i)conclusion|verdict:")
CONCLUSION_KO = re.compile("결론|판정:")  # Korean input literals: conclusion, verdict
KEY_WORDS = re.compile(r"(?i)user decision|scope change|remaining|key decision and why|order wrong or better way|"
                       r"\(unverified\)|(?-i:FAIL)")
KEY_WORDS_KO = re.compile("사용자 결정|범위 변경|남은 범위|주요 결정과 이유|더 나은 길|확인하지 못")  # the same words
END_WORDS = re.compile(r"\W*(?:Key decision and why|Order wrong or better way)\b")
END_WORDS_KO = re.compile(r"\W*(?:주요 결정과 이유|더 나은 길)")  # Korean input literals: a text's two closing lines
# What follows a finding's head when it is an earlier round's, now closed: `H1 closed`, `H2, H3 (the gap): closed.`
SAME_ROW = r"(?:[\s,\u00b7]*[HML]\d+)*"
CLOSED_WORDS = re.compile(r"(?i)" + SAME_ROW + r"(?:\W*|[^:]{0,80}:\s*)(?:is |now )*"
                          r"closed(?=\s*(?:$|[^\w\s]|(?:in|by|for|as)\b))")
CLOSED_WORDS_KO = re.compile(SAME_ROW + r"(?:\W*(?:닫힘|닫혔)|[^:]{0,80}:\s*(?:닫힘(?!\s*\w)|닫혔))")  # the same word
EARLIER = re.compile(r"(?i)\s*(?:confirmation\b|\(round \d+\))(?!.{0,160}not closed)")  # `H1 (round 1): ...`
# The heading of the findings, when a verdict has one: a head under another heading only talks about a finding.
FINDINGS_HEAD = re.compile(r"(?i)#{1,6}\s+(?:\d+[.)]\s*)?findings(?=\s*(?:$|[(:\u00b7]))")
FINDINGS_HEAD_KO = re.compile(r"#{1,6}\s+(?:\d+[.)]\s*)?지적(?=\s*(?:$|[(:\u00b7]))")  # Korean input literal: findings
HEADING = re.compile(r"(#{1,6})\s")
FIX_WORDS = re.compile(r"(?i)\bfix(?:\([^)]*\))?:")
FIX_WORDS_KO = re.compile(r"고침(?:\([^)]*\))?:")  # Korean input literal: fix
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=\S)")
EVIDENCE = re.compile(r"\b(?:regress|class|origin|quote):")
EVIDENCE_CHARS = 60
C_ROW = re.compile(r"- (?:\*\*)?C\d+\b")
ITEM = re.compile(r"#{1,6}\s|(?:[-*+]|\d+[.)])\s")  # a line that starts something of its own
RESULT = re.compile(r"\bexit(?: code)?[ :=]*\d+|\bfailed \d+|FAIL\w*|\bPASS\b")
# `ran 657 failed 0` counts no failure: a number after the word is its count, else the one before it.
BAD_RESULT = re.compile(r"FAIL|\bexit(?: code)?[ :=]*-?[1-9]\d*|(?<![\w.-])rc[ :=]*-?[1-9]\d*|\bfailed[ :=]+[1-9]\d*|"
                        r"\b[1-9]\d* (?:tests? |files? )?failed\b(?![ :=]+\d)")
# A finding's head: list, heading or bold marks, then `{H,` `{H1,` `{[H new]`, or `[H]` `[H1]` `[H new]`, or `H1`, or
# `H` and a middle dot.
FINDING = re.compile(r"(?:(?:[-*>+]|(?P<level>#{1,6})|\d+[.)])\s+)*(?:\*\*|`)?"
                     r"(?:\{\s*\[?(?P<a>[HML])\d*(?=[\s,\]:])|\[(?P<b>[HML])\d*(?=[\s\]])|"
                     r"(?P<c>[HML])(?:\d+(?![\w~-])|(?=\s\u00b7\s(?![HML]\b))))")
TAG = re.compile(r"[\s*]*\[([^\]]*)\]")
# What a verdict may hold that the digest does not read (incomplete): fenced text, a table row with a finding's head,
# and a head whose line speaks of the finding's state.
FENCE = re.compile(r"\s*(?:```|~~~)")
SEVERITY_CELL = re.compile(r"[\s*`\[]*[HML]\d*[\s*`\]]*")
STATE_WORDS = re.compile(r"(?i)\bclosed\b|\bstill open\b")  # `not closed` too
STATE_WORDS_KO = re.compile("닫힘")  # Korean input literal: closed
DIGEST_WIDTHS = (300, 200, 130)
EARLIER_WIDTHS = (300, 200, 130, 90)  # of a `- C<n>` row a later run of the same number has replaced
FINDING_WIDTHS = ((400, 250), (400, 160), (400, 110), (250, 110))  # (H, M and L)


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


def lane_file(path, cwd, root):
    """The real path of `path` when it is a text a subagent wrote, else None: a saved return, a verdict by its name
    (VERDICT_NAME), or a file of the list; never one git tracks, or one the main thread follows by the path given or by
    the real one (followed). The folder of the saved returns lies in `.claude`, so a path in it is not asked that."""
    real = resolved(path, cwd)
    if not os.path.isfile(real):
        return None
    given = os.path.normpath(os.path.join(cwd, path) if isinstance(cwd, str) else path)
    returns = state_folder(root) / RETURNS
    saved, named = os.path.realpath(returns) + os.sep, os.path.abspath(returns) + os.sep
    if not given.startswith((saved, named)) and followed(given):
        return None
    if not real.startswith(saved) and (followed(real) or not VERDICT_NAME.fullmatch(os.path.basename(real).lower())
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


# --- the digest ----------------------------------------------------------------------------------------
def file_lines(text) -> list:
    """The lines of `text` as `sed -n` counts them; the end of the last line opens no line."""
    lines = text.split("\n")
    return lines[:-1] if lines[-1] == "" else lines


def size(rows) -> int:
    """The characters the main thread gets for `rows`: the newlines and the harness's own line numbers included."""
    return sum(len(row) + 1 + NUMBER_WIDTH for row in rows)


def shorten(text, width, pieces=()) -> str:
    """`text` in at most `width` characters: its front, then each (start, end) of `pieces` the front does not reach,
    joined by ` … `."""
    if len(text) <= width:
        return text
    kept = []
    for start, end in sorted(pieces):
        if kept and start <= kept[-1][1]:
            kept[-1] = (kept[-1][0], max(end, kept[-1][1]))
        else:
            kept.append((start, end))
    while True:
        room = max(1, width - 1 - sum(end - start + 3 for start, end in kept))
        out = [(start, end) for start, end in kept if end > room]
        if out == kept:
            break
        kept = out
    front = text[:min(room, kept[0][0]) if kept else room].rstrip()
    parts = [front] * bool(front) + [text[start:end].strip() for start, end in kept]
    return " \u2026 ".join(parts) + ("" if kept and kept[-1][1] >= len(text) else "\u2026")


def last_sentence(text) -> int:
    """Where the last sentence of `text` starts (0 when it is one sentence)."""
    return max((m.end() for m in SENTENCE.finditer(text)), default=0)


def closing_row(text, width) -> str:
    """A `- C<n>` row with its front and its result kept: cut from the front alone it would show the command and hide
    what came of it. The result is an exit code or a count after the last arrow, else after the first one, else the last
    of the row; without any, what follows the last arrow, or the last sentence. The failures come before all of these
    (the first always, the others as far as they fit); the last result and the end of the row are kept too, as far as
    they fit."""
    if len(text) <= width:
        return text
    results = [m.span() for m in RESULT.finditer(text)]
    room, pieces = width * 7 // 10, []
    for bad in BAD_RESULT.finditer(text):  # first: a row that shows a later success alone would hide them
        if pieces and bad.end() <= pieces[-1][1]:
            continue
        near = [end for start, end in results if bad.start() <= start and end <= bad.start() + 45]
        failure = (max(0, bad.start() - 10), max([bad.end(), *near]))
        failure = failure if failure[1] - failure[0] <= width * 7 // 20 else bad.span()
        if pieces and failure[1] - failure[0] + 3 > room:
            break
        pieces.append(failure)
        room -= failure[1] - failure[0] + 3
    most = max(1, room - 3)
    arrows = [at for at in (text.rfind("\u2192"), text.find("\u2192")) if at >= 0 and text[at + 1:].strip()]
    tail = arrows[0] if arrows else min(last_sentence(text), len(text) - most)
    after = [[end for start, end in results if at <= start and end <= at + 2 * most] for at in arrows]
    found = [(max(at, ends[-1] - most), ends[-1]) for at, ends in zip(arrows, after) if ends]
    if len(text) - tail <= most:
        found.insert(1 if found and not after[0] else 0, (tail, len(text)))
    found += [(max(0, results[-1][1] - most), results[-1][1])] if results else [(tail, tail + most // 2)]
    found += [(max(0, results[-1][0] - 9), results[-1][1])] if results else []
    for start, end in found + [(len(text) - 30, len(text))]:
        held = [(s, e) for s, e in pieces if start <= s and e <= end]  # already kept, inside this one: counted once
        more = end - start + 3 - sum(e - s + 3 for s, e in held)
        if more <= room and not any(s <= start and end <= e for s, e in pieces):
            pieces = [p for p in pieces if p not in held] + [(start, end)]
            room -= more
    return shorten(text, width, pieces)


def key_row(text, width) -> str:
    """A line shown for a word in it: its front, and the word with what follows when the front does not reach it."""
    found = [m.start() for m in (r.search(text) for r in (CONCLUSION, CONCLUSION_KO, KEY_WORDS, KEY_WORDS_KO)) if m]
    at = min(found, default=0)
    return shorten(text, width, [(at, min(len(text), at + width // 2))] if at > width // 2 else ())


def is_closed(text, end) -> bool:
    """True when what follows a finding's head (at `end`) says it is closed: the finding is an earlier round's."""
    tag = TAG.match(text, end)
    if tag:
        if re.fullmatch(r"(?i)(?:[HML]\d*\s+)?closed", tag.group(1).strip()):
            return True
        end = tag.end()
    return bool(CLOSED_WORDS.match(text, end) or CLOSED_WORDS_KO.match(text, end) or EARLIER.match(text, end))


def finding_lines(lines) -> set:
    """The numbers of the lines a finding may start on: from line 3 on, and in a verdict that has a heading for its
    findings, only those under it (to the next heading of its level) and those before the first heading."""
    levels = {no: len(m.group(1)) for no, m in ((n, HEADING.match(line)) for n, line in enumerate(lines, 1)) if m}
    own = [no for no in levels if FINDINGS_HEAD.match(lines[no - 1]) or FINDINGS_HEAD_KO.match(lines[no - 1])]
    if not own:
        return set(range(3, len(lines) + 1))
    out = set(range(3, min(levels)))
    for no in own:
        out.update(range(no, min((n for n in levels if n > no and levels[n] <= levels[no]), default=len(lines) + 1)))
    return out


def findings(lines) -> list:
    """[(severity, first line, last line)] of the open findings of a verdict, in file order. A finding runs to the line
    before the next head, heading or closing line; its empty last lines are left out."""
    allowed = finding_lines(lines)
    heads = [(no, FINDING.match(line)) for no, line in enumerate(lines, 1) if no in allowed]
    heads = [(no, m) for no, m in heads if m]
    out = []
    for i, (no, m) in enumerate(heads):
        if is_closed(lines[no - 1], m.end()):
            continue
        stop = heads[i + 1][0] if i + 1 < len(heads) else len(lines) + 1
        out.append((m.group("a") or m.group("b") or m.group("c"), no, finding_end(lines, no, m, stop)))
    return out


def finding_end(lines, no, m, stop) -> int:
    """The number of the last line of the finding whose head `m` is on line `no`; `stop` is the line of the next one."""
    level, last = len(m.group("level") or "######"), no
    if m.group("a") and re.search(r"\}\s*(?:\([^()]*\))?\s*$", lines[no - 1]):  # `{H, ...} (read)`: all of it
        return no
    for n in range(no + 1, stop):
        line = lines[n - 1]
        heading = HEADING.match(line)
        if heading and len(heading.group(1)) <= level or END_WORDS.match(line) or END_WORDS_KO.match(line):
            break
        if line.strip():
            last = n
    return last


def incomplete(path, lines, count) -> list:
    """The row that says a verdict holds what the digest does not read, as a list of one, else []: a table row with a
    finding's head (SEVERITY_CELL), a fence (FENCE), counts (`count`, the pattern of a verdict's second line) that stand
    twice or on line 3, 4 or 5, or a finding's head whose line speaks of its state (STATE_WORDS). The lines it names run
    from the first head of a finding, open or not, to the end of the last one, and to the end of the text when counts
    come after that; all lines when there is no head. A text is a verdict here by its name or by its counts."""
    counts = [no for no, line in enumerate(lines, 1) if count.fullmatch(line.strip())]
    twice, late = len(counts) > 1, bool(counts) and 2 < counts[0] < 6
    if not (twice or late or counts == [2] or VERDICT_NAME.fullmatch(os.path.basename(path).lower())):
        return []
    heads = [(no, m) for no, m in ((n, FINDING.match(line)) for n, line in enumerate(lines, 1)) if m and no > 2]
    rows = [no for no, line in enumerate(lines, 1) if line.lstrip().startswith("|")
            and any(FINDING.match(cell.strip()) or SEVERITY_CELL.fullmatch(cell) for cell in line.split("|"))]
    if not (twice or late or rows or any(FENCE.match(line) for line in lines)
            or any(STATE_WORDS.search(lines[no - 1]) or STATE_WORDS_KO.search(lines[no - 1]) for no, _ in heads)):
        return []
    marks = [no for no, _ in heads] + rows
    end = max((no for no, line in enumerate(lines, 1) if line.strip()), default=1)
    first, last = min(marks, default=1), max(marks, default=end)
    if heads and heads[-1][0] == last:
        last = finding_end(lines, *heads[-1], len(lines) + 1)
    if twice and counts[-1] > last:  # what a later verdict found is in no shape known here
        last = end
    return [f"digest may be incomplete (a table, fenced text, or more than one verdict): read lines {first}-{last}"]


def finding_row(lines, first, last, width) -> str:
    """One finding in one line: its front, the sentence of its fix, and its evidence field."""
    rows = [line.strip() for line in lines[first - 1:last]]
    text = " ".join(row for row in rows if row)
    if len(text) <= width:
        return text
    field = EVIDENCE.search(text)
    fix = FIX_WORDS_KO.search(text) or FIX_WORDS.search(text)
    if fix:
        start = fix.start()
        after = SENTENCE.search(text, fix.end() + 1)
        end = after.start() if after else len(text)
    else:  # no such word: the last sentence of the first paragraph, without the evidence that closes it
        end = len(" ".join(rows[:rows.index("")] if "" in rows else rows))
        if field and width // 2 < field.start() < end:
            end = field.start()
        body = text[:end].rstrip()
        mark = re.search(r"\([^()]*\)$", body)  # `(read)` closes the sentence and is none itself
        end = len(body[:mark.start()].rstrip()) if mark else len(body)
        start = last_sentence(text[:end])
    if field and start < field.start() < end:
        end = field.start()
    pieces = [(start, min(end, start + width * 2 // 5))] if start else []
    if field and width > EVIDENCE_CHARS * 2:
        pieces.append((field.start(), min(len(text), field.start() + EVIDENCE_CHARS)))
    return shorten(text, width, pieces)


def where(first, last, sep="-") -> str:
    return f"{first}" if first == last else f"{first}{sep}{last}"


def head_rows(path, lines, text, first, last, limits) -> list:
    """The two notices a digest starts with. A count of the session records looks for the first one's
    `[devenv] lane file`: do not change it."""
    return [f"[devenv] lane file: {len(lines)} lines, {len(text)} characters. This is a digest, not the whole file: "
            '"line 17" is line 17 of the file, the number to its left is not.',
            f"[devenv] one line whole: sed -n '{where(first, last, ',')}p' {shell_word(path)} \u00b7 a part: Read "
            f"with offset and limit, up to {limits['lane_range_lines']} lines or {limits['lane_range_chars']:,} "
            "characters"]


def fits(rows, limits) -> bool:
    return len(rows) <= limits["lane_file_lines"] and size(rows) <= limits["lane_file_chars"]


def counts_text(pairs) -> str:
    return ", ".join(f"{k} {n}" for k, n in pairs)


def digest(path, text, limits) -> str:
    """The digest of a whole text, within `lane_file_lines` lines and `lane_file_chars` characters; `path` is the one
    the call gave. Raises ValueError when the limits leave no room for it."""
    lines = file_lines(text)
    rounds = load_sibling("review_rounds")
    m = rounds.COUNT_RE.fullmatch(lines[1].strip()) if len(lines) > 1 else None
    found = findings(lines) if m else []
    differ = []
    for i, k in enumerate("HML", 1):
        seen = sum(f[0] == k for f in found)
        if m and int(m.group(i)) != seen:
            differ.append((k, int(m.group(i)), seen))
    counted, seen = counts_text((k, c) for k, c, _ in differ), counts_text((k, s) for k, _, s in differ)
    mismatch = [f"counted {counted}, found {seen}: read the lines 3-{len(lines)}"] if differ else []
    doubt = incomplete(path, lines, rounds.COUNT_RE)
    if found:
        rows = verdict_rows(path, lines, text, found, mismatch, doubt, limits)
    else:  # a structure verdict's pick, cause and options are its conclusion
        labels = [rounds.KO_STRUCTURE[k] for k in ("pick", "cause", "option")] if m else []
        rows = other_rows(path, lines, text, labels, mismatch, doubt, limits)
    if not fits(rows, limits):
        raise ValueError("no room for a digest")
    return "\n".join(rows)


def verdict_rows(path, lines, text, found, mismatch, doubt, limits) -> list:
    """The rows of a verdict: its first two lines and the next one, then a row per open finding, H before M before L,
    and `doubt` last."""
    found = sorted(found, key=lambda f: "HML".index(f[0]))  # stable: file order inside a severity
    top = head_rows(path, lines, text, found[0][1], found[0][2], limits)
    third = next(no for no, line in enumerate(lines, 1) if no > 2 and line.strip())
    top += [f"line {no}: {key_row(lines[no - 1].strip(), 200)}" for no in (1, 2, third) if lines[no - 1].strip()
            and not any(first <= no <= last for _, first, last in found)] + mismatch
    for wide, narrow in FINDING_WIDTHS:
        rows = [f"line {where(first, last)}: {finding_row(lines, first, last, wide if k == 'H' else narrow)}"
                for k, first, last in found]
        if fits(top + rows + doubt, limits):
            return top + rows + doubt
    out = top
    for keep in range(len(rows) - 1, -1, -1):
        left = found[keep:]
        counts = [(k, sum(f[0] == k for f in left)) for k in "HML"]
        out = top + rows[:keep] + [f"not shown: {counts_text(c for c in counts if c[1])} "
                                   f"(lines {min(f[1] for f in left)}-{max(f[2] for f in left)})"] + doubt
        if fits(out, limits):
            break
    return out


def failed_rows(lines) -> dict:
    """{line number: the number of its `- C<n>` row} of the lines that hold a failure (BAD_RESULT) in such a row or in
    the lines that belong to it: the ones right under it, up to a blank line or a line that starts something of its own
    (ITEM, a closing line), and indented ones."""
    out, row, blank = {}, 0, False
    for no, line in enumerate(lines, 1):
        if not line.strip():
            blank = True
            continue
        if C_ROW.match(line):
            row = no
        elif line[0] not in " \t" and (blank or ITEM.match(line) or END_WORDS.match(line) or END_WORDS_KO.match(line)):
            row = 0
        blank = False
        if row and BAD_RESULT.search(line):
            out[no] = row
    return out


def other_rows(path, lines, text, labels, mismatch, doubt, limits) -> list:
    """The rows of a text that is no verdict: first the places of its first three text lines, its last two and its
    `- C<n>` rows, those with a failure (failed_rows) before the others and each number's rows in the last block that
    has it, which is the newest run, before the earlier ones; then, as far as there is room, conclusion lines (`labels`
    start one too), other key lines and headings. A row names the failures that found no room; `doubt` comes last."""
    full = [no for no, line in enumerate(lines, 1) if line.strip()]
    closing = dict.fromkeys(no for no in full if C_ROW.match(lines[no - 1]))  # these are dicts: asked per line below
    last = {}  # number -> the rows of its last block of closing rows with no other text line between them
    for i, no in enumerate(full):
        if no in closing:
            block = i if not i or full[i - 1] not in closing else block
            rows = last.get(C_ROW.match(lines[no - 1]).group(), (block, []))
            last[C_ROW.match(lines[no - 1]).group()] = (block, (rows[1] if rows[0] == block else []) + [no])
    newest = dict.fromkeys(sorted(no for _, rows in last.values() for no in rows))
    after = [n for no, n in zip(full, full[1:]) if no in newest and BAD_RESULT.search(lines[no - 1])]
    bad = failed_rows(lines)
    failures = [no for of_newest in (True, False) for pair in bad.items() if (pair[1] in newest) == of_newest
                for no in pair]  # each with the row it belongs to
    core = dict.fromkeys([*full[:3], *full[-2:], *(no for no in failures if bad.get(no, no) in newest), *newest,
                          *after])
    earlier = dict.fromkeys(no for no in [*failures, *reversed(closing)] if no not in core)
    key = [no for label in labels for no in full if lines[no - 1].startswith(label)]
    key += [no for r in ((CONCLUSION, CONCLUSION_KO), (KEY_WORDS, KEY_WORDS_KO)) for no in full
            if r[0].search(lines[no - 1]) or r[1].search(lines[no - 1])]
    key = [no for no in dict.fromkeys(key) if no not in core and no not in earlier]
    headings = [no for no in full if HEADING.match(lines[no - 1])]
    first = (full or [1])[0]
    top = head_rows(path, lines, text, first, first, limits) + mismatch

    def rows_of(shown, widths):  # widths: (of the lines with a place, of an earlier closing row, of the others)
        rows = [(no, closing_row if no in closing or no in bad else key_row,
                 widths[0 if no in core else 1 if no in earlier else 2]) for no in sorted(shown)]
        rows = [f"line {no}: {cut(lines[no - 1].strip(), width)}" for no, cut, width in rows]
        left = sorted(bad.keys() - set(shown))
        rows += [f"not shown: {len(left)} failed rows (lines {left[0]}-{left[-1]})"] if left else []
        return top + rows + [f"shown {len(shown)} of {len(lines)} lines"] * (len(shown) < len(full)) + doubt
    pairs = [(w, e) for w in DIGEST_WIDTHS for e in EARLIER_WIDTHS if e <= w]
    narrow = DIGEST_WIDTHS[-1]
    rest = [*core, *earlier]
    tries = [(rest + key, (w, e, w)) for w, e in pairs]  # everything; else the others go narrow first
    tries += [(wanted, (w, e, narrow)) for wanted in (rest + key, rest) for w, e in pairs]
    tries += [(core, (w, EARLIER_WIDTHS[-1], narrow)) for w in DIGEST_WIDTHS]
    widths = next((widths for wanted, widths in tries if fits(rows_of(wanted, widths), limits)), tries[-1][1])
    shown = []
    for no in dict.fromkeys(full[:3] + full[-2:] + failures + rest + key + headings):
        if fits(rows_of(shown + [no], widths), limits):
            shown.append(no)
    return rows_of(shown, widths)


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
