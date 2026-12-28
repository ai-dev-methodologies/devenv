#!/usr/bin/env python3
"""Evidence seal: a fingerprint of the evidence files, written at session start and compared at every stop of the
main session, so a change the evidence guard (hook_read.py) did not refuse is reported once at the end of that turn.

No command line: hook_session_start.py calls start() and hook_context.py calls check() and commit(). Other modules
may call targets(), fingerprint() and compare() for any set of files.

Targets (targets(); a file that does not exist when the seal is made is not watched, so a new file is never a
change). A compare watches the targets of this stop together with every path of the seal, each with its sealed
kind, so moving `cwd` to another repository changes nothing and the ledgers left behind stay watched:
- append (may only grow): the `.jsonl` files of the session's project folder (the folder of `transcript_path`
  directly under <home>/.claude/projects, subagent transcripts included), the lane ledger folder <state>/lanes
  (its `stop/` counts left out), and `review-rounds.tsv` and `review-exemptions.tsv` in `<improve_root>/state/` of
  the repository at `cwd` (its main worktree and its own toplevel).
- folder (may not move): the session's project folder itself while it is a real folder; a link or a missing folder
  is "folder moved or removed" (once; the files under it are compared through the link, and their removal is not
  listed again). A session folder that is a link is walked like a real one, but has no folder entry.
- fixed (may not change): <state>/devenv-baseline.json, the agent definitions the baseline places (the `agents/`
  targets with a group in the bundle manifest), <claude>/plugins/installed_plugins.json, the entry script
  <claude>/scripts/devenv_engine.py, every file under `<improve_root>/state/review-archive/`, and every file of the
  running plugin when it is installed under <claude>/plugins/cache (`__pycache__` and `.pyc` left out; a checkout
  elsewhere is not watched).
- present (may not vanish): the subagent `.meta.json` files of the session's project folder, and the closed markers
  `<name>.closed` in `<improve_root>/state/dispatch-seal/`.
- append, too: the failed close records `<name>.close-fail` in that folder (dispatch_check.py appends one line per
  failed close; removing one would let the order mask other orders again), and the live results `live.jsonl` there
  (LIVE_LEDGER; `dispatch live record` appends one line per result). `merges.jsonl` there is not watched: each merge
  puts a new file in its place.
- entries (may only gain entries): the order seals `<name>.json` in `<improve_root>/state/dispatch-seal/`
  (dispatch_check.py `dispatch order`; temporary files starting with `.` left out). Entries may be added at the end
  and a reseal entry may turn from unused to used; any other change of the header or an entry is a change.
- sections: the user layer (rules_layer.user_file: the new name, else the older one): only the text of its guarded
  sections (hook_read.USER_SECTIONS, read by hook_read.guard_section) counts, so an edit of another section is no
  change. The file read at the seal and the file read at this stop are compared by those sections even when their names
  differ (read_layer), so sections that come, go or change with a new name are a change, and the same ones under the
  other name are none. `## baseline-skip` is one of them (the user's list below, which a session may not write); it and
  `## live-install` are in the digest only while they are there (sections_digest), so of the sessions open when an
  engine that guards one was installed only those with the section block, once.
Not watched: the hooks' own state (review-running.tsv, context-guard, agent-gate-off, handback, lanes/stop, the
evidence seals), transcripts of other project folders, plugin code outside the devenv install, memory notes.

Placed files: the files of the install record under agents/, rules/, commands/ and scripts/ and the devenv block of
<claude>/CLAUDE.md are compared with the install record (sha256 and block_hash) at every stop, not with the seal, so
a difference present at the session start or made while a stop was skipped blocks too, once per turn; a file only
the bundle lists is compared with the seal and then with the bundle's own file. The bundled agent definitions and the
engine entry script keep their seal compare as before, so a change to them is still reported once even when
/devenv:setup wrote it.
A recorded file the user lists under `## baseline-skip` (skip_list) is compared with the seal,
not with the record: a difference from before the session never blocks, a change during it blocks that turn's stop
once, whatever the new content is (the recorded text too), and once the check has written its new seal, the new
content is what it compares with. The list counts for nothing else (CLAUDE.md, a file only the bundle lists, the
other evidence), and it is not used at a stop without a seal or when the user layer cannot be read (a block that
names a placed file of the install record then says so). At a stop with a seal that cannot read the user layer, every
recorded file is compared with the seal and with the record, and a difference from either blocks. A listed file
replaced by one with the same bytes, a link to such a file included, is no change. Limit: a change to a listed file in
a turn that is not compared (at or over the block level, a user abort, a context-limit end), or after the session's
last turn end, is not reported when that session does not go on; the next session's seal starts from it.

Compare (compare()): append: removed, replaced (another inode; the device number is not compared),
truncated (smaller), rewritten (the first EDGE bytes or the last EDGE bytes of the sealed size
differ). A same-length change in the middle of an append file is not seen (accepted
limit). fixed: removed, changed (sha256). entries: removed, rewritten (seal_entries and
entries_kept; a seal that was no JSON when sealed is compared by sha256). present: removed. sections: section changed. A path
that is no longer a regular file (a FIFO or a folder in its place) is removed and is never opened. append, fixed
and entries: unreadable (the file can no longer be read); its entry keeps what was last read (key, sha256 or edges), and
once it reads again it is compared with that, so an unreadable spell hides no change and never blocks twice. A
file never read (unreadable since it was first sealed) that reads again is "readable again", once. A file is
read again only when its (device, inode, size, ctime_ns) moved, or when its ctime was within SETTLE_NS of the
moment it was sealed (a change in the same clock tick is then still read). ctime cannot be set back by a tool call,
unlike mtime. The user layer is small and is read at every stop, once: that read gives the digest of its guarded
sections and the baseline-skip list. When it is there and cannot be read, or is no UTF-8, this stop knows neither: it
says so in a notice (LAYER_UNREAD) and does not block for that alone. The digest in a seal is known, or null: unknown.
Such a stop writes its new seal like any other, with the last known digest in it, so the next stop that reads the layer
compares with that. Where none was ever known (a session start that could not read it, or such a stop after a lost
seal), the first stop that reads the layer says so in a notice (LAYER_FIRST) and does not block for it, and what it
reads is the base from then on.
Limits: while the layer cannot be read, the notice comes at every stop. What came into the guarded sections between a
start that could not read them and the first read is that notice only. A session open at the update whose seal an older
engine wrote without being able to read the layer (it sealed the digest of no text) is blocked once.

Seal file: <state>/evidence-seal/<session id>.json {"version", "session", "made", "blocked", "cleanup_days",
"files"}, written through a temporary file and os.replace; every entry keeps the file's mtime, which never goes
back from the sealed one, and a file new to a seal gets at least the time it was first sealed. A seal of another
version or session, or without a `sections` entry, is broken. Markers beside it:
- <session id>.sealed: written with the session's first seal; while it is there, a missing seal is "seal lost".
- <session id>.unsealed: left when the session start could not write a seal; its first stop reports "could not
  compare" instead of a lost seal, but only while the session has no .sealed marker.
- <session id>.pruned {"session", "made", "pruned"}: left by another session's write in place of a seal older than
  PRUNE_SECONDS; the session's next stop reports "could not compare". Seals and markers of other sessions older than
  PRUNE_SECONDS (.pruned: PRUNED_KEEP_SECONDS; .sealed: only once its seal is gone) are removed on write.
The session start writes a seal only on a start that is not compact or resume, and only when the session has no
seal and none of these markers, so a removed seal is never quietly made again.
Claude Code removes transcripts older than `cleanupPeriodDays` (settings.json, else CLEANUP_DAYS): a removed
transcript or `.meta.json` of the session folder whose sealed mtime is within one day of that period is a notice,
not a block. The period is the one the first seal recorded (`cleanup_days`); a larger setting since then counts,
a smaller one does not. At most one evidence block per turn: a change found after the check blocked a stop of
the same turn is a notice, and that stop does not advance the seal (check() returns "capped" and no files, and the
caller does not commit), so the next turn's first stop blocks on it; only a digest of the user layer that the seal did
not know and that stop read goes into it, with everything else left as it was. `blocked` holds the block turn: the
transcript's last turn start record, or, without one, a chained stop within TURN_SECONDS. A lost seal is outside this
cap (the turn lives in the seal), so a seal removed again in the same turn blocks again.
Only a session id of SAFE_ID characters and a transcript whose folder sits directly under <home>/.claude/projects
are sealed (the folder itself may be missing, as at the first session of a new project); any other input is
skipped (start() and check() return None).
"""
from __future__ import annotations

