"""Tests for the C1 row of `dispatch_check.py plan` (plantests): besides the test files the write list gives and the
`tests/test_<stem>.py` of a code path, C1 runs every `tests/test_*.py` of the tree whose text names a file of the
write list that is not a test file (its name with its suffix, and the stem of a `.py` path, as a whole word), the tests
that read the whole scripts folder (`test_crossplatform.py`, `test_docs.py`, `test_baseline.py`, each only when the
tree holds it) when a code path lies under a `scripts` folder, and `test_docs.py` (when held) for a `.md` path. When
the files C1 would name are more than half of the tree's test files, C1 runs them all, with no `--only`.

Every case builds a git repository in a temporary folder with an ignored improve layer, an `engine` area and a linked
worktree `../wt` on branch `fix/demo`, writes its test files into the worktree and runs `plan --dry-run`, which prints
the template it checked and writes nothing. This module imports no other test module.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "dispatch_check.py"
LAYER = "## paths\nrecords_root: .improve\n"
FILLER = "# filler\n"
ROW = "- C1 · run: `uv run --no-project --directory ../wt python scripts/test_runner.py --root . {rest}` → exit 0"
HOLDER = "- C1 · run: `uv run --no-project --directory ../wt python <<test-command>>` → exit 0"


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.top = self.tmp / "proj"
        (self.top / "scripts").mkdir(parents=True)
        git(self.top, "init", "-q")
        git(self.top, "config", "user.email", "t@example.invalid")
        git(self.top, "config", "user.name", "t")
        (self.top / ".gitignore").write_text("/.improve/\n/.claude/devenv.local.md\n", encoding="utf-8")
        (self.top / ".claude").mkdir()
        (self.top / ".claude" / "devenv.local.md").write_text(LAYER, encoding="utf-8")
        (self.top / "scripts" / "foo.py").write_text("# base\n", encoding="utf-8")
        git(self.top, "add", ".")
        git(self.top, "commit", "-q", "-m", "base")
        self.area = self.top / ".improve" / "engine"
        self.area.mkdir(parents=True)
        (self.area / "_registry.md").write_text("# registry\n\n| report | status | summary |\n|---|---|---|\n",
                                                encoding="utf-8")
        self.wt = self.tmp / "wt"
        git(self.top, "worktree", "add", "-q", str(self.wt), "-b", "fix/demo")

    def tree(self, tests, runner=True, fillers=0):
        """The worktree's runner and its test files: `tests` maps a file name to its text (str) or bytes."""
        if runner:
            (self.wt / "scripts" / "test_runner.py").write_text("# runner\n", encoding="utf-8")
        if tests is None:
            return
        (self.wt / "tests").mkdir(exist_ok=True)
        for name, body in tests.items():
            target = self.wt / "tests" / name
            if isinstance(body, bytes):
                target.write_bytes(body)
            else:
                target.write_text(body, encoding="utf-8")
        for n in range(fillers):
            (self.wt / "tests" / f"test_filler{n}.py").write_text(FILLER, encoding="utf-8")

    def plan(self, paths, name="probe"):
        proc = subprocess.run([sys.executable, str(SCRIPT), "plan", str(self.area), name, "--tree", "../wt",
                               "--paths", paths, "--dry-run", "--home", str(self.home)], capture_output=True,
                              text=True, encoding="utf-8", cwd=str(self.top), timeout=120)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return proc

    def c1(self, proc):
        rows = [ln for ln in proc.stdout.splitlines() if ln.startswith("- C1 · ")]
        self.assertEqual(1, len(rows), proc.stdout)
        return rows[0]

    def only(self, *names):
        return ROW.format(rest="--only " + " ".join(names))

    @staticmethod
    def notes(proc):
        return [ln for ln in proc.stdout.splitlines() if ln.startswith("plan: C1 ")]


