"""Tests for scripts/review_rounds.py: one ledger row per review verdict, read from the verdict's second line,
idempotent by the verdict's content hash, with a kept copy per round.

Every run uses a temporary git project and a temporary home (`--home`, user rules layer); nothing here reads the real
home folder.
"""
import contextlib
import hashlib
import importlib.util
import os
import shutil
import io
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "review_rounds.py"
STATE = Path(".improve") / "state"
OK, USAGE, CONFIG, FILE_ERROR = 0, 2, 3, 5


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def verdict(h=0, m=0, l=0, body="finding one"):
    return f"Received follow-up instructions: 0\nH {h} · M {m} · L {l}\n{body}\n"


class RoundsCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        self.ledger = self.repo / STATE / "review-rounds.tsv"
        self.file = self.repo / "work" / "plan-review-verdict.md"
        self.file.parent.mkdir()

    def run_tool(self, *args):
        spec = importlib.util.spec_from_file_location("review_rounds_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main([str(a) for a in args] + ["--home", str(self.home)])
        return types.SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr=err.getvalue())

    def record(self, text=None, *extra, path=None):
        path = path or self.file
        if text is not None:
            path.write_text(text, encoding="utf-8")
        return self.run_tool("record", self.repo, path, *extra)

    def rows(self):
        if not self.ledger.exists():
            return []
        return [ln.split("\t") for ln in self.ledger.read_text(encoding="utf-8").split("\n")
                if ln and not ln.startswith("#")]

    def user(self, text):
        (self.home / ".claude" / "devenv.local.md").write_text(text, encoding="utf-8")

    def project(self, text):
        (self.repo / ".claude").mkdir(exist_ok=True)
        (self.repo / ".claude" / "devenv.local.md").write_text(text, encoding="utf-8")


