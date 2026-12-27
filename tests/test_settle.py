"""Tests for `lane_ledger.py settle`: one command that records a returned lane's verdict (review_rounds.record), marks
the lane done (done_check) and names the waiting rows that waited on it, in at most six lines.

A refusal is asserted by the reason `review record` or `lanes done` gives for the same input, not by the exit code
alone: an unknown subcommand already exits 2. Every test works in a temporary home with a fake session folder; the
real ~/.claude is never read or written.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

import test_hook_read as hook_read  # noqa: E402  the helpers only; no class with tests is a name here
import test_lane_ledger as lanes  # noqa: E402

SID = lanes.SID
OK, WRITE, USAGE, NOT_FOUND, INVALID = 0, 1, 2, 5, 6
WORKER = "aworker-1111111111111111"
MAX_LINES = 6


def load(name):
    spec = importlib.util.spec_from_file_location(f"settle_{name}_under_test", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verdict(h=0, m=0, l=0, body="finding one"):
    return f"Additional instructions received: 0\nH {h} · M {m} · L {l}\n{body}\n"


class SettleCase(lanes.Case):
    def setUp(self):
        super().setUp()
        self.rr = load("review_rounds")
        self.area = self.repo / "work"
        self.area.mkdir()
        self.file = self.area / "plan-review-verdict.md"
        self.returns = self.root / "returns" / SID
        self.returns.mkdir(parents=True)

    # --- runs (in this process: the account's home folder is patched to the temporary home) ---------------------
    def call(self, main, *args, cwd=None):
        out, err = io.StringIO(), io.StringIO()
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "CLAUDE_CODE_SESSION_ID": SID}
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.dict(os.environ, env))
            stack.enter_context(mock.patch("pwd.getpwuid", return_value=types.SimpleNamespace(pw_dir=str(self.home))))
            stack.enter_context(contextlib.chdir(cwd or self.repo))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            code = main([str(a) for a in args])
        return types.SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr=err.getvalue(),
                                     lines=(out.getvalue() + err.getvalue()).splitlines())

    def settle(self, *args, cwd=None):
        proc = self.call(self.ll.main, "settle", *args, cwd=cwd)
        self.assertLessEqual(len(proc.lines), MAX_LINES, proc.lines)
        return proc

    def done(self, *args):
        return self.call(self.ll.main, "done", *args)

    def record(self, *args):
        return self.call(self.rr.main, "record", self.area, *args)

    def failing_done(self, *args):
        """A settle whose write to the lane ledger fails."""
        with mock.patch.object(self.ll, "append_event", side_effect=OSError("disk full")):
            return self.settle(*args)

    # --- fixtures ---------------------------------------------------------------------------------------------
    def returned(self, agent_id=WORKER, name="worker", **kw):
        return self.lane(agent_id, name=name, **{"finished": True, "age": 30, **kw})

    def wrote(self, text, path=None):
        path = path or self.file
        path.write_text(text, encoding="utf-8")
        return path

    def saved(self, text, agent=WORKER, n=1):
        path = self.returns / f"{agent}-{n}.md"
        path.write_bytes(text.encode("utf-8"))
        return path

    def from_file(self, text, **kw):
        return ("--from-file", self.saved(text, **kw), "--line2", text.splitlines()[1])

    # --- what the two ledgers hold ----------------------------------------------------------------------------
    def rounds(self, repo=None):
        path = (repo or self.repo) / ".improve" / "state" / "review-rounds.tsv"
        if not path.exists():
            return []
        return [ln.split("\t") for ln in path.read_text(encoding="utf-8").splitlines()
                if ln and not ln.startswith("#")]

    def events(self, *ops):
        path = self.ledger()
        found = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
        return [ev for ev in found if not ops or ev["op"] in ops]

    def written(self):
        """Every file under the state folders, the times of the rows and the events left out."""
        state = self.repo / ".improve" / "state"
        kept = {str(p.relative_to(state)): p.read_bytes() for p in sorted(state.rglob("*")) if p.is_file()
                and p.name != "review-rounds.tsv"}
        return ([r[:6] + r[7:] for r in self.rounds()], kept,
                [{k: v for k, v in ev.items() if k != "ts"} for ev in self.events()],
                self.file.read_bytes() if self.file.exists() else None)

    def assertNothingWritten(self):
        self.assertEqual([], self.rounds())
        self.assertEqual([], self.events("done"))


class SettleTests(SettleCase):
    def test_a_verdict_and_the_done_mark_in_one_command(self):
        self.returned()
        proc = self.settle("worker", "--verdict", self.wrote(verdict(0, 2, 1)))
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual([f"settled: worker ({WORKER})", "plan-review r1: H 0 · M 2 · L 1", "next: proceed"],
                         proc.lines)
        self.assertEqual([["plan-review", "1", "0", "2", "1"]], [r[:5] for r in self.rounds()])
        self.assertEqual([WORKER], [ev["agent_id"] for ev in self.events("done")])

    def test_without_a_verdict_only_the_lane_is_marked(self):
        self.returned()
        proc = self.settle(WORKER)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual([f"settled: worker ({WORKER})"], proc.lines)
        self.assertEqual([], self.rounds())
        self.assertEqual([WORKER], [ev["agent_id"] for ev in self.events("done")])

    def test_a_verdict_with_h_shows_the_fix_pass_whole(self):
        self.returned()
        for cap, said in ((3, "next: fix pass, then review round 2 of 3"),
                          (1, "next: the cap of 1 round is reached with H 2; fix pass, then confirmation round 2: it "
                              "checks only that these findings are closed and is not counted against the cap")):
            with self.subTest(cap=cap):
                (self.home / ".claude" / "devenv.local.md").write_text(f"## review-rounds\nrounds: {cap}\n",
                                                                       encoding="utf-8")
                path = self.wrote(verdict(2), self.area / f"cap{cap}-verdict.md")
                proc = self.settle("worker", "--verdict", path)
                self.assertEqual(OK, proc.returncode, proc.stderr)
                self.assertEqual([f"cap{cap} r1: H 2 · M 0 · L 0", said], proc.lines[1:])

    def test_the_state_is_the_one_record_and_done_leave(self):
        text = verdict(1, 2, 3)
        judge = self.area / "plan-judge-verdict.md"

        def reserve():
            path = self.repo / ".improve" / "state" / "review-running.tsv"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.rr.RUNNING_HEADER + f"plan-judge\t1\t{judge}\t-\t{SID}\t{int(self.now)}\n",
                            encoding="utf-8")

        for name, path, args, before in (
                ("a verdict file", self.file, (), lambda: self.wrote(text)),
                ("a saved return", self.file, self.from_file(text), lambda: None),
                ("a reserved judgment", judge, (), lambda: (reserve(), self.wrote(text, judge)))):
            with self.subTest(name):
                self.returned()
                states = []
                for apart in (False, True):
                    before()
                    if apart:
                        proc = self.record(path, *args)
                        self.assertEqual(OK, proc.returncode, proc.stderr)
                        self.assertEqual(OK, self.done("worker").returncode)
                    else:
                        proc = self.settle("worker", "--verdict", path, *args)
                        self.assertEqual(OK, proc.returncode, proc.stderr)
                    states.append(self.written())
                    subprocess.run(["rm", "-rf", str(self.repo / ".improve"), str(self.ledger()), str(path)],
                                   check=True)
                self.assertEqual(states[1], states[0])
                self.assertEqual(1, len(states[0][0]))
                self.assertEqual(1, len(states[0][2]))

    def test_the_verdicts_folder_picks_the_round_ledger(self):
        """A relative path is read from the folder the command runs in; neither that folder nor the session's working
        folder picks the repository."""
        other = self.tmp / "other"
        (other / "work").mkdir(parents=True)
        subprocess.run(["git", *lanes.GIT_ID, "-C", str(other), "init", "-q"], check=True, capture_output=True)
        self.main_records({"type": "user", "cwd": str(self.repo), "message": {"content": "x"}})
        self.returned()
        self.wrote(verdict(), other / "work" / "plan-review-verdict.md")
        proc = self.settle("worker", "--verdict", "work/plan-review-verdict.md", cwd=other)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual(1, len(self.rounds(other)))
        self.assertEqual([], self.rounds())
        self.assertEqual(1, len(self.events("done")), "the lane ledger is the session's")
        self.wrote(verdict(1), other / "work" / "more-verdict.md")
        proc = self.settle("worker", "--verdict", other / "work" / "more-verdict.md")
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual(["plan-review", "more"], [r[0] for r in self.rounds(other)])

    def test_the_script_runs_it(self):
        self.returned()
        env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "CLAUDE_CODE_SESSION_ID": SID}
        proc = subprocess.run([sys.executable, str(lanes.SCRIPT), "settle", "worker", "--verdict",
                               str(self.wrote(verdict()))], capture_output=True, text=True, encoding="utf-8", env=env,
                              cwd=str(self.repo), timeout=60)
        self.assertEqual((OK, 3, ""), (proc.returncode, len(proc.stdout.splitlines()), proc.stderr))


class RerunTests(SettleCase):
    def test_the_same_command_again_writes_nothing(self):
        self.returned()
        args = ("worker", "--verdict", self.wrote(verdict(0, 1)))
        self.assertEqual(OK, self.settle(*args).returncode)
        before = self.written()
        proc = self.settle(*args)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual([f"settled: worker ({WORKER}) (already marked done)",
                          "plan-review r1: H 0 · M 1 · L 0 (already recorded)", "next: proceed"], proc.lines)
        self.assertEqual(before, self.written())

    def test_a_saved_return_again_writes_nothing(self):
        self.returned()
        args = ("worker", "--verdict", self.file, *self.from_file(verdict(0, 1)))
        self.assertEqual(OK, self.settle(*args).returncode)
        before = self.written()
        proc = self.settle(*args)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual(["plan-review r1: H 0 · M 1 · L 0 (already recorded)", "next: proceed"], proc.lines[1:])
        self.assertEqual(before, self.written())

    def test_a_failed_done_mark_says_what_is_written_and_the_rerun_finishes(self):
        """Goal review H1: the first run made the verdict file from the saved return and wrote its row, so `review
        record` alone would refuse the same command."""
        self.returned()
        text = verdict(1)
        for name, args in (("verdict file", ("--verdict", self.area / "one-verdict.md")),
                           ("saved return", ("--verdict", self.area / "two-verdict.md", *self.from_file(text)))):
            with self.subTest(name):
                key = args[1].name.split("-")[0]
                if len(args) == 2:
                    self.wrote(text, args[1])
                marks = len(self.events("done"))
                proc = self.failing_done("worker", *args)
                self.assertEqual(WRITE, proc.returncode)
                self.assertNotIn("settled:", proc.stdout)
                self.assertIn(f"{key} r1: H 1 · M 0 · L 0", proc.stdout)
                self.assertRegex(proc.stderr, rf"(?m)^lanes: settle: written: .*{key} r1")
                self.assertRegex(proc.stderr, r"(?m)^lanes: settle: not written: .*worker")
                self.assertEqual((1, marks), (sum(r[0] == key for r in self.rounds()), len(self.events("done"))))
                proc = self.settle("worker", *args)
                self.assertEqual(OK, proc.returncode, proc.stderr)
                self.assertIn(f"{key} r1: H 1 · M 0 · L 0 (already recorded)", proc.lines)
                self.assertEqual((1, marks + 1), (sum(r[0] == key for r in self.rounds()), len(self.events("done"))))
                self.returned(age=-5 - marks)  # a later return, so the next subtest has a mark to write

    def test_a_failed_done_mark_without_a_verdict(self):
        self.returned()
        proc = self.failing_done("worker")
        self.assertEqual(WRITE, proc.returncode)
        self.assertNotIn("settle: written", proc.stderr)
        self.assertIn("lanes: settle: not written:", proc.stderr)

    def test_a_ledger_that_fails_while_recording_leaves_the_lane_unmarked(self):
        self.returned()
        rr = load("review_rounds")
        real = self.ll.sibling
        with mock.patch.object(self.ll, "sibling", side_effect=lambda n: rr if n == "review_rounds" else real(n)), \
                mock.patch.object(rr, "record", side_effect=OSError("disk full")):
            proc = self.settle("worker", "--verdict", self.wrote(verdict()))
        self.assertEqual(WRITE, proc.returncode)
        self.assertIn("disk full", proc.stderr)
        self.assertRegex(proc.stderr, r"(?m)^lanes: settle: not written: .*worker")
        self.assertEqual([], self.events("done"))

    def test_changed_bytes_are_the_next_round(self):
        self.returned()
        self.settle("worker", "--verdict", self.wrote(verdict(0, 1)))
        proc = self.settle("worker", "--verdict", self.wrote(verdict(2, body="another")))
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual("plan-review r2: H 2 · M 0 · L 0", proc.lines[1])
        self.assertIn("round", proc.lines[2])
        self.assertEqual(["1", "2"], [r[1] for r in self.rounds()])

    def test_only_a_done_mark_of_this_return_is_skipped(self):
        self.returned(age=300)
        self.settle("worker")
        self.returned(age=-1)  # woken and returned again after the mark
        self.assertEqual([f"settled: worker ({WORKER})"], self.settle("worker").lines)
        self.assertEqual(2, len(self.events("done")))
        self.returned("aother-2222222222222222", "other")
        self.event("baseline", agent_ids=["aother-2222222222222222"], names=["other"])
        self.settle("other")
        self.assertEqual(3, len(self.events("done")), "a baseline is no done mark: `done` writes one too")
        self.returned("athird-3333333333333333", "third")
        self.call(self.ll.main, "pending", "third", "--note", "waits for its job")
        self.settle("third")
        self.assertEqual(4, len(self.events("done")), "a pending lane is closed as `done` closes it")


class RefusalTests(SettleCase):
    def assertSameReason(self, proc, other, code):
        """`proc` (settle) is refused with the reason and the exit code of `other` (record or done)."""
        self.assertEqual(code, other.returncode, other.stderr)
        self.assertEqual(code, proc.returncode, proc.stderr)
        reason = other.stderr.strip().split(": ", 1)[1]
        self.assertTrue(reason)
        self.assertIn(reason, proc.stderr)
        self.assertNotIn("settled:", proc.stdout)

    def test_a_lane_done_refuses_leaves_the_round_ledger_alone(self):
        self.lane(WORKER, name="worker")
        self.lane("a2222222222222222", description="twin", finished=True, age=30)
        self.lane("a3333333333333333", description="twin", finished=True, age=30)
        self.wrote(verdict())
        for target, code in (("worker", NOT_FOUND), ("nobody", NOT_FOUND), ("twin", USAGE)):
            for args in ((), ("--verdict", self.file), ("--verdict", self.area / "new-verdict.md",
                                                         *self.from_file(verdict(1)))):
                with self.subTest(target=target, args=args):
                    self.assertSameReason(self.settle(target, *args), self.done(target), code)
                    self.assertNothingWritten()
                    self.assertFalse((self.area / "new-verdict.md").exists())

    def test_a_verdict_record_refuses_leaves_the_lane_unmarked(self):
        self.returned()
        (self.home / ".claude" / "state" / "devenv-baseline.json").write_text(
            json.dumps({"version": "x", "consent": True, "groups": ["delegation"]}), encoding="utf-8")
        text = verdict()
        there = self.wrote(text, self.area / "there-verdict.md")
        saved = self.from_file(text)
        outside = self.wrote(text, self.tmp / "outside.md")
        for name, args in (
                ("no counts", (self.wrote("one line\n", self.area / "bare-verdict.md"),)),
                ("no file", (self.area / "none-verdict.md",)),
                ("not a key", (self.wrote(text, self.area / "plan review.md"),)),
                ("no reservation of a second judgment", (self.wrote(text, self.area / "plan-judge-verdict.md"),)),
                ("a structure verdict without a saved return",
                 (self.wrote(text, self.area / "plan-structure-verdict.md"),)),
                ("a verdict file that is there without a row", (there, *saved)),
                ("a second line that differs", (self.file, *saved[:3], "H 1 · M 0 · L 0")),
                ("a file outside the returns", (self.file, "--from-file", outside, "--line2", text.splitlines()[1])),
                ("one option of two", (self.file, *saved[:2]))):
            with self.subTest(name):
                proc = self.settle("worker", "--verdict", *args)
                self.assertSameReason(proc, self.record(*args), USAGE)
                self.assertRegex(proc.stderr, r"(?m)^lanes: settle: not written: .*worker")
                self.assertNothingWritten()

    def test_a_folder_outside_git_is_the_records_refusal(self):
        self.returned()
        away = self.tmp / "away"
        away.mkdir()
        path = self.wrote(verdict(), away / "x-verdict.md")
        self.assertSameReason(self.settle("worker", "--verdict", path), self.call(self.rr.main, "record", away, path), 3)
        self.assertEqual([], self.events("done"))

    def test_a_recorded_verdict_file_is_skipped_only_for_its_own_saved_return(self):
        self.returned()
        text = verdict(0, 1)
        args = (self.file, *self.from_file(text))
        self.assertEqual(OK, self.settle("worker", "--verdict", *args).returncode)
        before = self.written()
        other = self.from_file(verdict(0, 1, body="of another round"), n=2)
        for name, more in (("another saved return", other), ("another second line", (*args[1:4], "H 9 · M 0 · L 0"))):
            with self.subTest(name):
                self.assertSameReason(self.settle("worker", "--verdict", self.file, *more),
                                      self.record(self.file, *more), USAGE)
                self.assertEqual(before, self.written())
        self.wrote(verdict(0, 1, body="changed after the record"))
        self.assertSameReason(self.settle("worker", "--verdict", *args), self.record(*args), USAGE)
        self.assertEqual(1, len(self.rounds()))

    def test_wrong_arguments_are_usage_errors_and_write_nothing(self):
        self.returned()
        self.wrote(verdict())
        for args in ((), ("--verdict", self.file), ("worker", "extra"), ("worker", "--verdict"),
                     ("worker", "--from-file", "x", "--line2", "y"), ("worker", "--key", "k"),
                     ("worker", "--verdict", self.file, "--verdict", self.file)):
            with self.subTest(args):
                proc = self.call(self.ll.main, "settle", *args)
                self.assertEqual(USAGE, proc.returncode)
                self.assertRegex(proc.stderr.splitlines()[0], r"^lanes: .*(settle|--)")
                self.assertNothingWritten()


class StructureTests(SettleCase):
    def setUp(self):
        super().setUp()
        self.returned()
        self.state = self.repo / ".improve" / "state"
        self.state.mkdir(parents=True)
        self.ko = self.rr.KO_STRUCTURE

    def stand(self, unit="x", hs=(1, 1), first=True):
        """Rows of `unit` with H above 0, in 2026-01-01."""
        with (self.state / "review-rounds.tsv").open("a", encoding="utf-8") as fh:
            for n, h in enumerate(hs, 1):
                key = f"{unit}-goal" if first else unit
                sha = hashlib.sha256(f"{key}:{n}".encode()).hexdigest()
                fh.write(f"{key}\t{n}\t{h}\t0\t0\t{sha}\t2026-01-01T00:00:0{n}Z\treview-archive/{sha[:32]}-r{n}.md\n")

    def structure_text(self, *findings):
        ko = self.ko
        return "\n".join([ko["found"], "H 0 · M 0 · L 0", *(f"{ko['finding']} {k} · gist (read)" for k in findings),
                          f"{ko['cause']} one cause (read)",
                          *(f"{ko['option']} {n}: way {n} · {ko['cost']} some (read)" for n in (1, 2)),
                          f"{ko['pick']} {ko['option']} 1 (read)"]) + "\n"

    def structure_lane(self, target, name="fresh", ago=300):
        """A returned lane the Agent gate recorded for the structure verdict file `target`."""
        agent = f"a{name}-4444444444444444"
        stamp = self.ll.time.strftime("%Y-%m-%dT%H:%M:%SZ", self.ll.time.gmtime(self.now - ago - 100))
        with (self.state / "lane-units.tsv").open("a", encoding="utf-8") as fh:
            fh.write(f"{name}\t{stamp}\tverdict={target}\n")
        self.ll.record_start(self.root, SID, agent, now=self.now - ago)
        self.returned(agent, name)
        return agent

    def test_the_structure_review_line_keeps_all_but_the_return_rules(self):
        self.stand(hs=(1, 1))
        path = self.wrote(verdict(1), self.area / "x-verdict.md")
        proc = self.settle("worker", "--verdict", path)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        line = proc.lines[2]
        whole = self.record(path).stdout.splitlines()[1]
        head, rules = whole.split(". The counted verdicts", 1)
        self.assertIn(self.rr.STRUCTURE_RETURN_RULES[0], rules)
        self.assertTrue(head.startswith("next: structure review of x: 3 verdicts"), head)
        self.assertIn(f"`Verdict file: {self.area / 'x-structure-verdict.md'}`", head)
        self.assertTrue(head.endswith("recorded from its saved return with --from-file"), head)
        self.assertEqual(f"{head} (rules: dispatch plan {self.area} x --role structure)", line)

    def test_the_rules_command_runs_in_the_ledgers_repository(self):
        """`plan --role structure` reads the ledger of the folder it runs in."""
        self.stand(hs=(1, 1))
        path = self.wrote(verdict(1), self.area / "x-verdict.md")
        line = self.settle("worker", "--verdict", path, cwd=self.home).lines[2]
        self.assertTrue(line.endswith(f" (rules: cd {self.repo} && dispatch plan {self.area} x --role structure)"), line)

    def test_a_unit_no_structure_verdict_can_be_ordered_for_keeps_its_reason(self):
        unit = "u" * 195  # its `-structure` key is over 200 characters
        self.stand(unit, hs=(1, 1))
        path = self.wrote(verdict(1), self.area / f"{unit}.md")
        line = self.settle("worker", "--verdict", path).lines[2]
        self.assertEqual(self.record(path).stdout.splitlines()[1], line)
        self.assertIn("correct the ledger key first", line)

    def test_a_structure_verdict_is_recorded_once_and_the_rerun_marks_the_lane(self):
        self.stand(hs=(1, 1, 1))
        target = self.area / "x-structure-verdict.md"
        agent = self.structure_lane(target)
        text = self.structure_text("x-goal r1", "x-goal r2", "x-goal r3")
        args = ("fresh", "--verdict", target, *self.from_file(text, agent=agent))
        proc = self.failing_done(*args)
        self.assertEqual(WRITE, proc.returncode, proc.stderr)
        self.assertIn("next: structure verdict r1 of x recorded", proc.stdout)
        rows = self.rounds()
        self.assertEqual("x-structure", rows[-1][0])
        proc = self.settle(*args)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual("x-structure r1: H 0 · M 0 · L 0 (already recorded)", proc.lines[1])
        self.assertTrue(proc.lines[2].startswith("next: "), proc.lines)
        self.assertIn(f"main-x.md as the line `{self.ko['chosen']} x-structure r1 · <option> · <reason>`", proc.lines[2])
        self.assertNotIn("user's decision", proc.lines[2])
        self.assertEqual((rows, [agent]), (self.rounds(), [ev["agent_id"] for ev in self.events("done")]))
        self.assertEqual(text.encode("utf-8"), target.read_bytes())

    def test_the_second_structure_verdict_asks_for_the_users_decision_again(self):
        self.stand(hs=(1, 1, 1))
        first = self.area / "x-structure-verdict.md"
        agent = self.structure_lane(first, "one")
        text = self.structure_text("x-goal r1", "x-goal r2", "x-goal r3")
        self.assertEqual(OK, self.settle("one", "--verdict", first, *self.from_file(text, agent=agent)).returncode)
        self.stand(hs=(1, 1, 1), first=False)
        second = self.area / "x-structure-verdict.r2.md"
        agent = self.structure_lane(second, "two", ago=200)
        args = ("two", "--verdict", second, *self.from_file(self.structure_text("x r1", "x r2", "x r3"), agent=agent))
        for again in (False, True):
            with self.subTest(again=again):
                proc = self.settle(*args)
                self.assertEqual(OK, proc.returncode, proc.stderr)
                self.assertIn("x-structure r2 ·", proc.lines[2])
                self.assertIn("and record the user's decision", proc.lines[2])

    def test_a_structure_verdict_file_without_a_row_is_the_records_refusal(self):
        self.stand(hs=(1, 1, 1))
        target = self.area / "x-structure-verdict.md"
        agent = self.structure_lane(target)
        text = self.structure_text("x-goal r1", "x-goal r2", "x-goal r3")
        self.wrote(text, target)
        args = (target, *self.from_file(text, agent=agent))
        proc = self.settle("fresh", "--verdict", *args)
        self.assertEqual(USAGE, proc.returncode)
        self.assertIn("the verdict file is already there", proc.stderr)
        self.assertIn(self.record(*args).stderr.strip().split(": ", 1)[1], proc.stderr)
        self.assertEqual((3, []), (len(self.rounds()), self.events("done")))


class WaitingRowTests(SettleCase):
    def setUp(self):
        super().setUp()
        self.returned(description="the plan review")
        self.lane("abusy-5555555555555555", name="busy")

    def test_the_rows_that_waited_on_the_lane_are_named_and_kept(self):
        self.add("by name", lanes.lane("worker"))
        self.add("by id", {"kind": "none", "evidence": ""}, lanes.lane(WORKER))
        self.add("by description", {"kind": "files", "evidence": "the plan review"}, files=[self.repo / "a.py"])
        self.add("another lane", lanes.lane("busy"))
        self.add("another row", lanes.lane("by name"))
        self.add("a question", {"kind": "user", "evidence": "worker"})
        self.add("dropped", lanes.lane("worker"))
        self.event("drop", "dropped", note="x")
        proc = self.settle("worker", "--verdict", self.wrote(verdict()))
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual("waiting on it: by name, by id, by description", proc.lines[-1])
        self.assertEqual(4, len(proc.lines))
        self.assertEqual(["drop"], [ev["op"] for ev in self.events("drop", "defer")], "no row is changed")

    def test_a_blocker_that_follows_a_waiting_row_of_the_same_name_is_not_the_lanes(self):
        """judge_blocker reads a `lane` blocker naming a waiting row as that row while the lane does not run."""
        self.add("the plan review", lanes.lane("busy"))
        self.add("after the row", lanes.lane("the plan review"))
        self.assertEqual([f"settled: worker ({WORKER})"], self.settle("worker").lines)

    def test_a_row_whose_evidence_two_lanes_share_is_not_judged(self):
        self.returned("atwin-6666666666666666", "twin", description="the plan review")
        self.add("unclear", lanes.lane("the plan review"))
        self.add("clear", lanes.lane("worker"))
        proc = self.settle("worker", "--verdict", self.wrote(verdict()))
        self.assertEqual(INVALID, proc.returncode)
        self.assertEqual(["waiting on it: clear"], proc.lines[3:4])
        self.assertEqual(5, len(proc.lines))
        self.assertIn("unclear", proc.lines[4])
        self.assertIn("ambiguous: 2 lanes share that description", proc.lines[4])
        self.assertEqual((1, 1), (len(self.rounds()), len(self.events("done"))), "what was judged is written")
        other = self.settle("busy")  # a lane the shared description does not name
        self.assertNotIn("unclear", other.stderr)

    def test_no_output_is_over_six_lines(self):
        """The most lines at once: warnings of both ledgers' layers, a verdict, a waiting row, an unclear one."""
        (self.home / ".claude" / "devenv.local.md").write_text(
            "## review-rounds\nrounds: many\nrel/path: rounds 2\n\n## lane-ledger\nmax-running: none\nbusy-minutes: x\n",
            encoding="utf-8")
        self.returned("atwin-6666666666666666", "twin", description="the\nplan review")
        self.lane(WORKER, description="the\nplan review", finished=True, age=30)
        self.add("unclear", lanes.lane("the\nplan review"))
        self.add("unclear too", lanes.lane("the\nplan review"))
        self.add("clear", lanes.lane(WORKER))
        args = (WORKER, "--verdict", self.wrote(verdict(1)))
        proc = self.settle(*args)
        self.assertEqual(INVALID, proc.returncode)
        self.assertEqual(MAX_LINES, len(proc.lines), proc.lines)
        for warning in (*self.record(self.file).stderr.splitlines(), *self.done(WORKER).stderr.splitlines()):
            self.assertIn(warning, proc.stderr)
        self.returned(age=-5)
        self.assertEqual(WRITE, self.failing_done(*args).returncode)  # settle() holds the limit


