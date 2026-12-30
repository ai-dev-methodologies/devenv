"""Tests for `rules_layer.py points` (every override point of a project with the answer its reader gives, whether each
layer holds a section for it and is read for it, and what happens when it is left alone) and for `init-project`, which
prints the same table after the sample.

Every test uses a temporary home with its own made-up agent definitions and placed default lane table, and a
temporary repository, so no real rules file or definition is read. No lane type name of the engine is written here:
the engine's own names are read from the module.
"""
import contextlib
import importlib.util
import io
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "rules_layer.py"
DOCTOR = ROOT / "scripts" / "doctor.py"
README = ROOT / "docs" / "reference.md"
README_KO = ROOT / "docs" / "reference.ko.md"
CYCLE_SKILL = ROOT / "skills" / "cycle" / "SKILL.md"
NEW = ".claude/devenv.local.md"
LEGACY = ".claude/handoff-rules.local.md"
TYPES = {"t-impl": ("sonnet", "high"), "t-rev": ("opus", "high"), "t-goal": ("opus", "high"),
         "t-plan": ("sonnet", "high")}
TABLE = "implement: t-impl\nreview: t-rev\ngoal-review: t-goal\nplan: t-plan\n"
DEFAULT_LANES = "implement t-impl (default), review t-rev (default), goal-review t-goal (default), plan t-plan (default)"
SEP = " · "
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
HUGE = "9" * 4400  # past Python's 4300-digit limit on int(): the rounds reader raises on it


