"""Tests for scripts/hook_prompt.py (UserPromptSubmit while lean mode is on: full-answer keywords and questions)
and the `## lean-full-keywords` section reader in scripts/rules_layer.py.

Every run uses a temporary HOME (user rules layer) and a temporary state folder (`--root`), so the real
~/.claude is never read or written. Lean mode is turned on for the exact folder the input names as `cwd`.
"""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "hook_prompt.py"
FIXTURE = ROOT / "tests" / "fixtures" / "hooks" / "prompt_submit.json"
FULL = "[devenv lean] The user asked for a full answer"
QUESTION = "[devenv lean] The user asked a question"


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test_prompt", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rules_layer = load("rules_layer")
devenv_state = load("devenv_state")


class PromptCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.root = self.tmp / "state"
        self.proj = self.tmp / "proj"
        self.proj.mkdir()

    def lean_on(self, session=None):
        devenv_state.lean_set(True, str(self.proj), session_id=session, root=self.root)

    def lean_off(self):
        """This project's `on: false` entry (lean mode is on by default)."""
        devenv_state.lean_set(False, str(self.proj), root=self.root)

    def payload(self, prompt, **changes):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        data["cwd"] = str(self.proj)
        data["prompt"] = prompt
        data.update(changes)
        return data

    def user_rules(self, text):
        (self.home / ".claude" / "devenv.local.md").write_text(text, encoding="utf-8")

    def run_hook(self, payload):
        stdin = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root)], input=stdin,
                              capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.tmp),
                              timeout=60)
        out = json.loads(proc.stdout) if proc.stdout.strip() else None
        return proc, out

    def context(self, prompt, **changes):
        """(additionalContext or None, stderr) for one prompt; asserts the output shape."""
        proc, out = self.run_hook(self.payload(prompt, **changes))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        if out is None:
            return None, proc.stderr
        spec = out["hookSpecificOutput"]
        self.assertEqual(spec["hookEventName"], "UserPromptSubmit")
        self.assertNotIn("decision", out)
        return spec["additionalContext"], proc.stderr

    def assert_full(self, prompt):
        text, _ = self.context(prompt)
        self.assertIsNotNone(text, prompt)
        self.assertTrue(text.startswith(FULL), text)
        self.assertIn("table of remaining work", text)

    def assert_question(self, prompt):
        text, _ = self.context(prompt)
        self.assertIsNotNone(text, prompt)
        self.assertTrue(text.startswith(QUESTION), text)

    def assert_nothing(self, prompt):
        text, err = self.context(prompt)
        self.assertIsNone(text, prompt)
        self.assertEqual(err, "")


class LeanOffTests(PromptCase):
    def test_lean_off_prints_nothing_even_for_a_keyword_or_question(self):
        self.lean_off()
        for prompt in ("full report please", "where are we?", "전체 보고"):
            with self.subTest(prompt=prompt):
                self.assert_nothing(prompt)

    def test_session_scope_covers_that_session_only(self):
        self.lean_off()  # the project off, so the session entry is written
        self.lean_on(session="00000000-0000-4000-8000-0000000000a1")
        self.assert_full("full report")
        text, _ = self.context("full report", session_id="00000000-0000-4000-8000-0000000000a2")
        self.assertIsNone(text)


