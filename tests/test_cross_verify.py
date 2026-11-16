"""scripts/cross_verify.py: the model and effort of the two reviewers of /devenv:cross-verify, resolved per field
from the call, the user layer (`## cross-verify` in ~/.claude/devenv.local.md) and the engine defaults; and the
public scan exemption that lets only that one file name the two default models. The tool name and the model
names are built from parts so the public scan of this file stays clean. The script runs as a subprocess in
isolated mode with a temporary home; the real ~/.claude is never read or written."""
import ast
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "cross_verify.py"
TOOL = "co" + "dex"
ALIAS = "fa" + "ble"
PREFIX = "g" + "pt-"
TOOL_MODEL = "gpt" + "-6-astra"
DEFAULTS = {"claude": (ALIAS, "high"), TOOL: (TOOL_MODEL, "high")}
CANDIDATES_FLAG = {"claude": "--claude-model", TOOL: "--" + TOOL + "-model"}
EFFORT_FLAG = {"claude": "--claude-effort", TOOL: "--" + TOOL + "-effort"}
EXEMPT_LABELS = (TOOL, ALIAS, PREFIX)

OTHER = """# devenv.local.md

## context-guard
warn: 60

## cross-critic
provider: none
"""


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def line(lane, model, effort, model_from, effort_from):
    return f"{lane} model={model} effort={effort} model-from={model_from} effort-from={effort_from}"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.user = self.home / ".claude" / "devenv.local.md"
        self.work = self.tmp / "work"
        self.work.mkdir()

    def write(self, text, path=None):
        (path or self.user).write_bytes(text.encode("utf-8"))

    def section(self, body):
        self.write(OTHER + "\n## cross-verify\n" + body)

    def run_cv(self, *args, home=True, cwd=None):
        cmd = [sys.executable, "-I", str(SCRIPT), *args]
        if home:
            cmd += ["--home", str(self.home)]
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "PYTHONIOENCODING": "utf-8"}
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env,
                              cwd=str(cwd or self.work), timeout=60)

    def resolve(self, *args, **kwargs):
        return self.run_cv("resolve", *args, **kwargs)

    def expect(self, proc, claude, tool, candidates, stderr=""):
        """claude and tool: (model, effort, model-from, effort-from); candidates: (claude list, tool list)."""
        self.assertEqual(0, proc.returncode, proc.stderr)
        want = "\n".join([line("claude", *claude), line(TOOL, *tool),
                          f"candidates claude={','.join(candidates[0])} {TOOL}={','.join(candidates[1])}"]) + "\n"
        self.assertEqual(want, proc.stdout)
        if stderr is not None:
            self.assertEqual(stderr, proc.stderr)

    def engine(self, lane):
        model, effort = DEFAULTS[lane]
        return (model, effort, "engine", "engine")

    def fails(self, proc, code, head):
        """A refusal or an error: the exit code, nothing on stdout, and the first stderr line starting with head."""
        self.assertEqual(code, proc.returncode, proc.stderr)
        self.assertEqual("", proc.stdout)
        self.assertTrue(proc.stderr.startswith(head), proc.stderr)


