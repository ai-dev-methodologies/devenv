"""Tests for a stop whose only problem is a finished lane's return (returnseen2): it passes with one notice line, writes
no shown record and leaves the turn's block count as it was, while every other stop is the stop of the commit before
this unit (BEFORE).

(a) the stops that pass now, (b) the stops with another problem beside a return, which block as they did, (c) the
comparison: the same states and inputs given to BEFORE's two scripts and to today's, stop by stop. Every run uses a
temporary HOME, project and state folder.
"""
import collections
import contextlib
import copy
import importlib.util
import io
import itertools
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(ROOT / "tests"))

import test_hook_context as stops  # noqa: E402  the helpers only; no test class of it is a name here
import test_msgcap as peers  # noqa: E402

BEFORE = "cf32de0"
SESSION = stops.SESSION
OTHER = "11111111-0000-4000-8000-000000000001"
SECRET = "words-only-the-return-holds"
REASON = stops.REASON
SHELL = {"id": "bsdvcikyj", "type": "shell", "status": "running", "command": "sleep 900"}
STALE_LINE = "remaining 5 min · done by 10:00 · ledger 000000000000"
FEEDBACK = "Stop hook feedback:\n[devenv] lane check: 1 problem(s) before this turn can end:\n- x"


def aid(n, prefix="a"):
    return f"{prefix}{n:016x}"


def stamp(at):
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def notice(lanes, scripts=SCRIPTS):
    """The one line, whole, for `lanes` [(name as shown, agent id)]."""
    named = ", ".join(f"{name} (`lanes return {agent}`)" for name, agent in lanes)
    return (f"[devenv] lane check: {len(lanes)} finished lane(s) whose return was neither shown nor marked handled "
            f"(no block): {named}; `lanes` is `{sys.executable} {scripts / 'lane_ledger.py'}`")


# --- (a), (b) --------------------------------------------------------------------------------------------------------
class ReturnCase(stops.LaneCase):
    """A session under the home's projects folder with an evidence seal, and the home's own state folder, so the
    `lanes` command and the Stop hook read one ledger."""

    ONE, TWO, THREE, FOUR = aid(0xb1), aid(0xb2), aid(0xb3), aid(0xb4)

    def setUp(self):
        super().setUp()
        self.root = self.home / ".claude" / "state"
        self.folder = self.home / ".claude" / "projects" / "-tmp-proj"
        self.folder.mkdir(parents=True)
        self.transcript = self.folder / f"{SESSION}.jsonl"
        self.at(10)
        self.other = self.folder / f"{OTHER}.jsonl"
        self.other.write_text('{"n": 1}\n' * 50, encoding="utf-8")
        self.row("held", "declared", REASON)  # the ledger exists when the seal is made
        self.assertIsNone(stops.evidence_seal.start(self.payload(), self.root, self.home))
        self.turn = f"u-{time.time_ns()}"
        self.records({"type": "user", "uuid": self.turn, "origin": {"kind": "human"}, "turnOrigin": "human",
                      "timestamp": stamp(time.time()), "message": {"content": "go on"}},
                     stops.usage_record(100_000))

    def returned(self, agent, name, head=SECRET, record=True):
        """A finished background lane, with a return record (`head` None: one without a readable text) or none; the
        record's id."""
        self.lane(agent, name, finished=True)
        if not record:
            return None
        rid = f"{agent}-{time.time_ns()}-r"
        stops.lane_ledger.append_event(self.ledger(), {
            "op": "returned", "session": SESSION, "ts": time.time(), "id": rid, "agent_id": agent,
            "head": None if head is None else stops.lane_ledger.return_head(head), "saved": None, "masked": 0,
            "save_note": None})
        return rid

    def count_file(self):
        return self.root / "lanes" / "stop" / f"{SESSION}.json"

    def counted(self, count, **more):
        self.count_file().parent.mkdir(parents=True, exist_ok=True)
        data = {"turn": self.turn, "count": count, "last_stop": time.time() - 5, **more}
        self.count_file().write_text(json.dumps(data), encoding="utf-8")
        return data

    def count(self):
        data = json.loads(self.count_file().read_text(encoding="utf-8"))
        self.assertEqual({"turn", "count", "last_stop"}, set(data))
        self.assertLess(abs(time.time() - data["last_stop"]), 60)
        return data["turn"], data["count"]

    def shown(self):
        return [ev["id"] for ev, _ in stops.lane_ledger.read_events(self.ledger()) if ev["op"] == "shown"]

    def lines(self, **changes):
        """The notice lines of a stop that passes and writes nothing into the ledger."""
        before = self.ledger().read_bytes()
        proc, out = self.stop(**changes)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertNotIn("decision", out or {})
        self.assertEqual(before, self.ledger().read_bytes())
        self.assertNotIn(SECRET, proc.stdout)
        return out["systemMessage"].split("\n") if out else []

    def lanes(self, *args):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), CLAUDE_CODE_SESSION_ID=SESSION)
        env.pop("CLAUDE_CONFIG_DIR", None)
        proc = subprocess.run([sys.executable, str(SCRIPTS / "lane_ledger.py"), *args], capture_output=True, text=True,
                              encoding="utf-8", env=env, cwd=str(self.proj), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)


