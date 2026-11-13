"""Tests for the grade lines of scripts/dispatch_check.py: the path warnings W1 to W4 (`WARNING:` lines, exit code
unchanged, implementation stage only), the ambiguity line that takes the lower grade (O3), and the raised-by line (O14).

Every case builds a git repository in a temporary folder with an ignored improve layer and an `engine` area, commits
once (the base commit), writes orders from tests/fixtures/dispatch/warn-order.md with the placeholders filled in, and
runs the script with `--home` pointed at an empty folder. This module imports no other test module.
"""
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "dispatch_check.py"
FIXTURE = ROOT / "tests" / "fixtures" / "dispatch" / "warn-order.md"
GOAL = "# goal review\nH 0 · M 1 · L 0\n"
TREE = "(worktree `../wt` 안) "
ENGINE = " ; (엔진 저장소 안) `.improve/engine/NAME-return.md`"
W1 = "WARNING: grade ① with non-test code or no write list (C-46)"
W2 = "WARNING: gate code across modules below grade ④ (C-49)"
W3 = "WARNING: heavy grade on docs only (C-45 「아니오」)"
W4 = "WARNING: Upgrade basis ① is a state transition; grade below ④ (C-49)"
ROWS = {"①": "", "②": "- C2 · verdict: `.improve/engine/demo-verdict.md` → H 0\n",
        "③": "- C2 · verdict: `.improve/engine/demo-verdict.md` → H 0\n",
        "④": "- C2 · verdict: `.improve/engine/demo-verdict.md` → H 0\n"
             "- C3 · verdict: `.improve/engine/demo-judge-verdict.md` → H 0\n"}


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True)


def write_list(*items, tree=True):
    return (TREE if tree else "") + " · ".join(f"`{i}`" for i in items) + ENGINE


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
        (self.top / ".claude" / "devenv.local.md").write_text("## paths\nrecords_root: .improve\n", encoding="utf-8")
        for name in ("dispatch_check.py", "hook_agent.py", "check_old.py", "hook_return.py", "hook_context.py"):  # the base commit holds these
            (self.top / "scripts" / name).write_text("# base\n", encoding="utf-8")
        git(self.top, "add", ".")
        git(self.top, "commit", "-q", "-m", "base")
        self.area = self.top / ".improve" / "engine"
        self.area.mkdir(parents=True)
        (self.area / "_registry.md").write_text("# registry\n\n| report | status | summary |\n|---|---|---|\n",
                                                encoding="utf-8")
        (self.area / "demo-plan-goal-verdict.md").write_text(GOAL, encoding="utf-8")
        (self.tmp / "wt" / "scripts").mkdir(parents=True)
        (self.top / "outside.txt").write_text("x\n", encoding="utf-8")

    def order(self, grade="②", stage="구현", write=None, ambiguity="아니오 · ②와 ① · ②", extra="", rows=None,
              name="demo"):
        text = FIXTURE.read_text(encoding="utf-8")
        write = write if write is not None else write_list("scripts/x.py")
        rows = ROWS[grade] if rows is None else rows
        for key, value in (("GRADE", grade), ("STAGE", stage), ("AMBIGUITY", ambiguity), ("WRITE", write),
                           ("EXTRA\n", extra + "\n" if extra else ""), ("ROWS\n", rows), ("NAME", name)):
            text = text.replace(key, value)
        path = self.area / f"{name}-order.md"
        path.write_text(text, encoding="utf-8")
        return path

    def run_check(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args, "--home", str(self.home)], capture_output=True,
                              text=True, encoding="utf-8", cwd=str(self.top), timeout=60)

    def dry(self, path):
        return self.run_check("order", "--dry-run", str(path))

    def warnings(self, path):
        proc = self.dry(path)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return [ln for ln in proc.stdout.splitlines() if ln.startswith("WARNING:")]

    def fails(self, path, *needles):
        proc = self.dry(path)
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        for needle in needles:
            self.assertIn(needle, proc.stdout)
        return proc.stdout


