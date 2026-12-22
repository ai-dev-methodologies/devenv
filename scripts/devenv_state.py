#!/usr/bin/env python3
"""Lean mode and developer mode state files for devenv.

Files (in the state folder, default `~/.claude/state/`):
  lean-mode.json   {"on", "since", "project", "projects": {key: {"on", "since"}},
                    "sessions": {session id: {"on", "since", "project"}}}
  devenv-dev.json  {"on", "since"}

`on`, `since` and `project` at the top level mirror the last value written, so a reader that knows only
those three keys keeps working (the resume script's `lean-mode:` line reads lean_status). A file without
`projects`, `sessions` and `session` is the older format: only the top-level keys are read, and the first
write moves its `on` entry into `projects`. An older single `session` slot ({"id", "on", "since",
"project"}) is read as a one-entry `sessions` map and moved into `sessions` on the next write.

Lean is set and judged per project key (`git_project`, the same key the resume script prints): the main
worktree of a linked worktree, else the git toplevel, else the cwd. `lean_set` stores the key of its cwd.
A stored path counts for a query when it is the query's project key or a folder inside it (or inside a
linked worktree's own toplevel, where older files stored the cwd); a folder above the key is another
project. Resolution for (cwd, session id): the `sessions` entry of that id when its project
counts; else the `projects` entry of the key itself; else any counting entry that is on, then any
counting entry that is off and belongs to this project (`same_project`; older format: the top-level `project` is the
only entry, read only when it is on); else on (scope `default`). Lean mode is on by default: only an `on: false`
entry, which `/devenv:lean-off` writes, turns it off. Paths are compared in
`path_key` form; a path with a `..` part never matches. A file that cannot be read or does not have this
shape is `unknown`, never silently off; the enforcing hooks judge `unknown` as on.

Strict reading (`strict=True`, used by the enforcing hooks and by `lean_set`'s answer): an entry counts only
when it is the key itself or an existing folder whose own project key is the key (`same_project`). A
session opened in a folder above a project (a home folder, `/`, an outer repository) therefore does not follow that
project's entry (it gets the default, on);
an older file's subfolder cwd counts while that folder exists and is inside the same project. The resume
script's line keeps the inside-counts reading above.

The state folder can be replaced only with `root=` / `--root` (tests and replay). No environment variable
changes it, so a leaked variable cannot point a hook at an empty state.

CLI (prints one JSON line; exit 0, 2 usage error, 3 state file unknown, 1 write failure):
  devenv_state.py lean on|off|status [--session ID] [--cwd PATH] [--root DIR]
  devenv_state.py dev on|off|status [--root DIR]
"""
from __future__ import annotations

import argparse
import errno
import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

LEAN_NAME = "lean-mode.json"
DEV_NAME = "devenv-dev.json"
DRIVE_RE = re.compile(r"^(?:/mnt)?/([A-Za-z])(?=/|$)")  # /c/... and /mnt/c/... -> c:/...
SINCE_RE = re.compile(
    r"[0-9]{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12][0-9]|3[01])T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
    r"(?:\.[0-9]{1,6})?(?:Z|\+00:00)")
EXIT_WRITE, EXIT_USAGE, EXIT_UNKNOWN = 1, 2, 3
# Session entries are never removed by the session that ends, so they pile up. Deliberate shortcut: keep the
# latest MAX_SESSIONS by `since` on each write; a busy machine with more parallel sessions than this loses the
# oldest one's lean mode (raise the cap, or prune by the transcript's existence, if that is ever reported).
MAX_SESSIONS = 32


class StateError(Exception):
    """The state file exists but cannot be read or does not have the expected shape."""


def default_root() -> Path:
    return Path.home() / ".claude" / "state"


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def path_key(text: str) -> str:
    """Comparable form of a path (same rule as check_handoff.path_key): `/` separators, no trailing slash,
    Windows forms lower-cased as `c:/...`."""
    s = text.strip().replace("\\", "/")
    s = DRIVE_RE.sub(lambda m: f"{m.group(1)}:", s, count=1)
    if len(s) > 1:
        s = s.rstrip("/") or "/"
    if re.match(r"^[A-Za-z]:(?:/|$)", s):
        s = s.lower()
    return s


