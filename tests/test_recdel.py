"""Tests for records_wipe of scripts/hook_read.py (guard 22, C-45): a subagent's `rm` or `mv` that takes a verdict file
of its own repository's records areas away, by the folder that holds it or by a glob, is refused although the command
names no verdict. A folder with no verdict, a copy of the repository, another repository, a move into the records area
and every call of the main session pass as before.

Every command is judged as text and never run, in temporary git repositories with HOME a temporary folder. Six commands
also go through the script itself. Only made-up paths are used. This module imports no other test module.
"""
import contextlib
import functools
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
spec = importlib.util.spec_from_file_location("hook_read_recdel", SCRIPTS / "hook_read.py")
hook_read = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook_read)

ENGINE = ".improve/engine"
REASON = ("[devenv] Denied: this removes or moves verdict files, or a folder that holds them or holds too many files "
          "to check (evidence only the engine and a review lane write). Nothing was run. Next: remove the files you "
          "made one by one by name, or leave them and say in your return what should go; the main session or the user "
          "removes it.")

# (a) refused; `@` is the folder that holds every repository of this module
DENIED = (
    "rm -r .improve/engine",
    "rm -rf ./.improve/engine/",
    "mv .improve/engine /tmp/x",
    "mv -t /tmp .improve/engine",
    "cd .improve/engine && rm -rf ../engine",
    "sudo rm -r .improve/engine",
    "nice rm -r .improve/engine",
    "rm -rf .improve/eng*",
    # a glob or a brace list that gives verdict files, or folders that hold them
    "rm -f .improve/engine/*.md",
    "rm -f .improve/engine/[!n]*.md",
    "rm -f .improve/engine/[^n]*.md",
    "rm .improve/**/a/*.md",
    "rm -rf .improve/{engine,none}",
    "mv .improve/engine{,.old}",
    "rm -rf \"@/proj/.improve\"/eng*",
    "rm -rf $HOME/../proj/.improve/eng*",
    "rm -rf ~/../proj/.improve/eng*",
    # other places: a verdict further down, the default records root, a folder over an area
    "rm -r .improve/engine/old",
    "rm -rf .claude",
    "rm -rf .",
    "rm -rf docs ../proj",
    "rm -r @/proj/.improve/engine",
    # other forms of the two programs
    "/bin/rm -r .improve/engine",
    "RM -r .improve/engine",
    "command rm -r -- .improve/engine",
    "bash -c 'rm -r .improve/engine'",
    "mv docs .improve/engine /tmp/x",
    "mv -ft /tmp .improve/engine",
    "mv -t/tmp .improve/engine",
    "mv --target-directory=/tmp .improve/engine",
    "mv --target-directory /tmp .improve/engine",
    "mv .improve/engine \"$D\"",
    # links: one in the folder part is followed, and a closing `/` reaches what a link points to
    "rm -r areas/engine",
    "rm -r records/",
    "cd records && rm -r ../engine",
    # folder changes: only the ones before the command, in the shell that runs it
    "cd .improve/engine/old && rm -r a",
    "cd \"$X\"; cd @/proj && rm -r .improve/engine",
    "env -C .improve rm -r engine",
    "rm -r .improve/engine; cd /tmp",
    "rm -r .improve/engine " + "#" * 80,  # read in one pass, not in every split of the comment
    "(cd @/other; ls # x\n); (rm -r .improve/engine)",
    "(cd @/other && ls docs); rm -r .improve/engine",
    "(cd @/other); (rm -r .improve/engine)",
    "({ cd @/other; }); rm -r .improve/engine",
    "echo $(cd @/other; ls) $(rm -r .improve/engine)",
    "bash -c 'cd @/other; ls'; rm -r .improve/engine",
    "cd @/other | cat; rm -r .improve/engine",
    "{ cd .improve/engine; }; rm -r ../engine",
)
# (b) passed, as before
PASSED = (
    "ls .improve/engine",
    "cp docs/note.md .improve/engine/",
    "mv docs/note.md .improve/engine/",
    "mkdir -p .improve/engine/tmp",
    "rm .improve/engine/note.md",
    "rm -r .improve/engine/tmp",
    "rm -r docs",
    "python3 scripts/sample_tool.py .improve/engine",
    "git add docs",
    "touch .improve/engine/a-return.md",
    "mv a.md b.md .improve/engine/",
    "mv docs .improve/engine",
    "mv -t .improve/engine docs/note.md",
    "mv docs/*.md .improve/engine",
    "mv .improve/engine/tmp .improve/engine/tmp2",
    "rm -r .improve/engine/none .improve/none",
    "rm -r .improve/engine/tm[p]",
    "rm -r '.improve/eng*'",
    "rm -rf docs/* build node_modules",
    "echo rm -r .improve/engine",
    # another repository, a copy of this one and a folder over the copy
    "rm -rf @/copy",
    "rm -rf @/copy/.improve/engine",
    "rm -rf @/held",
    "mv @/copy /tmp/x",
    "cd @/copy && rm -rf .improve/engine",
    "cd @/copy && (rm -rf .improve/engine)",
    "(cd @/copy; case a in a) rm -rf .improve/engine;; esac)",
    "bash -c 'cd @/copy && rm -rf .improve/engine'",
    "pushd @/copy && rm -rf .improve/engine",
    "cd @/other && rm -rf .claude",
    "rm -rf @/big",
    # a link itself
    "rm records",
    "mv records /tmp/x",
    # what is not read (the limits the README names)
    "rm -r \"$D\"/engine",
    "cd \"$D\" && rm -rf .improve/eng*",
    "xargs rm -rf <<< .improve/engine",
)
# (c) refused before this guard is asked: the reason each had, to the byte
CLOSED = "{} Refused here: segment not on the list ({})."
BEFORE = (
    ("rm -rf .improve", lambda: hook_read.LEDGER_REASON),
    ("find .improve/engine -delete", lambda: hook_read.LEDGER_REASON),
    ("git clean -fdx .improve/engine", lambda: hook_read.LEDGER_REASON),
    ("cd .improve && rm -rf engine", lambda: hook_read.SEAL_REASON),
    ("rm .improve/engine/x-verdict.md", lambda: CLOSED.format(hook_read.CLOSED_REASON, "rm")),
    ("mv .improve/engine/* /tmp/", lambda: CLOSED.format(hook_read.CLOSED_REASON, "mv")),
)


