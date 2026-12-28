"""Tests for `scripts/test_runner.py --changed`: which test files run for the files changed since a base commit.

Every test builds a small repository in a temporary folder (`scripts/`, `tests/`, one commit), changes files in it and
runs the runner as a process against it, so nothing here depends on the real test suite or on this repository's history.
"""
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "test_runner.py"
PICK = re.compile(r"^pick (\S+): (.+)$")
PICKED = re.compile(r"^picked (\d+) of (\d+) files$")
NOTHING_CHANGED = 3

# Each test file of the small repository; its comment is the only thing that names a source file.
TESTS = {
    "test_alpha.py": "# covers alpha.py\n",
    "test_beta.py": "# covers the beta module\n",
    "test_gamma.py": "# covers gamma\n",
    "test_user.py": "# covers user_of_alpha.py\n",
    "test_second.py": "# covers second_step.py\n",
    "test_crossplatform.py": "",
    "test_docs.py": "",
    "test_baseline.py": "",
}
SOURCES = {
    "scripts/alpha.py": "A = 1\n",
    "scripts/beta.py": "B = 1\n",
    "scripts/gamma.py": "C = 1\n",
    "scripts/user_of_alpha.py": "alpha = load_sibling('alpha')\n",
    "scripts/second_step.py": "import user_of_alpha\n",
    "scripts/talker.py": '"""Talks about gamma and alpha.py but loads neither."""\n',
    "scripts/test_runner.py": "# the runner of this root\n",
    "lib/orphan.py": "O = 1\n",
    "notes.txt": "a\n",
    "GUIDE.md": "# guide\n",
    "tests/helper.py": "H = 1\n",
    "baseline/files/agents/low.md": "lines: 1\n",
    ".gitignore": "ignored/\n",
}
BODY = "import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n"


class PickCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo = self.tmp / "repo"
        self.log = self.tmp / "run.log"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", DEVENV_USAGE_LOG="off")
        for rel, text in SOURCES.items():
            self.write(rel, text)
        for name, comment in TESTS.items():
            self.write(f"tests/{name}", comment + BODY)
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

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               *args], env=self.env, check=True, capture_output=True, text=True,
                              encoding="utf-8").stdout

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c")

    def run_runner(self, *args, root=None, env=None):
        return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root or self.repo), "--log", str(self.log),
                               *args], env={**self.env, **(env or {})}, capture_output=True, text=True,
                              encoding="utf-8", timeout=120)

    def listed(self, base="HEAD", **kwargs):
        """(picked {test: reasons}, the `whole:` reasons, the (k, n) of the last line) of a `--list` run."""
        proc = self.run_runner("--changed", base, "--list", **kwargs)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertFalse(self.log.exists(), "--list ran the files")
        lines = proc.stdout.splitlines()
        count = PICKED.match(lines[-1])
        self.assertIsNotNone(count, proc.stdout)
        picks = {m[1]: m[2] for m in map(PICK.match, lines) if m}
        whole = [ln[len("whole: "):] for ln in lines if ln.startswith("whole: ")]
        self.assertEqual(len(lines) - 1, len(picks) + len(whole), proc.stdout)  # no other line
        return picks, whole, (int(count[1]), int(count[2]))

    def assert_picked(self, *names, **kwargs):
        picks, whole, count = self.listed(**kwargs)
        self.assertEqual([], whole)
        self.assertEqual(sorted(names), sorted(picks))
        self.assertEqual((len(names), len(TESTS)), count)
        return picks

    def assert_whole(self, part, total=len(TESTS), **kwargs):
        picks, whole, count = self.listed(**kwargs)
        self.assertEqual({}, picks)
        self.assertTrue(any(part in why for why in whole), f"{part!r} is in none of {whole}")
        self.assertEqual((total, total), count)


