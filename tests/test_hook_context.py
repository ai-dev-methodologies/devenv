"""Tests for scripts/hook_context.py (Stop hook: context usage notice and the handoff stop block) and the
`## context-guard` section reader in scripts/rules_layer.py.

Every run uses a temporary HOME (user rules layer, handoffs folder) and a temporary state folder (`--root`),
so the real ~/.claude is never read or written. Transcripts are written per test with one usage record
whose token total gives the wanted percentage of the window.
"""
import errno
import importlib.util
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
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
hook_context = load("hook_context")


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
        # no last_assistant_message here: the wait for a late record is TranscriptLagTests' subject
        self.assert_passed_with_warning(*self.run_hook(self.payload(last_assistant_message="")))

    def test_transcript_without_usage_passes_with_a_warning(self):
        self.write_transcript({"type": "user", "message": {"role": "user", "content": "hi"}})
        self.assert_passed_with_warning(*self.run_hook(self.payload(last_assistant_message="")))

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


class CompactionPointTests(ContextCase):
    """Claude Code compacts at window - min(max output, 20000) - 13000: the block must come before that."""

    def settings(self, data):
        path = self.home / ".claude" / "settings.json"
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def tokens(self, n, model):
        """One stop at `n` tokens, in a session of its own so earlier blocks do not count."""
        self.write_transcript(usage_record(n, model))
        self.calls = getattr(self, "calls", 0) + 1
        return self.run_hook(self.payload(session_id=f"compaction-{self.calls}"))

    def test_standard_window_blocks_before_compaction(self):
        haiku = "claude-haiku-4-5"
        self.assert_notice(*self.tokens(160_000, haiku), 80)
        proc, out = self.tokens(162_000, haiku)  # 81%; Claude Code compacts at 167,000 (83.5%)
        self.assert_blocked(proc, out)
        self.assertIn("block level 81%, set to 94% and lowered to stay before auto-compaction at about 83%",
                      out["reason"])

    def test_large_window_keeps_the_set_level(self):
        self.assert_notice(*self.tokens(930_000, BIG), 93)
        proc, out = self.tokens(940_000, BIG)
        self.assert_blocked(proc, out)
        self.assertIn("block level 94%; auto-compaction at about 96%", out["reason"])

    def test_a_smaller_auto_compact_window_lowers_block_and_warn(self):
        self.settings({"modelSettings": {"claude-opus-5-5": {"autoCompactWindow": 500000}}})
        self.assert_silent(*self.tokens(330_000, BIG))  # warn moves below the block: 44 - 10 = 34
        self.assert_notice(*self.tokens(350_000, BIG), 35)
        proc, out = self.tokens(440_000, BIG)  # compaction at 467,000 (46.7%), block 44
        self.assert_blocked(proc, out)
        self.assertIn("block level 44%", out["reason"])

    def test_top_level_window_and_provider_spelling_of_the_model_key(self):
        self.settings({"autoCompactWindow": 500000})
        self.assert_blocked(*self.tokens(440_000, BIG))
        self.settings({"modelSettings": {"claude-opus-5-5": {"autoCompactWindow": 500000}}})
        self.assert_blocked(*self.tokens(440_000, "us.anthropic.claude-opus-5-5-v1:0"))

    def test_auto_value_keeps_the_model_window(self):
        self.settings({"modelSettings": {"claude-opus-5-5": {"autoCompactWindow": "auto"}}})
        self.assert_silent(*self.tokens(440_000, BIG))  # 44% of the model's own window, under warn
        self.assert_blocked(*self.tokens(940_000, BIG))

    def test_unreadable_settings_keep_the_block_before_the_window_compaction(self):
        for raw in ("", "{bad", "{not json"):
            with self.subTest(raw=raw):
                self.settings(raw)
                proc, out = self.tokens(168_000, "claude-haiku-4-5")  # 84%: just past compaction at 83.5%
                self.assert_blocked(proc, out)
                self.assertIn("block level 81%", out["reason"])
                self.assertIn("settings.json unreadable", proc.stderr)

    def test_value_shapes(self):
        cases = [  # (value, model, tokens, expect block, level in the reason)
            (250000.0, BIG, 200_000, True, "block level 19%"),
            ("200000", BIG, 170_000, True, "block level 14%"),
            ("500k", BIG, 440_000, True, "block level 44%"),
            ("1m", BIG, 940_000, True, "block level 94%"),
            (200, BIG, 140_000, True, "block level 14%"),
            ("auto", BIG, 930_000, False, None),
            (50000, "claude-haiku-4-5", 168_000, True, "block level 81%"),
            ("2m", BIG, 950_000, True, "block level 94%"),
            ("lots", "claude-haiku-4-5", 162_000, True, "block level 81%"),
            (True, "claude-haiku-4-5", 162_000, True, "block level 81%"),
        ]
        for value, model, tokens, blocked, level in cases:
            with self.subTest(value=value, model=model):
                self.settings({"autoCompactWindow": value})
                proc, out = self.tokens(tokens, model)
                if blocked:
                    self.assert_blocked(proc, out)
                    self.assertIn(level, out["reason"])
                else:
                    self.assertFalse(out and out.get("decision") == "block", out)

    def test_values_not_understood_are_said_on_stderr(self):
        self.settings({"autoCompactWindow": "lots"})
        proc, _ = self.tokens(100_000, "claude-haiku-4-5")
        self.assertIn("autoCompactWindow 'lots' not understood", proc.stderr)

    def test_a_block_above_the_compaction_point_is_lowered_and_said(self):
        self.user_rules("## context-guard\nblock: 97\n")
        proc, out = self.tokens(950_000, BIG)
        self.assert_blocked(proc, out)
        self.assertIn("block level 94%, set to 97% and lowered", out["reason"])


class ModelWindowTests(ContextCase):
    def test_provider_prefixed_ids_use_their_model_window(self):
        for model in ("anthropic.claude-opus-5-5", "us.anthropic.claude-opus-5-5-v1:0", "claude-opus-5-5@20260101",
                      "claude-opus-4-6", "claude-sonnet-4-6", "claude-opus-4-7-20260301"):
            with self.subTest(model):
                self.write_transcript(usage_record(190_000, model))
                self.assert_silent(*self.run_hook(self.payload(session_id=f"s{abs(hash(model))}")))

    def test_older_four_generation_ids_stay_on_the_standard_window(self):
        for model in ("claude-haiku-4-5", "claude-sonnet-4-5-20250929", "us.anthropic.claude-haiku-4-5-v1:0"):
            with self.subTest(model):
                self.write_transcript(usage_record(170_000, model))
                self.assert_blocked(*self.run_hook(self.payload(session_id=f"s{abs(hash(model))}")))


class HandoffSignalTests(ContextCase):
    def state_file(self):
        return self.root / "context-guard" / f"{SESSION}.json"

    def test_handoff_after_the_block_passes_until_usage_rises_five_points(self):
        self.at(95)
        self.assert_blocked(*self.run_hook())
        time.sleep(0.05)
        self.handoff(SESSION)
        self.at(96)
        proc, out = self.run_hook()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual({"systemMessage": "context 96%: passed, a handoff was saved after the block; blocks again "
                                           "at 100% (auto-compaction at about 96% may come first)"}, out)
        self.at(100)
        proc, out = self.run_hook()
        self.assert_blocked(proc, out)
        self.assertIn("block 2 of 2", out["reason"])

    def test_handoff_written_after_an_old_block_counts(self):
        now = time.time()
        self.state_file().parent.mkdir(parents=True)
        self.state_file().write_text(json.dumps({"blocks": 1, "blocked_at": now - 7200, "blocked_pct": 95,
                                                 "step": None}), encoding="utf-8")
        path = self.handoff(SESSION)
        os.utime(path, (now - 3600, now - 3600))
        self.at(95)
        proc, out = self.run_hook()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual({"systemMessage": "context 95%: passed, a handoff was saved after the block; blocks again "
                                           "at 100% (auto-compaction at about 96% may come first)"}, out)

    def test_session_line_after_the_first_section_is_not_a_signal(self):
        folder = self.home / ".claude" / "handoffs"
        folder.mkdir(parents=True)
        (folder / "2026-11-10-x-session.tmp").write_text(f"# Session\n\n## Current State\n**Session:** {SESSION}\n",
                                                          encoding="utf-8")
        self.at(95)
        self.assert_blocked(*self.run_hook())


class SurvivingMutationTests(ContextCase):
    def test_percent_rounds_half_up(self):
        self.write_transcript(usage_record(695_000))
        self.assert_notice(*self.run_hook(), 70)

    def test_off_yes_is_not_off(self):
        self.user_rules("## context-guard\noff: yes\n")
        self.at(95)
        proc, out = self.run_hook()
        self.assert_blocked(proc, out)
        self.assertIn("off", proc.stderr)

    def test_synthetic_record_after_a_real_one_is_skipped(self):
        synthetic = usage_record(0)
        synthetic["message"]["model"] = "<synthetic>"
        self.write_transcript(usage_record(950_000), synthetic)
        self.assert_blocked(*self.run_hook())



class TranscriptLagTests(ContextCase):
    """Claude Code 2.1.321 (headless) calls Stop before the turn's last assistant record is in the transcript."""

    def start(self, payload):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        return subprocess.Popen([sys.executable, str(SCRIPT), "--root", str(self.root)], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env,
                                cwd=str(self.tmp))

    def test_waits_for_the_last_message_of_the_turn(self):
        self.write_transcript(usage_record(100_000))  # the turn before: 10%
        payload = self.payload(last_assistant_message="final words")
        proc = self.start(payload)
        proc.stdin.write(json.dumps(payload))
        proc.stdin.flush()
        proc.stdin.close()
        time.sleep(0.4)
        record = usage_record(950_000)
        record["message"]["content"] = [{"type": "text", "text": "final words"}]
        with self.transcript.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
        proc.wait(timeout=30)
        out, err = proc.stdout.read(), proc.stderr.read()
        proc.stdout.close()
        proc.stderr.close()
        self.assertEqual(0, proc.returncode, err)
        self.assertEqual("block", json.loads(out)["decision"], err)
        self.assertNotIn("stale", err)

    def test_a_record_that_never_comes_is_judged_on_what_was_read(self):
        self.write_transcript(usage_record(950_000))
        began = time.monotonic()
        proc, out = self.run_hook(self.payload(last_assistant_message="words never written"))
        elapsed = time.monotonic() - began
        self.assert_blocked(proc, out)
        self.assertIn("stale", proc.stderr)
        self.assertGreaterEqual(elapsed, 1.9)
        self.assertLess(elapsed, 10)

    def test_text_blocks_are_joined_with_newlines(self):
        record = usage_record(950_000)
        record["message"]["content"] = [{"type": "text", "text": "first part"}, {"type": "tool_use", "id": "t"},
                                        {"type": "text", "text": "second part "}]
        self.write_transcript(record)
        began = time.monotonic()
        proc, out = self.run_hook(self.payload(last_assistant_message="first part\nsecond part"))
        self.assertLess(time.monotonic() - began, 1.5, "no wait: the record already holds the message")
        self.assert_blocked(proc, out)
        self.assertNotIn("stale", proc.stderr)

    def test_no_message_field_reads_once(self):
        self.write_transcript(usage_record(950_000))
        payload = self.payload()
        del payload["last_assistant_message"]
        began = time.monotonic()
        proc, out = self.run_hook(payload)
        self.assertLess(time.monotonic() - began, 1.5)
        self.assert_blocked(proc, out)
        self.assertNotIn("stale", proc.stderr)
        proc, out = self.run_hook(self.payload(last_assistant_message="", session_id="empty-message"))
        self.assertNotIn("stale", proc.stderr)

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


lane_ledger = load("lane_ledger")
REASON = "waiting for the reply from the outside reviewer"


class LaneCase(ContextCase):
    """Helpers for the lane check inside the Stop hook: a low-usage transcript, ledger rows and lane files."""

    def setUp(self):
        super().setUp()
        self.at(10)  # low usage: no context output of its own

    def ledger(self):
        return lane_ledger.ledger_file(self.root, lane_ledger.project_key(self.proj))

    def row(self, name, kind="none", evidence="", session=SESSION, op="add", **extra):
        ev = {"op": op, "session": session, "ts": time.time(), "name": name,
              "blockers": [{"kind": kind, "evidence": evidence}], **extra}
        lane_ledger.append_event(self.ledger(), ev)

    def records(self, *recs):
        with self.transcript.open("a", encoding="utf-8") as fh:
            for r in recs:
                fh.write(json.dumps(r) + "\n")

    def user_input(self, text="go on"):
        self.records({"type": "user", "uuid": f"u-{time.time_ns()}", "origin": {"kind": "human"},
                      "turnOrigin": "human", "timestamp": "2026-11-11T00:00:00Z", "message": {"content": text}})

    def feedback(self):
        self.records({"type": "user", "timestamp": "2026-11-11T00:00:01Z",
                      "message": {"content": "Stop hook feedback:\n[devenv] lane check"}})

    def lane(self, agent_id, name, finished=None):
        folder = self.transcript.with_suffix("") / "subagents"
        folder.mkdir(parents=True, exist_ok=True)
        meta = {"agentType": "worker", "name": name, "description": name, "requestShape": "background"}
        if finished is not None:
            meta["finished"] = finished
        (folder / f"agent-{agent_id}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        (folder / f"agent-{agent_id}.jsonl").write_text(json.dumps(
            {"type": "user", "timestamp": "2026-11-11T00:00:00Z", "message": {"content": "work"}}) + "\n",
            encoding="utf-8")

    def stop(self, **changes):
        return self.run_hook(self.payload(**changes))


