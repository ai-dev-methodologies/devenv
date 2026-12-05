"""SessionStart hook: the context-budget log line, the lean notice, the over-cap report and the doctor verdict."""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "scripts" / "hook_session_start.py"
STATE = ROOT / "scripts" / "devenv_state.py"
CAP = 49152
SID = "00000000-0000-4000-8000-0000000000aa"
OFF_LINE = r"^lean-mode: off \(by the user, since [0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z\)$"  # leanon: the off notice
LINE_RE = re.compile(r"^context-budget \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ \S+ total=\d+ cap=\d+ "
                     r"status=(ok|over) files=\d+ missing=\d+$")


def load_hook():
    spec = importlib.util.spec_from_file_location("hook_session_start_under_test", HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SessionStartTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.proj = self.tmp / "proj"
        self.proj.mkdir()
        self.root = self.tmp / "state"
        self.log = self.tmp / "logs" / "budget.log"

    def env(self):
        env = {k: v for k, v in os.environ.items() if k not in ("HANDOFF_LOG",)}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8")
        return env

    def user_rules(self, size):
        (self.home / ".claude" / "CLAUDE.md").write_bytes(b"x" * size)

    def state(self, *args):
        proc = subprocess.run([sys.executable, str(STATE), *args, "--root", str(self.root)], capture_output=True,
                              text=True, encoding="utf-8", env=self.env())
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def lean_on(self):
        self.state("lean", "on", "--cwd", str(self.proj))

    def lean_off(self):
        """This project's `on: false` entry (lean mode is on by default)."""
        self.state("lean", "off", "--cwd", str(self.proj))

    def run_hook(self, *args, payload=None, root=True, log=True):
        if payload is None:
            payload = {"session_id": SID, "transcript_path": str(self.tmp / "t.jsonl"), "cwd": str(self.proj),
                       "hook_event_name": "SessionStart", "source": "startup"}
        argv = [sys.executable, str(HOOK), *args]
        if log:
            argv += ["--log", str(self.log)]
        if root:
            argv += ["--root", str(self.root)]
        stdin = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run(argv, input=stdin, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=self.env(), cwd=str(self.tmp), timeout=60)

    def context(self, proc):
        """additionalContext of the hook output, or None when the hook printed nothing."""
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        if not proc.stdout.strip():
            return None
        out = json.loads(proc.stdout)
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "SessionStart")
        return out["hookSpecificOutput"]["additionalContext"]

    @staticmethod
    def version():
        return json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]

    def log_lines(self):
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []


