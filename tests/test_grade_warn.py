"""Tests for the grade lines of scripts/dispatch_check.py: the proposed grade from the write list (gradeplan G1), the
gate paths a project declares in `## grade-gates` (G2), the header grade against the proposal (G3), the `grade:`
line (G5), the warning W4 (a `WARNING:` line, exit code unchanged, implementation stage only), the ambiguity line
that is no longer read, and the raised-by line (O14).

Every case builds a git repository in a temporary folder with an ignored improve layer and an `engine` area, commits
once (the base commit), writes orders from tests/fixtures/dispatch/warn-order.md with the placeholders filled in, and
runs the script with `--home` pointed at an empty folder. This module imports no other test module.
"""
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "dispatch_check.py"
FIXTURE = ROOT / "tests" / "fixtures" / "dispatch" / "warn-order.md"
GOAL = "# goal review\nH 0 · M 1 · L 0\n"
TREE = "(worktree `../wt` 안) "
ENGINE = " ; (엔진 저장소 안) `.improve/engine/NAME-return.md`"
W4 = "WARNING: Upgrade basis ① is a state transition; grade below ④ (C-49)"
LAYER = "## paths\nrecords_root: .improve\n"
ROWS = {"①": "", "②": "- C2 · verdict: `.improve/engine/demo-verdict.md` → H 0\n",
        "③": "- C2 · verdict: `.improve/engine/demo-verdict.md` → H 0\n",
        "④": "- C2 · verdict: `.improve/engine/demo-verdict.md` → H 0\n"
             "- C3 · verdict: `.improve/engine/demo-judge-verdict.md` → H 0\n"}


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True)


def write_list(*items, tree=True):
    return (TREE if tree else "") + " · ".join(f"`{i}`" for i in items) + ENGINE


def load():
    spec = importlib.util.spec_from_file_location("dispatch_check_in_process", SCRIPT)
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
        (self.top / ".claude" / "devenv.local.md").write_text(LAYER, encoding="utf-8")
        for name in ("dispatch_check.py", "hook_agent.py", "check_old.py", "hook_return.py", "hook_context.py"):  # the base commit holds these
            (self.top / "scripts" / name).write_text("# base\n", encoding="utf-8")
        git(self.top, "add", ".")
        git(self.top, "commit", "-q", "-m", "base")
        self.area = self.top / ".improve" / "engine"
        self.area.mkdir(parents=True)
        (self.area / "_registry.md").write_text("# registry\n\n| report | status | summary |\n|---|---|---|\n",
                                                encoding="utf-8")
        (self.area / "demo-plan-goal-verdict.md").write_text(GOAL, encoding="utf-8")
        (self.area.parent / "state").mkdir()  # the round ledger row of that verdict
        (self.area.parent / "state" / "review-rounds.tsv").write_text("\t".join((
            "demo-plan-goal", "1", "0", "1", "0", hashlib.sha256(GOAL.encode("utf-8")).hexdigest(),
            "2026-01-01T00:00:00Z", "review-archive/demo-plan-goal-r1.md")) + "\n", encoding="utf-8")
        (self.tmp / "wt" / "scripts").mkdir(parents=True)
        (self.top / "outside.txt").write_text("x\n", encoding="utf-8")

    def order(self, grade="②", stage="구현", write=None, ambiguity="아니오 · ②와 ① · ②", extra="", rows=None,
              name="demo", after=""):
        text = FIXTURE.read_text(encoding="utf-8")
        write = write if write is not None else write_list("scripts/x.py")
        rows = ROWS[grade] if rows is None else rows
        for key, value in (("GRADE", grade), ("STAGE", stage), ("AMBIGUITY", ambiguity), ("WRITE", write),
                           ("EXTRA\n", extra + "\n" if extra else ""), ("ROWS\n", rows), ("NAME", name)):
            text = text.replace(key, value)
        path = self.area / f"{name}-order.md"
        path.write_text(text + after, encoding="utf-8")
        return path

    def run_check(self, *args, env=None):
        return subprocess.run([sys.executable, str(SCRIPT), *args, "--home", str(self.home)], capture_output=True,
                              text=True, encoding="utf-8", cwd=str(self.top), timeout=60, env=env)

    def dry(self, path, env=None):
        return self.run_check("order", "--dry-run", str(path), env=env)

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

    def grade_line(self, path, code=0, env=None):
        proc = self.dry(path, env=env)
        self.assertEqual(code, proc.returncode, proc.stdout + proc.stderr)
        found = [ln for ln in proc.stdout.splitlines() if ln.startswith("grade:")]
        self.assertEqual(1, len(found), proc.stdout)
        return found[0]

    def gates(self, *lines):
        (self.top / ".claude" / "devenv.local.md").write_text(
            LAYER + "## grade-gates\n" + "".join(f"{ln}\n" for ln in lines), encoding="utf-8")


