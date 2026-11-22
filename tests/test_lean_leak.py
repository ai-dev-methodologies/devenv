"""Tests for the lean leak fix (order leanfix): a full table or report turn, the handoff read plan, and range reads
measured in bytes.

- hook_prompt.py writes the report-turn marker `<state>/report-turn/<session>.json` on a typed prompt that holds a
  report phrase, removes it on the next typed prompt, and leaves it alone on a return notice.
- hook_read.py refuses the main thread's Reads while the marker lives, except the ranges, the long-line file and the
  rules files of the session's read plan `<state>/read-plan/<session>.json`; without a usable plan a handoff-folder
  Read takes the ordinary judgement. A range read of a large file is judged on the bytes it selects.
- check_handoff.py warns on lines over 2000 characters; handoff_state.py --resume prints and writes the read plan.
- The module-joining tests run the writers and the reader as child processes in one temporary home with each script's
  own argument rules, so the state folder they share is devenv_state.default_root() (decision D11).

The synthetic handoffs copy the size and shape of a real one only; their text is filler. No other tests module is
imported.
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
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
FIXTURES = ROOT / "tests" / "fixtures"
SID = "00000000-0000-4000-8000-000000000001"  # read_read.json's session id; also the transcript fixture's
TRANSCRIPT = FIXTURES / "transcript" / "incident.jsonl"
DELEGATE = "delegate the table to a subagent"
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
COMMON = re.compile("[\u0080-\u024f\u0370-\u06ff\u2000-\u2bff\u3000-\u30ff\u31f0-\u31ff\uac00-\ud7a3]")
PLAN_LINE = re.compile(r"^read plan: (\d+)/(\d+) file=(.+?) offset=(\d+) limit=(\d+) \(~(\d+) tokens, (.+)\)$")
PLAN_TOTAL = re.compile(r"^read plan: (\d+) ranges, ~(\d+) tokens$")


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test_leak", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


devenv_state = load("devenv_state")
check_handoff = load("check_handoff")
handoff_state = load("handoff_state")
hook_read = load("hook_read")


def tokens(line):
    """The estimate: a Hangul syllable, kana or common symbol is two tokens, any other non-ASCII character four, two ASCII characters one (rounded up), and each line two more."""
    ascii_n = len(line.encode("ascii", "ignore"))
    common = len(COMMON.findall(line))
    return 2 * common + 4 * (len(line) - ascii_n - common) + -(-ascii_n // 2) + 2


def filler(chars, word="가나다"):
    """Korean filler of exactly `chars` characters, words split by single spaces, no space at either end."""
    text = ((word + " ") * (chars // (len(word) + 1) + 2))[:chars]
    return text[:-1] + "라" if text.endswith(" ") else text


def wrap(text, width=2000):
    """The /handoff wrapping rule (D4) as the tests read it: a `- ` list line or a paragraph line over `width`
    characters, outside the head, the three after/before sections, code blocks and quote lines, is broken at a
    single space (not inside the line's lead, not before a word that would read as a marker) into lines of at most
    `width` characters; each break's space becomes a newline plus two more spaces of indentation."""
    out, section, fence = [], None, False
    marker = re.compile(r"^(?:[-*+]\s|\d+\.\s|[|#>`]|「|[a-z][a-z-]*:)")
    for line in text.split("\n"):
        if line.startswith("```"):
            fence = not fence
        if line.startswith("## "):
            section = line[3:].strip()
        body = line.lstrip(" ")
        indent = line[:len(line) - len(body)]
        list_line = body.startswith("- ")
        paragraph = not indent and body and not re.match(r"^(?:[-*+]\s|\d+\.\s|[|#>`])", body)
        if (fence or section is None or section in ("After Handoff", "Before Handoff", "Work After Handoff")
                or len(line) <= width or body.startswith("- 「") or not (list_line or paragraph)):
            out.append(line)
            continue
        lead = re.match(r"^\s*(?:-\s+(?:\*\*[^*]+:\*\*\s+)?)?\S+", line).end()
        cur = line
        while len(cur) > width:
            start = lead if cur is line else len(indent) + 2
            cuts = [i for i in range(start, width + 1) if cur[i] == " " and cur[i - 1] != " "
                    and i + 1 < len(cur) and cur[i + 1] != " " and not marker.match(cur[i + 1:])]
            if not cuts:
                break
            out.append(cur[:cuts[-1]])
            cur = indent + "  " + cur[cuts[-1] + 1:]
        out.append(cur)
    return "\n".join(out)


def big_handoff(toplevel, goal_chars=4000, notes_line=None):
    """A synthetic Korean handoff of about 49,000 characters in 8 sections, with one Goal line of `goal_chars`
    characters; `notes_line` (when given) is one more line in Notes."""
    para = "\n".join(filler(1500) for _ in range(12))
    tried = "\n".join(f"- 시도 {n} what: {filler(480)} why: {filler(480)} how: {filler(480)}" for n in range(5))
    tried += "\n- 라벨 없는 항목 " + filler(2500)  # an item that fails (no labels), long enough to be wrapped
    notes = para + ("\n" + notes_line if notes_line else "")
    return (f"# Session Handoff: sample\n\n**Project:** sample\n**Toplevel:** {toplevel}\n**Continues:** none\n\n"
            "## Session State\n- **Branch:** main\n- **HEAD:** none\n- **Uncommitted changes:** none\n"
            "- **Unpushed commits:** none\n- **Lockfile changed:** no\n- **Live subagents:** none\n"
            "- **Live runners:** none\n- **Live scheduled:** none\n\n"
            "## Goal (carried)\n- **Origin:** /home/u/.claude/handoffs/2026-11-01-sample-session.tmp · 2026-11-01\n"
            f"- **Goal:** {filler(goal_chars)}\n- **Done-when:** the unit tests pass\n- **Constraints:** none\n"
            "- **Changes:** none\n\n"
            "## Decisions Made\n| What | Why | How |\n|---|---|---|\n| Use the sample approach | It is small | See the doc |\n\n"
            "## Requirement Changes\n- none\n\n"
            f"## Background\n{para}\n\n## Notes\n{notes}\n\n"
            f"## What Has NOT Been Tried Yet\n{tried}\n\n"
            "## Exact Next Step\nRun the unit tests and read the first failure.\n")


def clean_env(home, **extra):
    env = {k: v for k, v in os.environ.items()
           if k not in ("HANDOFF_CHECKER", "HANDOFF_LOG", "CLAUDE_CODE_SESSION_ID", "HANDOFF_CALLER")}
    env.update(HOME=str(home), USERPROFILE=str(home), PYTHONIOENCODING="utf-8", HANDOFF_LOG="off")
    env.update(extra)
    return env


class LeakCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.claude = self.home / ".claude"
        self.claude.mkdir(parents=True)
        self.root = self.tmp / "root"  # hook_read's --root and hook_prompt's --root: one state folder in these tests
        self.root.mkdir()
        self.proj = self.tmp / "proj"
        self.proj.mkdir()

    def run_script(self, name, args, stdin=None, env=None, cwd=None):
        return subprocess.run([sys.executable, str(SCRIPTS / name), *args], input=stdin, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", env=env or clean_env(self.home),
                              cwd=str(cwd or self.tmp), timeout=120)

    # --- hook_prompt ---------------------------------------------------------------------------------------------
    def prompt(self, text, root=None, session=SID, args=None):
        data = json.loads((FIXTURES / "hooks" / "prompt_submit.json").read_text(encoding="utf-8"))
        data.update(cwd=str(self.proj), prompt=text, session_id=session)
        argv = args if args is not None else ["--root", str(root or self.root)]
        proc = self.run_script("hook_prompt.py", argv, json.dumps(data, ensure_ascii=False))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc

    def marker(self, root=None, session=SID):
        return (root or self.root) / "report-turn" / f"{session}.json"

    def put_marker(self, at=None, root=None):
        path = self.marker(root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"at": time.time() if at is None else at}), encoding="utf-8")
        return path

    # --- hook_read -----------------------------------------------------------------------------------------------
    def read_input(self, path, agent=None, **tool_input):
        data = json.loads((FIXTURES / "hooks" / "read_read.json").read_text(encoding="utf-8"))
        data["cwd"] = str(self.proj)
        data["tool_input"] = {"file_path": str(path), **tool_input}
        if agent:
            data["agent_id"] = agent
        return data

    def read_hook(self, data, args=None, env=None, cwd=None):
        """(decision or None, reason or None)."""
        argv = args if args is not None else ["--root", str(self.root)]
        proc = self.run_script("hook_read.py", argv, json.dumps(data, ensure_ascii=False), env=env,
                               cwd=cwd or self.proj)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        if not proc.stdout.strip():
            return None, None
        spec = json.loads(proc.stdout).get("hookSpecificOutput") or {}
        return spec.get("permissionDecision"), spec.get("permissionDecisionReason")

    def denied(self, path, **kw):
        decision, reason = self.read_hook(self.read_input(path, **kw))
        self.assertEqual(decision, "deny", f"{path} {kw}")
        return reason

    def allowed(self, path, **kw):
        decision, reason = self.read_hook(self.read_input(path, **kw))
        self.assertIsNone(decision, reason)

    def lean_on(self, cwd=None, root=None):
        devenv_state.lean_set(True, str(cwd or self.proj), root=root or self.root)

    def text_file(self, name, text, where=None):
        path = (where or self.proj) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def put_plan(self, ranges, rules=(), root=None, files=None):
        """A read plan in the format handoff_state.py writes."""
        names = files if files is not None else sorted({r[0] for r in ranges})
        plan = {"version": 1, "session": SID, "handoff": str(ranges[0][0]) if ranges else None,
                "files": {str(p): {"size": Path(p).stat().st_size, "mtime_ns": Path(p).stat().st_mtime_ns}
                          for p in names},
                "ranges": [{"file": str(p), "offset": o, "limit": n} for p, o, n in ranges],
                "rules": [str(r) for r in rules]}
        path = (root or self.root) / "read-plan" / f"{SID}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(plan), encoding="utf-8")
        return path


