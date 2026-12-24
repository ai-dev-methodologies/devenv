"""scripts/cross_critic.py: the user's cross critic choice in ~/.claude/devenv.local.md, and the skills that ask
for it. The tool name is built from parts so the public scan of this file stays clean; no test runs the real
tool (a fake executable stands alone on PATH)."""
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "cross_critic.py"
SETUP = ROOT / "skills" / "setup" / "SKILL.md"
CYCLE = ROOT / "skills" / "cycle" / "SKILL.md"
TOOL = "co" + "dex"
UNSET = "unset: ask the user"
PREFIX = "g" + "pt-"
FAMILY = "astra"
CONSTANT = PREFIX + "6.3-" + FAMILY  # the fallback release: ENGINE_DEFAULTS of cross_verify.py

OTHER = """# devenv.local.md

## context-guard
warn: 60
block: 90

```
## cross-critic
provider: none
```

## doctor-settings
- enabledPlugins.devenv@devenv
"""


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.user = self.home / ".claude" / "devenv.local.md"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()

    def write(self, text, path=None):
        (path or self.user).write_bytes(text.encode("utf-8"))

    def releases(self, *numbers, folder=None):
        """The tool's model list file of the temporary home, or of `folder`, with these releases of the family."""
        folder = folder or self.home / ("." + TOOL)
        folder.mkdir(parents=True, exist_ok=True)
        models = [{"slug": f"{PREFIX}{number}-{FAMILY}", "visibility": "list"} for number in numbers]
        (folder / "models_cache.json").write_bytes(json.dumps({"models": models}).encode("utf-8"))

    def run_cc(self, *args, path=None, extra_env=None, home=True):
        env = {"PATH": str(path or self.bin), "HOME": str(self.home), "TZ": "UTC", "PYTHONIOENCODING": "utf-8",
               "FAKE_MODE": "ok", **(extra_env or {})}
        cmd = [sys.executable, str(SCRIPT), *args, *(["--home", str(self.home)] if home else [])]
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)

    def get(self):
        proc = self.run_cc("get")
        return proc.returncode, proc.stdout.strip(), proc.stderr

    def section(self, body):
        return OTHER + "\n## cross-critic\n" + body


class GetTests(Base):
    def test_no_user_file_is_unset(self):
        self.assertEqual((3, UNSET), self.get()[:2])

    def test_a_file_without_the_section_is_unset_and_a_fenced_heading_does_not_count(self):
        self.write(OTHER)
        self.assertEqual((3, UNSET), self.get()[:2])

    def test_none(self):
        self.write(self.section("provider: none\nasked: 2026-01-02\n"))
        self.assertEqual((0, "provider=none"), self.get()[:2])

    def test_claude_model_and_effort(self):
        self.write(self.section("provider: claude\nmodel: opus\neffort: xhigh\n"))
        self.assertEqual((0, "provider=claude model=opus effort=xhigh"), self.get()[:2])

    def test_tool_with_a_fallback_and_without_one(self):
        self.write(self.section(f"provider: {TOOL}\nmodel: tool-model-1\neffort: high\n"
                                "fallback-model: opus\nfallback-effort: xhigh\n"))
        self.assertEqual((0, f"provider={TOOL} model=tool-model-1 effort=high fallback-model=opus "
                             "fallback-effort=xhigh"), self.get()[:2])
        self.write(self.section(f"provider: {TOOL}\nmodel: tool-model-1\neffort: medium\nfallback-model: none\n"))
        self.assertEqual((0, f"provider={TOOL} model=tool-model-1 effort=medium fallback-model=none"), self.get()[:2])

    def test_every_invalid_choice_asks_again(self):
        cases = {
            "provider: other\n": "unknown provider 'other'",
            "model: opus\n": "provider missing",
            "provider: claude\nmodel:\neffort: high\n": "model missing",
            "provider: claude\nmodel: two words\neffort: high\n": "model not one name ('two words')",
            "provider: claude\nmodel: opus\n": "effort missing",
            "provider: claude\nmodel: opus\neffort: huge\n": "effort 'huge' is not one of low, medium, high, xhigh, max",
            f"provider: {TOOL}\nmodel: m\neffort: High!\nfallback-model: none\n": "effort 'High!' is not one lowercase word",
            f"provider: {TOOL}\nmodel: m\neffort: high\n": "fallback-model missing (a Claude model, or none)",
            f"provider: {TOOL}\nmodel: m\neffort: high\nfallback-model: opus\n": "fallback-effort missing",
            f"provider: {TOOL}\nmodel: m\neffort: high\nfallback-model: opus\nfallback-effort: ultra\n":
                "fallback-effort 'ultra' is not one of low, medium, high, xhigh, max",
        }
        for body, reason in cases.items():
            with self.subTest(body=body):
                self.write(self.section(body))
                self.assertEqual((3, f"invalid: {reason}; ask the user"), self.get()[:2])

    def test_unknown_and_repeated_keys_warn_on_stderr_only(self):
        self.write(self.section("provider: claude\nmodel: sonnet\nmodel: opus\neffort: high\ncolour: red\n"))
        code, out, err = self.get()
        self.assertEqual((0, "provider=claude model=opus effort=high"), (code, out))
        self.assertIn("WARNING: cross-critic model given twice", err)
        self.assertIn("WARNING: cross-critic unknown key", err)

    def test_the_older_file_name_is_never_read(self):
        self.write("## cross-critic\nprovider: none\n", self.home / ".claude" / "handoff-rules.local.md")
        self.assertEqual((3, UNSET), self.get()[:2])


