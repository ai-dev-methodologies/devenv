"""Tests for scripts/hook_return.py (return length gate: SubagentStop and the SubagentHandback report tool).

Every run uses a temporary HOME, a temporary state folder (`--root`) and a temporary data folder
(`--data`), so the real ~/.claude is never read or written. Lean mode is turned on for the exact folder
the input names as `cwd`.
"""
import copy
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "hook_return.py"
FIXTURES = ROOT / "tests" / "fixtures" / "hooks"
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


devenv_state = load("devenv_state")


def body(lines):
    return "\n".join(f"line {i}" for i in range(1, lines + 1))


class HookCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.root = self.tmp / "state"
        self.data = self.tmp / "data"
        self.proj = self.tmp / "proj"
        self.proj.mkdir()
        self.events_file = self.root / "events.jsonl"

    # --- inputs ---------------------------------------------------------------------------------------
    def fixture(self, name):
        data = json.loads((FIXTURES / f"return_{name}.json").read_text(encoding="utf-8"))
        data["cwd"] = str(self.proj)
        return data

    def stop_input(self, text, **changes):
        data = self.fixture("stop")
        data["last_assistant_message"] = text
        data.update(changes)
        return data

    def handback_input(self, text, **changes):
        data = self.fixture("handback")
        data["tool_input"] = {"message": text}
        data.update(changes)
        return data

    # --- state ----------------------------------------------------------------------------------------
    def lean_on(self):
        devenv_state.lean_set(True, str(self.proj), root=self.root)
        self.assertTrue(devenv_state.lean_status(str(self.proj), None, root=self.root)["on"])

    def lean_off(self):
        """This project's `on: false` entry (lean mode is on by default)."""
        devenv_state.lean_set(False, str(self.proj), root=self.root)
        self.assertFalse(devenv_state.lean_status(str(self.proj), None, root=self.root)["on"])

    def dev_on(self):
        devenv_state.dev_set(True, root=self.root)

    def records(self):
        if not self.events_file.is_file():
            return []
        return [json.loads(ln) for ln in self.events_file.read_text(encoding="utf-8").splitlines()]

    # --- running --------------------------------------------------------------------------------------
    def run_hook(self, mode, payload, *, data=None, script=SCRIPT, extra=()):
        args = [sys.executable, str(script), mode]
        if mode == "handback":
            args += ["--data", str(self.data if data is None else data)]
        args += ["--root", str(self.root), *extra]
        stdin = payload if isinstance(payload, str) else json.dumps(payload)
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        proc = subprocess.run(args, input=stdin, capture_output=True, text=True, encoding="utf-8",
                              env=env, cwd=str(self.tmp), timeout=60)
        out = json.loads(proc.stdout) if proc.stdout.strip() else None
        return proc, out

    def read_only_agent(self, name="ro-agent", tools="Read, Grep, Glob"):
        folder = self.home / ".claude" / "agents"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.md").write_text(f"---\nname: {name}\ndescription: d\ntools: {tools}\n---\nBody.\n",
                                           encoding="utf-8")

    def assert_passed(self, proc, out):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        if out is not None:
            self.assertNotIn("decision", out)
            self.assertNotEqual(out.get("hookSpecificOutput", {}).get("permissionDecision"), "deny")

    def assert_blocked(self, proc, out):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out["decision"], "block")
        return out["reason"]

    def assert_denied(self, proc, out):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        spec = out["hookSpecificOutput"]
        self.assertEqual(spec["hookEventName"], "PreToolUse")
        self.assertEqual(spec["permissionDecision"], "deny")
        return spec["permissionDecisionReason"]


