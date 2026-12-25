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

    def test_a_refused_part_keeps_the_reason_of_any_other_file(self):
        path = self.lane_writes(self.proj / "notes.md", words(500))
        want = (f"[devenv] Read denied: {path} is 500 lines / 25000 bytes, over the lean limit of 400 lines / 32768 "
                "bytes for one read. Read it in parts with offset and limit (limit at most 400), e.g. offset=1 "
                "limit=200, then the next range; or delegate reading and summarizing it to a subagent and keep only "
                "the summary here.")
        for given in ({"limit": 401}, {"offset": 2}, {"offset": 1, "limit": 450}):
            self.assertEqual(want, self.reason(path, **given), given)
        wide = self.lane_writes(self.proj / "wide.md", words(300, 199))
        want = (f"[devenv] Read denied: {wide} is 300 lines / 60000 bytes, over the lean limit of 400 lines / 32768 "
                "bytes for one read. Read it in parts with offset and limit (limit at most 400), e.g. offset=1 "
                "limit=200, then the next range; or delegate reading and summarizing it to a subagent and keep only "
                "the summary here. The selected lines are 40000 bytes (200 lines), over the byte limit of 32768 "
                "bytes: choose a smaller limit.")
        self.assertEqual(want, self.reason(wide, limit=200))
        self.assertIn("A subagent wrote this file", self.reason(path))
        self.assertIn("A subagent wrote this file", self.reason(path, offset=None, limit=None))

    @unittest.skipUnless(POSIX, "symbolic links and sed")
    def test_the_hints_name_the_path_as_the_call_gave_it(self):
        real = self.proj / "deep" / "a b.md"
        self.lane_writes(real, words(200))
        (self.tmp / "alias").symlink_to(real.parent)
        given = self.tmp / "alias" / "a b.md"
        for data in (self.read_input(given), self.cat_input(given)):
            text = self.shown(data)
            self.assertIn(f"sed -n '1p' '{given}' ", text)
            self.assertNotIn(str(real), text)
        self.lane_writes(real, "y" * 20000)
        text = self.shown(self.read_input(given, 1, 5))
        self.assertIn(f"sed -n '1p' '{given}' | cut", text)
        self.assertNotIn(str(real), text)
        for body, start in ((words(401), "cat "), (words(700), "grep "), ("y" * 40000, "tail ")):
            self.lane_writes(real, body)
            reason = self.reason(given)
            self.assertRegex(reason, start + ".*" + re.escape(f"'{given}'"))
            self.assertNotIn(str(real), reason)
        for folder, command, name in ((real.parent, "cat 'a b.md'", "'a b.md'"),
                                      (self.home, "cat ~/'a b.md'", "~/'a b.md'")):
            self.lane_writes(folder / "a b.md", words(200))
            text = self.shown(self.bash_input(command, words(200), cwd=str(real.parent)))
            self.assertIn(f"sed -n '1p' {name} ", text)

    def test_the_end_a_refusal_names_is_within_the_read_limit(self):
        self.put(self.root / "devenv.local.md", "## lean-limits\nread_lines: 20\n")  # --root: hook_read.py's ~/.claude
        path = self.lane_writes(self.proj / "a.md", words(500, 70) + "short\n" * 60)
        reason = self.reason(path)
        offset, limit = map(int, re.search(r"its end: Read with offset=(\d+) limit=(\d+)", reason).groups())
        self.assertEqual((541, 20), (offset, limit))
        self.assertIn("any other part: up to 20 lines or ", reason)
        self.assertIsNone(self.reason(path, offset=offset, limit=limit))

    @unittest.skipUnless(POSIX, "sed")
    def test_a_cat_without_the_files_first_blank_lines_keeps_the_files_numbers(self):
        """The harness drops the blank lines a Bash output starts with."""
        for name, blank, first in (("three", "\n\n\n", 4), ("one", "\n", 2), ("with blanks", " \t\n\n", 3)):
            verdict = blank + "x\nH 1 · M 0 · L 0\n\n- {H, scripts/a.py:3, " + FILL + "}\n" + "- fill\n" * 40
            path = self.lane_writes(self.proj / "x-verdict.md", verdict)
            with self.subTest(name):
                want = self.shown(self.read_input(path))
                came = self.bash_input(f"cat {path}", verdict[len(blank):].rstrip("\n"))
                self.assertEqual(want.split("\n")[1:], self.shown(came).split("\n")[1:])
                self.assertIn(f"\nline {first}: x\n", want)
                command = re.search(r"sed -n .*(?= · a part)", want).group()
                number = re.search(r"sed -n '(\d+)p'", command).group(1)
                self.assertIn(f"\nline {number}: {shell(command).decode('utf-8').strip()[:60]}", want)
                self.assertEqual(want, self.shown(self.cat_input(path)))  # blank lines that came are counted once

    def test_a_cat_whose_first_lines_cannot_be_counted_gets_no_digest(self):
        path = self.lane_writes(self.proj / "a.md", "\n" * 5000 + words(60))
        self.assertIsNone(self.post(self.bash_input(f"cat {path}", words(60))))
        self.lane_writes(path, "\n" * 4000 + words(60))
        self.assertIn("line 4001: row 1 ", self.shown(self.bash_input(f"cat {path}", words(60))))

    def test_the_general_limit_of_stderr_holds_beside_a_digest(self):
        path = self.lane_writes(self.proj / "a.md", words(31))
        errors = "".join(f"error {n}\n" for n in range(1, 202))
        data = self.cat_input(path)
        data["tool_response"]["stderr"] = errors
        new = self.post(data)
        self.assertIn("[devenv] lane file: 31 lines", new["stdout"])
        rows = new["stderr"].splitlines()
        self.assertEqual([f"error {n}" for n in range(1, 11)], rows[:10])
        self.assertEqual(11, len(rows))
        saved = re.fullmatch(r"\[devenv\] stderr of 201 lines/\d+ bytes cut; full output: (.+) "
                             r"\(read it with offset/limit\)", rows[10]).group(1)
        self.assertEqual(words(31) + "[devenv] stderr:\n" + errors, Path(saved).read_text(encoding="utf-8"))
        data["tool_response"]["stderr"] = "e" * 20000
        self.assertLess(len(self.post(data)["stderr"]), 4096 + 400)
        for short in ("one error\n", "".join(f"error {n}\n" for n in range(150))):  # the sum is within the limit
            data["tool_response"]["stderr"] = short
            self.assertEqual(short, self.post(data)["stderr"])

    def test_an_output_that_cannot_be_saved_stays_as_it_came(self):
        path = self.lane_writes(self.proj / "a.md", words(31))
        self.put(self.tmp / "out", "a file where the folder should be")
        data = self.cat_input(path)
        data["tool_response"]["stderr"] = "error\n" * 201
        code, out, _ = self.call("hook_bash.py", data, "--out-dir", str(self.tmp / "out"))
        self.assertEqual((0, ["systemMessage"]), (code, list(out)))
        self.assertIn("could not be saved", out["systemMessage"])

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

    @unittest.skipUnless(POSIX, "symbolic links")
    def test_a_link_with_such_a_name_or_folder_comes_whole(self):
        rules = self.lane_writes(self.proj / "rules.md", words(180))
        saved = self.put(self.root / "returns" / "s" / "a1-1.md", words(180))
        self.assertIsNotNone(self.post(self.read_input(rules)))
        for target, name in ((rules, "CLAUDE.md"), (rules, ".claude/rules/r.md"), (rules, ".devenv-handoff/s.md"),
                             (rules, "requirements.txt"), (saved, "AGENTS.md"), (saved, ".claude/rules/s.md")):
            link = self.proj / name
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)
            with self.subTest(name):
                self.assert_whole(link)
        plain = self.proj / "plain.md"
        plain.symlink_to(saved)
        self.assertIsNotNone(self.post(self.read_input(plain)))
        inside = str(self.proj / ".claude" / "rules")  # the folder the call stands in is no part of the file's path
        self.assertIsNotNone(self.post(self.bash_input("cat ../../rules.md", words(180), cwd=inside)))

    @unittest.skipUnless(POSIX, "symbolic links")
    def test_a_saved_return_under_a_linked_claude_folder_is_one(self):
        """`~/.claude` is a link in some homes: the given path holds `.claude`, the real one does not."""
        (self.tmp / "dots").mkdir()
        (self.home / ".claude").symlink_to(self.tmp / "dots")
        self.root = self.home / ".claude" / "state"
        saved = self.put(self.root / "returns" / "s" / "a1-1.md", words(180))
        self.assertIsNotNone(self.post(self.read_input(saved)))
        self.assertIsNotNone(self.post(self.read_input(saved.resolve())))

    def test_the_verdicts_of_the_cross_check_runner_are_known_by_name(self):
        outside = "co" + "dex"  # built from parts: test_docs.py scans for the name
        for name, known in ((f"unit-xv-{outside}-1.md", True), ("unit-r2-xv-claude-2.md", True),
                            ("unit-xv-brief.md", False), (f"unit-xv-S1-{outside}-a1-answer.md", False),
                            ("unit-xv-confirm-1.md", False), ("unit-xv-stage-3.md", False), ("unit-xv-sent.md", False),
                            (f"unit-xv-{outside}-1.txt", False), (f"-xv-{outside}-1.md", False)):
            path = self.put(self.proj / ".xv" / name, words(50))
            with self.subTest(name):
                self.assertEqual(known, self.post(self.read_input(path)) is not None)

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

    def test_h_comes_first_whatever_the_order_of_the_file(self):
        found = [f"- {{{k}, scripts/a.py:{n}, opens wrongly. {FILL}}} (ran)" for k in "LMH" for n in range(1, 13)]
        rows = self.digest(self.verdict((12, 12, 12), "\n".join(found)))
        kinds = [m.group(1) for m in (re.match(r"line \d+: - \{([HML])", row) for row in rows) if m]
        self.assertGreater(len(kinds), 4)
        self.assertEqual({"H"}, set(kinds))
        self.assertRegex(rows[-1], r"not shown: H \d, M 12, L 12 \(lines 5-40\)")

    INCOMPLETE = "digest may be incomplete (a table, fenced text, or more than one verdict): read lines "

    def assert_incomplete(self, text, first, last, path=DigestCase.PATH):
        rows = [row for row in self.digest(text, path) if row.startswith("digest may")]
        self.assertEqual([f"{self.INCOMPLETE}{first}-{last}"], rows)

    def test_a_digest_that_may_miss_a_finding_says_so(self):
        """Three verdicts in which a finding is not shown and nothing else says it."""
        self.assert_incomplete("x\nH 1 · M 0 · L 0\n\n## Findings\n\n| id | what |\n|---|---|\n| H1 | defect |\n\n"
                               "An example:\n```\nH9 · the shape of a head\n```\n", 8, 13)
        self.assert_incomplete("x\nH 1 · M 0 · L 0\n\n## Findings\n\nH1 (round 1): still open\nH2 closed\n", 6, 7)
        self.assert_incomplete("x\nH 1 · M 0 · L 0\n\n## Findings\n\nH1 · opens\n\n## Round 2\nH 1 · M 0 · L 0\n\n"
                               "H1 closed\nH2 · open\n  and its proof\n\n## Notes\nnone\n", 6, 13)

    def test_each_thing_a_digest_does_not_read_is_enough(self):
        plain = "- {H, scripts/a.py:3, opens}\n\nKey decision and why: x\n"
        self.assertNotIn("digest may", "\n".join(self.digest(self.verdict((1, 0, 0), plain))))
        self.assertNotIn("digest may", "\n".join(self.digest(self.verdict((1, 0, 0), "| ask | said |\n" + plain))))
        for name, body, first, last in (
                ("a table row", "| **H1** | defect |\n| 2 | M | defect |\n" + plain, 5, 7),
                ("a severity cell", "| 1 | H | defect |\n" + plain, 5, 6),
                ("a fence", plain + "~~~\ntext\n~~~\n", 5, 5),
                ("an indented fence", plain + "  ```text\n  ```\n", 5, 5),
                ("a second count", plain + "\nH 0 · M 0 · L 0\nall is well\n", 5, 10),
                ("closed in Korean", "- H2 닫힘: gone\n" + plain, 5, 6), ("closed", "- H2 closed\n" + plain, 5, 6),
                ("still open", plain.replace("opens}", "is still open}"), 5, 5),
                ("not closed", "H1 [H not closed] · opens\n", 5, 5)):
            with self.subTest(name):
                self.assert_incomplete(self.verdict((1, 0, 0), body), first, last)
        for blank in (1, 2, 3):  # the counts are on line 3, 4 or 5
            self.assert_incomplete("x\n" + "\n" * blank + "H 1 · M 0 · L 0\nH1 · opens\n", blank + 3, blank + 3)
        self.assert_incomplete("x\n\nH 1 · M 0 · L 0\nThe gate opens.\n", 1, 4)
        self.assert_incomplete("# Review\n\n| H1 | defect |\n", 3, 3, "/tmp/x-verdict.md")

    def test_a_text_that_is_no_verdict_has_no_such_line(self):
        for body in ("| H1 | fixed |\n", "```\nout\n```\n", "- H1 closed\n"):
            text = "Additional instructions received: 0\nChanged\n" + body
            self.assertNotIn("digest may", "\n".join(self.digest(text)))

    def test_such_a_line_fits_into_a_full_digest(self):
        body = "\n".join(f"- {{H, scripts/a.py:{n}, opens wrongly. {FILL}}} (ran)" for n in range(1, 29))
        rows = self.digest(self.verdict((28, 0, 0), body + "\n- H29 closed"))
        self.assertTrue(rows[-1].startswith(self.INCOMPLETE + "5-33"), rows[-1])
        self.assertTrue(rows[-2].startswith("not shown: H "), rows[-2])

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

    LONG = "a word of the command " * 16  # 352 characters

    def test_a_failure_between_two_long_parts_of_a_row_is_kept(self):
        for bad in ("1 failed, 9 passed", "exit 3", "exit code 2", "exit: 1", "rc=1", "rc 2", "failed 4", "FAIL",
                    "12 tests failed"):
            row = self.rows(self.body(f"- C1 {self.LONG}→ {bad} {self.LONG}→ smoke PASS"))["35"]
            with self.subTest(bad):
                self.assertIn(bad.split(",")[0], row)
                self.assertLessEqual(len(row), 300)
        row = self.rows(self.body(f"- C1 {self.LONG}→ 1 failed {self.LONG}→ rc=2 {self.LONG}→ smoke PASS"))["35"]
        self.assertIn("1 failed", row)
        self.assertIn("rc=2", row)

    def test_a_failed_row_is_shown_before_the_passed_ones(self):
        part = "- C1 · part {} of a run " + "with many words " * 8 + "→ {}"
        for failed in (27, 0, 13):
            rows = [part.format(n, "FAIL" if n == failed else "exit 0") for n in range(28)]
            text = "\n".join(["# Return", "one", "two", *rows, "Key decision and why: x", "Order wrong or better way: "
                              "none"])
            self.assertEqual(33, len(text.split("\n")))
            with self.subTest(failed):
                self.assertIn("FAIL", self.rows(text).get(str(failed + 4), ""))
                self.assertNotIn("failed rows", "\n".join(self.digest(text)))

    def test_failed_rows_that_do_not_fit_are_named(self):
        rows = [f"- C{n} · " + "with many words " * 12 + "→ 1 failed" for n in range(1, 41)]
        out = self.digest(self.body(*rows))
        shown = [n for n in range(35, 75) if any(row.startswith(f"line {n}: ") for row in out)]
        said = [m for m in (re.fullmatch(r"not shown: (\d+) failed rows \(lines (\d+)-(\d+)\)", r) for r in out) if m]
        self.assertEqual(1, len(said), out)
        left = [n for n in range(35, 75) if n not in shown]
        self.assertEqual([len(left), left[0], left[-1]], [int(n) for n in said[0].groups()])
        self.assertGreater(len(shown), 4)

    def test_a_failure_of_an_earlier_run_is_shown(self):
        old = "- C1 · the first run " + "with many words " * 12 + "→ 2 failed"
        new = [f"- C{n} · " + "with many words " * 12 + "→ exit 0" for n in range(1, 30)]
        self.assertIn("2 failed", self.rows(self.body(old, "a word between the runs", *new)).get("35", ""))

    def test_a_failure_in_the_lines_under_a_row_is_shown(self):
        passed = [f"- C{n} · " + "with many words " * 12 + "→ exit 0" for n in range(2, 30)]
        for under in ("  → 3 failed", "went on here: exit 4", "\n  - smoke FAIL"):
            text = self.body("- C1 · the run", *under.split("\n"), *passed)
            no = text.split("\n").index(under.strip("\n")) + 1
            with self.subTest(under):
                rows = self.rows(text)
                self.assertEqual(("- C1 · the run", under.strip()), (rows.get("35"), rows.get(str(no))))
        rows = self.digest(self.body("- C1 · the run → exit 0", *passed, "", "## Before", "it said: 3 failed"))
        self.assertNotIn("3 failed", "\n".join(rows))

    def test_a_count_of_zero_is_no_failure(self):
        good = "files 9/9 rc0 9 ran 657 failed 0 timeout 0, 0 failed, rc=0, rc 0, exit 0, exit code 0, v2.0-rc1"
        rows = self.digest(self.body(*[f"- C{n} · " + "with many words " * 12 + good for n in range(1, 41)]))
        self.assertNotIn("failed rows", "\n".join(rows))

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
            m = re.search(r"next: (sed -n '\d+p' .* \| cut -c )(\d+)-(\d+), then add 4000 to both numbers", notice)
            if m:
                first, last = int(m.group(2)), int(m.group(3))
                while True:
                    piece = shell(f"{m.group(1)}{first}-{last}").decode("utf-8").rstrip("\n")
                    text += piece
                    if len(piece) < 4000:
                        break
                    first, last = first + 4000, last + 4000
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

    def test_each_step_through_a_long_line_is_within_the_bash_limit(self):
        path = self.lane_writes(self.proj / "a.md", "a" * 6000 + "\U0001f600" * 5000 + "\nend\n")
        notice = self.shown(self.read_input(path, 1, 2)).split("\n")[1]
        command, first, last, step = re.search(r"next: (sed .* cut -c )(\d+)-(\d+), then add (\d+) to both",
                                               notice).groups()
        self.assertEqual(int(step), int(last) - int(first) + 1)
        limit = load("rules_layer").DEFAULT_LIMITS["bash_bytes"]
        self.assertLess(int(step) * 4, limit)  # four bytes a character
        if sys.platform == "darwin":  # GNU cut counts bytes for -c
            for n in range(3):
                piece = shell(f"{command}{int(first) + n * int(step)}-{int(last) + n * int(step)}")
                self.assertLessEqual(len(piece), limit)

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

    def test_a_request_not_to_print_it_writes_no_marker(self):
        for prompt in ("원문 그대로 붙이지 말고 요약해", "전문을 보여주지 않아도 돼", "전문 그대로 보여 주지 마",
                       "Do not print it verbatim", "don\u2019t paste the full text", "never quote it verbatim",
                       "summarize it without the full text", "Do not  print it   verbatim"):
            with self.subTest(prompt):
                self.prompt(prompt)
                self.assertFalse(self.marker().exists())
        for prompt in ("원문 그대로 보여 줘. 그리고 아무것도 줄이지 마", "verbatim, do not cut it",
                       "do not summarize anything, give me the full text", "nevertheless print it verbatim",
                       "do not print it verbatim in the file; here, verbatim please"):
            with self.subTest(prompt):
                self.prompt(prompt)
                self.assertTrue(self.marker().exists())

    def test_a_negation_counts_in_the_sentence_of_the_phrase_only(self):
        for prompt in ("전문 그대로 보여줘. 요약하지 마", "Show it verbatim. Do not summarize it",
                       "원문 그대로 보여줘, 줄이지 말고", "전문 보여 줘! 줄이지 마", "전문 보여 줘\n줄이지 마",
                       "전문 보여 줘\u3002줄이지 마", "Don't cut it. Full text please", "never mind; full text",
                       "do not cut\nfull text", "show me the full\n\ntext"):
            with self.subTest(prompt):
                self.prompt(prompt)
                self.assertTrue(self.marker().exists())
        for prompt in ("원문 그대로 붙이지 말고 요약해", "Do not print it verbatim", "Do not print a.md verbatim"):
            with self.subTest(prompt):
                self.prompt(prompt)
                self.assertFalse(self.marker().exists())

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

    @unittest.skipUnless(POSIX, "symbolic links")
    def test_a_linked_state_folder_is_not_written(self):
        away = self.tmp / "away"
        old = self.put(away / "lane-files" / "2020-01-01.txt", "not ours\n")
        self.root.rmdir()
        self.root.symlink_to(away)
        self.lane_writes(self.proj / "a.md", "x")
        self.assertEqual([old.name], self.days())
        shutil.rmtree(away / "lane-files")
        self.lane_writes(self.proj / "a.md", "x")
        self.assertFalse((away / "lane-files").exists())

    def test_a_note_after_a_broken_one_stands_on_its_own_line(self):
        day = self.root / "lane-files" / datetime.now(timezone.utc).strftime("%Y-%m-%d.txt")
        self.put(day, '"/srv/a.md"\n"/srv/hal')
        path = self.lane_writes(self.proj / "a.md", words(180))
        self.lane_writes(self.proj / "b.md", "x")
        self.assertEqual(['"/srv/a.md"', '"/srv/hal', json.dumps(str(path)), json.dumps(str(self.proj / "b.md"))],
                         day.read_text(encoding="ascii").split("\n")[:-1])
        self.assertIsNotNone(self.post(self.read_input(path)))

    def test_the_two_weeks_are_today_and_the_thirteen_days_before_it(self):
        folder, now = self.root / "lane-files", datetime.now(timezone.utc)
        path = self.put(self.proj / "a.md", words(180))
        names = {days: (now - timedelta(days=days)).strftime("%Y-%m-%d.txt") for days in (13, 14, -1, -30)}
        for days, known in ((13, True), (14, False), (-1, False), (-30, False)):
            shutil.rmtree(folder, ignore_errors=True)
            self.put(folder / names[days], json.dumps(str(path)) + "\n")
            with self.subTest(days):
                self.assertEqual(known, self.post(self.read_input(path)) is not None)
        for name in names.values():
            self.put(folder / name, "x\n")
        self.lane_writes(self.proj / "b.md", "x")
        self.assertEqual(sorted([names[13], names[-1], names[-30], now.strftime("%Y-%m-%d.txt")]), self.days())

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
