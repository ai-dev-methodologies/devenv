#!/usr/bin/env python3
"""Runs every tests/test_*.py of a root as its own process, in parallel, and checks that none was left out.

  test_runner.py [--root DIR] [--only NAME [NAME ...]] [--jobs N | --serial] [--timeout SECONDS] [--log FILE]

--root     the folder whose tests/ is run (default: the folder this script's scripts/ sits in).
--only     run just these files of tests/ (names such as `test_x.py`, not paths; a name given twice runs once) and not
           the whole folder. A name that is not a tests/test_*.py file stops the run before anything starts: the
           names are listed on stderr and the exit code is 2. The line `only <k> of <n> files` is printed before the
           summary, and the check that no file was left out is made against the chosen files. Without `--only`
           every file runs, as before.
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

  <file> rc=<exit code> ran=<tests run> ok|failed|timeout|skipped secs=<seconds>

and the full output of each file is `<log>.d/<file>.txt`. A file is `ok` only when it exits 0 and prints a `Ran N
tests` line with N above 0; it is `skipped` when it is `ok` and every one of its N tests was skipped (not a failure,
but counted apart). The only line on standard output is the summary (an `--only` run adds its `only` line before it),
counted from the log read back and from a fresh look at tests/ after the run:

  files <log lines>/<files found> rc0 <files with exit 0> ran <tests run> failed <n> timeout <n> skipped <n> log <path>

The file names in the log must be the names found after the run; a name on one side only is listed on stderr. Files
named test_*.py in sub-folders of tests/ are not run; when there are any, one stderr line lists them.

Exit codes: 0 every file ok or skipped and the names in the log equal the names found; 1 any file failed or timed out,
or the names differ (a file added, removed or swapped during the run, or a log line lost); 2 usage, a root that is not
a folder, no tests/test_*.py, an `--only` name that is not one of them, or a `--log` path that is not a log of this
runner; 130 stopped by SIGINT, SIGTERM or SIGHUP (running files are stopped, the log keeps what it has). Limit: SIGKILL
of the runner cannot be handled; the files it started then run on without a time limit.
"""
import argparse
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
from pathlib import Path

DEFAULT_TIMEOUT = 1800.0
DEFAULT_JOBS = 2
NICE = shutil.which("nice")
RAN = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)
SKIPPED = re.compile(r"^(?:OK|FAILED) \(.*?\bskipped=(\d+)", re.MULTILINE)
GRACE = 1.0  # seconds between SIGTERM and SIGKILL for what a file left running
LOG_LINE = re.compile(r"\S+ rc=-?\d+ ran=\d+ (?:ok|failed|timeout|skipped) secs=\d+(?:\.\d+)?")  # run_file writes these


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

    def run_file(self, name):
        started = time.monotonic()
        status = None
        out_path = self.out_dir / f"{name}.txt"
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
        found, skipped = RAN.findall(text), SKIPPED.findall(text)
        ran = int(found[-1]) if found and status != "timeout" else 0
        if status is None:
            status = "ok" if rc == 0 and ran > 0 else "failed"
            if status == "ok" and skipped and int(skipped[-1]) == ran:
                status = "skipped"
        secs = time.monotonic() - started
        with self.lock:
            if not self.stopped:
                self.log.write(f"{name} rc={rc} ran={ran} {status} secs={secs:.1f}\n")
                self.log.flush()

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
    parser.add_argument("--jobs", type=positive(int))
    parser.add_argument("--serial", action="store_true")
    parser.add_argument("--timeout", type=positive(float), default=DEFAULT_TIMEOUT)
    parser.add_argument("--log", type=Path)
    args = parser.parse_args(argv)
    if args.serial and args.jobs is not None:
        parser.error("--serial and --jobs cannot be used together")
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
        for future in [pool.submit(runner.run_file, name) for name in names]:
            future.result()
        pool.shutdown()
    except KeyboardInterrupt:
        runner.stop()
        pool.shutdown(wait=True, cancel_futures=True)
        print(f"test_runner: interrupted; the log so far is {log_path}", file=sys.stderr)
        return 130
    finally:
        runner.log.close()
    rows = [line.split() for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    rc0 = sum(1 for r in rows if r[1] == "rc=0")
    ran = sum(int(r[2].split("=")[1]) for r in rows)
    failed = sum(1 for r in rows if r[3] == "failed")
    timeouts = sum(1 for r in rows if r[3] == "timeout")
    skipped = sum(1 for r in rows if r[3] == "skipped")
    logged, found = sorted(r[0] for r in rows), find_tests(root)
    if chosen is not None:
        found = [n for n in found if n in chosen]  # a chosen file deleted during the run stays a name on one side
        print(f"only {len(names)} of {total} files")
    print(f"files {len(rows)}/{len(found)} rc0 {rc0} ran {ran} failed {failed} timeout {timeouts} "
          f"skipped {skipped} log {log_path}")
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