class SubagentTests(hook_read.HookReadCase):
    """The guard reads MUTATING of lane_ledger.py: a subagent's settle is refused as its other ledger changes are."""
    ENTRY = "python3 ~/.claude/scripts/devenv_engine.py"

    def test_a_subagent_cannot_settle_and_the_main_session_can(self):
        hook = hook_read.load("hook_read")
        tail = "settle worker --verdict .improve/engine/x-verdict.md"
        saved = "--from-file ~/.claude/state/returns/s/aworker-1.md --line2 'H 0 · M 0 · L 0'"
        for cmd in (f"{self.ENTRY} lanes settle worker", f"{self.ENTRY} lanes {tail}",
                    f"{self.ENTRY} lanes {tail} {saved}", "python3 /p/scripts/lane_ledger.py settle worker",
                    f"uv run python /p/scripts/lane_ledger.py {tail}", f"cd /tmp && {self.ENTRY} lanes settle worker"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))
                data = self.bash(cmd)
                data["agent_id"] = "a0123456789abcdef"
                self.assertEqual(hook.SUBAGENT_LANES_REASON, self.assertDenied(data))

    def test_settle_is_a_change_command_of_the_ledger(self):
        self.assertIn("settle", load("lane_ledger").MUTATING)
        self.assertTrue(hook_read.load("hook_read").lanes_change("time x /p/scripts/lane_ledger.py --x settle worker"))


if __name__ == "__main__":
    unittest.main()
