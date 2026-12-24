#!/usr/bin/env python3
"""Apply the devenv baseline bundle (files and one CLAUDE.md block) to ~/.claude.

  baseline_sync.py [--apply | --decline | --items | --outside-lines]
                   [--groups NAME,NAME,... | --groups none]
                   [--select ID,ID,... | --select-all | --select-none] [--sections TITLE,TITLE,...]
                   [--take PATH ... | --take-all] [--drop N[:HASH] ...] [--home DIR] [--bundle DIR]

Without --apply nothing is written (dry-run). `--apply` writes and records the user's consent; `--decline`
records that the user said no to this version and writes nothing else; `--items` lists the block items by
section with the stored choice; `--outside-lines` lists the CLAUDE.md sentence lines outside the block and
outside fences as `N:HASH<TAB>text` (read only), for `--drop N:HASH`. `--take-all` takes every conflict (not a
user-removed file). `--home` (tests) replaces the home folder; `--bundle` (tests) replaces the
bundle folder, whose parent is the plugin root that holds `.claude-plugin/plugin.json` (the bundle version).

Bundle (`baseline/`; `baseline-candidates/` is never read):
  manifest             `<source under baseline/> -> <target under ~/.claude> [<group>]` per line; `#` lines
                       and blank lines are ignored. A target may not be CLAUDE.md, the older user rules file
                       name handoff-rules.local.md, or under state/ or backups/. devenv.local.md may be a target:
                       like any file, an existing one without a record is a conflict and is not written. A line
                       without `[<group>]` is always installed; a line with one is installed only while the user
                       has chosen that group (`--groups`).
  claude-md-block.md   The block items the user may choose. Each entry is `id: <id>`, `section: <title>`,
                       optionally `requires: <group>`, and `text: <line>`. `#` lines, blank lines and
                       `<!-- ... -->` comments are ignored. An item with `requires:` follows its group: it is in
                       the block exactly while that group is chosen, whatever the item choice says.

User layer (`~/.claude/devenv.local.md`, rules_layer.user_file): `## baseline-skip` lists `- file: <target>`;
the baseline never writes that file.

Files are classified as new (no target), update (the target is what this tool wrote last), same (equal
bytes; the hash is recorded), conflict-modified (recorded, then changed), conflict-unrecorded (exists, no
record), skipped, user-removed (placed by this tool, then deleted: not placed again), kept-user-file (a
SEED_ONCE file such as devenv.local.md that already exists: the user's own settings, never tracked, never a
conflict), unchosen (its group is not chosen: never written; a copy placed earlier is left as it is). A
SEED_ONCE file is placed only when missing and never by hash after that. Conflicts and user-removed files are
written only when named with `--take <target>`.

Groups: `--groups a,b` (or `none`) with --apply stores the chosen groups; later runs, the SessionStart step
included, reuse them, so a chosen group's files follow the bundle on every update. A group the bundle added
since the last choice is never chosen automatically (`new-groups` line). `--sections` chooses every item of
the named block sections (the title, or the title before ` (`, any case), added to `--select`.

CLAUDE.md block, `<!-- DEVENV:START version=<v> -->` ... `<!-- DEVENV:END -->`: it holds only the items the
user chose (`--select` with --apply stores the choice; later runs reuse it), grouped under `## <section>`
titles in bundle order. Every write replaces the whole block, lines edited by hand inside it included (the
backup keeps them; the dry-run says so). A chosen id the bundle no longer has is dropped with one line; an
item the bundle added since the last choice is not chosen automatically. With no item chosen and no block
written before, CLAUDE.md is never opened; choosing none after a block was written removes the block. The
file is written only when it holds no marker line, or one START before one END, every marker outside code
fences; anything else exits 1 with the file unchanged. A missing block is appended (the file is created when
missing; a fence left open at the end refuses). Lines outside the block change only with `--drop N:HASH`
(the line number and hash the dry-run printed for `--drop N`), and only for a sentence line (a list item or
paragraph line) outside fences that starts its item and does not continue on the next line. The BOM and the
line ending of the file are kept.

Writes: a lock (`~/.claude/state/devenv-baseline.lock`), a backup of every file about to be overwritten in
`~/.claude/backups/devenv-baseline/<UTC time>/` (a failed backup writes nothing), then the writes; a failed
write restores what this run changed. A symbolic link at a target, at a folder on its way, or at CLAUDE.md
is refused. State `~/.claude/state/devenv-baseline.json`: {"version", "consent", "consent_at",
"applied_at", "files": {target: sha256}, "selection": [id], "offered": [id], "groups": [group],
"groups_offered": [group], "block_hash"}.

Moved configuration folder: when CLAUDE_CONFIG_DIR names a folder that passes the copy folder check (not blank, kept
as written but for a leading `~`, absolute, an existing folder by a strict resolve, not itself a symbolic link, not
the same folder as ~/.claude), `--apply` also writes copies of the placed `agents/`, `rules/` and `commands/` files of
the chosen groups and of the CLAUDE.md block into that folder. The copies are a separate step after the ~/.claude
writes and the state are done; nothing about a copy stops, refuses or rolls back ~/.claude. Each copy is tried on its
own: one that is edited by hand or was there without a record (never overwritten; `--take` and `--take-all` reach
~/.claude only), a link or under a link folder, unreadable, not a regular file, a CLAUDE.md with broken markers or a
block edited by hand, or a failed write is skipped with one `copy-note:` line. A new copy is created only when nothing
is there; an overwritten one is backed up under `~/.claude/backups/devenv-baseline/<UTC time>/config-dir/`. The folder
and the fingerprints are recorded under `copies` once a copy is there. The variable is read only by `--apply`, never
with `--home` (which writes no copy at all); a later `--apply` whose value cannot place copies, the SessionStart step,
the dry-run and the doctor use the recorded folder after the same check (and that it still resolves to itself), and a
`--apply` retires a recorded folder that is gone to `old_copies`. A changed folder moves the earlier record to
`old_copies`; old copies are never deleted. `scripts/`, devenv.local.md and state/ are never copied.
State `copies`: {"root", "files": {target: sha256}, "block_hash"}; `old_copies`: [the same cells].

Output: one summary line `baseline <dry-run|apply> version=… new=N update=N same=N conflict-modified=N
conflict-unrecorded=N skipped=N user-removed=N kept-user-file=N unchosen=N
block=<none|new|update|same|remove> remove-lines=N writes=N`, then one line per item.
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
import stat
import sys
import tempfile
from datetime import datetime, timezone
from os import open as open_fd  # the descriptor-level open (flags, no text mode): it takes no encoding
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
GROUP_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
GROUP_MARK = re.compile(r"^(.*?)\s+\[([^\]]*)\]$")
NO_GROUPS = "none"
FENCE_RE = re.compile(r"^(`{3,}|~{3,})")
HR_RE = re.compile(r"^(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$")
ITEM_RE = re.compile(r"^\s*(?:[-*+]|[0-9]+[.)])(?:\s|$)")
RESERVED = ("CLAUDE.md", "handoff-rules.local.md")
RESERVED_DIRS = ("state", "backups")
HASH_CHARS = 12
FILE_KINDS = ("new", "update", "same", "conflict-modified", "conflict-unrecorded", "skipped", "user-removed",
              "kept-user-file", "unchosen")
# Files the user writes sections into: placed once when missing, never tracked or overwritten after that.
SEED_ONCE = ("devenv.local.md",)
BOM = b"\xef\xbb\xbf"
EXIT_REFUSED, EXIT_USAGE = 1, 2
CONFIG_ENV = "CLAUDE_CONFIG_DIR"
# The folders of ~/.claude that Claude Code reads and a moved configuration folder gets a copy of.
COPY_DIRS = ("agents", "rules", "commands")
COPY_BACKUP = "config-dir"


class SyncError(Exception):
    """A refusal: nothing was written (or this run's writes were restored)."""


class GroupsUnknown(SyncError):
    """A consented state written before file groups existed: which groups the user wants is not known."""


class UsageError(Exception):
    pass


class Line:
    def __init__(self, line_id):
        self.id, self.section, self.text, self.group = line_id, None, None, None


class Bundle:
    def __init__(self, root, version, files, lines, file_groups=None):
        self.root, self.version = root, version
        self.files = files  # [(source Path, target str)]
        self.lines = lines  # [Line]
        self.file_groups = file_groups or {}  # {target: group} for the files that belong to a group

    @property
    def groups(self) -> list:
        """Every group the manifest or a block item names, in the order they first appear."""
        names = [self.file_groups[t] for _, t in self.files if t in self.file_groups]
        return list(dict.fromkeys(names + [ln.group for ln in self.lines if ln.group]))

    @property
    def empty(self) -> bool:
        return not self.files and not self.lines


class Item:
    def __init__(self, kind, target, source=None, content=b"", take=False, note=""):
        self.kind, self.target, self.source, self.content, self.take = kind, target, source, content, take
        self.note = note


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
    pairs, groups, seen = [], {}, set()
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(" -> ")
        if len(parts) != 2:
            raise SyncError(f"bundle manifest line {n}: expected `<source> -> <target> [<group>]`")
        target_part, group = parts[1].strip(), None
        marked = GROUP_MARK.match(target_part)
        if marked:
            target_part, group = marked.group(1), marked.group(2)
            if not GROUP_RE.match(group):
                raise SyncError(f"bundle manifest line {n}: group must be lower-case letters, digits and `-`: "
                                f"{group!r}")
        src_rel, target = safe_rel(parts[0].strip(), "source"), safe_rel(target_part, "target")
        if target.lower() in {r.lower() for r in RESERVED} or target.split("/")[0].lower() in RESERVED_DIRS:
            raise SyncError(f"bundle manifest line {n}: {target} is owned by the engine, not a bundle target")
        if target in seen:
            raise SyncError(f"bundle manifest line {n}: {target} is listed twice")
        seen.add(target)
        src = bundle_dir / src_rel
        if src.is_symlink() or not src.is_file():
            raise SyncError(f"bundle manifest line {n}: source is not a file in the bundle: {src_rel}")
        pairs.append((src, target))
        if group:
            groups[target] = group
    return pairs, groups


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
            current = Line(value)
            lines.append(current)
        elif current is None:
            raise SyncError(f"{where}: `{key}:` before the first `id:`")
        elif key == "text":
            if current.text is not None:
                raise SyncError(f"{where}: a second `text:` for {current.id}")
            if not value.strip() or value.lstrip().startswith((START_PREFIX, END_PREFIX)) or FENCE_RE.match(value.lstrip()):
                raise SyncError(f"{where}: `text:` is empty, a block marker or a code fence")
            current.text = value
        elif key == "section":
            if current.section is not None:
                raise SyncError(f"{where}: a second `section:` for {current.id}")
            if not value.strip() or value.lstrip().startswith(("#", START_PREFIX, END_PREFIX)) or "," in value:
                raise SyncError(f"{where}: `section:` is empty, a heading mark, a block marker or holds a comma")
            current.section = value.strip()
        elif key == "requires":
            if current.group is not None or not GROUP_RE.match(value):
                raise SyncError(f"{where}: `requires:` must name one group (lower-case letters, digits and `-`)")
            current.group = value
        else:
            raise SyncError(f"{where}: unknown key {key!r} (id, section, requires, text)")
    missing = [ln.id for ln in lines if ln.text is None or ln.section is None]
    if missing:
        raise SyncError(f"block source: no `text:` or `section:` for {', '.join(missing)}")
    return lines


def load_bundle(bundle_dir) -> Bundle:
    bundle_dir = Path(bundle_dir)
    if not bundle_dir.is_dir():
        raise SyncError(f"bundle folder missing: {bundle_dir}")
    files, groups = read_manifest(bundle_dir)
    return Bundle(bundle_dir, plugin_version(bundle_dir), files, read_block_source(bundle_dir), groups)


# --- the user layer ----------------------------------------------------------------------------------------
class UserLayer:
    def __init__(self):
        self.files = set()
        self.warnings = []


LIST_ITEM_RE = re.compile(r"^\s*[-*+]\s+(.*?)\s*$")
SKIP_ENTRY_RE = re.compile(r"^(file|line)\s*:\s*(.*)$")
HEADING_RE = re.compile(r"^(#+)\s*(.*?)\s*$")


def section_items(body) -> list:
    """List item values (`- value`, `* value`, any indent) of a section body, fenced lines left out."""
    items, fenced = [], False
    for ln in body:
        if ln.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        m = None if fenced else LIST_ITEM_RE.match(ln)
        if m:
            items.append(m.group(1))
    return items


def skip_path(value: str) -> str:
    """The target path a `- file:` value names: a trailing ` # comment`, backticks, `./` and `~/.claude/` go.
    Raises SyncError when what is left is not a plain relative path."""
    value = re.sub(r"\s+#.*$", "", value).strip().strip("`").strip()
    for prefix in ("~/.claude/", "./"):
        if value.startswith(prefix):
            value = value[len(prefix):]
    return safe_rel(value, "baseline-skip path")


def read_user_layer(home: Path) -> UserLayer:
    rl = load_sibling("rules_layer")
    layer = UserLayer()
    path, _ = rl.user_file(home)
    if path is None:
        return layer
    try:
        found = rl.sections(path)
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SyncError(f"user rules file unreadable: {path} ({type(exc).__name__})")
    fenced = False
    for ln in text.splitlines():
        if ln.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        m = None if fenced else HEADING_RE.match(ln)
        if m and m.group(2).lower().startswith("baseline-skip") and (
                m.group(1) != "##" or rl.section_id(m.group(2), ("baseline-skip",)) is None):
            layer.warnings.append(f"baseline-skip heading not read (write it as `## baseline-skip`): {ln[:40]!r}")
    for title, body in found:
        if rl.section_id(title, ("baseline-skip",)) is None:
            continue
        for item in section_items(body):
            m = SKIP_ENTRY_RE.match(item)
            if m and m.group(1) == "file":
                try:
                    layer.files.add(skip_path(m.group(2)))
                except SyncError:
                    layer.warnings.append(f"baseline-skip path not usable: {item[:40]!r}")
            elif m:
                layer.warnings.append(f"baseline-skip `- line:` is no longer read; choose block items with "
                                      f"/devenv:setup: {item[:40]!r}")
            else:
                layer.warnings.append(f"baseline-skip line not understood (use `- file: <path>`): {item[:40]!r}")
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
    lists = ([data.get(key, []) for key in ("selection", "offered", "seeded", "groups", "groups_offered")]
             if isinstance(data, dict) else [])
    if (not isinstance(data, dict) or not isinstance(data.get("files", {}), dict)
            or not all(isinstance(v, list) and all(isinstance(i, str) for i in v) for v in lists)):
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


def classify_files(home: Path, bundle: Bundle, state: dict, layer: UserLayer, take=(), take_all=False,
                   groups=()) -> list:
    claude, recorded, items = claude_dir(home), state.get("files", {}), []
    for src, target in bundle.files:
        if target in layer.files:
            items.append(Item("skipped", target, src))
            continue
        path = refuse_links(claude, target)
        group = bundle.file_groups.get(target)
        if group is not None and group not in groups:
            earlier = "; placed earlier, left as it is" if target in recorded and path.exists() else ""
            items.append(Item("unchosen", target, src, note=f"group {group} not chosen{earlier}"))
            continue
        content = src.read_bytes()
        if target in SEED_ONCE:
            if path.exists():
                kind = "kept-user-file"
            else:
                kind = "user-removed" if target in state.get("seeded", []) else "new"
            items.append(Item(kind, target, src, content, take=kind == "user-removed" and target in take))
            continue
        if not path.exists():
            kind = "user-removed" if target in recorded else "new"  # deleted after this tool placed it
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
        takeable = kind.startswith("conflict") or kind == "user-removed"
        taken = target in take or (take_all and kind.startswith("conflict"))
        items.append(Item(kind, target, src, content, take=takeable and taken))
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
    # The item runs on while the next lines belong to it: a wrapped line, or anything indented deeper than its
    # first line (nested items, an indented fence or table, a `#` line, a paragraph after a blank line). Removing
    # the first line would leave those under the item above, so the item is kept.
    nxt = i + k
    while nxt < len(lines) and not lines[nxt].strip():
        nxt += 1
    if nxt < len(lines):
        lead = lines[nxt][:indent(lines[nxt])] + lines[i][:indent(lines[i])]
        deeper = "\t" in lead or indent(lines[nxt]) > indent(lines[i])  # a tab makes the depth unclear: keep
        adjacent = nxt == i + k
        if deeper or (adjacent and not fenced[nxt] and not is_structure(lines[nxt]) and not ITEM_RE.match(lines[nxt])):
            return "the item continues on the next line"
    return None


def line_hash(text: str) -> str:
    return sha(text.encode("utf-8"))[:HASH_CHARS]


class BlockPlan:
    def __init__(self):
        self.state = "none"  # none | new | update | same | remove
        self.data = None  # current file bytes (None: the file is missing or never opened)
        self.new_data = None
        self.inner = []  # the block lines to write
        self.old_inner = []
        self.hand_edited = False  # the block holds lines this tool did not write; they are overwritten
        self.removals = []  # [(line number, text)] from --drop
        self.drops = []  # [(line number, hash, text)]
        self.kept = []  # [(line number, text, reason)]: --drop lines that cannot be removed cleanly
        self.note = ""  # a copy's block that is not written, and why

    @property
    def writes(self) -> bool:
        return self.new_data is not None and self.new_data != self.data


def render_inner(items) -> list:
    """The block lines: each section title as `## <section>` over its chosen items, a blank line between sections.
    Sections keep the bundle order; a section with no chosen item gets no title."""
    out, current = [], None
    for item in items:
        if item.section != current:
            if out:
                out.append("")
            out.append(f"## {item.section}")
            current = item.section
        out.append(item.text)
    return out


def inner_hash(lines) -> str:
    return sha("\n".join(lines).encode("utf-8"))


def plan_block(home: Path, bundle: Bundle, state: dict, chosen: list, drops=(), apply=False, base=None,
               recorded=None) -> BlockPlan:
    """The CLAUDE.md change for the chosen items (bundle Line objects in bundle order). With a `base` (a copy folder)
    its CLAUDE.md, read only when it is a regular file, and the block hash `recorded` for it are used."""
    plan = BlockPlan()
    recorded = state.get("block_hash") if base is None else recorded
    if not chosen and recorded is None and not drops:
        return plan  # nothing chosen and no block written before: CLAUDE.md is never opened
    plan.inner = render_inner(chosen)
    path = (claude_dir(home) if base is None else base) / "CLAUDE.md"
    if path.is_symlink():
        raise SyncError(f"refusing CLAUDE.md that is a symbolic link: {path}")
    if path.exists():
        try:
            plan.data = path.read_bytes() if base is None else read_regular(path)
        except OSError as exc:
            raise SyncError(f"CLAUDE.md unreadable ({type(exc).__name__}); nothing written")
        doc = parse_doc(plan.data)
    else:
        doc = Doc(False, "\n", [], [])
    fenced, open_end = fence_flags(doc.lines)
    block = find_block(doc.lines, fenced)
    if block is not None:
        plan.old_inner = doc.lines[block[0] + 1:block[1]]
        plan.hand_edited = bool(plan.old_inner) and inner_hash(plan.old_inner) != recorded
    if not chosen:
        plan.state = "remove" if block is not None else "none"
    elif block is None:
        if open_end:
            raise SyncError("CLAUDE.md ends inside an open code fence, so an appended block would be code; "
                            "nothing written")
        plan.state = "new"
    else:
        plan.state = "same" if plan.old_inner == plan.inner else "update"
    marked = set()
    for spec in drops:
        number, _, given = spec.partition(":")
        if not number.isdigit() or not 1 <= int(number) <= len(doc.lines):
            raise SyncError(f"--drop {spec}: no such line in CLAUDE.md")
        i = int(number) - 1
        text = doc.lines[i]
        reason = removable(doc.lines, fenced, block, i, (text,))
        if reason is not None:
            plan.kept.append((int(number), text, reason))
            continue
        if apply and not given:
            raise SyncError(f"--drop {spec}: --apply needs N:HASH as the dry-run printed it")
        if given and given != line_hash(text):
            raise SyncError(f"--drop {spec}: line {number} changed since the dry-run")
        plan.drops.append((int(number), line_hash(text), text))
        if i not in marked:
            marked.add(i)
            plan.removals.append((i + 1, text))
    plan.removals.sort()
    if plan.state in ("same", "none") and not marked:
        plan.new_data = plan.data
        return plan
    rendered = [f"<!-- DEVENV:START version={bundle.version} -->"] + plan.inner + [END_LINE]
    out_lines, out_ends = [], []
    for i, (ln, end) in enumerate(zip(doc.lines, doc.ends)):
        if i in marked:
            continue
        if block and plan.state in ("update", "remove") and block[0] <= i <= block[1]:
            if i == block[0] and plan.state == "update":
                out_lines += rendered
                out_ends += [doc.eol] * len(rendered)
                if block[1] == len(doc.lines) - 1:
                    out_ends[-1] = doc.ends[block[1]]
            continue
        out_lines.append(ln)
        out_ends.append(end)
    if plan.state == "new":
        if out_lines:
            if not out_ends[-1]:
                out_ends[-1] = doc.eol
            if out_lines[-1].strip():
                out_lines.append("")
                out_ends.append(doc.eol)
        out_lines += rendered
        out_ends += [doc.eol] * len(rendered)
    plan.new_data = render_doc(Doc(doc.bom, doc.eol, out_lines, out_ends))
    return plan


# --- the plan ----------------------------------------------------------------------------------------------
class Plan:
    def __init__(self, bundle, state, layer, items, block, selection, gone, unseen, groups=(), new_groups=()):
        self.bundle, self.state, self.layer, self.items, self.block = bundle, state, layer, items, block
        self.selection = selection  # the chosen ids, bundle order
        self.gone = gone  # chosen ids the bundle no longer has
        self.unseen = unseen  # bundle ids never offered in a setup run, not chosen
        self.groups = list(groups)  # the chosen groups, bundle order
        self.new_groups = list(new_groups)  # bundle groups never offered in a setup run, not chosen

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
        return sum(1 for it in self.items if it.kind.startswith("conflict") and not it.take)


def resolve_groups(bundle: Bundle, state: dict, groups) -> tuple:
    """(chosen groups in bundle order, new groups). `groups` is None (use the stored choice) or a list."""
    names = bundle.groups
    if groups is not None:
        unknown = [g for g in groups if g not in names]
        if unknown:
            raise SyncError(f"--groups names no bundle group: {', '.join(unknown)} (groups: {', '.join(names) or 'none'})")
        stored, offered = list(groups), set(names)
    else:
        if names and "consent" in state and "groups" not in state:
            # Not read as "no group": that would drop the group items from the block and stop updating the group
            # files without a word. No released version writes such a state; a build of this branch can.
            raise GroupsUnknown("the baseline state was written before file groups; choose them with /devenv:setup "
                                "(baseline_sync.py --groups ...); nothing written")
        stored, offered = state.get("groups") or [], set(state.get("groups_offered") or [])
    chosen = [g for g in names if g in stored]
    return chosen, [g for g in names if g not in offered and g not in chosen]


def resolve_selection(bundle: Bundle, state: dict, select, groups=()) -> tuple:
    """(chosen ids in bundle order, gone ids, unseen ids). `select` is None (use the stored choice) or a list.
    An item that requires a group is chosen exactly while that group is in `groups`."""
    ids = [ln.id for ln in bundle.lines]
    grouped = {ln.id: ln.group for ln in bundle.lines if ln.group}
    if select is not None:
        unknown = [i for i in select if i not in ids]
        if unknown:
            raise SyncError(f"--select names no block item: {', '.join(unknown)}")
        blocked = [i for i in select if i in grouped and grouped[i] not in groups]
        if blocked:
            raise SyncError(f"--select: {blocked[0]} comes with the {grouped[blocked[0]]} group; choose it with "
                            f"--groups {grouped[blocked[0]]}")
        stored = list(select)
        offered = set(ids)
    else:
        stored = state.get("selection") or []
        offered = set(state.get("offered") or [])
        if not isinstance(stored, list) or not all(isinstance(i, str) for i in stored):
            raise SyncError("state file selection has an unexpected shape")
    chosen = [i for i in ids if (grouped[i] in groups if i in grouped else i in stored)]
    gone = [i for i in stored if i not in ids]
    unseen = [i for i in ids if i not in grouped and i not in offered and i not in stored]
    return chosen, gone, unseen


def section_ids(bundle: Bundle, names) -> list:
    """The ids of every item without a group in the named sections: a title, or the title before ` (`, any case."""
    titles = list(dict.fromkeys(ln.section for ln in bundle.lines))
    picked = set()
    for name in names:
        key = name.strip().lower()
        hits = [t for t in titles if key in (t.lower(), t.split(" (", 1)[0].lower())]
        if not hits:
            raise SyncError(f"--sections names no block section: {name.strip()}")
        picked.update(hits)
    return [ln.id for ln in bundle.lines if ln.section in picked and not ln.group]


def make_plan(home: Path, bundle_dir: Path, take=(), drops=(), select=None, apply=False, take_all=False,
              groups=None, sections=None) -> Plan:
    bundle = load_bundle(bundle_dir)
    state = read_state(home)
    chosen_groups, new_groups = resolve_groups(bundle, state, groups)
    if select == "all":
        select = [ln.id for ln in bundle.lines if not ln.group]
    if sections is not None:
        select = list(dict.fromkeys(section_ids(bundle, sections) + list(select or [])))
    chosen, gone, unseen = resolve_selection(bundle, state, select, chosen_groups)
    if bundle.empty:
        return Plan(bundle, state, UserLayer(), [], BlockPlan(), chosen, gone, unseen, chosen_groups, new_groups)
    layer = read_user_layer(home)
    targets = {t for _, t in bundle.files}
    unknown = [t for t in take if t not in targets]
    if unknown:
        raise SyncError(f"--take names no bundle target: {', '.join(unknown)}")
    outside = [t for t in take if t in bundle.file_groups and bundle.file_groups[t] not in chosen_groups]
    if outside:
        group = bundle.file_groups[outside[0]]
        raise SyncError(f"--take {outside[0]}: its group {group} is not chosen; choose it with --groups {group}")
    items = classify_files(home, bundle, state, layer, take=take, take_all=take_all, groups=chosen_groups)
    lines = [ln for ln in bundle.lines if ln.id in chosen]
    block = plan_block(home, bundle, state, lines, drops=drops, apply=apply)
    return Plan(bundle, state, layer, items, block, chosen, gone, unseen, chosen_groups, new_groups)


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


def apply_plan(home: Path, plan: Plan, consent=True, select_given=False, groups_given=False) -> Path | None:
    """Write the plan; returns the backup folder (None when nothing needed one). Raises SyncError."""
    claude = claude_dir(home)
    writes = [(claude / it.target, it.content, it.source) for it in plan.file_writes]
    if plan.block.writes:
        writes.append((claude / "CLAUDE.md", plan.block.new_data, None))
    existing = [path for path, _, _ in writes if path.exists()]
    for path in existing:
        if not os.access(path, os.W_OK):
            raise SyncError(f"refusing a read-only file: {shown(path, home)}; nothing written")
        if path.stat().st_nlink > 1:
            raise SyncError(f"refusing a file with another hard link: {shown(path, home)} (writing would split the "
                            f"link); nothing written")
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
        files, seeded = dict(plan.state.get("files", {})), list(plan.state.get("seeded", []))
        for it in plan.items:
            if it.target in SEED_ONCE:
                files.pop(it.target, None)  # a user file is never tracked by hash
                if (it.kind == "new" or it.take) and it.target not in seeded:
                    seeded.append(it.target)
            elif it.kind in ("new", "update", "same") or it.take:
                files[it.target] = sha(it.content)
        new_state = dict(plan.state)
        new_state.update(version=plan.bundle.version, files=files, seeded=seeded, applied_at=now_utc(),
                         selection=plan.selection, groups=plan.groups)
        if select_given:
            new_state["offered"] = [ln.id for ln in plan.bundle.lines]
        if groups_given:
            new_state["groups_offered"] = plan.bundle.groups
        if consent and plan.state.get("consent") is not True:
            new_state.update(consent=True, consent_at=now_utc())
        if plan.block.state in ("new", "update", "same"):
            new_state["block_hash"] = inner_hash(plan.block.inner)
        elif plan.block.state == "remove":
            new_state.pop("block_hash", None)
        write_state(home, new_state)
    except (OSError, SyncError) as exc:
        failed = roll_back(done)
        tail = "; roll-back failed for " + ", ".join(failed) if failed else ""
        raise SyncError(f"write failed ({type(exc).__name__}: {exc}); rolled back the files this run wrote{tail}")
    return backup


# --- copies in a moved configuration folder ----------------------------------------------------------------
# A separate step after the ~/.claude writes and the state are done: nothing here raises into them. Each copy is
# checked again right before it is written; a folder swapped for a link between that check and the write is not
# caught (no folder descriptors are held), and such a write lands only where a copy would.
class CopySkip(Exception):
    """One copy is left as it is; the text says why."""


class CopyPlan:
    """The copies in a moved configuration folder: the files under agents/, rules/ and commands/ and the block."""

    def __init__(self, root, items, block):
        self.root, self.items, self.block = root, items, block

    def count(self, kind) -> int:
        return sum(1 for it in self.items if it.kind == kind)

    @property
    def writes(self) -> int:
        return sum(1 for it in self.items if it.kind in ("new", "update")) + (1 if self.block.writes else 0)


class CopyRun:
    """What the copy step did: the copies there now as setup placed them, and one line per copy left as it is."""

    def __init__(self, copy=None, notes=()):
        self.copy = copy  # CopyPlan or None
        self.notes = list(notes)  # about the folder as a whole
        self.files = {}  # {target: sha256} written now or already equal to the bundle
        self.written = []  # targets written now
        self.block = None  # "written" | "same" | None
        self.problems = []  # one line per copy (or block) skipped, kept or not written
        self.backup = None  # the backup folder this step made, if any


def read_regular(path: Path) -> bytes:
    """The bytes of a regular file; a link, a named pipe or any other kind raises OSError without waiting."""
    fd = open_fd(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            raise OSError(f"not a regular file: {path}")
        return fh.read()


def check_root(text, home: Path, recorded=False) -> tuple:
    """(folder, None) when `text` names a folder copies may go to, else (None, the reason). The text is kept as
    written (a leading `~` of the variable is expanded); a recorded folder must still resolve to the recorded text."""
    if not isinstance(text, str) or not text.strip():
        return None, "is empty"
    missing = "is not a folder any more" if recorded else "is not an existing folder"
    try:  # `~name` of an unknown user, a NUL character or a folder that cannot be searched is a reason, not a fault
        path = Path(text) if recorded else Path(text).expanduser()
        if not path.is_absolute():
            return None, "is a relative path, which setup does not take"
        try:
            folder = path.resolve(strict=True)
        except FileNotFoundError:
            return None, missing
        if not folder.is_dir():
            return None, missing
        try:
            same = folder.samefile(claude_dir(home))
        except OSError:
            same = False
        if same:
            return None, "is the same folder as ~/.claude"
        if path.is_symlink():
            return None, "is a symbolic link"
        if recorded and str(folder) != text:
            return None, f"now resolves to {folder}"
        return folder, None
    except (OSError, RuntimeError, ValueError) as exc:
        return None, f"cannot be resolved ({type(exc).__name__})"


def copy_cells(state: dict) -> list:
    """The recorded copy cells that have the expected shape: the current one first, then the earlier ones."""
    old = state.get("old_copies")
    cells = [state.get("copies")] + (old if isinstance(old, list) else [])
    return [c for c in cells if isinstance(c, dict) and isinstance(c.get("root"), str)
            and isinstance(c.get("files"), dict)]


def copy_record(state: dict, root: Path) -> dict:
    """What setup recorded for the copies at `root` (the current record or an earlier one), or {}."""
    return next((c for c in copy_cells(state) if c["root"] == str(root)), {})


def lexists(path) -> bool:
    """Something is at `path` (str or Path), a broken link included. The characters go to lstat as written: a Path
    would drop a closing "/" or "/." first, which os.path.lexists never did."""
    try:
        os.lstat(path)
    except (OSError, ValueError):
        return False
    return True


def gone_root(state: dict) -> bool:
    """The recorded copy folder is an absolute path where nothing is any more."""
    cell = state.get("copies")
    root = cell.get("root") if isinstance(cell, dict) else None
    return (isinstance(root, str) and "\x00" not in root and Path(root).is_absolute()
            and not lexists(root))


def copy_target(home: Path, state: dict, read_env=False) -> tuple:
    """(folder or None, [notes]): where the copy step writes. The variable is read only here, and only when
    `read_env` (the setup apply); a value that cannot place copies falls back to the recorded folder, with one note.
    Never raises: a fault is the note."""
    try:
        return _copy_target(home, state, read_env)
    except Exception as exc:  # a copy fault never reaches the ~/.claude results
        return None, [f"copies skipped ({type(exc).__name__}: {exc})"]


def _copy_target(home: Path, state: dict, read_env: bool) -> tuple:
    why, said = None, False
    if read_env:
        raw = os.environ.get(CONFIG_ENV)
        if raw is None:
            why = f"{CONFIG_ENV} is not set"
        else:
            folder, reason = check_root(raw, home)
            if folder is not None:
                return folder, []
            why, said = f"{CONFIG_ENV} {reason}", True
    cell = state.get("copies")
    if cell is None:
        return None, ([f"copies not placed: {why}"] if said else [])
    if not copy_cells({"copies": cell}):
        return None, ["copies not refreshed: the copy record in the baseline state is damaged"]
    folder, reason = check_root(cell["root"], home, recorded=True)
    plain = cell["root"].strip() and cell["root"].isprintable()
    where = shown(Path(cell["root"]), home) if plain else repr(cell["root"])
    if folder is not None:
        return folder, ([f"copies refreshed at the recorded folder {where} ({why})"] if why else [])
    if read_env and gone_root(state):
        return None, [f"copies not placed: the recorded copy folder {where} is gone, so its record moves to "
                      f"old_copies ({why})"]
    hint = ("; restore it, or run /devenv:setup to retire the record" if gone_root(state) else
            f"; restore it, or run /devenv:setup with {CONFIG_ENV} set to the folder")
    return None, [f"copies not refreshed: the recorded copy folder {where} {reason}{hint}"]


def copy_path(root: Path, target: str) -> tuple:
    """(the copy path, None), or (None, why) when a folder on its way is a link or not a folder."""
    folder = root
    for part in target.split("/")[:-1]:
        folder = folder / part
        try:
            mode = os.lstat(folder).st_mode
        except FileNotFoundError:
            break
        except (OSError, ValueError) as exc:
            return None, f"cannot read {folder} ({type(exc).__name__})"
        if stat.S_ISLNK(mode):
            return None, f"under a symbolic link folder {folder}"
        if not stat.S_ISDIR(mode):
            return None, f"under {folder}, which is not a folder"
    return root / target, None


def classify_copy(root: Path, src: Path, target: str, plan, recorded: dict) -> Item:
    if target in plan.layer.files:
        return Item("skipped", target, src)
    group = plan.bundle.file_groups.get(target)
    if group is not None and group not in plan.groups:
        return Item("unchosen", target, src, note=f"group {group} not chosen")
    path, why = copy_path(root, target)
    if path is None:
        return Item("skipped", target, src, note=why)
    content = src.read_bytes()
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return Item("user-removed" if target in recorded else "new", target, src, content)
    except OSError as exc:
        return Item("skipped", target, src, note=f"unreadable ({type(exc).__name__})")
    if stat.S_ISLNK(mode):
        return Item("skipped", target, src, note="a symbolic link")
    if not stat.S_ISREG(mode):
        return Item("skipped", target, src, note="not a regular file")
    try:
        current = read_regular(path)
    except OSError as exc:
        return Item("skipped", target, src, note=f"unreadable ({type(exc).__name__})")
    if current == content:
        kind = "same"
    elif target not in recorded:
        kind = "conflict-unrecorded"
    elif recorded[target] == sha(current):
        kind = "update"
    else:
        kind = "conflict-modified"
    return Item(kind, target, src, content)


def plan_copies(home: Path, plan, root: Path) -> CopyPlan:
    """The copies at `root` for the files and block items `plan` (the ~/.claude plan) chose. Reads, never writes."""
    record = copy_record(plan.state, root)
    recorded = record.get("files", {})
    items = [classify_copy(root, src, t, plan, recorded) for src, t in plan.bundle.files
             if t.split("/")[0] in COPY_DIRS]
    lines = [ln for ln in plan.bundle.lines if ln.id in plan.selection]
    try:
        block = plan_block(home, plan.bundle, plan.state, lines, base=root, recorded=record.get("block_hash"))
        if block.hand_edited and block.state in ("update", "remove"):
            block = BlockPlan()
            block.note = "the block in it was edited by hand or was there before setup; setup does not overwrite it"
    except (SyncError, OSError, ValueError) as exc:  # broken markers, a link, a folder that cannot be searched
        block = BlockPlan()
        block.note = str(exc).replace("; nothing written", "")
    return CopyPlan(root, items, block)


def create_new(path: Path, content: bytes, mode_from: Path | None) -> None:
    """Write a file only when nothing is at `path` (FileExistsError otherwise)."""
    mode = stat.S_IMODE(os.stat(mode_from).st_mode) if mode_from is not None else 0o644
    fd = open_fd(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
            os.fchmod(fh.fileno(), mode)  # the descriptor, not the name: a name swapped for a link is not followed
    except BaseException:
        path.unlink(missing_ok=True)  # created by this run (O_EXCL)
        raise


def overwrite_copy(home: Path, run: CopyRun, path: Path, rel: str, expected: bytes, content: bytes,
                   mode_from, backup) -> None:
    """Replace a copy that still holds `expected`, after a backup under <backup>/config-dir/."""
    if read_regular(path) != expected:
        raise CopySkip("changed while setup ran; kept")
    if not os.access(path, os.W_OK):
        raise CopySkip("a read-only file; kept")
    if os.lstat(path).st_nlink > 1:
        raise CopySkip("a file with another hard link; kept")
    if run.backup is None:
        run.backup = backup or backup_folder(home)
    saved = run.backup / COPY_BACKUP / rel
    saved.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, saved)
    replace_file(path, content, mode_from)


def write_copies(home: Path, plan, copy: CopyPlan, backup=None) -> CopyRun:
    """Write each copy on its own; a copy that cannot be written is left as it is with one line."""
    run, where = CopyRun(copy), shown(copy.root, home)
    recorded = copy_record(plan.state, copy.root).get("files", {})
    for it in copy.items:
        if it.kind == "same":
            run.files[it.target] = sha(it.content)
        elif it.kind.startswith("conflict"):
            run.problems.append(f"copy kept: {it.target} at {where} was edited by hand or was there before setup; "
                                f"setup does not overwrite a copy (copy ~/.claude/{it.target} over it to follow the "
                                f"bundle)")
        elif it.kind == "skipped" and it.note:
            run.problems.append(f"copy skipped: {it.target} at {where}: {it.note}")
        elif it.kind in ("new", "update"):
            try:
                path, why = copy_path(copy.root, it.target)
                if path is None:
                    raise CopySkip(why)
                if it.kind == "new":
                    path.parent.mkdir(parents=True, exist_ok=True)
                    if copy_path(copy.root, it.target)[0] is None:
                        raise CopySkip("a folder on its way became a link")
                    create_new(path, it.content, it.source)
                else:
                    old = read_regular(path)
                    if sha(old) != recorded.get(it.target):
                        raise CopySkip("changed while setup ran; kept")
                    overwrite_copy(home, run, path, it.target, old, it.content, it.source, backup)
                run.files[it.target] = sha(it.content)
                run.written.append(it.target)
            except FileExistsError:
                run.problems.append(f"copy kept: {it.target} at {where} appeared while setup ran")
            except CopySkip as exc:
                run.problems.append(f"copy skipped: {it.target} at {where}: {exc}")
            except OSError as exc:
                run.problems.append(f"copy not written: {it.target} at {where} ({type(exc).__name__}: {exc})")
    block = copy.block
    if block.note:
        run.problems.append(f"copy skipped: CLAUDE.md at {where}: {block.note}")
    elif block.writes:
        path = copy.root / "CLAUDE.md"
        try:
            if block.data is None:
                create_new(path, block.new_data, None)
            else:
                overwrite_copy(home, run, path, "CLAUDE.md", block.data, block.new_data, None, backup)
            run.block = "written"
        except FileExistsError:
            run.problems.append(f"copy kept: CLAUDE.md at {where} appeared while setup ran")
        except CopySkip as exc:
            run.problems.append(f"copy skipped: CLAUDE.md at {where}: {exc}")
        except OSError as exc:
            run.problems.append(f"copy not written: CLAUDE.md at {where} ({type(exc).__name__}: {exc})")
    elif block.state == "same":
        run.block = "same"
    return run


def record_copies(home: Path, run: CopyRun, retire=False) -> None:
    """Record the copies `run` placed in the state written by the ~/.claude step. A folder where nothing is placed
    does not replace the record; a retired or replaced record moves to `old_copies`."""
    state = read_state(home)
    cells = copy_cells(state)
    current = next((c for c in cells if c is state.get("copies")), None)
    old = [c for c in cells if c is not current]
    if retire and current is not None:
        cell = None
        old.append(current)
    elif run.copy is not None:
        root = str(run.copy.root)
        record = copy_record(state, run.copy.root)
        cell = {"root": root, "files": {**record.get("files", {}), **run.files}}
        block_hash = record.get("block_hash")
        if run.block is not None:
            block_hash = None if run.copy.block.state == "remove" else inner_hash(run.copy.block.inner)
        if block_hash:
            cell["block_hash"] = block_hash
        moved = current is not None and current["root"] != root
        if (current is None or moved) and not run.files and run.block is None:
            stays = f"; the record stays at {shown(Path(current['root']), home)}" if current is not None else ""
            run.notes.append(f"copies not recorded: nothing was placed at {shown(run.copy.root, home)}{stays}")
            return
        old = [c for c in old if c["root"] != root] + ([current] if moved else [])
    else:
        return
    new_state = dict(state)
    if cell is None:
        new_state.pop("copies", None)
    else:
        new_state["copies"] = cell
    if old:
        new_state["old_copies"] = old
    else:
        new_state.pop("old_copies", None)
    if new_state != state:
        write_state(home, new_state)


def dry_run_copies(home: Path, plan) -> list:
    """[(is a note, line)] the dry-run shows for the recorded copy folder. Never raises: a fault is one note."""
    try:
        root, notes = copy_target(home, plan.state)
        lines = [(False, ln) for ln in copy_lines(plan_copies(home, plan, root), home)] if root is not None else []
        return lines + [(True, n) for n in notes]
    except Exception as exc:  # a copy fault never changes the ~/.claude lines or the exit code
        return [(True, f"copies not shown ({type(exc).__name__}: {exc})")]


def copy_step(home: Path, plan, root, notes, backup=None, setup=False) -> CopyRun:
    """The copy step, run after the ~/.claude step has written and recorded. A setup apply retires a recorded folder
    that is gone. Never raises: a problem is a line."""
    run = CopyRun(None, notes)
    try:
        retire = setup and root is None and gone_root(plan.state)
        if root is not None:
            copy = plan_copies(home, plan, root)
            done = write_copies(home, plan, copy, backup)
            done.notes = run.notes
            run = done
        record_copies(home, run, retire)
    except Exception as exc:  # the copies are an addition: no fault here may undo or fail the ~/.claude step
        run.notes.append(f"copies not finished ({type(exc).__name__}: {exc})")
    return run


def copy_lines(copy: CopyPlan, home: Path, written=None) -> list:
    """The summary line of the copies and one line per copy that is not `same` or `unchosen`."""
    counts = " ".join(f"{k}={copy.count(k)}" for k in FILE_KINDS if k != "kept-user-file")
    writes = copy.writes if written is None else written
    lines = [f"copies {shown(copy.root, home)} {counts} block={copy.block.state} writes={writes}"]
    return lines + [f"copy {it.kind} {it.target}{f' ({it.note})' if it.note else ''}"
                    for it in copy.items if it.kind not in ("same", "unchosen")]


def copy_problems(copy: CopyPlan, home: Path) -> list:
    """The doctor's line for each copy that is missing, differs, is older than the bundle or cannot be read."""
    where, lines = shown(copy.root, home), []
    said = {"new": "is missing", "user-removed": "is missing", "update": "is older than the bundle",
            "conflict-modified": "differs from what setup placed",
            "conflict-unrecorded": "differs from what setup placed"}
    for it in copy.items:
        if it.kind in said:
            lines.append(f"copy at {where}: {it.target} {said[it.kind]}")
        elif it.kind == "skipped" and it.note:
            lines.append(f"copy at {where}: {it.target} is skipped: {it.note}")
    block = copy.block
    if block.note:
        lines.append(f"copy at {where}: CLAUDE.md is skipped: {block.note}")
    elif block.state == "new":
        lines.append(f"copy at {where}: the CLAUDE.md block is missing")
    elif block.state == "update":
        lines.append(f"copy at {where}: the CLAUDE.md block is older than the bundle")
    elif block.state == "remove":
        lines.append(f"copy at {where}: the CLAUDE.md block is there but no block item is chosen")
    return lines


def old_copy_lines(state: dict, home: Path) -> list:
    """One line for each earlier copy folder that still holds files or the block setup placed there. A folder that is
    now a link, or the same folder as the current one, is not an old copy."""
    lines, current = [], state.get("copies")
    now = current.get("root") if isinstance(current, dict) and isinstance(current.get("root"), str) else None
    for cell in [c for c in copy_cells(state) if c is not current]:
        root = Path(cell["root"])
        if not root.is_absolute() or root.is_symlink():
            continue
        try:
            if now is not None:
                # os.stat on the characters as written: Path.samefile drops a closing "/" and, from 3.12, reads "" as "."
                mine, theirs = os.stat(root), os.stat(now)
                if (mine.st_dev, mine.st_ino) == (theirs.st_dev, theirs.st_ino):
                    continue
        except (OSError, ValueError):
            pass
        held = [f"{n} file(s)" for n in [sum(1 for t in cell["files"] if (root / t).is_file())] if n]
        if cell.get("block_hash"):
            try:
                text = read_regular(root / "CLAUDE.md").decode("utf-8", "replace")
            except OSError:
                text = ""
            if any(ln.startswith(START_PREFIX) for ln in text.splitlines()):
                held.append("the CLAUDE.md block")
        if held:
            lines.append(f"old copy left at {shown(root, home)} ({', '.join(held)} setup placed there earlier): setup "
                         f"no longer updates it and never deletes it; delete it yourself if you do not use it")
    return lines


# --- entry points shared with the hook and the doctor ------------------------------------------------------
def summary(plan: Plan, mode: str) -> str:
    counts = " ".join(f"{k}={plan.count(k)}" for k in FILE_KINDS)
    return (f"baseline {mode} version={plan.bundle.version} {counts} block={plan.block.state} "
            f"remove-lines={len(plan.block.removals)} writes={plan.writes}")


def report(plan: Plan, mode: str) -> list:
    lines = [summary(plan, mode)]
    for it in plan.items:
        lines.append(f"{it.kind}{' (take)' if it.take else ''} {it.target}{f' ({it.note})' if it.note else ''}")
    b = plan.block
    if plan.bundle.groups:
        lines.append(f"groups {','.join(plan.groups) if plan.groups else '(none)'}")
    if plan.new_groups:
        lines.append(f"new-groups {','.join(plan.new_groups)} (not chosen; review them with /devenv:setup)")
    lines.append(f"selection {','.join(plan.selection) if plan.selection else '(none)'}")
    lines += [f"gone-item {i} (no longer in the bundle; dropped from the selection)" for i in plan.gone]
    if plan.unseen:
        lines.append(f"new-items {','.join(plan.unseen)} (not chosen; review them with /devenv:setup)")
    if b.state != "none":
        lines.append(f"block {b.state} lines={len(b.inner)}")
        if b.hand_edited and b.state in ("update", "remove"):
            lines.append("block-note: lines edited by hand inside the block are overwritten (the backup keeps them)")
        if b.state != "same":
            for d in difflib.ndiff(b.old_inner, b.inner if b.state != "remove" else []):
                if d[:2] in ("- ", "+ "):
                    lines.append(f"block-line {d[0]} {d[2:]}")
    for n, text in b.removals:
        lines.append(f"remove-line {n}: {text}")
    for n, digest, text in b.drops:
        lines.append(f"drop-line {n}:{digest} {text}")
    for n, text, reason in b.kept:
        lines.append(f"kept-line {n}: {text} ({reason})")
    lines += [f"WARNING: {w}" for w in plan.layer.warnings]
    return lines


def outside_lines(home: Path) -> list:
    """`N:HASH<TAB>text` for every sentence line of CLAUDE.md outside the block and outside fences (read only).
    The hash is the one `--drop N:HASH` takes. Whether a line means the same as a block item is not judged here."""
    path = claude_dir(home) / "CLAUDE.md"
    if path.is_symlink():
        raise SyncError(f"refusing CLAUDE.md that is a symbolic link: {path}")
    if not path.exists():
        return []
    try:
        doc = parse_doc(path.read_bytes())
    except OSError as exc:
        raise SyncError(f"CLAUDE.md unreadable ({type(exc).__name__})")
    fenced, _ = fence_flags(doc.lines)
    block = find_block(doc.lines, fenced)
    return [f"{i + 1}:{line_hash(ln)}\t{ln}" for i, ln in enumerate(doc.lines)
            if not fenced[i] and not is_structure(ln) and not (block and block[0] <= i <= block[1])]


def items_report(home: Path, bundle_dir: Path) -> list:
    """The block items by section, `x` before the ones the stored selection holds."""
    bundle = load_bundle(bundle_dir)
    state = read_state(home)
    try:
        groups, _ = resolve_groups(bundle, state, None)
    except GroupsUnknown:
        groups = []  # setup lists the items before it asks for the groups
    chosen, _, unseen = resolve_selection(bundle, state, None, groups)
    lines, current = [f"baseline items version={bundle.version} total={len(bundle.lines)} chosen={len(chosen)}"], None
    for group in bundle.groups:
        files = [t for _, t in bundle.files if bundle.file_groups.get(t) == group]
        items = [ln.id for ln in bundle.lines if ln.group == group]
        lines.append(f"group {group} {'x' if group in groups else '-'} files={','.join(files) or '-'} "
                     f"items={','.join(items) or '-'}")
    for ln in bundle.lines:
        if ln.section != current:
            lines.append(f"section {ln.section}")
            current = ln.section
        mark = "x" if ln.id in chosen else ("new" if ln.id in unseen and chosen else "-")
        lines.append(f"item {ln.id} {mark} {ln.text}")
    return lines


def installed_folder(home: Path, bundle_dir: Path) -> str:
    """Whether this bundle belongs to the installed plugin: "yes", "other" or "unknown".

    Reads the install record by the rule of the placed entry script (`devenv_engine.py install_path`): the entries
    whose key starts with `devenv@`; with several, the one of user scope. No record file or no devenv entry is "yes"
    (a user of `--plugin-dir` alone is not held back); a record or entry that cannot be judged is "unknown".
    """
    record = claude_dir(home) / "plugins" / "installed_plugins.json"
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
        values = [value for key, value in data["plugins"].items() if key.startswith("devenv@")]
    except FileNotFoundError:
        return "yes"
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "unknown"
    entries = [e for value in values if isinstance(value, list) for e in value]
    if (any(not isinstance(value, list) for value in values)
            or any(not isinstance(e, dict) for e in entries)):  # a shape nobody can judge is not "no entry"
        return "unknown"
    if not entries:
        return "yes"
    if len(entries) > 1:
        entries = [e for e in entries if e.get("scope") == "user"]
        if len(entries) != 1:
            return "unknown"
    where = entries[0].get("installPath")
    if not isinstance(where, str) or not where:
        return "unknown"
    try:
        return "yes" if Path(where).resolve() == Path(bundle_dir).parent.resolve() else "other"
    except (OSError, RuntimeError, ValueError):
        return "unknown"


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
    # a session whose plugin is not the installed one (a development copy read with --plugin-dir) never places the
    # default bundle in the folder every project shares; /devenv:setup (the user's own call) still can
    belongs = installed_folder(home, bundle_dir)
    if belongs != "yes":
        why = ("this session's plugin is not the installed plugin's folder" if belongs == "other"
               else "the install record cannot be judged")
        return (f"{head}: {why}, so the default bundle is not placed; placed version {state.get('version')}, this "
                f"bundle's version {bundle.version}; the user can place it with /devenv:setup")
    with Lock(home):
        try:
            plan = make_plan(home, bundle_dir)
        except GroupsUnknown:
            return (f"{head}: the baseline state was written before file groups, so nothing was written; the user "
                    f"can choose the groups with /devenv:setup")
        if plan.conflicts:
            return (f"{head}: {plan.conflicts} conflict(s), nothing written; the user can review them with "
                    f"/devenv:setup")
        backup = apply_plan(home, plan, consent=False) if plan.writes else None
        if not plan.writes:
            new_state = dict(plan.state)
            new_state.update(version=bundle.version, applied_at=now_utc(), selection=plan.selection,
                             groups=plan.groups)
            write_state(home, new_state)
        # ~/.claude is placed and recorded; the copies follow the recorded folder (the variable is not read)
        root, notes = copy_target(home, plan.state)
        run = copy_step(home, plan, root, notes, backup)
    parts = []
    if plan.writes:
        names = [f"{kind}: {', '.join(it.target for it in plan.items if it.kind == kind)}"
                 for kind in ("new", "update") if plan.count(kind)]
        if plan.block.writes:
            names.append(f"CLAUDE.md block {plan.block.state}")
        parts.append(f"applied new={plan.count('new')} update={plan.count('update')} block={plan.block.state} "
                     f"({'; '.join(names)})")
    if run.written or run.block == "written":
        kinds = {it.target: it.kind for it in run.copy.items}
        parts.append(f"copies updated at {shown(run.copy.root, home)}: "
                     f"new={sum(kinds[t] == 'new' for t in run.written)} "
                     f"update={sum(kinds[t] == 'update' for t in run.written)} "
                     f"block={run.copy.block.state if run.block == 'written' else 'unchanged'}")
    parts += run.notes
    if run.problems:
        parts.append(f"{len(run.problems)} copy problem(s) at {shown(run.copy.root, home)} (kept, skipped or not "
                     f"written; ~/.claude is updated); /devenv:setup lists them")
    if plan.count("user-removed"):
        parts.append(f"{plan.count('user-removed')} file(s) the user removed stay removed")
    if plan.layer.warnings:
        parts.append(f"{len(plan.layer.warnings)} baseline-skip warning(s); /devenv:setup shows them")
    if plan.gone:
        parts.append(f"{len(plan.gone)} chosen block item(s) left the bundle: {','.join(plan.gone)}")
    if plan.unseen:
        parts.append(f"{len(plan.unseen)} new block item(s) not chosen; the user can review them with /devenv:setup")
    if plan.new_groups:
        parts.append(f"{len(plan.new_groups)} new group(s) not chosen: {','.join(plan.new_groups)}; the user can "
                     f"review them with /devenv:setup")
    if not parts:
        return None
    backup = backup or run.backup
    where = f"; backup {shown(backup, home)}" if backup else ""
    return f"{head}: {'; '.join(parts)}{where}"


def drift(home: Path, bundle_dir: Path) -> tuple:
    """(status, evidence) for the doctor."""
    bundle = load_bundle(bundle_dir)
    if bundle.empty:
        return "SKIP", "the baseline bundle is empty"
    try:
        plan = make_plan(home, bundle_dir)  # a refusal surfaces here, set up or not
    except GroupsUnknown as exc:
        return "WARN", f"{exc}; review it with /devenv:setup"
    state = plan.state
    if state.get("consent") is not True:
        said = "declined" if state.get("consent") is False else "not set up"
        return "WARN", f"baseline {said} (plugin={bundle.version}); review it with /devenv:setup"
    head = (f"applied={state.get('version')} plugin={bundle.version} conflicts={plan.conflicts} "
            f"writes={plan.writes} chosen={len(plan.selection)} new-items={len(plan.unseen)} "
            f"groups={','.join(plan.groups) or 'none'} new-groups={len(plan.new_groups)}")
    if state.get("version") != bundle.version or plan.conflicts or plan.unseen or plan.new_groups or plan.writes:
        return "WARN", f"{head}; review it with /devenv:setup"
    return "PASS", head


def copy_drift(home: Path, bundle_dir: Path) -> list:
    """The doctor's lines about the copies in a moved configuration folder (empty when setup recorded none). Uses
    the recorded folder only; the variable is not read."""
    bundle = load_bundle(bundle_dir)
    if bundle.empty:
        return []
    state = read_state(home)
    if state.get("copies") is None and not state.get("old_copies"):
        return []
    try:
        plan = make_plan(home, bundle_dir)
    except GroupsUnknown:
        return []
    try:  # a copy fault is one more line; the ~/.claude result of the doctor stays its own
        root, lines = copy_target(home, state)
        if root is not None:
            lines += copy_problems(plan_copies(home, plan, root), home)
        return lines + old_copy_lines(state, home)
    except Exception as exc:
        return [f"copies not checked ({type(exc).__name__}: {exc})"]


# --- CLI ---------------------------------------------------------------------------------------------------
class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


def groups_arg(args) -> list | None:
    if args.groups is None:
        return None
    names = [g.strip() for g in args.groups.split(",") if g.strip()]
    if names == [NO_GROUPS]:
        return []
    if not names or NO_GROUPS in names:
        raise UsageError(f"--groups needs group names, or `{NO_GROUPS}` alone")
    return names


def sections_arg(args) -> list | None:
    if args.sections is None:
        return None
    names = [n.strip() for n in args.sections.split(",") if n.strip()]
    if not names:
        raise UsageError("--sections needs at least one section title")
    if args.select_all or args.select_none:
        raise UsageError("--sections adds to --select; it cannot go with --select-all or --select-none")
    return names


def selection_arg(args) -> list | None:
    if args.select_all:
        return "all"
    if args.select_none:
        return []
    if args.select is not None:
        ids = [i.strip() for i in args.select.split(",") if i.strip()]
        if not ids:
            raise UsageError("--select needs at least one id (use --select-none for none)")
        return ids
    return None


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = Parser(prog="baseline_sync.py", description="apply the devenv baseline bundle to ~/.claude")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="write (default: dry-run)")
    mode.add_argument("--decline", action="store_true", help="record that the user declined this version")
    mode.add_argument("--items", action="store_true", help="list the block items by section with the stored choice")
    mode.add_argument("--outside-lines", action="store_true",
                      help="list CLAUDE.md sentence lines outside the block as N:HASH<TAB>text")
    pick = parser.add_mutually_exclusive_group()
    pick.add_argument("--select", default=None, help="the block item ids to keep in the block, comma-separated")
    pick.add_argument("--select-all", action="store_true", help="every block item")
    pick.add_argument("--select-none", action="store_true", help="no block item (the block is removed)")
    parser.add_argument("--sections", default=None, help="every item of these block sections, comma-separated")
    parser.add_argument("--groups", default=None, help="the file groups to install, comma-separated, or none")
    parser.add_argument("--take", action="append", default=[], help="overwrite this conflict target")
    parser.add_argument("--take-all", action="store_true", help="overwrite every conflict target (after a backup)")
    parser.add_argument("--drop", action="append", default=[], help="remove CLAUDE.md line N (N:HASH with --apply)")
    parser.add_argument("--home", default=None, help="home folder stand-in (tests)")
    parser.add_argument("--bundle", default=None, help="bundle folder stand-in (tests)")
    try:
        args = parser.parse_args(argv)
        if args.take and args.take_all:
            raise UsageError("--take and --take-all cannot be given together")
        select = selection_arg(args)
        groups, sections = groups_arg(args), sections_arg(args)
    except UsageError as exc:
        print(f"baseline_sync: {exc}", file=sys.stderr)
        return EXIT_USAGE
    home = Path(args.home) if args.home else Path.home()
    bundle_dir = Path(args.bundle) if args.bundle else DEFAULT_BUNDLE
    try:
        if args.items:
            print("\n".join(items_report(home, bundle_dir)))
            return 0
        if args.outside_lines:
            rows = outside_lines(home)
            if rows:
                print("\n".join(rows))
            return 0
        if args.decline:
            bundle = load_bundle(bundle_dir)
            with Lock(home):
                state = read_state(home)
                state.update(version=bundle.version, consent=False, consent_at=now_utc())
                write_state(home, state)
            print(f"baseline declined version={bundle.version}; nothing written")
            return 0
        if not args.apply:
            plan = make_plan(home, bundle_dir, take=args.take, drops=args.drop, select=select, take_all=args.take_all,
                             groups=groups, sections=sections)
            lines = report(plan, "dry-run")
            if args.home is None and not plan.bundle.empty:  # the recorded folder; the variable is not read
                lines += [f"copy-note: {n}" if i else n for i, n in dry_run_copies(home, plan)]
            print("\n".join(lines))
            return 0
        run = None
        with Lock(home):
            plan = make_plan(home, bundle_dir, take=args.take, drops=args.drop, select=select, apply=True,
                             take_all=args.take_all, groups=groups, sections=sections)
            backup = None if plan.bundle.empty else apply_plan(
                home, plan, select_given=select is not None or sections is not None, groups_given=groups is not None)
            if args.home is None and not plan.bundle.empty:  # an explicit home writes no copy
                root, notes = copy_target(home, plan.state, read_env=True)  # the one read of the variable
                run = copy_step(home, plan, root, notes, backup, setup=True)
        lines = report(plan, "apply")
        if plan.bundle.empty:
            lines.append("the bundle is empty; nothing to consent to, nothing recorded")
        if backup:
            lines.append(f"backup {shown(backup, home)}")
        if run is not None:
            if run.copy is not None:
                lines += copy_lines(run.copy, home, len(run.written) + (run.block == "written"))
            lines += [f"copy-note: {n}" for n in run.notes + run.problems]
            if run.backup is not None and run.backup != backup:
                lines.append(f"copy backup {shown(run.backup, home)}")
        print("\n".join(lines))
        return 0
    except SyncError as exc:
        print(f"baseline_sync: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except OSError as exc:
        print(f"baseline_sync: {type(exc).__name__}: {exc}; nothing written", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("baseline_sync.py", main) if usage_log else main())
