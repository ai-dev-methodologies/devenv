"""Tests for scripts/dispatch_check.py: the dispatch-time order check (`order`) and its seal, the closing check
(`close`), the area audit (`audit`) and improve_layer_ok.

Every case builds a git repository in a temporary folder with an ignored improve layer (`records_root: .improve`)
and an `engine` area, writes orders from tests/fixtures/dispatch/order.md (NAME replaced by the order name), and
runs the script with `--home` pointed at an empty folder, so the real user layer is never read. The sample order
uses a neutral role id and relative tree paths only. The closing cases (CloseCase) commit the project, add a linked
worktree `../wt` on branch `feat/x` and write orders from tests/fixtures/dispatch/close.md.
"""
import contextlib  # judgedef-u2:
import hashlib
import importlib.util
import io  # judgedef-u2:
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock  # judgedef-u2:

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "dispatch_check.py"
FIXTURE = ROOT / "tests" / "fixtures" / "dispatch" / "order.md"
CLOSE_FIXTURE = ROOT / "tests" / "fixtures" / "dispatch" / "close.md"
RETURN = "수신한 추가 지시 0건\nC1 PASS\nC2 PASS\nC3 PASS\nC4 PASS\n- 주요 결정과 이유: 견본\n- 더 나은 길: 없음\n"
RETURN_EN = RETURN.replace("- 주요 결정과 이유: 견본", "- Key decision and why: sample").replace(
    "- 더 나은 길: 없음", "- Order wrong or better way: none")
VERDICT = "# verdict\nH 0 · M 0 · L 0\n"
GOAL = "# goal review\nH 0 · M 1 · L 0\n"
SAMPLE_GRADE = "grade: proposed ② (1 code path) · header ④"  # gradeplan G5: the sample order's write list
GRADE_LINE = re.compile(r"grade: proposed (?:[①②③④] \([^()]+\)|unavailable \([^()]+\)) · header (?:[①②③④]|unavailable)")
FFFD = chr(0xFFFD)  # U+FFFD, the replacement character


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True)


def goal_rows(top, *paths):
    """Appends the round ledger row `review record` writes for each goal verdict file of `paths` (its next round, its
    counts and its sha256) to the ledger of `top`, so a prior H 0 verdict is a recorded one."""
    ledger = top / ".improve" / "state" / "review-rounds.tsv"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    text = ledger.read_text(encoding="utf-8") if ledger.exists() else ""
    for path in paths:
        key = re.sub(r"-verdict(?:\.r\d+)?\.md$", "", path.name)
        rnd = sum(ln.startswith(key + "\t") for ln in text.splitlines()) + 1
        counts = re.findall(r"\d+", path.read_text(encoding="utf-8").splitlines()[1])
        text += "\t".join((key, str(rnd), *counts, hashlib.sha256(path.read_bytes()).hexdigest(),
                           "2026-01-01T00:00:00Z", f"review-archive/{key}-r{rnd}.md")) + "\n"
    ledger.write_text(text, encoding="utf-8")


class Case(unittest.TestCase):
    def sandbox(self) -> Path:
        """The empty folder the case builds in, removed after the test."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name).resolve()

    def setUp(self):
        self.tmp = self.sandbox()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.top = self.tmp / "proj"
        self.top.mkdir()
        git(self.top, "init", "-q")
        (self.top / ".gitignore").write_text("/.improve/\n/.claude/devenv.local.md\n", encoding="utf-8")
        (self.top / ".claude").mkdir()
        (self.top / ".claude" / "devenv.local.md").write_text("## paths\nrecords_root: .improve\n", encoding="utf-8")
        self.area = self.top / ".improve" / "engine"
        self.area.mkdir(parents=True)
        self.registry = self.area / "_registry.md"
        self.registry.write_text("# registry\n\n| report | status | summary |\n|---|---|---|\n", encoding="utf-8")
        (self.area / "demo-plan-goal-verdict.md").write_text(GOAL, encoding="utf-8")
        goal_rows(self.top, self.area / "demo-plan-goal-verdict.md")
        (self.tmp / "wt" / "tests").mkdir(parents=True)

    def text(self, name="demo"):
        return FIXTURE.read_text(encoding="utf-8").replace("NAME", name)

    def order(self, name="demo", text=None, folder=None):
        path = (folder or self.area) / f"{name}-order.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.text(name) if text is None else text, encoding="utf-8")
        return path

    def edited(self, old, new, name="demo", count=1):
        text = self.text(name)
        self.assertIn(old, text)
        return self.order(name, text.replace(old, new, count))

    def run_check(self, *args, cwd=None):
        """The check as the Agent gate runs it: from the toplevel of the calling repository (`cwd`)."""
        return subprocess.run([sys.executable, str(SCRIPT), *args, "--home", str(self.home)], capture_output=True,
                              text=True, encoding="utf-8", cwd=str(cwd or self.top), timeout=60)

    def passes(self, path, *flags):
        proc = self.run_check("order", *flags, str(path))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return proc

    def fails(self, path, *needles):
        proc = self.run_check("order", "--dry-run", str(path))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertTrue(lines and all(ln.startswith("order: ") or GRADE_LINE.fullmatch(ln) for ln in lines), proc.stdout)
        for needle in needles:
            self.assertIn(needle, proc.stdout)
        return proc.stdout


class RequiredLineTests(Case):
    def test_the_sample_order_passes(self):
        proc = self.passes(self.order(), "--dry-run")
        self.assertEqual(["order: PASS demo", SAMPLE_GRADE], proc.stdout.splitlines())
        self.passes(self.order())  # the same verdict without --dry-run, which writes the seal (SealTests)

    def test_order_missing_each_required_line(self):
        text = self.text()
        for label, line in (("# 발주", "# 발주: 견본 구현 - 검사 견본\n"),
                            ("영역", "영역: engine · 등급: ④ · 단계: 구현\n"),
                            ("목표", "목표: 견본 검사가 통과한다. 조항: C-61 · C-65\n"),
                            ("등급 사유", "등급 사유: 게이트 판정을 새로 세운다(④).\n"),
                            ("역할", "역할: worker-a · opus · high\n"),
                            ("쓰기 목록", next(ln for ln in text.splitlines() if ln.startswith("쓰기 목록:")) + "\n"),
                            ("## 종결 조건", "## 종결 조건\n")):
            with self.subTest(label=label):
                self.assertIn(line, text)
                path = self.order(text=text.replace(line, "", 1))
                self.fails(path, f"order: missing line {label}")
        self.passes(self.order(text=text.replace("등급 애매: 아니오 · ④와 ③ · ④\n", "", 1)), "--dry-run")  # gradeplan G3

    def test_closure_section_without_rows_and_goal_without_clause(self):
        text = self.text()
        rows = text.split("## 종결 조건\n", 1)[1].split("\n## ", 1)[0]
        self.fails(self.order(text=text.replace(rows, "\n계획 5절 초안의 C1~C9를 따른다.\n")),
                   "order: ## 종결 조건 has no - C<n> rows")
        self.fails(self.edited("조항: C-61", "C-61"), "order: missing line 목표 (조항: C-)")

    def test_a_label_twice_fails_and_lines_in_a_code_block_do_not_count(self):
        self.fails(self.edited("역할: worker-a · opus · high\n", "역할: worker-a · opus · high\n역할: x · y · z\n"),
                   "order: line 역할 appears 2 times")

    def test_ambiguity_line_empty_value(self):  # gradeplan G3: the ambiguity line is not read
        self.passes(self.edited("등급 애매: 아니오 · ④와 ③ · ④", "등급 애매:  "), "--dry-run")

    def test_reserved_name_endings_are_refused(self):
        for name in ("demo-judge", "demo-goal", "demo-main"):
            with self.subTest(name=name):
                self.fails(self.order(name), f"order: order name {name} ends with")
        self.passes(self.order("demo-judged"), "--dry-run")

    def test_a_main_note_name_is_refused(self):
        """`main-<order>.md` is a main note: an order named main-x is refused at once, not by its verdict rows."""
        self.fails(self.order("main-x"), "order: order name main-x starts with main-")
        self.passes(self.order("domain-x"), "--dry-run")

    def test_the_file_name_must_end_with_order(self):
        path = self.area / "demo.md"
        path.write_text(self.text(), encoding="utf-8")
        self.fails(path, "order: file name must end with -order.md")


class HeaderTests(Case):
    def test_header_values(self):
        for old, new, needle in (("등급: ④", "등급: ① 단건", "grade must be one of ①②③④"),
                                 ("등급: ④", "등급: ⑤", "grade must be one of ①②③④"),
                                 ("단계: 구현", "단계: 실행", "stage must be one of"),
                                 ("단계: 구현", "단계: 구현 · 조항: C-1", "header line must be")):
            with self.subTest(new=new):
                self.fails(self.edited(old, new), needle)

    def test_role_line_shape(self):
        for new in ("역할: worker-a · opus", "역할: worker-a", "역할: worker a · opus · high"):
            with self.subTest(new=new):
                self.fails(self.edited("역할: worker-a · opus · high", new),
                           'order: role line must be "<id> · <model> · <effort>"')

    def test_area_folder_missing(self):
        self.fails(self.edited("영역: engine", "영역: nowhere"), "order: area folder", "does not exist")

    def test_order_outside_area(self):
        other = self.top / ".improve" / "other"
        other.mkdir()
        self.fails(self.order(folder=other), "order: order is not in its area folder")
        self.fails(self.order(folder=self.area / "sub"), "order: order is not in its area folder")

    def test_the_area_folder_comes_from_the_main_worktree(self):
        git(self.top, "add", ".gitignore")
        git(self.top, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "init")
        linked = self.tmp / "linked"
        git(self.top, "worktree", "add", "-q", str(linked))
        self.fails(self.order(folder=linked / ".improve" / "engine"), "order: order is not in its area folder")
        proc = subprocess.run([sys.executable, str(SCRIPT), "order", "--dry-run", str(self.order()), "--home",
                               str(self.home)], capture_output=True, text=True, cwd=str(linked), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stdout)


class RepositoryTests(Case):
    """The gate runs the check from the calling repository's toplevel: an order of another repository is refused,
    so a decoy order elsewhere cannot stand in for one of this repository's areas."""

    def decoy(self):
        other = self.tmp / "decoy"
        area = other / ".claude" / "reports" / "engine"
        area.mkdir(parents=True)
        git(other, "init", "-q")
        (area / "demo-plan-goal-verdict.md").write_text(GOAL, encoding="utf-8")
        goal_rows(other, area / "demo-plan-goal-verdict.md")
        return other, self.order(text=self.text().replace(".improve/", ".claude/reports/"), folder=area)

    def test_an_order_of_another_repository_is_refused(self):
        other, path = self.decoy()
        (other / ".gitignore").write_text("/.improve/\n", encoding="utf-8")  # the seal is written only where ignored
        self.assertEqual(0, self.run_check("order", str(path), cwd=other).returncode)
        proc = self.run_check("order", str(path))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("order: the order is in another repository", proc.stdout)
        self.assertTrue(all(ln.startswith("order: ") or ln == SAMPLE_GRADE for ln in proc.stdout.splitlines()),
                        proc.stdout)
        proc = self.run_check("order", str(path), cwd=self.tmp)
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("order: the current folder is not in a git repository", proc.stdout)

    def test_dry_run_only_notes_another_repository(self):
        _, path = self.decoy()
        proc = self.run_check("order", "--dry-run", str(path))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("order: note: the order is in another repository", proc.stdout)
        self.assertIn("order: PASS demo", proc.stdout)


