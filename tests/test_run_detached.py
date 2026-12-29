"""Tests for scripts/run_detached.py: a command started apart from its caller, and the one answer about it.

Every run lives in a temporary folder with its own HOME and the usage record off. The commands are short Python
snippets; one that waits ends by itself after LIMIT seconds, so a failed test leaves nothing running for long.
"""
import io
import json
import os
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "run_detached.py"
sys.path.insert(0, str(ROOT / "scripts"))

LIMIT = 90  # seconds a waiting command lives at most
FINISHED, REFUSED, RUNNING, CUT, UNKNOWN = 0, 2, 3, 4, 5  # exit codes of the command
WAIT_FOR = ("import sys, time, pathlib\n"
            f"end = time.monotonic() + {LIMIT}\n"
            "print('started', flush=True)\n"
            "while not pathlib.Path(sys.argv[1]).exists() and time.monotonic() < end:\n"
            "    time.sleep(0.05)\n"
            "print('released', flush=True)\n")


@unittest.skipUnless(sys.platform == "darwin" or sys.platform.startswith("linux"), "macOS and Linux only")
class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.env = {**os.environ, "HOME": str(self.tmp), "USERPROFILE": str(self.tmp), "DEVENV_USAGE_LOG": "off"}
        self.log = self.tmp / "run.log"
        self.marker = self.tmp / "run.log.run.json"
        self.gate = self.tmp / "gate"
        self.addCleanup(self.stop_everything)  # runs before the folder is removed

    def stop_everything(self):
        """Kill what a test left running: only a process that is still the recorded one, and never this one."""
        for marker in self.tmp.rglob("*.run.json"):
            try:
                import run_detached
                record = json.loads(marker.read_text(encoding="utf-8"))
                for who in (record["supervisor"], record["child"]):
                    if record["end"] is None and who["pid"] != os.getpid() and run_detached.runs(who):
                        os.killpg(who["pid"], signal.SIGKILL)
            except (ImportError, OSError, ValueError, KeyError, TypeError):
                pass

    def cli(self, *args, **env):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8",
                              env={**self.env, **env}, cwd=str(self.tmp), timeout=LIMIT)

    def start(self, *command, log=None, options=(), **env):
        return self.cli("start", "--log", str(log or self.log), *options, "--", *command, **env)

    def python(self, code, *args, **kwargs):
        proc = self.start(sys.executable, "-c", code, *args, **kwargs)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return proc

    def waiting(self):
        self.python(WAIT_FOR, str(self.gate))

    def release(self):
        self.gate.write_bytes(b"")

    def answer(self, code, *args):
        proc = self.cli(*args)
        self.assertEqual(code, proc.returncode, proc.stdout + proc.stderr)
        words = {FINISHED: "finished", RUNNING: "running", CUT: "cut", UNKNOWN: "unknown"}
        self.assertEqual(f"state: {words[code]}", proc.stdout.splitlines()[0])
        return proc.stdout

    def record(self):
        return json.loads(self.marker.read_text(encoding="utf-8"))

    def write_record(self, record):
        self.marker.write_text(json.dumps(record), encoding="utf-8")

    def finish(self):
        return self.answer(FINISHED, "wait", str(self.log), "--timeout", str(LIMIT))

    def wait_for_the_log(self, word):
        end = time.monotonic() + 30
        while word not in self.log.read_text(encoding="utf-8"):
            self.assertLess(time.monotonic(), end, f"the log never said {word!r}")
            time.sleep(0.05)

    def kill_and_reap(self, *roles):
        """SIGKILL the recorded processes and return once none of them runs."""
        import run_detached
        record = self.record()
        for role in roles:
            os.kill(record[role]["pid"], signal.SIGKILL)
        end = time.monotonic() + 30
        while any(run_detached.runs(record[role]) for role in roles):
            self.assertLess(time.monotonic(), end, "a killed process still runs")
            time.sleep(0.05)


