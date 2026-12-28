"""Tests for the reservation of a review round whose call never started a lane (order reserve): another hook, the user or
Claude Code refused the call after this gate let it through, and the next call of the key passes; a lane that started,
or of which nothing is known, keeps its reservation.

The gate runs as in test_hook_agent.py, in a temporary home and repository. What Claude Code writes is written here by
hand, in the shape of real session records (2.1.358): the call and its result as `assistant` and `user` lines, a copy
of both in an `api-request-blob` line, and a lane's files under `<session>/subagents/`.
"""
import json
import os
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import test_hook_agent as gate  # the helpers only; its test classes are not imported

SESSION = "00000000-0000-4000-8000-0000000000aa"
OTHER_SESSION = "00000000-0000-4000-8000-0000000000bb"
HOOK_REFUSED = "PreToolUse:Agent hook error: the other gate refuses this call."
USER_REFUSED = "The user doesn't want to proceed with this tool use. The tool use was rejected."
INTERRUPTED = ("[Tool call interrupted: the session ended before this call's result was recorded, so its outcome is "
               "unknown.]")
LAUNCHED = "Async agent launched successfully."
NAME = "look-opus-xhigh"
LEAD = "alead-opus-high-0123456789abcdef"  # the id of a subagent that calls a review lane itself
WAKE = (" If its lane started and ended without a verdict, do not wait: send that lane a message (SendMessage to its "
        "name, or to its agent id when it has none) to finish this round; the reservation is its own. A call refused "
        "before its lane started holds no round: the next call after the session record shows the refusal passes. When "
        "the session ended before a named call's result was recorded, whether its lane runs is not known: send a "
        "message to that name (SendMessage) to see whether the lane answers; if it does not, the reservation ends only "
        "as said above.")
CUT_OFF = {"toolDenialKind": "interrupted", "toolCallEnded": "end_unknown"}  # the marks of an INTERRUPTED line