class ReturnOnlyTests(ReturnCase):
    def test_a_return_alone_passes_with_one_line_and_nothing_is_recorded_as_shown(self):
        self.returned(self.ONE, "bg")
        for _ in range(2):  # nothing was recorded as shown: every stop says it again
            self.assertEqual([notice([("bg", self.ONE)])], self.lines())
            self.assertEqual((self.turn, 0), self.count())
        self.assertEqual([], self.shown())

    def test_a_return_without_a_record_passes_too(self):
        self.returned(self.ONE, "bg", record=False)
        self.assertEqual([notice([("bg", self.ONE)])], self.lines())

    def test_several_returns_are_one_line_and_every_command_has_the_agent_id(self):
        self.returned(self.ONE, "same")
        self.returned(self.TWO, "same", record=False)
        self.returned(self.THREE, "a\nb\u2028c")
        self.returned(self.FOUR, "\ud800")
        self.assertEqual([notice([("same", self.ONE), ("same", self.TWO), ("a\\nb\\u2028c", self.THREE),
                                  ("?", self.FOUR)])], self.lines())

    def test_the_count_of_the_turn_stays_and_the_next_block_goes_on_from_it(self):
        self.returned(self.ONE, "bg")
        for count in (1, 2, 3, 4):  # 4: past the cap
            with self.subTest(count=count):
                self.counted(count)
                self.assertEqual([notice([("bg", self.ONE)])], self.lines())
                self.assertEqual((self.turn, count), self.count())
        self.counted(2, turn="u-another-turn")
        self.lines()
        self.assertEqual((self.turn, 0), self.count())
        self.counted(1)
        self.lines()
        self.row("wu-3")
        self.assertIn("(lane block 2 of 3 this turn)", self.assert_blocked(*self.stop()))

    def test_without_a_turn_start_the_count_follows_the_rule_of_the_block(self):
        self.at(10)  # no turn start record in the transcript
        self.returned(self.ONE, "bg")
        for active, ago, want in ((False, 5, 2), (False, 700, 0), (True, 700, 2)):
            with self.subTest(active=active, ago=ago):
                self.counted(2, turn=None, last_stop=time.time() - ago)
                self.lines(stop_hook_active=active)
                self.assertEqual((None, want), self.count())

    def test_an_unreadable_record_beside_it_is_named_and_not_recorded(self):
        self.returned(self.ONE, "bg")
        self.returned(self.TWO, "mute", head=None)
        self.assertEqual([notice([("bg", self.ONE), ("mute", self.TWO)])], self.lines())
        self.assertEqual([], self.shown())

    def test_an_unreadable_record_alone_is_the_stop_it_was(self):
        rid = self.returned(self.ONE, "mute", head=None)
        proc, out = self.stop()
        self.assertEqual({"systemMessage": f"lane check: lane mute: return {rid} has no readable text, so it was not "
                                           "shown"}, out, proc.stderr)
        self.assertEqual([rid], self.shown())

    def test_a_count_file_that_is_broken_or_cannot_be_written_passes_without_a_word(self):
        self.returned(self.ONE, "bg")
        good = self.counted(2)
        for text in ("{corrupt", "[]", json.dumps(dict(good, last_stop="x")), json.dumps(dict(good, count=-1))):
            with self.subTest(text=text):
                self.count_file().write_text(text, encoding="utf-8")
                self.assertEqual([notice([("bg", self.ONE)])], self.lines())
                self.assertEqual((self.turn, 0), self.count())
        shutil.rmtree(self.count_file().parent)
        self.count_file().parent.write_text("not a folder", encoding="utf-8")
        self.assertEqual([notice([("bg", self.ONE)])], self.lines())
        self.assertEqual("not a folder", self.count_file().parent.read_text(encoding="utf-8"))

    def test_an_evidence_error_or_notice_does_not_make_it_block(self):
        self.returned(self.ONE, "bg")
        said = notice([("bg", self.ONE)])
        with self.subTest("a notice: a session whose start wrote no seal"):
            seals = self.root / "evidence-seal"
            for path in list(seals.iterdir()):
                path.unlink()
            (seals / f"{SESSION}.unsealed").write_text("", encoding="utf-8")
            lines = self.lines()
            self.assertEqual(2, len(lines), lines)
            self.assertIn("could not compare", lines[0])
            self.assertEqual(said, lines[1])
        with self.subTest("an error inside the check"), \
                mock.patch.object(stops.hook_context, "evidence_part", return_value=(None, "[devenv] evidence x")):
            out = stops.hook_context.decide(self.payload(last_assistant_message=None), self.root, self.home)
            self.assertEqual({"systemMessage": f"[devenv] evidence x; this stop passes\n{said}"}, out)
        self.assertEqual([], self.shown())

    def test_the_line_comes_after_the_other_notices_of_the_stop(self):
        self.returned(self.ONE, "bg")
        self.records(stops.usage_record(750_000))
        self.row("old")
        stops.lane_ledger.append_event(self.ledger(), {"op": "drop", "session": SESSION, "ts": time.time(),
                                                       "name": "old", "note": "gone"})
        self.assertEqual(["context 75%", "lane dropped: old (gone)", notice([("bg", self.ONE)])], self.lines())

    def test_a_return_marked_done_pending_or_baseline_has_no_line(self):
        for args, record in itertools.product((("done", self.ONE), ("pending", self.ONE, "--note", "woken later"),
                                               ("baseline",)), (True, False)):
            with self.subTest(args=args, record=record):
                self.setUp()
                self.returned(self.ONE, "bg", record=record)
                self.assertEqual([notice([("bg", self.ONE)])], self.lines())
                self.lanes(*args)
                self.assertFalse([line for line in self.lines() if "finished lane" in line])

    def test_the_lane_check_off_has_no_line(self):
        self.returned(self.ONE, "bg")
        self.user_rules("## lane-ledger\noff: true\n")
        proc, out = self.stop()
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertNotIn("finished lane", proc.stdout)

    def test_lane_part_called_without_the_evidence_key_passes(self):
        self.returned(self.ONE, "bg")
        out = stops.hook_context.lane_part(self.payload(), self.root, self.home)
        self.assertEqual({"systemMessage": notice([("bg", self.ONE)])}, out)