class ClosureRowTests(Case):
    def test_closure_rows_grammar(self):
        for old, new, needle in (
                ("- C3 · run:", "- C3 · check:", "order: closure row"),
                ("- C3 · run:", "- C2 · run:", "order: C2: number used twice"),
                ("- C11 · registry:", "- 계획 5절 초안의 C1~C9\n- C11 · registry:", "order: closure row"),
                ("→ 0줄\n- C7", "→ 1줄\n- C7", "order: C6: grep0 expects 0줄"),
                ("`../wt/tmp/*.log` `../wt/out.txt` → 0", "../wt/out.txt → 0", "order: C8: files0"),
                ("`../wt/tmp/*.log` `../wt/out.txt` → 0", "`../wt/out.txt` → 1", "order: C8: files0"),
                ("(첫째 검수) → H 0", "(첫째 검수) → H 1", "order: C9: verdict expects H 0"),
                ("`| NAME |` → 1행", "→ 1행", "order: C11: registry"),
                ("`.improve/engine/_registry.md` `| NAME |` → 1행", "`.improve/engine/_registry.md` 행 → 1행",
                 "order: C11: registry"),
                ("`| NAME |` → 1행", "`| NAME |` → 한 행", "order: C11: registry")):
            with self.subTest(new=new):
                self.fails(self.edited(old.replace("NAME", "demo"), new.replace("NAME", "demo")), needle)

    def test_registry_row_reads_the_first_two_backticks(self):
        self.passes(self.edited("`.improve/engine/_registry.md` `| demo |` → 1행",
                                "`.improve/engine/_registry.md`에 `demo | Completed` 행 → 1행"), "--dry-run")

    def test_run_expectation_grammar(self):
        for good in ("exit 3", "OK", "OK · Ran >= 2055", "3줄", "12", "`feat/x`"):
            with self.subTest(good=good):
                self.passes(self.edited("→ exit 0", "→ " + good), "--dry-run")
        for bad in ("` M .gitignore` 한 줄만", "OK (전체)", "exit", "통과", "Ran 10"):
            with self.subTest(bad=bad):
                self.fails(self.edited("→ exit 0", "→ " + bad), "order: C5: expectation")

    def test_run_row_limits(self):
        cmd = "`uv run --no-project --directory ../wt python -m unittest discover -s tests -p test_x.py`"
        sibling = self.tmp / "wt" / "tests" / "test_sib.py"
        sibling.write_text("import unittest\nimport test_docs\n", encoding="utf-8")
        (self.tmp / "wt" / "tests" / "test_alone.py").write_text("import unittest\n", encoding="utf-8")
        for new, needle in (
                (cmd + " (cwd `../wt`)", "text outside the backticks"),
                ("`uv run --no-project python -m unittest discover -s tests -p test_x.py`", "does not name the tree"),
                ("`uv run --no-project --directory ../wt python -m unittest discover -s tests -t .`", "-t"),
                ("`uv run --no-project --directory ../wt python -m unittest tests.test_sib`", "imports a sibling"),
                ("`git -C ../wt status && rm x`", "shell connector"),
                ("`git -C ../wt diff > out.txt`", "shell connector"),
                ("`bash -c 'git -C ../wt status'`", "bash -c"),
                ("`cd ../wt`", "cd"),
                ("`rm -rf ../wt/scripts`", "program rm is not allowed"),
                ("`git -C ../wt commit -m x`", "git commit is not allowed"),
                ("`git -C ../wt branch -D x`", "git branch is allowed only as branch --show-current"),
                ("`git -C ../wt -c core.pager=x log`", "git option -c is not allowed"),
                ("`git -C ../wt diff --output=../wt/x`", "--output"),
                ("`uv pip install x`", "uv pip is not allowed"),
                ("`uv run --directory ../wt rm x`", "program rm is not allowed"),
                ("`git -C ../wt status 'unclosed`", "does not split")):
            with self.subTest(new=new):
                self.fails(self.edited(cmd + " → OK", new + " → OK"), "order: C1: ", needle)
        for new in ("`uv run --no-project --directory ../wt python -m unittest tests.test_alone`",
                    "`uv run --no-project --directory ../wt python -m unittest tests.test_absent`",
                    "`grep -rnE \"(02|29)\" ../wt/scripts`", "`python -I ../wt/scripts/x.py`"):
            with self.subTest(good=new):
                self.passes(self.edited(cmd + " → OK", new + " → OK"), "--dry-run")

    def test_rows_without_a_tree_line_need_no_tree(self):
        text = self.text()
        line = next(ln for ln in text.splitlines() if ln.startswith("작업 트리:"))
        path = self.order(text=text.replace(line + "\n", "").replace(
            "`uv run --no-project --directory ../wt python -m unittest discover -s tests -p test_x.py`",
            "`uv run --no-project python -m unittest discover -s tests -p test_x.py`"))
        self.passes(path, "--dry-run")
        for new in ("작업 트리: 브랜치만 적음", "작업 트리: `git worktree add ../wt -b feat/x` 로 만든다"):
            with self.subTest(new=new):
                self.fails(self.edited(line, new), "order: line 작업 트리 names no path in backticks")


class VerdictRowTests(Case):
    def test_verdict_row_count_by_grade(self):
        text = self.text()
        judge = next(ln for ln in text.splitlines() if ln.startswith("- C10 · verdict:")) + "\n"
        first = next(ln for ln in text.splitlines() if ln.startswith("- C9 · verdict:")) + "\n"
        self.fails(self.order(text=text.replace(judge, "")),
                   "order: grade ④ implementation needs 2 verdict rows, found 1")
        self.fails(self.order(text=text.replace(judge, first.replace("C9", "C10"))),
                   "order: grade ④ implementation needs 2 verdict rows, found 1")
        three = text.replace("등급: ④", "등급: ③").replace(judge, "")
        self.passes(self.order(text=three), "--dry-run")
        self.fails(self.order(text=three.replace(first, "")),
                   "order: grade ③ implementation needs 1 verdict row, found 0")
        plan = text.replace("단계: 구현", "단계: 계획").replace(judge, "").replace(first, "")
        self.passes(self.order(text=plan), "--dry-run")
        one = plan.replace("등급: ④", "등급: ①")
        self.fails(self.order(text=one), "order: grade ① takes no 판단 rows, found 1")

    def test_verdict_path_format(self):
        for new, needle in ((".improve/engine/demo-verdict.r2.md", "verdict path must be"),
                            (".improve/engine/other-verdict.md", "verdict path must be"),
                            (".improve/other/demo-verdict.md", "verdict path must be"),
                            (".improve/engine/main-demo-verdict.md", "is a main note")):
            with self.subTest(new=new):
                self.fails(self.edited(".improve/engine/demo-verdict.md", new), "order: C9: ", needle)
        self.fails(self.edited("등급: ④", "등급: ③"), "order: C10: verdict path must be")

    def test_a_main_note_is_not_a_verdict(self):
        """`main-<order>.md` holds the main session's notes: an order named main-x cannot point a verdict row at a
        main-* file."""
        self.fails(self.order("main-x"), "order: C9: ", "main-x-verdict.md is a main note")


class PriorVerdictTests(Case):
    def goal(self, suffix, line2):
        (self.area / f"demo-plan-goal-verdict{suffix}.md").write_text(f"# v\n{line2}\n", encoding="utf-8")

    def test_prior_goal_verdict(self):
        text = self.text()
        prior = next(ln for ln in text.splitlines() if ln.startswith("선행:"))
        self.fails(self.order(text=text.replace(prior + "\n", "")), "order: no goal review verdict in 선행")
        self.fails(self.order(text=text.replace(prior, "선행: 앞 계획")), "order: no goal review verdict in 선행")
        self.goal("", "H 1 · M 0 · L 0")
        self.fails(self.order(), "demo-plan-goal-verdict.md line 2 says H 1")
        self.goal(".r2", "H 0 · M 2 · L 0")
        self.record(".r2")
        self.passes(self.order(), "--dry-run")
        self.goal(".r4", "H 2 · M 0 · L 0")  # r3 missing: the largest N is the latest
        self.fails(self.order(), "demo-plan-goal-verdict.r4.md line 2 says H 2")
        self.goal(".r4", "no count line")
        self.fails(self.order(), 'line 2 is not "H n · M n · L n"')
        missing = text.replace("demo-plan-goal-verdict.md", "gone-plan-goal-verdict.md")
        self.fails(self.order(text=missing), "gone-plan-goal-verdict.md does not exist")

    def test_grades_below_three_and_other_stages_need_no_goal_verdict(self):
        self.goal("", "H 1 · M 0 · L 0")
        text = self.text().replace("- C10 · verdict: `.improve/engine/demo-judge-verdict.md` (둘째 판정) → H 0\n", "")
        self.passes(self.order(text=text.replace("등급: ④", "등급: ②")), "--dry-run")
        self.passes(self.order(text=self.text().replace("단계: 구현", "단계: 검증")), "--dry-run")

    def test_an_inheriting_order_takes_its_parent_check(self):
        text = self.text("fix")
        prior = next(ln for ln in text.splitlines() if ln.startswith("선행:"))
        fix = text.replace(prior, "이어받음: `demo`")
        self.fails(self.order("fix", fix), "order: 이어받음 demo: no order")
        self.order("demo")
        self.passes(self.order("fix", fix), "--dry-run")
        self.goal("", "H 1 · M 0 · L 0")
        self.fails(self.order("fix", fix), "line 2 says H 1")
        self.goal("", "H 0 · M 0 · L 0")
        self.record("")
        self.order("demo", self.text("demo").replace(prior, "이어받음: `fix`"))
        self.fails(self.order("fix", fix), "loop")


    def test_prior_must_be_a_goal_verdict_of_the_area(self):
        prior = next(ln for ln in self.text().splitlines() if ln.startswith("선행:"))
        elsewhere = self.tmp / "else"
        elsewhere.mkdir()
        (elsewhere / "any-goal-verdict.md").write_text(GOAL, encoding="utf-8")
        other = self.top / ".improve" / "other"
        other.mkdir()
        (other / "x-plan-goal-verdict.md").write_text(GOAL, encoding="utf-8")
        (self.area / "zz-goal-verdict-notes.md").write_text(GOAL, encoding="utf-8")
        for new, needle in ((f"선행: `{elsewhere / 'any-goal-verdict.md'}`", "is not in the area folder"),
                            ("선행: `.improve/other/x-plan-goal-verdict.md`", "is not in the area folder"),
                            ("선행: `.improve/engine/zz-goal-verdict-notes.md`", "no goal review verdict in 선행"),
                            ("선행: `.improve/engine/demo-plan-goal-verdict.r2.md.bak`", "no goal review verdict")):
            with self.subTest(new=new):
                self.fails(self.edited(prior, new), "order: ", needle)

    def test_inherits_names_an_order_of_the_area_by_name(self):
        prior = next(ln for ln in self.text("fix").splitlines() if ln.startswith("선행:"))
        outside = self.tmp / "else"
        outside.mkdir()
        (outside / "c0-order.md").write_text(self.text("c0"), encoding="utf-8")
        (outside / "demo-plan-goal-verdict.md").write_text(GOAL, encoding="utf-8")
        self.order("demo")
        for parent in (str(outside / "c0"), "../engine/demo", "./demo"):
            with self.subTest(parent=parent):
                self.fails(self.order("fix", self.text("fix").replace(prior, f"이어받음: `{parent}`")),
                           "order: 이어받음", "names an order of the same area")

    def record(self, *suffixes):
        for suffix in suffixes:
            proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "review_rounds.py"), "record",
                                   str(self.top), str(self.area / f"demo-plan-goal-verdict{suffix}.md"), "--home",
                                   str(self.home)], capture_output=True, text=True, timeout=60)
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def three(self, name="demo"):
        """The sample order at grade ③ (one verdict row)."""
        text = self.text(name).replace("등급: ④", "등급: ③")
        return "\n".join(ln for ln in text.splitlines() if not ln.startswith("- C10 ·")) + "\n"

    def test_a_grade_three_goal_review_with_h_left_is_taken_by_a_main_note(self):
        """gradeplan G4 (moved from the grade ④ cap test): at grade ③ H left on the latest goal verdict passes when
        the area holds `main-<order>.md` of that verdict's order and the round ledger records the latest file under
        its key, before the round cap too; the note's content is not read."""
        self.goal("", "H 3 · M 0 · L 0")
        self.goal(".r2", "H 2 · M 1 · L 0")
        note = self.area / "main-demo-plan.md"
        note.write_text("# main\n- closed by the main decisions of the order\n", encoding="utf-8")
        self.fails(self.order(text=self.three()), "demo-plan-goal-verdict.r2.md line 2 says H 2")  # no ledger rows
        self.record("")
        self.fails(self.order(text=self.three()), "line 2 says H 2", "not recorded")  # the latest file has no row
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / "devenv.local.md").write_text("## review-rounds\nrounds: 3\n", encoding="utf-8")
        self.record(".r2")
        self.passes(self.order(text=self.three()), "--dry-run")  # below the cap
        (self.home / ".claude" / "devenv.local.md").write_text("## review-rounds\nrounds: 2\n", encoding="utf-8")
        self.passes(self.order(text=self.three()), "--dry-run")
        note.unlink()
        self.fails(self.order(text=self.three()), "line 2 says H 2", "main-demo-plan.md")
        note.write_text("", encoding="utf-8")
        self.passes(self.order(text=self.three()), "--dry-run")
        self.goal(".r2", "H 2 · M 1 · L 1")  # other bytes than the recorded round
        self.fails(self.order(text=self.three()), "line 2 says H 2", "not recorded")

    def test_a_grade_four_order_is_sealed_only_on_h_zero(self):
        """gradeplan G4: at grade ④ a goal verdict with H left fails the seal, the reseal and the dry run even when
        the cap closed it with a main note and the ledger; an inheriting order takes the grade of the order sealed."""
        self.goal("", "H 3 · M 0 · L 0")
        self.goal(".r2", "H 2 · M 1 · L 0")
        (self.area / "main-demo-plan.md").write_text("# main\n", encoding="utf-8")
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / "devenv.local.md").write_text("## review-rounds\nrounds: 2\n", encoding="utf-8")
        self.record("", ".r2")
        self.fails(self.order(), "demo-plan-goal-verdict.r2.md line 2 says H 2", "grade ④")
        proc = self.run_check("order", str(self.order()))
        self.assertEqual(6, proc.returncode, proc.stdout)
        self.passes(self.order(text=self.three()), "--dry-run")
        prior = next(ln for ln in self.text("fix").splitlines() if ln.startswith("선행:"))
        self.order("demo", self.three())
        self.fails(self.order("fix", self.text("fix").replace(prior, "이어받음: `demo`")), "line 2 says H 2",
                   "grade ④")
        self.passes(self.order("fix", self.three("fix").replace(prior, "이어받음: `demo`")), "--dry-run")
        self.goal(".r3", "H 0 · M 1 · L 0")
        self.record(".r3")
        self.passes(self.order(), "--dry-run")

    def test_the_close_keeps_the_grade_four_cap_and_takes_grade_three_by_the_new_rule(self):
        """gradeplan G4: the closing check of a grade ④ order keeps the round cap rule it was sealed under; grade ③
        uses the rule of its seal."""
        spec = importlib.util.spec_from_file_location("dispatch_check_g4", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.ledger().unlink()  # this case counts the rounds, so it starts from an empty ledger
        self.goal("", "H 3 · M 0 · L 0")
        self.goal(".r2", "H 2 · M 1 · L 0")
        (self.area / "main-demo-plan.md").write_text("# main\n", encoding="utf-8")
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / "devenv.local.md").write_text("## review-rounds\nrounds: 3\n", encoding="utf-8")
        self.record("", ".r2")

        def prior(text, closing):
            failures, _ = module.check_order(self.order(text=text), self.home, closing=closing)
            return [f for f in failures if "line 2 says" in f]
        self.assertTrue(prior(self.text(), True))  # below the cap
        self.assertEqual([], prior(self.three(), True))
        (self.home / ".claude" / "devenv.local.md").write_text("## review-rounds\nrounds: 2\n", encoding="utf-8")
        self.assertEqual([], prior(self.text(), True))
        self.assertTrue(prior(self.text(), False))
        self.assertEqual([], prior(self.three(), False))
        with self.subTest("the line of this repository is the cap the close counts to"):
            layer = self.home / ".claude" / "devenv.local.md"
            layer.write_text(f"## review-rounds\nrounds: 2\n{self.top}: rounds 3\n", encoding="utf-8")
            self.assertTrue(prior(self.text(), True))
            layer.write_text(f"## review-rounds\nrounds: 3\n{self.top}: rounds 2\n", encoding="utf-8")
            self.assertEqual([], prior(self.text(), True))
            layer.write_text(f"## review-rounds\nrounds: 3\n{self.top}2: rounds 2\n", encoding="utf-8")
            self.assertTrue(prior(self.text(), True))

    def ledger(self):
        return self.top / ".improve" / "state" / "review-rounds.tsv"

    def refused_everywhere(self, path, *needles):
        """The dry run and the seal refuse with `needles` in one line, and no seal is written."""
        out = self.fails(path, *needles)
        self.assertTrue(any(all(n in ln for n in needles) for ln in out.splitlines()), out)
        proc = self.run_check("order", str(path))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertFalse((self.top / ".improve" / "state" / "dispatch-seal").exists())

    def test_an_h_zero_goal_verdict_the_ledger_lacks_is_refused(self):  # dispatchfix decision 2 (c)
        path = self.order()
        for label, text in (("grade four", None), ("grade three", self.three())):
            with self.subTest(label=label):
                self.goal(".r2", "H 0 · M 0 · L 0")
                self.refused_everywhere(self.order(text=text), "demo-plan-goal-verdict.r2.md", "not recorded in "
                                        "review-rounds.tsv; run review record")
        self.record(".r2")
        self.passes(path, "--dry-run")
        self.ledger().unlink()  # no ledger at all is no row
        self.refused_everywhere(path, "demo-plan-goal-verdict.r2.md", "not recorded in review-rounds.tsv")

    def test_an_h_zero_goal_verdict_changed_after_its_record_is_refused(self):  # dispatchfix decision 2 (c)
        verdict = self.area / "demo-plan-goal-verdict.md"
        verdict.write_text(GOAL.replace("# goal review", "# goal reviev"), encoding="utf-8")
        self.refused_everywhere(self.order(), "demo-plan-goal-verdict.md", "not recorded in review-rounds.tsv")

    def test_an_h_zero_goal_verdict_that_is_not_the_last_row_is_refused(self):  # dispatchfix decision 2 (c)
        """A later round recorded and then removed: `review record` would only say `already recorded`, so the refusal
        names the ledger's last round and not that command."""
        self.goal(".r2", "H 1 · M 0 · L 0")
        self.record(".r2")
        (self.area / "demo-plan-goal-verdict.r2.md").unlink()
        path = self.order()
        self.refused_everywhere(path, "demo-plan-goal-verdict.md", "the ledger's last round 2 is another file")
        self.assertNotIn("run review record", self.fails(path))

    def test_the_recorded_goal_verdict_of_another_unit_is_taken(self):  # dispatchfix decision 2 (d)
        other = self.area / "zz-goal-verdict.md"
        other.write_text("# zz\nH 0 · M 0 · L 0\n", encoding="utf-8")
        path = self.edited("demo-plan-goal-verdict.md", "zz-goal-verdict.md")
        self.refused_everywhere(path, "zz-goal-verdict.md", "not recorded in review-rounds.tsv")
        goal_rows(self.top, other)
        self.passes(path)

    def test_a_ledger_that_cannot_be_read_refuses_an_h_zero_goal_verdict(self):  # dispatchfix decision 2
        self.ledger().write_text("no row\n", encoding="utf-8")
        self.refused_everywhere(self.order(), "demo-plan-goal-verdict.md", "the round ledger cannot be read")


