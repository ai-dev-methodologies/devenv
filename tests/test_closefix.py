"""Tests for three places where `dispatch close` stops an order whose closure rows all pass: a branch rewritten after a
reseal, which still cannot be checked and now names the next step (RewrittenTests), a check that failed before the run
rows (EarlyFailureTests) and `grep -c` that counts 0 (ZeroCountTests).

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
from test_dispatch_check import RETURN, VERDICT, git  # noqa: E402

AS_USER = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
JUDGED = ("--judged", "C8")
SORTED = (*JUDGED, "--reason", "sorted by main", "--sorted")
ITEMS = "`tests/`(시험 폴더) ;"
C2 = "- C2 · run: `test -f ../wt/scripts/x.py` → exit 0"
FLAG_ROW = "- C2 · run: `python -c \"import sys; open(sys.argv[1], 'w').close()\" ../wt/tests/ran.flag` → exit 0"
C3 = "- C3 · grep0: `grep -rn NEEDLE ../wt/scripts` → 0줄"
BROKEN = "close: ../wt: cannot be checked (HEAD no longer holds the sealed commit "
REWROTE = ("a rebase, amend or reset rewrote the branch after the seal, or another branch is checked out in that tree; "
           "to take in the integration branch, merge it, never rebase; once the branch is rewritten, seal again with "
           "`dispatch order <order> --reseal <reason>`")  # up to here the text of before
NEXT_STEP = (", add the next commit on top (or confirm the branch with `--sorted <branch> --reason <text>`) and have "
             "the lane write its return again; a path outside the write list since the first seal still fails then. Or "
             "run its closure rows by hand, merge it by hand once they pass and give the order up with `dispatch close "
             "<order> --abandon --reason <text>`; a fix pass adds commits, it never rewrites them)")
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

    def resealed(self):
        """demo sealed, one commit of scripts/x.py, reviewed, resealed. The order path."""
        def build():
            path = self.dispatch()
            self.save({"scripts/x.py": "x = 2\n"})
            self.review()
            self.reseal(path)
            return path
        return self.stage("resealed", build)

    def fails(self, path, count, *lines, flags=JUDGED):
        """The close ends with `close: FAIL <count>`, prints each of `lines` whole and writes no marker."""
        out = self.refuses(path, flags=flags)
        for line in lines:
            self.assertIn(line, out.splitlines())
        self.assertEqual(f"close: FAIL {count}", out.splitlines()[-1], out)
        self.assertFalse(self.marker().exists())
        return out


class RewrittenTests(FixCase):
    def broken(self, path, sealed, flags=JUDGED):
        """The close fails on the tree alone, in the words of before, and then names the next step."""
        out = self.fails(path, 1, flags=flags)
        line = next((ln for ln in out.splitlines() if ln.startswith(BROKEN)), "")
        self.assertTrue(line.startswith(f"{BROKEN}{sealed[:12]}: {REWROTE}"), out)
        self.assertEqual(NEXT_STEP, line[len(f"{BROKEN}{sealed[:12]}: {REWROTE}"):])
        self.assertIn(f"C2 · run · FAIL · {NOT_RUN}", out.splitlines())

    def test_a1_an_amend_inside_the_write_list_cannot_be_checked(self):
        path = self.resealed()
        sealed = self.head(self.wt)
        self.save({"scripts/x.py": "x = 3\n"}, amend=True)
        self.returned()
        self.broken(path, sealed)
        self.broken(path, sealed, (*SORTED, "../wt"))  # no key confirms it

    def test_a1p_a1n_a_line_that_still_holds_the_seal_closes(self):
        path = self.resealed()
        self.save({"scripts/x.py": "x = 3\n"})
        self.returned()
        self.assertIn("close: main to sort: resealed: ", self.closes(path, *JUDGED))
        self.assertTrue(self.flag.exists())  # a line to sort is no failure: the run rows ran
        self.setUp()
        path = self.dispatch()  # never resealed: the seal holds none of the lane's commits
        self.save({"scripts/x.py": "x = 2\n"})
        self.save({"scripts/x.py": "x = 3\n"}, amend=True)
        self.review()
        self.returned()
        self.closes(path, *JUDGED)

    def test_what_a_rewrite_could_hide_never_closes(self):
        """Why a rewritten branch is not compared with the write list instead: the inputs the reviews of such a
        comparison named, H3, H4, H5, H8 and H10 of the second judgment, both M of the first review, and E7. The rewrite
        itself is an amend of the lane's last commit, but for the dropped commit."""
        y = self.wt / "scripts" / "y.py"
        third = self.tmp / "wt-third"

        def amend(**files):
            self.save({"scripts/x.py": "x = 3\n", **files}, amend=True)

        def new_branch_and_tree():
            git(self.top, "worktree", "add", "-q", "-b", "feat/third", str(third))

        def sibling():
            git(self.top, "worktree", "add", "-q", "--detach", str(third))

        def sibling_commit():
            self.save({"scripts/y.py": "y = 5\n"}, where=third)
            amend()

        def dirty(text="y = 6\n", where=y):
            where.write_text(text, encoding="utf-8")

        def mode():
            y.chmod(0o755)
            amend(**{"scripts/y.py": "y = 6\n"})

        def other_content_between():
            amend(**{"scripts/y.py": "y = 9\n"})
            self.save({"scripts/y.py": "y = 6\n"})

        def changed_and_put_back():
            kept = y.read_text(encoding="utf-8")
            self.save({"scripts/y.py": "y = 9\n"})
            self.save({"scripts/y.py": kept})

        def other_order():
            text = super(FixCase, self).text("other")
            line = next(ln for ln in text.splitlines() if ln.startswith("쓰기 목록:"))
            self.dispatch("other", text.replace(line, "쓰기 목록: (worktree `../wt` 안) `scripts/y.py` ; (엔진 저장소 안) "
                                                      "`.improve/engine/other-return.md`"))

        def dropped():
            git(self.wt, "reset", "-q", "--hard", "HEAD~2")
            self.save({"scripts/x.py": "x = 3\n"})

        def nothing():
            pass
        cases = (  # name, commits of the write list, before the first seal, between the seals, the rewrite
            ("H3: a branch and a worktree added between the seals", 1, nothing, new_branch_and_tree, amend),
            ("H4: another worktree changed between the seals", 1, sibling,
             lambda: dirty(where=third / "scripts" / "y.py"), amend),
            ("H5: a commit in a detached worktree after the reseal", 1, sibling, nothing, sibling_commit),
            ("H8: the mode of a path dirty at both seals", 1, dirty, nothing, mode),
            ("H10: a path dirty at both seals, changed and put back", 2, dirty, nothing, other_content_between),
            ("M: a path changed and put back between the seals", 1, nothing, changed_and_put_back, amend),
            ("M: a commit of another open order dropped", 1, other_order,
             lambda: self.save({"scripts/y.py": "y = 5\n"}), dropped),
            ("E7: a path outside in an earlier commit", 1, nothing, lambda: self.save({"scripts/y.py": "y = 5\n"}),
             amend),
        )
        for name, commits, before, between, rewrite in cases:
            with self.subTest(name=name):
                self.setUp()
                before()
                path = self.dispatch(text=self.text(commits=commits))
                between()
                self.save({"scripts/x.py": "x = 2\n"})
                self.review()
                self.reseal(path)
                sealed = self.head(self.wt)
                rewrite()
                self.returned()
                self.broken(path, sealed)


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