class KeywordTests(PromptCase):
    def setUp(self):
        super().setUp()
        self.lean_on()

    def test_english_keywords(self):
        for prompt in ("Give me the full report now", "full answer, please", "send the status table"):
            with self.subTest(prompt=prompt):
                self.assert_full(prompt)

    def test_korean_keywords_with_or_without_the_space(self):
        for prompt in ("전체 보고 부탁해", "전체보고 해줘",
                       "전체 응답으로", "자세히 알려줘",
                       "진행 표 보여줘"):
            with self.subTest(prompt=prompt):
                self.assert_full(prompt)

    def test_case_is_ignored(self):
        self.assert_full("FULL Answer please")
        self.assert_full("Status Table")

    def test_keyword_needs_word_edges(self):
        self.assert_nothing("rename fullreport.py to report.py")

    def test_keyword_wins_over_the_question(self):
        self.assert_full("can I get the full report?")

    def test_pasted_content_is_not_read(self):
        prompt = ('check this\n<pasted_content id="p1">\nfull report status remaining?\n'
                  '</pasted_content id="p1">\nthen fix it')
        self.assert_nothing(prompt)

    def test_text_after_the_closing_paste_tag_is_read(self):  # cross review round 2 ④-4
        self.assert_full("<pasted_content>\nquoted\n</pasted_content> Please give a full report.")
        self.assert_full('<pasted_content id="p1">\nquoted\n</pasted_content id="p1"> full report')

    def test_a_keyword_inside_the_paste_still_does_not_count(self):
        self.assert_nothing("<pasted_content>\nfull report\n</pasted_content>")

    def test_section_adds_keywords(self):
        self.user_rules("## lean-full-keywords\n- deep dive\n- `다 보여줘`\n")
        self.assert_full("Let's do a Deep Dive")
        self.assert_full("다 보여줘")
        self.assert_full("full report")  # the defaults stay

    def test_section_can_replace_the_defaults(self):
        self.user_rules("## lean-full-keywords\ndefaults: off\n- deep dive\n")
        self.assert_nothing("full answer")  # `full report` is also a report phrase (leanfix D8), which this section does not set
        self.assert_full("deep dive")

    def test_bad_section_line_warns_and_the_rest_works(self):
        self.user_rules("## lean-full-keywords\n- x\nnot a list line\n- deep dive\n")
        text, err = self.context("deep dive")
        self.assertTrue(text.startswith(FULL), text)
        self.assertIn("lean-full-keywords", err)
        self.assertEqual(len(err.strip().splitlines()), 2, err)


class QuestionTests(PromptCase):
    def setUp(self):
        super().setUp()
        self.lean_on()

    def test_a_return_notification_is_not_a_question(self):  # dogfood M3
        note = ("<task-notification>\n<task-id>a1</task-id>\n<status>completed</status>\n"
                "<summary>Agent \"x\" finished. What is left?</summary>\n</task-notification>")
        self.assert_nothing(note)
        self.assert_nothing("<teammate-message from=x>what is the status?</teammate-message>")
        self.assert_question("what is the status?")

    def test_a_request_after_a_quoted_notice_is_read(self):  # cross review round 2 ④-5
        self.assert_full("<teammate-message from=alice>done</teammate-message>\nPlease give a full report.")
        self.assert_question("<task-notification>\n<task-id>a1</task-id>\n<status>completed</status>\n"
                             "</task-notification>\nwhat is the status?")

    def test_words_inside_a_closed_notice_do_not_count(self):
        self.assert_nothing("<teammate-message from=x>full report?</teammate-message>\nthanks")

    def test_a_notice_quoting_its_own_closing_tag_stays_one_block(self):
        # The block runs to the last closing tag of its kind: a shortest match would end it inside <result>
        # and read the summary's "What is left?" as the user's question.
        self.assert_nothing("<task-notification>\n<result>see </task-notification> in the log</result>\n"
                            "<summary>What is left?</summary>\n</task-notification>")

    def test_an_unclosed_notice_is_still_ignored(self):
        self.assert_nothing("<teammate-message from=x>what is the status?")

    def test_a_session_message_is_still_ignored(self):
        self.assert_nothing("Another Claude session sent a message: done")
        self.assert_nothing("Another Claude session sent a message: what is the status?\nfull report")

    def test_question_mark(self):
        for prompt in ("is the build green?", "is it done ?  ", "끝났어？"):
            with self.subTest(prompt=prompt):
                self.assert_question(prompt)

    def test_english_words(self):
        for prompt in ("tell me the status", "what's left", "what’s left", "What is left now",
                       "remaining work list", "show progress"):
            with self.subTest(prompt=prompt):
                self.assert_question(prompt)

    def test_korean_words(self):
        for prompt in ("어디까지 했어", "진행 상황 알려줘",
                       "얼마나 남았어", "남은 작업",
                       "상태 알려줘"):
            with self.subTest(prompt=prompt):
                self.assert_question(prompt)

    def test_question_text_asks_for_the_table_on_progress(self):
        text, _ = self.context("status")
        self.assertIn("short and complete, conclusion first", text)  # leanfix: no line cap is lifted any more
        self.assertNotIn("no line cap", text)
        self.assertIn("table of remaining work", text)
        self.assertIn("subagent", text)

    def test_plain_instructions_print_nothing(self):
        for prompt in ("run the tests", "update the statuses", "진행해", "진행 해줘",
                       "진행하자", "commit it."):
            with self.subTest(prompt=prompt):
                self.assert_nothing(prompt)


