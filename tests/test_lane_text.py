"""Tests for scripts/lane_text.py and the places the three hooks use it (order lanefile): what the main thread gets when
it opens a text a subagent wrote.

The hooks run as subprocesses with HOME and USERPROFILE pointed at a temporary folder and `--root` (state) and
`--out-dir` inside it, so the real ~/.claude is never read or written. The digest's own rules are tested on the module.
The samples follow the shapes of real verdicts and returns, with names and paths changed.
"""
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
FIXTURES = ROOT / "tests" / "fixtures" / "hooks"
SESSION = "00000000-0000-4000-8000-000000000001"
WHOLE, PART = (30, 2500), (100, 6000)  # the promise: lines, characters
NUMBER = 7  # what the harness adds to each line of a Read
POSIX = os.name == "posix"


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_lane_test", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def words(count, width=49):
    """`count` lines of `width` characters and a newline each, every one different."""
    return "".join(f"row {n} ".ljust(width, "x") + "\n" for n in range(1, count + 1))


def got(text):
    """(lines, characters) the main thread gets for a replaced text: the harness numbers every line."""
    lines = text.count("\n") + 1
    return lines, len(text) + 1 + NUMBER * lines


def shell(command, cwd=None):
    env = dict(os.environ, LC_ALL="en_US.UTF-8")
    return subprocess.run(["sh", "-c", command], capture_output=True, env=env, cwd=cwd, timeout=30).stdout


class LaneCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home, self.root, self.proj = self.tmp / "home", self.tmp / "state", self.tmp / "proj"
        for folder in (self.home, self.root, self.proj):
            folder.mkdir()
        self.scripts = SCRIPTS
        self.env = {}

    # --- calls
    def call(self, script, data, *extra):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), **self.env)
        proc = subprocess.run([sys.executable, str(self.scripts / script), *extra, "--root", str(self.root)],
                              input=json.dumps(data).encode("utf-8"), capture_output=True, env=env, cwd=str(self.tmp),
                              timeout=60)
        out = proc.stdout.decode("utf-8")
        return proc.returncode, json.loads(out) if out.strip() else None, proc.stderr.decode("utf-8")

    def base(self, event, tool, given, **extra):
        return dict({"session_id": SESSION, "cwd": str(self.proj), "hook_event_name": event, "tool_name": tool,
                     "tool_input": given}, **extra)

    def read_input(self, path, offset=None, limit=None, **extra):
        """The PostToolUse input of a Read, its answer built as the harness builds it."""
        lines = Path(path).read_bytes().decode("utf-8", "replace").split("\n")
        first = offset or 1
        held = lines[first - 1:first - 1 + limit] if limit else lines[first - 1:]
        given = {"file_path": str(path)}
        given.update({k: v for k, v in (("offset", offset), ("limit", limit)) if v is not None})
        return self.base("PostToolUse", "Read", given, tool_response={"type": "text", "file": {
            "filePath": str(path), "content": "\n".join(held), "numLines": len(held), "startLine": first,
            "totalLines": len(lines)}}, **extra)

    def bash_input(self, command, stdout, response=None, **extra):
        held = {"stdout": stdout, "stderr": "", "interrupted": False, "isImage": False, "noOutputExpected": False}
        return self.base("PostToolUse", "Bash", {"command": command}, tool_response=dict(held, **(response or {})),
                         **extra)

    def cat_input(self, path, **extra):
        return self.bash_input(f"cat {shlex.quote(str(path))}", Path(path).read_text(encoding="utf-8"), **extra)

    def post(self, data):
        """The replaced tool answer of hook_bash.py, or None when it left the answer alone."""
        code, out, err = self.call("hook_bash.py", data, "--out-dir", str(self.tmp / "out"))
        self.assertEqual((0, ""), (code, err))
        return out["hookSpecificOutput"]["updatedToolOutput"] if out and "hookSpecificOutput" in out else None

    def shown(self, data):
        """The text the main thread gets for `data`, or None when it is the text that came."""
        new = self.post(data)
        return None if new is None else new["file"]["content"] if data["tool_name"] == "Read" else new["stdout"]

    def pre(self, tool, given, **extra):
        return self.call("hook_read.py", self.base("PreToolUse", tool, given, **extra))

    def reason(self, path, **given):
        code, out, err = self.pre("Read", dict({"file_path": str(path)}, **given))
        self.assertEqual((0, ""), (code, err))
        return out["hookSpecificOutput"]["permissionDecisionReason"] if out else None

    def prompt(self, text):
        code, out, err = self.call("hook_prompt.py", {"session_id": SESSION, "cwd": str(self.proj), "prompt": text})
        self.assertEqual((0, ""), (code, err))
        return out

    # --- files
    def put(self, path, text):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def lane_writes(self, path, text):
        """A file a subagent wrote: its Write passes hook_read.py, then the file is there."""
        code, out, err = self.pre("Write", {"file_path": str(path), "content": "x"}, agent_id="a1", agent_type="worker")
        self.assertEqual((0, None, ""), (code, out, err))
        return self.put(path, text)

    def lean(self, on):
        load("devenv_state").lean_set(on, str(self.proj), root=self.root)

    def marker(self):
        return self.root / "report-turn" / f"{SESSION}.full.json"

    def days(self):
        folder = self.root / "lane-files"
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    def assert_within(self, text, limit):
        self.assertIsNotNone(text, "the text came as it was")
        lines, chars = got(text)
        self.assertTrue(lines <= limit[0] and chars <= limit[1], (lines, chars))


