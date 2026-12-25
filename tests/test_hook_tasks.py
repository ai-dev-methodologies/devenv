"""Tests for scripts/hook_tasks.py (PreToolUse gate on the length of a task subject).

The hook runs as a subprocess with HOME and USERPROFILE pointed at a temporary folder and with `--root` (lean mode
state) inside it, so the real ~/.claude is never read or written. No state file means lean mode is on (the default).
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
HOOK = SCRIPTS / "hook_tasks.py"
TOOLS = ("TaskCreate", "TaskUpdate")
DENIED = ("[devenv] Denied: this task subject is {n} characters (limit 80); a subject is sent to the model again with "
          "every task reminder. Nothing changed, the other fields of this call included. ")
TEXT_A = DENIED + ("Next: send this call again with two changes: a subject of at most 80 characters (leave a margin, "
                   "characters are easy to miscount), and the text you cut from the subject added at the end of "
                   "\"description\". Keep every other field as it was.")
TEXT_B = DENIED + ("Next: read this task with TaskGet, then send this call again with two changes: a subject of at "
                   "most 80 characters (leave a margin, characters are easy to miscount), and a \"description\" made "
                   "of the whole saved description followed by the text you cut from the subject (a description "
                   "replaces the saved one). Keep every other field as it was.")
HANGUL = "\uac00"  # one Korean letter: 1 code point, 3 bytes in UTF-8


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_for_tasks_test", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


devenv_state = load("devenv_state")


class HookCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home, self.root, self.proj = (self.tmp / n for n in ("home", "state", "proj"))
        for folder in (self.home, self.root, self.proj):
            folder.mkdir()

    def call(self, tool="TaskCreate", **tool_input):
        if tool == "TaskUpdate":
            tool_input.setdefault("taskId", "7")
        return {"session_id": "tasks-test", "cwd": str(self.proj), "hook_event_name": "PreToolUse",
                "tool_name": tool, "tool_input": tool_input}

    def run_hook(self, payload, *extra, hook=HOOK, **env):
        """(exit code, answer or None, stderr); `payload` is a dict or the raw bytes of stdin."""
        stdin = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), **env)
        proc = subprocess.run([sys.executable, str(hook), "--root", str(self.root), *extra], input=stdin,
                              capture_output=True, env=env, cwd=str(self.tmp), timeout=60)
        out = proc.stdout.decode("ascii")
        return proc.returncode, (json.loads(out) if out else None), proc.stderr.decode("utf-8")

    def assertDenied(self, payload, n, **env):
        """The one answer of a refusal: exactly the event, the decision and one of the two texts (no `updatedInput`).

        Which of the two a call gets is pinned by TextTests.
        """
        code, out, err = self.run_hook(payload, **env)
        self.assertEqual((0, ""), (code, err))
        self.assertIsNotNone(out, "the call was let through")
        reason = out["hookSpecificOutput"].get("permissionDecisionReason")
        self.assertIn(reason, (TEXT_A.format(n=n), TEXT_B.format(n=n)))
        self.assertEqual({"hookEventName": "PreToolUse", "permissionDecision": "deny",
                          "permissionDecisionReason": reason}, out["hookSpecificOutput"])
        return out

    def assertPassed(self, payload, **env):
        self.assertEqual((0, None, ""), self.run_hook(payload, **env))

    def assertError(self, result):
        """A non-blocking error: exit 1, nothing on stdout, one `hook_tasks:` line on stderr."""
        code, out, err = result
        self.assertEqual((1, None), (code, out), err)
        self.assertEqual(1, len(err.splitlines()), err)
        self.assertTrue(err.startswith("hook_tasks: "), err)
        return err

    def break_state(self):
        (self.root / "lean-mode.json").write_text("{", encoding="utf-8")


class SubjectTests(HookCase):
    def test_a_long_subject_is_refused_without_repeating_it(self):
        for tool in TOOLS:
            for n in (81, 300):
                with self.subTest(tool=tool, n=n):
                    out = self.assertDenied(self.call(tool, subject="Q" * n), n)
                    self.assertEqual({"hookSpecificOutput"}, set(out))
                    self.assertNotIn("QQ", json.dumps(out))

    def test_80_characters_pass(self):
        for name, subject in (("ascii", "a" * 80), ("korean", HANGUL * 80), ("edges", " \n" + "a" * 76 + "\n ")):
            for tool in TOOLS:
                with self.subTest(subject=name, tool=tool):
                    self.assertPassed(self.call(tool, subject=subject))

    def test_the_subject_is_counted_as_sent(self):
        for end in ("\n", "\r\n", " ", "\t" * 300):
            for tool in TOOLS:
                with self.subTest(end=end[:2], tool=tool):
                    self.assertDenied(self.call(tool, subject="a" * 80 + end), 80 + len(end))
                    self.assertDenied(self.call(tool, subject=end + "a" * 80), 80 + len(end))
        for end in ("\n", "\r\n"):
            with self.subTest(inner=end):
                self.assertPassed(self.call(subject="a" * 40 + end + "b" * (40 - len(end))))
                self.assertDenied(self.call(subject="a" * 40 + end + "b" * (41 - len(end))), 81)

    def test_other_fields_do_not_change_the_refusal(self):
        for fields in ({"description": "more"}, {"status": "completed"}, {"metadata": {"k": "v"}},
                       {"description": "more", "status": "completed", "metadata": {"k": "v"}}):
            for tool in TOOLS:
                with self.subTest(tool=tool, fields=sorted(fields)):
                    self.assertDenied(self.call(tool, subject="a" * 81, **fields), 81)

    def test_a_call_without_a_subject_string_passes(self):
        for fields in ({"status": "completed"}, {"description": "d" * 300}, {"subject": None}, {"subject": 10 ** 90},
                       {"subject": ["a" * 81]}):
            with self.subTest(fields=sorted(fields)):
                self.assertPassed(self.call("TaskUpdate", **fields))

    def test_the_same_call_with_a_short_subject_passes(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                call = self.call(tool, subject="a" * 200, description="d" * 300, status="completed")
                self.assertDenied(call, 200)
                call["tool_input"]["subject"] = "a" * 80
                self.assertPassed(call)

    def test_a_subagent_is_judged_the_same(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.assertDenied(dict(self.call(tool, subject="a" * 81), agent_id="a1", agent_type="t"), 81)
                self.assertPassed(dict(self.call(tool, subject="a" * 80), agent_id="a1", agent_type="t"))


class TextTests(HookCase):
    def assertText(self, payload, text):
        out = self.assertDenied(payload, 81)
        self.assertEqual(text.format(n=81), out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_each_call_gets_the_one_text_that_fits_it(self):
        for tool, fields, text in (("TaskCreate", {"description": "d"}, TEXT_A),
                                   ("TaskCreate", {}, TEXT_A),
                                   ("TaskUpdate", {"description": "d"}, TEXT_A),
                                   ("TaskUpdate", {}, TEXT_B),
                                   ("TaskUpdate", {"description": ""}, TEXT_B),
                                   ("TaskUpdate", {"description": " \n\t "}, TEXT_B),
                                   ("TaskUpdate", {"description": None}, TEXT_B),
                                   ("TaskUpdate", {"description": 7}, TEXT_B)):
            with self.subTest(tool=tool, fields=fields):
                self.assertText(self.call(tool, subject="a" * 81, **fields), text)

    def test_an_input_without_a_tool_name_gets_the_first_text(self):
        call = self.call("TaskUpdate", subject="a" * 81)
        del call["tool_name"]
        self.assertText(call, TEXT_A)


class LeanTests(HookCase):
    def test_lean_off_passes(self):
        devenv_state.lean_set(False, str(self.proj), root=self.root)
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.assertPassed(self.call(tool, subject="a" * 300))

    def test_an_unreadable_state_is_judged_as_on_and_said(self):
        self.break_state()
        out = self.assertDenied(self.call(subject="a" * 81), 81)
        self.assertEqual({"hookSpecificOutput", "systemMessage"}, set(out))
        self.assertTrue(out["systemMessage"].startswith("[devenv] lean state unknown ("), out["systemMessage"])
        self.assertIn("judged as if lean mode were on", out["systemMessage"])
        self.assertEqual(1, len(out["systemMessage"].splitlines()))

    def test_a_session_on_for_a_folder_inside_does_not_turn_the_project_on(self):
        proj = self.proj.as_posix()
        state = {"on": False, "projects": {proj: {"on": False}},
                 "sessions": {"tasks-test": {"on": True, "project": proj + "/sub"}}}
        (self.root / "lean-mode.json").write_text(json.dumps(state), encoding="utf-8")
        # the two readings differ on this state: the loose one (strict=False) counts the folder inside
        self.assertIs(True, devenv_state.lean_status(proj, "tasks-test", root=self.root)["on"])
        self.assertPassed(self.call(subject="a" * 81))

    def test_a_short_subject_never_asks_for_the_lean_state(self):
        self.break_state()
        self.assertPassed(self.call(subject="a" * 80))
        alone = self.tmp / "alone" / HOOK.name  # no devenv_state.py beside it: asking for the state is an error
        alone.parent.mkdir()
        shutil.copy(HOOK, alone)
        self.assertEqual((0, None, ""), self.run_hook(self.call(subject="a" * 80), hook=alone))
        self.assertError(self.run_hook(self.call(subject="a" * 81), hook=alone))


class InputTests(HookCase):
    def test_unreadable_input_is_a_non_blocking_error(self):
        for name, stdin in (("empty", b""), ("not json", b"{QQQ"), ("not utf-8", b'{"a": "\xff"}'), ("array", b"[]"),
                            ("deep", b"[" * 200000), ("no tool_input", b"{}"),
                            ("tool_input is text", b'{"tool_input": "QQQ"}')):
            with self.subTest(stdin=name):
                self.assertNotIn("QQQ", self.assertError(self.run_hook(stdin)))

    def test_a_stdin_that_cannot_be_read_is_a_non_blocking_error(self):
        with open(self.tmp / "write-only", "wb") as stdin:  # reading it raises OSError
            proc = subprocess.run([sys.executable, str(HOOK), "--root", str(self.root)], stdin=stdin,
                                  capture_output=True, cwd=str(self.tmp), timeout=60,
                                  env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)))
        err = self.assertError((proc.returncode, proc.stdout.decode("ascii") or None, proc.stderr.decode("utf-8")))
        self.assertIn("OSError", err)

    def test_an_internal_error_says_no_subject_and_no_exception_text(self):
        (self.root / "lean-mode.json").write_text('{"on": false, "projects": {}, "sessions": {}}', encoding="utf-8")
        call = dict(self.call(subject="Q" * 81), session_id=["QQQ"])
        self.assertNotIn("QQQ", self.assertError(self.run_hook(call)))

    def test_an_unknown_argument_is_not_exit_2(self):
        for extra in (("--nope",), ("--root",), ("a\nb",)):
            with self.subTest(extra=extra):
                self.assertError(self.run_hook(self.call(subject="a" * 81), *extra))

    def test_a_lone_surrogate_is_judged(self):
        self.assertDenied(self.call(subject="\ud800" + "a" * 80), 81)
        self.assertPassed(self.call(subject="\ud800" + "a" * 79))

    def test_raw_korean_input_under_an_ascii_locale(self):
        for n in (80, 81):
            with self.subTest(n=n):
                stdin = json.dumps(self.call(subject=HANGUL * n), ensure_ascii=False).encode("utf-8")
                self.assertIn(HANGUL.encode("utf-8"), stdin)
                if n > 80:
                    self.assertDenied(stdin, n, PYTHONIOENCODING="ascii")
                else:
                    self.assertPassed(stdin, PYTHONIOENCODING="ascii")


if __name__ == "__main__":
    unittest.main()