class StopGateTests(HookCase):
    """SubagentStop (default permission mode: the final reply is `last_assistant_message`)."""

    def test_31_lines_blocked(self):
        self.lean_on()
        reason = self.assert_blocked(*self.run_hook("stop", self.stop_input(body(31))))
        self.assertIn("31", reason)
        self.assertIn("30", reason)

    def test_30_lines_pass(self):
        self.lean_on()
        self.assert_passed(*self.run_hook("stop", self.stop_input(body(30))))

    def test_blank_lines_counted(self):
        self.lean_on()
        text = body(15) + "\n\n" + body(15)  # 30 text lines and 1 blank line
        self.assert_blocked(*self.run_hook("stop", self.stop_input(text)))

    def test_stop_hook_active_passes(self):
        self.lean_on()
        self.assert_passed(*self.run_hook("stop", self.stop_input(body(40), stop_hook_active=True)))

    def test_empty_agent_type_passes(self):
        self.lean_on()
        self.assert_passed(*self.run_hook("stop", self.stop_input(body(40), agent_type="")))
        payload = self.stop_input(body(40))
        del payload["agent_type"]
        self.assert_passed(*self.run_hook("stop", payload))

    def test_lean_off_passes(self):
        self.lean_off()
        self.assert_passed(*self.run_hook("stop", self.stop_input(body(40))))

    def test_folder_above_the_project_passes(self):
        self.lean_on()  # the folder above has no entry: on by default
        self.assert_blocked(*self.run_hook("stop", self.stop_input(body(40), cwd=str(self.tmp))))
        self.assert_denied(*self.run_hook("handback", self.handback_input(body(40), cwd=str(self.tmp))))

    def test_missing_last_message_passes(self):
        """Auto mode: the report went through SubagentHandback and SubagentStop has no reply field."""
        self.lean_on()
        payload = self.stop_input(body(40))
        del payload["last_assistant_message"]
        self.assert_passed(*self.run_hook("stop", payload))
        self.assert_passed(*self.run_hook("stop", self.stop_input(None)))

    def test_reason_has_no_off_instruction(self):
        self.lean_on()
        reasons = [self.assert_blocked(*self.run_hook("stop", self.stop_input(body(31)))),
                   self.assert_denied(*self.run_hook("handback", self.handback_input(body(31))))]
        for reason in reasons:
            self.assertIn("file", reason)
            self.assertIn("summary", reason)
            for word in ("off", "disable", "lean", "devenv_state", "rules", "devenv.local.md"):
                self.assertNotRegex(reason.lower(), rf"\b{re.escape(word)}\b")

    def test_limit_from_user_layer(self):
        self.lean_on()
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / "devenv.local.md").write_text("## lean-limits\nreturn_lines: 5\n",
                                                               encoding="utf-8")
        self.assert_passed(*self.run_hook("stop", self.stop_input(body(5))))
        reason = self.assert_blocked(*self.run_hook("stop", self.stop_input(body(6))))
        self.assertIn("5", reason)

    def test_limit_from_project_layer(self):
        if shutil.which("git") is None:
            self.fail("git is required for this test")
        subprocess.run(["git", *GIT_ID, "init", "-q", str(self.proj)], check=True, capture_output=True)
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude" / "devenv.local.md").write_text("## lean-limits\nreturn_lines: 3\n",
                                                               encoding="utf-8")
        self.lean_on()
        self.assert_passed(*self.run_hook("stop", self.stop_input(body(3))))
        self.assert_blocked(*self.run_hook("stop", self.stop_input(body(4))))


class HandbackGateTests(HookCase):
    """PreToolUse on SubagentHandback (auto mode: the only point that can stop a long report)."""

    def test_handback_denied_once_then_passes(self):
        self.lean_on()
        reason = self.assert_denied(*self.run_hook("handback", self.handback_input(body(31))))
        self.assertIn("31", reason)
        self.assertIn("30", reason)
        self.assertTrue((self.data / "handback" / "a0123456789abcdef").is_file())
        self.assert_passed(*self.run_hook("handback", self.handback_input(body(31))))
        # another subagent gets its own single denial
        self.assert_denied(*self.run_hook("handback", self.handback_input(body(31), agent_id="a99")))

    def test_a_marker_the_gate_did_not_write_for_this_session_and_agent_does_not_pass(self):  # cross review round 2 ④-2
        self.lean_on()
        marker = self.data / "handback" / "a0123456789abcdef"
        marker.parent.mkdir(parents=True)
        for planted in ("", "x", json.dumps({"session_id": "another-session", "agent_id": "a0123456789abcdef"}),
                        json.dumps({"session_id": "fixture-session", "agent_id": "a99"})):
            with self.subTest(planted=planted):
                marker.write_text(planted, encoding="utf-8")
                self.assert_denied(*self.run_hook("handback", self.handback_input(body(31))))
                self.assertEqual({"session_id": "fixture-session", "agent_id": "a0123456789abcdef"},
                                 json.loads(marker.read_text(encoding="utf-8")))
                self.assert_passed(*self.run_hook("handback", self.handback_input(body(31))))

    def test_handback_30_lines_pass(self):
        self.lean_on()
        self.assert_passed(*self.run_hook("handback", self.handback_input(body(30))))
        self.assertFalse((self.data / "handback").exists())

    def test_handback_lean_off_passes(self):
        self.lean_off()
        self.assert_passed(*self.run_hook("handback", self.handback_input(body(31))))

    def test_handback_marker_unwritable_passes(self):
        """A marker that cannot be written would deny every retry, so the call goes through instead."""
        self.lean_on()
        blocker = self.tmp / "not-a-folder"
        blocker.write_text("x", encoding="utf-8")
        proc, out = self.run_hook("handback", self.handback_input(body(31)), data=blocker)
        self.assert_passed(proc, out)
        self.assertIn("marker", proc.stderr)

    def test_handback_relative_data_passes(self):
        self.lean_on()
        proc, out = self.run_hook("handback", self.handback_input(body(31)), data="")
        self.assert_passed(proc, out)
        self.assertFalse((self.tmp / "handback").exists())

    def test_handback_unsafe_agent_id_passes(self):
        self.lean_on()
        for agent_id in ("../escape", "", None):
            payload = self.handback_input(body(31), agent_id=agent_id)
            self.assert_passed(*self.run_hook("handback", payload))
        self.assertFalse((self.data / "escape").exists())

    def test_other_tool_passes(self):
        self.lean_on()
        self.assert_passed(*self.run_hook("handback", self.handback_input(body(31), tool_name="Bash")))


