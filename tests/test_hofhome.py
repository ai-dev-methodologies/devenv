"""The fixed handoff folder of a project: <main worktree>/.devenv-handoff/ (sessions/, history.md, results/).

In a git repository a new handoff, the history file and the saved results go to that folder, and git must ignore it:
while it is refused, handoff_state.py --carry and --append-history write nothing, the checker fails a handoff file in
it (handoff-folder) and a resume of such a file says `continue: no (handoff folder refused: <reason>)`. Outside git
the older folder ~/.claude/handoffs/ is used as before (state `home`). The older files there stay readable.

Every test uses a temporary HOME and temporary repositories only; the real ~/.claude is never read or written.
Expected paths and history lines are built here with pathlib and hashlib, not with the scripts' own helpers.
"""
import errno
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
STATE_SCRIPT = SCRIPTS / "handoff_state.py"
CHECKER = SCRIPTS / "check_handoff.py"
STATE_FIXTURE = ROOT / "tests" / "fixtures" / "state" / "handoff_valid.md"
VALID = ROOT / "tests" / "fixtures" / "check" / "valid.md"
VALID_TOPLEVEL = "**Toplevel:** /home/u/sample-project"
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
IGNORE_LINE = "/.devenv-handoff/"
FIX_LINE = "  add the line /.devenv-handoff/ to .gitignore"
PLACE = ".devenv-handoff"
SID = "00000000-0000-4000-8000-0000000000a1"
DAY = date.today()


