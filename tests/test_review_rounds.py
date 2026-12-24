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
from unittest import mock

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

    def test_the_line_of_this_repository_sets_the_cap_of_record_and_status(self):
        self.user(f"## review-rounds\nrounds: 2\n{self.repo}: rounds 4\n{self.repo}2: rounds 9\n")
        proc = self.record(verdict(1))
        self.assertIn("round 2 of 4", proc.stdout)
        self.assertEqual("", proc.stderr)
        self.assertIn("cap: 4", self.run_tool("status", self.repo).stdout)
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
            "commit", "-q", "--allow-empty", "-m", "init")
        tree = self.tmp / "tree"
        git(self.repo, "worktree", "add", "-q", "-b", "side", str(tree))
        self.assertIn("cap: 4", self.run_tool("status", tree).stdout)
        other = self.tmp / "other"
        other.mkdir()
        git(other, "init", "-q")
        self.assertIn("cap: 2", self.run_tool("status", other).stdout)
        self.project(f"## review-rounds\n{self.repo}: rounds 9\n")
        proc = self.run_tool("status", self.repo)
        self.assertIn("cap: 4", proc.stdout)
        self.assertIn("user layer", proc.stderr)

    def test_a_quoted_tilde_folder_reads_the_same_cap(self):
        self.user(f"## review-rounds\nrounds: 2\n{self.repo}: rounds 4\n")
        with mock.patch.dict(os.environ, {"HOME": str(self.tmp), "USERPROFILE": str(self.tmp)}):
            for written in ("~/repo", "~/repo/work"):
                with self.subTest(written=written):
                    self.assertIn("cap: 4", self.run_tool("status", written).stdout)
            self.file.write_text(verdict(1), encoding="utf-8")
            self.assertIn("round 2 of 4", self.run_tool("record", "~/repo/work", self.file).stdout)
            self.project("## review-rounds\nrounds: 3\n")
            self.assertIn("cap: 3", self.run_tool("status", "~/repo").stdout)
            proc = self.run_tool("status", "~/none")
            self.assertEqual(USAGE, proc.returncode)
            self.assertIn("not a folder: ~/none", proc.stderr)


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


def counted(h, *lines, m=0, l=0):
    """A verdict whose second line says H `h` and whose findings are `lines`, as the lanes write them."""
    return f"Additional instructions received: 0\nH {h} · M {m} · L {l}\n" + "".join(f"{ln}\n" for ln in lines)