class LaneStopTests(LaneCase):
    """The lane check inside the Stop hook (lane_ledger.stop_verdict): blocks, the per-turn cap, the merge with the
    context output, and the cases where it stays out."""

    def test_no_signal_no_output_and_no_lane_file(self):  # AC13
        self.assert_silent(*self.stop())
        self.assertFalse((self.root / "lanes").exists())

    def test_a_row_without_a_holding_blocker_blocks(self):  # AC14
        self.row("wu-3")
        reason = self.assert_blocked(*self.stop())
        for text in ("1 problem", "wu-3", "never a blocker", "dispatch", "lane_ledger.py defer", "lane_ledger.py drop",
                     "lane block 1 of 3"):
            self.assertIn(text, reason)

    def test_a_holding_row_passes_silently(self):
        self.row("wu-3", "declared", REASON)
        self.assert_silent(*self.stop())

    def test_a_hand_written_table_blocks_and_the_ledger_output_passes(self):  # AC15
        self.row("wu-3", "declared", REASON)
        reason = self.assert_blocked(*self.stop(last_assistant_message="| 1 |\nremaining 5 min · done by 10:00"))
        self.assertIn("lane_ledger.py table", reason)
        h = lane_ledger.ledger_hash(lane_ledger.read_events(self.ledger()), SESSION)
        self.assert_silent(*self.stop(last_assistant_message=f"remaining 5 min · done by 10:00 · rows 0 · ledger {h}"))
        self.assert_silent(*self.stop(last_assistant_message="```\nremaining 5 min · done by 10:00\n```"))
        self.assert_blocked(*self.stop(last_assistant_message="remaining 5 min · done by 10:00 · ledger 000000000000"))

    def test_a_return_not_handled_passes_with_one_line(self):  # AC12 at the stop; returnseen2: a return alone passes
        self.lane("a1111111111111111", "bg", finished=True)
        proc, out = self.stop()
        self.assertEqual((0, ["systemMessage"]), (proc.returncode, list(out or {})), proc.stderr)
        self.assertEqual(1, len(out["systemMessage"].splitlines()), out)
        self.assertIn("bg (`lanes return a1111111111111111`)", out["systemMessage"])

    def test_three_blocks_per_turn_then_a_notice_and_again_next_turn(self):  # AC16
        self.user_input()
        self.row("wu-3")
        for active in (False, True, False):  # stop_hook_active either way: the turn start decides
            self.assert_blocked(*self.stop(stop_hook_active=active))
            self.feedback()
        proc, out = self.stop(stop_hook_active=True)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertNotIn("decision", out)
        self.assertIn("lane check blocked 3 times this turn; unresolved: wu-3", out["systemMessage"])
        self.assertIn("blocks again next turn", out["systemMessage"])
        self.user_input("next")
        self.assertIn("lane block 1 of 3", self.assert_blocked(*self.stop()))

    def test_without_a_turn_start_the_cap_still_holds(self):  # AC16 when the transcript has no turn start
        self.row("wu-3")
        for _ in range(3):
            self.assert_blocked(*self.stop(stop_hook_active=False))
        proc, out = self.stop(stop_hook_active=False)
        self.assertNotIn("decision", out or {})
        self.assertIn("blocked 3 times", out["systemMessage"])

    def test_a_passing_stop_resets_the_count(self):  # AC16: "nothing to block" puts the count back to 0
        self.row("wu-3")
        self.assert_blocked(*self.stop())
        self.assert_blocked(*self.stop())
        self.row("wu-3", "declared", REASON, op="defer")
        self.assert_silent(*self.stop())
        self.row("wu-4")
        for _ in range(3):
            self.assert_blocked(*self.stop())

    def test_context_warning_and_lane_block_are_one_object(self):  # AC17
        self.at(75)
        self.row("wu-3")
        proc, out = self.stop()
        self.assertEqual(("block", "context 75%"), (out.get("decision"), out.get("systemMessage")), out)
        self.assertIn("wu-3", out["reason"])

    def test_usage_at_the_block_level_leaves_the_lane_check_out(self):  # AC17
        self.row("wu-3")
        self.at(96)
        reason = self.assert_blocked(*self.stop())
        self.assertIn("/devenv:handoff", reason)
        self.assertNotIn("wu-3", reason)
        self.at(99)
        self.assert_silent(*self.stop(stop_hook_active=True))  # context passes the second stop, lanes stay out

    def test_a_lane_error_keeps_the_context_output(self):  # AC18
        self.at(75)
        self.ledger().parent.mkdir(parents=True)
        self.ledger().mkdir()  # reading the ledger raises
        proc, out = self.stop()
        self.assertEqual(0, proc.returncode)
        self.assertNotIn("decision", out)
        lines = out["systemMessage"].splitlines()
        self.assertEqual("context 75%", lines[0])
        self.assertTrue(lines[1].startswith("[devenv] lane check error (IsADirectoryError"), lines)  # H1: shown
        self.assertEqual(1, len(proc.stderr.strip().splitlines()), proc.stderr)
        self.assertTrue(proc.stderr.startswith("hook_context: lane check error"), proc.stderr)

    def test_a_drop_shows_once_at_the_next_stop(self):  # AC19
        self.row("wu-3", "declared", REASON)
        self.assert_silent(*self.stop())
        lane_ledger.append_event(self.ledger(), {"op": "drop", "session": SESSION, "ts": time.time(),
                                                 "name": "wu-3", "note": "merged into wu-4"})
        proc, out = self.stop()
        self.assertEqual({"systemMessage": "lane dropped: wu-3 (merged into wu-4)"}, out)
        self.assert_silent(*self.stop())

    def test_other_sessions_rows_do_not_block(self):  # AC20
        self.row("theirs", session=OTHER_SESSION)
        self.assert_silent(*self.stop())

    def test_context_guard_off_keeps_the_lane_check_and_lane_off_drops_it(self):  # AC21
        self.row("wu-3")
        self.user_rules("## context-guard\noff: true\n")
        self.assert_blocked(*self.stop())
        self.user_rules("## lane-ledger\noff: true\n")
        self.assert_silent(*self.stop())

    def test_subagent_abort_and_limit_stops_have_no_lane_check(self):
        self.row("wu-3")
        for changes in ({"agent_id": "a0123456789abcdef"}, {"user_requested": True}, {"stop_reason": "max_tokens"}):
            with self.subTest(changes):
                self.assert_silent(*self.stop(**changes))
        sub = self.transcript.with_suffix("") / "subagents" / "agent-a1.jsonl"
        sub.parent.mkdir(parents=True, exist_ok=True)
        sub.write_text(self.transcript.read_text(encoding="utf-8"), encoding="utf-8")
        self.assert_silent(*self.run_hook(self.payload(transcript_path=str(sub))))

    def test_a_count_file_that_cannot_be_written_passes_and_tells_the_user(self):  # H1
        self.row("wu-3")
        (self.root / "lanes" / "stop").write_text("not a folder", encoding="utf-8")
        for _ in range(2):  # every stop, not once
            proc, out = self.stop()
            self.assertEqual(0, proc.returncode)
            self.assertNotIn("decision", out or {})
            self.assertIn("[devenv] lane check could not record its block count", out["systemMessage"])
            self.assertIn("unresolved: wu-3", out["systemMessage"])


class LaneLabelTests(LaneCase):
    """H3: a user layer that turns the end line and the column names Korean is followed by the table and the stop."""

    def setUp(self):
        super().setUp()
        self.root = self.home / ".claude" / "state"  # the command reads the home's state folder; the hook gets it too

    def table(self):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), CLAUDE_CODE_SESSION_ID=SESSION)
        proc = subprocess.run([sys.executable, str(SCRIPTS / "lane_ledger.py"), "table"], capture_output=True,
                              text=True, encoding="utf-8", env=env, cwd=str(self.proj), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout

    def test_korean_end_line_and_labels(self):
        self.user_rules("## lane-ledger\nfooter: 남은 시간 {N}분 · 예상 완료 {HH:MM}\nlabel-lane: 레인\n"
                        "label-state: 상태\nhand-footer: 남은 시간\n")
        self.row("wu-3", "declared", REASON)
        out = self.table()
        self.assertIn("| # | 레인 | 상태 |", out)
        self.assertRegex(out.splitlines()[-1], r"^남은 시간 \?분 · 예상 완료 \? · rows 1 · ledger [0-9a-f]{12}$")
        self.assert_silent(*self.stop(last_assistant_message=out))
        lines = out.splitlines()
        hand = "\n".join(lines[:-1] + ["| 2 | merge | waiting | none | - | ok | - | - | - |", lines[-1]])
        self.assertIn("2 rows", self.assert_blocked(*self.stop(last_assistant_message=hand)))
        self.assertIn("lane_ledger.py table", self.assert_blocked(*self.stop(last_assistant_message="남은 시간: 대략 30분")))


class LaneProjectOffTests(LaneCase):
    """`## project-off` with lane-check in the user layer turns the lane check off for one repository only."""

    def test_lane_check_off_for_this_repository(self):
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        self.row("wu-3")
        self.assert_blocked(*self.stop())
        self.user_rules(f"## project-off\n{self.proj}: lane-check\n")
        for _ in range(2):  # final review H1: never silent, on every stop
            proc, out = self.stop()
            self.assertNotIn("decision", out)
            self.assertIn("[devenv] project-off: lane-check off for this repository", out["systemMessage"])
        self.user_rules(f"## project-off\n{self.proj}: agent-gate\n")
        self.assert_blocked(*self.stop())

    def test_the_project_layer_section_is_not_applied(self):
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude" / "devenv.local.md").write_text(f"## project-off\n{self.proj}: lane-check\n",
                                                                encoding="utf-8")
        self.row("wu-3")
        self.assert_blocked(*self.stop())


class LaneCountFileTests(LaneCase):
    def test_3_9_a_damaged_count_file_passes_and_says_so(self):  # cross review 3-9
        self.row("wu-3")
        (self.root / "lanes" / "stop").mkdir(parents=True)
        (self.root / "lanes" / "stop" / f"{SESSION}.json").write_text("{corrupt", encoding="utf-8")
        proc, out = self.stop()
        self.assertNotIn("decision", out)
        self.assertIn("could not read its block count", out["systemMessage"])


    def test_a_count_file_with_fields_of_the_wrong_kind_is_damaged_too(self):  # cross review round 2 (first ③-9)
        folder = self.root / "lanes" / "stop"
        folder.mkdir(parents=True)
        for state in ({"turn": "u", "count": "3", "last_stop": 1.0}, {"turn": 5, "count": 1, "last_stop": 1.0},
                      {"turn": "u", "count": -1, "last_stop": 1.0}, {"turn": "u", "count": True, "last_stop": 1.0},
                      {"turn": "u", "count": 1, "last_stop": "x"}, {}, {"count": 1}):
            with self.subTest(state=state):
                (folder / f"{SESSION}.json").write_text(json.dumps(state), encoding="utf-8")
                self.assertTrue(hook_context.load_lane_state(folder, SESSION)["damaged"])
        for state in ({"turn": "u", "count": 2, "last_stop": 1.0}, {"turn": None, "count": 0, "last_stop": 5}):
            with self.subTest(state=state):
                (folder / f"{SESSION}.json").write_text(json.dumps(state), encoding="utf-8")
                self.assertFalse(hook_context.load_lane_state(folder, SESSION)["damaged"])


