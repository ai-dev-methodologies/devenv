"""Tests for `dispatch_check.py plan` (gradeplan U2): the proposed grade of a write list built from `--tree` and
`--paths`, the procedure lines of that grade, the order template it writes, the self check of that template, the
refusal of an order with a placeholder left in it, and the Bash guard of hook_read.py for a subagent's `plan`.

Every case builds a git repository in a temporary folder with an ignored improve layer, an `engine` area and a
linked worktree `../wt` on branch `fix/demo`, and runs the script with `--home` pointed at an empty folder. Each case
writes its own order name, so no case reads a file another case wrote. This module imports no other test module.
"""
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "dispatch_check.py"
HOOK = ROOT / "scripts" / "hook_read.py"
BASH_FIXTURE = ROOT / "tests" / "fixtures" / "hooks" / "read_bash.json"
LAYER = "## paths\nrecords_root: .improve\n"
ROLE = "역할: <<role-id>> · <<role-model>> · <<role-effort>>\n"  # order revision 3: the main session fills it
UNFILLED = re.compile(r"order: unfilled placeholders? on lines? \d+(?:, \d+)*; fill each before the order is checked")
PROCEDURES = {
    "①": ["procedure: implement"],
    "②": ["procedure: implement", "procedure: review (+1 confirm)"],
    "③": ["procedure: plan", "procedure: goal-review", "procedure: implement", "procedure: review (+1 confirm)"],
    "④": ["procedure: design main", "procedure: goal-review (+1 confirm)", "procedure: implement",
          "procedure: review (+1 confirm)", "procedure: second-judgment (+1 confirm) {lane}"],
}


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True)


