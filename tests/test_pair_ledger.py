"""Tests for the lane ledger while the two lanes of a loop (`pair start`) run, rest, stop and end: what the main
session's stop, `lanes pending`, `watch` and `check` say, `lanes settle` for a whole loop, and the settle command the
stop fills in for a returned lane.

The lanes' prompts are the ones `pair start` prints (test_pair_loop.Case builds the repository and runs it), the stop is
the lane part of the real Stop hook, and every case runs with both shapes of a lane: a background subagent and a
teammate. BEFORE is the commit this unit started from; where the answer must stay as it was, its scripts answer too.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

import test_pair_loop as pair  # noqa: E402  the helpers only; no class with tests is a name here

BEFORE = "98d7534"
SID = pair.SID
OK, WRITE, USAGE, NOT_FOUND, INVALID, TIMEOUT = 0, 1, 2, 5, 6, 7
MAX_LINES = 6
SHELL = {"id": "bsdvcikyj", "type": "shell", "status": "running", "command": "sleep 900"}
LONE = "a00000000000000c1"
WAIT, HAND1, SAID1 = "Waiting for round 1 (read)", "Round 1 handed to the review lane (ran)", "Round 1: H 1 sent (ran)"
HAND2, SAID2 = "Round 2 handed to the review lane (ran)", "Round 2: H 0 sent (ran)"
FINAL = "Additional instructions received: 0\nrounds: 2 (ran)\nreturn file: /x/demo-return.md"
MASK_FAILED = "mask failed"


def load(name, folder=ROOT / "scripts"):
    spec = importlib.util.spec_from_file_location(f"pair_ledger_{name}_{folder.parent.name}", folder / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ll = load("lane_ledger")
hook = load("hook_context")


def stamp(at):
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class LoopCase(pair.Case):
    """One sealed order, its loop started, and a session folder for the two lanes. `at` of a turn is in seconds before
    now."""
    MATE = False

    def setUp(self):
        super().setUp()
        self.path = self.order()
        calls, _, _, self.next_line = self.started(self.path)
        self.names = dict(zip(("impl", "review"), (c["name"] for c in calls)))
        self.prompts = dict(zip(("impl", "review"), (c["prompt"] for c in calls)))
        self.ids = {p: f"a{self.names[p]}-0123456789abcdef" for p in self.names} if self.MATE else \
            {"impl": "a00000000000000a1", "review": "a00000000000000b1"}
        self.root = self.home / ".claude" / "state"
        self.transcript = self.home / ".claude" / "projects" / "-proj" / f"{SID}.jsonl"
        self.folder = self.transcript.with_suffix("") / "subagents"
        self.folder.mkdir(parents=True)
        self.now, self.n = time.time(), 0
        self.launched("demo", 9000)
        self.main({"type": "user", "uuid": "u-1", "origin": {"kind": "human"}, "turnOrigin": "human",
                   "timestamp": stamp(self.now - 900), "cwd": str(self.top), "message": {"content": "go on"}})

    def launched(self, name, ago):
        """`pair start` wrote the two texts of the loop `name` that many seconds before now."""
        for part in ("impl", "review"):
            os.utime(self.state / "pair" / f"{name}-{part}.md", (self.now - ago, self.now - ago))

    # --- the session ----------------------------------------------------------------------------------------
    def main(self, *records):
        with self.transcript.open("a", encoding="utf-8") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in records)

    def message(self, to, ago=0.5):
        """The main session sends `to` a message."""
        self.main({"type": "assistant", "timestamp": stamp(time.time() - ago), "message": {"content": [
            {"type": "tool_use", "id": "m1", "name": "SendMessage", "input": {"to": to, "message": "go on"}}]}})

    def ledger(self):
        return ll.ledger_file(self.root, ll.project_key(self.top))

    def event(self, op, **fields):
        ll.append_event(self.ledger(), {"op": op, "session": SID, "ts": time.time(), **fields})

    def events(self, op):
        return [ev for ev, _ in ll.read_events(self.ledger()) if ev["op"] == op]

    def row(self, name, kind="none", evidence="", **more):
        self.event("add", name=name, blockers=[{"kind": kind, "evidence": evidence}], **more)

    def lane(self, agent, name, prompt, *turns, record=True, handback=False, still=0, mate=None, **fields):
        """A lane's meta, transcript and return records: `turns` are (seconds before now, the text it rested with or
        None while it works). `handback`: the last turn ended in a SubagentHandback, which leaves no text. `still`:
        the files have not changed for that many seconds."""
        mate = self.MATE if mate is None else mate
        rows, last = [], turns[-1]
        for n, (ago, text) in enumerate(turns):
            first = f'<teammate-message teammate_id="team-lead">\n{prompt}\n</teammate-message>' if mate else prompt
            rows.append({"type": "user", "timestamp": stamp(self.now - ago), "message": {
                "role": "user", "content": first if n == 0 else "Round message"}})
            back = handback and (ago, text) == last
            block = {"type": "tool_use", "id": "h", "name": "SubagentHandback", "input": {}} if back else \
                {"type": "text", "text": text or "working"}
            rows.append({"type": "assistant", "timestamp": stamp(self.now - ago + 0.2), "message": {
                "role": "assistant", "content": [block],
                "stop_reason": "end_turn" if text is not None and not back else "tool_use"}})
            if text is not None and record:
                self.returned(agent, text, self.now - ago + 0.3, **fields)
        meta = {"agentType": "worker", "name": name, "description": name, "requestShape": "background"}
        if mate:
            meta.update(taskKind="in_process_teammate")
        elif last[1] is not None:
            meta["finished"] = True
        for path, text in ((self.folder / f"agent-{agent}.meta.json", json.dumps(meta)),
                           (self.folder / f"agent-{agent}.jsonl", "".join(json.dumps(r) + "\n" for r in rows))):
            path.write_text(text, encoding="utf-8")
            at = self.now - (still or (last[0] - 0.2 if last[1] is not None else 0))
            os.utime(path, (at, at))

    def returned(self, agent, text, ts, head=None, save_note=None):
        self.n += 1
        event = {"op": "returned", "session": SID, "ts": ts, "id": f"{agent}-{self.n}", "agent_id": agent,
                 "head": ll.return_head(text) if head is None else head, "saved": None, "masked": 0,
                 "save_note": save_note}
        if event["id"] not in {ev["id"] for ev in self.events("returned")}:
            ll.append_event(self.ledger(), event)

    def put(self, part, *turns, **kw):
        self.lane(self.ids[part], self.names[part], self.prompts[part], *turns, **kw)

    # the states of a loop
    def impl_rests(self, **kw):
        self.put("review", (300, WAIT), (100, None))
        self.put("impl", (300, HAND1), **kw)

    def both_rest(self, **kw):
        self.put("review", (300, WAIT), (100, "the tree is dirty (ran)"), **kw)
        self.put("impl", (300, HAND1), **kw)

    def ended(self, **kw):
        self.put("review", (300, WAIT), (200, SAID1), (100, SAID2))
        self.put("impl", (300, HAND1), (150, HAND2), (50, FINAL), **kw)

    # --- the stop and the commands --------------------------------------------------------------------------
    @contextlib.contextmanager
    def here(self):
        with mock.patch.dict(os.environ, self.env(), clear=True), contextlib.chdir(self.top):
            yield

    def tasks(self, *running, more=()):
        return [{"id": self.ids[p], "type": "teammate" if self.MATE else "subagent", "status": "running",
                 "description": self.names[p]} for p in running] + list(more)

    def payload(self, *running, more=(), last=""):
        return {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.top),
                "hook_event_name": "Stop", "stop_hook_active": False, "last_assistant_message": last,
                "background_tasks": self.tasks(*running, more=more)}

    def stop(self, *running, by=None, **kw):
        """What the lane part of the Stop hook answers: {} for a silent pass."""
        with self.here():
            return (by or hook).lane_part(self.payload(*running, **kw), str(self.root), str(self.home)) or {}

    def blocked(self, *running, **kw):
        out = self.stop(*running, **kw)
        self.assertEqual("block", out.get("decision"), out)
        return out["reason"]

    def noticed(self, *running, **kw):
        """The notice text of a stop that passes ("" for none)."""
        out = self.stop(*running, **kw)
        self.assertNotIn("decision", out, out)
        return out.get("systemMessage", "")

    def lanes(self, *args, code=OK):
        out, err = io.StringIO(), io.StringIO()
        with self.here(), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            found = ll.main([str(a) for a in args])
        proc = types.SimpleNamespace(stdout=out.getvalue(), stderr=err.getvalue(),
                                     lines=(out.getvalue() + err.getvalue()).splitlines())
        self.assertEqual(code, found, proc)
        if args[0] == "settle":
            self.assertLessEqual(len(proc.lines), MAX_LINES, proc.lines)
        return proc

    # --- verdicts -------------------------------------------------------------------------------------------
    def file(self, n, h=0, line2=None, key="demo", body=""):
        path = self.area / (f"{key}-verdict.md" if n == 1 else f"{key}-verdict.r{n}.md")
        path.write_text(f"Additional instructions received: 0\n{line2 or f'H {h} · M 0 · L 0'}\nround {n} {body}\n",
                        encoding="utf-8")
        return path

    def rows_of(self, key="demo"):
        path = self.state / "review-rounds.tsv"
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        return [tuple(ln.split("\t")[1:3]) for ln in lines if ln.startswith(f"{key}\t")]

    def record(self, path):
        rr = load("review_rounds")
        with self.here(), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, rr.main(["record", str(path.parent), str(path)]))

    def assertNothingWritten(self, key="demo"):
        self.assertEqual([], self.rows_of(key))
        self.assertEqual([], self.events("done"))

    def assertSettled(self, proc, *said):
        """Both lanes marked, and the rounds in one line."""
        self.assertEqual({self.ids["impl"], self.ids["review"]}, {ev["agent_id"] for ev in self.events("done")})
        self.assertTrue(proc.lines[0].startswith("settled: "), proc.lines)
        for part in self.ids:
            self.assertIn(f"{self.names[part]} ({self.ids[part]})", proc.lines[0])
        self.assertEqual("demo " + ", ".join(said), proc.lines[1])


class RestTests(LoopCase):
    """One lane rests and the other runs: no return, nothing to handle, and a row may wait on it."""

    def test_pass_1_a_resting_lane_says_nothing(self):
        self.impl_rests()
        self.assertEqual("", self.noticed("review"))
        self.put("review", (300, WAIT))
        self.put("impl", (300, None))
        self.assertEqual("", self.noticed("impl"))

    def test_pass_1_the_rest_counts_at_once(self):
        self.put("review", (300, WAIT), (1, None))
        self.put("impl", (2, HAND1))
        self.assertEqual("", self.noticed("review"))

    def test_pass_2_a_row_waits_on_the_resting_lane(self):
        self.impl_rests()
        self.row("next-unit", "lane", self.names["impl"])
        self.assertEqual("", self.noticed("review"))

    def test_pass_3_a_files_row_meets_the_resting_lanes_files(self):
        self.impl_rests()
        self.row("same-file", "files", self.names["impl"], files=[str(self.path)])
        self.assertEqual("", self.noticed("review"))

    def test_pass_4_a_second_rest_after_a_pending_mark(self):
        self.impl_rests()
        self.row("next-unit", "lane", self.names["impl"])
        self.event("pending", name=self.names["impl"], agent_id=self.ids["impl"], note="the loop runs",
                   returned_at=self.now - 299)
        self.now = time.time() + 1
        self.put("impl", (300, HAND1), (0.9, HAND2))
        self.now = time.time()
        self.assertEqual("", self.noticed("review"))

    def test_pass_5_pending_needs_no_mark(self):
        self.impl_rests()
        proc = self.lanes("pending", self.names["impl"], "--note", "the loop runs")
        self.assertIn("its loop runs, so it needs no mark", proc.stdout)
        self.assertEqual([], self.events("pending"))

    def test_pass_5_a_close_line_for_pending_does_not_block(self):
        self.impl_rests()
        said = self.noticed("review", last=f"lane-close: pending {self.ids['impl']} --note \"the loop runs\"")
        self.assertIn("its loop runs, so it needs no mark", said)
        self.assertEqual([], self.events("pending"))

    def test_pass_6_watch_waits_for_the_end_or_the_stop(self):
        self.impl_rests()
        self.lanes("watch", "--timeout-min", "0", code=TIMEOUT)
        self.both_rest()
        self.assertIn(self.ids["impl"], self.lanes("watch", "--timeout-min", "0").stdout)
        self.ended()
        self.assertIn(self.ids["impl"], self.lanes("watch", "--timeout-min", "0").stdout)

    def test_the_table_and_check_read_the_same_state(self):
        self.impl_rests()
        row = next(ln for ln in self.lanes("table").lines if self.ids["impl"] in ln)
        self.assertIn("| pending |", row)
        self.assertIn("check ok", self.lanes("check").stdout)

    def test_block_3_only_the_other_row_is_named(self):
        self.impl_rests()
        self.row("wu-3")
        reason = self.blocked("review")
        self.assertIn("1 problem(s)", reason)
        self.assertIn("waiting row wu-3", reason)
        self.assertNotIn("returned lane", reason.split("\nWays out:")[0])

    def test_a_stale_other_lane_does_not_hold(self):
        self.put("review", (4000, WAIT), (3900, None), still=3900)
        self.put("impl", (300, HAND1))
        self.row("next-unit", "lane", self.names["impl"])
        self.assertIn(f"{self.names['impl']} is returned", self.blocked())
        self.assertNotIn("pair loop", self.stop().get("reason", ""))

    def test_an_ended_loop_does_not_hold(self):
        """The implementation lane gave its last return while the review lane still works."""
        self.put("review", (300, WAIT), (100, None))
        self.put("impl", (300, HAND1), (50, FINAL))
        self.row("next-unit", "lane", self.names["impl"])
        self.assertIn(f"{self.names['impl']} is returned", self.blocked("review"))

    def test_a_lane_marked_done_does_not_hold(self):
        self.impl_rests()
        self.lanes("done", self.names["impl"])
        self.row("next-unit", "lane", self.names["impl"])
        self.assertIn(f"{self.names['impl']} is returned", self.blocked("review"))

    def test_pass_13_a_message_after_the_end_opens_the_loop_again(self):
        self.put("impl", (300, HAND1), (150, HAND2), (50, FINAL), (20, None))
        self.put("review", (300, WAIT), (200, SAID1), (100, SAID2), (20, "Waiting for the fix (read)"))
        self.row("next-unit", "lane", self.names["review"])
        self.assertEqual("", self.noticed("impl"))
        self.put("review", (300, WAIT), (100, SAID2), (10, None))
        self.put("impl", (300, HAND1), (50, FINAL), (20, HAND2))
        self.assertEqual("", self.noticed("review"))

    def test_a_loop_that_cannot_be_judged_is_no_loop_and_says_so(self):
        self.impl_rests()
        with self.here(), mock.patch.object(ll, "loop_open", side_effect=KeyError("x")):
            out = ll.stop_verdict(self.payload("review"), root=self.root, home=self.home)
        said = [ln for ln in out["notices"] if "could not judge" in ln]
        self.assertEqual(1, len(said), out)
        self.assertIn("demo", said[0])
        self.assertIn(self.names["impl"], out["returned"])
        self.both_rest()
        with self.here(), mock.patch.object(ll, "loop_open", side_effect=KeyError("x")):
            out = ll.stop_verdict(self.payload(), root=self.root, home=self.home)
        self.assertEqual(1, len([ln for ln in out["notices"] if "could not judge" in ln]), out)
        self.assertEqual(["returned-lane"], out["codes"])


class StoppedTests(LoopCase):
    """Both lanes rest and no last return came."""

    def test_a_loop_that_cannot_be_judged_shows_the_returns_a_loop_left_out(self):
        self.put("review", (300, WAIT), (100, "the tree is dirty (ran)"))
        self.put("impl", (300, HAND1), (90, HAND2))
        self.row("wu-3")
        with self.here(), mock.patch.object(ll, "loop_open", side_effect=KeyError("x")):
            out = ll.stop_verdict(self.payload(), root=self.root, home=self.home)
        for part in self.ids:
            item = next(text for text in out["block"] if f"({self.ids[part]})" in text)
            self.assertIn("2 return(s) not shown yet", item)

    def test_block_1_once_with_both_ids_and_the_ways(self):
        self.put("review", (300, WAIT), (2, "the tree is dirty (ran)"))
        self.put("impl", (3, HAND1))
        reason = self.blocked()
        line = next(ln for ln in reason.splitlines() if "pair loop demo" in ln)
        for part in self.ids:
            self.assertIn(f"{self.names[part]} ({self.ids[part]})", line)
        self.assertIn("message", line)
        self.assertIn(f"settle {self.ids['impl']}", line)
        self.assertIn("the tree is dirty", reason)
        self.assertEqual(2, len(self.events("shown")))
        for _ in range(2):
            self.assertEqual("", self.noticed())

    def test_block_1_check_names_it(self):
        self.both_rest()
        self.assertIn("pair loop demo", self.lanes("check", code=INVALID).stdout)

    def test_block_1_stays_one_block_beside_older_returns(self):
        for n in range(3):
            self.lane(f"a{n:016x}", f"old-{n}", "work", (800 - n, "old (ran)"), mate=False)
        self.both_rest()
        self.assertIn("pair loop demo", self.blocked())
        self.assertNotIn("pair loop demo", self.stop().get("reason", ""))

    def test_without_a_return_record_it_is_the_notice(self):
        self.both_rest(record=False)
        said = self.noticed()
        self.assertIn("2 finished lane(s)", said)

    def test_a_loop_the_main_session_marked_is_not_stopped(self):
        for args in (("done", self.names["review"]), ("done", self.names["impl"]), ("baseline",),
                     ("pending", self.names["review"], "--note", "I will wake it")):
            with self.subTest(args=args[:2]):
                self.ledger().unlink(missing_ok=True)
                self.both_rest()
                self.lanes(*args)
                self.assertNotIn("pair loop", self.noticed())

    def test_a_message_on_its_way_is_no_stop(self):
        for part in self.ids:
            with self.subTest(part=part):
                self.both_rest()
                self.message(self.names[part])
                self.assertNotIn("pair loop", self.noticed())
                self.transcript.write_text("".join(self.transcript.read_text(encoding="utf-8").splitlines(True)[:1]),
                                           encoding="utf-8")

    def test_a_stale_lane_is_no_stop(self):
        self.put("review", (4000, WAIT), (3900, None), still=3900)
        self.put("impl", (300, HAND1))
        self.assertNotIn("pair loop", self.noticed())

    def test_block_2_a_background_run_beside_it(self):
        self.both_rest()
        self.assertIn("main idle", self.blocked(more=[SHELL]))
        self.assertIn("main idle", self.blocked(more=[SHELL]))

    def test_block_1_names_the_mark_for_a_lane_that_wakes_by_itself(self):
        self.both_rest()
        line = next(ln for ln in self.blocked().splitlines() if "pair loop demo" in ln)
        self.assertIn(" pending <agent id> --note \"<why>\"`", line)
        self.lanes("pending", self.ids["impl"], "--note", "its own run goes on")
        self.assertEqual([self.ids["impl"]], [ev["agent_id"] for ev in self.events("pending")])

    def test_block_9_a_row_on_an_ended_lane(self):
        self.ended()
        self.row("next-unit", "lane", self.names["impl"])
        reason = self.blocked()
        self.assertIn(f"{self.names['impl']} is returned", reason)
        self.assertNotIn("pair loop", reason)

    def test_pass_8_the_last_return_is_the_one_shown(self):
        self.ended()
        self.row("wu-3")
        reason = self.blocked()
        self.assertIn("| return file: /x/demo-return.md", reason)
        for old in (WAIT, HAND1, SAID1, HAND2):
            self.assertNotIn(old, reason)
        self.assertIn(f"settle {self.ids['impl']}`", reason)


class LastTextTests(LoopCase):
    """Whether the implementation lane gave its last return, when its text is not in the transcript."""

    def answer(self, text, **kw):
        self.ledger().unlink(missing_ok=True)
        self.put("review", (300, WAIT), (100, SAID2))
        self.put("impl", (300, HAND1), (50, text), handback=True, **kw)
        return self.stop()

    def handback_state(self):
        if self.MATE:
            self.skipTest("a teammate's return is read from its end_turn record")

    def test_a_handback_with_the_last_return_is_the_end(self):
        self.handback_state()
        self.assertIn("2 finished lane(s)", self.answer(FINAL).get("systemMessage", ""))

    def test_a_whole_head_without_the_line_is_an_open_loop(self):
        self.handback_state()
        self.assertIn("pair loop demo", self.answer(HAND2).get("reason", ""))

    def test_the_line_in_bold_is_the_last_return_too(self):
        for line in ("**return file**: /x/demo-return.md", "**return file:** /x/demo-return.md",
                     "`return file`: /x/demo-return.md"):
            with self.subTest(line=line):
                self.ledger().unlink(missing_ok=True)
                self.both_rest()
                self.put("impl", (300, HAND1), (50, f"rounds: 1 (ran)\n{line}"))
                self.assertIn("2 finished lane(s)", self.noticed())

    def test_what_cannot_be_known_is_read_as_the_end(self):
        self.handback_state()
        for label, text, kw in (("no record", HAND2, {"record": False}),
                                ("a cut head", "\n".join(["line"] * 30), {}),
                                ("masking failed", HAND2, {"head": ll.MASK_FAILED_HEAD, "save_note": MASK_FAILED})):
            with self.subTest(label):
                self.assertNotIn("pair loop", self.answer(text, **kw).get("reason", ""))


class SettleTests(LoopCase):
    """`lanes settle <either lane>`: every round in order, then both marks."""

    def test_pass_7_one_command_and_a_second_one_writes_nothing(self):
        for first, second in (("impl", "review"), ("review", "impl")):
            with self.subTest(first=first):
                shutil.rmtree(self.state / "review-archive", ignore_errors=True)
                (self.state / "review-rounds.tsv").unlink(missing_ok=True)
                self.ledger().unlink(missing_ok=True)
                self.ended(), self.file(1, 1), self.file(2, 0)
                proc = self.lanes("settle", self.names[first])
                self.assertSettled(proc, "r1: H 1 · M 0 · L 0", "r2: H 0 · M 0 · L 0")
                self.assertEqual("next: proceed", proc.lines[2])
                self.assertEqual([("1", "1"), ("2", "0")], self.rows_of())
                self.assertEqual("", self.noticed())
                before = self.ledger().read_bytes()
                proc = self.lanes("settle", self.names[second])
                self.assertEqual(before, self.ledger().read_bytes())
                self.assertEqual([("1", "1"), ("2", "0")], self.rows_of())
                self.assertIn("(already recorded)", proc.lines[1])
                self.assertIn("(already marked done)", proc.lines[0])

    def test_the_rows_that_waited_on_either_lane_are_named(self):
        self.ended(), self.file(1, 0)
        self.row("one", "lane", self.names["impl"])
        self.row("two", "lane", self.names["review"])
        self.assertIn("waiting on it: one, two", self.lanes("settle", self.names["impl"]).lines)

    def test_block_4_a_missing_round_stops_it_before_anything_is_written(self):
        self.ended(), self.file(2, 0)
        proc = self.lanes("settle", self.names["impl"], code=USAGE)
        self.assertNothingWritten()
        self.assertIn(str(self.area / "demo-verdict.md"), proc.stderr)
        self.assertIn("save that message as the file", proc.stderr)
        self.file(1, 1)
        self.lanes("settle", self.names["impl"])
        self.assertEqual([("1", "1"), ("2", "0")], self.rows_of())

    def test_block_5_a_refused_round_stops_it_there(self):
        self.ended(), self.file(1, 1), self.file(2, line2="no counts")
        proc = self.lanes("settle", self.names["impl"], code=USAGE)
        self.assertEqual(["demo r1: H 1 · M 0 · L 0"], proc.stdout.splitlines())
        self.assertIn("round 2 is not recorded", proc.stderr)
        self.assertIn("second line", proc.stderr)
        self.assertIn("same command again", proc.stderr)
        self.assertEqual([("1", "1")], self.rows_of())
        self.assertEqual([], self.events("done"))
        self.file(2, 0)
        self.assertSettled(self.lanes("settle", self.names["impl"]), "r1: H 1 · M 0 · L 0 (already recorded)",
                           "r2: H 0 · M 0 · L 0")

    def test_block_5_no_round_after_a_refused_one_is_recorded(self):
        self.ended(), self.file(1, line2="no counts"), self.file(2, 0)
        self.assertIn("round 1 is not recorded", self.lanes("settle", self.names["impl"], code=USAGE).stderr)
        self.assertNothingWritten()

    def test_block_6_a_ledger_with_other_rounds(self):
        for label, recorded in (("round 2 alone", (2,)), ("both, reversed", (2, 1))):
            with self.subTest(label):
                (self.state / "review-rounds.tsv").unlink(missing_ok=True)
                self.ended(), self.file(1, 1), self.file(2, 0)
                for n in recorded:
                    self.record(self.area / ("demo-verdict.md" if n == 1 else "demo-verdict.r2.md"))
                before = self.rows_of()
                proc = self.lanes("settle", self.names["impl"], code=USAGE)
                self.assertEqual(before, self.rows_of())
                self.assertEqual([], self.events("done"))
                self.assertIn(f"holds {len(recorded)} round(s) of demo", proc.stderr)
                self.assertIn("review status", proc.stderr)
                for part in self.ids:
                    self.assertIn(f"lanes done {self.ids[part]}", proc.stderr)
                self.assertNotIn("same command again", proc.stderr)

    def test_block_7_a_loop_that_runs(self):
        self.impl_rests()
        self.file(1, 1)
        for part in self.ids:
            with self.subTest(part=part):
                self.assertIn("still runs", self.lanes("settle", self.names[part], code=NOT_FOUND).stderr)
                self.assertNothingWritten()

    def test_a_stale_lane_is_closed_first(self):
        self.put("review", (4000, WAIT), (3900, None), still=3900)
        self.put("impl", (300, FINAL))
        self.file(1, 0)
        for part in self.ids:
            proc = self.lanes("settle", self.names[part], code=NOT_FOUND)
            self.assertIn(f"lanes done {self.ids['review']}", proc.stderr)
            self.assertNothingWritten()
        self.lanes("done", self.names["review"])
        self.lanes("settle", self.names["impl"])
        self.assertEqual([("1", "0")], self.rows_of())

    def test_block_10_the_list_of_rounds_cannot_be_used(self):
        self.ended(), self.file(1, 1)
        text = self.state / "pair" / "demo-review.md"
        whole = text.read_text(encoding="utf-8")
        for label, body in (("missing", None), ("not text", b"\xff\xfe"), ("no list", b"nothing here\n"),
                            ("another key", whole.replace("demo-verdict", "other-verdict").encode("utf-8"))):
            with self.subTest(label):
                text.unlink(missing_ok=True)
                if body is not None:
                    text.write_bytes(body)
                proc = self.lanes("settle", self.names["impl"], code=NOT_FOUND)
                self.assertIn(str(text), proc.stderr)
                self.assertIn("review record", proc.stderr)
                self.assertNothingWritten()

    def review_text(self, *changes):
        path = self.state / "pair" / "demo-review.md"
        text = path.read_text(encoding="utf-8")
        for old, new in changes:
            self.assertIn(old, text)
            text = text.replace(old, new)
        path.write_text(text, encoding="utf-8")

    def test_a_round_of_the_list_that_cannot_be_read_stops_it(self):
        whole = (self.state / "pair" / "demo-review.md").read_text(encoding="utf-8")
        last = f"- round 2: {self.area / 'demo-verdict.r2.md'}"
        for label, line, said in (("no file", "- round 2:", "- round 2:"), ("no number", last.replace("2:", "two:"), "- round two:"),
                                  ("a relative file", "- round 2: demo-verdict.r2.md", "- round 2: demo-verdict.r2.md"),
                                  ("no line", "", "round 2")):
            with self.subTest(label):
                (self.state / "pair" / "demo-review.md").write_text(whole, encoding="utf-8")
                self.review_text((last, line))
                self.ended(), self.file(1, 0)
                proc = self.lanes("settle", self.names["impl"], code=NOT_FOUND)
                self.assertIn(said, proc.stderr)
                self.assertNothingWritten()

    def test_a_list_that_starts_past_the_ledger_is_refused(self):
        """No verdict file is there, the list starts at round 3 and the ledger holds no round."""
        self.review_text(("First round of this run: 1. Last round: 2.", "First round of this run: 3. Last round: 3."),
                         (f"- round 1: {self.area / 'demo-verdict.md'}\n", ""),
                         (f"- round 2: {self.area / 'demo-verdict.r2.md'}", f"- round 3: {self.area / 'demo-verdict.r3.md'}"))
        self.ended()
        proc = self.lanes("settle", self.names["impl"], code=USAGE)
        self.assertIn("holds 0 round(s) of demo", proc.stderr)
        self.assertNothingWritten()

    def test_pass_9_the_last_rounds_file_is_not_there(self):
        self.ended(), self.file(1, 1)
        proc = self.lanes("settle", self.names["impl"])
        self.assertEqual({self.ids["impl"], self.ids["review"]}, {ev["agent_id"] for ev in self.events("done")})
        self.assertTrue(proc.lines[1].startswith("demo r1: H 1 · M 0 · L 0, r2: no file"), proc.lines)
        self.assertIn("demo-verdict.r2.md", proc.lines[1])  # H is left: its verdict may have come as a message
        self.assertEqual([("1", "1")], self.rows_of())
        self.file(2, 0)  # saved after it: the same command records it
        self.lanes("settle", self.names["impl"])
        self.assertEqual([("1", "1"), ("2", "0")], self.rows_of())

    def test_pass_9_a_loop_that_ended_in_round_1(self):
        self.put("review", (300, WAIT), (200, "Round 1: H 0 sent (ran)"))
        self.put("impl", (300, HAND1), (50, FINAL))
        self.file(1, 0)
        self.assertSettled(self.lanes("settle", self.names["impl"]), "r1: H 0 · M 0 · L 0", "r2: no file")

    def test_a_stopped_loop_can_be_settled(self):
        self.both_rest(), self.file(1, 1)
        self.lanes("settle", self.names["review"])
        self.assertEqual([("1", "1")], self.rows_of())
        self.assertEqual("", self.noticed())

    def test_an_explicit_verdict_is_todays_settle(self):
        self.impl_rests()
        proc = self.lanes("settle", self.names["impl"], "--verdict", self.file(1, 1))
        self.assertEqual([f"settled: {self.names['impl']} ({self.ids['impl']})", "demo r1: H 1 · M 0 · L 0"],
                         proc.lines[:2])
        self.assertEqual([self.ids["impl"]], [ev["agent_id"] for ev in self.events("done")])

    def test_no_next_step_while_a_later_rounds_verdict_may_be_missing(self):
        """r1 left H, so `next:` would send the loop into a round 2 that may have run."""
        self.ended(), self.file(1, 1)
        self.assertNotIn("next:", self.lanes("settle", self.names["impl"]).stdout)
        self.file(2, 0)
        self.assertIn("next: proceed", self.lanes("settle", self.names["impl"]).lines)

    def test_a_failed_mark_says_so_and_the_rerun_finishes(self):
        self.ended(), self.file(1, 0)
        with mock.patch.object(ll,"append_event", side_effect=OSError("disk full")):
            self.assertIn("not written", self.lanes("settle", self.names["impl"], code=WRITE).stderr)
        self.assertSettled(self.lanes("settle", self.names["impl"]), "r1: H 0 · M 0 · L 0 (already recorded)",
                           "r2: no file")


class FilledCommandTests(LoopCase):
    """The settle command the stop fills in, and `settle` that finds the verdict by itself, for a lane outside a
    loop."""
    KEY = "x-goal"

    def lone(self, *lines, agent=LONE, name="x-goal-opus-high", turns=((60, "done (ran)"),), **kw):
        self.lane(agent, name, "\n".join((*lines, "Review it.")), *turns, **kw)

    def line(self, n=1, key=KEY):
        return f"Verdict file: {self.area / (f'{key}-verdict.md' if n == 1 else f'{key}-verdict.r{n}.md')}"

    def test_pass_10_the_notice_the_block_and_check_name_the_verdict_and_settle_records_it(self):
        self.lone(self.line())
        path = self.file(1, 0, key=self.KEY)
        words = f"settle {LONE} --verdict {shlex.quote(str(path))}"
        self.assertIn(f"(`lanes {words}`)", self.noticed())
        self.assertIn(words, self.lanes("check", code=INVALID).stdout)
        self.row("wu-3")
        self.assertIn(f" {words}`", self.blocked())
        proc = self.lanes("settle", LONE)
        self.assertEqual([f"settled: x-goal-opus-high ({LONE})", "x-goal r1: H 0 · M 0 · L 0", "next: proceed"],
                         proc.lines)
        self.assertEqual([("1", "0")], self.rows_of(self.KEY))

    def only_marks(self, *also):
        self.assertIn(f"(`lanes settle {LONE}`)", self.noticed())
        before = self.rows_of(self.KEY)
        proc = self.lanes("settle", LONE)
        self.assertEqual(before, self.rows_of(self.KEY))
        self.assertEqual(f"settled: x-goal-opus-high ({LONE})", proc.lines[0])
        for words in also:
            self.assertIn(words, "\n".join(proc.lines[1:]))
        self.assertEqual(bool(also), len(proc.lines) > 1, proc.lines)
        self.assertEqual([LONE], [ev["agent_id"] for ev in self.events("done")])

    def test_pass_11_no_verdict_file(self):
        self.lone(self.line())
        self.only_marks()

    def test_pass_11_no_verdict_line(self):
        self.lone(f"Order file: {self.path}")
        self.only_marks()

    def test_two_verdict_lines_name_no_file(self):
        self.lone(self.line(), self.line(key="y-goal"))
        self.file(1, 0, key=self.KEY)
        self.only_marks()

    def test_a_recorded_verdict_is_not_filled_in_again(self):
        self.lone(self.line())
        self.record(self.file(1, 0, key=self.KEY))
        self.only_marks()

    def test_a_structure_verdict_is_not_filled_in(self):
        self.lone(self.line(key="x-structure"))
        self.file(1, 0, key="x-structure")
        self.only_marks()

    def test_a_broken_ledger_marks_the_lane_and_says_so(self):
        self.lone(self.line()), self.file(1, 0, key=self.KEY)
        (self.state / "review-rounds.tsv").write_text("broken\n", encoding="utf-8")
        self.assertIn(f"(`lanes settle {LONE}`)", self.noticed())
        self.assertIn("not recorded", "\n".join(self.lanes("settle", LONE).lines))

    def test_the_file_of_a_later_round_of_the_same_lane(self):
        self.lone(self.line(), turns=((300, "r1 (ran)"), (60, "r2 (ran)")))
        self.record(self.file(1, 1, key=self.KEY))
        path = self.file(2, 0, key=self.KEY)
        self.assertIn(f"--verdict {shlex.quote(str(path))}`", self.noticed())
        self.lanes("settle", LONE)
        self.assertEqual([("1", "1"), ("2", "0")], self.rows_of(self.KEY))

    def test_the_named_file_wins_over_the_ledgers_count(self):
        """One file recorded twice: the ledger holds two rounds and the lane was given `.r2.md`."""
        self.record(self.file(1, 1, key=self.KEY))
        self.record(self.file(1, 1, key=self.KEY, body="again"))
        self.lone(self.line(2))
        self.file(2, 0, key=self.KEY)
        self.lanes("settle", LONE)
        self.assertEqual([("1", "1"), ("2", "1"), ("3", "0")], self.rows_of(self.KEY))

    def test_an_earlier_file_that_is_not_recorded_is_named(self):
        self.lone(self.line(2))
        self.file(2, 0, key=self.KEY)
        first = self.area / f"{self.KEY}-verdict.md"
        for label in ("not there", "there"):
            with self.subTest(label):
                if label == "there":
                    self.file(1, 1, key=self.KEY)
                self.assertIn(f"(`lanes settle {LONE}`)", self.noticed())
                proc = self.lanes("settle", LONE, code=USAGE)
                self.assertIn(str(first), proc.stderr)
                self.assertIn(f"lanes done {LONE}", proc.stderr)
                self.assertNothingWritten(self.KEY)
        self.record(first)
        self.lanes("settle", LONE)
        self.assertEqual([("1", "1"), ("2", "0")], self.rows_of(self.KEY))

    def test_the_file_of_a_lane_that_still_works_is_left_alone(self):
        self.record(self.file(1, 1, key=self.KEY))
        self.file(2, 0, key=self.KEY)
        other = "a00000000000000d1"
        self.lone(self.line())
        self.lone(self.line(2), agent=other, name="x-goal-2-opus-high", turns=((40, None),), mate=False)
        self.assertIn(f"(`lanes settle {LONE}`)", self.noticed(more=[{"id": other, "type": "subagent",
                                                                     "status": "running"}]))
        proc = self.lanes("settle", LONE)
        self.assertEqual([("1", "1")], self.rows_of(self.KEY))
        self.assertIn(other, "\n".join(proc.lines[1:]))

    def test_a_path_with_dots_names_the_same_file(self):
        self.record(self.file(1, 1, key=self.KEY))
        self.file(2, 0, key=self.KEY)
        other = "a00000000000000d1"
        self.lone(self.line())
        self.lone(f"Verdict file: {self.area}/../{self.area.name}/{self.KEY}-verdict.r2.md", agent=other,
                  name="x-goal-2-opus-high", turns=((40, None),), mate=False)
        self.assertIn(other, "\n".join(self.lanes("settle", LONE).lines[1:]))
        self.assertEqual([("1", "1")], self.rows_of(self.KEY))

    def test_the_file_of_another_returned_lane_is_left_to_it(self):
        """The first lane's round is recorded and the second lane's is not; settling the first one again must not take
        the second one's file, nor a later file of that key."""
        other = "a00000000000000d1"
        self.record(self.file(1, 1, key=self.KEY))
        self.lone(self.line())
        self.lone(self.line(2), agent=other, name="x-goal-2-opus-high", turns=((40, "r2 (ran)"),))
        path = self.file(2, 0, key=self.KEY)
        said = self.noticed()
        self.assertIn(f"(`lanes settle {LONE}`)", said)
        self.assertIn(f"(`lanes settle {other} --verdict {shlex.quote(str(path))}`)", said)
        for _ in range(2):
            proc = self.lanes("settle", LONE)
            self.assertEqual([("1", "1")], self.rows_of(self.KEY))
            self.assertIn(other, "\n".join(proc.lines[1:]))
        self.assertEqual({LONE}, {ev["agent_id"] for ev in self.events("done")})
        self.lanes("settle", other)
        self.assertEqual([("1", "1"), ("2", "0")], self.rows_of(self.KEY))
        self.file(3, 0, key=self.KEY, body="later")
        self.lanes("settle", LONE)
        self.assertEqual(2, len(self.rows_of(self.KEY)))

    def test_an_earlier_review_lane_of_a_loop_started_again_finds_nothing(self):
        """The first run's review lane is in no pair any more; the new loop runs and wrote its round 1."""
        self.lane(LONE, "x-goal-opus-high", self.prompts["review"], (800, "Waiting for round 1 (read)"))
        self.impl_rests()
        self.file(1, 1)
        self.only_marks()
        self.assertEqual([], self.rows_of())

    def test_a_stale_lane_finds_nothing(self):
        self.lone(self.line(), turns=((4000, None),), still=3900)
        self.file(1, 0, key=self.KEY)
        self.lanes("settle", LONE)
        self.assertEqual([], self.rows_of(self.KEY))

    def test_pass_12_ten_lanes_have_their_command(self):
        for count in (5, 11):
            with self.subTest(count):
                for n in range(count):
                    self.lane(f"a{n:016x}", f"lane-{n:02}", "work", (100 - n, "done (ran)"), mate=False)
                said = self.noticed()
                self.assertEqual(min(count, 10), said.count("(`lanes settle a"))
                self.assertEqual(count == 11, "and 1 more (`lanes check`)" in said, said)
        check = self.lanes("check", code=INVALID).stdout
        for n in range(11):
            self.assertIn(f"lanes settle a{n:016x}", check)


