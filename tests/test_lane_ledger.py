"""Tests for scripts/lane_ledger.py (the lane ledger: waiting rows with checked blockers, lanes read from the
session folder, returns not handled, the table and its end line).

Every test works in a temporary home with a fake session folder; the real ~/.claude is never read or written.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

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
        msg = f"1. **{QUESTION}**\n   recommended: wait"
        self.assertEqual("ok", self.verdict("row", at_stop=True, last_message=msg),
                         "numbering, bold and line breaks are normalized away")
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

    def test_a_user_input_after_the_row_ends_it(self):
        self.add("row", {"kind": "user", "evidence": QUESTION}, ago=50)
        tool_result = {"type": "user", "timestamp": iso(self.now - 30), "message": {"content": [
            {"type": "tool_result", "content": "x"}]}}
        note = {"type": "user", "timestamp": iso(self.now - 25), "origin": {"kind": "task-notification"},
                "message": {"content": "<task-notification>x</task-notification>"}}
        meta = {"type": "user", "isMeta": True, "timestamp": iso(self.now - 20), "message": {"content": "skill"}}
        self.main_records(tool_result, note, meta)
        self.assertEqual("ok", self.verdict("row"), "tool results, notifications and meta records are not input")
        self.main_records(self.user_input(self.now - 10))
        self.assertEqual("invalid", self.verdict("row"))
        self.assertIn("defer", self.reason("row"))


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


class NoneTests(Case):  # AC7
    def test_none_and_no_blocker_never_hold(self):
        self.add("none", {"kind": "none", "evidence": ""})
        self.add("empty")
        self.assertEqual("invalid", self.verdict("none"))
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
        self.add("row", lane("unknown-name"))
        ctx = self.ctx(at_stop=True, background_tasks=[])
        self.assertEqual("unjudged", self.ll.judge_row(ctx, ctx.rows["row"])[0])
        self.assertTrue(any("lane check could not judge" in n and "a1111111111111111" in n for n in ctx.notices),
                        ctx.notices)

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


class FooterTests(Case):  # AC15 (the check the stop hook calls)
    def test_footer_line_needs_the_current_hash(self):
        temps = self.settings["footers"]
        self.assertIsNone(self.ll.footer_problem("no table here", "abcdef012345", temps))
        bare = "| 1 | a |\nremaining 5 min · done by 10:20"
        self.assertIn("lanes table", self.ll.footer_problem(bare, "abcdef012345", temps))
        good = "remaining 5 min · done by 10:20 · ledger abcdef012345"
        self.assertIsNone(self.ll.footer_problem(good, "abcdef012345", temps))
        self.assertIn("not the current", self.ll.footer_problem(good, "000000000000", temps))
        fenced = "```\nremaining 5 min · done by 10:20\n```"
        self.assertIsNone(self.ll.footer_problem(fenced, "abcdef012345", temps))

    def test_user_footer_template_is_looked_for(self):
        temps = self.settings["footers"] + ["남은 시간 {N}분 · 예상 완료 {HH:MM}"]
        self.assertIsNotNone(self.ll.footer_problem("**남은 시간 30분 · 예상 완료 14:05**", "abcdef012345", temps))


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

    def test_each_signal_turns_it_on(self):  # AC13
        self.assertTrue(self.stop(last="remaining 1 min · done by 10:00")["active"])
        self.ll.record_start(self.root, SID, "a1111111111111111", now=self.now)
        self.assertTrue(self.stop()["active"])

    def test_meta_or_a_ledger_event_turns_it_on(self):  # AC13
        self.lane("a1111111111111111", parent="a2222222222222222")
        self.assertFalse(self.stop()["active"], "a nested meta alone does not")
        self.lane("a3333333333333333", name="x")
        self.assertTrue(self.stop(background_tasks=[{"id": "a3333333333333333", "status": "running"}])["active"])

    def test_ledger_event_turns_it_on(self):  # AC13
        self.event("baseline")
        self.assertTrue(self.stop()["active"])

    def test_block_names_each_row_its_reason_and_the_ways_out(self):  # AC14
        self.add("one", {"kind": "none", "evidence": ""})
        self.add("two", lane("nobody"))
        out = self.stop()
        self.assertEqual(2, len(out["block"]), out)
        for text in ("2", "one", "two", "no lane or waiting row", "dispatch", "lanes defer", "lanes drop"):
            self.assertIn(text, out["reason"])

    def test_valid_rows_and_a_current_footer_pass(self):
        self.lane("a1111111111111111", name="runner")
        self.add("row", lane("runner"))
        running = [{"id": "a1111111111111111", "status": "running"}]
        h = self.ll.ledger_hash(self.ll.read_events(self.ledger()), SID)
        out = self.stop(last=f"remaining 3 min · done by 09:00 · ledger {h}", background_tasks=running)
        self.assertEqual(([], None), (out["block"], out["reason"]), out)
        out = self.stop(last="remaining 3 min · done by 09:00", background_tasks=running)
        self.assertEqual(1, len(out["block"]))

    def test_unhandled_return_blocks(self):  # AC12 at the stop
        self.lane("a1111111111111111", name="bg", finished=True, age=30)
        out = self.stop()
        self.assertEqual(1, len(out["block"]))
        self.assertIn("lanes done bg", out["reason"])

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


class SourceTests(unittest.TestCase):
    def test_only_the_session_variable_is_read_from_the_environment(self):  # AC26
        text = SCRIPT.read_text(encoding="utf-8")
        found = re.findall(r"os\.environ\.get\(\"([A-Z_]+)\"", text)
        self.assertLessEqual(set(found), {"CLAUDE_CODE_SESSION_ID"})
        self.assertEqual(len(found), text.count("os.environ"))
        self.assertNotIn("getenv", text)

    def test_no_names_from_the_source_project(self):  # AC28
        banned = ["lanes" + ".py", "signal" + "-table.md", ".omc/state/" + "lanes.jsonl", "grade" + "-declaration.md",
                  "executor" + "-max", "executor" + "-high", "executor" + "-med", "reviewer" + "-high",
                  "reviewer" + "-xhigh", "judge" + "-max", "explorer" + "-low"]
        for path in (SCRIPT, Path(__file__)):
            text = path.read_text(encoding="utf-8")
            for word in banned:
                self.assertNotIn(word, text, f"{path.name}: {word}")


if __name__ == "__main__":
    unittest.main()