# ======================================================================================================================
class ReportPhraseTests(LeakCase):
    """hook_prompt.py writes, removes and keeps the report-turn marker (D1, D8)."""

    def setUp(self):
        super().setUp()
        self.lean_on()

    def test_report_phrases_write_the_marker(self):
        for text in ("전체 표 보여줘", "전체 계획표를 줘", "전체 계획 보고 해줘", "give me the full table",
                     "전체표 줘", "full plan report please", "전체 보고"):
            with self.subTest(text=text):
                self.marker().unlink(missing_ok=True)
                self.prompt(text)
                self.assertTrue(self.marker().is_file(), text)
                at = json.loads(self.marker().read_text(encoding="utf-8"))["at"]
                self.assertLess(abs(time.time() - at), 60)

    def test_near_misses_write_no_marker(self):
        for text in ("전체 시험 돌려", "전체 표준을 따라", "전체 표시 바꿔", "전체 계획 보고서 써", "check the full tablet"):
            with self.subTest(text=text):
                self.prompt(text)
                self.assertFalse(self.marker().exists(), text)

    def test_the_next_typed_prompt_removes_the_marker(self):
        self.prompt("전체 표 보여줘")
        self.assertTrue(self.marker().is_file())
        self.prompt("run the tests")
        self.assertFalse(self.marker().exists())

    def test_a_return_notice_keeps_the_marker(self):
        self.prompt("전체 표 보여줘")
        before = self.marker().read_bytes()
        for notice in ("<task-notification>\n<status>completed</status>\n<result>run the tests</result>\n"
                       "</task-notification>",
                       '<teammate-message teammate_id="x" summary="s">done</teammate-message>',
                       '<agent-message from="pinger">\nping\n</agent-message>',  # measured form of SendMessage to main
                       "<task-notification>\n<status>running</status>"):
            with self.subTest(notice=notice[:30]):
                self.prompt(notice)
                self.assertEqual(self.marker().read_bytes(), before)

    def test_lean_off_writes_no_marker(self):
        devenv_state.lean_set(False, str(self.proj), root=self.root)
        proc = self.prompt("전체 표 보여줘")
        self.assertFalse(self.marker().exists())
        self.assertEqual(proc.stdout.strip(), "")

    def test_an_unusable_session_id_writes_nothing(self):
        for session in ("../escape", "a" * 129, ""):
            with self.subTest(session=session):
                proc = self.prompt("전체 표 보여줘", session=session)
                self.assertEqual(proc.returncode, 0)
        self.assertFalse((self.root / "report-turn").exists() and any((self.root / "report-turn").iterdir()))
        self.assertFalse((self.tmp / "escape.json").exists())

    def test_a_pasted_only_or_blank_prompt_removes_the_marker(self):  # fix pass 1, H1
        for text in ('<pasted_content id="x">\n전체 표 보여줘\n</pasted_content id="x">', "   ", ""):
            with self.subTest(text=text):
                self.prompt("전체 계획 보고 해줘")
                self.assertTrue(self.marker().is_file())
                self.prompt(text)
                self.assertFalse(self.marker().exists(), "a prompt the user sent ends the report turn")

    def test_text_typed_after_a_notice_removes_the_marker(self):  # fix pass 1: only a notice alone keeps it
        self.prompt("전체 계획 보고 해줘")
        self.prompt("<task-notification>\n<status>completed</status>\n</task-notification>\nok, go on")
        self.assertFalse(self.marker().exists())

    def test_a_prompt_while_lean_is_off_removes_the_marker(self):  # fix pass 1, M2
        self.prompt("전체 계획 보고 해줘")
        self.assertTrue(self.marker().is_file())
        devenv_state.lean_set(False, str(self.proj), root=self.root)
        self.prompt("ok")
        self.assertFalse(self.marker().exists())
        self.lean_on()
        other = self.text_file("a.md", "small\n")
        self.assertIsNone(self.read_hook(self.read_input(other))[0])

    def test_a_particle_between_words_and_the_plan_table_phrases(self):  # judge M3 (D8 widened by the main session)
        for text in ("전체 계획을 보고해줘", "전체 계획 표 보여줘", "전체 계획의 표를 줘", "show the full plan table"):
            with self.subTest(text=text):
                self.marker().unlink(missing_ok=True)
                self.prompt(text)
                self.assertTrue(self.marker().is_file(), text)
        for text in ("전체 계획을 보고서로 써", "전체 계획 표준을 따라", "전체를 보고 판단해", "전체 현황 보고해",
                     "전체 계획이 보고 있다"):
            with self.subTest(text=text):
                self.prompt(text)
                self.assertFalse(self.marker().exists(), text)

    def test_a_phrase_inside_pasted_text_does_not_count(self):
        self.prompt('<pasted_content id="p">\n전체 표 보여줘\n</pasted_content>\nrun the tests')
        self.assertFalse(self.marker().exists())

    def test_notes_tell_the_model_to_delegate_the_table(self):
        out = json.loads(self.prompt("전체 표 보여줘").stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("subagent", out)
        self.assertNotIn("line caps do not apply", out)
        question = json.loads(self.prompt("status?").stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("answer has no line cap", question)
        self.assertIn("subagent", question)
        self.assertFalse(self.marker().exists(), "a question is not a report phrase")


# ======================================================================================================================
class ReportTurnReadTests(LeakCase):
    """hook_read.py during a report turn (D2)."""

    def setUp(self):
        super().setUp()
        self.lean_on()
        self.handoffs = self.root / "handoffs"
        self.handoff = self.text_file("2026-11-14-x-session.tmp", "".join(f"line {n}\n" for n in range(1, 101)),
                                      where=self.handoffs)
        self.long = self.text_file(".state/2026-11-14-x-session.tmp.long.txt", "a\nb\nc\n", where=self.handoffs)
        self.rules = self.text_file("devenv.local.md", "## values\n", where=self.home / ".claude")
        self.other = self.text_file("notes.md", "small\n")
        self.put_plan([(self.handoff, 1, 40), (self.handoff, 41, 60), (self.long, 1, 3)], rules=[self.rules],
                      files=[self.handoff, self.long])
        self.put_marker()

    def test_main_read_outside_the_plan_is_refused(self):
        reason = self.denied(self.other)
        self.assertIn(DELEGATE, reason)
        self.assertNotRegex(reason, r"(?i)lean.?off|allow_large")

    def test_plan_ranges_long_file_and_rules_files_pass(self):
        self.allowed(self.handoff, offset=1, limit=40)
        self.allowed(self.handoff, offset=41, limit=60)
        self.allowed(self.handoff, offset=50, limit=5)  # inside one range
        self.allowed(self.long, offset=1, limit=3)
        self.allowed(self.rules)

    def test_a_handoff_read_outside_one_range_is_refused(self):
        self.denied(self.handoff, offset=30, limit=20)  # crosses two ranges
        self.denied(self.handoff)  # the whole file is not one range
        other_handoff = self.text_file("2026-11-01-y-session.tmp", "old\n", where=self.handoffs)
        self.denied(other_handoff)

    def test_without_a_plan_a_handoff_folder_read_takes_the_ordinary_judgement(self):
        (self.root / "read-plan" / f"{SID}.json").unlink()
        self.allowed(self.handoff)
        self.denied(self.other)
        self.denied(self.rules)

    def test_a_stale_plan_lets_handoff_folder_reads_through(self):
        os.utime(self.handoff, ns=(time.time_ns(), time.time_ns() - 5_000_000_000))
        self.allowed(self.handoff)
        self.denied(self.other)

    def test_a_subagent_read_is_not_judged(self):
        decision, _ = self.read_hook(self.read_input(self.other, agent="a1b2c3"))
        self.assertIsNone(decision)

    def test_an_unreadable_marker_takes_the_ordinary_judgement(self):
        marker = self.marker()
        marker.unlink()
        cases = {"folder": lambda: marker.mkdir(),
                 "broken JSON": lambda: marker.write_text("{not json", encoding="utf-8")}
        if hasattr(os, "mkfifo"):
            cases["fifo"] = lambda: os.mkfifo(marker)
        for name, make in cases.items():
            with self.subTest(case=name):
                make()
                self.allowed(self.other)
                if marker.is_dir():
                    marker.rmdir()
                else:
                    marker.unlink()
        if hasattr(os, "mkfifo"):
            (self.root / "report-turn").rmdir()
            os.mkfifo(self.root / "report-turn")  # the folder itself is a FIFO
            self.allowed(self.other)

    def test_a_marker_older_than_60_minutes_is_ignored(self):
        self.put_marker(at=time.time() - 3601)
        self.allowed(self.other)
        self.put_marker(at=time.time() - 3000)
        self.denied(self.other)

    def test_a_plan_cannot_open_a_file_outside_the_handoffs_folder(self):  # fix pass 1, M1
        secret = self.text_file("secret_notes.md", "one\ntwo\n")
        self.put_plan([(secret, 1, 2), (self.handoff, 1, 100)], rules=[self.rules], files=[secret, self.handoff])
        self.denied(secret)
        self.denied(secret, offset=1, limit=2)
        self.allowed(self.handoff, offset=1, limit=100)
        self.allowed(self.rules)

    def test_a_read_without_limit_fits_the_last_range_at_the_end_of_the_file(self):  # judge L6
        self.put_plan([(self.handoff, 1, 40), (self.handoff, 41, 60)], files=[self.handoff])
        self.allowed(self.handoff, offset=41)  # the Read stops at line 100, inside 41-100
        self.denied(self.handoff, offset=1)  # 1-100 crosses two ranges

    def test_a_changed_long_line_file_makes_the_plan_unusable(self):  # judge L6
        self.denied(self.handoff)
        os.utime(self.long, ns=(time.time_ns(), time.time_ns() - 7_000_000_000))
        self.allowed(self.handoff)  # no usable plan: the handoffs folder takes the ordinary judgement
        self.denied(self.other)

    def test_the_refusal_names_the_60_minute_ceiling(self):  # judge M2
        self.assertIn("60 minutes", self.denied(self.other))

    def test_no_marker_no_restriction(self):
        self.marker().unlink()
        self.allowed(self.other)

    def test_a_refusal_is_recorded_as_report_turn(self):
        devenv_state.dev_set(True, root=self.root)
        self.denied(self.other)
        rows = [json.loads(ln) for ln in (self.root / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(rows[-1]["kind"], "read_deny")
        self.assertEqual(rows[-1]["report_turn"], 1)


# ======================================================================================================================
class ByteRangeTests(LeakCase):
    """A range read of a large file is judged on the bytes it selects (task 3)."""

    def setUp(self):
        super().setUp()
        self.lean_on()
        tail = "".join("t" * 999 + "\n" for _ in range(10))
        rows = [filler(1444) + "\n" for _ in range(17)]
        rows.append(filler(26003 - sum(len(r) for r in rows) - 1) + "\n")
        self.assertEqual(sum(len(r) for r in rows), 26003)
        self.korean = self.text_file("ko.md", "".join(rows) + tail + "끝\n" * 30)
        ascii_rows = ["x" * 1443 + "\n" for _ in range(17)]
        ascii_rows.append("y" * (26003 - sum(len(r) for r in ascii_rows) - 1) + "\n")
        self.ascii = self.text_file("en.md", "".join(ascii_rows) + tail + "end\n" * 30)

    def test_eighteen_korean_lines_over_32_kib_are_refused(self):
        reason = self.denied(self.korean, offset=1, limit=18)
        self.assertIn("bytes", reason)
        self.assertRegex(reason, r"selected lines are \d+ bytes")

    def test_the_same_range_of_ascii_passes(self):
        self.allowed(self.ascii, offset=1, limit=18)

    def test_allow_large_is_refused(self):
        self.denied(self.ascii, offset=1, limit=18, allow_large=True)

    def test_a_short_range_near_the_end_passes(self):
        self.allowed(self.korean, offset=29, limit=100)

    def test_a_last_line_without_a_newline_is_measured(self):
        path = self.text_file("tail.md", "x\n" * 499 + filler(14000))
        self.denied(path, offset=499, limit=10)
        self.allowed(path, offset=1, limit=400)

    def test_an_infinite_limit_is_refused(self):  # judge L2: 1e999 parses as inf
        for value in (float("inf"), float("nan")):
            with self.subTest(value=value):
                self.denied(self.ascii, offset=1, limit=value)
                self.denied(self.ascii, offset=value, limit=18)

    def test_one_scan_of_a_large_file(self):
        path = self.text_file("huge.txt", "".join(f"{n:07d}\n" for n in range(300000)))
        opened = []
        real = open

        def counting(*args, **kw):
            opened.append(args[0])
            return real(*args, **kw)
        with mock.patch.object(hook_read, "open", counting, create=True):
            got = hook_read.measure(str(path), 100001, 10)
        self.assertEqual(len(opened), 1)
        self.assertEqual(got[:3], (2400000, 300000, False))
        self.assertEqual(got[3:], (80, 10))


# ======================================================================================================================
class LongLineCheckTests(LeakCase):
    """check_handoff.py: the long-line WARNING (D4) and verdicts that do not move when lines are wrapped (D10)."""

    def check(self, text, name="h.md"):
        path = self.text_file(name, text, where=self.tmp / "files")
        proc = self.run_script("check_handoff.py", [str(path)])
        self.assertIn(proc.returncode, (0, 1), proc.stdout + proc.stderr)
        return proc

    def test_a_line_over_2000_characters_warns_after_the_result_block(self):
        proc = self.check(big_handoff(self.proj.as_posix()))
        lines = proc.stdout.splitlines()
        warns = [ln for ln in lines if ln.startswith("WARNING: handoff line ")]
        goal_line = big_handoff(self.proj.as_posix()).split("\n").index(
            next(ln for ln in big_handoff(self.proj.as_posix()).split("\n") if ln.startswith("- **Goal:**"))) + 1
        self.assertIn(f"WARNING: handoff line {goal_line} is {len('- **Goal:** ') + 4000} characters (over 2000)", warns)
        size = next(n for n, ln in enumerate(lines) if ln.startswith("WARNING: handoff file is "))
        self.assertGreater(lines.index(warns[0]), size)
        self.assertEqual(proc.returncode, 1)  # the unlabelled item fails, not the long line

    def test_excluded_lines_do_not_warn(self):
        long = filler(2500)
        text = (f"# Session Handoff: sample\n**Project:** {long}\n\n## Exact Next Step\nRun it.\n\n"
                f"## Before Handoff\n{long}\n\n## Work After Handoff\n{long}\n\n## Notes\n- 「{long}」\n\n"
                f"## After Handoff\n- 「{long}」 → decision: unchanged\n")
        proc = self.check(text)
        self.assertNotIn("WARNING: handoff line", proc.stdout)

    def test_at_most_five_lines_then_the_rest_is_counted(self):
        body = "\n".join(filler(2100) for _ in range(8))
        proc = self.check(f"# H\n\n## Notes\n{body}\n\n## Exact Next Step\nRun it.\n")
        warns = [ln for ln in proc.stdout.splitlines() if ln.startswith("WARNING: handoff line")]
        self.assertEqual(len(warns), 6, proc.stdout)
        self.assertEqual(warns[-1], "WARNING: handoff line … and 3 more")

    def test_wrapped_file_gets_the_same_verdict(self):
        text = big_handoff(self.proj.as_posix())
        wrapped = wrap(text)
        self.assertNotEqual(text, wrapped)
        self.assertTrue(all(len(ln) <= 2000 for ln in wrapped.split("\n")))
        one, two = self.check(text, "a.md"), self.check(wrapped, "b.md")
        keep = lambda proc: [ln for ln in proc.stdout.splitlines() if not ln.startswith("WARNING: handoff ")]
        self.assertEqual(one.returncode, two.returncode)
        self.assertEqual(keep(one), keep(two))
        self.assertIn("[FAIL]", one.stdout)
        self.assertNotIn("WARNING: handoff line", two.stdout)

    def test_wrapped_goal_values_are_byte_identical_and_the_chain_judges_the_same(self):
        prev = self.text_file("prev.md", big_handoff(self.proj.as_posix()), where=self.tmp / "files")
        text = big_handoff(self.proj.as_posix()).replace("**Continues:** none", f"**Continues:** {prev}")
        flat, wrapped = text.split("\n"), wrap(text).split("\n")
        self.assertEqual(check_handoff.goal_fields(flat), check_handoff.goal_fields(wrapped))
        self.assertEqual(check_handoff.goal_parts(flat), check_handoff.goal_parts(wrapped))
        self.assertEqual(check_handoff.goal_parts(wrapped), ([], []))
        changed = wrap(text.replace("- **Goal:** 가나다", "- **Goal:** 다나가", 1)).split("\n")
        self.assertEqual(len(check_handoff.goal_parts(changed)[1]), 1, "a changed wrapped goal still drifts")


# ======================================================================================================================
class ReadPlanTests(LeakCase):
    """handoff_state.py --resume: the read plan (D5, D9) and the plan file."""

    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        for args in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "init"]):
            subprocess.run(["git", *GIT_ID, "-C", str(self.repo), *args], check=True, capture_output=True,
                           env=clean_env(self.home))
        self.handoffs = self.claude / "handoffs"
        self.handoffs.mkdir()

    def resume(self, text=None, session=None, name="2026-11-14-big-session.tmp", extra=()):
        if text is not None:
            path = self.handoffs / name
            path.write_bytes(text.encode("utf-8"))
        env = clean_env(self.home, **({"CLAUDE_CODE_SESSION_ID": session} if session else {}))
        proc = self.run_script("handoff_state.py", [str(self.repo), "--resume", *extra], env=env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc

    def plan(self, proc):
        ranges = [PLAN_LINE.match(ln) for ln in proc.stdout.splitlines()]
        ranges = [(m.group(3), int(m.group(4)), int(m.group(5)), int(m.group(6)), m.group(7)) for m in ranges if m]
        totals = [ln for ln in proc.stdout.splitlines() if PLAN_TOTAL.match(ln)]
        self.assertEqual(len(totals), 1, proc.stdout)
        self.assertEqual(int(PLAN_TOTAL.match(totals[0]).group(1)), len(ranges))
        return ranges

    def read_back(self, ranges):
        """The text a reader gets by reading every range once, in order."""
        out = []
        for name, offset, limit, _, _ in ranges:
            lines = Path(name).read_bytes().decode("utf-8").split("\n")
            out.append((name, lines[offset - 1:offset - 1 + limit]))
        return out

    def assert_cover(self, path, ranges):
        n = len(path.read_bytes().decode("utf-8").rstrip("\n").split("\n"))
        own = sorted((o, o + l - 1) for f, o, l, _, _ in ranges if Path(f) == path)
        self.assertEqual(own[0][0], 1)
        self.assertEqual(own[-1][1], n)
        for (a1, b1), (a2, b2) in zip(own, own[1:]):
            self.assertEqual(a2, b1 + 1, f"gap or overlap between {b1} and {a2}")
        for f, o, l, t, _ in ranges:
            lines = Path(f).read_bytes().decode("utf-8").split("\n")[o - 1:o - 1 + l]
            self.assertEqual(t, sum(tokens(ln) for ln in lines))
            self.assertLessEqual(t, 20000)

    def test_a_49k_handoff_is_planned_in_ranges(self):
        text = big_handoff(self.repo.as_posix())
        self.assertGreater(len(text), 48000)
        proc = self.resume(text)
        ranges = self.plan(proc)
        path = self.handoffs / "2026-11-14-big-session.tmp"
        self.assertGreaterEqual(len(ranges), 3)
        self.assert_cover(path, ranges)
        goal = text.split("\n").index(next(ln for ln in text.split("\n") if ln.startswith("- **Goal:**"))) + 1
        self.assertIn(f"WARNING: long line {goal}", proc.stdout)
        self.assertTrue(any(o == goal and l == 1 and label == "long line" for _, o, l, _, label in ranges), ranges)
        lines = proc.stdout.splitlines()
        first = next(n for n, ln in enumerate(lines) if ln.startswith("read plan:"))
        self.assertTrue(lines[first - 1].startswith("handoff: "), proc.stdout)
        self.assertLess(first, next(n for n, ln in enumerate(lines) if ln.startswith("handoff age:")))
        check = proc.stdout.split("handoff check:", 1)[1]
        self.assertNotIn("WARNING: handoff line", check)

    def test_the_wrapped_handoff_has_no_long_line(self):
        proc = self.resume(wrap(big_handoff(self.repo.as_posix())))
        ranges = self.plan(proc)
        self.assert_cover(self.handoffs / "2026-11-14-big-session.tmp", ranges)
        self.assertNotIn("WARNING: long line", proc.stdout)

    def test_the_same_input_gives_the_same_plan(self):
        text = big_handoff(self.repo.as_posix())
        one = self.plan(self.resume(text))
        two = self.plan(self.resume())
        self.assertEqual(one, two)

    def test_a_path_outside_the_handoffs_folder_prints_a_plan_but_stores_none(self):  # fix pass 1, M1
        outside = self.text_file("secret_notes.md", big_handoff(self.repo.as_posix()), where=self.repo)
        proc = self.resume(session=SID, extra=(str(outside),))
        ranges = self.plan(proc)
        self.assertTrue(ranges and all(Path(f) == outside for f, _, _, _, _ in ranges), proc.stdout)
        self.assertFalse((self.claude / "state" / "read-plan" / f"{SID}.json").exists())

    def test_a_resume_that_stores_no_plan_drops_the_old_one(self):  # judge L5
        old = self.claude / "state" / "read-plan" / f"{SID}.json"
        old.parent.mkdir(parents=True)
        old.write_text('{"version": 1, "files": {}, "ranges": [], "rules": []}', encoding="utf-8")
        outside = self.text_file("notes.md", big_handoff(self.repo.as_posix()), where=self.repo)
        self.resume(session=SID, extra=(str(outside),))
        self.assertFalse(old.exists())

    def test_the_plan_file_is_written_for_a_uuid_session_only(self):
        text = big_handoff(self.repo.as_posix())
        plan_file = self.claude / "state" / "read-plan" / f"{SID}.json"
        proc = self.resume(text, session="not-a-uuid")
        self.assertFalse((self.claude / "state" / "read-plan").exists())
        self.assertNotIn("read-plan", proc.stdout)
        proc = self.resume(session=SID)
        data = json.loads(plan_file.read_text(encoding="utf-8"))
        path = self.handoffs / "2026-11-14-big-session.tmp"
        self.assertEqual([(r["file"], r["offset"], r["limit"]) for r in data["ranges"]],
                         [(f, o, l) for f, o, l, _, _ in self.plan(proc)])
        self.assertEqual(data["files"][str(path)], {"size": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns})
        self.assertEqual(data["session"], SID)
        self.assertEqual(data["rules"], [])  # `user rules file: none` and `rules file: none` in this home

    def test_a_line_over_25000_tokens_goes_to_the_long_line_file(self):
        huge = filler(30000).replace(" ", "가")
        text = big_handoff(self.repo.as_posix(), notes_line=huge)
        proc = self.resume(text)
        path = self.handoffs / "2026-11-14-big-session.tmp"
        self.assertEqual(path.read_bytes(), text.encode("utf-8"), "the handoff itself is never changed")
        long_file = self.handoffs / ".state" / "2026-11-14-big-session.tmp.long.txt"
        self.assertTrue(long_file.is_file())
        pieces = long_file.read_bytes().decode("utf-8").split("\n")
        self.assertEqual("".join(pieces).encode("utf-8"), huge.encode("utf-8"))
        self.assertTrue(all(tokens(p) <= 20000 for p in pieces))
        ranges = self.plan(proc)
        self.assertTrue(all(t <= 20000 for _, _, _, t, _ in ranges))
        # reading every range once gives back the whole file
        n_huge = text.split("\n").index(huge) + 1
        rebuilt, joined = [], None
        for name, lines in self.read_back(ranges):
            if Path(name) == long_file:  # the pieces of one long line, joined back without their newlines
                joined = (joined or "") + "".join(lines)
                continue
            if joined is not None:
                rebuilt.append(joined)
                joined = None
            rebuilt.extend(lines)
        if joined is not None:
            rebuilt.append(joined)
        self.assertEqual("\n".join(rebuilt), text.rstrip("\n"))
        self.assertTrue(any(f"long line {n_huge}" in label for _, _, _, _, label in ranges))
        self.assertTrue(all(f"file={long_file}" in ln or f"file={path}" in ln
                            for ln in proc.stdout.splitlines() if PLAN_LINE.match(ln)))

    def test_branch_head_and_live_subagents_read_the_same_when_wrapped(self):
        note = filler(2600)
        text = big_handoff(self.repo.as_posix()).replace(
            "- **HEAD:** none", f"- **HEAD:** abc1234 {note}").replace(
            "- **Branch:** main", f"- **Branch:** main {note}").replace(
            "- **Live subagents:** none",
            f"- **Live subagents:**\n  - name: lane {note} (a1b2c3)\n    does: d\n    decision: x\n"
            "    result: /tmp/r.md\n    done-when: d\n    after-return: a")
        a = self.text_file("a.md", text, where=self.tmp / "files")
        b = self.text_file("b.md", wrap(text), where=self.tmp / "files")
        self.assertNotEqual(a.read_bytes(), b.read_bytes())
        for label in ("Branch", "HEAD"):
            self.assertEqual(handoff_state.recorded_field(a, label), handoff_state.recorded_field(b, label))
            self.assertTrue(handoff_state.recorded_field(b, label).endswith(note[-20:]))
        live = []
        for path in (a, b):
            body = check_handoff.section_body(path.read_text(encoding="utf-8").split("\n"), "Session State")
            live.append(check_handoff.live_items(check_handoff.session_fields(body)["Live subagents"][1]))
        self.assertEqual(live[0], live[1])
        self.assertTrue(live[0][0]["name"].endswith("(a1b2c3)"))

    def test_a_long_quote_in_after_handoff_does_not_make_continue_unrecorded(self):
        long = filler(2400)
        folder = self.claude / "projects" / "-tmp-demo"
        folder.mkdir(parents=True)
        extra = json.dumps({"type": "user", "timestamp": "2026-11-09T07:00:00.000Z", "cwd": "/tmp/demo",
                            "sessionId": SID, "origin": {"kind": "human"}, "message": {"role": "user", "content": long}},
                           ensure_ascii=False)
        (folder / f"{SID}.jsonl").write_text(TRANSCRIPT.read_text(encoding="utf-8").rstrip("\n") + "\n" + extra + "\n",
                                             encoding="utf-8")
        quotes = ("Move part C to the second round and ship A and B first.",
                  "검토자에게는 A와 B 문서만 이슈 목록 없이 먼저 보낸다.", "A and B now, C later", long)
        text = big_handoff(self.repo.as_posix()).replace("**Continues:** none", f"**Continues:** none\n**Session:** {SID}")
        text += "\n## After Handoff\n\n" + "".join(f"- 「{q}」 → decision: unchanged\n" for q in quotes)
        proc = self.resume(text)
        (cont,) = [ln for ln in proc.stdout.splitlines() if ln.startswith("continue:")]
        self.assertNotIn("unrecorded messages", cont, proc.stdout)
        self.assertNotIn("after the last /handoff are not in the handoff file", proc.stdout)


# ======================================================================================================================
class StateFolderJoinTests(LeakCase):
    """The writers and the reader share one state folder (D11): child processes in one temporary home."""

    def setUp(self):
        super().setUp()
        self.state = self.claude / "state"  # devenv_state.default_root() under this HOME

    def test_the_marker_hook_prompt_writes_is_the_one_hook_read_reads(self):
        devenv_state.lean_set(True, str(self.proj), root=self.state)
        other = self.text_file("notes.md", "small\n")
        env = clean_env(self.home)
        decision, _ = self.read_hook(self.read_input(other), args=[], env=env)
        self.assertIsNone(decision)
        self.prompt("전체 계획 보고 해줘", args=[])  # no --root: the default state folder
        self.assertTrue(self.marker(root=self.state).is_file())
        decision, reason = self.read_hook(self.read_input(other), args=[], env=env)
        self.assertEqual(decision, "deny")
        self.assertIn(DELEGATE, reason)
        self.prompt("ok, go on", args=[])
        self.assertIsNone(self.read_hook(self.read_input(other), args=[], env=env)[0])

    def test_the_plan_handoff_state_writes_is_the_one_hook_read_reads(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        for args in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "init"]):
            subprocess.run(["git", *GIT_ID, "-C", str(repo), *args], check=True, capture_output=True,
                           env=clean_env(self.home))
        devenv_state.lean_set(True, str(repo), root=self.state)
        handoff = self.claude / "handoffs" / "2026-11-14-big-session.tmp"
        handoff.parent.mkdir(parents=True)
        handoff.write_bytes(big_handoff(repo.as_posix()).encode("utf-8"))
        rules = self.text_file("devenv.local.md", "## values\nsize: 24\n", where=self.claude)
        proc = self.run_script("handoff_state.py", [str(repo), "--resume", "전체 계획 보고"],
                               env=clean_env(self.home, CLAUDE_CODE_SESSION_ID=SID))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue((self.state / "read-plan" / f"{SID}.json").is_file())
        data = json.loads((FIXTURES / "hooks" / "prompt_submit.json").read_text(encoding="utf-8"))
        data.update(cwd=str(repo), prompt="/devenv:resume-handoff 전체 계획 보고", session_id=SID)
        self.assertEqual(self.run_script("hook_prompt.py", [], json.dumps(data, ensure_ascii=False)).returncode, 0)
        self.assertTrue(self.marker(root=self.state).is_file())
        env = clean_env(self.home)
        ranges = [PLAN_LINE.match(ln) for ln in proc.stdout.splitlines()]
        ranges = [(m.group(3), int(m.group(4)), int(m.group(5))) for m in ranges if m]
        self.assertGreaterEqual(len(ranges), 3)

        def judge(path, **kw):
            payload = self.read_input(path, **kw)
            payload["cwd"] = str(repo)
            return self.read_hook(payload, args=[], env=env, cwd=repo)[0]
        for name, offset, limit in ranges:
            self.assertIsNone(judge(name, offset=offset, limit=limit), (name, offset, limit))
        self.assertIsNone(judge(rules))
        self.assertEqual(judge(handoff), "deny")
        self.assertEqual(judge(self.text_file("x.md", "x\n", where=repo)), "deny")


if __name__ == "__main__":
    unittest.main()