class OtherProblemTests(ReturnCase):
    """A return beside another problem: the block, its head, the shown record and the count are what they were."""

    def blocks(self, *texts, **changes):
        rid = self.returned(self.ONE, "bg")
        proc, out = self.stop(**changes)
        reason = self.assert_blocked(proc, out)
        for text in (*texts, f"returned lane bg ({self.ONE}): 1 return(s) not shown yet",
                     f"  return {rid}\n  | {SECRET}"):
            self.assertIn(text, reason)
        self.assertEqual([rid], self.shown())
        self.assertNotIn("finished lane", out.get("systemMessage", ""))
        self.assertEqual((self.turn, 1), self.count())
        self.assertIn("(lane block 1 of 3 this turn)", reason)
        return out

    def test_a_waiting_row_beside_it_blocks(self):
        self.row("wu-3")
        self.blocks("waiting row wu-3")

    def test_a_refused_close_line_beside_it_blocks(self):
        self.blocks("close line not applied", last_assistant_message="lane-close: done no-such-lane")

    def test_a_table_end_line_beside_it_blocks(self):
        self.blocks("lane_ledger.py table", last_assistant_message=STALE_LINE)

    def test_an_idle_main_beside_it_blocks(self):
        stops.lane_ledger.append_event(self.ledger(), {"op": "drop", "session": SESSION, "ts": time.time(),
                                                       "name": "held", "note": "x"})
        self.blocks("main idle", background_tasks=[SHELL])

    def test_an_evidence_block_beside_it_blocks_with_both(self):
        self.other.write_text("cut\n", encoding="utf-8")
        self.blocks(f"{OTHER}.jsonl")

    def test_an_evidence_reason_whose_seal_cannot_be_written_still_blocks(self):
        shutil.rmtree(self.root / "evidence-seal")
        (self.root / "evidence-seal").write_text("not a folder", encoding="utf-8")
        out = self.blocks()
        self.assertIn("could not write its seal", out["systemMessage"])
        self.assertIn("the evidence check does not block this stop", out["systemMessage"])


