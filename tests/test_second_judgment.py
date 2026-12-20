"""Tests for the second-judgment lane (scripts/rules_layer.py `second-judgment`).

Every test uses a temporary home and temporary project folders, so real rules files are never read. The module is
loaded by path and called in this process; the entry script is only read with `ast` (importing it would leave a
__pycache__ in the bundle).
"""
import ast
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "rules_layer.py"
ENTRY = ROOT / "baseline" / "files" / "scripts" / "devenv_engine.py"
NEW = ".claude/devenv.local.md"
LEGACY = ".claude/handoff-rules.local.md"
LANES = ("judge-xhigh", "judge-med", "judge-unit-max")
OUTSIDE_TOOL = "cross-" + "critic"
FINAL = "judge" + "-max"


def load():
    spec = importlib.util.spec_from_file_location("rules_layer_second_judgment_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SecondJudgmentLaneTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.repo = self.tmp / "proj"
        self.repo.mkdir()
        self.rl = load()

    def put(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def project(self, text, name=NEW):
        return self.put(self.repo / name, text)

    def user(self, text):
        return self.put(self.home / NEW, text)

    def run_command(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.rl.main(["second-judgment", *[str(a) for a in args]])
        return code, out.getvalue(), err.getvalue()

    def test_the_default_lane_is_the_extra_high_judge_and_the_project_layer_picks_a_named_lane(self):
        rl = self.rl
        # (a) no layer file: the engine default, no warning, no problem
        self.assertEqual(("judge-xhigh", "engine", [], None), rl.second_judgment(None, None))
        self.assertEqual(("judge-xhigh", "engine", [], None),
                         rl.second_judgment(None, self.repo / "missing" / "devenv.local.md"))
        # (b) the project layer picks one of the three lanes, with a list marker or a titled heading too
        for lane in LANES:
            with self.subTest(lane=lane):
                project = self.project(f"## second-judgment\nlane: {lane}\n")
                self.assertEqual((lane, "project", [], None), rl.second_judgment(None, project))
        project = self.project("## second-judgment\n- lane: judge-unit-max\n")
        self.assertEqual(("judge-unit-max", "project", [], None), rl.second_judgment(None, project))
        project = self.project("## second-judgment: why\nlane: judge-med\n")
        self.assertEqual(("judge-med", "project", [], None), rl.second_judgment(None, project))
        # (b2) the outside review tool is a value the project layer may pick too; it is not a Claude lane type
        project = self.project(f"## second-judgment\nlane: {OUTSIDE_TOOL}\n")
        self.assertEqual((OUTSIDE_TOOL, "project", [], None), rl.second_judgment(None, project))
        self.assertNotIn(OUTSIDE_TOOL, rl.SECOND_JUDGMENT_LANES)
        self.assertEqual(LANES, rl.SECOND_JUDGMENT_LANES)
        # (c) a section only inside a fence is not read
        project = self.project("```\n## second-judgment\nlane: judge-med\n```\n")
        self.assertEqual(("judge-xhigh", "engine", [], None), rl.second_judgment(None, project))
        # (d) the user layer is never read: it only warns
        user = self.user("## second-judgment\nlane: judge-med\n")
        lane, layer, warns, problem = rl.second_judgment(user, None)
        self.assertEqual(("judge-xhigh", "engine", None), (lane, layer, problem))
        self.assertEqual(1, len(warns), warns)
        self.assertIn(str(user), warns[0])
        self.assertIn("is not read", warns[0])
        project = self.project("## second-judgment\nlane: judge-unit-max\n")
        lane, layer, warns2, problem = rl.second_judgment(user, project)
        self.assertEqual(("judge-unit-max", "project", None), (lane, layer, problem))
        self.assertEqual(warns, warns2)

    def test_a_bad_setting_is_a_problem_and_never_the_default_lane(self):
        cases = [
            ("## second-judgment\nlane: opus\n", NEW, "is not one of"),
            ("## second-judgment\nlane: " + FINAL + "\n", NEW, "is not one of"),
            (f"## second-judgment\nlane: {OUTSIDE_TOOL.upper()}\n", NEW, "is not one of"),
            (f"## second-judgment\nlane: {OUTSIDE_TOOL}\n", "handoff-rules.local.md", "older file name"),
            ("## second-judgment\nlane:\n", NEW, "is not one of"),
            ("## second-judgment\nlane: `judge-med`\n", NEW, "is not one of"),
            ("## second-judgment\nlane: judge-med\nlane: judge-xhigh\n", NEW, "holds 2"),
            ("## second-judgment\nlane: judge-med\n\n## second-judgment\nlane: judge-xhigh\n", NEW, "holds 2"),
            ("## second-judgment\nlane: judge-med\nmodel: opus\n", NEW, "unknown key"),
            ("## second-judgment\njudge-med\n", NEW, "that is not"),
            ("## second-judgment\n\n", NEW, "holds 0"),
            (b"\xff\xfe## second-judgment\nlane: judge-med\n", NEW, "unreadable"),
            ("## second-judgment\nlane: judge-med\n", "handoff-rules.local.md", "older file name"),
            ("## second-judgement\nlane: judge-med\n", NEW, "looks like"),
            ("## paths\nimprove_root: .improve\n##second-judgment\nlane: judge-med\n", NEW, "looks like"),
            ("## Second-judgment\nlane: judge-med\n", NEW, "looks like"),
            ("  ## second-judgment\nlane: judge-med\n", NEW, "looks like"),
            (chr(0xFEFF) + "## second-judgment\nlane: judge-med\n", NEW, "looks like"),
            ("## paths\nimprove_root: .improve\n  ## second-judgment\n  lane: judge-med\n", NEW, "looks like"),
            ("```\nx\n## second-judgment\nlane: judge-med\n", NEW, "never closed"),
        ]
        for text, name, fragment in cases:
            with self.subTest(text=text, fragment=fragment):
                project = self.put(self.repo / ".claude" / Path(name).name, text)
                lane, _layer, _warns, problem = self.rl.second_judgment(None, project)
                self.assertIsNone(lane)
                self.assertIsNotNone(problem)
                self.assertIn(fragment, problem)
                project.unlink()

    def test_the_command_prints_the_lane_and_exits_3_on_a_bad_setting(self):
        project = self.project("## second-judgment\nlane: judge-med\n")
        self.assertEqual((0, "lane: judge-med (project)\n", ""), self.run_command(self.repo, "--home", self.home))
        project.unlink()
        self.assertEqual((0, "lane: judge-xhigh (engine)\n", ""), self.run_command(self.repo, "--home", self.home))
        self.project(f"## second-judgment\nlane: {OUTSIDE_TOOL}\n")
        self.assertEqual((0, f"lane: {OUTSIDE_TOOL} (project)\n", ""),
                         self.run_command(self.repo, "--home", self.home))
        self.project("## second-judgment\nlane: opus\n")
        code, out, err = self.run_command(self.repo, "--home", self.home)
        self.assertEqual((3, ""), (code, out))
        self.assertEqual(1, len(err.splitlines()), err)
        self.assertTrue(err.startswith("second-judgment: "), err)
        (self.repo / NEW).unlink()
        self.user("## second-judgment\nlane: judge-med\n")
        code, out, err = self.run_command(self.repo, "--home", self.home)
        self.assertEqual((0, "lane: judge-xhigh (engine)\n"), (code, out))
        self.assertEqual(1, len(err.splitlines()), err)
        self.assertTrue(err.startswith("WARNING:"), err)
        # usage errors
        self.assertEqual(2, self.run_command()[0])
        self.assertEqual(2, self.run_command(self.repo, "--home", self.home, "--x")[0])
        self.assertEqual(2, self.run_command(self.tmp / "no-such-folder")[0])
        # a project file place that is not a regular file stops the command: pick would call it missing
        (self.home / NEW).unlink()
        (self.repo / NEW).mkdir(parents=True)
        code, out, err = self.run_command(self.repo, "--home", self.home)
        self.assertEqual((3, ""), (code, out))
        self.assertEqual(1, len(err.splitlines()), err)
        self.assertIn("second-judgment: rules file unreadable", err)
        # the older-name file that `pick` leaves aside still holds a section: a problem, not the default
        (self.repo / NEW).rmdir()
        self.project("## paths\nimprove_root: .improve\n")
        self.put(self.repo / LEGACY, "## second-judgment\nlane: judge-med\n")
        code, out, err = self.run_command(self.repo, "--home", self.home)
        self.assertEqual((3, ""), (code, out))
        self.assertEqual(1, len([ln for ln in err.splitlines() if ln.startswith("second-judgment:")]), err)
        self.assertIn("older file name", err)
        # the entry script lists the command right after `paths`
        tree = ast.parse(ENTRY.read_text(encoding="utf-8"))
        commands = next(node.value for node in tree.body if isinstance(node, ast.Assign)
                        and any(isinstance(t, ast.Name) and t.id == "COMMANDS" for t in node.targets))
        table = ast.literal_eval(commands)
        self.assertEqual(("rules_layer.py", ["second-judgment"]), table["second-judgment"])
        keys = list(table)
        self.assertEqual(keys.index("paths") + 1, keys.index("second-judgment"))