class UnpairedTests(LoopCase):
    def test_pass_14_a_loop_lane_without_the_other_lane_is_todays_lane(self):
        self.put("review", (100, WAIT))
        self.file(1, 0)
        self.assertIn(self.names["review"], self.noticed())
        self.lanes("settle", self.names["review"])
        self.assertEqual([], self.rows_of(), "its file is the loop's, so it is not looked for")
        self.put("review", (300, WAIT), (100, SAID1))
        self.row("next-unit", "lane", self.names["review"])
        self.assertIn(f"{self.names['review']} is returned", self.blocked())

    def test_a_windows_path_names_the_loop_too(self):
        for part in self.ids:
            place = f"C:\\proj\\.improve\\state\\pair\\demo-{part}.md"
            self.prompts[part] = f"Order: C:\\proj\\demo-order.md\nLoop text: {place}\nYou are a lane."
            if os.sep == "/":  # the name is one file of the current folder there; the loop's launch is read from it
                (self.top / place).write_text("", encoding="utf-8")
                os.utime(self.top / place, (self.now - 9000, self.now - 9000))
        self.impl_rests()
        self.assertEqual("", self.noticed("review"))
        self.both_rest()
        self.assertIn("pair loop demo:", self.blocked())


class SameAnswerTests(LoopCase):
    """Where the answer must stay what it was, the scripts of BEFORE answer the same state too."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        proc = subprocess.run(["git", "-C", str(ROOT), "show", f"{BEFORE}:scripts/lane_ledger.py"], capture_output=True)
        if proc.returncode != 0:
            raise unittest.SkipTest(f"commit {BEFORE} cannot be read here")
        folder = Path(tempfile.mkdtemp(prefix="pairledger-before-")).resolve()
        cls.addClassCleanup(shutil.rmtree, folder, ignore_errors=True)
        for name in ("scripts", "baseline"):
            shutil.copytree(ROOT / name, folder / name, ignore=shutil.ignore_patterns("__pycache__"))
        (folder / "scripts" / "lane_ledger.py").write_bytes(proc.stdout)
        cls.before, cls.engine = load("hook_context", folder / "scripts"), str(folder / "scripts")

    def both(self, *running, **kw):
        """(the answer of BEFORE, today's) to one state."""
        kept = self.ledger().read_bytes() if self.ledger().exists() else None
        old = self.stop(*running, by=self.before, **kw)
        if kept is not None:
            self.ledger().write_bytes(kept)
        shutil.rmtree(self.root / "lanes" / "stop", ignore_errors=True)
        return old, self.stop(*running, **kw)

    def same(self, *running, **kw):
        """The two answers are alike but for the settle command (the one word of the notice, a line of its own in a
        block) and the engine's folder; today's is returned."""
        old, new = self.both(*running, **kw)
        text = json.dumps(old, ensure_ascii=False).replace(self.engine, str(ROOT / "scripts"))
        filled = re.sub(r"\\n  handle it: `[^`]*`", "", json.dumps(new, ensure_ascii=False))
        self.assertEqual(json.loads(text.replace("`lanes return ", "`lanes settle ")), json.loads(filled))
        return new

    def test_a_loop_whose_running_lane_is_not_listed_does_not_hide_an_idle_main(self):
        self.impl_rests(record=False)
        if not self.MATE:  # a background lane the stop does not list is stale, and at work while its transcript changes
            self.assertNotIn("main idle", self.same(more=[SHELL]).get("reason", ""))
            return
        old, new = ([ln for ln in out.get("reason", "").replace(self.engine, str(ROOT / "scripts")).splitlines()
                     if ln.startswith("- main idle")] for out in self.both(more=[SHELL]))
        self.assertEqual((1, 1), (len(old), len(new)))
        told = re.sub(r"; a lane that waits for it: `[^`]* pending <agent id> [^`]*`", "", old[0])
        self.assertNotEqual(old[0], told)
        self.assertEqual(told, new[0], "`lanes pending` writes nothing for a resting lane, so it is no way out")

    def test_the_run_row_lets_an_idle_main_beside_a_rest_pass(self):
        self.impl_rests(record=False)
        self.row("the-run", "run", SHELL["id"])
        self.assertNotIn("main idle", self.stop(more=[SHELL]).get("reason", ""))

    def started_again(self):
        """`pair start` ran once more 100 s ago, and only its implementation lane is there yet."""
        self.assertEqual(0, self.start(self.path).returncode)
        self.launched("demo", 100)
        self.ids["impl"] = f"a{self.names['impl']}-fedcba9876543210" if self.MATE else "a00000000000000a2"
        self.put("impl", (50, None))

    def test_a_loop_started_again_is_no_pair_with_an_earlier_lane(self):
        for label in ("one session", "the earlier lane in another session"):
            with self.subTest(label):
                self.setUp()
                self.both_rest()
                if label != "one session":
                    folder = self.transcript.with_name("22222222-2222-3333-4444-555555555555") / "subagents"
                    folder.mkdir(parents=True)
                    for path in list(self.folder.iterdir()):
                        path.rename(folder / path.name)
                self.started_again()
                self.row("next-unit", "lane", self.ids["review"])
                for out in self.both("impl"):
                    self.assertIn(f"{self.ids['review']} is returned", out.get("reason", ""))
                self.lanes("settle", self.ids["review"])
                self.assertEqual([self.ids["review"]], [ev["agent_id"] for ev in self.events("done")])

    def test_two_loops_that_stop_together_block_once(self):
        """Four returns not shown yet, and a block shows three heads."""
        self.both_rest()
        calls = self.started(self.order("other"))[0]
        self.launched("other", 9000)
        for part, call, end in zip(("impl", "review"), calls, ("c", "d")):
            self.names[part], self.prompts[part] = call["name"], call["prompt"]
            self.ids[part] = f"a{call['name']}-0123456789abcdef" if self.MATE else f"a00000000000000{end}9"
        self.both_rest()
        old, new = self.both()
        self.assertNotIn("decision", old)
        self.assertEqual("block", new.get("decision"), new)
        for name in ("demo", "other"):
            self.assertIn(f"pair loop {name}: stopped", new["reason"])
        for by in (self.before, None):
            out = self.stop(by=by)
            self.assertNotIn("decision", out, out)
        self.assertIn("1 finished lane(s)", out["systemMessage"])  # the return whose head was not shown stays named
        self.put("impl", (300, HAND1), (1, HAND2))  # new activity: that loop stops once more, and it alone
        reason = self.blocked()
        self.assertIn("pair loop other: stopped", reason)
        self.assertNotIn("pair loop demo", reason)

    def test_a_row_on_a_rest_does_not_hide_an_idle_main_when_the_other_lane_is_not_listed(self):
        """The row passes as a row, but it is no waiting record: its lane rests only while the other one runs."""
        for label, rows in (("the lane", (("next-unit", self.names["impl"]),)),
                            ("a row that follows it", (("one", self.names["impl"]), ("two", "one")))):
            with self.subTest(label):
                self.ledger().unlink(missing_ok=True)
                self.impl_rests(record=False)
                for name, evidence in rows:
                    self.row(name, "lane", evidence)
                idle = ["main idle" in out.get("reason", "") for out in self.both(more=[SHELL])]
                self.assertEqual([self.MATE] * 2, idle)

    def test_a_row_on_a_rest_holds_while_the_other_lane_is_listed(self):
        self.impl_rests()
        self.row("next-unit", "lane", self.names["impl"])
        self.assertEqual("", self.noticed("review", more=[SHELL]))

    def test_an_idle_check_passes_while_the_other_lane_runs(self):
        self.impl_rests()
        self.assertEqual("", self.noticed("review", more=[SHELL]))

    def test_a_loop_that_ended_with_a_handback(self):
        if self.MATE:
            self.skipTest("a teammate's return is read from its end_turn record")
        self.ended(handback=True)
        self.assertIn("2 finished lane(s)", self.same()["systemMessage"])

    def test_a_lane_alone_and_an_ended_loop(self):
        self.put("review", (100, WAIT))
        self.same()
        self.row("next-unit", "lane", self.names["review"])
        self.same()

    def test_both_rest_with_no_record_beside_a_run(self):
        self.both_rest(record=False)
        self.assertIn("main idle", self.same(more=[SHELL])["reason"])


class NextLineTests(LoopCase):
    def test_the_next_line_names_the_settle_command_first(self):
        last = f"`<python> ~/.claude/scripts/devenv_engine.py lanes settle {self.names['impl']}`"
        self.assertIn("last return, the one with a `return file:` line", self.next_line)
        self.assertIn(last, self.next_line)
        self.assertLess(self.next_line.index(last), self.next_line.index(f"devenv_engine.py next {self.path}"))


for _case in (RestTests, StoppedTests, LastTextTests, SettleTests, FilledCommandTests, UnpairedTests, SameAnswerTests):
    _name = f"Mate{_case.__name__}"  # the same cases with teammate lanes
    globals()[_name] = type(_name, (_case,), {"MATE": True, "__module__": __name__})
del _case, _name


if __name__ == "__main__":
    unittest.main()