class TestProposedGrade(Case):
    """G1: each path of the write list (and of its widening lines) is sorted once into not counted, unresolved,
    folder, test, document and code, and the counts make the proposed grade."""

    def proposed(self, *items, tree=True):
        return self.grade_line(self.order("④", write=write_list(*items, tree=tree)))

    def test_documents_tests_and_code_make_grades_one_to_three(self):
        for items, want in ((("README.md", "docs/guide.md"), "① (docs only)"),
                            (("CLAUDE.md", "rules/x.md", "agents/y.md"), "① (docs only)"),
                            (("tests/test_a.py",), "② (tests only)"),
                            (("scripts/x.py",), "② (1 code path)"),
                            (("scripts/x.py", "tests/test_x.py", "README.md"), "② (1 code path)"),
                            (("scripts/x.py", "scripts/y.sh"), "③ (2 code paths)"),
                            (("scripts/x.py", "scripts/x.py"), "② (1 code path)")):
            with self.subTest(items=items):
                self.assertEqual(f"grade: proposed {want} · header ④", self.proposed(*items))

    def test_a_test_is_a_tests_folder_path_or_a_test_file_name(self):
        for items in (("scripts/test_runner.py",), ("src/a_test.go",), ("web/b.test.ts",), ("web/c.spec.js",),
                      ("tests/fixtures/data.json",)):
            with self.subTest(items=items):
                self.assertEqual("grade: proposed ② (tests only) · header ④", self.proposed(*items))

    def test_an_unknown_suffix_and_a_settings_file_are_code(self):
        self.assertEqual("grade: proposed ② (1 code path) · header ④", self.proposed("Makefile", "README.md"))
        self.assertEqual("grade: proposed ② (1 code path) · header ④", self.proposed(".claude/settings.json"))
        self.assertEqual("grade: proposed ③ (2 code paths) · header ④", self.proposed("web/a.html", "web/a.css"))

    def test_a_folder_item_follows_the_folder_conventions_or_counts_as_two_code_paths(self):
        (self.tmp / "wt" / "lib").mkdir()
        for items, want in ((("scripts/",), "③ (2 code paths)"), (("lib",), "③ (2 code paths)"),
                            (("tests/",), "② (tests only)"), (("tests/fixtures/",), "② (tests only)"),
                            (("docs/",), "① (docs only)"), (("rules/",), "① (docs only)"),
                            (("scripts/", "scripts/x.py"), "③ (3 code paths)")):
            with self.subTest(items=items):
                self.assertEqual(f"grade: proposed {want} · header ④", self.proposed(*items))

    def test_records_paths_and_the_return_file_are_not_counted(self):
        self.assertEqual("grade: proposed ① (docs only) · header ④",
                         self.proposed("README.md", ".improve/engine/helper.py"))
        write = "(엔진 저장소 안) `.improve/engine/demo-return.md` · `.improve/engine/demo-verdict.md`"
        self.assertEqual("grade: proposed ① (no paths) · header ④",
                         self.grade_line(self.order("④", write=write)))

    def test_widening_lines_count(self):
        after = "\n## 발주 뒤 변경\n\n- 쓰기 목록 확대: (worktree `../wt` 안) `scripts/y.py`\n"
        self.assertEqual("grade: proposed ③ (2 code paths) · header ④",
                         self.grade_line(self.order("④", after=after)))

    def test_a_path_that_cannot_be_resolved_gives_no_proposal_and_fails(self):
        for write in (write_list("README.md", "<ROOT>/data.json"),
                      "(worktree `<wt>` 안) `scripts/a.py`" + ENGINE,
                      write_list("~nouser-gradeplan/file.py", tree=False)):
            with self.subTest(write=write):
                path = self.order("④", write=write, extra="등급 내림: 경로를 아직 모른다")
                self.assertEqual("grade: proposed unavailable (1 unresolved path) · header ④",
                                 self.grade_line(path, code=6))
                self.fails(path, "cannot be resolved")

    def test_a_path_outside_every_repository_is_read_from_its_text(self):
        # v4 G1-2 (F2): an absolute or `~` path no git repository holds is not unresolved; outside a named tree it is
        # sorted by its text and is never a gate path
        loose = self.tmp / "loose"
        loose.mkdir()
        self.gates("gate: **/*.py", "gate: **/*.md")
        self.assertEqual("grade: proposed ② (1 code path) · header ④",
                         self.grade_line(self.order("④", write=write_list(str(loose / "a.py"), tree=False))))
        path = self.order("①", write=write_list("~/.claude/commands/handoff.md", "~/.claude/commands/*.md",
                                                tree=False))
        self.assertEqual("grade: proposed ① (docs only) · header ①", self.grade_line(path))

    def test_a_resolution_error_names_the_item_and_is_no_traceback(self):
        # v4 G1-2 (F5): `~` of no user raises in the path library; the order fails with a line that names the item
        after = "\n## 발주 뒤 변경\n\n- 쓰기 목록 확대: `~nouser-gradeplan/w.py`\n"
        for case, write, more in (("item", write_list("~nouser-gradeplan/file.py", tree=False), ""),
                                  ("widening", None, after),
                                  ("tree head", "(worktree `~nouser-gradeplan/wt` 안) `scripts/a.py`" + ENGINE, "")):
            with self.subTest(case=case):
                proc = self.dry(self.order("④", write=write, after=more))
                self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertTrue(any("~nouser-gradeplan" in ln and "cannot be resolved" in ln
                                    for ln in proc.stdout.splitlines()), proc.stdout)

    def test_a_records_path_with_a_placeholder_is_not_counted(self):
        # v4 G1-1 before G1-2 (F7): without a placeholder in the tree head, a records path is left out first
        write = "(엔진 저장소 안) `.improve/engine/demo-return.md` · `.improve/engine/<n>-notes.md`"
        self.assertEqual("grade: proposed ① (no paths) · header ④", self.grade_line(self.order("④", write=write)))

    def test_two_spellings_of_one_path_count_once_as_a_folder(self):
        # v4 G1-2 (F4): `pkg` and `pkg/` are one path, a folder item because one spelling ends in `/`
        write = "(worktree `../wt-new` 안) `pkg` · `pkg/`" + ENGINE
        self.assertEqual("grade: proposed ③ (2 code paths) · header ④",
                         self.grade_line(self.order("④", write=write)))
        self.gates("gate: pkg/check.py")
        self.assertEqual("grade: proposed ④ (1 gate path) · header ④",
                         self.grade_line(self.order("④", write=write)))

    def test_what_the_close_takes_is_counted(self):
        # v4 G1-2 (F1): the paths the close takes (list_items) are a subset of the paths the grade counts, for a
        # write list of every item form: backticked or bare widening items, absolute items in and out of their tree,
        # a folder item in two spellings, an item under a named tree written from another fragment
        module = load()
        wt = self.tmp / "wt"
        after = ("\n## 발주 뒤 변경\n\n- 쓰기 목록 확대: (worktree `../wt` 안) scripts/bare.py\n"
                 "- 쓰기 목록 확대: `scripts/q.sh` · lib\n"
                 f"- 쓰기 목록 확대: `{wt / 'scripts' / 'abs.py'}`\n")
        write = (f"(worktree `../wt` 안) `scripts/x.py` · `pkg` · `pkg/` · `{wt / 'docs' / 'a.md'}` · "
                 f"`{self.tmp / 'elsewhere.py'}` ; (엔진 저장소 안) `README.md` · `../wt/tests/test_b.py` · "
                 "`.improve/engine/demo-return.md`")
        path = self.order("④", write=write, after=after)
        cwd = os.getcwd()
        os.chdir(self.top)
        try:
            _, o = module.check_order(path, self.home)
        finally:
            os.chdir(cwd)
        frags = module.fragments(o) + module.widened(o)
        listed, _, _ = module.list_items(o, frags)
        taken = {Path(os.path.normpath(Path(where) / text.rstrip("/"))) for where, texts in listed.items()
                 for text in texts}
        counted = set(module.grade_paths(o, frags, [])["paths"])
        records = {p for p in taken if o.records in p.parents}
        self.assertTrue(taken - records, taken)
        self.assertEqual(set(), taken - records - counted)

    def test_a_bare_widening_item_the_close_takes_is_a_gate_path(self):
        # v4 G1-2 (F1): a widening item without backticks is a write list item for the close, so the grade counts it
        self.gates("gate: src/gate.py")
        after = "\n## 발주 뒤 변경\n\n- 쓰기 목록 확대: (worktree `../wt` 안) src/gate.py\n"
        self.assertEqual("grade: proposed ④ (1 gate path) · header ①",
                         self.grade_line(self.order("①", after=after, extra="등급 내림: 시험"), code=0))

    def test_a_path_under_a_named_tree_is_read_against_that_tree(self):
        # v4 G1-2 (F3): before git is asked, a path under a tree the order names is read against that tree: a tree
        # not made yet inside another repository, a worktree item, a `~` tree head, a linked worktree inside the main
        # checkout
        git(self.tmp, "init", "-q")  # the folder above the trees is another repository
        self.gates("gate: scripts/gatekeeper.sh", "gate: pkg/check.py", "gate: src/gate.py")
        named = " · worktree `../wt-new`(새로 생김)"
        for item in ("../wt-new/scripts/gatekeeper.sh", str(self.tmp / "wt-new" / "scripts" / "gatekeeper.sh")):
            with self.subTest(item=item):
                write = f"`{item}`{named}" + ENGINE
                self.assertEqual("grade: proposed ④ (1 gate path) · header ④",
                                 self.grade_line(self.order("④", write=write)))
        (self.home / "wt" / "pkg").mkdir(parents=True)
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        write = "(worktree `~/wt` 안) `pkg`" + ENGINE
        self.assertEqual("grade: proposed ④ (1 gate path) · header ④",
                         self.grade_line(self.order("④", write=write), env=env))
        git(self.top, "worktree", "add", "-q", str(self.top / ".worktrees" / "u"))
        write = (f"(worktree `.worktrees/u` 안) `README.md` ; (엔진 저장소 안) "
                 f"`{self.top / '.worktrees' / 'u' / 'src' / 'gate.py'}` · `.improve/engine/NAME-return.md`")
        self.assertEqual("grade: proposed ④ (1 gate path) · header ④",
                         self.grade_line(self.order("④", write=write)))

    def test_a_tree_not_made_yet_is_read_from_the_path_text(self):
        for items, want in ((("lib",), "② (1 code path)"), (("lib/",), "③ (2 code paths)"),
                            (("tests/test_a.py",), "② (tests only)")):
            with self.subTest(items=items):
                write = "(worktree `../wt-new` 안) " + " · ".join(f"`{i}`" for i in items) + ENGINE
                self.assertEqual(f"grade: proposed {want} · header ④",
                                 self.grade_line(self.order("④", write=write)))

    def test_no_proposal_below_the_implementation_stage(self):
        proc = self.dry(self.order("①", stage="탐색", write=write_list("scripts/x.py", "scripts/y.py")))
        self.assertEqual(0, proc.returncode, proc.stdout)
        self.assertEqual(["order: PASS demo"], proc.stdout.splitlines())


