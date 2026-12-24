#!/usr/bin/env python3
"""The check before a public push: what the commits not yet on the remote would publish.

  publish_check.py --base <ref> --email <address> [--no-engine-repo] [--forbidden <py file>]

It runs in the repository of the current folder (its toplevel, or the repository itself when it is bare) on the
range `git rev-list <base>..HEAD`, on every tag, and on the index. One line per finding, then exit 6; exit 0 when
nothing is found.

  P0  `--base` must resolve to a commit: `publish: base <ref> does not resolve`, exit 3. There is no check
      without a range. A base outside `refs/remotes/` gets a note line.
  P1  forbidden words. The list is FORBIDDEN of the `--forbidden` file (default `tests/test_docs.py`, a path from
      the toplevel) at the base AND at HEAD: labels of both count, so a range cannot shorten the list it is judged
      by. No label at all exits 3. The exemption function `forbidden_exempt(rel, label, line)` is the base's; only
      when the base has none is HEAD's asked, and exempted findings are counted per label in a note line. Read per
      commit of the range: the message lines (`<commit> message:<n>`), the author and committer names
      (`<commit> author-name:<n>`), the lines the commit adds (`<commit> <file>:<n>`; of a merge only lines added
      against every parent), and the path names new to the commit, added or renamed (`<commit> path:<n>`). A line
      added and removed again inside the range is still found. Every tag name is read (`tag <name> name:<n>`) and
      every annotated tag's tagger name and message (`tag <name> tagger-name:<n>`, `tag <name> message:<n>`).
  P2  improve layer paths: the index and the tree of every commit of the range must not track the improve root
      (`improve_root` of `rules_layer.py paths` for the repository, `.improve/` by default; `.improve/` when the
      value cannot be read) nor `.claude/devenv.local.md`, and in the engine repository not `.claude/reports/` either
      (`<commit|index> tracks <path>`). The engine repository is detected (`.claude-plugin/plugin.json` named
      `devenv` and a `baseline/manifest`, in the working tree or at HEAD); `--no-engine-repo` turns that off. A bare
      repository has no index: that part is skipped with a note line.
  P3  author and committer address of every commit of the range, and the tagger address of every annotated tag,
      equal `--email` (`<commit> author <part>…`, `tag <name> tagger <part>…`).

Output: a label is named by its place in the merged list (`F01`, base labels first), never by its text; a path or
tag name is printed with every forbidden match replaced by `***`; an address shows at most its first 3 characters
and never more than a third of it; an error line names no absolute path. The lines are for this session only.

Order: the commits, trees, diffs, tags and the index are all read first; then the list files run. Each side's file
runs in a separate interpreter (`-I`) that hands back labels and patterns, and once more for the exemption
questions. A list file still runs as a program, as the range's tests do: it cannot change what was read, and a
change to HEAD, the base or the tags while it ran exits 3. Git runs without replace refs and without grafts, so the
objects read are the ones a push sends. Binary-classified files are read as text. The base is trusted as
published: give the remote's ref, not a commit of the range.

Exit codes: 0 nothing found, 2 usage, 3 the range or a list cannot be read (base does not resolve, not in git, no
list at either side, a list that does not load or has no label, the repository changed while a list ran), 6 at
least one finding. Exit 4 is left out: the fixed entry script uses it for "engine not found".
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

EXIT_USAGE, EXIT_CONFIG, EXIT_FAIL = 2, 3, 6
DEFAULT_LIST = "tests/test_docs.py"
LAYER_FILE = ".claude/devenv.local.md"
DEFAULT_IMPROVE = ".improve"
ENGINE_PATHS = (".claude/reports/",)
SHOWN = 3  # characters of an address that are printed at most
SHORT = 7
MASK = "***"
USAGE = "usage: publish_check.py --base <ref> --email <address> [--no-engine-repo] [--forbidden <py file>]"
# Runs in a separate interpreter (`-I`) on one side's list file. Mode `list` answers [[label, pattern, flags], ...];
# mode `exempt` reads [[rel, label, line], ...] from stdin and answers one boolean each, or null when the file has
# no forbidden_exempt. The answer is the last stdout line, after ANSWER.
ANSWER = "devenv-publish-answer "
LOADER = ("import importlib.util, json, sys\n"
          "spec = importlib.util.spec_from_file_location('devenv_publish_list', sys.argv[1])\n"
          "mod = importlib.util.module_from_spec(spec)\n"
          "spec.loader.exec_module(mod)\n"
          "if sys.argv[2] == 'list':\n"
          "    out = [[label, rx.pattern, rx.flags] for label, rx in mod.FORBIDDEN]\n"
          "else:\n"
          "    fn = getattr(mod, 'forbidden_exempt', None)\n"
          "    def ask(q):\n"
          "        try:\n"
          "            return fn(*q) is True\n"
          "        except Exception:\n"
          "            return False\n"
          "    out = None if not callable(fn) else [ask(q) for q in json.loads(sys.stdin.read())]\n"
          f"sys.stdout.write('\\n{ANSWER}' + json.dumps(out) + '\\n')\n")
# No replace refs, no grafts: read the objects a push sends.
GIT = ["git", "--no-replace-objects", "-c", "core.quotepath=false", "--no-pager"]
GIT_ENV = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE=os.devnull)


class Stop(Exception):
    """Exit 3 with this message."""


def run_git(top: Path, *args):
    return subprocess.run([*GIT, "-C", str(top), *args], capture_output=True, env=GIT_ENV)


def git(top: Path, *args, check=True) -> bytes:
    proc = run_git(top, *args)
    if check and proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        reason = err[-1].replace(str(top), ".") if err else str(proc.returncode)
        raise Stop(f"publish: git {args[0]} failed ({reason})")
    return proc.stdout


def text(data: bytes) -> str:
    return data.decode("utf-8", "replace")


def resolve(top: Path, ref: str):
    proc = run_git(top, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}")
    out = text(proc.stdout).strip()
    return out if proc.returncode == 0 and out else None


def blob(top: Path, rev: str, rel: str):
    """The bytes of `rel` at `rev`, or None when that commit has no such file."""
    proc = run_git(top, "cat-file", "blob", f"{rev}:{rel}")
    return proc.stdout if proc.returncode == 0 else None


def tag_refs(top: Path) -> list:
    """[(object type, object id, tag name)] of every ref under refs/tags."""
    rows = []
    for line in text(git(top, "for-each-ref", "--format=%(objecttype) %(objectname) %(refname)",
                         "refs/tags")).splitlines():
        kind, sha, ref = (line.split(" ", 2) + ["", ""])[:3]
        if sha:
            rows.append((kind, sha, ref[len("refs/tags/"):] if ref.startswith("refs/tags/") else ref))
    return rows


def state(top: Path) -> tuple:
    """What a list file must not change while it runs: HEAD and the tags."""
    return resolve(top, "HEAD"), tuple(tag_refs(top))


# --- the forbidden list ---------------------------------------------------------------------------------------
def run_list(data: bytes, folder: Path, where: str, mode: str, queries=None):
    """Run LOADER on one side's list file in a separate interpreter and return its JSON answer."""
    path = folder / f"list_{mode}.py"
    with path.open("wb") as fh:
        fh.write(data)
    stdin = json.dumps(queries or []).encode("utf-8")
    try:
        proc = subprocess.run([sys.executable, "-I", "-c", LOADER, str(path), mode], input=stdin, capture_output=True,
                              cwd=str(folder), timeout=300)
        lines = text(proc.stdout).strip().splitlines()
        if proc.returncode != 0 or not lines or not lines[-1].startswith(ANSWER):
            raise ValueError("no answer")
        return json.loads(lines[-1][len(ANSWER):])
    except Exception as exc:  # no answer, bad JSON, a timeout: a list that does not load must not let a range pass
        raise Stop(f"publish: {where} does not load ({type(exc).__name__})")