def load(name="dispatch_check"):
    spec = importlib.util.spec_from_file_location(f"{name}_plan_in_process", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
        self.layer()
        (self.top / "scripts" / "x.py").write_text("# base\n", encoding="utf-8")
        git(self.top, "add", ".")
        git(self.top, "commit", "-q", "-m", "base")
        self.area = self.top / ".improve" / "engine"
        self.area.mkdir(parents=True)
        (self.area / "_registry.md").write_text("# registry\n\n| report | status | summary |\n|---|---|---|\n",
                                                encoding="utf-8")
        self.wt = self.tmp / "wt"
        git(self.top, "worktree", "add", "-q", str(self.wt), "-b", "fix/demo")

    def layer(self, extra=""):
        (self.top / ".claude" / "devenv.local.md").write_text(LAYER + extra, encoding="utf-8")

    def second(self):
        """The second-judgment lane rules_layer reads for this project now (no lane name is written in this file)."""
        rl = load("rules_layer")
        return rl.second_judgment(rl.user_file(self.home)[0], rl.project_file(self.top)[0])[0]

    def runner(self, *tests):
        (self.wt / "scripts" / "test_runner.py").write_text("# runner\n", encoding="utf-8")
        (self.wt / "tests").mkdir(exist_ok=True)
        for name in tests:
            (self.wt / "tests" / name).write_text("# test\n", encoding="utf-8")

    def run_script(self, *args, env=None):
        return subprocess.run([sys.executable, str(SCRIPT), *args, "--home", str(self.home)], capture_output=True,
                              text=True, encoding="utf-8", cwd=str(self.top), timeout=120, env=env)

    def plan(self, name, paths, *extra, tree="../wt", area=None, env=None):
        return self.run_script("plan", str(area or self.area), name, "--tree", tree, "--paths", paths, *extra,
                               env=env)

    def fill(self, path, branch):
        text = path.read_text(encoding="utf-8")
        for holder, value in (("<<title>>", "t"), ("<<goal>>", "g"), ("<<clause>>", "1"), ("<<role-id>>", "lane-a"),
                              ("<<role-model>>", "model-a"), ("<<role-effort>>", "high"), ("<<branch>>", branch),
                              ("<<context>>", "c"), ("<<decisions>>", "d"), ("<<test-command>>", "x.py")):
            text = text.replace(holder, value)
        path.write_text(text, encoding="utf-8")

    def goal(self, name, h, suffix="", record=True):
        """Writes the goal verdict of `name` with `h` findings H and, with `record`, its round ledger row."""
        path = self.area / f"{name}-goal-verdict{suffix}.md"
        path.write_text(f"# goal\nH {h} · M 0 · L 0\n", encoding="utf-8")
        if record:
            ledger = self.top / ".improve" / "state" / "review-rounds.tsv"
            ledger.parent.mkdir(parents=True, exist_ok=True)
            text = ledger.read_text(encoding="utf-8") if ledger.exists() else ""
            rnd = sum(ln.startswith(f"{name}-goal\t") for ln in text.splitlines()) + 1
            row = (f"{name}-goal", rnd, h, 0, 0, hashlib.sha256(path.read_bytes()).hexdigest(),
                   "2026-01-01T00:00:00Z", f"review-archive/{name}-goal-r{rnd}.md")
            ledger.write_text(text + "\t".join(map(str, row)) + "\n", encoding="utf-8")
        return path

    def dry(self, path):
        return self.run_script("order", "--dry-run", str(path))

    def order_path(self, name):
        return self.area / f"{name}-order.md"

    def files(self):
        """Every path under the toplevel and the worktree, .git aside: a plan that fails or a dry run leaves it."""
        return sorted(str(p) for base in (self.top, self.wt) for p in base.rglob("*") if ".git" not in p.parts)

    @staticmethod
    def lines(proc, prefix):
        return [ln for ln in proc.stdout.splitlines() if ln.startswith(prefix)]

    @staticmethod
    def failures(proc):
        return [ln for ln in proc.stdout.splitlines() if ln.startswith("order: ") and not ln.startswith("order: note:")]


class TestGradeAndProcedure(Case):
    """Main decisions 2, 3 (revision 3) and 8: the grade comes from the same function `dispatch order` reads the write
    list with, the procedure lines are role words and the second-judgment lane rules_layer reads, and the template fails the order check only on its
    placeholders and on the goal verdict it waits for."""

    def check_grade(self, grade, name, paths):
        proc = self.plan(name, paths)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        planned = self.lines(proc, "grade:")
        self.assertEqual(1, len(planned), proc.stdout)
        want = [ln.format(lane=self.second()) for ln in PROCEDURES[grade]]
        self.assertEqual(want, self.lines(proc, "procedure:"))
        path = self.order_path(name)
        self.assertTrue(path.is_file(), proc.stdout)
        checked = self.dry(path)
        self.assertEqual(6, checked.returncode, checked.stdout + checked.stderr)
        self.assertEqual(planned, self.lines(checked, "grade:"), checked.stdout)
        failures = self.failures(checked)
        unfilled = [ln for ln in failures if UNFILLED.fullmatch(ln)]
        self.assertEqual(1, len(unfilled), checked.stdout)
        self.assertNotIn("<<", unfilled[0])
        rest = [ln for ln in failures if ln not in unfilled]
        want = [f"order: .improve/engine/{name}-goal-verdict.md does not exist"] if grade in "③④" else []
        self.assertEqual(want, rest, checked.stdout)
        text = path.read_text(encoding="utf-8")
        self.assertIn(f"영역: engine · 등급: {grade} · 단계: 구현\n", text)
        return planned[0], text

    def test_grade_one_with_a_runner(self):
        self.runner()
        line, text = self.check_grade("①", "g1", "README.md,docs/guide.md")
        self.assertEqual("grade: proposed ① (docs only) · header ①", line)
        self.assertIn(ROLE, text)
        self.assertNotIn("verdict:", text)
        self.assertNotIn("선행:", text)
        # no test file among the paths: a run row to fill, in a form the run row grammar takes
        self.assertIn("- C1 · run: `uv run --no-project --directory ../wt python <<test-command>>` → exit 0\n",
                      text)

    def test_grade_two_with_a_runner(self):
        self.runner("test_x.py")
        line, text = self.check_grade("②", "g2", "scripts/x.py,tests/test_x.py")
        self.assertEqual("grade: proposed ② (1 code path) · header ②", line)
        self.assertIn(ROLE, text)
        self.assertIn("- C1 · run: `uv run --no-project --directory ../wt python scripts/test_runner.py --root . "
                      "--only test_x.py` → exit 0\n", text)
        self.assertIn("- C3 · verdict: `.improve/engine/g2-verdict.md` → H 0\n", text)
        self.assertNotIn("judge-verdict", text)

    def test_grade_three_without_a_runner(self):
        line, text = self.check_grade("③", "g3", "scripts/x.py,scripts/y.py")
        self.assertEqual("grade: proposed ③ (2 code paths) · header ③", line)
        self.assertIn("선행: `.improve/engine/g3-goal-verdict.md`\n", text)
        self.assertIn("- C1 · run: `uv run --no-project --directory ../wt python <<test-command>>` → exit 0\n", text)
        self.assertNotIn("Upgrade basis", text)

    def test_grade_four_from_a_gate_with_a_runner(self):
        self.layer("## grade-gates\ngate: scripts/x.py\n")
        self.runner("test_x.py")
        line, text = self.check_grade("④", "g4", "scripts/x.py")
        self.assertEqual("grade: proposed ④ (1 gate path) · header ④", line)
        self.assertIn(ROLE, text)
        self.assertIn("- Upgrade basis: 1\n", text)
        self.assertIn("- C3 · verdict: `.improve/engine/g4-verdict.md` → H 0\n", text)
        self.assertIn("- C4 · verdict: `.improve/engine/g4-judge-verdict.md` → H 0\n", text)

    def test_grade_four_without_a_runner(self):
        self.layer("## grade-gates\ngate: scripts/**\n")
        self.check_grade("④", "g4b", "scripts/x.py,README.md")

    def test_raise_takes_a_higher_grade(self):
        proc = self.plan("up", "scripts/x.py", "--raise", "③")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(["grade: proposed ② (1 code path) · header ③"], self.lines(proc, "grade:"))
        self.assertEqual(PROCEDURES["③"], self.lines(proc, "procedure:"))
        checked = self.dry(self.order_path("up"))
        self.assertEqual(["grade: proposed ② (1 code path) · header ③"], self.lines(checked, "grade:"))

    def test_raise_with_a_digit(self):
        proc = self.plan("up4", "scripts/x.py", "--raise", "4")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(["grade: proposed ② (1 code path) · header ④"], self.lines(proc, "grade:"))

    def test_raise_equal_to_the_proposal_keeps_it(self):
        proc = self.plan("same", "scripts/x.py", "--raise", "②")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(["grade: proposed ② (1 code path) · header ②"], self.lines(proc, "grade:"))

    def test_raise_below_the_proposal_fails_and_writes_nothing(self):
        before = self.files()
        proc = self.plan("down", "scripts/x.py,scripts/y.py", "--raise", "②")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("plan: --raise ② is below the proposed grade ③ (2 code paths)", proc.stdout)
        self.assertIn("등급 내림:", proc.stdout)
        self.assertEqual(before, self.files())

    def test_an_unresolved_path_fails_and_writes_nothing(self):
        before = self.files()
        proc = self.plan("unres", "scripts/x.py,<ROOT>/y.py")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("plan: write list paths cannot be resolved (<ROOT>/y.py)", proc.stdout)
        self.assertEqual([], self.lines(proc, "procedure:"))
        self.assertEqual(before, self.files())

    def test_a_wrong_gate_line_fails_and_writes_nothing(self):
        self.layer("## grade-gates\ngate: /abs/x.py\n")
        before = self.files()
        proc = self.plan("badgate", "scripts/x.py")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("the grade cannot be proposed", proc.stdout)
        self.assertEqual(before, self.files())

    def test_the_project_second_judgment_lane_is_named(self):
        rl = load("rules_layer")
        lane = next(x for x in rl.SECOND_JUDGMENT_LANES if x != rl.SECOND_JUDGMENT_DEFAULT)
        self.layer(f"## grade-gates\ngate: scripts/x.py\n## second-judgment\nlane: {lane}\n")
        self.assertEqual(lane, self.second())
        proc = self.plan("sj", "scripts/x.py", "--dry-run")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(f"procedure: second-judgment (+1 confirm) {lane}", self.lines(proc, "procedure:")[-1])

    def test_a_second_judgment_lane_that_cannot_be_read_is_unavailable(self):
        self.layer("## grade-gates\ngate: scripts/x.py\n## second-judgment\nlane: nobody\n")
        proc = self.plan("sjx", "scripts/x.py", "--dry-run")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual("procedure: second-judgment (+1 confirm) unavailable", self.lines(proc, "procedure:")[-1])
        self.assertNotIn("nobody", "\n".join(self.lines(proc, "procedure:")))


class TestTemplate(Case):
    """Main decisions 4 and 9 (revision 3): the role line left to the main session, the closure rows, the tree line
    and the branch item, and placeholders only in the forms their lines take."""

    def test_the_role_line_is_left_to_the_main_session(self):
        for grade, name in (("①", "role1"), ("②", "role2"), ("③", "role3"), ("④", "role4")):
            with self.subTest(grade=grade):
                proc = self.plan(name, "README.md", "--raise", grade)
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn(ROLE, self.order_path(name).read_text(encoding="utf-8"))

    def test_the_header_block_and_sections(self):
        self.runner("test_x.py")
        proc = self.plan("shape", "scripts/x.py")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        text = self.order_path("shape").read_text(encoding="utf-8")
        self.assertEqual([
            "# 발주: <<title>>", "",
            "영역: engine · 등급: ② · 단계: 구현",
            "목표: <<goal>> 조항: C-<<clause>>",
            "등급 사유: 1 code path",
            ROLE[:-1],
            "쓰기 목록: (worktree `../wt` 안) `scripts/x.py` · 브랜치 `fix/demo`(커밋 1개) ; (엔진 저장소 안) "
            "`.improve/engine/shape-return.md`",
            "작업 트리: `../wt`(브랜치 `fix/demo`)", "",
            "## 맥락", "", "<<context>>", "",
            "## 메인 결정", "", "<<decisions>>", "",
            "## 종결 조건", "",
            "- C1 · run: `uv run --no-project --directory ../wt python scripts/test_runner.py --root . --only "
            "test_x.py` → exit 0",
            "- C2 · run: `git -C ../wt branch --show-current` → `fix/demo`",
            "- C3 · verdict: `.improve/engine/shape-verdict.md` → H 0", "",
            "## 반환 형식", "",
            "첫 줄은 받은 추가 지시 수다.",
            "종결 조건의 run 행마다 `- C<n>`으로 시작하는 결과 줄을 쓴다.",
            "마지막 두 줄은 「주요 결정과 이유」와 「더 나은 길」로 시작한다.",
            "수정 패스는 커밋을 고쳐 쓰지 않고 새 커밋을 더한다.",
        ], text.splitlines())

    def test_a_raised_grade_says_so_in_the_reason(self):
        proc = self.plan("why", "scripts/x.py", "--raise", "③")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("등급 사유: 1 code path; raised to ③ (--raise)\n",
                      self.order_path("why").read_text(encoding="utf-8"))

    def test_only_test_files_directly_under_tests(self):
        self.runner("test_y.py", "test_x.py")
        (self.wt / "tests" / "sub").mkdir()
        proc = self.plan("only", "scripts/y.py,tests/test_new.py,tests/fixtures/data.json,tests/sub/test_deep.py,"
                                  "scripts/z.py,tests/test_new.py")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        text = self.order_path("only").read_text(encoding="utf-8")
        self.assertIn("--only test_y.py test_new.py` → exit 0\n", text)  # z has no test file; a name runs once

    def test_the_engine_repository_as_the_tree(self):
        (self.top / "scripts" / "test_runner.py").write_text("# runner\n", encoding="utf-8")
        proc = self.plan("here", "scripts/x.py", tree=".")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        text = self.order_path("here").read_text(encoding="utf-8")
        branch = git(self.top, "branch", "--show-current").stdout.strip()
        self.assertIn(f"쓰기 목록: (엔진 저장소 안) `scripts/x.py` · 브랜치 `{branch}`(커밋 1개) · "
                      f"`.improve/engine/here-return.md`\n", text)
        self.assertNotIn("작업 트리:", text)
        self.assertNotIn("branch --show-current", text)
        self.assertIn("- C2 · verdict: `.improve/engine/here-verdict.md` → H 0\n", text)
        self.assertEqual(6, self.dry(self.order_path("here")).returncode)

    def test_a_tree_not_made_yet_leaves_the_branch_to_fill(self):
        proc = self.plan("later", "scripts/x.py", tree="../wt-later")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        text = self.order_path("later").read_text(encoding="utf-8")
        self.assertIn("브랜치 `<<branch>>`(커밋 1개)", text)
        self.assertIn("- C2 · run: `git -C ../wt-later branch --show-current` → `<<branch>>`\n", text)
        self.assertIn("- C1 · run: `uv run --no-project --directory ../wt-later python <<test-command>>` → "
                      "exit 0\n", text)

    def test_stage_is_not_an_option(self):
        proc = self.plan("stage", "scripts/x.py", "--stage", "계획")
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertFalse(self.order_path("stage").exists())

    def test_a_dry_run_prints_the_template_it_would_write(self):
        before = self.files()
        proc = self.plan("twice", "scripts/x.py", "--dry-run")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(before, self.files())
        self.assertIn("plan: DRY-RUN PASS twice (nothing written)", proc.stdout)
        shown = proc.stdout.split("plan: DRY-RUN PASS twice (nothing written)\n", 1)[1]
        self.assertEqual(0, self.plan("twice", "scripts/x.py").returncode)
        self.assertEqual(self.order_path("twice").read_text(encoding="utf-8"), shown)


class TestPlaceholders(Case):
    """Main decision 5: an order with a placeholder of the plan's fixed list left in it fails at every stage, the
    close's check included; other `<<` and `>>` text does not."""

    def order(self, name, goal, stage="구현"):
        text = ("# 발주: 견본\n\n"
                f"영역: engine · 등급: ① · 단계: {stage}\n"
                f"목표: {goal} 조항: C-1\n"
                "등급 사유: 견본\n"
                "역할: worker-a · sonnet · high\n"
                f"쓰기 목록: (worktree `../wt` 안) `README.md` ; (엔진 저장소 안) `.improve/engine/{name}-return.md`\n\n"
                "## 종결 조건\n\n- C1 · run: `test -f ../wt/README.md` → exit 0\n\n"
                "## 반환 형식\n\n마지막 두 줄은 「주요 결정과 이유」와 「더 나은 길」로 시작한다.\n")
        path = self.order_path(name)
        path.write_text(text, encoding="utf-8")
        return path

    def test_a_placeholder_left_fails_with_its_line_number_only(self):
        for stage in ("구현", "계획", "탐색"):
            with self.subTest(stage=stage):
                name = f"left-{len(stage)}-{ord(stage[0])}"
                proc = self.dry(self.order(name, "<<goal>> 목표 글", stage))
                self.assertEqual(6, proc.returncode, proc.stdout)
                self.assertIn("order: unfilled placeholder on line 4; fill each before the order is checked",
                              proc.stdout)
                self.assertNotIn("목표 글", proc.stdout)

    def test_several_lines_are_named_on_one_line(self):
        path = self.order("many", "<<goal>>")
        path.write_text(path.read_text(encoding="utf-8").replace("# 발주: 견본", "# 발주: <<title>>"),
                        encoding="utf-8")
        proc = self.dry(path)
        self.assertIn("order: unfilled placeholders on lines 1, 4; fill each before the order is checked",
                      proc.stdout)

    def test_other_angle_text_is_not_a_placeholder(self):
        for n, goal in enumerate(("<<id>> · <<model>> · <<effort>> 형식", "<<…>> 형식", "<<goals>> 와 <<x>>",
                                  "a << b >> c")):
            with self.subTest(goal=goal):
                name = f"text-{n}"
                proc = self.dry(self.order(name, goal))
                self.assertEqual(0, proc.returncode, proc.stdout)

    def test_the_close_check_refuses_it_too(self):
        dc = load()
        path = self.order("closing", "<<decisions>>")
        failures, _ = dc.check_order(path, self.home, closing=True)
        self.assertIn("order: unfilled placeholder on line 4; fill each before the order is checked", failures)


class TestPlace(Case):
    """Main decision 6: the area and name rules before anything is written, no overwrite, and the exit codes."""

    def test_an_existing_order_is_not_overwritten(self):
        path = self.order_path("taken")
        path.write_bytes(b"keep\n")
        for extra in ((), ("--dry-run",)):
            with self.subTest(extra=extra):
                proc = self.plan("taken", "scripts/x.py", *extra)
                self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("plan: .improve/engine/taken-order.md exists; plan does not overwrite an order",
                              proc.stdout)
                self.assertEqual(b"keep\n", path.read_bytes())

    def test_a_dangling_link_counts_as_there(self):
        link = self.order_path("dangling")
        os.symlink(self.tmp / "nowhere.md", link)
        proc = self.plan("dangling", "scripts/x.py")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertFalse((self.tmp / "nowhere.md").exists())

    def test_names_outside_the_rules_are_refused(self):
        for name in ("a/b", "..", "x..y", ".hidden", "x y", "", "demo-judge", "demo-goal", "main-x", "한글"):
            with self.subTest(name=name):
                before = self.files()
                proc = self.plan(name, "scripts/x.py")
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertEqual(before, self.files())

    def test_reserved_names_say_why(self):
        proc = self.plan("demo-structure", "scripts/x.py")
        self.assertIn("reserved for verdicts and main notes", proc.stdout)
        proc = self.plan("main-demo", "scripts/x.py")
        self.assertIn("reserved for main notes", proc.stdout)

    def test_area_folders_outside_the_rules_are_refused(self):
        (self.top / "docs").mkdir()
        (self.top / ".improve" / "state").mkdir()
        (self.top / ".improve" / "Engine2").mkdir()
        (self.area / "sub").mkdir()
        for area in (self.top / "docs", self.top / ".improve" / "state", self.top / ".improve" / "Engine2",
                     self.area / "sub", self.top / ".improve" / "absent", self.top / ".improve"):
            with self.subTest(area=area.name):
                before = self.files()
                proc = self.plan("demo", "scripts/x.py", area=area)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertEqual(before, self.files())

    def test_arguments_it_cannot_read_are_usage_errors(self):
        for args in ((str(self.area), "u1", "--paths", "scripts/x.py"),
                     (str(self.area), "u2", "--tree", "../wt"),
                     (str(self.area), "u3", "--tree", "../wt", "--paths", "a.py,,b.py"),
                     (str(self.area), "u4", "--tree", "../w t", "--paths", "a.py"),
                     (str(self.area), "u5", "--tree", "../wt", "--paths", "a`b.py"),
                     (str(self.area), "u6", "--tree", "../wt", "--paths", "a.py", "--raise", "5"),
                     (str(self.area), "u7", "--tree", "../wt", "--paths", "a.py", "--reseal", "why"),
                     (str(self.area), "--tree", "../wt", "--paths", "a.py"),
                     (str(self.area), "u8", "--tree", "../wt", "--tree", "../wt", "--paths", "a.py")):
            with self.subTest(args=args):
                proc = self.run_script("plan", *args)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(["_registry.md"], sorted(p.name for p in self.area.iterdir()))


class TestSelfCheck(Case):
    """Main decision 8: the template is checked from its bytes with sample values before it is written; a failure of
    the area or the setup is told as it is, any other as a defect of the engine, and nothing is written."""

    def test_an_improve_layer_git_does_not_ignore_is_told_as_it_is(self):
        (self.top / ".gitignore").write_text("/.claude/devenv.local.md\n", encoding="utf-8")
        proc = self.plan("noignore", "scripts/x.py")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("order: improve layer is not ignored here", proc.stdout)
        self.assertNotIn("engine defect", proc.stdout)
        self.assertIn("plan: FAIL 1 (nothing written)", proc.stdout)
        self.assertFalse(self.order_path("noignore").exists())

    def test_a_goal_verdict_with_h_left_is_told_as_it_is(self):
        self.layer("## grade-gates\ngate: scripts/x.py\n")
        self.goal("held", 1)
        proc = self.plan("held", "scripts/x.py")  # dispatchfix decision 1: the template is written, with a note
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual([self.HELD_FOUR.format(name="held", h=1)], self.lines(proc, "plan: note:"))
        self.assertNotIn("line 2 says H 1", proc.stdout)
        self.assertNotIn("engine defect", proc.stdout)
        self.assertTrue(self.order_path("held").is_file())

    HELD_FOUR = ("plan: note: goal verdict .improve/engine/{name}-goal-verdict.md has H {h} left; the order is sealed "
                 "only after a recorded round with H 0")
    HELD_THREE = ("plan: note: goal verdict .improve/engine/{name}-goal-verdict.md has H {h} left; the order is sealed "
                  "after a recorded round with H 0, or once the main note main-{name}.md is there and the round ledger "
                  "holds this round")

    def test_a_unit_with_h_left_gets_its_template_and_no_seal(self):  # dispatchfix decision 5 (a) and (h)
        for grade, name, paths, note in (("③", "left3", "scripts/x.py,scripts/y.py", self.HELD_THREE),
                                         ("④", "left4", "scripts/x.py", self.HELD_FOUR)):
            with self.subTest(grade=grade):
                raised = ("--raise", grade)
                self.goal(name, 2)
                before = self.files()
                proc = self.plan(name, paths, *raised, "--dry-run")
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                self.assertEqual([note.format(name=name, h=2)], self.lines(proc, "plan: note:"))
                self.assertEqual(before, self.files())
                proc = self.plan(name, paths, *raised)
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                self.assertEqual([note.format(name=name, h=2)], self.lines(proc, "plan: note:"))
                path = self.order_path(name)
                self.assertIn(f"plan: PASS {name} (", proc.stdout)
                self.fill(path, "fix/demo")
                sealed = self.run_script("order", str(path))
                self.assertEqual(6, sealed.returncode, sealed.stdout + sealed.stderr)
                [only] = self.failures(sealed)
                self.assertIn(f"{name}-goal-verdict.md line 2 says H 2", only)
                self.assertFalse((self.top / ".improve" / "state" / "dispatch-seal").exists())
                # the way the note names opens the seal: a main note at grade three, a round with H 0 at both
                if grade == "③":
                    (self.area / f"main-{name}.md").write_text("# main\n", encoding="utf-8")
                    self.assertEqual(0, self.dry(path).returncode)
                    (self.area / f"main-{name}.md").unlink()
                self.goal(name, 0, ".r2")
                self.assertEqual(0, self.dry(path).returncode)

    def test_a_unit_that_needs_a_structure_review_gets_no_template(self):  # dispatchfix decision 5 (b)
        self.layer("## grade-gates\ngate: scripts/x.py\n")
        for suffix, h in (("", 3), (".r2", 2), (".r3", 1)):
            self.goal("stuck", h, suffix)
        before = self.files()
        proc = self.plan("stuck", "scripts/x.py")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("order: stuck needs a structure review", proc.stdout)
        self.assertIn("line 2 says H 1", proc.stdout)
        self.assertIn("plan: FAIL 2 (nothing written)", proc.stdout)
        self.assertEqual([], self.lines(proc, "plan: note:"))
        self.assertEqual(before, self.files())

    def test_an_h_0_verdict_the_ledger_lacks_gets_no_template(self):  # dispatchfix decision 1, last sentence
        self.layer("## grade-gates\ngate: scripts/x.py\n")
        self.goal("loose", 0, record=False)
        before = self.files()
        proc = self.plan("loose", "scripts/x.py")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("order: .improve/engine/loose-goal-verdict.md: not recorded in review-rounds.tsv; run review "
                      "record", proc.stdout)
        self.assertNotIn("engine defect", proc.stdout)
        self.assertEqual(before, self.files())

    def test_a_goal_verdict_with_h_0_passes(self):
        self.layer("## grade-gates\ngate: scripts/x.py\n")
        self.goal("clear", 0)
        proc = self.plan("clear", "scripts/x.py")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        checked = self.dry(self.order_path("clear"))
        self.assertEqual(1, len(self.failures(checked)), checked.stdout)

    def broken_plan(self, name, extra_line):
        """(exit code, output) of `plan` in process with `extra_line` put after the role line of its template."""
        dc = load()
        made = dc.plan_template

        def broken(*args, **kwargs):
            return made(*args, **kwargs).replace("\n역할: ", f"\n{extra_line}\n역할: ", 1)

        dc.plan_template = broken
        out = io.StringIO()
        with redirect_stdout(out):
            code = dc.main(["plan", str(self.area), name, "--tree", "../wt", "--paths", "scripts/x.py",
                            "--home", str(self.home)])
        return code, out.getvalue()

    def test_any_other_failure_is_an_engine_defect(self):
        code, out = self.broken_plan("defect", "역할: x")
        self.assertEqual(6, code, out)
        self.assertIn("plan: engine defect: the template fails the order check: order: line 역할 appears 2 times", out)
        self.assertIn("plan: FAIL 1 (nothing written)", out)
        self.assertFalse(self.order_path("defect").exists())

    def test_only_the_whole_goal_verdict_line_is_left_out(self):
        code, out = self.broken_plan("ghost", "올린 계기: T1 · .improve/engine/ghost-return.md · 더한 것: 구현 뒤 검수 1")
        self.assertEqual(6, code, out)
        self.assertIn("plan: engine defect: the template fails the order check: order: line 올린 계기: "
                      ".improve/engine/ghost-return.md does not exist", out)
        self.assertFalse(self.order_path("ghost").exists())

    def test_the_check_reads_bytes_and_writes_no_other_file(self):
        before = self.files()
        proc = self.plan("bytes", "scripts/x.py", "--dry-run")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(before, self.files())
        proc = self.plan("bytes", "scripts/x.py")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(sorted(before + [str(self.order_path("bytes"))]), self.files())

    def test_a_passing_plan_names_the_file(self):
        proc = self.plan("named", "scripts/x.py")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual("plan: PASS named (.improve/engine/named-order.md written)", proc.stdout.splitlines()[-1])


class TestFixPass1(Case):
    """Fix pass 1 (F1 to F6): a tree not made yet gets its worktree item, a folder path keeps its `/`, a seal of the
    same name in another area refuses, the second-judgment step keeps its confirming round, arguments that cannot be
    read are usage errors, and a `~` tree is written expanded where no shell expands it."""

    def test_f1_a_tree_not_made_yet_is_a_worktree_item_the_close_takes(self):
        proc = self.plan("newtree", "scripts/x.py", tree="../wt-new")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        path = self.order_path("newtree")
        self.assertIn("· worktree `../wt-new`(새로 생김) ;", path.read_text(encoding="utf-8"))
        self.fill(path, "fix/new")
        sealed = self.run_script("order", str(path))
        self.assertEqual(0, sealed.returncode, sealed.stdout + sealed.stderr)
        git(self.top, "worktree", "add", "-q", str(self.tmp / "wt-new"), "-b", "fix/new")
        (self.tmp / "wt-new" / "scripts" / "x.py").write_text("# changed\n", encoding="utf-8")
        git(self.tmp / "wt-new", "commit", "-q", "-am", "work")
        (self.area / "newtree-return.md").write_text("return\n", encoding="utf-8")
        closed = self.run_script("close", "--dry-run", str(path))
        outside = [ln for ln in closed.stdout.splitlines() if "outside the write list" in ln]
        self.assertEqual([], outside, closed.stdout)

    def test_f1_a_tree_that_is_there_gets_no_worktree_item(self):
        self.assertEqual(0, self.plan("oldtree", "scripts/x.py").returncode)
        self.assertNotIn("worktree `../wt`(", self.order_path("oldtree").read_text(encoding="utf-8"))

    def test_f2_a_folder_path_keeps_its_slash(self):
        (self.wt / "docs").mkdir()
        proc = self.plan("folders", "scripts,docs/,scripts/x.py,absent")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        text = self.order_path("folders").read_text(encoding="utf-8")
        self.assertIn("(worktree `../wt` 안) `scripts/` · `docs/` · `scripts/x.py` · `absent` · 브랜치", text)

    def test_f2_two_spellings_of_one_folder_are_one_item(self):
        proc = self.plan("onefolder", "scripts,scripts/")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("(worktree `../wt` 안) `scripts/` · 브랜치",
                      self.order_path("onefolder").read_text(encoding="utf-8"))

    def test_f3_a_seal_of_the_name_in_another_area_refuses(self):
        seals = self.top / ".improve" / "state" / "dispatch-seal"
        seals.mkdir(parents=True)
        other = self.top / ".improve" / "other"
        (seals / "shared.json").write_text(json.dumps({"area": str(other), "entries": [{}]}), encoding="utf-8")
        (seals / "broken.json").write_text("{", encoding="utf-8")
        for name in ("shared", "broken"):
            with self.subTest(name=name):
                before = self.files()
                proc = self.plan(name, "scripts/x.py", "--dry-run")
                self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn(f"plan: the seal {name}.json of this name", proc.stdout)
                self.assertEqual(before, self.files())

    def test_f3_a_seal_of_the_name_in_this_area_is_not_refused_by_it(self):
        seals = self.top / ".improve" / "state" / "dispatch-seal"
        seals.mkdir(parents=True)
        (seals / "mine.json").write_text(json.dumps({"area": str(self.area), "entries": [{}]}), encoding="utf-8")
        proc = self.plan("mine", "scripts/x.py", "--dry-run")
        self.assertNotIn("plan: the seal", proc.stdout)

    def test_f5_arguments_that_cannot_be_read_are_usage_errors(self):
        bad = "~no-such-user-gp2/"
        cases = (("area", bad + "engine", "u1", "../wt", "scripts/x.py"),
                 ("tree", str(self.area), "u2", bad + "wt", "scripts/x.py"),
                 ("paths", str(self.area), "u3", "../wt", bad + "x.py"),
                 ("cs-name", str(self.area), "u\udcff", "../wt", "scripts/x.py"),
                 ("cs-paths", str(self.area), "u5", "../wt", "scripts/\udcff.py"),
                 ("cs-tree", str(self.area), "u6", "../w\udcff", "scripts/x.py"),
                 ("cs-area", str(self.area) + "\udcff", "u7", "../wt", "scripts/x.py"))
        for label, area, name, tree, paths in cases:
            with self.subTest(label):
                before = self.files()
                proc = subprocess.run([sys.executable, str(SCRIPT), "plan", area, name, "--tree", tree, "--paths",
                                       paths, "--home", str(self.home)], capture_output=True, cwd=str(self.top),
                                      timeout=120)
                out = proc.stdout.decode("utf-8", "replace") + proc.stderr.decode("utf-8", "replace")
                self.assertEqual(2, proc.returncode, out)
                self.assertNotIn("Traceback", out)
                self.assertIn("plan: ", out)
                self.assertEqual(before, self.files())

    def test_last_a_file_made_after_the_self_check_is_not_overwritten(self):
        """The write is exclusive: an order file that appears between the self check and the write is refused and
        kept as it is (grade_line runs after the self check and before the write; it is wrapped to put one there)."""
        dc = load()
        made = dc.grade_line
        path = self.order_path("race")

        def late(o):
            path.write_text("someone else\n", encoding="utf-8")
            return made(o)

        dc.grade_line = late
        out = io.StringIO()
        with redirect_stdout(out):
            code = dc.main(["plan", str(self.area), "race", "--tree", "../wt", "--paths", "scripts/x.py",
                            "--home", str(self.home)])
        self.assertEqual(6, code, out.getvalue())
        self.assertIn("plan: .improve/engine/race-order.md exists; plan does not overwrite an order", out.getvalue())
        self.assertEqual("someone else\n", path.read_text(encoding="utf-8"))

    def test_last_a_folder_path_of_a_tree_not_made_yet_is_read_in_the_repository(self):
        (self.top / "docs").mkdir()
        proc = self.plan("newfolders", "scripts,docs,absent,scripts/x.py", tree="../wt-none")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        path = self.order_path("newfolders")
        self.assertIn("(worktree `../wt-none` 안) `scripts/` · `docs/` · `absent` · `scripts/x.py` · 브랜치",
                      path.read_text(encoding="utf-8"))
        checked = self.dry(path)
        self.assertEqual(self.lines(proc, "grade:"), self.lines(checked, "grade:"), checked.stdout)

    def test_last_a_seal_that_cannot_be_read_refuses_without_a_traceback(self):
        state = self.top / ".improve" / "state"
        state.mkdir(parents=True)
        (state / "dispatch-seal").write_text("not a folder\n", encoding="utf-8")
        before = self.files()
        proc = self.plan("noseal", "scripts/x.py")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("plan: the seal noseal.json of this name cannot be read", proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(before, self.files())

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads a folder without permission")
    def test_last_a_seal_folder_without_permission_refuses_without_a_traceback(self):
        seals = self.top / ".improve" / "state" / "dispatch-seal"
        seals.mkdir(parents=True)
        seals.chmod(0)
        self.addCleanup(seals.chmod, 0o755)
        proc = self.plan("locked", "scripts/x.py")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("plan: the seal locked.json of this name cannot be read", proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertFalse(self.order_path("locked").exists())

    def test_f6_a_home_tree_is_written_expanded_in_every_place(self):
        env = dict(os.environ, HOME=str(self.tmp))
        self.runner("test_x.py")
        proc = self.plan("hometree", "scripts/x.py", tree="~/wt", env=env)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        path = self.order_path("hometree")
        text = path.read_text(encoding="utf-8")
        self.assertIn(f"쓰기 목록: (worktree `{self.tmp}/wt` 안) ", text)
        self.assertIn(f"작업 트리: `{self.tmp}/wt`(브랜치 `fix/demo`)", text)
        self.assertIn(f"- C1 · run: `uv run --no-project --directory {self.tmp}/wt python scripts/test_runner.py "
                      f"--root . --only test_x.py` → exit 0\n", text)
        self.assertIn(f"- C2 · run: `git -C {self.tmp}/wt branch --show-current` → `fix/demo`\n", text)
        self.assertNotIn("~", text)
        self.fill(path, "fix/demo")
        checked = self.run_script("order", "--dry-run", str(path), env=env)
        self.assertEqual(0, checked.returncode, checked.stdout + checked.stderr)

    def test_f6_the_order_check_still_wants_the_tree_as_written(self):
        """O7 is not widened: a `~` tree line with run rows naming the expanded path still fails, as at c7e38b3."""
        env = dict(os.environ, HOME=str(self.tmp))
        self.assertEqual(0, self.plan("tildehead", "scripts/x.py", tree="~/wt", env=env).returncode)
        path = self.order_path("tildehead")
        self.fill(path, "fix/demo")
        text = path.read_text(encoding="utf-8")
        text = text.replace(f"(worktree `{self.tmp}/wt` 안)", "(worktree `~/wt` 안)")
        text = text.replace(f"작업 트리: `{self.tmp}/wt`", "작업 트리: `~/wt`")
        path.write_text(text, encoding="utf-8")
        checked = self.run_script("order", "--dry-run", str(path), env=env)
        self.assertEqual(6, checked.returncode, checked.stdout)
        self.assertIn("order: C1: the command does not name the tree ~/wt", checked.stdout)


# The second line `plan --role` prints, written here word for word (revplan memo P1): the definition's `## Return`
# sets the return, and an order that writes it again keeps line 2.
ROLE_RETURN = ("Return: the `## Return` section of the lane's agent definition sets the return when the lane's type "
               "is a review type that reads the `Verdict file:` line; an order that writes the return rules again "
               "keeps line 2 as `H n · M n · L n`.")


class TestRoleLines(Case):
    """revplan memo P1 to P3 (T1 to T5): `plan <area> <name> --role review|judge|goal` prints the `Verdict file:` line
    of the next round of that review key and one fixed return line, writes no file and seals nothing."""

    def role(self, name, role, *extra, area=None):
        return self.run_script("plan", str(area or self.area), name, "--role", role, *extra)

    def verdict_line(self, proc):
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual(2, len(lines), proc.stdout)
        self.assertEqual(ROLE_RETURN, lines[1])
        self.assertTrue(lines[0].startswith("Verdict file: "), proc.stdout)
        return lines[0][len("Verdict file: "):]

    def test_t1_review_prints_two_lines_and_writes_nothing(self):
        before = self.files()
        for extra in ((), ("--dry-run",)):
            with self.subTest(extra=extra):
                proc = self.role("unit", "review", *extra)
                self.assertEqual(f"{self.area}/unit-verdict.md", self.verdict_line(proc))
                self.assertEqual("", proc.stderr)
                self.assertEqual(before, self.files())

    def test_t2_judge_and_goal_name_their_keys(self):
        self.assertEqual(f"{self.area}/unit-judge-verdict.md", self.verdict_line(self.role("unit", "judge")))
        self.assertEqual(f"{self.area}/unit-goal-verdict.md", self.verdict_line(self.role("unit", "goal")))

    def test_t3_the_round_after_the_largest_of_the_same_key(self):
        (self.area / "rnd-judge-verdict.md").write_text("# j\nH 0 · M 0 · L 0\n", encoding="utf-8")
        (self.area / "rnd-judge-verdict.r4.md").write_text("# j\nH 0 · M 0 · L 0\n", encoding="utf-8")
        (self.area / "rnd-goal-verdict.r2.md").write_text("# g\nH 0 · M 0 · L 0\n", encoding="utf-8")
        self.assertEqual(f"{self.area}/rnd-verdict.md", self.verdict_line(self.role("rnd", "review")))
        (self.area / "rnd-verdict.md").write_text("# r\nH 1 · M 0 · L 0\n", encoding="utf-8")
        self.assertEqual(f"{self.area}/rnd-verdict.r2.md", self.verdict_line(self.role("rnd", "review")))
        (self.area / "rnd-verdict.r2.md").write_text("# r\nH 1 · M 0 · L 0\n", encoding="utf-8")
        self.assertEqual(f"{self.area}/rnd-verdict.r3.md", self.verdict_line(self.role("rnd", "review")))
        self.assertEqual(f"{self.area}/rnd-judge-verdict.r5.md", self.verdict_line(self.role("rnd", "judge")))
        self.assertEqual(f"{self.area}/rnd-goal-verdict.r3.md", self.verdict_line(self.role("rnd", "goal")))
        (self.area / "other-verdict.r3.md").write_text("# o\nH 1 · M 0 · L 0\n", encoding="utf-8")
        self.assertEqual(f"{self.area}/other-verdict.r4.md", self.verdict_line(self.role("other", "review")))

    def test_t4_the_printed_file_is_recorded_as_that_round_of_that_key(self):
        rounds = ROOT / "scripts" / "review_rounds.py"
        for n in (1, 2):
            with self.subTest(round=n):
                path = Path(self.verdict_line(self.role("chain", "review")))
                path.write_text(f"# chain r{n}\nH {2 - n} · M 0 · L 0\n", encoding="utf-8")
                proc = subprocess.run([sys.executable, str(rounds), "record", str(self.top), str(path), "--home",
                                       str(self.home)], capture_output=True, text=True, encoding="utf-8",
                                      cwd=str(self.top), timeout=120)
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                self.assertTrue(proc.stdout.startswith(f"recorded: chain round {n}: H {2 - n} · M 0 · L 0 in "),
                                proc.stdout)

    def test_t5_usage_errors_print_no_verdict_line(self):
        cases = [("unit", "review", "--tree", "../wt"), ("unit", "review", "--paths", "scripts/x.py"),
                 ("unit", "review", "--raise", "4"), ("unit", "review", "--tree", "../wt", "--paths", "scripts/x.py"),
                 ("unit", "reviewer"), ("unit", "structure"), ("unit", "review", "--role", "judge"),
                 ("demo-judge", "review"), ("demo-goal", "review"), ("demo-structure", "review"),
                 ("demo-judge", "judge")]
        for args in cases:
            with self.subTest(args=args):
                before = self.files()
                proc = self.role(*args)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertNotIn("Verdict file:", proc.stdout + proc.stderr)
                self.assertEqual(before, self.files())
        proc = self.role("unit", "review", area=self.top / ".improve" / "absent")
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertNotIn("Verdict file:", proc.stdout + proc.stderr)
        self.assertIn("reserved for verdicts and main notes", self.role("demo-structure", "review").stdout)
        self.assertIn("--role takes review, judge or goal", self.role("unit", "reviewer").stdout)

    def refused(self, proc, *said):
        """Exit 2 with its reason on stdout, no `Verdict file:` line and no traceback."""
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertNotIn("Verdict file:", proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stdout + proc.stderr)
        for text in said:
            self.assertIn(text, proc.stdout)

    def test_fix1_r7_round_ten_is_read_whole(self):
        for n in (9, 10):
            (self.area / f"ten-verdict.r{n}.md").write_text("# t\nH 1 · M 0 · L 0\n", encoding="utf-8")
        self.assertEqual(f"{self.area}/ten-verdict.r11.md", self.verdict_line(self.role("ten", "review")))

    def test_fix1_r1_only_files_count_and_any_entry_takes_the_place(self):
        (self.area / "dir-verdict.md").mkdir()
        os.symlink(self.tmp / "nowhere.md", self.area / "link-verdict.md")
        for name in ("dir", "link"):
            with self.subTest(name=name):
                before = self.files()
                proc = self.role(name, "review")
                self.refused(proc, f"{name}-verdict.md")
                self.assertNotIn("again", proc.stdout)  # R5: the fact only, no advice to call again
                self.assertEqual(before, self.files())
        self.assertFalse((self.tmp / "nowhere.md").exists())

    def test_fix1_r1_a_target_that_cannot_be_checked(self):
        os.chmod(self.area, 0o644)  # listed, but no entry of it can be looked up
        self.addCleanup(os.chmod, self.area, 0o755)
        self.refused(self.role("blind", "review"), "cannot be checked")

    def test_fix1_r4_an_area_argument_the_system_refuses(self):
        self.refused(self.role("unit", "review", area=self.tmp / ("a" * 300)), "plan: not a folder:")
        closed = self.tmp / "closed"
        (closed / "area").mkdir(parents=True)
        os.chmod(closed, 0)
        self.addCleanup(os.chmod, closed, 0o755)
        self.refused(self.role("unit", "review", area=closed / "area"), "plan: not a folder:")

    def test_fix1_r9_the_key_the_gate_reads(self):
        self.refused(self.role("_x", "review"), "not a review key")
        self.refused(self.role("a" * 195, "judge"), "not a review key")
        self.assertEqual(f"{self.area}/{'a' * 194}-judge-verdict.md", self.verdict_line(self.role("a" * 194, "judge")))

    def test_fix1_r2_a_path_with_a_line_break_or_tab_is_not_printed(self):
        for n, part in enumerate(("line\nbreak", "car\rriage", "ta\tb")):
            with self.subTest(part=repr(part)):
                folder = self.tmp / part
                folder.mkdir()
                link = self.tmp / f"link{n}"  # a plain argument whose resolved path holds the character
                os.symlink(folder, link)
                for area in (folder, link):
                    self.refused(self.role("unit", "judge", area=area), "tab or line break")

    def test_fix2_r10_an_area_name_ending_in_a_line_break(self):
        for n, end in enumerate(("\n", "\r", "\r\n", "\u2028")):
            with self.subTest(end=repr(end)):
                folder = self.tmp / f"end{n}{end}"
                folder.mkdir()  # every case is made on the file systems these tests run on; none is skipped
                self.refused(self.role("unit", "review", area=folder), "tab or line break")

    def test_fix1_r3_other_commands_do_not_take_role(self):
        order = self.area / "x-order.md"
        order.write_text("# x\n", encoding="utf-8")
        for args in (("order", str(order)), ("close", str(order)), ("merge", str(order)), ("audit", str(self.area)),
                     ("close", str(order), "--timeout", "5")):
            with self.subTest(args=args):
                proc = self.run_script(args[0], args[1], "--role", "review", *args[2:])
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertTrue(proc.stderr.startswith("dispatch_check: unknown option --role\nusage: "), proc.stderr)


class TestSubagentGuard(unittest.TestCase):
    """Main decision 7: through hook_read.py's entry, a subagent's `dispatch plan` passes only with `--dry-run`
    (an option that takes a value takes the next word), and the main session's passes either way. Two projects:
    `plain` has no seal folder, so only the dispatch guard (15, dispatch_dry_run) judges; `sealed` has one, so the
    closed allow list (14, engine_read) judges too."""

    ENTRY = "python3 ~/.claude/scripts/devenv_engine.py"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        for d in ("root", "home", "plain", "sealed"):
            (self.tmp / d).mkdir()
        for d in ("plain", "sealed"):
            subprocess.run(["git", "init", "-q", str(self.tmp / d)], check=True)
        (self.tmp / "sealed" / ".improve" / "state" / "dispatch-seal").mkdir(parents=True)

    def decide(self, command, sub, project):
        data = json.loads(BASH_FIXTURE.read_text(encoding="utf-8"))
        data["cwd"] = str(self.tmp / project)
        data["tool_input"]["command"] = command
        if sub:
            data["agent_id"] = "a0123456789abcdef"
        env = dict(os.environ, HOME=str(self.tmp / "home"), USERPROFILE=str(self.tmp / "home"))
        proc = subprocess.run([sys.executable, str(HOOK), "--root", str(self.tmp / "root")], input=json.dumps(data),
                              capture_output=True, text=True, encoding="utf-8", cwd=str(self.tmp / project), env=env,
                              timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        if not proc.stdout.strip():
            return None
        return (json.loads(proc.stdout).get("hookSpecificOutput") or {}).get("permissionDecision")

    def test_dry_run_passes_and_a_write_is_refused(self):
        for project in ("plain", "sealed"):
            with self.subTest(project=project):
                self.check_project(project)

    def check_project(self, project):
        area = "/abs/.improve/engine"
        script = "uv run --no-project python /abs/scripts/dispatch_check.py"
        allowed = (f"{self.ENTRY} dispatch plan {area} demo --tree ../wt --paths scripts/x.py --dry-run",
                   f"{script} plan {area} demo --tree . --paths a.py,b.py --raise ④ --dry-run --home /tmp/h")
        denied = (f"{self.ENTRY} dispatch plan {area} demo --tree ../wt --paths scripts/x.py",
                  f"{script} plan {area} demo --tree . --paths a.py",
                  f"{self.ENTRY} dispatch plan {area} demo --tree --dry-run --paths scripts/x.py",
                  f"{script} plan {area} demo --paths --dry-run --tree .",
                  f"{script} plan {area} demo --tree . --paths a.py --raise --dry-run",
                  f"{self.ENTRY} dispatch plan {area} demo --tree . --paths a.py --dry-run --reseal why",
                  f"{self.ENTRY} dispatch plan {area} demo --tree . --paths a.py --dry-run; "
                  f"{self.ENTRY} dispatch plan {area} demo --tree . --paths a.py")
        for command in allowed:
            with self.subTest(project=project, allowed=command):
                self.assertIsNone(self.decide(command, True, project))
        for command in denied:
            with self.subTest(project=project, denied=command):
                self.assertEqual("deny", self.decide(command, True, project))
        self.assertIsNone(self.decide(denied[0], False, project))


if __name__ == "__main__":
    unittest.main()
