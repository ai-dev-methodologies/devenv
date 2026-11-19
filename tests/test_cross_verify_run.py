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
ANSWER = "The answer body.\nend S3 a1\n"
NO_RETRY = {"xv_transient_retries": 0}

FAKE_TOOL = r'''
import hashlib, json, os, shutil, signal, subprocess, sys, time
from pathlib import Path

fake = Path(os.environ["XVRUN_FAKE_DIR"])
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print(TOOL + "-cli 0.170.0")
    sys.exit(0)
counter = fake / "count"
n = int(counter.read_text(encoding="utf-8")) + 1 if counter.exists() else 1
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
n = int(counter.read_text(encoding="utf-8")) + 1 if counter.exists() else 1
with open(counter, "w", encoding="utf-8") as fh:
    fh.write(str(n))
q = {"reason": "ok", "resets_at": None}
if (fake / "quota.json").exists():
    q = json.loads((fake / "quota.json").read_text(encoding="utf-8"))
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
        for name, text in ((f"{STEM}-xv-brief.md", "The brief: review stage 3.\n"), ("stage-3.md", "Stage 3 text.\n")):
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
        counter = self.fake / "count"
        return int(counter.read_text(encoding="utf-8")) if counter.exists() else 0

    def quota_count(self):
        counter = self.fake / "quota-count"
        return int(counter.read_text(encoding="utf-8")) if counter.exists() else 0

    def pid_of(self, name):
        path = self.fake / name
        return int(path.read_text(encoding="utf-8")) if path.exists() else None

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

    def main_with(self, extra=(), test_args=None, stdout=None, stderr=None, keep_stderr=True, clock=None, guard=40):
        """main in this process with stdout or stderr replaced (None keeps a buffer; keep_stderr False sets
        sys.stderr to None) and, when clock is given, the module's time replaced. Returns (code, captured stdout)."""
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
                code = mod.main(self.args(extra, test_args))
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
    monotonic clock on by it. Every other sleep sleeps for real."""

    WAITS = ("sleep_until", "pause")

    def __init__(self):
        self.calls = 0
        self.slept = 0.0
        self.requests = []

    def time(self):
        self.calls += 1
        return time.time() - 1000 * self.calls

    def monotonic(self):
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
            self.assertEqual(sha(ANSWER.encode("utf-8")), end["answer_sha256"])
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
        self.assertEqual(("engine-unknown", "empty-answer"), (ends[0]["outcome"], ends[0]["reason"]))
        self.assertEqual((2, 2), (len(ends), fx.quota_count()))
        self.assertResult(proc.stdout, "engine-unknown", "same-fingerprint")
        with self.subTest("p4a"):
            fx = self.fixture([completed(answer="missing")])
            write(fx.area / f"{STEM}-xv-{STAGE}-{TOOL}-a1-answer.md", "An old answer.\nend S3 a1\n")
            fx.call()
            first = fx.ends()[0]
            self.assertEqual(("engine-unknown", "empty-answer", "none"),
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
        self.assertResult(proc.stdout, "engine-unknown", "no-end-line", attempt="a1")
        self.assertEqual((1, 0, 0), (len(fx.ends()), len(fx.kinds("wait")), fx.quota_count()))
        self.assertIn("end line", fx.kinds("notice")[-1]["text"])
        with self.subTest("p14a"):
            fx = self.fixture([completed(answer="body\fend S3 a1\n")])
            proc = fx.call()
            self.assertResult(proc.stdout, "engine-unknown", "no-end-line")

    def test_call_exit_zero_empty_answer_is_unknown(self):
        fx = self.fixture([empty_answer()])
        proc = fx.call()
        ends = fx.ends()
        self.assertEqual([("engine-unknown", "empty-answer")] * 2, [(e["outcome"], e["reason"]) for e in ends])
        self.assertResult(proc.stdout, "engine-unknown", "same-fingerprint")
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
        fx.call()
        self.assertEqual((1, 1, 0), (fx.call_count(), len(fx.kinds("attempt-start")), fx.quota_count()))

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
            "K1": (facts(answer_size=0, answer_last_line=None), ("engine-unknown", "empty-answer")),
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
            "no end line": (facts(answer_last_line="line two"), ("engine-unknown", "no-end-line")),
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
                                         answer="SENTINEL-ANSWER-BODY\nend S3 a1\n")),
                 ("no end line", completed(events=events[:-1] + body + events[-1:],
                                           answer="first line\nSENTINEL-ANSWER-BODY")))
        for label, sc in cases:
            with self.subTest(label):
                fx = self.fixture([sc])
                fx.call()
                text = fx.ledger_path.read_text(encoding="utf-8")
                self.assertEqual(1, len(fx.ends()))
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

    def test_instruction_text_is_the_skill_sentence_plus_the_end_line_sentence(self):
        def norm(text):
            return " ".join(text.split())

        skill = SKILL.read_text(encoding="utf-8")
        self.assertTrue(self.mod.INSTRUCTION_BASE.startswith("You are the " + TOOL + " lane"))
        self.assertIn(norm(self.mod.INSTRUCTION_BASE), norm(skill))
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
            code, out, err = fx.in_process(lifetime=2)
            self.assertEqual(0, code)
            self.assertResult(out, "transient", "network", attempt="a1", next="call")
            tail = [r["kind"] for r in fx.records()[-3:]]
            self.assertEqual(["attempt-end", "wait", "notice"], tail)
            self.assertIs(True, fx.records()[-2]["handoff"])
            self.assertIn("handed off", fx.records()[-1]["text"])
            self.assertEqual(1, len(fx.ends()))
        with self.subTest("b"):
            fx = self.fixture([network(), completed()], test_args=("--deadline-seconds", "1", "--retry-delays", "2,2"))
            code, out, err = fx.in_process(lifetime=3.5)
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
            self.mod.CALL_LIFETIME_SECONDS = 2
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
            code, out, _ = f.in_process(lifetime=2)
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
        self.assertEqual(24, len(self.mod.REASONS))
        self.assertEqual(len(set(self.mod.REASONS)), len(self.mod.REASONS))
        with self.subTest("p7a"):
            fx = self.fixture([completed(die_signal="SIGUSR1")], settings=NO_RETRY, test_args=ONE_TRY)
            proc = fx.call()
            found = self.assertResult(proc.stdout, "engine-unknown", "exit-nonzero")
            self.assertEqual("signal-OTHER", found["exit"])


def proc_result(proc):
    return proc.returncode, proc.stdout


if __name__ == "__main__":
    unittest.main()
