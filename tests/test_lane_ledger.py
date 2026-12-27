"""Tests for scripts/lane_ledger.py (the lane ledger: waiting rows with checked blockers, lanes read from the
session folder, returns not handled, the table and its end line).

Every test works in a temporary home with a fake session folder; the real ~/.claude is never read or written.
"""
import contextlib
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "lane_ledger.py"
SID = "11111111-2222-4333-8444-555555555555"
OTHER = "99999999-2222-4333-8444-555555555555"
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
QUESTION = "Should the release wait for the outside reply?"


def load():
    spec = importlib.util.spec_from_file_location("lane_ledger_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class Case(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ)  # this machine's CLAUDE_CONFIG_DIR never reaches a test or its runs
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.root = self.home / ".claude" / "state"
        self.repo = self.tmp / "proj"
        self.repo.mkdir()
        subprocess.run(["git", *GIT_ID, "-C", str(self.repo), "init", "-q", "-b", "main"], check=True,
                       capture_output=True)
        self.project = self.home / ".claude" / "projects" / "-proj"
        self.transcript = self.project / f"{SID}.jsonl"
        self.subagents = self.project / SID / "subagents"
        self.subagents.mkdir(parents=True)
        self.transcript.write_text("", encoding="utf-8")
        self.ll = load()
        self.now = time.time()
        self.settings = self.ll.default_settings()

    # --- session folder ---------------------------------------------------------------------------------
    def lane(self, agent_id, *, name=None, description="a lane", finished=None, teammate=False,
             shape="background", prompt="Work on scripts/a.py", agent_type="worker", parent=None, age=0,
             started=None, records=(), meta_extra=None, write_meta=True):
        """A lane: meta (finished None leaves the key out) and a transcript starting with the prompt record."""
        meta = {"agentType": agent_type, "description": description, "requestShape": shape, "spawnDepth": 1}
        if name is not None:
            meta["name"] = name
        if finished is not None:
            meta["finished"] = finished
        if teammate:
            meta.update(taskKind="in_process_teammate", spawnDepth=0)
            meta.pop("finished", None)
        if parent:
            meta["parentAgentId"] = parent
        meta.update(meta_extra or {})
        start = self.now - 60 if started is None else started
        recs = [{"type": "user", "isSidechain": True, "timestamp": iso(start), "message": {"role": "user",
                 "content": prompt}}, *records]
        path = self.subagents / f"agent-{agent_id}.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
        os.utime(path, (self.now - age, self.now - age))
        if write_meta:
            mp = self.subagents / f"agent-{agent_id}.meta.json"
            mp.write_text(json.dumps(meta), encoding="utf-8")
            os.utime(mp, (self.now - age, self.now - age))
        return path

    @staticmethod
    def end_turn(ts, text="done"):
        return {"type": "assistant", "isSidechain": True, "timestamp": iso(ts),
                "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}}

    @staticmethod
    def wake(ts, text="one more thing"):
        return {"type": "user", "isSidechain": True, "timestamp": iso(ts), "origin": {"kind": "coordinator"},
                "message": {"content": text}}

    @staticmethod
    def write_call(path, ts):
        return {"type": "assistant", "isSidechain": True, "timestamp": iso(ts), "message": {
            "stop_reason": "tool_use", "content": [{"type": "tool_use", "name": "Edit",
                                                     "input": {"file_path": str(path)}}]}}

    def main_records(self, *records):
        with self.transcript.open("a", encoding="utf-8") as fh:
            for r in records:
                fh.write(json.dumps(r) + "\n")

    def user_input(self, ts, text="go on"):
        return {"type": "user", "timestamp": iso(ts), "origin": {"kind": "human"}, "message": {"content": text}}

    def assistant(self, ts, text=None, ask=None):
        content = []
        if text is not None:
            content.append({"type": "text", "text": text})
        if ask is not None:
            content.append({"type": "tool_use", "name": "AskUserQuestion", "input": {"questions": [
                {"question": ask, "options": [{"label": "yes"}, {"label": "no"}]}]}})
        return {"type": "assistant", "timestamp": iso(ts), "message": {"content": content}}

    # --- ledger -----------------------------------------------------------------------------------------
    def ledger(self):
        return self.ll.ledger_file(self.root, self.ll.project_key(self.repo))

    def event(self, op, name=None, session=SID, ago=0, **fields):
        ev = {"op": op, "session": session, "ts": self.now - ago}
        if name is not None:
            ev["name"] = name
        ev.update(fields)
        self.ll.append_event(self.ledger(), ev)

    def add(self, name, *blockers, ago=0, files=None, eta=None, session=SID, op="add"):
        extra = {"blockers": [dict(b) for b in blockers]}
        if files is not None:
            extra["files"] = [str(f) for f in files]
        if eta is not None:
            extra["eta_min"] = eta
        self.event(op, name, session=session, ago=ago, **extra)

    def ctx(self, at_stop=False, background_tasks=None, last_message=None, now=None, settings=None):
        return self.ll.Context(SID, cwd=self.repo, root=self.root, home=self.home,
                               settings=settings or self.settings, now=self.now if now is None else now,
                               session_dir=self.subagents, transcript=self.transcript, at_stop=at_stop,
                               background_tasks=background_tasks, last_message=last_message)

    def verdict(self, name, **kw):
        ctx = self.ctx(**kw)
        return self.ll.judge_row(ctx, ctx.rows[name])[0]

    def reason(self, name, **kw):
        ctx = self.ctx(**kw)
        return self.ll.judge_row(ctx, ctx.rows[name])[1]


def lane(evidence, needs=None):
    b = {"kind": "lane", "evidence": evidence}
    if needs is not None:
        b["needs"] = needs
    return b


class LaneEvidenceTests(Case):  # AC1
    def test_running_lane_holds_and_returned_or_stale_does_not(self):
        self.lane("a1111111111111111", name="wu-a")
        self.add("row", lane("wu-a"))
        self.assertEqual("ok", self.verdict("row"))
        self.lane("a1111111111111111", name="wu-a", finished=True)
        self.assertEqual("invalid", self.verdict("row"))
        self.assertIn("returned", self.reason("row"))
        self.lane("a1111111111111111", name="wu-a", age=31 * 60)
        self.assertEqual("invalid", self.verdict("row"))
        self.assertIn("stale", self.reason("row"))

    def test_lookup_order_name_then_id_prefix_then_description_then_id(self):
        self.lane("a2222222222222222", name="exact", description="other")
        self.lane("aprefix-x-0123456789abcdef", description="d2")
        self.lane("a3333333333333333", description="by description")
        for target in ("exact", "prefix-x", "by description", "a3333333333333333"):
            with self.subTest(target):
                self.add(target + "-row", lane(target))
                self.assertEqual("ok", self.verdict(target + "-row"))
        self.lane("a2222222222222222", name="exact", description="other", finished=True)
        self.lane("a4444444444444444", description="exact")  # a running lane whose description matches
        self.add("order", lane("exact"))
        self.assertEqual("invalid", self.verdict("order"), "the name match wins over the description match")

    def test_missing_target_and_self_are_invalid(self):
        self.add("row", lane("nobody"))
        self.assertEqual("invalid", self.verdict("row"))
        self.assertIn("no lane or waiting row", self.reason("row"))
        self.add("me", lane("me"))
        self.assertEqual("invalid", self.verdict("me"))
        self.assertIn("itself", self.reason("me"))

    def test_chain_through_a_waiting_row(self):
        self.lane("a5555555555555555", name="runner")
        self.add("first", lane("runner"))
        self.add("second", lane("first"))
        self.assertEqual("ok", self.verdict("second"))
        self.lane("a5555555555555555", name="runner", finished=True)
        self.assertEqual("invalid", self.verdict("second"), "the chain ends in a returned lane")

    def test_cycle_and_depth_over_ten_are_invalid(self):
        self.add("x", lane("y"))
        self.add("y", lane("x"))
        self.assertEqual("invalid", self.verdict("x"))
        self.assertIn("cycle", self.reason("x"))
        self.lane("a6666666666666666", name="end")
        self.add("r0", lane("end"))
        for i in range(1, 12):
            self.add(f"r{i}", lane(f"r{i - 1}"))
        self.assertEqual("ok", self.verdict("r10"))
        self.assertEqual("invalid", self.verdict("r11"))
        self.assertIn("deeper than 10", self.reason("r11"))

    def test_other_sessions_rows_are_not_targets(self):  # AC20
        self.lane("a7777777777777777", name="runner")
        self.add("theirs", lane("runner"), session=OTHER)
        self.add("mine", lane("theirs"))
        self.assertEqual("invalid", self.verdict("mine"))
        self.assertNotIn("theirs", self.ctx().rows)


class NeedsTests(Case):  # AC2
    def test_needs_path_must_be_in_the_first_prompt(self):
        self.lane("a1111111111111111", name="maker", prompt="Write docs/plan.md from the notes")
        self.add("ok-row", lane("maker", needs="docs/plan.md"))
        self.add("bad-row", lane("maker", needs="docs/other.md"))
        self.assertEqual("ok", self.verdict("ok-row"))
        self.assertEqual("invalid", self.verdict("bad-row"))
        self.assertIn("--needs", self.reason("bad-row"))

    def test_needs_through_a_waiting_row_is_invalid(self):
        self.lane("a1111111111111111", name="maker", prompt="docs/plan.md")
        self.add("w", lane("maker"))
        self.add("row", lane("w", needs="docs/plan.md"))
        self.assertEqual("invalid", self.verdict("row"))


class FilesTests(Case):  # AC3
    def files(self, *names):
        return [self.repo / n for n in names]

    def test_prompt_paths_and_written_paths_meet_the_row_files(self):
        self.lane("a1111111111111111", name="holder", prompt=f"Change {self.repo}/scripts/a.py please",
                  records=[self.write_call(self.repo / "docs" / "b.md", self.now - 30)])
        self.add("by-prompt", {"kind": "files", "evidence": "holder"}, files=self.files("scripts/a.py"))
        self.add("by-write", {"kind": "files", "evidence": "holder"}, files=self.files("docs/b.md"))
        self.add("none", {"kind": "files", "evidence": "holder"}, files=self.files("c.py"))
        self.add("folder", {"kind": "files", "evidence": "holder"}, files=self.files("scripts"))
        self.assertEqual("ok", self.verdict("by-prompt"))
        self.assertEqual("ok", self.verdict("by-write"))
        self.assertEqual("invalid", self.verdict("none"))
        self.assertEqual("ok", self.verdict("folder"), "a folder covers the files under it")

    def test_shared_files_are_left_out(self):
        self.lane("a1111111111111111", name="holder", prompt=f"Append to {self.repo}/docs/log.md")
        self.add("row", {"kind": "files", "evidence": "holder"}, files=self.files("docs/log.md"))
        self.assertEqual("ok", self.verdict("row"))
        shared = dict(self.settings, **{"shared-files": ["docs/log.md"]})
        self.assertEqual("invalid", self.verdict("row", settings=shared))

    def test_the_toplevel_is_no_path(self):
        self.lane("a1111111111111111", name="holder", prompt=f"Work in {self.repo} on anything")
        self.add("row", {"kind": "files", "evidence": "holder"}, files=self.files("scripts/a.py"))
        self.assertEqual("invalid", self.verdict("row"))

    def test_holder_must_be_running(self):
        self.lane("a1111111111111111", name="holder", prompt=f"{self.repo}/scripts/a.py", finished=True)
        self.add("row", {"kind": "files", "evidence": "holder"}, files=self.files("scripts/a.py"))
        self.assertEqual("invalid", self.verdict("row"))


class UserTests(Case):  # AC4
    def test_short_question_is_invalid(self):
        self.add("row", {"kind": "user", "evidence": "「1. ok?」"})
        self.assertEqual("invalid", self.verdict("row"))

    def test_holds_at_a_stop_only_when_asked_this_turn(self):
        self.main_records(self.user_input(self.now - 100))
        self.add("row", {"kind": "user", "evidence": QUESTION}, ago=50)
        self.assertEqual("ok", self.verdict("row"), "the CLI checks length and later input only")
        self.assertEqual("invalid", self.verdict("row", at_stop=True))
        self.assertIn("not in this turn", self.reason("row", at_stop=True))
        self.assertIn(f"ask it again word for word: 「{QUESTION}」", self.reason("row", at_stop=True))  # dogfood M6
        msg = f"1. **{QUESTION}**\n   recommended: wait"
        self.assertEqual("ok", self.verdict("row", at_stop=True, last_message=msg),
                         "numbering, bold and line breaks are normalized away")
        self.add("numbered", {"kind": "user", "evidence": f"「3. {QUESTION}」"}, ago=50)
        self.assertEqual("ok", self.verdict("numbered", at_stop=True, last_message=msg),
                         "the evidence's own list number is dropped too")
        self.main_records(self.assistant(self.now - 40, text=f"「{QUESTION}」"))
        self.assertEqual("ok", self.verdict("row", at_stop=True))

    def test_text_before_this_turn_does_not_count(self):
        self.main_records(self.assistant(self.now - 200, text=QUESTION), self.user_input(self.now - 100))
        self.add("row", {"kind": "user", "evidence": QUESTION}, ago=50)
        self.assertEqual("ok", self.verdict("row"))
        self.assertEqual("invalid", self.verdict("row", at_stop=True))
        self.assertIn("not in this turn", self.reason("row", at_stop=True))

    def test_ask_user_question_input_counts(self):
        self.main_records(self.user_input(self.now - 100), self.assistant(self.now - 40, ask=QUESTION))
        self.add("row", {"kind": "user", "evidence": QUESTION}, ago=50)
        self.assertEqual("ok", self.verdict("row", at_stop=True))

    def test_a_question_in_a_quoted_table_does_not_hold(self):  # G-1 review L (C9)
        self.main_records(self.user_input(self.now - 100))
        self.add("row", {"kind": "user", "evidence": QUESTION}, ago=50)
        quoted = f"> | # | lane | evidence |\n> |---|---|---|\n> | 1 | row | {QUESTION} |\n"
        self.assertEqual("invalid", self.verdict("row", at_stop=True, last_message="Report.\n\n" + quoted))

    def test_a_question_only_in_the_ledger_table_does_not_hold(self):  # dogfood 2 M-B
        self.main_records(self.user_input(self.now - 100))
        self.add("row", {"kind": "user", "evidence": QUESTION}, ago=50)
        table = f"| # | lane | state | blocker | evidence |\n|---|---|---|---|---|\n| 1 | row | waiting | user | {QUESTION} |\n"
        for name, last, expected in (("a", "Report.\n\n" + table, "invalid"),
                                     ("b", "Report.\n\n```\n" + table + "```\n", "invalid"),
                                     ("c1", table + "\n" + QUESTION + "\n", "ok"),
                                     ("c2", table + "\n> " + QUESTION + "\n", "ok")):
            with self.subTest(name):
                self.assertEqual(expected, self.verdict("row", at_stop=True, last_message=last))
                if expected == "invalid":
                    self.assertIn("outside a table", self.reason("row", at_stop=True, last_message=last))

    def test_a_user_input_after_the_row_ends_it(self):
        self.add("row", {"kind": "user", "evidence": QUESTION}, ago=50)
        tool_result = {"type": "user", "timestamp": iso(self.now - 30), "message": {"content": [
            {"type": "tool_result", "content": "x"}]}}
        note = {"type": "user", "timestamp": iso(self.now - 25), "origin": {"kind": "task-notification"},
                "message": {"content": "<task-notification>x</task-notification>"}}
        meta = {"type": "user", "isMeta": True, "timestamp": iso(self.now - 20), "message": {"content": "skill"}}
        peer = {"type": "user", "timestamp": iso(self.now - 15), "origin": {"kind": "peer"},
                "message": {"content": "Another session sent a message"}}
        self.main_records(tool_result, note, meta, peer)
        self.assertEqual("ok", self.verdict("row"), "tool results, notifications and meta records are not input")
        self.main_records(self.user_input(self.now - 10))
        self.assertEqual("invalid", self.verdict("row"))
        self.assertIn("defer", self.reason("row"))

    def answer(self, ts, question=QUESTION, value="Wait for it"):
        return {"type": "user", "timestamp": iso(ts), "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "toolu_q", "content": "User has answered."}]},
            "toolUseResult": {"questions": [{"question": question}], "answers": {question: value}}}

    @staticmethod
    def queued(ts, prompt, kind):
        return {"type": "attachment", "timestamp": iso(ts), "attachment": {
            "type": "queued_command", "prompt": prompt, "commandMode": "prompt", "origin": {"kind": kind},
            "timestamp": iso(ts)}}

    def test_an_answer_in_a_question_dialog_ends_it(self):  # cross review round 2 ③-4
        self.main_records(self.user_input(self.now - 100), self.assistant(self.now - 60, ask=QUESTION))
        self.add("row", {"kind": "user", "evidence": QUESTION}, ago=50)
        self.assertEqual("ok", self.verdict("row", at_stop=True))
        self.main_records(self.answer(self.now - 30))
        self.assertEqual("invalid", self.verdict("row", at_stop=True))
        self.assertIn("answered", self.reason("row", at_stop=True))

    def test_a_queued_message_of_the_user_ends_it_and_a_queued_notification_does_not(self):  # cross review round 2 ③-4
        self.add("row", {"kind": "user", "evidence": QUESTION}, ago=50)
        self.main_records(self.queued(self.now - 30, "<task-notification>x</task-notification>", "task-notification"))
        self.assertEqual("ok", self.verdict("row"))
        self.main_records(self.queued(self.now - 20, "use plan B", "human"))
        self.assertEqual("invalid", self.verdict("row"))

    def test_a_queued_task_notification_starts_a_turn(self):  # cross review round 2 ③-6
        self.main_records(self.user_input(self.now - 100), self.assistant(self.now - 90, text="working"))
        before = self.ll.turn_facts(self.transcript, None)["key"]
        self.main_records(self.queued(self.now - 50, "<task-notification>done</task-notification>",
                                      "task-notification"))
        after = self.ll.turn_facts(self.transcript, None)
        self.assertNotEqual(before, after["key"])
        self.assertEqual([], after["texts"])
        self.main_records(self.answer(self.now - 40))  # an answer does not start a turn
        self.assertEqual(after["key"], self.ll.turn_facts(self.transcript, None)["key"])


class BusyTests(Case):  # AC5
    def test_log_must_have_changed_within_busy_minutes(self):
        log = self.tmp / "runner.log"
        log.write_text("x", encoding="utf-8")
        self.add("row", {"kind": "busy", "evidence": str(log)})
        self.assertEqual("ok", self.verdict("row"))
        os.utime(log, (self.now - 11 * 60, self.now - 11 * 60))
        self.assertEqual("invalid", self.verdict("row"))
        self.add("gone", {"kind": "busy", "evidence": str(self.tmp / "missing.log")})
        self.assertEqual("invalid", self.verdict("gone"))
        self.add("folder", {"kind": "busy", "evidence": str(self.tmp)})
        self.assertEqual("invalid", self.verdict("folder"))


class DeclaredTests(Case):  # AC6
    REASON = "waiting for the reply from the outside reviewer"

    def test_holds_for_declared_minutes_after_the_last_add_or_defer(self):
        self.add("row", {"kind": "declared", "evidence": self.REASON}, ago=59 * 60)
        self.assertEqual("ok", self.verdict("row"))
        self.assertEqual("invalid", self.verdict("row", now=self.now + 120))
        self.add("row", {"kind": "declared", "evidence": self.REASON}, op="defer")
        self.assertEqual("ok", self.verdict("row", now=self.now + 120))
        self.add("short", {"kind": "declared", "evidence": "outside wait"})
        self.assertEqual("invalid", self.verdict("short"))

    def test_renewals_are_capped_per_session_and_name_across_a_drop(self):
        ctx = self.ctx()
        b = {"kind": "declared", "evidence": self.REASON}
        self.assertEqual("ok", self.ll.judge_new(ctx, "row", [b])[0])
        self.add("row", b)
        self.add("row", b, op="defer")
        self.event("drop", "row", note="not needed")
        self.add("row", b)  # 3 declared events = 1 + 2 renewals
        ctx = self.ctx()
        status, why = self.ll.judge_new(ctx, "row", [b])
        self.assertEqual("invalid", status)
        self.assertIn("renew", why)
        self.assertEqual("ok", self.ll.judge_new(ctx, "row", [{"kind": "user", "evidence": QUESTION}])[0])
        self.assertEqual("ok", self.ll.judge_new(ctx, "fresh", [b])[0], "another name has its own count")


class DeclaredCapAtJudgmentTests(Case):  # H2: the renewal cap holds at every judgment, whatever was paired with it
    def test_a_declared_past_the_cap_holds_only_while_its_partner_does(self):
        reason = {"kind": "declared", "evidence": DeclaredTests.REASON}
        log = self.tmp / "runner.log"
        log.write_text("x", encoding="utf-8")
        self.add("row", reason, ago=30)
        self.add("row", reason, op="defer", ago=20)
        self.add("row", reason, op="defer", ago=10)  # 1 + 2 renewals
        self.assertEqual("ok", self.verdict("row"))
        self.add("row", reason, {"kind": "busy", "evidence": str(log)}, op="defer")  # the 4th declared rides on busy
        self.assertEqual("ok", self.verdict("row"))
        os.utime(log, (self.now - 3600, self.now - 3600))
        self.assertEqual("invalid", self.verdict("row"))
        self.assertIn("declared: renewal 3 is past declared-renewals 2", self.reason("row"))

    def test_a_drop_and_add_keep_the_count_at_judgment(self):
        reason = {"kind": "declared", "evidence": DeclaredTests.REASON}
        for i, op in enumerate(("add", "defer", "defer")):
            self.add("row", reason, op=op, ago=40 - i)
        self.event("drop", "row", note="x", ago=20)
        self.add("row", reason)
        self.assertEqual("invalid", self.verdict("row"))


class NoneTests(Case):  # AC7
    def test_none_and_no_blocker_never_hold(self):
        self.add("none", {"kind": "none", "evidence": ""})
        self.add("empty")
        self.assertEqual("invalid", self.verdict("none"))
        self.assertIn("never a blocker", self.reason("none"))
        self.assertEqual("invalid", self.verdict("empty"))

    def test_one_holding_blocker_is_enough(self):
        self.lane("a1111111111111111", name="runner")
        self.add("row", {"kind": "none", "evidence": ""}, lane("runner"))
        self.assertEqual("ok", self.verdict("row"))


class LaneStateTests(Case):  # AC9, AC10
    def state(self, agent_id, **kw):
        ctx = self.ctx(**kw)
        return next(l for l in ctx.lanes if l["agent_id"] == agent_id)["state"]

    def test_finished_key(self):
        self.lane("a1111111111111111", finished=True)
        self.lane("a2222222222222222")
        self.lane("a3333333333333333", finished=False)
        self.assertEqual(("returned", "running", "running"), tuple(self.state(a) for a in (
            "a1111111111111111", "a2222222222222222", "a3333333333333333")))

    def test_teammate_end_turn_after_the_last_prompt(self):
        self.lane("amate-0123456789abcdef", name="mate", teammate=True,
                  records=[self.end_turn(self.now - 50)])
        self.assertEqual("returned", self.state("amate-0123456789abcdef"))
        self.lane("amate-0123456789abcdef", name="mate", teammate=True,
                  records=[self.end_turn(self.now - 50), self.wake(self.now - 40)])
        self.assertEqual("running", self.state("amate-0123456789abcdef"), "woken again")
        self.lane("amate-0123456789abcdef", name="mate", teammate=True,
                  records=[self.end_turn(self.now - 50), self.wake(self.now - 40), self.end_turn(self.now - 30)])
        self.assertEqual("returned", self.state("amate-0123456789abcdef"))

    def test_nested_lanes_are_left_out(self):
        self.lane("a1111111111111111", parent="a2222222222222222")
        self.assertEqual([], self.ctx().lanes)

    def test_background_tasks_decide_running_at_a_stop(self):
        self.lane("a1111111111111111")
        running = [{"id": "a1111111111111111", "type": "subagent", "status": "running"}]
        self.assertEqual("running", self.state("a1111111111111111", at_stop=True, background_tasks=running))
        self.assertEqual("stale", self.state("a1111111111111111", at_stop=True, background_tasks=[]))
        self.assertEqual("running", self.state("a1111111111111111"), "the CLI has no background_tasks")

    def test_missing_background_tasks_falls_back_with_a_notice(self):
        self.lane("a1111111111111111")
        ctx = self.ctx(at_stop=True, background_tasks=None)
        self.assertEqual("running", ctx.lanes[0]["state"])
        self.assertTrue(any("background_tasks" in n for n in ctx.notices), ctx.notices)

    def test_teammates_and_foreground_lanes_go_stale_by_transcript_age(self):
        self.lane("amate-0123456789abcdef", name="mate", teammate=True, age=31 * 60)
        self.lane("a1111111111111111", shape="foreground", age=31 * 60)
        self.lane("a2222222222222222", shape="foreground", age=29 * 60)
        for aid, want in (("amate-0123456789abcdef", "stale"), ("a1111111111111111", "stale"),
                          ("a2222222222222222", "running")):
            self.assertEqual(want, self.state(aid, at_stop=True, background_tasks=[]), aid)


class UnjudgedTests(Case):  # AC11
    def test_marker_without_meta_after_two_minutes_is_unjudged_and_does_not_block(self):
        self.ll.record_start(self.root, SID, "a1111111111111111", now=self.now - 150)
        self.add("row", lane("a1111111111111111"))
        self.add("made-up", lane("totally-made-up-lane"))  # M1: a name found nowhere is invalid, not unjudged
        ctx = self.ctx(at_stop=True, background_tasks=[])
        self.assertEqual("unjudged", self.ll.judge_row(ctx, ctx.rows["row"])[0])
        self.assertEqual("invalid", self.ll.judge_row(ctx, ctx.rows["made-up"])[0])
        self.assertTrue(any("lane check could not judge" in n and "a1111111111111111" in n for n in ctx.notices),
                        ctx.notices)

    def test_a_name_found_nowhere_waits_out_the_grace_of_a_starting_lane(self):  # N1
        self.add("row", lane("just-dispatched"))
        self.assertEqual("invalid", self.verdict("row", at_stop=True, background_tasks=[]), "no marker: blocked")
        self.ll.record_start(self.root, SID, "a1111111111111111", now=self.now - 60)
        ctx = self.ctx(at_stop=True, background_tasks=[])
        status, why, _ = self.ll.judge_row(ctx, ctx.rows["row"])
        self.assertEqual("unjudged", status, "inside the 2-minute grace: not blocked")
        self.assertIn("a1111111111111111", why)
        self.assertIn("unjudged", self.ll.render_table(ctx))  # the table says so instead of blocking
        self.ll.record_start(self.root, SID, "a1111111111111111", now=self.now - 60)
        self.assertEqual("invalid", self.verdict("row", now=self.now + 90, at_stop=True, background_tasks=[]),
                         "after the grace: blocked")

    def test_marker_inside_the_grace_has_no_notice(self):
        self.ll.record_start(self.root, SID, "a1111111111111111", now=self.now - 60)
        ctx = self.ctx(at_stop=True, background_tasks=[])
        self.assertEqual([], [n for n in ctx.notices if "could not judge" in n])

    def test_meta_without_agent_type_is_unjudged(self):
        self.lane("a1111111111111111", name="odd", meta_extra={"agentType": None})
        self.add("row", lane("odd"))
        ctx = self.ctx()
        self.assertEqual("unjudged", self.ll.judge_row(ctx, ctx.rows["row"])[0])
        self.assertTrue(any("agentType" in n for n in ctx.notices), ctx.notices)

    def test_a_marker_with_its_meta_is_judged(self):
        self.ll.record_start(self.root, SID, "a1111111111111111", now=self.now - 300)
        self.lane("a1111111111111111", name="w")
        self.assertEqual([], [n for n in self.ctx().notices if "could not judge" in n])


class ReturnTests(Case):  # AC12
    def unhandled(self, **kw):
        return [l["agent_id"] for l in self.ll.unhandled(self.ctx(**kw))]

    def test_background_return_after_the_last_done(self):
        self.lane("a1111111111111111", name="bg", finished=True, age=30)
        self.assertEqual(["a1111111111111111"], self.unhandled())
        self.event("done", "bg", agent_id="a1111111111111111", ago=10)
        self.assertEqual([], self.unhandled())
        self.lane("a1111111111111111", name="bg", finished=True, age=0)  # woken and returned again
        self.assertEqual(["a1111111111111111"], self.unhandled())

    def test_foreground_and_running_lanes_are_not_counted(self):
        self.lane("a1111111111111111", finished=True, shape="foreground")
        self.lane("a2222222222222222")
        self.assertEqual([], self.unhandled())

    def test_teammate_return_time_is_its_end_turn(self):
        self.lane("amate-0123456789abcdef", name="mate", teammate=True, records=[self.end_turn(self.now - 50)])
        self.event("done", "mate", agent_id="amate-0123456789abcdef", ago=40)
        self.assertEqual([], self.unhandled())
        self.lane("amate-0123456789abcdef", name="mate", teammate=True,
                  records=[self.end_turn(self.now - 50), self.wake(self.now - 30), self.end_turn(self.now - 20)])
        self.assertEqual(["amate-0123456789abcdef"], self.unhandled())

    def test_baseline_handles_every_return_before_it(self):
        self.lane("a1111111111111111", finished=True, age=30)
        self.lane("a2222222222222222", finished=True, age=30)
        self.event("baseline", ago=10)
        self.assertEqual([], self.unhandled())

    def test_another_sessions_done_does_not_count(self):
        self.lane("a1111111111111111", finished=True, age=30)
        self.event("done", "x", agent_id="a1111111111111111", session=OTHER, ago=10)
        self.assertEqual(["a1111111111111111"], self.unhandled())


class ReturnSignalTests(Case):  # parity M4: the transcript decides when meta keys are missing
    def test_no_finished_key_and_an_end_turn_after_the_prompt_is_a_return(self):
        self.lane("a1111111111111111", name="w", records=[self.end_turn(self.now - 20)])
        ctx = self.ctx()
        self.assertEqual("returned", ctx.lanes[0]["state"])
        self.assertEqual(["a1111111111111111"], [l["agent_id"] for l in self.ll.unhandled(ctx)])
        self.lane("a1111111111111111", name="w", records=[self.end_turn(self.now - 20), self.wake(self.now - 10)])
        self.assertEqual("running", self.ctx().lanes[0]["state"], "woken again")

    def test_no_request_shape_counts_as_background(self):
        self.lane("a1111111111111111", finished=True, age=30, meta_extra={"requestShape": None})
        self.assertEqual(1, len(self.ll.unhandled(self.ctx())))


class OtherSessionLaneTests(Case):  # parity M5 / LR7: a lane this session's ledger names, kept in another session folder
    def other_lane(self, agent_id, **kw):
        folder = self.project / OTHER / "subagents"
        folder.mkdir(parents=True, exist_ok=True)
        saved, self.subagents = self.subagents, folder
        try:
            return self.lane(agent_id, **kw)
        finally:
            self.subagents = saved

    def test_a_named_lane_in_another_session_folder_is_read(self):
        self.other_lane("a1111111111111111", name="carried", finished=True, age=60)
        self.assertEqual([], self.ctx().lanes, "not named by this session: not read")
        self.event("done", "carried", agent_id="a1111111111111111", ago=120)
        self.assertEqual(["a1111111111111111"], [l["agent_id"] for l in self.ll.unhandled(self.ctx())],
                         "returned again after this session's done")

    def test_a_running_lane_named_by_agent_id_is_evidence(self):
        self.other_lane("a2222222222222222", name="carried")
        self.add("row", lane("a2222222222222222"))
        self.assertEqual("ok", self.verdict("row"))


class PendingTests(Case):  # dogfood M1: a lane that returned mid-way and will be woken again
    def test_pending_holds_until_the_lane_returns_again(self):
        self.lane("a1111111111111111", name="lane-a", finished=True, age=30)
        self.add("merge-a", lane("lane-a"), ago=40)
        self.assertEqual("invalid", self.verdict("merge-a"))
        self.event("pending", "lane-a", agent_id="a1111111111111111", note="waits for its own sleep", ago=10,
                   returned_at=self.now - 30)
        ctx = self.ctx()
        self.assertEqual("ok", self.verdict("merge-a"))
        self.assertEqual([], self.ll.unhandled(ctx))
        self.assertEqual("pending", next(l for l in ctx.lanes if l["agent_id"] == "a1111111111111111")["state"])
        self.lane("a1111111111111111", name="lane-a", finished=True, age=0)  # woken and returned again
        self.assertEqual("invalid", self.verdict("merge-a"))
        self.assertEqual(["a1111111111111111"], [l["agent_id"] for l in self.ll.unhandled(self.ctx())])


class BindingTests(Case):  # R4: a waiting row becomes the lane dispatched for it
    def test_row_binds_to_a_lane_started_after_it(self):
        self.add("wu", {"kind": "declared", "evidence": DeclaredTests.REASON}, ago=100)
        self.lane("a1111111111111111", name="wu", started=self.now - 300, finished=True)  # an older lane
        ctx = self.ctx()
        self.assertIn("wu", ctx.waiting)
        self.lane("a2222222222222222", name="wu", started=self.now - 50)
        ctx = self.ctx()
        self.assertNotIn("wu", ctx.waiting)
        self.assertEqual("a2222222222222222", ctx.bound["wu"]["agent_id"])


class AppendTests(Case):  # M6
    def test_an_event_after_a_cut_line_is_kept(self):
        self.add("A", {"kind": "declared", "evidence": DeclaredTests.REASON})
        with self.ledger().open("ab") as fh:
            fh.write(b'{"op":"add","name":"B","sess')
        self.add("C", {"kind": "declared", "evidence": DeclaredTests.REASON})
        self.assertEqual({"A", "C"}, set(self.ctx().rows))


class HashTests(Case):
    def test_hash_follows_this_sessions_events_only(self):
        empty = self.ll.ledger_hash(self.ll.read_events(self.ledger()), SID)
        self.assertRegex(empty, r"^[0-9a-f]{12}$")
        self.add("theirs", lane("x"), session=OTHER)
        self.assertEqual(empty, self.ll.ledger_hash(self.ll.read_events(self.ledger()), SID))
        self.add("mine", lane("x"))
        self.assertNotEqual(empty, self.ll.ledger_hash(self.ll.read_events(self.ledger()), SID))

    def test_ledger_file_is_keyed_by_the_main_worktree(self):
        subprocess.run(["git", *GIT_ID, "-C", str(self.repo), "commit", "-q", "--allow-empty", "-m", "i"],
                       check=True, capture_output=True)
        linked = self.tmp / "linked"
        subprocess.run(["git", *GIT_ID, "-C", str(self.repo), "worktree", "add", "-q", str(linked)], check=True,
                       capture_output=True)
        self.assertEqual(self.ll.ledger_file(self.root, self.ll.project_key(self.repo)),
                         self.ll.ledger_file(self.root, self.ll.project_key(linked)))
        self.assertEqual(self.root / "lanes", self.ledger().parent)


class FooterTests(Case):  # AC15 (the check the stop hook calls), H3 (rows, wider forms, hand-footer)
    TABLE = ("| # | lane | state |\n|---|---|---|\n| 1 | wu-1 | running |\n| 2 | wu-2 | waiting |\n"
             "other sessions: 1 open rows\n")

    def test_footer_line_needs_the_current_hash(self):
        temps = self.settings["footers"]
        self.assertIsNone(self.ll.footer_problem("no table here", "abcdef012345", temps))
        bare = "| 1 | a |\nremaining 5 min · done by 10:20"
        self.assertIn("lanes table", self.ll.footer_problem(bare, "abcdef012345", temps))
        good = "remaining 5 min · done by 10:20 · rows 0 · ledger abcdef012345"
        self.assertIsNone(self.ll.footer_problem(good, "abcdef012345", temps))
        self.assertIn("not the current", self.ll.footer_problem(good, "000000000000", temps))
        fenced = "```\nremaining 5 min · done by 10:20\n```"
        self.assertIsNone(self.ll.footer_problem(fenced, "abcdef012345", temps))

    def test_the_row_count_must_match_the_table_above(self):  # H3 1: a hand-added row is caught
        temps = self.settings["footers"]
        foot = "remaining 5 min · done by 10:20 · rows 2 · ledger abcdef012345"
        self.assertIsNone(self.ll.footer_problem(self.TABLE + foot, "abcdef012345", temps))
        added = self.TABLE.replace("| 2 | wu-2 | waiting |\n", "| 2 | wu-2 | waiting |\n| 3 | merge | waiting |\n")
        self.assertIn("3 rows", self.ll.footer_problem(added + foot, "abcdef012345", temps))
        self.assertIn("rows", self.ll.footer_problem(self.TABLE + foot.replace(" · rows 2", ""), "abcdef012345", temps))

    def test_slightly_changed_end_lines_are_end_lines(self):  # H3 2
        temps = self.settings["footers"]
        for line in ("remaining 30 min - done by 18:30", "Remaining 30 min · done by 18:30",
                     "remaining 30 mins · done by 18:30", "remaining ~30 min · done by 18:30",
                     "**remaining 30 minutes, done by 18:30**"):
            with self.subTest(line):
                self.assertIsNotNone(self.ll.footer_problem(self.TABLE + line, "abcdef012345", temps))
        self.assertIsNone(self.ll.footer_problem(self.TABLE + "the remaining work is done by the end", "abcdef012345",
                                                 temps))

    def test_user_footer_template_is_looked_for(self):
        temps = self.settings["footers"] + ["남은 시간 {N}분 · 예상 완료 {HH:MM}"]
        self.assertIsNotNone(self.ll.footer_problem("**남은 시간 30분 · 예상 완료 14:05**", "abcdef012345", temps))
        self.assertIsNotNone(self.ll.footer_problem(self.TABLE + "남은 시간 약 30분 - 예상 완료 14:05", "abcdef012345",
                                                    temps))

    def test_a_loose_end_line_needs_a_table_above(self):  # final review M1
        temps = self.settings["footers"]
        for prose in ("Done. Remaining time 20 min, done by 15:10 for the docs pass.",
                      "remaining work: 5 mins, done by 9:30 tomorrow."):
            with self.subTest(prose):
                self.assertIsNone(self.ll.footer_problem(prose, "abcdef012345", temps))
                self.assertIsNotNone(self.ll.footer_problem(self.TABLE + prose, "abcdef012345", temps))
        self.assertIsNotNone(self.ll.footer_problem("remaining 5 min · done by 10:20", "abcdef012345", temps),
                             "the exact form counts without a table")

    def test_hand_footer_phrases_mark_end_lines(self):  # H3 2: `hand-footer`
        line = "남은 시간: 대략 반 시간"
        self.assertIsNone(self.ll.footer_problem(line, "abcdef012345", self.settings["footers"]))
        self.assertIsNotNone(self.ll.footer_problem(line, "abcdef012345", self.settings["footers"], ["남은 시간"]))

    def test_the_engine_damage_notice_between_table_and_end_line_is_part_of_the_output(self):  # cross review round 2 ③-7
        temps = self.settings["footers"]
        foot = "remaining 5 min · done by 10:20 · rows 2 · ledger abcdef012345"
        notice = "lane check: 1 damaged ledger line(s) in /x/ledger.jsonl skipped (line 3)\n"
        self.assertIsNone(self.ll.footer_problem(self.TABLE + notice + foot, "abcdef012345", temps))

    def test_a_loose_end_line_template_with_many_words_is_judged_quickly(self):  # cross review round 2 (first ③-14)
        code = ("import importlib.util, sys\n"
                f"s = importlib.util.spec_from_file_location('ll', {str(ROOT / 'scripts' / 'lane_ledger.py')!r})\n"
                "m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
                "foot = '{N} ' + 'a ' * 10 + '{HH:MM}'\n"
                "for text in ('| a |\\n1' + 'a' * 39, '| a |\\n1 ' + 'a ' * 30, '| a |\\n' + 'aa ' * 40 + '5'):\n"
                "    m.end_lines(text, [foot])\n"
                "print(m.end_lines('| a |\\n3 a a a a a a a a a a 10:20', [foot])[1])\n")
        proc = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=20)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("[1]", proc.stdout.strip())

    def test_an_empty_ledger_hash_differs_per_session(self):  # H3 1
        empty = self.ll.read_events(self.ledger())
        self.assertNotEqual(self.ll.ledger_hash(empty, SID), self.ll.ledger_hash(empty, OTHER))


class BusyPathTests(Case):  # H3 3
    def test_files_under_the_claude_folder_are_no_runner_log(self):
        for path in (self.transcript, self.root / "x.log"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x", encoding="utf-8")
            with self.subTest(path.name):
                self.add(path.name, {"kind": "busy", "evidence": str(path)})
                self.assertEqual("invalid", self.verdict(path.name))
                self.assertIn("~/.claude", self.reason(path.name))


    def test_the_claude_folder_in_another_case_is_still_the_claude_folder(self):  # cross review round 2 ③-5
        log = self.home / ".claude" / "runner.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("x", encoding="utf-8")
        other = self.home / ".CLAUDE" / "runner.log"
        if not other.exists() or not os.path.samefile(log, other):
            self.skipTest("this file system tells case apart")
        self.add("row", {"kind": "busy", "evidence": str(other)})
        self.assertEqual("invalid", self.verdict("row"))
        self.assertIn("~/.claude", self.reason("row"))


class StopVerdictTests(Case):  # the lane part the stop hook (WU-4) wires in: AC13, AC14, AC19, AC20
    def stop(self, last="", background_tasks=(), since=None, **data):
        payload = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.repo),
                   "last_assistant_message": last, "background_tasks": list(background_tasks)}
        payload.update(data)
        return self.ll.stop_verdict(payload, root=self.root, home=self.home, settings=self.settings, now=self.now,
                                    since=since)

    def test_inactive_without_any_signal_and_no_file_is_made(self):
        out = self.stop()
        self.assertFalse(out["active"])
        self.assertFalse((self.root / "lanes").exists())

    HAND = ("| # | lane | state | blocker | evidence |\n|---|---|---|---|---|\n| 1 | docs | waiting | later | user said |\n"
            "| 2 | bench | waiting | later | - |\n")

    def test_a_hand_written_table_without_subagents_is_blocked(self):  # dogfood H1
        out = self.stop(last="Report.\n\n" + self.HAND + "\nThat is all.")
        self.assertTrue(out["active"])
        self.assertEqual(1, len(out["block"]), out)
        self.assertIn("table", out["reason"])
        self.assertIn("lane_ledger.py table", out["reason"])

    def test_a_hand_table_with_label_names_is_found(self):  # dogfood H1, user labels
        self.settings = dict(self.settings, labels={"state": "상태", "blocker": "차단 사유"})
        hand = "| 번호 | 단계 | **상태** | 차단 사유 |\n|---|---|---|---|\n| 1 | 문서 | 대기 | 나중에 |\n"
        self.assertEqual(1, len(self.stop(last=hand)["block"]))

    def test_other_tables_and_fenced_tables_pass(self):  # dogfood H1: no false alarm on an ordinary table
        for last in ("| file | size |\n|---|---|\n| a.py | 3 |\n",
                     "| step | state | result |\n|---|---|---|\n| build | done | ok |\n",
                     "```\n" + self.HAND + "```\n"):
            with self.subTest(last[:20]):
                self.assertFalse(self.stop(last=last)["active"])

    def test_a_fence_of_another_length_does_not_hide_the_table_after_it(self):  # cross review round 2 ③-2
        for opening in ("````markdown\n```\n````\n", "~~~\n```\n~~~\n", "```\n~~~\n```\n"):
            with self.subTest(opening=opening):
                self.assertEqual(1, len(self.stop(last=opening + self.HAND)["block"]))
        self.assertFalse(self.stop(last="````\n```\n" + self.HAND + "````\n")["active"])

    def test_a_table_without_the_outer_pipes_is_a_table(self):  # cross review round 2 ③-3
        for hand in ("state | blocker\n--- | ---\nwaiting | none\n",
                     "# | lane | state | blocker |\n---|---|---|---|\n1 | docs | waiting | later |\n",
                     "| state | blocker\n| :-- | --:\n| waiting | none\n"):
            with self.subTest(hand=hand):
                out = self.stop(last="Report.\n\n" + hand)
                self.assertTrue(out["active"])
                self.assertEqual(1, len(out["block"]), out)
        self.assertFalse(self.stop(last="the state | blocker words in prose\nand more\n")["active"])

    def test_the_ledger_table_output_passes(self):  # dogfood H1
        self.event("baseline", ago=10)
        h = self.ll.ledger_hash(self.ll.read_events(self.ledger()), SID)
        table = "| # | lane | state | blocker |\n|---|---|---|---|\n"
        self.assertEqual([], self.stop(last=table + f"remaining 0 min · done by 09:00 · rows 0 · ledger {h}")["block"])

    def test_prose_with_end_line_words_does_not_turn_it_on(self):  # final review M1
        self.assertFalse(self.stop(last="Done. Remaining time 20 min, done by 15:10 for the docs pass.")["active"])

    def test_each_signal_turns_it_on(self):  # AC13
        self.assertTrue(self.stop(last="remaining 1 min · done by 10:00")["active"])
        self.ll.record_start(self.root, SID, "a1111111111111111", now=self.now)
        self.assertTrue(self.stop()["active"])

    def test_meta_or_a_ledger_event_turns_it_on(self):  # AC13
        self.lane("a1111111111111111", parent="a2222222222222222")
        self.assertFalse(self.stop()["active"], "a nested meta alone does not")
        self.lane("a3333333333333333", name="x")
        self.assertTrue(self.stop(background_tasks=[{"id": "a3333333333333333", "status": "running"}])["active"])

    def test_a_start_marker_line_that_does_not_parse_is_reported(self):  # cross review round 2 ③-8
        marker = self.ll.marker_file(self.root, SID)
        marker.parent.mkdir(parents=True, exist_ok=True)
        for text in ("{broken\n", '{"agent_id": 5, "ts": 1}\n', '["a1", 1]\n'):
            with self.subTest(text=text):
                marker.write_text(text, encoding="utf-8")
                errors = []
                self.assertEqual({}, self.ll.read_markers(self.root, SID, errors))
                self.assertTrue(errors and "line 1" in errors[0], errors)
                out = self.stop()
                self.assertTrue(out["active"])
                self.assertTrue(any("start markers unreadable" in n for n in out["notices"]), out["notices"])
        marker.write_text('{"agent_id": "a1", "ts": 1}\n\n', encoding="utf-8")
        errors = []
        self.assertEqual({"a1": 1.0}, self.ll.read_markers(self.root, SID, errors))
        self.assertEqual([], errors)

    def test_ledger_event_turns_it_on(self):  # AC13
        self.event("baseline")
        self.assertTrue(self.stop()["active"])

    def test_block_names_each_row_its_reason_and_the_ways_out(self):  # AC14
        self.add("one", {"kind": "none", "evidence": ""})
        self.add("two", lane("nobody"))
        out = self.stop()
        self.assertEqual(2, len(out["block"]), out)
        for text in ("2", "one", "two", "no lane or waiting row", "dispatch", "lane_ledger.py defer", "lane_ledger.py drop"):
            self.assertIn(text, out["reason"])

    def test_valid_rows_and_a_current_footer_pass(self):
        self.lane("a1111111111111111", name="runner")
        self.add("row", lane("runner"))
        running = [{"id": "a1111111111111111", "status": "running"}]
        h = self.ll.ledger_hash(self.ll.read_events(self.ledger()), SID)
        out = self.stop(last=f"remaining 3 min · done by 09:00 · rows 0 · ledger {h}", background_tasks=running)
        self.assertEqual(([], None), (out["block"], out["reason"]), out)
        out = self.stop(last="remaining 3 min · done by 09:00", background_tasks=running)
        self.assertEqual(1, len(out["block"]))

    def test_the_latest_table_end_line_of_the_turn_is_judged(self):  # AC15 over the turn text
        self.main_records(self.user_input(self.now - 100),
                          self.assistant(self.now - 50, text="| 1 |\nremaining 3 min · done by 09:00"))
        self.event("baseline", ago=200)
        out = self.stop(last="no table in the last message")
        self.assertEqual(1, len(out["block"]), out)
        self.assertEqual(["table end line"], out["unresolved"])
        h = self.ll.ledger_hash(self.ll.read_events(self.ledger()), SID)
        out = self.stop(last=f"remaining 3 min · done by 09:00 · rows 0 · ledger {h}")
        self.assertEqual([], out["block"], "a later pasted table replaces the hand-written one")
        self.assertIsNotNone(out["turn"])

    def test_unresolved_names(self):
        self.add("one", {"kind": "none", "evidence": ""})
        self.lane("a1111111111111111", name="bg", finished=True, age=30)
        self.assertEqual(["one", "bg"], self.stop()["unresolved"])

    def test_unhandled_return_blocks(self):  # AC12 at the stop
        self.lane("a1111111111111111", name="bg", finished=True, age=30)
        out = self.stop()
        self.assertEqual(1, len(out["block"]))
        self.assertIn("lane_ledger.py done a1111111111111111", out["reason"])

    def test_the_block_names_a_command_that_runs_as_written(self):  # H4, M2
        self.lane("a1111111111111111", description="Explore codebase", finished=True, age=30)
        self.lane("a2222222222222222", description="Explore codebase", finished=True, age=30)
        out = self.stop()
        prefix = f"{sys.executable} {SCRIPT}"
        for aid in ("a1111111111111111", "a2222222222222222"):
            self.assertIn(f"`{prefix} done {aid}`", out["reason"], "each return by its own agent id")
        self.assertIn(f"`{prefix} baseline`", out["reason"])
        cmd = re.search(r"`([^`]* done a1111111111111111)`", out["reason"]).group(1)
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), CLAUDE_CODE_SESSION_ID=SID)
        proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, env=env, cwd=str(self.repo), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(["a2222222222222222"], [l["agent_id"] for l in self.ll.unhandled(self.ctx())])

    def test_the_running_engine_is_named_even_with_an_entry_script_placed(self):  # final review M3
        entry = self.home / ".claude" / "scripts" / "devenv_engine.py"
        entry.parent.mkdir(parents=True)
        entry.write_text("", encoding="utf-8")  # an entry that may not find this engine (no install record here)
        self.lane("a1111111111111111", name="bg", finished=True, age=30)
        reason = self.stop()["reason"]
        self.assertIn(f"`{sys.executable} {SCRIPT} done a1111111111111111`", reason)
        self.assertNotIn("devenv_engine.py lanes", reason)

    def test_a_baseline_since_the_last_stop_is_shown(self):  # M5
        self.event("baseline", ago=10, agent_ids=["a1111111111111111"], names=["bg"])
        self.event("baseline", ago=90, agent_ids=["a2222222222222222"], names=["old"])
        notes = [n for n in self.stop(since=self.now - 50)["notices"] if "baseline" in n]
        self.assertEqual(["lane baseline: 1 returned lane(s) marked handled: bg (a1111111111111111)"], notes)

    def test_drops_since_the_last_stop_are_shown(self):  # AC19
        self.add("row", {"kind": "declared", "evidence": DeclaredTests.REASON}, ago=100)
        self.event("drop", "old", note="earlier", ago=90)
        self.event("drop", "row", note="merged into wu-3", ago=10)
        out = self.stop(since=self.now - 50)
        self.assertEqual(["lane dropped: row (merged into wu-3)"], [n for n in out["notices"] if "dropped" in n])

    def test_other_session_rows_do_not_block(self):  # AC20
        self.add("theirs", {"kind": "none", "evidence": ""}, session=OTHER)
        self.assertEqual([], self.stop()["block"])

    def test_subagent_and_off_are_inactive(self):
        self.add("one", {"kind": "none", "evidence": ""})
        self.assertFalse(self.stop(agent_id="a1111111111111111")["active"])
        self.settings = dict(self.settings, off=True)
        self.assertFalse(self.stop()["active"])

    def test_a_hand_table_with_synonym_headers_is_blocked(self):  # dogfood 2 H1: no label setting needed
        for header in ("| # | 작업 | 상태 | 대기 근거 (blocker) |", "| # | Task | Status | Blocked by |",
                       "| 번호 | 단계 | 상태 | 차단 사유 |", "| # | lane | State | Waiting on |",
                       "| # | 작업 | `상태` | 대기 근거（blocker） |", "| # | lane | **`Status`** | `Blocked` by |",
                       "| # | 작업 | 상태 | 대기 근거 (`blocker`) |"):
            with self.subTest(header=header):
                out = self.stop(last="Report.\n\n" + header + "\n|---|---|---|---|\n| 1 | docs | waiting | later |\n")
                self.assertTrue(out["active"], out)
                self.assertEqual(1, len(out["block"]), out)
                self.assertIn("lane_ledger.py table", out["reason"])
                self.assertIn("rename its state or blocker column", out["reason"])

    def test_ordinary_tables_with_state_or_blocker_words_stay_inactive(self):  # dogfood 2 H1: no false alarm
        for table in ("| 항목 | 상태 | 근거 |\n|---|---|---|\n| a | 끝 | 시험 |\n",
                      "| 훅 | 상태 | 차단 횟수 |\n|---|---|---|\n| stop | 켜짐 | 3 |\n",
                      "| step | status | result |\n|---|---|---|\n| build | done | ok |\n",
                      "| file | lines |\n|---|---|\n| a.py | 3 |\n",
                      "| 출처 id | 요지 | 판정 |\n|---|---|---|\n"
                      "| H1 | 머리줄 `상태`·`대기 근거 (blocker)` 표가 통과 | 남음 |\n",
                      "| id | finding | grade |\n|---|---|---|\n| M-A | lane status shown while blocked by the hook | M |\n",
                      "| case | exit status | blocked |\n|---|---|---|\n| a | 0 | no |\n",
                      "| 항목 | `상태` 열 | 대기 근거 |\n|---|---|---|\n| a | 끝 | 없음 |\n",
                      "| state blocker | note |\n|---|---|\n| a | b |\n",
                      "| # | 항목 | 상태 (blocker) |\n|---|---|---|\n| 1 | a | b |\n"):
            with self.subTest(table=table.splitlines()[0]):
                self.assertFalse(self.stop(last=table)["active"])

    def test_an_unhandled_return_names_done_and_pending(self):  # dogfood 2 M-A (= dogfood 1 M1)
        self.lane("a1111111111111111", name="bg", finished=True, age=30)
        reason = self.stop()["reason"]
        self.assertIn("done a1111111111111111", reason)
        self.assertIn("pending a1111111111111111 --note", reason)
        self.assertIn('--note "<why>"', reason, "C9 L: a placeholder the shell takes as one word")

    def feedback(self, reason):
        return {"type": "user", "timestamp": iso(self.now - 40),
                "message": {"content": "Stop hook feedback:\n" + reason}}

    def test_each_way_out_of_a_hand_table_block_clears_it_in_a_session_with_lanes(self):  # G-1 review H
        hand = "| PR | Status | Blocked by |\n|---|---|---|\n| 12 | open | review |\n"
        self.ll.record_start(self.root, SID, "a1111111111111111", now=self.now)  # any subagent leaves one
        for name, again in (("renamed", "Report.\n\n| PR | Progress | Waits |\n|---|---|---|\n| 12 | open | review |\n"),
                            ("code block", "Report.\n\n```\n" + hand + "```\n"),
                            ("no table", "Report. All done."),
                            ("ledger table", None)):
            with self.subTest(name):
                self.main_records(self.user_input(self.now - 100))
                first = self.stop(last="Report.\n\n" + hand)
                self.assertEqual(1, len(first["block"]), first)
                self.main_records(self.assistant(self.now - 50, text="Report.\n\n" + hand), self.feedback(first["reason"]))
                if again is None:
                    again = "Report.\n\n" + self.ll.render_table(self.ctx()) + "\n"
                self.assertEqual([], self.stop(last=again)["block"])

    def test_a_table_in_a_mid_turn_message_blocks_once_and_the_next_report_clears_it(self):  # G-1 review H (C9)
        hand = "| PR | Status | Blocked by |\n|---|---|---|\n| 12 | open | review |\n"
        self.ll.record_start(self.root, SID, "a1111111111111111", now=self.now)
        self.main_records(self.user_input(self.now - 100), self.assistant(self.now - 80, text="Progress.\n\n" + hand))
        first = self.stop(last="All done.")
        self.assertEqual(1, len(first["block"]), first)
        self.main_records(self.assistant(self.now - 50, text="All done."), self.feedback(first["reason"]))
        self.assertEqual([], self.stop(last="All done; the table was only a progress note.")["block"])

    def test_a_stale_end_line_block_clears_when_the_table_is_left_out(self):  # same window for the end line
        self.event("baseline", ago=200)
        self.main_records(self.user_input(self.now - 100))
        old = "| # | lane |\n|---|---|\nremaining 3 min · done by 09:00 · rows 0 · ledger 000000000000"
        first = self.stop(last=old)
        self.assertEqual(1, len(first["block"]), first)
        self.main_records(self.assistant(self.now - 50, text=old), self.feedback(first["reason"]))
        self.assertEqual([], self.stop(last="Report without a table.")["block"])

    def test_a_first_table_line_with_both_columns_is_a_header_without_a_delimiter_row(self):  # G-1 review M (C9)
        for hand in ("| # | lane | state | blocker |\n| 1 | docs | waiting | later |\n",
                     "| # | lane | state | blocker |\n|---|---|---|\n| 1 | docs | waiting | later |\n"):
            with self.subTest(hand=hand):
                out = self.stop(last="Report.\n\n" + hand)
                self.assertTrue(out["active"], out)
                self.assertEqual(1, len(out["block"]), out)

    def test_spacing_marks_and_more_names_still_name_the_columns(self):  # G-1 review M (C9)
        for state in ("*상태*", "__상태__", "상태:", "상태/State", "**Status:**"):
            with self.subTest(state=state):
                out = self.stop(last=f"| # | 작업 | {state} | 대기 근거 |\n|---|---|---|---|\n| 1 | a | b | c |\n")
                self.assertEqual(1, len(out["block"]), out)
        for blocker in ("대기근거", "차단사유", "블로커", "대기 이유", "대기 근거 [blocker]", "Blocking", "Blocked on",
                        "blocked_by"):
            with self.subTest(blocker=blocker):
                out = self.stop(last=f"| # | 작업 | 상태 | {blocker} |\n|---|---|---|---|\n| 1 | a | b | c |\n")
                self.assertEqual(1, len(out["block"]), out)

    def test_a_quoted_table_is_a_table(self):  # G-1 review L (C9): `> ` before each line
        out = self.stop(last="Report.\n\n> | # | lane | state | blocker |\n> |---|---|---|---|\n> | 1 | a | waiting | later |\n")
        self.assertEqual(1, len(out["block"]), out)

    def test_a_quoted_code_fence_hides_a_table_and_a_quoted_ledger_table_passes(self):  # G-1 L pass (C8 L1, C7 L1)
        hand = "| PR | Status | Blocked by |\n|---|---|---|\n| 12 | open | review |"
        quoted = "\n".join("> " + ln for ln in ("```", *hand.splitlines(), "```"))
        self.assertFalse(self.stop(last="Report.\n\n" + quoted + "\n")["active"])
        self.lane("a1111111111111111", name="bg", finished=True, age=3600)
        self.event("pending", "bg", agent_id="a1111111111111111", note="waits", ago=3500, returned_at=self.now - 3600)
        table = self.ll.render_table(self.ctx())
        self.assertIn("lane check: pending lane", table, "a notice line sits between the rows and the end line")
        out = self.stop(last="Report.\n\n" + "\n".join("> " + ln for ln in table.splitlines()) + "\n")
        self.assertEqual([], out["block"])

    def test_one_stop_names_both_table_problems(self):  # G-1 L pass (C8 L2)
        hand = "| # | 작업 | 상태 | 대기 근거 |\n|---|---|---|---|\n| 1 | 문서 | 대기 | 나중 |\n"
        self.ll.record_start(self.root, SID, "a1111111111111111", now=self.now)
        self.main_records(self.user_input(self.now - 100), self.assistant(self.now - 80, text="Progress.\n\n" + hand))
        out = self.stop(last="Done.\n\nremaining 30 min · done by 21:00")
        self.assertEqual(2, len(out["block"]), out)
        self.assertTrue(any("ledger <hash>" in b for b in out["block"]), out["block"])
        self.assertTrue(any("remaining-work table" in b for b in out["block"]), out["block"])

    def test_a_data_row_with_both_names_is_not_a_header(self):  # G-1 L pass (C8 L5)
        self.assertFalse(self.stop(last="| a | b | c | d |\n|---|---|---|---|\n| 1 | x | state | blocker |\n")["active"])

    def test_a_stop_feedback_that_is_not_a_lane_block_keeps_the_window(self):  # G-1 L pass (C8 L5)
        hand = "| PR | Status | Blocked by |\n|---|---|---|\n| 12 | open | review |\n"
        self.ll.record_start(self.root, SID, "a1111111111111111", now=self.now)
        self.main_records(self.user_input(self.now - 100), self.assistant(self.now - 80, text="Progress.\n\n" + hand),
                          self.feedback("[devenv] another hook: a notice that is not a lane block"))
        self.assertEqual(1, len(self.stop(last="All done.")["block"]))

    def test_zero_width_characters_do_not_hide_a_column_name(self):  # G-1 L pass (C7 L4)
        for mark in ("\u200b", "\u200c", "\u200d", "\ufeff"):
            with self.subTest(mark=hex(ord(mark))):
                out = self.stop(last=f"| # | 작업 | 상태{mark} | 대기 근거 |\n|---|---|---|---|\n| 1 | a | b | c |\n")
                self.assertEqual(1, len(out["block"]), out)

    def test_a_pending_lane_not_woken_again_is_a_notice(self):  # G-1 review M (C9)
        self.lane("a1111111111111111", name="bg", finished=True, age=3600)
        self.event("pending", "bg", agent_id="a1111111111111111", note="waits for its job", ago=3500,
                   returned_at=self.now - 3600)
        out = self.stop()
        self.assertEqual([], out["block"])
        self.assertTrue(any("a1111111111111111" in n and "pending" in n and "done" in n for n in out["notices"]),
                        out["notices"])
        self.assertTrue(any(f"`{sys.executable} {SCRIPT} done a1111111111111111`" in n for n in out["notices"]),
                        "G-1 L pass (C7 L3): a command that runs as written")


