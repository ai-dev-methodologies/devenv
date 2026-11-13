"""Tests for scripts/records_move.py (moving the ignored records of a linked worktree into the main worktree).

Every test builds a temporary repository with `/.improve/` ignored, `records_root: .improve` in the project rules
file, a registry pair in `.improve/engine/`, and a linked worktree on the branch `feat`; HOME is a temporary folder,
so no real rules file or record is read or written. The script is run as a process, except where a test injects an
OS error into one call (in-process, with `os.link` or `os.replace` patched).
"""
import contextlib
import errno
import hashlib
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

try:
    import fcntl
except ImportError:  # Windows: no lock (not supported by devenv)
    fcntl = None

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "records_move.py"
RECORDS = ROOT / "scripts" / "records.py"
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
DASH = "\u2014"
REGISTRY_HEAD = "# Report registry (engine)\n\n| Report | Status | Summary |\n|---|---|---|\n"
ROW_A = "| a | Completed 2026-11-12 10:00 | A |\n"
ROW_B = "| b | Completed 2026-11-12 10:01 | B |\n"
ROW_C = "| c | Completed 2026-11-12 10:02 | C |\n"
DEBT_MAIN = (
    "# Tech debt (engine)\n\n## Priority\n\n"
    f"- [ ] **TD-030**: thirty {DASH} Impact: x \u00b7 Source: s \u00b7 Created: 2026-11-01\n"
    "\n## Resolved\n"
    f"- [x] **TD-002**: closed {DASH} Resolved: 2026-11-02 10:00\n"
)
DEBT_EMPTY = "# Tech debt (engine)\n\n## Priority\n\n## Resolved\n"
NEW_ONE = f"- [ ] **TD-NEW**: one {DASH} Impact: x \u00b7 Source: s \u00b7 Created: 2026-11-12\n"
NEW_TWO = f"- [ ] **TD-NEW**: two names TD-NEW in its text {DASH} Impact: x \u00b7 Source: s \u00b7 Created: 2026-11-12\n"
# Runs records_move.main with the records module's `lock` wrapped so that it first creates a marker file: the test
# then knows the command has opened a record file and is about to wait for its lock.
SPY = (
    "import importlib.util, sys\n"
    "from pathlib import Path\n"
    "spec = importlib.util.spec_from_file_location('records_move_spy', sys.argv[1])\n"
    "mod = importlib.util.module_from_spec(spec)\n"
    "spec.loader.exec_module(mod)\n"
    "marker, real = Path(sys.argv[2]), mod.rec.lock\n"
    "def lock(fh):\n"
    "    marker.touch()\n"
    "    real(fh)\n"
    "mod.rec.lock = lock\n"
    "sys.exit(mod.main(sys.argv[3:]))\n"
)


