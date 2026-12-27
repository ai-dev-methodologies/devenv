"""Tests for the usage lines of the hooks that can refuse: hook_agent.py, hook_return.py and hook_context.py leave one
line per call they judged, with the reason codes of usage_log.REASONS, and answer as they did without the record.

Every hook runs as its own process with `--root` and a temporary HOME, without DEVENV_USAGE_LOG, so the real record is
never written. The helper classes of the hooks' own test files are used through their modules: no test class of another
file is a name here, so none of its tests runs twice.
"""
import ast
import collections
import hashlib
import importlib.util
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(ROOT / "tests"))

import test_hook_agent as gate  # noqa: E402  the helpers only; no class of these files is imported by name
import test_hook_context as stops  # noqa: E402
import test_lean_return as replies  # noqa: E402
import test_msgcap as peers  # noqa: E402
import test_usage_log as usage  # noqa: E402

SESSION = "0e0e0e0e-1111-4222-8333-555555555555"
MARK = "private-words-of-the-user-7f3a"
CLEARED = usage.CLEARED + gate.FORCE_VARS
NOT_YET = ("hook_read.py", "hook_bash.py", "hook_prompt.py", "hook_session_start.py", "hook_subagent_start.py",
           "hook_tasks.py", "hook_usage.py")  # registered hooks whose verdicts leave no line: later units, and the skill hook
CHECK_ENDS = "Key decision and why: none\nOrder wrong or better way: none"
MARKED_RULE = "- End each result line with (ran), (reran), (read), (inferred) or (unverified)."
TIMEOUT = 60


def table():
    return usage.load("usage_log").REASONS


def dev_mode(state, on=True):
    state.mkdir(parents=True, exist_ok=True)
    text = '{"on": true, "since": "2026-11-10T01:02:03Z"}' if on else '{"on": false, "since": null}'
    (state / "devenv-dev.json").write_text(text + "\n", encoding="utf-8")


def run(hook, args, data, home, cwd, scripts=SCRIPTS, **env):
    """One hook process: `data` as JSON on stdin (bytes as they are)."""
    stdin = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8")
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), PYTHONIOENCODING="utf-8", **env)
    return subprocess.run([sys.executable, str(scripts / hook), *map(str, args)], input=stdin, capture_output=True,
                          cwd=str(cwd), env=env, timeout=TIMEOUT)


def answer(proc):
    """(the refusal's text or None, the whole answer) of a hook run."""
    out = json.loads(proc.stdout) if proc.stdout.strip() else {}
    spec = out.get("hookSpecificOutput") or {}
    if out.get("decision") == "block":
        return out["reason"], out
    return (spec["permissionDecisionReason"] if spec.get("permissionDecision") == "deny" else None), out


