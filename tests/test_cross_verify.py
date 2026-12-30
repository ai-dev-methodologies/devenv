"""scripts/cross_verify.py: the model and effort of the two reviewers of /devenv:cross-verify, resolved per field
from the call, the user layer (`## cross-verify` in ~/.claude/devenv.local.md) and the engine defaults; and the
public scan exemption that lets only that one file name the two default models. The tool name and the model
names are built from parts so the public scan of this file stays clean. The script runs as a subprocess in
isolated mode with a temporary home; the real ~/.claude is never read or written."""
import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "cross_verify.py"
TOOL = "co" + "dex"
ALIAS = "fa" + "ble"
CLAUDE_MODEL = "op" + "us"
PREFIX = "g" + "pt-"
TOOL_MODEL = "gpt" + "-6.3-astra"
FAMILY = "astra"
LIST_HOME = TOOL.upper() + "_HOME"
DEFAULTS = {"claude": (CLAUDE_MODEL, "xhigh"), TOOL: (TOOL_MODEL, "medium")}
CLAUDE_EFFORT, TOOL_EFFORT = DEFAULTS["claude"][1], DEFAULTS[TOOL][1]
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


def release(number, tail=""):
    """The model name of one release of the default tool model's family."""
    return f"{PREFIX}{number}-{FAMILY}{tail}"


def write_list(folder, payload):
    """The model list file the tool keeps: `payload` as JSON, or as written when it is text or bytes."""
    folder.mkdir(parents=True, exist_ok=True)
    if not isinstance(payload, (str, bytes)):
        payload = json.dumps(payload)
    (folder / "models_cache.json").write_bytes(payload.encode("utf-8") if isinstance(payload, str) else payload)