class TestGradeWarnings(Case):
    def test_w1_grade_one_with_non_test_code_or_without_a_write_list(self):
        self.assertEqual([W1], self.warnings(self.order("①", write=write_list("scripts/x.py"))))
        self.assertEqual([W1], self.warnings(self.order("①", write=write_list("tests/test_a.py", "scripts/b.sh"))))
        self.assertEqual([], self.warnings(self.order("①", write=write_list("tests/test_a.py", "README.md"))))
        self.assertEqual([], self.warnings(self.order("②", write=write_list("scripts/x.py"))))
        path = self.order("①")
        path.write_text("\n".join(ln for ln in path.read_text(encoding="utf-8").splitlines()
                                  if not ln.startswith("쓰기 목록:")) + "\n", encoding="utf-8")
        out = self.fails(path, "order: missing line 쓰기 목록")
        self.assertIn(W1, out.splitlines())

    def test_a_write_list_of_records_paths_only_is_no_write_list(self):
        write = "(엔진 저장소 안) `.improve/engine/demo-return.md` · `.improve/engine/demo-verdict.md`"
        self.assertEqual([W1], self.warnings(self.order("①", write=write)))
        # a branch or worktree item is a write: a commit-only order stays quiet
        write = "(엔진 저장소 안) 브랜치 `feat/x`(커밋 1개) ; (엔진 저장소 안) `.improve/engine/demo-return.md`"
        self.assertEqual([], self.warnings(self.order("①", write=write)))

    def test_records_folder_paths_are_left_out_of_the_classification(self):
        # a records path that is code or not a document must neither hide W3 nor raise W1
        self.assertEqual([W3], self.warnings(self.order("③", write=write_list(
            "README.md", ".improve/engine/demo-data.json"))))
        self.assertEqual([], self.warnings(self.order("①", write=write_list(
            "tests/test_a.py", ".improve/engine/helper.py"))))
        self.assertEqual([W3], self.warnings(self.order("③", write=write_list("README.md", "<ROOT>/data.json"))))

    def test_w2_gate_code_in_several_modules_or_a_new_gate_file_below_grade_four(self):
        two = write_list("scripts/dispatch_check.py", "scripts/hook_agent.py")
        for grade in ("②", "③"):
            with self.subTest(grade=grade):
                self.assertEqual([W2], self.warnings(self.order(grade, write=two)))
        self.assertEqual([], self.warnings(self.order("④", write=two)))
        self.assertEqual([], self.warnings(self.order("②", write=write_list("scripts/dispatch_check.py"))))
        self.assertEqual([W2], self.warnings(self.order(
            "②", write=write_list("scripts/dispatch_check.py", ".claude/settings.local.json"))))
        # a new path that names a gate counts; a gate file the base commit holds does not
        self.assertEqual([W2], self.warnings(self.order("②", write=write_list("scripts/check_new.py"))))
        self.assertEqual([], self.warnings(self.order("②", write=write_list("scripts/check_old.py"))))
        self.assertEqual([], self.warnings(self.order("②", write=write_list("tests/test_check_new.py"))))

    def test_classification_gaps(self):
        # only a path under a tests folder is a test: a script named test_runner is code
        self.assertEqual([W1], self.warnings(self.order("①", write=write_list("scripts/test_runner.py"))))
        self.assertEqual([], self.warnings(self.order("①", write=write_list("tests/test_runner.py"))))
        # a new gate file that is not a .py counts, and so does a new settings file
        self.assertEqual([W2], self.warnings(self.order("②", write=write_list("scripts/check_new.sh"))))
        self.assertEqual([W2], self.warnings(self.order("②", write=write_list(".claude/settings.local.json"))))
        # an absolute path without a tree head is judged against its own repository
        other = self.tmp / "other"
        (other / "scripts").mkdir(parents=True)
        git(other, "init", "-q")
        git(other, "config", "user.email", "t@example.invalid")
        git(other, "config", "user.name", "t")
        (other / "scripts" / "check_old.py").write_text("# base\n", encoding="utf-8")
        git(other, "add", ".")
        git(other, "commit", "-q", "-m", "base")
        self.assertEqual([W2], self.warnings(self.order(
            "②", write=write_list(str(other / "scripts" / "check_new.py"), tree=False))))
        self.assertEqual([], self.warnings(self.order(
            "②", write=write_list(str(other / "scripts" / "check_old.py"), tree=False))))
        self.assertEqual([W2], self.warnings(self.order("②", write=write_list(
            str(self.top / "scripts" / "dispatch_check.py"), str(self.top / "scripts" / "hook_agent.py"),
            tree=False))))

    def test_the_hooks_that_judge_are_gate_code(self):
        self.assertEqual([W2], self.warnings(self.order("②", write=write_list(
            "scripts/hook_return.py", "scripts/hook_context.py"))))

    def test_w3_heavy_grade_on_docs_only(self):
        docs = write_list("README.md", "docs/guide.md")
        for grade in ("③", "④"):
            with self.subTest(grade=grade):
                self.assertEqual([W3], self.warnings(self.order(grade, write=docs)))
        self.assertEqual([], self.warnings(self.order("②", write=docs)))
        for rule_doc in ("CLAUDE.md", "rules/x.md", "agents/y.md", "skills/s/SKILL.md", "commands/c.md"):
            with self.subTest(rule_doc=rule_doc):
                self.assertEqual([], self.warnings(self.order("③", write=write_list("README.md", rule_doc))))
        self.assertEqual([], self.warnings(self.order("③", write=write_list("README.md", "scripts/x.py"))))

    def test_w4_upgrade_basis_one_below_grade_four(self):
        for extra in ("상향 근거: ① (여러 모듈)", "- Upgrade basis: 1", "- 상향 근거: ② · ①", "Upgrade basis: ①"):
            with self.subTest(extra=extra):
                self.assertEqual([W4], self.warnings(self.order("③", extra=extra)))
        for extra in ("상향 근거: ② (수정 패스)", "상향 근거: ③ · ④", "상향 근거: ② (① 이 아님)",
                      "상향 근거: ② · 1차 수정 실패", "상향 근거: ② (수정 패스) · H 1건", "상향 근거: ③ 1건"):
            with self.subTest(extra=extra):
                self.assertEqual([], self.warnings(self.order("③", extra=extra)))
        self.assertEqual([], self.warnings(self.order("④", extra="상향 근거: ①")))

    def test_warnings_only_at_the_implementation_stage(self):
        for stage in ("탐색", "계획", "검증", "운영"):
            with self.subTest(stage=stage):
                self.assertEqual([], self.warnings(self.order("①", stage=stage, extra="상향 근거: ①")))
        self.assertEqual([W1, W4], self.warnings(self.order("①", extra="상향 근거: ①")))

    def test_the_exit_code_does_not_change_and_the_seal_is_written(self):
        path = self.order("①", extra="상향 근거: ①")
        proc = self.run_check("order", str(path))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(W1, proc.stdout.splitlines())
        self.assertTrue((self.top / ".improve" / "state" / "dispatch-seal" / "demo.json").is_file())

    def test_failure_lines_come_before_warning_lines(self):
        path = self.order("①", ambiguity="", extra="상향 근거: ①")
        lines = self.fails(path, "order: line 등급 애매 is empty").splitlines()
        warn_at = [n for n, ln in enumerate(lines) if ln.startswith("WARNING:")]
        fail_at = [n for n, ln in enumerate(lines) if ln.startswith("order: ")]
        self.assertTrue(warn_at and fail_at, lines)
        self.assertLess(max(fail_at), min(warn_at))

    def test_a_clean_order_prints_the_pass_line_alone(self):
        proc = self.dry(self.order("②"))
        self.assertEqual(["order: PASS demo"], proc.stdout.splitlines())


    def test_a_failure_while_judging_the_warnings_never_changes_the_exit_code(self):
        spec = importlib.util.spec_from_file_location("dispatch_check_in_process", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        def broken(order):
            raise RuntimeError("Symlink loop")
        module.grade_warnings = broken
        path = self.order("②")
        buf = io.StringIO()
        cwd = os.getcwd()
        os.chdir(self.top)
        try:
            with redirect_stdout(buf):
                code = module.main(["order", "--dry-run", str(path), "--home", str(self.home)])
        finally:
            os.chdir(cwd)
        self.assertEqual(0, code, buf.getvalue())
        self.assertEqual(["order: PASS demo", "WARNING: grade warnings skipped (RuntimeError)"],
                         buf.getvalue().splitlines())

    def test_a_symlink_loop_in_the_write_list_is_not_a_failure(self):
        os.symlink(self.tmp / "wt" / "scripts" / "loop.py", self.tmp / "wt" / "scripts" / "loop.py")
        for stage in ("탐색", "구현"):
            with self.subTest(stage=stage):
                proc = self.dry(self.order("①", stage=stage, write=write_list("scripts/loop.py")))
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)