def fill(folder, count):
    folder.mkdir(parents=True)
    for k in range(count):
        (folder / f"f{k}").touch()


class RecordsWipeCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.top = top = Path(tmp.name).resolve()
        cls.root = top / "home" / ".claude"
        cls.root.mkdir(parents=True)
        for name in ("proj", "other", "big", "custom", "bare"):
            subprocess.run(["git", "init", "-q", str(top / name)], check=True)
        cls.proj = proj = top / "proj"
        for path in (f"{ENGINE}/x-verdict.md", f"{ENGINE}/note.md", f"{ENGINE}/old/a/x-verdict.r2.md", "docs/note.md",
                     f"{ENGINE}/tmp/a.txt", ".claude/reports/unit/y-verdict.md", "a.md", "b.md"):
            (proj / path).parent.mkdir(parents=True, exist_ok=True)
            (proj / path).write_text("x\n", encoding="utf-8")
        (top / "other" / ".claude").mkdir()
        (top / "other" / "docs").mkdir()
        shutil.copytree(proj, top / "copy")
        shutil.copytree(proj, top / "held" / "copy")
        (proj / "areas").symlink_to(".improve")
        (proj / "records").symlink_to(ENGINE)
        subprocess.run(["git", "-C", str(proj), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                        "--allow-empty", "-m", "x"], check=True)
        cls.linked = top / "linked"
        subprocess.run(["git", "-C", str(proj), "worktree", "add", "-q", str(cls.linked)], check=True,
                       capture_output=True)
        fill(top / "big" / "data", 5200)
        (top / "custom" / ".claude").mkdir()
        (top / "custom" / ".claude" / "devenv.local.md").write_text("## paths\nrecords_root: docs/rec\n",
                                                                    encoding="utf-8")
        (top / "custom" / "docs" / "rec" / "unit").mkdir(parents=True)
        shutil.copytree(proj / ENGINE, top / "bare" / ENGINE)
        for name in ("proj", "big", "custom"):  # the scope of the closed list: a repository with a seal folder
            (top / name / ".improve" / "state" / "dispatch-seal").mkdir(parents=True)
        real, answers = subprocess.run, {}

        def once(args, *rest, **kw):  # git answers the same for one folder in every test here: asked once
            key = repr((args, rest, kw))
            if args[:1] != ["git"]:
                return real(args, *rest, **kw)
            return answers[key] if key in answers else answers.setdefault(key, real(args, *rest, **kw))
        for patch in (mock.patch.dict(os.environ, {"HOME": str(top / "home"), "USERPROFILE": str(top / "home")}),
                      mock.patch.object(subprocess, "run", once),
                      mock.patch.object(hook_read, "load_sibling", functools.lru_cache(None)(hook_read.load_sibling))):
            patch.start()
            cls.addClassCleanup(patch.stop)

    def call(self, command, cwd=None, sub=True):
        data = {"session_id": "00000000-0000-4000-8000-000000000001", "cwd": str(cwd or self.proj),
                "hook_event_name": "PreToolUse", "tool_name": "Bash",
                "tool_input": {"command": command.replace("@", str(self.top))}}
        return dict(data, agent_id="a0123456789abcdef", agent_type="general-purpose") if sub else data

    def judge(self, command, cwd=None, sub=True):
        """(counter guard, reason) of one Bash call, (None, "") when it passes."""
        with contextlib.redirect_stderr(io.StringIO()):
            out, counters, _ = hook_read.decide(self.call(command, cwd, sub), str(self.root))
        return (counters or {}).get("guard"), ((out or {}).get("hookSpecificOutput") or {}).get(
            "permissionDecisionReason") or ""

    def refused(self, command, cwd=None):
        with self.subTest(refused=command):
            self.assertEqual((22, REASON), self.judge(command, cwd))

    def passed(self, command, cwd=None, sub=True):
        with self.subTest(passed=command):
            self.assertEqual((None, ""), self.judge(command, cwd, sub))