class RecordTests(RoundsCase):
    def test_a_verdict_is_one_row_with_its_counts_and_a_kept_copy(self):
        proc = self.record(verdict(1, 2, 3))
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("recorded: plan-review round 1: H 1 · M 2 · L 3", proc.stdout)
        rows = self.rows()
        self.assertEqual(1, len(rows))
        key, rnd, h, m, l, digest, _, kept = rows[0]
        self.assertEqual(("plan-review", "1", "1", "2", "3"), (key, rnd, h, m, l))
        self.assertEqual(64, len(digest))
        self.assertEqual(verdict(1, 2, 3), (self.repo / STATE / kept).read_text(encoding="utf-8"))

    def test_the_same_bytes_again_write_nothing(self):
        self.record(verdict(1))
        before = self.ledger.read_bytes()
        proc = self.record()
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("already recorded: plan-review round 1", proc.stdout)
        self.assertEqual(before, self.ledger.read_bytes())

    def test_the_same_bytes_again_after_a_later_round_point_at_the_latest_round(self):  # E-1 fix (TD-007)
        first = verdict(1, body="first")
        self.record(first)
        self.record(verdict(1, body="second"))
        out = self.record(first).stdout
        self.assertIn("already recorded: plan-review round 1", out)
        self.assertIn("recorded for round 3", out)
        self.assertNotIn("confirmation round 2", out)
        self.assertIn("a new round needs a verdict with different bytes", out)

    def test_an_overwritten_verdict_is_the_next_round_and_both_copies_stay(self):
        self.record(verdict(1, body="first"))
        proc = self.record(verdict(0, body="second"))
        self.assertIn("plan-review round 2", proc.stdout)
        rows = self.rows()
        self.assertEqual(["1", "2"], [r[1] for r in rows])
        self.assertIn("first", (self.repo / STATE / rows[0][7]).read_text(encoding="utf-8"))
        self.assertIn("second", (self.repo / STATE / rows[1][7]).read_text(encoding="utf-8"))

    def test_keys_count_apart(self):
        self.record(verdict(1))
        other = self.file.with_name("code-review-verdict.md")
        proc = self.record(verdict(1, body="x"), path=other)
        self.assertIn("code-review round 1", proc.stdout)
        proc = self.record(verdict(1, body="y"), "--key", "plan-review", path=other)
        self.assertIn("plan-review round 2", proc.stdout)

    def test_a_verdict_without_the_count_line_is_refused_and_nothing_is_written(self):
        for text in ("one line only\n", "line 1\nH 1, M 0, L 0\n", "line 1\nH x · M 0 · L 0\n", ""):
            with self.subTest(text=text):
                proc = self.record(text)
                self.assertEqual(USAGE, proc.returncode)
                self.assertIn("H <n> · M <n> · L <n>", proc.stderr)
                self.assertFalse(self.ledger.exists())

    def test_a_missing_verdict_or_a_name_that_is_not_a_key_is_refused(self):
        self.assertEqual(USAGE, self.run_tool("record", self.repo, self.repo / "none.md").returncode)
        odd = self.file.with_name("plan review.md")
        proc = self.record(verdict(), path=odd)
        self.assertEqual(USAGE, proc.returncode)
        self.assertIn("--key", proc.stderr)
        self.assertEqual(OK, self.record(verdict(), "--key", "plan-review", path=odd).returncode)

    def test_a_kept_copy_with_other_bytes_is_never_overwritten(self):
        kept = self.repo / STATE / "review-archive" / f"{hashlib.sha256(b'plan-review').hexdigest()[:32]}-r1.md"
        kept.parent.mkdir(parents=True)
        kept.write_text("older\n", encoding="utf-8")
        proc = self.record(verdict(1))
        self.assertEqual(FILE_ERROR, proc.returncode)
        self.assertEqual("older\n", kept.read_text(encoding="utf-8"))
        self.assertEqual([], self.rows())

    def test_the_same_bytes_under_another_key_are_that_keys_first_round(self):
        self.record(verdict(1))
        other = self.file.with_name("code-review-verdict.md")
        proc = self.record(verdict(1), path=other)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("recorded: code-review round 1", proc.stdout)
        self.assertEqual([("plan-review", "1"), ("code-review", "1")], [(r[0], r[1]) for r in self.rows()])
        self.assertIn("already recorded: code-review round 1", self.record(path=other).stdout)

    def test_counts_the_ledger_cannot_hold_are_refused_and_nothing_is_written(self):
        proc = self.record(verdict(1000000))
        self.assertEqual(USAGE, proc.returncode)
        self.assertIn("999999", proc.stderr)
        self.assertFalse(self.ledger.exists())
        self.assertEqual(OK, self.record(verdict(999999)).returncode)

    def test_the_kept_copy_is_named_by_a_hash_of_the_key(self):
        """A key of 200 characters fits a file name, and keys that differ only in case keep apart copies on a
        file system that ignores case."""
        long_key = "k" + "+" * 199
        self.assertEqual(OK, self.record(verdict(1), "--key", long_key).returncode)
        self.assertEqual(OK, self.record(verdict(1, body="upper"), "--key", "A").returncode)
        self.assertEqual(OK, self.record(verdict(1, body="lower"), "--key", "a").returncode)
        kept = {r[0]: r[7] for r in self.rows()}
        for key in (long_key, "A", "a"):
            self.assertEqual(f"review-archive/{hashlib.sha256(key.encode()).hexdigest()[:32]}-r1.md", kept[key])
        self.assertIn("upper", (self.repo / STATE / kept["A"]).read_text(encoding="utf-8"))
        self.assertIn("lower", (self.repo / STATE / kept["a"]).read_text(encoding="utf-8"))

    def test_a_link_in_the_ledger_path_is_refused_and_nothing_is_written_outside(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        cases = (("ledger", self.ledger, outside / "new.tsv"),
                 ("archive", self.repo / STATE / "review-archive", outside),
                 ("state", self.repo / STATE, outside),
                 ("improve root", self.repo / ".improve", outside))
        for name, link, target in cases:
            with self.subTest(name=name):
                link.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(target, link)
                try:
                    proc = self.record(verdict(1, body=name))
                    self.assertEqual(FILE_ERROR, proc.returncode, proc.stdout)
                    self.assertIn("link", proc.stderr)
                    self.assertEqual([], sorted(outside.iterdir()))
                finally:
                    os.unlink(link)
                    shutil.rmtree(self.repo / ".improve", ignore_errors=True)

    def test_a_ledger_that_is_a_link_is_not_read(self):
        outside = self.tmp / "forged.tsv"
        outside.write_text("", encoding="utf-8")
        self.ledger.parent.mkdir(parents=True)
        os.symlink(outside, self.ledger)
        proc = self.run_tool("status", self.repo)
        self.assertEqual(FILE_ERROR, proc.returncode)
        self.assertIn("link", proc.stderr)

    def test_a_ledger_line_that_does_not_parse_stops_the_count(self):
        self.record(verdict(1))
        with open(self.ledger, "a", encoding="utf-8") as fh:
            fh.write("garbage line\n")
        proc = self.record(verdict(1, body="z"))
        self.assertEqual(FILE_ERROR, proc.returncode)
        self.assertIn("line", proc.stderr)

    def test_a_last_line_without_a_line_break_ending_in_a_wide_character(self):
        self.ledger.parent.mkdir(parents=True)
        self.ledger.write_bytes("# \ud55c".encode("utf-8"))
        proc = self.record(verdict(1))
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertTrue(self.ledger.read_text(encoding="utf-8").startswith("# \ud55c\nplan-review\t1\t"))

    def test_outside_git_is_a_configuration_error(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        self.file.write_text(verdict(), encoding="utf-8")
        self.assertEqual(CONFIG, self.run_tool("record", plain, self.file).returncode)


    def test_a_numbered_verdict_name_has_the_key_of_its_first_round(self):  # E-1 (TD-007)
        spec = importlib.util.spec_from_file_location("review_rounds_key_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for name, key in (("x-verdict.r2.md", "x"), ("x-verdict.md", "x"), ("x.r2.md", "x.r2"),
                          ("x-verdict.r0.md", "x-verdict.r0"), ("-verdict.md", "-verdict")):
            with self.subTest(name=name):
                self.assertEqual(key, module.key_of(Path(name)))


class NextStepTests(RoundsCase):
    def test_the_next_step_follows_the_cap(self):
        self.assertIn("next: proceed", self.record(verdict(0)).stdout)
        self.assertIn("cap of 1 round is reached", self.record(verdict(2, body="b")).stdout)
        self.user("## review-rounds\nrounds: 3\n")
        other = self.file.with_name("code-review-verdict.md")
        self.assertIn("next: fix pass, then review round 2 of 3", self.record(verdict(1), path=other).stdout)
        self.assertIn("next: fix pass, then review round 3 of 3", self.record(verdict(1, body="c"), path=other).stdout)
        self.assertIn("next: structure review of code-review", self.record(verdict(1, body="d"), path=other).stdout)  # rcgate-u1: the third verdict with H of one unit asks for a structure review

    def test_the_project_layer_only_lowers_the_cap(self):
        self.user("## review-rounds\nrounds: 3\n")
        self.project("## review-rounds\nrounds: 5\n")
        proc = self.record(verdict(1))
        self.assertIn("round 2 of 3", proc.stdout)
        self.assertIn("can only lower", proc.stderr)
        self.project("## review-rounds\nrounds: 1\n")
        self.assertIn("cap of 1 round", self.record(verdict(1, body="d")).stdout)

    def test_the_round_that_reaches_the_cap_with_h_points_at_one_confirmation_round(self):  # E-1 (TD-007)
        first = self.record(verdict(1)).stdout
        for needle in ("confirmation round 2", "not counted against the cap"):
            self.assertIn(needle, first)
        second = self.record(verdict(1, body="b")).stdout
        for needle in ("user's yes", "round 3"):
            self.assertIn(needle, second)
        self.assertNotIn("confirmation", second)

    def test_a_bad_cap_keeps_the_layer_below(self):
        self.user("## review-rounds\nrounds: 0\n")
        proc = self.record(verdict(1))
        self.assertIn("cap of 1 round", proc.stdout)
        self.assertIn("rounds", proc.stderr)


class StatusTests(RoundsCase):
    def test_status_lists_each_key_with_its_rounds(self):
        self.record(verdict(1, 1, 0))
        self.record(verdict(0, 0, 2, body="b"))
        proc = self.run_tool("status", self.repo)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        first, second = (r[5][:12] for r in self.rows())  # each row shows the first 12 digits of its sha256
        self.assertIn(f"plan-review\t2\tr1 H 1 · M 1 · L 0 · sha256 {first}, r2 H 0 · M 0 · L 2 · sha256 {second}",
                      proc.stdout)
        self.assertIn("cap: 1", proc.stdout)


if __name__ == "__main__":
    unittest.main()
