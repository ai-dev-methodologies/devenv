"""Tests for scripts/test_runner.py (runs every tests/test_*.py of a root as its own process and checks the count).

Every test builds a temporary root with a `tests/` folder of small generated test files and runs the script as a
process against it, so nothing here depends on the real test suite. A generated file that must run at the same time
as another (or must not) waits on marker files in a shared folder instead of timing.
"""
import os
import re
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "test_runner.py"
SUMMARY = re.compile(r"^files (\d+)/(\d+) rc0 (\d+) ran (\d+) failed (\d+) timeout (\d+) skipped (\d+) log (.+) unstable (\d+)$")
LINE = re.compile(r"^(\S+) rc=(-?\d+) ran=(\d+) (ok|failed|timeout|skipped|alone-ok|alone-failed) secs=\d+\.\d$")

PASSING = "import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n    def test_b(self): pass\n"
FAILING = "import unittest\nclass T(unittest.TestCase):\n    def test_a(self): self.fail('boom')\n"
NO_TESTS = "import unittest\nclass Helper(unittest.TestCase):\n    pass\n"


class RunnerCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo = self.tmp / "repo"
        (self.repo / "tests").mkdir(parents=True)
        self.marks = self.tmp / "marks"
        self.marks.mkdir()
        self.log = self.tmp / "run.log"

    def add(self, name, body=PASSING):
        (self.repo / "tests" / name).write_text(body, encoding="utf-8")

    def run_runner(self, *args, timeout=60):
        return subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.repo), "--log", str(self.log), *args],
                              capture_output=True, text=True, encoding="utf-8", timeout=timeout)

    def assert_gone(self, pid, what):
        for _ in range(50):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.1)
        os.kill(pid, signal.SIGKILL)
        self.fail(f"{what} is still running")

    def log_lines(self):
        return self.log.read_text(encoding="utf-8").splitlines()

    def summary(self, proc):
        lines = proc.stdout.splitlines()
        self.assertEqual(1, len(lines), proc.stdout)
        found = SUMMARY.match(lines[0])
        self.assertIsNotNone(found, lines[0])
        return found

    def rendezvous(self, name, others, seconds=20):
        """Body of a test file that passes only when every file in `others` has started while it still runs."""
        return textwrap.dedent(f"""
            import time, unittest
            from pathlib import Path
            MARKS = Path({str(self.marks)!r})
            class T(unittest.TestCase):
                def test_meets_the_others(self):
                    (MARKS / {name!r}).write_text("up")
                    end = time.time() + {seconds}
                    while time.time() < end:
                        if all((MARKS / o).exists() for o in {others!r}):
                            return
                        time.sleep(0.05)
                    self.fail("the other files never ran at the same time")
        """)

    def spans(self, name):
        """Body of a test file that records when it ran, to prove that two files did not overlap."""
        return textwrap.dedent(f"""
            import time, unittest
            from pathlib import Path
            class T(unittest.TestCase):
                def test_span(self):
                    start = time.time()
                    time.sleep(0.6)
                    Path({str(self.marks)!r}, {name!r}).write_text(f"{{start}} {{time.time()}}")
        """)