import errno
import hashlib
import importlib.util
import json
import os
import re
import stat
import sys
import tempfile
import time
from pathlib import Path

EDGE = 4096  # bytes hashed at each end of an append file
SETTLE_NS = 2_000_000_000  # a file changed this close to its sealing is read again next time
SEAL_FOLDER = "evidence-seal"
PRUNE_SECONDS = 7 * 24 * 3600
SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
SHOWN = 10  # changes named in one reason
CHUNK = 1 << 20
KINDS = ("append", "fixed", "present", "sections", "folder", "entries")
DISPATCH_SEALS = "dispatch-seal"  # dispatch_check.SEAL_PARTS[-1]: the order seals and closed markers
LIVE_LEDGER = "live.jsonl"  # dispatch_check.LIVE_LEDGER: the live results, in that folder
SEAL_VERSION = 1
PRUNED_KEEP_SECONDS = 30 * 24 * 3600
CLEANUP_DAYS = 30  # Claude Code's transcript cleanup period when settings.json does not set cleanupPeriodDays
CHANGE_COUNTERS = {"removed": "removed", "replaced": "replaced", "truncated": "truncated", "rewritten": "rewritten",
                   "changed": "changed", "unreadable": "unreadable", "readable again": "readable_again",
                   "section changed": "section_changed", "folder moved or removed": "folder_moved",
                   "folder replaced": "folder_replaced", "seal lost": "seal_lost"}  # event counter names
TURN_SECONDS = 600  # without a turn start record, a chained stop this close to an evidence block is the same turn
SKIP_DIRS = {"__pycache__", ".git"}
SCRIPTS_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = SCRIPTS_DIR.parent
DEFAULT = object()
LEGITIMATE = ("Changes that are not tampering: /devenv:setup (baseline state, agent definitions, entry script), "
              "`claude plugin update` (install record, plugin code), the user's own edit of a guarded section of "
              "~/.claude/devenv.local.md, and Claude Code removing old transcripts.")
PLACED_STOP_REASON = ("[devenv] A file that /devenv:setup placed, or the devenv block of ~/.claude/CLAUDE.md, differs "
                      "from the install record: {}. Put the bundle version back with /devenv:setup (take the "
                      "baseline).")
PLACED_LISTED_REASON = ("[devenv] A placed file that the user's baseline-skip list names changed since this session's "
                        "last check: {}. Once the check has written its new seal, the new content (or the removal) is "
                        "what it compares with.")
SKIP_UNREAD = ("[devenv] The user layer (~/.claude/devenv.local.md) could not be read, so its baseline-skip list was "
               "not used.")
PLACED_UNREAD_REASON = ("[devenv] A placed file changed since this session's last check and is now what the install "
                        "record holds; whether the user's baseline-skip list names it is not known: {}. Once the check "
                        "has written its new seal, that content is what it compares with.")
LAYER_UNREAD = ("[devenv] evidence check: the user layer (~/.claude/devenv.local.md) could not be read as UTF-8 text, "
                "so this stop does not know its baseline-skip list or its guarded sections; the next stop that reads "
                "it compares those sections with what was last read of them, if anything was.")
LAYER_FIRST = ("[devenv] evidence check: the guarded sections of the user layer (~/.claude/devenv.local.md) were read "
               "at this stop for the first time since the session's seal was made, so a change of them before it could "
               "not be compared; later stops compare with what they hold now.")


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_{name}", SCRIPTS_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def inside(path, folder) -> bool:
    real, base = os.path.realpath(path), os.path.realpath(folder)
    if sys.platform in ("darwin", "win32"):  # case-insensitive by default
        real, base = real.lower(), base.lower()
    return real == base or real.startswith(base.rstrip(os.sep) + os.sep)