class CapacityTests(Case):
    """`capacity`: holds while the running background lanes reach max-running (stop: background_tasks; CLI: lanes)."""

    def cap(self, n):
        return dict(self.settings, **{"max-running": n})

    def test_the_command_line_counts_running_lanes_from_the_session_folder(self):
        self.add("row", {"kind": "capacity", "evidence": ""})
        self.lane("a1111111111111111")
        self.lane("a2222222222222222", age=31 * 60)  # stale: not counted
        self.lane("a3333333333333333", finished=True)  # returned: not counted
        self.assertEqual("invalid", self.verdict("row", settings=self.cap(2)))
        self.assertIn("1 running, under max-running 2", self.reason("row", settings=self.cap(2)))
        self.lane("a4444444444444444")
        self.assertEqual("ok", self.verdict("row", settings=self.cap(2)))

    def test_a_stop_counts_running_background_tasks(self):
        self.add("row", {"kind": "capacity", "evidence": ""})
        self.lane("a1111111111111111")
        self.lane("a2222222222222222")
        tasks = [{"id": "a1111111111111111", "type": "subagent", "status": "running"},
                 {"id": "x", "type": "subagent", "status": "running"}, {"id": "y", "type": "subagent", "status": "completed"}]
        shells = [{"id": f"b{i}", "type": "local_bash", "status": "running"} for i in range(10)]  # final review M5
        self.assertEqual("invalid", self.verdict("row", at_stop=True, background_tasks=shells, settings=self.cap(2)))
        self.assertEqual("ok", self.verdict("row", at_stop=True, background_tasks=tasks, settings=self.cap(2)))
        self.assertEqual("invalid", self.verdict("row", at_stop=True, background_tasks=[], settings=self.cap(2)),
                         "at a stop the lanes the folder shows running do not count, the stop input does")
        self.assertEqual("invalid", self.verdict("row", at_stop=True, background_tasks=tasks, settings=self.cap(3)))

    def test_a_larger_project_value_is_stricter(self):
        values, warns = load_rules().lane_ledger(None, self.project_rules("## lane-ledger\nmax-running: 12\n"))
        self.assertEqual((12, []), (values["max-running"], warns))
        values, warns = load_rules().lane_ledger(None, self.project_rules("## lane-ledger\nmax-running: 9\n"))
        self.assertEqual(10, values["max-running"], "a smaller value would let one running lane hold every row")
        self.assertEqual(1, len(warns))

    def project_rules(self, text):
        path = self.repo / ".claude" / "devenv.local.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


def load_rules():
    spec = importlib.util.spec_from_file_location("rules_layer_for_capacity", ROOT / "scripts" / "rules_layer.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CliCase(Case):
    def cli(self, *args, sid=SID, cwd=None):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8")
        if sid is not None:
            env["CLAUDE_CODE_SESSION_ID"] = sid
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8",
                              env=env, cwd=str(cwd or self.repo), timeout=60)

    def lines(self):
        path = self.ledger()
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


class CliUsageTests(CliCase):  # AC8, the session id, usage errors write nothing
    def test_no_session_id_exits_3(self):
        for sid in (None, "not-a-uuid"):
            for args in (("table",), ("add", "x", "--blocker", "busy", "--evidence", "y")):
                with self.subTest(sid=sid, args=args):
                    proc = self.cli(*args, sid=sid)
                    self.assertEqual(3, proc.returncode, proc.stderr)
                    self.assertIn("session", proc.stderr)
        self.assertEqual([], self.lines())

    def test_a_bundle_name_is_refused(self):  # AC8
        for name in ("review → merge", "review -> merge", "review => merge"):
            with self.subTest(name):
                proc = self.cli("add", name, "--blocker", "declared", "--evidence", DeclaredTests.REASON)
                self.assertEqual(2, proc.returncode)
                self.assertIn("one dispatch", proc.stderr)
        self.assertEqual(0, self.cli("add", "review and merge", "--blocker", "declared", "--evidence",
                                     DeclaredTests.REASON).returncode, "L2: only the arrows are checked")
        self.assertEqual(1, len(self.lines()))

    def test_capacity_needs_no_evidence(self):
        (self.home / ".claude").mkdir(parents=True, exist_ok=True)
        (self.home / ".claude" / "devenv.local.md").write_text("## lane-ledger\nmax-running: 1\n", encoding="utf-8")
        self.assertEqual(6, self.cli("add", "row", "--blocker", "capacity").returncode)
        self.lane("a1111111111111111")
        proc = self.cli("add", "row", "--blocker", "capacity")
        self.assertEqual(0, proc.returncode, proc.stderr)

    def test_bad_arguments_are_usage_errors(self):
        for args in (("add",), ("add", "x"), ("add", "x", "--blocker", "lane"), ("add", "x", "--evidence", "y"),
                     ("add", "x", "--blocker", "maybe", "--evidence", "y"),
                     ("add", "x", "--blocker", "busy", "--evidence", "y", "--needs", "z"),
                     ("add", "x", "--blocker", "files", "--evidence", "y"),
                     ("add", "x", "--blocker", "busy", "--evidence", "y", "--eta-min", "soon"),
                     ("drop", "x"), ("done",), ("nothing",), ()):
            with self.subTest(args):
                self.assertEqual(2, self.cli(*args).returncode)
        self.assertEqual([], self.lines())

    def test_usage_names_every_command(self):  # dogfood 2 M-A: pending and watch are in the usage text
        proc = self.cli()
        self.assertEqual(2, proc.returncode)
        for name in self.ll.COMMANDS:
            with self.subTest(name):
                self.assertRegex(proc.stderr, rf"\b{name}\b")


class CliRowTests(CliCase):
    def test_add_writes_only_when_a_blocker_holds(self):
        proc = self.cli("add", "row", "--blocker", "none", "--evidence", "x")
        self.assertEqual(6, proc.returncode)
        self.assertIn("never a blocker", proc.stderr)
        proc = self.cli("add", "row", "--blocker", "lane", "--evidence", "nobody")
        self.assertEqual(6, proc.returncode)
        self.assertIn("no lane or waiting row", proc.stderr)
        self.assertEqual([], self.lines())
        self.lane("a1111111111111111", name="runner")
        proc = self.cli("add", "row", "--blocker", "none", "--evidence", "x", "--blocker", "lane", "--evidence",
                        "runner", "--eta-min", "20")
        self.assertEqual(0, proc.returncode, proc.stderr)
        ev = json.loads(self.lines()[0])
        self.assertEqual(("add", SID, "row", 20), (ev["op"], ev["session"], ev["name"], ev["eta_min"]))
        self.assertEqual(["none", "lane"], [b["kind"] for b in ev["blockers"]])

    def test_add_twice_is_refused_and_defer_needs_a_waiting_row(self):
        self.assertEqual(0, self.cli("add", "row", "--blocker", "declared", "--evidence",
                                     DeclaredTests.REASON).returncode)
        self.assertEqual(2, self.cli("add", "row", "--blocker", "declared", "--evidence",
                                     DeclaredTests.REASON).returncode)
        self.assertEqual(5, self.cli("defer", "other", "--blocker", "declared", "--evidence",
                                     DeclaredTests.REASON).returncode)
        self.assertEqual(0, self.cli("defer", "row", "--blocker", "user", "--evidence", QUESTION).returncode)
        self.assertEqual(["add", "defer"], [json.loads(l)["op"] for l in self.lines()])

    def test_declared_renewals_run_out(self):  # AC6 through the command
        args = ("--blocker", "declared", "--evidence", DeclaredTests.REASON)
        self.assertEqual(0, self.cli("add", "row", *args).returncode)
        self.assertEqual(0, self.cli("defer", "row", *args).returncode)
        self.assertEqual(0, self.cli("drop", "row", "--note", "folded into another row").returncode)
        self.assertEqual(0, self.cli("add", "row", *args).returncode)
        proc = self.cli("defer", "row", *args)
        self.assertEqual(6, proc.returncode)
        self.assertIn("--blocker user", proc.stderr)

    def test_a_made_up_lane_name_is_refused_even_with_an_unjudged_lane(self):  # M1
        self.ll.record_start(self.root, SID, "adeadbeefdeadbeef", now=time.time() - 300)
        proc = self.cli("add", "merge draft", "--blocker", "lane", "--evidence", "totally-made-up-lane")
        self.assertEqual(6, proc.returncode, proc.stderr)
        self.assertIn("no lane or waiting row", proc.stderr)

    def test_the_session_folder_decides_the_ledger_not_the_calling_folder(self):  # M3
        other = self.tmp / "other"
        other.mkdir()
        subprocess.run(["git", *GIT_ID, "-C", str(other), "init", "-q", "-b", "main"], check=True, capture_output=True)
        self.transcript.write_text(json.dumps({"type": "user", "cwd": str(self.repo), "message": {"content": "x"}})
                                   + "\n", encoding="utf-8")
        self.lane("a1111111111111111", name="w1", finished=True, age=30)
        self.assertEqual(0, self.cli("done", "w1", cwd=other).returncode)
        self.assertEqual(1, len(self.lines()), "written to the session's ledger")
        self.assertEqual([], self.ll.unhandled(self.ctx()))

    def test_paths_are_stored_absolute(self):
        (self.repo / "run.log").write_text("x", encoding="utf-8")
        self.lane("a1111111111111111", name="holder", prompt=f"{self.repo}/src/a.py")
        self.assertEqual(0, self.cli("add", "b", "--blocker", "busy", "--evidence", "run.log").returncode)
        proc = self.cli("add", "c", "--blocker", "files", "--evidence", "holder", "--files", "src/a.py", "src/b.py")
        self.assertEqual(0, proc.returncode, proc.stderr)
        busy, files = (json.loads(l) for l in self.lines())
        self.assertEqual(str(self.repo / "run.log"), busy["blockers"][0]["evidence"])
        self.assertEqual([str(self.repo / "src" / "a.py"), str(self.repo / "src" / "b.py")], files["files"])

    def test_done_needs_a_returned_lane(self):
        self.lane("a1111111111111111", name="bg")
        self.assertEqual(5, self.cli("done", "bg").returncode)
        self.assertEqual(5, self.cli("done", "nobody").returncode)
        self.lane("a1111111111111111", name="bg", finished=True, age=30)
        self.assertEqual(6, self.cli("check").returncode)
        self.assertEqual(0, self.cli("done", "bg").returncode)
        self.assertEqual(0, self.cli("check").returncode)
        ev = json.loads(self.lines()[-1])
        self.assertEqual(("done", "a1111111111111111"), (ev["op"], ev["agent_id"]))

    def test_pending_needs_a_returned_lane_and_a_note(self):  # dogfood M1
        self.lane("a1111111111111111", name="bg")
        self.assertEqual(5, self.cli("pending", "bg", "--note", "mid-way").returncode)
        self.lane("a1111111111111111", name="bg", finished=True, age=30)
        self.assertEqual(2, self.cli("pending", "bg").returncode)
        self.assertEqual(0, self.cli("pending", "bg", "--note", "waits for its own background job").returncode)
        self.assertEqual(0, self.cli("check").returncode)

    def test_done_closes_a_pending_lane_and_one_gone_stale(self):  # G-1 review M (C9)
        self.lane("a1111111111111111", name="bg", finished=True, age=30)
        self.assertEqual(0, self.cli("pending", "bg", "--note", "waits for its own background job").returncode)
        proc = self.cli("done", "a1111111111111111")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.lane("a2222222222222222", name="old", finished=True, age=3600)
        self.event("pending", "old", agent_id="a2222222222222222", note="waits", ago=3500, returned_at=self.now - 3600)
        proc = self.cli("done", "a2222222222222222")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(0, self.cli("check").returncode)

    def test_pending_renews_a_pending_lane_gone_stale(self):  # G-1 L pass (C8 L3)
        self.lane("a1111111111111111", name="bg", finished=True, age=3600)
        self.event("pending", "bg", agent_id="a1111111111111111", note="waits", ago=3500, returned_at=self.now - 3600)
        proc = self.cli("pending", "a1111111111111111", "--note", "still waits for its job")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("pending", next(l for l in self.ctx().lanes if l["agent_id"] == "a1111111111111111")["state"])

    def test_done_closes_a_stale_lane_that_never_returned(self):  # G-1 L pass (C8 L4)
        self.lane("a1111111111111111", name="stuck", age=3600)
        self.assertEqual("stale", next(l for l in self.ctx().lanes if l["agent_id"] == "a1111111111111111")["state"])
        proc = self.cli("done", "a1111111111111111")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertNotIn("stuck", "\n".join(TableTests.table(self)))

    def test_check_and_the_table_name_pending_for_a_return(self):  # G-1 review L (C9)
        self.lane("a1111111111111111", name="bg", finished=True, age=30)
        proc = self.cli("check")
        self.assertEqual(6, proc.returncode)
        self.assertIn("lanes pending", proc.stdout)
        self.assertIn("pending", "\n".join(TableTests.table(self)))

    def test_drop_needs_a_note_and_a_row(self):
        self.assertEqual(5, self.cli("drop", "row", "--note", "gone").returncode)
        self.cli("add", "row", "--blocker", "declared", "--evidence", DeclaredTests.REASON)
        self.assertEqual(2, self.cli("drop", "row", "--note", "").returncode)
        self.assertEqual(0, self.cli("drop", "row", "--note", "gone").returncode)
        self.assertEqual({}, self.ctx().rows)

    def test_baseline_marks_every_return_so_far(self):
        self.lane("a1111111111111111", name="one", finished=True, age=30)
        self.lane("a2222222222222222", description="two", finished=True, age=30)
        self.assertEqual(6, self.cli("check").returncode)
        proc = self.cli("baseline")
        self.assertEqual(0, proc.returncode)
        self.assertIn("2 returned lane(s) marked handled: one (a1111111111111111), two (a2222222222222222)",
                      proc.stdout)  # M5: the names, not only the count
        ev = json.loads(self.lines()[-1])
        self.assertEqual(["one", "two"], ev["names"])
        self.assertEqual(0, self.cli("check").returncode)

    def test_watch_waits_for_a_return(self):  # parity LR15: the lane that returned, or a timeout
        proc = self.cli("watch", "--timeout-min", "0")
        self.assertEqual(7, proc.returncode, proc.stderr)
        self.lane("a1111111111111111", name="bg", finished=True, age=30)
        proc = self.cli("watch", "--timeout-min", "0")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("bg (a1111111111111111)", proc.stdout)
        self.assertEqual(2, self.cli("watch", "--timeout-min", "soon").returncode)

    def test_check_names_each_problem(self):
        self.lane("a1111111111111111", name="runner")
        self.assertEqual(0, self.cli("add", "row", "--blocker", "lane", "--evidence", "runner").returncode)
        self.assertEqual(0, self.cli("check").returncode)
        self.lane("a1111111111111111", name="runner", finished=True, shape="foreground")
        proc = self.cli("check")
        self.assertEqual(6, proc.returncode)
        self.assertIn("row", proc.stdout)
        self.assertIn("returned", proc.stdout)