def usable_key(path) -> str | None:
    """`path_key` of an absolute path without `..` parts, else None."""
    if not isinstance(path, str) or not path.strip():
        return None
    try:
        key = path_key(str(Path(path).expanduser()))
    except (RuntimeError, ValueError):
        return None
    if ".." in key.split("/"):
        return None
    if not (key.startswith("/") or re.match(r"^[a-z]:(?:/|$)", key)):
        return None
    return key


def contains(outer: str, inner: str) -> bool:
    """True when `inner` is `outer` or a folder inside it (both in `usable_key` form)."""
    if outer == inner:
        return True
    return inner.startswith(outer if outer.endswith("/") else outer + "/")


# The fixed handoff folder of a project: <main worktree>/.devenv-handoff/ with sessions/ (the handoff files),
# history.md (the history file) and results/ (durable copies of live results). Git must ignore it (handoff_place).
# Not under .claude/: Claude Code asks before every Write there, so a handoff written in an unattended turn would stop.
PLACE_PARTS = (".devenv-handoff",)
PLACE_PROBES = ("sessions/probe-session.tmp", "history.md", "results/probe.md")
PLACE_REASONS = ("not a git repository", "main worktree not found", "unsafe link", "tracked files", "not ignored", "git check failed", "not the fixed place")
PLACE_SESSIONS = "sessions"
PLACE_HISTORY = "history.md"
PLACE_RESULTS = "results"


def place_path(project: str) -> Path:
    """The fixed handoff folder of a project key (no git call)."""
    return Path(project).joinpath(*PLACE_PARTS)


