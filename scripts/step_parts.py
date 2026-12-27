"""Which part of a step file of the two handoff skills a warning or a failure needs.

handoff_state.py (--resume, --carry) and check_handoff.py print one `read step:` line for each `## ` section their
warnings and failures point at, and the skills read only those ranges:

    read step: <path> offset=<first line> limit=<lines> (<section title>)
    read step: <path> (whole file)

The tables below map the lines the two scripts print to a file and a section title; None says the line explains
itself and no step file is opened. Offsets and limits are counted from the file's headings at run time, so no line
number is written here. A looked-at line with no row, a title that is not in the file, a file that cannot be read and
more than MAX_PARTS sections of one file all give `(whole file)`, which is what the skills read before.

Looked at: the unindented stdout lines that start with `WARNING:`, plus `continue: no (` and `handoff check: exit 1`
on a resume and `[FAIL]` in the checker. A `WARNING:` inside a line and the indented excerpts are not.
"""
from __future__ import annotations

import os
import re

PREFIX = "read step: "
MAX_PARTS = 3  # sections of one file; more than this and the whole file is named
UNKNOWN = object()  # section_of: the line has no row


def _step_file(skill: str, name: str) -> str:
    """The step file next to this script's folder. `..` is folded but links are kept (no resolve()), so the path
    reads as the one the skill's `allowed-tools` Read rule names."""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.normpath(os.path.join(here, "..", "skills", skill, "steps", name))


EXCEPTIONS = _step_file("resume-handoff", "exceptions.md")
FIX = _step_file("handoff", "fix.md")
GATES = _step_file("handoff", "gates.md")

_AFTER_WARNINGS = (EXCEPTIONS, "Step 0 The after-handoff warnings")
_FINDING = (EXCEPTIONS, "Step 1 Finding the file")
_UNRECORDED = (EXCEPTIONS, "Step 5 Unrecorded messages and work")
_BRIEFING = (EXCEPTIONS, "Warnings to include in the briefing")
_LOST = (EXCEPTIONS, "Lost subagent items")
_SIZE = (FIX, "Step 5 size cap and long lines")
_CARRY = (FIX, "Step 5 carry exit 2")
_FAILURES = (FIX, "Step 6 checker failures and warnings")
_TRANSCRIPT = (FIX, "Step 6 transcript-based checks")
_GATE_SECTIONS = (GATES, "Step 5 After Handoff, Before Handoff, Reviews and next-step order")
_READY = (GATES, "Step 6 ready conditions and after the report")

# (pattern matched at the start of a printed line, section or None); the first match counts.
RESUME_ROWS = (
    (r"WARNING: \d+ (user message\(s\)|work item\(s\)) after the last /handoff are not in", _UNRECORDED),
    (r"continue: no \(unrecorded (messages|work) after handoff\)", _UNRECORDED),
    (r"WARNING: after-handoff (messages|work) not checked:", _AFTER_WARNINGS),
    (r"WARNING: after-handoff work: baseline not confirmed", _AFTER_WARNINGS),
    (r"WARNING: ignored argument words:", _FINDING),
    (r"WARNING: newest handoff belongs to another project", _FINDING),
    (r"WARNING: handoff project differs", _FINDING),
    (r"WARNING: (newer handoff skipped|unreadable handoff skipped)", _FINDING),
    (r"continue: no \((project mismatch|handoff folder refused|newer handoff skipped)", _FINDING),
    (r"WARNING: (lost subagent .* has resume-from|… and \d+ more lost subagent\(s\) with resume-from)", _LOST),
    (r"handoff check: exit 1$", _BRIEFING),
    (r"WARNING: (checker (missing|exited)|placeholder check unavailable)", _BRIEFING),
    (r"WARNING: \d+ user message\(s\) before the last /handoff", None),
    (r"WARNING: (handoff is older than 7 days|branch changed|\d+ commits since the handoff)", None),
    (r"WARNING: (long line|read plan (not made|file not written)|long-line file not written)", None),
    (r"WARNING: (old read plan file not removed|handoff file is |handoff line )", None),
    (r"WARNING: (git write-tree failed|recent returns not read|context-budget )", None),
    (r"WARNING: worktree (cache (unreadable|unusable|had|not written)|facts not collected)", None),
    (r"WARNING: (both .+ exist; using|rules file (unreadable|section outside override points))", None),
    (r"WARNING: run log not written", None),
)

CHECK_ROWS = (
    (r"WARNING: handoff (file is |line )", _SIZE),
    (r"\[FAIL\] \d+ (secret-like value|item\(s\) lack what/why/how|Decisions table problem|resume-contract problem)",
     _FAILURES),
    (r"\[FAIL\] \d+ (user message\(s\) after the last /handoff|review run\(s\))", _GATE_SECTIONS),
    (r"\[FAIL\] \d+ work item\(s\) after the last /handoff", _READY),
    (r"\[FAIL\] \d+ user message\(s\) before the last /handoff", None),
    (r"WARNING: (after-handoff (messages|work) not checked:|reviews not checked:)", _TRANSCRIPT),
    (r"WARNING: after-handoff work: baseline not confirmed", _TRANSCRIPT),
    (r"WARNING: run log not written", None),
)


def section_of(rows: tuple, line: str):
    """The row's section for `line` (None: no step file), or UNKNOWN when no row matches."""
    for pattern, part in rows:
        if re.match(pattern, line):
            return part
    return UNKNOWN


def _headings(path: str) -> dict:
    """{title: (offset, limit)} of the `## ` sections of `path`, code fences left out; offset counts from 1."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    if lines[-1] == "":
        lines.pop()
    starts, fenced = [], False
    for n, line in enumerate(lines, 1):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced and line.startswith("## "):
            starts.append((line[3:].strip(), n))
    ends = [n for _, n in starts[1:]] + [len(lines) + 1]
    found: dict = {}
    for (title, start), end in zip(starts, ends):
        found.setdefault(title, (start, end - start))
    return found


def _file_lines(path: str, titles: set) -> list:
    whole = [f"{PREFIX}{path} (whole file)"]
    if None in titles or len(titles) > MAX_PARTS:
        return whole
    try:
        found = _headings(path)
    except (OSError, UnicodeDecodeError):
        return whole
    if not titles <= found.keys():
        return whole
    return [f"{PREFIX}{path} offset={found[title][0]} limit={found[title][1]} ({title})"
            for title in sorted(titles, key=lambda t: found[t][0])]


def _lines(rows: tuple, seen: tuple, unknown_file: str, printed: list, parts: list) -> list:
    wanted: dict = {}  # file -> titles; a None title stands for the whole file
    for line in printed:
        if line.startswith(seen):
            part = section_of(rows, line)
            if part is UNKNOWN:
                parts.append((unknown_file, None))
            elif part:
                parts.append(part)
    for path, title in parts:
        wanted.setdefault(path, set()).add(title)
    return [out for path in (EXCEPTIONS, FIX, GATES) if path in wanted for out in _file_lines(path, wanted[path])]


def resume_lines(printed: list) -> list:
    """The `read step:` lines of a `--resume` run whose stdout lines are `printed`."""
    return _lines(RESUME_ROWS, ("WARNING:", "continue: no (", "handoff check: exit 1"), EXCEPTIONS, printed, [])


def check_lines(printed: list, carry_exit_2: bool = False) -> list:
    """The `read step:` lines of a checker run, or of a `--carry` run (`carry_exit_2`: it wrote nothing)."""
    return _lines(CHECK_ROWS, ("WARNING:", "[FAIL]"), FIX, printed, [_CARRY] if carry_exit_2 else [])