# --- (c) the comparison ----------------------------------------------------------------------------------------------
def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def before_hook():
    """(folder, hook_context module) of BEFORE: a copy of today's scripts and baseline with BEFORE's two scripts over
    it; None when the commit cannot be read (a clone without that history)."""
    found = {}
    for name in ("hook_context.py", "lane_ledger.py"):
        proc = subprocess.run(["git", "-C", str(ROOT), "show", f"{BEFORE}:scripts/{name}"], capture_output=True)
        if proc.returncode != 0:
            return None
        found[name] = proc.stdout
    folder = Path(tempfile.mkdtemp(prefix="returnseen2-before-")).resolve()
    for name in ("scripts", "baseline"):
        shutil.copytree(ROOT / name, folder / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name, raw in found.items():
        (folder / "scripts" / name).write_bytes(raw)
    return folder, load(folder / "scripts" / "hook_context.py", "hook_context_before_returnseen2")


# The axes of an input; a value given twice is drawn twice as often
AXES = {
    "lanes": (0, 1, 1, 1, 2, 2, 3),
    "record": ("readable", "readable", "none", "unreadable", "two", "mixed", "masked", "failed", "each its own"),
    "names": ("own", "own", "same name", "same description", "prefix", "odd"),
    "row": ("none", "none", "none", "none", "none", "none", "blocks", "holds", "waits for a lane",
            "of a lane, before it", "of a lane, after it"),
    "text": ("plain", "plain", "plain", "plain", "plain", "plain", "stale end line", "close line refused",
             "close line applied"),
    "tasks": ("empty", "empty", "empty", "no list", "shell"),
    "evidence": ("not watched", "not watched", "same", "same", "changed", "notice", "seal lost", "seal unwritable",
                 "error", "capped"),
    "count": ("none", "none", 1, 2, 3, 4, "another turn", "broken", "broken but its count", "unwritable"),
    "feedback": (False, False, True),
    "mark": ("none", "none", "none", "none", "done", "pending", "baseline"),
    "woken": ("none", "none", "none", "running", "returned again"),
    "turn": (True, True, True, False),
    "active": (False, True),
    "percent": (10, 10, 10, 75),
    "marker": (False, False, True),
    "steps": (1, 2, 2, 3, 3, 4),
}
# What comes before the next stop of a chain
MOVES = ("nothing", "feedback", "turn", "row", "row", "drop", "return", "lane", "done", "pending", "baseline", "cut",
         "cut", "stale end line", "stale end line", "close line refused", "close line applied", "shell")
INPUTS = 320


def drawn(rng):
    spec = {axis: rng.choice(values) for axis, values in AXES.items()}
    spec["moves"] = tuple(rng.choice(MOVES) for _ in range(spec["steps"] - 1))
    return spec


class Stage:
    """One session on disk for one input: its state folder, transcript, lanes and ledger. The clock starts at the real
    time and moves a minute a stop; both versions read it."""

    def __init__(self, tmp, spec):
        self.spec = spec
        self.home, self.root, self.proj = tmp / "home", tmp / "home" / ".claude" / "state", tmp / "proj"
        self.proj.mkdir(parents=True)
        projects = self.home / ".claude" / "projects" / "-tmp-proj"
        projects.mkdir(parents=True)
        self.watched = spec["evidence"] != "not watched"
        self.transcript = (projects if self.watched else tmp) / f"{SESSION}.jsonl"
        self.other = projects / f"{OTHER}.jsonl"
        self.other.write_text('{"n": 1}\n' * 50, encoding="utf-8")
        self.now = float(int(time.time()))
        self.start, self.n, self.key, self.returned = self.now - 900, 0, None, []
        self.ledger = stops.lane_ledger.ledger_file(self.root, stops.lane_ledger.project_key(self.proj))
        self.event("add", self.start, name="a row of another session", blockers=[], session=OTHER)  # the file exists
        self.build()

    # --- pieces -------------------------------------------------------------------------------------------------------
    def event(self, op, at, **more):
        stops.lane_ledger.append_event(self.ledger, {"op": op, "session": SESSION, "ts": at, **more})

    def write(self, *records):
        with self.transcript.open("a", encoding="utf-8") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in records)

    def turn(self, at):
        self.n += 1
        self.key = f"u-{self.n}"
        self.write({"type": "user", "uuid": self.key, "origin": {"kind": "human"}, "turnOrigin": "human",
                    "timestamp": stamp(at), "message": {"content": "go on"}})

    def fed_back(self, at, text):
        self.write({"type": "user", "timestamp": stamp(at), "message": {"content": text}})

    def record(self, agent, at, kind):
        self.n += 1
        head = {"unreadable": None, "failed": stops.lane_ledger.MASK_FAILED_HEAD}.get(kind, f"| {SECRET}\n| {self.n}")
        self.event("returned", at, id=f"{agent}-r{self.n}", agent_id=agent, head=head, saved=f"/saved/{self.n}.md",
                   masked=2 if kind == "masked" else 0, save_note="mask failed" if kind == "failed" else None)

    def lane(self, agent, name, description, kind, start, back):
        """A lane that returned at `back`, with the return records of `kind`; None: woken again and at work."""
        folder = self.transcript.with_suffix("") / "subagents"
        folder.mkdir(parents=True, exist_ok=True)
        meta = {"agentType": "worker", "description": description, "requestShape": "background"}
        meta.update({} if name is None else {"name": name}, **({} if back is None else {"finished": True}))
        rows = [{"type": "user", "timestamp": stamp(start), "message": {"content": "work"}}]
        if back is None:
            rows += [{"type": "assistant", "timestamp": stamp(start + 5), "message": {"stop_reason": "end_turn",
                                                                                    "content": []}},
                     {"type": "user", "timestamp": stamp(start + 9), "message": {"content": "more"}}]
        for path, text in ((folder / f"agent-{agent}.meta.json", json.dumps(meta)),
                           (folder / f"agent-{agent}.jsonl", "".join(json.dumps(r) + "\n" for r in rows))):
            path.write_text(text, encoding="utf-8")
            os.utime(path, (back or self.now, back or self.now))
        if back is not None:
            self.returned.append((agent, name or description))
            for n, one in enumerate({"none": (), "two": ("readable", "readable"),
                                     "mixed": ("readable", "unreadable")}.get(kind, (kind,))):
                self.record(agent, back + n, one)

    def finished(self, i):
        """The next finished lane, named by the input's axis `names`."""
        kind = self.spec["record"]
        kind = ("readable", "none", "unreadable", "masked")[i % 4] if kind == "each its own" else kind
        name, text, agent = {"own": (f"lane-{i}", f"lane-{i}", aid(i + 1)), "same name": ("twin", f"d{i}", aid(i + 1)),
                             "same description": (None, "twin", aid(i + 1)),
                             "prefix": ("lane-0" if i else "other", f"d{i}", aid(i + 1, "alane-0-")),
                             "odd": (f"od`d\n{i}\u202e", "", aid(i + 1))}[self.spec["names"]]
        self.lane(agent, name, text, kind, self.start + 100 + i, self.now - 200 + 10 * i)

    def row(self, name, kind="none", evidence="", at=None):
        self.event("add", self.now - 2 if at is None else at, name=name,
                   blockers=[{"kind": kind, "evidence": evidence}])

    def marked(self, op, i=0):
        if op == "baseline":
            self.event(op, self.now - 1, agent_ids=[a for a, _ in self.returned], names=[n for _, n in self.returned])
        elif self.returned:
            agent, name = self.returned[i % len(self.returned)]
            self.event(op, self.now - 1, name=name, agent_id=agent, returned_at=self.now - 200,
                       **({"note": "later"} if op == "pending" else {}))

    def cut(self):
        self.other.write_text(f"cut {self.n}\n", encoding="utf-8")

    def say(self, kind):
        """The turn's last message."""
        agent = self.returned[0][0] if self.returned else aid(0xff)
        self.last = {"stale end line": f"said\n{STALE_LINE}", "close line refused": "lane-close: done no-such-lane",
                     "close line applied": f"lane-close: done {agent}"}.get(kind, f"said {self.n}")
        self.write({"type": "assistant", "timestamp": stamp(self.now), "message": {
            "model": stops.BIG, "content": [{"type": "text", "text": self.last}],
            "usage": {"input_tokens": self.spec["percent"] * 10_000}}})

    # --- the input ----------------------------------------------------------------------------------------------------
    def build(self):
        spec = self.spec
        self.write({"type": "system", "timestamp": stamp(self.start)})
        if spec["turn"]:
            self.turn(self.now - 60)
        if self.watched:
            data = {"session_id": SESSION, "transcript_path": str(self.transcript), "cwd": str(self.proj)}
            problem = stops.evidence_seal.start(data, self.root, self.home)
            if problem is not None:
                raise AssertionError(problem)
        if spec["row"] == "of a lane, before it":
            self.row("lane-0", at=self.start)
        for i in range(spec["lanes"]):
            self.finished(i)
        if spec["woken"] != "none":
            self.lane(aid(0xd1), "woken", "woken", "two", self.start + 50,
                      None if spec["woken"] == "running" else self.now - 90)
        if spec["row"] == "of a lane, after it":
            self.row("twin")
        elif spec["row"] not in ("none", "of a lane, before it"):
            self.row("wu-3", *{"blocks": ("none", ""), "holds": ("declared", REASON),
                               "waits for a lane": ("lane", "woken")}[spec["row"]])
        if spec["mark"] != "none":
            self.marked(spec["mark"])
        self.evidence()
        self.count()
        if spec["marker"]:
            (self.root / "report-turn").mkdir()
            (self.root / "report-turn" / f"{SESSION}.json").write_text(json.dumps({"at": self.now - 50}),
                                                                       encoding="utf-8")
        if spec["feedback"]:  # a wrong end line, and then a block's feedback written by hand
            self.say("stale end line")
            self.fed_back(self.now, FEEDBACK)
        self.tasks = {"no list": None, "shell": [SHELL]}.get(spec["tasks"], [])
        self.say(spec["text"])

    def evidence(self):
        kind, seals = self.spec["evidence"], self.root / "evidence-seal"
        if kind in ("changed", "capped"):
            self.cut()
        if kind == "capped":
            path = seals / f"{SESSION}.json"
            seal = json.loads(path.read_text(encoding="utf-8"))
            path.write_text(json.dumps(dict(seal, blocked={"turn": self.key, "at": self.now - 5})), encoding="utf-8")
        elif kind in ("notice", "seal lost", "seal unwritable"):
            shutil.rmtree(seals)
            if kind == "seal unwritable":
                seals.write_text("not a folder", encoding="utf-8")
            elif kind == "notice":
                seals.mkdir()
                (seals / f"{SESSION}.unsealed").write_text("", encoding="utf-8")

    def count(self):
        kind, folder = self.spec["count"], self.root / "lanes" / "stop"
        whole = {"turn": self.key, "count": kind if isinstance(kind, int) else 2, "last_stop": self.now - 60}
        text = {"none": None, "another turn": json.dumps(dict(whole, turn="u-0")), "broken": "{corrupt",
                "broken but its count": json.dumps(dict(whole, last_stop=None))}.get(kind, json.dumps(whole))
        if kind == "unwritable":
            folder.write_text("not a folder", encoding="utf-8")
        elif text is not None:
            folder.mkdir()
            (folder / f"{SESSION}.json").write_text(text, encoding="utf-8")

    def move(self, kind, out):
        """What happens before the next stop: a block's feedback, then the move."""
        self.now += 60
        self.n += 1
        if out.get("decision") == "block":
            self.fed_back(self.now - 50, "Stop hook feedback:\n" + out["reason"])
        if kind == "shell":
            self.tasks = [SHELL]
        elif kind == "feedback":
            self.fed_back(self.now - 40, FEEDBACK)
        elif kind == "turn":
            self.turn(self.now - 40)
        elif kind == "row":
            self.row(f"later-{self.n}")
        elif kind == "drop":
            for name in ("wu-3", "lane-0", "twin"):
                self.event("drop", self.now - 2, name=name, note="x")
        elif kind == "return" and self.returned:
            self.record(self.returned[-1][0], self.now - 5, "readable")
        elif kind == "lane":
            self.finished(len(self.returned) + 4)
        elif kind in ("done", "pending", "baseline"):
            self.marked(kind, -1)
        elif kind == "cut":
            self.cut()
        self.say(kind)

    def payload(self, step):
        self.active = self.spec["active"] if step == 0 else step % 2 == 1
        data = {"session_id": SESSION, "transcript_path": str(self.transcript), "cwd": str(self.proj),
                "hook_event_name": "Stop", "stop_hook_active": self.active, "last_assistant_message": self.last,
                "background_tasks": self.tasks, "session_crons": []}
        if self.tasks is None:
            del data["background_tasks"]
        return data

    # --- the state folder ---------------------------------------------------------------------------------------------
    def state(self):
        """({name: (bytes, modified time)}, {folder}) of the state folder."""
        found = sorted(self.root.rglob("*"))
        return ({p.relative_to(self.root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
                 for p in found if p.is_file()}, {p for p in found if p.is_dir()})

    def put_back(self, saved):
        """The state folder as `saved` was: a changed file is written again in place (the same inode, its old time), a
        new file or folder is removed."""
        files, folders = saved
        for path in sorted(self.root.rglob("*"), reverse=True):
            if path.is_dir():
                if path not in folders:
                    path.rmdir()
            elif path.relative_to(self.root).as_posix() not in files:
                path.unlink()
        for name, (raw, modified) in files.items():
            path = self.root / name
            if not path.is_file() or (path.read_bytes(), path.stat().st_mtime_ns) != (raw, modified):
                path.write_bytes(raw)
                os.utime(path, ns=(modified, modified))


def plain(files):
    """The files of Stage.state as they are compared: a seal without each `key`'s ctime and each `settled`."""
    out = {}
    for name, (raw, _) in files.items():
        if name.startswith("evidence-seal/") and name.endswith(".json"):
            seal = json.loads(raw)
            for entry in seal["files"].values():
                entry.pop("settled", None)
                entry["key"] = entry["key"] and entry["key"][:3]
            raw = json.dumps(seal).encode("utf-8")
        out[name] = raw
    return out


class ComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        found = before_hook()
        if found is None:
            raise unittest.SkipTest(f"commit {BEFORE} cannot be read here")
        cls.folder, cls.before = found
        cls.addClassCleanup(shutil.rmtree, cls.folder, ignore_errors=True)
        cls.today = load(SCRIPTS / "hook_context.py", "hook_context_today_returnseen2")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        outside = subprocess.run(["git", "-C", str(self.tmp), "rev-parse", "--show-toplevel"], capture_output=True)
        self.assertNotEqual(0, outside.returncode, "the temporary folder must lie outside any git repository")

    def run_one(self, module, stage, step, seen):
        """(exit code, stdout with the engine's folder as ENGINE, state files) of one stop of `module`; what its lane
        check and its evidence check found goes into `seen`."""
        out = io.StringIO()
        real_load, real_evidence = module.load_sibling, module.evidence_part

        def spied_load(name):
            sibling = real_load(name)
            if name == "lane_ledger":
                real_verdict, real_items = sibling.stop_verdict, sibling.return_items

                def verdict(*args, **kw):
                    seen["verdict"] = real_verdict(*args, **kw)
                    return seen["verdict"]

                def items(ctx, lanes, cmd):
                    seen["lanes"] = [(lane["name"] or lane["description"] or lane["agent_id"], lane["agent_id"])
                                     for lane in lanes]
                    return real_items(ctx, lanes, cmd)
                sibling.stop_verdict, sibling.return_items = verdict, items
            return sibling

        def evidence(*args):
            found = (None, "[devenv] evidence check error (x); seal kept") if stage.spec["evidence"] == "error" \
                else real_evidence(*args)
            seen["evidence"] = copy.deepcopy(found[0])
            return found

        with mock.patch.dict(os.environ, {"HOME": str(stage.home), "USERPROFILE": str(stage.home)}), \
                mock.patch.object(time, "time", return_value=stage.now), \
                mock.patch.object(time, "time_ns", return_value=int(stage.now) * 10 ** 9), \
                mock.patch.object(subprocess, "run", peers.no_repo_run), \
                mock.patch.object(module, "load_sibling", spied_load), \
                mock.patch.object(module, "evidence_part", evidence), \
                mock.patch.object(sys, "stdin", io.StringIO(json.dumps(stage.payload(step)))), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = module.main(["--root", str(stage.root), "--home", str(stage.home)])
        engine = str(Path(module.__file__).resolve().parent)
        return code, out.getvalue().replace(engine, "ENGINE"), plain(stage.state()[0])

    def passes_with_the_line(self, stage, seen, before_count, old, new):
        """The new stop against decision 2, told from the old stop: what the old one showed, less its own last word on
        the block, then the one line; the ledger without the old stop's shown records; the count file by its rule."""
        (_, old_out, old_state), (code, new_out, new_state) = old, new
        self.assertEqual(0, code)
        self.assertNotIn(SECRET, new_out)
        said = json.loads(old_out).get("systemMessage", "").replace("; the evidence check does not block this stop",
                                                                    "; this stop passes")
        for word in ("[devenv] lane check blocked 3 times", "[devenv] lane check could not re"):  # it came last
            said = said.split(word)[0]
        names = [(stops.lane_ledger.one_line(name).encode("utf-8", "replace").decode("utf-8"), agent)
                 for name, agent in seen["lanes"]]
        said += ("\n" if said and not said.endswith("\n") else "") + notice(names, Path("ENGINE"))
        self.assertEqual({"systemMessage": said}, json.loads(new_out))
        old_state, new_state = dict(old_state), dict(new_state)
        ledger = stage.ledger.relative_to(stage.root).as_posix()
        kept = [line for line in old_state.pop(ledger).splitlines(True)
                if not (json.loads(line)["op"] == "shown" and json.loads(line)["ts"] == stage.now)]
        self.assertEqual(b"".join(kept), new_state.pop(ledger))
        name = f"lanes/stop/{SESSION}.json"
        old_state.pop(name, None)
        written = new_state.pop(name, None)
        if stage.spec["count"] == "unwritable":
            self.assertIsNone(written)
        else:
            self.assertEqual({"turn": seen["verdict"]["turn"], "count": self.kept_count(stage, seen, before_count),
                              "last_stop": stage.now}, json.loads(written))
        marker = f"report-turn/{SESSION}.json"  # a stop that passes judges it; one that blocks leaves it
        if marker not in new_state:
            old_state.pop(marker, None)
        self.assertEqual(old_state, new_state)

    @staticmethod
    def kept_count(stage, seen, before_count):
        try:
            was = json.loads(before_count) if before_count is not None else {}
        except ValueError:
            was = {}
        if was.get("last_stop") is None:  # no file yet, or a broken one
            return 0
        key = seen["verdict"]["turn"]
        if key is not None:
            return was["count"] if was["turn"] == key else 0
        close = was["turn"] is None and was["count"] > 0 and stage.now - was["last_stop"] < 600
        return was["count"] if stage.active or close else 0

    def test_every_other_stop_is_the_stop_before_and_a_return_alone_passes(self):
        rng, specs = random.Random(20261227), []
        while len(specs) < INPUTS:
            spec = drawn(rng)
            if spec not in specs:
                specs.append(spec)
        for axis, values in AXES.items():
            self.assertEqual(set(values), {spec[axis] for spec in specs}, axis)
        tally, codes, failed = collections.Counter(), collections.Counter(), []
        for i, spec in enumerate(specs):
            stage, passed = Stage(self.tmp / str(i), spec), False
            for step in range(spec["steps"]):
                saved, seen = stage.state(), {}
                old = self.run_one(self.before, stage, step, seen)
                stage.put_back(saved)
                new = self.run_one(self.today, stage, step, {})
                found, reason = (seen.get("verdict") or {}).get("codes", []), (seen.get("evidence") or {}).get("reason")
                alone = found == ["returned-lane"] and not reason
                tally["stops"] += 1
                tally["a return alone"] += alone
                tally["a return beside another problem"] += "returned-lane" in found and not alone
                tally["another problem after a stop that passed for a return"] += passed and bool(found or reason) \
                    and not alone
                codes.update(found + (["evidence"] if reason else []))
                passed = alone
                try:
                    if alone:
                        self.passes_with_the_line(stage, seen, saved[0].get(f"lanes/stop/{SESSION}.json", (None,))[0],
                                                  old, new)
                    else:
                        self.assertEqual(old, new)
                except (AssertionError, KeyError, ValueError, TypeError) as exc:
                    failed.append((i, step, spec, f"{type(exc).__name__}: {exc}"[:1500]))
                    break
                if step + 1 < spec["steps"]:
                    stage.move(spec["moves"][step], json.loads(new[1]) if new[1].strip() else {})
        print(f"returnseen2 comparison: {len(specs)} inputs, {dict(tally)}, problems {dict(codes)}, "
              f"different {len(failed)}", file=sys.stderr)
        self.assertEqual([], failed[:3], f"{len(failed)} of {len(specs)} inputs differ")
        for kind in ("a return alone", "a return beside another problem",
                     "another problem after a stop that passed for a return"):
            self.assertGreaterEqual(tally[kind], 20, kind)
        for code in ("close-line", "waiting-row", "returned-lane", "main-idle", "table-end-line", "evidence"):
            self.assertGreaterEqual(codes[code], 20, code)


if __name__ == "__main__":
    unittest.main()