class TestNamedFiles(Case):
    """Main decision 1: a test file that names a write-list file (its name with its suffix, the stem of a `.py`
    path) as a whole word joins C1; one that does not, or names it only inside a longer word, stays out."""

    def test_a_a_test_naming_the_code_file_joins_and_another_does_not(self):
        self.tree({"test_bar.py": "SCRIPT = ROOT / 'scripts' / 'foo.py'\n", "test_baz.py": "# other\n"}, fillers=2)
        proc = self.plan("scripts/foo.py")
        self.assertEqual(self.only("test_bar.py"), self.c1(proc))
        self.assertNotIn("test_baz.py", proc.stdout)

    def test_b_a_name_inside_a_longer_word_does_not_count(self):
        self.tree({"test_bar.py": "foofoo = 1\nfoo_py = 2\nmyfoo.pyc\n", "test_baz.py": "# other\n"})
        proc = self.plan("README.md,scripts/foo.py")
        self.assertEqual(HOLDER, self.c1(proc))
        self.assertEqual([], self.notes(proc))

    def test_g_a_document_path_matches_by_its_file_name(self):
        self.tree({"test_bar.py": "text = (ROOT / 'README.md').read_text()\n", "test_baz.py": "README = 1\n"},
                  fillers=2)
        proc = self.plan("README.md")
        self.assertEqual(self.only("test_bar.py"), self.c1(proc))

    def test_h_a_py_path_matches_by_its_stem_and_by_its_name(self):
        self.tree({"test_bar.py": "load('foo')\n", "test_baz.py": "p = 'foo.py'\n", "test_qux.py": "# other\n"},
                  fillers=4)
        proc = self.plan("lib/foo.py")
        self.assertEqual(self.only("test_bar.py", "test_baz.py"), self.c1(proc))

    def test_l_a_test_file_that_cannot_be_read_joins(self):
        self.tree({"test_bar.py": b"\xff\xfe not utf-8\n", "test_baz.py": "# other\n"}, fillers=2)
        proc = self.plan("lib/foo.py")
        self.assertEqual(self.only("test_bar.py"), self.c1(proc))

    def test_the_note_line_names_the_reason_before_the_pass_line(self):
        self.tree({"test_bar.py": "'foo.py'\n", "test_docs.py": "# docs\n"}, fillers=4)
        proc = self.plan("scripts/foo.py")
        self.assertEqual(self.only("test_bar.py", "test_docs.py"), self.c1(proc))
        self.assertEqual(["plan: C1 adds 1 test file that names foo.py, and test_docs.py"], self.notes(proc))
        out = proc.stdout.splitlines()
        note = out.index(self.notes(proc)[0])
        self.assertEqual("plan: DRY-RUN PASS probe (nothing written)", out[note + 1])
        self.assertLess(max(i for i, ln in enumerate(out) if ln.startswith(("procedure: ", "lanes: "))), note)


class TestWholeFolderTests(Case):
    """Main decision 2: a code path under a `scripts` folder at any depth adds the tests that read the whole scripts
    folder, a `.md` path adds `test_docs.py`, each only when the tree holds it."""

    def test_c_a_scripts_code_path_adds_crossplatform_and_docs(self):
        self.tree({"test_crossplatform.py": "# x\n", "test_docs.py": "# d\n"}, fillers=4)
        proc = self.plan("scripts/foo.py")
        self.assertEqual(self.only("test_crossplatform.py", "test_docs.py"), self.c1(proc))

    def test_d_a_document_only_adds_docs(self):
        self.tree({"test_crossplatform.py": "# x\n", "test_docs.py": "# d\n", "test_baseline.py": "# b\n"},
                  fillers=4)
        proc = self.plan("docs/guide.md")
        self.assertEqual(self.only("test_docs.py"), self.c1(proc))

    def test_i_a_deep_scripts_path_adds_baseline(self):
        self.tree({"test_baseline.py": "# b\n"}, fillers=2)
        proc = self.plan("baseline/files/scripts/x.py")
        self.assertEqual(self.only("test_baseline.py"), self.c1(proc))

    def test_j_a_fixed_file_the_tree_lacks_is_not_named(self):
        self.tree({"test_docs.py": "# d\n"}, fillers=2)
        proc = self.plan("scripts/foo.py")
        self.assertEqual(self.only("test_docs.py"), self.c1(proc))
        self.assertNotIn("test_crossplatform.py", proc.stdout)
        self.assertNotIn("test_baseline.py", proc.stdout)

    def test_a_code_path_outside_scripts_adds_none_of_them(self):
        self.tree({"test_crossplatform.py": "# x\n", "test_docs.py": "# d\n", "test_baseline.py": "# b\n"},
                  fillers=4)
        proc = self.plan("lib/foo.py")
        self.assertEqual(HOLDER, self.c1(proc))