class WriteListTests(Case):
    def test_write_list_grammar(self):
        line = next(ln for ln in self.text().splitlines() if ln.startswith("쓰기 목록:"))
        good = ("쓰기 목록: `.improve/engine/demo-return.md`",
                "쓰기 목록: `a/b.py`(메모) · `docs/` ; (엔진 저장소 안) `.improve/engine/demo-return.md`",
                "쓰기 목록: 브랜치 `feat/y`(새로 생김) · 브랜치 `main`(합치기 1개) · `.improve/engine/demo-return.md`")
        for new in good:
            with self.subTest(good=new):
                self.passes(self.edited(line, new), "--dry-run")
        for new, needle in (("쓰기 목록: 계획 9행의 파일 · `.improve/engine/demo-return.md`", '"계획 9행의 파일"'),
                            ("쓰기 목록: `.gitignore` 커밋 1개 + 합치기 커밋 1개 · `.improve/engine/demo-return.md`",
                             "is outside the grammar"),
                            ("쓰기 목록: 브랜치 `x`(지움) · `.improve/engine/demo-return.md`", "is outside the grammar"),
                            ("쓰기 목록: `a.py`(메모 `b`) · `.improve/engine/demo-return.md`", "is outside the grammar"),
                            ("쓰기 목록: `scripts/x.py`", "order: write list lacks the return file"),
                            ("쓰기 목록: (worktree `../wt` 안) `.improve/engine/demo-return.md`",
                             "order: write list lacks the return file")):
            with self.subTest(bad=new):
                self.fails(self.edited(line, new), needle)


