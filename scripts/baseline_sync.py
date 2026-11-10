#!/usr/bin/env python3
"""Apply the devenv baseline bundle (files and one CLAUDE.md block) to ~/.claude.

  baseline_sync.py [--apply | --decline] [--take PATH|block ...] [--drop N[:HASH] ...] [--home DIR] [--bundle DIR]

Without --apply nothing is written (dry-run). `--apply` writes and records the user's consent; `--decline`
records that the user said no to this version and writes nothing else. `--home` (tests) replaces the home
folder; `--bundle` (tests) replaces the bundle folder, whose parent is the plugin root that holds
`.claude-plugin/plugin.json` (the bundle version).

Bundle (`baseline/`; `baseline-candidates/` is never read):
  manifest             `<source under baseline/> -> <target under ~/.claude>` per line; `#` lines and blank
                       lines are ignored. A target may not be CLAUDE.md, the older user rules file name
                       handoff-rules.local.md, or under state/ or backups/. devenv.local.md may be a target:
                       like any file, an existing one without a record is a conflict and is not written.
  claude-md-block.md   The block lines. Each entry is `id: <id>`, one `text: <line>` (the line written into
                       the block), and any number of `replaces: <line>` (an older line this one stands for,
                       exactly as it was written), each optionally followed by `more: <line>` for the next
                       lines of the same older item. `#` lines, blank lines and `<!-- ... -->` comments are
                       ignored. With no entry, CLAUDE.md is never opened.

User layer (`~/.claude/devenv.local.md`, rules_layer.user_file):
  ## baseline-skip      `- file: <target>` and `- line: <id>`: the baseline never writes that file or line
                        and never removes the older lines of a skipped id.
  ## baseline-replaces  `- <id>: <exact older line>`: more one-line `replaces` for a block line, kept on this
                        machine so personal wording never enters the public bundle.

Files are classified as new (no target), update (the target is what this tool wrote last), same (equal
bytes; the hash is recorded), conflict-modified (recorded, then changed), conflict-unrecorded (exists, no
record), skipped. Conflicts are written only when named with `--take <target>`.

CLAUDE.md block, `<!-- DEVENV:START version=<v> -->` ... `<!-- DEVENV:END -->`: written only when the file
holds no marker line, or one START before one END, every marker outside code fences; anything else exits 1
with the file unchanged. Without a block, the block is appended (the file is created when missing; a fence
left open at the end refuses). An existing block whose lines differ from the recorded hash is reported as
user-modified (no record: unrecorded) and replaced only with `--take block`. Outside the block, a line is
removed only when it equals a `replaces` line (or is named by `--drop N:HASH`, the line number and the hash
the dry-run printed), and it is a sentence line (a list item or paragraph line) outside fences that starts
its item, and the item does not continue on the next line. Headings, fences, rules, blank lines, table lines
and HTML comment lines are never removed. The BOM and the line ending of the file are kept.

Writes: a lock (`~/.claude/state/devenv-baseline.lock`), a backup of every file about to be overwritten in
`~/.claude/backups/devenv-baseline/<UTC time>/` (a failed backup writes nothing), then the writes; a failed
write restores what this run changed. A symbolic link at a target, at a folder on its way, or at CLAUDE.md
is refused. State `~/.claude/state/devenv-baseline.json`: {"version", "consent", "consent_at",
"applied_at", "files": {target: sha256}, "block_hash"}.

Output: one summary line `baseline <dry-run|apply> version=… new=N update=N same=N conflict-modified=N
conflict-unrecorded=N skipped=N block=<state> remove-lines=N writes=N`, then one line per item.
Exit: 0 done (conflicts are reported, not errors) · 1 refused or failed, `baseline_sync: <reason>` on stderr,
nothing changed · 2 usage error.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

SCRIPTS = Path(__file__).resolve().parent
DEFAULT_BUNDLE = SCRIPTS.parent / "baseline"
STATE_NAME = "devenv-baseline.json"
LOCK_NAME = "devenv-baseline.lock"
BACKUP_PARTS = ("backups", "devenv-baseline")
START_PREFIX = "<!-- DEVENV:START"
END_PREFIX = "<!-- DEVENV:END"
START_RE = re.compile(r"^<!-- DEVENV:START version=(\S+) -->$")
END_LINE = "<!-- DEVENV:END -->"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
FENCE_RE = re.compile(r"^(`{3,}|~{3,})")
HR_RE = re.compile(r"^(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$")
ITEM_RE = re.compile(r"^\s*(?:[-*+]|[0-9]+[.)])(?:\s|$)")
RESERVED = ("CLAUDE.md", "handoff-rules.local.md")
RESERVED_DIRS = ("state", "backups")
HASH_CHARS = 12
FILE_KINDS = ("new", "update", "same", "conflict-modified", "conflict-unrecorded", "skipped")
BOM = b"\xef\xbb\xbf"
EXIT_REFUSED, EXIT_USAGE = 1, 2


class SyncError(Exception):
    """A refusal: nothing was written (or this run's writes were restored)."""


class UsageError(Exception):
    pass


class Line:
    def __init__(self, line_id, text):
        self.id, self.text = line_id, text
        self.replaces = []  # tuples of exact lines (first line, then `more` lines)


class Bundle:
    def __init__(self, root, version, files, lines):
        self.root, self.version = root, version
        self.files = files  # [(source Path, target str)]
        self.lines = lines  # [Line]

    @property
    def empty(self) -> bool:
        return not self.files and not self.lines


class Item:
    def __init__(self, kind, target, source=None, content=b"", take=False):
        self.kind, self.target, self.source, self.content, self.take = kind, target, source, content, take


# --- small helpers -----------------------------------------------------------------------------------------
def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def claude_dir(home: Path) -> Path:
    return Path(home) / ".claude"


def state_path(home: Path) -> Path:
    return claude_dir(home) / "state" / STATE_NAME


def shown(path: Path, home: Path) -> str:
    text, base = str(path), str(home)
    return "~" + text[len(base):] if text.startswith(base + os.sep) else text


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_baseline_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def safe_rel(text: str, what: str) -> str:
    """A relative POSIX path with no `..`, `.` or empty part. Raises SyncError."""
    rel = PurePosixPath(text)
    if not text or text.startswith("/") or "\\" in text or rel.is_absolute() or any(
            part in ("..", ".", "") for part in text.split("/")):
        raise SyncError(f"bundle manifest: {what} is not a plain relative path: {text!r}")
    return text


# --- the bundle --------------------------------------------------------------------------------------------
def plugin_version(bundle_dir: Path) -> str:
    path = Path(bundle_dir).parent / ".claude-plugin" / "plugin.json"
    try:
        version = json.loads(path.read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError, AttributeError) as exc:
        raise SyncError(f"plugin version unreadable: {path} ({type(exc).__name__})")
    if not isinstance(version, str) or not version or any(ch.isspace() for ch in version):
        raise SyncError(f"plugin version missing or not one word: {path}")
    return version


def read_manifest(bundle_dir: Path) -> list:
    path = bundle_dir / "manifest"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SyncError(f"bundle manifest unreadable: {path} ({type(exc).__name__})")
    pairs, seen = [], set()
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(" -> ")
        if len(parts) != 2:
            raise SyncError(f"bundle manifest line {n}: expected `<source> -> <target>`")
        src_rel, target = safe_rel(parts[0].strip(), "source"), safe_rel(parts[1].strip(), "target")
        if target in RESERVED or target.split("/")[0] in RESERVED_DIRS:
            raise SyncError(f"bundle manifest line {n}: {target} is owned by the engine, not a bundle target")
        if target in seen:
            raise SyncError(f"bundle manifest line {n}: {target} is listed twice")
        seen.add(target)
        src = bundle_dir / src_rel
        if src.is_symlink() or not src.is_file():
            raise SyncError(f"bundle manifest line {n}: source is not a file in the bundle: {src_rel}")
        pairs.append((src, target))
    return pairs


def read_block_source(bundle_dir: Path) -> list:
    path = bundle_dir / "claude-md-block.md"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SyncError(f"block source unreadable: {path} ({type(exc).__name__})")
    lines, current, in_comment = [], None, False
    for n, raw in enumerate(text.split("\n"), 1):
        raw = raw[:-1] if raw.endswith("\r") else raw
        stripped = raw.strip()
        if in_comment:
            in_comment = "-->" not in stripped
            continue
        if stripped.startswith("<!--"):
            in_comment = "-->" not in stripped
            continue
        if not stripped or stripped.startswith("#"):
            continue
        key, sep, value = raw.partition(": ")
        if not sep and raw.endswith(":"):
            key, value = raw[:-1], ""
        where = f"block source line {n}"
        if key == "id":
            if not ID_RE.match(value):
                raise SyncError(f"{where}: id must be lower-case letters, digits and `-`: {value!r}")
            if any(ln.id == value for ln in lines):
                raise SyncError(f"{where}: id {value} is used twice")
            current = Line(value, None)
            lines.append(current)
        elif current is None:
            raise SyncError(f"{where}: `{key}:` before the first `id:`")
        elif key == "text":
            if current.text is not None:
                raise SyncError(f"{where}: a second `text:` for {current.id}")
            if not value.strip() or value.lstrip().startswith((START_PREFIX, END_PREFIX)) or FENCE_RE.match(value.lstrip()):
                raise SyncError(f"{where}: `text:` is empty, a block marker or a code fence")
            current.text = value
        elif key == "replaces":
            current.replaces.append((value,))
        elif key == "more":
            if not current.replaces:
                raise SyncError(f"{where}: `more:` without a `replaces:` above it")
            current.replaces[-1] = current.replaces[-1] + (value,)
        else:
            raise SyncError(f"{where}: unknown key {key!r} (id, text, replaces, more)")
    missing = [ln.id for ln in lines if ln.text is None]
    if missing:
        raise SyncError(f"block source: no `text:` for {', '.join(missing)}")
    return lines


def load_bundle(bundle_dir) -> Bundle:
    bundle_dir = Path(bundle_dir)
    if not bundle_dir.is_dir():
        raise SyncError(f"bundle folder missing: {bundle_dir}")
    return Bundle(bundle_dir, plugin_version(bundle_dir), read_manifest(bundle_dir), read_block_source(bundle_dir))


# --- the user layer ----------------------------------------------------------------------------------------
class UserLayer:
    def __init__(self):
        self.files, self.line_ids = set(), set()
        self.replaces = {}  # id -> [exact line]
        self.warnings = []


def section_items(body) -> list:
    """List item values (`- value`) of a section body, fenced lines left out."""
    items, fenced = [], False
    for ln in body:
        if ln.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if not fenced and ln.startswith("- "):
            items.append(ln[2:])
    return items


def read_user_layer(home: Path) -> UserLayer:
    rl = load_sibling("rules_layer")
    layer = UserLayer()
    path, _ = rl.user_file(home)
    if path is None:
        return layer
    try:
        found = rl.sections(path)
    except (OSError, UnicodeDecodeError) as exc:
        raise SyncError(f"user rules file unreadable: {path} ({type(exc).__name__})")
    for title, body in found:
        sid = rl.section_id(title, ("baseline-skip", "baseline-replaces"))
        for item in section_items(body) if sid else ():
            if sid == "baseline-skip":
                kind, sep, value = item.partition(": ")
                if sep and kind == "file" and value.strip():
                    layer.files.add(value.strip())
                elif sep and kind == "line" and value.strip():
                    layer.line_ids.add(value.strip())
                else:
                    layer.warnings.append(f"baseline-skip line not understood: {item[:40]!r}")
            else:
                line_id, sep, value = item.partition(": ")
                if sep and ID_RE.match(line_id):
                    layer.replaces.setdefault(line_id, []).append(value)
                else:
                    layer.warnings.append(f"baseline-replaces line not understood: {item[:40]!r}")
    return layer


# --- state -------------------------------------------------------------------------------------------------
def read_state(home: Path) -> dict:
    path = state_path(home)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise SyncError(f"state file unreadable: {path} ({type(exc).__name__})")
    if not isinstance(data, dict) or not isinstance(data.get("files", {}), dict):
        raise SyncError(f"state file has an unexpected shape: {path}")
    return data


def write_state(home: Path, data: dict) -> None:
    path = state_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=STATE_NAME + ".")
    os.close(fd)
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, indent=1, sort_keys=True)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


