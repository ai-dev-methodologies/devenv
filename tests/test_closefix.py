"""Tests for three places where `dispatch close` stopped an order whose closure rows all pass: a branch rewritten after
a reseal (RewrittenTests), a check that failed before the run rows (EarlyFailureTests) and `grep -c` that counts 0
(ZeroCountTests).

The names A<n>, B<n>, C-<x>, E<n> and H<n> are the scenarios of the design memo and its review. The cases build on the
sandbox of tests/test_dispatch_merge.py (MergeCase: a git repository with an ignored improve layer and a linked worktree
`../wt` on branch `feat/x`); the order here writes scripts/x.py and tests/ on that branch with one commit, so
scripts/y.py is outside its write list, and closure row C2 creates `../wt/tests/ran.flag`, a file git ignores, so a run
row that ran leaves a trace.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dispatch_merge as merge  # noqa: E402  the sandbox helpers; its test classes are not imported
import test_livegate as livegate  # noqa: E402  LiveCase, likewise
from test_dispatch_check import RETURN, VERDICT, git  # noqa: E402

AS_USER = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
JUDGED = ("--judged", "C8")
SORTED = (*JUDGED, "--reason", "sorted by main", "--sorted")
ITEMS = "`tests/`(시험 폴더) ;"
C2 = "- C2 · run: `test -f ../wt/scripts/x.py` → exit 0"
FLAG_ROW = "- C2 · run: `python -c \"import sys; open(sys.argv[1], 'w').close()\" ../wt/tests/ran.flag` → exit 0"
C3 = "- C3 · grep0: `grep -rn NEEDLE ../wt/scripts` → 0줄"
Y_LINE = "close: ../wt: scripts/y.py changed outside the write list"
BROKEN = "close: ../wt: cannot be checked (HEAD no longer holds the sealed commit "
NOT_RUN = "not run: another check failed first; repair it and close again"


class FixCase(merge.MergeCase):
    def text(self, name="demo", commits=1, **rows):
        """The order; `rows` replaces closure rows (C2, C3) by the lines given."""
        text = super().text(name)
        for old, new in ((ITEMS, f"{ITEMS[:-2]} · 브랜치 `feat/x`(커밋 {commits}개) ;"),
                         (C2, rows.get("C2", FLAG_ROW)), (C3, rows.get("C3", C3))):
            self.assertIn(old, text)
            text = text.replace(old, new)
        return text

    def setUp(self):
        super().setUp()
        exclude = self.top / ".git" / "info" / "exclude"
        exclude.parent.mkdir(exist_ok=True)
        exclude.write_text("ran.flag\n", encoding="utf-8")

    @property
    def flag(self):
        return self.wt / "tests" / "ran.flag"

    def save(self, files, message="work", amend=False, where=None):
        """One commit of `files` ({path: text}), or the last commit amended with them. Its id."""
        where = where or self.wt
        for rel, text in files.items():
            (where / rel).write_text(text, encoding="utf-8")
            git(where, "add", rel)
        git(where, *AS_USER, "commit", "-q", *(["--amend"] if amend else []), "-m", message)
        return self.head(where)

    def returned(self, text=RETURN):
        (self.area / "demo-return.md").write_text(text, encoding="utf-8")

    def reseal(self, path):
        for flags in (("--reseal", "fix pass"), ()):  # the main session's reseal, then the call of the Agent gate
            proc = self.run_check("order", *flags, str(path))
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def resealed(self, files=None, commits=1):
        """demo sealed, one commit of `files` (scripts/x.py alone by default), reviewed, resealed. The order path."""
        files = files or {"scripts/x.py": "x = 2\n"}

        def build():
            path = self.dispatch(text=self.text(commits=commits))
            self.save(files)
            self.review()
            self.reseal(path)
            return path
        return self.stage(f"resealed-{commits}-{sorted(files)}", build)

    def fails(self, path, count, *lines, flags=JUDGED):
        """The close ends with `close: FAIL <count>`, prints each of `lines` whole and writes no marker."""
        out = self.refuses(path, flags=flags)
        for line in lines:
            self.assertIn(line, out.splitlines())
        self.assertEqual(f"close: FAIL {count}", out.splitlines()[-1], out)
        self.assertFalse(self.marker().exists())
        return out


class RewrittenTests(FixCase):
    def broken(self, path, count, flags=JUDGED):
        """The close cannot check the tree, and no key confirms that."""
        out = self.fails(path, count, flags=flags)
        self.assertIn(BROKEN, out)
        self.assertNotIn(": rewritten: ", out)
        return out

    def test_a1_an_amend_inside_the_write_list_closes_and_is_told(self):
        path = self.resealed()
        old = self.head(self.wt)
        self.save({"scripts/x.py": "x = 3\n"}, amend=True)
        self.returned()
        out = self.closes(path, *JUDGED)
        self.assertEqual([f"close: main to sort: rewritten: ../wt: HEAD no longer holds the sealed commit {old[:12]}; "
                          f"the new commits and what differs from the first and the last seal were compared with the "
                          f"write list"], [ln for ln in out.splitlines() if ": rewritten: " in ln])
        self.assertTrue(self.flag.exists())  # a line to sort is no failure: the run rows ran

    def test_a1p_a1n_a_line_that_still_holds_the_seal_closes_as_before(self):
        path = self.resealed()
        self.save({"scripts/x.py": "x = 3\n"})
        self.returned()
        self.assertNotIn(": rewritten: ", self.closes(path, *JUDGED))
        self.setUp()
        path = self.dispatch()  # never resealed: the seal holds none of the lane's commits
        self.save({"scripts/x.py": "x = 2\n"})
        self.save({"scripts/x.py": "x = 3\n"}, amend=True)
        self.review()
        self.returned()
        self.assertNotIn(": rewritten: ", self.closes(path, *JUDGED))

    def test_a2_an_amend_that_adds_a_path_outside_fails_until_it_is_sorted(self):
        path = self.resealed()
        self.save({"scripts/y.py": "y = 9\n"}, amend=True)
        self.returned()
        self.fails(path, 1, Y_LINE)
        self.closes(path, *SORTED, "../wt:scripts/y.py")

    def test_a3_a_path_outside_in_the_amended_commit_fails(self):
        path = self.resealed({"scripts/x.py": "x = 2\n", "scripts/y.py": "y = 2\n"})
        self.save({"scripts/x.py": "x = 3\n"}, amend=True)
        self.returned()
        self.fails(path, 1, Y_LINE)

    def test_a8_a_commit_between_the_seals_that_a_reset_drops_fails(self):
        path = self.resealed({"scripts/y.py": "y = 5\n"})
        git(self.wt, "reset", "-q", "--hard", "HEAD~1")
        self.save({"scripts/x.py": "x = 2\n"})
        self.returned()
        self.fails(path, 1, Y_LINE)

    def test_e2_a_path_outside_changed_and_put_back_in_new_commits_fails(self):
        path = self.resealed(commits=2)
        kept = (self.wt / "scripts" / "y.py").read_text(encoding="utf-8")
        self.save({"scripts/y.py": "y = 9\n"}, amend=True)
        self.save({"scripts/y.py": kept})
        self.returned()
        self.fails(path, 1, Y_LINE)

    def between(self, first):
        """`first()` run in the lane after the first seal, then a commit of tests/z.py and a reseal, and that last
        commit alone amended. The order path."""
        path = self.dispatch()
        first()
        self.save({"tests/z.py": "z = 1\n"})
        self.review()
        self.reseal(path)
        self.save({"tests/z.py": "z = 2\n"}, amend=True)
        self.returned()
        return path

    def test_e7_a_path_outside_in_an_earlier_commit_not_amended_fails(self):
        path = self.between(lambda: self.save({"scripts/y.py": "y = 2\n"}))
        self.fails(path, 1, Y_LINE)

    def test_a_path_outside_dirty_at_the_reseal_is_judged_by_the_first_seal(self):
        """E7 not committed: scripts/y.py is changed between the seals, and the amend takes it in as it was then or
        leaves it dirty. A change that was there at the first seal is the one the order found, told and not counted, as
        without an amend."""
        for before, taken in ((False, True), (False, False), (True, True)):
            with self.subTest(before=before, taken=taken):
                self.setUp()
                y = self.wt / "scripts" / "y.py"
                if before:
                    y.write_text("y = 6\n", encoding="utf-8")
                path = self.dispatch()
                y.write_text("y = 6\n", encoding="utf-8")
                self.save({"scripts/x.py": "x = 2\n"})
                self.review()
                self.reseal(path)
                self.save({"scripts/x.py": "x = 3\n", **({"scripts/y.py": "y = 6\n"} if taken else {})}, amend=True)
                self.returned()
                if before:
                    self.assertIn("close: main to sort: pre-seal: ../wt: scripts/y.py", self.closes(path, *JUDGED))
                else:
                    self.fails(path, 1, Y_LINE)

    def test_a_path_of_an_integration_merge_between_the_seals_is_sorted(self):
        def merged():
            self.save({"scripts/y.py": "y = 7\n"}, where=self.top)
            git(self.wt, *AS_USER, "merge", "-q", "--no-ff", "-m", "take in", self.main)
        path = self.between(merged)
        self.fails(path, 1, Y_LINE)
        self.closes(path, *SORTED, "../wt:scripts/y.py")

    def test_a10_a_path_put_into_a_merge_of_the_new_line_fails(self):
        path = self.resealed()
        git(self.wt, "reset", "-q", "--hard", "HEAD~1")
        git(self.wt, "checkout", "-q", "-b", "side")
        self.save({"tests/s.py": "s = 1\n"})
        git(self.wt, "checkout", "-q", "feat/x")
        self.save({"scripts/x.py": "x = 2\n"})
        git(self.wt, *AS_USER, "merge", "-q", "--no-ff", "--no-commit", "side")
        self.save({"scripts/y.py": "y = 8\n"})
        git(self.wt, "branch", "-q", "-D", "side")
        self.returned()
        self.fails(path, 2, Y_LINE)  # and the branch moved a merge the write list does not say

    def test_a5_a5d_another_branch_or_no_branch_cannot_be_checked(self):
        for name, flags, count in (("A5", ("-b", "feat/z"), 3), ("A5d", ("--detach",), 2)):
            with self.subTest(name=name):
                self.setUp()
                path = self.resealed()
                git(self.wt, "checkout", "-q", *flags, "HEAD~1")
                self.save({"scripts/x.py": "x = 3\n"})
                self.returned()
                self.broken(path, count)

    def test_a5b_only_the_branch_of_the_seal_is_compared(self):
        """No branch item and no row that reads the branch: only the seal's own branch tells. The tree is left on
        another branch of the seal, or was on none at the reseal and is on none now."""
        for detached in (False, True):
            with self.subTest(detached=detached):
                self.setUp()
                git(self.wt, "branch", "feat/old")
                text = self.text().replace(" · 브랜치 `feat/x`(커밋 1개)", "").replace(
                    "`git -C ../wt branch --show-current` → `feat/x`", "`test -d ../wt/scripts` → exit 0")
                path = self.dispatch(text=text)
                if detached:
                    git(self.wt, "checkout", "-q", "--detach")
                self.save({"scripts/x.py": "x = 2\n"})
                self.review()
                self.reseal(path)
                git(self.wt, "checkout", "-q", *(("HEAD~1",) if detached else ("feat/old",)))
                self.returned()
                self.broken(path, 1)

    def test_a6_a9_a_commit_the_first_seal_held_may_not_be_rewritten(self):
        for resealed in (False, True):
            with self.subTest(resealed=resealed):
                self.setUp()
                self.save({"tests/z.py": "z = 1\n"}, "before the first seal")
                path = self.dispatch()
                if resealed:
                    self.save({"tests/z.py": "z = 2\n"})
                self.review()
                if resealed:
                    self.reseal(path)
                git(self.wt, "reset", "-q", "--hard", "HEAD~2" if resealed else "HEAD~1")
                self.save({"scripts/x.py": "x = 2\n"})
                self.returned()
                self.broken(path, 1, (*SORTED, "../wt"))

    def test_a7_a_rebase_onto_a_later_integration_commit_fails(self):
        path = self.resealed()
        self.save({"scripts/y.py": "y = 7\n"}, where=self.top)
        git(self.wt, *AS_USER, "rebase", "-q", self.main)
        self.returned()
        out = self.refuses(path, Y_LINE, flags=(*SORTED, self.main))
        self.assertFalse(self.marker().exists(), out)

    def test_a_tree_made_after_the_first_seal_is_held_to_its_base(self):
        """H1, and E7 for it: the first seal entry holds no HEAD of the tree, only the engine repository's."""
        for outside in (False, True):
            with self.subTest(outside=outside):
                self.setUp()
                git(self.top, "worktree", "remove", "--force", str(self.wt))
                git(self.top, "branch", "-q", "-D", "feat/x")
                path = self.dispatch()
                git(self.top, "worktree", "add", "-q", "-b", "feat/x", str(self.wt))
                self.save({"scripts/y.py" if outside else "scripts/x.py": "x = 2\n"})
                self.save({"tests/z.py": "z = 1\n"})
                self.review()
                self.reseal(path)
                self.save({"tests/z.py": "z = 2\n"}, amend=True)
                self.returned()
                if outside:
                    self.fails(path, 1, Y_LINE)
                else:
                    self.assertIn(": rewritten: ../wt: ", self.closes(path, *JUDGED))

    def test_e9_h2_a_sealed_commit_git_cannot_read_cannot_be_checked(self):
        for rev, why in (("HEAD", "git log or git status failed"),
                         ("HEAD^{tree}", "git diff-tree failed for the rewritten branch")):
            with self.subTest(rev=rev):
                self.setUp()
                path = self.resealed()
                gone = self.head(self.wt, rev)
                self.save({"scripts/x.py": "x = 3\n"}, amend=True)
                self.returned()
                (self.top / ".git" / "objects" / gone[:2] / gone[2:]).unlink()
                out = self.refuses(path)
                self.assertIn(f"close: ../wt: cannot be checked ({why})", out.splitlines())
                self.assertFalse(self.marker().exists())