class HandoffPassLineTests(LaneCase):
    """After a block, the stop that a handoff lets pass says why and when the next block comes, once per block."""

    SAVED = "passed, a handoff was saved after the block; "
    NEVER = "no further block in this fill cycle"
    LOW = "## context-guard\nblock: 80\n"  # the next block comes before auto-compaction, so nothing is added

    def state_file(self, session=SESSION):
        return self.root / "context-guard" / f"{session}.json"

    def read_state(self):
        return json.loads(self.state_file().read_text(encoding="utf-8"))

    def record_file(self, session=SESSION):
        return self.root / "context-guard" / f"{session}.told"

    def recorded(self):
        return float(self.record_file().read_text(encoding="utf-8"))

    def state_as_found(self):
        return self.state_file().read_bytes(), self.state_file().stat().st_mtime_ns

    def age(self, path, seconds):
        then = time.time() - seconds
        os.utime(path, (then, then))

    def stop_in_process(self, module, name, effect=OSError("full")):
        """One stop run in this process with `module.name` doing `effect`: (exit code, output or None, stderr)."""
        hook = load("hook_context")
        stdin = io.StringIO(json.dumps(self.payload(last_assistant_message="")))
        out, err = io.StringIO(), io.StringIO()
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stdin", stdin), \
                mock.patch.object(module, name, side_effect=effect), \
                redirect_stdout(out), redirect_stderr(err):
            code = hook.main(["--root", str(self.root), "--home", str(self.home)])
        return code, json.loads(out.getvalue() or "null"), err.getvalue()

    def put_state(self, **fields):
        """A state file as the engine before this line wrote it: four fields, one block made."""
        data = dict({"blocks": 1, "blocked_at": time.time() - 60, "blocked_pct": 95, "step": None}, **fields)
        self.state_file().parent.mkdir(parents=True, exist_ok=True)
        self.state_file().write_text(json.dumps(data), encoding="utf-8")
        return data

    def block_then_handoff(self, percent, model=BIG):
        self.at(percent, model)
        self.assert_blocked(*self.stop())
        time.sleep(0.05)
        self.handoff(SESSION)

    def line(self, percent, then):
        return {"systemMessage": f"context {percent}%: {self.SAVED}{then}"}

    def assert_line(self, proc, out, percent, then):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.line(percent, then), out)

    def test_the_pass_says_why_and_when_it_blocks_again(self):
        self.user_rules(self.LOW)
        self.block_then_handoff(85)
        self.assert_line(*self.stop(), 85, "blocks again at 90%")

    def test_one_block_is_told_once(self):
        self.user_rules(self.LOW)
        self.block_then_handoff(85)
        self.assertFalse(self.record_file().exists(), "a block records nothing")
        self.assert_line(*self.stop(), 85, "blocks again at 90%")
        self.assertEqual(self.read_state()["blocked_at"], self.recorded())
        self.assert_silent(*self.stop())
        self.at(88)
        self.assert_silent(*self.stop())

    def test_a_second_block_is_told_again(self):
        self.user_rules(self.LOW + "max-blocks: 3\n")
        self.block_then_handoff(85)
        self.assert_line(*self.stop(), 85, "blocks again at 90%")
        self.block_then_handoff(90)
        self.assert_line(*self.stop(), 90, "blocks again at 95%")

    def test_a_pass_at_the_block_cap_says_nothing(self):
        self.user_rules(self.LOW + "max-blocks: 1\n")
        self.block_then_handoff(85)
        self.assert_silent(*self.stop())

    def test_the_end_of_the_continued_turn_says_nothing_and_the_next_turn_says_it(self):
        self.user_rules(self.LOW)
        self.block_then_handoff(85)
        self.assert_silent(*self.stop(stop_hook_active=True))
        self.assert_line(*self.stop(), 85, "blocks again at 90%")

    def test_a_handoff_before_the_first_block_passes_silently(self):
        self.at(96)
        self.handoff(SESSION)
        self.assert_silent(*self.stop())
        self.assert_silent(*self.stop())
        self.assertFalse(self.state_file().exists())

    def test_past_100_no_further_block_is_told_and_nothing_of_compaction(self):
        self.block_then_handoff(96)
        self.assert_line(*self.stop(), 96, self.NEVER)

    def test_exactly_100_is_still_a_next_block_past_the_compaction_point(self):
        self.block_then_handoff(95)
        self.assert_line(*self.stop(), 95, "blocks again at 100% (auto-compaction at about 96% may come first)")

    def test_a_small_window_says_compaction_may_come_first(self):
        self.block_then_handoff(81, OLD)
        self.assert_line(*self.stop(), 81, "blocks again at 86% (auto-compaction at about 83% may come first)")

    def test_a_next_block_at_the_compaction_point_says_nothing_of_it(self):
        (self.home / ".claude" / "settings.json").write_text(json.dumps({"autoCompactWindow": 933_000}),
                                                              encoding="utf-8")  # compaction at 90%
        self.user_rules(self.LOW)
        self.block_then_handoff(85)
        self.assert_line(*self.stop(), 85, "blocks again at 90%")

    def test_the_pass_leaves_the_state_file_as_it_was(self):
        self.user_rules(self.LOW)
        self.put_state(blocked_pct=85)
        self.age(self.state_file(), 30)
        self.handoff(SESSION)
        self.at(85)
        before = self.state_as_found()
        self.assert_line(*self.stop(), 85, "blocks again at 90%")
        self.assertEqual(before, self.state_as_found())
        self.assert_silent(*self.stop())
        self.assertEqual(before, self.state_as_found())

    def test_a_blocked_level_that_is_no_number_tells_no_further_block(self):
        self.handoff(SESSION)
        self.at(95)
        for name, fields in (("text", {"blocked_pct": "95"}), ("null", {"blocked_pct": None})):
            with self.subTest(name):
                self.put_state(**fields)
                self.assert_line(*self.stop(), 95, self.NEVER)

    def test_a_record_that_cannot_be_written_repeats_the_line_and_still_passes(self):
        self.user_rules(self.LOW)
        self.put_state(blocked_pct=85)
        self.handoff(SESSION)
        self.at(85)
        for effect in (OSError("full"), RuntimeError("any other")):
            with self.subTest(effect=effect):
                code, out, err = self.stop_in_process(tempfile, "mkstemp", effect)
                self.assertEqual(0, code, err)
                self.assertEqual(self.line(85, "blocks again at 90%"), out)
                self.assertIn("pass line not recorded", err)

    def test_a_waiting_row_does_not_block_this_pass(self):
        self.user_rules(self.LOW)
        self.block_then_handoff(85)
        self.row("wu-3")
        self.assert_line(*self.stop(), 85, "blocks again at 90%")
        self.at(10)
        self.assertIn("wu-3", self.assert_blocked(*self.stop()))  # the row does block where the lane check runs

    def test_a_record_that_is_no_readable_file_changes_no_answer(self):
        self.user_rules(self.LOW)
        self.put_state(blocked_pct=85)
        self.handoff(SESSION)
        self.at(85)
        record, before = self.record_file(), self.state_as_found()
        line = "blocks again at 90%"

        with self.subTest("a folder"):
            record.mkdir()
            for _ in range(2):
                proc, out = self.stop()
                self.assert_line(proc, out, 85, line)
                self.assertIn("pass line not recorded", proc.stderr)
            self.assertEqual({self.state_file().name, record.name}, set(os.listdir(record.parent)), "no file left")
            record.rmdir()

        with self.subTest("a link"):
            target = self.tmp / "linked-to"
            target.write_text("0", encoding="utf-8")
            record.symlink_to(target)
            self.assert_line(*self.stop(), 85, line)
            self.assertEqual("0", target.read_text(encoding="utf-8"), "nothing is written through a link")
            self.assert_silent(*self.stop())
            record.unlink()

        with self.subTest("not text"):
            record.write_bytes(b"\xff\xfe\x00")
            self.assert_line(*self.stop(), 85, line)
            self.assert_silent(*self.stop())
            record.unlink()

        with self.subTest("not readable"):
            record.write_text(repr(self.read_state()["blocked_at"]), encoding="utf-8")  # it would silence the line
            os.chmod(record, 0)
            if not os.access(record, os.R_OK):
                self.assert_line(*self.stop(), 85, line)

        self.assertEqual(before, self.state_as_found())

    def test_old_records_go_when_a_record_is_written_and_nothing_else_does(self):
        self.user_rules(self.LOW)
        self.block_then_handoff(85)
        old, fresh = self.record_file("gone"), self.record_file("recent")
        kept = self.state_file("untouched")
        for path in (old, fresh, kept):
            path.write_text("1.0", encoding="utf-8")
        for path in (old, kept):
            self.age(path, hook_context.PRUNE_SECONDS + 86400)
        self.assert_line(*self.stop(), 85, "blocks again at 90%")
        self.assertEqual((False, True, True), (old.exists(), fresh.exists(), kept.exists()))

    def test_a_block_that_finds_no_room_takes_the_room_of_the_records(self):
        self.user_rules(self.LOW)
        self.block_then_handoff(85)
        self.assert_line(*self.stop(), 85, "blocks again at 90%")
        self.record_file(OTHER_SESSION).write_text("1.0", encoding="utf-8")
        mkstemp = tempfile.mkstemp

        def no_room_beside_a_record(*args, **kwargs):
            if list(self.state_file().parent.glob("*.told")):
                raise OSError(errno.ENOSPC, "No space left on device")
            return mkstemp(*args, **kwargs)

        self.at(90)
        code, out, err = self.stop_in_process(tempfile, "mkstemp", no_room_beside_a_record)
        self.assertEqual((0, "block"), (code, (out or {}).get("decision")), err)
        self.assertIn("block 2 of 2", out["reason"])
        self.assertEqual(2, self.read_state()["blocks"])
        self.assertIn("stop blocked", err)  # the line of the failed first write says the opposite

    def test_a_block_that_still_cannot_be_written_passes(self):
        self.user_rules(self.LOW)
        self.record_file().parent.mkdir(parents=True)
        self.record_file().write_text("1.0", encoding="utf-8")
        self.at(85)
        code, out, err = self.stop_in_process(tempfile, "mkstemp")
        self.assertEqual((0, None), (code, out), err)
        self.assertNotIn("stop blocked", err)

    def test_an_old_record_beside_a_live_state_file_stays(self):
        self.user_rules(self.LOW)
        self.block_then_handoff(85)
        self.assert_line(*self.stop(), 85, "blocks again at 90%")
        self.age(self.record_file(), hook_context.PRUNE_SECONDS + 86400)  # the state file is written since, as by a step
        self.assert_blocked(*self.stop(session_id=OTHER_SESSION))
        time.sleep(0.05)
        self.handoff(OTHER_SESSION, "2026-11-10-other-session.tmp")
        self.assert_line(*self.stop(session_id=OTHER_SESSION), 85, "blocks again at 90%")  # writes a record
        self.assertTrue(self.record_file().exists())
        self.assert_silent(*self.stop())  # the line of the live block is not said again

    def test_random_stops_block_and_pass_as_with_the_state_functions_before_the_line(self):
        """The same random stops of two sessions, one hook as it is and one with load_state and save_state as they
        were before the line and no record: every stop answers alike and leaves the same block counts."""
        def load_before(folder, key):
            try:
                data = json.loads(devenv_state.regular_text(folder / f"{key}.json"))
            except (OSError, ValueError):
                return {"blocks": 0, "blocked_at": None, "blocked_pct": None, "step": None}
            blocks = data.get("blocks") if isinstance(data, dict) else None
            return {"blocks": blocks if isinstance(blocks, int) and blocks >= 0 else 0,
                    "blocked_at": data.get("blocked_at") if isinstance(data.get("blocked_at"), (int, float)) else None,
                    "blocked_pct": data.get("blocked_pct") if isinstance(data.get("blocked_pct"), int) else None,
                    "step": data.get("step") if isinstance(data.get("step"), int) else None}

        def save_before(folder, key, state):
            folder.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=f".{key}.", suffix=".tmp", dir=str(folder))
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(state, fh)
            os.replace(tmp, folder / f"{key}.json")
            for old in folder.glob("*.json"):
                if old.stat().st_mtime < time.time() - hook_context.PRUNE_SECONDS:
                    old.unlink()
            return True

        now, before = load("hook_context"), load("hook_context")
        before.load_state, before.save_state = load_before, save_before
        before.told_before, before.record_told = lambda *args: False, lambda *args: None
        worlds = ((now, self.tmp / "now"), (before, self.tmp / "before"))
        settings = {"off": False, "warn": 70, "block": 80, "max-blocks": 5, "window": None}  # room for many blocks
        sessions = (SESSION, OTHER_SESSION)

        def answer(hook, root, data):
            out, high = hook.context_part(data, root, settings, home=str(self.home))
            said = bool(out) and "a handoff was saved after the block" in out.get("systemMessage", "")
            return None if said else out, high, said

        def counts(root):
            found = {}
            for path in sorted((root / "context-guard").glob("*.json")):
                state = json.loads(path.read_text(encoding="utf-8"))
                found[path.name] = dict(state, blocked_at=state["blocked_at"] is None)
            return found

        def days_pass(seconds):
            for _, root in worlds:
                for path in (root / "context-guard").glob("*"):
                    then = path.stat().st_mtime - seconds
                    if path.suffix == ".told":
                        path.write_text(repr(float(path.read_text(encoding="utf-8")) - seconds), encoding="utf-8")
                    else:
                        state = json.loads(path.read_text(encoding="utf-8"))
                        if state["blocked_at"] is not None:
                            state["blocked_at"] -= seconds
                        path.write_text(json.dumps(state), encoding="utf-8")
                    os.utime(path, (then, then))
            for path in (self.home / ".claude" / "handoffs").glob("*"):
                then = path.stat().st_mtime - seconds
                os.utime(path, (then, then))

        rng = random.Random(20261229)
        blocked = said_lines = 0
        for step in range(2000):
            what, session = rng.random(), rng.choice(sessions)
            if what < 0.12:
                days_pass(rng.choice((0.02, 3, 8)) * 86400)
            elif what < 0.40:
                time.sleep(0.002)  # later than the block it follows
                written = time.time()
                os.utime(self.handoff(session, f"2026-11-10-{sessions.index(session)}-session.tmp"),
                         (written, written))
            else:
                self.at(rng.choice((10, 75, 81, 85, 86, 90, 96)))
                data = {"session_id": session, "transcript_path": str(self.transcript),
                        "stop_hook_active": rng.random() < 0.1}
                (out, high, said), (was, was_high, _) = [answer(hook, root, data) for hook, root in worlds]
                self.assertEqual((was, was_high), (out, high), f"step {step}")
                self.assertEqual(counts(worlds[1][1]), counts(worlds[0][1]), f"step {step}")
                blocked += bool(out) and out.get("decision") == "block"
                said_lines += said
        self.assertGreater(blocked, 100)  # the run reaches both the block and the pass it compares
        self.assertGreater(said_lines, 30)

    def test_the_line_is_recorded_without_pruning_another_session(self):
        self.user_rules(self.LOW)
        self.block_then_handoff(85)
        other = self.state_file(OTHER_SESSION)  # at the cap, its file past the prune age
        other.write_text(json.dumps({"blocks": 2, "blocked_at": time.time() - 9 * 86400, "blocked_pct": 85,
                                     "step": None}), encoding="utf-8")
        self.age(other, hook_context.PRUNE_SECONDS + 86400)
        self.assert_line(*self.stop(), 85, "blocks again at 90%")
        self.assert_silent(*self.stop(session_id=OTHER_SESSION))  # still at the cap, as without the line

    def test_recording_the_line_does_not_make_the_state_younger(self):
        self.user_rules(self.LOW)
        old = hook_context.PRUNE_SECONDS + 86400
        self.put_state(blocked_at=time.time() - old, blocked_pct=85)
        self.age(self.state_file(), old)
        self.age(self.handoff(SESSION), 2 * 86400)  # after the block, too old to count before a first one
        self.at(85)
        self.assert_line(*self.stop(), 85, "blocks again at 90%")
        self.assert_blocked(*self.stop(session_id=OTHER_SESSION))  # its write prunes the states past the age
        self.assertIn("block 1 of 2", self.assert_blocked(*self.stop()))  # as without the line

    def test_a_state_pruned_while_the_line_is_recorded_stays_pruned(self):
        self.user_rules(self.LOW)
        self.put_state(blocked_at=time.time() - 3600, blocked_pct=85)
        self.age(self.handoff(SESSION), 1800)  # after the block, too old to count before a first one
        self.at(85)
        mkstemp = tempfile.mkstemp

        def pruned_meanwhile(*args, **kwargs):  # another session's write prunes this state right here
            self.state_file().unlink()
            return mkstemp(*args, **kwargs)

        code, out, err = self.stop_in_process(tempfile, "mkstemp", pruned_meanwhile)
        self.assertEqual((0, self.line(85, "blocks again at 90%")), (code, out), err)
        self.assertFalse(self.state_file().exists())
        self.assertIn("block 1 of 2", self.assert_blocked(*self.stop()))  # as without the line

    def test_a_state_with_no_block_counted_says_nothing(self):
        self.user_rules(self.LOW)
        self.put_state(blocks=0, blocked_pct=85)
        self.handoff(SESSION)
        self.at(85)
        self.assert_silent(*self.stop())

    def test_the_guard_turned_off_after_a_block_says_nothing(self):
        self.user_rules(self.LOW)
        self.block_then_handoff(85)
        self.user_rules(self.LOW + "off: true\n")
        self.assert_silent(*self.stop())

    def test_a_handoff_in_a_refused_folder_blocks_again_and_says_nothing(self):
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)  # .devenv-handoff/ is not ignored: refused
        self.user_rules(self.LOW)
        self.at(85)
        self.assert_blocked(*self.stop())
        time.sleep(0.05)
        sessions = self.proj / ".devenv-handoff" / "sessions"
        sessions.mkdir(parents=True)
        shutil.copy(self.handoff(SESSION), sessions / "2026-11-10-demo-session.tmp")
        proc, out = self.stop()
        self.assertIn("block 2 of 2", self.assert_blocked(proc, out))
        self.assertNotIn("systemMessage", out)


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

    def test_a_fence_closes_only_with_its_own_character_and_length(self):  # cross review round 2 ③-2
        for text in ("```markdown\n~~~\n## context-guard\noff: true\n```\n",
                     "````\n```\n## context-guard\noff: true\n````\n",
                     "~~~~\n~~~\n## context-guard\noff: true\n",  # an unclosed fence runs to the end
                     "## context-guard\n```\n~~~\noff: true\n```\n"):
            with self.subTest(text=text):
                self.assertFalse(self.read(text)[0]["off"])
        self.assertTrue(self.read("```\n~~~\n```\n## context-guard\noff: true\n")[0]["off"])
        self.assertTrue(self.read("```py`\n## context-guard\noff: true\n")[0]["off"])  # backtick info: no fence

    def test_a_bad_repeated_value_falls_back_to_the_default_it_names(self):  # cross review round 2 ③-9
        values, warns = self.read("## context-guard\noff: true\noff: typo\nblock: 80\nblock: typo\n")
        self.assertEqual((False, 94), (values["off"], values["block"]))
        self.assertTrue(any("using false" in w for w in warns), warns)
        self.assertTrue(any("using 94" in w for w in warns), warns)

    def test_older_file_name_is_not_read(self):
        legacy = self.path.with_name("handoff-rules.local.md")
        legacy.write_text("## context-guard\noff: true\n", encoding="utf-8")
        self.assertFalse(rules_layer.context_guard(legacy)[0]["off"])