def day(back=0):
    return (DAY - timedelta(days=back)).isoformat()


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def digest(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


def carry_line(kind, text, when=None):
    """A history line that handoff_state.carry_rows reads as valid: date, key (kind + 8 hex of sha1), kind, text."""
    sep = " " + chr(0xB7) + " "
    return sep.join((when or day(5), f"{kind}-{digest(text)}", kind, text))


def tail_record(path):
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return json.loads(lines[-1])


class HofCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.handoffs = self.home / ".claude" / "handoffs"
        self.handoffs.mkdir(parents=True)
        self.repo = self.tmp / "repo"
        self.log = self.tmp / "runs.jsonl"

    # --- helpers -----------------------------------------------------------
    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if k not in (
            "HANDOFF_CHECKER", "HANDOFF_LOG", "CLAUDE_CODE_SESSION_ID", "HANDOFF_CALLER")}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8", HANDOFF_LOG=str(self.log))
        env.update(extra)
        return env

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *GIT_ID, "-C", str(cwd or self.repo), *args], capture_output=True, text=True,
                              encoding="utf-8", env=self.env(), check=True).stdout.strip()

    def make_repo(self, folder=None):
        folder = folder or self.repo
        folder.mkdir(parents=True, exist_ok=True)
        self.git("init", "-q", "-b", "main", cwd=folder)
        (folder / "a.txt").write_text("a\n", encoding="utf-8")
        self.git("add", "a.txt", cwd=folder)
        self.git("commit", "-q", "-m", "init", cwd=folder)
        return folder

    def ignore(self, line=IGNORE_LINE, repo=None):
        exclude = (repo or self.repo) / ".git" / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with exclude.open("a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")

    def plain(self, name="plain"):
        """A folder with no .git in it or above it (checked, never skipped)."""
        folder = self.tmp / name
        folder.mkdir()
        for one in [folder] + list(folder.parents):
            self.assertFalse(os.path.lexists(str(one / ".git")), f"{one} holds .git: the test needs a folder outside git")
        return folder

    def place(self, repo=None):
        return (repo or self.repo) / PLACE

    def sessions(self, repo=None):
        folder = self.place(repo) / "sessions"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def old_history(self, project):
        return self.handoffs / "history" / f"{Path(project).name}-{digest(project.as_posix())}.md"

    def valid_text(self, toplevel, session=None):
        """tests/fixtures/check/valid.md with its Toplevel line replaced (and a Session line when given)."""
        text = VALID.read_text(encoding="utf-8")
        self.assertIn(VALID_TOPLEVEL, text)
        text = text.replace(VALID_TOPLEVEL, f"**Toplevel:** {toplevel}", 1)
        if session is not None:
            text = text.replace("**Continues:** none", f"**Continues:** none\n**Session:** {session}", 1)
        return text

    def handoff_text(self, toplevel):
        text = STATE_FIXTURE.read_text(encoding="utf-8")
        return text.replace("@@TOPLEVEL@@", str(toplevel)).replace("@@BRANCH@@", "main").replace("@@HEAD@@", "none")

    def put(self, folder, name, text, mtime=None):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_bytes(text.encode("utf-8"))
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def run_state(self, *args, cwd=None, stdin=None, **extra):
        return subprocess.run([sys.executable, str(STATE_SCRIPT), str(cwd or self.repo), *args],
                              input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=self.env(**extra), cwd=str(self.tmp))

    def run_checker(self, path, **extra):
        return subprocess.run([sys.executable, str(CHECKER), str(path)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=self.env(**extra), cwd=str(self.tmp))

    def devenv_state(self):
        return load(SCRIPTS / "devenv_state.py", "devenv_state_hofhome")

    def handoff_state(self):
        """handoff_state.py loaded in this process with HOME set to the temporary home."""
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            return load(STATE_SCRIPT, "handoff_state_hofhome")

    def carry_text(self, toplevel, items, history=None, continues=None):
        parts = ["# Handoff", "", f"**Toplevel:** {toplevel}"]
        if continues is not None:
            parts.append(f"**Continues:** {continues}")
        parts += ["", "## Session State", "- branch: main", "", "---", "", "## What Did NOT Work (and why)", ""]
        if history is not None:
            parts.append(f"History: {history} {chr(0xB7)} {len(items)} entries")
        parts += list(items) + ["", "---", "", "## Open Work", "- keep this line", ""]
        return "\n".join(parts)

    @staticmethod
    def chosen(proc):
        found = [ln[len("handoff: "):] for ln in proc.stdout.splitlines() if ln.startswith("handoff: ")]
        return found[0] if found else None

    @staticmethod
    def continue_line(proc):
        found = [ln for ln in proc.stdout.splitlines() if ln.startswith("continue: ")]
        return found[0] if found else None


class PlaceTests(HofCase):
    def test_the_place_is_the_main_worktrees_dot_devenv_handoff_from_every_cwd(self):
        self.make_repo()
        (self.repo / "sub").mkdir()
        wt = self.tmp / "wt"
        self.git("worktree", "add", "-q", "-b", "side", str(wt))
        ds = self.devenv_state()
        for cwd in (self.repo, self.repo / "sub", wt):
            with self.subTest(cwd=cwd.name):
                got = ds.handoff_place(str(cwd))
                self.assertEqual(Path(got["place"]).resolve(), self.place().resolve())
                self.assertEqual(Path(got["project"]).resolve(), self.repo.resolve())
        self.assertEqual(ds.place_path(str(self.repo)), self.place())

    def test_the_place_is_ok_only_when_git_ignores_all_three_paths(self):
        ds = self.devenv_state()
        cases = (("none", None, None), ("gitignore", ".gitignore", IGNORE_LINE), ("exclude", "exclude", IGNORE_LINE),
                 ("unanchored name", ".gitignore", PLACE), ("sessions only", ".gitignore", f"/{PLACE}/sessions/"))
        want = {"none": ("refused", "not ignored"), "gitignore": ("ok", None), "exclude": ("ok", None),
                "unanchored name": ("ok", None), "sessions only": ("refused", "not ignored")}
        for n, (label, where, line) in enumerate(cases):
            with self.subTest(label):
                repo = self.make_repo(self.tmp / f"r{n}")
                if where == ".gitignore":
                    (repo / ".gitignore").write_text(line + "\n", encoding="utf-8")
                elif where == "exclude":
                    self.ignore(line, repo=repo)
                got = ds.handoff_place(str(repo))
                self.assertEqual((got["state"], got["reason"]), want[label])
                if label == "exclude":
                    wt = self.tmp / f"wt{n}"
                    self.git("worktree", "add", "-q", "-b", "side", str(wt), cwd=repo)
                    got = ds.handoff_place(str(wt))
                    self.assertEqual((got["state"], got["reason"]), ("ok", None))

    def test_a_tracked_file_in_the_folder_refuses_even_when_the_folder_is_ignored(self):
        self.make_repo()
        self.ignore()
        tracked = self.place() / "history.md"
        tracked.parent.mkdir(parents=True)
        tracked.write_text("x\n", encoding="utf-8")
        self.git("add", "-f", f"{PLACE}/history.md")
        ds = self.devenv_state()
        got = ds.handoff_place(str(self.repo))
        self.assertEqual((got["state"], got["reason"]), ("refused", "tracked files"))
        self.git("rm", "-q", "--cached", f"{PLACE}/history.md")
        got = ds.handoff_place(str(self.repo))
        self.assertEqual((got["state"], got["reason"]), ("ok", None))

    def test_a_folder_git_cannot_vouch_for_is_refused_and_outside_git_the_home_folder_stays(self):
        ds = self.devenv_state()
        # (a) outside git: the home folder, not a refusal
        plain = self.plain()
        got = ds.handoff_place(str(plain))
        self.assertEqual((got["state"], got["reason"]), ("home", "not a git repository"))
        # (b) a link that leads out of the project, ignored or not
        self.make_repo()
        self.ignore()
        outside = self.tmp / "outside"
        outside.mkdir()
        self.place().symlink_to(outside, target_is_directory=True)
        got = ds.handoff_place(str(self.repo))
        self.assertEqual((got["state"], got["reason"]), ("refused", "unsafe link"))
        # (c) the folder of a linked worktree is not the fixed place
        repo2 = self.make_repo(self.tmp / "repo2")
        self.ignore(repo=repo2)
        wt = self.tmp / "wt"
        self.git("worktree", "add", "-q", "-b", "side", str(wt), cwd=repo2)
        inner = wt / PLACE
        inner.mkdir(parents=True)
        got = ds.handoff_place(str(inner))
        self.assertEqual((got["state"], got["reason"]), ("refused", "not the fixed place"))
        # (d) a check-ignore call that times out
        real = subprocess.run
        timeouts = []

        def slow_check(args, *rest, **kw):
            timeouts.append(kw.get("timeout"))
            if "check-ignore" in args:
                raise subprocess.TimeoutExpired(args, 10)
            return real(args, *rest, **kw)

        with mock.patch.object(subprocess, "run", slow_check):
            got = ds.handoff_place(str(repo2))
        self.assertEqual((got["state"], got["reason"]), ("refused", "git check failed"))
        # (e) a repository whose git cannot run is refused, never `home`
        def broken(args, *rest, **kw):
            timeouts.append(kw.get("timeout"))
            raise OSError("git is gone")

        def stuck_rev_parse(args, *rest, **kw):
            timeouts.append(kw.get("timeout"))
            if "rev-parse" in args:
                raise subprocess.TimeoutExpired(args, 10)
            return real(args, *rest, **kw)

        for fake in (broken, stuck_rev_parse):
            with self.subTest(fake.__name__), mock.patch.object(subprocess, "run", fake):
                got = ds.handoff_place(str(repo2))
            self.assertEqual((got["state"], got["reason"]), ("refused", "git check failed"))

        def counted(args, *rest, **kw):
            timeouts.append(kw.get("timeout"))
            return real(args, *rest, **kw)

        with mock.patch.object(subprocess, "run", counted):
            got = ds.handoff_place(str(repo2))
        self.assertEqual((got["state"], got["reason"]), ("ok", None))
        self.assertGreaterEqual(len(timeouts), 7 + 3)
        self.assertEqual(set(timeouts), {10}, timeouts)
        # (f) a linked worktree whose git-dir and common-dir cannot be asked is refused, not its own project
        def stuck_common_dir(args, *rest, **kw):
            if "--git-common-dir" in args:
                raise subprocess.TimeoutExpired(args, 10)
            return real(args, *rest, **kw)

        with mock.patch.object(subprocess, "run", stuck_common_dir):
            got = ds.handoff_place(str(wt))
        self.assertEqual((got["state"], got["reason"]), ("refused", "git check failed"))

        def old_git(args, *rest, **kw):  # a git without --path-format echoes the option back: three lines
            if "--path-format=absolute" in args:
                return subprocess.CompletedProcess(args, 0, "--path-format=absolute\n.git\n.git\n", "")
            if "--is-bare-repository" in args:  # never asked of a relative git-dir; answered here if it were
                return subprocess.CompletedProcess(args, 0, "false\n", "")
            return real(args, *rest, **kw)

        for cwd in (repo2, wt):
            with self.subTest(old_git=cwd.name), mock.patch.object(subprocess, "run", old_git):
                got = ds.handoff_place(str(cwd))
            self.assertEqual((got["state"], got["reason"]), ("refused", "git check failed"))

    def test_a_bare_repository_layout_uses_the_folder_of_its_own_worktree(self):
        self.make_repo()
        self.git("branch", "side")
        proj = self.tmp / "proj"
        proj.mkdir()
        bare = proj / ".bare"
        self.git("clone", "-q", "--bare", str(self.repo), str(bare), cwd=self.tmp)
        self.git("worktree", "add", "-q", "../main", "main", cwd=bare)
        self.git("worktree", "add", "-q", "../feat", "side", cwd=bare)
        (bare / "info").mkdir(exist_ok=True)
        with (bare / "info" / "exclude").open("a", encoding="utf-8") as f:
            f.write(IGNORE_LINE + "\n")
        main, feat = proj / "main", proj / "feat"
        ds = self.devenv_state()
        # (a) each worktree of a bare repository is its own project with its own folder
        for tree in (main, feat):
            with self.subTest(tree=tree.name):
                got = ds.handoff_place(str(tree))
                self.assertEqual((got["state"], got["reason"]), ("ok", None))
                self.assertEqual(Path(got["project"]).resolve(), tree.resolve())
                self.assertEqual(Path(got["place"]).resolve(), (tree / PLACE).resolve())
        # (b) the state block and the history file follow that project key
        lines = self.run_state(cwd=main).stdout.splitlines()
        self.assertIn(f"project key: {main}", lines)
        self.assertIn(f"handoff folder: {main / PLACE} (ok)", lines)
        line = f"{day()} {chr(0xB7)} k1 {chr(0xB7)} done {chr(0xB7)} /x\n"
        proc = self.run_state("--append-history", cwd=main, stdin=line)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((main / PLACE / "history.md").read_text(encoding="utf-8"), line)
        # (c) a resume there takes the file of that folder, and the checker passes it
        mine = self.put(main / PLACE / "sessions", f"{day()}-baremain-session.tmp", self.valid_text(main))
        proc = self.run_state("--resume", cwd=main)
        self.assertEqual(Path(self.chosen(proc)).resolve(), mine.resolve(), proc.stdout)
        self.assertIn("handoff check: exit 0", proc.stdout)
        self.assertEqual(self.run_checker(mine).returncode, 0)
        # (d) a bare answer git does not give is a refusal
        real = subprocess.run

        def no_bare_answer(args, *rest, **kw):
            if "--is-bare-repository" in args:
                return subprocess.CompletedProcess(args, 128, "", "fatal: not a git repository")
            return real(args, *rest, **kw)

        with mock.patch.object(subprocess, "run", no_bare_answer):
            got = ds.handoff_place(str(main))
        self.assertEqual((got["state"], got["reason"]), ("refused", "git check failed"))
        # (e) inside its own folder the place is still ok
        got = ds.handoff_place(str(main / PLACE))
        self.assertEqual((got["state"], got["reason"]), ("ok", None))


class WriteGateTests(HofCase):
    def test_carry_and_append_history_write_to_the_project_folder_and_refuse_when_it_is_not_ignored(self):
        line = f"{day()} {chr(0xB7)} k1 {chr(0xB7)} done {chr(0xB7)} /x\n"
        item = "- **retry loop** - failed because: the queue drops events"
        # (a) ignored: both write the project's history.md, nothing under the home history folder
        self.make_repo()
        self.ignore()
        proc = self.run_state("--append-history", stdin=line)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        history = self.place() / "history.md"
        self.assertEqual(history.read_text(encoding="utf-8"), line)
        self.assertFalse((self.handoffs / "history").exists())
        target = self.put(self.sessions(), f"{day()}-carrya-session.tmp", self.carry_text(self.repo, [item]))
        proc = self.run_state("--carry", str(target))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(f"did-not-work-{digest(item)}", history.read_text(encoding="utf-8"))
        self.assertFalse((self.handoffs / "history").exists())
        # (b) not ignored: nothing written, exit 2
        repo2 = self.make_repo(self.tmp / "repo2")
        target2 = self.put(self.sessions(repo2), f"{day()}-carryb-session.tmp", self.carry_text(repo2, [item]))
        before = target2.read_bytes()
        for args, stdin in ((("--append-history",), line), (("--carry", str(target2)), None)):
            with self.subTest(args[0]):
                proc = self.run_state(*args, cwd=repo2, stdin=stdin)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("handoff folder refused (not ignored)", proc.stderr)
                self.assertIn("nothing written", proc.stderr)
                self.assertFalse((self.place(repo2) / "history.md").exists())
                self.assertEqual(target2.read_bytes(), before)
        # (c) outside git: the home history file, no project folder
        plain = self.plain()
        proc = self.run_state("--append-history", cwd=plain, stdin=line)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.old_history(plain).read_text(encoding="utf-8"), line)
        self.assertFalse((plain / PLACE).exists())
        home_target = self.put(self.handoffs, f"{day()}-carryc-session.tmp", self.carry_text(plain, [item]))
        proc = self.run_state("--carry", str(home_target), cwd=plain)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse((plain / PLACE).exists())

    def test_the_first_history_write_copies_the_older_history_file_once_with_its_line_numbers(self):
        self.make_repo()
        self.ignore()
        old = self.old_history(self.repo)
        old.parent.mkdir(parents=True)
        old_bytes = "".join(f"{day(9)} {chr(0xB7)} o{n} {chr(0xB7)} old {n} {chr(0xB7)} /o{n}\n" for n in (1, 2, 3)).encode("utf-8")
        old.write_bytes(old_bytes)
        old_hash = hashlib.sha256(old_bytes).hexdigest()
        new = self.place() / "history.md"
        mod = self.handoff_state()
        self.assertEqual(mod.history_read_path(str(self.repo)), old)
        first = f"{day()} {chr(0xB7)} n1 {chr(0xB7)} new one {chr(0xB7)} /n1\n"
        proc = self.run_state("--append-history", stdin=first)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(new.read_bytes(), old_bytes + first.encode("utf-8"))
        self.assertEqual(hashlib.sha256(old.read_bytes()).hexdigest(), old_hash)
        second = f"{day()} {chr(0xB7)} n2 {chr(0xB7)} new two {chr(0xB7)} /n2\n"
        proc = self.run_state("--append-history", stdin=second)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(new.read_bytes(), old_bytes + first.encode("utf-8") + second.encode("utf-8"))
        self.assertEqual(hashlib.sha256(old.read_bytes()).hexdigest(), old_hash)
        self.assertEqual(mod.history_read_path(str(self.repo)), new)

    def test_the_first_history_copy_writes_once_where_hard_links_are_not_allowed(self):
        self.make_repo()
        self.ignore()
        mod = self.handoff_state()
        mod.RUN["handoff_folder"] = mod.devenv_state().handoff_place(str(self.repo))
        self.assertEqual(mod.RUN["handoff_folder"]["state"], "ok")
        old = self.old_history(self.repo)
        old.parent.mkdir(parents=True)
        old_bytes = f"{day(9)} {chr(0xB7)} o1 {chr(0xB7)} old {chr(0xB7)} /o1\n".encode("utf-8")
        old.write_bytes(old_bytes)
        new = self.place() / "history.md"

        def leftovers():
            return sorted(p.name for p in self.place().iterdir() if p.name.endswith(".adopt")) if self.place().exists() else []

        for code in (errno.EPERM, errno.ENOTSUP):
            with self.subTest(errno=code):
                if new.exists():
                    new.unlink()
                with mock.patch.object(mod.os, "link", side_effect=OSError(code, "no hard links here")):
                    self.assertIsNone(mod.adopt_older_history(str(self.repo)))
                self.assertEqual(new.read_bytes(), old_bytes)
                self.assertEqual(old.read_bytes(), old_bytes)
                self.assertEqual(leftovers(), [])
        new.unlink()
        with mock.patch.object(mod.os, "link", side_effect=OSError(errno.EXDEV, "another device")):
            self.assertIsNotNone(mod.adopt_older_history(str(self.repo)))
        self.assertFalse(new.exists())
        self.assertEqual(leftovers(), [])
        new.write_bytes(b"kept\n")
        with mock.patch.object(mod.os, "link", side_effect=OSError(errno.EPERM, "no hard links here")):
            self.assertIsNone(mod.adopt_older_history(str(self.repo)))
        self.assertEqual(new.read_bytes(), b"kept\n")

    def test_a_history_line_naming_the_older_file_is_the_same_file_only_while_it_is_a_prefix_of_the_new_one(self):
        self.make_repo()
        self.ignore()
        old = self.old_history(self.repo)
        old.parent.mkdir(parents=True)
        texts = [f"- **t{n}** - failed because: w{n}" for n in (1, 2, 3)]
        old_bytes = "".join(carry_line("did-not-work", t) + "\n" for t in texts).encode("utf-8")
        old.write_bytes(old_bytes)
        pointed = f"{texts[2]} {chr(0xB7)} L3"
        new = self.place() / "history.md"
        # (a) the first --carry after the move: the older file is copied before the History lines are compared
        first = self.put(self.sessions(), f"{day()}-firstc-session.tmp", self.carry_text(self.repo, [pointed], history=old))
        proc = self.run_state("--carry", str(first))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(new.read_bytes().startswith(old_bytes))
        self.assertEqual(old.read_bytes(), old_bytes)
        # (b) the older name is the same file while its bytes start the new one
        mod = self.handoff_state()
        self.assertTrue(mod.same_history_file(str(old), mod.history_path(str(self.repo)), str(self.repo)))
        # (d) a new-place file continuing an older-place handoff whose History line names the older file
        prev = self.put(self.handoffs, f"{day(1)}-prevold-session.tmp", self.carry_text(self.repo, [pointed], history=old))
        chained = self.put(self.sessions(), f"{day()}-chainx-session.tmp",
                           self.carry_text(self.repo, ["- **t4** - failed because: w4"], continues=prev))
        proc = self.run_state("--carry", str(chained))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(new.read_bytes().startswith(old_bytes))
        # the older file changed: no longer a prefix, so no longer the same file
        old.write_bytes(b"1" + old_bytes[1:])
        self.assertFalse(mod.same_history_file(str(old), mod.history_path(str(self.repo)), str(self.repo)))
        # (c) the same shape of file is now refused
        again = self.put(self.sessions(), f"{day()}-againc-session.tmp", self.carry_text(self.repo, [pointed], history=old))
        before = again.read_bytes()
        proc = self.run_state("--carry", str(again))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("another history file", proc.stderr)
        self.assertEqual(again.read_bytes(), before)


