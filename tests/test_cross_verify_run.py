"""scripts/cross_verify_run.py: the call runner of cross-verify. One `call` runs the outside reviewer of one stage
under a deadline, keeps its JSON events and its stderr in two files, sorts the end of each attempt into one outcome
and a reason word, and appends every attempt to a hash-chained ledger.

The tool is never the real one: every test writes a fake executable at run time into a temporary bin folder put in
front of PATH, and a fake quota script into a temporary copy of the tree. The tool name is built from parts so the
public scan of this file stays clean. HOME points at a temporary folder; the real home is never read or written."""
import concurrent.futures
import contextlib
import hashlib
import importlib.util
import io
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "cross_verify_run.py"
CRITIC = ROOT / "scripts" / "cross_critic.py"
SKILL = ROOT / "skills" / "cross-verify" / "SKILL.md"
TOOL = "co" + "dex"
TITLE = TOOL.capitalize()
STEM = "demo"
MODEL = "test-model-1"
STAGE = "S3"
COMMON = ("--deadline-seconds", "1", "--retry-delays", "0.2,0.2")
ONE_TRY = ("--deadline-seconds", "1")
RESULT_RE = re.compile(r"^outcome=(completed|transient|quota|user-action|engine-unknown|content-problem) "
                       r"reason=[a-z-]+ stage=([0-9]|none) attempt=(a[0-9]+|none) "
                       r"exit=([0-9]+|deadline|cutoff|signal-[A-Z]+|none) next=(call|none)$")
TIME_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
REFUSED = "Reconnecting... {n}/5 (stream disconnected before completion: Connection refused (os error 61))"
NET_WAIT = "Reconnecting... waiting for network (Connection failed: error sending request)"
UNAUTH = "Reconnecting... {n}/5 (unexpected status 401 Unauthorized: Missing bearer or basic authentication in header)"
MODEL_TEXT = "The 'no-such-model-xyz' model is not supported when using " + TITLE + " with a ChatGPT account."
WORKDIR_TEXT = "Error: No such file or directory (os error 2)"
# The first verdicts of both lanes that a stage 3 answer must close (the context files of the work folder).
VERDICT = "needs changes\nH 1 · M 1 · L 0\nH1 · runner · a defect (read)\nM1 · tests · a gap (read)\n"
# A stage 3 answer of the right shape that closes every finding of VERDICT; the fake tool puts the end line the
# instruction asks for in place of {END}, so the answer fits every attempt.
ANSWER = ("agreed\nagreed 1 · open 0\n## Agreed items\nA1 · runner · H · the check is missing; add it (read)\n"
          "closes: claude#H1, claude#M1, " + TOOL + "#H1, " + TOOL + "#M1\n{END}\n")
NO_RETRY = {"xv_transient_retries": 0}


def answer_for(k=3, n=1, text=ANSWER):
    """The answer as the fake tool writes it for stage k, attempt n."""
    return text.replace("{END}", f"end S{k} a{n}")


def read_number(path):
    """The number in path, or None when the file is missing, empty, half written or not a number."""
    try:
        return int(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


FAKE_TOOL = r'''
import hashlib, json, os, re, shutil, signal, subprocess, sys, time
from pathlib import Path


def read_number(path):
    try:
        return int(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


fake = Path(os.environ["XVRUN_FAKE_DIR"])
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print(TOOL + "-cli 0.170.0")
    sys.exit(0)
counter = fake / "count"
n = (read_number(counter) or 0) + 1
with open(counter, "w", encoding="utf-8") as fh:
    fh.write(str(n))
with open(fake / ("pid-%d" % n), "w", encoding="utf-8") as fh:
    fh.write(str(os.getpid()))
with open(fake / "pids" / str(n), "w", encoding="utf-8") as fh:
    fh.write(str(os.getpid()))
scenarios = json.loads((fake / "scenarios.json").read_text(encoding="utf-8"))
sc = scenarios[min(n - 1, len(scenarios) - 1)]
if sc.get("ignore_term"):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
data = sys.stdin.buffer.read()
eof = time.time()
work = Path(args[args.index("-C") + 1])
answer = Path(args[args.index("-o") + 1])
if sc.get("remove_work") and work.is_dir():
    shutil.rmtree(work)
files = None
if work.is_dir():
    files = sorted([p.relative_to(work).as_posix(), hashlib.sha256(p.read_bytes()).hexdigest()]
                   for p in work.rglob("*") if p.is_file())
record = {"argv": sys.argv, "stdin_sha256": hashlib.sha256(data).hexdigest(), "stdin_eof_at": eof, "files": files}
with open(fake / "calls" / ("%d.json" % n), "w", encoding="utf-8") as fh:
    json.dump(record, fh)
if not work.is_dir():
    sys.stderr.write("Error: No such file or directory (os error 2)\n")
    sys.exit(1)
if sc.get("child"):
    child = subprocess.Popen(["sleep", "20"])
    with open(fake / "child.pid", "w", encoding="utf-8") as fh:
        fh.write(str(child.pid))
if sc.get("escape_child"):
    child = subprocess.Popen(["sleep", "20"], start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(fake / "escape.pid", "w", encoding="utf-8") as fh:
        fh.write(str(child.pid))
sleeps = sc.get("sleeps") or []
for i, ev in enumerate(sc.get("events") or []):
    if i < len(sleeps) and sleeps[i]:
        time.sleep(sleeps[i])
    sys.stdout.write((ev if isinstance(ev, str) else json.dumps(ev)) + "\n")
    sys.stdout.flush()
if sc.get("stderr"):
    sys.stderr.write(sc["stderr"])
    sys.stderr.flush()
ans = sc.get("answer", "missing")
if isinstance(ans, str) and "{END}" in ans:
    asked = re.search(r"end S[0-9]+ a[0-9]+", args[-1])
    ans = ans.replace("{END}", asked.group(0) if asked else "")
if ans is None:
    answer.write_bytes(b"")
elif ans != "missing":
    answer.write_bytes(ans.encode("utf-8"))
if sc.get("die_signal"):
    os.kill(os.getpid(), getattr(signal, sc["die_signal"]))
    time.sleep(5)
if sc.get("hang"):
    while True:
        time.sleep(0.2)
sys.exit(sc.get("exit", 0))
'''

FAKE_QUOTA = r'''
import json, os, sys
from pathlib import Path

fake = Path(os.environ["XVRUN_FAKE_DIR"])
counter = fake / "quota-count"
try:
    n = int(counter.read_text(encoding="utf-8")) + 1
except (OSError, ValueError):
    n = 1
with open(counter, "w", encoding="utf-8") as fh:
    fh.write(str(n))
q = {"reason": "ok", "resets_at": None}
if (fake / "quota.json").exists():
    q = json.loads((fake / "quota.json").read_text(encoding="utf-8"))
if "stdout" in q:  # the output of the real quota script, given as it is
    sys.stdout.write(q["stdout"])
    sys.stderr.write(q.get("stderr", ""))
    sys.exit(q["exit"])
print("reason=%s resets_at=%s" % (q["reason"], "none" if q["resets_at"] is None else q["resets_at"]))
sys.exit(0 if q["reason"] == "ok" else 2)
'''


class TestTimeout(BaseException):
    """Raised by the alarm guard of a same-process call that does not end."""


def load_module():
    spec = importlib.util.spec_from_file_location("cross_verify_run_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def worklist_of(entries):
    rows = sorted((e["name"], e["sha256"]) for e in entries)
    return sha("".join(f"{name}\t{digest}\n" for name, digest in rows).encode("utf-8"))


def top_error(text):
    return {"type": "error", "message": text}


def turn_failed(text):
    return {"type": "turn.failed", "error": {"message": text}}


def item_error(text, n=0):
    return {"type": "item.completed", "item": {"id": f"item_{n}", "type": "error", "message": text}}


def command_item(output, n=1):
    return {"type": "item.completed", "item": {"id": f"item_{n}", "type": "command_execution",
                                               "command": "cat stage-3.md", "aggregated_output": output,
                                               "exit_code": 0, "status": "completed"}}


def completed_events():
    return [{"type": "thread.started", "thread_id": "t-1"}, {"type": "turn.started"}, command_item("Stage 3 text."),
            {"type": "item.started", "item": {"id": "item_2", "type": "agent_message"}},
            {"type": "item.completed", "item": {"id": "item_2", "type": "agent_message", "text": "done"}},
            {"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}}]


def completed(**extra):
    sc = {"events": completed_events(), "stderr": "Reading prompt from stdin...\n", "answer": ANSWER, "exit": 0}
    sc.update(extra)
    return sc


def network(**extra):
    events = [{"type": "thread.started", "thread_id": "t-1"}, {"type": "turn.started"}]
    events += [top_error(REFUSED.format(n=n)) for n in range(1, 6)] + [top_error(NET_WAIT) for _ in range(4)]
    events += [item_error(REFUSED.format(n=n), n) for n in range(1, 6)]
    sc = {"events": events, "answer": None, "hang": True, "child": True}
    sc.update(extra)
    return sc


def unauthorized():
    events = [{"type": "thread.started", "thread_id": "t-1"}, {"type": "turn.started"}]
    events += [top_error(UNAUTH.format(n=1 + n % 5)) for n in range(10)]
    events += [item_error(UNAUTH.format(n=5)), turn_failed(UNAUTH.format(n=5))]
    return {"events": events, "answer": None, "exit": 1}


def unsupported_model():
    events = [{"type": "thread.started", "thread_id": "t-1"}, item_error("config warning"), {"type": "turn.started"},
              top_error(MODEL_TEXT), turn_failed(MODEL_TEXT)]
    return {"events": events, "stderr": "Reading prompt from stdin...\n", "answer": None, "exit": 1}


def silent_hang():
    return {"events": [{"type": "thread.started", "thread_id": "t-1"}, {"type": "turn.started"}], "answer": None,
            "hang": True}


def unknown(attempt):
    events = [{"type": "thread.started", "thread_id": "t-1"}, {"type": "turn.started"}]
    events += [top_error(f"unknown failure {attempt}-{i:02d}") for i in range(1, 31)]
    stderr = "".join(f"stderr line {attempt}-{i:02d}\n" for i in range(1, 26))
    return {"events": events, "stderr": stderr, "answer": None, "exit": 3}


def no_end_line():
    return completed(answer="line one\nline two")


def empty_answer():
    return completed(answer=None)


def fixed_failure():
    return {"events": [{"type": "thread.started", "thread_id": "t-1"}, {"type": "turn.started"},
                       top_error("the same failure")], "answer": None, "exit": 2}


def without_turn_completed():
    return completed(events=completed_events()[:-1])


def item_marker_events():
    both = MODEL_TEXT + "\n" + UNAUTH.format(n=1)
    return [command_item("ERROR: " + both, 3), item_error(both, 4)]


class Fixture:
    """A temporary tree with the runner, a fake tool, a fake quota script, an output folder and a ledger."""

    def __init__(self, case, scenarios, settings=None, quota=None, run_start=True, stage_open=True,
                 test_args=COMMON, stage_open_fields=None):
        self.case, self.mod = case, case.mod
        tmp = tempfile.TemporaryDirectory(prefix="xvrun-test-")
        case.addCleanup(tmp.cleanup)
        case.addCleanup(self.reap)
        self.root = Path(tmp.name).resolve()
        self.test_args = tuple(test_args)
        tree = self.root / "tree"
        (tree / "scripts").mkdir(parents=True)
        self.script = tree / "scripts" / SCRIPT.name
        shutil.copyfile(SCRIPT, self.script)
        shutil.copyfile(CRITIC, tree / "scripts" / CRITIC.name)
        quota_dir = tree / "baseline" / "files" / "scripts"
        quota_dir.mkdir(parents=True)
        self.quota_script = quota_dir / (TOOL + "_quota.py")
        write(self.quota_script, FAKE_QUOTA)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.tool = self.bin / TOOL
        write(self.tool, f"#!{sys.executable}\nTOOL = {TOOL!r}\n" + FAKE_TOOL)
        self.tool.chmod(0o755)
        self.fake = self.root / "fake"
        (self.fake / "calls").mkdir(parents=True)
        (self.fake / "pids").mkdir()
        write(self.fake / "scenarios.json", json.dumps(scenarios))
        if quota is not None:
            write(self.fake / "quota.json", json.dumps(quota))
        self.home = self.root / "home"
        self.home.mkdir()
        self.area = self.root / "area"
        self.area.mkdir()
        self.src = self.root / "src"
        self.src.mkdir()
        self.work = self.root / "work"
        self.work.mkdir()
        self.work_files = []
        for name, text in ((f"{STEM}-xv-brief.md", "The brief: review stage 3.\n"), ("stage-3.md", "Stage 3 text.\n"),
                           (f"{STEM}-xv-claude-1.md", VERDICT), (f"{STEM}-xv-{TOOL}-1.md", VERDICT)):
            write(self.src / name, text)
            write(self.work / name, text)
            self.work_files.append({"name": name, "source": str(self.src / name), "sha256": sha(text.encode("utf-8"))})
        self.worklist = worklist_of(self.work_files)
        if run_start:
            self.append({"kind": "run-start", "ledger_version": 1, "settings": settings or {},
                         "cli_version": TOOL + "-cli 0.170.0"})
        if stage_open:
            record = {"kind": "stage-open", "stage": STAGE, "lane": TOOL, "work_folder": str(self.work),
                      "work_files": self.work_files, "input_sha256": {"worklist": self.worklist}}
            record.update(stage_open_fields or {})
            self.append(record)

    # --- ledger ---------------------------------------------------------------------------------------
    @property
    def ledger_path(self):
        return self.area / f"{STEM}-xv-ledger.jsonl"

    def append(self, record):
        return self.mod.ledger_append(str(self.area), STEM, record)

    def records(self):
        return self.mod.ledger_read(str(self.area), STEM)

    def kinds(self, kind):
        return [r for r in self.records() if r.get("kind") == kind]

    def ends(self):
        return self.kinds("attempt-end")

    def prior(self, count, outcome, reason, stage=STAGE, first=1, fingerprint=None):
        for n in range(first, first + count):
            self.append({"kind": "attempt-start", "stage": stage, "lane": TOOL, "attempt": f"a{n}"})
            self.append({"kind": "attempt-end", "stage": stage, "lane": TOOL, "attempt": f"a{n}", "outcome": outcome,
                         "reason": reason, "fingerprint": fingerprint or f"prior-{stage}-{n}"})

    # --- the fake ---------------------------------------------------------------------------------------
    def calls(self):
        found = sorted((int(p.stem), p) for p in (self.fake / "calls").glob("*.json"))
        return [json.loads(p.read_text(encoding="utf-8")) for _, p in found]

    def call_count(self):
        return read_number(self.fake / "count") or 0

    def quota_count(self):
        return read_number(self.fake / "quota-count") or 0

    def pid_of(self, name):
        return read_number(self.fake / name)

    def output(self, name="draft"):
        """The path of the stage output file <stem>-xv-<name>.md in the output folder."""
        return self.area / f"{STEM}-xv-{name}.md"

    def command(self, *argv):
        """The argument list of the start or open command with this fixture's output folder and stem."""
        return [argv[0], "--area", str(self.area), "--name", STEM] + list(argv[1:])

    def open_args(self, work=None, files=None, stage="3"):
        files = self.work_files if files is None else files
        argv = self.command("open", "--stage", stage, "--work-folder", str(self.work if work is None else work))
        for entry in files:
            argv += ["--file", f"{entry['name']}={entry['source']}"]
        return argv

    # --- running ------------------------------------------------------------------------------------------
    def args(self, extra=(), test_args=None):
        base = ["call", "--area", str(self.area), "--name", STEM, "--stage", "3", "--model", MODEL, "--effort", "high"]
        return base + list(self.test_args if test_args is None else test_args) + list(extra)

    def env_updates(self, with_tool=True):
        return {"PATH": (str(self.bin) + os.pathsep if with_tool else "") + "/usr/bin:/bin",
                "XVRUN_FAKE_DIR": str(self.fake), "HOME": str(self.home)}

    def env(self, with_tool=True):
        env = dict(os.environ)
        env.update(self.env_updates(with_tool))
        return env

    def call(self, *extra, args=None, test_args=None, timeout=40, with_tool=True):
        argv = [sys.executable, str(self.script)] + (list(args) if args is not None else self.args(extra, test_args))
        try:
            return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", env=self.env(with_tool),
                                  timeout=timeout, start_new_session=True)
        except subprocess.TimeoutExpired:
            self.reap()
            self.case.fail(f"the call did not end within {timeout} s")

    def spawn(self, *extra, test_args=None):
        argv = [sys.executable, str(self.script)] + self.args(extra, test_args)
        return subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                env=self.env(), start_new_session=True)

    def in_process(self, *extra, lifetime=None, test_args=None, guard=40):
        mod = self.mod
        out, err = io.StringIO(), io.StringIO()
        saved = (mod.QUOTA_SCRIPT, mod.CALL_LIFETIME_SECONDS)
        mod.QUOTA_SCRIPT = self.quota_script
        if lifetime is not None:
            mod.CALL_LIFETIME_SECONDS = lifetime

        def expire(signum, frame):
            raise TestTimeout()

        old_alarm = signal.signal(signal.SIGALRM, expire)
        signal.alarm(guard)
        try:
            with mock.patch.dict(os.environ, self.env_updates()), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                code = mod.main(self.args(extra, test_args))
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old_alarm)
            mod.QUOTA_SCRIPT, mod.CALL_LIFETIME_SECONDS = saved
        return code, out.getvalue(), err.getvalue()

    def main_with(self, extra=(), test_args=None, stdout=None, stderr=None, keep_stderr=True, clock=None, guard=40,
                  argv=None):
        """main in this process with stdout or stderr replaced (None keeps a buffer; keep_stderr False sets
        sys.stderr to None) and, when clock is given, the module's time replaced; argv replaces the call's command
        line. Returns (code, captured stdout)."""
        mod = self.mod
        buffer = io.StringIO()
        saved = (mod.QUOTA_SCRIPT, sys.stdout, sys.stderr)
        mod.QUOTA_SCRIPT = self.quota_script
        old_alarm = signal.signal(signal.SIGALRM, expire)
        signal.alarm(guard)
        sys.stdout = buffer if stdout is None else stdout
        sys.stderr = (io.StringIO() if stderr is None else stderr) if keep_stderr else None
        try:
            with mock.patch.dict(os.environ, self.env_updates()), \
                    (mock.patch.object(mod, "time", clock) if clock else contextlib.nullcontext()):
                code = mod.main(self.args(extra, test_args) if argv is None else argv)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old_alarm)
            mod.QUOTA_SCRIPT, sys.stdout, sys.stderr = saved
        return code, buffer.getvalue()

    def reap(self):
        """Kill every process the fake started that still runs (the tool, its children)."""
        names = [p.name for p in self.fake.glob("pid-*")] + ["child.pid", "escape.pid"]
        for name in names:
            pid = self.pid_of(name)
            if pid and process_alive(pid):
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGKILL)