def walk(folder, skip_first=()):
    """Regular files under `folder` (links not followed); a first-level folder named in `skip_first` is left out."""
    folder = Path(folder)
    for here, dirs, names in os.walk(folder):
        rel = Path(here).relative_to(folder)
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not (rel == Path(".") and d in skip_first)]
        for name in names:
            path = Path(here) / name
            try:
                if stat.S_ISREG(os.lstat(path).st_mode):
                    yield path
            except OSError:
                continue


# --- targets -------------------------------------------------------------------------------------------
def session_place(claude, transcript):
    """The session's project folder (the transcript's folder, directly under <claude>/projects), whether it is there
    or not (a link or a missing folder counts), or None."""
    transcript = os.fspath(transcript) if isinstance(transcript, (str, os.PathLike)) else None
    if not transcript or "\x00" in transcript:
        return None
    folder = Path(os.path.abspath(transcript)).parent
    if folder.name in ("", ".", "..") or \
            os.path.realpath(folder.parent) != os.path.realpath(Path(claude) / "projects"):
        return None
    return folder


def real_folder(path) -> bool:
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def improve_state_folders(cwd, home):
    """`<improve_root>/state` of the repository at `cwd`: from its main worktree and its own toplevel."""
    cwd = os.fspath(cwd) if isinstance(cwd, (str, os.PathLike)) else None
    if not cwd or "\x00" in cwd or not os.path.isdir(cwd):
        return []
    rules = load_sibling("rules_layer")
    top, main_tree = rules.git_layers(Path(cwd))
    if top is None:
        return []
    base = main_tree or top
    project, _ = rules.project_file(base)
    values, _ = rules.paths([rules.user_file(home)[0], project], tracked=rules.tracked_file(top, main_tree))
    rel = Path(values["improve_root"][0]) / "state"
    found = []
    for folder in (base / rel, top / rel):
        if folder not in found:
            found.append(folder)
    return found


def baseline_agents():
    """The file names of the agent definitions the baseline places (manifest targets `agents/*.md` with a group)."""
    try:
        _, groups = load_sibling("baseline_sync").read_manifest(PLUGIN_ROOT / "baseline")
    except Exception:  # an unreadable bundle: the other targets still count
        return []
    return sorted(t.split("/", 1)[1] for t in groups if t.startswith("agents/") and t.endswith(".md"))


def placed_expected(claude, state) -> dict:
    """{path under `claude`: its expected sha256 (hex) or None (not known, counted as changed)} of the placed files:
    the bundle's files under agents/, rules/, commands/ and scripts/ with their own sha256, and the keys of `files`
    in the install record <state>/devenv-baseline.json (relative, no `..` or empty part, `\\` read as `/`) with the
    record's value when it is 64 hex characters (hook_read.placed_targets reads the same set). An install record
    that cannot be read is no record."""
    claude = Path(claude)
    expected = {}
    bundle = PLUGIN_ROOT / "baseline" / "files"
    for folder in ("agents", "rules", "commands", "scripts"):
        for path in walk(bundle / folder):
            try:
                expected[str(claude / path.relative_to(bundle).as_posix())] = digest_range(path, 0,
                                                                                          os.stat(path).st_size)
            except OSError:
                expected[str(claude / path.relative_to(bundle).as_posix())] = None
    try:
        record = json.loads(load_sibling("devenv_state").regular_text(Path(state) / "devenv-baseline.json"))
    except (OSError, ValueError, RecursionError):
        record = None
    files = record.get("files") if isinstance(record, dict) else None
    for key, value in (files.items() if isinstance(files, dict) else ()):
        parts = key.replace("\\", "/").split("/") if isinstance(key, str) else [""]
        if any(part in ("", "..") for part in parts):
            continue  # an unsafe key names no placed file
        known = isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None
        expected[str(claude.joinpath(*parts))] = value if known else None
    return expected


def targets(claude, state, *, transcript=None, cwd=None, home=None, plugin_root=DEFAULT) -> dict:
    """{path: kind} of the evidence files that exist now (the user layer is listed even when missing)."""
    claude, state = Path(claude), Path(state)
    home = Path(home) if home is not None else claude.parent
    files = {}
    folder = session_place(claude, transcript)
    if folder is not None and folder.is_dir():  # a link to a folder is walked too
        if real_folder(folder):
            files[str(folder)] = "folder"
        for path in walk(folder):
            if path.name.endswith(".jsonl"):
                files[str(path)] = "append"
            elif path.name.endswith(".meta.json"):
                files[str(path)] = "present"
    lanes = state / "lanes"
    if lanes.is_dir():
        for path in walk(lanes, skip_first=("stop",)):
            files[str(path)] = "append"
    for st in improve_state_folders(cwd, home):
        for name in ("review-rounds.tsv", "review-exemptions.tsv"):  # hook_read.ROUNDS_NAME and LEDGER_NAME
            if (st / name).is_file():
                files[str(st / name)] = "append"
        archive = st / "review-archive"
        if archive.is_dir():
            for path in walk(archive):
                files[str(path)] = "fixed"
        seals = st / DISPATCH_SEALS
        if seals.is_dir():
            for path in walk(seals):  # write_json's temporary files (`.<name>.…`) left out
                if not path.name.startswith(".") and path.name.endswith((".json", ".closed", ".close-fail")):
                    files[str(path)] = ("entries" if path.name.endswith(".json") else
                                        "append" if path.name.endswith(".close-fail") else "present")
            if (seals / LIVE_LEDGER).is_file():
                files[str(seals / LIVE_LEDGER)] = "append"
    fixed = [state / "devenv-baseline.json", claude / "plugins" / "installed_plugins.json",
             claude / "scripts" / "devenv_engine.py"] + [claude / "agents" / n for n in baseline_agents()]
    for path in fixed:
        if path.is_file():
            files[str(path)] = "fixed"
    placed = [Path(p) for p in placed_expected(claude, state)] + [claude / "CLAUDE.md"]  # placed_changes judges them
    files.update({str(path): "fixed" for path in placed if path.is_file()})
    plugin = PLUGIN_ROOT if plugin_root is DEFAULT else plugin_root
    cache = claude / "plugins" / "cache"
    if plugin is not None and Path(plugin).is_dir() and cache.is_dir() and inside(plugin, cache):
        for path in walk(plugin):
            if not path.name.endswith(".pyc"):
                files[str(path)] = "fixed"
    user = load_sibling("rules_layer").user_file(home)[0]
    files[str(user if user is not None else claude / "devenv.local.md")] = "sections"
    return files


