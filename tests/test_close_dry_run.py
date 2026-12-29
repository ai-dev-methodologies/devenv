"""Tests for `dispatch_check.py close <order file> --dry-run`: the closing check without its run, grep0 and files0 rows.

Each case builds the closing sandbox of tests/test_dispatch_check.py (CloseCase: a git repository with an ignored
improve layer, a linked worktree `../wt` on branch `feat/x`, an order written from tests/fixtures/dispatch/close.md),
with one change: closure row C2 creates the file `../wt/made.flag`, so a row that ran leaves a trace. The cases that
compare `--dry-run` with the real close run the dry run first (it writes nothing) and the real close after it in the
same repository: a linked worktree and the seal both hold absolute paths, so a copy of the repository elsewhere
would not be the same state.
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dispatch_check as base  # noqa: E402  the sandbox helpers; its test classes are not imported
import test_dispatch_merge as merge  # noqa: E402  MergeCase (mergerec), likewise

ROW_LINE = re.compile(r"^C\d+ · ")
RAN_KINDS = ("run", "grep0", "files0")
FLAG_ROW = "- C2 · run: `python -c \"import sys; open(sys.argv[1], 'w').close()\" ../wt/made.flag` → exit 0"
VERDICT_H1 = "# verdict\nH 1 · M 0 · L 0\n"


def snapshot(root: Path) -> dict:
    """Every file under `root` by relative name, with its bytes; the git folders and the linked worktree's `.git`
    file are left out (git may touch them when it only reads)."""
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and ".git" not in p.relative_to(root).parts}


def failure_lines(stdout: str, sandbox=None) -> list:
    """The lines that are neither a closure row line nor the last (verdict) line, in the order printed. With a
    `sandbox`, its folder name is replaced, so two sandboxes in the same state print the same lines."""
    text = stdout.replace(str(sandbox.tmp), "<tmp>") if sandbox else stdout
    return [ln for ln in text.splitlines()[:-1] if not ROW_LINE.match(ln)]


class DryCase(base.CloseCase):
    def text(self, name="demo"):
        text = super().text(name)
        old = "- C2 · run: `test -f ../wt/scripts/x.py` → exit 0"
        self.assertIn(old, text)
        return text.replace(old, FLAG_ROW)

    @property
    def flag(self):
        return self.wt / "made.flag"

    @property
    def state(self):
        return self.top / ".improve"

    def files(self):
        """The whole sandbox but for its git folders."""
        return snapshot(self.tmp)

    def fresh(self):
        """Another sandbox of the same kind (the case that needs two repositories in the same state)."""
        other = type(self)(self._testMethodName)
        other.setUp()
        self.addCleanup(other.doCleanups)
        return other

    def dry(self, path, *flags):
        return self.close(path, "--dry-run", *flags)

    def rows_not_run(self, path):
        """k, counted from the order's own text: its run, grep0 and files0 rows."""
        text = Path(path).read_text(encoding="utf-8")
        return len(re.findall(rf"^- C\d+ · (?:{'|'.join(RAN_KINDS)}):", text, re.M))