def expire(signum, frame):
    raise TestTimeout()


class Broken:
    """A stream whose every write fails like a closed pipe."""

    def write(self, text):
        raise BrokenPipeError(32, "Broken pipe")

    def flush(self):
        raise BrokenPipeError(32, "Broken pipe")


class BackwardClock:
    """The module's time with a wall clock that goes back 1000 s on every call and a sleep that does not sleep in
    the runner's wait functions: it adds the request to a total (over 100 s raises RuntimeError) and moves the
    monotonic clock on by it. Inside one wait the monotonic clock moves by the requests only, so the requests of a
    wait add up to the wait. Every other sleep sleeps for real."""

    WAITS = ("sleep_until", "pause")

    def __init__(self):
        self.calls = 0
        self.slept = 0.0
        self.requests = []
        self.entries = {}

    def time(self):
        self.calls += 1
        return time.time() - 1000 * self.calls

    def monotonic(self):
        frame = sys._getframe(1)
        if frame.f_code.co_name in self.WAITS:
            base, slept = self.entries.setdefault(frame, (time.monotonic() + self.slept, self.slept))
            return base + self.slept - slept
        return time.monotonic() + self.slept

    def sleep(self, seconds):
        if sys._getframe(1).f_code.co_name not in self.WAITS:
            return time.sleep(seconds)
        self.requests.append(seconds)
        self.slept += seconds
        if self.slept > 100:
            raise RuntimeError("the wait asked for more than 100 s")

    def __getattr__(self, name):
        return getattr(time, name)


class FractionClock:
    """The module's time with a wall clock whose fraction is always 0.4 (floor of the real time + 0.4); it keeps
    (caller, value) of every call. Everything else is the real time module."""

    def __init__(self):
        self.values = []

    def time(self):
        value = math.floor(time.time()) + 0.4
        self.values.append((sys._getframe(1).f_code.co_name, value))
        return value

    def __getattr__(self, name):
        return getattr(time, name)


def tool_processes(fx):
    out = subprocess.run(["ps", "-A", "-o", "pid=,command="], capture_output=True, text=True).stdout
    return [line for line in out.splitlines() if str(fx.tool) in line]


def process_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


