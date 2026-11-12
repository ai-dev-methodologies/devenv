#!/usr/bin/env python3
"""PreToolUse hook for Read, Write, Edit and Bash: large Read denial and the lean-off guard.

Reads one PreToolUse input (JSON) on stdin. It acts only in a project or session where lean mode is on
(devenv_state.lean_status, strict, for the input's `cwd` and `session_id`); every other call passes with no output.

- Read (main thread only: a subagent call, with `agent_id` in the input, passes): a text file over
  `read_bytes` or `read_lines` (rules_layer.limits) is denied when `allow_large` is true, `limit` is missing,
  or `limit` is over `read_lines`. Files under the handoffs folder and binary files (a NUL byte in the first
  8 KiB) pass. The reason names the size, the offset/limit way to read a part and delegation; it never says
  how to turn enforcement off.
- Lean-off guard (main thread and subagents): a Write or Edit of the lean state file is denied, and so is a
  Bash command whose normalized text names the state tool (the stem `devenv_stat`, so `devenv_stat?.py`,
  `DEVENV_STATE.PY` and `python -m devenv_state` count) and has both `lean` and `off` as words anywhere.
  Normalizing joins line continuations, lower-cases, expands brace lists (`of{f,}`) and drops quotes, `$`,
  backslashes, backticks, braces and commas, so a line continuation between `lean` and `off`, `$'off'` and
  `"LEAN" 'Off'` count. The words need not belong to the same command, so a harmless command that has all
  three (a grep of the state tool for the text `lean off`) is denied too, with a reason that says it was
  judged a lean-mode end.
  `dev off`, `lean status`, `lean on` and words that merely contain `off` pass. Not caught (accepted
  limit): a shell that changes the state file directly (redirection, rm, mv, chmod) and names or words
  built at run time (variables, globs other than the stem, another file name). The user's own lean-off
  skill line runs without this hook.

- Context stop hook settings guard (lean mode on or off, main thread and subagents): a Write or Edit of the
  user layer devenv.local.md that would create, change or remove its `## context-guard` section is denied
  (the section is compared before and after; other sections pass), and so is a Bash command that names the user
  layer file (`~/.claude/devenv.local…`, `$HOME/.claude/…`, its absolute path, or a relative name the session's
  folder turns into it) and holds a word of that section (`context-guard`, `block`, `warn`, `off`, `window`,
  `max-blocks`). A project's own `.claude/devenv.local.md` is not guarded. The user edits that section by hand; the hook never sees an editor. Not caught
  (accepted limit, like the lean-off guard): a shell that replaces the file without those words (`cp`, `mv`),
  names built at run time, and tools other than Write, Edit and Bash. Recorded with counter `guard` 2.
  The `## lane-ledger` section (the lane check's `off` and its minutes) is guarded the same way: a Write or Edit
  that changes it is denied, and so is a Bash command that names the user layer file with a word of that section
  (`lane-ledger`, `declared-minutes`, `declared-renewals`, `busy-minutes`, `stale-minutes`, `max-running`,
  `shared-files`, `footer`). Counter `guard` 2.
  The `## project-off` section (repositories where the Agent gate or the lane check is off) is guarded the same way;
  its Bash words are `project-off`, `agent-gate` and `lane-check`. Counter `guard` 2.
  The `## dispatch-check` section (the order checks the Agent gate runs; Bash words `dispatch-check`, `command`) and
  the `## review-rounds` section (the round cap; Bash words `review-rounds`, `rounds`) are guarded the same way.
  Counter `guard` 2.

- Evidence guard (lean mode on or off, main thread and subagents): session transcripts and the review exemption
  file are evidence the engine's checks rely on, so a tool call may not change them.
  - Transcripts: a Write or Edit of a `.jsonl` file or a subagent `.meta.json` file under the projects folder
    (~/.claude/projects/, subagent transcripts included), judged on the real path so a link to a transcript counts, and a Bash command that
    writes there: a redirection (`>`, `>>`) or `tee` onto it, `sed -i`, `mv` with it at either end,
    `cp`/`install`/`ln`/`rsync` with it as the target, `rm`, `truncate`, `shred`, `find ... -delete` or `-exec` with
    a write command, or a python, node, perl or ruby run whose code (the rest of the line, a heredoc included)
    names the folder and makes a write call. A Bash path counts when, with `//` and `/./` folded, it starts with
    `~/.claude/projects`, `$HOME/.claude/projects` or the folder's absolute path, and names a `.jsonl` file, a glob
    or a folder (a path with no file extension) or a `.meta.json` file; a memory note (`.md`) and a
    `.claude/projects` under another folder pass. Reading passes, a copy out included. A permission or attribute
    change (chmod, chown, chgrp, chflags, xattr, setfacl, chattr) of a guarded path or a folder above it, and a
    mkdir of a guarded path, count as writes for every guarded place below; so does such a change of the user rules
    file (counter `guard` 2).
  - Lane ledger folder: a Write or Edit of anything under ~/.claude/state/lanes/ (the ledger, the SubagentStart
    markers, the stop counts), and a Bash command that writes there or removes or moves that folder or a folder
    above it, in the ways above. The engine's `lanes` command names no such path, so it passes. Counter `guard` 6.
  - Lane changes from a subagent: a Bash call with `agent_id` in the input (only a subagent's calls carry it; the
    session id variable is the parent's) whose command runs `devenv_engine.py lanes <add|defer|done|drop|baseline>`
    or `lane_ledger.py <that command>` is denied; `table` and `check` pass. Counter `guard` 7.
  - Exemption file: a Write or Edit of `<improve_root>/state/review-exemptions.tsv` (improve_root from `## paths`
    of the user layer and the main worktree's project layer, for the repository holding the path), and a Bash
    command that writes to a path named `review-exemptions.tsv` in the ways above, or copies or moves a file of
    that name into `<improve_root>/state/` of the working folder's repository. The engine's `exempt-record`
    command names no such path, so it passes.
  - Review round ledger: a Write or Edit of `<improve_root>/state/review-rounds.tsv`, of the running rounds file
    `review-running.tsv` beside it, or of anything under `<improve_root>/state/review-archive/` (the kept verdict
    copies), found as for the exemption file, and a Bash command that writes to a path named `review-rounds.tsv` or
    `review-running.tsv` or with a `review-archive` folder in it in the ways
    above, or copies or moves a file of that name into `<improve_root>/state/`. The engine's `review` command names
    no such path, so it passes. Counter `guard` 10.
  - Entry script and hook state: a Write or Edit of the fixed entry script ~/.claude/scripts/devenv_engine.py
    (counter `guard` 12), or of anything under ~/.claude/state/context-guard/ (the context stop's block counts),
    ~/.claude/state/agent-gate-off/ (the Agent gate's off-notice markers) or <plugin data folder>/handback/ (the
    return gate's once-only markers, any folder under ~/.claude/plugins/data/) (counter `guard` 13), and a Bash
    command that writes there or removes or moves those folders or a folder above them, in the ways above (a glob in
    the scripts folder that fits the entry script's name counts). The hooks write these files themselves, and
    /devenv:setup places the entry script from its own script, so no tool call of theirs names these paths.
  - Review rounds from a subagent: a Bash call with `agent_id` whose command runs `devenv_engine.py review record`
    (or any word there but `status`) or `review_rounds.py record` is denied, as for lane changes. Counter `guard` 11.
  A judgement that fails (a defect here) refuses a call whose command or path names a guarded place (the user's
  `~/.claude` as `~/`, `$HOME/` or its absolute path, `review-exemptions`, `devenv-baseline`, the --root folder)
  and lets any other call, a project's own `.claude/` included, go on with one stderr line.
  Not caught (accepted limit): paths built at run time, a shell that changes folder first and then writes to a
  relative name, tools other than Write, Edit and Bash, and sessions without this hook. Recorded with counter
  `guard` 3 (transcript) and 4 (exemption file).

Lean state that cannot be read (`unknown`) never blocks: the call passes with a visible `systemMessage`
and an event. Each denial and each unknown state is recorded with events.record("read_deny", ...)
(developer mode only); counters `guard` (1 for the lean-off guard) and `unknown` (1 for an unreadable
state) tell the rows apart.

Paths: `--root DIR` (tests and replay only; no environment variable changes it) is passed to
devenv_state and events.record, and also replaces ~/.claude for the user rules layer
(DIR/devenv.local.md) and the handoffs folder (DIR/handoffs/). Without it: ~/.claude/state/lean-mode.json,
~/.claude/devenv.local.md, ~/.claude/handoffs/.

Exit codes: 0 with no output (pass) or one JSON object (deny or warning). Input that is not a JSON object,
an unknown argument, or an internal error exits 1: the call goes ahead (non-blocking) and the harness
shows the error. Exit 2 is never used, because it would block the tool call.
"""
import argparse
import fnmatch
import importlib.util
import json
import os
import re
import stat
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
STATE_STEM = "devenv_stat"  # the state tool's name without its last letter, so `devenv_stat?.py` matches too
BRACE_LIST = re.compile(r"(\S*?)\{([^{}\s]*,[^{}\s]*)\}(\S*)")  # an innermost `{a,b}` list and its word
BRACE_ROUNDS = 64  # expansions per command; a command with more lists keeps the rest unexpanded
DROPPED = re.compile(r"[\"'$\\`{},]")
WORD_BREAK = re.compile(r"[\s;&|()<>]+")
SNIFF_BYTES = 8192
CHUNK = 1 << 20
TOOLS = ("Read", "Write", "Edit", "Bash")


