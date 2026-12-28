"""Tests for the run rows `dispatch_check.py close` keeps and takes again, and for the close that reads everything once
more by itself when an engine merge moved the main worktree while its rows ran (closerun-keep).

The sandbox is the one of tests/test_dispatch_merge.py: `demo` on the linked worktree ../wt, `other` closed on
../wt-other and not merged. demo's row C2 runs tests/move.py of ../wt through `uv run`. That script counts its runs in
`ran.txt` outside the trees, does what `during.json` there says the first time it runs, prints `print.txt`, and exits 1
while `fail` (there) or `.improve/fail` (in ../wt, where git ignores it) exists.

`turn` pins the exit code and how often C2 ran in all, which are the same before and after this unit but for the closes
it is about; the lines only the new close prints are checked after that (`says`).
"""
import json
import os
import shutil
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dispatch_check import RETURN, SCRIPT, git  # noqa: E402
from test_dispatch_merge import MergeCase  # noqa: E402

ROW = "`uv run --no-project --directory ../wt python tests/move.py`"
AGAIN = "everything was read again"
NOT_AGAIN = "close: main to sort: not read again: "
UNSTABLE = "unstable test_x.py: failed beside other files, passed alone"
FIRST = ("--timeout", "60")  # a close with C8 not judged: it fails on C8 alone
HAND = ("git", "merge", "--no-ff", "-q", "-m", "hand", "feat/other")


class KeepCase(MergeCase):
    def setUp(self):
        super().setUp()
        self.mark, self.kept = self.tmp / "ran.txt", self.seals / "run-rows.jsonl"

    def built(self, name="lane", edit=None, more=(), ret=RETURN):
        """demo's order path: demo sealed (its text through `edit`), then `other` and the orders of `more` ({name: (its
        text, the file it commits before it closes, or None: it stays open)}); `other` and those with a file closed,
        none merged; demo committed, returned and reviewed."""
        def build():
            (self.wt / "tests" / "move.py").write_text(textwrap.dedent(f"""
                import json, subprocess, sys
                from pathlib import Path
                out = Path({str(self.tmp)!r})
                mark, during, say = out / "ran.txt", out / "during.json", out / "print.txt"
                ran = len(mark.read_text()) if mark.exists() else 0
                mark.write_text("x" * (ran + 1))
                for step in json.loads(during.read_text()) if ran == 0 and during.exists() else ():
                    subprocess.run(step, check=True, capture_output=True, cwd={str(self.top)!r})
                print(say.read_text() if say.exists() else "")
                sys.exit(int((out / "fail").exists() or Path(".improve/fail").exists()))
                """), encoding="utf-8")
            git(self.wt, "add", "tests/move.py")
            self.commit(self.wt, "row script")
            text = self.text().replace("`test -f ../wt/scripts/x.py`", ROW).replace(
                " ; (엔진 저장소 안)", " · 브랜치 `feat/x`(커밋 1개) ; (엔진 저장소 안)")
            self.assertIn(ROW, text)
            lanes = {"other": (self.lane_text("other", "`scripts/y.py`"), "scripts/y.py"), **dict(more)}
            trees = {n: self.lane_tree(n) for n in lanes}
            path = self.dispatch(text=edit(text) if edit else text)
            orders = {n: self.dispatch(n, lane) for n, (lane, _) in lanes.items()}
            for n, (_, rel) in lanes.items():
                if rel:
                    self.put(trees[n], {rel: "y = 5\n"})
                    self.finish(n, orders[n])
            self.work(ret=ret)
            self.commit(self.wt, "the work")
            self.review()
            return path
        return self.stage(name, build)

    def registered(self):
        """The registry row of `other`, which a reseal of demo asks for."""
        with self.registry.open("a", encoding="utf-8") as fh:
            fh.write("| other | Completed | x |\n")

    def without_uv(self):
        return self.built("no-uv", edit=lambda text: text.replace(ROW, "`python ../wt/tests/move.py`"))

    def during(self, *steps):
        """What the first run of C2 does in the main worktree, one argument list each."""
        (self.tmp / "during.json").write_text(json.dumps(steps), encoding="utf-8")

    def engine_call(self, *args):
        return [sys.executable, str(SCRIPT), *args, "--home", str(self.home)]

    def engine_merge(self, name="other"):
        return self.engine_call("merge", str(self.area / f"{name}-order.md"))

    def append(self, path, text):
        return [sys.executable, "-c", f"open({str(path)!r}, 'a', encoding='utf-8').write({text!r})"]

    def ran(self):
        return len(self.mark.read_text(encoding="utf-8")) if self.mark.exists() else 0

    def turn(self, path, code, ran, *flags):
        """One close (`--judged C8` without `flags`): its exit code and the runs of C2 so far, all closes counted."""
        proc = self.close(path, *(flags or ("--judged", "C8")))
        out = proc.stdout + proc.stderr
        self.assertEqual((code, ran), (proc.returncode, self.ran()), out)
        self.assertNotIn("Traceback", out)
        return proc.stdout

    def inside(self, path, dc, code, ran):
        """The same in this process, with the engine `dc` a test changed."""
        got, lines = dc.close(path, self.home, {"C8"}, False, 60)
        out = "\n".join(lines)
        self.assertEqual((code, ran), (got, self.ran()), out)
        return out

    def says(self, out, *needles):
        for needle in needles:
            self.assertIn(needle, out, "a line of the new close")

    @staticmethod
    def row(out, n=2):
        return next(ln for ln in out.splitlines() if ln.startswith(f"C{n} · "))

    def path_is(self, value):
        patch = mock.patch.dict(os.environ, PATH=value)
        patch.start()
        self.addCleanup(patch.stop)

    def program(self, name, text):
        """The folder of a program `name` that does the shell lines `text`."""
        folder = self.tmp / "bin"
        folder.mkdir(exist_ok=True)
        (folder / name).write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8")
        (folder / name).chmod(0o755)
        return folder