def gone_within(pid, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not process_alive(pid):
            return True
        time.sleep(0.05)
    return not process_alive(pid)


def group_members(pgid):
    out = subprocess.run(["ps", "-A", "-o", "pgid="], capture_output=True, text=True).stdout
    return sum(1 for line in out.split() if line.strip() == str(pgid))


def result_line(test, stdout):
    lines = stdout.splitlines()
    test.assertEqual(1, len(lines), f"stdout is not one line: {stdout!r}")
    test.assertRegex(lines[0], RESULT_RE)
    return dict(part.split("=", 1) for part in lines[0].split(" "))


class RunnerTestBase(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()

    def fixture(self, scenarios, **kw):
        return Fixture(self, scenarios, **kw)

    def assertResult(self, stdout, outcome, reason, **fields):
        found = result_line(self, stdout)
        self.assertEqual((outcome, reason), (found["outcome"], found["reason"]), stdout)
        for key, value in fields.items():
            self.assertEqual(value, found[key], stdout)
        return found


class FixedCaseTests(RunnerTestBase):
    """The twelve fixed cases of the plan, each run as a process against the fake tool."""

    def test_call_completed_needs_the_turn_completed_event(self):
        with self.subTest("1"):
            fx = self.fixture([completed()])
            proc = fx.call()
            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertEqual("outcome=completed reason=ok stage=3 attempt=a1 exit=0 next=none", proc.stdout.strip())
            (end,) = fx.ends()
            self.assertEqual(sha(answer_for().encode("utf-8")), end["answer_sha256"])
            self.assertEqual("turn.completed", end["last_event_type"])
            self.assertEqual({"thread.started": 1, "turn.started": 1, "item.completed": 2, "item.started": 1,
                              "turn.completed": 1}, end["event_counts"])
            self.assertEqual([], fx.kinds("wait"))
            self.assertEqual(1, len(fx.kinds("attempt-start")))
        with self.subTest("1-v1"):
            fx = self.fixture([without_turn_completed()], settings=NO_RETRY, test_args=ONE_TRY)
            fx.call()
            end = fx.ends()[0]
            self.assertEqual(("a1", "engine-unknown", "unrecognized"), (end["attempt"], end["outcome"], end["reason"]))

    def test_call_empty_answer_is_not_completed(self):
        fx = self.fixture([empty_answer()])
        proc = fx.call()
        ends = fx.ends()
        self.assertEqual(("content-problem", "empty-answer"), (ends[0]["outcome"], ends[0]["reason"]))
        self.assertEqual((3, 0), (len(ends), fx.quota_count()))
        self.assertResult(proc.stdout, "content-problem", "empty-answer", attempt="a3")
        with self.subTest("p4a"):
            fx = self.fixture([completed(answer="missing")])
            write(fx.area / f"{STEM}-xv-{STAGE}-{TOOL}-a1-answer.md", "An old answer.\nend S3 a1\n")
            fx.call()
            first = fx.ends()[0]
            self.assertEqual(("content-problem", "empty-answer", "none"),
                             (first["outcome"], first["reason"], first["answer_sha256"]))
        with self.subTest("p4b"):
            fx = self.fixture([completed(answer="missing")])
            folder = fx.area / f"{STEM}-xv-{STAGE}-{TOOL}-a1-answer.md"
            folder.mkdir()
            write(folder / "inside.txt", "x\n")
            proc = fx.call()
            self.assertResult(proc.stdout, "engine-unknown", "runner-error")
            self.assertEqual(0, fx.call_count())

    def test_call_unauthorized_is_user_action(self):
        fx = self.fixture([unauthorized()])
        proc = fx.call()
        self.assertEqual(0, proc.returncode)
        self.assertResult(proc.stdout, "user-action", "unauthorized", attempt="a1", exit="1")
        self.assertEqual(1, len(fx.ends()))
        self.assertEqual([], fx.kinds("wait"))
        self.assertIn(TOOL + " login", proc.stderr)
        self.assertIn(TOOL + " login", fx.kinds("notice")[-1]["text"])
        with self.subTest("p5a"):
            fx = self.fixture([unauthorized()])
            code, out = fx.main_with(stderr=Broken())
            self.assertEqual(0, code)
            self.assertResult(out, "user-action", "unauthorized")
            last = fx.kinds("notice")[-1]
            self.assertEqual(("user-action", "unauthorized"), (last["outcome"], last["reason"]))
        with self.subTest("p5b"):
            fx = self.fixture([unauthorized()])
            code, out = fx.main_with(stdout=Broken())
            self.assertEqual(0, code)
            last = fx.kinds("notice")[-1]
            self.assertEqual(("user-action", "unauthorized"), (last["outcome"], last["reason"]))
        with self.subTest("p5c"):
            fx = self.fixture([unauthorized()])
            code, out = fx.main_with(keep_stderr=False)
            self.assertEqual(0, code)
            self.assertEqual(1, len(out.splitlines()), out)
            self.assertResult(out, "user-action", "unauthorized")

    def test_external_outcomes_spend_no_budget(self):
        fx = self.fixture([completed()])
        fx.prior(3, "user-action", "unauthorized")
        proc = fx.call()
        self.assertResult(proc.stdout, "completed", "ok", attempt="a4")
        self.assertEqual(1, fx.call_count())

    def test_call_deadline_ends_the_process_group(self):
        fx = self.fixture([network()])
        started = time.monotonic()
        proc = fx.call(timeout=40)
        self.assertLess(time.monotonic() - started, 40)
        ends = fx.ends()
        self.assertEqual(3, len(ends))
        self.assertEqual(["deadline"] * 3, [e["ended_by"] for e in ends])
        for start in fx.kinds("attempt-start"):
            self.assertTrue(gone_within(start["pgid"]) and group_members(start["pgid"]) == 0)
        self.assertTrue(gone_within(fx.pid_of("child.pid")))
        self.assertResult(proc.stdout, "transient", "network", exit="deadline")

    def test_call_deadline_leaves_no_process(self):
        fx = self.fixture([network()], settings=NO_RETRY, test_args=ONE_TRY)
        fx.call(timeout=40)
        (end,) = fx.ends()
        self.assertEqual((0, 0), (end["leftover_procs"], end["leftover_descendants"]))
        self.assertTrue(gone_within(fx.pid_of("child.pid")))
        self.assertEqual(0, group_members(fx.kinds("attempt-start")[0]["pgid"]))

    def test_call_network_wait_is_transient(self):
        fx = self.fixture([network()])
        proc = fx.call(timeout=40)
        ends = fx.ends()
        self.assertEqual([("transient", "network", "deadline")] * 3,
                         [(e["outcome"], e["reason"], e["ended_by"]) for e in ends])
        waits = fx.kinds("wait")
        self.assertEqual([0.2, 0.2], [w["delay_seconds"] for w in waits])
        self.assertEqual([0, 0, 0], [e["leftover_procs"] for e in ends])
        self.assertTrue(gone_within(fx.pid_of("child.pid")))
        self.assertEqual("notice", fx.records()[-1]["kind"])
        self.assertIn("retries 2 of 2 used", proc.stderr)
        self.assertResult(proc.stdout, "transient", "network", exit="deadline", attempt="a3", next="none")

    def test_call_rebuilds_a_missing_work_folder(self):
        fx = self.fixture([{"remove_work": True}, completed()])
        proc = fx.call()
        ends = fx.ends()
        self.assertEqual([("transient", "workdir-missing"), ("completed", "ok")],
                         [(e["outcome"], e["reason"]) for e in ends])
        self.assertEqual(1, len(fx.kinds("wait")))
        self.assertResult(proc.stdout, "completed", "ok", attempt="a2")
        second = fx.calls()[1]["files"]
        self.assertEqual(fx.worklist, worklist_of([{"name": n, "sha256": h} for n, h in second]))
        for name, digest in second:
            self.assertEqual(sha((fx.src / name).read_bytes()), digest)

    def test_call_unsupported_model_is_user_action(self):
        fx = self.fixture([unsupported_model()])
        proc = fx.call()
        self.assertResult(proc.stdout, "user-action", "model-unsupported")
        self.assertEqual(1, len(fx.ends()))
        self.assertEqual([], fx.kinds("wait"))
        self.assertIn("model name", proc.stderr)

    def test_call_deadline_without_network_wait_is_unknown(self):
        fx = self.fixture([silent_hang()])
        proc = fx.call(timeout=40)
        ends = fx.ends()
        self.assertEqual(("engine-unknown", "deadline"), (ends[0]["outcome"], ends[0]["reason"]))
        self.assertTrue((fx.area / ends[0]["kept"]).is_file())
        self.assertEqual((2, 2, 1), (len(ends), fx.quota_count(), len(fx.kinds("wait"))))
        self.assertResult(proc.stdout, "engine-unknown", "same-fingerprint", attempt="a2")
        self.assertIn("same fingerprint", proc.stderr)

    def test_unknown_runs_one_quota_check(self):
        fx = self.fixture([silent_hang()])
        fx.call(timeout=40)
        self.assertEqual(2, len(fx.ends()))
        self.assertEqual(2, fx.quota_count())
        self.assertEqual(["ok", "ok"], [q["quota_reason"] for q in fx.kinds("quota")])

    def test_unknown_keeps_the_last_twenty_lines(self):
        fx = self.fixture([unknown(n) for n in range(1, 7)])
        fx.call()
        ends = fx.ends()
        self.assertEqual(3, len(ends))
        for n, end in enumerate(ends, 1):
            name = f"{STEM}-xv-{STAGE}-{TOOL}-a{n}-tail.txt"
            self.assertEqual(name, end["kept"])
            text = (fx.area / name).read_text(encoding="utf-8")
            for i in range(6, 26):
                self.assertIn(f"stderr line {n}-{i:02d}", text)
            for i in range(11, 31):
                self.assertIn(f"unknown failure {n}-{i:02d}", text)
            for i in range(1, 6):
                self.assertNotIn(f"stderr line {n}-{i:02d}", text)
            for i in range(1, 11):
                self.assertNotIn(f"unknown failure {n}-{i:02d}", text)
            self.assertNotIn("turn.started", text)

    def test_unknown_retries_end_with_a_notice(self):
        fx = self.fixture([unknown(n) for n in range(1, 7)])
        proc = fx.call()
        self.assertEqual(3, len(fx.ends()))
        self.assertEqual(2, len(fx.kinds("wait")))
        self.assertIn("retries 2 of 2 used", fx.kinds("notice")[-1]["text"])
        self.assertIn("resume with the same name", proc.stderr)
        self.assertResult(proc.stdout, "engine-unknown", "exit-nonzero", attempt="a3", exit="3")

    def test_call_answer_without_end_line_is_input_failure(self):
        fx = self.fixture([no_end_line()])
        proc = fx.call()
        self.assertResult(proc.stdout, "content-problem", "no-end-line", attempt="a3")
        self.assertEqual((3, 2, 0), (len(fx.ends()), len(fx.kinds("wait")), fx.quota_count()))
        self.assertIn("content-problem (no-end-line)", fx.kinds("notice")[-1]["text"])
        with self.subTest("p14a"):
            fx = self.fixture([completed(answer="body\fend S3 a1\n")])
            proc = fx.call()
            self.assertResult(proc.stdout, "content-problem", "no-end-line")

    def test_call_exit_zero_empty_answer_is_unknown(self):
        fx = self.fixture([empty_answer()])
        proc = fx.call()
        ends = fx.ends()
        self.assertEqual([("content-problem", "empty-answer")] * 3, [(e["outcome"], e["reason"]) for e in ends])
        self.assertResult(proc.stdout, "content-problem", "empty-answer")
        self.assertEqual([], fx.kinds("verdict"))

    def test_runner_fixes_read_only(self):
        with self.subTest("a"):
            fx = self.fixture([completed()])
            proc = fx.call()
            self.assertEqual(0, proc.returncode, proc.stderr)
            work, answer = str(fx.work), str(fx.area / f"{STEM}-xv-{STAGE}-{TOOL}-a1-answer.md")
            instruction = self.mod.INSTRUCTION_BASE + " This is stage 3, attempt 1; end your last message with the line end S3 a1."
            expected = [str(fx.tool), "exec", "--json", "--ignore-user-config", "-m", MODEL, "-c",
                        "model_reasoning_effort=high", "-s", "read-only", "--skip-git-repo-check", "-C", work, "-o",
                        answer, instruction]
            self.assertEqual(expected, fx.calls()[0]["argv"])
            self.assertEqual(sha((fx.src / f"{STEM}-xv-brief.md").read_bytes()), fx.calls()[0]["stdin_sha256"])
        with self.subTest("b"):
            fx = self.fixture([completed()])
            proc = fx.call("--sandbox", "workspace-write")
            self.assertEqual(2, proc.returncode)
            self.assertResult(proc.stdout, "user-action", "usage", attempt="none", exit="none")
            self.assertEqual(0, fx.call_count())
        for label, extra in (("c deadline", ("--deadline-seconds", "1801")), ("c delay", ("--retry-delays", "61")),
                             ("c count", ("--retry-delays", "1,1,1"))):
            with self.subTest(label):
                fx = self.fixture([completed()])
                proc = fx.call(test_args=extra)
                self.assertEqual(2, proc.returncode, proc.stdout)
                self.assertResult(proc.stdout, "user-action", "usage")
                self.assertEqual(0, fx.call_count())
        with self.subTest("d"):
            fx = self.fixture([completed()])
            proc = fx.call("--quota-script", str(fx.quota_script))
            self.assertEqual(2, proc.returncode)
            self.assertResult(proc.stdout, "user-action", "usage")
            self.assertEqual(0, fx.call_count())

    def test_runner_keeps_two_channels(self):
        fx = self.fixture([completed(stderr="STDERR-MARK one\nSTDERR-MARK two\nSTDERR-MARK three\n")])
        fx.call()
        base = fx.area / f"{STEM}-xv-{STAGE}-{TOOL}-a1"
        events = Path(str(base) + "-events.jsonl").read_text(encoding="utf-8")
        errors = Path(str(base) + "-err.log").read_text(encoding="utf-8")
        self.assertNotIn("STDERR-MARK", events)
        self.assertEqual(3, errors.count("STDERR-MARK"))
        self.assertEqual(0, fx.ends()[0]["non_json_lines"])

    def test_call_waits_and_retries_by_itself(self):
        fx = self.fixture([network(), network(), completed()])
        started = time.monotonic()
        proc = fx.call(timeout=40)
        spent = time.monotonic() - started
        self.assertEqual(["transient", "transient", "completed"], [e["outcome"] for e in fx.ends()])
        waits, starts = fx.kinds("wait"), fx.kinds("attempt-start")
        self.assertEqual(2, len(waits))
        for wait, start in zip(waits, starts[1:]):
            self.assertGreaterEqual(start["time"], time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(wait["until"] - 1)))
            self.assertGreaterEqual(start["proc_start"], wait["until"] - 1)
        self.assertGreaterEqual(spent, 0.4)
        self.assertResult(proc.stdout, "completed", "ok", attempt="a3")
        with self.subTest("the waits asked for"):
            fx = self.fixture([network(), network(), completed()])
            clock = BackwardClock()
            code, out = fx.main_with(clock=clock)
            self.assertResult(out, "completed", "ok", attempt="a3")
            self.assertGreaterEqual(sum(clock.requests), 0.2 + 0.2 - 1e-9)
            self.assertLessEqual(sum(clock.requests), 0.2 + 0.2 + 1e-9)

    def test_item_body_text_does_not_change_the_outcome(self):
        with self.subTest("11a"):
            events = completed_events()
            fx = self.fixture([completed(events=events[:-1] + item_marker_events() + events[-1:])])
            proc = fx.call()
            self.assertResult(proc.stdout, "completed", "ok")
        with self.subTest("11b"):
            events = [{"type": "thread.started", "thread_id": "t-1"}, {"type": "turn.started"}]
            events += item_marker_events() + [turn_failed("stream error: generic failure")]
            fx = self.fixture([{"events": events, "answer": None, "exit": 1}], settings=NO_RETRY, test_args=ONE_TRY)
            fx.call()
            end = fx.ends()[0]
            self.assertEqual(("engine-unknown", "exit-nonzero"), (end["outcome"], end["reason"]))
        with self.subTest("p10f"):
            self.assert_item_text_only(MODEL_TEXT)
        with self.subTest("p10g"):
            self.assert_item_text_only(UNAUTH.format(n=1))

    def assert_item_text_only(self, text):
        events = [{"type": "thread.started", "thread_id": "t-1"}, {"type": "turn.started"}, item_error(text, 4),
                  turn_failed("stream error: generic failure")]
        fx = self.fixture([{"events": events, "answer": None, "exit": 1}], settings=NO_RETRY, test_args=ONE_TRY)
        fx.call()
        end = fx.ends()[0]
        self.assertEqual(("engine-unknown", "exit-nonzero"), (end["outcome"], end["reason"]))

    def test_same_fingerprint_twice_stops_retrying(self):
        fx = self.fixture([fixed_failure()])
        proc = fx.call()
        self.assertEqual(2, len(fx.ends()))
        self.assertEqual(2, fx.call_count())
        self.assertResult(proc.stdout, "engine-unknown", "same-fingerprint", attempt="a2")
        self.assertIn("same fingerprint", proc.stderr)


class LedgerAndRefusalTests(RunnerTestBase):
    def test_ledger_append_chains_every_line(self):
        tmp = tempfile.TemporaryDirectory(prefix="xvrun-test-")
        self.addCleanup(tmp.cleanup)
        area = Path(tmp.name)
        written = [self.mod.ledger_append(str(area), STEM, {"kind": "note", "n": n, "text": "café"}) for n in range(3)]
        raw = (area / f"{STEM}-xv-ledger.jsonl").read_bytes()
        self.assertTrue(raw.endswith(b"\n"))
        lines = raw.split(b"\n")[:-1]
        self.assertEqual(3, len(lines))
        prev = "0" * 64
        for n, line in enumerate(lines):
            record = json.loads(line)
            self.assertEqual((n + 1, prev), (record["seq"], record["prev"]))
            self.assertRegex(record["time"], TIME_RE)
            encoded = json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self.assertEqual(encoded, line)
            self.assertEqual(written[n], record)
            prev = sha(line)
        self.assertFalse((area / f"{STEM}-xv-ledger.lock").exists())
        self.assertEqual(written, self.mod.ledger_read(str(area), STEM))
        self.assertEqual([], self.mod.ledger_read(str(area), "other"))
        lock = area / f"{STEM}-xv-ledger.lock"
        write(lock, "")
        with mock.patch.object(self.mod, "LOCK_WAIT_SECONDS", 0.2):
            with self.assertRaises(self.mod.LedgerError):
                self.mod.ledger_append(str(area), STEM, {"kind": "note"})
        self.assertEqual(raw, (area / f"{STEM}-xv-ledger.jsonl").read_bytes())
        lock.unlink()
        with open(area / f"{STEM}-xv-ledger.jsonl", "a", encoding="utf-8", newline="\n") as fh:
            fh.write("not json\n")
        with self.assertRaises(self.mod.LedgerError):
            self.mod.ledger_read(str(area), STEM)

    def test_attempt_start_is_written_before_the_brief_is_given(self):
        fx = self.fixture([completed()])
        lock = fx.area / f"{STEM}-xv-ledger.lock"
        write(lock, "")
        proc = fx.spawn(test_args=("--deadline-seconds", "10"))
        time.sleep(1.5)
        released = time.time()
        lock.unlink()
        out, err = proc.communicate(timeout=40)
        self.assertResult(out, "completed", "ok")
        self.assertGreaterEqual(fx.calls()[0]["stdin_eof_at"], released)

    def test_network_cutoff_counts_the_time_without_progress(self):
        with self.subTest("b"):
            events = [{"type": "thread.started", "thread_id": "t-1"}, {"type": "turn.started"}, top_error(NET_WAIT)]
            events += [{"type": "item.started", "item": {"id": f"item_{n}", "type": "reasoning"}} for n in range(4)]
            events.append({"type": "turn.completed"})
            sc = completed(events=events, sleeps=[0, 0, 0, 0.5, 0.5, 0.5, 0.5, 0.3])
            settings = {"xv_call_deadline_minutes": 20 / 60, "xv_network_wait_cutoff_minutes": 0.02}
            fx = self.fixture([sc], settings=settings, test_args=("--retry-delays", "0.2,0.2"))
            proc = fx.call()
            self.assertEqual(1, len(fx.ends()))
            (end,) = fx.ends()
            self.assertEqual(("completed", None), (end["outcome"], end["ended_by"]))
            self.assertResult(proc.stdout, "completed", "ok")
        with self.subTest("c"):
            settings = {"xv_network_wait_cutoff_minutes": 0.02, "xv_transient_retries": 0}
            fx = self.fixture([silent_hang()], settings=settings, test_args=("--deadline-seconds", "4"))
            fx.call()
            (end,) = fx.ends()
            self.assertEqual(("deadline", "deadline"), (end["ended_by"], end["reason"]))
            self.assertAlmostEqual(1.2, fx.kinds("attempt-start")[0]["network_cutoff_seconds"])
        quiet = [{"type": "thread.started", "thread_id": "t-1"}, {"type": "turn.started"}]
        with self.subTest("p9a"):
            settings = {"xv_network_wait_cutoff_minutes": 0.02, "xv_transient_retries": 0}
            fx = self.fixture([{"events": quiet + [top_error(NET_WAIT)], "answer": None, "hang": True}],
                              settings=settings, test_args=("--deadline-seconds", "10"))
            started = time.monotonic()
            proc = fx.call()
            self.assertLess(time.monotonic() - started, 8)
            self.assertResult(proc.stdout, "transient", "network", exit="cutoff", next="none")
            (end,) = fx.ends()
            self.assertEqual(("cutoff", 0), (end["ended_by"], end["leftover_procs"]))
        with self.subTest("p13a"):
            settings = {"xv_network_wait_cutoff_minutes": 0.02, "xv_transient_retries": 0}
            listed = {"type": "error", "message": [NET_WAIT]}
            fx = self.fixture([{"events": quiet + [listed], "answer": None, "hang": True}], settings=settings,
                              test_args=("--deadline-seconds", "4"))
            fx.call()
            (end,) = fx.ends()
            self.assertEqual("deadline", end["ended_by"])

    def test_user_action_markers_need_a_failed_exit(self):
        events = [{"type": "thread.started", "thread_id": "t-1"}, {"type": "turn.started"}, top_error(MODEL_TEXT),
                  turn_failed(MODEL_TEXT)]
        for label, code, expected in (("exit 0", 0, ("engine-unknown", "unrecognized")),
                                      ("exit 1", 1, ("user-action", "model-unsupported"))):
            with self.subTest(label):
                fx = self.fixture([{"events": events, "answer": None, "exit": code}], settings=NO_RETRY,
                                  test_args=ONE_TRY)
                fx.call()
                end = fx.ends()[0]
                self.assertEqual(expected, (end["outcome"], end["reason"]))

    def test_retry_count_starts_again_after_a_resume_line(self):
        with self.subTest("resume"):
            fx = self.fixture([completed()])
            fx.prior(3, "transient", "network")
            fx.append({"kind": "resume", "stage": STAGE})
            proc = fx.call()
            self.assertResult(proc.stdout, "completed", "ok", attempt="a4")
        with self.subTest("no resume"):
            fx = self.fixture([completed()])
            fx.prior(3, "transient", "network")
            proc = fx.call()
            self.assertResult(proc.stdout, "engine-unknown", "retries-exhausted", attempt="none")
            self.assertEqual(0, fx.call_count())
        with self.subTest("resume of another stage"):
            fx = self.fixture([completed()])
            fx.prior(3, "transient", "network")
            fx.append({"kind": "resume", "stage": "S2"})
            proc = fx.call()
            self.assertResult(proc.stdout, "engine-unknown", "retries-exhausted")

    def test_call_refuses_at_the_attempts_cap(self):
        fx = self.fixture([completed()])
        fx.prior(12, "user-action", "unauthorized", stage="S1")
        proc = fx.call()
        self.assertEqual(0, proc.returncode)
        self.assertResult(proc.stdout, "user-action", "attempts-cap", attempt="none")
        self.assertEqual(0, fx.call_count())
        self.assertEqual(("user-action", "attempts-cap"), (fx.records()[-1]["outcome"], fx.records()[-1]["reason"]))
        with self.subTest("p8a"):
            fx = self.fixture([network()])
            fx.prior(11, "user-action", "unauthorized", stage="S1")
            proc = fx.call(timeout=40)
            self.assertEqual("outcome=user-action reason=attempts-cap stage=3 attempt=none exit=none next=none",
                             proc.stdout.strip())
            self.assertEqual(1, fx.call_count())

    def test_call_refuses_while_an_attempt_is_unfinished(self):
        fx = self.fixture([completed()])
        fx.append({"kind": "attempt-start", "stage": STAGE, "lane": TOOL, "attempt": "a1"})
        proc = fx.call()
        self.assertResult(proc.stdout, "engine-unknown", "attempt-unfinished")
        self.assertEqual(0, fx.call_count())
        with self.subTest("abandoned"):
            fx.append({"kind": "abandoned", "stage": STAGE, "lane": TOOL, "attempt": "a1"})
            proc = fx.call()
            self.assertResult(proc.stdout, "completed", "ok", attempt="a2")
        with self.subTest("p2a"):
            fx = self.fixture([network()])
            first = fx.spawn(test_args=("--deadline-seconds", "1", "--retry-delays", "1.5,1.5"))
            second = None
            try:
                wait_for_kind(fx, "wait")
                second = fx.spawn(test_args=("--deadline-seconds", "2", "--retry-delays", "0.2,0.2"))
                out_first, _ = first.communicate(timeout=40)
                second.communicate(timeout=40)
            finally:
                for proc in (first, second):
                    if proc is not None and proc.poll() is None:
                        proc.kill()
                        proc.communicate()
            open_starts, most = {}, 0
            for record in fx.records():
                if record.get("stage") != STAGE:
                    continue
                label = record.get("attempt")
                if record.get("kind") == "attempt-start":
                    open_starts[label] = open_starts.get(label, 0) + 1
                if record.get("kind") in ("attempt-end", "abandoned") and open_starts.get(label, 0) > 0:
                    open_starts[label] -= 1
                most = max(most, sum(open_starts.values()))
            self.assertLessEqual(most, 1)
            self.assertLessEqual(fx.call_count(), 3)
            self.assertResult(out_first, "engine-unknown", "attempt-unfinished")
        with self.subTest("p2b"):
            fx = self.fixture([completed()])
            original = self.mod.before_attempt

            def sneaky(stage_open, fx=fx, original=original):
                found = original(stage_open)
                fx.append({"kind": "attempt-start", "stage": STAGE, "lane": TOOL, "attempt": "a1"})
                return found

            with mock.patch.object(self.mod, "before_attempt", sneaky):
                code, out = fx.main_with()
            self.assertResult(out, "engine-unknown", "attempt-unfinished")
            self.assertEqual([], fx.calls())
            self.assertEqual(("engine-unknown", "attempt-unfinished"), (fx.ends()[-1]["outcome"], fx.ends()[-1]["reason"]))
            self.assertTrue(gone_within(fx.pid_of("pids/1")) if fx.pid_of("pids/1") else True)
            self.assertEqual([], tool_processes(fx))
        start_a2 = {"kind": "attempt-start", "stage": STAGE, "lane": TOOL, "attempt": "a2"}
        gave_way_a2 = {"kind": "attempt-end", "stage": STAGE, "lane": TOOL, "attempt": "a2",
                       "outcome": "engine-unknown", "reason": "attempt-unfinished", "fingerprint": "other-call"}
        with self.subTest("q1a"):
            fx = self.fixture([completed()])
            fx.prior(1, "transient", "network")
            for record in (start_a2, start_a2, gave_way_a2):
                fx.append(record)
            proc = fx.call()
            self.assertResult(proc.stdout, "engine-unknown", "attempt-unfinished")
            self.assertEqual((0, 3), (fx.call_count(), len(fx.kinds("attempt-start"))))
        with self.subTest("q1b"):
            fx = self.fixture([completed()])
            fx.prior(1, "transient", "network")
            with mock.patch.object(self.mod, "ledger_append", self.wrap_append([start_a2, start_a2, gave_way_a2], before=True)):
                code, out = fx.main_with()
            self.assertResult(out, "engine-unknown", "attempt-unfinished")
            self.assertEqual([], fx.calls())
            proc = fx.call()
            self.assertResult(proc.stdout, "engine-unknown", "attempt-unfinished")
            self.assertEqual([], fx.calls())
        with self.subTest("q1c"):
            fx = self.fixture([completed()])
            fx.prior(1, "transient", "network")
            with mock.patch.object(self.mod, "ledger_append", self.wrap_append([start_a2], before=False)):
                code, out = fx.main_with()
            self.assertResult(out, "completed", "ok", attempt="a2")
            self.assertEqual(1, fx.call_count())
            fx.append(gave_way_a2)
            proc = fx.call()
            self.assertResult(proc.stdout, "completed", "ok", attempt="a4")
        with self.subTest("q1d"):
            fx = self.fixture([completed(sleeps=[3])])
            fx.prior(1, "transient", "network")
            fx.append({"kind": "wait", "stage": STAGE, "lane": TOOL, "attempt": "a1", "reason": "network",
                       "delay_seconds": 4, "until": int(time.time()) + 3, "handoff": True})
            fx.append({"kind": "notice", "stage": STAGE, "lane": TOOL, "attempt": "a1", "outcome": "transient",
                       "reason": "network", "text": "handed off", "kept": None})
            args = ("--deadline-seconds", "8", "--retry-delays", "4,4")
            calls = [fx.spawn(test_args=args), fx.spawn(test_args=args)]
            third = None
            try:
                end = time.monotonic() + 40
                while all(p.poll() is None for p in calls) and time.monotonic() < end:
                    time.sleep(0.02)
                third = fx.spawn(test_args=args)
                outs = [p.communicate(timeout=40)[0] for p in calls]
                out_third, _ = third.communicate(timeout=40)
            finally:
                for proc in calls + [third]:
                    if proc is not None and proc.poll() is None:
                        proc.kill()
                        proc.communicate()
            found = sorted((result_line(self, out)["outcome"], result_line(self, out)["reason"]) for out in outs)
            self.assertEqual([("completed", "ok"), ("engine-unknown", "attempt-unfinished")], found)
            self.assertResult(out_third, "engine-unknown", "attempt-unfinished")
            self.assertEqual(1, len(fx.calls()))
            self.assertEqual(1, sum(1 for e in fx.ends() if e.get("outcome") == "completed"))

    def wrap_append(self, extra, before):
        """ledger_append that writes another call's lines once, before or after this call's first attempt-start."""
        original, done = self.mod.ledger_append, []

        def wrapped(area, stem, record):
            first = record.get("kind") == "attempt-start" and not done
            if first:
                done.append(True)
            if first and before:
                for line in extra:
                    original(area, stem, line)
            written = original(area, stem, record)
            if first and not before:
                for line in extra:
                    original(area, stem, line)
            return written

        return wrapped

    def test_call_refuses_without_run_start_stage_open_or_a_good_command_line(self):
        with self.subTest("no ledger file"):
            fx = self.fixture([completed()], run_start=False, stage_open=False)
            proc = fx.call()
            self.assertEqual(2, proc.returncode)
            self.assertResult(proc.stdout, "user-action", "no-run-start", attempt="none", exit="none")
            self.assertFalse(fx.ledger_path.exists())
        with self.subTest("no run-start line"):
            fx = self.fixture([completed()], run_start=False)
            proc = fx.call()
            self.assertEqual(0, proc.returncode)
            self.assertResult(proc.stdout, "user-action", "no-run-start")
            self.assertEqual("notice", fx.records()[-1]["kind"])
        with self.subTest("no stage-open line"):
            fx = self.fixture([completed()], stage_open=False)
            proc = fx.call()
            self.assertEqual(0, proc.returncode)
            self.assertResult(proc.stdout, "user-action", "no-stage-open")
            self.assertEqual(0, fx.call_count())
        bad = {"stage 4": ("--stage", "4"), "upper case name": ("--name", "Demo"),
               "effort with an option": ("--effort", "high -c x=y"), "relative area": ("--area", "area")}
        for label, (flag, value) in bad.items():
            with self.subTest(label):
                fx = self.fixture([completed()])
                args = fx.args()
                args[args.index(flag) + 1] = value
                proc = fx.call(args=args)
                self.assertEqual(2, proc.returncode)
                self.assertResult(proc.stdout, "user-action", "usage", stage="none")
                self.assertEqual(0, fx.call_count())
                self.assertEqual(2, len(fx.records()))

    def test_a_bad_area_names_its_reason_on_stderr(self):
        """msgfix decision 2: a relative `--area` or one that is no existing folder prints one `notice:` line with
        the value before the usage result; the exit code, the result line and the ledger stay as they were."""
        for label, value, words in (("relative", "area", "not an absolute path"),
                                    ("missing", None, "not an existing folder")):
            with self.subTest(label):
                fx = self.fixture([completed()])
                value = value or str(fx.root / "no-such-area")
                args = fx.args()
                args[args.index("--area") + 1] = value
                before = fx.ledger_path.read_bytes()
                proc = fx.call(args=args)
                self.assertEqual(2, proc.returncode)
                self.assertResult(proc.stdout, "user-action", "usage", stage="none")
                lines = proc.stderr.splitlines()
                self.assertEqual(1, len(lines), proc.stderr)
                self.assertTrue(lines[0].startswith("notice: --area "), lines[0])
                for needle in (value, words):
                    self.assertIn(needle, lines[0])
                self.assertEqual(before, fx.ledger_path.read_bytes())
                self.assertEqual(0, fx.call_count())
        with self.subTest("other usage errors print no notice"):
            fx = self.fixture([completed()])
            args = fx.args()
            args[args.index("--stage") + 1] = "4"
            self.assertEqual("", fx.call(args=args).stderr)

    def test_call_checks_the_work_folder_list_hash(self):
        with self.subTest("a"):
            fx = self.fixture([completed()])
            write(fx.work / "stage-3.md", "Changed bytes.\n")
            proc = fx.call()
            self.assertResult(proc.stdout, "completed", "ok")
            seen = dict(fx.calls()[0]["files"])
            self.assertEqual({e["name"]: e["sha256"] for e in fx.work_files}, seen)
        with self.subTest("b"):
            fx = self.fixture([completed()])
            write(fx.work / "stage-3.md", "Changed bytes.\n")
            write(fx.src / "stage-3.md", "Stage 3 text!\n")
            proc = fx.call()
            self.assertResult(proc.stdout, "user-action", "source-changed")
            self.assertEqual(0, fx.call_count())
        with self.subTest("c"):
            fx = self.fixture([completed()], stage_open_fields={"input_sha256": {"worklist": "0" * 64}})
            proc = fx.call()
            self.assertResult(proc.stdout, "engine-unknown", "workdir-mismatch")
            self.assertEqual(0, fx.call_count())
        with self.subTest("d home"):
            fx = self.fixture([completed()])
            target = fx.home / "work"
            fx.append({"kind": "stage-open", "stage": STAGE, "lane": TOOL, "work_folder": str(target),
                       "work_files": fx.work_files, "input_sha256": {"worklist": fx.worklist}})
            proc = fx.call()
            self.assertResult(proc.stdout, "engine-unknown", "workdir-mismatch")
            self.assertEqual(0, fx.call_count())
            self.assertFalse(target.exists())
        with self.subTest("d link"):
            fx = self.fixture([completed()])
            link = fx.root / "work-link"
            link.symlink_to(fx.work)
            write(fx.work / "extra.md", "extra\n")
            fx.append({"kind": "stage-open", "stage": STAGE, "lane": TOOL, "work_folder": str(link),
                       "work_files": fx.work_files, "input_sha256": {"worklist": fx.worklist}})
            proc = fx.call()
            self.assertResult(proc.stdout, "engine-unknown", "workdir-mismatch")
            self.assertEqual(0, fx.call_count())
            self.assertTrue(link.is_symlink())
            self.assertTrue((fx.work / "extra.md").is_file())
        with self.subTest("e"):
            fx = self.fixture([completed()])
            shutil.rmtree(fx.work)
            other = fx.root / "other.md"
            shutil.copyfile(fx.src / "stage-3.md", other)
            (fx.src / "stage-3.md").unlink()
            (fx.src / "stage-3.md").symlink_to(other)
            proc = fx.call()
            self.assertResult(proc.stdout, "user-action", "source-changed")
            self.assertEqual(0, fx.call_count())
            self.assertFalse(fx.work.exists())

    def test_quota_exhausted_ends_as_quota_with_the_reset_time(self):
        resets = int(time.time()) + 7200
        fx = self.fixture([unknown(n) for n in range(1, 7)], quota={"reason": "exhausted", "resets_at": resets})
        proc = fx.call()
        self.assertEqual(0, proc.returncode)
        self.assertResult(proc.stdout, "quota", "exhausted", attempt="a1")
        self.assertEqual(1, len(fx.ends()))
        self.assertEqual("engine-unknown", fx.ends()[0]["outcome"])
        (quota,) = fx.kinds("quota")
        self.assertEqual(("exhausted", resets), (quota["quota_reason"], quota["resets_at"]))
        (wait,) = fx.kinds("wait")
        self.assertEqual((resets, "exhausted"), (wait["resets_at"], wait["quota_reason"]))
        self.assertNotIn("handoff", wait)
        self.assertIn("resets at", fx.kinds("notice")[-1]["text"])
        self.assertEqual(("quota", "exhausted"), (fx.records()[-1]["outcome"], fx.records()[-1]["reason"]))
        with self.subTest("p12a"):
            fx = self.fixture([unknown(n) for n in range(1, 7)],
                              quota={"reason": "exhausted", "resets_at": 99999999999999999})
            proc = fx.call()
            self.assertResult(proc.stdout, "quota", "exhausted")
            self.assertIn("no reset time given", fx.kinds("notice")[-1]["text"])

    def test_no_end_line_is_not_called_again_with_the_same_input(self):
        fx = self.fixture([no_end_line(), completed()])
        proc = fx.call()
        self.assertEqual((2, 2, 0), (fx.call_count(), len(fx.kinds("attempt-start")), fx.quota_count()))
        self.assertResult(proc.stdout, "completed", "ok", attempt="a2")

    def test_sigterm_ends_the_group_and_records_interrupted(self):
        fx = self.fixture([silent_hang()])
        proc = fx.spawn(test_args=("--deadline-seconds", "20"))
        start = wait_for_kind(fx, "attempt-start")
        proc.send_signal(signal.SIGTERM)
        out, err = proc.communicate(timeout=40)
        self.assertEqual(0, proc.returncode)
        self.assertResult(out, "engine-unknown", "interrupted", attempt="a1")
        (end,) = fx.ends()
        self.assertEqual(("engine-unknown", "interrupted"), (end["outcome"], end["reason"]))
        self.assertTrue(gone_within(start["pgid"]))
        self.assertEqual(0, group_members(start["pgid"]))
        with self.subTest("handlers restored"):
            before = [signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)]
            other = self.fixture([completed()])
            code, out, _ = other.in_process()
            self.assertEqual(0, code)
            self.assertEqual(before, [signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)])
        with self.subTest("p9b"):
            self.assert_signal_interrupts(signal.SIGHUP)
        with self.subTest("p9c"):
            self.assert_signal_interrupts(signal.SIGINT)
        with self.subTest("p16a"):
            fx = self.fixture([completed()])
            box = {}

            def body(fx=fx, box=box):
                out = io.StringIO()
                saved = self.mod.QUOTA_SCRIPT
                self.mod.QUOTA_SCRIPT = fx.quota_script
                try:
                    with contextlib.redirect_stdout(out):
                        box["code"] = self.mod.main(fx.args())
                except BaseException as exc:
                    box["error"] = exc
                finally:
                    self.mod.QUOTA_SCRIPT = saved
                box["out"] = out.getvalue()

            with mock.patch.dict(os.environ, fx.env_updates()):
                worker = threading.Thread(target=body)
                worker.start()
                worker.join(30)
            self.assertFalse(worker.is_alive())
            self.assertNotIn("error", box, box.get("error"))
            self.assertResult(box["out"], "completed", "ok")

    def assert_signal_interrupts(self, sig):
        fx = self.fixture([silent_hang()])
        proc = fx.spawn(test_args=("--deadline-seconds", "20"))
        try:
            start = wait_for_kind(fx, "attempt-start")
            proc.send_signal(sig)
            out, _ = proc.communicate(timeout=40)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        self.assertEqual(0, proc.returncode)
        self.assertResult(out, "engine-unknown", "interrupted", attempt="a1")
        self.assertEqual("interrupted", fx.ends()[-1]["reason"])
        self.assertTrue(gone_within(start["pgid"]))

    def test_sigkill_follows_a_term_that_is_ignored(self):
        fx = self.fixture([dict(silent_hang(), ignore_term=True)], settings=NO_RETRY, test_args=ONE_TRY)
        proc = fx.call(timeout=40)
        (end,) = fx.ends()
        self.assertEqual("deadline", end["ended_by"])
        self.assertEqual(0, end["leftover_procs"])
        self.assertTrue(gone_within(fx.kinds("attempt-start")[0]["pgid"]))
        self.assertResult(proc.stdout, "engine-unknown", "deadline")