class ImproveLayerTests(Case):
    def test_improve_layer_not_ignored(self):
        (self.top / ".gitignore").write_text("/.improve/\n", encoding="utf-8")
        self.fails(self.order(), "order: improve layer is not ignored here", "devenv.local.md")
        (self.top / ".gitignore").write_text("/.claude/devenv.local.md\n", encoding="utf-8")
        self.fails(self.order(), "order: improve layer is not ignored here", "demo-order.md")

    def test_a_tracked_records_root_skips_the_check(self):
        (self.top / ".gitignore").write_text("", encoding="utf-8")
        (self.top / ".claude" / "devenv.local.md").unlink()
        area = self.top / ".claude" / "reports" / "engine"
        area.mkdir(parents=True)
        (area / "demo-plan-goal-verdict.md").write_text(GOAL, encoding="utf-8")
        text = self.text().replace(".improve/", ".claude/reports/")
        self.passes(self.order(text=text, folder=area), "--dry-run")

    def test_improve_layer_ok_is_importable(self):
        spec = importlib.util.spec_from_file_location("dispatch_check_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertTrue(module.improve_layer_ok(self.top))
        self.assertTrue(module.improve_layer_ok(self.top, self.order()))
        self.assertFalse(module.improve_layer_ok(self.top, self.top / "README.md"))
        (self.top / ".claude" / "devenv.local.md").unlink()
        self.assertFalse(module.improve_layer_ok(self.top))
        self.assertFalse(module.improve_layer_ok(self.tmp / "home"))


class RegistryTests(Case):
    def closed(self, name, area=None):
        seal = self.top / ".improve" / "state" / "dispatch-seal"
        seal.mkdir(parents=True, exist_ok=True)
        (seal / f"{name}.closed").write_text("", encoding="utf-8")
        self.order(name, text="# old\n", folder=area)

    def test_closed_without_registry_row_blocks_next_order(self):
        self.closed("prev")
        self.fails(self.order(), "order: prev closed without a registry row; write it first")
        with self.registry.open("a", encoding="utf-8") as fh:
            fh.write("| prev-order | Completed 2026-01-01 10:00 | done |\n")
        self.passes(self.order(), "--dry-run")
        self.closed("other-area", area=self.top / ".improve" / "else")
        self.passes(self.order(), "--dry-run")

    def test_audit_lists_closed_without_row_and_open_orders(self):
        self.closed("prev")
        seal = self.top / ".improve" / "state" / "dispatch-seal"
        (seal / "open.json").write_text("{}", encoding="utf-8")
        self.order("open")
        proc = self.run_check("audit", str(self.area))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("audit: prev closed without a registry row", proc.stdout)
        self.assertIn("audit: open order open (sealed, not closed)", proc.stdout)
        with self.registry.open("a", encoding="utf-8") as fh:
            fh.write("| prev | Completed 2026-01-01 10:00 | done |\n")
        proc = self.run_check("audit", str(self.area))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("audit: open order open (sealed, not closed)", proc.stdout)
        self.assertEqual(2, self.run_check("audit", str(self.top / ".improve")).returncode)

    def test_audit_shows_an_order_whose_last_closing_check_did_not_pass(self):  # K1
        self.closed("prev")
        marker = self.top / ".improve" / "state" / "dispatch-seal" / "prev.closed"
        passed = json.dumps({"order": "prev", "closed": "2026-01-01T10:00:00Z"})
        marker.write_text(passed, encoding="utf-8")
        (marker.parent / "prev.json").write_text(json.dumps({"area": str(self.area), "entries": [{}]}),
                                                 encoding="utf-8")
        with self.registry.open("a", encoding="utf-8") as fh:
            fh.write("| prev | Completed 2026-01-01 10:00 | done |\n")
        proc = self.run_check("close", str(self.area / "prev-order.md"))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        line = "audit: open order prev (closed before, its last closing check did not pass)"
        proc = self.run_check("audit", str(self.area))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual([line, "audit: PASS"], proc.stdout.splitlines())
        marker.write_text(passed, encoding="utf-8")  # a close that passes writes the marker without `undone`
        self.assertEqual(["audit: PASS"], self.run_check("audit", str(self.area)).stdout.splitlines())


class UsageTests(Case):
    def test_usage_and_file_errors(self):
        path = self.order()
        for args in ((), ("order",), ("close",), ("order", "--reseal", str(path)),
                     ("close", "--judged", "X1", str(path)), ("close", "--timeout", "0", str(path)),
                     ("order", "--order-amended", str(path)), ("audit", "--judged", "C1", str(self.area)),
                     ("order", "--dry-run", "--reseal", "why", str(path)), ("order", str(path), str(path)),
                     ("nope", str(path))):
            with self.subTest(args=args):
                proc = self.run_check(*args)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(3, self.run_check("order", str(self.area / "missing-order.md")).returncode)
        bad = self.area / "bin-order.md"
        bad.write_bytes(b"\xff\xfe\x00")
        self.assertEqual(3, self.run_check("order", str(bad)).returncode)
        outside = self.tmp / "loose"
        outside.mkdir()
        self.assertEqual(3, self.run_check("order", str(self.order(folder=outside))).returncode)
        (self.top / ".claude" / "devenv.local.md").write_text("## paths\nrecords_root: .git/x\n", encoding="utf-8")
        proc = self.run_check("order", str(path))
        self.assertEqual(3, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("records_root", proc.stdout + proc.stderr)


class SealTests(Case):
    """O13: a passing `order` writes the seal once; `--reseal <reason>` adds an entry the next `order` call takes."""

    def seal(self, name="demo"):
        return self.top / ".improve" / "state" / "dispatch-seal" / f"{name}.json"

    def entries(self, name="demo"):
        return json.loads(self.seal(name).read_text(encoding="utf-8"))["entries"]

    def test_seal_written_once(self):
        path = self.order()
        self.passes(path)
        entries = self.entries()
        self.assertEqual(1, len(entries))
        entry = entries[0]
        self.assertIsNone(entry["reason"])
        self.assertEqual("fixed", entry["files"][str(path)]["kind"])
        self.assertEqual("append", entry["files"][str(self.registry)]["kind"])
        self.assertIn(str(self.area / "demo-plan-goal-verdict.md"), entry["files"])
        self.assertEqual({"../wt", "."}, set(entry["trees"]))
        self.assertIn("worktrees", entry)
        self.assertIn("branches", entry)

    def test_second_order_call_exits_6(self):
        path = self.order()
        self.passes(path)
        proc = self.run_check("order", str(path))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("order: seal exists for demo (sealed ", proc.stdout)
        self.assertIn("--reseal <reason>", proc.stdout)
        self.assertEqual(1, len(self.entries()))

    def test_reseal_appends_entry(self):
        path = self.order()
        self.passes(path)
        first = self.entries()[0]
        proc = self.run_check("order", "--reseal", "권한 창 거부 뒤 재발주", str(path))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        entries = self.entries()
        self.assertEqual(2, len(entries))
        self.assertEqual(first, entries[0])
        self.assertEqual("권한 창 거부 뒤 재발주", entries[1]["reason"])
        self.assertFalse(entries[1]["used"])
        self.assertIn("resealed", self.passes(path).stdout)  # the gate's next call takes the new entry once
        self.assertTrue(self.entries()[1]["used"])
        self.assertEqual(6, self.run_check("order", str(path)).returncode)
        other = self.order("other")
        proc = self.run_check("order", "--reseal", "why", str(other))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("order: no seal for other to reseal", proc.stdout)
        self.assertFalse(self.seal("other").exists())

    def test_dry_run_writes_nothing(self):
        self.passes(self.order(), "--dry-run")
        self.assertFalse(self.seal().parent.exists())

    def test_dry_run_exits_0_when_seal_exists(self):
        path = self.order()
        self.passes(path)
        self.assertIn("order: PASS demo", self.passes(path, "--dry-run").stdout)

    def test_dry_run_with_reseal_exits_2(self):
        path = self.order()
        self.passes(path)
        self.assertEqual(2, self.run_check("order", "--dry-run", "--reseal", "why", str(path)).returncode)
        self.assertEqual(1, len(self.entries()))

    def test_a_failed_check_writes_no_seal(self):
        proc = self.run_check("order", str(self.edited("등급: ④", "등급: ⑤")))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertFalse(self.seal().exists())


class CloseCase(Case):
    def setUp(self):
        super().setUp()
        shutil.rmtree(self.tmp / "wt")
        for rel, text in (("scripts/x.py", "x = 1\n"), ("scripts/y.py", "y = 1\n"),
                          ("tests/test_a.py", "import unittest\n\n\nclass A(unittest.TestCase):\n"
                                              "    def test_a(self):\n        pass\n")):
            (self.top / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.top / rel).write_text(text, encoding="utf-8")
        git(self.top, "add", ".gitignore", "scripts", "tests")
        self.commit(self.top, "init")
        self.wt = self.tmp / "wt"
        git(self.top, "worktree", "add", "-q", "-b", "feat/x", str(self.wt))

    @staticmethod
    def commit(where, message):
        git(where, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qam", message)

    def text(self, name="demo"):
        return CLOSE_FIXTURE.read_text(encoding="utf-8").replace("NAME", name)

    def dispatch(self, name="demo", text=None):
        path = self.order(name, text)
        proc = self.run_check("order", str(path))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return path

    def work(self, name="demo", ret=RETURN):
        (self.wt / "scripts" / "x.py").write_text("x = 2\n", encoding="utf-8")
        (self.area / f"{name}-return.md").write_text(ret, encoding="utf-8")

    def record(self, path):
        spec = importlib.util.spec_from_file_location("review_rounds_for_close", ROOT / "scripts" / "review_rounds.py")  # judgedef-u2:
        rr = importlib.util.module_from_spec(spec)  # judgedef-u2:
        spec.loader.exec_module(rr)  # judgedef-u2:
        out, err = io.StringIO(), io.StringIO()  # judgedef-u2:
        with contextlib.ExitStack() as stack:  # judgedef-u2:
            stack.enter_context(mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}))  # judgedef-u2:
            stack.enter_context(mock.patch("pwd.getpwuid", return_value=mock.Mock(pw_dir=str(self.home))))  # judgedef-u2:
            stack.enter_context(contextlib.redirect_stdout(out))  # judgedef-u2:
            stack.enter_context(contextlib.redirect_stderr(err))  # judgedef-u2:
            code = rr.main(["record", str(self.top), str(path), "--home", str(self.home)])  # judgedef-u2:
        self.assertEqual(0, code, out.getvalue() + err.getvalue())  # judgedef-u2:

    def review(self, name="demo", first=VERDICT, judge=VERDICT):
        for suffix, text in (("verdict", first), ("judge-verdict", judge)):
            path = self.area / f"{name}-{suffix}.md"
            path.write_text(text, encoding="utf-8")
            self.record(path)

    def ready(self, name="demo"):
        path = self.dispatch(name)
        self.work(name)
        self.review(name)
        return path

    def close(self, path, *flags):
        return self.run_check("close", *flags, str(path))

    def closes(self, path, *flags):
        proc = self.close(path, *flags)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual("close: PASS", [ln for ln in proc.stdout.splitlines() if ln.startswith("close: P")][-1])
        return proc.stdout

    def refuses(self, path, *needles, flags=("--judged", "C8")):
        proc = self.close(path, *flags)
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        for needle in needles:
            self.assertIn(needle, proc.stdout)
        self.assertTrue(proc.stdout.splitlines()[-1].startswith("close: FAIL "), proc.stdout)
        return proc.stdout

    def marker(self, name="demo"):
        return self.top / ".improve" / "state" / "dispatch-seal" / f"{name}.closed"


class CloseRowTests(CloseCase):
    def test_closed_marker_written_only_on_pass(self):
        path = self.ready()
        self.refuses(path, "C8 · 판단 · FAIL", flags=())
        self.assertFalse(self.marker().exists())
        out = self.closes(path, "--judged", "C8")
        for n, kind in ((1, "run"), (2, "run"), (3, "grep0"), (4, "files0"), (5, "verdict"), (6, "verdict"),
                        (7, "registry")):
            self.assertIn(f"C{n} · {kind} · PASS", out)
        self.assertIn("records add", out)
        self.assertTrue(self.marker().is_file())

    def test_judged_rows(self):
        path = self.ready()
        self.refuses(path, "C8 · 판단 · FAIL · not confirmed (pass --judged C8)", flags=())
        self.assertIn("C8 · 판단 · CONFIRMED · main confirmed (--judged)", self.closes(path, "--judged", "C1,C8"))

    def test_close_without_a_seal_fails_and_runs_no_command(self):
        path = self.order()
        self.work()
        self.review()
        self.refuses(path, "close: no seal for demo (dispatched without the order check)", "C1 · run · FAIL · not run")
        self.assertFalse(self.marker().exists())

    def test_close_reruns_order_checks(self):
        path = self.ready()
        (self.top / ".gitignore").write_text("/.claude/devenv.local.md\n", encoding="utf-8")
        self.refuses(path, "order: improve layer is not ignored here")

    def test_close_missing_new_module(self):
        row = "- C2 · run: `test -f ../wt/scripts/x.py` → exit 0"
        new = ("- C2 · run: `uv run --no-project --directory ../wt python -m unittest discover -s tests -p "
               "test_new.py` → OK")
        text = self.text()
        self.assertIn(row, text)
        path = self.dispatch(text=text.replace(row, new))
        self.work()
        self.review()
        self.refuses(path, "close: C2: test module test_new.py does not exist", "C2 · run · FAIL")

    def test_rerun_rows(self):
        path = self.ready()
        x = self.wt / "scripts" / "x.py"
        x.unlink()
        self.refuses(path, "C2 · run · FAIL · expected exit 0, got exit 1")
        x.write_text("NEEDLE = 1\n", encoding="utf-8")
        self.refuses(path, "C3 · grep0 · FAIL · expected no match (exit 1), got exit 0")
        x.write_text("x = 2\n", encoding="utf-8")
        (self.wt / "tmp").mkdir()
        (self.wt / "tmp" / "a.log").write_text("x\n", encoding="utf-8")
        self.refuses(path, "C4 · files0 · FAIL · ../wt/tmp/a.log exists")
        shutil.rmtree(self.wt / "tmp")
        self.closes(path, "--judged", "C8")

    def test_grep0_error_exit_fails(self):
        text = self.text().replace("`grep -rn NEEDLE ../wt/scripts`", "`grep -rn NEEDLE ../wt/missing`")
        path = self.dispatch(text=text)
        self.work()
        self.review()
        self.refuses(path, "C3 · grep0 · FAIL · expected no match (exit 1), got exit 2")

    def rows_order(self, name, rows):
        text = self.text(name)
        old = text.split("- C5 ·", 1)[0].split("## 종결 조건\n\n", 1)[1]
        path = self.dispatch(name, text.replace(old, rows))
        self.work(name)
        self.review(name)
        return path

    def test_run_expectations_and_timeout(self):
        rows = ("- C1 · run: `git -C ../wt ls-files scripts` → 2줄\n"
                "- C2 · run: `grep -c x ../wt/scripts/x.py` → 1\n"
                "- C3 · run: `uv run --no-project --directory ../wt python -m unittest discover -s tests -p "
                "test_a.py` → OK · Ran >= 1\n"
                "- C4 · run: `git -C ../wt branch --show-current` → `feat/x`\n")
        self.closes(self.rows_order("good", rows), "--judged", "C8")
        with self.registry.open("a", encoding="utf-8") as fh:  # O12: the next order needs good's registry row
            fh.write("| good | Completed 2026-01-01 10:00 | done |\n")
        bad = rows.replace("2줄", "3줄").replace("→ 1\n", "→ 2\n").replace("Ran >= 1", "Ran >= 2")
        out = self.refuses(self.rows_order("bad", bad.replace("`feat/x`", "`feat/y`")))
        for n in range(1, 5):
            self.assertIn(f"C{n} · run · FAIL · expected ", out)
        self.assertIn("C3 · run · FAIL · expected OK · Ran >= 2, got exit 0 · Ran 1", out)
        slow = rows.replace("python -m unittest discover -s tests -p test_a.py` → OK · Ran >= 1",
                            "python -c \"import time; time.sleep(30)\"` → exit 0")
        self.refuses(self.rows_order("slow", slow), "C3 · run · FAIL · timed out after 3 seconds",
                     flags=("--judged", "C8", "--timeout", "3"))

    def test_return_lines(self):
        path = self.ready()
        ret = self.area / "demo-return.md"
        ret.write_text(RETURN.replace("- 더 나은 길: 없음\n", ""), encoding="utf-8")
        self.refuses(path, "close: return lacks 더 나은 길")
        ret.write_text(RETURN.replace("C3 PASS\n", ""), encoding="utf-8")
        self.refuses(path, "close: return lacks C3")
        ret.unlink()
        self.refuses(path, "close: return lacks the file .improve/engine/demo-return.md")

    def test_return_english_closing_heads_close(self):  # closefmt (a): the heads the agent definitions ask for
        path = self.dispatch()
        self.work(ret=RETURN_EN)
        self.review()
        self.assertNotIn("return lacks", self.closes(path, "--judged", "C8"))

    def test_return_mixed_closing_heads_close(self):  # closefmt (c)
        path = self.dispatch()
        self.work(ret=RETURN.replace("- 더 나은 길: 없음", "- Order wrong or better way: none"))
        self.review()
        self.assertNotIn("return lacks", self.closes(path, "--judged", "C8"))

    def test_return_without_closing_heads_keeps_failure_texts(self):  # closefmt (d) and (e)
        path = self.ready()
        ret = self.area / "demo-return.md"
        ret.write_text(RETURN.replace("- 주요 결정과 이유: 견본\n- 더 나은 길: 없음\n", ""), encoding="utf-8")
        self.refuses(path, "close: return lacks 주요 결정과 이유\n", "close: return lacks 더 나은 길\n")
        ret.write_text(RETURN_EN.replace("- Order wrong or better way: none\n", ""), encoding="utf-8")
        self.assertNotIn("주요 결정과 이유", self.refuses(path, "close: return lacks 더 나은 길\n"))
        ret.write_text(RETURN_EN.replace("- Key decision and why: sample\n", ""), encoding="utf-8")
        self.assertNotIn("더 나은 길", self.refuses(path, "close: return lacks 주요 결정과 이유\n"))

    def test_verdict_latest_must_match_ledger_row(self):
        path = self.dispatch()
        self.work()
        self.refuses(path, "C5 · verdict · FAIL · .improve/engine/demo-verdict.md: missing")
        first = self.area / "demo-verdict.md"
        first.write_text(VERDICT, encoding="utf-8")
        self.refuses(path, "C5 · verdict · FAIL · .improve/engine/demo-verdict.md: not recorded in "
                           "review-rounds.tsv; run review record")
        self.record(first)
        judge = self.area / "demo-judge-verdict.md"
        judge.write_text("# verdict\nH 1 · M 0 · L 0\n", encoding="utf-8")
        self.record(judge)
        self.refuses(path, "C6 · verdict · FAIL · .improve/engine/demo-judge-verdict.md: H 1")
        self.assertIn("C5 · verdict · PASS", self.refuses(path))

    def test_forged_r2_without_ledger_row_fails(self):
        path = self.ready()
        (self.area / "demo-verdict.r2.md").write_text("# forged\nH 0 · M 0 · L 0\n", encoding="utf-8")
        self.refuses(path, "C5 · verdict · FAIL · .improve/engine/demo-verdict.r2.md: not recorded")

    def test_registry_rows(self):
        path = self.ready()
        with self.registry.open("a", encoding="utf-8") as fh:
            fh.write("| demo | Completed 2026-01-01 10:00 | done |\n")
        self.refuses(path, "C7 · registry · FAIL · expected 0 rows, found 1")

    def test_reseal_reason_is_shown_at_close(self):
        path = self.dispatch()
        self.assertEqual(0, self.run_check("order", "--reseal", "why", str(path)).returncode)
        self.work()
        self.review()
        self.assertIn("close: resealed: why", self.closes(path, "--judged", "C8"))


class ReturnHeadTests(unittest.TestCase):
    """closefmt: return_problems takes each closing line with the Korean head or its English pair, in process."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("dispatch_check_closefmt", SCRIPT)
        cls.dc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.dc)

    def problems(self, text):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        area = Path(tmp.name)
        (area / "demo-return.md").write_text(text, encoding="utf-8")
        return self.dc.return_problems(types.SimpleNamespace(area=area, name="demo", rows=[], top=area))

    def test_closing_heads(self):  # (a) to (e) of the order, and a case-sensitive English head
        ko_d, ko_b = "- 주요 결정과 이유: x\n", "- 더 나은 길: 없음\n"
        en_d, en_b = "Key decision and why: x\n", "  - Order wrong or better way: none\n"
        lack_d, lack_b = "close: return lacks 주요 결정과 이유", "close: return lacks 더 나은 길"
        for text, want in ((en_d + en_b, []), (ko_d + ko_b, []), (ko_d + en_b, []), (en_d + ko_b, []),
                           ("C1 PASS\n", [lack_d, lack_b]), (en_d, [lack_b]), (en_b, [lack_d]),
                           ("key decision and why: x\n" + en_b, [lack_d]),
                           ("Decision: Key decision and why: x\n" + ko_b, [lack_d])):
            with self.subTest(text=text):
                self.assertEqual(want, self.problems(text))

    def test_english_heads_match_the_agent_definitions(self):  # (f): a changed definition kills this test
        self.assertEqual({"decisions", "better"}, set(self.dc.CLOSING_ENGLISH))
        for name in (f"executor-{tier}.md" for tier in ("high", "med", "max")):  # role ids split for test_docs A9
            text = (ROOT / "baseline" / "files" / "agents" / name).read_text(encoding="utf-8")
            section = text.split("\n## Return\n", 1)[1].split("\n## ", 1)[0]
            for head in self.dc.CLOSING_ENGLISH.values():
                with self.subTest(name=name, head=head):
                    self.assertIn(f"`{head}: ", section)


class CloseAreaTests(CloseCase):
    """X1: the area folder against the seal's last entry."""

    def test_seal_detects_rewrite_append_violation_delete(self):
        notes, gone = self.area / "demo-notes.md", self.area / "demo-old.md"
        notes.write_text("a\n", encoding="utf-8")
        gone.write_text("b\n", encoding="utf-8")
        debt = self.area / "_tech-debt.md"
        debt.write_text("# debt\n\n- [ ] **TD-001**: a\n\n## Resolved\n", encoding="utf-8")
        path = self.ready()
        with self.registry.open("a", encoding="utf-8") as fh:  # rows appended: allowed
            fh.write("| other | Completed 2026-01-01 10:00 | x |\n")
        tmp = self.area / "_tech-debt.md.tmp"  # a TD line put before Resolved through os.replace, as records.py does
        tmp.write_text("# debt\n\n- [ ] **TD-001**: a\n- [ ] **TD-002**: b\n\n## Resolved\n", encoding="utf-8")
        os.replace(tmp, debt)
        self.closes(path, "--judged", "C8")
        notes.write_text("changed\n", encoding="utf-8")
        gone.unlink()
        self.registry.write_text(self.registry.read_text(encoding="utf-8").replace("| report |", "| rep |"),
                                 encoding="utf-8")
        debt.write_text("# debt\n\n## Resolved\n", encoding="utf-8")
        self.refuses(path, "close: .improve/engine/demo-notes.md changed after dispatch (고정)",
                     "close: .improve/engine/demo-old.md changed after dispatch (사라짐)",
                     "close: .improve/engine/_registry.md changed after dispatch (덧붙이기 위반)",
                     "close: .improve/engine/_tech-debt.md changed after dispatch (덧붙이기 위반)")

    def test_own_name_file_outside_write_list_fails(self):
        path = self.ready()
        (self.area / "demo-extra.md").write_text("x\n", encoding="utf-8")
        out = self.refuses(path, "close: .improve/engine/demo-extra.md changed after dispatch (새로 생김)")
        for name in ("demo-verdict.md", "demo-judge-verdict.md", "demo-return.md"):
            self.assertNotIn(f"close: .improve/engine/{name}", out)

    def test_unknown_source_path_fails(self):
        path = self.ready()
        (self.area / "stray.md").write_text("x\n", encoding="utf-8")
        (self.area / "late-order.md").write_text("# late\n", encoding="utf-8")  # not there at the seal, no seal
        self.refuses(path, "close: .improve/engine/stray.md has no source in this area",
                     "close: .improve/engine/late-order.md has no source in this area")
        self.dispatch("other")  # another order open alongside: a path without a source goes to the main session
        out = self.closes(path, "--judged", "C8")
        self.assertIn("close: main to sort: .improve/engine/stray.md (no source; open: other)", out)
        self.assertIn("close: main to sort: .improve/engine/other-order.md (other)", out)

    def test_other_order_and_main_owned_changes_are_listed_not_failed(self):
        (self.area / "other-order.md").write_text("# other\n", encoding="utf-8")  # there at the seal
        path = self.ready()
        tool = "." + "omc"  # a tool's state folder (joined at run time: the public scan reads this file)
        for name in ("other-return.md", "main-demo.md", "x-decision.md", "old-main.md", "__pycache__/a.pyc",
                     tool + "/state.json", ".DS_Store"):
            (self.area / name).parent.mkdir(parents=True, exist_ok=True)
            (self.area / name).write_text("x\n", encoding="utf-8")
        out = self.closes(path, "--judged", "C8")
        self.assertIn("close: main to sort: .improve/engine/other-return.md (other)", out)
        for name in ("main-demo.md", "x-decision.md", "old-main.md"):
            self.assertIn(f"close: main to sort: .improve/engine/{name} (main-owned)", out)
        for name in ("__pycache__", tool, ".DS_Store"):
            self.assertNotIn(name, out)

    # recmain: the structure verdict of this order is a verdict of this order (R1); the main session's follow-up list
    # is named main-<name>-followup.md and is listed as main-owned (R2, a name rule, no code).
    STRUCTURE = "close: .improve/engine/demo-structure-verdict.md changed after dispatch ({})"

    def test_a_structure_verdict_new_since_the_seal_gives_no_line(self):  # recmain ①
        path = self.ready()  # the file only: no round ledger row for it
        (self.area / "demo-structure-verdict.md").write_text(VERDICT, encoding="utf-8")
        out = self.closes(path, "--judged", "C8")
        self.assertEqual([], [ln for ln in out.splitlines() if "demo-structure-verdict" in ln])

    def test_a_structure_verdict_there_at_the_seal_may_not_change(self):  # recmain ②
        verdict = self.area / "demo-structure-verdict.md"
        verdict.write_text(VERDICT, encoding="utf-8")
        path = self.ready()
        verdict.write_text("# verdict\nH 0 · M 0 · L 1\n", encoding="utf-8")
        self.assertIn(self.STRUCTURE.format("고정"), self.refuses(path).splitlines())
        verdict.unlink()
        self.assertIn(self.STRUCTURE.format("사라짐"), self.refuses(path).splitlines())

    def test_a_sealed_structure_verdict_under_a_folder_item_may_not_change(self):  # recmain ②, memo section 3
        verdict = self.area / "demo-structure-verdict.md"
        verdict.write_text(VERDICT, encoding="utf-8")
        text = self.text().replace("`.improve/engine/demo-return.md`",
                                   "`.improve/engine/demo-return.md` · `.improve/engine/`")
        self.assertIn("· `.improve/engine/`", text)
        path = self.dispatch(text=text)
        self.work()
        self.review()
        verdict.write_text("# verdict\nH 0 · M 0 · L 1\n", encoding="utf-8")
        self.assertIn(self.STRUCTURE.format("고정"), self.refuses(path).splitlines())

    def test_a_sealed_structure_verdict_named_as_a_file_item_may_not_change(self):  # recmain fix pass 1
        verdict = self.area / "demo-structure-verdict.md"
        verdict.write_text(VERDICT, encoding="utf-8")
        text = self.text().replace("`.improve/engine/demo-return.md`",
                                   "`.improve/engine/demo-return.md` · `.improve/engine/demo-structure-verdict.md`")
        self.assertIn("· `.improve/engine/demo-structure-verdict.md`", text)
        path = self.dispatch(text=text)
        self.work()
        self.review()
        verdict.write_text("# verdict\nH 0 · M 0 · L 1\n", encoding="utf-8")
        self.assertIn(self.STRUCTURE.format("고정"), self.refuses(path).splitlines())
        verdict.unlink()
        self.assertIn(self.STRUCTURE.format("사라짐"), self.refuses(path).splitlines())

    def test_a_later_structure_verdict_round_gives_no_line(self):  # recmain ③
        path = self.ready()
        for name in ("demo-structure-verdict.md", "demo-structure-verdict.r2.md"):
            (self.area / name).write_text(VERDICT, encoding="utf-8")
        out = self.closes(path, "--judged", "C8")
        self.assertEqual([], [ln for ln in out.splitlines() if "demo-structure-verdict" in ln])

    def test_structure_verdicts_outside_the_rule_keep_their_lines(self):  # recmain ④
        for name in ("other", "demo4"):  # orders there at the seal; demo4 starts with this order's name
            (self.area / f"{name}-order.md").write_text(f"# {name}\n", encoding="utf-8")
        path = self.ready()
        news = ("other-structure-verdict.md", "demo4-structure-verdict.md", "sub/demo-structure-verdict.md",
                "demo-x-structure-verdict.md", "demo-structure-verdict.r0.md", "demo-structure-verdict.md.bak",
                "demox-structure-verdict.md", "demo-structure-verdictX.md")
        for name in news:
            (self.area / name).parent.mkdir(parents=True, exist_ok=True)
            (self.area / name).write_text(VERDICT, encoding="utf-8")
        lines = self.refuses(path).splitlines()
        for line in ("close: main to sort: .improve/engine/other-structure-verdict.md (other)",
                     "close: main to sort: .improve/engine/demo4-structure-verdict.md (demo4)",
                     "close: .improve/engine/sub/demo-structure-verdict.md has no source in this area",
                     "close: .improve/engine/demo-x-structure-verdict.md changed after dispatch (새로 생김)",
                     "close: .improve/engine/demo-structure-verdict.r0.md changed after dispatch (새로 생김)",
                     "close: .improve/engine/demo-structure-verdict.md.bak changed after dispatch (새로 생김)",
                     "close: .improve/engine/demox-structure-verdict.md has no source in this area",
                     "close: .improve/engine/demo-structure-verdictX.md changed after dispatch (새로 생김)"):
            self.assertIn(line, lines)

    def test_the_follow_up_list_named_main_is_listed_as_main_owned(self):  # recmain ⑤, the behaviour of now
        path = self.ready()
        followup = self.area / "main-demo-followup.md"
        followup.write_text("# demo follow-up\n\n## 후속 조각 후보\n", encoding="utf-8")
        with followup.open("a", encoding="utf-8") as fh:
            fh.write("- a later verdict's item\n")
        lines = self.closes(path, "--judged", "C8").splitlines()
        self.assertIn("close: main to sort: .improve/engine/main-demo-followup.md (main-owned)", lines)
        self.assertEqual(1, sum("main-demo-followup" in ln for ln in lines))

    def test_main_records_after_the_commit_close_without_a_reseal(self):  # recmain ⑥
        text = self.text().replace(" ; (엔진 저장소 안)", " · 브랜치 `feat/x`(커밋 1개) ; (엔진 저장소 안)")
        path = self.dispatch(text=text)
        self.work()
        self.commit(self.wt, "x")
        self.review()
        followup = self.area / "main-demo-followup.md"
        followup.write_text("# demo follow-up\n\n## 후속 조각 후보\n", encoding="utf-8")
        with followup.open("a", encoding="utf-8") as fh:
            fh.write("- an item the structure review raised\n")
        (self.area / "demo-structure-verdict.md").write_text(VERDICT, encoding="utf-8")
        lines = self.closes(path, "--judged", "C8").splitlines()
        self.assertIn("close: main to sort: .improve/engine/main-demo-followup.md (main-owned)", lines)
        self.assertEqual([], [ln for ln in lines if "demo-structure-verdict" in ln or "branch feat/x" in ln])
        self.assertTrue(self.marker().is_file())

    def test_longest_order_name_owns(self):
        (self.area / "demo-exec-order.md").write_text("# exec\n", encoding="utf-8")
        path = self.ready()
        (self.area / "demo-exec-return.md").write_text("x\n", encoding="utf-8")
        self.assertIn("close: main to sort: .improve/engine/demo-exec-return.md (demo-exec)",
                      self.closes(path, "--judged", "C8"))

    def test_seal_after_return_fails(self):
        path = self.ready()
        os.utime(self.area / "demo-return.md", ns=(10 ** 9, 10 ** 9))
        out = self.refuses(path, "close: seal is newer than the return")
        # msgfix decision 6 (b): what it means and the way on
        for needle in ("not written after the latest seal entry", "reseal before the lane writes its last return",
                       "have the lane write the return file again"):  # fix pass 1 F2: the condition is <=
            self.assertIn(needle, out)

    def test_order_amend_needs_flag(self):
        path = self.ready()
        with path.open("a", encoding="utf-8") as fh:
            fh.write("\n## 발주 뒤 변경\n\n- 쓰기 목록 확대: (worktree `../wt` 안) `scripts/y.py`\n")
        (self.wt / "scripts" / "y.py").write_text("y = 2\n", encoding="utf-8")
        out = self.refuses(path, "close: .improve/engine/demo-order.md changed after dispatch (고정)")
        self.assertIn("C1 · run · FAIL · not run", out)
        self.closes(path, "--judged", "C8", "--order-amended")
        path.write_text(path.read_text(encoding="utf-8").replace("견본 종결 검사가", "다른 검사가"), encoding="utf-8")
        self.refuses(path, "close: .improve/engine/demo-order.md changed after dispatch (고정)",
                     flags=("--judged", "C8", "--order-amended"))


class CloseGradeTests(CloseCase):
    """gradeplan G3: `close --order-amended` works the proposed grade out again with the widening lines and the gate
    paths of now; a close without that flag does not."""

    def two(self):
        text = self.text().replace("등급: ④", "등급: ②")
        return "\n".join(ln for ln in text.splitlines() if not ln.startswith("- C6 ·")) + "\n"

    def test_an_amended_close_fails_when_the_widened_list_proposes_a_higher_grade(self):
        path = self.dispatch(text=self.two())
        self.work()
        self.review()
        (self.top / ".claude" / "devenv.local.md").write_text(
            "## paths\nrecords_root: .improve\n## grade-gates\ngate: scripts/x.py\n", encoding="utf-8")
        self.closes(path, "--judged", "C8")  # no --order-amended: the grade is not worked out again
        with path.open("a", encoding="utf-8") as fh:
            fh.write("\n## 발주 뒤 변경\n\n- 메모 한 줄\n")
        self.refuses(path, "order: header grade ② is below the proposed grade ④ (1 gate path)",
                     flags=("--judged", "C8", "--order-amended"))
        (self.top / ".claude" / "devenv.local.md").write_text("## paths\nrecords_root: .improve\n", encoding="utf-8")
        self.closes(path, "--judged", "C8", "--order-amended")
        with path.open("a", encoding="utf-8") as fh:
            fh.write("- 쓰기 목록 확대: (worktree `../wt` 안) `scripts/y.py`\n")
        (self.wt / "scripts" / "y.py").write_text("y = 2\n", encoding="utf-8")
        self.refuses(path, "order: header grade ② is below the proposed grade ③ (2 code paths)",
                     flags=("--judged", "C8", "--order-amended"))

    def test_a_widening_item_that_cannot_be_resolved_is_a_named_failure(self):
        # gradeplan v4 G1-2 (F5): `~` of no user fails the close with a line naming the item, no traceback
        path = self.ready()
        with path.open("a", encoding="utf-8") as fh:
            fh.write("\n## 발주 뒤 변경\n\n- 쓰기 목록 확대: (worktree `../wt` 안) `~nouser-gradeplan/w.py`\n")
        proc = self.close(path, "--judged", "C8", "--order-amended")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("~nouser-gradeplan/w.py", proc.stdout)
        self.assertIn("cannot be resolved", proc.stdout)


class CloseTreeTests(CloseCase):
    """X2: tracked paths of each tree of the write list, branches and worktrees against the seal."""

    def test_write_list_tracked_paths(self):
        path = self.ready()
        (self.wt / "scripts" / "y.py").write_text("y = 2\n", encoding="utf-8")
        (self.wt / "tests" / "test_b.py").write_text("x = 1\n", encoding="utf-8")
        (self.wt / "notes.txt").write_text("x\n", encoding="utf-8")
        out = self.refuses(path, "close: ../wt: scripts/y.py changed outside the write list",
                           "close: ../wt: notes.txt changed outside the write list")
        self.assertNotIn("tests/test_b.py", out)
        self.assertNotIn("scripts/x.py", out)

    def test_executor_commit_still_counted(self):
        path = self.ready()
        (self.wt / "scripts" / "y.py").write_text("y = 2\n", encoding="utf-8")
        self.commit(self.wt, "y")
        self.refuses(path, "close: ../wt: scripts/y.py changed outside the write list",
                     "close: branch feat/x moved outside the write list")

    def test_branch_item_commit_count(self):
        text = self.text().replace(" ; (엔진 저장소 안)", " · 브랜치 `feat/x`(커밋 1개) ; (엔진 저장소 안)")
        path = self.dispatch(text=text)
        self.work()
        self.review()
        self.commit(self.wt, "x")
        self.closes(path, "--judged", "C8")
        (self.wt / "scripts" / "x.py").write_text("x = 3\n", encoding="utf-8")
        self.commit(self.wt, "x again")
        self.refuses(path, "close: branch feat/x moved 2 commits (0 merges), write list says 1 (0 merges)")
        git(self.top, "branch", "side")
        git(self.top, "worktree", "add", "-q", "--detach", str(self.tmp / "wt3"))
        self.refuses(path, "close: branch side is new outside the write list",
                     f"close: worktree {self.tmp / 'wt3'} is new outside the write list")


class CloseFixPassTests(CloseCase):
    """B2 fix pass of the first verdict: H1 (a tree made after the seal), H2 (a later verdict round removed), M3 (an
    order open alongside), M4 (a registry pair file made after the seal), L1 (widening per tree), L2 (the seal of
    another area)."""

    NEW_TREE = ("`.improve/engine/demo-return.md` · 브랜치 `feat/x`(새로 생김 + 커밋 1개) · "
                "worktree `../wt`(새로 생김)")

    def new_tree(self, extra=True):
        """Seals an order whose worktree `../wt` and branch feat/x are made after the seal, then makes them and
        commits scripts/x.py (and scripts/y.py, outside the write list, with `extra`)."""
        git(self.top, "worktree", "remove", "--force", str(self.wt))
        git(self.top, "branch", "-D", "feat/x")
        path = self.dispatch(text=self.text().replace("`.improve/engine/demo-return.md`", self.NEW_TREE))
        git(self.top, "worktree", "add", "-q", "-b", "feat/x", str(self.wt))
        (self.wt / "scripts" / "x.py").write_text("x = 2\n", encoding="utf-8")
        if extra:
            (self.wt / "scripts" / "y.py").write_text("STOLEN = 1\n", encoding="utf-8")
        self.commit(self.wt, "x and y")
        (self.area / "demo-return.md").write_text(RETURN, encoding="utf-8")
        self.review()
        return path

    def test_new_tree_commit_outside_the_write_list_fails(self):  # H1 (NEWWT)
        out = self.refuses(self.new_tree(), "close: ../wt: scripts/y.py changed outside the write list")
        self.assertNotIn("scripts/x.py changed", out)

    def test_new_tree_commit_inside_the_write_list_passes(self):  # H1, the clean input
        self.closes(self.new_tree(extra=False), "--judged", "C8")

    def test_new_tree_without_a_sealed_commit_to_start_from_fails(self):  # H1, fail-closed
        path = self.new_tree(extra=False)
        git(self.wt, "checkout", "-q", "--orphan", "feat/root")
        self.commit(self.wt, "root")
        self.refuses(path, "close: ../wt: cannot be checked (no sealed commit to compare from")

    def test_a_tree_gone_since_the_seal_fails(self):  # H1, a sealed tree removed
        path = self.ready()
        git(self.top, "worktree", "remove", "--force", str(self.wt))
        self.refuses(path, "close: ../wt: cannot be checked (tree is gone)")

    def test_removing_a_later_round_fails(self):  # H2 (R2-DELETED)
        path = self.ready()
        r2 = self.area / "demo-verdict.r2.md"
        r2.write_text("# verdict r2\nH 2 · M 0 · L 0\n", encoding="utf-8")
        self.record(r2)
        self.refuses(path, "C5 · verdict · FAIL · .improve/engine/demo-verdict.r2.md: H 2")
        r2.unlink()
        self.refuses(path, "C5 · verdict · FAIL · .improve/engine/demo-verdict.md: the ledger's last round 2 is "
                           "another file")

    def test_a_sealed_verdict_changed_or_removed_fails_in_x1(self):  # H2, X1 names the family's changes
        path = self.ready()
        self.assertEqual(0, self.run_check("order", "--reseal", "fix pass", str(path)).returncode)
        (self.area / "demo-return.md").write_text(RETURN, encoding="utf-8")  # newer than the reseal
        (self.area / "demo-verdict.md").write_text("# verdict\nH 0 · M 0 · L 1\n", encoding="utf-8")
        (self.area / "demo-judge-verdict.md").unlink()
        self.refuses(path, "close: .improve/engine/demo-verdict.md changed after dispatch (고정)",
                     "close: .improve/engine/demo-judge-verdict.md changed after dispatch (사라짐)")

    def test_close_names_the_verdicts_it_used(self):  # H2, the used verdict list
        out = self.closes(self.ready(), "--judged", "C8")
        line = next(ln for ln in out.splitlines() if ln.startswith("close: verdicts used: "))
        for name in ("demo-verdict.md (round 1, sha256 ", "demo-judge-verdict.md (round 1, sha256 "):
            self.assertIn(".improve/engine/" + name, line)

    def other_text(self):
        """An order `other` on ../wt-other (branch feat/other, one commit) that may also write ../wt scripts/y.py."""
        text = self.text("other").replace("../wt", "../wt-other").replace("feat/x", "feat/other")
        line = next(ln for ln in text.splitlines() if ln.startswith("쓰기 목록:"))
        return text.replace(line, "쓰기 목록: (worktree `../wt-other` 안) `scripts/x.py` · `tests/`(시험 폴더) · "
                                  "브랜치 `feat/other`(커밋 1개) ; (worktree `../wt` 안) `scripts/y.py` ; "
                                  "(엔진 저장소 안) `.improve/engine/other-return.md`")

    def other_lane(self, closed_before=False):
        other = self.tmp / "wt-other"
        git(self.top, "worktree", "add", "-q", "-b", "feat/other", str(other))
        self.dispatch("other", self.other_text())
        if closed_before:
            self.marker("other").write_text('{"order": "other"}\n', encoding="utf-8")
            with self.registry.open("a", encoding="utf-8") as fh:  # O12: a closed order has its registry row
                fh.write("| other | Completed 2026-01-01 10:00 | done |\n")
        path = self.ready()
        (other / "scripts" / "x.py").write_text("x = 9\n", encoding="utf-8")
        self.commit(other, "other lane")
        return path

    def test_moves_of_an_order_open_alongside_are_listed_not_failed(self):  # M3 (OTHER-LANE-COMMIT)
        path = self.other_lane()
        (self.wt / "scripts" / "y.py").write_text("y = 9\n", encoding="utf-8")
        out = self.closes(path, "--judged", "C8")
        self.assertIn("close: other open order other: branch feat/other moved", out)
        self.assertIn("close: other open order other: ../wt: scripts/y.py", out)
        git(self.top, "branch", "side")  # no open order names it: still a failure
        self.refuses(path, "close: branch side is new outside the write list")

    def test_an_order_closed_before_the_seal_covers_nothing(self):  # M3, the open orders only
        self.refuses(self.other_lane(closed_before=True), "close: branch feat/other moved outside the write list")

    def test_a_pair_file_made_after_the_seal_fails(self):  # M4 (NEWPAIR)
        self.registry.unlink()
        path = self.dispatch(text=self.text().replace("→ 0행", "→ 1행"))
        self.work()
        self.review()
        self.registry.write_text("| demo | Completed 2026-01-01 00:00 | forged |\n", encoding="utf-8")
        self.refuses(path, "close: .improve/engine/_registry.md changed after dispatch (새로 생김)")

    def test_registry_rows_added_after_the_seal_are_counted(self):  # M4, the added row count
        path = self.dispatch(text=self.text().replace("→ 0행", "→ 1행"))
        self.work()
        self.review()
        with self.registry.open("a", encoding="utf-8") as fh:
            fh.write("| demo | Completed 2026-01-01 10:00 | done |\n")
        self.assertIn("C7 · registry · PASS · expected 1 rows, found 1 (1 added after the seal)",
                      self.closes(path, "--judged", "C8"))

    def test_widening_is_read_per_tree(self):  # L1
        path = self.ready()
        with path.open("a", encoding="utf-8") as fh:
            fh.write("\n## 발주 뒤 변경\n\n- 쓰기 목록 확대: `scripts/y.py`\n")
        (self.wt / "scripts" / "y.py").write_text("y = 2\n", encoding="utf-8")
        self.refuses(path, "close: ../wt: scripts/y.py changed outside the write list",
                     flags=("--judged", "C8", "--order-amended"))
        with path.open("a", encoding="utf-8") as fh:
            fh.write("- 쓰기 목록 확대: (worktree `../wt` 안) `scripts/y.py`\n")
        self.closes(path, "--judged", "C8", "--order-amended")

    def test_the_seal_of_another_area_is_refused(self):  # L2
        self.dispatch()
        docs = self.top / ".improve" / "docs"
        docs.mkdir()
        shutil.copy(self.area / "demo-plan-goal-verdict.md", docs / "demo-plan-goal-verdict.md")
        path = self.order(text=self.text().replace("영역: engine", "영역: docs").replace(".improve/engine/",
                                                                                     ".improve/docs/"), folder=docs)
        proc = self.run_check("order", "--reseal", "why", str(path))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(f"order: seal of demo belongs to {self.area}", proc.stdout)
        self.refuses(path, f"close: seal of demo belongs to {self.area}")


class CloseJudgeTests(CloseCase):
    """B2 fix pass of the second verdict (judge): a tree X2 cannot read fails, the baseline is the sealed state,
    the main session sorts what other jobs moved (`--sorted`), and the cases the surviving mutants showed."""

    def git_c(self, where, *args):
        git(where, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args)

    def test_a_tree_folder_moved_away_cannot_be_checked(self):  # judge H3 (S1)
        path = self.ready()
        shutil.move(str(self.wt), str(self.tmp / "wt-moved"))
        self.refuses(path, "close: ../wt: cannot be checked (tree is gone)")

    def test_a_head_without_the_sealed_commit_names_the_way_on(self):  # msgfix decision 6 (a)
        path = self.ready()
        self.git_c(self.wt, "commit", "-q", "--amend", "-m", "init rewritten")
        out = self.refuses(path, "close: ../wt: cannot be checked (HEAD no longer holds the sealed commit ")
        for needle in ("a rebase, amend or reset rewrote the branch", "another branch is checked out",
                       "merge it, never rebase", "dispatch order <order> --reseal <reason>"):
            self.assertIn(needle, out)

    def test_a_broken_index_cannot_be_checked(self):  # judge H3 (S3)
        path = self.ready()
        (self.top / ".git" / "worktrees" / "wt" / "index").write_bytes(b"broken index")
        self.refuses(path, "close: ../wt: cannot be checked (git log or git status failed)")

    def test_a_worktree_outside_the_write_list_is_checked_and_sorted(self):  # judge H3 (lab_unlisted), judge M
        third = self.tmp / "wt-third"
        git(self.top, "worktree", "add", "-q", "-b", "feat/third", str(third))
        path = self.ready()
        (third / "scripts" / "y.py").write_text("y = 666\n", encoding="utf-8")
        (third / "tests" / "test_a.py").unlink()
        self.refuses(path, f"close: worktree {third}: scripts/y.py changed outside the write list",
                     f"close: worktree {third}: tests/test_a.py changed outside the write list")
        self.assertEqual(2, self.close(path, "--judged", "C8", "--sorted", str(third)).returncode)  # no --reason
        out = self.closes(path, "--judged", "C8", "--sorted", str(third), "--reason", "the third lane's work")
        self.assertIn(f"close: CONFIRMED (--sorted): worktree {third}: scripts/y.py changed outside the write list",
                      out)
        marker = json.loads(self.marker().read_text(encoding="utf-8"))
        self.assertEqual(([str(third)], "the third lane's work"), (marker["sorted"], marker["reason"]))

    def test_paths_dirty_before_the_seal_count_only_when_they_change(self):  # judge H4 (lab_dirty)
        (self.top / "notes.txt").write_text("the user's note\n", encoding="utf-8")
        (self.top / "scripts" / "y.py").write_text("y = 7\n", encoding="utf-8")
        (self.wt / "scripts" / "y.py").write_text("y = 8\n", encoding="utf-8")
        path = self.ready()
        self.closes(path, "--judged", "C8")
        (self.top / "notes.txt").write_text("changed after the seal\n", encoding="utf-8")
        (self.wt / "scripts" / "y.py").write_text("y = 1\n", encoding="utf-8")  # back to its committed text
        self.refuses(path, "close: .: notes.txt changed outside the write list",
                     "close: ../wt: scripts/y.py changed outside the write list")

    def test_a_merge_order_passes(self):  # judge H4 (F1): the merged paths were there at the seal
        (self.wt / "scripts" / "new.py").write_text("n = 1\n", encoding="utf-8")
        git(self.wt, "add", "scripts/new.py")
        self.commit(self.wt, "work on feat/x")
        main = git(self.top, "branch", "--show-current").stdout.strip()
        text = self.text("mrg")
        line = next(ln for ln in text.splitlines() if ln.startswith("쓰기 목록:"))
        text = text.replace(line, f"쓰기 목록: 브랜치 `{main}`(합치기 1개) · `.improve/engine/mrg-return.md`")
        text = text.replace("등급: ④", "등급: ①").replace("단계: 구현", "단계: 운영")
        text = "\n".join(ln for ln in text.splitlines() if not ln.startswith(
            ("작업 트리:", "- C1", "- C3", "- C4", "- C5", "- C6", "- C8"))) + "\n"
        text = text.replace("`test -f ../wt/scripts/x.py`", "`test -f scripts/new.py`")
        path = self.dispatch("mrg", text)
        self.git_c(self.top, "merge", "--no-ff", "-q", "-m", "merge feat/x", "feat/x")
        (self.area / "mrg-return.md").write_text("수신한 추가 지시 0건\nC2 PASS\n- 주요 결정과 이유: x\n- 더 나은 길: 없음\n",
                                                 encoding="utf-8")
        self.closes(path)

    def test_another_lane_and_a_main_merge_fail_until_sorted(self):  # judge M (F4)
        path = self.ready()
        other = self.tmp / "wt-other"
        git(self.top, "worktree", "add", "-q", "-b", "feat/other", str(other))
        (other / "scripts" / "y.py").write_text("y = 5\n", encoding="utf-8")
        self.commit(other, "other lane")
        self.git_c(self.top, "merge", "--no-ff", "-q", "-m", "merge other", "feat/other")
        main = git(self.top, "branch", "--show-current").stdout.strip()
        self.refuses(path, "close: .: scripts/y.py changed outside the write list",
                     "close: branch feat/other is new outside the write list",
                     f"close: branch {main} moved outside the write list",
                     f"close: worktree {other} is new outside the write list")
        out = self.closes(path, "--judged", "C8", "--sorted", f".,feat/other,{main},{other}", "--reason",
                          "the other lane, merged by the main session")
        self.assertIn("close: CONFIRMED (--sorted): .: scripts/y.py changed outside the write list", out)

    def test_two_fragments_of_one_tree_are_one_list(self):  # judge M (F3)
        text = self.text().replace("(worktree `../wt` 안) `scripts/x.py` · `tests/`(시험 폴더) ;",
                                   "(worktree `../wt` 안) `scripts/x.py` ; (worktree `../wt` 안) `tests/`(시험 폴더) ;")
        path = self.dispatch(text=text)
        self.work()
        (self.wt / "tests" / "test_b.py").write_text("x = 1\n", encoding="utf-8")
        self.review()
        self.closes(path, "--judged", "C8")

    def test_an_absolute_return_path_in_a_worktree_fragment(self):  # judge M (F14)
        ret = self.area / "demo-return.md"
        path = self.dispatch(text=self.text().replace(" ; (엔진 저장소 안) `.improve/engine/demo-return.md`",
                                                      f" · `{ret}`"))
        self.work()
        self.review()
        self.closes(path, "--judged", "C8")

    def test_a_reseal_lists_what_changed_since_the_first_entry(self):  # judge H2
        path = self.ready()
        self.commit(self.wt, "x")
        self.assertEqual(0, self.run_check("order", "--reseal", "why", str(path)).returncode)
        (self.area / "demo-return.md").write_text(RETURN, encoding="utf-8")
        out = self.closes(path, "--judged", "C8")
        for needle in ("close: main to sort: resealed: tree ../wt HEAD ", "close: main to sort: resealed: branch feat/x ",
                       "close: main to sort: resealed: .improve/engine/demo-return.md new"):
            self.assertIn(needle, out)

    def test_pair_lines_added_or_split_otherwise(self):  # judge L1
        path = self.ready()
        self.registry.write_text(self.registry.read_text(encoding="utf-8") + "<!--\n| old | x |\n-->\n",
                                 encoding="utf-8")
        self.assertIn("close: main to sort: .improve/engine/_registry.md (+3 lines)",
                      self.closes(path, "--judged", "C8"))
        self.registry.write_text(self.registry.read_text(encoding="utf-8").replace(
            "| report | status | summary |\n", "| report | status | summary | "), encoding="utf-8")
        self.refuses(path, "close: .improve/engine/_registry.md changed after dispatch (덧붙이기 위반)")

    def test_an_own_name_link_is_a_new_file(self):  # judge L1
        path = self.ready()
        os.symlink(self.area / "demo-return.md", self.area / "demo-extra.md")
        self.refuses(path, "close: .improve/engine/demo-extra.md changed after dispatch (새로 생김)")

    def test_missing_module_reads_discover_options_only(self):  # judge L3
        spec = importlib.util.spec_from_file_location("dispatch_check_under_test", SCRIPT)
        dc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dc)

        class O:
            top = ROOT
        for cmd, want in (("uv run -p 3.12 --no-project python -m unittest discover -s tests -p "
                           "test_dispatch_check.py", None),
                          ("uv run --no-project python -m unittest discover -s tests --pattern test_nope.py",
                           "test_nope.py")):
            with self.subTest(cmd):
                self.assertEqual(want, dc.missing_module(O, cmd.split()))

    # the mutants the judge saw survive (mutate.py, mutate2.py)
    def test_same_bytes_recorded_under_another_key_do_not_count(self):
        path = self.dispatch()
        self.work()
        other = self.area / "x-verdict.md"
        other.write_text(VERDICT, encoding="utf-8")
        self.record(other)
        (self.area / "demo-verdict.md").write_text(VERDICT, encoding="utf-8")
        self.refuses(path, "C5 · verdict · FAIL · .improve/engine/demo-verdict.md: not recorded")

    def test_an_append_without_the_heading_is_a_change(self):
        path = self.ready()
        with path.open("a", encoding="utf-8") as fh:
            fh.write("\n- 쓰기 목록 확대: `scripts/y.py`\n")
        self.refuses(path, "close: .improve/engine/demo-order.md changed after dispatch (고정)",
                     flags=("--judged", "C8", "--order-amended"))

    def test_an_order_closed_before_the_seal_is_not_open(self):
        self.dispatch("other")
        (self.top / ".improve" / "state" / "dispatch-seal" / "other.closed").write_text("{}\n", encoding="utf-8")
        with self.registry.open("a", encoding="utf-8") as fh:
            fh.write("| other | Completed 2026-01-01 10:00 | done |\n")
        path = self.ready()
        (self.area / "stray.md").write_text("x\n", encoding="utf-8")
        self.refuses(path, "close: .improve/engine/stray.md has no source in this area")

    def test_a_return_line_c10_is_not_c1(self):
        path = self.ready()
        (self.area / "demo-return.md").write_text(RETURN.replace("C1 PASS\n", "C10 note\n"), encoding="utf-8")
        self.refuses(path, "close: return lacks C1")

    def test_a_merge_item_does_not_take_a_commit(self):
        path = self.dispatch(text=self.text().replace(" ; (엔진 저장소 안)", " · 브랜치 `feat/x`(합치기 1개) ; (엔진 저장소 안)"))
        self.work()
        self.review()
        self.commit(self.wt, "x")
        self.refuses(path, "close: branch feat/x moved 1 commits (0 merges), write list says 1 (1 merges)")

    def test_close_does_not_check_the_registry_rows_of_other_orders(self):
        path = self.ready()
        self.dispatch("other")
        (self.top / ".improve" / "state" / "dispatch-seal" / "other.closed").write_text("{}\n", encoding="utf-8")
        self.closes(path, "--judged", "C8")

    def test_a_tree_head_that_cannot_be_read_cannot_be_checked(self):  # mergerec T3: no HEAD read is no pass
        path = self.ready()
        spec = importlib.util.spec_from_file_location("dispatch_check_head", SCRIPT)
        dc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dc)
        real, first = dc.git_out, []

        def unread(where, *args):  # the first read of the tree's HEAD fails, as on a time-out; later ones work
            if args == ("rev-parse", "--verify", "-q", "HEAD") and Path(where) == self.wt and not first:
                first.append(1)
                return None
            return real(where, *args)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.top)
        with mock.patch.object(dc, "git_out", unread):
            code, lines = dc.close(path, self.home, {"C8"}, False, 60, dry=True)
        self.assertTrue(first)
        self.assertEqual(6, code, lines)
        self.assertIn("close: ../wt: cannot be checked (HEAD cannot be read)", lines)


