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
from unittest import mock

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


class EvidenceGateTests(HookCase):
    """The evidence order, fix pass 2 (P2): at the stop point, a review lane's verdict-file reply (the replies the mark
    check exempts, under the same conditions) whose verdict file says H 1 or more on line 2 goes back once when the
    lines in the definitions' shape `{H, …}` (review_rounds.evidence_lines) are not as many as that H, or when one of
    them holds no evidence field. The reason names line numbers, never the verdict's words. Fix pass 5: the check
    runs only on a stop with stop_hook_active false, after the gate's own judgement found nothing to send back and
    never for a peer handoff turn; a stop with stop_hook_active true passes as on the parent, so a chain of stops
    sends back at most once."""

    SID = "00000000-0000-4000-8000-0000000000e1"
    REVIEWER = "reviewer" + "-high"
    SECRET = "zq-verdict-words"
    CLOSING = "Key decision and why: none\nOrder wrong or better way: none"

    def setUp(self):
        super().setUp()
        self.lean_on()
        folder = self.home / ".claude" / "agents"
        folder.mkdir(parents=True)
        shutil.copy(ROOT / "baseline" / "files" / "agents" / f"{self.REVIEWER}.md", folder)

    def verdict(self, line2, *lines, name="plan-review" + "-verdict.md"):
        path = self.proj / name
        path.write_text(f"Additional instructions received: 0\n{line2}\n" + "".join(f"{ln}\n" for ln in lines),
                        encoding="utf-8")
        return path

    def stop(self, path=None, line2="H 1 · M 0 · L 0", text=None, **changes):
        text = text if text is not None else (f"Additional instructions received: 0\n{line2}\n{path}\n"
                                              f"{self.CLOSING}")
        changes = {"agent_type": self.REVIEWER, "session_id": self.SID, **changes}
        return self.run_hook("stop", self.stop_input(text, **changes))

    def test_a_field_less_h_line_goes_back_once_with_its_line_number(self):
        path = self.verdict("H 2 · M 0 · L 0", "{H, a, regress: x, y.py:1} (ran)",
                            f"- [H new] {{H, {self.SECRET}, no field, y.py:3}} (read)")
        reason = self.assert_blocked(*self.stop(path, "H 2 · M 0 · L 0"))
        for words in ("line 4", "`regress:`", "`class:`", "`origin:", "`quote:`", "`{H, ", "M", "line 2",
                      "verdict file"):
            self.assertIn(words, reason)
        self.assertNotIn("line 3", reason)
        self.assertNotIn(self.SECRET, reason)
        self.assertIn("`review record` writes line 2 as it is", reason)  # fix pass 7, V3
        self.assertNotIn("counts such a line as M", reason)
        # msgfix decision 5: the reply is sent again in its shape, its count line as the fixed line 2
        for words in ("finish again with a reply of the same shape", "its count line the same as line 2 of the "
                      "fixed verdict file"):
            self.assertIn(words, reason)
        self.assertNotIn("with the same reply", reason)
        self.assert_passed(*self.stop(path, "H 2 · M 0 · L 0", stop_hook_active=True))

    def test_a_count_that_differs_from_line_2_goes_back_once(self):
        for line2, lines, said in (("H 2 · M 0 · L 0", ["{H, a, regress: x}", "", "H2 · b · regress: x"], "1 line"),
                                   ("H 1 · M 0 · L 0", ["- H1 · closed · fixed (ran)", "1. {H, a, regress: x}"],
                                    "0 lines")):
            with self.subTest(lines=lines):
                shutil.rmtree(self.root / "returns", ignore_errors=True)
                path = self.verdict(line2, *lines)
                reason = self.assert_blocked(*self.stop(path, line2))
                self.assertIn(f"line 2 says {line2.split(' · ')[0]} but {said}", reason)
                self.assert_passed(*self.stop(path, line2, stop_hook_active=True))

    def test_a_finding_wrapped_over_two_lines_goes_back_once(self):  # fix pass 4, judge r2 H1
        path = self.verdict("H 1 · M 0 · L 0", "{H, writes overwrite the original,",
                            "class: data loss, origin: save.py:42} (read)")
        reason = self.assert_blocked(*self.stop(path))
        self.assertIn("line 2 says H 1 but 0 lines", reason)
        self.assert_passed(*self.stop(path, stop_hook_active=True))

    def test_a_brace_inside_a_wrapped_finding_does_not_make_it_one_line(self):  # fix pass 5, judge r3 H1
        path = self.verdict("H 1 · M 0 · L 0", "{H, saving {} overwrites the original,",
                            "class: data loss, origin: save.py:42} (read)")
        self.assertIn("line 2 says H 1 but 0 lines", self.assert_blocked(*self.stop(path)))

    def test_a_finding_wrapped_after_an_inner_brace_goes_back_once(self):  # fix pass 6, T1
        path = self.verdict("H 1 · M 0 · L 0", "{H, saving an empty object {}",
                            "overwrites the original, class: data loss, origin: save.py:42} (read)")
        self.assertIn("line 2 says H 1 but 0 lines", self.assert_blocked(*self.stop(path)))

    def test_fields_on_every_h_line_or_h_0_pass(self):
        for line2, lines in (("H 1 · M 0 · L 0", ["{H, a, class: stall, origin: y.py:3} (read)"]),
                             ("H 0 · M 1 · L 0", ["{H, a, no field}", "{M, b}"])):
            with self.subTest(line2=line2):
                self.assert_passed(*self.stop(self.verdict(line2, *lines), line2))

    def test_an_unreadable_verdict_a_structure_verdict_or_no_count_line_is_left_to_the_record(self):
        bad = self.proj / ("bad-review" + "-verdict.md")
        bad.write_bytes(b"x\nH 1 \xff M 0 \xff L 0\n{H, a}\n")
        cases = (self.verdict("no count line", "{H, a}"), bad,
                 self.verdict("H 1 · M 0 · L 0", "{H, a, no field}", name="x-structure" + "-verdict.md"))
        for path in cases:
            with self.subTest(path=path.name):
                self.assert_passed(*self.stop(path))

    def test_lean_off_an_ordinary_reply_and_another_type_are_not_checked(self):
        path = self.verdict("H 1 · M 0 · L 0", "{H, a, no field}")
        self.assert_passed(*self.stop(path, agent_type="general-purpose"))
        self.assert_passed(*self.stop(text=f"H 1 · M 0 · L 0\n{{H, a, no field}} (read)"))
        self.lean_off()
        self.assert_passed(*self.stop(path))

    def test_a_stop_hook_chain_this_gate_did_not_start_passes_as_before(self):
        path = self.verdict("H 1 · M 0 · L 0", "{H, a, no field}")
        self.assert_passed(*self.stop(path, stop_hook_active=True))

    def test_an_active_stop_passes_whatever_the_verdict_file_holds_and_prints_nothing(self):  # fix pass 5, S2 (1)
        cases = (self.verdict("H 1 · M 0 · L 0", "{H, a, no field}"),
                 self.verdict("H 2 · M 0 · L 0", "{H, a, regress: x}", name="b-review" + "-verdict.md"))
        self.assert_blocked(*self.stop(cases[0]))  # the chain's one send-back, for evidence
        for path in cases:
            for text in (None, f"Additional instructions received: 0\nH 1 · M 0 · L 0\n{path}\n{body(40)}"):
                with self.subTest(path=path.name, long=text is not None):
                    proc, out = self.stop(path, text=text, stop_hook_active=True)
                    self.assert_passed(proc, out)
                    self.assertIsNone(out)
                    self.assertEqual("", proc.stderr)

    def test_a_reply_the_gate_sends_back_gets_its_reason_not_the_evidence_one(self):  # fix pass 5, S2 (2)
        path = self.verdict("H 1 · M 0 · L 0", "{H, a, no field}")
        text = f"Additional instructions received: 0 {'x' * 3000}\nH 1 · M 0 · L 0\n{path}\n{self.CLOSING}"
        reason = self.assert_blocked(*self.stop(path, text=text))
        self.assertIn("-character", reason)
        self.assertNotIn("evidence field", reason)
        self.assert_passed(*self.stop(path, stop_hook_active=True))  # the chain's one send-back went out

    def test_a_peer_handoff_turn_is_not_checked_for_evidence(self):  # fix pass 5, S2 (3)
        path = self.verdict("H 1 · M 0 · L 0", "{H, a, no field}")
        payload = self.stop_input(f"Additional instructions received: 0\nH 1 · M 0 · L 0\n{path}\n{self.CLOSING}",
                                  agent_type=self.REVIEWER, session_id=self.SID)
        hook = load("hook_return")
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            self.assertIsNotNone(hook.decide_stop(copy.deepcopy(payload), str(self.root)))  # not a peer turn
            with mock.patch.object(hook, "peer_turn", return_value=True):
                self.assertIsNone(hook.decide_stop(copy.deepcopy(payload), str(self.root)))

    def test_no_record_file_is_made_in_the_session_folder(self):  # fix pass 5, S2 (4)
        path = self.verdict("H 1 · M 0 · L 0", "{H, a, no field}")
        self.assert_blocked(*self.stop(path))
        self.assert_passed(*self.stop(path, stop_hook_active=True))
        self.assert_blocked(*self.stop(text=body(40) + " (ran)"))
        self.assert_passed(*self.stop(text=body(40) + " (ran)", stop_hook_active=True))
        names = sorted(p.name for p in (self.root / "returns" / self.SID).iterdir())
        saved = re.compile(r"a0123456789abcdef-[0-9]+(-rewrite)?\.md")
        self.assertEqual([], [n for n in names if not saved.fullmatch(n) and not n.endswith(".sent-back")], names)

    def test_after_a_length_send_back_a_reply_that_is_no_verdict_file_reply_passes_with_no_new_line(self):
        """Fix pass 4, judge r2 H2: as on the parent, the stop after the gate's send-back passes a reply that is no
        verdict-file reply before any peer turn or layer check, so it prints no stderr line again."""
        (self.home / ".claude" / "devenv.local.md").write_text("## lean-limits\nreturn_lines: many\n",
                                                               encoding="utf-8")
        proc, out = self.stop(text=body(40) + " (ran)")
        self.assert_blocked(proc, out)
        self.assertIn("hook_return: ", proc.stderr)  # the layer warning, printed once by the chain's first stop
        for text in (body(40) + " (ran)", "Additional instructions received: 0\ndone (ran)"):
            with self.subTest(text=text[:20]):
                proc, out = self.stop(text=text, stop_hook_active=True)
                self.assert_passed(proc, out)
                self.assertEqual("", proc.stderr)

    def test_after_a_length_send_back_a_teammate_with_no_transcript_gets_no_second_line(self):
        sub = self.tmp / "sess" / "subagents"
        sub.mkdir(parents=True)
        agent = "a0123456789abcdef"
        (sub / f"agent-{agent}.meta.json").write_text(json.dumps(
            {"agentType": "worker-lane", "taskKind": "in_process_teammate", "customAgentType": self.REVIEWER}),
            encoding="utf-8")
        where = {"agent_type": "worker-lane", "agent_id": agent, "transcript_path": str(self.tmp / "sess.jsonl"),
                 "agent_transcript_path": str(sub / f"agent-{agent}.jsonl")}
        proc, out = self.stop(text=body(40) + " (ran)", **where)
        self.assert_blocked(proc, out)
        self.assertIn("peer turn not judged (transcript missing)", proc.stderr)
        proc, out = self.stop(text="Additional instructions received: 0\ndone (ran)", stop_hook_active=True, **where)
        self.assert_passed(proc, out)
        self.assertEqual("", proc.stderr)

    def test_a_new_chain_checks_again(self):
        path = self.verdict("H 1 · M 0 · L 0", "{H, a, no field}")
        self.assert_blocked(*self.stop(path))
        self.assert_passed(*self.stop(path, stop_hook_active=True))
        self.assert_blocked(*self.stop(path))


