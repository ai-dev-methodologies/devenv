"""Tests for scripts/dispatch_check.py: the dispatch-time order check (`order`), the area audit (`audit`) and
improve_layer_ok.

Every case builds a git repository in a temporary folder with an ignored improve layer (`records_root: .improve`)
and an `engine` area, writes orders from tests/fixtures/dispatch/order.md (NAME replaced by the order name), and
runs the script with `--home` pointed at an empty folder, so the real user layer is never read. The sample order
uses a neutral role id and relative tree paths only.
"""
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "dispatch_check.py"
FIXTURE = ROOT / "tests" / "fixtures" / "dispatch" / "order.md"
GOAL = "# goal review\nH 0 · M 1 · L 0\n"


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
        self.assertTrue(lines and all(ln.startswith("order: ") for ln in lines), proc.stdout)
        for needle in needles:
            self.assertIn(needle, proc.stdout)
        return proc.stdout


class RequiredLineTests(Case):
    def test_the_sample_order_passes(self):
        proc = self.passes(self.order(), "--dry-run")
        self.assertEqual(["order: PASS demo"], proc.stdout.splitlines())
        self.passes(self.order())  # B1 writes no seal: the same verdict without --dry-run

    def test_order_missing_each_required_line(self):
        text = self.text()
        for label, line in (("# 발주", "# 발주: 견본 구현 - 검사 견본\n"),
                            ("영역", "영역: engine · 등급: ④ · 단계: 구현\n"),
                            ("목표", "목표: 견본 검사가 통과한다. 조항: C-61 · C-65\n"),
                            ("등급 사유", "등급 사유: 게이트 판정을 새로 세운다(④).\n"),
                            ("등급 애매", "등급 애매: 아니오 · ④와 ③ · ④\n"),
                            ("역할", "역할: worker-a · opus · high\n"),
                            ("쓰기 목록", next(ln for ln in text.splitlines() if ln.startswith("쓰기 목록:")) + "\n"),
                            ("## 종결 조건", "## 종결 조건\n")):
            with self.subTest(label=label):
                self.assertIn(line, text)
                path = self.order(text=text.replace(line, "", 1))
                self.fails(path, f"order: missing line {label}")

    def test_closure_section_without_rows_and_goal_without_clause(self):
        text = self.text()
        rows = text.split("## 종결 조건\n", 1)[1].split("\n## ", 1)[0]
        self.fails(self.order(text=text.replace(rows, "\n계획 5절 초안의 C1~C9를 따른다.\n")),
                   "order: ## 종결 조건 has no - C<n> rows")
        self.fails(self.edited("조항: C-61", "C-61"), "order: missing line 목표 (조항: C-)")

    def test_a_label_twice_fails_and_lines_in_a_code_block_do_not_count(self):
        self.fails(self.edited("역할: worker-a · opus · high\n", "역할: worker-a · opus · high\n역할: x · y · z\n"),
                   "order: line 역할 appears 2 times")

    def test_ambiguity_line_empty_value(self):
        self.fails(self.edited("등급 애매: 아니오 · ④와 ③ · ④", "등급 애매:  "), "order: line 등급 애매 is empty")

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
        return other, self.order(text=self.text().replace(".improve/", ".claude/reports/"), folder=area)

    def test_an_order_of_another_repository_is_refused(self):
        other, path = self.decoy()
        self.assertEqual(0, self.run_check("order", str(path), cwd=other).returncode)
        proc = self.run_check("order", str(path))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("order: the order is in another repository", proc.stdout)
        self.assertTrue(all(ln.startswith("order: ") for ln in proc.stdout.splitlines()), proc.stdout)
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

    def test_a_goal_review_closed_at_the_cap_by_a_main_note(self):
        """Policy 4b: H left after the round cap is closed by the main session's decision (`main-<order>.md`). O9
        takes it only when the round ledger shows the cap reached for that key, with the latest file recorded."""
        self.goal("", "H 3 · M 0 · L 0")
        self.goal(".r2", "H 2 · M 1 · L 0")
        note = self.area / "main-demo-plan.md"
        note.write_text("# main\n- closed by the main decisions of the order\n", encoding="utf-8")
        self.fails(self.order(), "demo-plan-goal-verdict.r2.md line 2 says H 2")  # no ledger rows
        self.record("")
        self.fails(self.order(), "line 2 says H 2", "not recorded")  # the latest file has no row
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / "devenv.local.md").write_text("## review-rounds\nrounds: 3\n", encoding="utf-8")
        self.record(".r2")
        self.fails(self.order(), "line 2 says H 2", "2 of 3 rounds")  # below the cap
        (self.home / ".claude" / "devenv.local.md").write_text("## review-rounds\nrounds: 2\n", encoding="utf-8")
        self.passes(self.order(), "--dry-run")
        note.unlink()
        self.fails(self.order(), "line 2 says H 2", "main-demo-plan.md")
        note.write_text("# main\n", encoding="utf-8")
        self.goal(".r2", "H 2 · M 1 · L 1")  # other bytes than the recorded round
        self.fails(self.order(), "line 2 says H 2", "not recorded")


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


class UsageTests(Case):
    def test_usage_and_file_errors(self):
        path = self.order()
        for args in ((), ("order",), ("close", str(path)), ("order", "--reseal", "why", str(path)),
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


if __name__ == "__main__":
    unittest.main()