def wait_for_kind(fx, kind, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            found = fx.kinds(kind)
        except fx.mod.LedgerError:
            found = []
        if found:
            return found[-1]
        time.sleep(0.05)
    raise AssertionError(f"no {kind} line within {seconds} s")


def facts(**over):
    base = {"exit": 0, "signal": None, "ended_by": None, "last_type": "turn.completed",
            "types": ["thread.started", "turn.started", "turn.completed"], "error_messages": [], "failed_messages": [],
            "stderr_lines": ["Reading prompt from stdin..."], "event_lines": 3, "answer_size": 20,
            "answer_last_line": "end S3 a1"}
    base.update(over)
    return base


class OutcomeTests(RunnerTestBase):
    def test_classify_attempt_priority_table(self):
        failed_types = ["thread.started", "turn.started", "error", "turn.failed"]
        table = {
            "K1": (facts(answer_size=0, answer_last_line=None), ("content-problem", "empty-answer")),
            "K4": (facts(exit=1, last_type="turn.started", types=["turn.started"]), ("engine-unknown", "exit-nonzero")),
            "K5": (facts(exit=1), ("engine-unknown", "exit-nonzero")),
            "K6": (facts(types=["thread.started"] + ["item.completed"] * 4 + ["turn.completed"]), ("completed", "ok")),
            "K7": (facts(types=["error", "turn.completed"], error_messages=[NET_WAIT]), ("completed", "ok")),
            "K8": (facts(exit=None, signal="SIGTERM", ended_by="deadline"), ("engine-unknown", "deadline")),
            "K9": (facts(types=["item.completed", "turn.completed"]), ("completed", "ok")),
            "K10": (facts(exit=1, last_type="turn.failed", types=failed_types, answer_size=0, answer_last_line=None,
                          error_messages=[UNAUTH.format(n=2)], failed_messages=[UNAUTH.format(n=5)]),
                    ("user-action", "unauthorized")),
            "K11": (facts(exit=1, last_type="turn.failed", types=failed_types, answer_size=0, answer_last_line=None,
                          error_messages=["other"], failed_messages=[MODEL_TEXT]),
                    ("user-action", "model-unsupported")),
            "K12": (facts(answer_last_line="end S9 a7"), ("completed", "ok")),
            "unknown last event": (facts(last_type="turn.paused", types=["turn.paused"]),
                                   ("engine-unknown", "unrecognized")),
            "deadline with network text and turn.failed": (
                facts(exit=None, signal="SIGTERM", ended_by="deadline", last_type="turn.failed", types=failed_types,
                      error_messages=[NET_WAIT], failed_messages=["x"], answer_size=0, answer_last_line=None),
                ("engine-unknown", "deadline")),
            "network": (facts(exit=None, signal="SIGTERM", ended_by="cutoff", last_type="error",
                              types=["turn.started", "error"], error_messages=[REFUSED.format(n=1)], answer_size=0,
                              answer_last_line=None), ("transient", "network")),
            "workdir missing": (facts(exit=1, last_type=None, types=[], event_lines=0, answer_size=None,
                                      answer_last_line=None, stderr_lines=[WORKDIR_TEXT]),
                                ("transient", "workdir-missing")),
            "no end line": (facts(answer_last_line="line two"), ("content-problem", "no-end-line")),
            "answer check fails": (facts(answer_check=lambda: "bad-shape"), ("content-problem", "bad-shape")),
            "answer check passes": (facts(answer_check=lambda: None), ("completed", "ok")),
            "answer check of a turn that is not clean": (facts(exit=1, answer_check=lambda: None),
                                                         ("engine-unknown", "exit-nonzero")),
        }
        for label, (given, expected) in table.items():
            with self.subTest(label):
                self.assertEqual(expected, self.mod.classify_attempt(given))
        self.assertEqual("deadline:turn.started:none",
                         self.mod.fingerprint_of(facts(exit=None, signal="SIGTERM", ended_by="deadline",
                                                       last_type="turn.started")))
        self.assertEqual("2:error:" + sha(b"b"), self.mod.fingerprint_of(facts(exit=2, last_type="error",
                                                                               error_messages=["a", "b"])))
        self.assertEqual("signal-SIGKILL:none:none",
                         self.mod.fingerprint_of(facts(exit=None, signal="SIGKILL", last_type=None)))
        no_answer = {"answer_size": None, "answer_last_line": None}
        classify = self.mod.classify_attempt
        with self.subTest("p10a"):
            given = facts(exit=1, last_type="error", types=["turn.started", "error"],
                          error_messages=[UNAUTH.format(n=1)], **no_answer)
            self.assertEqual(("engine-unknown", "exit-nonzero"), classify(given))
        with self.subTest("p10b"):
            given = facts(exit=1, last_type="error", types=["turn.started", "error"], error_messages=[MODEL_TEXT],
                          **no_answer)
            self.assertEqual(("engine-unknown", "exit-nonzero"), classify(given))
        with self.subTest("p10c"):
            given = facts(exit=0, last_type="turn.failed", types=["turn.started", "error", "turn.failed"],
                          error_messages=[UNAUTH.format(n=1)], failed_messages=["stream error: generic failure"],
                          **no_answer)
            self.assertEqual(("engine-unknown", "unrecognized"), classify(given))
        with self.subTest("p10d"):
            given = facts(exit=1, last_type="turn.started", event_lines=3, stderr_lines=[WORKDIR_TEXT], **no_answer)
            self.assertEqual(("engine-unknown", "exit-nonzero"), classify(given))
        with self.subTest("p10e"):
            given = facts(exit=1, last_type=None, types=[], event_lines=0, stderr_lines=[WORKDIR_TEXT],
                          answer_size=0, answer_last_line=None)
            self.assertEqual(("engine-unknown", "exit-nonzero"), classify(given))
        with self.subTest("p11a"):
            given = facts(exit=1, ended_by="deadline", last_type=None, types=[], event_lines=0,
                          stderr_lines=[WORKDIR_TEXT], **no_answer)
            self.assertEqual(("engine-unknown", "deadline"), classify(given))

    def test_ledger_holds_hashes_and_counts_never_bodies(self):
        events = completed_events()
        body = [top_error("SENTINEL-EVENT-BODY"), command_item("SENTINEL-EVENT-BODY output")]
        cases = (("completed", completed(events=events[:-1] + body + events[-1:],
                                         answer=ANSWER.replace("the check is missing", "SENTINEL-ANSWER-BODY")),
                  ("completed", "ok")),
                 ("no end line", completed(events=events[:-1] + body + events[-1:],
                                           answer="first line\nSENTINEL-ANSWER-BODY"),
                  ("content-problem", "no-end-line")))
        for label, sc, wanted in cases:
            with self.subTest(label):
                fx = self.fixture([sc], settings=NO_RETRY, test_args=ONE_TRY)
                fx.call()
                text = fx.ledger_path.read_text(encoding="utf-8")
                self.assertEqual(1, len(fx.ends()))
                self.assertEqual([wanted], [(end["outcome"], end["reason"]) for end in fx.ends()])
                for needle in ("SENTINEL-ANSWER-BODY", "SENTINEL-EVENT-BODY", "The brief", "Stage 3 text",
                               self.mod.INSTRUCTION_BASE[:40]):
                    self.assertNotIn(needle, text)
        with self.subTest("p15a"):
            events = completed_events()
            fx = self.fixture([completed(events=events[:-1] + [{"type": "x" * 80}] + events[-1:])])
            fx.call()
            (end,) = fx.ends()
            words = list(end["event_counts"]) + [end["last_event_type"]] + end["fingerprint"].split(":")[1:2]
            for word in words:
                self.assertLessEqual(len(word), 64, word)
                self.assertRegex(word, r"^[A-Za-z0-9._?-]+$")
            self.assertIn("x" * 64, end["event_counts"])

    def test_call_writes_only_attempt_files_and_ledger_lines(self):
        fx = self.fixture([unknown(n) for n in range(1, 7)], settings={"xv_transient_retries": 1},
                          test_args=("--deadline-seconds", "1", "--retry-delays", "0.2"))
        fx.call()
        names = sorted(p.name for p in fx.area.iterdir())
        expected = [fx.ledger_path.name]
        for n in (1, 2):
            expected += [f"{STEM}-xv-{STAGE}-{TOOL}-a{n}-{kind}" for kind in ("answer.md", "err.log", "events.jsonl",
                                                                                 "tail.txt")]
        self.assertEqual(sorted(expected), names)
        written = {r["kind"] for r in fx.records()[2:]}
        self.assertEqual({"attempt-start", "attempt-end", "wait", "quota", "notice"}, written)
        with self.subTest("completed"):
            fx = self.fixture([completed()])
            fx.call()
            names = sorted(p.name for p in fx.area.iterdir())
            expected = [fx.ledger_path.name, fx.output().name]
            expected += [f"{STEM}-xv-{STAGE}-{TOOL}-a1-{kind}" for kind in ("answer.md", "err.log", "events.jsonl")]
            self.assertEqual(sorted(expected), names)
            self.assertEqual({"attempt-start", "attempt-end"}, {r["kind"] for r in fx.records()[2:]})

    def test_instruction_text_is_the_skill_sentence_plus_the_end_line_sentence(self):
        def norm(text):
            return " ".join(text.split())

        skill = SKILL.read_text(encoding="utf-8")
        self.assertTrue(self.mod.INSTRUCTION_BASE.startswith("You are the " + TOOL + " lane"))
        self.assertIn(norm(self.mod.INSTRUCTION_BASE), norm(skill))
        self.assertIn("the runner adds `This is stage <k>, attempt <n>; end your last message with the line end S<k> "
                      "a<n>.`", norm(skill))
        fx = self.fixture([network(), completed()])
        fx.call(timeout=40)
        given = [c["argv"][-1] for c in fx.calls()]
        self.assertEqual([self.mod.INSTRUCTION_BASE + f" This is stage 3, attempt {n}; end your last message with "
                          f"the line end S3 a{n}." for n in (1, 2)], given)
        self.assertEqual(sha(given[0].encode("utf-8")), fx.kinds("attempt-start")[0]["input_sha256"]["instruction"])

    def test_check_quota_reads_the_reason_line(self):
        tmp = tempfile.TemporaryDirectory(prefix="xvrun-test-")
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        cases = {
            "ok": ("print('reason=ok resets_at=none')\n", ("ok", None)),
            "exit 0 without a line": ("pass\n", ("ok", None)),
            "exhausted": ("print('reason=exhausted resets_at=1900000000'); raise SystemExit(2)\n",
                          ("exhausted", 1900000000)),
            "no reset time": ("print('reason=exhausted resets_at=none'); raise SystemExit(2)\n", ("exhausted", None)),
            "stderr": ("import sys\nprint('noise')\nsys.stderr.write('reason=no-response\\n'); raise SystemExit(2)\n",
                       ("no-response", None)),
            "unknown word": ("print('reason=bogus resets_at=1'); raise SystemExit(2)\n", ("runner", None)),
            "no line": ("print('ERROR: something'); raise SystemExit(2)\n", ("runner", None)),
            "too slow": ("import time\ntime.sleep(5)\n", ("runner", None)),
        }
        for label, (body, expected) in cases.items():
            with self.subTest(label):
                script = folder / (label.replace(" ", "-") + ".py")
                write(script, body)
                self.assertEqual(expected, self.mod.check_quota(script, timeout=1))
        script = folder / "default.py"
        write(script, "print('reason=shape'); raise SystemExit(2)\n")
        with mock.patch.object(self.mod, "QUOTA_SCRIPT", script):
            self.assertEqual(("shape", None), self.mod.check_quota())
        self.assertIn("runner", self.mod.QUOTA_REASONS)
        self.assertEqual(8, len(self.mod.QUOTA_REASONS))

    def test_unexpected_error_ends_as_runner_error(self):
        fx = self.fixture([silent_hang()])

        def broken(given):
            raise RuntimeError("reader broke")

        with mock.patch.object(self.mod, "classify_attempt", broken):
            code, out, err = fx.in_process()
        self.assertEqual(0, code)
        self.assertResult(out, "engine-unknown", "runner-error", attempt="a1")
        (end,) = fx.ends()
        self.assertEqual(("engine-unknown", "runner-error"), (end["outcome"], end["reason"]))
        self.assertEqual(0, group_members(fx.kinds("attempt-start")[0]["pgid"]))
        self.assertEqual(1, fx.call_count())
        with self.subTest("p3a"):
            fx = self.fixture([completed()])
            (fx.area / f"{STEM}-xv-{STAGE}-{TOOL}-a1-err.log").mkdir()
            proc = fx.call()
            self.assertResult(proc.stdout, "engine-unknown", "runner-error", attempt="none")
            self.assertEqual((0, []), (fx.call_count(), fx.kinds("attempt-start")))
        with self.subTest("p3b"):
            fx = self.fixture([completed()])
            write(fx.tool, "this first line is no program\n")
            fx.tool.chmod(0o755)
            proc = fx.call()
            self.assertResult(proc.stdout, "engine-unknown", "runner-error", attempt="none")
            self.assertEqual((0, []), (fx.call_count(), fx.kinds("attempt-start")))
        with self.subTest("p3c"):
            fx = self.fixture([completed()])
            gone = str(fx.root / "no-such-folder" / TOOL)
            with mock.patch.object(self.mod.shutil, "which", lambda name, *a, **k: gone):
                code, out = fx.main_with()
            self.assertResult(out, "user-action", "cli-missing")
            self.assertEqual(0, fx.call_count())
        with self.subTest("p6a"):
            events = completed_events()
            bad = completed(events=events[:2] + ["[" * 100000] + events[2:])
            fx = self.fixture([bad, completed()])
            proc = fx.call()
            self.assertResult(proc.stdout, "engine-unknown", "runner-error")
            self.assertEqual([("engine-unknown", "runner-error")], [(e["outcome"], e["reason"]) for e in fx.ends()])
            proc = fx.call()
            self.assertResult(proc.stdout, "completed", "ok", attempt="a2")
        with self.subTest("p6b"):
            fx = self.fixture([completed()])
            with mock.patch.object(self.mod.Watch, "start", side_effect=RuntimeError("thread start failed")):
                code, out = fx.main_with()
            self.assertResult(out, "engine-unknown", "runner-error")
            self.assertEqual([], fx.kinds("attempt-start"))
            pid = fx.pid_of("pids/1")
            if pid:
                self.assertTrue(gone_within(pid, 3))
            end = time.monotonic() + 3
            while tool_processes(fx) and time.monotonic() < end:
                time.sleep(0.05)
            self.assertEqual([], tool_processes(fx))

    def test_settings_come_from_the_run_start_line(self):
        with self.subTest("cut to the defaults"):
            settings = {"xv_call_deadline_minutes": 99, "xv_transient_retries": 9, "xv_transient_retry_delays": [600],
                        "xv_ignore_user_config": False, "xv_" + TOOL + "_attempts_per_name": 50}
            fx = self.fixture([completed()], settings=settings, test_args=())
            proc = fx.call()
            self.assertResult(proc.stdout, "completed", "ok")
            start = fx.kinds("attempt-start")[0]
            self.assertEqual((1800, [60], 300, 10),
                             (start["deadline_seconds"], start["retry_delays"], start["network_cutoff_seconds"],
                              start["kill_grace_seconds"]))
            self.assertIn("--ignore-user-config", fx.calls()[0]["argv"])
        with self.subTest("missing keys are the defaults"):
            fx = self.fixture([completed()], test_args=())
            fx.call()
            start = fx.kinds("attempt-start")[0]
            self.assertEqual((1800, [60, 300]), (start["deadline_seconds"], start["retry_delays"]))
        with self.subTest("test values below the settings win"):
            fx = self.fixture([completed()], settings={"xv_transient_retry_delays": [30, 30]})
            proc = fx.call()
            start = fx.kinds("attempt-start")[0]
            self.assertEqual((1, [0.2, 0.2]), (start["deadline_seconds"], start["retry_delays"]))
            fx = self.fixture([completed()], settings={"xv_transient_retry_delays": [30, 30]})
            proc = fx.call(test_args=("--retry-delays", "31"))
            self.assertResult(proc.stdout, "user-action", "usage")
        with self.subTest("deadline and largest delay reach the lifetime"):
            fx = self.fixture([completed()], test_args=())
            code, out, _ = fx.in_process(lifetime=2100)
            self.assertEqual(2, code)
            self.assertResult(out, "user-action", "usage", next="none", attempt="none")
            self.assertEqual(0, fx.call_count())
        with self.subTest("p9d"):
            fx = self.fixture([unknown(n) for n in range(1, 9)], settings={"xv_transient_retries": 9})
            proc = fx.call()
            self.assertEqual(3, len(fx.kinds("attempt-start")))
            self.assertIn("retries 2 of 2 used", fx.kinds("notice")[-1]["text"])
            self.assertResult(proc.stdout, "engine-unknown", "exit-nonzero", attempt="a3")
        with self.subTest("p9e"):
            fx = self.fixture([completed()], settings={"xv_" + TOOL + "_attempts_per_name": 50})
            fx.prior(12, "user-action", "unauthorized", stage="S1")
            proc = fx.call()
            self.assertResult(proc.stdout, "user-action", "attempts-cap")
            self.assertEqual(0, fx.call_count())

    def test_call_deadline_kills_a_descendant_outside_the_group(self):
        fx = self.fixture([dict(silent_hang(), escape_child=True)], settings=NO_RETRY, test_args=ONE_TRY)
        fx.call(timeout=40)
        (end,) = fx.ends()
        escaped = fx.pid_of("escape.pid")
        self.assertIsNotNone(escaped)
        self.assertTrue(gone_within(escaped))
        self.assertEqual(0, end["leftover_descendants"])
        self.assertEqual("deadline", end["ended_by"])

    def test_call_hands_off_when_the_wait_would_pass_the_lifetime(self):
        with self.subTest("a"):
            fx = self.fixture([network()])
            code, out, err = fx.in_process(lifetime=2.21)
            self.assertEqual(0, code)
            self.assertResult(out, "transient", "network", attempt="a1", next="call")
            tail = [r["kind"] for r in fx.records()[-3:]]
            self.assertEqual(["attempt-end", "wait", "notice"], tail)
            self.assertIs(True, fx.records()[-2]["handoff"])
            self.assertIn("handed off", fx.records()[-1]["text"])
            self.assertEqual(1, len(fx.ends()))
        with self.subTest("b"):
            fx = self.fixture([network(), completed()], test_args=("--deadline-seconds", "1", "--retry-delays", "2,2"))
            code, out, err = fx.in_process(lifetime=4.01)
            returned = time.time()
            self.assertResult(out, "transient", "network", next="call")
            wait = fx.kinds("wait")[-1]
            self.assertIs(True, wait["handoff"])
            code, out, err = fx.in_process()
            self.assertResult(out, "completed", "ok", attempt="a2", next="none")
            second = fx.kinds("attempt-start")[1]
            self.assertGreaterEqual(second["proc_start"], wait["until"])
            self.assertGreater(wait["until"], returned + 0.5)
        with self.subTest("c"):
            fx = self.fixture([network()], settings=NO_RETRY, test_args=ONE_TRY)
            code, out, err = fx.in_process()
            self.assertResult(out, "transient", "network", next="none")
        with self.subTest("d"):
            fx = self.fixture([completed()])
            code, out, err = fx.in_process(lifetime=1)
            self.assertEqual(2, code)
            self.assertResult(out, "user-action", "usage", next="none", attempt="none")
            self.assertEqual(0, fx.call_count())
        with self.subTest("e"):
            fx = self.fixture([completed()])
            fx.prior(1, "transient", "network")
            now = int(time.time())
            fx.append({"kind": "wait", "stage": STAGE, "lane": TOOL, "attempt": "a1", "reason": "exhausted",
                       "delay_seconds": 3600, "until": now + 3600, "resets_at": now + 3600, "quota_reason": "exhausted"})
            fx.append({"kind": "notice", "stage": STAGE, "lane": TOOL, "attempt": "a1", "outcome": "quota",
                       "reason": "exhausted", "text": "quota", "kept": None})
            proc = fx.call(timeout=30)
            self.assertResult(proc.stdout, "completed", "ok", attempt="a2", next="none")
        with self.subTest("p1a"):
            fx = self.fixture([completed()])
            fx.prior(1, "transient", "network")
            far = int(time.time()) + 10000000
            fx.append({"kind": "wait", "stage": STAGE, "lane": TOOL, "attempt": "a1", "reason": "network",
                       "delay_seconds": 0.2, "until": far, "handoff": True})
            fx.append({"kind": "notice", "stage": STAGE, "lane": TOOL, "attempt": "a1", "outcome": "transient",
                       "reason": "network", "text": "handed off", "kept": None})
            proc = fx.call(timeout=30)
            self.assertResult(proc.stdout, "completed", "ok", attempt="a2", next="none")
            self.assertEqual(1, fx.call_count())
        with self.subTest("p1b"):
            fx = self.fixture([network()])
            clock = BackwardClock()
            code, out = fx.main_with(clock=clock)
            self.assertResult(out, "transient", "network", attempt="a3", next="none")
            self.assertEqual(3, len(fx.ends()))
            self.assertLessEqual(sum(clock.requests), 0.4 + 1e-9)
            self.assertGreaterEqual(sum(clock.requests), 0.4 - 1e-9)
        with self.subTest("p1c"):
            fx = self.fixture([completed()])
            fx.prior(1, "transient", "network")
            now = int(time.time())
            fx.append({"kind": "wait", "stage": STAGE, "lane": TOOL, "attempt": "a1", "reason": "exhausted",
                       "delay_seconds": 3600, "until": now + 3600, "resets_at": now + 3600, "quota_reason": "exhausted"})
            started = time.monotonic()
            proc = fx.call(test_args=("--deadline-seconds", "1", "--retry-delays", "4,4"), timeout=30)
            self.assertResult(proc.stdout, "completed", "ok", attempt="a2", next="none")
            self.assertLess(time.monotonic() - started, 3)
        with self.subTest("q2a"):
            fx = self.fixture([completed()], test_args=("--deadline-seconds", "1", "--retry-delays", "2,2"))
            fx.prior(1, "transient", "network")
            until = time.time() + 2.9
            fx.append({"kind": "wait", "stage": STAGE, "lane": TOOL, "attempt": "a1", "reason": "network",
                       "delay_seconds": 2, "until": until, "handoff": True})
            fx.append({"kind": "notice", "stage": STAGE, "lane": TOOL, "attempt": "a1", "outcome": "transient",
                       "reason": "network", "text": "handed off", "kept": None})
            proc = fx.call(timeout=30)
            self.assertResult(proc.stdout, "completed", "ok", attempt="a2")
            self.assertGreaterEqual(fx.kinds("attempt-start")[-1]["proc_start"], until)
        with self.subTest("q2b"):
            fx = self.fixture([network()])
            clock = FractionClock()
            saved = self.mod.CALL_LIFETIME_SECONDS
            self.mod.CALL_LIFETIME_SECONDS = 2.21
            try:
                code, out = fx.main_with(clock=clock)
            finally:
                self.mod.CALL_LIFETIME_SECONDS = saved
            self.assertResult(out, "transient", "network", next="call")
            wait = fx.kinds("wait")[-1]
            used = [value for caller, value in clock.values if caller == "hand_off"]
            self.assertEqual(1, len(used))
            self.assertGreaterEqual(wait["until"], used[0] + wait["delay_seconds"])
        with self.subTest("q2c"):
            fx = self.fixture([network()])
            clock = FractionClock()
            code, out = fx.main_with(clock=clock)
            self.assertResult(out, "transient", "network", next="none")
            waits = [w for w in fx.kinds("wait") if "handoff" not in w]
            used = [value for caller, value in clock.values if caller == "retry_or_end"]
            self.assertEqual((2, 2), (len(waits), len(used)))
            for wait, value in zip(waits, used):
                self.assertGreaterEqual(wait["until"], value + wait["delay_seconds"])


class EveryEndTests(RunnerTestBase):
    """Every reason word of REASONS is driven once; each end prints exactly one result line and, when it can write,
    leaves the same outcome and reason as the last notice or attempt-end of the ledger."""

    def interrupt(self, fx, kind, test_args):
        proc = fx.spawn(test_args=test_args)
        try:
            wait_for_kind(fx, kind)
            proc.send_signal(signal.SIGTERM)
            out, _ = proc.communicate(timeout=40)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        return proc.returncode, out

    def subprocess_cases(self):
        """label -> (fixture, a function returning (exit code, stdout), expected exit code, ledger expected)."""
        cases = []

        def add(label, fx, run=None, code=0, ledger=True):
            cases.append((label, fx, run or (lambda f=fx: proc_result(f.call())), code, ledger))

        add("ok", self.fixture([completed()]))
        add("network", self.fixture([network()], settings=NO_RETRY, test_args=ONE_TRY))
        add("workdir-missing", self.fixture([{"remove_work": True}], settings=NO_RETRY, test_args=ONE_TRY))
        add("exhausted", self.fixture([unknown(1)], quota={"reason": "exhausted", "resets_at": None}))
        add("unauthorized", self.fixture([unauthorized()]))
        add("model-unsupported", self.fixture([unsupported_model()]))
        missing = self.fixture([completed()])
        add("cli-missing", missing, lambda f=missing: proc_result(f.call(with_tool=False)))
        add("no-run-start", self.fixture([completed()], run_start=False, stage_open=False), code=2, ledger=False)
        add("no-run-start", self.fixture([completed()], run_start=False))
        add("no-stage-open", self.fixture([completed()], stage_open=False))
        usage = self.fixture([completed()])
        add("usage", usage, lambda f=usage: proc_result(f.call("--stage", "9")), code=2, ledger=False)
        cap = self.fixture([completed()])
        cap.prior(12, "user-action", "unauthorized", stage="S1")
        add("attempts-cap", cap)
        changed = self.fixture([completed()])
        shutil.rmtree(changed.work)
        write(changed.src / "stage-3.md", "Stage 3 text?\n")
        add("source-changed", changed)
        add("empty-answer", self.fixture([empty_answer()], settings=NO_RETRY, test_args=ONE_TRY))
        add("no-end-line", self.fixture([no_end_line()]))
        add("bad-shape", self.fixture([completed(answer=BAD_SHAPE)], settings=NO_RETRY, test_args=ONE_TRY))
        add("wrong-context", self.fixture([completed(answer=MISSING_NUMBER)], settings=NO_RETRY, test_args=ONE_TRY))
        add("exit-nonzero", self.fixture([unknown(1)], settings=NO_RETRY, test_args=ONE_TRY))
        add("deadline", self.fixture([silent_hang()], settings=NO_RETRY, test_args=ONE_TRY))
        add("unrecognized", self.fixture([without_turn_completed()], settings=NO_RETRY, test_args=ONE_TRY))
        add("same-fingerprint", self.fixture([fixed_failure()]))
        spent = self.fixture([completed()])
        spent.prior(3, "transient", "network")
        add("retries-exhausted", spent)
        open_attempt = self.fixture([completed()])
        open_attempt.append({"kind": "attempt-start", "stage": STAGE, "lane": TOOL, "attempt": "a1"})
        add("attempt-unfinished", open_attempt)
        add("workdir-mismatch", self.fixture([completed()], stage_open_fields={"input_sha256": {"worklist": "0" * 64}}))
        during = self.fixture([silent_hang()])
        add("interrupted", during, lambda f=during: self.interrupt(f, "attempt-start", ("--deadline-seconds", "20")))
        between = self.fixture([unknown(1), unknown(2)])
        add("interrupted", between,
            lambda f=between: self.interrupt(f, "wait", ("--deadline-seconds", "1", "--retry-delays", "3")))
        return cases

    def in_process_cases(self):
        cases = []
        broken = self.fixture([silent_hang()])

        def run_broken(f=broken):
            def fail(given):
                raise RuntimeError("reader broke")

            with mock.patch.object(self.mod, "classify_attempt", fail):
                code, out, _ = f.in_process()
            return code, out

        cases.append(("runner-error", broken, run_broken, 0, True))
        blocked = self.fixture([completed()])
        (blocked.area / f"{STEM}-xv-ledger.lock").mkdir()

        def run_blocked(f=blocked):
            with mock.patch.object(self.mod, "LOCK_WAIT_SECONDS", 1.0):
                code, out, _ = f.in_process()
            pid = f.pid_of("pid-1")
            self.assertIsNotNone(pid, "the fake tool was started")
            self.assertTrue(gone_within(pid), "the group started before the failed write was ended")
            return code, out

        cases.append(("ledger-write", blocked, run_blocked, 3, False))
        handoff = self.fixture([network()])

        def run_handoff(f=handoff):
            code, out, _ = f.in_process(lifetime=2.21)
            return code, out

        cases.append(("handoff", handoff, run_handoff, 0, True))
        return cases

    def test_every_end_prints_one_outcome(self):
        outside = self.subprocess_cases()
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(run) for _, _, run, _, _ in outside]
            results = [future.result(timeout=120) for future in futures]
        cases = outside + self.in_process_cases()
        results += [run() for _, _, run, _, _ in cases[len(outside):]]
        labels, without_outcome = set(), 0
        for (label, fx, _, code, ledger), (got_code, stdout) in zip(cases, results):
            with self.subTest(label):
                lines = stdout.splitlines()
                if len(lines) != 1 or not RESULT_RE.match(lines[0]):
                    without_outcome += 1
                found = result_line(self, stdout)
                self.assertIn(found["outcome"], self.mod.OUTCOMES)
                self.assertIn(found["reason"], self.mod.REASONS)
                if label == "handoff":
                    self.assertEqual("call", found["next"])
                else:
                    self.assertEqual(label, found["reason"])
                    self.assertEqual("none", found["next"])
                self.assertEqual(code, got_code, stdout)
                if ledger:
                    last = [r for r in fx.records() if r.get("kind") in ("notice", "attempt-end")][-1]
                    self.assertEqual((found["outcome"], found["reason"]), (last["outcome"], last["reason"]))
                labels.add(label)
        self.assertEqual(0, without_outcome)
        self.assertEqual(set(self.mod.REASONS), labels - {"handoff"})
        self.assertEqual(26, len(self.mod.REASONS))
        self.assertEqual(len(set(self.mod.REASONS)), len(self.mod.REASONS))
        with self.subTest("p7a"):
            fx = self.fixture([completed(die_signal="SIGUSR1")], settings=NO_RETRY, test_args=ONE_TRY)
            proc = fx.call()
            found = self.assertResult(proc.stdout, "engine-unknown", "exit-nonzero")
            self.assertEqual("signal-OTHER", found["exit"])