class SessionStartTests(SessionStartTestCase):
    def test_over_cap_lean_on_reports(self):
        self.user_rules(CAP + 1)
        self.lean_on()
        self.state("dev", "on")
        ctx = self.context(self.run_hook())
        self.assertIn("lean-mode: on (since ", ctx)
        self.assertIn(f"total={CAP + 1} cap={CAP}", ctx)
        self.assertIn("CLAUDE.md", ctx)
        lines = self.log_lines()
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], LINE_RE)
        self.assertIn(f" {self.proj} total={CAP + 1} cap={CAP} status=over ", lines[0])
        events = [json.loads(ln) for ln in (self.root / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(e["kind"], e["lean_on"], e["start_bytes"]) for e in events],
                         [("session_start", True, CAP + 1)])

    def test_over_cap_lean_off_silent_but_logged(self):
        self.user_rules(CAP + 1)
        self.lean_off()
        proc = self.run_hook()
        self.assertRegex(self.context(proc), OFF_LINE)  # leanon ⑤: the off notice only, no over-cap report
        self.assertEqual(proc.stderr, "")
        lines = self.log_lines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("status=over", lines[0])
        self.assertFalse((self.root / "events.jsonl").exists(), "developer mode is off: no event")

    def test_under_cap_lean_on_only_notice(self):
        self.user_rules(CAP)  # exactly the cap is still ok
        self.lean_on()
        ctx = self.context(self.run_hook())
        self.assertTrue(ctx.startswith("lean-mode: on (since "), ctx)
        self.assertNotIn("total=", ctx)
        self.assertNotIn("over", ctx)
        lines = self.log_lines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn(f"total={CAP} cap={CAP} status=ok", lines[0])

    def test_folder_above_the_project_has_no_lean_notice(self):
        self.lean_on()
        payload = {"session_id": SID, "transcript_path": str(self.tmp / "t.jsonl"), "cwd": str(self.tmp),
                   "hook_event_name": "SessionStart", "source": "startup"}
        ctx = self.context(self.run_hook(payload=payload))  # the folder above has no entry: on by default
        self.assertTrue(ctx.startswith("lean-mode: on (default)"), ctx)

    def test_additional_context_under_10000_chars(self):
        deep = self.proj
        for i in range(4):
            deep = deep / (f"{i:02d}" + "d" * 200)
        deep.mkdir(parents=True)
        (deep / "CLAUDE.md").write_bytes(b"x" * CAP)
        (deep / "CLAUDE.local.md").write_bytes(b"y" * CAP)
        rules = self.home / ".claude" / "rules"
        rules.mkdir()
        for i in range(30):
            (rules / (f"{i:02d}" + "r\n" * 50 + ".md")).write_bytes(b"z" * 1000)
        # outside git the project key is the cwd itself, so lean is set for the folder the session starts in
        self.state("lean", "on", "--cwd", str(deep))
        ctx = self.context(self.run_hook(payload={"session_id": SID, "cwd": str(deep),
                                                  "hook_event_name": "SessionStart", "source": "startup"}))
        self.assertIn("status=over", self.log_lines()[0])
        self.assertIn("total=", ctx)
        self.assertLess(len(ctx), 10000)
        self.assertEqual(ctx.splitlines(), [ctx], "one line, even with a newline in a file name")

    def test_symlinked_cwd_outside_git_uses_the_same_project_key_as_the_other_hooks(self):
        # Outside git the project key is the cwd as given (devenv_state.git_project). The other hooks pass the
        # input cwd unchanged, so this hook must not resolve the symbolic link before judging lean mode.
        if not hasattr(os, "symlink"):
            self.fail("os.symlink is not available")
        link = self.tmp / "link"
        link.symlink_to(self.proj, target_is_directory=True)
        self.state("lean", "on", "--cwd", str(link))
        spec = importlib.util.spec_from_file_location("devenv_state_for_symlink", STATE)
        state = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(state)
        self.assertTrue(state.lean_status(str(link), SID, root=self.root)["on"], "the other hooks see lean on")
        ctx = self.context(self.run_hook(payload={"session_id": SID, "cwd": str(link),
                                                  "hook_event_name": "SessionStart", "source": "startup"}))
        self.assertIsNotNone(ctx, "lean notice missing for a symlinked cwd")
        self.assertTrue(ctx.startswith("lean-mode: on (since "), ctx)

    def test_log_root_isolation(self):
        self.user_rules(10)
        self.lean_on()
        self.state("dev", "on")
        default_log = self.home / ".claude" / "logs" / "context-budget.log"
        self.assertIsNotNone(self.context(self.run_hook()))
        self.assertEqual(len(self.log_lines()), 1)
        self.assertFalse(default_log.exists(), "--log replaces the default log path")
        self.assertFalse((self.home / ".claude" / "state").exists(), "--root replaces the state folder")
        self.assertFalse((self.home / ".claude" / "handoffs").exists(), "--root replaces the events folder")
        self.assertTrue((self.root / "events.jsonl").is_file())
        home_state = self.home / ".claude" / "state"  # this project off in the default state too (on by default)
        home_state.mkdir()
        (home_state / "lean-mode.json").write_text(json.dumps({"on": False, "projects": {
            self.proj.as_posix(): {"on": False, "since": "2026-12-05T00:00:00Z"}}}), encoding="utf-8")
        proc = self.run_hook(log=False, root=False)
        ctx = self.context(proc)
        self.assertNotIn("lean-mode: on", ctx, "lean state under --root is not the default state")
        # without --root the baseline step runs: the shipped bundle is not set up in this home, so one line says so
        # (leanon ⑤: after the default state's off notice)
        self.assertEqual(f"lean-mode: off (by the user, since 2026-12-05T00:00:00Z) · devenv baseline "
                         f"{self.version()}: not set up on this machine; the user can review and apply it with "
                         f"/devenv:setup", ctx)
        self.assertFalse((self.home / ".claude" / "state" / "devenv-baseline.json").exists())
        self.assertEqual(len(default_log.read_text(encoding="utf-8").splitlines()), 1)
        self.assertEqual(len(self.log_lines()), 1)

    def test_errors_exit_1_never_0_or_2(self):
        self.user_rules(10)
        self.log.mkdir(parents=True)  # the log path is a folder: the line cannot be written
        cases = {"log not writable": self.run_hook(), "stdin not JSON": self.run_hook(payload="{nope"),
                 "unknown argument": self.run_hook("--bogus")}
        for name, proc in cases.items():
            with self.subTest(name):
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertTrue(proc.stderr.startswith("hook_session_start: "), proc.stderr)
                self.assertEqual(proc.stdout, "")