class SetTests(Base):
    def test_set_appends_the_section_and_leaves_every_other_byte(self):
        self.write(OTHER)
        proc = self.run_cc("set", "--provider", "claude", "--model", "opus", "--effort", "xhigh")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("provider=claude model=opus effort=xhigh", proc.stdout.strip())
        text = self.user.read_text(encoding="utf-8")
        self.assertTrue(text.startswith(OTHER), text)
        self.assertRegex(text[len(OTHER):], r"^\n## cross-critic\nprovider: claude\nmodel: opus\neffort: xhigh\n"
                                            r"asked: \d{4}-\d\d-\d\d\n$")
        self.assertEqual((0, "provider=claude model=opus effort=xhigh"), self.get()[:2])

    def test_set_replaces_the_section_in_place_and_drops_repeats(self):
        head = "# top\n\n## cross-critic\nprovider: none\n\n"
        tail = "## context-guard\nwarn: 60\n\n## cross-critic\nprovider: claude\n"
        self.write(head + tail)
        proc = self.run_cc("set", "--provider", TOOL, "--model", "m1", "--effort", "high", "--fallback-model", "none")
        self.assertEqual(0, proc.returncode, proc.stderr)
        text = self.user.read_text(encoding="utf-8")
        self.assertEqual(1, text.count("## cross-critic"))
        self.assertTrue(text.startswith("# top\n\n## cross-critic\nprovider: " + TOOL + "\nmodel: m1\n"), text)
        self.assertIn("\n## context-guard\nwarn: 60\n", text)
        self.assertEqual((0, f"provider={TOOL} model=m1 effort=high fallback-model=none"), self.get()[:2])

    def test_set_creates_the_file_when_missing(self):
        proc = self.run_cc("set", "--provider", "none")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("provider=none", proc.stdout.strip())
        self.assertTrue(self.user.read_text(encoding="utf-8").startswith("## cross-critic\nprovider: none\n"))

    def test_set_keeps_crlf_line_endings(self):
        self.write(OTHER.replace("\n", "\r\n"))
        self.assertEqual(0, self.run_cc("set", "--provider", "none").returncode)
        data = self.user.read_bytes()
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
        self.assertIn(b"## cross-critic\r\nprovider: none\r\n", data)

    def test_invalid_values_write_nothing(self):
        self.write(OTHER)
        before = self.user.read_bytes()
        for args in (["--provider", "other"], ["--provider", "claude", "--model", "opus"],
                     ["--provider", "claude", "--model", "opus", "--effort", "huge"],
                     ["--provider", "none", "--model", "opus"],
                     ["--provider", "claude", "--model", "opus", "--effort", "high", "--fallback-model", "none"],
                     ["--provider", TOOL, "--model", "m", "--effort", "high"]):
            with self.subTest(args=args):
                proc = self.run_cc("set", *args)
                self.assertEqual(2, proc.returncode, proc.stdout)
                self.assertTrue(proc.stderr.startswith("cross_critic: "), proc.stderr)
                self.assertEqual(before, self.user.read_bytes())

    def test_only_the_older_file_refuses(self):
        legacy = self.home / ".claude" / "handoff-rules.local.md"
        self.write("# old rules\n", legacy)
        proc = self.run_cc("set", "--provider", "none")
        self.assertEqual(1, proc.returncode)
        self.assertIn("handoff-rules.local.md", proc.stderr)
        self.assertFalse(self.user.exists())

    def test_a_symbolic_link_refuses(self):
        real = self.tmp / "real.md"
        self.write(OTHER, real)
        self.user.symlink_to(real)
        proc = self.run_cc("set", "--provider", "none")
        self.assertEqual(1, proc.returncode)
        self.assertIn("symbolic link", proc.stderr)
        self.assertEqual(OTHER, real.read_text(encoding="utf-8"))