class DuplicateKeyTests(unittest.TestCase):
    def test_a_key_given_twice_warns(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "devenv.local.md"
        path.write_text("## context-guard\nblock: 60\nblock: 97\n", encoding="utf-8")
        values, warns = rules_layer.context_guard(path)
        self.assertEqual(97, values["block"])
        self.assertTrue(any("block given twice" in w for w in warns), warns)


evidence_seal = load("evidence_seal")


class EvidenceStopTests(LaneCase):
    """The evidence check at the main session's stop (evidence_seal): one block per change, then the seal moves on.
    The transcript sits in a session folder under the temporary home's projects folder and only grows by appends."""

    def setUp(self):
        super().setUp()
        folder = self.home / ".claude" / "projects" / "-tmp-proj"
        folder.mkdir(parents=True)
        self.transcript = folder / f"{SESSION}.jsonl"
        self.at(10)
        self.other = folder / "11111111-0000-4000-8000-000000000001.jsonl"
        self.other.write_text("".join(json.dumps({"n": i}) + "\n" for i in range(50)), encoding="utf-8")
        self.seal_file = self.root / "evidence-seal" / f"{SESSION}.json"
        self.assertIsNone(evidence_seal.start(self.payload(), self.root, self.home))

    def usage(self, percent):
        """Appends a usage record (the transcript is evidence: it only grows)."""
        self.records(usage_record(1_000_000 * percent // 100))

    def cut(self):
        self.other.write_text("cut\n", encoding="utf-8")

    def test_stop_blocks_once_when_evidence_changed_and_advances_the_seal(self):
        self.assert_silent(*self.stop())
        self.cut()
        reason = self.assert_blocked(*self.stop())
        self.assertIn(str(self.other).replace(str(self.home), "~"), reason)
        self.assertIn("truncated", reason)
        self.assert_silent(*self.stop(stop_hook_active=True))
        self.assert_silent(*self.stop())

    def test_evidence_and_lane_blocks_are_joined(self):
        before = self.seal_file.read_bytes()
        self.row("wu-3")
        self.cut()
        reason = self.assert_blocked(*self.stop())
        self.assertIn("truncated", reason)
        self.assertIn("wu-3", reason)
        self.assertLess(reason.index("truncated"), reason.index("wu-3"))
        self.assertNotEqual(before, self.seal_file.read_bytes())

    def test_a_subagent_stop_an_abort_and_a_context_block_do_not_advance_the_seal(self):
        before = self.seal_file.read_bytes()
        self.cut()
        self.assert_silent(*self.stop(agent_id="a0123456789abcdef"))
        self.assert_silent(*self.stop(stop_reason="user_cancel"))
        self.usage(96)
        reason = self.assert_blocked(*self.stop())
        self.assertIn("/devenv:handoff", reason)
        self.assertNotIn("truncated", reason)
        self.assertEqual(before, self.seal_file.read_bytes())
        self.usage(10)
        reason = self.assert_blocked(*self.stop())
        self.assertIn("truncated", reason)

    def test_a_lost_seal_blocks_once(self):
        self.seal_file.unlink()
        reason = self.assert_blocked(*self.stop())
        self.assertIn("seal", reason)
        self.assertTrue(self.seal_file.is_file())
        self.assert_silent(*self.stop())

    def test_a_context_notice_joins_the_evidence_block(self):
        self.usage(75)
        self.cut()
        proc, out = self.stop()
        self.assertEqual(("block", "context 75%"), (out.get("decision"), out.get("systemMessage")), out)
        self.assertIn("truncated", out["reason"])

    def test_a_seal_that_cannot_be_written_shows_the_change_without_blocking(self):
        self.cut()
        self.seal_file.unlink()
        self.seal_file.mkdir()  # os.replace onto a folder fails
        proc, out = self.stop()
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertNotEqual("block", (out or {}).get("decision"), out)
        self.assertIn("seal", out["systemMessage"])



class EvidenceFixPassTests(LaneCase):
    """D2 fix pass at the Stop hook: an unreadable file never blocks every stop, a second evidence block in one turn
    is a notice, the seal-write notice follows the lane result, and a change is recorded as an event."""

    def setUp(self):
        super().setUp()
        folder = self.home / ".claude" / "projects" / "-tmp-proj"
        folder.mkdir(parents=True)
        self.transcript = folder / f"{SESSION}.jsonl"
        self.at(10)
        self.other = folder / "11111111-0000-4000-8000-000000000001.jsonl"
        self.other.write_text("".join(json.dumps({"n": i}) + "\n" for i in range(50)), encoding="utf-8")
        self.seal_file = self.root / "evidence-seal" / f"{SESSION}.json"

    def start(self):
        self.assertIsNone(evidence_seal.start(self.payload(), self.root, self.home))

    def blocks(self, stops):
        found = []
        for i in range(stops):
            proc, out = self.stop(stop_hook_active=i > 0)
            self.assertEqual(0, proc.returncode, proc.stderr)
            found.append((out or {}).get("decision") == "block")
        return found.count(True)

    def test_an_unreadable_transcript_blocks_at_most_once_in_five_stops(self):  # judge H1 (t2)
        self.addCleanup(os.chmod, self.other, 0o644)
        os.chmod(self.other, 0)
        if os.access(self.other, os.R_OK):
            self.skipTest("running as a user that reads mode 000 files")
        self.start()  # unreadable from before the session
        self.assertEqual(0, self.blocks(5))
        os.chmod(self.other, 0o644)
        self.seal_file.unlink()
        (self.root / "evidence-seal" / f"{SESSION}.sealed").unlink()
        self.start()
        self.assert_silent(*self.stop())
        os.chmod(self.other, 0)  # unreadable in the middle of the session
        self.assertLessEqual(self.blocks(5), 1)

    def test_a_second_evidence_block_in_one_turn_is_a_notice(self):
        self.start()
        self.user_input()
        self.other.write_text("cut\n", encoding="utf-8")
        self.assert_blocked(*self.stop())
        self.records(usage_record(100_000))
        lanes = self.root / "lanes"
        lanes.mkdir(parents=True, exist_ok=True)
        ledger = lanes / "x-0123abcd.jsonl"
        ledger.write_text('{"op":"add"}\n', encoding="utf-8")
        self.assert_silent(*self.stop(stop_hook_active=True))
        ledger.write_text("", encoding="utf-8")
        proc, out = self.stop(stop_hook_active=True)
        self.assertNotEqual("block", (out or {}).get("decision"), out)
        self.assertIn("truncated", out["systemMessage"])
        self.user_input("next")
        self.other.write_text("rewritten\n", encoding="utf-8")  # a new turn blocks again
        self.assert_blocked(*self.stop())

    def test_a_seal_write_failure_beside_a_lane_block_does_not_say_this_stop_passes(self):  # judge L2
        self.start()
        self.row("wu-3")
        self.other.write_text("cut\n", encoding="utf-8")
        self.seal_file.unlink()
        self.seal_file.mkdir()  # os.replace onto a folder fails
        proc, out = self.stop()
        self.assertEqual("block", out.get("decision"), out)
        self.assertIn("wu-3", out["reason"])
        self.assertIn("could not write its seal", out["systemMessage"])
        self.assertNotIn("this stop passes", out["systemMessage"])

    def test_an_evidence_change_is_recorded_as_an_event(self):  # rev M4, judge L1
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "devenv-dev.json").write_text('{"on": true}\n', encoding="utf-8")
        self.start()
        self.assert_silent(*self.stop())
        self.other.write_text("cut\n", encoding="utf-8")
        self.assert_blocked(*self.stop())
        events = [json.loads(line) for line in (self.root / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        found = [e for e in events if e.get("kind") == "evidence_change"]
        self.assertEqual(1, len(found), events)
        self.assertEqual((1, 1), (found[0].get("changes"), found[0].get("blocked")))


class EvidenceFixPass2Tests(LaneCase):
    """D2 fix pass 2 at the Stop hook: a capped stop does not advance the seal, a FIFO in place of a sealed file does
    not stop the hook, and the event counts each kind of change."""

    def setUp(self):
        super().setUp()
        folder = self.home / ".claude" / "projects" / "-tmp-proj"
        folder.mkdir(parents=True)
        self.transcript = folder / f"{SESSION}.jsonl"
        self.at(10)
        self.other = folder / "11111111-0000-4000-8000-000000000001.jsonl"
        self.other.write_text("".join(json.dumps({"n": i}) + "\n" for i in range(50)), encoding="utf-8")
        self.seal_file = self.root / "evidence-seal" / f"{SESSION}.json"

    def start(self):
        self.assertIsNone(evidence_seal.start(self.payload(), self.root, self.home))

    def test_a_change_shown_in_a_blocked_turn_blocks_the_next_turn(self):  # judge M4 (n11), rev M2 (x1 X3)
        self.root.mkdir(parents=True, exist_ok=True)
        baseline = self.root / "devenv-baseline.json"
        baseline.write_text('{"version": "1.0.0"}', encoding="utf-8")
        self.start()
        self.user_input()
        swap = self.tmp / "swap.jsonl"  # a cheap change: the same bytes under another inode
        swap.write_bytes(self.other.read_bytes())
        os.replace(swap, self.other)
        self.assert_blocked(*self.stop())
        sealed = self.seal_file.read_bytes()
        baseline.write_text('{"version": "9.9.9"}', encoding="utf-8")
        proc, out = self.stop(stop_hook_active=True)
        self.assertNotEqual("block", (out or {}).get("decision"), out)
        self.assertIn("changed", out["systemMessage"])
        self.assertEqual(sealed, self.seal_file.read_bytes())  # a capped stop leaves the seal as it was
        self.user_input("next")
        reason = self.assert_blocked(*self.stop())
        self.assertIn("devenv-baseline.json", reason)
        self.user_input("after")
        self.assert_silent(*self.stop())

    def test_a_sealed_transcript_replaced_by_a_fifo_blocks_and_the_hook_ends(self):  # judge M1 (n9 N9a)
        if not hasattr(os, "mkfifo"):
            self.skipTest("no FIFO on this platform")
        self.start()
        self.assert_silent(*self.stop())
        self.other.unlink()
        os.mkfifo(self.other)
        try:
            proc, out = self.stop()
        except subprocess.TimeoutExpired:
            self.fail("the Stop hook hung on a FIFO")
        reason = self.assert_blocked(proc, out)
        self.assertIn("removed", reason)

    def test_the_evidence_event_counts_each_kind_of_change(self):  # rev L2
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "devenv-dev.json").write_text('{"on": true}\n', encoding="utf-8")
        self.start()
        self.other.write_text("cut\n", encoding="utf-8")
        self.assert_blocked(*self.stop())
        self.seal_file.unlink()
        self.assert_blocked(*self.stop())
        events = [json.loads(line) for line in (self.root / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        found = [e for e in events if e.get("kind") == "evidence_change"]
        self.assertEqual(2, len(found), events)
        self.assertEqual((1, 1), (found[0].get("truncated"), found[0].get("append_kind")))
        self.assertEqual(1, found[1].get("seal_lost"))


def iso(ts):
    """A transcript timestamp (UTC, milliseconds, `Z`) for epoch seconds."""
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class ReportTurnCase(ContextCase):
    """The report-turn marker's life at the Stop hook (order leanfix2 D7): a synthetic session folder, SubagentStart
    markers and a main transcript in a temporary folder; hook_prompt.py, hook_context.py and hook_read.py run as
    child processes on the same state folder. T is the marker's `at`."""

    LANE = "a1111111111111111"
    MATE = "a2222222222222222"

    def setUp(self):
        super().setUp()
        self.now = time.time()
        self.T = self.now - 600
        self.main = []
        self.folder = self.transcript.with_suffix("") / "subagents"

    # --- the marker ---------------------------------------------------------------------------------------------
    def marker(self, root=None):
        return (root or self.root) / "report-turn" / f"{SESSION}.json"

    def put_marker(self, at=None, root=None):
        path = self.marker(root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"at": self.T if at is None else at, "written": "2026-11-14T00:00:00Z"}),
                        encoding="utf-8")
        return path

    # --- lanes and the main transcript --------------------------------------------------------------------------
    @staticmethod
    def prompt(ts, text="work"):
        return {"type": "user", "timestamp": iso(ts), "message": {"content": text}}

    @staticmethod
    def end(ts):
        return {"type": "assistant", "timestamp": iso(ts),
                "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": "done"}]}}

    def lane(self, aid, records, shape="background", teammate=False, name=None, finished=None, quiet_since=None):
        self.folder.mkdir(parents=True, exist_ok=True)
        meta = {"agentType": "worker", "name": name or aid, "description": name or aid, "requestShape": shape}
        if teammate:
            meta["taskKind"] = "in_process_teammate"
        if finished is not None:
            meta["finished"] = finished
        meta_path = self.folder / f"agent-{aid}.meta.json"
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        path = self.folder / f"agent-{aid}.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        if quiet_since is not None:
            for p in (meta_path, path):
                os.utime(p, (quiet_since, quiet_since))

    def running(self, *ids, kind="subagent"):
        return [{"id": aid, "type": kind, "status": "running", "description": "x"} for aid in ids]

    def send(self, ts, to):
        self.main.append({"type": "assistant", "timestamp": iso(ts), "isSidechain": False,
                          "message": {"model": BIG, "role": "assistant", "content": [
                              {"type": "tool_use", "id": f"toolu_{int(ts)}", "name": "SendMessage",
                               "input": {"to": to, "message": "go on"}}]}})

    def notification(self, ts):
        self.main.append({"type": "user", "timestamp": iso(ts),
                          "message": {"content": "<task-notification>\n<status>completed</status>\n"
                                                 "</task-notification>"}})

    def write_main(self, percent=10):
        last = dict(usage_record(1_000_000 * percent // 100), timestamp=iso(self.now))
        self.write_transcript(*self.main, last)

    # --- running ------------------------------------------------------------------------------------------------
    def stop(self, percent=10, root="default", env=None, **changes):
        self.write_main(percent)
        args = [sys.executable, str(SCRIPT)]
        if root == "default":
            root = self.root
        if root is not None:
            args += ["--root", str(root)]
        args += ["--home", str(self.home)]
        payload = self.payload(**changes)
        for key in [k for k, v in changes.items() if v is DROP]:
            del payload[key]
        proc = subprocess.run(args, input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8",
                              env=env or dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)),
                              cwd=str(self.tmp), timeout=20)
        out = json.loads(proc.stdout) if proc.stdout.strip() else None
        return proc, out

    def lean_on(self, root=None):
        devenv_state.lean_set(True, str(self.proj), root=root or self.root)

    def prompt_hook(self, text, root="default", env=None):
        data = json.loads((FIXTURES / "hooks" / "prompt_submit.json").read_text(encoding="utf-8"))
        data.update(cwd=str(self.proj), prompt=text, session_id=SESSION)
        args = [sys.executable, str(SCRIPTS / "hook_prompt.py")]
        if root == "default":
            args += ["--root", str(self.root)]
        proc = subprocess.run(args, input=json.dumps(data), capture_output=True, text=True, encoding="utf-8",
                              env=env or dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)),
                              cwd=str(self.tmp), timeout=20)
        self.assertEqual(0, proc.returncode, proc.stderr)

    def read_hook(self):
        """The decision hook_read.py gives a main-thread Read of a small file outside any read plan."""
        small = self.proj / "small.txt"
        small.write_text("one line\n", encoding="utf-8")
        data = json.loads((FIXTURES / "hooks" / "read_read.json").read_text(encoding="utf-8"))
        data.update(cwd=str(self.proj), session_id=SESSION, tool_input={"file_path": str(small)})
        proc = subprocess.run([sys.executable, str(SCRIPTS / "hook_read.py"), "--root", str(self.root)],
                              input=json.dumps(data), capture_output=True, text=True, encoding="utf-8",
                              env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)),
                              cwd=str(self.proj), timeout=20)
        self.assertEqual(0, proc.returncode, proc.stderr)
        out = json.loads(proc.stdout) if proc.stdout.strip() else {}
        return (out.get("hookSpecificOutput") or {}).get("permissionDecision")

    def report_lines(self, proc):
        return [ln for ln in proc.stderr.splitlines() if ln.startswith("hook_context: report-turn")]

    def assert_kept(self, proc, root=None, judged=True):
        """The marker stayed; `judged`: by a judgement, not because the stop could not be judged."""
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertTrue(self.marker(root).is_file(), proc.stderr)
        if judged:
            self.assertEqual([], self.report_lines(proc))

    def assert_removed(self, proc, root=None):
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertFalse(self.marker(root).exists(), proc.stderr)


