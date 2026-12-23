"""Tests for the origin of a project layer file: the Agent gate does not run a `## dispatch-check` command from a file
the repository brought (rules_layer.local_is_own), refuses that call with the reason, and still runs the user's own.

Every repository is made in a temporary folder with a temporary HOME, and git gets its user name and mail with `-c`.
The command under test is a script that makes a marker file: the marker says whether the command ran.
"""
import contextlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

import test_doctor as doctors  # noqa: E402  the helper classes only; no test class of these files is a name here
import test_hook_agent as gate  # noqa: E402

NAME = "devenv.local.md"
REL = f".claude/{NAME}"
TRACKED = "git tracks it"
ANSWER = "makes git answer"  # what the user does when the reason is that git did not answer
NO_FILE = "no project rules file found through git"
BARE = "(the check runs it without your GIT_* variables and with GIT_NO_LAZY_FETCH=1)"
AS_IS = "(this command reads the file as it is)"
SAME = "the repository holds a file with the same content"
LINK = "it or its .claude folder is a link inside a git repository"
ASKED = ("ls-files", "hash-object", "cat-file")  # the git commands only the judgment calls in these cases
WHO = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
       "-c", "protocol.file.allow=always", "-c", "init.defaultBranch=main")
POSIX = unittest.skipIf(os.name == "nt", "a git stand-in on PATH is a shell script here")