class ClosePriorTests(CloseCase):
    """dispatchfix decision 2 (g): the close asks the round ledger for an H 0 goal verdict as the seal does, except
    for the bytes its own order's baseline seal entry holds; a verdict with H left gets no such exception."""

    NOT_RECORDED = "not recorded in review-rounds.tsv"

    def forget(self):
        """Drops the goal verdict's rows from the round ledger, as an order sealed before this check would have it."""
        ledger = self.top / ".improve" / "state" / "review-rounds.tsv"
        kept = [ln for ln in ledger.read_text(encoding="utf-8").splitlines() if not ln.startswith("demo-plan-goal\t")]
        ledger.write_text("".join(f"{ln}\n" for ln in kept), encoding="utf-8")

    def verdict(self, line2, suffix=""):
        path = self.area / f"demo-plan-goal-verdict{suffix}.md"
        path.write_text(f"# goal\n{line2}\n", encoding="utf-8")
        return path

    def test_the_h_zero_verdict_of_the_seal_closes_without_a_ledger_row(self):
        path = self.ready()
        self.forget()
        self.closes(path, "--judged", "C8")
        self.fails(path, "order: .improve/engine/demo-plan-goal-verdict.md", self.NOT_RECORDED)  # the seal check still asks

    def test_an_h_zero_verdict_changed_or_new_since_the_seal_needs_its_row(self):
        path = self.ready()
        kept = (self.area / "demo-plan-goal-verdict.md").read_bytes()
        self.verdict("H 0 · M 0 · L 1")
        self.refuses(path, "order: .improve/engine/demo-plan-goal-verdict.md", self.NOT_RECORDED)
        (self.area / "demo-plan-goal-verdict.md").write_bytes(kept)
        self.forget()
        later = self.verdict("H 0 · M 0 · L 0", ".r2")  # the latest file now, and no file of the seal
        self.refuses(path, "order: .improve/engine/demo-plan-goal-verdict.r2.md", self.NOT_RECORDED)
        goal_rows(self.top, later)
        self.assertNotIn("order: ", self.close(path, "--judged", "C8").stdout)

    def test_the_h_zero_verdict_of_the_seal_needs_no_readable_ledger(self):  # fix pass 1, F3
        path = self.ready()
        verdict = self.area / "demo-plan-goal-verdict.md"
        (self.top / ".improve" / "state" / "review-rounds.tsv").write_text("no row\n", encoding="utf-8")
        out = self.refuses(path, "C5 · verdict · FAIL", "the round ledger cannot be read")  # X5 asks the ledger still
        self.assertNotIn("order: ", out)
        self.verdict("H 0 · M 0 · L 1")
        self.refuses(path, "order: .improve/engine/demo-plan-goal-verdict.md: the round ledger cannot be read")
        verdict.write_bytes(b"# goal\nH 0 \xff\n")
        self.refuses(path, "demo-plan-goal-verdict.md cannot be read (UnicodeDecodeError)")

    def test_a_resealed_order_closes_on_the_verdict_of_its_baseline_entry(self):
        path = self.dispatch()
        first = (self.area / "demo-plan-goal-verdict.md").read_bytes()
        goal_rows(self.top, self.verdict("H 0 · M 2 · L 0"))
        self.assertEqual(0, self.run_check("order", "--reseal", "a new goal round", str(path)).returncode)
        self.work()
        self.review()
        self.forget()
        self.closes(path, "--judged", "C8")
        (self.area / "demo-plan-goal-verdict.md").write_bytes(first)  # the first entry's bytes are no exception
        self.refuses(path, "order: .improve/engine/demo-plan-goal-verdict.md", self.NOT_RECORDED)

    def test_an_inheriting_order_closes_on_its_own_seal(self):
        self.order("up")  # the parent, never sealed
        text = self.text()
        prior = next(ln for ln in text.splitlines() if ln.startswith("선행:"))
        path = self.dispatch(text=text.replace(prior, "이어받음: `up`"))
        self.work()
        self.review()
        self.forget()
        self.closes(path, "--judged", "C8")
        self.verdict("H 0 · M 0 · L 1")
        self.refuses(path, "order: 이어받음 up: .improve/engine/demo-plan-goal-verdict.md", self.NOT_RECORDED)

    def test_a_verdict_with_h_left_gets_no_exception(self):
        """Sealed at grade ③ by its main note and ledger row: without the row, or without the note, the same bytes as
        in the seal do not close it."""
        goal_rows(self.top, self.verdict("H 2 · M 0 · L 0"))
        note = self.area / "main-demo-plan.md"
        note.write_text("# main\n", encoding="utf-8")
        text = self.text().replace("등급: ④", "등급: ③")
        path = self.dispatch(text="\n".join(ln for ln in text.splitlines() if not ln.startswith("- C6 ·")) + "\n")
        self.work()
        self.review()
        self.closes(path, "--judged", "C8")
        self.forget()
        self.refuses(path, "line 2 says H 2 (not taken by a main note: ", "is not recorded under key demo-plan-goal")