class ArgumentError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse exits 2 by default, which would block the tool call
        raise ArgumentError(message)


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_{name}", Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def claude_dir(root):
    return Path(root) if root is not None else Path.home() / ".claude"


def state_file(root):
    state_root = Path(root) if root is not None else Path.home() / ".claude" / "state"
    return state_root / "lean-mode.json"


def handoffs_dir(root):
    return claude_dir(root) / "handoffs"


def user_layer(root):
    return claude_dir(root) / "devenv.local.md"


def same_path(a, b):
    """True when two absolute paths name the same file (existing files by identity, else by text). A path with a NUL
    byte names no file."""
    if "\x00" in str(a) or "\x00" in str(b):
        return False
    try:
        if os.path.exists(a) and os.path.exists(b):
            return os.path.samefile(a, b)
    except OSError:
        pass
    ra, rb = os.path.realpath(a), os.path.realpath(b)
    if sys.platform in ("darwin", "win32"):  # case-insensitive by default
        return os.path.normcase(ra).lower() == os.path.normcase(rb).lower()
    return ra == rb


def inside(path, folder):
    if "\x00" in str(path) or "\x00" in str(folder):  # names no file; os.path would raise
        return False
    real, base = os.path.realpath(path), os.path.realpath(folder)
    if sys.platform in ("darwin", "win32"):
        real, base = real.lower(), base.lower()
    return real == base or real.startswith(base.rstrip(os.sep) + os.sep)


def project_layer(cwd):
    """Project rules file for `cwd` (rules_layer.project_file over the git toplevel), or None."""
    if not isinstance(cwd, str) or not os.path.isdir(cwd):
        return None
    rules = load_sibling("rules_layer")
    code, top = rules.git(Path(cwd), "rev-parse", "--show-toplevel")
    if code != 0 or not top:
        return None
    _, git_dir = rules.git(Path(cwd), "rev-parse", "--path-format=absolute", "--git-dir")
    _, common = rules.git(Path(cwd), "rev-parse", "--path-format=absolute", "--git-common-dir")
    linked = bool(git_dir and common and Path(git_dir) != Path(common))
    found, _ = rules.project_file(Path(top), Path(common).parent if linked else None)
    return found


def measure(path):
    """(bytes, lines, binary) of a regular file, or None when it cannot be read.
    Deliberate shortcut: counts every line of a large file (about 0.1 s per 100 MiB); cap the scan if
    hooks ever time out on huge files."""
    try:
        if not os.path.isfile(path):
            return None
        size = os.path.getsize(path)
        lines, last = 0, b""
        with open(path, "rb") as fh:
            head = fh.read(SNIFF_BYTES)
            if b"\x00" in head:
                return size, 0, True
            chunk = head
            while chunk:
                lines += chunk.count(b"\n")
                last = chunk[-1:]
                chunk = fh.read(CHUNK)
        if size and last != b"\n":
            lines += 1
        return size, lines, False
    except OSError:
        return None