class ResumeTests(HofCase):
    def test_resume_takes_the_newest_file_of_the_project_from_both_places(self):
        self.make_repo()
        self.ignore()
        now = time.time()
        # (a) both places, the newer one wins
        older_place = self.put(self.handoffs, f"{day(3)}-oldplace-session.tmp", self.handoff_text(self.repo), now - 300)
        new_place = self.put(self.sessions(), f"{day(2)}-newplace-session.tmp", self.handoff_text(self.repo), now - 200)
        self.assertEqual(Path(self.chosen(self.run_state("--resume"))).resolve(), new_place.resolve())
        os.utime(older_place, (now - 100, now - 100))
        self.assertEqual(Path(self.chosen(self.run_state("--resume"))).resolve(), older_place.resolve())
        # (b) a new-place file of another project is no candidate
        self.put(self.sessions(), f"{day(1)}-otherproj-session.tmp", self.handoff_text("/elsewhere/other"), now - 50)
        self.assertEqual(Path(self.chosen(self.run_state("--resume"))).resolve(), older_place.resolve())
        # (d) a date only the new place holds
        dated = self.put(self.sessions(), f"{day(20)}-dated-session.tmp", self.handoff_text(self.repo), now - 900)
        self.assertEqual(Path(self.chosen(self.run_state("--resume", day(20)))).resolve(), dated.resolve())
        # (e) a slug only the new place holds is a selector, even with a newer older-place file
        slugged = self.put(self.sessions(), f"{day(21)}-zzslug-session.tmp", self.handoff_text(self.repo), now - 950)
        proc = self.run_state("--resume", "zzslug")
        self.assertEqual(Path(self.chosen(proc)).resolve(), slugged.resolve())
        self.assertNotIn("WARNING: ignored argument words", proc.stdout)
        # (c) only the older place, no project folder
        repo2 = self.make_repo(self.tmp / "repo2")
        self.ignore(repo=repo2)
        only_old = self.put(self.handoffs, f"{day(4)}-onlyold-session.tmp", self.handoff_text(repo2), now - 10)
        self.assertFalse(self.place(repo2).exists())
        self.assertEqual(Path(self.chosen(self.run_state("--resume", cwd=repo2))).resolve(), only_old.resolve())
        # (f) outside git the project folder is never looked at
        plain = self.plain()
        self.put(plain / PLACE / "sessions", f"{day()}-plainx-session.tmp", self.handoff_text(plain))
        proc = self.run_state("--resume", cwd=plain)
        self.assertIn("handoff: none found for this project", proc.stdout)

    def test_resume_of_a_file_in_a_refused_folder_is_continue_no_even_with_c(self):
        self.make_repo()
        now = time.time()
        mine = self.put(self.sessions(), f"{day(1)}-mine-session.tmp", self.handoff_text(self.repo), now - 100)
        proc = self.run_state("--resume", "--c")
        self.assertEqual(Path(self.chosen(proc)).resolve(), mine.resolve())
        self.assertEqual(self.continue_line(proc), "continue: no (handoff folder refused: not ignored)")
        # a path argument of another project: project mismatch wins
        theirs = self.put(self.sessions(), f"{day(1)}-theirs-session.tmp", self.handoff_text("/elsewhere/other"), now - 90)
        proc = self.run_state("--resume", str(theirs), "--c")
        self.assertEqual(self.continue_line(proc), "continue: no (project mismatch)")
        # an older-place file: the refused folder is not its reason
        older = self.put(self.handoffs, f"{day(1)}-olderone-session.tmp", self.handoff_text(self.repo), now - 10)
        proc = self.run_state("--resume", "--c")
        self.assertEqual(Path(self.chosen(proc)).resolve(), older.resolve())
        self.assertEqual(self.continue_line(proc), "continue: yes (--c)")
        # ignored: the same new-place file continues
        os.utime(older, (now - 500, now - 500))
        self.ignore()
        proc = self.run_state("--resume", "--c")
        self.assertEqual(Path(self.chosen(proc)).resolve(), mine.resolve())
        self.assertEqual(self.continue_line(proc), "continue: yes (--c)")

    def test_the_state_block_prints_the_handoff_folder_line_in_both_modes(self):
        self.make_repo()
        self.ignore()
        repo2 = self.make_repo(self.tmp / "repo2")
        plain = self.plain()
        cases = (
            (self.repo, [f"handoff folder: {self.place()} (ok)", f"handoff file folder: {self.place() / 'sessions'}"]),
            (repo2, [f"handoff folder: {self.place(repo2)} (refused: not ignored)"]),
            (plain, [f"handoff folder: {self.handoffs} (home: not a git repository)", f"handoff file folder: {self.handoffs}"]),
        )
        for cwd, want in cases:
            for mode in ((), ("--resume",)):
                with self.subTest(cwd=cwd.name, mode=mode):
                    proc = self.run_state(*mode, cwd=cwd)
                    self.assertEqual(proc.returncode, 1 if mode else 0, proc.stdout + proc.stderr)
                    lines = proc.stdout.splitlines()
                    at = next(i for i, ln in enumerate(lines) if ln.startswith("project key: "))
                    self.assertEqual(lines[at + 1:at + 1 + len(want)], want)
                    has_file_line = any(ln.startswith("handoff file folder:") for ln in lines)
                    self.assertEqual(has_file_line, cwd != repo2)
                    if cwd == repo2:
                        self.assertTrue(lines[at + 2].startswith(FIX_LINE), lines[at + 2])

    def test_the_read_plan_is_stored_for_a_file_in_either_place(self):
        self.make_repo()
        self.ignore()
        sid = "00000000-0000-4000-8000-0000000000b2"
        plan = self.home / ".claude" / "state" / "read-plan" / f"{sid}.json"
        now = time.time()
        new_place = self.put(self.sessions(), f"{day(2)}-planned-session.tmp", self.handoff_text(self.repo), now - 200)
        proc = self.run_state("--resume", CLAUDE_CODE_SESSION_ID=sid)
        self.assertEqual(Path(self.chosen(proc)).resolve(), new_place.resolve())
        self.assertTrue(plan.is_file(), proc.stdout)
        self.assertEqual(Path(json.loads(plan.read_text(encoding="utf-8"))["handoff"]).resolve(), new_place.resolve())
        older_place = self.put(self.handoffs, f"{day(1)}-plannedold-session.tmp", self.handoff_text(self.repo), now - 100)
        proc = self.run_state("--resume", CLAUDE_CODE_SESSION_ID=sid)
        self.assertEqual(Path(json.loads(plan.read_text(encoding="utf-8"))["handoff"]).resolve(), older_place.resolve())
        elsewhere = self.put(self.tmp / "loose", f"{day()}-loose-session.tmp", self.handoff_text(self.repo))
        proc = self.run_state("--resume", str(elsewhere), CLAUDE_CODE_SESSION_ID=sid)
        self.assertEqual(Path(self.chosen(proc)).resolve(), elsewhere.resolve())
        self.assertFalse(plan.exists())

    def test_the_run_log_status_file_and_long_line_files_stay_under_the_home_state_folder(self):
        self.make_repo()
        self.ignore()
        proc = self.run_state()
        status = [ln[len("status file: "):] for ln in proc.stdout.splitlines() if ln.startswith("status file: ")]
        self.assertEqual(len(status), 1, proc.stdout)
        self.assertEqual(Path(status[0]).parent, self.handoffs / ".state")
        self.assertTrue(Path(status[0]).is_file())
        self.assertFalse((self.place() / ".state").exists())
        self.assertEqual(list(self.place().rglob("*.status.txt")) if self.place().exists() else [], [])
        new_place = self.put(self.sessions(), f"{day(1)}-logged-session.tmp", self.handoff_text(self.repo))
        proc = self.run_state("--resume")
        self.assertEqual(Path(tail_record(self.log)["handoff"]).resolve(), new_place.resolve())
        self.assertFalse((self.place() / ".state").exists())