class RewrittenLiveTests(livegate.LiveCase):
    def test_an_amended_commit_needs_a_live_result_of_its_own(self):
        path = self.worked()
        self.recorded(path)
        for flags in (("--reseal", "fix pass"), ()):
            proc = self.run_check("order", *flags, str(path))
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        old = self.tip()
        (self.wt / "scripts" / "x.py").write_text("x = 3\n", encoding="utf-8")
        git(self.wt, *AS_USER, "commit", "-q", "-a", "--amend", "-m", "work, amended")
        (self.area / "demo-return.md").write_text(RETURN, encoding="utf-8")
        self.live_fails(path, f"record is of {old[:12]}, tip is {self.tip()[:12]}")
        self.recorded(path)
        self.closes(path, "--judged", "C8")


class EarlyFailureTests(FixCase):
    LACKS = RETURN.replace("C2 PASS\n", "")

    def worked(self, text=None, ret=RETURN, judge=VERDICT):
        path = self.dispatch(text=text)
        self.save({"scripts/x.py": "x = 2\n"})
        self.review(judge=judge)
        self.returned(ret)
        return path

    def test_b1_a_return_that_lacks_a_row_fails_before_the_run_rows_run(self):
        path = self.worked(ret=self.LACKS)
        self.fails(path, 1, "close: return lacks C2")
        self.assertFalse(self.flag.exists(), "the run row ran")
        (self.seals / "demo.close-fail").unlink()
        self.fails(path, 1, f"C1 · run · FAIL · {NOT_RUN}", f"C2 · run · FAIL · {NOT_RUN}",
                   "C3 · grep0 · PASS · no match", "C4 · files0 · PASS · no file")
        record = (self.seals / "demo.close-fail").read_text(encoding="utf-8").splitlines()
        self.assertEqual(1, len(record))
        self.assertTrue(record[0].endswith(" failed 1"), record)
        self.returned(self.LACKS + "- C2 (added by main): the lane did not run it\n")  # B1m
        self.closes(path, *JUDGED)
        self.assertTrue(self.flag.exists())

    def test_b3_the_failure_of_a_run_row_shows_once_the_first_is_repaired(self):
        path = self.worked(self.text(C2="- C2 · run: `test -f ../wt/scripts/none.py` → exit 0"), self.LACKS)
        self.fails(path, 1, "close: return lacks C2", f"C2 · run · FAIL · {NOT_RUN}")
        self.returned()
        self.fails(path, 1, "C2 · run · FAIL · expected exit 0, got exit 1")

    def test_a_grep0_and_a_files0_row_still_count_after_an_early_failure(self):
        path = self.worked(ret=self.LACKS)
        (self.wt / "tmp").mkdir()
        (self.wt / "tmp" / "a.log").write_text("x\n", encoding="utf-8")
        (self.wt / "scripts" / "x.py").write_text("NEEDLE = 1\n", encoding="utf-8")
        out = self.refuses(path, "C3 · grep0 · FAIL · expected no match (exit 1), got exit 0",
                           "C4 · files0 · FAIL · ../wt/tmp/a.log exists", f"C2 · run · FAIL · {NOT_RUN}",
                           "close: ../wt: tmp/a.log changed outside the write list")
        self.assertEqual("close: FAIL 4", out.splitlines()[-1], out)

    def test_b2_a_verdict_row_that_fails_does_not_stop_the_run_rows(self):
        path = self.worked(judge="# verdict\nH 1 · M 0 · L 0\n")
        self.fails(path, 1, "C2 · run · PASS · exit 0")
        self.assertTrue(self.flag.exists())

    def test_e11_a_run_row_that_prints_the_words_of_a_row_not_run_still_fails(self):
        (self.wt / "tests" / "say.py").write_text(f"print({NOT_RUN!r})\nraise SystemExit(1)\n", encoding="utf-8")
        path = self.worked(self.text(C2="- C2 · run: `python ../wt/tests/say.py` → 5"))
        self.fails(path, 1, f"C2 · run · FAIL · expected 5, got exit 1 · {NOT_RUN}")

    def test_e13_a_test_module_that_is_missing_is_named_once(self):
        path = self.worked(self.text(C2="- C2 · run: `uv run --no-project --directory ../wt python -m unittest "
                                        "discover -s tests -p test_new.py` → OK"))
        self.fails(path, 1, "close: C2: test module test_new.py does not exist", f"C2 · run · FAIL · {NOT_RUN}")

    def test_a4k_a_failure_the_main_session_sorted_does_not_stop_the_run_rows(self):
        path = self.resealed()
        self.save({"scripts/x.py": "x = 3\n"}, amend=True)
        self.reseal(path)  # the seal holds the lane's commit, so the branch item counts none
        self.returned()
        self.fails(path, 1, f"C2 · run · FAIL · {NOT_RUN}")
        self.assertFalse(self.flag.exists())
        self.assertIn("close: CONFIRMED (--sorted): branch feat/x moved 0 commits",
                      self.closes(path, *SORTED, "feat/x"))
        self.assertTrue(self.flag.exists())