DROP = object()  # a payload field to remove


class ReportTurnStopTests(ReportTurnCase):
    def test_01_a_stop_without_lanes_ends_the_report_turn_for_the_next_read(self):
        self.lean_on()
        self.prompt_hook("give the full report")
        self.assertTrue(self.marker().is_file())
        self.assertEqual("deny", self.read_hook())
        proc, out = self.stop()
        self.assertIsNone(out)
        self.assert_removed(proc)
        self.assertIsNone(self.read_hook())

    def test_02_without_root_the_prompt_hook_and_the_stop_meet_under_home(self):
        state = self.home / ".claude" / "state"
        self.lean_on(root=state)
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        self.prompt_hook("give the full report", root=None, env=env)
        self.assertTrue(self.marker(state).is_file())
        self.assert_removed(self.stop(root=None, env=env)[0], root=state)

    def test_03_a_lane_started_after_t_and_still_running_keeps_it(self):
        self.lean_on()
        self.put_marker()
        self.lane(self.LANE, [self.prompt(self.T + 60)])
        self.assert_kept(self.stop(background_tasks=self.running(self.LANE))[0])
        self.assertEqual("deny", self.read_hook())

    def test_04_a_subagent_start_marker_after_t_without_meta_keeps_it(self):
        self.put_marker()
        lane_ledger.record_start(self.root, SESSION, self.LANE, now=self.T + 60)
        self.assert_kept(self.stop()[0])

    def test_05_a_background_lane_after_t_missing_from_background_tasks_keeps_it(self):
        self.put_marker()
        self.lane(self.LANE, [self.prompt(self.T + 60)])
        self.assert_kept(self.stop(background_tasks=[])[0])

    def test_06_a_teammate_started_after_t_and_quiet_for_30_minutes_keeps_it(self):
        self.T = self.now - 45 * 60
        self.put_marker()
        self.lane(self.MATE, [self.prompt(self.T + 300)], teammate=True, name="mate",
                  quiet_since=self.now - 40 * 60)
        self.assert_kept(self.stop()[0])

    def test_07_lanes_started_before_t_and_still_running_do_not_keep_it(self):  # M2
        self.put_marker()
        self.lane(self.LANE, [self.prompt(self.T - 300)])
        self.assert_removed(self.stop(background_tasks=self.running(self.LANE))[0])

    def test_08_a_teammate_woken_after_t_and_not_back_keeps_it(self):
        self.put_marker()
        self.lane(self.MATE, [self.prompt(self.T - 300), self.end(self.T - 200), self.prompt(self.T + 60)],
                  teammate=True, name="mate")
        self.assert_kept(self.stop()[0])

    def test_09_a_message_sent_after_t_to_a_teammate_before_its_prompt_is_written_keeps_it(self):
        self.user_rules("## lane-ledger\noff: true\n")
        self.put_marker()
        self.lane(self.MATE, [self.prompt(self.T - 300), self.end(self.T - 200)], teammate=True, name="mate")
        self.send(self.T + 60, "mate")
        self.assert_kept(self.stop()[0])

    def test_10_a_message_to_main_or_to_no_lane_does_not_keep_it(self):
        self.put_marker()
        self.send(self.T + 60, "main")
        self.send(self.T + 70, "nobody-here")
        self.assert_removed(self.stop()[0])

    def test_11_a_background_return_after_t_whose_notice_has_not_opened_a_turn_keeps_it(self):
        self.user_rules("## lane-ledger\noff: true\n")
        self.put_marker()
        self.lane(self.LANE, [self.prompt(self.T + 60), self.end(self.T + 120)])
        self.assert_kept(self.stop()[0])

    def test_12_a_background_return_after_t_with_its_notice_turn_removes_it(self):
        self.user_rules("## lane-ledger\noff: true\n")
        self.put_marker()
        self.lane(self.LANE, [self.prompt(self.T + 60), self.end(self.T + 120)])
        self.notification(self.T + 180)
        self.assert_removed(self.stop()[0])

    def test_13_a_foreground_return_after_t_removes_it(self):
        self.put_marker()
        self.lane(self.LANE, [self.prompt(self.T + 60), self.end(self.T + 120)], shape="foreground")
        self.assert_removed(self.stop()[0])

    def test_14_a_running_background_task_that_is_no_lane_keeps_it(self):
        self.put_marker()
        self.assert_kept(self.stop(background_tasks=self.running("a9999999999999999"))[0])

    def test_15_lane_ledger_off_and_project_off_do_not_change_the_judgement(self):
        self.user_rules(f"## lane-ledger\noff: true\n\n## project-off\n{self.proj}: lane-check\n")
        self.put_marker()
        self.lane(self.LANE, [self.prompt(self.T + 60)])
        self.assert_kept(self.stop(background_tasks=self.running(self.LANE))[0])

    def test_16_a_context_block_keeps_it(self):
        self.put_marker()
        proc, out = self.stop(percent=96)
        self.assert_blocked(proc, out)
        self.assert_kept(proc)

    def test_17_an_evidence_block_keeps_it(self):
        folder = self.home / ".claude" / "projects" / "-tmp-proj"
        folder.mkdir(parents=True)
        self.transcript = folder / f"{SESSION}.jsonl"
        self.put_marker()
        proc, out = self.stop()
        self.assertIn("seal", self.assert_blocked(proc, out))
        self.assert_kept(proc)

    def test_18_a_lane_block_keeps_it(self):
        self.put_marker()
        self.lane(self.LANE, [self.prompt(self.T - 300), self.end(self.T - 200)])
        lane_ledger.append_event(lane_ledger.ledger_file(self.root, lane_ledger.project_key(self.proj)), {
            "op": "add", "session": SESSION, "ts": time.time(), "name": "wu-3",
            "blockers": [{"kind": "none", "evidence": ""}]})  # a return alone does not block
        proc, out = self.stop()
        self.assertIn("lane check", self.assert_blocked(proc, out))
        self.assert_kept(proc)

    def test_19_a_block_level_stop_that_does_not_block_after_max_blocks_removes_it(self):
        self.user_rules("## context-guard\nmax-blocks: 1\n")
        self.put_marker()
        proc, out = self.stop(percent=96)
        self.assert_blocked(proc, out)
        self.assert_kept(proc)
        proc, out = self.stop(percent=96)
        self.assertNotEqual("block", (out or {}).get("decision"), out)
        self.assert_removed(proc)

    def test_20_a_stop_with_an_agent_id_keeps_it(self):
        self.put_marker()
        self.assert_kept(self.stop(agent_id="a0123456789abcdef")[0])

    def test_21_lean_off_still_removes_it(self):
        devenv_state.lean_set(False, str(self.proj), root=self.root)  # on by default: this project's `on: false`
        self.assertFalse(devenv_state.lean_status(str(self.proj), SESSION, root=self.root)["on"])
        self.put_marker()
        self.assert_removed(self.stop()[0])

    def test_22_no_marker_leaves_the_stop_as_it_was(self):
        proc, out = self.stop()
        self.assertEqual((0, None, ""), (proc.returncode, out, proc.stderr))
        self.assertFalse((self.root / "report-turn").exists())

    def test_23_a_marker_or_folder_that_is_not_a_regular_place_is_left_with_one_line(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / f"{SESSION}.json").write_text(json.dumps({"at": self.T}), encoding="utf-8")
        cases = ["folder-link", "folder-file", "marker-folder"]
        if hasattr(os, "mkfifo"):
            cases += ["folder-fifo", "marker-fifo"]
        for case in cases:
            with self.subTest(case=case):
                folder = self.root / "report-turn"
                if folder.is_symlink() or folder.is_file() or (folder.exists() and not folder.is_dir()):
                    folder.unlink()
                elif folder.is_dir():
                    shutil.rmtree(folder)
                self.root.mkdir(parents=True, exist_ok=True)
                place, kind = case.split("-")
                if place == "folder":
                    if kind == "link":
                        folder.symlink_to(outside, target_is_directory=True)
                    elif kind == "file":
                        folder.write_text("x", encoding="utf-8")
                    else:
                        os.mkfifo(folder)
                else:
                    folder.mkdir()
                    if kind == "folder":
                        self.marker().mkdir()
                    else:
                        os.mkfifo(self.marker())
                started = time.monotonic()
                proc, out = self.stop()
                self.assertLess(time.monotonic() - started, 20)
                self.assertEqual((0, None), (proc.returncode, out), proc.stderr)
                self.assertEqual(1, len(proc.stderr.strip().splitlines()), proc.stderr)
                self.assertEqual(1, len(self.report_lines(proc)), proc.stderr)
                self.assertTrue((outside / f"{SESSION}.json").is_file())
                if place == "marker":
                    self.assertTrue(os.path.lexists(self.marker()))

    def test_24_a_marker_past_60_minutes_or_without_a_number_is_removed_without_judging(self):
        for at in (self.now - 3601, "soon", True, None):
            with self.subTest(at=at):
                self.lane(self.LANE, [self.prompt(self.now - 30)])
                path = self.marker()
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"at": at} if at is not None else {"written": "x"}), encoding="utf-8")
                self.assert_removed(self.stop(background_tasks=self.running(self.LANE))[0])

    def test_25_a_stop_that_cannot_be_judged_keeps_it_with_one_line(self):
        self.put_marker()
        proc, _ = self.stop(transcript_path=DROP)
        self.assert_kept(proc, judged=False)
        self.assertEqual(1, len(self.report_lines(proc)), proc.stderr)
        if hasattr(os, "mkfifo"):
            started = lane_ledger.marker_file(self.root, SESSION)
            started.parent.mkdir(parents=True, exist_ok=True)
            os.mkfifo(started)
            proc, _ = self.stop()
            self.assert_kept(proc, judged=False)
            self.assertEqual(1, len(self.report_lines(proc)), proc.stderr)

    def test_26_an_error_inside_end_report_turn_keeps_the_stop_output_and_exit_code(self):
        self.put_marker()
        self.write_main()
        module = load("hook_context")
        payload = json.dumps(self.payload())
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(module, "drop_report_marker", side_effect=RuntimeError("boom")), \
                mock.patch("sys.stdin", io.StringIO(payload)), redirect_stdout(out), redirect_stderr(err):
            code = module.main(["--root", str(self.root), "--home", str(self.home)])
        self.assertEqual((0, ""), (code, out.getvalue()), err.getvalue())
        self.assertIn("hook_context: report-turn", err.getvalue())
        self.assertIn("boom", err.getvalue())
        self.assertTrue(self.marker().is_file())

    # --- fix pass 1 (judge H1, review H1): each condition of the judgement has a case that keeps the marker and a
    # case that removes it ---------------------------------------------------------------------------------------
    def ledger_off(self):
        self.user_rules("## lane-ledger\noff: true\n")

    def busy(self, start, size=lane_ledger.TAIL_BYTES + 64 * 1024):
        """Assistant work records from `start` on, more than `size` bytes in all, with no prompt and no end of turn:
        a lane's prompt written before them is out of its transcript tail."""
        out, ts, total = [], start, 0
        while total <= size:
            rec = {"type": "assistant", "timestamp": iso(ts),
                   "message": {"stop_reason": "tool_use", "content": [{"type": "text", "text": "y" * 2000}]}}
            out.append(rec)
            total += len(json.dumps(rec)) + 1
            ts += 0.1
        return out

    def padding(self, ts):
        """Main transcript records over MAIN_TAIL_BYTES in all, each at `ts` (None: no timestamp)."""
        count = lane_ledger.MAIN_TAIL_BYTES // 100_000 + 3
        return [dict({"type": "system", "content": "p" * 100_000}, **({} if ts is None else {"timestamp": iso(ts)}))
                for _ in range(count)]

    def assert_unjudged(self, proc):
        """The marker stayed because the stop could not be judged: one report-turn line that says so."""
        self.assert_kept(proc, judged=False)
        lines = self.report_lines(proc)
        self.assertEqual(1, len(lines), proc.stderr)
        self.assertIn("cannot be judged", lines[0])

    # --- (1) -------------------------------------------------------------------------------------------------------
    def test_27_a_lane_started_exactly_at_t_and_running_keeps_it(self):
        self.T = float(int(self.now) - 600)  # whole seconds: the transcript's millisecond time reads back as T
        self.put_marker()
        self.lane(self.LANE, [self.prompt(self.T)])
        self.assert_kept(self.stop(background_tasks=self.running(self.LANE))[0])

    # --- (2) -------------------------------------------------------------------------------------------------------
    def test_28_a_background_lane_started_before_t_and_back_after_t_does_not_keep_it(self):
        self.ledger_off()
        self.put_marker()
        self.lane(self.LANE, [self.prompt(self.T - 300), self.end(self.T + 60)])
        self.assert_removed(self.stop()[0])

    def test_29_a_turn_start_between_t_and_the_return_does_not_count_for_the_return(self):
        self.ledger_off()
        self.put_marker()
        self.lane(self.LANE, [self.prompt(self.T + 60), self.end(self.T + 200)])
        self.notification(self.T + 100)
        self.assert_kept(self.stop()[0])

    def test_30_a_background_return_without_a_return_time_keeps_it(self):
        self.ledger_off()
        self.put_marker()
        back = self.end(self.T + 120)
        del back["timestamp"]
        self.lane(self.LANE, [self.prompt(self.T + 60), back])
        self.notification(self.T + 180)
        self.assert_kept(self.stop()[0])

    # --- (3) -------------------------------------------------------------------------------------------------------
    def test_31_a_message_sent_before_t_does_not_keep_it(self):
        self.ledger_off()
        self.put_marker()
        self.lane(self.MATE, [self.prompt(self.T - 300), self.end(self.T - 200)], teammate=True, name="mate")
        self.send(self.T - 100, "mate")
        self.assert_removed(self.stop()[0])

    def test_32_a_teammate_woken_after_t_whose_prompt_is_written_and_back_does_not_keep_it(self):
        self.ledger_off()
        for shape in ("background", "foreground"):  # a foreground return has no notice turn of its own
            with self.subTest(shape=shape):
                self.main = []
                self.put_marker()
                self.lane(self.MATE, [self.prompt(self.T - 300), self.end(self.T - 200), self.prompt(self.T + 70),
                                      self.end(self.T + 120)], shape=shape, teammate=True, name="mate")
                self.send(self.T + 60, "mate")
                if shape == "background":
                    self.notification(self.T + 180)
                self.assert_removed(self.stop()[0])

    def woken_past_the_tail(self):
        """A teammate woken by a message at T+60 that worked past its transcript tail and came back at T+200."""
        self.ledger_off()
        self.put_marker()
        work = self.busy(self.T + 80)
        self.assertGreater(lane_ledger.parse_ts(work[-1]["timestamp"]), self.T + 80)
        self.lane(self.MATE, [self.prompt(self.T - 300), self.end(self.T - 200), self.prompt(self.T + 70), *work,
                              self.end(self.T + 200)], teammate=True, name="mate")
        self.send(self.T + 60, "mate")

    def test_33_a_teammate_woken_past_its_tail_and_back_without_a_notice_turn_keeps_it(self):
        self.woken_past_the_tail()
        self.assert_kept(self.stop()[0])

    def test_34_a_teammate_woken_past_its_tail_and_back_with_its_notice_turn_does_not_keep_it(self):
        self.woken_past_the_tail()
        self.notification(self.T + 250)
        self.assert_removed(self.stop()[0])

    def test_35_a_teammate_back_before_the_message_keeps_it_though_a_turn_started_after_its_return(self):
        self.ledger_off()
        self.put_marker()
        self.lane(self.MATE, [self.prompt(self.T - 300), self.end(self.T + 30)], teammate=True, name="mate")
        self.notification(self.T + 40)
        self.send(self.T + 60, "mate")
        self.assert_kept(self.stop()[0])

    # --- (4) -------------------------------------------------------------------------------------------------------
    def test_36_a_running_background_task_that_is_no_subagent_does_not_keep_it(self):
        self.put_marker()
        self.assert_removed(self.stop(background_tasks=self.running("b9999999999999999", kind="local_bash"))[0])

    def test_37_a_subagent_task_that_is_not_running_does_not_keep_it(self):
        self.put_marker()
        tasks = [dict(t, status="completed") for t in self.running("a9999999999999999")]
        self.assert_removed(self.stop(background_tasks=tasks)[0])

    def test_38_a_running_subagent_task_that_is_a_lane_started_before_t_does_not_keep_it(self):
        self.put_marker()
        self.lane(self.LANE, [self.prompt(self.T - 300)], finished=False)
        self.assert_removed(self.stop(background_tasks=self.running(self.LANE))[0])

    # --- (5) -------------------------------------------------------------------------------------------------------
    def test_39_an_error_while_reading_the_lanes_keeps_it_with_one_line(self):
        self.ledger_off()  # the lane check does not read the lanes then; only the report turn does
        self.put_marker()
        self.write_main()
        module = load("hook_context")
        real = module.load_sibling

        def broken(name):
            found = real(name)
            if name == "lane_ledger":
                found.read_lanes = mock.Mock(side_effect=OSError("lanes gone"))
            return found

        payload = json.dumps(self.payload())
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(module, "load_sibling", side_effect=broken), \
                mock.patch("sys.stdin", io.StringIO(payload)), redirect_stdout(out), redirect_stderr(err):
            code = module.main(["--root", str(self.root), "--home", str(self.home)])
        self.assertEqual((0, ""), (code, out.getvalue()), err.getvalue())
        lines = [ln for ln in err.getvalue().splitlines() if ln.startswith("hook_context: report-turn")]
        self.assertEqual(1, len(lines), err.getvalue())
        self.assertIn("cannot be judged", lines[0])
        self.assertIn("lanes gone", lines[0])
        self.assertTrue(self.marker().is_file())

    def test_40_a_lane_with_no_activity_time_that_is_not_back_keeps_it_with_one_line(self):
        self.ledger_off()
        self.put_marker()
        self.folder.mkdir(parents=True)
        (self.folder / f"agent-{self.LANE}.meta.json").write_text(json.dumps({"name": "x"}), encoding="utf-8")
        (self.folder / f"agent-{self.LANE}.jsonl").write_text(
            json.dumps({"type": "assistant", "timestamp": iso(self.T + 60), "message": {"content": "x"}}) + "\n",
            encoding="utf-8")
        self.assert_unjudged(self.stop()[0])

    def test_41_a_returned_lane_with_no_activity_time_does_not_keep_it_and_says_nothing(self):
        self.ledger_off()
        self.put_marker()
        records = [self.prompt(self.T + 60), self.end(self.T + 120)]
        for rec in records:
            del rec["timestamp"]
        self.lane(self.LANE, records)
        proc, _ = self.stop()
        self.assert_removed(proc)
        self.assertEqual("", proc.stderr)

    def test_42_a_main_transcript_tail_that_starts_after_t_keeps_it_with_one_line(self):
        self.put_marker()
        self.main = [self.prompt(self.T - 100), *self.padding(self.T + 10)]
        self.assert_unjudged(self.stop()[0])

    def test_43_a_main_transcript_tail_that_reaches_back_before_t_does_not_keep_it(self):
        self.put_marker()
        self.main = [self.prompt(self.T - 100), *self.padding(self.T - 50)]
        self.assert_removed(self.stop()[0])

    def test_44_a_main_transcript_tail_with_no_time_at_all_keeps_it_with_one_line(self):
        self.put_marker()
        self.write_transcript(self.prompt(self.T - 100), *self.padding(None), usage_record(100_000))
        args = [sys.executable, str(SCRIPT), "--root", str(self.root), "--home", str(self.home)]
        proc = subprocess.run(args, input=json.dumps(self.payload()), capture_output=True, text=True,
                              encoding="utf-8", env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)),
                              cwd=str(self.tmp), timeout=20)
        self.assert_unjudged(proc)

    # --- the stop's output ------------------------------------------------------------------------------------------
    def test_45_a_notice_stop_removes_it_and_prints_what_it_prints_without_a_marker(self):
        self.put_marker()
        proc, out = self.stop(percent=75)
        self.assert_removed(proc)
        self.assertEqual({"systemMessage": "context 75%"}, out)
        bare, bare_out = self.stop(percent=75, root=self.tmp / "state-without-marker")
        self.assertEqual((bare.stdout, bare.returncode), (proc.stdout, proc.returncode))
        self.assertEqual(bare_out, out)