class PriorityBlockTests(SessionStartTestCase):
    HEAD = "[devenv priority] Work order classes for this project, highest first:"

    def run_with_home(self):
        return self.run_hook("--home", str(self.home))

    def test_no_section_adds_nothing(self):
        self.assertNotIn("[devenv priority]", self.context(self.run_with_home()) or "")

    def test_section_adds_one_block(self):
        rules = self.home / ".claude" / "devenv.local.md"
        rules.write_text("## priority\n1. hotfix: production fixes\n2. features: the rest\n", encoding="utf-8")
        ctx = self.context(self.run_with_home())
        # the baseline step's own line (the shipped bundle is not set up in this home) comes first
        self.assertTrue(ctx.endswith(f"\n{self.HEAD}\n1. hotfix: production fixes\n2. features: the rest\n"
                                     "Within a class, follow the default order rule."), ctx)

    def test_replay_root_without_home_reads_no_priority(self):
        self.lean_off()
        (self.home / ".claude" / "devenv.local.md").write_text("## priority\n1. hotfix: x\n", encoding="utf-8")
        self.assertRegex(self.context(self.run_hook()), OFF_LINE)  # leanon ⑤: the off notice only, no priority


class ProjectOffNoticeTests(SessionStartTestCase):
    """A repository on the user layer's `## project-off` list is named at session start, so nothing is off silently."""

    LINE = "[devenv] project-off: agent-gate, lane-check off for this repository"

    def test_a_listed_repository_is_named_to_the_session_and_the_user(self):
        rules = self.home / ".claude" / "devenv.local.md"
        rules.write_text(f"## project-off\n{self.proj}: lane-check, agent-gate\n", encoding="utf-8")
        proc = self.run_hook("--home", str(self.home))
        self.assertIn(self.LINE, self.context(proc))
        self.assertIn(self.LINE, json.loads(proc.stdout)["systemMessage"])

    def test_an_unlisted_repository_and_a_replay_say_nothing(self):
        rules = self.home / ".claude" / "devenv.local.md"
        rules.write_text(f"## project-off\n{self.tmp / 'other'}: agent-gate\n", encoding="utf-8")
        self.assertNotIn("project-off", self.run_hook("--home", str(self.home)).stdout)
        rules.write_text(f"## project-off\n{self.proj}: agent-gate\n", encoding="utf-8")
        self.assertNotIn("project-off", self.run_hook().stdout)


class StartVerdictTests(unittest.TestCase):
    def test_start_verdict_is_pure_and_names_three_largest(self):
        hook = load_hook()
        rows = [(Path("/a"), 10), (Path("/b"), None), (Path("/c"), CAP), (Path("/d"), 5), (Path("/e"), 7)]
        over = hook.start_verdict(rows)
        self.assertEqual((over["status"], over["total"], over["cap"]), ("FAIL", CAP + 22, CAP))
        self.assertEqual(over["largest"], [(Path("/c"), CAP), (Path("/a"), 10), (Path("/e"), 7)])
        self.assertEqual(hook.start_verdict(rows, cap=CAP + 22)["status"], "PASS")
        self.assertEqual(hook.start_verdict([])["status"], "PASS")


