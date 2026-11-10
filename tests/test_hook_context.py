"""Tests for scripts/hook_context.py (Stop hook: context usage notice and the handoff stop block) and the
`## context-guard` section reader in scripts/rules_layer.py.

Every run uses a temporary HOME (user rules layer, handoffs folder) and a temporary state folder (`--root`),
so the real ~/.claude is never read or written. Transcripts are written per test with one usage record
whose token total gives the wanted percentage of the window.
"""
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "hook_context.py"
FIXTURES = ROOT / "tests" / "fixtures"
SESSION = "00000000-0000-4000-8000-0000000000c7"
OTHER_SESSION = "00000000-0000-4000-8000-0000000000c8"
BIG = "claude-opus-5-5"  # a 5-generation model: 1,000,000-token window unless set otherwise
OLD = "claude-sonnet-4-5"  # an older model: 200,000-token window


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test_ctx", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rules_layer = load("rules_layer")
devenv_state = load("devenv_state")


def usage_record(tokens, model=BIG, sidechain=False):
    return {"type": "assistant", "isSidechain": sidechain, "sessionId": SESSION,
            "message": {"model": model, "role": "assistant", "content": [{"type": "text", "text": "x"}],
                        "usage": {"input_tokens": 0, "cache_creation_input_tokens": 0,
                                  "cache_read_input_tokens": tokens, "output_tokens": 10}}}


class ContextCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.root = self.tmp / "state"
        self.proj = self.tmp / "proj"
        self.proj.mkdir()
        self.transcript = self.tmp / "transcript.jsonl"

    # --- inputs ---------------------------------------------------------------------------------------
    def write_transcript(self, *records, raw=None):
        text = raw if raw is not None else "".join(json.dumps(r) + "\n" for r in records)
        self.transcript.write_text(text, encoding="utf-8")

    def at(self, percent, model=BIG):
        """A transcript whose last usage is `percent` of the model's window."""
        window = 1_000_000 if model == BIG else 200_000
        self.write_transcript(usage_record(window * percent // 100, model))

    def payload(self, **changes):
        data = json.loads((FIXTURES / "hooks" / "context_stop.json").read_text(encoding="utf-8"))
        data["cwd"] = str(self.proj)
        data["transcript_path"] = str(self.transcript)
        data.update(changes)
        return data

    def user_rules(self, text):
        (self.home / ".claude" / "devenv.local.md").write_text(text, encoding="utf-8")

    def handoff(self, session, name="2026-11-10-demo-session.tmp"):
        folder = self.home / ".claude" / "handoffs"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_text(f"# Session: demo\n**Date:** 2026-11-10\n**Session:** {session}\n\n## Current State\n",
                        encoding="utf-8")
        return path

    # --- running --------------------------------------------------------------------------------------
    def run_hook(self, payload=None, *, script=SCRIPT, root=None):
        stdin = payload if isinstance(payload, str) else json.dumps(payload if payload is not None else self.payload())
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        proc = subprocess.run([sys.executable, str(script), "--root", str(root or self.root)], input=stdin,
                              capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.tmp),
                              timeout=60)
        out = json.loads(proc.stdout) if proc.stdout.strip() else None
        return proc, out

    def assert_silent(self, proc, out):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIsNone(out, proc.stdout)

    def assert_notice(self, proc, out, percent):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out, {"systemMessage": f"context {percent}%"})

    def assert_blocked(self, proc, out):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIsNotNone(out, "expected a block")
        self.assertEqual(out.get("decision"), "block", out)
        return out["reason"]


