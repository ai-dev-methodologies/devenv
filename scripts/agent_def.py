#!/usr/bin/env python3
"""Which definition file a subagent type resolves to, and the model, effort and tools it pins.

  agent_def.py <type> [<type> ...] [--cwd DIR] [--home DIR]
  agent_def.py --all [--cwd DIR] [--home DIR]

A spawn gate asks this once per process instead of reading the install record itself. One JSON line per asked
type, in the order asked:

  {"found", "type", "source", "path", "model", "effort", "tools", "omitClaudeMd", "shadowed", "reason"}

source is `project`, `user`, `plugin` or `builtin-unknown`. model, effort, tools and omitClaudeMd are read from
the definition's frontmatter (null when the key is absent; tools as written, a string or a YAML list;
omitClaudeMd true or false). shadowed lists the definitions of the same name that the found one hides, as
{"source", "path"}. reason is null when found, else why not. `--all` prints every definition it can see, one line
each, with "active": false for a shadowed one.

Where it looks, in Claude Code's order (code.claude.com/docs/en/sub-agents.md, "Choose the subagent scope"):
  1. project: every `.claude/agents/` from --cwd (default: the working folder) up to the git toplevel, the
     closest first (outside git, --cwd only)
  2. user: `~/.claude/agents/`
  Both folders are scanned recursively and a definition is matched by its frontmatter `name`. A file Claude Code
  skips (loader_keeps: a `name` with no `description`, starting with `-`, holding `:` or over 256 characters) is
  skipped here too. The frontmatter is read as YAML for the forms definitions use (frontmatter()); a file it cannot
  read that ranks above the match, or any such file when nothing matches, answers the type with exit 3.
  3. plugin: a type `<plugin>:<name>` (subfolders add `:<folder>`) is looked up in the plugin's install path from
     ~/.claude/plugins/installed_plugins.json (the `<plugin>@<marketplace>` entries: one entry, or the one
     user-scope entry among several). The plugin's `agents` list in .claude-plugin/plugin.json replaces the
     default `agents/` folder. A plain name never matches a plugin agent.
Not looked at: managed settings and the `--agents` flag (both rank above the project), folders added with
--add-dir, and whether a plugin is enabled. A plain name with no file is a built-in type or an unknown name;
which one is not known here.

Exit codes (one stderr line for 2, 3 and 5):
  0  every asked type was found (`--all`: every definition could be read)
  1  some asked type was not found
  2  usage: no type, a type with characters a type cannot hold, `--all` with types, an unknown argument
  3  a definition that would answer an asked type, or a file ranked above it, has frontmatter that cannot be read
  5  the install record or a plugin manifest (.claude-plugin/plugin.json, when it is there) cannot be read, or a
     plugin has several entries and none can be chosen
When several apply, 3 comes before 5 and 5 before 1. Exit 4 is left out: the fixed entry script
~/.claude/scripts/devenv_engine.py uses it for "engine not found".

meta_type(payload) is not a command: hook_read and hook_return call it to read the customAgentType of a subagent's
meta file, the type a teammate (whose agent_type is its lane name) was started as.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
TYPE_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,255}")
KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):(?=\s|$)(.*)$")  # YAML needs a space (or the line end) after it
FIELDS = ("model", "effort", "tools", "omitClaudeMd")
NAME_MAX = 256  # the longest `name` Claude Code loads
FOUND, NOT_FOUND, USAGE, BROKEN, RECORD = 0, 1, 2, 3, 5
BUILTIN_REASON = ("no definition file in the project or user agents folders: a built-in type or an unknown name")


class Broken(Exception):
    pass


class NoFrontmatter(Broken):
    """A file with no frontmatter at all: documentation in an agents folder, not a definition."""


class RecordError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise SystemExit(f"agent_def: {message}")


def load_sibling(name):
    spec = importlib.util.spec_from_file_location(f"devenv_agent_def_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


META_MAX = 1024 * 1024  # a meta file over this many bytes is not read
META_ID = re.compile(r"[A-Za-z0-9_.-]{1,200}")


def meta_type(payload):
    """The `customAgentType` text of this agent's meta file, or None: the file is the input's agent_transcript_path
    with .jsonl replaced by .meta.json, else subagents/agent-<agent_id>.meta.json in the folder of transcript_path
    without .jsonl (lane_ledger's session folder). A file that is not regular, is over META_MAX bytes, cannot be read
    or is not JSON gives None without being opened or waited on."""
    own, main, agent = payload.get("agent_transcript_path"), payload.get("transcript_path"), payload.get("agent_id")
    if isinstance(own, str) and own.endswith(".jsonl"):
        meta = Path(own[:-len(".jsonl")] + ".meta.json")
    elif isinstance(main, str) and main.endswith(".jsonl") and isinstance(agent, str) and META_ID.fullmatch(agent):
        meta = Path(main[:-len(".jsonl")]) / "subagents" / f"agent-{agent}.meta.json"
    else:
        return None
    try:
        if os.stat(meta).st_size > META_MAX:
            return None
        found = json.loads(load_sibling("devenv_state").regular_text(meta))  # a FIFO raises OSError instead of blocking
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return None
    kind = found.get("customAgentType") if isinstance(found, dict) else None
    return kind if isinstance(kind, str) and kind.strip() else None


def fold(name: str) -> str:
    """A type name as Claude Code compares it: surrounding space dropped, case ignored (a call to `Worker-A`
    runs the `worker-a` definition, measured on 2.1.321)."""
    return name.strip().casefold()


class Nested:
    """A nested mapping under a key the engine does not read (`hooks:`, `mcpServers:`): kept, not interpreted."""

    def __repr__(self):
        return "<nested>"


# Keys whose values the engine reads; a nested mapping under one of them cannot be read as a value.
READ_KEYS = ("name", "description", "model", "effort", "tools", "omitClaudeMd", "devenv-requires-line",
             "devenv-requires-order-line")
INDICATORS = "&*!{}?%@`|>"  # a plain value cannot start with these: anchors, aliases, tags, flow maps, reserved
ESCAPES = {"0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r",
           "e": "\x1b", " ": " ", '"': '"', "/": "/", "\\": "\\", "N": "\x85", "_": "\xa0", "L": " ",
           "P": " "}
HEX_DIGITS = {"x": 2, "u": 4, "U": 8}
NULLS = ("null", "Null", "NULL", "~")


def folded(parts: list) -> str:
    """Flow scalar line folding: a line break between two lines is one space, each empty line one line break."""
    out, blanks = "", 0
    for n, part in enumerate(parts):
        if n == 0:
            out = part
        elif part == "":
            blanks += 1
        else:
            out += ("\n" * blanks) if blanks else " "
            out += part
            blanks = 0
    return out + "\n" * blanks if blanks and out else out


def plain(text: str, key: str):
    """A plain scalar on one line, its comment removed. Raises Broken for what a plain scalar cannot hold."""
    text = re.sub(r"(^|\s)#.*$", "", text).strip()
    if text[:1] and (text[0] in INDICATORS or text[:2] in ("- ", "-") and len(text) < 3 or text.startswith("- ")):
        raise Broken(f"frontmatter {key}: a value starting with {text[0]!r} is not read here")
    if ": " in text or text.endswith(":") or "\t#" in text:
        raise Broken(f"frontmatter {key}: `: ` inside a plain value")
    return text


def quoted(text: str, key: str) -> tuple:
    """(value, rest) for a single- or double-quoted scalar that starts `text` (it may span lines)."""
    mark, out, i = text[0], [], 1
    while i < len(text):
        c = text[i]
        if mark == "'" and c == "'":
            if text[i + 1:i + 2] == "'":
                out.append("'")
                i += 2
                continue
            return out, text[i + 1:]
        if mark == '"' and c == '"':
            return out, text[i + 1:]
        if mark == '"' and c == "\\":
            nxt = text[i + 1:i + 2]
            if nxt == "\n":  # an escaped line break joins the lines with nothing between them
                i += 2
                while i < len(text) and text[i] in " \t":
                    i += 1
                out.append("\0join")
                continue
            if nxt in ESCAPES:
                out.append(ESCAPES[nxt])
                i += 2
                continue
            if nxt in HEX_DIGITS:
                digits = text[i + 2:i + 2 + HEX_DIGITS[nxt]]
                if len(digits) == HEX_DIGITS[nxt] and re.fullmatch(r"[0-9A-Fa-f]+", digits):
                    out.append(chr(int(digits, 16)))
                    i += 2 + len(digits)
                    continue
            raise Broken(f"frontmatter {key}: `\\{nxt}` is not a YAML escape")
        out.append(c)
        i += 1
    raise Broken(f"frontmatter {key}: a quoted value has no closing {mark}")


def quoted_value(text: str, key: str) -> tuple:
    """(value, rest): the quoted scalar with its line breaks folded."""
    chars, rest = quoted(text, key)
    raw = "".join(chars)
    lines = raw.split("\n")
    parts = [lines[0].rstrip(" \t")] + [ln.strip(" \t") for ln in lines[1:-1]] + \
        ([lines[-1].lstrip(" \t")] if len(lines) > 1 else [])
    value = folded(parts) if len(lines) > 1 else lines[0]
    return value.replace("\0join ", "").replace("\0join", ""), rest


def after_value(rest: str, key: str) -> None:
    rest = rest.strip()
    if rest and not rest.startswith("#"):
        raise Broken(f"frontmatter {key}: text after a closed value")


def flow_item(text: str, key: str):
    text = text.strip()
    if text[:1] in ("'", '"'):
        value, rest = quoted_value(text, key)
        after_value(rest, key)
        return value
    if text[:1] in ("[", "{"):
        raise Broken(f"frontmatter {key}: a nested flow collection is not read here")
    value = plain(text, key)
    return None if value in NULLS else value


def flow_list(text: str, key: str) -> list:
    """A `[a, "b"]` list (it may span lines). Raises Broken for nesting or a missing `]`."""
    items, current, i, closed = [], "", 1, False
    while i < len(text):
        c = text[i]
        if c in ("'", '"'):
            _, rest = quoted(text[i:], key)
            end = len(text) - len(rest)
            current += text[i:end]
            i = end
            continue
        if c in "[{":
            raise Broken(f"frontmatter {key}: a nested flow collection is not read here")
        if c == "]":
            closed = True
            after_value(text[i + 1:], key)
            break
        if c == ",":
            items.append(current)
            current = ""
        else:
            current += c
        i += 1
    if not closed:
        raise Broken(f"frontmatter {key}: a `[` list has no closing ]")
    if current.strip():
        items.append(current)
    if any(not item.strip() for item in items):
        raise Broken(f"frontmatter {key}: an empty item in a `[` list")
    return [flow_item(item, key) for item in items]


def block_scalar(header: str, lines: list, key: str) -> str:
    m = re.fullmatch(r"([|>])(?:([+-])([1-9])?|([1-9])([+-])?)?(\s+#.*)?", header)
    if m is None:
        raise Broken(f"frontmatter {key}: block scalar header {header!r} is not read here")
    style, chomp = m.group(1), m.group(2) or m.group(5) or ""
    explicit = m.group(3) or m.group(4)
    content = [ln for ln in lines if ln.strip()]
    indent = int(explicit) if explicit else (len(content[0]) - len(content[0].lstrip(" ")) if content else 1)
    body = []
    for ln in lines:
        if not ln.strip():
            body.append("")
        elif len(ln) - len(ln.lstrip(" ")) < indent:
            raise Broken(f"frontmatter {key}: a block scalar line is less indented than its first line")
        else:
            body.append(ln[indent:])
    trailing = 0
    while body and body[-1] == "":
        body.pop()
        trailing += 1
    if style == "|":
        text = "\n".join(body)
    else:
        text, prev = "", None
        for ln in body:
            if ln == "":
                text += "\n"
                prev = "blank"
            elif ln[0] in " \t":
                text += ("\n" if prev in ("text", "more") else "") + ln
                prev = "more"
            else:
                text += (" " if prev == "text" else "\n" if prev == "more" else "") + ln
                prev = "text"
    if not body:
        return "\n" * trailing if chomp == "+" else ""
    return text + ("" if chomp == "-" else "\n" + ("\n" * trailing if chomp == "+" else ""))


def value_of(key: str, inline: str, lines: list):
    """The value of one top-level key from the text after its colon and the lines that belong to it."""
    head = inline.strip()
    if head.startswith("#"):
        head = ""
    if head[:1] in ("|", ">"):
        return block_scalar(head, lines, key)
    if head[:1] in ("'", '"'):
        value, rest = quoted_value("\n".join([head] + lines), key)
        after_value(rest, key)
        return value
    if head[:1] == "[":
        return flow_list("\n".join([head] + lines), key)
    content = [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]
    if head:
        parts = [plain(head, key)] + [plain(ln, key) for ln in content]
        value = folded(parts)
        return None if value in NULLS else value
    if not content:
        return None
    first = content[0]
    indent = len(first) - len(first.lstrip(" "))
    if first.lstrip().startswith("- ") or first.strip() == "-":
        items = []
        for ln in content:
            if len(ln) - len(ln.lstrip(" ")) != indent or not (ln.lstrip().startswith("- ") or ln.strip() == "-"):
                raise Broken(f"frontmatter {key}: a list item that is nested or out of line is not read here")
            items.append(flow_item(ln.strip()[1:], key) if ln.strip() != "-" else None)
        return items
    if re.match(r"^\s+[^\s#][^:]*:(\s|$)", first):
        if key in READ_KEYS:
            raise Broken(f"frontmatter {key}: a nested mapping is not a value")
        if any(len(ln) - len(ln.lstrip(" ")) < indent for ln in content):
            raise Broken(f"frontmatter {key}: a nested line is less indented than the first")
        return Nested()
    value = folded([plain(ln, key) for ln in content])
    return None if value in NULLS else value


def frontmatter(path: Path) -> dict:
    """The top-level keys of a definition's YAML frontmatter, read for the forms definitions use: plain, quoted,
    block (`|`, `>`) and multi-line values, `[a, b]` and `- a` lists, comments, and nested mappings under keys the
    engine does not read. Anything else (anchors, aliases, tags, flow mappings, `key:value` without a space, tabs
    in the indentation, a nested list, a mapping under a key the engine reads) raises Broken: the definition
    cannot be read, which is not the same as absent. Raises NoFrontmatter for a file with no frontmatter."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            lines = [ln[:-1] if ln.endswith("\r") else ln for ln in fh.read().split("\n")]
    except (OSError, UnicodeDecodeError) as exc:
        raise Broken(f"unreadable ({type(exc).__name__})")
    if not lines or lines[0].strip() != "---":
        raise NoFrontmatter("frontmatter does not start with ---")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise Broken("frontmatter has no closing ---")
    body = lines[1:end]
    fields, i = {}, 0
    while i < len(body):
        ln = body[i]
        if not ln.strip() or ln.lstrip().startswith("#"):
            i += 1
            continue
        if ln[:1] in (" ", "\t") or "\t" in ln[:len(ln) - len(ln.lstrip())]:
            raise Broken(f"frontmatter line {i + 2} is indented with no key above it, or indented with a tab")
        m = KEY_RE.match(ln)
        if not m:
            raise Broken(f"frontmatter line {i + 2} is not `key: value`")
        key, inline = m.group(1), m.group(2)
        own, i = [], i + 1
        sequence = not inline.strip() or inline.strip().startswith("#")
        while i < len(body):
            nxt = body[i]
            if nxt.strip() and not nxt[:1] in (" ", "\t") and not (sequence and (nxt.startswith("- ") or nxt == "-")):
                break
            if "\t" in nxt[:len(nxt) - len(nxt.lstrip())]:
                raise Broken(f"frontmatter line {i + 2} is indented with a tab")
            own.append(nxt)
            i += 1
        while own and not own[-1].strip():
            own.pop()
        if key in fields:
            raise Broken(f"frontmatter key {key} is given twice")
        fields[key] = value_of(key, inline, own)
    return fields


def describe(fields: dict) -> dict:
    out = {k: fields.get(k) for k in FIELDS}
    flag = out["omitClaudeMd"]
    if isinstance(flag, str) and flag.lower() in ("true", "false"):
        out["omitClaudeMd"] = flag.lower() == "true"
    return out


class Definition:
    def __init__(self, name, source, path, fields=None, problem=None):
        self.name, self.source, self.path, self.fields, self.problem = name, source, path, fields, problem


def scan_folder(folder: Path, source: str) -> list:
    """Definitions in one agents folder (recursive, sorted), matched by frontmatter `name`. A file with no
    frontmatter or no `name` is documentation and skipped, as Claude Code skips it; a file whose frontmatter cannot be
    read is kept under its file stem with the problem."""
    found = []
    if not folder.is_dir():
        return found
    for path in sorted(folder.rglob("*.md")):
        if not path.is_file():
            continue
        try:
            fields = frontmatter(path)
        except NoFrontmatter:
            continue
        except Broken as exc:
            found.append(Definition(path.stem, source, path, problem=str(exc)))
            continue
        name = fields.get("name")
        if isinstance(name, str) and name and loader_keeps(fields):
            found.append(Definition(name, source, path, fields))
    return found


def loader_keeps(fields: dict) -> bool:
    """False for a project or user file Claude Code skips (code.claude.com/docs/en/sub-agents, "Subagent files
    Claude Code skips"): a `name` that starts with `-`, holds `:` or is over 256 characters, or no `description`
    (absent or null; an empty string is kept, UNVERIFIED how the loader reads it)."""
    name = fields.get("name")
    if name.startswith("-") or ":" in name or len(name) > NAME_MAX:
        return False
    return fields.get("description") is not None


def project_folders(cwd: Path) -> list:
    """`.claude/agents` folders from cwd up to the git toplevel, closest first."""
    top, _ = load_sibling("rules_layer").git_layers(cwd)
    folders, here = [], cwd
    while True:
        folders.append(here / ".claude" / "agents")
        if top is None or here == top or here.parent == here:
            break
        here = here.parent
    return folders


def local_definitions(cwd: Path, claude: Path) -> list:
    """Project definitions (closest folder first), then user ones."""
    found = []
    for folder in project_folders(cwd):
        found += scan_folder(folder, "project")
    return found + scan_folder(claude / "agents", "user")


def install_entries(claude: Path) -> dict:
    """{plugin name: [entry, ...]} from the install record. Raises RecordError."""
    record = claude / "plugins" / "installed_plugins.json"
    try:
        with open(record, "r", encoding="utf-8") as fh:
            plugins = json.load(fh)["plugins"]
        if not isinstance(plugins, dict):
            raise TypeError("plugins is not an object")
        found = {}
        for key, value in plugins.items():
            if not isinstance(value, list) or not all(isinstance(e, dict) for e in value):
                raise RecordError(f"install record unreadable: {record} (the entry {key} is not a list of objects)")
            name = fold(key.split("@", 1)[0])
            found.setdefault(name, []).extend(value)
        return found
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise RecordError(f"install record unreadable: {record} ({type(exc).__name__})")


def plugin_path(entries: list, plugin: str) -> Path:
    if len(entries) > 1:
        users = [e for e in entries if e.get("scope") == "user"]
        if len(users) != 1:
            raise RecordError(f"{len(entries)} install entries for plugin {plugin}; cannot choose one")
        entries = users
    path = entries[0].get("installPath")
    if not isinstance(path, str) or not Path(path).is_dir():
        raise RecordError(f"the install entry of plugin {plugin} has no install path that exists")
    return Path(path)


def plugin_definitions(plugin: str, root: Path) -> list:
    """Definitions of one installed plugin, each named `<plugin>:<subfolders>:<name>`. A missing manifest means the
    default `agents/` folder; a manifest that is there but cannot be read, is not an object, or has an `agents`
    value that is neither a string nor a list raises RecordError: the definitions it may list are unknown, never
    absent."""
    files, base = None, root / "agents"
    manifest = root / ".claude-plugin" / "plugin.json"
    try:
        with open(manifest, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            raise TypeError("not an object")
        listed = data.get("agents")
        if listed is not None and not isinstance(listed, (str, list)):
            raise TypeError("agents is neither a string nor a list")
    except FileNotFoundError:
        listed = None
    except (OSError, ValueError, TypeError) as exc:  # UnicodeDecodeError is a ValueError
        raise RecordError(f"plugin manifest unreadable: {manifest} ({type(exc).__name__}: {exc})")
    if isinstance(listed, str):
        listed = [listed]
    if isinstance(listed, list):
        files = [root / p for p in listed if isinstance(p, str) and p.endswith(".md")]
        base = root
    else:
        files = sorted(p for p in base.rglob("*.md") if p.is_file()) if base.is_dir() else []
    found = []
    for path in files:
        if not path.is_file():
            continue
        parts = list(path.relative_to(base).parts[:-1]) if listed is None else []
        try:
            fields = frontmatter(path)
            problem = None
        except NoFrontmatter:  # a plugin agent is named by its file: loaded with nothing pinned (UNVERIFIED)
            fields, problem = {}, None
        except Broken as exc:
            fields, problem = None, str(exc)
        name = fields.get("name") if fields else None
        names = {":".join([plugin] + parts + [path.stem])}
        if isinstance(name, str) and name:
            names.add(":".join([plugin] + parts + [name]))
        for full in sorted(names):
            found.append(Definition(full, "plugin", path, fields, problem))
    return found


def line(type_name, chosen=None, shadowed=(), source=None, reason=None, **extra) -> dict:
    ok = chosen is not None and chosen.problem is None
    out = {"found": ok and reason is None, "type": type_name, "source": chosen.source if chosen else source,
           "path": str(chosen.path) if chosen else None}
    out.update(describe(chosen.fields) if ok and chosen.fields else {k: None for k in FIELDS})
    out["shadowed"] = [{"source": d.source, "path": str(d.path)} for d in shadowed]
    out["reason"] = f"{chosen.problem}: {chosen.path}" if chosen and chosen.problem else reason
    out.update(extra)
    return out


def resolve(type_name: str, local: list, claude: Path, entries_cache: dict) -> tuple:
    """(json line, exit code) for one type."""
    if ":" not in type_name:
        same = [d for d in local if fold(d.name) == fold(type_name)]
        # a file that cannot be read may define this type: one ranked above the match (or any, with no match)
        # leaves the answer unknown, never "absent"
        ahead = local[:local.index(same[0])] if same else local
        unread = [d for d in ahead if d.problem]
        if unread:
            return line(type_name, unread[0], same), BROKEN
        if not same:
            return line(type_name, source="builtin-unknown", reason=BUILTIN_REASON), NOT_FOUND
        return line(type_name, same[0], same[1:]), BROKEN if same[0].problem else FOUND
    plugin = fold(type_name.split(":", 1)[0])
    try:
        if "entries" not in entries_cache:
            entries_cache["entries"] = install_entries(claude)
        entries = entries_cache["entries"].get(plugin)
        if not entries:
            return line(type_name, source="plugin", reason=f"plugin {plugin} is not installed"), NOT_FOUND
        same = [d for d in plugin_definitions(plugin, plugin_path(entries, plugin)) if fold(d.name) == fold(type_name)]
    except RecordError as exc:
        return line(type_name, source="plugin", reason=str(exc)), RECORD
    if not same:
        name = type_name.split(":", 1)[1].strip()
        return line(type_name, source="plugin", reason=f"no agent {name} in plugin {plugin}"), NOT_FOUND
    return line(type_name, same[0], same[1:]), BROKEN if same[0].problem else FOUND


def every_definition(local: list, claude: Path) -> tuple:
    """(json lines, exit code) for --all."""
    lines, code, seen = [], FOUND, set()
    for d in local:
        lines.append(line(d.name, d, active=fold(d.name) not in seen))
        seen.add(fold(d.name))
        code = BROKEN if d.problem else code
    try:
        for plugin, entries in sorted(install_entries(claude).items()):
            try:
                defs = plugin_definitions(plugin, plugin_path(entries, plugin))
            except RecordError as exc:
                print(f"agent_def: {exc}", file=sys.stderr)
                code = code if code == BROKEN else RECORD
                continue
            for d in defs:
                lines.append(line(d.name, d, active=fold(d.name) not in seen))
                seen.add(fold(d.name))
                code = BROKEN if d.problem else code
    except RecordError as exc:
        print(f"agent_def: {exc}", file=sys.stderr)
        code = code if code == BROKEN else RECORD
    return lines, code


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = Parser(prog="agent_def.py")
    parser.add_argument("types", nargs="*")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--cwd", default=None)
    parser.add_argument("--home", default=None)
    try:
        args = parser.parse_args(argv)
        if bool(args.types) == args.all:
            raise SystemExit("agent_def: give one or more types, or --all")
        args.types = [t.strip() for t in args.types]
        bad = [t for t in args.types if not TYPE_RE.fullmatch(t)]
        if bad:
            raise SystemExit(f"agent_def: not a subagent type: {bad[0]!r}")
        cwd = Path(args.cwd).expanduser() if args.cwd else Path.cwd()
        if not cwd.is_dir():
            raise SystemExit(f"agent_def: not a folder: {cwd}")
    except SystemExit as exc:
        print(exc.code if isinstance(exc.code, str) else "agent_def: usage error", file=sys.stderr)
        return USAGE
    claude = (Path(args.home).expanduser() if args.home else Path.home()) / ".claude"
    local = local_definitions(cwd.resolve(), claude)
    if args.all:
        lines, code = every_definition(local, claude)
    else:
        lines, codes, cache = [], [], {}
        for t in args.types:
            out, c = resolve(t, local, claude, cache)
            lines.append(out)
            codes.append(c)
        code = next((c for c in (BROKEN, RECORD, NOT_FOUND) if c in codes), FOUND)
        for out, c in zip(lines, codes):
            if c in (BROKEN, RECORD):
                print(f"agent_def: {out['type']}: {out['reason']}", file=sys.stderr)
    for out in lines:
        print(json.dumps(out, ensure_ascii=False))
    return code


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("agent_def.py", main) if usage_log else main())