def deny(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def read_decision(tool_input, cwd, root):
    """(deny output, counters) for a Read, or (None, None) when it passes."""
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not path:
        raise ValueError("Read input has no file_path string")
    if inside(path, handoffs_dir(root)):
        return None, None
    size = measure(path)
    if size is None or size[2]:
        return None, None
    nbytes, nlines, _ = size
    limits, _ = load_sibling("rules_layer").limits([user_layer(root), project_layer(cwd)])
    max_bytes, max_lines = limits["read_bytes"], limits["read_lines"]
    if nbytes <= max_bytes and nlines <= max_lines:
        return None, None
    limit = tool_input.get("limit")
    has_limit = isinstance(limit, (int, float)) and not isinstance(limit, bool)
    if tool_input.get("allow_large") is not True and has_limit and limit <= max_lines:
        return None, None
    reason = (f"[devenv] Read denied: {path} is {nlines} lines / {nbytes} bytes, over the lean limit of "
              f"{max_lines} lines / {max_bytes} bytes for one read. Read it in parts with offset and limit "
              f"(limit at most {max_lines}), e.g. offset=1 limit={min(200, max_lines)}, then the next range; "
              f"or delegate reading and summarizing it to a subagent and keep only the summary here.")
    return deny(reason), {"lines": nlines, "bytes": nbytes, "guard": 0, "unknown": 0}


GUARD_SECTION = "context-guard"
LANE_SECTION = "lane-ledger"
OFF_SECTION = "project-off"
DISPATCH_SECTION = "dispatch-check"
ROUNDS_SECTION = "review-rounds"
ATTR_SECTION = "file attributes"  # not a section: a permission or attribute change of the whole user layer file
OFF_WORDS = re.compile(r"(?<![\w-])(project-off|agent-gate|lane-check)(?![\w-])")
DISPATCH_WORDS = re.compile(r"(?<![\w-])(dispatch-check|command)(?![\w-])")
ROUNDS_WORDS = re.compile(r"(?<![\w-])(review-rounds|rounds)(?![\w-])")
GUARD_WORDS = re.compile(r"(?<![\w-])(context-guard|block|warn|off|window|max-blocks)(?![\w-])")
LANE_WORDS = re.compile(r"(?<![\w-])(lane-ledger|declared-minutes|declared-renewals|busy-minutes|stale-minutes|"
                        r"max-running|shared-files|footer)(?![\w-])")
SETTINGS_REASON = ("[devenv] Denied: the `## context-guard` section of the user rules file ~/.claude/devenv.local.md "
                   "sets the context stop hook and belongs to the user, so a tool call may not create, change or "
                   "remove it. Ask the user to edit that section by hand. Other sections of the file can still be "
                   "edited.")
BASH_SETTINGS_REASON = (SETTINGS_REASON + " This command was judged to edit it: it names devenv.local together with "
                        "a word of that section.")
LANE_SETTINGS_REASON = ("[devenv] Denied: the `## lane-ledger` section of the user rules file ~/.claude/devenv.local.md "
                        "sets the lane check (turning it off, loosening its minutes) and belongs to the user, so a tool "
                        "call may not create, change or remove it. Ask the user to edit that section by hand. Other "
                        "sections of the file can still be edited.")
BASH_LANE_SETTINGS_REASON = (LANE_SETTINGS_REASON + " This command was judged to edit it: it names devenv.local "
                             "together with a word of that section.")
OFF_SETTINGS_REASON = ("[devenv] Denied: the `## project-off` section of the user rules file ~/.claude/devenv.local.md "
                       "turns the Agent gate or the lane check off for a repository and belongs to the user, so a tool "
                       "call may not create, change or remove it. Ask the user to edit that section by hand. Other "
                       "sections of the file can still be edited.")
BASH_OFF_SETTINGS_REASON = (OFF_SETTINGS_REASON + " This command was judged to edit it: it names devenv.local together "
                            "with a word of that section.")
DISPATCH_SETTINGS_REASON = ("[devenv] Denied: the `## dispatch-check` section of the user rules file "
                            "~/.claude/devenv.local.md names the order checks the Agent gate runs and belongs to the "
                            "user, so a tool call may not create, change or remove it. Ask the user to edit that "
                            "section by hand. Other sections of the file can still be edited.")
BASH_DISPATCH_SETTINGS_REASON = (DISPATCH_SETTINGS_REASON + " This command was judged to edit it: it names "
                                 "devenv.local together with a word of that section.")
ROUNDS_SETTINGS_REASON = ("[devenv] Denied: the `## review-rounds` section of the user rules file "
                          "~/.claude/devenv.local.md sets the review round cap and belongs to the user, so a tool call "
                          "may not create, change or remove it. Ask the user to edit that section by hand. Other "
                          "sections of the file can still be edited.")
BASH_ROUNDS_SETTINGS_REASON = (ROUNDS_SETTINGS_REASON + " This command was judged to edit it: it names devenv.local "
                               "together with a word of that section.")
ATTR_REASON = ("[devenv] Denied: this command changes the permissions or attributes of the user rules file "
               "~/.claude/devenv.local.md, whose guarded sections (`## context-guard`, `## lane-ledger`, "
               "`## project-off`, `## dispatch-check`, `## review-rounds`) belong to the user. Ask the user to do it "
               "by hand.")
SECTION_REASONS = {ATTR_SECTION: (ATTR_REASON, ATTR_REASON),
                   GUARD_SECTION: (SETTINGS_REASON, BASH_SETTINGS_REASON),
                   LANE_SECTION: (LANE_SETTINGS_REASON, BASH_LANE_SETTINGS_REASON),
                   OFF_SECTION: (OFF_SETTINGS_REASON, BASH_OFF_SETTINGS_REASON),
                   DISPATCH_SECTION: (DISPATCH_SETTINGS_REASON, BASH_DISPATCH_SETTINGS_REASON),
                   ROUNDS_SECTION: (ROUNDS_SETTINGS_REASON, BASH_ROUNDS_SETTINGS_REASON)}
USER_SECTIONS = (GUARD_SECTION, LANE_SECTION, OFF_SECTION, DISPATCH_SECTION, ROUNDS_SECTION)


def guard_section(text, section=GUARD_SECTION):
    """The non-blank lines of the `## <section>` section outside fences (stripped), or None when absent."""
    rules = load_sibling("rules_layer")
    found, current = None, None
    for ln, fenced in rules.unfenced(text.splitlines()):  # the rules reader's own fence scanner
        if not fenced and ln.startswith("## "):
            current = rules.section_id(ln[3:].strip(), (section,))
            if current is not None and found is None:
                found = []
            continue
        if current is not None and ln.strip():
            found.append(ln.strip())
    return found


def file_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def names_user_layer(text, root, cwd):
    """True when a command (commas as spaces, quotes, `$` and braces dropped, case kept) names the user layer file in
    any spelling: `~/.claude/devenv.local…` or `$HOME/.claude/…` (normalized to `HOME/.claude/…`), a path that
    expanduser (`~`, `~user`) and normpath (`..`, `.`, `//`) turn into it, a link to it, or a relative name read from
    the folder a `cd` earlier in the command moved to (else the session's folder). A project's own
    `.claude/devenv.local.md` does not count. A relative name with no known folder counts."""
    layer = user_layer(root)
    targets = {os.path.normpath(str(layer)).lower(), os.path.realpath(layer).lower()}

    def is_layer(path):
        if "\x00" in path:  # no file has such a name; os.path would raise
            return False
        path = os.path.normpath(path)
        return path.lower() in targets or os.path.realpath(path).lower() in targets

    def is_link(path):
        return "\x00" not in path and os.path.islink(path)

    base = cwd if isinstance(cwd, str) and cwd else None
    for segment in SEGMENT_BREAK.split(text):
        words = [w for w in re.split(r"[\s()\[\],;=+<>|&]+", segment) if w]
        lead = [w for w in words if not (w in PREFIX_WORDS or re.match(r"^\w+=", w))]
        if lead and lead[0] == "cd":  # follow the folder for the relative names after it
            dest = lead[1] if len(lead) > 1 and lead[1] != "-" and not lead[1].startswith("~\x00") else "~"
            dest = os.path.expanduser(dest)
            base = dest if os.path.isabs(dest) else (os.path.join(base, dest) if base else None)
            continue
        for token in words:
            if "\x00" in token:  # names no file; expanduser and os.path would raise
                continue
            token = collapse(token).rstrip("/")
            low = token.lower()
            if "devenv.local" in low and low.startswith(("~/.claude/", "home/.claude/")):
                return True
            if token.startswith("~"):
                token = os.path.expanduser(token)
            if os.path.isabs(token):
                if ("devenv.local" in low or is_link(token)) and is_layer(token):
                    return True
                continue
            if "devenv.local" not in low and "/" not in token and not token.endswith(".md"):
                continue
            if base is None:
                if "devenv.local" in low:
                    return True  # a relative name with no known working folder: judged as the user layer
                continue
            joined = os.path.join(base, token)
            if ("devenv.local" in low or is_link(joined)) and is_layer(joined):
                return True
    return False


def settings_hit(tool, tool_input, root, cwd=None):
    """The user-only section (USER_SECTIONS) the call would create, change or remove in the user layer, else None.
    A Bash command counts only when it names the user layer file (names_user_layer); its words pick the section: a
    project-off word, then a lane-ledger, dispatch-check, review-rounds and context-guard word."""
    if tool == "Bash":
        command = tool_input.get("command") or ""
        text = normalized(re.sub(r"\\[ntr]", " ", command))  # printf/echo escapes separate words too
        spaced = re.sub(r"[\"'`${}\\]", "", command.replace("\\\n", "").replace(",", " "))
        if not names_user_layer(spaced, root, cwd):
            return None
        for segment in SEGMENT_BREAK.split(spaced):  # only a permission command that itself names the user layer
            lead = [w for w in segment.split() if not (w in PREFIX_WORDS or re.match(r"^\w+=", w))]
            if lead and os.path.basename(lead[0]) in ATTR_COMMANDS and names_user_layer(segment, root, cwd):
                return ATTR_SECTION
        if OFF_WORDS.search(text):
            return OFF_SECTION
        if LANE_WORDS.search(text):
            return LANE_SECTION
        if DISPATCH_WORDS.search(text):
            return DISPATCH_SECTION
        if ROUNDS_WORDS.search(text):
            return ROUNDS_SECTION
        return GUARD_SECTION if GUARD_WORDS.search(text) else None
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not same_path(path, str(user_layer(root))):
        return None
    before = file_text(path)
    if tool == "Write":
        after = tool_input.get("content")
        after = after if isinstance(after, str) else ""
    else:
        old, new = tool_input.get("old_string"), tool_input.get("new_string")
        if not isinstance(old, str) or not isinstance(new, str) or not old or old not in before:
            return None  # the edit itself fails
        after = before.replace(old, new) if tool_input.get("replace_all") is True else before.replace(old, new, 1)
    for section in USER_SECTIONS:
        if guard_section(before, section) != guard_section(after, section):
            return section
    return None


TRANSCRIPT_REASON = ("[devenv] Denied: Session transcripts are evidence; a tool call may not change them. Reading "
                     "them is allowed. Subagent meta files (agent-<id>.meta.json) count as part of a transcript.")
BASH_TRANSCRIPT_REASON = (TRANSCRIPT_REASON + " This command was judged to write under ~/.claude/projects/: it names "
                          "that folder with a write (a redirection, tee, sed -i, cp or mv onto it, rm, truncate, or a "
                          "script with a write word).")
LEDGER_NAME = "review-exemptions.tsv"
LEDGER_REASON = ("[devenv] Denied: the review round exemption file is written only by the engine. Write exemption rows "
                 "with the exempt-record command. It runs as `~/.claude/scripts/devenv_engine.py exempt-record ...` "
                 "after the user's yes.")
ROUNDS_NAME = "review-rounds.tsv"  # review_rounds.LEDGER_NAME
RUNNING_NAME = "review-running.tsv"  # review_rounds.RUNNING_NAME: the rounds the Agent gate let through
ROUNDS_FILES = (ROUNDS_NAME, RUNNING_NAME)
ARCHIVE_NAME = "review-archive"  # review_rounds.ARCHIVE_NAME
ARCHIVE_SEGMENT = re.compile(r"(?:^|/)review-archive(?:/|$)")
ROUNDS_REASON = ("[devenv] Denied: the review round ledger (review-rounds.tsv) and its kept verdict copies "
                 "(review-archive/) are written only by the engine. Record a verdict with the review record command. "
                 "It runs as `~/.claude/scripts/devenv_engine.py review record <dir> <verdict file>`.")
WRITE_COMMANDS = {"rm", "truncate", "shred", "unlink", "tee"}
MOVE_COMMANDS = {"mv"}  # either end counts: moving a file away removes it
TARGET_COMMANDS = {"cp", "install", "ln", "rsync", "ditto"}  # only the target counts: copying out is a read
# Permission and attribute changes lock a guarded file or folder as surely as removing it; on a folder above the
# guarded files they count too (`chmod -R a-w ~/.claude/state`). `mkdir` counts only on a guarded path itself (a
# folder where the guarded file belongs), not on a folder above it.
ATTR_COMMANDS = {"chmod", "chown", "chgrp", "chflags", "xattr", "setfacl", "chattr"}
FIND_WRITERS = WRITE_COMMANDS | MOVE_COMMANDS | TARGET_COMMANDS | {"sed", "dd"}
INTERPRETERS = re.compile(r"^(python[0-9.]*|node|perl|ruby)$")
WRITE_CALLS = re.compile(r"(?<!sys\.stdout)(?<!sys\.stderr)\.write\b|write_text|write_bytes|writefile|appendfile|\bunlink|os\.remove|os\.rename|"
                         r"os\.replace|shutil\.|\.rename\(|\.truncate|\bopen\([^)]*\s(?:w|a|x|r\+|w\+|a\+)b?\)|"
                         r"\bprint\s*\{|\bsyswrite")
REDIRECT = re.compile(r"(?:^|[^<>-])>>?\|?\s*([^\s;&|<>()]+)")
SEGMENT_BREAK = re.compile(r"&&|\|\||[;|&\n]")
PREFIX_WORDS = {"sudo", "command", "env", "nohup", "xargs", "exec", "time", "nice"}


def collapse(token):
    """A path token with `//` and `/./` folded, a leading `of=` dropped."""
    token = token[3:] if token.startswith("of=") else token
    while "/./" in token or "//" in token:
        token = token.replace("/./", "/").replace("//", "/")
    return token


SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
RUNNERS = {"uv": "run", "poetry": "run", "pipenv": "run", "uvx": None, "pipx": "run"}
# lower case: the judged text is normalized to lower case (`tar -C` reads as `-c`, `wget -O` as `-o`)
VALUE_FLAGS = {"tar": ("-c", "--directory"), "unzip": ("-d",), "curl": ("-o", "--output"),
               "wget": ("-o", "--output-document")}
INLINE_SCRIPT = re.compile(r"""(?<![\w-])(?:python[0-9.]*|node|perl|ruby)(?:\s+-[^\s'"]+)*?\s+-[a-z]*[ce]\s+"""
                           r"""("(?:[^"\\]|\\.)*"|'[^']*'|\S+)""")
GIT_WRITERS = {"checkout", "reset", "restore", "clean", "rm", "mv", "stash", "apply", "am", "pull", "merge",
               "switch", "init", "clone"}
HEREDOC = re.compile(r"<<-?\s*([A-Za-z_][\w-]*)")


def flag_values(cmd, args):
    """The values given to the flags in VALUE_FLAGS for `cmd` (`-C dir`, `--directory=dir`, `-ddir`)."""
    found = []
    for i, a in enumerate(args):
        for flag in VALUE_FLAGS.get(cmd, ()):
            if a == flag and i + 1 < len(args):
                found.append(args[i + 1])
            elif a.startswith(flag + "="):
                found.append(a[len(flag) + 1:])
            elif len(flag) == 2 and a.startswith(flag) and len(a) > 2:
                found.append(a[2:])
    return found


def segment_writes(words, matches, folder, ancestors, depth):
    """True when one simple command (its words, normalized) writes to a path `matches` accepts."""
    while words and (words[0] in PREFIX_WORDS or re.match(r"^\w+=", words[0])):
        words = words[1:]
    if not words:
        return False
    cmd, args = os.path.basename(words[0]), [collapse(w) for w in words[1:]]
    if depth < 3 and cmd in SHELLS and "-c" in args:  # judge the script a shell is given
        return writes_to(" ".join(words[1:][args.index("-c") + 1:]), matches, folder, ancestors, depth + 1)
    if depth < 3 and cmd in RUNNERS:  # `uv run [options] <command>`: judge the command
        rest = args[1:] if RUNNERS[cmd] and args[:1] == [RUNNERS[cmd]] else args
        while rest and rest[0].startswith("-"):
            rest = rest[1:]
        return bool(rest) and writes_to(" ".join(rest), matches, folder, ancestors, depth + 1)
    plain = [a for a in args if not a.startswith("-")]
    if cmd in WRITE_COMMANDS | MOVE_COMMANDS | ATTR_COMMANDS and any(a.rstrip("/") in ancestors for a in plain):
        return True  # removing or moving a folder that holds what is guarded
    if folder is not None and cmd in MOVE_COMMANDS | TARGET_COMMANDS and len(plain) >= 2 and folder(plain[-1]) \
            and any(matches(a) for a in plain[:-1]):
        return True
    if any(matches(v) for v in flag_values(cmd, args)):
        return True
    if cmd == "ln" and len(plain) >= 2 and any(matches(a) for a in plain[:-1]):
        return True  # a link to a guarded file (hard or symbolic) would let a later write reach it by another name
    if not any(matches(a) for a in args):
        return False
    if cmd in WRITE_COMMANDS | MOVE_COMMANDS | ATTR_COMMANDS | {"touch", "mkdir"}:
        return True
    if cmd in TARGET_COMMANDS and plain and matches(plain[-1]):
        return True
    if cmd == "sed" and any(a.startswith("-i") or a.startswith("--in-place") for a in args):
        return True
    if cmd in ("perl", "ruby") and any(re.fullmatch(r"-[a-z]*i\S*", a) for a in args):
        return True
    if cmd == "dd" and any(w.startswith("of=") and matches(collapse(w)) for w in words[1:]):
        return True
    if cmd == "find" and find_writes(args):
        return True
    if cmd == "git" and "-c" in args and any(a in GIT_WRITERS for a in args):
        return True
    return False


def script_writes(code, matches):
    """True when script text makes a write call and names a path `matches` accepts."""
    return WRITE_CALLS.search(code) is not None and any(
        matches(collapse(w)) for w in re.split(r"[\s()\[\],;=+]+", code) if w)


def writes_to(command, matches, folder=None, ancestors=frozenset(), depth=0):
    """True when a Bash command writes to a path `matches(token)` accepts (the text is normalized first).
    `folder(token)`, when given, also accepts a cp/mv/install target folder holding a source with the file name
    `matches` looks for; `ancestors` are folders whose removal or move removes what is guarded."""
    text = normalized(re.sub(r"\\[ntr]", " ", command)) if depth == 0 else command
    if any(matches(collapse(m.group(1))) for m in REDIRECT.finditer(text)):
        return True
    if depth == 0:  # an inline script (`python -c "..."`, `node -e '...'`) is judged on its own text only
        for m in INLINE_SCRIPT.finditer(command):
            if script_writes(normalized(m.group(1)), matches):
                return True
    segments = SEGMENT_BREAK.split(text)
    skip_until = None
    for i, seg in enumerate(segments):
        if skip_until is not None:  # inside a heredoc body that an interpreter line already judged
            if seg.strip() == skip_until:
                skip_until = None
            continue
        words = seg.split()
        lead = [w for w in words if not (w in PREFIX_WORDS or re.match(r"^\w+=", w))]
        if lead and INTERPRETERS.match(os.path.basename(lead[0])):
            args = [collapse(w) for w in lead[1:]]
            if os.path.basename(lead[0]) in ("perl", "ruby") and any(re.fullmatch(r"-[a-z]*i\S*", a) for a in args) \
                    and any(matches(a) for a in args):
                return True  # an in-place edit of a named file
            marker = HEREDOC.search(seg)
            if marker:  # the script is the heredoc body, up to its terminator line
                body = []
                for later in segments[i + 1:]:
                    if later.strip() == marker.group(1):
                        break
                    body.append(later)
                skip_until = marker.group(1)
                if script_writes(" ".join(body), matches):
                    return True
            continue
        if segment_writes(words, matches, folder, ancestors, depth):
            return True
    return False


FIND_ACTIONS = ("-exec", "-execdir", "-ok", "-okdir")


def find_writes(args):
    """True for `find ... -delete`, or an -exec/-execdir/-ok/-okdir whose command is a write command."""
    if "-delete" in args:
        return True
    for i, a in enumerate(args):
        if a in FIND_ACTIONS and i + 1 < len(args) and os.path.basename(args[i + 1]) in FIND_WRITERS:
            return True
    return False


def projects_dir(root):
    return claude_dir(root) / "projects"


def transcript_token(root):
    """Accepts a normalized path token inside the real projects folder that names a `.jsonl` file, a glob or a
    folder (no file extension): `~/.claude/projects`, `$HOME/.claude/projects` (normalized to `home/...`), or the
    folder's absolute path. A `.claude/projects` under another folder is not the real one."""
    base = projects_dir(root)
    prefixes = {"~/.claude/projects", "home/.claude/projects", str(base).lower(), os.path.realpath(base).lower()}

    def matches(token):
        token = collapse(token)
        if not any(token == p or token.startswith(p + "/") for p in prefixes):
            return False
        tail = token.rstrip("/").rsplit("/", 1)[-1]
        return ".jsonl" in token or token.endswith(".meta.json") or "*" in token or \
            not re.search(r"\.[a-z0-9]{1,8}$", tail)
    return matches


def ledger_folder(cwd, root):
    """Accepts a target folder token that is `<improve_root>/state` of the repository at `cwd`."""
    rel = None
    if isinstance(cwd, str) and os.path.isdir(cwd):
        rules = load_sibling("rules_layer")
        top, main_tree = rules.git_layers(Path(cwd))
        if top is not None:
            project, _ = rules.project_file(main_tree or top)
            values, _ = rules.paths([user_layer(root), project])
            rel = (values["improve_root"][0].rstrip("/") + "/state").lower()

    def matches(token):
        token = collapse(token).rstrip("/")
        return rel is not None and (token == rel or token.endswith("/" + rel))
    return matches


def state_folders(path, root):
    """The `<improve_root>/state` folders for the repository that holds `path`: from its main worktree and its own
    toplevel, with improve_root from the user layer and the main worktree's project layer."""
    here = Path(path).parent
    while not here.exists() and here.parent != here:
        here = here.parent
    rules = load_sibling("rules_layer")
    top, main_tree = rules.git_layers(here)
    if top is None:
        return []
    base = main_tree or top
    project, _ = rules.project_file(base)
    values, _ = rules.paths([user_layer(root), project])
    rel = Path(values["improve_root"][0]) / "state"
    return [base / rel, top / rel]


def ledger_files(path, root):
    """The exemption file paths for the repository that holds `path` (state_folders)."""
    return [str(folder / LEDGER_NAME) for folder in state_folders(path, root)]


def rounds_token(token):
    """Accepts a normalized path token naming the review round ledger or the kept copies folder (or a file in it)."""
    token = collapse(token).rstrip("/")
    return any(name in token for name in ROUNDS_FILES) or ARCHIVE_SEGMENT.search(token) is not None


def rounds_path(real, root):
    """True when the real path is the round ledger or inside the kept copies folder of its repository."""
    low = real.lower()
    if os.path.basename(low) not in ROUNDS_FILES and ARCHIVE_SEGMENT.search(low.replace(os.sep, "/")) is None:
        return False
    return any(any(same_path(real, str(f / n)) for n in ROUNDS_FILES) or inside(real, str(f / ARCHIVE_NAME))
               for f in state_folders(real, root))


JUDGEMENT_REASON = ("[devenv] Denied: this call names a guarded path (a session transcript, the review exemption "
                    "file or round ledger, the baseline state, an agent definition or the lane ledger) and could not be judged, so it "
                    "is refused. "
                    "Report the command to the user; a defect of the guard is not a reason to work around it.")
# The user's ~/.claude spelled as a command may spell it, and the names of the guarded files that live elsewhere.
GUARDED_NEEDLES = ("~/.claude", "$home/.claude", "${home}/.claude", "review-exemptions", "devenv-baseline",
                   ROUNDS_NAME, RUNNING_NAME, ARCHIVE_NAME)


def guarded_text(tool, tool_input, root=None):
    """True when the call's command or path names something the evidence guard watches: the user's ~/.claude
    (`~/`, `$HOME/`, its absolute path), the review exemption file or the baseline state. A refusal on a failed
    judgement is kept to these, so a project's own `.claude/` folder and plain commands elsewhere are never stopped
    by a defect of the guard."""
    text = tool_input.get("command") if tool == "Bash" else tool_input.get("file_path")
    text = text if isinstance(text, str) else ""
    claude = claude_dir(root)
    needles = GUARDED_NEEDLES + ("home/.claude", str(claude).lower(), os.path.realpath(claude).lower())
    # also the text with quotes, `$` and braces dropped, so `"$HOME"/.claude` and `~/".claude"` are seen
    return any(n in variant for variant in (text.lower(), normalized(text)) for n in needles)


GATE_FILES_REASON = ("[devenv] Denied: the Agent gate reads the baseline state and the agent definitions the "
                     "baseline placed, so a tool call may not change them. Change them with /devenv:setup, or by "
                     "hand outside the session.")
BASELINE_STATE = "devenv-baseline.json"


def claude_prefixes(root):
    claude = claude_dir(root)
    return {"~/.claude", "home/.claude", str(claude).lower(), os.path.realpath(claude).lower()}


def ancestors_of(root, *parts):
    """Folder spellings whose removal or move takes `<claude>/<parts>` with it: the home, the claude folder and
    the folders down to it."""
    found = {"~", "home", str(Path.home()).lower()}
    for prefix in claude_prefixes(root):
        found.add(prefix)
        here = prefix
        for part in parts:
            here = here + "/" + part
            found.add(here)
    return frozenset(found)


def gate_agents(root):
    """The file names of the agent definitions the baseline placed, when the Agent gate is on (an unreadable
    state counts as on); else an empty set."""
    hook_agent = load_sibling("hook_agent")
    try:
        on = hook_agent.gate_on(claude_dir(root))
    except hook_agent.Skip:
        on = True
    if not on:
        return set()
    _, groups = load_sibling("baseline_sync").read_manifest(SCRIPTS_DIR.parent / "baseline")
    return {t.split("/", 1)[1].lower() for t in groups if t.startswith("agents/") and t.endswith(".md")}


def gate_token(root, names):
    prefixes = claude_prefixes(root)

    def matches(token):
        token = collapse(token).rstrip("/")
        if BASELINE_STATE in token:
            return True
        return any(token == f"{p}/agents/{n}" for p in prefixes for n in names)
    return matches


LINK_REASON = ("[devenv] Denied: this path is a hard link to a guarded file (the baseline state, an agent definition "
               "the baseline placed, the plugin install record, the user rules file or the lane ledger), so writing "
               "it changes that file. Remove the link outside the session.")


def guarded_inodes(root) -> set:
    """(device, inode) of the small guarded files a hard link could reach: the baseline state, the agent definitions
    the baseline placed, the plugin install record, the user rules file, and the lane ledger folder's files."""
    claude = claude_dir(root)
    files = [claude / "state" / BASELINE_STATE, claude / "plugins" / "installed_plugins.json", user_layer(root),
             claude / "scripts" / ENGINE_NAME]
    lanes = lanes_dir(root)
    if lanes.is_dir():
        files += [p for p in lanes.rglob("*") if p.is_file()]
    try:
        files += [claude / "agents" / name for name in gate_agents(root)]
    except Exception:  # the gate's state cannot be read: the other files still count
        pass
    found = set()
    for path in files:
        try:
            st = os.stat(path)
        except OSError:
            continue
        found.add((st.st_dev, st.st_ino))
    return found


def linked_to_guarded(path, root, cache) -> bool:
    """True when `path` is an existing regular file with more than one name whose inode is a guarded file's: a
    hard link made before the guard saw it. `cache` keeps the guarded set for one call."""
    if not isinstance(path, str) or not path or "\x00" in path:
        return False
    try:
        st = os.stat(os.path.expanduser(collapse(path)))
    except (OSError, ValueError):
        return False
    if st.st_nlink < 2 or not stat.S_ISREG(st.st_mode):
        return False
    if "inodes" not in cache:
        cache["inodes"] = guarded_inodes(root)
    return (st.st_dev, st.st_ino) in cache["inodes"]


PLUGINS_REASON = ("[devenv] Denied: the plugin install record ~/.claude/plugins/installed_plugins.json and the "
                  "installed plugin code under ~/.claude/plugins/cache/ are what every hook and the entry script run, "
                  "so a tool call may not change them. Use `claude plugin install`, `update` or `uninstall`.")


def plugin_token(root):
    """Accepts a normalized path token naming the install record or anything in the plugin cache."""
    bases = {p + "/plugins" for p in claude_prefixes(root)}

    def matches(token):
        token = collapse(token).rstrip("/")
        return any(token == b + "/installed_plugins.json" or token == b + "/cache" or token.startswith(b + "/cache/")
                   for b in bases)
    return matches


LANES_REASON = ("[devenv] Denied: the lane ledger folder ~/.claude/state/lanes (the ledger, the start markers and the "
                "stop counts) is evidence the Stop hook's lane check reads, written only by the engine. Change rows "
                "with `~/.claude/scripts/devenv_engine.py lanes add|defer|done|drop`.")
SUBAGENT_LANES_REASON = ("[devenv] Denied: a subagent may not change the lane ledger; the main session adds, defers, "
                         "drops, marks done and sets the baseline. `lanes table` and `lanes check` are allowed here.")


def lanes_dir(root):
    return claude_dir(root) / "state" / "lanes"


def lanes_token(root):
    """Accepts a normalized path token in the lane ledger folder (or the folder itself)."""
    bases = {p + "/state/lanes" for p in claude_prefixes(root)}

    def matches(token):
        token = collapse(token).rstrip("/")
        return any(token == b or token.startswith(b + "/") for b in bases)
    return matches


ENGINE_REASON = ("[devenv] Denied: the fixed entry script ~/.claude/scripts/devenv_engine.py runs every project's gates "
                 "and checks, so a tool call may not change it. /devenv:setup places it; change it by hand outside "
                 "the session.")
HOOK_STATE_REASON = ("[devenv] Denied: the hooks' own state is written only by the hooks, so a tool call may not change "
                     "it: the context stop's block counts (~/.claude/state/context-guard), the Agent gate's off-notice "
                     "markers (~/.claude/state/agent-gate-off) and the return gate's once-only markers (the plugin data "
                     "folder's handback/).")
ENGINE_NAME = "devenv_engine.py"
HOOK_STATE_FOLDERS = ("context-guard", "agent-gate-off")  # under <claude>/state
HANDBACK = "handback"  # under <claude>/plugins/data/<plugin data folder>


def engine_token(root):
    """Accepts a normalized path token naming the fixed entry script (a glob in its folder that it fits too)."""
    bases = {p + "/scripts" for p in claude_prefixes(root)}

    def matches(token):
        token = collapse(token).rstrip("/")
        return any(token.startswith(b + "/") and "/" not in token[len(b) + 1:]
                   and fnmatch.fnmatch(ENGINE_NAME, token[len(b) + 1:]) for b in bases)
    return matches


def data_folders(root) -> list:
    """The names (lower case) of the plugin data folders that hold a handback folder."""
    data = claude_dir(root) / "plugins" / "data"
    try:
        return [d.name.lower() for d in data.iterdir() if (d / HANDBACK).is_dir()]
    except OSError:
        return []


def hook_state_token(root):
    """Accepts a normalized path token in a hook state folder: <claude>/state/context-guard, <claude>/state/
    agent-gate-off, or <claude>/plugins/data/<folder>/handback (or the folder itself)."""
    bases = {p + "/state/" + f for p in claude_prefixes(root) for f in HOOK_STATE_FOLDERS}
    data = {p + "/plugins/data" for p in claude_prefixes(root)}

    def matches(token):
        token = collapse(token).rstrip("/")
        if any(token == b or token.startswith(b + "/") for b in bases):
            return True
        for d in data:
            if token.startswith(d + "/"):
                parts = token[len(d) + 1:].split("/")
                if len(parts) >= 2 and parts[1] == HANDBACK:
                    return True
        return False
    return matches


def hook_state_ancestors(root):
    """Folders whose removal or move takes a hook state folder or the entry script with it."""
    found = set(ancestors_of(root, "plugins", "data")) | ancestors_of(root, "scripts")
    for f in HOOK_STATE_FOLDERS:
        found |= ancestors_of(root, "state", f)
    found |= {p + "/plugins/data/" + d for p in claude_prefixes(root) for d in data_folders(root)}
    return frozenset(found)


def hook_state_path(real, root) -> bool:
    """True when the real path is in a hook state folder (hook_state_token's places)."""
    claude = claude_dir(root)
    if any(inside(real, str(claude / "state" / f)) for f in HOOK_STATE_FOLDERS):
        return True
    data = claude / "plugins" / "data"
    if not inside(real, str(data)):
        return False
    rel = os.path.realpath(real)[len(os.path.realpath(data).rstrip(os.sep)) + 1:].split(os.sep)
    return len(rel) >= 2 and rel[1].lower() == HANDBACK


LANES_READS = {"table", "check", "watch"}
RUNS_CODE = re.compile(r"^(python[0-9.]*|uv|uvx|pipx|poetry|pipenv)$")


SUBAGENT_REVIEW_REASON = ("[devenv] Denied: a subagent may not record a review round; the main session records each "
                          "verdict. `review status` is allowed here.")
REVIEW_READS = {"status"}


def lanes_change(command):
    """True when a Bash command may run a lane ledger change (engine_change with the `lanes` command)."""
    return engine_change(command, "lanes", "lane_ledger", set(load_sibling("lane_ledger").MUTATING), LANES_READS)


def review_change(command):
    """True when a Bash command may record a review round (engine_change with the `review` command)."""
    return engine_change(command, "review", "review_rounds", {"record"}, REVIEW_READS)


def engine_change(command, entry_command, script, mutating, reads):
    """True when a Bash command may run a change of the engine command `entry_command`. Through the fixed entry
    (`devenv_engine.py [--gate ...] <entry_command> <command>`, its flags skipped) only a literal read command passes,
    so a variable, a command substitution or an xargs placeholder in that place is refused. The script itself
    (`<script>.py`) is refused with a change command after it, or whenever an interpreter runs in the command and no
    read command follows it (`runpy.run_path`). Not caught: a whole command held in a variable or built in a script
    file."""
    words = [w for w in WORD_BREAK.split(normalized(command)) if w]
    def runs_script(before):  # the word before names the program that runs this file: an interpreter or runpy
        return bool(RUNS_CODE.match(os.path.basename(before))) or "run_path" in before or before in SHELLS
    for i, word in enumerate(words):
        name = os.path.basename(word)
        after = words[i + 1] if i + 1 < len(words) else ""
        if name.startswith("devenv_engine"):
            j = i + 1
            while j < len(words) and words[j].startswith("-"):  # the entry's own flags (`--gate`) come first
                j += 1
            if words[j:j + 1] == [entry_command] and (words[j + 1] if j + 1 < len(words) else "") not in reads:
                return True
        elif script in name and name.endswith(".py") and (after in mutating or (
                runs_script(words[i - 1] if i else "") and after not in reads)):
            return True
    return False


def evidence_hit(tool, tool_input, root, cwd=None):
    """3 for a change to a session transcript (a subagent meta file included), 4 for a change to the review exemption
    file, 5 for a change to what the Agent gate reads (the baseline state, the agent definitions the baseline
    placed), 6 for a change in the lane ledger folder, 10 for a change to the review round ledger or its kept copies,
    else 0."""
    if tool == "Bash":
        command = tool_input.get("command") or ""
        if writes_to(command, transcript_token(root), ancestors=ancestors_of(root, "projects")):
            return 3
        if writes_to(command, lanes_token(root), ancestors=ancestors_of(root, "state", "lanes")):
            return 6
        if writes_to(command, plugin_token(root), ancestors=ancestors_of(root, "plugins")):
            return 8
        anc = hook_state_ancestors(root)
        if writes_to(command, engine_token(root), ancestors=anc - ancestors_of(root, "plugins", "data")):
            return 12
        if writes_to(command, hook_state_token(root), ancestors=anc):
            return 13
        cache = {}
        if writes_to(command, lambda token: linked_to_guarded(token, root, cache)):
            return 9
        if writes_to(command, lambda token: LEDGER_NAME in token, ledger_folder(cwd, root)):
            return 4
        if writes_to(command, rounds_token, ledger_folder(cwd, root)):
            return 10
        names = gate_agents(root)
        anc = ancestors_of(root, "state") | (ancestors_of(root, "agents") if names else frozenset())
        return 5 if writes_to(command, gate_token(root, names), ancestors=anc) else 0
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not path or "\x00" in path:  # no file has a NUL in its name
        return 0
    real = os.path.realpath(path)  # a link to a transcript is the transcript
    if real.lower().endswith((".jsonl", ".meta.json")) and inside(real, str(projects_dir(root))):
        return 3
    if inside(real, str(lanes_dir(root))):
        return 6
    if same_path(real, str(claude_dir(root) / "scripts" / ENGINE_NAME)):
        return 12
    if hook_state_path(real, root):
        return 13
    if linked_to_guarded(path, root, {}):
        return 9
    plugins = claude_dir(root) / "plugins"
    if same_path(real, str(plugins / "installed_plugins.json")) or inside(real, str(plugins / "cache")):
        return 8
    if LEDGER_NAME in (os.path.basename(path).lower(), os.path.basename(real).lower()) and any(
            same_path(real, f) for f in ledger_files(real, root)):
        return 4
    if rounds_path(real, root):
        return 10
    claude = claude_dir(root)
    if same_path(real, str(claude / "state" / BASELINE_STATE)):
        return 5
    if inside(real, str(claude / "agents")) and os.path.basename(real).lower() in gate_agents(root) \
            and same_path(os.path.dirname(real), str(claude / "agents")):
        return 5
    return 0


GUARD_REASON = ("[devenv] Denied: lean mode state belongs to the user and this call would change it. "
                "Keep working within the lean limits.")
BASH_GUARD_REASON = (GUARD_REASON + " This command was judged to end lean mode: it names the state tool "
                     "together with the words for that.")


def expand_braces(text):
    """`pre{a,b}post` -> `preapost prebpost`, innermost lists first, at most BRACE_ROUNDS lists."""
    for _ in range(BRACE_ROUNDS):
        m = BRACE_LIST.search(text)
        if m is None:
            break
        pre, alts, post = m.groups()
        text = text[:m.start()] + " ".join(pre + alt + post for alt in alts.split(",")) + text[m.end():]
    return text


def normalized(command):
    """Command text with line continuations joined, lower case, brace lists expanded, and quotes, `$`,
    backslashes, backticks, braces and commas dropped."""
    text = command.replace("\\\r\n", "").replace("\\\n", "").lower()
    return DROPPED.sub("", expand_braces(text))


def lean_off_command(command):
    """True when the normalized command names the state tool and has the words `lean` and `off`. Deliberately
    coarse: the words may sit in another command of the same line (accepted false positive)."""
    text = normalized(command)
    words = set(WORD_BREAK.split(text))
    return STATE_STEM in text and "lean" in words and "off" in words


def guard_hit(tool, tool_input, root):
    if tool == "Bash":
        command = tool_input.get("command")
        if not isinstance(command, str):
            raise ValueError("Bash input has no command string")
        # known limit: a shell that changes the state file directly is not recognized here (docstring)
        return lean_off_command(command)
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not path:
        raise ValueError(f"{tool} input has no file_path string")
    return same_path(path, str(state_file(root)))


def decide(data, root):
    """(output dict or None, event counters or None, lean_on) for one PreToolUse input."""
    tool = data.get("tool_name")
    if tool not in TOOLS:
        return None, None, None
    agent = data.get("agent_id")
    if tool == "Read" and isinstance(agent, str) and agent:  # the lean-off guard covers subagents too
        return None, None, None
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        raise ValueError("tool_input is not an object")
    # transcripts and the exemption file are guarded whether lean mode is on or off, in subagents too
    try:
        hit = evidence_hit(tool, tool_input, root, data.get("cwd")) if tool != "Read" else 0
    except Exception as exc:  # a judgement that fails on a guarded path refuses; anything else goes on
        if guarded_text(tool, tool_input, root):
            return deny(JUDGEMENT_REASON + f" ({type(exc).__name__})"), {"guard": 3, "unknown": 0}, None
        print(f"hook_read: evidence judgement failed ({type(exc).__name__}: {exc}); the call names no guarded "
              f"path and goes on", file=sys.stderr)
        hit = 0
    if hit == 3:
        return deny(BASH_TRANSCRIPT_REASON if tool == "Bash" else TRANSCRIPT_REASON), {"guard": 3, "unknown": 0}, None
    if hit == 4:
        return deny(LEDGER_REASON), {"guard": 4, "unknown": 0}, None
    if hit == 5:
        return deny(GATE_FILES_REASON), {"guard": 5, "unknown": 0}, None
    if hit == 6:
        return deny(LANES_REASON), {"guard": 6, "unknown": 0}, None
    if hit == 8:
        return deny(PLUGINS_REASON), {"guard": 8, "unknown": 0}, None
    if hit == 9:
        return deny(LINK_REASON), {"guard": 9, "unknown": 0}, None
    if hit == 10:
        return deny(ROUNDS_REASON), {"guard": 10, "unknown": 0}, None
    if hit == 12:
        return deny(ENGINE_REASON), {"guard": 12, "unknown": 0}, None
    if hit == 13:
        return deny(HOOK_STATE_REASON), {"guard": 13, "unknown": 0}, None
    # a subagent may read the lane ledger but not change it (agent_id is the only sign of a subagent call)
    if tool == "Bash" and isinstance(agent, str) and agent and lanes_change(tool_input.get("command") or ""):
        return deny(SUBAGENT_LANES_REASON), {"guard": 7, "unknown": 0}, None
    # only the main session records a review round, as only it adds lane rows; `review status` is a read
    if tool == "Bash" and isinstance(agent, str) and agent and review_change(tool_input.get("command") or ""):
        return deny(SUBAGENT_REVIEW_REASON), {"guard": 11, "unknown": 0}, None
    # the context stop hook's settings are guarded whether lean mode is on or off, in subagents too
    section = settings_hit(tool, tool_input, root, data.get("cwd")) if tool != "Read" else None
    if section is not None:
        plain, bash = SECTION_REASONS[section]
        return deny(bash if tool == "Bash" else plain), {"guard": 2, "unknown": 0}, None
    if tool != "Read" and not guard_hit(tool, tool_input, root):
        return None, None, None
    cwd, session = data.get("cwd"), data.get("session_id")
    status = load_sibling("devenv_state").lean_status(cwd, session if isinstance(session, str) else None,
                                                      root=root, strict=True)
    if status.get("scope") == "unknown":
        message = (f"[devenv] lean mode state unreadable ({status.get('error')}); lean enforcement skipped "
                   f"for this {tool} call.")
        return {"systemMessage": message}, {"guard": 0, "unknown": 1}, None
    if status.get("on") is not True:
        return None, None, False
    if tool == "Read":
        out, counters = read_decision(tool_input, cwd, root)
        return out, counters, True
    return deny(BASH_GUARD_REASON if tool == "Bash" else GUARD_REASON), {"guard": 1, "unknown": 0}, True


def main(argv=None):
    try:
        parser = Parser(prog="hook_read.py", description="devenv PreToolUse hook (Read, Write, Edit, Bash)")
        parser.add_argument("--root", default=None, help="state and ~/.claude stand-in for tests and replay")
        args = parser.parse_args(argv)
    except ArgumentError as exc:
        print(f"hook_read: {exc}", file=sys.stderr)
        return 1
    raw = sys.stdin.read()
    try:
        data = json.loads(raw)
    except ValueError as exc:
        print(f"hook_read: stdin is not JSON ({exc}); call passed unchecked", file=sys.stderr)
        return 1
    if not isinstance(data, dict):
        print("hook_read: stdin is not a JSON object; call passed unchecked", file=sys.stderr)
        return 1
    try:
        out, counters, lean_on = decide(data, args.root)
    except ValueError as exc:
        print(f"hook_read: unexpected input ({exc}); call passed unchecked", file=sys.stderr)
        return 1
    if counters is not None:
        load_sibling("events").record("read_deny", lean_on=lean_on, root=args.root, **counters)
    if out is not None:
        print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
