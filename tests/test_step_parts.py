"""Specifies the `read step:` lines of handoff_state.py (--resume, --carry) and check_handoff.py: which `## ` section
of which step file a warning or failure needs (scripts/step_parts.py). Every case runs the real script as a
subprocess with a temporary HOME and a temporary repository, then cuts the named range out of the step file."""
import ast
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import test_check_handoff as tc
import test_handoff_state as hs

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
EXCEPTIONS = "resume-handoff/steps/exceptions.md"
FIX = "handoff/steps/fix.md"
GATES = "handoff/steps/gates.md"

S0 = (EXCEPTIONS, "Step 0 The after-handoff warnings")
S1 = (EXCEPTIONS, "Step 1 Finding the file")
S5 = (EXCEPTIONS, "Step 5 Unrecorded messages and work")
WARN = (EXCEPTIONS, "Warnings to include in the briefing")
LOST = (EXCEPTIONS, "Lost subagent items")
SIZE = (FIX, "Step 5 size cap and long lines")
CARRY = (FIX, "Step 5 carry exit 2")
FAILS = (FIX, "Step 6 checker failures and warnings")
TRANSCRIPT_PART = (FIX, "Step 6 transcript-based checks")
G5 = (GATES, "Step 5 After Handoff, Before Handoff, Reviews and next-step order")
G6 = (GATES, "Step 6 ready conditions and after the report")

RANGE_RE = re.compile(r"^read step: (.+) offset=(\d+) limit=(\d+) \((.+)\)$")
WHOLE_RE = re.compile(r"^read step: (.+) \(whole file\)$")
SESSION = "**Continues:** none\n**Session:** {}"


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def step_lines(stdout):
    return [ln for ln in stdout.split("\n") if ln.startswith("read step:")]


def without_steps(stdout):
    return "".join(ln for ln in stdout.splitlines(True) if not ln.startswith("read step:"))


class Asserts:
    """Assertions shared by the resume and checker cases; `self.install_root` is the folder that holds skills/."""

    install_root = ROOT

    def step_file(self, rel):
        return os.path.join(str(self.install_root), "skills", *rel.split("/"))

    def assertRange(self, line, rel, title):
        match = RANGE_RE.match(line)
        self.assertIsNotNone(match, line)
        path, offset, limit, named = match.group(1), int(match.group(2)), int(match.group(3)), match.group(4)
        self.assertEqual((path, named), (self.step_file(rel), title), line)
        lines = Path(path).read_text(encoding="utf-8").split("\n")
        if lines[-1] == "":
            lines.pop()
        part = lines[offset - 1:offset - 1 + limit]
        self.assertEqual((part[0], len(part)), ("## " + title, limit), line)
        self.assertEqual([], [ln for ln in part[1:] if ln.startswith("## ")], line)
        rest = lines[offset - 1 + limit:]
        self.assertTrue(not rest or rest[0].startswith("## "), f"the range stops short of the next heading: {line}")

    def assertSteps(self, proc, *parts, whole=()):
        """The `read step:` lines of `proc` are exactly one per (file, title) in `parts` and one `(whole file)` line
        per file in `whole`, and they end the output."""
        found = step_lines(proc.stdout)
        self.assertEqual(len(found), len(parts) + len(whole), proc.stdout)
        if found:
            self.assertEqual(proc.stdout.rstrip("\n").split("\n")[-len(found):], found, proc.stdout)
        ranges = [ln for ln in found if not WHOLE_RE.match(ln)]
        for line, (rel, title) in zip(ranges, parts):
            self.assertRange(line, rel, title)
        self.assertEqual([WHOLE_RE.match(ln).group(1) for ln in found if WHOLE_RE.match(ln)],
                         [self.step_file(rel) for rel in whole], proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)