class TestOrderAndWhole(Case):
    """Main decisions 3, 5 and 8: the files of the earlier rule first in their order, the added ones after them by
    name, each once; a tree with no tests folder or no runner gets what it got before; more than half runs them all."""

    def test_e_the_earlier_files_come_first_and_none_twice(self):
        self.tree({"test_zz.py": "# z\n", "test_foo.py": "import foo\n", "test_aa.py": "'foo.py'\n",
                   "test_bar.py": "foo\n"}, fillers=4)
        proc = self.plan("tests/test_zz.py,lib/foo.py")
        self.assertEqual(self.only("test_zz.py", "test_foo.py", "test_aa.py", "test_bar.py"), self.c1(proc))

    def test_f_a_tree_without_a_tests_folder_gets_what_it_got(self):
        self.tree(None)
        proc = self.plan("scripts/foo.py,README.md")
        self.assertEqual(HOLDER, self.c1(proc))
        self.assertEqual([], self.notes(proc))

    def test_f_a_tree_without_a_runner_gets_what_it_got(self):
        self.tree({"test_bar.py": "'foo.py'\n", "test_docs.py": "# d\n"}, runner=False, fillers=4)
        proc = self.plan("scripts/foo.py")
        self.assertEqual(HOLDER, self.c1(proc))
        self.assertEqual([], self.notes(proc))

    def test_f_nothing_added_keeps_the_earlier_row_even_above_half(self):
        self.tree({"test_foo.py": "# t\n"})
        proc = self.plan("scripts/foo.py")
        self.assertEqual(self.only("test_foo.py"), self.c1(proc))
        self.assertEqual([], self.notes(proc))

    def test_k_more_than_half_runs_every_test_file(self):
        self.tree({"test_a.py": "'foo.py'\n", "test_b.py": "foo\n", "test_c.py": "foo\n", "test_d.py": "# d\n"})
        proc = self.plan("lib/foo.py")
        self.assertEqual(ROW.format(rest="").replace(" ` →", "` →"), self.c1(proc))
        notes = self.notes(proc)
        self.assertEqual(1, len(notes), proc.stdout)
        self.assertIn("3 of 4 test files", notes[0])
        self.assertIn("no --only", notes[0])

    def test_k_exactly_half_keeps_only(self):
        self.tree({"test_a.py": "'foo.py'\n", "test_b.py": "foo\n", "test_c.py": "# c\n", "test_d.py": "# d\n"})
        proc = self.plan("lib/foo.py")
        self.assertEqual(self.only("test_a.py", "test_b.py"), self.c1(proc))

    def test_m_a_named_test_file_only_cannot_take_runs_every_test_file(self):
        self.tree({"test_a-b.py": "'foo.py'\n"}, fillers=6)
        proc = self.plan("lib/foo.py")
        self.assertEqual(ROW.format(rest="").replace(" ` →", "` →"), self.c1(proc))


NO_PERMISSIONS = os.name != "posix" or os.geteuid() == 0  # root reads a file whatever its mode