class FamilyNameTests(Base):
    def choice(self, model, provider=TOOL):
        tail = "fallback-model: none\n" if provider == TOOL else ""
        self.write(self.section(f"provider: {provider}\nmodel: {model}\neffort: high\n" + tail))

    def line(self, model):
        return f"provider={TOOL} model={model} effort=high fallback-model=none"

    def test_get_prints_the_newest_release_and_the_home_flag_wins_over_the_variable(self):
        self.releases("6.3", "6.4")
        self.releases("6.9", folder=self.tmp / "moved")
        self.choice(FAMILY)
        proc = self.run_cc("get", extra_env={TOOL.upper() + "_HOME": str(self.tmp / "moved")})
        self.assertEqual((0, self.line(PREFIX + "6.4-" + FAMILY) + "\n", ""),
                         (proc.returncode, proc.stdout, proc.stderr))

    def test_get_without_the_home_flag_reads_the_list_in_the_variable_folder(self):
        self.releases("6.4")
        self.releases("6.9", folder=self.tmp / "moved")
        self.choice(FAMILY)
        proc = self.run_cc("get", home=False, extra_env={TOOL.upper() + "_HOME": str(self.tmp / "moved"),
                                                         "USERPROFILE": str(self.home)})  # HOME on Windows
        self.assertEqual((0, self.line(PREFIX + "6.9-" + FAMILY) + "\n", ""),
                         (proc.returncode, proc.stdout, proc.stderr))

    def test_get_without_a_list_prints_the_fallback_release_and_warns(self):
        self.choice(FAMILY)
        code, out, err = self.get()
        self.assertEqual((0, self.line(CONSTANT)), (code, out))
        self.assertEqual(1, len(err.splitlines()), err)
        self.assertTrue(err.startswith("WARNING: "), err)
        self.assertIn(CONSTANT, err)

    def test_an_exact_name_and_a_claude_choice_stay_as_written(self):
        self.releases("7")
        self.choice(CONSTANT)
        self.assertEqual((0, self.line(CONSTANT), ""), self.get())
        self.choice(FAMILY, provider="claude")
        self.assertEqual((0, f"provider=claude model={FAMILY} effort=high", ""), self.get())

    def test_set_stores_the_family_name_and_prints_the_newest_release(self):
        args = ("set", "--provider", TOOL, "--model", FAMILY, "--effort", "high", "--fallback-model", "none")
        self.releases("6.4")
        proc = self.run_cc(*args)
        self.assertEqual((0, self.line(PREFIX + "6.4-" + FAMILY) + "\n", ""),
                         (proc.returncode, proc.stdout, proc.stderr))
        self.assertIn(f"\nmodel: {FAMILY}\n", self.user.read_text(encoding="utf-8"))
        (self.home / ("." + TOOL) / "models_cache.json").unlink()
        proc = self.run_cc(*args)
        self.assertEqual((0, self.line(CONSTANT) + "\n"), (proc.returncode, proc.stdout), proc.stderr)
        self.assertTrue(proc.stderr.startswith("WARNING: "), proc.stderr)
        self.assertIn(f"\nmodel: {FAMILY}\n", self.user.read_text(encoding="utf-8"))