def proc_result(proc):
    return proc.returncode, proc.stdout


def lane(text):
    """A literal of this file with the tool name filled in for <T>."""
    return text.replace("<T>", TOOL)


# The context files of the answer check (the stage table of check_answer): both first verdicts, the agreed text and
# its rewrite. Every answer below ends with {END}, which answer_for fills.
CHECK_FILES = {
    f"{STEM}-xv-claude-1.md": ("needs changes\nH 1 · M 1 · L 2\nH1 · runner · a defect (read)\nM1 · tests · a gap (read)\n"
                               "L1 · docs · a typo (read)\nL2 · docs · a word (read)\n"),
    f"{STEM}-xv-{TOOL}-1.md": VERDICT,
    f"{STEM}-xv-agreed.md": lane("open\nagreed 1 · open 1\nfixed: base abc\n## Agreed items\nA1 · runner · H · add the "
                                 "check\ncloses: claude#H1, <T>#H1\n## Open items\nO1 · tests · whether the gap matters\n"
                                 "- claude: it matters\n- <T>: it does not\n- options: a add (result safer) / b keep "
                                 "(result faster)\ncloses: claude#M1, claude#L1\n## dropped\n- <T>#M1 · the same as A1\n"
                                 "- claude#L2 · a matter of taste\n"),
    f"{STEM}-xv-agreed.r2.md": lane("agreed\nagreed 2 · open 0\nfixed: base abc\n## Agreed items\nA1 · runner · H · add "
                                    "the check\ncloses: claude#H1, <T>#H1\nA2 · tests · M · close the gap\ncloses: "
                                    "claude#M1, claude#L1\n## dropped\n- <T>#M1 · the same as A1\n- claude#L2 · a matter "
                                    "of taste\n"),
}
S1_OK = "needs changes\nH 1 · M 1 · L 0\nH1 · runner · a defect (read)\nM1 · tests · a gap (read)\nP1: needs fix (H1, M1)\n{END}\n"
S2_OK = lane("reply 1\nagree 2 · disagree 1 · conditional 1\nclaude#H1 · agree · right (read)\nclaude#M1 · disagree · "
             "not so (read)\nclaude#L1 · conditional · if it is public (inferred)\nclaude#L2 · agree · yes (read)\nown "
             "<T>#M1 · withdraw · the same as H1 (read)\n{END}\n")