class Record:
    """Goes before a helper class of another test file: developer mode is on in the state folder the hook's `--root`
    names (`record_root`), and each call is checked against the one line it leaves, or none."""
    HOOK = None

    def setUp(self):
        patcher = mock.patch.dict(os.environ)  # this machine's variables never reach a test or its runs
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in CLEARED:
            os.environ.pop(name, None)
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir(exist_ok=True)
        self.record_root = self.state_folder()
        dev_mode(self.record_root)

    def state_folder(self):
        return self.root

    def args(self, data):
        return ["--root", self.root]

    def fire(self, data, scripts=SCRIPTS, args=None, **env):
        return run(self.HOOK, self.args(data) if args is None else args, data, self.home, self.proj, scripts, **env)

    def lines(self):
        return usage.usage_lines(self.record_root / "usage")

    def one_line(self, data, **env):
        """(the refusal's text or None, the one line this call left)."""
        before = len(self.lines())
        proc = self.fire(data, **env)
        self.assertEqual(0, proc.returncode, proc.stderr)
        found = self.lines()
        self.assertEqual(before + 1, len(found), (proc.stdout, proc.stderr))
        return answer(proc)[0], found[-1]

    def refused(self, data, *codes, **env):
        text, line = self.one_line(data, **env)
        self.assertIsNotNone(text, "the call was let through")
        self.assertEqual(("hook", self.HOOK, "block", list(codes)),
                         (line["kind"], line["name"], line["mode"], line["reasons"]), text)
        return line

    def let_through(self, data, **env):
        text, line = self.one_line(data, **env)
        self.assertIsNone(text)
        self.assertEqual(("hook", self.HOOK, "pass", None),
                         (line["kind"], line["name"], line["mode"], line["reasons"]))
        return line

    def not_judged(self, data, code=0, **kw):
        before = self.lines()
        proc = self.fire(data, **kw)
        self.assertEqual(code, proc.returncode, proc.stderr)
        self.assertIsNone(answer(proc)[0])
        self.assertEqual(before, self.lines())

    def every_code(self):
        """Runs `code_<code>` for every code of this hook's row, each on fresh folders: a code without such a method, or
        one no refusal gives, fails."""
        seen = set()
        for code in table()[self.HOOK]:
            with self.subTest(code=code):
                self.setUp()
                getattr(self, "code_" + code.replace("-", "_"))()
                seen |= {c for line in self.lines() for c in line["reasons"] or ()}
        self.assertEqual(set(table()[self.HOOK]), seen)

    def full_line(self, line, mode, cwd, reasons):
        self.assertEqual(usage.FIELDS, list(line))
        self.assertRegex(line["ts"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual({"kind": "hook", "name": self.HOOK, "mode": mode, "exit": None, "elapsed_ms": None,
                          "session_id": SESSION, "cwd": str(cwd), "caller": None, "reasons": reasons},
                         {k: v for k, v in line.items() if k not in ("ts", "version")})


# --- the three hooks: a call for every code, and calls for the comparisons ------------------------------------------
class AgentCase(Record, gate.Case):
    HOOK = "hook_agent.py"
    message = gate.LaneRecordTests.message
    rows = gate.StructureGateTests.rows

    def setUp(self):
        super().setUp()
        self.area = self.proj / ".improve" / "engine"
        self.area.mkdir(parents=True)
        self.state = self.proj / ".improve" / "state"  # the round ledger's folder (rows)
        self.ledger = self.state / "review-rounds.tsv"

    def state_folder(self):
        return self.root / "state"

    def call(self, *args, **fields):
        return dict(super().call(*args, **fields), session_id=SESSION)

    def pinned(self, prompt="Do the work.\n", **fields):
        return self.call("pinned-agent", model="opus", effort="xhigh", prompt=prompt, **fields)

    def other(self, prompt, **fields):
        return self.call("general-purpose", model="sonnet", effort="high", prompt=prompt, **fields)

    def layer(self, text, project=True):
        folder = self.proj / ".claude" if project else self.root
        folder.mkdir(exist_ok=True)
        (folder / "devenv.local.md").write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def checked(self, code=0):
        """An order file, with an order check that exits `code` in the project layer."""
        checker = self.tmp / "checker.py"
        checker.write_text(f"import sys\nsys.exit({code})\n", encoding="utf-8")
        self.layer(f"## dispatch-check\ncommand: {sys.executable} {checker}\n")
        return self.order_file("plain.md", self.tmp)

    def order_file(self, name, folder=None):
        path = (folder or self.area) / name
        path.write_text("order\n", encoding="utf-8")
        return path

    def asking(self, name, key):
        """A type with both pins whose definition asks for a prompt line."""
        path = self.agent(name, "opus", "high")
        path.write_text(path.read_text(encoding="utf-8").replace("effort: high\n", f"effort: high\n{key}\n"),
                        encoding="utf-8")

    def needs_structure(self, unit):
        self.rows((f"{unit}-goal", 1, 1), (unit, 1, 1), (f"{unit}-judge", 1, 1))

    def code_bad_input(self):
        for raw in (b"not json", b"[]"):
            self.refused(raw, "bad-input")

    def code_cannot_judge(self):
        self.layer(b"## naming\ndescription: required\n\xff\xfe\n")
        self.refused(self.pinned(description="look around"), "cannot-judge")
        (self.root / "state" / "devenv-baseline.json").write_text('{"consent": true, "groups": "x"}', encoding="utf-8")
        self.refused(self.pinned(), "cannot-judge")

    def code_description(self):
        self.layer("## naming\ndescription: required\n")
        self.refused(self.pinned(description="look around"), "description")

    def code_fork_line(self):
        self.refused(self.call("fork", prompt="Go on."), "fork-line")

    def code_internal_error(self):
        self.refused(b"[" * 100000, "internal-error")  # a RecursionError: the input was never read

    def code_judge_lane(self):
        lane = usage.load("rules_layer").SECOND_JUDGMENT_LANES[0]
        self.refused(self.call(lane, model="opus", effort="high"), "judge-lane")
        self.refused(self.pinned("Verdict file: .improve/engine/x-judge-verdict.md\n"), "judge-lane")

    def code_layer_not_own(self):
        order = self.checked()
        subprocess.run(["git", "-C", str(self.proj), "add", "-f", ".claude/devenv.local.md"], check=True)
        self.refused(self.other(f"Order file: {order}\n"), "layer-not-own")

    def code_model_effort(self):
        self.refused(self.call("general-purpose"), "model-effort")
        self.refused(self.call("general-purpose"), "model-effort", CLAUDE_CODE_SUBAGENT_MODEL_FORCE="1")

    def code_name(self):
        self.refused(self.pinned(name="Look_Opus"), "name")

    def code_order_check(self):
        self.refused(self.other(f"Order file: {self.checked(1)}\n"), "order-check")

    def code_order_line(self):
        order = self.checked()
        self.refused(self.other(f"Order file: {order}\nOrder file: {order}\n"), "order-line")
        self.asking("worker-a", f"{gate.ORDER_MARK}: Order file")
        self.refused(self.call("worker-a", model="opus", effort="high"), "order-line")

    def code_order_path(self):
        self.refused(self.other(f"Order file: {self.order_file('x-order.md')} (read it)\n"), "order-path")
        self.checked()
        self.refused(self.other("Order file: plain.md\n"), "order-path")
        self.refused(self.other(f"Order file: {self.tmp / 'missing.md'}\n"), "order-path")

    def code_order_seal(self):
        self.layer("## paths\nrecords_root: .improve\n")
        self.refused(self.pinned(f"Order file: {self.order_file('x-order.md')}\n"), "order-seal")

    def code_pins(self):
        self.refused(self.call("pinned-agent", model="haiku", effort="low"), "pins")

    def code_required_line(self):
        self.asking("upper-agent", f"{gate.MARK}: Upgrade basis")
        self.refused(self.call("upper-agent", model="opus", effort="high"), "required-line")

    def code_round_cap(self):
        self.rows(("plan-review", 1, 0))
        self.refused(self.pinned("Verdict file: .improve/engine/plan-review-verdict.md\n"), "round-cap")

    def code_round_running(self):
        review = self.pinned("Verdict file: .improve/engine/plan-review-verdict.md\n")
        self.let_through(review)
        self.refused(review, "round-running")
        self.refused(self.call("statusline-setup", prompt=review["tool_input"]["prompt"]), "round-running")

    def code_structure_gate(self):
        self.layer("## review-rounds\nrounds: 3\n", project=False)
        order = self.pinned(f"Order file: {self.order_file('x-order.md')}\n", name="xfix-opus-xhigh")
        self.let_through(order)
        self.needs_structure("x")
        self.refused(order, "structure-gate")
        self.refused(self.pinned("Verdict file: .improve/engine/x-verdict.md\n"), "structure-gate")
        self.refused(self.message("xfix-opus-xhigh"), "structure-gate")

    def code_structure_type(self):
        self.refused(self.pinned("Verdict file: .improve/engine/x-structure-verdict.md\n"), "structure-type")

    def code_subagent_order(self):
        self.refused(self.other(f"Order file: {self.checked()}\n", agent_id="a1"), "subagent-order")
        self.asking("worker-a", f"{gate.ORDER_MARK}: Order file")
        self.refused(self.call("worker-a", model="opus", effort="high", agent_id="a1"), "subagent-order")

    def code_verdict_line(self):
        self.refused(self.pinned("Verdict file: a-verdict.md\nVerdict file: b-verdict.md\n"), "verdict-line")
        self.refused(self.pinned("Verdict file: two words-verdict.md\n"), "verdict-line")

    def code_verdict_unrecorded(self):
        review = self.pinned("Verdict file: .improve/engine/plan-review-verdict.md\n")
        self.let_through(review)
        (self.area / "plan-review-verdict.md").write_text(gate.review_verdict(0), encoding="utf-8")
        self.refused(review, "verdict-unrecorded")
        again = self.pinned("Verdict file: .improve/engine/plan-review-verdict.r2.md\n")
        self.refused(again, "verdict-unrecorded")

    def same_refusal(self):
        return self.pinned(name="Look_Opus")

    def same_pass_with_a_notice(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        return dict(self.pinned("Verdict file: plan-review-verdict.md\n"), cwd=str(outside))

    SAME = (same_refusal, same_pass_with_a_notice)


class ReturnCase(Record, replies.LeanReturnCase):
    HOOK = "hook_return.py"

    def args(self, data):
        if isinstance(data, dict) and data["hook_event_name"] == "PreToolUse":
            return ["handback", "--data", self.data, "--root", self.root]
        return ["stop", "--root", self.root]

    def stop_input(self, text, **changes):
        return super().stop_input(text, **{"session_id": SESSION, **changes})

    def handback_input(self, text, **changes):
        return super().handback_input(text, **{"session_id": SESSION, **changes})

    def pointer(self, *more):
        """A stop of a type with the pointer rule, whose reply has two marked lines and `more`."""
        self.own_agent("pointer-agent", f"{MARKED_RULE}\n- End with {peers.HOOK.POINTER_RULE}.")
        return self.stop_input("\n".join(["Additional instructions received: 0", "0 items wait (ran)", *more]),
                               agent_type="pointer-agent")

    def return_file(self):
        path = self.proj / "return.md"
        path.write_text("the return\n", encoding="utf-8")
        return f"return file: {path}"

    def peer(self, text):
        """The stop of a teammate that handed the round to a known peer in this turn."""
        folder = self.tmp / "sess" / "subagents"
        folder.mkdir(parents=True)
        own = folder / f"agent-{peers.AGENT}.jsonl"
        rows = [peers.old(), *peers.prev_turn(), peers.received(peers.PEER), peers.attachment(),
                *peers.sent(peers.PEER)]
        own.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        (folder / f"agent-{peers.AGENT}.meta.json").write_text(json.dumps({"taskKind": "in_process_teammate"}),
                                                               encoding="utf-8")
        return self.stop_input(text, agent_type=peers.LANE, agent_transcript_path=str(own))

    def code_chars(self):
        self.refused(self.stop_input("x" * 2600), "chars")

    def code_evidence(self):
        self.own_agent("check-agent", f"{MARKED_RULE}\n- With a line {peers.HOOK.VERDICT_RULE}, write it there.")
        path = self.proj / "plan-review-verdict.md"
        path.write_text("x\nH 1 · M 0 · L 0\n{H, a, no field}\n", encoding="utf-8")
        reply = f"Additional instructions received: 0\nH 1 · M 0 · L 0\n{path}\n{CHECK_ENDS}"
        self.refused(self.stop_input(reply, agent_type="check-agent"), "evidence")

    def code_lines(self):
        self.refused(self.stop_input(replies.body(31)), "lines")
        self.refused(self.handback_input(replies.body(31)), "lines")

    def code_method(self):
        self.own_agent("marked-agent", MARKED_RULE)
        self.refused(self.stop_input("Changed: a.py", agent_type="marked-agent"), "method")

    def code_peer_chars(self):
        self.refused(self.peer(peers.TEXTS["c301"]), "peer-chars")

    def code_peer_lines(self):
        self.refused(self.peer(peers.TEXTS["six"]), "peer-lines")

    def code_pointer_chars(self):
        self.refused(self.pointer(self.return_file(), "x" * 1200), "pointer-chars")

    def code_pointer_lines(self):
        self.refused(self.pointer(self.return_file(), *"abcdef"), "pointer-lines")

    def code_pointer_many(self):
        self.refused(self.pointer(self.return_file(), self.return_file()), "pointer-many")

    def code_pointer_path(self):
        self.refused(self.pointer("return file: missing.md"), "pointer-path")

    def retried(self, data):
        """A reply that comes back after a send-back: let through, one `pass` line with `retry`."""
        text, line = self.one_line(data)
        self.assertIsNone(text)
        self.full_line(line, "pass", self.proj, ["retry"])

    def code_retry(self):
        self.retried(self.stop_input(replies.body(31), stop_hook_active=True))

    def same_stop_refusal(self):
        return self.stop_input(replies.body(31))

    def same_stop_pass(self):
        return self.stop_input("done")

    def same_handback_refusal(self):
        return self.handback_input(replies.body(31))

    def same_handback_pass(self):
        return self.handback_input("done")

    SAME = (same_stop_refusal, same_stop_pass, same_handback_refusal, same_handback_pass)


class StopCase(Record, stops.LaneCase):
    HOOK = "hook_context.py"
    BACKGROUND = {"id": "bsdvcikyj", "type": "shell", "status": "running", "command": "sleep 900"}
    LANE = "a1111111111111111"
    LISTED, UNLISTED = "rules/r-a.md", "rules/r-b.md"

    def payload(self, **changes):
        return super().payload(**{"session_id": SESSION, **changes})

    def row(self, name, **extra):
        super().row(name, session=SESSION, **extra)

    def sealed(self):
        """A session with an evidence seal; what this returns is cut to change the evidence."""
        folder = self.home / ".claude" / "projects" / "-tmp-proj"
        folder.mkdir(parents=True)
        self.transcript = folder / f"{SESSION}.jsonl"
        self.at(10)
        other = folder / "11111111-0000-4000-8000-000000000001.jsonl"
        other.write_text('{"n": 1}\n' * 50, encoding="utf-8")
        self.assertIsNone(stops.evidence_seal.start(self.payload(), self.root, self.home))
        return other

    def placed(self, name):
        """A sealed session with two placed files, one of them on the user's baseline-skip list, and `name` changed."""
        claude, files = self.home / ".claude", {}
        for key in (self.LISTED, self.UNLISTED):
            (claude / key).parent.mkdir(parents=True, exist_ok=True)
            (claude / key).write_bytes(b"placed\n")
            files[key] = hashlib.sha256(b"placed\n").hexdigest()
        self.user_rules(f"## baseline-skip\n- file: {self.LISTED}\n")
        (self.root / "devenv-baseline.json").write_text(json.dumps({"files": files}), encoding="utf-8")
        self.sealed()
        (claude / name).write_bytes(b"changed\n")

    def code_close_line(self):
        self.user_input()  # a close line is read only after this turn's start
        self.refused(self.payload(last_assistant_message="lane-close: done no-such-lane"), "close-line")

    def code_context(self):
        self.at(95)
        self.refused(self.payload(), "context")

    def code_evidence(self):
        self.sealed().write_text("cut\n", encoding="utf-8")
        self.refused(self.payload(), "evidence")

    def code_main_idle(self):
        self.lane(self.LANE, "bg", finished=True)
        meta = self.transcript.with_suffix("") / "subagents" / f"agent-{self.LANE}.meta.json"
        stops.lane_ledger.append_event(self.ledger(), {"op": "done", "session": SESSION, "ts": time.time(),
                                                       "name": "bg", "agent_id": self.LANE,
                                                       "returned_at": meta.stat().st_mtime})
        self.refused(self.payload(background_tasks=[self.BACKGROUND]), "main-idle")

    def code_placed_listed(self):
        self.placed(self.LISTED)
        self.refused(self.payload(), "placed-listed")

    def code_placed_record(self):
        self.placed(self.UNLISTED)
        self.refused(self.payload(), "placed-record")

    def code_retry(self):
        self.row("wu-3")
        self.refused(self.payload(stop_hook_active=True), "waiting-row", "retry")

    def code_returned_lane(self):
        self.lane(self.LANE, "bg", finished=True)
        self.row("wu-3")  # a return alone does not block
        self.refused(self.payload(), "waiting-row", "returned-lane")

    def code_table_end_line(self):
        self.refused(self.payload(last_assistant_message="| 1 |\nremaining 5 min · done by 10:00"), "table-end-line")

    def code_waiting_row(self):
        self.row("wu-3")
        self.refused(self.payload(), "waiting-row")

    def same_refusal(self):
        self.row("wu-3")
        return self.payload()

    def same_context_refusal(self):
        self.at(95)
        return self.payload()

    def same_pass_with_a_notice(self):
        self.at(75)
        return self.payload()

    SAME = (same_refusal, same_context_refusal, same_pass_with_a_notice)


# --- (a), (c), (d), (e) --------------------------------------------------------------------------------------------
class AgentLineTests(AgentCase):
    def test_a_every_code_comes_from_a_real_refusal(self):
        self.every_code()

    def test_c_a_judged_pass_and_a_refusal_leave_one_whole_line(self):
        self.full_line(self.let_through(self.pinned()), "pass", self.proj, None)
        self.full_line(self.refused(self.call("general-purpose"), "model-effort"), "block", self.proj,
                       ["model-effort"])
        self.let_through(self.call("fork", prompt=gate.FORK_PROMPT))
        self.let_through(dict(self.pinned(), tool_name="Task"))

    def test_c_calls_the_gate_does_not_judge_leave_no_line(self):
        self.not_judged(dict(self.call("general-purpose"), tool_name="Bash"))
        self.layer(f"## project-off\n{self.proj}: agent-gate\n", project=False)
        self.not_judged(self.call("general-purpose"))
        self.not_judged(self.call("general-purpose"))  # the second one shows no notice
        self.chosen([])
        self.not_judged(self.call("general-purpose"))
        self.not_judged(b"not json")

    def test_c_a_message_is_counted_only_when_its_unit_was_judged(self):
        self.let_through(self.pinned(f"Order file: {self.order_file('x-order.md')}\n", name="xfix-opus-xhigh"))
        self.let_through(self.pinned(name="plain-opus-xhigh"))
        self.let_through(self.message("xfix-opus-xhigh"))
        for data in (self.message("xfix-opus-xhigh", agent_id="a1"),
                     self.message("xfix-opus-xhigh", {"type": "shutdown_request"}),
                     self.message("xfix-opus-xhigh", ""), self.message("nobody"), self.message("plain-opus-xhigh"),
                     self.message("xfix-opus-xhigh", cwd=self.tmp)):
            with self.subTest(data=data["tool_input"]):
                self.not_judged(data)
        self.ledger.mkdir(parents=True)  # the round ledger cannot be read: the message goes ahead unjudged
        self.not_judged(self.message("xfix-opus-xhigh"))

    def test_c_without_root_the_record_is_the_homes_and_the_switch_stops_it(self):
        self.root.rename(self.home / ".claude")
        self.record_root = self.home / ".claude" / "state"
        for data, mode in ((self.pinned(), "pass"), (self.call("general-purpose"), "block")):
            self.fire(data, args=[])
            self.assertEqual(mode, self.lines()[-1]["mode"])
        self.fire(self.pinned(), args=[], DEVENV_USAGE_LOG="off")
        self.assertEqual(2, len(self.lines()))

    def test_d_the_words_of_the_call_stay_out_of_the_record(self):
        self.refused(self.pinned(MARK, name=MARK, description=MARK), "name")
        self.refused(self.pinned(f"Verdict file: {MARK} x.md\n", description=MARK), "verdict-line")
        self.let_through(self.pinned(MARK, description=MARK))
        unseen(self)


class ReturnLineTests(ReturnCase):
    def test_a_every_code_comes_from_a_real_refusal(self):
        self.every_code()

    def test_c_a_judged_pass_and_a_refusal_leave_one_whole_line(self):
        self.full_line(self.let_through(self.stop_input("done")), "pass", self.proj, None)
        self.full_line(self.refused(self.stop_input(replies.body(31)), "lines"), "block", self.proj, ["lines"])
        self.let_through(self.handback_input("done"))
        report = self.handback_input(replies.body(31))
        self.refused(report, "lines")
        self.retried(report)  # the report after a denial is judged again and let through: a pass
        self.let_through(self.peer("Round 2 went to the peer."))

    def test_c_calls_the_gate_does_not_judge_leave_no_line(self):
        long = replies.body(31)
        for data in (self.stop_input(None), self.stop_input(long, agent_type="", stop_hook_active=True),
                     self.stop_input(long, agent_type=""),dict(self.handback_input(long), tool_name="Read"),
                     dict(self.handback_input(long), tool_input={}), b"not json", b"[]"):
            with self.subTest(data=str(data)[:60]):
                self.not_judged(data)
        self.lean_off()
        self.not_judged(self.stop_input(long))
        self.not_judged(self.stop_input(long, stop_hook_active=True))
        self.not_judged(self.handback_input(long))
        self.not_judged(self.stop_input(long), code=1, args=["stop", "--bogus"])

    def test_c_a_reply_after_a_send_back_is_a_pass_marked_retry(self):
        for text in ("done", replies.body(31)):
            with self.subTest(lines=text.count("\n") + 1):
                self.retried(self.stop_input(text, stop_hook_active=True))
        self.own_agent("marked-agent", MARKED_RULE)  # a type known only through its meta file
        folder = self.tmp / "meta" / "subagents"
        folder.mkdir(parents=True)
        (folder / f"agent-{peers.AGENT}.meta.json").write_text(json.dumps({"customAgentType": "marked-agent"}),
                                                               encoding="utf-8")
        self.retried(self.stop_input("done", agent_type="", stop_hook_active=True, agent_id=peers.AGENT,
                                     agent_transcript_path=str(folder / f"agent-{peers.AGENT}.jsonl")))

    def test_c_without_root_the_record_is_the_homes_and_the_switch_stops_it(self):
        self.record_root = self.home / ".claude" / "state"
        dev_mode(self.record_root)
        self.fire(self.stop_input(replies.body(31)), args=["stop"])
        self.fire(self.stop_input("done"), args=["stop"], DEVENV_USAGE_LOG="off")
        self.assertEqual([["lines"]], [line["reasons"] for line in self.lines()])

    def test_d_the_words_of_the_reply_stay_out_of_the_record(self):
        self.refused(self.stop_input(f"{MARK}\n{replies.body(31)}"), "lines")
        self.let_through(self.stop_input(MARK))
        unseen(self)

    def test_e_two_reasons_are_one_line_with_two_codes(self):
        self.refused(self.stop_input("\n".join(["x" * 100] * 31)), "lines", "chars")
        self.own_agent("marked-agent", MARKED_RULE)
        self.refused(self.stop_input("\n".join(["x" * 100] * 31), agent_type="marked-agent"), "lines", "chars",
                     "method")


class StopLineTests(StopCase):
    def test_a_every_code_comes_from_a_real_refusal(self):
        self.every_code()

    def test_c_a_judged_pass_and_a_refusal_leave_one_whole_line(self):
        self.full_line(self.let_through(self.payload()), "pass", self.proj, None)
        self.row("wu-3")
        self.full_line(self.refused(self.payload(), "waiting-row"), "block", self.proj, ["waiting-row"])
        for _ in range(2):
            self.refused(self.payload(), "waiting-row")
        self.let_through(self.payload())  # past the three lane blocks of a turn the stop passes

    def test_c_stops_the_hook_does_not_judge_leave_no_line(self):
        self.row("wu-3")
        for changes in ({"agent_id": "a0123456789abcdef"}, {"user_requested": True}, {"stop_reason": "max_tokens"}):
            with self.subTest(changes=changes):
                self.not_judged(self.payload(**changes))
        self.not_judged(b"not json", code=1)
        self.not_judged(b"[]", code=1)
        self.not_judged(self.payload(), code=1, args=["--bogus"])

    def test_c_without_root_the_record_is_the_homes_and_the_switch_stops_it(self):
        self.record_root = self.home / ".claude" / "state"
        dev_mode(self.record_root)
        self.at(95)
        self.fire(self.payload(), args=[])
        self.fire(self.payload(), args=[], DEVENV_USAGE_LOG="off")
        self.assertEqual([["context"]], [line["reasons"] for line in self.lines()])

    def test_d_names_the_user_gave_stay_out_of_the_record(self):
        self.row(MARK)
        self.lane(self.LANE, MARK, finished=True)
        self.refused(self.payload(), "waiting-row", "returned-lane")
        unseen(self)

    def test_d_a_row_named_like_a_fixed_name_is_still_a_waiting_row(self):
        self.row("main idle")
        self.refused(self.payload(), "waiting-row")

    def test_h_the_lane_check_gives_one_code_for_each_kind_of_problem(self):
        self.user_input()  # a close line is read only after this turn's start
        self.row("wu-3")  # rows without a holding blocker: they are no waiting record, so the session is idle too
        self.row("wu-4")
        self.lane(self.LANE, "bg", finished=True)
        said = "\n".join(["lane-close: done no-such-lane", "| lane | state | blocker |", "| --- | --- | --- |",
                          "| a | b | c |", "", "and then", "", "remaining 5 min · done by 10:00"])
        data = self.payload(last_assistant_message=said, background_tasks=[self.BACKGROUND])
        verdict = stops.lane_ledger.stop_verdict(data, root=self.root, home=self.home)
        kinds = ["close-line", "waiting-row", "returned-lane", "main-idle", "table-end-line"]
        self.assertEqual(set(kinds), {kind_of(line) for line in verdict["block"]}, verdict["block"])
        self.assertLess(len(kinds), len(verdict["block"]))  # several problems of one kind, one code
        self.assertEqual(kinds, verdict["codes"])

    def test_e_two_reasons_are_one_line_with_two_codes(self):
        self.sealed().write_text("cut\n", encoding="utf-8")
        self.row("wu-3")
        self.refused(self.payload(), "evidence", "waiting-row")


def kind_of(line):
    """The reason code a line of the lane check's block is about; the line itself when it is of no known kind."""
    for start, code in (("close line not applied", "close-line"), ("waiting row ", "waiting-row"),
                        ("returned lane ", "returned-lane"), ("main idle: ", "main-idle")):
        if line.startswith(start):
            return code
    return "table-end-line" if "remaining-work table" in line else line


def unseen(case):
    """MARK, and the refusals' own words, are in no file of the record."""
    files = [p for p in (case.record_root / "usage").rglob("*") if p.is_file()]
    case.assertTrue(files)
    for path in files:
        text = path.read_text(encoding="utf-8")
        for word in (MARK, "Denied", "hook;"):
            case.assertNotIn(word, text)


# --- (b) -----------------------------------------------------------------------------------------------------------
class SameAnswer:
    """The output, the errors and the exit code are the same whatever the record does."""
    WAYS = ("on", "off", "link", "missing", "exits", "ends the process")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tree = Path(tmp.name).resolve()
        for name in ("scripts", "baseline"):
            shutil.copytree(ROOT / name, cls.tree / name, ignore=shutil.ignore_patterns("__pycache__"))
        cls.scripts = cls.tree / "scripts"

    def way(self, name):
        """Fresh folders, and the record as `name` says. The module that ends the process shows that the answer is
        out before the record is touched."""
        self.setUp()
        module = self.scripts / "usage_log.py"
        module.write_bytes((SCRIPTS / "usage_log.py").read_bytes())
        if name == "off":
            dev_mode(self.record_root, on=False)
        elif name == "link":
            (self.tmp / "target").mkdir()
            (self.record_root / "usage").symlink_to(self.tmp / "target", target_is_directory=True)
        elif name == "missing":
            module.unlink()
        elif name == "exits":
            module.write_text("import sys\nsys.exit(2)\n", encoding="utf-8")
        elif name == "ends the process":
            module.write_text("import os\nos._exit(0)\n", encoding="utf-8")

    def test_b_the_answer_is_the_same_whatever_the_record_does(self):
        for make in self.SAME:
            seen = {}
            for name in self.WAYS:
                self.way(name)
                proc = self.fire(make(self), scripts=self.scripts)
                self.assertEqual("on" == name, bool(self.lines()), name)
                self.assertEqual("refusal" in make.__name__, answer(proc)[0] is not None, (name, proc))
                seen[name] = (proc.returncode, *(out.decode("utf-8").replace(str(self.tmp), "<tmp>")
                                                 for out in (proc.stdout, proc.stderr)))
            self.assertEqual(0, seen["on"][0])
            for name in self.WAYS[1:]:
                with self.subTest(call=make.__name__, way=name):
                    self.assertEqual(seen["on"], seen[name])


class AgentSameTests(SameAnswer, AgentCase):
    def test_b_a_state_module_that_does_not_load_still_gives_the_refusal(self):
        self.way("on")
        module = self.scripts / "devenv_state.py"
        text = module.read_bytes()
        self.addCleanup(module.write_bytes, text)
        module.write_text("this is not python (", encoding="utf-8")
        proc = self.fire(self.pinned(), scripts=self.scripts)  # the input is never read
        self.assertEqual((0, b""), (proc.returncode, proc.stderr))
        self.assertIn("SyntaxError", answer(proc)[0])


class ReturnSameTests(SameAnswer, ReturnCase):
    pass


class StopSameTests(SameAnswer, StopCase):
    pass


# --- (f) -----------------------------------------------------------------------------------------------------------
class QuestionTests(AgentCase):
    """The question the record is for, answered from its lines alone."""

    @staticmethod
    def counted(folder, days):
        since = f"{datetime.now(timezone.utc) - timedelta(days=days):%Y-%m-%dT%H:%M:%SZ}"
        found = [r for r in usage.usage_lines(folder) if r["kind"] == "hook" and r["ts"] >= since]
        return (dict(collections.Counter(r["name"] for r in found)),
                dict(collections.Counter(r["name"] for r in found if r["mode"] == "block")),
                dict(collections.Counter((r["name"], c) for r in found for c in r["reasons"] or ())))

    def test_f_the_lines_say_how_often_each_hook_judged_and_refused_and_why(self):
        transcript = self.tmp / "transcript.jsonl"
        fixtures = ROOT / "tests" / "fixtures" / "hooks"

        def reply(text, **changes):
            data = json.loads((fixtures / "return_stop.json").read_text(encoding="utf-8"))
            data.update(cwd=str(self.proj), last_assistant_message=text, **changes)
            return "hook_return.py", ["stop", "--root", self.record_root], data

        def stop(percent, **changes):
            transcript.write_text(json.dumps(stops.usage_record(10_000 * percent)) + "\n", encoding="utf-8")
            data = json.loads((fixtures / "context_stop.json").read_text(encoding="utf-8"))
            data.update(cwd=str(self.proj), transcript_path=str(transcript), **changes)
            return "hook_context.py", ["--root", self.record_root], data

        def agent(data):
            return "hook_agent.py", ["--root", self.root], data

        both = "\n".join(["x" * 100] * 31)
        for make in (lambda: agent(self.pinned()), lambda: agent(self.call("general-purpose")),
                     lambda: reply(both), lambda: stop(10), lambda: agent(self.pinned(name="Look_Opus")),
                     lambda: reply("done"), lambda: agent(self.call("general-purpose")), lambda: stop(95),
                     lambda: agent(self.pinned()), lambda: reply(replies.body(31)), lambda: reply("done"),
                     lambda: reply(both, stop_hook_active=True), lambda: stop(95, agent_id="a1"),
                     lambda: agent(dict(self.pinned(), tool_name="Read")), lambda: reply("done")):
            hook, args, data = make()
            self.assertEqual(0, run(hook, args, data, self.home, self.proj).returncode)
        folder = self.record_root / "usage"
        old = dict(usage.usage_lines(folder)[0], ts="2020-01-01T00:00:00Z")
        (folder / "2020-01.jsonl").write_text("\n" + json.dumps(old), encoding="utf-8")
        judged, refused, why = self.counted(folder, 7)
        self.assertEqual({"hook_agent.py": 5, "hook_return.py": 6, "hook_context.py": 2}, judged)
        self.assertEqual({"hook_agent.py": 3, "hook_return.py": 2, "hook_context.py": 1}, refused)
        self.assertEqual({("hook_agent.py", "model-effort"): 2, ("hook_agent.py", "name"): 1,
                          ("hook_return.py", "lines"): 2, ("hook_return.py", "chars"): 1,
                          ("hook_return.py", "retry"): 1, ("hook_context.py", "context"): 1}, why)


# --- verdict(), (g) ------------------------------------------------------------------------------------------------
class Coded(str):
    codes = ()


class VerdictTests(unittest.TestCase):
    HOOK = "hook_agent.py"

    def setUp(self):
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in CLEARED:
            os.environ.pop(name, None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        dev_mode(self.root)
        self.module = usage.load("usage_log")
        self.data = {"session_id": SESSION, "cwd": str(self.root), "devenv_judged": True}

    def refusal(self, *codes):
        text = Coded("why")
        text.codes = codes
        return {"decision": "block", "reason": text}

    def lines(self):
        return usage.usage_lines(self.root / "usage")

    def test_a_refusal_without_a_known_code_is_kept_as_uncoded(self):
        plain = {"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": "why"}}
        for out, want in ((plain, ["uncoded"]), ({"decision": "block"}, ["uncoded"]),
                          (self.refusal("no-such-code"), ["uncoded"]),
                          (self.refusal("name", "no-such-code", "name", "other"), ["name", "uncoded"])):
            with self.subTest(out=out):
                for data in (self.data, None, [], {"cwd": 5}):
                    self.module.verdict(self.HOOK, data, out, root=self.root)
                    self.assertEqual(("block", want), (self.lines()[-1]["mode"], self.lines()[-1]["reasons"]))
        self.assertEqual(16, len(self.lines()))
        self.assertNotIn(self.module.UNCODED, {c for row in table().values() for c in row})

    def test_only_the_hooks_own_mark_counts_as_judged(self):
        for value in (False, None, 0, 1, "", "true", []):
            with self.subTest(value=value):
                self.module.verdict(self.HOOK, dict(self.data, devenv_judged=value), None, root=self.root)
                self.assertEqual([], self.lines())

    def test_with_developer_mode_off_only_the_state_is_read(self):
        dev_mode(self.root, on=False)
        with mock.patch.object(self.module, "_sibling", wraps=self.module._sibling) as loads:
            self.module.verdict(self.HOOK, self.data, None, root=self.root)
        self.assertEqual([mock.call("devenv_state")], loads.call_args_list)
        self.assertEqual([], self.lines())

    def test_g_a_line_starts_no_process_and_costs_little(self):
        out, took = self.refusal("name"), []
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a process was started")) as started:
            for _ in range(30):
                begin = time.perf_counter()
                self.module.verdict(self.HOOK, self.data, out, root=self.root)
                took.append((time.perf_counter() - begin) * 1000)
        started.assert_not_called()
        self.assertEqual(30, len(self.lines()))
        load = " ".join(f"{n:.1f}" for n in os.getloadavg()) if hasattr(os, "getloadavg") else "unknown"
        print(f"usage line cost in ms: repeated min {min(took):.2f} median {statistics.median(took):.2f}; "
              f"load {load}", file=sys.stderr)
        self.assertLess(min(took), 5)


# --- (h), (i) ------------------------------------------------------------------------------------------------------
def called(node):
    return node.func.id if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) else None


def functions(tree, *names):
    return [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in names]


def agent_problems(text):
    """(the places of hook_agent.py where a refusal text can leave without a code, the codes only the source or only the
    table has)."""
    tree, bad, codes = ast.parse(text), [], set()
    wrapped = {id(n.args[1]) for n in ast.walk(tree) if called(n) == "coded"}
    for n in ast.walk(tree):
        if called(n) == "deny" and not (called(n.args[0]) == "coded" or isinstance(n.args[0], ast.Name)):
            bad.append(f"deny at {n.lineno}")
        if called(n) == "coded" and isinstance(n.args[0], ast.Constant):
            codes.add(n.args[0].value)
        if called(n) == "cannot" and len(n.args) > 1:
            codes.add(n.args[1].value)
    for f in functions(tree, "decide", "prompt_problem"):
        bad += [f"{called(n)} at {n.lineno}" for n in ast.walk(f) if (called(n) or "").endswith("_problem")
                and called(n) != "prompt_problem" and id(n) not in wrapped]
    codes |= {d.value for f in functions(tree, "cannot") for d in f.args.defaults}
    return bad, codes ^ set(table()["hook_agent.py"])


def builder_problems(text):
    """The returns of hook_return.py's three send-back builders that give a text without a code."""
    found = functions(ast.parse(text), "reason_text", "peer_reason_text", "evidence_reason")
    return [len(found)] + [f"{f.name} at {n.lineno}" for f in found for n in ast.walk(f) if isinstance(n, ast.Return)
                           and called(n.value) != "coded"
                           and not (isinstance(n.value, ast.Constant) and n.value.value is None)]


def reason_problems(text):
    """The values of hook_context.py that go into `reason` without a code, after the number of such values."""
    pairs = []
    for n in ast.walk(ast.parse(text)):
        if isinstance(n, ast.Dict):
            pairs += [v for k, v in zip(n.keys, n.values) if isinstance(k, ast.Constant) and k.value == "reason"]
        elif isinstance(n, ast.Call):
            pairs += [k.value for k in n.keywords if k.arg == "reason"]
    return [len(pairs)] + [f"reason at {v.lineno}" for v in pairs if called(v) != "coded"]


def literal_codes(tree, known):
    """(the codes written as a list in a `coded` call, the calls whose codes are neither that nor in `known`)."""
    codes, unread = set(), []
    for n in ast.walk(tree):
        if called(n) != "coded":
            continue
        if isinstance(n.args[0], ast.List) and all(isinstance(e, ast.Constant) for e in n.args[0].elts):
            codes |= {e.value for e in n.args[0].elts}
        elif ast.unparse(n.args[0]) not in known:
            unread.append(f"coded at {n.lineno}")
    return codes, unread


def return_codes(text):
    """(the `coded` calls of hook_return.py whose codes cannot be read, the codes it can give): the lists written in
    `coded` calls, and what the two builders of a computed list give for the hit names the source writes."""
    tree = ast.parse(text)
    names, peer, pointers = set(), set(), set()
    for n in ast.walk(tree):
        for t in n.targets if isinstance(n, ast.Assign) else ():
            if isinstance(t, ast.Subscript) and getattr(t.value, "id", None) == "hits":
                names.add(t.slice.value)
                pointers |= {n.value.value} if t.slice.value == "pointer" else set()
            elif getattr(t, "id", None) == "hits" and isinstance(n.value, ast.DictComp):
                peer |= {e.elts[0].value for e in n.value.generators[0].iter.elts}
    codes, unread = literal_codes(tree, ("codes", "[f'peer-{name}' for name in hits]"))
    copy = types.ModuleType("hook_return_copy")
    copy.__file__ = str(SCRIPTS / "hook_return.py")
    exec(compile(text, copy.__file__, "exec"), copy.__dict__)
    codes |= set(copy.peer_reason_text(dict.fromkeys(peer, 1), (1, 1), None).codes)
    plain = dict.fromkeys(names - {"pointer"}, 1)
    codes |= set(copy.reason_text(plain, (1, 1), "Again.").codes)
    for value in pointers:
        codes |= set(copy.reason_text(dict(plain, pointer=value), (1, 1), "Again.", pointer=True).codes)
    return unread, codes


def added(node):
    """What an expression adds to a list: both sides of a `+`, what a comprehension reads, else itself."""
    if isinstance(node, ast.BinOp):
        return added(node.left) | added(node.right)
    if isinstance(node, ast.ListComp):
        return set().union(*(added(g.iter) for g in node.generators))
    return {ast.unparse(node)}


def lane_codes(text):
    """(what lane_ledger.stop_verdict puts into `block` without a code for it, or has a code for without putting it
    in, the codes it can put into `codes`). A code belongs to the value paired with it, or to the `if` around its
    `codes.append`."""
    [function] = functions(ast.parse(text), "stop_verdict")
    blocked, coded_for, codes = set(), set(), set()
    for n in ast.walk(function):
        targets = [n.target] if isinstance(n, ast.AugAssign) else n.targets if isinstance(n, ast.Assign) else []
        names = [getattr(t, "id", None) for t in targets]
        if "block" in names:
            blocked |= added(n.value)
        elif "codes" in names:
            for code, there in (pair.elts for pair in n.value.generators[0].iter.elts):
                codes.add(code.value)
                coded_for.add(ast.unparse(there))
        elif isinstance(n, ast.Call) and ast.unparse(n.func) in ("block.append", "block.extend"):
            blocked |= added(n.args[0])
        elif isinstance(n, ast.If):
            for call in (c for s in n.body for c in ast.walk(s) if isinstance(c, ast.Call)):
                if ast.unparse(call.func) == "codes.append":
                    codes.add(call.args[0].value)
                    coded_for.add(ast.unparse(n.test))
    return blocked ^ coded_for, codes


class SourceTests(unittest.TestCase):
    def source(self, name, *swap):
        text = (SCRIPTS / name).read_text(encoding="utf-8")
        if swap:
            self.assertEqual(1, text.count(swap[0]), swap[0])
            text = text.replace(*swap)
        return text

    def test_h_every_refusal_text_of_the_agent_hook_has_a_code_of_the_table(self):
        self.assertEqual(([], set()), agent_problems(self.source("hook_agent.py")))
        for swap in (('coded("order-seal", seal_problem(prompt, claude, cwd))', "seal_problem(prompt, claude, cwd)"),
                     ('coded("name", name_problem(name, kind, pins, found.get("path"), forced))',
                      'name_problem(name, kind, pins, found.get("path"), forced)'),
                     ('deny(coded("pins",', "deny(str(")):
            with self.subTest(swap=swap[1]):
                self.assertNotEqual([], agent_problems(self.source("hook_agent.py", *swap))[0])
        unknown = agent_problems(self.source("hook_agent.py", 'coded("pins"', 'coded("pinz"'))
        self.assertEqual(([], {"pins", "pinz"}), unknown)

    def test_h_every_send_back_text_of_the_return_hook_has_a_code(self):
        self.assertEqual([3], builder_problems(self.source("hook_return.py")))
        self.assertEqual(2, len(builder_problems(self.source("hook_return.py", 'coded(["evidence"],', "str("))))

    def test_h_every_block_reason_of_the_stop_hook_has_a_code(self):
        self.assertEqual([3], reason_problems(self.source("hook_context.py")))
        self.assertEqual(2, len(reason_problems(self.source("hook_context.py", 'coded(verdict["codes"],', "str("))))

    def return_gaps(self, *swap):
        unread, codes = return_codes(self.source("hook_return.py", *swap))
        # `retry` is no send-back code: usage_log.verdict writes it on a `pass` (code_retry is its real call)
        return unread, codes ^ (set(table()["hook_return.py"]) - {"retry"})

    def stop_gaps(self, name=None, *swap):
        """The two halves of the Stop hook's codes, one of them with `swap` when `name` names it."""
        texts = {n: self.source(n, *(swap if n == name else ())) for n in ("hook_context.py", "lane_ledger.py")}
        tree = ast.parse(texts["hook_context.py"])
        codes, unread = literal_codes(tree, ("verdict['codes']", "[c for r in reasons for c in r.codes]",
                                             "evidence_codes(found)"))
        [kinds] = [n.value for f in functions(tree, "evidence_codes") for n in f.body if isinstance(n, ast.Assign)]
        codes |= {pair.elts[0].value for pair in kinds.elts}
        lost, lane = lane_codes(texts["lane_ledger.py"])
        # `retry` is no block code: usage_log.verdict writes it (code_retry is its real call)
        return unread, lost, (codes | lane) ^ (set(table()["hook_context.py"]) - {"retry"})

    def test_h_the_codes_written_in_the_return_hook_are_its_row(self):
        self.assertEqual(([], set()), self.return_gaps())
        for swap, gap in ((('coded(["evidence"],', 'coded(["evidense"],'), {"evidence", "evidense"}),
                          (('hits["method"] = True', 'hits["metod"] = True'), {"method", "metod", "pointer-metod"}),
                          (('("pointer-" if', '("point-" if'), {"pointer-chars", "pointer-lines", "pointer-many",
                                                               "pointer-path", "point-chars", "point-lines",
                                                               "point-many", "point-path"})):
            with self.subTest(swap=swap[1]):
                self.assertEqual(([], gap), self.return_gaps(*swap))

    def test_h_the_codes_written_for_the_stop_hook_are_its_row(self):
        self.assertEqual(([], set(), set()), self.stop_gaps())
        context, lane = "hook_context.py", "lane_ledger.py"
        for name, swap, lost, gap in (
                (context, ('coded(["context"],', 'coded(["contxt"],'), set(), {"context", "contxt"}),
                (context, ('("placed-listed", found', '("placed-list", found'), set(),
                 {"placed-listed", "placed-list"}),
                (lane, ('("waiting-row", found', '("waiting-rows", found'), set(), {"waiting-row", "waiting-rows"}),
                (lane, ('("returned-lane", items)', ""), {"items"}, {"returned-lane"}),
                (lane, ('codes.append("main-idle")', "pass"), {"idle_line"}, {"main-idle"}),
                (lane, ("block.append(idle_line)", "block.append(idle_line)\n        block.append(other)"),
                 {"other"}, set())):
            with self.subTest(swap=swap):
                self.assertEqual(([], lost, gap), self.stop_gaps(name, *swap))

    def test_i_every_registered_hook_has_a_row_or_is_named_as_not_yet(self):
        text = (ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8")
        registered = set(re.findall(r"scripts/(\w+\.py)", text))
        self.assertEqual(registered, set(table()) | set(NOT_YET))
        self.assertEqual(set(), set(table()) & set(NOT_YET))


if __name__ == "__main__":
    unittest.main()