class FillCycleTests(ContextCase):
    """`max-blocks` counts per fill cycle: a stop that reads usage under the warn level in effect clears the state."""

    FRESH = {"blocks": 0, "blocked_at": None, "blocked_pct": None, "step": None}

    def state_file(self, session=SESSION):
        return self.root / "context-guard" / f"{session}.json"

    def put_state(self, session=SESSION, **fields):
        data = dict({"blocks": 2, "blocked_at": time.time() - 7200, "blocked_pct": 95, "step": 9}, **fields)
        path = self.state_file(session)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return data

    def read_state(self, session=SESSION):
        return json.loads(self.state_file(session).read_text(encoding="utf-8"))

    def stop(self, percent, session=SESSION, **changes):
        self.at(percent)
        return self.run_hook(self.payload(session_id=session, **changes))

    def clear_state(self):
        shutil.rmtree(self.root / "context-guard", ignore_errors=True)

    def test_f1_an_unreadable_usage_leaves_the_count_alone(self):
        self.write_transcript({"type": "user", "message": {"role": "user", "content": "hi"}})
        no_path = self.payload(last_assistant_message="")
        del no_path["transcript_path"]
        cases = (("no transcript_path", no_path),
                 ("missing file", self.payload(last_assistant_message="",
                                               transcript_path=str(self.tmp / "none.jsonl"))),
                 ("no usage record", self.payload(last_assistant_message="")))
        for name, data in cases:
            with self.subTest(name):
                self.put_state()
                before = self.state_file().read_bytes()
                proc, out = self.run_hook(data)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIsNone(out, proc.stdout)
                self.assertIn("context usage unknown", proc.stderr)
                self.assertEqual(self.state_file().read_bytes(), before)

    def test_f2_usage_under_warn_starts_the_count_again(self):
        for percent in (0, 69):
            for fields in ({}, {"blocks": 1}):
                with self.subTest(percent=percent, fields=fields):
                    self.put_state(**fields)
                    proc, out = self.stop(percent)
                    self.assert_silent(proc, out)
                    self.assertEqual(proc.stderr, "")
                    self.assertEqual(self.read_state(), self.FRESH)

    def test_f3_usage_from_warn_up_to_block_leaves_the_count_alone(self):
        for percent in (70, 80, 93):
            with self.subTest(percent=percent):
                t = self.put_state(step=None)["blocked_at"]
                self.assert_notice(*self.stop(percent), percent)
                state = self.read_state()
                self.assertEqual(state["blocks"], 2)
                self.assertEqual(state["blocked_at"], t)
                self.assertEqual(state["blocked_pct"], 95)
                self.assertEqual(state["step"], percent // 10)
                self.assert_silent(*self.stop(95))  # still at the cap
        for percent in (70, 80, 93):
            with self.subTest("step already recorded", percent=percent):
                self.put_state(step=percent // 10)
                before = self.state_file().read_bytes()
                self.assert_silent(*self.stop(percent))
                self.assertEqual(self.state_file().read_bytes(), before)
                self.assertEqual(self.read_state()["blocks"], 2)

    def test_f4_a_capped_session_blocks_again_after_the_context_was_emptied(self):
        self.at(95)
        self.assertIn("block 1 of 2", self.assert_blocked(*self.run_hook()))
        self.assertIn("block 2 of 2", self.assert_blocked(*self.run_hook()))
        self.assert_silent(*self.run_hook())
        self.assert_silent(*self.run_hook())
        self.at(85)
        self.assert_notice(*self.run_hook(), 85)
        self.at(95)
        self.assert_silent(*self.run_hook())  # it never went under warn: still at the cap
        self.at(69)
        self.assert_silent(*self.run_hook())
        self.assertEqual(self.read_state(), self.FRESH)
        self.at(95)
        self.assertIn("block 1 of 2", self.assert_blocked(*self.run_hook()))
        self.assertIn("block 2 of 2", self.assert_blocked(*self.run_hook()))
        self.assert_silent(*self.run_hook())
        self.at(10)  # the next fill cycle
        self.assert_silent(*self.run_hook())
        self.assertEqual(self.read_state(), self.FRESH)
        self.at(95)
        self.assertIn("block 1 of 2", self.assert_blocked(*self.run_hook()))
        self.assertIn("block 2 of 2", self.assert_blocked(*self.run_hook()))
        self.assert_silent(*self.run_hook())

    def test_f5_the_handoff_marks_of_the_old_cycle_do_not_cover_the_new_one(self):
        now = time.time()
        with self.subTest("old handoff"):
            session = "cycle-old"
            self.put_state(session, blocked_at=now - 7200)
            path = self.handoff(session, name="old-session.tmp")
            os.utime(path, (now - 3600, now - 3600))
            self.assert_silent(*self.stop(10, session))
            proc, out = self.stop(95, session)
            self.assertIn("block 1 of 2", self.assert_blocked(proc, out))
        with self.subTest("fresh handoff"):
            session = "cycle-fresh"
            self.put_state(session, blocked_at=now - 7200)
            self.handoff(session, name="fresh-session.tmp")
            self.assert_silent(*self.stop(10, session))
            self.assert_silent(*self.stop(95, session))
            self.assertEqual(self.read_state(session), self.FRESH)

    def test_f6_no_state_file_is_written_when_there_is_nothing_to_clear(self):
        self.assert_silent(*self.stop(10))
        self.assertFalse((self.root / "context-guard").exists())
        self.put_state(**self.FRESH)
        old = time.time() - 3600
        os.utime(self.state_file(), (old, old))
        before = (self.state_file().stat().st_mtime_ns, self.state_file().read_bytes())
        self.assert_silent(*self.stop(10))
        self.assertEqual((self.state_file().stat().st_mtime_ns, self.state_file().read_bytes()), before)

    def test_f7_a_state_file_that_cannot_be_read_is_left_and_the_hook_ends(self):
        for name in ("damaged", "folder", "link"):
            with self.subTest(name):
                self.clear_state()
                self.state_file().parent.mkdir(parents=True)
                if name == "damaged":
                    self.state_file().write_text("{broken", encoding="utf-8")
                elif name == "folder":
                    self.state_file().mkdir()
                else:
                    target = self.tmp / "linked-state.json"
                    target.write_text(json.dumps(self.put_state()), encoding="utf-8")
                    self.state_file().unlink()
                    try:
                        os.symlink(target, self.state_file())
                    except (OSError, NotImplementedError, AttributeError):
                        continue  # no links here (Windows without the right to make one)
                proc, out = self.stop(10)
                self.assert_silent(proc, out)
                self.assertEqual(proc.stderr, "")
                if name == "folder":
                    self.assertTrue(self.state_file().is_dir())
                    continue
                if name == "damaged":
                    self.assertEqual(self.state_file().read_text(encoding="utf-8"), "{broken")
                self.assertIn("block 1 of 2", self.assert_blocked(*self.stop(95)))
                if name == "damaged":
                    self.assertEqual(self.read_state()["blocks"], 1)

    def test_f8_off_and_the_other_pass_conditions_leave_the_count_alone(self):
        cases = ({"agent_id": "a0123456789abcdef"}, {"stop_hook_active": True}, {"user_requested": True},
                 {"stop_reason": "context_limit"}, None)
        for changes in cases:
            with self.subTest(changes=changes):
                if changes is None:
                    self.user_rules("## context-guard\noff: true\n")
                    changes = {}
                self.put_state()
                before = self.state_file().read_bytes()
                proc, out = self.stop(10, **changes)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIsNone(out, proc.stdout)
                self.assertEqual(self.state_file().read_bytes(), before)

    def test_f9_the_warn_of_the_layer_decides_the_end_of_a_cycle(self):
        self.user_rules("## context-guard\nwarn: 50\nblock: 60\nmax-blocks: 1\n")
        self.at(60)
        self.assertIn("block 1 of 1", self.assert_blocked(*self.run_hook()))
        self.assert_silent(*self.run_hook())
        self.at(55)
        self.assert_notice(*self.run_hook(), 55)
        self.at(60)
        self.assert_silent(*self.run_hook())  # 55 is over this warn: the count stays
        self.at(49)
        self.assert_silent(*self.run_hook())
        self.at(60)
        self.assertIn("block 1 of 1", self.assert_blocked(*self.run_hook()))

    def test_f10_the_warn_in_effect_after_a_lowered_block_decides_it(self):
        (self.home / ".claude" / "settings.json").write_text(
            json.dumps({"modelSettings": {"claude-opus-5-5": {"autoCompactWindow": 500000}}}), encoding="utf-8")
        t = self.put_state(step=None, blocked_pct=45)["blocked_at"]  # block 44, warn in effect 34
        self.assert_notice(*self.stop(40), 40)
        state = self.read_state()
        self.assertEqual((state["blocks"], state["blocked_at"], state["blocked_pct"]), (2, t, 45))
        self.assert_silent(*self.stop(30))
        self.assertEqual(self.read_state(), self.FRESH)

    def test_f11_another_sessions_count_is_not_cleared(self):
        self.put_state()
        self.put_state(OTHER_SESSION)
        other = self.state_file(OTHER_SESSION).read_bytes()
        self.assert_silent(*self.stop(10))
        self.assertEqual(self.read_state(), self.FRESH)
        self.assertEqual(self.state_file(OTHER_SESSION).read_bytes(), other)
        self.assert_silent(*self.stop(95, OTHER_SESSION))

    def test_f12_the_block_message_counts_per_fill_cycle(self):
        self.at(95)
        first = self.assert_blocked(*self.run_hook())
        self.assertIn("block 1 of 2 for this fill cycle", first)
        self.assertNotIn("for this session", first)
        self.assertIn("block 2 of 2 for this fill cycle", self.assert_blocked(*self.run_hook()))


class WakeHomeTests(unittest.TestCase):
    """lean follow-up U7 (E8): the wake judgment's functions live in the ledger."""

    def test_w1_the_wake_judgment_has_one_home(self):
        for name in ("lane_activity", "sent_to"):
            with self.subTest(name):
                self.assertTrue(callable(getattr(lane_ledger, name, None)), name)
                self.assertFalse(hasattr(hook_context, name), name)


class LaneCloseLineTests(LaneCase):
    """lanetext U0 at the Stop hook: a close line (`lane-close: ` and a ledger command's arguments) is read on the stop
    after the cap, and one that ends a block puts the count back to 0 and shows as a notice. The turn start is written
    with the time of now, after the lane (LaneCase.user_input writes an old fixed time)."""

    AID = "a1111111111111111"

    @staticmethod
    def stamp():
        return datetime.fromtimestamp(time.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    def turn_start(self):
        self.records({"type": "user", "uuid": f"u-{time.time_ns()}", "origin": {"kind": "human"},
                      "turnOrigin": "human", "timestamp": self.stamp(), "message": {"content": "go on"}})

    def lane_feedback(self, reason):
        self.records({"type": "user", "timestamp": self.stamp(), "message": {"content": "Stop hook feedback:\n" + reason}})

    def stop_text_events(self):
        return [ev for ev, _ in lane_ledger.read_events(self.ledger()) if ev.get("via") == "stop-text"]

    @staticmethod
    def applicable(text):
        """How many lines of `text`, and of its backtick spans each set on a line of its own, the close line reader
        reads and parse_close splits without a usage error."""
        n = 0
        for piece in text.splitlines() + text.split("`")[1::2]:  # each line, and each span between two backticks
            for line in lane_ledger.close_lines(piece):
                try:
                    lane_ledger.parse_close(line)
                except lane_ledger.Usage:
                    continue
                n += 1
        return n

    def test_close_line_is_read_on_the_stop_after_the_cap(self):
        self.lane(self.AID, "bg", finished=True)
        self.turn_start()
        self.row("wu-3")
        for active in (False, True, False):
            self.lane_feedback(self.assert_blocked(*self.stop(stop_hook_active=active)))
        proc, out = self.stop(stop_hook_active=True, last_assistant_message=f"lane-close: done {self.AID}")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertNotIn("decision", out)
        self.assertIn("lane check blocked 3 times this turn; unresolved: wu-3.", out["systemMessage"])
        self.assertIn(f"lane check: recorded from the report: done bg ({self.AID})", out["systemMessage"])
        self.assertEqual(1, len(self.stop_text_events()))
        self.assertEqual(0, self.applicable(out["systemMessage"]))

    def test_close_line_that_ends_a_block_resets_the_count_and_is_shown(self):
        folder = self.home / ".claude" / "projects" / "-tmp-proj"  # the evidence seal watches a session folder
        folder.mkdir(parents=True)
        self.transcript = folder / f"{SESSION}.jsonl"
        self.at(10)
        self.row("ok-row", "declared", REASON)  # the ledger file exists when the seal is made
        self.assertIsNone(evidence_seal.start(self.payload(), self.root, self.home))
        self.lane(self.AID, "bg", finished=True)
        self.turn_start()
        self.row("wu-3")  # a return alone does not block
        reason = self.assert_blocked(*self.stop())
        self.assertIn(f"returned lane bg ({self.AID})", reason)
        self.assertIn("Where the ledger command cannot run, write `lane-close: ` and the same arguments", reason)
        self.assertEqual(0, self.applicable(reason))
        self.lane_feedback(reason)
        self.row("wu-3", "declared", REASON, op="defer")
        proc, out = self.stop(last_assistant_message=f"lane-close: done {self.AID}")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertNotIn("decision", out or {})
        self.assertIn(f"lane check: recorded from the report: done bg ({self.AID})", out["systemMessage"])
        self.assertEqual(1, len(self.stop_text_events()))
        self.row("wu-4")
        proc, out = self.stop()
        reason = self.assert_blocked(proc, out)
        self.assertIn("lane block 1 of 3", reason)
        self.assertNotIn("evidence check", reason)
        self.assertNotIn("evidence check", out.get("systemMessage", ""))

    def test_close_line_hook_notices_hold_no_close_line(self):
        said = []
        self.ledger().parent.mkdir(parents=True)  # lane check error: reading the ledger raises
        self.ledger().mkdir()
        said.append(self.stop()[1]["systemMessage"])
        self.assertIn("[devenv] lane check error", said[-1])
        self.setUp()  # a count file that cannot be written
        self.row("wu-3")
        (self.root / "lanes" / "stop").write_text("not a folder", encoding="utf-8")
        said.append(self.stop()[1]["systemMessage"])
        self.assertIn("could not record its block count", said[-1])
        self.setUp()  # a count file that cannot be read
        self.row("wu-3")
        (self.root / "lanes" / "stop").mkdir(parents=True)
        (self.root / "lanes" / "stop" / f"{SESSION}.json").write_text("{corrupt", encoding="utf-8")
        said.append(self.stop()[1]["systemMessage"])
        self.assertIn("could not read its block count", said[-1])
        for text in said:
            with self.subTest(text=text[:60]):
                self.assertEqual(0, self.applicable(text))
                self.assertFalse(any(ln.lstrip().startswith("lane-close: ") for ln in text.splitlines()), text)


class LaneIdleStopTests(LaneCase):
    """idlecheck U1 at the Stop hook: a background run with no running lane and no waiting row blocks the stop, the
    block counts with the others, and the fourth stop of the turn passes with the cap's notice."""

    AID = "a1111111111111111"
    SHELL = {"id": "bsdvcikyj", "type": "shell", "status": "running", "description": "Start 900-second sleep in background",
             "command": "sleep 900"}

    @staticmethod
    def stamp():
        return datetime.fromtimestamp(time.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    def turn_start(self):
        self.records({"type": "user", "uuid": f"u-{time.time_ns()}", "origin": {"kind": "human"},
                      "turnOrigin": "human", "timestamp": self.stamp(), "message": {"content": "go on"}})

    def lane_feedback(self, reason):
        self.records({"type": "user", "timestamp": self.stamp(), "message": {"content": "Stop hook feedback:\n" + reason}})

    def test_idle_block_counts_with_the_cap_and_the_fourth_stop_passes(self):
        self.lane(self.AID, "bg", finished=True)
        meta = self.transcript.with_suffix("") / "subagents" / f"agent-{self.AID}.meta.json"
        lane_ledger.append_event(self.ledger(), {"op": "done", "session": SESSION, "ts": time.time(), "name": "bg",
                                                 "agent_id": self.AID, "returned_at": meta.stat().st_mtime})
        self.turn_start()
        tasks = [dict(self.SHELL)]
        for n in (1, 2, 3):
            reason = self.assert_blocked(*self.stop(background_tasks=tasks))
            self.assertIn("main idle: background run bsdvcikyj (sleep 900) is running", reason)
            self.assertIn("on a line of its own; when the user told you to stop or the turn waits for an answer, start "
                          "no lane and only record the waiting row with --blocker user\n", reason)
            self.assertTrue(reason.endswith(f"(lane block {n} of 3 this turn)"), reason)
            self.lane_feedback(reason)
        proc, out = self.stop(background_tasks=tasks)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertNotIn("decision", out)
        self.assertIn("lane check blocked 3 times this turn; unresolved: main idle.", out["systemMessage"])

    def test_unencodable_text_in_a_stop_input_still_blocks(self):
        # a shell command with a lone surrogate (written escaped): the stop still blocks, exit 0, one JSON object
        self.lane(self.AID, "bg", finished=True)
        meta = self.transcript.with_suffix("") / "subagents" / f"agent-{self.AID}.meta.json"
        lane_ledger.append_event(self.ledger(), {"op": "done", "session": SESSION, "ts": time.time(), "name": "bg",
                                                 "agent_id": self.AID, "returned_at": meta.stat().st_mtime})
        tasks = [{"id": "b1", "type": "shell", "status": "running", "command": "echo \ud800 x"}]
        proc, out = self.stop(background_tasks=tasks)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("block", (out or {}).get("decision"), proc.stdout)
        self.assertIn("main idle: background run b1 (echo ? x)", out["reason"])
        self.setUp()  # a refused close line whose text holds the same kind of character
        self.lane(self.AID, "bg", finished=True)
        self.turn_start()
        proc, out = self.stop(last_assistant_message=f"lane-close: done {self.AID} \ud800")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("block", (out or {}).get("decision"), proc.stdout)
        self.assertIn("close line not applied (", out["reason"])


class StopOutputWriteTests(LaneCase):
    """hookout U1: the Stop hook writes its output object as ASCII-escaped JSON, so a character the stdout encoding
    cannot write (a lone surrogate from a file name, a narrow locale) neither ends the hook nor drops the block.
    The evidence seal holds a file name that is absent on disk (the state after that file was removed)."""

    AID = "a1111111111111111"
    STRICT_UTF8 = {"PYTHONIOENCODING": "utf-8:strict", "PYTHONUTF8": "1"}  # pinned, never the server's locale
    NARROW = {"PYTHONIOENCODING": "latin-1:strict", "PYTHONUTF8": "1"}
    SHELL = {"id": "b1", "type": "shell", "status": "running", "command": "sleep 900"}

    def setUp(self):
        super().setUp()
        folder = self.home / ".claude" / "projects" / "-tmp-proj"
        folder.mkdir(parents=True)
        self.folder = folder
        self.transcript = folder / f"{SESSION}.jsonl"
        self.at(10)
        self.lane(self.AID, "bg", finished=True)
        meta = self.transcript.with_suffix("") / "subagents" / f"agent-{self.AID}.meta.json"
        lane_ledger.append_event(self.ledger(), {"op": "done", "session": SESSION, "ts": time.time(), "name": "bg",
                                                 "agent_id": self.AID, "returned_at": meta.stat().st_mtime})
        self.assertIsNone(evidence_seal.start(self.payload(), self.root, self.home))

    def ghost(self, name, old=False):
        """Adds a sealed `append` file `name` (absent on disk) to the seal; `old` backdates it so its removal counts
        as the transcript cleanup (a notice), not as a block."""
        seal_file = self.root / "evidence-seal" / f"{SESSION}.json"
        seal = json.loads(seal_file.read_text(encoding="utf-8"))
        entry = dict(next(e for e in seal["files"].values() if e["kind"] == "append"))
        if old:
            entry["mtime"] = int(time.time()) - 40 * 86400
        seal["files"][str(self.folder / name)] = entry
        seal_file.write_text(json.dumps(seal), encoding="utf-8")  # ASCII escapes, as the engine writes it

    def stop_with(self, env, **changes):
        environ = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), **env)
        proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root)],
                              input=json.dumps(self.payload(**changes)), capture_output=True, text=True,
                              encoding="utf-8", env=environ, cwd=str(self.tmp), timeout=60)
        out = json.loads(proc.stdout) if proc.stdout.strip() else None
        return proc, out

    def test_stop_output_blocks_when_a_file_name_is_not_utf8(self):
        for case, name in (("ctl", "ev.jsonl"), ("udcff", "ev\udcff.jsonl")):
            with self.subTest(case=case):
                self.setUp()
                self.ghost(name)
                proc, out = self.stop_with(self.STRICT_UTF8)
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertIsNotNone(out, proc.stderr)
                self.assertEqual("block", out.get("decision"), out)
                self.assertIn("removed", out["reason"])
                self.assertIn(name, out["reason"])
                self.assertTrue(proc.stdout.isascii(), proc.stdout)

    def test_stop_output_notice_with_such_a_name_keeps_the_lane_block(self):
        for case, name in (("ctl", "ev.jsonl"), ("udcff", "ev\udcff.jsonl")):
            with self.subTest(case=case):
                self.setUp()
                self.ghost(name, old=True)
                proc, out = self.stop_with(self.STRICT_UTF8, background_tasks=[dict(self.SHELL)])
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertIsNotNone(out, proc.stderr)
                self.assertEqual("block", out.get("decision"), out)
                self.assertIn("main idle", out["reason"])
                self.assertIn(name, out["systemMessage"])
                self.assertTrue(proc.stdout.isascii(), proc.stdout)

    def test_stop_output_writes_in_a_narrow_stdout_encoding(self):
        name = "ev" + chr(0xD55C) + ".jsonl"  # a character UTF-8 can write and latin-1 cannot
        self.ghost(name)
        proc, out = self.stop_with(self.NARROW)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIsNotNone(out, proc.stderr)
        self.assertEqual("block", out.get("decision"), out)
        self.assertIn(name, out["reason"])
        self.assertTrue(proc.stdout.isascii(), proc.stdout)

    def stop_raw(self, env, payload):
        """hookout U2: the hook run with `payload` as raw UTF-8 bytes on stdin (no ASCII escapes) and `env` on top:
        (process, stdout text, parsed output or None)."""
        environ = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), **env)
        proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root)],
                              input=json.dumps(payload, ensure_ascii=False).encode("utf-8"), capture_output=True,
                              env=environ, cwd=str(self.tmp), timeout=60)
        text = proc.stdout.decode("utf-8")
        return proc, text, (json.loads(text) if text.strip() else None)

    def test_hookout_stop_in_a_utf8_folder_blocks_under_a_narrow_stdin(self):
        # the transcript lies outside the home's projects folder, so the evidence seal setUp wrote does not look at it
        for case, folder in (("ctl", "proj-ascii"), ("korean", chr(0xD55C) + chr(0xAE00))):
            with self.subTest(case=case):
                self.setUp()
                self.proj = self.tmp / folder
                self.proj.mkdir()
                self.transcript = self.proj / "transcript.jsonl"
                self.at(10)
                self.lane(self.AID, "bg", finished=True)
                meta = self.transcript.with_suffix("") / "subagents" / f"agent-{self.AID}.meta.json"
                lane_ledger.append_event(self.ledger(), {"op": "done", "session": SESSION, "ts": time.time(),
                                                         "name": "bg", "agent_id": self.AID,
                                                         "returned_at": meta.stat().st_mtime})
                proc, text, out = self.stop_raw(self.NARROW, self.payload(background_tasks=[dict(self.SHELL)]))
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertIsNotNone(out, proc.stderr)
                self.assertEqual("block", out.get("decision"), out)
                self.assertIn("main idle", out["reason"])