class Rules(PickCase):
    def test_a_changed_test_file_runs_itself(self):
        self.change("tests/test_gamma.py")
        picks = self.assert_picked("test_gamma.py", "test_docs.py")
        self.assertEqual("changed", picks["test_gamma.py"])

    def test_every_change_adds_the_test_that_scans_every_published_file(self):
        self.write("tests/test_user.py", "import test_docs\n" + BODY)
        self.commit()
        with (self.repo / "tests" / "test_gamma.py").open("a", encoding="utf-8", newline="\n") as f:
            f.write("# a text that may not be published\n")
        picks = self.assert_picked("test_gamma.py", "test_docs.py")  # no importer of test_docs comes with it
        self.assertEqual("always run with a change", picks["test_docs.py"])

    def test_the_tests_that_name_a_changed_file_or_its_module_run(self):
        self.change("scripts/beta.py")  # test_beta.py names the module only
        self.change("scripts/gamma.py")
        picks = self.assert_picked("test_beta.py", "test_gamma.py", "test_crossplatform.py", "test_docs.py",
                                   "test_baseline.py")
        self.assertEqual("names scripts/beta.py", picks["test_beta.py"])
        self.assertEqual("names scripts/gamma.py", picks["test_gamma.py"])

    def test_a_name_inside_a_longer_word_does_not_count(self):
        self.write("tests/test_gamma.py", "# covers gammaray and gamma_ray\n" + BODY)
        self.commit()
        self.change("scripts/gamma.py")
        self.assert_whole("no test file reaches scripts/gamma.py")

    def test_one_step_to_the_script_that_loads_a_changed_one_and_no_further(self):
        self.change("scripts/alpha.py")  # talker.py only mentions it; second_step.py is two steps away
        picks = self.assert_picked("test_alpha.py", "test_user.py", "test_crossplatform.py", "test_docs.py",
                                   "test_baseline.py")
        self.assertEqual("names scripts/user_of_alpha.py, which loads scripts/alpha.py", picks["test_user.py"])

    def test_every_load_form_of_a_sibling_counts(self):
        forms = ("import gamma\n", "from gamma import C\n", "x = sibling('gamma')\n",
                 "p = Path(__file__).with_name('gamma.py')\n", "p = SCRIPTS / \"gamma.py\"\n")
        for form in forms:
            with self.subTest(form=form):
                self.write("scripts/user_of_alpha.py", form)
                self.commit()
                self.change("scripts/gamma.py")
                picks, whole, _ = self.listed()
                self.assertIn("test_user.py", picks, whole)
                self.git("checkout", "-q", "--", "scripts/gamma.py")

    def test_a_code_file_reached_only_through_its_loader_is_not_the_whole_run(self):
        self.write("tests/test_alpha.py", BODY)
        self.commit()
        self.change("scripts/alpha.py")
        self.assert_picked("test_user.py", "test_crossplatform.py", "test_docs.py", "test_baseline.py")

    def test_a_changed_document_adds_the_document_tests(self):
        self.change("GUIDE.md")
        picks = self.assert_picked("test_docs.py")
        self.assertIn(".md", picks["test_docs.py"])

    def test_committed_uncommitted_and_untracked_changes_since_the_base_all_count(self):
        base = self.git("rev-parse", "HEAD").strip()
        self.change("scripts/beta.py")
        self.commit()
        self.change("tests/test_gamma.py")  # not committed
        self.write("tests/test_new.py", BODY)  # not tracked
        self.write("ignored/test_runner.py", "x\n")  # ignored by git: no change
        picks, whole, count = self.listed(base=base)
        self.assertEqual([], whole)
        self.assertEqual(["test_baseline.py", "test_beta.py", "test_crossplatform.py", "test_docs.py",
                          "test_gamma.py", "test_new.py"], sorted(picks))
        self.assertEqual((6, len(TESTS) + 1), count)

    def test_a_renamed_file_is_searched_under_its_old_name_too(self):
        self.git("mv", "scripts/beta.py", "scripts/delta.py")
        self.write("tests/test_gamma.py", "# covers delta.py\n" + BODY)
        picks, whole, _ = self.listed()
        self.assertEqual([], whole)
        self.assertIn("test_beta.py", picks)

    def test_a_test_file_that_cannot_be_read_runs(self):
        (self.repo / "tests" / "test_gamma.py").write_bytes(b"# \xff\xfe\n")
        self.write("tests/test_user.py", "def (:\n")  # read, but its imports cannot be told
        self.commit()
        self.change("scripts/beta.py")
        picks, _, _ = self.listed()
        self.assertEqual("cannot be read", picks["test_gamma.py"])
        self.assertEqual("cannot be read", picks["test_user.py"])

    def test_the_importers_of_a_picked_test_run_to_the_end_of_the_chain(self):
        self.write("tests/test_gamma.py", "import test_beta\n" + BODY)
        self.write("tests/test_user.py", "from test_gamma import T\n" + BODY)
        self.write("tests/test_beta.py", "# covers the beta module\nimport test_second\n" + BODY)
        self.commit()
        self.change("scripts/beta.py")
        picks = self.assert_picked("test_beta.py", "test_gamma.py", "test_user.py", "test_crossplatform.py",
                                   "test_docs.py", "test_baseline.py")  # not test_second, which test_beta imports
        self.assertEqual("imports tests/test_beta.py", picks["test_gamma.py"])
        self.assertEqual("imports tests/test_gamma.py", picks["test_user.py"])

    def test_a_helper_of_tests_is_a_link_of_the_chain(self):
        self.write("tests/helper.py", "from test_beta import T\n")
        self.write("tests/test_gamma.py", "import helper\n" + BODY)
        self.commit()
        self.change("scripts/beta.py")
        picks, whole, _ = self.listed()
        self.assertEqual([], whole)
        self.assertEqual("imports tests/helper.py", picks.get("test_gamma.py"), picks)
        self.assertNotIn("helper.py", picks)

    def test_every_form_of_an_import_of_a_test_counts(self):
        forms = ("import os, test_beta as b\n", "from tests import test_beta\n", "from tests.test_beta import T\n",
                 "def f():\n    import test_beta\n", "m = importlib.import_module('test_beta')\n",
                 "p = ROOT / 'tests' / 'test_beta.py'\n")
        for form in forms:
            with self.subTest(form=form):
                self.write("tests/test_gamma.py", form)
                self.commit()
                self.change("scripts/beta.py")
                picks, whole, _ = self.listed()
                self.assertEqual("imports tests/test_beta.py", picks.get("test_gamma.py"), whole)
                self.git("checkout", "-q", "--", "scripts/beta.py")

    def test_a_text_that_only_looks_like_an_import_is_none(self):
        self.write("tests/test_gamma.py", 'S = """\nimport test_beta\n"""\n# import test_beta\n' + BODY)
        self.commit()
        self.change("scripts/beta.py")
        picks, _, _ = self.listed()
        self.assertNotIn("test_gamma.py", picks)