class EvidenceSealStartTests(SessionStartTestCase):
    """The SessionStart hook writes the evidence seal once per session; the Stop hook compares against it."""

    def setUp(self):
        super().setUp()
        folder = self.home / ".claude" / "projects" / "-tmp-proj"
        folder.mkdir(parents=True)
        self.transcript = folder / f"{SID}.jsonl"
        self.transcript.write_text('{"type": "user"}\n', encoding="utf-8")
        self.other = folder / "11111111-0000-4000-8000-000000000001.jsonl"
        self.other.write_text("".join(json.dumps({"n": i}) + "\n" for i in range(50)), encoding="utf-8")
        self.seal = self.root / "evidence-seal" / f"{SID}.json"

    def start(self, source="startup"):
        payload = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.proj),
                   "hook_event_name": "SessionStart", "source": source}
        proc = self.run_hook(payload=payload)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc

    def test_session_start_writes_the_evidence_seal(self):
        self.lean_off()
        proc = self.start()
        self.assertTrue(self.seal.is_file())
        self.assertIn(str(self.other), json.loads(self.seal.read_text(encoding="utf-8"))["files"])
        self.assertRegex(json.loads(proc.stdout)["systemMessage"], OFF_LINE)  # a written seal says nothing (leanon ⑤)

    def test_compact_and_resume_keep_the_existing_seal(self):
        self.start()
        first = self.seal.read_bytes()
        self.other.write_text("cut\n", encoding="utf-8")
        for source in ("compact", "resume", "clear"):
            with self.subTest(source):
                self.start(source)
                self.assertEqual(first, self.seal.read_bytes())
        stop = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.proj),
                "hook_event_name": "Stop", "stop_hook_active": False}
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "hook_context.py"), "--root", str(self.root)],
                              input=json.dumps(stop), capture_output=True, text=True, encoding="utf-8",
                              env=self.env(), cwd=str(self.tmp), timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual("block", out.get("decision"), out)
        self.assertIn("truncated", out["reason"])



class EvidenceSealFixPassTests(SessionStartTestCase):
    """D2 fix pass: the first session of a new project, and a compact start after the seal was removed."""

    def setUp(self):
        super().setUp()
        folder = self.home / ".claude" / "projects" / "-tmp-proj"
        folder.mkdir(parents=True)
        self.transcript = folder / f"{SID}.jsonl"
        self.transcript.write_text('{"type": "user"}\n', encoding="utf-8")
        self.other = folder / "11111111-0000-4000-8000-000000000001.jsonl"
        self.other.write_text("".join(json.dumps({"n": i}) + "\n" for i in range(50)), encoding="utf-8")
        self.seal = self.root / "evidence-seal" / f"{SID}.json"

    start = EvidenceSealStartTests.start

    def stop(self):
        stop = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.proj),
                "hook_event_name": "Stop", "stop_hook_active": False}
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "hook_context.py"), "--root", str(self.root)],
                              input=json.dumps(stop), capture_output=True, text=True, encoding="utf-8",
                              env=self.env(), cwd=str(self.tmp), timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout) if proc.stdout.strip() else None

    def test_the_first_session_of_a_new_project_writes_a_seal(self):  # judge H2 (t4 E7)
        self.transcript = self.home / ".claude" / "projects" / "-tmp-new" / f"{SID}.jsonl"
        self.start()
        self.assertTrue(self.seal.is_file())
        self.transcript.parent.mkdir()
        self.transcript.write_text('{"type": "user"}\n', encoding="utf-8")
        self.assertIsNone(self.stop())

    def test_a_compact_start_after_the_seal_was_removed_writes_none(self):  # judge M2 (t8 E23)
        self.start()
        self.seal.unlink()
        self.other.write_text("cut\n", encoding="utf-8")
        self.start("compact")
        self.assertFalse(self.seal.exists())
        out = self.stop()
        self.assertEqual("block", (out or {}).get("decision"), out)
        self.assertIn("seal lost", out["reason"])

if __name__ == "__main__":
    unittest.main()