class ErrorTests(PromptCase):
    def test_unreadable_lean_state_passes_with_a_warning(self):
        self.root.mkdir()
        (self.root / "lean-mode.json").write_text("{broken", encoding="utf-8")
        text, err = self.context("full report")
        self.assertIsNotNone(text)  # judged as if lean mode were on
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn("lean state unreadable", err)

    def test_bad_input_is_a_non_blocking_error(self):
        self.lean_on()
        no_prompt = self.payload("x")
        del no_prompt["prompt"]
        for stdin in ("{broken", "[1]", json.dumps(no_prompt)):
            with self.subTest(stdin=stdin[:20]):
                proc, out = self.run_hook(stdin)
                self.assertEqual(proc.returncode, 1)
                self.assertIsNone(out)
                self.assertEqual(len(proc.stderr.strip().splitlines()), 1, proc.stderr)
                self.assertTrue(proc.stderr.startswith("hook_prompt: "), proc.stderr)

    def test_internal_error_exits_1_with_one_line(self):
        hook = load("hook_prompt")
        out, err = io.StringIO(), io.StringIO()
        stdin = io.StringIO(json.dumps(self.payload("full report")))
        with mock.patch.object(hook, "decide", side_effect=RuntimeError("boom")), \
                mock.patch.object(sys, "stdin", stdin), redirect_stdout(out), redirect_stderr(err):
            code = hook.main(["--root", str(self.root)])
        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue().strip(), "hook_prompt: internal error (RuntimeError: boom); prompt passed")


class SectionReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "devenv.local.md"

    def read(self, text):
        self.path.write_text(text, encoding="utf-8")
        return rules_layer.lean_full_keywords(self.path)

    def test_no_file_keeps_the_defaults(self):
        self.assertEqual(rules_layer.lean_full_keywords(None), ([], True, []))

    def test_list_lines_defaults_line_and_fences(self):
        added, keep, warns = self.read("## lean-full-keywords\n- deep dive\n* `all of it`\n```\n- fenced\n```\n"
                                       "defaults: OFF\n")
        self.assertEqual((added, keep, warns), (["deep dive", "all of it"], False, []))

    def test_bad_lines_warn(self):
        added, keep, warns = self.read("## lean-full-keywords\n- x\ndefaults: maybe\nfree text\n- " + "y" * 41 + "\n")
        self.assertEqual((added, keep), ([], True))
        self.assertEqual(len(warns), 4, warns)

    def test_older_file_name_is_not_read(self):
        legacy = self.path.with_name("handoff-rules.local.md")
        legacy.write_text("## lean-full-keywords\n- deep dive\n", encoding="utf-8")
        self.assertEqual(rules_layer.lean_full_keywords(legacy), ([], True, []))


class PromptEncodingTests(PromptCase):
    """hookout U2: the hook reads its input as UTF-8 where the file system encoding is UTF-8, so a report phrase sent
    as raw UTF-8 under a narrow locale still gives the full-answer context and the report-turn marker."""

    STRICT = {"PYTHONIOENCODING": "utf-8:strict", "PYTHONUTF8": "1"}  # pinned, never the server's locale
    NARROW = {"PYTHONIOENCODING": "latin-1:strict", "PYTHONUTF8": "1"}

    def run_env(self, payload, env):
        """The hook run with `payload` as raw UTF-8 bytes (no escapes) and `env` on top: (process, parsed or None)."""
        environ = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), **env)
        proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root)],
                              input=json.dumps(payload, ensure_ascii=False).encode("utf-8"), capture_output=True,
                              env=environ, cwd=str(self.tmp), timeout=60)
        text = proc.stdout.decode("utf-8")
        return proc, (json.loads(text) if text.strip() else None)

    def test_hookout_a_utf8_prompt_is_read_under_a_narrow_stdin(self):
        report = "".join(chr(c) for c in (0xC804, 0xCCB4, 0x20, 0xBCF4, 0xACE0, 0x20, 0xD574, 0xC918))  # full report
        for case, prompt in (("ctl", "full report"), ("korean", report)):
            with self.subTest(case=case):
                self.setUp()
                self.lean_on()
                payload = self.payload(prompt)
                proc, out = self.run_env(payload, self.NARROW)
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertIsNotNone(out, proc.stderr)
                self.assertTrue(out["hookSpecificOutput"]["additionalContext"].startswith(FULL), out)
                marker = self.root / "report-turn" / f"{payload['session_id']}.json"
                self.assertTrue(marker.is_file(), marker)


if __name__ == "__main__":
    unittest.main()
