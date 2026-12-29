#!/usr/bin/env python3
"""Runs every tests/test_*.py of a root as its own process, in parallel, and checks that none was left out.

  test_runner.py [--root DIR] [--only NAME [NAME ...] | --changed BASE [--list]] [--jobs N | --serial]
                 [--timeout SECONDS] [--log FILE]

--root     the folder whose tests/ is run (default: the folder this script's scripts/ sits in).
--only     run just these files of tests/ (names such as `test_x.py`, not paths; a name given twice runs once) and not
           the whole folder. A name that is not a tests/test_*.py file stops the run before anything starts: the
           names are listed on stderr and the exit code is 2. The line `only <k> of <n> files` is printed before the
           summary, and the check that no file was left out is made against the chosen files. Without `--only`
           every file runs, as before.
--changed  run the files of tests/ that reach what changed since the commit BASE: the paths of `git diff --name-only
           BASE` (commits and uncommitted changes; a rename counts under both names) and the untracked files git does
           not ignore. A test file is picked when it changed itself; when its text names a changed file by its file
           name, or a changed `.py` by its module name, as a whole word; when it names in the same way a
           `scripts/*.py` that loads a changed `scripts/*.py` (one step, no further); or when it cannot be read or
           parsed. A test file that imports a picked one is picked too, to the end of the chain, also through another
           `.py` file of tests/ (an import statement, `import_module("x")`, or a path `... / "x.py"`). As
           `dispatch plan` does, `test_crossplatform.py`, `test_docs.py` and `test_baseline.py` are added when code
           under a `scripts` folder changed, and `test_docs.py` when a `.md` file changed (each only when tests/ holds
           it). `test_docs.py` is picked with every other change too: it scans every published file. Code is every file but `.md`, `.txt` and `.rst`. One `pick <name>: <reasons>` line per picked file
           goes to standard output before the run, which is then that of `--only`. When the files cannot be picked,
           every file runs and one `whole: <reason>` line per reason says why: BASE is no commit; git does not answer;
           the root is not the top of its work tree; a file of tests/ other than tests/test_*.py changed (a test
           helper); scripts/test_runner.py changed; a file under baseline/ changed (tests read that bundle folder by
           folder); no test file reaches a changed code file; nothing but `test_docs.py` would be picked. When nothing changed, nothing runs and the exit code is 3. Not with `--only`.
--list     with `--changed`: print the `pick` or `whole` lines and `picked <k> of <n> files`, and run nothing.
--jobs     files run at the same time (default 2, so other work on the machine keeps its CPU; never above the number
           of files, whatever the value).
--serial   one file at a time (same as --jobs 1).
--timeout  seconds one file may run (default 1800). A file past it is stopped with everything it started and logged as
           `timeout`.
--log      the log file (default: a new `devenv-test-<date>-<pid>.log` in the system temp folder, outside the root).
           Every run writes the log anew and empties `<log>.d/` of `*.txt` first, so a path can be used again. A path
           that already exists is used only when it is a regular file whose every line is a log line of this runner
           (an empty file too); anything else (another file, a folder, a pipe) is left as it is and the run stops with
           exit 2. `<log>.d/` is emptied only beside such a log; beside a new log its files are kept.

Each file runs as `nice -n 10 <this python> -m unittest discover -s tests -p <file>` with the root as working
directory (without `nice` when the system has none), in a process group of its own. When the file ends, whatever it
leaves running in that group gets SIGTERM, and SIGKILL one second later if it is still there. The log has one line per
file, written when the file ends:

  <file> rc=<exit code> ran=<tests run> ok|failed|timeout|skipped|alone-ok|alone-failed secs=<seconds>

and the full output of each file is `<log>.d/<file>.txt`. A file is `ok` only when it exits 0 and prints a `Ran N
tests` line with N above 0; it is `skipped` when it is `ok` and every one of its N tests was skipped (not a failure,
but counted apart).

When files ran beside each other (jobs 2 or more) and 1 to 3 of them ended `failed`, each of these runs once more
after every file has ended, one at a time, with the same command and time limit. Its second log line is `alone-ok` or
`alone-failed` (the `failed` line stays) and its output is `<log>.d/<file>.alone.txt`. It is `alone-ok` only when it
is `ok`, ran at least as many tests as beside the other files and skipped no more of them than there (none at all
when that run ended with no result line). A `timeout` file is never run again, and neither is any file when more than
3 failed. Limit: the runner cannot tell a real fault that shows only now and then from one that load caused, so look
at an `unstable` file on its own. A runner from before the `alone-` lines refuses a log that holds one, so do not
share a `--log` path between versions.

On standard output come one line per file that passed alone, which no option turns off, and then the summary (an
`--only` run adds its `only` line before them), counted from the log read back and from a fresh look at tests/ after
the run:

  unstable <file>: failed beside other files, passed alone
  files <log lines>/<files found> rc0 <n> ran <n> failed <n> timeout <n> skipped <n> log <path> unstable <n>

<log lines> and `ran` count the runs beside each other, not the `alone-` ones. A file that passed alone counts in
`rc0` (files that exited 0) and `unstable`, not in `failed`.

The file names in the log must be the names found after the run; a name on one side only is listed on stderr. Files
named test_*.py in sub-folders of tests/ are not run; when there are any, one stderr line lists them.

Exit codes: 0 every file ok, skipped or `unstable` and the names in the log equal the names found; 1 any file timed
out, or failed and did not pass alone, or the names differ (a file added, removed or swapped during the run, or a log
line lost); 3 `--changed` with no changed file (nothing was run); 2 usage, a root that is not
a folder, no tests/test_*.py, an `--only` name that is not one of them, or a `--log` path that is not a log of this
runner; 130 stopped by SIGINT, SIGTERM or SIGHUP (running files are stopped, the log keeps what it has). Limit: SIGKILL
of the runner cannot be handled; the files it started then run on without a time limit.
"""
import argparse
import ast
import fnmatch
import importlib.util
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path, PurePosixPath