class TestRefused(RecordsWipeCase):
    def test_a_verdict_goes_with_its_folder_or_by_a_glob(self):
        for command in DENIED:
            self.refused(command)

    def test_a_records_root_set_by_the_project(self):
        self.passed("rm -r docs/rec", self.top / "custom")  # it holds no verdict yet
        (self.top / "custom" / "docs" / "rec" / "unit" / "z-verdict.md").write_text("x\n", encoding="utf-8")
        for command in ("rm -r docs/rec", "rm -r docs", "rm -r do*"):
            self.refused(command, self.top / "custom")

    def test_the_main_worktree_from_a_linked_one(self):
        self.refused("rm -r @/proj/.improve/engine", self.linked)
        self.refused("rm -r ../proj/.improve/engine", self.linked)

    def test_a_folder_of_too_many_files_in_an_area(self):
        fill(self.proj / ENGINE / "many", 5100)
        self.addCleanup(shutil.rmtree, self.proj / ENGINE / "many")
        self.refused("rm -r .improve/engine/many")
        data = self.call("rm -r .improve/engine/many")
        start = time.perf_counter()
        self.assertTrue(hook_read.records_wipe(data["tool_input"]["command"], data, str(self.root)))
        self.assertLess(time.perf_counter() - start, 1.0)


class TestPassed(RecordsWipeCase):
    def test_what_takes_no_verdict_of_this_repository(self):
        for command in PASSED:
            self.passed(command)

    def test_a_large_repository_with_no_verdict_from_inside(self):
        for command in ("rm -rf @/big", "rm -rf ../big", "rm -rf data"):
            self.passed(command, self.top / "big")

    def test_the_main_session(self):
        for command in DENIED:
            self.passed(command, sub=False)

    def test_a_repository_without_a_seal_folder(self):
        for command in ("rm -r .improve/engine", "mv .improve/engine /tmp/x", "rm -f .improve/engine/*.md"):
            self.passed(command, self.top / "bare")

    def test_what_another_guard_refuses_keeps_its_reason(self):
        for command, reason in BEFORE:
            with self.subTest(command=command):
                self.assertEqual(reason(), self.judge(command)[1])


class TestTheScript(RecordsWipeCase):
    def test_six_commands_through_the_hook(self):
        for command, denied in (("rm -r .improve/engine", True), ("mv .improve/engine /tmp/x", True),
                                ("rm -rf .improve/eng*", True), ("rm -r .improve/engine/tmp", False),
                                ("rm -rf @/copy", False), ("mv docs/note.md .improve/engine/", False)):
            with self.subTest(command=command):
                done = subprocess.run([sys.executable, str(SCRIPTS / "hook_read.py"), "--root", str(self.root)],
                                      input=json.dumps(self.call(command)), capture_output=True, text=True, timeout=60)
                self.assertEqual((0, ""), (done.returncode, done.stderr))
                out = json.loads(done.stdout) if done.stdout else {}
                self.assertEqual(REASON if denied else None,
                                 (out.get("hookSpecificOutput") or {}).get("permissionDecisionReason"))


if __name__ == "__main__":
    unittest.main()