class ReserveCase(gate.Case):
    def setUp(self):
        super().setUp()
        (self.root / "devenv.local.md").write_text("## review-rounds\nrounds: 3\n", encoding="utf-8")
        (self.proj / "work").mkdir()
        self.session = self.root / "projects" / "p" / f"{SESSION}.jsonl"
        self.lanes = self.session.with_suffix("") / "subagents"
        self.lanes.mkdir(parents=True)
        self.running = self.proj / ".improve" / "state" / "review-running.tsv"
        self.calls = 0

    def verdict(self, key="a"):
        return self.proj / "work" / f"{key}-verdict.md"

    def data(self, key="a", agent=None, name=None, session=SESSION, prompt=None, kind="pinned-agent", effort="xhigh"):
        """The hook's input for one more review call of `key`, with a tool_use id of its own."""
        self.calls += 1
        prompt = prompt or f"Review {self.calls}.\nVerdict file: {self.verdict(key)}\n"
        data = self.call(kind, agent_id=agent, model="opus", effort=effort, prompt=prompt, **({"name": name} if name else {}))
        data.update(session_id=session, tool_use_id=f"toolu_{self.calls:04d}", transcript_path=str(self.session))
        return data

    def start(self, **fields):
        """A review call this gate lets through, then its line in the session record; its tool_use id."""
        data = self.data(**fields)
        self.passed(data)
        self.use(data)
        return data["tool_use_id"]

    def refused_start(self, text=HOOK_REFUSED, kind="permission-rule", **fields):
        """A call this gate lets through and something else refuses; its tool_use id."""
        call = self.start(**fields)
        self.result(call, text, True, agent=fields.get("agent"), toolDenialKind=kind)
        return call

    def write(self, entry, agent=None):
        path = self.lanes / f"agent-{agent}.jsonl" if agent else self.session
        with path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(entry) + "\n")

    def use(self, data):
        block = {"type": "tool_use", "id": data["tool_use_id"], "name": "Agent", "input": data["tool_input"]}
        self.write({"type": "assistant", "message": {"role": "assistant", "content": [block]}}, data.get("agent_id"))

    def result(self, call, text, error=False, agent=None, line="user", **marks):
        block = {"type": "tool_result", "tool_use_id": call, "content": text, **({"is_error": True} if error else {})}
        self.write({"type": line, "message": {"role": "user", "content": [block]}, **marks}, agent)

    def lane(self, call=None, name=None):
        """The two files of a lane that started: an unnamed lane's meta file holds the call's id, a named one's not."""
        stem = f"agent-a{name}-0123456789abcdef" if name else "agent-a0123456789abcdef"
        meta = {"agentType": "pinned-agent", **({"name": name} if name else {"toolUseId": call})}
        (self.lanes / f"{stem}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        (self.lanes / f"{stem}.jsonl").write_text("{}\n", encoding="utf-8")

    def cells(self):
        return [ln.split("\t") for ln in self.running.read_text(encoding="utf-8").split("\n")[1:] if ln]

    def age(self, seconds=3601):
        """Moves every reservation's time back."""
        head = self.running.read_text(encoding="utf-8").split("\n")[0]
        rows = ["\t".join([*c[:-1], str(int(c[-1]) - seconds)]) for c in self.cells()]
        self.running.write_text("\n".join([head, *rows]) + "\n", encoding="utf-8")

    def record(self, h=0, text="x", key="a"):
        self.verdict(key).write_text(gate.review_verdict(h, text), encoding="utf-8")
        proc = subprocess.run([sys.executable, str(gate.ROOT / "scripts" / "review_rounds.py"), "record", str(self.proj),
                               str(self.verdict(key)), "--home", str(self.tmp / "home")], capture_output=True, text=True,
                              encoding="utf-8", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)

    def running_refusal(self, rnd=1, key="a", **fields):
        """The refusal of the next call while round `rnd` of `key` is held as running."""
        reason = self.denied(self.data(key=key, **fields))
        self.assertIn(f"round {rnd} of review target {key} is running", reason)
        return reason


class ReleasedTests(ReserveCase):
    """The call that made the reservation ended in an error and no lane of it exists: the next call passes."""

    def test_s2_a_call_another_hook_refused_holds_no_round(self):
        self.refused_start()
        self.passed(self.data())

    def test_s3_a_call_the_user_refused_holds_no_round(self):
        self.refused_start(USER_REFUSED, "user-rejected")
        self.passed(self.data())

    def test_s5_a_refused_confirmation_round_past_the_cap_holds_no_round(self):
        (self.root / "devenv.local.md").write_text("## review-rounds\nrounds: 1\n", encoding="utf-8")
        self.record(1)
        self.refused_start()
        self.age(90000)
        self.passed(self.data())
        self.assertEqual([["a", "2"]], [c[:2] for c in self.cells()])

    def test_s6_a_refused_call_of_a_subagent_is_found_in_its_own_record(self):
        self.refused_start(agent=LEAD)
        self.passed(self.data(agent=LEAD))

    def test_s7_a_refused_call_is_released_for_another_session(self):
        self.refused_start()
        self.passed(self.data(session=OTHER_SESSION))

    def test_s8_a_refused_named_call_is_released_for_the_same_name(self):
        self.refused_start(name=NAME)
        self.passed(self.data(name=NAME))

    def test_s8_an_older_lane_of_the_same_name_is_not_the_lane_of_the_call(self):
        self.lane(name=NAME)
        for path in self.lanes.iterdir():
            os.utime(path, (time.time() - 600,) * 2)
        self.refused_start(name=NAME)
        self.passed(self.data(name=NAME))

    def test_a_session_that_never_started_a_lane_has_no_lane_folder(self):
        self.lanes.rmdir()
        self.refused_start()
        self.passed(self.data())

    def test_an_interrupted_unnamed_call_without_a_lane_holds_no_round(self):
        self.result(self.start(), INTERRUPTED, True, **CUT_OFF)
        self.passed(self.data())


class HeldTests(ReserveCase):
    """A lane that started, or of which nothing is known, keeps the reservation."""

    def test_s4_the_refusal_says_to_wake_a_lane_that_ended_without_a_verdict(self):
        call = self.start()
        self.result(call, LAUNCHED)
        self.lane(call)
        reason = self.running_refusal()
        self.assertTrue(reason.endswith(" while its verdict file is unchanged." + WAKE), reason)

    def test_s4_the_wake_text_comes_before_the_structure_text_and_after_the_way_past_the_cap(self):
        (self.root / "devenv.local.md").write_text("## review-rounds\nrounds: 1\n", encoding="utf-8")
        self.record(1, key="x-structure-goal")  # one round of another key: the ledger exists
        fields = {"key": "x-structure", "kind": "reviewer" + "-high", "effort": "high"}
        self.start(**fields)
        reason = self.running_refusal(**fields)
        self.assertIn("is unchanged." + WAKE + " Only if that round's lane had its structure verdict refused", reason)
        text = self.running.read_text(encoding="utf-8").replace("\nx-structure\t1\t", "\nx-structure\t2\t")
        self.running.write_text(text, encoding="utf-8")
        reason = self.running_refusal(rnd=2, **fields)
        self.assertIn("A round that never ran is cleared only by the user deleting that file; never write a verdict "
                      "yourself to clear it." + WAKE + " Only if", reason)

    def test_k1_a_lane_that_runs(self):
        self.result(self.start(), LAUNCHED)
        self.running_refusal()

    def test_k2_a_call_without_a_result_yet(self):
        self.start()
        self.running_refusal()

    def test_k2_a_second_call_of_the_same_message(self):
        self.passed(self.data())  # neither call's line is in the record while the second hook runs
        self.running_refusal()

    def test_k3_the_same_prompt_twice(self):
        prompt = f"Same.\nVerdict file: {self.verdict()}\n"
        self.start(prompt=prompt)
        self.running_refusal(prompt=prompt)

    def test_k4_an_error_after_the_lane_started(self):
        call = self.start()
        self.lane(call)
        self.result(call, "Agent failed", True)
        self.running_refusal()

    def test_k5_an_error_after_the_named_lane_started(self):
        call = self.start(name=NAME)
        self.lane(name=NAME)
        self.result(call, "Agent failed", True)
        self.running_refusal(name=NAME)

    def test_k5_a_named_lane_a_subagent_started(self):
        call = self.start(name=NAME, agent=LEAD)
        self.lane(name=NAME)
        self.result(call, "Agent failed", True, agent=LEAD)
        self.running_refusal(name=NAME, agent=LEAD)

    def test_an_interrupted_call_whose_lane_started(self):
        call = self.start()
        self.lane(call)
        self.result(call, INTERRUPTED, True, **CUT_OFF)
        self.running_refusal()

    def test_an_interrupted_call_whose_named_lane_started(self):
        call = self.start(name=NAME)
        self.lane(name=NAME)
        self.result(call, INTERRUPTED, True, **CUT_OFF)
        self.running_refusal(name=NAME)

    def test_an_interrupted_named_call_without_a_lane_file(self):  # a lane in a split pane leaves no file there
        for key, folder in (("a", True), ("b", False)):
            with self.subTest(folder=folder):
                if not folder:
                    self.lanes.rmdir()
                self.result(self.start(key=key, name=NAME), INTERRUPTED, True, **CUT_OFF)
                reason = self.running_refusal(key=key, name=NAME)
                self.assertRegex(reason, r"at \d\d:\d\d UTC while its verdict file is unchanged\.")
                self.assertTrue(reason.endswith(WAKE), reason)

    def test_k6_a_refused_call_of_another_key(self):
        other = self.start(key="b")
        self.start()
        self.result(other, HOOK_REFUSED, True)
        self.running_refusal()

    def test_k7_a_refusal_quoted_in_another_result(self):
        call = self.start()
        quoted = json.dumps({"type": "tool_result", "tool_use_id": call, "is_error": True})
        self.result("toolu_9999", quoted, True)
        self.running_refusal()

    def test_k7_a_copy_in_a_line_that_is_no_message(self):
        call = self.start()
        self.result(call, HOOK_REFUSED, True, line="api-request-blob")
        self.running_refusal()

    def test_k8_a_refused_round_whose_verdict_file_changed_is_recorded_first(self):
        self.record(1)
        self.refused_start()
        self.verdict().write_text(gate.review_verdict(0, "new"), encoding="utf-8")
        self.assertIn("Record it first", self.denied(self.data()))
        # another path of the key, so only the reservation can refuse it
        reason = self.denied(self.data(prompt=f"Verdict file: {self.verdict().with_name('a-verdict.r3.md')}\n"))
        self.assertIn("round 2 of review target a wrote its verdict file", reason)
        self.verdict().unlink()
        self.assertIn("is gone now", self.denied(self.data()))

    def test_k9_a_key_that_used_its_rounds(self):
        for n in range(3):
            self.record(0, str(n))
        self.assertIn("used its 3 review rounds", self.denied(self.data()))

    def test_k10_the_call_after_the_released_one(self):
        self.refused_start()
        self.start()
        self.running_refusal()

    def test_k11_a_session_record_that_is_gone(self):
        self.refused_start()
        self.session.unlink()
        self.running_refusal()

    def test_k11_a_session_record_that_cannot_be_read(self):
        call = self.refused_start()
        with self.session.open("a", encoding="utf-8") as fh:
            fh.write('{"type": "user", "message": "' + call)  # a line still being written
        self.running_refusal()

    def test_k11_a_lane_folder_that_cannot_be_read(self):
        self.refused_start()
        self.lanes.rmdir()
        self.lanes.write_text("no folder\n", encoding="utf-8")
        self.running_refusal()

    def test_a_result_whose_call_is_not_in_the_record(self):
        data = self.data(name=NAME)
        self.passed(data)
        self.lane(name=NAME)  # the call's line would name it
        self.result(data["tool_use_id"], HOOK_REFUSED, True)
        self.running_refusal(name=NAME)

    def test_a_call_with_an_error_and_a_result(self):
        call = self.start()
        self.result(call, LAUNCHED)
        self.result(call, INTERRUPTED, True)
        self.running_refusal()

    def test_an_input_that_names_no_call_or_no_record_reserves_as_before(self):
        for n, change in enumerate(({"tool_use_id": None}, {"tool_use_id": "toolu 1"}, {"transcript_path": None},
                                    {"transcript_path": f"{self.session}\t.jsonl"}, {"transcript_path": "p.jsonl"},
                                    {"transcript_path": f"{self.session}.txt"}, {"agent_id": "a/b"})):
            with self.subTest(change=change):
                self.passed({**self.data(key=f"n{n}"), **change})
                self.assertEqual((f"n{n}", SESSION), (self.cells()[-1][0], self.cells()[-1][4]))
                self.running_refusal(key=f"n{n}")


class UnchangedTests(ReserveCase):
    """What passed before passes still."""

    def test_s1_a_call_this_gate_refuses_reserves_nothing(self):
        self.denied(self.data(effort="low"))  # the pinned effort
        self.denied(self.data(name="bad name"))
        self.denied(self.data(prompt=f"Verdict file: {self.verdict()}\nOrder file: {self.tmp / 'gone-order.md'}\n"))
        (self.proj / ".claude").mkdir()
        layer = self.proj / ".claude" / "devenv.local.md"
        layer.write_text("## dispatch-check\ncommand: false\n", encoding="utf-8")
        order = self.tmp / "o.md"
        order.write_text("order\n", encoding="utf-8")
        self.denied(self.data(prompt=f"Verdict file: {self.verdict()}\nOrder file: {order}\n"))
        self.assertFalse(self.running.exists())
        self.passed(self.data())

    def test_p1_a_reservation_an_hour_old(self):
        self.start()
        self.age()
        self.passed(self.data())

    def test_p2_another_key(self):
        self.start()
        self.passed(self.data(key="b"))
        self.running_refusal()

    def test_p3_a_row_of_the_older_shape_holds_an_hour(self):
        self.start()
        text = self.running.read_text(encoding="utf-8")
        cell = self.cells()[0][4]
        self.running.write_text(text.replace(cell, SESSION), encoding="utf-8")
        self.running_refusal()
        self.age()
        self.passed(self.data())

    def test_p4_a_recorded_round(self):
        self.start()
        self.record(1)
        self.passed(self.data())

    def test_p5_the_row_keeps_the_six_cells_an_older_version_reads(self):
        call = self.start()
        lead = self.start(key="b", agent=LEAD)
        rows = self.cells()
        self.assertEqual([6, 6], [len(c) for c in rows])
        self.assertEqual([f"{SESSION} {call} {self.session}", f"{SESSION} {lead} {self.lanes / f'agent-{LEAD}.jsonl'}"],
                         [c[4] for c in rows])
        for cells in rows:
            self.assertNotRegex(cells[4], r"[\t\r\n]")
            self.assertRegex(cells[5], r"^[0-9]{1,12}$")

    def test_the_session_record_is_read_only_where_a_reservation_would_refuse(self):
        module = gate.load_hook()
        asked, load = [], module.load_sibling

        def counted(name):
            found = load(name)
            if name == "review_rounds":
                real = found.never_started
                found.never_started = lambda row: asked.append(row[0]) or real(row)
            return found

        with mock.patch.object(module, "load_sibling", counted), \
                mock.patch.dict(os.environ, {"HOME": str(self.tmp / "home"), "USERPROFILE": str(self.tmp / "home")}):
            for key, times in (("a", 0), ("b", 0), ("a", 1)):
                module.decide(self.data(key=key), self.root)
                self.assertEqual(times, len(asked), key)


if __name__ == "__main__":
    unittest.main()