class TestGatePaths(Case):
    """G2: `gate: <glob>` lines of the project layer's `## grade-gates` make a path a gate path (grade ④)."""

    def proposed(self, *items, tree=True):
        return self.grade_line(self.order("④", write=write_list(*items, tree=tree)))

    def test_a_gate_path_proposes_grade_four(self):
        self.gates("gate: scripts/dispatch_*.py", "gate: scripts/hook_*.py")
        self.assertEqual("grade: proposed ④ (1 gate path) · header ④", self.proposed("scripts/dispatch_check.py"))
        self.assertEqual("grade: proposed ④ (2 gate paths) · header ④",
                         self.proposed("scripts/dispatch_check.py", "scripts/hook_agent.py", "README.md"))
        self.assertEqual("grade: proposed ② (1 code path) · header ④", self.proposed("scripts/check_old.py"))
        self.gates("gate: tests/test_gate.py")
        self.assertEqual("grade: proposed ④ (1 gate path) · header ④", self.proposed("tests/test_gate.py"))

    def test_star_and_question_mark_do_not_cross_a_slash(self):
        self.gates("gate: src/*.py")
        self.assertEqual("grade: proposed ② (1 code path) · header ④", self.proposed("src/sub/x.py"))
        self.assertEqual("grade: proposed ④ (1 gate path) · header ④", self.proposed("src/x.py"))
        self.gates("gate: src/?/x.py")
        self.assertEqual("grade: proposed ② (1 code path) · header ④", self.proposed("src/a/b/x.py"))
        self.gates("gate: src/**/*.py")
        self.assertEqual("grade: proposed ④ (1 gate path) · header ④", self.proposed("src/sub/x.py"))
        self.assertEqual("grade: proposed ④ (1 gate path) · header ④", self.proposed("src/x.py"))

    def test_a_folder_above_or_below_the_fixed_head_of_a_glob_is_a_gate_path(self):
        self.gates("gate: scripts/hook_*.py")
        for items, want in ((("scripts/hooks_old/",), "④ (1 gate path)"), (("scripts/",), "④ (1 gate path)"),
                            (("lib/",), "③ (2 code paths)"), (("docs/",), "① (docs only)")):
            with self.subTest(items=items):
                self.assertEqual(f"grade: proposed {want} · header ④", self.proposed(*items))

    def test_an_absolute_path_is_matched_relative_to_the_named_tree_that_holds_it(self):
        # v4 G1-2: a path of another repository the order does not name is read from its text and is no gate path;
        # under a tree head that names that repository it is matched against that tree
        other = self.tmp / "other"
        (other / "scripts").mkdir(parents=True)
        git(other, "init", "-q")
        self.gates("gate: scripts/check_*.py")
        self.assertEqual("grade: proposed ② (1 code path) · header ④",
                         self.proposed(str(other / "scripts" / "check_new.py"), tree=False))
        write = f"(worktree `{other}` 안) `{other / 'scripts' / 'check_new.py'}`" + ENGINE
        self.assertEqual("grade: proposed ④ (1 gate path) · header ④", self.grade_line(self.order("④", write=write)))

    def test_a_glob_ending_in_a_slash_matches_what_is_under_it(self):
        # v4 G2 (F6): `gate: scripts/` reads as `scripts/**`
        self.gates("gate: scripts/")
        self.assertEqual("grade: proposed ④ (1 gate path) · header ④", self.proposed("scripts/x.sh"))
        self.assertEqual("grade: proposed ④ (1 gate path) · header ④", self.proposed("scripts/sub/y.py"))
        self.assertEqual("grade: proposed ② (1 code path) · header ④", self.proposed("src/x.sh"))

    def test_a_header_below_a_gate_path_fails(self):
        self.gates("gate: scripts/x.py")
        self.fails(self.order("③"), "order: header grade ③ is below the proposed grade ④ (1 gate path)")

    def test_a_wrong_gate_line_fails_an_implementation_order_with_its_line_number(self):
        for line in ("gate: /etc/x.py", "gate:", "gate: ../x.py", "path: x.py", "gate: scripts/x.py # memo"):
            with self.subTest(line=line):
                self.gates("gate: scripts/a.py", line)
                path = self.order("④")
                out = self.fails(path, "grade-gates", "line 5")
                self.assertIn("grade: proposed unavailable (grade-gates not read) · header ④", out.splitlines())
                proc = self.dry(self.order("④", stage="탐색"))
                self.assertEqual(0, proc.returncode, proc.stdout)

    def test_the_tracked_project_file_declares_gate_paths_the_local_file_does_not(self):
        # C-45: `## grade-gates` of `.claude/devenv.md` in the main worktree; a local section wins whole
        (self.top / ".claude" / "devenv.md").write_text("## grade-gates\ngate: scripts/dispatch_*.py\n",
                                                        encoding="utf-8")
        self.assertEqual("grade: proposed ④ (1 gate path) · header ④", self.proposed("scripts/dispatch_check.py"))
        self.gates("gate: scripts/hook_*.py")
        self.assertEqual("grade: proposed ② (1 code path) · header ④", self.proposed("scripts/dispatch_check.py"))
        self.assertEqual("grade: proposed ④ (1 gate path) · header ④", self.proposed("scripts/hook_agent.py"))
        (self.top / ".claude" / "devenv.md").write_text("## grade-gates\ngate: ../x.py\n", encoding="utf-8")
        (self.top / ".claude" / "devenv.local.md").write_text(LAYER, encoding="utf-8")
        out = self.fails(self.order("④"), "devenv.md line 2")
        self.assertIn("grade: proposed unavailable (grade-gates not read) · header ④", out.splitlines())

    def test_an_empty_local_section_hiding_the_tracked_gates_prints_a_note(self):
        # fix pass 1 (judge M): the local section still wins whole, and `order: note:` names both files
        tracked = self.top / ".claude" / "devenv.md"
        tracked.write_text("## grade-gates\ngate: scripts/dispatch_*.py\n", encoding="utf-8")
        self.gates()
        proc = self.dry(self.order("④"))
        self.assertEqual(0, proc.returncode, proc.stdout)
        self.assertIn("grade: proposed ② (1 code path) · header ④", proc.stdout.splitlines())
        notes = [ln for ln in proc.stdout.splitlines() if ln.startswith("order: note:")]
        self.assertEqual(1, len(notes), proc.stdout)
        self.assertIn(f"`## grade-gates` in {tracked} is not read;", notes[0])
        self.assertIn("devenv.local.md holds the section", notes[0])
        (self.top / ".claude" / "devenv.local.md").write_text(LAYER, encoding="utf-8")
        proc = self.dry(self.order("④"))
        self.assertFalse([ln for ln in proc.stdout.splitlines() if ln.startswith("order: note:")], proc.stdout)

    def test_the_user_layer_section_is_not_read_and_a_note_says_so(self):
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / "devenv.local.md").write_text("## grade-gates\ngate: scripts/x.py\n",
                                                                encoding="utf-8")
        proc = self.dry(self.order("②"))
        self.assertEqual(0, proc.returncode, proc.stdout)
        self.assertIn("grade: proposed ② (1 code path) · header ②", proc.stdout.splitlines())
        notes = [ln for ln in proc.stdout.splitlines() if ln.startswith("order: note:")]
        self.assertEqual(1, len(notes), proc.stdout)
        self.assertIn("only the project layer", notes[0])