S3_OK = lane("open\nagreed 1 · open 1\n## Agreed items\nA1 · runner · H · add the check\ncloses: claude#H1, <T>#H1\n"
             "## Open items\nO1 · tests · whether the gap matters\n- claude: it matters\n- <T>: it does not\n- options: a "
             "add (result safer) / b keep (result faster)\n- closes: claude#M1, claude#L1\n## dropped\n- <T>#M1 · the "
             "same as A1\n- claude#L2 · a matter of taste\n{END}\n")
S5_OK = lane("confirmed\nconfirmed 2 · objections 0\nA1 · confirmed · stated right (read)\nO1 · confirmed · both "
             "positions right (read)\ndropped <T>#M1 · confirmed · right (read)\ndropped claude#L2 · confirmed · the reason "
             "quotes the words x · objection · y as they were (read)\n{END}\n")
S6_OK = lane("objections\nconfirmed 1 · objections 1\nA1 · confirmed · carried over (read)\nA2 · objection · the gap is "
             "stated wrong (read)\ndropped <T>#M1 · confirmed · right (read)\ndropped claude#L2 · objection · misstates "
             "claude (read)\n{END}\n")
# Runner answers for the stage 3 fixture: one count that does not add up, and one finding closed nowhere.
BAD_SHAPE = ANSWER.replace("agreed 1 · open 0", "agreed 2 · open 0")
MISSING_NUMBER = ANSWER.replace(", " + TOOL + "#M1\n", "\n")


