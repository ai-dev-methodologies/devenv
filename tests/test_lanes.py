"""Tests for the role lanes (scripts/rules_layer.py `lanes-for`, the `## lanes` section of the project layer, the
engine's default table in the baseline bundle) and for `dispatch_check.py plan` filling the role line from them.

Every test uses a temporary home with its own agent definitions and, unless a test says otherwise, its own placed
default table, so no real definition or rules file is read. The definitions and the table use made-up type names; the
one test that reads the bundle's table builds its definitions from the names it reads there. This module imports no
other test module; the entry script is run as a file and never imported (an import would leave a __pycache__ folder
inside the shipped bundle).
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "rules_layer.py"
DISPATCH = ROOT / "scripts" / "dispatch_check.py"
ENTRY = ROOT / "baseline" / "files" / "scripts" / "devenv_engine.py"
NEW = ".claude/devenv.local.md"
LEGACY = ".claude/handoff-rules.local.md"
HOLDER = "역할: <<role-id>> · <<role-model>> · <<role-effort>>\n"
# Made-up types: (model, effort) each pins.
TYPES = {"t-impl": ("sonnet", "high"), "t-impl-up": ("opus", "high"), "t-rev": ("opus", "high"),
         "t-rev-deep": ("opus", "xhigh"), "t-goal": ("opus", "high"), "t-plan": ("sonnet", "high"),
         "t-plan-up": ("opus", "high"), "t-own": ("opus", "medium")}
TABLE = ("# a made-up default table\n\nimplement: t-impl\nimplement@4: t-impl-up\nreview: t-rev\nreview@3: t-rev-deep\n"
         "goal-review: t-goal\nplan: t-plan\nplan@4: t-plan-up\n")


def load(name="rules_layer"):
    spec = importlib.util.spec_from_file_location(f"{name}_lanes_under_test", ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True)


def row(key, kind, layer="default"):
    model, effort = TYPES[kind]
    return f"{key}: {kind} · {model} · {effort} · {layer}"


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.repo = self.tmp / "proj"
        self.repo.mkdir()
        self.rl = load()
        for name, (model, effort) in TYPES.items():
            self.define(name, model, effort)
        self.table(TABLE)

    def put(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def define(self, name, model=None, effort=None):
        head = [f"name: {name}", "description: a made-up type"]
        head += [f"model: {model}"] if model is not None else []
        head += [f"effort: {effort}"] if effort is not None else []
        return self.put(self.home / ".claude" / "agents" / f"{name}.md", "---\n" + "\n".join(head) + "\n---\nbody\n")

    def table(self, text):
        return self.put(self.home / ".claude" / self.rl.LANE_TABLE, text)

    def project(self, text, name=NEW):
        return self.put(self.repo / name, text)

    def lanes_for(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.rl.main(["lanes-for", str(self.repo), *[str(a) for a in args], "--home", str(self.home)])
        return code, out.getvalue(), err.getvalue()

    def ok(self, *args):
        code, out, err = self.lanes_for(*args)
        self.assertEqual(0, code, out + err)
        return out.splitlines(), err

    def stops(self, *args):
        """The one reason line of an exit 3 that printed nothing on stdout."""
        code, out, err = self.lanes_for(*args)
        self.assertEqual((3, ""), (code, out), err)
        lines = [ln for ln in err.splitlines() if ln.startswith("lanes-for: ")]
        self.assertEqual(1, len(lines), err)
        return lines[0]


class DefaultAndProjectTests(Case):
    def test_1_without_a_section_the_default_table_is_used_as_it_is(self):
        self.project("## paths\nimprove_root: .improve\n")
        lines, err = self.ok()
        self.assertEqual([row("implement", "t-impl"), row("review", "t-rev"), row("goal-review", "t-goal"),
                          row("plan", "t-plan")], lines)
        self.assertEqual("", err)
        self.assertEqual([row("implement", "t-impl"), row("review", "t-rev"), row("goal-review", "t-goal"),
                          row("plan", "t-plan")], self.ok("--grade", "2")[0])
        self.assertEqual([row("implement", "t-impl"), row("review@3", "t-rev-deep"), row("goal-review", "t-goal"),
                          row("plan", "t-plan")], self.ok("--grade", "3")[0])
        self.assertEqual([row("implement@4", "t-impl-up"), row("review", "t-rev"), row("goal-review", "t-goal"),
                          row("plan@4", "t-plan-up")], self.ok("--grade", "4")[0])
        (self.repo / NEW).unlink()  # no project file at all: the same
        self.assertEqual(row("implement@4", "t-impl-up"), self.ok("--grade", "4")[0][0])

    def test_2_a_written_key_overrides_only_itself_and_a_graded_key_beats_the_plain_one(self):
        self.project("# rules\n\n## lanes\n# the implementation lane of grade 3 only\nimplement@3: t-own\n\n"
                     "review: t-own\n")
        self.assertEqual([row("implement@3", "t-own", "project"), row("review@3", "t-rev-deep"),
                          row("goal-review", "t-goal"), row("plan", "t-plan")], self.ok("--grade", "3")[0])
        self.assertEqual([row("implement@4", "t-impl-up"), row("review", "t-own", "project"),
                          row("goal-review", "t-goal"), row("plan@4", "t-plan-up")], self.ok("--grade", "4")[0])
        self.assertEqual([row("implement", "t-impl"), row("review", "t-own", "project"), row("goal-review", "t-goal"),
                          row("plan", "t-plan")], self.ok()[0])
        # a project key with a grade beats the table's plain key and the table's key of that grade
        self.project("## lanes\nimplement@4: t-own\nimplement: t-impl-up\n")
        self.assertEqual(row("implement@4", "t-own", "project"), self.ok("--grade", "4")[0][0])
        self.assertEqual(row("implement", "t-impl-up", "project"), self.ok("--grade", "1")[0][0])

    def test_2_a_section_with_a_title_and_a_type_that_pins_a_full_model_id(self):
        self.define("t-full", "claude-opus-5-5", "high")
        self.project("## lanes: per project\nplan@3: t-full\n")
        self.assertEqual("plan@3: t-full · claude-opus-5-5 · high · project", self.ok("--grade", "3")[0][3])

    def test_the_user_layer_section_is_not_read_and_gives_one_note(self):
        self.put(self.home / NEW, "## lanes\nimplement: t-own\n")
        lines, err = self.ok()
        self.assertEqual(row("implement", "t-impl"), lines[0])
        notes = [ln for ln in err.splitlines() if "## lanes" in ln]
        self.assertEqual(1, len(notes), err)
        self.assertIn("not read", notes[0])

    def test_10_known_point_headings_that_start_like_it_are_not_caught(self):
        self.project("## lane-ledger\nbusy-minutes: 5\n### lane-ledger\n## Lane-Ledger\n\n```\n## lanes\nnothing: x\n"
                     "```\n")
        self.assertEqual(row("implement", "t-impl"), self.ok()[0][0])
        # the sample init-project writes holds the heading in a closed fence
        sample = self.project(self.rl.SAMPLE)
        self.assertIn("## lanes", sample.read_text(encoding="utf-8").splitlines())
        self.assertEqual(row("implement", "t-impl"), self.ok()[0][0])

    def test_the_pin_rule_is_the_one_the_gate_uses(self):
        gate = load("hook_agent")
        for found in ({"model": "opus", "effort": "high"}, {"model": "inherit", "effort": "high"},
                      {"model": "INHERIT ", "effort": " high "}, {"model": "", "effort": None}, {"model": 3},
                      {}, {"model": "claude-opus-5-5", "effort": "max"}):
            with self.subTest(found=found):
                self.assertEqual(gate.pinned_values(found), self.rl.lane_pins(found))


class StopTests(Case):
    def test_3_each_wrong_line_stops_with_its_line_number(self):
        self.define("t-model-only", "opus")
        self.define("t-inherit", "inherit", "high")
        self.define("t-effort-only", None, "high")
        self.define("t-spaced", "opus", "very high")
        self.define("t-dotted", "opus", "a·b")
        self.define("t-effort-inherit", "opus", "inherit")
        agents = self.home / ".claude" / "agents"
        unpinned = "does not pin both model and effort in its definition ({}; `inherit` pins nothing)"
        shape = "not a `<role>[@<grade>]: <type>` line with one type name ({!r})"
        cases = (
            ("design: t-impl", "unknown role key 'design'; a key is implement, review, goal-review, plan, each with "
                               "an optional @<grade>"),
            ("design main: t-impl", shape.format("design main: t-impl")),
            ("implement@5: t-impl", "grade '5' is not one of 1 to 4"),
            ("implement@0: t-impl", "grade '0' is not one of 1 to 4"),
            ("implement: t-none", "type t-none has no definition that can be read (no definition file in the project "
                                  "or user agents folders: a built-in type or an unknown name)"),
            ("implement: t-model-only", "type t-model-only " + unpinned.format(agents / "t-model-only.md")),
            ("implement: t-inherit", "type t-inherit " + unpinned.format(agents / "t-inherit.md")),
            ("implement: t-effort-only", "type t-effort-only " + unpinned.format(agents / "t-effort-only.md")),
            ("implement: t-effort-inherit", "type t-effort-inherit " + unpinned.format(agents / "t-effort-inherit.md")),
            ("implement: t-spaced", "type t-spaced pins 'opus' and 'very high', which the role line `<id> · <model> · "
                                    "<effort>` does not take (no space or ·)"),
            ("implement: t-dotted", "type t-dotted pins 'opus' and 'a·b', which the role line `<id> · <model> · "
                                    "<effort>` does not take (no space or ·)"),
            ("implement: t-impl t-rev", shape.format("implement: t-impl t-rev")),
            ("- implement: t-impl", shape.format("- implement: t-impl")),
            ("implement: bad/type", "'bad/type' is not a subagent type name"),
            ("implement:", shape.format("implement:")),
            ("review: t-rev\nreview: t-own", "review is given twice (first on line 4)"),
        )
        for text, why in cases:
            with self.subTest(line=text):
                self.project(f"# rules\n\n## lanes\n{text}\n")
                n = 3 + text.count(chr(10)) + 1
                reason = self.stops("--grade", "3")
                self.assertEqual(f"lanes-for: `## lanes` in {self.repo / NEW} line {n}: {why}", reason)
                self.assertEqual(reason, self.stops(), "a wrong line stops whatever the grade")

    def test_3_a_line_that_looks_like_the_heading_stops(self):
        for text, n in (("## Lanes\nimplement: t-own\n", 1), ("x\n### lanes\n", 2), (" ## lanes\n", 1),
                        ("﻿## lanes\nimplement: t-own\n", 1), ("## paths\n```\n## lanes\nimplement: t-own\n", 3),
                        ("# lanes\n", 1), ("###lanes\n", 1), ("##lanes\nimplement: t-own\n", 1), ("x\n# Lanes:\n", 2),
                        ("## lanes\nimplement: t-own\n# LANES\n", 3), ("## lanesx\n", 1), ("## lane\n", 1),
                        ("x\n## lanes for CI\n", 2)):
            with self.subTest(text=text):
                self.project(text)
                reason = self.stops()
                self.assertIn(f"line {n}:", reason)
                self.assertIn("## lanes", reason)

    def test_J_K_spaces_after_the_marks_and_a_titled_heading_in_an_open_fence_stop(self):
        for text, n, why in (("## lanes\nimplement: t-own\n", 1, "looks like a `## lanes` heading"),
                             ("#\tlanes\n", 1, "looks like a `## lanes` heading"),
                             ("# lanes :\n", 1, "looks like a `## lanes` heading"),
                             ("~~~\n## lanes: CI\nreview: x\n", 2, "never closed"),
                             ("```\n## lanes\nreview: x\n", 2, "never closed")):
            with self.subTest(text=text):
                self.project(text)
                reason = self.stops()
                self.assertIn(f"line {n}:", reason)
                self.assertIn(why, reason)

    def test_L_the_fence_left_open_is_named_by_its_own_opening_line(self):
        self.project("## lanes\n~~~\n~~~\n~~~\nreview: x\n")
        self.assertEqual(f"lanes-for: `## lanes` in {self.repo / NEW} line 4: a code fence opens here and is never "
                         f"closed, so the lines after it are not read; close the fence", self.stops())

    def test_A_an_ordinary_comment_is_a_comment(self):
        for text in ("# Lane choice for CI\n## paths\nimprove_root: .improve\n", "# lanes for this repo\n",
                     "## lane-ledger\n### Lane-Ledger: x\n", "```\n# lane notes\n",
                     "# Lane notes\n## lanes\n# lanes for this repo\n# lane: x\n"):
            with self.subTest(text=text):
                self.project(text)
                self.assertEqual(row("implement", "t-impl"), self.ok()[0][0])
        self.project("## lanes: per project\n# lanes for this repo\nimplement@3: t-own\n")
        self.assertEqual(row("implement@3", "t-own", "project"), self.ok("--grade", "3")[0][0])

    def test_B_a_fence_the_section_never_closes_stops_at_its_opening_line(self):
        for text, n in (("## lanes\n```\nimplement@9: x\n", 2), ("# rules\n## lanes\nimplement: t-own\n~~~\nplan: x\n", 4)):
            with self.subTest(text=text):
                self.project(text)
                reason = self.stops()
                self.assertEqual(f"lanes-for: `## lanes` in {self.repo / NEW} line {n}: a code fence opens here and "
                                 f"is never closed, so the lines after it are not read; close the fence", reason)
        self.project("## lanes\n```\nnot: read\n```\nimplement: t-own\n## paths\n```\n")  # closed, or in another section
        self.assertEqual(row("implement", "t-own", "project"), self.ok()[0][0])

    def test_D_a_home_path_that_cannot_be_expanded_is_a_usage_error(self):
        bad = "~no-such-account-for-lanes"
        for args in ([bad], [str(self.repo), "--home", bad]):
            with self.subTest(args=args):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = self.rl.main(["lanes-for", *args])
                self.assertEqual((2, ""), (code, out.getvalue()))
                self.assertEqual(f"rules_layer: {bad} cannot be expanded (no such user)\n", err.getvalue())

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root passes any folder")
    def test_E_a_placed_table_that_cannot_be_reached_stops(self):
        scripts = (self.home / ".claude" / self.rl.LANE_TABLE).parent
        scripts.chmod(0)
        self.addCleanup(scripts.chmod, 0o755)
        reason = self.stops()
        self.assertTrue(reason.startswith(f"lanes-for: default table unreadable: {scripts / 'devenv_lanes.txt'} ("),
                        reason)
        scripts.chmod(0o755)
        (scripts / "devenv_lanes.txt").unlink()  # not there at all: the bundle's table
        self.assertIn(f"default table {self.rl.LANE_SOURCE}", self.stops())

    def test_F_a_broken_file_of_the_main_worktree_does_not_stop_the_linked_one(self):
        main, linked = self.repo, self.tmp / "linked"
        git(main, "init", "-q")
        git(main, "config", "user.email", "t@example.invalid")
        git(main, "config", "user.name", "t")
        self.put(main / "x.txt", "x\n")
        git(main, "add", "x.txt")
        git(main, "commit", "-q", "-m", "base")
        git(main, "worktree", "add", "-q", str(linked), "-b", "side")
        (main / ".claude").mkdir(exist_ok=True)
        os.symlink(self.tmp / "nowhere.md", main / NEW)
        self.put(linked / NEW, "## lanes\nimplement: t-own\n")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.rl.main(["lanes-for", str(linked), "--home", str(self.home)])
        self.assertEqual(0, code, err.getvalue())
        self.assertEqual(row("implement", "t-own", "project"), out.getvalue().splitlines()[0])
        (linked / NEW).unlink()  # no file in the linked worktree: the main worktree's broken one stops it
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err := io.StringIO()):
            code = self.rl.main(["lanes-for", str(linked), "--home", str(self.home)])
        self.assertEqual(3, code)
        self.assertIn(f"rules file unreadable: {main / NEW}", err.getvalue())

    def test_G_the_older_file_name_notice_names_the_heading_line(self):
        self.project("# rules\n\n## lanes\nimplement: t-own\n", name=LEGACY)
        self.assertEqual(f"lanes-for: `## lanes` on line 3 of {self.repo / LEGACY} is not read from the older file "
                         f"name; rename it to devenv.local.md", self.stops())

    def test_3_the_older_file_name_and_a_file_that_cannot_be_read_stop(self):
        self.project("## lanes\nimplement: t-own\n", name=LEGACY)
        self.assertIn("older file name", self.stops())
        (self.repo / LEGACY).unlink()
        self.project(b"## lanes\nimplement: \xff\n")
        self.assertIn("unreadable", self.stops())
        (self.repo / NEW).unlink()
        (self.repo / NEW).mkdir()
        self.assertIn("unreadable", self.stops())

    def test_3_a_wrong_default_table_stops_and_names_it(self):
        where = f"default table {self.home / '.claude' / self.rl.LANE_TABLE}"
        cases = ((TABLE + "implement: t-rev\n", "line 10", "given twice"),
                 (TABLE.replace("plan: t-plan\n", ""), None, "plan"),
                 (TABLE.replace("goal-review: t-goal", "goal-review: t-none"), "line 7", "no definition"),
                 (TABLE + "second-judgment: t-rev\n", "line 10", "## second-judgment"),
                 (TABLE + "oops\n", "line 10", "not a `<role>[@<grade>]: <type>` line"))
        for text, n, why in cases:
            with self.subTest(why=why):
                self.table(text)
                reason = self.stops("--grade", "2")
                self.assertIn(where, reason)
                self.assertIn(why, reason)
                if n:
                    self.assertIn(n, reason)
        (self.home / ".claude" / self.rl.LANE_TABLE).unlink()
        (self.home / ".claude" / self.rl.LANE_TABLE).mkdir()
        self.assertIn("unreadable", self.stops())

    def test_3_a_type_of_the_table_the_project_does_not_override_must_be_defined(self):
        (self.home / ".claude" / "agents" / "t-plan-up.md").unlink()
        reason = self.stops("--grade", "3")
        self.assertIn("line 9", reason)
        self.assertIn("t-plan-up", reason)
        self.project("## lanes\nplan@4: t-own\n")  # overridden: the table's value is not used, so it is not judged
        self.assertEqual(row("plan@4", "t-own", "project"), self.ok("--grade", "4")[0][3])

    def test_4_the_second_judgment_key_is_refused(self):
        for text in ("second-judgment: t-rev", "second-judgment@4: t-rev"):
            with self.subTest(text=text):
                self.project(f"## second-judgment\nlane: judge-med\n## lanes\n{text}\n")
                reason = self.stops()
                self.assertIn("line 4", reason)
                self.assertIn("## second-judgment", reason)
        # the second-judgment section itself reads as before
        self.assertEqual(("judge-med", "project", [], None),
                         self.rl.second_judgment(None, self.repo / NEW))

    def test_a_grade_outside_1_to_4_is_a_usage_error(self):
        for args in (("--grade", "5"), ("--grade", "④"), ("--grade",), ("--bad",)):
            with self.subTest(args=args):
                code, out, _ = self.lanes_for(*args)
                self.assertEqual((2, ""), (code, out))


class TableSourceTests(Case):
    def bundle_types(self):
        text = self.rl.LANE_SOURCE.read_text(encoding="utf-8")
        found = {}
        for ln in text.splitlines():
            if ln.strip() and not ln.strip().startswith("#"):
                key, _, kind = ln.partition(":")
                found[key.strip()] = kind.strip()
        return found

    def test_8_the_placed_table_is_read_first_and_the_source_without_it(self):
        self.assertEqual(row("implement", "t-impl"), self.ok()[0][0])  # the placed made-up table
        (self.home / ".claude" / self.rl.LANE_TABLE).unlink()
        reason = self.stops()  # the bundle's table names types this home does not define
        self.assertIn(f"default table {self.rl.LANE_SOURCE}", reason)
        found = self.bundle_types()
        for kind in set(found.values()):
            self.define(kind, "opus", "high")
        lines, _ = self.ok("--grade", "4")
        want = [f"{key}: {found[key]} · opus · high · default"
                for key in (k if k in found else k.split("@")[0]
                            for k in ("implement@4", "review@4", "goal-review@4", "plan@4"))]
        self.assertEqual(want, lines)

    def test_the_bundle_table_names_bundle_definitions_that_pin_both_and_the_routing_rule_names_them(self):
        found = self.bundle_types()
        self.assertEqual(set(self.rl.LANE_ROLES), {k.split("@")[0] for k in found})
        self.assertTrue(set(self.rl.LANE_ROLES) <= set(found), "a plain key for every role")
        rule = (ROOT / "baseline" / "files" / "rules" / "subagent-model-routing.md").read_text(encoding="utf-8")
        for key, kind in found.items():
            with self.subTest(key=key):
                self.assertRegex(key, self.rl.LANE_KEY)
                definition = ROOT / "baseline" / "files" / "agents" / f"{kind}.md"
                self.assertTrue(definition.is_file(), kind)
                head = definition.read_text(encoding="utf-8").split("\n---\n", 1)[0]
                self.assertRegex(head, r"\nmodel: \S+")
                self.assertRegex(head, r"\neffort: \S+")
                self.assertIn(f"`{kind}`", rule)
        self.assertIn(self.rl.LANE_TABLE, rule)

    def test_the_manifest_places_the_table_where_the_engine_reads_it(self):
        listed = (ROOT / "baseline" / "manifest").read_text(encoding="utf-8").splitlines()
        source = self.rl.LANE_SOURCE.relative_to(ROOT / "baseline").as_posix()
        self.assertIn(f"{source} -> {self.rl.LANE_TABLE} [delegation]", listed)
        self.assertFalse(self.rl.LANE_TABLE.endswith(".md"), "never read as a rules file or an agent definition")

    def test_9_the_entry_script_runs_the_same_command(self):
        self.project("## lanes\nreview@2: t-own\n")
        record = self.home / ".claude" / "plugins" / "installed_plugins.json"
        self.put(record, json.dumps({"version": 2, "plugins": {"devenv@devenv": [
            {"scope": "user", "installPath": str(ROOT), "version": "x"}]}}))
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        for args in ((), ("--grade", "2"), ("--grade", "4")):
            with self.subTest(args=args):
                via = subprocess.run([sys.executable, str(ENTRY), "lanes-for", str(self.repo), *args, "--home",
                                      str(self.home)], capture_output=True, text=True, encoding="utf-8", env=env,
                                     timeout=60)
                code, out, err = self.lanes_for(*args)
                self.assertEqual((0, out, err), (via.returncode, via.stdout, via.stderr))
        self.project("## lanes\nreview@2: t-none\n")
        via = subprocess.run([sys.executable, str(ENTRY), "lanes-for", str(self.repo), "--home", str(self.home)],
                             capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
        self.assertEqual((3, "", self.stops() + "\n"), (via.returncode, via.stdout, via.stderr))


class PlanTests(Case):
    """`dispatch plan` fills the role line with the implementation lane of the grade, or keeps the placeholder and
    says why."""

    def setUp(self):
        super().setUp()
        top = self.repo
        (top / "scripts").mkdir()
        git(top, "init", "-q")
        git(top, "config", "user.email", "t@example.invalid")
        git(top, "config", "user.name", "t")
        self.put(top / ".gitignore", "/.improve/\n/.claude/devenv.local.md\n")
        self.layer()
        self.put(top / "scripts" / "x.py", "# base\n")
        git(top, "add", ".")
        git(top, "commit", "-q", "-m", "base")
        self.area = top / ".improve" / "engine"
        self.put(self.area / "_registry.md", "# registry\n\n| report | status | summary |\n|---|---|---|\n")
        git(top, "worktree", "add", "-q", str(self.tmp / "wt"), "-b", "fix/demo")

    def layer(self, extra=""):
        self.project("## paths\nrecords_root: .improve\n" + extra)

    def run_dispatch(self, *args):
        return subprocess.run([sys.executable, str(DISPATCH), *args, "--home", str(self.home)], capture_output=True,
                              text=True, encoding="utf-8", cwd=str(self.repo), timeout=120)

    def plan(self, name, paths, *extra):
        return self.run_dispatch("plan", str(self.area), name, "--tree", "../wt", "--paths", paths, *extra)

    @staticmethod
    def lanes(proc):
        return [ln for ln in proc.stdout.splitlines() if ln.startswith("lanes: ")]

    def test_5_grades_3_and_4_fill_different_implementation_types(self):
        proc = self.plan("three", "scripts/x.py,scripts/y.py")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        text = (self.area / "three-order.md").read_text(encoding="utf-8")
        self.assertIn("역할: t-impl · sonnet · high\n", text)
        self.assertNotIn("<<role-", text)
        self.assertEqual(["lanes: " + row("implement", "t-impl"), "lanes: " + row("review@3", "t-rev-deep"),
                          "lanes: " + row("goal-review", "t-goal"), "lanes: " + row("plan", "t-plan")],
                         self.lanes(proc))
        out = proc.stdout.splitlines()
        self.assertLess(max(out.index(ln) for ln in self.lanes(proc)), out.index(
            "plan: PASS three (.improve/engine/three-order.md written)"))
        self.assertGreater(min(out.index(ln) for ln in self.lanes(proc)),
                           max(i for i, ln in enumerate(out) if ln.startswith("procedure: ")))
        self.layer("## grade-gates\ngate: scripts/x.py\n")
        proc = self.plan("four", "scripts/x.py")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("역할: t-impl-up · opus · high\n", (self.area / "four-order.md").read_text(encoding="utf-8"))
        self.assertIn("lanes: " + row("implement@4", "t-impl-up"), self.lanes(proc))
        # the project layer's key for that grade fills it
        self.layer("## grade-gates\ngate: scripts/x.py\n## lanes\nimplement@4: t-own\n")
        proc = self.plan("own", "scripts/x.py", "--dry-run")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("역할: t-own · opus · medium\n", proc.stdout)

    def test_6_a_read_that_stops_keeps_the_placeholder_and_says_why(self):
        self.layer("## lanes\nimplement: t-none\n")
        proc = self.plan("held", "scripts/x.py")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(HOLDER, (self.area / "held-order.md").read_text(encoding="utf-8"))
        reasons = self.lanes(proc)
        self.assertEqual(1, len(reasons), proc.stdout)
        self.assertIn("line 4", reasons[0])
        self.assertIn("t-none", reasons[0])
        (self.home / ".claude" / self.rl.LANE_TABLE).unlink()
        self.layer()
        proc = self.plan("nodefs", "scripts/x.py", "--dry-run")  # the bundle's types are not defined in this home
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(HOLDER, proc.stdout)
        self.assertEqual(1, len(self.lanes(proc)), proc.stdout)
        self.assertIn("default table", self.lanes(proc)[0])

    def test_7_the_filled_template_passes_the_order_check_once_the_rest_is_filled(self):
        verdict = self.area / "filled-goal-verdict.md"
        self.put(verdict, "# goal\nH 0 · M 0 · L 0\n")
        self.put(self.area.parent / "state" / "review-rounds.tsv", "\t".join((  # its round ledger row
            "filled-goal", "1", "0", "0", "0", hashlib.sha256(verdict.read_bytes()).hexdigest(),
            "2026-01-01T00:00:00Z", "review-archive/filled-goal-r1.md")) + "\n")
        proc = self.plan("filled", "scripts/x.py,scripts/y.py")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        path = self.area / "filled-order.md"
        text = path.read_text(encoding="utf-8")
        for holder, value in (("<<title>>", "t"), ("<<goal>>", "g"), ("<<clause>>", "1"), ("<<context>>", "c"),
                              ("<<decisions>>", "d"), ("<<test-command>>", "x.py")):
            text = text.replace(holder, value)
        self.assertNotIn("<<", text)
        path.write_text(text, encoding="utf-8")
        checked = self.run_dispatch("order", "--dry-run", str(path))
        self.assertEqual(0, checked.returncode, checked.stdout + checked.stderr)


if __name__ == "__main__":
    unittest.main()