class TestHeaderGrade(Case):
    """G3: an implementation order whose header grade is below the proposal fails unless its header block holds one
    lowered-grade line with a reason; a higher header passes; the ambiguity line is no longer read."""

    def test_a_lower_header_fails(self):
        out = self.fails(self.order("①"), "order: header grade ① is below the proposed grade ② (1 code path)",
                         "등급 내림")
        self.assertIn("grade: proposed ② (1 code path) · header ①", out.splitlines())
        self.fails(self.order("②", write=write_list("scripts/x.py", "scripts/y.py")),
                   "order: header grade ② is below the proposed grade ③ (2 code paths)")

    def test_a_lowered_grade_line_with_a_reason_passes(self):
        for extra in ("등급 내림: 한 줄 고침이라 검수 하나로 둔다", "- 등급 내림: 이유", "**등급 내림:** 이유"):
            with self.subTest(extra=extra):
                proc = self.dry(self.order("①", extra=extra))
                self.assertEqual(0, proc.returncode, proc.stdout)
                self.assertIn("grade: proposed ② (1 code path) · header ①", proc.stdout.splitlines())

    def test_an_empty_or_doubled_lowered_line_fails(self):
        self.fails(self.order("①", extra="등급 내림:  "), "order: line 등급 내림 is empty")
        self.fails(self.order("①", extra="등급 내림: a\n등급 내림: b"), "order: line 등급 내림 appears 2 times")
        self.fails(self.order("④", extra="등급 내림:"), "order: line 등급 내림 is empty")

    def test_a_lowered_line_below_the_first_heading_does_not_count(self):
        path = self.order("①", after="\n## 메모\n등급 내림: 아래에 적은 이유\n")
        self.fails(path, "order: header grade ① is below the proposed grade ②")

    def test_a_higher_header_passes(self):
        for grade in ("②", "③", "④"):
            with self.subTest(grade=grade):
                self.assertEqual(f"grade: proposed ② (1 code path) · header {grade}",
                                 self.grade_line(self.order(grade)))

    def test_the_ambiguity_line_is_optional_and_not_read(self):
        path = self.order("②")
        path.write_text("\n".join(ln for ln in path.read_text(encoding="utf-8").splitlines()
                                  if not ln.startswith("등급 애매:")) + "\n", encoding="utf-8")
        self.assertEqual(0, self.dry(path).returncode)
        for value in ("", "예", "예 · ③/④ · ④", "예 · ③/③ · ③", "yes · ③/④ · ④"):
            with self.subTest(value=value):
                proc = self.dry(self.order("④", ambiguity=value))
                self.assertEqual(0, proc.returncode, proc.stdout)

    def test_the_checked_bytes_are_the_sealed_bytes(self):
        module = load()
        path = self.order("②")
        real = module.area_files

        def changed(area):
            path.write_text(path.read_text(encoding="utf-8") + "\n바뀐 줄\n", encoding="utf-8")
            return real(area)
        module.area_files = changed
        buf = io.StringIO()
        cwd = os.getcwd()
        os.chdir(self.top)
        try:
            with redirect_stdout(buf):
                code = module.main(["order", str(path), "--home", str(self.home)])
        finally:
            os.chdir(cwd)
        self.assertEqual(6, code, buf.getvalue())
        self.assertIn("order: the order file changed while it was checked", buf.getvalue())
        self.assertFalse((self.top / ".improve" / "state" / "dispatch-seal" / "demo.json").exists())

    def test_a_reseal_also_seals_only_the_checked_bytes(self):
        path = self.order("②")
        self.assertEqual(0, self.run_check("order", str(path)).returncode)
        module = load()
        real = module.area_files

        def changed(area):
            path.write_text(path.read_text(encoding="utf-8") + "\n바뀐 줄\n", encoding="utf-8")
            return real(area)
        module.area_files = changed
        buf = io.StringIO()
        cwd = os.getcwd()
        os.chdir(self.top)
        try:
            with redirect_stdout(buf):
                code = module.main(["order", "--reseal", "fix pass", str(path), "--home", str(self.home)])
        finally:
            os.chdir(cwd)
        self.assertEqual(6, code, buf.getvalue())
        self.assertIn("order: the order file changed while it was checked", buf.getvalue())
        seal = self.top / ".improve" / "state" / "dispatch-seal" / "demo.json"
        self.assertEqual(1, len(json.loads(seal.read_text(encoding="utf-8"))["entries"]))