class ResumeCase(Asserts, hs.StateTestCase):
    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})

    def text(self, session=None, **kw):
        text = self.valid_handoff_text(**kw)
        return text.replace("**Continues:** none", SESSION.format(session), 1) if session else text

    def quoted(self, *quotes, session=hs.SID):
        body = "".join(f"- 「{q}」 → decision: unchanged\n" for q in quotes)
        return self.text(session=session) + f"\n## After Handoff\n\n{body}"

    def resume(self, *args, text=None, name="2026-11-01-work-session.tmp", **kw):
        if text is not None:
            self.write_handoff(name, text)
        return self.run_state("--resume", *args, **kw)

    def transcript(self, *extra, name="2026-11-01-work-session.tmp", path=None):
        """The fixture transcript whole, plus `extra` lines, plus a call that names the handoff file: with that the
        baseline /handoff input is confirmed and no baseline note is printed."""
        wrote = json.dumps({"type": "assistant", "timestamp": "2026-11-09T07:00:30.000Z", "sessionId": hs.SID,
                            "message": {"role": "assistant", "content": [{
                                "type": "tool_use", "id": "toolu_hw", "name": "Write",
                                "input": {"file_path": str(path or self.handoffs / name), "content": "x"}}]}})
        hs.put_transcript(self.home, hs.FULL, [*extra, wrote])

    def install(self, name="inst"):
        root = self.tmp / name
        (root / "scripts").mkdir(parents=True)
        for path in SCRIPTS.glob("*.py"):
            shutil.copyfile(path, root / "scripts" / path.name)
        for skill in ("handoff", "resume-handoff"):
            shutil.copytree(ROOT / "skills" / skill / "steps", root / "skills" / skill / "steps")
        return root

    def use(self, root):
        self.install_root, self.script = root, root / "scripts" / "handoff_state.py"

    def lost_item(self):
        item = "\n".join(["  - name: worker-one (a1b2c3d4)", "    does: reviews the diff",
                          "    decision: Use the sample approach", "    result: /home/u/out/review.md",
                          "    done-when: result exists", "    after-return: fold the findings in",
                          "    resume-from: /home/u/work · none · run step 2"])
        return self.valid_handoff_text().replace("- **Live subagents:** none", "- **Live subagents:**\n" + item)

    def second_worktree_in_a_merge(self):
        """A second worktree whose index has unmerged entries: `git write-tree` fails there."""
        other = self.tmp / "wt2"
        self.git("branch", "side")
        self.git("worktree", "add", "-q", "-b", "other", str(other))
        self.write("a.txt", "main side\n")
        self.git("commit", "-q", "-a", "-m", "main")
        self.git("checkout", "-q", "side")
        self.write("a.txt", "side side\n")
        self.git("commit", "-q", "-a", "-m", "side")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-edit", "main", repo=other)
        subprocess.run(["git", *hs.GIT_ID, "-C", str(other), "merge", "side"], capture_output=True, env=self.env())