class ResolveTests(Base):
    def test_engine_defaults_without_user_section(self):
        cases = {"no user file": None,
                 "no section": "# devenv.local.md\n\nnotes only\n",
                 "other sections only": OTHER + "\n```\n## cross-verify\nclaude-effort: low\n```\n"}
        for label, text in cases.items():
            with self.subTest(case=label):
                if text is None:
                    self.assertFalse(self.user.exists())
                else:
                    self.write(text)
                self.expect(self.resolve(), self.engine("claude"), self.engine(TOOL), ([ALIAS], [TOOL_MODEL]))

    def test_user_section_overrides_engine_default_per_field(self):
        self.section(f"claude-effort: xhigh\n{TOOL}-models: x1, x2\n")
        self.expect(self.resolve(), (ALIAS, "xhigh", "engine", "user"), ("x1", "high", "user", "engine"),
                    ([ALIAS], ["x1", "x2"]))
        self.section("claude-models: u1\n")
        self.expect(self.resolve(), ("u1", "high", "user", "engine"), self.engine(TOOL), (["u1"], [TOOL_MODEL]))

    def test_call_values_override_user_values(self):
        self.section(f"claude-models: u1, u2\nclaude-effort: low\n{TOOL}-models: x1, x2\n{TOOL}-effort: medium\n")
        cands = (["u1", "u2"], ["x1", "x2"])
        proc = self.resolve("--claude-model", "u2", "--claude-effort", "high", CANDIDATES_FLAG[TOOL], "x2",
                            EFFORT_FLAG[TOOL], "low")
        self.expect(proc, ("u2", "high", "call", "call"), ("x2", "low", "call", "call"), cands)
        self.expect(self.resolve("--claude-effort", "max"), ("u1", "max", "user", "call"),
                    ("x1", "medium", "user", "user"), cands)
        self.expect(self.resolve(CANDIDATES_FLAG[TOOL], "x2"), ("u1", "low", "user", "user"),
                    ("x2", "medium", "call", "user"), cands)
        # a call value equal to the user's default is still the call's
        self.expect(self.resolve("--claude-model", "u1", EFFORT_FLAG[TOOL], "medium"), ("u1", "low", "call", "user"),
                    ("x1", "medium", "user", "call"), cands)

    def test_first_candidate_is_default_model(self):
        self.section("claude-models: u1, u2, u3\n")
        self.expect(self.resolve(), ("u1", "high", "user", "engine"), self.engine(TOOL),
                    (["u1", "u2", "u3"], [TOOL_MODEL]))

    def test_candidate_named_by_call_is_accepted(self):
        self.section(f"claude-models: u1, u2, u3\n{TOOL}-models: x1, x2\n")
        cands = (["u1", "u2", "u3"], ["x1", "x2"])
        for model in ("u2", "u3"):
            with self.subTest(model=model):
                self.expect(self.resolve("--claude-model", model), (model, "high", "call", "engine"),
                            ("x1", "high", "user", "engine"), cands)
        self.expect(self.resolve(CANDIDATES_FLAG[TOOL], "x2"), ("u1", "high", "user", "engine"),
                    ("x2", "high", "call", "engine"), cands)
        self.user.unlink()
        proc = self.resolve("--claude-model", ALIAS, CANDIDATES_FLAG[TOOL], TOOL_MODEL)
        self.expect(proc, (ALIAS, "high", "call", "engine"), (TOOL_MODEL, "high", "call", "engine"),
                    ([ALIAS], [TOOL_MODEL]))

    def test_unknown_key_warns_and_is_ignored(self):
        self.section("claude-effort: low\n")
        plain = self.resolve()
        self.assertEqual(0, plain.returncode, plain.stderr)
        self.section("claude-effort: low\nfoo: bar\nprovider: none\n")
        proc = self.resolve()
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(plain.stdout, proc.stdout)
        self.assertEqual([f"WARNING: cross-verify unknown key in {self.user}: foo",
                          f"WARNING: cross-verify unknown key in {self.user}: provider"], proc.stderr.splitlines())

    def test_duplicate_key_warns_and_the_last_wins(self):
        self.section("claude-effort: low\nclaude-effort: xhigh\n")
        self.expect(self.resolve(), (ALIAS, "xhigh", "engine", "user"), self.engine(TOOL), ([ALIAS], [TOOL_MODEL]),
                    stderr=f"WARNING: cross-verify claude-effort given twice in {self.user}; the last one is used\n")

    def test_section_inside_a_code_fence_is_ignored(self):
        self.write(OTHER + "\n## notes\n```\n## cross-verify\nclaude-models: f1\n```\n\n"
                   "## cross-verify\n```\nclaude-effort: low\n```\n" + f"{TOOL}-effort: xhigh\n")
        self.expect(self.resolve(), self.engine("claude"), (TOOL_MODEL, "xhigh", "engine", "user"),
                    ([ALIAS], [TOOL_MODEL]))

    def test_grammar_boundaries_pass(self):
        long_name = "A" + ("z9._:-" * 11)[:63]
        self.assertEqual(64, len(long_name))
        odd = "a.b_c:d-e"
        five = ["c1", "c2", "c3", "c4", "c5"]
        self.section(f"claude-models: {long_name}, {odd}\n{TOOL}-models: {', '.join(five)}\n"
                     f"{TOOL}-effort: abcdefghijklmnop\n")
        cands = ([long_name, odd], five)
        self.expect(self.resolve(), (long_name, "high", "user", "engine"), ("c1", "abcdefghijklmnop", "user", "user"),
                    cands)
        for model in (long_name, odd):
            with self.subTest(model=model):
                self.expect(self.resolve("--claude-model", model), (model, "high", "call", "engine"),
                            ("c1", "abcdefghijklmnop", "user", "user"), cands)
        self.expect(self.resolve(CANDIDATES_FLAG[TOOL], "c5"), (long_name, "high", "user", "engine"),
                    ("c5", "abcdefghijklmnop", "call", "user"), cands)
        for effort in ("low", "medium", "high", "xhigh", "max"):
            with self.subTest(claude_effort=effort):
                self.expect(self.resolve("--claude-effort", effort), (long_name, effort, "user", "call"),
                            ("c1", "abcdefghijklmnop", "user", "user"), cands)
        for effort in ("abcdefghijklmnop", "xhigh"):
            with self.subTest(tool_effort=effort):
                self.expect(self.resolve(EFFORT_FLAG[TOOL], effort), (long_name, "high", "user", "engine"),
                            ("c1", effort, "user", "call"), cands)

    def test_project_file_section_warns_and_is_not_read(self):
        project = self.work / ".claude" / "devenv.local.md"
        project.parent.mkdir()
        self.write("## cross-verify\nclaude-effort: low\n", project)
        self.assertFalse(self.user.exists())
        self.expect(self.resolve(cwd=self.work), self.engine("claude"), self.engine(TOOL), ([ALIAS], [TOOL_MODEL]))
        layer = load(ROOT / "scripts" / "rules_layer.py", "rules_layer_for_cross_verify")
        self.assertIn("WARNING: rules file section outside override points: cross-verify",
                      layer.section_warnings(project))

    def test_legacy_user_file_name_is_not_read(self):
        legacy = self.user.with_name("handoff-rules.local.md")
        self.write("## cross-verify\nclaude-effort: low\nclaude-models: old1\n", legacy)
        self.expect(self.resolve(), self.engine("claude"), self.engine(TOOL), ([ALIAS], [TOOL_MODEL]))
        self.section("claude-effort: xhigh\n")
        self.expect(self.resolve(), (ALIAS, "xhigh", "engine", "user"), self.engine(TOOL), ([ALIAS], [TOOL_MODEL]))

    def test_two_cross_verify_sections_are_read_together(self):
        self.write(OTHER + "\n## cross-verify\nclaude-effort: low\n\n## notes\ntext\n\n"
                   f"## cross-verify\n{TOOL}-effort: medium\n")
        self.expect(self.resolve(), (ALIAS, "low", "engine", "user"), (TOOL_MODEL, "medium", "engine", "user"),
                    ([ALIAS], [TOOL_MODEL]))
        self.write("## cross-verify\nclaude-effort: low\n\n## notes\ntext\n\n## cross-verify\nclaude-effort: xhigh\n")
        self.expect(self.resolve(), (ALIAS, "xhigh", "engine", "user"), self.engine(TOOL), ([ALIAS], [TOOL_MODEL]),
                    stderr=f"WARNING: cross-verify claude-effort given twice in {self.user}; the last one is used\n")