class ThresholdTests(ContextCase):
    def test_69_percent_prints_nothing(self):
        self.at(69)
        proc, out = self.run_hook()
        self.assert_silent(proc, out)
        self.assertEqual(proc.stderr, "")

    def test_70_percent_notices_once_per_10_percent_step(self):
        self.at(70)
        self.assert_notice(*self.run_hook(), 70)
        self.assert_silent(*self.run_hook())
        self.at(79)
        self.assert_silent(*self.run_hook())
        self.at(80)
        self.assert_notice(*self.run_hook(), 80)

    def test_falling_below_warn_lets_the_step_notice_again(self):
        self.at(71)
        self.assert_notice(*self.run_hook(), 71)
        self.at(40)
        self.assert_silent(*self.run_hook())
        self.at(72)
        self.assert_notice(*self.run_hook(), 72)

    def test_93_percent_does_not_block(self):
        self.at(93)
        proc, out = self.run_hook()
        self.assert_notice(proc, out, 93)
        self.assertNotIn("decision", out)

    def test_94_percent_blocks_with_the_handoff_instruction(self):
        self.at(94)
        reason = self.assert_blocked(*self.run_hook())
        self.assertIn("94%", reason)
        self.assertIn("/devenv:handoff", reason)
        self.assertIn("end the turn", reason)
        self.assertIn("/compact only when the user asks", reason)
        self.assertIn("block 1 of 2", reason)

    def test_two_blocks_per_session_then_it_passes(self):
        self.at(95)
        self.assert_blocked(*self.run_hook())
        self.assertIn("block 2 of 2", self.assert_blocked(*self.run_hook()))
        self.assert_silent(*self.run_hook())
        self.assert_silent(*self.run_hook())

    def test_block_count_is_per_session(self):
        self.at(95)
        self.assert_blocked(*self.run_hook())
        self.assert_blocked(*self.run_hook())
        self.assert_blocked(*self.run_hook(self.payload(session_id=OTHER_SESSION)))

    def test_fixture_transcript_reads_the_last_main_thread_usage(self):
        # last record is synthetic, one before it a sidechain; the last real main-thread usage is 72%
        shutil.copy(FIXTURES / "transcript" / "context_usage.jsonl", self.transcript)
        self.assert_notice(*self.run_hook(), 72)

    def test_a_later_sidechain_record_does_not_count(self):
        self.write_transcript(usage_record(720_000), usage_record(990_000, sidechain=True))
        self.assert_notice(*self.run_hook(), 72)


class PassThroughTests(ContextCase):
    def test_stop_hook_active_passes(self):
        self.at(99)
        self.assert_silent(*self.run_hook(self.payload(stop_hook_active=True)))

    def test_user_abort_passes(self):
        self.at(99)
        for changes in ({"user_requested": True}, {"stop_reason": "aborted"}, {"stop_reason": "user_cancel"}):
            with self.subTest(changes=changes):
                self.assert_silent(*self.run_hook(self.payload(**changes)))

    def test_context_limit_stop_passes(self):
        self.at(99)
        for reason in ("context_limit", "max_tokens", "Context window exceeded"):
            with self.subTest(reason=reason):
                self.assert_silent(*self.run_hook(self.payload(stop_reason=reason)))

    def test_subagent_or_teammate_passes(self):
        self.at(99)
        self.assert_silent(*self.run_hook(self.payload(agent_id="a0123456789abcdef")))

    def test_handoff_written_after_the_block_passes(self):
        self.at(96)
        self.assert_blocked(*self.run_hook())
        self.handoff(OTHER_SESSION, "2026-11-10-other-session.tmp")
        self.assert_blocked(*self.run_hook())  # another session's handoff does not count
        self.handoff(SESSION)
        self.assert_silent(*self.run_hook(self.payload(session_id=SESSION)))

    def test_fresh_handoff_before_any_block_passes_and_an_old_one_does_not(self):
        self.at(96)
        path = self.handoff(SESSION)
        self.assert_silent(*self.run_hook())
        old = time.time() - 3600
        os.utime(path, (old, old))
        self.assert_blocked(*self.run_hook())

    def test_lean_mode_does_not_matter(self):
        self.at(96)
        devenv_state.lean_set(True, str(self.proj), root=self.root)
        self.assert_blocked(*self.run_hook())
        self.root.joinpath("lean-mode.json").write_text("{broken", encoding="utf-8")
        self.assert_blocked(*self.run_hook())