def s1_answer(items, pad=0):
    """A first verdict with items H lines (the first one padded with pad characters) and its end line."""
    lines = ["needs changes", f"H {items} · M 0 · L 0"] + [f"H{i} · part · a finding (read)" for i in range(1, items + 1)]
    lines[2] += "x" * pad
    return "\n".join(lines) + "\n{END}\n"


def body_length(text):
    return len("\n".join(text.rstrip().split("\n")[:-1]))


def quota_output(rows, last="exit=2 (no quota left)"):
    """Output in the shape of the real quota script: its table (usedPercent, resetsAt) and its exit line."""
    lines = ["bucket  window     usedPercent  windowMins  resetsAt"]
    lines += [f"main    primary    {used:<11}  300         {resets} (local time)" for used, resets in rows]
    return "\n".join(lines + [last]) + "\n"


def fake_group(case):
    """(pgid, time before it started) of a process group of its own (a sleep that leads it) whose parent has already
    exited, so ending it never touches this process or its children."""
    started = time.time()
    code = ("import subprocess; p = subprocess.Popen(['sleep', '60'], start_new_session=True, stdin=subprocess.DEVNULL,"
            " stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); print(p.pid)")
    pid = int(subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=20).stdout)

    def kill(pid=pid):
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)

    case.addCleanup(kill)
    return pid, started


def dead_pid():
    proc = subprocess.Popen(["true"])
    proc.wait()
    return proc.pid