# --- files -------------------------------------------------------------------------------------------------
def refuse_links(claude: Path, target: str) -> Path:
    """The target path; refuses a symbolic link at the target or at a folder between ~/.claude and it."""
    folder = claude
    for part in target.split("/")[:-1]:
        folder = folder / part
        if folder.is_symlink():
            raise SyncError(f"refusing a symbolic link folder: {folder}")
        if folder.exists() and not folder.is_dir():
            raise SyncError(f"refusing: not a folder: {folder}")
    path = claude / target
    if path.is_symlink():
        raise SyncError(f"refusing a symbolic link target: {path}")
    if path.is_dir():
        raise SyncError(f"refusing a folder target: {path}")
    return path


def classify_files(home: Path, bundle: Bundle, state: dict, layer: UserLayer, take=()) -> list:
    claude, recorded, items = claude_dir(home), state.get("files", {}), []
    for src, target in bundle.files:
        if target in layer.files:
            items.append(Item("skipped", target, src))
            continue
        path = refuse_links(claude, target)
        content = src.read_bytes()
        if not path.exists():
            kind = "new"
        else:
            current = path.read_bytes()
            if current == content:
                kind = "same"
            elif target not in recorded:
                kind = "conflict-unrecorded"
            elif recorded[target] == sha(current):
                kind = "update"
            else:
                kind = "conflict-modified"
        items.append(Item(kind, target, src, content, take=kind.startswith("conflict") and target in take))
    return items