class TestFixPass1(Case):
    """Fix pass 1: a test path is told by the rule plan_tests uses (TEST_NAME, a test folder), apart from the names
    `--only` takes; a write list with no other path reads no test file; a test file that cannot be read or stat'ed
    joins C1 and the plan passes; a planned test file not made yet counts in the half; a C1 of every test file comes
    with the close `--timeout` to give it."""

    def lock(self, folder):
        """A folder no one may enter, opened again when the case ends so the temporary folder can be removed."""
        folder.mkdir()
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o755)

    def test_a_a_test_path_plan_tests_refuses_is_no_source(self):
        self.tree({"test_reader.py": "'test_a-b.py'\n"}, fillers=4)
        proc = self.plan("tests/test_a-b.py")
        self.assertEqual(HOLDER, self.c1(proc))
        self.assertEqual([], self.notes(proc))

    def test_a_a_test_named_file_under_scripts_is_a_source(self):
        # fix pass 2 (i) turns this case over: only a test file under a test folder is no source
        self.tree({"test_crossplatform.py": "# x\n", "test_docs.py": "# d\n", "test_baseline.py": "# b\n",
                   "test_reader.py": "'test_widget.py'\n"}, fillers=6)
        proc = self.plan("scripts/test_widget.py")
        self.assertEqual(self.only("test_baseline.py", "test_crossplatform.py", "test_docs.py", "test_reader.py"),
                         self.c1(proc))

    @unittest.skipIf(NO_PERMISSIONS, "needs a POSIX user whose file modes hold")
    def test_b_a_write_list_of_test_files_reads_no_test_file(self):
        self.tree({"test_x.py": "# x\n"}, fillers=2)
        self.lock(self.wt / "locked")
        (self.wt / "tests" / "test_link.py").symlink_to(self.wt / "locked" / "target.py")
        proc = self.plan("tests/test_x.py")
        self.assertEqual(self.only("test_x.py"), self.c1(proc))
        self.assertEqual([], self.notes(proc))

    @unittest.skipIf(NO_PERMISSIONS, "needs a POSIX user whose file modes hold")
    def test_b_a_test_file_that_cannot_be_stated_joins(self):
        self.tree({"test_bar.py": "# other\n"}, fillers=4)
        self.lock(self.wt / "locked")
        (self.wt / "tests" / "test_link.py").symlink_to(self.wt / "locked" / "target.py")
        proc = self.plan("lib/foo.py")
        self.assertEqual(self.only("test_link.py"), self.c1(proc))
        self.assertEqual(["plan: C1 adds 1 test file that cannot be read"], self.notes(proc))

    def test_b_a_link_to_nothing_is_no_test_file(self):
        self.tree({"test_bar.py": "'foo.py'\n"}, fillers=4)
        (self.wt / "tests" / "test_gone.py").symlink_to(self.wt / "nowhere.py")
        proc = self.plan("lib/foo.py")
        self.assertEqual(self.only("test_bar.py"), self.c1(proc))

    @unittest.skipIf(NO_PERMISSIONS, "needs a POSIX user whose file modes hold")
    def test_c_a_test_file_that_cannot_be_opened_joins_and_the_plan_passes(self):
        self.tree({"test_bar.py": "# other\n", "test_shut.py": "'foo.py'\n"}, fillers=4)
        shut = self.wt / "tests" / "test_shut.py"
        shut.chmod(0)
        self.addCleanup(shut.chmod, 0o644)
        proc = self.plan("lib/foo.py")
        self.assertEqual(self.only("test_shut.py"), self.c1(proc))
        self.assertEqual(["plan: C1 adds 1 test file that cannot be read"], self.notes(proc))

    def test_d_a_planned_test_file_counts_in_the_half(self):
        self.tree({"test_reader.py": "import foo\n", "test_u1.py": "# u\n", "test_u2.py": "# u\n"})
        proc = self.plan("tests/test_new.py,lib/foo.py")
        self.assertEqual(self.only("test_new.py", "test_reader.py"), self.c1(proc))

    def test_d_the_note_counts_the_planned_test_file(self):
        self.tree({"test_reader.py": "import foo\n", "test_r2.py": "foo\n", "test_u1.py": "# u\n"})
        proc = self.plan("tests/test_new.py,lib/foo.py")
        self.assertEqual(ROW.format(rest="").replace(" ` →", "` →"), self.c1(proc))
        self.assertIn("that is 3 of 4 test files", self.notes(proc)[0])

    def test_e_a_whole_c1_names_the_close_timeout_in_the_line_and_the_template(self):
        self.tree({"test_a.py": "'foo.py'\n", "test_b.py": "foo\n", "test_c.py": "foo\n", "test_d.py": "# d\n"})
        proc = self.plan("lib/foo.py")
        notes = self.notes(proc)
        self.assertEqual(1, len(notes), proc.stdout)
        self.assertTrue(notes[0].endswith("; close this order with --timeout 2700"), notes[0])
        out = proc.stdout.splitlines()
        row = out.index(self.c1(proc))
        self.assertEqual("C1은 `--only` 없이 모든 시험 파일을 돌린다. 종결은 `dispatch close`에 "
                         "`--timeout 2700`을 주어 돌린다.", out[row + 1])
        self.assertTrue(out[row + 2].startswith("- C2 · "), out[row + 2])

    def test_e_an_only_c1_names_no_timeout(self):
        self.tree({"test_a.py": "'foo.py'\n", "test_b.py": "# b\n", "test_c.py": "# c\n"})
        proc = self.plan("lib/foo.py")
        self.assertEqual(self.only("test_a.py"), self.c1(proc))
        self.assertNotIn("--timeout", proc.stdout)