class CountAndStatusTests(RunnerCase):
    def test_all_passing_files_give_one_log_line_each_and_the_summary(self):
        self.add("test_a.py")
        self.add("test_b.py")
        self.add("helper.py")  # not named test_*.py: not a test file
        proc = self.run_runner("--serial")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        found = self.summary(proc)
        self.assertEqual(("2", "2", "2", "4", "0", "0", "0"), found.groups()[:7])
        self.assertEqual(str(self.log), found.group(8))
        lines = self.log_lines()
        self.assertEqual(2, len(lines))
        for line in lines:
            self.assertRegex(line, LINE)
        self.assertEqual(["test_a.py", "test_b.py"], sorted(line.split()[0] for line in lines))
        self.assertIn("rc=0 ran=2 ok", lines[0])

    def test_each_file_keeps_its_full_output_beside_the_log(self):
        self.add("test_a.py")
        self.add("test_f.py", FAILING)
        proc = self.run_runner()
        self.assertEqual(1, proc.returncode)
        out = Path(str(self.log) + ".d")
        self.assertTrue((out / "test_a.py.txt").is_file())
        failed = (out / "test_f.py.txt").read_text(encoding="utf-8")
        self.assertIn("boom", failed)
        self.assertIn("FAILED", failed)

    def test_a_failing_file_is_counted_and_makes_the_exit_nonzero(self):
        self.add("test_a.py")
        self.add("test_f.py", FAILING)
        proc = self.run_runner()
        self.assertEqual(1, proc.returncode)
        found = self.summary(proc)
        self.assertEqual(("2", "2", "1", "3", "1", "0"), found.groups()[:6])
        by_name = {line.split()[0]: line for line in self.log_lines() if " alone-" not in line}
        self.assertRegex(by_name["test_f.py"], r"rc=1 ran=1 failed ")
        self.assertRegex(by_name["test_a.py"], r"rc=0 ran=2 ok ")

    def test_a_file_that_runs_no_test_is_not_a_pass(self):
        self.add("test_none.py", NO_TESTS)
        proc = self.run_runner()
        self.assertNotEqual(0, proc.returncode)
        self.assertRegex(self.log_lines()[0], r"ran=0 failed ")
        self.assertEqual("1", self.summary(proc).group(5))

    def test_a_file_that_cannot_be_imported_is_a_failure(self):
        self.add("test_broken.py", "import no_such_module_anywhere\n")
        proc = self.run_runner()
        self.assertEqual(1, proc.returncode)
        self.assertRegex(self.log_lines()[0], r"test_broken.py rc=1 ran=1 failed ")

    def test_a_file_that_exits_zero_without_a_ran_line_is_a_failure(self):
        self.add("test_quiet.py", "import os\nos._exit(0)\n")
        proc = self.run_runner()
        self.assertEqual(1, proc.returncode)
        self.assertRegex(self.log_lines()[0], r"test_quiet.py rc=0 ran=0 failed ")

    def test_a_file_that_runs_longer_than_the_limit_is_a_timeout_and_its_children_die(self):
        pidfile = self.marks / "child.pid"
        body = textwrap.dedent(f"""
            import subprocess, sys, time, unittest
            from pathlib import Path
            class T(unittest.TestCase):
                def test_hangs(self):
                    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
                    Path({str(pidfile)!r}).write_text(str(child.pid))
                    time.sleep(120)
        """)
        self.add("test_hang.py", body)
        self.add("test_a.py")
        started = time.time()
        proc = self.run_runner("--timeout", "3")
        self.assertLess(time.time() - started, 40)
        self.assertEqual(1, proc.returncode)
        self.assertEqual(("2", "2", "1", "2", "0", "1"), self.summary(proc).groups()[:6])
        by_name = {line.split()[0]: line for line in self.log_lines()}
        self.assertRegex(by_name["test_hang.py"], r"ran=0 timeout secs=3\.\d$")
        self.assert_gone(int(pidfile.read_text()), "the grandchild of a timed-out file")

    def test_a_file_added_while_the_run_is_going_is_a_count_mismatch(self):
        late = self.repo / "tests" / "test_late.py"
        self.add("test_adds_one.py", textwrap.dedent(f"""
            import unittest
            from pathlib import Path
            class T(unittest.TestCase):
                def test_adds(self):
                    Path({str(late)!r}).write_text({PASSING!r})
        """))
        proc = self.run_runner("--serial")
        self.assertNotEqual(0, proc.returncode)
        self.assertEqual(("1", "2"), self.summary(proc).groups()[:2])
        self.assertIn("rc0 1", proc.stdout)

    def test_a_log_line_missing_from_the_log_file_is_a_count_mismatch(self):
        # The runner counts the lines it reads back from the log, not the files it believes it ran.
        self.add("test_a.py")
        self.add("test_b.py", textwrap.dedent(f"""
            import unittest
            from pathlib import Path
            class T(unittest.TestCase):
                def test_cuts_the_log(self):
                    log = Path({str(self.log)!r})
                    log.write_text("")
        """))
        proc = self.run_runner("--serial")
        self.assertNotEqual(0, proc.returncode)
        found = self.summary(proc)
        self.assertNotEqual(found.group(1), found.group(2))

    def test_a_file_swapped_for_another_while_the_run_is_going_is_a_mismatch_with_equal_counts(self):
        # test_z_swap.py runs last: it deletes test_a.py (already run) and adds test_late.py, so the counts stay
        # 2 and 2 while the names differ.
        self.add("test_a.py")
        self.add("test_z_swap.py", textwrap.dedent(f"""
            import unittest
            from pathlib import Path
            class T(unittest.TestCase):
                def test_swaps(self):
                    tests = Path({str(self.repo / "tests")!r})
                    (tests / "test_a.py").unlink()
                    (tests / "test_late.py").write_text({PASSING!r})
        """))
        proc = self.run_runner("--serial")
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(("2", "2"), self.summary(proc).groups()[:2])
        self.assertIn("test_a.py", proc.stderr)
        self.assertIn("test_late.py", proc.stderr)

    def test_a_file_whose_every_test_is_skipped_is_counted_apart_and_is_not_a_failure(self):
        skipping = ("import unittest\nclass T(unittest.TestCase):\n"
                    "    @unittest.skip('no tool')\n    def test_a(self): pass\n"
                    "    @unittest.skip('no tool')\n    def test_b(self): pass\n")
        partly = ("import unittest\nclass T(unittest.TestCase):\n"
                  "    @unittest.skip('no tool')\n    def test_a(self): pass\n    def test_b(self): pass\n")
        self.add("test_all_skipped.py", skipping)
        self.add("test_partly.py", partly)
        self.add("test_plain.py")
        proc = self.run_runner()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        found = self.summary(proc)
        self.assertEqual(("3", "3", "3", "6", "0", "0", "1"), found.groups()[:7])
        by_name = {line.split()[0]: line for line in self.log_lines()}
        self.assertRegex(by_name["test_all_skipped.py"], r"rc=0 ran=2 skipped ")
        self.assertRegex(by_name["test_partly.py"], r"rc=0 ran=2 ok ")
        self.assertRegex(by_name["test_plain.py"], r"rc=0 ran=2 ok ")

    def test_test_files_in_sub_folders_of_tests_are_warned_about_once_and_not_run(self):
        self.add("test_a.py")
        sub = self.repo / "tests" / "pkg"
        sub.mkdir()
        (sub / "test_inner.py").write_text(FAILING, encoding="utf-8")
        (sub / "test_inner2.py").write_text(FAILING, encoding="utf-8")
        proc = self.run_runner()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual("1", self.summary(proc).group(2))
        self.assertEqual(1, proc.stderr.count("sub-folder"), proc.stderr)
        self.assertIn("pkg/test_inner.py", proc.stderr)
        self.assertIn("pkg/test_inner2.py", proc.stderr)

    def test_no_sub_folder_warning_without_such_files(self):
        self.add("test_a.py")
        (self.repo / "tests" / "fixtures").mkdir()
        (self.repo / "tests" / "fixtures" / "data.json").write_text("{}", encoding="utf-8")
        proc = self.run_runner()
        self.assertEqual("", proc.stderr)

    def test_the_same_log_path_twice_does_not_mix_the_runs(self):
        self.add("test_a.py")
        self.add("test_b.py")
        first = self.run_runner()
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)
        stale = Path(str(self.log) + ".d") / "test_gone.py.txt"
        stale.write_text("from an earlier run", encoding="utf-8")
        second = self.run_runner()
        self.assertEqual(0, second.returncode, second.stdout + second.stderr)
        self.assertEqual(("2", "2", "2", "4", "0", "0", "0"), self.summary(second).groups()[:7])
        self.assertEqual(2, len(self.log_lines()))
        self.assertFalse(stale.exists())
        self.assertEqual(["test_a.py.txt", "test_b.py.txt"], sorted(p.name for p in Path(str(self.log) + ".d").glob("*.txt")))

    def test_a_grandchild_left_running_by_a_file_that_ended_normally_is_killed(self):
        pidfile = self.marks / "left.pid"
        self.add("test_leaves.py", textwrap.dedent(f"""
            import subprocess, sys, unittest
            from pathlib import Path
            class T(unittest.TestCase):
                def test_leaves_a_process(self):
                    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
                    Path({str(pidfile)!r}).write_text(str(child.pid))
        """))
        proc = self.run_runner()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assert_gone(int(pidfile.read_text()), "the grandchild of a file that ended normally")

    def test_a_grandchild_that_ignores_sigterm_is_killed_after_a_short_wait(self):
        pidfile, ready = self.marks / "stubborn.pid", self.marks / "stubborn.ready"
        self.add("test_stubborn.py", textwrap.dedent(f"""
            import subprocess, sys, time, unittest
            from pathlib import Path
            CODE = ("import signal, time; from pathlib import Path; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                    "Path({str(ready)!r}).write_text('up'); time.sleep(120)")
            class T(unittest.TestCase):
                def test_leaves_a_stubborn_process(self):
                    child = subprocess.Popen([sys.executable, "-c", CODE])
                    Path({str(pidfile)!r}).write_text(str(child.pid))
                    end = time.time() + 20
                    while not Path({str(ready)!r}).exists() and time.time() < end:
                        time.sleep(0.05)
                    self.assertTrue(Path({str(ready)!r}).exists())
        """))
        proc = self.run_runner()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assert_gone(int(pidfile.read_text()), "the SIGTERM-ignoring grandchild")


