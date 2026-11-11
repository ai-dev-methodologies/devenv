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
  (the section is compared before and after; other sections pass), and so is a Bash command whose normalized
  text names `devenv.local` and holds a word of that section (`context-guard`, `block`, `warn`, `off`,
  `window`, `max-blocks`). The user edits that section by hand; the hook never sees an editor. Not caught
  (accepted limit, like the lean-off guard): a shell that replaces the file without those words (`cp`, `mv`),
  names built at run time, and tools other than Write, Edit and Bash. Recorded with counter `guard` 2.

- Evidence guard (lean mode on or off, main thread and subagents): session transcripts and the review exemption
  file are evidence the engine's checks rely on, so a tool call may not change them.
  - Transcripts: a Write or Edit of a `.jsonl` file under the projects folder (~/.claude/projects/, subagent
    transcripts included), and a Bash command that writes to that folder: a redirection (`>`, `>>`) or `tee` onto
    it, `sed -i`, `cp`/`mv`/`install`/`ln` with it as the target, `rm`, `truncate`, `shred`, `find ... -delete`, or a
    python, node, perl or ruby run whose text names the folder and a write word (write, append, unlink, remove,
    rename, replace, truncate, rmtree). The Bash path must name a `.jsonl` file, a glob, or a folder (a path with
    no file extension), so a memory note (`.md`) under the projects folder passes. Reading passes.
  - Exemption file: a Write or Edit of `<improve_root>/state/review-exemptions.tsv` (improve_root from `## paths`
    of the user layer and the main worktree's project layer, for the repository holding the path), and a Bash
    command that writes to a path named `review-exemptions.tsv` in the ways above. The engine's `exempt-record`
    command names no such path, so it passes.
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
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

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
    """True when two absolute paths name the same file (existing files by identity, else by text)."""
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
GUARD_WORDS = re.compile(r"(?<![\w-])(context-guard|block|warn|off|window|max-blocks)(?![\w-])")
SETTINGS_REASON = ("[devenv] Denied: the `## context-guard` section of the user rules file ~/.claude/devenv.local.md "
                   "sets the context stop hook and belongs to the user, so a tool call may not create, change or "
                   "remove it. Ask the user to edit that section by hand. Other sections of the file can still be "
                   "edited.")
BASH_SETTINGS_REASON = (SETTINGS_REASON + " This command was judged to edit it: it names devenv.local together with "
                        "a word of that section.")


def guard_section(text):
    """The non-blank lines of the `## context-guard` section outside fences (stripped), or None when absent."""
    rules = load_sibling("rules_layer")
    found, fenced, current = None, False, None
    for ln in text.splitlines():
        if ln.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced and ln.startswith("## "):
            current = rules.section_id(ln[3:].strip(), (GUARD_SECTION,))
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


def settings_hit(tool, tool_input, root):
    """True when the call would create, change or remove the `## context-guard` section of the user layer."""
    if tool == "Bash":
        command = tool_input.get("command") or ""
        text = normalized(re.sub(r"\\[ntr]", " ", command))  # printf/echo escapes separate words too
        return "devenv.local" in text and GUARD_WORDS.search(text) is not None
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not same_path(path, str(user_layer(root))):
        return False
    before = file_text(path)
    if tool == "Write":
        after = tool_input.get("content")
        after = after if isinstance(after, str) else ""
    else:
        old, new = tool_input.get("old_string"), tool_input.get("new_string")
        if not isinstance(old, str) or not isinstance(new, str) or not old or old not in before:
            return False  # the edit itself fails
        after = before.replace(old, new) if tool_input.get("replace_all") is True else before.replace(old, new, 1)
    return guard_section(before) != guard_section(after)


TRANSCRIPT_REASON = ("[devenv] Denied: Session transcripts are evidence; a tool call may not change them. Reading "
                     "them is allowed.")
BASH_TRANSCRIPT_REASON = (TRANSCRIPT_REASON + " This command was judged to write under ~/.claude/projects/: it names "
                          "that folder with a write (a redirection, tee, sed -i, cp or mv onto it, rm, truncate, or a "
                          "script with a write word).")
LEDGER_NAME = "review-exemptions.tsv"
LEDGER_REASON = ("[devenv] Denied: the review round exemption file is written only by the engine. Write exemption rows "
                 "with the exempt-record command. It runs as `~/.claude/scripts/devenv_engine.py exempt-record ...` "
                 "after the user's yes.")
WRITE_COMMANDS = {"rm", "truncate", "shred", "unlink", "tee"}
TARGET_COMMANDS = {"cp", "mv", "install", "ln", "rsync"}
INTERPRETERS = re.compile(r"(?<![\w-])(python[0-9.]*|node|perl|ruby)(?![\w-])")
WRITE_WORDS = re.compile(r"write|append|unlink|remove|rename|replace|truncate|rmtree")
REDIRECT = re.compile(r"(?:^|[^<>-])>>?\|?\s*([^\s;&|<>()]+)")
SEGMENT_BREAK = re.compile(r"&&|\|\||[;|&\n]")
PREFIX_WORDS = {"sudo", "command", "env", "nohup", "xargs", "exec", "time", "nice"}


def writes_to(command, matches):
    """True when a Bash command writes to a path `matches(token)` accepts (the text is normalized first)."""
    text = normalized(re.sub(r"\\[ntr]", " ", command))
    if any(matches(m.group(1)) for m in REDIRECT.finditer(text)):
        return True
    for seg in SEGMENT_BREAK.split(text):
        words = seg.split()
        while words and (words[0] in PREFIX_WORDS or re.match(r"^\w+=", words[0])):
            words = words[1:]
        if not words or not any(matches(w) for w in words[1:]):
            continue
        cmd, args = os.path.basename(words[0]), words[1:]
        plain = [a for a in args if not a.startswith("-")]
        if cmd in WRITE_COMMANDS:
            return True
        if cmd in TARGET_COMMANDS and plain and matches(plain[-1]):
            return True
        if cmd == "sed" and any(a.startswith("-i") or a.startswith("--in-place") for a in args):
            return True
        if cmd == "dd" and any(a.startswith("of=") and matches(a) for a in args):
            return True
        if cmd == "find" and ("-delete" in args or "-exec" in args):
            return True
    return bool(INTERPRETERS.search(text)) and WRITE_WORDS.search(text) is not None and any(
        matches(w) for w in re.split(r"[\s()\[\]=+]+", text))


def projects_dir(root):
    return claude_dir(root) / "projects"


def transcript_token(root):
    needles = (".claude/projects", str(projects_dir(root)).lower())

    def matches(token):
        if not any(n in token for n in needles):
            return False
        tail = token.rstrip("/").rsplit("/", 1)[-1]
        return ".jsonl" in token or "*" in token or not re.search(r"\.[a-z0-9]{1,8}$", tail)
    return matches


def ledger_files(path, root):
    """The exemption file paths for the repository that holds `path`: from its main worktree and its own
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
    rel = Path(values["improve_root"][0]) / "state" / LEDGER_NAME
    return [str(base / rel), str(top / rel)]


def evidence_hit(tool, tool_input, root):
    """3 for a change to a session transcript, 4 for a change to the review exemption file, else 0."""
    if tool == "Bash":
        command = tool_input.get("command") or ""
        if writes_to(command, transcript_token(root)):
            return 3
        return 4 if writes_to(command, lambda token: LEDGER_NAME in token) else 0
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not path:
        return 0
    if path.lower().endswith(".jsonl") and inside(path, str(projects_dir(root))):
        return 3
    if os.path.basename(path).lower() == LEDGER_NAME and any(same_path(path, f) for f in ledger_files(path, root)):
        return 4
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
    hit = evidence_hit(tool, tool_input, root) if tool != "Read" else 0
    if hit == 3:
        return deny(BASH_TRANSCRIPT_REASON if tool == "Bash" else TRANSCRIPT_REASON), {"guard": 3, "unknown": 0}, None
    if hit == 4:
        return deny(LEDGER_REASON), {"guard": 4, "unknown": 0}, None
    # the context stop hook's settings are guarded whether lean mode is on or off, in subagents too
    if tool != "Read" and settings_hit(tool, tool_input, root):
        return deny(BASH_SETTINGS_REASON if tool == "Bash" else SETTINGS_REASON), {"guard": 2, "unknown": 0}, None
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