def load(name="rules_layer"):
    spec = importlib.util.spec_from_file_location(f"{name}_points_under_test", ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read(path):
    return path.read_text(encoding="utf-8")


def table_rows(text, heading):
    """The cells of each body row of the first table after the line `heading`."""
    lines = text.splitlines()
    i = lines.index(heading)
    while not lines[i].startswith("|"):
        i += 1
    rows = []
    for ln in lines[i + 2:]:
        if not ln.startswith("|"):
            break
        rows.append([c.strip() for c in ln.strip().strip("|").split("|")])
    return rows


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        for name, (model, effort) in TYPES.items():
            self.put(self.home / ".claude" / "agents" / f"{name}.md",
                     f"---\nname: {name}\ndescription: a made-up type\nmodel: {model}\neffort: {effort}\n---\nbody\n")
        self.rl = load()
        self.put(self.home / ".claude" / self.rl.LANE_TABLE, TABLE)
        self.repo = self.tmp / "proj"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")

    def git(self, *args, repo=None):
        subprocess.run(["git", *GIT_ID, "-C", str(repo or self.repo), *args], check=True, capture_output=True)

    def put(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def project(self, text, name=NEW, repo=None):
        return self.put((repo or self.repo) / name, text)

    def user(self, text):
        return self.put(self.home / NEW, text)

    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.rl.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def points(self, folder=None):
        code, out, err = self.main("points", folder or self.repo, "--home", self.home)
        self.assertEqual(0, code, out + err)
        return out

    def rows(self, out=None):
        """{name: [value, project mark, user mark, phrase, note or ""]} of the table's rows."""
        lines = (self.points() if out is None else out).splitlines()
        self.assertEqual(self.rl.POINTS_HEADER, lines[0])
        self.assertEqual(self.rl.POINTS_SET_LINE, lines[1])
        self.assertTrue(re.fullmatch(r"points: \d+ invalid", lines[-1]), lines[-1])
        names = set(self.rl.KNOWN_SECTIONS) | {n for n, _ in self.rl.USER_ONLY_POINTS}
        found = {}
        for ln in lines[2:-1]:
            parts = ln.split(SEP)
            if parts[0] not in names:
                continue
            self.assertIn(len(parts), (5, 6), ln)
            found[parts[0]] = parts[1:] + ([""] if len(parts) == 5 else [])
        return found

    def assert_marks_none_except(self, rows, *names):
        for sid in self.rl.KNOWN_SECTIONS:
            if sid not in names:
                with self.subTest(point=sid):
                    self.assertEqual(["project: none", "user: none"], rows[sid][1:3], rows[sid])


class PointsTests(Case):
    def test_01_no_layer_file_every_mark_is_none_and_each_value_is_its_readers_answer(self):
        out = self.points()
        lines = out.splitlines()
        rows = self.rows(out)
        user_only = [name for name, _ in self.rl.USER_ONLY_POINTS]
        self.assertEqual(list(self.rl.KNOWN_SECTIONS) + user_only, [ln.split(SEP)[0] for ln in lines[2:-1]])
        self.assertEqual(27, len(self.rl.KNOWN_SECTIONS))
        self.assert_marks_none_except(rows)
        for sid in self.rl.KNOWN_SECTIONS:
            with self.subTest(point=sid):
                self.assertEqual([self.rl.LEFT_ALONE[sid], ""], rows[sid][3:])
                self.assertFalse(rows[sid][0].startswith("invalid"), rows[sid])
        for sid in self.rl.SKILL_ONLY_IDS + ("paths", "dispatch-check", "worker-rules", "premise", "grade-gates",
                                              "priority"):
            self.assertEqual(self.rl.NOT_SET, rows[sid][0], sid)
        self.assertEqual("rounds 1", rows["review-rounds"][0])
        self.assertEqual(f"{self.rl.SECOND_JUDGMENT_DEFAULT} (engine)", rows["second-judgment"][0])
        self.assertEqual(DEFAULT_LANES, rows["lanes"][0])
        self.assertEqual(", ".join(f"{k} {v}" for k, v in self.rl.DEFAULT_LIMITS.items()), rows["lean-limits"][0])
        self.assertEqual("declared-minutes 60, declared-renewals 2, busy-minutes 10, stale-minutes 30, max-running 10",
                         rows["lane-ledger"][0])
        for name, phrase in self.rl.USER_ONLY_POINTS:
            with self.subTest(point=name):
                self.assertEqual(["project: none", "user-only", phrase, ""], rows[name][1:])
        self.assertEqual("warn 70, block 94, max-blocks 2, off false, window automatic", rows["context-guard"][0])
        self.assertEqual(["none", "false", "false"],
                         [rows[n][0] for n in ("project-off", "lane-ledger (off)", "worker-rules (project: off)")])
        self.assertEqual("points: 0 invalid", lines[-1], "the last line is there when nothing is invalid")

    def test_02_one_section_marks_only_its_row(self):
        self.project("## plan-lane\nthe project's own planner\n")
        rows = self.rows()
        self.assertEqual(["set (1 line)", "project: set", "user: none"], rows["plan-lane"][:3])
        self.assert_marks_none_except(rows, "plan-lane")
        self.project("## lean-limits\nread_lines: 100\n")
        rows = self.rows()
        self.assertIn("read_lines 100", rows["lean-limits"][0])
        self.assertEqual(["project: set", "user: none"], rows["lean-limits"][1:3])
        self.assert_marks_none_except(rows, "lean-limits")

    def test_03_a_wrong_lanes_line_marks_only_that_row_and_the_table_goes_on(self):
        self.project("## lanes\nimplement: t-impl\nnot a lane line\n")
        code, out, err = self.main("lanes-for", self.repo, "--home", self.home)
        self.assertEqual(3, code, out + err)
        code, out, err = self.main("points", self.repo, "--home", self.home)
        self.assertEqual(0, code, err)
        rows = self.rows(out)
        self.assertTrue(rows["lanes"][0].startswith("invalid: "), rows["lanes"])
        self.assertEqual("project: set", rows["lanes"][1])
        self.assertEqual(27 + len(self.rl.USER_ONLY_POINTS), len(rows))
        others = [name for name, row in rows.items() if name != "lanes" and row[0].startswith("invalid")]
        self.assertEqual([], others)
        self.assertEqual("points: 1 invalid", out.splitlines()[-1])
        self.project("## lanes\nnot a lane line\n## grade-gates\nnot a gate line\n")
        out = self.points()
        self.assertEqual("points: 2 invalid", out.splitlines()[-1])
        self.assertTrue(self.rows(out)["grade-gates"][0].startswith("invalid: "))

    def test_04_a_user_only_section_in_the_project_layer_is_not_read_here(self):
        self.project("## context-guard\noff: true\n\n## cross-verify\nlanes: x\n\n## cross-critic\nprovider: none\n\n"
                     "## live-install\ninstall: /a /b\n\n"
                     "## doctor-settings\n- env.X\n\n## lean-full-keywords\n- word\n\n"
                     f"## project-off\n{self.repo}: agent-gate\n\n## lane-ledger\noff: true\n\n"
                     "## worker-rules\nproject: off\nuse the project's formatter\n")
        rows = self.rows()
        for name, _ in self.rl.USER_ONLY_POINTS:
            with self.subTest(point=name):
                self.assertEqual(["project: set (not read here)", "user-only"], rows[name][1:3])
        self.assertEqual(["false", "false"], [rows["lane-ledger (off)"][0], rows["worker-rules (project: off)"][0]])
        self.assertEqual("project: set", rows["lane-ledger"][1], "the section is read; its `off` line is refused")
        self.assertEqual(["set (2 lines)", "project: set"], rows["worker-rules"][:2])
        self.project("## values\n- cap: 40 KB\n")
        rows = self.rows()
        self.assertEqual([], [n for n, _ in self.rl.USER_ONLY_POINTS if rows[n][1] != "project: none"])

    def test_05_one_table_is_the_source_of_the_points_their_phrases_and_their_readers(self):
        rl = self.rl
        self.assertEqual(list(rl.KNOWN_SECTIONS), list(rl.LEFT_ALONE))
        self.assertEqual(list(rl.KNOWN_SECTIONS), list(rl.READ_BY))
        self.assertTrue(all(where in ("tree", "main") and who for who, where in rl.READ_BY.values()))
        self.assertEqual({"grade-gates": "main", "live-gate": "main", "premise": "main"},
                         {sid: where for sid, (_, where) in rl.READ_BY.items() if where == "main"})
        for sid, phrase in list(rl.LEFT_ALONE.items()) + list(rl.USER_ONLY_POINTS):
            with self.subTest(point=sid):
                self.assertTrue(phrase.strip())
                for bad in (SEP.strip(), "|", "`", "suggest:"):
                    self.assertNotIn(bad, phrase)
        en = table_rows(read(README), "### Which Points the Project Layer Overrides")
        ko = table_rows(read(README_KO), "### 프로젝트 층이 덮어쓰는 지점")
        for name, rows in (("en", en), ("ko", ko)):
            with self.subTest(readme=name):
                ids = [re.fullmatch(r"`([a-z-]+)`", r[0]).group(1) for r in rows]
                self.assertEqual(27, len(ids))
                self.assertEqual(set(rl.KNOWN_SECTIONS), set(ids))
                self.assertTrue(all(len(r) == 4 and r[3] for r in rows), rows)
        self.assertEqual(dict(rl.LEFT_ALONE), {re.fullmatch(r"`([a-z-]+)`", r[0]).group(1): r[3] for r in en})
        cycle = {m.group(1): m.group(2).replace("`", "") for m in
                 re.finditer(r"^\| `([a-z-]+)` \| [^\n]*? \| ([^|\n]+) \|$", read(CYCLE_SKILL), re.M)}
        self.assertEqual(list(rl.CYCLE_IDS), list(cycle))
        self.assertEqual({sid: rl.LEFT_ALONE[sid] for sid in rl.CYCLE_IDS}, cycle)
        lines = rl.SAMPLE.splitlines()
        listed = [re.fullmatch(r"- ([a-z-]+): (.+)", ln) for ln, fenced in zip(lines, rl.fence_flags(lines))
                  if not fenced]
        self.assertEqual(list(rl.LEFT_ALONE.items()), [(m.group(1), m.group(2)) for m in listed if m])

    def test_06_init_project_prints_the_same_table_after_the_sample(self):
        code, out, err = self.main("init-project", self.repo, "--home", self.home)
        self.assertEqual(0, code, err)
        lines = out.splitlines()
        self.assertEqual(f"created: {self.repo / NEW}", lines[0])
        start = lines.index(self.rl.POINTS_HEADER)
        self.assertEqual(self.points().splitlines(), lines[start:])
        self.assertNotIn("suggest:", "\n".join(lines[start:]))
        self.assertIn("gitignore: not ignored", lines[:start])
        rows = self.rows("\n".join(lines[start:]))
        for sid in self.rl.KNOWN_SECTIONS:
            self.assertIn(f"- {sid}: {rows[sid][3]}", read(self.repo / NEW).splitlines())
        self.put(self.repo / ".gitignore", ".claude/devenv.local.md\n")
        for folder in (self.repo, self.tmp / "plain"):
            folder.mkdir(exist_ok=True)
            code, out, err = self.main("init-project", folder, "--home", self.home)
            self.assertEqual(0, code, err)
            lines = out.splitlines()
            self.assertEqual(self.points(folder).splitlines(), lines[lines.index(self.rl.POINTS_HEADER):])
        proc = subprocess.run([sys.executable, str(DOCTOR), "init-project", "--cwd", str(self.repo), "--home",
                               str(self.home)], capture_output=True, text=True, encoding="utf-8", timeout=120,
                              env=dict(os.environ, HOME=str(self.tmp / "elsewhere")))
        self.assertEqual(0, proc.returncode, proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual(self.points().splitlines(), lines[lines.index(self.rl.POINTS_HEADER):])
        code, out, err = self.main("init-project", self.tmp / "missing", "--home", self.home)
        self.assertEqual((2, ""), (code, out))

    def test_07_the_existing_commands_print_what_they_printed(self):
        rl = self.rl
        code, out, err = self.main("paths", self.repo, "--home", self.home)
        self.assertEqual((0, f"toplevel: {self.repo}\nimprove_root: {self.repo / '.improve'} (engine)\n"
                             f"artifacts_root: {self.repo / 'scratch'} (engine)\n"
                             f"records_root: {self.repo / '.claude' / 'reports'} (engine)\n", ""), (code, out, err))
        self.assertEqual((0, f"lane: {rl.SECOND_JUDGMENT_DEFAULT} (engine)\n", ""),
                         self.main("second-judgment", self.repo, "--home", self.home))
        self.assertEqual((0, "".join(f"{role}: {kind} · {TYPES[kind][0]} · {TYPES[kind][1]} · default\n" for role, kind
                                     in zip(rl.LANE_ROLES, ("t-impl", "t-rev", "t-goal", "t-plan"))), ""),
                         self.main("lanes-for", self.repo, "--home", self.home))
        other = rl.SECOND_JUDGMENT_LANES[1]
        self.project(f"## second-judgment\nlane: {other}\n")
        self.assertEqual((0, f"lane: {other} (project)\n", ""), self.main("second-judgment", self.repo, "--home",
                                                                          self.home))
        legacy = self.project(f"## second-judgment\nlane: {other}\n", name=LEGACY)
        self.assertEqual((3, "", "WARNING: both .claude/devenv.local.md and .claude/handoff-rules.local.md exist; using "
                                 "devenv.local.md\n"
                                 f"second-judgment: `## second-judgment` is not read from the older file name; rename "
                                 f"{legacy} to {rl.NEW_NAME}\n"),
                         self.main("second-judgment", self.repo, "--home", self.home))
        legacy.unlink()
        (self.repo / NEW).unlink()
        (self.repo / NEW).mkdir()
        self.assertEqual((3, "", f"second-judgment: rules file unreadable: {self.repo / NEW}\n"),
                         self.main("second-judgment", self.repo, "--home", self.home))
        self.user("## second-judgment\nlane: x\n")
        code, out, err = self.main("second-judgment", self.tmp, "--home", self.home)
        self.assertEqual((0, f"lane: {rl.SECOND_JUDGMENT_DEFAULT} (engine)\n"), (code, out))
        self.assertEqual([f"WARNING: `## second-judgment` in {self.home / NEW} is not read; only the project layer "
                          f"sets the second-judgment lane"], err.splitlines())
        self.assertEqual(2, self.main("second-judgment")[0])

    def test_08_a_repository_the_gate_refuses_shows_the_second_judgment_row_invalid(self):
        self.project("## values\n- cap: 40 KB\n")
        legacy = self.project("## second-judgment\nlane: x\n", name=LEGACY)
        self.assertEqual(3, self.main("second-judgment", self.repo, "--home", self.home)[0])
        self.assertIsNone(self.rl.second_judgment(None, self.repo / NEW)[3], "the bare reader sees no problem")
        row = self.rows()["second-judgment"]
        self.assertTrue(row[0].startswith("invalid: "), row)
        legacy.unlink()
        (self.repo / NEW).unlink()
        (self.repo / NEW).mkdir()
        self.assertEqual(3, self.main("second-judgment", self.repo, "--home", self.home)[0])
        self.assertTrue(self.rows()["second-judgment"][0].startswith("invalid: "))

    def test_09_a_section_in_both_layers_marks_both_even_when_the_values_are_the_same(self):
        self.user("## lean-limits\nread_lines: 100\n\n## plan-lane\nmine\n\n## priority\n1. bug: bugs first\n\n"
                  "## dispatch-check\ncommand: true\n\n## review-rounds\nrounds: 3\n\n## worker-rules\nuse uv\n")
        rows = self.rows()
        self.assertIn("read_lines 100", rows["lean-limits"][0])
        self.assertEqual(["project: none", "user: set"], rows["lean-limits"][1:3])
        self.assertEqual(["set (1 line)", "project: none", "user: set"], rows["plan-lane"][:3])
        self.assertEqual("1 class (user)", rows["priority"][0], "the reader's own layer, beside its answer")
        self.assertEqual("set (1 line)", rows["dispatch-check"][0])
        self.assertEqual("rounds 3", rows["review-rounds"][0])
        self.assertEqual("set (1 line)", rows["worker-rules"][0])
        self.assert_marks_none_except(rows, "lean-limits", "plan-lane", "priority", "dispatch-check", "review-rounds",
                                      "worker-rules")
        # the project layer writes the same values again: both layers show set, with nothing guessed from values
        self.project("## lean-limits\nread_lines: 100\n\n## review-rounds\nrounds: 3\n\n## priority\n\n")
        rows = self.rows()
        for sid in ("lean-limits", "review-rounds"):
            with self.subTest(point=sid):
                self.assertEqual(["project: set", "user: set"], rows[sid][1:3])
        self.assertEqual(["project: set", "user: set (not read here)"], rows["priority"][1:3],
                         "the project's section answers before the user file is opened")
        self.assertIn("read_lines 100", rows["lean-limits"][0])
        self.assertEqual("rounds 3", rows["review-rounds"][0])
        self.assertEqual("0 classes (project)", rows["priority"][0], "the project's section wins whole, empty too")

    def test_10_no_home_path_other_project_path_or_free_text_value_reaches_the_table(self):
        other = self.tmp / "other-repo"
        self.user(f"## project-off\n{other}: agent-gate\n{self.repo}: lane-check\n\n"
                  "## cross-critic\nprovider: claude\nmodel: private-model\n\n## paths\nledger: private/ledger.tsv\n\n"
                  "## dispatch-check\ncommand: tool --token=abc123\n\n## doctor-settings\n- env.PRIVATE_NAME\n\n"
                  "## lean-full-keywords\n- private-word\n\n## context-guard\nwarn: 60\n")
        self.project("## state-files\n- private/state.md\n\n## premise\nrule-files: private/rules.md\n\n"
                     "## grade-gates\ngate: private/**\n\n## lanes\nimplement: t-rev\n")
        out = self.points()
        for hidden in (str(self.tmp), str(self.home), str(other), "abc123", "private"):
            self.assertNotIn(hidden, out)
        rows = self.rows(out)
        self.assertEqual("lane-check", rows["project-off"][0])
        self.assertTrue(rows["context-guard"][0].startswith("warn 60, block 94"), rows["context-guard"])
        self.assertTrue(rows["lanes"][0].startswith("implement t-rev (project), review t-rev (default)"), rows["lanes"])
        self.assertEqual(["set (1 line)", "project: none", "user: set"], rows["paths"][:3])
        for name in ("cross-critic", "doctor-settings", "lean-full-keywords"):
            self.assertTrue(rows[name][0].startswith("set ("), rows[name])

    def test_11_a_block_copied_out_of_the_sample_reads_as_written(self):
        rl = self.rl
        lines = rl.SAMPLE.splitlines()
        flags = rl.fence_flags(lines)
        blocks, current = {}, None
        for ln, fenced in zip(lines, flags):
            if fenced and ln.startswith("## "):
                current = ln[3:].strip()
                blocks[current] = [ln]
            elif fenced and current and not ln.startswith("```"):
                blocks[current].append(ln)
        copied = "".join("\n".join(blocks[sid]) + "\n" for sid in ("second-judgment", "grade-gates", "lanes", "paths",
                                                                   "lean-limits"))
        for text in (rl.SAMPLE + "\n" + copied, copied):
            with self.subTest(with_sample=text != copied):
                path = self.project(text)
                self.assertEqual([], rl.section_warnings(path))
                self.assertEqual((0, f"lane: {rl.SECOND_JUDGMENT_DEFAULT} (project)\n", ""),
                                 self.main("second-judgment", self.repo, "--home", self.home))
                self.assertEqual((["scripts/check_*.py"], [], []), rl.grade_gates(None, path))
                self.assertEqual(0, self.main("lanes-for", self.repo, "--home", self.home)[0])
                values, warns = rl.paths([None, path])
                self.assertEqual(({k: (v, "project") for k, v in rl.PATH_DEFAULTS.items()}, []), (values, warns))
                self.assertEqual((rl.DEFAULT_LIMITS, []), rl.limits([path]))

    def test_12_a_project_only_section_in_the_user_layer_is_set_but_not_read_here(self):
        self.user("## grade-gates\ngate: scripts/**\n\n## second-judgment\nlane: x\n\n## lanes\nimplement: t-rev\n")
        rows = self.rows()
        for sid in ("grade-gates", "second-judgment", "lanes"):
            with self.subTest(point=sid):
                self.assertEqual(["project: none", "user: set (not read here)"], rows[sid][1:3])
        self.assertEqual(self.rl.NOT_SET, rows["grade-gates"][0])
        self.assertEqual(f"{self.rl.SECOND_JUDGMENT_DEFAULT} (engine)", rows["second-judgment"][0])
        self.assertEqual(DEFAULT_LANES, rows["lanes"][0])

    def test_13_a_project_value_the_reader_refuses_leaves_the_answer_as_it_was(self):
        self.project("## lane-ledger\nbusy-minutes: 30\noff: true\n\n## review-rounds\nrounds: 5\n")
        rows = self.rows()
        self.assertIn("busy-minutes 10", rows["lane-ledger"][0])
        self.assertEqual("rounds 1", rows["review-rounds"][0])
        self.assertEqual(["project: set", "project: set"], [rows["lane-ledger"][1], rows["review-rounds"][1]],
                         "set says the layer holds a section the point reads, not that its lines were applied")
        self.project("## lane-ledger\nbusy-minutes: 5\n\n## review-rounds\nrounds: 1\n")
        rows = self.rows()
        self.assertIn("busy-minutes 5", rows["lane-ledger"][0])

    def test_14_a_linked_worktree_reads_grade_gates_from_the_main_worktree_as_the_order_check_does(self):
        self.put(self.repo / "a.txt", "a\n")
        self.git("add", "a.txt")
        self.git("commit", "-q", "-m", "init")
        tree = self.tmp / "linked"
        self.git("worktree", "add", "-q", "-b", "side", str(tree))
        self.project("## grade-gates\nnot a gate line\n")
        rows = self.rows(self.points(tree))
        self.assertTrue(rows["grade-gates"][0].startswith("invalid: "), rows["grade-gates"])
        self.assertEqual("", rows["grade-gates"][4], "one project file: nothing to tell apart")
        self.project("## values\n- mine\n", repo=tree)
        out = self.points(tree)
        self.assertIn(self.rl.POINTS_BOTH_FILES, out.splitlines()[:3])
        rows = self.rows(out)
        self.assertTrue(rows["grade-gates"][0].startswith("invalid: "), rows["grade-gates"])
        self.assertEqual(["project: set", self.rl.MAIN_NOTE], [rows["grade-gates"][1], rows["grade-gates"][4]])
        self.assertEqual("project: none", rows["premise"][1])
        self.assertEqual(self.rl.MAIN_NOTE, rows["premise"][4])
        self.assertEqual(["project: set", ""], [rows["values"][1], rows["values"][4]], "this worktree's file")
        self.assertNotIn(self.rl.POINTS_BOTH_FILES, self.points(self.repo))

    def test_15_a_reader_that_raises_marks_only_its_row(self):
        self.assertRaises(ValueError, load("review_rounds").rounds_cap, self.user(f"## review-rounds\nrounds: {HUGE}\n"),
                          None)
        code, out, err = self.main("points", self.repo, "--home", self.home)
        self.assertEqual(0, code, err)
        rows = self.rows(out)
        self.assertEqual(self.rl.READER_FAILED, rows["review-rounds"][0])
        self.assertEqual(["project: none", "user: set"], rows["review-rounds"][1:3])
        self.assertEqual("points: 1 invalid", out.splitlines()[-1])

        def missing():
            raise FileNotFoundError("agent_def.py")
        self.rl.agent_def = missing  # the module that reads the lane definitions is not there
        out = self.points()
        rows = self.rows(out)
        self.assertEqual(self.rl.READER_FAILED, rows["lanes"][0])
        self.assertEqual("points: 2 invalid", out.splitlines()[-1])
        self.assertEqual(27 + len(self.rl.USER_ONLY_POINTS), len(rows))

    def test_16_init_project_keeps_its_lines_and_exit_when_the_table_fails(self):
        self.user(f"## review-rounds\nrounds: {HUGE}\n")
        code, out, err = self.main("init-project", self.repo, "--home", self.home)
        self.assertEqual(0, code, err)
        self.assertEqual(f"created: {self.repo / NEW}", out.splitlines()[0])
        self.assertIn("points: 1 invalid", out)
        (self.repo / NEW).unlink()
        proc = subprocess.run([sys.executable, str(DOCTOR), "init-project", "--cwd", str(self.repo), "--home",
                               str(self.home)], capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(f"created: {self.repo / NEW}", proc.stdout.splitlines()[0])
        (self.repo / NEW).unlink()

        def broken(*_):
            raise RuntimeError("table")
        self.rl.point_lines = broken
        code, out, err = self.main("init-project", self.repo, "--home", self.home)
        self.assertEqual(0, code)
        self.assertEqual([f"created: {self.repo / NEW}", "gitignore: not ignored"], out.splitlines()[:2])
        self.assertNotIn(self.rl.POINTS_HEADER, out)
        self.assertEqual(self.rl.TABLE_FAILED + "\n", err)

    def test_17_an_unreadable_user_folder_leaves_init_project_and_the_doctor_at_exit_0(self):
        claude = self.home / ".claude"
        claude.chmod(0)
        self.addCleanup(claude.chmod, stat.S_IRWXU)
        if os.access(claude, os.R_OK):
            self.skipTest("this user reads a folder with mode 000")
        code, out, err = self.main("init-project", self.repo, "--home", self.home)
        self.assertEqual(0, code, err)
        self.assertEqual(f"created: {self.repo / NEW}", out.splitlines()[0])
        self.assertNotIn("Traceback", err)
        (self.repo / NEW).unlink()
        proc = subprocess.run([sys.executable, str(DOCTOR), "init-project", "--cwd", str(self.repo), "--home",
                               str(self.home)], capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(f"created: {self.repo / NEW}", proc.stdout.splitlines()[0])
        code, out, err = self.main("points", self.repo, "--home", self.home)
        self.assertEqual(0, code, err)
        self.assertNotIn("Traceback", err)

    def test_18_a_home_whose_tilde_cannot_be_expanded_is_a_usage_error(self):
        for args in (("points", self.repo), ("init-project", self.repo)):
            with self.subTest(args[0]):
                code, out, err = self.main(*args, "--home", "~no-such-user-for-devenv-tests")
                self.assertEqual((2, ""), (code, out))
                self.assertNotIn("Traceback", err)
        self.assertFalse((self.repo / NEW).exists())

    def test_19_a_free_text_point_shows_its_line_count(self):
        self.project("## state-files\nnotes.md\n")
        self.assertEqual(["set (1 line)", "project: set", "user: none"], self.rows()["state-files"][:3])
        self.project("".join(f"## {sid}\none line\n\n" for sid in self.rl.SKILL_ONLY_IDS))
        rows = self.rows()
        for sid in self.rl.SKILL_ONLY_IDS:
            with self.subTest(point=sid):
                self.assertEqual("set (1 line)", rows[sid][0])

    def test_20_marks_and_counts_follow_the_layers_and_the_text_the_reader_takes(self):
        # `project: off` in the user layer drops the project layer's worker rules: that section is not read here
        user = self.user("## worker-rules\nproject: off\nuse uv\n")
        project = self.project("## worker-rules\nuse the project's formatter\n")
        self.assertEqual("", self.rl.worker_rule_layers(user, project)[0]["project"])
        self.assertEqual(["set (1 line)", "project: set (not read here)", "user: set"], self.rows()["worker-rules"][:3])
        # the reader keeps fenced text as written, so the count does too
        self.user("## worker-rules\n```\nkeep this\n```\n")
        self.assertEqual("```\nkeep this\n```", self.rl.worker_rule_layers(user, None)[0]["user"])
        self.assertEqual(["set (4 lines)", "project: set", "user: set"], self.rows()["worker-rules"][:3])
        # a project `## priority` answers before the user file is opened
        self.user("## priority\n1. bug: bugs first\n")
        self.project("## priority\n1. doc: docs first\n")
        self.assertEqual(["1 class (project)", "project: set", "user: set (not read here)"],
                         self.rows()["priority"][:3])

    def test_21_a_linked_worktree_names_the_file_its_readers_picked(self):
        self.put(self.repo / "a.txt", "a\n")
        self.git("add", "a.txt")
        self.git("commit", "-q", "-m", "init")
        tree = self.tmp / "linked"
        self.git("worktree", "add", "-q", "-b", "side", str(tree))
        self.project("## values\n- mine\n", name=LEGACY, repo=tree)
        self.project("## grade-gates\nnot a gate line\n\n## values\n- main\n")
        self.assertEqual(self.repo / NEW, self.rl.project_file(tree, self.repo)[0], "the main worktree's file wins")
        out = self.points(tree)
        self.assertNotIn(self.rl.POINTS_BOTH_FILES, out)
        self.assertIn(self.rl.POINTS_MAIN_FILE, out.splitlines()[:3])
        rows = self.rows(out)
        self.assertEqual(["project: set", ""], [rows["values"][1], rows["values"][4]])
        self.assertTrue(rows["grade-gates"][0].startswith("invalid: "), rows["grade-gates"])

    def test_22_a_layer_that_cannot_be_read_marks_only_its_own_side_and_counts(self):
        self.user(b"## lean-limits\nread_lines: 100\n\xff\xfe\n")
        out = self.points()
        rows = self.rows(out)
        self.assertEqual(["project: none", "user: unreadable"], rows["lean-limits"][1:3])
        bad = [n for n, row in rows.items() if row[0].startswith("invalid: ") or "unreadable" in " ".join(row[1:3])]
        self.assertIn("lean-limits", bad)
        self.assertEqual(f"points: {len(bad)} invalid", out.splitlines()[-1])
        self.user("## lean-limits\nread_lines: 100\n")
        self.project(b"## values\n\xff\xfe\n")
        out = self.points()
        rows = self.rows(out)
        self.assertEqual(["project: unreadable", "user: set"], rows["lean-limits"][1:3])
        bad = [n for n, row in rows.items() if row[0].startswith("invalid: ") or "unreadable" in " ".join(row[1:3])]
        self.assertGreaterEqual(len(bad), 26)
        self.assertEqual(f"points: {len(bad)} invalid", out.splitlines()[-1])

    def test_23_an_output_that_cannot_take_the_table_keeps_the_lines_and_the_exit(self):
        runs = {"rules_layer": [sys.executable, str(SCRIPT), "init-project", str(self.repo), "--home", str(self.home)],
                "doctor": [sys.executable, str(DOCTOR), "init-project", "--cwd", str(self.repo), "--home",
                           str(self.home)]}
        for name, cmd in runs.items():
            with self.subTest(name):
                (self.repo / NEW).unlink(missing_ok=True)
                done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120,
                                      env=dict(os.environ, PYTHONIOENCODING="utf-8"))
                self.assertEqual(0, done.returncode, done.stderr)
                before = done.stdout.splitlines()[:done.stdout.splitlines().index(self.rl.POINTS_HEADER)]
                (self.repo / NEW).unlink()
                done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120,
                                      env=dict(os.environ, PYTHONIOENCODING="ascii:strict"))
                self.assertEqual((0, before, self.rl.TABLE_FAILED + "\n"),
                                 (done.returncode, done.stdout.splitlines(), done.stderr))

    def test_24_priority_with_a_home_whose_tilde_cannot_be_expanded_is_a_usage_error(self):
        code, out, err = self.main("priority", self.repo, "--home", "~no-such-user-for-devenv-tests")
        self.assertEqual((2, ""), (code, out))
        self.assertNotIn("Traceback", err)

    def test_25_the_tracked_file_marks_the_two_points_inside_the_project_cell(self):
        # C-45: `.claude/devenv.md` may hold `## paths` and `## grade-gates`; the local file wins a section it holds
        tracked = self.repo / ".claude" / "devenv.md"
        self.put(tracked, "Repository facts.\n\n## paths\nrecords_root: .improve\n\n## grade-gates\ngate: a.py\n"
                          "gate: b/\n")
        out = self.points()
        rows = self.rows(out)
        self.assertEqual(["set (1 line)", "project: none, tracked: set", "user: none"], rows["paths"][:3])
        self.assertEqual(["set (2 lines)", "project: none, tracked: set", "user: none"], rows["grade-gates"][:3])
        self.assert_marks_none_except(rows, "paths", "grade-gates")
        self.assertFalse([ln for ln in out.splitlines() if ln.startswith("tracked file")], out)
        self.project("## paths\nimprove_root: work\nledger: l.tsv\n\n## values\n- mine\n")
        rows = self.rows()
        self.assertEqual(["set (2 lines)", "project: set, tracked: set (not read here)"], rows["paths"][:2])
        self.assertEqual(["set (2 lines)", "project: none, tracked: set"], rows["grade-gates"][:2])
        self.project("## grade-gates\nnot a gate line\n")
        rows = self.rows()
        self.assertTrue(rows["grade-gates"][0].startswith("invalid: "), rows["grade-gates"])
        self.assertEqual("project: set, tracked: set (not read here)", rows["grade-gates"][1])
        self.assertEqual(["set (1 line)", "project: none, tracked: set"], rows["paths"][:2])
        self.put(tracked, "## grade-gates\ngate: ../x.py\n")
        self.project("## values\n- mine\n")
        rows = self.rows()
        self.assertTrue(rows["grade-gates"][0].startswith("invalid: "), "a wrong tracked line is the reader's stop")
        self.assertEqual(["(not set)", "project: none"], rows["paths"][:2], "no tracked mark without the section")

    def test_26_a_tracked_section_outside_the_two_points_gives_one_line(self):
        tracked = self.repo / ".claude" / "devenv.md"
        self.put(tracked, "## paths\nrecords_root: .improve\n\n## naming\ndescription: required\n\n"
                          "## anything else\nx\n")
        out = self.points()
        lines = [ln for ln in out.splitlines() if ln.startswith("tracked file")]
        self.assertEqual(1, len(lines), out)
        self.assertIn("2 sections", lines[0])
        self.assertIn("not read from this file", lines[0])
        self.assertIn(lines[0], out.splitlines()[2:4], "a head line, before the rows")
        rows = self.rows(out)
        self.assertEqual(["(not set)", "project: none", "user: none"], rows["naming"][:3])
        self.assertEqual(["set (1 line)", "project: none, tracked: set"], rows["paths"][:2])

    def test_the_rounds_value_follows_the_round_ledger_rule(self):
        rr = load("review_rounds")
        for user, project, expected in (("", "", 1), ("rounds: 4\n", "", 4), ("rounds: 4\n", "rounds: 2\n", 2),
                                        ("", "rounds: 3\n", 1), ("rounds: 11\n", "rounds: 0\n", 1),
                                        ("rounds: 2\n", "rounds: 2\n", 2), ("", "rounds: 1\n", 1)):
            with self.subTest(user=user, project=project):
                u = self.user(f"## review-rounds\n{user}")
                p = self.project(f"## review-rounds\n{project}")
                self.assertEqual(expected, rr.rounds_cap(u, p)[0])
                self.assertEqual(f"rounds {expected}", self.rows()["review-rounds"][0])

    def test_the_rounds_value_is_this_repositorys_and_names_no_other(self):
        rr = load("review_rounds")
        self.put(self.repo / "a.txt", "a\n")
        self.git("add", "a.txt")
        self.git("commit", "-q", "-m", "init")
        tree, other = self.tmp / "linked", self.tmp / "second-one"
        self.git("worktree", "add", "-q", "-b", "side", str(tree))
        other.mkdir()
        self.git("init", "-q", "-b", "main", repo=other)
        u = self.user(f"## review-rounds\nrounds: 2\n{self.repo}: rounds 5\n{other}: rounds 9\n{other}/x: rounds 99\n")
        for folder, expected in ((self.repo, 5), (tree, 5), (other, 9), (self.tmp, 2)):
            with self.subTest(folder=folder.name):
                out = self.points(folder)
                self.assertEqual(expected, rr.rounds_cap(u, None, folder)[0])
                self.assertEqual(f"rounds {expected}", self.rows(out)["review-rounds"][0])
                self.assertNotIn(str(other), out)
                self.assertNotIn("rounds 99", out)
        p = self.project(f"## review-rounds\nrounds: 4\n{self.repo}: rounds 10\n")
        self.assertEqual(4, rr.rounds_cap(u, p, self.repo)[0])
        self.assertEqual("rounds 4", self.rows()["review-rounds"][0])

    def test_an_unreadable_layer_still_says_the_reader_failed(self):
        self.user(f"## review-rounds\n{self.repo}: rounds 5\n".encode() + b"\xff\xfe\n")
        self.assertEqual(self.rl.READER_FAILED, self.rows()["review-rounds"][0])
        self.user(f"## review-rounds\n{self.repo}: rounds 5\n")
        self.project(b"## review-rounds\nrounds: 2\n\xff\xfe\n")
        self.assertEqual(self.rl.READER_FAILED, self.rows()["review-rounds"][0])

    def test_usage(self):
        self.assertEqual(2, self.main("points")[0])
        self.assertEqual(2, self.main("points", self.tmp / "missing")[0])
        self.assertEqual(2, self.main("points", self.repo, "--home")[0])
        self.assertEqual(2, self.main("points", self.repo, "--other", "x")[0])
        plain = self.tmp / "plain"
        plain.mkdir()
        self.assertEqual(27 + len(self.rl.USER_ONLY_POINTS), len(self.rows(self.points(plain))))


if __name__ == "__main__":
    unittest.main()