class UsageTests(RunnerCase):
    def test_no_test_files_is_exit_2(self):
        proc = self.run_runner()
        self.assertEqual(2, proc.returncode)
        self.assertEqual("", proc.stdout)
        self.assertIn("no tests/test_*.py", proc.stderr)

    def test_a_root_that_is_not_a_folder_is_exit_2(self):
        proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.tmp / "missing")],
                              capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(2, proc.returncode)
        self.assertIn("not a folder", proc.stderr)

    def test_bad_jobs_and_timeout_values_are_usage_errors(self):
        self.add("test_a.py")
        for args in (("--jobs", "0"), ("--jobs", "x"), ("--timeout", "0"), ("--timeout", "-1"),
                     ("--serial", "--jobs", "2")):
            with self.subTest(args=args):
                proc = self.run_runner(*args)
                self.assertEqual(2, proc.returncode, proc.stderr)
                self.assertEqual("", proc.stdout)

    def test_the_default_limit_per_file_is_1800_seconds_and_timeout_overrides_it(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("test_runner_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(1800.0, module.DEFAULT_TIMEOUT)
        self.assertEqual(1800.0, module.parse_args(["--root", str(self.repo)]).timeout)
        self.assertEqual(3.0, module.parse_args(["--root", str(self.repo), "--timeout", "3"]).timeout)

    def test_the_default_log_is_outside_the_root(self):
        self.add("test_a.py")
        proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.repo)],
                              capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        log = Path(self.summary(proc).group(8))
        self.addCleanup(lambda: [p.unlink() for p in Path(str(log) + ".d").glob("*")] or Path(str(log) + ".d").rmdir()
                        or log.unlink())
        self.assertTrue(log.is_file())
        self.assertNotIn(str(self.repo), str(log))
        self.assertEqual([], [p.name for p in self.repo.iterdir() if p.name != "tests"])