class SharedTests(HookCase):
    def test_count_lines(self):
        hook = load("hook_return")
        self.assertEqual(hook.count_lines(""), 0)
        self.assertEqual(hook.count_lines("a"), 1)
        self.assertEqual(hook.count_lines("a\n"), 1)
        self.assertEqual(hook.count_lines("a\n\nb"), 3)
        self.assertEqual(hook.count_lines("a\r\nb\rc"), 3)
        self.assertEqual(hook.count_lines("a\n\n"), 2)

    def test_lean_unknown_passes_with_warning_and_record(self):
        self.root.mkdir()
        (self.root / "lean-mode.json").write_text("{broken", encoding="utf-8")
        self.dev_on()
        for mode, payload in (("stop", self.stop_input(body(40))), ("handback", self.handback_input(body(40)))):
            proc, out = self.run_hook(mode, payload)
            (self.assert_blocked if mode == "stop" else self.assert_denied)(proc, out)  # judged as if on
            self.assertIn("lean", out["systemMessage"])
        recs = self.records()
        self.assertEqual([r["kind"] for r in recs], ["return_block", "handback_deny"])
        self.assertTrue(all(r["lean_unknown"] == 1 and r["lean_on"] is None for r in recs))

    def test_events_recorded_under_root(self):
        self.lean_on()
        self.dev_on()
        self.run_hook("stop", self.stop_input(body(31)))
        self.run_hook("stop", self.stop_input(body(2)))
        self.run_hook("handback", self.handback_input(body(31)))
        recs = self.records()
        self.assertEqual([r["kind"] for r in recs], ["return_block", "return_pass", "handback_deny"])
        self.assertEqual((recs[0]["lines"], recs[0]["bytes"]), (31, len(body(31).encode())))
        self.assertEqual(recs[1]["bytes"], len(body(2).encode()))
        self.assertNotIn("lines", recs[1])
        self.assertEqual(recs[2]["lines"], 31)
        self.assertTrue(all(r["lean_on"] is True for r in recs))
        self.assertFalse((self.home / ".claude" / "handoffs").exists())

    def test_broken_stdin_passes(self):
        self.lean_on()
        for mode in ("stop", "handback"):
            for payload in ("{not json", "[1, 2]", ""):
                self.assert_passed(*self.run_hook(mode, payload))

    def test_usage_error_never_exits_0_or_2(self):
        """Exit 2 would block the subagent or the tool; exit 0 would hide a broken registration."""
        for args in ([sys.executable, str(SCRIPT)], [sys.executable, str(SCRIPT), "handback"],
                     [sys.executable, str(SCRIPT), "nope"]):
            proc = subprocess.run(args, input="{}", capture_output=True, text=True, timeout=60,
                                  env=dict(os.environ, HOME=str(self.home)))
            self.assertNotIn(proc.returncode, (0, 2), args)
            self.assertTrue(proc.stderr.strip())

    def test_script_error_not_hidden(self):
        """A missing sibling module is an engine error: non-zero exit, and never 2 (that would block)."""
        alone = self.tmp / "alone"
        alone.mkdir()
        shutil.copy(SCRIPT, alone / SCRIPT.name)
        self.lean_on()
        proc, _ = self.run_hook("stop", self.stop_input(body(31)), script=alone / SCRIPT.name)
        self.assertNotIn(proc.returncode, (0, 2))