class TestGradeLine(Case):
    """G5: the `grade:` line follows the PASS line or the last failure line, before the warnings; it carries fixed
    words and numbers only, and an exit 3 prints none."""

    def test_the_line_follows_the_pass_line_and_comes_before_the_warnings(self):
        path = self.order("③", extra="상향 근거: ①")
        self.assertEqual(["order: PASS demo", "grade: proposed ② (1 code path) · header ③", W4],
                         self.dry(path).stdout.splitlines())
        proc = self.run_check("order", str(path))
        lines = proc.stdout.splitlines()
        self.assertEqual(0, proc.returncode, proc.stdout)
        self.assertEqual(["order: PASS demo", "grade: proposed ② (1 code path) · header ③"], lines[:2])
        self.assertTrue(lines[2].startswith("order: note: "), lines)
        self.assertEqual(W4, lines[-1])

    def test_the_line_follows_the_last_failure_line(self):
        path = self.order("①", extra="상향 근거: ①")
        path.write_text(path.read_text(encoding="utf-8").replace("역할: worker-a · sonnet · high", "역할: x"),
                        encoding="utf-8")
        lines = self.fails(path).splitlines()
        at = lines.index("grade: proposed ② (1 code path) · header ①")
        self.assertTrue(all(ln.startswith("order: ") for ln in lines[:at]), lines)
        self.assertEqual([W4], lines[at + 1:])

    def test_a_header_that_cannot_be_read_is_unavailable(self):
        path = self.order("②")
        path.write_text(path.read_text(encoding="utf-8").replace("등급: ②", "등급: ⑤"), encoding="utf-8")
        self.assertEqual("grade: proposed ② (1 code path) · header unavailable", self.grade_line(path, code=6))

    def test_an_exit_three_prints_no_grade_line(self):
        (self.top / ".gitignore").write_text("/.improve/engine/\n/.claude/devenv.local.md\n", encoding="utf-8")
        proc = self.run_check("order", str(self.order("②")))
        self.assertEqual(3, proc.returncode, proc.stdout)
        self.assertNotIn("grade:", proc.stdout)

    def test_the_pattern_takes_the_engine_words_only(self):
        module = load()
        for line in ("grade: proposed ② (1 code path) · header ③", "grade: proposed ③ (12 code paths) · header ①",
                     "grade: proposed ④ (1 gate path) · header ④", "grade: proposed ④ (3 gate paths) · header ②",
                     "grade: proposed ① (docs only) · header unavailable", "grade: proposed ② (tests only) · header ②",
                     "grade: proposed ① (no paths) · header ①",
                     "grade: proposed unavailable (2 unresolved paths) · header ④",
                     "grade: proposed unavailable (grade-gates not read) · header ③",
                     "grade: proposed unavailable (path read error) · header ②"):
            with self.subTest(line=line):
                self.assertTrue(module.GRADE_LINE.fullmatch(line))
        for line in ("grade: proposed ② (scripts/x.py) · header ③", "grade: proposed ② (1 code path) · header ③ obey",
                     "grade: proposed ② (1 code paths) · header ③", "grade: proposed ③ (01 code paths) · header ③",
                     "grade: proposed ② (2 code path) · header ③", "grade: proposed ⑤ (1 code path) · header ③",
                     "grade: proposed ② (1 code path) · header 등급", "grade: proposed ②  (1 code path) · header ③"):
            with self.subTest(line=line):
                self.assertFalse(module.GRADE_LINE.fullmatch(line))