class ParallelTests(RunnerCase):
    def test_default_runs_files_at_the_same_time(self):
        self.add("test_a.py", self.rendezvous("a", ["b"]))
        self.add("test_b.py", self.rendezvous("b", ["a"]))
        proc = self.run_runner("--jobs", "2")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual("0", self.summary(proc).group(9))

    def test_serial_runs_one_file_at_a_time(self):
        self.add("test_a.py", self.spans("a"))
        self.add("test_b.py", self.spans("b"))
        proc = self.run_runner("--serial")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        (a0, a1), (b0, b1) = ([float(x) for x in (self.marks / n).read_text().split()] for n in ("a", "b"))
        self.assertTrue(a1 <= b0 or b1 <= a0, (a0, a1, b0, b1))

    def test_jobs_one_is_the_same_as_serial(self):
        self.add("test_a.py", self.spans("a"))
        self.add("test_b.py", self.spans("b"))
        proc = self.run_runner("--jobs", "1")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        (a0, a1), (b0, b1) = ([float(x) for x in (self.marks / n).read_text().split()] for n in ("a", "b"))
        self.assertTrue(a1 <= b0 or b1 <= a0, (a0, a1, b0, b1))

    def test_the_default_is_two_files_at_a_time(self):
        for name, others in (("a", ["b", "c"]), ("b", ["a", "c"]), ("c", ["a", "b"])):
            self.add(f"test_{name}.py", self.rendezvous(name, others, seconds=3))
        proc = self.run_runner()
        # three files each wait for the other two: the first two run together and cannot meet the third, which
        # only starts when one of them has ended; alone they then find the marks and pass
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(2, sum(" failed " in line for line in self.log_lines()), self.log_lines())
        self.assertEqual(2, sum(" alone-ok " in line for line in self.log_lines()), self.log_lines())

    def test_two_files_meet_by_default(self):
        self.add("test_a.py", self.rendezvous("a", ["b"]))
        self.add("test_b.py", self.rendezvous("b", ["a"]))
        proc = self.run_runner()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual("0", self.summary(proc).group(9))

    def test_jobs_above_the_default_are_allowed(self):
        for name, others in (("a", ["b", "c"]), ("b", ["a", "c"]), ("c", ["a", "b"])):
            self.add(f"test_{name}.py", self.rendezvous(name, others))
        proc = self.run_runner("--jobs", "3")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual("0", self.summary(proc).group(9))