class PromiseTests(LaneCase):  # (a)
    def three(self, text):
        """The three kinds of lane file, each holding `text`."""
        return (self.lane_writes(self.proj / "notes.md", text), self.put(self.root / "returns" / "s" / "a1-1.md", text),
                self.put(self.proj / "x-verdict.md", text))

    def test_a_whole_open_and_a_part_stay_within_the_limits(self):
        for name, text in (("10,000 characters in 200 lines", words(200)), ("one line", "y" * 20000)):
            for path in self.three(text):
                with self.subTest(name, path=path.name):
                    self.assert_within(self.shown(self.read_input(path)), WHOLE)
                    self.assert_within(self.shown(self.cat_input(path)), WHOLE)
                    self.assert_within(self.shown(self.read_input(path, 1, 200)), PART)

    def test_the_digest_says_what_it_is_and_how_to_open_the_text(self):
        path = self.three(words(200))[0]
        rows = self.shown(self.read_input(path)).split("\n")
        self.assertEqual('[devenv] lane file: 200 lines, 10000 characters. This is a digest, not the whole file: '
                         '"line 17" is line 17 of the file, the number to its left is not.', rows[0])
        self.assertEqual(f"[devenv] one line whole: sed -n '1p' {path} · a part: Read with offset and limit, up to "
                         "100 lines or 6,000 characters", rows[1])
        self.assertTrue(all(re.match(r"line \d+(-\d+)?: |shown \d+ of 200 lines$", row) for row in rows[2:]), rows)

    def test_only_the_text_and_its_line_count_change(self):
        path = self.three(words(200))[0]
        data = self.read_input(path)
        data["tool_response"]["file"]["extra"] = data["tool_response"]["extra"] = "kept"
        new = self.post(data)
        self.assertEqual(new["file"]["content"].count("\n") + 1, new["file"]["numLines"])
        for held in (new["file"], data["tool_response"]["file"]):
            held.pop("content"), held.pop("numLines")
        self.assertEqual(data["tool_response"], new)
        data = self.cat_input(path)
        self.assertEqual(dict(data["tool_response"], stdout=None), dict(self.post(data), stdout=None))

    def test_a_text_within_the_limit_comes_as_it_is(self):
        for text in (words(30), "z" * 2500):  # the limit is the text's own, without the harness's numbers
            path = self.lane_writes(self.proj / "small.md", text)
            self.assertIsNone(self.post(self.read_input(path)))
            self.assertIsNone(self.post(self.cat_input(path)))
        self.assertIsNotNone(self.post(self.read_input(self.lane_writes(self.proj / "small.md", words(31)))))
        self.assertIsNotNone(self.post(self.read_input(self.lane_writes(self.proj / "small.md", "z" * 2501))))

    def test_a_refused_whole_read_names_the_digest(self):
        text = words(401, 60)
        self.assertLess(len(text), 28000)
        for path in self.three(text):
            with self.subTest(path.name):
                reason = self.reason(path)
                self.assertTrue(reason.startswith(f"[devenv] A subagent wrote this file: cat {path} gives its digest "
                                                  "with line numbers. Read denied: "), reason)
                self.assertNotIn("e.g. offset=1", reason)
                self.assertNotIn("limit at most", reason)
                command = re.search(r"cat (\S+) gives", reason).group(1)
                self.assert_within(self.shown(self.bash_input(f"cat {command}", text)), WHOLE)

    @unittest.skipUnless(POSIX, "grep and cut")
    def test_a_refused_read_of_a_larger_text_names_its_outline_and_its_end(self):
        closing = "- C1 · run: `tests` → exit 0 (ran)\n"
        ends = "Key decision and why: one.\nOrder wrong or better way: none.\n"
        for name, text in (
                ("large", "# head\n" + words(500, 70) + "{H, first\n- [H] second\n" + closing + ends),
                ("28,000 characters, over 30,000 bytes", "# 머리\n" + "가나다 라마바 "
                 "사아자 차카타\n" * 1200 + closing + ends)):
            path = self.lane_writes(self.proj / "big return.md", text)
            with self.subTest(name):
                self.assertGreater(path.stat().st_size, 28000)
                self.assertLess(len(text), 40000)
                count = text.count("\n")
                reason = self.reason(path)
                self.assertTrue(reason.startswith(f"[devenv] A subagent wrote this file ({count} lines). Its outline: "
                                                  "grep -nE "), reason)
                self.assertNotIn("cat ", reason)
                self.assertNotIn("e.g. offset=1", reason)
                self.assertIn("any other part: up to 100 lines or 6,000 characters. Read denied: ", reason)
                outline = shell(re.search(r"(grep -nE .* cut -c1-160) ·", reason).group(1)).decode("utf-8")
                self.assertIn(closing.strip(), outline)
                self.assertTrue(outline.startswith("1:# "), outline[:80])
                if name == "large":
                    self.assertIn("{H, first", outline)
                    self.assertIn("- [H] second", outline)
                offset, limit = map(int, re.search(r"its end: Read with offset=(\d+) limit=(\d+)", reason).groups())
                self.assertIsNone(self.reason(path, offset=offset, limit=limit))  # the end passes both hooks as it is
                data = self.read_input(path, offset, limit)
                self.assertIsNone(self.post(data))
                self.assertTrue(data["tool_response"]["file"]["content"].endswith(ends.strip()))
                self.assertGreater(limit, 3)

    @unittest.skipUnless(POSIX, "tail")
    def test_a_refused_read_whose_last_line_is_over_the_limit_still_names_its_end(self):
        path = self.lane_writes(self.proj / "one.md", "a" * 39990 + "the very end")
        command = re.search(r"its end: (tail -c 6000 \S+)", self.reason(path)).group(1)
        self.assertTrue(shell(command).endswith(b"the very end"))

    def test_a_cat_the_harness_cut_is_left_to_the_general_limits(self):
        path = self.lane_writes(self.proj / "notes.md", words(150))
        data = self.cat_input(path)
        data["tool_response"]["persistedOutputPath"] = "/tmp/copy.txt"
        self.assertIsNone(self.post(data))
        data["tool_response"]["stdout"] = words(300)
        self.assertIn("300 lines/", self.post(data)["stdout"])
        self.assertNotIn("lane file", self.post(data)["stdout"])

    def test_the_decision_is_recorded_without_the_path_or_the_text(self):
        load("devenv_state").dev_set(True, root=self.root)
        path = self.lane_writes(self.proj / "notes.md", words(200))
        self.post(self.read_input(path))
        self.post(self.read_input(path, 1, 150))
        self.post(self.cat_input(path))
        lines = (self.root / "events.jsonl").read_text(encoding="utf-8")
        rows = [json.loads(line) for line in lines.splitlines()]
        rows = [{k: r.get(k) for k in ("kind", "lines", "bytes", "replaced", "whole", "read")} for r in rows]
        base = {"kind": "lane_replace", "replaced": 1}
        self.assertEqual([dict(base, lines=200, bytes=10000, whole=1, read=1),
                          dict(base, lines=150, bytes=7499, whole=0, read=1),
                          dict(base, lines=200, bytes=10000, whole=1, read=0)], rows)
        self.assertNotIn("notes", lines)