class UnknownUsageTests(ContextCase):
    def assert_passed_with_warning(self, proc, out):
        self.assert_silent(proc, out)
        lines = proc.stderr.strip().splitlines()
        self.assertEqual(len(lines), 1, proc.stderr)
        self.assertIn("context usage unknown", lines[0])

    def test_missing_transcript_passes_with_a_warning(self):
        self.assert_passed_with_warning(*self.run_hook(self.payload(transcript_path=str(self.tmp / "none.jsonl"))))

    def test_no_transcript_path_passes_with_a_warning(self):
        data = self.payload()
        del data["transcript_path"]
        self.assert_passed_with_warning(*self.run_hook(data))

    def test_broken_transcript_passes_with_a_warning(self):
        self.write_transcript(raw="{not json\n\x00\x01garbage\n{\"type\": \"assistant\"}\n")
        self.assert_passed_with_warning(*self.run_hook())

    def test_transcript_without_usage_passes_with_a_warning(self):
        self.write_transcript({"type": "user", "message": {"role": "user", "content": "hi"}})
        self.assert_passed_with_warning(*self.run_hook())

    def test_state_that_cannot_be_written_never_blocks(self):
        self.at(99)
        blocker = self.tmp / "not-a-folder"
        blocker.write_text("x", encoding="utf-8")
        proc, out = self.run_hook(root=blocker)
        self.assert_silent(proc, out)
        self.assertIn("state not written", proc.stderr)

    def test_input_that_is_not_json_is_a_non_blocking_error(self):
        for stdin in ("{broken", "[1, 2]"):
            with self.subTest(stdin=stdin):
                proc, out = self.run_hook(stdin)
                self.assertEqual(proc.returncode, 1)
                self.assertIsNone(out)
                self.assertEqual(len(proc.stderr.strip().splitlines()), 1, proc.stderr)
                self.assertTrue(proc.stderr.startswith("hook_context: "), proc.stderr)

    def test_internal_error_exits_1_with_one_line_and_never_blocks(self):
        hook = load("hook_context")
        self.at(99)
        stdin = io.StringIO(json.dumps(self.payload()))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(hook, "decide", side_effect=RuntimeError("boom")), \
                mock.patch.object(sys, "stdin", stdin), redirect_stdout(out), redirect_stderr(err):
            code = hook.main(["--root", str(self.root)])
        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue().strip(), "hook_context: internal error (RuntimeError: boom); stop not blocked")


class WindowTests(ContextCase):
    def test_older_model_uses_the_standard_window(self):
        self.write_transcript(usage_record(188_000, OLD))
        self.assert_blocked(*self.run_hook())

    def test_new_generation_model_uses_the_large_window(self):
        self.write_transcript(usage_record(188_000, BIG))
        self.assert_silent(*self.run_hook())

    def test_usage_over_the_standard_window_means_the_large_window(self):
        self.write_transcript(usage_record(250_000, OLD), usage_record(150_000, OLD))
        self.assert_silent(*self.run_hook())  # 15% of 1,000,000, not 75% of 200,000

    def test_one_m_suffix_means_the_large_window(self):
        self.write_transcript(usage_record(188_000, OLD + "[1m]"))
        self.assert_silent(*self.run_hook())

    def test_window_from_the_user_layer(self):
        self.user_rules("## context-guard\nwindow: 200000\n")
        self.write_transcript(usage_record(188_000, BIG))
        self.assert_blocked(*self.run_hook())