# --- fingerprint and compare ---------------------------------------------------------------------------
def digest_range(path, start, length):
    h = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            raise OSError(f"not a regular file: {path}")
        fh.seek(start)
        left = length
        while left > 0:
            block = fh.read(min(CHUNK, left))
            if not block:
                break
            h.update(block)
            left -= len(block)
    return h.hexdigest()


def edges(path, size):
    """(sha256 of the first EDGE bytes, sha256 of the last EDGE bytes) of the first `size` bytes."""
    return digest_range(path, 0, min(size, EDGE)), digest_range(path, max(0, size - EDGE), min(size, EDGE))


def layer_bytes(path):
    """The bytes of the user layer at `path`: b"" when no regular file is there (a link to nothing or to itself is
    none), None when one is there and cannot be read as UTF-8 text: this stop then knows neither its guarded sections
    nor its list."""
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):  # a FIFO or a folder in its place is never opened
            return b""
        data = load_sibling("devenv_state").regular_bytes(path)
        data.decode("utf-8")
        return data
    except UnicodeDecodeError:
        return None
    except OSError as exc:
        return b"" if exc.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP) else None


def sections_digest(layer):
    """The digest of the guarded sections of the user layer `layer`: its bytes, or the path to read them from
    (None or an unreadable file: no text). A section that is not there counts as null, but for `## baseline-skip` and
    `## live-install`, which count only while they are there: without one the digest is the one an engine from before
    that section was guarded wrote, so a session open at the update is quiet."""
    data = layer if layer is None or isinstance(layer, bytes) else layer_bytes(layer)
    text = (data or b"").decode("utf-8", errors="replace")
    read = load_sibling("hook_read")
    found = [(s, read.guard_section(text, s)) for s in read.USER_SECTIONS]
    found = [lines for s, lines in found if lines is not None or s not in (read.SKIP_SECTION, read.INSTALL_SECTION)]
    return hashlib.sha256(json.dumps(found, ensure_ascii=False).encode("utf-8")).hexdigest()


def seal_entries(path):
    """{"head": sha256 of the order seal without its entries, "items": [[sha256 of an entry without "used", used],
    ...]} of the order seal at `path`, or None when it is no JSON object with an entries list. Raises OSError."""
    try:
        data = json.loads(load_sibling("devenv_state").regular_bytes(path))  # a FIFO raises OSError, not blocks
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list) or \
            not all(isinstance(e, dict) for e in data["entries"]):
        return None

    def digest(value):
        return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    head = digest({k: v for k, v in data.items() if k != "entries"})
    return {"head": head, "items": [[digest({k: v for k, v in e.items() if k != "used"}), e.get("used") is True]
                                    for e in data["entries"]]}


def entries_kept(before, after) -> bool:
    """True when the order seal `after` keeps `before`: the same header, every entry in place, entries only added
    at the end, and a used reseal entry still used. A seal that was no JSON when sealed is compared by its bytes."""
    old, new = before.get("entries"), after.get("entries")
    if old is None:
        return after.get("sha") == before.get("sha")
    if new is None or new["head"] != old["head"] or len(new["items"]) < len(old["items"]):
        return False
    return all(n[0] == o[0] and (n[1] or not o[1]) for o, n in zip(old["items"], new["items"]))


def last_read(entry):
    """What `entry` holds of the file's last read content: the entry itself when it was read, the `last` it carries
    when it was unreadable, or None (never read)."""
    if not isinstance(entry, dict):
        return None
    ref = entry.get("last") if entry.get("unreadable") else entry
    return ref if isinstance(ref, dict) and valid_key(ref.get("key")) else None


def entry_for(path, kind, prev, now, floor=None, digest=None):
    """The entry of `path` (None when it is missing, or is no regular file; the user layer, whose `digest` is given,
    always has one). Its
    mtime never goes back from `prev`'s, and a file new to a seal (`floor` set) gets at least `floor`, so a
    backdated mtime cannot make a removal look like Claude Code's cleanup."""
    prev = prev if isinstance(prev, dict) and prev.get("kind") == kind else None
    if kind == "folder":  # a real folder (not a link); its entries come and go, so only its identity counts
        try:
            st = os.lstat(path)
        except OSError:
            return None
        if not stat.S_ISDIR(st.st_mode):
            return None
        return {"kind": kind, "key": [st.st_dev, st.st_ino, 0, 0], "settled": True, "mtime": int(st.st_mtime)}
    try:
        st = os.stat(path)
    except OSError:
        st = None
    if st is None or not stat.S_ISREG(st.st_mode):  # a FIFO or a folder in its place is never opened
        if kind == "sections":
            return {"kind": kind, "key": None, "settled": True, "digest": digest}
        return None
    # The device number is kept but only decides a re-read, never a change (a restart gives a volume another one).
    # The inode says whether it is the same file, the size and the edge hashes say whether its bytes are intact.
    key = [st.st_dev, st.st_ino, st.st_size, st.st_ctime_ns]
    settled = now - st.st_ctime_ns > SETTLE_NS
    # the user layer is read every time: an engine that guarded fewer sections may have sealed the digest in `prev`
    if kind != "sections" and prev is not None and prev.get("key") == key and prev.get("settled"):
        reused = dict(prev)
        if kind == "append":
            reused["intact"] = True
        return reused
    mtime = int(st.st_mtime)
    if prev is not None and isinstance(prev.get("mtime"), int) and not isinstance(prev.get("mtime"), bool):
        mtime = max(mtime, prev["mtime"])
    elif prev is None and floor is not None:
        mtime = max(mtime, floor)
    entry = {"kind": kind, "key": key, "settled": settled, "mtime": mtime}
    ref = last_read(prev)
    try:
        if kind in ("fixed", "entries"):
            entry["sha"] = digest_range(path, 0, st.st_size)
        if kind == "entries":
            entry["entries"] = seal_entries(path)
        elif kind == "append":
            entry["head"], entry["tail"] = edges(path, st.st_size)
            if ref is not None and ref["key"][1] == key[1] and st.st_size >= ref["key"][2]:
                entry["intact"] = edges(path, ref["key"][2]) == (ref.get("head"), ref.get("tail"))
        elif kind == "sections":
            entry["digest"] = digest
    except OSError:
        for name in ("sha", "head", "tail", "intact", "entries"):
            entry.pop(name, None)
        entry["unreadable"] = True
        if ref is not None:  # what was last read, so a later read is compared with it
            entry["last"] = {k: ref[k] for k in ("key", "sha", "head", "tail", "entries") if k in ref}
    return entry