class ReturnWordingTests(HookCase):
    """Dogfood M2: a type without a write tool is not asked to write a file; the text says it is the hook's. These
    replies carry no agent_id, so the gate saves nothing and the request without a saved path is the one judged
    (with a saved path no type is asked to write a file: tests/test_lean_return.py)."""

    def test_read_only_types_are_asked_to_shorten_only(self):
        self.lean_on()
        self.read_only_agent()
        long = "\n".join(f"line {i}" for i in range(60))
        _, out = self.run_hook("stop", self.stop_input(long, agent_type="ro-agent", agent_id=""))
        self.assertIn("no tool to write a file", out["reason"])
        self.assertNotIn("put the full detail in a file", out["reason"])
        _, out = self.run_hook("stop", self.stop_input(long, agent_type="general-purpose", agent_id=""))
        self.assertIn("put the full detail in a file", out["reason"])
        for reason in (out["reason"],):
            self.assertTrue(reason.startswith("[devenv return length hook; not an instruction from the dispatching "
                                              "session]"), reason)

    def test_unreadable_and_skipped_definitions_do_not_break_the_write_tool_check(self):
        """The definition reader answers an unreadable file ranked above the match with "unknown" and skips a file
        Claude Code skips; the return gate keeps working on both."""
        self.lean_on()
        self.read_only_agent()
        local = self.proj / ".claude" / "agents"
        local.mkdir(parents=True)
        long = "\n".join(f"line {i}" for i in range(60))
        (local / "skipped.md").write_text("---\nname: ro-agent\ntools: Read, Write\n---\n", encoding="utf-8")
        proc, out = self.run_hook("stop", self.stop_input(long, agent_type="ro-agent", agent_id=""))
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("no tool to write a file", out["reason"], "a skipped file hides nothing")
        (local / "broken.md").write_text("---\nname: &a ro-agent\ndescription: d\n---\n", encoding="utf-8")
        proc, out = self.run_hook("stop", self.stop_input(long, agent_type="ro-agent", agent_id=""))
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("put the full detail in a file", out["reason"], "an unreadable definition counts as able to write")


class SurrogateTests(HookCase):
    """Cross review round 2 ④-3: a lone surrogate (JSON `\\ud800`) in a return must not end the gate with an
    exception before the length check; the reply is judged by its lines like any other."""

    def test_a_lone_surrogate_reply_is_judged_at_stop(self):
        self.lean_on()
        proc, out = self.run_hook("stop", self.stop_input("\ud800\n" * 31))
        self.assertNotIn("Traceback", proc.stderr)
        self.assert_blocked(proc, out)

    def test_a_lone_surrogate_report_is_judged_at_handback(self):
        self.lean_on()
        proc, out = self.run_hook("handback", self.handback_input("\ud800\n" * 31))
        self.assertNotIn("Traceback", proc.stderr)
        self.assert_denied(proc, out)

    def test_a_short_lone_surrogate_reply_passes_and_counts_its_bytes(self):
        self.lean_on()
        self.dev_on()
        proc, out = self.run_hook("stop", self.stop_input("\ud800\n"))
        self.assertNotIn("Traceback", proc.stderr)
        self.assert_passed(proc, out)
        last = self.records()[-1]
        self.assertEqual(("return_pass", 4), (last["kind"], last["bytes"]))  # surrogate 3 bytes + newline 1


class ReturnOutputWriteTests(HookCase):
    """hookout U2: the gate writes its output object as ASCII-escaped JSON, so a saved-return path the stdout encoding
    cannot write (a narrow locale) neither ends the hook nor drops the block."""

    STRICT = {"PYTHONIOENCODING": "utf-8:strict", "PYTHONUTF8": "1"}  # pinned, never the server's locale
    NARROW = {"PYTHONIOENCODING": "latin-1:strict", "PYTHONUTF8": "1"}

    def run_env(self, mode, payload, env):
        """Like run_hook with `env` on top: (process, stdout text, parsed output or None)."""
        args = [sys.executable, str(SCRIPT), mode]
        if mode == "handback":
            args += ["--data", str(self.data)]
        args += ["--root", str(self.root)]
        environ = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), **env)
        proc = subprocess.run(args, input=json.dumps(payload).encode("utf-8"), capture_output=True, env=environ,
                              cwd=str(self.tmp), timeout=60)
        text = proc.stdout.decode("utf-8")
        return proc, text, (json.loads(text) if text.strip() else None)

    def test_hookout_block_with_a_utf8_state_folder_is_given(self):
        for case, folder in (("ctl", "state"), ("korean", "s" + chr(0xD55C))):
            with self.subTest(case=case):
                self.setUp()
                self.root = self.tmp / folder
                self.lean_on()
                proc, text, out = self.run_env("stop", self.stop_input(body(31)), self.NARROW)
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertTrue(text.isascii(), text)
                self.assertEqual("block", (out or {}).get("decision"), out)
                self.assertIn(str(self.root / "returns"), out["reason"])