class Whole(PickCase):
    def test_a_base_that_is_no_commit(self):
        self.change("scripts/alpha.py")
        for base in ("no-such-ref", "--output=x", "HEAD^{tree}"):
            with self.subTest(base=base):
                proc = self.run_runner(f"--changed={base}", "--list")
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertIn("is not a commit git can resolve", proc.stdout)
                self.assertEqual(f"picked {len(TESTS)} of {len(TESTS)} files", proc.stdout.splitlines()[-1])

    def test_git_does_not_answer(self):
        plain = self.tmp / "plain"
        (plain / "tests").mkdir(parents=True)
        (plain / "tests" / "test_a.py").write_bytes(BODY.encode())
        self.assert_whole("git does not answer", total=1, root=plain)
        self.change("scripts/alpha.py")
        self.assert_whole("git does not answer", env={"PATH": str(self.tmp / "no-git")})

    def test_a_root_below_the_top_of_the_work_tree(self):
        (self.repo / "sub" / "tests").mkdir(parents=True)
        (self.repo / "sub" / "tests" / "test_a.py").write_bytes(BODY.encode())
        self.commit()
        self.change("scripts/alpha.py")
        self.assert_whole("not the top of its git work tree", total=1, root=self.repo / "sub")

    def test_a_test_helper_changed(self):
        self.change("tests/helper.py")
        self.assert_whole("a test helper changed: tests/helper.py")

    def test_a_file_in_a_folder_of_tests_is_a_helper(self):
        self.write("tests/fixtures/test_data.py", "x\n")
        self.assert_whole("a test helper changed: tests/fixtures/test_data.py")

    def test_a_file_of_the_baseline_bundle_changed(self):
        self.change("baseline/files/agents/low.md")  # tests read the bundle folder by folder, naming no file
        self.assert_whole("a file of the baseline bundle changed: baseline/files/agents/low.md")

    def test_the_runner_changed(self):
        self.change("scripts/test_runner.py")
        self.assert_whole("the runner changed")

    def test_a_code_file_that_no_test_reaches(self):
        self.change("lib/orphan.py")
        self.change("scripts/alpha.py")  # reached, and still every file runs
        self.assert_whole("no test file reaches lib/orphan.py")

    def test_changes_that_pick_no_test_at_all(self):
        self.change("notes.txt")
        self.assert_whole("no test file is picked")

    def test_the_whole_run_runs_every_file_without_the_only_line(self):
        self.change("lib/orphan.py")
        proc = self.run_runner("--changed", "HEAD")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual("whole: no test file reaches lib/orphan.py", lines[0])
        self.assertEqual(2, len(lines), proc.stdout)
        self.assertTrue(lines[1].startswith(f"files {len(TESTS)}/{len(TESTS)} rc0 {len(TESTS)} "), lines[1])