class DryRunTests(DryCase):
    def test_dry_run_passes_without_running_rows_or_writing_state(self):
        path = self.ready()
        before = self.files()
        k = self.rows_not_run(path)
        self.assertEqual(4, k)
        proc = self.dry(path, "--judged", "C8")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual(f"close: DRY-RUN PASS ({k} rows not run)", lines[-1])
        for n in (1, 2, 3, 4):
            kind = ("run", "run", "grep0", "files0")[n - 1]
            self.assertIn(f"C{n} · {kind} · FAIL · not run: dry run", lines)
        for line in ("C5 · verdict · PASS", "C6 · verdict · PASS", "C7 · registry · PASS"):
            self.assertTrue(any(ln.startswith(line) for ln in lines), proc.stdout)
        self.assertIn("C8 · 판단 · CONFIRMED · main confirmed (--judged)", lines)
        self.assertFalse(any(ln.startswith(("close: next:", "close: PASS", "close: FAIL")) for ln in lines), proc.stdout)
        self.assertFalse(self.flag.exists(), "the row command ran")
        self.assertFalse(self.marker().exists())
        self.assertEqual(before, self.files())
        self.assertEqual([], sorted(p.name for p in self.state.rglob("*.closed")))
        self.assertEqual([], sorted(p.name for p in self.state.rglob("*close-fail*")))

    def test_dry_run_counts_the_rows_not_run(self):
        text = self.text("few")
        head, tail = text.split("## 종결 조건\n\n", 1)
        rows = ("- C1 · run: `git -C ../wt branch --show-current` → `feat/x`\n"
                "- C2 · run: `test -f ../wt/scripts/x.py` → exit 0\n"
                "- C3 · 판단: a → 메인 확인\n"
                "- C4 · 판단: b → 메인 확인\n")
        text = head + "## 종결 조건\n\n" + rows + "- C5 ·" + tail.split("- C5 ·", 1)[1]
        path = self.dispatch("few", text)
        self.work("few")
        self.review("few")
        self.assertEqual(2, self.rows_not_run(path))
        proc = self.dry(path, "--judged", "C3,C4,C8")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual("close: DRY-RUN PASS (2 rows not run)", proc.stdout.splitlines()[-1])

    def test_dry_run_reports_the_same_failures_as_close(self):
        def missing_return_line(env):
            (env.area / "demo-return.md").write_text(base.RETURN.replace("C3 PASS\n", ""), encoding="utf-8")

        def order_changed(env):
            path = env.area / "demo-order.md"
            path.write_text(path.read_text(encoding="utf-8").replace("견본 종결 검사가", "다른 검사가"), encoding="utf-8")

        def file_outside_write_list(env):
            (env.wt / "scripts" / "y.py").write_text("y = 2\n", encoding="utf-8")

        cases = (
            ("close: return lacks C3", missing_return_line, None),
            ("close: .improve/engine/demo-order.md changed after dispatch (고정)", order_changed,
             "not run: the order changed after dispatch"),
            ("close: ../wt: scripts/y.py changed outside the write list", file_outside_write_list, None),
        )
        for needle, change, not_run in cases:
            with self.subTest(needle=needle):
                env, twin = self.fresh(), self.fresh()  # two sandboxes in the same state: dry run, real close
                path, twin_path = env.ready(), twin.ready()
                change(env)
                change(twin)
                before = env.files()
                dry = env.dry(path, "--judged", "C8")
                self.assertEqual(before, env.files(), "the dry run wrote a file")
                real = twin.close(twin_path, "--judged", "C8")
                self.assertEqual(6, dry.returncode, dry.stdout + dry.stderr)
                self.assertEqual(6, real.returncode, real.stdout + real.stderr)
                self.assertIn(needle, dry.stdout.splitlines())
                self.assertTrue(failure_lines(real.stdout, twin))
                self.assertEqual(failure_lines(real.stdout, twin), failure_lines(dry.stdout, env))
                self.assertEqual("close: DRY-RUN FAIL 1 (4 rows not run)", dry.stdout.splitlines()[-1])
                if not_run:  # the reason an earlier check gave stays the row's reason
                    self.assertIn(f"C1 · run · FAIL · {not_run}", dry.stdout.splitlines())
                    self.assertIn(f"C1 · run · FAIL · {not_run}", real.stdout.splitlines())
                    self.assertEqual("close: FAIL 5", real.stdout.splitlines()[-1])  # a real close counts the 4 rows
                else:
                    self.assertIn("C1 · run · FAIL · not run: dry run", dry.stdout.splitlines())
                    self.assertEqual("close: FAIL 1", real.stdout.splitlines()[-1])
                self.assertFalse(env.marker().exists())

    def test_dry_run_judges_verdict_rows(self):
        for first, judge, row, fails in ((base.VERDICT, VERDICT_H1, "C6", True), (VERDICT_H1, base.VERDICT, "C5", True),
                                         (base.VERDICT, base.VERDICT, None, False)):
            with self.subTest(first=first[-16:], judge=judge[-16:]):
                env = self.fresh()
                path = env.dispatch()
                env.work()
                env.review(first=first, judge=judge)
                proc = env.dry(path, "--judged", "C8")
                lines = proc.stdout.splitlines()
                if fails:
                    self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
                    self.assertTrue(any(ln.startswith(f"{row} · verdict · FAIL · ") and ln.endswith(": H 1")
                                        for ln in lines), proc.stdout)
                    self.assertEqual("close: DRY-RUN FAIL 1 (4 rows not run)", lines[-1])
                else:
                    self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                    self.assertTrue(any(ln.startswith("C5 · verdict · PASS · ") and ln.endswith(": H 0 (round 1 in the ledger)")
                                        for ln in lines), proc.stdout)
                    self.assertTrue(any(ln.startswith("C6 · verdict · PASS · ") for ln in lines), proc.stdout)
                    self.assertEqual("close: DRY-RUN PASS (4 rows not run)", lines[-1])

    def test_dry_run_leaves_close_unchanged(self):
        path = self.ready()
        proc = self.dry(path, "--judged", "C8")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertFalse(self.flag.exists())
        self.assertFalse(self.marker().exists())
        real = self.close(path, "--judged", "C8")
        self.assertEqual(0, real.returncode, real.stdout + real.stderr)
        self.assertTrue(self.flag.is_file(), "the real close did not run the rows")
        self.assertTrue(self.marker().is_file())
        for n, kind in ((1, "run"), (2, "run"), (3, "grep0"), (4, "files0")):
            self.assertIn(f"C{n} · {kind} · PASS", real.stdout)
        self.assertEqual("close: PASS", real.stdout.splitlines()[-1])
        self.assertNotIn("DRY-RUN", real.stdout)
        other = self.fresh()  # the same state, never dry-run
        other_path = other.ready()
        plain = other.close(other_path, "--judged", "C8")
        self.assertEqual(0, plain.returncode, plain.stdout + plain.stderr)
        self.assertEqual(plain.stdout.replace(str(other.top), "<top>"), real.stdout.replace(str(self.top), "<top>"))

    def test_dry_run_with_abandon_is_a_usage_error(self):
        path = self.dispatch()
        before = self.files()
        proc = self.close(path, "--dry-run", "--abandon", "--reason", "gave up")
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual("", proc.stdout)
        self.assertTrue(proc.stderr.startswith("usage: dispatch_check.py"), proc.stderr)
        self.assertFalse(self.marker().exists())
        self.assertEqual(before, self.files())
        self.assertEqual(0, self.close(path, "--abandon", "--reason", "gave up").returncode)  # abandon alone works

    def test_close_refuses_the_order_only_option(self):
        path = self.dispatch()
        before = self.files()
        for flags in (("--reseal", "why"), ("--dry-run", "--reseal", "why")):
            with self.subTest(flags=flags):
                proc = self.close(path, *flags)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertEqual("", proc.stdout)
                self.assertTrue(proc.stderr.startswith("usage: dispatch_check.py"), proc.stderr)
                self.assertEqual(before, self.files())
        self.assertFalse(self.marker().exists())

    def test_dry_run_on_a_path_that_is_no_order_ends_with_the_dry_run_line(self):
        def wrong_name(env):
            path = env.area / "demo.md"
            path.write_text(env.text(), encoding="utf-8")
            return path

        def no_area_folder(env):
            return env.edited("영역: engine", "영역: nowhere")

        for make in (wrong_name, no_area_folder):
            with self.subTest(case=make.__name__):
                path = make(self)
                before = self.files()
                dry = self.dry(path, "--judged", "C8")
                real = self.close(path, "--judged", "C8")
                self.assertEqual(6, dry.returncode, dry.stdout + dry.stderr)
                self.assertEqual(6, real.returncode, real.stdout + real.stderr)
                n = len(real.stdout.splitlines()) - 1
                self.assertGreater(n, 0)
                self.assertEqual(f"close: DRY-RUN FAIL {n} (0 rows not run)", dry.stdout.splitlines()[-1])
                self.assertEqual(f"close: FAIL {n}", real.stdout.splitlines()[-1])
                self.assertEqual(real.stdout.splitlines()[:-1], dry.stdout.splitlines()[:-1])
                self.assertEqual(before, self.files())

    def test_dry_run_prints_the_lines_in_the_order_close_does(self):
        flags = ("--judged", "C8", "--sorted", "../wt:scripts/y.py", "--reason", "sorted by main")

        def build(env):
            (env.area / "other-order.md").write_text("# other\n", encoding="utf-8")  # there at the seal
            path = env.ready()
            (env.area / "other-return.md").write_text("x\n", encoding="utf-8")  # a line to sort
            (env.area / "demo-return.md").write_text(base.RETURN.replace("C3 PASS\n", ""), encoding="utf-8")
            (env.wt / "scripts" / "y.py").write_text("y = 2\n", encoding="utf-8")  # confirmed by --sorted
            return path

        env, twin = self.fresh(), self.fresh()
        dry = env.dry(build(env), *flags)
        real = twin.close(build(twin), *flags)
        self.assertEqual(6, dry.returncode, dry.stdout + dry.stderr)
        self.assertEqual(6, real.returncode, real.stdout + real.stderr)
        self.assertEqual(failure_lines(real.stdout, twin), failure_lines(dry.stdout, env))
        heads = ("close: return lacks C3", "close: main to sort: .improve/engine/other-return.md (other)",
                 "close: CONFIRMED (--sorted): ../wt: scripts/y.py", "close: sorted key ../wt:scripts/y.py: 1 lines",
                 "C1 · run · ", "close: verdicts used: ")
        for stdout in (dry.stdout, real.stdout):
            lines = stdout.splitlines()
            at = [next(i for i, ln in enumerate(lines) if ln.startswith(head)) for head in heads]
            self.assertEqual(sorted(at), at, stdout)

    def test_dry_run_without_a_seal_fails(self):
        path = self.order()
        self.work()
        self.review()
        dry = self.dry(path, "--judged", "C8")
        real = self.close(path, "--judged", "C8")
        self.assertEqual(6, dry.returncode, dry.stdout + dry.stderr)
        self.assertEqual(6, real.returncode, real.stdout + real.stderr)
        needle = "close: no seal for demo (dispatched without the order check)"
        self.assertIn(needle, dry.stdout.splitlines())
        self.assertEqual(failure_lines(real.stdout), failure_lines(dry.stdout))
        self.assertIn("C1 · run · FAIL · not run: no seal to confirm the order", dry.stdout.splitlines())
        self.assertEqual("close: DRY-RUN FAIL 1 (4 rows not run)", dry.stdout.splitlines()[-1])
        self.assertEqual("close: FAIL 5", real.stdout.splitlines()[-1])
        self.assertFalse(self.flag.exists())

    def test_dry_run_takes_the_other_close_options(self):
        path = self.ready()
        out = self.dry(path, "--timeout", "5", "--judged", "C8")
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)
        self.assertEqual("close: DRY-RUN PASS (4 rows not run)", out.stdout.splitlines()[-1])
        out = self.dry(path)  # no --judged: the judgement row fails, as in the real close
        self.assertEqual(6, out.returncode, out.stdout + out.stderr)
        self.assertIn("C8 · 판단 · FAIL · not confirmed (pass --judged C8)", out.stdout.splitlines())
        self.assertEqual("close: DRY-RUN FAIL 1 (4 rows not run)", out.stdout.splitlines()[-1])
        self.assertEqual(2, self.dry(path, "--timeout", "0", "--judged", "C8").returncode)
        self.assertEqual(2, self.dry(path, "--judged", "8").returncode)

        (self.wt / "scripts" / "y.py").write_text("y = 2\n", encoding="utf-8")
        self.assertEqual(2, self.dry(path, "--judged", "C8", "--sorted", "../wt:scripts/y.py").returncode)  # no --reason
        out = self.dry(path, "--judged", "C8", "--sorted", "../wt:scripts/y.py", "--reason", "sorted by main")
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)
        lines = out.stdout.splitlines()
        self.assertIn("close: CONFIRMED (--sorted): ../wt: scripts/y.py changed outside the write list", lines)
        self.assertIn("close: sorted key ../wt:scripts/y.py: 1 lines", lines)
        self.assertEqual("close: DRY-RUN PASS (4 rows not run)", lines[-1])
        self.assertFalse(self.marker().exists())

    def test_dry_run_takes_order_amended(self):
        path = self.ready()
        with path.open("a", encoding="utf-8") as fh:
            fh.write("\n## 발주 뒤 변경\n\n- 쓰기 목록 확대: (worktree `../wt` 안) `scripts/y.py`\n")
        (self.wt / "scripts" / "y.py").write_text("y = 2\n", encoding="utf-8")
        out = self.dry(path, "--judged", "C8")
        self.assertEqual(6, out.returncode, out.stdout + out.stderr)
        self.assertIn("close: .improve/engine/demo-order.md changed after dispatch (고정)", out.stdout.splitlines())
        self.assertIn("C1 · run · FAIL · not run: the order changed after dispatch", out.stdout.splitlines())
        out = self.dry(path, "--judged", "C8", "--order-amended")
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)
        self.assertTrue(any(ln.startswith("close: main to sort: amended: ") for ln in out.stdout.splitlines()),
                        out.stdout)
        self.assertEqual("close: DRY-RUN PASS (4 rows not run)", out.stdout.splitlines()[-1])
        self.assertFalse(self.marker().exists())