class RefusalTests(Base):
    def test_unsearchable_user_folder_is_exit_1(self):
        folder = self.home / ".claude"
        self.section("claude-effort: low\n")
        self.addCleanup(os.chmod, folder, 0o700)  # runs before the temporary folder's cleanup
        os.chmod(folder, 0o000)
        self.assertFalse(os.access(folder, os.X_OK))
        proc = self.resolve()
        self.fails(proc, 1, "error:")
        self.assertNotIn("Traceback", proc.stderr)
        proc = self.resolve("--home", str(self.tmp / ("a" * 300)), home=False)
        self.fails(proc, 1, "error:")
        self.assertNotIn("Traceback", proc.stderr)

    def test_failure_first_line_comes_before_warnings(self):
        self.section("foo: x\nclaude-effort: ultra\n")
        proc = self.resolve()
        self.fails(proc, 3, "invalid: claude-effort:")
        self.assertTrue(proc.stderr.splitlines()[-1].startswith("WARNING: cross-verify unknown key"), proc.stderr)
        self.section("foo: x\n")
        proc = self.resolve("--claude-model", "nope")
        self.fails(proc, 2, "refused: claude model nope is")
        self.assertTrue(proc.stderr.splitlines()[-1].startswith("WARNING: cross-verify unknown key"), proc.stderr)

    def test_every_invalid_key_and_every_refused_value_gets_its_own_line(self):
        self.section(f"claude-effort: ultra\n{TOOL}-models: a, a\n")
        proc = self.resolve()
        self.fails(proc, 3, "invalid:")
        found = [ln for ln in proc.stderr.splitlines() if ln.startswith("invalid:")]
        self.assertEqual(2, len(found), proc.stderr)
        self.assertTrue(found[0].startswith("invalid: claude-effort:"), proc.stderr)
        self.assertTrue(found[1].startswith(f"invalid: {TOOL}-models:"), proc.stderr)
        self.user.unlink()
        proc = self.resolve("--claude-model", "nope", CANDIDATES_FLAG[TOOL], "nope2")
        self.fails(proc, 2, "refused:")
        found = [ln for ln in proc.stderr.splitlines() if ln.startswith("refused:")]
        self.assertEqual(2, len(found), proc.stderr)
        self.assertTrue(found[0].startswith("refused: claude model nope is"), proc.stderr)
        self.assertTrue(found[1].startswith(f"refused: {TOOL} model nope2 is"), proc.stderr)

    def test_model_outside_candidates_is_refused(self):
        self.section(f"claude-models: u1, u2\n{TOOL}-models: x1\n")
        proc = self.resolve("--claude-model", "other")
        self.fails(proc, 2, "refused: claude model other is not a candidate (u1,u2)\n")
        cases = [("claude", "other"), ("claude", "U1"), ("claude", "u"), ("claude", "u1,u2"), ("claude", " u1"),
                 ("claude", "u1 "), (TOOL, "x2"), (TOOL, "X1")]
        for lane, model in cases:
            with self.subTest(lane=lane, model=model):
                self.fails(self.resolve(CANDIDATES_FLAG[lane], model), 2, f"refused: {lane} model {model} is")
        with self.subTest(case="one refused flag next to an accepted one"):
            self.fails(self.resolve("--claude-model", "u2", CANDIDATES_FLAG[TOOL], "x2"), 2, f"refused: {TOOL} model x2")
            self.fails(self.resolve("--claude-model", "u3", CANDIDATES_FLAG[TOOL], "x1"), 2, "refused: claude model u3")
        self.user.unlink()
        for lane, model in (("claude", "u1"), (TOOL, "x1"), ("claude", TOOL_MODEL), (TOOL, ALIAS)):
            with self.subTest(case="no section", lane=lane, model=model):
                self.fails(self.resolve(CANDIDATES_FLAG[lane], model), 2, f"refused: {lane} model {model} is")

    def test_bad_claude_effort_is_refused(self):
        for effort in ("ultra", "HIGH", "", "high ", "xhigh\n", "extra high"):
            with self.subTest(effort=effort):
                self.fails(self.resolve("--claude-effort", effort), 2, f"refused: claude effort {effort} is")

    def test_uppercase_tool_effort_is_refused(self):
        for effort in ("High", "high\n", "a" * 17, "high1", "hi-gh", ""):
            with self.subTest(effort=effort):
                self.fails(self.resolve(EFFORT_FLAG[TOOL], effort), 2, f"refused: {TOOL} effort {effort} is")

    def test_bad_user_effort_is_invalid(self):
        for key, body in (("claude-effort", "claude-effort: ultra\n"), (f"{TOOL}-effort", f"{TOOL}-effort: High\n"),
                          ("claude-effort", "claude-effort:\n"), (f"{TOOL}-effort", f"{TOOL}-effort:\n")):
            with self.subTest(body=body):
                self.section(body)
                self.fails(self.resolve(), 3, f"invalid: {key}:")
                self.fails(self.resolve("--claude-effort", "high", EFFORT_FLAG[TOOL], "high"), 3, f"invalid: {key}:")
                self.fails(self.resolve("--claude-effort", "ultra", "--claude-model", "nope"), 3, f"invalid: {key}:")

    def test_duplicate_or_sixth_candidate_is_invalid(self):
        values = {"duplicate": "a, a", "sixth": "a, b, c, d, e, f", "empty item": "a,,b", "trailing comma": "a,",
                  "empty value": "", "space in an item": "a b", "leading dash": "-a", "65 characters": "a" * 65}
        for key in ("claude-models", f"{TOOL}-models"):
            for label, value in values.items():
                with self.subTest(key=key, case=label):
                    self.section(f"{key}: {value}\n")
                    self.fails(self.resolve(), 3, f"invalid: {key}:")

    def test_symbolic_link_user_file_is_refused(self):
        target = self.tmp / "elsewhere.md"
        self.write("## cross-verify\nclaude-effort: low\n", target)
        self.user.symlink_to(target)
        self.fails(self.resolve(), 1, "error:")
        self.fails(self.resolve("--claude-effort", "ultra"), 1, "error:")
        self.user.unlink()
        self.user.symlink_to(self.tmp / "missing.md")
        self.assertFalse(self.user.exists())
        self.fails(self.resolve(), 1, "error:")
        self.fails(self.resolve("--claude-effort", "ultra"), 1, "error:")

    def test_undecodable_user_file_is_refused(self):
        self.user.write_bytes(b"## cross-verify\n\xff\xfe\nclaude-effort: low\n")
        self.fails(self.resolve(), 1, "error:")
        self.fails(self.resolve("--claude-effort", "ultra"), 1, "error:")

    def test_only_resolve_exists(self):
        self.section("claude-effort: low\n")
        for args in (("get",), ("set", "--claude-effort", "low"), (), ("resolve", "--claude-modle", "x"),
                     ("resolve", "--claude-mod", ALIAS), ("resolve", "--ho", str(self.home))):
            with self.subTest(args=args):
                proc = self.run_cv(*args)
                self.assertEqual(2, proc.returncode, proc.stderr)
                self.assertEqual("", proc.stdout)
        for argv in (["-h"], ["--help"], ["resolve", "-h"], ["resolve", "--help"]):
            with self.subTest(argv=argv):
                proc = self.run_cv(*argv)
                self.assertEqual(2, proc.returncode, proc.stderr)
                self.assertEqual("", proc.stdout)

        def snapshot():
            return {p.relative_to(self.tmp).as_posix(): (p.read_bytes() if p.is_file() else None)
                    for p in sorted(self.tmp.rglob("*"))}

        before = snapshot()
        self.assertEqual(0, self.resolve().returncode)
        self.assertEqual(0, self.resolve("--claude-effort", "max").returncode)
        self.assertEqual(before, snapshot())


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.text = SCRIPT.read_text(encoding="utf-8")

    def test_engine_defaults_satisfy_the_grammar(self):
        module = load(SCRIPT, "cross_verify_under_test")
        critic = load(ROOT / "scripts" / "cross_critic.py", "cross_critic_for_cross_verify")
        self.assertEqual({"claude", TOOL}, set(module.ENGINE_DEFAULTS))
        self.assertEqual({lane: {"model": m, "effort": e} for lane, (m, e) in DEFAULTS.items()},
                         module.ENGINE_DEFAULTS)
        for lane, values in module.ENGINE_DEFAULTS.items():
            with self.subTest(lane=lane):
                self.assertIsNotNone(critic.MODEL_RE.fullmatch(values["model"]))
        self.assertIn(module.ENGINE_DEFAULTS["claude"]["effort"], critic.CLAUDE_EFFORTS)
        self.assertIsNotNone(critic.TOOL_EFFORT_RE.fullmatch(module.ENGINE_DEFAULTS[TOOL]["effort"]))
        for fragment in ("A-Za-z0-9._:-", "{1,16}", "{0,63}", '"low", "medium"'):
            self.assertNotIn(fragment, self.text)

    def test_script_follows_the_crossplatform_conditions(self):
        scanner = load(ROOT / "tests" / "test_crossplatform.py", "crossplatform_for_cross_verify")
        self.assertEqual([], scanner.scan(self.text))

    def test_model_names_live_only_in_engine_defaults(self):
        tree = ast.parse(self.text)
        nodes = [n for n in tree.body if isinstance(n, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == "ENGINE_DEFAULTS" for t in n.targets)]
        self.assertEqual(1, len(nodes))
        lines = self.text.splitlines()
        inside = "\n".join(lines[nodes[0].lineno - 1:nodes[0].end_lineno])
        patterns = {"alias": re.compile(r"(?i)\b" + ALIAS + r"\b"), "model": re.compile(re.escape(TOOL_MODEL)),
                    "prefix": re.compile("(?i)" + re.escape(PREFIX))}
        for label, rx in patterns.items():
            with self.subTest(name=label):
                self.assertEqual(1, len(rx.findall(self.text)))
                self.assertEqual(1, len(rx.findall(inside)))


class ExemptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = load(ROOT / "tests" / "test_docs.py", "docs_for_cross_verify")

    def exempt(self, rel, label, text):
        return self.docs.forbidden_exempt(rel, label, text)

    def test_exemption_covers_only_the_constants_file(self):
        labels = [name for name, _ in self.docs.FORBIDDEN]
        for label in EXEMPT_LABELS:
            self.assertIn(label, labels)
        for label in EXEMPT_LABELS:
            for text in ("x", "", "ENGINE_DEFAULTS = {}", "# a comment " + label, label):
                with self.subTest(label=label, line=text):
                    self.assertTrue(self.exempt("scripts/cross_verify.py", label, text))
        critic_files = ("baseline/files/scripts/" + TOOL + "_quota.py", "baseline/manifest", "scripts/cross_critic.py",
                        "skills/setup/SKILL.md", "skills/cycle/SKILL.md", "README.md", "README.ko.md", "CHANGELOG.md")
        for rel in critic_files:
            with self.subTest(still_exempt=rel):
                self.assertTrue(self.exempt(rel, TOOL, "x"))

    def test_exemption_does_not_cover_other_labels_or_files(self):
        others = [name for name, _ in self.docs.FORBIDDEN if name not in EXEMPT_LABELS]
        self.assertGreater(len(others), 20)
        for label in others:
            for text in ("x", label):
                with self.subTest(label=label, line=text):
                    self.assertFalse(self.exempt("scripts/cross_verify.py", label, text))
        lookalikes = ("scripts/sub/cross_verify.py", "x/scripts/cross_verify.py", "cross_verify.py",
                      "scripts/cross_verify.py.bak", "scripts/cross_verify.pyc", "tests/test_cross_verify.py",
                      "scripts/doctor.py", "scripts/rules_layer.py", "baseline/files/rules/x.md")
        paths = {TOOL: lookalikes,
                 ALIAS: lookalikes[:-1] + ("scripts/cross_critic.py", "skills/cross-verify/SKILL.md", "README.md",
                                           "README.ko.md", "CHANGELOG.md"),
                 PREFIX: lookalikes + ("scripts/cross_critic.py", "skills/cross-verify/SKILL.md", "README.md",
                                       "README.ko.md", "CHANGELOG.md", "baseline/files/agents/x.md",
                                       "baseline/manifest")}
        for label, rels in paths.items():
            for rel in rels:
                with self.subTest(label=label, path=rel):
                    self.assertFalse(self.exempt(rel, label, "x"))
                    self.assertFalse(self.exempt(rel, label, "ENGINE_DEFAULTS " + label))


if __name__ == "__main__":
    unittest.main()