class CoreRuleTests(HookCase):
    """Order ctxfill-u4: at the stop point a saved reply that is neither a pointer nor a peer handoff turn's, from a type
    whose definition has the frontmatter line `devenv-return-core: 1200`, is limited to 1,200 characters (`return_chars`
    when that is smaller) beside `return_lines`; every other check goes by the layer limits as before, the handback point
    does not use the core limit, and the definition's body never sets it."""

    CORE = "1200"
    OLD = "a core of at most 1,200 characters"  # the sentence that was the switch before fix pass 3
    POINTER = "a pointer of at most 8 lines and 1,200 characters"
    MARKS = "End each line with (ran), (reran), (read), (inferred) or (unverified)."
    VERDICT = "If the order has a line `Verdict file: <path>`, write the verdict there."
    CLOSING = "Key decision and why: none\nOrder wrong or better way: none"
    AID, SID = "a0123456789abcdef", "fixture-session"

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("DEVENV_USAGE_LOG", None)  # the test runner turns the usage record off; codes() reads it
        self.lean_on()
        self.agent("core-agent", core=self.CORE)

    def agent(self, name, *rules, core=None, head="", tail=""):
        """A definition whose `## Return` section holds `rules`, with `head` before it and `tail` after it; `core` is
        the text after `devenv-return-core:` in its frontmatter (None: no such line)."""
        folder = self.home / ".claude" / "agents"
        folder.mkdir(parents=True, exist_ok=True)
        section = "\n".join(f"- {rule}" for rule in rules)
        key = "" if core is None else f"devenv-return-core: {core}\n"
        (folder / f"{name}.md").write_text(f"---\nname: {name}\ndescription: d\n{key}---\n\n# A\n{head}\n## Return\n\n"
                                           f"{section}\n{tail}", encoding="utf-8")

    def stop(self, text, kind="core-agent", **changes):
        return self.run_hook("stop", self.stop_input(text, agent_type=kind, **changes))

    def handback(self, text, kind="core-agent", **changes):
        return self.run_hook("handback", self.handback_input(text, agent_type=kind, **changes))

    def user_rules(self, text):
        (self.home / ".claude" / "devenv.local.md").write_text(text, encoding="utf-8")

    def place(self, name):
        return self.root / "returns" / self.SID / name

    def sent_back(self, agent=AID):
        return self.place(f"{agent}.sent-back").is_file()

    def codes(self):
        """The reason codes of the newest usage line."""
        [log] = (self.root / "usage").glob("*.jsonl")
        return json.loads(log.read_text(encoding="utf-8").splitlines()[-1])["reasons"]

    # --- (a) the limit ------------------------------------------------------------------------------------------
    def test_a_1201_characters_go_back_with_the_limit_and_the_saved_path(self):
        text = "x" * 1201
        reason = self.assert_blocked(*self.stop(text))
        saved = self.place(f"{self.AID}-1.md")
        for words in ("1201-character return", "the limit is 1200 characters", "at most 30 lines and 1200 characters",
                      f"put the line `full text: {saved}` in it"):
            self.assertIn(words, reason)
        self.assertEqual(text, saved.read_text(encoding="utf-8"))
        self.assertTrue(self.sent_back())

    def test_a_1200_characters_pass(self):
        crlf = "x" * 600 + "\r\n" + "y" * 599
        self.assertEqual(1201, len(crlf))
        for case, text in (("ascii", "x" * 1200), ("korean", chr(0xAC00) * 1200), ("crlf", crlf)):
            with self.subTest(case=case):
                proc, out = self.stop(text)
                self.assert_passed(proc, out)
                self.assertIsNone(out)
        self.assertFalse(self.sent_back())

    # --- (b) how often, and the handback point --------------------------------------------------------------------
    def test_b_a_rewrite_passes_at_any_length_and_the_next_round_is_judged_again(self):
        self.assert_blocked(*self.stop("x" * 1500))
        self.assert_passed(*self.stop("y" * 1500, stop_hook_active=True))
        self.assertEqual("y" * 1500, self.place(f"{self.AID}-2-rewrite.md").read_text(encoding="utf-8"))
        self.assert_blocked(*self.stop("z" * 1500))
        self.assertTrue(self.place(f"{self.AID}-3.md").is_file())

    def test_b_the_handback_point_keeps_the_layer_limits(self):
        self.assert_passed(*self.handback("x" * 1500))
        self.assertFalse((self.data / "handback").exists(), "the one denial of the agent is not used up")
        reason = self.assert_denied(*self.handback("x" * 2501))
        self.assertIn("the limit is 2500 characters", reason)
        self.assert_passed(*self.handback("x" * 5000))

    def test_b_a_handback_without_a_mark_goes_back_for_the_mark_only(self):
        self.agent("marked-agent", self.MARKS, core=self.CORE)
        reason = self.assert_denied(*self.handback("x" * 1500, "marked-agent"))
        self.assertIn("No result line says how it was checked.", reason)
        self.assertNotIn("-character return", reason)

    # --- (c) the switch: the frontmatter key, and nothing else ----------------------------------------------------
    def keeps_the_layer_limit(self, kind):
        self.assert_passed(*self.stop("x" * 1500, kind))
        self.assertIn("the limit is 2500 characters", self.assert_blocked(*self.stop("x" * 2501, kind)))

    def test_c_types_without_the_key_keep_the_layer_limit(self):
        self.agent("plain-agent", "Return the result.")
        for kind in ("plain-agent", "no-such-agent", "general-purpose"):
            with self.subTest(kind=kind):
                self.keeps_the_layer_limit(kind)
        folder = self.home / ".claude" / "agents"
        rest = b"description: d\ndevenv-return-core: 1200\n---\n\n## Return\n\n- Return the result.\n"
        # one at a time and last: an unreadable file in the folder leaves the other types unknown too
        for kind, data in (("broken-agent", b"---\nname: &a broken-agent\n" + rest),
                           ("bytes-agent", b"---\nname: bytes-agent\n" + rest + b"\xff\n")):
            with self.subTest(kind=kind):
                (folder / f"{kind}.md").write_bytes(data)
                self.keeps_the_layer_limit(kind)
                (folder / f"{kind}.md").unlink()

    def test_c_only_the_value_1200_counts(self):
        for value in ("", "800", "1201", "2500", "1,200", "1200.0", "01200", "true", "[1200]", "1200 characters",
                      "\n  a: b"):
            with self.subTest(value=value):
                self.agent("value-agent", core=value)
                self.keeps_the_layer_limit("value-agent")
        folder = self.home / ".claude" / "agents"
        self.agent("value-agent", core="1200  # characters")
        crlf = (folder / "value-agent.md").read_text(encoding="utf-8").replace("name: value", "name: crlf")
        (folder / "crlf-agent.md").write_bytes(crlf.replace("\n", "\r\n").encode())
        for kind in ("value-agent", "crlf-agent"):
            with self.subTest(kind=kind):
                self.assertIn("the limit is 1200 characters", self.assert_blocked(*self.stop("x" * 1500, kind)))

    def test_c_the_body_of_a_definition_never_sets_the_core_limit(self):  # judge r1 H2, r2 H1, r3 H1, structure M1
        rule = f"- {self.OLD}\n"
        bodies = {"the section": f"\n{rule}", "a later part": f"\n### Size\n\n{rule}",
                  "an indented heading": f"\n # Notes\n\n{rule}", "a level 1 heading": f"\n# Notes\n\n{rule}",
                  "a tab heading": f"\n#\tNotes\n\n{rule}", "a = underline": f"\nNotes\n=====\n\n{rule}",
                  "a - underline": f"\nNotes\n-----\n\n{rule}", "an empty heading": f"\n##\n\n{rule}",
                  "a comment": f"\n<!--\n{rule}-->\n", "a fence": f"\n```\n{rule}```\n",
                  "a negation": f"\n- Your reply is not {self.OLD}.\n",
                  "the key": "\ndevenv-return-core: 1200\n"}
        for case, tail in bodies.items():
            with self.subTest(case=case):
                self.agent("body-agent", "Return the result.", tail=tail)
                self.keeps_the_layer_limit("body-agent")
        for head in (f"\n{rule}", f"\n## Returns\n\n{rule}"):
            with self.subTest(head=head):
                self.agent("body-agent", "Return the result.", head=head)
                self.keeps_the_layer_limit("body-agent")
        self.agent("bare-agent", core=self.CORE)  # and with the key no text of the body turns it off
        folder = self.home / ".claude" / "agents"
        front = (folder / "bare-agent.md").read_text(encoding="utf-8").split("\n# A\n")[0]
        (folder / "bare-agent.md").write_text(f"{front}\nNo section.\n", encoding="utf-8")
        self.assertIn("the limit is 1200 characters", self.assert_blocked(*self.stop("x" * 1500, "bare-agent")))

    def test_c_a_reply_that_was_not_saved_keeps_the_layer_limit(self):  # fix pass 1, judge H1
        (self.root / "returns").write_text("not a folder", encoding="utf-8")
        proc, out = self.stop("x" * 1500)
        self.assert_passed(proc, out)
        self.assertIsNone(out)
        self.assertIn("reply not saved", proc.stderr)
        reason = self.assert_blocked(*self.stop("x" * 2501))
        self.assertIn("the limit is 2500 characters", reason)
        self.assertNotIn("full text:", reason)
        self.assert_passed(*self.stop("x" * 1500, agent_id=""))  # no usable id: nothing is saved either

    # --- (d) pointers ---------------------------------------------------------------------------------------------
    def test_d_a_pointer_keeps_its_own_limits_and_path_check(self):
        self.agent("both-agent", self.POINTER, core=self.CORE)
        (self.proj / "u4-return.md").write_text("the whole return\n", encoding="utf-8")

        def rows(lines, chars, name="u4-return.md"):
            text = "\n".join([f"return file: {name}"] + ["d"] * (lines - 1))
            return text + "x" * (chars - len(text))

        self.assert_passed(*self.stop(rows(8, 1200), "both-agent"))
        for case, text in (("9 lines", rows(9, 900)), ("1201 characters", rows(8, 1201))):
            with self.subTest(case=case):
                self.assertIn("is a pointer, limited to 8 lines and 1200 characters",
                              self.assert_blocked(*self.stop(text, "both-agent")))
        self.assertIn("The path in the `return file:` line",
                      self.assert_blocked(*self.stop(rows(6, 300, "missing.md"), "both-agent")))
        plain = "\n".join(["d"] * 9)
        self.assert_passed(*self.stop(plain + "x" * (900 - len(plain)), "both-agent"))
        self.assert_passed(*self.stop(body(30), "both-agent"))
        self.assertIn("the limit is 30 lines", self.assert_blocked(*self.stop(body(31), "both-agent")))
        self.assertIn("the limit is 1200 characters", self.assert_blocked(*self.stop("x" * 1201, "both-agent")))
        # without the pointer rule a `return file:` line makes no pointer: the core limit, and no path check
        self.assert_passed(*self.stop(rows(9, 1200, "missing.md")))
        reason = self.assert_blocked(*self.stop(rows(9, 1201, "missing.md")))
        self.assertIn("the limit is 1200 characters", reason)
        self.assertNotIn("pointer", reason)

    # --- (e) the layer value --------------------------------------------------------------------------------------
    def test_e_a_smaller_layer_limit_wins_and_a_larger_one_does_not_raise_the_core(self):
        self.user_rules("## lean-limits\nreturn_chars: 800\n")
        self.assert_passed(*self.stop("x" * 800))
        self.assertIn("the limit is 800 characters", self.assert_blocked(*self.stop("x" * 801)))
        self.user_rules("## lean-limits\nreturn_chars: 5000\n")
        self.assert_passed(*self.stop("x" * 1200))
        self.assertIn("the limit is 1200 characters", self.assert_blocked(*self.stop("x" * 1201)))

    # --- (f) peer turns and the lean state ------------------------------------------------------------------------
    def test_f_a_peer_handoff_turn_keeps_its_own_limits(self):
        sub = self.tmp / "sess" / "subagents"
        sub.mkdir(parents=True)
        log = sub / f"agent-{self.AID}.jsonl"
        (sub / f"agent-{self.AID}.meta.json").write_text(json.dumps(
            {"agentType": "worker-lane", "taskKind": "in_process_teammate", "customAgentType": "core-agent"}),
            encoding="utf-8")
        call = {"type": "tool_use", "id": "t1", "name": "SendMessage", "input": {"to": "peer-b", "message": "m"}}
        turn = [{"type": "assistant", "message": {"stop_reason": "end_turn",
                                                  "content": [{"type": "text", "text": "before"}]}},
                {"type": "user", "message": {
                    "content": '<teammate-message teammate_id="peer-b">hi</teammate-message>'}},
                {"type": "assistant", "message": {"stop_reason": "tool_use", "content": [call]}},
                {"type": "user", "message": {
                    "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "sent"}]}}]
        log.write_text("".join(json.dumps(record) + "\n" for record in turn), encoding="utf-8")
        where = {"kind": "worker-lane", "agent_transcript_path": str(log)}
        self.assert_passed(*self.stop("x" * 300, **where))
        self.assertIn("the limit for this turn is 300 characters", self.assert_blocked(*self.stop("x" * 1201, **where)))
        self.user_rules("## lean-limits\npeer_return_chars: 1000\n")
        self.assert_passed(*self.stop("x" * 1000, **where))
        log.write_text("", encoding="utf-8")  # no peer turn: the core limit of the meta file's type
        self.assertIn("the limit is 1200 characters", self.assert_blocked(*self.stop("x" * 1201, **where)))

    def test_f_lean_off_passes_and_saves(self):
        self.lean_off()
        self.assert_passed(*self.stop("x" * 5000))
        self.assertEqual("x" * 5000, self.place(f"{self.AID}-1.md").read_text(encoding="utf-8"))

    def test_f_an_unreadable_lean_state_judges_with_a_warning(self):
        (self.root / "lean-mode.json").write_text("{broken", encoding="utf-8")
        proc, out = self.stop("x" * 1201)
        self.assertIn("the limit is 1200 characters", self.assert_blocked(proc, out))
        self.assertIn("lean", out["systemMessage"])

    # --- (h) two reasons in one send-back -------------------------------------------------------------------------
    def test_h_length_and_a_missing_mark_go_back_together(self):
        self.dev_on()
        self.agent("marked-agent", self.MARKS, core=self.CORE)
        reason = self.assert_blocked(*self.stop("x" * 1500, "marked-agent"))
        self.assertIn("1500-character return; the limit is 1200 characters.", reason)
        self.assertIn("No result line says how it was checked.", reason)
        self.assertEqual(["chars", "method"], sorted(self.codes()))
        self.assert_passed(*self.stop("x" * 1500, "marked-agent", stop_hook_active=True))

    # --- (i) a verdict-file reply ---------------------------------------------------------------------------------
    def verdict_reply(self, chars, finding, note=""):
        """A verdict-file reply of `chars` characters whose verdict file holds the one H line `finding`."""
        path = self.proj / ("plan-review" + "-verdict.md")
        path.write_text(f"Additional instructions received: 0\nH 1 · M 0 · L 0\n{finding}\n", encoding="utf-8")
        ending = f"\nH 1 · M 0 · L 0\n{path}\n{self.CLOSING}"
        head = f"Additional instructions received: 0 {note}"
        return head + "x" * (chars - len(head) - len(ending)) + ending

    def test_i_a_verdict_file_reply_over_the_core_limit_still_has_its_evidence_checked(self):
        self.dev_on()
        self.agent("review-agent", self.VERDICT, self.MARKS, core=self.CORE)
        bare, full = "{H, a, no field}", "{H, a, regress: x, y.py:1}"
        length, evidence, mark = "-character return", "no evidence field", "No result line says how it was checked."

        def judged(chars, finding, agent, note=""):
            text = self.verdict_reply(chars, finding, note)
            self.assertEqual(chars, len(text))
            return self.assert_blocked(*self.stop(text, "review-agent", agent_id=agent))

        with self.subTest(case="1500 characters, no field"):
            reason = judged(1500, bare, "both")
            self.assertIn("1500-character return; the limit is 1200 characters.", reason)
            self.assertIn(evidence, reason)
            self.assertLess(reason.index(length), reason.index(evidence))
            self.assertIn(f"full text: {self.place('both-1.md')}", reason)
            self.assertEqual(1, reason.count("[devenv return length hook;"))
            self.assertTrue(reason.startswith("[devenv return length hook;"))
            self.assertNotIn(mark, reason)
            self.assertEqual(["chars", "evidence"], sorted(self.codes()))
            self.assertTrue(self.sent_back("both"))
            last = self.records()[-1]
            self.assertEqual(("return_block", 1, 1500), (last["kind"], last["no_evidence"], last["chars"]))
        with self.subTest(case="1200 characters, no field"):
            reason = judged(1200, bare, "short")
            self.assertIn(evidence, reason)
            self.assertNotIn(length, reason)
            self.assertEqual(["evidence"], self.codes())
            self.assertFalse(self.sent_back("short"))
        with self.subTest(case="1500 characters, a field"):
            reason = judged(1500, full, "long")
            self.assertIn(length, reason)
            self.assertNotIn(evidence, reason)
            self.assertNotIn(mark, reason)
            self.assertEqual(["chars"], self.codes())
            self.assertNotIn("no_evidence", self.records()[-1])
        with self.subTest(case="2501 characters, no field"):
            reason = judged(2501, bare, "over", "(read) ")  # over the layer limit such a reply needs a mark, as before
            self.assertIn("2501-character return; the limit is 1200 characters.", reason)
            self.assertNotIn(evidence, reason)
            self.assertEqual(["chars"], self.codes())


if __name__ == "__main__":
    unittest.main()