# --- CLAUDE.md ---------------------------------------------------------------------------------------------
class Doc:
    def __init__(self, bom, eol, lines, ends):
        self.bom, self.eol = bom, eol
        self.lines = lines  # line contents without their ending
        self.ends = ends  # the ending of each line ("" for a last line without one)


def parse_doc(data: bytes) -> Doc:
    bom = data.startswith(BOM)
    try:
        text = data[len(BOM):].decode("utf-8") if bom else data.decode("utf-8")
    except UnicodeDecodeError:
        raise SyncError("CLAUDE.md is not UTF-8; nothing written")
    lines, ends = [], []
    for part in text.split("\n"):
        lines.append(part)
        ends.append("\n")
    ends[-1] = ""
    if lines[-1] == "":  # the text ended with a newline (or is empty)
        lines.pop()
        ends.pop()
    for i, ln in enumerate(lines):
        if ln.endswith("\r") and ends[i] == "\n":
            lines[i], ends[i] = ln[:-1], "\r\n"
    eol = next((e for e in ends if e), "\n")
    return Doc(bom, eol, lines, ends)


def render_doc(doc: Doc) -> bytes:
    body = "".join(ln + end for ln, end in zip(doc.lines, doc.ends))
    return (BOM if doc.bom else b"") + body.encode("utf-8")