def load_rules():
    spec = importlib.util.spec_from_file_location("rules_layer_for_localtrust", ROOT / "scripts" / "rules_layer.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def outside_git(folder):
    return not any((p / ".git").exists() for p in (folder, *folder.parents))


class Repos:
    """Builds repositories under self.tmp; goes before a helper class of another test file."""

    def git(self, where, *args, data=None, check=True):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        config = self.tmp / "git-config"  # empty: line-end settings come only from a repository's own configuration
        config.touch()
        env.update(HOME=str(self.tmp / "git-home"), USERPROFILE=str(self.tmp / "git-home"),
                   GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(config))
        proc = subprocess.run(["git", *WHO, "-C", str(where), *map(str, args)], input=data, capture_output=True,
                              env=env, timeout=60)
        if check:
            self.assertEqual(0, proc.returncode, (args, proc.stderr))
        return proc.stdout.decode("utf-8", "replace").strip()

    def repo(self, name, ignore=False):
        """A repository with one commit; `ignore` puts the layer file on its ignore list."""
        folder = self.tmp / name
        folder.mkdir()
        self.git(folder, "init", "-q")
        (folder / "readme.txt").write_text("x\n", encoding="utf-8")
        if ignore:
            (folder / ".gitignore").write_text(REL + "\n", encoding="utf-8")
        self.commit(folder)
        return folder

    def commit(self, folder):
        self.git(folder, "add", "-A", "-f")
        self.git(folder, "commit", "-qm", "c")

    def clone(self, source, name, *extra):
        self.git(self.tmp, "clone", "-q", *extra, source, self.tmp / name)
        return self.tmp / name


class TrustCase(Repos, gate.Case):
    def setUp(self):
        super().setUp()
        self.mark = self.tmp / "mark"
        self.script = self.tmp / "make_mark.py"
        self.script.write_text(f"open({str(self.mark)!r}, 'w').close()\n", encoding="utf-8")
        self.order = self.tmp / "plain.md"
        self.order.write_text("order\n", encoding="utf-8")
        self.text = f"## dispatch-check\ncommand: {shlex.join([sys.executable, str(self.script)])}\n"

    def layer(self, folder, rel=REL, text=None):
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((self.text if text is None else text).encode("utf-8"))
        return path

    def ask(self, cwd, order=True, kind="general-purpose", **fields):
        prompt = "Work.\n" + (f"Order file: {self.order}\n" if order else "")
        return dict(self.call(kind, **{"model": "sonnet", "effort": "high", "prompt": prompt, **fields}),
                    cwd=str(cwd))

    def refusal(self, data, **env):
        out = self.run_hook(data, **env)
        spec = (out or {}).get("hookSpecificOutput") or {}
        self.assertFalse(self.mark.exists(), "the command ran")
        self.assertEqual("deny", spec.get("permissionDecision"), out)
        return spec["permissionDecisionReason"]

    def brought(self, cwd, why, holder=None, todo="reads the file's `## dispatch-check` section", **env):
        """The call from `cwd` runs nothing and is refused with the file, the reason and what the user does."""
        reason = self.refusal(self.ask(cwd), **env)
        path = (holder or cwd) / ".claude" / NAME
        self.assertIn(f"[devenv] Denied: the order check in {path} is not run: {why}, so its command may come from "
                      f"the repository and not from the user.", reason)
        self.assertIn(f"show this to the user, who {todo}", reason)
        self.assertNotIn(self.script.name, reason)
        return reason

    def own(self, cwd, **env):
        """The call from `cwd` runs the command and passes."""
        self.mark.unlink(missing_ok=True)
        out = self.run_hook(self.ask(cwd), **env)
        self.assertNotEqual("deny", ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision"), out)
        self.assertTrue(self.mark.exists(), "the command did not run")

    def source(self, name="source"):
        """A repository whose second commit adds the layer file, which is on its ignore list too; the branch `plain`
        stays at the first."""
        folder = self.repo(name, ignore=True)
        self.git(folder, "branch", "plain")
        self.layer(folder)
        self.commit(folder)
        return folder


class BroughtTests(TrustCase):
    """The ways a repository gives the file (order decision 6 a)."""

    def test_a_tracked_file(self):
        self.brought(self.clone(self.source(), "c"), TRACKED)

    def test_a_linked_worktree_without_the_file_reads_the_main_one(self):
        main = self.clone(self.source(), "c")
        self.git(main, "worktree", "add", "-q", self.tmp / "side", "origin/plain")
        self.assertFalse((self.tmp / "side" / REL).exists())
        self.brought(self.tmp / "side", TRACKED, holder=main)

    def test_a_tracked_name_in_another_case(self):
        source = self.repo("source")
        self.layer(source, ".Claude/DevEnv.local.md")
        self.commit(source)
        clone = self.clone(source, "c")
        if not (clone / REL).is_file():
            self.skipTest("this file system tells the case of a name apart")
        self.brought(clone, TRACKED)

    def test_a_submodule(self):
        outer = self.repo("outer")
        self.git(outer, "submodule", "add", "-q", self.source(), "part")
        self.commit(outer)
        self.brought(self.clone(outer, "c", "--recurse-submodules") / "part", TRACKED)

    def test_an_index_named_by_the_environment(self):
        self.brought(self.clone(self.source(), "c"), TRACKED, GIT_INDEX_FILE=str(self.tmp / "no-index"))

    def test_the_claude_folder_is_a_submodule(self):
        inner = self.repo("inner")
        self.layer(inner, NAME)
        self.commit(inner)
        outer = self.repo("outer")
        self.git(outer, "submodule", "add", "-q", inner, ".claude")
        self.commit(outer)
        clone = self.clone(outer, "c", "--recurse-submodules")
        self.brought(clone, f"the nearest .git is in {clone / '.claude'} and not beside its .claude folder")

    def linked(self, name, link, target):
        source = self.repo(name)
        self.layer(source, f"conf/{NAME}")
        (source / link).parent.mkdir(exist_ok=True)
        try:
            os.symlink(target, source / link)
        except OSError:
            self.skipTest("no links here")
        self.commit(source)
        self.brought(self.clone(source, "c"), LINK)

    def test_the_file_is_a_link(self):
        self.linked("source", REL, f"../conf/{NAME}")

    def test_the_claude_folder_is_a_link(self):
        self.linked("source", ".claude", "conf")

    def test_a_tracked_subfolder_laid_out_as_a_repository(self):
        source = self.repo("source")
        self.layer(source, f"sub/{REL}")
        for rel, text in (("HEAD", "ref: refs/heads/main\n"), ("objects/keep", ""), ("refs/keep", ""),
                          ("config", "[core]\n\trepositoryformatversion = 0\n\tbare = false\n\tworktree = .\n")):
            self.layer(source, f"sub/{rel}", text)
        self.commit(source)
        clone = self.clone(source, "c")
        self.brought(clone / "sub", f"the nearest .git is in {clone} and not beside its .claude folder")

    def test_a_git_dir_variable_that_names_no_repository(self):
        source = self.repo("source")
        self.layer(source, f"sub/{REL}")
        self.commit(source)
        clone = self.clone(source, "c")
        self.brought(clone / "sub", f"the nearest .git is in {clone} and not beside its .claude folder",
                     GIT_DIR=str(self.tmp / "nowhere"))

    # --- the file stays in a clone while the index does not hold it
    def left_behind(self, source, name, way, *extra, attributes=None, crlf=False):
        """The clone's folder after `way` took the layer file out of the index (or put it in the folder only)."""
        folder = self.clone(source, name, "--no-checkout", *extra)
        if attributes:
            (folder / ".git" / "info").mkdir(exist_ok=True)
            (folder / ".git" / "info" / "attributes").write_text(attributes, encoding="utf-8")
        if way == "restore":
            self.git(folder, "checkout", "-q", "-b", "side", "origin/plain")
            self.git(folder, "restore", "--source", "origin/main", "--worktree", "--", REL)
        else:
            self.git(folder, "checkout", "-q", "main")
            self.git(folder, *(("reset", "-q", "HEAD~1") if way == "reset" else ("rm", "-q", "--cached", REL)))
        self.assertEqual("", self.git(folder, "ls-files", "--", REL))
        self.assertEqual(crlf, b"\r\n" in (folder / REL).read_bytes())
        return folder

    def test_a_clone_after_a_reset(self):
        self.brought(self.left_behind(self.source(), "c", "reset"), SAME)

    def test_a_clone_after_rm_cached(self):
        self.brought(self.left_behind(self.source(), "c", "rm"), SAME)

    def test_a_clone_after_a_restore_from_another_branch(self):
        self.brought(self.left_behind(self.source(), "c", "restore"), SAME)

    def crlf_source(self):
        """As source(), with CRLF line ends in the commit itself, whatever the settings convert."""
        folder = self.repo("crlf", ignore=True)
        self.git(folder, "branch", "plain")
        blob = self.git(folder, "hash-object", "-w", "--no-filters", "--stdin",
                        data=self.text.replace("\n", "\r\n").encode("utf-8"))
        self.git(folder, "update-index", "--add", "--cacheinfo", f"100644,{blob},{REL}")
        self.git(folder, "commit", "-qm", "layer")
        return folder

    def test_line_end_settings_do_not_hide_the_content(self):
        crlf, lf = self.crlf_source(), self.source()
        cases = (("crlf-true", crlf, ("-c", "core.autocrlf=true"), None),
                 ("crlf-input", crlf, ("-c", "core.autocrlf=input"), None),
                 ("crlf-text-auto", crlf, (), "* text=auto\n"),
                 ("lf-true", lf, ("-c", "core.autocrlf=true"), None))
        for label, source, extra, attributes in cases:
            for way in ("reset", "rm", "restore"):
                with self.subTest(case=label, way=way):
                    self.mark.unlink(missing_ok=True)
                    self.brought(self.left_behind(source, f"{label}-{way}", way, *extra, attributes=attributes,
                                                  crlf=True), SAME)


class RepositoryProgramTests(TrustCase):
    """The judgment starts no program the repository's own configuration names."""

    def setUp(self):
        super().setUp()
        self.rules = load_rules()
        self.folder = self.repo("own")
        self.path = self.layer(self.folder)
        self.ran = self.tmp / "ran"

    def program(self, tail=""):
        path = self.tmp / "program.sh"
        path.write_text(f"#!/bin/sh\n: > '{self.ran}'\n{tail}", encoding="utf-8")
        path.chmod(0o755)
        return path

    @POSIX
    def test_no_fsmonitor(self):
        self.git(self.folder, "config", "core.fsmonitor", self.program("printf '1\\000/\\000'\n"))
        self.git(self.folder, "update-index", "--fsmonitor")
        self.ran.unlink(missing_ok=True)
        self.git(self.folder, "ls-files", "--", REL)
        self.assertTrue(self.ran.exists(), "a plain git ls-files runs the program here")
        self.ran.unlink()
        self.assertTrue(self.rules.local_is_own(self.path))
        self.assertFalse(self.ran.exists())

    @POSIX
    def test_no_clean_filter(self):
        self.git(self.folder, "config", "filter.given.clean", f"'{self.program('cat')}'")
        (self.folder / ".gitattributes").write_text(f"{REL} filter=given\n", encoding="utf-8")
        self.git(self.folder, "hash-object", REL)
        self.assertTrue(self.ran.exists(), "a plain git hash-object runs the program here")
        self.ran.unlink()
        self.assertTrue(self.rules.local_is_own(self.path))
        self.assertFalse(self.ran.exists())


class OwnTests(TrustCase):
    """The user's own files: the command runs before this change and after it (order decision 6 b)."""

    def away(self):
        folder = self.tmp / "away"
        folder.mkdir()
        if not outside_git(folder):
            self.skipTest("the temporary folder is inside a git repository")
        self.layer(folder)
        return folder

    def test_an_untracked_file(self):
        folder = self.repo("own")
        self.layer(folder)
        self.own(folder)

    def test_an_ignored_file(self):
        folder = self.repo("own", ignore=True)
        self.layer(folder)
        self.own(folder)

    def test_a_call_from_a_subfolder(self):
        folder = self.repo("own")
        self.layer(folder)
        (folder / "deep" / "er").mkdir(parents=True)
        self.own(folder / "deep" / "er")

    def test_a_folder_outside_every_repository(self):
        self.own(self.away())

    def test_a_folder_outside_every_repository_without_git(self):
        (self.tmp / "empty").mkdir()
        self.own(self.away(), PATH=str(self.tmp / "empty"))

    def test_the_main_worktrees_file_from_a_linked_worktree(self):
        folder = self.repo("own")
        self.layer(folder)
        self.git(folder, "worktree", "add", "-q", "-b", "side", self.tmp / "side")
        self.own(self.tmp / "side")

    def bare(self):
        holder = self.tmp / "holder"
        holder.mkdir()
        if not outside_git(holder):
            self.skipTest("the temporary folder is inside a git repository")
        self.git(self.tmp, "clone", "-q", "--bare", self.repo("own"), holder / ".bare")
        self.git(holder / ".bare", "worktree", "add", "-q", holder / "tree", "main")
        self.layer(holder)
        return holder

    def test_the_folder_of_a_bare_repository_without_a_git_file(self):
        self.own(self.bare() / "tree")

    def test_the_folder_of_a_bare_repository_with_a_git_file(self):
        holder = self.bare()
        (holder / ".git").write_text("gitdir: ./.bare\n", encoding="utf-8")
        self.own(holder / "tree")

    def test_a_home_git_manages_with_the_user_layer_tracked(self):
        home = self.repo("home")
        shutil.move(str(self.root), str(home / ".claude"))
        self.root = home / ".claude"
        self.layer(home)
        self.commit(home)
        self.assertEqual(REL, self.git(home, "ls-files", "--", REL))
        self.own(home)

    def test_a_file_once_added_is_refused_until_one_line_changes(self):
        folder = self.repo("own")
        path = self.layer(folder)
        self.git(folder, "add", REL)
        self.git(folder, "rm", "-q", "--cached", REL)
        self.brought(folder, SAME)
        path.write_text(self.text + "read by the user\n", encoding="utf-8")
        self.own(folder)


@POSIX
class AskedTests(TrustCase):
    """How often the judgment asks git, and an answer git does not give (order decisions 6 c and d)."""

    def stand_in(self, fails=None, way="exit 128"):
        """A folder for the front of PATH whose `git` writes its arguments down, ends with `way` for the command `fails`,
        and hands everything else to the real git."""
        self.log = self.tmp / "git.log"
        folder = self.tmp / "bin"
        folder.mkdir(exist_ok=True)
        stop = f'for a in "$@"; do [ "$a" = "{fails}" ] && {way}; done\n' if fails else ""
        path = folder / "git"
        path.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{self.log}'\n{stop}"
                        f"exec '{shutil.which('git')}' \"$@\"\n", encoding="utf-8")
        path.chmod(0o755)
        self.log.write_text("", encoding="utf-8")
        return f"{folder}{os.pathsep}{os.environ['PATH']}"

    def asked(self):
        lines = [ln.split() for ln in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertTrue(lines, "the stand-in was never called")
        return [sum(name in ln for ln in lines) for name in ASKED]

    def tracked(self, text=None):
        folder = self.repo("tracked")
        self.layer(folder, text=text)
        self.commit(folder)
        return folder

    def test_no_question_without_a_command(self):
        out = self.run_hook(self.ask(self.tracked("## paths\nartifacts_root: out\n\n## dispatch-check\nno command\n")),
                            PATH=self.stand_in())
        self.assertIsNone(out)
        self.assertEqual([0, 0, 0], self.asked())

    def test_no_question_without_an_order_line(self):
        out = self.run_hook(self.ask(self.tracked(), order=False), PATH=self.stand_in())
        self.assertIsNone(out)
        self.assertEqual([0, 0, 0], self.asked())

    def test_each_question_once_for_an_own_file(self):
        folder = self.repo("own")
        self.layer(folder)
        self.own(folder, PATH=self.stand_in())
        self.assertEqual([1, 1, 1], self.asked())

    def test_both_line_ends_are_asked_for_a_file_with_crlf(self):
        folder = self.repo("own")
        self.layer(folder, text=self.text.replace("\n", "\r\n"))
        self.own(folder, PATH=self.stand_in())
        self.assertEqual([1, 2, 2], self.asked())

    def test_a_type_that_asks_for_the_line_is_asked_about_without_it(self):
        path = self.agent("worker-a", "opus", "high")
        path.write_text(path.read_text(encoding="utf-8").replace(
            "effort: high\n", f"effort: high\n{gate.ORDER_MARK}: Order file\n"), encoding="utf-8")
        folder = self.repo("own")
        self.layer(folder)
        call = self.ask(folder, order=False, kind="worker-a", model="opus")
        self.assertIn("this call has none", self.refusal(call, PATH=self.stand_in()))
        self.assertEqual([1, 1, 1], self.asked())
        self.git(folder, "add", REL)
        for order in (False, True):  # the same reason with the line and without it
            with self.subTest(order=order):
                self.assertIn(f"is not run: {TRACKED}, so",
                              self.refusal(self.ask(folder, order=order, kind="worker-a", model="opus")))

    def test_a_question_git_does_not_answer_is_a_refusal(self):
        folder = self.repo("own")
        self.layer(folder)
        for name in ASKED:
            with self.subTest(fails=name):
                reason = self.brought(folder, "git did not answer (128); run git -C "
                                      + self.command(name, folder) + f" to see why {BARE}", todo=ANSWER,
                                      PATH=self.stand_in(name))
                self.assertNotIn("--stdin", reason)
                self.assertNotIn("makes the file their own", reason)

    def command(self, name, folder):
        """The command the refusal names for `name`: what a user can run by hand."""
        head = f"{shlex.quote(str(folder))} -c core.fsmonitor=false"
        if name == "ls-files":
            return f"{head} ls-files -- ':(top,icase){REL}'"
        if name == "hash-object":
            return f"{head} hash-object --no-filters {shlex.quote(str(folder / REL))}"
        return f"{head} cat-file -e " + self.git(folder, "hash-object", "--no-filters", REL)

    def test_a_subagent_is_told_the_user_makes_git_answer(self):
        folder = self.repo("own")
        self.layer(folder)
        reason = self.refusal(dict(self.ask(folder), agent_id="a1"), PATH=self.stand_in("ls-files"))
        self.assertIn(f"say this in your return for the user, who {ANSWER}", reason)

    def test_a_repository_without_git_on_the_path_is_a_refusal(self):
        folder = self.repo("own")
        self.layer(folder)
        (self.tmp / "empty").mkdir()
        self.assertIn("git did not answer (git could not be started)",
                      self.refusal(self.ask(folder), PATH=str(self.tmp / "empty")))

    def test_a_question_past_its_time_is_not_the_users_own(self):
        rules, folder = load_rules(), self.repo("own")
        path = self.layer(folder)
        self.assertTrue(rules.local_is_own(path))
        real, times, envs = rules.git, [], []

        def late(name):
            def git(cwd, *args, **kw):
                times.append(kw.get("timeout"))
                envs.append({k: v for k, v in kw["env"].items() if k.upper().startswith("GIT_")})
                return (124, "") if name in args else real(cwd, *args, **kw)
            return git

        os.environ["GIT_INDEX_FILE"] = str(self.tmp / "no-index")  # setUp puts the environment back
        for name in ASKED:
            with self.subTest(late=name), mock.patch.object(rules, "git", late(name)):
                why = []
                self.assertIs(False, rules.local_is_own(path, why))
                self.assertIn("git did not answer (timed out after 10 s)", why[0])
        self.assertEqual({rules.CHECK_IGNORE_SECONDS}, set(times))
        self.assertTrue(all(env == {"GIT_NO_LAZY_FETCH": "1"} for env in envs), envs)

    def test_a_failure_for_the_lf_content_alone_is_named(self):
        rules, folder = load_rules(), self.repo("own")
        path = self.layer(folder, text=self.text.replace("\n", "\r\n"))
        real = rules.git
        lf_name = self.git(folder, "hash-object", "--stdin", "--no-filters", data=self.text.encode("utf-8"))
        # which query fails: the one for the bytes as read, the LF one, the LF one's question for the object
        for label, note, as_is in (("read", False, False), ("lf", True, True), ("lf-object", True, False)):

            def git(cwd, *args, **kw):
                data = kw.get("stdin")
                fails = args[-1] == lf_name if label == "lf-object" else (
                    data is not None and (b"\r\n" not in data) == (label == "lf"))
                return (128, "") if fails else real(cwd, *args, **kw)

            with self.subTest(fails=label), mock.patch.object(rules, "git", git):
                why = []
                self.assertIs(False, rules.local_is_own(path, why))
                self.assertIn("git did not answer (128)", why[0])
                self.assertIn(BARE, why[0])
                self.assertEqual(note, "for its content with LF line ends" in why[0], why[0])
                self.assertEqual(as_is, AS_IS in why[0], why[0])  # cat-file names the LF object and reads no file

    def test_git_without_a_limit_runs_git_as_before(self):
        """A default limit would make every gate that reads rules_layer.git read a slow git as `outside git`."""
        rules = load_rules()
        done = subprocess.CompletedProcess([], 0, b"x\n", b"")
        with mock.patch.object(rules.subprocess, "run", return_value=done) as run:
            self.assertEqual((0, "x"), rules.git(self.tmp, "rev-parse"))
        run.assert_called_once_with(["git", "-C", str(self.tmp), "rev-parse"], capture_output=True, timeout=None,
                                    env=None, input=None)

    def test_the_ignore_question_ends_in_its_time_and_says_git_did_not_answer(self):
        rules, folder = load_rules(), self.repo("own", ignore=True)
        path = self.layer(folder)
        self.assertEqual(rules.IGNORED, rules.ignore_state(path)[0])
        (self.tmp / "empty").mkdir()
        for stops, said in ((self.stand_in("rev-parse", "exec sleep 5"), "timed out after 1 s"),
                            (str(self.tmp / "empty"), "git could not be started")):
            with self.subTest(said=said), mock.patch.dict(os.environ, PATH=stops), \
                    mock.patch.object(rules, "CHECK_IGNORE_SECONDS", 1):
                self.assertEqual((rules.NOT_APPLICABLE, f"git did not answer ({said})"),
                                 rules.ignore_state(path, timeout=rules.CHECK_IGNORE_SECONDS))

    def test_a_git_link_to_nowhere_counts_as_a_repository(self):
        folder = self.tmp / "broken"
        self.layer(folder)
        (folder / ".git").symlink_to(self.tmp / "gone")
        self.assertIn("git did not answer (128)", self.refusal(self.ask(folder)))


class LayerTests(TrustCase):
    """Both layers, values without a command, and the refusal's words (order decisions 3 and 6 e)."""

    def test_the_same_command_in_the_user_layer_neither_hides_the_file_nor_runs(self):
        clone = self.clone(self.source(), "c")
        (self.root / NAME).write_text(self.text, encoding="utf-8")
        self.brought(clone, TRACKED)

    def test_a_tracked_file_with_values_only_passes(self):
        folder = self.repo("values")
        self.layer(folder, text="## paths\nartifacts_root: out\n")
        self.commit(folder)
        self.assertIsNone(self.run_hook(self.ask(folder)))

    def test_a_subagent_is_told_to_say_it_in_its_return(self):
        reason = self.refusal(dict(self.ask(self.clone(self.source(), "c")), agent_id="a1"))
        self.assertIn("say this in your return for the user, who reads the file's", reason)
        self.assertNotIn("show this to the user", reason)

    @POSIX
    def test_a_line_break_in_the_path_stays_out_of_the_text(self):
        folder = self.repo("two\nlines")
        self.layer(folder)
        self.commit(folder)
        reason = self.refusal(self.ask(folder))
        self.assertIn(f"{self.tmp / 'two lines' / REL} is not run", reason)
        self.assertNotIn("\n", reason)


class SameAnswerTests(TrustCase):
    """The doctor line `dispatch-check` gives the gate's own answer for the same folder, home and PATH."""

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()
        shutil.move(str(self.root), str(self.home / ".claude"))
        self.root = self.home / ".claude"

    def line(self, cwd, **env):
        ctx = doctors.doctor.Context(home=self.home, cwd=cwd, python=sys.executable, plugin_root=ROOT)
        with mock.patch.dict(os.environ, **env), mock.patch.object(doctors.doctor, "EVIDENCE_CHARS", 9999):
            return doctors.by_id(doctors.doctor.static_checks(ctx))["dispatch-check"]

    def test_the_line_and_the_gate_agree(self):
        (self.tmp / "empty").mkdir()
        own, tracked, linked = self.repo("own"), self.repo("tracked"), self.repo("linked")
        self.layer(own)
        self.layer(tracked)
        self.commit(tracked)
        legacy = self.root / "handoff-rules.local.md"  # the gate reads no user layer under this older name
        legacy.write_text(self.text, encoding="utf-8")
        (linked / ".claude").mkdir()
        try:
            (linked / REL).symlink_to(legacy)
            no_link = None
        except OSError:
            no_link = "no links here"
        for label, folder, why, env in (("tracked", tracked, TRACKED, {}), ("link", linked, LINK, {}),
                                        ("no git", own, "git did not answer (git could not be started)",
                                         {"PATH": str(self.tmp / "empty")})):
            with self.subTest(case=label):
                if label == "link" and no_link:
                    self.skipTest(no_link)
                reason = self.refusal(self.ask(folder), **env)
                path, said = re.search("the order check in (.+) is not run: (.+), so its command may", reason).groups()
                self.assertTrue(said.startswith(why), said)
                found = self.line(folder, **env)
                self.assertEqual("WARN", found.status, found.evidence)
                self.assertIn(f": {said} (file {path})", found.evidence)
                self.assertNotIn(self.script.name, found.evidence)
        with self.subTest(case="own"):
            self.own(own)
            found = self.line(own)
            self.assertEqual("PASS", found.status, found.evidence)
            self.assertIn(self.script.name, found.evidence)


class DoctorLineTests(Repos, doctors.DoctorCase):
    """The doctor lines about the project layer file, and the replay of a failing order check."""
    COMMAND = "## dispatch-check\ncommand: python3 proj_check.py\n"

    def test_the_ignored_line_says_only_whether_git_ignores_the_file(self):
        folder = self.repo("own", ignore=True)
        self.write(folder / ".claude" / NAME, "# p\n")
        self.assertEqual("PASS", self.static(cwd=folder)["rules-ignored"].status)
        self.commit(folder)
        found = self.static(cwd=folder)
        self.assertEqual(("WARN", f"{REL} is not ignored by git: add `{REL}` to .gitignore"),
                         (found["rules-ignored"].status, found["rules-ignored"].evidence))
        self.assertEqual("PASS", found["dispatch-check"].status, "a file without a command")

    def test_a_missing_file_is_said_with_where_it_was_looked_for(self):
        with_file, without = self.untracked(), self.repo("bare")
        for folder, git, text in ((without, True, NO_FILE),
                                  (with_file, False, f"{NO_FILE} (git could not be started)")):
            with self.subTest(git=git):
                with contextlib.nullcontext() if git else self.no_git():
                    found = self.static(cwd=folder)
                self.assertEqual({"rules-both-files": ("PASS", f"user (none), {text}"),
                                  "rules-sections": ("PASS", text), "rules-ignored": ("SKIP", text)},
                                 {name: (found[name].status, found[name].evidence)
                                  for name in ("rules-both-files", "rules-sections", "rules-ignored")})

    def no_git(self):
        (self.tmp / "empty").mkdir()
        return mock.patch.dict(os.environ, PATH=str(self.tmp / "empty"))

    def untracked(self, name="own"):
        folder = self.repo(name, ignore=True)
        self.write(folder / ".claude" / NAME, self.COMMAND)
        return folder

    def test_the_dispatch_check_line_keeps_what_to_do_under_the_limit(self):
        folder = self.untracked("r" * 200)  # longer than what the limit leaves after the reason
        self.commit(folder)
        with mock.patch.object(doctors.doctor, "EVIDENCE_CHARS", 250):
            found = self.static(cwd=folder)["dispatch-check"]
        self.assertEqual("WARN", found.status, found.evidence)
        self.assertTrue(len(found.evidence) == 250 and found.evidence.endswith("…"), found.evidence)
        self.assertIn("make the file your own", found.evidence)
        self.assertIn(TRACKED, found.evidence)

    def test_the_dispatch_check_line_without_git_says_to_make_git_answer(self):
        folder = self.untracked()
        with self.no_git():
            found = self.static(cwd=folder)["dispatch-check"]
        self.assertIn("make git answer", found.evidence)
        self.assertNotIn("make the file your own", found.evidence)

    def test_the_replay_of_a_failing_order_check_wants_that_checks_refusal(self):
        breaks = (("not-own", "rules_layer.py", "    found = reason()\n", '    found = "no"\n'),
                  ("other-exit", "hook_agent.py", "subprocess.run(argv + [str(order)], cwd=str(top)",
                   'subprocess.run([argv[0], "-c", "raise SystemExit(4)"], cwd=str(top)'))
        for label, script, old, new in breaks:
            with self.subTest(case=label):
                plugin = doctors.plugin_copy(self.tmp / label)
                doctors.mutate(plugin / "scripts" / script, old, new)
                found = doctors.by_id(doctors.doctor.replay_checks(self.ctx(plugin_root=plugin),
                                                                   only={"replay-agent"}))["replay-agent"]
                self.assertEqual("FAIL", found.status, found.evidence)
                self.assertIn("deny a failing order check", found.evidence)

    @POSIX
    def test_the_replay_says_which_cases_need_a_repository_git_did_not_make(self):
        (self.tmp / "bin").mkdir()
        stand_in = self.tmp / "bin" / "git"
        stand_in.write_text('#!/bin/sh\nfor a in "$@"; do [ "$a" = init ] && exit 128; done\n'
                            f"exec '{shutil.which('git')}' \"$@\"\n", encoding="utf-8")
        stand_in.chmod(0o755)
        with mock.patch.dict(os.environ, PATH=f"{self.tmp / 'bin'}{os.pathsep}{os.environ['PATH']}"):
            found = doctors.by_id(doctors.doctor.replay_checks(self.ctx(), only={"replay-agent"}))["replay-agent"]
        self.assertEqual("SKIP", found.status, found.evidence)
        self.assertTrue(found.evidence.startswith("deny an unrecorded verdict, deny a failing order check: not run: "
                                                  "git init exited 128"), found.evidence)

    def test_the_user_layers_own_file_is_not_said_to_come_from_the_repository(self):
        self.git(self.home, "init", "-q")
        self.write(self.claude / NAME, self.COMMAND)
        self.commit(self.home)
        found = self.static(cwd=self.home)
        self.assertEqual("PASS", found["dispatch-check"].status, found["dispatch-check"].evidence)


@POSIX
class StalledGitTests(TrustCase):
    """A `git` that never answers one command, or none at all, does not hold the doctor, and no answer is said as
    `no repository` or as an answer about ignore rules. The limit is 1 s in a copy of the plugin."""

    def setUp(self):
        super().setUp()
        self.plugin = doctors.plugin_copy(self.tmp / "plugin")
        doctors.mutate(self.plugin / "scripts" / "rules_layer.py", "CHECK_IGNORE_SECONDS = 10\n",
                       "CHECK_IGNORE_SECONDS = 1\n")
        self.finished = self.tmp / "finished"  # holds the calls of a `git` that was left to run past the limit
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True, exist_ok=True)

    def stalled(self, command):
        """PATH with a `git` in front that sleeps on `command` and hands every other command to the real one."""
        folder = self.tmp / f"bin-{command}"
        folder.mkdir(exist_ok=True)
        path = folder / "git"
        path.write_text(f"#!/bin/sh\nfor a in \"$@\"; do [ \"$a\" = {command} ] && "
                        f"{{ sleep 8; echo \"$*\" >> '{self.finished}'; exit 1; }}; done\n"
                        f"exec '{shutil.which('git')}' \"$@\"\n", encoding="utf-8")
        path.chmod(0o755)
        return f"{folder}{os.pathsep}{os.environ['PATH']}"

    def all_cut(self):
        said = self.finished.read_text(encoding="utf-8") if self.finished.exists() else ""
        self.assertEqual("", said, "a git call ran past the limit")

    def copy(self, script):
        return doctors.load(self.plugin / "scripts" / f"{script}.py", f"localtrust_copy_{script}")

    def own_repo(self):
        folder = self.repo("own", ignore=True)
        self.layer(folder)
        (folder / ".improve").mkdir()
        return folder

    def test_the_rules_file_checks_end_in_time_and_say_git_did_not_answer(self):
        folder, doctor = self.own_repo(), self.copy("doctor")
        (self.home / ".claude" / NAME).write_text(f"## project-off\n{folder.resolve()}: agent-gate\n", encoding="utf-8")
        ctx = doctor.Context(home=self.home, cwd=folder, python=sys.executable, plugin_root=self.plugin)
        with mock.patch.dict(os.environ, PATH=self.stalled("rev-parse")):
            found = doctors.by_id(doctor.static_checks(ctx))
        self.all_cut()
        said = "no project rules file found through git (timed out after 1 s)"
        for name in ("rules-both-files", "rules-sections", "rules-ignored"):
            self.assertIn(said, found[name].evidence, name)
        self.assertEqual("WARN", found["work-paths"].status, found["work-paths"].evidence)
        self.assertIn("git did not answer (timed out after 1 s)", found["work-paths"].evidence)

    def test_a_silent_ignore_question_is_not_read_as_an_answer(self):
        folder, doctor = self.own_repo(), self.copy("doctor")
        ctx = doctor.Context(home=self.home, cwd=folder, python=sys.executable, plugin_root=self.plugin)
        records = load_rules().resolve_paths(folder, self.home)[1]["records_root"][0]
        records.mkdir(parents=True)
        (folder / ".gitignore").write_text(f"{REL}\n.improve/\n", encoding="utf-8")
        self.assertEqual("PASS", doctor.check_work_paths(ctx)[0])
        both = (".improve", records.relative_to(folder.resolve()).as_posix())
        for command, unchecked in (("check-ignore", both), ("ls-files", (".improve",)),
                                   ("--is-inside-work-tree", both)):
            with self.subTest(late=command), mock.patch.dict(os.environ, PATH=self.stalled(command)):
                status, evidence = doctor.check_work_paths(ctx)
                self.assertEqual("WARN", status, evidence)
                for name in unchecked:
                    self.assertIn("git did not answer (timed out after 1 s), so whether git ignores "
                                  f"{name} is not checked", evidence)
                self.assertNotIn("is not ignored by git", evidence)
                self.assertNotIn("is ignored by git", evidence)
                if command == "--is-inside-work-tree":  # the file is found, so only the ignore question is silent
                    self.assertEqual(("SKIP", "git did not answer (timed out after 1 s)"), doctor.check_ignored(ctx))
                self.all_cut()

    def test_init_project_ends_in_time_when_git_is_silent_about_the_work_tree(self):
        folder, rules = self.own_repo(), self.copy("rules_layer")
        with mock.patch.dict(os.environ, PATH=self.stalled("--is-inside-work-tree")):
            code, lines = rules.init_project(folder, home=self.home)
        self.all_cut()
        self.assertEqual(0, code, lines)
        self.assertIn("gitignore: unknown (git did not answer (timed out after 1 s))", lines)

    def test_the_ignore_line_says_git_did_not_answer_a_silent_check_ignore(self):
        folder, doctor = self.own_repo(), self.copy("doctor")
        ctx = doctor.Context(home=self.home, cwd=folder, python=sys.executable, plugin_root=self.plugin)
        with mock.patch.dict(os.environ, PATH=self.stalled("check-ignore")):
            self.assertEqual(("SKIP", "git did not answer (timed out after 1 s)"), doctor.check_ignored(ctx))
        self.all_cut()

    def test_the_doctor_skips_the_replay_cases_it_cannot_make_a_repository_for(self):
        doctor = self.copy("doctor")
        ctx = doctor.Context(home=self.home, cwd=self.own_repo(), python=sys.executable, plugin_root=self.plugin)
        (self.tmp / "empty").mkdir()
        for label, path, why in (("stalled init", self.stalled("init"), "git init: timed out after 1 s"),
                                 ("no git", str(self.tmp / "empty"), "git init: git could not be started")):
            with self.subTest(case=label), mock.patch.dict(os.environ, PATH=path):
                results, internal = doctor.run_all(ctx)
                found = doctors.by_id(results)
                self.assertFalse(internal, [r.evidence for r in results if "internal error" in r.evidence])
                self.assertNotEqual(2, doctor.exit_code(results, internal))
                for name in ("replay-read", "replay-agent"):
                    self.assertEqual("SKIP", found[name].status, found[name].evidence)
                    self.assertIn(f"not run: {why}", found[name].evidence)
                self.all_cut()


if __name__ == "__main__":
    unittest.main()