class DryMergeRecordTests(DryCase, merge.MergeCase):
    """mergerec: the dry run confirms on its own the X2 lines of an engine merge as the close does."""

    def test_dry_run_confirms_on_its_own_what_close_does(self):
        with (self.top / ".git" / "info" / "exclude").open("a", encoding="utf-8") as fh:
            fh.write("made.flag\n")  # U1: a file a row leaves that git does not ignore withholds the lane's basis
        path, lane, where = self.merged()
        (where / "made.flag").unlink()  # the closed lane's own C2 row made it
        dry = self.dry(path, "--judged", "C8")
        self.assertEqual(0, dry.returncode, dry.stdout + dry.stderr)
        for rest in self.lines():
            self.assertTrue(self.auto(dry.stdout, rest), dry.stdout)
        self.assertFalse(self.marker().exists())
        real = self.close(path, "--judged", "C8")
        self.assertEqual(0, real.returncode, real.stdout + real.stderr)
        # a dry run runs no row, so it cannot tell which python rows a close keeps for the next one, or why not
        told = re.compile(r"close: next:|close: kept:|close: main to sort: C\d+ is not kept for the next close \(")
        self.assertEqual(failure_lines(dry.stdout), [ln for ln in failure_lines(real.stdout) if not told.match(ln)])


if __name__ == "__main__":
    unittest.main()