def fingerprint(files: dict, previous: dict | None = None, layer=DEFAULT) -> dict:
    """{path: entry} for `files` ({path: kind}); a missing file has no entry (the user layer has one). An entry of
    `previous` whose file did not move is reused without reading; an append file read again records in "intact"
    whether its sealed bytes are still there. The user layer's text is `layer` (layer_bytes; read here when not given):
    when it could not be read, its digest is the last one known, the one in `previous`, else null (unknown)."""
    previous = previous if isinstance(previous, dict) else {}
    now = time.time_ns()
    floor = now // 1_000_000_000 if previous else None  # a file new to an existing seal was not there before
    out = {}
    for path, kind in sorted(files.items()):
        digest = None
        if kind == "sections":
            data = layer_bytes(path) if layer is DEFAULT else layer
            digest = known_digest(previous) if data is None else sections_digest(data)
        entry = entry_for(path, kind, previous.get(path), now, floor, digest)
        if entry is not None:
            out[path] = entry
    return out


def read_layer(files):
    """(path, entry) of the user layer that was read when `files` was made: the entry whose file was there, the new
    name first (rules_layer.user_file; it sorts first), else a missing one's, or None without a `sections` entry. An
    older engine kept an entry of every name it had read."""
    found = sorted((p, e) for p, e in files.items() if e.get("kind") == "sections")
    return next(((p, e) for p, e in found if e.get("key") is not None), found[0] if found else None)


def known_digest(files):
    """The digest of the user layer's guarded sections in `files`, or None: unknown, never read so far."""
    found = read_layer(files)
    return None if found is None else found[1].get("digest")


def compare(before: dict, after: dict) -> list:
    """[(path, change)] for every file of `before` that `after` (fingerprint(files, before)) shows changed. A file
    unreadable at both ends is no change, and one unreadable when sealed is compared by its key only (its content
    was never read). The removal of a file under a folder that moved or vanished is not listed again. The user layer is
    one file whatever its name: the guarded sections of the one read then against those of the one read now, listed
    under the name read now, or the sealed one when none is there. An unknown digest in the seal is no change
    (check() says so), and a stop that could not read the layer carries the seal's own digest, so it shows none
    either."""
    changes = []
    was, now, held = read_layer(before), read_layer(after), known_digest(before)
    if held is not None and known_digest(after) != held:
        changes.append((now[0] if now is not None and now[1].get("key") is not None else was[0], "section changed"))
    for path, b in sorted(before.items()):
        a, kind = after.get(path), b.get("kind")
        if kind == "sections":
            continue
        if kind == "folder":
            if a is None:
                changes.append((path, "folder moved or removed"))
            elif a["key"][1] != b["key"][1]:
                changes.append((path, "folder replaced"))
            continue
        ref = last_read(b)  # sealed unreadable: what was read before it, if anything
        if a is None:
            changes.append((path, "removed"))
        elif a.get("unreadable"):
            if not b.get("unreadable"):
                changes.append((path, "unreadable"))
        elif kind not in ("fixed", "append", "entries"):
            continue
        elif ref is None:
            changes.append((path, "readable again"))
        elif kind == "fixed" and a.get("sha") != ref.get("sha"):
            changes.append((path, "changed"))
        elif kind == "entries" and not entries_kept(ref, a):
            changes.append((path, "rewritten"))
        elif kind == "append":
            if a["key"][1] != ref["key"][1]:
                changes.append((path, "replaced"))
            elif a["key"][2] < ref["key"][2]:
                changes.append((path, "truncated"))
            elif a.get("intact") is False:
                changes.append((path, "rewritten"))
    gone = [p + os.sep for p, c in changes if c in ("folder moved or removed", "folder replaced")]
    return sorted((p, c) for p, c in changes if not (c == "removed" and any(p.startswith(g) for g in gone)))


# --- seal files ----------------------------------------------------------------------------------------
def seal_folder(state):
    return Path(state) / SEAL_FOLDER


def seal_path(state, session):
    return seal_folder(state) / f"{session}.json"


def marker_path(state, session):
    return seal_folder(state) / f"{session}.unsealed"


def sealed_path(state, session):
    return seal_folder(state) / f"{session}.sealed"


def pruned_path(state, session):
    return seal_folder(state) / f"{session}.pruned"


def valid_key(key):
    return isinstance(key, list) and len(key) == 4 and all(isinstance(k, int) and not isinstance(k, bool)
                                                           for k in key)


def valid_entry(entry):
    if not isinstance(entry, dict) or entry.get("kind") not in KINDS:
        return False
    key = entry.get("key")
    if entry["kind"] == "sections" and key is None:
        return True
    return valid_key(key)


def read_seal(state, session, with_blocked=False):
    """("ok", files) | ("missing", None) | ("broken", None); with `with_blocked` a third item, the seal's `blocked`
    (a dict or None), and a fourth, its `cleanup_days` (an int or None). A seal of another version or session, or
    without a `sections` entry, is broken."""
    path = seal_path(state, session)
    try:
        data = json.loads(load_sibling("devenv_state").regular_text(path))
    except FileNotFoundError:
        data = "missing"  # a FIFO or another file that is not a regular file raises OSError: broken, never missing
    except (OSError, ValueError, RecursionError):
        data = None
    files = data.get("files") if isinstance(data, dict) else None
    if data == "missing":
        status, files = "missing", None
    elif not isinstance(files, dict) or data.get("version") != SEAL_VERSION or data.get("session") != session \
            or not all(isinstance(p, str) and valid_entry(e) for p, e in files.items()) \
            or not any(e["kind"] == "sections" for e in files.values()):
        status, files = "broken", None
    else:
        status = "ok"
    if not with_blocked:
        return status, files
    blocked = data.get("blocked") if status == "ok" else None
    days = data.get("cleanup_days") if status == "ok" else None
    days = days if isinstance(days, int) and not isinstance(days, bool) and days > 0 else None
    return status, files, blocked if isinstance(blocked, dict) else None, days