def rows_of(raw, where: str) -> list:
    try:
        rows = [(r[0], re.compile(r[1], r[2])) for r in raw]
        if not all(isinstance(label, str) for label, _ in rows):
            raise ValueError("label")
    except Exception as exc:  # a pattern that does not compile, a row of another shape
        raise Stop(f"publish: {where} does not load ({type(exc).__name__})")
    return rows


def forbidden_list(top: Path, base: str, base_ref: str, rel: str, folder: Path):
    """(label -> patterns in list order, {side: list file bytes}): base labels first, then the ones HEAD adds."""
    labels, files = {}, {}
    for side, rev, where in (("base", base, f"{base_ref}:{rel}"), ("HEAD", "HEAD", f"HEAD:{rel}")):
        data = blob(top, rev, rel)
        if data is None:
            continue
        files[side] = data
        for label, rx in rows_of(run_list(data, folder, where, "list"), where):
            known = labels.setdefault(label, [])
            if all((p.pattern, p.flags) != (rx.pattern, rx.flags) for p in known):
                known.append(rx)
    if not files:
        raise Stop(f"publish: no forbidden list: {rel} is neither at {base_ref} nor at HEAD")
    if not labels:
        raise Stop(f"publish: the list {rel} has no labels")
    return labels, files


def exempted(files: dict, folder: Path, names: dict, queries: list):
    """(one boolean per (rel, label, line), the side that answered or None). The base's forbidden_exempt answers;
    HEAD's only when the base has no list or no such function. A call that fails: not exempt."""
    if not queries:
        return [], None
    for side in ("base", "HEAD"):
        if side not in files:
            continue
        answer = run_list(files[side], folder, names[side], "exempt", queries)
        if answer is None:
            continue
        if not isinstance(answer, list) or len(answer) != len(queries):
            raise Stop(f"publish: {names[side]} does not load (exemption answer)")
        return [a is True for a in answer], side
    return [False] * len(queries), None


