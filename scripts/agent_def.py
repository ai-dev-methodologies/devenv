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
  Both folders are scanned recursively and a definition is matched by its frontmatter `name`.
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
  3  a definition that would answer an asked type has frontmatter that cannot be read
  5  the install record cannot be read, or a plugin has several entries and none can be chosen
When several apply, 3 comes before 5 and 5 before 1. Exit 4 is left out: the fixed entry script
~/.claude/scripts/devenv_engine.py uses it for "engine not found".
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
TYPE_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,255}")
KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):(.*)$")
LIST_ITEM = re.compile(r"^\s*-\s+(.*)$")
FIELDS = ("model", "effort", "tools", "omitClaudeMd")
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


def fold(name: str) -> str:
    """A type name as Claude Code compares it: surrounding space dropped, case ignored (a call to `Worker-A`
    runs the `worker-a` definition, measured on 2.1.321)."""
    return name.strip().casefold()


def scalar(value: str):
    value = value.strip()
    if value[:1] in ("\"", "'"):
        end = value.find(value[0], 1)
        rest = value[end + 1:].strip() if end > 0 else None
        if rest is not None and (not rest or rest.startswith("#")):  # a comment after the closing quote goes
            return value[1:end]
        return value
    value = re.sub(r"(^|\s+)#.*$", "", value).strip()  # a YAML comment after an unquoted value
    if value.startswith("[") and value.endswith("]"):
        return [scalar(v) for v in value[1:-1].split(",") if v.strip()]
    return value


def frontmatter(path: Path) -> dict:
    """The top-level keys of a definition's frontmatter. Raises Broken for a file it cannot read as one."""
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
    fields, last = {}, None
    for n, ln in enumerate(lines[1:end], 2):
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        item = LIST_ITEM.match(ln)
        if ln[0] in " \t" or item:  # a list item or a continuation of the key above
            if item and last is not None and isinstance(fields[last], list):
                fields[last].append(scalar(item.group(1)))
            continue
        m = KEY_RE.match(ln)
        if not m:
            raise Broken(f"frontmatter line {n} is not `key: value`")
        key, value = m.group(1), m.group(2).strip()
        if key in fields:
            raise Broken(f"frontmatter key {key} is given twice")
        fields[key] = [] if value == "" else scalar(value)
        last = key
    return {k: (v if v != [] else None) for k, v in fields.items()}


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
        if isinstance(name, str) and name:
            found.append(Definition(name, source, path, fields))
    return found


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
        found = {}
        for key, value in plugins.items():
            name = fold(key.split("@", 1)[0])
            found.setdefault(name, []).extend(e for e in value if isinstance(e, dict))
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
    """Definitions of one installed plugin, each named `<plugin>:<subfolders>:<name>`."""
    files, base = None, root / "agents"
    try:
        with open(root / ".claude-plugin" / "plugin.json", "r", encoding="utf-8") as fh:
            listed = json.load(fh).get("agents")
    except (OSError, ValueError, AttributeError):
        listed = None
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
    sys.exit(main())
