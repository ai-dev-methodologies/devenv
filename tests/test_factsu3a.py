"""Tests for the `worktrees:` and `recent returns:` clauses of the handoff_state.py state block (unit 3a).

Every run uses a fake HOME and temporary repositories only; the real ~/.claude is never read or written.
The clauses are read-only: a run changes no index file, no working tree and no branch.
"""
import calendar
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "handoff_state.py"
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
SID = "00000000-0000-4000-8000-0000000000b1"
STALE = "(stale "
NOT_READ = "(not read)"


class FactsCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude" / "handoffs").mkdir(parents=True)
        self.repo = self.tmp / "proj"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        (self.repo / ".git" / "info").mkdir(parents=True, exist_ok=True)
        with (self.repo / ".git" / "info" / "exclude").open("a", encoding="utf-8") as f:
            f.write("/.devenv-handoff/\n")
        (self.repo / "a.txt").write_text("one\n", encoding="utf-8", newline="\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")

    # --- helpers -----------------------------------------------------------
    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if k not in (
            "HANDOFF_CHECKER", "HANDOFF_LOG", "CLAUDE_CODE_SESSION_ID", "HANDOFF_CALLER", "CLAUDE_CONFIG_DIR")}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8",
                   HANDOFF_LOG=str(self.tmp / "runs.jsonl"))
        env.update(extra)
        return env

    def git(self, *args, repo=None):
        return subprocess.run(
            ["git", *GIT_ID, "-C", str(repo or self.repo), *args],
            capture_output=True, text=True, encoding="utf-8", env=self.env(), check=True,
        ).stdout.strip()

    def add_trees(self, count, start=1):
        trees = []
        for n in range(start, start + count):
            wt = self.tmp / f"wt{n}"
            self.git("worktree", "add", "-q", "-b", f"b{n}", str(wt))
            trees.append(wt)
        return trees

    def run_state(self, *args, extra_env=None, timeout=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(self.repo), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=self.env(**(extra_env or {})), cwd=str(self.tmp), timeout=timeout,
        )

    def module(self):
        """handoff_state.py loaded in this process with HOME set to the temporary home. Its worktree budgets are made
        so roomy that a slow or loaded machine never leaves a tree unread: a test that wants a tree unread says so with
        a probe or a clock it passes in (see FakeClock), never with the speed of the machine."""
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            spec = importlib.util.spec_from_file_location("handoff_state_factsu3a", SCRIPT)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        mod.WORKTREE_TOTAL_BUDGET = mod.WORKTREE_TREE_BUDGET = 600.0
        return mod

    def state_out(self, session=None, diffstat=True):
        """The state block of self.repo printed in this process (same code as the command line), as text."""
        mod = self.module()
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        if session:
            env["CLAUDE_CODE_SESSION_ID"] = session
        buf = io.StringIO()
        with mock.patch.dict(os.environ, env), redirect_stdout(buf):
            mod.state_block(self.repo, with_diffstat=diffstat)
        return buf.getvalue()

    def fake_trees(self, count):
        """`count` synthetic trees as git worktree list would give them, for a patched list_worktrees."""
        return [{"path": f"/fake/wt{n:03d}", "head": "abcdef0", "branch": f"b{n}"} for n in range(count)]

    def cache_files(self):
        return sorted((self.home / ".claude" / "handoffs" / ".state").glob("*.worktrees.json"))

    @staticmethod
    def tree_lines(lines):
        return [ln for ln in lines if ln.startswith("  ") and " · " in ln]

    @staticmethod
    def unread(lines):
        stale = sum(1 for ln in lines if STALE in ln)
        missing = sum(1 for ln in lines if ln.endswith(NOT_READ))
        return stale, missing

    def snapshot(self, tree):
        """git status --porcelain, the index file's bytes and mtime, and HEAD of one tree."""
        index = Path(self.git("rev-parse", "--path-format=absolute", "--git-path", "index", repo=tree))
        status = self.git("--no-optional-locks", "status", "--porcelain", repo=tree)
        stat = index.stat()
        return status, index.read_bytes(), stat.st_mtime_ns, self.git("rev-parse", "HEAD", repo=tree)


