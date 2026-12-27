#!/usr/bin/env python3
"""Check a /handoff session file: open items, Decisions table, and the resume contract.

Usage: check_handoff.py <session-file> [--git yes|no]

Open items (handoff.md Step 1): every bullet under "What Has NOT Been Tried Yet" and "Decisions Made"
must carry what/why/how, or point at a design file. An item passes when its text (the bullet plus
its indented continuation lines) contains either
  - all three labels  what:  why:  how:   (case-insensitive; the Korean labels in LABELS count too), or
  - a path that looks like a design file (…-design.md / …-plan.md / plans/…).
Items shorter than MIN_ITEM_CHARS are treated as status lines, not work items, and skipped.

Decisions table: when "Decisions Made" holds a table, it has a header row, a separator row, and at least
one data row. Every data row has three filled cells (What | Why | How), none a placeholder. A section with
no table at all passes only when its body is the single sentence NO_DECISIONS, or one line `None`.

Resume contract (what /resume-handoff needs without running anything but handoff_state.py):
  - The head carries `**Toplevel:** <absolute path>` (the project key handoff_state.py printed) and
    `**Continues:** none | <absolute path of an existing previous handoff>`: not this file itself, and
    of the same Toplevel when both files carry one.
  - "Goal (carried)" carries Origin, Goal, Done-when, Constraints and Changes with real values (Constraints
    may be none); Origin starts with an absolute path. When Continues names a file that has the same
    section, only the keys that file carries are compared: Origin is byte-identical to it, and Goal and
    Done-when are byte-identical unless Changes gained an entry. Its Changes and Constraints entries need
    not be carried here: each is here or in the history file (handoff_state.py --carry stores them there);
    a new Changes entry
    carries a quoted user sentence. Both sides are compared with secret-like values replaced by
    REDACTED, so masking a carried token is not a change.
  - Every live item of the Continues file (key: the id in its name, else the whole name) appears in one
    of the live fields here, or among the keys of "Closed (pointers)".
  - "Closed (pointers)", when present, is `- <N> items closed -> <history file> (keys: a, b)`: the file is
    an existing absolute path and each listed key is the second ` · ` column of one of its lines.
  - "Session State", when present, is not empty and carries the five state fields STATE_FIELDS with real
    values, plus the three live fields of LIVE_KEYS. Each live field is "none" or a list of items; every
    item has its field's six keys with non-placeholder values. Subagent and runner names end with
    `(<id>)`, the id of letters, digits and `_ . : -` and not a status word (NOT_IDS). Their `result` is
    an absolute path that is not under .claude/jobs/ or /tmp/claude-* (both are deleted). Scheduled items
    carry `fires-at` instead of `result`.
  - With `--git yes`, a missing "Session State" section fails. With `--git no` (outside git) it is required
    too, with the three live fields; the git fields may be n/a or absent. Without `--git`, a missing
    section is not checked.
  - "Exact Next Step" exists and is neither empty, only placeholder lines, nor one [...] or <...> block.

Secret-like values: a line holding a provider token form of SECRET_PATTERNS fails as
`secret-like value (<kind>) on line <N>; replace it with REDACTED`, unless the line holds EXAMPLE. A
private key is a block: from its BEGIN line to its END line (or the end of the file), an END line with
the base64 lines just above it, or KEY_BODY_MIN_LINES base64 lines of KEY_BODY_MIN_CHARS or more in a
row; it fails as `secret-like value (private key block) on lines <A>-<B>; replace the whole block with
REDACTED`. These failures print first. No printed line carries the value: every other check reads this
file and the Continues file with those forms and every line of a key block replaced by REDACTED.

A file over SIZE_LIMIT_KIB prints one `WARNING: handoff file is <N> KiB (over 24 KiB)` line after the result
block; the exit code is unchanged.
Every run appends one record to the run log (run_log.py next to this file).

Exit 0 = every check passes. Exit 1 = at least one check failed (listed). Exit 2 = usage error, file missing
or unreadable, or an unexpected error (traceback tail on stderr).

A run ends with one `read step: <path> offset=<o> limit=<l> (<title>)` line (or `(whole file)`) for each section of a
step file of the handoff skill that its failures and warnings need, none when they need none (step_parts.py); the
exit code is unchanged.
"""
import importlib.util
import json
import os
import re
import shlex
import sys
import traceback
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

SECTIONS = ("What Has NOT Been Tried Yet", "Decisions Made")  # open designs and decisions; blockers and next-step lines are navigation
LABELS = (("what:", "무엇을"), ("why:", "왜"), ("how:", "어떻게"))  # (English, Korean) pairs, both accepted input
DESIGN_PATH_RE = re.compile(r"(?:[\w./-]*-design\.md|[\w./-]*-plan\.md|\bplans/[\w./-]+)")
MIN_ITEM_CHARS = 40
STATE_FIELDS = ("Branch", "HEAD", "Uncommitted changes", "Unpushed commits", "Lockfile changed")
RETIRED_LIVE_FIELD = "Live background work"
ITEM_KEYS = ("name", "does", "decision", "result", "done-when", "after-return")
SCHEDULED_KEYS = ("name", "does", "decision", "fires-at", "done-when", "after-return")
OPTIONAL_KEYS = ("started", "expected-by")
RESUME_KEY = "resume-from"  # a Live subagents item only; required on the writing side (resume_from_failures)
RESUME_FORM = ("resume-from: <tree absolute path or tree=none> · <return file absolute path or none> · "
               "<remaining steps>")