class Runs(PickCase):
    def test_the_picked_files_run_as_only_runs_them(self):
        self.change("tests/test_gamma.py")
        proc = self.run_runner("--changed", "HEAD")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual(["pick test_docs.py: always run with a change", "pick test_gamma.py: changed"], lines[:2])
        self.assertEqual(f"only 2 of {len(TESTS)} files", lines[2])
        self.assertTrue(lines[3].startswith("files 2/2 rc0 2 "), lines[3])
        self.assertEqual(["test_docs.py", "test_gamma.py"],
                         sorted(ln.split()[0] for ln in self.log.read_text(encoding="utf-8").splitlines()))

    def test_no_change_runs_nothing_and_is_not_a_pass(self):
        for extra in ((), ("--list",)):
            with self.subTest(extra=extra):
                proc = self.run_runner("--changed", "HEAD", *extra)
                self.assertEqual(NOTHING_CHANGED, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("no file changed since HEAD; nothing was run", proc.stderr)
                self.assertEqual("", proc.stdout)
                self.assertFalse(self.log.exists())

    def test_changed_with_only_is_refused(self):
        self.change("scripts/alpha.py")
        proc = self.run_runner("--changed", "HEAD", "--only", "test_alpha.py")
        self.assertEqual(2, proc.returncode, proc.stdout)
        self.assertIn("--only and --changed cannot be used together", proc.stderr)
        self.assertFalse(self.log.exists())

    def test_without_either_option_the_output_is_one_summary_line(self):
        self.change("scripts/alpha.py")
        proc = self.run_runner()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(1, len(proc.stdout.splitlines()), proc.stdout)
        self.assertTrue(proc.stdout.startswith(f"files {len(TESTS)}/{len(TESTS)} rc0 "), proc.stdout)

    def test_list_needs_changed(self):
        proc = self.run_runner("--list")
        self.assertEqual(2, proc.returncode, proc.stdout)
        self.assertIn("--list needs --changed", proc.stderr)
        self.assertFalse(self.log.exists())

    def test_a_git_dir_of_the_caller_does_not_turn_the_diff_elsewhere(self):
        other = self.tmp / "other"
        other.mkdir()
        subprocess.run(["git", "init", "-q", str(other)], env=self.env, check=True, capture_output=True)
        self.change("tests/test_gamma.py")
        self.assert_picked("test_gamma.py", "test_docs.py", env={"GIT_DIR": str(other / ".git")})

    def test_the_tests_always_added_are_those_of_dispatch_plan(self):
        modules = {}
        for name in ("test_runner", "dispatch_check"):
            spec = importlib.util.spec_from_file_location(f"{name}_for_pick", ROOT / "scripts" / f"{name}.py")
            modules[name] = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(modules[name])
        self.assertEqual(modules["dispatch_check"].PLAN_SCRIPTS_TESTS, modules["test_runner"].SCRIPTS_TESTS)


if __name__ == "__main__":
    unittest.main()