class FakeClock:
    """A clock that only moves when a fake probe moves it: one fake second is whatever the test says it is."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def fake_record(tree):
    return {"branch": tree["branch"], "head": tree["head"], "staged": 0, "unstaged": 0, "untracked": 0,
            "tree": "1234567", "idx": "0" * 64}


def cached(ts=100.0, tried=100.0, **over):
    """A cache record as a read tree is stored; `over` replaces or adds fields."""
    rec = {"branch": "b", "head": "abcdef0", "staged": 0, "unstaged": 0, "untracked": 0, "tree": "1234567",
           "idx": "0" * 64, "ts": ts, "at": "2020-01-01T00:00Z", "tried": tried}
    rec.update(over)
    return rec


class WorktreesClause(FactsCase):
    def test_three_trees_are_listed_and_the_run_changes_nothing(self):  # request T1
        trees = [self.repo, *self.add_trees(2)]
        (trees[1] / "a.txt").write_text("changed\n", encoding="utf-8", newline="\n")  # one unstaged change
        (trees[1] / "new.txt").write_text("x\n", encoding="utf-8", newline="\n")  # one untracked file
        (trees[2] / "b.txt").write_text("staged\n", encoding="utf-8", newline="\n")
        self.git("add", "b.txt", repo=trees[2])  # one staged file
        past = time.time() - 3600
        for tree in trees:  # a stale stat entry: a plain `git status` would rewrite the index file
            os.utime(tree / "a.txt", (past, past))
        before = [self.snapshot(t) for t in trees]
        out = self.state_out().splitlines()
        after = [self.snapshot(t) for t in trees]
        self.assertEqual(before, after, "a state run changed a status, an index file or a HEAD")
        self.assertEqual([ln for ln in out if ln.startswith("worktrees:")], ["worktrees: 3 (read 3 · stale 0 · not read 0)"])
        lines = self.tree_lines(out)
        self.assertEqual(len(lines), 3, out)
        by_path = {t: next(ln for ln in lines if str(t) in ln) for t in trees}
        head = self.git("rev-parse", "--short=7", "HEAD")
        tree_id = self.git("rev-parse", "--short=7", "HEAD^{tree}")
        self.assertIn(f"· main · {head} · 0 staged · 0 unstaged · 0 untracked · tree {tree_id}", by_path[trees[0]])
        self.assertIn(f"· b1 · {head} · 0 staged · 1 unstaged · 1 untracked · tree {tree_id}", by_path[trees[1]])
        staged_tree = self.git("write-tree", repo=trees[2])[:7]
        self.assertNotEqual(staged_tree, tree_id)
        self.assertIn(f"· b2 · {head} · 1 staged · 0 unstaged · 0 untracked · tree {staged_tree}", by_path[trees[2]])

    def test_the_clauses_sit_between_the_status_file_and_the_lockfile_line(self):
        self.add_trees(1)
        sid_dir = self.home / ".claude" / "state" / "returns" / SID
        sid_dir.mkdir(parents=True)
        (sid_dir / "agent-1.md").write_text("x\n", encoding="utf-8")
        out = self.run_state(extra_env={"CLAUDE_CODE_SESSION_ID": SID}).stdout.splitlines()
        marks = [next(n for n, ln in enumerate(out) if ln.startswith(p)) for p in (
            "status:", "worktrees:", "recent returns:", "lockfile changed:")]
        self.assertEqual(marks, sorted(marks), out)
        status_file = next(n for n, ln in enumerate(out) if ln.startswith("status file:"))
        self.assertEqual(status_file + 1, marks[1], out)

    def test_one_tree_only_writes_no_clause(self):
        proc = self.run_state()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse([ln for ln in proc.stdout.splitlines() if ln.startswith("worktrees:")], proc.stdout)

    def test_sixty_trees_with_a_short_deadline_mark_the_unread_and_the_cache_catches_up(self):  # request T2
        mod = self.module()
        clock = FakeClock()

        def probe(tree, deadline, prev):  # one fake second per tree; a run has 3 fake seconds
            clock.now += 1.0
            return fake_record(tree)

        runs = []
        with mock.patch.object(mod, "list_worktrees", lambda top, left: self.fake_trees(60)):
            for _ in range(20):
                lines = mod.worktree_facts(self.repo, str(self.repo), total_budget=3.0, tree_budget=3.0,
                                           clock=clock, workers=1, probe=probe)
                runs.append(self.unread(lines))
                self.assertEqual(lines[0], f"worktrees: 60 (read 3 · stale {runs[-1][0]} · not read {runs[-1][1]})")
                if runs[-1][1] == 0:
                    break
            self.assertEqual(runs[0], (0, 57), "no cache yet: an unread tree has no old value to show as stale")
            # every run reads 3 trees it has not tried; the ones read before show as stale; none is read twice
            self.assertEqual(runs, [(3 * n, 57 - 3 * n) for n in range(20)])
            stale_lines = [ln for ln in lines if STALE in ln]
            self.assertEqual(len(stale_lines), 57)
            for ln in stale_lines:
                self.assertRegex(ln, r"\(stale \d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z\)$")
            self.assertTrue(self.cache_files())
            lines = mod.worktree_facts(self.repo, str(self.repo), total_budget=1000.0, tree_budget=1000.0,
                                       clock=clock, workers=1, probe=probe)  # a roomy budget reads every tree
        self.assertEqual(self.unread(lines), (0, 0), lines)
        self.assertEqual(lines[0], "worktrees: 60 (read 60 · stale 0 · not read 0)")

    def test_a_stale_line_keeps_the_cached_value_and_the_time_it_was_read(self):
        self.add_trees(3)
        mod = self.module()
        first = mod.worktree_facts(self.repo, str(self.repo))
        self.assertEqual(self.unread(first), (0, 0))
        real = mod.timed_git

        def never(cwd, args, timeout):  # only the per-tree calls run out of time; the tree list is still read
            if args[0] == "worktree":
                return real(cwd, args, timeout)
            raise subprocess.TimeoutExpired("git", timeout)

        with mock.patch.object(mod, "timed_git", never):
            second = mod.worktree_facts(self.repo, str(self.repo))
        old = {ln.split(" · ")[0]: ln for ln in self.tree_lines(first)}
        stale = [ln for ln in second if STALE in ln]
        self.assertEqual(len(stale), 4, second)
        for ln in stale:
            value, _, when = ln.partition(" (stale ")
            self.assertEqual(value, old[value.split(" · ")[0]])
            self.assertRegex(when, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z\)$")

    def test_a_tree_with_no_cache_that_cannot_be_read_says_not_read(self):
        self.add_trees(1)
        mod = self.module()
        real = mod.timed_git

        def never(cwd, args, timeout):  # only the per-tree calls run out of time; the tree list is still read
            if args[0] == "worktree":
                return real(cwd, args, timeout)
            raise subprocess.TimeoutExpired("git", timeout)

        with mock.patch.object(mod, "timed_git", never):
            lines = mod.worktree_facts(self.repo, str(self.repo))
        self.assertEqual(self.unread(lines), (0, 2), lines)

    def test_over_forty_trees_fold_the_clean_ones_into_one_line(self):
        trees = self.add_trees(44)
        (trees[0] / "a.txt").write_text("changed\n", encoding="utf-8", newline="\n")
        mod = self.module()
        lines = mod.worktree_facts(self.repo, str(self.repo))
        self.assertEqual(lines[0], "worktrees: 45 (read 45 · stale 0 · not read 0)")
        shown = self.tree_lines(lines)
        self.assertTrue(any(str(trees[0]) in ln and "1 unstaged" in ln for ln in shown), lines)
        folded = [ln for ln in lines if "clean worktrees folded" in ln]
        self.assertEqual(len(folded), 1, lines)
        self.assertIn("44 clean worktrees folded", folded[0])
        self.assertLess(len(lines), 6, lines)

    def test_the_output_is_capped_with_an_and_n_more_line(self):
        self.add_trees(4)
        sid_dir = self.home / ".claude" / "state" / "returns" / SID
        sid_dir.mkdir(parents=True)
        for n in range(3):
            (sid_dir / f"agent-{n}.md").write_text("x\n", encoding="utf-8")
        mod = self.module()
        self.assertEqual((mod.FACTS_MAX_LINES, mod.FACTS_MAX_BYTES), (60, 6000))
        home = {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": SID, **home}):
            full = mod.facts_lines(self.repo, str(self.repo))
            capped = mod.facts_lines(self.repo, str(self.repo), max_lines=8)
        self.assertEqual(len(full), 1 + 5 + 1 + 3)
        self.assertEqual(len(capped), 8)  # the worktree rows end first; the returns clause stays whole
        self.assertEqual(capped, full[:3] + ["… and 3 more"] + full[6:])

    def test_a_damaged_cache_gives_one_warning_and_the_rest_of_the_block_prints(self):
        self.add_trees(2)
        self.state_out()
        files = self.cache_files()
        self.assertEqual(len(files), 1)
        for damage in ("{not json", "[1, 2]", ""):
            files[0].write_text(damage, encoding="utf-8")
            out = self.state_out().splitlines()
            warns = [ln for ln in out if ln.startswith("WARNING: worktree cache")]
            self.assertEqual(len(warns), 1, (damage, out))
            self.assertIn("worktrees: 3 (read 3 · stale 0 · not read 0)", out)
            self.assertTrue(any(ln.startswith("lockfile changed:") for ln in out), out)
            json.loads(files[0].read_text(encoding="utf-8"))  # rewritten whole, never left damaged

    def test_a_failure_while_collecting_gives_one_warning_and_the_block_goes_on(self):
        mod = self.module()
        buf = io.StringIO()
        with mock.patch.object(mod, "worktree_facts", side_effect=RuntimeError("boom")):
            with redirect_stdout(buf):
                in_git, branch = mod.state_block(self.repo, with_diffstat=False)
        out = buf.getvalue().splitlines()
        self.assertTrue(in_git)
        self.assertEqual([ln for ln in out if ln.startswith("WARNING: worktree facts")],
                         ["WARNING: worktree facts not collected (RuntimeError)"])
        self.assertTrue(any(ln.startswith("lockfile changed:") for ln in out), out)

    def test_the_cache_is_written_whole_and_leaves_no_temporary_file(self):
        self.add_trees(2)
        self.state_out()
        folder = self.home / ".claude" / "handoffs" / ".state"
        self.assertEqual([p.name for p in folder.iterdir() if p.name.endswith(".tmp")], [])
        data = json.loads(self.cache_files()[0].read_text(encoding="utf-8"))
        self.assertEqual(len(data["trees"]), 3)


class RecentReturnsClause(FactsCase):
    def returns(self, sid=SID):
        folder = self.home / ".claude" / "state" / "returns" / sid
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def test_no_session_id_or_no_folder_writes_no_clause(self):
        self.returns()
        self.assertFalse([ln for ln in self.run_state().stdout.splitlines() if ln.startswith("recent returns:")])
        gone = self.run_state(extra_env={"CLAUDE_CODE_SESSION_ID": "11111111-1111-4111-8111-111111111111"})
        self.assertEqual(gone.returncode, 0, gone.stderr)
        self.assertFalse([ln for ln in gone.stdout.splitlines() if ln.startswith("recent returns:")])

    def test_ten_newest_with_name_size_and_time_and_never_the_content(self):
        folder = self.returns()
        now = time.time()
        for n in range(12):
            path = folder / f"agent-{n:02d}-1.md"
            path.write_text("SECRET-BODY-%02d\n" % n, encoding="utf-8")
            os.utime(path, (now - 1000 + n * 10, now - 1000 + n * 10))
        proc = self.run_state(extra_env={"CLAUDE_CODE_SESSION_ID": SID})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = proc.stdout.splitlines()
        at = next(n for n, ln in enumerate(out) if ln.startswith("recent returns:"))
        self.assertEqual(out[at], "recent returns: 10 of 12")
        rows = out[at + 1:at + 11]
        self.assertEqual([r.split(" · ")[0].strip() for r in rows], [f"agent-{n:02d}-1.md" for n in range(11, 1, -1)])
        for row in rows:
            self.assertRegex(row, r"^  agent-\d\d-1\.md · 15 bytes · \d{4}-\d\d-\d\dT\d\d:\d\dZ$")
        self.assertNotIn("SECRET-BODY", proc.stdout)
        self.assertTrue(out[at + 11].startswith("lockfile changed:"), out[at + 11])

    def test_a_link_in_the_folder_is_never_followed(self):
        folder = self.returns()
        outside = self.tmp / "outside.md"
        outside.write_text("OUTSIDE\n", encoding="utf-8")
        try:
            (folder / "link-1.md").symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        (folder / "real-1.md").write_text("x\n", encoding="utf-8")
        out = self.run_state(extra_env={"CLAUDE_CODE_SESSION_ID": SID}).stdout
        self.assertIn("real-1.md", out)
        self.assertNotIn("link-1.md", out)


class FixPass1(FactsCase):
    """Fix pass 1: findings (1)-(9) of the review and of the second review."""

    def objects(self):
        base = self.repo / ".git" / "objects"
        return sorted(str(p.relative_to(base)) for p in base.rglob("*") if p.is_file())

    def never_probe(self, mod):
        real = mod.timed_git

        def never(cwd, args, timeout, env_extra=None):  # the tree list is read; every per-tree call runs out of time
            if args[0] == "worktree":
                return real(cwd, args, timeout, env_extra)
            raise subprocess.TimeoutExpired("git", timeout)

        return mock.patch.object(mod, "timed_git", never)

    def edit_cache(self, change):
        path = self.cache_files()[0]
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data["trees"])
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    # (1) write-tree must not write into the repository, and an unchanged index file must not be hashed again
    def test_1_a_state_run_adds_no_object_to_the_repository(self):
        trees = self.add_trees(1)
        (trees[0] / "only-here.txt").write_text("a combination of files no tree object has yet\n", encoding="utf-8")
        self.git("add", "only-here.txt", repo=trees[0])
        before = self.objects()
        out = self.state_out()
        self.assertIn("1 staged", out)
        self.assertEqual(self.objects(), before, "a state run wrote objects into the repository")

    def test_1_an_index_file_that_did_not_change_keeps_its_cached_tree_id(self):
        trees = self.add_trees(2)
        mod = self.module()
        real = mod.timed_git
        calls = []

        def spy(cwd, args, timeout, env_extra=None):
            calls.append((str(cwd), args[0]))
            return real(cwd, args, timeout, env_extra)

        with mock.patch.object(mod, "timed_git", spy):
            first = mod.worktree_facts(self.repo, str(self.repo))
            self.assertEqual(sum(1 for _, a in calls if a == "write-tree"), 3)
            calls.clear()
            second = mod.worktree_facts(self.repo, str(self.repo))
            self.assertEqual([a for _, a in calls if a == "write-tree"], [], "an unchanged index was hashed again")
            self.assertEqual(second[1:4], first[1:4])
            (trees[0] / "new.txt").write_text("x\n", encoding="utf-8")
            self.git("add", "new.txt", repo=trees[0])  # this index file changes
            calls.clear()
            third = mod.worktree_facts(self.repo, str(self.repo))
        self.assertEqual([c for c in calls if c[1] == "write-tree"], [(str(trees[0]), "write-tree")])
        self.assertNotEqual(third[2:4], first[2:4])

    # (2) the tree list is inside the total budget
    def test_2_the_tree_list_gets_only_the_time_that_is_left(self):
        mod = self.module()
        seen = []

        def listing(cwd, args, timeout, env_extra=None):  # a made-up answer: no real git, no real time
            seen.append((args[0], timeout))
            return 0, ""

        class Ticking:  # every look at the clock takes 0.1 fake seconds
            now = 0.0

            def __call__(self):
                value = self.now
                self.now += 0.1
                return value

        with mock.patch.object(mod, "timed_git", listing):
            mod.worktree_facts(self.repo, str(self.repo), total_budget=0.5, tree_budget=0.5, clock=Ticking())
        self.assertEqual([name for name, _ in seen], ["worktree"])
        self.assertAlmostEqual(seen[0][1], 0.4)  # 0.5 less the 0.1 the first look at the clock took

    # (3) a cache that is not a regular file or is too large is dropped; the returns scan is bounded
    def test_3_a_fifo_at_the_cache_path_does_not_stop_the_run(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("no FIFOs here")
        self.add_trees(1)
        self.assertEqual(self.run_state().returncode, 0)
        path = self.cache_files()[0]
        path.unlink()
        os.mkfifo(path)
        try:
            proc = self.run_state(timeout=120)  # a hang is the failure; a run takes seconds even on a loaded machine
        except subprocess.TimeoutExpired:
            self.fail("a FIFO at the cache path stopped the run")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len([ln for ln in proc.stdout.splitlines() if ln.startswith("WARNING: worktree cache")]), 1)
        self.assertRegex(proc.stdout, r"(?m)^worktrees: 2 \(read \d · stale \d · not read \d\)$")  # counts depend on speed

    def test_3_a_cache_over_one_megabyte_is_dropped_with_one_warning(self):
        self.add_trees(1)
        self.assertEqual(self.run_state().returncode, 0)
        path = self.cache_files()[0]
        path.write_text('{"trees": {}}' + " " * (1024 * 1024 + 10), encoding="utf-8")
        proc = self.run_state()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        warns = [ln for ln in proc.stdout.splitlines() if ln.startswith("WARNING: worktree cache")]
        self.assertEqual(len(warns), 1, proc.stdout)
        self.assertLess(path.stat().st_size, 1024 * 1024)  # replaced by a fresh, small file

    def test_3_only_a_bounded_number_of_returns_are_looked_at(self):
        folder = self.home / ".claude" / "state" / "returns" / SID
        folder.mkdir(parents=True)
        for n in range(12):
            (folder / f"agent-{n:02d}-1.md").write_text("x\n", encoding="utf-8")
        mod = self.module()
        home = {"HOME": str(self.home), "USERPROFILE": str(self.home), "CLAUDE_CODE_SESSION_ID": SID}
        with mock.patch.dict(os.environ, home), mock.patch.object(mod, "RETURNS_SCAN", 5):
            lines = mod.returns_facts()
        self.assertEqual(lines[0], "recent returns: 5 of 5+")

    # (4) bad cache records, serialization and control characters
    def test_4_a_record_with_a_null_timestamp_is_dropped_and_the_clause_stays(self):
        self.add_trees(2)
        mod = self.module()
        mod.worktree_facts(self.repo, str(self.repo))
        first = sorted(json.loads(self.cache_files()[0].read_text(encoding="utf-8"))["trees"])

        def damage(trees):
            trees[first[0]]["ts"] = None  # one tree null, the others numbers
        self.edit_cache(damage)
        lines = mod.worktree_facts(self.repo, str(self.repo))
        self.assertEqual(lines[0], "worktrees: 3 (read 3 · stale 0 · not read 0)")
        self.assertEqual([ln for ln in lines if ln.startswith("WARNING:")],
                         ["WARNING: worktree cache had 1 bad records; they are read again"])
        again = mod.worktree_facts(self.repo, str(self.repo))
        self.assertEqual([ln for ln in again if ln.startswith("WARNING:")], [], "the cache was not repaired")

    def test_4_a_lone_surrogate_in_a_record_neither_stops_the_write_nor_leaves_a_temporary_file(self):
        self.add_trees(1)
        mod = self.module()
        mod.worktree_facts(self.repo, str(self.repo))

        def damage(trees):
            trees[sorted(trees)[0]]["branch"] = "\ud800"
        self.edit_cache(damage)
        with self.never_probe(mod):
            lines = mod.worktree_facts(self.repo, str(self.repo))
        self.assertTrue(lines[0].startswith("worktrees: 2 "), lines)
        self.assertEqual(self.unread(lines), (1, 1), lines)  # the bad record is read again and fails: not read
        folder = self.home / ".claude" / "handoffs" / ".state"
        self.assertEqual([p.name for p in folder.iterdir() if p.name.endswith(".tmp")], [])

    def test_4_a_cached_value_with_a_newline_stays_on_one_line_with_its_stale_mark(self):
        self.add_trees(1)
        mod = self.module()
        mod.worktree_facts(self.repo, str(self.repo))

        def damage(trees):
            trees[sorted(trees)[0]]["branch"] = "feat\nINJECTED\x1b[31m x"
        self.edit_cache(damage)
        with self.never_probe(mod):
            lines = mod.worktree_facts(self.repo, str(self.repo))
        self.assertEqual(len(lines), 3, lines)
        stale = [ln for ln in lines if STALE in ln]
        self.assertEqual(len(stale), 2)
        self.assertTrue(all(ln.startswith("  ") and ln.endswith("Z)") for ln in stale), stale)
        self.assertTrue(all(c.isprintable() for ln in lines for c in ln), lines)

    def test_4_a_return_file_name_with_newlines_stays_on_one_line(self):
        folder = self.home / ".claude" / "state" / "returns" / SID
        folder.mkdir(parents=True)
        try:
            (folder / ("a\n" * 40 + "b.md")).write_text("x\n", encoding="utf-8")
        except OSError:
            self.skipTest("no newline in file names here")
        mod = self.module()
        home = {"HOME": str(self.home), "USERPROFILE": str(self.home), "CLAUDE_CODE_SESSION_ID": SID}
        with mock.patch.dict(os.environ, home):
            lines = mod.returns_facts()
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(all(c.isprintable() for ln in lines for c in ln), lines)

    # (5) the shown time is the file's own modification time
    def test_5_a_return_shows_the_utc_minute_of_its_modification_time(self):
        folder = self.home / ".claude" / "state" / "returns" / SID
        folder.mkdir(parents=True)
        stamps = {"one-1.md": "2020-03-04T05:06", "two-1.md": "2021-12-31T23:59", "three-1.md": "2019-01-01T00:00"}
        for name, minute in stamps.items():
            path = folder / name
            path.write_text("x\n", encoding="utf-8")
            when = calendar.timegm(time.strptime(minute + ":30", "%Y-%m-%dT%H:%M:%S"))  # 30 s into that UTC minute
            os.utime(path, (when, when))
        out = self.run_state(extra_env={"CLAUDE_CODE_SESSION_ID": SID}).stdout.splitlines()
        shown = {ln.split(" · ")[0].strip(): ln.rsplit(" · ", 1)[1] for ln in out if ln.startswith("  ") and " bytes · " in ln}
        self.assertEqual(shown, {name: minute + "Z" for name, minute in stamps.items()})

    # (6) a failed write-tree is not a read
    def test_6_a_failed_write_tree_keeps_the_cached_value_as_stale_with_one_warning(self):
        self.add_trees(2)
        mod = self.module()
        first = mod.worktree_facts(self.repo, str(self.repo))
        real = mod.timed_git

        def broken(cwd, args, timeout, env_extra=None):
            if args[0] == "write-tree":
                return 128, ""
            return real(cwd, args, timeout, env_extra)

        # the index files are the same, so force a new write-tree by changing one in every tree
        for tree in [self.repo, self.tmp / "wt1", self.tmp / "wt2"]:
            (tree / "n.txt").write_text("n\n", encoding="utf-8")
            self.git("add", "n.txt", repo=tree)
        with mock.patch.object(mod, "timed_git", broken):
            second = mod.worktree_facts(self.repo, str(self.repo))
        self.assertEqual(self.unread(second), (3, 0), second)
        self.assertEqual([ln for ln in second if ln.startswith("WARNING:")],
                         ["WARNING: git write-tree failed in 3 worktrees; they show as stale or not read"])
        self.assertNotIn("tree ?", "\n".join(second))
        self.assertEqual([ln.split(" (stale")[0] for ln in second if STALE in ln], first[1:4])

    def test_6_a_failed_write_tree_with_no_cache_says_not_read(self):
        self.add_trees(1)
        mod = self.module()
        real = mod.timed_git

        def broken(cwd, args, timeout, env_extra=None):
            return (128, "") if args[0] == "write-tree" else real(cwd, args, timeout, env_extra)

        with mock.patch.object(mod, "timed_git", broken):
            lines = mod.worktree_facts(self.repo, str(self.repo))
        self.assertEqual(self.unread(lines), (0, 2), lines)
        self.assertEqual(len([ln for ln in lines if ln.startswith("WARNING:")]), 1)

    # (7) two runs do not overwrite each other's newer records
    def test_7_a_newer_record_written_by_another_run_meanwhile_stays(self):
        self.add_trees(1)
        mod = self.module()
        mod.worktree_facts(self.repo, str(self.repo))
        path = self.cache_files()[0]
        key = sorted(json.loads(path.read_text(encoding="utf-8"))["trees"])[0]
        real = mod.timed_git
        done = []

        def other_run(cwd, args, timeout, env_extra=None):
            if args[0] == "status" and not done:
                done.append(1)  # another run ends now with a record newer than anything this run will write
                data = json.loads(path.read_text(encoding="utf-8"))
                data["trees"][key].update(ts=time.time() + 1000, tried=time.time() + 1000, tree="abcdef0")
                path.write_text(json.dumps(data), encoding="utf-8")
            return real(cwd, args, timeout, env_extra)

        with mock.patch.object(mod, "timed_git", other_run):
            mod.worktree_facts(self.repo, str(self.repo))
        kept = json.loads(path.read_text(encoding="utf-8"))["trees"][key]
        self.assertEqual(kept["tree"], "abcdef0", "this run overwrote a newer record of another run")

    # (8) both clauses together stay within 60 lines and 6000 bytes, warnings and the omission line included
    def test_8_both_clauses_together_stay_within_60_lines_and_6000_bytes(self):
        mod = self.module()
        rows = [f"  /a/long/path/to/a/worktree/number/{n:03d}/{'x' * 150} · branch · abcdef0 · 1 staged · 0 unstaged · "
                f"0 untracked · tree 1234567" for n in range(150)]
        wt = ["worktrees: 150 (read 150 · stale 0 · not read 0)"] + rows + [
            "WARNING: worktree cache had 2 bad records; they are read again"]
        ret = ["recent returns: 10 of 30"] + [f"  agent-{n}-1.md · 100 bytes · 2020-01-01T00:00Z" for n in range(10)]
        with mock.patch.object(mod, "worktree_facts", return_value=wt), mock.patch.object(mod, "returns_facts", return_value=ret):
            lines = mod.facts_lines(self.repo, str(self.repo))
        text = "\n".join(lines) + "\n"
        self.assertLessEqual(len(lines), 60)
        self.assertLessEqual(len(text.encode("utf-8")), 6000)
        self.assertIn(wt[-1], lines, "the warning was cut")
        self.assertTrue(lines[0].startswith("worktrees: 150"))
        self.assertEqual(lines[-12:-1], ret, "the returns clause was cut")
        omitted = next(ln for ln in lines if ln.startswith("… and "))
        shown = len([ln for ln in lines if ln.startswith("  /a/long")])
        self.assertEqual(omitted, f"… and {150 - shown} more")

    def test_8_a_real_run_with_many_changed_trees_stays_within_the_limits(self):
        for tree in self.add_trees(48):
            (tree / "a.txt").write_text("changed\n", encoding="utf-8")
        mod = self.module()
        lines = mod.facts_lines(self.repo, str(self.repo))
        self.assertLessEqual(len(lines), 60)
        self.assertLessEqual(len(("\n".join(lines) + "\n").encode("utf-8")), 6000)
        self.assertTrue(lines[0].startswith("worktrees: 49 "))

    # (9) a tree that is tried and not finished goes behind the ones not yet tried
    def test_9_trees_that_never_finish_do_not_take_the_workers_every_run(self):
        mod = self.module()
        clock = FakeClock()
        trees = self.fake_trees(5)
        stuck = trees[0]["path"]  # first in the list, as many stuck trees as workers (1)

        def probe(tree, deadline, prev):
            if tree["path"] == stuck:  # a read that never ends: it uses the whole budget of the run
                clock.now += 1000.0
                raise subprocess.TimeoutExpired("git", 1000.0)
            clock.now += 1.0
            return fake_record(tree)

        with mock.patch.object(mod, "list_worktrees", lambda top, left: trees):
            first = mod.worktree_facts(self.repo, str(self.repo), total_budget=10.0, tree_budget=10.0,
                                       clock=clock, workers=1, probe=probe)
            second = mod.worktree_facts(self.repo, str(self.repo), total_budget=10.0, tree_budget=10.0,
                                        clock=clock, workers=1, probe=probe)
        self.assertEqual(first[0], "worktrees: 5 (read 0 · stale 0 · not read 5)")
        self.assertEqual(second[0], "worktrees: 5 (read 4 · stale 0 · not read 1)")


class Counter:
    """A clock that moves one fake second at every look at it."""

    def __init__(self):
        self.n = 0

    def __call__(self):
        self.n += 1
        return float(self.n)


class FakeEntry:
    def __init__(self, name, mtime=1_600_000_000, size=10):
        self.name, self.mtime, self.size = name, mtime, size

    def is_file(self, follow_symlinks=True):
        return True

    def stat(self, follow_symlinks=True):
        return types.SimpleNamespace(st_mtime=self.mtime, st_size=self.size)


class FakeScan:
    def __init__(self, entries):
        self.entries = entries

    def __enter__(self):
        return iter(self.entries)

    def __exit__(self, *exc):
        return False


class FixPass3(FactsCase):
    """Fix pass 3: one strict record check, index content digest, merge by field, returns clause limits. Nothing here
    waits on real time or needs real git where a stub can answer."""

    def returns_dir(self):
        folder = self.home / ".claude" / "state" / "returns" / SID
        folder.mkdir(parents=True)
        return folder

    def returns_with(self, mod, entries, **kw):
        home = {"HOME": str(self.home), "USERPROFILE": str(self.home), "CLAUDE_CODE_SESSION_ID": SID}
        with mock.patch.dict(os.environ, home), mock.patch.object(os, "scandir", lambda folder: FakeScan(entries)):
            return mod.returns_facts(**kw)

    # (a) one strict validator for every record that is read
    def test_a_every_bad_cache_record_is_dropped_by_one_check_and_the_clause_stays(self):
        mod = self.module()
        trees = self.fake_trees(15)
        base = cached()
        bad = [
            {"tried": 1, "ts": None},
            {"tried": 10 ** 400},
            cached(ts=10 ** 400),
            cached(tree="?"),
            cached(tree="abc12"),
            cached(tree="ZZZZZZZ"),
            cached(extra=1),
            {k: v for k, v in base.items() if k != "at"},
            cached(staged=-1),
            cached(staged=True),
            {"tried": 1, "branch": "x"},
            cached(ts=float("nan")),
            cached(idx="short"),
        ]
        records = {trees[n]["path"]: rec for n, rec in enumerate(bad)}
        records[trees[13]["path"]] = cached()  # good: stays, and shows as stale when its tree cannot be read
        path = mod.worktree_cache_path(str(self.repo))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"trees": records}), encoding="utf-8")
        failing = trees[13]["path"]

        def probe(tree, deadline, prev):
            if tree["path"] == failing:
                raise subprocess.TimeoutExpired("git", 1)
            return fake_record(tree)

        with mock.patch.object(mod, "list_worktrees", lambda top, left: trees):
            lines = mod.worktree_facts(self.repo, str(self.repo), clock=FakeClock(), workers=1, probe=probe)
            again = mod.worktree_facts(self.repo, str(self.repo), clock=FakeClock(), workers=1, probe=probe)
        self.assertEqual(lines[0], "worktrees: 15 (read 14 · stale 1 · not read 0)")
        self.assertEqual([ln for ln in lines if ln.startswith("WARNING:")],
                         ["WARNING: worktree cache had 13 bad records; they are read again"])
        self.assertEqual([ln for ln in again if ln.startswith("WARNING:")], [], "the cache was not repaired")

    # (b) a cached tree id is reused only for the same index content
    def test_b_a_cached_tree_id_is_reused_only_when_the_index_content_is_the_same(self):
        mod = self.module()
        trees = []
        for name, content in (("a", b"AAAA"), ("b", b"CCCC")):
            folder = self.tmp / name
            (folder / ".git").mkdir(parents=True)
            (folder / ".git" / "index").write_bytes(content)
            trees.append({"path": str(folder), "head": "abcdef0", "branch": name})
        calls = []

        def git(cwd, args, timeout, env_extra=None):  # made-up git: no status changes; a tree id from the index bytes
            calls.append((Path(cwd).name, args[0]))
            if args[0] == "status":
                return 0, ""
            data = Path(env_extra["GIT_INDEX_FILE"]).read_bytes()
            return 0, hashlib.sha1(data).hexdigest() + "\n"

        with mock.patch.object(mod, "list_worktrees", lambda top, left: trees), mock.patch.object(mod, "timed_git", git):
            first = mod.worktree_facts(self.repo, str(self.repo))
            index = self.tmp / "a" / ".git" / "index"
            before = index.stat()
            index.write_bytes(b"BBBB")  # the same size, other content, and the mtime put back
            os.utime(index, ns=(before.st_atime_ns, before.st_mtime_ns))
            calls.clear()
            second = mod.worktree_facts(self.repo, str(self.repo))
        row_a = next(ln for ln in second if ln.startswith(f"  {self.tmp / 'a'} "))
        self.assertIn(f"tree {hashlib.sha1(b'BBBB').hexdigest()[:7]}", row_a)
        self.assertEqual([c for c in calls if c[1] == "write-tree"], [("a", "write-tree")], "b was hashed again or a was not")
        self.assertIn(f"tree {hashlib.sha1(b'AAAA').hexdigest()[:7]}", next(ln for ln in first if f"{self.tmp / 'a'} " in ln))

    # (c) merging two runs' cache: values from the newer read, tried from the later try, keys of the current trees
    def test_c_the_merge_takes_values_by_ts_and_tried_by_max_over_the_current_trees(self):
        mod = self.module()
        path = mod.worktree_cache_path(str(self.repo))
        path.parent.mkdir(parents=True, exist_ok=True)
        latest = {"/fake/a": cached(ts=20.0, tried=20.0, tree="bbbbbbb"), "/fake/x": cached(ts=5.0, tried=5.0),
                  "/fake/gone": cached(), "/fake/n": cached(ts=60.0, tried=95.0, tree="ccccccc")}
        path.write_text(json.dumps({"trees": latest}), encoding="utf-8")
        ours = {"/fake/a": cached(ts=10.0, tried=30.0, tree="aaaaaaa"),  # a failed try on old data
                "/fake/c": {"tried": 40.0},  # tried, never read
                "/fake/n": cached(ts=70.0, tried=70.0, tree="ddddddd")}  # read later than the other run's read
        warnings = []
        mod.write_worktree_cache(path, ours, warnings, {"/fake/a", "/fake/c", "/fake/x", "/fake/n"})
        got = json.loads(path.read_text(encoding="utf-8"))["trees"]
        self.assertEqual(warnings, [])
        self.assertEqual((got["/fake/a"]["tree"], got["/fake/a"]["ts"], got["/fake/a"]["tried"]), ("bbbbbbb", 20.0, 30.0))
        self.assertEqual((got["/fake/n"]["tree"], got["/fake/n"]["ts"], got["/fake/n"]["tried"]), ("ddddddd", 70.0, 95.0))
        self.assertEqual(got["/fake/c"], {"tried": 40.0})
        self.assertEqual(sorted(got), ["/fake/a", "/fake/c", "/fake/n", "/fake/x"], "keys are the current trees of both sides")

    # (d) the returns clause is inside the byte limit, the omission line is measured in bytes, the scan has a deadline
    def test_d_returns_with_escaped_names_stay_inside_the_byte_limit(self):
        mod = self.module()
        self.returns_dir()
        entries = [FakeEntry("\udcff" * 120 + f"{n}.md", mtime=1_600_000_000 + n) for n in range(10)]
        ret = self.returns_with(mod, entries)
        wt = ["worktrees: 150 (read 150 · stale 0 · not read 0)"] + [
            f"  /a/long/path/{n:03d}/{'x' * 150} · branch · abcdef0 · 1 staged · 0 unstaged · 0 untracked · tree 1234567"
            for n in range(150)]
        with mock.patch.object(mod, "worktree_facts", return_value=wt), mock.patch.object(mod, "returns_facts", return_value=ret):
            lines = mod.facts_lines(self.repo, str(self.repo))
        self.assertTrue(all(c.isprintable() for ln in ret for c in ln))
        self.assertLessEqual(len(lines), 60)
        self.assertLessEqual(len(("\n".join(lines) + "\n").encode("utf-8")), 6000)
        self.assertEqual(lines[-len(ret):], ret, "the returns clause was cut")

    def test_d_the_omission_line_is_measured_in_utf8_bytes(self):
        mod = self.module()
        rows = ["  " + "x" * 98 for _ in range(19)]  # 100 bytes and a newline each
        wt = ["worktrees: 20"] + rows
        # header 13+1, 5 rows 5*101, the omission line "… and 15 more": 13 characters, 15 bytes, and a newline
        with mock.patch.object(mod, "worktree_facts", return_value=wt), mock.patch.object(mod, "returns_facts", return_value=[]):
            lines = mod.facts_lines(self.repo, str(self.repo), max_bytes=14 + 5 * 101 + 16)
        self.assertEqual(lines[0], "worktrees: 20")
        self.assertEqual(len([ln for ln in lines if ln.startswith("  x")]), 5)
        self.assertEqual(lines[-1], "… and 14 more")
        self.assertEqual(len(("\n".join(lines) + "\n").encode("utf-8")), 14 + 5 * 101 + 16)  # exactly the limit
        with mock.patch.object(mod, "worktree_facts", return_value=wt), mock.patch.object(mod, "returns_facts", return_value=[]):
            lines = mod.facts_lines(self.repo, str(self.repo), max_bytes=14 + 5 * 101 + 15)  # one byte less
        self.assertEqual(len([ln for ln in lines if ln.startswith("  x")]), 4)
        self.assertLessEqual(len(("\n".join(lines) + "\n").encode("utf-8")), 14 + 5 * 101 + 15)

    def test_d_the_scan_of_the_returns_folder_stops_at_its_deadline_and_says_so(self):
        mod = self.module()
        self.returns_dir()
        entries = [FakeEntry(f"agent-{n:03d}-1.md", mtime=1_600_000_000 + n) for n in range(100)]
        lines = self.returns_with(mod, entries, left=5.0, clock=Counter())
        self.assertEqual(lines[0], "recent returns: 4 of 4+ (scan stopped at the time limit)")
        none = self.returns_with(mod, [FakeEntry(f"x{n}.txt") for n in range(100)], left=5.0, clock=Counter())
        self.assertEqual(none, ["recent returns: scan stopped at the time limit; none found in the part scanned"])
        capped = self.returns_with(mod, [FakeEntry(f"x{n}.txt") for n in range(100)])
        self.assertEqual(capped, [])  # a whole folder with no return in it says nothing

    def test_d_the_returns_scan_gets_what_the_worktree_clause_left_of_the_total_budget(self):
        mod = self.module()
        clock = FakeClock()
        got = []

        def worktrees(*args, **kwargs):
            clock.now += 2.0
            return []

        def returns(left=None, clock=None):
            got.append(left)
            return []

        with mock.patch.object(mod, "worktree_facts", worktrees), mock.patch.object(mod, "returns_facts", returns):
            mod.facts_lines(self.repo, str(self.repo), clock=clock, total_budget=2.6)
        self.assertEqual(len(got), 1)
        self.assertAlmostEqual(got[0], 0.6)


if __name__ == "__main__":
    unittest.main()