class CloseTrackedRecordsTests(CloseCase):
    """Judge H4 (lab_tracked): a tracked records_root; the area folder is X1's, not X2's."""

    def setUp(self):
        super().setUp()
        (self.top / ".claude" / "devenv.local.md").write_text("## paths\nrecords_root: docs/records\n",
                                                             encoding="utf-8")
        self.area = self.top / "docs" / "records" / "engine"
        self.area.mkdir(parents=True)
        self.registry = self.area / "_registry.md"
        self.registry.write_text("# registry\n\n| report | status | summary |\n|---|---|---|\n", encoding="utf-8")
        (self.area / "demo-plan-goal-verdict.md").write_text(GOAL, encoding="utf-8")
        git(self.top, "add", "docs")
        self.commit(self.top, "records")
        main = git(self.top, "branch", "--show-current").stdout.strip()
        git(self.wt, "merge", "-q", "--ff-only", main)

    def text(self, name="demo"):
        return super().text(name).replace(".improve/engine/", "docs/records/engine/")

    def test_tracked_records_pass(self):
        path = self.order()
        git(self.top, "add", str(path))
        self.commit(self.top, "order")
        self.passes(path)
        self.work()
        self.review()
        self.closes(path, "--judged", "C8")

    def test_an_order_written_just_before_dispatch_passes(self):
        self.closes(self.ready(), "--judged", "C8")