def labels_in(labels: dict, line: str) -> list:
    return [label for label, patterns in labels.items() if any(p.search(line) for p in patterns)]


def masked(labels: dict, name: str) -> str:
    """`name` with every match of every pattern replaced by MASK."""
    spans = sorted((m.start(), m.end()) for patterns in labels.values() for p in patterns for m in p.finditer(name)
                   if m.end() > m.start())
    out, at = [], 0
    for start, end in spans:
        if end <= at:
            continue
        if start >= at:
            out += [name[at:start], MASK]
        at = end
    return "".join(out) + name[at:]


def shown(address: str) -> str:
    """At most SHOWN characters of an address and never more than a third of it."""
    return address[:min(SHOWN, len(address) // 3)] + "…"


# --- reading the range -----------------------------------------------------------------------------------------
def person(line: str):
    """(name, address) of an author, committer or tagger line, as git reads it: the address lies between the first
    `<` and the next `>`."""
    body = line.split(" ", 1)[1] if " " in line else ""
    start = body.find("<")
    if start < 0:
        return body.strip(), ""
    end = body.find(">", start + 1)
    return body[:start].strip(), body[start + 1:end if end >= 0 else len(body)]


def raw_object(top: Path, kind: str, sha: str):
    """(first value of each header, message) of a raw commit or tag object."""
    raw = text(git(top, "cat-file", kind, sha))
    head, _, message = raw.partition("\n\n")
    headers, parents = {}, []
    for line in head.split("\n"):
        key = line.split(" ", 1)[0]
        if line.startswith(" ") or not key:
            continue  # a continuation line of gpgsig or mergetag
        if key == "parent":
            parents.append(line[7:].strip())
        headers.setdefault(key, line)
    return headers, parents, message


def tree_paths(top: Path, sha: str, cache: dict) -> set:
    if sha not in cache:
        cache[sha] = {text(p) for p in git(top, "ls-tree", "-r", "-z", "--name-only", sha).split(b"\0") if p}
    return cache[sha]


ESCAPES = {ord("n"): 10, ord("t"): 9, ord('"'): 34, ord("\\"): 92, ord("a"): 7, ord("b"): 8, ord("f"): 12,
           ord("r"): 13, ord("v"): 11}


def header_path(raw: bytes):
    """The path of a `+++ ` diff header (bytes after it): None for /dev/null; git's C quoting undone, the trailing
    tab git adds to a name with a space dropped, the `b/` prefix dropped."""
    if raw.endswith(b"\t"):
        raw = raw[:-1]
    if raw == b"/dev/null":
        return None
    if raw.startswith(b'"') and raw.endswith(b'"') and len(raw) >= 2:
        body, out, i = raw[1:-1], bytearray(), 0
        while i < len(body):
            if body[i] == 92 and i + 1 < len(body):
                if body[i + 1] in ESCAPES:
                    out.append(ESCAPES[body[i + 1]])
                    i += 2
                    continue
                octal = body[i + 1:i + 4]
                if len(octal) == 3 and all(48 <= c <= 55 for c in octal):
                    out.append(int(octal.decode("ascii"), 8) & 0xFF)
                    i += 4
                    continue
            out.append(body[i])
            i += 1
        raw = bytes(out)
    name = text(raw)
    return name[2:] if name.startswith("b/") else name


def diff_lines(top: Path, *revs) -> list:
    """(path, line) for each line a one-parent diff adds. `--text`: a binary-classified file is read too."""
    args = ["diff-tree", "-r", "-p", "--no-color", "--no-ext-diff", "--no-textconv", "--text", "--src-prefix=a/",
            "--dst-prefix=b/", "--root", "-M"]
    rows, path, in_hunk = [], None, False
    for raw in git(top, *args, *revs).split(b"\n"):
        if raw.startswith(b"diff "):  # a content line always starts with its prefix column, never with "d"
            path, in_hunk = None, False
        elif raw.startswith(b"@@"):
            in_hunk = True
        elif not in_hunk:
            if raw.startswith(b"+++ "):
                path = header_path(raw[4:])
        elif path is not None and raw[:1] == b"+":
            rows.append((path, text(raw[1:])))
    return rows


def added_lines(top: Path, sha: str, parents: list) -> list:
    """(path, line) the commit adds; of a merge only the ones added against every parent. Not the combined diff:
    it prints `Binary files differ` even with `--text`."""
    if len(parents) < 2:
        return diff_lines(top, sha)
    per_parent = [diff_lines(top, p, sha) for p in parents]
    common = set(per_parent[0]).intersection(*(set(rows) for rows in per_parent[1:]))
    return [row for row in dict.fromkeys(per_parent[0]) if row in common]


def read_commit(top: Path, sha: str, trees: dict, prefixes) -> dict:
    headers, parents, message = raw_object(top, "commit", sha)
    paths = tree_paths(top, sha, trees)
    before = set().union(*(tree_paths(top, p, trees) for p in parents)) if parents else set()
    return {"short": sha[:SHORT], "people": [(role, *person(headers.get(role, ""))) for role in ("author", "committer")],
            "tracks": sorted(p for p in paths if layer_hit(p, prefixes)), "message": message,
            "new_paths": sorted(paths - before), "lines": added_lines(top, sha, parents)}


def read_tags(top: Path, refs: list) -> list:
    """(tag name, [(tagger (name, address) or None, message)]) per ref under refs/tags: no object for a lightweight
    tag, the tag object for an annotated one, and the inner ones of a tag of a tag."""
    tags = []
    for kind, sha, name in refs:
        objects, seen = [], set()
        while kind == "tag" and sha not in seen:
            seen.add(sha)
            headers, _, message = raw_object(top, "tag", sha)
            objects.append((person(headers["tagger"]) if "tagger" in headers else None, message))
            kind = (headers.get("type", "") + " ").split(" ")[1]
            sha = (headers.get("object", "") + " ").split(" ")[1]
        tags.append((name, objects))
    return tags


# --- the check ---------------------------------------------------------------------------------------------------
def layer_hit(path: str, prefixes) -> bool:
    folded = path.casefold()
    for p in prefixes:
        p = p.casefold()
        if folded == p.rstrip("/") or (p.endswith("/") and folded.startswith(p)):
            return True
    return False


def layer_paths(top: Path) -> tuple:
    """(`<improve_root>/`, the project layer file): the improve root as the layers set it for `top`, the default
    when they cannot be read (a bare repository, an unreadable layer file)."""
    try:
        spec = importlib.util.spec_from_file_location("devenv_publish_rules_layer",
                                                      Path(__file__).resolve().parent / "rules_layer.py")
        rules = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rules)
        value = rules.describe_paths(top)["values"]["improve_root"][0]
    except Exception:  # the check never stops on a layer it cannot read: the default root is checked then
        value = DEFAULT_IMPROVE
    value = PurePosixPath(str(value).replace("\\", "/")).as_posix().strip("/")
    return (f"{value or DEFAULT_IMPROVE}/", LAYER_FILE)


def engine_repo(top: Path) -> bool:
    def named(data):
        try:
            return json.loads(text(data)).get("name") == "devenv"
        except (ValueError, AttributeError):
            return False
    plugin, manifest = top / ".claude-plugin" / "plugin.json", top / "baseline" / "manifest"
    if plugin.is_file() and manifest.is_file() and named(plugin.read_bytes()):
        return True
    data = blob(top, "HEAD", ".claude-plugin/plugin.json")
    return data is not None and blob(top, "HEAD", "baseline/manifest") is not None and named(data)


def check(top: Path, base_ref: str, email: str, rel: str, engine: bool, bare: bool = False) -> tuple:
    base = resolve(top, base_ref)
    if base is None:
        return EXIT_CONFIG, [f"publish: base {base_ref} does not resolve"]
    if resolve(top, "HEAD") is None:
        return EXIT_CONFIG, ["publish: HEAD does not resolve"]
    notes = []
    full = text(run_git(top, "rev-parse", "--symbolic-full-name", base_ref).stdout).strip()
    if not full.startswith("refs/remotes/"):
        notes.append(f"publish: note base {base_ref} is not a remote ref")
    if bare:
        notes.append("publish: note bare repository: the index is not checked")
    prefixes = (layer_paths(top) if not bare else (f"{DEFAULT_IMPROVE}/", LAYER_FILE)) + \
        (ENGINE_PATHS if engine else ())

    # 1. Read everything a push would send before any list file runs.
    before = state(top)
    commits = [c for c in text(git(top, "rev-list", "--reverse", f"{base}..HEAD")).split() if c]
    index = [] if bare else sorted(p for p in (text(p) for p in git(top, "ls-files", "-z", "--cached").split(b"\0"))
                                   if p and layer_hit(p, prefixes))
    trees = {}
    data = [read_commit(top, sha, trees, prefixes) for sha in commits]
    tags = read_tags(top, list(before[1]))

    # 2. Run the list files, then make sure they changed nothing that a push would send.
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        labels, files = forbidden_list(top, base, base_ref, rel, folder)
        number = {label: f"F{i:02d}" for i, label in enumerate(labels, 1)}
        found, queries, asked = [], [], {}

        def ask(path: str, label: str, line: str) -> int:
            """The index of one exemption question (asked once per distinct one)."""
            key = (path, label, line)
            if key not in asked:
                asked[key] = len(queries)
                queries.append(list(key))
            return asked[key]

        def hits(where: str, value: str, exempt_path=None) -> None:
            for label in labels_in(labels, value):
                q = ask(exempt_path, label, value) if exempt_path is not None else None
                found.append((f"publish: {where}:{number[label]}", q, label))

        found += [(f"publish: index tracks {masked(labels, p)}", None, None) for p in index]
        for c in data:
            short = c["short"]
            for role, name, address in c["people"]:
                if address != email:
                    found.append((f"publish: {short} {role} {shown(address)}", None, None))
            for role, name, _ in c["people"]:
                hits(f"{short} {role}-name", name)
            found += [(f"publish: {short} tracks {masked(labels, p)}", None, None) for p in c["tracks"]]
            for line in c["message"].split("\n"):
                hits(f"{short} message", line)
            for p in c["new_paths"]:
                for label in labels_in(labels, p):
                    found.append((f"publish: {short} path:{number[label]}", ask(p, label, p), label))
            for p, line in c["lines"]:
                hits(f"{short} {masked(labels, p)}", line, exempt_path=p)
        for tag, objects in tags:
            name = masked(labels, tag)
            hits(f"tag {name} name", tag)
            for tagger, message in objects:
                if tagger is not None:
                    if tagger[1] != email:
                        found.append((f"publish: tag {name} tagger {shown(tagger[1])}", None, None))
                    hits(f"tag {name} tagger-name", tagger[0])
                for line in message.split("\n"):
                    hits(f"tag {name} message", line)
        names = {"base": f"{base_ref}:{rel}", "HEAD": f"HEAD:{rel}"}
        exempt, side = exempted(files, folder, names, queries)
    if state(top) != before or resolve(top, base_ref) != base:
        raise Stop("publish: the repository changed while a list file ran")

    counts = {}
    for _, q, label in found:
        if q is not None and exempt[q]:
            counts[number[label]] = counts.get(number[label], 0) + 1
    notes += [f"publish: note exempt {n} {counts[n]} by {side}" for n in sorted(counts)]
    if "base" not in files:
        notes.append(f"publish: note the list {rel} is not at the base")
    elif "HEAD" not in files:
        notes.append(f"publish: note the list {rel} is not at HEAD")
    lines = [line for line, q, _ in found if q is None or not exempt[q]]
    if lines:
        return EXIT_FAIL, lines + notes
    at = " and ".join(s for s in ("base", "HEAD") if s in files)
    return 0, notes + [f"publish: PASS {len(commits)} commits {base_ref}..HEAD (base {base[:SHORT]}, HEAD "
                       f"{before[0][:SHORT]}), list {rel} at {at}, {len(labels)} labels"]


def parse(args: list):
    opts = {"--base": None, "--email": None, "--forbidden": DEFAULT_LIST}
    engine = True
    i = 0
    while i < len(args):
        a = args[i]
        if a in opts and i + 1 < len(args):
            opts[a], i = args[i + 1], i + 2
            continue
        if a == "--no-engine-repo":
            engine = False
            i += 1
            continue
        raise ValueError(f"unknown or incomplete argument {a}")
    if not opts["--base"] or not (opts["--email"] or "").strip():
        raise ValueError("--base and --email are required")
    return opts["--base"], opts["--email"].strip(), opts["--forbidden"], engine


def repository(cwd: Path):
    """(the folder git commands run in, bare) or None when the current folder is not in a repository."""
    proc = run_git(cwd, "rev-parse", "--is-bare-repository")
    if proc.returncode != 0:
        return None
    if text(proc.stdout).strip() == "true":
        out = text(run_git(cwd, "rev-parse", "--absolute-git-dir").stdout).strip()
        return (Path(out), True) if out else None
    out = text(run_git(cwd, "rev-parse", "--show-toplevel").stdout).strip()
    return (Path(out), False) if out else None


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        base, email, rel, engine = parse(args)
    except ValueError as exc:
        print(f"publish_check: {exc}\n{USAGE}", file=sys.stderr)
        return EXIT_USAGE
    found = repository(Path.cwd())
    if found is None:
        print("publish: the current folder is not in a git repository")
        return EXIT_CONFIG
    top, bare = found
    if Path(rel).is_absolute():
        try:
            rel = Path(rel).resolve().relative_to(top.resolve()).as_posix()
        except ValueError:
            print(f"publish_check: --forbidden names a file outside the repository\n{USAGE}", file=sys.stderr)
            return EXIT_USAGE
    rel = PurePosixPath(rel).as_posix()
    try:
        code, lines = check(top, base, email, rel, engine and engine_repo(top), bare)
    except Stop as exc:
        code, lines = EXIT_CONFIG, [str(exc)]
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("publish_check.py", main) if usage_log else main())