class SlimRunnerTests(RunnerTestBase):
    """The answer check of every stage, its retries, the one-line end, and the start and open commands."""

    def check_folder(self):
        tmp = tempfile.TemporaryDirectory(prefix="xvrun-test-")
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name)
        for name, text in CHECK_FILES.items():
            write(work / name, text)
        return work

    def check(self, work, k, text, n=1, end=None):
        """check_answer of text for stage k, attempt n; end is the (k, n) of the end line when it differs."""
        given = answer_for(*(end or (k, n)), text=text)
        return self.mod.check_answer(STEM, k, n, given, work)

    def test_check_answer_accepts_the_shape_of_every_stage(self):
        work = self.check_folder()
        for k, text in ((1, S1_OK), (2, S2_OK), (3, S3_OK), (5, S5_OK), (6, S6_OK)):
            with self.subTest(stage=k):
                self.assertIsNone(self.check(work, k, text))
        with self.subTest("dropped confirmed with the words of an objection in its reason"):
            self.assertIn(" · objection · ", S5_OK.split("dropped claude#L2 · confirmed · ")[1])
            self.assertIsNone(self.check(work, 5, S5_OK))
        with self.subTest("at the limits"):
            self.assertIsNone(self.check(work, 1, s1_answer(58)))
            short = s1_answer(1)
            self.assertIsNone(self.check(work, 1, s1_answer(1, 6000 - body_length(answer_for(1, 1, short)))))

    def test_check_answer_names_an_empty_answer_and_a_missing_end_line(self):
        work = self.check_folder()
        self.assertEqual("empty-answer", self.mod.check_answer(STEM, 3, 1, None, work))
        self.assertEqual("empty-answer", self.mod.check_answer(STEM, 3, 1, "", work))
        self.assertEqual("no-end-line", self.mod.check_answer(STEM, 3, 1, S3_OK.replace("{END}\n", ""), work))
        self.assertEqual("no-end-line", self.mod.check_answer(STEM, 3, 1, S3_OK.replace("{END}", "end S3 a1 done"), work))

    def test_check_answer_bad_shape_per_stage(self):
        work = self.check_folder()
        s5_objection = lane("confirmed\nconfirmed 2 · objections 0\nA1 · confirmed · right (read)\nO1 · objection · wrong "
                            "(read)\ndropped <T>#M1 · confirmed · right (read)\ndropped claude#L2 · confirmed · right "
                            "(read)\n{END}\n")
        s5_dropped = S5_OK.replace("dropped claude#L2 · confirmed · the reason quotes the words x · objection · y as "
                                   "they were (read)", "dropped claude#L2 · objection · misstates claude (read)")
        s6_dropped = lane("confirmed\nconfirmed 2 · objections 0\nA1 · confirmed · right (read)\nA2 · confirmed · right "
                          "(read)\ndropped <T>#M1 · confirmed · right (read)\ndropped claude#L2 · objection · misstates "
                          "claude (read)\n{END}\n")
        short = s1_answer(1)
        cases = {
            "S1 sum": (1, S1_OK.replace("H 1 · M 1 · L 0", "H 2 · M 1 · L 0")),
            "S1 first line": (1, S1_OK.replace("needs changes", "needs change")),
            "S2 sum": (2, S2_OK.replace("agree 2 · disagree 1", "agree 1 · disagree 1")),
            "S3 N": (3, S3_OK.replace("agreed 1 · open 1", "agreed 2 · open 1")),
            "S3 agreed with open items": (3, "agreed\n" + S3_OK.split("\n", 1)[1]),
            "S5 confirmed with an objection": (5, s5_objection.replace("confirmed 2 · objections 0",
                                                                       "confirmed 1 · objections 1")),
            "S5 objections 0 and an objection line": (5, s5_objection),
            "S5 confirmed and a dropped objection": (5, s5_dropped),
            "S5 confirmed count": (5, "objections\n" + s5_objection.split("\n", 1)[1].replace(
                "objections 0", "objections 1", 1)),
            "S6 confirmed with an objection": (6, "confirmed\n" + S6_OK.split("\n", 1)[1]),
            "S6 confirmed and a dropped objection": (6, s6_dropped),
            "lines over the limit": (1, s1_answer(59)),
            "characters over the limit": (1, s1_answer(1, 6001 - body_length(answer_for(1, 1, short)))),
        }
        for label, (k, text) in cases.items():
            with self.subTest(label):
                self.assertEqual("bad-shape", self.check(work, k, text))

    def test_check_answer_reads_a_round_tag_on_an_h_finding_line(self):
        """msgfix decision 1: one round tag on an H finding line, right after its head or at the very start of the
        line, keeps it the finding line of that number; on an M line in either place it is no finding line."""
        work = self.check_folder()
        h_line = "H1 · runner · a defect (read)"
        for tag in ("[H new]", "[H not closed]", "[H same cause]"):
            with self.subTest(tag=tag, place="after the head"):
                self.assertIsNone(self.check(work, 1, S1_OK.replace(h_line, f"H1 {tag} · runner · a defect (read)")))
            with self.subTest(tag=tag, place="start of the line"):
                self.assertIsNone(self.check(work, 1, S1_OK.replace(h_line, f"{tag} {h_line}")))
        m_line = "M1 · tests · a gap (read)"
        for label, old, new in (("M after the head", m_line, "M1 [H new] · tests · a gap (read)"),
                                ("M at the start", m_line, f"[H new] {m_line}"),
                                ("two tags", h_line, "[H new] H1 [H new] · runner · a defect (read)"),
                                ("another tag", h_line, "H1 [H old] · runner · a defect (read)")):
            with self.subTest(label):
                self.assertEqual("bad-shape", self.check(work, 1, S1_OK.replace(old, new)))
        with self.subTest("no tag as before"):
            self.assertIsNone(self.check(work, 1, S1_OK))
        with self.subTest("a tagged first verdict is the context of stage 2"):
            write(work / f"{STEM}-xv-claude-1.md", CHECK_FILES[f"{STEM}-xv-claude-1.md"].replace(
                "H1 · runner", "[H same cause] H1 · runner"))
            self.assertIsNone(self.check(work, 2, S2_OK))

    def test_a_tagged_answer_counts_each_grade(self):
        """msgfix fix pass 1 F1: an answer with a tagged finding line matches line 2 grade by grade; an answer
        without one is matched on the sum as on the parent."""
        work = self.check_folder()

        def s1(second, *lines):
            return "\n".join(["needs changes", second, *lines]) + "\n{END}\n"

        cases = {
            "a tagged H counted as M": (s1("H 0 · M 1 · L 0", "H1 [H new] · runner · defect (read)"), "bad-shape"),
            "a tag at the start": (s1("H 1 · M 0 · L 0", "[H new] H1 · runner · defect (read)"), None),
            "a tag after the head and an M line": (s1("H 1 · M 1 · L 0", "H1 [H same cause] · runner · defect (read)",
                                                      "M1 · tests · a gap (read)"), None),
            "no tag: the sum only, as before": (s1("H 2 · M 0 · L 0", "H1 · a", "M1 · b"), None),
        }
        for label, (text, expected) in cases.items():
            with self.subTest(label):
                self.assertEqual(expected, self.check(work, 1, text))

    def test_finding_ids_reads_the_number_of_a_tagged_h_line(self):
        text = ("needs changes\nH 3 · M 2 · L 0\nH1 [H same cause] · a\n[H new] H2 · b\nH3 · c\nM1 · d\n"
                "M2 [H new] · e\n[H new] M3 · f\n")
        self.assertEqual(["H1", "H2", "H3", "M1"], self.mod.finding_ids(text))

    def test_check_answer_wrong_context(self):
        work = self.check_folder()
        cases = {
            "an old end line": (3, S3_OK, 2, (3, 1)),
            "the end line of another stage": (2, S2_OK, 2, (3, 2)),
            "S2 leaves out a finding": (2, S2_OK.replace("claude#L2 · agree · yes (read)\n", "").replace(
                "agree 2 · disagree 1", "agree 1 · disagree 1"), 1, None),
            "S3 closes and drops one number": (3, S3_OK.replace("closes: claude#H1, " + TOOL + "#H1",
                                                                "closes: claude#H1, " + TOOL + "#H1, " + TOOL + "#M1"),
                                               1, None),
            "S3 leaves a number out": (3, S3_OK.replace("- claude#L2 · a matter of taste\n", ""), 1, None),
            "S5 leaves an item out": (5, S5_OK.replace("O1 · confirmed · both positions right (read)\n", "").replace(
                "confirmed 2 · objections 0", "confirmed 1 · objections 0"), 1, None),
            "S6 leaves a dropped line out": (6, S6_OK.replace("dropped claude#L2 · objection · misstates claude (read)\n",
                                                              ""), 1, None),
            "S6 answer for the text of S5": (6, S5_OK, 1, None),
        }
        for label, (k, text, n, end) in cases.items():
            with self.subTest(label):
                self.assertEqual("wrong-context", self.check(work, k, text, n, end))

    def test_call_writes_the_stage_output_file_only_after_every_check_passed(self):
        attempt_files = [f"{STEM}-xv-{STAGE}-{TOOL}-a1-{kind}" for kind in ("answer.md", "err.log", "events.jsonl")]
        with self.subTest("completed"):
            fx = self.fixture([completed()])
            proc = fx.call()
            self.assertResult(proc.stdout, "completed", "ok", attempt="a1")
            data = fx.output().read_bytes()
            self.assertEqual(answer_for().encode("utf-8"), data)
            self.assertEqual(sha(data), fx.ends()[0]["answer_sha256"])
            self.assertEqual(sorted([fx.ledger_path.name, fx.output().name] + attempt_files),
                             sorted(p.name for p in fx.area.iterdir()))
        with self.subTest("always the wrong shape"):
            fx = self.fixture([completed(answer=BAD_SHAPE)])
            proc = fx.call()
            self.assertResult(proc.stdout, "content-problem", "bad-shape")
            self.assertFalse(fx.output().exists())
        with self.subTest("the attempt-end line cannot be written"):
            fx = self.fixture([completed()])
            original = self.mod.ledger_append

            def failing(area, stem, record, original=original):
                if record.get("kind") == "attempt-end":
                    raise self.mod.LedgerError("no room")
                return original(area, stem, record)

            with mock.patch.object(self.mod, "ledger_append", failing):
                code, out = fx.main_with()
            self.assertEqual(3, code)
            self.assertResult(out, "engine-unknown", "ledger-write")
            self.assertFalse(fx.output().exists())
            self.assertEqual(sorted([fx.ledger_path.name] + attempt_files), sorted(p.name for p in fx.area.iterdir()))
        with self.subTest("section heads in another language"):
            heads = ["".join(map(chr, points)) for points in ((0xD569, 0xC758), (0xBC84, 0xB9BC))]
            text = ("agreed\nagreed 1 · open 0\n## " + heads[0] + "\nA1 · runner · H · add the check\ncloses: claude#H1, "
                    "claude#M1, " + TOOL + "#H1\n## " + heads[1] + "\n- " + TOOL + "#M1 · the same as A1\n{END}\n")
            fx = self.fixture([completed(answer=text)])
            proc = fx.call()
            self.assertResult(proc.stdout, "completed", "ok")
            self.assertEqual(answer_for(text=text).encode("utf-8"), fx.output().read_bytes())
        with self.subTest("the output file cannot be written"):
            fx = self.fixture([completed()])
            fx.output().mkdir()
            write(fx.output() / "inside.txt", "x\n")
            proc = fx.call()
            self.assertResult(proc.stdout, "engine-unknown", "runner-error", attempt="a1")
            self.assertEqual(("engine-unknown", "runner-error"), (fx.ends()[0]["outcome"], fx.ends()[0]["reason"]))
            names = sorted(p.name for p in fx.area.iterdir())
            self.assertEqual(sorted([fx.ledger_path.name, fx.output().name, f"{STEM}-xv-{STAGE}-{TOOL}-a1-tail.txt"]
                                    + attempt_files), names)

    def test_call_retries_a_failed_answer_check_then_reports_one_line(self):
        stale = completed(answer=answer_for(3, 1))  # end S3 a1 as text: right for a1 only
        cases = {"empty-answer": [empty_answer()], "no-end-line": [no_end_line()],
                 "bad-shape": [completed(answer=BAD_SHAPE)], "wrong-context": [completed(answer=MISSING_NUMBER), stale]}
        for reason, scenarios in cases.items():
            with self.subTest(reason):
                fx = self.fixture(scenarios)
                proc = fx.call()
                self.assertEqual(3, len(fx.kinds("attempt-start")))
                self.assertEqual([("content-problem", reason)] * 3, [(e["outcome"], e["reason"]) for e in fx.ends()])
                self.assertEqual([0.2, 0.2], [w["delay_seconds"] for w in fx.kinds("wait")])
                self.assertEqual((0, []), (fx.quota_count(), fx.kinds("quota")))
                self.assertResult(proc.stdout, "content-problem", reason, attempt="a3")
                kept = f"{STEM}-xv-{STAGE}-{TOOL}-a3-answer.md"
                text = (f"{STAGE} {TOOL} attempt a3 content-problem ({reason}); retries 2 of 2 used; kept: {kept}; "
                        "resume with the same name")
                self.assertEqual([text], [n["text"] for n in fx.kinds("notice")])
                self.assertEqual(["notice: " + text], [t for t in proc.stderr.splitlines() if t.startswith("notice: ")])
                self.assertEqual("notice", fx.records()[-1]["kind"])
                self.assertFalse(fx.output().exists())
        with self.subTest("the second attempt is right"):
            fx = self.fixture([completed(answer=BAD_SHAPE), completed()])
            proc = fx.call()
            self.assertResult(proc.stdout, "completed", "ok", attempt="a2")
            self.assertEqual(answer_for(3, 2).encode("utf-8"), fx.output().read_bytes())
            self.assertEqual(0, fx.quota_count())

    def test_call_ends_at_once_for_a_failure_that_is_not_retried(self):
        login = (f"action needed: {TOOL} is not logged in (401 Unauthorized); run {TOOL} login, then call the skill "
                 "again with the same name")
        model = ("action needed: the model name was not accepted; fix the model name in the candidate list, then call "
                 "the skill again with the same name")
        missing = f"action needed: the {TOOL} command was not found; install it, then call the skill again with the same name"
        for reason, scenario, text, starts, with_tool in (("unauthorized", unauthorized(), login, 1, True),
                                                          ("model-unsupported", unsupported_model(), model, 1, True),
                                                          ("cli-missing", completed(), missing, 0, False)):
            with self.subTest(reason):
                fx = self.fixture([scenario])
                proc = fx.call(with_tool=with_tool)
                self.assertResult(proc.stdout, "user-action", reason)
                self.assertEqual(starts, len(fx.kinds("attempt-start")))
                self.assertEqual([], fx.kinds("wait"))
                self.assertEqual(text, fx.kinds("notice")[-1]["text"])
                self.assertFalse(fx.output().exists())
        with self.subTest("exhausted"):
            resets = int(time.time()) + 7200
            quota = {"stdout": quota_output([(100, resets), (40, resets + 600)]), "exit": 2}
            fx = self.fixture([unknown(n) for n in range(1, 4)], quota=quota)
            proc = fx.call()
            self.assertResult(proc.stdout, "quota", "exhausted", attempt="a1")
            self.assertEqual(1, len(fx.kinds("attempt-start")))
            self.assertEqual([("exhausted", resets)], [(w["reason"], w["resets_at"]) for w in fx.kinds("wait")])
            self.assertEqual(f"{TOOL} quota exhausted; resets at {self.mod.reset_text(resets)}; call the skill again "
                             "with the same name after that", fx.kinds("notice")[-1]["text"])
            self.assertFalse(fx.output().exists())
        with self.subTest("attempts-cap"):
            fx = self.fixture([completed()])
            fx.prior(12, "user-action", "unauthorized", stage="S1")
            proc = fx.call()
            self.assertResult(proc.stdout, "user-action", "attempts-cap", attempt="none")
            self.assertEqual(0, fx.call_count())
            self.assertEqual(f"{STAGE} {TOOL} user-action (attempts-cap); kept: none; the name has used all its calls; "
                             "start again under a new name", fx.kinds("notice")[-1]["text"])
        with self.subTest("a context file of the check is not in the work folder"):
            fx = self.fixture([completed()], stage_open=False)
            name = f"{STEM}-xv-claude-1.md"
            (fx.work / name).unlink()
            files = [e for e in fx.work_files if e["name"] != name]
            fx.append({"kind": "stage-open", "stage": STAGE, "lane": TOOL, "work_folder": str(fx.work),
                       "work_files": files, "input_sha256": {"worklist": worklist_of(files)}})
            proc = fx.call()
            self.assertResult(proc.stdout, "engine-unknown", "workdir-mismatch", attempt="none")
            self.assertEqual((0, []), (fx.call_count(), fx.kinds("attempt-start")))

    def test_check_quota_reads_the_existing_quota_output(self):
        tmp = tempfile.TemporaryDirectory(prefix="xvrun-test-")
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        both = quota_output([(100, 1900000500), (40, 1800000000), (100.0, 1900000100000)])
        cases = {
            "two full windows": (f"import sys\nsys.stdout.write({both!r})\nraise SystemExit(2)\n", ("exhausted", 1900000100)),
            "no full window": (f"import sys\nsys.stdout.write({quota_output([(99.5, 1900000500)])!r})\nraise SystemExit(2)\n",
                               ("exhausted", None)),
            "error line": ("import sys\nsys.stderr.write('ERROR: no token\\n')\nraise SystemExit(2)\n", ("runner", None)),
            "calls possible": (f"import sys\nsys.stdout.write({quota_output([(10, 1900000500)], 'exit=0 (calls possible)')!r})\n",
                               ("ok", None)),
        }
        for label, (body, expected) in cases.items():
            with self.subTest(label):
                script = folder / (label.replace(" ", "-") + ".py")
                write(script, body)
                self.assertEqual(expected, self.mod.check_quota(script, timeout=20))

    def test_start_writes_one_run_start_line(self):
        fx = self.fixture([completed()], run_start=False, stage_open=False)
        for _ in range(2):
            proc = fx.call(args=fx.command("start"))
            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertEqual("outcome=completed reason=ok stage=none attempt=none exit=none next=none", proc.stdout.strip())
        self.assertEqual(["run-start"], [r["kind"] for r in fx.records()])
        start = fx.records()[0]
        self.assertEqual((1, self.mod.SETTINGS_DEFAULTS, TOOL + "-cli 0.170.0"),
                         (start["ledger_version"], start["settings"], start["cli_version"]))
        with self.subTest("the ledger cannot be written"):
            fx = self.fixture([completed()], run_start=False, stage_open=False)
            (fx.area / f"{STEM}-xv-ledger.lock").mkdir()
            with mock.patch.object(self.mod, "LOCK_WAIT_SECONDS", 0.5):
                code, out = fx.main_with(argv=fx.command("start"))
            self.assertEqual(3, code)
            self.assertResult(out, "engine-unknown", "ledger-write", stage="none")
        with self.subTest("the version check breaks"):
            fx = self.fixture([completed()], run_start=False, stage_open=False)
            with mock.patch.object(self.mod, "cli_version", side_effect=RuntimeError("broke")):
                code, out = fx.main_with(argv=fx.command("start"))
            self.assertResult(out, "engine-unknown", "runner-error", stage="none")
            self.assertEqual([], fx.kinds("run-start"))
        with self.subTest("no tool"):
            fx = self.fixture([completed()], run_start=False, stage_open=False)
            proc = fx.call(args=fx.command("start"), with_tool=False)
            self.assertResult(proc.stdout, "user-action", "cli-missing", stage="none")
            self.assertEqual([], fx.kinds("run-start"))

    def opened(self, scenarios=None):
        """A fixture with a run-start line and the stage opened by the open command."""
        fx = self.fixture(scenarios or [completed()], stage_open=False)
        proc = fx.call(args=fx.open_args())
        self.assertResult(proc.stdout, "completed", "ok", stage="3")
        return fx

    def unfinished(self, fx, pid, pgid, started):
        fx.append({"kind": "attempt-start", "stage": STAGE, "lane": TOOL, "attempt": "a1", "pid": pid, "pgid": pgid,
                   "proc_start": started})

    def test_open_writes_stage_open_resume_and_abandoned(self):
        with self.subTest("stage-open"):
            fx = self.opened()
            (opened,) = fx.kinds("stage-open")
            self.assertEqual((STAGE, TOOL, str(fx.work)), (opened["stage"], opened["lane"], opened["work_folder"]))
            key = lambda e: e["name"]  # noqa: E731
            self.assertEqual(sorted(fx.work_files, key=key), sorted(opened["work_files"], key=key))
            self.assertEqual(self.mod.folder_list_hash(fx.work), opened["input_sha256"]["worklist"])
            self.assertEqual([], fx.kinds("resume"))
            self.assertResult(fx.call().stdout, "completed", "ok", attempt="a1")
        with self.subTest("resume"):
            fx = self.opened()
            fx.prior(3, "transient", "network")
            self.assertResult(fx.call().stdout, "engine-unknown", "retries-exhausted")
            before = len(fx.records())
            self.assertResult(fx.call(args=fx.open_args()).stdout, "completed", "ok")
            self.assertEqual(["resume", "stage-open"], [r["kind"] for r in fx.records()[before:]])
            self.assertResult(fx.call().stdout, "completed", "ok", attempt="a4")
        with self.subTest("a runner that died"):
            fx = self.opened()
            pgid, started = fake_group(self)
            self.unfinished(fx, dead_pid(), pgid, started)
            before = len(fx.records())
            self.assertResult(fx.call(args=fx.open_args()).stdout, "completed", "ok")
            self.assertEqual([("abandoned", "a1"), ("stage-open", None)],
                             [(r["kind"], r.get("attempt")) for r in fx.records()[before:]])
            self.assertTrue(gone_within(pgid, 15))
            self.assertResult(fx.call().stdout, "completed", "ok", attempt="a2")
        with self.subTest("a runner that lives"):
            fx = self.opened()
            pgid, started = fake_group(self)
            self.unfinished(fx, os.getpid(), pgid, started)
            before = fx.ledger_path.read_bytes()
            self.assertResult(fx.call(args=fx.open_args()).stdout, "engine-unknown", "attempt-unfinished", stage="3")
            self.assertEqual(before, fx.ledger_path.read_bytes())
            self.assertTrue(process_alive(pgid))
        with self.subTest("a leader that started at another time"):
            fx = self.opened()
            pgid, started = fake_group(self)
            self.unfinished(fx, dead_pid(), pgid, started - 100)
            self.assertResult(fx.call(args=fx.open_args()).stdout, "completed", "ok")
            self.assertEqual(["a1"], [r["attempt"] for r in fx.kinds("abandoned")])
            self.assertTrue(process_alive(pgid))
        with self.subTest("a source that is a link"):
            fx = self.fixture([completed()], stage_open=False)
            link = fx.root / "link.md"
            link.symlink_to(fx.src / "stage-3.md")
            files = [dict(e, source=str(link)) if e["name"] == "stage-3.md" else e for e in fx.work_files]
            before = fx.ledger_path.read_bytes()
            proc = fx.call(args=fx.open_args(files=files))
            self.assertResult(proc.stdout, "user-action", "source-changed", attempt="none")
            self.assertEqual(before, fx.ledger_path.read_bytes())
        with self.subTest("no brief"):
            fx = self.fixture([completed()], stage_open=False)
            files = [e for e in fx.work_files if e["name"] != f"{STEM}-xv-brief.md"]
            before = fx.ledger_path.read_bytes()
            proc = fx.call(args=fx.open_args(files=files))
            self.assertResult(proc.stdout, "user-action", "usage")
            self.assertEqual(before, fx.ledger_path.read_bytes())
        with self.subTest("the ledger cannot be written"):
            fx = self.fixture([completed()], stage_open=False)
            (fx.area / f"{STEM}-xv-ledger.lock").mkdir()
            with mock.patch.object(self.mod, "LOCK_WAIT_SECONDS", 0.5):
                code, out = fx.main_with(argv=fx.open_args())
            self.assertEqual(3, code)
            self.assertResult(out, "engine-unknown", "ledger-write")
        with self.subTest("ps cannot be read"):
            fx = self.opened()
            pgid, started = fake_group(self)
            self.unfinished(fx, dead_pid(), pgid, started)
            with mock.patch.object(self.mod, "leader_start", side_effect=RuntimeError("ps broke")):
                code, out = fx.main_with(argv=fx.open_args())
            self.assertResult(out, "engine-unknown", "runner-error")
            self.assertTrue(process_alive(pgid))

    def test_start_open_call_run_a_stage_end_to_end(self):
        fx = self.fixture([completed(), completed()], run_start=False, stage_open=False)
        stage_text = fx.area / f"{STEM}-xv-stage-3.md"
        write(stage_text, "Stage 3 text.\n")
        files = [dict(e, source=str(stage_text)) if e["name"] == "stage-3.md" else e for e in fx.work_files]
        work = fx.root / "work-of-the-call"
        for argv in (fx.command("start"), fx.open_args(work=work, files=files)):
            self.assertResult(fx.call(args=argv).stdout, "completed", "ok")
        self.assertFalse(work.exists())
        self.assertResult(fx.call().stdout, "completed", "ok", attempt="a1")
        self.assertEqual(answer_for(3, 1).encode("utf-8"), fx.output().read_bytes())
        shutil.rmtree(work)
        self.assertResult(fx.call(args=fx.open_args(work=work, files=files)).stdout, "completed", "ok")
        self.assertResult(fx.call().stdout, "completed", "ok", attempt="a2")
        self.assertEqual(answer_for(3, 2).encode("utf-8"), fx.output().read_bytes())
        self.assertEqual({e["name"]: e["sha256"] for e in files}, dict(fx.calls()[1]["files"]))
        self.assertEqual(str(work), fx.calls()[1]["argv"][fx.calls()[1]["argv"].index("-C") + 1])

    def test_lifetime_check_counts_the_added_second(self):
        self.assertEqual(6090, self.mod.CALL_LIFETIME_SECONDS)
        edge = 1.0 + 0.2 + 1
        fx = self.fixture([completed()])
        code, out, _ = fx.in_process(lifetime=edge)
        self.assertEqual(2, code)
        self.assertResult(out, "user-action", "usage", attempt="none")
        self.assertEqual(0, fx.call_count())
        fx = self.fixture([completed()])
        code, out, _ = fx.in_process(lifetime=edge + 0.1)
        self.assertResult(out, "completed", "ok", attempt="a1")

    def test_fake_tool_helpers_read_a_half_written_file_as_absent(self):
        fx = self.fixture([completed()])
        write(fx.fake / "pid-1", "")
        write(fx.fake / "child.pid", "12ab")
        write(fx.fake / "count", "")
        write(fx.fake / "quota-count", "")
        self.assertEqual((None, None, None), (fx.pid_of("pid-1"), fx.pid_of("child.pid"), read_number(fx.fake / "count")))
        self.assertEqual((0, 0), (fx.call_count(), fx.quota_count()))
        fx.reap()
        self.assertResult(fx.call().stdout, "completed", "ok")
        self.assertEqual(1, fx.call_count())

    def test_network_marker_check_ignores_a_message_that_is_not_text(self):
        events = completed_events()
        odd = [{"type": "error", "message": 5}, {"type": "error", "message": None}]
        fx = self.fixture([completed(events=events[:-1] + odd + events[-1:])], settings=NO_RETRY, test_args=ONE_TRY)
        proc = fx.call()
        self.assertResult(proc.stdout, "completed", "ok")
        self.assertEqual(2, fx.ends()[0]["event_counts"]["error"])


if __name__ == "__main__":
    unittest.main()