def fence_flags(lines) -> tuple:
    """(flags, open at end): flags[i] is True for a fence line or a line inside a fence."""
    flags, opener = [], None
    for ln in lines:
        stripped = ln.lstrip()
        m = FENCE_RE.match(stripped)
        if opener is None:
            if m:
                opener = m.group(1)
                flags.append(True)
            else:
                flags.append(False)
        else:
            flags.append(True)
            if m and m.group(1)[0] == opener[0] and len(m.group(1)) >= len(opener) and not stripped[len(m.group(1)):].strip():
                opener = None
    return flags, opener is not None


def is_structure(line: str) -> bool:
    s = line.strip()
    return (not s or s.startswith("#") or s.startswith("|") or s.startswith("<!--")
            or bool(FENCE_RE.match(s)) or bool(HR_RE.match(s)))


def find_block(lines, fenced) -> tuple:
    """(start index, end index) of the block, or None. Raises SyncError unless the markers are valid."""
    starts = [i for i, ln in enumerate(lines) if ln.strip().startswith(START_PREFIX)]
    ends = [i for i, ln in enumerate(lines) if ln.strip().startswith(END_PREFIX)]
    if not starts and not ends:
        return None
    where = f"START lines {[i + 1 for i in starts]}, END lines {[i + 1 for i in ends]}"
    if len(starts) != 1 or len(ends) != 1:
        raise SyncError(f"CLAUDE.md needs no block marker or exactly one START and one END ({where}); nothing written")
    s, e = starts[0], ends[0]
    if s > e:
        raise SyncError(f"CLAUDE.md block END comes before START ({where}); nothing written")
    if fenced[s] or fenced[e]:
        raise SyncError(f"CLAUDE.md block marker inside a code fence ({where}); nothing written")
    if not START_RE.match(lines[s].strip()) or lines[e].strip() != END_LINE:
        raise SyncError(f"CLAUDE.md block marker is not in the expected form (line {s + 1} or {e + 1}); nothing written")
    return s, e


def indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def removable(lines, fenced, block, i, item) -> str | None:
    """None when lines[i:i+len(item)] can be removed for this item, else the reason it is kept."""
    k = len(item)
    span = range(i, i + k)
    if i + k > len(lines) or [lines[j] for j in span] != list(item):
        return "no match"
    if any(fenced[j] or is_structure(lines[j]) or (block and block[0] <= j <= block[1]) for j in span):
        return "not a sentence line"
    if not ITEM_RE.match(lines[i]) and i > 0 and not is_structure(lines[i - 1]) and not fenced[i - 1]:
        return "the line continues an item above it"
    nxt = i + k
    if nxt < len(lines) and not fenced[nxt] and not is_structure(lines[nxt]) and (
            not ITEM_RE.match(lines[nxt]) or indent(lines[nxt]) > indent(lines[i])):
        return "the item continues on the next line"  # a wrapped line, or nested items below it
    return None


def line_hash(text: str) -> str:
    return sha(text.encode("utf-8"))[:HASH_CHARS]


class BlockPlan:
    def __init__(self, take=False):
        self.state = "none"  # none | new | update | same | user-modified | unrecorded
        self.data = None  # current file bytes (None: the file is missing or never opened)
        self.new_data = None
        self.inner = []  # the block lines to write
        self.old_inner = []
        self.removals = []  # [(line number, text)]
        self.kept = []  # [(line number, text, reason)]
        self.drops = []  # [(line number, hash, text)]
        self.take = take

    @property
    def writes(self) -> bool:
        return self.new_data is not None and self.new_data != self.data


def plan_block(home: Path, bundle: Bundle, state: dict, layer: UserLayer, take_block=False, drops=(),
               apply=False) -> BlockPlan:
    plan = BlockPlan(take=take_block)
    active = [ln for ln in bundle.lines if ln.id not in layer.line_ids]
    if not active:
        if drops:
            raise SyncError("--drop needs block lines in the bundle")
        return plan  # CLAUDE.md is never opened
    plan.inner = [ln.text for ln in active]
    path = claude_dir(home) / "CLAUDE.md"
    if path.is_symlink():
        raise SyncError(f"refusing CLAUDE.md that is a symbolic link: {path}")
    if path.exists():
        try:
            plan.data = path.read_bytes()
        except OSError as exc:
            raise SyncError(f"CLAUDE.md unreadable ({type(exc).__name__}); nothing written")
        doc = parse_doc(plan.data)
    else:
        doc = Doc(False, "\n", [], [])
    fenced, open_end = fence_flags(doc.lines)
    block = find_block(doc.lines, fenced)
    recorded = state.get("block_hash")
    if block is None:
        if open_end:
            raise SyncError("CLAUDE.md ends inside an open code fence, so an appended block would be code; "
                            "nothing written")
        plan.state = "new"
    else:
        plan.old_inner = doc.lines[block[0] + 1:block[1]]
        current = sha("\n".join(plan.old_inner).encode("utf-8"))
        if plan.old_inner == plan.inner:
            plan.state = "same"
        elif recorded is None:
            plan.state = "unrecorded"
        elif recorded != current:
            plan.state = "user-modified"
        else:
            plan.state = "update"
    # removals outside the block, only when the block will hold the lines that stand for them
    replace_block = plan.state in ("new", "update") or (take_block and plan.state in ("user-modified", "unrecorded"))
    items = []
    for ln in active if replace_block or plan.state == "same" else ():
        items += ln.replaces
        items += [(text,) for text in layer.replaces.get(ln.id, [])]
    marked = set()
    for i in range(len(doc.lines)):
        for item in items:
            if i in marked or doc.lines[i] != item[0]:
                continue
            reason = removable(doc.lines, fenced, block, i, item)
            if reason is None:
                marked.update(range(i, i + len(item)))
                plan.removals += [(j + 1, doc.lines[j]) for j in range(i, i + len(item))]
                break
            if reason != "not a sentence line":
                plan.kept.append((i + 1, doc.lines[i], reason))
                break
    for spec in drops:
        number, _, given = spec.partition(":")
        if not number.isdigit() or not 1 <= int(number) <= len(doc.lines):
            raise SyncError(f"--drop {spec}: no such line in CLAUDE.md")
        i = int(number) - 1
        text = doc.lines[i]
        reason = removable(doc.lines, fenced, block, i, (text,))
        if reason is not None:
            raise SyncError(f"--drop {spec}: line {number} cannot be removed ({reason})")
        if apply and not given:
            raise SyncError(f"--drop {spec}: --apply needs N:HASH as the dry-run printed it")
        if given and given != line_hash(text):
            raise SyncError(f"--drop {spec}: line {number} changed since the dry-run")
        plan.drops.append((int(number), line_hash(text), text))
        if i not in marked:
            marked.add(i)
            plan.removals.append((i + 1, text))
    plan.removals.sort()
    # the new file
    out_lines, out_ends = [], []
    start_line = f"<!-- DEVENV:START version={bundle.version} -->"
    rendered = [start_line] + plan.inner + [END_LINE]
    for i, (ln, end) in enumerate(zip(doc.lines, doc.ends)):
        if i in marked:
            continue
        if block and replace_block and block[0] <= i <= block[1]:
            if i == block[0]:
                out_lines += rendered
                out_ends += [doc.eol] * len(rendered)
                if block[1] == len(doc.lines) - 1:
                    out_ends[-1] = doc.ends[block[1]]
            continue
        out_lines.append(ln)
        out_ends.append(end)
    if block is None:
        if out_lines:
            if not out_ends[-1]:
                out_ends[-1] = doc.eol
            if out_lines[-1].strip():
                out_lines.append("")
                out_ends.append(doc.eol)
        out_lines += rendered
        out_ends += [doc.eol] * len(rendered)
    new_doc = Doc(doc.bom, doc.eol, out_lines, out_ends)
    plan.new_data = render_doc(new_doc)
    if plan.state in ("user-modified", "unrecorded") and not take_block and not marked:
        plan.new_data = plan.data  # nothing to write; the block stays as the user left it
    if plan.state == "same" and not marked:
        plan.new_data = plan.data
    return plan