def git_project(cwd, timeout=None) -> dict:
    """{"toplevel": str|None, "linked": bool, "project": str} for `cwd`. The project key is the main worktree
    of a linked worktree, else the git toplevel, else (outside git, or git cannot run) `cwd` as given. The
    resume script (handoff_state.py) and lean_status / lean_set share this one function. `timeout` (seconds, None
    = no limit) bounds each git call; a call that times out counts as git not running."""
    def rev_parse(*args) -> str:
        try:
            proc = subprocess.run(["git", "-C", str(cwd), "rev-parse", *args], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        return proc.stdout.strip() if proc.returncode == 0 else ""

    top = rev_parse("--show-toplevel")
    if not top:
        return {"toplevel": None, "linked": False, "project": Path(cwd).as_posix()}
    dirs = rev_parse("--path-format=absolute", "--git-dir", "--git-common-dir").splitlines()
    git_dir, common = dirs if len(dirs) == 2 else ("", "")
    linked = bool(git_dir and common and Path(git_dir) != Path(common))
    main = Path(common).parent if linked else Path(top)
    return {"toplevel": str(Path(top)), "linked": linked, "project": main.as_posix()}


def handoff_place(cwd) -> dict:
    """{"project", "place", "state", "reason"} of the fixed handoff folder for `cwd`. `project` is the project key
    (git_project: the main worktree of a linked worktree; in a bare repository's layout, which has no main worktree,
    the worktree of `cwd` itself), `place` is place_path(project). `state` is `ok` (git
    ignores the folder: the new handoff, the history file and the saved results go there), `home` (no `.git` in
    `cwd` or above it: nothing to ignore, the older folder ~/.claude/handoffs/ is used as before; not a refusal) or
    `refused` with one of the other PLACE_REASONS, the first that applies: `git check failed` (a `.git` is there but
    git gives no toplevel; the git-dir and common-dir, asked again, are not two absolute paths or do not lead to the
    project; whether the repository is bare is not answered), `not the fixed place` (`cwd` is inside the folder of
    a linked worktree of a repository with a main worktree), `main
    worktree not found`, `unsafe link` (the folder is a link, or it resolves outside the project),
    `tracked files` (git tracks a file in it), `not ignored` (one of PLACE_PROBES is not ignored, whatever the rule's
    source). Every git call has a 10-second limit; a call that fails, times out or gives an unexpected exit code is
    `git check failed`. Creates and changes nothing, and never raises."""
    def run(*args):
        return subprocess.run(["git", "-C", str(project), *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=10)

    def answer(state, reason):
        return {"project": project, "place": place, "state": state, "reason": reason}

    found = git_project(cwd, timeout=10)
    project = found["project"]
    place = place_path(project)
    try:
        try:
            here = Path(cwd).resolve()
        except (OSError, RuntimeError):
            here = Path(cwd).absolute()
        if found["toplevel"] is None:
            for folder in [here] + list(here.parents):
                try:
                    os.lstat(str(folder / ".git"))
                except (FileNotFoundError, NotADirectoryError):
                    continue
                except OSError:
                    pass  # cannot tell: a .git may be there
                return answer("refused", "git check failed")  # a repository git cannot judge: closed
            return answer("home", "not a git repository")
        pair = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--path-format=absolute", "--git-dir",
                               "--git-common-dir"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=10)
        dirs = pair.stdout.splitlines() if pair.returncode == 0 else []
        if len(dirs) != 2 or not all(Path(d).is_absolute() for d in dirs):
            return answer("refused", "git check failed")  # a git without --path-format echoes it: three lines
        bare = subprocess.run(["git", "--git-dir", dirs[1], "rev-parse", "--is-bare-repository"], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=10).stdout.strip()
        if bare not in ("true", "false"):
            return answer("refused", "git check failed")
        if bare == "true":  # no main worktree: the folder of this worktree itself
            project = Path(found["toplevel"]).as_posix()
            place = place_path(project)
        elif (Path(dirs[1]).parent if Path(dirs[0]) != Path(dirs[1]) else Path(found["toplevel"])).resolve() \
                != Path(project).resolve():
            return answer("refused", "git check failed")
        if found["linked"] and bare == "false":
            inner = Path(found["toplevel"]).resolve().joinpath(*PLACE_PARTS)
            if here == inner or inner in here.parents:
                return answer("refused", "not the fixed place")
        top = run("rev-parse", "--show-toplevel")
        if top.returncode != 0 or not top.stdout.strip() or \
                Path(top.stdout.strip()).resolve() != Path(project).resolve():
            return answer("refused", "main worktree not found")
        root = Path(project).resolve()
        if any(Path(project).joinpath(*PLACE_PARTS[:n]).is_symlink() for n in range(1, len(PLACE_PARTS) + 1)):
            return answer("refused", "unsafe link")
        real = place.resolve()
        if real != root and root not in real.parents:
            return answer("refused", "unsafe link")
        tracked = run("ls-files", "--", "/".join(PLACE_PARTS))
        if tracked.returncode != 0:
            return answer("refused", "git check failed")
        if tracked.stdout.strip():
            return answer("refused", "tracked files")
        codes = []
        for probe in PLACE_PROBES:  # `-q` takes one path: one call each
            try:
                codes.append(run("check-ignore", "-q", "--", "/".join(PLACE_PARTS) + "/" + probe).returncode)
            except (OSError, subprocess.TimeoutExpired):
                codes.append(None)
        if any(code not in (0, 1) for code in codes):
            return answer("refused", "git check failed")
        if 1 in codes:
            return answer("refused", "not ignored")
        return answer("ok", None)
    except Exception:  # a timeout, an OSError or anything unforeseen: a folder git cannot vouch for is closed
        return answer("refused", "git check failed")


def project_roots(cwd):
    """(project key, [keys a stored path may sit in]) for `cwd`, or None when `cwd` is not usable."""
    usable = usable_key(cwd)
    if usable is None:
        return None
    gp = git_project(usable)
    key = usable_key(gp["project"])
    if key is None:
        return None
    top = usable_key(gp["toplevel"]) if gp["toplevel"] else None
    return key, [key] + ([top] if top and top != key else [])


def counts(roots, stored) -> bool:
    """True when the stored path (in `usable_key` form, or None) is a root or a folder inside one."""
    return stored is not None and any(contains(r, stored) for r in roots)


def own_key(stored) -> str | None:
    """Project key of a stored path that is an existing folder (`git_project` of it), else None. Older files
    stored the cwd, which may be a subfolder of the project or a folder that is gone."""
    if stored is None or not os.path.isdir(stored):
        return None
    return usable_key(git_project(stored)["project"])


def same_project(key, roots, stored) -> bool:
    """Strict match: the stored path is the key itself, or a counting folder whose own project key is the key.
    A folder above a project (a home folder, `/`, an outer repository) is never the inner project."""
    return stored is not None and (stored == key or (counts(roots, stored) and own_key(stored) == key))


def off_removes(key, roots, stored) -> bool:
    """`lean_set(False)` removes the key's own entries and counting paths that are not another project's:
    an existing folder with a different project key (a nested repository, a non-git subfolder that was set
    on its own) is left alone; a counting path that no longer exists is removed with the key's entry."""
    return stored is not None and (stored == key or (counts(roots, stored) and own_key(stored) in (key, None)))


def clean_since(value):
    return value if isinstance(value, str) and SINCE_RE.fullmatch(value) else None


# --- reading -------------------------------------------------------------------------------------------
# A special file is opened without waiting (a FIFO without a writer) and never becomes the controlling terminal.
SPECIAL_SAFE = getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_BINARY", 0)


def not_regular(mode, path) -> OSError:
    """The error for a file that is not a regular file: IsADirectoryError for a folder (as open() would raise), else
    OSError EINVAL. Never FileNotFoundError, so a reader's "missing" branch is not taken."""
    if stat.S_ISDIR(mode):
        return IsADirectoryError(errno.EISDIR, "Is a directory", str(path))
    return OSError(errno.EINVAL, "not a regular file", str(path))


def regular_check(path) -> None:
    """Raises not_regular when `path` (a link followed) is not a regular file, FileNotFoundError when it is missing.
    A path check only: a reader that opens the file afterwards keeps a window in which the file can be swapped
    (regular_open closes it)."""
    mode = os.stat(path).st_mode
    if not stat.S_ISREG(mode):
        raise not_regular(mode, path)


def regular_fd(path, flags=os.O_RDONLY, mode=0o666) -> int:
    """A descriptor of `path` that is a regular file: a FIFO, device, socket or folder (or a link to one) raises
    not_regular. A file that already exists is checked by path first, so a special file is not opened at all; the
    opened descriptor is checked again (fstat), so a file swapped between the check and the open is refused without
    blocking. Raises OSError."""
    try:
        regular_check(path)
    except FileNotFoundError:
        if not flags & os.O_CREAT:
            raise
    fd = os.open(path, flags | SPECIAL_SAFE, mode)
    try:
        found = os.fstat(fd).st_mode
        if not stat.S_ISREG(found):
            raise not_regular(found, path)
    except BaseException:
        os.close(fd)
        raise
    return fd


def regular_open(path):
    """A binary read handle of a regular file (regular_fd). Raises OSError."""
    return os.fdopen(regular_fd(path), "rb")


def regular_bytes(path) -> bytes:
    """The bytes of a regular file (regular_fd). Raises OSError."""
    with regular_open(path) as fh:
        return fh.read()


def regular_text(path, errors: str = "strict") -> str:
    """The text of a regular file (regular_fd), read as UTF-8 with universal newlines like Path.read_text. Raises
    OSError, or UnicodeDecodeError when `errors` is "strict"."""
    with os.fdopen(regular_fd(path), "r", encoding="utf-8", errors=errors) as fh:
        return fh.read()


def regular_write(path, data: bytes, append: bool = False, mode=0o666) -> int:
    """One write of `data` to a regular file, created when missing (regular_fd); the bytes written. With `append` the
    write is O_APPEND (one call, so lines from processes writing at once do not interleave), else the file's content
    is replaced. A FIFO raises OSError instead of waiting for a reader. Raises OSError."""
    fd = regular_fd(path, os.O_WRONLY | os.O_CREAT | (os.O_APPEND if append else os.O_TRUNC), mode)
    try:
        return os.write(fd, data)
    finally:
        os.close(fd)


def read_json(path: Path):
    """Parsed content, or None when the file does not exist. Raises StateError for anything else: a FIFO or another
    file that is not a regular file (regular_bytes: the path is checked, then the opened descriptor, so a file swapped
    between the two is refused without blocking), and a file whose content is JSON `null` (an existing file is never
    read as a missing one)."""
    try:
        raw = regular_bytes(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise StateError(f"cannot read {path.name}: {exc}") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise StateError(f"{path.name} is not valid JSON: {exc}") from exc
    if data is None:
        raise StateError(f"{path.name} holds null")
    return data


def check_entry(entry, where: str, need_id: bool = False) -> None:
    if not isinstance(entry, dict) or not isinstance(entry.get("on"), bool):
        raise StateError(f"{where} needs a boolean `on`")
    if need_id and not (isinstance(entry.get("id"), str) and entry["id"]):
        raise StateError(f"{where} needs a non-empty string `id`")


def load_lean(root: Path):
    """Validated lean state (dict) or None when the file is missing. Raises StateError."""
    data = read_json(root / LEAN_NAME)
    if data is None:
        return None
    if not isinstance(data, dict):
        raise StateError(f"{LEAN_NAME} is not a JSON object")
    check_entry(data, "top level")
    if not is_legacy(data) and "projects" not in data:  # a `sessions` or `session` key without the `projects` map
        raise StateError("`projects` is missing")
    if "projects" in data:
        if not isinstance(data["projects"], dict):
            raise StateError("`projects` is not an object")
        for entry in data["projects"].values():
            check_entry(entry, "a `projects` entry")
    if "sessions" in data:
        if not isinstance(data["sessions"], dict):
            raise StateError("`sessions` is not an object")
        for sid, entry in data["sessions"].items():
            if not sid:
                raise StateError("a `sessions` entry has an empty session id")
            check_entry(entry, "a `sessions` entry")
    if "session" in data:
        check_entry(data["session"], "`session`", need_id=True)
    return data


def is_legacy(data: dict) -> bool:
    return "projects" not in data and "sessions" not in data and "session" not in data


def session_entries(data: dict) -> dict:
    """{session id: entry}: the `sessions` map, with an older single `session` slot read as one entry."""
    out = {}
    old = data.get("session")
    if old:
        out[old["id"]] = {k: v for k, v in old.items() if k != "id"}
    out.update(data.get("sessions", {}))
    return out


def project_entries(data: dict) -> dict:
    """{key: entry} for the project entries this file holds (the older format's top level as one entry)."""
    if is_legacy(data):
        key = usable_key(data.get("project"))
        if data["on"] and key:
            return {key: {"on": True, "since": data.get("since")}}
        return {}
    out = {}
    for raw_key, entry in data["projects"].items():
        key = usable_key(raw_key)
        if key:
            out[key] = entry
    return out


def result(on, scope, since=None, error=None) -> dict:
    return {"on": on, "since": clean_since(since) if on is not None else None, "scope": scope,
            "error": error}


def lean_status(cwd, session_id, *, root=None, strict=False) -> dict:
    """{"on": bool|None, "since": str|None, "scope": "session"|"project"|"default"|"unknown", "error": str|None}.
    `on` is None only with scope "unknown" (file unreadable or of the wrong shape). Scope "default" (no file, no
    usable cwd, or no entry that counts) is on: lean mode is on unless the user recorded `on: false`.
    strict=True (the enforcing hooks): an entry counts only when `same_project` holds, so a session in a
    folder above a project, or in an outer repository, is not on. strict=False (the resume script's line)
    keeps the inside-counts reading of the module docstring."""
    root = Path(root) if root is not None else default_root()
    try:
        data = load_lean(root)
    except StateError as exc:
        return result(None, "unknown", error=str(exc))
    if data is None:
        return result(True, "default")
    query = project_roots(cwd)
    if query is None:
        return result(True, "default")
    key, roots = query

    def match(stored):
        return same_project(key, roots, stored) if strict else counts(roots, stored)

    session = session_entries(data).get(session_id) if session_id else None
    stored = usable_key(session.get("project")) if session else None
    # a session's off counts, like a project's, only for that very project (same_project) in the loose reading too
    if session and match(stored) and (session["on"] or strict or same_project(key, roots, stored)):
        return result(session["on"], "session", session.get("since"))
    entries = project_entries(data)
    hits = sorted(k for k in entries if match(k))
    if key in entries:
        entry = entries[key]
    else:
        # an `on` entry counts by the reading above; an `off` entry only for this very project (same_project), so
        # a nested repository the user turned off leaves the outer project on in the loose reading too
        found = next((k for k in hits if entries[k]["on"]), None) or next(
            (k for k in hits if strict or same_project(key, roots, k)), None)
        if found is None:
            return result(True, "default")
        entry = entries[found]
    return result(entry["on"], "project", entry.get("since"))


def lean_label(status: dict) -> str:
    """The shown value of a lean_status answer: `on (default)`, `on (since …)` (or `on`), `off (by the user, since
    …)` (or `off (by the user)`) or `unknown`. The resume script's `lean-mode:` line and the doctor share it."""
    if status.get("scope") == "unknown" or status.get("on") is None:
        return "unknown"
    since = clean_since(status.get("since"))
    if status["on"]:
        if status.get("scope") == "default":
            return "on (default)"
        return f"on (since {since})" if since else "on"
    return f"off (by the user, since {since})" if since else "off (by the user)"


# --- writing -------------------------------------------------------------------------------------------
def write_json(path: Path, data: dict) -> None:
    """Write to a temporary file in the same folder, then replace, so readers never see a partial file.
    Read-modify-write is not locked: two writers at the same moment keep the later one (the files change
    only on explicit user commands; add a lock if hooks ever start writing them)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, ensure_ascii=False, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def lean_set(on: bool, cwd, *, session_id=None, root=None) -> dict:
    """Turn lean mode on or off for the project key of `cwd` (an absolute path) or, with `session_id`, for that
    session only (its own `sessions` entry; other sessions' entries are not touched). Project off removes the key's
    own entries and session entries (`off_removes`) and records `{"on": false, "since"}` for the key; entries of
    other projects inside the key (a nested repository, a non-git subfolder set on its own) stay. Project on removes
    the key's `on: false` entry (back to the default, on), or records `{"on": true, "since"}` when the key has no
    such entry. Session on writes nothing while lean mode is already on for the session (the project on by default
    or by its entry, or the session's own entry): the answer then carries a `note`; only where it is off does it
    write the session entry. Returns the new strict
    lean_status.
    Raises ValueError for an unusable `cwd` and StateError when the existing file is unknown (it is left
    as it is; fix or remove it first)."""
    query = project_roots(cwd)
    if query is None:
        raise ValueError(f"not an absolute path without `..`: {cwd!r}")
    key, roots = query
    root = Path(root) if root is not None else default_root()
    data = load_lean(root)
    if session_id and on:
        now = lean_status(cwd, session_id, root=root, strict=True)
        if now["on"]:
            return dict(now, note="lean mode is already on for this session; nothing written")
    data = data or {"on": False}
    projects = project_entries(data)  # also moves an older-format entry into `projects`
    sessions = session_entries(data)  # also moves an older single `session` slot into `sessions`
    since = now_utc()
    if session_id:
        sessions[session_id] = {"on": bool(on), "since": since, "project": key}
        latest = sorted(sessions, key=lambda sid: str(sessions[sid].get("since") or ""), reverse=True)
        sessions = {sid: sessions[sid] for sid in latest[:MAX_SESSIONS]}
    elif on:
        if key in projects and not projects[key]["on"]:
            del projects[key]  # the user's off is lifted: the default (on) applies again
        else:
            projects[key] = {"on": True, "since": since}
    else:
        projects = {k: v for k, v in projects.items() if not off_removes(key, roots, k)}
        sessions = {sid: entry for sid, entry in sessions.items()
                    if not off_removes(key, roots, usable_key(entry.get("project")))}
        projects[key] = {"on": False, "since": since}
    new = {"on": bool(on), "since": since, "project": key, "projects": projects}
    if sessions:
        new["sessions"] = sessions
    write_json(root / LEAN_NAME, new)
    return lean_status(cwd, session_id, root=root, strict=True)


# --- developer mode ------------------------------------------------------------------------------------
def dev_status(*, root=None) -> dict:
    """{"state": "on"|"off"|"unknown", "since": str|None, "error": str|None}; a missing file is off."""
    root = Path(root) if root is not None else default_root()
    try:
        data = read_json(root / DEV_NAME)
        if data is None:
            return {"state": "off", "since": None, "error": None}
        check_entry(data, DEV_NAME)
    except StateError as exc:
        return {"state": "unknown", "since": None, "error": str(exc)}
    return {"state": "on" if data["on"] else "off", "since": clean_since(data.get("since")), "error": None}


def dev_mode(*, root=None) -> bool:
    """True only when developer mode is on; off and unknown both mean "do not record" (see dev_status)."""
    return dev_status(root=root)["state"] == "on"


def dev_set(on: bool, *, root=None) -> dict:
    root = Path(root) if root is not None else default_root()
    write_json(root / DEV_NAME, {"on": bool(on), "since": now_utc()})
    return dev_status(root=root)


# Hooks call this before they read stdin. A path in the input opens with the file system encoding, so the input is
# read as UTF-8 only where that encoding is UTF-8 (True); elsewhere (a narrow Linux locale) the locale reading stays,
# whose bytes give the same path back. A stream without reconfigure (a test's StringIO) is left as it is (False).
def utf8_stdin(stream=None, fs_encoding=None) -> bool:
    stream = sys.stdin if stream is None else stream
    fs = sys.getfilesystemencoding() if fs_encoding is None else fs_encoding
    if not hasattr(stream, "reconfigure"):
        return False
    if fs.lower().replace("_", "-") not in ("utf-8", "utf8"):
        return False
    stream.reconfigure(encoding="utf-8", errors=stream.errors)
    return True


# --- CLI -----------------------------------------------------------------------------------------------
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="devenv_state.py", description="devenv lean and developer mode state")
    sub = parser.add_subparsers(dest="kind", required=True)
    lean = sub.add_parser("lean")
    lean.add_argument("action", choices=("on", "off", "status"))
    lean.add_argument("--session", default=None)
    lean.add_argument("--cwd", default=None)
    lean.add_argument("--root", default=None, help="state folder for tests and replay only")
    dev = sub.add_parser("dev")
    dev.add_argument("action", choices=("on", "off", "status"))
    dev.add_argument("--root", default=None, help="state folder for tests and replay only")
    args = parser.parse_args(argv)

    def emit(obj) -> None:
        print(json.dumps(obj, ensure_ascii=False, sort_keys=True))

    try:
        if args.kind == "dev":
            st = dev_status(root=args.root) if args.action == "status" else dev_set(args.action == "on",
                                                                                   root=args.root)
            emit(st)
            return EXIT_UNKNOWN if st["state"] == "unknown" else 0
        cwd = args.cwd if args.cwd is not None else os.getcwd()
        if args.action == "status":
            st = lean_status(cwd, args.session, root=args.root)
        else:
            st = lean_set(args.action == "on", cwd, session_id=args.session, root=args.root)
        emit(st)
        return EXIT_UNKNOWN if st["scope"] == "unknown" else 0
    except ValueError as exc:
        print(f"devenv_state: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except StateError as exc:
        emit({"on": None, "since": None, "scope": "unknown", "error": str(exc)})
        print(f"devenv_state: state file left unchanged: {exc}", file=sys.stderr)
        return EXIT_UNKNOWN
    except OSError as exc:
        print(f"devenv_state: write failed: {exc}", file=sys.stderr)
        return EXIT_WRITE


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("devenv_state.py", main) if usage_log else main())