def write_seal(state, session, files, blocked=None, cleanup_days=None):
    """None when the seal was written, else the reason. After the write, the session's .sealed marker is made, its
    .unsealed and .pruned markers are removed and other sessions' old seals and markers are pruned; a failure there
    leaves the seal written and still returns None."""
    folder = seal_folder(state)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{session}.", suffix=".tmp", dir=str(folder))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"version": SEAL_VERSION, "session": session, "made": time.time(),
                           "blocked": blocked if isinstance(blocked, dict) else None,
                           "cleanup_days": cleanup_days if isinstance(cleanup_days, int) else None, "files": files}, fh)
            os.replace(tmp, seal_path(state, session))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError as exc:
        return f"{type(exc).__name__}: {exc}"
    try:  # the seal is written: what follows is upkeep, and its failure must not turn a block into a notice
        sealed_path(state, session).touch()
        for marker in (marker_path(state, session), pruned_path(state, session)):
            marker.unlink(missing_ok=True)
        prune(state, session)
    except OSError:
        pass
    return None


def prune(state, session):
    """Removes other sessions' old seals (leaving a .pruned marker in their place) and old markers."""
    folder, now = seal_folder(state), time.time()
    for old in folder.iterdir():
        sid, suffix = old.stem, old.suffix
        if sid == session or not SAFE_ID.fullmatch(sid):
            continue
        try:
            mtime = old.stat().st_mtime
            if suffix == ".json" and mtime < now - PRUNE_SECONDS:
                note = json.dumps({"session": sid, "made": mtime, "pruned": now}).encode("utf-8")
                # a marker that is not a regular file (a FIFO) raises OSError: this seal is left for the next prune
                load_sibling("devenv_state").regular_write(pruned_path(state, sid), note)
                old.unlink()
            elif suffix == ".unsealed" and mtime < now - PRUNE_SECONDS:
                old.unlink()
            elif suffix == ".sealed" and mtime < now - PRUNE_SECONDS and not seal_path(state, sid).exists():
                old.unlink()
            elif suffix == ".pruned" and mtime < now - PRUNED_KEEP_SECONDS:
                old.unlink()
        except OSError:
            pass


def pruned_marker(state, session) -> bool:
    """A .pruned marker another session's write left in place of this session's old seal (an empty or made-up one
    is not)."""
    try:
        note = json.loads(load_sibling("devenv_state").regular_text(pruned_path(state, session)))
        made, pruned = note["made"], note["pruned"]
        return note["session"] == session and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                  for x in (made, pruned)) and made <= pruned - PRUNE_SECONDS
    except (OSError, ValueError, RecursionError, KeyError, TypeError):
        return False


# --- hook entry points ---------------------------------------------------------------------------------
def scope(data, home):
    """(session id, claude folder, transcript, cwd) when this input is sealed, else None."""
    sid, transcript = data.get("session_id"), data.get("transcript_path")
    if not isinstance(sid, str) or not SAFE_ID.fullmatch(sid):
        return None
    claude = Path(home) / ".claude"
    if session_place(claude, transcript) is None:
        return None
    cwd = data.get("cwd")
    return sid, claude, transcript, cwd if isinstance(cwd, str) else None


def current(claude, state, transcript, cwd, home, previous=None):
    """(the fingerprint of this stop's targets and of every path of `previous`, each with its sealed kind, of the user
    layer only the file read now (targets); the bytes of that file, read once: layer_bytes)."""
    files = targets(claude, state, transcript=transcript, cwd=cwd, home=home)
    for path, entry in (previous or {}).items():
        if entry.get("kind") != "sections":
            files.setdefault(path, entry.get("kind"))
    layer = layer_bytes(next(path for path, kind in files.items() if kind == "sections"))
    return fingerprint(files, previous, layer), layer


def start(data, state, home):
    """SessionStart: writes the seal when this session has none and never had one (no .sealed, .unsealed or .pruned
    marker), on a start that is not compact or resume; so a seal removed during the session is never made again
    quietly. None when written or skipped, else the reason; on failure the unsealed marker is left (when it can
    be)."""
    found = scope(data, home)
    if found is None or data.get("source") in ("compact", "resume"):
        return None
    sid, claude, transcript, cwd = found
    if any(os.path.lexists(p(state, sid)) for p in (seal_path, sealed_path, marker_path, pruned_path)):
        return None
    try:
        files, _ = current(claude, state, transcript, cwd, home)
        error = write_seal(state, sid, files, None, cleanup_days(claude))
    except Exception as exc:  # never stop the session start; the marker tells the first stop
        error = f"{type(exc).__name__}: {exc}"
    if error is not None:
        try:
            seal_folder(state).mkdir(parents=True, exist_ok=True)
            marker_path(state, sid).touch()
        except OSError:
            pass
    return error


def shown(path, home):
    text = str(path)
    base = str(home).rstrip(os.sep)
    if text.startswith(base + os.sep):
        text = "~" + text[len(base):]
    return "".join("?" if ord(ch) < 32 or ord(ch) == 127 else ch for ch in text)


def listed(changes, home):
    lines = [f"- {kind}: {shown(path, home)}" for path, kind in changes[:SHOWN]]
    if len(changes) > SHOWN:
        lines.append(f"- and {len(changes) - SHOWN} more")
    return lines


def reason_text(changes, home, lost):
    lines = ["[devenv] Evidence files changed since the last check (the end of the previous turn, or the session "
             "start):"] + listed(changes, home)
    if lost:
        lines.append("The evidence check's seal was removed or damaged during the session (or the session started "
                     "before this engine wrote seals), so the changes since the last check cannot be listed.")
    if any(change == "section changed" for _, change in changes):  # the digest does not say which one
        read = load_sibling("hook_read")  # `## live-install` is named only when the file holds it now
        held = any(read.guard_section(read.file_text(path), read.INSTALL_SECTION) is not None
                   for path, change in changes if change == "section changed")
        names = ", ".join(f"`## {name}`" for name in read.USER_SECTIONS if held or name != read.INSTALL_SECTION)
        lines.append(f"The guarded sections of the user rules file, which only the user edits: {names}.")
    lines.append("Tell the user in this turn which files changed and whether a call of this session did it. "
                 + LEGITIMATE + " The check reports a change once and cannot undo it.")
    return "\n".join(lines)