DEFAULT_TIMEOUT = 1800.0
DEFAULT_JOBS = 2
NICE = shutil.which("nice")
RAN = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)
SKIPPED = re.compile(r"^(?:OK|FAILED) \(.*?\bskipped=(\d+)", re.MULTILINE)
GRACE = 1.0  # seconds between SIGTERM and SIGKILL for what a file left running
ALONE_LIMIT = 3  # failed files that run once more alone; when more failed, none does: that is no passing load
LOG_LINE = re.compile(r"\S+ rc=-?\d+ ran=\d+ (?:ok|failed|timeout|skipped|alone-ok|alone-failed) secs=\d+(?:\.\d+)?")
NOTHING_CHANGED = 3  # the exit code of `--changed` with no changed file: nothing ran, so it is not a pass
DOC_SUFFIXES = (".md", ".txt", ".rst")  # a changed file with another suffix, or with none, is code
SCRIPTS_TESTS = ("test_crossplatform.py", "test_docs.py", "test_baseline.py")  # dispatch_check.PLAN_SCRIPTS_TESTS
GIT_TIMEOUT = 60.0


def positive(kind):
    def parse(text):
        try:
            value = kind(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"not a number: {text!r}")
        if not value > 0:
            raise argparse.ArgumentTypeError(f"must be above 0: {text!r}")
        return value
    return parse


def find_tests(root):
    return sorted(p.name for p in (root / "tests").glob("test_*.py") if p.is_file())


def find_nested_tests(root):
    tests = root / "tests"
    return sorted(p.relative_to(tests).as_posix() for p in tests.rglob("test_*.py")
                  if p.is_file() and p.parent != tests)