class ReadAgainTests(KeepCase):
    """A tree of the write list moves while C2 runs."""

    MOVED = "close: .: HEAD moved during the close ("

    def test_an_engine_merge_is_closed_by_one_more_read(self):  # a1
        path = self.built()
        self.during(self.engine_merge())
        out = self.turn(path, 0, 1)
        self.says(out, AGAIN, ", not run again")
        for rest in self.lines():
            self.assertTrue(self.auto(out, rest), out)
        self.assertEqual("close: PASS", out.splitlines()[-1])
        self.assertTrue(self.marker().exists())
        self.assertFalse((self.seals / "demo.close-fail").exists())  # the first read is no failed close

    def test_one_merge_before_the_close_and_one_during_it(self):  # a5
        path = self.built("third", more={"third": (self.lane_text("third", "`scripts/z.py`"), "scripts/z.py")})
        self.merges(self.area / "other-order.md")
        self.during(self.engine_merge("third"))
        out = self.turn(path, 0, 1)
        self.says(out, AGAIN)
        self.assertTrue(self.auto(out, ".: scripts/y.py changed outside the write list"), out)
        self.assertTrue(self.auto(out, ".: scripts/z.py changed outside the write list", "third"), out)
        self.assertTrue(self.auto(out, self.lines()[0], "third"), out)

    def test_a_merge_by_hand_fails(self):  # a2
        path = self.built()
        self.during(HAND)
        out = self.turn(path, 6, 1)
        self.assertIn(self.MOVED, out)
        self.assertFalse(self.marker().exists())
        self.says(out, *[f"close: {rest}" for rest in self.lines()])

    def test_a_merge_by_hand_that_another_open_order_names_fails(self):
        """The second read shows what it brought as `other open order` lines, no failure: it is no engine merge."""
        text = self.lane_text("keeper", "`scripts/k.py`").replace(
            "`.improve/engine/keeper-return.md`",
            f"`.improve/engine/keeper-return.md` · `scripts/y.py` · 브랜치 `{self.main}`(합치기 1개)")
        path = self.built("keeper", more={"keeper": (text, None)})
        self.during(HAND)
        out = self.turn(path, 6, 1)
        self.assertIn(self.MOVED, out)
        self.says(out, "close: other open order keeper: ", "is not an engine merge")

    def test_a_merge_by_hand_of_a_path_of_the_write_list_fails(self):
        git(self.top, "checkout", "-q", "-b", "side")
        self.put(self.top, {"docs/n.md": "n\n"}, "side")
        git(self.top, "checkout", "-q", self.main)
        path = self.built("side", edit=lambda text: text.replace(
            "`.improve/engine/demo-return.md`", "`.improve/engine/demo-return.md` · `docs/n.md`"))
        self.during([*HAND[:-1], "side"])
        out = self.turn(path, 6, 1)
        self.assertIn(self.MOVED, out)
        self.assertNotIn("docs/n.md changed", out)

    def sorted_close(self, step):
        """A key given before the merge would confirm what the main session has not seen."""
        path, flags = self.built(), ("--judged", "C8", "--sorted", f".,{self.main}", "--reason", "r")
        self.during(step)
        out = self.turn(path, 6, 1, *flags)
        self.assertIn(self.MOVED, out)
        self.assertNotIn(AGAIN, out)
        self.assertNotIn("CONFIRMED (--sorted)", out)
        self.says(out, "then close it again with the same command", f"{NOT_AGAIN}--sorted was given")
        self.says(self.turn(path, 0, 1, *flags), "close: CONFIRMED (--sorted): ", ", not run again")

    def test_a_merge_by_hand_with_sorted_keys_fails(self):
        self.sorted_close(HAND)

    def test_an_engine_merge_with_sorted_keys_fails(self):
        self.sorted_close(self.engine_merge())

    def test_a_commit_in_the_tree_of_the_order_fails(self):  # a3
        path = self.built()
        self.during(["git", "-C", str(self.wt), "commit", "-q", "--allow-empty", "-m", "x"])
        out = self.turn(path, 6, 1)
        self.assertIn("close: ../wt: HEAD moved during the close (", out)
        self.assertNotIn(AGAIN, out)
        self.says(out, f"{NOT_AGAIN}the tree of the order moved")

    def test_a_commit_in_the_tree_of_the_order_after_its_python_row_was_kept_fails(self):
        """The git row runs after the python row here, and the commit lands while it runs."""
        def order(text):
            first, second = "`git -C ../wt branch --show-current` → `feat/x`", f"{ROW} → exit 0"
            return text.replace(second, "<2>").replace(first, second).replace("<2>", first)
        path, dc, done = self.built("swapped", edit=order), self.engine(), []
        real = dc.run_command

        def committing(tokens, *rest):
            if "branch" in tokens and not done:
                done.append(1)
                git(self.wt, "commit", "-q", "--allow-empty", "-m", "x")
            return real(tokens, *rest)
        with mock.patch.object(dc, "run_command", committing):
            out = self.inside(path, dc, 6, 1)
        self.assertTrue(done)
        self.assertIn("close: ../wt: HEAD moved during the close (", out)
        self.assertNotIn(AGAIN, out)
        self.says(out, "close: kept: C1:", f"{NOT_AGAIN}the tree of the order moved")

    def test_a_failed_row_is_no_reason_to_read_again(self):  # a4
        path = self.built()
        self.during(self.engine_merge())
        (self.tmp / "fail").touch()
        out = self.turn(path, 6, 1)
        self.assertIn("C2 · run · FAIL · expected exit 0, got exit 1", out)
        self.assertNotIn(AGAIN, out)
        self.assertFalse(self.kept.exists())
        self.says(out, f"{NOT_AGAIN}C2 did not pass")

    def test_a_row_the_main_session_did_not_judge_is_no_reason_to_read_again(self):
        path = self.built()
        self.during(self.engine_merge())
        out = self.turn(path, 6, 1, *FIRST)
        self.assertEqual("close: FAIL 2", out.splitlines()[-1])
        self.assertNotIn(AGAIN, out)
        self.says(out, f"{NOT_AGAIN}C8 did not pass")

    def test_a_python_row_not_kept_is_no_reason_to_read_again(self):
        path = self.without_uv()
        self.during(self.engine_merge())
        out = self.turn(path, 6, 1)
        self.assertNotIn(AGAIN, out)
        self.says(out, f"{NOT_AGAIN}C2 is not kept")

    def test_a_reseal_during_the_close_is_not_read_again(self):
        path = self.built()
        self.registered()
        self.during(self.engine_merge(), self.engine_call("order", str(path), "--reseal", "during the close"))
        out = self.turn(path, 6, 1)
        self.assertEqual(2, len(json.loads((self.seals / "demo.json").read_text(encoding="utf-8"))["entries"]))
        self.assertNotIn(AGAIN, out)
        self.says(out, f"{NOT_AGAIN}the order or its seal changed")

    def test_an_order_changed_during_the_close_is_not_read_again(self):
        path = self.built()
        self.during(self.engine_merge(), self.append(path, "\n## 발주 뒤 변경\n\n- x\n"))
        out = self.turn(path, 6, 1, "--judged", "C8", "--order-amended")
        self.assertIn("## 발주 뒤 변경", path.read_text(encoding="utf-8"))
        self.assertNotIn(AGAIN, out)
        self.says(out, f"{NOT_AGAIN}the order or its seal changed")

    def test_a_tree_that_moves_in_the_second_read_too_fails(self):
        """One more read, never a third: a commit lands while the git row of the second read runs."""
        path, dc, seen = self.built(), self.engine(), []
        self.during(self.engine_merge())
        real = dc.run_command

        def committing(tokens, *rest):
            if "branch" in tokens:
                seen.append(1)
                if len(seen) == 2:
                    git(self.top, "commit", "-q", "--allow-empty", "-m", "once more")
            return real(tokens, *rest)
        with mock.patch.object(dc, "run_command", committing):
            out = self.inside(path, dc, 6, 1)
        self.assertIn(self.MOVED, out)
        self.says(out, AGAIN, f"{NOT_AGAIN}this was the second read")
        self.assertEqual(2, len(seen))

    def test_a_registry_row_written_during_the_close_changes_nothing(self):
        path = self.built()
        self.during(self.append(self.registry, "| other | Completed | x |\n"))
        out = self.turn(path, 0, 1)
        self.assertIn("| other |", self.registry.read_text(encoding="utf-8"))
        self.assertNotIn(AGAIN, out)


