"""Tests for `scripts/test_runner.py --again LOG`: run what an earlier run did not pass and what the changes since it
reach, and keep the other passes.

Every test builds a small repository in a temporary folder and runs the real runner as a process against it, so nothing
here depends on the real test suite or on this repository's history.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "test_runner.py"


def checks(rel, text):
    """A test file that passes only while the file `rel` of its root holds `text`."""
    return textwrap.dedent(f"""
        import unittest
        from pathlib import Path
        class T(unittest.TestCase):
            def test_it(self):
                self.assertIn({text!r}, Path({rel!r}).read_text(encoding="utf-8"))
    """)


def does(code):
    """A test file whose one test runs `code` (statements, one per line) and passes."""
    body = textwrap.indent(textwrap.dedent(code).strip(), " " * 8)
    return ("import os, signal, subprocess, time, unittest\nfrom pathlib import Path\n"
            "class T(unittest.TestCase):\n    def test_it(self):\n" + body + "\n")


# test_beta.py fails until beta.py says 2; test_uses_beta.py names beta.py too and passes either way.
TESTS = {
    "test_alpha.py": checks("scripts/alpha.py", "A"),
    "test_beta.py": checks("scripts/beta.py", "B = 2"),
    "test_gamma.py": checks("scripts/gamma.py", "C"),
    "test_uses_beta.py": checks("scripts/beta.py", "B"),
}
SOURCES = {"scripts/alpha.py": "A = 1\n", "scripts/beta.py": "B = 1\n", "scripts/gamma.py": "C = 1\n",
           "tests/helper.py": "H = 1\n", ".gitignore": "__pycache__/\n"}


class AgainCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo = self.tmp / "repo"
        self.marks = self.tmp / "marks"
        self.marks.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", DEVENV_USAGE_LOG="off",
                        PYTHONDONTWRITEBYTECODE="1")  # a file edited twice in a second is read anew
        self.logs = 0
        for rel, text in SOURCES.items():
            self.write(rel, text)
        for name, text in TESTS.items():
            self.write(f"tests/{name}", text)
        self.git("init", "-q")
        self.commit()

    def write(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def change(self, rel):
        with (self.repo / rel).open("a", encoding="utf-8", newline="\n") as f:
            f.write("# changed\n")

    def fix_beta(self):
        self.write("scripts/beta.py", "B = 2\n")
        return self.commit()

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               *args], env=self.env, check=True, capture_output=True, text=True,
                              encoding="utf-8").stdout

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c")
        return self.git("rev-parse", "HEAD").strip()

    def run_runner(self, *args, root=None, log=None, script=SCRIPT):
        """(the finished process, the log it was given: a new one unless `log` says)."""
        if log is None:
            self.logs += 1
            log = self.tmp / f"run{self.logs}.log"
        proc = subprocess.run([sys.executable, str(script), "--root", str(root or self.repo), "--log", str(log),
                               "--serial", *args], env=self.env, capture_output=True, text=True, encoding="utf-8",
                              timeout=120)
        return proc, log

    def first(self, *args, code=1):
        proc, log = self.run_runner(*args)
        self.assertEqual(code, proc.returncode, proc.stdout + proc.stderr)
        return log

    def again(self, previous, code=0, *args, **kwargs):
        proc, log = self.run_runner("--again", str(previous), *args, **kwargs)
        self.assertEqual(code, proc.returncode, proc.stdout + proc.stderr)
        return proc, log

    def ran(self, log):
        return sorted({line.split()[0] for line in log.read_text(encoding="utf-8").splitlines()})

    def record(self, log):
        return json.loads((Path(f"{log}.d") / "run.json").read_text(encoding="utf-8"))

    def edit_record(self, log, **fields):
        record = {**self.record(log), **fields}
        (Path(f"{log}.d") / "run.json").write_text(json.dumps(record), encoding="utf-8")

    def refused(self, previous, why, **kwargs):
        proc, log = self.run_runner("--again", str(previous), **kwargs)
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(why, proc.stderr)
        self.assertIn("nothing was run", proc.stderr)
        self.assertIn("run every file instead: ", proc.stderr)
        self.assertFalse(log.exists(), "a refused run made a log")
        self.assertEqual("", proc.stdout)
        return proc

    def kept_line(self, proc, previous, kept, passed, commit):
        self.assertIn(f"again {previous}: kept {kept} of {passed} files that passed at {commit[:12]}\n", proc.stdout)


class RecordTests(AgainCase):
    def test_every_run_writes_its_record_beside_the_log_files(self):
        head = self.git("rev-parse", "HEAD").strip()
        log = self.first()
        record = self.record(log)
        self.assertEqual(str(self.repo), record["root"])
        state = {"commit": head, "clean": True}
        self.assertEqual((state, state), (record["start"], record["end"]))
        self.assertEqual(sorted(TESTS), record["files"])
        self.assertEqual((None, {}), (record["only"], record["kept"]))
        self.assertEqual(sys.version, record["python"])
        self.assertRegex(record["runner"], r"^[0-9a-f]{64}$")
        self.assertRegex(record["log_sha256"], r"^[0-9a-f]{64}$")

    def test_a_root_without_git_records_null_and_is_refused(self):
        shutil.rmtree(self.repo / ".git")
        log = self.first()
        self.assertEqual({"commit": None, "clean": None}, self.record(log)["start"])
        self.refused(log, "no commit or no clean state")


class AgainTests(AgainCase):
    def test_after_a_fix_only_the_failed_file_and_what_the_change_reaches_run(self):
        head = self.git("rev-parse", "HEAD").strip()
        log = self.first()
        before = log.read_bytes()
        self.fix_beta()
        proc, second = self.again(log)
        self.assertEqual(["test_beta.py", "test_uses_beta.py"], self.ran(second))
        self.kept_line(proc, log, 2, 3, head)
        self.assertIn("\nfiles 2/2 rc0 2 ran 2 failed 0 timeout 0 skipped 0 log ", proc.stdout)
        self.assertEqual(2, len(proc.stdout.splitlines()), proc.stdout)
        self.assertEqual(before, log.read_bytes())
        self.assertEqual({"test_alpha.py": {"commit": head, "status": "ok"},
                          "test_gamma.py": {"commit": head, "status": "ok"}}, self.record(second)["kept"])

    def test_without_a_fix_the_failed_file_runs_again_and_fails(self):
        log = self.first()
        _, second = self.again(log, 1)
        self.assertEqual(["test_beta.py"], self.ran(second))

    def test_an_uncommitted_change_is_picked_too(self):
        log = self.first()
        self.write("scripts/beta.py", "B = 2\n")  # not committed
        _, second = self.again(log)
        self.assertEqual(["test_beta.py", "test_uses_beta.py"], self.ran(second))
        self.refused(second, "uncommitted changes")

    def test_a_new_test_file_runs(self):
        self.fix_beta()
        log = self.first(code=0)
        self.write("tests/test_new.py", checks("scripts/alpha.py", "A"))
        self.commit()
        proc, second = self.again(log)
        self.assertEqual(["test_new.py"], self.ran(second))
        self.assertIn("kept 4 of 4 files", proc.stdout)

    def test_a_deleted_test_file_is_neither_run_nor_kept(self):
        log = self.first()
        (self.repo / "tests" / "test_gamma.py").unlink()
        self.fix_beta()
        proc, second = self.again(log)
        self.assertEqual(["test_beta.py", "test_uses_beta.py"], self.ran(second))
        self.assertIn("kept 1 of 2 files", proc.stdout)
        self.assertEqual(["test_alpha.py"], sorted(self.record(second)["kept"]))

    def test_a_file_that_timed_out_runs_again(self):
        self.write("scripts/slow.py", "60")
        self.write("tests/test_slow.py", does('time.sleep(int(Path("scripts/slow.py").read_text()))'))
        self.write("scripts/beta.py", "B = 2\n")
        self.commit()
        log = self.first("--timeout", "5")
        _, second = self.again(log, 1, "--timeout", "5")
        self.assertEqual(["test_slow.py"], self.ran(second))
        self.write("scripts/slow.py", "0")
        self.commit()
        _, third = self.again(second)
        self.assertEqual(["test_slow.py"], self.ran(third))

    def test_when_the_pick_is_whole_every_file_runs(self):
        log = self.first()
        self.write("tests/helper.py", "H = 2\n")
        self.fix_beta()
        proc, second = self.again(log)
        self.assertEqual(sorted(TESTS), self.ran(second))
        self.assertIn("whole: a test helper changed: tests/helper.py\n", proc.stdout)
        self.assertIn("kept 0 of 3 files", proc.stdout)

    def test_a_chain_keeps_the_first_commit_and_runs_what_a_later_change_reaches(self):
        head = self.git("rev-parse", "HEAD").strip()
        log = self.first()
        fixed = self.fix_beta()
        _, second = self.again(log)
        self.change("scripts/gamma.py")
        self.commit()
        proc, third = self.again(second)
        self.assertEqual(["test_gamma.py"], self.ran(third))
        self.kept_line(proc, second, 3, 4, fixed)
        kept = self.record(third)["kept"]
        self.assertEqual(head, kept["test_alpha.py"]["commit"])
        self.assertEqual(fixed, kept["test_beta.py"]["commit"])
        self.change("scripts/alpha.py")
        self.commit()
        _, fourth = self.again(third)
        self.assertEqual(["test_alpha.py"], self.ran(fourth))

    def test_a_kept_file_is_picked_from_the_commit_it_passed_at(self):
        older = self.git("rev-parse", "HEAD").strip()
        self.change("scripts/alpha.py")
        self.commit()
        log = self.first()
        self.fix_beta()
        _, second = self.again(log)
        kept = self.record(second)["kept"]
        kept["test_alpha.py"]["commit"] = older  # the change of alpha.py is after it
        self.edit_record(second, kept=kept)
        _, third = self.again(second)
        self.assertEqual(["test_alpha.py"], self.ran(third))

    def test_a_list_of_the_first_run_bounds_every_later_one(self):
        only = ["test_alpha.py", "test_beta.py"]
        log = self.first("--only", *only)
        self.change("scripts/gamma.py")
        self.fix_beta()
        proc, second = self.again(log)
        self.assertEqual(["test_beta.py"], self.ran(second))
        self.assertIn("again: picked outside the list of the first run, not run: test_gamma.py test_uses_beta.py\n",
                      proc.stdout)
        self.assertIn("kept 1 of 1 files", proc.stdout)
        self.assertEqual(only, self.record(second)["only"])
        self.write("tests/helper.py", "H = 2\n")
        self.commit()
        proc, third = self.again(second)
        self.assertEqual(only, self.ran(third))
        self.assertIn("whole: ", proc.stdout)
        self.assertEqual(only, self.record(third)["only"])
        (self.repo / "tests" / "test_alpha.py").unlink()
        self.commit()
        proc, _ = self.again(third, 1)
        self.assertIn("not in tests/ now: ['test_alpha.py']", proc.stderr)

    def test_a_file_that_goes_away_during_the_run_is_a_mismatch(self):
        kept = self.repo / "tests" / "test_alpha.py"
        mark = self.marks / "delete"
        self.write("tests/test_beta.py", does(f"""
            self.assertIn("B = 2", Path("scripts/beta.py").read_text())
            if Path({str(mark)!r}).exists():
                Path({str(kept)!r}).unlink()
        """))
        self.commit()
        log = self.first()
        self.fix_beta()
        mark.write_text("")
        proc, _ = self.again(log, 1)
        self.assertIn("test_runner: names differ", proc.stderr)
        self.assertIn("test_alpha.py", proc.stderr)

    def test_an_interrupted_run_is_taken_up_where_it_stopped(self):
        mark = self.marks / "once"
        self.write("tests/test_beta.py", does(f"""
            if not Path({str(mark)!r}).exists():
                Path({str(mark)!r}).write_text("")
                os.kill(os.getppid(), signal.SIGINT)
                time.sleep(60)
        """))
        self.commit()
        log = self.first(code=130)
        self.assertEqual(["test_alpha.py"], self.ran(log))
        proc, second = self.again(log)
        self.assertEqual(["test_beta.py", "test_gamma.py", "test_uses_beta.py"], self.ran(second))
        self.assertIn("kept 1 of 1 files", proc.stdout)

    def test_a_kept_unstable_file_stays_named(self):
        mark = self.marks / "first"
        self.write("tests/test_flaky.py", does(f"""
            if not Path({str(mark)!r}).exists():
                Path({str(mark)!r}).write_text("")
                self.fail("first time")
        """))
        self.commit()
        line = "unstable test_flaky.py: failed beside other files, passed alone\n"
        log = self.tmp / "parallel.log"
        proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.repo), "--log", str(log)],
                              env=self.env, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(line, proc.stdout)
        self.fix_beta()
        proc, second = self.again(log)
        self.assertNotIn("test_flaky.py", self.ran(second))
        self.assertIn(line, proc.stdout)
        self.assertTrue(proc.stdout.rstrip("\n").endswith(" unstable 0"), proc.stdout)
        self.assertEqual("alone-ok", self.record(second)["kept"]["test_flaky.py"]["status"])
        proc, third = self.again(second, 3)
        self.assertIn(line, proc.stdout)

    def test_with_nothing_to_run_the_exit_is_3_and_no_log_is_made(self):
        head = self.fix_beta()
        log = self.first(code=0)
        proc, second = self.again(log, 3)
        self.kept_line(proc, log, 4, 4, head)
        self.assertIn("nothing was run", proc.stderr)
        self.assertFalse(second.exists())


    def test_a_run_limited_to_a_list_says_so_before_the_summary(self):
        log = self.first("--only", "test_alpha.py", "test_beta.py", "test_uses_beta.py")
        head = self.record(log)["start"]["commit"]
        self.fix_beta()
        proc, _ = self.again(log)
        lines = proc.stdout.splitlines()
        self.assertEqual([f"again {log}: kept 1 of 2 files that passed at {head[:12]}", "only 3 of 4 files"],
                         lines[:-1], proc.stdout)
        self.assertTrue(lines[-1].startswith("files 2/2 "), proc.stdout)

    def test_a_list_picked_by_changed_bounds_the_next_run(self):
        base = self.git("rev-parse", "HEAD").strip()
        self.change("scripts/beta.py")
        self.commit()
        log = self.first("--changed", base)
        self.change("scripts/gamma.py")
        self.fix_beta()
        proc, second = self.again(log)
        self.assertEqual(["test_beta.py", "test_uses_beta.py"], self.ran(second))
        self.assertIn("not run: test_gamma.py\n", proc.stdout)
        self.assertIn("\nonly 2 of 4 files\n", proc.stdout)
        self.assertEqual(["test_beta.py", "test_uses_beta.py"], self.record(second)["only"])

    def test_more_signals_while_it_stops_leave_the_record_whole(self):
        mark = self.marks / "once"
        self.write("tests/test_beta.py", does(f"""
            if not Path({str(mark)!r}).exists():
                Path({str(mark)!r}).write_text("")
                runner = os.getppid()
                signal.signal(signal.SIGTERM, lambda *_: os.kill(runner, signal.SIGTERM))  # a second one, mid-stop
                os.kill(runner, signal.SIGINT)
                time.sleep(60)
        """))
        self.commit()
        log = self.first(code=130)
        self.assertIsNotNone(self.record(log)["end"])
        _, second = self.again(log)
        self.assertEqual(["test_beta.py", "test_gamma.py", "test_uses_beta.py"], self.ran(second))


class RefusalTests(AgainCase):
    def next_command(self, proc, head):
        """The command a refusal gives after `head`, as words."""
        return shlex.split(proc.stderr.rstrip("\n").split(head, 1)[1])

    def run_words(self, words):
        return subprocess.run(words, env=self.env, capture_output=True, text=True, encoding="utf-8", timeout=120)

    def test_a_line_another_writer_adds_during_the_run_refuses_it(self):
        log = self.tmp / "shared.log"
        forged = "test_beta.py rc=0 ran=1 ok secs=0.1\n"
        over = "test_zz_writes.py rc=0 ran=1 ok secs=0.1\n"  # as long as the line the runner then writes over it
        self.write("tests/test_zz_writes.py", does(f"""
            with open({str(log)!r}, "a", encoding="utf-8") as f:
                f.write({over + forged!r})
        """))
        self.commit()
        proc, _ = self.run_runner(log=log)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(forged, log.read_text(encoding="utf-8"))
        self.refused(log, "is not the log its run.json was written for")

    def test_the_command_given_runs_as_it_is_from_a_folder_with_a_space(self):
        log = self.first()
        copy = self.tmp / "with space" / "a repo"
        shutil.copytree(self.repo, copy)
        proc, new = self.run_runner("--again", str(log), "--timeout", "90", root=copy)
        words = self.next_command(proc, "run every file instead: ")
        self.assertEqual([sys.executable, str(SCRIPT), "--root", str(copy), "--serial", "--timeout", "90.0",
                          "--log", str(new)], words)
        done = self.run_words(words)
        self.assertEqual(1, done.returncode, done.stdout + done.stderr)
        self.assertIn("files 4/4 ", done.stdout)

    def test_the_command_of_a_refusal_keeps_the_jobs_and_the_list(self):
        log = self.first("--only", "test_alpha.py", code=0)
        self.edit_record(log, python="3.0.0")
        proc = self.run_words([sys.executable, str(SCRIPT), "--root", str(self.repo), "--jobs", "3",
                               "--again", str(log)])
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual([sys.executable, str(SCRIPT), "--root", str(self.repo), "--only", "test_alpha.py",
                          "--jobs", "3"], self.next_command(proc, "run every file instead: "))

    def test_the_same_log_is_answered_with_a_new_one(self):
        self.env["TMPDIR"] = str(self.tmp)  # the new log the command names lies here
        log = self.first()
        proc, _ = self.run_runner("--again", str(log), log=log)
        words = self.next_command(proc, "To go on: ")
        self.assertEqual([sys.executable, str(SCRIPT), "--root", str(self.repo), "--again", str(log), "--serial",
                          "--log"], words[:-1])
        self.assertNotEqual(str(log), words[-1])
        self.assertFalse(Path(words[-1]).exists())
        done = self.run_words(words)
        self.assertEqual(1, done.returncode, done.stdout + done.stderr)
        self.assertEqual(["test_beta.py"], self.ran(Path(words[-1])))

    def test_a_log_line_that_is_not_in_the_form_refuses(self):
        self.write("tests/test_a b.py", checks("scripts/alpha.py", "A"))
        self.commit()
        log = self.first()
        self.refused(log, "a line of its log is not")

    def test_no_record_and_a_record_that_cannot_be_read(self):
        log = self.first()
        record = Path(f"{log}.d") / "run.json"
        for text in ("{", "[1]", "{}"):
            with self.subTest(text=text):
                record.write_text(text, encoding="utf-8")
                self.refused(log, "run.json")
        record.unlink()
        self.refused(log, "run.json")
        self.refused(self.tmp / "no.log", "run.json")

    def test_a_run_in_a_tree_with_uncommitted_changes(self):
        self.change("scripts/alpha.py")
        log = self.first()
        self.commit()
        self.refused(log, "uncommitted changes")

    def test_a_run_that_left_the_tree_changed(self):
        self.write("tests/test_leaves.py", does('Path("left.tmp").write_text("")'))
        self.commit()
        log = self.first()
        (self.repo / "left.tmp").unlink()
        self.refused(log, "uncommitted changes")

    def test_a_commit_that_moved_during_the_run(self):
        self.write("tests/test_commits.py", does("""
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit",
                            "--allow-empty", "-q", "-m", "c"], check=True)
        """))
        self.commit()
        log = self.first()
        self.refused(log, "the commit moved")

    def test_another_root(self):
        log = self.first()
        copy = self.tmp / "copy"
        shutil.copytree(self.repo, copy)
        self.refused(log, "another root", root=copy)

    def test_a_commit_that_is_not_an_ancestor_of_head(self):
        log = self.first()
        self.git("commit", "-q", "--amend", "-m", "other")
        self.refused(log, "not an ancestor of HEAD")

    def test_another_runner_or_python(self):
        other = self.tmp / "other_runner.py"
        other.write_bytes(SCRIPT.read_bytes() + b"\n# another version\n")
        proc, log = self.run_runner(script=other)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.refused(log, "another version of the runner or of Python")
        log = self.first()
        self.edit_record(log, python="3.0.0")
        self.refused(log, "another version of the runner or of Python")

    def test_a_log_another_run_wrote_over(self):
        log = self.first()
        log.write_text("test_beta.py rc=0 ran=1 ok secs=0.1\n", encoding="utf-8")
        self.refused(log, "is not the log its run.json was written for")

    def test_a_run_that_did_not_end(self):
        self.write("tests/test_kills.py", does("os.kill(os.getppid(), signal.SIGKILL)"))
        self.commit()
        proc, log = self.run_runner()
        self.assertEqual(-9, proc.returncode, proc.stdout + proc.stderr)
        self.refused(log, "did not end")

    def test_the_log_of_the_run_may_not_be_the_earlier_log(self):
        log = self.first()
        record = (Path(f"{log}.d") / "run.json").read_bytes()
        before = log.read_bytes()
        link = self.tmp / "link.log"
        os.link(log, link)
        for same in (log, link):
            with self.subTest(log=same.name):
                proc, _ = self.run_runner("--again", str(log), log=same)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("is the log of --again", proc.stderr)
                self.assertEqual((before, record), (log.read_bytes(), (Path(f"{log}.d") / "run.json").read_bytes()))

    def test_again_takes_no_other_choice_of_files(self):
        log = self.first()
        for args in (("--only", "test_alpha.py"), ("--changed", "HEAD")):
            with self.subTest(args=args):
                proc, _ = self.run_runner("--again", str(log), *args)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("cannot be used together", proc.stderr)


if __name__ == "__main__":
    unittest.main()