class AloneTests(RunnerCase):
    """A file that failed beside other files runs once more, alone. What a generated file does depends on how many
    times it has been started (a count kept in a file), so no load or timing decides which run fails."""

    PASS = "def test_a(self): pass"
    FAIL = "def test_a(self): self.assertLess(7.5, 5)"
    HANG = "def test_a(self): time.sleep(120)"
    SKIP = "@unittest.skip('later')\n"  # joined at run time: written out before the next line it reads as an address

    def by_run(self, name, first, later, also=""):
        """A test file whose test class holds the methods `first` in its first start and `later` in every other;
        `also` is module code of every start."""
        head = textwrap.dedent(f"""
            import time, unittest
            from pathlib import Path
            COUNT = Path({str(self.marks)!r}, {name!r})
            N = int(COUNT.read_text()) + 1 if COUNT.exists() else 1
            COUNT.write_text(str(N))
        """)
        body = "class T(unittest.TestCase):\n" + "{}"
        return (head + "if N == 1:\n" + textwrap.indent(body.format(textwrap.indent(first, "    ")), "    ")
                + "\nelse:\n" + textwrap.indent(body.format(textwrap.indent(later, "    ")), "    ") + "\n" + also)

    def once(self, name):
        self.add(name, self.by_run(name, self.FAIL, self.PASS))

    def starts(self, name):
        return int((self.marks / name).read_text())

    def lines_of(self, name):
        return [line.rsplit(" ", 1)[0] for line in self.log_lines() if line.split()[0] == name]  # without secs=

    def last(self, proc):
        found = SUMMARY.match(proc.stdout.splitlines()[-1])
        self.assertIsNotNone(found, proc.stdout + proc.stderr)
        return dict(zip(("logged", "found", "rc0", "ran", "failed", "timeout", "skipped", "log", "unstable"),
                        found.groups()))

    def unstable_lines(self, proc):
        return [line for line in proc.stdout.splitlines() if line.startswith("unstable ")]

    def assert_stays_failed(self, proc, name):
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(("1", "0"), (self.last(proc)["failed"], self.last(proc)["unstable"]))
        self.assertEqual([], self.unstable_lines(proc))
        self.assertEqual(2, self.starts(name))
        self.assertIn(" alone-failed", self.lines_of(name)[-1])

    def test_a_file_that_fails_only_beside_another_is_unstable_and_the_run_passes(self):
        self.add("test_a.py")
        self.once("test_once.py")
        proc = self.run_runner()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(["unstable test_once.py: failed beside other files, passed alone"],
                         proc.stdout.splitlines()[:-1])
        found = self.last(proc)
        self.assertEqual(("2", "2", "2", "3", "0", "0", "0", "1"), tuple(found[k] for k in (
            "logged", "found", "rc0", "ran", "failed", "timeout", "skipped", "unstable")))
        self.assertEqual(2, self.starts("test_once.py"))
        self.assertEqual(["test_once.py rc=1 ran=1 failed", "test_once.py rc=0 ran=1 alone-ok"],
                         self.lines_of("test_once.py"))
        for line in self.log_lines():
            self.assertRegex(line, LINE)
        out = Path(str(self.log) + ".d")
        self.assertIn("7.5 not less than 5", (out / "test_once.py.txt").read_text(encoding="utf-8"))
        self.assertRegex((out / "test_once.py.alone.txt").read_text(encoding="utf-8"), r"(?m)^OK$")

    def test_a_log_with_alone_lines_can_be_used_again(self):
        self.add("test_a.py")
        self.once("test_once.py")
        self.assertEqual(0, self.run_runner().returncode)
        second = self.run_runner()
        self.assertEqual(0, second.returncode, second.stdout + second.stderr)
        self.assertEqual(2, len(self.log_lines()))
        self.assertFalse((Path(str(self.log) + ".d") / "test_once.py.alone.txt").exists())

    def test_a_file_that_also_fails_alone_stays_a_failure(self):
        self.add("test_a.py")
        self.add("test_bad.py", self.by_run("test_bad.py", self.FAIL, self.FAIL))
        proc = self.run_runner()
        self.assert_stays_failed(proc, "test_bad.py")
        self.assertEqual("1", self.last(proc)["rc0"])
        self.assertEqual(["test_bad.py rc=1 ran=1 failed", "test_bad.py rc=1 ran=1 alone-failed"],
                         self.lines_of("test_bad.py"))

    def test_one_real_failure_and_one_unstable_file_are_told_apart(self):
        self.add("test_bad.py", self.by_run("test_bad.py", self.FAIL, self.FAIL))
        self.once("test_once.py")
        proc = self.run_runner()
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(("1", "1"), (self.last(proc)["failed"], self.last(proc)["unstable"]))
        self.assertEqual(["unstable test_once.py: failed beside other files, passed alone"], self.unstable_lines(proc))

    def test_three_failed_files_are_each_run_again(self):
        self.add("test_a.py")
        names = [f"test_once{i}.py" for i in (1, 2, 3)]
        for name in names:
            self.once(name)
        proc = self.run_runner()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(("0", "3"), (self.last(proc)["failed"], self.last(proc)["unstable"]))
        self.assertEqual([2, 2, 2], [self.starts(n) for n in names])
        self.assertEqual(3, len(self.unstable_lines(proc)))

    def test_four_failed_files_are_not_run_again(self):
        self.add("test_a.py")
        names = [f"test_once{i}.py" for i in (1, 2, 3, 4)]
        for name in names:
            self.once(name)
        proc = self.run_runner()
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(("4", "0"), (self.last(proc)["failed"], self.last(proc)["unstable"]))
        self.assertEqual([1, 1, 1, 1], [self.starts(n) for n in names])
        self.assertEqual(5, len(self.log_lines()))

    def test_one_file_at_a_time_runs_nothing_again(self):
        self.add("test_a.py")
        for args in (("--serial",), ("--jobs", "1"), ("--only", "test_once.py")):
            with self.subTest(args=args):
                (self.marks / "test_once.py").unlink(missing_ok=True)
                self.once("test_once.py")
                proc = self.run_runner(*args)
                self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
                self.assertEqual(("1", "0"), (self.last(proc)["failed"], self.last(proc)["unstable"]))
                self.assertEqual(1, self.starts("test_once.py"))
                self.assertEqual(["test_once.py rc=1 ran=1 failed"], self.lines_of("test_once.py"))

    def test_a_file_whose_every_test_is_skipped_alone_stays_a_failure(self):
        self.add("test_a.py")
        self.add("test_skips.py", self.by_run(
            "test_skips.py", self.FAIL + "\ndef test_b(self): pass",
            self.SKIP + "def test_a(self): pass\n" + self.SKIP + "def test_b(self): pass"))
        self.assert_stays_failed(self.run_runner(), "test_skips.py")

    def test_a_file_that_only_skips_alone_stays_a_failure_even_with_the_same_counts(self):
        # as many tests ran and as many were skipped as beside the others, so only `ok` itself keeps the skip out
        self.add("test_a.py")
        self.add("test_teardown.py", self.by_run(
            "test_teardown.py",
            "@classmethod\ndef tearDownClass(cls): raise RuntimeError('first')\n" + self.SKIP + "def test_a(self): pass",
            self.SKIP + "def test_a(self): pass"))
        self.assert_stays_failed(self.run_runner(), "test_teardown.py")

    # first starts whose count of tests falls short of what the file holds
    BROKEN = {"signal": "def test_a(self): __import__('os').kill(__import__('os').getpid(), 9)",
              "setup": "@classmethod\ndef setUpClass(cls): raise RuntimeError('first')\ndef test_a(self): pass",
              "import": "raise ImportError('first')"}

    def add_broken(self, later):
        other = "class Other(unittest.TestCase):\n    def test_z(self): pass\n"
        self.add("test_a.py")
        for way, first in self.BROKEN.items():
            self.add(f"test_{way}.py", self.by_run(f"test_{way}.py", first, later, also=other))

    def test_a_skip_that_only_the_run_alone_has_is_a_failure_when_the_count_beside_fell_short(self):
        self.add_broken(self.SKIP + "def test_a(self): pass")
        proc = self.run_runner()
        self.assertEqual([], self.unstable_lines(proc))
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(("3", "0"), (self.last(proc)["failed"], self.last(proc)["unstable"]))
        for way in self.BROKEN:
            self.assertIn(" alone-failed", self.lines_of(f"test_{way}.py")[-1])

    def test_a_file_that_passes_whole_alone_is_unstable_however_its_count_beside_fell_short(self):
        self.add_broken(self.PASS)
        proc = self.run_runner()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(("0", "3"), (self.last(proc)["failed"], self.last(proc)["unstable"]))

    def test_a_file_that_runs_fewer_tests_alone_stays_a_failure(self):
        self.add("test_a.py")
        self.add("test_fewer.py", self.by_run(
            "test_fewer.py", self.FAIL + "\ndef test_b(self): pass\ndef test_c(self): pass", self.PASS))
        self.assert_stays_failed(self.run_runner(), "test_fewer.py")

    def test_a_test_skipped_alone_is_not_one_that_ran(self):
        # the same `Ran 2`, but the test that failed did not run; the skip line its message quotes is not the result
        self.add("test_a.py")
        self.add("test_dodges.py", self.by_run(
            "test_dodges.py",
            "def test_a(self): self.fail('quoted:\\nOK (skipped=1)\\n')\ndef test_b(self): pass",
            self.SKIP + "def test_a(self): pass\ndef test_b(self): pass"))
        self.assert_stays_failed(self.run_runner(), "test_dodges.py")

    def test_a_timed_out_file_is_not_run_again_and_a_failed_one_beside_it_is(self):
        self.add("test_a.py")
        self.add("test_slow.py", self.by_run("test_slow.py", self.HANG, self.PASS))
        self.once("test_once.py")
        proc = self.run_runner("--timeout", "10")
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        found = self.last(proc)
        self.assertEqual(("0", "1", "1"), (found["failed"], found["timeout"], found["unstable"]))
        self.assertEqual((1, 2), (self.starts("test_slow.py"), self.starts("test_once.py")))

    def test_a_file_that_times_out_alone_stays_a_failure(self):
        self.add("test_a.py")
        self.add("test_hangs.py", self.by_run("test_hangs.py", self.FAIL, self.HANG))
        proc = self.run_runner("--timeout", "10")
        self.assert_stays_failed(proc, "test_hangs.py")
        self.assertEqual("0", self.last(proc)["timeout"])  # counted as the failure it was, not twice
        self.assertIn(" ran=0 alone-failed", self.lines_of("test_hangs.py")[-1])

    def test_the_files_run_again_one_at_a_time_after_every_other_file_has_ended(self):
        def span(name):
            return ("def test_a(self):\n    start = time.time()\n    time.sleep(0.6)\n"
                    f"    Path({str(self.marks)!r}, {name!r}).write_text(f'{{start}} {{time.time()}}')")

        self.add("test_a_slow.py", self.by_run("test_a_slow.py", "def test_a(self):\n    time.sleep(3)\n    "
                                               f"Path({str(self.marks)!r}, 'slow').write_text(str(time.time()))",
                                               self.PASS))
        for name in ("b", "c"):
            self.add(f"test_{name}.py", self.by_run(f"test_{name}.py", self.FAIL, span(name)))
        proc = self.run_runner()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        slow = float((self.marks / "slow").read_text())
        (b0, b1), (c0, c1) = ([float(x) for x in (self.marks / n).read_text().split()] for n in ("b", "c"))
        self.assertTrue(b1 <= c0 or c1 <= b0, (b0, b1, c0, c1))
        self.assertLessEqual(slow, min(b0, c0))

    def test_a_signal_while_a_file_runs_again_stops_it(self):
        pidfile = self.marks / "again.pid"
        self.add("test_a.py")
        self.add("test_hang.py", self.by_run(
            "test_hang.py", self.FAIL,
            f"def test_a(self):\n    import os\n    Path({str(pidfile)!r}).write_text(str(os.getpid()))\n"
            "    time.sleep(120)"))
        proc = subprocess.Popen([sys.executable, str(SCRIPT), "--root", str(self.repo), "--log", str(self.log)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            for _ in range(200):
                if pidfile.exists() and pidfile.read_text():
                    break
                time.sleep(0.1)
            else:
                self.fail("the failed file never ran again")
            proc.send_signal(signal.SIGTERM)
            out, err = proc.communicate(timeout=30)
        finally:
            if proc.poll() is None:
                proc.kill()
        self.assertEqual(130, proc.returncode, err)
        self.assertEqual("", out)
        self.assert_gone(int(pidfile.read_text()), "the file running again")
        self.assertEqual(["test_hang.py rc=1 ran=1 failed"], self.lines_of("test_hang.py"))


class NiceTests(RunnerCase):
    def test_files_run_10_steps_lower_than_the_runner_whatever_the_runner_itself_runs_at(self):
        # The runner is a child of this test, so it starts at this process's niceness; a file must be 10 above it
        # (the system's upper limit, 19 or 20, ends the climb), which a runner that does not call `nice` fails even
        # when the whole suite runs under `nice`.
        base = os.getpriority(os.PRIO_PROCESS, 0)
        self.add("test_nice.py", "import os, unittest\nclass T(unittest.TestCase):\n"
                                 f"    def test_nice(self): self.assertGreaterEqual("
                                 f"os.getpriority(os.PRIO_PROCESS, 0), {min(base + 10, 19)})\n")
        proc = self.run_runner("--serial")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)


class InterruptTests(RunnerCase):
    def interrupted_by(self, sig):
        pidfile = self.marks / f"hang-{sig.name}.pid"
        log = self.tmp / f"run-{sig.name}.log"
        self.add("test_a.py")
        self.add("test_hang.py", textwrap.dedent(f"""
            import os, time, unittest
            from pathlib import Path
            class T(unittest.TestCase):
                def test_hangs(self):
                    Path({str(pidfile)!r}).write_text(str(os.getpid()))
                    time.sleep(120)
        """))
        # Started the way a background job of a shell is: with these signals ignored, which the runner must undo.
        proc = subprocess.Popen(["sh", "-c", 'trap "" INT HUP TERM; exec "$0" "$@"', sys.executable, str(SCRIPT),
                                 "--root", str(self.repo), "--log", str(log), "--jobs", "2"],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            for _ in range(200):
                if pidfile.exists() and log.exists() and "test_a.py" in log.read_text(encoding="utf-8"):
                    break
                time.sleep(0.1)
            else:
                self.fail("the hanging file never started")
            proc.send_signal(sig)
            out, err = proc.communicate(timeout=30)
        finally:
            if proc.poll() is None:
                proc.kill()
        self.assertEqual(130, proc.returncode, err)
        self.assertEqual("", out)
        self.assertIn("interrupted", err)
        self.assertIn("test_a.py", log.read_text(encoding="utf-8"))
        self.assert_gone(int(pidfile.read_text()), "the running file")

    def test_sigint_kills_the_running_files_and_leaves_the_log_written_so_far(self):
        self.interrupted_by(signal.SIGINT)

    def test_sigterm_does_the_same(self):
        self.interrupted_by(signal.SIGTERM)

    def test_sighup_does_the_same(self):
        self.interrupted_by(signal.SIGHUP)


class OnlyTests(RunnerCase):
    def marking(self, name):
        """Body of a test file that leaves a marker file named `name` in the shared folder when it runs."""
        return (f"import unittest\nfrom pathlib import Path\nclass T(unittest.TestCase):\n"
                f"    def test_marks(self): Path({str(self.marks)!r}, {name!r}).write_text('ran')\n")

    def ran_marks(self):
        return sorted(p.name for p in self.marks.iterdir())

    def three_files(self):
        for name in ("test_a.py", "test_b.py", "test_c.py"):
            self.add(name, self.marking(name))

    def test_only_runs_just_the_named_files(self):
        self.three_files()
        proc = self.run_runner("--serial", "--only", "test_a.py", "test_c.py")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(["test_a.py", "test_c.py"], self.ran_marks())
        self.assertEqual(["test_a.py", "test_c.py"], sorted(line.split()[0] for line in self.log_lines()))

    def test_only_keeps_the_summary_line_and_says_it_is_a_chosen_run(self):
        self.three_files()
        proc = self.run_runner("--only", "test_b.py")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual(["only 1 of 3 files"], lines[:-1])
        found = SUMMARY.match(lines[-1])
        self.assertIsNotNone(found, lines[-1])
        # the check for a missing file is made against the chosen set: 1 log line of 1 file
        self.assertEqual(("1", "1", "1", "1", "0", "0", "0"), found.groups()[:7])

    def test_a_name_that_is_not_in_tests_is_exit_2_and_nothing_runs(self):
        self.three_files()
        proc = self.run_runner("--only", "test_a.py", "test_nope.py", "test_gone.py")
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual("", proc.stdout)
        self.assertIn("test_nope.py", proc.stderr)
        self.assertIn("test_gone.py", proc.stderr)
        self.assertEqual([], self.ran_marks())
        self.assertFalse(self.log.exists())

    def test_a_path_or_a_sub_folder_name_is_not_a_name_in_tests(self):
        self.three_files()
        (self.repo / "tests" / "sub").mkdir()
        (self.repo / "tests" / "sub" / "test_deep.py").write_text(self.marking("test_deep.py"), encoding="utf-8")
        for bad in ("tests/test_a.py", "../tests/test_a.py", "sub/test_deep.py", "test_a"):
            with self.subTest(name=bad):
                proc = self.run_runner("--only", bad)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn(bad, proc.stderr)
                self.assertEqual([], self.ran_marks())

    def test_without_only_every_file_runs_and_the_output_is_unchanged(self):
        self.three_files()
        proc = self.run_runner("--serial")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(["test_a.py", "test_b.py", "test_c.py"], self.ran_marks())
        found = self.summary(proc)  # exactly one stdout line, in the old format
        self.assertEqual(("3", "3", "3", "3", "0", "0", "0"), found.groups()[:7])
        self.assertNotIn("only", proc.stdout)

    def test_only_given_twice_runs_the_files_of_both(self):
        self.three_files()
        proc = self.run_runner("--serial", "--only", "test_a.py", "--only", "test_b.py")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(["test_a.py", "test_b.py"], self.ran_marks())
        self.assertEqual("only 2 of 3 files", proc.stdout.splitlines()[0])

    def test_a_name_given_twice_runs_once(self):
        self.three_files()
        proc = self.run_runner("--only", "test_a.py", "test_a.py", "test_b.py", "test_a.py")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(["test_a.py", "test_b.py"], sorted(line.split()[0] for line in self.log_lines()))
        self.assertEqual("only 2 of 3 files", proc.stdout.splitlines()[0])
        found = SUMMARY.match(proc.stdout.splitlines()[-1])
        self.assertEqual(("2", "2", "2"), found.groups()[:3])

    def test_a_failing_chosen_file_is_exit_1_and_an_unchosen_failing_file_is_not_run(self):
        self.add("test_ok.py")
        self.add("test_bad.py", FAILING)
        self.add("test_other_bad.py", FAILING)
        proc = self.run_runner("--only", "test_ok.py", "test_bad.py")
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        found = SUMMARY.match(proc.stdout.splitlines()[-1])
        self.assertEqual(("2", "2", "1", "3", "1", "0", "0"), found.groups()[:7])
        self.assertEqual(["test_bad.py", "test_bad.py", "test_ok.py"],  # test_bad.py ran once more, alone
                         sorted(line.split()[0] for line in self.log_lines()))

    def test_a_chosen_file_removed_while_the_run_is_going_is_a_count_mismatch(self):
        self.add("test_a.py", textwrap.dedent(f"""
            import unittest
            from pathlib import Path
            class T(unittest.TestCase):
                def test_removes(self):
                    Path({str(self.repo / "tests" / "test_a.py")!r}).unlink()
        """))
        self.add("test_b.py")
        proc = self.run_runner("--only", "test_a.py")
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("names differ", proc.stderr)


if __name__ == "__main__":
    unittest.main()