class KeptRowTests(KeepCase):
    """Two closes of one order; the first fails on C8 alone unless a test says otherwise."""

    DIRTY = "C2 is not kept for the next close (../wt has changes not committed or files not tracked)"

    def test_a_row_that_passed_is_not_run_again(self):  # b1
        path = self.built()
        first = self.turn(path, 6, 1, *FIRST)
        out = self.turn(path, 0, 1)
        self.assertEqual("C2 · run · PASS · exit 0", self.row(first))
        self.says(first, "close: kept: C2:")
        self.assertRegex(self.row(out), "^C2 · run · PASS · exit 0 · passed at " + self.head(self.wt)[:12] +
                         " on [0-9TZ:-]{20}, not run again$")
        self.assertEqual("C1 · run · PASS · exit 0 · feat/x", self.row(out, 1))  # the git row ran
        self.assertNotIn("close: kept:", out)

    def test_an_untracked_file_runs_it_again(self):  # b2
        path = self.built()
        self.turn(path, 6, 1, *FIRST)
        (self.wt / "tests" / "new.txt").write_text("n\n", encoding="utf-8")
        self.says(self.turn(path, 0, 2), self.DIRTY)

    def test_a_failed_run_is_run_again(self):  # b3
        path = self.built()
        (self.tmp / "fail").touch()
        self.turn(path, 6, 1)
        (self.tmp / "fail").unlink()
        self.assertIn("C2 · run · PASS · exit 0", self.turn(path, 0, 2).splitlines())

    def test_a_new_commit_runs_it_again(self):  # b4
        path = self.built()
        self.turn(path, 6, 1, *FIRST)
        git(self.wt, "commit", "-q", "--allow-empty", "-m", "fix pass")
        self.turn(path, 0, 2, "--judged", "C8", "--sorted", "feat/x", "--reason", "fix")

    def test_a_line_changed_by_hand_runs_it_again(self):  # b5
        path = self.built()
        self.turn(path, 6, 1, *FIRST)
        kept = self.kept.read_text(encoding="utf-8") if self.kept.exists() else ""
        if kept:
            self.kept.write_text(kept.replace('"exit 0"', '"exit 0 "', 1), encoding="utf-8")
        self.turn(path, 0, 2)
        self.says(kept, '"detail": "exit 0"')

    def test_another_form_of_command_runs_again(self):  # b6
        path = self.without_uv()
        first = self.turn(path, 6, 1, *FIRST)
        self.turn(path, 0, 2)
        self.says(first, "C2 is not kept for the next close (only `uv run")

    def aged(self, hours):
        path = self.built()
        self.turn(path, 6, 1, *FIRST)
        if self.kept.exists():
            self.records = self.kept
            [rec] = self.saved()
            rec["made_ns"] -= hours * 3600 * 10**9
            self.save([rec])
        return path

    def test_a_line_of_25_hours_ago_runs_it_again(self):  # b7
        self.turn(self.aged(25), 0, 2)
        self.assertTrue(self.kept.exists(), "a line of the new close")

    def test_a_line_of_23_hours_ago_stands(self):  # b8
        self.turn(self.aged(23), 0, 1)

    def test_a_line_from_later_than_now_runs_it_again(self):
        self.turn(self.aged(-1), 0, 2)

    def test_a_command_that_names_a_place_outside_the_tree_runs_again(self):
        path = self.built("outside", edit=lambda text: text.replace("tests/move.py`", "tests/move.py ../wt/tests`"))
        first = self.turn(path, 6, 1, *FIRST)
        self.turn(path, 0, 2)
        self.says(first, "C2 is not kept for the next close (the command names a place outside")

    def test_an_order_sealed_again_runs_it_again(self):
        path = self.built()
        self.turn(path, 6, 1, *FIRST)
        self.registered()
        self.passes(path, "--reseal", "again")
        (self.area / "demo-return.md").write_text(RETURN, encoding="utf-8")
        self.turn(path, 0, 2, "--judged", "C8", "--sorted", "feat/x,../wt", "--reason", "same commit")

    def test_a_row_that_leans_on_an_ignored_file_is_not_run_again(self):
        """The limit README names: git tells the close nothing about a file it ignores."""
        path = self.built()
        self.turn(path, 6, 1, *FIRST)
        (self.wt / ".improve").mkdir(exist_ok=True)
        (self.wt / ".improve" / "fail").touch()
        self.turn(path, 0, 1)

    def test_a_row_of_another_text_does_not_take_it(self):
        row = f"- C2 · run: {ROW} → exit 0"
        both = f"{row}\n- C9 · run: {ROW[:-1]} again` → exit 0"
        path = self.built("two", edit=lambda text: text.replace(row, both),
                          ret=RETURN.replace("C4 PASS\n", "C4 PASS\nC9 PASS\n"))
        first = self.turn(path, 6, 2, *FIRST)
        self.assertEqual("C9 · run · PASS · exit 0", self.row(first, 9))
        self.says(first, "close: kept: C2, C9:")

    def test_another_version_of_a_tool_runs_it_again(self):
        path, version = self.built(), self.tmp / "version"
        folder = self.program("uv", f'[ "$1" = --version ] && exec cat "{version}"\nexec "{shutil.which("uv")}" "$@"')
        self.path_is(f"{folder}{os.pathsep}{os.environ['PATH']}")
        version.write_text("uv 1\n", encoding="utf-8")
        self.turn(path, 6, 1, *FIRST)
        version.write_text("uv 2\n", encoding="utf-8")
        self.turn(path, 0, 2)

    def test_a_row_that_left_a_file_in_the_tree_is_not_kept(self):
        path, left = self.built(), self.wt / "tests" / "left.txt"
        self.during(self.append(left, "x"))
        first = self.turn(path, 6, 1, *FIRST)
        left.unlink()
        self.turn(path, 0, 2)
        self.says(first, self.DIRTY)

    def test_without_uv_the_row_cannot_run(self):
        path = self.built()
        folder = self.program("git", f'exec "{shutil.which("git")}" "$@"')
        short = os.pathsep.join((str(folder), "/usr/bin", "/bin"))
        if shutil.which("uv", path=short):
            self.skipTest("uv is in /usr/bin or /bin")
        self.path_is(short)
        self.assertIn("C2 · run · FAIL · cannot run (FileNotFoundError)", self.turn(path, 6, 0))

    def test_a_tool_whose_version_cannot_be_asked_keeps_no_row(self):
        path, dc = self.built(), self.engine()
        real = dc.run_command

        def without(tokens, *rest):
            if tokens[1:] == ["--version"]:
                raise FileNotFoundError(tokens[0])
            return real(tokens, *rest)
        with mock.patch.object(dc, "run_command", without):
            out = self.inside(path, dc, 0, 1)
        self.assertFalse(self.kept.exists())
        self.says(out, "C2 is not kept for the next close (the version of a tool cannot be read)")

    def test_a_line_that_cannot_be_written_is_told(self):
        path = self.built()
        self.kept.mkdir()
        self.says(self.turn(path, 0, 1), "C2 is not kept for the next close (its record: not a regular file)")

    def test_a_dry_run_takes_no_kept_row(self):
        path = self.built()
        self.turn(path, 6, 1, *FIRST)
        self.assertEqual("C2 · run · FAIL · not run: dry run",
                         self.row(self.turn(path, 0, 1, "--judged", "C8", "--dry-run")))

    def test_the_words_that_name_a_place_outside_the_tree(self):
        dc = self.engine()
        self.assertTrue(hasattr(dc, "OUTSIDE"), "a line of the new close")
        for word in ("..", "../x", "a/../../b", "/x", "~", "~/x", "a~b", "--root=/x", "--root=../x", "-I/x", "a:/x",
                     "http://host/x", "C:\\x", "open('/x')"):
            self.assertTrue(dc.OUTSIDE.search(word), word)
        for word in ("", ".", "tests/a.py", "./a", "--root=a/b", "test_*.py", "-m", "--only", "a.b", "a-b/c", "x//y"):
            self.assertFalse(dc.OUTSIDE.search(word), word)