class AnswerTests(Base):
    def test_start_prints_three_places_and_finished_gives_the_exit_code_and_the_log_end(self):
        proc = self.python("print('\\n'.join(f'line {n}' for n in range(30)))")
        lines = proc.stdout.splitlines()
        self.assertEqual(["run", "log", "marker"], [line.split(":")[0] for line in lines])
        self.assertEqual([f"log: {self.log}", f"marker: {self.marker}"], lines[1:])
        out = self.finish()
        self.assertIn("\nexit: 0\n", out)
        self.assertIn(f"run: {lines[0].split()[1]}\n", out)
        self.assertEqual([f"line {n}" for n in range(20, 30)], out.split("end of the log:\n")[1].splitlines())
        self.assertIn("\nexit: 0\n", self.answer(FINISHED, "status", str(self.marker)))

    def test_a_command_that_fails_is_finished_with_its_exit_code(self):
        self.python("import sys; print('boom', file=sys.stderr); sys.exit(7)")
        out = self.finish()
        self.assertIn("\nexit: 7\n", out)
        self.assertIn("boom", out)

    def test_a_command_ended_by_a_signal_has_the_exit_code_a_shell_shows(self):
        self.python("import os, signal; os.kill(os.getpid(), signal.SIGKILL)")
        self.assertIn(f"\nexit: {128 + signal.SIGKILL}\n", self.finish())

    def test_running_until_the_command_ends(self):
        self.waiting()
        self.assertIn("name", self.record())
        self.answer(RUNNING, "status", str(self.log))
        began = time.monotonic()
        self.answer(RUNNING, "wait", str(self.log), "--timeout", "1")
        self.assertGreaterEqual(time.monotonic() - began, 1)
        self.release()
        self.assertIn("released", self.finish())

    def test_the_run_goes_on_after_the_caller_and_its_process_group_are_killed(self):
        code = ("import subprocess, sys, time\n"
                "done = subprocess.run(sys.argv[1:])\n"
                "print('rc', done.returncode, flush=True)\n"
                f"time.sleep({LIMIT})\n")
        caller = subprocess.Popen(
            [sys.executable, "-c", code, sys.executable, str(SCRIPT), "start", "--log", str(self.log), "--",
             sys.executable, "-c", WAIT_FOR, str(self.gate)],
            stdout=subprocess.PIPE, text=True, encoding="utf-8", env=self.env, cwd=str(self.tmp),
            start_new_session=True)
        self.addCleanup(caller.stdout.close)
        for line in caller.stdout:
            if line.startswith("rc "):
                break
        self.assertEqual("rc 0\n", line)
        os.killpg(caller.pid, signal.SIGHUP)
        caller.wait(timeout=30)
        self.answer(RUNNING, "status", str(self.log))
        self.release()
        self.assertIn("\nexit: 0\n", self.finish())

    def test_cut_after_the_supervisor_and_the_command_are_killed(self):
        self.waiting()
        self.kill_and_reap("supervisor", "child")
        self.assertIn("\nwhy: ", self.answer(CUT, "status", str(self.log)))
        self.answer(CUT, "wait", str(self.log), "--timeout", str(LIMIT))

    def test_a_command_that_outlives_its_supervisor_is_running_and_then_cut(self):
        self.waiting()
        self.kill_and_reap("supervisor")
        self.assertIn("no exit code will be written", self.answer(RUNNING, "status", str(self.log)))
        self.kill_and_reap("child")
        self.answer(CUT, "status", str(self.log))

    def test_a_supervisor_gone_before_it_recorded_the_command_is_unknown(self):
        """The supervisor kills itself where it would record the command it has just started, so the command runs on
        and the marker does not say which process it is."""
        code = ("import os, signal, sys\n"
                "sys.path.insert(0, sys.argv[1])\n"
                "import run_detached\n"
                "identity = run_detached.identity\n"
                "def die_at_the_command(pid):\n"
                "    if pid != os.getpid():\n"
                "        os.kill(os.getpid(), signal.SIGKILL)\n"
                "    return identity(pid)\n"
                "run_detached.identity = die_at_the_command\n"
                "run_detached.supervise()\n")
        self.log.write_bytes(b"")
        spec = {"id": "1", "name": None, "cwd": str(self.tmp), "log": str(self.log),
                "command": [sys.executable, "-c", WAIT_FOR, str(self.gate)]}
        done = subprocess.run([sys.executable, "-c", code, str(SCRIPT.parent)], input=json.dumps(spec),
                              capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=LIMIT)
        self.assertEqual(-signal.SIGKILL, done.returncode, done.stderr)
        self.addCleanup(self.release)
        self.assertIsNone(self.record()["child"])
        self.wait_for_the_log("started")
        out = self.answer(UNKNOWN, "status", str(self.log))
        self.assertIn("\nwhy: the command's process was not recorded, so it cannot be told whether it runs\n", out)
        self.release()
        self.wait_for_the_log("released")  # it was running all along

    def test_a_command_that_signals_its_own_process_group_still_leaves_its_exit_code(self):
        self.assertEqual(0, self.start("sh", "-c", "kill -TERM 0; sleep 2").returncode)
        self.assertIn(f"\nexit: {128 + signal.SIGTERM}\n", self.finish())

    def test_a_process_number_taken_by_another_process_is_cut(self):
        """The recorded numbers belong to a live process (this one): only the start time tells them apart."""
        import run_detached
        self.python("pass")
        self.finish()
        record = self.record()
        mine = {"pid": os.getpid(), "started": run_detached.process_info(os.getpid())[0]}
        other = {"pid": os.getpid(), "started": "another time"}
        gone = {"pid": record["supervisor"]["pid"], "started": "another time"}
        for supervisor, child, code in ((mine, gone, RUNNING), (gone, mine, RUNNING), (other, gone, CUT),
                                        (gone, other, CUT), (other, other, CUT), (other, None, UNKNOWN)):
            with self.subTest(supervisor=supervisor, child=child):
                self.write_record({**record, "end": None, "exit": None, "supervisor": supervisor, "child": child})
                self.answer(code, "status", str(self.log))

    def test_a_process_that_exited_and_is_not_reaped_does_not_run(self):
        import run_detached
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        self.addCleanup(child.wait)
        end = time.monotonic() + 30
        while not run_detached.process_info(child.pid)[1]:
            self.assertLess(time.monotonic(), end, "the child did not exit")
            time.sleep(0.05)
        self.assertFalse(run_detached.runs(run_detached.identity(child.pid)))

    def test_an_end_written_while_the_processes_are_looked_at_is_finished(self):
        import run_detached
        self.python("pass")
        self.finish()
        done = self.record()
        self.write_record({**done, "end": None, "exit": None})

        def ends_now(pid):
            self.write_record(done)

        with mock.patch.object(run_detached, "process_info", ends_now):
            self.assertEqual("finished", run_detached.judge(self.marker)[0])

    def test_processes_that_cannot_be_looked_at_are_unknown(self):
        import run_detached
        self.waiting()
        with mock.patch.object(run_detached, "process_info", side_effect=OSError("not allowed")):
            state, _, why = run_detached.judge(self.marker)
        self.assertEqual("unknown", state)
        self.assertIn("not allowed", why)

    def test_a_marker_that_is_missing_or_broken_is_unknown_with_its_reason(self):
        self.assertIn("no marker", self.answer(UNKNOWN, "status", str(self.log)))
        self.log.write_bytes(b"started\n")
        self.assertIn("no marker", self.answer(UNKNOWN, "status", str(self.marker)))
        self.python("pass", log=self.tmp / "other.log")
        self.answer(FINISHED, "wait", str(self.tmp / "other.log"))
        done = json.loads((self.tmp / "other.log.run.json").read_text(encoding="utf-8"))
        broken = ["", "{", "[1]", "{}", "\udcff",
                  json.dumps({**done, "exit": None}), json.dumps({**done, "end": None}),
                  json.dumps({**done, "exit": "0"}), json.dumps({**done, "exit": True}),
                  json.dumps({**done, "command": "ls"}), json.dumps({**done, "log": None}),
                  json.dumps({**done, "end": None, "exit": None, "supervisor": {"pid": -1, "started": "x"}}),
                  json.dumps({**done, "end": None, "exit": None, "child": {"pid": 1}})]
        for text in broken:
            with self.subTest(text=text[:80]):
                self.marker.write_bytes(text.encode("utf-8", errors="surrogateescape"))
                self.assertIn("\nwhy: ", self.answer(UNKNOWN, "status", str(self.log)))
        self.answer(UNKNOWN, "wait", str(self.log), "--timeout", str(LIMIT))