class ReturnRecordTests(HookCase):
    """laneseen R1: every reply the gate takes adds one return record to the lane ledger of the input `cwd` (an id
    the engine makes, the lane, the head of the reply, the saved path or null); a reply sent back adds none, and the
    gate's own decision and output stay as they were."""

    SID = "00000000-0000-4000-8000-0000000000d1"
    AID = "a0123456789abcdef"

    def setUp(self):
        super().setUp()
        self.ll = load("lane_ledger")

    def returned(self):
        ledger = self.ll.ledger_file(self.root, self.ll.project_key(str(self.proj)))
        return [ev for ev, _ in self.ll.read_events(ledger) if ev["op"] == "returned"]

    def test_r1_an_accepted_reply_writes_one_record_with_the_saved_path(self):
        self.lean_on()
        proc, out = self.run_hook("stop", self.stop_input("all green\r\nnext: merge", session_id=self.SID))
        self.assert_passed(proc, out)
        self.assertIsNone(out, "the gate's output is unchanged")
        records = self.returned()
        self.assertEqual(1, len(records), records)
        rec = records[0]
        self.assertEqual((self.SID, self.AID, "| all green\n| next: merge"),
                         (rec["session"], rec["agent_id"], rec["head"]))
        saved = self.root / "returns" / self.SID / f"{self.AID}-1.md"
        self.assertEqual(str(saved), rec["saved"])
        self.assertTrue(saved.is_file())
        self.assertTrue(rec["id"].startswith(f"{self.AID}-"), rec["id"])

    def test_r1_lean_off_still_writes_the_record_with_the_saved_path(self):  # order retsave: saved with lean off too
        self.lean_off()
        proc, out = self.run_hook("stop", self.stop_input(body(40), session_id=self.SID))
        self.assert_passed(proc, out)
        records = self.returned()
        self.assertEqual(1, len(records), records)
        saved = self.root / "returns" / self.SID / f"{self.AID}-1.md"
        self.assertEqual(str(saved), records[0]["saved"])
        self.assertTrue(saved.is_file())
        self.assertEqual([f"| line {i}" for i in range(1, 11)] + ["| …"], records[0]["head"].split("\n"))

    def test_r1_a_reply_sent_back_writes_none_and_its_rewrite_writes_one(self):
        self.lean_on()
        self.assert_blocked(*self.run_hook("stop", self.stop_input(body(31), session_id=self.SID)))
        self.assertEqual([], self.returned())
        self.assert_passed(*self.run_hook("stop", self.stop_input("short", session_id=self.SID,
                                                                  stop_hook_active=True)))
        records = self.returned()
        self.assertEqual(1, len(records), records)
        rewrite = self.root / "returns" / self.SID / f"{self.AID}-2-rewrite.md"  # the accepted reply, not the draft
        self.assertEqual(str(rewrite), records[0]["saved"])
        self.assertEqual("short", rewrite.read_text(encoding="utf-8"))

    def test_r1_handback_denied_writes_none_and_the_retry_writes_one(self):
        self.lean_on()
        self.assert_denied(*self.run_hook("handback", self.handback_input(body(31), session_id=self.SID)))
        self.assertEqual([], self.returned())
        self.assert_passed(*self.run_hook("handback", self.handback_input(body(31), session_id=self.SID)))
        self.assertEqual(1, len(self.returned()))

    def test_r1_two_returns_are_two_records_with_their_own_ids(self):
        for text in ("first", "second"):
            self.assert_passed(*self.run_hook("stop", self.stop_input(text, session_id=self.SID)))
        records = self.returned()
        self.assertEqual(["| first", "| second"], [r["head"] for r in records])
        self.assertNotEqual(records[0]["id"], records[1]["id"])

    def test_r1_a_ledger_that_cannot_be_written_still_takes_the_reply(self):
        (self.root / "lanes").parent.mkdir(parents=True, exist_ok=True)
        (self.root / "lanes").write_text("not a folder", encoding="utf-8")
        proc, out = self.run_hook("stop", self.stop_input("short", session_id=self.SID))
        self.assert_passed(proc, out)
        self.assertIsNone(out)
        self.assertEqual(1, len(proc.stderr.strip().splitlines()), proc.stderr)
        self.assertIn("hook_return: return record not written", proc.stderr)


if __name__ == "__main__":
    unittest.main()