class LaneCiteStopTests(LaneCase):
    """premise U1b: the cite notice of lane_ledger.cite_notices reaches the Stop hook's systemMessage, in a session
    with no lane signal and next to a lane block, and never enters the block."""

    NOTICE = ("lane check: cite: rules/sample-rules.md:4 is cited without its whole line in this message; the whole "
              "line, what it protects and what this action touches should be shown")

    def test_cite_notice_reaches_the_stop_hook_output(self):
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True, capture_output=True)  # read from its top
        (self.proj / "rules").mkdir()
        (self.proj / "rules" / "sample-rules.md").write_bytes((FIXTURES / "premise" / "rules-sample.md").read_bytes())
        last = (FIXTURES / "premise" / "message-cited.md").read_text(encoding="utf-8")
        with self.subTest("(a) a session with no lane signal"):
            proc, out = self.stop(last_assistant_message=last)
            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertIsNotNone(out, proc.stderr)
            self.assertNotIn("decision", out)
            self.assertIn(self.NOTICE, out["systemMessage"].split("\n"))
            self.assertFalse((self.root / "lanes").exists())
        with self.subTest("(b) a session with a return not handled beside a waiting row"):
            self.lane("a1111111111111111", "bg", finished=True)
            self.row("wu-3")  # a return alone does not block
            proc, out = self.stop(last_assistant_message=last)
            reason = self.assert_blocked(proc, out)
            self.assertIn("returned lane bg (a1111111111111111)", reason)
            self.assertTrue(reason.endswith("(lane block 1 of 3 this turn)"), reason)
            self.assertNotIn("lane check: cite: ", reason)
            self.assertIn(self.NOTICE, out["systemMessage"].split("\n"))