class TestFixPass2(Case):
    """Fix pass 2: the companion lookup of plan_tests meets a stat error as plan_more does; the half counts every
    `tests/test_*.py` of the write list, a name `--only` cannot take too; a test path is only a `.py` named as a test
    under a test folder, so the runner script, a helper and a fixture are sources; a link to itself is no test file;
    a test file held and given counts once."""

    def lock(self, folder):
        folder.mkdir()
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o755)

    @unittest.skipIf(NO_PERMISSIONS, "needs a POSIX user whose file modes hold")
    def test_g_a_companion_that_cannot_be_stated_joins_and_the_plan_passes(self):
        self.tree({"test_bar.py": "# other\n"}, fillers=4)
        self.lock(self.wt / "locked")
        (self.wt / "tests" / "test_foo.py").symlink_to(self.wt / "locked" / "target.py")
        proc = self.plan("lib/foo.py")
        self.assertEqual(self.only("test_foo.py"), self.c1(proc))
        self.assertEqual([], self.notes(proc))

    def test_g_a_companion_linked_to_itself_is_no_test_file(self):
        self.tree({"test_bar.py": "# other\n"}, fillers=4)
        loop = self.wt / "tests" / "test_foo.py"
        loop.symlink_to(loop)
        proc = self.plan("lib/foo.py")
        self.assertEqual(HOLDER, self.c1(proc))
        self.assertEqual([], self.notes(proc))

    def test_h_a_planned_test_file_only_cannot_take_counts_in_the_half(self):
        self.tree({"test_r1.py": "'foo.py'\n", "test_r2.py": "foo\n", "test_u.py": "# u\n"})
        proc = self.plan("tests/test_a-b.py,lib/foo.py")
        self.assertEqual(self.only("test_r1.py", "test_r2.py"), self.c1(proc))

    def test_h_the_note_counts_a_planned_test_file_only_cannot_take(self):
        self.tree({"test_r1.py": "'foo.py'\n", "test_r2.py": "foo\n", "test_r3.py": "foo\n"})
        proc = self.plan("tests/test_a-b.py,lib/foo.py")
        self.assertEqual(ROW.format(rest="").replace(" ` →", "` →"), self.c1(proc))
        self.assertIn("that is 3 of 4 test files", self.notes(proc)[0])

    def test_i_the_runner_script_is_a_source(self):
        self.tree({"test_crossplatform.py": "# x\n", "test_docs.py": "# d\n", "test_baseline.py": "# b\n",
                   "test_test_runner.py": "RUNNER = ROOT / 'scripts' / 'test_runner.py'\n"}, fillers=6)
        proc = self.plan("scripts/test_runner.py")
        self.assertEqual(self.only("test_baseline.py", "test_crossplatform.py", "test_docs.py",
                                   "test_test_runner.py"), self.c1(proc))

    def test_i_fixture_files_are_sources(self):
        self.tree({"test_hook_bash.py": "'bash_subagent.json'\n", "test_data.py": "'data_test.json'\n"},
                  fillers=4)
        proc = self.plan("tests/fixtures/hooks/bash_subagent.json,tests/fixtures/data_test.json")
        self.assertEqual(self.only("test_data.py", "test_hook_bash.py"), self.c1(proc))

    def test_i_a_write_list_of_test_files_keeps_the_earlier_row(self):
        self.tree({"test_reader.py": "'test_x.py' 'test_y.py'\n"}, fillers=4)
        proc = self.plan("tests/test_x.py,tests/test_y.py")
        self.assertEqual(self.only("test_x.py", "test_y.py"), self.c1(proc))
        self.assertEqual([], self.notes(proc))

    def test_j_a_helper_in_the_tests_folder_is_a_source(self):
        self.tree({"test_reader.py": "SRC = HERE / 'helper.py'\n"}, fillers=4)
        proc = self.plan("tests/helper.py")
        self.assertEqual(self.only("test_reader.py"), self.c1(proc))
        self.assertEqual(["plan: C1 adds 1 test file that names helper.py"], self.notes(proc))

    def test_k_a_test_file_linked_to_itself_is_skipped(self):
        self.tree({}, fillers=4)
        loop = self.wt / "tests" / "test_loop.py"
        loop.symlink_to(loop)
        proc = self.plan("lib/foo.py")
        self.assertEqual(HOLDER, self.c1(proc))
        self.assertEqual([], self.notes(proc))

    def test_l_a_test_file_held_and_given_counts_once(self):
        self.tree({"test_foo.py": "# t\n", "test_reader.py": "'foo.py'\n", "test_other.py": "# o\n"})
        proc = self.plan("lib/foo.py")
        self.assertEqual(ROW.format(rest="").replace(" ` →", "` →"), self.c1(proc))
        self.assertIn("that is 2 of 3 test files", self.notes(proc)[0])


class TestFixPass3(Case):
    """Fix pass 3: a test file under a test folder other than `tests` (`pkg/__tests__/`) is no source, and a test-named
    file outside every test folder (`lib/test_widget.py`) is a source that no planned test file stands for."""

    def test_n_a_test_file_under_another_test_folder_is_no_source(self):
        self.tree({"test_reader.py": "'test_x.py'\n"}, fillers=4)
        proc = self.plan("pkg/__tests__/test_x.py")
        self.assertEqual(HOLDER, self.c1(proc))
        self.assertEqual([], self.notes(proc))

    def test_o_a_test_named_file_outside_the_tests_folder_is_no_planned_test_file(self):
        self.tree({"test_r1.py": "'test_widget.py'\n", "test_r2.py": "'test_widget.py'\n", "test_u.py": "# u\n"})
        proc = self.plan("lib/test_widget.py")
        self.assertEqual(ROW.format(rest="").replace(" ` →", "` →"), self.c1(proc))
        self.assertIn("that is 2 of 3 test files", self.notes(proc)[0])


if __name__ == "__main__":
    unittest.main()