class TestGradeWarnings(Case):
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
        self.assertEqual([W4], self.warnings(self.order("②", extra="상향 근거: ①")))

    def test_the_exit_code_does_not_change_and_the_seal_is_written(self):
        path = self.order("②", extra="상향 근거: ①")
        proc = self.run_check("order", str(path))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(W4, proc.stdout.splitlines())
        self.assertTrue((self.top / ".improve" / "state" / "dispatch-seal" / "demo.json").is_file())

    def test_failure_lines_come_before_warning_lines(self):
        path = self.order("①", extra="상향 근거: ①")
        lines = self.fails(path, "order: header grade ① is below").splitlines()
        warn_at = [n for n, ln in enumerate(lines) if ln.startswith("WARNING:")]
        fail_at = [n for n, ln in enumerate(lines) if ln.startswith("order: ")]
        self.assertTrue(warn_at and fail_at, lines)
        self.assertLess(max(fail_at), min(warn_at))

    def test_a_clean_order_prints_the_pass_line_and_the_grade_line(self):
        proc = self.dry(self.order("②"))
        self.assertEqual(["order: PASS demo", "grade: proposed ② (1 code path) · header ②"], proc.stdout.splitlines())

    def test_a_failure_while_judging_the_warnings_never_changes_the_exit_code(self):
        module = load()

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
        self.assertEqual(["order: PASS demo", "grade: proposed ② (1 code path) · header ②",
                          "WARNING: grade warnings skipped (RuntimeError)"], buf.getvalue().splitlines())

    def test_a_symlink_loop_in_the_write_list_is_not_a_failure(self):
        os.symlink(self.tmp / "wt" / "scripts" / "loop.py", self.tmp / "wt" / "scripts" / "loop.py")
        for stage in ("탐색", "구현"):
            with self.subTest(stage=stage):
                proc = self.dry(self.order("②", stage=stage, write=write_list("scripts/loop.py")))
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def test_the_gate_list_and_the_old_warnings_are_gone(self):
        module = load()
        self.assertFalse(hasattr(module, "GATE_MODULES"))
        self.assertEqual((W4,), tuple(module.GRADE_WARNINGS))
        self.assertNotIn("ambiguity", module.REQUIRED)
        self.assertEqual("등급 내림:", module.KO_LABELS["lowered"])
        text = SCRIPT.read_text(encoding="utf-8")
        for gone in ("heavy grade on docs only", "gate code across modules", "with non-test code or no write list",
                     "the lower grade stands when in doubt"):
            self.assertNotIn(gone, text)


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


if __name__ == "__main__":
    unittest.main()