class TableTests(CliCase):  # AC29, AC20
    FOOT = re.compile(r"^remaining (\d+\+?|\?) min · done by (?:\d{2}:\d{2}\+?|\?) · rows \d+ · ledger ([0-9a-f]{12})$")

    def table(self):
        proc = self.cli("table")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout.rstrip("\n").splitlines()

    def test_header_rows_and_end_line(self):
        self.lane("a1111111111111111", name="wu-1", started=self.now - 600)
        self.lane("a2222222222222222", name="wu-0", finished=True, shape="foreground")  # handled: not shown
        self.lane("a3333333333333333", name="bg", finished=True, age=30)  # returned, not handled
        self.cli("add", "wu-2", "--blocker", "lane", "--evidence", "wu-1", "--eta-min", "15")
        out = self.table()
        self.assertEqual("| # | lane | state | blocker | evidence | verdict | started | eta | done by |", out[0])
        body = [ln for ln in out[2:] if ln.startswith("|")]
        self.assertEqual(3, len(body), out)
        self.assertTrue(any("| wu-1 | running |" in ln and "a1111111111111111" in ln for ln in body), body)
        self.assertTrue(any("| bg | returned |" in ln and "lanes done a3333333333333333" in ln for ln in body), body)
        self.assertTrue(any("| wu-2 | waiting | lane | wu-1 | ok |" in ln and "| 15 min | - |" in ln for ln in body),
                        body)
        m = self.FOOT.match(out[-1])
        self.assertIsNotNone(m, out[-1])
        self.assertEqual("15+", m.group(1), "wu-1 runs without an eta: at least 15")
        self.assertEqual(self.ll.ledger_hash(self.ll.read_events(self.ledger()), SID), m.group(2))

    def test_a_dispatched_row_is_one_row_with_its_lane(self):  # R4
        self.cli("add", "wu-2", "--blocker", "declared", "--evidence", DeclaredTests.REASON, "--eta-min", "30")
        self.lane("a1111111111111111", name="wu-2", started=time.time() + 1)
        body = [ln for ln in self.table()[2:] if ln.startswith("|")]
        self.assertEqual(1, len(body), body)
        self.assertIn("| wu-2 | running |", body[0])
        self.assertIn("| 30 min |", body[0])

    def test_invalid_rows_show_no_blocker(self):
        self.cli("add", "row", "--blocker", "busy", "--evidence", str(self.tmp / "x.log"))
        log = self.tmp / "x.log"
        log.write_text("x", encoding="utf-8")
        self.cli("add", "row", "--blocker", "busy", "--evidence", str(log))
        os.utime(log, (self.now - 3600, self.now - 3600))
        self.assertTrue(any("NO BLOCKER: busy" in ln for ln in self.table()))

    def test_other_sessions_line(self):  # AC20
        self.add("theirs", {"kind": "declared", "evidence": DeclaredTests.REASON}, session=OTHER)
        out = self.table()
        self.assertIn("other sessions: 1 open rows", out)
        self.assertFalse(any("theirs" in ln for ln in out))
        self.assertIsNotNone(self.FOOT.match(out[-1]))

    def test_user_footer_and_labels(self):
        (self.home / ".claude").mkdir(parents=True, exist_ok=True)
        (self.home / ".claude" / "devenv.local.md").write_text(
            "## lane-ledger\nfooter: 남은 시간 {N}분 · 예상 완료 {HH:MM}\nlabel-lane: 레인\n", encoding="utf-8")
        out = self.table()
        self.assertIn("| 레인 |", out[0])
        self.assertRegex(out[-1], r"^남은 시간 0분 · 예상 완료 \d{2}:\d{2} · rows 0 · ledger [0-9a-f]{12}$")
        self.assertIsNone(self.ll.footer_problem(out[-1], out[-1][-12:], ["남은 시간 {N}분 · 예상 완료 {HH:MM}"]))

    def test_rows_and_ledger_take_labels(self):  # verify L-3
        (self.home / ".claude").mkdir(parents=True, exist_ok=True)
        (self.home / ".claude" / "devenv.local.md").write_text(
            "## lane-ledger\nlabel-rows: 행\nlabel-ledger: 장부\n", encoding="utf-8")
        self.cli("add", "row", "--blocker", "declared", "--evidence", DeclaredTests.REASON, "--eta-min", "5")
        out = self.table()
        self.assertRegex(out[-1], r" · 행 1 · 장부 [0-9a-f]{12}$")
        current = out[-1][-12:]
        marks = {"rows": ["rows", "행"], "ledger": ["ledger", "장부"]}
        temps = self.settings["footers"]
        self.assertIsNone(self.ll.footer_problem("\n".join(out), current, temps, marks=marks))
        self.assertIsNotNone(self.ll.footer_problem("\n".join(out[:-1] + [out[-1].replace(" · 장부 ", " · ")]), current,
                                                    temps, marks=marks))

    def test_an_unknown_duration_is_not_zero(self):  # engine D1
        self.cli("add", "row", "--blocker", "declared", "--evidence", DeclaredTests.REASON)
        self.assertRegex(self.table()[-1], r"^remaining \? min · done by \? · rows 1 · ledger [0-9a-f]{12}$")
        self.assertIsNotNone(self.ll.footer_problem(self.table()[-1].replace("ledger ", "ledger x"), "abcdef012345",
                                                    self.settings["footers"]), "a `?` end line is still an end line")

    def test_state_and_verdict_labels(self):  # engine D2
        (self.home / ".claude").mkdir(parents=True, exist_ok=True)
        (self.home / ".claude" / "devenv.local.md").write_text(
            "## lane-ledger\nlabel-waiting: 대기\nlabel-running: 실행 중\nlabel-ok-until: 유효 기한\n"
            "label-no-blocker: 근거 없음\n", encoding="utf-8")
        self.lane("a1111111111111111", name="w")
        self.cli("add", "held", "--blocker", "declared", "--evidence", DeclaredTests.REASON)
        log = self.tmp / "x.log"
        log.write_text("x", encoding="utf-8")
        self.cli("add", "stale-log", "--blocker", "busy", "--evidence", str(log))
        os.utime(log, (self.now - 3600, self.now - 3600))
        body = "\n".join(self.table())
        for text in ("| w | 실행 중 |", "| held | 대기 |", "유효 기한 ", "근거 없음: busy"):
            self.assertIn(text, body)


class TurnTests(Case):  # turn starts for the per-turn block count and the turn text (WU-4)
    FEEDBACK = {"type": "user", "message": {"content": "Stop hook feedback:\n[devenv] lane check: 1 problem"}}

    def key(self):
        return self.ll.turn_facts(self.transcript, None)["key"]

    def test_a_stop_feedback_record_is_neither_input_nor_a_turn_start(self):
        self.main_records(self.user_input(self.now - 100))
        first = self.key()
        self.assertIsNotNone(first)
        self.main_records(dict(self.FEEDBACK, timestamp=iso(self.now - 50)),
                          {"type": "user", "timestamp": iso(self.now - 40),
                           "message": {"content": "<teammate-message from=x>hi</teammate-message>"}})
        facts = self.ll.turn_facts(self.transcript, None)
        self.assertEqual(1, len(facts["inputs"]), "feedback and teammate messages are not user input")
        self.assertNotEqual(first, facts["key"], "a teammate message opens a new turn")
        second = facts["key"]
        self.main_records(dict(self.FEEDBACK, timestamp=iso(self.now - 30)))
        self.assertEqual(second, self.key(), "a stop feedback record does not")

    def test_task_notification_and_turn_origin_start_a_turn(self):
        self.main_records(self.user_input(self.now - 100))
        first = self.key()
        self.main_records({"type": "user", "timestamp": iso(self.now - 50), "origin": {"kind": "task-notification"},
                           "message": {"content": "<task-notification>x</task-notification>"}})
        self.assertNotEqual(first, self.key())
        second = self.key()
        self.main_records({"type": "user", "isMeta": True, "turnOrigin": "scheduled", "timestamp": iso(self.now - 40),
                           "message": {"content": "wake up"}})
        self.assertNotEqual(second, self.key())

    def test_a_stop_feedback_record_with_a_turn_origin_still_continues_the_turn(self):
        self.main_records(self.user_input(self.now - 100))
        first = self.key()
        self.main_records(dict(self.FEEDBACK, timestamp=iso(self.now - 50), turnOrigin="stop_hook"))
        self.assertEqual(first, self.key())

    def test_no_turn_start_is_no_key(self):
        self.main_records(self.assistant(self.now - 10, text="hello"))
        self.assertIsNone(self.key())

    def test_non_human_turn_origin_is_not_user_input(self):
        rec = dict(self.user_input(self.now - 10), origin=None, turnOrigin="scheduled")
        self.assertFalse(self.ll.is_user_input(rec))
        self.assertTrue(self.ll.is_user_input(self.user_input(self.now - 10)))


class SourceTests(unittest.TestCase):
    def test_only_the_session_variable_is_read_from_the_environment(self):  # AC26
        text = SCRIPT.read_text(encoding="utf-8")
        found = re.findall(r"os\.environ\.get\(\"([A-Z_]+)\"", text)
        self.assertLessEqual(set(found), {"CLAUDE_CODE_SESSION_ID"})
        self.assertEqual(len(found), text.count("os.environ"))
        self.assertNotIn("getenv", text)

    def test_no_names_from_the_source_project(self):  # AC28
        banned = ["executor" + "-max", "executor" + "-high", "executor" + "-med", "reviewer" + "-high",
                  "reviewer" + "-xhigh", "judge" + "-max", "explorer" + "-low"]
        for path in (SCRIPT, Path(__file__)):
            text = path.read_text(encoding="utf-8")
            for word in banned:
                self.assertNotIn(word, text, f"{path.name}: {word}")


class CrossReviewLaneTests(Case):
    """Cross review, bundle 3: each reproduction from the review, now held by the engine."""

    def stop(self, last="", transcript=None, **data):
        payload = {"session_id": SID, "transcript_path": str(transcript or self.transcript), "cwd": str(self.repo),
                   "last_assistant_message": last, "background_tasks": []}
        payload.update(data)
        return self.ll.stop_verdict(payload, root=self.root, home=self.home, settings=self.settings, now=self.now)

    def test_3_1_a_damaged_ledger_line_is_reported(self):
        self.add("row", {"kind": "declared", "evidence": DeclaredTests.REASON})
        raw = self.ledger().read_bytes()
        self.ledger().write_bytes(raw[:-3] + b"\n")
        out = self.stop()
        self.assertTrue(out["active"])
        self.assertTrue(any("damaged ledger line" in n for n in out["notices"]), out["notices"])

    def test_3_2_a_folder_named_subagents_above_the_main_transcript_is_still_the_main(self):
        main = self.tmp / "subagents" / "alice" / f"{SID}.jsonl"
        main.parent.mkdir(parents=True)
        main.write_text("", encoding="utf-8")
        self.add("row", {"kind": "none", "evidence": ""})
        self.assertEqual(1, len(self.stop(transcript=main)["block"]))
        sub = self.subagents / "agent-a1111111111111111.jsonl"
        sub.write_text("", encoding="utf-8")
        self.assertFalse(self.stop(transcript=sub)["active"], "a lane transcript is still skipped")

    def test_3_3_a_user_answer_beyond_the_tail_still_ends_the_row(self):
        self.add("row", {"kind": "user", "evidence": QUESTION}, ago=100)
        self.main_records(self.user_input(self.now - 50, "the answer"))
        self.main_records(*[self.assistant(self.now - 40 + i * 0.001, text="x" * 900) for i in range(40)])
        self.ll.MAIN_TAIL_BYTES = 4096  # the answer now lies before the first tail read
        try:
            self.assertEqual("invalid", self.verdict("row"))
            self.assertIsNotNone(self.ll.turn_facts(self.transcript, None)["key"], "3-8: the turn start is found")
        finally:
            self.ll.MAIN_TAIL_BYTES = 4 * 1024 * 1024

    def test_3_4_a_lane_started_before_the_row_is_not_its_lane(self):
        self.add("wu", {"kind": "declared", "evidence": DeclaredTests.REASON}, ago=100)
        self.lane("a1111111111111111", name="wu", started=self.now - 100.5)
        self.assertIn("wu", self.ctx().waiting)

    def test_3_5_needs_is_a_whole_path(self):
        self.lane("a1111111111111111", name="maker", prompt=f"Edit src/a.py.bak only, then {self.repo}/src/b.py")
        for needs, want in (("src/a.py", "invalid"), ("src/a.py.bak", "ok"), (f"{self.repo}/src/a.py.bak", "ok"),
                            ("src/b.py", "ok")):
            with self.subTest(needs):
                self.add("row-" + needs[-8:], lane("maker", needs=needs))
                self.assertEqual(want, self.verdict("row-" + needs[-8:]))

    def test_3_7_aliases_meet_and_backslashes_do_not(self):
        real = self.repo / "scripts"
        real.mkdir()
        (real / "a.py").write_text("x", encoding="utf-8")
        alias = self.tmp / "alias"
        alias.symlink_to(self.repo)
        self.lane("a1111111111111111", name="holder", prompt=f"Change {alias}/scripts/a.py and scripts\\c.py")
        self.add("same", {"kind": "files", "evidence": "holder"}, files=[real / "a.py"])
        self.assertEqual("ok", self.verdict("same"))
        if os.sep == "/":
            self.add("slash", {"kind": "files", "evidence": "holder"}, files=[self.repo / "scripts" / "c.py"])
            self.assertEqual("invalid", self.verdict("slash"))

    def test_3_10_unreadable_markers_are_said_and_do_not_block_a_missing_name(self):
        marker = self.root / "lanes" / "started" / SID
        marker.mkdir(parents=True)  # reading it raises IsADirectoryError
        self.add("row", lane("just-dispatched"))
        ctx = self.ctx()
        self.assertEqual("unjudged", self.ll.judge_row(ctx, ctx.rows["row"])[0])
        self.assertTrue(any("start markers" in n for n in ctx.notices), ctx.notices)

    def test_3_11_a_done_covers_the_return_it_saw(self):
        self.lane("a1111111111111111", name="bg", finished=True, age=0)
        returned = self.ctx().lanes[0]["returned_at"]
        self.event("done", "bg", agent_id="a1111111111111111", ago=5, returned_at=returned)
        self.assertEqual([], self.ll.unhandled(self.ctx()))

    def test_3_12_the_command_line_capacity_counts_background_lanes_only(self):
        self.lane("a1111111111111111", shape="foreground")
        self.add("row", {"kind": "capacity", "evidence": ""})
        self.assertEqual("invalid", self.verdict("row", settings=dict(self.settings, **{"max-running": 1})))

    def test_3_13_a_quoted_path_with_spaces_is_one_path(self):
        self.lane("a1111111111111111", name="holder", prompt="Edit `docs/My File.md` and \"notes/Two Words.md\"")
        for f in ("docs/My File.md", "notes/Two Words.md"):
            with self.subTest(f):
                self.add(f, {"kind": "files", "evidence": "holder"}, files=[self.repo / f])
                self.assertEqual("ok", self.verdict(f))

    def test_3_14_a_long_line_is_judged_quickly(self):
        start = time.monotonic()
        self.ll.end_lines("| a |\n" + "1 " * 400, ["{N} a b c d e f g {HH:MM}"])
        self.assertLess(time.monotonic() - start, 1.0)


# --- lean follow-up U5: `lanes table --if-changed` and its one end line at the stop ----------------------------
RUNNING_WU1 = [{"id": "a1111111111111111", "type": "subagent", "status": "running"}]
ONE_LINE = re.compile(r"^remaining (\d+\+?|\?) min · done by (?:\d{2}:\d{2}\+?|\?) · unchanged since (\d{2}:\d{2}) "
                      r"· rows 3 · ledger ([0-9a-f]{12})$")
FULL_END = re.compile(r"^remaining (\d+\+?|\?) min · done by (?:\d{2}:\d{2}\+?|\?) · rows \d+ · ledger [0-9a-f]{12}$")
HEADER = "| # | lane | state | blocker | evidence | verdict | started | eta | done by |"
def hangul(*codes):
    """Hangul text from its code points, so this file holds no Hangul characters."""
    return "".join(map(chr, codes))


USER_FOOTER = "{} {} {{N}}{} \xb7 {} {} {{HH:MM}}".format(  # a user layer end line in Hangul
    hangul(0xB0A8, 0xC740), hangul(0xC2DC, 0xAC04), hangul(0xBD84), hangul(0xC608, 0xC0C1), hangul(0xC644, 0xB8CC))
LEDGER_WORD = hangul(0xC7A5, 0xBD80)  # a user layer `label-ledger` word in Hangul


def if_changed_shown(self, now=None):
    """The table the command context draws now."""
    return self.ll.render_table(self.ctx(now=now))


def if_changed_paste(self, ts, text):
    self.main_records(self.assistant(ts, text=text))


def if_changed_earlier(self, text, ts=None):
    """`text` pasted in an earlier turn (300 s ago by default), then a user input opens this turn."""
    self.paste(self.now - 300 if ts is None else ts, text)
    self.main_records(self.user_input(self.now - 100))


def if_changed_one_line(self, table_text, hhmm):
    head, tail = table_text.splitlines()[-1].rsplit(" · rows ", 1)
    return f"{head} · unchanged since {hhmm} · rows {tail}"


def if_changed_stop(self, last, tasks=None, now=None, settings=None):
    payload = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.repo),
               "last_assistant_message": last, "background_tasks": RUNNING_WU1 if tasks is None else tasks}
    return self.ll.stop_verdict(payload, root=self.root, home=self.home,
                                settings=self.settings if settings is None else settings,
                                now=self.now if now is None else now)


def if_changed_base_rows(self):
    """wu-1 a running lane, wu-2 waiting on it (eta 15), wu-3 declared (its verdict holds a time): 3 rows."""
    self.lane("a1111111111111111", name="wu-1", started=self.now - 600)
    self.add("wu-2", lane("wu-1"), eta=15)
    self.add("wu-3", {"kind": "declared", "evidence": DeclaredTests.REASON})


def if_changed_stale_rows(self):
    """st-1 a lane whose transcript has been still for 1830 s, wu-3 declared; returns the transcript's time."""
    self.lane("a2222222222222222", name="st-1", started=self.now - 2400, age=1830)
    self.add("wu-3", {"kind": "declared", "evidence": DeclaredTests.REASON})
    return self.now - 1830


def if_changed_fresh(self):
    """An empty session again: no transcript records, lanes, ledger, markers or user layer."""
    self.transcript.write_text("", encoding="utf-8")
    for path in list(self.subagents.iterdir()):
        path.unlink()
    for path in sorted(self.root.rglob("*"), reverse=True) if self.root.exists() else []:
        path.rmdir() if path.is_dir() else path.unlink()
    layer = self.home / ".claude" / "devenv.local.md"
    if layer.exists():
        layer.unlink()
    self.settings = self.ll.default_settings()


def if_changed_layer(self, text):
    layer = self.home / ".claude" / "devenv.local.md"
    layer.parent.mkdir(parents=True, exist_ok=True)
    layer.write_text(text, encoding="utf-8")
    self.settings = self.ll.load_settings(self.repo, self.home)[0]


def drop_last_column(text):
    out = []
    for line in text.splitlines():
        if line.startswith("|"):
            line = "|" + "|".join(line.strip("|").split("|")[:-1]) + "|"
        out.append(line)
    return "\n".join(out)


class IfChangedTests(CliCase):
    """lean follow-up U5, contract A (and the stop on the same transcripts)."""

    shown, paste, earlier, one_line = if_changed_shown, if_changed_paste, if_changed_earlier, if_changed_one_line
    stop, base_rows, stale_rows = if_changed_stop, if_changed_base_rows, if_changed_stale_rows
    fresh, layer = if_changed_fresh, if_changed_layer

    def if_changed(self):
        proc = self.cli("table", "--if-changed")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout.rstrip("\n").splitlines()

    def assert_one_line(self):
        out = self.if_changed()
        self.assertFalse([ln for ln in out if ln.startswith("|")], out)
        m = ONE_LINE.match(out[-1])
        self.assertIsNotNone(m, out)
        return m

    def assert_full(self):
        out = self.if_changed()
        self.assertEqual(HEADER, out[0], out)
        self.assertIsNotNone(FULL_END.match(out[-1]), out)
        self.assertNotIn("unchanged", "\n".join(out))

    def test_l1_unchanged_rows_print_one_line(self):
        self.base_rows()
        self.paste(self.now - 300, "Report.\n\n" + self.shown() + "\n")
        m = self.assert_one_line()
        self.assertEqual(self.ll.clock(self.now - 300), m.group(2))
        self.assertEqual(self.ll.ledger_hash(self.ll.read_events(self.ledger()), SID), m.group(3))

    def test_l2_time_cells_do_not_count(self):
        hhmm = self.ll.clock(self.now - 300)
        with self.subTest("started"):
            self.base_rows()
            self.paste(self.now - 300, self.shown())
            self.lane("a1111111111111111", name="wu-1", started=self.now - 900)
            self.assertIn(f"| {self.ll.clock(self.now - 900)} |", self.shown())
            self.assert_one_line()
        with self.subTest("eta"):
            self.fresh()
            self.base_rows()
            self.paste(self.now - 300, self.shown())
            self.add("wu-2", lane("wu-1"), eta=20, op="defer")
            self.assertIn("| 20 min |", self.shown())
            self.assert_one_line()
        with self.subTest("the end line's minutes and finish time"):
            self.fresh()
            self.base_rows()
            self.paste(self.now - 300, self.shown(now=self.now - 1500))
            self.assert_one_line()
        with self.subTest("ok until"):
            self.fresh()
            self.base_rows()
            table = self.shown()
            until = re.search(r"ok until (\d{2}:\d{2})", table).group(1)
            self.earlier(table.replace(f"ok until {until}", "ok until " + ("00:00" if until != "00:00" else "01:00")))
            out = self.stop(self.one_line(self.shown(), hhmm))
            self.assertEqual([], out["block"], out)
        with self.subTest("stale minutes"):
            self.fresh()
            self.stale_rows()
            table = self.shown()
            self.assertIn("stale: transcript still for 30 min", table)
            self.earlier(table.replace("for 30 min", "for 45 min"))
            out = self.stop(self.one_line(self.shown(), hhmm))
            self.assertEqual([], out["block"], out)
        for name, text in (("the minute boundary", None), ("label-stale", "## lane-ledger\nlabel-stale: slow\n")):
            with self.subTest(name):
                self.fresh()
                if text:
                    self.layer(text)
                m = self.stale_rows()
                word = "slow" if text else "stale"
                before, after = self.shown(now=m + 1859), self.shown(now=m + 1861)
                self.assertIn(f"{word}: transcript still for 30 min", before)
                self.assertIn(f"{word}: transcript still for 31 min", after)
                self.assertIn(f"| st-1 | {word} |", after)
                self.earlier(before)
                out = self.stop(self.one_line(after, hhmm), now=m + 1861)
                self.assertEqual([], out["block"], out)
        with self.subTest("no meta N min after SubagentStart"):
            self.fresh()
            self.base_rows()
            self.ll.record_start(self.root, SID, "a5555555555555555", now=self.now - 560)  # a marker, no meta
            self.add("wu-4", lane("a5555555555555555"))
            before, after = self.shown(), self.shown(now=self.now + 90)
            self.assertIn("no meta 9 min after SubagentStart", before)
            self.assertIn("no meta 10 min after SubagentStart", after)
            self.earlier(before)
            out = self.stop(self.one_line(after, hhmm), now=self.now + 90)
            self.assertEqual([], out["block"], out)

    def test_l4_if_changed_writes_no_state(self):
        def files():
            return sorted((str(p.relative_to(self.root)), p.stat().st_size, p.stat().st_mtime_ns)
                          for p in self.root.rglob("*") if p.is_file())

        self.base_rows()
        for name, pasted in (("one line", True), ("full table", False)):
            with self.subTest(name):
                self.transcript.write_text("", encoding="utf-8")
                if pasted:
                    self.paste(self.now - 300, self.shown())
                before = files()
                out = self.if_changed()
                self.assertEqual(pasted, ONE_LINE.match(out[-1]) is not None, out)
                self.assertEqual(before, files())

    def test_l5_a_changed_row_prints_the_table(self):
        changes = (
            ("a row added", lambda: self.add("wu-4", {"kind": "declared", "evidence": DeclaredTests.REASON})),
            ("a row dropped", lambda: self.event("drop", "wu-3", note="merged")),
            ("the lane returned", lambda: self.lane("a1111111111111111", name="wu-1", started=self.now - 600,
                                                    finished=True)),
            ("other evidence", lambda: self.add("wu-3", {"kind": "declared",
                                                         "evidence": "the outside reviewer asked for one more day"},
                                                op="defer")))
        for name, change in changes:
            with self.subTest(name):
                self.fresh()
                self.base_rows()
                self.paste(self.now - 300, self.shown())
                change()
                self.assert_full()

    def test_l6_no_earlier_table_prints_the_table(self):
        names = ("no transcript", "only one line before", "only in a tool result", "only in a sidechain record",
                 "only in a code block", "eight columns", "out of the window", "only the end line",
                 "a report with the table and one line", "only in a user record the user pasted",
                 "the latest table's record has no time", "no delimiter row under the header")
        for name in names:
            with self.subTest(name):
                self.fresh()
                self.base_rows()
                table, ts = self.shown(), self.now - 300
                if name == "no transcript":
                    self.transcript.unlink()
                elif name == "only one line before":
                    self.paste(ts, self.one_line(table, "10:00"))
                elif name == "only in a tool result":
                    self.main_records({"type": "user", "timestamp": iso(ts), "message": {"content": [
                        {"type": "tool_result", "tool_use_id": "t1", "content": table}]}})
                elif name == "only in a sidechain record":
                    self.main_records(dict(self.assistant(ts, text=table), isSidechain=True))
                elif name == "only in a code block":
                    self.paste(ts, "```\n" + table + "\n```")
                elif name == "eight columns":
                    self.paste(ts, drop_last_column(table))
                elif name == "out of the window":
                    self.paste(ts, table)
                    self.main_records(*[self.assistant(ts + 1 + i * 0.001, text="x" * 1000) for i in range(4300)])
                elif name == "only the end line":
                    self.paste(ts, table.splitlines()[-1])
                elif name == "only in a user record the user pasted":
                    self.main_records({"type": "user", "timestamp": iso(ts), "message": {"content": table}})
                elif name == "the latest table's record has no time":
                    self.paste(ts - 100, table)  # an earlier table that would match: never fallen back to
                    self.main_records({"type": "assistant", "message": {"content": [{"type": "text", "text": table}]}})
                elif name == "no delimiter row under the header":  # a plain nine-cell row where it would be
                    plain = "| " + " | ".join(["x"] * 9) + " |"
                    self.paste(ts, "\n".join(plain if i == 1 else ln for i, ln in enumerate(table.splitlines())))
                else:
                    self.paste(ts, table + "\n" + self.one_line(table, "10:00"))
                self.assert_full()

    def test_l11_notices_and_other_sessions_stay_on_the_one_line_branch(self):
        self.base_rows()
        self.paste(self.now - 300, self.shown())
        self.ll.record_start(self.root, SID, "a2222222222222222", now=self.now - 600)
        self.add("theirs", {"kind": "declared", "evidence": DeclaredTests.REASON}, session=OTHER)
        self.assert_one_line()
        out = self.if_changed()
        notice = [i for i, ln in enumerate(out) if "lane check could not judge: a2222222222222222" in ln]
        others = [i for i, ln in enumerate(out) if ln == "other sessions: 1 open rows"]
        self.assertEqual((1, 1), (len(notice), len(others)), out)
        self.assertLess(max(notice + others), len(out) - 1, out)

    def test_l12_the_command_and_the_stop_pick_the_same_earlier_table(self):
        t2_hhmm = self.ll.clock(self.now - 400)
        for name in ("T2 differs", "T1 differs"):
            with self.subTest(name):
                self.fresh()
                self.base_rows()
                table = self.shown()
                changed = table.replace("| wu-3 | waiting |", "| wu-9 | waiting |")
                self.assertNotEqual(table, changed)
                t1, t2 = (table, changed) if name == "T2 differs" else (changed, table)
                self.paste(self.now - 500, t1)
                self.paste(self.now - 400, t2)
                self.main_records({"type": "user", "timestamp": iso(self.now - 300), "message": {"content": [
                    {"type": "tool_result", "tool_use_id": "t3", "content": table}]}},
                    dict(self.assistant(self.now - 250, text=table), isSidechain=True))
                self.paste(self.now - 200, self.one_line(table, t2_hhmm))
                self.main_records(self.user_input(self.now - 100))
                out = self.stop(self.one_line(self.shown(), t2_hhmm))
                if name == "T2 differs":
                    self.assert_full()
                    self.assertTrue(any("a row differs" in b for b in out["block"]), out)
                else:
                    self.assertEqual(t2_hhmm, self.assert_one_line().group(2))
                    self.assertEqual([], out["block"], out)
        for name in ("the judged text not in the transcript yet", "the judged text already its last record"):
            with self.subTest(name):  # the same text earlier, then a table that differs: that table is the basis
                self.fresh()
                self.base_rows()
                table = self.shown()
                hhmm = self.ll.clock(self.now - 300)
                line = self.one_line(table, hhmm)
                self.paste(self.now - 500, table)
                self.paste(self.now - 400, line)
                self.paste(self.now - 300, table.replace("| wu-3 | waiting |", "| wu-9 | waiting |"))
                self.main_records(self.user_input(self.now - 100))
                if name.endswith("last record"):
                    self.paste(self.now - 10, line)
                self.assertTrue(any("a row differs" in b for b in self.stop(line)["block"]), name)

    def test_l16_table_arguments_are_checked(self):
        for args in (("--if-changed", "--if-changed"), ("--if-changed", "x"), ("--nope",), ("x",)):
            with self.subTest(args):
                proc = self.cli("table", *args)
                self.assertEqual(2, proc.returncode, proc.stderr)
                self.assertIn("table", proc.stderr)
        for args in ((), ("--if-changed",)):
            with self.subTest(args):
                self.assertEqual(0, self.cli("table", *args).returncode)


class IfChangedStopTests(Case):
    """lean follow-up U5, contract B (the one end line at the stop)."""

    shown, paste, earlier, one_line = if_changed_shown, if_changed_paste, if_changed_earlier, if_changed_one_line
    stop, base_rows, stale_rows = if_changed_stop, if_changed_base_rows, if_changed_stale_rows
    fresh, layer = if_changed_fresh, if_changed_layer

    def blocks_with(self, out, text):
        self.assertTrue(any(text in b for b in out["block"]), out)

    def test_l3_a_current_unchanged_line_passes_the_stop(self):
        self.base_rows()
        table = self.shown()
        line = self.one_line(table, self.ll.clock(self.now - 300))
        for name in ("not in the transcript yet", "already an assistant record"):
            with self.subTest(name):
                self.transcript.write_text("", encoding="utf-8")
                self.earlier(table)
                if name == "already an assistant record":
                    self.paste(self.now - 10, line)
                out = self.stop(line)
                self.assertEqual([], out["block"], out)
                self.assertNotIn("table end line", out["unresolved"])

    def test_l7_a_stale_unchanged_line_blocks(self):
        self.base_rows()
        table = self.shown()
        self.earlier(table)
        line = self.one_line(table, self.ll.clock(self.now - 300))
        self.add("wu-2", lane("wu-1"), eta=15, op="defer")
        self.assertEqual(table.splitlines()[:-1], self.shown().splitlines()[:-1], "rows unchanged, hash moved")
        self.blocks_with(self.stop(line), "is not the current")

    def test_l8_a_wrong_row_count_blocks(self):
        self.base_rows()
        table = self.shown()
        self.earlier(table)
        line = self.one_line(table, self.ll.clock(self.now - 300)).replace(" · rows 3 · ", " · rows 4 · ")
        self.blocks_with(self.stop(line), "but the current table has")
        for name, bad in (("no rows N", line.replace(" · rows 4", "")),
                          ("a number of 5,000 digits", line.replace(" · rows 4 · ", " · rows " + "1" * 5000 + " · "))):
            with self.subTest(name):  # B7 on the one line: a block, never an exception that lets the stop through
                out = self.stop(bad)
                self.assertTrue(any("the table end line has no" in b and "rows N" in b for b in out["block"]), out)

    def test_l18_a_wrong_time_in_the_one_line_blocks(self):
        self.base_rows()
        table = self.shown()
        at = self.now - 300
        self.earlier(table, ts=at)
        for name, hhmm in (("a minute off", self.ll.clock(at + 60)), ("an hour off", self.ll.clock(at + 3600))):
            with self.subTest(name):
                self.blocks_with(self.stop(self.one_line(self.shown(), hhmm)), "but the earlier table was reported at")
        out = self.stop(self.one_line(self.shown(), self.ll.clock(at)))
        self.assertEqual([], out["block"], out)

    def test_l19_a_one_line_without_the_footer_is_judged(self):
        self.base_rows()
        old = self.shown().splitlines()[-1][-12:]
        self.add("wu-2", lane("wu-1"), eta=15, op="defer")
        table = self.shown()
        new = table.splitlines()[-1][-12:]
        self.assertNotEqual(old, new)
        hhmm = self.ll.clock(self.now - 300)
        self.earlier(table)
        bare = f"unchanged since {hhmm} · rows 3 · ledger "
        with self.subTest("an old hash"):
            self.blocks_with(self.stop("Report.\n\n" + bare + old), "is not the current")
        with self.subTest("the current hash"):
            out = self.stop("Report.\n\n" + bare + new)
            self.assertEqual([], out["block"], out)
        with self.subTest("no ledger: prose"):
            out = self.stop(f"I saw unchanged since {hhmm} · rows 3 earlier.\nunchanged since {hhmm} · rows 3")
            self.assertNotIn("table end line", out["unresolved"], out)
        with self.subTest("in a code block"):
            out = self.stop("```\n" + bare + old + "\n```")
            self.assertNotIn("table end line", out["unresolved"], out)
        with self.subTest("the user layer's ledger word"):
            self.layer(f"## lane-ledger\nlabel-ledger: {LEDGER_WORD}\n")
            self.blocks_with(self.stop(f"unchanged since {hhmm} · rows 3 · {LEDGER_WORD} {old}"), "is not the current")
        self.fresh()  # the marks in any letter case (B17); the hash stays lower case hex
        self.base_rows()
        old = self.shown().splitlines()[-1][-12:]
        self.add("wu-2", lane("wu-1"), eta=15, op="defer")
        table = self.shown()
        new = table.splitlines()[-1][-12:]
        self.earlier(table)
        cased = ("Unchanged since {} · rows 3 · ledger {}", "unchanged since {} · rows 3 · Ledger {}",
                 "UNCHANGED SINCE {} · rows 3 · LEDGER {}")
        for form in cased:
            with self.subTest(f"an old hash, {form[:16]}"):
                self.blocks_with(self.stop(form.format("10:00", old)), "is not the current")
            with self.subTest(f"the current hash, {form[:16]}"):
                out = self.stop(form.format(hhmm, new))
                self.assertEqual([], out["block"], out)
        for prose in ("Ledger notes: the table was unchanged since 10:00 as expected.",
                      "The Ledger is unchanged since 10:00."):
            with self.subTest(f"prose: {prose[:20]}"):
                self.assertNotIn("table end line", self.stop(prose)["unresolved"])

    def test_l20_a_table_right_above_the_one_line_is_judged(self):
        self.base_rows()
        table = self.shown()
        self.earlier(table)
        line = self.one_line(table, self.ll.clock(self.now - 300))
        head, rows = table.splitlines()[:2], [ln for ln in table.splitlines()[2:] if ln.startswith("|")]
        self.assertEqual(3, len(rows))
        five = "\n".join(head + rows + [rows[-1].replace("| 3 |", "| 4 |", 1), rows[-1].replace("| 3 |", "| 5 |", 1)])
        changed = "\n".join(head + rows[:2] + [rows[2].replace("| wu-3 |", "| wu-9 |")])
        notice = "lane check could not judge: a9999999999999999: no meta 3 min after SubagentStart"
        with self.subTest("five rows above"):
            self.blocks_with(self.stop(five + "\n" + line), "the table above the end line has 5 rows")
        with self.subTest("a row differs above"):
            self.blocks_with(self.stop(changed + "\n" + line), "the table above the end line differs from the current table")
        with self.subTest("the current rows above"):
            out = self.stop("\n".join(head + rows) + "\n" + line)
            self.assertEqual([], out["block"], out)
        with self.subTest("a notice line between"):
            self.blocks_with(self.stop(changed + "\n" + notice + "\n" + line),
                             "the table above the end line differs from the current table")
        with self.subTest("prose between: not the table above"):
            out = self.stop(changed + "\nSome prose between.\n" + line)
            self.assertFalse([b for b in out["block"] if "table above the end line" in b], out)

    def test_l9_a_state_change_without_an_event_blocks(self):
        self.base_rows()
        table = self.shown()
        self.earlier(table)
        still = self.now - 31 * 60
        os.utime(self.subagents / "agent-a1111111111111111.jsonl", (still, still))
        self.assertIn("stale: transcript still for 31 min", self.shown())
        self.blocks_with(self.stop(self.one_line(table, self.ll.clock(self.now - 300))), "a row differs")

    def test_l10_a_hand_written_unchanged_line_over_changed_rows_blocks(self):
        self.base_rows()
        self.lane("a3333333333333333", name="bg", started=self.now - 300)
        table = self.shown()
        self.assertIn("| bg | running |", table)
        self.earlier(table)
        self.lane("a3333333333333333", name="bg", started=self.now - 300, finished=True)
        self.assertIn("| bg | returned |", self.shown())
        self.blocks_with(self.stop(self.one_line(table, self.ll.clock(self.now - 300))), "a row differs")

    def test_l13_the_compared_table_context(self):
        self.base_rows()
        self.earlier(self.shown())
        out = self.stop(self.one_line(self.shown(), self.ll.clock(self.now - 300)), tasks=[])
        self.assertNotIn("table end line", out["unresolved"], out)
        self.assertFalse([b for b in out["block"] if "a row differs" in b], out)
        self.blocks_with(out, "waiting row wu-2")  # the stop context itself still judges wu-1 stale

    def test_l14_a_one_line_without_an_earlier_table_blocks(self):
        self.base_rows()
        table = self.shown()
        line = self.one_line(table, "10:00")
        for name in ("an empty transcript", "user records only", "a table in a code block", "a table out of the window"):
            with self.subTest(name):
                self.transcript.write_text("", encoding="utf-8")
                if name == "user records only":
                    self.main_records(self.user_input(self.now - 100))
                elif name == "a table in a code block":
                    self.earlier("```\n" + table + "\n```")
                elif name == "a table out of the window":
                    self.paste(self.now - 300, table)
                    self.main_records(*[self.assistant(self.now - 299 + i * 0.001, text="x" * 1000)
                                        for i in range(4300)])
                    self.main_records(self.user_input(self.now - 100))
                self.blocks_with(self.stop(line), "no earlier report")

    def test_l15_one_line_with_the_user_end_line(self):
        for footer in (USER_FOOTER, None):
            with self.subTest(footer or "the default end line"):
                self.fresh()
                if footer:
                    self.layer(f"## lane-ledger\nfooter: {footer}\n")
                self.base_rows()
                self.earlier(self.shown())
                line = self.one_line(self.shown(), self.ll.clock(self.now - 300))
                start = re.escape(footer or self.settings["footer"]).replace(re.escape("{N}"), r"\S+").replace(
                    re.escape("{HH:MM}"), r"\S+")
                self.assertRegex(line, "^" + start + r" · unchanged since \d{2}:\d{2} · rows 3 · ledger [0-9a-f]{12}$")
                self.assertEqual(line, self.ll.table_if_changed(self.ctx()).splitlines()[-1], "the command's own line")
                out = self.stop(line)
                self.assertEqual([], out["block"], out)
                self.blocks_with(self.stop(line[:-12] + "000000000000"), "is not the current")

    def test_l17_a_one_line_beside_an_old_table_blocks(self):
        hhmm = self.ll.clock(self.now - 300)
        for name in ("old table, then the line", "the line, then the old table", "current table and the line",
                     "two lines", "old table, then the current table"):
            with self.subTest(name):
                self.fresh()
                self.base_rows()
                old = self.shown()
                self.add("wu-2", lane("wu-1"), eta=15, op="defer")
                table = self.shown()
                self.assertNotEqual(old.splitlines()[-1], table.splitlines()[-1])
                self.earlier(table)
                line = self.one_line(table, hhmm)
                last = {"old table, then the line": old + "\n\n" + line,
                        "the line, then the old table": line + "\n\n" + old,
                        "current table and the line": table + "\n\n" + line,
                        "two lines": line + "\n\n" + line,
                        "old table, then the current table": old + "\n\n" + table}[name]
                out = self.stop(last)
                if name.startswith(("old table, then the line", "the line, then")):
                    self.blocks_with(out, "is not the current")
                else:
                    self.assertEqual([], out["block"], out)