class TestAmbiguityLower(Case):
    def ok(self, ambiguity, grade="③"):
        proc = self.dry(self.order(grade, stage="탐색", ambiguity=ambiguity))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def test_the_lower_grade_chosen_passes(self):
        self.ok("예 · ③/④ · ③")
        self.ok("예 · ④와 ③ · ③")
        self.ok("예 · ②과 ③ · ② (낮은 쪽)", grade="②")
        self.ok("예 · ③/④ · ③ (게이트 코드 두 모듈, 낮은 쪽을 고른다)")

    def test_the_higher_grade_chosen_fails(self):
        self.fails(self.order("④", stage="탐색", ambiguity="예 · ③/④ · ④"), "order: line 등급 애매", "lower")

    def test_yes_alone_or_a_malformed_value_fails(self):
        for value in ("예", "예 · ③", "예 · ③/④", "예 · ③-④ · ③", "예 · ③/④ · ⑤", "예 · ③/④ · ③ 낮은 쪽"):
            with self.subTest(value=value):
                self.fails(self.order("③", stage="탐색", ambiguity=value), "order: line 등급 애매")

    def test_the_chosen_grade_must_be_the_header_grade(self):
        self.fails(self.order("④", stage="탐색", ambiguity="예 · ③/④ · ③"), "header grade")

    def test_no_keeps_the_old_form(self):
        self.ok("아니오 · ④와 ③ · ④", grade="④")
        self.ok("아니오")
        self.ok("아니오 · ③/④ · ④", grade="④")  # not ambiguous: a higher grade may be chosen

    def test_other_yes_words_and_unicode_forms_are_read_as_yes(self):
        nfd = unicodedata.normalize("NFD", "예")
        self.assertNotEqual("예", nfd)
        for head in ("네", "yes", "YES", "Yes", "\u200b예", nfd, "\ufeff예", "예\u200b"):
            with self.subTest(head=head):
                self.fails(self.order("④", stage="탐색", ambiguity=f"{head} · ③/④ · ④"), "order: line 등급 애매",
                           "lower")
                self.ok(f"{head} · ③/④ · ③")
        self.ok("yesterday · 아무 값")  # a longer word is not the yes word

    def test_one_parenthesis_only_and_two_different_grades(self):
        self.fails(self.order("③", stage="탐색", ambiguity="예 · ③/④ · ③ (a) (b)"), "order: line 등급 애매")
        self.fails(self.order("③", stage="탐색", ambiguity="예 · ③/③ · ③"), "order: line 등급 애매", "same grade")