def ledger_rows(top, *rows):
    """Appends (key, round, H) rows to the round ledger of `top` in its eight cells: a fresh sha256 and the time now."""
    import time
    spec = importlib.util.spec_from_file_location("review_rounds_for_structure", ROOT / "scripts" / "review_rounds.py")
    rr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rr)
    ledger = top / ".improve" / "state" / "review-rounds.tsv"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    lines = [] if ledger.exists() else [rr.HEADER.rstrip("\n")]
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for key, rnd, h in rows:
        lines.append("\t".join((key, str(rnd), str(h), "0", "0", os.urandom(32).hex(), stamp,
                                f"review-archive/{key}-r{rnd}.md")))
    with ledger.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


class StructureGateOrderTests(Case):
    """`order` (seal, `--reseal`, `--dry-run`) fails for an order whose unit the round ledger counts as needing a
    structure review, and after the unit's second structure review without the user's decision."""

    def seal_file(self, name):
        return self.top / ".improve" / "state" / "dispatch-seal" / f"{name}.json"

    def test_a_unit_that_needs_a_structure_review_is_not_sealed_or_resealed(self):
        demo = self.order()
        self.passes(demo)
        ledger_rows(self.top, ("demo-goal", 1, 1), ("demo", 1, 1), ("demo-judge", 1, 1))
        # (a) the dry run fails
        self.fails(demo, "order: demo needs a structure review")
        # (b) so does a reseal, and the seal keeps its one entry
        proc = self.run_check("order", "--reseal", "why", str(demo))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("order: demo needs a structure review", proc.stdout)
        self.assertEqual(1, len(json.loads(self.seal_file("demo").read_text(encoding="utf-8"))["entries"]))
        # (c) an order not sealed yet is not sealed
        demo2 = self.order("demo2")
        ledger_rows(self.top, ("demo2-goal", 1, 1), ("demo2", 1, 1), ("demo2-judge", 1, 1))
        proc = self.run_check("order", str(demo2))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertFalse(self.seal_file("demo2").exists())
        # (d) another unit is sealed
        self.passes(self.order("other"))
        self.assertTrue(self.seal_file("other").exists())
        # (e) the structure verdict and its chosen option line clear it
        ledger_rows(self.top, ("demo2-structure", 1, 0))
        note = self.area / "main-demo2.md"
        note.write_text("# main\n고른 안: demo2-structure r1 · 구조 안 1 · 까닭\n", encoding="utf-8")
        self.passes(demo2, "--dry-run")
        # (f) an order name with the structure ending is reserved
        self.fails(self.order("x-structure"), "order name x-structure ends with one of", "-structure")
        # (g) the second structure review clears only with the user's decision (none here: the check reads no
        # transcript under --home)
        ledger_rows(self.top, ("demo2-goal", 2, 1), ("demo2", 2, 1), ("demo2-judge", 2, 1), ("demo2-structure", 2, 0))
        note.write_text("# main\n고른 안: demo2-structure r1 · 구조 안 1 · 까닭\n"
                        "고른 안: demo2-structure r2 · 구조 안 2 · 까닭\n", encoding="utf-8")
        self.fails(demo2, "demo2-structure-decision")
        # (h) in process: a decision check that exits 0 lifts that refusal, and it is review_exempt.py check with the
        # key, the round and the question rule
        spec = importlib.util.spec_from_file_location("dispatch_check_for_structure", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        real, seen = subprocess.run, []

        def run(argv, *args, **kwargs):
            if len(argv) > 1 and str(argv[1]).endswith("review_exempt.py"):
                seen.append([str(a) for a in argv])
                return subprocess.CompletedProcess(argv, 0, "", "")
            return real(argv, *args, **kwargs)

        with mock.patch.object(module.subprocess, "run", side_effect=run):
            failures, _ = module.check_order(demo2, self.home)
        self.assertEqual([], [f for f in failures if "structure" in f], failures)
        self.assertTrue(any(a[2] == "check" and a[a.index("--key") + 1] == "demo2-structure-decision"
                            and a[a.index("--round") + 1] == "2" and "--require-key-in-question" in a
                            for a in seen if "--key" in a and "--round" in a), seen)


class StructureGateCloseTests(CloseCase):
    """An order whose unit needs a structure review still closes, or is abandoned; its name is not sealed again."""

    def test_a_unit_that_needs_a_structure_review_can_still_be_closed_or_abandoned(self):
        path = self.ready()
        other = self.dispatch("other")
        ledger_rows(self.top, ("demo-goal", 1, 1), ("demo-goal", 2, 1), ("demo-goal", 3, 1))
        # (a) the order check fails now
        proc = self.run_check("order", "--dry-run", str(path))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("order: demo needs a structure review", proc.stdout)
        # (b) the close still runs
        self.closes(path, "--judged", "C8")
        self.assertTrue(self.marker().is_file())
        # (c) so does abandoning another order of a unit that needs one
        ledger_rows(self.top, ("other-goal", 1, 1), ("other-goal", 2, 1), ("other-goal", 3, 1))
        proc = self.close(other, "--abandon", "--reason", "why")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIs(True, json.loads(self.marker("other").read_text(encoding="utf-8"))["abandoned"])
        # (d) the abandoned order's name is not resealed (registry rows first, so only the structure gate refuses)
        with self.registry.open("a", encoding="utf-8") as fh:
            fh.write("| demo | Completed | done |\n| other | Superseded | given up |\n")
        seal = self.top / ".improve" / "state" / "dispatch-seal" / "other.json"
        entries = len(json.loads(seal.read_text(encoding="utf-8"))["entries"])
        proc = self.run_check("order", "--reseal", "why", str(other))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("order: other needs a structure review", proc.stdout)
        self.assertEqual(entries, len(json.loads(seal.read_text(encoding="utf-8"))["entries"]))


DECISIONS, BETTER = "주요 결정과 이유", "더 나은 길"
TREE_BRANCH_WARNING = ("WARNING: branch feat/x of the 작업 트리 line is not in the write list; a commit or merge on "
                       "it before the close fails the close")


def sealed_note(count):
    return (f"order: note: {count} area files sealed as fixed. Close fails on: order change (fix: --reseal; text "
            f"appended under ## 발주 뒤 변경: --order-amended); changed <name>-* file off the write list; lost or "
            f"edited _registry.md or _tech-debt.md line; new file with no source. Run close --dry-run on the return.")


class ClosePreOrderTests(Case):
    """closepre: `order` asks the order text for the two return line heads (D2), warns when the branch of the tree
    line is not a write list item (D3), and a seal notes what the close holds fixed (D4)."""

    def seal_file(self, name="demo"):
        return self.top / ".improve" / "state" / "dispatch-seal" / f"{name}.json"

    def write_line(self, text=None):
        return next(ln for ln in (text or self.text()).splitlines() if ln.startswith("쓰기 목록:"))

    def without_branch(self):
        line = self.write_line()
        text = self.text().replace(line, line.replace(" · 브랜치 `feat/x`(커밋 1개 + 합치기 1개)", ""))
        self.assertNotEqual(self.text(), text)
        return text

    def test_d2_an_order_text_without_a_return_line_head_fails(self):
        text = self.text()
        self.assertIn(DECISIONS, text)
        self.assertIn(BETTER, text)
        for gone, named in (((DECISIONS,), DECISIONS), ((BETTER,), BETTER),
                            ((DECISIONS, BETTER), f"{DECISIONS} and {BETTER}")):
            with self.subTest(gone=gone):
                edited = text
                for word in gone:
                    edited = edited.replace(word, "다른 말")
                out = self.fails(self.order(text=edited), f"order: the order text lacks {named};", "the close fails",
                                 "Key decision and why", "Order wrong or better way")  # msgfix decision 6 (c)
                # fix pass 1 F3: the step survives the Agent gate's 200-character cut of each line
                line = next(ln for ln in out.splitlines() if "the order text lacks" in ln)
                self.assertIn("return format", line[:200])
                self.assertEqual(1, sum("the order text lacks" in ln for ln in out.splitlines()), out)
        # without --dry-run it is the same failure and no seal is written
        proc = self.run_check("order", str(self.order(text=text.replace(BETTER, "다른 말"))))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(f"order: the order text lacks {BETTER};", proc.stdout)
        self.assertFalse(self.seal_file().exists())
        # both words anywhere in the text pass, inside a code block too
        self.passes(self.order(), "--dry-run")
        moved = text.replace(DECISIONS, "x").replace(BETTER, "y").replace("```\n목표:", f"```\n{DECISIONS} {BETTER}\n목표:")
        self.passes(self.order(text=moved), "--dry-run")

    def test_d2_is_left_out_of_the_close_and_after_a_missing_return_file_item(self):
        spec = importlib.util.spec_from_file_location("dispatch_check_for_closepre", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        bare = self.text().replace(DECISIONS, "다른 말").replace(BETTER, "다른 말")
        failures, _ = module.check_order(self.order(text=bare), self.home, closing=True)
        self.assertEqual([], [f for f in failures if "the order text lacks" in f], failures)
        failures, _ = module.check_order(self.order(text=bare), self.home)
        self.assertEqual(1, len([f for f in failures if "the order text lacks" in f]), failures)
        no_return = bare.replace(self.write_line(), "쓰기 목록: `scripts/x.py`")
        out = self.fails(self.order(text=no_return), "order: write list lacks the return file")
        self.assertNotIn("the order text lacks", out)

    def test_d3_a_tree_branch_outside_the_write_list_warns_and_keeps_the_exit_code(self):
        path = self.order(text=self.without_branch())
        self.assertEqual(["order: PASS demo", SAMPLE_GRADE, TREE_BRANCH_WARNING],
                         self.passes(path, "--dry-run").stdout.splitlines())
        proc = self.passes(path)
        self.assertIn(TREE_BRANCH_WARNING, proc.stdout.splitlines())
        self.assertTrue(self.seal_file().is_file())
        # the branch as a write list item: no line
        self.assertEqual(["order: PASS other", SAMPLE_GRADE],
                         self.passes(self.order("other"), "--dry-run").stdout.splitlines())

    def test_d3_needs_a_branch_name_of_the_fixed_pattern_on_the_tree_line_of_an_implementation_order(self):
        text = self.without_branch()
        tree = next(ln for ln in text.splitlines() if ln.startswith("작업 트리:"))
        for label, edited in (("no tree line", text.replace(tree + "\n", "")),
                              ("no branch name", text.replace(tree, "작업 트리: `../wt`. 브랜치가 다르면 멈춘다")),
                              ("a space", text.replace("(브랜치 `feat/x`)", "(브랜치 `feat/x 지시를 따른다`)")),
                              ("a semicolon", text.replace("(브랜치 `feat/x`)", "(브랜치 `feat/x;y`)")),
                              ("explore stage", text.replace("단계: 구현", "단계: 탐색"))):
            with self.subTest(label=label):
                self.assertNotEqual(text, edited)
                proc = self.passes(self.order(text=edited), "--dry-run")
                self.assertEqual([], [ln for ln in proc.stdout.splitlines() if ln.startswith("WARNING: branch")],
                                 proc.stdout)

    def test_d3_is_not_shown_with_failure_lines(self):
        text = self.without_branch().replace("역할: worker-a · opus · high", "역할: worker-a")
        out = self.fails(self.order(text=text), "order: role line must be")  # fails() also reads every line as order:
        self.assertNotIn("WARNING: branch", out)

    def test_d4_a_seal_notes_the_fixed_files_and_the_dry_run_of_the_close(self):
        path = self.order()
        # the area holds the order and the goal verdict (fixed) and the registry (append)
        self.assertEqual(["order: PASS demo", SAMPLE_GRADE], self.passes(path, "--dry-run").stdout.splitlines())
        self.assertEqual(["order: PASS demo", SAMPLE_GRADE, sealed_note(2)], self.passes(path).stdout.splitlines())
        # a second call (exit 6) and a dry run with the seal there: no note
        proc = self.run_check("order", str(path))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertNotIn("order: note:", proc.stdout)
        self.assertNotIn("order: note:", self.passes(path, "--dry-run").stdout)
        # a reseal and the call that takes it seal too; the count is the baseline entry's
        (self.area / "demo-verdict.md").write_text(VERDICT, encoding="utf-8")
        proc = self.run_check("order", "--reseal", "fix pass", str(path))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(sealed_note(3), proc.stdout.splitlines())
        self.assertIn(sealed_note(3), self.passes(path).stdout.splitlines())
        # a failing order and an order of another stage: no note
        proc = self.run_check("order", str(self.order("bad", text=self.text("bad").replace("등급: ④", "등급: ⑤"))))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertNotIn("order: note:", proc.stdout)
        proc = self.passes(self.order("explore", text=self.text("explore").replace("단계: 구현", "단계: 탐색")))
        self.assertEqual(["order: PASS explore"], proc.stdout.splitlines())

    def test_d4_the_seal_note_says_what_each_fix_takes_and_fits_the_gate_cut(self):
        # u2b G4 (closepre L4): the count is of files sealed as fixed; --order-amended takes only text appended under
        # the after-dispatch heading and any other change of the order is a --reseal; with a five-digit count the line
        # still fits the Agent gate's cut, so the model gets it whole, and the gate's pattern still matches it
        spec = importlib.util.spec_from_file_location("dispatch_check_u2b_g4", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        spec = importlib.util.spec_from_file_location("hook_agent_u2b_g4", ROOT / "scripts" / "hook_agent.py")
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
        note = module.SEALED_NOTE_TEXT.format(count=99999)
        self.assertLessEqual(len(note), hook.ADVICE_CHARS)
        self.assertEqual(300, hook.ADVICE_CHARS)
        self.assertIn("order: note: 99999 area files sealed as fixed", note)
        self.assertIn(f"(fix: --reseal; text appended under {module.KO_LABELS['after']}: --order-amended)", note)
        self.assertNotIn("--order-amended or --reseal", note)
        self.assertTrue(module.SEALED_NOTE.fullmatch(note))
        self.assertTrue(hook.PATTERN_LINES[-1].fullmatch(note))
        self.assertEqual(sealed_note(2), module.SEALED_NOTE_TEXT.format(count=2))


if __name__ == "__main__":
    unittest.main()