class NotCutTests(LaneCase):  # (b)
    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", "-C", str(self.proj), *args], check=True, capture_output=True, env=env, timeout=60)

    def assert_whole(self, path, **extra):
        self.assertIsNone(self.post(self.read_input(path, **extra)), path)
        self.assertIsNone(self.post(self.read_input(path, 1, 150, **extra)), path)
        self.assertIsNone(self.post(self.cat_input(path, **extra)), path)

    def test_code_and_data_a_subagent_wrote_come_whole(self):
        for name in ("tool.py", "data.json", "page.html", "notes"):
            self.assert_whole(self.lane_writes(self.proj / name, words(180)))

    def test_a_file_no_subagent_wrote_comes_whole(self):
        self.lane_writes(self.proj / "a" / "notes.md", words(180))
        self.assert_whole(self.put(self.proj / "b" / "notes.md", words(180)))  # the same name in another folder

    def test_a_tracked_text_comes_whole_whatever_git_meets(self):
        self.git("init", "-q")
        plan = self.lane_writes(self.proj / "docs" / "plan [1].md", words(180))
        verdict = self.put(self.proj / "docs" / "api-verdict.md", words(180))
        self.assertIsNotNone(self.post(self.read_input(plan)))  # not tracked yet
        self.assertIsNotNone(self.post(self.read_input(verdict)))
        self.git("add", "docs")
        self.assert_whole(plan)
        self.assert_whole(verdict)
        for name in ("GIT_INDEX_FILE", "GIT_DIR"):
            self.env = {name: str(self.tmp / "elsewhere")}
            self.assertIsNone(self.post(self.read_input(plan)), name)
        link = self.proj / "link.md"
        if POSIX:
            link.symlink_to(plan)
            self.env = {}
            self.assertIsNone(self.post(self.read_input(link)))

    @unittest.skipUnless(POSIX, "a stand-in git script")
    def test_no_git_or_a_slow_one_leaves_the_text_whole(self):
        self.git("init", "-q")
        path = self.lane_writes(self.proj / "notes.md", words(180))
        empty = self.tmp / "empty"
        empty.mkdir()
        self.env = {"PATH": str(empty)}
        self.assertIsNone(self.post(self.read_input(path)))
        slow = self.put(self.tmp / "slow" / "git", "#!/bin/sh\nexec /bin/sleep 20\n")
        slow.chmod(0o755)
        self.env = {"PATH": str(slow.parent)}
        started = time.monotonic()
        self.assertIsNone(self.post(self.read_input(path)))
        self.assertLess(time.monotonic() - started, 10)

    def test_a_text_the_main_thread_follows_comes_whole(self):
        for name in ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "MEMORY.md", "skills/x/SKILL.md", "requirements.txt",
                     "requirements-dev.txt", ".claude/reports/x-verdict.md", ".claude/rules/r.md",
                     ".devenv-handoff/sessions/s.md", ".devenv-handoff/results/x-verdict.md"):
            self.assert_whole(self.lane_writes(self.proj / name, words(180)))

    def test_a_saved_return_is_a_lane_text_under_the_real_state_folder(self):
        lane_text = load("lane_text")
        saved = self.put(self.home / ".claude" / "state" / "returns" / "s" / "a1-1.md", words(180))
        other = self.put(self.home / ".claude" / "state" / "x-verdict.md", words(180))
        env = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(env)))
        os.environ.update(HOME=str(self.home), USERPROFILE=str(self.home))
        self.assertEqual(str(saved), lane_text.lane_file(str(saved), None, None))
        self.assertIsNone(lane_text.lane_file(str(other), None, None))

    def test_another_command_keeps_the_general_limits(self):
        path = self.lane_writes(self.proj / "a.md", words(180, 30))
        text = path.read_text(encoding="utf-8")
        for command in ("cat a.md; git diff", "cat a.md | head -40", "sed -n '1,80p' a.md", "cat -n a.md",
                        "cat a.md b.md", "cat < a.md", "cd . && cat a.md", "head a.md", "cat 'a.md", "cat *.md",
                        "cat a.md\ngit diff"):
            with self.subTest(command):
                self.assertIsNone(self.post(self.bash_input(command, text)))
        for command in ("cat a.md", "cat 'a.md'", f"cat {path}"):
            self.assertIsNotNone(self.post(self.bash_input(command, text)), command)

    def test_an_answer_of_another_shape_is_left_alone(self):
        path = self.lane_writes(self.proj / "a.md", words(180))
        good = self.read_input(path)
        for change in ({"type": "image"}, {"type": "file_unchanged", "file": {"filePath": str(path)}}, {"file": None},
                       {"file": dict(good["tool_response"]["file"], content=None)},
                       {"file": dict(good["tool_response"]["file"], numLines="180")}):
            self.assertIsNone(self.post(dict(good, tool_response=dict(good["tool_response"], **change))), change)
        self.assertIsNone(self.post(dict(good, tool_response="text")))


class DigestCase(unittest.TestCase):
    PATH = "/tmp/x/lane verdict's.md"

    def setUp(self):
        self.lane_text = load("lane_text")
        self.limits = dict(load("rules_layer").LANE_LIMITS)

    def digest(self, text, path=PATH):
        out = self.lane_text.digest(path, text, self.limits)
        lines, chars = got(out)
        self.assertTrue(lines <= WHOLE[0] and chars <= WHOLE[1], (lines, chars))
        return out.split("\n")

    def rows(self, text):
        """{line number text: row text} of the `line <n>: ` rows."""
        found = (re.match(r"line (\d+(?:-\d+)?): (.*)", row) for row in self.digest(text))
        return {m.group(1): m.group(2) for m in found if m}


FILL = "The rest of this finding explains the input and what comes out of it in a long way. " * 6