class TestRaisedBy(Case):
    def setUp(self):
        super().setUp()
        for name in ("demo-return.md", "demo-b-verdict.md", "demo-b-judge-verdict.r2.md", "demo-b-goal-verdict.md",
                     "main-demo-verdict.md", "demo-b-order.md"):
            (self.area / name).write_text("x\n", encoding="utf-8")

    def line(self, code="T1", path=".improve/engine/demo-return.md", added="구현 뒤 검수 1"):
        return f"올린 계기: {code} · {path} · 더한 것: {added}"

    def ok(self, extra):
        proc = self.dry(self.order("②", stage="탐색", extra=extra))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def bad(self, extra, needle="올린 계기", *more):
        self.fails(self.order("②", stage="탐색", extra=extra), f"order: line {needle}", *more)

    def test_the_line_is_optional_and_the_three_pairs_pass(self):
        self.ok("")
        self.ok(self.line())
        self.ok(self.line("T2", ".improve/engine/demo-b-verdict.md", "둘째 판정 1"))
        self.ok(self.line("T3", ".improve/engine/demo-b-judge-verdict.r2.md", "계획부터 다시"))
        self.ok(self.line("T3", ".improve/engine/demo-b-goal-verdict.md", "계획부터 다시(③/④)"))

    def test_a_list_marker_and_a_parenthesis_after_the_value_are_accepted(self):
        self.ok("- " + self.line())
        self.ok(self.line("T2", ".improve/engine/demo-b-verdict.md", "둘째 판정 1 (H 1)"))

    def test_the_line_appears_once(self):
        self.bad(self.line() + "\n- " + self.line(), "올린 계기 appears 2 times")

    def test_a_wrong_code_or_pair_fails(self):
        self.bad(self.line("T4"))
        self.bad(self.line("T1", added="둘째 판정 1"))
        self.bad(self.line("T3", added="구현 뒤 검수 1"))
        self.bad("올린 계기: T1 · .improve/engine/demo-return.md")
        self.bad(self.line(added=""))

    def test_label_variants_are_the_same_line(self):
        good = "T1 · .improve/engine/demo-return.md · 더한 것: 구현 뒤 검수 1"
        bad = "T1 · .improve/engine/demo-return.md"
        for head in ("올린 계기：", "  - 올린 계기:", "* 올린 계기:", "**올린 계기:**", "**올린 계기**:", "올린 계기 :"):
            with self.subTest(head=head):
                self.ok(f"{head} {good}")
                self.bad(f"{head} {bad}")
        self.bad("올린 계기: " + good + "\n* 올린 계기： " + good, "올린 계기 appears 2 times")

    def test_the_line_below_the_first_heading_is_not_read(self):
        text = self.order("②", stage="탐색").read_text(encoding="utf-8")
        text = text.replace("## 종결 조건", "## 메모\n올린 계기: 아무 글\n\n## 종결 조건")
        path = self.order("②", stage="탐색", extra="")
        path.write_text(text, encoding="utf-8")
        proc = self.dry(path)
        self.assertEqual(0, proc.returncode, proc.stdout)

    def test_a_link_must_stay_in_the_area_before_and_after_it_is_followed(self):
        (self.area / "demo-link-return.md").symlink_to(self.top / "outside.txt")
        self.bad(self.line(path=".improve/engine/demo-link-return.md"))
        (self.top / "docs").mkdir()
        (self.top / "docs" / "anything.txt").symlink_to(self.area / "demo-return.md")
        self.bad(self.line(path="docs/anything.txt"), "올린 계기", "directly in the area folder")
        (self.area / "demo-ok-return.md").symlink_to(self.area / "demo-return.md")
        self.ok(self.line(path=".improve/engine/demo-ok-return.md"))

    def test_a_symlink_loop_as_the_evidence_path_fails_the_order_not_the_check(self):
        loop = self.area / "demo-loop-return.md"
        loop.symlink_to(loop)
        self.bad(self.line(path=".improve/engine/demo-loop-return.md"))

    def test_the_evidence_path_must_be_a_return_or_verdict_file_of_the_area(self):
        other = self.top / ".improve" / "other"
        other.mkdir()
        (other / "x-return.md").write_text("x\n", encoding="utf-8")
        self.bad(self.line(path=".improve/other/x-return.md"), "올린 계기", "directly in the area folder")
        self.bad(self.line(path=".improve/engine/missing-return.md"), "올린 계기")
        self.bad(self.line(path=".improve/engine/demo-b-order.md"))
        self.bad(self.line(path=".improve/engine/main-demo-verdict.md"))
        self.bad(self.line(path=str(self.area / "demo-return.md")))
        self.bad(self.line(path="../outside-return.md"))
        self.bad(self.line(path=".improve/engine/_registry.md"))
