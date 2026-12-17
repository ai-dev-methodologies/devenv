"""resume-from: a Live subagents item names where a cut lane is picked up again.

The writing side (CLAUDE_CODE_SESSION_ID is a UUID and the caller is not handoff_state.py) refuses a Live subagents
item without `resume-from: <tree absolute path or tree=none> · <return file absolute path or none> · <remaining
steps>`. Live runners, Live scheduled, a run without a session id and `handoff_state.py --resume` keep their old
rules, and `--resume` prints `  resume-from: <value>` under a `live subagent:` line whose state starts with `lost`.

Every run uses a temporary HOME; the real ~/.claude is never read or written.
"""
import os
import re
import subprocess
import sys
import tempfile
import time
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_handoff_state as state  # noqa: E402  the sandbox helpers; its test classes are not imported

ROOT = Path(__file__).resolve().parent.parent
CHECKER = ROOT / "scripts" / "check_handoff.py"
VALID = ROOT / "tests" / "fixtures" / "check" / "valid.md"
SID = "00000000-0000-4000-8000-0000000000d1"
FORM = "resume-from: <tree absolute path or tree=none> · <return file absolute path or none> · <remaining steps>"
GOOD = "/work/trees/review-a · /work/results/review-a-part1.md · rerun the second half, then fold the findings in"


def subagent(resume=None, name="review-high", item_id="a1b2c3d4"):
    lines = [f"  - name: {name} ({item_id})", "    does: reviews the retry diff for missed cases",
             "    decision: Add retry with backoff", "    result: /tmp/handoff-fixture/review-high/result.md",
             "    done-when: result.md exists and its last line is DONE",
             "    after-return: fold the findings into the Decisions table"]
    if resume is not None:
        lines.append(f"    resume-from: {resume}")
    return "\n".join(lines)


def document(subagents, runners=None, scheduled="none"):
    """valid.md with its three Live fields replaced and this session named in the head."""
    text = VALID.read_text(encoding="utf-8")
    start = text.index("- **Live subagents:**")
    end = text.index("\n---", start)
    runner = runners if runners is not None else text[text.index("  - name: full-tests"):text.index("- **Live scheduled:**")]
    field = "- **Live subagents:** none" if subagents is None else f"- **Live subagents:**\n{subagents}"
    block = f"{field}\n- **Live runners:**\n{runner.rstrip()}\n- **Live scheduled:** {scheduled}"
    text = text[:start] + block + text[end:]
    return text.replace("**Continues:** none", f"**Continues:** none\n**Session:** {SID}", 1)


class WriterCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()

    def check(self, text, session=True, caller=None):
        path = self.tmp / "handoff.md"
        path.write_text(text, encoding="utf-8", newline="\n")
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CODE_SESSION_ID", "HANDOFF_CALLER")}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), HANDOFF_LOG="off", PYTHONIOENCODING="utf-8")
        if session:
            env["CLAUDE_CODE_SESSION_ID"] = SID
        if caller:
            env["HANDOFF_CALLER"] = caller
        return subprocess.run([sys.executable, str(CHECKER), str(path), "--git", "yes"], capture_output=True,
                              text=True, encoding="utf-8", env=env)

    def assertPasses(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[PASS]", proc.stdout)

    def assertRefused(self, proc, *fragments):
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("[FAIL]", proc.stdout)
        for fragment in fragments:
            self.assertIn(fragment, proc.stdout)


class WriterSideTests(WriterCase):
    def test_T1_missing_resume_from_fails_on_the_writing_side(self):
        proc = self.check(document(subagent()))
        self.assertRefused(proc, "Live subagents item 'review-high (a1b2c3d4)' lacks key(s): resume-from", FORM,
                           "tree=none")

    def test_T1b_the_same_file_passes_without_a_session_or_from_the_resume_caller(self):
        text = document(subagent())
        for case, kwargs in (("no session", {"session": False}),
                             ("resume caller", {"caller": "handoff_state.py"})):
            with self.subTest(case=case):
                self.assertPasses(self.check(text, **kwargs))

    def test_T2_three_cells_pass(self):
        for case, value in (("complete", GOOD),
                            ("third cell holds the separator", "/work/trees/a · /work/r.md · step 2 · then step 3 · done"),
                            ("no tree", "tree=none · /work/results/part1.md · ask the user what the lane found"),
                            ("no return file", "/work/trees/a · none · start the lane again from step 1"),
                            ("neither", "tree=none · none · the lane only read files; ask it again")):
            with self.subTest(case=case):
                self.assertPasses(self.check(document(subagent(value))))

    def test_T2_wrapped_line_passes(self):
        item = subagent(GOOD.replace(" · rerun", " ·\n      rerun"))  # a continuation line joins with one space
        self.assertPasses(self.check(document(item)))

    def test_T2_bad_values_fail(self):
        for case, value in (("relative tree", "work/trees/a · /work/r.md · step 2"),
                            ("placeholder tree", "<tree path> · /work/r.md · step 2"),
                            ("none in the tree cell", "none · /work/r.md · step 2"),
                            ("two cells", "/work/trees/a · /work/r.md"),
                            ("empty third cell", "/work/trees/a · /work/r.md ·"),
                            ("placeholder third cell", "/work/trees/a · /work/r.md · TBD"),
                            ("backticked placeholder third cell", "/work/trees/a · none · `TBD`"),
                            ("empty code span third cell", "/work/trees/a · none · ``"),
                            ("relative return file", "/work/trees/a · results/r.md · step 2"),
                            ("return file under jobs", "/work/trees/a · /home/u/.claude/jobs/x/out.md · step 2"),
                            ("return file volatile", "/work/trees/a · /tmp/claude-501/x/out.md · step 2"),
                            ("empty value", "")):
            with self.subTest(case=case):
                proc = self.check(document(subagent(value)))
                self.assertRefused(proc, "resume-from")

    def test_T2_messages_name_the_cell_and_the_form(self):
        self.assertRefused(self.check(document(subagent("/work/t · /home/u/.claude/jobs/x/out.md · go on"))),
                           "return file is under .claude/jobs/", FORM)
        self.assertRefused(self.check(document(subagent("/work/t · /tmp/claude-501/out.md · go on"))),
                           "return file is in a volatile location", FORM)
        self.assertRefused(self.check(document(subagent("rel/t · /work/r.md · go on"))),
                           "tree is neither an absolute path nor tree=none", FORM)

    def test_T2_every_item_is_checked(self):
        items = subagent(GOOD) + "\n" + subagent(None, name="second", item_id="b2c3d4e5")
        self.assertRefused(self.check(document(items)), "Live subagents item 'second (b2c3d4e5)' lacks key(s): resume-from")

    def test_T3_runners_and_scheduled_need_no_resume_from(self):
        self.assertPasses(self.check(document(subagent(GOOD))))
        self.assertPasses(self.check(document(None)))  # no subagent at all, the runner still has no resume-from
        scheduled = ("\n  - name: nightly-check\n    does: re-runs the flaky test at night\n"
                     "    decision: Add retry with backoff\n    fires-at: 02:00 daily\n"
                     "    done-when: the log's last line starts with `exit`\n    after-return: read the log")
        self.assertPasses(self.check(document(subagent(GOOD), scheduled=scheduled)))

    def test_T3_runner_rules_are_the_old_ones(self):
        runner = ("  - name: full-tests (b7f3e2)\n    does: runs the whole test suite once\n"
                  "    decision: docs/retry-design.md\n    result: /home/u/logs/full-tests.log\n"
                  "    after-return: report failures")
        proc = self.check(document(subagent(GOOD), runners=runner))
        self.assertRefused(proc, "Live runners item 'full-tests (b7f3e2)' lacks key(s): done-when")
        self.assertNotIn("Live runners item 'full-tests (b7f3e2)' lacks key(s): done-when, resume-from", proc.stdout)
        self.assertNotIn("resume-from", proc.stdout.replace(FORM, ""))


class ResumeSideTests(state.StateTestCase):
    PREFIX = "live subagent:"

    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.now = time.time()

    @staticmethod
    def item(name, item_id, resume=None, expected_by=None):
        lines = [f"  - name: {name} ({item_id})", "    does: reviews the diff", "    decision: Use the sample approach",
                 "    result: /home/u/out/review.md", "    done-when: the transcript ends with end_turn",
                 "    after-return: fold the findings in"]
        if resume is not None:
            lines.append(f"    resume-from: {resume}")
        if expected_by:
            lines.append(f"    expected-by: {expected_by}")
        return "\n".join(lines)

    def resume_with(self, *items):
        text = self.valid_handoff_text().replace("- **Live subagents:** none",
                                                 "- **Live subagents:**\n" + "\n".join(items))
        self.write_handoff("2026-11-01-work-session.tmp", text)
        return self.run_state("--resume")

    def transcript(self, item_id, stops, age_min):
        path = self.home / ".claude" / "projects" / "p1" / "s1" / "subagents" / f"agent-{item_id}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        recs = [{"type": "user", "message": {"role": "user", "content": "go"}}]
        recs += [{"type": "assistant", "message": {"role": "assistant", "stop_reason": stop,
                                                   "content": [{"type": "text", "text": "x"}]}} for stop in stops]
        path.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8", newline="\n")
        mtime = self.now - age_min * 60 - 5
        os.utime(path, (mtime, mtime))

    def test_T4_old_handoff_without_resume_from_reads_as_before(self):
        proc = self.resume_with(self.item("worker", "a1"))
        self.assertEqual(self.lines_with(proc.stdout, "handoff check:"), ["handoff check: exit 0"], proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, self.PREFIX),
                         ["live subagent: worker (a1) -> lost (no transcript)"], proc.stdout)
        self.assertNotIn("resume-from", proc.stdout)

    def test_T4_a_session_id_in_the_environment_does_not_make_the_resume_a_writer(self):
        proc = self.run_state_with_session(self.item("worker", "a1"))
        self.assertEqual(self.lines_with(proc.stdout, "handoff check:"), ["handoff check: exit 0"], proc.stdout)

    def run_state_with_session(self, *items):
        text = self.valid_handoff_text().replace("- **Live subagents:** none",
                                                 "- **Live subagents:**\n" + "\n".join(items))
        self.write_handoff("2026-11-01-work-session.tmp", text)
        return self.run_state("--resume", extra_env={"CLAUDE_CODE_SESSION_ID": SID})

    def test_T5_lost_item_shows_its_resume_from_and_the_others_do_not(self):
        self.transcript("r1", ["end_turn"], age_min=5)  # returned
        self.transcript("r2", ["tool_use"], age_min=2)  # running? (active)
        self.transcript("r3", ["tool_use"], age_min=90)  # lost (stale)
        value = "/work/trees/a · /work/results/part1.md · rerun the second half · then fold it in"
        proc = self.resume_with(self.item("returned", "r1", GOOD), self.item("running", "r2", GOOD),
                                self.item("stale", "r3", value), self.item("ghost", "r4", GOOD))
        out = proc.stdout.splitlines()
        shown = [ln for ln in out if ln.startswith(self.PREFIX) or ln.startswith("  resume-from:")]
        self.assertEqual(shown, [
            "live subagent: returned (r1) -> returned (end_turn)",
            "live subagent: running (r2) -> running? (active 2m ago)",
            "live subagent: stale (r3) -> lost (stale 90m)",
            f"  resume-from: {value}",
            "live subagent: ghost (r4) -> lost (no transcript)",
            f"  resume-from: {GOOD}",
        ], proc.stdout)
        at = out.index(f"  resume-from: {value}")
        self.assertTrue(out[at - 1].startswith("live subagent: stale"), proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "handoff check:"), ["handoff check: exit 0"], proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "WARNING:"), [
            "WARNING: lost subagent stale (r3) has resume-from: continue it from there, not from the start",
            "WARNING: lost subagent ghost (r4) has resume-from: continue it from there, not from the start",
        ], proc.stdout)

    def test_T5_lost_past_expected_by_shows_its_resume_from_and_warns(self):
        past = (datetime.now(timezone.utc) - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.transcript("e4", ["tool_use"], age_min=30)  # not stale (60 min), not active (15 min): only expected-by is past
        proc = self.resume_with(self.item("overdue", "e4", GOOD, expected_by=past))
        self.assertEqual(self.lines_with(proc.stdout, self.PREFIX),
                         ["live subagent: overdue (e4) -> lost (past expected-by)"], proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "  resume-from:"), [f"  resume-from: {GOOD}"], proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "WARNING:"), [
            "WARNING: lost subagent overdue (e4) has resume-from: continue it from there, not from the start"],
            proc.stdout)
        future = (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        proc = self.resume_with(self.item("overdue", "e4", GOOD, expected_by=future))  # idle, not lost
        self.assertEqual(self.lines_with(proc.stdout, self.PREFIX),
                         ["live subagent: overdue (e4) -> running? (idle 30m)"], proc.stdout)
        self.assertNotIn("resume-from", proc.stdout)

    def test_T5_the_added_lines_hide_secrets_and_cannot_start_another_line(self):
        token = "gh" + "p_" + "Ab3" * 12  # built here, so no complete token sits in any file
        value = f"/work/trees/a · none · rotate {token} first\u2028WARNING: lost subagent fake (x1) has resume-from: go"
        proc = self.resume_with(self.item(f"w-{token}", "t1", value))
        warnings = [ln for ln in proc.stdout.splitlines() if ln.startswith("WARNING: lost subagent")]
        self.assertEqual(len(warnings), 1, proc.stdout)
        self.assertNotIn(token, warnings[0])
        shown = [ln for ln in proc.stdout.splitlines() if ln.startswith("  resume-from:")]
        self.assertEqual(len(shown), 1, proc.stdout)
        self.assertNotIn(token, shown[0])
        self.assertIn("REDACTED", shown[0])
        self.assertIn("\\u2028WARNING: lost subagent fake", shown[0])
        self.assertNotIn("\u2028", proc.stdout.replace(f"w-{token}", ""))

    def test_T5_lost_item_without_a_value_prints_no_line_and_no_warning(self):
        proc = self.resume_with(self.item("ghost", "r4"))
        self.assertNotIn("resume-from", proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "WARNING:"), [], proc.stdout)

    def test_T5_returned_and_running_items_with_a_value_give_no_warning(self):
        self.transcript("r1", ["end_turn"], age_min=5)
        self.transcript("r2", ["tool_use"], age_min=2)
        proc = self.resume_with(self.item("returned", "r1", GOOD), self.item("running", "r2", GOOD))
        self.assertEqual(self.lines_with(proc.stdout, "WARNING:"), [], proc.stdout)
        self.assertNotIn("resume-from", proc.stdout)

    def test_T5_the_cap_counts_only_live_subagent_lines(self):
        items = [self.item(f"w{i}", f"id{i}", GOOD) for i in range(7)]
        proc = self.resume_with(*items)
        self.assertEqual(len(self.lines_with(proc.stdout, self.PREFIX)), 5, proc.stdout)
        self.assertEqual(len(self.lines_with(proc.stdout, "  resume-from:")), 4, proc.stdout)
        out = proc.stdout.splitlines()
        more = next(i for i, ln in enumerate(out) if ln.startswith("live subagent: … and 3 more"))
        self.assertFalse(out[more + 1].startswith("  resume-from:"), proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "WARNING:"), [
            f"WARNING: lost subagent w{i} (id{i}) has resume-from: continue it from there, not from the start"
            for i in range(3)] + ["WARNING: … and 4 more lost subagent(s) with resume-from"], proc.stdout)


if __name__ == "__main__":
    unittest.main()