class ResumeRows(ResumeCase):
    def test_unrecorded_messages_point_at_step_5(self):
        self.transcript(hs.m3_line())
        proc = self.resume(text=self.quoted(hs.M1, hs.M2, hs.A1))
        self.assertIn(f"continue: {hs.UNRECORDED}", proc.stdout)
        self.assertSteps(proc, S5)

    def test_unrecorded_work_points_at_step_5(self):
        lines = [hs.work_line("user", "2026-11-12T13:38:00.000Z", "do the work", origin={"kind": "human"}),
                 hs.work_line("assistant", "2026-11-12T13:39:00.000Z", [{"type": "tool_use", "id": "toolu_h",
                              "name": "Skill", "input": {"skill": "devenv:handoff"}}])]
        lines += hs.work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z")
        folder = self.home / ".claude" / "projects" / "-tmp-demo"
        folder.mkdir(parents=True)
        (folder / f"{hs.WORK_SID}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        text = self.text(session=hs.WORK_SID) + "\n## Before Handoff\n\n- 「do the work」 → unrelated\n"
        proc = self.resume(text=text)
        self.assertIn(f"continue: {hs.WORK_UNRECORDED}", proc.stdout)
        self.assertSteps(proc, S5)

    def test_not_checked_points_at_step_0(self):
        proc = self.resume("--c", text=self.text(session=hs.SID))
        self.assertIn(hs.NOT_CHECKED + "transcript not found", proc.stdout)
        self.assertSteps(proc, S0)

    def test_baseline_not_confirmed_points_at_step_0(self):
        def skill(n, ts):
            return hs.work_line("assistant", ts, [{"type": "tool_use", "id": f"toolu_h{n}", "name": "Skill",
                                                   "input": {"skill": "devenv:handoff"}}])
        lines = [hs.work_line("user", "2026-11-12T13:38:00.000Z", "do the work", origin={"kind": "human"}),
                 skill(1, "2026-11-12T13:39:00.000Z"),
                 hs.work_line("user", "2026-11-12T13:40:00.000Z", "and write it again", origin={"kind": "human"}),
                 skill(2, "2026-11-12T13:41:00.000Z")]
        folder = self.home / ".claude" / "projects" / "-tmp-demo"
        folder.mkdir(parents=True)
        (folder / f"{hs.WORK_SID}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        text = self.text(session=hs.WORK_SID) + ("\n## Before Handoff\n\n- 「do the work」 → unrelated\n"
                                                 "- 「and write it again」 → unrelated\n")
        proc = self.resume("--c", text=text)
        self.assertIn("WARNING: after-handoff work: baseline not confirmed", proc.stdout)
        self.assertSteps(proc, S0)

    def test_ignored_argument_words_point_at_step_1(self):
        proc = self.resume("2026-11-01", "extra", text=self.text())
        self.assertIn("WARNING: ignored argument words: extra", proc.stdout)
        self.assertSteps(proc, S1)

    def test_project_mismatch_points_at_step_1(self):
        other = self.tmp / "other"
        other.mkdir()
        explicit = self.tmp / "2026-11-01-other-session.tmp"
        explicit.write_text(self.text(toplevel=other.as_posix()), encoding="utf-8", newline="\n")
        proc = self.resume(str(explicit), "--c")
        self.assertIn("continue: no (project mismatch)", proc.stdout)
        self.assertIn("WARNING: handoff project differs: ", proc.stdout)
        self.assertSteps(proc, S1)

    def test_newest_handoff_of_another_project_points_at_step_1(self):
        other = self.tmp / "other"
        other.mkdir()
        proc = self.resume(text=self.text(toplevel=other.as_posix()))
        self.assertIn("WARNING: newest handoff belongs to another project: ", proc.stdout)
        self.assertEqual(proc.returncode, 1)
        self.assertSteps(proc, S1)

    def test_newer_skipped_points_at_step_1(self):
        self.write_handoff("2026-11-01-old-session.tmp", self.text(), mtime=1_700_000_000)
        self.write_handoff("2026-11-02-new-session.tmp", self.text().replace(
            "Run the unit tests and read the first failure.", "[next step]"), mtime=1_800_000_000)
        proc = self.resume("--c")
        self.assertIn("continue: no (newer handoff skipped)", proc.stdout)
        self.assertIn("WARNING: newer handoff skipped", proc.stdout)
        self.assertSteps(proc, S1)

    def test_unreadable_skipped_points_at_step_1(self):
        self.write_handoff("2026-11-01-work-session.tmp", self.text())
        bad = self.write_handoff("2026-10-01-bad-session.tmp", "x", mtime=1_600_000_000)
        bad.write_bytes(b"**Toplevel:** /nowhere\n\xff\n")
        os.utime(bad, (1_600_000_000, 1_600_000_000))
        proc = self.resume("--c")
        self.assertIn("WARNING: unreadable handoff skipped: ", proc.stdout)
        self.assertSteps(proc, S1)

    def test_refused_folder_points_at_step_1(self):
        (self.repo / ".git" / "info" / "exclude").write_text("", encoding="utf-8")
        folder = self.repo / ".devenv-handoff" / "sessions"
        folder.mkdir(parents=True)
        (folder / "2026-11-01-work-session.tmp").write_text(self.text(), encoding="utf-8", newline="\n")
        proc = self.resume("--c")
        self.assertIn("continue: no (handoff folder refused: not ignored)", proc.stdout)
        self.assertIn("handoff check: exit 1", proc.stdout)  # the checker refuses a file in that folder
        self.assertSteps(proc, S1, WARN)

    def test_lost_subagent_points_at_its_section(self):
        proc = self.resume(text=self.lost_item())
        self.assertIn("WARNING: lost subagent worker-one (a1b2c3d4) has resume-from", proc.stdout)
        self.assertSteps(proc, LOST)

    def test_checker_exit_1_points_at_the_briefing_warnings(self):
        proc = self.resume(text=self.text(), extra_env={"HANDOFF_CHECKER": str(hs.FIXTURES / "fake_checker.py"),
                                                        "FAKE_CHECKER_MODE": "exit1"})
        self.assertIn("handoff check: exit 1", proc.stdout)
        self.assertSteps(proc, WARN)

    def test_missing_and_crashed_checker_point_at_the_briefing_warnings(self):
        for checker, mode in ((self.tmp / "none.py", "exit0"), (hs.FIXTURES / "fake_checker.py", "exit2")):
            with self.subTest(checker=checker.name, mode=mode):
                proc = self.resume(text=self.text(), extra_env={"HANDOFF_CHECKER": str(checker),
                                                                "FAKE_CHECKER_MODE": mode})
                self.assertIn("WARNING: checker ", proc.stdout)
                self.assertSteps(proc, WARN)

    def test_unavailable_placeholder_check_points_at_the_briefing_warnings(self):
        root = self.install()
        (root / "scripts" / "check_handoff.py").write_text('raise ImportError("broken")\n', encoding="utf-8")
        self.use(root)
        proc = self.resume(text=self.text(), extra_env={"HANDOFF_CHECKER": str(hs.FIXTURES / "fake_checker.py")})
        self.assertIn("WARNING: placeholder check unavailable", proc.stdout)
        self.assertSteps(proc, WARN)

    def test_old_branch_commits_long_line_and_rules_warnings_have_no_section(self):
        head = self.git("rev-parse", "--short", "HEAD")
        for n in range(10):
            self.write("a.txt", f"{n}\n")
            self.git("commit", "-q", "-a", "-m", f"c{n}")
        self.write(".claude/devenv.local.md", "## zzz\n\nnot an override point\n")
        self.write(".claude/handoff-rules.local.md", "## values\n")
        text = self.text(branch="elsewhere", head=head) + "\n## Notes\n\n- " + "word " * 500 + "\n"
        self.write_handoff("2026-11-01-work-session.tmp", text, mtime=1_600_000_000)
        proc = self.resume("--c")
        for needle in ("WARNING: handoff is older than 7 days", "WARNING: branch changed", "commits since the handoff",
                       "WARNING: long line ", "WARNING: rules file section outside override points: zzz",
                       "WARNING: both .claude/devenv.local.md"):
            self.assertIn(needle, proc.stdout)
        self.assertSteps(proc)

    def test_message_before_the_handoff_has_no_section(self):
        self.transcript()
        proc = self.resume("--c", text=self.quoted(hs.M1, hs.M2, hs.A1))
        self.assertIn("user message(s) before the last /handoff are not in the handoff file", proc.stdout)
        self.assertNotIn("after the last /handoff", proc.stdout)
        self.assertNotIn("after-handoff", proc.stdout)
        self.assertSteps(proc)

    def test_run_log_failure_has_no_section(self):
        proc = self.resume(text=self.text(), extra_env={"HANDOFF_LOG": str(self.tmp)})
        self.assertIn("WARNING: run log not written", proc.stderr)
        self.assertSteps(proc)

    def test_write_tree_failure_alone_has_no_line(self):
        self.second_worktree_in_a_merge()
        proc = self.resume("--c", text=self.text())
        self.assertIn("WARNING: git write-tree failed in 1 worktrees", proc.stdout)
        self.assertSteps(proc)

    def test_write_tree_failure_with_unrecorded_work_gives_one_line(self):
        self.second_worktree_in_a_merge()
        self.transcript(hs.m3_line())
        proc = self.resume(text=self.quoted(hs.M1, hs.M2, hs.A1))
        self.assertIn("WARNING: git write-tree failed", proc.stdout)
        self.assertIn(f"continue: {hs.UNRECORDED}", proc.stdout)
        self.assertSteps(proc, S5)

    def test_three_sections_come_in_file_order_and_a_fourth_gives_the_whole_file(self):
        explicit = self.tmp / "2026-11-01-work-session.tmp"
        self.transcript(hs.m3_line(), path=explicit)
        item = self.lost_item().replace("**Continues:** none", SESSION.format(hs.SID), 1)
        item += "\n## After Handoff\n\n" + "".join(f"- 「{q}」 → decision: unchanged\n" for q in (hs.M1, hs.M2, hs.A1))
        explicit.write_text(item, encoding="utf-8", newline="\n")
        proc = self.resume(str(explicit), "extra")
        self.assertSteps(proc, S1, S5, LOST)
        proc = self.resume(str(explicit), "extra",
                           extra_env={"HANDOFF_CHECKER": str(hs.FIXTURES / "fake_checker.py"),
                                      "FAKE_CHECKER_MODE": "exit1"})
        self.assertSteps(proc, whole=(EXCEPTIONS,))


class CarryRows(ResumeCase):
    def test_carry_that_writes_nothing_points_at_its_section(self):
        proc = self.run_state("--carry", str(self.tmp / "no-such-file.tmp"))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertSteps(proc, CARRY)

    def test_carry_that_writes_has_no_line(self):
        path = self.write_handoff("2026-11-01-work-session.tmp", self.text() + (
            "\n## What Did NOT Work (and why)\n\n- none\n\n## Discarded Hypotheses\n\n- none\n"))
        proc = self.run_state("--carry", str(path))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertSteps(proc)

    def test_default_mode_has_no_line_for_its_warnings(self):
        self.second_worktree_in_a_merge()
        proc = self.run_state()
        self.assertIn("WARNING: git write-tree failed", proc.stdout)
        self.assertSteps(proc)


class CheckerRows(Asserts, tc.CheckerCase):
    def check(self, text, sid=None, **extra):
        env = {"CLAUDE_CODE_SESSION_ID": sid} if sid else {}
        env.update(extra)
        return self.run_text(text, args=("--git", "yes"), extra_env=env)

    def session(self, sid):
        return self.base.replace("**Continues:** none", SESSION.format(sid), 1)

    def put(self, sid, lines):
        folder = self.home / ".claude" / "projects" / "-tmp-demo"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{sid}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    def said(self, text, ts):
        return hs.work_line("user", ts, text, origin={"kind": "human"})

    def skill(self, n, ts):
        return hs.work_line("assistant", ts, [{"type": "tool_use", "id": f"toolu_h{n}", "name": "Skill",
                                               "input": {"skill": "devenv:handoff"}}])

    def recorded(self, *quotes):
        return "\n## Before Handoff\n\n" + "".join(f"- 「{q}」 → unrelated\n" for q in quotes)

    def test_size_warning(self):
        proc = self.check(self.base + "\n## Notes\n\n" + tc.pad_lines(25 * 1024))
        self.assertIn("WARNING: handoff file is ", proc.stdout)
        self.assertNotIn("WARNING: handoff line ", proc.stdout)
        self.assertSteps(proc, SIZE)

    def test_long_line_warning(self):
        proc = self.check(self.base + "\n## Notes\n\n- " + "word " * 500 + "\n")
        self.assertIn("WARNING: handoff line ", proc.stdout)
        self.assertSteps(proc, SIZE)

    def test_secret_open_item_decision_and_contract_failures(self):
        cases = {
            "secret": (self.base + "\n## Notes\n\n" + "gh" + "p_" + "Ab3" * 12 + "\n", "secret-like value"),
            "open item": (tc.set_section(self.base, "What Has NOT Been Tried Yet",
                                         "- Try the other retry library before the release is cut"), "lack what/why/how"),
            "decision": (tc.set_section(self.base, "Decisions Made", tc.decisions_table([["Add retry", "", "x"]])),
                         "Decisions table problem"),
            "contract": (self.base.replace("**Toplevel:** /home/u/sample-project\n", ""), "resume-contract problem"),
        }
        for label, (text, needle) in cases.items():
            with self.subTest(case=label):
                proc = self.check(text)
                self.assertIn(needle, proc.stdout)
                self.assertSteps(proc, FAILS)

    def test_after_handoff_failure_points_at_gates_step_5(self):
        self.put(hs.SID, hs.TRANSCRIPT.read_text(encoding="utf-8").splitlines()[:hs.FULL])
        proc = self.check(self.session(hs.SID) + self.recorded(tc.BEFORE_1), sid=hs.SID)
        self.assertIn('not in "After Handoff"', proc.stdout)
        # this transcript names no handoff file, so the baseline note comes too: fix.md first, then gates.md
        self.assertSteps(proc, TRANSCRIPT_PART, G5)

    def test_reviews_failure_points_at_gates_step_5(self):
        sid = hs.WORK_SID
        review = [hs.work_line("assistant", "2026-11-12T13:30:00.000Z", [{"type": "tool_use", "id": "toolu_r",
                  "name": "Agent", "input": {"name": "r", "subagent_type": "demo-tools:code-reviewer",
                                             "description": "d", "prompt": "p"}}]),
                  hs.work_line("user", "2026-11-12T13:31:00.000Z", [{"type": "tool_result", "tool_use_id": "toolu_r",
                               "content": "Launched."}], toolUseResult={"status": "async_launched",
                                                                        "agentId": "a000000000000001"})]
        self.put(sid, [self.said("do the work", "2026-11-12T13:29:00.000Z"), *review,
                       self.skill(1, "2026-11-12T13:39:00.000Z")])
        proc = self.check(self.session(sid) + self.recorded("do the work"), sid=sid)
        self.assertIn('not in "Reviews"', proc.stdout)
        self.assertNotIn('not in "Work After Handoff"', proc.stdout)
        self.assertSteps(proc, G5)

    def test_work_failure_points_at_gates_step_6(self):
        sid = hs.WORK_SID
        self.put(sid, [self.said("do the work", "2026-11-12T13:38:00.000Z"), self.skill(1, "2026-11-12T13:39:00.000Z"),
                       *hs.work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z")])
        proc = self.check(self.session(sid) + self.recorded("do the work"), sid=sid)
        self.assertIn('not in "Work After Handoff"', proc.stdout)
        self.assertSteps(proc, G6)

    def test_before_handoff_failure_alone_has_no_line(self):
        sid = hs.WORK_SID
        self.put(sid, [self.said("do the work", "2026-11-12T13:38:00.000Z"),
                       self.skill(1, "2026-11-12T13:39:00.000Z")])
        proc = self.check(self.session(sid), sid=sid)
        self.assertEqual(proc.stdout.count("[FAIL]"), 1, proc.stdout)
        self.assertIn('not in "Before Handoff"', proc.stdout)
        self.assertNotIn("WARNING", proc.stdout)
        self.assertSteps(proc)

    def test_not_checked_points_at_the_transcript_checks(self):
        proc = self.check(self.session(hs.SID), sid=hs.SID)
        self.assertIn("WARNING: reviews not checked: ", proc.stdout)
        self.assertIn("WARNING: after-handoff messages not checked: ", proc.stdout)
        self.assertSteps(proc, TRANSCRIPT_PART)

    def test_baseline_not_confirmed_points_at_the_transcript_checks(self):
        sid = hs.WORK_SID
        self.put(sid, [self.said("do the work", "2026-11-12T13:38:00.000Z"), self.skill(1, "2026-11-12T13:39:00.000Z"),
                       self.said("and write it again", "2026-11-12T13:40:00.000Z"),
                       self.skill(2, "2026-11-12T13:41:00.000Z")])
        proc = self.check(self.session(sid) + self.recorded("do the work", "and write it again"), sid=sid)
        self.assertIn("WARNING: after-handoff work: baseline not confirmed", proc.stdout)
        self.assertSteps(proc, TRANSCRIPT_PART)

    def test_two_sections_come_in_file_order(self):
        text = tc.set_section(self.base, "Decisions Made", tc.decisions_table([["Add retry", "", "x"]]))
        proc = self.check(text + "\n## Notes\n\n- " + "word " * 500 + "\n")
        self.assertSteps(proc, SIZE, FAILS)

    def test_run_log_failure_has_no_line(self):
        proc = self.check(self.base, HANDOFF_LOG=str(self.tmp))
        self.assertIn("WARNING: run log not written", proc.stderr)
        self.assertSteps(proc)


class EveryPrintedWarningHasARow(unittest.TestCase):
    """A new `WARNING:` or `[FAIL]` text in either script without a row in step_parts.py fails here."""

    def literals(self, script, names):
        tree = ast.parse((SCRIPTS / script).read_text(encoding="utf-8"))
        docs = {id(node.body[0].value) for node in ast.walk(tree)
                if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body
                and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
        found = []

        class Visit(ast.NodeVisitor):
            def visit_JoinedStr(self, node):
                text = ""
                for part in node.values:
                    if isinstance(part, ast.Constant):
                        text += part.value
                    else:
                        self.visit(part.value)
                        text += str(names.get(getattr(part.value, "id", None), "1"))
                found.append(text)

            def visit_Constant(self, node):
                if isinstance(node.value, str) and id(node) not in docs:
                    found.append(node.value)

        Visit().visit(tree)
        return found

    def check(self, script, table):
        parts = load(SCRIPTS / "step_parts.py", "step_parts_rows")
        mod = load(SCRIPTS / script, script[:-3] + "_rows")
        names = {k: v for k, v in vars(mod).items() if isinstance(v, str)}
        names["note"] = load(SCRIPTS / "check_handoff.py", "check_handoff_note").BASELINE_NOTE
        lines = []
        for text in self.literals(script, names):
            if "WARNING: " in text and text[text.index("WARNING: "):].strip() != "WARNING:":
                lines.append(text[text.index("WARNING: "):])  # also one that stands inside a line
            if text.startswith("[FAIL] ") and text.strip() != "[FAIL]":
                lines.append(text)
            if script == "handoff_state.py" and text.startswith("no ("):
                lines.append("continue: " + text)
        self.assertGreater(len(lines), 8, lines)
        rows = getattr(parts, table)
        self.assertEqual([], [ln for ln in lines if parts.section_of(rows, ln) is parts.UNKNOWN])

    def test_resume_table(self):
        self.check("handoff_state.py", "RESUME_ROWS")

    def test_checker_table(self):
        self.check("check_handoff.py", "CHECK_ROWS")

    def test_every_title_of_the_tables_is_a_heading_of_its_file(self):
        parts = load(SCRIPTS / "step_parts.py", "step_parts_titles")
        for _, part in (*parts.RESUME_ROWS, *parts.CHECK_ROWS):
            if part is not None:
                path, title = part
                self.assertIn(f"\n## {title}\n", Path(path).read_text(encoding="utf-8"), title)


class FallBacks(ResumeCase):
    """Whatever cannot be resolved reads the whole step file, and nothing else about the run changes."""

    UNRECORDED_ARGS = ("2026-11-01", "extra")  # one Step 1 warning

    def same_but_steps(self, root, args, expected_whole=(), parts=()):
        self.write_handoff("2026-11-01-work-session.tmp", self.text())
        full = self.run_state("--resume", *args)
        self.use(root)
        proc = self.run_state("--resume", *args)
        self.assertEqual((proc.returncode, without_steps(proc.stdout)), (full.returncode, without_steps(full.stdout)))
        self.assertSteps(proc, *parts, whole=expected_whole)

    def test_unknown_warning(self):
        root = self.install()
        rules = root / "scripts" / "rules_layer.py"
        source = rules.read_text(encoding="utf-8")
        rules.write_text(source.replace('OUTSIDE_WARNING = "WARNING: rules file section outside override points:"',
                                        'OUTSIDE_WARNING = "WARNING: something new:"'), encoding="utf-8")
        self.write(".claude/devenv.local.md", "## zzz\n")
        self.write_handoff("2026-11-01-work-session.tmp", self.text())
        self.use(root)
        proc = self.run_state("--resume")
        self.assertIn("WARNING: something new: zzz", proc.stdout)
        self.assertSteps(proc, whole=(EXCEPTIONS,))

    def test_unknown_checker_warning(self):
        root = self.install()
        checker = root / "scripts" / "check_handoff.py"
        source = checker.read_text(encoding="utf-8")
        checker.write_text(source.replace('LONG_LINE_WARNING = "WARNING: handoff line "',
                                          'LONG_LINE_WARNING = "WARNING: brand new "'), encoding="utf-8")
        path = self.write_handoff("2026-11-01-work-session.tmp",
                                  self.text() + "\n## Notes\n\n- " + "word " * 500 + "\n")
        self.use(root)
        proc = subprocess.run([sys.executable, str(checker), str(path)], capture_output=True, text=True,
                              encoding="utf-8", env=self.env())
        self.assertIn("WARNING: brand new ", proc.stdout)
        self.assertSteps(proc, whole=(FIX,))

    def test_a_heading_inside_a_code_fence_is_not_a_section(self):
        root = self.install()
        target = root / "skills" / EXCEPTIONS
        heading = "## Step 1 Finding the file\n"
        fenced = heading + "\n```\n## not a heading\n```\n"
        target.write_text(target.read_text(encoding="utf-8").replace(heading, fenced), encoding="utf-8")
        self.use(root)
        (line,) = step_lines(self.resume("extra", text=self.text()).stdout)
        match = RANGE_RE.match(line)
        offset, limit = int(match.group(2)), int(match.group(3))
        lines = target.read_text(encoding="utf-8").split("\n")
        self.assertEqual(lines[offset - 1], heading.strip())
        self.assertIn("## not a heading", lines[offset - 1:offset - 1 + limit])
        self.assertTrue(lines[offset - 1 + limit].startswith("## Step 5 "), lines[offset - 1 + limit])

    def test_renamed_heading(self):
        root = self.install()
        target = root / "skills" / EXCEPTIONS
        target.write_text(target.read_text(encoding="utf-8").replace("## Step 1 Finding the file", "## Step 1 Files"),
                          encoding="utf-8")
        self.same_but_steps(root, self.UNRECORDED_ARGS, expected_whole=(EXCEPTIONS,))

    def test_missing_step_file(self):
        root = self.install()
        (root / "skills" / EXCEPTIONS).unlink()
        self.same_but_steps(root, self.UNRECORDED_ARGS, expected_whole=(EXCEPTIONS,))

    def test_missing_module_in_a_resume(self):
        root = self.install()
        (root / "scripts" / "step_parts.py").unlink()
        self.same_but_steps(root, self.UNRECORDED_ARGS, expected_whole=(EXCEPTIONS,))

    def test_missing_module_and_nothing_to_look_at(self):
        root = self.install()
        (root / "scripts" / "step_parts.py").unlink()
        self.same_but_steps(root, ())

    def test_missing_module_in_carry_and_the_checker(self):
        root = self.install()
        (root / "scripts" / "step_parts.py").unlink()
        self.use(root)
        proc = self.run_state("--carry", str(self.tmp / "no-such-file.tmp"))
        self.assertEqual(proc.returncode, 2)
        self.assertSteps(proc, whole=(FIX,))
        checker = str(root / "scripts" / "check_handoff.py")

        def check(text, **env):
            path = self.write_handoff("2026-11-01-work-session.tmp", text)
            return subprocess.run([sys.executable, checker, str(path)], capture_output=True, text=True,
                                  encoding="utf-8", env=self.env(**env))

        clean = check(self.text())
        self.assertEqual(clean.returncode, 0, clean.stdout)
        self.assertSteps(clean)
        long = check(self.text() + "\n## Notes\n\n- " + "word " * 500 + "\n")
        self.assertSteps(long, whole=(FIX,))
        hs.put_transcript(self.home, hs.FULL)
        after = check(self.text(session=hs.SID), CLAUDE_CODE_SESSION_ID=hs.SID)
        self.assertIn('not in "After Handoff"', after.stdout)
        self.assertEqual(after.returncode, 1)
        self.assertSteps(after, whole=(FIX, GATES))


class NothingElseChanges(ResumeCase):
    def test_a_resume_without_warnings_ends_with_the_checker_result(self):
        proc = self.resume(text=self.text(head=self.git("rev-parse", "--short", "HEAD")))
        self.assertNotIn("WARNING", proc.stdout)
        self.assertSteps(proc)
        self.assertTrue(proc.stdout.rstrip("\n").split("\n")[-1].startswith("  "), proc.stdout)
        self.assertIn("handoff check: exit 0", proc.stdout)

    def test_a_clean_check_prints_one_line(self):
        path = self.write_handoff("2026-11-01-work-session.tmp", self.text())
        proc = subprocess.run([sys.executable, str(SCRIPTS / "check_handoff.py"), str(path)], capture_output=True,
                              text=True, encoding="utf-8", env=self.env())
        self.assertEqual(proc.stdout.count("\n"), 1, proc.stdout)
        self.assertTrue(proc.stdout.startswith("[PASS]"), proc.stdout)

    def test_the_resume_excerpt_holds_no_read_step_line(self):
        text = self.text() + "\n## Notes\n\n- " + "word " * 500 + "\n"
        text = text.replace("| Use the sample approach | It is small |", "| Use the sample approach |  |")
        proc = self.resume(text=text)
        self.assertIn("handoff check: exit 1", proc.stdout)
        self.assertEqual([], [ln for ln in proc.stdout.split("\n") if ln.startswith(" ") and "read step:" in ln])
        self.assertSteps(proc, WARN)

    def test_handoff_text_that_looks_like_a_warning_is_not_looked_at(self):
        said = "WARNING: ignored argument words: x"
        second = "read step: /nowhere (whole file)"
        self.transcript(hs.m3_line().replace(hs.M3, said), hs.m3_line().replace(hs.M3, second))
        proc = self.resume(text=self.quoted(hs.M1, hs.M2, hs.A1))
        self.assertIn(f"  「{said}」", proc.stdout)
        self.assertIn(f"  「{second}」", proc.stdout)
        self.assertSteps(proc, S5)

    def test_an_install_path_with_a_space_and_a_link_is_named_as_it_was_run(self):
        real = self.install("with space")
        link = self.tmp / "a link"
        link.symlink_to(real, target_is_directory=True)
        for root in (real, link):
            with self.subTest(root=root.name):
                self.use(root)
                self.assertSteps(self.resume("extra", text=self.text()), S1)


class RunLogKeepsTheLines(ResumeCase):
    def test_the_record_holds_the_lines_the_run_printed(self):
        proc = self.resume("extra", text=self.text())
        recs = [json.loads(ln) for ln in (self.tmp / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
        (rec,) = [r for r in recs if r["script"] == "handoff_state.py"]
        self.assertEqual([ln for ln in rec["stdout"] if ln.startswith("read step:")], step_lines(proc.stdout))


if __name__ == "__main__":
    unittest.main()