class CheckerTests(HofCase):
    def test_the_checker_fails_a_handoff_in_a_folder_git_does_not_ignore(self):
        self.make_repo()
        text = self.valid_text(self.repo)
        inside = self.put(self.sessions(), "x-session.tmp", text)
        proc = self.run_checker(inside)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("handoff folder is refused (not ignored)", proc.stdout)
        self.assertEqual(tail_record(self.log)["fail_codes"], {"handoff-folder": 1})
        for folder in (self.tmp, self.handoffs):
            with self.subTest(folder=folder.name):
                proc = self.run_checker(self.put(folder, "x-session.tmp", text))
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.ignore()
        proc = self.run_checker(inside)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        for folder in (self.tmp, self.handoffs):
            with self.subTest(folder=folder.name, ignored=True):
                self.assertEqual(self.run_checker(folder / "x-session.tmp").returncode, 0)
        self.assertIn("handoff-folder", load(CHECKER, "check_handoff_hofhome").FAIL_CODES)

    def test_a_new_handoff_of_a_git_project_in_the_older_folder_fails_the_checker_and_the_stop(self):
        self.make_repo()
        self.ignore()
        older = self.put(self.handoffs, f"{day()}-olderfolder-session.tmp", self.valid_text(self.repo, session=SID))
        other_sid = "00000000-0000-4000-8000-0000000000d5"
        # (a) the writing session's checker fails it and names the folder to use
        proc = self.run_checker(older, CLAUDE_CODE_SESSION_ID=SID)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("is in the older folder", proc.stdout)
        self.assertIn(f"{self.repo / PLACE}/sessions/", proc.stdout)
        self.assertIn("handoff-folder", tail_record(self.log)["fail_codes"])
        # (b) a resume's checker run does not
        proc = self.run_checker(older, CLAUDE_CODE_SESSION_ID=SID, HANDOFF_CALLER="handoff_state.py")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("handoff-folder", tail_record(self.log)["fail_codes"])
        # (c) another session's check does not raise this failure (its own contract-session failure stays)
        proc = self.run_checker(older, CLAUDE_CODE_SESSION_ID=other_sid)
        self.assertNotIn("handoff-folder", tail_record(self.log)["fail_codes"], proc.stdout)
        self.assertNotIn("is in the older folder", proc.stdout)
        # (d) a project outside git keeps the older folder
        plain = self.plain()
        outside = self.put(self.handoffs, f"{day()}-plainolder-session.tmp", self.valid_text(plain, session=SID))
        proc = self.run_checker(outside, CLAUDE_CODE_SESSION_ID=SID)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        # (e) a resume of the older file from another session is unchanged
        proc = self.run_state("--resume", str(older), CLAUDE_CODE_SESSION_ID=other_sid)
        self.assertNotIn("handoff folder refused", self.continue_line(proc))
        self.assertIn("handoff check: exit 0", proc.stdout)
        # (f) the context stop counts the older folder only where it is the handoff folder
        hook = load(SCRIPTS / "hook_context.py", "hook_context_hofhome_older")
        repo2 = self.make_repo(self.tmp / "repo2")
        self.assertFalse(hook.handoff_written(SID, 0, home=str(self.home), cwd=str(self.repo)))
        self.assertTrue(hook.handoff_written(SID, 0, home=str(self.home), cwd=str(plain)))
        self.assertTrue(hook.handoff_written(SID, 0, home=str(self.home)))
        self.assertFalse(hook.handoff_written(SID, 0, home=str(self.home), cwd=str(repo2)))

    def test_only_writes_under_this_projects_folder_are_procedure_writes(self):
        mod = load(CHECKER, "check_handoff_hofhome")
        # fixed paths: a temporary folder may hold a `tmp` component, which is a procedure write of its own
        repo, other = Path("/work/repo"), Path("/work/other")
        place = f"{repo}/{PLACE}"
        # (a) is_procedure_write
        self.assertTrue(mod.is_procedure_write(f"{repo}/{PLACE}/history.md", "x-session.tmp", place=place))
        self.assertTrue(mod.is_procedure_write(f"{repo}/{PLACE}/results/x.md", "x-session.tmp", place=place))
        self.assertFalse(mod.is_procedure_write(f"{other}/{PLACE}/history.md", "x-session.tmp", place=place))
        self.assertFalse(mod.is_procedure_write(f"{repo}/src/a.py", "x-session.tmp", place=place))
        self.assertFalse(mod.is_procedure_write(f"{repo}/{PLACE}/history.md", "x-session.tmp"))
        self.assertTrue(mod.is_procedure_write("/work/home/.claude/handoffs/history/a.md", "x-session.tmp"))
        self.assertTrue(mod.is_procedure_write(f"{repo}/x-session.tmp", "x-session.tmp"))
        self.assertTrue(mod.is_procedure_write(f"{repo}/tmp/a.txt", "x-session.tmp"))
        self.assertFalse(mod.is_procedure_write(f"{repo}/src/a.py", "x-session.tmp"))
        # (b) is_lane_procedure_write
        cwd = str(repo)
        self.assertTrue(mod.is_lane_procedure_write(f"{repo}/{PLACE}/history.md", cwd, False, place=place))
        self.assertFalse(mod.is_lane_procedure_write(f"{other}/{PLACE}/history.md", cwd, False, place=place))
        self.assertFalse(mod.is_lane_procedure_write(f"{repo}/src/a.py", cwd, False, place=place))
        # (c) through work_after_handoff's own call: the place comes from the head's Toplevel
        handoff = self.sessions() / f"{day()}-work-session.tmp"
        written = f"{repo}/{PLACE}/results/x.md"
        folder = self.home / ".claude" / "projects" / "-tmp-demo"
        folder.mkdir(parents=True)
        stamp = f"{day()}T13:40:00.000Z"

        def use(tid, tool, given):
            return json.dumps({"type": "assistant", "timestamp": stamp, "cwd": str(repo), "sessionId": SID,
                               "message": {"role": "assistant", "content": [
                                   {"type": "tool_use", "id": tid, "name": tool, "input": given}]}})

        records = [
            json.dumps({"type": "user", "timestamp": f"{day()}T13:38:00.000Z", "cwd": str(repo), "sessionId": SID,
                        "origin": {"kind": "human"}, "message": {"role": "user", "content": "do the work"}}),
            use("toolu_handoff", "Skill", {"skill": "devenv:handoff"}),
            use("toolu_hw", "Write", {"file_path": str(handoff), "content": "x"}),
            json.dumps({"type": "user", "timestamp": stamp, "sessionId": SID, "message": {
                "role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_hw", "content": "ok"}]},
                "toolUseResult": {"type": "create"}}),
            use("toolu_r1", "Write", {"file_path": written, "content": "x"}),
        ]
        (folder / f"{SID}.jsonl").write_bytes(("\n".join(records) + "\n").encode("utf-8"))
        for top, want in ((repo, []), (other, [("write", written)])):
            with self.subTest(toplevel=top.name):
                text = self.valid_text(top).replace("**Continues:** none", f"**Continues:** none\n**Session:** {SID}", 1)
                handoff.write_text(text, encoding="utf-8")
                with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
                    items, reason = mod.work_after_handoff(SID, handoff, text.split("\n"))
                self.assertIsNone(reason)
                self.assertEqual([(kind, key) for kind, key, _ in items], want)