# --- the plan ----------------------------------------------------------------------------------------------
class Plan:
    def __init__(self, bundle, state, layer, items, block):
        self.bundle, self.state, self.layer, self.items, self.block = bundle, state, layer, items, block

    def count(self, kind) -> int:
        return sum(1 for it in self.items if it.kind == kind)

    @property
    def file_writes(self) -> list:
        return [it for it in self.items if it.kind in ("new", "update") or it.take]

    @property
    def writes(self) -> int:
        return len(self.file_writes) + (1 if self.block.writes else 0)

    @property
    def conflicts(self) -> int:
        files = sum(1 for it in self.items if it.kind.startswith("conflict") and not it.take)
        block = 1 if self.block.state in ("user-modified", "unrecorded") and not self.block.take else 0
        return files + block


def make_plan(home: Path, bundle_dir: Path, take=(), drops=(), apply=False) -> Plan:
    bundle = load_bundle(bundle_dir)
    state = read_state(home)
    if bundle.empty:
        return Plan(bundle, state, UserLayer(), [], BlockPlan())
    layer = read_user_layer(home)
    targets = {t for _, t in bundle.files}
    unknown = [t for t in take if t != "block" and t not in targets]
    if unknown:
        raise SyncError(f"--take names no bundle target: {', '.join(unknown)}")
    items = classify_files(home, bundle, state, layer, take=take)
    block = plan_block(home, bundle, state, layer, take_block="block" in take, drops=drops, apply=apply)
    return Plan(bundle, state, layer, items, block)