def git(root, *args):
    """What `git -C root` prints, or None when it exits non-zero. OSError and TimeoutExpired pass through."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    proc = subprocess.run(["git", "-C", str(root), *args], stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=GIT_TIMEOUT, env={**env, "GIT_NO_REPLACE_OBJECTS": "1"})
    return proc.stdout if proc.returncode == 0 else None


def changed_files(root, base):
    """(the paths below `root` changed since the commit `base`, None), or (None, why they cannot be told)."""
    silent = "git does not answer for the root"
    try:
        top = git(root, "rev-parse", "--show-toplevel")
        if top is None:
            return None, silent
        if not Path(os.fsdecode(top).rstrip("\r\n")).samefile(root):
            return None, "the root is not the top of its git work tree"
        commit = git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{base}^{{commit}}")
        if commit is None:
            return None, f"the base {base!r} is not a commit git can resolve"
        # --no-renames: the old name of a renamed file is a changed name too, and tests may still name it
        tracked = git(root, "diff", "--name-only", "--no-renames", "-z", commit.decode("ascii").strip(), "--")
        new = git(root, "ls-files", "--others", "--exclude-standard", "-z")
    except (OSError, subprocess.TimeoutExpired):
        return None, silent
    if tracked is None or new is None:
        return None, silent
    paths = {os.fsdecode(p) for p in (tracked + new).split(b"\0") if p}
    return sorted(p for p in paths if "__pycache__" not in p.split("/")), None


def word_of(rel):
    """The pattern of the words that name the file `rel`: its file name, and the module name of a `.py`."""
    p = PurePosixPath(rel)
    words = [p.name, p.stem] if p.suffix == ".py" else [p.name]
    return re.compile(r"(?<![A-Za-z0-9_])(?:" + "|".join(map(re.escape, words)) + r")(?![A-Za-z0-9_])")


def loaders(root, script):
    """The names of the other scripts/*.py of `root` that load the script `script` (a file name). A script that cannot
    be read counts as one. Ceiling: the load forms are read from the text (import, `*sibling("x")`, `/ "x.py"`,
    `with_name("x.py")`); add a form here when a script starts to use another."""
    stem = re.escape(PurePosixPath(script).stem)
    loads = re.compile(rf"""sibling\(\s*["']{stem}["']|(?:with_name\(|/)\s*["']{stem}\.py["']|"""
                       rf"""^\s*(?:import|from)\s+{stem}\b""", re.MULTILINE)
    found = []
    for other in sorted((root / "scripts").glob("*.py")):
        if other.name == script:
            continue
        try:
            if loads.search(other.read_text(encoding="utf-8")):
                found.append(other.name)
        except (OSError, UnicodeError):
            found.append(other.name)
    return found


def imported_names(text):
    """The names the Python source `text` may import a module by: those of its import statements and of
    `import_module("x")`, and `x` of a path `... / "x.py"` (a test file loaded by its path)."""
    found = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            found += [node.module or "", *(alias.name for alias in node.names)]
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and isinstance(node.right, ast.Constant):
            value = str(node.right.value)
            if value.endswith(".py"):
                found.append(value[:-len(".py")])
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) \
                and getattr(node.func, "attr", getattr(node.func, "id", "")) in ("import_module", "__import__"):
            found.append(str(node.args[0].value))
    return {name.rsplit(".", 1)[-1] for name in found}


def pick_tests(root, changed, names):
    """({test file of `names`: why it is picked}, [why every file must run instead]) for the changed paths."""
    picked, whole, texts, imports, unread = {}, [], {}, {}, []

    def pick(test, why):
        if test in names and why not in picked.setdefault(test, []):
            picked[test].append(why)

    for name in sorted(p.name for p in (root / "tests").glob("*.py")):  # a helper can be a link between two tests
        try:
            text = (root / "tests" / name).read_text(encoding="utf-8")
            if name in names:
                texts[name] = text
            imports[name] = imported_names(text)
        except (OSError, UnicodeError, SyntaxError, ValueError):
            unread.append(name)
            pick(name, "cannot be read")
    for rel in changed:
        p = PurePosixPath(rel)
        in_tests = p.parts[0] == "tests"
        test_file = in_tests and len(p.parts) == 2 and fnmatch.fnmatchcase(p.name, "test_*.py")
        code = p.suffix not in DOC_SUFFIXES
        if in_tests and not test_file:
            whole.append(f"a test helper changed: {rel}")
        if rel == "scripts/test_runner.py":
            whole.append(f"the runner changed: {rel}")
        if p.parts[0] == "baseline":  # tests read the bundle folder by folder, so no name leads to all of them
            whole.append(f"a file of the baseline bundle changed: {rel}")
        if test_file:
            pick(p.name, "changed")
        searched = [(word_of(rel), f"names {rel}")]
        if len(p.parts) == 2 and p.parts[0] == "scripts" and p.suffix == ".py":
            searched += [(word_of(other), f"names scripts/{other}, which loads {rel}")
                         for other in loaders(root, p.name)]
        reached = False
        for word, why in searched:
            for test, text in texts.items():
                if word.search(text):
                    pick(test, why)
                    reached = True
        if code and not in_tests and not reached:
            whole.append(f"no test file reaches {rel}")
        if code and "scripts" in p.parts[:-1]:
            for test in SCRIPTS_TESTS:
                pick(test, "always run with a code change under scripts/")
        if p.suffix == ".md":
            pick("test_docs.py", "always run with a .md change")
    reached = list(dict.fromkeys([*picked, *unread]))
    for name in reached:  # the list grows while it is walked: an importer of an importer is reached too
        for other, found in imports.items():
            if other != name and name.removesuffix(".py") in found:
                pick(other, f"imports tests/{name}")
                if other not in reached:
                    reached.append(other)
    if not whole and not picked:
        whole.append("no test file is picked for the changed files")
    if "test_docs.py" not in picked:  # it scans every published file, so any change can break it; not its importers
        pick("test_docs.py", "always run with a change")
    return picked, whole


def group_alive(pgid):
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def reap_group(pgid, leader=None):
    """SIGTERM what is left in the process group, SIGKILL after GRACE. `leader` is polled so a zombie leader is gone."""
    if not group_alive(pgid):
        return
    try:
        os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    end = time.monotonic() + GRACE
    while time.monotonic() < end:
        if leader is not None:
            leader.poll()
        if not group_alive(pgid):
            return
        time.sleep(0.02)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def log_problem(log_path):
    """Why `log_path` may not be written (a path that exists and is not a regular file holding only this runner's log
    lines), or None. The file is read line by line and never when it is not a regular file, so a pipe never blocks."""
    try:
        mode = os.stat(log_path).st_mode
    except FileNotFoundError:
        return None
    except OSError as exc:
        return f"cannot be checked ({type(exc).__name__})"
    if not stat.S_ISREG(mode):
        return "not a regular file"
    try:
        with open(log_path, encoding="utf-8") as f:
            for line in f:
                if not LOG_LINE.fullmatch(line.rstrip("\n")):
                    return "not a runner log (a line is not `<file> rc=N ran=N <status> secs=N`)"
    except (OSError, UnicodeDecodeError) as exc:
        return f"not a runner log ({type(exc).__name__})"
    return None


class Runner:
    def __init__(self, root, timeout, log_path):
        self.root, self.timeout = root, timeout
        self.out_dir = Path(str(log_path) + ".d")
        ours = log_path.is_file()  # main() checked it: an existing log is this runner's
        self.out_dir.mkdir(parents=True, exist_ok=True)
        if ours:
            for old in self.out_dir.glob("*.txt"):
                old.unlink()
        self.log = open(log_path, "w", encoding="utf-8")
        self.lock = threading.Lock()
        self.active = {}  # process group id -> the file's process, for the files running now
        self.stopped = False

    def run_file(self, name, beside=None):
        """Run one file, write its log line and return (status, (tests run, of them skipped)), or None when stopped.
        `beside` are those counts of its failed run beside other files: the file then runs once more, alone."""
        started = time.monotonic()
        status = None
        out_path = self.out_dir / (f"{name}.txt" if beside is None else f"{name}.alone.txt")
        with open(out_path, "wb") as out:
            with self.lock:
                if self.stopped:
                    return
                lead = [NICE, "-n", "10"] if NICE else []
                proc = subprocess.Popen(
                    [*lead, sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", name], cwd=self.root,
                    stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True,
                    env={"DEVENV_USAGE_LOG": "off", **os.environ})  # tests leave no line in the real usage record
                self.active[proc.pid] = proc
            try:
                rc = proc.wait(timeout=self.timeout)
            except subprocess.TimeoutExpired:
                status = "timeout"
                reap_group(proc.pid, proc)
                rc = proc.wait()
            else:
                reap_group(proc.pid)
            finally:
                with self.lock:
                    self.active.pop(proc.pid, None)
        text = out_path.read_text(encoding="utf-8", errors="replace")
        found, skipped = list(RAN.finditer(text)), SKIPPED.findall(text)
        ran = int(found[-1][1]) if found and status != "timeout" else 0
        # the skips of the result line after the last `Ran`, not of one that a failure message quotes above it
        result = SKIPPED.search(text, found[-1].end()) if found else None
        skips = int(result[1]) if result else 0  # 0 with no result to read, so that run allows no skip alone
        if status is None:
            status = "ok" if rc == 0 and ran > 0 else "failed"
            if status == "ok" and skipped and int(skipped[-1]) == ran:
                status = "skipped"
        if beside is not None:  # a count that fell short beside (a class or an import that failed) must hide no skip
            status = "alone-ok" if status == "ok" and ran >= beside[0] and skips <= beside[1] else "alone-failed"
        secs = time.monotonic() - started
        with self.lock:
            if not self.stopped:
                self.log.write(f"{name} rc={rc} ran={ran} {status} secs={secs:.1f}\n")
                self.log.flush()
        return status, (ran, skips)

    def stop(self):
        with self.lock:
            self.stopped = True
            running = list(self.active.items())
        for pgid, proc in running:
            reap_group(pgid, proc)


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="test_runner.py", description="Run every tests/test_*.py as its own process.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--only", nargs="+", action="extend", metavar="NAME")
    parser.add_argument("--changed", metavar="BASE")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--jobs", type=positive(int))
    parser.add_argument("--serial", action="store_true")
    parser.add_argument("--timeout", type=positive(float), default=DEFAULT_TIMEOUT)
    parser.add_argument("--log", type=Path)
    args = parser.parse_args(argv)
    if args.serial and args.jobs is not None:
        parser.error("--serial and --jobs cannot be used together")
    if args.only is not None and args.changed is not None:
        parser.error("--only and --changed cannot be used together")
    if args.list and args.changed is None:
        parser.error("--list needs --changed")
    return args


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    root = args.root.resolve()
    if not root.is_dir():
        print(f"test_runner: --root is not a folder: {root}", file=sys.stderr)
        return 2
    names = find_tests(root)
    if not names:
        print(f"test_runner: no tests/test_*.py under {root}", file=sys.stderr)
        return 2
    chosen = None
    if args.only is not None:
        chosen = list(dict.fromkeys(args.only))  # a name given twice runs once
        unknown = [n for n in chosen if n not in names]
        if unknown:
            print(f"test_runner: --only names not in tests/ as test_*.py: {', '.join(unknown)}; nothing was run.",
                  file=sys.stderr)
            return 2
        total, names = len(names), sorted(chosen)
    elif args.changed is not None:
        changed, problem = changed_files(root, args.changed)
        if changed == []:
            print(f"test_runner: no file changed since {args.changed}; nothing was run.", file=sys.stderr)
            return NOTHING_CHANGED
        picked, whole = ({}, [problem]) if problem else pick_tests(root, changed, names)
        for reason in whole:
            print(f"whole: {reason}")
        if not whole:
            chosen = sorted(picked)
            for test in chosen:
                why = picked[test]
                more = f"; {len(why) - 3} more" if len(why) > 3 else ""
                print(f"pick {test}: {'; '.join(why[:3])}{more}")
        if args.list:
            print(f"picked {len(names if chosen is None else chosen)} of {len(names)} files")
            return 0
        sys.stdout.flush()
        if chosen is not None:
            total, names = len(names), chosen
    log_path = args.log or Path(tempfile.gettempdir()) / f"devenv-test-{datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}.log"
    log_path = log_path.resolve()
    problem = log_problem(log_path)
    if problem is not None:
        print(f"test_runner: --log {log_path}: {problem}; it is left as it is. Give a new path or a log of this "
              f"runner.", file=sys.stderr)
        return 2
    if args.serial:
        jobs = 1
    elif args.jobs is not None:
        jobs = min(args.jobs, len(names))
    else:
        jobs = min(DEFAULT_JOBS, len(names))
    runner = Runner(root, args.timeout, log_path)
    # A kill of the runner stops the files too. The signals are set explicitly: a runner started in the background
    # by a shell inherits SIGINT (and with nohup SIGHUP) as ignored, and would then not stop on it.
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, signal.default_int_handler)
    pool = ThreadPoolExecutor(max_workers=jobs)
    try:
        results = [future.result() for future in [pool.submit(runner.run_file, name) for name in names]]
        again = [(name, result[1]) for name, result in zip(names, results) if result[0] == "failed"]
        if jobs > 1 and len(again) <= ALONE_LIMIT:
            for name, beside in again:  # through the pool, so that a signal finds the file in `active` and stops it
                pool.submit(runner.run_file, name, beside).result()
        pool.shutdown()
    except KeyboardInterrupt:
        runner.stop()
        pool.shutdown(wait=True, cancel_futures=True)
        print(f"test_runner: interrupted; the log so far is {log_path}", file=sys.stderr)
        return 130
    finally:
        runner.log.close()
    rows = [line.split() for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    unstable = sorted(r[0] for r in rows if r[3] == "alone-ok")
    rows = [r for r in rows if not r[3].startswith("alone-")]
    rc0 = sum(1 for r in rows if r[1] == "rc=0" or r[0] in unstable)
    ran = sum(int(r[2].split("=")[1]) for r in rows)
    failed = sum(1 for r in rows if r[3] == "failed" and r[0] not in unstable)
    timeouts = sum(1 for r in rows if r[3] == "timeout")
    skipped = sum(1 for r in rows if r[3] == "skipped")
    logged, found = sorted(r[0] for r in rows), find_tests(root)
    if chosen is not None:
        found = [n for n in found if n in chosen]  # a chosen file deleted during the run stays a name on one side
        print(f"only {len(names)} of {total} files")
    for name in unstable:
        print(f"unstable {name}: failed beside other files, passed alone")
    print(f"files {len(rows)}/{len(found)} rc0 {rc0} ran {ran} failed {failed} timeout {timeouts} "
          f"skipped {skipped} log {log_path} unstable {len(unstable)}")
    if logged != found:
        print(f"test_runner: names differ: not in the log: {sorted(set(found) - set(logged)) or '-'}; "
              f"not in tests/ now: {sorted(set(logged) - set(found)) or '-'}; "
              f"more than one log line: {sorted({n for n in logged if logged.count(n) > 1}) or '-'}", file=sys.stderr)
    nested = find_nested_tests(root)
    if nested:
        print(f"test_runner: {len(nested)} test_*.py in sub-folders of tests/ not run: {', '.join(nested)}",
              file=sys.stderr)
    return 0 if logged == found and failed == 0 and timeouts == 0 and rc0 == len(rows) else 1


if __name__ == "__main__":
    try:  # one usage line per run (usage_log.py); without that file the run is the same
        usage_spec = importlib.util.spec_from_file_location("usage_log", Path(__file__).with_name("usage_log.py"))
        usage_log = importlib.util.module_from_spec(usage_spec)
        usage_spec.loader.exec_module(usage_log)
    except Exception:
        usage_log = None
    sys.exit(usage_log.command("test_runner.py", main) if usage_log else main())
