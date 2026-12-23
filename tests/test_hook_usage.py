"""Tests for scripts/hook_usage.py: one usage line per call of a skill of this plugin, from both ways in.

The hook is run as hooks.json registers it for the event (the registrations whose matcher fits), with the input on stdin,
in a temporary HOME and without DEVENV_USAGE_LOG, so the real record is never written.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = sorted(p.name for p in (ROOT / "skills").iterdir() if p.is_dir())
SESSION = "0e0e0e0e-1111-4222-8333-555555555555"
MARK = "private-words-of-the-user-7f3a"
CLEARED = ("DEVENV_USAGE_LOG", "DEVENV_USAGE_CALLER", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CONFIG_DIR", "HANDOFF_LOG")
EVENTS = ("UserPromptExpansion", "PreToolUse")
TIMEOUT = 60


def month():
    return f"{datetime.now(timezone.utc):%Y-%m}.jsonl"


def usage_lines(folder):
    folder = Path(folder)
    return [json.loads(line) for path in sorted(folder.glob("*.jsonl")) if folder.is_dir()
            for line in path.read_text(encoding="utf-8").splitlines() if line]


def registered(plugin, event):
    """The argument lists of the registrations of `event` that a skill call reaches."""
    data = json.loads((plugin / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    groups = data["hooks"].get(event, [])
    return [[a.replace("${CLAUDE_PLUGIN_ROOT}", str(plugin)).replace("${CLAUDE_PLUGIN_DATA}", str(plugin / "data"))
             for a in handler["args"]]
            for group in groups for handler in group["hooks"]
            if event != "PreToolUse" or re.fullmatch(group.get("matcher") or ".*", "Skill")]


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.state = self.home / ".claude" / "state"
        self.usage = self.state / "usage"
        self.state.mkdir(parents=True)
        self.dev(self.state)
        self.plugin = ROOT

    def dev(self, state, text='{"on": true, "since": "2026-11-10T01:02:03Z"}'):
        state.mkdir(parents=True, exist_ok=True)
        (state / "devenv-dev.json").write_text(text + "\n", encoding="utf-8")

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if k not in CLEARED}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8", **extra)
        return env

    def payload(self, event, name, **extra):
        data = {"session_id": SESSION, "transcript_path": str(self.tmp / "t.jsonl"), "cwd": str(self.tmp),
                "hook_event_name": event}
        if event == "UserPromptExpansion":
            data.update(expansion_type="slash_command", command_name=name, command_source="plugin",
                        command_args=f"{MARK} args", prompt=f"/{name} {MARK}")
        else:
            data.update(tool_name="Skill", tool_use_id="toolu_1", tool_input={"skill": name, "args": f"{MARK} input"})
        data.update(extra)
        return data

    def silent(self, argv, stdin, env=None):
        proc = subprocess.run([sys.executable, *argv], input=stdin, capture_output=True, cwd=str(self.tmp),
                              env=env or self.env(), timeout=TIMEOUT)
        self.assertEqual((0, b"", b""), (proc.returncode, proc.stdout, proc.stderr))

    def call(self, event, name, args=(), env=None, raw=None, **extra):
        """Run what hooks.json registers for this call, as Claude Code would; each run says nothing and exits 0."""
        stdin = raw if raw is not None else json.dumps(self.payload(event, name, **extra)).encode("utf-8")
        for argv in registered(self.plugin, event):
            self.silent([*argv, *args], stdin, env)

    def lines(self):
        return usage_lines(self.usage)

    def nothing_written(self):
        self.assertEqual([], self.lines())

    def hook_argv(self):
        return [str(self.plugin / "scripts" / "hook_usage.py")]

    def plugin_copy(self):
        dst = self.tmp / "plugin"
        for name in ("scripts", "hooks", "skills", ".claude-plugin"):
            shutil.copytree(ROOT / name, dst / name, ignore=shutil.ignore_patterns("__pycache__"))
        self.plugin = dst
        return dst


class LineTests(Case):
    def test_a_a_typed_and_a_model_call_leave_one_line_each(self):
        self.call("UserPromptExpansion", "devenv:handoff")
        self.call("PreToolUse", "devenv:handoff")
        self.assertEqual([("skill", "handoff", "typed"), ("skill", "handoff", "model")],
                         [(r["kind"], r["name"], r["mode"]) for r in self.lines()])

    def test_b_the_words_of_the_user_reach_no_file(self):
        for event in EVENTS:
            self.call(event, "devenv:handoff")
        self.assertEqual(2, len(self.lines()))
        for path in self.home.rglob("*"):
            if path.is_file():
                self.assertNotIn(MARK, path.read_text(encoding="utf-8"), path)

    def test_c_other_names_leave_no_line(self):
        names = ("other:handoff", "devenv:unknown", "handoff", "devenv:../x", "devenv:handoff/..", "devenv:", "devenv",
                 "devenv:handoff ", "DevEnv:handoff", "devenv:devenv:handoff", "", 5, None, ["devenv:handoff"],
                 {"skill": "devenv:handoff"})
        for event in EVENTS:
            for name in names:
                with self.subTest(event=event, name=name):
                    self.assertTrue(registered(self.plugin, event), "no registration: nothing was tried")
                    self.call(event, name)
        self.nothing_written()

    def test_c_a_typed_name_counts_only_when_it_comes_from_a_plugin(self):
        absent = self.payload("UserPromptExpansion", "devenv:handoff")
        del absent["command_source"]
        others = [self.payload("UserPromptExpansion", "devenv:handoff", command_source=source)
                  for source in ("user", "project", "Plugin", "", None, ["plugin"])]
        for data in (absent, *others):
            with self.subTest(source=data.get("command_source", "absent")):
                self.silent(self.hook_argv(), json.dumps(data).encode())
        self.nothing_written()

    def test_c_only_the_skill_tool_is_counted(self):
        self.silent(self.hook_argv(), json.dumps(self.payload("PreToolUse", "devenv:handoff", tool_name="Read")).encode())
        for tool_input in ("devenv:handoff", None, ["devenv:handoff"]):
            self.silent(self.hook_argv(),
                        json.dumps(self.payload("PreToolUse", "x", tool_input=tool_input)).encode())
        self.nothing_written()

    def test_d_input_that_cannot_be_read_and_unknown_events(self):
        good = self.payload("PreToolUse", "devenv:handoff")
        inputs = (b"not json", b"", b"[]", b'"devenv:handoff"', b"null", b"\xff\xfe\x00", b"[" * 100000,
                  json.dumps(dict(good, hook_event_name="PostToolUse")).encode(),
                  json.dumps(dict(good, hook_event_name=None)).encode())
        for raw in inputs:
            with self.subTest(raw=raw[:40]):
                self.silent(self.hook_argv(), raw)
        self.nothing_written()

    def test_d_wrong_arguments_never_block_and_write_nothing(self):
        raw = json.dumps(self.payload("PreToolUse", "devenv:handoff")).encode()
        for args in (["--bogus"], ["--root"], ["--root", ""], ["--root", str(self.state), "more"], ["-h"]):
            with self.subTest(args=args):
                self.silent([*self.hook_argv(), *args], raw)
        self.nothing_written()

    def test_e_developer_mode_off_or_unreadable(self):
        for text in ('{"on": false, "since": null}', "not json", "null", None):
            with self.subTest(text=text):
                if text is None:
                    (self.state / "devenv-dev.json").unlink()
                else:
                    self.dev(self.state, text)
                for event in EVENTS:
                    self.call(event, "devenv:handoff")
        self.assertFalse(self.usage.exists())

    def test_e_a_usage_folder_that_is_a_link_or_cannot_be_written(self):
        target = self.tmp / "target"
        target.mkdir()
        self.usage.symlink_to(target, target_is_directory=True)
        for event in EVENTS:
            self.call(event, "devenv:handoff")
        self.assertEqual([], list(target.iterdir()))
        self.usage.unlink()
        self.usage.write_text("a file\n", encoding="utf-8")
        for event in EVENTS:
            self.call(event, "devenv:handoff")
        self.assertEqual("a file\n", self.usage.read_text(encoding="utf-8"))
        self.usage.unlink()
        (self.usage / month()).mkdir(parents=True)
        self.call("PreToolUse", "devenv:handoff")

    def test_e_a_record_module_that_cannot_load_or_exits(self):
        plugin = self.plugin_copy()
        module = plugin / "scripts" / "usage_log.py"
        for body in (None, "this is not python (", "raise ImportError('x')\n", "import sys\nsys.exit(2)\n",
                     "def record(*a, **k):\n    raise KeyboardInterrupt\n"):
            with self.subTest(body=body):
                if body is None:
                    module.unlink()
                else:
                    module.write_text(body, encoding="utf-8")
                for event in EVENTS:
                    self.call(event, "devenv:handoff")
        self.nothing_written()


class PopulationTests(Case):
    def test_f_every_skill_folder_is_recorded_from_both_ways_in(self):
        self.assertGreater(len(SKILLS), 5)
        for skill in SKILLS:
            for event in EVENTS:
                self.call(event, f"devenv:{skill}")
        self.assertEqual([(skill, mode) for skill in SKILLS for mode in ("typed", "model")],
                         [(r["name"], r["mode"]) for r in self.lines()])

    def test_f_a_new_skill_folder_is_recorded_without_any_other_change(self):
        plugin = self.plugin_copy()
        (plugin / "skills" / "brand-new").mkdir()
        (plugin / "skills" / "brand-new" / "SKILL.md").write_text("---\nname: brand-new\n---\n", encoding="utf-8")
        (plugin / "skills" / "empty-folder").mkdir()
        for name in ("devenv:brand-new", "devenv:empty-folder"):
            self.call("PreToolUse", name)
        self.assertEqual(["brand-new"], [r["name"] for r in self.lines()])

    def test_the_prefix_is_the_plugin_name(self):
        manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        source = (ROOT / "scripts" / "hook_usage.py").read_text(encoding="utf-8")
        self.assertEqual([manifest["name"] + ":"], re.findall(r'^PREFIX = "([^"]*)"', source, re.M))


class PlaceTests(Case):
    def test_g_a_call_from_a_subagent_is_a_model_call(self):
        self.call("PreToolUse", "devenv:handoff", agent_id="a123", agent_type="general-purpose")
        self.assertEqual(["model"], [r["mode"] for r in self.lines()])

    def test_g_with_root_the_mode_and_the_folder_are_both_read_there(self):
        root = self.tmp / "elsewhere"
        self.dev(root)
        (self.state / "devenv-dev.json").unlink()  # off in HOME, on under the root
        absolute = self.tmp / "switch"
        self.call("PreToolUse", "devenv:handoff", args=("--root", str(root)), env=self.env(DEVENV_USAGE_LOG=str(absolute)))
        self.call("UserPromptExpansion", "devenv:handoff", args=("--root", str(root)))
        self.assertEqual(["model", "typed"], [r["mode"] for r in usage_lines(root / "usage")])
        self.assertFalse(absolute.exists())
        self.assertFalse(self.usage.exists())

    def test_g_with_root_off_there_or_switched_off_nothing_is_written(self):
        root = self.tmp / "elsewhere"
        self.dev(root, '{"on": false, "since": null}')  # off under the root, on in HOME
        self.call("PreToolUse", "devenv:handoff", args=("--root", str(root)))
        self.dev(root)
        for value in ("off", "", "relative/folder"):
            self.call("PreToolUse", "devenv:handoff", args=("--root", str(root)), env=self.env(DEVENV_USAGE_LOG=value))
        self.assertFalse((root / "usage").exists())
        self.assertFalse(self.usage.exists())


class FormatTests(Case):
    def documented_keys(self):
        doc = (ROOT / "scripts" / "usage_log.py").read_text(encoding="utf-8").split('"""')[1]
        table = doc.split("this order and no others:\n", 1)[1].split("\nArguments,", 1)[0]
        return re.findall(r"(?m)^  (\w+) {2,}", table)

    def test_h_the_keys_are_the_documented_ones_in_order(self):
        for event in EVENTS:
            self.call(event, "devenv:lean")
        found = self.lines()
        self.assertEqual(2, len(found))
        for rec, mode in zip(found, ("typed", "model")):
            self.assertEqual(self.documented_keys(), list(rec))
            self.assertRegex(rec["ts"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
            self.assertEqual({"kind": "skill", "name": "lean", "mode": mode, "exit": None, "elapsed_ms": None,
                              "session_id": SESSION, "cwd": str(self.tmp), "caller": None, "reasons": None},
                             {k: v for k, v in rec.items() if k not in ("ts", "version")})

    def test_h_a_folder_that_is_no_text_and_an_id_that_is_no_uuid_are_null(self):
        for cwd in (5, None, ["x"]):
            self.call("PreToolUse", "devenv:lean", cwd=cwd, session_id=MARK)
        self.assertEqual([(None, None)] * 3, [(r["cwd"], r["session_id"]) for r in self.lines()])


if __name__ == "__main__":
    unittest.main()