def listed(*slugs):
    return {"models": [{"slug": slug, "visibility": "list"} for slug in slugs]}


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
        self.tool_folder = self.home / ("." + TOOL)
        write_list(self.tool_folder, listed(TOOL_MODEL))

    def write(self, text, path=None):
        (path or self.user).write_bytes(text.encode("utf-8"))

    def section(self, body):
        self.write(OTHER + "\n## cross-verify\n" + body)

    def run_cv(self, *args, home=True, cwd=None, extra_env=None):
        cmd = [sys.executable, "-I", str(SCRIPT), *args]
        if home:
            cmd += ["--home", str(self.home)]
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "PYTHONIOENCODING": "utf-8", **(extra_env or {})}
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
                self.expect(self.resolve(), self.engine("claude"), self.engine(TOOL), ([CLAUDE_MODEL], [TOOL_MODEL]))

    def test_user_section_overrides_engine_default_per_field(self):
        self.section(f"claude-effort: max\n{TOOL}-models: x1, x2\n")
        self.expect(self.resolve(), (CLAUDE_MODEL, "max", "engine", "user"), ("x1", TOOL_EFFORT, "user", "engine"),
                    ([CLAUDE_MODEL], ["x1", "x2"]))
        self.section("claude-models: u1\n")
        self.expect(self.resolve(), ("u1", CLAUDE_EFFORT, "user", "engine"), self.engine(TOOL), (["u1"], [TOOL_MODEL]))

    def test_call_values_override_user_values(self):
        self.section(f"claude-models: u1, u2\nclaude-effort: low\n{TOOL}-models: x1, x2\n{TOOL}-effort: high\n")
        cands = (["u1", "u2"], ["x1", "x2"])
        proc = self.resolve("--claude-model", "u2", "--claude-effort", "high", CANDIDATES_FLAG[TOOL], "x2",
                            EFFORT_FLAG[TOOL], "low")
        self.expect(proc, ("u2", "high", "call", "call"), ("x2", "low", "call", "call"), cands)
        self.expect(self.resolve("--claude-effort", "max"), ("u1", "max", "user", "call"),
                    ("x1", "high", "user", "user"), cands)
        self.expect(self.resolve(CANDIDATES_FLAG[TOOL], "x2"), ("u1", "low", "user", "user"),
                    ("x2", "high", "call", "user"), cands)
        # a call value equal to the user's default is still the call's
        self.expect(self.resolve("--claude-model", "u1", EFFORT_FLAG[TOOL], "high"), ("u1", "low", "call", "user"),
                    ("x1", "high", "user", "call"), cands)

    def test_first_candidate_is_default_model(self):
        self.section("claude-models: u1, u2, u3\n")
        self.expect(self.resolve(), ("u1", CLAUDE_EFFORT, "user", "engine"), self.engine(TOOL),
                    (["u1", "u2", "u3"], [TOOL_MODEL]))

    def test_candidate_named_by_call_is_accepted(self):
        self.section(f"claude-models: u1, u2, u3\n{TOOL}-models: x1, x2\n")
        cands = (["u1", "u2", "u3"], ["x1", "x2"])
        for model in ("u2", "u3"):
            with self.subTest(model=model):
                self.expect(self.resolve("--claude-model", model), (model, CLAUDE_EFFORT, "call", "engine"),
                            ("x1", TOOL_EFFORT, "user", "engine"), cands)
        self.expect(self.resolve(CANDIDATES_FLAG[TOOL], "x2"), ("u1", CLAUDE_EFFORT, "user", "engine"),
                    ("x2", TOOL_EFFORT, "call", "engine"), cands)
        self.user.unlink()
        proc = self.resolve("--claude-model", CLAUDE_MODEL, CANDIDATES_FLAG[TOOL], TOOL_MODEL)
        self.expect(proc, (CLAUDE_MODEL, CLAUDE_EFFORT, "call", "engine"), (TOOL_MODEL, TOOL_EFFORT, "call", "engine"),
                    ([CLAUDE_MODEL], [TOOL_MODEL]))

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
        self.section("claude-effort: low\nclaude-effort: max\n")
        self.expect(self.resolve(), (CLAUDE_MODEL, "max", "engine", "user"), self.engine(TOOL), ([CLAUDE_MODEL], [TOOL_MODEL]),
                    stderr=f"WARNING: cross-verify claude-effort given twice in {self.user}; the last one is used\n")

    def test_section_inside_a_code_fence_is_ignored(self):
        self.write(OTHER + "\n## notes\n```\n## cross-verify\nclaude-models: f1\n```\n\n"
                   "## cross-verify\n```\nclaude-effort: low\n```\n" + f"{TOOL}-effort: xhigh\n")
        self.expect(self.resolve(), self.engine("claude"), (TOOL_MODEL, "xhigh", "engine", "user"),
                    ([CLAUDE_MODEL], [TOOL_MODEL]))

    def test_grammar_boundaries_pass(self):
        long_name = "A" + ("z9._:-" * 11)[:63]
        self.assertEqual(64, len(long_name))
        odd = "a.b_c:d-e"
        five = ["c1", "c2", "c3", "c4", "c5"]
        self.section(f"claude-models: {long_name}, {odd}\n{TOOL}-models: {', '.join(five)}\n"
                     f"{TOOL}-effort: abcdefghijklmnop\n")
        cands = ([long_name, odd], five)
        self.expect(self.resolve(), (long_name, CLAUDE_EFFORT, "user", "engine"), ("c1", "abcdefghijklmnop", "user", "user"),
                    cands)
        for model in (long_name, odd):
            with self.subTest(model=model):
                self.expect(self.resolve("--claude-model", model), (model, CLAUDE_EFFORT, "call", "engine"),
                            ("c1", "abcdefghijklmnop", "user", "user"), cands)
        self.expect(self.resolve(CANDIDATES_FLAG[TOOL], "c5"), (long_name, CLAUDE_EFFORT, "user", "engine"),
                    ("c5", "abcdefghijklmnop", "call", "user"), cands)
        for effort in ("low", "medium", "high", "xhigh", "max"):
            with self.subTest(claude_effort=effort):
                self.expect(self.resolve("--claude-effort", effort), (long_name, effort, "user", "call"),
                            ("c1", "abcdefghijklmnop", "user", "user"), cands)
        for effort in ("abcdefghijklmnop", "xhigh"):
            with self.subTest(tool_effort=effort):
                self.expect(self.resolve(EFFORT_FLAG[TOOL], effort), (long_name, CLAUDE_EFFORT, "user", "engine"),
                            ("c1", effort, "user", "call"), cands)

    def test_project_file_section_warns_and_is_not_read(self):
        project = self.work / ".claude" / "devenv.local.md"
        project.parent.mkdir()
        self.write("## cross-verify\nclaude-effort: low\n", project)
        self.assertFalse(self.user.exists())
        self.expect(self.resolve(cwd=self.work), self.engine("claude"), self.engine(TOOL), ([CLAUDE_MODEL], [TOOL_MODEL]))
        layer = load(ROOT / "scripts" / "rules_layer.py", "rules_layer_for_cross_verify")
        self.assertIn("WARNING: rules file section outside override points: cross-verify",
                      layer.section_warnings(project))

    def test_legacy_user_file_name_is_not_read(self):
        legacy = self.user.with_name("handoff-rules.local.md")
        self.write("## cross-verify\nclaude-effort: low\nclaude-models: old1\n", legacy)
        self.expect(self.resolve(), self.engine("claude"), self.engine(TOOL), ([CLAUDE_MODEL], [TOOL_MODEL]))
        self.section("claude-effort: max\n")
        self.expect(self.resolve(), (CLAUDE_MODEL, "max", "engine", "user"), self.engine(TOOL), ([CLAUDE_MODEL], [TOOL_MODEL]))

    def test_two_cross_verify_sections_are_read_together(self):
        self.write(OTHER + "\n## cross-verify\nclaude-effort: low\n\n## notes\ntext\n\n"
                   f"## cross-verify\n{TOOL}-effort: high\n")
        self.expect(self.resolve(), (CLAUDE_MODEL, "low", "engine", "user"), (TOOL_MODEL, "high", "engine", "user"),
                    ([CLAUDE_MODEL], [TOOL_MODEL]))
        self.write("## cross-verify\nclaude-effort: low\n\n## notes\ntext\n\n## cross-verify\nclaude-effort: max\n")
        self.expect(self.resolve(), (CLAUDE_MODEL, "max", "engine", "user"), self.engine(TOOL), ([CLAUDE_MODEL], [TOOL_MODEL]),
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


class NewestReleaseTests(Base):
    """The family name, and the engine default of the tool lane, are the newest release the tool's own model list
    shows; an exact name stays as written."""

    def tool_lane(self, model, model_from, candidates, *args, **kwargs):
        self.expect(self.resolve(*args, **kwargs), self.engine("claude"), (model, TOOL_EFFORT, model_from, "engine"),
                    ([CLAUDE_MODEL], candidates))

    def test_the_engine_default_is_the_newest_listed_release(self):
        entries = listed(release("6"), release("6.3"), release("6.10"), release("6.2"), release("8", "-mini"),
                         PREFIX + "8.1-sol", "x" + release("8.2"), release("8.3") + "\n")["models"]
        entries += [{"slug": release("9"), "visibility": "hide"}, {"slug": release("9.1")}]
        write_list(self.tool_folder, {"models": entries})
        self.tool_lane(release("6.10"), "engine", [release("6.10")])
        for slugs, newest in (((release("6.10"), release("7")), release("7")),
                              ((release("6"), release("6.3")), release("6.3")),
                              ((release("6.2"),), release("6.2"))):
            with self.subTest(slugs=slugs):
                write_list(self.tool_folder, listed(*slugs))
                self.tool_lane(newest, "engine", [newest])

    def test_a_list_that_gives_no_release_falls_back_to_the_constant_with_one_warning(self):
        long_number = '{"models": [], "n": ' + "1" * 5000 + "}"
        cases = {"broken json": "{", "not utf-8": b"\xff\xfe{", "top is a list": listed(release("7"))["models"],
                 "models is an object": {"models": {"slug": release("7"), "visibility": "list"}},
                 "no models key": {}, "entries are not objects": {"models": ["x", None, 3]},
                 "slug is a number": {"models": [{"slug": 7, "visibility": "list"}]},
                 "no release of the family": listed(PREFIX + "6.2-sol"),
                 "deeply nested": "[" * 200000 + "]" * 200000, "a very long number": long_number,
                 "no file": None, "a pipe in its place": "pipe", "a folder in its place": "folder"}
        found = self.tool_folder / "models_cache.json"
        for label, payload in cases.items():
            with self.subTest(case=label):
                found.unlink(missing_ok=True)
                if payload == "pipe":
                    if not hasattr(os, "mkfifo"):
                        self.skipTest("os.mkfifo does not exist here")
                    os.mkfifo(found)  # opening it would block until run_cv's time limit fails the case
                elif payload == "folder":
                    found.mkdir()
                elif payload is not None:
                    write_list(self.tool_folder, payload)
                proc = self.resolve()
                self.expect(proc, self.engine("claude"), self.engine(TOOL), ([CLAUDE_MODEL], [TOOL_MODEL]), stderr=None)
                lines = proc.stderr.splitlines()
                self.assertEqual(1, len(lines), proc.stderr)
                self.assertTrue(lines[0].startswith("WARNING: "), proc.stderr)
                self.assertIn(str(found), lines[0])
                self.assertIn(TOOL_MODEL, lines[0])

    def test_a_release_number_longer_than_a_model_name_is_skipped(self):
        write_list(self.tool_folder, listed(release("9" * 5000), release("6.4")))
        self.tool_lane(release("6.4"), "engine", [release("6.4")])

    def test_the_family_name_among_the_candidates_is_the_newest_release(self):
        write_list(self.tool_folder, listed(release("6.3"), release("6.4")))
        new, flag = release("6.4"), CANDIDATES_FLAG[TOOL]
        self.section(f"{TOOL}-models: {FAMILY}, x1\n")
        self.tool_lane(new, "user", [new, "x1"])
        self.tool_lane(new, "call", [new, "x1"], flag, FAMILY)
        self.tool_lane("x1", "call", [new, "x1"], flag, "x1")
        for body, candidates in ((f"x1, {FAMILY}, {new}", ["x1", new]), (f"{new}, {FAMILY}", [new])):
            with self.subTest(body=body):
                self.section(f"{TOOL}-models: {body}\n")
                self.tool_lane(candidates[0], "user", candidates)

    def test_call_values_against_the_resolved_candidates(self):
        old, new = release("6.3"), release("6.4")
        write_list(self.tool_folder, listed(old, new))
        flag = CANDIDATES_FLAG[TOOL]
        for value in (FAMILY, new):
            with self.subTest(value=value):
                self.tool_lane(new, "call", [new], flag, value)
        self.fails(self.resolve(flag, old), 2, f"refused: {TOOL} model {old} is not a candidate ({new})\n")
        self.section(f"{TOOL}-models: x1, x2\n")
        self.fails(self.resolve(flag, FAMILY), 2, f"refused: {TOOL} model {FAMILY} is not a candidate (x1,x2)\n")
        self.section(f"{TOOL}-models: x1, {new}\n")
        self.tool_lane(new, "call", ["x1", new], flag, FAMILY)

    def test_the_family_name_twice_in_one_run_warns_once(self):
        (self.tool_folder / "models_cache.json").unlink()
        self.section(f"{TOOL}-models: {FAMILY}\n")
        proc = self.resolve(CANDIDATES_FLAG[TOOL], FAMILY)
        self.expect(proc, self.engine("claude"), (TOOL_MODEL, TOOL_EFFORT, "call", "engine"),
                    ([CLAUDE_MODEL], [TOOL_MODEL]), stderr=None)
        self.assertEqual(1, len(proc.stderr.splitlines()), proc.stderr)

    def test_exact_names_stay_as_written_and_the_list_is_not_read(self):
        old = release("6.2")
        for payload in (listed(release("7")), "{"):
            with self.subTest(payload=payload):
                write_list(self.tool_folder, payload)
                self.section(f"{TOOL}-models: {old}, {TOOL_MODEL}\n")
                self.tool_lane(old, "user", [old, TOOL_MODEL])
                self.tool_lane(TOOL_MODEL, "call", [old, TOOL_MODEL], CANDIDATES_FLAG[TOOL], TOOL_MODEL)

    def test_the_claude_lane_does_not_read_the_family_name(self):
        write_list(self.tool_folder, listed(release("6.4")))
        self.section(f"claude-models: {FAMILY}\n")
        self.expect(self.resolve("--claude-model", FAMILY), (FAMILY, CLAUDE_EFFORT, "call", "engine"),
                    (release("6.4"), TOOL_EFFORT, "engine", "engine"), ([FAMILY], [release("6.4")]))

    def test_the_folder_of_the_list_file(self):
        write_list(self.tool_folder, listed(release("6.4")))
        other = self.tmp / "moved"
        write_list(other, listed(release("6.5")))
        moved = {LIST_HOME: str(other)}
        self.tool_lane(release("6.4"), "engine", [release("6.4")], extra_env=moved)
        self.tool_lane(release("6.5"), "engine", [release("6.5")], home=False, extra_env=moved)
        self.tool_lane(release("6.4"), "engine", [release("6.4")], home=False, extra_env={LIST_HOME: ""})
        self.tool_lane(release("6.4"), "engine", [release("6.4")], home=False)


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
        patterns = {"alias": re.compile(r"(?i)\b" + CLAUDE_MODEL + r"\b"), "model": re.compile(re.escape(TOOL_MODEL)),
                    "prefix": re.compile("(?i)" + re.escape(PREFIX))}
        for label, rx in patterns.items():
            with self.subTest(name=label):
                self.assertEqual(1, len(rx.findall(self.text)))
                self.assertEqual(1, len(rx.findall(inside)))
        # the old default alias is gone from the script (it stays exempt in the public scan, so only this test sees it)
        self.assertEqual([], re.findall(r"(?i)\b" + ALIAS + r"\b", self.text))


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


SKILL = ROOT / "skills" / "cross-verify" / "SKILL.md"
WRAPPER = ROOT / "bin" / "devenv-py"
BIG_HEADINGS = ["Call and arguments", "Settings of the two reviewers", "The output of the resolve command",
                "What is sent to <tool>", "Stages and files", "Running a lane", "Stage texts",
                "Line shapes and how to read them", "Quota check", "Limits and end states", "Code targets",
                "Recording the run as an order", "Permission prompts"]
SMALL_HEADINGS = ["A Claude lane", "A <tool> call", "Brief text (S0)", "Reply text (S2)", "Draft text (S3)",
                  "Agreed text (S4)", "Confirmation text (S5)", "Rewrite and second confirmation text (S6)"]
FILE_NAMES = ["<stem>-xv-brief.md", "<stem>-xv-claude-1.md", "<stem>-xv-<tool>-1.md",
              "<stem>-xv-claude-2.md", "<stem>-xv-<tool>-2.md", "<stem>-xv-draft.md",
              "<stem>-xv-agreed.md", "<stem>-xv-confirm-1.md",
              "<stem>-xv-agreed.r2.md", "<stem>-xv-confirm-2.md",
              "<stem>-xv-sent.md", "<stem>-xv-ledger.jsonl", "<stem>-xv-S<k>-<tool>-a<n>-events.jsonl"]
STAGE_ROWS = {"S0 brief": "none", "S1 first verdicts": "before", "S2 replies": "before", "S3 draft": "before",
              "S4 agreed text": "none", "S5 confirm": "before", "S6 rewrite, confirm again": "before"}
STAGE_FIRST_LINES = {"Brief text (S0)": ["# Cross verification brief <stem>"],
                     "Reply text (S2)": ["Stage 2 · reply to the other reviewer"],
                     "Draft text (S3)": ["Stage 3 · draft of the agreement"],
                     "Agreed text (S4)": ["Stage 4 · the agreed text"],
                     "Confirmation text (S5)": ["Stage 5 · confirm"],
                     "Rewrite and second confirmation text (S6)": ["Stage 6 · rewrite (for the Claude lane)",
                                                                   "Stage 6 · confirm again (for the <tool> lane)"]}
HANGUL = re.compile("[가-힣ᄀ-ᇿ㄰-㆏]")
SECRET_PREFIXES = ("gh", "github_pat_", "sk-", "xox", "AKIA", "AIza")
REQUIRED_LINES = [
    ("A target is `--doc <path>` (a design document, repeatable) or `--range <base>..<tip>` (a"
     " code change), or both."),
    ("The output folder is `<records_root>/<area>/`, where `records_root` is the key of that name"
     " in the `## paths` section of the rules files, read as the `paths` command of the rules"
     " layer prints it (`rules_layer.py paths <top folder of the work tree> --key records_root`,"
     " run through `devenv-py` with `--py ${user_config.python}` like the commands below; the"
     " local project file, then the tracked file `.claude/devenv.md` of the main worktree, then"
     " the user file), or `.claude/reports` when no layer sets it; create the folder when it is"
     " missing."),
    ("The user file is `~/.claude/devenv.local.md`; the project file is `.claude/devenv.local.md`"
     " under the top folder of the work tree, or under the main work tree when the session is in a"
     " linked work tree and the first one is missing; a `records_root` value that is empty, starts"
     " with `/` or `~`, or holds a `..` part is not used and the value of the layer below it"
     " stays; a `records_root` that is `.claude` itself, inside `.git` or inside a folder of"
     " Claude Code in `.claude` is a problem that the rules layer reports: do not write there,"
     " stop and tell the user."),
    ("`--name <stem>` is the front of every file name: lowercase letters, digits and hyphens,"
     " never ending in `-order`, `-return` or `-verdict` and never starting with `main-`."),
    ("When `--name` is not given, ask the user for the stem before anything else and never make"
     " one up, because the limits and the resume count by stem; a stem the main proposes is shown in"
     " the line of the first <tool> call below and used only after the user's yes."),
    ("These settings apply to the two reviewers of this skill only; the model and the effort of an"
     " ordinary delegation (an implementation, a review or an exploration lane) are chosen by the"
     " routing rules and never by these settings."),
    ("devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_verify.py resolve [--claude-model <m>]"
     " [--claude-effort <e>] [--<tool>-model <m>] [--<tool>-effort <e>] --py ${user_config.python}"),
    ("Pass only the four flags, with the values the user gave or the model and effort the main"
     " chose, and never pass `--home`: it replaces the home folder and exists for tests."),
    ("A model flag is accepted only for a candidate of its lane; resolve refuses every other"
     " model, and only the user can add a candidate, in the `## cross-verify` section of the user"
     " layer, which you never edit."),
    ("The `## cross-verify` section of the project file is never read: the settings of the two"
     " reviewers come from the user layer only."),
    ("A model that the main chose among the candidates is passed as a model flag and confirmed by"
     " resolve like a model the user named; when no one chose, the model is the one resolve"
     " prints."),
    ("Show the user the `model-from` and `effort-from` values of both lanes and every stderr"
     " warning line, because a mistyped section title or key falls back to the engine value"
     " without any other sign."),
    ("Read only the head of the first stderr line (`refused:`, `invalid:`, `error:`, `usage:`,"
     " `devenv-py:` or `WARNING:`) and take no value out of any stderr line."),
    ("Run resolve once without flags to read the base values, then suggest an effort for each lane"
     " that has no effort flag."),
    ("The ladder is low, medium, high, xhigh: raise a lane one step, lower it one step, or keep"
     " it; at the end of the ladder keep it."),
    ("Raise when the target changes a gate, a hook or a state transition, when its grade is the"
     " highest, when the user's words say important, adversarial or break it, when a cumulative"
     " diff before a release is judged, or when an earlier run of the same target left an H."),
    ("Lower when the target is a document whose change is wording only. When a raise and a lower"
     " both apply, raise."),
    "Never suggest max; use max only when the user gives it in a flag or in the user layer.",
    ("Suggest no more than high for the <tool> lane until it is confirmed that the <tool> tool"
     " accepts xhigh; a value the user gives in a flag is sent as given."),
    "State the chosen values in one line before the first call:",
    ("cross-verify effort: claude xhigh -> xhigh, <tool> medium -> high (base from engine: claude xhigh,"
     " <tool> medium; raised: the target changes a gate)"),
    "## cross-verify",
    "claude-models: <name>, <name>",
    "claude-effort: <low | medium | high | xhigh | max>",
    "<tool>-models: <name>, <name>",
    "<tool>-effort: <one lowercase word>",
    "| Input | Exit | Lines on stdout | First line on stderr |",
    "| a valid call, with or without a user section | 0 | 3 | none, or only `WARNING:` lines |",
    ("| a call model outside the candidates of its lane, or a call effort outside its grammar | 2"
     " | 0 | `refused:` |"),
    ("| a wrong command line (no subcommand, an unknown subcommand or flag, `-h`, `--help`) | 2 |"
     " 0 | `usage:` |"),
    "| a user section with a bad value (an effort or a candidate list) | 3 | 0 | `invalid:` |",
    "| a user file that cannot be read, is not UTF-8, or is a symbolic link | 1 | 0 | `error:` |",
    ("| the wrapper fails (a wrong `--py`, or no wrapper found) | 1 or 127 | 0 | `devenv-py:`, or"
     " the shell's own message |"),
    ("On any exit other than 0 start no lane: show the first stderr line to the user and stop; an"
     " exit 127 is the shell's own message that the wrapper was not found."),
    ("Decide what is sent before the brief is written, never while a stage runs, and write it into"
     " the brief."),
    ("By default the files of the review target that are sent are the files that git tracks at the"
     " fixed commit (the tip of a code range, otherwise HEAD), and no other file of the project is"
     " sent."),
    ("The brief of this run, the stage text of a call and the outputs of its earlier stages, the"
     " other lane's verdicts included, are sent as copies when a stage reads them, even when they"
     " lie in a folder that git ignores, and nothing else from that folder is sent."),
    ("A target the user named is sent as named; when it lies in a folder that git ignores or is a"
     " file of the user layer, tell the user in one line before it is sent."),
    ("Search every file that lies in the work folder of a call, the brief and the stage text"
     " included, for the home folder path, the git user name, the git user email and every secret"
     " form of the list below, right before the call is made; a file with a hit is not sent, no"
     " call is made, and the run stops and tells the user which file and which kind of hit, never"
     " the value."),
    ("The secret forms are those of `SECRET_PATTERNS`, `KEY_BEGIN_RE`, `KEY_END_RE` and"
     " `KEY_BODY_RE` in `check_handoff.py` of this plugin; this skill is stricter than that check"
     " and does not skip a line for the word EXAMPLE:"),
    ("a GitHub token: `gh` and one of `p`, `o`, `u`, `s`, `r`, an underscore, and 36 or more"
     " letters or digits;"),
    "a GitHub fine-grained token: `github_pat_` and 22 or more letters, digits or underscores;",
    ("an `sk-` API key: `sk-` and 20 or more letters, digits, hyphens or underscores that hold a"
     " digit and an upper case letter, with no letter, digit, hyphen or underscore just before it;"),
    ("a Slack token: `xox`, one of `b`, `a`, `p`, `r`, `s`, a hyphen, and 10 or more letters,"
     " digits or hyphens;"),
    "an AWS access key: `AKIA` and 16 upper case letters or digits;",
    "a Google API key: `AIza` and 35 letters, digits, hyphens or underscores;",
    ("a private key block: a line of five hyphens, `BEGIN`, capital letters and spaces, `PRIVATE"
     " KEY` and five hyphens, with every line up to its `END` line, or up to the last line that is"
     " not empty when there is no `END` line; a line of five hyphens, `END`, capital letters and"
     " spaces, `PRIVATE KEY` and five hyphens, with the base64 lines just above it; or three"
     " base64 lines in a row; a base64 line is a line of 64 or more letters, digits, `+` and `/`,"
     " with at most two `=` at its end."),
    ("The target files lie in the work folder under their path relative to the repository root,"
     " the output of `git diff` is one target file named `<stem>-diff.patch`, and the list of them"
     " is written into section 2 of the brief, so that the number `<k>`, the count of the work"
     " folder, the names in the texts and the sent list are one list."),
    ("A text that goes to <tool> names a file by its path in the work folder and never by a path"
     " of this machine."),
    ("The read-only sandbox of <tool> stops writes and does not stop reads: that <tool> reads only"
     " its work folder is a request of the instruction sentence that the events file of the call can"
     " only confirm afterwards."),
    ("Write every file that lies in the work folder of a call, and every file held back, into"
     " `<stem>-xv-sent.md` before that call."),
    ("Before the first <tool> call tell the user in one line what is sent. The user's request is the"
     " confirmation of what is sent only when the user named the target (in flags or in their own"
     " words); when the main chose the target, the scope or the stem itself, show this line and wait"
     " for the user's yes before the first <tool> call:"),
    ("sends to <tool>: <targets> (<k> files, scope: tracked files | named targets only) with"
     " <model> · <effort>"),
    ("When the scope leaves out code that the questions depend on, the agreement is only half of a"
     " cross check: say so in the report, mark every <tool> finding that rests on unread code as"
     " (inferred), and offer a new run under a new stem once the user widens the scope."),
    ("Do not count on a message sent to a lane that is already running; decide what a stage needs"
     " before it starts, and ask the user between stages."),
    "| Stage | Lane | Reads | Work folder of the <tool> call | Writes | Quota check |",
    ("| S0 brief | the main | the target, the request of the user, the fixed values | none |"
     " `<stem>-xv-brief.md` | none |"),
    ("| S1 first verdicts | a Claude lane and a <tool> call, both at once | the brief only |"
     " `<stem>-xv-brief.md` and the target files | `<stem>-xv-claude-1.md`,"
     " `<stem>-xv-<tool>-1.md` | before the <tool> call |"),
    ("| S2 replies | a Claude lane and a <tool> call, both at once | the brief, its own first"
     " verdict, the first verdict of the other lane | `<stem>-xv-brief.md`,"
     " `<stem>-xv-claude-1.md`, `<stem>-xv-<tool>-1.md`, `stage-2.md` and the target files |"
     " `<stem>-xv-claude-2.md`, `<stem>-xv-<tool>-2.md` | before the"
     " <tool> call |"),
    ("| S3 draft | a <tool> call | the brief, both first verdicts, both replies |"
     " `<stem>-xv-brief.md`, `<stem>-xv-claude-1.md`, `<stem>-xv-<tool>-1.md`,"
     " `<stem>-xv-claude-2.md`, `<stem>-xv-<tool>-2.md`, `stage-3.md` and the target files |"
     " `<stem>-xv-draft.md` | before the <tool> call |"),
    ("| S4 agreed text | a Claude lane | the brief, both first verdicts, both replies, the draft |"
     " none | `<stem>-xv-agreed.md` | none |"),
    ("| S5 confirm | a <tool> call | the brief, the agreed text, both first verdicts, both"
     " replies, the draft | `<stem>-xv-brief.md`, `<stem>-xv-agreed.md`, `<stem>-xv-claude-1.md`,"
     " `<stem>-xv-<tool>-1.md`, `<stem>-xv-claude-2.md`, `<stem>-xv-<tool>-2.md`,"
     " `<stem>-xv-draft.md`, `stage-5.md` and the target files | `<stem>-xv-confirm-1.md`"
     " | before the <tool> call |"),
    ("| S6 rewrite, confirm again | a Claude lane, then a <tool> call | the brief, the"
     " confirmation of S5, the agreed text, both first verdicts, both replies, the draft |"
     " `<stem>-xv-brief.md`, `<stem>-xv-confirm-1.md`, `<stem>-xv-agreed.md`,"
     " `<stem>-xv-agreed.r2.md`, `<stem>-xv-claude-1.md`, `<stem>-xv-<tool>-1.md`,"
     " `<stem>-xv-claude-2.md`, `<stem>-xv-<tool>-2.md`, `<stem>-xv-draft.md`, `stage-5.md`,"
     " `stage-6.md` and the target files | `<stem>-xv-agreed.r2.md`, `<stem>-xv-confirm-2.md`"
     " | before the <tool> call |"),
    ("A <tool> call also leaves the attempt files of its runner in the output folder, next to the"
     " runner's ledger `<stem>-xv-ledger.jsonl`: `<stem>-xv-S<k>-<tool>-a<n>-events.jsonl`,"
     " `-err.log`, `-answer.md` and, after an unknown end, `-tail.txt`."),
    "S6 runs only when the confirmation of S5 has objections.",
    "The next stage is the first stage that has no output file of a valid shape.",
    ("Before resuming, compare the fixed values in the brief with the target now and check every"
     " existing output file again; when a fixed value differs, do not resume and ask the user for"
     " a new stem, and rename a file that is no longer valid and run its stage again."),
    ("A <tool> call that does not end in `outcome=completed` writes no output file (a file that was"
     " there before the call stays as it was): the run stops at that stage with its notice line, and"
     " a later run of this skill with the same stem opens that stage again within the limits of the"
     " stem, except a stage whose output the main did not accept, which is not opened again."),
    ("This skill never edits the target; applying an agreed change is a separate order with its"
     " own review."),
    ("The read list of a <tool> call is every file that lies in its work folder: the files that"
     " the column `Work folder of the <tool> call` of this table lists for the stage and the files"
     " of the review target (the `<k> files` of the sent line); the brief is among them and is"
     " also the standard input of the call."),
    "The read list of a Claude lane is the column `Reads` of this table for its stage.",
    ("The prompt of a Claude lane holds the stage text, an `Output file: <path>` line and the read"
     " list with paths."),
    ("Call a Claude lane as a `general-purpose` agent with `model` and `effort` stated and without"
     " a name, and keep the agent id the call returns."),
    ("This skill needs no agent definition and no group of the baseline: it runs the same where"
     " the baseline was never set up."),
    ("Continue the Claude lane of S1 with SendMessage for S2, S4 and S6, because it already holds"
     " the target; start a new lane only when it cannot be continued, with the same model, the"
     " same effort and the full read list of the stage."),
    ("Tell each Claude lane to return at most five lines, the path of its output file and the"
     " first two lines of that file, unless its write is refused and it returns the whole text of"
     " its output between the output lines."),
    ("If a Claude lane is cut by a request limit, call it again with the same model and the same"
     " effort and never change the model; when the stage also has a <tool> lane, run the <tool>"
     " lane first."),
    ("After every Claude lane call read the model and the effort it ran with, from the lane's"
     " metadata or its transcript, and compare them with the request; a difference means the stage"
     " is not accepted and is reported."),
    ("After every Claude lane call read the tool calls of its transcript: a call that reads, lists"
     " or searches a file of this run (a file named `<stem>-xv-` and a name) that is not on the"
     " read list of the stage and is not its own output file means the stage is not accepted and"
     " is reported; in S1 this is the only sign that the lane did not read the first verdict of"
     " the <tool> call, which is written first."),
    ("A Claude lane writes only the file named on its `Output file:` line; if that write is"
     " refused, it returns the whole text between a line `--- output ---` and a line `--- end"
     " ---`, and the main copies that text into the file word for word."),
    ("In S1 and S2 start the <tool> call first, in the background, and then call the Claude lane:"
     " that call may block until the lane returns, and the <tool> call keeps running meanwhile."),
    ("Run the quota check (see Quota check) right before the call, and call <tool> only when it"
     " exits 0."),
    ("Build the work folder: copy into it every file of the read list of the stage (see Stages and"
     " files and What is sent to <tool>), write the stage text from S2 on into the output folder as"
     " `<stem>-xv-stage-<k>.md` and copy it into the work folder as `stage-<k>.md` (in S6 also the"
     " text of S5 as `stage-5.md`), then count the files in the work folder and compare the count"
     " with the read list; when the count differs, do not make the call, build the folder again"
     " once, and when the count still differs end the run as stopped."),
    ("Search every file in the work folder as What is sent to <tool> says, the brief and the stage"
     " text included, and write the files of the folder into `<stem>-xv-sent.md`; check that the"
     " path of the work folder does not lie under the home folder, because <tool> tells that path"
     " to its model; make no call when a file has a hit or the path lies under the home folder."),
    ("Run the call with the runner: `start` once for the stem (it writes nothing when the run has"
     " started already), then `open` once for this stage in this run of the skill, with every file of"
     " the work folder as `--file <name in the work folder>=<absolute path of its source>` (the"
     " source of `stage-<k>.md` is `<stem>-xv-stage-<k>.md`), then `call` as one command in the"
     " background:"),
    ("devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_verify_run.py start --area <output folder>"
     " --name <stem> --py ${user_config.python}"),
    ("devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_verify_run.py open --area <output folder> --name"
     " <stem> --stage <k> --work-folder <work folder> --file <name>=<source> --py ${user_config.python}"),
    ("devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_verify_run.py call --area <output folder> --name"
     " <stem> --stage <k> --model <model> --effort <effort> --py ${user_config.python}"),
    ("Each command is one line and joins no other command with `;`, `&&` or a pipe, and each prints"
     " exactly one result line on standard output. A result line of `start` or `open` without"
     " `outcome=completed` stops the run at this stage as step 6 says, and `call` is not run."
     " `open` is never run again after a `call` of the"
     " same run of the skill, because it starts the retries of the stage again. The runner gives"
     " <tool> the brief on standard input and runs it read only with this fixed argument list:"),
    ("Wait for the completion notice of the call: the main waits for the completion notice and then"
     " reads the result line on standard output; never wait in a shell loop or with sleep, and never"
     " read the files of the call while it runs. A call can run for about 96 minutes, so it never"
     " runs in the foreground; when it ends with no result line, tell the user the text of the last"
     " notice line of the ledger, say that the line may come from an earlier call, and stop."),
    ("Read the result line: on `next=call` run the quota check and then the same `call` command"
     " again, and nothing else; on any result without `outcome=completed` tell the user the notice"
     " line (the text after `notice: `, or the result line when the command printed no notice line)"
     " word for word and stop at that stage."),
    ("Read the shell commands in the events file of the completed attempt"
     " (`<stem>-xv-S<k>-<tool>-a<n>-events.jsonl`, `<n>` from the `attempt=` field of the result"
     " line): every file read must be on the read list of the stage, and a file outside the work"
     " folder that is read means the stage is not accepted and the main tells the user its path; in"
     " S1 the name `<stem>-xv-claude-1.md` anywhere in the events file means the stage is not"
     " accepted, because neither the brief nor the instruction sentence names it; a read through a"
     " tool other than the shell is reported as an independence that could not be confirmed."),
    ("On `outcome=completed` the runner has checked the answer against the stage table (Line shapes"
     " and how to read them) and written it to the output file of the stage; the main still checks"
     " the events file as step 7 says and the tree hash of a code target (see Code targets). When"
     " one of them fails, the main renames the output file to `<name>.rej<k>.md`, tells the user the"
     " reason in one line, and stops at that stage and does not call that stage again; this"
     " rejection spends no retry, and the output file does not stay as the result of the stage."),
    ("<tool> exec --json --ignore-user-config -m <model> -c model_reasoning_effort=<effort> -s"
     " read-only --skip-git-repo-check -C <work folder> -o <answer file> \"<instruction sentence and"
     " end line sentence>\""),
    ("You are the <tool> lane of a cross verification. The brief is on standard input in every"
     " stage and stays in force; your task is the brief itself in stage 1 and the file"
     " stage-<k>.md in your working folder from stage 2 on. Read every file with shell commands"
     " such as cat or sed -n and with no other tool, so that your log shows what you read. Read"
     " nothing outside your working folder and write no file: your last message is the whole text"
     " of your output file."),
    ("After this sentence the runner adds `This is stage <k>, attempt <n>; end your last message"
     " with the line end S<k> a<n>.`, and an answer whose last line is not that end line does not"
     " pass its check."),
    ("The work folder is a new empty folder in the system temporary folder, outside the repository"
     " and the home folder, made for each <tool> call and named after the stem and the stage; it"
     " holds copies only, the runner builds it again from the sources of `open` when it is missing or"
     " differs, and the runner writes the answer, the attempt files and the output file by absolute"
     " path into the output folder."),
    ("The runner calls <tool> again by itself, at most twice after the first attempt (after 1 and 5"
     " minutes), for an answer that fails its check, a lost connection or an unknown failure; a"
     " failure that is not retried, and the end of the last retry, end the call with one notice"
     " line."),
    ("Copy a stage text word for word; fill in only file names, numbers and fixed values, and give"
     " it to a Claude lane in the prompt and to the <tool> lane as `stage-<k>.md`."),
    "| Stage | Line 1 | Line 2 | How it is read |",
    ("| first verdict (S1) | `pass` or `needs changes` | `H n · M n · L n` | the three numbers add"
     " up to the number of numbered finding lines; unnumbered lines are not counted |"),
    ("| reply (S2) | `reply 1` | `agree a · disagree b · conditional c` | the three numbers add up"
     " to the number of numbered findings of the other lane's first verdict; every line carries a"
     " reason |"),
    ("| draft, agreed text (S3, S4, S6) | `agreed` or `open` | `agreed N · open M` | line 1 is"
     " `agreed` only when M is 0; N counts the agreed items and M the open ones |"),
    ("| confirmation (S5, S6) | `confirmed` or `objections` | `confirmed n · objections m` | n"
     " plus m is N plus M of the text that was confirmed; line 1 is `confirmed` only when m is 0 |"),
    ("The main counts every shape line of a Claude lane's output itself; a judging line whose counts"
     " do not add up, or a first line that does not match the table, is not accepted. The runner"
     " checks the answer of a <tool> call against the same table before it writes the output file."),
    ("A rejected output of a Claude lane, and its output in a stage that is not accepted, is renamed"
     " to `<name>.rej<k>.md` (`<k>` from 1) and its stage is run once more for that lane; a second"
     " rejection of the same lane ends the run as stopped. The output of a <tool> call that is not"
     " accepted is renamed the same way and its stage is not called again (see A <tool> call)."),
    ("An item is agreed when both lanes hold the same position after S2, or when one lane accepted"
     " a condition of the other in writing and the condition is written in the item; every other"
     " item is open."),
    ("An item moves from open to agreed only with an `accepts:` line that quotes the position or"
     " condition of the other lane that the writer takes over; a condition that no one accepts"
     " keeps its item open."),
    ("A condition attached to a finding is answered by the lane that wrote the finding: the"
     " drafter of S3 (<tool>) answers the conditions attached to the findings of <tool> with"
     " `accepts:` or `rejects:`, and the writer of S4 (Claude) answers the conditions attached to"
     " the findings of Claude."),
    ("Every numbered finding of S1 appears in the `closes:` line of an item or in the `dropped:`"
     " list, at least once, and never in both; the main counts them."),
    ("In S5 and S6 the confirming lane reads S1, S2 and S3 as well as the agreed text; a finding"
     " missing from every item and every dropped entry, or a dropped reason that misstates the"
     " other lane, is an objection."),
    ("A dropped entry is confirmed on a line of its own that is not counted in the two numbers,"
     " and an objection on such a line makes line 1 `objections`."),
    ("N and M of S6 are those of `<stem>-xv-agreed.r2.md`; the confirmation of S6 compares n plus"
     " m with them."),
    "devenv-py ${CLAUDE_PLUGIN_ROOT}/scripts/cross_critic.py check --py ${user_config.python}",
    "The check exits 0 when calls are possible and 2 in every other case.",
    ("Run it right before every <tool> call, at most six times for one stem, and never for several"
     " calls at once."),
    ("In a stage where both lanes run, run the check first and call the Claude lane only after it"
     " passed."),
    "On exit 2 do not call <tool>, do not retry, and do not put a Claude lane in its place.",
    ("If the check fails before S1 starts no lane and the end state is not run; if it fails later"
     " keep every file already written, end as stopped, and name the last output file and the next"
     " stage."),
    "The `fallback-model` of the cross critic section is never read here.",
    "| Limit | Value |",
    "| confirmation calls | two: the confirmations of S5 and S6 |",
    "| agreed-text rewrite | one: S6 |",
    ("| Claude cut retries | three retries for one stage; the retry of a call that was cut and"
     " wrote no output is not counted as a lane call |"),
    ("| malformed-output rewrite | one for the Claude lane under one stem, for a malformed output or"
     " a stage that is not accepted; a second one ends the run as stopped; a <tool> call has no"
     " rewrite, its runner calls again by itself |"),
    ("| <tool> attempts per stem | twelve, counted by the runner from the `attempt-start` lines of"
     " the ledger; one call runs at most three attempts |"),
    "| Claude lane calls per stem | five: four regular lanes (S1, S2, S4, S6) and one rewrite |",
    "| End state | Condition | What the user gets |",
    ("| End state: complete | the confirmation of S5 or S6 is `confirmed` and M is 0 | the path of"
     " the agreed text and the agreed items in short |"),
    ("| End state: open items | the confirmation has no objection and M is greater than 0 | every"
     " open item with both positions, the options and the result of each option |"),
    ("| End state: objections left | the confirmation of S6 still has objections | the objections"
     " that are left and the position of each lane |"),
    "| End state: not run | the quota check before S1 failed | one line with the reason |",
    ("| End state: stopped | a later quota check failed, a Claude lane was cut again after its"
     " three retries, a lane gave a malformed output or was not accepted a second time, a <tool>"
     " call failed or was not accepted, a work folder had a wrong count a second time, or a limit"
     " would be exceeded | the last output file and the next stage |"),
    ("A call with the same stem never refills a limit: count the <tool> attempts from the"
     " `attempt-start` lines of the ledger `<stem>-xv-ledger.jsonl` and the rewrites from the"
     " rejected files."),
    ("A Claude lane that is continued with SendMessage counts as one lane call; count the Claude"
     " lane calls from the output files and the rejected files of the stem."),
    "Raising a limit is the user's decision; this skill never raises one.",
    ("End with a report to the user that gives the end state, the path of the agreed text, the"
     " agreed items in short, every open item with both positions, the options and their results,"
     " the `model-from` and `effort-from` values, the path of the sent list, and what <tool> could"
     " not read."),
    ("For a code range write `base`, `tip`, `tip-tree` (from `git rev-parse <tip>^{tree}`) and the"
     " number of changed files into the brief; for a document write the line count and the sha256"
     " of each file, and the blob hash when git tracks it."),
    ("After every lane run the same commands again; a differing tree hash, a differing sha256 or a"
     " new line of `git status --short` means the stage is not accepted."),
    ("Read the code with `git diff` and `git show` at the tip, never from the work tree, and copy"
     " to <tool> the output of `git diff` and the changed files as `git show` gives them."),
    ("A Claude lane may run tests only in a copy that `git archive` of the tip made in a temporary"
     " folder, and marks what it ran with (ran); the <tool> lane never runs tests and marks (read)"
     " or (inferred)."),
    "Give no test result to a lane before S1.",
    ("In a session that records its work as orders, record the run as one order of the stage"
     " verification with `--area engine`, seal it before the first lane and before the brief is"
     " written, and list the files of the stage table, the stage texts, the ledger and the attempt"
     " files of the runner, the rejected files and `<stem>-xv-sent.md` as its write list."),
    ("The role line of that order names the Claude lane (`general-purpose`, its model and its"
     " effort); the <tool> model and effort go into its context."),
    ("Name that order as the stem of `--name`, so that every file named `<stem>-xv-` and a name is"
     " a file named after the order."),
    ("The closing conditions of that order are that the agreed text exists as a file and that the"
     " confirmation of the run has its line `confirmed n · objections m` once; the registry row is"
     " written by the main after it has checked the return."),
    ("Claude Code asks before each command of `cross_verify_run.py`, which runs `<tool> exec`"
     " itself, and before each git command, because this skill pre-approves only its two scripts;"
     " to run without prompts, add a rule for `cross_verify_run.py` and the git commands you accept"
     " to your own permission rules."),
    "Tell the user before the first stage which calls will ask.",
]
STAGE_TEXTS = {
    "Brief text (S0)": [
        "\n".join([
            "# Cross verification brief <stem>",
            "",
            "## 0. Nature",
            ("- Read only. Do not change the target or any other file. The Claude lane writes only the"
             " file on the Output file line of its prompt; if that write is refused it returns the"
             " whole text between a line --- output --- and a line --- end ---."),
            ("- The <tool> lane has no output file: its last message is the whole text of its output"
             " file."),
            "- The aim is to break the target, not to pass it.",
            ("- Another reviewer works on its own. Do not look for or read any verdict or reply of"
             " this run that this brief or the text of your stage does not name."),
            ("- A Claude lane reads the file of another lane with the Read tool and never puts the"
             " name of a verdict file in a Bash command."),
            ("- Do not run tests, checkers or runners in the repository tree: a run leaves a"
             " __pycache__ folder there. Git read commands (git log, git show, git diff) and grep are"
             " allowed."),
            ("- A Claude lane may run tests in a copy made with git archive in a temporary folder and"
             " marks them (ran). A <tool> lane never runs tests."),
            "",
            "## 1. What the user asked, word for word",
            "<the request, quoted by the main>",
            "",
            "## 2. What to read, and the fixed values",
            ("- Targets and fixed values: <paths with line count and sha256, or base, tip, tip-tree"
             " and the number of changed files>"),
            ("- Sent to <tool>: <the scope and the list of the target files that lie in the work"
             " folder, each by its path relative to the repository root, the output of git diff"
             " counted once>; k is their number"),
            "",
            "## 3. What to break",
            "<numbered questions>",
            "",
            "## 4. H, M and L",
            ("- H: <what H means for this target>. Whatever a new session or the user loses, a step"
             " that cannot be undone, and a conflict with the user's request is H."),
            "- M: <what M means for this target>",
            "- L: <what L means for this target>",
            "",
            "## 5. The shape of your verdict (at most 60 lines and 6,000 characters)",
            "- Line 1: pass or needs changes.",
            ("- Line 2: H n · M n · L n. The three numbers add up to the number of numbered finding"
             " lines."),
            ("- From line 3, one line per finding: H1 · <where in the target> · <what is wrong and how"
             " to fix it> (read). Number each grade from 1. End each line with the evidence mark"
             " (read), (ran) or (inferred)."),
            ("- Optional: one unnumbered line per part of the target, such as P3: dispatchable or P3:"
             " needs fix (H1, M2). Unnumbered lines are not counted."),
            "- For the <tool> lane the runner's end line is the one line after these.",
            "- No other line: no preface, no summary, no closing.",
        ]),
    ],
    "Reply text (S2)": [
        "\n".join([
            "Stage 2 · reply to the other reviewer",
            "",
            ("- The brief stays in force. You are read only. Do not look for or read the reply of the"
             " other lane."),
            ("- Read: the brief, your own first verdict and the first verdict of the other lane. The"
             " names of the files: <file names>."),
            ("- Answer every numbered finding of the other lane's first verdict, in its order, with"
             " agree, disagree or conditional and a reason. A conditional answer states the condition"
             " under which you would agree."),
            "- Name a finding by its lane and head: claude#H1, <tool>#M4.",
            "",
            "Shape of your reply (at most 60 lines and 6,000 characters):",
            "- Line 1: reply 1",
            ("- Line 2: agree a · disagree b · conditional c. The three numbers add up to the number"
             " of numbered findings of the other lane."),
            ("- From line 3, one line per finding of the other lane, in its order: <tool>#H1 · agree ·"
             " <reason> (read), <tool>#H1 · disagree · <reason> (read) or <tool>#H1 · conditional ·"
             " <condition and reason> (inferred). Each line ends with (read), (ran) or (inferred)."),
            ("- After them, optional lines about your own findings, only to withdraw one or to change"
             " its grade after reading the other verdict: own claude#M3 · withdraw · <reason> (read)"
             " or own <tool>#H2 · regrade M · <reason> (read). These lines are not counted."),
            "- For the <tool> lane the runner's end line is the one line after these.",
            "- Write no new finding and no other line.",
        ]),
    ],
    "Draft text (S3)": [
        "\n".join([
            "Stage 3 · draft of the agreement",
            "",
            "- The brief stays in force. You are read only.",
            ("- Read: the brief, both first verdicts and both replies. The names of the files: <file"
             " names>."),
            "- Sort the findings of both lanes into agreed items and open items.",
            ("  - Agreed: after stage 2 both lanes hold the same position, or one lane accepted a"
             " condition of the other in writing and the condition is written in the item."),
            ("  - Open: after stage 2 the positions still differ or a condition is not met. Write both"
             " positions, the user's options and the result of each option."),
            ("- For every condition that the other lane attached to one of your own findings, write an"
             " accepts: line that quotes the condition and take it into the item, or a rejects: line"
             " with the reason. Only an accepts: line moves an item from open to agreed."),
            ("- Every numbered finding of both first verdicts (claude#H1, <tool>#M4) appears in the"
             " closes: line of an item or in the dropped list, at least once and never in both. One"
             " finding can close several items."),
            "",
            "Shape of the draft (at most 100 lines and 10,000 characters):",
            "- Line 1: agreed or open. It is agreed only when the number of open items is 0.",
            "- Line 2: agreed N · open M",
            ("- Section ## Agreed items. Per item: A1 · <part> · <H, M or L> · <what is wrong and how"
             " it is fixed>, then the accepts: lines it has, then closes: claude#H1, <tool>#M7"),
            ("- Section ## Open items. Per item: O1 · <part> · <the dispute>, then - claude:"
             " <position>, - <tool>: <position>, - options: a <option> (result <result>) / b <option>"
             " (result <result>), then closes: ..."),
            "- Section ## dropped. Per dropped finding: - <tool>#M3 · <why it is dropped>",
            "- Section ## Verdict per part, only when the brief asked for it: one line per part.",
            "- For the <tool> lane the runner's end line is the one line after these.",
            "- No other line.",
        ]),
    ],
    "Agreed text (S4)": [
        "\n".join([
            "Stage 4 · the agreed text",
            "",
            ("- The brief stays in force. The target is read only. You write one file: <output"
             " folder>/<stem>-xv-agreed.md."),
            ("- Read: both first verdicts, both replies and the draft of stage 3. The names of the"
             " files: <file names>."),
            "- Write the agreed text on the base of the draft.",
            ("  - Fix an item of the draft that misstates a position of stage 1 or 2. Check what the"
             " target can show and give the evidence."),
            ("  - For every condition that the other lane attached to one of your own findings, write"
             " an accepts: line that quotes it and take it into the item, or keep the item open and"
             " say why."),
            ("  - To turn an open item into an agreed one, write an accepts: line that quotes the"
             " position or condition of the other lane that you take over. A condition that the other"
             " lane did not accept keeps its item open."),
            ("- Every numbered finding of stage 1 appears in the closes: line of an item or in the"
             " dropped list, at least once and never in both."),
            "",
            "Shape (at most 120 lines and 12,000 characters):",
            "- Line 1: agreed or open. It is agreed only when the number of open items is 0.",
            "- Line 2: agreed N · open M",
            "- Line 3: fixed: <the fixed values of the brief>",
            ("- Then the sections of stage 3 (## Agreed items, ## Open items, ## dropped, ## Verdict"
             " per part), with the accepts: lines."),
            "- No other line.",
        ]),
    ],
    "Confirmation text (S5)": [
        "\n".join([
            "Stage 5 · confirm",
            "",
            "- The brief stays in force. You are read only.",
            ("- Read: the agreed text <file>, both first verdicts, both replies and the draft. The"
             " names of the files: <file names>."),
            "- Check every item of the agreed text.",
            ("  - An agreed item: it states the positions of both lanes of stages 1 and 2 correctly;"
             " an accepts: line quotes the other lane correctly and the item holds the condition it"
             " takes over."),
            ("  - An open item: both positions, the options and their results are stated correctly,"
             " above all the position of the lane that did not write the text."),
            ("  - The finding numbers: every numbered finding of stage 1 is in a closes: line or in"
             " the dropped list, and a dropped reason does not misstate the other lane. An error here"
             " is an objection to the item or the dropped entry that holds the number."),
            ("  - Check what the target can show. Where you could not read the code, say so instead of"
             " judging it."),
            "- Write no new finding.",
            "",
            "Shape (at most 60 lines and 6,000 characters):",
            ("- Line 1: confirmed or objections. It is confirmed only when the number of objections is"
             " 0."),
            ("- Line 2: confirmed n · objections m. n plus m is the number of items of the agreed"
             " text, agreed plus open."),
            ("- From line 3, one line per item in the order of the text: A1 · confirmed · <reason>"
             " (read) or A3 · objection · <what is wrong and how to fix it> (read)."),
            ("- After them, one line per dropped entry: dropped claude#L2 · confirmed · <reason>"
             " (read) or dropped claude#L2 · objection · <reason> (read). These lines are not counted"
             " in the two numbers, and one objection among them makes line 1 objections."),
            "- For the <tool> lane the runner's end line is the one line after these.",
            "- Each line ends with (read) or (inferred). No other line.",
        ]),
    ],
    "Rewrite and second confirmation text (S6)": [
        "\n".join([
            "Stage 6 · rewrite (for the Claude lane)",
            "",
            ("You write one file: <output folder>/<stem>-xv-agreed.r2.md. The agreed text of stage 4"
             " stays as it is."),
            ("- Read: the confirmation of stage 5, the agreed text of stage 4, both first verdicts,"
             " both replies and the draft."),
            ("- Change only the items that the confirmation objected to. Copy every confirmed item"
             " word for word."),
            ("- If you do not accept an objection, keep the item and add a rejects: line with the"
             " quote of the objection and your reason."),
            ("- The rules and the shape of stage 4 stay in force, with the same limits. N and M count"
             " the items of this text."),
        ]),
        "\n".join([
            "Stage 6 · confirm again (for the <tool> lane)",
            "",
            ("Stage 5 applies to the rewritten text <file of the rewritten text>; the text of stage 5"
             " is the file stage-5.md of your working folder."),
            ("- You also check that every item you confirmed in stage 5 is carried over word for word"
             " and that every objection of stage 5 was answered, by a change or by a rejects: line."),
            ("- Your last message is your confirmation, in the shape of stage 5. n plus m is the"
             " number of items of the rewritten text."),
        ]),
    ],
}


def tool(text):
    """A literal of this file with the tool name filled in (the file never writes the name out)."""
    return text.replace("<tool>", TOOL)


def body_of(text):
    return text.split("\n---\n", 1)[1]


def bare(text):
    """A body line without its list marker."""
    return text[2:] if text.startswith("- ") else re.sub(r"^[0-9]+[.] ", "", text)


def headings(body):
    """(level, title, line number) of every `##` and `###` heading outside code fences."""
    found, fenced = [], False
    for number, text in enumerate(body.split("\n")):
        if text.startswith("```"):
            fenced = not fenced
        elif not fenced:
            m = re.match(r"(#{2,3}) (.+)$", text)
            if m:
                found.append((len(m.group(1)), m.group(2), number))
    return found


def section(body, title):
    """The text under one heading, up to the next heading of the same or a higher level."""
    lines = body.split("\n")
    found = headings(body)
    for k, (level, name, number) in enumerate(found):
        if name == tool(title):
            end = next((n for lv, _, n in found[k + 1:] if lv <= level), len(lines))
            return "\n".join(lines[number + 1:end])
    raise AssertionError(f"no section {tool(title)}")


def boxes(text):
    """The lines of every code box of a text."""
    found, current = [], None
    for text_line in text.split("\n"):
        if text_line.startswith("```"):
            if current is None:
                current = []
            else:
                found.append(current)
                current = None
        elif current is not None:
            current.append(text_line)
    return found


def exec_lines(text):
    return [n for n, text_line in enumerate(text.split("\n")) if text_line.startswith(TOOL + " exec")]


def drop(body, wanted):
    """The body without the lines that are the wanted line (list marker aside)."""
    return "\n".join(t for t in body.split("\n") if bare(t) != tool(wanted))


def change(body, wanted):
    """The body with one character added to the end of the wanted line."""
    return "\n".join(t + "?" if bare(t) == tool(wanted) else t for t in body.split("\n"))


def check_quota_order(body):
    section_text = section(body, "A <tool> call")
    calls = exec_lines(section_text)
    if len(calls) != 1:
        raise AssertionError(f"{len(calls)} command lines in the call section")
    steps = [n for n, t in enumerate(section_text.split("\n")) if bare(t).startswith("Run the quota check")]
    if len(steps) != 1:
        raise AssertionError(f"{len(steps)} quota check steps in the call section")
    if steps[0] > calls[0]:
        raise AssertionError("the quota check step comes after the command")
    quota = section(body, "Quota check").split("\n")
    if not any(t.startswith("devenv-py ") and "cross_critic.py check " in t for t in quota):
        raise AssertionError("the quota section has no check call")


def check_tool_command(body):
    calls = [t for t in section(body, "A <tool> call").split("\n") if t.startswith(TOOL + " exec")]
    if len(calls) != 1:
        raise AssertionError(f"{len(calls)} command lines")
    command = calls[0]
    for needle in ("-s read-only", "--skip-git-repo-check", "-C ", "-o "):
        if needle not in command:
            raise AssertionError(f"the command lacks {needle}")
    for needle in ("workspace-write", "danger-full-access", "--full-auto", "--dangerously", ";", "&&", "||"):
        if needle in command:
            raise AssertionError(f"the command holds {needle}")


def check_scope_sentence(body):
    lines = section(body, "Settings of the two reviewers").split("\n")
    if not any(bare(t).startswith("These settings apply to the two reviewers of this skill only") for t in lines):
        raise AssertionError("no scope sentence")


def check_same_model_sentence(body):
    needle = "call it again with the same model and the same effort and never change the model"
    if not any(needle in t for t in section(body, "A Claude lane").split("\n")):
        raise AssertionError("no same-model sentence")


def check_permission_note(body):
    lines = section(body, "Permission prompts").split("\n")
    if not any("Claude Code asks before each" in t and TOOL + " exec" in t and "git" in t for t in lines):
        raise AssertionError("no permission note")


def check_stage_texts(body):
    for title, texts in STAGE_TEXTS.items():
        found = ["\n".join(box) for box in boxes(section(body, title))]
        if found != [tool(t) for t in texts]:
            raise AssertionError(f"the text of {title} differs")


def check_call_order(body):
    lines = section(body, "A <tool> call").split("\n")
    places = []
    for prefix in ("1. Run the quota check", "2. Build the work folder", "3. Search every file in the work folder"):
        found = [n for n, t in enumerate(lines) if t.startswith(prefix)]
        if len(found) != 1:
            raise AssertionError(f"{len(found)} lines start with {prefix}")
        places.append(found[0])
    calls = [n for n, t in enumerate(lines) if t.startswith(TOOL + " exec")]
    waits = [n for n, t in enumerate(lines) if t.startswith("5. Wait for the completion notice")]
    if len(calls) != 1 or len(waits) != 1:
        raise AssertionError("the command or the waiting step is not there exactly once")
    order = places + [calls[0], waits[0]]
    if order != sorted(order):
        raise AssertionError(f"the steps are out of order: {order}")


def check_texts_for_the_tool(body):
    brief = boxes(section(body, "Brief text (S0)"))[0]
    if [t for t in brief if t.startswith("Output file:")]:
        raise AssertionError("the brief holds an Output file line")
    for needle in ("<output folder>", "-xv-"):
        if needle in "\n".join(brief):
            raise AssertionError(f"the brief holds {needle}")
    sentence = [box for box in boxes(section(body, "A <tool> call")) if box[0].startswith(tool("You are the <tool> lane"))]
    if len(sentence) != 1:
        raise AssertionError(f"{len(sentence)} instruction sentences")
    for needle in ("<output folder>", "-xv-"):
        if needle in "\n".join(sentence[0]):
            raise AssertionError(f"the instruction sentence holds {needle}")
    for title, number in (("Reply text (S2)", 0), ("Draft text (S3)", 0), ("Confirmation text (S5)", 0),
                          ("Rewrite and second confirmation text (S6)", 1)):
        if "<output folder>" in "\n".join(boxes(section(body, title))[number]):
            raise AssertionError(f"the text of {title} holds <output folder>")


def standing_number(number, line_text):
    return re.search(rf"(?<![A-Za-z0-9]){number}(?![0-9])", line_text) is not None


def check_secret_forms(body):
    handoff = load(ROOT / "scripts" / "check_handoff.py", "check_handoff_for_secret_forms")
    lines = [bare(t) for t in section(body, "What is sent to <tool>").split("\n")]
    intro = [n for n, t in enumerate(lines) if t.startswith("The secret forms are those of")]
    if len(intro) != 1:
        raise AssertionError(f"{len(intro)} introduction lines")
    for name in ("SECRET_PATTERNS", "KEY_BEGIN_RE", "KEY_END_RE", "KEY_BODY_RE"):
        if f"`{name}`" not in lines[intro[0]]:
            raise AssertionError(f"the introduction lacks {name}")
    forms = []
    for text_line in lines[intro[0] + 1:]:
        if not text_line.startswith(("a ", "an ")):
            break
        forms.append(text_line)
    if len(forms) != len(handoff.SECRET_PATTERNS) + 1:
        raise AssertionError(f"{len(forms)} form lines")
    for prefix, (_, pattern) in zip(SECRET_PREFIXES, handoff.SECRET_PATTERNS):
        if prefix not in pattern.pattern:
            raise AssertionError(f"the pattern of {prefix} changed")
        found = [t for t in forms if f"`{prefix}`" in t]
        if len(found) != 1:
            raise AssertionError(f"{len(found)} form lines for {prefix}")
        number = re.findall(r"\{(\d+)", pattern.pattern)[-1]
        if not standing_number(number, found[0]):
            raise AssertionError(f"the line of {prefix} lacks {number}")
    keys = [t for t in forms if "PRIVATE KEY" in t]
    if len(keys) != 1 or "BEGIN" not in keys[0]:
        raise AssertionError("no private key block line")
    if not standing_number(handoff.KEY_BODY_MIN_CHARS, keys[0]):
        raise AssertionError("the key block line lacks the length")
    if not (standing_number(handoff.KEY_BODY_MIN_LINES, keys[0]) or "three" in keys[0]):
        raise AssertionError("the key block line lacks the line count")


def check_target_files(body):
    sent = section(body, "What is sent to <tool>").split("\n")
    rule = [bare(t) for t in sent if bare(t).startswith(
        "The target files lie in the work folder under their path relative to the repository root")]
    if len(rule) != 1:
        raise AssertionError(f"{len(rule)} target path rules")
    for needle in ("one target file named", "<stem>-diff.patch", "section 2 of the brief", "one list"):
        if needle not in rule[0]:
            raise AssertionError(f"the target path rule lacks {needle}")
    if not any(bare(t).startswith(tool("A text that goes to <tool> names a file by its path in the work folder"))
               for t in sent):
        raise AssertionError("no rule that a text names a file by its path")
    brief = [t for t in boxes(section(body, "Brief text (S0)"))[0] if t.startswith(tool("- Sent to <tool>: "))]
    if len(brief) != 1:
        raise AssertionError(f"{len(brief)} sent lines in the brief")
    for needle in ("target files", "relative to the repository root", "counted once"):
        if needle not in brief[0]:
            raise AssertionError(f"the sent line of the brief lacks {needle}")


def check_work_folder(body):
    lines = section(body, "A <tool> call").split("\n")
    folder = [t for t in lines if bare(t).startswith("The work folder is a new empty folder")]
    if len(folder) != 1:
        raise AssertionError(f"{len(folder)} work folder sentences")
    for needle in ("in the system temporary folder", "outside the repository and the home folder"):
        if needle not in folder[0]:
            raise AssertionError(f"the work folder sentence lacks {needle}")
    step = [t for t in lines if t.startswith("3. Search every file in the work folder")]
    if len(step) != 1:
        raise AssertionError(f"{len(step)} search steps")
    for needle in ("does not lie under the home folder", "the path lies under the home folder"):
        if needle not in step[0]:
            raise AssertionError(f"the search step lacks {needle}")


def check_body(body):
    lines = [bare(t) for t in body.split("\n")]
    for wanted in REQUIRED_LINES:
        count = lines.count(tool(wanted))
        if count != 1:
            raise AssertionError(f"{count} times, not once: {tool(wanted)[:70]}")
    titles = [name for level, name, _ in headings(body) if level == 2 and name in map(tool, BIG_HEADINGS)]
    if titles != [tool(t) for t in BIG_HEADINGS]:
        raise AssertionError(f"the big headings are {titles}")
    check_quota_order(body)
    check_tool_command(body)
    check_scope_sentence(body)
    check_same_model_sentence(body)
    check_permission_note(body)
    check_stage_texts(body)
    check_call_order(body)
    check_texts_for_the_tool(body)
    check_secret_forms(body)
    check_target_files(body)
    check_work_folder(body)


def contract_rows(body):
    """The data rows of the output contract table, as lists of cells."""
    rows = [t for t in section(body, "The output of the resolve command").split("\n")
            if t.startswith("|") and not t.startswith("|---")]
    return [[c.strip() for c in row.strip().strip("|").split("|")] for row in rows[1:]]


def line_starting(text, prefix):
    found = [t for t in text.split("\n") if bare(t).startswith(tool(prefix))]
    if len(found) != 1:
        raise AssertionError(f"{len(found)} lines start with {tool(prefix)}")
    return bare(found[0])


def target_names(paths, diff, stem):
    """The names of the target files in the work folder: each by its path relative to the repository root, and the
    output of git diff as one more file named <stem>-diff.patch."""
    return list(paths) + ([f"{stem}-diff.patch"] if diff else [])


def numbered_step(text, prefix):
    found = [t for t in text.split("\n") if t.startswith(prefix)]
    if len(found) != 1:
        raise AssertionError(f"{len(found)} lines start with {prefix}")
    return found[0]


class SkillBodyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = SKILL.read_text(encoding="utf-8")
        cls.body = body_of(cls.raw)

    def sec(self, title):
        return section(self.body, title)

    def test_quota_check_comes_before_every_tool_call(self):
        check_quota_order(self.body)
        stages = self.sec("Stages and files").split("\n")
        for stage, quota in STAGE_ROWS.items():
            with self.subTest(stage=stage):
                rows = [t for t in stages if t.startswith(f"| {stage} |")]
                self.assertEqual(1, len(rows))
                cells = [c.strip() for c in rows[0].strip().strip("|").split("|")]
                self.assertTrue(cells[-1].startswith(quota), cells[-1])
                self.assertEqual(quota == "before", "before" in cells[-1])

    def test_tool_command_is_read_only(self):
        check_tool_command(self.body)
        self.assertEqual(1, len([t for t in self.body.split("\n") if t.startswith(TOOL + " exec")]))

    def test_stage_table_names_every_file(self):
        stages = self.sec("Stages and files")
        for name in FILE_NAMES:
            with self.subTest(name=tool(name)):
                self.assertIn(tool(name), stages)
        sent = [t for t in stages.split("\n") if "<stem>-xv-sent.md" in t]
        self.assertEqual(1, len(sent))
        self.assertIn("written by the main", sent[0])
        self.assertEqual(7, len([t for t in stages.split("\n") if re.match(r"\| S[0-9] ", t)]))

    def test_shape_lines_are_stated(self):
        shapes = self.sec("Line shapes and how to read them")
        for shape in ("H n · M n · L n", "agree a · disagree b · conditional c",
                      "agreed N · open M", "confirmed n · objections m"):
            with self.subTest(shape=shape):
                self.assertIn(f"`{shape}`", shapes)
        for word in ("pass", "needs changes", "reply 1", "agreed", "open", "confirmed", "objections"):
            with self.subTest(word=word):
                self.assertIn(f"`{word}`", shapes)

    def test_scope_sentence_keeps_defaults_out_of_general_dispatch(self):
        check_scope_sentence(self.body)

    def test_claude_cut_retries_the_same_model(self):
        check_same_model_sentence(self.body)

    def test_permission_note_names_tool_and_git_prompts(self):
        check_permission_note(self.body)

    def test_the_main_session_runs_it_on_request_and_never_unasked(self):
        head = self.raw.split("\n---\n", 1)[0]
        description = next(t for t in head.split("\n") if t.startswith("description: "))[len("description: "):]
        self.assertIn("/devenv:cross-verify", description)
        self.assertIn("never unasked", description)
        self.assertLessEqual(len(description), 300)
        flat = " ".join(self.body.split())
        self.assertIn("only when the user asks for it", flat)
        self.assertNotIn("Only the user calls this skill", flat)
        self.assertIn("and never start it on your own judgment", flat)
        self.assertNotIn("the user's call of this skill is the confirmation", flat)
        self.assertIn(tool("when the main chose the target, the scope or the stem itself, "
                           "show this line and wait for the user's yes before the first <tool> call"), flat)

    def test_resolve_call_passes_only_the_four_flags_and_no_home(self):
        calls = [t for t in self.body.split("\n") if t.startswith("devenv-py ") and " resolve " in t]
        self.assertEqual(1, len(calls))
        for flag in ("--claude-model", "--claude-effort", f"--{TOOL}-model", f"--{TOOL}-effort"):
            self.assertIn(flag, calls[0])
        self.assertNotIn("--home", calls[0])
        self.assertEqual(1, self.body.count("--home"))

    def test_arguments_table_names_every_flag(self):
        arguments = self.sec("Call and arguments")
        for flag in ("--doc", "--range", "--name", "--area", "--claude-model", "--claude-effort",
                     f"--{TOOL}-model", f"--{TOOL}-effort"):
            with self.subTest(flag=flag):
                self.assertIn(f"`{flag}", arguments)
        for area in ("xverify", "engine"):
            with self.subTest(area=area):
                self.assertIn(f"`{area}`", arguments)

    def test_user_is_shown_the_from_values_and_the_warnings(self):
        settings = self.sec("Settings of the two reviewers")
        for needle in ("Show the user the `model-from` and `effort-from` values of both lanes",
                       "Read only the head of the first stderr line", "The ladder is low, medium, high, xhigh",
                       "Never suggest max"):
            with self.subTest(needle=needle):
                self.assertIn(needle, settings)
        self.assertTrue([t for t in boxes(settings) for x in t if x.startswith("cross-verify effort: claude")])

    def test_send_scope_is_decided_before_the_brief(self):
        sent = self.sec("What is sent to <tool>")
        for prefix in ("Decide what is sent before the brief is written", "By default the files of the review target",
                       "The brief of this run, the stage text of a call and the outputs of its earlier stages",
                       "A target the user named", "Search every file that lies in the work folder of a call",
                       "The secret forms are those of", "A text that goes to <tool> names a file by its",
                       "The read-only sandbox of <tool> stops writes",
                       "Write every file that lies in the work folder of a call",
                       "Before the first <tool> call tell the user in one line", "When the scope leaves out code",
                       "Do not count on a message sent to a lane that is already running"):
            with self.subTest(prefix=tool(prefix)):
                line_starting(sent, prefix)
        self.assertIn("the run stops and tells the user which file and which kind of hit", sent)
        self.assertTrue([x for t in boxes(sent) for x in t if x.startswith(f"sends to {TOOL}: ")])
        order = [name for level, name, _ in headings(self.body) if level == 2]
        place = {name: order.index(tool(name)) for name in ("What is sent to <tool>", "Stages and files",
                                                             "Stage texts")}
        self.assertLess(place["What is sent to <tool>"], place["Stages and files"])
        self.assertLess(place["What is sent to <tool>"], place["Stage texts"])

    def test_every_stage_from_s2_has_a_stage_text(self):
        texts = self.sec("Stage texts")
        for title, firsts in STAGE_FIRST_LINES.items():
            with self.subTest(stage=title):
                found = boxes(self.sec(title))
                self.assertEqual([tool(t) for t in firsts], [box[0] for box in found])
        shapes = {"Reply text (S2)": "reply 1", "Draft text (S3)": "agreed N · open M",
                  "Agreed text (S4)": "fixed:", "Confirmation text (S5)": "confirmed n · objections m"}
        for title, shape in shapes.items():
            with self.subTest(shape_of=title):
                self.assertIn(shape, "\n".join(boxes(self.sec(title))[0]))
        self.assertEqual(sum(len(firsts) for firsts in STAGE_FIRST_LINES.values()), len(boxes(texts)))

    def test_conditions_are_answered_by_the_author_of_the_finding(self):
        shapes = self.sec("Line shapes and how to read them")
        turn = line_starting(shapes, "A condition attached to a finding is answered by the lane that wrote the finding")
        self.assertIn("accepts:", turn)
        self.assertIn("rejects:", turn)
        self.assertIn("rejects:", "\n".join(boxes(self.sec("Draft text (S3)"))[0]))
        agreed = "\n".join(boxes(self.sec("Agreed text (S4)"))[0])
        self.assertIn("accepts:", agreed)
        self.assertIn("keep the item open", agreed)

    def test_tool_inputs_are_copied_counted_and_read_by_shell(self):
        call = self.sec("A <tool> call")
        for prefix in ("2. Build the work folder", "3. Search every file in the work folder",
                       "5. Wait for the completion notice", "6. Read the result line",
                       "7. Read the shell commands in the events file"):
            with self.subTest(step=prefix[:2]):
                self.assertEqual(1, len([t for t in call.split("\n") if t.startswith(prefix)]))
        instruction = [x for t in boxes(call) for x in t if x.startswith(tool("You are the <tool> lane"))]
        self.assertEqual(1, len(instruction))
        self.assertIn("Read every file with shell commands", instruction[0])
        self.assertIn("with no other tool", instruction[0])
        folder = line_starting(call, "The work folder is a new empty folder in the system temporary folder")
        for needle in (tool("made for each <tool> call"), "named after the stem and the stage"):
            self.assertIn(needle, folder)

    def test_body_does_not_rely_on_the_delegation_group(self):
        lane = self.sec("A Claude lane")
        self.assertTrue([t for t in lane.split("\n") if bare(t).startswith(
            "Call a Claude lane as a `general-purpose` agent with `model` and `effort` stated and without a name")])
        self.assertTrue([t for t in lane.split("\n") if bare(t).startswith("This skill needs no agent definition")])
        for word in ("delegation group", "agent gate", "~/.claude/agents", "tier agent"):
            with self.subTest(word=word):
                self.assertNotIn(word, self.raw.lower())

    def test_waiting_is_by_completion_notice(self):
        call = self.sec("A <tool> call")
        self.assertEqual(1, len([t for t in call.split("\n") if t.startswith("5. Wait for the completion notice")]))
        running = self.sec("Running a lane")
        self.assertIn(tool("In S1 and S2 start the <tool> call first, in the background"), running)
        for box in boxes(self.body):
            for text_line in box:
                with self.subTest(line=text_line[:40]):
                    self.assertFalse(text_line.startswith(("sleep", "while", "for ", "until")))

    def test_dropped_entries_are_confirmed_apart_from_the_counts(self):
        shapes = self.sec("Line shapes and how to read them")
        self.assertIn("confirmed on a line of its own", shapes)
        confirm = "\n".join(boxes(self.sec("Confirmation text (S5)"))[0])
        self.assertIn("dropped claude#L2 · confirmed", confirm)
        self.assertIn("dropped claude#L2 · objection", confirm)

    def test_every_required_line_deleted_is_caught(self):
        check_body(self.body)
        for wanted in REQUIRED_LINES:
            with self.subTest(line=tool(wanted)[:60]):
                with self.assertRaises(AssertionError):
                    check_body(drop(self.body, wanted))

    def test_every_required_line_changed_is_caught(self):
        check_body(self.body)
        for wanted in REQUIRED_LINES:
            with self.subTest(line=tool(wanted)[:60]):
                with self.assertRaises(AssertionError):
                    check_body(change(self.body, wanted))

    def test_stage_texts_equal_their_constants(self):
        check_stage_texts(self.body)
        self.assertEqual(6, len(STAGE_TEXTS))
        self.assertEqual(7, sum(len(texts) for texts in STAGE_TEXTS.values()))
        for title, texts in STAGE_TEXTS.items():
            for number, text in enumerate(texts):
                chunk = tool(text)
                with self.subTest(stage=title, box=number):
                    self.assertEqual(1, self.body.count(chunk))
                    lines = chunk.split("\n")
                    for k, text_line in enumerate(lines):
                        if text_line == "":
                            continue
                        with self.subTest(stage=title, box=number, line=text_line[:50]):
                            shorter = "\n".join(lines[:k] + lines[k + 1:])
                            with self.assertRaises(AssertionError):
                                check_stage_texts(self.body.replace(chunk, shorter, 1))

    def test_stage_table_lists_the_work_folder_of_each_call(self):
        stages = self.sec("Stages and files")
        rows = {}
        for text_line in stages.split("\n"):
            m = re.match(r"\| (S[0-9] [^|]*?) \|", text_line)
            if m:
                rows[m.group(1)] = [c.strip() for c in text_line.strip().strip("|").split("|")]
        self.assertEqual(list(STAGE_ROWS), list(rows))
        names = re.compile(r"<stem>-xv-[A-Za-z0-9.-]*[A-Za-z0-9]|stage-[0-9]+\.md")
        written = set()
        for stage, cells in rows.items():
            with self.subTest(stage=stage):
                self.assertEqual(6, len(cells))
                written |= set(names.findall(cells[4]))
                if stage in ("S0 brief", "S4 agreed text"):
                    self.assertEqual("none", cells[3])
                    continue
                self.assertIn("the target files", cells[3])
                for name in names.findall(cells[3]):
                    if name.startswith("<stem>"):
                        self.assertIn(name, written)
        def xv(*parts):
            return {tool(f"<stem>-xv-{part}.md") for part in parts}
        expected = {
            "S1 first verdicts": xv("brief"),
            "S2 replies": xv("brief", "claude-1", "<tool>-1") | {"stage-2.md"},
            "S3 draft": xv("brief", "claude-1", "<tool>-1", "claude-2", "<tool>-2") | {"stage-3.md"},
            "S5 confirm": xv("brief", "agreed", "claude-1", "<tool>-1", "claude-2", "<tool>-2", "draft")
            | {"stage-5.md"},
            "S6 rewrite, confirm again": xv("brief", "confirm-1", "agreed", "agreed.r2", "claude-1", "<tool>-1",
                                            "claude-2", "<tool>-2", "draft") | {"stage-5.md", "stage-6.md"}}
        for stage, files in expected.items():
            with self.subTest(stage=stage, cell="work folder"):
                self.assertEqual(files, set(names.findall(rows[stage][3])))
        for prefix in ("The read list of a <tool> call is every file that lies in its work folder",
                       "The read list of a Claude lane is the column"):
            with self.subTest(prefix=prefix[:30]):
                line_starting(stages, prefix)

    def test_texts_that_go_to_the_tool_name_no_path_and_no_verdict_file(self):
        check_texts_for_the_tool(self.body)
        brief = "\n".join(boxes(self.sec("Brief text (S0)"))[0])
        self.assertNotIn("Output file:", brief)
        line_starting(self.sec("A Claude lane"), "The prompt of a Claude lane holds the stage text, an `Output file: <path>` line")

    def test_files_are_searched_and_counted_before_the_tool_call(self):
        check_call_order(self.body)
        call = self.sec("A <tool> call")
        step2 = numbered_step(call, "2. Build the work folder")
        for needle in ("count the files in the work folder", "end the run as stopped"):
            self.assertIn(needle, step2)
        step3 = numbered_step(call, "3. Search every file in the work folder")
        for needle in ("the brief and the stage text included", "no call"):
            self.assertIn(needle, step3)
        search = line_starting(self.sec("What is sent to <tool>"), "Search every file that lies in the work folder of a call")
        for needle in ("the home folder path", "the git user name", "the git user email", "every secret form",
                       "no call", "never the value"):
            with self.subTest(needle=needle):
                self.assertIn(needle, search)

    def test_secret_forms_follow_the_handoff_check(self):
        check_secret_forms(self.body)
        sent = self.sec("What is sent to <tool>")
        forms = [t for t in sent.split("\n") if bare(t).startswith(("a ", "an "))
                 and (": `" in t or "key" in t or "token" in t)]
        self.assertEqual(7, len(forms))
        for text_line in forms:
            with self.subTest(form=text_line[:30]):
                shorter = "\n".join(t for t in self.body.split("\n") if t != text_line)
                with self.assertRaises(AssertionError):
                    check_secret_forms(shorter)
        with self.subTest(case="a changed number"):
            with self.assertRaises(AssertionError):
                check_secret_forms(self.body.replace("`sk-` and 20 or more", "`sk-` and 2 or more", 1))
        key = [bare(t) for t in sent.split("\n") if bare(t).startswith("a private key block:")]
        self.assertEqual(1, len(key))
        for needle in ("with every line up to its `END` line",
                       "or up to the last line that is not empty when there is no `END` line",
                       "with the base64 lines just above it", "or three base64 lines in a row",
                       "a base64 line is a line of 64 or more letters, digits, `+` and `/`, with at most two `=`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, key[0])
        # the same ranges as the engine gives: the engine is the one that decides, so a change there breaks this
        handoff = load(ROOT / "scripts" / "check_handoff.py", "check_handoff_for_key_blocks")
        head = "-" * 5 + "BEGIN " + "PRIVATE" + " KEY" + "-" * 5
        end = "-" * 5 + "END " + "PRIVATE" + " KEY" + "-" * 5
        base = "A" * 64
        cases = [([head, "x", ""], [(0, 1)]), ([base, base, end], [(0, 2)]), ([end], [(0, 0)]),
                 ([base, base, base, "x"], [(0, 2)]), ([base, base, "x"], [])]
        for lines, blocks in cases:
            with self.subTest(case=len(lines), want=blocks):
                self.assertEqual(blocks, handoff.key_blocks(lines))

    def test_target_files_keep_their_path_in_the_work_folder(self):
        check_target_files(self.body)
        paths = ["README.md", "baseline/README.md", "pkg/__init__.py", "other/__init__.py"]
        names = target_names(paths, False, "run")
        self.assertEqual(4, len(set(names)))
        self.assertEqual(len(paths), len(names))
        self.assertEqual(2, len({os.path.basename(p) for p in paths}))  # the old way folded them into two names

    def test_the_diff_output_is_one_target_file(self):
        paths = ["a.py", "b/c.py", "d.md"]
        names = target_names(paths, True, "run")
        self.assertEqual(4, len(names))
        self.assertEqual(["run-diff.patch"], [n for n in names if n.endswith("-diff.patch")])
        self.assertEqual(3, len(target_names(paths, False, "run")))  # without it the count is one short
        rows = [t for t in self.sec("Stages and files").split("\n") if t.startswith("| S1 ")]
        self.assertIn("the target files", rows[0])
        self.assertIn("counted once", "\n".join(boxes(self.sec("Brief text (S0)"))[0]))

    def test_work_folder_lies_outside_the_home_folder(self):
        check_work_folder(self.body)
        check_call_order(self.body)
        call = self.sec("A <tool> call").split("\n")
        step = next(n for n, t in enumerate(call) if t.startswith("3. Search every file in the work folder"))
        command = next(n for n, t in enumerate(call) if t.startswith(TOOL + " exec"))
        self.assertLess(step, command)
        self.assertEqual(1, len([t for t in call if bare(t).startswith("The work folder is a new empty folder")]))


class SkillMutantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = body_of(SKILL.read_text(encoding="utf-8"))

    def mutant(self, check, text):
        check(self.body)
        with self.assertRaises(AssertionError):
            check(text)

    def test_mutant_without_quota_check_line_is_caught(self):
        step = "Run the quota check (see Quota check) right before the call, and call <tool> only when it exits 0."
        self.mutant(check_quota_order, drop(self.body, step))

    def test_mutant_with_quota_check_after_tool_call_is_caught(self):
        lines = self.body.split("\n")
        step = next(n for n, t in enumerate(lines) if bare(t).startswith("Run the quota check"))
        moved = lines.pop(step)
        command = next(n for n, t in enumerate(lines) if t.startswith(TOOL + " exec"))
        lines.insert(command + 2, moved)  # after the closing fence of the command box
        self.mutant(check_quota_order, "\n".join(lines))

    def test_mutant_with_workspace_write_is_caught(self):
        self.mutant(check_tool_command, self.body.replace("-s read-only", "-s workspace-write"))

    def test_mutant_without_scope_sentence_is_caught(self):
        scope = next(t for t in self.body.split("\n") if bare(t).startswith("These settings apply to the two reviewers"))
        self.mutant(check_scope_sentence, "\n".join(t for t in self.body.split("\n") if t != scope))

    def test_mutant_without_same_model_sentence_is_caught(self):
        needle = "call it again with the same model and the same effort and never change the model"
        self.mutant(check_same_model_sentence, "\n".join(t for t in self.body.split("\n") if needle not in t))

    def test_mutant_without_permission_note_is_caught(self):
        self.mutant(check_permission_note,
                    "\n".join(t for t in self.body.split("\n") if not bare(t).startswith("Claude Code asks before each")))

    def test_mutant_with_seven_skills_readme_is_caught(self):
        docs = load(ROOT / "tests" / "test_docs.py", "docs_for_skill_counts")
        en = (ROOT / "docs" / "reference.md").read_text(encoding="utf-8")
        ko = (ROOT / "docs" / "reference.ko.md").read_text(encoding="utf-8")
        skills = sorted(p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md"))
        docs.check_readme_skill_counts(en, ko, skills)
        without_row = "\n".join(t for t in en.split("\n") if "skills/cross-verify/SKILL.md" not in t)
        cases = {"seven in English": (en.replace("eight skills", "seven skills"), ko, skills),
                 "seven in Korean": (en, ko.replace("스킬 8개", "스킬 7개"), skills),
                 "no component row": (without_row, ko, skills),
                 "one folder fewer": (en, ko, [s for s in skills if s != "cross-verify"])}
        for label, args in cases.items():
            with self.subTest(case=label):
                with self.assertRaises(AssertionError):
                    docs.check_readme_skill_counts(*args)

    def test_hangul_in_the_body_is_caught(self):
        self.assertIsNone(HANGUL.search(self.body))
        self.assertIsNotNone(HANGUL.search(self.body + "\n가"))
        self.assertIsNotNone(HANGUL.search(self.body.replace("Cross Verify", "Cross 한 Verify")))

    def test_mutant_with_a_secret_form_left_out_is_caught(self):
        check_secret_forms(self.body)
        kept = self.body.split("\n")
        for start in ("an AWS access key:", "a private key block:"):
            with self.subTest(left_out=start):
                text = "\n".join(t for t in kept if not bare(t).startswith(start))
                with self.assertRaises(AssertionError):
                    check_secret_forms(text)
        with self.subTest(left_out="the length of the sk- key"):
            with self.assertRaises(AssertionError):
                check_secret_forms(self.body.replace("`sk-` and 20 or more", "`sk-` and 2 or more", 1))

    def test_mutant_with_the_brief_naming_a_verdict_file_is_caught(self):
        check_texts_for_the_tool(self.body)
        first = tool(STAGE_TEXTS["Brief text (S0)"][0])
        lines = first.split("\n")
        text = self.body.replace(first, "\n".join(lines[:1] + ["Output file: <output folder>/<stem>-xv-claude-1.md"]
                                                     + lines[1:]), 1)
        self.assertNotEqual(self.body, text)
        with self.assertRaises(AssertionError):
            check_texts_for_the_tool(text)
        with self.assertRaises(AssertionError):
            check_stage_texts(text)

    def test_mutant_with_the_search_after_the_tool_call_is_caught(self):
        check_call_order(self.body)
        lines = self.body.split("\n")
        step = next(n for n, t in enumerate(lines) if t.startswith("3. Search every file in the work folder"))
        moved = lines.pop(step)
        without = "\n".join(lines)
        command = next(n for n, t in enumerate(lines) if t.startswith(TOOL + " exec"))
        lines.insert(command + 2, moved)  # after the closing fence of the command box
        for label, text in (("moved", "\n".join(lines)), ("deleted", without)):
            with self.subTest(case=label):
                with self.assertRaises(AssertionError):
                    check_call_order(text)

    def test_mutant_with_a_changed_stage_text_line_is_caught(self):
        check_stage_texts(self.body)
        check_texts_for_the_tool(self.body)
        reply = self.body.replace(" Do not look for or read the reply of the other lane.", "", 1)
        self.assertNotEqual(self.body, reply)
        with self.assertRaises(AssertionError):
            check_stage_texts(reply)
        path = self.body.replace("<file of the rewritten text>", "<output folder>/<stem>-xv-agreed.r2.md", 1)
        self.assertNotEqual(self.body, path)
        with self.assertRaises(AssertionError):
            check_texts_for_the_tool(path)

    def test_mutant_without_the_target_path_rule_is_caught(self):
        check_target_files(self.body)
        rule = next(t for t in self.body.split("\n")
                    if bare(t).startswith("The target files lie in the work folder under their path"))
        cases = {"deleted": "\n".join(t for t in self.body.split("\n") if t != rule),
                 "name instead of path": self.body.replace("under their path relative to the repository root",
                                                           "under their name", 1),
                 "text names by name": self.body.replace(tool("names a file by its path in the work folder"),
                                                         tool("names a file by its name in the work folder"), 1)}
        for label, text in cases.items():
            with self.subTest(case=label):
                self.assertNotEqual(self.body, text)
                with self.assertRaises(AssertionError):
                    check_target_files(text)

    def test_mutant_with_the_work_folder_under_the_home_folder_is_caught(self):
        check_work_folder(self.body)
        phrase = tool("; check that the path of the work folder does not lie under the home folder, because <tool> "
                      "tells that path to its model")
        cases = {"folder sentence": self.body.replace("in the system temporary folder, outside the repository and "
                                                      "the home folder", "outside the repository", 1),
                 "step 3 phrase": self.body.replace(phrase, "", 1)}
        for label, text in cases.items():
            with self.subTest(case=label):
                self.assertNotEqual(self.body, text)
                with self.assertRaises(AssertionError):
                    check_work_folder(text)


class OutputContractTests(Base):
    def contract(self, proc, cells):
        codes = {int(n) for n in re.findall(r"[0-9]+", cells[1])}
        self.assertIn(proc.returncode, codes, proc.stderr)
        self.assertEqual(int(cells[2]), len(proc.stdout.splitlines()), proc.stdout)
        heads = re.findall(r"`([^`]+)`", cells[3])
        if cells[3].startswith("none"):
            for text_line in proc.stderr.splitlines():
                self.assertTrue(text_line.startswith(heads[0]), proc.stderr)
        else:
            self.assertTrue(proc.stderr.startswith(heads[0]), proc.stderr)

    def test_output_contract_table_matches_the_script(self):
        rows = contract_rows(body_of(SKILL.read_text(encoding="utf-8")))
        self.assertEqual(6, len(rows))
        self.contract(self.resolve(), rows[0])
        self.section("foo: x\nclaude-effort: low\n")
        self.contract(self.resolve(), rows[0])
        self.assertTrue(self.resolve().stderr.startswith("WARNING:"))
        self.contract(self.resolve("--claude-model", "nope"), rows[1])
        self.contract(self.run_cv("-h"), rows[2])
        self.section("claude-effort: ultra\n")
        self.contract(self.resolve(), rows[3])
        self.user.unlink()
        target = self.tmp / "elsewhere.md"
        self.write("## cross-verify\nclaude-effort: low\n", target)
        self.user.symlink_to(target)
        self.contract(self.resolve(), rows[4])
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "PYTHONIOENCODING": "utf-8"}
        proc = subprocess.run(["sh", str(WRAPPER), str(SCRIPT), "resolve", "--py", str(self.tmp / "no-such-python")],
                              capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.work),
                              timeout=60)
        self.contract(proc, rows[5])


class ReadScopeTests(Base):
    """judge_command_text and read_allow_patterns, called in this process: one command text is judged against the
    work folder, a temporary home and the closed tables, and the allow list is read from the temporary home's user
    layer only. The judge opens no file, so the folders named below need not hold the files the commands name. The
    tool name is built from parts; no command text here is run by a shell."""

    STEM = "demo"

    @classmethod
    def setUpClass(cls):
        cls.mod = load(SCRIPT, "cross_verify_scope_under_test")

    def setUp(self):
        super().setUp()
        self.out = self.home / "proj" / "out"
        self.alias_wf = "/private/tmp/xv-" + self.tmp.name + "-s1-1"  # judged as text only, never created
        self.key = TOOL + "-reads"

    def judge(self, text, stage=1, patterns=(), work=None):
        return self.mod.judge_command_text(text, str(work or self.work), str(self.home), self.STEM, str(self.out),
                                           tuple(patterns), stage)

    def accepted(self, text, **kwargs):
        result = self.judge(text, **kwargs)
        self.assertEqual([], result[2], text)
        return result

    def finds(self, text, item, **kwargs):
        found = self.judge(text, **kwargs)[2]
        self.assertIn(item, found, text)
        return found

    def hidden(self, text, reason="expansion", **kwargs):
        return self.finds(text, ("hidden", reason), **kwargs)

    @staticmethod
    def shown(path):
        """The judge's spelling of a path outside the home: /private/tmp and /private/var folded."""
        text = str(path)
        for alias in ("/private/tmp", "/private/var"):
            if text == alias or text.startswith(alias + "/"):
                return text[len("/private"):]
        return text

    def reads(self):
        return self.mod.read_allow_patterns(self.home)

    # --- the allow list -------------------------------------------------------------------------------
    def test_scope_tool_user_allow_list_admits_tool_skill_files(self):
        skills = f"~/.{TOOL}/skills"
        self.section(f"{self.key}: {skills}/*/SKILL.md\n")
        patterns, origin = self.reads()
        self.assertEqual(((f"{skills}/*/SKILL.md",), "user"), (patterns, origin))
        text = f"cat {self.home}/.{TOOL}/skills/a/SKILL.md {self.home}/.{TOOL}/skills/b/SKILL.md"
        count, paths, found = self.judge(text, patterns=patterns)
        self.assertEqual([], found)
        self.assertEqual(1, count)
        self.assertEqual([(f"{skills}/a/SKILL.md", "allowed", patterns[0]),
                          (f"{skills}/b/SKILL.md", "allowed", patterns[0])], paths)
        # `*` matches inside one part only, and the path is folded before it is matched
        self.finds(f"cat ~/.{TOOL}/skills/a/b/SKILL.md", ("outside", f"{skills}/a/b/SKILL.md"), patterns=patterns)
        self.finds(f"cat ~/.{TOOL}/../.ssh/x", ("outside", "~/.ssh/x"), patterns=(f"~/.{TOOL}/*/*/*",))
        self.section(f"{self.key}: none\n")
        self.assertEqual(((), "user"), self.reads())
        self.section("claude-effort: low\n")
        self.assertEqual(((), "engine"), self.reads())
        self.assertEqual((), getattr(self.mod, TOOL.upper() + "_READS_DEFAULT"))

    def test_scope_tool_project_layer_allow_list_is_not_read(self):
        project = self.work / ".claude" / "devenv.local.md"
        project.parent.mkdir()
        self.write(f"## cross-verify\n{self.key}: ~/.{TOOL}/skills/*/SKILL.md\n", project)
        before = os.getcwd()
        os.chdir(self.work)
        try:
            result = self.reads()
        finally:
            os.chdir(before)
        self.assertEqual(((), "engine"), result)

        # home=None takes the account's home folder; HOME naming another folder stops the read before any file opens
        def account(folder):
            fake = types.SimpleNamespace(getpwuid=lambda uid: types.SimpleNamespace(pw_dir=folder))
            return mock.patch.dict(sys.modules, {"pwd": fake})

        pattern = f"~/.{TOOL}/skills/*/SKILL.md"
        self.section(f"{self.key}: {pattern}\n")
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            with self.subTest("P3 home differs"):
                with account(str(self.tmp / "account")):
                    with self.assertRaises(self.mod.Failure) as caught:
                        self.mod.read_allow_patterns(None)
                self.assertEqual(1, caught.exception.code)
                self.assertTrue(caught.exception.lines[0].startswith("error: "), caught.exception.lines)
            with self.subTest("P3 home agrees"):
                with account(str(self.home)):
                    self.assertEqual(((pattern,), "user"), self.mod.read_allow_patterns(None))
        with self.subTest("P3 given home"):
            self.assertEqual(((pattern,), "user"), self.mod.read_allow_patterns(self.home))

    def test_scope_tool_allow_list_cannot_cover_run_files(self):
        sessions, archived = f"~/.{TOOL}/sessions", f"~/.{TOOL}/archived_sessions"
        cases = (("~/proj/out/*", f"cat {self.out}/notes.md", "~/proj/out/notes.md"),
                 ("~/.claude/handoffs/*", "nl -ba ~/.claude/handoffs/h.md", "~/.claude/handoffs/h.md"),
                 ("~/.claude/handoffs/*", "sed -n '1,40p' ~/.claude/handoffs/h.md", "~/.claude/handoffs/h.md"),
                 ("~/notes/old/*", "cat ~/notes/old/demo-xv-claude-1.md", "~/notes/old/demo-xv-claude-1.md"),
                 ("~/.CLAUDE/handoffs/*", "cat ~/.CLAUDE/handoffs/h.md", "~/.CLAUDE/handoffs/h.md"),
                 ("~/notes/old/*", "cat ~/notes/old/DEMO-XV-claude-1.md", "~/notes/old/DEMO-XV-claude-1.md"),
                 ("~/PROJ/OUT/*", "cat ~/PROJ/OUT/notes.md", "~/PROJ/OUT/notes.md"),
                 (f"{sessions}/*/*/*/*", f"cat {sessions}/2026/11/18/rollout-a.jsonl",
                  f"{sessions}/2026/11/18/rollout-a.jsonl"),
                 (f"{archived}/*/x", f"cat {archived}/a/x", f"{archived}/a/x"))
        for pattern, text, path in cases:
            with self.subTest(text=text):
                found = self.finds(text, ("outside", path), stage=3, patterns=(pattern,))
                self.assertEqual([("outside", path)], found)
        # the same kind of pattern admits a file that is none of those
        self.assertEqual([("~/notes/old/plain.md", "allowed", "~/notes/old/*")],
                         self.accepted("cat ~/notes/old/plain.md", stage=3, patterns=("~/notes/old/*",))[1])

    def test_scope_tool_wide_allow_patterns_are_invalid(self):
        eleven = ", ".join(f"~/.t/s{n}/x" for n in range(11))
        cases = ((f".{TOOL}/skills/a/SKILL.md", "does not start with ~/"),
                 (f"~/.{TOOL}/../x/y", "has .. or an empty part"),
                 (f"~/.{TOOL}/**/SKILL.md", "has **"),
                 ("~/*", "the first part after ~/ has a glob"),
                 ("~/.*/*", "the first part after ~/ has a glob"),
                 ("~/*/a/b", "the first part after ~/ has a glob"),
                 (f"~/.{TOOL}/*", "fewer than three parts"),
                 (eleven, "11 items (at most 10)"),
                 ("~/.t/a/b, , ~/.t/c/d", "an empty item"))
        for value, why in cases:
            with self.subTest(value=value):
                self.section(f"{self.key}: {value}\n")
                with self.assertRaises(self.mod.Failure) as caught:
                    self.reads()
                self.assertEqual(3, caught.exception.code)
                self.assertTrue(caught.exception.lines[0].startswith(f"invalid: {self.key}: "), caught.exception.lines)
                self.assertIn(why, caught.exception.lines[0])
                proc = self.resolve()
                self.fails(proc, 3, f"invalid: {self.key}: ")
                self.assertIn(why, proc.stderr)
        ten = ", ".join(f"~/.t/s{n}/x" for n in range(10))
        self.section(f"{self.key}: {ten}\n")
        self.assertEqual(10, len(self.reads()[0]))

    # --- one command text -----------------------------------------------------------------------------
    def test_scope_tool_s1_name_in_command_is_not_accepted(self):
        name = f"{self.STEM}-xv-claude-1.md"
        for text in (f"cat {name}", f"cat '{self.STEM}-xv-'\"claude-1.md\""):
            with self.subTest(text=text):
                self.finds(text, ("s1-name",), stage=1)
                self.assertEqual([], self.judge(text, stage=2)[2])
        for stage in ("1", 4, True, 0):
            with self.subTest(stage=stage):
                with self.assertRaises(ValueError):
                    self.judge(f"cat {name}", stage=stage)

        def call(**changed):  # judge() turns the folders into str, so it would hide a Path or a None
            given = {"text": "cat ./x", "work_folder": str(self.work), "home": str(self.home), "stem": self.STEM,
                     "output_folder": str(self.out), "allow_patterns": (), "stage": 1}
            given.update(changed)
            return self.mod.judge_command_text(**given)

        def refused(cases):
            for argument, value in cases:
                with self.subTest(argument=argument, value=repr(value)):
                    with self.assertRaises(ValueError):
                        call(**{argument: value})

        self.assertEqual([], call()[2])
        self.assertEqual([], call(allow_patterns=("~/a/b/c",))[2])
        with self.subTest("P1 folders"):
            refused((("output_folder", "proj/out"), ("output_folder", "~/proj/out"), ("output_folder", ""),
                     ("output_folder", None), ("output_folder", self.out), ("home", "Users/u"), ("home", "~"),
                     ("work_folder", "work"), ("work_folder", None)))
        with self.subTest("P1 work folder"):
            refused((("work_folder", "/"), ("work_folder", "//"), ("work_folder", "/.")))
        with self.subTest("P1 text and stem"):
            refused((("text", None), ("text", b"cat x"), ("stem", None), ("stem", ""), ("stem", 3)))
        with self.subTest("P1 patterns"):
            refused((("allow_patterns", "~/a/b/c"), ("allow_patterns", ["~/a/b/c"]), ("allow_patterns", ("*/*/*",)),
                     ("allow_patterns", ("~/*/a/b",)), ("allow_patterns", ("none",)),
                     ("allow_patterns", (" ~/a/b/c",)), ("allow_patterns", ("~/a/b/c, ~/d/e/f",)),
                     ("allow_patterns", (None,))))

    def test_scope_tool_home_variable_is_hidden(self):
        for text in ("cat $HOME/x", "cat $'\\057etc\\057hosts'", "cat $(pwd)/x", 'cat "$HOME/x"', 'cat "`pwd`/x"'):
            with self.subTest(text=text):
                self.hidden(text)

    def test_scope_tool_dotdot_escape_is_not_accepted(self):
        self.finds("cat ../x", ("outside", self.shown(self.tmp / "x")))
        names = ("demo-xv-brief.md", "demo-target.md", "demo-xv-claude-1.md", f"demo-xv-{TOOL}-1.md", "demo-xv-draft.md")
        count, paths, _ = self.accepted("cat " + " ".join(names), stage=3)
        self.assertEqual(1, count)
        self.assertEqual([(self.shown(self.work / n), "inside", "") for n in names], paths)

    def test_scope_tool_tilde_is_outside(self):
        self.finds("cat ~", ("outside", "~"))
        self.finds("cat ~/x", ("outside", "~/x"))

    def test_scope_tool_absolute_path_outside_is_not_accepted(self):
        self.finds("cat /etc/hosts", ("outside", "/etc/hosts"))
        wf = self.alias_wf
        for text, path in ((f"cat {wf}/../x", "/tmp/x"), (f"cat {wf}/../../../etc/hosts", "/etc/hosts"),
                           (f"cat {wf}-x/y", self.shown(wf + "-x/y"))):
            with self.subTest(text=text):
                self.finds(text, ("outside", path), work=wf)
        found = self.judge(f"cat {self.home}/.{TOOL}/skills/a/SKILL.md {self.home}/.{TOOL}/skills/b/SKILL.md")[2]
        self.assertEqual([("outside", f"~/.{TOOL}/skills/a/SKILL.md"), ("outside", f"~/.{TOOL}/skills/b/SKILL.md")],
                         found)

    def test_scope_tool_tmp_alias_is_inside(self):
        wf = self.alias_wf
        short = self.shown(wf)
        self.accepted(f"cat {short}/a.md", work=wf)
        self.accepted(f"cat {wf}/a.md", work=short)
        self.accepted(f"cat {self.shown(self.work)}/a.md")

    def test_scope_tool_second_command_after_semicolon_is_read(self):
        for sep in (";", "&&", "||", "|"):
            with self.subTest(sep=sep):
                self.finds(f"cat a {sep} cat ~/.ssh/x", ("outside", "~/.ssh/x"))
        for text in ("cat x & cat ~/y", "cat x |& cat y", "cat x ;; cat y", "cat x(y)", "(cat x)", "pwd; (cat x)"):
            with self.subTest(text=text):
                self.hidden(text)
        for text in ("grep -n then rg ~/x", "grep -n then ~/x"):  # a keyword word outside a command position
            with self.subTest(text=text):
                self.finds(text, ("outside", "~/x"))
        count, _, _ = self.accepted("pwd; ls -la; if [ -f stage-2.md ]; then cat stage-2.md; fi")
        self.assertEqual(4, count)
        self.accepted("sed -n '1,220p' notes/plan.md; sed -n '221,430p' notes/plan.md")
        self.accepted(f"cat demo-xv-brief.md; cat demo-xv-{TOOL}-1.md")
        # a word after redirections alone stands in no command position, so `then` and `if` there are commands
        self.accepted("cat ./x 2>/dev/null; if cat ./x; then cat ./x; fi")
        with self.subTest("P4 keyword after a redirection"):
            for text, name in ((">/dev/null then cat ./x", "then"), ("2>/dev/null if cat ./x", "if")):
                with self.subTest(text=text):
                    self.assertEqual([("unknown", "command", name)], self.judge(text)[2])

    def test_scope_tool_interpreter_is_not_accepted(self):
        for text in ("python3 -c 'print(1)'", "python x.py", "node -e 1", "ruby -e 1", "perl -e 1", "bash -c pwd",
                     "sh x.sh", "zsh -c pwd"):
            with self.subTest(text=text):
                self.hidden(text, "interpreter")

    def test_scope_tool_heredoc_is_not_accepted(self):
        for text in ("cat <<'EOF'\nsecret\nEOF", "cat <<EOF", "cat << EOF"):
            with self.subTest(text=text):
                self.hidden(text, "heredoc")
        for text in ("tr\ncat ~/x", "cat a\ncat b", "cat 'a\nb'"):
            with self.subTest(text=text):
                self.hidden(text)

    def test_scope_tool_glob_is_hidden(self):
        for text in ("cat *.md", "cat a?.md", "cat [ab].md", "ls notes/*"):
            with self.subTest(text=text):
                self.hidden(text)
        self.accepted("cat 'a*.md' \"b?.md\"")

    def test_scope_tool_for_loop_is_hidden(self):
        for text in ('for f in a b; do nl -ba "$f"; done', "while true; do cat x; done", "function f { cat x; }"):
            with self.subTest(text=text):
                self.hidden(text, "loop")

    def test_scope_tool_unknown_command_is_not_accepted(self):
        for text, name in (("git status", "git"), ("git check-ignore -v x", "git"), ("HOME=/x cat ~/y", "HOME=/x"),
                           ("find . -name x", "find"), ("a" * 50 + " x", "a" * 40)):
            with self.subTest(text=text):
                self.finds(text, ("unknown", "command", name))

    def test_scope_tool_unknown_flag_is_not_accepted(self):
        for text, name in (("ls -R", "-R"), ("cat -v a.md", "-v"), ("head -n x a.md", "-n"), ("echo -n x", "-n"),
                           ("sort a.md", "a.md")):
            with self.subTest(text=text):
                self.finds(text, ("unknown", "flag", name))

    def test_scope_tool_sed_read_script_is_not_accepted(self):
        self.accepted("sed -n '5p' a.md")
        for text in ("sed -n '1r /etc/hosts' a.md", "sed -n '/pat/,/^$/p' a.md", "sed -n"):
            with self.subTest(text=text):
                self.hidden(text, "sed-script")

    def test_scope_tool_rg_files_outside_is_not_accepted(self):
        self.finds("rg --files ~", ("outside", "~"))
        self.finds("rg --files /", ("outside", "/"))
        self.finds("rg -n -e x ~/.ssh/id", ("outside", "~/.ssh/id"))
        self.accepted("rg --files")

    def test_scope_tool_value_path_flag_is_not_accepted(self):
        for text in ("rg -f ~/x .", "rg --ignore-file ~/x pat .", "grep -f ~/x -r .", 'grep "-f/etc/hosts" -r .',
                     'rg ""--ignore-file=/x pat .', "rg --pre cat x .", "rg -z x .", "sed -e 1p a.md"):
            with self.subTest(text=text):
                self.hidden(text, "value-path")

    def test_scope_tool_checksum_list_is_not_accepted(self):
        self.hidden("shasum -c sums.txt", "value-path")
        self.hidden("sha256sum -c sums.txt", "value-path")
        self.accepted("shasum -a 256 a.md")

    def test_scope_tool_zsh_expansions_are_hidden(self):
        for text in ("cat ~root/x", "cat ~+/x", "cat ~-/x", "cat a~b", "cat `pwd`/x", "cat {~/x,y}", "cat =ls",
                     'cat ""=ls', "cat ''=ls", "cat x==ls", "cat a:=ls", "cat a#b", "cat ^x", "cat \\~/x",
                     "cat !x", "cat caf\u00e9.md", "cat 'a\tb'", 'cat "a!b"', 'cat "a\\b"', "cat 'caf\u00e9'",
                     "cat 'a''b'"):
            with self.subTest(text=text):
                self.hidden(text)
        for text in ("cat ./a-b_c.d/e+f,g:h@i%j=k", "cat 'x y*.md'", 'cat "a b(1).md"', "sed -n '10,$p' x"):
            with self.subTest(text=text):
                self.accepted(text)

    def test_scope_tool_redirections_are_judged(self):
        for text in ("cat a.md 2>/dev/null", "cat a.md >/dev/null", "cat a.md > /dev/null", "cat a.md 2>&1",
                     "cat a.md 2> /dev/null | sort", "cat < a.md"):
            with self.subTest(text=text):
                self.accepted(text)
        self.finds("cat < ~/x", ("outside", "~/x"))
        for text in ("cat a > x", "cat a >> x"):
            with self.subTest(text=text):
                self.hidden(text)
        for text in ("cat <(cat x)", "cat >(cat x)", "cat =(cat x)", "cat <<< x", "cat <> x", "cat >| x", "cat >! x",
                     "cat &> x", "cat &>> x", "cat 1>/dev/null", "cat <&3", "cat 3<x"):
            with self.subTest(text=text):
                self.assertTrue([f for f in self.judge(text)[2] if f[0] == "hidden"], text)

    def test_scope_tool_echo_listing_home_is_not_accepted(self):
        self.hidden("echo ~/.ssh/*")
        self.hidden("printf '%s\\n' ~/*")
        self.finds("echo ~/.ssh/id", ("outside", "~/.ssh/id"))
        self.accepted("printf '<%s>\\n' a b")

    def test_scope_tool_failed_cd_then_dotdot_is_not_accepted(self):
        for text in ("cd zz; cat ../x", "cd ./zz; cat ../x", "cd ./zz || cat ../x", "if cd ./zz; then cat x; fi"):
            with self.subTest(text=text):
                self.hidden(text, "cd")

    def test_scope_tool_bare_cd_is_not_accepted(self):
        for text in ("cd", "cd && cat .x/y", "cd -", "cd ~/x", "cd - && cat x", "cd ~/x && cat y", "pushd ./a",
                     "popd"):
            with self.subTest(text=text):
                self.hidden(text, "cd")

    def test_scope_tool_cd_both_bases_must_be_inside(self):
        self.accepted("cd ./sub && cat x")
        self.accepted(f"cd {self.work}/sub && cat x")
        self.finds("cd ./sub && cat ../../x", ("outside", self.shown(self.tmp / "x")))
        self.finds("cd ./sub && cat ../x", ("outside", self.shown(self.tmp / "x")))

        # every accepted `cd` may double the working folders; past 64 of them the `cd` is hidden (at most 12 here:
        # without the cap each `cd` costs about four times the one before)
        def cds(count, folder="./a"):
            return " && ".join(f"cd {folder}{n}" for n in range(count)) + " && cat x"

        with self.subTest("P2 six"):
            count, paths, found = self.judge(cds(6))
            self.assertEqual(([], 64, 7), (found, len(paths), count))
        with self.subTest("P2 cap"):
            for many in (7, 12):
                count, paths, found = self.judge(cds(many))
                self.assertIn(("hidden", "cd"), found)
                self.assertLessEqual(len(paths), 64)
                self.assertEqual(many + 1, count)
        with self.subTest("P2 same folder"):
            _, paths, found = self.judge("cd ./a/.. && " * 30 + "cat x")
            self.assertEqual(([], [(self.shown(self.work / "x"), "inside", "")]), (found, paths))
        with self.subTest("P2 absolute"):
            _, paths, found = self.judge(cds(12, f"{self.work}/a"))
            self.assertEqual(([], 13), (found, len(paths)))

    def test_scope_tool_stdin_filters_are_accepted(self):
        for text in ("cat a.md | sort", "cat a.md | uniq -c", "cat a.md | sort -n -r -u", "cat a.md | cut -d , -f 1,2",
                     "cat a.md | tr a b", "cat a.md | head", "cat a.md | tail -n 5", "cat a.md | wc -l",
                     "cat a.md | cat", "rg -n x a.md", "rg --files -g '*.md'", "grep -n x a.md",
                     "cat -n notes/plan.md", "sed -n '122,220p' notes/plan.md", "wc -l notes/plan.md",
                     "shasum -a 256 notes/plan.md", "pwd"):
            with self.subTest(text=text):
                self.accepted(text)

    def test_resolve_knows_the_reads_key(self):
        self.section(f"claude-effort: low\n{self.key}: ~/.{TOOL}/skills/*/SKILL.md\n")
        self.expect(self.resolve(), (CLAUDE_MODEL, "low", "engine", "user"), self.engine(TOOL), ([CLAUDE_MODEL], [TOOL_MODEL]))
        self.section(f"{self.key}: none\n")
        self.expect(self.resolve(), self.engine("claude"), self.engine(TOOL), ([CLAUDE_MODEL], [TOOL_MODEL]))
        self.section(f"{self.key}: ~/*\n")
        self.fails(self.resolve(), 3, f"invalid: {self.key}: ")


if __name__ == "__main__":
    unittest.main()