# --- writing -----------------------------------------------------------------------------------------------
def replace_file(path: Path, content: bytes, mode_from: Path | None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
        if path.exists():
            shutil.copymode(path, tmp)
        elif mode_from is not None:
            shutil.copymode(mode_from, tmp)
        else:
            os.chmod(tmp, 0o644)  # mkstemp creates 0600; a new CLAUDE.md gets the usual mode
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def backup_folder(home: Path) -> Path:
    base = claude_dir(home).joinpath(*BACKUP_PARTS)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder, n = base / stamp, 1
    while folder.exists():
        folder, n = base / f"{stamp}-{n}", n + 1
    return folder


def roll_back(done) -> list:
    """Undo this run's writes; each entry on its own. Returns the entries that could not be undone."""
    failed = []
    for path, saved in reversed(done):
        try:
            if saved is None:
                path.unlink(missing_ok=True)
            else:
                shutil.copy2(saved, path)
        except OSError as exc:
            failed.append(f"{path}: {exc}")
    return failed


class Lock:
    """An exclusive lock on ~/.claude/state/devenv-baseline.lock, released when the process ends."""

    def __init__(self, home: Path):
        self.path = claude_dir(home) / "state" / LOCK_NAME
        self.fh = None

    def __enter__(self):
        try:
            import fcntl
        except ImportError:  # Windows is not supported (bin/devenv-py is a POSIX script)
            raise SyncError("no file lock on this platform; nothing written")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.fh = self.path.open("a", encoding="utf-8", newline="\n")
        except OSError as exc:
            raise SyncError(f"lock file cannot be opened: {self.path} ({type(exc).__name__})")
        try:
            fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.fh.close()
            raise SyncError("another baseline sync is running; nothing written")
        return self

    def __exit__(self, *exc):
        self.fh.close()  # closing releases the lock
        return False


def apply_plan(home: Path, plan: Plan, consent=True) -> Path | None:
    """Write the plan; returns the backup folder (None when nothing needed one). Raises SyncError."""
    claude = claude_dir(home)
    writes = [(claude / it.target, it.content, it.source) for it in plan.file_writes]
    if plan.block.writes:
        writes.append((claude / "CLAUDE.md", plan.block.new_data, None))
    existing = [path for path, _, _ in writes if path.exists()]
    backup, saved = None, {}
    if existing:
        backup = backup_folder(home)
        try:
            for path in existing:
                copy = backup / path.relative_to(claude)
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, copy)
                saved[path] = copy
        except OSError as exc:
            raise SyncError(f"backup failed in {shown(backup, home)} ({type(exc).__name__}: {exc}); nothing written")
    done = []
    try:
        for path, content, source in writes:
            done.append((path, saved.get(path)))
            replace_file(path, content, source)
        for path, content, _ in writes:
            if path.read_bytes() != content:
                raise OSError(f"written file differs: {path}")
        files = dict(plan.state.get("files", {}))
        for it in plan.items:
            if it.kind in ("new", "update", "same") or it.take:
                files[it.target] = sha(it.content)
        new_state = dict(plan.state)
        new_state.update(version=plan.bundle.version, files=files, applied_at=now_utc())
        if consent and plan.state.get("consent") is not True:
            new_state.update(consent=True, consent_at=now_utc())
        if plan.block.state != "none" and (plan.block.state in ("new", "update", "same") or plan.block.take):
            new_state["block_hash"] = sha("\n".join(plan.block.inner).encode("utf-8"))
        write_state(home, new_state)
    except (OSError, SyncError) as exc:
        failed = roll_back(done)
        tail = "; roll-back failed for " + ", ".join(failed) if failed else ""
        raise SyncError(f"write failed ({type(exc).__name__}: {exc}); rolled back the files this run wrote{tail}")
    return backup


# --- entry points shared with the hook and the doctor ------------------------------------------------------
def summary(plan: Plan, mode: str) -> str:
    counts = " ".join(f"{k}={plan.count(k)}" for k in FILE_KINDS)
    return (f"baseline {mode} version={plan.bundle.version} {counts} block={plan.block.state} "
            f"remove-lines={len(plan.block.removals)} writes={plan.writes}")


def report(plan: Plan, mode: str) -> list:
    lines = [summary(plan, mode)]
    for it in plan.items:
        lines.append(f"{it.kind}{' (take)' if it.take else ''} {it.target}")
    b = plan.block
    if b.state != "none":
        lines.append(f"block {b.state}{' (take)' if b.take else ''} lines={len(b.inner)}")
        if b.state != "same":
            for d in difflib.ndiff(b.old_inner, b.inner):
                if d[:2] in ("- ", "+ "):
                    lines.append(f"block-line {d[0]} {d[2:]}")
    for n, text in b.removals:
        lines.append(f"remove-line {n}: {text}")
    for n, text, reason in b.kept:
        lines.append(f"kept-line {n}: {text} ({reason})")
    for n, digest, text in b.drops:
        lines.append(f"drop-line {n}:{digest} {text}")
    lines += [f"WARNING: {w}" for w in plan.layer.warnings]
    return lines