# --- lean follow-up U7: `lanes return` ----------------------------------------------------------------------
CUT_MARK = "[line cut here, it continues on the next page]"


class LaneReturnTests(CliCase):
    """lean follow-up U7, contracts C, D and E."""

    @staticmethod
    def said(ts, *texts, stop="end_turn", mid=None, blocks=()):
        message = {"stop_reason": stop, "content": [*blocks, *({"type": "text", "text": t} for t in texts)]}
        if mid is not None:
            message["id"] = mid
        return {"type": "assistant", "isSidechain": True, "timestamp": iso(ts), "message": message}

    def ret(self, *args):
        return self.cli("return", *args)

    def run5(self, *args):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8",
                   CLAUDE_CODE_SESSION_ID=SID)
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8",
                              env=env, cwd=str(self.repo), timeout=5)

    def returned(self, agent_id, text, **kw):
        kw.setdefault("finished", True)
        return self.lane(agent_id, records=[self.end_turn(self.now - 30, text)], **kw)

    def assert_page(self, proc):
        self.assertEqual(0, proc.returncode, proc.stderr)
        out = proc.stdout.rstrip("\n")
        self.assertLessEqual(len(out.split("\n")), 30, out[:300])
        self.assertLessEqual(len(out), 2500)
        return out.split("\n")

    def test_r1_a_returned_lane_prints_its_last_text(self):
        self.returned("a1111111111111111", "one\ntwo\nthree", name="wu-1")
        proc = self.ret("a1111111111111111")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("one\ntwo\nthree\n", proc.stdout)

    def test_r2_a_woken_lane_prints_the_text_after_the_last_prompt(self):
        self.lane("a1111111111111111", name="wu-1",
                  records=[self.end_turn(self.now - 50, "old answer"), self.wake(self.now - 40)])
        proc = self.ret("a1111111111111111")
        self.assertEqual((5, ""), (proc.returncode, proc.stdout), proc.stderr)
        self.lane("a1111111111111111", name="wu-1", finished=True,
                  records=[self.end_turn(self.now - 50, "old answer"), self.wake(self.now - 40),
                           self.end_turn(self.now - 30, "new answer")])
        proc = self.ret("a1111111111111111")
        self.assertEqual((0, "new answer\n"), (proc.returncode, proc.stdout), proc.stderr)

    def test_r3_lines_prints_that_range(self):
        self.returned("a1111111111111111", "\n".join(f"line {i}" for i in range(1, 11)))
        proc = self.ret("a1111111111111111", "--lines", "3-5")
        self.assertEqual((0, "line 3\nline 4\nline 5\n"), (proc.returncode, proc.stdout), proc.stderr)
        self.returned("a2222222222222222", "\n".join(f"row {i}" for i in range(1, 101)))
        out = self.assert_page(self.ret("a2222222222222222", "--lines", "1-40"))
        self.assertIn("40 lines", out[0])
        self.assertIn("page 1 of 2", out[0])
        self.assertTrue(out[-2].startswith("next: ") and out[-2].endswith(" return a2222222222222222 --lines 1-40 "
                                                                          "--page 2"), out[-2])

    def test_r4_a_long_text_prints_its_head_and_the_path(self):
        path = self.returned("a1111111111111111", "\n".join(f"line {i}" for i in range(1, 32)))
        out = self.assert_page(self.ret("a1111111111111111"))
        self.assertTrue(out[0].startswith("lanes return a1111111111111111: 31 lines · "), out[0])
        self.assertIn("page 1 of 2", out[0])
        self.assertEqual(f"transcript: {path}", out[-1])

    def test_r5_a_row_name_finds_its_lane(self):
        self.add("wu-5", {"kind": "declared", "evidence": DeclaredTests.REASON}, ago=100)
        self.returned("a5555555555555555", "five", name="wu-5", started=self.now - 50)
        proc = self.ret("wu-5")
        self.assertEqual((0, "five\n"), (proc.returncode, proc.stdout), proc.stderr)

    def test_r6_a_running_lane_exits_5(self):
        self.lane("a1111111111111111", name="run", records=[self.said(self.now - 20, "working", stop="tool_use")])
        self.lane("a2222222222222222", name="woken",
                  records=[self.end_turn(self.now - 50, "first answer"), self.wake(self.now - 40)])
        for target in ("a1111111111111111", "a2222222222222222"):
            with self.subTest(target):
                proc = self.ret(target)
                self.assertEqual((5, ""), (proc.returncode, proc.stdout), proc.stderr)
                self.assertIn("not returned", proc.stderr)

    def test_r7_an_unknown_id_exits_5(self):
        self.returned("a1111111111111111", "text", name="wu-1")
        for target in ("a9999999999999999", "nobody"):
            with self.subTest(target):
                proc = self.ret(target)
                self.assertEqual((5, ""), (proc.returncode, proc.stdout))
                self.assertIn("no lane named", proc.stderr)

    def test_r8_bad_lines_exits_2(self):
        self.returned("a1111111111111111", "\n".join(f"line {i}" for i in range(1, 11)))
        for args, word in ((("--lines", "0-3"), "--lines"), (("--lines", "3-2"), "--lines"),
                           (("--lines", "5-99"), "--lines"), (("--lines", "a-b"), "--lines"), (("--lines", "3"), "--lines"),
                           (("--lines",), "--lines"), (("--page", "0"), "--page"), (("--page", "x"), "--page"),
                           (("--page", "9"), "--page")):
            with self.subTest(args):
                proc = self.ret("a1111111111111111", *args)
                self.assertEqual((2, ""), (proc.returncode, proc.stdout), proc.stderr)
                self.assertIn(word, proc.stderr)
        for args in (("--lines", "1-2"), ("--page", "1")):
            with self.subTest(args):
                self.assertEqual(0, self.ret("a1111111111111111", *args).returncode)
        self.returned("a2222222222222222", "\n".join(f"line {i}" for i in range(1, 32)))  # two pages
        with self.subTest("a page past the last of a cut text"):
            proc = self.ret("a2222222222222222", "--page", "3")
            self.assertEqual((2, ""), (proc.returncode, proc.stdout), proc.stderr)
            self.assertIn("--page", proc.stderr)
            self.assertEqual(0, self.ret("a2222222222222222", "--page", "2").returncode)
        long = "1" * 5000
        aid = "a1111111111111111"
        for args, why in ((("return",), "takes an agent id"), (("return", "--lines", "1-2"), "takes an agent id"),
                          (("return", aid, "--lines", "1-2", "--lines", "1-2"), "given twice"),
                          (("return", aid, "--page", "1", "--page", "1"), "given twice"),
                          (("return", aid, "--bogus"), "unexpected argument"),
                          (("return", aid, "--page", long), "--page"), (("return", aid, "--lines", "1-" + long), "--lines")):
            with self.subTest(args=" ".join(args)[:60]):  # contract C2, and a number of 5,000 digits
                proc = self.cli(*args)
                self.assertEqual((2, ""), (proc.returncode, proc.stdout), proc.stderr[-300:])
                self.assertIn(why, proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)

    def test_r9_a_fifo_transcript_is_not_opened(self):
        if hasattr(os, "mkfifo"):
            path = self.returned("a1111111111111111", "text")
            path.unlink()
            os.mkfifo(path)
            proc = self.run5("return", "a1111111111111111")
            self.assertEqual(8, proc.returncode, proc.stderr)
            self.assertIn(str(path), proc.stderr)
            self.returned("a2222222222222222", "meta is a fifo")
            meta = self.subagents / "agent-a2222222222222222.meta.json"
            meta.unlink()
            os.mkfifo(meta)
            proc = self.run5("return", "a2222222222222222")
            self.assertEqual((0, "meta is a fifo\n"), (proc.returncode, proc.stdout), proc.stderr)

    def test_r12_a_long_single_line_and_a_long_text_under_30_lines_stay_within_2500_characters(self):
        for aid, text, want in (("a1111111111111111", "x" * 3000, ("1 lines", "3000 characters")),
                                ("a2222222222222222", "\n".join(["y" * 400] * 10), ("10 lines", "4009 characters"))):
            with self.subTest(want):
                self.returned(aid, text)
                out = self.assert_page(self.ret(aid))
                for part in want:
                    self.assertIn(part, out[0])
        with self.subTest("a command too long for a page: the pages still end and join to the text"):
            code = ("import importlib.util\n"
                    f"s = importlib.util.spec_from_file_location('ll', {str(SCRIPT)!r})\n"
                    "m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
                    "text = 'q' * 3000 + '\\nend'\n"
                    "kw = dict(aid='a1111111111111111', command='c' * 2400, span=None, transcript='/t')\n"
                    "total = int(m.return_page(text, None, **kw).split('\\n')[0].rsplit(' of ', 1)[1])\n"
                    "joined, cut = [], False\n"
                    "for n in range(1, total + 1):\n"
                    "    body = m.return_page(text, n, **kw).split('\\n')[1:-1]\n"
                    "    if body and body[-1].startswith('next: '):\n"
                    "        body.pop()\n"
                    "    was, cut = cut, bool(body) and body[-1] == m.CUT_MARK\n"
                    "    if cut:\n"
                    "        body.pop()\n"
                    "    if was and body:\n"
                    "        joined[-1] += body.pop(0)\n"
                    "    joined += body\n"
                    "print('\\n'.join(joined) == text, total)\n")
            proc = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=5)
            self.assertEqual(0, proc.returncode, proc.stderr[-300:])
            self.assertTrue(proc.stdout.startswith("True "), proc.stdout)

    def test_r13_a_pointer_prints_as_it_is(self):
        target = self.tmp / "return.md"
        if hasattr(os, "mkfifo"):
            os.mkfifo(target)
        pointer = f"Additional instructions received: 0\nverdict line (read)\nreturn file: {target}"
        self.returned("a1111111111111111", pointer)
        proc = self.run5("return", "a1111111111111111")
        self.assertEqual((0, pointer + "\n"), (proc.returncode, proc.stdout), proc.stderr)

    def test_r14_a_plain_implementer_return_prints_as_it_is(self):
        text = "\n".join(["Additional instructions received: 0", "Changed", "scripts/a.py:3 (ran)", "Verified"]
                         + [f"check {i} -> ok, exit 0 (ran)" for i in range(19)]
                         + ["Key decision and why: none", "Order wrong or better way: none"])
        self.assertEqual(25, len(text.split("\n")))
        self.returned("a1111111111111111", text)
        proc = self.ret("a1111111111111111")
        self.assertEqual((0, text + "\n"), (proc.returncode, proc.stdout), proc.stderr)

    def follow(self, *args):
        """Every page from the first, by the command each `next:` line names; the bodies joined as contract E2 says."""
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8",
                   CLAUDE_CODE_SESSION_ID=SID)
        proc, joined, cut, pages = self.ret(*args), [], False, 0
        while True:
            out = self.assert_page(proc)
            pages += 1
            body = out[1:-1]
            nxt = body.pop() if body and body[-1].startswith("next: ") else None
            was_cut, cut = cut, bool(body) and body[-1] == CUT_MARK
            if cut:
                body.pop()
            if was_cut and body:
                joined[-1] += body.pop(0)
            joined += body
            if nxt is None:
                return "\n".join(joined), pages
            proc = subprocess.run(shlex.split(nxt[len("next: "):]), capture_output=True, text=True, encoding="utf-8",
                                  env=env, cwd=str(self.repo), timeout=60)

    def test_r15_the_rest_of_a_cut_line_is_read(self):
        text = "".join(chr(97 + i % 26) for i in range(3000)) + "\nthe line after"
        self.returned("a1111111111111111", text)
        whole, pages = self.follow("a1111111111111111")
        self.assertEqual(text, whole)
        self.assertGreaterEqual(pages, 2)
        whole, pages = self.follow("a1111111111111111", "--lines", "1-2")
        self.assertEqual(text, whole)
        with self.subTest("an agent id with a space stays one word in the next: line"):
            aid = "a-has space-1111111111"
            self.returned(aid, "".join(chr(97 + i % 26) for i in range(3000)))
            out = self.assert_page(self.ret(aid))
            self.assertTrue(out[-2].startswith("next: "), out[-2])
            self.assertEqual(["return", aid, "--page", "2"], shlex.split(out[-2][len("next: "):])[-4:])

    def test_r16_text_blocks_are_joined_and_other_blocks_left_out(self):
        self.lane("a1111111111111111", finished=True, records=[
            self.said(self.now - 40, "old", stop="tool_use", mid="m8"),
            self.said(self.now - 30, "alpha", stop="tool_use", mid="m9",
                      blocks=[{"type": "thinking", "thinking": "hidden thought", "signature": "s"}]),
            self.said(self.now - 29, "beta", mid="m9",
                      blocks=[{"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "/x/secret"}}])])
        proc = self.ret("a1111111111111111")
        self.assertEqual((0, "alpha\nbeta\n"), (proc.returncode, proc.stdout), proc.stderr)

    def test_r17_a_lane_closed_with_done_without_a_return_exits_5(self):
        self.lane("a1111111111111111", name="st", age=31 * 60,
                  records=[self.said(self.now - 31 * 60, "half way there", stop="tool_use")])
        self.event("done", "st", agent_id="a1111111111111111")
        self.assertEqual("returned", self.ctx().lanes[0]["state"], "the ledger counts it as a handled return")
        proc = self.ret("a1111111111111111")
        self.assertEqual((5, ""), (proc.returncode, proc.stdout), proc.stderr)
        self.assertIn("closed with done", proc.stderr)
        with self.subTest("a marker-only lane closed with done: D1 says not returned only"):
            self.ll.record_start(self.root, SID, "a2222222222222222", now=self.now - 600)
            self.event("done", "a2222222222222222", agent_id="a2222222222222222")
            proc = self.ret("a2222222222222222")
            self.assertEqual((5, ""), (proc.returncode, proc.stdout), proc.stderr)
            self.assertIn("not returned", proc.stderr)
            self.assertNotIn("closed with done", proc.stderr)

    def test_r18_a_wake_not_yet_in_the_transcript_exits_5(self):
        self.lane("a1111111111111111", name="wu-1", finished=True, started=self.now - 200,
                  records=[self.end_turn(self.now - 100, "old answer")])
        self.main_records({"type": "assistant", "timestamp": iso(self.now - 50), "message": {"content": [
            {"type": "tool_use", "id": "s1", "name": "SendMessage", "input": {"to": "wu-1", "message": "more"}}]}})
        proc = self.ret("a1111111111111111")
        self.assertEqual((5, ""), (proc.returncode, proc.stdout), proc.stderr)
        self.assertIn(f"woken at {self.ll.clock(self.now - 50)}", proc.stderr)
        self.assertIn("not back yet", proc.stderr)
        self.lane("a1111111111111111", name="wu-1", finished=True, started=self.now - 200,
                  records=[self.end_turn(self.now - 100, "old answer"), self.wake(self.now - 40),
                           self.end_turn(self.now - 30, "new answer")])
        proc = self.ret("a1111111111111111")
        self.assertEqual((0, "new answer\n"), (proc.returncode, proc.stdout), proc.stderr)

    def test_r19_names_that_match_several_lanes(self):
        self.lane("a1111111111111111", name="dup", started=self.now - 90)
        self.returned("a2222222222222222", "dup returned", name="dup", started=self.now - 80)
        self.returned("a3333333333333333", "by id", name="x")
        self.returned("a4444444444444444", "by name", name="a3333333333333333")
        self.returned("a5555555555555555", "old round", name="wu-9", started=self.now - 500)
        self.returned("a6666666666666666", "old wu-8", name="wu-8", started=self.now - 500)
        self.add("wu-9", {"kind": "declared", "evidence": DeclaredTests.REASON}, ago=100)
        self.add("wu-8", {"kind": "declared", "evidence": DeclaredTests.REASON}, ago=100)
        self.returned("a7777777777777777", "new wu-8", name="wu-8", started=self.now - 50)
        with self.subTest("two lanes of one name"):
            proc = self.ret("dup")
            self.assertEqual((2, ""), (proc.returncode, proc.stdout), proc.stderr)
            for aid in ("a1111111111111111", "a2222222222222222"):
                self.assertIn(aid, proc.stderr)
        with self.subTest("an agent id before a name"):
            self.assertEqual("by id\n", self.ret("a3333333333333333").stdout)
        with self.subTest("a row with no lane yet"):
            proc = self.ret("wu-9")
            self.assertEqual((5, ""), (proc.returncode, proc.stdout), proc.stderr)
            self.assertIn("has no lane yet", proc.stderr)
        with self.subTest("a row dispatched again"):
            proc = self.ret("wu-8")
            self.assertEqual((0, "new wu-8\n"), (proc.returncode, proc.stdout), proc.stderr)
        self.returned("a8888888888888888", "solo name", name="solo")
        self.returned("asolo2-0123456789abcdef", "solo prefix", name="other-name")
        self.returned("a9999999999999999", "solo description", name="other-two",
                      description="a description only one lane has")
        for target, text in (("solo", "solo name"), ("solo2", "solo prefix"),
                             ("a description only one lane has", "solo description")):
            with self.subTest(f"one lane in one step (C6): {target}"):
                proc = self.ret(target)
                self.assertEqual((0, text + "\n"), (proc.returncode, proc.stdout), proc.stderr)

    def test_r20_a_last_record_over_the_window_exits_8(self):
        """exit 8 only for a lane known to have returned; a lane with no such evidence in the window is running."""
        big = "z" * (300 * 1024)

        def tool_round(ts):  # a tool call, then a tool result larger than the window
            return [self.said(ts, stop="tool_use", blocks=[{"type": "tool_use", "id": "t1", "name": "Bash",
                                                            "input": {"command": "ls"}}]),
                    {"type": "user", "isSidechain": True, "timestamp": iso(ts + 1), "message": {"content": [
                        {"type": "tool_result", "tool_use_id": "t1", "content": big}]}}]

        def not_returned(aid):
            proc = self.ret(aid)
            self.assertEqual((5, ""), (proc.returncode, proc.stdout), proc.stderr)
            self.assertIn("not returned", proc.stderr)
            self.assertNotIn("return incomplete", proc.stderr)

        with self.subTest("(a) finished, its last record over the window"):
            path = self.lane("a1111111111111111", finished=True, records=[self.end_turn(self.now - 30, big)])
            proc = self.ret("a1111111111111111")
            self.assertEqual(8, proc.returncode, proc.stderr)
            self.assertIn(str(path), proc.stderr)
        with self.subTest("(b) a record of 250 KiB is read"):
            self.lane("a2222222222222222", finished=True, records=[self.end_turn(self.now - 30, "z" * (250 * 1024))])
            proc = self.ret("a2222222222222222")
            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertIn("page 1 of", proc.stdout.split("\n")[0])
        with self.subTest("(c) no finished key, a tool result over the window"):
            self.lane("a3333333333333333", records=tool_round(self.now - 30))
            not_returned("a3333333333333333")
        with self.subTest("(d) finished false, and woken with the same tail"):
            self.lane("a4444444444444444", finished=False, records=tool_round(self.now - 30))
            not_returned("a4444444444444444")
            self.lane("a5555555555555555", records=[self.end_turn(self.now - 60, "first answer"),
                                                     self.wake(self.now - 50), *tool_round(self.now - 30)])
            not_returned("a5555555555555555")
        with self.subTest("(e) a running teammate round over the window"):
            self.lane("amate-0123456789abcdef", name="mate0", teammate=True,
                      records=[self.said(self.now - 20 + i * 0.001, "w" * 3000, stop="tool_use") for i in range(100)])
            not_returned("amate-0123456789abcdef")
        with self.subTest("(f) a teammate with one record over the window"):
            self.lane("amate-1123456789abcdef", name="mate1", teammate=True, records=[self.end_turn(self.now - 30, big)])
            not_returned("amate-1123456789abcdef")
        with self.subTest("(g) a teammate whose end_turn is outside the window"):
            self.lane("amate-2123456789abcdef", name="mate2", teammate=True, records=[
                self.end_turn(self.now - 30, big), self.said(self.now - 20, "after", stop="tool_use")])
            not_returned("amate-2123456789abcdef")
        with self.subTest("(h) a teammate with its prompt in the window and no end_turn after it"):
            self.lane("amate-3123456789abcdef", name="mate3", teammate=True, records=[
                self.end_turn(self.now - 50, big), self.wake(self.now - 40),
                self.said(self.now - 20, "working", stop="tool_use")])
            not_returned("amate-3123456789abcdef")
        with self.subTest("(i) a teammate with its end_turn in the window"):
            self.lane("amate-4123456789abcdef", name="mate4", teammate=True,
                      records=[self.end_turn(self.now - 30, "mate text")])
            proc = self.ret("amate-4123456789abcdef")
            self.assertEqual((0, "mate text\n"), (proc.returncode, proc.stdout), proc.stderr)

    def test_r21_a_handback_return(self):
        self.lane("a1111111111111111", finished=True, records=[self.said(
            self.now - 30, stop="tool_use",
            blocks=[{"type": "tool_use", "id": "h1", "name": "SubagentHandback", "input": {"result": "x"}}])])
        proc = self.ret("a1111111111111111")
        self.assertEqual((8, ""), (proc.returncode, proc.stdout), proc.stderr)
        self.assertIn("returned through SubagentHandback", proc.stderr)
        self.assertIn(str(self.root / "returns" / SID), proc.stderr)
        self.lane("a2222222222222222", finished=True, records=[self.said(self.now - 30, "partial", stop="tool_use")])
        proc = self.ret("a2222222222222222")
        self.assertEqual(8, proc.returncode, proc.stderr)
        self.assertIn("return incomplete", proc.stderr)
        with self.subTest("an end_turn record with no text block (D6)"):
            self.lane("a3333333333333333", finished=True, records=[self.said(
                self.now - 30, blocks=[{"type": "thinking", "thinking": "only a thought", "signature": "s"}])])
            proc = self.ret("a3333333333333333")
            self.assertEqual((8, ""), (proc.returncode, proc.stdout), proc.stderr)
            self.assertIn("return incomplete", proc.stderr)


class CloseLineTests(Case):  # lanetext U0: a report line that starts with `lane-close: ` is recorded at the stop
    A, B, C, D, E = ("a1111111111111111", "a2222222222222222", "a3333333333333333", "a4444444444444444",
                     "a5555555555555555")
    ADD = 'lane-close: add docs-pass --blocker declared --evidence "waits for the review verdict file"'
    BACKTICK = "lane check: a close line holding a backtick was not read"
    NO_TURN = "lane check: close lines not read: this turn's start is not in the transcript"

    def fresh(self):
        """A new temporary home, repository and session for the next sub-case."""
        self.setUp()

    def stop(self, last="", background_tasks=(), **data):
        payload = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.repo),
                   "last_assistant_message": last, "background_tasks": list(background_tasks)}
        payload.update(data)
        return self.ll.stop_verdict(payload, root=self.root, home=self.home, settings=self.settings, now=self.now)

    def turn(self, ago=60):
        """This turn's start record, `ago` seconds before now (after the lanes' returns unless a case says else)."""
        self.main_records(self.user_input(self.now - ago))

    def returned(self, aid, name="bg", age=120, records=()):
        """A background lane, not a teammate, that started five minutes ago and returned `age` seconds ago."""
        self.lane(aid, name=name, finished=True, started=self.now - 300, age=age, records=records)

    def mate(self, aid, name="mate", records=None):
        """A teammate that started five minutes ago; by default it returned two minutes ago."""
        self.lane(aid, name=name, teammate=True, started=self.now - 300,
                  records=[self.end_turn(self.now - 120)] if records is None else records)

    def all_events(self):
        return [ev for ev, _ in self.ll.read_events(self.ledger())]

    def written(self):
        return [ev for ev in self.all_events() if ev.get("via") == "stop-text"]

    def lane_of(self, aid, **kw):
        return next(l for l in self.ctx(**kw).lanes if l["agent_id"] == aid)

    @staticmethod
    def close_blocks(out):
        return [b for b in out["block"] if b.startswith("close line")]

    @staticmethod
    def returns(out):
        return [b for b in out["block"] if b.startswith("returned lane")]

    def applicable(self, text):
        """How many lines of `text`, and of its backtick spans each set on a line of its own, close_lines reads and
        parse_close splits without a usage error."""
        n = 0
        for piece in text.splitlines() + text.split("`")[1::2]:  # each line, and each span between two backticks
            for line in self.ll.close_lines(piece):
                try:
                    self.ll.parse_close(line)
                except self.ll.Usage:
                    continue
                n += 1
        return n

    def test_close_line_done_closes_a_returned_lane(self):
        line = f"lane-close: done {self.A}"
        for label in ("1a", "1b", "1c"):
            with self.subTest(label):
                self.fresh()
                self.returned(self.A)
                self.turn()
                text = f"Report.\n\n{line}\n"
                if label != "1a":
                    self.main_records(self.assistant(self.now - 30, text=text))
                before = self.ll.ledger_hash(self.ll.read_events(self.ledger()), SID)
                out = self.stop(last="" if label == "1b" else text)
                events = self.written()
                self.assertEqual(1, len(events), events)
                self.assertIsNotNone(out["turn"])
                self.assertEqual({"op": "done", "name": "bg", "agent_id": self.A,
                                  "returned_at": self.lane_of(self.A)["returned_at"], "via": "stop-text",
                                  "turn": out["turn"], "line": line, "session": SID, "ts": self.now}, events[0])
                self.assertEqual([], out["block"])
                self.assertIn(f"lane check: recorded from the report: done bg ({self.A})", out["notices"])
                after = self.ll.ledger_hash(self.ll.read_events(self.ledger()), SID)
                self.assertEqual(after, out["hash"])
                self.assertNotEqual(before, out["hash"])

    def test_close_line_pending_keeps_a_lane_that_will_be_woken(self):
        line = f'lane-close: pending {self.A} --note "waits for its shell"'
        with self.subTest("2"):
            self.mate(self.A)
            self.turn()
            out = self.stop(last=line)
            events = self.written()
            self.assertEqual([("pending", self.A, "waits for its shell", "stop-text", line)],
                             [(e["op"], e["agent_id"], e["note"], e["via"], e["line"]) for e in events])
            self.assertEqual([], out["block"])
            self.assertEqual("pending", self.lane_of(self.A)["state"])
        with self.subTest("2b"):
            self.fresh()
            gone = (self.settings["stale-minutes"] + 1) * 60
            self.lane(self.A, name="mate", teammate=True, started=self.now - gone - 600, age=gone,
                      records=[self.end_turn(self.now - gone - 60)])
            self.event("pending", "mate", agent_id=self.A, note="waits", ago=gone, returned_at=self.now - gone - 60)
            self.assertEqual("stale", self.lane_of(self.A)["state"])
            self.turn()
            out = self.stop(last=line)
            self.assertEqual(["pending"], [e["op"] for e in self.written()])
            self.assertEqual([], self.close_blocks(out))
            self.assertEqual("pending", self.lane_of(self.A)["state"])

    def test_close_line_add_and_defer_write_waiting_rows(self):
        running = [{"id": self.A, "status": "running"}]
        with self.subTest("3"):
            self.lane(self.A, name="worker", started=self.now - 300)
            self.turn()
            out = self.stop(last='lane-close: add bench-rerun --blocker declared --evidence '
                                 '"waits for the long test run to finish"', background_tasks=running)
            events = self.written()
            self.assertEqual([("add", "bench-rerun",
                               [{"kind": "declared", "evidence": "waits for the long test run to finish"}])],
                             [(e["op"], e["name"], e["blockers"]) for e in events])
            self.assertEqual([], out["block"])
            ctx = self.ctx(at_stop=True, background_tasks=running)
            self.assertEqual("ok", self.ll.judge_row(ctx, ctx.waiting["bench-rerun"])[0])
            self.assertIn("lane check: recorded from the report: added bench-rerun (declared)", out["notices"])
        line = f'lane-close: defer bench-rerun --blocker user --evidence "{QUESTION}"'
        for label, last in (("3b", f"Report.\n\n{QUESTION}\n\n{line}\n"), ("3c", f"Report.\n\n{line}\n")):
            with self.subTest(label):
                self.fresh()
                self.lane(self.A, name="worker", started=self.now - 300)
                self.add("bench-rerun", {"kind": "user", "evidence": QUESTION}, ago=30)
                self.turn()
                out = self.stop(last=last, background_tasks=running)
                if label == "3b":
                    self.assertEqual(["defer"], [e["op"] for e in self.written()])
                    self.assertEqual([], out["block"])
                    continue
                self.assertEqual(1, len(self.all_events()), "the ledger is as it was")
                self.assertTrue(out["block"][0].startswith(
                    "close line not applied (defer bench-rerun --blocker user --evide…): no blocker holds: user: the "
                    "question is not in this turn's report"), out["block"])
                self.assertTrue(any(b.startswith("waiting row bench-rerun") for b in out["block"]), out["block"])
                self.assertIn("close line", out["unresolved"])
        with self.subTest("3d"):  # relative paths resolve from the stop input's cwd, as the command run there
            self.fresh()
            self.turn()
            log = self.repo / "logs" / "run.log"
            log.parent.mkdir()
            log.write_text("running\n", encoding="utf-8")
            outside = self.tmp / "elsewhere.txt"
            before = os.getcwd()
            self.assertNotEqual(str(self.repo), before, "the test process runs in another folder")
            out = self.stop(last=f"lane-close: add runner --blocker busy --evidence logs/run.log --files src/a.txt "
                                 f"{outside}")
            self.assertEqual(before, os.getcwd())
            self.assertEqual([(str(log), [str(self.repo / "src" / "a.txt"), str(outside)])],
                             [(e["blockers"][0]["evidence"], e["files"]) for e in self.written()])
            self.assertEqual([], out["block"])
            self.assertIn("lane check: recorded from the report: added runner (busy)", out["notices"])
            sub = self.repo / "sub"  # the session moved into a folder of the repository: the same ledger
            (sub / "logs").mkdir(parents=True)
            (sub / "logs" / "run.log").write_text("running\n", encoding="utf-8")
            self.assertEqual(self.ll.project_key(self.repo), self.ll.project_key(sub))
            out = self.stop(last="lane-close: add r --blocker busy --evidence logs/run.log", cwd=str(sub))
            self.assertEqual([str(sub / "logs" / "run.log")],
                             [e["blockers"][0]["evidence"] for e in self.written() if e["name"] == "r"])
            self.assertEqual([], out["block"])
            self.assertEqual(before, os.getcwd())

    def test_close_line_in_code_quote_backticks_or_indent_is_not_read(self):
        a = self.A
        for label, last in (("4a", f"Report.\n\n```\nlane-close: done {a}\n```\n"),
                            ("4b", f"Report.\n\n> lane-close: done {a}\n"),
                            ("4c", f"Report.\n\nlane-close: done `{a}`\n"),
                            ("4d", f"Report.\n\n    lane-close: done {a}\n"),
                            ("4e", f"Report.\n\n- lane-close: done {a}\n"),
                            ("4f", f"Report.\n\n`lane-close: done {a}`\n")):
            with self.subTest(label):
                self.fresh()
                self.returned(a)
                self.turn()
                out = self.stop(last=last)
                self.assertEqual([], self.all_events())
                self.assertEqual(1, len(self.returns(out)), out["block"])
                self.assertEqual([], self.close_blocks(out))
                self.assertEqual(1 if label == "4c" else 0, out["notices"].count(self.BACKTICK), out["notices"])
        with self.subTest("4g"):  # a quoted fence line inside a code block does not close the block
            self.fresh()
            self.returned(a)
            self.turn()
            out = self.stop(last=f"```\n> ```\nlane-close: done {a}\n```\n")
            self.assertEqual([], self.all_events())
            self.assertEqual(1, len(self.returns(out)), out["block"])
            self.assertEqual([], self.close_blocks(out))
            self.assertEqual(0, out["notices"].count(self.BACKTICK), out["notices"])
        with self.subTest("4h"):  # a fence opened inside a quote and never closed there: refused with the reason
            self.fresh()
            self.returned(a)
            self.turn()
            out = self.stop(last=f"> ```js\n> text\n\nlane-close: done {a}\n")
            self.assertEqual([], self.all_events())
            self.assertEqual([f"close line not applied (done {a}): it follows a code fence that was opened inside a "
                              f"quote and never closed, or a quoted fence line inside a code block; close that fence "
                              f"or move the line out of the block"], self.close_blocks(out))
            self.assertEqual(1, len(self.returns(out)), out["block"])
            self.assertIn("close line", out["unresolved"])
            self.fresh()  # the fence closed inside the quote: the line is read
            self.returned(a)
            self.turn()
            out = self.stop(last=f"> ```js\n> text\n> ```\n\nlane-close: done {a}\n")
            self.assertEqual(["done"], [e["op"] for e in self.written()])
            self.assertEqual([], self.close_blocks(out))
            self.fresh()  # 4g's lines: inside a fence opened on a line as written, not read and no block line
            self.returned(a)
            self.turn()
            out = self.stop(last=f"```\n> ```\nlane-close: done {a}\n```\n")
            self.assertEqual([], self.all_events())
            self.assertEqual([], self.close_blocks(out))
        with self.subTest("4i"):  # a code span over three lines: the line between its backticks is not read
            self.fresh()
            self.returned(a)
            self.turn()
            out = self.stop(last=f"Report.\n\nsee `foo\nlane-close: done {a}\nbar` end\n")
            self.assertEqual([], self.all_events())
            self.assertEqual(1, len(self.returns(out)), out["block"])
            self.assertEqual([], self.close_blocks(out))
            self.assertEqual([], [n for n in out["notices"] if "close line" in n], out["notices"])
            self.fresh()  # a backtick with no pair: the line after it is read as before
            self.returned(a)
            self.turn()
            self.stop(last=f"Report.\n\nsee `foo\nlane-close: done {a}\n")
            self.assertEqual(["done"], [e["op"] for e in self.written()])
            for last in (f"Report.\n\nsee `` foo\nlane-close: done {a}\nbar ` end\n",  # runs of other lengths
                         f"Report.\n\nsee ` foo\n\nlane-close: done {a}\nbar ` end\n"):  # a blank line between
                self.fresh()
                self.returned(a)
                self.turn()
                out = self.stop(last=last)
                self.assertEqual(["done"], [e["op"] for e in self.written()])
                self.assertEqual([], self.returns(out))
        quoted = "close line not applied (done {}): it follows a code fence that was opened inside a quote and never " \
                 "closed, or a quoted fence line inside a code block; close that fence or move the line out of the block"
        with self.subTest("4j"):  # a quoted fence line inside a code block, no fence opened in a quote
            self.fresh()
            self.returned(a)
            self.turn()
            out = self.stop(last=f"```\n> ```\n```\nlane-close: done {a}\n")
            self.assertEqual([], self.all_events())
            self.assertEqual([quoted.format(a)], self.close_blocks(out))
            self.assertIn("close line", out["unresolved"])
        with self.subTest("4k"):  # the same line applied at an earlier stop of this turn is not refused again
            self.fresh()
            self.returned(a)
            self.turn()
            first_text = f"Report.\n\nlane-close: done {a}\n"
            self.main_records(self.assistant(self.now - 30, text=first_text))
            self.stop(last=first_text)
            self.assertEqual(["done"], [e["op"] for e in self.written()])
            second_text = f"> ```js\n> text\n\nlane-close: done {a}\n"
            self.main_records(self.assistant(self.now - 20, text=second_text))
            out = self.stop(last=second_text)
            self.assertEqual([], self.close_blocks(out))
            self.assertEqual(["done"], [e["op"] for e in self.written()])
        with self.subTest("4l"):  # after a quote fence, but inside a code span over several lines: no block line
            self.fresh()
            self.returned(a)
            self.turn()
            out = self.stop(last=f"> ```js\n> text\n\nsee `foo\nlane-close: done {a}\nbar` end\n")
            self.assertEqual([], self.all_events())
            self.assertEqual([], self.close_blocks(out))
            self.assertEqual(1, len(self.returns(out)), out["block"])

    def test_close_line_names_the_full_agent_id_only(self):
        aid = "aidle-ab12cd34ef56ab78"
        for word in ("idle", "aidle", "ab12cd34ef56ab78", aid):
            with self.subTest(word):
                self.fresh()
                self.lane(aid, name="idle", finished=True, started=self.now - 300, age=120)
                self.turn()
                out = self.stop(last=f"lane-close: done {word}")
                if word == aid:  # the full agent id with its prefix is taken
                    self.assertEqual(["done"], [e["op"] for e in self.written()])
                    continue
                self.assertEqual([], self.all_events())
                self.assertIn(f"close line not applied (done {word}): a close line names the full agent id exactly as "
                              f"the lane list shows it, not a name or a part of it", out["block"])
                self.assertEqual(1, len(self.returns(out)), out["block"])
                self.assertIn("close line", out["unresolved"])

    def test_close_line_refused_on_a_running_lane_blocks_with_the_reason(self):
        running = [{"id": self.A, "status": "running"}]
        for label, last, want in (
                ("6", f"lane-close: done {self.A}",
                 f"close line not applied (done {self.A}): {self.A} is running, not returned"),
                ("6b", 'lane-close: add short-row --blocker declared --evidence "short"',
                 "close line not applied (add short-row --blocker declared --evide…): no blocker holds: declared: "
                 "shorter than 15 characters")):
            with self.subTest(label):
                self.fresh()
                self.lane(self.A, name="worker", started=self.now - 300)
                self.turn()
                out = self.stop(last=last, background_tasks=running)
                self.assertEqual([], self.all_events())
                self.assertEqual([want], out["block"])
                self.assertEqual(["close line"], out["unresolved"])

    def test_close_line_is_in_no_block_text_or_notice(self):
        texts = []
        hand = "| PR | Status | Blocked by |\n|---|---|---|\n| 12 | open | review |\n"
        # one stop with every block and notice it can give: an expired row, a return, both table problems, refused
        # lines ((T1) included), the (T2) notice, the backtick notice and a pending lane gone stale
        self.add("old-row", {"kind": "declared", "evidence": DeclaredTests.REASON},
                 ago=(self.settings["declared-minutes"] + 5) * 60)
        self.returned(self.A)
        self.returned(self.B, name="woke", age=10, records=[self.wake(self.now - 40)])
        self.mate(self.C, records=[self.end_turn(self.now - 200), self.wake(self.now - 40)])
        self.lane(self.D, name="later", finished=True, started=self.now - 7200, age=3600)
        self.event("pending", "later", agent_id=self.D, note="waits", ago=3500, returned_at=self.now - 3600)
        self.lane(self.E, name="worker", started=self.now - 300)
        self.turn()
        self.main_records(self.assistant(self.now - 50, text="Progress.\n\n" + hand))
        lines = [f"lane-close: done {self.B}", f'lane-close: pending {self.C} --note "waits"', "lane-close: done bg",
                 f"lane-close: done `{self.A}`", f"lane-close: done {self.E}", "lane-close: frobnicate x",
                 'lane-close: pending x --note "oops', 'lane-close: add short-row --blocker declared --evidence "short"',
                 'lane-close: add old-row --blocker declared --evidence "waits for the long test run"',
                 'lane-close: defer other-row --blocker declared --evidence "waits for the long test run"',
                 'lane-close: drop nothing --note "x"', 'lane-close: drop nothing --note "y"']
        out = self.stop(last="Done.\n\nremaining 30 min · done by 21:00\n\n" + "\n".join(lines) + "\n",
                        background_tasks=[{"id": self.E, "status": "running"}])
        for want in ("waiting row old-row", "returned lane bg", "ledger <hash>", "remaining-work table",
                     "returned after this turn started", "is running, not returned", "unknown verb",
                     "cannot be split", "no blocker holds", "already a row", "not a waiting row",
                     "not a row of this session", "one close line per lane or row", "full agent id",
                     "Where the ledger command cannot run"):
            self.assertIn(want, out["reason"])
        for want in ("was woken again", "holding a backtick", "pending lane later"):
            self.assertTrue(any(want in n for n in out["notices"]), (want, out["notices"]))
        texts += [out["reason"], *out["notices"]]
        # (T3): a turn start without a time
        self.fresh()
        self.returned(self.A)
        self.main_records({"type": "user", "uuid": "u-no-time", "origin": {"kind": "human"},
                           "message": {"content": "go on"}})
        out = self.stop(last=f"lane-close: done {self.A}")
        self.assertIn("no readable time", out["reason"])
        texts += [out["reason"], *out["notices"]]
        # lines past 20 and lines the ledger could not take
        self.fresh()
        self.turn()

        def full(path, event):
            raise OSError("disk full")

        original, self.ll.append_event = self.ll.append_event, full
        try:
            out = self.stop(last="\n".join(f'lane-close: add row-{i:02d} --blocker declared --evidence '
                                           f'"waits for the long test run {i}"' for i in range(21)))
        finally:
            self.ll.append_event = original
        self.assertIn("past 20", out["reason"])
        self.assertIn("could not be written", out["reason"])
        texts += [out["reason"], *out["notices"]]
        # no turn start: the notice only
        self.fresh()
        self.returned(self.A)
        out = self.stop(last=f"lane-close: done {self.A}")
        self.assertIn(self.NO_TURN, out["notices"])
        texts += [out["reason"], *out["notices"]]
        # lines applied: their notices
        self.fresh()
        self.returned(self.A)
        self.mate(self.B)
        self.add("row-x", {"kind": "declared", "evidence": DeclaredTests.REASON}, ago=30)
        self.add("row-y", {"kind": "declared", "evidence": DeclaredTests.REASON}, ago=30)
        self.turn()
        out = self.stop(last="\n".join((f"lane-close: done {self.A}", f'lane-close: pending {self.B} --note "waits"',
                                        'lane-close: add row-z --blocker declared --evidence "waits for the long run"',
                                        'lane-close: defer row-x --blocker declared --evidence "waits for the long run"',
                                        'lane-close: drop row-y --note "not needed"')))
        self.assertEqual(5, len(self.written()), out)
        texts += [out["reason"] or "", *out["notices"]]
        # a repository the user layer switches off
        self.fresh()
        (self.home / ".claude" / "devenv.local.md").write_text(f"## project-off\n{self.repo}: lane-check\n",
                                                                encoding="utf-8")
        out = self.stop(last=f"lane-close: done {self.A}")
        self.assertTrue(out["notices"] and "project-off" in out["notices"][0], out)
        texts += out["notices"]
        texts = [t for t in texts if t]
        with self.subTest("(a) every text as the last message of a stop"):
            self.fresh()
            for aid in (self.A, self.B, self.C, self.D, self.E):
                self.returned(aid, name=f"n{aid[-1]}")
            self.turn()
            self.stop(last="\n\n".join(texts))
            self.assertEqual([], self.written())
        with self.subTest("(b) every line and backtick span on a line of its own"):
            self.assertEqual(0, sum(self.applicable(t) for t in texts))
            self.assertEqual(1, self.applicable(f"write `lane-close: done {self.A}` in the report"))
            self.assertEqual(0, self.applicable("write `lane-close: ` and the same arguments"))
            self.assertEqual(0, self.applicable("`lane-close: done <agent id>`"))
        with self.subTest("7c"):  # the notice for a text read before carries no close line either
            self.fresh()
            self.returned(self.A)
            earlier = f"Report.\n\nlane-close: done {self.A}\n"
            self.main_records(self.user_input(self.now - 200), self.assistant(self.now - 150, text=earlier),
                              self.user_input(self.now - 60))
            said = [n for n in self.stop(last=earlier)["notices"] if "were not read again" in n]
            self.assertEqual(1, len(said), said)
            self.assertEqual(0, self.applicable(said[0]))
            self.assertFalse(any(ln.lstrip().startswith("lane-close: ") for ln in said[0].splitlines()))
            self.fresh()
            self.returned(self.A)
            self.turn()
            self.stop(last=said[0])
            self.assertEqual([], self.written())

    def test_close_line_in_lane_return_text_is_not_read(self):
        line = f"lane-close: done {self.A}"
        records = {
            "8a": {"type": "user", "timestamp": iso(self.now - 50),
                   "message": {"content": f'<teammate-message teammate_id="w">\n{line}\n</teammate-message>'}},
            "8b": {"type": "user", "timestamp": iso(self.now - 50),
                   "message": {"content": f"<task-notification>\n{line}\n</task-notification>"}},
            "8c": {"type": "assistant", "isSidechain": True, "timestamp": iso(self.now - 50),
                   "message": {"content": [{"type": "text", "text": line}]}},
            "8d": {"type": "user", "isMeta": True, "timestamp": iso(self.now - 50),
                   "message": {"content": [{"type": "text", "text": line}]}},
        }
        for label in ("8a", "8b", "8c", "8d", "8e"):
            with self.subTest(label):
                self.fresh()
                if label == "8e":  # the lane's own transcript
                    self.mate(self.A, records=[self.end_turn(self.now - 120, text=f"Result.\n\n{line}\n")])
                else:
                    self.returned(self.A)
                self.turn()
                if label in records:
                    rec = dict(records[label], timestamp=iso(self.now - 50))
                    self.main_records(rec)
                out = self.stop(last="Report.")
                self.assertEqual([], self.all_events())
                self.assertEqual(1, len(self.returns(out)), out["block"])

    def test_close_line_is_applied_once_per_turn(self):
        line = f"lane-close: done {self.A}"
        for label in ("9a", "9b"):
            with self.subTest(label):
                self.fresh()
                self.returned(self.A, name="one")
                self.returned(self.B, name="two")
                self.turn()
                text = f"Report.\n\n{line}\n"
                self.main_records(self.assistant(self.now - 30, text=text))
                first = self.stop(last=text)
                self.assertEqual(1, len(self.written()), "the last message is in recent twice, read once")
                self.assertEqual([f"returned lane two ({self.B})"], [b[:len(f"returned lane two ({self.B})")]
                                                                     for b in self.returns(first)])
                again = text
                if label == "9b":  # a lane block's feedback, then a report that holds the line again
                    self.main_records({"type": "user", "timestamp": iso(self.now - 20),
                                       "message": {"content": "Stop hook feedback:\n" + first["reason"]}})
                    again = f"Handled one, two is next.\n\n{line}\n"
                self.stop(last=again)
                self.assertEqual(1, len(self.written()))
        with self.subTest("9c"):  # the same line in the next turn is a new close: a teammate's second return
            self.fresh()
            self.mate(self.A, records=[self.end_turn(self.now - 250)])
            self.turn(ago=280)
            first_text = f"Report one.\n\n{line}\n"
            self.main_records(self.assistant(self.now - 240, text=first_text))
            self.stop(last=first_text)
            self.assertEqual(1, len(self.written()))
            self.now += 100  # the next turn: the lane is woken after that close and returns again
            self.lane(self.A, name="mate", teammate=True, started=self.now - 400, records=[
                self.end_turn(self.now - 350), self.wake(self.now - 60), self.end_turn(self.now - 50)])
            self.turn(ago=30)
            second_text = f"Report two.\n\n{line}\n"
            self.main_records(self.assistant(self.now - 20, text=second_text))
            out = self.stop(last=second_text)
            events = self.written()
            self.assertEqual(2, len(events), events)
            self.assertNotEqual(events[0]["turn"], events[1]["turn"])
            self.assertEqual(events[0]["line"], events[1]["line"])
            self.assertEqual([], out["block"])
        with self.subTest("9d"):  # a line skipped as applied still names its lane for one line per lane
            self.fresh()
            self.returned(self.A)
            self.turn()
            pair = f'{line}\nlane-close: pending {self.A} --note "x"\n'
            first_text = f"Report.\n\n{pair}"
            self.main_records(self.assistant(self.now - 30, text=first_text))
            first = self.stop(last=first_text)
            self.assertEqual(["done"], [e["op"] for e in self.written()])
            self.main_records({"type": "user", "timestamp": iso(self.now - 20),
                               "message": {"content": "Stop hook feedback:\n" + first["reason"]}})
            out = self.stop(last=f"Report again.\n\n{pair}")
            self.assertIn(f'close line not applied (pending {self.A} --note "x"): one close line per lane or row in '
                          f'a report', out["block"])
            self.assertEqual(["done"], [e["op"] for e in self.written()])
        with self.subTest("9e"):  # a line skipped as applied in an earlier text names nothing for a new text's line
            self.fresh()
            self.mate(self.A, records=[self.end_turn(self.now - 200)])
            self.turn(ago=90)
            first_text = f"Report.\n\n{line}\n"
            self.main_records(self.assistant(self.now - 80, text=first_text))
            self.stop(last=first_text)
            self.assertEqual(["done"], [e["op"] for e in self.written()])
            # another hook blocked that stop (no lane block feedback); the lane is woken, a new text names it again
            self.mate(self.A, records=[self.end_turn(self.now - 200), self.wake(self.now - 40)])
            second_text = f'Woke it again.\n\nlane-close: pending {self.A} --note "waits"\n'
            self.main_records(self.assistant(self.now - 30, text=second_text))
            out = self.stop(last=second_text)
            self.assertFalse(any("one close line per lane or row in a report" in b for b in out["block"]), out["block"])
            self.assertIn(f'lane check: close line not applied (pending {self.A} --note "waits"): {self.A} was woken '
                          f'again after this turn started and is running; nothing was recorded for it', out["notices"])
            self.assertEqual(["done"], [e["op"] for e in self.written()])

    def test_close_line_is_written_after_the_end_line_is_compared(self):
        self.returned(self.A)
        self.turn()
        before = self.ll.ledger_hash(self.ll.read_events(self.ledger()), SID)
        table = self.ll.render_table(self.ctx())
        self.assertIn(f"ledger {before}", table)
        out = self.stop(last=f"Report.\n\n{table}\n\nlane-close: done {self.A}\n")
        self.assertEqual(1, len(self.written()))
        self.assertEqual([], out["block"])
        self.assertNotIn("table end line", out["unresolved"])
        after = self.ll.ledger_hash(self.ll.read_events(self.ledger()), SID)
        self.assertEqual(after, out["hash"])
        self.assertNotEqual(before, after)
        with self.subTest("10b"):
            out = self.stop(last=f"Report.\n\n{table}\n")
            self.assertIn(f"the table end line's ledger {before} is not the current {after}", "\n".join(out["block"]))
            self.assertEqual(1, len(self.written()))

    def test_close_line_is_not_read_for_a_subagent_or_a_switched_off_repository(self):
        for label in ("12a", "12b", "12c", "12d"):
            with self.subTest(label):
                self.fresh()
                self.returned(self.A)
                self.turn()
                data = {}
                if label == "12a":
                    data["agent_id"] = self.B
                elif label == "12b":
                    data["transcript_path"] = str(self.subagents / f"agent-{self.A}.jsonl")
                elif label == "12c":
                    (self.home / ".claude" / "devenv.local.md").write_text(
                        f"## project-off\n{self.repo}: lane-check\n", encoding="utf-8")
                else:
                    self.settings = dict(self.settings, off=True)
                out = self.stop(last=f"lane-close: done {self.A}", **data)
                self.assertFalse(out["active"])
                self.assertFalse(self.ledger().exists())
                if label == "12c":
                    self.assertEqual(1, len(out["notices"]), out)
                    self.assertIn("project-off", out["notices"][0])

    def test_close_line_in_an_earlier_text_of_the_turn_is_read(self):
        line = f"lane-close: done {self.A}"
        tool = {"type": "assistant", "timestamp": iso(self.now - 40), "message": {"content": [
            {"type": "tool_use", "name": "Read", "input": {"file_path": "notes.txt"}}]}}
        with self.subTest("13"):
            self.returned(self.A)
            self.turn()
            self.main_records(self.assistant(self.now - 50, text=f"Handled it.\n\n{line}\n"), tool,
                              self.assistant(self.now - 30, text="All done."))
            out = self.stop(last="All done.")
            self.assertEqual(["done"], [e["op"] for e in self.written()])
            self.assertEqual([], out["block"])
        with self.subTest("13b"):
            self.fresh()
            self.returned(self.A)
            self.turn()
            self.main_records(self.assistant(self.now - 50, text=f"Handled it.\n\n{line}\n"),
                              {"type": "user", "timestamp": iso(self.now - 40), "message": {
                                  "content": "Stop hook feedback:\n[devenv] lane check: 1 problem(s) before this turn "
                                             "can end"}})
            out = self.stop(last="All done.")
            self.assertEqual([], self.all_events())
            self.assertEqual(1, len(self.returns(out)), out["block"])
        earlier = f"Report.\n\n{line}\n"
        for label in ("13c", "13d", "13e"):
            with self.subTest(label):
                self.fresh()
                self.returned(self.A)
                self.main_records(self.user_input(self.now - 200), self.assistant(self.now - 150, text=earlier),
                                  self.user_input(self.now - 60))
                if label == "13d":
                    self.main_records(dict(tool))
                out = self.stop(last=f"Handled it now.\n\n{line}\n" if label == "13e" else earlier)
                if label == "13e":
                    self.assertEqual(["done"], [e["op"] for e in self.written()])
                    continue
                self.assertEqual([], self.all_events())
                self.assertEqual(1, len(self.returns(out)), out["block"])
        with self.subTest("13f"):  # the text before this turn's lane block, sent again by a stop without text
            self.fresh()
            running = [{"id": self.A, "status": "running"}]
            self.lane(self.A, name="worker", started=self.now - 300)
            self.turn()
            text = f"Report.\n\n{line}\n"
            self.main_records(self.assistant(self.now - 50, text=text))
            first = self.stop(last=text, background_tasks=running)
            self.assertIn(f"close line not applied (done {self.A}): {self.A} is running, not returned", first["block"])
            self.main_records({"type": "user", "timestamp": iso(self.now - 40),
                               "message": {"content": "Stop hook feedback:\n" + first["reason"]}},
                              self.assistant(self.now - 30))
            self.returned(self.A)  # it returned in between
            out = self.stop(last=text)
            self.assertEqual([], self.all_events())
            self.assertEqual(1, len(self.returns(out)), out["block"])
            self.assertEqual([], self.close_blocks(out))
        again = ("lane check: close lines in the last message were not read again: an earlier stop already read that "
                 "text (to write a close line again, change the text of the report)")
        with self.subTest("13g"):  # 13f with blank lines around the text sent again: not read, and said so
            self.fresh()
            running = [{"id": self.A, "status": "running"}]
            self.lane(self.A, name="worker", started=self.now - 300)
            self.turn()
            text = f"Report.\n\n{line}\n"
            self.main_records(self.assistant(self.now - 50, text=text))
            first = self.stop(last=text, background_tasks=running)
            self.main_records({"type": "user", "timestamp": iso(self.now - 40),
                               "message": {"content": "Stop hook feedback:\n" + first["reason"]}},
                              self.assistant(self.now - 30))
            self.returned(self.A)
            out = self.stop(last=f"\n{text}\n")
            self.assertEqual([], self.all_events())
            self.assertEqual(1, len(self.returns(out)), out["block"])
            self.assertEqual([], self.close_blocks(out))
            self.assertIn(again, out["notices"])
        with self.subTest("13h"):  # 13c: an earlier turn's text sent again gets the same notice
            self.fresh()
            self.returned(self.A)
            self.main_records(self.user_input(self.now - 200), self.assistant(self.now - 150, text=earlier),
                              self.user_input(self.now - 60))
            out = self.stop(last=earlier)
            self.assertEqual([], self.all_events())
            self.assertEqual(1, len(self.returns(out)), out["block"])
            self.assertIn(again, out["notices"])
        with self.subTest("13i"):  # a text left out whose only close line holds a backtick: no notice at all
            self.fresh()
            self.returned(self.A)
            ticked = f"Report.\n\nlane-close: done `{self.A}`\n"
            self.main_records(self.user_input(self.now - 200), self.assistant(self.now - 150, text=ticked),
                              self.user_input(self.now - 60))
            out = self.stop(last=ticked)
            self.assertEqual([], self.all_events())
            self.assertFalse(any("were not read again" in n for n in out["notices"]), out["notices"])
            self.assertFalse(any("holding a backtick" in n for n in out["notices"]), out["notices"])

    def test_close_line_turns_the_lane_check_on(self):
        with self.subTest("14"):
            self.turn()
            out = self.stop(last=self.ADD)
            self.assertTrue(out["active"])
            self.assertEqual(["add"], [e["op"] for e in self.written()])
            self.assertEqual([], out["block"])
        for label in ("14b", "14c"):
            with self.subTest(label):
                self.fresh()
                self.turn()
                if label == "14c":
                    self.main_records(self.assistant(self.now - 30, text=f"Report.\n\n{self.ADD}\n"))
                out = self.stop(last=f"Report.\n\n```\n{self.ADD}\n```\n" if label == "14b" else "Done.")
                self.assertFalse(out["active"])
                self.assertFalse((self.root / "lanes").exists())

    def test_close_line_grammar_by_verb(self):
        with self.subTest("15a"):
            self.add("bench-rerun", {"kind": "declared", "evidence": DeclaredTests.REASON}, ago=30)
            self.turn()
            out = self.stop(last='lane-close: drop bench-rerun --note "not needed any more"')
            self.assertEqual([("drop", "bench-rerun", "not needed any more")],
                             [(e["op"], e["name"], e["note"]) for e in self.written()])
            self.assertIn("lane check: recorded from the report: dropped bench-rerun", out["notices"])
        for verb in ("baseline", "table", "check", "watch", "return"):
            with self.subTest("15b", verb=verb):
                self.fresh()
                self.turn()
                out = self.stop(last=f"lane-close: {verb}")
                self.assertEqual([f"close line not applied ({verb}): unknown verb {verb!r}; a close line is done, "
                                  f"pending, add, defer or drop"], out["block"])
                self.assertEqual([], self.all_events())
        with self.subTest("15c"):
            self.fresh()
            self.returned(self.A)
            self.turn()
            out = self.stop(last=f"lane-close:done {self.A}\nLane-Close: done {self.A}\nlane-close: \n")
            self.assertEqual([], self.all_events())
            self.assertEqual([], self.close_blocks(out))
        with self.subTest("15d"):
            self.fresh()
            self.turn()
            out = self.stop(last='lane-close: pending X --note "oops')
            self.assertEqual(1, len(out["block"]), out["block"])
            self.assertTrue(out["block"][0].startswith(
                'close line not applied (pending X --note "oops): the line cannot be split into words ('), out["block"])
        with self.subTest("15e"):
            self.fresh()
            self.turn()
            out = self.stop(last="\n".join(f'lane-close: add row-{i:02d} --blocker declared --evidence '
                                           f'"waits for the long test run {i}"' for i in range(21)))
            self.assertEqual([f"row-{i:02d}" for i in range(20)], [e["name"] for e in self.written()])
            self.assertEqual(["close lines past 20 in this report were not read"], out["block"])
            self.assertEqual(["close line"], out["unresolved"])
        with self.subTest("15f"):
            self.fresh()
            self.returned(self.A)
            self.turn()
            out = self.stop(last=f'lane-close: done {self.A}\nlane-close: pending {self.A} --note "waits"')
            self.assertEqual(["done"], [e["op"] for e in self.written()])
            self.assertEqual([f'close line not applied (pending {self.A} --note "waits"): one close line per lane or '
                              f'row in a report'], out["block"])
        with self.subTest("15g"):
            self.fresh()
            self.turn()
            out = self.stop(last='lane-close: add a-row --blocker declared --evidence "waits for the long test run"\n'
                                 'lane-close: defer a-row --blocker declared --evidence "waits for the long test run"')
            self.assertEqual(["add"], [e["op"] for e in self.written()])
            self.assertEqual(1, len(out["block"]), out["block"])
            self.assertTrue(out["block"][0].endswith("): one close line per lane or row in a report"), out["block"])
        with self.subTest("15h"):
            self.fresh()
            self.turn()

            def full(path, event):
                raise OSError("disk full")

            original, self.ll.append_event = self.ll.append_event, full
            try:
                out = self.stop(last=self.ADD)
            finally:
                self.ll.append_event = original
            self.assertEqual(["close line not applied (add docs-pass --blocker declared --evide…): the ledger could "
                              "not be written (disk full)"], out["block"])
            self.assertEqual(["close line"], out["unresolved"])
            self.assertEqual([], self.all_events())
        with self.subTest("15i"):
            self.fresh()
            self.returned(self.A)
            out = self.stop(last=f"lane-close: done {self.A}\n{self.ADD}")
            self.assertEqual([], self.all_events())
            self.assertIn(self.NO_TURN, out["notices"])
            self.assertEqual([], self.close_blocks(out))
            self.assertEqual(1, len(self.returns(out)), out["block"])
        with self.subTest("15j"):
            self.fresh()
            self.returned(self.A)
            self.turn()
            out = self.stop(last=f"lane-close: done {self.A} (handled)")
            self.assertEqual([f"close line not applied (done {self.A} (handled)): done takes one lane"],
                             self.close_blocks(out))
            self.assertEqual([], self.all_events())
        late = "returned after this turn started, so this report cannot have handled it"
        with self.subTest("15k"):  # woken after the turn started (now - 60) and returned after the wake: (T1)
            self.fresh()
            self.returned(self.A, name="woke", age=10, records=[self.wake(self.now - 40)])
            self.mate(self.B, records=[self.end_turn(self.now - 200), self.wake(self.now - 40),
                                       self.end_turn(self.now - 10)])
            self.turn()
            out = self.stop(last=f'lane-close: done {self.A}\nlane-close: pending {self.B} --note "waits"')
            self.assertEqual([], self.all_events())
            self.assertIn(f"close line not applied (done {self.A}): {self.A} {late}", out["block"])
            self.assertIn(f'close line not applied (pending {self.B} --note "waits"): {self.B} {late}', out["block"])
            self.assertEqual(2, len(self.returns(out)), out["block"])
            self.assertIn("close line", out["unresolved"])
        with self.subTest("15k3"):  # woken in this turn, its meta written before the wake: the return seen before
            self.fresh()
            self.returned(self.A, age=120, records=[self.wake(self.now - 40)])
            self.turn()
            out = self.stop(last=f"lane-close: done {self.A}")
            self.assertEqual(["done"], [e["op"] for e in self.written()])
            self.assertEqual([], out["block"])
        with self.subTest("15l"):  # woken before the turn started, returned after it: the state check takes it
            self.fresh()
            self.mate(self.A, records=[self.end_turn(self.now - 10)])
            self.returned(self.B, name="late", age=10)
            self.turn()
            out = self.stop(last=f"lane-close: done {self.A}\nlane-close: done {self.B}")
            events = self.written()
            self.assertEqual({self.A: self.lane_of(self.A)["returned_at"], self.B: self.lane_of(self.B)["returned_at"]},
                             {e["agent_id"]: e["returned_at"] for e in events})
            self.assertEqual(2, len(events))
            self.assertEqual([], out["block"])
        woken = "was woken again after this turn started and is running; nothing was recorded for it"
        with self.subTest("15m"):  # woken after the turn started and running: (T2), a notice only
            self.fresh()
            for aid, name in ((self.A, "mate"), (self.B, "mate2")):
                self.mate(aid, name=name, records=[self.end_turn(self.now - 200), self.wake(self.now - 40)])
            self.turn()
            out = self.stop(last=f'lane-close: pending {self.A} --note "waits for the wake"\n'
                                 f'lane-close: done {self.B}')
            self.assertEqual([], self.all_events())
            self.assertEqual([], self.close_blocks(out))
            self.assertNotIn("close line", out["unresolved"])
            self.assertIn(f'lane check: close line not applied (pending {self.A} --note "waits …): {self.A} {woken}',
                          out["notices"])
            self.assertIn(f"lane check: close line not applied (done {self.B}): {self.B} {woken}", out["notices"])
        with self.subTest("15n"):  # running lanes outside (T1) and (T2): the state check refuses them
            self.fresh()
            self.mate(self.A, name="early", records=[self.end_turn(self.now - 200), self.wake(self.now - 90)])
            self.lane(self.B, name="new", teammate=True, started=self.now - 30)
            self.mate(self.C, name="busy", records=[])
            self.turn()
            out = self.stop(last="\n".join(f"lane-close: done {aid}" for aid in (self.A, self.B, self.C)))
            for aid in (self.A, self.B, self.C):
                self.assertIn(f"close line not applied (done {aid}): {aid} is running, not returned", out["block"])
            self.assertFalse(any("was woken again" in n for n in out["notices"]), out["notices"])
            self.assertEqual([], self.all_events())
        with self.subTest("15o"):  # a turn start without a time: (T3) refuses done, an add line is read
            self.fresh()
            self.returned(self.A)
            self.main_records({"type": "user", "uuid": "u-no-time", "origin": {"kind": "human"},
                               "message": {"content": "go on"}})
            out = self.stop(last=f"lane-close: done {self.A}\n{self.ADD}")
            self.assertEqual(["add"], [e["op"] for e in self.written()])
            self.assertIn(f"close line not applied (done {self.A}): this turn's start has no readable time in the "
                          f"transcript", out["block"])
            self.assertEqual(1, len(self.returns(out)), out["block"])
        with self.subTest("15p"):  # the ledger is not read again after the stop wrote
            self.fresh()
            self.returned(self.A, name="one")
            self.returned(self.B, name="two")
            self.turn()
            original, calls = self.ll.read_events, []

            def flaky(path, damaged=None):
                calls.append(path)
                if len(calls) > 1:
                    raise OSError("unreadable")
                return original(path, damaged)

            self.ll.read_events = flaky
            try:
                out = self.stop(last=f"lane-close: done {self.A}")
            finally:
                self.ll.read_events = original
            self.assertIn(f"lane check: recorded from the report: done one ({self.A})", out["notices"])
            self.assertEqual([f"two ({self.B})"], [b[len("returned lane "):len("returned lane ") + len(f"two ({self.B})")]
                                                   for b in self.returns(out)])
            self.assertEqual(1, len(self.written()))
            self.assertEqual(self.ll.ledger_hash(self.ll.read_events(self.ledger()), SID), out["hash"])
        with self.subTest("15q"):  # the turn start more than MAIN_TAIL_BYTES back
            self.fresh()
            self.returned(self.A)
            self.turn()
            self.main_records(self.assistant(self.now - 50, text="x" * (self.ll.MAIN_TAIL_BYTES + 512 * 1024)))
            out = self.stop(last=f"lane-close: done {self.A}")
            self.assertEqual(["done"], [e["op"] for e in self.written()])
            self.assertEqual([], out["block"])
        big = [{"type": "assistant", "isSidechain": True, "timestamp": iso(self.now - t), "message": {
            "stop_reason": "tool_use", "content": [{"type": "text", "text": "x" * (self.ll.TAIL_BYTES // 2 + 1024)}]}}
               for t in (30, 20)]  # together past the lane transcript tail: the wake is outside it
        with self.subTest("15r"):  # woken in this turn with its wake past the tail, returned since: (T1)
            self.fresh()
            self.returned(self.A, name="woke", age=10, records=[self.wake(self.now - 40), *big])
            self.mate(self.B, records=[self.end_turn(self.now - 200), self.wake(self.now - 40), *big,
                                       self.end_turn(self.now - 10)])
            self.turn()
            out = self.stop(last=f'lane-close: done {self.A}\nlane-close: pending {self.B} --note "waits"')
            self.assertEqual([], self.all_events())
            self.assertIn(f"close line not applied (done {self.A}): {self.A} {late}", out["block"])
            self.assertIn(f'close line not applied (pending {self.B} --note "waits"): {self.B} {late}', out["block"])
            self.assertEqual(2, len(self.returns(out)), out["block"])
            self.assertIn("close line", out["unresolved"])
        with self.subTest("15s"):  # woken in this turn with its wake past the tail, still running: (T2)
            self.fresh()
            for aid, name in ((self.A, "mate"), (self.B, "mate2")):
                self.mate(aid, name=name, records=[self.end_turn(self.now - 200), self.wake(self.now - 40), *big])
            self.turn()
            out = self.stop(last=f'lane-close: pending {self.A} --note "waits for the wake"\n'
                                 f'lane-close: done {self.B}')
            self.assertEqual([], self.all_events())
            self.assertEqual([], self.close_blocks(out))
            self.assertNotIn("close line", out["unresolved"])
            self.assertIn(f'lane check: close line not applied (pending {self.A} --note "waits …): {self.A} {woken}',
                          out["notices"])
            self.assertIn(f"lane check: close line not applied (done {self.B}): {self.B} {woken}", out["notices"])
        with self.subTest("15t"):  # an error while one line is judged blocks that line, not the whole stop
            self.fresh()
            self.returned(self.A)
            self.turn()

            def boom(*args, **kwargs):
                raise ValueError("boom")

            original, self.ll.row_check = self.ll.row_check, boom
            try:
                out = self.stop(last=f"{self.ADD}\nlane-close: done {self.A}")
            finally:
                self.ll.row_check = original
            self.assertIn("close line not applied (add docs-pass --blocker declared --evide…): the line could not be "
                          "judged (boom)", out["block"])
            self.assertIn("close line", out["unresolved"])
            self.assertEqual(["done"], [e["op"] for e in self.written()])
            self.assertIn(f"lane check: recorded from the report: done bg ({self.A})", out["notices"])
            self.assertEqual([], self.returns(out))
            self.fresh()  # the verdict's input: a NUL in a busy log path, where os.path.realpath raises ValueError
            nul = f"{self.tmp}/a\x00b.log"
            try:
                os.path.realpath(nul)
                said = None  # this Python does not raise: the replaced row_check above is the case
            except ValueError as exc:
                said = str(exc)  # its wording differs between Python versions
            if said is not None:
                self.returned(self.A)
                self.turn()
                out = self.stop(last=f"lane-close: add nul-row --blocker busy --evidence {nul}\n"
                                     f"lane-close: done {self.A}")
                self.assertTrue(any(b.startswith("close line not applied (add nul-row --blocker busy --evidence")
                                    and b.endswith(f"): the line could not be judged ({said})")
                                    for b in out["block"]), out["block"])
                self.assertEqual(["done"], [e["op"] for e in self.written()])

        def large(*ages):  # lane transcript records that together pass TAIL_BYTES, no prompt among them
            return [{"type": "assistant", "isSidechain": True, "timestamp": iso(self.now - age), "message": {
                "stop_reason": "tool_use", "content": [{"type": "text", "text": "x" * (self.ll.TAIL_BYTES // 2 + 1024)}]}}
                for age in ages]

        def sizes_read(path, last):  # the window sizes the stop asks of `path`'s tail
            original, asked = self.ll.tail_window, []

            def counting(where, size):
                asked.append((Path(where), size))
                return original(where, size)

            self.ll.tail_window = counting
            try:
                out = self.stop(last=last)
            finally:
                self.ll.tail_window = original
            return out, [size for where, size in asked if where == Path(path)]

        with self.subTest("15u"):  # never woken, a transcript past the tail: read back to this turn's start only
            self.fresh()
            path = self.lane(self.A, name="bg", finished=True, started=self.now - 300, age=120,
                             records=large(250, 240, 230))
            self.turn()
            out, sizes = sizes_read(path, f"lane-close: done {self.A}")
            self.assertEqual(["done"], [e["op"] for e in self.written()])
            self.assertEqual([], out["block"])
            self.assertLessEqual(max(sizes, default=0), self.ll.TAIL_BYTES, sizes)
        with self.subTest("15v"):  # started in this turn: its wake is never read
            self.fresh()
            path = self.lane(self.B, name="new", finished=True, started=self.now - 30, age=10, records=large(25, 20))
            self.turn()
            out, sizes = sizes_read(path, f"lane-close: done {self.B}")
            self.assertEqual(["done"], [e["op"] for e in self.written()])
            self.assertEqual([], out["block"])
            self.assertLessEqual(max(sizes, default=0), self.ll.TAIL_BYTES, sizes)
        with self.subTest("15w"):  # an error of any kind while one line is written blocks that line only
            self.fresh()
            self.returned(self.A)
            self.turn()
            original = self.ll.append_event

            def refuse_add(path, event):
                if event.get("op") == "add":
                    raise ValueError("boom")
                return original(path, event)

            self.ll.append_event = refuse_add
            try:
                out = self.stop(last=f"{self.ADD}\nlane-close: done {self.A}")
            finally:
                self.ll.append_event = original
            self.assertIn("close line not applied (add docs-pass --blocker declared --evide…): the ledger could not be "
                          "written (boom)", out["block"])
            self.assertIn("close line", out["unresolved"])
            self.assertEqual(["done"], [e["op"] for e in self.written()])
            self.assertIn(f"lane check: recorded from the report: done bg ({self.A})", out["notices"])
            self.assertEqual([], self.returns(out))
            self.fresh()  # the verdict's input: an unpaired surrogate passes the judgment and fails to encode
            self.returned(self.A)
            self.turn()
            out = self.stop(last='lane-close: add sur-row --blocker declared --evidence "waits for the long test run '
                                 '\ud800"\n' f"lane-close: done {self.A}")
            self.assertTrue(any(b.startswith("close line not applied (add sur-row --blocker declared --evidenc")
                                and "): the ledger could not be written (" in b for b in out["block"]), out["block"])
            self.assertEqual(["done"], [e["op"] for e in self.written()])
            self.assertEqual([], self.returns(out))
        with self.subTest("15x"):  # a skipped line whose target cannot be resolved names nothing; the stop goes on
            from unittest import mock
            self.fresh()
            self.returned(self.A)
            self.turn()
            log = self.repo / "logs" / "run.log"
            log.parent.mkdir()
            log.write_text("running\n", encoding="utf-8")
            add = "lane-close: add runner --blocker busy --evidence logs/run.log"
            self.stop(last=add)
            self.assertEqual(["add"], [e["op"] for e in self.written()])
            with mock.patch("os.getcwd", side_effect=FileNotFoundError("gone")):  # the working folder was removed
                out = self.stop(last=f"{add}\nlane-close: done {self.A}")
            self.assertEqual(["add", "done"], [e["op"] for e in self.written()])
            self.assertEqual([], self.close_blocks(out))
            self.assertFalse(any("runner" in n for n in out["notices"]), out["notices"])
            self.assertIn(f"lane check: recorded from the report: done bg ({self.A})", out["notices"])
        with self.subTest("15y"):  # no turn start, a line after a quote fence only: the notice still says so
            self.fresh()
            self.returned(self.A)
            self.event("done", "bg", agent_id=self.A)
            out = self.stop(last=f"> ```js\n> text\n\nlane-close: done {self.A}\n")
            self.assertIn(self.NO_TURN, out["notices"])
            self.assertEqual([], out["block"])
            self.assertEqual([], self.written())
        with self.subTest("15z"):  # a refused line whose text UTF-8 cannot write
            self.fresh()
            self.returned(self.A)
            self.turn()
            out = self.stop(last=f"lane-close: done {self.A} \ud800")
            for text in [*out["block"], *out["notices"], *out["unresolved"], out["reason"] or ""]:
                text.encode("utf-8")
            self.assertTrue(any(b.startswith("close line not applied (") for b in out["block"]), out["block"])

    def test_close_line_start_key_matches_turn_facts(self):
        for label in ("26a", "26b"):
            with self.subTest(label):
                self.fresh()
                rec = self.user_input(self.now - 60, text="start the long run")
                if label == "26a":
                    rec["uuid"] = "u-26a"
                self.main_records(rec)
                key = self.ll.turn_facts(self.transcript, None)["key"]
                self.assertEqual(key, self.ll.start_key(rec))
                if label == "26b":  # no uuid: the time and a piece of the text's hash
                    self.assertRegex(key, r":[0-9a-f]{12}$")


class IdleCheckTests(Case):  # idlecheck U1: a background run with no running lane and no waiting row blocks the stop
    SHELL = {"id": "bsdvcikyj", "type": "shell", "status": "running", "description": "Start 900-second sleep in background",
             "command": "sleep 900"}
    MATE = {"id": "tabc", "type": "teammate", "status": "running", "description": "wu-3"}
    MONITOR = {"id": "m1", "type": "monitor", "status": "running"}
    SIG, LATE, WORKER = "a1111111111111111", "a2222222222222222", "a4444444444444444"
    IDLE = "main idle: "
    HEAD = "lane check: idle: "
    OFF = ("lane check: idle: off for this repository (## project-off lane-idle); the end of a turn is not blocked for "
           "a background run with no lane and no waiting row")
    STOPPED = ("; when the user told you to stop or the turn waits for an answer, start no lane and only record the "
               "waiting row with --blocker user")

    def fresh(self):
        """A new temporary home, repository and session for the next sub-case."""
        self.setUp()

    def shared(self, *pairs):
        """The words an idle line adds for teammate lanes left out because their description is shared."""
        cmd = self.ll.lanes_command(self.home)
        names = ", ".join(f"{name} ({aid})" for name, aid in pairs)
        return (f"; teammate lane(s) {names} not counted: the description is shared, so a running entry cannot tell "
                f"them apart (to wait for one: `{cmd} add <name> --blocker lane --evidence <agent id>`)")

    def two_mates(self):  # case 9c: two working teammates with the description of the one entry
        self.signal()
        for aid, name in ((self.WORKER, "mate"), ("a6666666666666666", "mate2")):
            self.lane(aid, name=name, description="wu-3", teammate=True, started=self.now - 300)
        return self.stop(tasks=[self.SHELL, self.MATE])

    def unknown_with_run(self):  # sub-case i20c: an unknown type next to a running shell, and a record
        self.signal()
        self.add("wait-run", {"kind": "declared", "evidence": "waits for the long test run to finish"})
        return self.stop(tasks=[self.SHELL, self.MONITOR])

    def stop(self, last="", tasks=(SHELL,), **data):
        """A Stop input like CloseLineTests.stop; `tasks` None leaves the background_tasks key out."""
        payload = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.repo),
                   "last_assistant_message": last}
        if tasks is not None:
            payload["background_tasks"] = [dict(t) for t in tasks]
        payload.update(data)
        return self.ll.stop_verdict(payload, root=self.root, home=self.home, settings=self.settings, now=self.now)

    def signal(self):
        """The lane check on and no return left to handle: a lane that returned two minutes ago, marked done."""
        self.lane(self.SIG, name="sig", finished=True, started=self.now - 300, age=120)
        self.event("done", "sig", agent_id=self.SIG, returned_at=self.now - 120)

    def late(self):
        """A background lane that returned two minutes ago, not marked done."""
        self.lane(self.LATE, name="late", finished=True, started=self.now - 300, age=120)

    def resting_mate(self):
        """A teammate with the description wu-3 that returned two minutes ago, its return marked done."""
        self.lane(self.WORKER, name="mate", description="wu-3", teammate=True, started=self.now - 300,
                  records=[self.end_turn(self.now - 120)])
        self.event("done", "mate", agent_id=self.WORKER, returned_at=self.now - 120)

    def other_lane(self, agent_id, **kw):
        """A lane kept in another session folder of the project (OtherSessionLaneTests.other_lane)."""
        folder = self.project / OTHER / "subagents"
        folder.mkdir(parents=True, exist_ok=True)
        saved, self.subagents = self.subagents, folder
        try:
            return self.lane(agent_id, **kw)
        finally:
            self.subagents = saved

    @staticmethod
    def shell(aid, command):
        return {"id": aid, "type": "shell", "status": "running", "command": command}

    def idle_line(self, runs, verb):
        cmd = self.ll.lanes_command(self.home)
        return (f"main idle: {runs} {verb} running, no lane is running, and the ledger has no waiting row; dispatch a "
                f"lane for work that does not need its result, or record what waits for it: `{cmd} add <name> "
                f"--blocker <kind> --evidence <...>` (a row that waits for the run: `{cmd} add <name> --blocker run "
                f"--evidence <run id>`; a lane that waits for it: `{cmd} pending <agent id> --note "
                f"\"<why>\"`); where the command cannot run, write `lane-close: ` and the same arguments on a line of "
                f"its own{self.STOPPED}")

    def idles(self, out):
        return [b for b in out["block"] if b.startswith(self.IDLE)]

    def idle_notices(self, out):
        return [n for n in out["notices"] if n.startswith(self.HEAD)]

    def lane_state(self, aid, tasks):
        ctx = self.ctx(at_stop=True, background_tasks=[dict(t) for t in tasks])
        return next(l for l in ctx.lanes if l["agent_id"] == aid)["state"]

    def written(self):
        return [ev for ev, _ in self.ll.read_events(self.ledger()) if ev.get("via") == "stop-text"]

    def applicable(self, text):
        """How many lines of `text`, and of its backtick spans each set on a line of its own, close_lines reads and
        parse_close splits without a usage error (CloseLineTests.applicable)."""
        n = 0
        for piece in text.splitlines() + text.split("`")[1::2]:  # each line, and each span between two backticks
            for line in self.ll.close_lines(piece):
                try:
                    self.ll.parse_close(line)
                except self.ll.Usage:
                    continue
                n += 1
        return n

    # --- the stops of the cases that give a text (case 21 reads them again) -----------------------------------
    def one_run(self):  # case 1a
        self.signal()
        return self.stop()

    def four_runs(self):  # case 18a
        self.signal()
        return self.stop(tasks=[self.shell("b1", "sleep 900"), self.shell("b2", "pytest -q tests/test_lane_ledger.py"),
                                {"id": "b3", "type": "shell", "status": "running", "description": "run tests"},
                                self.shell("b4", "sleep 60")])

    def stale_lane(self, age=300):  # case 8 (and 9b with age 1860)
        self.signal()
        self.lane("a5555555555555555", name="slow", started=self.now - 3600, age=age)
        return self.stop()

    def off_here(self):  # case 16a
        (self.home / ".claude" / "devenv.local.md").write_text(f"## project-off\n{self.repo}: lane-idle\n",
                                                                encoding="utf-8")
        self.signal()
        self.late()
        return self.stop(tasks=[self.SHELL, self.MONITOR])

    def unknown_type(self, status="running"):  # case 20
        self.signal()
        return self.stop(tasks=[dict(self.MONITOR, status=status)])

    def quote_fence(self):  # sub-case 4h's input
        self.late()
        self.main_records(self.user_input(self.now - 60))
        return self.stop(last=f"> ```js\n> text\n\nlane-close: done {self.LATE}\n", tasks=[])

    # --- the cases ---------------------------------------------------------------------------------------------
    def test_idle_a_running_shell_with_no_lane_and_no_row_blocks(self):
        with self.subTest("1a"):
            out = self.one_run()
            self.assertEqual([self.idle_line("background run bsdvcikyj (sleep 900)", "is")], out["block"])
            self.assertEqual(["main idle"], out["unresolved"])
            self.assertTrue(out["active"])
            self.assertEqual([], self.idle_notices(out))
            self.assertIn("\n- " + out["block"][0] + "\n", out["reason"])
        with self.subTest("1b"):
            self.fresh()
            self.signal()
            self.late()
            out = self.stop()
            self.assertEqual(2, len(out["block"]), out["block"])
            self.assertTrue(out["block"][0].startswith(f"returned lane late ({self.LATE}): not handled"), out["block"])
            self.assertEqual(self.idle_line("background run bsdvcikyj (sleep 900)", "is"), out["block"][1])
            self.assertEqual(["late", "main idle"], out["unresolved"])
        with self.subTest("i1c"):  # the idle line comes before the table end line problem
            self.fresh()
            self.signal()
            out = self.stop(last="Report.\n\n| # | lane | state | blocker | evidence |\n|---|---|---|---|---|\n"
                                 "| 1 | wu-3 | waiting | declared | waits for the review |\n")
            self.assertEqual(2, len(out["block"]), out["block"])
            self.assertTrue(out["block"][0].startswith(self.IDLE), out["block"])
            self.assertEqual(["main idle", "table end line"], out["unresolved"])
        with self.subTest("i1d"):  # a text the stop input carries that UTF-8 cannot write
            self.fresh()
            self.signal()
            out = self.stop(tasks=[self.shell("b1", "echo \ud800 x")])
            for text in [*out["block"], *out["notices"], *out["unresolved"], out["reason"] or ""]:
                text.encode("utf-8")
            self.assertTrue(out["block"][0].startswith("main idle: background run b1 (echo ? x)"), out["block"])
        with self.subTest("i1e"):  # a turn the user stopped or that waits for an answer: only the row is asked for
            self.fresh()
            out = self.one_run()
            self.assertTrue(out["block"][0].endswith("and the same arguments on a line of its own" + self.STOPPED),
                            out["block"])

    def test_idle_a_waiting_row_that_is_not_invalid_is_a_record(self):
        question = "Which of the two benchmark runs should the report use first?"
        for label in ("2a", "2b", "2c"):
            with self.subTest(label):
                self.fresh()
                self.signal()
                last = ""
                if label == "2a":
                    self.add("wait-run", {"kind": "declared", "evidence": "waits for the long test run to finish"})
                elif label == "2b":
                    self.add("ask", {"kind": "user", "evidence": question})
                    last = f"Report.\n\n{question}\n"
                else:  # a lane whose meta cannot be read, named by a lane row: the row is unjudged
                    (self.subagents / "agent-a3333333333333333.meta.json").write_text("{bad", encoding="utf-8")
                    self.add("wu", lane("a3333333333333333"))
                    ctx = self.ctx(at_stop=True, background_tasks=[dict(self.SHELL)])
                    self.assertEqual("unjudged", self.ll.judge_row(ctx, ctx.waiting["wu"])[0])
                out = self.stop(last=last)
                self.assertTrue(out["active"])
                if label == "2c":  # unjudged for a reason with no end (a meta that cannot be read): no record
                    self.assertEqual(1, len(self.idles(out)), out["block"])
                    self.assertEqual(self.idles(out), out["block"])
                    continue
                self.assertEqual([], self.idles(out))
                self.assertEqual([], out["block"])
        with self.subTest("i2d"):  # unjudged because the start markers cannot be read, a reason that ends: a record
            self.fresh()
            marker = self.ll.marker_file(self.root, SID)
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("{broken\n", encoding="utf-8")
            self.signal()
            self.add("wu", lane("ghost"))
            ctx = self.ctx(at_stop=True, background_tasks=[dict(self.SHELL)])
            self.assertEqual("unjudged", self.ll.judge_row(ctx, ctx.waiting["wu"])[0])
            out = self.stop()
            self.assertEqual([], out["block"])
        with self.subTest("i2e"):  # 2c's session still has its way out: a close line that adds a waiting row
            self.fresh()
            (self.subagents / "agent-a3333333333333333.meta.json").write_text("{bad", encoding="utf-8")
            self.signal()
            self.add("wu", lane("a3333333333333333"))
            self.assertEqual(1, len(self.idles(self.stop())))
            self.main_records(self.user_input(self.now - 60))
            out = self.stop(last='lane-close: add wait-tests --blocker declared --evidence "waits for the background '
                                 'test run bsdvcikyj"')
            self.assertEqual([], out["block"])
            self.assertEqual(["add"], [e["op"] for e in self.written()])

    def test_idle_a_working_teammate_with_its_entry_is_a_running_lane(self):
        with self.subTest("3a"):
            self.signal()
            self.lane(self.WORKER, name="mate", description="wu-3", teammate=True, started=self.now - 300)
            self.assertEqual("running", self.lane_state(self.WORKER, [self.SHELL, self.MATE]))
            out = self.stop(tasks=[self.SHELL, self.MATE])
            self.assertEqual([], out["block"])
        with self.subTest("3b"):  # a background lane listed by its agent id is running; the entry itself is no lane
            self.fresh()
            self.signal()
            self.lane(self.LATE, name="bg2", age=60)
            tasks = [self.SHELL, {"id": self.LATE, "type": "subagent", "status": "running"}]
            self.assertEqual("running", self.lane_state(self.LATE, tasks))
            out = self.stop(tasks=tasks)
            self.assertEqual([], out["block"])

    def test_idle_a_resting_teammate_entry_is_not_a_running_lane(self):
        self.resting_mate()
        self.assertEqual("returned", self.lane_state(self.WORKER, [self.SHELL, self.MATE]))
        out = self.stop(tasks=[self.SHELL, self.MATE])
        self.assertEqual(1, len(self.idles(out)), out["block"])
        self.assertEqual(self.idles(out), out["block"])

    def test_idle_without_a_running_shell_passes(self):
        for label, tasks in (("5a", []), ("5b", [dict(self.SHELL, status="completed")])):
            with self.subTest(label):
                self.fresh()
                self.signal()
                out = self.stop(tasks=tasks)
                self.assertTrue(out["active"])
                self.assertEqual([], out["block"])

    def test_idle_a_teammate_entry_is_not_a_run(self):
        self.resting_mate()
        out = self.stop(tasks=[self.MATE])
        self.assertTrue(out["active"])
        self.assertEqual([], out["block"])

    def test_idle_a_running_subagent_entry_alone(self):
        self.signal()
        out = self.stop(tasks=[self.SHELL, {"id": "t9z8y7x6w", "type": "subagent", "status": "running"}])
        self.assertEqual(1, len(self.idles(out)), out["block"])
        self.assertEqual(self.idles(out), out["block"])

    def test_idle_a_stale_lane_within_the_limit_passes_with_a_notice(self):
        out = self.stale_lane()
        self.assertEqual("stale", self.lane_state("a5555555555555555", [self.SHELL]))
        self.assertEqual([], out["block"])
        self.assertEqual(["lane check: idle: 1 stale lane(s) counted as running (record changed within 30 min): slow"],
                         self.idle_notices(out))
        with self.subTest("i8b"):  # two stale lanes: the names joined
            self.fresh()
            self.signal()
            for aid, name in (("a5555555555555555", "slowa"), ("a6666666666666666", "slowb")):
                self.lane(aid, name=name, started=self.now - 3600, age=300)
            out = self.stop()
            self.assertEqual([], out["block"])
            self.assertEqual(["lane check: idle: 2 stale lane(s) counted as running (record changed within 30 min): "
                              "slowa, slowb"], self.idle_notices(out))

    def test_idle_a_stopped_or_dead_lane_is_not_a_running_lane(self):
        with self.subTest("9a"):  # a teammate at work without its running entry
            self.signal()
            self.lane(self.WORKER, name="mate", description="wu-3", teammate=True, started=self.now - 300)
            self.assertEqual("running", self.lane_state(self.WORKER, [self.SHELL]))
            out = self.stop()
            self.assertEqual(1, len(self.idles(out)), out["block"])
            self.assertEqual(self.idle_line("background run bsdvcikyj (sleep 900)", "is"), out["block"][0])
        with self.subTest("9b"):  # stale and still for 31 minutes
            self.fresh()
            out = self.stale_lane(age=1860)
            self.assertEqual("stale", self.lane_state("a5555555555555555", [self.SHELL]))
            self.assertEqual(1, len(self.idles(out)), out["block"])
            self.assertEqual([], self.idle_notices(out))
        with self.subTest("9c"):  # two teammate lanes with the description of the one entry
            self.fresh()
            out = self.two_mates()
            for aid in (self.WORKER, "a6666666666666666"):
                self.assertEqual("running", self.lane_state(aid, [self.SHELL, self.MATE]))
            self.assertEqual(1, len(self.idles(out)), out["block"])
            self.assertEqual(self.idle_line("background run bsdvcikyj (sleep 900)", "is")
                             + self.shared(("mate", self.WORKER), ("mate2", "a6666666666666666")), out["block"][0])
        with self.subTest("9d"):  # one teammate lane, two entries with its description
            self.fresh()
            self.signal()
            self.lane(self.WORKER, name="mate", description="wu-3", teammate=True, started=self.now - 300)
            tasks = [self.SHELL, self.MATE, dict(self.MATE, id="tdef")]
            self.assertEqual("running", self.lane_state(self.WORKER, tasks))
            out = self.stop(tasks=tasks)
            self.assertEqual(1, len(self.idles(out)), out["block"])
            self.assertEqual(self.idle_line("background run bsdvcikyj (sleep 900)", "is")
                             + self.shared(("mate", self.WORKER)), out["block"][0])
        with self.subTest("i9j"):  # a lane row naming one of 9c's teammates is a record
            self.fresh()
            self.add("wait-mate", lane(self.WORKER))
            out = self.two_mates()
            self.assertEqual([], out["block"])
        with self.subTest("9f"):  # a running lane adopted from another session's folder
            self.fresh()
            far = "a7777777777777777"
            self.other_lane(far, name="far", started=self.now - 300)
            self.event("done", "far", agent_id=far)
            tasks = [self.SHELL, {"id": far, "type": "subagent", "status": "running"}]
            adopted = next(l for l in self.ctx(at_stop=True, background_tasks=tasks).lanes if l["agent_id"] == far)
            self.assertEqual((True, "running"), (adopted["other_session"], adopted["state"]))
            out = self.stop(tasks=tasks)
            self.assertEqual(1, len(self.idles(out)), out["block"])
        def stale_mate(tasks):  # a teammate gone stale (record still for 31 min): counted only with its entry
            self.fresh()
            self.signal()
            self.lane(self.WORKER, name="mate", description="wu-3", teammate=True, started=self.now - 3600, age=1860)
            self.assertEqual("stale", self.lane_state(self.WORKER, tasks))
            return self.stop(tasks=tasks)

        with self.subTest("i9g"):
            out = stale_mate([self.SHELL, self.MATE])
            self.assertEqual([], out["block"])
            self.assertEqual(["lane check: idle: 1 stale lane(s) counted as running (a teammate while its running "
                              "entry is listed, any other lane while its record changed within 30 min): mate"],
                             self.idle_notices(out))
        with self.subTest("i9h"):
            out = stale_mate([self.SHELL])
            self.assertEqual(1, len(self.idles(out)), out["block"])
            self.assertEqual([], self.idle_notices(out))

    def test_idle_a_pending_lane_is_a_record(self):
        self.lane(self.WORKER, name="mate", teammate=True, started=self.now - 900, age=600,
                  records=[self.end_turn(self.now - 700)])
        self.event("pending", "mate", agent_id=self.WORKER, note="waits for its shell", returned_at=self.now - 700,
                   ago=600)
        self.assertEqual("pending", self.lane_state(self.WORKER, [self.SHELL]))
        out = self.stop()
        self.assertEqual([], out["block"])

    def test_idle_a_pending_lane_gone_stale_is_not_a_record(self):
        self.lane(self.WORKER, name="mate", description="wu-3", teammate=True, started=self.now - 3000, age=1900,
                  records=[self.end_turn(self.now - 2400)])
        self.event("pending", "mate", agent_id=self.WORKER, note="waits for its shell", returned_at=self.now - 2400,
                   ago=1900)
        tasks = [self.SHELL, self.MATE]  # a teammate at rest stays listed as running
        self.assertEqual("stale", self.lane_state(self.WORKER, tasks))
        out = self.stop(tasks=tasks)
        self.assertEqual(1, len(self.idles(out)), out["block"])
        self.assertTrue(any(n.startswith(f"lane check: pending lane mate ({self.WORKER}) not woken again for 31 min")
                            for n in out["notices"]), out["notices"])

    def test_idle_an_invalid_row_is_not_a_record(self):
        self.signal()
        self.add("bench", {"kind": "declared", "evidence": "waits for the long benchmark run"}, ago=3660)
        out = self.stop()
        self.assertEqual(2, len(out["block"]), out["block"])
        self.assertTrue(out["block"][0].startswith("waiting row bench: declared: expired"), out["block"])
        self.assertEqual(self.idle_line("background run bsdvcikyj (sleep 900)", "is"), out["block"][1])
        self.assertEqual(["bench", "main idle"], out["unresolved"])

    def test_idle_a_row_bound_to_a_lane_is_not_a_record(self):
        self.add("wu-5", {"kind": "declared", "evidence": "waits for the long benchmark run"}, ago=200)
        self.lane("a7777777777777777", name="wu-5", finished=True, started=self.now - 100, age=50)
        self.event("done", "wu-5", agent_id="a7777777777777777", returned_at=self.now - 50)
        ctx = self.ctx(at_stop=True, background_tasks=[dict(self.SHELL)])
        self.assertEqual((["wu-5"], []), (list(ctx.bound), list(ctx.waiting)))
        out = self.stop()
        self.assertEqual(1, len(self.idles(out)), out["block"])
        self.assertEqual(self.idles(out), out["block"])

    def test_idle_a_starting_lane_counts_only_within_its_grace(self):
        for label, ago in (("14a", 121), ("14b", 119)):
            with self.subTest(label):
                self.fresh()
                self.ll.record_start(self.root, SID, "a9999999999999999", now=self.now - ago)
                out = self.stop()
                self.assertTrue(out["active"])
                if label == "14b":
                    self.assertEqual([], out["block"])
                    continue
                self.assertEqual(1, len(self.idles(out)), out["block"])
                self.assertEqual(self.idles(out), out["block"])
                self.assertIn("lane check could not judge: a9999999999999999: no meta 2 min after SubagentStart",
                              out["notices"])

    def test_idle_is_not_judged_where_the_lane_check_is_off(self):
        with self.subTest("15a"):
            (self.home / ".claude" / "devenv.local.md").write_text(f"## project-off\n{self.repo}: lane-check\n",
                                                                    encoding="utf-8")
            self.signal()
            out = self.stop()
            self.assertFalse(out["active"])
            self.assertEqual([], out["block"])
            self.assertEqual(1, len(out["notices"]), out["notices"])
            self.assertTrue(out["notices"][0].startswith("[devenv] project-off: lane-check off for this repository"))
        with self.subTest("15b"):  # no lane signal at all: a running shell does not turn the check on
            self.fresh()
            out = self.stop(last="Done.")
            self.assertFalse(out["active"])
            self.assertEqual([], out["block"])
            self.assertEqual([], out["notices"])
            self.assertFalse((self.root / "lanes").exists())
        with self.subTest("i15c"):  # both devices on one line: the lane check off wins
            self.fresh()
            (self.home / ".claude" / "devenv.local.md").write_text(
                f"## project-off\n{self.repo}: lane-check, lane-idle\n", encoding="utf-8")
            self.signal()
            out = self.stop()
            self.assertFalse(out["active"])
            self.assertEqual([], out["block"])
            self.assertEqual(1, len(out["notices"]), out["notices"])
            self.assertTrue(out["notices"][0].startswith("[devenv] project-off: lane-check off for this repository"))

    def test_idle_off_for_one_repository_keeps_the_other_checks(self):
        with self.subTest("16a"):
            out = self.off_here()
            self.assertEqual(1, len(out["block"]), out["block"])
            self.assertTrue(out["block"][0].startswith(f"returned lane late ({self.LATE}): not handled"), out["block"])
            self.assertEqual(["late"], out["unresolved"])
            self.assertEqual([self.OFF], self.idle_notices(out))
        with self.subTest("16b"):  # off, and a record: nothing would have blocked, so no notice either
            self.fresh()
            (self.home / ".claude" / "devenv.local.md").write_text(f"## project-off\n{self.repo}: lane-idle\n",
                                                                    encoding="utf-8")
            self.signal()
            self.late()
            self.event("done", "late", agent_id=self.LATE, returned_at=self.now - 120)
            self.add("wait-run", {"kind": "declared", "evidence": "waits for the long test run to finish"})
            out = self.stop(tasks=[self.SHELL, self.MONITOR])
            self.assertEqual([], out["block"])
            self.assertEqual([], self.idle_notices(out))

    def test_idle_without_a_task_list_is_not_judged(self):
        self.lane("a8888888888888888", name="run1", age=60)
        self.add("wu", lane("run1"))
        out = self.stop(tasks=None)
        self.assertTrue(out["active"])
        self.assertEqual([], out["block"])
        self.assertEqual([], self.idles(out))
        self.assertIn("lane check could not judge: the stop input has no background_tasks list; running background "
                      "lanes are judged by their transcripts", out["notices"])

    def test_idle_block_line_names_at_most_three_runs(self):
        with self.subTest("18a"):
            out = self.four_runs()
            self.assertEqual(self.idle_line("background runs b1 (sleep 900), b2 (pytest -q tests/test_lane_ledger.py), "
                                            "b3 (run tests) and 1 more", "are"), out["block"][0])
        for label, entry, head in (
                ("18b", self.shell("b2", "pytest -q tests/test_lane_ledger.py tests/test_hook_context.py"),
                 "main idle: background run b2 (pytest -q tests/test_lane_ledger.py test) is running"),
                ("18c", {"type": "shell", "status": "running"}, "main idle: background run ? (?) is running"),
                ("18d", self.shell("b5", "cd /x\nsleep 900"),
                 "main idle: background run b5 (cd /x sleep 900) is running")):
            with self.subTest(label):
                self.fresh()
                self.signal()
                out = self.stop(tasks=[entry])
                self.assertEqual(1, len(out["block"]), out["block"])
                self.assertTrue(out["block"][0].startswith(head + ", no lane is running"), out["block"])
                self.assertNotIn("\n", out["block"][0])
        with self.subTest("i18e"):  # six runs: three named and 3 more
            self.fresh()
            self.signal()
            out = self.stop(tasks=[self.shell(f"s{i}", f"sleep {i}") for i in range(1, 7)])
            self.assertEqual(self.idle_line("background runs s1 (sleep 1), s2 (sleep 2), s3 (sleep 3) and 3 more", "are"),
                             out["block"][0])

    def test_idle_a_close_line_clears_it(self):
        with self.subTest("19a"):
            self.main_records(self.user_input(self.now - 60))
            self.signal()
            self.assertEqual(1, len(self.idles(self.stop(last="Report."))))
            out = self.stop(last='lane-close: add wait-tests --blocker declared --evidence "waits for the background test '
                                 'run bsdvcikyj"')
            self.assertEqual([], out["block"])
            self.assertEqual(["add"], [e["op"] for e in self.written()])
        with self.subTest("19b"):
            self.fresh()
            self.main_records(self.user_input(self.now - 60))
            self.late()
            first = self.stop(last="Report.")
            self.assertEqual(1, len(self.idles(first)), first["block"])
            self.assertTrue(any(b.startswith("returned lane late") for b in first["block"]), first["block"])
            out = self.stop(last=f'lane-close: pending {self.LATE} --note "waits for its shell"')
            self.assertEqual([], out["block"])
            self.assertEqual(["pending"], [e["op"] for e in self.written()])
            self.assertEqual("pending", self.lane_state(self.LATE, [self.SHELL]))

    def test_idle_an_unknown_task_type_is_noticed(self):
        with self.subTest("20a"):  # no running shell: the check did not judge, so nothing is said
            out = self.unknown_type()
            self.assertEqual([], out["block"])
            self.assertEqual([], self.idle_notices(out))
        with self.subTest("i20c"):  # a running shell: the unknown type is said
            self.fresh()
            out = self.unknown_with_run()
            self.assertEqual([], out["block"])
            self.assertEqual(["lane check: idle: background task type monitor not judged"], self.idle_notices(out))
        with self.subTest("20b"):
            self.fresh()
            out = self.unknown_type(status="completed")
            self.assertEqual([], out["block"])
            self.assertEqual([], self.idle_notices(out))

    def test_idle_texts_hold_no_close_line(self):
        reasons, said = [], []
        for make in (self.one_run, self.four_runs, self.two_mates):
            self.fresh()
            out = make()
            self.assertEqual(1, out["reason"].count(self.IDLE), out["reason"])
            reasons.append(out["reason"])
        for make in (self.stale_lane, self.off_here, self.unknown_with_run):
            self.fresh()
            shown = self.idle_notices(make())
            self.assertEqual(1, len(shown), shown)
            said += shown
        self.fresh()
        out = self.quote_fence()
        self.assertEqual(1, sum(ln.startswith("- close line not applied (") for ln in out["reason"].splitlines()),
                         out["reason"])
        reasons.append(out["reason"])
        texts = reasons + said
        with self.subTest("(a) every text as the last message of a stop"):
            self.fresh()
            self.late()
            self.main_records(self.user_input(self.now - 60))
            self.stop(last="\n\n".join(texts))
            self.assertEqual([], self.written())
        with self.subTest("(b) every line and backtick span on a line of its own"):
            self.assertEqual(0, sum(self.applicable(t) for t in texts))
            self.assertFalse(any(ln.lstrip().startswith("lane-close: ") for t in texts for ln in t.splitlines()))


PREMISE = ROOT / "tests" / "fixtures" / "premise"


class CiteNoticeTests(Case):  # premise U1b: the stop notices a rules file line cited without that whole line
    CITE = "rules/sample-rules.md:4"
    ERROR = "lane check: cite: not judged (RuntimeError)"
    TOO_MANY = "lane check: cite: more than 100 citations in this message; only the first 100 were checked"

    def setUp(self):
        super().setUp()
        (self.repo / "rules").mkdir()
        (self.repo / "rules" / "sample-rules.md").write_bytes((PREMISE / "rules-sample.md").read_bytes())
        self.rule_line = (PREMISE / "rules-sample.md").read_text(encoding="utf-8").split("\n")[3]
        self.calls = []

    def stop(self, last="", background_tasks=(), since=None, **data):
        payload = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.repo),
                   "last_assistant_message": last, "background_tasks": list(background_tasks)}
        payload.update(data)
        return self.ll.stop_verdict(payload, root=self.root, home=self.home, settings=self.settings, now=self.now,
                                    since=since)

    @staticmethod
    def notice(cite):
        return (f"lane check: cite: {cite} is cited without its whole line in this message; the whole line, what it "
                "protects and what this action touches should be shown")

    @staticmethod
    def message(name):
        return (PREMISE / name).read_text(encoding="utf-8")

    def swapped(self, name, make):
        """sibling swapped so the rules_layer module it gives has `name` replaced by make(<the real function>)."""
        from unittest import mock
        real = self.ll.sibling

        def fake(module):
            got = real(module)
            if module == "rules_layer":
                setattr(got, name, make(getattr(got, name)))
            return got
        return mock.patch.object(self.ll, "sibling", side_effect=fake)

    @staticmethod
    def boom(_real):
        def raise_it(*args, **kwargs):
            raise RuntimeError("boom")
        return raise_it

    def counted(self, real):
        def count(*args, **kwargs):
            self.calls.append(args)
            return real(*args, **kwargs)
        return count

    def test_cite_without_its_whole_line_is_noticed_in_a_session_with_no_lane_signal(self):
        out = self.stop(last=self.message("message-cited.md"))
        self.assertFalse(out["active"])
        self.assertEqual([], out["block"])
        self.assertIsNone(out["reason"])
        self.assertEqual([], out["unresolved"])
        self.assertEqual([self.notice(self.CITE)], out["notices"])
        self.assertFalse((self.root / "lanes").exists())

    def test_cite_with_its_whole_line_in_the_message_is_not_noticed(self):
        cited = self.message("message-cited.md")
        with self.subTest("(a) the whole line quoted with > "):
            self.assertEqual([], self.stop(last=cited + "\n> " + self.rule_line + "\n")["notices"])
        with self.subTest("(b) the whole line only inside a code fence"):
            self.assertEqual([], self.stop(last=cited + "\n```\n" + self.rule_line + "\n```\n")["notices"])

    def test_cite_fenced_or_unreadable_is_not_noticed(self):
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "guide.md").write_text("# Guide\n\nRun the slow suite first.\n", encoding="utf-8")
        for case, last in (("(a) the cite only inside a code fence", f"See this:\n```\n{self.CITE}\n```\nDone."),
                           ("(b) a file that is not a rules file", "See docs/guide.md:3 for the order."),
                           ("(c) a missing file", "See rules/missing.md:2 for the order."),
                           ("(d) a path outside the closed list", "See ~/other/rules/n.md:2 for the order."),
                           ("(e) a line past the end", "See rules/sample-rules.md:99 for the order."),
                           ("(f) an empty line", "See rules/sample-rules.md:2 for the order.")):
            with self.subTest(case):
                self.assertEqual([], self.stop(last=last)["notices"])

    def test_cite_by_line_number_alone_reads_no_file(self):
        with self.swapped("premise", self.boom):
            out = self.stop(last=self.message("message-number-only.md"))
        self.assertEqual([], out["notices"])  # premise raised if called: its error would be a notice

    def test_cite_notice_never_blocks_and_adds_no_unresolved_name(self):
        self.lane("a1111111111111111", name="bg", finished=True, age=30)
        out = self.stop(last=self.message("message-cited.md"))
        self.assertTrue(out["active"])
        self.assertEqual(1, len(out["block"]), out["block"])
        self.assertTrue(out["block"][0].startswith("returned lane"), out["block"])
        self.assertEqual(["bg"], out["unresolved"])
        self.assertNotIn("lane check: cite: ", out["reason"])
        self.assertIn(self.notice(self.CITE), out["notices"])

    def test_cite_check_is_off_where_the_lane_check_is_off(self):
        last = self.message("message-cited.md")
        with self.subTest("(a) lane-check in ## project-off"):
            off = self.home / ".claude" / "devenv.local.md"
            off.write_text(f"## project-off\n{self.repo}: lane-check\n", encoding="utf-8")
            out = self.stop(last=last)
            self.assertEqual(1, len(out["notices"]), out["notices"])
            self.assertTrue(out["notices"][0].startswith("[devenv] project-off: lane-check off for this repository"))
            off.unlink()
        with self.subTest("(b) off in ## lane-ledger"):
            settings = self.settings
            self.settings = dict(self.settings, off=True)
            self.assertEqual([], self.stop(last=last)["notices"])
            self.settings = settings
        with self.subTest("(c) a subagent stop"):
            self.assertEqual([], self.stop(last=last, agent_id="a1")["notices"])

    def test_cite_check_error_is_a_notice_not_a_crash(self):
        self.lane("a1111111111111111", name="bg", finished=True, age=30)
        for name in ("read_cite", "premise", "rule_cites"):
            with self.subTest(name):
                with self.swapped(name, self.boom):
                    out = self.stop(last=self.message("message-cited.md"))
                self.assertIn(self.ERROR, out["notices"])
                self.assertEqual(1, len(out["block"]), out["block"])
                self.assertTrue(out["block"][0].startswith("returned lane"), out["block"])

    def test_cite_notices_stop_at_three(self):
        last = "These bear on it: " + ", ".join(f"rules/sample-rules.md:{n}" for n in (1, 3, 4, 5, 6)) + "."
        with self.swapped("read_cite", self.counted):
            out = self.stop(last=last)
        self.assertEqual([self.notice(f"rules/sample-rules.md:{n}") for n in (1, 3, 4)], out["notices"])
        self.assertEqual(3, len(self.calls))  # the cites after the third notice are not read

    def test_cite_reads_the_premise_layers_and_the_user_list(self):
        with self.subTest("(a) a rules file the project layer's ## premise adds"):
            (self.repo / ".claude").mkdir()
            (self.repo / ".claude" / "devenv.local.md").write_text("## premise\nrule-files: notes/*.md\n",
                                                                     encoding="utf-8")
            (self.repo / "notes").mkdir()
            (self.repo / "notes" / "a.md").write_text("Run the slow suite before a release.\n", encoding="utf-8")
            out = self.stop(last="As notes/a.md:1 says, the suite runs first. Shall it?")
            self.assertEqual([self.notice("notes/a.md:1")], out["notices"])
        with self.subTest("(b) a rules file in the user layer's rules folder"):
            (self.home / ".claude" / "rules").mkdir(parents=True)
            (self.home / ".claude" / "rules" / "u.md").write_text("Ask before a release is tagged.\n",
                                                                   encoding="utf-8")
            out = self.stop(last="As ~/.claude/rules/u.md:1 says, ask first. Shall it?")
            self.assertEqual([self.notice("~/.claude/rules/u.md:1")], out["notices"])

    def test_cite_reads_at_most_a_hundred_cites_and_says_so(self):
        def cites(numbers):
            return " ".join(f"rules/sample-rules.md:{n}" for n in numbers)
        for case, last, reads, notices in (
                ("(a) 120 cites", cites(range(7, 127)), 100, [self.TOO_MANY]),
                ("(b) 100 cites", cites(range(7, 107)), 100, []),
                ("(c) three notices, then 120 cites", cites((1, 3, 4)) + " " + cites(range(7, 127)), 3,
                 [self.notice(f"rules/sample-rules.md:{n}") for n in (1, 3, 4)])):
            with self.subTest(case):
                self.calls = []
                with self.swapped("read_cite", self.counted):
                    out = self.stop(last=last)
                self.assertEqual(reads, len(self.calls))
                self.assertEqual(notices, out["notices"])

    def test_cite_reads_no_repository_file_outside_a_git_repository_or_in_the_user_layer(self):
        rules = self.home / ".claude" / "rules"
        rules.mkdir(parents=True)
        (self.home / "notes").mkdir()
        (self.home / "notes" / "private.md").write_text("Keep the private notes out of reports.\n", encoding="utf-8")
        (rules / "u.md").symlink_to(self.home / "notes" / "private.md")
        (rules / "u2.md").write_text("Ask before a release is tagged.\n", encoding="utf-8")
        plain = self.tmp / "plain"
        (plain / "other").mkdir(parents=True)
        (plain / "other" / "CLAUDE.md").write_text("Keep the plain folder tidy.\n", encoding="utf-8")
        for case, cwd, last, notices in (
                ("(a) a repository form outside git", plain, "As other/CLAUDE.md:1 says, tidy it. Shall it?", []),
                ("(b) a repository form in a home outside git", self.home,
                 "As .claude/rules/u.md:1 says, keep it out. Shall it?", []),
                ("(c) the ~/ form outside git", plain, "As ~/.claude/rules/u2.md:1 says, ask first. Shall it?",
                 [self.notice("~/.claude/rules/u2.md:1")]),
                ("(d) a repository form into ~/.claude in a home that is a repository", self.home,
                 "As .claude/rules/u.md:1 says, keep it out. Shall it?", [])):
            with self.subTest(case):
                if case.startswith("(d)"):
                    subprocess.run(["git", *GIT_ID, "-C", str(self.home), "init", "-q", "-b", "main"], check=True,
                                   capture_output=True)
                self.calls = []
                with self.swapped("read_cite", self.counted):
                    out = self.stop(last=last, cwd=str(cwd))
                self.assertEqual(notices, out["notices"])
                if not notices:
                    self.assertEqual(0, len(self.calls))

    def test_cite_reads_the_project_layer_file_the_settings_read_in_a_linked_worktree(self):
        subprocess.run(["git", *GIT_ID, "-C", str(self.repo), "commit", "-q", "--allow-empty", "-m", "i"],
                       check=True, capture_output=True)
        linked = self.tmp / "linked"
        subprocess.run(["git", *GIT_ID, "-C", str(self.repo), "worktree", "add", "-q", str(linked)], check=True,
                       capture_output=True)
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude" / "devenv.local.md").write_text("## premise\nrule-files: notes/*.md\n",
                                                                 encoding="utf-8")
        (linked / "notes").mkdir()
        (linked / "notes" / "a.md").write_text("Run the slow suite before a release.\n", encoding="utf-8")
        out = self.stop(last="As notes/a.md:1 says, the suite runs first. Shall it?", cwd=str(linked))
        self.assertEqual([self.notice("notes/a.md:1")], out["notices"])

    def test_cite_notice_comes_after_the_other_notices_of_the_stop(self):
        self.event("baseline", ago=10, agent_ids=["a1111111111111111"], names=["bg"])
        base = self.stop(last="Nothing is cited here.", since=self.now - 50)["notices"]
        out = self.stop(last=self.message("message-cited.md"), since=self.now - 50)
        self.assertIn("lane baseline: 1 returned lane(s) marked handled: bg (a1111111111111111)", base)
        self.assertEqual(base + [self.notice(self.CITE)], out["notices"])

    def test_cite_check_error_leaves_its_name_and_message_on_stderr(self):
        import contextlib
        import io
        err = io.StringIO()
        with self.swapped("read_cite", self.boom), contextlib.redirect_stderr(err):
            out = self.stop(last=self.message("message-cited.md"))
        self.assertIn(self.ERROR, out["notices"])
        self.assertIn("RuntimeError: 'boom'", err.getvalue())

    def test_cite_user_layer_is_the_folder_itself_however_it_is_reached(self):
        layer, home = self.home / ".claude", self.home
        (layer / "rules").mkdir(parents=True)
        (home / "notes").mkdir()
        (home / "notes" / "private.md").write_text("Keep the private notes out of reports.\n", encoding="utf-8")
        (layer / "rules" / "u.md").symlink_to(home / "notes" / "private.md")
        (home / "rules").mkdir()
        (home / "rules" / "plain.md").write_text("Ask before a release is tagged.\n", encoding="utf-8")
        (home / "claude-config").symlink_to(layer)
        (home / "proj").mkdir()
        (home / "proj" / "rules").symlink_to(Path("..") / ".claude" / "rules")
        (home / "rules" / "a.md").symlink_to(layer / "rules" / "u.md")
        (home / "tools").mkdir()
        (home / "short").symlink_to("tools")
        (home / "tools" / "rules").symlink_to(Path("..") / ".claude" / "rules")
        (home / "rules" / "loop.md").symlink_to("loop.md")
        subprocess.run(["git", *GIT_ID, "-C", str(home), "init", "-q", "-b", "main"], check=True, capture_output=True)
        bare = self.tmp / "bare"
        bare.mkdir()
        folded = (home / ".CLAUDE").exists() and os.path.samefile(home / ".CLAUDE", layer)
        for case, cites, notices in (
                ("(a) another case of the folder name", (".CLAUDE/rules/u.md:1",), []),
                ("(b) a link to the folder", ("claude-config/rules/u.md:1",), []),
                ("(c) a folder link that passes through it", ("proj/rules/u.md:1",), []),
                ("(c2) a file link into it", ("rules/a.md:1",), []),
                ("(c3) a link met through a link", ("short/rules/u.md:1",), []),
                ("(d) a home with no user layer folder", None, []),
                ("(e) a missing file and a link loop", ("rules/gone.md:1", "rules/loop.md:1"), []),
                ("(f) a plain file of a home that is a repository", ("rules/plain.md:1",),
                 [self.notice("rules/plain.md:1")])):
            with self.subTest(case):
                if case.startswith("(a)") and not folded:
                    continue  # the file system tells the cases apart: nothing to judge here
                for cite in cites or (None,):
                    self.calls = []
                    with self.swapped("read_cite", self.counted):
                        if cite is None:
                            got = self.ll.cite_notices(self.message("message-cited.md"), str(self.repo), bare)
                        else:
                            got = self.stop(last=f"As {cite} says, keep it out. Shall it?", cwd=str(home))["notices"]
                    self.assertEqual(notices, got, cite)
                    if not notices:
                        self.assertEqual(0, len(self.calls), cite)


class StoppedLaneTests(CliCase):  # lanestop U1: `done <lane> --stopped --note <why>` closes a lane the main stopped
    A, B, D, E = "a1111111111111111", "a2222222222222222", "a4444444444444444", "a5555555555555555"
    NO_STOP = "no TaskStop of this session stopped it"

    def fresh(self):
        """A new temporary home, repository and session for the next sub-case."""
        self.setUp()

    def task_stop(self, ts, task_id, answer="ok", record_type="assistant", sidechain=False, path=None,
                  result_type=None, result_at=None, command="a lane"):
        """Two main transcript records: a TaskStop tool use naming `task_id` at `ts` and its result at `result_at`
        (ts + 1 by default): a success (`ok`), `No task found` (`gone`) or `is not running` (`completed`)."""
        self.stop_calls = getattr(self, "stop_calls", 0) + 1
        call = f"toolu_stop_{self.stop_calls}"
        if answer == "ok":
            result = {"type": "tool_result", "tool_use_id": call, "content": json.dumps({
                "message": "Successfully stopped task: t1234abcd (a lane)", "task_id": "t1234abcd",
                "task_type": "in_process_teammate", "command": command})}
        elif answer == "gone":
            result = {"type": "tool_result", "tool_use_id": call, "is_error": True, "content":
                      f"<tool_use_error>No task found with ID: {task_id}. Running teammates: other@session-1"
                      "</tool_use_error>"}
        else:
            result = {"type": "tool_result", "tool_use_id": call, "is_error": True, "content":
                      f"<tool_use_error>Task {task_id} is not running (status: completed)</tool_use_error>"}
        use = {"type": record_type, "timestamp": iso(ts), "message": {"content": [
            {"type": "tool_use", "id": call, "name": "TaskStop", "input": {"task_id": task_id}}]}}
        answered = {"type": result_type or ("user" if record_type == "assistant" else record_type),
                    "timestamp": iso(ts + 1 if result_at is None else result_at), "message": {"content": [result]}}
        for rec in (use, answered):
            if sidechain:
                rec["isSidechain"] = True
            if record_type == "api-request-blob":
                rec.pop("timestamp")
        with (path or self.transcript).open("a", encoding="utf-8") as fh:
            for rec in (use, answered):
                fh.write(json.dumps(rec) + "\n")

    def stop(self, last, since=None, background_tasks=()):
        payload = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.repo),
                   "last_assistant_message": last, "background_tasks": list(background_tasks)}
        return self.ll.stop_verdict(payload, root=self.root, home=self.home, settings=self.settings, now=self.now,
                                    since=since)

    def stopped(self, target, note="plan changed"):
        return self.cli("done", target, "--stopped", "--note", note)

    @staticmethod
    def append(path, *records):
        with path.open("a", encoding="utf-8") as fh:
            for rec in records:
                fh.write(json.dumps(rec) + "\n")

    def second_transcript(self):
        """An empty second main transcript of this session in another project folder, an hour older than the first
        (find_session still picks the first)."""
        copy = self.project.parent / "-elsewhere" / f"{SID}.jsonl"
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_text("", encoding="utf-8")
        os.utime(copy, (self.now - 3600, self.now - 3600))

    def test_a_lane_the_main_stopped_closes_with_a_note(self):
        with self.subTest("(a) a teammate stopped while it worked"):
            self.lane(self.A, name="worker", teammate=True, started=self.now - 300)
            self.task_stop(self.now - 100, "worker")
            proc = self.cli("done", "worker")
            self.assertEqual(5, proc.returncode, proc.stderr)
            self.assertIn("is running, not returned", proc.stderr)
            self.assertEqual([], self.lines())
            proc = self.stopped("worker", "plan changed, not needed")
            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertIn(f"lanes: done worker ({self.A}) as stopped: plan changed, not needed", proc.stdout)
            ev = json.loads(self.lines()[-1])
            self.assertEqual(("done", self.A, True, "plan changed, not needed", None),
                             (ev["op"], ev["agent_id"], ev["stopped"], ev["note"], ev["returned_at"]))
            self.assertAlmostEqual(self.now - 99, ev["stopped_at"], delta=1)
            proc = self.cli("check")
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            self.assertNotIn("worker", "\n".join(TableTests.table(self)))
        with self.subTest("(b) a teammate stopped after it was woken"):
            self.fresh()
            self.lane(self.B, name="mate2", teammate=True, started=self.now - 300,
                      records=[self.end_turn(self.now - 250), self.wake(self.now - 200)])
            self.task_stop(self.now - 150, "mate2")
            proc = self.stopped("mate2")
            self.assertEqual(0, proc.returncode, proc.stderr)
        with self.subTest("(c) No task found for its name"):
            self.fresh()
            self.lane(self.A, name="gone1", teammate=True, started=self.now - 300)
            self.task_stop(self.now - 100, "gone1", answer="gone")
            proc = self.stopped("gone1")
            self.assertEqual(0, proc.returncode, proc.stderr)
        with self.subTest("(d) a background lane, not a teammate, stopped by its agent id"):
            self.fresh()
            self.lane(self.D, description="bg job", started=self.now - 300)
            self.task_stop(self.now - 100, self.D)
            proc = self.stopped(self.D, "not needed any more")
            self.assertEqual(0, proc.returncode, proc.stderr)

    def test_a_running_lane_is_not_closed_by_a_note_alone(self):
        def refused(label, target="worker", why=None):
            proc = self.stopped(target)
            self.assertEqual(5, proc.returncode, (label, proc.stderr))
            self.assertIn(why or self.NO_STOP, proc.stderr, label)
            self.assertEqual([], self.lines(), label)

        with self.subTest("(a) no TaskStop"):
            self.fresh()
            self.lane(self.A, name="worker", teammate=True, started=self.now - 300)
            refused("(a)")
        with self.subTest("(b) a TaskStop before the last wake"):
            self.fresh()
            self.lane(self.A, name="worker", teammate=True, started=self.now - 300, records=[self.wake(self.now - 100)])
            self.task_stop(self.now - 150, "worker")
            refused("(b)")
        with self.subTest("(c) another error"):
            self.fresh()
            self.lane(self.A, name="worker", teammate=True, started=self.now - 300)
            self.task_stop(self.now - 100, "worker", answer="completed")
            refused("(c)")
        with self.subTest("(d) No task found for an agent id"):
            self.fresh()
            self.lane(self.A, teammate=True, started=self.now - 300)
            self.task_stop(self.now - 100, self.A, answer="gone")
            refused("(d)", self.A)
        for label, kw in (("(e) a side thread", {"sidechain": True}),
                          ("(e) an api-request-blob record", {"record_type": "api-request-blob"}),
                          ("(e) a progress record with a time", {"result_type": "progress"})):
            with self.subTest(label):
                self.fresh()
                self.lane(self.A, name="worker", teammate=True, started=self.now - 300)
                self.task_stop(self.now - 100, "worker", **kw)
                refused(label)
        with self.subTest("(f) a name two lanes hold"):
            self.fresh()
            self.lane(self.A, name="twin", teammate=True, started=self.now - 400, records=[self.end_turn(self.now - 350)])
            self.lane(self.B, name="twin", teammate=True, started=self.now - 300)
            self.task_stop(self.now - 100, "twin")
            refused("(f)", self.B)
        with self.subTest("(j) a success by name for another description"):
            self.fresh()
            self.lane(self.A, name="worker", description="worker job", teammate=True, started=self.now - 300)
            self.task_stop(self.now - 100, "worker")
            refused("(j)")
        with self.subTest("(k) a tool use before the last wake, its result after it"):
            self.fresh()
            self.lane(self.A, name="worker", teammate=True, started=self.now - 300, records=[self.wake(self.now - 105)])
            self.task_stop(self.now - 110, "worker", result_at=self.now - 100)
            refused("(k)")
        with self.subTest("(l) a tool use after the last wake, its result recorded before it"):
            self.fresh()
            self.lane(self.A, name="worker", teammate=True, started=self.now - 300, records=[self.wake(self.now - 100)])
            self.task_stop(self.now - 95, "worker", result_at=self.now - 105)
            refused("(l)")
        with self.subTest("(m) No task found for the name of a lane that is not a teammate"):
            self.fresh()
            self.lane(self.D, name="bgnamed", description="bg job", started=self.now - 300)
            self.task_stop(self.now - 100, "bgnamed", answer="gone")
            refused("(m)", "bgnamed")
        with self.subTest("(n) a success by name for a lane without a description"):
            self.fresh()
            self.lane(self.A, name="worker", description=None, teammate=True, started=self.now - 300)
            self.task_stop(self.now - 100, "worker")
            refused("(n)")
        with self.subTest("(o) two main transcripts of this session"):
            self.fresh()
            self.lane(self.A, name="worker", teammate=True, started=self.now - 300)
            self.task_stop(self.now - 100, "worker")
            self.second_transcript()
            refused("(o)", why="2 main transcripts")
        with self.subTest("(g) usage"):
            self.fresh()
            self.lane(self.A, name="worker", teammate=True, started=self.now - 300)
            self.task_stop(self.now - 100, "worker")
            for args in (("worker", "--stopped"), ("worker", "--stopped", "--note", ""), ("worker", "--note", "x"),
                         ("worker", "--note", "x", "--stopped")):
                proc = self.cli("done", *args)
                self.assertEqual(2, proc.returncode, (args, proc.stderr))
            proc = self.cli("done", "worker", "extra")
            self.assertEqual(2, proc.returncode, proc.stderr)
            self.assertIn("done takes one lane", proc.stderr)
            self.assertEqual([], self.lines())
        with self.subTest("(h) a returned lane"):
            self.fresh()
            self.lane(self.A, name="worker", finished=True, started=self.now - 300, age=30)
            self.task_stop(self.now - 100, "worker")
            refused("(h)", why="close it with done alone")
            proc = self.cli("done", "worker")
            self.assertEqual(0, proc.returncode, proc.stderr)
        with self.subTest("(i) a pending lane"):
            self.fresh()
            self.lane(self.A, name="worker", finished=True, started=self.now - 300, age=30)
            self.event("pending", "worker", agent_id=self.A, note="waits", returned_at=self.now - 30)
            self.task_stop(self.now - 20, "worker")
            proc = self.stopped("worker")
            self.assertEqual(5, proc.returncode, proc.stderr)
            self.assertIn("close it with done alone", proc.stderr)
            self.assertEqual(["pending"], [json.loads(l)["op"] for l in self.lines()])

    def test_a_lane_of_another_session_is_not_closed_with_stopped(self):
        with self.subTest("(a) a lane of another session's folder"):
            folder = self.project / OTHER / "subagents"
            folder.mkdir(parents=True)
            (folder / f"agent-{self.E}.meta.json").write_text(json.dumps(
                {"agentType": "worker", "description": "far lane", "requestShape": "background"}), encoding="utf-8")
            (folder / f"agent-{self.E}.jsonl").write_text(json.dumps(
                {"type": "user", "isSidechain": True, "timestamp": iso(self.now - 300),
                 "message": {"role": "user", "content": "Work on scripts/a.py"}}) + "\n", encoding="utf-8")
            self.add("waits", lane(self.E))
            self.task_stop(self.now - 100, self.E)
            proc = self.stopped(self.E)
            self.assertEqual(5, proc.returncode, proc.stderr)
            self.assertIn("another session's folder", proc.stderr)
            self.assertEqual(["add"], [json.loads(l)["op"] for l in self.lines()])
        with self.subTest("(b) a TaskStop only in another session's main transcript"):
            self.fresh()
            self.lane(self.A, name="worker", teammate=True, started=self.now - 300)
            self.task_stop(self.now - 100, "worker", path=self.project / f"{OTHER}.jsonl")
            proc = self.stopped("worker")
            self.assertEqual(5, proc.returncode, proc.stderr)
            self.assertIn(self.NO_STOP, proc.stderr)
            self.assertEqual([], self.lines())
        with self.subTest("(c) another session's events stay as they were"):
            self.fresh()
            self.add("far-row", {"kind": "declared", "evidence": DeclaredTests.REASON}, session=OTHER)
            before = self.ll.fold(self.ll.read_events(self.ledger()), OTHER)
            self.lane(self.A, name="worker", teammate=True, started=self.now - 300)
            self.task_stop(self.now - 100, "worker")
            proc = self.stopped("worker")
            self.assertEqual(0, proc.returncode, proc.stderr)
            after = self.ll.fold(self.ll.read_events(self.ledger()), OTHER)
            self.assertEqual(["far-row"], list(after["rows"]))
            self.assertEqual(before["rows"], after["rows"])
            self.assertEqual({}, after["done"])

    def test_a_return_after_a_stopped_close_is_still_a_return_to_handle(self):
        with self.subTest("(a) a return after the TaskStop"):
            path = self.lane(self.A, name="worker", teammate=True, started=self.now - 300)
            self.task_stop(self.now - 100, "worker")
            proc = self.stopped("worker")
            self.assertEqual(0, proc.returncode, proc.stderr)
            ev = json.loads(self.lines()[-1])
            self.assertAlmostEqual(self.now - 99, ev["stopped_at"], delta=1)
            self.assertLess(self.now - 50, ev["ts"])
            self.append(path, self.end_turn(self.now - 50))
            proc = self.cli("check")
            self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
            self.assertIn("returned lane worker", proc.stdout)
            self.assertIn("NOT DONE", "\n".join(TableTests.table(self)))
            proc = self.cli("done", "worker")
            self.assertEqual(0, proc.returncode, proc.stderr)
            proc = self.cli("check")
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        with self.subTest("(b) a wake after the TaskStop opens it again"):
            self.fresh()
            path = self.lane(self.A, name="worker", teammate=True, started=self.now - 300)
            self.task_stop(self.now - 100, "worker")
            proc = self.stopped("worker")
            self.assertEqual(0, proc.returncode, proc.stderr)
            self.append(path, self.wake(self.now - 10))
            self.assertEqual("running", next(l for l in self.ctx().lanes if l["agent_id"] == self.A)["state"])
            self.assertIn("| worker | running |", "\n".join(TableTests.table(self)))
            proc = self.stopped("worker")
            self.assertEqual(5, proc.returncode, proc.stderr)
            self.assertIn(self.NO_STOP, proc.stderr)
            self.task_stop(self.now - 5, "worker")
            proc = self.stopped("worker")
            self.assertEqual(0, proc.returncode, proc.stderr)

    def test_a_close_line_closes_a_lane_stopped_in_this_turn(self):
        line = f'lane-close: done {self.A} --stopped --note "plan changed"'

        def woken_and_stopped(stop=True):
            self.lane(self.A, name="worker", teammate=True, started=self.now - 300,
                      records=[self.end_turn(self.now - 200), self.wake(self.now - 40)])
            self.main_records(self.user_input(self.now - 60))
            if stop:
                self.task_stop(self.now - 30, "worker")

        def events():
            return [ev for ev, _ in self.ll.read_events(self.ledger())]

        with self.subTest("(a) the lane was woken in this turn and stopped after it"):
            woken_and_stopped()
            out = self.stop(line)
            self.assertEqual([], out["block"])
            written = events()
            self.assertEqual(1, len(written), written)
            self.assertEqual(("stop-text", True, "plan changed"),
                             (written[0].get("via"), written[0].get("stopped"), written[0].get("note")))
            self.assertIn(f"lane check: recorded from the report: done worker ({self.A}) as stopped: plan changed",
                          out["notices"])
            out = self.stop(line, since=self.now - 5)
            self.assertIn(f"lane closed as stopped: worker ({self.A}): plan changed", out["notices"])
        with self.subTest("(b) no TaskStop: the line blocks with the reason"):
            self.fresh()
            woken_and_stopped(stop=False)
            out = self.stop(line)
            blocks = [b for b in out["block"] if b.startswith("close line not applied (")]
            self.assertEqual(1, len(blocks), out["block"])
            self.assertIn(self.NO_STOP, blocks[0])
            self.assertEqual([], events())
        with self.subTest("(c) a line without --stopped is judged as before"):
            self.fresh()
            woken_and_stopped()
            out = self.stop(f"lane-close: done {self.A}")
            self.assertEqual([], events())
            self.assertTrue(any("was woken again after this turn started" in n for n in out["notices"]),
                            out["notices"])
        with self.subTest("(d) two main transcripts of this session: the line blocks with the reason"):
            self.fresh()
            woken_and_stopped()
            self.second_transcript()
            out = self.stop(line)
            blocks = [b for b in out["block"] if b.startswith("close line not applied (")]
            self.assertEqual(1, len(blocks), out["block"])
            self.assertIn("2 main transcripts", blocks[0])
            self.assertEqual([], events())


class LaneSeenTests(CliCase):  # laneseen: a return the stop showed once is handled without `done`
    A, B, C, D = "a1111111111111111", "a2222222222222222", "a3333333333333333", "a4444444444444444"
    FIXED = "a return shown here does not block the next stop"

    def stop(self, last="", now=None, **data):
        payload = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.repo),
                   "last_assistant_message": last, "background_tasks": []}
        payload.update(data)
        return self.ll.stop_verdict(payload, root=self.root, home=self.home, settings=self.settings,
                                    now=self.now if now is None else now)

    def ret(self, aid, ago=5, head="| done", saved=None, rid=None, session=SID):
        rid = rid or f"{aid}-{ago}-r"
        self.event("returned", session=session, ago=ago, id=rid, agent_id=aid, head=head, saved=saved)
        return rid

    def shown(self, rid, at):
        self.ll.append_event(self.ledger(), {"op": "shown", "session": SID, "ts": at, "id": rid, "stop": at - 1})

    def ops(self, op):
        return [ev for ev, _ in self.ll.read_events(self.ledger()) if ev["op"] == op]

    def user_rules(self, text):
        (self.home / ".claude").mkdir(parents=True, exist_ok=True)
        (self.home / ".claude" / "devenv.local.md").write_text(text, encoding="utf-8")

    # --- V4: the head a return record carries ---------------------------------------------------------------
    def test_v4_line_ends_become_one_and_control_and_format_characters_go(self):
        self.assertEqual("| a\n| b\n| c\n| d\n| e", self.ll.return_head("a\r\nb\rc d\ne\n"))
        self.assertEqual("| x\ty", self.ll.return_head("x\ty"), "a tab stays")
        self.assertEqual("| bell esc", self.ll.return_head("be\x07ll \x1besc"))
        self.assertEqual("| left right", self.ll.return_head("left‮ ​right"))
        self.assertEqual("| lone", self.ll.return_head("lo\ud800ne"), "a lone surrogate cannot be written as UTF-8")

    def test_v4_ten_lines_and_800_characters_then_one_cut_line(self):
        twelve = self.ll.return_head("\n".join(f"line {i}" for i in range(1, 13)))
        self.assertEqual([f"| line {i}" for i in range(1, 11)] + ["| …"], twelve.split("\n"))
        ten = self.ll.return_head("\n".join(f"line {i}" for i in range(1, 11)))
        self.assertEqual([f"| line {i}" for i in range(1, 11)], ten.split("\n"), "ten lines are not cut")
        long = self.ll.return_head("x" * 900)
        self.assertEqual(["| " + "x" * 800, "| …"], long.split("\n"))
        self.assertEqual("| " + "y" * 800, self.ll.return_head("y" * 800), "800 characters are not cut")

    # --- R4: the records stay out of the hash and the rows --------------------------------------------------
    def test_r4_records_move_neither_the_hash_nor_the_rows(self):
        self.add("row", {"kind": "declared", "evidence": DeclaredTests.REASON}, ago=50)
        before = self.ll.read_events(self.ledger())
        rid = self.ret(self.A)
        self.shown(rid, self.now - 1)
        after = self.ll.read_events(self.ledger())
        self.assertEqual(len(before) + 2, len(after), "a record is an event any reader takes")
        self.assertEqual(self.ll.ledger_hash(before, SID), self.ll.ledger_hash(after, SID))
        self.assertEqual(self.ll.fold(before, SID), self.ll.fold(after, SID))

    # --- V1, V2 and V3: block once with the head, then handled ----------------------------------------------
    def test_v1_a_return_with_a_record_blocks_with_its_head_and_the_fixed_sentence(self):
        self.lane(self.A, name="bg", finished=True, age=30)
        rid = self.ret(self.A, head="| all green\n| next: merge", saved="/state/returns/s/x-1.md")
        out = self.stop()
        self.assertEqual(1, len(out["block"]), out["block"])
        item = out["block"][0]
        self.assertTrue(item.startswith(f"returned lane bg ({self.A}): 1 return(s) not shown yet; {self.FIXED}"),
                        item)
        self.assertIn(f"\n  return {rid} · full text: /state/returns/s/x-1.md\n  | all green\n  | next: merge", item)
        self.assertNotIn(f"done {self.A}", item, "the hand mark line is replaced for a return with a record")
        self.assertEqual([rid], out["shown"])
        self.assertEqual(["bg"], out["unresolved"])

    def test_v3_a_shown_record_handles_the_return_from_the_next_stop_on(self):
        self.lane(self.A, name="bg", finished=True, age=30)
        rid = self.ret(self.A)
        self.shown(rid, self.now + 10)
        self.assertEqual([rid], self.stop()["shown"], "written after this stop started: not seen yet")
        out = self.stop(now=self.now + 20)
        self.assertEqual([], out["block"], out["block"])
        self.assertEqual([], out["shown"])
        self.assertEqual([], self.ll.unhandled(self.ctx(now=self.now + 20)))

    def test_v1_lanes_the_check_does_not_count_are_left_out(self):
        self.lane(self.A, name="fg", finished=True, age=30, shape="foreground")
        self.lane(self.B, name="nested", finished=True, age=30, parent=self.C)
        self.lane(self.C, name="run")
        for aid in (self.A, self.B, self.C):
            self.ret(aid)
        out = self.stop()
        self.assertEqual([], out["block"], out["block"])
        self.assertEqual([], out["shown"])

    def test_v1_three_oldest_records_a_block_and_one_line_for_the_rest(self):
        for n, aid in enumerate((self.A, self.B, self.C, self.D)):
            self.lane(aid, name=f"bg{n}", finished=True, age=30)
        rids = [self.ret(aid, ago=ago) for aid, ago in ((self.A, 9), (self.B, 20), (self.C, 30), (self.D, 40))]
        out = self.stop()
        self.assertEqual([rids[3], rids[2], rids[1]], out["shown"], "the oldest three, oldest first")
        self.assertEqual(4, len(out["block"]), out["block"])
        self.assertIn("the other 1 return(s) are shown at the next stop", out["reason"])
        self.assertNotIn(f"return {rids[0]}", out["reason"])
        for rid in out["shown"]:
            self.shown(rid, self.now + 1)
        out = self.stop(now=self.now + 2)
        self.assertEqual([rids[0]], out["shown"])
        self.assertNotIn("the other", out["reason"])

    def test_v4_a_head_out_of_its_form_is_formed_again_before_it_is_shown(self):
        self.lane(self.A, name="bg", finished=True, age=30)
        self.ret(self.A, head="| fine\nunquoted line\x1b")
        out = self.stop()
        self.assertIn("\n  | | fine\n  | unquoted\n  | line\n", out["reason"])
        self.assertNotIn("\n  unquoted", out["reason"])

    def test_v4_a_long_head_is_shown_whole_and_never_deferred(self):
        self.lane(self.A, name="bg", finished=True, age=30)
        head = self.ll.return_head("\n".join("w" * 79 for _ in range(12)))
        self.ret(self.A, head=head)
        out = self.stop()
        self.assertIn("\n  ".join(head.split("\n")), out["reason"])
        self.assertNotIn("the other", out["reason"])

    # --- R2 and R3: per record, and the returns without one --------------------------------------------------
    def test_r2_two_returns_of_one_lane_are_two_records(self):
        self.lane(self.A, name="bg", records=[self.end_turn(self.now - 50), self.wake(self.now - 40),
                                              self.end_turn(self.now - 30)])
        first = self.ret(self.A, ago=49, head="| first")
        second = self.ret(self.A, ago=29, head="| second")
        out = self.stop()
        self.assertEqual([first, second], out["shown"])
        self.assertIn("2 return(s) not shown yet", out["reason"])
        self.shown(first, self.now + 1)
        out = self.stop(now=self.now + 2)
        self.assertEqual([second], out["shown"], "the second return is still to show")
        self.assertIn("1 return(s) not shown yet", out["reason"])

    def test_r3_a_return_without_a_record_after_the_last_prompt_needs_the_hand_mark(self):
        self.lane(self.A, name="bg", records=[self.end_turn(self.now - 50), self.wake(self.now - 40),
                                              self.end_turn(self.now - 30)])
        rid = self.ret(self.A, ago=49)  # the earlier return's record; the return after the wake has none
        out = self.stop()
        self.assertEqual([], out["shown"])
        self.assertEqual(1, len(out["block"]), out["block"])
        self.assertIn(f"`{self.ll.lanes_command(self.home)} done {self.A}` after handling it", out["block"][0])
        self.shown(rid, self.now - 1)
        self.assertEqual(1, len(self.stop()["block"]), "a shown earlier return does not handle this one")

    def test_r3_a_lane_without_a_readable_prompt_time_needs_the_hand_mark(self):
        path = self.lane(self.A, name="bg", finished=True, age=30)
        path.write_text(json.dumps({"type": "user", "isSidechain": True, "timestamp": "not a time",
                                    "message": {"content": "work"}}) + "\n", encoding="utf-8")
        self.ret(self.A)
        out = self.stop()
        self.assertEqual([], out["shown"])
        self.assertIn(f"done {self.A}` after handling it", out["block"][0])

    def test_hand_marks_still_handle_records(self):
        for op in ("done", "pending", "baseline"):
            with self.subTest(op=op):
                self.ledger().unlink(missing_ok=True)
                self.lane(self.A, name="bg", finished=True, age=30)
                self.ret(self.A, ago=5)
                self.event(op, "bg", agent_id=self.A, ago=1, returned_at=self.now - 30, note="n")
                out = self.stop()
                self.assertEqual([], out["shown"], op)
                self.assertFalse(any(self.A in line for line in out["block"]), out["block"])

    def test_hand_marks_cover_the_earlier_record_of_a_lane_that_returned_again(self):
        for op in ("done", "pending", "baseline"):
            with self.subTest(op=op):
                self.ledger().unlink(missing_ok=True)
                self.lane(self.A, name="bg", records=[self.end_turn(self.now - 50), self.wake(self.now - 40),
                                                      self.end_turn(self.now - 30)])
                self.ret(self.A, ago=49, head="| first")
                self.event(op, "bg", agent_id=self.A, ago=45, returned_at=self.now - 50, note="n")
                second = self.ret(self.A, ago=29, head="| second")
                out = self.stop()
                self.assertEqual([second], out["shown"], op)
                self.assertIn("1 return(s) not shown yet", out["reason"])

    # --- V5: a record whose head cannot be read ---------------------------------------------------------------
    def test_v5_a_record_without_a_head_does_not_block_and_gives_one_notice(self):
        for head in (None, 5):
            with self.subTest(head=head):
                self.ledger().unlink(missing_ok=True)
                self.lane(self.A, name="bg", finished=True, age=30)
                rid = self.ret(self.A, head=head)
                out = self.stop()
                self.assertEqual([], out["block"], out["block"])
                self.assertEqual([rid], out["unread"])
                self.assertIn(f"lane check: lane bg: return {rid} has no readable text, so it was not shown",
                              out["notices"])

    def test_v5_the_notice_rides_in_a_block_for_another_return(self):
        self.lane(self.A, name="bg", finished=True, age=30)
        self.lane(self.B, name="other", finished=True, age=30)
        rid = self.ret(self.A, head=None)
        good = self.ret(self.B, ago=4)
        out = self.stop()
        self.assertEqual([good], out["shown"])
        self.assertEqual([rid], out["unread"])
        self.assertEqual(1, len(out["block"]), out["block"])
        self.assertIn(f"lane check: lane bg: return {rid} has no readable text, so it was not shown", out["reason"])
        self.assertFalse(any("no readable text" in n for n in out["notices"]), out["notices"])

    # --- V7 and V8: the commands and the scope -----------------------------------------------------------------
    def test_v7_check_table_watch_and_baseline(self):
        self.lane(self.A, name="bg", finished=True, age=30)
        rid = self.ret(self.A)
        proc = self.cli("check")
        self.assertEqual(6, proc.returncode, proc.stdout)
        self.assertIn("returned lane bg: not handled", proc.stdout)
        self.assertIn("1 return(s) not shown yet", proc.stdout)
        self.assertIn("| returned (1 not shown) |", self.cli("table").stdout)
        self.assertIn(f"bg ({self.A})", self.cli("watch", "--timeout-min", "0").stdout)
        self.shown(rid, time.time() - 1)
        proc = self.cli("check")
        self.assertEqual(0, proc.returncode, proc.stdout)
        self.assertIn(f"lanes: returned lane bg ({self.A}): shown", proc.stdout)
        self.assertNotIn(self.A, self.cli("table").stdout)
        self.assertEqual(7, self.cli("watch", "--timeout-min", "0").returncode)

    def test_v7_baseline_handles_every_record_so_far(self):
        self.lane(self.A, name="bg", finished=True, age=30)
        self.ret(self.A, ago=30)
        self.assertEqual(0, self.cli("baseline").returncode)
        self.assertEqual(0, self.cli("check").returncode)

    def test_v8_with_the_check_off_the_commands_see_the_hand_marks_only(self):
        self.lane(self.A, name="bg", finished=True, age=30)
        rid = self.ret(self.A)
        self.shown(rid, time.time() - 1)
        self.assertEqual(0, self.cli("check").returncode)
        for rules in ("## lane-ledger\noff: true\n", f"## project-off\n{self.repo}: lane-check\n"):
            with self.subTest(rules=rules):
                self.user_rules(rules)
                proc = self.cli("check")
                self.assertEqual(6, proc.returncode, proc.stdout)
                self.assertNotIn("not shown", proc.stdout)

    def test_v8_records_alone_do_not_turn_the_check_on_and_off_writes_nothing(self):
        self.ret(self.A)
        self.assertFalse(self.stop()["active"])
        self.lane(self.A, name="bg", finished=True, age=30)
        self.settings = dict(self.settings, off=True)
        out = self.stop()
        self.assertFalse(out["active"])
        self.assertEqual([], out.get("shown", []))

    # --- fix pass 1 ---------------------------------------------------------------------------------------------
    TABLE_3 = (  # the 1b0f81f output for three returned background lanes with no start time and no ledger line;
        # {} is the local clock of the context's now (the end line's done-by time)
        "| # | lane | state | blocker | evidence | verdict | started | eta | done by |\n"
        "|---|---|---|---|---|---|---|---|---|\n"
        "| 1 | one | returned | - | a1111111111111111 | NOT DONE: lanes done a1111111111111111 or pending | - | - | - |\n"
        "| 2 | two | returned | - | a2222222222222222 | NOT DONE: lanes done a2222222222222222 or pending | - | - | - |\n"
        "| 3 | three | returned | - | a3333333333333333 | NOT DONE: lanes done a3333333333333333 or pending | - | - | - |\n"
        "remaining 0 min · done by {} · rows 3 · ledger c887f4703a3c")

    def timeless_lanes(self, *pairs):
        """Returned background lanes whose transcripts carry no time, so the table has no clock in it."""
        for aid, name in pairs:
            path = self.lane(aid, name=name, finished=True, age=30)
            path.write_text(json.dumps({"type": "user", "isSidechain": True, "message": {"content": "work"}}) + "\n",
                            encoding="utf-8")

    def test_f1_the_table_lists_every_returned_lane_as_1b0f81f_did(self):
        self.timeless_lanes((self.A, "one"), (self.B, "two"), (self.C, "three"))
        self.assertEqual(self.TABLE_3.format(self.ll.clock(self.now)), self.ll.render_table(self.ctx()))

    def test_f1_the_table_lists_every_returned_lane_with_records(self):
        self.lane(self.A, name="one", finished=True, age=30)
        self.lane(self.B, name="two", finished=True, age=30)
        self.ret(self.A)
        self.ret(self.B)
        table = self.ll.render_table(self.ctx())
        self.assertEqual(2, sum("| returned (1 not shown) |" in line for line in table.split("\n")), table)
        self.assertRegex(table.split("\n")[-1], r" · rows 2 · ledger [0-9a-f]{12}$")

    def test_f1_table_if_changed_compares_every_returned_lane(self):
        self.timeless_lanes((self.A, "one"), (self.B, "two"), (self.C, "three"))
        self.main_records(self.assistant(self.now - 300, text=self.TABLE_3.format(self.ll.clock(self.now - 300))),
                          self.user_input(self.now - 100))
        out = self.ll.table_if_changed(self.ctx()).split("\n")
        self.assertEqual(1, len(out), out)
        self.assertIn(" · unchanged since ", out[0])
        self.assertIn(" · rows 3 · ", out[0])

    EMPTY_HEADS = ("", "\x07\x1b​", "  \n\t\n", "  ")

    TEXT_HEADS = ("\n" * 10 + "FAIL", "…")  # a text past ten blank lines, a literal ellipsis

    def test_f2_any_text_head_blocks_once_and_is_shown_whatever_it_holds(self):  # fix pass 2: V5 alone passes
        for text in self.EMPTY_HEADS + self.TEXT_HEADS:
            with self.subTest(text=text):
                self.ledger().unlink(missing_ok=True)
                self.lane(self.A, name="bg", finished=True, age=30)
                rid = self.ret(self.A, head=self.ll.return_head(text))
                out = self.stop()
                self.assertEqual(1, len(out["block"]), out["block"])
                self.assertEqual([rid], out["shown"])
                self.assertEqual([], out["unread"])
                self.assertIn(f"\n  return {rid}\n  | ", out["reason"])
                self.assertFalse(any("no readable text" in n for n in out["notices"]), out["notices"])
                self.shown(rid, self.now + 1)
                self.assertEqual([], self.stop(now=self.now + 2)["block"], "shown: the next stop passes")

    def test_f2_check_classifies_a_text_head_as_the_stop_does(self):
        self.lane(self.A, name="bg", finished=True, age=30)
        self.ret(self.A, head=self.ll.return_head(""))
        proc = self.cli("check")
        self.assertEqual(6, proc.returncode, proc.stdout)
        self.assertIn("1 return(s) not shown yet", proc.stdout)
        self.assertNotIn("no readable text", proc.stdout)
        self.ret(self.A, ago=4, head=None)
        proc = self.cli("check")
        self.assertEqual(6, proc.returncode, proc.stdout)
        self.assertIn("1 return(s) not shown yet", proc.stdout, "the V5 record is not counted as one to show")
        self.assertIn("has no readable text, so it was not shown", proc.stdout)

    def test_f2_the_table_counts_what_the_stop_shows(self):  # V5 records alone leave the lane out of the table
        self.lane(self.A, name="bg", finished=True, age=30)
        self.lane(self.B, name="other", finished=True, age=30)
        self.ret(self.A, head=None)
        self.ret(self.B, head=None)
        self.ret(self.B, ago=4, head="| text")
        table = self.ll.render_table(self.ctx())
        self.assertNotIn(self.A, table)
        self.assertIn("| other | returned (1 not shown) |", table)
        self.assertRegex(table.split("\n")[-1], r" · rows 1 · ledger [0-9a-f]{12}$")

    def test_f4_ways_out_say_a_recorded_return_needs_no_mark(self):
        self.lane(self.A, name="bg", finished=True, age=30)
        self.ret(self.A)
        self.assertIn(self.ll.RECORD_WAY, self.stop()["reason"])
        self.assertIn("a return a block has shown does not block the next stop", self.ll.RECORD_WAY)
        self.assertNotIn("the next stop passes", self.ll.RECORD_WAY, "a fourth return still blocks the next stop")
        self.ledger().unlink()
        self.assertNotIn(self.ll.RECORD_WAY, self.stop()["reason"], "a return without a record: as before")

    def test_record_return_writes_one_event_with_a_fresh_id(self):
        payload = {"session_id": SID, "agent_id": self.A, "cwd": str(self.repo)}
        first = self.ll.record_return(self.root, payload, "a\nb", Path("/x/a-1.md"))
        second = self.ll.record_return(self.root, payload, "a\nb", None)
        evs = self.ops("returned")
        self.assertEqual(2, len(evs))
        self.assertNotEqual(evs[0]["id"], evs[1]["id"])
        self.assertTrue(evs[0]["id"].startswith(f"{self.A}-"), evs[0]["id"])
        self.assertEqual(("| a\n| b", "/x/a-1.md", self.A), (evs[0]["head"], evs[0]["saved"], evs[0]["agent_id"]))
        self.assertIsNone(evs[1]["saved"])
        self.assertEqual([first["id"], second["id"]], [e["id"] for e in evs])
        for bad in ({"session_id": "not-a-uuid"}, {"agent_id": "../x"}, {"cwd": None}):
            with self.subTest(bad=bad):
                self.assertIsNone(self.ll.record_return(self.root, dict(payload, **bad), "t", None))
        self.assertEqual(2, len(self.ops("returned")))

    def test_record_shown_writes_one_event_per_id(self):
        self.ll.record_shown(self.ledger(), SID, ["r1", "r2"], self.now)
        evs = self.ops("shown")
        self.assertEqual(["r1", "r2"], [e["id"] for e in evs])
        self.assertTrue(all(e["stop"] == self.now and e["ts"] >= self.now for e in evs), evs)


class RunBlockerTests(CliCase):  # runwait: a waiting row waits for a background run by its id (blocker kind run)
    RUN, OTHER_RUN = "brun1", "bother"
    WAIT = "lane check could not judge: waiting row "

    def fresh(self):
        """A new temporary home, repository and session for the next sub-case."""
        self.setUp()

    @staticmethod
    def task(aid, kind="shell", status="running"):
        return {"id": aid, "type": kind, "status": status, "command": "python scripts/test_runner.py"}

    def run_row(self, name="wait-run", evidence=RUN, **kw):
        self.add(name, {"kind": "run", "evidence": evidence}, **kw)

    def stop(self, last="", tasks=(), now=None):
        """A main-session Stop; `tasks` None leaves the background_tasks key out."""
        payload = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.repo),
                   "last_assistant_message": last}
        if tasks is not None:
            payload["background_tasks"] = [dict(t) for t in tasks]
        return self.ll.stop_verdict(payload, root=self.root, home=self.home, settings=self.settings,
                                    now=self.now if now is None else now)

    def judged(self, name, tasks, now=None):
        ctx = self.ctx(at_stop=True, background_tasks=None if tasks is None else [dict(t) for t in tasks], now=now)
        return self.ll.judge_row(ctx, ctx.rows[name])

    @staticmethod
    def row_blocks(out, name="wait-run"):
        return [b for b in out["block"] if b.startswith(f"waiting row {name}: ")]

    def test_a_running_shell_with_the_id_holds_and_the_stop_passes(self):  # (a)
        self.run_row()
        self.assertEqual(("ok", "", None), self.judged("wait-run", [self.task(self.RUN)]))
        out = self.stop(tasks=[self.task(self.RUN)])
        self.assertTrue(out["active"])
        self.assertEqual([], out["block"], "the row holds, so the idle check has a waiting record too")

    def test_a_run_not_running_or_not_a_shell_is_invalid_with_two_kinds_of_reason(self):  # (b)
        other = self.task(self.OTHER_RUN)
        for label, tasks, ended in (
                ("missing", [other], False),
                ("ended", [self.task(self.RUN, status="completed"), other], True),
                ("subagent", [self.task(self.RUN, kind="subagent"), other], False),
                ("teammate", [self.task(self.RUN, kind="teammate"), other], False)):
            with self.subTest(label):
                self.fresh()
                self.run_row()
                status, why, _ = self.judged("wait-run", tasks)
                self.assertEqual("invalid", status)
                if ended:  # case A: the run's own end, no other run named
                    self.assertEqual(f"run {self.RUN} ended (completed); handle its result, then dispatch or drop the "
                                     "row", why)
                    self.assertNotIn(self.OTHER_RUN, why)
                else:  # case B: no shell entry with the id, with the runs that are running now
                    if label == "missing":
                        self.assertIn(f"run {self.RUN} is not in the stop input's background_tasks", why)
                        self.assertIn("it ended or the id is wrong", why)
                    else:  # an entry of another type has the id: no shell entry, never "not in the list"
                        self.assertIn(f"run {self.RUN}: the stop input's background_tasks has no shell entry with that "
                                      f"id (an entry of type {label} has it)", why)
                        self.assertNotIn("is not in the stop input", why)
                    self.assertTrue(why.endswith(f"running now: {self.OTHER_RUN}"), why)
                out = self.stop(tasks=tasks)
                self.assertEqual([f"waiting row wait-run: {why}"], self.row_blocks(out), out["block"])
                self.assertIn("wait-run", out["unresolved"])

    def test_no_list_does_not_block_with_a_notice_until_declared_minutes(self):  # (c)
        self.run_row()
        status, why, _ = self.judged("wait-run", None)
        self.assertEqual("unjudged", status)
        out = self.stop(tasks=None)
        self.assertEqual([], self.row_blocks(out), out["block"])
        said = [n for n in out["notices"] if n.startswith(self.WAIT + "wait-run: ")]
        self.assertEqual(1, len(said), out["notices"])
        self.assertIn("no background_tasks list", said[0])
        late = self.now + (self.settings["declared-minutes"] + 1) * 60
        self.assertEqual("invalid", self.judged("wait-run", None, now=late)[0])
        out = self.stop(tasks=None, now=late)
        self.assertEqual(1, len(self.row_blocks(out)), out["block"])
        self.assertIn(f"{self.settings['declared-minutes']} min", self.row_blocks(out)[0])
        self.assertEqual([], [n for n in out["notices"] if n.startswith(self.WAIT)])

    def test_the_commands_do_not_judge_it(self):  # (d)
        proc = self.cli("add", "wait-run", "--blocker", "run", "--evidence", self.RUN)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("judged at the stop", proc.stderr)
        self.assertEqual([("add", [{"kind": "run", "evidence": self.RUN}])],
                         [(json.loads(l)["op"], json.loads(l)["blockers"]) for l in self.lines()])
        proc = self.cli("defer", "wait-run", "--blocker", "run", "--evidence", self.RUN)
        self.assertEqual(0, proc.returncode, proc.stderr)
        proc = self.cli("table")
        self.assertEqual(0, proc.returncode, proc.stderr)
        row = next(l for l in proc.stdout.splitlines() if "wait-run" in l)
        self.assertIn("unjudged: run: judged at the stop", row)
        proc = self.cli("check")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("check ok (0 waiting rows hold, 1 unjudged)", proc.stdout)  # named as unjudged, no problem

    def test_an_empty_evidence_or_one_with_whitespace_is_refused(self):  # (e)
        proc = self.cli("add", "wait-run", "--blocker", "run", "--evidence", "")
        self.assertEqual(2, proc.returncode, proc.stderr)
        for evidence in ("b run1", " brun1", "brun1\n", "brun1\t"):
            with self.subTest(evidence=evidence):
                proc = self.cli("add", "wait-run", "--blocker", "run", "--evidence", evidence)
                self.assertEqual(6, proc.returncode, proc.stderr)
                self.assertIn("the evidence is the id of a background run", proc.stderr)
        self.assertEqual([], self.lines())
        for evidence in ("", "b run1"):
            with self.subTest(ledger=evidence):
                self.fresh()
                self.run_row(evidence=evidence)
                for tasks in (None, [self.task(evidence)]):
                    status, why, _ = self.judged("wait-run", tasks)
                    self.assertEqual("invalid", status)
                    self.assertIn("the evidence is the id of a background run", why)

    def test_a_lane_blocker_follows_a_run_row(self):  # (f)
        self.run_row()
        self.add("next", lane("wait-run"))
        self.assertEqual("ok", self.judged("next", [self.task(self.RUN)])[0])
        status, why, _ = self.judged("next", [self.task(self.RUN, status="killed")])
        self.assertEqual("invalid", status)
        self.assertIn(f"lane: waiting row wait-run does not hold (run {self.RUN} ended (killed)", why)

    def test_the_idle_block_names_the_run_way_out(self):  # (g)
        self.lane("a1111111111111111", name="sig", finished=True, started=self.now - 300, age=120)
        self.event("done", "sig", agent_id="a1111111111111111", returned_at=self.now - 120)
        out = self.stop(tasks=[self.task(self.RUN)])
        idle = [b for b in out["block"] if b.startswith("main idle: ")]
        self.assertEqual(1, len(idle), out["block"])
        cmd = self.ll.lanes_command(self.home)
        self.assertIn(f"background run {self.RUN} (python scripts/test_runner.py) is running", idle[0])
        self.assertIn(f"`{cmd} add <name> --blocker run --evidence <run id>`", idle[0])

    def test_no_expiry_and_no_renewal_cap_while_the_run_runs(self):  # (h)
        self.run_row()
        late = self.now + (self.settings["declared-minutes"] + 1) * 60
        self.assertEqual("ok", self.judged("wait-run", [self.task(self.RUN)], now=late)[0])
        self.assertEqual([], self.row_blocks(self.stop(tasks=[self.task(self.RUN)], now=late)))
        for i in range(4):
            self.run_row(op="defer", ago=-i)
        self.assertEqual("ok", self.judged("wait-run", [self.task(self.RUN)])[0])
        ctx = self.ctx(at_stop=True, background_tasks=[self.task(self.RUN)])
        self.assertEqual("ok", self.ll.judge_new(ctx, "wait-run", [{"kind": "run", "evidence": self.RUN}])[0])
        self.assertEqual([], self.row_blocks(self.stop(tasks=[self.task(self.RUN)])))

    def test_a_close_line_records_a_running_id_and_refuses_another(self):  # (i)
        line = f"lane-close: add wait-run --blocker run --evidence {self.RUN}"
        self.main_records(self.user_input(self.now - 60))
        out = self.stop(last=f"Report.\n\n{line}\n", tasks=[self.task(self.RUN)])
        written = [ev for ev, _ in self.ll.read_events(self.ledger()) if ev.get("via") == "stop-text"]
        self.assertEqual([("add", "wait-run", [{"kind": "run", "evidence": self.RUN}])],
                         [(e["op"], e["name"], e["blockers"]) for e in written])
        self.assertEqual([], out["block"])
        self.fresh()
        self.main_records(self.user_input(self.now - 60))
        out = self.stop(last=f"Report.\n\nlane-close: add wait-run --blocker run --evidence bgone\n",
                        tasks=[self.task(self.RUN)])
        self.assertEqual([], [ev for ev, _ in self.ll.read_events(self.ledger())])
        close = [b for b in out["block"] if b.startswith("close line not applied (")]
        self.assertEqual(1, len(close), out["block"])
        self.assertIn("): no blocker holds: run bgone is not in the stop input's background_tasks", close[0])
        self.assertIn("close line", out["unresolved"])

    def test_an_empty_list_says_no_run_is_running(self):  # (j)
        self.run_row()
        status, why, _ = self.judged("wait-run", [])
        self.assertEqual("invalid", status)
        self.assertIn(f"run {self.RUN} is not in the stop input's background_tasks", why)
        self.assertTrue(why.endswith("no background run is running now"), why)
        self.assertEqual([f"waiting row wait-run: {why}"], self.row_blocks(self.stop(tasks=[])))

    def test_check_names_run_rows_as_unjudged_and_leaves_them_out_of_the_holds(self):  # fix pass 1, F1
        self.assertEqual(0, self.cli("add", "wait-run", "--blocker", "run", "--evidence", self.RUN).returncode)
        self.assertEqual(0, self.cli("add", "next", "--blocker", "lane", "--evidence", "wait-run").returncode)
        self.assertEqual(0, self.cli("add", "other", "--blocker", "declared", "--evidence",
                                     DeclaredTests.REASON).returncode)
        proc = self.cli("check")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual([
            "lanes: waiting row wait-run: unjudged: run: judged at the stop, from the stop input's background_tasks",
            "lanes: waiting row next: unjudged: lane: waiting row wait-run does not hold (run: judged at the stop, "
            "from the stop input's background_tasks)",
            "lanes: check ok (1 waiting rows hold, 2 unjudged)"], lines)

    def test_a_row_following_a_run_row_gets_the_no_list_notice(self):  # fix pass 1, F1
        self.run_row()
        self.add("next", lane("wait-run"))
        out = self.stop(tasks=None)
        self.assertEqual([], [b for b in out["block"] if b.startswith("waiting row")], out["block"])
        said = [n for n in out["notices"] if n.startswith(self.WAIT)]
        self.assertEqual(2, len(said), said)
        self.assertTrue(said[0].startswith(self.WAIT + "wait-run: run: the stop input has no"), said)
        self.assertTrue(said[1].startswith(self.WAIT + "next: "), said)
        self.assertIn("lane: waiting row wait-run does not hold (run: the stop input has no background_tasks list",
                      said[1])

    def test_ids_that_are_not_text_do_not_break_the_stop(self):  # fix pass 1, F2
        self.run_row()
        odd = [{"id": ["x"], "type": "shell", "status": "running"}, {"id": {"a": 1}, "type": "subagent",
                                                                       "status": "running"}]
        out = self.stop(tasks=odd)
        self.assertTrue(out["active"])
        blocks = self.row_blocks(out)
        self.assertEqual(1, len(blocks), out["block"])
        self.assertIn(f"run {self.RUN} is not in the stop input's background_tasks", blocks[0])

    def test_the_no_list_limit_counts_from_the_first_run_add_of_the_name(self):  # fix pass 1, F3
        minutes = self.settings["declared-minutes"]
        self.run_row(ago=(2 * minutes - 2) * 60)
        self.run_row(op="defer", ago=(minutes - 1) * 60)  # a defer does not start the limit again
        self.assertEqual("invalid", self.judged("wait-run", None)[0])
        self.assertEqual(1, len(self.row_blocks(self.stop(tasks=None))))
        self.fresh()
        self.run_row(ago=(2 * minutes - 2) * 60)
        self.event("drop", "wait-run", note="redo", ago=(minutes + 30) * 60)
        self.run_row(ago=60)  # an add after a drop does not start it again either
        status, why, _ = self.judged("wait-run", None)
        self.assertEqual("invalid", status)
        self.assertIn(f"{minutes} min passed", why)
        self.fresh()
        self.run_row(ago=(minutes - 1) * 60)
        self.assertEqual("unjudged", self.judged("wait-run", None)[0], "inside the limit it is not judged")
        self.assertEqual("ok", self.judged("wait-run", [self.task(self.RUN)])[0], "a list still decides alone")

    def test_the_running_ids_are_cut_at_five(self):  # fix pass 1, F5
        self.run_row()
        runs = [self.task(f"r{i}") for i in range(1, 8)]
        why = self.judged("wait-run", runs)[1]
        self.assertTrue(why.endswith("running now: r1, r2, r3, r4, r5 and 2 more"), why)
        why = self.judged("wait-run", runs[:5])[1]
        self.assertTrue(why.endswith("running now: r1, r2, r3, r4, r5"), why)


class StartMarkerNoticeTests(CliCase):  # wfmeta: a workflow's inner agents give no notice, other markers keep theirs
    HEAD = "lane check could not judge: "
    HOOK = ROOT / "scripts" / "hook_context.py"
    SHELL = {"id": "bsdvcikyj", "type": "shell", "status": "running", "command": "sleep 900"}
    OLD = 4 * 3600 + 30  # seconds; the half minute keeps the printed minute the same while a child process starts

    def mark(self, number, ago=OLD):
        """A SubagentStart marker `ago` seconds old for a made-up agent id; returns the id."""
        aid = f"a{number:016x}"
        self.ll.record_start(self.root, SID, aid, now=self.now - ago)
        return aid

    def record(self, aid, below="workflows/wf_made-up-1", kinds=(".meta.json", ".jsonl")):
        """The agent's records in a folder under subagents/."""
        folder = self.subagents / below
        folder.mkdir(parents=True, exist_ok=True)
        for kind in kinds:
            (folder / f"agent-{aid}{kind}").write_text("{}\n", encoding="utf-8")

    def workflow(self, count, ago=OLD):
        """`count` inner agents over two runs, recorded by a meta file, a transcript, or both; returns the ids."""
        ids = [self.mark(0x1000 + i, ago) for i in range(count)]
        for i, aid in enumerate(ids):
            self.record(aid, f"workflows/wf_made-up-{i % 2}",
                        ((".meta.json", ".jsonl"), (".jsonl",), (".meta.json",))[i % 3])
        return ids

    def hook_stop(self, last="", tasks=()):
        """The systemMessage and the block reason of a real Stop hook run."""
        payload = {"hook_event_name": "Stop", "session_id": SID, "transcript_path": str(self.transcript),
                   "cwd": str(self.repo), "stop_hook_active": False, "last_assistant_message": last,
                   "background_tasks": list(tasks)}
        self.ll.sibling("evidence_seal").start(payload, self.root, self.home)  # as at a session's start: no seal block
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8")
        proc = subprocess.run([sys.executable, str(self.HOOK), "--root", str(self.root), "--home", str(self.home)],
                              input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8", env=env,
                              cwd=str(self.repo), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        out = json.loads(proc.stdout) if proc.stdout.strip() else {}
        for error in ("lane check error", "report-turn error", "report-turn marker kept"):  # both pass the stop too
            self.assertNotIn(error, out.get("systemMessage", "") + proc.stderr)
        return out.get("systemMessage", ""), out.get("reason", "")

    def outputs(self):
        """{output: its lines that hold `no meta`} of the Stop hook, `lanes check` and `lanes table`."""
        check, table = self.cli("check"), self.cli("table")
        self.assertEqual((0, 0), (check.returncode, table.returncode), check.stderr + table.stderr)
        texts = {"stop": "\n".join(self.hook_stop()), "check": check.stdout + check.stderr,
                 "table": table.stdout + table.stderr}
        return {name: [ln for ln in text.splitlines() if "no meta" in ln] for name, text in texts.items()}

    def stop(self, last="", tasks=()):
        return self.ll.stop_verdict({"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.repo),
                                     "last_assistant_message": last, "background_tasks": list(tasks)},
                                    root=self.root, home=self.home, settings=self.settings, now=self.now)

    def test_workflow_agents_give_no_notice_and_stay_unjudged_lanes(self):
        for count in (3, 107):
            with self.subTest(count):
                self.setUp()
                ids = self.workflow(count)
                ctx = self.ctx(at_stop=True, background_tasks=[])
                self.assertEqual([(aid, "unjudged", "no meta 240 min after SubagentStart") for aid in ids],
                                 [(l["agent_id"], l["state"], l["reason"]) for l in ctx.lanes])
                self.assertEqual([], ctx.notices)

    def test_107_workflow_agents_print_no_line_in_the_three_outputs(self):
        self.workflow(107)
        self.assertEqual({"stop": [], "check": [], "table": []}, self.outputs())

    def test_107_workflow_agents_and_five_others_print_the_five_lines_in_the_three_outputs(self):
        self.workflow(107)
        lines = [f"{self.HEAD}{self.mark(i + 1)}: no meta 240 min after SubagentStart" for i in range(5)]
        self.assertEqual({"stop": lines, "check": [f"lanes: {ln}" for ln in lines], "table": lines}, self.outputs())

    def test_every_other_marker_keeps_its_own_line(self):
        for count in (1, 2, 5):
            with self.subTest(count):
                self.setUp()
                ages = ((9, 330), (2, 390), (7, 450), (1, 3630), (5, 510))[:count]
                want = [f"{self.HEAD}{self.mark(n, ago)}: no meta {ago // 60} min after SubagentStart" for n, ago in ages]
                self.record(self.mark(3, 7230))  # an inner agent, older than all of them
                ctx = self.ctx()
                self.assertEqual(want, ctx.notices)
                self.assertEqual(["unjudged"] * (count + 1), [l["state"] for l in ctx.lanes])

    def test_a_marker_inside_the_grace_is_starting_and_in_no_notice(self):
        young, old = self.mark(1, 60), self.mark(2)
        self.add("row", lane("just-dispatched"))
        ctx = self.ctx(at_stop=True, background_tasks=[])
        self.assertEqual("starting", ctx.lanes[0]["reason"])
        self.assertEqual([f"{self.HEAD}{old}: no meta 240 min after SubagentStart"], ctx.notices)
        status, why, _ = self.ll.judge_row(ctx, ctx.rows["row"])
        self.assertEqual("unjudged", status)
        self.assertIn(young, why)

    def test_a_row_naming_an_old_workflow_agent_is_not_blocked(self):
        aid = self.workflow(1)[0]
        self.add("row", lane(aid))
        self.assertEqual("unjudged", self.verdict("row", at_stop=True, background_tasks=[]))

    def test_a_starting_workflow_agent_counts_as_running_for_the_idle_check(self):
        self.workflow(1, ago=60)
        out = self.stop(tasks=[self.SHELL])
        self.assertTrue(out["active"])
        self.assertEqual(([], []), (out["block"], out["notices"]))

    def test_a_workflow_agent_keeps_the_report_turn(self):
        for label, count, ago in (("inside the grace", 1, 60), ("past the grace", 1, 1830), ("no agent", 0, 60)):
            with self.subTest(label):
                self.setUp()
                self.workflow(count, ago=ago)
                marker = self.root / "report-turn" / f"{SID}.json"
                marker.parent.mkdir(parents=True)
                marker.write_text(json.dumps({"at": self.now - ago - 60, "written": "2026-11-14T00:00:00Z"}),
                                  encoding="utf-8")
                self.assertEqual("", self.hook_stop()[1], "a blocked stop does not judge the report turn")
                self.assertEqual(count == 1, marker.is_file())

    def test_a_record_not_right_under_a_run_folder_keeps_the_notice(self):
        for below in ("workflows", "workflows/wf_made-up-1/deeper", "other/wf_made-up-1"):
            with self.subTest(below):
                self.setUp()
                aid = self.mark(1)
                self.record(aid, below)
                self.assertEqual([f"{self.HEAD}{aid}: no meta 240 min after SubagentStart"], self.ctx().notices)

    def test_only_a_regular_file_with_the_exact_name_is_a_record(self):
        def link(path, target):
            try:
                path.symlink_to(target, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks cannot be made here")

        def run_folder():
            folder = self.subagents / "workflows" / "wf_made-up-1"
            folder.mkdir(parents=True)
            return folder

        def linked_run(aid):
            (self.subagents / "workflows").mkdir()
            link(self.subagents / "workflows" / "wf_made-up-1", "..")
            self.record(aid, ".", (".jsonl",))

        def linked_workflows(aid):
            self.record(aid, "elsewhere/wf_made-up-1")
            link(self.subagents / "workflows", self.subagents / "elsewhere")

        def fifo(aid):
            if not hasattr(os, "mkfifo"):
                self.skipTest("no FIFO here")
            os.mkfifo(run_folder() / f"agent-{aid}.jsonl")

        def linked_file(aid):
            self.record(aid, "elsewhere")
            link(run_folder() / f"agent-{aid}.jsonl", self.subagents / "elsewhere" / f"agent-{aid}.jsonl")

        cases = {"a folder": lambda aid: (run_folder() / f"agent-{aid}.jsonl").mkdir(),
                 "a broken link": lambda aid: link(run_folder() / f"agent-{aid}.jsonl", "nowhere"),
                 "a link to a file": linked_file, "a FIFO": fifo, "a linked run folder": linked_run,
                 "a linked workflows folder": linked_workflows,
                 "a longer id": lambda aid: self.record(f"{aid}9"),
                 "a shorter id": lambda aid: self.record(aid[:-1]),
                 "text after the name": lambda aid: self.record(aid, kinds=(".jsonl.bak", ".meta.json~")),
                 "text before the name": lambda aid: (run_folder() / f"x-agent-{aid}.jsonl").write_text("")}
        for label, make in cases.items():
            with self.subTest(label):
                self.setUp()
                aid = self.mark(1)
                make(aid)
                self.assertEqual([f"{self.HEAD}{aid}: no meta 240 min after SubagentStart"], self.ctx().notices)

    def test_a_workflows_folder_that_cannot_be_read_holds_no_record(self):
        real = os.scandir
        for label, broken in (("workflows", "workflows"), ("a run folder", "wf_made-up-1")):
            with self.subTest(label):
                self.setUp()
                read, unread = self.mark(1), self.mark(2)
                self.record(read, "workflows/wf_made-up-0")
                self.record(unread)
                self.add("made-up", lane("totally-made-up-lane"))

                def scandir(path="."):
                    if Path(os.fsdecode(path)).name == broken:
                        raise OSError(5, "Input/output error")
                    return real(path)

                hook = self.ll.sibling("hook_context")
                data = {"session_id": SID, "transcript_path": str(self.transcript), "background_tasks": []}
                with mock.patch.object(os, "scandir", scandir):
                    ctx, out = self.ctx(at_stop=True, background_tasks=[]), self.stop()
                    held = hook.report_turn_holds(data, self.now - self.OLD - 60, self.root, self.now)
                    over = hook.report_turn_holds(data, self.now - 60, self.root, self.now)
                self.assertEqual([read, unread], [l["agent_id"] for l in ctx.lanes])
                left = [unread] if label == "a run folder" else [read, unread]
                self.assertEqual([f"{self.HEAD}{aid}: no meta 240 min after SubagentStart" for aid in left], ctx.notices)
                self.assertEqual(["made-up"], out["unresolved"], "the invalid row still blocks")
                self.assertEqual(((True, None), (False, None)), (held, over), "judged, not kept for an error")

    def test_an_entry_whose_type_cannot_be_read_drops_no_other_record(self):
        real = os.scandir
        read, unread = self.mark(1), self.mark(2)
        self.record(read)
        self.record(unread, kinds=(".jsonl",))

        class Entry:
            def __init__(self, entry):
                self.entry, self.name, self.path = entry, entry.name, entry.path

            def is_dir(self, **kw):
                return self.entry.is_dir(**kw)

            def is_file(self, **kw):
                if unread in self.name:
                    raise OSError(5, "Input/output error")
                return self.entry.is_file(**kw)

        @contextlib.contextmanager
        def scandir(path="."):
            with real(path) as found:  # the broken entry first, so the others come after its error
                yield iter(sorted(map(Entry, found), key=lambda e: unread not in e.name))

        with mock.patch.object(os, "scandir", scandir):
            inner = self.ll.workflow_agents(self.subagents)
        self.assertEqual({read}, inner)

    def test_a_workflow_agents_id_is_no_question_of_a_pasted_table(self):
        """The table has no line of an inner agent, so its id is not in the report; another marker's line is."""
        for label, inner in (("a workflow's agent", True), ("another agent", False)):
            with self.subTest(label):
                self.setUp()
                aid, other = self.mark(1), self.mark(2)
                self.record(aid if inner else other)
                self.add("ask", {"kind": "user", "evidence": aid})
                self.assertEqual(["ask"] if inner else [], self.stop(self.ll.render_table(self.ctx()))["unresolved"])

    def test_a_hand_footer_judges_a_table_of_workflow_agents_as_one_without_markers(self):
        for label, count, recorded, blocked in (("no marker", 0, 0, False), ("workflow agents", 2, 2, False),
                                                ("another agent", 2, 1, True)):
            with self.subTest(label):
                self.setUp()
                self.settings["hand-footers"] = ("min after SubagentStart",)
                self.lane("a1111111111111111", name="wu-1")
                self.add("wu-2", lane("wu-1"), eta=15)
                for i in range(count):
                    aid = self.mark(i + 1)
                    if i < recorded:
                        self.record(aid)
                self.main_records(self.assistant(self.now - 300, text=self.ll.render_table(self.ctx())),
                                  self.user_input(self.now - 100))
                text = self.ll.table_if_changed(self.ctx())
                self.assertIn("unchanged since", text)
                self.assertNotIn("| wu-2 |", text)
                tasks = [{"id": "a1111111111111111", "type": "subagent", "status": "running"}]
                out = self.stop(text, tasks)
                self.assertEqual(["table end line"] if blocked else [], out["unresolved"], out["block"])
                wrong = self.stop(text[:-12] + "0" * 12, tasks)
                self.assertEqual(["table end line"], wrong["unresolved"], "a wrong hash blocks in every case")

    def test_a_pasted_table_with_marker_lines_passes_the_stop(self):
        self.lane("a1111111111111111", name="wu-1")
        self.add("wu-2", lane("wu-1"), eta=15)
        self.workflow(3)
        for n in range(1, 6):
            self.mark(n)
        table = self.ll.render_table(self.ctx())
        self.assertEqual(5, sum(ln.startswith(self.HEAD) for ln in table.splitlines()), table)
        out = self.stop(table, [{"id": "a1111111111111111", "type": "subagent", "status": "running"}])
        self.assertTrue(out["active"])
        self.assertEqual([], out["block"])


if __name__ == "__main__":
    unittest.main()