class SettingsTests(ContextCase):
    def test_section_changes_the_levels(self):
        self.user_rules("## context-guard\nwarn: 50\nblock: 60\nmax-blocks: 1\n")
        self.at(49)
        self.assert_silent(*self.run_hook())
        self.at(55)
        self.assert_notice(*self.run_hook(), 55)
        self.at(60)
        self.assertIn("block 1 of 1", self.assert_blocked(*self.run_hook()))
        self.assert_silent(*self.run_hook())

    def test_bad_values_fall_back_to_the_defaults_with_a_warning(self):
        self.user_rules("## context-guard\nwarn: many\nblock: 99\nmax-blocks: 0\n")
        self.at(69)
        proc, out = self.run_hook()
        self.assert_silent(proc, out)
        for key in ("warn", "block", "max-blocks"):
            self.assertIn(f"context-guard {key}", proc.stderr)
        self.at(94)
        self.assertIn("block 1 of 2", self.assert_blocked(*self.run_hook()))

    def test_warn_not_below_block_uses_both_defaults(self):
        self.user_rules("## context-guard\nwarn: 90\nblock: 80\n")
        self.at(85)
        proc, out = self.run_hook()
        self.assert_notice(proc, out, 85)  # warn 70, block 94 again
        self.assertIn("warn must be below block", proc.stderr)
        self.at(94)
        self.assert_blocked(*self.run_hook())

    def test_off_turns_the_hook_off(self):
        self.user_rules("## context-guard\noff: true\n")
        self.at(99)
        proc, out = self.run_hook()
        self.assert_silent(proc, out)
        self.assertEqual(proc.stderr, "")

    def test_project_layer_section_is_not_applied(self):
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True, capture_output=True)
        folder = self.proj / ".claude"
        folder.mkdir()
        (folder / "devenv.local.md").write_text("## context-guard\noff: true\nblock: 97\n", encoding="utf-8")
        self.at(95)
        self.assert_blocked(*self.run_hook())


class SectionReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "devenv.local.md"

    def read(self, text):
        self.path.write_text(text, encoding="utf-8")
        return rules_layer.context_guard(self.path)

    def test_defaults_without_a_file_or_section(self):
        expected = {"warn": 70, "block": 94, "max-blocks": 2, "off": False, "window": None}
        self.assertEqual(rules_layer.context_guard(None), (expected, []))
        self.assertEqual(self.read("# rules\n## lean-limits\nread_lines: 500\n"), (expected, []))

    def test_valid_values_and_list_lines(self):
        values, warns = self.read("## context-guard: my levels\n- warn: 60\n* block: 97\nmax-blocks: 5\n"
                                  "off: false\nwindow: 2000000\n")
        self.assertEqual(warns, [])
        self.assertEqual(values, {"warn": 60, "block": 97, "max-blocks": 5, "off": False, "window": 2000000})

    def test_range_edges(self):
        cases = [("block: 49", "block", 94, True), ("block: 98", "block", 94, True), ("block: 80", "block", 80, False), ("block: 50", "block", 94, True),
                 ("max-blocks: 6", "max-blocks", 2, True), ("max-blocks: 1", "max-blocks", 1, False),
                 ("window: 99999", "window", None, True), ("window: 2000001", "window", None, True),
                 ("off: maybe", "off", False, True), ("off: TRUE", "off", True, False), ("warn: 0", "warn", 70, True),
                 ("block: -5", "block", 94, True), ("block: 9.5", "block", 94, True)]
        for line, key, value, warned in cases:
            with self.subTest(line=line):
                values, warns = self.read(f"## context-guard\n{line}\n")
                self.assertEqual(values[key], value)
                self.assertEqual(bool(warns), warned, warns)

    def test_unknown_key_warns_and_fenced_lines_are_ignored(self):
        values, warns = self.read("## context-guard\n```\nblock: 60\n```\nspeed: 3\n")
        self.assertEqual(values["block"], 94)
        self.assertEqual(warns, [f"WARNING: context-guard unknown key in {self.path}: speed"])

    def test_older_file_name_is_not_read(self):
        legacy = self.path.with_name("handoff-rules.local.md")
        legacy.write_text("## context-guard\noff: true\n", encoding="utf-8")
        self.assertFalse(rules_layer.context_guard(legacy)[0]["off"])


if __name__ == "__main__":
    unittest.main()