class StopHookTests(HofCase):
    def test_the_context_stop_counts_a_handoff_of_the_session_in_the_project_folder(self):
        mod = load(SCRIPTS / "hook_context.py", "hook_context_hofhome")
        self.make_repo()
        self.ignore()
        sid_new, sid_old, sid_refused = SID, "00000000-0000-4000-8000-0000000000c3", "00000000-0000-4000-8000-0000000000c4"
        head = "# Handoff\n\n**Toplevel:** {top}\n**Session:** {sid}\n\n## Exact Next Step\n\nstep\n"
        self.put(self.sessions(), f"{day()}-newone-session.tmp", head.format(top=self.repo, sid=sid_new))
        self.put(self.handoffs, f"{day()}-oldone-session.tmp", head.format(top=self.repo, sid=sid_old))
        repo2 = self.make_repo(self.tmp / "repo2")
        self.put(self.sessions(repo2), f"{day()}-refused-session.tmp", head.format(top=repo2, sid=sid_refused))
        # (a) the project folder, this session only
        self.assertTrue(mod.handoff_written(sid_new, 0, home=str(self.home), cwd=str(self.repo)))
        self.assertFalse(mod.handoff_written("00000000-0000-4000-8000-0000000000ff", 0, home=str(self.home),
                                             cwd=str(self.repo)))
        # (b) the older place counts outside git and without a cwd, not for a repository whose folder is ok
        plain = self.plain()
        self.assertTrue(mod.handoff_written(sid_old, 0, home=str(self.home), cwd=str(plain)))
        self.assertFalse(mod.handoff_written(sid_old, 0, home=str(self.home), cwd=str(self.repo)))
        self.assertTrue(mod.handoff_written(sid_old, 0, home=str(self.home)))
        # (c) without a cwd only the older place is looked at
        self.assertFalse(mod.handoff_written(sid_new, 0, home=str(self.home)))
        # (d) a refused folder never counts
        self.assertFalse(mod.handoff_written(sid_refused, 0, home=str(self.home), cwd=str(repo2)))


if __name__ == "__main__":
    unittest.main()