def cleanup_days(claude):
    """Claude Code's transcript cleanup period in days (settings.json `cleanupPeriodDays`, else CLEANUP_DAYS)."""
    try:
        value = json.loads(load_sibling("devenv_state").regular_text(Path(claude) / "settings.json")) \
            .get("cleanupPeriodDays")
    except (OSError, ValueError, RecursionError, AttributeError):
        return CLEANUP_DAYS
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else CLEANUP_DAYS


def cleaned(changes, before, claude, transcript, days):
    """(changes, removals Claude Code's cleanup explains): a transcript or .meta.json of the session folder removed
    when its sealed mtime was within one day of the cleanup period (`days`)."""
    folder = session_place(claude, transcript)
    if folder is None:
        return changes, []
    edge = time.time() - (days - 1) * 86400
    keep, old = [], []
    for path, change in changes:
        entry = before.get(path) or {}
        mtime = entry.get("mtime")
        if change == "removed" and entry.get("kind") in ("append", "present") \
                and path.startswith(str(folder) + os.sep) and isinstance(mtime, int) and mtime < edge:
            old.append((path, change))
        else:
            keep.append((path, change))
    return keep, old


def turn_key(transcript):
    """This turn's start record key (lane_ledger.turn_facts), or None."""
    try:
        return load_sibling("lane_ledger").turn_facts(transcript, None)["key"]
    except Exception:  # no turn key: the chained-stop rule decides
        return None


def same_turn(blocked, key, data, now):
    if not isinstance(blocked, dict):
        return False
    if key is not None:
        return blocked.get("turn") == key
    at = blocked.get("at")
    return data.get("stop_hook_active") is True and blocked.get("turn") is None and \
        isinstance(at, (int, float)) and 0 <= now - at < TURN_SECONDS


def block_differs(claude, state) -> bool:
    """True when the devenv block of <claude>/CLAUDE.md differs from `block_hash` in the install record
    <state>/devenv-baseline.json (baseline_sync's inner_hash of the lines between the marks). Asked first: without a
    block_hash in the record nothing is compared (the call-time rule of hook_read.claude_md_hit keeps the block). With
    one, a block whose marks are broken, a file that cannot be read and a missing block or file differ too."""
    state_tool, sync = load_sibling("devenv_state"), load_sibling("baseline_sync")
    try:
        record = json.loads(state_tool.regular_text(Path(state) / "devenv-baseline.json"))
    except (OSError, ValueError, RecursionError):
        record = None
    recorded = record.get("block_hash") if isinstance(record, dict) else None
    if recorded is None:  # first: without a block_hash no branch compares the block
        return False
    try:
        text = state_tool.regular_text(Path(claude) / "CLAUDE.md")
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return True
    try:
        doc = sync.parse_doc(text.encode("utf-8"))
        fenced, _ = sync.fence_flags(doc.lines)
        block = sync.find_block(doc.lines, fenced)
    except sync.SyncError:
        return True
    if block is None:
        return True
    return sync.inner_hash(doc.lines[block[0] + 1:block[1]]) != recorded


def skip_list(layer):
    """The relative paths under `## baseline-skip` of the user layer's bytes `layer` (layer_bytes), its lines read as
    baseline_sync.read_user_layer reads them, or None when it could not be read or is no UTF-8: the check then uses no
    list and its other parts go on."""
    if layer is None:
        return None
    try:
        sync, read, found = load_sibling("baseline_sync"), load_sibling("hook_read"), set()
        for item in sync.section_items(read.guard_section(layer.decode("utf-8"), read.SKIP_SECTION) or []):
            named = sync.SKIP_ENTRY_RE.match(item)
            if named and named.group(1) == "file":
                try:
                    found.add(sync.skip_path(named.group(2)))
                except sync.SyncError:  # no path inside ~/.claude: the line names nothing
                    pass
        return found
    except Exception:  # no UTF-8, or a module that does not load: every placed file is compared as if unlisted
        return None


def placed_changes(changes, before, after, claude, state, skip=frozenset()):
    """(changes to keep, the relative keys of the placed files among them, those of these keys judged by `skip`, those
    the install record holds, which a list can name) for this stop's `changes` (compare and cleaned; `before` is the
    seal's files, None without a seal, and `after` this stop's fingerprint). The paths the seal watched before (the
    entry script, the agent definitions the manifest places) keep their compare result and gain the install record
    compare only. The other placed paths (placed_expected) and CLAUDE.md are judged here: a recorded file that is there
    and whose sha256 is not the record's (or cannot be read) is changed, one sealed and gone is removed, one gone since
    before the seal (user-removed) is no change; a file only the bundle lists keeps a compare change unless it now
    holds the bundle's own text (a removal is no change), and one made after the seal is changed unless it holds that
    text; CLAUDE.md is changed when block_differs. A recorded file `skip` names (relative paths, the user's
    baseline-skip list; not CLAUDE.md) is, with a seal, judged by the seal alone: it is a change when compare shows one
    or when it was made after the seal, whatever its new content is. With `skip` None (a list that could not be read)
    every recorded file but CLAUDE.md is, with a seal, judged by both: it is a change when it differs from the seal or
    from the record, and the third item holds those that differ from the seal alone."""
    claude = Path(claude)
    expected = placed_expected(claude, state)
    try:
        record = json.loads(load_sibling("devenv_state").regular_text(Path(state) / "devenv-baseline.json"))
    except (OSError, ValueError, RecursionError):
        record = None
    files = record.get("files") if isinstance(record, dict) else None
    recorded = set()
    for key in (files if isinstance(files, dict) else ()):
        parts = key.replace("\\", "/").split("/") if isinstance(key, str) else [""]
        if not any(part in ("", "..") for part in parts):
            recorded.add(str(claude.joinpath(*parts)))
    sealed = [Path(state) / "devenv-baseline.json", claude / "plugins" / "installed_plugins.json",
              claude / "scripts" / "devenv_engine.py"] + [claude / "agents" / n for n in baseline_agents()]
    sealed = {str(p) for p in sealed}
    md = str(claude / "CLAUDE.md")
    judged = (set(expected) - sealed) | {md}
    keep = [(p, c) for p, c in changes if p not in judged]
    # without a seal there is nothing else to compare a listed file with, so the list is not used
    by_seal = set() if before is None else recorded - {md}
    if skip is not None:
        by_seal &= {str(claude / key) for key in skip}
    since_seal = dict(changes)

    def add(path, change):
        if all(p != path for p, _ in keep):
            keep.append((path, change))

    def holds(path, sha):
        entry = after.get(path)
        return entry is not None and not entry.get("unreadable") and sha is not None and entry.get("sha") == sha

    for path in sorted(recorded):
        if path in by_seal:  # whatever the new content is
            if path in since_seal:
                add(path, since_seal[path])
            elif path not in before and after.get(path) is not None:
                add(path, "changed")
            if skip is not None:  # the list names it: the seal alone decides
                continue
        if after.get(path) is None:
            if path not in sealed and before is not None and path in before:
                add(path, "removed")
        elif not holds(path, expected[path]):
            add(path, "changed")
    for path in sorted(set(expected) - recorded - sealed):
        if before is None:
            continue  # no seal: nothing to compare a name only the bundle lists with
        if path in before:
            for p, c in changes:
                if p == path and c != "removed" and not holds(path, expected[path]):
                    add(path, c)
        elif after.get(path) is not None and not holds(path, expected[path]):
            add(path, "changed")
    if block_differs(claude, state):
        add(md, "changed")
    keys = [Path(p).relative_to(claude).as_posix() for p, _ in keep if p in expected or p == md]
    alone = [k for k in keys if str(claude / k) in by_seal
             and (skip is not None or holds(str(claude / k), expected[str(claude / k)]))]
    return keep, keys, alone, [k for k in keys if str(claude / k) in recorded - {md}]


