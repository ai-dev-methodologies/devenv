"""Tests for records_wipe of scripts/hook_read.py (guard 22, C-45): a subagent's `rm` or `mv` that takes a verdict file
of its own repository's records areas away, by the folder that holds it or by a glob, is refused although the command
names no verdict. Only the forms the hook reads for certain are judged; the rest pass (UNSURE). A folder with no
verdict, a copy of the repository, another repository, a move into the records area and every call of the main session
pass as before.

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
    "sudo rm -r .improve/engine",
    "nice rm -r .improve/engine",
    "rm -rf .improve/eng*",
    "cd .improve/engine && rm -rf ../engine",
    # a glob of `*` and `?` that gives verdict files, or folders that hold them
    "rm -f .improve/engine/*.md",
    "rm -rf .improve/*/old",
    "rm -rf .improve/engine/*/a",
    "rm -f .improve/engine/?-*.md",
    "rm -f @/proj/.improve/*/x-*.md",
    "rm -f .improve/**/x-*.md",  # `**` is read as `*`: one folder down is certain in every shell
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
    "mv -t \"$D\" .improve/engine",
    "mv --target=/tmp .improve/engine",
    "mv -b -S tmp .improve/engine /tmp/x",
    "echo /tmp/x | xargs mv .improve/engine",  # `xargs` adds the target, so a single word is a source
    # links: one in the folder part is followed, and a closing `/` reaches what a link points to
    "rm -r areas/engine",
    "rm -r records/",
    "cd records && rm -r ../engine",
    "rm -r are*/engine",
    "rm -r rec*/",
    # before the first folder change: the folder of the call
    "rm -r .improve/engine; cd /tmp",
    "(rm -r .improve/engine); cd /tmp",
    "f() { rm -rf .improve/engine; }; cd @/copy; f",  # a limit the README names: read where it is written
    "rm -r .improve/engine " + "#" * 80,
    # after a leading `cd` to one literal word: the folder it leads to
    "cd .improve/engine/old && rm -r a",
    "cd @/proj && rm -r .improve/engine",
    "cd \"@/proj\" 2>/dev/null; rm -r .improve/engine",
    "cd ../proj && rm -r .improve/engine",
    "cd docs; ls; rm -r ../.improve/engine",
    "cd docs && (rm -r ../.improve/engine)",
    "cd .claude\nbash -c 'rm -r reports'",
    "cd .claude && rm -r rep*",
    "cd docs || exit 1; rm -r ../.improve/engine; cd ..",
    # with a `..` in the word: the folder it folds to as written and the one its links lead to
    "cd docs/.. && rm -r .improve/engine",
    "cd records/../docs && rm -r ../.improve/engine",
    "cd deep/.. && rm -r old",
    # a leading `cd` to a folder that is not there fails, and what follows runs in the folder of the call
    "cd nosuchdir; rm -r .improve/engine",
    "cd nosuchdir\nrm -r .improve/engine",
    "cd nosuchdir || true; rm -r .improve/engine",
    "cd nosuchdir || rm -r .improve/engine",
    "cd nosuchdir && rm -r .improve/engine",
    "cd nosuchdir && ls; rm -r .improve/engine",
    "cd nosuchdir/../docs; rm -r .improve/engine",
    "cd a.md; rm -r .improve/engine",
    # an absolute path, wherever the shell stands
    "cd /tmp; cd \"$X\"; rm -r @/proj/.improve/engine",
    "(cd @/other && rm -r @/proj/.improve/engine)",
    "cd @/copy && ls && cd @/other && rm -f @/proj/.improve/engine/*.md",
    "env -C @/other rm -r @/proj/.improve/engine",
    # another folder change than a leading `cd` (order guardhole: read from where each command stands)
    "cd docs && cd .. && rm -r .improve/engine",
    "cd \"$X\"; cd @/proj && rm -r .improve/engine",
    "env -C .improve rm -r engine",
    "(cd @/other; ls # x\n); (rm -r .improve/engine)",
    "(cd @/other && ls docs); rm -r .improve/engine",
    "(cd @/other); (rm -r .improve/engine)",
    "({ cd @/other; }); rm -r .improve/engine",
    "(cd @/other); ({ ls docs; rm -r .improve/engine; })",
    "echo $(cd @/other; ls) $(rm -r .improve/engine)",
    "bash -c 'cd @/other; ls'; rm -r .improve/engine",
    "cd @/other | cat; rm -r .improve/engine",
    "cd @/other & rm -r .improve/engine",
    "{ cd .improve/engine; }; rm -r ../engine",
    "cd -P records/.. && rm -r engine",
    "cd -- .improve && rm -r engine",
    "cd ~/../proj && rm -r .improve/engine",
    "command cd .claude && rm -r reports",
    "sudo cd docs; rm -r .improve/engine",
    "CD docs; rm -r .improve/engine",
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
    "cd ../copy; ls; rm -rf .improve/engine .improve/eng*",
    "cd records/../../copy && rm -rf .improve/engine",  # there as written, not where the link leads
    "cd @/other && rm -rf .claude",
    "rm -rf @/big",
    # a link itself
    "rm records",
    "mv records /tmp/x",
    # what is not read as an `rm` or a `mv` with names (the limits the README names)
    "xargs rm -rf <<< .improve/engine",
    "caffeinate rm -r .improve/engine",
    "stdbuf -o0 rm -r .improve/engine",
    "uv run rm -r .improve/engine",
    "busybox rm -r .improve/engine",
    # the value of an option of `mv` is no target
    "mv -b -Stmp a.md b.md .improve/engine/",
    "mv --suffix t a.md b.md .improve/engine/",
    # a quoted glob character is that character, and an empty word names no folder
    "rm -r '.improve/engin?'",
    "rm -f ''",
    "rm -rf \"\" docs",
)
# passed, and only because the form is not read for certain: each goes through wipe_unsure
UNSURE = (
    # a folder change that is not the one leading `cd`: a copy made and cleaned up in one call passes
    "cp -R . @/fresh; cd @/fresh; rm -rf .improve/engine",
    "cp -R . ../work\\ copy && cd ../work\\ copy && rm -rf .improve/engine",
    "git clone -q . @/fresh && cd @/fresh && rm -rf .improve/engine",
    "mkdir -p @/fresh/sub\ncd @/fresh/sub\nrm -rf .claude",
    "bash -c 'mkdir @/fresh; cd @/fresh; rm -rf .claude'",
    "python3 make.py && cd ../made && rm -rf .improve/engine",
    "tar -xf ../a.tgz -C ..; cd ../unpacked && rm -rf .improve/engine",
    "{ { cd ../copy; }; }; rm -rf .improve/engine",
    "(cd @/copy; case a in a) rm -rf .improve/engine;; esac)",
    "bash -c 'cd @/copy && rm -rf .improve/engine'",
    "pushd @/copy && rm -rf .improve/engine",
    "cd \"$D\" && rm -rf .improve/eng*",
    "f() { cd @/other; }; rm -r .improve/engine",
    "cd a.md && cd docs; rm -r .improve/engine",
    # the same forms where the shell does take the verdicts (the README names them)
    "cd .impr*e && rm -r engine",
    "CDPATH=.. cd docs; rm -r .improve/engine",
    "while cd docs; do rm -r .improve/engine; done",
    "cd nosuchdir; cd nosuchdir; rm -r .improve/engine",
    "[ -d nosuchdir ] && cd nosuchdir; rm -r .improve/engine",
    "[[ -d nosuchdir ]] && cd nosuchdir; rm -r .improve/engine",
    "echo xnosuchdir > a.md; cd nosuchdir; rm -r .improve/engine",
    "bash -c 'cd nosuchdir; rm -r .improve/engine'",
    # a word that is neither literal nor a plain glob of `*` and `?`
    "rm -r \"$D\"/engine",
    "rm -r $HOME/../proj/.improve/engine",
    "rm -r ~/../proj/.improve/engine",
    "rm -r .improve/engin{d..f}",
    "rm -rf .improve/{engine,none}",
    "mv .improve/engine{,.old}",
    "rm -r .improve/[[:alpha:]]ngine",
    "rm -r .improve/engine/tm[p]",
    "rm -f .improve/engine/[!n]*.md",
    "rm -f .improve/engine/[^n]*.md",
    "rm -f .improve/engine/'[x]'*.md",
    "rm -f .improve/engine/\"[x]\"*.md",
    "rm -f .improve/engine/\\[x]*.md",
    "rm -rf \"@/proj/.improve\"/eng*",
    "rm -f '.improve'/\"engine\"/*.md",
    "rm -rf $HOME/../proj/.improve/eng*",
    "rm -rf ~/../proj/.improve/eng*",
    "rm -rf \"$HOME\"/../proj/.improve/eng*",
    "rm .improve/**/a/*.md",
    # a text the shell reader does not know
    "rm -r .improve/engine; echo $((1",
)
# (c) refused before this guard is asked: the counter and the reason each had, written out
LEDGER = (4, "[devenv] Denied: the review round exemption file is written only by the engine. Write exemption rows with "
             "the exempt-record command. It runs as `~/.claude/scripts/devenv_engine.py exempt-record ...` after the "
             "user's yes.")
SEAL = (14, "[devenv] Denied: the order seals and closed markers (<improve_root>/state/dispatch-seal/) are written only "
            "by the engine's dispatch command, which the main session runs: `dispatch order` seals an order and "
            "`dispatch close` closes it. To remove a stale seal, the user removes it by hand outside the session.")
CLOSED = ("[devenv] Denied: engine name in a subagent command outside the allowed forms. An engine script, the order "
          "seal or state folder (dispatch-seal, <improve_root>/state/) or a verdict file (-verdict) counts where a "
          "subagent command runs it, writes it or hands it to a program that is no read. What passes is a read (cat, "
          "head, tail, grep, rg, sed -n, wc, ls, jq, find, git diff/log/show/status), a test run (python -m unittest; "
          "before the script, python takes only -I, -B, -u and `uv run` only --no-project, --frozen, --directory, "
          "--python or -p with a version; a `nice` or `timeout <number>` prefix is allowed), an engine read (dispatch "
          "order --dry-run, dispatch audit, review status, lanes table/check), an `echo` and a review lane's verdict "
          "heredoc. Beside such a name, a word built at run time (`$`, backtick) passes in an `echo` and in a read that "
          "no option can turn into a write (cat, grep, wc), and a heredoc or an `echo` may save a text that holds the "
          "name only when every other command is a read (git is none there). Read a test run's end state from the "
          "runner's summary line (with `; echo $?` added, the shell's end state is echo's). Say in your return what "
          "should be run. Refused here: segment not on the list ({}).")
BEFORE = (
    ("rm -rf .improve", LEDGER),
    ("find .improve/engine -delete", LEDGER),
    ("git clean -fdx .improve/engine", LEDGER),
    ("cd .improve && rm -rf engine", SEAL),
    ("rm .improve/engine/x-verdict.md", (14, CLOSED.format("rm"))),
    ("mv .improve/engine/* /tmp/", (14, CLOSED.format("mv"))),
    ("rm -rf .improve/engine/*", (14, CLOSED.format("rm"))),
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
        (proj / "deep").symlink_to(f"{ENGINE}/old")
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
        (self.top / "custom" / "zed").mkdir()
        for command in ("rm -r docs/rec", "rm -r docs", "rm -r do*", "mv do* ze*", "rm -r do*/rec"):
            self.refused(command, self.top / "custom")
        for command in ("rm -r ze*", "rm -r 'do{cs,x}'*", "mv ze* do*"):
            self.passed(command, self.top / "custom")

    def test_the_main_worktree_from_a_linked_one(self):
        self.refused("rm -r @/proj/.improve/engine", self.linked)
        self.refused("rm -r ../proj/.improve/engine", self.linked)
        self.refused("cd ../proj && rm -r .improve/engine", self.linked)

    def test_a_folder_of_too_many_files_in_an_area(self):
        fill(self.proj / ENGINE / "many", 5100)
        self.addCleanup(shutil.rmtree, self.proj / ENGINE / "many")
        self.refused("rm -r .improve/engine/many")
        data = self.call("rm -r .improve/engine/many")
        start = time.perf_counter()
        self.assertTrue(hook_read.records_wipe(data["tool_input"]["command"], data, str(self.root)))
        self.assertLess(time.perf_counter() - start, 1.0)

    def test_the_limit_is_one_for_the_command(self):
        for name in ("one", "two"):
            fill(self.proj / ENGINE / name, 4000)
            self.addCleanup(shutil.rmtree, self.proj / ENGINE / name)
        self.passed("rm -r .improve/engine/one")
        self.passed("rm -r .improve/engine/one/f*")
        for command in ("rm -r .improve/engine/one .improve/engine/two", "rm -r .improve/engine/one/f* .improve/engine/two",
                        "rm -r .improve/engine/one; rm -r .improve/engine/two/f*"):
            self.refused(command)
        with self.subTest("a folder is counted once although two folders are looked at"):
            (self.top / "alias").symlink_to(self.proj)
            self.passed("cd docs/.. && rm -r .improve/engine/one", self.top / "alias")
            self.passed("cd deep/.. && rm -r @/proj/.improve/engine/one")

    def test_a_path_met_twice_is_counted_once(self):
        docs, tmp = self.proj / "docs", self.proj / ENGINE / "tmp"
        (docs / "link").symlink_to("../.claude/reports")
        self.addCleanup((docs / "link").unlink)
        for k in range(3000):
            (tmp / f"f{k}").touch()
            self.addCleanup((tmp / f"f{k}").unlink)
        for command in ("cd link/.. && rm -f ../.improve/engine/tmp/f*", "cd link/.. && rm -r ../.improve/engine/tmp",
                        "rm -r ../.improve/engine/tmp/f* ../.improve/engine/tmp ../.improve/engine/tm*"):
            self.passed(command, docs)
        self.refused("cd link/.. && rm -r ../.improve/engine/tmp ../.improve/engine/old", docs)

    def test_a_glob_is_counted_by_the_paths_it_gives(self):
        build = self.proj / ENGINE / "build"
        fill(build, 5001)
        self.addCleanup(shutil.rmtree, build)
        (build / "d").mkdir()
        (build / "d" / "trace.log").touch()
        self.passed("rm -f .improve/engine/build/*/trace.log")
        self.refused("rm -f .improve/engine/build/f*")

    def test_a_folder_named_in_another_case(self):
        if not (self.top / "PROJ").exists():
            self.skipTest("the file system tells upper case from lower case")
        self.refused("rm -r .improve/ENGINE")
        self.refused("rm -r ../PROJ/.improve/engine")


class TestPassed(RecordsWipeCase):
    def test_what_takes_no_verdict_of_this_repository(self):
        for command in PASSED:
            self.passed(command)

    def test_every_uncertain_form_passes_at_one_place(self):
        for command in UNSURE:
            self.passed(command)
        with mock.patch.object(hook_read, "wipe_unsure", lambda: True):  # what a change of its one line would do
            for command in UNSURE:
                self.refused(command)
                self.passed(command, sub=False)
            for command in PASSED + ("echo farm $((1",):
                self.passed(command)
            self.passed("rm -r \"$D\"/engine", self.top / "bare")

    def test_a_large_repository_with_no_verdict_from_inside(self):
        for command in ("rm -rf @/big", "rm -rf ../big", "rm -rf data"):
            self.passed(command, self.top / "big")

    def test_a_physical_cd_from_a_folder_of_the_area(self):
        for name in ("sub", "old"):
            (self.proj / "docs" / name).mkdir()
        (self.proj / ENGINE / "link").symlink_to("../../docs/sub")
        self.passed("cd -P link/.. && rm -r old", self.proj / ENGINE)
        self.refused("cd link/.. && rm -r old", self.proj / ENGINE)

    def test_a_copy_whose_name_differs_only_in_case(self):
        if (self.top / "PROJ").exists():
            self.skipTest("the file system ignores case (run with TMPDIR on a volume that does not)")
        shutil.copytree(self.proj, self.top / "PROJ", symlinks=True)
        self.passed("rm -rf ../PROJ")
        self.passed("rm -rf ../PROJ/.improve/engine ../PRO*/.improve/eng*")
        self.refused("rm -rf ../proj/.improve/engine")

    def test_a_large_folder_is_opened_only_in_an_area(self):
        build, taken, real = self.proj / "build", [], os.scandir
        fill(build, 60000)

        @contextlib.contextmanager
        def counted(folder="."):
            with real(folder) as entries:
                yield (taken.append(folder) or e for e in entries)

        def judged(command, cwd):
            del taken[:]
            start = time.perf_counter()
            with mock.patch.object(os, "scandir", counted):
                out, counters, _ = hook_read.judged(self.call(command, cwd), str(self.root))
            self.assertLess(time.perf_counter() - start, 1.0, command)
            return (counters or {}).get("guard")
        for command in ("rm -rf build/*", "rm -rf build", "rm -rf ./build/f*", "mv build/* /tmp/x", "cd build && rm -f f*"):
            with self.subTest(passed=command):
                self.assertIsNone(judged(command, self.proj))
                self.assertFalse([f for f in taken if "build" in str(f)])
        inside = self.proj / ENGINE / "build"
        build.rename(inside)
        for command in ("rm -rf .improve/engine/build", "rm -f .improve/engine/build/f*"):
            with self.subTest(refused=command):
                self.assertEqual(22, judged(command, self.proj))
                self.assertLess(len([f for f in taken if str(f).endswith("build")]), 5100)  # it stops as it counts
        with self.subTest("only the paths a glob gives are counted"):
            self.assertIsNone(judged("rm -f .improve/engine/build/*77", self.proj))
            self.assertEqual(22, judged("rm -f .improve/engine/build/*7", self.proj))
        wide = self.top / "wide"
        inside.rename(wide)
        subprocess.run(["git", "init", "-q", str(wide)], check=True)
        shutil.copytree(self.proj / ENGINE, wide / ENGINE)
        (wide / ".improve" / "state" / "dispatch-seal").mkdir(parents=True)
        for command, guard in (("rm -f f*", None), ("rm -rf ../wide/f*", None), ("rm -rf .imp*/eng*", 22)):
            with self.subTest(command=command):
                self.assertEqual(guard, judged(command, wide))

    def test_the_main_session(self):
        for command in DENIED + UNSURE:
            self.passed(command, sub=False)

    def test_a_repository_without_a_seal_folder(self):
        real = os.scandir

        def unread(folder="."):  # the scope is asked before a records area is opened
            self.assertNotIn(ENGINE, str(folder))
            return real(folder)
        for command in ("rm -r .improve/engine", "mv .improve/engine /tmp/x", "rm -f .improve/engine/*.md"):
            with mock.patch.object(os, "scandir", unread):
                self.passed(command, self.top / "bare")

    def test_what_another_guard_refuses_keeps_its_reason(self):
        for command, answer in BEFORE:
            with self.subTest(command=command):
                self.assertEqual(answer, self.judge(command))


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
