#!/usr/bin/env python3
"""PreToolUse hook for Read, Write, Edit and Bash: large Read denial and the lean-off guard.

Reads one PreToolUse input (JSON) on stdin. The large Read denial acts only in a project or session where lean mode is
on (devenv_state.lean_status, strict, for the input's `cwd` and `session_id`: on by default, off only where the user
recorded `on: false`); the guards below act in every project.

- Read (main thread only: a subagent call, with `agent_id` in the input, passes): a text file over
  `read_bytes` or `read_lines` (rules_layer.limits) passes only when `allow_large` is not true, `limit` (2000 when
  missing, the harness default) is at most `read_lines`, and the lines `offset` (from 1) and `limit` select are at
  most `read_bytes` bytes, counted in the same single scan that counts the file's lines. Files under the handoffs
  folder and binary files (a NUL byte in the first 8 KiB) pass. The reason names the size, the offset/limit way to
  read a part and delegation; it never says how to turn enforcement off. For a whole Read (no `offset`, no `limit`)
  of a text a subagent wrote (lane_text.py) the reason starts with the way to its digest (`cat`, up to
  lane_text.CAT_BYTES bytes) or to its outline and its end, and offers no larger range (lane_refusal), except in a turn
  where the user asked for a whole text.
- List of the texts subagents wrote (lean mode on or off): the path of a subagent's Write or Edit of a `.md` or `.txt`
  file that passed is added to `<state>/lane-files/` (note_lane_file, lane_text.note) once the judgement is over; a
  failure there changes nothing.
- Report turn (main thread Read only, before the judgement above): while hook_prompt.py's marker
  `<state>/report-turn/<session_id>.json` is less than REPORT_TURN_SECONDS old, a Read passes on only when the
  session's read plan `<state>/read-plan/<session_id>.json` (handoff_state.py --resume) names it: a range of a
  planned file under the handoffs folder (a handoff or its long-line file) or directly in a repository's
  `.devenv-handoff/sessions/` (project_handoff) that holds the whole offset/limit span, or a planned rules file.
  Anything else is denied with REPORT_TURN_REASON (counter `report_turn` 1). When the plan is missing, unreadable,
  or a planned file's size or mtime differs from the plan, a Read under the handoffs folder, or of a
  `.devenv-handoff/sessions/` file of the project the call's folder is in, that project's `.git` being a folder
  (own_handoff), takes the ordinary judgement instead and anything else is still denied. A marker that cannot be
  read (a FIFO, a folder, broken JSON) counts as no marker. `<state>` is the --root folder, else
  devenv_state.default_root(): the folder the writers use. A Bash read is outside this judgement.
- Lean-off guard (lean mode on, off or unreadable, main thread and subagents): a Write or Edit of the lean state
  file is denied, and so is a
  Bash command whose normalized text names the state tool (the stem `devenv_stat`, so `devenv_stat?.py`,
  `DEVENV_STATE.PY` and `python -m devenv_state` count) and has both `lean` and `off` as words anywhere.
  Normalizing joins line continuations, lower-cases, expands brace lists (`of{f,}`) and drops quotes, `$`,
  backslashes, backticks, braces and commas, so a line continuation between `lean` and `off`, `$'off'` and
  `"LEAN" 'Off'` count. The words need not belong to the same command, so a harmless command that has all
  three (a grep of the state tool for the text `lean off`) is denied too, with a reason that says it was
  judged a lean-mode end.
  `dev off`, `lean status`, `lean on` and words that merely contain `off` pass. A shell that changes the state
  file directly (redirection, rm, mv, cp) is refused by the hook state guard below (counter `guard` 13). Not caught
  (accepted limit): names or words built at run time (variables, globs other than the stem, another file name) and
  code an interpreter builds at run time. The user's own lean-off skill line runs without this hook.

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
  its Bash words are `project-off`, `agent-gate`, `lane-check` and `lane-idle`. Counter `guard` 2.
  The `## dispatch-check` section (the order checks the Agent gate runs; Bash words `dispatch-check`, `command`) and
  the `## review-rounds` section (the round cap; Bash words `review-rounds`, `rounds`) are guarded the same way.
  Counter `guard` 2.
  The `## cross-verify` section (the two reviewers of /devenv:cross-verify and the allow list of reads outside their
  work folder; Bash words `cross-verify` and the allow-list key of that section) is guarded the same way. Counter
  `guard` 2.

- Evidence guard (lean mode on or off, main thread and subagents): session transcripts and the review exemption
  file are evidence the engine's checks rely on, so a tool call may not change them.
  - Transcripts: a Write or Edit of a `.jsonl` file or a subagent `.meta.json` file under the projects folder
    (~/.claude/projects/, subagent transcripts included), judged on the real path so a link to a transcript counts, and a Bash command that
    writes there: a redirection (`>`, `>>`) or `tee` onto it, `sed -i`, `mv` with it at either end,
    `cp`/`install`/`ln`/`rsync` with it as the target, `rm`, `truncate`, `shred`, `find ... -delete` or `-exec` with
    a write command, `perl -i` or `ruby -i`. A Bash path counts when, with `//` and `/./` folded, it starts with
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
    that name into `<improve_root>/state/` of the working folder's repository, or removes or moves (or changes the
    permissions of) `<improve_root>/state` or `<improve_root>` of that repository (ledger_ancestors). The engine's
    `exempt-record` command names no such path, so it passes.
  - Review round ledger: a Write or Edit of `<improve_root>/state/review-rounds.tsv`, of the running rounds file
    `review-running.tsv` beside it (and the Agent gate's lane record `lane-units.tsv`, guarded the same way), or of
    anything under `<improve_root>/state/review-archive/` (the kept verdict
    copies), found as for the exemption file, and a Bash command that writes to a path named `review-rounds.tsv` or
    `review-running.tsv` or with a `review-archive` folder in it in the ways
    above, or copies or moves a file of that name into `<improve_root>/state/`, or removes or moves the folders above
    as for the exemption file (counted as `guard` 4, which is judged first). The engine's `review` command names
    no such path, so it passes. Counter `guard` 10.
  - Cross-verify runner ledger: in every session, main or subagent, a Write or Edit of a file whose name (as given or
    as its real path) ends in `-xv-ledger.jsonl` (XV_FILE: the runner's hash-chained ledger, which `review record`
    checks a second judgment on the outside review tool against), in any folder, and a Bash command that writes to a
    path whose last part is such a name, or a glob whose part after `-xv-` can match `ledger.jsonl`, in the ways
    above. Reading passes, a copy out included; the runner writes it from its own process. The runner's stage outputs
    are not guarded (a verdict is checked by hash, and the skill renames an output it did not accept). Counter
    `guard` 21.
  - Entry script and hook state: a Write or Edit of the fixed entry script ~/.claude/scripts/devenv_engine.py
    (counter `guard` 12), or of anything under ~/.claude/state/context-guard/ (the context stop's block counts),
    ~/.claude/state/agent-gate-off/ and ~/.claude/state/agent-naming-off/ (the Agent gate's once-per-session notice
    markers), ~/.claude/state/evidence-seal/ (the
    seals the stop compares the evidence files against, evidence_seal.py), ~/.claude/state/lane-files/ (the list of the
    texts subagents wrote, lane_text.py), the lean state file
    ~/.claude/state/lean-mode.json (lean mode on or off; `devenv_state.py lean on` names no such path and passes; a
    copy, move, install, sync or unpack whose target is the state folder itself is refused whatever its source, with
    the reason HOOK_STATE_FOLDER_REASON, while a target written out to its file name is judged by that name:
    state_folder_token) or
    <plugin data folder>/handback/ (the
    return gate's once-only markers, any folder under ~/.claude/plugins/data/) (counter `guard` 13), and a Bash
    command that writes there or removes or moves those folders or a folder above them, in the ways above (a glob in
    the scripts folder that fits the entry script's name counts). The hooks write these files themselves, and
    /devenv:setup places the entry script from its own script, so no tool call of theirs names these paths.
  - Review rounds from a subagent: a Bash call with `agent_id` whose command runs `devenv_engine.py review record`
    (or any word there but `status`) or `review_rounds.py record` is denied, as for lane changes. Counter `guard` 11.
  - Order seals: a Write or Edit of anything under `<improve_root>/state/dispatch-seal/` (the seals `dispatch
    order` writes and the closed markers `dispatch close` writes, dispatch_check.py), found as for the exemption file,
    and a Bash command that writes to a path with a `dispatch-seal` folder in it in the ways above (a glob in the
    part after a `state` folder that fits `dispatch-seal` counts), or removes or moves the folders above as for the exemption file, or that
    changes into the seal folder, a `state` folder or an improve root with `cd`/`pushd` and writes (cd_seal_write).
    The engine's `dispatch` command names no such path, so it passes. Counter `guard` 14.
  - Removals that name no guarded file (TD-062, state_wipe): a glob that fits a guarded name in `<improve_root>/state`,
    `find -delete` or `-exec <write>` from a start at, under or above the improve root, `git clean`, `git stash -a`,
    `xargs <write>` fed from those folders and `rsync` into them, refused with the guard (4, 10, 14) of what they reach.
  - Orders from a subagent: a Bash call with `agent_id` whose command runs `devenv_engine.py dispatch` with anything
    but a literal `audit` after it, or `dispatch_check.py` with `order` or `close` (or run by an interpreter), is
    denied, as for lane changes, and so is `-m dispatch_check`, `runpy.run_module`, an import of the module, the
    script fed to standard input, and a variable or command substitution in the entry's command place. The one
    exception is a single plain command whose words hold `order` and `--dry-run` and no `close` or `--reseal…`
    word, or `plan` and a `--dry-run` no option takes as its value (dispatch_dry_run; the module and standard input
    forms have none). Counter `guard` 15.
    In guards 7, 11 and 15 a redirection and its word (`2>&1`, `>/dev/null`, `>| f`, `<<< x`, `3<&0`, `&>f`) are skipped
    wherever they stand, the entry's command word may stand anywhere after it in the same simple command, and a word
    built at run time in the entry's command place (`$`, a backtick, a glob, braces) is refused (entry_word_unsure).
  - Closed list (main decision 16, order hookfalse): a subagent Bash command is refused where a guarded name acts: an
    evidence name (the seal folder, `<improve_root>/state`, a record file in it, a verdict file) or an engine script in
    what it runs, an evidence name in what it writes, either in text piped into those (acting_places). A read, a
    mention, a commit message or a glob that reaches no guarded place passes; READERS is the one table of what only
    reads. Counter `guard` 14. A name python code folds from constant pieces (folded_strings) and one reached through a link
    (link_named) count. A review tier's verdict heredoc (verdict_split, review_tier) skips guards 7, 11 and 15: its body
    is data, and what follows it is judged as a call of its own.
  - Verdicts from an implementation tier: a Write or Edit of a records-area verdict file (`<key>-verdict.md`,
    `.r<N>.md`, as the name written or of the real path; in_records, for the path as written and its real path) by a
    subagent whose type's definition sets `devenv-requires-order-line` is denied. Counter `guard` 16.
  - Verdicts taken away by folder or glob (order recdel): a subagent's `rm`, `mv` or plain `trash` of a folder that holds
    a verdict file of its repository's records areas, or of a glob that gives one, is denied in the scope of the closed
    list, when the command is of a form records_wipe reads for certain; every other form passes (wipe_unsure). Counter
    `guard` 22.
  - Where a command stands (order guardhole): a Bash call every other rule passed is asked once more by the evidence
    guards, for its write redirections and the commands of a closed table (PLAIN_FORMS) that stand in a folder that is
    certain, a `cp` of a tree by where its content lands (standing_acts, standing_hit). What is not read for certain is
    not asked.
  - Detached runs (order wrapguard): a Bash call that names run_detached.py is asked first as the plain call it stands
    for, `>LOG && cd DIR && COMMAND` (without_detached), by every rule here, then as it is written.
  - Installed clone (order liveinstall): while the user layer holds `## live-install` (rules_layer.live_install), a Bash
    call every other rule passed that moves the clone it names, or installs a plugin from it, goes on only as a
    `checkout --detach <commit>` alone, to a commit with a green live record (install_refusal). Reads, `fetch` and any
    command not known to aim at the clone keep their answer. Counter `guard` 23. The section itself is guarded as those
    above are (Bash word `live-install`).
  - Teammates: a teammate's agent_type is its lane name, so for a call with an agent_id whose agent_type finds no
    definition (an empty agent_type included) the customAgentType of its meta file (agent_def.meta_type) names the
    type that guards 14 and 16 and the verdict heredoc exemption look at. No meta file, or one that cannot be read,
    leaves the call untyped.
  - A subagent call is judged within TIME_LIMIT seconds of processor time (SIGPROF, POSIX) and WALL_LIMIT seconds on
    the clock (SIGALRM, POSIX); a judgement that raises or runs out of either, and input it cannot read, deny the call
    (judged). Counter `guard` 17. A main session call is judged as before.
  Data is not judged (C-79): in a command this reader fully follows (simple_form), comments (a `#` where bash starts
  a word) are taken out first, and so are quoted strings that hold whitespace but no separator when a quote reader
  takes them (`echo`, `printf`, `grep`, `egrep`, `fgrep`, `rg` without `--pre`, or a data reader; a quoted string
  that may name a guarded path keeps its text: keeps_text), and a heredoc body or here-string a data reader takes
  (`cat`, `tee`, python: data_ops); the body of a quoted-word heredoc `cat` or `tee` takes is data in any command,
  unless it names a guarded place (literal_data_cut). Nothing is taken out of a command with a group (`(`, `{`, `if`,
  `for` ...) or
  one that renames a command or changes PATH. Any other quoted string, heredoc body or here-string (git's and gh's
  included) is judged as written. A command with `$(`, `$[`, `${`, `$'`, a backtick, an escaped blank or
  `((`, a shell, `source` or `eval` word anywhere, a command word built at run time (`$`, a glob, braces, zsh's `=`)
  or `.`, a heredoc or here-string next to such a word anywhere, or a heredoc, comment or quote this reader cannot
  follow is judged whole, as before, with the text it pipes into a shell added. The lane and review round checks
  from a subagent read quoted strings and comments as written (ledger_text), and also refuse `run_path` with the
  ledger script named outside a python heredoc body. A hard link is judged from the input's folder.
  A harmless word beside a command (order namerule): a call the evidence, settings or lean-off guard refuses is asked
  once more without its harmless words (without_words: an assignment to FREE_NAME or, standing alone, SHORT_NAME, a `[`,
  a `test`, a `printf`) and without the text it only saves to a `.md` note (without_notes). It passes when what is left
  passes this hook by itself and every command of it is a read or a python script run (freed_form, harmless); a call
  with any other program stays refused. The closed list and guards 7, 11, 15 and 22 read the call as written.
  A judgement that fails (a defect here) refuses a call whose command or path names a guarded place (the user's
  `~/.claude` as `~/`, `$HOME/` or its absolute path, `review-exemptions`, `devenv-baseline`, the --root folder)
  and lets any other call, a project's own `.claude/` included, go on with one stderr line.
  Not caught (accepted limit): paths built at run time, a relative name behind a `cd` that is not certain, a
  program on no list of writers, code an interpreter runs (`python -c`, `node -e`, a python heredoc, runpy inside a
  heredoc), shell code handed to another program in a quoted string with no separator (`ssh`, `awk`, `osascript`, a
  git alias,
  `find -exec`, and any other program that runs shell code), process substitution, a script file written and then
  run by a later call, tools other than Write, Edit and Bash, and sessions without this hook. Recorded with counter
  `guard` 3 (transcript) and 4 (exemption file).

Lean state that cannot be read (`unknown`) is judged as on: a Read is judged as with lean mode on and the answer
carries a visible `systemMessage`, with an event. Each denial and each unknown state is recorded with events.record("read_deny", ...)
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
import ast
import fnmatch
import functools
import importlib.util
import json
import math
import os
import re
import shlex
import signal
import stat
import sys
import threading
import time
import warnings
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
STATE_STEM = "devenv_stat"  # the state tool's name without its last letter, so `devenv_stat?.py` matches too
# an innermost `{a,b}` list (its word: expand_braces); the part before its first comma holds none, for an open `{` with
# many commas behind it was read again from each of them
BRACE_LIST = re.compile(r"\{([^{},\s]*,[^{}\s]*)\}")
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


SHARED = {}  # while judged() judges a call: its rules_layer, and what git said of each folder, which nothing changes


def git_once(ask):
    """`ask` (rules_layer.git_layers), asked once for a folder in one judged() and each time outside it."""
    def answer(folder, timeout=None):
        if not SHARED:
            return ask(folder, timeout)
        if (folder, timeout) not in SHARED:
            SHARED[folder, timeout] = ask(folder, timeout)
        return SHARED[folder, timeout]
    return answer


def load_sibling(name):
    if name in SHARED:
        return SHARED[name]
    spec = importlib.util.spec_from_file_location(f"devenv_{name}", Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if SHARED and name == "rules_layer":
        module.git_layers = git_once(module.git_layers)
        SHARED[name] = module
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


def nth_newline(chunk, n):
    """Index of the n-th (from 1) newline in `chunk`."""
    at = -1
    for _ in range(n):
        at = chunk.index(b"\n", at + 1)
    return at


def measure(path, offset=None, limit=None):
    """(bytes, lines, binary, range bytes, range lines) of a regular file, or None when it cannot be read. The range
    is the `limit` lines from line `offset` (1-based; the whole file when both are None), cut at the end of the file.
    One scan counts both. Deliberate shortcut: counts every line of a large file (about 0.1 s per 100 MiB); cap the
    scan if hooks ever time out on huge files."""
    first = max(1, int(offset)) if offset is not None else 1
    last_line = first + int(limit) - 1 if limit is not None else None
    try:
        if not os.path.isfile(path):
            return None
        size = os.path.getsize(path)
        lines, pos, last = 0, 0, b""
        start = 0 if first == 1 else None
        end = None
        with open(path, "rb") as fh:
            head = fh.read(SNIFF_BYTES)
            if b"\x00" in head:
                return size, 0, True, 0, 0
            chunk = head
            while chunk:
                count = chunk.count(b"\n")
                if start is None and lines + count >= first - 1:
                    start = pos + nth_newline(chunk, first - 1 - lines) + 1
                if end is None and last_line is not None and lines + count >= last_line:
                    end = pos + nth_newline(chunk, last_line - lines) + 1
                lines += count
                pos += len(chunk)
                last = chunk[-1:]
                chunk = fh.read(CHUNK)
        if size and last != b"\n":
            lines += 1
        start = size if start is None else start
        end = size if end is None else end
        stop = lines if last_line is None else min(last_line, lines)
        return size, lines, False, max(0, end - start), max(0, stop - first + 1)
    except (OSError, ValueError):
        return None


def deny(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


REPORT_TURN, READ_PLAN = "report-turn", "read-plan"  # folders under the state folder (hook_prompt, handoff_state)
REPORT_TURN_SECONDS = 3600  # a marker older than this is ignored, so a turn the hook never saw end does not block
SESSION_NAME = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
DEFAULT_READ_LINES = 2000  # the Read tool's own line count when `limit` is missing
REPORT_TURN_REASON = ("[devenv] Read denied: the user asked for a full table or report this turn, so the main thread "
                      "reads only the /resume-handoff read plan (its ranges and rules files) and nothing else until "
                      "this turn ends; when it started or woke a subagent, until the turn that receives that "
                      "subagent's return notice ends, and for at most 60 minutes. To build the table, delegate the "
                      "table to a subagent that can write files, print the table it returns as it is, and ask the "
                      "same agent again for an item that is missing. Refused: {}")


def number(value):
    """`value` when it is a finite int or float (not a bool), else None: JSON's 1e999 reads as infinity."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def state_root(root):
    """The state folder the report-turn marker and the read plan live in (devenv_state.default_root(), or --root)."""
    return Path(root) if root is not None else load_sibling("devenv_state").default_root()


def state_json(path):
    """Parsed JSON of a regular file, or None when it is missing, not a regular file, or not JSON."""
    try:
        return json.loads(load_sibling("devenv_state").regular_text(path))
    except (OSError, ValueError, RecursionError):
        return None


def report_turn(root, session) -> bool:
    """True while the session's report-turn marker is less than REPORT_TURN_SECONDS old."""
    if not isinstance(session, str) or not SESSION_NAME.fullmatch(session):
        return False
    data = state_json(state_root(root) / REPORT_TURN / f"{session}.json")
    at = data.get("at") if isinstance(data, dict) else None
    if not isinstance(at, (int, float)) or isinstance(at, bool):
        return False
    return 0 <= time.time() - at < REPORT_TURN_SECONDS


def usable_plan(root, session):
    """The session's read plan when every planned file still has the size and mtime the plan recorded, else None."""
    data = state_json(state_root(root) / READ_PLAN / f"{session}.json")
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict) or not isinstance(data.get("ranges"), list):
        return None
    for name, seen in data["files"].items():
        try:
            st = os.stat(name)
        except (OSError, ValueError, TypeError):
            return None
        if not isinstance(seen, dict) or seen.get("size") != st.st_size or seen.get("mtime_ns") != st.st_mtime_ns:
            return None
    return data


def project_handoff(path):
    """The folder whose fixed handoff folder holds the file `path` directly in its sessions/ (links followed), or None.
    No git call: handoff_state.py stores a plan only for a file in the place it checked for its own project."""
    ds = load_sibling("devenv_state")
    place = (*ds.PLACE_PARTS, ds.PLACE_SESSIONS)
    try:
        folder = Path(os.path.realpath(path)).parent
    except (OSError, ValueError):  # a NUL byte: names no file
        return None
    return folder.parents[len(place) - 1] if folder.parts[-len(place):] == place else None


def own_handoff(path, cwd) -> bool:
    """True when `path` is a handoff (project_handoff) of the project `cwd` is in: the nearest folder with a `.git` at
    or above `cwd` is the one that holds the handoff folder, and its `.git` is a folder. So a call from a linked
    worktree or a submodule (their `.git` is a file) or from a repository inside the project does not count, nor does
    a `cwd` that is no absolute folder."""
    if not isinstance(cwd, str) or not os.path.isabs(cwd) or not os.path.isdir(cwd):
        return False
    project, here = project_handoff(path), Path(os.path.realpath(cwd))
    top = next((d for d in (here, *here.parents) if os.path.lexists(d / ".git")), None)
    return project is not None and top is not None and os.path.isdir(top / ".git") and same_path(top, project)


def plan_allows(plan, path, tool_input, root) -> bool:
    """True when the Read is a planned rules file, or a span of a planned file under the handoffs folder (a handoff or
    its long-line file) or in a repository's (project_handoff), inside one of its ranges. A planned file elsewhere
    opens nothing: `--resume <path>` takes any path, so a plan alone must not open the gate for it."""
    rules = plan.get("rules") if isinstance(plan.get("rules"), list) else []
    if any(isinstance(r, str) and same_path(path, r) for r in rules):
        return True
    offset, limit = tool_input.get("offset"), tool_input.get("limit")
    first = int(number(offset)) if (number(offset) or 0) >= 1 else 1
    count = int(number(limit)) if (number(limit) or 0) >= 1 else DEFAULT_READ_LINES
    if not inside(path, handoffs_dir(root)) and project_handoff(path) is None:
        return False
    last = None
    for rng in plan["ranges"]:
        if not isinstance(rng, dict) or not isinstance(rng.get("file"), str) or not same_path(path, rng["file"]):
            continue
        start, size = rng.get("offset"), rng.get("limit")
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in (start, size)):
            continue
        if last is None:  # the Read stops at the end of the file, so a missing limit fits the last range
            found = measure(path)
            last = min(first + count - 1, max(found[1] if found else first + count - 1, first))
        if start <= first and last <= start + size - 1:
            return True
    return False


def report_turn_decision(tool_input, path, root, session, cwd):
    """(deny output, counters) when a report turn refuses this Read, (None, None) when it goes on to the ordinary
    judgement."""
    if not report_turn(root, session):
        return None, None
    plan = usable_plan(root, session)
    if plan is not None and plan_allows(plan, path, tool_input, root):
        return None, None
    if plan is None and (inside(path, handoffs_dir(root)) or own_handoff(path, cwd)):
        return None, None  # no usable plan: a handoff stays readable (the user's decision 1)
    return deny(REPORT_TURN_REASON.format(path)), {"report_turn": 1, "guard": 0, "unknown": 0}


def lane_refusal(path, nlines, nbytes, max_lines, cwd, root, session):
    """lane_text.refusal's sentence when the file of a refused whole Read is a text a subagent wrote, else None. None
    too in a turn where the user asked for a whole text (lane_text.full_turn) and when lane_text cannot answer: the
    reason stays as it was."""
    try:
        lane_text = load_sibling("lane_text")
        real = None if lane_text.full_turn(root, session) else lane_text.lane_file(path, cwd, root)
        if real is None:
            return None
        limits, _ = load_sibling("rules_layer").lane_limits([user_layer(root), project_layer(cwd)])
        return lane_text.refusal(path, real, nlines, nbytes, limits, max_lines)
    except (Exception, SystemExit):  # never OutOfTime, which is no Exception
        return None


def note_lane_file(data, root):
    """Note the file a subagent's Write or Edit that passed may change (lane_text.note). Called after the judgement and
    its time limit; whatever goes wrong here, the hook's answer, stderr and exit code stay as they were."""
    agent = data.get("agent_id")
    if data.get("tool_name") not in ("Write", "Edit") or not (isinstance(agent, str) and agent):
        return
    try:
        load_sibling("lane_text").note(data["tool_input"]["file_path"], data.get("cwd"), root)
    except (Exception, SystemExit):
        pass


def read_decision(tool_input, cwd, root, session=None):
    """(deny output, counters) for a Read, or (None, None) when it passes."""
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not path:
        raise ValueError("Read input has no file_path string")
    out, counters = report_turn_decision(tool_input, path, root, session, cwd)
    if out is not None:
        return out, counters
    if inside(path, handoffs_dir(root)):
        return None, None
    limit = tool_input.get("limit")
    has_limit = number(limit) is not None
    offset = tool_input.get("offset")
    has_offset = number(offset) is not None
    bad_offset = offset is not None and not has_offset  # infinity or NaN: the range cannot be measured
    count = int(limit) if has_limit and limit >= 1 else DEFAULT_READ_LINES
    size = measure(path, int(offset) if has_offset else 1, count)
    if size is None or size[2]:
        return None, None
    nbytes, nlines, _, picked_bytes, picked_lines = size
    limits, _ = load_sibling("rules_layer").limits([user_layer(root), project_layer(cwd)])
    max_bytes, max_lines = limits["read_bytes"], limits["read_lines"]
    if nbytes <= max_bytes and nlines <= max_lines:
        return None, None
    if tool_input.get("allow_large") is not True and has_limit and limit <= max_lines and picked_bytes <= max_bytes \
            and not bad_offset:
        return None, None
    reason = (f"[devenv] Read denied: {path} is {nlines} lines / {nbytes} bytes, over the lean limit of "
              f"{max_lines} lines / {max_bytes} bytes for one read. Read it in parts with offset and limit "
              f"(limit at most {max_lines}), e.g. offset=1 limit={min(200, max_lines)}, then the next range; "
              f"or delegate reading and summarizing it to a subagent and keep only the summary here.")
    whole = offset is None and limit is None  # a refused part keeps the advice on ranges
    lane = lane_refusal(path, nlines, nbytes, max_lines, cwd, root, session) if whole else None
    if lane is not None:  # the way in for such a text stands first, and no larger range is offered beside it
        reason = (f"[devenv] {lane} Read denied: {path} is {nlines} lines / {nbytes} bytes, over the lean limit of "
                  f"{max_lines} lines / {max_bytes} bytes for one read; or delegate reading and summarizing it to a "
                  f"subagent and keep only the summary here.")
    if has_limit and limit <= max_lines and tool_input.get("allow_large") is not True:
        reason += (f" The selected lines are {picked_bytes} bytes ({picked_lines} lines), over the byte limit of "
                   f"{max_bytes} bytes: choose a smaller limit.")
    return deny(reason), {"lines": nlines, "bytes": nbytes, "guard": 0, "unknown": 0}


GUARD_SECTION = "context-guard"
LANE_SECTION = "lane-ledger"
OFF_SECTION = "project-off"
DISPATCH_SECTION = "dispatch-check"
ROUNDS_SECTION = "review-rounds"
ATTR_SECTION = "file attributes"  # not a section: a permission or attribute change of the whole user layer file
OFF_WORDS = re.compile(r"(?<![\w-])(project-off|agent-gate|lane-check|lane-idle)(?![\w-])")
DISPATCH_WORDS = re.compile(r"(?<![\w-])(dispatch-check|command)(?![\w-])")
# `judge-triage` opens `dispatch close --triage`. It counts right after a letter too: a sed text may follow its command
# letter (`$ajudge-triage: on`), and `normalized` joins the `a\` and the text of the next line the same way.
ROUNDS_WORDS = re.compile(r"(?<![\w-])(review-rounds|rounds)(?![\w-])|judge-triage(?![\w-])")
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
VERIFY_SECTION = "cross-verify"
VERIFY_WORDS = re.compile(r"(?<![\w-])(cross-verify|" + "co" + r"dex-reads)(?![\w-])")
VERIFY_SETTINGS_REASON = ("[devenv] Denied: the `## cross-verify` section of the user rules file "
                          "~/.claude/devenv.local.md sets the reviewers of /devenv:cross-verify and the reads outside "
                          "their work folder it accepts, and belongs to the user, so a tool call may not create, change "
                          "or remove it. Ask the user to edit that section by hand. Other sections of the file can still "
                          "be edited.")
BASH_VERIFY_SETTINGS_REASON = (VERIFY_SETTINGS_REASON + " This command was judged to edit it: it names devenv.local "
                               "together with a word of that section.")
SKIP_SECTION = "baseline-skip"
SKIP_WORDS = re.compile(r"(?<![\w-])baseline-skip(?![\w-])")
# The mark its lines start with, read in the command as written: only at the head of a line or of a quoted text, so
# `C++ file:` inside a text is none, and in a sed command at the head of a pattern too (`s|- file: …`, `/^- file:/d`).
SKIP_LINE = re.compile(r"(?:^|[\n\"'])[^\S\n]*[-*+]\s+file\s*:", re.I)
SKIP_PATTERN = re.compile(r"[`|/^][^\S\n]*[-*+]\s+file\s*:", re.I)
SED_WORD = re.compile(r"(?<![\w-])g?sed(?![\w-])")
SKIP_SETTINGS_REASON = ("[devenv] Denied: the `## baseline-skip` section of the user rules file "
                        "~/.claude/devenv.local.md lifts the check of the placed files it lists and belongs to the "
                        "user, so a tool call may not create, change or remove it. Ask the user to edit that section "
                        "by hand. Other sections of the file can still be edited.")
BASH_SKIP_SETTINGS_REASON = (SKIP_SETTINGS_REASON + " This command was judged to edit it: it names devenv.local "
                             "together with a word of that section.")
INSTALL_SECTION = "live-install"
INSTALL_WORDS = re.compile(r"(?<![\w-])live-install(?![\w-])")
INSTALL_SETTINGS_REASON = ("[devenv] Denied: the `## live-install` section of the user rules file "
                           "~/.claude/devenv.local.md names the installed clone that only a commit with a green live "
                           "record may move, and belongs to the user, so a tool call may not create, change or remove "
                           "it. Ask the user to edit that section by hand. Other sections of the file can still be "
                           "edited.")
BASH_INSTALL_SETTINGS_REASON = (INSTALL_SETTINGS_REASON + " This command was judged to edit it: it names devenv.local "
                                "together with a word of that section.")
ATTR_REASON = ("[devenv] Denied: this command changes the permissions or attributes of the user rules file "
               "~/.claude/devenv.local.md, whose guarded sections (`## context-guard`, `## lane-ledger`, "
               "`## project-off`, `## dispatch-check`, `## review-rounds`, `## cross-verify`, `## baseline-skip`, "
               "`## live-install`) belong to the user. Ask the user to do it by hand.")
SECTION_REASONS = {ATTR_SECTION: (ATTR_REASON, ATTR_REASON),
                   GUARD_SECTION: (SETTINGS_REASON, BASH_SETTINGS_REASON),
                   LANE_SECTION: (LANE_SETTINGS_REASON, BASH_LANE_SETTINGS_REASON),
                   OFF_SECTION: (OFF_SETTINGS_REASON, BASH_OFF_SETTINGS_REASON),
                   DISPATCH_SECTION: (DISPATCH_SETTINGS_REASON, BASH_DISPATCH_SETTINGS_REASON),
                   ROUNDS_SECTION: (ROUNDS_SETTINGS_REASON, BASH_ROUNDS_SETTINGS_REASON),
                   VERIFY_SECTION: (VERIFY_SETTINGS_REASON, BASH_VERIFY_SETTINGS_REASON),
                   SKIP_SECTION: (SKIP_SETTINGS_REASON, BASH_SKIP_SETTINGS_REASON),
                   INSTALL_SECTION: (INSTALL_SETTINGS_REASON, BASH_INSTALL_SETTINGS_REASON)}
USER_SECTIONS = (GUARD_SECTION, LANE_SECTION, OFF_SECTION, DISPATCH_SECTION, ROUNDS_SECTION, VERIFY_SECTION,
                 SKIP_SECTION, INSTALL_SECTION)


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
        # a FIFO: the guard sees no text, as for a missing file; what follows is the stop's `section changed`
        return load_sibling("devenv_state").regular_text(path, errors="replace")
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


def names_skip_line(command):
    """True when a command holds the mark of a baseline-skip line where one can start: SKIP_LINE anywhere, SKIP_PATTERN
    only in a sed command (shell_commands; the sed of a `find` and a command word that is not known count, and a text
    that cannot be followed counts when it names sed)."""
    if SKIP_LINE.search(re.sub(r"\\[ntr]", "\n", command)):
        return True
    if not SKIP_PATTERN.search(command):
        return False
    reading = shell_commands(command)
    if reading["unknown"]:
        return SED_WORD.search(command) is not None
    for c in reading["commands"]:
        name = os.path.basename((c["command"] or {}).get("value") or "").lower()
        reads = name in ("sed", "gsed") or (not name and (c["command"] or c["args"])) or \
            (name == "find" and any(SED_WORD.search(a["raw"]) for a in c["args"]))
        start, end = c.get("text_span", c["span"])
        if reads and SKIP_PATTERN.search(c.get("text", command)[start:end]):
            return True
    return False


def settings_hit(tool, tool_input, root, cwd=None, freed=None):
    """The user-only section (USER_SECTIONS) the call would create, change or remove in the user layer, else None.
    A Write or Edit counts on both names the user layer may have (rules_layer.user_file reads the older one when the
    new one is not there). A Bash command counts only when it names the user layer file (names_user_layer, the new name
    only; in `freed`, the text freed_form gives, when there is one); its words, those of a saved text included, pick the
    section: a project-off word, then a lane-ledger, dispatch-check, review-rounds, cross-verify and context-guard word,
    then the name or a line head of baseline-skip, and last the name of live-install."""
    if tool == "Bash":
        command = tool_input.get("command") or ""
        text = normalized(re.sub(r"\\[ntr]", " ", command))  # printf/echo escapes separate words too
        spaced, named = (re.sub(r"[\"'`${}\\]", "", text.replace("\\\n", "").replace(",", " "))
                         for text in (command, freed or command))
        if not names_user_layer(named, root, cwd):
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
        if VERIFY_WORDS.search(text):
            return VERIFY_SECTION
        if GUARD_WORDS.search(text):
            return GUARD_SECTION
        if SKIP_WORDS.search(text) or names_skip_line(command):
            return SKIP_SECTION
        return INSTALL_SECTION if INSTALL_WORDS.search(text) else None
    path, rules = tool_input.get("file_path"), load_sibling("rules_layer")
    if not isinstance(path, str) or not any(same_path(path, str(claude_dir(root) / name))
                                            for name in (rules.NEW_NAME, rules.LEGACY_NAME)):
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
LANES_NAME = "lane-units.tsv"  # hook_agent.LANES_NAME
ROUNDS_FILES = (ROUNDS_NAME, RUNNING_NAME, LANES_NAME)
ARCHIVE_NAME = "review-archive"  # review_rounds.ARCHIVE_NAME
ARCHIVE_SEGMENT = re.compile(r"(?:^|/)review-archive(?:/|$)")
SEAL_NAME = "dispatch-seal"  # dispatch_check.SEAL_PARTS: `<improve_root>/state/dispatch-seal/`, the order seals
SEAL_SEGMENT = re.compile(r"(?:^|/)dispatch-seal(?:/|$)")
SEAL_REASON = ("[devenv] Denied: the order seals and closed markers (<improve_root>/state/dispatch-seal/) are written "
               "only by the engine's dispatch command, which the main session runs: `dispatch order` seals an order "
               "and `dispatch close` closes it. To remove a stale seal, the user removes it by hand outside the "
               "session.")
ROUNDS_REASON = ("[devenv] Denied: the review round ledger (review-rounds.tsv) and its kept verdict copies "
                 "(review-archive/) are written only by the engine. Record a verdict with the review record command. "
                 "It runs as `~/.claude/scripts/devenv_engine.py review record <dir> <verdict file>`.")
# The cross-verify runner's hash-chained ledger, the one file review_rounds.py trusts for a second judgment on the
# outside review tool (the outside second-judgment order, 3a and its fix pass 1). The stage outputs are not guarded: a
# verdict is checked against the ledger's answer_sha256, and the skill renames an output it did not accept.
XV_FILE = re.compile(r"-xv-ledger\.jsonl\Z", re.I)
XV_REASON = ("[devenv] Denied: the cross-verify runner's ledger (<stem>-xv-ledger.jsonl) is evidence: only the "
             "cross-verify runner writes it, and `review record` checks a second judgment against it. Reading it is "
             "allowed. Run the runner (cross_verify_run.py) again for a new answer.")
WRITE_COMMANDS = {"rm", "rmdir", "truncate", "shred", "unlink", "tee"}
MOVE_COMMANDS = {"mv"}  # either end counts: moving a file away removes it
TARGET_COMMANDS = {"cp", "install", "ln", "rsync", "ditto"}  # only the target counts: copying out is a read
# Permission and attribute changes lock a guarded file or folder as surely as removing it; on a folder above the
# guarded files they count too (`chmod -R a-w ~/.claude/state`). `mkdir` counts only on a guarded path itself (a
# folder where the guarded file belongs), not on a folder above it.
ATTR_COMMANDS = {"chmod", "chown", "chgrp", "chflags", "xattr", "setfacl", "chattr"}
FIND_WRITERS = WRITE_COMMANDS | MOVE_COMMANDS | TARGET_COMMANDS | {"sed", "dd"}
REDIRECT = re.compile(r"(?:^|[^<>-])>>?\|?\s*([^\s;&|<>()]+)")
SEGMENT_BREAK = re.compile(r"&&|\|\||[;|&\n]")
PREFIX_WORDS = {"sudo", "command", "env", "nohup", "xargs", "exec", "time", "nice"}


def collapse(token):
    """A path token with `//` and `/./` folded, a leading `of=` (in any case) dropped."""
    token = token[3:] if token[:3].lower() == "of=" else token
    while "/./" in token or "//" in token:
        token = token.replace("/./", "/").replace("//", "/")
    return token


def fold_dots(token):
    """A path token (collapse) with its `.` and `..` parts folded as written, no link followed (C-45). The first part
    stays as spelled when it is `~`, `~<name>` or `home` (`$HOME` normalized), or `/` of an absolute path (`/..` is
    `/`); the token comes back as collapse spells it when a `..` climbs above a `~` or `home` first part (another
    home: judged as written). A relative token folded to a first part `home` or `~...` keeps a leading `./`, so it
    is not read as the home. A trailing `/` is kept."""
    token = collapse(token)
    if "." not in token:
        return token
    parts = token.split("/")
    head = "/" if token.startswith("/") else parts[0] if parts[0].startswith("~") or parts[0] == "home" else None
    kept = []
    for part in parts[1:] if head is not None else parts:
        if part in ("", "."):
            continue
        if part != "..":
            kept.append(part)
        elif kept and kept[-1] != "..":
            kept.pop()
        elif head is None:
            kept.append(part)
        elif head != "/":
            return token  # above the home sign
    body = "/".join(kept)
    if head is None and kept and (kept[0] == "home" or kept[0].startswith("~")):
        body = "./" + body  # a relative folder named `home` or `~x` (`./home`) is no home sign (second cross review H4)
    folded = ("/" + body if head == "/" else head + "/" + body if body else head) if head is not None else body or "."
    return folded + "/" if token.endswith("/") and not folded.endswith("/") else folded


def either_spelling(accepts):
    """`accepts` (a token matcher of writes_to) asked of a token as written and, when they differ, as fold_dots spells
    it: accepted when either is (order hookreadpath decision 1). A folder matcher's `targets`, `source` and `unpack`
    are carried over, `source` judged the same way."""
    def both(token):
        if accepts(token):
            return True
        folded = fold_dots(token)
        return folded != collapse(token) and accepts(folded)
    for name in ("targets", "unpack"):
        if hasattr(accepts, name):
            setattr(both, name, getattr(accepts, name))
    if hasattr(accepts, "source"):
        both.source = either_spelling(accepts.source)
    return both


COPY_TOOLS = ("cp", "mv", "install", "ln")  # the GNU tools that take a target folder as `-t` / `--target-directory`
TARGET_OPTION = "--target-directory"  # getopt takes a prefix of it from `--t` on: none of the four has another `--t`
# The options that take the next word as their value (GNU coreutils), read from the words as written: in lower case
# `-S` (a suffix, with a value) would be `-s` (a symbolic link, a strip) and `-T` (no target folder) `-t`. The long
# ones take it unless written with `=`; a prefix of one counts, but not install's own `--strip`.
COPY_VALUE_LETTERS = {"cp": "S", "mv": "S", "ln": "S", "install": "gmoS"}
COPY_VALUE_OPTIONS = {"cp": ("--suffix", "--sparse", "--no-preserve"), "mv": ("--suffix",), "ln": ("--suffix",),
                      "install": ("--suffix", "--mode", "--owner", "--group", "--strip-program")}


def copy_operands(cmd, args, cased):
    """(target folders, operands) of a cp, mv, install or ln command, its words `args` normalized (lower case) and
    `cased` the same words as written: words after `--` are operands; `-t DIR`, `-tDIR`, a `t` in a bundle (`-vt
    DIR`) and `--target-directory[=]DIR` or a prefix of it name a target folder; an option's value is no operand; `-T`
    is no target folder. None when `cased` is not `args` as written (not given, or not the same words in lower case)
    and a bundle holds an `s` or a `t`, whose case decides the reading (copy_pairs then judges every reading)."""
    if cased is None or len(cased) != len(args) or any(c.lower() != a for c, a in zip(cased, args)):
        if any(a.startswith("-") and not a.startswith("--") and ("s" in a or "t" in a) for a in args):
            return None
        cased = args  # no letter whose case decides
    letters, longs = COPY_VALUE_LETTERS.get(cmd, ""), COPY_VALUE_OPTIONS.get(cmd, ())
    dirs, ops, i, ended = [], [], 0, False
    while i < len(args):
        word = cased[i]
        if ended or word == "-" or not word.startswith("-"):
            ops.append(args[i])
            i += 1
        elif word == "--":
            ended, i = True, i + 1
        elif word.startswith("--"):
            name, eq, value = word.partition("=")
            if len(name) >= 3 and TARGET_OPTION.startswith(name):
                dirs.extend([value.lower()] if eq else args[i + 1:i + 2])
                i += 1 if eq else 2
            elif not eq and name != "--strip" and len(name) >= 3 and any(o.startswith(name) for o in longs):
                i += 2
            else:
                i += 1
        else:
            i += 1
            for k in range(1, len(word)):
                if word[k] == "t" or word[k] in letters:
                    value = word[k + 1:].lower()
                    if not value:
                        value, i = "".join(args[i:i + 1]), i + 1
                    if word[k] == "t" and value:
                        dirs.append(value)
                    break
    return dirs, ops


def copy_pairs(cmd, args, cased, pieces=frozenset()):
    """The (target, sources) pairs of a cp, mv, install or ln command (copy_operands): with a target folder the
    folder itself (all operands its sources) and `<folder>/<name of each operand>`, without one the last operand
    (the others its sources). An operand in `pieces` (a part of a quoted word with a blank, split by the text
    reading) gives no `<folder>/<name>`. When the words as written are not known (copy_operands None), the pairs
    of both case readings (every `s` and `t` lower, then upper) and every operand as a target, the others its
    sources (order hookreadpath fix pass 2: an unreadable command never ends the judgement). These pairs only add
    refusals to the rules that read the last word (`plain[-1]`) as before (fix pass 1)."""
    found = copy_operands(cmd, args, cased)
    if found is None:
        upper = [a if a.startswith("--") or not a.startswith("-") else a.replace("s", "S").replace("t", "T")
                 for a in args]
        plain = [a for a in args if not a.startswith("-")]
        return (copy_pairs(cmd, args, args, pieces) + copy_pairs(cmd, args, upper, pieces) +
                [(a, plain[:k] + plain[k + 1:]) for k, a in enumerate(plain)])
    dirs, ops = found
    pairs = []
    for d in dirs:
        pairs.append((d, ops))
        pairs += [(d.rstrip("/") + "/" + o.rstrip("/").rsplit("/", 1)[-1], [o]) for o in ops if o not in pieces]
    if not dirs and ops:
        pairs.append((ops[-1], ops[:-1]))
    return pairs


# a quoted word with a blank in it (or a blank after a backslash): the text reading splits it into pieces
# the part before the first blank holds none and the third form starts only at a word start or behind a quote: an open
# quote before many blanks and a long word were read again from each of their characters
# use the two on a whole text only: given a start position (`search(text, 1)`), the look behind reads what is before it
QUOTED_BLANK = re.compile(r"'[^'\s]*\s[^']*'|\"[^\"\s]*\s[^\"]*\"|(?<![^\s'\"])\S*\\\s\S*")
QUOTED_ONLY = re.compile(QUOTED_BLANK.pattern.rsplit("|", 1)[0])  # the same where no blank follows a backslash


def quoted_pieces(command, spell):
    """The words (spelled by `spell`, then collapse) that the text reading splits out of one quoted shell word with
    a blank in it: they are no whole name, so copy_pairs joins no `<folder>/<name>` with them."""
    # ceiling: with such a blank anywhere (a line continuation is one), a word with many quotes is still read to its end
    # from behind each of them (about 6,000, a one-line JSON of about 20 KB: past 5 s for the call); read the blanks by
    # hand when that is seen
    words = QUOTED_BLANK if re.search(r"\\\s", command) else QUOTED_ONLY
    return frozenset(collapse(w) for q in words.findall(command) for w in spell(q).split())


SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "mksh", "oksh", "pdksh", "yash", "ash", "hush", "rbash", "posh", "csh",
          "tcsh", "fish", "busybox", "elvish", "xonsh", "pwsh"}
RUNNERS = {"uv": "run", "poetry": "run", "pipenv": "run", "uvx": None, "pipx": "run"}
# lower case: the judged text is normalized to lower case (`tar -C` reads as `-c`, `wget -O` as `-o`)
VALUE_FLAGS = {"tar": ("-c", "--directory"), "unzip": ("-d",), "curl": ("-o", "--output"),
               "wget": ("-o", "--output-document")}
TAR_TOOLS = ("tar", "bsdtar", "gtar")


def tar_creates(args):
    """True when a tar-family command's (normalized) words put it in create mode, where `-C <folder>` names a folder
    it reads: a `--create` word, or a bundled mode word (`-cf`, or `cf` as the first word) with `c`, and no extract
    sign anywhere. Lower case makes `-C` and `-c` one word, so a lone `-c` is the folder flag and leaves the mode
    unknown (judged as a target)."""
    bundles = [a[1:] for a in args if re.fullmatch(r"-[a-z]{2,}", a)]
    if args and re.fullmatch(r"[a-z]{2,}", args[0]):
        bundles.append(args[0])  # the old form `tar cf out.tar ...`
    if any(a in ("--extract", "--get", "-x") for a in args) or any("x" in b for b in bundles):
        return False
    return "--create" in args or any("c" in b for b in bundles)


GIT_WRITERS = {"checkout", "reset", "restore", "clean", "rm", "mv", "stash", "apply", "am", "pull", "merge",
               "switch", "init", "clone"}


def flag_values(cmd, args, flags=None):
    """The values given to the flags in VALUE_FLAGS for `cmd` (`-C dir`, `--directory=dir`, `-ddir`), or to `flags`
    when given."""
    found = []
    for i, a in enumerate(args):
        for flag in (VALUE_FLAGS.get(cmd, ()) if flags is None else flags):
            if a == flag and i + 1 < len(args):
                found.append(args[i + 1])
            elif a.startswith(flag + "="):
                found.append(a[len(flag) + 1:])
            elif len(flag) == 2 and a.startswith(flag) and len(a) > 2:
                found.append(a[2:])
    return found


def segment_writes(words, matches, folder, ancestors, depth, cased=None, pieces=frozenset()):
    """True when one simple command (its words, normalized) writes to a path `matches` accepts. `cased`, the same
    words as written (before lower case), lets copy_operands read the options of cp, mv, install and ln; `pieces`
    are the parts of quoted words with a blank (quoted_pieces)."""
    lead = 0
    while lead < len(words) and (words[lead] in PREFIX_WORDS or re.match(r"^\w+=", words[lead])
                                 or words[lead].startswith("-")):
        lead += 1  # `env -i /bin/sh ...`: a prefix word's options are skipped too
    words = words[lead:]
    cased = cased[lead:] if cased is not None and len(cased) == len(words) + lead else None
    if not words:
        return False
    cmd, args = os.path.basename(words[0]), [collapse(w) for w in words[1:]]
    cargs = [collapse(w) for w in cased[1:]] if cased is not None else None

    def inner(start):  # the words from args[start] on, as text and as written, for a text run again
        return " ".join(words[1 + start:]), " ".join(cased[1 + start:]) if cased is not None else None
    if depth < 3 and cmd == "eval":  # eval runs the rest as a shell script
        text, written = inner(0)
        return writes_to(text, matches, folder, ancestors, depth + 1, cased=written, pieces=pieces)
    flags_c = [k for k, a in enumerate(args) if re.fullmatch(r"-[a-z]*c[a-z]*", a)]  # `-c`, `-lc`, `-xc`
    if depth < 3 and cmd in SHELLS and flags_c:  # judge the script a shell is given
        text, written = inner(flags_c[0] + 1)
        return writes_to(text, matches, folder, ancestors, depth + 1, cased=written, pieces=pieces)
    if depth < 3 and cmd in RUNNERS:  # `uv run [options] <command>`: judge the command
        start = 1 if RUNNERS[cmd] and args[:1] == [RUNNERS[cmd]] else 0
        while start < len(args) and args[start].startswith("-"):
            start += 1
        return start < len(args) and writes_to(" ".join(args[start:]), matches, folder, ancestors, depth + 1,
                                               cased=" ".join(cargs[start:]) if cargs is not None else None,
                                               pieces=pieces)
    plain = [a for a in args if not a.startswith("-")]
    if cmd in WRITE_COMMANDS | MOVE_COMMANDS | ATTR_COMMANDS and any(
            spelled.rstrip("/") in ancestors for a in plain for spelled in (a, fold_dots(a))):
        return True  # removing or moving a folder that holds what is guarded
    if folder is not None and cmd in getattr(folder, "targets", MOVE_COMMANDS | TARGET_COMMANDS) and len(plain) >= 2 \
            and folder(plain[-1]) and any(getattr(folder, "source", matches)(a) for a in plain[:-1]):
        return True  # a folder matcher with its own `targets` and `source` (state_folder_token) widens this rule
    if cmd in COPY_TOOLS:  # the target folder and operands read once (copy_pairs): refusals added to the rules here
        pairs = copy_pairs(cmd, args, cargs, pieces)
        if folder is not None and cmd in getattr(folder, "targets", MOVE_COMMANDS | TARGET_COMMANDS) and any(
                sources and folder(target) and any(getattr(folder, "source", matches)(a) for a in sources)
                for target, sources in pairs):
            return True
        if any(matches(target) for target, _ in pairs):
            return True  # `-t DIR`, `--target-directory=DIR`: the folder and `DIR/<name of each source>`
        if cmd == "ln" and any(matches(a) for _, sources in pairs for a in sources):
            return True  # a link to a guarded file, its sources read with the target folder options
    unpack = getattr(folder, "unpack", None) if folder is not None else None
    if unpack and cmd in unpack and not (cmd in TAR_TOOLS and tar_creates(args)) and \
            any(folder(v) for v in flag_values(cmd, args, unpack[cmd])):
        return True  # an archive unpacked into the guarded folder (state_folder_token)
    if any(matches(v) for v in flag_values(cmd, args)):
        return True
    if cmd == "ln" and len(plain) >= 2 and any(matches(a) for a in plain[:-1]):
        return True  # a link to a guarded file (hard or symbolic) would let a later write reach it by another name
    if not any(matches(a) for a in args):
        return False
    if cmd in WRITE_COMMANDS | MOVE_COMMANDS | ATTR_COMMANDS | {"touch", "mkdir", "mkfifo", "mknod"}:
        return True  # mkfifo and mknod: a special file in a guarded place would make the hooks reading it wait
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


def writes_to(command, matches, folder=None, ancestors=frozenset(), depth=0, reading=None, cased=None,
              pieces=frozenset()):
    """True when a Bash command writes to a path `matches(token)` accepts (the text is normalized first).
    `folder(token)`, when given, also accepts a cp/mv/install target folder holding a source with the file name
    `matches` looks for; `ancestors` are folders whose removal or move removes what is guarded. `reading`, the
    shared reading of the call's text, adds what it reads exactly (shell_write_hit); it is not passed further down.
    Each token is judged as written and with its `.` and `..` folded (either_spelling). `cased`, below the top
    level, is the text as written (normalized without lower case) for the options segment_writes reads."""
    if depth == 0:
        matches, folder = either_spelling(matches), either_spelling(folder) if folder is not None else None
        if reading is not None and "stands" in reading:  # the rules below have passed the call: only the last question
            return standing_hit(reading["stands"], matches, ancestors)
        bare = re.sub(r"\\[ntr]", " ", command)
        text, cased = normalized(bare), normalized(bare, lower=False)
        pieces = quoted_pieces(bare, normalized)
    else:
        text = command
    segments = SEGMENT_BREAK.split(text)
    written = SEGMENT_BREAK.split(cased) if cased is not None else None
    if written is not None and len(written) != len(segments):
        written = None  # copy_operands refuses to guess the options then
    if any(matches(collapse(m.group(1))) for m in REDIRECT.finditer(text)):
        return True
    for k, seg in enumerate(segments):
        if segment_writes(seg.split(), matches, folder, ancestors, depth,
                          written[k].split() if written is not None else None, pieces):
            return True
    if reading is not None and depth == 0 and shell_write_hit(reading, matches, folder, ancestors):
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
            values, _ = rules.paths([user_layer(root), project], tracked=rules.tracked_file(top, main_tree))
            rel = (values["improve_root"][0].rstrip("/") + "/state").lower()

    def matches(token):
        token = collapse(token).rstrip("/")
        return rel is not None and (token == rel or token.endswith("/" + rel))
    return matches


def ledger_ancestors(cwd, root):
    """Folder spellings whose removal or move takes `<improve_root>/state` of the repository at `cwd` with it:
    `<improve_root>/state` and `<improve_root>`, relative, with `./`, and under the main worktree and the toplevel,
    each spelled as git reports it, as the call's working folder spells it (a linked folder) and with `~` for the
    home. The toplevel itself is left out (a scratch repository removed whole is not a ledger removal). Empty outside
    a git repository."""
    if not (isinstance(cwd, str) and os.path.isdir(cwd)):
        return frozenset()
    rules = load_sibling("rules_layer")
    top, main_tree = rules.git_layers(Path(cwd))
    if top is None:
        return frozenset()
    project, _ = rules.project_file(main_tree or top)
    values, _ = rules.paths([user_layer(root), project], tracked=rules.tracked_file(top, main_tree))
    improve = values["improve_root"][0].strip("/").lower()
    bases = {str(base).rstrip("/") for base in (top, main_tree) if base is not None}
    here, real = cwd.rstrip("/"), os.path.realpath(cwd)
    for base in list(bases):  # the toplevel as the working folder spells it: its real path's tail taken off
        tail = real[len(os.path.realpath(base)):]
        if (real + "/").startswith(os.path.realpath(base) + "/") and here.endswith(tail):
            bases.add(here[:len(here) - len(tail)] if tail else here)
    for home in {str(Path.home()).rstrip("/"), os.path.realpath(Path.home())}:
        bases |= {"~" + b[len(home):] for b in list(bases) if (b + "/").startswith(home + "/")}
    found = set()
    for rel in (improve, improve + "/state"):
        found |= {rel, "./" + rel}
        found |= {base.lower() + "/" + rel for base in bases}
    return frozenset(found)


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
    values, _ = rules.paths([user_layer(root), project], tracked=rules.tracked_file(top, main_tree))
    rel = Path(values["improve_root"][0]) / "state"
    return [base / rel, top / rel]


def ledger_files(path, root):
    """The exemption file paths for the repository that holds `path` (state_folders)."""
    return [str(folder / LEDGER_NAME) for folder in state_folders(path, root)]


def rounds_token(token):
    """Accepts a normalized path token naming the review round ledger or the kept copies folder (or a file in it)."""
    token = collapse(token).rstrip("/")
    return any(name in token for name in ROUNDS_FILES) or ARCHIVE_SEGMENT.search(token) is not None


def xv_name(name):
    """True when a file name ends as the runner's ledger does (XV_FILE, case ignored)."""
    return XV_FILE.search(name) is not None


def xv_token(token):
    """Accepts a normalized path token whose last part names the runner's ledger in any folder, or is a glob whose
    part after its last `-xv-` can match `ledger.jsonl` (a glob that names one file is the file the shell writes)."""
    last = collapse(token).rstrip("/").rsplit("/", 1)[-1]
    tail = last.lower().rsplit("-xv-", 1)[-1] if "-xv-" in last.lower() else None
    return xv_name(last) or (tail is not None and any(c in tail for c in "*?[")
                             and fnmatch.fnmatchcase("ledger.jsonl", tail))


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
                   ROUNDS_NAME, RUNNING_NAME, LANES_NAME, ARCHIVE_NAME, SEAL_NAME)


SEAL_GLOB = re.compile(r"(?:^|/)state/([^/]*[*?\[][^/]*)(?=/|$)")  # `state/*/x`, `state/dispatch-sea?/x`
# A glob fnmatch reads as bash and zsh do, in the lower case the judged text has: name characters, `*`, `?`, a set of
# name characters or digit ranges, a negated set without letters (`[!L]` would read as `[!l]`). Any other glob may
# name a guarded file however fnmatch reads it (`?(n)`, `[^x]`, `[[:alpha:]]`, `[b-c]`), so it counts.
SHELL_ALIKE = re.compile(r"(?:[a-z0-9._-]|[*?]|\[(?:[0-9]-[0-9]|[a-z0-9._])+\]|\[!(?:[0-9]-[0-9]|[0-9._])+\])+")
CD_TARGET = re.compile(r"(?:^|[\s;&|(])(?:cd|pushd)\s+([^\s;&|()<>]+)")
CD_READS = {"cd", "pushd", "popd", "ls", "cat", "head", "tail", "wc", "grep", "rg", "jq", "stat", "file", "pwd",
            "echo", "printf", "test", "true", "diff", "cmp", "shasum", "sha256sum", "md5", "less", "more"}


def seal_token(token, names=((SEAL_NAME, 14),)):
    """Accepts a normalized path token naming the order seal folder or a file in it, or a glob in the part after a
    `state` folder that fits one of `names` (`state/*`, `state/dispatch-sea?/x`; `state/other-*.log` does not), or
    that fnmatch may misread (not SHELL_ALIKE: `state/dispatch-sea?(n)`), as every glob there counted before."""
    token = collapse(token).rstrip("/")
    return SEAL_SEGMENT.search(token) is not None or any(
        not SHELL_ALIKE.fullmatch(m.group(1)) or any(fnmatch.fnmatchcase(n, m.group(1)) for n, _ in names)
        for m in SEAL_GLOB.finditer(token))


def cd_seal_write(command, cwd, reading=None):
    """True when a Bash command changes into the order seal folder, a `state` folder, or a folder holding
    `state/dispatch-seal` (an improve root; relative to `cwd`) with `cd` or `pushd`, and also writes: a
    redirection, or a simple command other than a read (CD_READS, `find` without -delete or -exec). File names
    written after such a `cd` hold no guarded word, so the folder decides. `reading`, the shared reading of the
    call's text, adds every write redirection it reads (any target), a redirection of a form it does not know and a
    text it does not follow."""
    text = normalized(command)
    guarded = False
    for m in CD_TARGET.finditer(text):
        target = collapse(m.group(1)).rstrip("/")
        base = os.path.join(cwd, target) if isinstance(cwd, str) and cwd else target
        if SEAL_SEGMENT.search(target) or target.split("/")[-1] == "state" or \
                os.path.isdir(os.path.join(os.path.expanduser(base), "state", SEAL_NAME)):
            guarded = True
    if not guarded:
        return False
    try:  # the folder is guarded: any write redirection, one of a form not known, or a text not known is a write
        if reading is not None and (reading["unknown"] or any(r["kind"] in WRITE_KINDS or r["kind"] == "unknown"
                                                              for c in reading["commands"] for r in c["redirects"])):
            return True
    except Exception:  # after a change into a guarded folder an error refuses
        return True
    if REDIRECT.search(text):
        return True
    for seg in SEGMENT_BREAK.split(text):
        words = [w for w in seg.split() if w]
        while words and (words[0] in PREFIX_WORDS or re.match(r"^\w+=", words[0])):
            words = words[1:]
        if not words:
            continue
        cmd = os.path.basename(words[0])
        if cmd == "find" and not find_writes(words[1:]):
            continue
        if cmd not in CD_READS:
            return True
    return False


WIPE_GLOB = re.compile(r"[*?\[]")
WIPE_PIECES = re.compile(r"(\|\||&&|\|&|[;|&\n])")
# ceilings: a call of more characters or whose shared reading holds more commands gets no stripped text, so the time
# the second judgement adds (without_data of the stripped text costs its read pieces times its length) stays below
# judging one call of 8,192 characters and 200 commands: 1,928 wrapped reads took 5.01 s in a subagent (fix pass 4),
# and so did 150 long ones in 64,000 characters (fix pass 5); raise them only after timing such a call at the new value
WRAPPER_CUT_CHARACTERS = 8192
WRAPPER_CUT_COMMANDS = 200
# A guarded name in `<improve_root>/state` and the guard that refuses its removal (judged in this order).
WIPE_NAMES = ((LEDGER_NAME, 4), (ROUNDS_NAME, 10), (RUNNING_NAME, 10), (LANES_NAME, 10), (ARCHIVE_NAME, 10),
              (SEAL_NAME, 14))
WIPE_WRITERS = FIND_WRITERS | ATTR_COMMANDS  # what `xargs` may run with names fed from a guarded folder


def key_path(path):
    """A real path compared as the file system compares it (lower case where names ignore case). A path the system
    cannot resolve (a name too long, a NUL byte) is compared as written."""
    try:
        real = os.path.realpath(path)
    except (OSError, ValueError):
        real = os.path.normpath(path)
    return real.lower() if sys.platform in ("darwin", "win32") else real


def under(path, folder):
    """True when `path` is `folder` or inside it, both already key_path."""
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def wipe_layout(cwd, root):
    """The improve roots (absolute, key_path) of the repository at `cwd`, from its main worktree and its own
    toplevel, with improve_root from the user layer and the main worktree's project layer (as ledger_ancestors);
    an empty list outside a repository."""
    if not (isinstance(cwd, str) and os.path.isdir(cwd)):
        return []
    rules = load_sibling("rules_layer")
    top, main_tree = rules.git_layers(Path(cwd))
    if top is None:
        return []
    project, _ = rules.project_file(main_tree or top)
    values, _ = rules.paths([user_layer(root), project], tracked=rules.tracked_file(top, main_tree))
    improve = values["improve_root"][0].strip("/")
    return sorted({key_path(base / improve) for base in (top, main_tree) if base is not None})


def wipe_text(command, lower=True):
    """The command as the removal checks read it: lines joined, lower case (unless `lower` is false), `{a,b}` lists
    expanded, a brace word left (`{a..z}`) read as a glob, an empty `{}` (find and xargs placeholders), quotes,
    backslashes and commas dropped, redirections taken out (writes_to judges those)."""
    text = command.replace("\\\r\n", "").replace("\\\n", "")
    text = text.lower() if lower else text
    text = re.sub(r"\{[^{}\s]*\}", "*", expand_braces(text).replace("{}", ""))
    return REDIRECTION.sub(" ", re.sub(r"[\"'\\,]", "", text))


def state_wipe(command, cwd, root, whole=None, reading=None):
    """4, 10 or 14 when a Bash command removes or replaces what is guarded in `<improve_root>/state` without naming
    it (TD-062): a glob of a write, move or attribute command (or the target of a copy command) whose folder part is
    the state folder and whose last part fits a guarded name (or whose folder is the improve root and whose last
    part fits `state`), relative names read from the call's folder; `find` from a start at, under or above the
    improve root (`.`, the toplevel, `..`, `~`, `/` or no start) with `-delete` or a write command after `-exec`;
    `git clean` and `git stash -a` (git_wipe); `xargs` running a write command with names fed from such a folder;
    `rsync` into such a folder or above it, or out of it with `--remove-source-files`. A glob in the folder part
    and a path built at run time (`$`, a backtick) are not judged. When that gives 0, the same reading runs once more
    on without_data of the call's own text `whole` (`command` when not given) without the wrappers the shared reading
    `reading` of `whole` is sure of (without_wrappers, memo prefixall-u1), so a command behind `timeout 5`, `sudo -u X`
    or `doas` is judged as the same command without them. 0 when none."""
    imps = wipe_layout(cwd, root)
    if not imps:
        return 0
    outer, IGNORED_ANSWERS[0] = IGNORED_ANSWERS[0], {}  # state_ignored answers for this call only (fix pass 6)
    try:
        hit = wipe_pieces(command, cwd, imps)
        if hit:
            return hit
        try:  # the whole second reading: an exception in it keeps the old judgement (memo prefixall-u1, fix pass 4)
            bare = without_wrappers(command, None) if whole is None else without_wrappers(whole, reading)
            return wipe_pieces(without_data(bare), cwd, imps) if bare is not None else 0
        except Exception:
            return 0
    finally:
        IGNORED_ANSWERS[0] = outer


def without_wrappers(command, reading=None):
    """`command` with every wrapper word the shared reading (shell_commands, command_position) takes off a command (the
    wrapper, its options and their values) cut out at its own place with the blanks after it, `xargs` and its options
    kept (the removal guard reads the command piped into it), every other character as it was (one blank left at
    each cut unless a blank or a tab is just before it or it starts the text); a `$(...)` command's
    wrappers too, inside a word kept or not. None when no word is cut, when the reading does not know the text or
    fails, and no word is cut from a command read again from a text handed to a shell (its places are in that text),
    one with no command word, a folder change (`env -C`, `sudo -D`), an `env -S` string (the value is the command),
    `doas -C` (it checks the configuration and runs nothing), a head the reading is not sure of (an option or a
    time outside its table) or a wrapper word to cut that holds `$(` or a backtick (the old reading takes the
    substitution as the head of a line, so no cut text equals the command without its wrappers; fix pass 3), and
    for a call of more than WRAPPER_CUT_CHARACTERS characters or WRAPPER_CUT_COMMANDS commands. `reading` is
    shell_commands(command) when the caller holds it (evidence_hit)."""
    try:
        if len(command) > WRAPPER_CUT_CHARACTERS:
            return None
        reading = shell_commands(command) if reading is None else reading
        if reading["unknown"] or len(reading["commands"]) > WRAPPER_CUT_COMMANDS:
            return None
        cuts = []
        for c in reading["commands"]:
            if "text" in c or c["command"] is None or c["chdir"] is not None or any(
                    u in ("wrapper-option", "timeout-duration") for u in c["unknown"]):
                continue
            own = wrapper_cuts(c["wrappers"])
            cuts.extend(own or ())
        outer = []
        for start, stop in sorted(cuts, key=lambda span: (span[0], -span[1])):
            if not outer or start >= outer[-1][1]:  # a span inside a word already cut (`sudo -u "$(timeout 5 id)"`)
                outer.append((start, stop))
        if not outer:
            return None
        regions = []  # the cuts with the blanks after them, cuts side by side as one
        for start, stop in outer:
            while stop < len(command) and command[stop] in " \t":
                stop += 1
            if regions and start <= regions[-1][1]:
                regions[-1][1] = stop
            else:
                regions.append([start, stop])
        kept, at = [], 0  # the slices left, joined once (fix pass 7: a cut each copied the rest of the text)
        for start, stop in regions:
            kept.append(command[at:start])
            if start and command[start - 1] not in " \t":  # fix pass 9: `true&env >x cat` is `true& >x cat`
                kept.append(" ")
            at = stop
        kept.append(command[at:])
        return "".join(kept)
    except Exception:  # a text this cut trips on keeps the old reading only
        return None


def wrapper_cuts(wrappers):
    """The spans of the wrapper words of one command to cut (without_wrappers), the words of `xargs` left out; None
    for `env -S`, `doas -C` and a word to cut that holds `$(` or a backtick. Each wrapper's options are read again as
    command_position reads them."""
    cuts, k = [], 0
    while k < len(wrappers):
        head = wrappers[k]
        name = os.path.basename(head["value"] or head["raw"])
        group, flags, k = [head], [], k + 1
        if name == "time":
            if k < len(wrappers) and wrappers[k]["value"] == "-p":
                group.append(wrappers[k])
                k += 1
        elif name == "repeat":
            group.append(wrappers[k])
            k += 1
        elif name in SH_WRAPPERS:
            noval, takes = SH_WRAPPERS[name]
            while k < len(wrappers):
                value = wrappers[k]["value"]
                if value == "--" or (name == "env" and value == "-"):
                    group.append(wrappers[k])
                    k += 1
                    if value == "--":
                        break
                    continue
                if not value.startswith("-") or value == "-":
                    break
                group.append(wrappers[k])
                k += 1
                if name == "nice" and re.fullmatch(r"-[0-9]+", value):
                    continue
                if value.startswith("--"):
                    key, eq, _ = value.partition("=")
                    flags.append(key)
                    if key in takes and not eq:
                        group.append(wrappers[k])
                        k += 1
                    continue
                for j in range(1, len(value)):
                    flag = "-" + value[j]
                    if flag in noval:
                        continue
                    flags.append(flag)
                    if flag in takes and j + 1 == len(value):
                        group.append(wrappers[k])
                        k += 1
                    break
            if name == "timeout":
                group.append(wrappers[k])
                k += 1
        if (name == "env" and ("-S" in flags or "--split-string" in flags)) or (name == "doas" and "-C" in flags):
            return None
        if name != "xargs":
            if any("$(" in w["raw"] or "`" in w["raw"] for w in group):
                return None  # fix pass 3: a substitution in a word to cut, no cut text for this command
            cuts.extend(w["span"] for w in group)
    return cuts


def wipe_pieces(command, cwd, imps):
    """state_wipe's reading of one text: each piece of its wipe_text between `;`, `&&`, `||`, `&`, `|`, `|&` and line
    breaks by wipe_segment, a piped piece with the words of the piece before it."""
    pieces = WIPE_PIECES.split(wipe_text(command))
    written = WIPE_PIECES.split(wipe_text(command, lower=False))
    written = written if len(written) == len(pieces) else None  # copy_pairs judges every reading then
    split = quoted_pieces(command, wipe_text)
    fed = None
    for k in range(0, len(pieces), 2):
        words = pieces[k].split()
        piped = k > 0 and pieces[k - 1] in ("|", "|&")
        hit = wipe_segment(words, fed if piped else None, cwd, imps, 0,
                           written[k].split() if written is not None else None, split)
        if hit:
            return hit
        fed = words
    return 0


def wipe_resolve(word, base):
    word = collapse(word)
    word = os.path.expanduser(word) if word.startswith("~") else word
    return os.path.join(base, word) if not os.path.isabs(word) else word


def wipe_name(word, cwd, imps, folders=True):
    """The guard for one path word of a write: a name or glob in the state folder that fits a guarded name; and, when
    `folders` (a removal, move or attribute change, not the target of a copy, which writes into a folder), the
    improve root or its state folder itself, or a name or glob in the improve root that fits `state`."""
    if "$" in word or "`" in word or not word:
        return 0
    full = wipe_resolve(word.rstrip("/") or "/", cwd)
    folder, name = os.path.split(full)
    if WIPE_GLOB.search(folder):
        return 0  # the folder part is built by the shell: not judged (README "Not refused")
    real, place = key_path(full), key_path(folder)
    for imp in imps:
        state = os.path.join(imp, "state")
        if folders and real in (imp, state):
            return 4
        if place == state:
            for guarded, guard in WIPE_NAMES:
                if fnmatch.fnmatchcase(guarded, name):
                    return guard
            if WIPE_GLOB.search(name) and not SHELL_ALIKE.fullmatch(name):  # fnmatch may misread it (seal_token)
                return 14  # as every glob after the state folder counted for guard 14 before
        if folders and place == imp and fnmatch.fnmatchcase("state", name):
            return 4
        top, base = os.path.split(imp)  # `rm -rf .impro*`: a glob beside the improve root that fits its name
        if folders and place == top and fnmatch.fnmatchcase(base, name) and (
                name.startswith(".") or not base.startswith(".")):  # a plain `*` skips a dot folder (no dotglob)
            return 4
    return 0


def wipe_start(word, cwd, imps):
    """True when a path word is at, under or above an improve root, or is the home folder or `/`."""
    if "$" in word or "`" in word or not word:
        return False
    real = key_path(wipe_resolve(word, cwd))
    if real in (key_path(os.path.expanduser("~")), key_path(os.sep)):
        return True
    return any(under(real, imp) or under(imp, real) for imp in imps)


def wipe_segment(words, fed, cwd, imps, depth, cased=None, pieces=frozenset()):
    """The guard state_wipe gives one simple command (its words, wipe_text), 0 when none; `fed` holds the words of
    the command piped into it, `cased` its words as written (copy_operands), `pieces` the parts of quoted words
    with a blank (quoted_pieces)."""
    i = 0
    while i < len(words) and (words[i] in PREFIX_WORDS - {"xargs"} or re.match(r"^\w+=", words[i])
                              or words[i].startswith("-") or words[i].isdigit()):
        i += 1
    if i >= len(words):
        return 0
    cmd, args = os.path.basename(words[i]), words[i + 1:]
    cargs = cased[i + 1:] if cased is not None and len(cased) == len(words) else None
    plain = [a for a in args if not a.startswith("-")]
    if depth < 3 and cmd == "eval":
        return wipe_segment(args, None, cwd, imps, depth + 1, cargs, pieces)
    flags_c = [k for k, a in enumerate(args) if re.fullmatch(r"-[a-z]*c[a-z]*", a)]
    if depth < 3 and cmd in SHELLS and flags_c:
        written = WIPE_PIECES.split(" ".join(cargs[flags_c[0] + 1:])) if cargs is not None else None
        for k in range(0, len(parts := WIPE_PIECES.split(" ".join(args[flags_c[0] + 1:]))), 2):
            hit = wipe_segment(parts[k].split(), None, cwd, imps, depth + 1,
                               written[k].split() if written is not None and len(written) == len(parts) else None,
                               pieces)
            if hit:
                return hit
        return 0
    if cmd == "xargs":
        if fed is not None and any(os.path.basename(a) in WIPE_WRITERS for a in args):
            lead = [w for w in fed if not (w in PREFIX_WORDS or re.match(r"^\w+=", w))]
            starts = [a for a in lead[1:] if not a.startswith("-")]
            if not starts or (lead and os.path.basename(lead[0]) == "find" and not any(
                    not a.startswith("-") for a in lead[1:2])):
                starts.append(".")  # `ls`, `find` with no start: the working folder
            if any(wipe_start(a, cwd, imps) for a in starts):
                return 4
        return wipe_segment(args, None, cwd, imps, depth, cargs, pieces) if args else 0
    if cmd in WRITE_COMMANDS | MOVE_COMMANDS | ATTR_COMMANDS:
        for a in plain:
            hit = wipe_name(a, cwd, imps)
            if hit:
                return hit
    if cmd in TARGET_COMMANDS - {"rsync"} and len(plain) >= 2:
        hit = wipe_name(plain[-1], cwd, imps, folders=False)
        if hit:
            return hit
    if cmd in COPY_TOOLS:  # the target folder and operands read once, as segment_writes adds them (copy_pairs)
        for target, sources in copy_pairs(cmd, args, cargs, pieces):
            hit = wipe_name(target, cwd, imps, folders=False) if sources else 0
            if hit:
                return hit
    if cmd == "rsync" and len(plain) >= 2:
        if wipe_start(plain[-1], cwd, imps) or ("--remove-source-files" in args and any(
                wipe_start(a, cwd, imps) and not any(under(imp, key_path(wipe_resolve(a, cwd))) for imp in imps)
                for a in plain[:-1])):
            return 4
    if cmd == "find" and find_writes(args):
        k = 0
        while k < len(args) and (args[k] in ("-h", "-l", "-p") or re.fullmatch(r"-o\d*", args[k]) or args[k] == "-d"):
            k += 2 if args[k] == "-d" else 1
        starts = []
        while k < len(args) and not args[k].startswith("-") and args[k] not in ("(", "!"):
            starts.append(args[k])
            k += 1
        if any(wipe_start(s, cwd, imps) for s in starts or ["."]):
            return 4
    if cmd == "git":
        return git_wipe(args, cwd, imps)
    return 0


def git_wipe(args, cwd, imps):
    """4 for `git clean` without `-n`/`--dry-run` over a start at, under or above an improve root (or no path) with
    `-x`/`-X`, or with the state folder not ignored by git (`git check-ignore`; a check that fails counts as not
    ignored), and for `git stash [push|save]` with `-a`/`--all` (or `-u` with the state folder not ignored) over
    such a path or none. `git -C <dir>` is followed; one built at run time counts as such a path."""
    here, k = cwd, 0
    while k < len(args) and args[k].startswith("-"):
        if args[k] == "-c" and k + 1 < len(args):
            value = args[k + 1]  # wipe_text is lower case: `-c name=value` is a setting, any other value a `-C` folder
            if "=" not in value:
                if "$" in value or "`" in value:
                    return 4 if args[k + 2:k + 3] in (["clean"], ["stash"]) else 0
                here = wipe_resolve(value, here)
            k += 2
            continue
        k += 1
    if k >= len(args) or args[k] not in ("clean", "stash"):
        return 0
    sub, rest = args[k], args[k + 1:]
    if sub == "stash":
        if rest[:1] and not rest[0].startswith("-"):
            if rest[0] not in ("push", "save"):
                return 0
            rest = rest[1:]
    flags, paths, k = set(), [], 0
    while k < len(rest):
        a = rest[k]
        if a == "--":
            paths += rest[k + 1:]
            break
        if a in ("-e", "-m", "--exclude", "--message", "--pathspec-from-file"):
            k += 2
            continue
        if a.startswith("--"):
            flags.add(a.split("=", 1)[0])
        elif a.startswith("-"):
            flags |= {"-" + c for c in a[1:]}
        else:
            paths.append(a)
        k += 1
    if not (not paths or any(wipe_start(p, here, imps) for p in paths)):
        return 0
    if sub == "clean":
        if flags & {"-n", "--dry-run"}:
            return 0
        if "-x" in flags or not state_ignored(here, imps):
            return 4
        return 0
    if flags & {"-a", "--all"}:
        return 4
    if flags & {"-u", "--include-untracked"} and not state_ignored(here, imps):
        return 4
    return 0


# state_ignored's answers by (folder, improve roots) inside one state_wipe call, None outside one: git is asked once
# per call for each, and again in the next call (fix pass 6: 200 `git clean -fd` pieces asked git 400 times)
IGNORED_ANSWERS = [None]


def state_ignored(here, imps):
    """state_ignored_asked, asked once per (folder, improve roots) inside one state_wipe call, the folder keyed by
    key_path (`-C .`, `-C ./` and the full path are one folder; `lnk/..` is the one above the link's target, as git
    finds it; fix pass 7)."""
    # a path that is no folder now (a missing name, a file, a dangling link before `..`) is keyed as written: its
    # letters may fold to another folder whose answer it must not take (fix pass 8)
    answers, key = IGNORED_ANSWERS[0], (key_path(here) if os.path.isdir(here) else here, tuple(imps))
    if answers is None:
        return state_ignored_asked(here, imps)
    if key not in answers:
        answers[key] = state_ignored_asked(here, imps)
    return answers[key]


def state_ignored_asked(here, imps):
    """True when each existing `<improve_root>/state` folder inside the work tree at `here` (the one git clean and
    git stash reach) is ignored by git; a folder or a check that cannot be read counts as not ignored."""
    if not os.path.isdir(here):
        return False
    rules = load_sibling("rules_layer")
    code, top = rules.git(Path(here), "rev-parse", "--show-toplevel")
    if code != 0 or not top:
        return False
    for imp in imps:
        state = os.path.join(imp, "state")
        if not os.path.isdir(state) or not under(key_path(state), key_path(top)):
            continue
        code, _ = rules.git(Path(here), "check-ignore", "-q", "--", state)
        if code != 0:
            return False
    return True


SEAL_SCAN = 1024  # first-level folders of a toplevel looked at for `<folder>/state/dispatch-seal`


def seal_at(folder):
    """True when anything stands at `<folder>/state/dispatch-seal` (a folder, a link, a FIFO, a file), or when that
    name cannot be checked (any error but a missing name)."""
    try:
        os.lstat(os.path.join(folder, "state", SEAL_NAME))
        return True
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError):
        return True


def repo_sealed(top, main_tree, root):
    """True when a repository (its toplevel and main worktree) holds a seal folder (seal_at): under improve_root from
    the user layer and the project layers of both, under the engine default `.improve`, or under any first-level
    folder, so a settings change does not hide one; a toplevel that cannot be listed, or one with more than
    SEAL_SCAN entries, counts as holding one."""
    rules = load_sibling("rules_layer")
    bases = [b for b in (top, main_tree) if b is not None]
    rels = {DEFAULT_RECORDS[1]}
    for base in bases:
        project, _ = rules.project_file(base)
        values, _ = rules.paths([user_layer(root), project], tracked=rules.tracked_file(top, main_tree))
        rels.add(values["improve_root"][0].strip("/"))
    for base in bases:
        if any(seal_at(os.path.join(base, rel)) for rel in rels):
            return True
        try:
            with os.scandir(base) as entries:
                for n, entry in enumerate(entries):
                    if n >= SEAL_SCAN or seal_at(entry.path):
                        return True
        except OSError:
            return True
    return False


def seal_scope(command, cwd, root):
    """True when the guard 14 evidence judgments (the seal writes, cd_seal_write, state_wipe, the closed allow list)
    apply to a call (change after order tda, choice a): the repository of the call's folder holds a seal folder
    (repo_sealed; a folder change in the command does not move it), the call's folder is not an existing absolute
    folder, or a path word of the command reaches a repository that holds one. Path words: every word and the value
    after its `=`, the part before a glob, `$`, backtick or brace, read from the call's folder and from every folder
    a literal `cd`, `pushd`, `-C`, `--directory`, `--git-dir`, `--work-tree` or `--chdir` names, as written and
    through links; a bare name only from such a folder. A command with a word built at run time or a folder change
    this reader cannot follow counts when it names the seal folder or a state folder. More than MAX_LOOKUPS other
    repositories, or a check that fails, count."""
    try:
        if not (isinstance(cwd, str) and os.path.isabs(cwd) and os.path.isdir(cwd)) or not isinstance(command, str):
            return True
        rules = load_sibling("rules_layer")
        top, main_tree = rules.git_layers(Path(cwd))
        if top is not None and repo_sealed(top, main_tree, root):
            return True
        local = [key_path(b) for b in (top, main_tree) if b is not None]
        text = command.replace("\\\r\n", "").replace("\\\n", "")
        parsed = parse(text)
        unsure = parsed is None or re.search(r"[()]", parsed["skel"]) is not None
        spans = [text[a:b] for a, b, _ in segments(parsed["skel"])] if parsed is not None else SEGMENT_BREAK.split(text)
        bases, words = [cwd], set()
        for span in spans:
            raws = SHELL_WORD.findall(span)
            plain = [unquote(w) for w in raws]
            for k, (raw, w) in enumerate(zip(raws, plain)):
                unsure = unsure or "$" in raw or "`" in raw or w == "popd"
                value = None
                if w in ("cd", "pushd") or w in BASE_FLAGS:
                    value = plain[k + 1] if k + 1 < len(plain) else ""
                    if not value or value.startswith("-") or re.search(r"[$`*?\[{]", raws[k + 1]):
                        unsure = True
                        value = None
                elif any(w.startswith(f + "=") for f in BASE_FLAGS[1:]):
                    value = w.split("=", 1)[1]
                elif w.startswith("-C") and len(w) > 2:
                    value = w[2:]
                if value:
                    value = os.path.expanduser(value)
                    for base in list(bases):
                        if len(bases) < MAX_BASES:
                            bases.append(os.path.normpath(os.path.join(base, value)))
                for part in {w, w.split("=", 1)[1] if "=" in w else w}:
                    part = re.split(r"[$`*?\[{]", part, maxsplit=1)[0]
                    if part and not part.startswith("-"):
                        words.add(part)
        found = {}
        for word in words:
            word = os.path.expanduser(word)
            bare = "/" not in word
            for base in ([word] if os.path.isabs(word) else bases[1:] if bare else bases):
                full = os.path.normpath(os.path.join(base, word))
                for path in {full, os.path.realpath(full)}:
                    real = key_path(path)
                    if any(under(real, t) for t in local):
                        continue
                    here = path
                    while not os.path.isdir(here) and os.path.dirname(here) != here:
                        here = os.path.dirname(here)
                    while not os.path.lexists(os.path.join(here, ".git")) and os.path.dirname(here) != here:
                        here = os.path.dirname(here)
                    if not os.path.lexists(os.path.join(here, ".git")):
                        continue
                    if here not in found:
                        if len(found) >= MAX_LOOKUPS:
                            return True
                        t, m = rules.git_layers(Path(here))
                        found[here] = t is not None and repo_sealed(t, m, root)
                    if found[here]:
                        return True
        if unsure:
            norm = normalized(text)
            state = state_rel(cwd, root)
            return SEAL_NAME in norm or state in norm or DEFAULT_RECORDS[1] + "/state" in norm
        return False
    except Exception:  # a defect here must not take the seals out of the judgement
        return True


def seal_path(real, root):
    """True when the real path is inside the order seal folder `<improve_root>/state/dispatch-seal/` of its
    repository."""
    if SEAL_SEGMENT.search(real.lower().replace(os.sep, "/")) is None:
        return False
    return any(inside(real, str(f / SEAL_NAME)) for f in state_folders(real, root))


def guarded_text(tool, tool_input, root=None):
    """True when the call's command or path names something the evidence guard watches: the user's ~/.claude
    (`~/`, `$HOME/`, its absolute path), the review exemption file or the baseline state. A refusal on a failed
    judgement is kept to these, so a project's own `.claude/` folder and plain commands elsewhere are never stopped
    by a defect of the guard."""
    text = tool_input.get("command") if tool == "Bash" else tool_input.get("file_path")
    text = text if isinstance(text, str) else ""
    claude = claude_dir(root)
    needles = GUARDED_NEEDLES + ("home/.claude", str(claude).lower(), os.path.realpath(claude).lower())
    # also the text with quotes, `$` and braces dropped, so `"$HOME"/.claude` and `~/".claude"` are seen, and its
    # words folded as the matchers fold them (collapse, fold_dots), so `~//.claude` and `~/x/../.claude` are seen
    plain = normalized(text)
    folded = " ".join(fold_dots(w) for w in plain.split())
    return any(n in variant for variant in (text.lower(), plain, folded) for n in needles)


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


PLACED_FOLDERS = ("agents", "rules", "commands", "scripts")
CLAUDE_MD_MARKS = ("DEVENV:START", "DEVENV:END")
PLACED_REASON = (
    "[devenv] Denied: this call would change a file that /devenv:setup placed under ~/.claude (an agent definition, "
    "a rule, a command or a script) or the devenv block of ~/.claude/CLAUDE.md, and a session does not change those. "
    "Change the file under baseline/files/ in the engine repository and place it with /devenv:setup. "
    "A Write or an Edit that leaves the block as it is passes.")


def placed_targets(root):
    """The files the baseline placed or ships under the claude folder, as relative paths in lower case: the keys of
    `files` in the install record (a string, relative, with no `..` or empty part; `\\` read as `/`) together with
    the bundle's files under PLACED_FOLDERS (baseline/files/). A record that is missing, unreadable, no object or
    without a `files` object adds no key; ValueError when neither gives a name."""
    keys = set()
    try:
        record = json.loads(load_sibling("devenv_state").regular_text(claude_dir(root) / "state" / BASELINE_STATE))
    except (OSError, ValueError):
        record = None
    files = record.get("files") if isinstance(record, dict) else None
    if isinstance(files, dict):
        for key in files:
            if not isinstance(key, str):
                continue
            parts = key.replace("\\", "/").split("/")
            if any(part in ("", "..") for part in parts):
                continue  # an unsafe key protects nothing; the other keys still count
            keys.add("/".join(parts).lower())
    bundle = SCRIPTS_DIR.parent / "baseline" / "files"
    shipped = set()
    try:
        for folder in PLACED_FOLDERS:
            for path in (bundle / folder).rglob("*"):
                if path.is_file():
                    shipped.add(path.relative_to(bundle).as_posix().lower())
    except OSError:  # an unreadable bundle lists nothing; the record's keys still count
        shipped = set()
    found = keys | shipped
    if not found:
        raise ValueError("no placed file list: the install record has no files and the bundle lists none")
    return found


def placed_token(root, targets):
    """Accepts a normalized path token naming one of `targets` (placed_targets) under the claude folder, or a glob
    in the folder of one of them that fits its name."""
    prefixes = claude_prefixes(root)
    names = {}
    for target in targets:
        folder, _, name = target.rpartition("/")
        names.setdefault(folder, set()).add(name)

    def matches(token):
        token = collapse(token).rstrip("/")
        for p in prefixes:
            if not token.startswith(p + "/"):
                continue
            rel = token[len(p) + 1:]
            if rel in targets:
                return True
            folder, _, glob = rel.rpartition("/")
            if folder in names and any(fnmatch.fnmatch(n, glob) for n in names[folder]):
                return True
        return False
    return matches


def placed_path(real, root):
    """True when the real path is a file the baseline placed or ships under the claude folder (placed_targets)."""
    claude = claude_dir(root)
    return any(same_path(real, str(claude / key)) for key in placed_targets(root))


def claude_md_hit(tool, tool_input, root):
    """True when a Write or an Edit of <claude>/CLAUDE.md would change its devenv block. The block is the text from
    the start of the first line holding the start mark to the end of the last line after it holding the end mark
    (to the end of the text without one). The text the call leaves (an Edit: every place `old_string` fits
    replaced; a Write: `content`) must keep both the lines holding a mark and the block exactly as they are now. Lines
    are split as baseline_sync.parse_doc splits them when it looks for the block (a line feed ends a line, nothing
    else does), and the file is read as bytes, so no other character can move a mark. An empty or missing
    `old_string`, an `old_string` the file does not hold word for word (the tool may match it another way) and a
    field that is no string count as a change, a file that cannot be read is a change, a missing file is an empty
    text. An Edit with an empty `new_string` is judged on both texts: as written, and with the line feed after each
    place taken too (the tool does that)."""
    path = tool_input.get("file_path")
    claude_md = str(claude_dir(root) / "CLAUDE.md")
    if tool not in ("Write", "Edit") or not isinstance(path, str) or not path or "\x00" in path \
            or not same_path(os.path.realpath(path), claude_md):
        return False
    sync = load_sibling("baseline_sync")
    try:
        now = load_sibling("devenv_state").regular_bytes(claude_md).decode("utf-8")
    except FileNotFoundError:
        now = ""
    except (OSError, ValueError):  # a folder, a FIFO, a text that is not UTF-8
        return True
    trimmed = None
    if tool == "Write":
        after = tool_input.get("content")
        if not isinstance(after, str):
            return True
    else:
        old, new = tool_input.get("old_string"), tool_input.get("new_string")
        if not isinstance(old, str) or not isinstance(new, str) or not old:
            return True
        if old not in now:
            return True
        after = now.replace(old, new)
        if not new:  # the tool also takes one line feed (LF or CRLF) after each place an empty new_string empties
            trimmed = re.sub(re.escape(old) + "(?:\r\n|\n)?", "", now)

    def shape(text):
        doc = sync.parse_doc(text.encode("utf-8"))
        lines = [ln + end for ln, end in zip(doc.lines, doc.ends)]
        marked = [ln for ln in lines if any(m in ln for m in CLAUDE_MD_MARKS)]
        start = next((i for i, ln in enumerate(lines) if CLAUDE_MD_MARKS[0] in ln), None)
        if start is None:
            return marked, ""
        end = max((i for i in range(start, len(lines)) if CLAUDE_MD_MARKS[1] in lines[i]), default=len(lines) - 1)
        return marked, "".join(lines[start:end + 1])
    try:
        if trimmed is not None and shape(now) != shape(trimmed):
            return True
        return shape(now) != shape(after)
    except (ValueError, sync.SyncError):  # a text that cannot be encoded or parsed is a change
        return True


LINK_REASON = ("[devenv] Denied: this path is a hard link to a guarded file (the baseline state, a file the baseline "
               "places or ships, the devenv block file ~/.claude/CLAUDE.md, the plugin install record, the user rules "
               "file or the lane ledger), so writing it changes that file. Remove the link outside the session.")


def guarded_inodes(root, claude_md=True) -> set:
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
    try:
        files += [claude / key for key in placed_targets(root)] + ([claude / "CLAUDE.md"] if claude_md else [])
    except Exception:  # the placed file list cannot be read: the other files still count
        pass
    found = set()
    for path in files:
        try:
            st = os.stat(path)
        except OSError:
            continue
        found.add((st.st_dev, st.st_ino))
    return found


def linked_to_guarded(path, root, cache, cwd=None) -> bool:
    """True when `path` is an existing regular file with more than one name whose inode is a guarded file's: a
    hard link made before the guard saw it. A relative path is taken from the input's folder `cwd` (not the hook
    process's own). `cache` keeps the guarded set for one call."""
    if not isinstance(path, str) or not path or "\x00" in path:
        return False
    full = os.path.expanduser(collapse(path))
    if not os.path.isabs(full) and isinstance(cwd, str) and cwd and "\x00" not in cwd:
        full = os.path.join(cwd, full)
    try:
        st = os.stat(full)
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
                 "the session. A command this hook cannot read exactly (a capital name assigned before it, a builtin, "
                 "a variable or a runner option before the command word, find -exec) is refused when it names this "
                 "script; call the engine in one plain command.")
HOOK_STATE_REASON = ("[devenv] Denied: the hooks' own state is written only by the hooks, so a tool call may not change "
                     "it: the context stop's block counts (~/.claude/state/context-guard), the Agent gate's notice "
                     "markers (~/.claude/state/agent-gate-off, ~/.claude/state/agent-naming-off), the evidence check's "
                     "seals "
                     "(~/.claude/state/evidence-seal), the report-turn markers and read plans "
                     "(~/.claude/state/report-turn, ~/.claude/state/read-plan), the return gate's saved returns "
                     "(~/.claude/state/returns) and its once-only markers (the plugin data folder's handback/), the "
                     "list of the texts subagents wrote (~/.claude/state/lane-files), and "
                     "the lean mode state file (~/.claude/state/lean-mode.json), which only the lean skills write.")
HOOK_STATE_FOLDER_REASON = (HOOK_STATE_REASON + " A copy, move, install, sync or unpack whose target is the state "
                            "folder ~/.claude/state itself is refused whatever its source; name the target file in full "
                            "(~/.claude/state/<name>) and it is judged by that name.")
ENGINE_NAME = "devenv_engine.py"
LEAN_STATE = "lean-mode.json"  # the lean state file: the one file (not a folder) in HOOK_STATE_FOLDERS
HOOK_STATE_FOLDERS = ("context-guard", "agent-gate-off", "agent-naming-off", "evidence-seal", "report-turn",
                      "read-plan", "returns", "lane-files", LEAN_STATE)  # <claude>/state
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


def state_folder_token(root):
    """Accepts a normalized target token that is the shared state folder <claude>/state itself, which holds the lean
    state file among other files: the token with `//` and `/./` folded and a trailing `/`, `//` or `/.` taken off (a
    `..` is folded by writes_to, which asks it again). Refused by default, whatever the source (segment_writes reads
    these attributes): a copy, move, install, link or sync whose last word or target folder (`-t`, copy_pairs) is the
    folder (`targets`, any `source`), and an unpack into it
    (`unpack`: the folder flags of each tool; a tar-family command in create mode reads the folder, tar_creates). A
    target written out to its file name is judged by that name by the hook state guard."""
    bases = {p + "/state" for p in claude_prefixes(root)}

    def matches(token):
        token = collapse(token)
        while token.endswith("/.") or (token.endswith("/") and len(token) > 1):
            token = token[:-2] if token.endswith("/.") else token[:-1]
        return token in bases
    matches.targets = MOVE_COMMANDS | TARGET_COMMANDS | {"pax", "cpio"}
    matches.source = lambda token: True
    matches.unpack = dict({t: ("-c", "--directory") for t in TAR_TOOLS}, unzip=("-d",), cpio=("-d", "--directory"),
                          **{"7z": ("-o",), "7za": ("-o",), "7zz": ("-o",)})
    return matches


def hook_state_ancestors(root):
    """Folders whose removal or move takes a hook state folder or the entry script with it (for the lean state file,
    a file, the folders above it only: the file itself is the hook state token's)."""
    found = set(ancestors_of(root, "plugins", "data")) | ancestors_of(root, "scripts")
    for f in HOOK_STATE_FOLDERS:
        found |= ancestors_of(root, "state") if f == LEAN_STATE else ancestors_of(root, "state", f)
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
    """True when a Bash command may run a lane ledger change (engine_change with the `lanes` command, or
    runpy_names), judged on ledger_text: quoted strings and comments as written."""
    return engine_change(ledger_text(command), "lanes", "lane_ledger", set(load_sibling("lane_ledger").MUTATING),
                         LANES_READS) or runpy_names(command, "lane_ledger")


def review_change(command):
    """True when a Bash command may record a review round (engine_change with the `review` command, or runpy_names),
    judged on ledger_text."""
    return engine_change(ledger_text(command), "review", "review_rounds", {"record"}, REVIEW_READS) \
        or runpy_names(command, "review_rounds")


SUBAGENT_DISPATCH_REASON = ("[devenv] Denied: dispatch order/close/merge/plan runs in the main session only: `order` "
                            "writes the order's seal, `close` its closed marker, `merge` a merge and `plan` an order "
                            "file. A subagent may run `dispatch order --dry-run` (without --reseal), `dispatch plan "
                            "--dry-run` and `dispatch audit`.")
DISPATCH_READS = {"audit", "--help", "-h"}


DISPATCH_MODULE = re.compile(r"(?:^|[\s;&|(])-m\s*(?:\S*[./])?dispatch_check(?:\.py)?(?=[\s;&|)<>]|$)"
                             r"|run_module.*dispatch_check|import\s+dispatch_check|from\s+dispatch_check\s", re.S)
# Written so that no part can match the same text two ways (judge M6: `.*` and `\S*` made it backtrack with the cube
# of the length): between the script and the pipe, any character but a line break, `|`, `;` and `&`, or the `&` and
# `|` of a redirection (`2>&1`, `&>`, `>|`).
DISPATCH_STDIN = re.compile(r"<\s*[^\s<]*dispatch_check\.py|dispatch_check\.py(?:[^\n|;&]|(?<=[<>])&|&(?=>)|(?<=>)\|)*"
                            r"\|&?\s*(?:[^\s|]*/)?(?:python[0-9.]*|uv|uvx|pipx|poetry|pipenv)(?=[\s;&|)]|$)")
DISPATCH_VARIABLE = re.compile(r"devenv_engine\S*(?:\s+-\S+)*\s+[\"']?(?:\$|`)")  # `devenv_engine.py $X order`
REDIRECT_AMP = re.compile(r"[0-9]*>&[0-9-]+|&>>?")  # `2>&1`, `>&2`, `&>file`: an `&` that joins no command
# A redirection operator (a descriptor number before it included) and its word: `2>&1`, `>| f`, `<<< x`, `3<&0`,
# `&>/dev/null`, `<> f`. Neither is an argument of the command, wherever it stands (main decision 1).
REDIRECTION = re.compile(r"\d*(?:<<<|<<-?|<>|>>|>\||>&|<&|&>>|&>|>|<)[ \t]*[^\s;&|()<>]*")
UNSURE_WORD = re.compile(r"[$`*?\[{\\]")  # a word the shell builds at run time: a variable, a substitution, a glob


DISPATCH_VALUE_OPTIONS = ("--home", "--reseal", "--judged", "--timeout", "--sorted", "--reason", "--tree", "--paths",
                          "--raise", "--role")  # main() reads
DRY_RUN_VALUES = {"order": {"--home"}, "plan": {"--home", "--tree", "--paths", "--raise"}}  # options each dry run takes
ROLES = ("review", "judge", "goal")  # the values of `plan --role`


def role_read(args):
    """True when the words after dispatch_check.py are `plan <area folder> <name> --role review|judge|goal` with at
    most `--dry-run` and `--home <dir>` besides, as dispatch_check.main reads them: an option that takes a value takes
    the next word, `--role` stands after `plan` and both its positionals, and no option or `--dry-run` is given twice.
    That call writes nothing (revplan, B4); `--tree`, `--paths` or `--raise` with it is refused, and so is an option
    before `plan`, the first argument."""
    if args[:1] != ["plan"]:
        return False
    rest, given, role, i = [], set(), None, 0
    while i < len(args):
        arg = args[i]
        if arg in DISPATCH_VALUE_OPTIONS:
            if arg in given or i + 1 >= len(args) or not args[i + 1] or (arg == "--role" and (
                    len(rest) != 3 or rest[0] != "plan")):
                return False
            role = args[i + 1] if arg == "--role" else role
            given.add(arg)
            i += 2
            continue
        if arg == "--dry-run":
            if arg in given:
                return False
            given.add(arg)
        elif arg.startswith("-"):
            return False
        else:
            rest.append(arg)
        i += 1
    return given <= {"--role", "--home", "--dry-run"} and role in ROLES and len(rest) == 3 and rest[0] == "plan"


def dispatch_dry_run(command):
    """True for the subagent forms of the dispatch command that write nothing: a single plain command (no `;`, `&`,
    `|`, line break, `#`, `$`, backtick or `<`; `2>&1`-style redirections aside, no `NAME=value` word) that runs
    `devenv_engine.py dispatch` or `dispatch_check.py` with arguments that dispatch_check.main reads as `order
    --dry-run <order file>` or `plan --dry-run <area folder> <name>` (gradeplan U2): an option that takes a value
    takes the next word (`--home --dry-run` is a home, so is `--tree --dry-run` a tree), and only the options of
    DRY_RUN_VALUES may be given; or, through `dispatch_check.py` only, `plan <area folder> <name> --role <role>`
    (role_read), which writes nothing with `--dry-run` or without."""
    text = REDIRECT_AMP.sub(" ", command)
    if re.search(r"[;&|\n\r#$`<]", text):
        return False
    try:
        words = shlex.split(re.sub(r"[0-9]*>>?\s*\S+", " ", text))  # an output redirection is no argument
    except ValueError:
        return False
    if any(re.match(r"^\w+=", w) for w in words):
        return False
    args = None
    for i, word in enumerate(words):
        name = os.path.basename(word).lower()
        if name.startswith("devenv_engine"):
            j = i + 1
            while j < len(words) and words[j].startswith("-"):
                j += 1
            if words[j:j + 1] != ["dispatch"]:
                return False
            args = words[j + 1:]
            break
        if name == "dispatch_check.py":
            args = words[i + 1:]
            if role_read(args):  # the script only: the entry's `dispatch plan --role` stays as before
                return True
            break
    if args is None:
        return False
    rest, dry, given, i = [], False, set(), 0
    while i < len(args):
        arg = args[i]
        if arg in DISPATCH_VALUE_OPTIONS:
            given.add(arg)
            i += 2
            continue
        if arg == "--dry-run":
            dry = True
        elif arg.startswith("-"):
            return False
        else:
            rest.append(arg)
        i += 1
    if not dry or not rest or rest[0] not in DRY_RUN_VALUES or not given <= DRY_RUN_VALUES[rest[0]]:
        return False
    return len(rest) == (3 if rest[0] == "plan" else 2)


def dispatch_change(command):
    """True when a Bash command may run `dispatch order` or `dispatch close`: engine_change with the `dispatch`
    command or runpy_names (judged on ledger_text), the module run as `-m dispatch_check` or through
    `runpy.run_module` or an import, the script fed to an interpreter's standard input, or the entry with a variable
    or command substitution in its command place (`devenv_engine.py $X order`). The one exception is
    dispatch_dry_run (the module and standard input forms have none): it writes nothing. The entry with a word built
    at run time in its command place, after its flags and redirections (entry_word_unsure), counts too."""
    text, base = ledger_text(command), literal_data_cut(command)
    if DISPATCH_MODULE.search(normalized(base)) or DISPATCH_STDIN.search(normalized(base)) \
            or DISPATCH_VARIABLE.search(base) or entry_word_unsure(base):
        return True
    if not (engine_change(text, "dispatch", "dispatch_check", {"order", "close"}, DISPATCH_READS)
            or runpy_names(command, "dispatch_check")):
        return False
    return not dispatch_dry_run(command)


def entry_word_unsure(command):
    """True when the word after the fixed entry `devenv_engine*` (its flags and redirections skipped) is built at run
    time: it holds `$`, a backtick, a glob character, a brace or a backslash, so this reader cannot name the engine
    command it runs (main decision 1, fail-closed)."""
    text = re.sub(r"[\"']", "", command.replace("\\\r\n", "").replace("\\\n", "").lower())
    for fragment in SEGMENT_BREAK.split(REDIRECTION.sub(" ", text)):
        words = [w for w in re.split(r"[\s()]+", fragment) if w]
        for i, word in enumerate(words):
            if os.path.basename(word).startswith("devenv_engine"):
                j = i + 1
                while j < len(words) and words[j].startswith("-"):
                    j += 1
                if j < len(words) and UNSURE_WORD.search(words[j]):
                    return True
    return False


def ledger_text(command):
    """The text the subagent ledger guards judge: a simple form with only the heredoc bodies a data reader takes
    taken out (python's included, C-79), quoted strings and comments as written; any other command whole, without
    the bodies literal_data_cut takes out."""
    command = literal_data_cut(command)
    text = scan(command, bodies_only=True) if simple_form(command) else None
    return command if text is None else text


def literal_data_cut(command):
    """The command with the body of each heredoc that is data whatever else the command holds taken out: its word is
    quoted (bash expands nothing in the body), a data reader takes it (data_ops: `cat`, `tee`, and no shell or other
    program after a pipe), python does not (python runs its input) and the body names no guarded place
    (GUARDED_NEEDLES, or `.claude/`; such a body is judged as before). So backticks and script names in a verdict
    written with `cat > <path> <<'DEVENV_VERDICT_EOF'` are not commands (main decision 2, TD-057); the target path
    stays. Any other heredoc, and a command this reader cannot parse, is left as written."""
    if not isinstance(command, str) or "<<" not in command:
        return command
    parsed = parse(command)
    if parsed is None:
        return command
    allowed = data_ops(command, parsed)
    skel = parsed["skel"]
    segs = segments(skel)
    cuts = []
    for op, start, stop in parsed["bodies"]:
        m = HEREDOC_OPEN.match(command, parsed["ops"][op][1])
        if op not in allowed or m is None or m.group(4) is not None:
            continue
        pos = parsed["ops"][op][1]
        chain = [next(k for k, (a, b, _) in enumerate(segs) if a <= pos < b)]
        while segs[chain[-1]][2] in ("|", "|&"):
            chain.append(chain[-1] + 1)
        names = [skel[segs[k][0]:segs[k][1]].split()[:2] for k in chain]
        if any(w and (PYTHON.fullmatch(w[0]) or w == ["uv", "run"]) for w in names):
            continue
        body = command[start:stop].lower()
        if any(n in variant for variant in (body, normalized(body)) for n in GUARDED_NEEDLES + ("home/.claude",
                                                                                                ".claude/")):
            continue
        cuts.append((start, stop))
    out, at = [], 0
    for start, stop in cuts:
        out.append(command[at:start])
        at = stop
    return "".join(out) + command[at:]


def runpy_names(command, script):
    """True when ledger_text names `run_path` and the script: a `python -c` that runs the ledger script through
    runpy. Code inside a python heredoc body is not judged (C-79), so `python3 - <<'EOF'` with runpy in its body
    passes (a known limit)."""
    text = ledger_text(command).lower()
    return "run_path" in text and script in text


SCRIPT_RUNNERS = {"runpy", "pdb", "trace", "cprofile", "profile"}  # `python -m <these> <file>` runs the file


def engine_change(command, entry_command, script, mutating, reads):
    """True when a Bash command may run a change of the engine command `entry_command`. Through the fixed entry
    (`devenv_engine.py [--gate ...] <entry_command> <command>`, its flags skipped) only a literal read command passes,
    so a variable, a command substitution or an xargs placeholder in that place is refused. The script itself
    (`<script>.py`, a file name starting with `test_` aside, or `-m <script>`) is refused when any later word of the
    same simple command is a change command, or when the command runs it (`-m`, the script as the program, or an
    interpreter, shell, `run_path` or `devenv-py` word anywhere before it in that command, its options included,
    unless a `-m <module>` there runs another module than SCRIPT_RUNNERS, as `python3 -m py_compile <file>` does)
    and no read command follows it at once. Not caught: a whole command held in a variable or built in a script
    file."""
    def runs(word):  # a word that runs a script given later in the same command
        base = os.path.basename(word)
        return bool(RUNS_CODE.match(base)) or "run_path" in word or base in SHELLS or base.startswith("devenv-py")
    # a redirection and its word are no argument wherever they stand, and the `&` of `2>&1` joins no command
    for fragment in SEGMENT_BREAK.split(REDIRECTION.sub(" ", normalized(command))):
        words = [w for w in WORD_BREAK.split(fragment) if w]
        lead = 0
        while lead < len(words) and (words[lead] in PREFIX_WORDS or re.match(r"^\w+=", words[lead])):
            lead += 1  # `env X=1 <program>`: the program is the first other word
        for i, word in enumerate(words):
            name = os.path.basename(word)
            if name.startswith("devenv_engine"):
                # wherever `entry_command` stands after the entry in this command, the word after it is a read
                if any(w == entry_command and (words[k + 1] if k + 1 < len(words) else "") not in reads
                       for k, w in enumerate(words) if k > i):
                    return True
                continue
            module = word == "-m" + script or (i > 0 and words[i - 1] == "-m" and name in (script, script + ".py"))
            if not (module or (script in name and name.endswith(".py") and not name.startswith("test_"))):
                continue
            after = words[i + 1:]
            if any(w in mutating for w in after):
                return True
            other = [words[k + 1] for k in range(i - 1) if words[k] == "-m" and words[k + 1] not in SCRIPT_RUNNERS]
            if (module or i == lead or (any(runs(w) for w in words[:i]) and not other)) and \
                    (after[:1] or [""])[0] not in reads:
                return True
    return False


# C-79, the evidence guard's second layer: in a command this reader fully follows (a simple form), comments, quoted
# strings holding whitespace, and heredoc bodies and here-strings a data reader takes are data and are taken out
# before the evidence judgement. Any other command is judged whole, as before, with the text it feeds a shell added
# (without_data).
SHELL_WORDS = SHELLS | {"source", "eval"}
UNSURE = re.compile(r"\$[(\[{']|`|\\[ \t]|\(\(")  # $( $[ ${ $' and backticks, an escaped blank, ((
HEREDOC_OPEN = re.compile(r"<<(-?)[ \t]*(?:'([A-Za-z_][\w-]*)'|\"([A-Za-z_][\w-]*)\"|([A-Za-z_][\w-]*))"
                          r"(?=[\s;&|()<>]|$)")
PATH_LIKE = re.compile(r"[/~$.]")
SEPARATOR = re.compile(r"[;&|\n]")
# a quoted string with a blank keeps its text when it may name a guarded path: it holds `/` or a guarded name
KEEP_NAMES = ("/", "review-", ".jsonl", ".claude", ".improve")
RESERVED = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "for", "case", "esac", "select",
            "function", "coproc", "!", "{", "}", "[[", "]]", "repeat", "foreach"}
RUNS_NEXT = PREFIX_WORDS | {"doas", "builtin", "noglob", "nocorrect", "-"}  # a word that runs the words after it
ODD_WORD = re.compile(r"[$*?\[{]")
SHELL_NAMES = "|".join(sorted(SHELLS))
PIPE_SHELL = re.compile(r"\|&?\s*(?:\S*/)?(?:" + SHELL_NAMES + r")(?=[\s;&|)]|$)|(?:^|[\s;&|(])(?:\S*/)?(?:"
                        + SHELL_NAMES + r"|source|\.)(?=[\s;&|)]|$)[^\n;&|]*?<<<")
QUOTED = re.compile(r"'([^']*)'|\"((?:[^\"\\]|\\.)*)\"")
# Data readers: the programs whose heredoc body or here-string is data, matched by their literal name and flags.
PYTHON = re.compile(r"python[0-9.]*")
# Quote readers: the programs whose quoted arguments are data, the data readers included.
QUOTE_READERS = {"echo", "printf", "grep", "egrep", "fgrep", "rg"}
# Commands that run nothing they are given: next to a data reader that writes a file, only these may run.
PLAIN_COMMANDS = {"echo", "printf", "ls", "cat", "wc", "head", "tail", "mkdir", "chmod", "touch", "pwd", "true",
                  "test", "date", "sleep", "cd", "rm", "mv", "cp"}
# Shell builtins, which no file on PATH can stand in for: after a data reader writes a file, only these may run.
BUILTINS = {"echo", "printf", "cd", "pwd", "true", "test", ":"}
# Commands that place no program on PATH (with no output to a file and `rg` with no `--pre`): next to a reader
# other than python, only these may run, so no other program can take the reader's name in the same call.
NO_INSTALL = (PLAIN_COMMANDS - {"cp", "mv", "chmod"}) | BUILTINS | {"grep", "rg", "set"}
# Words that open or close a group: with any of them the input's output order is not the order this reader follows.
GROUP_WORDS = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "for", "case", "esac", "select",
               "repeat", "foreach"}
# Words that rename or rewire a command or a descriptor: with any of them a heredoc body is not data.
REWIRE_WORDS = {"alias", "function", "hash", "enable", "disable", "autoload", "exec", "coproc", "read", "mapfile",
                "readarray", "getopts", "vared", "declare", "typeset", "local"}
REWIRE_TEXT = re.compile(r"[<>]\(|\(\s*\)|/dev/fd|/dev/tcp|/dev/udp|/proc/")
PATH_SET = re.compile(r"^(?:path|fpath)\+?=")
REDIR = re.compile(r"\d*(?:<<<|<<-?|<>|>>|>\||>&|<&|&>>|&>|>|<)")
TOKEN = re.compile(r"\d*(?:<<<|<<-?|<>|>>|>\||>&|<&|&>>|&>|>|<)|[^\s<>]+")
SAFE_EQUALS = re.compile(r"^-{0,2}[a-z_][\w.-]*\+?=(?!=)")  # an assignment or an option value, not zsh's `==x`


def parse(command):
    """The command read left to right as bash and zsh read it: a dict with the spans of its quoted strings,
    comments, heredoc bodies (op index, start, end) and heredoc and here-string operators (kind, position, word span),
    and a skeleton of the same length (quoted strings as Q, escapes as QQ, joined lines, comments, heredoc bodies and
    their end lines as blanks, heredoc words as H). None when this reader cannot follow it: a heredoc word it does
    not know, a heredoc end line it cannot find, a continued line in an unquoted heredoc body, an unclosed quote, a
    `#` after `(`, `<` or `>` (zsh may read it as part of a word), a here-string with no word."""
    n = len(command)
    skel, quotes, comments, bodies, ops, pending = list(command), [], [], [], [], []
    i, prev, end = 0, None, 0

    def blank(start, stop):
        skel[start:stop] = " " * (stop - start)
    while i < n:
        ch = command[i]
        if ch == "\\" and i + 1 < n:
            if command[i + 1] == "\n":
                blank(i, i + 2)  # a joined line: the shell reads on as if the break were not there
            else:
                skel[i:i + 2], prev = "QQ", "Q"
            i += 2
            continue
        if ch == "#" and (prev is None or prev in " \t\n;&|)"):  # a word starts here: a comment to the line end
            end = command.find("\n", i)
            end = n if end < 0 else end
            comments.append((i, end))
            blank(i, end)
            i = end
            continue
        if ch == "#" and prev in "(<>":
            return None
        if command.startswith("<<<", i):
            ops.append(["hs", i, None])
            i, prev = i + 3, "<"
            continue
        if command.startswith("<<", i):
            m = HEREDOC_OPEN.match(command, i)
            if m is None:
                return None
            dash = m.group(1) == "-"
            pending.append((len(ops), dash, m.group(2) or m.group(3) or m.group(4), m.group(4) is not None))
            ops.append(["hd", i, None])
            skel[i + 2 + dash:m.end()] = ["H" if c not in " \t" else c for c in command[i + 2 + dash:m.end()]]
            i, prev = m.end(), "H"
            continue
        if ch == "\n" and pending:
            i += 1
            for k, (op, dash, word, unquoted) in enumerate(pending):
                if k:
                    if end >= n:
                        return None
                    i = end + 1
                start = i
                while True:  # the body ends at a line that is exactly the word (leading tabs dropped for `<<-`)
                    if i >= n:
                        return None
                    end = command.find("\n", i)
                    end = n if end < 0 else end
                    line = command[i:end]
                    if (line.lstrip("\t") if dash else line) == word:
                        break
                    if unquoted and line.endswith("\\"):
                        return None  # bash joins a continued body line with the next before it looks for the end
                    i = end + 1
                bodies.append((op, start, i))
                blank(start, end)
            i, pending, prev = end, [], "\n"
            continue
        if ch in "'\"":
            j = i + 1
            while j < n and command[j] != ch:
                j += 2 if (ch == '"' and command[j] == "\\") else 1
            if j >= n:
                return None
            quotes.append((i, j + 1))
            skel[i:j + 1] = "Q" * (j + 1 - i)
            i, prev = j + 1, "Q"
            continue
        i, prev = i + 1, ch
    if pending:
        return None
    for op in ops:
        if op[0] == "hs":  # the here-string word: up to a blank or an operator
            start = op[1] + 3
            while start < n and skel[start] in " \t":
                start += 1
            stop = start
            while stop < n and skel[stop] not in " \t\n;&|()<>":
                stop += 1
            if stop == start:
                return None
            op[2] = (start, stop)
    return {"skel": "".join(skel), "quotes": quotes, "comments": comments, "bodies": bodies, "ops": ops}


def segments(skel):
    """(start, end, separator after) of each simple command in a skeleton: split at `;`, `&`, `|`, `&&`, `||`, `|&`,
    a line break, `(` and `)`. `>&`, `<&`, `&>` and `>|` are redirections; a line break after `|`, `&&` or `||` goes
    on with the same list."""
    found, start, i, n = [], 0, 0, len(skel)
    while i < n:
        c = skel[i]
        if c not in ";&|()\n" or (c == "&" and ((i and skel[i - 1] in "<>") or skel[i + 1:i + 2] == ">")) \
                or (c == "|" and i and skel[i - 1] == ">"):
            i += 1
            continue
        two = skel[i:i + 2]
        sep = two if two in ("&&", "||", "|&", ";;", ";&", "&|") else c
        found.append((start, i, sep))
        i += len(sep)
        if sep in ("|", "|&", "&&", "||"):
            while i < n and skel[i] in " \t\n":
                i += 1
        start = i
    found.append((start, n, ""))
    return found


def data_reader(text, raw=None):
    """(reads its input as data, writes a file) for one simple command of a skeleton. A data reader is `cat`, `tee` or
    python (also through `uv run`), named literally as the first word. With `raw` (the command's own text) a quote
    reader counts too: `echo`, `printf`, `grep`, `egrep`, `fgrep`, or `rg` with no `--pre` in `raw`. Its
    redirections are its own heredoc or here-string, output to a file, and `2>&1`, `>&2` or `1>&2`; anything else
    (another descriptor, input from a file) makes it no reader."""
    tokens, words, writes, k = TOKEN.findall(text), [], False, 0
    while k < len(tokens):
        t = tokens[k]
        if not REDIR.fullmatch(t):
            words.append(t)
            k += 1
            continue
        core = t.lstrip("0123456789")
        fd, after = t[:len(t) - len(core)], tokens[k + 1] if k + 1 < len(tokens) else ""
        if not after or REDIR.fullmatch(after):
            return False, False
        if core in ("<<", "<<-", "<<<") and fd in ("", "0"):
            pass
        elif core in (">", ">>", ">|", "&>", "&>>") and fd in ("", "1", "2"):
            writes = writes or (fd != "2" and after != "/dev/null")
        elif not (core == ">&" and (fd, after) in (("", "2"), ("1", "2"), ("2", "1"))):
            return False, False
        k += 2
    if not words:
        return False, False
    name, args = words[0], words[1:]
    if name == "uv" and args[:1] == ["run"]:  # `uv run [flags] python ...`; a flag value ends the match
        k = 1
        while k < len(args) and args[k].startswith("-"):
            k += 1
        return k < len(args) and bool(PYTHON.fullmatch(args[k])), writes
    if name == "tee":
        return True, writes or any(a != "-" and not a.startswith("-") for a in args)
    if raw is not None and name in QUOTE_READERS:
        return name != "rg" or "--pre" not in raw, writes
    return name == "cat" or bool(PYTHON.fullmatch(name)), writes


def rewired(command, parsed):
    """True when nothing in the input is data: it has a group (`(`, `)`, `{`, `}`, or a GROUP_WORDS word in command
    position; the group's output may go on into another program), renames a command or rewires a descriptor (REWIRE_WORDS, REWIRE_TEXT), or
    changes PATH (an assignment, `printf -v`, zsh's `set -A`)."""
    skel = parsed["skel"]
    plain = list(command)
    for _, start, stop in parsed["bodies"]:
        plain[start:stop] = " " * (stop - start)
    plain = re.sub(r"[\"'\\]", "", "".join(plain).lower())
    words = [w for w in WORD_BREAK.split(plain) if w]
    if REWIRE_TEXT.search(plain) or any(w in REWIRE_WORDS or PATH_SET.match(w) for w in words):
        return True
    if re.search(r"[(){}]", skel):
        return True
    for a, b, _ in segments(skel.lower()):  # a keyword counts in command position, after `!`, `time` and the like
        w = skel[a:b].lower().split()
        while w and w[0] in ("!", "time", "-p", "noglob", "nocorrect"):
            w = w[1:]
        if w[:1] and w[0] in GROUP_WORDS:
            return True
    for seg in SEPARATOR.split(plain):
        w = seg.split()
        if w[:1] == ["printf"] and any(a.startswith("-v") for a in w[1:]):
            return True
        if w[:1] == ["set"] and any(a[:1] in "-+" and "a" in a for a in w[1:]):
            return True
    return False


def writes_file(text):
    """True when a simple command of a skeleton sends output to a file: `>`, `>>`, `>|`, `&>`, `&>>`, `<>` or `>&`
    with a name, to anything but /dev/null."""
    tokens = TOKEN.findall(text)
    for k, t in enumerate(tokens):
        core, after = t.lstrip("0123456789"), tokens[k + 1] if k + 1 < len(tokens) else ""
        if core in (">", ">>", ">|", "&>", "&>>", "<>") or (core == ">&" and not re.fullmatch(r"\d+|-", after)):
            if after != "/dev/null":
                return True
    return False


def data_chain(command, skel, segs, s, quotes):
    """True when the input of simple command `s` is data: `s` and every command it pipes into is a data reader (a
    quote reader too when `quotes`); when one of them is not python, every other command is one that places no
    program on PATH (NO_INSTALL, with no output to a file and `rg` with no `--pre`), so no other program takes the
    reader's name; and, when one of them writes a file, every command before them is a plain one (PLAIN_COMMANDS
    or `tee`) and every command after them, or any command at all when one runs in the background, is a shell
    builtin (BUILTINS), so the file is not run, nor found on PATH, in the same call."""
    chain = [s]
    while segs[chain[-1]][2] in ("|", "|&"):
        chain.append(chain[-1] + 1)
    reads = [data_reader(skel[segs[k][0]:segs[k][1]], command[segs[k][0]:segs[k][1]] if quotes else None)
             for k in chain]
    if not all(ok for ok, _ in reads):
        return False
    names = [skel[segs[k][0]:segs[k][1]].split()[:2] for k in chain]
    if not all(PYTHON.fullmatch(w[0]) or w == ["uv", "run"] for w in names):
        for k, (a, b, _) in enumerate(segs):
            w = skel[a:b].split()
            if k in chain or not w:
                continue
            if w[0] not in NO_INSTALL or writes_file(skel[a:b]) or (w[0] == "rg" and "--pre" in command[a:b]):
                return False
    if any(writes for _, writes in reads):
        background = any(sep in ("&", "&|") for _, _, sep in segs)
        for k, (a, b, _) in enumerate(segs):
            w = skel[a:b].split()
            if k in chain or not w:
                continue
            if w[0] not in (BUILTINS if background or k > chain[-1] else PLAIN_COMMANDS | {"tee"}):
                return False
    return True


def data_ops(command, parsed):
    """The indexes of the heredoc and here-string operators whose input is data (data_chain with data readers
    only). None at all when the input is rewired."""
    if rewired(command, parsed):
        return set()
    skel = parsed["skel"]
    segs = segments(skel)
    allowed, chains = set(), {}  # data_chain once per segment: operators in one segment share it (fix pass 6)
    for index, (_, pos, _) in enumerate(parsed["ops"]):
        s = next(k for k, (a, b, _) in enumerate(segs) if a <= pos < b)
        if s not in chains:
            chains[s] = data_chain(command, skel, segs, s, False)
        if chains[s]:
            allowed.add(index)
    return allowed


def keeps_text(body):
    """True when a quoted string may name a guarded path: one path (it starts with `/`, `~`, `$` or `.`), or it holds
    `/` or a guarded name, and it has no `<`, `>`, `|`, `;`, `&` or line break."""
    return not re.search(r"[<>|;&\n]", body) and (bool(PATH_LIKE.match(body)) or any(
        name in body.lower() for name in KEEP_NAMES))


def scan(command, bodies_only=False):
    """The command with the heredoc bodies a data reader takes (data_ops) taken out and, unless `bodies_only`,
    comments taken out and quoted strings that hold whitespace but no separator (`;`, `&`, `|`, a line break) replaced
    by `Q` when a quote reader takes them (data_chain with `quotes`), except a string keeps_text keeps and the word of
    a here-string that is not data. Any other heredoc body or quoted string is left as written, to be judged as
    commands. None when parse cannot follow the command."""
    parsed = parse(command)
    if parsed is None:
        return None
    allowed = data_ops(command, parsed)
    cuts = [(start, stop, "") for op, start, stop in parsed["bodies"] if op in allowed]
    if not bodies_only:
        cuts += [(start, stop, "") for start, stop in parsed["comments"]]
        raw = [op[2] for k, op in enumerate(parsed["ops"]) if op[0] == "hs" and k not in allowed]
        skel, quiet = parsed["skel"], not rewired(command, parsed)
        segs, readers = segments(skel), {}
        for start, stop in parsed["quotes"]:
            body = command[start + 1:stop - 1]
            if not quiet or any(a <= start < b for a, b in raw) or not re.search(r"\s", body) \
                    or SEPARATOR.search(body) or keeps_text(body):
                continue
            s = next(k for k, (a, b, _) in enumerate(segs) if a <= start < b)
            if s not in readers:
                readers[s] = data_chain(command, skel, segs, s, True)
            if readers[s]:
                cuts.append((start, stop, command[start] + "Q" + command[start]))
    out, at = [], 0
    for start, stop, put in sorted(cuts):
        out.append(command[at:start] + put)
        at = stop
    return "".join(out) + command[at:]


def unsure_command_word(text):
    """True when a word in command position may run a program this reader cannot name: it holds `$`, `*`, `?`, `[`
    or `{`, starts with `=` (zsh's path lookup) or is `.`. Keywords and assignments before it are skipped; after a
    word that runs the next one (`sudo`, `env`, `xargs` ...) and in a command that opens a heredoc, every word
    counts."""
    for seg in re.split(r"[;&|()\n]", re.sub(r"[\"'\\]", "", text.lower())):
        every = "<<" in seg
        for word in seg.split():
            odd = word == "." or word.startswith("=") or (ODD_WORD.search(word) and word not in ("[", "[[", "{"))
            if every:
                if odd:
                    return True
            elif word in RESERVED or re.match(r"^\w+=", word):
                continue
            elif word in RUNS_NEXT:
                every = True
            else:
                if odd:
                    return True
                break
    return False


def built_word(command, parsed):
    """True when the input has a heredoc or a here-string and any word outside the heredoc bodies (quotes and
    backslashes taken off) holds `$`, `*`, `?`, `[` or `{`, or a `=` that is not an assignment or an option value
    (`NAME=x`, `--flag=x`), so `=bash` and zsh's `--x==bash` count."""
    if not parsed["ops"]:
        return False
    bare = list(command)
    for _, start, stop in parsed["bodies"]:
        bare[start:stop] = " " * (stop - start)
    for word in WORD_BREAK.split(re.sub(r"[\"'\\]", "", "".join(bare).lower())):
        if ODD_WORD.search(word) or ("=" in word and not SAFE_EQUALS.match(word)):
            return True
    return False


def simple_form(command):
    """True only for a command this reader fully follows: no `$(`, `$[`, `${`, `$'`, backtick, escaped blank or
    `((`; no shell, `source` or `eval` word anywhere (quotes and backslashes taken off, any case, zsh's `=` too);
    quotes, comments and heredocs parse can read; with a heredoc or a here-string, no built_word; and no command word
    unsure_command_word refuses."""
    if UNSURE.search(command):
        return False
    bare = re.sub(r"[\"'\\]", "", command.lower())
    if any(os.path.basename(w.lstrip("=")) in SHELL_WORDS for w in WORD_BREAK.split(bare) if w):
        return False
    parsed = parse(command)
    if parsed is None or built_word(command, parsed):
        return False
    return not unsure_command_word(scan(command))


def without_data(command):
    """A simple form without its heredoc bodies, comments and whitespace-holding quoted strings (scan). Any other
    command whole and unchanged, followed by the quoted text it pipes or here-string feeds into a shell (as script
    lines) and by a copy with command substitutions turned into line breaks, so the commands inside are judged on
    their own. The parts are joined by a `:` line, so the added text only adds commands to judge. The bodies
    literal_data_cut takes out are data in either case."""
    command = literal_data_cut(command)
    if simple_form(command):
        return scan(command)
    parts = [command]
    for m in PIPE_SHELL.finditer(command):
        fed = command[m.end():].split("\n", 1)[0] if m.group(0).endswith("<<<") else command[:m.start()]
        for q in QUOTED.finditer(fed):
            parts.append((q.group(1) if q.group(1) is not None else q.group(2)).replace("\\n", "\n"))
    parts.append(command.replace("$(", "\n").replace("`", "\n").replace(")", "\n"))
    return "\n:\n".join(parts)


def evidence_hit(tool, tool_input, root, cwd=None, last=False):
    """3 for a change to a session transcript (a subagent meta file included), 4 for a change to the review exemption
    file, 5 for a change to what the Agent gate reads (the baseline state, the agent definitions the baseline
    placed), 6 for a change in the lane ledger folder, 10 for a change to the review round ledger or its kept copies,
    21 for a change to the cross-verify runner's ledger (XV_FILE, in any folder), 18 for a change to a file the baseline placed or ships under the claude folder or to the devenv block of its
    CLAUDE.md (placed_targets, claude_md_hit), else 0. With `last` a Bash call that passed is asked for the writes that
    show only by where its commands stand (standing_acts), by the same guards in the same order."""
    if tool == "Bash":
        whole = tool_input.get("command") or ""
        command = without_data(tool_input.get("command") or "")  # C-79: data in a simple form is not judged
        try:  # the shared reading of the call's own text, once, with the text the name rule spells (`cut`)
            reading = dict(shell_commands(whole), cut=command)
        except Exception:  # a text not known: the name rule judges it (a time limit is no Exception and goes on up)
            reading = {"unknown": "reader-error", "commands": [], "cut": command}
        try:  # the text with the data the shared reading names blanked out (`plain`), for the name rule's spelling:
            # only data read from the call's own text, in a command that neither runs text nor sits in one that does
            plain, cs, names, run = list(whole), reading["commands"], [], []
            for c in cs:
                word = c["command"]
                name = os.path.basename(word["lower"]) if word and word["value"] is not None else None
                names.append(name)
                # a place that runs text keeps it: a shell, an interpreter, a runner, xargs, find -exec, a pipe
                run.append(name is None or name in SHELL_WORDS or name in INTERPRETER_WORDS or name in RUNNERS or
                           name == "xargs" or PYTHON.fullmatch(name) is not None or
                           "exec-command" in c["unknown"] or c["sep"] in ("|", "|&"))
            shelled = {c["parent"] for c in cs if "text" in c}  # a command a shell text was read again from
            # a renaming cause or a function may run any argument later under another name: nothing is taken out
            renamed = any(name in REWIRE_WORDS for name in names) or any(c.get("defines") for c in cs)
            renamed = renamed or "zmodload" in names  # a zsh module loaded in the call adds builtins not known here
            # a place that runs text anywhere in the text (beside, below or after the data, or one the reader did not
            # read through) keeps all of it: a command word that runs text or is not known, a text not read, an
            # argument naming a shell or an interpreter (behind a program this reader does not know)
            loud = [(c["command"] is not None and run[k])
                    or any(x in c["unknown"] for x in ("shell-fed", "shell-text", "depth"))
                    or any(u != "rewired" for u in c["unknown"])  # a mark of a reading not followed through
                    or any(a["value"] is not None and (os.path.basename(a["lower"]) in SHELL_WORDS or
                                                       os.path.basename(a["lower"]) in INTERPRETER_WORDS)
                           for a in c["args"])
                    or names[k] == "."  # the dot builtin reads a file as source does
                    for k, c in enumerate(cs)]
            renamed = renamed or any(loud)
            if any(u != "rewired" for c in cs for u in c["unknown"]):
                reading["cut"] = whole  # a mark of a reading not followed through: the old cut keeps the data too
            for k, c in enumerate([] if renamed else cs):
                if "text" in c:
                    continue  # read again from a shell text: its words are placed in that text, not in the call's
                at, kept = k, False
                for _ in range(len(cs)):  # the command and every command holding it
                    if at is None:
                        break
                    if run[at] or at in shelled:
                        kept = True
                        break
                    at = cs[at]["parent"]
                if kept:
                    continue
                # only an outside program's arguments and those of echo, printf without -v, : and true are data
                if names[k] in SH_BUILTINS and not (names[k] in ("echo", ":", "true") or names[k] == "printf" and
                                                    not any((a["value"] or "").startswith("-v") for a in c["args"])):
                    continue
                spans = [a["span"] for a in c["args"] if a["value"] is not None and re.search("['\"]", a["raw"])
                         and re.search(r"[ \t\n]", a["value"])  # a known quoted argument with a blank in it
                         and whole[a["span"][0]:a["span"][1]] == a["raw"]]  # as the call's text spells it
                spans += [r["body"] for r in c["redirects"] if r["kind"] == "heredoc" and r["quoted"]]
                for start, stop in spans:
                    plain[start:stop] = " " * (stop - start)
            reading["plain"] = "".join(plain)
        except Exception:  # nothing taken out
            reading["plain"] = whole
        if last:  # its words read from where each command stands
            reading["stands"] = standing_acts(reading, cwd, root)
            if not reading["stands"]:
                return 0
        if writes_to(command, transcript_token(root), ancestors=ancestors_of(root, "projects"), reading=reading):
            return 3
        if writes_to(command, lanes_token(root), ancestors=ancestors_of(root, "state", "lanes"), reading=reading):
            return 6
        if writes_to(command, plugin_token(root), ancestors=ancestors_of(root, "plugins"), reading=reading):
            return 8
        anc = hook_state_ancestors(root)
        if writes_to(command, engine_token(root), ancestors=anc - ancestors_of(root, "plugins", "data"),
                     reading=reading):
            return 12
        if writes_to(command, hook_state_token(root), ancestors=anc, reading=reading):
            return 13
        # a copy, move, install, sync or unpack aimed at the state folder itself may land as the lean state file
        if writes_to(command, lambda token: False, state_folder_token(root), reading=reading):
            return 19
        cache = {}
        if writes_to(command, lambda token: linked_to_guarded(token, root, cache, cwd), reading=reading):
            return 9
        ledger_anc = ledger_ancestors(cwd, root)
        if writes_to(command, lambda token: LEDGER_NAME in token, ledger_folder(cwd, root), ledger_anc,
                     reading=reading):
            return 4
        if writes_to(command, rounds_token, ledger_folder(cwd, root), ledger_anc, reading=reading):
            return 10
        if writes_to(command, xv_token, reading=reading):
            return 21
        marked = re.sub(r"[$`{}]", "#", command)  # a glob built at run time or by braces stays unlike the shell's
        if any(writes_to(c, seal_token, ledger_folder(cwd, root), ledger_anc, reading=reading)
               for c in (command, marked)) or \
                cd_seal_write(command, cwd, reading=reading) or marked != command and writes_to(
                    command, lambda t: SEAL_GLOB.search(collapse(t)) is not None, ledger_folder(cwd, root), ledger_anc,
                    reading=reading):
            # a write naming the seal folder is refused in any project (a first seal is not forged), the rest only in
            # the scope of the seals (seal_scope)
            if writes_to(command, lambda token: SEAL_SEGMENT.search(collapse(token)) is not None, reading=reading) or \
                    seal_scope(whole, cwd, root):
                return 14
        hit = state_wipe(command, cwd, root, whole, reading)  # TD-062: removals that name no guarded file
        if hit and seal_scope(whole, cwd, root):
            return hit
        # a glob fitting another guarded name in a write state_wipe does not read (a redirection, `sed -i`, `touch`)
        if any(writes_to(c, lambda token: seal_token(token, WIPE_NAMES), ledger_folder(cwd, root), ledger_anc,
                         reading=reading)
               for c in (command, marked)) and seal_scope(whole, cwd, root):
            return 14
        names = gate_agents(root)
        anc = ancestors_of(root, "state") | (ancestors_of(root, "agents") if names else frozenset())
        if writes_to(command, gate_token(root, names), ancestors=anc, reading=reading):
            return 5
        # a placed file or CLAUDE.md (whose block a command cannot be told to keep), whether the gate is on or off
        targets = placed_targets(root)
        anc = frozenset().union(*(ancestors_of(root, f) for f in PLACED_FOLDERS
                                  if any(t.startswith(f + "/") for t in targets)))
        if writes_to(command, placed_token(root, targets | {"claude.md"}), ancestors=anc, reading=reading):
            return 18
        return 0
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
    # CLAUDE.md by any name (a hard link too) is judged by its block rule after the name guards, unless a guarded file
    # other than CLAUDE.md is the same file: then guard 9 and the name guards answer as before
    md_name, md_alone = same_path(real, str(claude_dir(root) / "CLAUDE.md")), False
    if md_name:
        try:
            st = os.stat(real)
            md_alone = (st.st_dev, st.st_ino) not in guarded_inodes(root, claude_md=False)
        except OSError:  # no such file yet: no other file can be it
            md_alone = True
    if not md_alone and linked_to_guarded(path, root, {}, cwd):
        return 9
    plugins = claude_dir(root) / "plugins"
    if same_path(real, str(plugins / "installed_plugins.json")) or inside(real, str(plugins / "cache")):
        return 8
    if LEDGER_NAME in (os.path.basename(path).lower(), os.path.basename(real).lower()) and any(
            same_path(real, f) for f in ledger_files(real, root)):
        return 4
    if rounds_path(real, root):
        return 10
    if xv_name(os.path.basename(path)) or xv_name(os.path.basename(real)):
        return 21
    if seal_path(real, root):
        return 14
    claude = claude_dir(root)
    if same_path(real, str(claude / "state" / BASELINE_STATE)):
        return 5
    if inside(real, str(claude / "agents")) and os.path.basename(real).lower() in gate_agents(root) \
            and same_path(os.path.dirname(real), str(claude / "agents")):
        return 5
    if placed_path(real, root):
        return 18
    if md_name:  # last: the block rule passes a call only after every other guard has not answered
        return 18 if claude_md_hit(tool, tool_input, root) else 0
    return 0


GUARD_REASON = ("[devenv] Denied: lean mode state belongs to the user and this call would change it. "
                "Keep working within the lean limits.")
BASH_GUARD_REASON = (GUARD_REASON + " This command was judged to end lean mode: it names the state tool "
                     "together with the words for that.")


def expand_braces(text):
    """`pre{a,b}post` -> `preapost prebpost`, innermost lists first, at most BRACE_ROUNDS lists."""
    at = 0  # no list before it: the text before the word just expanded was searched and has not changed
    for _ in range(BRACE_ROUNDS):
        m = BRACE_LIST.search(text, at)
        if m is None:
            break
        # the word around the list, found by hand: a lazy `\S*?` before the list made each search scan the rest of
        # a long word from every position (seconds for a 14 KB word, judge M6)
        start, end = m.start(), m.end()
        while start and not text[start - 1].isspace():
            start -= 1
        while end < len(text) and not text[end].isspace():
            end += 1
        pre, post = text[start:m.start()], text[m.end():end]
        text = text[:start] + " ".join(pre + alt + post for alt in m.group(1).split(",")) + text[end:]
        at = start
    return text


def normalized(command, lower=True):
    """Command text with line continuations joined, lower case (unless `lower` is false), brace lists expanded, and
    quotes, `$`, backslashes, backticks, braces and commas dropped."""
    text = command.replace("\\\r\n", "").replace("\\\n", "")
    return DROPPED.sub("", expand_braces(text.lower() if lower else text))


# The shared reading of a shell command (shell_commands and its helpers). It reads the command text left to right
# once, as bash and zsh read it, into simple commands with their words, redirections and inner commands, and answers
# "unknown" where the two shells read the text differently or this reader cannot follow it. No guard calls it yet.
MAX_DEPTH = 3  # inner command levels read below the text; deeper text is left unread and marked `depth`
# operator -> (kind, writes standard error too, the shells read it differently)
SH_OPERATORS = {";": ("sep", False, False), "&": ("sep", False, False), "|": ("sep", False, False),
                "&&": ("sep", False, False), "||": ("sep", False, False), "|&": ("sep", False, True),
                "&|": ("sep", False, True), "&!": ("sep", False, True), ";;": ("case", False, False),
                ";&": ("case", False, True), ";|": ("case", False, True), ";;&": ("case", False, True),
                "(": ("paren", False, False), ")": ("paren", False, False),
                "<": ("read", False, False), ">": ("write", False, False), ">|": ("write", False, False),
                ">>": ("append", False, False), "&>": ("write", True, False),
                "<>": ("readwrite", False, False),
                ">&": ("dup", True, False), "<&": ("dup", False, False),
                "<<": ("heredoc", False, False), "<<-": ("heredoc", False, False), "<<<": ("herestring", False, False),
                ">!": ("write", False, True), ">>!": ("append", False, True), ">>|": ("append", False, True),
                "&>|": ("write", True, True), "&>>": ("append", True, True), ">>&": ("append", True, True),
                ">&!": ("write", True, True), ">>&!": ("append", True, True),
                ">&|": ("write", True, True), ">>&|": ("append", True, True)}
# wrapper -> (options with no value, options that take a value); `env` and `sudo` also take assignments
SH_WRAPPERS = {"env": (frozenset({"-i", "-0", "-v", "--ignore-environment", "--null", "--debug"}),
                       frozenset({"-u", "-C", "-S", "-P", "--unset", "--chdir", "--split-string"})),
               "command": (frozenset({"-p"}), frozenset()),
               "builtin": (frozenset(), frozenset()),
               "exec": (frozenset({"-c", "-l"}), frozenset({"-a"})),
               "nice": (frozenset(), frozenset({"-n", "--adjustment"})),
               "nohup": (frozenset(), frozenset()),
               "timeout": (frozenset({"-v", "--preserve-status", "--foreground", "--verbose"}),
                           frozenset({"-s", "-k", "--signal", "--kill-after"})),
               "xargs": (frozenset({"-0", "-o", "-p", "-r", "-t", "-x", "--null", "--no-run-if-empty", "--interactive",
                                    "--verbose", "--exit", "--open-tty"}),
                         frozenset({"-I", "-L", "-n", "-P", "-s", "-E", "-d", "-a", "-J", "-R", "-S", "--max-args",
                                    "--max-procs", "--max-lines", "--replace", "--delimiter", "--arg-file", "--eof",
                                    "--max-chars"})),
               "sudo": (frozenset({"-E", "-H", "-n", "-k", "-P", "-S", "-b", "-A", "-B", "--preserve-env",
                                   "--non-interactive", "--background", "--askpass", "--stdin"}),
                        frozenset({"-u", "-g", "-p", "-C", "-D", "-r", "-t", "-T", "-U", "--user", "--group", "--prompt",
                                   "--close-from", "--chdir", "--role", "--type", "--command-timeout", "--other-user"})),
               "doas": (frozenset({"-n"}), frozenset({"-u", "-C"}))}
# every builtin and reserved word of bash 3.2 (`enable -a`, `compgen -k`), bash 4 and zsh 5.9 (builtins, reswords)
SH_BUILTINS = frozenset({".", ":", "[", "alias", "bg", "bind", "break", "builtin", "caller", "cd", "command", "compgen",
                         "complete", "continue", "declare", "dirs", "disown", "echo", "enable", "eval", "exec", "exit",
                         "export", "false", "fc", "fg", "getopts", "hash", "help", "history", "jobs", "kill", "let",
                         "local", "logout", "popd", "printf", "pushd", "pwd", "read", "readonly", "return", "set",
                         "shift", "shopt", "source", "suspend", "test", "times", "trap", "true", "type", "typeset",
                         "ulimit", "umask", "unalias", "unset", "wait", "mapfile", "readarray", "compopt", "autoload",
                         "bindkey", "bye", "chdir", "compadd", "comparguments", "compcall", "compctl", "compdescribe",
                         "compfiles", "compgroups", "compquote", "compset", "comptags", "comptry", "compvalues",
                         "disable", "echotc", "echoti", "emulate", "float", "functions", "getln", "integer", "limit",
                         "log", "noglob", "print", "private", "pushln", "r", "rehash", "sched", "setopt", "ttyctl",
                         "unfunction", "unhash", "unlimit", "unsetopt", "vared", "whence", "where", "which",
                         "zcompile", "zformat", "zle", "zmodload", "zparseopts", "zregexparse", "zstyle", "!", "[[",
                         "]]", "{", "}", "case", "coproc", "do", "done", "elif", "else", "end", "esac", "fi", "for",
                         "foreach", "function", "if", "in", "nocorrect", "repeat", "select", "then", "time", "until",
                         "while"})
# the names of SH_BUILTINS that change no later command word: None always, "set" and "assign" with their conditions
SH_SAFE = {":": None, "true": None, "false": None, "echo": None, "pwd": None, "help": None, "caller": None,
           "times": None, "cd": None, "pushd": None, "popd": None, "chdir": None, "wait": None,
           "bg": None, "fg": None, "disown": None, "kill": None, "suspend": None, "ulimit": None, "umask": None,
           "limit": None, "unlimit": None, "set": "set", "export": "assign", "declare": "assign", "typeset": "assign",
           "local": "assign", "readonly": "assign", "!": None, "[[": None, "]]": None, "{": None, "}": None,
           "case": None, "do": None, "done": None, "elif": None, "else": None, "end": None, "esac": None, "fi": None,
           "if": None, "in": None, "then": None, "until": None, "while": None, "repeat": None}
SH_SET_SAFE = frozenset({"pipefail", "errexit", "nounset", "xtrace", "verbose"})  # `set -o` names that change no word
# zsh 5.9 lower case special parameters (`${(kv)parameters}` special, `zmodload -ap`) and four kept from its manual
SH_ZSH_SPECIAL = frozenset({"_", "argv", "cdpath", "fignore", "fpath", "histchars", "mailpath", "manpath", "module_path",
                            "parameters", "path", "pipestatus", "prompt", "psvar", "status", "zsh_eval_context",
                            "aliases", "builtins", "commands", "dirstack", "dis_aliases", "dis_builtins",
                            "dis_functions", "dis_functions_source", "dis_galiases", "dis_patchars", "dis_reswords",
                            "dis_saliases", "funcfiletrace", "funcsourcetrace", "funcstack", "functions",
                            "functions_source", "functrace", "galiases", "history", "historywords", "jobdirs",
                            "jobstates", "jobtexts", "modules", "nameddirs", "options", "patchars", "reswords",
                            "saliases", "userdirs", "usergroups", "keymaps", "widgets", "termcap", "terminfo", "watch",
                            "zsh_scheduled_events", "signals", "errnos", "sysparams", "epochtime"})
SH_FEEDS = frozenset({"/dev/stdin", "/dev/fd/0", "-"})  # the names a shell or `source` reads its standard input by
# a name the shells may read: ASCII letters, digits and `_`, and every character outside ASCII (in a UTF-8 locale zsh
# takes letters and digits, bash 3.2 every byte past 127: the wider reading)
SH_NAME = r"(?:[A-Za-z_]|[^\x00-\x7f])(?:[A-Za-z0-9_]|[^\x00-\x7f])*"
SH_ASSIGN = re.compile("(" + SH_NAME + r")(\[[^\]]*\])?\+?=")  # an assignment word's head, name unquoted
SH_FD = re.compile(r"[0-9]+|\{" + SH_NAME + r"\}")  # a descriptor before a redirection operator
# the places the shells evaluate arithmetic in: a literal number only ("number") or an arithmetic text ("expression")
SH_ARITH = {"exit": "number", "return": "number", "logout": "number", "bye": "number", "break": "number",
            "continue": "number", "repeat": "number", "let": "expression", "-eq": "expression", "-ne": "expression",
            "-lt": "expression", "-le": "expression", "-gt": "expression", "-ge": "expression"}


def shell_scan(text):
    """One pass over a command text as bash and zsh read it, with a stack of contexts (the text, `$(`, a backtick,
    `<(`, `>(`, `=(`, a double-quoted string, `${`, `$((`, `$[`, a heredoc body). Returns `cls` (one class per
    character: C code, Q quoted, M comment, B heredoc body, H heredoc word) and `regions` (region 0 is the text; each
    region has its kind, start, end, inner span, parent, kids, command level, and the word, operator and line-break
    tokens of a command text), or `unknown` with a reason when the text cannot be followed."""
    n = len(text)
    cls = ["C"] * n
    regions = [{"kind": "top", "start": 0, "end": n, "inner": (0, n), "parent": None, "kids": [], "level": 0,
                "tokens": [], "escape": False, "dq": False}]
    stack = [{"r": 0, "k": "top", "c": 0, "w": None, "hd": [], "pd": 0, "lim": n, "next": n, "quoted": False,
              "last": None}]
    code = ("top", "cmd", "proc", "tick")
    pending, i, steps = 0, 0, 0
    while True:
        steps += 1
        if steps > 4 * n + 64:  # guard: a heredoc body is read twice and each context closes once, so this is ample
            return {"unknown": "reader-steps"}
        f = stack[-1]
        k = f["k"]
        if i >= f["lim"]:
            if k == "body":
                stack.pop()
                i = f["next"]
                continue
            if k not in ("top", "tick"):
                return {"unknown": "unclosed-" + k}
            if f["w"] is not None:
                f["w"]["e"], f["w"] = i, None
            if f["hd"]:
                return {"unknown": "heredoc-end"}
            if k == "top":
                break
            stack.pop()
            i += 1
            continue
        ch = text[i]
        blank = ch in " \t\n"  # P2: the shells split words at a blank, a tab and a line break only
        if blank and k in code:  # H1: a blank in quotes stays in the word
            cls[i] = "C"
            if f["w"] is not None:
                f["w"]["e"], f["w"] = i, None
            if ch == "\n":
                if pending > len(f["hd"]):
                    return {"unknown": "heredoc-line"}
                regions[f["r"]]["tokens"].append({"t": "nl", "s": i, "e": i + 1})
                if f["hd"]:
                    j, frames = i + 1, []
                    for h in f["hd"]:
                        start, line_at, logical, found = j, j, "", None
                        while j <= f["lim"]:
                            e = text.find("\n", j, f["lim"])
                            e = f["lim"] if e < 0 else e
                            line = text[j:e]
                            if not h["quoted"] and (len(line) - len(line.rstrip("\\"))) % 2:
                                logical, j = logical + line[:-1], e + 1
                            else:
                                if ((logical + line).lstrip("\t") if h["dash"] else logical + line) == h["word"]:
                                    found = e
                                    break
                                logical, j, line_at = "", e + 1, e + 1
                            if e >= f["lim"]:
                                break
                        if found is None:
                            return {"unknown": "heredoc-end"}
                        body = text[start:line_at]
                        if k in ("cmd", "proc") and (any(c in body for c in "'\"`()") or
                                                     any(x.endswith("\\") for x in body.split("\n"))):
                            return {"unknown": "shell-differs"}  # bash 3.2 ends the substitution by another `)`
                        cls[start:found] = ["B"] * (found - start)
                        r = len(regions)
                        regions.append({"kind": "body", "start": start, "end": found, "inner": (start, line_at),
                                        "parent": f["r"], "kids": [], "level": regions[f["c"]]["level"],
                                        "tokens": None, "escape": False, "dq": False})
                        regions[f["r"]]["kids"].append(r)
                        h["tok"]["body"], h["tok"]["bodyspan"] = r, (start, line_at)
                        frames.append({"r": r, "k": "body", "c": f["c"], "w": None, "hd": [], "pd": 0, "lim": line_at,
                                       "next": None, "quoted": h["quoted"], "last": None})
                        j = found + 1
                    for x, fr in enumerate(frames):
                        fr["next"] = regions[frames[x + 1]["r"]]["start"] if x + 1 < len(frames) else min(j - 1, f["lim"])
                    pending -= len(f["hd"])
                    f["hd"] = []
                    stack.extend(reversed(frames))
                    i = regions[frames[0]["r"]]["start"]
                    continue
            i += 1
            continue
        rk = None
        if k in code:
            nxt = text[i + 1:i + 2]
            if ch == "\\" and nxt == "\n":  # a joined line: the word goes on across it
                after = text[i + 2:i + 3]
                if after and after in ";&|<>()" and (f["w"] is not None or text[i - 1:i] in tuple(";&|<>()")):
                    return {"unknown": "shell-differs"}  # only bash joins the pieces of an operator
                cls[i:i + 2] = ["C", "C"]
                i += 2  # I1: a joined line is no word break
                continue
            if ch == "#" and f["w"] is None:  # S1: `#` starts a comment only where a word starts
                if f["last"] is not None and f["last"][0] == i and f["last"][1] not in ("sep", "paren", "case"):
                    return {"unknown": "comment-after-redirection"}
                e = text.find("\n", i, f["lim"])  # S2: a comment ends at its line end, a trailing backslash too
                e = f["lim"] if e < 0 else e
                cls[i:e] = ["M"] * (e - i)
                if regions[f["c"]]["dq"] and any(c in text[i:e] for c in "'\"`"):
                    return {"unknown": "shell-differs"}  # bash 3.2 reads the quote in this comment
                i = e
                continue
            if ch in "<>" and nxt == "(":
                if f["w"] is not None and SH_FD.fullmatch(text[f["w"]["s"]:i]):
                    return {"unknown": "shell-differs"}
                rk, fk, cs = "proc", "proc", i + 2
            elif ch == "=" and nxt == "(" and f["w"] is None:
                rk, fk, cs = "proc", "proc", i + 2
            elif ch == "<":
                j = i + 1
                while j < f["lim"] and text[j] in "0123456789":
                    j += 1
                if text[j:j + 1] == "-":
                    j += 1
                    while j < f["lim"] and text[j] in "0123456789":
                        j += 1
                    if text[j:j + 1] == ">":  # zsh's number glob `<1-5>`; bash reads two redirections
                        if f["w"] is None:
                            f["w"] = {"t": "w", "s": i, "e": None, "regs": [], "fl": []}
                            regions[f["r"]]["tokens"].append(f["w"])
                        f["w"]["fl"].append("numglob")
                        i = j + 1
                        continue
            if rk is None and ch in ";&|<>()":  # A1: an operator ends the word before it
                for size in (4, 3, 2, 1):  # A3: the longest operator first
                    op = text[i:i + size]
                    if op in SH_OPERATORS and i + size <= f["lim"]:
                        break
                kind = SH_OPERATORS[op][0]
                tok = {"t": "op", "s": i, "e": i + size, "op": op, "at": i, "fd": None, "glued": f["w"] is not None,
                       "fl": []}
                w = f["w"]
                if w is not None:
                    raw = text[w["s"]:i]
                    if kind not in ("sep", "paren", "case") and not w["regs"] and SH_FD.fullmatch(raw):
                        if len(raw) == 1 or raw[0] == "{":
                            regions[f["r"]]["tokens"].pop()
                            tok["s"], tok["fd"] = w["s"], raw
                        else:
                            tok["fl"].append("fd-digits")  # zsh reads `12>` as the word 12 and `>`
                    w["e"], f["w"] = i, None
                cls[i:i + size] = ["C"] * size
                if kind not in ("sep", "paren", "case") and text[i + size:i + size + 1] == "(":
                    return {"unknown": "shell-differs"}
                if op == ")" and k in ("cmd", "proc"):
                    if f["pd"] == 0:
                        if f["hd"]:
                            return {"unknown": "heredoc-end"}
                        stack.pop()
                        reg = regions[f["r"]]
                        reg["end"], reg["inner"] = i + 1, (reg["inner"][0], i)
                        i += 1
                        continue
                    f["pd"] -= 1
                elif op == "(" and k in ("cmd", "proc"):
                    f["pd"] += 1
                regions[f["r"]]["tokens"].append(tok)
                f["last"] = (i + size, kind)
                i += size
                if kind == "heredoc":
                    while i < f["lim"] and text[i] in " \t":
                        i += 1
                    s, word, quoted = i, [], False
                    while i < f["lim"] and text[i] not in " \t\n;&|<>()":
                        c = text[i]
                        if c in "'\"":
                            e = text.find(c, i + 1, f["lim"])
                            if e < 0 or (c == '"' and any(x in text[i + 1:e] for x in "\\$`")):
                                return {"unknown": "heredoc-word"}
                            word.append(text[i + 1:e])
                            quoted, i = True, e + 1
                        elif c == "\\":
                            if text[i + 1:i + 2] in ("", "\n"):
                                return {"unknown": "heredoc-word"}
                            word.append(text[i + 1])
                            quoted, i = True, i + 2
                        elif c in "$`":
                            return {"unknown": "heredoc-word"}
                        else:
                            word.append(c)
                            i += 1
                    if i == s:
                        return {"unknown": "heredoc-word"}
                    cls[s:i] = ["H"] * (i - s)
                    regions[f["r"]]["tokens"].append({"t": "w", "s": s, "e": i, "regs": [], "fl": ["heredoc-word"]})
                    tok["quoted"], tok["dash"] = quoted, op == "<<-"
                    f["hd"].append({"tok": tok, "word": "".join(word), "quoted": quoted, "dash": op == "<<-"})
                    pending += 1
                continue
            if f["w"] is None:
                f["w"] = {"t": "w", "s": i, "e": None, "regs": [], "fl": []}
                regions[f["r"]]["tokens"].append(f["w"])
            if rk is None:
                cls[i] = "C"
                if ch == "\\":
                    if i + 1 >= f["lim"]:
                        return {"unknown": "trailing-backslash"}
                    cls[i:i + 2] = ["Q", "Q"]
                    i += 2
                    continue
                if ch == "'":
                    e = text.find("'", i + 1, f["lim"])  # I2: a single-quoted string ends at the next quote only
                    if e < 0:
                        return {"unknown": "unclosed-quote"}
                    cls[i:e + 1] = ["Q"] * (e + 1 - i)
                    i = e + 1
                    continue
                if ch == '"':
                    rk, fk, cs = "dq", "dq", i + 1
                    cls[i] = "Q"
        elif k == "dq":
            cls[i] = "Q"
            if ch == '"':
                stack.pop()
                reg = regions[f["r"]]
                reg["end"], reg["inner"] = i + 1, (reg["inner"][0], i)
                i += 1
                continue
            if ch == "\\" and text[i + 1:i + 2] in ("$", "`", '"', "\\", "\n") and i + 1 < f["lim"]:
                cls[i + 1] = "Q"
                i += 2
                continue
            if ch == "\n" and pending:
                return {"unknown": "heredoc-line"}
        elif k == "param":
            if ch == "}":
                stack.pop()
                reg = regions[f["r"]]
                reg["end"], reg["inner"] = i + 1, (reg["inner"][0], i)
                i += 1
                continue
            if ch == "\\":
                i += 2
                continue
            if ch in "'\"{" or (ch == "\n" and pending):
                return {"unknown": "shell-differs"}
        elif k in ("arith", "abr"):
            if ch in "'\"\\" or (ch == "\n" and pending):
                return {"unknown": "shell-differs"}
            if ch in "([" and ch == ("(" if k == "arith" else "["):
                f["pd"] += 1
                i += 1
                continue
            if ch == ("]" if k == "abr" else ")"):
                if f["pd"]:
                    f["pd"] -= 1
                    i += 1
                    continue
                size = 1 if k == "abr" else 2
                if k == "arith" and text[i + 1:i + 2] != ")":
                    return {"unknown": "arith-paren"}
                stack.pop()
                reg = regions[f["r"]]
                reg["end"], reg["inner"] = i + size, (reg["inner"][0], i)
                i += size
                continue
        elif k == "body":
            if f["quoted"]:
                i = f["lim"]
                continue
            cls[i] = "B"
            if ch == "\\" and text[i + 1:i + 2] in ("$", "`", "\\", "\n") and i + 1 < f["lim"]:
                cls[i + 1] = "B"
                i += 2
                continue
        if rk is None and ch == "`":
            j = i + 1
            while j < f["lim"] and text[j] != "`":
                j += 2 if text[j] == "\\" else 1
            if j >= f["lim"]:
                return {"unknown": "unclosed-backtick"}
            inner = text[i + 1:j]
            if "'" in inner or '"' in inner:
                return {"unknown": "shell-differs"}  # the shells end a backtick with quotes in it differently
            rk, fk, cs = "tick", ("tick" if "\\" not in inner else None), i + 1
        elif rk is None and ch == "$":
            j = i + 1
            while k in code + ("dq", "body") and text.startswith("\\\n", j):
                j += 2
            nx = text[j:j + 1]
            if nx == "(" and text[j + 1:j + 2] == "(":
                rk, fk, cs = "arith", "arith", j + 2
            elif nx == "(":
                if text.startswith("\\\n(", j + 1):
                    return {"unknown": "shell-differs"}
                rk, fk, cs = "cmd", "cmd", j + 1
            elif nx == "{":
                rk, fk, cs = "param", "param", j + 1
            elif nx == "[":
                rk, fk, cs = "abr", "abr", j + 1
            elif nx == "'" and k in code:
                e = j + 1
                while e < f["lim"] and text[e] != "'":
                    e += 2 if text[e] == "\\" else 1
                if e >= f["lim"]:
                    return {"unknown": "unclosed-quote"}
                rk, fk, cs = "ansi", None, j + 1
            elif nx == '"' and k in code:
                rk, fk, cs = "locale", "dq", j + 1
        if rk is None:
            i += 1
            continue
        r = len(regions)
        command_kind = fk in ("cmd", "proc", "tick") or rk == "tick"
        regions.append({"kind": rk, "start": i, "end": None, "inner": (cs, None), "parent": f["r"], "kids": [],
                        "level": regions[f["c"]]["level"] + (1 if command_kind else 0),
                        "tokens": [] if command_kind else None, "escape": rk == "tick" and fk is None,
                        "dq": k == "dq" or regions[f["c"]]["dq"]})
        regions[f["r"]]["kids"].append(r)
        if k in code:
            f["w"]["regs"].append(r)
        if rk == "tick":
            regions[r]["end"], regions[r]["inner"] = j + 1, (i + 1, j)
        elif rk == "ansi":
            regions[r]["end"], regions[r]["inner"] = e + 1, (j + 1, e)
            cls[i:e + 1] = ["Q"] * (e + 1 - i)
            i = e + 1
            continue
        if fk is None:
            i = j + 1
            continue
        stack.append({"r": r, "k": fk, "c": r if command_kind else f["c"], "w": None, "hd": [], "pd": 0,
                      "lim": j if fk == "tick" else f["lim"], "next": None, "quoted": False, "last": None})
        i = cs
    for r in regions:
        if r["kind"] in ("cmd", "proc") and any(t["t"] == "w" and text[t["s"]:t["e"]] == "case" for t in r["tokens"]):
            return {"unknown": "shell-differs"}  # bash 3.2 ends the substitution at a `case` pattern's `)`
    return {"cls": cls, "regions": regions}


def shell_word(raw, home=None):
    """One word's text as the shells fill it in: `raw`, `value` (None unless every atom of the word is one of
    `allowed`, the atoms bash 3.2 and zsh 5.9 read alike), `lower`, `marks` (variable, substitution, glob, brace,
    tilde, procsub, zsh-equals, shell-differs: those of each other atom, never empty when `value` is None), `pattern`
    (the value as an fnmatch pattern with its quoted glob characters bracketed, `*` when the value is not known) and
    `pattern_lower`; for the reader also `arith` (the arithmetic texts it holds), `sets` (the names a `${NAME:=...}`
    assigns, an empty name when the name is built), `home_used`, `joined` (the word with its joined lines removed, or
    None) and `differs` (the command holding the word reads otherwise in one shell). `home` False means HOME (or IFS)
    is assigned: `~` and `$HOME` stay unknown; `home` None is the environment's HOME as written.
    An unset or empty HOME (or an empty `home`) is not known: `~`, `$HOME` and `"$HOME"` stay unknown; so does `~`
    when the home text holds a character other than ASCII letters and digits, `._-/+:@%,`, a blank, a tab, and
    non-ASCII letters and digits. zsh is assumed to run with its default options: with `magic_equal_subst`,
    `brace_ccl` or `rc_quotes` set, the value of an allowed atom may differ."""
    res = {"raw": raw, "value": None, "lower": None, "marks": [], "pattern": "*", "pattern_lower": "*", "arith": [],
           "sets": [], "home_used": False, "joined": None, "differs": False}
    if not isinstance(raw, str):
        res["marks"] = ["shell-differs"]
        return res
    sp = shell_scan(raw)
    if "unknown" in sp:
        res["marks"] = ["shell-differs"]
        return res
    regs = sp["regions"]
    at = {(r["parent"], r["start"]): (x, r) for x, r in enumerate(regs) if x}
    # the environment's HOME as written (a final `/` or `/./` kept), as the shells use it; empty or unset: not known
    hometext = None if home is False else (str(home) if home is not None else os.environ.get("HOME")) or None
    assign = SH_ASSIGN.match(raw)
    # a word made of these atoms alone has a value (bare characters are no atom): bash 3.2 and zsh 5.9 print it alike;
    # any other atom leaves the value unknown with the marks `signs` gives it (shell-differs where it names none)
    bare = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-/+:@%,")
    allowed = frozenset({
        "X",
        "U",
        "SQ",
        "DQ",
        "ESC",
        "DQ_ESC",
        "TILDE",
        "HOME",
        "DQ_HOME",
        "ASSIGN",
        "BRACE_LIT",
    })
    signs = {"GLOB": "glob", "CLASS": "glob", "CLASS_ODD": "glob shell-differs", "BRACE_LIST": "brace",
             "BRACE_RANGE": "brace", "BRACE_NEST": "brace", "BRACE_TE": "brace", "VAR": "variable",
             "DQ_VAR": "variable", "VAR_ODD": "variable shell-differs", "VAROP": "variable", "DQ_VAROP": "variable", "ARITH": "variable",
             "DQ_ARITH": "variable", "SUBST": "substitution", "DQ_SUBST": "substitution", "PROC": "procsub",
             "TUSER": "tilde", "TILDE_ODD": "tilde", "TILDE_MID": "tilde", "EQHEAD": "zsh-equals",
             "EQ_MID": "zsh-equals"}
    pieces, atoms, marks, joins, stack = [], [], [], [], []
    if assign:  # `NAME=` or `NAME+=` heads the word; `NAME[...]=` is read apart
        atoms.append("ASSIGN" if assign.group(2) is None else "ASSIGN_SUB")
        pieces.append(("plain", raw[:assign.end()]))
    # zsh runs code a value holds through a flag or `~` `=` `^` in `${...}` (nested ones too) or `$~x`; bash refuses
    if re.search(r"\$\{[(~=^]|\$[~=^+](?:[A-Za-z_]|[^\x00-\x7f])", raw):  # S25 S39
        marks.append("shell-differs")
        res["arith"].append(("expression", None))  # a value run as code changes later commands like `arith`
        res["differs"] = True
    i, n, dq, dq_id, steps, shut = assign.end() if assign else 0, len(raw), None, 0, 0, -1
    while i < n:
        steps += 1
        if steps > n + 1:  # guard: a pass that does not move on ends the word as unknown
            atoms.append("OTHER")
            break
        ch = raw[i]
        if dq is not None and i == dq - 1:
            dq = None
            i += 1
            continue
        hit = at.get((dq_id if dq is not None else 0, i))
        if hit is not None:
            x, r = hit
            kind, e = r["kind"], r["end"]
            body = raw[r["inner"][0]:r["inner"][1]]
            q = "" if dq is None else "DQ_"
            if kind == "dq":
                atoms.append("DQ")
                dq, dq_id = e, x
                i += 1
                continue
            if kind in ("ansi", "locale"):
                atoms.append(kind.upper())  # `$'...'` and `$"..."` are not filled in: the shells read some apart
            elif kind in ("cmd", "tick"):
                atoms.append(q + "SUBST")
            elif kind == "proc":
                atoms.append("EQHEAD" if raw[i] == "=" else "PROC")
            elif kind == "param" and body == "HOME":
                atoms.append(q + "HOME")
                if hometext is not None:
                    pieces.append(("home", hometext))
                    res["home_used"] = True
            elif kind == "param":
                atoms.append(q + ("VAR" if re.fullmatch(SH_NAME, body) else "VAROP"))
                head = re.match(r"([#!]?)(" + SH_NAME + r"|[0-9]+|[@*#?$!-])(?:\[([^\]]*)\])?", body)
                if body[:1] in ("(", "$", "{") or head is None:
                    if "=" in body:
                        res["sets"].append("")  # a flag or a nested name: the assigned name is not known
                else:
                    rest = body[head.end():]
                    if head.group(3) is not None and head.group(3) not in ("@", "*"):
                        res["arith"].append(("expression", head.group(3)))
                    if rest.startswith(("::=", ":=", "=")):
                        res["sets"].append("" if head.group(1) else head.group(2))
                    elif rest[:1] == ":" and rest[1:2] not in ("-", "=", "?", "+"):
                        res["arith"].append(("expression", rest[1:]))
            else:
                atoms.append(q + "ARITH")
                res["arith"].append(("expression", body))
            joins.extend(i + m.start() for m in re.finditer(r"\\\n", raw[i:e]) if kind != "ansi")  # S46: inside too
            i = e
            continue
        if ch == "\\":
            nx = raw[i + 1:i + 2]
            if nx == "\n":
                joins.append(i)
                i += 2
                continue
            if dq is not None and nx not in ("$", "`", '"', "\\"):
                pieces.append(("lit", "\\"))
                i += 1
                continue
            atoms.append("OTHER" if not nx else "ESC" if dq is None else "DQ_ESC")
            pieces.append(("lit", nx))
            i += 2
            continue
        if ch == "$" and (raw[i + 1:i + 2] in ("=", "~", "^", "+") or
                          re.match(r"#(?:[A-Za-z_{]|[^\x00-\x7f])", raw[i + 1:i + 3])):
            atoms.append("OTHER")  # zsh's `$=x`, `$~x`, `$^x`, `$+x`, `$#x`; bash reads `$` or `$#` and a word
            i = re.compile(r"[=~^+#]+(?:[A-Za-z_0-9]|[^\x00-\x7f])*").match(raw, i + 1).end()
            continue
        if ch == "$":
            m = re.compile(SH_NAME + r"|[0-9]|[@*#?$!-]").match(raw, i + 1)  # a name as wide as the shells read it
            if m is None:  # no name after it: the `$` is a character
                atoms.append("X" if dq is None else "DQ")
                pieces.append(("lit", "$"))
                i += 1
                continue
            j = m.end()
            atoms.append(("" if dq is None else "DQ_") + ("HOME" if m.group(0) == "HOME" else "VAR"))
            if m.group(0) == "HOME" and hometext is not None:
                pieces.append(("home", hometext))
                res["home_used"] = True
            if raw[j:j + 1] == "[" and re.match(SH_NAME, m.group(0)):
                close = raw.find("]", j)
                atoms.append("VAR_ODD")  # zsh reads `$name[...]` as a subscript, bash as a word and `[...]`
                res["arith"].append(("expression", raw[j + 1:close] if close > 0 else None))
            if raw[j:j + 1] == ":" and re.match(SH_NAME, raw[j + 1:j + 2]):
                atoms.append("VAR_ODD")  # zsh's modifier `$name:h`; bash reads `:h` as text
                break
            i = j
            continue
        if dq is not None:
            pieces.append(("lit", ch))
            i += 1
            continue
        if ch == "'":
            e = raw.find("'", i + 1)
            if e < 0:  # S35: no closing quote (an apostrophe from a comment, say): unknown, and the pass ends here
                atoms.append("OTHER")
                break
            atoms.append("SQ")
            pieces.append(("lit", raw[i + 1:e]))
            i = e + 1
            continue
        if ch in bare:
            if stack and (ch == "," or raw[i:i + 2] == ".."):
                stack[-1][1 if ch == "," else 2] = True  # a list or a range: the shells expand the pair
        elif ch == "~" and i == 0:
            j = (raw + "/").find("/")
            if j == 1:  # S50: `~` alone or before `/` is the home folder; any other text after it is not known
                atoms.append("TILDE")
                if hometext is not None:
                    pieces.append(("home", hometext))
                    res["home_used"] = True
                i += 1
                continue
            atoms.append("TUSER" if re.fullmatch(r"[A-Za-z0-9._-]+", raw[1:j]) else "TILDE_ODD")  # S20
        elif ch == "~":
            atoms.append("TILDE_MID" if assign else "X")  # bash fills in `~` after `NAME=` and `:`, zsh does not
        elif ch == "=" and assign and (i == assign.end() or raw[i - 1] == ":"):
            atoms.append("EQ_MID")  # zsh fills in `=name` at the head of a value and after its `:`
        elif ch == "=":
            atoms.append("EQHEAD" if i == 0 and n > 1 else "X")
        elif ch == "!":
            atoms.append("X")
        elif ch in "#^":
            atoms.append("XG")  # zsh's extended glob characters: a pattern where that option is on
        elif ch in "*?":
            atoms.append("GLOB")
        elif ch == "[":
            if i > shut:  # the class ends at the first `]` after it, past `[:...:]`; looked for once per stretch
                j = i + 1 + (raw[i + 1:i + 2] in ("!", "^"))
                j += raw[j:j + 1] == "]"
                while j < n and raw[j] != "]":
                    if raw[j] == "[" and raw[j + 1:j + 2] in (":", ".", "="):
                        k = raw.find(raw[j + 1] + "]", j + 2)
                        j = n if k < 0 else k + 2
                    else:
                        j += 1
                shut = j
                if j < n and re.fullmatch(r"[!^]?[A-Za-z0-9._-]*", raw[i + 1:j]):
                    atoms.append("CLASS")
                    i = j + 1
                    continue
            atoms.append("CLASS_ODD")  # quotes, regions or other characters in it, or no `]` after it
        elif ch == "{":
            stack.append([len(pieces), False, False, False])
        elif ch == "}" and stack:
            start, comma, dots, nest = stack.pop()
            if stack:
                stack[-1][3] = True
            # zsh also reads `..` (and bash or zsh `,` `{` `}`) in quotes or after a backslash in the pair: not known
            comma = comma or (not nest and any(k != "plain" and re.search(r"[,.{}]", t) for k, t in pieces[start:]))
            atoms.append("BRACE_NEST" if nest else "BRACE_LIST" if comma else "BRACE_RANGE" if dots else "BRACE_LIT")
        elif ch == "}":
            atoms.append("OTHER")
            res["differs"] = True  # a stray `}`: zsh fails, bash keeps it
        elif ord(ch) > 127 and (ch.isalpha() or ch.isdigit()):
            atoms.append("U")
        else:
            atoms.append("OTHER")  # blanks of other kinds, control characters, `]`, `(`, `<` and the like in a word
        pieces.append(("plain", ch))
        i += 1
    # zsh reads the first character once quotes and backslashes are gone (`""~/x`, `''=rm`), bash as written; so do
    # the value of `NAME=` and each part after its `:`. A bare `~` or `=` that was not written first is not known
    starts = [raw] + (raw[assign.end():].split(":") if assign else [])
    firsts = [(re.sub(r"\$['\"]|['\"\\]", "", s)[:1], s[:1]) for s in starts]
    marks.extend({"~": "tilde", "=": "zsh-equals"}[c] for c, w in firsts if c in ("~", "=") and c != w)  # S36 S37
    if stack:
        atoms.append("OTHER")  # a `{` with no `}`
    if ("~" in raw or "=" in raw) and any(a.startswith("BRACE_") for a in atoms):
        atoms.append("BRACE_TE")  # the shells fill in `~` and `=` in the words a list leaves (`{,}~/x`)
    atoms = [] if raw in ("[", "]", "{", "}") else atoms  # a test bracket or a group brace alone is a plain word
    atoms += ["JOIN"] if joins else []
    unset = ("TILDE", "HOME", "DQ_HOME") if hometext is None else ()  # HOME is assigned in the text
    marks.extend(("variable", "tilde")[a == "TILDE"] for a in atoms if a in unset)  # so `~` and `$HOME` are unknown
    # bash splits an unquoted `$HOME` at IFS characters and globs it: known only for a home of bare characters
    marks.extend("variable" for a in atoms if a in ("HOME",) and not set(hometext or "") <= bare)
    # a leading `~` keeps the home text as written in both shells only for these characters (bash 3.2 drops 0x01 and
    # 0x7f and globs `*?[`): ASCII letters and digits, `._-/+:@%,`, a blank, a tab, letters and digits outside ASCII
    marks.extend("tilde" for a in atoms if a == "TILDE" and not all(ord(c) > 127 and (c.isalpha() or c.isdigit())
                                                                  for c in set(hometext or "") - bare - {" ", chr(9)}))
    bad = [a for a in dict.fromkeys(atoms) if a not in allowed]
    marks.extend(m for a in bad if a != "JOIN" for m in signs.get(a, "shell-differs").split())
    res["marks"] = list(dict.fromkeys(marks))
    if not res["marks"]:  # every atom is allowed: the value, and as a pattern with its quoted glob characters kept
        res["value"] = "".join(t for _, t in pieces)
        res["lower"] = res["value"].lower()
        res["pattern"] = "".join(t if k != "lit" else t.replace("[", "[[]").replace("*", "[*]").replace("?", "[?]")
                                 for k, t in pieces)  # S6
        res["pattern_lower"] = res["pattern"].lower()
    if joins:
        res["joined"] = "".join(raw[a + 2:b] for a, b in zip([-2] + joins, joins + [n]))
    alt = shell_word(res["joined"], home) if joins else None  # S11: R1, the shells read the word with its lines joined
    if alt is not None and (alt["value"], alt["marks"], alt["pattern"]) != (res["value"], res["marks"], res["pattern"]):
        res.update({key: alt[key] for key in ("arith", "sets", "home_used")})
        res.update(marks=list(dict.fromkeys(alt["marks"] + ["shell-differs"])), value=None, lower=None, differs=True)
    if "JOIN" in bad:  # a joined line in the word: the shells read it joined, this reader does not say it knows it
        res.update(value=None, lower=None, pattern="*", pattern_lower="*",
                   marks=list(dict.fromkeys(res["marks"] + ["shell-differs"])))
    return res


def redirect_form(op, target=None):
    """The kind of one redirection from its operator (with the descriptor before it) and its target word (a word dict
    or text): `op`, `fd`, `kind` (write, append, readwrite, read, dup, close, heredoc, herestring, procsub, unknown),
    `both` (standard error too), `target`, `target_unknown` and `shell_differs` (the shells read it apart; the kind is
    the reading of the shell that writes more)."""
    res = {"op": op, "fd": None, "kind": "unknown", "both": False, "target": None, "target_unknown": True,
           "shell_differs": False}
    try:
        if not isinstance(op, str):
            return res
        if isinstance(target, str):
            target = shell_word(target)
        target = target if isinstance(target, dict) else None
        if target is not None and not (isinstance(target["raw"], str) and isinstance(target["marks"], list) and
                                       (target["value"] is None or isinstance(target["value"], str))):
            raise ValueError("a target word this reader did not make")
        res["target"] = target
        m = SH_FD.match(op)
        core = op[m.end():] if m else op
        if m:
            res["fd"] = m.group(0)
            res["shell_differs"] = len(res["fd"]) > 1  # two digits or `{name}`: bash 3.2 or zsh reads a word
        form = SH_OPERATORS.get(core)
        if form is None or form[0] in ("sep", "paren", "case"):
            return res
        kind, res["both"] = form[0], form[1]
        res["shell_differs"] = res["shell_differs"] or form[2]
        value = target["value"] if target else None
        traw = target["raw"] if target else ""
        if kind == "dup":
            digits = value is not None and re.fullmatch(r"[0-9]+", value) is not None  # A4: digits copy, a name writes
            if digits:
                kind, res["both"] = "dup", False
            elif value == "-":
                kind, res["both"] = "close", False
            elif core == ">&" and value is not None and re.fullmatch(r"[0-9]+-", value):
                kind, res["shell_differs"] = "write", True  # bash moves the descriptor, zsh writes the file `1-`
            elif core == ">&":
                kind = "write"
                res["shell_differs"] = res["shell_differs"] or res["fd"] is not None
            else:
                kind = "unknown"
        if kind in ("write", "append", "read") and traw[:2] in ("<(", ">("):  # A6: a process substitution as the target
            kind = "procsub"
        res["kind"] = kind
        if kind in ("dup", "close", "heredoc"):
            res["target_unknown"] = target is None
        else:
            res["target_unknown"] = target is None or value is None
    except Exception:  # S30: R19, a target this reader trips on is unknown, never an exception
        return {"op": op, "fd": None, "kind": "unknown", "both": False, "target": None, "target_unknown": True,
                "shell_differs": False}
    return res


def command_position(words, home=None, depth=0):
    """The command word of one simple command's words (word dicts): the leading reserved words (`keywords`), the
    assignments, the wrappers with their options and option values (a split `env -S` string is read again), the
    command word, its arguments, `chdir` (`env -C`, `sudo -D`), `unknown` (reasons), and for the reader `causes`
    (`builtin`, `assign`: what may change a later command word) and `arith` (texts the shells evaluate)."""
    out = {"keywords": [], "assigns": [], "wrappers": [], "command": None, "args": [], "chdir": None, "unknown": [],
           "causes": [], "arith": []}
    try:
        ws = list(words)
        if not all(isinstance(w["raw"], str) and isinstance(w["marks"], list) and
                   (w["value"] is None or isinstance(w["value"], str)) for w in ws):
            raise ValueError("a word this reader did not make")
        k, keys = 0, ("if", "then", "else", "elif", "do", "while", "until", "!")
        while k < len(ws) and (ws[k].get("joined") or ws[k]["raw"]) in keys:  # E1: keywords; S10: read joined
            out["keywords"].append(ws[k])
            k += 1
        differs = any(w.get("joined") for w in out["keywords"])  # a joined line made the word a reserved word
        shell_level, env_level, splits, at_command, brace_head = True, False, 0, False, False
        while k < len(ws):
            w = ws[k]
            raw, value = w.get("joined") or w["raw"], w["value"]  # S9: R1, the shells read the word with lines joined
            head = SH_ASSIGN.match(raw) if shell_level else (SH_ASSIGN.match(value) if env_level and value else None)
            differs = differs or (shell_level and (head is None) != (SH_ASSIGN.match(w["raw"]) is None))
            if head is not None:
                a = dict(w)
                name = head.group(1)
                if head.group(2) is not None:
                    out["arith"].append(("expression", head.group(2)[1:-1]))
                safe = re.fullmatch(r"[a-z_][a-z0-9_]*(?<!_functions)", name) and name not in SH_ZSH_SPECIAL  # S32
                if head.group(2) is not None or not safe:  # a zsh `*_functions` array names hook functions
                    out["causes"].append("assign")
                out["assigns"].append(a)
                k += 1
                continue
            if env_level and value is None:
                out["unknown"].append("env-word")
                out["args"] = ws[k:]
                break
            brace_head = brace_head or (shell_level and len(raw) > 1 and raw[0] == "{")  # S22: zsh may read a group
            name = value.rsplit("/", 1)[-1] if value else None
            if shell_level and raw in ("time", "noglob", "nocorrect", "-", "repeat", "coproc"):
                differs = differs or raw != w["raw"]  # a joined line made the word a reserved word or a zsh wrapper
            if raw == "time" and shell_level:
                out["wrappers"].append(w)
                k += 1
                if k < len(ws) and (ws[k]["value"] or "").startswith("-"):
                    out["unknown"].append("shell-differs")  # bash 3.2 takes `time -p`, zsh runs `-p`
                    if ws[k]["value"] == "-p":
                        out["wrappers"].append(ws[k])
                        k += 1
                continue
            if raw in ("noglob", "nocorrect", "-") and shell_level:
                out["wrappers"].append(w)
                out["unknown"].append("shell-differs")  # zsh only
                if raw == "noglob":
                    out["causes"].append("builtin")
                k += 1
                continue
            if raw == "repeat" and shell_level and k + 1 < len(ws):
                out["wrappers"].extend(ws[k:k + 2])
                out["arith"].append(("number", ws[k + 1]["value"]))
                out["unknown"].append("shell-differs")
                k += 2
                continue
            if raw == "coproc":
                out["unknown"].append("coproc")
                out["args"] = ws[k:]
                break
            if name not in SH_WRAPPERS:
                at_command = True
                break
            noval, takes = SH_WRAPPERS[name]
            out["wrappers"].append(w)
            k += 1
            stop, found = None, []
            while k < len(ws) and stop is None:
                o = ws[k]
                ov = o["value"]
                if ov is None:
                    stop = "wrapper-option"
                    break
                if ov == "--":
                    out["wrappers"].append(o)
                    k += 1
                    break
                if name == "env" and ov == "-":
                    out["wrappers"].append(o)
                    k += 1
                    continue
                if not ov.startswith("-") or ov == "-":
                    break
                out["wrappers"].append(o)
                k += 1
                if name == "nice" and re.fullmatch(r"-[0-9]+", ov):
                    continue
                if ov.startswith("--"):
                    key, eq, rest = ov.partition("=")
                    if key in takes and not eq and k < len(ws):
                        valword, k = ws[k], k + 1
                        out["wrappers"].append(valword)
                        found.append((key, valword["value"], valword))
                    elif key in takes and eq:
                        found.append((key, rest, None))
                    elif key not in noval or eq:
                        stop = "wrapper-option"
                    continue
                j = 1
                while j < len(ov):
                    flag = "-" + ov[j]
                    if flag in noval:
                        j += 1
                        continue
                    if flag in takes and j + 1 < len(ov):
                        found.append((flag, ov[j + 1:], None))
                    elif flag in takes and k < len(ws):
                        valword, k = ws[k], k + 1  # E2: the option's value is the next word
                        out["wrappers"].append(valword)
                        found.append((flag, valword["value"], valword))
                    else:
                        stop = "wrapper-option"
                    break
            for flag, text, valword in found:
                if flag in ("-C", "--chdir", "-D") and name in ("env", "sudo"):
                    out["chdir"] = valword if valword is not None else dict(shell_word(text if text else "", home),
                                                                            span=w.get("span"))
                elif flag == "-P" and name == "env":
                    stop = "env-path"  # another search path for the command word
                elif flag in ("-S", "--split-string") and name == "env":
                    sp = shell_scan(text) if isinstance(text, str) and not any(x in text for x in "$#\\") else None
                    splits += 1
                    if sp is None or "unknown" in sp or len(sp["regions"]) > 1 or splits > MAX_DEPTH - depth or \
                            any(t["t"] != "w" for t in sp["regions"][0]["tokens"]):
                        stop = "env-split"
                        continue
                    new = [dict(shell_word(text[t["s"]:t["e"]], home), span=(valword or w).get("span"))
                           for t in sp["regions"][0]["tokens"]]
                    ws[k:k] = new  # E3: the `env -S` string is split again by shell rules
            if stop:
                out["unknown"].append(stop)
                out["args"] = ws[k:]
                if name in ("command", "builtin", "exec"):
                    out["causes"].append("builtin")  # the command word not found may be any builtin
                break
            if name == "timeout":
                if k < len(ws) and re.fullmatch(r"[0-9]+(\.[0-9]+)?[smhd]?", ws[k]["value"] or ""):
                    out["wrappers"].append(ws[k])
                    k += 1
                else:
                    out["unknown"].append("timeout-duration")
                    out["args"] = ws[k:]
                    break
            shell_level, env_level = False, name in ("env", "sudo")
        if at_command:
            out["command"] = ws[k]
            out["args"] = ws[k + 1:]
        if differs:
            out["unknown"].append("shell-differs")  # S13: the word as written and the word joined read apart
        if brace_head:
            out["unknown"].append("shell-differs")  # `{rm` or `{a,b}` as the command word: zsh reads a group or a word
        every = out["keywords"] + out["assigns"] + out["wrappers"] + out["args"] + \
            ([out["command"]] if out["command"] else [])
        for x in every:
            out["arith"].extend(x.get("arith", []))
            out["causes"].extend("assign" for nm in x.get("sets", []) if not (
                re.fullmatch(r"[a-z_][a-z0-9_]*(?<!_functions)", nm) and nm not in SH_ZSH_SPECIAL))
            if any(q in x["raw"] for q in "'\"") and "[" in x["raw"] and ("$(" in x["raw"] or "`" in x["raw"]):
                out["arith"].append(("number", None))  # bash evaluates a quoted subscript with a substitution in it
        command = out["command"]
        if command is not None:
            value, args = command["value"], [a["value"] for a in out["args"]]
            name = value.rsplit("/", 1)[-1] if value else None
            if value is None:
                out["causes"].append("builtin")  # a command word built at run time may be any builtin
            if name == "find" and any(a in FIND_ACTIONS for a in args):
                out["unknown"].append("exec-command")
            if value == "time":
                out["unknown"].append("exec-command")  # S18: the program `time` (quoted, or after a wrapper) runs args
            safe = SH_SAFE.get(value, False)
            if safe == "set":
                j, safe = 0, None
                while j < len(args) and args[j] != "--" and safe is None:
                    a = args[j]
                    if a is not None and len(a) > 1 and re.fullmatch(r"[-+][euxv]*o?", a):
                        j += 2 if a.endswith("o") else 1
                        if a.endswith("o") and (j > len(args) or args[j - 1] not in SH_SET_SAFE):
                            safe = False
                    else:
                        safe = False
            elif safe == "assign":
                safe = None if all(a is not None and re.fullmatch(r"[a-z_][a-z0-9_]*(?<!_functions)(=.*)?", a, re.S)
                                   and a.split("=", 1)[0] not in SH_ZSH_SPECIAL for a in args) else False
            if value in SH_BUILTINS and safe is not None:  # S7: a builtin outside the safe set may change later words
                out["causes"].append("builtin")
            if SH_ARITH.get(value) in ("number", "expression"):
                out["arith"].extend((SH_ARITH[value], a) for a in args)
            if value in ("[", "test"):
                out["arith"].extend(("number", args[x + 1] if x + 1 < len(args) else None)
                                    for x, a in enumerate(args) if a in ("-t", "-v"))
            if value == "printf":
                j = 2 if args[:1] == ["-v"] else 0
                fmt = args[j] if j < len(args) else ""
                if fmt is None or re.search(r"%[-+ #0-9.*]*[diouxXeEfFgGaA]", fmt):
                    out["arith"].extend(("number", a) for a in args[j + 1:])
    except Exception:  # S29: R19, words this reader trips on are unknown, never an exception
        return {"keywords": [], "assigns": [], "wrappers": [], "command": None, "args": [], "chdir": None,
                "unknown": ["reader-error"], "causes": [], "arith": []}
    return out


def shell_compare(text, scan):
    """R24: each command text the scan holds (the text and each inner command text up to MAX_DEPTH levels) is
    compared with `parse` of the same text with its inner texts masked (`"xx..x"`, line breaks kept). Returns
    (`parse-differs` or None, the positions of the heredoc and here-string operators `data_ops` finds to be data).
    `parse` and `data_ops` serve this comparison and the data positions only; no word comes from them."""
    regions = scan["regions"]
    masks = {}
    for x, r in enumerate(regions):
        p = r["parent"]
        if p is not None and regions[p]["kind"] == "body":
            p = regions[p]["parent"]
        if p is not None and regions[p]["kind"] in ("top", "cmd", "proc", "tick") and \
                (r["kind"] not in ("dq", "body") or (r["kind"] == "dq" and r["kids"])):
            masks.setdefault(p, []).append((r["start"], r["end"]))
    data = set()
    for x, r in enumerate(regions):
        if r["kind"] not in ("top", "cmd", "proc", "tick") or r["escape"] or r["level"] > MAX_DEPTH:
            continue
        a, b = r["inner"]
        chars, hidden = list(text[a:b]), bytearray(b - a)
        for s, e in masks.get(x, ()):
            for j in range(s - a, e - a):
                hidden[j] = 1
                chars[j] = chars[j] if chars[j] == "\n" else "x"
            chars[s - a] = chars[e - 1 - a] = '"'
        masked = "".join(chars)
        parsed = parse(masked)
        if parsed is None:
            return "parse-differs", data
        theirs = ["C"] * (b - a)
        for s, e in parsed["quotes"]:
            theirs[s:e] = ["Q"] * (e - s)
        skel = parsed["skel"]
        for j in range(b - a - 1):
            if skel[j] == "Q" and masked[j] == "\\":  # an escape outside quotes, `QQ` in the skeleton
                theirs[j] = theirs[j + 1] = "Q"
        for kind, pos, _ in parsed["ops"]:
            m = HEREDOC_OPEN.match(masked, pos) if kind == "hd" else None
            for j in range(m.start() + 2 + (m.group(1) == "-"), m.end()) if m else ():
                theirs[j] = "C" if masked[j] in " \t" else "H"
        for s, e in parsed["comments"]:
            theirs[s:e] = ["M"] * (e - s)
        for _, s, d in parsed["bodies"]:
            e = masked.find("\n", d)
            e = len(masked) if e < 0 else e
            theirs[s:e] = ["B"] * (e - s)
        mine = scan["cls"][a:b]
        if any(not hidden[j] and mine[j] != theirs[j] for j in range(b - a)):
            return "parse-differs", data
        if 0 < len(parsed["ops"]) <= 64:  # ceiling: data_ops costs heredocs times commands; past 64 a body is `other`
            data.update(parsed["ops"][index][1] + a for index in data_ops(masked, parsed))
    return None, data


def shell_grammar(text, scan, ctx, base, home, data_at):
    """The simple commands of one command text of the scan (region `ctx`) at depth `base`: reserved words, groups,
    subshells, `case`, `for`, `[[ ]]`, `(( ))`, function definitions and the redirections after a compound command
    are read here, each command's words with shell_word, command_position and redirect_form. Returns `commands`,
    `deep` (a command lies deeper than MAX_DEPTH) and `unknown` (a form this reader does not follow)."""
    regions = scan["regions"]
    toks = regions[ctx]["tokens"]
    ckind = {"top": "top", "cmd": "substitution", "proc": "procsub", "tick": "backtick"}[regions[ctx]["kind"]]
    fail, differs = {"commands": [], "deep": False, "unknown": "syntax"}, {"commands": [], "deep": False,
                                                                          "unknown": "shell-differs"}
    out, gstack, fns, lead, groups = [], [], [], [], []  # groups: the subshells and groups around, innermost last
    live = []  # the function definitions not yet closed (`fns` holds them all)
    frag, state, short, after_ok, dangling, piped, deep = None, "cmd", False, False, False, None, False
    i, n, steps = 0, len(toks), 0
    while True:
        steps += 1
        if steps > 3 * n + 3:  # guard: a token is taken at most twice (zsh's short form looks at it again)
            return {"commands": [], "deep": False, "unknown": "reader-steps"}
        live = [fn for fn in live if fn["end"] is None]  # S27: the loops below walk the open definitions only
        # ceiling: past 256 open definitions (`a() a() ...` with no body yet) the text is unknown; 16,000 of them
        # (64 KB) end in 0.1 s here. Raise it after timing such a chain near the 65,536 ceiling
        if sum(fn["end"] is None for fn in live) > 256:  # S45
            return {"commands": [], "deep": False, "unknown": "too-many-functions"}
        tok = toks[i] if i < n else None
        t = tok["t"] if tok else None
        op = tok["op"] if t == "op" else None
        opk = SH_OPERATORS[op][0] if op else None
        raw = text[tok["s"]:tok["e"]].replace("\\\n", "") if t == "w" else None  # R1: a reserved word is read joined
        rejoined = t == "w" and len(raw) != tok["e"] - tok["s"]
        if frag is not None and (frag["done"] or tok is None or t == "nl" or op == ")" or
                                 (state != "pat" and opk in ("sep", "case"))):
            sep = "" if tok is None or op == ")" or frag["done"] else ("\n" if t == "nl" else op)
            depth, kind = base + len(groups), groups[-1] if groups else ckind
            after_ok, c = True, None
            if frag["closing"] and not frag["redirs"]:
                pass
            elif depth > MAX_DEPTH:
                deep = True
            else:
                wd = [dict(shell_word(text[w["s"]:w["e"]], home), span=(w["s"], w["e"])) for w in frag["words"]]
                wd = [dict(shell_word("".join(ch for ch, cl in zip(text[w["s"]:w["e"]], scan["cls"][w["s"]:w["e"]])
                                              if cl != "M"), home), raw=text[w["s"]:w["e"]], span=(w["s"], w["e"]))
                      if w.get("cut") else d for w, d in zip(frag["words"], wd)]  # merged words: comments left out
                if frag["head"] is None and not frag["closing"]:
                    cp = command_position(wd, home, depth)  # S33: the depth bounds a split `env -S` string
                    words = cp["keywords"] + cp["assigns"] + cp["wrappers"] + ([cp["command"]] if cp["command"] else [])
                    words += cp["args"]
                else:
                    cp = {"keywords": [], "assigns": [], "wrappers": [], "command": None, "args": [], "chdir": None,
                          "unknown": [], "causes": [], "arith": [x for d in wd for x in d["arith"]]}
                    cp["causes"] = ["assign" for d in wd for nm in d["sets"] if not (
                        re.fullmatch(r"[a-z_][a-z0-9_]*(?<!_functions)", nm) and nm not in SH_ZSH_SPECIAL)]
                    words = wd
                c = {"span": (frag["start"], frag["end"]), "kind": kind, "depth": depth, "parent": None, "sep": sep,
                     "assigns": cp["assigns"], "wrappers": cp["wrappers"], "command": cp["command"], "args": cp["args"],
                     "chdir": cp["chdir"], "words": words, "unknown": frag["fl"] + cp["unknown"], "rewired_by": [],
                     "redirects": [], "keywords": cp["keywords"], "keyword": frag["head"],
                     "causes": frag["causes"] + cp["causes"], "defines": 0, "_from": piped, "_texts": [], "_inner": []}
                arith, todo = frag["arith"] + cp["arith"], [r for w in frag["words"] for r in w["regs"]]
                for optok, tg in frag["redirs"]:
                    tw = dict(shell_word(text[tg["s"]:tg["e"]], home), span=(tg["s"], tg["e"])) if tg else None
                    rd = redirect_form(text[optok["s"]:optok["e"]], tw)
                    rd["span"] = (optok["s"], (tg or optok)["e"])
                    rd["shell_differs"] = rd["shell_differs"] or "fd-digits" in optok["fl"]
                    if rd["kind"] in ("heredoc", "herestring"):
                        rd["body"], rd["quoted"] = optok.get("bodyspan"), optok.get("quoted", False)
                        tool = (cp["command"] or {}).get("value")  # R21 as decided: a data body for `cat` and `tee`
                        rd["body_use"] = "data" if optok["at"] in data_at and tool in ("cat", "tee") else "other"  # S34
                        body_text = text[rd["body"][0]:rd["body"][1]] if rd["body"] and not rd["quoted"] else ""
                        if re.search(r"\$\{[(~=^]|\$[~=^+](?:[A-Za-z_]|[^\x00-\x7f])", body_text):  # S40: zsh runs it
                            c["unknown"].append("shell-differs")
                            arith.append(("expression", None))  # like `arith`: the commands after it are rewired
                    if tw:
                        arith += tw["arith"]
                        c["causes"] += ["assign" for nm in tw["sets"] if not (
                            re.fullmatch(r"[a-z_][a-z0-9_]*(?<!_functions)", nm) and nm not in SH_ZSH_SPECIAL)]
                    c["redirects"].append(rd)
                    todo += (tg["regs"] if tg else []) + ([optok["body"]] if "body" in optok else [])
                if any(w["differs"] for w in wd + [rd["target"] for rd in c["redirects"] if rd["target"]]) and \
                        "shell-differs" not in c["unknown"]:
                    c["unknown"].append("shell-differs")  # a word read joined, a value run as code, a stray `}`
                while todo:
                    r = todo.pop()
                    if regions[r]["kind"] in ("cmd", "proc", "tick"):
                        c["_inner"].append(r)
                    else:
                        todo.extend(regions[r]["kids"])
                c["_inner"].sort()
                if any(v is None or not re.fullmatch(r"[0-9]+" if p == "number" else r"[0-9+\-*/%<>=!&|^~?:() \t]*", v)
                       for p, v in arith):  # S8: an arithmetic place holding more than numbers may run code
                    c["unknown"].append("arith")
                    c["causes"].append("arith")
                if sep in ("|&", "&|", "&!", ";&", ";|", ";;&") or \
                        any("numglob" in w["fl"] for w in frag["words"] + [tg for _, tg in frag["redirs"] if tg]):
                    c["unknown"].append("shell-differs")  # bash 4 or zsh forms, and zsh's number glob `<1-5>`
                name = (c["command"] or {}).get("value")
                tail = name.rsplit("/", 1)[-1] if name else None
                av = [a["value"] for a in c["args"]]
                c["_echo"] = " ".join(av) if name == "echo" and not (c["wrappers"] or c["assigns"] or c["redirects"]) and \
                    not (av and (av[0] or "-").startswith("-")) and \
                    all(a["value"] is not None and "\\" not in a["raw"] for a in c["args"]) else None
                stdin = False
                if tail in SHELLS and tail in ("sh", "bash", "zsh", "dash", "ksh", "mksh", "oksh", "pdksh", "yash",
                                               "ash", "hush", "rbash", "posh"):
                    j, cflag, odd = 0, False, False
                    while j < len(av) and av[j] and av[j][0] in "-+" and av[j] not in ("-", "--"):
                        cluster = re.fullmatch(r"[-+][A-Za-z]+", av[j]) is not None  # one-letter options run together
                        # S14: a long option (`--norc`, `--rcfile F`) or an `o` inside a cluster: the text is not read
                        odd = odd or not cluster or re.fullmatch(r"[-+][A-Za-z]*[oO][A-Za-z]+", av[j]) is not None
                        cflag = cflag or (cluster and av[j][0] == "-" and "c" in av[j][1:])
                        stdin = stdin or (cluster and av[j][0] == "-" and "s" in av[j][1:])
                        j += 2 if cluster and av[j][-1] in "oO" else 1  # S15: `-o name`, `-eo name`: the value is next
                    j += 1 if j < len(av) and av[j] == "--" else 0
                    if odd:
                        stdin = False
                        c["unknown"].append("shell-fed")
                    elif cflag:
                        c["_texts"].append(("shell-string", av[j] if j < len(av) else "",
                                            c["args"][j]["span"] if j < len(av) else c["span"]))
                    elif j < len(av) and not stdin and av[j] is None:  # S16 S41: `<(...)`, `=(...)`, `$X`, `${F}`
                        c["unknown"].append("shell-fed")  # a script or option word not known may be `-c` or a file
                    else:
                        stdin = stdin or j >= len(av) or av[j] in SH_FEEDS
                elif tail in SHELLS:
                    c["unknown"].append("shell-fed")  # a shell language this reader does not read
                elif name == "eval" and av:
                    c["_texts"].append(("shell-string", None if None in av else " ".join(av),
                                        (c["args"][0]["span"][0], c["args"][-1]["span"][1])))
                elif name == "trap" and av:
                    j = 1 if av[0] == "--" else 0
                    if j < len(av) and (av[j] is None or (av[j] not in ("", "-") and not av[j].startswith("-"))):
                        c["_texts"].append(("shell-string", av[j], c["args"][j]["span"]))
                elif name == "alias":
                    c["_texts"] += [("shell-string", a["value"].split("=", 1)[1] if a["value"] else None, a["span"])
                                    for a in c["args"] if a["value"] is None or "=" in a["value"]]
                elif name in (".", "source") and av:
                    stdin = av[0] in SH_FEEDS
                    proc = [r for r in c["_inner"] if regions[r]["kind"] == "proc" and
                            regions[r]["start"] == c["args"][0]["span"][0]]
                    if proc:
                        c["_srcproc"] = proc[0]
                        c["unknown"].append("shell-differs")  # bash 3.2 reads nothing from `. <(...)`, zsh runs it
                if stdin:
                    feeds = [rd for rd in c["redirects"] if rd["kind"] in ("heredoc", "herestring", "read")]
                    if feeds and feeds[-1]["kind"] == "heredoc":
                        feeds[-1]["body_use"] = "shell"
                        body = text[feeds[-1]["body"][0]:feeds[-1]["body"][1]]
                        if feeds[-1]["op"].endswith("<<-"):
                            body = "\n".join(x.lstrip("\t") for x in body.split("\n"))
                        if not feeds[-1]["quoted"] and any(x in body for x in "\\$`"):  # S4: the outer shell fills it in
                            c["unknown"].append("shell-fed")
                        else:
                            c["_texts"].append(("heredoc-shell", body, feeds[-1]["body"]))
                    elif feeds and feeds[-1]["kind"] == "herestring":
                        feeds[-1]["body_use"] = "shell"
                        target = feeds[-1]["target"]
                        c["_texts"].append(("heredoc-shell", target["value"] if target else None,
                                            target["span"] if target else feeds[-1]["span"]))
                    elif not feeds and isinstance(piped, dict) and piped.get("_echo") is not None:
                        c["_texts"].append(("fed-shell", piped["_echo"], (piped["args"][0]["span"][0], piped["args"][-1][
                            "span"][1]) if piped["args"] else piped["span"]))
                    else:
                        c["unknown"].append("shell-fed")
                if any(x[1] is None for x in c["_texts"]):
                    c["_texts"] = [x for x in c["_texts"] if x[1] is not None]
                    c["unknown"].append("shell-fed")
                for fn in live:  # only the definitions not yet closed, never all of them per command
                    if fn["first"] is None and fn["end"] is None:
                        fn["first"] = c
                        fn["end"] = c["span"][1] if fn["open"] is None else None
                out.append(c)
            piped = (c if c is not None else "compound") if sep in ("|", "|&") else None
            frag = None
        if tok is None:
            break
        if state == "pat":
            if t == "nl" or (op == "(" and frag is None):
                i += 1
                continue
            if t == "w" and raw == "esac" and frag is None:
                if not gstack or gstack[-1] != "case" or rejoined:
                    return fail
                gstack.pop()
                for fn in live:
                    fn["end"] = tok["e"] if fn["end"] is None and fn["open"] == len(gstack) else fn["end"]
                frag = {"words": [], "redirs": [], "fl": [], "arith": [], "causes": [], "start": tok["s"],
                        "end": tok["e"], "closing": True, "head": None, "done": False, "short_ok": False}
                state, lead = "closed", []
                i += 1
                continue
            if op == ")":
                state, lead = "cmd", []
                i += 1
                continue
            if t == "w" or op == "|":
                if frag is None:
                    frag = {"words": [], "redirs": [], "fl": [], "arith": [], "causes": [], "start": tok["s"],
                            "end": tok["e"], "closing": False, "head": "pattern", "done": False, "short_ok": False}
                if t == "w":
                    frag["words"].append(tok)
                frag["end"] = tok["e"]
                i += 1
                continue
            return fail
        if t == "nl":
            lead, after_ok = [], False
            state = "cmd" if state == "closed" else state
            i += 1
            continue
        if opk in ("sep", "case"):
            if not after_ok or (opk == "case" and (not gstack or gstack[-1] != "case")):
                return fail
            state, lead, after_ok, dangling = ("pat" if opk == "case" else "cmd"), [], False, op in ("&&", "||", "|", "|&")
            i += 1
            continue
        dangling = False
        if state == "closed" and t == "w":
            if frag is None or not frag["short_ok"]:
                return fail
            frag["done"], state, short = True, "cmd", True  # zsh's short form: the next word starts a command
            if gstack and gstack[-1] in ("if", "loop"):
                gstack.pop()  # the short form's body is one command with no `fi` or `done`
            continue
        if op == ")":
            if not gstack or gstack[-1] != "(":
                return fail
            gstack.pop()
            groups.pop()
            for fn in live:
                fn["end"] = tok["e"] if fn["end"] is None and fn["open"] == len(gstack) else fn["end"]
            frag = {"words": [], "redirs": [], "fl": [], "arith": [], "causes": [], "start": tok["s"], "end": tok["e"],
                    "closing": True, "head": None, "done": False, "short_ok": False}
            state, lead = "closed", []
            i += 1
            continue
        if t == "op" and opk != "paren":
            if frag is None:
                frag = {"words": list(lead), "redirs": [], "fl": ["shell-differs"] if short else [], "arith": [],
                        "causes": [], "start": (lead or [tok])[0]["s"], "end": tok["e"], "closing": False, "head": None,
                        "done": False, "short_ok": False}
                state, lead, short = "frag", [], False
            j = i + 1  # A5: a redirection's target is the next word, never one past a line break
            tg = toks[j] if j < n and toks[j]["t"] == "w" else None
            frag["redirs"].append((tok, tg))
            frag["end"] = (tg or tok)["e"]
            i = j + 1 if tg is not None else i + 1
            continue
        if state == "closed":
            return fail
        if frag is None:
            word = raw if t == "w" else None
            if rejoined and word in ("{", "}", "fi", "done", "esac", "case", "for", "select", "function", "foreach",
                                     "[["):
                return differs  # a joined line makes the word a reserved word: not read as one or the other
            lead_word = text[lead[-1]["s"]:lead[-1]["e"]] if lead else None
            opens = {"if": "if", "while": "loop", "until": "loop", "{": "{", "case": "case", "for": "loop",
                     "select": "loop"}.get(word)
            if op == "(":
                opens = "(" if not (i + 1 < n and toks[i + 1].get("op") == "(" and toks[i + 1]["s"] == tok["e"]) else None
            if opens is not None:
                for fn in live:
                    fn["open"] = len(gstack) if fn["open"] is None and fn["first"] is None and fn["end"] is None else \
                        fn["open"]
                gstack.append(opens)
                groups += {"(": ["subshell"], "{": ["group"]}.get(opens, [])
            if word in ("if", "then", "else", "elif", "do", "while", "until", "!", "time"):
                lead.append(tok)
                i += 1
                continue
            if word == "{" or op == "(" and opens == "(":
                lead = []
                i += 1
                continue
            if word in ("}", "fi", "done", "esac"):
                if not gstack or gstack[-1] != {"}": "{", "fi": "if", "done": "loop", "esac": "case"}[word]:
                    return fail
                gstack.pop()
                del groups[len(groups) - (word == "}"):]
                for fn in live:
                    fn["end"] = tok["e"] if fn["end"] is None and fn["open"] == len(gstack) else fn["end"]
                frag = {"words": [], "redirs": [], "fl": [], "arith": [], "causes": [], "start": tok["s"],
                        "end": tok["e"], "closing": True, "head": None, "done": False, "short_ok": False}
                state, lead = "closed", []
                i += 1
                continue
            if word == "case":
                if i + 2 >= n or toks[i + 1]["t"] != "w" or text[toks[i + 2]["s"]:toks[i + 2]["e"]] != "in":
                    return fail
                frag = {"words": [toks[i + 1]], "redirs": [], "fl": [], "arith": [], "causes": [], "start": tok["s"],
                        "end": toks[i + 2]["e"], "closing": False, "head": "case", "done": True, "short_ok": False}
                state, lead = "pat", []
                i += 3
                continue
            if word in ("for", "select"):
                nt = toks[i + 1] if i + 1 < n else None
                if nt is not None and nt.get("op") == "(":
                    lead = [tok]  # an arithmetic `for ((...))`: the `((` reading below takes it
                    i += 1
                    continue
                name = text[nt["s"]:nt["e"]] if nt is not None and nt["t"] == "w" else ""
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                    return differs
                frag = {"words": [nt], "redirs": [], "fl": [], "arith": [], "causes": [], "start": tok["s"],
                        "end": nt["e"], "closing": False, "head": word, "done": False, "short_ok": False}
                if not (re.fullmatch(r"[a-z_][a-z0-9_]*(?<!_functions)", name) and name not in SH_ZSH_SPECIAL):
                    frag["causes"].append("assign")  # the loop variable is an assignment
                j = i + 2
                after = toks[j] if j < n else None
                after_raw = text[after["s"]:after["e"]] if after is not None and after["t"] == "w" else None
                if after_raw == "in":
                    j += 1
                    while j < n and toks[j]["t"] == "w":
                        frag["words"].append(toks[j])
                        frag["end"] = toks[j]["e"]
                        j += 1
                    if j < n and toks[j]["t"] != "nl" and toks[j].get("op") != ";":
                        return differs
                elif after_raw == "do":
                    frag["done"] = True
                elif not (after is None or after["t"] == "nl" or after.get("op") == ";"):
                    return differs  # zsh's short forms (`for x (a b) cmd`) run in zsh only
                state, lead = ("cmd" if frag["done"] else "closed"), []
                i = j
                continue
            if word == "foreach":
                return differs
            if word == "function":
                if i + 1 >= n or toks[i + 1]["t"] != "w":
                    return fail
                fns.append({"start": tok["s"], "open": None, "end": None, "first": None})
                live.append(fns[-1])
                j = i + 2
                if j + 1 < n and toks[j].get("op") == "(" and toks[j + 1].get("op") == ")":
                    j += 2
                lead = []
                i = j
                continue
            if word == "[[":
                j, items = i + 1, []
                while j < n and not (toks[j]["t"] == "w" and text[toks[j]["s"]:toks[j]["e"]] == "]]"):
                    if toks[j]["t"] == "nl" or toks[j].get("op") in (";", "&", ";;", ";&", ";|", ";;&", "|&", "&|", "&!"):
                        return fail
                    items.append(toks[j])
                    j += 1
                if j >= n:
                    return fail
                frag = {"words": [x for x in items if x["t"] == "w"], "redirs": [], "fl": [], "arith": [], "causes": [],
                        "start": tok["s"], "end": toks[j]["e"], "closing": False, "head": "[[", "done": False,
                        "short_ok": lead_word in ("if", "elif", "while", "until")}
                for x, item in enumerate(items):
                    if item["t"] == "w" and text[item["s"]:item["e"]].startswith("-") and \
                            text[item["s"]:item["e"]] in SH_ARITH:
                        for nb in (items[x - 1] if x else None, items[x + 1] if x + 1 < len(items) else None):
                            frag["arith"].append(("expression", shell_word(text[nb["s"]:nb["e"]], home)["value"]
                                                  if nb is not None and nb["t"] == "w" else None))
                    if item["t"] == "op" and item["op"] == "(" and item["glued"]:
                        frag["fl"].append("glob-qualifier")
                state, lead = "closed", []
                i = j + 1
                continue
            if op == "(":
                j, d = i + 2, 0
                while j < n:
                    o = toks[j].get("op")
                    if o == ")" and not d:
                        if j + 1 < n and toks[j + 1].get("op") == ")" and toks[j + 1]["s"] == toks[j]["e"]:
                            break
                        return fail
                    d += {"(": 1, ")": -1}.get(o, 0)
                    j += 1
                if j >= n:
                    return fail
                frag = {"words": [x for x in toks[i + 2:j] if x["t"] == "w"], "redirs": [], "fl": [],
                        "arith": [("expression", text[toks[i + 1]["e"]:toks[j]["s"]])], "causes": [],
                        "start": tok["s"], "end": toks[j + 1]["e"], "closing": False, "head": "((", "done": False,
                        "short_ok": lead_word in ("if", "elif", "while", "until", "for", "select")}
                state, lead = "closed", []
                i = j + 2
                continue
            if t == "w" and not lead and i + 2 < n and toks[i + 1].get("op") == "(" and toks[i + 2].get("op") == ")":
                if any(q in raw for q in "'\"\\$`"):
                    return fail
                fns.append({"start": tok["s"], "open": None, "end": None, "first": None})
                live.append(fns[-1])
                i += 3
                continue
            frag = {"words": lead + [tok], "redirs": [], "fl": ["shell-differs"] if short else [], "arith": [],
                    "causes": [], "start": (lead or [tok])[0]["s"], "end": tok["e"], "closing": False, "head": None,
                    "done": False, "short_ok": False}
            state, lead, short = "frag", [], False
            i += 1
            continue
        if t == "w":
            frag["words"].append(tok)
            frag["end"] = tok["e"]
            if raw == "}":
                frag["fl"].append("shell-differs")  # zsh may close a group at a lone `}` here
            i += 1
            continue
        last = frag["words"][-1] if frag["words"] else None
        if len(frag["words"]) == 1 and not frag["redirs"] and i + 1 < n and toks[i + 1].get("op") == ")" and \
                not any(q in text[last["s"]:last["e"]] for q in "'\"\\$`"):
            fns.append({"start": frag["start"], "open": None, "end": None, "first": None})
            live.append(fns[-1])
            frag, state = None, "cmd"
            i += 2
            continue
        glued = tok["glued"] and last is not None
        k0, before = frag.get("before", (0, None))  # the first word that is no assignment or reserved word
        while before is None and k0 < len(frag["words"]) - 1:
            p = text[frag["words"][k0]["s"]:frag["words"][k0]["e"]]
            before = None if SH_ASSIGN.match(p) or p in ("if", "then", "else", "elif", "do", "while", "until", "!",
                                                         "time") else p
            k0 += 1
        frag["before"] = (k0, before)  # kept so a long run of array assignments is read once
        array = glued and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\+?=", text[last["s"]:last["e"]]) is not None and \
            before in (None, "declare", "typeset", "local", "export", "readonly")  # S19: an assignment's place only
        if not array:
            frag["fl"].append("glob-qualifier")  # S5: zsh reads a `(` not at a word start as a glob qualifier
        j, d = i + 1, 0
        while j < n and not (toks[j].get("op") == ")" and not d):
            d += {"(": 1, ")": -1}.get(toks[j].get("op"), 0)
            j += 1
        if j >= n:
            return fail
        merged = {"t": "w", "s": last["s"] if glued else tok["s"], "e": toks[j]["e"], "fl": [],
                  "regs": (last["regs"] if glued else []) + [r for x in toks[i:j] if x["t"] == "w" for r in x["regs"]]}
        merged["cut"] = "M" in scan["cls"][merged["s"]:merged["e"]]  # it spans a comment: read without it
        frag["words"][-1:] = [merged] if glued else [last, merged]
        frag["end"] = merged["e"]
        i = j + 1
    if gstack or state == "pat" or dangling or lead or any(fn["first"] is None for fn in fns):
        return fail
    for fn in fns:
        if fn["end"] is not None:
            fn["first"]["_fn"] = (fn["start"], fn["end"])
    return {"commands": out, "deep": deep, "unknown": None}


def shell_commands(command, home=None, depth=0):
    """The simple commands of a command text as bash and zsh read it. Returns `unknown` (None, or the reason the
    whole text cannot be followed; then `commands` is empty) and `commands` in text order, each command's inner
    commands right after it. A command has span, kind, depth, parent, sep, assigns, wrappers, command, args, chdir,
    words, unknown, rewired_by and redirects (the order's contract), and keywords, keyword (a `case`, `for`, `[[` or
    `((` head), causes and defines (the commands of the function body it starts); a command read again from a text
    handed to a shell also has text and text_span. Unknown is never an exception."""
    result = {"unknown": None, "commands": []}
    try:
        if not isinstance(command, str):
            result["unknown"] = "not-a-string"
        elif "\x00" in command:
            result["unknown"] = "nul"
        elif len(command) > 65536:  # ceiling: at this length nested `$(` took 1.2 s, `r<NL>` 0.8 s (R20); time to raise
            result["unknown"] = "too-long"
        elif not isinstance(depth, int) or isinstance(depth, bool) or not 0 <= depth <= MAX_DEPTH:
            result["unknown"] = "depth"
        if result["unknown"]:
            return result
        scan = shell_scan(command)
        if "unknown" in scan:
            result["unknown"] = scan["unknown"]
            return result
        regions = scan["regions"]
        differs, data_at = shell_compare(command, scan)
        if differs:  # S3: a text the old reader splits another way is not known
            result["unknown"] = differs
            return result
        heads = [(re.sub(r"[\"'\\]", "", command[t["s"]:min(t["e"], t["s"] + 300)].replace("\\\n", "")),  # S12
                  t["e"] - t["s"]) for r in regions if r["tokens"] for t in r["tokens"] if t["t"] == "w"]
        # each word's first 300 characters, quotes and joined lines dropped: a word that starts with the name HOME
        # (`HOME=`, `HOME[1]=`, `read HOME`, `for HOME`) or a `${HOME` that is no plain read may change HOME; IFS
        # the same way changes how bash splits `$HOME`, so it is read as HOME assigned (`~` too stays unknown)
        assigned = any(re.match(r"(?:HOME|IFS)(?![A-Za-z0-9_])", x) or (len(x) < 6 and size > 300)
                       for x, size in heads) or \
            re.search(r"\$\{HOME(?!\})", command.replace("\\\n", "")) is not None  # S17
        # anywhere in the joined text (quotes, arithmetic, inner texts): the name HOME before an assignment operator
        joined_text = command.replace("\\\n", "")
        assigned = assigned or re.search(r"(?<![A-Za-z0-9_])(?:HOME|IFS)(\[[^\]]*\])?\s*[-+*/%&|^:<>]*=(?![=~])",
                                         joined_text) is not None  # S42
        assigned = assigned or any(command[t["s"]:t["e"]] in ("eval", "source") or (command[t["s"]:t["e"]] == "." and (
            k == 0 or r["tokens"][k - 1]["t"] != "w")) for r in regions if r["tokens"]  # S43: text run by the shell
            for k, t in enumerate(r["tokens"]) if t["t"] == "w")
        word_home = False if assigned else home  # P1: once HOME is assigned anywhere, `~` and `$HOME` stay unknown
        lists, work = {}, [(0, depth, None)]
        while work:
            ctx, base, owner = work.pop()
            got = shell_grammar(command, scan, ctx, base, word_home, data_at)
            if got["unknown"] or (got["deep"] and owner is None):
                result["unknown"] = got["unknown"] or "depth"
                return result
            if got["deep"]:
                owner["unknown"].append("depth")
            lists[ctx] = got["commands"]
            for c in got["commands"]:
                c["_sub"] = []
                for r in c.pop("_inner"):
                    if regions[r]["escape"]:
                        c["unknown"].append("backtick-escape")  # the shell undoes the backslashes and reads again
                    elif c["depth"] + 1 > MAX_DEPTH:
                        c["unknown"].append("depth")
                    else:
                        c["_sub"].append(("list", r))
                        work.append((r, c["depth"] + 1, c))
        # arithmetic may assign any name through a value (HOME too): read the text once more with HOME not known
        # and so may a builtin outside the safe set (`[` and `test` assign no name) or a `${...:=}` whose name is built
        cs = [c for got in lists.values() for c in got]
        moved = any(("builtin" in c["causes"] and (c["command"] or {}).get("value") not in ("[", "test")) or  # S52
                    any("" in w.get("sets", ()) for w in c["words"] + [r["target"] for r in c["redirects"]] if w)
                    for c in cs)
        # a text with no `~`, no `HOME` and no backslash (no joined line, no escape that writes `~`) reads the same
        if word_home is not False and (moved or any("arith" in c["causes"] for c in cs)) and \
                re.search(r"[~\\]|HOME", command):  # S44
            return shell_commands(command, False, depth)
        for cs in list(lists.values()):
            for c in cs:
                proc = c.pop("_srcproc", None)
                if proc is not None:
                    fed = lists.get(proc, [])
                    if len(fed) == 1 and fed[0]["_echo"] is not None:
                        c["_texts"].append(("fed-shell", fed[0]["_echo"], fed[0]["span"]))
                    else:
                        c["unknown"].append("shell-fed")
                for kind, text, span in c.pop("_texts"):
                    inner = shell_commands(text, word_home, c["depth"] + 1) if c["depth"] < MAX_DEPTH else None
                    if inner is None or inner["unknown"]:
                        c["unknown"].append("depth" if inner is None else "shell-text")
                        continue
                    for x in inner["commands"]:
                        x.setdefault("text_span", x["span"])
                        x.setdefault("text", text)
                        x["span"] = span
                        x["kind"] = kind if x["parent"] is None and x["kind"] == "top" else x["kind"]
                    c["_sub"].append(("block", inner["commands"]))
        final, st = [], [("list", lists[0], 0, None)]
        while st:
            how, lst, k, owner = st.pop()
            if how == "block":
                start = len(final)
                for x in lst:
                    x["parent"] = owner if x["parent"] is None else x["parent"] + start
                    final.append(x)
                continue
            if k >= len(lst):
                continue
            c = lst[k]
            st.append(("list", lst, k + 1, owner))
            c["parent"], at = owner, len(final)
            final.append(c)  # B1: every command is listed, the inner ones too
            for how2, ref in reversed(c.pop("_sub")):
                st.append((how2, lists[ref] if how2 == "list" else ref, 0, at))
        for x, c in enumerate(final):
            fn = c.pop("_fn", None)
            if fn is not None:
                j = x + 1
                while j < len(final) and fn[0] <= final[j]["span"][0] < fn[1]:
                    j += 1
                c["defines"] = j - x
        active, later, listed = (), {}, []
        for x, c in enumerate(final):
            own = tuple(later.pop(x, ())) + tuple((x, rule) for rule in dict.fromkeys(c["causes"])
                                                  if rule in ("builtin", "assign"))
            reach = active + own if own else active
            # ceiling: past 256 causes the text is unknown (`rewired-limit`), so each command's list stays short;
            # raise it after timing `r<NL>` repeated up to the 65,536 ceiling
            if len(reach) > 256:  # S28
                return {"unknown": "rewired-limit", "commands": []}
            listed = listed if len(listed) == len(reach) else list(reach)  # a command with no new cause shares it
            c["unknown"] = [u for u in c["unknown"] if u != "rewired"] + (["rewired"] if reach else [])
            c["rewired_by"] = listed
            active = reach + ((x, "arith"),) if "arith" in c["causes"] else reach
            if c["defines"]:
                later.setdefault(x + c["defines"], []).append((x, "function"))
        for c in final:
            for key in ("_from", "_echo", "_texts", "_sub", "_inner", "_srcproc", "_fn"):
                c.pop(key, None)
        result["commands"] = final
    except Exception:  # R19: an input this reader trips on is unknown, never an exception
        return {"unknown": "reader-error", "commands": []}
    return result


# The write guards' use of the shared reading, after the old reading (REDIRECT, SEGMENT_BREAK, segment_writes), which
# still judges every call: what it reads exactly adds a refusal, and what it does not know is a write when the call's
# text without its data spells a path the guard accepts (the name rule).
WRITE_CLASSES = ("known-target", "known-inner", "uncertain-name", "text-unknown", "zsh-option")
WRITE_KINDS = ("write", "append", "readwrite")
# the command words the old reading may count as a write (segment_writes, find_writes, flag_values, GIT_WRITERS)
WRITE_CAPABLE = WRITE_COMMANDS | MOVE_COMMANDS | TARGET_COMMANDS | ATTR_COMMANDS | {
    "touch", "mkdir", "mkfifo", "mknod", "dd", "sed", "perl", "ruby", "find", "git", "tar", "unzip", "curl", "wget"}
SPELL_SPLIT = re.compile(r"[\s;&|<>()=]+")  # the pieces of the text without data that the name rule spells
# a word zsh reads otherwise with magic_equal_subst, brace_ccl or rc_quotes set: its value is not known
ZSH_OPTION_WORD = re.compile(r"=~|(?<![$@])\{[^}]*\}|''")  # not `${NAME}` or git's `@{u}`


def written_words(words, known):
    """The words of the shared reading as written, case kept, beside their lower case reading: the value where the
    reading knows one (`known`), else the word normalized without lower case (segment_writes `cased`)."""
    return [w["value"] if known and w["lower"] else normalized(w["raw"], lower=False) for w in words]


def shell_write_hit(reading, matches, folder, ancestors):
    """The class of the first write the shared reading `reading` finds to a path `matches` accepts, else an empty
    text. What it reads exactly comes first: `known-target` for a command of the text itself, `known-inner` for one
    inside a subshell, a group, a substitution or a text handed to a shell. A write redirection counts when its target
    is known, whatever its command; a command when it has no unknown reason and its command word and every argument
    are known. Each word is given as its value in lower case and as the old reading spells it (normalized), so a
    `~/.claude` spelling matches as before; a runner's command (`uv run`) is read again by command_position.
    The name rule then: `uncertain-name` for a command whose words, the unknown ones as written, are a write when it
    is uncertain (an unknown reason or command word, or a runner option before its command word) or has an unknown
    word; and, when `reading["cut"]` (the text without its data) has a piece (SPELL_SPLIT) `matches` accepts and so
    has `reading["plain"]` when given (the text with the data the shared reading names blanked out),
    `uncertain-name` for a write redirection with an unknown target or of an unknown form, an uncertain command
    (a read too) or a WRITE_CAPABLE command with an unknown word, `zsh-option` for one whose only odd words are
    ZSH_OPTION_WORD, and `text-unknown` for a text the reader does not follow. The text is spelled once per call. An
    error answers as a text not known, and an error there is `text-unknown` (never an empty text by error)."""
    cut = reading.get("cut") if isinstance(reading, dict) else None
    cut = cut if isinstance(cut, str) else ""
    plain = reading.get("plain") if isinstance(reading, dict) else None  # absent: the cut alone is spelled
    try:
        for c in reading["commands"]:
            klass = WRITE_CLASSES[0] if c["kind"] == "top" else WRITE_CLASSES[1]
            for r in c["redirects"]:
                if r["kind"] in WRITE_KINDS and not r["target_unknown"]:
                    t = r["target"]
                    if any(matches(collapse(s)) for s in {t["lower"] or normalized(t["raw"]), normalized(t["raw"])}):
                        return klass
            words = [c["command"]] + c["args"] if c["command"] else []
            if not words or c["unknown"] or any(w["value"] is None for w in words):
                continue
            known = [w["lower"] or normalized(w["raw"]) for w in words]
            spelled = [normalized(w["raw"]) for w in words]
            for spelling, cased in [(known, written_words(words, True))] if known == spelled else \
                    [(known, written_words(words, True)), (spelled, written_words(words, False))]:
                at = 0  # a runner (`uv run`) is taken off as segment_writes would, up to its three levels
                for _ in range(3):
                    if at >= len(spelling) or os.path.basename(spelling[at]) not in RUNNERS:
                        break
                    sub_word = RUNNERS[os.path.basename(spelling[at])]
                    at += 2 if sub_word and spelling[at + 1:at + 2] == [sub_word] else 1
                    while at < len(spelling) and spelling[at].startswith("-"):
                        at += 1
                # depth 3: segment_writes joins no word back into text (its eval, shell -c, runner arms need depth < 3)
                if spelling[at:] and segment_writes(spelling[at:], matches, folder, ancestors, 3, cased[at:]):
                    return klass
        need = WRITE_CLASSES[3] if reading["unknown"] else ""  # the class the spelling decides, the first found
        for c in reading["commands"]:
            klass = WRITE_CLASSES[0] if c["kind"] == "top" else WRITE_CLASSES[1]
            if any(r["kind"] == "unknown" or r["kind"] in WRITE_KINDS and (r["target_unknown"] or
                                                                            r["target"]["value"] is None)
                   for r in c["redirects"]):
                need = need or WRITE_CLASSES[2]
            cmd, args, unsure, runner = c["command"], c["args"], bool(c["unknown"]), False
            for level in range(4):  # a runner and its subcommand taken off, the rest read again, up to three runners
                name = os.path.basename(cmd["lower"]) if cmd and cmd["value"] is not None else None
                if name not in RUNNERS:
                    break
                rest = args[1:] if RUNNERS[name] and args[:1] and args[0]["lower"] == RUNNERS[name] else args
                if level == 3 or rest and (rest[0]["value"] is None or rest[0]["value"].startswith("-")):
                    unsure = True  # an option may take the next word as its value: the command word is not known
                    break
                again = command_position(rest)
                cmd, args, unsure, runner = again["command"], again["args"], unsure or bool(again["unknown"]), True
            if cmd is None:
                if unsure:  # no command word and a mark the reader left: the spelling decides
                    need = need or WRITE_CLASSES[2]
                continue
            words = [cmd] + args
            name = os.path.basename(cmd["lower"]) if cmd["value"] is not None else None
            unknown = any(w["value"] is None for w in words)
            odd = any(ZSH_OPTION_WORD.search(w["raw"]) for w in words)
            if not (unsure or unknown or odd or runner):
                continue  # read exactly above
            known = [w["lower"] or normalized(w["raw"]) for w in words]  # an unknown word keeps its place as written
            spelled = [normalized(w["raw"]) for w in words]
            if name is not None and any(segment_writes(s, matches, folder, ancestors, 3, c)
                                        for s, c in ([(known, written_words(words, True))] if known == spelled else
                                                     [(known, written_words(words, True)),
                                                      (spelled, written_words(words, False))])):
                return WRITE_CLASSES[2] if unsure or unknown or odd else klass
            if unsure or name is None:
                need = need or WRITE_CLASSES[2]
            elif name in WRITE_CAPABLE and (unknown or odd):
                need = need or (WRITE_CLASSES[2] if unknown else WRITE_CLASSES[4])
        if need and any(p and matches(collapse(p)) for p in SPELL_SPLIT.split(normalized(cut))) and (
                not isinstance(plain, str) or
                any(p and matches(collapse(p)) for p in SPELL_SPLIT.split(normalized(plain)))):
            return need  # spelled in both texts without data (each spelled at most once per call)
        return ""
    except Exception:  # an error answers as a text not known: by the spelling
        try:
            return WRITE_CLASSES[3] if any(p and matches(collapse(p)) for p in SPELL_SPLIT.split(normalized(cut))) \
                and (not isinstance(plain, str) or
                     any(p and matches(collapse(p)) for p in SPELL_SPLIT.split(normalized(plain)))) else ""
        except Exception:
            return WRITE_CLASSES[3]


# Where a command stands (order guardhole). The rules above take a word as it is spelled, so a relative name behind a
# `cd`, or in a call that runs in a guarded folder, named nothing. A command is asked once more when its folder is
# certain (certain_folders) and it is of a closed table (PLAIN_FORMS, plain_writes), or for its write redirections. What
# is not read for certain is not asked, and the answer above stays: a new option or program adds no refusal. When a
# program of the table refuses a harmless call, take it out of the table; do not read more of its options.
MOVE_WORDS = ("cd", "pushd", "popd", "chdir")
PIPES = ("|", "|&")
PACKERS = ("gzip", "gunzip", "bzip2", "bunzip2", "xz", "unxz")  # they replace the file they are given
# program -> the option letters that leave what it writes as it is; none that asks, keeps, lists or takes a value
PLAIN_FORMS = {"rm": "rRfvd", "mv": "fv", "trash": "vF", "tee": "ai", "touch": "acm", "uniq": "cdiu", "zip": "qmr",
               "sort": "bdfgnruVMhs", "cp": "RrapPfvLH", **dict.fromkeys(PACKERS, "fnNqv123456789")}


def certain_folders(cs, cwd):
    """The folder each command of the shared reading stands in for certain, else None: the call's folder, then each
    plain `cd` to one literal folder that is there and that nothing before it can keep from running. What is not read
    for certain ends it for the rest of the call: a compound, a function, `||`, `&`, any other folder change."""
    found, here = [None] * len(cs), os.path.normpath(cwd) if isinstance(cwd, str) and os.path.isdir(cwd) else None
    lead, skipped, piped = True, False, False  # only `cd` in this `&&` list so far; one that may be skipped; in a pipe
    for k, c in enumerate(cs):
        if c["parent"] is not None:  # a substitution or a shell's text: it moves no one else
            continue
        if here is None or c["kind"] != "top" or c["keywords"] or c["keyword"] or c["defines"] or c["unknown"] or \
                c["chdir"] or c["sep"] in ("||", "&"):
            break
        found[k], name = here, c["command"] and c["command"]["value"]
        if c["command"] and (name is None or os.path.basename(name) in MOVE_WORDS):
            word = c["args"][0]["value"] if len(c["args"]) == 1 else None
            full = os.path.join(here, word) if word and word[0] not in "-+" else ""
            if name != "cd" or c["wrappers"] or c["assigns"] or piped or c["sep"] in PIPES or not (
                    os.path.isdir(full) and os.path.isdir(os.path.normpath(full))) or \
                    word[0] not in "/." and os.environ.get("CDPATH"):  # it may lead elsewhere
                break
            here, skipped = os.path.normpath(full), skipped or not lead
        else:
            lead = False
        piped = c["sep"] in PIPES
        if c["sep"] in (";", "\n"):
            if skipped:
                break
            lead = True
    return found


def plain_writes(c):
    """What a command of PLAIN_FORMS writes over or takes away, as ([(word, how)], (sources, target, how) of a `cp` or
    `mv` or None). `how`: "file" a link of that name is followed, "name" it is not, "tree" nor is it and a folder over a
    guarded one counts; a copy has that of the files it leaves, "tree" for a `cp` of folders. ([], None) for any other
    command, one with an option that is not in the table, `-`, a word not known, or a `.` or `..` to remove."""
    name = os.path.basename((c["command"] or {}).get("value") or "").lower()
    args, out = [a["value"] for a in c["args"]], []
    if name not in PLAIN_FORMS or c["wrappers"]:
        return [], None
    if name == "sort":
        for i, a in enumerate(args[:args.index("--")] if "--" in args else args):
            if a == "-o" and args[i + 1:]:
                out, args = args[i + 1:i + 2], args[:i] + args[i + 2:]
                break
            if a is not None and a.startswith("--output="):
                out, args = [a[9:]], args[:i] + args[i + 1:]
                break
    ops, given, ended = [], "", False
    for a in args + out:
        if not a or not ended and a[0] == "-" and a != "--" and (a == "-" or a[1:].strip(PLAIN_FORMS[name])):
            return [], None
        if ended or a[0] != "-":
            ops.append(a)
        else:
            given += a
        ended = ended or a == "--"
    taken = ops if name in ("rm", "trash") else ops[:-1] if name == "mv" else \
        ops[1:] if name == "zip" and "m" in given else []
    if any(os.path.basename(o.rstrip("/")) in (".", "..") for o in taken) or name in ("mv", "cp") and len(ops) < 2:
        return [], None
    found = [(o, "tree") for o in taken]
    if name in ("mv", "cp"):
        return found, (ops[:-1], ops[-1], "name" if name == "mv" else "tree" if re.search("[rRa]", given) else "file")
    if name in ("sort", "uniq", "zip"):
        found += [(o, "file") for o in (out if name == "sort" else ops[1:2] if name == "uniq" else ops[:1])]
    elif name not in ("rm", "trash"):
        found += [(o, "name" if name in PACKERS else "file") for o in ops]
    return found, None


def standing_acts(reading, cwd, root):
    """What the commands of a call write that are read for certain, as paths in lower case, each as written and as its
    links lead, for standing_hit: `to`, those of them a folder over a guarded one counts for (`over`), and where a
    copied tree that is on the disk lands with its source (`lands`), at, in or over the claude folder or the state
    folder of the records alone."""
    acts, claude = [], os.path.realpath(claude_dir(root)).lower()
    # each asks git, so a copy alone makes them, once for the call
    state = functools.lru_cache(None)(lambda: ledger_folder(cwd, root))
    records = functools.lru_cache(None)(lambda: ledger_ancestors(cwd, root))
    for c, folder in zip(reading["commands"], certain_folders(reading["commands"], cwd)):
        if folder is None:
            continue
        found, copied = plain_writes(c)
        found = found + [(r["target"]["value"], "file") for r in c["redirects"]
                         if r["kind"] in WRITE_KINDS and r["target"] and r["target"]["value"]]
        act = {"to": set(), "over": set(), "lands": []}
        sources, target, kind = copied or ((), "", "")
        there = os.path.isdir(os.path.join(folder, target))
        # a file lands in a folder that is there by its own name; that is asked in the claude folder and the state folder
        # alone, for a guard that looks at the name only would refuse a copy kept anywhere else. Elsewhere the folder
        # itself is asked
        real = os.path.realpath(os.path.join(folder, target)).lower()
        named = there and (under(real, claude) or bool(copied) and kind != "tree" and state()(real))
        for word in sources if kind != "tree" else ():
            if not os.path.isdir(os.path.join(folder, word)) and (there or len(sources) == 1):
                found.append((os.path.join(target, os.path.basename(word)), kind) if named else
                             (target, "file" if there else kind))
        for word, how in found:
            full = os.path.join(folder, word)
            head, last = os.path.split(full.rstrip("/"))
            led = os.path.realpath(full) if how == "file" else os.path.join(os.path.realpath(head), last)
            act["over" if how == "tree" else "to"] |= {os.path.normpath(full).lower(), led.lower()}
        for word in sources if kind == "tree" and there else ():
            source, last = os.path.join(folder, word), os.path.basename(word)
            if last and not os.path.isdir(source) and state()(real):  # a file: by its name, as above
                act["to"].add(os.path.join(real, last.lower()))
            # `last` is empty behind a closing `/`, which BSD and GNU cp read two ways
            if last in ("", "..") or os.path.islink(source) or not os.path.isdir(source):
                continue
            land = os.path.realpath(os.path.join(folder, target, "" if last == "." else last)).lower()
            act["lands"] += [(land, source)] if under(land, claude) or under(claude, land) or \
                land in records() else []
        if any(act.values()):
            acts.append(act)
    return acts


def standing_hit(acts, matches, ancestors):
    """True when a write of `acts` (standing_acts) goes to a path the guard accepts. A copied tree that lands over a
    guarded place is judged by the names its source has on the disk."""
    def lands(land, source):
        if matches(land):
            return True
        if land not in ancestors or os.path.islink(source) or not os.path.isdir(source):
            return False
        try:
            return any(lands(land.rstrip("/") + "/" + n.lower(), os.path.join(source, n)) for n in os.listdir(source))
        except OSError:  # a folder that cannot be read is not copied either
            return False
    return any(any(matches(p) for p in act["to"] | act["over"]) or any(p in ancestors for p in act["over"]) or
               any(lands(*x) for x in act["lands"]) for act in acts)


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


CLOSED_REASON = ("[devenv] Denied: engine name in a subagent command outside the allowed forms. An engine "
                 "script, the order seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file "
                 "(-verdict) counts where a subagent command runs it, writes it or hands it to a program that is no "
                 "read. What passes is a read (cat, head, tail, grep, rg, sed -n, wc, ls, jq, find, "
                 "git diff/log/show/status), a test run (python -m unittest; before the script, python takes only -I, "
                 "-B, -u and `uv run` only --no-project, --frozen, --directory, --python or -p with a version; a "
                 "`nice` or `timeout <number>` prefix is allowed), an engine read (dispatch order --dry-run, "
                 "dispatch audit, review status, lanes table/check), an `echo` and a review lane's verdict heredoc. "
                 "Beside such a name, a word built at run time (`$`, backtick) passes in an `echo` and in a read that "
                 "no option can turn into a write (cat, grep, wc), and a heredoc or an `echo` may save a text that "
                 "holds the name only when every other command is a read (git is none there). Read a test run's end "
                 "state from the runner's summary line (with `; echo $?` added, the shell's end state is echo's). Say "
                 "in your return what should be run.")
ORDER_KEY = "devenv-requires-order-line"  # hook_agent.ORDER_KEY: the definition key of the implementation tiers
VERDICT_FILE = re.compile(r".+-verdict(?:\.r\d+)?\.md")  # the names review_rounds.key_of reads
VERDICT_REASON = ("[devenv] Denied: an implementation tier (its definition sets `devenv-requires-order-line`) does not "
                  "write a verdict file (`<key>-verdict.md`, `.r<N>.md`) in a records area: a verdict is written by the "
                  "review lane the main session called for it. Put what you found in your return.")
SUBAGENT_UNJUDGED_REASON = ("[devenv] Denied: this subagent call could not be judged ({}), so it does not go ahead. "
                            "Report the command in your return; a defect of the guard is not a reason to work around "
                            "it.")
SUBAGENT_BACKGROUND_REASON = ("[devenv] Denied: a subagent may not start a Bash command with `run_in_background`. A "
                              "lane that ends its turn while its own background command runs is not woken when that "
                              "command ends, so the work stops. Run the same command in the foreground and wait for it "
                              "to end; if one call does not finish it, split the run so that each call ends inside "
                              "the tool's timeout; a call that outruns its timeout is moved to the background and "
                              "stalls the same way. A process that must stay up while you work is started by the shell "
                              "inside a foreground command and ended before you return.")
TIME_LIMIT = 5.0  # seconds of processor time for the judgement of one subagent call; POSIX only (SIGPROF)
WALL_LIMIT = 30.0  # seconds on the clock for the same, for a judgement that waits (a git that hangs); SIGALRM
# The names that close a subagent command (main decision 16): the engine scripts, the seal folder, a verdict file.
ENGINE_SCRIPTS = ("devenv_engine.py", "dispatch_check.py", "review_rounds.py", "lane_ledger.py", "records.py",
                  "evidence_seal.py", "publish_check.py", "test_runner.py")
CLOSED_NAMES = ("devenv_engine", "dispatch_check", "review_rounds", "lane_ledger", "records.py", "evidence_seal",
                "publish_check", "test_runner", SEAL_NAME, "-verdict")
VERDICT_DELIM = "DEVENV_VERDICT_EOF"
VERDICT_HEAD = re.compile(r"cat[ \t]+>[ \t]*([^\s;&|<>()$`'\"*?\[{\\]+)[ \t]+<<[ \t]*'" + VERDICT_DELIM + "'")
GIT_READS = {"diff", "log", "show", "status", "blame", "grep", "ls-files", "rev-parse"}
FIND_WRITES = {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"}
PY_PROGRAM = re.compile(r"^(?:python[0-9.]*|devenv-py\S*)$")
# The closed option tables of the closed allow list (memo optable D1): python's options before the script word (no
# value; `-c`, `-m` and `-` end the options), and those of `uv run` before the `python` word
PY_FLAGS = "IBu"
UV_FLAGS = ("--no-project", "--frozen")
UV_VALUED = ("--directory", "--python", "-p")  # fix pass 1 (order change 1): the options the repository uses
UV_VERSION = re.compile(r"[0-9]+(?:\.[0-9]+)*")  # the only value `--python` and `-p` take
TIMEOUT_SECONDS = re.compile(r"[0-9]+(?:\.[0-9]+)?")  # the `timeout` prefix taken off (memo optable D2)
JSON_TOOL_FLAGS = {"-h", "--help", "--sort-keys", "--no-ensure-ascii", "--json-lines", "--tab", "--no-indent",
                   "--compact"}  # json.tool's options with no value (`--indent` takes one)
VALUE_OPTIONS = {"--home", "--py", "--timeout", "--root", "--jobs", "--key", "--base", "--email", "--forbidden",
                 "--since", "--tree", "--paths", "--raise"}
ENGINE_READS = {"dispatch": None, "review": {"status"}, "lanes": {"table", "check", "watch"}, "doctor": None,
                "paths": None, "publish-check": None}


class OutOfTime(BaseException):
    """SIGPROF past TIME_LIMIT (no words) or SIGALRM past WALL_LIMIT (its words name that limit). A BaseException, so no
    `except Exception` inside a judgement takes it for a failed judgement and goes on."""


def state_rel(cwd, root):
    """`<improve_root>/state` (lower case) for the repository at `cwd` (user layer and the main worktree's project
    layer), or from the user layer alone outside a repository."""
    rules = load_sibling("rules_layer")
    project = tracked = None
    if isinstance(cwd, str) and os.path.isdir(cwd):
        top, main_tree = rules.git_layers(Path(cwd))
        if top is not None:
            project, _ = rules.project_file(main_tree or top)
            tracked = rules.tracked_file(top, main_tree)
    values, _ = rules.paths([user_layer(root), project], tracked=tracked)
    return values["improve_root"][0].strip("/").lower() + "/state"


def verdict_split(command):
    """(the verdict heredoc a command starts with, the text after its end line), None when it starts with none: a first
    line `cat > <path> <<'DEVENV_VERDICT_EOF'`, the body, then a line `DEVENV_VERDICT_EOF`, where <path> is a plain
    word whose file name holds `-verdict` and ends in `.md`."""
    lines = command.split("\n") if isinstance(command, str) else [""]
    m = VERDICT_HEAD.fullmatch(lines[0].strip())
    name = os.path.basename(m.group(1)).lower() if m else ""
    if "-verdict" not in name or not name.endswith(".md") or VERDICT_DELIM not in lines[1:]:
        return None
    end = lines.index(VERDICT_DELIM, 1) + 1
    return "\n".join(lines[:end]), "\n".join(lines[end:])


def type_fields(kind, data, root):
    """The frontmatter of the definitions the type name `kind` names: the one it resolves to (agent_def),
    the one the baseline placed under ~/.claude/agents/ and the bundle's copy, those that exist. A definition that
    cannot be read raises, and the subagent call is refused (judged)."""
    if not isinstance(kind, str) or not kind.strip():
        return []
    kind, ad, claude = kind.strip(), load_sibling("agent_def"), claude_dir(root)
    cwd = data.get("cwd")
    cwd = Path(cwd) if isinstance(cwd, str) and os.path.isdir(cwd) else Path.cwd()
    found, _ = ad.resolve(kind, ad.local_definitions(cwd.resolve(), claude), claude, {})
    paths = [Path(found["path"])] if found.get("found") and found.get("path") else []
    if re.fullmatch(r"[A-Za-z0-9_.-]+", kind):
        paths += [claude / "agents" / f"{kind}.md", SCRIPTS_DIR.parent / "baseline" / "files" / "agents" / f"{kind}.md"]
    return [ad.frontmatter(p) for p in paths if p.is_file()]


META_KIND_MAX = 252  # a longer meta type is no file name (255 bytes with .md): untyped, the same on every Python


def tier_fields(data, root):
    """The frontmatter of the definitions the subagent's type names (type_fields): its agent_type, and for a call with
    an agent_id whose agent_type finds none, the customAgentType of its meta file (agent_def.meta_type), since a
    teammate's agent_type is its lane name. No meta file, one that cannot be read, or a type over META_KIND_MAX
    characters (no file has that name, and Path.is_file raises for it on some Pythons) leaves the call untyped ([])."""
    fields = type_fields(data.get("agent_type"), data, root)
    agent = data.get("agent_id")
    if fields or not (isinstance(agent, str) and agent):
        return fields
    kind = load_sibling("agent_def").meta_type(data)
    if isinstance(kind, str) and len(kind.strip()) > META_KIND_MAX:
        return []
    return type_fields(kind, data, root)


def review_tier(data, root):
    """True when the subagent's type is a review tier: a definition of it denies Write (`disallowedTools`) and none
    sets ORDER_KEY."""
    fields = tier_fields(data, root)
    return bool(fields) and not any(f.get(ORDER_KEY) for f in fields) and any(
        "write" in re.split(r"[\s,]+", " ".join(f.get("disallowedTools") if isinstance(f.get("disallowedTools"), list)
                                               else [str(f.get("disallowedTools") or "")]).lower()) for f in fields)


def writes_verdict(tool_input, root, cwd):
    """True when a Write or Edit path is a verdict file (VERDICT_FILE, by the name of the path as written or of its
    real path) and the path as written or its real path is in a records area (in_records), or past its lookup cap.
    in_records follows links, so the folder that holds a link of the path as written is judged too. Each has a lookup
    cache of its own, so the real path is judged by its own repository and not by one around it that another path
    brought in."""
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not path or "\x00" in path:
        return False
    real = os.path.realpath(path)
    if not any(VERDICT_FILE.fullmatch(os.path.basename(p)) for p in (path, real)):
        return False
    usable, written = isinstance(cwd, str) and os.path.isdir(cwd), Path(path)
    links = {str(p.parent) for p in (written, *written.parents) if os.path.islink(p)}
    return any(in_records(p, root, {"cwd": cwd if usable else p}) is not False for p in {path, real, *links})


VERDICT_MARK = "-verdict"  # the closed name of a verdict file, scoped to the records areas (order decision 0)
DEFAULT_RECORDS = (".claude/reports", ".improve")  # rules_layer.PATH_DEFAULTS records_root and improve_root
INTERPRETER_WORDS = {"node", "perl", "ruby", "awk", "gawk", "mawk", "nawk", "eval", "source"}
NULL_SINKS = ("/dev/null", "/dev/stdout", "/dev/stderr")
SHELL_WORD = re.compile(r"""(?:[^\s;&|()<>'"\\]|\\.|'[^']*'|"(?:[^"\\]|\\.)*")+""", re.S)
BASE_FLAGS = ("-C", "--directory", "--git-dir", "--work-tree", "--chdir")
MAX_BASES = 32  # folders a command may change into before its relative words count as named
MAX_LOOKUPS = 8  # repositories other than the call's that a command's verdict words may reach
LINK_WORDS, LINK_LENGTH = 64, 4096  # path words the link check resolves, and the longest one (order decision 4)
FOLD_STRINGS, FOLD_LENGTH = 5000, 10000  # folded strings kept per command, and the longest one
GUARDED_STRINGS = tuple(n for n in CLOSED_NAMES) + (LEDGER_NAME, ROUNDS_NAME, RUNNING_NAME, LANES_NAME, ARCHIVE_NAME)


def unquote(word):
    """A shell word with its quotes and backslashes taken off as bash reads them (no expansion)."""
    out, i, n = [], 0, len(word)
    while i < n:
        c = word[i]
        if c == "'":
            j = word.find("'", i + 1)
            j = n if j < 0 else j
            out.append(word[i + 1:j])
            i = j + 1
        elif c == '"':
            i += 1
            while i < n and word[i] != '"':
                if word[i] == "\\" and i + 1 < n and word[i + 1] in '"\\$`':
                    i += 1
                out.append(word[i])
                i += 1
            i += 1
        elif c == "\\" and i + 1 < n:
            out.append(word[i + 1])
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def repo_records(path, root, cache, key=key_path):
    """The records areas (spelled by `key`) of the repository holding `path`: records_root and improve_root from the user
    layer and the project layers of the main worktree and the toplevel, and the engine defaults (DEFAULT_RECORDS),
    under the main worktree and the toplevel. Empty outside a repository. None past MAX_LOOKUPS repositories."""
    here = Path(path)
    while not os.path.isdir(here) and here.parent != here:  # os.path.isdir: a name too long is no folder
        here = here.parent
    real = key(here)
    for top, areas in cache.get("repos", []):
        if under(real, top):
            return areas
    if len(cache.setdefault("repos", [])) >= MAX_LOOKUPS:
        return None
    rules = load_sibling("rules_layer")
    top, main_tree = rules.git_layers(here)
    if top is None:
        cache["repos"].append((real, []))
        return []
    rels = set(DEFAULT_RECORDS)
    for base in {top, main_tree or top}:
        project, _ = rules.project_file(base)
        values, _ = rules.paths([user_layer(root), project], tracked=rules.tracked_file(top, main_tree))
        rels |= {values["records_root"][0], values["improve_root"][0]}
    areas = sorted({key(base / rel.strip("/")) for base in (top, main_tree) if base is not None for rel in rels})
    cache["repos"].append((key(top), areas))
    if main_tree is not None:
        cache["repos"].append((key(main_tree), areas))
    return areas


def in_records(path, root, cache):
    """True (or None past the lookup cap) when a path is in a records area of its repository or of the call's, or
    passes through a folder named as an engine default (`.improve`, `.claude/reports`) anywhere."""
    plain = os.path.normpath(path)
    low = plain.lower().replace(os.sep, "/") + "/"
    if any("/" + rel + "/" in low for rel in DEFAULT_RECORDS):
        return True
    found = False
    for where in (path, cache["cwd"]):
        areas = repo_records(where, root, cache)
        if areas is None:
            return None
        real = key_path(path)
        found = found or any(under(real, a) or under(key_path(plain), a) for a in areas)
    return found


RECORDS_WIPE_REASON = ("[devenv] Denied: this removes or moves verdict files, or a folder that holds them or holds too "
                       "many files to check (evidence only the engine and a review lane write). Nothing was run. Next: "
                       "remove the files you made one by one by name, or leave them and say in your return what should "
                       "go; the main session or the user removes it.")
WIPE_LOOKS = 5000  # paths in an area one command's globs give and its search reads; past it the command is refused
WIPE_PLAIN = re.compile(r"[\w./@+,=-]*[*?][\w./@+,=*?-]*")  # an unquoted word with no other glob character


class Operand(str):
    """A word in lower case, as copy_operands takes it; `word` is what the shell reader gave for it."""


class WipeFound(Exception):
    """A verdict file, or more than WIPE_LOOKS paths, met on the way: the command is refused and nothing more is read."""


class AreaSearch:
    """What `rm` and `mv` take out of the records areas of one repository. A folder is told by its device and inode, not
    by its spelling. Only a folder in an area or over one is opened, and only when `sealed()` is true; the paths in an
    area a glob gives and the entries a search reads there share one budget and are counted as they come, each real path
    once, however often the command reaches it."""

    def __init__(self, areas, sealed):
        self.sealed, self.seen = sealed, set()
        self.ident = functools.lru_cache(None)(self.ident)
        there = {self.ident(a): a for a in areas if self.ident(a)}
        self.areas, self.above, self.near = set(there), {}, set()
        for area in there.values():
            ups = [str(p) for p in Path(area).parents]
            if not any(self.ident(p) in there for p in ups):  # an area inside another is searched with it
                self.near.update(Path(area).parts)
                for p in ups:
                    self.above.setdefault(self.ident(p), []).append(area)
        self.near.update(i for _, i in (*self.areas, *self.above))  # names and inodes on the way to an area

    def ident(self, path):
        try:
            found = os.stat(path)
        except (OSError, ValueError):
            return None
        return found.st_dev, found.st_ino

    def reach(self, real):
        """"in" for a real path at or in an area, "over" for a folder above one, else None."""
        at, where = real, "over" if self.ident(real) in self.above else None
        while self.ident(at) not in self.areas and os.path.dirname(at) != at:
            at = os.path.dirname(at)
        where = "in" if self.ident(at) in self.areas else where
        return where if where and self.sealed() else None

    def count(self, real):
        self.seen.add(real)
        if len(self.seen) > WIPE_LOOKS:
            raise WipeFound

    def entries(self, folder):
        try:
            with os.scandir(folder) as found:
                yield from found
        except OSError:
            return

    def matches(self, at, parts, end):
        """The paths a word of `*` and `?` gives under the folder `at`, one by one: `parts` its names, `end` its closing
        `/`. Of a folder over an area only the entries on the way to it are given."""
        plain = next((k for k, p in enumerate(parts) if "*" in p or "?" in p), len(parts))
        at, parts = os.path.join(at, *parts[:plain]), parts[plain:]
        if not parts:
            if os.path.lexists(at + end):
                yield at + end
            return
        part, rest = parts[0], parts[1:]
        where = self.reach(os.path.realpath(at))
        for entry in self.entries(at) if where else ():
            if entry.name[0] == "." != part[0] or not fnmatch.fnmatchcase(entry.name, part):
                continue
            if where == "over" and not (entry.name in self.near or entry.inode() in self.near or entry.is_symlink()):
                continue
            if not (rest or end) or entry.is_dir():
                yield from self.matches(entry.path, rest, end)

    def take(self, path, globbed):
        """Raises WipeFound when a verdict file goes with the path. A link named without a closing `/` is only a link,
        and none is followed on the way down."""
        if os.path.islink(path):
            return
        real = os.path.realpath(path)
        if real in self.seen:  # judged before, with all it holds
            return
        where = self.reach(real)
        if where and globbed:
            self.count(real)
        if where == "in" and VERDICT_FILE.fullmatch(os.path.basename(real)) and os.path.isfile(real):
            raise WipeFound
        work = [real] if where == "in" else list(self.above[self.ident(real)]) if where else []
        while work:
            for entry in self.entries(work.pop()):
                if entry.path in self.seen:
                    continue
                self.count(entry.path)
                if entry.is_dir(follow_symlinks=False):
                    work.append(entry.path)
                elif VERDICT_FILE.fullmatch(entry.name) and not os.path.isdir(entry.path):
                    raise WipeFound


def led_folders(c, cwd):
    """The folders the first command `c` of a text leads to when it is a bare outer `cd` to one literal word, else none.
    A `..` in the word gives two: the path folded as written, and the one its links lead to. A `cd` to a folder that is
    not there fails and leaves the shell in `cwd` (what follows its `&&` does not run, so refusing it loses nothing)."""
    word = c["args"][0] if len(c["args"]) == 1 else {}
    if (c["command"] or {}).get("value") != "cd" or c["kind"] != "top" or c["sep"] not in ("&&", "||", ";", "\n") or \
            c["wrappers"] or c["assigns"] or c["keywords"] or not word.get("value") or word["value"][0] in "-+" or \
            re.search(r"[~$]", word["raw"]):
        return []
    full = os.path.join(cwd, word["value"])
    steps = [m.start() for m in re.finditer(r"/\.\.(?=/|$)", full)] + [len(full)]
    there = [full] if os.path.isdir(full) else []
    if all(os.path.isdir(os.path.normpath(full[:n])) for n in steps):
        there.append(os.path.normpath(full))
    return list(dict.fromkeys(os.path.realpath(p) for p in there or [cwd]))


def wipe_unsure():
    """Whether records_wipe refuses an `rm` or `mv` it does not read for certain. Every such form is asked here and
    nowhere else, so this one line decides: False lets it pass, True refuses it in the scope of the closed list."""
    return False


def records_wipe(command, data, root):
    """True when an `rm` or `mv` (or a `trash` of the closed table) of the command takes away a verdict file
    (VERDICT_FILE) in a records area of the repository of the call's folder (repo_records), in the scope of the closed list (seal_scope): the file itself, a
    folder that holds it, or a folder over the area (order recdel). What reaches no area is not opened (AreaSearch).
    It judges the forms it reads for certain:
    - a word: a literal one, or an unquoted one whose only glob characters are `*` and `?` (WIPE_PLAIN; `**` as `*`).
      Of an `mv` with several words the last is the target, unless an option names it.
    - its folder: an absolute path has none. A relative one is read from the call's folder before the first folder
      change of the text, and from led_folders between a leading `cd` and the second change. A folder change is a `cd`,
      `pushd`, `popd`, `chdir` or `env -C` wherever it is written; a function body is read where it stands. The one
      folder a command of the closed table stands in for certain is added (certain_folders, plain_writes).
    Any other word or folder, and a text shell_commands does not know, goes to wipe_unsure."""
    cwd = data.get("cwd")
    if not (isinstance(cwd, str) and os.path.isdir(cwd)) or not re.search("rm|mv|trash", normalized(command)):
        return False
    sealed = functools.lru_cache(None)(lambda: seal_scope(command, cwd, root))
    search = AreaSearch(repo_records(cwd, root, {}, os.path.realpath) or [], sealed)
    if not search.areas:
        return False
    reading = shell_commands(command)
    if reading["unknown"]:
        return re.search(r"\b(?:rm|mv)\b", command) is not None and wipe_unsure() and sealed()
    commands = reading["commands"]
    programs = [os.path.basename((c["command"] or {}).get("value") or "").lower() for c in commands]
    moves = [k for k, c in enumerate(commands) if c["chdir"] or programs[k] in ("cd", "pushd", "popd", "chdir")]
    first, second = (moves + [len(commands)] * 2)[:2]
    led = led_folders(commands[0], cwd) if moves[:1] == [0] else []
    # the folder a command of the closed table stands in for certain, beside these (order guardhole)
    stands = [folder if plain_writes(c)[0] else None for c, folder in zip(commands, certain_folders(commands, cwd))]
    try:
        for k, (c, program) in enumerate(zip(commands, programs)):
            if program not in ("rm", "mv") and not (program == "trash" and stands[k]):
                continue
            cased = [a["value"] or a["raw"] for a in c["args"]]
            args = [Operand(w.lower()) for w in cased]
            for arg, word in zip(args, c["args"]):
                arg.word = word
            dirs, operands = copy_operands(program, args, cased)
            for o in operands if dirs or program != "mv" else operands[:-1] or operands:
                value, raw = o.word["value"], o.word["raw"]
                if value == "":  # an empty word names no folder
                    continue
                text = raw if value is None else value
                folders = [os.sep] if os.path.isabs(text) else [cwd] if k < first else led if k < second else []
                read = WIPE_PLAIN.fullmatch(raw) if value is None else not re.search(r"[~$]", raw)
                if (not (read and folders) or value is None and "**/" in raw) and wipe_unsure() and sealed():
                    return True
                if stands[k] and not os.path.isabs(text) and stands[k] not in folders:
                    folders = folders + [stands[k]]
                for folder in folders if read else ():
                    if value is not None:
                        search.take(os.path.join(folder, text), False)
                        continue
                    for path in search.matches(folder, [p for p in text.split("/") if p], "/" * text.endswith("/")):
                        search.take(path, True)
    except WipeFound:
        return True
    return False


def python_code(command):
    """The python code a command hands an interpreter: `-c` arguments of a python word (also after `uv run`),
    heredoc bodies and here-string words when a python word stands in the command. At most 200 000 characters."""
    if not any(PY_PROGRAM.match(os.path.basename(w)) for w in WORD_BREAK.split(normalized(command)) if w):
        return []
    found = []
    parsed = parse(command)
    if parsed is not None:
        found += [command[start:stop] for _, start, stop in parsed["bodies"]]
        found += [unquote(command[op[2][0]:op[2][1]]) for op in parsed["ops"] if op[0] == "hs"]
        spans = [command[a:b] for a, b, _ in segments(parsed["skel"])]
    else:
        spans = SEGMENT_BREAK.split(command)
    for span in spans:
        try:
            words = shlex.split(span)
        except ValueError:
            continue
        for k, w in enumerate(words):
            if PY_PROGRAM.match(os.path.basename(w)):
                j = k + 1
                while j < len(words) and words[j].startswith("-") and words[j] != "-":
                    if re.fullmatch(r"-[A-Za-z]*c", words[j]) and j + 1 < len(words):
                        found.append(words[j + 1])
                        break
                    if words[j].startswith("-c") and len(words[j]) > 2:
                        found.append(words[j][2:])
                        break
                    j += 1
    out, size = [], 0
    for code in found:
        size += len(code)
        if size > 200000:
            break
        out.append(code)
    return out


PATH_CALLS = {"Path", "PurePath", "PosixPath", "PurePosixPath", "WindowsPath", "PureWindowsPath"}


def fold(node, env, depth=0):
    """The string a python expression makes from constants alone, or None: a string constant, a name bound to one,
    `+`, adjacent literals, an f-string of foldable parts, `sep.join([...])`, `os.path.join(...)`, `Path(...)`,
    `/` between them, `'%s' % (...)`, `'{}'.format(...)` and `str(...)`. No width or format spec is folded."""
    if depth > 40:
        return None
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.Name):
        return env.get(node.id)
    if isinstance(node, ast.JoinedStr):
        parts = []
        for v in node.values:
            if isinstance(v, ast.FormattedValue):
                if v.format_spec is not None:
                    return None
                v = v.value
            s = fold(v, env, depth + 1)
            if s is None:
                return None
            parts.append(s)
        return "".join(parts)
    result = None
    if isinstance(node, ast.BinOp):
        left, right = fold(node.left, env, depth + 1), None
        if isinstance(node.op, ast.Mod) and left is not None and not re.search(r"%[-+ #0]*[\d*]", left):
            items = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
            values = [fold(e, env, depth + 1) for e in items]
            if all(v is not None for v in values):
                try:
                    result = left % tuple(values)
                except (TypeError, ValueError):
                    return None
        else:
            right = fold(node.right, env, depth + 1)
            if left is None or right is None:
                return None
            if isinstance(node.op, ast.Add):
                result = left + right
            elif isinstance(node.op, ast.Div):
                result = left.rstrip("/") + "/" + right
    elif isinstance(node, ast.Call) and not node.keywords:
        func, args = node.func, [fold(a, env, depth + 1) for a in node.args]
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
        if any(a is None for a in args):
            return None
        owner = fold(func.value, env, depth + 1) if isinstance(func, ast.Attribute) else None
        if name == "join" and owner is not None and len(node.args) == 1 and isinstance(
                node.args[0], (ast.List, ast.Tuple)):
            items = [fold(e, env, depth + 1) for e in node.args[0].elts]
            result = owner.join(items) if all(i is not None for i in items) else None
        elif name == "join" and owner is None and args:
            result = "/".join(args)
        elif name == "format" and owner is not None:
            import string
            try:
                if any(spec or conv for _, _, spec, conv in string.Formatter().parse(owner)):
                    return None
                result = owner.format(*args)
            except (AttributeError, IndexError, KeyError, TypeError, ValueError):  # a field may read what no text has
                return None
        elif name in PATH_CALLS and args:
            result = "/".join(args)
        elif name == "joinpath" and isinstance(func, ast.Attribute):
            base = fold(func.value, env, depth + 1)
            result = "/".join([base] + args) if base is not None else None
        elif name == "str" and len(args) == 1:
            result = args[0]
    return result if result is None or len(result) <= FOLD_LENGTH else None


def folded_strings(command):
    """Every string fold makes from the python code of a command (python_code); code that does not parse adds
    nothing (judged as before)."""
    out = []
    for code in python_code(command):
        try:
            with warnings.catch_warnings():  # text that is no python may hold what python warns of
                warnings.simplefilter("ignore")
                tree = ast.parse(code)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            continue
        env = {}
        for _ in range(2):  # a name bound after its use in the text, as `b = a + 'x'` before `a = ...` in a loop
            for node in ast.walk(tree):
                target = node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1 else \
                    node.target if isinstance(node, ast.AnnAssign) and node.value is not None else None
                if isinstance(target, ast.Name):
                    value = fold(node.value, env)
                    if value is not None:
                        env[target.id] = value
        for node in ast.walk(tree):
            if isinstance(node, ast.expr):
                value = fold(node, env)
                if value is not None:
                    out.append(value)
                    if len(out) >= FOLD_STRINGS:
                        return out
    return out


def link_named(command, cwd, root, extra=(), layout=None):
    """True when a path word of a subagent command (no `$` or backtick; `extra` adds folded strings) resolves, from
    the call's folder and through links, into a `<improve_root>/state` folder (of the call's repository, or one
    named so under any folder), or when a `ln` in the same command takes a source at, inside or above such a folder
    (the link it makes does not exist yet when this runs). More than LINK_WORDS path words, or one longer than
    LINK_LENGTH, count as named (order decision 4). `layout` holds state_rel, wipe_layout and key_path (each path looked
    up once: `/home` of macOS takes 0.1 s a lookup) where the caller asked."""
    if not (isinstance(cwd, str) and os.path.isdir(cwd)):
        return False
    rel, imps, resolve = layout or (state_rel(cwd, root), wipe_layout(cwd, root), key_path)
    states, rels = [os.path.join(imp, "state") for imp in imps], {rel, ".improve/state"}

    def guarded(path, above=False):
        real = resolve(path)
        if any(under(real, s) or (above and under(s, real)) for s in states):
            return True
        low = real.replace(os.sep, "/").lower() + "/"
        return any("/" + r + "/" in low for r in rels)

    text = command.replace("\\\r\n", "").replace("\\\n", "")
    parsed = parse(text)
    spans = [text[a:b] for a, b, _ in segments(parsed["skel"])] if parsed is not None else SEGMENT_BREAK.split(text)
    seen, count = set(), 0
    for span in spans:
        raws = SHELL_WORD.findall(span)
        words = [unquote(w) for w in raws]
        lead = [w for w in words if not (w in PREFIX_WORDS or re.match(r"^\w+=", w))]
        if lead and os.path.basename(lead[0]) == "ln":
            plain = [w for w in lead[1:] if not w.startswith("-") and "$" not in w and "`" not in w]
            sources = plain[:-1] if len(plain) >= 2 else plain
            target = wipe_resolve(plain[-1], cwd) if len(plain) >= 2 else cwd
            places = [cwd, target, os.path.dirname(target)]
            if any(guarded(wipe_resolve(s, p), above=True) for s in sources for p in places):
                return True
        for raw, word in zip(raws, words):
            if "$" in raw or "`" in raw or word.startswith("-") or not word or word in seen:
                continue
            seen.add(word)
            if len(word) > LINK_LENGTH:
                return True
            if "/" not in word and not word.startswith("~") and not os.path.islink(os.path.join(cwd, word)):
                continue
            count += 1
            if count > LINK_WORDS:
                return True
            if guarded(wipe_resolve(word, cwd)):
                return True
    roots = {resolve(p) for s in states for p in (s, os.path.dirname(s))}
    for s in extra:
        if s and len(s) <= LINK_LENGTH and resolve(wipe_resolve(s, cwd)) in roots:
            return True  # python code naming the improve root or its state folder itself (`os.rename('.improve', x)`)
        if "/" in s and len(s) <= LINK_LENGTH and s not in seen:
            seen.add(s)
            count += 1
            if count > LINK_WORDS * 2:
                return True
            if guarded(wipe_resolve(s, cwd)):
                return True
    return False


def named_place(command, cwd, root, writing=False, layout=None):
    """True when the command spells what the closed list guards: an engine script, the seal folder,
    `<improve_root>/state`, in its text as written or normalized; a verdict file name (`-verdict`) in a log path
    (`writing`; acting_places judges its scope in a command); a guarded name or path that its python code folds from
    constant pieces (folded_strings, TD-066); or a path that reaches the state folder through a link (link_named).
    `layout` is link_named's."""
    text, layout = uncommented(command), layout or (state_rel(cwd, root), wipe_layout(cwd, root), key_path)
    state = re.compile(r"(?:^|[^\w.-])" + re.escape(layout[0]) + r"(?![\w.-])")
    if any(any(n in v for n in CLOSED_NAMES if writing or n != VERDICT_MARK) or state.search(v)
           for v in (text.lower(), normalized(text))):
        return True
    folded = folded_strings(command)
    if any(n in s.lower() for s in folded for n in GUARDED_STRINGS) or any(state.search(s.lower()) for s in folded):
        return True
    return link_named(command, cwd, root, folded, layout)


def uncommented(command):
    """The command without the full-line `#` comments of its python heredoc bodies (a comment runs nothing)."""
    text = command
    parsed = parse(command)
    if parsed is not None:
        skel, segs = parsed["skel"], segments(parsed["skel"])
        cuts = []
        for op, start, stop in parsed["bodies"]:
            pos = parsed["ops"][op][1]
            first = skel[next(a for a, b, _ in segs if a <= pos < b):pos].split()[:2]
            if first and (PYTHON.fullmatch(first[0]) or first == ["uv", "run"]):
                cuts.append((start, stop))
        for start, stop in reversed(cuts):
            body = "\n".join(ln for ln in command[start:stop].split("\n") if not ln.lstrip().startswith("#"))
            text = text[:start] + body + text[stop:]
    return text


def built_names(command):
    """True when a glob word of the command fits an engine script or the seal folder, or an interpreter's script word
    is built at run time (`python3 "$E" review record`): it may name one without spelling it."""
    text = uncommented(command)
    words = [w for w in re.split(r"[\s;&|()<>'\"]+", text.lower()) if w]
    for i, word in enumerate(words):
        if any(c in word for c in "*?[") and any(fnmatch.fnmatch(n, os.path.basename(word))
                                                 for n in ENGINE_SCRIPTS + (SEAL_NAME,)):
            return True
        if PY_PROGRAM.match(os.path.basename(word)):
            j = i + 1
            while j < len(words) and words[j].startswith("-") and words[j] not in ("-m", "-c", "-"):
                j += 1
            if j < len(words) and re.search(r"[$`*?\[{]", words[j]):
                return True
    # memo optable D1, or'ed with the rule above: the script word after the values of -W, -X and
    # --check-hash-based-pycs, read in the case written; `-c`, `-m` and `-` leave no script word
    cased = [w for w in re.split(r"[\s;&|()<>'\"]+", text) if w]
    for i, word in enumerate(cased):
        if not PY_PROGRAM.match(os.path.basename(word.lower())):
            continue
        j = i + 1
        while j < len(cased) and cased[j].startswith("-") and cased[j] != "-":
            if cased[j].startswith("--"):
                j += 2 if cased[j] == "--check-hash-based-pycs" else 1
                continue
            letters = cased[j][1:]
            at = next((k for k, c in enumerate(letters) if c in "cmWX"), None)
            if at is not None and letters[at] in "cm":
                j = len(cased)
                break
            j += 2 if at == len(letters) - 1 else 1
        if j < len(cased) and re.search(r"[$`*?\[{]", cased[j]):
            return True
    return False


def closed_names(command, cwd, root, writing=False):
    """True when the command may name what the closed list guards: only such a call is read by acting_places."""
    return named_place(command, cwd, root, writing) or built_names(command)


def sensitive_target(word, cwd, root):
    """True for a log path that names a guarded place; a verdict name counts as written."""
    return closed_names(word, cwd, root, writing=True) or "$" in word or "`" in word


def engine_read(script, args):
    """True when the words after an engine script are a read: the entry with dispatch order --dry-run (no --reseal,
    no close), dispatch plan --dry-run (a `--dry-run` no option took as its value), dispatch audit, review status,
    lanes table/check/watch, doctor, paths or publish-check; dispatch_check with order --dry-run, plan --dry-run,
    plan --role (role_read), audit or help; review_rounds status; lane_ledger table/check/watch; test_runner with no
    `--log` into a guarded place (checked by the caller)."""
    words, free, i = [], [], 0
    while i < len(args):
        if args[i] in VALUE_OPTIONS:
            i += 2
            continue
        if not args[i].startswith("-"):
            words.append(args[i])
        else:
            free.append(args[i])  # a flag no option took as its value
        i += 1
    flags = [a for a in args if a.startswith("-")]
    if any(a.startswith("--reseal") or a in ("--judged", "--sorted", "--reason") for a in args):
        return False
    if script == "devenv_engine.py":
        if not words:
            return False
        cmd, rest = words[0], words[1:]
        if cmd not in ENGINE_READS:
            return False
        if cmd == "dispatch":
            return rest[:1] == ["audit"] or (rest[:1] == ["order"] and "--dry-run" in flags and "close" not in rest) \
                or (rest[:1] == ["plan"] and "--dry-run" in free) \
                or (not rest and bool({"--help", "-h"} & set(flags)))
        return ENGINE_READS[cmd] is None or bool(rest[:1] and rest[0] in ENGINE_READS[cmd])
    if script == "dispatch_check.py":
        return (words[:1] == ["order"] and "--dry-run" in flags and "close" not in words) or words[:1] == ["audit"] \
            or (words[:1] == ["plan"] and "--dry-run" in free) or role_read(args) \
            or (not words and bool({"--help", "-h"} & set(flags)))
    if script == "review_rounds.py":
        return words[:1] == ["status"]
    if script == "lane_ledger.py":
        return bool(words[:1]) and words[0] in ("table", "check", "watch")
    return script == "test_runner.py"


def option_reading(words, table):
    """The words after an interpreter word (`table` "python") or after `uv run` ("uv") read with the closed option
    table (memo optable D1): ("script", word, the words after it) at the first word no option takes; ("module", name,
    the words after it) for `-m` (`-m <name>`, `-m<name>`); ("code or stdin", None, []) for `-c`, `-`, an `m` after
    other letters of a bundle (no module: the narrower reading) or no script word; ("unknown option", option, []) for
    an option outside the table (a long one up to its `=`, the first such letter of a short bundle), a value option
    with no word after it and a `--python` or `-p` value that is no version. python takes no `=` form; uv takes
    `--opt value`, `--opt=value` and `-p<version>`. The uv table holds no option whose value is a folder uv writes
    into (fix pass 1: `--cache-dir` and the others the repository does not use are out)."""
    i = 0
    while i < len(words):
        w = words[i]
        if table == "uv":
            if w in UV_FLAGS:
                i += 1
                continue
            name, eq, value = w.partition("=")
            if eq and name.startswith("--"):
                if name not in UV_VALUED:
                    return ("unknown option", name, [])
                i += 1
            elif w in UV_VALUED:
                if i + 1 >= len(words):
                    return ("unknown option", w, [])
                name, value, i = w, words[i + 1], i + 2
            elif w.startswith("-p"):
                name, value, i = "-p", w[2:], i + 1
            elif w.startswith("-"):
                return ("unknown option", w if w.startswith("--") else w[:2], [])
            else:
                return ("script", w, words[i + 1:])
            if name in ("--python", "-p") and not UV_VERSION.fullmatch(value):
                return ("unknown option", name, [])
            continue
        if w == "--":
            return ("script", words[i + 1], words[i + 2:]) if i + 1 < len(words) else ("code or stdin", None, [])
        if w == "-":
            return ("code or stdin", None, [])
        if not w.startswith("-"):
            return ("script", w, words[i + 1:])
        if w.startswith("--"):
            return ("unknown option", w.partition("=")[0], [])
        for k, letter in enumerate(w[1:], 1):
            if letter in PY_FLAGS:
                continue
            if letter == "m" and k == 1 and (len(w) > 2 or i + 1 < len(words)):
                return ("module", w[2:], words[i + 1:]) if len(w) > 2 else ("module", words[i + 1], words[i + 2:])
            if letter in "cm":
                return ("code or stdin", None, [])
            return ("unknown option", "-" + letter, [])
        i += 1
    return ("code or stdin", None, [])


def json_tool_read(args):
    """True when `-m json.tool` gets at most one file operand, its input: a second one is the output file it writes
    (fix pass 1, order change 2). An option outside json.tool's own options may hide which word is an operand, so it
    refuses (the narrower reading)."""
    files, k, ended = 0, 0, False
    while k < len(args):
        a = args[k]
        if ended or a == "-" or not a.startswith("-"):
            files += 1
        elif a == "--":
            ended = True
        elif a == "--indent":
            k += 1
        elif not (a.startswith("--indent=") or a in JSON_TOOL_FLAGS):
            return False
        k += 1
    return files <= 1


def python_form(argv, cwd, root):
    """True for an interpreter call the closed list allows, its options read by option_reading: `-m unittest`,
    `-m py_compile`, `-m json.tool` with no output file (json_tool_read), a test file (`test_*.py`), or an engine
    script (or `-m` module) with a read (engine_read)."""
    kind, word, rest = option_reading(argv, "python")
    if kind == "module":
        if word == "json.tool":
            return json_tool_read(rest)
        if word in ("unittest", "py_compile"):
            return True
        script = word.rsplit(".", 1)[-1] + ".py"
        return script in ENGINE_SCRIPTS and engine_read(script, rest)
    if kind != "script":
        return False
    script = os.path.basename(word)
    if re.fullmatch(r"test_\w*\.py", script) and "/tests/" in "/" + word:
        return True
    if script == "test_runner.py":
        return not any(a.startswith("--log") and sensitive_target(a, cwd, root) for a in rest) and not any(
            rest[k] == "--log" and k + 1 < len(rest) and sensitive_target(rest[k + 1], cwd, root)
            for k in range(len(rest)))
    return script in ENGINE_SCRIPTS and engine_read(script, rest)


def unprefixed(argv):
    """`argv` with a bare `nice [-n N]` and a bare `timeout <number>` (ASCII digits, no suffix, no option) taken off
    its head, each once, in either order: both run the rest unchanged (memo optable D2)."""
    taken = set()
    while argv and argv[0] in ("nice", "timeout") and argv[0] not in taken:
        word = argv[0]
        if word == "nice":
            argv = argv[3:] if argv[1:2] == ["-n"] else argv[2:] if re.fullmatch(r"-n?-?\d+", "".join(argv[1:2])) \
                else argv[1:]
        elif TIMEOUT_SECONDS.fullmatch("".join(argv[1:2])):
            argv = argv[2:]
        else:
            break
        taken.add(word)
    return argv


def only_options(accepted, operands=None):
    """A check of READERS: every word is known, every option word up to `--` is one of `accepted` (a pattern), and at
    most `operands` other words stand in the call, none of them a glob. A `--` behind `-k` or `-t` is their value."""
    def check(args):
        end = args.index("--") if "--" in args else len(args)
        options = [a for a in args[:end] if a is None or a[:1] == "-" and a != "-"]
        if None in args or not all(re.fullmatch(accepted, a) for a in options) or \
                end < len(args) and re.fullmatch(r"-\w*[kt]", args[end - 1] if end else ""):
            return False
        rest = [a for a in args[:end] if a[:1] != "-" or a == "-"]
        rest += args[end + (not rest):]  # after an operand macOS reads `--` as one more
        return operands is None or len(rest) <= operands and not any(WIPE_GLOB.search(a) for a in rest)
    return check


# One step of a sed script that only edits the text it prints: addresses, then a command that writes no file and runs
# nothing. `w`, `W`, `e`, `r`, `y`, the text commands and any other flag of `s` match nothing, and neither does a
# bracket that holds the delimiter (the two seds end it apart).
SED_PLACE = r"(?:\d+(?:~\d+)?|\$|/(?:\\.|\[\^?\]?[^\]\n/]*\]|[^\\\n\[/])*/[IM]*)"
SED_STEP = re.compile(r"[\s;]*(?:" + SED_PLACE + r"(?:\s*,\s*(?:" + SED_PLACE + r"|[+~]\d+))?\s*)?(?:!\s*)?(?:\{|(?:"
                      r"[=dDgGhHnNpPx}]|[qQl](?:\s*\d+)?|[bt:](?:\s*\w+)?|s(?P<d>[^\w\s\\])"
                      r"(?:\\.|\[\^?\]?(?:(?!(?P=d))[^\]\n])*\]|(?!(?P=d))[^\\\n\[])*(?P=d)"
                      r"(?:\\.|(?!(?P=d))[^\\\n])*(?P=d)[gpIiMm0-9]*)\s*(?=[;\n}]|$))")


def sed_reads(args):
    """True when sed only prints: options of the list here up to `--`, and scripts made of SED_STEP alone. The first
    other word is a script unless a `-e` stands before it (macOS), the ones after it are files."""
    scripts, k = [], 0
    if None in args:
        return False
    while k < len(args):
        a = args[k]
        joined = re.fullmatch(r"-[nErsuz]*e(.*)", a, re.S)
        if joined:
            scripts.append(joined.group(1) or (args[k + 1] if k + 1 < len(args) else None))
            k += not joined.group(1)
        elif a.startswith("--expression="):
            scripts.append(a.split("=", 1)[1])
        elif a[:1] != "-" or a in ("-", "--"):
            scripts = scripts or args[k + (a == "--"):][:1]
            if a == "--":
                break
        elif not re.fullmatch(r"-[nErsuz]+|--(?:quiet|silent|regexp-extended|null-data|separate|unbuffered|posix)", a):
            return False
        k += 1
    for script in scripts:
        at = 0
        while script is None or script[at:].strip(" \t\n;"):
            step = SED_STEP.match(script, at) if script is not None else None
            if step is None:
                return False
            at = step.end()
    return True


def find_reads(args):
    """True when find only lists, or its `-exec` runs a reader; the `{}` of `{} +` is any number of files: two here."""
    if None in args:
        return False
    for k, a in enumerate(args):
        if a in FIND_WRITES:
            end = next((j for j in range(k + 1, len(args)) if args[j] == ";" or args[j - 1:j + 1] == ["{}", "+"]), None)
            if a not in ("-exec", "-execdir") or not end or not reads(args[k + 1:end] + ["{}"] * (args[end] == "+")):
                return False
    return True


def git_reads(args):
    """True for a command of GIT_READS, behind `--no-pager` and `-C` only, with no output file and no pager to run:
    `--output` and the `--open-files-in-pager` of `git grep` in any shortened spelling, `-O` in any bundle up to a
    letter that takes the rest of it as its value."""
    while args[:1] in (["--no-pager"], ["-C"]):
        args = args[2:] if args[0] == "-C" else args[1:]
    if not args or None in args or args[0] not in GIT_READS:
        return False
    return not any(a.startswith(("--output", "--op")) or a[:3] == "--o" and "--output".startswith(a.split("=")[0]) or
                   args[0] == "grep" and re.match(r"-[^\WefABCmO]*O", a) for a in args[1:])


# The readers of the closed list, the one table of them (order hookfalse, main decision 3): None for a program no
# option or operand of which writes a file or runs a program, else a check of its words (None for a word the shell
# builds at run time) that is true when the call only reads. A program that is not surely one of the two is left out
# (awk, perl, less, more, mkdir, tee, date): its words are judged as written.
READERS = dict.fromkeys(("cat", "head", "tail", "wc", "ls", "jq", "pwd", "cd", "pushd", "popd", "diff", "cmp", "stat",
                         "true", "false", ":", "grep", "egrep", "fgrep", "echo", "test", "[", "cut", "tr", "nl", "comm",
                         "paste", "basename", "dirname"))
READERS.update({
    "sed": sed_reads, "find": find_reads, "git": git_reads,
    "rg": lambda args: not any(a is None or re.match(r"--(?:pre(?!tty$)|hostname-bin)", a) for a in args),
    "sort": only_options(r"-[bcCdfghiMmnrRsuVz]*(?:[kt].*)?|--(?:numeric-sort|reverse|unique|check|stable|key=.*|"
                         r"field-separator=.*)"),
    "uniq": only_options(r"-[cdDiu]+|-[fsw]\d+|--(?:count|repeated|unique|ignore-case)", 1),
    "file": only_options(r"-[bhiIkLnNprsz0]+|--(?:brief|mime|mime-type|mime-encoding)"),
    "printf": lambda args: args[:1] != [None] and not "".join(args[:1]).startswith("-")})
SYSTEM_FOLDERS = ("", "/bin", "/usr/bin")
# Every kind redirect_form gives a redirection with `<`, and what it hands to the program: the file it names, the
# output of a program, a body in the call, or nothing new (what a descriptor holds counts where it was opened). A kind
# that is not here counts as a program's output.
INPUT_KINDS = {"read": "file", "readwrite": "file", "procsub": "output", "heredoc": "body", "herestring": "body",
               "dup": "", "close": ""}
EXPORTERS = {"export", "declare", "typeset", "local", "readonly"}
BINDERS = EXPORTERS | {"read", "unset"}  # shell words that bind a name: the name is judged (REBINDS), not the word
QUIET_WORDS = BINDERS | {"exit", "return", "break", "continue", "wait", "shift", "type", "which"}
# The names whose assignment changes what a later command runs, reads or writes (main decision 5), beside
# SH_ZSH_SPECIAL, a subscript, a function and an alias; the empty name is one built at run time.
REBINDS = re.compile(r"(?:CD|F)?PATH|HOME|IFS|(?:BASH_)?ENV|ZDOTDIR|(?:PYTHON|LD_|DYLD_|GIT_)\w*|RIPGREP_CONFIG_PATH|"
                     r"(?:READ)?NULLCMD|PS4|SHELLOPTS|BASHOPTS|")
EVIDENCE_NAMES = (SEAL_NAME, LEDGER_NAME, ROUNDS_NAME, RUNNING_NAME, LANES_NAME, ARCHIVE_NAME)
ENGINE_NAMES = re.compile(r"(?:-m|\bimport)\s*(?:[\w.]*\.)?records(?![\w.])|from\s+records\s+import|(?<!test_)(?:" +
                          "|".join(re.escape(n) for n in CLOSED_NAMES if n not in (SEAL_NAME, VERDICT_MARK)) + ")")
AWKS = {"awk", "gawk", "mawk", "nawk"}
# Programs whose words, standard input or named files are run as code or as a command (python is read apart).
RUNS_WORDS = (SHELL_WORDS | INTERPRETER_WORDS | set(RUNNERS) | {
    ".", "xargs", "pypy", "pypy3", "nodejs", "bun", "deno", "php", "lua", "osascript", "tclsh", "expect", "make", "ssh",
    "parallel", "script", "caffeinate", "stdbuf", "setsid", "gtimeout", "flock", "watch", "arch"}) - AWKS
# zsh evaluates a subscript, `$?[PATH=0]` too: only a number, `@` or `*` in one binds nothing and runs nothing; bash
# runs the commands in the value of `${x@P}`
SUBSCRIPT = re.compile(r"\$\{?[\w?#@*!$-]+\[(?![\d@*]+\])|\$\{[^{}]*@P\}")
SCRIPT_WORD = re.compile(r"python[\w.]*[\"']?(?:\s+-\S+)*\s+[\"']?([^\s\"']+)")  # in a text: what an interpreter runs


def reads(argv):
    """True when a simple command (its words, None for one built at run time) is one of READERS, by its bare name or
    from a system folder, in a form that only reads."""
    if not argv or argv[0] is None or os.path.dirname(argv[0]) not in SYSTEM_FOLDERS:
        return False
    check = READERS.get(os.path.basename(argv[0]), False)
    return check is None or check is not False and check(argv[1:])


def through_gxargs(c):
    """The command `c` with a `gxargs` in it read as `xargs` is, so that the program behind it is the command. For the
    closed list alone: the shared reading keeps `gxargs` a program. GNU takes the value of the long options below joined
    only, so the word after one is the program and not its value: the form is not known then."""
    for _ in range(MAX_DEPTH):  # a `gxargs` deeper than that, or of another folder, stays the program, which is refused
        folder, name = os.path.split((c["command"] or {}).get("value") or "")
        if name != "gxargs" or folder not in SYSTEM_FOLDERS:
            break
        got = command_position([dict(c["command"], value="xargs", raw="xargs")] + c["args"], depth=c["depth"])
        c = dict(c, command=got["command"], args=got["args"], chdir=got["chdir"] or c["chdir"],
                 **{key: c[key] + got[key] for key in ("assigns", "wrappers", "unknown", "causes")})
    if any(w["value"] in ("--replace", "--max-lines", "--eof") for w in c["wrappers"]):
        c = dict(c, unknown=c["unknown"] + ["wrapper-option"])
    return c


# An option before a closing `--` that surely does not take it as its value
NO_VALUE = re.compile(r"--[\w-]+=.*|-n?\d+|-[psu]|--(?:oneline|stat|shortstat|numstat|name-only|name-status|cached|"
                      r"staged|no-color|patch|no-patch|follow|graph)", re.S)
ANY_FILE = "\0"  # a file name `xargs` adds: no option, script or glob a check of READERS knows


def xargs_adds(c, argv):
    """The words `xargs` adds to the command `argv` of `c`: none without it, else a word that may be an option (None),
    or two files when they stand after a `--` that ends the options (find has no such end)."""
    values = [w["value"] or "" for w in c["wrappers"]]
    at = next((i for i, v in enumerate(values) if v.endswith("xargs")), None)
    if at is None:
        return []
    before = argv[-2] if len(argv) > 1 and argv[-1] == "--" and os.path.basename(argv[0] or "") != "find" else None
    ended = before and (before[:1] != "-" or NO_VALUE.fullmatch(before)) and not any(
        re.match(r"-\w*[IJ]|--replace", v) for v in values[at:])  # these put the words where the command names them
    return [ANY_FILE] * 2 if ended else [None]


def known_writer(c, name, args):
    """True when a program that is no reader is known to write files or to run code, or may do so in this call (a
    redirection to a file, an output option, a form the shared reading marks): a verdict name in its own words counts
    in any folder then. `args` of git are its git_words."""
    return any(u != "rewired" for u in c["unknown"]) or any(
        r["kind"] in WRITE_KINDS and (r["target"] or {}).get("value") not in NULL_SINKS for r in c["redirects"]) or \
        PY_PROGRAM.match(name) is not None or name in RUNS_WORDS | AWKS | WRITE_CAPABLE - {"git"} or \
        any(re.match(r"--?o|of=", a) for a in args) or name == "git" and not {"-c", *GIT_WRITERS}.isdisjoint(args)


def literal_assigns(cs):
    """(name, value, index of its command) of each assignment by `=` to literal text in the shell that runs the call
    (no subshell, pipe or background)."""
    for k, c in enumerate(cs):
        if c["kind"] != "top" or "text" in c or c["parent"] is not None or c["wrappers"] or \
                c["sep"] in ("|", "|&", "&") or k and cs[k - 1]["sep"] in ("|", "|&"):
            continue
        name = c["command"]["value"] if c["command"] else None
        for w in c["assigns"] if c["command"] is None else c["args"] if name in ("export", "readonly") else ():
            m = re.fullmatch(r"([A-Za-z_]\w*)=([\w./:@%+,-]*)", w["value"] or "", re.A)
            if m:
                yield m.group(1), m.group(2), k


def literal_names(command, cs):
    """{name: (value, index of its command)} of the variables acting_places fills in (main decision 4): bound once, by
    `=` to literal text, in the shell that runs the call (no subshell, pipe or background), and standing nowhere else
    in the text than in a plain `$NAME` or `${NAME}`, so no loop, `read`, `+=`, array or `unset` binds it again."""
    found = {}
    for n, value, k in literal_assigns(cs):
        uses = re.findall(rf"\$(?:{n}(?![\w\[:])|\{{{n}\}}(?![\[:]))", command, re.A)
        if len(re.findall(rf"(?<!\w){n}(?!\w)", command, re.A)) == len(uses) + 1:
            found[n] = (value, k)
    return found


def names_bound(c):
    """The names the command `c` binds, one entry per binding: an assignment (`=`, `+=`, a subscript; before a command
    too), one handed to EXPORTERS, the name of a `for` or `select`, the words of `read`, `unset` and the like, the one
    after `printf -v`, `${NAME:=...}`, and each name an arithmetic text holds without a `$`."""
    def text(w):
        return re.sub(r"[\"'\\]", "", w["raw"]) if w["value"] is None else w["value"]
    prog, words = (c["command"] or {}).get("value"), [text(w) for w in c["args"]]
    heads = [text(w) for w in c["assigns"]] + (words if prog in EXPORTERS else [])
    names = [m.group(1) for m in map(SH_ASSIGN.match, heads) if m] + [n for w in c["words"] for n in w["sets"]]
    if c["keyword"] in ("for", "select"):
        names += [w["raw"] for w in c["words"][:1]]
    if prog == "printf":
        words = words[1:2] if words[:1] == ["-v"] else []
    if prog in ("read", "unset", "mapfile", "readarray", "getopts", "vared", "printf"):
        names += [m.group(1) for m in (re.fullmatch(rf"({SH_NAME})(?:[\[?].*)?", w, re.S) for w in words) if m]
    sums = [t or "" for w in c["words"] for _, t in w["arith"]] + (words if prog == "let" else []) + (
        [w["raw"] for w in c["words"]] if c["keyword"] == "((" else [])
    return names + [n for t in sums for n in re.findall(r"(?<![\w${])[A-Za-z_]\w*", t, re.A)]


def install_names(cs):
    """literal_names for the install gate: a name bound once in the whole call keeps its value wherever else it stands
    in the text, as an option (`C=<clone>; git -C $C pull`), in a path or in a message."""
    bound = [n for c in cs for n in names_bound(c)]
    return {n: (value, k) for n, value, k in literal_assigns(cs) if bound.count(n) == 1}


def bound_word(w, k, c, bound):
    """The word `w` of `c`, the command at index `k`, with the variables of `bound` (literal_names) filled in; the word
    as it is when it is known, holds a quote, an escape or a substitution, or stands in a text a shell is given."""
    raw = w["raw"]
    if w["value"] is None and "text" not in c and not re.search(r"['\\`]|\$\(", raw):
        for n, (value, at) in bound.items():
            raw = re.sub(rf"\$(?:{n}(?![\w\[:])|\{{{n}\}}(?![\[:]))", value, raw) if at < k else raw
        w = shell_word(raw) if raw != w["raw"] else w
    return w


def acting_places(command, data, root, named=False):
    """The places of a subagent command that the closed list refuses, as (place in the text, index in CLOSED_KINDS,
    word or None); empty when it passes (order hookfalse, main decisions 2 to 5). A guarded name counts only where it
    acts: in what the call runs (a command word, the script or module an interpreter runs, `-c` and standard input code,
    text that a shell, `eval`, `source`, `xargs` or `find -exec` runs, a body saved beside a command that is no reader),
    in what it writes (a redirection target, the words of a program that is not one of READERS, the value of an
    assignment handed to one), and in the text a pipe or an input takes into either. An evidence name counts in all of
    them; an engine script where it is run, and where it is written only when the call names a path under `~/.claude`. A verdict
    name in the own words of a program counts only where the word may reach a records area or the program is a
    known_writer; elsewhere it is a search text or a mention. In a call that names a guarded place anywhere (`named`,
    named_place, a verdict name) a word built at run time in an acting place, a text the shared reading does not follow
    and an assignment that changes later commands (REBINDS) are refused too."""
    cwd = data.get("cwd")
    resolve = functools.lru_cache(None)(key_path)
    layout = (state_rel(cwd, root), wipe_layout(cwd, root), resolve)  # git and the file system: asked once
    named = named or named_place(command, cwd, root, layout=layout) or any(
        VERDICT_MARK in v.lower() for v in [command, normalized(command)] + folded_strings(command))
    built = built_names(command)
    if not (named or built):
        return []
    skel = (parse(command) or {"skel": "(("})["skel"]
    for m in () if "((" in skel else re.finditer(r"(?<!;);(?=[ \t]+;(?!;))", skel):  # `; ;`: zsh runs nothing between
        command = command[:m.start()] + " " + command[m.end():]
    reading = shell_commands(command)
    if reading["unknown"]:
        return [(0, 6, None)]
    cs = [through_gxargs(c) for c in reading["commands"]]
    bound, found = literal_names(command, cs), []
    cache = {"cwd": cwd if isinstance(cwd, str) else os.sep}
    skel = (parse(command) or {"skel": command})["skel"]
    segs, loose = segments(skel), re.search(r"[(){}]", skel) or any(c["keywords"] or c["keyword"] for c in cs)
    state = re.compile("(?:" + "|".join(map(re.escape, {layout[0], DEFAULT_RECORDS[1] + "/state"})) + r")(?![\w.-])")
    states = [os.path.join(imp, "state") for imp in layout[1]]

    def text(w, k):  # (a word as the shell fills it in, whether that is all of it: a glob stands for its names)
        w = bound_word(w, k, cs[k], bound)
        return (w["value"], True) if w["value"] is not None else (unquote(w["raw"]), set(w["marks"]) == {"glob"})

    bases, unsure = {cache["cwd"]}, not os.path.isdir(cache["cwd"])  # the folders the call's commands may stand in
    for k, c in enumerate(cs):
        words = [text(w, k) for w in ([c["command"]] if c["command"] else []) + c["args"]]
        moves = [text(c["chdir"], k)] if c["chdir"] else []
        if words and words[0][0] in ("cd", "pushd", "popd", "chdir"):
            moves.append(words[1] if len(words) == 2 else ("", False))
        for (w, _), after in zip(words, words[1:] + [("", False)]):
            flag = next((f for f in BASE_FLAGS if w.startswith(f + "=") or f == "-C" and w[:2] == f and w[2:]), None)
            moves += [after] if w in BASE_FLAGS else [(w[len(flag):].lstrip("="), True)] if flag else []
        for w, known in moves:
            unsure = unsure or not known or w[:1] in ("", "-") or bool(WIPE_GLOB.search(w)) or len(bases) > MAX_BASES
            if not unsure:
                bases |= {os.path.normpath(os.path.join(b, os.path.expanduser(w))) for b in bases}
    areas = set()  # the records areas of the repositories of those folders
    for base in sorted(bases):
        got = repo_records(base, root, cache)
        areas, unsure = areas | set(got or ()), unsure or got is None
    home, claude = os.path.expanduser("~"), key_path(claude_dir(root))
    placed = re.compile(r"(?:~|\bhome|" + re.escape(home.lower()) + r")[/.]*/\.claude(?![\w.-])|" +
                        re.escape(str(claude_dir(root)).lower()))
    installed = any(under(key_path(b), claude) or under(key_path(home), key_path(b)) for b in bases) or any(
        placed.search(v) for v in (command.lower(), normalized(command)))  # the call names a path under ~/.claude

    @functools.lru_cache(None)
    def names(value, engine, verdict=True):  # a guarded name in a text: evidence, with `engine` an engine script too
        return any(any(n in v for n in EVIDENCE_NAMES) or verdict and VERDICT_MARK in v or state.search(v) or
                   engine and ENGINE_NAMES.search(v) for v in (value.lower(), normalized(value)))

    def parts(value):  # a word, and the path joined to an option in it (`--file=x`, `-fx`)
        return {value, value.split("=", 1)[-1], value[2:] if value[:1] == "-" else value} - {""}

    def verdict_path(value):  # a verdict name in a records area, or one a glob in the folder part may put there, or the
        # value of a `name=value` word: it may be a file the program writes
        return any(VERDICT_MARK in v.lower() and (re.search(r"[*?\[].*/|^[\w-]+=\S*\Z", v, re.S) or any(
            in_records(wipe_resolve(v, b), root, cache) is not False for b in bases))
            for v in parts(value) | parts(normalized(value, lower=False)))

    def fits(value):  # a word with a glob or a part built at run time that may be an engine script
        name = os.path.basename(re.sub(r"\$\([^)]*\)?|`[^`]*`?|\$?\{[^{}]*\}?|\$[\w@*#?!-]*", "*", value)).lower()
        return WIPE_GLOB.search(name) is not None and any(fnmatch.fnmatchcase(n, name) for n in ENGINE_SCRIPTS)

    def reach(value, code=False, above=False):  # a path that is evidence through a link, a folder change, a glob, its
        # folder or, with `above`, a folder over it; `code`: a string of python code or a word of a saved body
        if len(value) > LINK_LENGTH:
            return not code
        for part in parts(value):
            glob = WIPE_GLOB.search(part) is not None
            if unsure and (named or glob) and not code and not os.path.isabs(os.path.expanduser(part)):
                return True
            for base in bases:
                full = os.path.normpath(wipe_resolve(part, base))
                real, folder = resolve(full), os.path.dirname(full)
                if any(under(real, s) for s in states) or \
                        "/" + DEFAULT_RECORDS[1] + "/state/" in real.lower() + "/" or \
                        installed and os.path.basename(real) in ENGINE_SCRIPTS and under(real, claude):
                    return True
                if not glob:
                    if os.path.isdir(full) and (in_records(full, root, cache) is not False or
                                                above and any(under(area, real) for area in areas)):
                        return True
                    continue
                steps = real.split(os.sep)
                if code and any(fnmatch.fnmatchcase(n, steps[-1].lower()) and (
                        WIPE_GLOB.search(folder) or os.path.lexists(os.path.join(folder, n))) for n in ENGINE_SCRIPTS):
                    return True
                for area in (a.split(os.sep) for a in areas):  # folder by folder; python's `*` skips a dot folder
                    if (not code or len(steps) > len(area)) and all(fnmatch.fnmatchcase(a, p) and not (
                            code and a[:1] == "." != p[:1]) for a, p in zip(area, steps)):
                        return True
        return False

    @functools.lru_cache(None)
    def runs(code, sure=True):  # a guarded name in text the call runs, or saves where it may be run
        strings = folded_strings("python3 - <<'PYTHON_TEXT'\n" + code + "\nPYTHON_TEXT")
        pieces = set(strings) | set(re.split(r"[\s;&|()<>'\",=\[\]]+", code))
        return names(code, True) or any(names(s, True) for s in strings) or \
            link_named(":", cwd, root, strings, layout) or \
            not sure and named and re.search(r"[$`]", code) is not None or \
            any(fits(m.group(1)) for m in SCRIPT_WORD.finditer(code)) or \
            any(reach(p, code=True) for p in pieces if "/" in p or WIPE_GLOB.search(p))

    def unknown(w):  # the kind of a word built at run time
        return 2 if "`" in w["raw"] else 1 if "$" in w["raw"] else 4

    def acts(w, k, engine=False, said=False):  # None, 8 for a guarded place, else the kind of a word built at run time
        value, known = text(w, k)  # `said`: a verdict name in a word as written, or in a glob, counts as a path only
        engine = engine or installed or ".claude/" in value
        above = os.path.basename((cs[k]["command"] or {}).get("value") or "") in ("ln", "mv", "rm", "rmdir")
        said = said and (w["value"] is not None or set(w["marks"]) == {"glob"})
        if names(value, engine, not said) or said and verdict_path(value) or \
                engine and fits(value) or reach(value, above=above):
            return 8
        return None if known or not named else unknown(w)

    def handed(c, k):  # the texts a heredoc or a here-string of a command holds, each with whether all of it is known
        return [(c.get("text", command)[r["body"][0]:r["body"][1]], r["quoted"]) for r in c["redirects"]
                if r["kind"] == "heredoc" and r["body"]] + \
            [text(r["target"], k) for r in c["redirects"] if r["kind"] == "herestring" and r["target"]]

    def taken(c):  # the targets of the other redirections a command takes text in by, with what they hand
        # (INPUT_KINDS); zsh's `< =(...)` hands the output of a program too
        return [(r["target"], "output" if r["target"]["raw"][:2] == "=(" else how) for r in c["redirects"]
                for how in [INPUT_KINDS.get(r["kind"], "output")]
                if r["target"] and "<" in r["op"] and how in ("file", "output")]

    def piped(k):  # the text of the commands whose output a pipe takes into this one, None when none does
        start = cs[k]["span"][0]
        if loose or "text" in cs[k]:  # inside or beside a group: everything before it
            return command[:start] if re.search(r"(?<![|>])\|(?!\|)", skel[:start]) else None
        j = i = next(n for n, (a, b, _) in enumerate(segs) if a <= start <= b)
        while j and segs[j - 1][2] in ("|", "|&"):
            j -= 1
        return command[segs[j][0]:segs[i][0]] if j < i else None

    def program(k, c, words, got, bodies, reader):  # [(word or None for the command word, kind, option)] of no reader
        prog, vals, sure = got[0][0] if got else "xargs", [v for v, _ in got[1:]], all(known for _, known in got)
        low, by_xargs = os.path.basename(prog).lower(), any((w["value"] or "").endswith("xargs") for w in c["wrappers"])
        base = 11 if low in ("rg", "sed", "find", "git", "uv", *ENGINE_SCRIPTS) or PY_PROGRAM.match(low) else 12
        if got and not got[0][1]:  # the program itself is built at run time
            return [(None, 12, None), (words[0], unknown(words[0]), None)]
        if by_xargs and reader or named and (by_xargs or low in ("gxargs", "parallel")):  # words made at run time
            return [] if reader else [(None, base, None)]
        fed = taken(c)
        for j, g in enumerate(cs):  # what a group takes in at its closing word reaches the commands before that word,
            # what `exec` takes in reaches the ones after it
            if g["command"] is None and (loose and j > k or j < k and "exec" in [w["value"] for w in g["wrappers"]]):
                fed += taken(g)
                bodies = bodies + handed(g, k)
        # an engine script runs in its allowed forms only, behind no other prefix than `nice` and `timeout <number>`
        plain = sure and not by_xargs and not c["assigns"] and unprefixed(
            [w["value"] for w in c["wrappers"]] + [v for v, _ in got]) == [v for v, _ in got]
        if low in ENGINE_SCRIPTS:
            return [] if plain and python_form([prog] + vals, cwd, root) else [(None, base, None)]
        py, option, args = vals if PY_PROGRAM.match(low) else None, None, words[1:]
        if low == "uv" and vals[:1] == ["run"]:
            direct = vals[2:] if vals[1:2] == ["--no-project"] else vals[1:]
            kind, script, rest = option_reading(vals[1:], "uv")
            if direct and os.path.basename(direct[0]).lower() in ENGINE_SCRIPTS:
                py = direct
            elif kind == "script" and PY_PROGRAM.match(os.path.basename(script).lower()):
                py = rest
            elif kind == "unknown option":
                option = script
        engine = code = stdin = True  # engine names count in the words; the words are code; standard input is code
        if py is not None:
            kind, script, _ = option_reading(py, "python")
            paths = [os.path.normpath(wipe_resolve(script, b)) for b in bases] if kind == "script" else []
            if script == "-" or any(re.match("/+(?:dev|proc)/", p) for f in paths for p in (f, resolve(f))):
                kind = "code or stdin"
            name = (script or "").rsplit(".", 1)[-1] + ".py" if kind == "module" else os.path.basename(script or "")
            form = sure and not by_xargs and python_form(py, cwd, root)
            if form or name.lower() in ENGINE_SCRIPTS:
                return [] if form and (plain or name.lower() not in ENGINE_SCRIPTS) else [(None, base, None)]
            if kind == "script" and fits(script):
                return [(None, base, None)] + [(w, unknown(w), None) for w in args if w["value"] is None]
            engine = code = kind != "script"
            lead = next((v for v in py if not re.fullmatch(r"-[IBu]+", v)), "-")
            stdin, option = code and not re.match(r"-[A-Za-z]*c", lead), script if kind == "unknown option" else None
        elif low not in RUNS_WORDS and option is None:
            # an engine script is only data of any other program, unless its words hold a program that runs scripts
            code = stdin = False
            engine = low == "rg" or low == "git" and not {"-c", "grep"}.isdisjoint(vals) or any(
                PY_PROGRAM.match(t) or t in RUNS_WORDS
                for v in vals for t in (os.path.basename(p) for p in re.split(r"[\s;&|()'\"!]+", v.lower())))
            if low in AWKS:  # its first word that is no option is code
                script = next((v for i, v in enumerate(vals) if v[:1] != "-" and
                               vals[i - 1:i] not in (["-F"], ["-v"])), "")
                engine = not sure or any(v[:2] in ("-f", "--") for v in vals) or \
                    re.search(r"system|getline|(?<!\|)\|(?!\|)", script) is not None
            args = git_words(args) if low == "git" else args
        outputs = [t for t in [piped(k)] if t is not None] + [text(f, k)[0] for f, how in fed if how == "output"]
        said = not known_writer(c, low, [text(w, k)[0] for w in args])
        out = [(w, kind, None) for w in args for kind in [acts(w, k, engine, said)] if kind]
        saw = [runs(b, ok) for b, ok in bodies]
        hit = bool(out) or code and any(runs(v, ok) or fits(v) for v, ok in got[1:]) or \
            bool(got) and "/" in got[0][0] and acts(words[0], k) == 8 or \
            engine and names(" ".join(text(w, k)[0] for w in args), True, verdict=False) or \
            sum("/" in v for v in vals) > LINK_WORDS or \
            any(names(t, code) or stdin and (named or runs(t)) for t in outputs) or any(saw) and not code or \
            any(code and acts(f, k, True) or VERDICT_MARK in text(f, k)[0].lower()
                for f, how in fed if how == "file") or named and unsure or \
            any(under(key_path(b), s) for b in bases for s in states)  # it may write where it stands
        return ([(None, 10 if option else base, option)] if hit else []) + [(None, 3, None)] * any(saw) + \
            [o for o in out if o[1] != 8]

    @functools.lru_cache(None)
    def shows(k):  # whether a command is a reader whose output goes to no file (`nohup` may write one)
        c = cs[k]
        got = [text(w, k) for w in ([c["command"]] if c["command"] else []) + c["args"]]
        argv = [v if known else None for v, known in got]
        return reads(argv + xargs_adds(c, argv)) and not any(
            (w["value"] or "").endswith("nohup") for w in c["wrappers"]) and all(
            r["kind"] in ("dup", "close") or (r["target"] or {}).get("value") in NULL_SINKS for r in c["redirects"])

    def lands(k):  # whether the text a command gives to a pipe may reach a file: not when all that follows `shows`
        if loose or "text" in cs[k] or cs[k]["parent"] is not None:
            return True
        i = j = next(n for n, (a, b, _) in enumerate(segs) if a <= cs[k]["span"][0] <= b)
        while segs[j][2] in ("|", "|&"):
            j += 1
        after = [n for n, c in enumerate(cs) if segs[i][1] < c["span"][0] <= segs[j][1]]
        return not after or not all(map(shows, after))

    # a glob or a folder of a records area anywhere in the call may be what a loop or `read` hands to a later command
    named = named or any(reach(v) for k, c in enumerate(cs) for w in c["words"] for v, _ in [text(w, k)]
                         if {"glob", "brace"} & set(w["marks"]) or "/" in v)
    whole_sink = any(c["command"] is None and any(r["kind"] in WRITE_KINDS for r in c["redirects"]) for c in cs)
    saved, loud, exported = [], False, False
    for k, c in enumerate(cs):
        at, words = c["span"][0], ([c["command"]] if c["command"] else []) + c["args"]
        got = [text(w, k) for w in words]
        argv = [v if known else None for v, known in got]
        prog = os.path.basename(argv[0]) if argv and argv[0] else None
        shown = prog if prog and argv[0] == prog else None
        by_xargs = any((w["value"] or "").endswith("xargs") for w in c["wrappers"])
        reader = reads(argv + xargs_adds(c, argv))
        odd = {u for u in c["unknown"] if u not in ("rewired", "exec-command")}
        if [w["raw"] for w in c["wrappers"][:2]] == ["time", "-p"] and c["unknown"].count("shell-differs") == 1:
            odd.discard("shell-differs")  # `time -p ls`: bash times `ls`, zsh looks for a program `-p`
        if odd:
            found.append((at, 1, None) if "arith" in odd else (at, 5, None) if c["sep"] in ("&|", "&!", "|&", ";&") else
                         (at, 12, shown) if {"shell-fed", "shell-text"} & odd else (at, 6, None))
        if named:
            heads = [SH_ASSIGN.match(a["value"] or a.get("joined") or a["raw"]) for a in c["assigns"]]
            given = [m.group(1) if m and not m.group(2) else "" for m in heads] + [
                n for w in c["words"] for n in w.get("sets", ())]
            given += [c["words"][0]["raw"]] if c["keyword"] in ("for", "select") else []
            given += [""] * any(SUBSCRIPT.search(re.sub(r"'[^']*'", "", w["raw"])) for w in c["words"])
            for v in argv[1:] if prog in BINDERS else ():
                option = v is not None and v[:1] == "-"
                given += [re.split(r"\+?=|\[", v or "")[0]] if not option and v != "" else \
                    [""] if option and prog in EXPORTERS and not re.fullmatch(r"-[xrg]+", v) else []
            found += [(at, 0, None)] * any(REBINDS.fullmatch(n) or n in SH_ZSH_SPECIAL for n in given)
            found += [(at, 4, None)] * bool(c["defines"])
            if "builtin" in c["causes"] and prog and prog not in QUIET_WORDS and not reader:
                found.append((at, 12, shown))
        sink, bodies = False, handed(c, k)
        for r in c["redirects"]:
            target = text(r["target"], k) if r["target"] else ("", False)
            if r["kind"] in WRITE_KINDS and r["target"]:
                kind, sink = acts(r["target"], k), sink or target[0] not in NULL_SINKS
                found += [(r["span"][0], kind, None)] if kind else []
            elif named and (r["kind"] == "unknown" or r["kind"] == "heredoc" and not r["body"] or
                            r["kind"] in ("herestring",) + WRITE_KINDS and not r["target"]):
                found.append((r["span"][0], 6, None))
            if named and target[0].startswith(">("):  # a program runs on what this one writes
                found.append((r["span"][0], 4, None))
        kept = sink or whole_sink or prog == "tee"
        if kept or c["sep"] in ("|", "|&"):  # its text may land in a file
            before = len(saved)
            saved += [(at, 3, None)] * any(runs(b, sure) for b, sure in bodies)
            if prog in ("echo", "printf") and any(runs(v, known) for v, known in got[1:]):
                saved.append((at, 9, None) if prog == "echo" else (at, 12, shown))
            if len(saved) > before and not kept and not lands(k):
                del saved[before:]
        if not words and not by_xargs:
            continue
        exported = exported or prog in EXPORTERS
        quiet = not by_xargs and (reader or prog in QUIET_WORDS)
        if not quiet:
            found += [(w["span"][0] if w else at, kind, shown if kind in (11, 12) else option)
                      for w, kind, option in program(k, c, words, got, bodies, reader)]
            found += [(at, 0, None)] * any(acts(a, k) for a in c["assigns"])
        # beside a saved body `cd`, `mkdir` and the `tee` that saves it are as quiet as a reader (main decision 4); git
        # is not: it runs the programs its settings name, and the body may be one of them
        loud = loud or (not quiet or prog == "git") and (prog not in ("tee", "mkdir") or by_xargs or None in argv) or \
            prog in ("cd", "mkdir") and any(names(v, True) for v, _ in got)
    if loud:
        found += saved
        if exported:  # an exported value reaches every later program
            found += [(c["span"][0], 0, None) for k, c in enumerate(cs) for a in c["assigns"] + (
                c["args"] if (c["command"] or {}).get("value") in EXPORTERS else []) if acts(a, k)]
    return found


def git_words(args):
    """The argument words of git without the texts and the branch names it takes (main decision 2, fix pass 3): the
    `-m <text>` of commit, merge, tag and stash, the branch `checkout -b` and `switch -c` make, and the branches after
    switch, merge and pull. A word after `--` is a path, and one built at run time may be (but for the text of commit,
    merge and tag)."""
    values, k = [a["value"] for a in args], 0
    while values[k:k + 1] in (["--no-pager"], ["-C"]):
        k += 2 if values[k] == "-C" else 1
    head, first = (values[k:k + 2] + [None, None])[:2]
    if head == "stash" and first != "push" and (first or "")[:1] != "-":
        return args  # `stash save`, `stash store`: their words are not read apart
    texts, makes = ("commit", "merge", "tag", "stash"), ("checkout", "switch")
    option = r"-[a-ln-z]*m|--message" if head in texts else r"-[bBcC]|--(?:force-)?create|--orphan"
    found, takes = args[:k + 1], False  # `takes`: the option before this word takes it
    for i, a in enumerate(args[k + 1:], k + 1):
        said = head in texts + makes and (takes or re.match(option, a["raw"])) and (
            a["value"] is not None or head in texts[:3])
        branch = head in ("switch", "merge", "pull") and re.fullmatch(r"[\w@+][\w./@+-]*", a["value"] or "")
        if "--" in values[k:i] or not (said or branch):
            found.append(a)
        takes = not takes and re.fullmatch(option, a["value"] or "") is not None
    return found


def closed_places(command, data, root):
    """What the closed list refuses a subagent's Bash command for (guard 14, main decision 16), as acting_places gives
    it. A verdict heredoc from an implementation tier is refused; what follows any other is judged as a call of its own
    (order hookfalse, main decision 6), as one that names the verdict."""
    if not isinstance(command, str):
        return [(0, 6, None)]
    verdict = verdict_split(command)
    if verdict is None:
        return acting_places(command, data, root)
    if implementation_tier(data, root):
        return [(0, 7, None)]
    return acting_places(verdict[1], data, root, named=True) if verdict[1].strip() else []


def closed_out(command, data, root):
    """True when the closed list refuses the command (closed_places)."""
    return bool(closed_places(command, data, root))


def implementation_tier(data, root):
    """True when the subagent's type is an implementation tier: a definition of it (tier_fields) sets ORDER_KEY."""
    return any(f.get(ORDER_KEY) for f in tier_fields(data, root))


# What a closed allow list refusal names after its fixed text (memo refusewhy D1), in this order where two kinds stand
# at one place of the command; only the last three carry words of the command (option words of OPTION_WORD, memo
# optable D3, and first program words of KIND_WORD)
CLOSED_KINDS = ("variable assignment", "$ character", "backtick", "heredoc or here-string", "group or brace",
                "background or case separator", "unreadable command",
                "verdict file written by an implementation tier", "write into a guarded place",
                "echo outside the accepted form", "option not in the table", "known program in a form not on the list",
                "segment not on the list")
CLOSED_UNCLASSIFIED = "form the guard cannot classify"
CLOSED_TIMED_OUT = "not explained: time limit"  # the refusal is decided; its explanation ran out of time
KIND_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,31}")
OPTION_WORD = re.compile(r"-{1,2}[A-Za-z0-9][A-Za-z0-9-]{0,30}")
KIND_WORDS = 3  # different words one kind carries at most


def closed_kinds(command, data, root):
    """The kinds of CLOSED_KINDS a command closed_out refused hits (memo refusewhy D1), from the places acting_places
    finds: a kind once, ordered by its first place in the command and then by CLOSED_KINDS, with at most KIND_WORDS
    program words (KIND_WORD) or option words (OPTION_WORD) and no other word of the command."""
    found = {}
    for place, kind, word in closed_places(command, data, root):
        entry = found.setdefault(kind, [place, []])
        entry[0] = min(entry[0], place)
        if word and (OPTION_WORD if kind == 10 else KIND_WORD).fullmatch(word) and word not in entry[1] \
                and len(entry[1]) < KIND_WORDS:
            entry[1].append(word)
    return [CLOSED_KINDS[kind] + (f" ({', '.join(words)})" if words else "")
            for kind, (_, words) in sorted(found.items(), key=lambda item: (item[1][0], item[0]))]


def closed_refusal(command, data, root):
    """The refusal text of the closed allow list (memo refusewhy D2): CLOSED_REASON, a blank and `Refused here:` with
    the kinds closed_kinds finds, or CLOSED_UNCLASSIFIED when it finds none or fails with an Exception. The hook's time
    limit (OutOfTime) hit here keeps the decided refusal with CLOSED_TIMED_OUT: judged()'s alarm rings once, so the
    guard 14 refusal goes back to it; hit while the call is judged it still ends as guard 17."""
    try:
        kinds = closed_kinds(command, data, root)
    except OutOfTime:  # the refusal stands; only its explanation ran out of time
        return f"{CLOSED_REASON} Refused here: {CLOSED_TIMED_OUT}."
    except Exception:  # the refusal stands; only its kinds are lost
        kinds = []
    return f"{CLOSED_REASON} Refused here: {'; '.join(kinds or [CLOSED_UNCLASSIFIED])}."


# The install gate (order liveinstall). It stops an install that was forgotten to be checked, not a call made to get past
# it: a command not known to aim at the clone keeps its answer, so a form this reader does not know adds no refusal.
INSTALL_MOVES = {"checkout", "switch", "reset", "merge", "pull", "restore", "rebase", "cherry-pick", "revert", "am",
                 "apply", "stash", "read-tree", "checkout-index", "update-ref", "symbolic-ref", "bisect"}
INSTALL_READS = {  # the forms of those that move nothing, by the words after the verb
    "checkout": lambda words: set(words) <= {"-q", "--quiet"},
    "stash": lambda words: words[:1] in (["list"], ["show"]),
    "bisect": lambda words: words[:1] == ["log"],
    "apply": lambda words: not {"--check", "--stat"}.isdisjoint(words) and "--apply" not in words,
    "symbolic-ref": lambda words: sum(w is None or w[:1] != "-" for w in words) == 1 and
    {"-d", "--delete"}.isdisjoint(words)}
GIT_PLACES = ("-C", "--git-dir", "--work-tree")
GIT_VALUED = GIT_PLACES + ("-c", "--namespace", "--config-env", "--attr-source")  # their value may be the next word
INSTALL_GIT_SECONDS = 3


def install_folders(cs, cwd):
    """The folder each command stands in, None where it is not certain. Without a folder change it is the call's, and an
    assignment, `||`, `if` or a subshell changes nothing; what stands before the first one is in the call's folder too.
    A change is followed as certain_folders reads it, and the rest of the call stands where the last one leads. A text a
    shell is given starts where its command stands."""
    found = [None] * len(cs)
    for parent in dict.fromkeys(c["parent"] for c in cs):  # a command is listed before the ones inside it
        row = [k for k, c in enumerate(cs) if c["parent"] == parent]
        start = found[parent] if parent is not None else cwd if isinstance(cwd, str) and os.path.isdir(cwd) else None
        moves = [n for n, k in enumerate(row) if cs[k]["command"] and
                 os.path.basename(cs[k]["command"]["value"] or "") in MOVE_WORDS]
        view = []
        for n, k in enumerate(row) if moves else ():
            c = dict(cs[k], parent=None, unknown=[u for u in cs[k]["unknown"] if u != "rewired"])
            c["kind"] = "top" if c["kind"] == "shell-string" else c["kind"]
            if n >= moves[-1] and c["sep"] == "||":  # the change succeeds, or its folder is not certain
                c["sep"] = "&&"
            if n > moves[-1]:
                c.update(kind="top", keywords=[], keyword=None, defines=0, unknown=[], chdir=None,
                         sep=c["sep"] if c["sep"] in (";", "\n") else "&&")
            view.append(c)
        after = certain_folders(view, start) if moves else [start] * len(row)
        for n, k in enumerate(row):
            found[k] = start if moves and n < moves[0] else after[n]
    return found


def install_target(args, here):
    """(verb or None, its words, the folders a git command acts on) of the words after `git`, None for one built at run
    time; `here` is the folder it stands in or None. `-C` is followed one by one, then `--git-dir` and `--work-tree`."""
    def at(value):
        return None if value is None else here if not value else value if os.path.isabs(value) else \
            here and os.path.join(here, value)
    named = {}
    while args and (args[0] or "")[:1] == "-":
        flag, joined, value = args[0].partition("=")
        if flag in GIT_VALUED and not joined:
            value, args = (args[1:2] or [None])[0], args[1:]
        args = args[1:]
        if flag == "-C":
            here = at(value)
        elif flag in GIT_PLACES:
            named[flag] = value
    places = [at(named[flag]) if flag in named else here for flag in GIT_PLACES[1:]]
    return (args or [None])[0], args[1:], [p for p in places if p]


def install_market(args, meant, root):
    """True when the words after `claude` install or update a plugin of a marketplace whose source is a folder of
    `meant`: `<plugin>@<marketplace>`, read in Claude Code's list of marketplaces. A list that cannot be read, a plugin
    without its marketplace and a source of any other kind give False."""
    if args[:1] not in (["plugin"], ["plugins"]) or args[1:2] not in (["install"], ["i"], ["update"]):
        return False
    try:
        listed = json.loads(load_sibling("devenv_state").regular_text(
            claude_dir(root) / "plugins" / "known_marketplaces.json"))
        sources = [listed[w.rsplit("@", 1)[1]]["source"] for w in args[2:]
                   if w and w[0] != "-" and w.rsplit("@", 1)[-1] in listed and "@" in w]
        return any(s["source"] == "directory" and inside(s["path"], folder) for s in sources for folder in meant)
    except (OSError, ValueError, RecursionError, KeyError, TypeError, AttributeError):
        return False


def install_refusal(command, cwd, root):
    """The refusal of a Bash command that moves the installed clone of `## live-install`, or installs a plugin from it,
    to a commit without a green live record; None for any other command, and always without the section. A checkout of
    the clone passes as `checkout --detach <commit>`, with `-q` and redirections, beside nothing but assignments of
    literal text; a plugin command is judged by the commit the clone is at. A wrong `install:` line refuses every move
    of the clone it means."""
    if not re.search(r"git|claude", command):
        return None
    rules = load_sibling("rules_layer")
    found = rules.live_install(file_text(user_layer(root)))
    if found is None:
        return None
    (clones, repository, problem), cs = found, shell_commands(command)["commands"]
    bound = install_names(cs)
    cs = [dict(c, command=c["command"] and bound_word(c["command"], k, c, bound),
               args=[bound_word(w, k, c, bound) for w in c["args"]],
               chdir=c["chdir"] and bound_word(c["chdir"], k, c, bound)) for k, c in enumerate(cs)]
    # a line that is wrong still means a clone: a relative path from the repository or from the call's folder
    meant = clones if not problem else [os.path.join(base, os.path.expanduser(p)) for p in clones
                                        for base in (repository, cwd) if isinstance(base, str)]
    elsewhere = any(re.match("GIT_(?:DIR|WORK_TREE)=", w["raw"]) for c in cs for w in c["assigns"] + c["args"])
    head = (f"[devenv] Denied: `## {INSTALL_SECTION}` of ~/.claude/devenv.local.md lets a tool call move the installed "
            f"clone {clones[0] if clones else ''} only to a commit with a green live record. ")
    for k, (c, here) in enumerate(zip(cs, install_folders(cs, cwd))):
        argv = full_words(c)
        program, plugin = os.path.basename((argv or [None])[0] or ""), False
        if program == "git" and not elsewhere:
            chdir = ["-C", c["chdir"]["value"]] if c["chdir"] else []
            verb, words, places = install_target(chdir + argv[1:], here)
            if verb not in INSTALL_MOVES or INSTALL_READS.get(verb, lambda words: False)(words) or not any(
                    inside(p, folder) for p in places for folder in meant):
                continue
        elif program == "claude" and install_market(argv[1:], meant, root):
            verb, words, plugin = "plugin", ["HEAD"], True
        else:
            continue
        if problem:
            return (f"{head}The `install:` line there is wrong ({problem}), so no move of that clone can be judged; reads "
                    f"and `fetch` pass. Next: ask the user to put it right by hand, as one line `install: <clone> "
                    f"<repository>` with the absolute path of the clone and of the repository that keeps the live ledger.")
        git_at = f"git -C {shlex.quote(clones[0])}"
        fetch, move = f"`{git_at} fetch {shlex.quote(repository)} <branch>`", f"{git_at} checkout --detach"
        operands = [w for w in words if w not in ("-q", "--quiet", "--detach", "-d")]
        if not plugin and (verb != "checkout" or not {"--detach", "-d"} & set(words) or len(operands) > 1 or
                           operands and (operands[0] or "")[:1] == "-"):
            return (f"{head}It takes only checkout --detach, so this `git {verb}` does not pass. Next: {fetch}, then "
                    f"`{move} <commit>`, each as a call of its own.")
        word = (operands or ["HEAD"])[0]
        if word is None:
            return (f"{head}The commit of this checkout is built at run time, so it is not known here. Next: {fetch}, then "
                    f"`{move} FETCH_HEAD` (or the commit written out), each as a call of its own.")
        literal = [at for _, at in bound.values()]  # one entry per assignment of literal text, which is no command
        if not plugin and any(n != k and not (x["assigns"] and literal.count(n) == len(x["assigns"]) and
                                              not x["command"] and not x["redirects"]) for n, x in enumerate(cs)):
            return (f"{head}This checkout is joined with other commands, so what it moves to is not known here: call it "
                    f"alone. Next: `{move} {shlex.quote(word)}` as a call of its own, and a `fetch` before it as another.")
        reason = install_verdict(head, clones[0], repository, word, root, fetch, " ".join(
            shlex.quote(w) for w in argv if w) if plugin else f"{move} {shlex.quote(word)}")
        if reason is not None:
            return reason
    return None


def install_verdict(head, clone, repository, word, root, fetch, call):
    """The refusal of `call`, which installs the commit `word` names in `clone`, or None when the live ledger of
    `repository` holds a green result of it (dispatch_check.live_commit)."""
    rules = load_sibling("rules_layer")
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith("GIT_")}
    code, commit = rules.git(Path(clone), "rev-parse", "--verify", "--quiet", word + "^{commit}",
                             timeout=INSTALL_GIT_SECONDS, env=dict(env, GIT_NO_REPLACE_OBJECTS="1"))
    if code != 0 or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        return (f"{head}The commit {word[:80]!r} cannot be resolved in it. Next: {fetch}, then `{call}`, each as a call of "
                f"its own.")
    ledger = repository
    try:
        dispatch = load_sibling("dispatch_check")
        folders = state_folders(os.path.join(repository, "x"), root) if os.path.isdir(repository) else []
        if not folders:
            raise NotADirectoryError(repository)
        ledger = str(folders[0] / SEAL_NAME / dispatch.LIVE_LEDGER)
        why = dispatch.live_commit(folders[0] / SEAL_NAME, commit)
    except Exception as exc:  # what cannot be read is no green record
        return (f"{head}The live ledger {ledger} cannot be read ({type(exc).__name__}), so {commit} cannot be judged; reads "
                f"and `fetch` pass. Next: ask the user to repair that path, or to type this command in a terminal "
                f"outside the tool calls: `{call}`.")
    if why is None:
        return None
    return (f"{head}There is no green live record of {commit} in {ledger}: {why}. Next: make the commit to install the tip "
            f"of the version order's branch, run every scenario there, and record the result in {repository} with "
            f"`{dispatch.ENTRY} dispatch live record <order file> <result file>`; then call `{call}` with that commit. "
            f"Going back to a version without a record is the user's, who types it outside the tool calls.")


def judged(data, root):
    """decide() with two time limits and fail-closed for a subagent call (`agent_id`): a judgement that raises, or that
    does not end within TIME_LIMIT seconds of processor time and WALL_LIMIT seconds on the clock, whichever comes first,
    refuses the call (counter `guard` 17). The limits hold on the main thread and not on Windows; where the system has
    no ITIMER_PROF the clock holds alone. OutOfTime is raised once and does not leave this function, and both timers and
    both handlers are put back. A main session call is decided as before, its errors raised to main()."""
    agent = data.get("agent_id")
    SHARED["judging"] = None
    if not (isinstance(agent, str) and agent):
        try:
            return decide(data, root)
        finally:
            SHARED.clear()
    timer = hasattr(signal, "setitimer") and threading.current_thread() is threading.main_thread()
    judging, clocks, old = [True], [], {}

    def expired(signum, frame):
        if judging[0]:
            judging[0] = False  # first: the other signal may come at the same moment, and nobody would catch a second
            for clock in clocks:
                signal.setitimer(clock, 0)
            raise OutOfTime(f"{WALL_LIMIT:g} s" if signum == signal.SIGALRM else "")

    def start(clock, num, limit):
        old[num] = signal.signal(num, expired)
        signal.setitimer(clock, limit)
        clocks.append(clock)
    try:
        if timer:
            start(signal.ITIMER_REAL, signal.SIGALRM, WALL_LIMIT)
            if hasattr(signal, "ITIMER_PROF"):
                try:
                    start(signal.ITIMER_PROF, signal.SIGPROF, TIME_LIMIT)
                except OSError:  # a system that names this timer and refuses it: the clock alone
                    pass
        result = decide(data, root)
        judging[0] = False
        return result
    except OutOfTime as exc:
        why = "no decision within " + (str(exc) or f"{TIME_LIMIT:g} s of processor time")
    except Exception as exc:  # a defect here must not let a subagent call through unjudged
        judging[0] = False  # first: a signal from here on would raise past this function
        why = type(exc).__name__
    finally:
        judging[0] = False
        SHARED.clear()
        for clock in clocks:  # both off before a handler goes back: SIGPROF and SIGALRM end a process by default
            signal.setitimer(clock, 0)
        for num, handler in old.items():
            signal.signal(num, handler)
    return deny(SUBAGENT_UNJUDGED_REASON.format(why)), {"guard": 17, "unknown": 0}, None


# A harmless word beside a command (order namerule). The rules above refuse a call they cannot read for certain when it
# names a guarded place, and an upper case assignment, a `printf` or a `[` anywhere in it is enough for that. Such a
# call is asked once more without those words (freed_form): it passes only when what is left passes by the same rules
# and every command of it is of a closed list, a read or a python script run (harmless). The rules miss writes of other
# programs, which the refusal above stopped by chance; so no other program is freed, whatever its words.
FREE_NAME = re.compile(r"(?:TZ|LANG|LC_[A-Z]+)=")  # no shell gives these a meaning, before a command or alone
SHORT_NAME = re.compile(r"([A-Z][A-Z0-9]?)=")  # nor these; before a command they go to the program, so only alone
# a printf format that sets a name (`%n`), or whose width is an argument (zsh evaluates it)
FORMAT_SETS = re.compile(r"%[^A-Za-z%\\]*(?:\*|[hljztL]*n)")
# ceiling: each command is looked at beside all others, so a call with more of them is judged by the rules above alone;
# raise it after timing `F=x` and `python3 a.py b` on 256 lines (0.9 s)
FREED_COMMANDS = 256
ANY_NOTE = re.compile(r"(?<![\w-])\.md\b")  # `*.md`, `'.md'`: a word that may reach any note
SH_PIPE = r"(?<![|>])\|(?!\|)&?"
PIPE_TO_BLOCK = re.compile(SH_PIPE + r"\s*(?:#[^\n]*\n\s*)*(?:[{(!]|(?:while|until|if|for|case|select|repeat|time|"
                           r"coproc)\b)")
BLOCK_END = re.compile(r"[})]|\b(?:done|fi|esac|end)\b")
BLOCK_SPLIT = re.compile(r"[;\n]|(?<!>)\||(?<![<>])&(?!>)")  # what ends the redirections behind a block


def without_words(command):
    """The command without its harmless words, None when a word of it is not where the reader says: an assignment to
    FREE_NAME taken off, one to SHORT_NAME that stands alone taken off and its value put where it is used, and `echo`
    for `[`, `test` and a printf that sets no name. A short name whose value is not literal, that is set twice or that
    a keyword, a group or a `&&` may skip becomes a lower case name, which the rules know to be harmless. An assignment
    right before a command that is given a text with a blank, a body or a here-string that names a guarded place stays:
    the rules take such a text for data only when the reader's name is the first word."""
    reading = shell_commands(command)
    cs = reading["commands"]
    if reading["unknown"] or len(cs) > FREED_COMMANDS:
        return None
    edits, known = [], literal_names(command, cs)
    outer = [c for c in cs if c["parent"] is None and "text" not in c]
    for k, c in enumerate(cs):
        if "text" in c:
            continue
        data = [w["raw"] for w in c["args"] if re.search(r"\s", w["raw"])] + [
            command[slice(*r["body"])] if r.get("body") else r["target"]["raw"] for r in c["redirects"]
            if r["kind"] in ("heredoc", "herestring") and (r.get("body") or r["target"])]
        said = any(n in normalized(t) for t in data for n in (".claude", ".improve", *GUARDED_NEEDLES))
        for w in c["assigns"]:
            free, short = FREE_NAME.match(w["raw"]), SHORT_NAME.match(w["raw"])
            alone = c["command"] is None and not c["wrappers"]
            if free and w["value"] is not None and (alone or not said):
                edits.append((w["span"], w["raw"], "nr_=1" if alone else ""))
            elif short and alone:
                name, uses = short.group(1), []
                low = next(n for n in (f"nr_{name.lower()}{i}" for i in range(len(command))) if n not in command)
                for m in re.finditer(rf"\$(?:{name}(?!\w)|\{{{name}\}}|\{{(?=#?{name}(?!\w))#?{name})", command, re.A):
                    uses.append((m.span(), m.group(0)))
                value, at = known.get(name, ("", -1))
                before = [x for x in outer if x["span"][0] <= c["span"][0]]
                skipped = any(x["keywords"] or x["keyword"] or x["kind"] != "top" for x in before) or \
                    len(before) > 1 and before[-2]["sep"] not in (";", "\n")
                if at == k and not skipped and all(span[0] >= w["span"][1] for span, _ in uses):
                    edits.append((w["span"], w["raw"], "nr_=1"))
                    edits += [(span, raw, value) for span, raw in uses]
                else:
                    edits.append(((w["span"][0], w["span"][0] + len(name)), name, low))
                    edits += [(span, raw, raw.replace(name, low)) for span, raw in uses]
        word, args = c["command"], [a["value"] for a in c["args"]]
        form = args[args[:1] == ["--"]:][:1]
        if word and c["causes"] == ["builtin"] and set(c["unknown"]) <= {"rewired"} and (
                word["value"] in ("[", "test") or word["value"] == "printf" and form and None not in (args[0], form[0])
                and args[0][:2] != "-v" and not FORMAT_SETS.search(form[0])):
            edits.append((word["span"], word["raw"], "echo"))
    text, stop = "", 0
    for (a, b), raw, new in sorted(set(edits)):
        if a < stop or command[a:b] != raw:
            return None
        text, stop = text + command[stop:a] + new, b
    return text + command[stop:]


def script_run(c):
    """The script file a python command runs after options of PY_FLAGS alone, else None: `-c`, `-m`, `-`, a word not
    known and a name of the standard input run no file."""
    if not c["command"] or not PYTHON.fullmatch(os.path.basename(c["command"]["value"] or "").lower()):
        return None
    script = next((w["value"] for w in c["args"] if not re.fullmatch(rf"-[{PY_FLAGS}]+", w["raw"])), None)
    fed = not script or script[0] == "-" or re.search(r"(?:^|/)(?:dev/(?:stdin$|fd/)|proc/)", script)
    return None if fed else script


def full_words(c):
    """The words of a command, None for one built at run time, with those `xargs` adds."""
    argv = [w["value"] for w in [c["command"], *c["args"]] if w]
    return argv + xargs_adds(c, argv)


def reads_only(c):
    argv = full_words(c)
    return reads(argv) or argv[:1] in (["date"], ["uptime"], ["fold"], ["du"], ["df"], ["ps"])


def file_targets(c):
    """The write redirections of a command, those to /dev/null left out."""
    return [r for r in c["redirects"] if r["kind"] in WRITE_KINDS and
            (r["target_unknown"] or r["target"]["value"] != "/dev/null")]


def unquoted(cs, text):
    """The text with the bodies of quoted heredocs blanked out: the shell runs nothing in them."""
    quoted = [r["body"] for c in cs if "text" not in c for r in c["redirects"] if r.get("body") and r["quoted"]]
    for start, stop in quoted:
        text = text[:start] + " " * (stop - start) + text[stop:]
    return text.replace("\\\n", "  ")


def feeders(cs, k, text):
    """The commands whose output may reach the standard input of command `k`: those of the pipe it ends, or of the pipe
    of the command that holds it. None when that is not known: an `exec`, a pipe out of or into a group, a loop or a
    condition, or an input redirection behind one, anywhere in the call; a pipe in a text a shell is given."""
    c = cs[k]
    if "text" in c:
        return None if re.search(r"[|<]", c["text"]) else []
    if any(w["value"] == "exec" for x in cs for w in x["wrappers"]) or PIPE_TO_BLOCK.search(text):
        return None
    for part in BLOCK_SPLIT.split(text):
        end = BLOCK_END.search(part)
        if end and "<" in part[end.end():]:
            return None
    found, row = [], [j for j in range(k + 1) if cs[j]["parent"] == c["parent"]]
    for before, at in reversed(list(zip(row, row[1:]))):
        if cs[before]["sep"] not in ("|", "|&"):
            if re.search(SH_PIPE, text[cs[before]["span"][1]:cs[at]["span"][0]]):
                return None
            break
        found.append(cs[before])
    above = [] if c["parent"] is None else feeders(cs, c["parent"], text)
    return None if above is None else found + above


def made_here(cs, k, script):
    """True when the call may write the file command `k` runs: it holds a heredoc body, or another command writes to a
    target that is not known or has the file's name, or names the file and is no read. Running it again is no write."""
    name = os.path.basename(script).lower()
    for x in cs[:k] + cs[k + 1:]:
        if any(r["kind"] == "heredoc" and r.get("body") and r["body"][1] > r["body"][0] or r["kind"] in WRITE_KINDS and
               (r["target_unknown"] or os.path.basename(r["target"]["lower"]) == name) for r in x["redirects"]):
            return True
        own = script_run(x)
        words = [w["lower"] or w["raw"].lower() for w in x["args"] if own is None or w["value"] != own]
        if any(name in w for w in words) and not reads_only(x):
            return True
    return False


def guarded_folder(cwd, root):
    """True when the folder a call runs in is a guarded place or may be one: no folder, one under the claude folder (the
    transcripts, the state and the placed files), or one in a records area of its repository (in_records: the engine's
    default names and the project's own; past its lookup cap too)."""
    if not (isinstance(cwd, str) and os.path.isdir(cwd)):
        return True
    return inside(cwd, claude_dir(root)) or in_records(cwd, root, {"cwd": cwd}) is not False


def harmless(cs, k, inside_guarded=False):
    """True when command `k` of a freed call is one of the closed list: an assignment alone, a read (reads_only), or the
    run of a python script the call does not write (made_here; what the script writes is not looked at) that is not
    devenv_state.py with a word not known (lean_off_command reads the text alone). Any other program is not. One that
    writes a file, and a script, is none when a `cd` anywhere in the call goes to a guarded place or to one not known
    (a loop or a group may run it first) or the call itself runs in one (`inside_guarded`: a relative name lands
    there), or when a file it writes is not known, is a verdict, or lies under a `.claude` folder and is no memory
    note."""
    c = cs[k]
    files, script = file_targets(c), script_run(c)
    if c["command"] is None:
        return not files
    if not (script or reads_only(c)):
        return False

    def spells(w, places):
        return re.search(places, fold_dots(collapse(w["lower"] or normalized(w["raw"])))) is not None
    if files or script:
        if inside_guarded:
            return False
        goes = [x for x in cs if x is not c and (x["command"] or {}).get("value") in ("cd", "pushd", "popd", "chdir")]
        moves = [w for x in goes for w in x["args"] or [None]] + [x["chdir"] for x in cs if x["chdir"]]
        if any(w is None or (w["value"] or "-")[0] in "-+" or spells(w, r"\.claude|\.improve") for w in moves):
            return False
    for r in files:
        note = not r["target_unknown"] and re.search(r"/memory/[^/]+\.md$", r["target"]["value"] or "")
        if r["target_unknown"] or spells(r["target"], VERDICT_MARK) or spells(r["target"], r"\.claude") and not note:
            return False
    return not script or not made_here(cs, k, script) and not (
        os.path.basename(script).lower() == "devenv_state.py" and None in full_words(c))


def without_notes(command):
    """The command without the text it only saves to a note: the body of a quoted heredoc `cat` takes, or the quoted
    known arguments of `echo`, when the output goes to one known file that ends in `.md`. The target stays. The command
    comes back as written when another command of it may run the note: one in doubt, one that writes a file, or one that
    is no read and takes another's output or an input, has a word not known or names the note or any note."""
    cs, notes, cuts = shell_commands(command)["commands"], {}, []
    if any(c["unknown"] or c["defines"] for c in cs):
        return command
    for k, c in enumerate(cs):
        name, args = (c["command"] or {}).get("value"), c["args"]
        outs = [r for r in c["redirects"] if r["kind"] not in ("dup", "close", "heredoc")]
        if name not in ("cat", "echo") or c["wrappers"] or c["kind"] != "top" or c["parent"] is not None or \
                c["sep"] in ("|", "|&", "&") or [r["kind"] for r in outs] not in (["write"], ["append"]) or \
                outs[0]["target_unknown"] or outs[0]["fd"] not in (None, "1") or \
                not outs[0]["target"]["value"].endswith(".md"):
            continue
        if name == "cat":
            spans = [(*r["body"], "") for r in c["redirects"] if r["kind"] == "heredoc" and r["quoted"] and not args]
        else:
            spans = [(*w["span"], "'Q'") for w in args if w["value"] is not None and w["raw"][0] in "'\""]
        if spans:
            notes[k], cuts = os.path.basename(outs[0]["target"]["lower"]), cuts + spans
    text = unquoted(cs, command)
    for k, c in enumerate(cs):
        if k in notes or c["command"] is None and not c["redirects"]:
            continue
        words = [w for w in [c["command"], *c["args"], *(r["target"] for r in c["redirects"])] if w]
        said = " ".join(w["lower"] or w["raw"].lower() for w in words)
        if file_targets(c) or c["command"] is None or not reads_only(c) and (
                feeders(cs, k, text) != [] or None in full_words(c) or any(w["value"] is None for w in words) or
                ANY_NOTE.search(said) or any(n in said for n in notes.values())):
            return command
    for start, stop, left in sorted(cuts, reverse=True) if notes else ():
        command = command[:start] + left + command[stop:]
    return command


def freed_form(data, root):
    """The text of a refused call without its harmless words (without_words) and without what it only saves to a note
    (without_notes; in a subagent's call that starts with a verdict heredoc only for a review tier), when that text
    passes decide by itself and every command of it is harmless: a read or a python script run. None for any other
    call, and when anything here fails."""
    command, sub = data["tool_input"].get("command"), bool(data.get("agent_id"))
    try:
        text = without_words(command)
        if text is None:
            return None
        verdict = sub and verdict_split(command) is not None  # its target is judged by decide below
        if not verdict or review_tier(data, root):
            text = without_notes(text)
        cs = shell_commands(text)["commands"]
        if text == command or not cs or entry_behind_name(command):
            return None
        here = guarded_folder(data.get("cwd"), root)
        if not all(harmless(cs, k, here) for k in range(verdict, len(cs))):
            return None
        asked = dict(data, tool_input=dict(data["tool_input"], command=text))
        return text if decide(asked, root, False)[0] is None else None
    except Exception:
        return None


def entry_behind_name(command):
    """True when a literal python runs the placed entry script behind an upper case assignment that stands alone: that
    file is guarded itself, and the call stays refused as it was."""
    alone = False
    for c in shell_commands(command)["commands"]:
        alone = alone or c["command"] is None and any(re.match("[A-Z]", w["raw"]) for w in c["assigns"])
        if alone and os.path.basename(script_run(c) or "").lower() == ENGINE_NAME:
            return True
    return False


def evidence_refusal(hit, tool):
    """decide's answer for a guard of evidence_hit, None for 0."""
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
    if hit == 21:
        return deny(XV_REASON), {"guard": 21, "unknown": 0}, None
    if hit == 12:
        return deny(ENGINE_REASON), {"guard": 12, "unknown": 0}, None
    if hit == 13:
        return deny(HOOK_STATE_REASON), {"guard": 13, "unknown": 0}, None
    if hit == 19:  # the state folder as the target (state_folder_token): the hook state guard, with the way through
        return deny(HOOK_STATE_FOLDER_REASON), {"guard": 13, "unknown": 0}, None
    if hit == 14:
        return deny(SEAL_REASON), {"guard": 14, "unknown": 0}, None
    if hit == 18:
        return deny(PLACED_REASON), {"guard": 18, "unknown": 0}, None
    return None


DETACHED = "run_detached"  # scripts/run_detached.py


def without_detached(command):
    """`command` with each `run_detached.py start --log LOG [--cwd DIR] [--name NAME] -- COMMAND` in it spelled as what
    it does, `<the words before it> >LOG && cd DIR && COMMAND`, so every guard reads the command, the log and the folder
    as in a plain call (`&&`, for behind `;` a folder that a command before it may keep from being reached is not
    certain). Any command of the call with the words `start` and, after it, `--` is one, whatever runs
    the script (python, `uv run`, a variable), once the call names the script. The last one alone when one before it
    has a DIR, for what follows would be read from there: decide asks the text again. None when the call has none."""
    edits = set()
    for c in shell_commands(command)["commands"] if DETACHED in command else ():
        words = [w for w in [c["command"], *c["args"]] if w]
        said = [w["value"] for w in words]
        first = said.index("start") if "start" in said else len(said)
        if "--" not in said[first:-1]:
            continue
        last, given = said.index("--", first), {}
        for w, after in zip(words[first + 1:last], words[first + 2:last + 1]):
            head, eq, rest = w["raw"].partition("=")
            quote = next((q for q in "'\"" if head.count(q) % 2), "")  # still open at the `=`
            name = re.sub("['\"]", "", head) if w["value"] is None else w["value"].partition("=")[0]
            for option in ("--log", "--cwd"):
                if len(name) > 2 and option.startswith(name):  # argparse takes a prefix
                    given[option] = quote + rest if eq else after["raw"]
        at = command.find(c["text"], *c["span"]) if "text" in c else 0  # a text a shell is given, as the call spells it
        start, stop = (at + n for n in words[last]["span"])
        if at >= 0 and command[start:stop] == words[last]["raw"]:
            log, cwd = given.get("--log"), given.get("--cwd")
            edits.add((start, stop, f">{log} && " if log else " && ", f"cd {cwd} &&" if cwd else ""))
    edits = sorted(edits)
    for start, stop, log, cwd in reversed(edits[-1:] if any(e[3] for e in edits[:-1]) else edits):
        command = command[:start] + log + cwd + command[stop:]
    return command if edits else None


def decide(data, root, free=True):
    """(output dict or None, event counters or None, lean_on) for one PreToolUse input. With `free` a Bash call that the
    evidence, settings or lean-off guard refuses passes that guard when freed_form gives a text for it."""
    tool = data.get("tool_name")
    if tool not in TOOLS:
        return None, None, None
    agent = data.get("agent_id")
    if tool == "Read" and isinstance(agent, str) and agent:  # the lean-off guard covers subagents too
        return None, None, None
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        raise ValueError("tool_input is not an object")
    if tool == "Bash" and isinstance(agent, str) and agent and not isinstance(tool_input.get("command"), str):
        raise ValueError("Bash input has no command string")  # judged() refuses it
    if tool == "Bash" and isinstance(tool_input.get("command"), str):
        try:  # what a detached run does is asked as a plain call first, then the call as it is written
            bare = without_detached(tool_input["command"])
            if bare is not None:
                refused = decide(dict(data, tool_input=dict(tool_input, command=bare)), root, free)
                if refused[0] is not None:
                    return refused
        except Exception as exc:
            if isinstance(agent, str) and agent:
                raise  # judged() refuses it
            # let out, it would end the hook and every guard with it: the call is judged as it is written
            print(f"hook_read: the reading of a detached run failed ({type(exc).__name__}: {exc})", file=sys.stderr)
    # transcripts and the exemption file are guarded whether lean mode is on or off, in subagents too
    try:
        hit = evidence_hit(tool, tool_input, root, data.get("cwd")) if tool != "Read" else 0
    except Exception as exc:  # a judgement that fails on a guarded path refuses; anything else goes on
        if guarded_text(tool, tool_input, root):
            return deny(JUDGEMENT_REASON + f" ({type(exc).__name__})"), {"guard": 3, "unknown": 0}, None
        print(f"hook_read: evidence judgement failed ({type(exc).__name__}: {exc}); the call names no guarded "
              f"path and goes on", file=sys.stderr)
        hit = 0
    freed = None
    if free and tool == "Bash" and isinstance(tool_input.get("command"), str) and (
            hit or guard_hit(tool, tool_input, root) or settings_hit(tool, tool_input, root, data.get("cwd"))):
        freed = freed_form(data, root)
        hit = 0 if freed is not None else hit
    refusal = evidence_refusal(hit, tool)
    if refusal is not None:
        return refusal
    # a subagent's background Bash is refused, lean mode on or off: the lane is not woken when it ends (order lanebg)
    if tool == "Bash" and isinstance(agent, str) and agent and tool_input.get("run_in_background"):
        return deny(SUBAGENT_BACKGROUND_REASON), {"guard": 20, "unknown": 0}, None
    sub_bash = tool == "Bash" and isinstance(agent, str) and bool(agent)
    parts = [tool_input["command"]] if sub_bash else []
    # a verdict heredoc and what follows it are judged as two calls (order hookfalse, main decision 6). In a review
    # lane's, its body is data, so the subagent guards below do not read it (main decision 17); the target path was
    # judged above
    verdict = verdict_split(parts[0]) if sub_bash else None
    if verdict is not None:
        parts = verdict[1:] if review_tier(data, root) else verdict
    # a subagent may read the lane ledger but not change it (agent_id is the only sign of a subagent call)
    if any(lanes_change(p) for p in parts):
        return deny(SUBAGENT_LANES_REASON), {"guard": 7, "unknown": 0}, None
    # only the main session records a review round, as only it adds lane rows; `review status` is a read
    if any(review_change(p) for p in parts):
        return deny(SUBAGENT_REVIEW_REASON), {"guard": 11, "unknown": 0}, None
    # only the main session seals and closes an order; a subagent may check one with --dry-run (O14 2)
    if any(dispatch_change(p) for p in parts):
        return deny(SUBAGENT_DISPATCH_REASON), {"guard": 15, "unknown": 0}, None
    # closed list (main decision 16): a guarded name in an acting place of a subagent command (acting_places); an
    # implementation tier's verdict heredoc is refused outside the scope of the seals too (E4)
    if sub_bash and closed_out(tool_input["command"], data, root) and (
            verdict is not None and implementation_tier(data, root) or
            seal_scope(tool_input["command"], data.get("cwd"), root)):
        return deny(closed_refusal(tool_input["command"], data, root)), {"guard": 14, "unknown": 0}, None
    # a verdict is the review lane's: an implementation tier does not write one with Write or Edit (decision 12)
    if tool in ("Write", "Edit") and isinstance(agent, str) and agent \
            and writes_verdict(tool_input, root, data.get("cwd")) and implementation_tier(data, root):
        return deny(VERDICT_REASON), {"guard": 16, "unknown": 0}, None
    # the context stop hook's settings are guarded whether lean mode is on or off, in subagents too
    section = settings_hit(tool, tool_input, root, data.get("cwd"), freed) if tool != "Read" else None
    if section is not None:
        plain, bash = SECTION_REASONS[section]
        if tool != "Bash" and not same_path(tool_input["file_path"], str(user_layer(root))):  # its older name
            rules = load_sibling("rules_layer")
            plain = plain.replace(rules.NEW_NAME, rules.LEGACY_NAME)
        return deny(bash if tool == "Bash" else plain), {"guard": 2, "unknown": 0}, None
    if tool != "Read" and (freed is not None or not guard_hit(tool, tool_input, root)):
        # asked last, so a call another guard refuses keeps its reason (order recdel)
        if sub_bash and records_wipe(tool_input["command"], data, root):
            return deny(RECORDS_WIPE_REASON), {"guard": 22, "unknown": 0}, None
        if tool == "Bash" and freed is None:  # a freed call was asked in the text that passed (order guardhole)
            try:
                hit = evidence_hit(tool, tool_input, root, data.get("cwd"), last=True)
            except Exception as exc:
                if guarded_text(tool, tool_input, root):
                    return deny(JUDGEMENT_REASON + f" ({type(exc).__name__})"), {"guard": 3, "unknown": 0}, None
                print(f"hook_read: evidence judgement failed ({type(exc).__name__}: {exc}); the call names no guarded "
                      f"path and goes on", file=sys.stderr)
                hit = 0
            refusal = evidence_refusal(hit, tool)
            if refusal is not None:
                return refusal
        reason = install_refusal(tool_input["command"], data.get("cwd"), root) if tool == "Bash" and free else None
        if reason is not None:
            return deny(reason), {"guard": 23, "unknown": 0}, None
        return None, None, None
    cwd, session = data.get("cwd"), data.get("session_id")
    status = load_sibling("devenv_state").lean_status(cwd, session if isinstance(session, str) else None,
                                                      root=root, strict=True)
    unknown = status.get("scope") == "unknown"
    if tool != "Read":  # the lean-off guard holds whether lean mode is on, off or unreadable
        return deny(BASH_GUARD_REASON if tool == "Bash" else GUARD_REASON), {"guard": 1, "unknown": 0}, \
            status.get("on")
    if not unknown and status.get("on") is not True:
        return None, None, False
    out, counters = read_decision(tool_input, cwd, root, session)
    if not unknown:
        return out, counters, True
    # an unreadable state is judged as on (breaking the file must not end lean mode), with the notice as before
    message = (f"[devenv] lean mode state unreadable ({status.get('error')}); this Read call was judged as if lean "
               f"mode were on.")
    return dict(out or {}, systemMessage=message), dict(counters or {"guard": 0}, unknown=1), None


def main(argv=None):
    try:
        parser = Parser(prog="hook_read.py", description="devenv PreToolUse hook (Read, Write, Edit, Bash)")
        parser.add_argument("--root", default=None, help="state and ~/.claude stand-in for tests and replay")
        args = parser.parse_args(argv)
    except ArgumentError as exc:
        print(f"hook_read: {exc}", file=sys.stderr)
        return 1
    try:
        load_sibling("devenv_state").utf8_stdin()
    except Exception:  # input preparation must not end the hook, so the plain read goes on and judged() keeps a subagent call closed
        pass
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
        out, counters, lean_on = judged(data, args.root)
    except ValueError as exc:
        print(f"hook_read: unexpected input ({exc}); call passed unchecked", file=sys.stderr)
        return 1
    if out is None:
        note_lane_file(data, args.root)
    if counters is not None:
        load_sibling("events").record("read_deny", lean_on=lean_on, root=args.root, **counters)
    if out is not None:
        # ASCII escapes: a character the stdout encoding cannot write (a lone surrogate from a file name, a narrow locale) must not end the hook and drop the decision
        print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