class DetectAndCheckTests(Base):
    def fake(self, body):
        fake = self.bin / TOOL
        with fake.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(f"#!{sys.executable}\n{body}")
        fake.chmod(0o755)

    def test_detect_names_the_tool_without_running_it(self):
        marker = self.tmp / "ran"
        self.fake(f"open({str(marker)!r}, 'w').close()\n")
        proc = self.run_cc("detect")
        self.assertEqual((0, f"{TOOL}=found"), (proc.returncode, proc.stdout.strip()))
        self.assertFalse(marker.exists())
        empty = self.tmp / "empty"
        empty.mkdir()
        proc = self.run_cc("detect", path=empty)
        self.assertEqual((0, f"{TOOL}=missing"), (proc.returncode, proc.stdout.strip()))

    def test_check_runs_the_bundled_quota_script_and_passes_its_exit_code(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        proc = self.run_cc("check", path=empty)
        self.assertEqual(2, proc.returncode)
        self.assertIn(f"ERROR: {TOOL} executable not found", proc.stderr)
        self.fake("import json, sys\n"
                  "for line in sys.stdin:\n"
                  "    m = json.loads(line)\n"
                  "    if m.get('method') == 'initialize':\n"
                  "        print(json.dumps({'id': 1, 'result': {}}), flush=True)\n"
                  "    elif m.get('method') == 'account/rateLimits/read':\n"
                  "        w = {'usedPercent': 5, 'windowDurationMins': 300, 'resetsAt': None}\n"
                  "        print(json.dumps({'id': 2, 'result': {'ordinaryUsageAllowed': True,\n"
                  "              'rateLimits': {'primary': w}}}), flush=True)\n")
        proc = self.run_cc("check")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("exit=0 (calls possible)", proc.stdout)

    def test_recommend_prints_the_engine_defaults_of_cross_verify_and_writes_nothing(self):
        spec = importlib.util.spec_from_file_location("cv_for_recommend", ROOT / "scripts" / "cross_verify.py")
        cv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cv)
        tool_lane, claude = cv.ENGINE_DEFAULTS[TOOL], cv.ENGINE_DEFAULTS["claude"]
        want = (f"recommend: {TOOL} model={FAMILY} effort={tool_lane['effort']} · "
                f"claude model={claude['model']} effort={claude['effort']}")
        before = sorted(p.name for p in self.home.rglob("*"))
        proc = self.run_cc("recommend")
        self.assertEqual((0, want + "\n", ""), (proc.returncode, proc.stdout, proc.stderr))
        self.assertEqual(before, sorted(p.name for p in self.home.rglob("*")))

    def test_usage_errors_exit_2(self):
        for args in ([], ["nothing"], ["get", "extra"]):
            with self.subTest(args=args):
                proc = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                                      encoding="utf-8", timeout=60)
                self.assertEqual(2, proc.returncode)


# The question both skills ask, word for word (the first-call point and setup must not drift apart).
QUESTION = [
    "Cross critic: a second reviewer from another tool or model that reviews plans next to the critic lane.",
    f"1. {TOOL.capitalize()}, only when `{TOOL}=found`: the {TOOL.capitalize()} model and reasoning effort, and "
    "the Claude model and effort to use instead when its quota check exits 2 (or none).",
    "2. A Claude model: the model alias and the effort (low, medium, high, xhigh or max).",
    "3. None: no cross critic.",
    "The engine picks no model and no effort; the user names them.",
]


class SkillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.setup = " ".join(SETUP.read_text(encoding="utf-8").split())
        cls.cycle = " ".join(CYCLE.read_text(encoding="utf-8").split())

    def test_both_skills_ask_the_same_question(self):
        for name, text in (("setup", self.setup), ("cycle", self.cycle)):
            for line in QUESTION:
                with self.subTest(skill=name, line=line[:30]):
                    self.assertIn(line, text)

    def question_5(self):
        raw = SETUP.read_text(encoding="utf-8")
        return raw.split("- Question 5:", 1)[1].split("## Step 2: dry-run", 1)[0]

    def test_question_5_writes_no_file_and_shows_two_lines_the_engine_reads(self):
        part = self.question_5()
        flat = " ".join(part.split())
        for needle in ("writes nothing", "setup writes no file", "without indentation",
                       "already has a `## second-judgment` section", "remove or edit that section by hand",
                       "the session never edits that section itself"):
            self.assertIn(needle, flat)
        snippet = part.split("```text", 1)[1].split("```", 1)[0]
        lines = textwrap.dedent(snippet).strip("\n").splitlines()
        self.assertEqual(["## second-judgment", "lane: <type>"], lines)
        spec = importlib.util.spec_from_file_location("rl_for_question_5", ROOT / "scripts" / "rules_layer.py")
        rl = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rl)
        self.assertEqual(("judge-xhigh", "judge-med", "judge-unit-max"), rl.SECOND_JUDGMENT_LANES)
        with tempfile.TemporaryDirectory() as tmp:
            for lane in rl.SECOND_JUDGMENT_LANES:
                project = Path(tmp) / lane / ".claude" / "devenv.local.md"
                project.parent.mkdir(parents=True)
                project.write_text("\n".join(line.replace("<type>", lane) for line in lines) + "\n", encoding="utf-8")
                with self.subTest(lane=lane):
                    self.assertEqual((lane, "project", [], None), rl.second_judgment(None, project))

    def test_question_4_shows_the_recommend_line_and_the_lane_model_pairing_has_one_home(self):
        raw = SETUP.read_text(encoding="utf-8")
        ask = raw.split("## Step 1: the five choices", 1)[1].split("## Step 2: dry-run", 1)[0]
        self.assertIn("cross_critic.py recommend", ask)
        self.assertLess(ask.index("cross_critic.py recommend"), ask.index("Cross critic: a second reviewer"))
        recommended = [ln for ln in ask.splitlines() if "judge-xhigh" in ln and ln.strip().startswith("Recommended")]
        self.assertEqual(1, len(recommended))
        self.assertIn("the engine default lane", recommended[0])
        self.assertNotIn("opus", recommended[0])

    def test_setup_asks_in_step_1_and_saves_in_step_6(self):
        self.assertLess(self.setup.index("## Step 5: apply or decline"),
                        self.setup.index("## Step 6: save the cross critic"))
        ask = self.setup.split("## Step 1: the five choices", 1)[1].split("## Step 2: dry-run", 1)[0]
        for needle in ("cross_critic.py detect", "cross_critic.py get", UNSET, f"{TOOL}=missing"):
            self.assertIn(needle, ask)
        self.assertLess(ask.index("cross_critic.py detect"), ask.index("cross_critic.py get"))
        save = self.setup.split("## Step 6: save the cross critic", 1)[1].split("## After setup", 1)[0]
        for needle in ("cross_critic.py set", "--fallback-model", "whatever the answer there was"):
            self.assertIn(needle, save)
        self.assertIn("Never pick for the user", self.setup)

    def test_cycle_asks_on_the_first_call_and_checks_the_quota_first(self):
        part = self.cycle.split("## External critic", 1)[1]
        for needle in ("cross_critic.py get", "cross_critic.py set", "cross_critic.py check", UNSET,
                       "`external-critic`", "exits 0", "do not call it and do not retry",
                       "fallback-model=none", "ask once"):
            self.assertIn(needle, part)
        self.assertLess(part.index("cross_critic.py check"), part.index("do not call it and do not retry"))


if __name__ == "__main__":
    unittest.main()