def load():
    spec = importlib.util.spec_from_file_location("records_move_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.main = self.tmp / "main"
        self.wt = self.tmp / "wt"
        self.main.mkdir()
        self.git("init", "-q", "-b", "main")
        self.put(self.main / ".gitignore", "/.improve/\n/.claude/devenv.local.md\n")
        self.put(self.main / "a.txt", "a\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        self.put(self.main / ".claude" / "devenv.local.md", "## paths\nrecords_root: .improve\n")
        self.put(self.main / ".improve" / "engine" / "_registry.md", REGISTRY_HEAD + ROW_A + ROW_B)
        self.put(self.main / ".improve" / "engine" / "_tech-debt.md", DEBT_MAIN)
        self.git("worktree", "add", "-q", "-b", "feat", str(self.wt))
        self.n = 0

    # --- helpers -------------------------------------------------------------------------------------------
    def env(self):
        return dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8")

    def git(self, *args, repo=None, check=True):
        proc = subprocess.run(["git", *GIT_ID, "-C", str(repo or self.main), *args], capture_output=True, text=True,
                              encoding="utf-8", env=self.env(), timeout=60)
        if check and proc.returncode != 0:
            self.fail(f"git {' '.join(args)} exited {proc.returncode}: {proc.stderr}")
        return proc.stdout.strip()

    def wgit(self, *args, check=True):
        return self.git(*args, repo=self.wt, check=check)

    @staticmethod
    def put(path: Path, text: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        return path

    def record(self, rel: str, text: str, tree=None) -> Path:
        """A record file `<tree>/.improve/<rel>` (the worktree by default)."""
        return self.put((tree or self.wt) / ".improve" / rel, text)

    def pair(self, area="engine", registry=REGISTRY_HEAD, debt=DEBT_EMPTY, tree=None):
        self.record(f"{area}/_registry.md", registry, tree)
        self.record(f"{area}/_tech-debt.md", debt, tree)

    def commit_wt(self):
        self.n += 1
        self.put(self.wt / f"w{self.n}.txt", f"{self.n}\n")
        self.wgit("add", "-A")
        self.wgit("commit", "-q", "-m", f"w{self.n}")

    def merge(self):
        self.git("merge", "-q", "--no-ff", "--no-edit", "feat")

    def run_cli(self, command, target=None):
        return subprocess.run([sys.executable, str(SCRIPT), command, str(target or self.wt)], capture_output=True,
                              text=True, encoding="utf-8", env=self.env(), cwd=str(self.tmp), timeout=120)

    def call(self, command, target=None):
        """(exit code, stdout, stderr) of records_move.main in this process."""
        mod = load()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = mod.main([command, str(target or self.wt)], clock=lambda: datetime(2026, 11, 13, 9, 0))
        return code, out.getvalue(), err.getvalue()

    def snapshot(self) -> dict:
        root = self.main / ".improve"
        return {p.relative_to(root).as_posix(): sha(p) for p in sorted(root.rglob("*")) if p.is_file()}

    def main_file(self, rel: str) -> Path:
        return self.main / ".improve" / rel

    def text(self, rel: str) -> str:
        with self.main_file(rel).open("r", encoding="utf-8", newline="") as fh:
            return fh.read()

    def tsv_rows(self) -> list:
        path = self.main / ".improve" / "state" / "records-move.tsv"
        if not path.is_file():
            return []
        with path.open("r", encoding="utf-8", newline="") as fh:
            return [ln.split("\t") for ln in fh.read().splitlines() if ln]

    def merged_with(self, rel="engine/x-order.md", text="order x\n"):
        """The worktree's pair and one record file, committed work, merged with --no-ff."""
        self.pair()
        self.record(rel, text)
        self.commit_wt()
        self.merge()

    def assert_refused(self, proc, code, needle, before):
        self.assertEqual(code, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(needle, proc.stderr)
        self.assertEqual(before, self.snapshot())

    def tmp_files(self, area="engine"):
        return sorted(p.name for p in (self.main / ".improve" / area).glob(".records-move-*"))


class MergedTests(Case):
    """When records move: only after a --no-ff merge of a branch with commits of its own."""

    def test_apply_copies_new_area_files_after_merge(self):
        self.merged_with()
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(b"order x\n", self.main_file("engine/x-order.md").read_bytes())
        self.assertTrue((self.wt / ".improve" / "engine" / "x-order.md").is_file(), "the original stays")
        rows = self.tsv_rows()
        self.assertEqual(1, len(rows), rows)
        self.assertEqual(["refs/heads/feat", "engine/x-order.md", sha(self.main_file("engine/x-order.md"))],
                         rows[0][:3])
        self.assertRegex(rows[0][3], r"^\d{4}-\d\d-\d\d \d\d:\d\d$")

    def test_fast_forward_merge_is_refused(self):
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.commit_wt()
        before = self.snapshot()
        self.git("merge", "-q", "--ff-only", "feat")
        self.assert_refused(self.run_cli("apply"), 6, "--no-ff", before)

    def test_branch_synced_by_fast_forward_without_commits_is_refused(self):
        self.put(self.main / "m1.txt", "m1\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "m1")
        self.wgit("merge", "-q", "--ff-only", "main")
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.put(self.main / "m2.txt", "m2\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "m2")
        self.merge()
        before = self.snapshot()
        self.assert_refused(self.run_cli("apply"), 6, "", before)

    def other_branch(self):
        """A branch `other` with one commit made in the main worktree, not in main."""
        self.git("checkout", "-q", "-b", "other")
        self.put(self.main / "o.txt", "o\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "o1")
        self.git("checkout", "-q", "main")

    def test_branch_moved_to_another_branch_head_is_refused(self):
        self.other_branch()
        self.wgit("merge", "-q", "--ff-only", "other")
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.merge()
        parents = self.git("rev-list", "--parents", "-n", "1", "HEAD").split()
        self.assertEqual(self.wgit("rev-parse", "HEAD"), parents[2], "the second parent is the worktree HEAD")
        before = self.snapshot()
        self.assert_refused(self.run_cli("apply"), 6, "no commits of its own", before)

    def test_branch_rebased_onto_another_branch_is_refused(self):
        self.other_branch()
        self.wgit("rebase", "-q", "other")
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.merge()
        before = self.snapshot()
        self.assert_refused(self.run_cli("apply"), 6, "no commits of its own", before)

    def test_commit_then_reset_to_another_branch_is_refused(self):
        self.other_branch()
        self.commit_wt()
        self.wgit("reset", "-q", "--hard", "other")
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.merge()
        merge = self.git("rev-parse", "HEAD")[:7]
        before = self.snapshot()
        self.assert_refused(self.run_cli("apply"), 6, f"no commits of its own inside the merge {merge}", before)

    def test_branch_fast_forwarded_by_cherry_pick_is_refused(self):
        self.other_branch()
        self.wgit("cherry-pick", "--ff", "other")
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.merge()
        before = self.snapshot()
        self.assert_refused(self.run_cli("apply"), 6, "no commits of its own", before)

    def test_branch_rebased_by_pull_is_merged(self):
        self.commit_wt()
        self.put(self.main / "m1.txt", "m1\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "m1")
        self.wgit("pull", "-q", "--rebase", ".", "main")
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.merge()
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(b"order x\n", self.main_file("engine/x-order.md").read_bytes())

    def test_revert_only_branch_is_merged(self):
        self.put(self.main / "b.txt", "b\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "add b")
        self.wgit("merge", "-q", "--ff-only", "main")
        self.wgit("revert", "--no-edit", "HEAD")
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.merge()
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(b"order x\n", self.main_file("engine/x-order.md").read_bytes())

    def test_pull_rebase_without_commits_is_refused(self):
        self.other_branch()
        self.wgit("pull", "-q", "--rebase", ".", "other")
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.merge()
        before = self.snapshot()
        self.assert_refused(self.run_cli("apply"), 6, "no commits of its own", before)

    def test_branch_rebased_with_its_own_commits_is_merged(self):
        self.commit_wt()
        self.put(self.main / "m1.txt", "m1\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "m1")
        self.wgit("rebase", "-q", "main")
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.merge()
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(b"order x\n", self.main_file("engine/x-order.md").read_bytes())

    def test_branch_with_an_emptied_reflog_is_refused(self):
        self.merged_with()
        self.git("reflog", "expire", "--expire=now", "refs/heads/feat")
        self.wgit("reflog", "expire", "--expire=now", "HEAD")
        before = self.snapshot()
        self.assert_refused(self.run_cli("apply"), 6, "no commits of its own", before)

    def test_detached_head_worktree_is_refused(self):
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.commit_wt()
        self.wgit("checkout", "-q", "--detach")
        before = self.snapshot()
        for command in ("check", "apply"):
            with self.subTest(command=command):
                self.assert_refused(self.run_cli(command), 6, "detached HEAD", before)

    def test_apply_refuses_an_unmerged_branch(self):
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.commit_wt()
        before = self.snapshot()
        self.assert_refused(self.run_cli("apply"), 6, "not merged", before)

    def test_apply_refuses_an_empty_branch(self):
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        before = self.snapshot()
        self.assert_refused(self.run_cli("apply"), 6, "no commits of its own", before)

    def test_apply_refuses_untracked_files_in_the_worktree(self):
        self.merged_with()
        self.put(self.wt / "new_code.py", "print(1)\n")
        before = self.snapshot()
        self.assert_refused(self.run_cli("apply"), 6, "untracked", before)

    def test_apply_refuses_uncommitted_tracked_changes(self):
        self.merged_with()
        self.put(self.wt / "a.txt", "changed\n")
        before = self.snapshot()
        self.assert_refused(self.run_cli("apply"), 6, "uncommitted", before)

    def test_squash_merge_and_commits_after_the_merge_leave_records_behind(self):
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.commit_wt()
        before = self.snapshot()
        self.git("merge", "-q", "--squash", "feat")
        self.git("commit", "-q", "-m", "squashed")
        self.assert_refused(self.run_cli("apply"), 6, "squash", before)
        self.merge()
        self.commit_wt()
        self.assert_refused(self.run_cli("apply"), 6, "squash", before)

    def test_a_merge_in_progress_in_the_main_worktree_is_refused(self):
        self.merged_with()
        self.put(self.wt / "a.txt", "theirs\n")
        self.wgit("commit", "-q", "-am", "theirs")
        self.put(self.main / "a.txt", "ours\n")
        self.git("commit", "-q", "-am", "ours")
        self.git("merge", "--no-ff", "--no-edit", "feat", check=False)
        self.assertTrue((self.main / ".git" / "MERGE_HEAD").is_file())
        before = self.snapshot()
        self.assert_refused(self.run_cli("apply"), 6, "merge is in progress", before)


class PlanTests(Case):
    """What moves where: copies, registry rows, tech debt lines, skips and conflicts."""

    def test_check_lists_the_plan_and_writes_nothing(self):
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        before = self.snapshot()
        proc = self.run_cli("check")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("copy engine/x-order.md", proc.stdout.splitlines())
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.main / ".improve" / "state").exists())

    def test_registry_rows_are_appended_never_overwritten(self):
        original = self.main_file("engine/_registry.md").read_bytes()
        self.pair(registry=REGISTRY_HEAD + ROW_B + ROW_C)
        self.commit_wt()
        self.merge()
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("append engine/_registry.md 1 rows", proc.stdout)
        self.assertEqual(original + ROW_C.encode("utf-8"), self.main_file("engine/_registry.md").read_bytes())

    def test_new_tech_debt_lines_get_the_next_number_before_resolved(self):
        self.pair(debt=DEBT_EMPTY.replace("## Resolved", NEW_ONE + NEW_TWO + "\n## Resolved"))
        self.commit_wt()
        self.merge()
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("number engine/_tech-debt.md TD-NEW -> TD-031", proc.stdout)
        self.assertIn("number engine/_tech-debt.md TD-NEW -> TD-032", proc.stdout)
        expected = DEBT_MAIN.replace(
            "Created: 2026-11-01\n",
            "Created: 2026-11-01\n" + NEW_ONE.replace("TD-NEW", "TD-031") + NEW_TWO.replace("**TD-NEW**", "**TD-032**"))
        self.assertEqual(expected, self.text("engine/_tech-debt.md"))
        self.assertIn("two names TD-NEW in its text", self.text("engine/_tech-debt.md"))

    def test_open_and_resolved_numbered_lines_go_to_their_sections(self):
        opened = f"- [ ] **TD-040**: forty {DASH} Impact: x \u00b7 Source: s \u00b7 Created: 2026-11-12\n"
        closed = f"- [x] **TD-030**: done {DASH} Resolved: 2026-11-12 12:00\n"
        self.pair(debt=DEBT_EMPTY.replace("## Resolved\n", opened + "\n## Resolved\n" + closed))
        self.commit_wt()
        self.merge()
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        expected = DEBT_MAIN.replace("Created: 2026-11-01\n", "Created: 2026-11-01\n" + opened) + closed
        self.assertEqual(expected, self.text("engine/_tech-debt.md"))

    def test_apply_twice_changes_nothing(self):
        self.pair(registry=REGISTRY_HEAD + ROW_C, debt=DEBT_EMPTY.replace("## Resolved", NEW_ONE + "## Resolved"))
        self.record("engine/x-order.md", "order x\n")
        self.commit_wt()
        self.merge()
        self.assertEqual(0, self.run_cli("apply").returncode)
        after = self.snapshot()
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(after, self.snapshot())
        check = self.run_cli("check")
        self.assertEqual(0, check.returncode)
        self.assertEqual([], [ln for ln in check.stdout.splitlines() if ln.split(" ")[0] in ("copy", "append",
                                                                                               "number", "add")])

    def test_rerun_completes_a_partial_apply(self):
        self.merged_with()
        self.record("engine/y-return.md", "return y\n")
        self.commit_wt()
        self.merge()
        self.put(self.main_file("engine/x-order.md"), "order x\n")
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("skip engine/x-order.md (same)", proc.stdout)
        self.assertIn("copy engine/y-return.md", proc.stdout)
        self.assertEqual(b"return y\n", self.main_file("engine/y-return.md").read_bytes())
        self.assertEqual({"engine/x-order.md", "engine/y-return.md"}, {r[1] for r in self.tsv_rows()})

    def test_second_merge_skips_files_changed_in_main_only(self):
        self.merged_with()
        self.assertEqual(0, self.run_cli("apply").returncode)
        self.put(self.main_file("engine/x-order.md"), "order x, edited in main\n")
        self.commit_wt()
        check = self.run_cli("check")
        self.assertEqual(0, check.returncode, check.stdout + check.stderr)
        self.assertIn("skip engine/x-order.md (changed in main only)", check.stdout)
        self.merge()
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual("order x, edited in main\n", self.text("engine/x-order.md"))

    def test_second_merge_skips_files_removed_in_main(self):
        self.merged_with()
        self.assertEqual(0, self.run_cli("apply").returncode)
        archived = self.main_file("engine/archive/x-order.md")
        archived.parent.mkdir()
        self.main_file("engine/x-order.md").rename(archived)
        self.commit_wt()
        check = self.run_cli("check")
        self.assertEqual(0, check.returncode, check.stdout + check.stderr)
        self.assertIn("skip engine/x-order.md (moved before; gone from the main worktree)", check.stdout.splitlines())
        self.merge()
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertFalse(self.main_file("engine/x-order.md").exists())
        self.assertEqual(b"order x\n", archived.read_bytes())

    def test_numbered_line_with_another_text_in_main_is_a_conflict(self):
        other = f"- [ ] **TD-030**: something else {DASH} Impact: x · Source: s · Created: 2026-11-12\n"
        closed = f"- [x] **TD-002**: closed differently {DASH} Resolved: 2026-11-12 12:00\n"
        self.pair(debt=DEBT_EMPTY.replace("## Resolved\n", other + "\n## Resolved\n" + closed))
        self.commit_wt()
        self.merge()
        before = self.snapshot()
        proc = self.run_cli("apply")
        self.assertEqual(5, proc.returncode, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertIn("conflict engine/_tech-debt.md (TD-030 is another line in the main worktree)", lines)
        self.assertIn("conflict engine/_tech-debt.md (TD-002 is another line in the main worktree)", lines)
        self.assertEqual(before, self.snapshot())

    def test_new_area_with_a_closed_new_line_is_a_conflict(self):
        self.pair()
        closed = f"- [x] **TD-NEW**: opened and closed here {DASH} Resolved: 2026-11-12 12:00\n"
        self.pair("fresh", debt=DEBT_EMPTY.replace("(engine)", "(fresh)") + closed)
        before = self.snapshot()
        proc = self.run_cli("check")
        self.assertEqual(5, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("conflict fresh/_tech-debt.md (a closed TD-NEW line has no number to close", proc.stdout)
        self.assertEqual(before, self.snapshot())

    def test_second_merge_with_both_sides_changed_is_a_conflict(self):
        self.merged_with()
        self.assertEqual(0, self.run_cli("apply").returncode)
        self.put(self.main_file("engine/x-order.md"), "order x, edited in main\n")
        self.record("engine/x-order.md", "order x, edited in the worktree\n")
        before = self.snapshot()
        proc = self.run_cli("check")
        self.assertEqual(5, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("conflict engine/x-order.md", proc.stdout)
        self.assertEqual(before, self.snapshot())

    def test_same_name_different_content_is_a_conflict_and_writes_nothing(self):
        self.pair(registry=REGISTRY_HEAD + ROW_C)
        self.record("engine/x-order.md", "order x from the worktree\n")
        self.record("engine/z-new.md", "z\n")
        self.commit_wt()
        self.merge()
        self.put(self.main_file("engine/x-order.md"), "order x from main\n")
        before = self.snapshot()
        proc = self.run_cli("apply")
        self.assertEqual(5, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("conflict engine/x-order.md", proc.stdout)
        self.assertEqual(before, self.snapshot())

    def test_resolved_new_tech_debt_line_is_a_conflict(self):
        closed = f"- [x] **TD-NEW**: opened and closed here {DASH} Resolved: 2026-11-12 12:00\n"
        self.pair(debt=DEBT_EMPTY + closed)
        self.commit_wt()
        self.merge()
        before = self.snapshot()
        proc = self.run_cli("apply")
        self.assertEqual(5, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("conflict engine/_tech-debt.md", proc.stdout)
        self.assertEqual(before, self.snapshot())

    def test_new_area_is_copied_with_its_registry_pair(self):
        self.pair()
        registry = "# Report registry (review)\n\n| Report | Status | Summary |\n|---|---|---|\n" + ROW_C
        debt = DEBT_EMPTY.replace("(engine)", "(review)").replace("## Resolved", NEW_ONE + NEW_TWO + "\n## Resolved")
        self.pair("review", registry=registry, debt=debt)
        self.record("review/r-order.md", "order r\n")
        self.commit_wt()
        self.merge()
        check = self.run_cli("check")
        self.assertEqual(0, check.returncode, check.stdout + check.stderr)
        self.assertIn("copy review/_registry.md (new area)", check.stdout)
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(registry, self.text("review/_registry.md"))
        self.assertEqual(debt.replace("**TD-NEW**: one", "**TD-001**: one").replace("**TD-NEW**: two",
                                                                                     "**TD-002**: two"),
                         self.text("review/_tech-debt.md"))
        self.assertEqual(b"order r\n", self.main_file("review/r-order.md").read_bytes())
        after = self.snapshot()
        self.assertEqual(0, self.run_cli("apply").returncode)
        self.assertEqual(after, self.snapshot())


class WriteErrorTests(Case):
    """A failed write leaves the main worktree's files whole, and the same command finishes the move."""

    def test_copy_write_error_leaves_no_file_and_rerun_finishes(self):
        self.merged_with()
        with mock.patch("os.link", side_effect=OSError(errno.EIO, "injected")):
            code, out, err = self.call("apply")
        self.assertEqual(1, code, out + err)
        self.assertFalse(self.main_file("engine/x-order.md").exists())
        self.assertEqual([], self.tmp_files())
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(b"order x\n", self.main_file("engine/x-order.md").read_bytes())

    def test_hard_links_unsupported_is_a_configuration_stop(self):
        self.merged_with()
        before = self.snapshot()
        with mock.patch("os.link", side_effect=OSError(errno.ENOTSUP, "injected")):
            code, out, err = self.call("apply")
        self.assertEqual(3, code, out + err)
        self.assertIn("hard links unsupported", err)
        self.assertEqual(before, self.snapshot())
        self.assertEqual([], self.tmp_files())

    def test_tech_debt_write_error_keeps_the_original(self):
        self.pair(debt=DEBT_EMPTY.replace("## Resolved", NEW_ONE + "## Resolved"))
        self.commit_wt()
        self.merge()
        original = self.main_file("engine/_tech-debt.md").read_bytes()
        with mock.patch("os.replace", side_effect=OSError(errno.EIO, "injected")):
            code, out, err = self.call("apply")
        self.assertEqual(1, code, out + err)
        self.assertEqual(original, self.main_file("engine/_tech-debt.md").read_bytes())
        self.assertEqual([], self.tmp_files() + [p for p in os.listdir(self.main_file("engine")) if p.endswith(".tmp")])
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(1, self.text("engine/_tech-debt.md").count("**: one "))

    def test_registry_write_error_keeps_the_original(self):
        self.pair(registry=REGISTRY_HEAD + ROW_C)
        self.commit_wt()
        self.merge()
        original = self.main_file("engine/_registry.md").read_bytes()
        with mock.patch("os.replace", side_effect=OSError(errno.EIO, "injected")):
            code, out, err = self.call("apply")
        self.assertEqual(1, code, out + err)
        self.assertEqual(original, self.main_file("engine/_registry.md").read_bytes())
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(1, self.text("engine/_registry.md").count(ROW_C))

    def test_stale_temporary_files_are_removed(self):
        self.merged_with()
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        stale = self.put(self.main_file(f"engine/.records-move-{dead.pid}-abc.tmp"), "half\n")
        live = self.put(self.main_file(f"engine/.records-move-{os.getpid()}-def.tmp"), "busy\n")
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertFalse(stale.exists())
        self.assertTrue(live.exists(), "a temporary file of a running process stays")
        self.assertIn(f"removed stale engine/{stale.name}", proc.stdout)

    @unittest.skipIf(fcntl is None, "no fcntl")
    def test_records_add_at_once_keeps_both_rows(self):
        self.pair(registry=REGISTRY_HEAD + ROW_C)
        self.commit_wt()
        self.merge()
        path = self.main_file("engine/_registry.md")
        marker = self.tmp / "locking"
        with open(path, "a+", encoding="utf-8", newline="\n") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            mover = subprocess.Popen([sys.executable, "-c", SPY, str(SCRIPT), str(marker), "apply", str(self.wt)],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                     env=self.env(), cwd=str(self.tmp))
            self.addCleanup(lambda: mover.poll() is None and mover.kill())
            deadline = time.monotonic() + 60
            while not marker.exists() and mover.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(marker.exists(), "apply never took the registry lock")
            adder = subprocess.Popen([sys.executable, str(RECORDS), "add", str(self.main), "engine", "late",
                                      "Completed", "from add"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, encoding="utf-8", env=self.env(), cwd=str(self.tmp))
            self.addCleanup(lambda: adder.poll() is None and adder.kill())
            time.sleep(0.5)
            self.assertIsNone(mover.poll(), "apply wrote while another writer held the lock")
            held.write("| held | Completed 2026-11-12 10:03 | held |\n")
            held.flush()
        out, err = mover.communicate(timeout=60)
        self.assertEqual(0, mover.returncode, out + err)
        out, err = adder.communicate(timeout=60)
        self.assertEqual(0, adder.returncode, out + err)
        text = self.text("engine/_registry.md")
        for row in (ROW_A, ROW_B, ROW_C, "| held | Completed 2026-11-12 10:03 | held |\n"):
            self.assertEqual(1, text.count(row), text)
        self.assertEqual(1, text.count("| late | Completed "), text)


class ConfigurationTests(Case):
    """What is skipped, and what stops with exit 2 or 3 before anything is written."""

    def test_only_the_state_folder_is_skipped(self):
        self.pair()
        self.record("state/review-rounds.tsv", "x\n")
        self.commit_wt()
        self.merge()
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("skip state", proc.stdout.splitlines())
        self.assertFalse((self.main / ".improve" / "state" / "review-rounds.tsv").exists())

    def test_non_record_files_are_skipped(self):
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.record("engine/.DS_Store", "wt")
        self.record(".DS_Store", "top")
        self.record("engine/._tech-debt.md.ab12cd.tmp", "half")
        self.record("engine/.records-move-99999-zz.tmp", "half")
        self.put(self.main_file("engine/.DS_Store"), "main")
        self.commit_wt()
        self.merge()
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        for shown in (".DS_Store", "engine/.DS_Store", "engine/._tech-debt.md.ab12cd.tmp",
                      "engine/.records-move-99999-zz.tmp"):
            self.assertIn(f"skip {shown} (not a record)", lines)
        self.assertEqual("main", self.text("engine/.DS_Store"))
        self.assertFalse(self.main_file("engine/._tech-debt.md.ab12cd.tmp").exists())
        self.assertFalse(self.main_file("engine/.records-move-99999-zz.tmp").exists())
        self.assertEqual(b"order x\n", self.main_file("engine/x-order.md").read_bytes())

    def test_folder_with_a_name_records_refuses_is_refused(self):
        self.pair()
        before = self.snapshot()
        for name in ("Review", "my area"):
            with self.subTest(name=name):
                self.pair(name)
                self.assert_refused(self.run_cli("check"), 3, f".improve/{name}: not an area name", before)
                shutil.rmtree(self.wt / ".improve" / name)

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "permissions not enforced")
    def test_unreadable_folder_in_an_area_is_an_os_error(self):
        self.pair()
        sub = self.record("engine/sub/verdict.md", "v\n").parent
        os.chmod(sub, 0)
        self.addCleanup(os.chmod, sub, 0o755)
        before = self.snapshot()
        self.assert_refused(self.run_cli("check"), 1, "cannot read", before)

    @unittest.skipIf(os.name == "nt", "no tab in Windows file names")
    def test_file_name_with_a_tab_or_line_break_is_refused(self):
        self.pair()
        self.record("engine/a\tb.md", "x\n")
        before = self.snapshot()
        self.assert_refused(self.run_cli("check"), 3, "a tab or line break in the name", before)

    def test_records_move_tsv_through_a_link_is_refused_before_writing(self):
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        os.symlink(elsewhere, self.main / ".improve" / "state")
        self.merged_with()
        before = self.snapshot()
        self.assert_refused(self.run_cli("apply"), 3, "records-move.tsv", before)
        self.assertEqual([], os.listdir(elsewhere))

    def test_area_ignored_without_the_records_root_is_refused(self):
        ignore = "/.improve/engine/\n/.claude/devenv.local.md\n"
        self.put(self.main / ".gitignore", ignore)
        self.put(self.wt / ".gitignore", ignore)
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        before = self.snapshot()
        self.assert_refused(self.run_cli("check"), 3, "is ignored in the worktree", before)

    def test_records_root_not_ignored_in_the_worktree_branch_is_refused(self):
        self.put(self.wt / ".gitignore", "/.claude/devenv.local.md\n")
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        before = self.snapshot()
        for command in ("check", "apply"):
            with self.subTest(command=command):
                self.assert_refused(self.run_cli(command), 3, "not ignored in the worktree's branch", before)

    def test_folder_without_a_registry_pair_is_refused(self):
        self.pair()
        self.record("notes/a.md", "a\n")
        before = self.snapshot()
        self.assert_refused(self.run_cli("check"), 3, "records init", before)

    def test_file_at_the_records_root_top_is_refused(self):
        self.pair()
        self.record("loose.md", "a\n")
        before = self.snapshot()
        self.assert_refused(self.run_cli("check"), 3, "loose.md", before)

    def test_worktree_with_its_own_records_root_is_refused(self):
        self.pair()
        self.put(self.wt / ".claude" / "devenv.local.md", "## paths\nrecords_root: .rec\n")
        before = self.snapshot()
        self.assert_refused(self.run_cli("check"), 3, "records_root differs", before)

    def test_tracked_record_file_is_refused(self):
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        self.wgit("add", "-f", ".improve/engine/x-order.md")
        self.wgit("commit", "-q", "-m", "tracked record")
        self.merge()
        before = self.snapshot()
        self.assert_refused(self.run_cli("apply"), 3, "tracked", before)

    def test_tracked_records_root_moves_nothing(self):
        self.put(self.main / ".gitignore", "/.claude/devenv.local.md\n")
        self.put(self.wt / ".gitignore", "/.claude/devenv.local.md\n")
        self.pair()
        self.record("engine/x-order.md", "order x\n")
        before = self.snapshot()
        proc = self.run_cli("check")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("tracked records root", proc.stdout)
        self.assertEqual(before, self.snapshot())

    def test_symlink_in_an_area_is_refused(self):
        self.pair()
        os.symlink("../../a.txt", self.wt / ".improve" / "engine" / "link.md")
        before = self.snapshot()
        self.assert_refused(self.run_cli("check"), 3, "link", before)

    def test_main_tech_debt_without_resolved_is_refused(self):
        self.put(self.main_file("engine/_tech-debt.md"), "# Tech debt (engine)\n\n## Priority\n")
        self.pair(debt=DEBT_EMPTY.replace("## Resolved", NEW_ONE + "## Resolved"))
        before = self.snapshot()
        self.assert_refused(self.run_cli("check"), 3, "## Resolved", before)

    def test_main_worktree_argument_is_refused(self):
        proc = self.run_cli("check", self.main)
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("linked worktree", proc.stderr)

    def test_no_records_folder_in_the_worktree_is_nothing_to_move(self):
        proc = self.run_cli("apply")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("nothing to move", proc.stdout)

    def test_records_move_follows_the_cross_platform_conditions(self):
        sys.path.insert(0, str(ROOT / "tests"))
        self.addCleanup(sys.path.remove, str(ROOT / "tests"))
        import test_crossplatform
        with SCRIPT.open("r", encoding="utf-8") as fh:
            self.assertEqual([], test_crossplatform.scan(fh.read()))


if __name__ == "__main__":
    unittest.main()