class VerdictShapeTests(DigestCase):  # (c)
    HEADS = ("{%s, scripts/a.py:3, the gate", "- {%s, scripts/a.py:3, the gate", "{[%s new] the gate",
             "- {[%s same cause] the gate", "- {%s1, place: the gate", "- [%s1] place: the gate",
             "- [%s] scripts/a.py:3 the gate", "%s1 · scripts/a.py:3 · the gate", "%s1 [%s not closed] · the gate",
             "### %s1 [%s new] the gate", "- [%s new] {H, the gate", "**%s1** the gate", "- %s · scripts/a.py:3 · the gate")

    def verdict(self, counts, body, first="Additional instructions received: 0"):
        return f"{first}\nH {counts[0]} · M {counts[1]} · L {counts[2]}\nneeds changes\n\n{body}\n"

    def test_every_head_shape_is_a_finding(self):
        for shape in self.HEADS:
            for i, k in enumerate("HML"):
                head = shape.replace("%s", k)
                counts = [int(j == i) for j in range(3)]
                with self.subTest(head):
                    rows = self.digest(self.verdict(counts, head + " opens wrongly. " + FILL))
                    self.assertEqual(["line 1: Additional instructions received: 0",
                                      "line 2: H %d · M %d · L %d" % tuple(counts), "line 3: needs changes"], rows[2:5])
                    self.assertTrue(rows[5].startswith(f"line 5: {head}"), rows)
                    self.assertNotIn("counted", "\n".join(rows))

    def test_a_closed_finding_is_none(self):
        closed = ("- H1 닫힘: the words are gone (ran)", "- H2: 닫혔다. Decision 2 (read)", "H3 closed. "
                  "The gate holds.", "H4 [H closed] · scripts/a.py:3", "[H5 closed] scripts/a.py",
                  "H6 closed · scripts/a.py:3", "- H7(the second line): 닫힘. It is so (read)",
                  "- H8 · H9 · H10: 닫힘.", "H11 confirmation · scripts/a.py:3 · Closed. With no plan",
                  "H12 (round 1): closed for valid caps. With `rounds: 10`", "- {[H closed] the gate}")
        body = "\n".join(closed) + "\n\nM1 · scripts/b.py:4 · still open. " + FILL
        rows = self.digest(self.verdict((0, 1, 0), body))
        self.assertEqual(1, sum(bool(re.match(r"line \d+(-\d+)?: .*(H\d+|M1)", r)) for r in rows[4:]), rows)
        self.assertNotIn("counted", "\n".join(rows))

    def test_an_open_finding_that_talks_of_closed_things_stays(self):
        body = "\n".join(("H1 · closed names are not checked. " + FILL, "H2 not closed · scripts/a.py. " + FILL,
                          "- [H3] scripts/a.py:3: closed list too short. " + FILL))
        self.assertEqual(["1", "2", "3", "5", "6", "7"], list(self.rows(self.verdict((3, 0, 0), body))))

    def test_only_the_heads_under_the_findings_heading_count(self):
        body = ("## 인용\n- H9: the order's own words\n\n## 지적\n- [H1] place: opens. " + FILL
                + "\n### More\nM1 · also. " + FILL + "\n\n## 물음별 답\n- H1: see above.\n- L4: said before.")
        rows = self.rows(self.verdict((1, 1, 0), body))
        self.assertEqual(["1", "2", "3", "9", "11"], list(rows))
        self.assertNotIn("counted", "\n".join(self.digest(self.verdict((1, 1, 0), body))))

    def test_a_finding_of_several_lines_is_named_by_its_range(self):
        one = ("H1 · parse_pairs takes a piece without an equals sign\nimpact(H1): " + FILL + "\n고침(H1): refuse "
               "it.\nproof: scripts/sample_tool.py:42")
        two = "M1 · slugify drops every letter\nimpact(M1): " + FILL + "\nproof: scripts/sample_tool.py:9"
        end = "Key decision and why: x\nOrder wrong or better way: none"
        rows = self.digest(self.verdict((1, 1, 0), "\n\n".join((one, two, end))))
        self.assertIn("sed -n '5,8p'", rows[1])
        self.assertTrue(rows[5].startswith("line 5-8: H1 · parse_pairs"), rows)
        self.assertIn("… 고침(H1): refuse it.", rows[5])
        self.assertTrue(rows[6].startswith("line 10-12: M1 · slugify"), rows)

    def test_twenty_eight_findings_leave_a_note_of_the_rest(self):
        body = "\n".join(f"- {{H, scripts/a.py:{n}, opens wrongly. {FILL}}} (ran)" for n in range(1, 29))
        rows = self.digest(self.verdict((28, 0, 0), body))
        shown = [row for row in rows if re.match(r"line \d+: - \{H", row)]
        m = re.fullmatch(r"not shown: H (\d+) \(lines (\d+)-32\)", rows[-1])
        self.assertIsNotNone(m, rows[-1])
        self.assertEqual((28, 5 + len(shown)), (len(shown) + int(m.group(1)), int(m.group(2))))
        self.assertGreater(len(shown), 4)

    def test_counts_that_differ_are_said(self):
        text = self.verdict((2, 1, 0), "- {H, scripts/a.py:3, opens wrongly. " + FILL + "}\n- {M, b}")
        self.assertIn("counted H 2, found H 1: read the lines 3-6", self.digest(text))

    def test_a_verdict_without_a_finding_shape_gets_the_other_digest_and_the_counts(self):
        text = self.verdict((1, 0, 1), "The gate opens wrongly at scripts/a.py. " + FILL + "\n\n" + FILL
                            + "\nKey decision and why: one\nOrder wrong or better way: none")
        rows = self.digest(text)
        self.assertEqual("counted H 1, L 1, found H 0, L 0: read the lines 3-9", rows[2])
        self.assertEqual(["line 9: Order wrong or better way: none", "shown 5 of 9 lines"], rows[-2:])

    def test_a_structure_verdict_shows_its_pick_cause_and_options(self):
        ko = load("review_rounds").KO_STRUCTURE
        body = "\n".join([f"{ko['finding']} unit r1 · {FILL}"] * 14 + [
            f"{ko['cause']} one place", f"{ko['option']} 1: join · {ko['cost']} ten lines",
            f"{ko['option']} 2: split · {ko['cost']} more", f"{ko['pick']} {ko['option']} 1", FILL, FILL])
        rows = self.rows(f"{ko['found']}\nH 14 · M 0 · L 0\n{body}\n")
        self.assertLessEqual({"17", "18", "19", "20"}, set(rows))

    def test_texts_that_are_odd(self):
        self.assertEqual("[devenv] lane file: 0 lines, 0 characters.", self.digest("")[0][:42])
        self.digest("\n\n\n")
        self.digest("one line " * 3000)
        self.digest(b"caf\xe9 \xff\xfe\n".decode("utf-8", "replace") * 100)
        self.digest("H 1 · M 0 · L 0\n" * 50)

    @unittest.skipUnless(POSIX, "sed")
    def test_the_command_it_names_prints_the_line_it_shows(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        plain = "- {H, scripts/a.py:3, opens. " + FILL + "} (ran)"
        long = "H1 · opens\nimpact: " + FILL + "\nproof: scripts/a.py:3"
        for name, body in (("plain.md", plain), ("a b'c.md", long + "\n\n\nKey decision and why: x"),
                           ("feed.md", "a\fb\nc\x85d\ne\u2028f\n" + plain)):
            path = Path(folder.name) / name
            text = self.verdict((1, 0, 0), body)
            path.write_bytes(text.encode("utf-8"))
            rows = self.digest(text, str(path))
            command = re.search(r"sed -n '[\d,]+p' .*(?= · a part)", rows[1]).group()
            m = re.search(r"line (\d+)(?:-(\d+))?: (?:- \{H|H1)", "\n".join(rows))
            first, last = int(m.group(1)), int(m.group(2) or m.group(1))
            with self.subTest(name):
                want = "\n".join(text.split("\n")[first - 1:last]) + "\n"
                self.assertEqual(want, shell(command).decode("utf-8"))
                self.assertTrue(want.strip().endswith(("(ran)", "scripts/a.py:3")))
        path.write_bytes(b"caf\xe9\nsecond \xff\n" * 60)
        rows = self.digest(path.read_bytes().decode("utf-8", "replace"), str(path))
        self.assertEqual(b"caf\xe9\n", shell(re.search(r"sed -n '1p' \S+", rows[1]).group()))


class DigestRuleTests(DigestCase):  # (d)
    def body(self, *middle, rows=60):
        fill = [f"- fill {n}: nothing to see here" for n in range(rows)]
        return "\n".join(["# Return", "", "Additional instructions received: 0", "Changed: three files",
                          *fill[:rows // 2], *middle, *fill[rows // 2:], "Key decision and why: kept it small", "",
                          "Order wrong or better way: none", ""])

    def test_m_and_l_give_way_before_h(self):
        def widths(extra):
            finding = "- {%s, scripts/a.py:3, " + FILL + "} (ran)"
            lines = [finding % "H"] * 2 + [finding % "M"] * extra
            rows = self.digest(f"x\nH 2 · M {extra} · L 0\n" + "\n".join(lines) + "\n")
            found = [m for m in (re.match(r"line \d+: (- \{(H|M).*)", row) for row in rows) if m]
            return [max(len(m.group(1)) for m in found if m.group(2) == k) for k in "HM"]
        for extra, h, m in ((3, (300, 400), (200, 250)), (6, (300, 400), (120, 160)), (9, (300, 400), (80, 110)),
                            (12, (200, 250), (80, 110))):
            wide, narrow = widths(extra)
            with self.subTest(extra):
                self.assertTrue(h[0] <= wide <= h[1] and m[0] <= narrow <= m[1], (wide, narrow))

    def test_a_long_finding_keeps_its_fix_and_its_evidence(self):
        text = ("x\nH 1 · M 0 · L 0\n- {H, scripts/a.py:3, " + FILL + "고침: count the bytes. " + FILL
                + "class: gate opens wrongly + origin: scripts/b.py:51} (ran)\n" + "- fill\n" * 40)
        row = self.rows(text)["3"]
        self.assertIn(" … 고침: count the bytes.", row)
        self.assertIn(" … class: gate opens wrongly + origin: scripts/b.py:51", row)
        self.assertLessEqual(len(row), 400)

    def test_a_long_finding_without_the_word_keeps_its_last_sentence(self):
        text = "x\nH 1 · M 0 · L 0\nH1 · " + FILL * 2 + "Count the bytes instead. (read)\n\n## Notes\n"
        text += "- fill\n" * 40
        self.assertIn(" … Count the bytes instead.", self.rows(text)["3"])

    def test_a_closing_row_keeps_its_result(self):
        command = "`uv run --no-project python scripts/test_runner.py --root . --only " + "test_a.py " * 60 + "`"
        for tail in ("→ `files 8/8 failed 0`, exit 0 (ran)", "ran twice. All 9 files passed, exit 0 (ran)",
                     "→ exit 0. " + "One more remark on the load of the machine. " * 9 + "(ran)"):
            with self.subTest(tail[:20]):
                row = self.rows(self.body(f"- C1 · run: {command} {tail}"))["35"]
                self.assertTrue(row.startswith("- C1 · run: `uv run"), row)
                self.assertIn("exit 0", row)
                self.assertLessEqual(len(row), 300)

    def test_a_failed_closing_row_shows_it_and_the_next_line(self):
        long = "`python tests " + "test_a.py " * 60 + "`"
        for result in ("→ failed 2, exit 1. Then a part again → failed 0, exit 0 (ran)", "→ FAIL (ran)"):
            rows = self.rows(self.body(f"- C1 · {long} {result}", "", "  the reason: a lock was left"))
            self.assertRegex(rows["35"], "exit 1|FAIL")
            self.assertEqual("the reason: a lock was left", rows["37"])
        far = f"→ 9 files. {FILL}One of them ended with exit 1. {FILL}Then again {long} → failed 0, exit 0 (ran)"
        row = self.rows(self.body(f"- C1 · {long} {far}"))["35"]
        self.assertIn("exit 1", row)  # a later success alone would hide it
        self.assertIn("failed 0, exit 0 (ran)", row)
        rows = self.rows(self.body(f"- C1 · {long} → exit 0 (ran)", "  no reason"))
        self.assertNotIn("36", rows)

    def test_the_newest_closing_rows_come_before_the_earlier_ones(self):
        block = [f"- C1 · part {n} of a long run with many words in it → failed 0, exit 0 (ran)" for n in range(9)]
        rows = self.rows(self.body(*[line for _ in range(5) for line in (*block, "a word between the runs")]))
        self.assertLessEqual({str(n) for n in range(75, 84)}, set(rows))
        self.assertNotIn("35", rows)

    def test_the_first_and_last_lines_have_their_places(self):
        rows = self.digest(self.body(*[f"## heading {n}" for n in range(50)]))
        numbers = [int(re.match(r"line (\d+)", row).group(1)) for row in rows if row.startswith("line")]
        self.assertEqual([1, 3, 4], numbers[:3])
        self.assertEqual([115, 117], numbers[-2:])
        self.assertEqual("shown 27 of 117 lines", rows[-1])
        self.assertEqual(30, len(rows))
        rows = self.rows(self.body(*["remaining: " + FILL] * 30) + "the line before\n\nthe very last line\n")
        self.assertEqual(("the line before", "the very last line"), (rows["98"], rows["100"]))

    def test_a_line_with_a_deciding_word_is_shown_in_both_languages(self):
        for line in ("user decision: 1 waits", "사용자 결정 1개", "scope change: one more file",
                     "범위 변경: 없음", "remaining: the slow tests",
                     "남은 범위: 시험", "it was not run (unverified)", "확인하지 "
                     "못한 것", "conclusion: take B", "- 결론: B를 고른다",
                     "verdict: pass", "판정: 통과", "FAIL at the third step"):
            with self.subTest(line):
                self.assertEqual(line, self.rows(self.body(line)).get("35"))
        far = "- " + "many words before it " * 30 + "remaining: the slow tests"
        self.assertIn("remaining: the slow tests", self.rows(self.body(far))["35"])

    def test_a_conclusion_comes_before_other_deciding_lines_and_those_before_headings(self):
        rows = self.rows(self.body(*["remaining: " + FILL] * 30, "## a heading " + FILL, "- 결론: B. " + FILL))
        self.assertTrue(rows["66"].startswith("- 결론: B. The rest"), rows)
        self.assertNotIn("65", rows)
        self.assertIn("35", rows)


class PartTests(LaneCase):  # (f)
    def test_a_part_within_the_limit_is_untouched(self):
        for text in (words(100, 59), "z" * 6000, words(300, 40)):
            path = self.lane_writes(self.proj / "a.md", text)
            data = self.read_input(path, 1, 100)
            self.assertLessEqual(len(data["tool_response"]["file"]["content"]), 6000)
            self.assertIsNone(self.post(data))

    def follow(self, path, limit):
        """The file's text put together by the notices, from line 1 on."""
        text, offset, total = "", 1, len(path.read_text(encoding="utf-8").split("\n"))
        for _ in range(200):
            data = self.read_input(path, offset, limit)
            shown = self.shown(data)
            if shown is None:
                held = data["tool_response"]["file"]
                text += held["content"]
                offset += held["numLines"]
                if offset > total:
                    return text
                text += "\n"
                continue
            self.assert_within(shown, PART)
            body, notice = shown.rsplit("\n", 1)
            self.assertTrue(notice.startswith("[devenv] "), notice)
            text += body
            m = re.search(r"next: (sed -n '\d+p' .* \| cut -c )(\d+)-(\d+), then add 5000 to both numbers", notice)
            if m:
                first, last = int(m.group(2)), int(m.group(3))
                while True:
                    piece = shell(f"{m.group(1)}{first}-{last}").decode("utf-8").rstrip("\n")
                    text += piece
                    if len(piece) < 5000:
                        break
                    first, last = first + 5000, last + 5000
                m = re.search(r"offset=(\d+)$", notice)
                if m is None:
                    return text
            else:
                m = re.search(r"next: offset=(\d+)$", notice)
            text += "\n"
            offset = int(m.group(1))
        self.fail("the notices do not end")

    @unittest.skipUnless(POSIX, "sed and cut")
    def test_the_notices_lead_through_the_whole_text(self):
        korean = "가나다라 마바사 " * 12
        texts = {"many lines": words(300), "korean": (korean + "\n\n") * 70, "no last newline": words(150)[:-1],
                 "one long line": "head\n" + "".join(f"{n:05d}" for n in range(4000)) + "\n\nend"}
        if sys.platform == "darwin":  # GNU cut counts bytes for -c
            texts["one long korean line"] = "가나다라" * 2200 + "\nend\n"
        for name, text in texts.items():
            path = self.lane_writes(self.proj / "a b.md", text)
            with self.subTest(name):
                self.assertEqual(text, self.follow(path, 200))

    def test_the_first_line_number_stays(self):
        path = self.lane_writes(self.proj / "a.md", words(300))
        new = self.post(self.read_input(path, 41, 150))
        self.assertEqual((41, 301), (new["file"]["startLine"], new["file"]["totalLines"]))
        self.assertTrue(new["file"]["content"].startswith("row 41 "))
        kept = new["file"]["numLines"] - 1
        self.assertTrue(new["file"]["content"].endswith(f"next: offset={41 + kept}"))
        self.assertGreater(kept, 90)


class FullTurnTests(LaneCase):  # (g)
    def setUp(self):
        super().setUp()
        self.path = self.lane_writes(self.proj / "a.md", words(180))

    def test_the_general_limits_hold_until_the_next_prompt(self):
        for prompt in ("show me the full text of a.md", "print it verbatim", "a.md 전문 보여 줘",
                       "전문을 보여줘", "전문 그대로", "원문 "
                       "그대로 붙여", "통째로 보여 줘"):
            with self.subTest(prompt):
                self.prompt(prompt)
                self.assertTrue(self.marker().is_file())
                self.assertIsNone(self.post(self.read_input(self.path)))
                self.assertIsNone(self.post(self.read_input(self.path, 1, 150)))
                self.assertIsNone(self.post(self.cat_input(self.path)))
                self.prompt("thanks")
                self.assertFalse(self.marker().exists())
                self.assertIsNotNone(self.post(self.read_input(self.path)))

    def test_the_general_limits_still_hold_in_such_a_turn(self):
        self.prompt("the full text, please")
        long = self.lane_writes(self.proj / "long.md", words(300, 30))
        self.assertIn("300 lines/", self.post(self.cat_input(long))["stdout"])
        large = self.lane_writes(self.proj / "large.md", words(500))
        self.assertIn("(limit at most 400), e.g. offset=1 limit=200", self.reason(large))
        self.assertNotIn("subagent wrote", self.reason(large))

    def test_the_marker_ends_after_an_hour(self):
        self.prompt("full text")
        for age, whole in ((3500, True), (3700, False), (-100, False)):
            self.marker().write_text(json.dumps({"at": time.time() - age}), encoding="utf-8")
            self.assertEqual(whole, self.post(self.read_input(self.path)) is None, age)
        self.marker().write_text("{", encoding="utf-8")
        self.assertIsNotNone(self.post(self.read_input(self.path)))

    def test_other_words_write_no_marker(self):
        for prompt in ("자세히 알려 줘", "전문 보여 주지 마",
                       "전문 보여주지 말고 요약해", "전문을 "
                       "보여지 마", "전체 보고", "full report", "full answer",
                       "<pasted_content>\nverbatim\n</pasted_content>"):
            self.prompt(prompt)
            self.assertFalse(self.marker().exists(), prompt)

    def test_a_report_turn_and_a_full_text_turn_have_their_own_markers(self):
        self.assertIn("report turn", self.prompt("full report and the full text of a.md")["hookSpecificOutput"]
                      ["additionalContext"])
        self.assertTrue(self.marker().is_file())
        self.assertTrue((self.marker().parent / f"{SESSION}.json").is_file())
        self.assertIn("full table or report this turn", self.reason(self.path))

    def test_a_notice_leaves_the_marker(self):
        self.prompt("full text")
        self.prompt("<task-notification>\n<status>completed</status>\n</task-notification>")
        self.assertTrue(self.marker().is_file())
        self.prompt("thanks")
        self.prompt("<teammate-message teammate_id=\"x\">\nverbatim\n</teammate-message>")
        self.assertFalse(self.marker().exists())


class ScopeTests(LaneCase):  # (h)
    def test_a_subagent_gets_the_text_and_no_sibling_is_loaded_for_it(self):
        path = self.lane_writes(self.proj / "a.md", words(180))
        self.scripts = self.tmp / "alone"  # hook_bash.py with no module beside it
        self.scripts.mkdir()
        shutil.copy(SCRIPTS / "hook_bash.py", self.scripts)
        for data in (self.read_input(path, agent_id="a1"), self.cat_input(path, agent_id="a1")):
            self.assertEqual((0, None, ""), self.call("hook_bash.py", data, "--out-dir", str(self.tmp / "out")))

    def test_lean_mode_off_leaves_the_text(self):
        path = self.lane_writes(self.proj / "a.md", words(180))
        self.lean(False)
        for data in (self.read_input(path), self.read_input(path, 1, 150), self.cat_input(path)):
            self.assertIsNone(self.post(data))
        self.lean(True)
        self.assertIsNotNone(self.post(self.read_input(path)))

    def test_an_unreadable_lean_state_counts_as_on(self):
        path = self.lane_writes(self.proj / "a.md", words(180))
        (self.root / "lean-mode.json").write_text("{", encoding="utf-8")
        code, out, _ = self.call("hook_bash.py", self.read_input(path), "--out-dir", str(self.tmp / "out"))
        self.assertEqual(0, code)
        self.assertIn("lean state unknown", out["systemMessage"])
        self.assert_within(out["hookSpecificOutput"]["updatedToolOutput"]["file"]["content"], WHOLE)

    def test_the_limits_come_from_the_rule_layers(self):
        self.put(self.home / ".claude" / "devenv.local.md",
                 "## lean-limits\nlane_file_lines: 1\nlane_file_chars: 1200\n"
                 "lane_range_lines: 50\nlane_range_chars: 99999\n")
        path = self.lane_writes(self.proj / "a.md", words(180))
        text = self.shown(self.read_input(path))
        self.assert_within(text, (10, 1200))
        self.assertIn("up to 50 lines or 24,000 characters", text)
        self.assertEqual(50, self.shown(self.read_input(path, 1, 60)).count("\n") + 1)
        rules = load("rules_layer")
        self.assertEqual((rules.LANE_LIMITS, []), rules.lane_limits([None]))
        self.assertEqual([], rules.limits([self.home / ".claude" / "devenv.local.md"])[1])  # known keys


class NoteTests(LaneCase):  # (i)
    def noted(self):
        return [json.loads(line) for name in self.days()
                for line in (self.root / "lane-files" / name).read_text(encoding="ascii").splitlines()]

    def test_a_subagents_write_and_edit_of_a_text_are_noted(self):
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d.txt")
        self.lane_writes(self.proj / "a.md", "x")
        self.lane_writes(self.proj / "가 '\"b.TXT", "x")
        self.assertEqual((0, None, ""), self.pre("Edit", {"file_path": str(self.proj / "a.md"), "old_string": "x",
                                                          "new_string": "y"}, agent_id="a1"))
        self.assertEqual([str(self.proj / "a.md"), str(self.proj / "가 '\"b.TXT"), str(self.proj / "a.md")],
                         self.noted())
        self.assertEqual([today], self.days())
        if POSIX:
            self.assertEqual(0o600, (self.root / "lane-files" / today).stat().st_mode & 0o777)

    def test_what_is_not_noted(self):
        self.lane_writes(self.proj / "a.py", "x")
        self.assertEqual((0, None, ""), self.pre("Write", {"file_path": str(self.proj / "m.md"), "content": "x"}))
        self.assertEqual((0, None, ""), self.pre("Bash", {"command": "echo a.md"}, agent_id="a1"))
        refused = self.root / "state" / "returns" / "s" / "a1-1.md"
        _, out, _ = self.pre("Write", {"file_path": str(refused), "content": "x"}, agent_id="a1")
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        self.assertEqual([], self.days())

    def test_the_text_of_an_earlier_session_is_one_for_two_weeks(self):
        path = self.put(self.proj / "a.md", words(180))
        folder = self.root / "lane-files"
        for days, known in ((0, True), (13, True), (15, False)):
            shutil.rmtree(folder, ignore_errors=True)
            day = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
            self.put(folder / f"{day}.txt", json.dumps(str(self.proj / "b.md")) + "\n" + json.dumps(str(path)) + "\n")
            self.assertEqual(known, self.post(self.read_input(path)) is not None, days)

    def test_the_first_note_of_a_day_removes_old_days_only(self):
        folder = self.root / "lane-files"
        now = datetime.now(timezone.utc)
        old, kept = ((now - timedelta(days=d)).strftime("%Y-%m-%d.txt") for d in (15, 13))
        for name in (old, kept, "notes.txt", "2020-02-31.txt"):
            self.put(folder / name, "x\n")
        self.lane_writes(self.proj / "a.md", "x")
        self.assertEqual(sorted([kept, "notes.txt", "2020-02-31.txt", now.strftime("%Y-%m-%d.txt")]), self.days())
        self.put(folder / old, "x\n")
        self.lane_writes(self.proj / "b.md", "x")  # not the first of the day
        self.assertIn(old, self.days())

    @unittest.skipUnless(POSIX, "symbolic links")
    def test_a_linked_folder_or_day_file_is_not_used(self):
        folder, away = self.root / "lane-files", self.tmp / "away"
        now = datetime.now(timezone.utc)
        old, today = (now - timedelta(days=40)).strftime("%Y-%m-%d.txt"), now.strftime("%Y-%m-%d.txt")
        path = self.proj / "a.md"
        self.put(away / old, "x\n")
        folder.symlink_to(away)
        self.lane_writes(path, words(180))
        self.assertEqual([old], sorted(p.name for p in away.iterdir()))
        self.assertIsNone(self.post(self.read_input(path)))
        folder.unlink()
        target = self.put(self.tmp / "target.txt", json.dumps(str(path)) + "\n")
        self.put(folder / old, "x\n")
        (folder / today).symlink_to(target)
        self.lane_writes(path, words(180))
        self.assertEqual(json.dumps(str(path)) + "\n", target.read_text(encoding="utf-8"))
        self.assertEqual(sorted([old, today]), self.days())
        self.assertIsNone(self.post(self.read_input(path)))

    def test_a_list_that_cannot_be_written_changes_no_answer(self):
        self.put(self.root / "lane-files", "a file where the folder should be")
        self.assertEqual((0, None, ""), self.pre("Write", {"file_path": str(self.proj / "a.md"), "content": "x"},
                                                 agent_id="a1"))
        self.assertIsNone(self.post(self.read_input(self.put(self.proj / "a.md", words(180)))))

    def test_a_tool_call_may_not_write_the_list(self):
        day = self.root / "state" / "lane-files" / "2026-12-24.txt"  # --root stands for ~/.claude in the guards
        for tool, given in (("Write", {"file_path": str(day), "content": "x"}),
                            ("Edit", {"file_path": str(day), "old_string": "x", "new_string": "y"}),
                            ("Bash", {"command": f"echo x >> {day}"}), ("Bash", {"command": f"rm -rf {day.parent}"})):
            for extra in ({}, {"agent_id": "a1"}):
                with self.subTest(tool, **extra):
                    _, out, _ = self.pre(tool, given, **extra)
                    self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
                    if "rm -rf" not in given.get("command", ""):  # the folder itself is judged with those above it
                        self.assertIn("lane-files", out["hookSpecificOutput"]["permissionDecisionReason"])


class BrokenModuleTests(LaneCase):  # (j)
    def copy_scripts(self, name):
        """A copy of the plugin's scripts, with the baseline list the guards read."""
        for part in ("scripts", "baseline"):
            shutil.copytree(ROOT / part, self.tmp / name / part, ignore=shutil.ignore_patterns("__pycache__"))
        self.scripts = self.tmp / name / "scripts"

    def test_a_missing_or_broken_module_changes_no_answer_of_the_hooks(self):
        for name, body in (("missing", None), ("exits", "import sys\nsys.exit(2)\n"), ("empty", ""),
                           ("raises", "raise ValueError('x')\n")):
            self.copy_scripts(name)
            (self.scripts / "lane_text.py").unlink()
            if body is not None:
                (self.scripts / "lane_text.py").write_text(body, encoding="utf-8")
            with self.subTest(name):
                path = self.lane_writes(self.proj / "x-verdict.md", words(180))
                self.assertIsNone(self.post(self.read_input(path)))
                self.assertIsNone(self.post(self.cat_input(path)))
                self.lane_writes(path, words(500, 30))
                self.assertIn("500 lines/", self.post(self.cat_input(path))["stdout"])
                self.assertTrue(self.reason(path).startswith("[devenv] Read denied: "))
                self.assertIn("e.g. offset=1 limit=200", self.reason(path))
                self.assertIsNone(self.prompt("the full text"))
        self.assertEqual([], self.days())

    def test_a_digest_that_fails_leaves_the_general_limits(self):
        self.copy_scripts("copy")
        with open(self.scripts / "lane_text.py", "a", encoding="utf-8") as fh:
            fh.write("\n\ndef digest(*args):\n    raise RuntimeError('x')\n")
        path = self.lane_writes(self.proj / "a.md", words(180))
        self.assertIsNone(self.post(self.read_input(path)))
        self.assertIn("300 lines/", self.post(self.cat_input(self.lane_writes(path, words(300, 30))))["stdout"])


class CostTests(LaneCase):  # (k)
    def test_the_list_of_two_weeks_is_searched_quickly(self):
        lane_text = load("lane_text")
        now = datetime.now(timezone.utc)
        for day in range(10):
            rows = "".join(json.dumps(f"/srv/somebody/work/project/.records/area/unit-{day}-{n}-return.md") + "\n"
                           for n in range(1000))
            self.put(self.root / "lane-files" / (now - timedelta(days=day)).strftime("%Y-%m-%d.txt"), rows)
        path = str(self.put(self.proj / "a.md", "x"))
        spent = []
        for _ in range(20):
            started = time.perf_counter()
            self.assertIsNone(lane_text.lane_file(path, None, self.root))
            spent.append(time.perf_counter() - started)
        self.assertLessEqual(min(spent), 0.040)


if __name__ == "__main__":
    unittest.main()