class StartTests(Base):
    def test_arguments_reach_the_command_as_given(self):
        args = ["a b", "c'd", 'e"f', "$HOME", "*", "--", "--log", "x;y", "", "줄\n바꿈"]
        self.python("import json, sys; print(json.dumps(sys.argv[1:]))", *args)
        self.finish()
        self.assertEqual(args, json.loads(self.log.read_text(encoding="utf-8")))
        self.assertEqual([sys.executable, "-c", "import json, sys; print(json.dumps(sys.argv[1:]))", *args],
                         self.record()["command"])

    def test_cwd_name_and_no_environment_values_in_the_marker(self):
        work = self.tmp / "work dir"
        work.mkdir()
        self.python("import os; print(os.getcwd()); print(os.environ['RUN_SECRET'])",
                    options=("--cwd", str(work), "--name", "first try"), RUN_SECRET="s3cr3t-value")
        out = self.finish()
        self.assertEqual([str(work), "s3cr3t-value"], self.log.read_text(encoding="utf-8").splitlines())
        self.assertIn("\nname: first try\n", out)
        self.assertEqual((str(work), "first try"), (self.record()["cwd"], self.record()["name"]))
        self.assertNotIn("s3cr3t-value", self.marker.read_text(encoding="utf-8"))
        self.assertEqual({"id", "name", "command", "cwd", "log", "supervisor", "child", "start", "end", "exit"},
                         set(self.record()))

    def test_an_existing_log_or_marker_is_not_overwritten(self):
        self.python("print('first')")
        self.finish()
        before = self.log.read_bytes(), self.marker.read_bytes()
        again = self.start(sys.executable, "-c", "print('second')")
        self.assertEqual(REFUSED, again.returncode)
        self.assertIn("exists", again.stderr)
        self.assertEqual(before, (self.log.read_bytes(), self.marker.read_bytes()))
        self.marker.unlink()
        self.assertEqual(REFUSED, self.start(sys.executable, "-c", "pass").returncode)
        self.assertEqual(before[0], self.log.read_bytes())
        self.assertFalse(self.marker.exists())
        self.log.unlink()
        self.marker.write_bytes(before[1])
        self.assertEqual(REFUSED, self.start(sys.executable, "-c", "pass").returncode)
        self.assertFalse(self.log.exists())

    def test_a_running_run_is_named_in_the_refusal(self):
        self.waiting()
        again = self.start(sys.executable, "-c", "pass")
        self.assertEqual(REFUSED, again.returncode)
        self.assertIn("still running", again.stderr)
        self.release()
        self.finish()

    def command_of(self, text, head):
        """The command a `<head>...` line or message end of `text` gives, as words."""
        line = next(line for line in text.splitlines() if head in line)
        return shlex.split(line.split(head, 1)[1])

    def test_the_same_start_of_a_running_run_answers_with_the_wait_command(self):
        self.waiting()
        before = self.marker.read_bytes()
        again = self.start(sys.executable, "-c", WAIT_FOR, str(self.gate))
        self.assertEqual(0, again.returncode, again.stdout + again.stderr)
        lines = again.stdout.splitlines()
        self.assertTrue(lines[0].startswith("already running"), lines[0])
        for line in (f"log: {self.log}", f"marker: {self.marker}", f"start: {self.record()['start']}",
                     "for a run after a change, give a new --log"):
            self.assertIn(line, lines)
        self.assertEqual(before, self.marker.read_bytes())
        wait = self.command_of(again.stdout, "wait: ")
        self.assertEqual([sys.executable, str(SCRIPT), "wait", str(self.marker)], wait)
        self.release()
        done = subprocess.run(wait, capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=LIMIT)
        self.assertEqual(FINISHED, done.returncode, done.stdout + done.stderr)

    def test_the_wait_command_runs_as_it_is_from_a_folder_with_a_space(self):
        log = self.tmp / "with space" / "run.log"
        self.python(WAIT_FOR, str(self.gate), log=log)
        again = self.start(sys.executable, "-c", WAIT_FOR, str(self.gate), log=log)
        self.assertEqual(0, again.returncode, again.stdout + again.stderr)
        self.release()
        done = subprocess.run(self.command_of(again.stdout, "wait: "), capture_output=True, text=True,
                              encoding="utf-8", env=self.env, timeout=LIMIT)
        self.assertEqual(FINISHED, done.returncode, done.stdout + done.stderr)

    def test_already_running_says_why_when_the_supervisor_is_gone(self):
        self.waiting()
        self.kill_and_reap("supervisor")
        again = self.start(sys.executable, "-c", WAIT_FOR, str(self.gate))
        self.assertEqual(0, again.returncode, again.stdout + again.stderr)
        self.assertIn("why: the supervisor is gone, so no exit code will be written", again.stdout.splitlines())
        self.release()
        self.answer(CUT, "wait", str(self.log), "--timeout", str(LIMIT))

    def test_another_start_of_a_running_run_is_refused_with_the_wait_command(self):
        self.waiting()
        work = self.tmp / "work"
        work.mkdir()
        for options, code in (((), "pass"), (("--cwd", str(work)), WAIT_FOR)):
            with self.subTest(options=options):
                again = self.start(sys.executable, "-c", code, str(self.gate), options=options)
                self.assertEqual(REFUSED, again.returncode, again.stdout + again.stderr)
                self.assertIn("still running", again.stderr)
                self.assertEqual([sys.executable, str(SCRIPT), "wait", str(self.marker)],
                                 self.command_of(again.stderr, "wait for it: "))
        self.release()
        self.finish()

    def test_a_start_of_a_run_that_ended_or_was_cut_names_the_status_command(self):
        status = [sys.executable, str(SCRIPT), "status", str(self.marker)]
        self.python("pass")
        self.finish()
        again = self.start(sys.executable, "-c", "pass")
        self.assertEqual(REFUSED, again.returncode, again.stdout + again.stderr)
        self.assertEqual(status, self.command_of(again.stderr, "see that run: "))
        done = self.record()
        gone = {"pid": done["supervisor"]["pid"], "started": "another time"}
        self.write_record({**done, "end": None, "exit": None, "supervisor": gone, "child": gone})
        for text in (None, "{"):  # a cut run, a marker that cannot be read
            with self.subTest(text=text):
                if text:
                    self.marker.write_text(text, encoding="utf-8")
                again = self.start(sys.executable, "-c", "pass")
                self.assertEqual(REFUSED, again.returncode, again.stdout + again.stderr)
                self.assertEqual(status, self.command_of(again.stderr, "see that run: "))

    def test_a_start_that_cannot_run_leaves_nothing_behind(self):
        plain = self.tmp / "plain"
        plain.write_bytes(b"")
        for args in (("--log", str(self.log), "--", str(self.tmp / "no such command")),
                     ("--log", str(self.log), "--", str(plain)),
                     ("--log", str(self.log), "--"), ("--log", str(self.log)),
                     ("--log", str(self.log), "--cwd", str(plain), "--", sys.executable, "-c", "pass"),
                     ("--log", str(self.marker), "--", sys.executable, "-c", "pass")):
            with self.subTest(args=args):
                proc = self.cli("start", *args)
                self.assertEqual(REFUSED, proc.returncode, proc.stdout + proc.stderr)
                self.assertRegex(proc.stderr, r"^(run_detached: |usage: run_detached\.py )")
                self.assertEqual(["plain"], sorted(p.name for p in self.tmp.iterdir()))

    def test_another_system_is_refused_with_the_reason(self):
        import run_detached
        err = io.StringIO()
        with mock.patch.object(sys, "platform", "win32"), redirect_stderr(err), redirect_stdout(io.StringIO()):
            code = run_detached.main(["start", "--log", str(self.log), "--", sys.executable, "-c", "pass"])
        self.assertEqual(REFUSED, code)
        self.assertIn("macOS and Linux", err.getvalue())
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