class UnstableTests(KeepCase):
    """`unstable <file>: ...`, the line scripts/test_runner.py prints for a file that failed beside others only."""

    def told(self, path, text):
        (self.tmp / "print.txt").write_text(text, encoding="utf-8")
        return path

    def shown(self, out):
        self.assertTrue(self.row(out).startswith(f"C2 · run · PASS · exit 0 · {UNSTABLE}"), out)
        self.assertEqual(1, out.splitlines().count("close: main to sort: unstable: test_x.py"), out)
        self.assertEqual(["test_x.py"], json.loads(self.marker().read_text(encoding="utf-8")).get("unstable"))

    def test_a_close_shows_it_in_three_places(self):
        self.shown(self.turn(self.told(self.built(), f"files 2/2\n{UNSTABLE}\nunstable 1\n"), 0, 1))

    def test_a_close_that_takes_the_kept_row_shows_it_too(self):
        path = self.told(self.built(), UNSTABLE)
        self.says(self.turn(path, 6, 1, *FIRST), "close: main to sort: unstable: test_x.py\n")
        out = self.turn(path, 0, 1)
        self.shown(out)
        self.assertIn(", not run again", self.row(out))

    def test_a_close_that_reads_again_by_itself_shows_it_too(self):
        path = self.told(self.built(), UNSTABLE)
        self.during(self.engine_merge())
        out = self.turn(path, 0, 1)
        self.assertIn(AGAIN, out)
        self.shown(out)

    def test_a_close_without_it_writes_no_key(self):
        self.turn(self.built(), 0, 1)
        self.assertNotIn("unstable", json.loads(self.marker().read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