def auto_apply(home: Path, bundle_dir: Path = DEFAULT_BUNDLE) -> str | None:
    """The SessionStart step: one notice line, or None. Raises SyncError for a refusal."""
    bundle = load_bundle(bundle_dir)
    if bundle.empty:
        return None
    state = read_state(home)
    head = f"devenv baseline {bundle.version}"
    if state.get("consent") is not True:
        if state.get("consent") is False and state.get("version") == bundle.version:
            return None
        return f"{head}: not set up on this machine; the user can review and apply it with /devenv:setup"
    if state.get("version") == bundle.version:
        return None
    with Lock(home):
        plan = make_plan(home, bundle_dir)
        if plan.conflicts:
            return (f"{head}: {plan.conflicts} conflict(s), nothing written; the user can review them with "
                    f"/devenv:setup")
        if plan.writes == 0:
            new_state = dict(plan.state)
            new_state.update(version=bundle.version, applied_at=now_utc())
            write_state(home, new_state)
            return None
        backup = apply_plan(home, plan, consent=False)
    parts = [f"new={plan.count('new')}", f"update={plan.count('update')}", f"block={plan.block.state}",
             f"remove-lines={len(plan.block.removals)}"]
    where = f"; backup {shown(backup, home)}" if backup else ""
    return f"{head}: applied {' '.join(parts)}{where}"


def drift(home: Path, bundle_dir: Path) -> tuple:
    """(status, evidence) for the doctor."""
    bundle = load_bundle(bundle_dir)
    if bundle.empty:
        return "SKIP", "the baseline bundle is empty"
    plan = make_plan(home, bundle_dir)  # a refusal surfaces here, set up or not
    state = plan.state
    if state.get("consent") is not True:
        said = "declined" if state.get("consent") is False else "not set up"
        return "WARN", f"baseline {said} (plugin={bundle.version}); review it with /devenv:setup"
    head = f"applied={state.get('version')} plugin={bundle.version} conflicts={plan.conflicts} writes={plan.writes}"
    if state.get("version") != bundle.version or plan.conflicts:
        return "WARN", f"{head}; review it with /devenv:setup"
    return "PASS", head


# --- CLI ---------------------------------------------------------------------------------------------------
class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = Parser(prog="baseline_sync.py", description="apply the devenv baseline bundle to ~/.claude")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="write (default: dry-run)")
    mode.add_argument("--decline", action="store_true", help="record that the user declined this version")
    parser.add_argument("--take", action="append", default=[], help="overwrite this conflict target (or `block`)")
    parser.add_argument("--drop", action="append", default=[], help="remove CLAUDE.md line N (N:HASH with --apply)")
    parser.add_argument("--home", default=None, help="home folder stand-in (tests)")
    parser.add_argument("--bundle", default=None, help="bundle folder stand-in (tests)")
    try:
        args = parser.parse_args(argv)
    except UsageError as exc:
        print(f"baseline_sync: {exc}", file=sys.stderr)
        return EXIT_USAGE
    home = Path(args.home) if args.home else Path.home()
    bundle_dir = Path(args.bundle) if args.bundle else DEFAULT_BUNDLE
    try:
        if args.decline:
            bundle = load_bundle(bundle_dir)
            with Lock(home):
                state = read_state(home)
                state.update(version=bundle.version, consent=False, consent_at=now_utc())
                write_state(home, state)
            print(f"baseline declined version={bundle.version}; nothing written")
            return 0
        if not args.apply:
            plan = make_plan(home, bundle_dir, take=args.take, drops=args.drop)
            print("\n".join(report(plan, "dry-run")))
            return 0
        with Lock(home):
            plan = make_plan(home, bundle_dir, take=args.take, drops=args.drop, apply=True)
            backup = apply_plan(home, plan) if not plan.bundle.empty else None
            if plan.bundle.empty and plan.state.get("consent") is not True:
                state = dict(plan.state)
                state.update(version=plan.bundle.version, consent=True, consent_at=now_utc(), applied_at=now_utc())
                write_state(home, state)
        lines = report(plan, "apply")
        if backup:
            lines.append(f"backup {shown(backup, home)}")
        print("\n".join(lines))
        return 0
    except SyncError as exc:
        print(f"baseline_sync: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except OSError as exc:
        print(f"baseline_sync: {type(exc).__name__}: {exc}; nothing written", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