LIVE_KEYS = {"Live subagents": ITEM_KEYS, "Live runners": ITEM_KEYS, "Live scheduled": SCHEDULED_KEYS}
ID_FIELDS = ("Live subagents", "Live runners")  # their `name` is `<name> (<id>)`
LIVE_FIELDS = tuple(LIVE_KEYS)
NONE_WORDS = ("none", "없음")  # the English and the Korean "none", both accepted input
NO_DECISIONS = "No major decisions made this session."  # byte-identical to the sentence in commands/handoff.md
NO_DECISIONS_WORDS = ("none", "none.")
PLACEHOLDER_WORDS = ("...", "…", "tbd", "todo", "fixme", "placeholder", "n/a")
FIELD_RE = re.compile(r"^[-*]\s+\*\*(.+?):\*\*\s*(.*)$")
ABS_PATH_RE = re.compile(r"^(?:/|~/|[A-Za-z]:[\\/])\S")  # POSIX, ~/, C:\ and C:/ ; /c/ and /mnt/c/ are POSIX
SEPARATOR_RE = re.compile(r"^\|?[\s:|-]*-[\s:|-]*\|?$")
TOPLEVEL_RE = re.compile(r"^\*\*Toplevel:\*\*\s*(.*)$")
CONTINUES_RE = re.compile(r"^\*\*Continues:\*\*\s*(.*)$")
GOAL_SECTION = "Goal (carried)"
GOAL_KEYS = ("Origin", "Goal", "Done-when", "Constraints", "Changes")
GOAL_SAME_KEYS = ("Origin", "Goal", "Done-when")  # carried verbatim unless Changes gained an entry
CONSTRAINT_SPLIT_RE = re.compile(r"\s*;\s+")
CHANGE_SPLIT_RE = re.compile(r"\s*\|\s+")
QUOTE_RE = re.compile(r"\"[^\"]+\"|“[^”]+”|「[^」]+」")
CLOSED_SECTION = "Closed (pointers)"
CLOSED_RE = re.compile(r"^\s*[-*]\s+.*?(?:→|->)\s*(.+?)\s*\(keys:\s*(.*?)\)\s*$")
SIZE_LIMIT_KIB = 24
SECRET_PATTERNS = (  # provider token forms only; the left guard keeps `task-…` and `disk-…` slugs out
    ("GitHub token", re.compile(r"(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{36,}")),
    ("GitHub fine-grained token", re.compile(r"(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{22,}")),
    # a real key tail mixes digits and upper case; a kebab name (`sk-telecom-billing-…`) has neither
    ("sk- API key", re.compile(r"(?<![A-Za-z0-9_-])sk-(?=[A-Za-z0-9_-]*[0-9])(?=[A-Za-z0-9_-]*[A-Z])[A-Za-z0-9_-]{20,}")),
    ("Slack token", re.compile(r"(?<![A-Za-z0-9])xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("AWS access key", re.compile(r"(?<![A-Za-z0-9])AKIA[0-9A-Z]{16}")),
    ("Google API key", re.compile(r"(?<![A-Za-z0-9])AIza[0-9A-Za-z_-]{35}")),
)
SECRET_SKIP_WORD = "EXAMPLE"  # documented sample keys (AWS docs) carry it; it never exempts a private key block
KEY_KIND = "private key block"  # the value of a private key is its body, so the whole block is the secret
KEY_BEGIN_RE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
KEY_END_RE = re.compile(r"-----END [A-Z ]*PRIVATE KEY-----")
KEY_BODY_RE = re.compile(r"^[A-Za-z0-9+/]+={0,2}$")
KEY_BODY_MIN_CHARS = 64
KEY_BODY_MIN_LINES = 3  # a body left behind without its BEGIN and END lines
BODY_PART_RE = re.compile(r"[A-Za-z0-9+/]{40,}={0,2}")  # redact with narrow_keys: a body part after a BEGIN marker
SHORT_PART_RE = re.compile(r"[A-Za-z0-9+/]+={0,2}")  # ... and the short last line right after one, whose other
SHORT_LINE_REST = set(" \t\r\f\v>\"'`,;")  # text may hold only spaces, quote marks and separators (no letter, digit, #)
REDACTED = "REDACTED"  # no brackets: a bracketed value would read as a placeholder
NAME_ID_RE = re.compile(r"\(([^()]*)\)\s*$")
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")
NOT_IDS = ("running", "done", "pending", "none", "tbd", "todo")
NA_WORD = "n/a"  # the value of a git field outside git (--git no)
VOLATILE_PREFIXES = ("/tmp/claude-", "/private/tmp/claude-")  # background task output, cleared with /tmp
DRIVE_RE = re.compile(r"^(?:/mnt)?/([A-Za-z])(?=/|$)")  # /c/... and /mnt/c/... -> c:/...
JOBS_PART = "/.claude/jobs/"
SESSION_RE = re.compile(r"^\*\*Session:\*\*\s*(.*)$")
SESSION_ID = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")  # = run_log.SESSION_ID
RESUME_CALLER = "handoff_state.py"  # a resume checks a file another session wrote: no writing-side checks
AFTER_SECTION = "After Handoff"
QUOTE_PREFIX_CHARS = 40  # a message is recorded when 「 plus its first 40 characters (a shorter one 「whole」) is quoted
QUOTE_MAX_CHARS = 300  # match_quotes: a message up to this long is quoted whole
QUOTE_EDGE_CHARS = 40  # a longer one by an item holding its first QUOTE_HEAD_CHARS and its last this many characters
QUOTE_HEAD_CHARS = QUOTE_MAX_CHARS - QUOTE_EDGE_CHARS - 1  # 259: quote_line shows head, `…`, edge in QUOTE_MAX_CHARS
QUOTE_STRIP_MIN = 40  # a leading quote this long (marks included) is the assistant's output, not the user's text
QUOTE_OWN_MIN = 40  # ... cut only when the user's text after it is this long; a shorter one keeps the whole message
SHOWN_MAX = 5
BEFORE_SECTION = "Before Handoff"
BEFORE_MAX = 5  # the messages right before the last /handoff input that Before Handoff records, plus its arguments
UNRELATED, REFLECTED = "unrelated", "reflected"  # a Before Handoff item ends `→ unrelated` or `→ reflected: <title>`
LEGACY_UNRELATED, LEGACY_REFLECTED = "무관", "반영"  # the Korean markers, still accepted (CHANGELOG 2026.11.10-5)
REVIEWS_SECTION = "Reviews"
REVIEW_WORDS = ("review", "critic", "judge")  # in the last `:` token of a subagent type
REVIEW_TYPES = ("architect", "verifier")  # equal to the last `:` token
WORKFLOW_TYPE = "workflow"  # every Workflow run is a review run
ARGS_RE = re.compile(r"<command-args>(.*?)</command-args>", re.S)
TRANSCRIPT_MAX_BYTES = 512 * 1024 * 1024
TRANSCRIPT_KEYS = ('"user"', '"assistant"', "queued_command")  # only lines holding one are parsed
COMMAND_TAGS = ("<command-", "<bash-", "<local-command-")  # a typed slash, ! or local command, not a message
PLUGIN_NAME = "devenv"  # = the `name` of .claude-plugin/plugin.json (pinned by a test)
# a typed /handoff: the bare name, or the plugin-qualified one; another plugin's `<x>:handoff` is not ours
HANDOFF_COMMANDS = ("<command-name>/handoff</command-name>", f"<command-name>/{PLUGIN_NAME}:handoff</command-name>")
TIME_RE = re.compile(r"T(\d{2}:\d{2}:\d{2})")


def code_slug(text: str) -> str:
    """Lower-case `text` with every run of non-alphanumerics as one `-`, no `-` at either end."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


FAIL_CODES = (  # the closed vocabulary of the run log's fail_codes: constants only, never message text
    ("decisions-table", "contract-toplevel", "contract-continues", "contract-closed", "contract-live-chain", "handoff-folder",
     "contract-goal-missing", "contract-goal-drift", "contract-session-state", "contract-next-step",
     "usage", "unreadable", "internal", "secret:other", "after-handoff", "contract-session",
     "contract-next-step-deps", "before-handoff", "reviews", "after-handoff-work", "contract-accumulated",
     "contract-resume-from")
    + tuple(f"secret:{code_slug(label)}" for label, _ in SECRET_PATTERNS) + (f"secret:{code_slug(KEY_KIND)}",)
    + tuple(f"item-incomplete:{code_slug(title)}" for title in SECTIONS)
)
RUN: dict = {}  # what main() hands to log_run: lines, parts, size, fail; reset at the start of run()


def is_placeholder(text: str) -> bool:
    """True when `text` is an unfilled template value. `none` is a real value, not a placeholder."""
    s = text.strip()
    if not s or set(s) <= set("-—="):
        return True
    if s.lower() in PLACEHOLDER_WORDS:
        return True
    return (s[0], s[-1]) in (("[", "]"), ("<", ">"))


def is_key_body(line: str) -> bool:
    s = line.strip()
    return len(s) >= KEY_BODY_MIN_CHARS and bool(KEY_BODY_RE.match(s))


def key_blocks(lines: "list[str]") -> "list[tuple[int, int]]":
    """(first, last) 0-based line indexes of every private key block, in file order."""
    blocks, i = [], 0
    while i < len(lines):
        if KEY_BEGIN_RE.search(lines[i]):
            end = next((j for j in range(i, len(lines)) if KEY_END_RE.search(lines[j])), None)
            if end is None:  # no END line: the block runs to the last non-empty line of the file
                end = len(lines) - 1
                while end > i and not lines[end].strip():
                    end -= 1
            blocks.append((i, end))
            i = end + 1
            continue
        j = i
        while j < len(lines) and is_key_body(lines[j]):
            j += 1
        if j < len(lines) and KEY_END_RE.search(lines[j]):  # an END line and the body lines just above it
            blocks.append((i, j))
            i = j + 1
        elif j - i >= KEY_BODY_MIN_LINES:
            blocks.append((i, j - 1))
            i = j
        else:
            i = max(j, i + 1)
    return blocks


def redact_key_line(line: str) -> str:
    """A line of a key block as REDACTED, keeping its indentation, the text before BEGIN and after END."""
    begin, end = KEY_BEGIN_RE.search(line), KEY_END_RE.search(line)
    head = line[:begin.start()] if begin else line[:len(line) - len(line.lstrip())]
    return head + REDACTED + (line[end.end():] if end else "")


def body_part(part: str) -> bool:
    """True for a base64 part that can be key body: an upper case letter, a lower case letter and a digit in it."""
    return any(c.isupper() for c in part) and any(c.islower() for c in part) and any(c.isdigit() for c in part)


def narrow_spans(text: str) -> "list[tuple[int, int]]":
    """The (start, end) places the saved-reply rule masks (redact with narrow_keys), found in `text` as it came,
    overlapping places merged, in order: every token form of SECRET_PATTERNS; every BEGIN and END marker alone (the
    other text of its line stays); after the end of the first BEGIN marker, every BODY_PART_RE part that body_part
    takes, and on the line right after a line with such a part, the line's base64 part when it is the only one there
    and the rest of that line holds only SHORT_LINE_REST (a short last body line, bare or behind quote marks; a line
    number, a word in any script or a `#` heading mark keeps the line as it is). Nothing pairs a BEGIN with an END. No place holds a line break. Used by the return gate
    (hook_return.py) only, never by a check here; the module docstring is the usage text, so it stays as it was. Its
    limits: a body written without a BEGIN marker or cut into parts under 40 characters is kept, and a long hash or
    path part after a BEGIN marker may be masked."""
    spans = [m.span() for _, pattern in SECRET_PATTERNS for m in pattern.finditer(text)]
    spans += [m.span() for marker in (KEY_BEGIN_RE, KEY_END_RE) for m in marker.finditer(text)]
    first = KEY_BEGIN_RE.search(text)
    start, after_body = (first.end() if first else len(text)), False
    while start < len(text):
        end = text.find("\n", start)
        end = len(text) if end < 0 else end
        found = [m.span() for m in BODY_PART_RE.finditer(text, start, end) if body_part(m.group())]
        if found:
            spans += found
        elif after_body:
            parts = [m.span() for m in SHORT_PART_RE.finditer(text, start, end)]
            if len(parts) == 1 and set(text[start:parts[0][0]] + text[parts[0][1]:end]) <= SHORT_LINE_REST:
                spans += parts
        after_body, start = bool(found), end + 1
    merged = []
    for begin, end in sorted(spans):
        if merged and begin < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((begin, end))
    return merged


def redact(text: str, *, narrow_keys: bool = False) -> str:
    """`text` with every secret-like value, and every line of a private key block, replaced by REDACTED. With
    `narrow_keys` (the return gate's saved replies) only the places of narrow_spans are replaced; the line ends and
    the line count never change."""
    if narrow_keys:
        out, last = [], 0
        for begin, end in narrow_spans(text):
            out += [text[last:begin], REDACTED]
            last = end
        return "".join(out) + text[last:]
    lines = text.split("\n")
    for first, last in key_blocks(lines):
        for i in range(first, last + 1):
            lines[i] = redact_key_line(lines[i])
    text = "\n".join(lines)
    for _, pattern in SECRET_PATTERNS:
        text = pattern.sub(REDACTED, text)
    return text


def secret_parts(lines: "list[str]") -> "list[tuple[str, str]]":
    """(kind label, message) per private key block, and per line and kind of token outside a block; a token
    line holding EXAMPLE is skipped. In line order. No value is kept."""
    blocks = key_blocks(lines)
    inside = {i for first, last in blocks for i in range(first, last + 1)}
    found = [(first, KEY_KIND, f"secret-like value ({KEY_KIND}) on lines {first + 1}-{last + 1}; "
                               f"replace the whole block with {REDACTED}") for first, last in blocks]
    found += [(n, kind, f"secret-like value ({kind}) on line {n + 1}; replace it with {REDACTED}")
              for n, line in enumerate(lines) if n not in inside and SECRET_SKIP_WORD not in line
              for kind, pattern in SECRET_PATTERNS if pattern.search(line)]
    return [(kind, msg) for _, kind, msg in sorted(found, key=lambda f: f[0])]


def secret_failures(lines: "list[str]") -> "list[str]":
    """The messages of secret_parts, in the same order."""
    return [msg for _, msg in secret_parts(lines)]


def secret_code(kind: str) -> str:
    code = f"secret:{code_slug(kind)}"
    return code if code in FAIL_CODES else "secret:other"


def is_absolute_path(text: str) -> bool:
    """True for POSIX, ~/ and Windows (C:\\, C:/, /c/, /mnt/c/) absolute paths; a sentence is not a path."""
    return bool(ABS_PATH_RE.match(text.strip()))


def path_key(text: str) -> str:
    """Comparable form of a path: `/` separators, no trailing slash; Windows forms lower-cased as `c:/...`."""
    s = text.strip().replace("\\", "/")
    s = DRIVE_RE.sub(lambda m: f"{m.group(1)}:", s, count=1)
    if len(s) > 1:
        s = s.rstrip("/") or "/"
    if re.match(r"^[A-Za-z]:(?:/|$)", s):
        s = s.lower()
    return s


def clean_path(text: str) -> str:
    """`/` separators with `/./` and repeated slashes collapsed, so a spelled-out path cannot dodge a check."""
    s = text.strip().replace("\\", "/")
    while "/./" in s:
        s = s.replace("/./", "/")
    return re.sub(r"/{2,}", "/", s)


def is_under_jobs(path: str) -> bool:
    """True when `path` has a /.claude/jobs/ part (that folder is deleted by cleanup)."""
    return JOBS_PART in path_key(clean_path(path)) + "/"


def is_volatile(path: str) -> bool:
    """True for background-task output under /tmp/claude-* (cleared with /tmp)."""
    return clean_path(path).startswith(VOLATILE_PREFIXES)


def item_id(name: str) -> "str | None":
    """The id in a `<name> (<id>)` value, or None when there is none or it cannot be an id."""
    m = NAME_ID_RE.search(name)
    value = m.group(1).strip() if m else ""
    if not ID_RE.match(value) or value.lower() in NOT_IDS:
        return None
    return value


def section_body(lines: "list[str]", title: str) -> "str | None":
    """Body of `## <title>`, or None when the section is absent."""
    try:
        start = next(i for i, l in enumerate(lines) if l.strip() == f"## {title}")
    except StopIteration:
        return None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start + 1:end])


def session_fields(body: str) -> "dict[str, tuple[str, list[str]]]":
    """`- **Label:** value` lines of Session State -> label: (inline value, indented continuation lines)."""
    fields, current = {}, None
    for line in body.split("\n"):
        m = FIELD_RE.match(line)
        if m:
            current = m.group(1).strip()
            fields[current] = (m.group(2).strip(), [])
        elif current and (line.startswith((" ", "\t")) or not line.strip()):
            fields[current][1].append(line)
        else:
            current = None
    return fields


def live_items(block: "list[str]") -> "list[dict[str, str]]":
    """Parse `- name: ...` / `  key: value` lines into one dict per item.

    Only a bullet at the first bullet's indentation starts an item. A deeper bullet continues the last key,
    and an unknown `key:` line ends it, so neither creates a fake item nor changes a known value.
    """
    known = set(ITEM_KEYS) | set(SCHEDULED_KEYS) | set(OPTIONAL_KEYS) | {RESUME_KEY}
    items, current, last, indent = [], None, None, None
    for line in block:
        bullet = re.match(r"^(\s*)[-*]\s+(.*)$", line)
        if bullet and indent is None:
            indent = len(bullet.group(1))
        if bullet and len(bullet.group(1)) <= indent:
            current, last = {}, None
            items.append(current)
            rest = bullet.group(2).strip()
        elif bullet:
            if last:
                current[last] = f"{current[last]} {bullet.group(2).strip()}".strip()
            continue
        else:
            rest = line.strip()
        if not rest or current is None:
            continue
        m = re.match(r"^([a-z][a-z-]*):\s*(.*)$", rest)
        if m and m.group(1) in known:
            last = m.group(1)
            current[last] = m.group(2).strip()
        elif m:
            last = None
        elif last:
            current[last] = f"{current[last]} {rest}".strip()
    return items


def live_item_failures(label: str, items: "list[dict[str, str]]") -> "list[str]":
    problems, keys = [], LIVE_KEYS[label]
    for n, item in enumerate(items, 1):
        name = item.get("name", "").strip()
        who = f"{label} item '{name}'" if name and not is_placeholder(name) else f"{label} item #{n}"
        missing = [k for k in keys if k not in item]
        if missing:
            problems.append(f"{who} lacks key(s): {', '.join(missing)}")
        empty = [k for k in keys if k in item and is_placeholder(item[k])]
        if empty:
            problems.append(f"{who} has empty or placeholder value(s): {', '.join(empty)}")
        if label in ID_FIELDS and name and not is_placeholder(name) and item_id(name) is None:
            problems.append(f"{who} name lacks a usable id: write <name> (<id>), id of letters, digits, _ . : -")
        if "result" not in keys:
            continue
        result = item.get("result", "").strip("` ")
        if result and not is_placeholder(result):
            if not is_absolute_path(result):
                problems.append(f"{who} result is not an absolute path: {result[:60]}")
            elif is_under_jobs(result):
                problems.append(f"{who} result is under .claude/jobs/ (deleted on cleanup): copy it to a durable path")
            elif is_volatile(result):
                problems.append(f"{who} result is in a volatile location (/tmp/claude-*): copy it to a durable path")
    return problems


def resume_from_failures(lines: "list[str]") -> "list[str]":
    """Writing side only: every Live subagents item carries `resume-from: <tree> · <return file> · <remaining steps>`
    (the next session picks a lost lane up from it). Live runners and Live scheduled have no such key, and a handoff
    read by --resume never gets here, so an older file keeps resuming."""
    body = section_body(lines, "Session State")
    field = session_fields(body).get("Live subagents") if body else None
    problems = []
    for n, item in enumerate(live_items(field[1]) if field else [], 1):
        name = item.get("name", "").strip()
        who = f"Live subagents item '{name}'" if name and not is_placeholder(name) else f"Live subagents item #{n}"
        if RESUME_KEY not in item:
            problems.append(f"{who} lacks key(s): {RESUME_KEY} (write `{RESUME_FORM}`)")
            continue
        cells = [c.strip() for c in item[RESUME_KEY].split(" · ", 2)]
        if len(cells) != 3:
            problems.append(f"{who} resume-from must have three cells separated by ' · ': {RESUME_FORM}")
            continue
        tree, ret, steps = (c.strip("` ") for c in cells)
        if any(is_placeholder(c) for c in (tree, ret, steps)):
            problems.append(f"{who} resume-from has an empty or placeholder cell: {RESUME_FORM}")
        if not is_placeholder(tree) and tree != "tree=none" and not is_absolute_path(tree):
            problems.append(f"{who} resume-from tree is neither an absolute path nor tree=none: {tree[:60]} ({RESUME_FORM})")
        if is_placeholder(ret) or ret == "none":
            continue
        if not is_absolute_path(ret):
            problems.append(f"{who} resume-from return file is neither an absolute path nor none: {ret[:60]} ({RESUME_FORM})")
        elif is_under_jobs(ret):
            problems.append(f"{who} resume-from return file is under .claude/jobs/ (deleted on cleanup): "
                            f"copy it to a durable path ({RESUME_FORM})")
        elif is_volatile(ret):
            problems.append(f"{who} resume-from return file is in a volatile location (/tmp/claude-*): "
                            f"copy it to a durable path ({RESUME_FORM})")
    return problems


def session_state_failures(body: str, git: "bool | None" = None) -> "list[str]":
    """With git False (outside git) the git fields may be n/a or absent; the live fields are always required."""
    problems = []
    if is_placeholder(body):
        return ["Session State is empty"]
    fields = session_fields(body)
    for label in STATE_FIELDS:
        if label not in fields:
            if git is not False:
                problems.append(f"Session State lacks {label}")
            continue
        inline, rest = fields[label]
        value = " ".join([inline] + [ln.strip() for ln in rest])
        if is_placeholder(value) and not (git is False and value.strip().lower() == NA_WORD):
            problems.append(f"Session State field {label} has no value or a placeholder")
    if RETIRED_LIVE_FIELD in fields:
        problems.append(f"Session State uses the retired field {RETIRED_LIVE_FIELD}; use {', '.join(LIVE_FIELDS)}")
    for label in LIVE_FIELDS:
        if label not in fields:
            problems.append(f"Session State lacks {label}")
            continue
        inline, rest = fields[label]
        items = live_items(rest)
        if items:
            problems.extend(live_item_failures(label, items))
        elif not inline:
            problems.append(f"{label} has no value: write none or a list of items")
        elif inline.lower().split("(")[0].strip() not in NONE_WORDS:
            problems.append(f"{label} must be none or a list of items, got: {inline[:60]}")
    return problems


def head_value(lines: "list[str]", pattern: "re.Pattern[str]") -> "str | None":
    """First value of a `**Key:** value` line in the head (before the first `## `), or None when absent."""
    head = next((i for i, l in enumerate(lines) if l.startswith("## ")), len(lines))
    values = [m.group(1).strip().strip("`") for m in (pattern.match(l) for l in lines[:head]) if m]
    return values[0] if values else None


def toplevel_failures(lines: "list[str]") -> "list[str]":
    """The head carries `**Toplevel:** <absolute path>`."""
    value = head_value(lines, TOPLEVEL_RE)
    if value is None:
        return ["head line **Toplevel:** is missing (the project key handoff_state.py printed)"]
    if is_placeholder(value) or not is_absolute_path(value):
        return [f"**Toplevel:** is not an absolute path: {value[:60]}"]
    return []


def place_problem(path: Path) -> "str | None":
    """The refusal of a handoff file in the folder it sits in, or None. A file in a project's handoff folder
    (`<root>/<PLACE_PARTS>/sessions/<file>`, by the names of its parents as written, not followed through links) fails
    while that folder is refused (devenv_state.handoff_place of the root) or when the root is not the project of its
    own folder (a linked worktree's folder: `not the fixed place`). A file in the older folder ~/.claude/handoffs/
    fails only on the writing side (writer_session) when its head names this session and a `**Toplevel:**` whose
    state is not `home`: this session wrote a new handoff of a git repository to the older folder. A resume or another
    session reading an older file is not affected. None for a file anywhere else, for a root outside git (state
    `home`), and when handoff_state.py or its devenv_state cannot be loaded."""
    full = Path(path).absolute()
    parents = full.parents
    state = state_module()
    try:
        ds = state.devenv_state() if state is not None else None
    except Exception:
        ds = None
    if ds is None:
        return None
    depth = len(ds.PLACE_PARTS) + 1
    if len(parents) > depth and tuple(parents[i].name for i in range(depth)) == \
            (ds.PLACE_SESSIONS,) + tuple(reversed(ds.PLACE_PARTS)):
        root = parents[depth]
        try:
            found = ds.handoff_place(str(root))
        except Exception:
            found = {"state": "refused", "reason": "git check failed", "place": parents[depth - 1], "project": None}
        if found["state"] == "home":
            return None
        place, reason = found["place"], found["reason"]
        if found["state"] != "refused":
            if Path(found["project"]).resolve() == root.resolve():
                return None
            place, reason = parents[depth - 1], "not the fixed place"
        message = f"handoff folder is refused ({reason}): {place}"
        if reason == "not ignored":
            name = "/" + "/".join(ds.PLACE_PARTS) + "/"
            message += f"; add the line {name} to .gitignore (or .git/info/exclude); nothing is written until git ignores the folder"
        return message
    try:
        in_home = full.parent.resolve() == state.HANDOFF_DIR.resolve()
    except (OSError, RuntimeError):
        in_home = False
    session = writer_session()
    if not in_home or session is None:
        return None
    try:
        lines = full.read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return None
    top = head_value(lines, TOPLEVEL_RE)
    if head_value(lines, SESSION_RE) != session or not top or not is_absolute_path(top):
        return None
    try:
        found = ds.handoff_place(str(Path(top).expanduser()))
    except Exception:
        return None
    if found["state"] == "home":
        return None
    message = (f"handoff file of a git repository is in the older folder ~/.claude/handoffs/; write it to "
               f"{found['place']}/{ds.PLACE_SESSIONS}/ (the handoff file folder: line of Step 0)")
    if found["state"] == "refused":
        message += f"; the handoff folder is refused ({found['reason']})"
    return message


def continues_path(lines: "list[str]") -> "Path | None":
    """The previous handoff `**Continues:**` names, when it is an existing file; None otherwise."""
    value = head_value(lines, CONTINUES_RE)
    if value is None or is_placeholder(value) or value.lower() == "none" or not is_absolute_path(value):
        return None
    path = Path(value).expanduser()
    return path if path.is_file() else None


def continues_failures(lines: "list[str]", self_path: "Path | None" = None) -> "list[str]":
    """The head carries `**Continues:** none` or the absolute path of an existing previous handoff:
    not this file itself, and of the same `**Toplevel:**` when both files carry one."""
    value = head_value(lines, CONTINUES_RE)
    if value is None:
        return ["head line **Continues:** is missing (none, or the previous handoff's absolute path)"]
    if value.lower() == "none":
        return []
    if is_placeholder(value) or not is_absolute_path(value):
        return [f"**Continues:** is neither none nor an absolute path: {value[:60]}"]
    prev = Path(value).expanduser()
    if not prev.is_file():
        return [f"**Continues:** names a file that does not exist: {value[:100]}"]
    if self_path is not None and prev.resolve() == self_path.resolve():
        return ["**Continues:** names this file itself; name the handoff this session started from, or none"]
    prev_lines = read_lines(prev)
    mine, theirs = head_value(lines, TOPLEVEL_RE), head_value(prev_lines or [], TOPLEVEL_RE)
    if mine and theirs and path_key(mine) != path_key(theirs):
        return [f"**Continues:** names a handoff of another **Toplevel:** ({theirs[:100]})"]
    return []


def read_lines(path: Path) -> "list[str] | None":
    """Lines of a file with secret-like values as REDACTED, or None when it cannot be read as UTF-8."""
    try:
        return redact(path.read_text(encoding="utf-8")).split("\n")
    except (OSError, UnicodeDecodeError):
        return None


def goal_fields(lines: "list[str]") -> "dict[str, str] | None":
    """`Goal (carried)` as key -> value (inline plus continuation lines), or None when the section is absent."""
    body = section_body(lines, GOAL_SECTION)
    if body is None:
        return None
    return {k: " ".join([inline] + [ln.strip() for ln in rest if ln.strip()]).strip()
            for k, (inline, rest) in session_fields(body).items()}


def constraint_entries(value: str) -> "list[str]":
    """Entries of a `Constraints` value: `none` or its Korean word (NONE_WORDS) is no entry; `; ` separates several."""
    if value.strip().lower() in NONE_WORDS:
        return []
    return [e for e in CONSTRAINT_SPLIT_RE.split(value.strip()) if e.strip()]


def change_entries(value: str) -> "list[str]":
    """Entries of a `Changes` value: `none` is no entry; `| ` joins several."""
    if value.strip().lower() == "none":
        return []
    return [e for e in CHANGE_SPLIT_RE.split(value.strip()) if e.strip()]


def goal_parts(lines: "list[str]") -> "tuple[list[str], list[str]]":
    """Goal (carried) as (missing, drift): the five real values, then no silent drift of Origin, Goal and Done-when
    from the previous handoff."""
    goal = goal_fields(lines)
    if goal is None:
        return [f"{GOAL_SECTION} section is missing ({', '.join(GOAL_KEYS)})"], []
    problems = []
    for key in GOAL_KEYS:
        if key not in goal:
            problems.append(f"{GOAL_SECTION} lacks {key}")
        elif is_placeholder(goal[key]):
            problems.append(f"{GOAL_SECTION} {key} has no value or a placeholder")
    if not problems and not is_absolute_path(goal["Origin"]):
        problems.append(f"{GOAL_SECTION} Origin does not start with an absolute path: {goal['Origin'][:60]}")
    if problems:
        return problems, []
    prev_path = continues_path(lines)
    prev_lines = read_lines(prev_path) if prev_path else None
    prev = goal_fields(prev_lines) if prev_lines else None
    if prev is None:
        return [], []
    # Only the keys the previous file carries are compared (an older file has no Constraints), and a
    # secret-like value masked as REDACTED on either side is not a change.
    goal = {k: redact(v) for k, v in goal.items()}
    prev = {k: redact(v) for k, v in prev.items() if k in GOAL_KEYS}
    # The earlier Changes and Constraints entries are kept in the history file (handoff_state.py --carry), not here:
    # a Changes entry is new when the previous file does not have it.
    before, now = change_entries(prev.get("Changes", "none")), change_entries(goal["Changes"])
    added = [e for e in now if e not in before]
    if added:
        if "Origin" in prev and goal["Origin"] != prev["Origin"]:
            problems.append(f"{GOAL_SECTION} Origin differs from {prev_path.name}; Origin is copied unchanged")
        unquoted = [e[:60] for e in added if not QUOTE_RE.search(e)]
        return [], problems + [f"{GOAL_SECTION} Changes entry has no quoted user sentence: {e}" for e in unquoted]
    changed = [k for k in GOAL_SAME_KEYS if k in prev and goal[k] != prev[k]]
    if changed:
        problems.append(f"{GOAL_SECTION} changed without a Changes entry ({', '.join(changed)} differ from {prev_path.name})")
    return [], problems


def goal_failures(lines: "list[str]") -> "list[str]":
    """Goal (carried): five real values, and no silent drift from the previous handoff of the chain."""
    missing, drift = goal_parts(lines)
    return missing + drift


def live_keys(lines: "list[str]") -> "list[tuple[str, str]]":
    """(name, key) of every item in the three live fields; the key is the id, or the whole name without one."""
    body = section_body(lines, "Session State")
    fields = session_fields(body) if body else {}
    out = []
    for label in LIVE_FIELDS:
        for item in live_items(fields.get(label, ("", []))[1]):
            name = item.get("name", "").strip()
            if name and not is_placeholder(name):
                out.append((name, item_id(name) or name))
    return out


def closed_keys(lines: "list[str]") -> "set[str]":
    body = section_body(lines, CLOSED_SECTION) or ""
    pointers = [m for m in (CLOSED_RE.match(ln) for ln in body.split("\n")) if m]
    return {k.strip() for m in pointers for k in m.group(2).split(",") if k.strip()}


def live_chain_failures(lines: "list[str]") -> "list[str]":
    """Every live item of the previous handoff is carried (same id) or closed (its id among the Closed keys)."""
    prev_path = continues_path(lines)
    prev_lines = read_lines(prev_path) if prev_path else None
    if not prev_lines:
        return []
    kept = {key for _, key in live_keys(lines)} | closed_keys(lines)
    return [f"Live item {name} from the previous handoff is missing: keep an item with id {key} in a Live field, "
            f"or list {key} in a Closed (pointers) keys list"
            for name, key in live_keys(prev_lines) if key not in kept]


def closed_failures(lines: "list[str]") -> "list[str]":
    """Closed (pointers), when present: each pointer names an existing absolute history file holding its keys."""
    body = section_body(lines, CLOSED_SECTION)
    if body is None:
        return []
    pointers = [m for m in (CLOSED_RE.match(ln) for ln in body.split("\n")) if m]
    if not pointers:
        return [f"{CLOSED_SECTION} has no `- <N> items closed → <history file> (keys: a, b)` line; omit the section when nothing was closed"]
    problems = []
    for m in pointers:
        target, keys = m.group(1).strip("` "), [k.strip() for k in m.group(2).split(",") if k.strip()]
        if not is_absolute_path(target):
            problems.append(f"{CLOSED_SECTION} history path is not absolute: {target[:60]}")
            continue
        path = Path(target).expanduser()
        if not path.is_file():
            problems.append(f"{CLOSED_SECTION} history file does not exist: {target[:100]}")
            continue
        if not keys:
            problems.append(f"{CLOSED_SECTION} lists no keys for {path.name}")
            continue
        try:
            rows = path.read_bytes().decode("utf-8").split("\n")
        except (OSError, UnicodeDecodeError):
            problems.append(f"{CLOSED_SECTION} history file is unreadable: {target[:100]}")
            continue
        # a key is the second column of a line split at newline bytes: every key this finds sits between two ` · `
        seconds = {parts[1] for parts in (row.split(" · ", 2) for row in rows) if len(parts) == 3}
        missing = [k for k in keys if k not in seconds]
        if missing:
            problems.append(f"{CLOSED_SECTION} keys not found in {path.name}: {', '.join(missing)}")
    return problems


def next_step_missing(lines: "list[str]") -> bool:
    """True when Exact Next Step is absent, empty, only placeholder lines, or one [...] or <...> block."""
    nxt = section_body(lines, "Exact Next Step") or ""
    real = [ln for ln in nxt.split("\n") if not is_placeholder(ln)]
    block = "\n".join(real).strip()
    return not real or (block[:1], block[-1:]) in (("[", "]"), ("<", ">"))


STEP_RE = re.compile(r"^(\d+)\.\s")  # an unindented numbered line; bullets and nested lines are not steps
USER_STEP = "\U0001F534"  # 🔴
# (independent), its legacy Korean marker (CHANGELOG 2026.11.10-5), (← n) or (<- n)
DEP_RE = re.compile(r"\((?:독립|independent|(?:←|<-)\s*(\d+))\)", re.I)


def next_step_dep_failures(lines: "list[str]") -> "list[str]":
    """Every numbered step after the first 🔴 user step carries (independent), its legacy Korean marker, or (← n)
    of a smaller step n."""
    steps: "list[tuple[int, str]]" = []
    for line in (section_body(lines, "Exact Next Step") or "").split("\n"):
        m = STEP_RE.match(line)
        if m:
            steps.append((int(m.group(1)), line))
        elif steps and line.startswith((" ", "\t")):
            steps[-1] = (steps[-1][0], f"{steps[-1][1]} {line.strip()}")
    user = next((n for n, text in steps if USER_STEP in text), None)
    if user is None:
        return []
    return [f"Exact Next Step step {n} comes after the {USER_STEP} user step {user} and lacks (independent) or (← n)"
            for n, text in steps
            if n > user and not any(m.group(1) is None or int(m.group(1)) < n for m in DEP_RE.finditer(text))]


_state_mod = False  # False = not loaded yet, None = could not be loaded or lacks a name accumulated_failures uses
ACCUMULATED_SHOWN = 5  # messages per accumulated section; the rest are counted on one line
ACCUMULATED_KEPT = "entry of the previous handoff is neither here nor in the history file"  # an earlier text lost
ACCUMULATED_CITE_RE = re.compile(r"(?:→|->) ?L([1-9][0-9]*)(?![0-9])")  # an open item leaning on an earlier item


def state_module():
    """handoff_state.py next to this script, loaded at the first call and kept, or None when it cannot be loaded or
    lacks one of the names accumulated_failures uses. Not imported at the top: that script loads this one."""
    global _state_mod
    if _state_mod is False:
        names = ("carry_bounds", "carry_read", "carry_rows", "carry_key", "carry_short", "history_path", "CARRY_SECTIONS",
                 "CARRY_KEY_RE", "CARRY_POINTER_RE", "CARRY_HISTORY_RE", "history_read_path")
        try:
            spec = importlib.util.spec_from_file_location("handoff_state", Path(__file__).with_name("handoff_state.py"))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except Exception:  # missing or broken: accumulated_failures then refuses every file
            mod = None
        _state_mod = mod if mod is not None and all(hasattr(mod, name) for name in names) else None
    return _state_mod


def accumulated_bytes(text: str) -> "bytes | None":
    """The bytes of the history file a History line names, or None when the path is not absolute, not a regular
    file, or cannot be read."""
    target = Path(text).expanduser()
    if not is_absolute_path(text) or not target.is_file():
        return None
    try:
        return target.read_bytes()
    except OSError:
        return None


def accumulated_rows(state, data: bytes) -> "dict[int, tuple[str, str]]":
    """Line number -> (key, whole text) of each valid history line (handoff_state.carry_rows)."""
    return {number: (key, whole) for key, found in state.carry_rows(data)[0].items() for number, whole in found}


def accumulated_match(state, rows: dict, kind: str, joined: str):
    """(line number, key, whole text, written in full) of the history line the pointer ending `joined` names; the key
    is None when that line is not a valid line of this kind whose text is `joined` without its pointer, or that text
    shortened by handoff_state.carry_short."""
    pointer = state.CARRY_POINTER_RE.search(joined)
    number, shown = int(pointer.group(0)[4:]), joined[:pointer.start()]
    key, whole = rows.get(number, (None, None))
    if key is None or state.CARRY_KEY_RE.match(key).group(1) != kind \
            or shown not in (whole, state.carry_short(whole, QUOTE_RE)):
        return number, None, whole, False
    return number, key, whole, shown == whole


def accumulated_shown(name: str, problems: "list[str]") -> "list[str]":
    """At most ACCUMULATED_SHOWN messages of one section, then one line that counts the rest."""
    if len(problems) <= ACCUMULATED_SHOWN:
        return problems
    return problems[:ACCUMULATED_SHOWN] + [f"{name} and {len(problems) - ACCUMULATED_SHOWN} more problems in this section"]


def accumulated_raw(path: "Path | None", masked: "list[str]") -> "list[str]":
    """The lines of `path` as written when `masked` are its lines with secret-like values masked (the lines the
    caller read from it), else `masked`. The two accumulated sections are compared as written: handoff_state.py
    --carry stores them so. Only the masked lines are ever printed."""
    if path is not None:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return masked
        if redact(text).split("\n") == masked:
            return text.split("\n")
    return masked


def accumulated_text(state, masked: "list[str]", first: int, last: int) -> str:
    """The first 60 characters of the item on lines first..last as printed: joined from the masked lines, so a value
    is masked before it is cut."""
    found = state.carry_read(masked, first, last + 1)[0]
    return (found[0][2] if found else masked[first])[:60]


def accumulated_earlier(state, before: "list[str]", masked: "list[str]", items: list, hist: "int | None", kind: str,
                        name: str, problems: "list[str]") -> "tuple[list[tuple[str, str, str]], bool]":
    """((key, printed text, joined text) of each item of the previous handoff's section whose key is known, whether
    every key is known). In a section with a History line an item ending in a pointer has the key of the history line
    the pointer names; every other item has the key of its whole joined text. `before` are that file's lines as
    written, `masked` the same lines with secret-like values masked."""
    rows = None
    if hist is not None and any(state.CARRY_POINTER_RE.search(joined) for _, _, joined, _ in items):
        head = state.CARRY_HISTORY_RE.match(before[hist]).group(1)
        data = accumulated_bytes(head)
        if data is None:
            problems.append(f"{name} history file of the previous handoff cannot be read: {redact(head)[:100]}")
        else:
            rows = accumulated_rows(state, data)
    earlier, known = [], True
    for first, last, joined, _ in items:
        if hist is None or state.CARRY_POINTER_RE.search(joined) is None:
            earlier.append((state.carry_key(kind, joined), accumulated_text(state, masked, first, last), joined))
            continue
        if rows is None:
            known = False
            continue
        number, key, _, _ = accumulated_match(state, rows, kind, joined)
        if key is None:
            known = False
            problems.append(f"{name} pointer in the previous handoff does not match a valid line L{number} of its "
                            f"history file (its line {last + 1}): {accumulated_text(state, masked, first, last)}")
            continue
        earlier.append((key, accumulated_text(state, masked, first, last), joined))
    return earlier, known


def accumulated_stored(state, raw: "list[str]", lines: "list[str]") -> "tuple[set, set]":
    """(keys, (kind, masked text) pairs) of the valid lines of the history file this file is checked against: the one
    the first History line of its two sections names, else the project's (handoff_state.history_path of its
    **Toplevel:** value). A history file that is missing or cannot be read holds nothing."""
    head = None
    for _, name in state.CARRY_SECTIONS:
        bounds = state.carry_bounds(raw, name)
        hist = state.carry_read(raw, *bounds)[1] if bounds else None
        if hist is not None:
            head = state.CARRY_HISTORY_RE.match(raw[hist]).group(1)
            break
    if head is None:
        top = head_value(lines, TOPLEVEL_RE)
        head = str(state.history_read_path(top)) if top and is_absolute_path(top) else None
    valid = state.carry_rows((accumulated_bytes(head) if head else None) or b"")[0]
    return set(valid), {(state.CARRY_KEY_RE.match(key).group(1), redact(text))
                        for key, found in valid.items() for _, text in found}


def accumulated_lost(label: str, shown: str) -> str:
    return (f"{label} {ACCUMULATED_KEPT}: {shown}; run handoff_state.py --carry on this file (when it exits 2, copy the "
            "earlier entries here as they are)")


def accumulated_placeholder(line: str) -> bool:
    """A blank line, or a none word or the no-failures sentence (a final full stop ignored): not an earlier text."""
    word = line.strip()
    word = (word[:-1] if word.endswith(".") else word).lower()
    return not word or word in NONE_WORDS + ("no failed approaches yet",)


def accumulated_kept(state, kind: str, name: str, lines: "list[str]", bounds, items: list, before: "list[str]",
                     masked_before: "list[str]", there, old_items: list, old_hist: "int | None", earlier: list,
                     stored: "tuple[set, set]") -> "list[str]":
    """One message per earlier text of this section of the previous handoff (an item whose key is known, or a line
    that is no item, no History line and no none word) that is neither in this file's section, the same text
    (masked on both sides), nor a valid line of this kind in the history file `stored` describes."""
    keys, texts = stored
    here_keys = {state.carry_key(kind, joined) for _, _, joined, _ in items}
    here = {redact(joined) for _, _, joined, _ in items} | {redact(line) for line in lines[slice(*bounds)]} if bounds else set()
    lost = [shown for key, shown, joined in earlier
            if key not in keys and key not in here_keys and redact(joined) not in here and (kind, redact(joined)) not in texts]
    covered = {i for first, last, _, _ in old_items for i in range(first, last + 1)}
    for i in range(*there) if there else ():
        line = before[i]
        if i in covered or i == old_hist or accumulated_placeholder(line):
            continue
        if state.carry_key(kind, line) not in keys and redact(line) not in here and (kind, redact(line)) not in texts:
            lost.append(masked_before[i].strip()[:60])
    return accumulated_shown(name, [accumulated_lost(name, shown) for shown in lost])


def accumulated_form(state, kind: str, name: str, key: str, whole: str, number: int, shown: str,
                     problems: "list[str]") -> None:
    """The form of a new item: a bold title of 1 to 80 characters, a because: reason after it, and a history line of
    at most 2000 characters."""
    if state.carry_short(whole, QUOTE_RE) is None:
        problems.append(f"{name} new item on line {number} needs a bold title of 1 to 80 characters: {shown}")
    reason = whole[whole.find("**", 4) + 2:] if whole.startswith("- **") and whole.find("**", 4) > 4 else whole
    if "because:" not in reason.lower():  # the reason after the bold title, not a word inside the title
        problems.append(f"{name} new item on line {number} needs a because: reason: {shown}")
    size = len(" · ".join(("YYYY-MM-DD", key, kind, whole)))  # the whole history line: date, key, kind, text
    if size > 2000:
        problems.append(f"{name} new item on line {number}: its history line is over 2000 characters ({size})")


def accumulated_section(state, lines: "list[str]", masked: "list[str]", before: "list[str] | None",
                        masked_before: "list[str] | None", kind: str, name: str,
                        pointed: dict, refused: set, stored: "tuple[set, set]") -> "tuple[bool | None, list[str]]":
    """(None when this section's form is not checked, False when its structure fails, True otherwise; its messages)
    for one accumulated section of this file. `lines` and `before` are this file's and the previous handoff's lines
    as written (compared), `masked` and `masked_before` the same lines with secret-like values masked (printed).
    `before` is [] when there is no previous handoff, None when it is unknown. `pointed` gathers line number ->
    [written in full] of the items that match their lines, `refused` the line numbers of items that do not. Every
    earlier text of the previous handoff's section is here or in the history file (accumulated_kept); without a
    History line here, a new item keeps its form when the previous section has one."""
    bounds = state.carry_bounds(lines, name)
    items, hist, bad = state.carry_read(lines, *bounds) if bounds else ([], None, None)
    there = state.carry_bounds(before, name) if before else None
    old_items, old_hist, _ = state.carry_read(before, *there) if there else ([], None, None)
    early, earlier, known = [], [], True
    if before and old_items:
        earlier, known = accumulated_earlier(state, before, masked_before, old_items, old_hist, kind, name, early)
    kept = accumulated_kept(state, kind, name, lines, bounds, items, before, masked_before, there, old_items, old_hist,
                            earlier, stored) if before else []
    if hist is None:  # no History line here: an earlier item need not be carried, a new one keeps its form
        if before is None or old_hist is None or not known:
            return None, accumulated_shown(name, early) + kept
        olds = {key for key, _, _ in earlier}
        for first, last, joined, _ in items:
            key = state.carry_key(kind, joined)
            if key not in olds:
                accumulated_form(state, kind, name, key, joined, first + 1, accumulated_text(state, masked, first, last),
                                 early)
        return None, accumulated_shown(name, early) + kept
    second = state.carry_bounds(lines[bounds[1]:], name)
    if second is not None:
        return False, [f"{name} heading appears more than once (line {bounds[1] + second[0]})"] + kept
    if bad is not None:
        return False, [f"{name} line {bad + 1} is not an item, a folded part of one or the History line"] + kept
    head = state.CARRY_HISTORY_RE.match(lines[hist]).group(1)
    data = accumulated_bytes(head)
    if data is None:
        refused.update(int(state.CARRY_POINTER_RE.search(joined).group(0)[4:])
                       for _, _, joined, _ in items if state.CARRY_POINTER_RE.search(joined))
        return True, [f"{name} History path is not an existing absolute file: {redact(head)[:100]}"] + kept
    rows, problems, new = accumulated_rows(state, data), [], []
    for first, last, joined, _ in items:
        shown = accumulated_text(state, masked, first, last)
        if state.CARRY_POINTER_RE.search(joined) is None:
            problems.append(f"{name} item on line {first + 1} has no pointer; run handoff_state.py --carry: {shown}")
            continue
        number, key, whole, full = accumulated_match(state, rows, kind, joined)
        if key is None:
            refused.add(number)
            problems.append(f"{name} item on line {last + 1} does not match its history line L{number}: {shown}")
            continue
        pointed.setdefault(number, []).append(full)
        new.append((key, whole, full, first + 1, shown))
    count = int(lines[hist].rsplit(" · ", 1)[1].split(" ")[0])
    if count != len(items):
        problems.append(f"{name} History line names {count} entries but the section has {len(items)} items")
    if before is None:  # the previous handoff is unknown: nothing to compare with, and no way to tell a new item
        return True, accumulated_shown(name, problems)
    problems += early
    if not known:  # an earlier item whose key is unknown cannot be told from a new one
        return True, accumulated_shown(name, problems) + kept
    olds = {key for key, _, _ in earlier}
    for key, whole, full, number, shown in new:
        if key in olds:
            continue
        if not full:
            problems.append(f"{name} item on line {number} is new and must be written in full: {shown}")
            continue
        accumulated_form(state, kind, name, key, whole, number, shown, problems)
    return True, accumulated_shown(name, problems) + kept


def accumulated_goal_kept(lines: "list[str]", masked_before: "list[str]", texts: set) -> "list[str]":
    """One message per Constraints or Changes entry of the previous handoff's Goal (carried) that is neither an entry
    of the same key here nor a valid line of its kind (`constraint`, `change`) in the history file; both sides masked."""
    prev, here, problems = goal_fields(masked_before), goal_fields(lines) or {}, []
    if prev is None:
        return []
    for kind, label, split in (("constraint", "Constraints", constraint_entries), ("change", "Changes", change_entries)):
        mine = set(split(here.get(label, "none")))
        lost = [entry[:60] for entry in split(prev.get(label, "none")) if entry not in mine and (kind, entry) not in texts]
        problems += accumulated_shown(label, [accumulated_lost(label, shown) for shown in lost])
    return problems


def accumulated_cited(lines: "list[str]", pointed: dict, refused: set) -> "list[str]":
    """Every `→L<n>` (or `->L<n>`) in the open-work sections names a pointer of an item here, one of them written in
    full; a number whose item already failed its own line is not reported again."""
    problems = []
    for title in ("Session State", "Exact Next Step", "What Has NOT Been Tried Yet", "Blockers & Open Questions"):
        messages, seen = [], set()
        for match in ACCUMULATED_CITE_RE.finditer(section_body(lines, title) or ""):
            number = int(match.group(1))
            if number in seen or number in refused:
                continue
            seen.add(number)
            if number not in pointed:
                messages.append(f"{title} {match.group(0)} names an item that is not in the body of the two accumulated "
                                "sections")
            elif not any(pointed[number]):
                messages.append(f"{title} {match.group(0)} names an item that is shortened; write that item out in full "
                                "from its history line and run handoff_state.py --carry")
        problems += accumulated_shown(title, messages)
    return problems


def accumulated_failures(lines: "list[str]", path: "Path | None" = None) -> "list[str]":
    """What Did NOT Work and Discarded Hypotheses in the form handoff_state.py --carry writes, checked per section
    where this file's section has a History line; a new item keeps its form also where only the previous handoff's
    section has one. Every earlier text of the previous handoff (its Constraints and Changes entries, and the items
    and other lines of its two sections) is here or in the history file. The line form, the keys and the shortening
    are handoff_state.py's own functions. `lines` are masked (main); the sections are compared as written
    (accumulated_raw) and printed masked."""
    state = state_module()
    if state is None:
        return ["accumulated-section check unavailable: handoff_state.py did not load"]
    value = head_value(lines, CONTINUES_RE)
    found = continues_path(lines)
    masked_before = [] if value is not None and value.lower() == "none" else (read_lines(found) if found else None)
    before = accumulated_raw(found, masked_before) if masked_before else masked_before
    raw = accumulated_raw(path, lines)
    pointed, refused, results = {}, set(), []
    stored = accumulated_stored(state, raw, lines) if before else (set(), set())
    for kind, name in state.CARRY_SECTIONS:
        results.append(accumulated_section(state, raw, lines, before, masked_before, kind, name, pointed, refused,
                                           stored))
    problems = [message for _, messages in results for message in messages]
    if before:
        problems += accumulated_goal_kept(lines, masked_before, stored[1])
    checked = [passed for passed, _ in results if passed is not None]
    if checked and all(checked):
        problems += accumulated_cited(raw, pointed, refused)  # as written: a masked value may swallow an arrow
    return problems


def resume_contract_parts(lines: "list[str]", git: "bool | None" = None,
                          path: "Path | None" = None) -> "list[tuple[str, list[str]]]":
    """The resume-contract checks as (code, messages), in the order resume_contract_failures lists them."""
    goal_missing, goal_drift = goal_parts(lines)
    parts = [("contract-toplevel", toplevel_failures(lines)), ("contract-continues", continues_failures(lines, path)),
             ("contract-goal-missing", goal_missing), ("contract-goal-drift", goal_drift),
             ("contract-closed", closed_failures(lines)), ("contract-live-chain", live_chain_failures(lines)),
             ("contract-accumulated", accumulated_failures(lines, path))]
    problems = []
    state = section_body(lines, "Session State")
    if state is not None:
        problems.extend(session_state_failures(state, git))
    elif git:
        problems.append("Session State section is missing inside a git repository")
    elif git is False:
        problems.append("Session State section is missing: outside git it still carries the three Live fields")
    parts.append(("contract-session-state", problems))
    if next_step_missing(lines):
        parts.append(("contract-next-step", ["Exact Next Step is missing, empty, or only placeholders"]))
    return parts


def resume_contract_failures(lines: "list[str]", git: "bool | None" = None, path: "Path | None" = None) -> "list[str]":
    """What /resume-handoff needs from the file itself. Empty list when satisfied."""
    return [msg for _, msgs in resume_contract_parts(lines, git, path) for msg in msgs]


def config_dir() -> "Path | None":
    """CLAUDE_CONFIG_DIR as an absolute folder (a `~` is expanded, a relative value is taken from the current
    folder) when it is set to a folder that exists, else None. Read at every call."""
    raw = os.environ.get("CLAUDE_CONFIG_DIR", "")
    if raw:
        try:
            folder = Path(raw).expanduser().absolute()
            if folder.is_dir():
                return folder
        except (OSError, RuntimeError, KeyError):  # an unreadable value or no home: the default folder
            pass
    return None


def claude_home() -> Path:
    """The configuration folder: config_dir(), else ~/.claude. handoff_state.py holds the same rule in one body (the
    two files do not import each other; tests/test_cfgdir.py pins that they agree)."""
    return config_dir() or Path.home() / ".claude"


def projects_folders(home: "Path | None" = None) -> "list[Path]":
    """The `projects` folders to look in, in order: the CLAUDE_CONFIG_DIR one when it names a folder, then the
    `home` (default: the process's home) ~/.claude one, once when both are the same folder. A search takes the first
    that holds a hit and never joins two."""
    second = (home or Path.home()) / ".claude" / "projects"
    cfg = config_dir()
    if cfg is None:
        return [second]
    first = cfg / "projects"
    try:
        same = first.resolve() == second.resolve()
    except (OSError, RuntimeError):
        same = first == second
    return [first] if same else [first, second]


def find_transcript(session_id: str) -> "Path | None":
    """<CLAUDE_CONFIG_DIR>/projects/*/<id>.jsonl for a UUID, and ~/.claude/projects/*/<id>.jsonl only when that has
    none: the most recently modified copy, on a tie the first path."""
    if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
        return None
    found = []
    try:
        for base in projects_folders():
            found = sorted(base.glob(f"*/{session_id}.jsonl"))
            if any(p.is_file() for p in found):  # the same test as transcript_copies: one folder for both
                break
    except (OSError, RuntimeError, KeyError):  # no home
        return None
    best, newest = None, 0.0
    for p in found:
        try:
            mtime = p.stat().st_mtime
        except (OSError, RuntimeError):  # a copy gone between glob and stat, or a symlink loop: skip that one
            continue
        if best is None or mtime > newest:
            best, newest = p, mtime
    return best


def distinct_files(paths: "list[Path]") -> "list[Path]":
    """`paths` without a second path to the same file (a link), the first of each kept, in order."""
    seen, out = set(), []
    for p in paths:
        try:
            st = p.stat()
            key = (st.st_dev, st.st_ino) if st.st_ino else None
        except OSError:
            key = None
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        out.append(p)
    return out


def transcript_copies(session_id: str, home: "Path | None" = None, *, config_first: bool = False) -> "list[Path]":
    """Every ~/.claude/projects/<folder>/<id>.jsonl of a session id, sorted. One session has one transcript: two or
    more mean a copy was placed, so the checks that rest on the transcript do not judge (the handoff gates here,
    and review_exempt.py, which uses this function too). `home` replaces the home folder. With `config_first`
    (the handoff callers) the copies are those of <CLAUDE_CONFIG_DIR>/projects, or of ~/.claude/projects when that
    has none, a file reached through a link counted once; review_exempt.py does not pass it and reads ~/.claude
    only (and counts every path)."""
    if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
        return []
    try:
        if not config_first:
            base = (home or Path.home()) / ".claude" / "projects"
            return sorted(p for p in base.glob(f"*/{session_id}.jsonl") if p.is_file())
        for base in projects_folders(home):
            copies = sorted(p for p in base.glob(f"*/{session_id}.jsonl") if p.is_file())
            if copies:
                return distinct_files(copies)
        return []
    except (OSError, RuntimeError, KeyError):  # no home
        return []


COPIES_REASON = "more than one transcript for the session"


def content_text(content) -> str:
    """A message content as text: the string itself, or its text blocks joined; anything else is no text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b["text"] for b in content
                         if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))
    return ""


def answers_text(rec: dict) -> str:
    """A dialog answer (toolUseResult.answers) as its values joined by ` / `, a list of strings by `, `."""
    result = rec.get("toolUseResult")
    answers = result.get("answers") if isinstance(result, dict) else None
    if not isinstance(answers, dict):
        return ""
    parts = []
    for value in answers.values():
        if isinstance(value, list):
            value = ", ".join(v for v in value if isinstance(v, str))
        if isinstance(value, str) and value.strip():
            parts.append(value)
    return " / ".join(parts)


def record_text(rec: dict) -> str:
    """The text a record carries: a queued message's prompt, a dialog answer, else the message content."""
    if rec.get("type") == "attachment":
        att = rec.get("attachment")
        prompt = att.get("prompt") if isinstance(att, dict) else None
        return content_text(prompt)
    message = rec.get("message")
    return answers_text(rec) or content_text(message.get("content") if isinstance(message, dict) else None)


def handoff_command(text: str) -> "str | None":
    """The HANDOFF_COMMANDS entry that occurs first in `text`, else None."""
    found = [(text.find(cmd), cmd) for cmd in HANDOFF_COMMANDS if cmd in text]
    return min(found)[1] if found else None


def classify_record(rec: dict) -> "str | None":
    """"baseline" for a /handoff input, "message" for a message the user gave the session, else None.
    The first matching row decides (new-format-spec section 20)."""
    kind = rec.get("type")
    if kind == "assistant":
        message = rec.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "Skill":
                given = block.get("input")
                skill = given.get("skill") if isinstance(given, dict) else None
                if isinstance(skill, str) and (skill == "handoff" or skill.endswith(":handoff")):
                    return "baseline"
        return None
    if kind == "attachment":
        att = rec.get("attachment")
        if not isinstance(att, dict) or att.get("type") != "queued_command":
            return None
        origin, prompt = att.get("origin"), att.get("prompt")
        human = isinstance(origin, dict) and origin.get("kind") == "human"
        return "message" if human and content_text(prompt).strip() else None
    if kind != "user":
        return None
    message = rec.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    text = content_text(content).lstrip()
    if not rec.get("isMeta") and text.startswith("<command-") and handoff_command(text):
        return "baseline"
    if rec.get("isMeta") or rec.get("promptSource") == "system":
        return None
    if answers_text(rec):
        return "message"
    origin = rec.get("origin")
    if not isinstance(origin, dict) or origin.get("kind") != "human":
        return None
    if text.startswith(COMMAND_TAGS) or not text.strip():
        return None
    return "message"


def normalize(text: str) -> str:
    """Secret-like values as REDACTED, NFC, every run of whitespace as one space."""
    return " ".join(unicodedata.normalize("NFC", redact(text)).split())


def message_time(rec: dict) -> str:
    """A queued message's attachment timestamp, else the record timestamp; "" when absent."""
    att = rec.get("attachment")
    ts = att.get("timestamp") if rec.get("type") == "attachment" and isinstance(att, dict) else rec.get("timestamp")
    return ts if isinstance(ts, str) else ""


def is_review_type(subagent_type) -> bool:
    """True when the last `:` token of an Agent's subagent_type holds a REVIEW_WORDS word or is one of REVIEW_TYPES."""
    if not isinstance(subagent_type, str):
        return False
    last = subagent_type.rsplit(":", 1)[-1].lower()
    return any(word in last for word in REVIEW_WORDS) or last in REVIEW_TYPES


def fold_review_run(rec: dict, n: int, launched: dict, runs: dict) -> "str | None":
    """Fold record number n into the review runs. A Workflow launch, or an Agent launch of a review type (assistant
    tool_use), waits in `launched` (tool_use id -> (n, type)) until the tool_result record carries its run id in
    toolUseResult: runId for a Workflow, agentId for an Agent. A string result (a failed launch) counts nothing.
    `runs` maps a run id to (launch number, type), the first launch of an id only. Returns why a dict result went
    uncounted (it carries no run id), else None."""
    lost = None
    message = rec.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if rec.get("type") == "assistant" and block.get("type") == "tool_use" and isinstance(block.get("id"), str):
            given = block.get("input")
            if block.get("name") == "Workflow":
                launched[block["id"]] = (n, WORKFLOW_TYPE)
            elif block.get("name") == "Agent" and isinstance(given, dict) and is_review_type(given.get("subagent_type")):
                launched[block["id"]] = (n, given["subagent_type"])
        elif rec.get("type") == "user" and block.get("type") == "tool_result" and isinstance(block.get("tool_use_id"), str):
            start, kind = launched.pop(block["tool_use_id"], (None, None))
            result = rec.get("toolUseResult")
            rid = result.get("runId" if kind == WORKFLOW_TYPE else "agentId") if kind and isinstance(result, dict) else None
            if isinstance(rid, str) and rid.split() == [rid]:
                runs.setdefault(rid, (start, kind))
            elif kind and isinstance(result, dict):
                lost = "runId missing from a Workflow result" if kind == WORKFLOW_TYPE else "agentId missing from an Agent result"
    return lost


def handoff_args(rec: dict) -> "list[str]":
    """[the non-empty `<command-args>` after the handoff command name (HANDOFF_COMMANDS) of a typed /handoff input],
    else []."""
    message = rec.get("message") if rec.get("type") == "user" else None
    text = content_text(message.get("content")) if isinstance(message, dict) else ""
    command = handoff_command(text)
    m = ARGS_RE.search(text.split(command, 1)[1]) if command else None
    return [m.group(1)] if m and m.group(1).strip() else []


def scan_transcript(path: Path, base: "int | None" = None) -> dict:
    """One pass over a session transcript (new-format-spec section 21). The baseline is the /handoff input of index
    `base` (0-based, handoff_baseline), the last one when None; the arguments of a later input are messages after
    it. Raw (text, timestamp) of each message after the baseline (`after`) and of the BEFORE_MAX messages right
    before it, counted past earlier /handoff inputs (`before`); its arguments as `(text, timestamp)`, none or one
    (`args`), and its timestamp
    (`baseline_ts`); the review runs of the whole transcript as (id, type) in launch order (`reviews`); why the
    messages (`msg_reason`) or the review runs (`review_reason`) cannot be judged, else None; and why a review launch
    went uncounted (`review_note`, fold_review_run), else None. Never raises."""
    found = {"after": [], "before": [], "args": [], "baseline_ts": None, "reviews": [], "review_note": None}
    try:
        if path.stat().st_size > TRANSCRIPT_MAX_BYTES:
            return dict(found, msg_reason="transcript too large", review_reason="transcript too large")
        after, recent, before, args, stamp = [], [], [], [], None
        human, baseline, launched, runs, note, inputs, typed = False, False, {}, {}, None, 0, False
        with path.open(encoding="utf-8", errors="replace") as f:
            for n, line in enumerate(f):
                if not any(key in line for key in TRANSCRIPT_KEYS):
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                human = human or (rec.get("type") == "user" and isinstance(rec.get("origin"), dict))
                note = fold_review_run(rec, n, launched, runs) or note
                label = classify_record(rec)
                if label == "baseline" and base is not None and inputs > base:
                    for text in handoff_args(rec):  # a later input than the baseline: its arguments were said after it
                        msg = (text, message_time(rec))
                        after.append(msg)
                        recent = (recent + [msg])[-BEFORE_MAX:]
                elif label == "baseline":
                    kept = args if typed and rec.get("type") == "assistant" else []  # a link command's typed record
                    # and the Skill call right after it are one /handoff: the arguments stay with the Skill call
                    after, before, baseline = [], recent[-BEFORE_MAX:], True
                    stamp = message_time(rec) or None
                    args = [(text, stamp or "") for text in handoff_args(rec)] or kept
                elif label == "message":
                    msg = (record_text(rec), message_time(rec))
                    after.append(msg)
                    recent = (recent + [msg])[-BEFORE_MAX:]
                inputs += label == "baseline"
                typed = rec.get("type") == "user" if label == "baseline" else typed and label != "message"
        if not human:
            return dict(found, msg_reason="transcript format unknown", review_reason="transcript format unknown")
        reviews = [(rid, kind) for rid, (_, kind) in sorted(runs.items(), key=lambda run: run[1][0])]
        if not baseline:
            return dict(found, reviews=reviews, review_note=note, msg_reason="no /handoff input in transcript",
                        review_reason=None)
        return {"after": after, "before": before, "args": args, "baseline_ts": stamp, "reviews": reviews,
                "review_note": note, "msg_reason": None, "review_reason": None}
    except OSError:
        return dict(found, msg_reason="transcript unreadable", review_reason="transcript unreadable")
    except Exception:  # a record shape this code does not know: the gates step aside, the run goes on
        return dict(found, msg_reason="transcript format unknown", review_reason="transcript format unknown")


def split_quote(raw: str) -> "tuple[str, bool]":
    """(the user's own text, whether a leading quote was cut). After leading whitespace, a quote of the assistant's
    output opens the message: `'` to the next `'`, `「` to the first `」`, or a run of lines opening with `>`. It is cut
    when it is QUOTE_STRIP_MIN characters or more (marks included, normalized) and QUOTE_OWN_MIN characters or more
    (normalized) follow it. Any other message, one opening with `<pasted_content` (it has no end mark) included, is all
    the user's own text."""
    text = raw.lstrip()
    if text[:1] in ("'", "「"):
        end = text.find("'" if text[0] == "'" else "」", 1)
        if end < 0:
            return raw, False
        quote, rest = text[:end + 1], text[end + 1:]
    elif text.startswith(">"):
        lines = text.split("\n")
        k = next((i for i, line in enumerate(lines) if not line.startswith(">")), len(lines))
        quote, rest = "\n".join(lines[:k]), "\n".join(lines[k:])
    else:
        return raw, False
    if len(normalize(quote)) < QUOTE_STRIP_MIN or len(normalize(rest)) < QUOTE_OWN_MIN:
        return raw, False
    return rest, True


def own_text(raw: str) -> str:
    """The user's own text of a message, before normalizing: split_quote without the flag."""
    return split_quote(raw)[0]


def own_messages(pairs: "list[tuple[str, str]]") -> "list[tuple[str, bool, str]]":
    """(normalized own text, whether a leading quote was cut, timestamp) per raw (text, timestamp); empty ones dropped."""
    out = []
    for text, ts in pairs:
        own, cut = split_quote(text)
        n = normalize(own)
        if n:
            out.append((n, cut, ts))
    return out


def read_session(path: "Path | None", base: "int | None" = None) -> dict:
    """scan_transcript (baseline `base`) with every message as own_messages gives it and the arguments as
    (normalized text, False, timestamp). Both reasons are "transcript not found" when path is None. Never raises."""
    if path is None:
        return {"after": [], "before": [], "args": [], "baseline_ts": None, "reviews": [], "review_note": None,
                "msg_reason": "transcript not found", "review_reason": "transcript not found"}
    got = scan_transcript(path, base)
    try:
        args = [(normalize(text), False, ts) for text, ts in got["args"]]
        return dict(got, after=own_messages(got["after"]), before=own_messages(got["before"]),
                    args=[arg for arg in args if arg[0]])
    except Exception:
        return {"after": [], "before": [], "args": [], "baseline_ts": None, "reviews": [], "review_note": None,
                "msg_reason": "transcript format unknown", "review_reason": "transcript format unknown"}


def messages_after_handoff(path: Path) -> "tuple[list[tuple[str, str]], str | None]":
    """(normalized text, timestamp) of each message after the last /handoff input, by position in the file,
    a text given twice listed twice; or ([], reason) when the transcript cannot be judged. Never raises.
    The 2026.11.09-3 view: the whole text, a leading quote kept; the gates use read_session."""
    got = scan_transcript(path)
    if got["msg_reason"]:
        return [], got["msg_reason"]
    msgs = [(normalize(text), ts) for text, ts in got["after"]]
    return [(text, ts) for text, ts in msgs if text], None


def unrecorded(msgs: "list[tuple[str, str]]", section_text: str) -> "list[tuple[str, str]]":
    """The messages the section does not quote. A message is quoted by a list item opening with `- 「` plus its
    first QUOTE_PREFIX_CHARS characters (a shorter one `- 「whole」`); k messages with the same quote need k items,
    the first ones count. A quote nested inside another item's text does not count."""
    body = normalize(section_text)
    used, out = {}, []
    for text, ts in msgs:
        n = normalize(text)
        needle = "- 「" + (n[:QUOTE_PREFIX_CHARS] if len(n) >= QUOTE_PREFIX_CHARS else n + "」")
        used[needle] = used.get(needle, 0) + 1
        if used[needle] > body.count(needle):
            out.append((text, ts))
    return out


def disposition(item: str, titles: "set[str]") -> "str | None":
    """UNRELATED or REFLECTED by the text after the item's last `→ `: `unrelated` (text may follow after a space) or
    `reflected: <a title in titles>` exactly; the legacy Korean markers count the same. None for anything else."""
    tail = item.rsplit("→ ", 1)[1] if "→ " in item else ""
    for word in (UNRELATED, LEGACY_UNRELATED):
        if tail == word or tail.startswith(word + " "):
            return UNRELATED
    for word in (REFLECTED, LEGACY_REFLECTED):
        if tail.startswith(word + ": ") and tail[len(word) + 2:] in titles:
            return REFLECTED
    return None


def quotes_message(item: str, text: str, cut: bool) -> bool:
    """A normalized `- 「` item quotes a message's own text, as quote_line shows it. Over QUOTE_MAX_CHARS: its first
    QUOTE_HEAD_CHARS characters and its last QUOTE_EDGE_CHARS right before 」. Else whole: `「text」`, opening the item
    when shorter than QUOTE_EDGE_CHARS, or `text」` when a leading quote was cut (the quote copied along)."""
    if len(text) > QUOTE_MAX_CHARS:
        return text[:QUOTE_HEAD_CHARS] in item and text[-QUOTE_EDGE_CHARS:] + "」" in item
    if len(text) < QUOTE_EDGE_CHARS:
        return item.startswith("- 「" + text + "」")
    return (text if cut else "「" + text) + "」" in item


def match_quotes(msgs: "list[tuple[str, bool, str]]", section_text: str,
                 titles: "set[str] | None" = None) -> "tuple[list[tuple[str, str]], int]":
    """(the messages the section does not quote as (text, timestamp), how many matched items end in `→ unrelated` or its legacy marker).
    msgs are read_session's (own text, quote cut, timestamp). Each `- 「` list item quotes one message at most: a
    message takes the first unused item that quotes it (quotes_message) and, with titles (Before Handoff), carries a
    disposition naming one of them (new-format-spec section 21)."""
    free = [item for item in (normalize(i) for i in items_of(section_text.split("\n"))) if item.startswith("- 「")]
    missing, unrelated = [], 0
    for text, cut, ts in msgs:
        n = normalize(text)
        hit = next((i for i, item in enumerate(free) if quotes_message(item, n, cut)
                    and (titles is None or disposition(item, titles))), None)
        if hit is None:
            missing.append((text, ts))
            continue
        item = free.pop(hit)
        if titles is not None and disposition(item, titles) == UNRELATED:
            unrelated += 1
    return missing, unrelated


def reflect_titles(lines: "list[str]") -> "set[str]":
    """The `## ` section titles a Before Handoff item may name after `→ reflected: `: all but Before and After Handoff."""
    titles = {normalize(l.strip()[3:]) for l in lines if l.strip().startswith("## ")}
    return titles - {BEFORE_SECTION, AFTER_SECTION}


def unrecorded_reviews(reviews: "list[tuple[str, str]]", section_text: str) -> "list[tuple[str, str]]":
    """The review runs (id, type) without an item `- <id> · <type> · <verdict> · <adopted/rejected>` in the section:
    a normalized list item opening with `- <id> · `, four or more ` · ` cells, the third and fourth not placeholders."""
    items = [normalize(item) for item in items_of(section_text.split("\n"))]
    def recorded(rid):
        cells = [item[2:].split(" · ") for item in items if item.startswith(f"- {rid} · ")]
        return any(len(c) >= 4 and not is_placeholder(c[2]) and not is_placeholder(c[3]) for c in cells)
    return [(rid, kind) for rid, kind in reviews if not recorded(rid)]


def quote_line(text: str, ts: str) -> str:
    """`「<text>」 (HH:MM:SSZ)`; past QUOTE_MAX_CHARS the text is its first QUOTE_HEAD_CHARS characters, `…` and its
    last QUOTE_EDGE_CHARS, QUOTE_MAX_CHARS in all, so the line as shown still quotes the message."""
    n = normalize(text)
    shown = n if len(n) <= QUOTE_MAX_CHARS else n[:QUOTE_HEAD_CHARS] + "…" + n[-QUOTE_EDGE_CHARS:]
    m = TIME_RE.search(ts)
    return f"「{shown}」" + (f" ({m.group(1)}Z)" if m else "")


def shown_quotes(msgs: "list[tuple[str, str]]") -> "list[str]":
    """quote_line for the first SHOWN_MAX messages, then `… and N more`."""
    out = [quote_line(text, ts) for text, ts in msgs[:SHOWN_MAX]]
    if len(msgs) > SHOWN_MAX:
        out.append(f"… and {len(msgs) - SHOWN_MAX} more")
    return out


def elapsed_ms(ts: "str | None") -> "int | None":
    """Milliseconds from an ISO timestamp to now; None when it does not parse, has no zone, or lies ahead."""
    try:
        ms = int((datetime.now(timezone.utc) - datetime.fromisoformat(ts.replace("Z", "+00:00"))).total_seconds() * 1000)
    except (AttributeError, TypeError, ValueError):
        return None
    return ms if ms >= 0 else None


def writer_session() -> "str | None":
    """This session's id when the checker runs on the writing side: CLAUDE_CODE_SESSION_ID is a UUID and the
    caller is not handoff_state.py."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not SESSION_ID.fullmatch(sid) or os.environ.get("HANDOFF_CALLER") == RESUME_CALLER:
        return None
    return sid


def session_failures(lines: "list[str]", session_id: str) -> "list[str]":
    """The head carries `**Session:** <this session's id>`."""
    if head_value(lines, SESSION_RE) != session_id:
        return [f"**Session:** must be this session's id {session_id}"]
    return []


def handoff_gates(session_id: str, lines: "list[str]", handoff_path: "Path | str | None" = None) -> dict:
    """The transcript gates of a handoff file on the session's transcript (new-format-spec section 21), the baseline
    being handoff_baseline's for `handoff_path` (the last /handoff input without one):
    `after` and `before`, the messages After Handoff and Before Handoff do not quote, as (text, timestamp); `targets`,
    every message Before Handoff must record as (text, quote cut, timestamp); `reviews`,
    the review runs Reviews does not record, as (id, type); `msg_reason` and `review_reason`, why either side was not
    checked, else None; `review_note`, why a review launch went uncounted, else None; and the run-log counts
    `after_lines`, `before_lines`, `before_unrelated`, `reviews_found`, `reviews_recorded` (None for a side not
    checked) with `baseline_ts`. Never raises."""
    empty = {"after": [], "before": [], "targets": [], "reviews": [], "after_lines": None, "before_lines": None,
             "before_unrelated": None, "reviews_found": None, "reviews_recorded": None, "baseline_ts": None,
             "review_note": None}
    try:
        if len(transcript_copies(session_id, config_first=True)) > 1:
            return dict(empty, msg_reason=COPIES_REASON, review_reason=COPIES_REASON)
        transcript, base = find_transcript(session_id), None
        if transcript is not None and handoff_path is not None:
            try:
                base = handoff_baseline(transcript, handoff_forms(handoff_path))[0]
            except OSError:  # read_session names the reason
                pass
        got = read_session(transcript, base)
        out = dict(empty, msg_reason=got["msg_reason"], review_reason=got["review_reason"], baseline_ts=got["baseline_ts"],
                   review_note=got["review_note"])
        if not got["msg_reason"]:
            targets = out["targets"] = got["before"] + got["args"]
            out["after"] = match_quotes(got["after"], section_body(lines, AFTER_SECTION) or "")[0]
            out["before"], out["before_unrelated"] = match_quotes(
                targets, section_body(lines, BEFORE_SECTION) or "", reflect_titles(lines))
            out["after_lines"], out["before_lines"] = len(got["after"]), len(targets)
        if not got["review_reason"]:
            out["reviews"] = unrecorded_reviews(got["reviews"], section_body(lines, REVIEWS_SECTION) or "")
            out["reviews_found"] = len(got["reviews"])
            out["reviews_recorded"] = len(got["reviews"]) - len(out["reviews"])
        return out
    except Exception:
        return dict(empty, msg_reason="transcript format unknown", review_reason="transcript format unknown")


def after_handoff_check(session_id: str, lines: "list[str]") -> "tuple[list[tuple[str, str]], str | None]":
    """(messages after the last /handoff missing from After Handoff, None), or ([], why they were not checked)."""
    gates = handoff_gates(session_id, lines)
    return ([], gates["msg_reason"]) if gates["msg_reason"] else (gates["after"], None)


# --- work after the last /handoff input (m4-after-handoff-plan.md section 3) ---------------------------------
WORK_SECTION = "Work After Handoff"
WORK_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
WORK_SCRIPT_RE = re.compile(r"(?:^|[/\\])(?:handoff_state|check_handoff|run_report)\.py$")  # the procedure's scripts, by end name
INTERPRETER_RE = re.compile(r"^(?:python[0-9.]*|pypy[0-9.]*|py|devenv-py|uv|uvx|run)$")  # words that run the script after them
INTERPRETER_VALUE_OPTS = ("--directory", "--project", "--with", "--python", "-p", "--from", "-w", "-X", "-W")
NEUTRAL_COMMANDS = ("cd", "pushd", "popd", "export", "set", "unset", "true", ":")  # a background call of only these runs nothing
WORK_SCRATCH = "tmp"  # a directory component exactly this: drafts and helpers of the handoff (limit: real work there is missed)
TASK_ID_RE = re.compile(r"<task-id>([^<\s]+)</task-id>")
TEAMMATE_RE = re.compile(r'^\s*Another Claude session sent a message:\s*<teammate-message teammate_id="([^"]+)"[^>]*>(.*)',
                         re.S)
PROTOCOL_TYPES = ("shutdown_request", "shutdown_response", "shutdown_approved", "shutdown_rejected",
                  "plan_approval_request", "plan_approval_response")
JSON_TYPE_RE = re.compile(r'^\s*\{\s*"type"\s*:\s*"([a-z_]+)"')
IDLE_RESULT_RE = re.compile(r'"(?:result|summary)"\s*:\s*"[^"]')
RESULT_TAG_RE = re.compile(r"<(result|summary)>(.*?)</\1>", re.S)
BASELINE_NOTE = "baseline not confirmed, last /handoff input used"
RESULT_TOOLS = ("Agent", "Workflow", "Bash", "Monitor")  # the tools whose result carries an id the check needs
RESULT_KEYS = ("agentId", "runId", "backgroundTaskId", "taskId")
SCHEDULE_KEY_CHARS = 60
SHELL_RESERVED = ("if", "then", "else", "elif", "fi", "for", "do", "done", "while", "until", "!", "{", "}")
SHELLS = ("bash", "sh", "zsh", "dash", "ksh")  # `<shell> -c '<command>'` is read again
HEREDOC_RE = re.compile(r"<<-?[ \t]*(?:'([^']*)'|\"([^\"]*)\"|\\?([A-Za-z_][A-Za-z0-9_]*))")
REDIRECT_RE = re.compile(r"^(?:\d*|&)>{1,2}\|?(.*)$")
NULL_TARGETS = ("/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty")
GIT_SKIP_OPTS = ("-C", "-c", "--git-dir", "--work-tree")  # global options that take the next word as their value
SUDO_VALUE_OPTS = ("-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U")
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
DRY_RUN = ("-n", "--dry-run")
GIT_BRANCH_WRITE = ("-d", "-D", "-m", "-M", "-c", "-C", "-f", "--delete", "--move", "--copy", "--force")
GIT_BRANCH_READ = ("-l", "--list", "--show-current", "--contains", "--merged", "--no-merged", "-a", "-r", "-v", "-vv")
GIT_TAG_READ = ("-l", "--list", "-v", "--verify", "--contains", "--points-at")
GIT_APPLY_READ = ("--check", "--stat", "--numstat", "--summary")
# section 3.4: git subcommands that change state, each with the test that makes one call read-only
GIT_READ = {
    "commit": lambda a: "--dry-run" in a, "push": lambda a: any(x in DRY_RUN for x in a),
    **{sub: (lambda a: False) for sub in ("pull", "merge", "rebase", "reset", "cherry-pick", "revert", "am",
                                          "checkout", "switch", "restore")},
    "stash": lambda a: bool(a) and a[0] in ("list", "show"),
    "tag": lambda a: not a or any(x in GIT_TAG_READ for x in a),
    "branch": lambda a: not any(x in GIT_BRANCH_WRITE for x in a) and (
        not [x for x in a if not x.startswith("-")] or any(x in GIT_BRANCH_READ for x in a)),
    "apply": lambda a: any(x in GIT_APPLY_READ for x in a),
    "worktree": lambda a: not a or a[0] == "list",
    **{sub: (lambda a: any(x in DRY_RUN for x in a)) for sub in ("add", "clean", "rm", "mv")},
}


def shell_pieces(command: str) -> "list[str]":
    """The simple commands of a shell command line, split on unquoted `&&` `||` `;` `|` `&` newline `(` `)`. Quoted
    text stays whole, a `#` comment and a here-document body are left out, and `>&` `&>` `2>&1` stay redirects."""
    pieces, cur, heredocs, quote, i, n = [], [], [], None, 0, len(command)

    def flush():
        piece = "".join(cur).strip()
        if piece:
            pieces.append(piece)
        cur.clear()

    while i < n:
        c = command[i]
        if quote:
            cur.append(c)
            if c == "\\" and quote == '"' and i + 1 < n:
                cur.append(command[i + 1])
                i += 1
            elif c == quote:
                quote = None
            i += 1
        elif c in "'\"":
            quote = c
            cur.append(c)
            i += 1
        elif c == "\\" and i + 1 < n:
            if command[i + 1] != "\n":  # a line continuation joins the lines
                cur.append(command[i:i + 2])
            i += 2
        elif c == "#" and (not cur or cur[-1].isspace()):
            j = command.find("\n", i)
            i = n if j < 0 else j
        elif command.startswith("<<", i) and not command.startswith("<<<", i) and HEREDOC_RE.match(command, i):
            m = HEREDOC_RE.match(command, i)
            heredocs.append(next(g for g in m.groups() if g is not None))
            cur.append(m.group(0))
            i = m.end()
        elif c == "\n":
            flush()
            i += 1
            for delim in heredocs:  # the body lines up to each delimiter line are data, not commands
                while i < n:
                    j = command.find("\n", i)
                    j = n if j < 0 else j
                    line, i = command[i:j], j + 1
                    if line.strip() == delim:
                        break
            heredocs = []
        elif c in ";|&()":
            if c == "&" and ((cur and cur[-1] in "<>") or command[i + 1:i + 2] == ">"):
                cur.append(c)  # >&2, 2>&1, &> file
            elif c == "|" and cur and cur[-1] == ">":
                cur.append(c)  # >| file
            else:
                flush()
            i += 1
        else:
            cur.append(c)
            i += 1
    flush()
    return pieces


def split_words(piece: str) -> "list[str]":
    try:
        return shlex.split(piece)
    except ValueError:
        return piece.split()


def skip_options(words: "list[str]", valued: "tuple[str, ...]") -> "list[str]":
    """`words` past its leading options, the `valued` ones with their value."""
    while words and words[0].startswith("-") and words[0] != "-":
        words = words[2:] if words[0] in valued else words[1:]
    return words


def command_words(words: "list[str]") -> "list[str]":
    """The words of a simple command from the command word on: shell reserved words, `VAR=value` words and the
    wrappers env, timeout, nice, nohup, time, exec, command and sudo (with their options and values) are skipped.
    Empty when nothing runs (`command -v`)."""
    while words:
        word = words[0]
        if word in SHELL_RESERVED or ENV_ASSIGN_RE.match(word):
            words = words[1:]
        elif word == "env":
            words = words[1:]
            while words and (words[0].startswith("-") or ENV_ASSIGN_RE.match(words[0])):
                opt = words[0]
                if opt in ("-u", "--unset", "-C", "--chdir"):
                    words = words[2:]
                elif opt in ("-S", "--split-string"):
                    words = split_words(words[1]) + words[2:] if len(words) > 1 else []
                elif opt.startswith("-S") or opt.startswith("--split-string="):
                    words = split_words(opt.split("=", 1)[1] if opt.startswith("--") else opt[2:]) + words[1:]
                elif opt == "--":
                    words = words[1:]
                    break
                else:
                    words = words[1:]
        elif word == "timeout":
            words = skip_options(words[1:], ("-k", "--kill-after", "-s", "--signal"))[1:]  # then the duration
        elif word == "nice":
            words = skip_options(words[1:], ("-n", "--adjustment"))
        elif word in ("nohup", "time", "exec"):
            words = skip_options(words[1:], ("-a",))
        elif word == "command":
            if any(w in ("-v", "-V") for w in words[1:2]):
                return []
            words = skip_options(words[1:], ())
        elif word == "sudo":
            words = skip_options(words[1:], SUDO_VALUE_OPTS)
        else:
            break
    return words


def shell_c_string(words: "list[str]") -> "str | None":
    """The command string of `bash|sh|zsh … -c '<command>'` (also `-lc`, `-ec`), else None."""
    if not words or words[0].rsplit("/", 1)[-1] not in SHELLS:
        return None
    i = 1
    while i < len(words) and words[i].startswith(("-", "+")) and words[i] not in ("-", "--"):
        if words[i].startswith("-") and not words[i].startswith("--") and "c" in words[i][1:]:
            return words[i + 1] if i + 1 < len(words) else None
        i += 2 if words[i] in ("-o", "+o", "-O", "+O") else 1
    return None


def simple_commands(command: str, depth: int = 0) -> "list[list[str]]":
    """The command words (command_words) of each simple command in a Bash command, a `<shell> -c` string read
    again (up to 3 levels)."""
    out = []
    for piece in shell_pieces(command):
        words = command_words(split_words(piece))
        inner = shell_c_string(words) if depth < 3 else None
        if inner is not None:
            out.extend(simple_commands(inner, depth + 1))
        elif words:
            out.append(words)
    return out


def is_script_run(words: "list[str]") -> bool:
    """True when a simple command runs a handoff script: its command word is one (by end name), or an interpreter
    (python, devenv-py, uv run …) whose first argument that is not an option is one. `-m` and `-c` run no script."""
    i = 0
    while i < len(words):
        if WORK_SCRIPT_RE.search(words[i]):
            return True
        if not INTERPRETER_RE.match(words[i].rsplit("/", 1)[-1]):
            return False
        i += 1
        while i < len(words) and words[i].startswith("-"):
            if words[i] in ("-m", "-c"):
                return False
            i += 2 if words[i] in INTERPRETER_VALUE_OPTS else 1
    return False


def git_change(words: "list[str]") -> "tuple[str, list[str]] | None":
    """(subcommand, arguments) when a simple command's words are a git call that changes state (section 3.4).
    Global options before the subcommand are skipped: the GIT_SKIP_OPTS ones with their value, and any other word
    starting with `-` (`--opt=value`, `--no-pager`)."""
    if not words or words[0].rsplit("/", 1)[-1] != "git":
        return None
    i = 1
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in GIT_SKIP_OPTS else 1
    if i >= len(words):
        return None
    sub, args = words[i], words[i + 1:]
    read_only = GIT_READ.get(sub)
    return (sub, args) if read_only is not None and not read_only(args) else None


def git_changes(command: str) -> "list[tuple[str, list[str]]]":
    """(subcommand, arguments) of each git call in a Bash command that changes state (simple_commands, git_change)."""
    return [change for change in map(git_change, simple_commands(command)) if change]


def raw_words(piece: str) -> "list[str]":
    """The words of a simple command as written, quotes and backslashes kept: split on unquoted whitespace."""
    words, cur, quote, i, n = [], [], None, 0, len(piece)
    while i < n:
        c = piece[i]
        if quote:
            cur.append(c)
            if c == "\\" and quote == '"' and i + 1 < n:
                cur.append(piece[i + 1])
                i += 1
            elif c == quote:
                quote = None
        elif c in "'\"":
            quote = c
            cur.append(c)
        elif c == "\\" and i + 1 < n:
            cur.append(piece[i:i + 2])
            i += 1
        elif c.isspace():
            if cur:
                words.append("".join(cur))
                cur = []
        else:
            cur.append(c)
        i += 1
    if cur:
        words.append("".join(cur))
    return words


def unquote(word: str) -> str:
    """A raw word with its quotes removed, as the shell passes it on; the word itself when it does not parse."""
    try:
        got = shlex.split(word)
    except ValueError:
        return word
    return got[0] if len(got) == 1 else word


def shell_writes(command: str, depth: int = 0) -> "list[tuple[str, bool, bool]]":
    """(target as written, written whole, by a simple command that runs a handoff script) for each file a Bash
    command writes. A redirect is read on the words before quotes are removed (`grep '>' F` writes nothing): `>`,
    `>|` and `&>` write whole, `>>` appends, a `>&n` duplicate is left out. `tee` writes the words that are not
    redirects or options, whole unless `-a`. A `<shell> -c` string is read again (up to 3 levels)."""
    out = []
    for piece in shell_pieces(command):
        raw, words, targets, i = raw_words(piece), [], [], 0
        while i < len(raw):
            m = REDIRECT_RE.match(raw[i])
            if not m:
                words.append(unquote(raw[i]))
                i += 1
                continue
            target = m.group(1)
            append = ">>" in raw[i][:len(raw[i]) - len(target)]
            if not target and i + 1 < len(raw):
                i += 1
                target = raw[i]
            if target and not target.startswith("&"):
                targets.append((unquote(target), not append))
            i += 1
        run = command_words(words)
        inner = shell_c_string(run) if depth < 3 else None
        if inner is not None:
            out += shell_writes(inner, depth + 1)
        elif run and run[0].rsplit("/", 1)[-1] == "tee":
            append = any(w == "--append" or (w[:1] == "-" and w[1:2] != "-" and "a" in w[1:]) for w in run[1:])
            targets += [(w, not append) for w in run[1:] if not w.startswith("-")]
        script = is_script_run(run)
        out += [(target, whole, script) for target, whole in targets]
    return out


def call_writes(given: dict, tool: str) -> "list[tuple[str, bool, bool]]":
    """shell_writes for one tool call, NULL_TARGETS left out: a Write (whole), Edit, MultiEdit or NotebookEdit
    (not whole) by its path, a Bash call by its redirects and `tee`; nothing for any other call."""
    if tool in WORK_TOOLS:
        target = given.get("file_path") or given.get("notebook_path")
        return [(target, tool == "Write", False)] if isinstance(target, str) and target else []
    if tool == "Bash" and isinstance(given.get("command"), str):
        return [w for w in shell_writes(given["command"]) if w[0] not in NULL_TARGETS]
    return []


def handoff_forms(handoff_path: "Path | str") -> "set[str]":
    """The full paths the handoff file is written by: absolute as given, and with links resolved."""
    path = Path(str(handoff_path)).expanduser()
    forms = {clean_path(str(path.absolute()))}
    try:
        forms.add(clean_path(str(path.resolve())))
    except (OSError, RuntimeError):
        pass
    return forms


def is_handoff_target(target: str, forms: "set[str]", cwd: str) -> bool:
    """True when a written path is the handoff file by its full path (`~/` and `$HOME/` expanded, a relative path
    taken from cwd); another folder's file of the same name is not."""
    t = full_target(target, cwd)
    if t in forms:
        return True
    try:
        return clean_path(str(Path(t).resolve())) in forms
    except (OSError, RuntimeError, ValueError):
        return False


def handoff_writes(given: dict, tool: str, forms: "set[str]", cwd: str) -> "tuple[bool, bool]":
    """(the call writes the handoff file, the call writes something else) for one tool call (call_writes)."""
    hits = [is_handoff_target(target, forms, cwd) for target, _, _ in call_writes(given, tool)]
    return any(hits), not all(hits)


def full_target(target: str, cwd: str) -> str:
    """A written path as a full path: `~/` and `$HOME/` expanded, a relative path taken from cwd, clean_path."""
    t = target.strip()
    home = str(Path.home()).rstrip("/")
    for prefix in ("~/", "$HOME/", "${HOME}/"):
        if t.startswith(prefix):
            t = f"{home}/{t[len(prefix):]}"
    if not is_absolute_path(t) and cwd:
        t = f"{cwd.rstrip('/')}/{t}"
    return clean_path(t)


def is_lane_procedure_write(target: str, cwd: str, script: bool, place: "str | None" = None) -> bool:
    """A writer lane's write that is the procedure's own, not another write (section 3.3): under this home's
    ~/.claude/handoffs/ or, with `place`, under the handoff folder of this file's project (`<Toplevel>/.devenv-handoff`)
    (history, results, the design file kept there), a path with a directory component exactly
    WORK_SCRATCH (`/tmp` included), or a redirect of a simple command that runs a handoff script."""
    if script:
        return True
    full = full_target(target, cwd)
    if place is not None and full.startswith(place + "/") and ".." not in full.split("/"):
        return True
    homes = {clean_path(str(Path.home())).rstrip("/")}
    try:
        homes.add(clean_path(str(Path.home().resolve())).rstrip("/"))  # a home reached through a link
    except (OSError, RuntimeError):
        pass
    if any(full.startswith(home + "/.claude/handoffs/") for home in homes):
        return True
    return WORK_SCRATCH in full.split("/")[:-1]


def failed_calls(rec: dict) -> "list[str]":
    """The tool_use ids of a user record's tool_result blocks that report a call which did not run: an error
    result other than a shell's `Exit code N` (a hook or permission refusal, a tool error)."""
    message = rec.get("message") if rec.get("type") == "user" else None
    content = message.get("content") if isinstance(message, dict) else None
    out = []
    for block in content if isinstance(content, list) else []:
        if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("is_error") is True \
                and isinstance(block.get("tool_use_id"), str):
            text = block.get("content")
            if not (text if isinstance(text, str) else content_text(text)).lstrip().startswith("Exit code"):
                out.append(block["tool_use_id"])
    return out


def result_ids(rec: dict) -> "list[str]":
    """The tool_use ids of a user record's tool_result blocks, whatever the result says."""
    message = rec.get("message") if rec.get("type") == "user" else None
    content = message.get("content") if isinstance(message, dict) else None
    return [block["tool_use_id"] for block in content if isinstance(content, list) and isinstance(block, dict)
            and block.get("type") == "tool_result" and isinstance(block.get("tool_use_id"), str)]


def lane_files(project: Path, lane: str) -> "list[Path]":
    """Every transcript of lane `lane` under the project's session folders: a lane that wrote while the session id
    changed has its records in two of them. [] for an id that is not a plain id."""
    return sorted(project.glob(f"*/subagents/agent-{lane}.jsonl")) if ID_RE.match(lane) else []


def handoff_names(forms: "set[str]") -> "re.Pattern[str]":
    """The full paths of the handoff file as a call may name them (`~/`, `$HOME/` and `${HOME}/` forms included),
    not followed by another path character (`<file>.bak` is another file)."""
    home = clean_path(str(Path.home())).rstrip("/")
    names = set(forms)
    for form in forms:
        if form.startswith(home + "/"):
            rest = form[len(home):]
            names |= {"~" + rest, "$HOME" + rest, "${HOME}" + rest}
    alts = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    return re.compile(f"(?:{alts})(?![\\w.\\-/])")


def names_handoff(value, names: "re.Pattern[str]") -> bool:
    """True when a string anywhere in a tool input names the handoff file (handoff_names)."""
    if isinstance(value, str):
        return names.search(value) is not None or names.search(value.replace("\\", "/")) is not None
    if isinstance(value, dict):
        return any(names_handoff(v, names) for v in value.values())
    if isinstance(value, list):
        return any(names_handoff(v, names) for v in value)
    return False


def whole_writes(given: dict, tool: str, forms: "set[str]", cwd: str) -> bool:
    """True when one tool call writes the handoff file whole (call_writes): a Write, or a `>` `>|` `&>` redirect
    or `tee` without `-a`, by full path."""
    return any(whole and is_handoff_target(target, forms, cwd) for target, whole, _ in call_writes(given, tool))


def lane_whole_write(sub: "Path | list[Path]", forms: "set[str]") -> bool:
    """True when a subagent transcript (or the transcripts of one lane, lane_files) holds a call that writes the
    handoff file whole (whole_writes) and whose result is not a failure (failed_calls). Its other writes do not
    matter."""
    calls, failed = [], set()
    try:
        for one in [sub] if isinstance(sub, Path) else sub:
            with one.open(encoding="utf-8", errors="replace") as f:
                for line in f:
                    if '"tool_use"' not in line and '"tool_result"' not in line:
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(rec, dict):
                        continue
                    failed.update(failed_calls(rec))
                    cwd = rec.get("cwd") if isinstance(rec.get("cwd"), str) else ""
                    calls += [tid for tid, tool, given in tool_uses(rec) if whole_writes(given, tool, forms, cwd)]
    except OSError:
        return False
    return any(tid not in failed for tid in calls)


def handoff_baseline(path: Path, forms: "set[str]") -> "tuple[int | None, str | None]":
    """(the 0-based index of the baseline among the transcript's /handoff inputs, how it was found) on one read,
    the same records counted as scan_transcript and read_work_window count them. `written`: the input the last call
    that writes the handoff file whole follows (whole_writes by the session, or the dispatch of a lane whose
    transcript holds one, lane_whole_write); an Edit, MultiEdit, `>>`, `tee -a`, a call whose result is a failure
    (failed_calls), and a Write of the session that has no result at all (the session ended on it) do not count. `named`: else the input the first call naming the file's full path follows
    (names_handoff; a checker run on the file counts). `last`: else the last input. (None, None) when the transcript
    has no /handoff input or is over TRANSCRIPT_MAX_BYTES (the callers say why). May raise OSError."""
    if path.stat().st_size > TRANSCRIPT_MAX_BYTES:
        return None, None
    names = handoff_names(forms)
    inputs, whole, failed, resulted, pending, named, cwd = 0, [], set(), set(), {}, None, ""
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if not any(key in line for key in TRANSCRIPT_KEYS):
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            cwd = rec["cwd"] if isinstance(rec.get("cwd"), str) else cwd
            if rec.get("type") == "assistant" and inputs:
                for tid, tool, given in tool_uses(rec):
                    if tool in ("Agent", "Workflow"):
                        pending[tid] = inputs - 1
                    if whole_writes(given, tool, forms, cwd):
                        whole.append((tid, inputs - 1, tool))
                    if named is None and names_handoff(given, names):
                        named = inputs - 1
            elif rec.get("type") == "user":
                failed.update(failed_calls(rec))
                resulted.update(result_ids(rec))
                for tid, result in tool_results(rec):
                    lane = result.get("agentId")
                    if tid in pending and isinstance(lane, str) and ID_RE.match(lane) and \
                            lane_whole_write(lane_files(path.parent, lane), forms):
                        whole.append((tid, pending[tid], "Agent"))
            if classify_record(rec) == "baseline":
                inputs += 1
    if not inputs:
        return None, None
    done = [seg for tid, seg, tool in whole if tid not in failed and (tool != "Write" or tid in resulted)]
    if done:
        return max(done), "written"
    if named is not None:
        return named, "named"
    return inputs - 1, "last"


def live_entries(lines: "list[str]") -> "list[tuple[str, str, str | None]]":
    """(field, bare name, id or None) of every Live item's `name` value (`<name> (<id>)`, a name without an id
    whole, backticks dropped), and of an inline `Live scheduled` value other than none. The other keys of a Live
    item (does, result, after-return and the rest) are plans and descriptions: they record nothing."""
    body = section_body(lines, "Session State")
    fields = session_fields(body) if body else {}
    out = []
    for label in LIVE_FIELDS:
        inline, rest = fields.get(label, ("", []))
        names = [item.get("name", "").strip() for item in live_items(rest)]
        value = inline.strip()
        if label == "Live scheduled" and value.strip("` ") and \
                value.strip("` ").lower().split("(")[0].strip() not in NONE_WORDS:
            names.append(value)
        for name in names:
            if not name or is_placeholder(name):
                continue
            lid = item_id(name)
            bare = (NAME_ID_RE.sub("", name) if lid else name).strip().strip("` ").replace("`", "")
            out.append((label, bare, lid))
    return out


def live_pairs(lines: "list[str]") -> "list[tuple[str, str]]":
    """(name, id) of every Live item named `<name> (<id>)`."""
    return [(bare, lid) for _, bare, lid in live_entries(lines) if lid and bare]


def path_forms(path: str, cwd: str) -> "set[str]":
    """The forms a write item may name a path by: as given, `~/…`, relative to the session's cwd, or its last two
    components (a file name alone is not enough)."""
    forms = {path}
    home = str(Path.home())
    if path.startswith(home.rstrip("/") + "/"):
        forms.add("~" + path[len(home.rstrip("/")):])
    if cwd and path.startswith(cwd.rstrip("/") + "/"):
        forms.add(path[len(cwd.rstrip("/")) + 1:])
    parts = path.rstrip("/").split("/")
    if len(parts) >= 2 and parts[-2]:
        forms.add("/".join(parts[-2:]))
    return {f for f in forms if f}


def is_procedure_write(path: str, handoff_name: str, place: "str | None" = None) -> bool:
    """A write of the handoff procedure (section 3.3): under ~/.claude/handoffs/, with `place` under the handoff
    folder of this file's project (`<Toplevel>/.devenv-handoff`; another project's folder is not), the handoff file's
    own name, or a directory component exactly WORK_SCRATCH."""
    clean = clean_path(path)
    if "/.claude/handoffs/" in clean:  # ~/.claude/handoffs/… and every absolute form of it
        return True
    if place is not None and clean.startswith(place + "/") and ".." not in clean.split("/"):
        return True
    parts = clean.split("/")
    return parts[-1] == handoff_name or WORK_SCRATCH in parts[:-1]


def teammate_return(text: str) -> "str | None":
    """The lane name of a teammate message that is a return: a JSON message that is not a protocol message, and an
    idle_notification only with a non-empty result or summary. A plain-text message (a question, an FYI) is not a
    return and does not close the lane's round. None for anything else."""
    m = TEAMMATE_RE.match(text)
    if not m:
        return None
    body = m.group(2)
    kind = JSON_TYPE_RE.match(body)
    kind = kind.group(1) if kind else None
    if kind is None or kind in PROTOCOL_TYPES or (kind == "idle_notification" and not IDLE_RESULT_RE.search(body)):
        return None
    return m.group(1)


def is_protocol(message) -> bool:
    """A SendMessage `message` that is a protocol message (a dict or a JSON string of a PROTOCOL_TYPES type)."""
    if isinstance(message, dict):
        return message.get("type") in PROTOCOL_TYPES
    m = JSON_TYPE_RE.match(message) if isinstance(message, str) else None
    return bool(m) and m.group(1) in PROTOCOL_TYPES


def return_of(rec: dict) -> "tuple[str, str | None] | None":
    """(lane key, its id when the record gives one) of a record that is a return: a task notification (user record
    or queued attachment) by its task id, a teammate return (teammate_return) by the lane name. None otherwise."""
    if rec.get("type") == "user":
        origin = rec.get("origin")
        text = record_text(rec)
        if isinstance(origin, dict) and origin.get("kind") == "task-notification":
            m = TASK_ID_RE.search(text)
            return (m.group(1), m.group(1)) if m else None
        if not isinstance(origin, dict):
            name = teammate_return(text)
            return (name, None) if name else None
        return None
    if rec.get("type") == "attachment":
        att = rec.get("attachment")
        origin = att.get("origin") if isinstance(att, dict) else None
        if isinstance(att, dict) and att.get("type") == "queued_command" and isinstance(origin, dict) \
                and origin.get("kind") == "task-notification":
            m = TASK_ID_RE.search(content_text(att.get("prompt")))
            return (m.group(1), m.group(1)) if m else None
    return None


def return_body(rec: dict) -> str:
    """What a return says, normalized: a teammate message's JSON `result`, else its `summary`, else its whole body;
    a task notification's `<result>`, else its `<summary>`, else its whole text."""
    text = record_text(rec)
    m = TEAMMATE_RE.match(text)
    if m:
        try:
            obj = json.JSONDecoder().raw_decode(m.group(2).lstrip())[0]
        except ValueError:
            obj = None
        said = [obj.get(k) for k in ("result", "summary")] if isinstance(obj, dict) else []
        return normalize(next((v for v in said if isinstance(v, str) and v.strip()), m.group(2)))
    tags = dict(RESULT_TAG_RE.findall(text))
    return normalize(tags.get("result") or tags.get("summary") or text)


def lane_writes(sub: "Path | list[Path]", forms: "set[str]", place: "str | None" = None) -> bool:
    """True when a subagent transcript (or the transcripts of one lane, lane_files) is the writer lane (section
    3.3): it writes the handoff file by its full path, every other write it makes (Write, Edit, MultiEdit,
    NotebookEdit, a Bash redirect or `tee`) is the procedure's own (is_lane_procedure_write, `place` passed on), and none of its Bash calls is a git call that changes state. Reading or naming the
    file does not count; a write by another command (python, cp, mv, sed -i) is not seen."""
    wrote = False
    try:
        for one in [sub] if isinstance(sub, Path) else sub:
            with one.open(encoding="utf-8", errors="replace") as f:
                for line in f:
                    if '"tool_use"' not in line:
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(rec, dict):
                        continue
                    cwd = rec.get("cwd") if isinstance(rec.get("cwd"), str) else ""
                    for _, tool, given in tool_uses(rec):
                        if tool == "Bash" and isinstance(given.get("command"), str) and git_changes(given["command"]):
                            return False
                        for target, _, script in call_writes(given, tool):
                            if is_handoff_target(target, forms, cwd):
                                wrote = True
                            elif not is_lane_procedure_write(target, cwd, script, place=place):
                                return False
    except OSError:
        return False
    return wrote


def tool_uses(rec: dict) -> "list[tuple[str, str, dict]]":
    """(tool_use id, tool name, input) of each tool_use block of an assistant record."""
    message = rec.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    out = []
    for block in content if isinstance(content, list) else []:
        if isinstance(block, dict) and block.get("type") == "tool_use" and isinstance(block.get("name"), str):
            given = block.get("input")
            out.append((block.get("id") if isinstance(block.get("id"), str) else "", block["name"],
                        given if isinstance(given, dict) else {}))
    return out


def tool_results(rec: dict) -> "list[tuple[str, dict]]":
    """(tool_use id, toolUseResult) of each tool_result block of a user record whose toolUseResult is a dict."""
    message = rec.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    result = rec.get("toolUseResult")
    if not isinstance(result, dict):
        return []
    return [(block["tool_use_id"], result) for block in (content if isinstance(content, list) else [])
            if isinstance(block, dict) and block.get("type") == "tool_result" and isinstance(block.get("tool_use_id"), str)]


def read_work_window(path: Path, forms: "set[str]", is_writer=None) -> dict:
    """One pass over a transcript after handoff_baseline has found the baseline /handoff input (`is_writer` is
    unused, kept for older callers). Gives the records after the baseline (`window`, later /handoff inputs
    included), the Agent name -> agent id map as of the baseline (`ids`), every (name, agent id) pair of the
    transcript (`pairs`), each tool_use id's toolUseResult (`results`), the ids of the calls that did not run
    (`failed`, failed_calls), the lane events before the baseline as (kind, key, id or None, return body or "")
    (`before`), the session's cwd (`cwd`), BASELINE_NOTE when the baseline is the last of two or more inputs only
    because nothing confirmed one (`note`, else None; a Skill call right after a typed /handoff record is one input
    with it), and why the transcript cannot be judged (`reason`, else
    None)."""
    found = {"window": [], "ids": {}, "pairs": set(), "results": {}, "failed": set(), "before": [], "cwd": "",
             "note": None, "reason": None}
    try:
        if path.stat().st_size > TRANSCRIPT_MAX_BYTES:
            return dict(found, reason="transcript too large")
        base, how = handoff_baseline(path, forms)
        window, events, ids, pairs, results, failed = [], [], {}, set(), {}, set()
        cwd, pending, human, inputs, at_base = "", {}, False, 0, ({}, 0)
        distinct, typed = 0, False  # /handoff inputs, a Skill call right after the typed record being one with it
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                if not any(key in line for key in TRANSCRIPT_KEYS):
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                human = human or (rec.get("type") == "user" and isinstance(rec.get("origin"), dict))
                if not cwd and isinstance(rec.get("cwd"), str):
                    cwd = rec["cwd"]
                if rec.get("type") == "assistant":
                    for tid, tool, given in tool_uses(rec):
                        if tool in RESULT_TOOLS:
                            pending[tid] = (tool, given.get("name") if tool == "Agent" and isinstance(given.get("name"), str) else None)
                        elif tool == "SendMessage" and isinstance(given.get("to"), str) and not is_protocol(given.get("message")):
                            events.append(("send", given["to"], None, ""))
                elif rec.get("type") == "user":
                    failed.update(failed_calls(rec))
                    for tid, result in tool_results(rec):
                        if tid not in pending:
                            continue
                        tool, name = pending.pop(tid)
                        results[tid] = {k: result[k] for k in RESULT_KEYS if isinstance(result.get(k), str)}
                        aid = results[tid].get("agentId") or results[tid].get("runId")
                        if tool in ("Agent", "Workflow") and aid:
                            events.append(("agent", aid, aid, ""))
                            if name:
                                ids[name] = aid
                                pairs.add((name, aid))
                got = return_of(rec)
                if got:
                    events.append(("return", got[0], got[1], return_body(rec)))
                if base is not None and inputs > base:
                    window.append(rec)
                label = classify_record(rec)
                if label == "baseline":
                    if inputs == base:
                        at_base = (dict(ids), len(events))
                    inputs += 1
                    distinct += not (rec.get("type") == "assistant" and typed)
                    typed = rec.get("type") == "user"
                elif label == "message":
                    typed = False
        if not human:
            return dict(found, reason="transcript format unknown")
        if base is None:
            return dict(found, reason="no /handoff input in transcript")
        return {"window": window, "ids": at_base[0], "pairs": pairs, "results": results, "failed": failed,
                "before": events[:at_base[1]], "cwd": cwd, "note": BASELINE_NOTE if how == "last" and distinct > 1 else None,
                "reason": None}
    except OSError:
        return dict(found, reason="transcript unreadable")
    except Exception as exc:  # a record shape this code does not know: the work check steps aside, naming why
        return dict(found, reason=f"transcript format unknown ({type(exc).__name__})")


def work_items(rec: dict, results: dict, handoff_name: str,
               failed: "set[str] | frozenset" = frozenset(),
               place: "str | None" = None) -> "list[tuple[str, str, set, str]]":
    """(kind, shown key, other keys, aux) per work item a window record holds (section 3.1). aux is the lane key of
    a return or a SendMessage, the `name` of an Agent call (empty when it has none), a runner's description, else
    "". The other keys are the ids a call result or a task notification gives. An Agent or Workflow call whose id
    is in `failed` never launched and is no item. `place` goes to is_procedure_write."""
    out = []
    got = return_of(rec)
    if got:
        return [("return", got[0], {got[1]} if got[1] else set(), got[0])]
    if rec.get("type") != "assistant":
        return out
    for tid, tool, given in tool_uses(rec):
        result = results.get(tid, {})
        if tool in ("Agent", "Workflow"):
            if tid in failed:
                continue
            name = given.get("name") if isinstance(given.get("name"), str) and given.get("name") else None
            shown = name or (given.get("subagent_type") if isinstance(given.get("subagent_type"), str) else None) \
                or tool.lower()
            extra = {v for v in (result.get("agentId"), result.get("runId")) if isinstance(v, str) and v}
            out.append(("agent", shown, extra, name or ""))
        elif tool == "SendMessage":
            to = given.get("to")
            if isinstance(to, str) and to and not is_protocol(given.get("message")):
                out.append(("send", to, set(), to))
        elif tool in WORK_TOOLS:
            path = given.get("file_path") or given.get("notebook_path")
            if isinstance(path, str) and path and not is_procedure_write(path, handoff_name, place=place):
                out.append(("write", path, set(), ""))
        elif tool == "Bash":
            command = given.get("command") if isinstance(given.get("command"), str) else ""
            runs = [words for words in simple_commands(command) if not is_script_run(words)]
            if given.get("run_in_background") is True and (
                    not command.strip() or any(words[0] not in NEUTRAL_COMMANDS for words in runs)):
                out.append(runner_item(given, result, command))
            for sub, args in filter(None, map(git_change, runs)):
                extra = {args[1]} if sub == "worktree" and len(args) > 1 else set()
                out.append(("git", sub, extra, ""))
        elif tool == "Monitor":
            out.append(runner_item(given, result, ""))
        elif tool == "CronCreate" or (tool == "ScheduleWakeup" and not given.get("stop") and not given.get("noop")):
            what = next((v for v in (given.get("reason"), given.get("prompt")) if isinstance(v, str) and v.strip()), tool)
            out.append(("scheduled", normalize(what)[:SCHEDULE_KEY_CHARS], set(), ""))
    return out


def runner_item(given: dict, result: dict, command: str) -> "tuple[str, str, set, str]":
    """A runner keyed by its background id, else its description or command; its id as the other key and its
    description as aux."""
    bid = result.get("backgroundTaskId") or result.get("taskId")
    desc = normalize(given.get("description"))[:SCHEDULE_KEY_CHARS] if isinstance(given.get("description"), str) else ""
    if isinstance(bid, str) and bid:
        return ("runner", bid, {bid}, desc)
    return ("runner", desc or normalize(command or "runner")[:SCHEDULE_KEY_CHARS], set(), desc)


def work_after_handoff(session_id: str, handoff_path: "Path | str", lines: "list[str]", labels: bool = False,
                       notes: "list[str] | None" = None) -> "tuple[list[tuple[str, str, str]], str | None]":
    """(work after the baseline /handoff input that the file does not record, as (kind, key, timestamp) in
    transcript order, None), or ([], why it was not checked). The baseline is handoff_baseline's; when it is the
    last of two or more inputs only because nothing confirmed one, BASELINE_NOTE is appended to `notes`. Work is a
    return, a dispatch (Agent, Workflow, SendMessage), a
    write (Write, Edit, a git call that changes state), a runner or a schedule; the handoff procedure's own calls are
    left out (section 3.3). A dispatch and a runner are recorded by the `name` value of a Live item (`<name> (<id>)`):
    when both the item and the call carry an id, by the id alone, else by the name. A return the same way, or by an
    id among the `Closed (pointers)` keys, when it is that lane's first return and nothing was sent to the lane since
    the baseline; a lane whose last event before the baseline was a return has had its first return, and a notice of
    it with that return's body (return_body) is the same return, while another body is a new one. A schedule is
    recorded by a `Live scheduled` name equal to its key. Everything else is recorded by an item
    `- <kind> <key> …` of `## Work After Handoff`, one item per piece of work; backticks are ignored on both sides.
    With `labels`, the key of a lane or runner is shown as `<name> (<id>)` (also accepted as an item key). File times
    are never read. Never raises."""
    try:
        if len(transcript_copies(session_id, config_first=True)) > 1:
            return [], COPIES_REASON
        transcript = find_transcript(session_id)
        if transcript is None:
            return [], "transcript not found"
        handoff_name = Path(str(handoff_path)).name
        forms = handoff_forms(handoff_path)
        writer_cache: dict = {}
        top = head_value(lines, TOPLEVEL_RE)  # the handoff folder of this file's project: its writes are the procedure's
        state = state_module()
        try:
            parts = state.devenv_state().PLACE_PARTS if state is not None else None
        except Exception:
            parts = None
        place = clean_path(top).rstrip("/") + "/" + "/".join(parts) if parts and top and is_absolute_path(top) else None

        def is_writer(lane: "str | None") -> bool:
            if not lane:
                return False
            if lane not in writer_cache:
                subs = lane_files(transcript.parent, lane)
                writer_cache[lane] = bool(subs) and lane_writes(subs, forms, place=place)
            return writer_cache[lane]

        got = read_work_window(transcript, forms)
        if got["reason"]:
            return [], got["reason"]
        if got["note"] and notes is not None:
            notes.append(got["note"])
        entries = live_entries(lines)
        scheduled_keys = {normalize(bare).replace("`", "")[:SCHEDULE_KEY_CHARS] for label, bare, _ in entries
                          if label == "Live scheduled"} | {lid for label, _, lid in entries if label == "Live scheduled" and lid}
        closed = {key.strip("` ") for key in closed_keys(lines)}
        running = dict(got["ids"])  # lane name -> agent id, as of the baseline, then as the window dispatches
        for name, lid in live_pairs(lines):
            running.setdefault(name, lid)
        names_of: dict = {}
        for name, aid in set(got["pairs"]) | set(live_pairs(lines)):
            names_of.setdefault(aid, set()).add(name)

        def ident_of(key: str, given: "str | None") -> "str | None":
            return given or running.get(key) or (key if key in names_of else None)

        def live_match(ident: "str | None", names: "set[str]") -> bool:
            for _, bare, lid in entries:
                if lid and ident:
                    if lid == ident:
                        return True
                elif bare in names or (ident is not None and bare == ident):
                    return True
            return False

        last: dict = {}
        for kind, key, eid, body in got["before"]:  # a lane whose last event before the baseline is a return
            last[ident_of(key, eid) or key] = (kind, body)
        returned = {lane: body for lane, (kind, body) in last.items() if kind == "return"}
        seen: set = set()
        free = [normalize(item).replace("`", "") for item in items_of((section_body(lines, WORK_SECTION) or "").split("\n"))]
        free = [item for item in free if item.startswith("- ")]

        def take(kind: str, keys: "set[str]") -> bool:
            for i, item in enumerate(free):
                for key in keys:
                    head = f"- {kind} {normalize(key).replace('`', '')}" if key else f"- {kind}"
                    if item == head or item.startswith(head + " "):
                        free.pop(i)
                        return True
            return False

        def label_of(key: str, names: "set[str]", ident: "str | None") -> str:
            name = sorted(names - {ident})[0] if names - {ident} else ""
            return f"{name} ({ident})" if ident and name else key

        missing, sent, writers = [], set(), set()
        for rec in got["window"]:
            ts = message_time(rec)
            for kind, key, extra, aux in work_items(rec, got["results"], handoff_name, got["failed"], place=place):
                shown = key
                if kind == "agent":
                    ident = min(extra) if extra else None
                    if aux and ident:
                        running[aux] = ident
                        names_of.setdefault(ident, set()).add(aux)
                    if ident and is_writer(ident):
                        writers.add(ident)
                        continue
                    names = {aux} if aux else set()
                    shown = label_of(key, names, ident)
                    if live_match(ident, names) or take(kind, {key, shown} | extra):
                        continue
                elif kind in ("return", "send"):
                    ident = ident_of(aux, min(extra) if extra else None)
                    lane = ident or aux
                    if lane in writers or is_writer(ident):
                        continue
                    names = (names_of.get(ident, set()) if ident else set()) | ({aux} if aux != ident else set())
                    shown = label_of(key, names, ident)
                    keys = {key, lane, shown} | names
                    if kind == "send":
                        sent.add(lane)
                        if take(kind, keys):
                            continue
                    else:
                        resent = lane in sent
                        if lane in returned and not resent and return_body(rec) == returned[lane]:
                            continue  # the lane's last return before the baseline, noticed again
                        if lane in seen and not resent:
                            continue  # another notice of the same round
                        first = lane not in seen and lane not in returned
                        seen.add(lane)
                        sent.discard(lane)
                        if first and not resent and (live_match(ident, names) or keys & closed):
                            continue  # the first return of a lane a Live name or a Closed key gives
                        if take(kind, keys):
                            continue
                elif kind == "write":
                    if take(kind, path_forms(key, got["cwd"])):
                        continue
                elif kind == "runner":
                    ident = min(extra) if extra else None
                    shown = f"{aux} ({ident})" if ident and aux else key
                    if live_match(ident, {key}) or {key, aux.replace("`", "")} & scheduled_keys or take(kind, {key, shown}):
                        continue
                elif kind == "scheduled":
                    if key.replace("`", "") in scheduled_keys or take(kind, {key, ""}):
                        continue
                elif take(kind, {key} | extra):
                    continue
                missing.append((kind, shown if labels else key, ts))
        return missing, None
    except Exception as exc:  # a code or record fault: not judged, and the reason names it
        return [], f"transcript format unknown ({type(exc).__name__})"


def work_line(kind: str, key: str) -> str:
    """`<kind> <key>` with secret-like values masked: the line the checker and the resume show."""
    return redact(f"{kind} {key}")


def split_cells(line: str) -> "list[str]":
    inner = line.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") and not inner.endswith("\\|") else inner
    return [c.strip() for c in re.split(r"(?<!\\)\|", inner)]


def decisions_failures(lines: "list[str]") -> "list[str]":
    """Decisions Made table: header, separator, and data rows with three filled cells. Empty when absent or the no-decisions sentence alone."""
    body = section_body(lines, "Decisions Made")
    if body is None:
        return []
    rows = [ln for ln in body.split("\n") if ln.strip().startswith("|")]
    if not rows:
        text = [ln.strip() for ln in body.split("\n") if ln.strip() and not set(ln.strip()) <= set("-—=")]
        if len(text) == 1 and (text[0].rstrip(".").strip() == NO_DECISIONS.rstrip(".")
                               or text[0].lower() in NO_DECISIONS_WORDS):
            return []
        if not text:
            return ["Decisions Made has no table rows"]
        return [f'Decisions Made has prose but no table: add a | What | Why | How | table, or write only "{NO_DECISIONS}"']
    if len(rows) < 2 or not SEPARATOR_RE.match(rows[1].strip()):
        return ["Decisions Made table lacks its header and separator rows (| What | Why | How |)"]
    if len(rows) == 2:
        return ["Decisions Made table has no data rows"]
    problems = []
    for n, row in enumerate(rows[2:], 1):
        cells = split_cells(row)
        if len(cells) != 3:
            problems.append(f"Decisions Made row {n} has {len(cells)} cell(s), expected 3 (What | Why | How)")
            continue
        bad = [name for name, cell in zip(("What", "Why", "How"), cells) if is_placeholder(cell)]
        if bad:
            problems.append(f"Decisions Made row {n} has empty or placeholder cell(s): {', '.join(bad)}")
    return problems


def items_of(section_lines: "list[str]") -> "list[str]":
    items, current = [], []
    for line in section_lines:
        if re.match(r"^\s*(?:[-*]|\d+\.)\s+", line):
            if current:
                items.append("\n".join(current))
            current = [line]
        elif current and (line.startswith((" ", "\t")) or line.strip() == ""):
            current.append(line)
        else:
            if current:
                items.append("\n".join(current))
                current = []
    if current:
        items.append("\n".join(current))
    return items


def missing_labels(item: str) -> "list[str]":
    """The what/why/how labels the item lacks; empty when it names a design file."""
    low = item.lower()
    if DESIGN_PATH_RE.search(item):
        return []
    return [pair[0].rstrip(":") for pair in LABELS if not any(label in low for label in pair)]


def passes(item: str) -> bool:
    return not missing_labels(item)


# Right after the size WARNING, each line over LONG_LINE_CHARS characters prints
# `WARNING: handoff line <n> is <N> characters (over 2000)` (at most LONG_LINE_SHOWN lines, then
# `WARNING: handoff line … and N more`); the exit code is unchanged, so an older file still resumes. The head, the
# UNWRAPPED_SECTIONS and quote lines are left out: /handoff never wraps them (long_lines). handoff_state.py --resume
# drops these lines from its excerpt and plans the lines instead (its `read plan:` lines). Kept out of the module
# docstring, which is the usage text the base-checker comparison pins.
LONG_LINE_CHARS = 2000  # a gauge of one line's read size (whether the Read tool cuts a line here is not checked)
LONG_LINE_SHOWN = 5
LONG_LINE_WARNING = "WARNING: handoff line "
UNWRAPPED_SECTIONS = (AFTER_SECTION, BEFORE_SECTION, WORK_SECTION)  # quoted or copied as written: never wrapped


def long_lines(lines: "list[str]") -> "list[tuple[int, int]]":
    """(line number, characters) of each line over LONG_LINE_CHARS that /handoff wraps: not in the head (before the
    first `## `), not in UNWRAPPED_SECTIONS, not a quote line (`- 「`)."""
    found, section = [], None
    for number, line in enumerate(lines, 1):
        if line.startswith("## "):
            section = line[3:].strip()
        if section is None or section in UNWRAPPED_SECTIONS or line.lstrip().startswith("- \u300c"):
            continue
        if len(line) > LONG_LINE_CHARS:
            found.append((number, len(line)))
    return found


def parse_argv(argv: "list[str]") -> "tuple[str, bool | None] | None":
    """(session file, git flag or None), or None on a usage error."""
    files, git, i = [], None, 0
    while i < len(argv):
        if argv[i] == "--git" and i + 1 < len(argv) and argv[i + 1] in ("yes", "no"):
            git, i = argv[i + 1] == "yes", i + 2
        else:
            files.append(argv[i])
            i += 1
    return (files[0], git) if len(files) == 1 else None


def main(argv: "list[str]") -> int:
    parsed = parse_argv(argv)
    if parsed is None:
        RUN["fail"] = "usage"
        print(__doc__)
        return 2
    path, git = Path(parsed[0]).expanduser(), parsed[1]
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        RUN["fail"] = "unreadable"
        print(f"cannot read {path}: {exc}")
        return 2
    secret_pairs = secret_parts(text.split("\n"))
    secrets = [msg for _, msg in secret_pairs]
    lines = redact(text).split("\n")  # no message below can print a value, whole or cut
    RUN["lines"] = lines
    failures = []
    for title in SECTIONS:
        try:
            start = next(i for i, l in enumerate(lines) if l.strip() == f"## {title}")
        except StopIteration:
            continue
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
        for item in items_of(lines[start + 1:end]):
            flat = " ".join(item.split())
            # a status line: short, or opening with the English or Korean "none" (accepted input), or "no "
            if len(flat) < MIN_ITEM_CHARS or flat.lower().startswith(("- none", "- 없음", "- no ")):
                continue
            if not passes(item):
                failures.append((title, flat[:120] + f" (missing: {', '.join(missing_labels(item))})"))
    decisions = decisions_failures(lines)
    contract_pairs = resume_contract_parts(lines, git, path)
    folder_problem = place_problem(path)  # the checker's first git call, only for a file in a project's handoff folder
    contract_pairs.append(("handoff-folder", [folder_problem] if folder_problem else []))
    session, after, after_reason, before, reviews, review_reason = writer_session(), [], None, [], [], None
    work, work_reason, notes = [], None, []
    if session:  # the writing side: the head names this session, and its messages and review runs are recorded
        contract_pairs.insert(2, ("contract-session", session_failures(lines, session)))
        contract_pairs.insert(3, ("contract-next-step-deps", next_step_dep_failures(lines)))
        contract_pairs.insert(4, ("contract-resume-from", resume_from_failures(lines)))
        gates = handoff_gates(session, lines, path)
        after, after_reason, before = gates["after"], gates["msg_reason"], gates["before"]
        reviews, review_reason = gates["reviews"], gates["review_reason"] or gates["review_note"]
        work, work_reason = work_after_handoff(session, path, lines, notes=notes)
        if work_reason == after_reason:  # the same transcript failed the same way: the messages WARNING says it
            work_reason = None
        RUN["session"] = session
        RUN["counts"] = {"after_handoff_lines": gates["after_lines"], "before_handoff_lines": gates["before_lines"],
                         "before_unrelated": gates["before_unrelated"], "reviews_found": gates["reviews_found"],
                         "reviews_recorded": gates["reviews_recorded"], "elapsed_ms": elapsed_ms(gates["baseline_ts"])}
    contract = [msg for _, msgs in contract_pairs for msg in msgs]
    RUN["parts"] = ([(secret_code(kind), [msg]) for kind, msg in secret_pairs]
                    + [(f"item-incomplete:{code_slug(title)}", [head]) for title, head in failures]
                    + [("decisions-table", decisions)] + contract_pairs + [("after-handoff", [t for t, _ in after])]
                    + [("after-handoff-work", [work_line(kind, key) for kind, key, _ in work])]
                    + [("before-handoff", [t for t, _ in before]), ("reviews", [rid for rid, _ in reviews])])
    if secrets:  # first: the resume excerpt keeps only the first lines of this output
        print(f"[FAIL] {len(secrets)} secret-like value(s):")
        for msg in secrets:
            print(f"  - {msg}")
    if failures:
        print(f"[FAIL] {len(failures)} item(s) lack what/why/how or a design-file path:")
        for title, head in failures:
            print(f"  - [{title}] {head}")
    if decisions:
        print(f"[FAIL] {len(decisions)} Decisions table problem(s):")
        for msg in decisions:
            print(f"  - {msg}")
    if contract:
        print(f"[FAIL] {len(contract)} resume-contract problem(s):")
        for msg in contract:
            print(f"  - {msg}")
    if after:
        print(f'[FAIL] {len(after)} user message(s) after the last /handoff are not in "{AFTER_SECTION}":')
        for line in shown_quotes(after):
            print(f"  - {line}")
    if work:
        print(f'[FAIL] {len(work)} work item(s) after the last /handoff are not in "{WORK_SECTION}" '
              "(copy each line there and write what came of it after →):")
        for kind, key, _ in work:
            print(f"  - {work_line(kind, key)} → ")
    if before:
        print(f'[FAIL] {len(before)} user message(s) before the last /handoff are not in "{BEFORE_SECTION}" '
              f"(write - 「…」 → {REFLECTED}: <section> | {UNRELATED}):")
        for text, ts in before:
            print(f"  - {quote_line(text, ts)}")
    if reviews:
        print(f'[FAIL] {len(reviews)} review run(s) of this session are not in "{REVIEWS_SECTION}" '
              "(fill <verdict> and <adopted/rejected>):")
        for rid, kind in reviews:
            print(f"  - {rid} · {normalize(kind)} · <verdict> · <adopted/rejected>")
    code = 1 if failures or decisions or contract or secrets or after or work or before or reviews else 0
    if not code:
        print("[PASS] open items carry what/why/how or a design path; Decisions table and resume contract satisfied; "
              "no secret-like values")
    size = len(text.encode("utf-8"))
    RUN["size"] = size
    if size > SIZE_LIMIT_KIB * 1024:
        print(f"WARNING: handoff file is {-(-size // 1024)} KiB (over {SIZE_LIMIT_KIB} KiB)")
    long = long_lines(text.split("\n"))
    for number, chars in long[:LONG_LINE_SHOWN]:
        print(f"{LONG_LINE_WARNING}{number} is {chars} characters (over {LONG_LINE_CHARS})")
    if len(long) > LONG_LINE_SHOWN:
        print(f"{LONG_LINE_WARNING}… and {len(long) - LONG_LINE_SHOWN} more")
    if after_reason:
        print(f"WARNING: after-handoff messages not checked: {after_reason}")
    if work_reason:
        print(f"WARNING: after-handoff work not checked: {work_reason}")
    for note in notes:
        print(f"WARNING: after-handoff work: {note}")
    if review_reason:
        print(f"WARNING: reviews not checked: {review_reason}")
    return code


class _Tee:
    """Writes through to a stream and keeps a copy, so the run log gets the exact stdout lines."""

    def __init__(self, stream):
        self.stream, self.parts = stream, []

    def write(self, s):
        self.parts.append(s)
        return self.stream.write(s)

    def flush(self):
        self.stream.flush()

    def lines(self) -> "list[str]":
        """Split on "\\n" only: splitlines() would also split on U+2028 and the like inside an indented line."""
        lines = "".join(self.parts).split("\n")
        return lines[:-1] if lines[-1] == "" else lines


def count_fail_codes(parts: "list[tuple[str, list[str]]]") -> "dict[str, int]":
    """code -> number of messages, in the order the codes first appear; a code without messages is left out."""
    counts: dict = {}
    for code, messages in parts:
        if messages:
            counts[code] = counts.get(code, 0) + len(messages)
    return counts


def project_of(lines: "list[str] | None") -> "str | None":
    """The head `**Toplevel:**` value when it is an absolute path to a directory that exists here, else None."""
    value = head_value(lines, TOPLEVEL_RE) if lines else None
    if not value or is_placeholder(value) or not is_absolute_path(value):
        return None
    try:
        return value if Path(value).expanduser().is_dir() else None
    except OSError:  # EACCES, ENAMETOOLONG and the like: not a folder here
        return None


def step_lines(printed: "list[str]") -> "list[str]":
    """The `read step:` lines of this run (step_parts.py). Without that module they name the whole step files: fix.md
    when a `WARNING:` or `[FAIL]` line was printed, and gates.md too when a failure names one of its sections."""
    try:
        spec = importlib.util.spec_from_file_location("step_parts", Path(__file__).with_name("step_parts.py"))
        parts = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(parts)
        return parts.check_lines(printed)
    except Exception:
        seen = [ln for ln in printed if ln.startswith(("WARNING:", "[FAIL]"))]
        if not seen:
            return []
        names = ["fix.md"]
        if any(ln.startswith("[FAIL]") and any(f'"{title}"' in ln for title in (AFTER_SECTION, WORK_SECTION,
                                                                               REVIEWS_SECTION)) for ln in seen):
            names.append("gates.md")
        steps = Path(__file__).absolute().parent.parent / "skills" / "handoff" / "steps"  # no resolve()
        return [f"read step: {steps / name} (whole file)" for name in names]


def log_run(argv: "list[str]", code: int, stdout_lines: "list[str]") -> None:
    """Append one run record; a failure only prints a WARNING line on stderr. Every field is computed in the try."""
    try:
        parsed = parse_argv(argv)
        fail = RUN.get("fail")
        fail_codes = {fail: 1} if fail else count_fail_codes(RUN.get("parts", []))
        spec = importlib.util.spec_from_file_location("run_log", Path(__file__).with_name("run_log.py"))
        run_log = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(run_log)
        record_args = dict(
            script="check_handoff.py", mode="check", cwd=str(Path.cwd()), toplevel=None, args=argv,
            exit_code=code, stdout_lines=stdout_lines,
            handoff=run_log.handoff_path(parsed[0]) if parsed else None,
            project=project_of(RUN.get("lines")), fail_codes=fail_codes, handoff_bytes=RUN.get("size"),
            **RUN.get("counts", {}),
        )
        if RUN.get("session"):  # the writing side: which try at this file this run is
            record_args["attempt_n"] = run_log.attempt_number(RUN["session"], record_args["handoff"])
        reason = run_log.append_run(run_log.build_record(**record_args))
    except Exception as exc:  # a missing or broken run_log.py never changes the result
        reason = f"{type(exc).__name__}: {exc}"
    if reason:
        sys.stderr.write(f"WARNING: run log not written: {reason}\n")


def run(argv: "list[str]") -> int:
    """main() plus the `read step:` lines and the run log; an unexpected exception prints its traceback tail and
    exits 2."""
    RUN.clear()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    tee = _Tee(sys.stdout)
    sys.stdout = tee
    try:
        code = main(argv)
    except Exception:
        tail = traceback.format_exc().rstrip("\n").splitlines()[-5:]
        sys.stderr.write(redact("\n".join(tail)) + "\n")
        RUN["fail"] = "internal"
        code = 2
    finally:
        sys.stdout = tee.stream
    for line in step_lines(tee.lines()):
        tee.write(line + "\n")
    log_run(argv, code, tee.lines())
    return code


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("check_handoff.py", lambda: run(sys.argv[1:])) if usage_log else run(sys.argv[1:]))