class ZeroCountTests(FixCase):
    X = "../wt/scripts/x.py"

    def rowed(self, *rows):
        """demo with the closure rows `rows`, (command, expectation) each, from C11 on in place of C3; worked."""
        lines = "\n".join(f"- C{n} · run: `{command}` → {expect}" for n, (command, expect) in enumerate(rows, 11))
        path = self.dispatch(text=self.text(C3=lines))
        self.save({"scripts/x.py": "x = 2\n"})
        self.review()
        self.returned(RETURN + "".join(f"C{n} done\n" for n in range(11, 11 + len(rows))))
        return path

    def test_c_a_h3_a_count_of_zero_passes_with_and_without_backticks(self):
        out = self.closes(self.rowed((f"grep -c -e NEEDLE {self.X}", "0"), (f"grep -c -e NEEDLE {self.X}", "`0`")),
                          *JUDGED)
        for n in (11, 12):
            self.assertIn(f"C{n} · run · PASS · exit 1 · 0", out.splitlines())

    def test_every_other_answer_of_a_count_row_fails(self):
        none = "../wt/scripts/none.py"
        crash = f'python -c "print(0); raise SystemExit(1)" {self.X}'
        cases = (("C-b", f"grep -c -e x {self.X}", "0", "exit 0 · 1"),
                 ("C-c", f"grep -c -e NEEDLE {none}", "0", "exit 2 · "),
                 ("C-d", "grep -c -e NEEDLE ../wt/scripts", "0", "exit 2 · "),
                 ("C-e",f"grep -c -e NEEDLE {self.X} ../wt/scripts/y.py", "0", f"exit 1 · {self.X}:0"),
                 ("C-f", f"grep -n -e NEEDLE {self.X}", "0줄", "exit 1 · 0줄"),
                 ("C-l", crash, "0", "exit 1 · 0"),
                 ("C-q", f"grep -c -e NEEDLE {self.X}", "1", "exit 1 · 0"),
                 ("H5", f"grep -c -h -e NEEDLE {none} {self.X}", "0", "exit 2 · 0"))
        out = self.fails(self.rowed(*((command, expect) for _, command, expect, _ in cases)), len(cases))
        for n, (name, _, expect, got) in enumerate(cases, 11):
            with self.subTest(name=name):
                self.assertIn(f"\nC{n} · run · FAIL · expected {expect}, got {got}", out)


if __name__ == "__main__":
    unittest.main()