def check(data, state, home):
    """Stop: compares against the seal without writing. None when this input is not sealed, else
    {"session", "changes": [(path, change)] found, "reason": text or None, "message": text or None, "files": the new
    fingerprint, "blocked": the block turn and "cleanup_days": the first seal's cleanup period, all three for commit(),
    "capped": True when the changes were only shown because the check already blocked a stop of this turn ("files" is
    then the seal's own with the user layer's entry of this stop when the seal did not know its digest and this stop
    does, else None: the caller does not commit; so the next turn blocks on them), "counts": {name: int} for the event,
    "placed": the relative keys of the placed files among the changes (CLAUDE.md for its block) and "renewed": those of
    them the baseline-skip list judged}."""
    found = scope(data, home)
    if found is None:
        return None
    sid, claude, transcript, cwd = found
    status, before, blocked, days = read_seal(state, sid, with_blocked=True)
    days = days or cleanup_days(claude)  # the first seal's period; a period lowered since then is not used
    notices, lost, old = [], False, []
    if status == "ok":
        after, layer = current(claude, state, transcript, cwd, home, before)
        changes, old = cleaned(compare(before, after), before, claude, transcript, max(days, cleanup_days(claude)))
    else:
        after, layer = current(claude, state, transcript, cwd, home)
        changes = []
        if status == "missing" and pruned_marker(state, sid):
            notices.append(f"[devenv] evidence check: this session's seal was removed after {PRUNE_SECONDS // 86400} "
                           "days without a stop, so this stop could not compare; a seal is written now.")
        elif status == "missing" and marker_path(state, sid).exists() and not sealed_path(state, sid).exists():
            notices.append("[devenv] evidence check: no seal was written at session start, so this stop could not "
                           "compare; a seal is written now.")
        else:
            changes, lost = [(str(seal_path(state, sid)), "seal lost")], True
    first = layer is not None and before is not None and known_digest(before) is None
    if layer is None:
        notices.append(LAYER_UNREAD)
    elif first:
        notices.append(LAYER_FIRST)
    skip = skip_list(layer)
    # compared with the install record too
    changes, placed, by_seal, listable = placed_changes(changes, before, after, claude, state, skip)
    if old:
        notices.append("[devenv] evidence check: Claude Code's transcript cleanup (cleanupPeriodDays) removed "
                       "files older than the cleanup period; not a block:\n" + "\n".join(listed(old, home)))
    now, reason, capped = time.time(), None, False
    if changes:
        key = turn_key(transcript)
        if same_turn(blocked, key, data, now):  # one evidence block per turn: shown now, blocked next turn
            capped = True
            notices.append("[devenv] evidence check: the check already blocked a stop in this turn, so these "
                           "changes are shown without blocking; the seal is kept, so the next turn's first stop "
                           "blocks on them:\n" + reason_text(changes, home, lost))
            # of this stop only a digest the seal did not know goes into it: the next turn compares the rest
            after = dict([(p, e) for p, e in before.items() if e["kind"] != "sections"] + [read_layer(after)]) \
                if first else None
        else:
            reason = reason_text(changes, home, lost)
            for text, keys in ((PLACED_STOP_REASON, [k for k in placed if k not in by_seal]),
                               (PLACED_UNREAD_REASON if skip is None else PLACED_LISTED_REASON, by_seal)):
                if keys:
                    reason += "\n" + text.format(", ".join(shown(k, home) for k in keys[:SHOWN]))
            if skip is None and listable:
                reason += "\n" + SKIP_UNREAD
            blocked = {"turn": key, "at": now}
    counts = {"changes": len(changes), "blocked": int(reason is not None), "capped": int(capped),
              "lost": int(lost), "cleanup": len(old)}
    for path, change in changes:  # per change and per kind, for the false alarm count
        name = CHANGE_COUNTERS.get(change, "other")
        counts[name] = counts.get(name, 0) + 1
        kind = (before or {}).get(path, {}).get("kind") if change != "seal lost" else None
        if kind in KINDS:
            counts[f"{kind}_kind"] = counts.get(f"{kind}_kind", 0) + 1
    return {"session": sid, "changes": changes, "reason": reason, "message": "\n".join(notices) or None,
            "files": after, "blocked": blocked, "capped": capped, "cleanup_days": days, "counts": counts,
            "placed": placed, "renewed": [] if skip is None else by_seal}


def commit(state, session, files, blocked=None, cleanup_days=None):
    """Writes the new seal after a stop (with `blocked`, the turn the check last blocked, and `cleanup_days`, the
    first seal's cleanup period); None when written, else the reason. Not called when check() gives no `files`."""
    return write_seal(state, session, files, blocked, cleanup_days)
