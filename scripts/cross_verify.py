#!/usr/bin/env python3
"""The two reviewers of /devenv:cross-verify: the model and effort of the Claude lane and of the codex lane.

Each of the four fields (claude model, claude effort, codex model, codex effort) is resolved on its own, the first
layer that gives it wins: the call's flags, then the user layer, then the engine defaults (ENGINE_DEFAULTS,
the one place in this file that names a model). The user layer is `## cross-verify` in ~/.claude/devenv.local.md;
the older file name and the project's .claude/devenv.local.md are never read (a project section is reported by the
rules layer as outside the override points). Every key is optional; a missing key leaves its field to the engine
default.

  ## cross-verify
  claude-models: <name>, <name>   the candidates, one to five distinct names; the first is the lane's default
  claude-effort: <effort>         low, medium, high, xhigh or max
  codex-models: <name>, <name>    the same, for the codex lane
  codex-effort: <effort>          one lowercase word
  codex-reads: <pattern>, ...     files outside the work folder the codex lane may read; `none` for no file

A model named by the call must be one of its lane's candidates, compared as written; without the `*-models` key the
one candidate is the engine default. The grammar of a name and of an effort is the one of cross_critic.py.
The codex lane also knows a family name, `astra` (FAMILY, split off its engine default): the newest release of that
family which the tool's own model list shows. It is the lane's default without `codex-models`, and it may stand among
the candidates and in the call; it is replaced before they are compared, a repeated candidate is then listed once, and
resolve prints the release, which is the name to hand to the runner or the tool. The list is models_cache.json in
`--home`/.codex, else in CODEX_HOME (empty is unset), else in ~/.codex: what the tool last fetched, in a file it does
not document, so a run that continues an interrupted one takes the newest release of that later moment. Only listed
`<prefix>-<release>-astra` names count, releases compared as numbers. When the list gives none, the engine default
name is used and one `WARNING:` line says why. An exact name stays as written: a newer release does not move it.
`codex-reads` replaces the engine default CODEX_READS_DEFAULT (the empty list) as a whole. Its grammar: `none`, or 1
to 10 comma-separated patterns, each starting with `~/`, whose first part after `~/` has no glob, with at least three
parts, no `..`, no empty part and no `**`; `*` matches inside one part only. resolve checks the grammar only.

Two functions judge what the codex lane read; the command that calls them is not in this file yet:
  judge_command_text(text, work_folder, home, stem, output_folder, allow_patterns, stage) reads one shell command
    text by the closed tables below and returns (simple command count, judged paths, findings); it opens no file.
    An argument of the wrong form raises ValueError and nothing is judged: text and a non-empty stem are str, the
    three folders are str paths starting with / (the work folder is not /), allow_patterns is a tuple of patterns of
    the `codex-reads` grammar and stage is 1, 2, 3, 5 or 6. A `cd` that would make more than MAX_BASES working
    folders for the paths after it is hidden.
  read_allow_patterns(home) returns (patterns, "user" | "engine") from the user layer's `codex-reads` only. With
    home None the home folder is account_home(), the account's own; a HOME naming another folder stops it (exit 1).

CLI (`--home DIR` replaces the home folder, for tests; no help flag, so every stdout is the three lines or empty).
The script writes no file of its own; a run may leave bytecode caches of the scripts it loads in scripts/__pycache__.
  cross_verify.py resolve [--claude-model M] [--claude-effort E] [--codex-model M] [--codex-effort E]
    exit 0, three lines on stdout:
      claude model=<M> effort=<E> model-from=<call|user|engine> effort-from=<call|user|engine>
      codex model=<M> effort=<E> model-from=<call|user|engine> effort-from=<call|user|engine>
      candidates claude=<M1,M2> codex=<M1>
    warnings (unknown or repeated keys, a model list that gives no release) go to stderr.
Exit: 0 resolved · 1 the user file is unreadable, not UTF-8 or a symbolic link (`error: ...`) · 2 a call value is
refused (`refused: ...`) or the command line is wrong · 3 the user section is invalid (`invalid: <key>: ...`).
The checks run in that order: the user file, the user section, then the call. On any exit but 0 stdout is empty.
"""
from __future__ import annotations

import argparse
import fnmatch
import importlib.util
import json
import os
import posixpath
import re
import stat
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent


def load_cross_critic():
    """cross_critic.py by its path (an isolated run does not put this folder on sys.path)."""
    spec = importlib.util.spec_from_file_location("devenv_cross_verify_cross_critic", SCRIPTS / "cross_critic.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CRITIC = load_cross_critic()
SECTION = "cross-verify"
TOOL = CRITIC.TOOL
LANES = ("claude", TOOL)
ENGINE_DEFAULTS = {"claude": {"model": "opus", "effort": "xhigh"}, TOOL: {"model": "gpt-6.3-astra", "effort": "medium"}}
CODEX_PREFIX, _, FAMILY = ENGINE_DEFAULTS[TOOL]["model"].split("-")  # <prefix>-<release>-<family>
RELEASE_RE = re.compile(re.escape(CODEX_PREFIX) + r"-([0-9]+(?:\.[0-9]+)*)-" + re.escape(FAMILY))
READS_KEY = f"{TOOL}-reads"
KEYS = tuple(f"{lane}-{field}" for lane in LANES for field in ("models", "effort")) + (READS_KEY,)
MAX_CANDIDATES = 5
MAX_READS = 10
CODEX_READS_DEFAULT = ()
EXIT_OK, EXIT_FAIL, EXIT_REFUSED, EXIT_INVALID = 0, 1, 2, 3

# --- the tables of judge_command_text (a closed set: anything not named here is not accepted) ----------------------
STAGES = (1, 2, 3, 5, 6)
# Each accepted `cd` may double the working folders a later relative path is judged from; a `cd` that would make more
# than this many is hidden. Ceiling: 2**6, six `cd ./<name>` in a row (common use has one or two). Raise it only when
# a real log shows a longer accepted run of `cd`s, keeping the judge linear in the text.
MAX_BASES = 64
# The characters each quoting keeps as written in bash 3.2 and zsh 5.9 alike (checked by running both shells); any
# other character hides the word. Outside quotes `=` is kept too, but only where literal() says.
UNQUOTED_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-/+,:@%")
DOUBLE_CHARS = UNQUOTED_CHARS | frozenset("= *?[]{}~#^()<>|;&'")
SINGLE_CHARS = (DOUBLE_CHARS - frozenset("'")) | frozenset("$\\!\"`")
OPERATOR_CHARS = ";&|<>"
SEPARATORS = (";", "&&", "||", "|")
KEYWORDS = ("if", "then", "else", "elif", "fi", "!")
LOOP_WORDS = ("for", "foreach", "while", "until", "select", "repeat", "case", "function", "coproc")
INTERPRETERS = frozenset(("python", "python2", "python3", "node", "nodejs", "deno", "bun", "ruby", "perl", "php", "lua",
                          "awk", "gawk", "nawk", "bash", "sh", "zsh", "dash", "ksh", "fish", "csh", "tcsh", "osascript",
                          "env", "xargs", "eval", "exec", "source", ".", "command", "builtin", "nohup", "time", "sudo",
                          "nice", "timeout", "watch"))
# The four known redirections: (operator, fd before it, target as written) -> "null" (not judged) or "path" (the
# target of `<` is judged as a path; its key holds "" for any target).
REDIRECT_FORMS = {(">", "", "/dev/null"): "null", (">", "2", "/dev/null"): "null", (">&", "2", "1"): "null",
                  ("<", "", ""): "path"}
NUMBER, ANY = re.compile(r"[0-9]+"), re.compile(r".+", re.S)
SED_SCRIPT = re.compile(r"(?:[0-9]+|\$)(?:,(?:[0-9]+|\$))?p(?:;(?:[0-9]+|\$)(?:,(?:[0-9]+|\$))?p)*")
# name -> (known flags {flag: value pattern or None}, flags that hide a path in their value, how the positional words
# are read, a pattern of more known flags or None). Positional forms: paths (every one is a path; none reads standard
# input or lists the folder), search (rg/grep: the first is the pattern unless --files or -e), sed (the first is a
# print script of SED_SCRIPT), words (echo/printf: every one is judged as a path), none / sets (a filter of standard
# input: no positional word / exactly two sets).
READ_COMMANDS = {
    "cat": ({"-n": None, "-b": None, "-s": None}, (), "paths", None),
    "nl": ({"-ba": None}, (), "paths", None),
    "sed": ({"-n": None}, ("-e", "-f", "-i"), "sed", None),
    "head": ({"-n": NUMBER, "-c": NUMBER}, (), "paths", re.compile(r"-[0-9]+")),
    "tail": ({"-n": NUMBER, "-c": NUMBER}, (), "paths", re.compile(r"-[0-9]+")),
    "wc": ({"-l": None, "-c": None, "-w": None, "-m": None}, (), "paths", None),
    "ls": ({"-l": None, "-a": None, "-la": None, "-al": None, "-1": None}, (), "paths", None),
    "rg": ({"-n": None, "-i": None, "-F": None, "-l": None, "-c": None, "-w": None, "-S": None, "--hidden": None,
            "--no-ignore": None, "-g": ANY, "-e": ANY, "--files": None},
           ("-f", "--file", "--ignore-file", "--pre", "--pre-glob", "-z"), "search", None),
    "grep": ({"-n": None, "-i": None, "-F": None, "-E": None, "-l": None, "-c": None, "-w": None, "-r": None,
              "-H": None, "-h": None, "-e": ANY}, ("-f",), "search", re.compile(r"--include=.+", re.S)),
    "diff": ({"-u": None, "-q": None}, (), "paths", None),
    "shasum": ({"-a": re.compile(r"256")}, ("-c",), "paths", None),
    "sha256sum": ({"-a": re.compile(r"256")}, ("-c",), "paths", None),
    "[": ({"-f": None, "-d": None, "-e": None, "-s": None, "-r": None}, (), "paths", None),
    "test": ({"-f": None, "-d": None, "-e": None, "-s": None, "-r": None}, (), "paths", None),
    "pwd": ({}, (), "none", None),
    "echo": ({}, (), "words", None),
    "printf": ({}, (), "words", None),
    "sort": ({"-n": None, "-r": None, "-u": None}, (), "none", None),
    "uniq": ({"-c": None}, (), "none", None),
    "cut": ({"-d": re.compile(r".", re.S), "-f": re.compile(r"[0-9]+(?:[,-][0-9]+)*")}, (), "none", None),
    "tr": ({}, (), "sets", None),
}


class Failure(Exception):
    """A run that prints nothing on stdout: the exit code and the stderr lines."""

    def __init__(self, code: int, lines: list[str]):
        super().__init__(lines[0])
        self.code, self.lines = code, lines


def effort_error(lane: str, value: str) -> str | None:
    """Why `value` is not an effort of `lane`, or None."""
    if lane == "claude":
        return None if value in CRITIC.CLAUDE_EFFORTS else f"not one of {', '.join(CRITIC.CLAUDE_EFFORTS)}"
    return None if CRITIC.TOOL_EFFORT_RE.fullmatch(value) else "not one lowercase word"


def candidates_of(raw: str) -> tuple[list[str], str | None]:
    """(candidates, None) or ([], why) for a `*-models` value."""
    names = [item.strip() for item in raw.split(",")]
    for name in names:
        if not name:
            return [], "an empty item"
        if not CRITIC.MODEL_RE.fullmatch(name):
            return [], f"{name!r} is not one model name"
    if len(names) > MAX_CANDIDATES:
        return [], f"{len(names)} candidates (at most {MAX_CANDIDATES})"
    if len(set(names)) != len(names):
        return [], "a candidate is given twice"
    return names, None


def reads_of(raw: str) -> tuple[tuple, str | None]:
    """(patterns, None) or ((), why) for a `codex-reads` value; resolve and read_allow_patterns share this check."""
    if raw == "none":
        return (), None
    items = [item.strip() for item in raw.split(",")]
    if len(items) > MAX_READS:
        return (), f"{len(items)} items (at most {MAX_READS})"
    for item in items:
        parts = item.split("/")[1:]
        if not item:
            return (), "an empty item"
        if not item.startswith("~/"):
            return (), f"{item!r} does not start with ~/"
        if "**" in item:
            return (), f"{item!r} has **"
        if ".." in parts or "" in parts:
            return (), f"{item!r} has .. or an empty part"
        if any(ch in parts[0] for ch in "*?["):
            return (), f"{item!r}: the first part after ~/ has a glob"
        if len(parts) < 3:
            return (), f"{item!r} has fewer than three parts after ~/"
    return tuple(items), None


def user_values(home: Path | None) -> tuple[dict, list[str]]:
    """({key: raw value}, warnings) from the user layer section. Raises Failure (exit 1)."""
    path = CRITIC.user_path(home)
    try:  # one lstat: Path.exists and is_symlink read some OSErrors as False, and which ones depends on the version
        mode = os.lstat(path).st_mode
    except (FileNotFoundError, NotADirectoryError):
        return {}, []
    except OSError:
        raise Failure(EXIT_FAIL, [f"error: user rules file unreadable: {path}"]) from None
    if stat.S_ISLNK(mode):
        raise Failure(EXIT_FAIL, [f"error: user rules file is a symbolic link: {path}"])
    try:
        found = CRITIC.load_rules_layer().section_lines(path, SECTION)
    except (OSError, UnicodeDecodeError):
        raise Failure(EXIT_FAIL, [f"error: user rules file unreadable: {path}"]) from None
    values, warns = {}, []
    for key, raw, _ in found:
        if key not in KEYS:
            warns.append(f"WARNING: {SECTION} unknown key in {path}: {key}")
            continue
        if key in values:
            warns.append(f"WARNING: {SECTION} {key} given twice in {path}; the last one is used")
        values[key] = raw
    return values, warns


def account_home():
    """The home folder of the account that runs this process, from the account database. Raises Failure (exit 1)
    where there is no account database, and when HOME names another folder, so that a HOME set for one command
    cannot move the user layer the allow list is read from."""
    try:
        import pwd  # here, not at the top: resolve still runs where there is no pwd module
    except ImportError:
        raise Failure(EXIT_FAIL, ["error: the account home folder cannot be read on this platform"]) from None
    account = pwd.getpwuid(os.getuid()).pw_dir
    if posixpath.normpath(account) != posixpath.normpath(str(Path.home())):
        raise Failure(EXIT_FAIL, ["error: HOME names another folder than the account home folder"])
    return Path(account)


def read_allow_patterns(home):
    """(patterns, allow_from) of the reads outside the work folder judge_command_text admits: the user layer's
    `codex-reads` ("user"), else CODEX_READS_DEFAULT ("engine"). Only the user file is opened, never the project
    layer; with home None it is the one of account_home(). Raises Failure: exit 1 for an unreadable user file or a
    HOME that is not the account home folder, exit 3 for a value outside the grammar."""
    values, _ = user_values(account_home() if home is None else home)
    if READS_KEY not in values:
        return CODEX_READS_DEFAULT, "engine"
    patterns, why = reads_of(values[READS_KEY])
    if why:
        raise Failure(EXIT_INVALID, [f"invalid: {READS_KEY}: {why}"])
    return patterns, "user"


def newest_release(home: Path | None) -> tuple[str, list[str]]:
    """(the newest FAMILY release in the tool's model list, warnings); the engine default name and one warning when
    the list gives none. The file is only read, the tool is never run, and no content of it ends the run."""
    moved = os.environ.get(f"{TOOL.upper()}_HOME") if home is None else None
    folder = Path(moved) if moved else (Path.home() if home is None else Path(home)) / f".{TOOL}"
    path, fallback = folder / "models_cache.json", ENGINE_DEFAULTS[TOOL]["model"]
    releases, why = [], "is not a file"
    try:
        if path.is_file():  # a missing file, a folder or a pipe (whose read would block) is not opened
            why = f"lists no {FAMILY} release"
            data = json.loads(path.read_text(encoding="utf-8"))
            models = data.get("models") if isinstance(data, dict) else None
            for item in models if isinstance(models, list) else ():
                slug = item.get("slug") if isinstance(item, dict) and item.get("visibility") == "list" else None
                match = isinstance(slug, str) and CRITIC.MODEL_RE.fullmatch(slug) and RELEASE_RE.fullmatch(slug)
                if match:  # MODEL_RE first: it keeps a release number short enough for int()
                    releases.append((tuple(int(part) for part in match[1].split(".")), slug))
    except (OSError, ValueError, RecursionError) as exc:  # ValueError: not UTF-8, not JSON, a too long number
        why = f"cannot be read ({type(exc).__name__})"
    if releases:
        return max(releases)[1], []
    return fallback, [f"WARNING: {TOOL} model list {path} {why}; using {fallback}"]


def model_names(names: list, home: Path | None) -> tuple[list, list[str]]:
    """(codex model names with FAMILY replaced by newest_release, warnings); every other item stays as it is, and the
    list is read only when FAMILY is among them."""
    if FAMILY not in names:
        return names, []
    newest, warns = newest_release(home)
    return [newest if name == FAMILY else name for name in names], warns


def resolve(home: Path | None, call: dict) -> tuple[list[str], list[str]]:
    """(stdout lines, warnings) for the call's values {(lane, "model" | "effort"): value or None}.
    Raises Failure; its lines come before the warnings."""
    values, warns = user_values(home)
    candidates, invalid = {}, []
    for lane in LANES:
        key = f"{lane}-models"
        if key in values:
            candidates[lane], why = candidates_of(values[key])
            if why:
                invalid.append(f"invalid: {key}: {why}")
        else:
            candidates[lane] = [FAMILY if lane == TOOL else ENGINE_DEFAULTS[lane]["model"]]
        key = f"{lane}-effort"
        why = effort_error(lane, values[key]) if key in values else None
        if why:
            invalid.append(f"invalid: {key}: {values[key]!r} is {why}")
    why = reads_of(values[READS_KEY])[1] if READS_KEY in values else None
    if why:
        invalid.append(f"invalid: {READS_KEY}: {why}")
    if invalid:
        raise Failure(EXIT_INVALID, invalid + warns)
    asked = {lane: call[(lane, "model")] for lane in LANES}
    (*names, asked[TOOL]), more = model_names(candidates[TOOL] + [asked[TOOL]], home)
    candidates[TOOL], warns = list(dict.fromkeys(names)), warns + more
    out, refused = [], []
    for lane in LANES:
        model, model_from = candidates[lane][0], ("user" if f"{lane}-models" in values else "engine")
        given = call[(lane, "model")]
        if given is not None:
            if asked[lane] in candidates[lane]:
                model, model_from = asked[lane], "call"
            else:
                refused.append(f"refused: {lane} model {given} is not a candidate ({','.join(candidates[lane])})")
        effort, effort_from = ENGINE_DEFAULTS[lane]["effort"], "engine"
        if f"{lane}-effort" in values:
            effort, effort_from = values[f"{lane}-effort"], "user"
        given = call[(lane, "effort")]
        if given is not None:
            why = effort_error(lane, given)
            if why:
                refused.append(f"refused: {lane} effort {given} is {why}")
            else:
                effort, effort_from = given, "call"
        out.append(f"{lane} model={model} effort={effort} model-from={model_from} effort-from={effort_from}")
    if refused:
        raise Failure(EXIT_REFUSED, refused + warns)
    out.append("candidates " + " ".join(f"{lane}={','.join(candidates[lane])}" for lane in LANES))
    return out, warns


# --- judge_command_text ----------------------------------------------------------------------------------------------
class Word:
    """One word of a command text: its characters with their quoting ("u" outside quotes, "d" double, "s" single) and
    their index in the text."""

    def __init__(self, start):
        self.start = self.end = start
        self.raw = ""
        self.parts = []
        self.reopened = False  # a `''` inside the word

    @property
    def value(self):
        return "".join(ch for ch, _, _ in self.parts)

    @property
    def home(self):
        """True when the word starts with an unquoted `~` alone or `~/`, which zsh reads as the home folder."""
        lead = [(ch, quote) for ch, quote, _ in self.parts[:2]]
        return lead[:1] == [("~", "u")] and (len(lead) == 1 or lead[1] == ("/", "u"))


class Operator:
    """A run of the operator characters `;&|<>` outside quotes, as written."""

    def __init__(self, start, text):
        self.start, self.text = start, text


class Command:
    """One simple command: its words, its redirections (operator, the digits before it, its target word or None), the
    separators before and after it, and whether a keyword stood in its command position (a condition)."""

    def __init__(self, at, before):
        self.at, self.before, self.after = at, before, None
        self.words, self.redirects, self.guarded = [], [], False


def scan(text):
    """(tokens, closed): the words and operators of a command text split as zsh splits them, each character of a word
    kept with its quoting; closed is False when a quote is left open."""
    tokens, word, i, closed_at, closed = [], None, 0, -2, True
    while i < len(text):
        ch = text[i]
        if ch in " \t\n":
            word, i = None, i + 1
            continue
        if ch in OPERATOR_CHARS:
            j = i
            while j < len(text) and text[j] in OPERATOR_CHARS:
                j += 1
            tokens.append(Operator(i, text[i:j]))
            word, i = None, j
            continue
        if word is None:
            word = Word(i)
            tokens.append(word)
        if ch in "'\"":
            end = text.find(ch, i + 1)
            if end < 0:
                closed = False
                break
            word.reopened = word.reopened or (ch == "'" and closed_at == i - 1)
            quote = "s" if ch == "'" else "d"
            word.parts.extend((c, quote, k) for k, c in enumerate(text[i + 1:end], i + 1))
            closed_at = end if ch == "'" else closed_at
            i = end + 1
        else:
            word.parts.append((ch, "u", i))
            i += 1
        word.end = i
    for token in tokens:
        if isinstance(token, Word):
            token.raw = text[token.start:token.end]
    return tokens, closed


def literal(word, text):
    """True when the quoting keeps every character of the word as written (UNQUOTED_CHARS, DOUBLE_CHARS,
    SINGLE_CHARS); the home `~` at its head is read as the home folder. Outside quotes `=` is kept only when it is not
    the first character of the unquoted word and the character right before it is neither a quote, `=` nor `:`."""
    if word.reopened:  # zsh's RC_QUOTES reads `''` as one `'`
        return False
    for n, (ch, quote, at) in enumerate(word.parts):
        if quote == "s":
            kept = ch in SINGLE_CHARS
        elif quote == "d":
            kept = ch in DOUBLE_CHARS
        elif n == 0 and word.home:
            kept = True
        else:
            kept = ch in UNQUOTED_CHARS or (ch == "=" and n > 0 and text[at - 1] not in "'\"=:")
        if not kept:
            return False
    return True


def split(tokens, found):
    """The simple commands of the tokens. The separators of SEPARATORS split them (another operator without `<` or `>`
    hides the text and splits too); a keyword counts only in a command position; a redirection takes the digits right
    before it and the word after it."""
    commands = [Command(0, None)]
    k = 0
    while k < len(tokens):
        token, command = tokens[k], commands[-1]
        k += 1
        if isinstance(token, Word):
            if token.raw in KEYWORDS and not command.words and not command.redirects:
                command.guarded = True
            else:
                command.words.append(token)
        elif "<" in token.text or ">" in token.text:
            fd = ""
            if command.words and command.words[-1].end == token.start and NUMBER.fullmatch(command.words[-1].raw):
                fd = command.words.pop().raw
            target = tokens[k] if k < len(tokens) and isinstance(tokens[k], Word) else None
            k += target is not None
            command.redirects.append((token, fd, target))
        else:
            if token.text not in SEPARATORS:
                found.append((token.start, ("hidden", "expansion")))
            command.after = token.text
            commands.append(Command(token.start, token.text))
    return commands


def redirect_form(operator, fd, target):
    """"null" (not judged), "path" (the target is judged as a path) or None (hidden) for a redirection: the operator
    and its target as written, and the digits right before the operator."""
    if target is None:
        return None
    return REDIRECT_FORMS.get((operator, fd, "" if operator == "<" else target))


def fold(path):
    """`path` with `/private/tmp` and `/private/var` spelled `/tmp` and `/var` (one folder each on macOS)."""
    for alias in ("/private/tmp", "/private/var"):
        if path == alias or path.startswith(alias + "/"):
            return path[len("/private"):]
    return path


def within(path, root):
    """True when `path` is `root` or under it, compared part by part."""
    return path == root or path.startswith(root.rstrip("/") + "/")


def pattern_matches(path, pattern):
    """True when `path` (spelled `~/...`) matches the allow pattern part by part: `*` never matches across a `/`."""
    parts, wanted = path.split("/"), pattern.split("/")
    return len(parts) == len(wanted) and all(fnmatch.fnmatchcase(p, w) for p, w in zip(parts, wanted))


def s1_named(text, words, stem):
    """True when the command text names `<stem>-xv-claude-1.md`, as written or with its words unquoted and joined
    (case ignored: the file system ignores it)."""
    name = f"{stem}-xv-claude-1.md".lower()
    return name in text.lower() or name in " ".join(word.value for word in words).lower()


class Judgement:
    """One judge_command_text call: the folders (normalized, aliases folded), the working folders a command may run
    in after accepted `cd`s, and the findings and paths with their index in the text."""

    def __init__(self, text, work_folder, home, stem, output_folder, allow_patterns):
        self.text, self.stem, self.patterns = text, stem, tuple(allow_patterns)
        self.work = fold(posixpath.normpath(str(work_folder)))
        self.home = fold(posixpath.normpath(str(home)))
        self.output = fold(posixpath.normpath(str(output_folder)))
        self.bases = [self.work]
        self.found, self.paths = [], []

    def shown(self, path):
        """`path` with the home folder spelled `~`."""
        if self.home != "/" and within(path, self.home):
            return "~" + path[len(self.home):]
        return path

    def excluded(self, path):
        """True when an allow pattern has no effect on `path`: the output folder, ~/.claude/, a `<stem>-xv-` name and
        the tool's session folders, compared in lowercase (the file system ignores case)."""
        case = str.lower
        path = case(path)
        if within(path, case(self.output)):
            return True
        if within(path, case(self.home + "/.claude")):
            return True
        if posixpath.basename(path).startswith(case(self.stem + "-xv-")):
            return True
        sessions, archived = f"{self.home}/.{TOOL}/sessions", f"{self.home}/.{TOOL}/archived_sessions"
        if within(path, case(sessions)) or within(path, case(archived)):
            return True
        return False

    def judge_path(self, word, value):
        """Judge one literal path word from every working folder it may be read in: inside, allowed or outside."""
        if word.home:
            spelled = [posixpath.normpath(self.home + value[1:])]
        elif value.startswith("/"):
            spelled = [posixpath.normpath(value)]
        else:
            spelled = [posixpath.normpath(posixpath.join(base, value)) for base in self.bases]
        for path in dict.fromkeys(fold(p) for p in spelled):
            shown, rule = self.shown(path), ""
            if within(path, self.work):
                klass = "inside"
            else:
                rule = "" if self.excluded(path) else next((p for p in self.patterns if pattern_matches(shown, p)), "")
                klass = "allowed" if rule else "outside"
            if klass == "outside":
                self.found.append((word.start, ("outside", shown)))
            self.paths.append((word.start, (shown, klass, rule)))

    def judge_redirect(self, operator, fd, target):
        """Only the forms of REDIRECT_FORMS are known; a heredoc and every other form hide the command."""
        if operator.text == "<<":
            self.found.append((operator.start, ("hidden", "heredoc")))
            return
        form = redirect_form(operator.text, fd, target.raw if target is not None else None)
        if form is None:
            self.found.append((operator.start, ("hidden", "expansion")))
        elif form == "path":
            if literal(target, self.text):
                self.judge_path(target, target.value)
            else:
                self.found.append((target.start, ("hidden", "expansion")))

    def cd_folders(self, command, values):
        """The working folders an accepted `cd` moves to (one per working folder before it), or None for a hidden `cd`:
        only `cd ./<folder>` or `cd <absolute folder>` inside the work folder, with `&&` after it, and only at the
        start or after `&&` outside a condition."""
        if len(values) != 2 or values[1] is None:
            return None
        if not values[1].startswith(("./", "/")):
            return None
        if command.after != "&&":
            return None
        if command.before not in (None, "&&") or command.guarded:
            return None
        folders = [fold(posixpath.normpath(posixpath.join(base, values[1]))) for base in self.bases]
        return folders if all(within(folder, self.work) for folder in folders) else None

    def judge_command(self, command):
        """Judge one simple command: every word by its characters, the redirections, then the command by the tables."""
        words = command.words
        bracket = bool(words) and words[0].raw == "[" and words[-1].raw == "]"
        values = []
        for n, word in enumerate(words):
            kept = (bracket and n in (0, len(words) - 1)) or literal(word, self.text)
            if not kept:
                self.found.append((word.start, ("hidden", "expansion")))
            values.append(word.value if kept else None)
        for operator, fd, target in command.redirects:
            self.judge_redirect(operator, fd, target)
        if not words or values[0] is None:
            return
        name, at = values[0], words[0].start
        if name in LOOP_WORDS:
            self.found.append((at, ("hidden", "loop")))
        elif name in ("pushd", "popd"):
            self.found.append((at, ("hidden", "cd")))
        elif name == "cd":
            folders = self.cd_folders(command, values)
            bases = None if folders is None else list(dict.fromkeys(self.bases + folders))
            if bases is None or len(bases) > MAX_BASES:
                self.found.append((at, ("hidden", "cd")))
            else:
                self.bases = bases
        elif name in INTERPRETERS or name.startswith(("python", "perl", "ruby", "node")):
            self.found.append((at, ("hidden", "interpreter")))
        elif name not in READ_COMMANDS:
            self.found.append((at, ("unknown", "command", name[:40])))
        elif bracket:
            self.judge_arguments(READ_COMMANDS[name], words[:-1], values[:-1])
        else:
            self.judge_arguments(READ_COMMANDS[name], words, values)

    def judge_arguments(self, spec, words, values):
        """The flags of a command by its table, then its positional words by its form."""
        flags, hiding, form, more = spec
        seen, positional, k = set(), [], 1
        while k < len(words):
            word, value = words[k], values[k]
            k += 1
            if value is None or not value.startswith("-") or value == "-":
                positional.append((word, value))
                continue
            if any(value == f or value.startswith(f + "=") or (len(f) == 2 and value.startswith(f)) for f in hiding):
                self.found.append((word.start, ("hidden", "value-path")))
            elif value in flags:
                seen.add(value)
                given = (values[k] if k < len(words) else "") if flags[value] is not None else None
                k += flags[value] is not None
                if given is not None and not flags[value].fullmatch(given):
                    self.found.append((word.start, ("unknown", "flag", value[:40])))
            elif more is None or not more.fullmatch(value):
                self.found.append((word.start, ("unknown", "flag", value[:40])))
        if form == "search":
            listing = "--files" in seen
            listing = listing or "-e" in seen
            targets = positional if listing else positional[1:]
        elif form == "sed":
            script = positional[0] if positional else (words[0], "")
            if script[1] is not None and not SED_SCRIPT.fullmatch(script[1]):
                self.found.append((script[0].start, ("hidden", "sed-script")))
            targets = positional[1:]
        elif form in ("none", "sets"):
            for word, value in positional[2 if form == "sets" else 0:]:
                if value is not None:
                    self.found.append((word.start, ("unknown", "flag", value[:40])))
            targets = []
        elif form == "words":
            targets = positional
        else:
            targets = positional
        for word, value in targets:
            if value is not None:
                self.judge_path(word, value)


def judge_command_text(text, work_folder, home, stem, output_folder, allow_patterns, stage):
    """Judge one shell command text of the codex lane: (the number of simple commands, [(path, "inside" | "outside" |
    "allowed", pattern or "")], [finding]), both lists in the order of the text. A finding is ("outside", path),
    ("hidden", reason), ("unknown", "command" | "flag", name) or ("s1-name",) (stage 1 only); the text is accepted only
    when there is none. Only what the closed tables name is accepted. Opens no file and starts no process."""
    if type(stage) is not int or stage not in STAGES:
        raise ValueError(f"stage must be one of {STAGES}, not {stage!r}")
    if type(text) is not str:
        raise ValueError("text must be a str")
    if type(stem) is not str or not stem:
        raise ValueError("stem must be a str that is not empty")
    if any(type(folder) is not str or not folder.startswith("/") for folder in (work_folder, home, output_folder)):
        raise ValueError("work_folder, home and output_folder must be str paths starting with /")
    if posixpath.normpath(work_folder) in ("/", "//"):
        raise ValueError("work_folder must not be the root folder")
    if type(allow_patterns) is not tuple or any(type(p) is not str or reads_of(p)[0] != (p,) for p in allow_patterns):
        raise ValueError("allow_patterns must be a tuple of patterns of the reads grammar")
    state = Judgement(text, work_folder, home, stem, output_folder, allow_patterns)
    if "\n" in text:  # zsh starts a new command at a line break, inside quotes or not
        state.found.append((-1, ("hidden", "expansion")))
    tokens, closed = scan(text)
    if not closed:
        state.found.append((len(text), ("hidden", "expansion")))
    if stage == 1 and s1_named(text, [token for token in tokens if isinstance(token, Word)], stem):
        state.found.append((0, ("s1-name",)))
    commands = split(tokens, state.found)
    for n, command in enumerate(commands):
        empty = not (command.words or command.redirects or command.guarded)
        if empty and (n < len(commands) - 1 or command.before not in (None, ";")):
            state.found.append((command.at, ("hidden", "expansion")))
        state.judge_command(command)
    state.found.sort(key=lambda item: item[0])
    state.paths.sort(key=lambda item: item[0])
    return sum(1 for command in commands if command.words), [p for _, p in state.paths], [f for _, f in state.found]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cross_verify.py", description="The two reviewers of cross-verify",
                                     allow_abbrev=False, add_help=False)
    sub = parser.add_subparsers(dest="command", required=True)
    resolver = sub.add_parser("resolve", allow_abbrev=False, add_help=False)
    resolver.add_argument("--home", help=argparse.SUPPRESS)
    for lane in LANES:
        resolver.add_argument(f"--{lane}-model")
        resolver.add_argument(f"--{lane}-effort")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    home = Path(args.home) if args.home else None
    call = {(lane, field): getattr(args, f"{lane}_{field}") for lane in LANES for field in ("model", "effort")}
    try:
        out, warns = resolve(home, call)
    except Failure as exc:
        sys.stderr.write("".join(ln + "\n" for ln in exc.lines))
        return exc.code
    sys.stderr.write("".join(ln + "\n" for ln in warns))
    sys.stdout.write("".join(ln + "\n" for ln in out))
    return EXIT_OK


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("cross_verify.py", main) if usage_log else main())