class LaneSeenStopTests(LaneCase):
    """laneseen: the return gate (hook_return.py stop, as the harness calls it) writes a return record; the first stop
    that blocks (for a waiting row here: a return alone passes, returnseen2) holds its head and writes a shown record
    right before the block goes out; the next stop passes without a hand mark. A stop that passes for the cap or a count it cannot write writes nothing."""

    AID = "a1111111111111111"

    def returned(self, text="all green\nnext: merge", aid=AID):
        payload = {"session_id": SESSION, "transcript_path": str(self.transcript), "cwd": str(self.proj),
                   "hook_event_name": "SubagentStop", "stop_hook_active": False, "agent_id": aid,
                   "agent_type": "worker", "last_assistant_message": text}
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        proc = subprocess.run([sys.executable, str(SCRIPTS / "hook_return.py"), "stop", "--root", str(self.root)],
                              input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8", env=env,
                              cwd=str(self.tmp), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("", proc.stdout.strip(), "the return gate's output is unchanged")
        records = self.ops("returned")
        self.assertTrue(records, proc.stderr)
        return records[-1]["id"]

    def ops(self, op):
        return [ev for ev, _ in lane_ledger.read_events(self.ledger()) if ev["op"] == op]

    def test_a_return_blocks_once_with_its_head_and_the_next_stop_passes_without_a_hand_mark(self):
        self.user_input()
        self.lane(self.AID, "bg", finished=True)
        rid = self.returned()
        self.row("wu-3")
        reason = self.assert_blocked(*self.stop())
        self.assertIn(f"returned lane bg ({self.AID}): 1 return(s) not shown yet; a return shown here does not "
                      "block the next stop", reason)
        saved = self.root / "returns" / SESSION / f"{self.AID}-1.md"  # order retsave: saved with lean off too
        self.assertIn(f"  return {rid} · full text: {saved}\n  | all green\n  | next: merge", reason)
        self.assertEqual([rid], [ev["id"] for ev in self.ops("shown")])
        self.feedback()
        self.row("wu-3", "declared", REASON, op="defer")
        self.assert_silent(*self.stop(stop_hook_active=True))
        self.assertEqual([], self.ops("done"), "no hand mark was needed")
        self.assertEqual(1, len(self.ops("shown")), "a pass writes no shown record")

    def test_v2_a_stop_past_the_cap_writes_no_shown_record_and_the_next_turn_shows_it(self):
        self.user_input()
        self.row("wu-3")
        for _ in range(3):
            self.assert_blocked(*self.stop())
            self.feedback()
        self.lane(self.AID, "bg", finished=True)
        rid = self.returned()
        proc, out = self.stop(stop_hook_active=True)
        self.assertNotIn("decision", out)
        self.assertIn("blocked 3 times", out["systemMessage"])
        self.assertEqual([], self.ops("shown"))
        self.user_input("next")
        reason = self.assert_blocked(*self.stop())
        self.assertIn(f"return {rid}", reason)
        self.assertEqual([rid], [ev["id"] for ev in self.ops("shown")])

    def test_v2_a_count_that_cannot_be_written_writes_no_shown_record(self):
        self.lane(self.AID, "bg", finished=True)
        self.returned()
        self.row("wu-3")
        (self.root / "lanes" / "stop").write_text("not a folder", encoding="utf-8")
        proc, out = self.stop()
        self.assertNotIn("decision", out or {})
        self.assertIn("could not record its block count", out["systemMessage"])
        self.assertEqual([], self.ops("shown"))

    def test_v5_an_unreadable_record_passes_with_a_notice_and_is_shown_once(self):
        self.lane(self.AID, "bg", finished=True)
        lane_ledger.append_event(self.ledger(), {"op": "returned", "session": SESSION, "ts": time.time(),
                                                 "id": "r-broken", "agent_id": self.AID, "head": None, "saved": None})
        proc, out = self.stop()
        self.assertNotIn("decision", out)
        self.assertIn("lane check: lane bg: return r-broken has no readable text, so it was not shown",
                      out["systemMessage"])
        self.assertEqual(["r-broken"], [ev["id"] for ev in self.ops("shown")])
        self.assert_silent(*self.stop())

    def test_f2_an_empty_or_control_only_reply_blocks_once_with_an_empty_quote_then_passes(self):  # fix pass 2
        for n, text in enumerate(("", "\x07\x1b", "\n" * 10 + "FAIL"), start=1):
            with self.subTest(text=text):
                if self.ledger().exists():
                    self.ledger().unlink()
                self.lane(self.AID, "bg", finished=True)
                rid = self.returned(text)
                self.row("wu-3")
                reason = self.assert_blocked(*self.stop())
                saved = self.root / "returns" / SESSION / f"{self.AID}-{n}.md"  # order retsave: saved with lean off too
                self.assertIn(f"  return {rid} · full text: {saved}\n  | ", reason)
                self.assertNotIn("no readable text", reason)
                self.assertEqual([rid], [ev["id"] for ev in self.ops("shown")])
                self.feedback()
                self.row("wu-3", "declared", REASON, op="defer")
                self.assert_silent(*self.stop(stop_hook_active=True))

    def test_v3_the_stop_reads_its_start_time_before_the_shown_records(self):
        self.lane(self.AID, "bg", finished=True)
        rid = self.returned()
        self.row("wu-3")
        started = time.time()
        lane_ledger.append_event(self.ledger(), {"op": "shown", "session": SESSION, "ts": started + 5, "id": rid,
                                                 "stop": started})
        with redirect_stderr(io.StringIO()):
            out = hook_context.lane_part(self.payload(), self.root, self.home, started=started)
        self.assertEqual("block", (out or {}).get("decision"), out)
        self.assertIn(f"return {rid}", out["reason"])


if __name__ == "__main__":
    unittest.main()