class EvidenceTests(RoundsCase):
    """The evidence order, fix pass 7 (V1): `record` writes line 2's counts as they are, as on the parent; it never
    reads the findings, so an H line without an evidence field is recorded as H (the return gate is the one place that
    reads them)."""

    def test_a_field_less_h_line_is_recorded_as_line_2_says(self):
        for lines, h, m in ((["{H, a, b, c}"], 1, 0), (["{H, a, b, c} (read)", "{H, d, e} (read)", "{M, f} (read)"], 2, 1),
                            (["{H, a, regress: x} (read)"], 1, 0)):
            with self.subTest(lines=lines):
                shutil.rmtree(self.repo / ".improve", ignore_errors=True)
                proc = self.record(counted(h, *lines, m=m))
                self.assertEqual(OK, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn(f"recorded: plan-review round 1: H {h} · M {m} · L 0", proc.stdout)
                self.assertEqual([str(h), str(m), "0"], self.rows()[-1][2:5])
                self.assertNotIn("counted as M", proc.stdout)
                self.assertNotIn("evidence field", proc.stdout + proc.stderr)

    def test_with_from_file_too(self):
        text = counted(1, "{H, a, no field}")
        saved = self.home / ".claude" / "state" / "returns" / "s1" / "aplan-0123456789abcdef-1.md"
        saved.parent.mkdir(parents=True)
        saved.write_text(text, encoding="utf-8")
        proc = self.run_tool("record", self.repo, self.file, "--from-file", saved, "--line2", text.splitlines()[1])
        self.assertEqual(OK, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("recorded: plan-review round 1: H 1 · M 0 · L 0", proc.stdout)
        self.assertEqual(text, self.file.read_text(encoding="utf-8"))


class EvidenceLinesTests(unittest.TestCase):
    """review_rounds.evidence_lines, the one reader of the definitions' H line that hook_return.py's gate uses:
    (H lines, H lines without an evidence field), 0-based indexes from line 3 on. A line counts when it is `{H, …}` at
    the start of the line (a `- ` and a round tag before the `{` or right after it), its outer `}` ends the line but for
    one mark, and the next line is none, blank, a `#` heading or another finding line's head."""

    rr = None

    @classmethod
    def setUpClass(cls):
        cls.rr = load_script("review_rounds")

    def read(self, *lines):
        return self.rr.evidence_lines(counted(1, *lines))

    def test_each_of_the_three_fields_is_a_field_and_class_needs_origin(self):
        for field in ("regress: same test on both trees", "class: stall · origin: scripts/x.py:12",
                      "quote: order.md:3 against order.md:9"):
            with self.subTest(field=field):
                self.assertEqual(([2], []), self.read(f"{{H, claim, {field}, x.py:1}} (ran)"))
        self.assertEqual(([2], [2]), self.read("{H, a, class: stall, y.py:3}"))

    def test_the_defined_shape_with_a_dash_and_a_round_tag(self):
        for line in ("{H, a, regress: x, y.py:1} (ran)", "- {H, a, regress: x}", "[H new] {H, a, regress: x}",
                     "- [H not closed] {H, a, quote: a.md:1 / b.md:2}",
                     "{[H same cause] H, a, class: data loss, origin: y.py:4}", "- {[H new] H, a, regress: x}"):
            with self.subTest(line=line):
                self.assertEqual(([2], []), self.read(line, "{M, b, c, d}"))
                bare = line.replace("regress:", "regress").replace("quote:", "quote").replace("class:", "class")
                self.assertEqual(([2], [2]), self.read(bare, "{M, b, c, d}"))

    def test_other_shapes_are_not_read(self):
        for line in ("- H1 · closed · the input passes now (ran)", "{H1, closed, the input passes now} (ran)",
                     "1. {H, a, no field}", "H1 · a · no field", "[H] a, no field", "### H1 a", "  {H, a, no field}",
                     "text {H, a, no field}", "{M, a, b}"):
            with self.subTest(line=line):
                self.assertEqual(([], []), self.read(line))

    def test_the_outer_closing_brace_ends_the_line(self):
        for line, found in (("{H, a {x} b, regress: x, loc} (read)", [2]), ("{H, a, b, c}", [2]),
                            ("{H, a, b, c} trailing words", []), ("{H, a, b, c} (read) more", []),
                            ("{H, saving {} overwrites the original,", [])):
            with self.subTest(line=line):
                self.assertEqual(found, self.read(line)[0])

    def test_a_line_counts_only_when_it_is_the_whole_finding(self):
        self.assertEqual(([], []), self.read("{H, saving an empty object {}",
                                             "overwrites the original, class: data loss, origin: save.py:42} (read)"))
        self.assertEqual(([], []), self.read("{H, writes overwrite the original,",
                                             "class: data loss, origin: save.py:42} (read)"))
        self.assertEqual(([], []), self.read("{H, a, b, c}", "more words of the finding"))
        for after in (None, "", "## Notes", "{M, b, c}", "- {L, e}", "[H new] {H, f, regress: x}"):
            with self.subTest(after=after):
                self.assertIn(2, self.read("{H, a, b, c}", *([] if after is None else [after]))[0])
        self.assertEqual(([2, 3], [3]), self.read("{H, a, regress: x} (read)", "{H, b, no field} (read)",
                                                  "{M, c} (read)"))


def load_script(name):
    spec = importlib.util.spec_from_file_location(f"{name}_for_rounds_tests", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


XV = load_script("cross_verify_run")  # the runner: its ledger writer, tool name and output part are used as they are
OUTSIDE = "cross-" + "critic"


def answer(h=0, first=None, body="the change holds", attempt="a1"):
    """A stage 1 answer of the runner's shape: first line, count line, one item line per finding, the end line."""
    head = first if first is not None else ("pass" if h == 0 else "needs changes")
    items = "".join(f"H{i} · finding {i}\n" for i in range(1, h + 1))
    return f"{head}\nH {h} · M 0 · L 0\n{items}{body}\nend S1 {attempt}\n"


class OutsideJudgeTests(RoundsCase):
    """The outside second-judgment order, decision 3: in a project whose `## second-judgment` lane is the outside review tool, a `-judge`
    verdict is recorded with no Agent gate reservation only when the runner's ledger of the mapped name (`<name>-judge`,
    later rounds `<name>-judge-r<N>`) beside it holds a completed stage 1 attempt-end line whose answer_sha256 is the
    sha256 of the verdict file (fix pass 1: by hash only; copied by record from the runner's stage 1 output when it is
    not there yet, those bytes passing the same check). The check runs for every round, whether the Agent gate is on or off. The Agent gate is on here: the
    account's home and HOME are the test home, which holds a baseline state with the tier group chosen."""

    def setUp(self):
        super().setUp()
        self.area = self.repo / "work"
        self.xv = self.area / ".xv"  # fix pass 2: the runner's area is the dot folder beside the verdict file
        self.xv.mkdir()
        self.project(f"## second-judgment\nlane: {OUTSIDE}\n")
        self.gate(True)

    def gate(self, on):
        _, groups = load_script("baseline_sync").read_manifest(ROOT / "baseline")
        tier = sorted({g for t, g in groups.items() if t.startswith("agents/")})
        state = self.home / ".claude" / "state"
        state.mkdir(exist_ok=True)
        (state / "devenv-baseline.json").write_text(
            '{"version": "x", "consent": true, "groups": %s}' % ("[\"" + tier[0] + "\"]" if on else "[]"),
            encoding="utf-8")

    def run_tool(self, *args):
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        with mock.patch.dict(os.environ, env), mock.patch("pwd.getpwuid", return_value=mock.Mock(pw_dir=str(self.home))):
            return super().run_tool(*args)

    def runner(self, stem, text, outcome="completed", stage="S1", output=True, digest=None, area=None):
        """The runner's ledger line of one ended attempt (written by the runner's own ledger writer) and, when
        `output`, its stage output file, in the runner's area (the dot folder unless `area` names another)."""
        area = area or self.xv
        XV.ledger_append(area, stem, {"stage": stage, "lane": XV.TOOL, "kind": "attempt-end", "attempt": "a1",
                                      "outcome": outcome,
                                      "answer_sha256": digest or hashlib.sha256(text.encode()).hexdigest()})
        if output:
            self.output(stem, area).write_bytes(text.encode("utf-8"))

    def output(self, stem, area=None):
        return (area or self.xv) / f"{stem}-xv-{XV.OUTPUT_PARTS[1]}.md"

    def judge(self, name="x-judge-verdict.md"):
        return self.area / name

    def refused(self, proc, needle, *keys):
        self.assertEqual(USAGE, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(needle, proc.stderr)
        for key in keys or ("x-judge",):
            self.assertEqual([], [r for r in self.rows() if r[0] == key])

    def test_the_runner_answer_is_copied_into_the_missing_verdict_file_and_recorded(self):
        text = answer(1)
        self.runner("x-judge", text)
        proc = self.record(path=self.judge())
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("recorded: x-judge round 1: H 1 · M 0 · L 0", proc.stdout)
        self.assertEqual(text.encode(), self.judge().read_bytes())
        self.assertEqual([("x-judge", "1", "1", hashlib.sha256(text.encode()).hexdigest())],
                         [(r[0], r[1], r[2], r[5]) for r in self.rows()])

    def test_a_verdict_file_with_the_same_bytes_is_recorded_without_a_copy_and_pass_is_taken(self):
        text = answer(0)
        self.assertTrue(text.startswith("pass\n"))
        self.runner("x-judge", text)
        self.judge().write_bytes(text.encode())
        proc = self.record(path=self.judge())
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("recorded: x-judge round 1: H 0 · M 0 · L 0", proc.stdout)
        self.assertIn("next: proceed", proc.stdout)

    def test_later_rounds_need_their_own_runner_name_and_the_check_runs_for_them_too(self):
        self.runner("x-judge", answer(1))
        self.assertEqual(OK, self.record(path=self.judge()).returncode)
        later = self.judge("x-judge-verdict.r2.md")
        # round 1 is recorded, yet round 2 is not taken from round 1's runner files or as a plain file
        later.write_bytes(answer(0, body="written by hand").encode())
        self.refused(self.record(path=later), "x-judge-r2-xv-ledger.jsonl", "x-judge-r2")
        self.assertEqual(1, len(self.rows()))
        later.unlink()
        text = answer(0, body="the fix holds")
        self.runner("x-judge-r2", text)
        proc = self.record(path=later)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("recorded: x-judge round 2: H 0 · M 0 · L 0", proc.stdout)
        self.assertEqual(text.encode(), later.read_bytes())

    def test_the_check_holds_where_the_gate_of_agent_calls_is_off(self):
        self.gate(False)
        self.judge().write_bytes(answer(0).encode())
        self.refused(self.record(path=self.judge()), "x-judge-xv-ledger.jsonl")

    def test_no_runner_ledger_is_refused_and_nothing_is_written(self):
        self.output("x-judge").write_bytes(answer(0).encode())
        proc = self.record(path=self.judge())
        self.refused(proc, "x-judge-xv-ledger.jsonl")
        self.assertIn("cross_verify_run.py", proc.stderr)
        self.assertFalse(self.judge().exists())
        self.assertFalse(self.ledger.exists())

    def test_no_completed_stage_1_line_is_refused(self):
        text = answer(0)
        for name, kw in (("transient", {"outcome": "transient"}), ("stage 2", {"stage": "S2"}),
                         ("content problem", {"outcome": "content-problem"})):
            with self.subTest(name=name):
                for p in self.xv.glob("x-judge-xv-*"):
                    p.unlink()
                self.runner("x-judge", text, **kw)
                self.refused(self.record(path=self.judge()), "completed stage 1")
                self.assertFalse(self.judge().exists())

    def test_an_output_whose_hash_is_not_the_ledger_line_is_refused(self):
        self.runner("x-judge", answer(1), digest=hashlib.sha256(answer(0).encode()).hexdigest())
        self.refused(self.record(path=self.judge()), "answer_sha256")
        self.assertFalse(self.judge().exists())

    def test_an_output_edited_by_hand_is_not_copied_or_recorded(self):
        """Fix pass 1: the stage output is not guarded, so its copied bytes pass the ledger's hash check too."""
        self.runner("x-judge", answer(1))
        self.output("x-judge").write_bytes(answer(0).encode())  # H 1 turned into H 0 by hand
        self.refused(self.record(path=self.judge()), "answer_sha256")
        self.assertFalse(self.judge().exists())

    def test_no_verdict_file_and_no_output_is_refused(self):
        self.runner("x-judge", answer(0), output=False)
        self.refused(self.record(path=self.judge()), "x-judge-xv-")
        self.assertFalse(self.judge().exists())

    def test_the_check_is_by_hash_only_so_a_renamed_output_does_not_matter(self):
        """Fix pass 1: the verdict file's sha256 against the ledger is the whole check; the output may be gone (the
        skill renamed it) or differ."""
        text = answer(1)
        self.runner("x-judge", text)
        self.judge().write_bytes(text.encode())
        self.output("x-judge").rename(self.xv / "x-judge-xv-out.rej1.md")
        proc = self.record(path=self.judge())
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("recorded: x-judge round 1: H 1 · M 0 · L 0", proc.stdout)

    def test_a_verdict_file_that_is_not_the_runner_answer_is_refused_and_left_as_it_is(self):
        text = answer(1)
        self.runner("x-judge", text)
        edited = answer(0)  # the main session rewrote the verdict: H 1 became H 0
        self.judge().write_bytes(edited.encode())
        self.refused(self.record(path=self.judge()), "answer_sha256")
        self.assertEqual(edited.encode(), self.judge().read_bytes())

    def test_a_save_from_a_lane_return_is_refused(self):
        self.runner("x-judge", answer(0))
        saved = self.home / ".claude" / "state" / "returns" / "s" / "a1-1.md"
        saved.parent.mkdir(parents=True)
        saved.write_text(answer(0), encoding="utf-8")
        proc = self.record(None, "--from-file", saved, "--line2", "H 0 · M 0 · L 0", path=self.judge())
        self.refused(proc, "--from-file")

    def test_a_unit_name_the_runner_cannot_take_is_refused_with_the_form(self):
        for name, key in (("X-judge-verdict.md", "X-judge"), ("x.y-judge-verdict.md", "x.y-judge"),
                          ("x-JUDGE-verdict.md", "x-JUDGE")):
            with self.subTest(name=name):
                self.judge(name).write_bytes(answer(0).encode())
                self.refused(self.record(path=self.judge(name)), "^[a-z0-9][a-z0-9-]*$", key)
        # a `-judge` key from a file name that does not map to a runner name
        other = self.judge("x-judge.md")
        other.write_bytes(answer(0).encode())
        self.refused(self.record(path=other), "-judge-verdict.md")

    def test_the_runner_files_are_read_from_the_dot_folder_only(self):
        """Fix pass 2 (H): the runner's area is `<verdict folder>/.xv`, so its files never stand in the order's area;
        runner files beside the verdict file are not read."""
        self.runner("x-judge", answer(0), area=self.area)
        proc = self.record(path=self.judge())
        self.refused(proc, str(self.xv / "x-judge-xv-ledger.jsonl"))
        self.assertIn("--area " + str(self.xv), proc.stderr)
        self.assertFalse(self.judge().exists())

    def test_two_completed_answers_under_one_name_are_refused(self):
        """Fix pass 2 (M): a second completed stage 1 answer under the same name would let an answer with H be
        dropped unrecorded, so no answer of that name is recorded."""
        self.runner("x-judge", answer(1))
        self.runner("x-judge", answer(0, body="the second roll"))
        for present in (False, True):
            with self.subTest(verdict_file=present):
                if present:
                    self.judge().write_bytes(answer(0, body="the second roll").encode())
                self.refused(self.record(path=self.judge()), "one name has one completed answer")

    def test_a_round_is_never_skipped(self):
        """Fix pass 2 (M): the verdict file's round must be the key's recorded rounds plus one."""
        self.runner("x-judge-r2", answer(0))
        later = self.judge("x-judge-verdict.r2.md")
        proc = self.record(path=later)
        self.refused(proc, "never skipped")
        self.assertIn("x-judge-verdict.md", proc.stderr)
        self.assertFalse(later.exists())
        # round 1 recorded, then a round-1 file with other bytes (a new roll of round 1) is refused too
        self.runner("x-judge", answer(1))
        self.assertEqual(OK, self.record(path=self.judge()).returncode)
        self.judge().write_bytes(answer(0, body="rolled again").encode())
        self.refused(self.record(path=self.judge()), "never skipped", "x-judge-none")
        self.assertEqual(1, len(self.rows()))
        # the same bytes recorded again stay `already recorded`
        self.judge().write_bytes(answer(1).encode())
        proc = self.record(path=self.judge())
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("already recorded: x-judge round 1", proc.stdout)

    def test_a_round_past_the_cap_needs_the_users_exemption(self):
        """Fix pass 2 (M): the cap and the exemption the Agent gate applies to a judge lane's round apply here: with
        the engine cap of 1, round 1 with H, then its confirmation round with H, then round 3 has no exemption."""
        self.runner("x-judge", answer(1))
        self.assertEqual(OK, self.record(path=self.judge()).returncode)
        self.runner("x-judge-r2", answer(1, body="still open"))
        proc = self.record(path=self.judge("x-judge-verdict.r2.md"))
        self.assertEqual(OK, proc.returncode, proc.stderr)  # the confirmation round
        self.runner("x-judge-r3", answer(0, body="closed at last"))
        third = self.judge("x-judge-verdict.r3.md")
        proc = self.record(path=third)
        self.refused(proc, "the user's exemption for that round", "x-judge-none")
        self.assertIn("exempt-record", proc.stderr)
        self.assertEqual(2, len(self.rows()))
        self.assertFalse(third.exists())

    def test_a_judge_round_follows_the_line_of_this_repository(self):
        self.user(f"## review-rounds\n{self.repo}: rounds 2\n")
        self.runner("x-judge", answer(0))
        self.assertEqual(OK, self.record(path=self.judge()).returncode)
        self.runner("x-judge-r2", answer(0, body="again"))
        second = self.judge("x-judge-verdict.r2.md")
        self.user(f"## review-rounds\n{self.repo}2: rounds 2\n")  # another repository's line
        proc = self.record(path=second)
        self.refused(proc, "has used its 1 review round ", "x-judge-none")
        self.assertIn(f"`{self.repo}: rounds <n>`", proc.stderr)
        self.user(f"## review-rounds\n{self.repo}: rounds 2\n")
        proc = self.record(path=second)
        self.assertEqual(OK, proc.returncode, proc.stderr)

    def test_a_judge_round_refused_at_the_cap_shows_the_caps_warnings_first(self):
        self.runner("x-judge", answer(0))
        self.assertEqual(OK, self.record(path=self.judge()).returncode)
        self.runner("x-judge-r2", answer(0, body="again"))
        second = self.judge("x-judge-verdict.r2.md")
        warning = "WARNING: review-rounds line"
        self.user(f"## review-rounds\n{self.repo}: round 2\n")
        proc = self.record(path=second)
        self.refused(proc, "has used its 1 review round ", "x-judge-none")
        self.assertEqual(1, proc.stderr.count(warning), proc.stderr)
        self.assertLess(proc.stderr.index(warning), proc.stderr.index("has used its"))
        self.user(f"## review-rounds\n{self.repo}: rounds 2\n{self.repo}2: round 2\n")
        proc = self.record(path=second)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual(1, proc.stderr.count(warning), "a round that passes shows them once")

    def test_a_judge_round_of_a_quoted_tilde_folder_keeps_the_cap_of_this_repository(self):
        self.runner("x-judge", answer(0))
        self.assertEqual(OK, self.record(path=self.judge()).returncode)
        self.runner("x-judge-r2", answer(0, body="again"))
        self.user(f"## review-rounds\nrounds: 10\n{self.repo}: rounds 1\n")
        (self.home / "link").symlink_to(self.repo)  # HOME is the test home in this class
        proc = self.run_tool("record", "~/link", self.judge("x-judge-verdict.r2.md"))
        self.refused(proc, "has used its 1 review round ", "x-judge-none")

    def test_a_unit_that_needs_a_structure_review_takes_no_judge_round(self):
        """Fix pass 2 (M): the structure gate the Agent gate applies to a judge lane's round applies here: three
        verdicts with H of unit x stand it for a structure review."""
        for n in range(3):
            plain = self.judge("x-verdict.md" if n == 0 else f"x-verdict.r{n + 1}.md")
            self.assertEqual(OK, self.record(verdict(1, body=f"review {n}"), path=plain).returncode)
        self.runner("x-judge", answer(0))
        self.refused(self.record(path=self.judge()), "needs a structure review")
        self.assertFalse(self.judge().exists())

    def test_a_reservation_is_no_way_in_here(self):
        """The gate never reserves a `-judge` round in such a project; a reservation row found anyway is not taken."""
        self.judge().write_bytes(answer(0).encode())
        running = self.repo / STATE / "review-running.tsv"
        running.parent.mkdir(parents=True, exist_ok=True)
        running.write_text("# header\n" + "\t".join(["x-judge", "1", str(self.judge()), "-", "-", "9999999999"])
                           + "\n", encoding="utf-8")
        self.refused(self.record(path=self.judge()), "x-judge-xv-ledger.jsonl")

    def test_another_lane_keeps_the_reservation_rule_and_takes_no_runner_answer(self):
        """R1: with the runner's files all in place, a project on a Claude lane (or the engine default, or a lane
        that cannot be read) still needs the Agent gate's reservation for round 1."""
        self.runner("x-judge", answer(0))
        for text in ("## second-judgment\nlane: judge-med\n", "## paths\nimprove_root: .improve\n",
                     f"## second-judgment\nlane: {OUTSIDE.upper()}\n"):
            with self.subTest(text=text):
                self.project(text)
                self.judge().write_bytes(answer(0).encode())
                self.refused(self.record(path=self.judge()), "no reservation")
        # with the gate off, such a project records any `-judge` verdict as before
        self.gate(False)
        self.project("## second-judgment\nlane: judge-med\n")
        self.judge().write_bytes(answer(0, body="any text").encode())
        self.assertEqual(OK, self.record(path=self.judge()).returncode)


if __name__ == "__main__":
    unittest.main()
