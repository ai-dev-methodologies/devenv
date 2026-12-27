"""Tests for scripts/handoff_state.py (new state-block, resume and warning behavior).

Item ids in test names (H1, G1, A4, ...) refer to the review verdict and to
scratch/new-format-spec.md. Every run uses a fake HOME so the real ~/.claude is
never read or written.

Assumed interface (not in the current code):
  - HANDOFF_CHECKER: environment variable holding the path of the checker script.
    The script runs it as `<python> $HANDOFF_CHECKER <handoff path>`, like the
    default scripts/check_handoff.py.
  - Warnings and the checker stderr excerpt may go to stdout or stderr; tests read
    both streams together.
"""
import hashlib
import importlib.util
import json
import os
import re
import runpy
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from datetime import date
from fnmatch import fnmatch
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "handoff_state.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "state"
TEMPLATE = Path(__file__).resolve().parent / "fixtures" / "check" / "template.md"
SYSTEM_PY = Path("/usr/bin/python3")
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
LOCK = "package-lock.json"


class StateTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.handoffs = self.home / ".claude" / "handoffs"
        self.handoffs.mkdir(parents=True)
        self.repo = self.tmp / "proj"
        self.repo.mkdir()
        self.script = SCRIPT

    def use_scripts_without_budget(self):
        """Run a copy of scripts/ that has no context_budget*.py, so a budget script planted under
        HOME/.claude/scripts/ is the one found (the engine's own copy sits next to handoff_state.py and wins)."""
        folder = self.tmp / "engine-scripts"
        folder.mkdir()
        for path in (ROOT / "scripts").glob("*.py"):
            if not path.name.startswith("context_budget"):
                (folder / path.name).write_bytes(path.read_bytes())
        self.script = folder / "handoff_state.py"

    # --- helpers -----------------------------------------------------------
    @staticmethod
    def with_lean_default(stdout, after):
        """`stdout` of a version before order leanon with the one line it now adds with no state file (lean mode on
        by default), `lean-mode: on (default)`, right after the last line that starts with `after`: the state block's
        last line (`diffstat:` without --resume, `lockfile changed:` with it)."""
        lines = stdout.splitlines(True)
        at = max(n for n, ln in enumerate(lines) if ln.startswith(after))
        return "".join(lines[:at + 1] + ["lean-mode: on (default)\n"] + lines[at + 1:])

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

    def init_repo(self, files):
        """git init, then commit `files` (name -> text). Branch is main."""
        self.git("init", "-q", "-b", "main")
        (self.repo / ".git" / "info").mkdir(parents=True, exist_ok=True)  # hofhome-u1: K2
        with (self.repo / ".git" / "info" / "exclude").open("a", encoding="utf-8") as f:  # hofhome-u1: K2
            f.write("/.devenv-handoff/\n")  # hofhome-u1: K2
        for name, text in files.items():
            p = self.repo / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8", newline="\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")

    def write(self, name, text):
        p = self.repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")

    def run_state(self, *args, extra_env=None, cwd=None):
        return subprocess.run(
            [sys.executable, str(self.script), str(cwd or self.repo), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=self.env(**(extra_env or {})), cwd=str(self.tmp),
        )

    def write_handoff(self, name, text, mtime=None):
        p = self.handoffs / name
        p.write_text(text, encoding="utf-8", newline="\n")
        if mtime is not None:
            os.utime(p, (mtime, mtime))
        return p

    def fixture_text(self, name, toplevel=None):
        text = (FIXTURES / name).read_text(encoding="utf-8")
        return text.replace("@@TOPLEVEL@@", toplevel or self.repo.as_posix())

    def valid_handoff_text(self, branch="main", toplevel=None, head="none"):
        text = self.fixture_text("handoff_valid.md", toplevel)
        return text.replace("@@BRANCH@@", branch).replace("@@HEAD@@", head)

    def project_status_name(self, folder, key):
        return f"{folder}-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:8]}.status.txt"

    @staticmethod
    def lines_with(text, prefix):
        return [ln for ln in text.splitlines() if ln.startswith(prefix)]

    @staticmethod
    def combined(proc):
        return proc.stdout + "\n" + proc.stderr


# --- H1: porcelain parsing and lockfile detection ----------------------------
class LockfileDetectionTests(StateTestCase):
    def test_H1_leading_space_status_lockfile_is_detected(self):
        self.init_repo({LOCK: "{}\n", "a.txt": "a\n"})
        self.write(LOCK, '{"changed": true}\n')  # ` M package-lock.json`, the only status line
        out = self.run_state().stdout
        found = self.lines_with(out, "lockfile changed:")
        self.assertEqual(len(found), 1, out)
        self.assertIn(LOCK, found[0], out)

    def test_H1_lockfile_in_subfolder_with_leading_space_is_detected(self):
        self.init_repo({"web/yarn.lock": "x\n"})
        self.write("web/yarn.lock", "y\n")
        found = self.lines_with(self.run_state().stdout, "lockfile changed:")
        self.assertEqual(len(found), 1)
        self.assertIn("yarn.lock", found[0])

    def test_H1_rename_checks_original_path(self):
        self.init_repo({LOCK: "{}\n", "a.txt": "a\n"})
        self.git("mv", LOCK, "moved.json")
        out = self.run_state().stdout
        found = self.lines_with(out, "lockfile changed:")
        self.assertEqual(len(found), 1, out)
        self.assertIn(LOCK, found[0], f"rename source not checked: {out}")

    def test_H1_no_lockfile_change_reports_no(self):
        self.init_repo({"a.txt": "a\n"})
        self.write("a.txt", "b\n")
        self.assertEqual(self.lines_with(self.run_state().stdout, "lockfile changed:"), ["lockfile changed: no"])


# --- G1, A5, G2: bounded git state block ---------------------------------------
class StatusBlockTests(StateTestCase):
    def build_dirty_repo(self):
        tracked = [f"alpha_tracked_{i}.txt" for i in range(3)]
        self.init_repo({n: "v1\n" for n in tracked})
        for n in tracked:
            self.write(n, "v2\n")
        untracked = [f"scratch_untracked_{i:02d}.dat" for i in range(60)]
        for n in untracked:
            self.write(n, "u\n")
        return tracked + untracked

    def check_bounded_block(self, proc, names):
        out = proc.stdout
        for n in names:
            self.assertNotIn(n, out, f"changed file name leaked into stdout: {n}")
        self.assertLessEqual(len(out.splitlines()), 18, out)  # hofhome-u1: K5 (15 + handoff folder + handoff file folder or its fixing line + older history file)
        status = self.lines_with(out, "status:")
        self.assertEqual(status, ["status: 63 changed (?? 60 · M 3)"], out)
        files = self.lines_with(out, "status file: ")
        self.assertEqual(len(files), 1, out)
        path = Path(files[0][len("status file: "):].strip())
        self.assertTrue(path.is_file(), f"status file missing: {path}")
        self.assertFalse(fnmatch(path.name, "*-session.tmp"), path.name)
        expected = self.project_status_name("proj", self.repo.as_posix())
        self.assertEqual(path.resolve(), (self.home / ".claude" / "handoffs" / ".state" / expected).resolve())
        body = path.read_text(encoding="utf-8")
        missing = [n for n in names if n not in body]
        self.assertEqual(missing, [], "paths missing from status file")
        self.assertEqual(list(self.handoffs.glob("*-session.tmp")), [])

    def test_G1_A5_default_mode_block_is_bounded(self):
        names = self.build_dirty_repo()
        self.check_bounded_block(self.run_state(), names)

    def test_G1_A5_resume_mode_block_is_bounded(self):
        names = self.build_dirty_repo()
        self.check_bounded_block(self.run_state("--resume"), names)

    def test_G1_status_clean(self):
        self.init_repo({"a.txt": "a\n"})
        self.assertEqual(self.lines_with(self.run_state().stdout, "status:"), ["status: clean"])

    def test_G1_status_codes_are_xy_trimmed_and_counted(self):
        self.init_repo({n: "v1\n" for n in ("a.txt", "b.txt", "c.txt", "d.txt", "e.txt")})
        self.write("a.txt", "v2\n")
        self.git("add", "a.txt")
        self.write("a.txt", "v3\n")            # MM
        self.write("new.txt", "n\n")
        self.git("add", "new.txt")             # A
        (self.repo / "d.txt").unlink()         # ` D` -> D
        self.git("mv", "e.txt", "e2.txt")      # R
        out = self.run_state().stdout
        status = self.lines_with(out, "status:")
        self.assertEqual(len(status), 1, out)
        m = re.fullmatch(r"status: (\d+) changed \((.+)\)", status[0])
        self.assertIsNotNone(m, status[0])
        self.assertEqual(m.group(1), "4")
        counts = dict(part.rsplit(" ", 1) for part in m.group(2).split(" · "))
        self.assertEqual(counts, {"MM": "1", "A": "1", "D": "1", "R": "1"})

    def test_G2_default_mode_prints_diffstat(self):
        self.init_repo({"a.txt": "1\n2\n3\n", "b.txt": "x\n"})
        self.write("a.txt", "1\n2\n3\n4\n5\n")
        self.write("b.txt", "y\n")
        expected = self.git("diff", "--shortstat", "HEAD")
        self.assertTrue(expected)
        self.assertEqual(self.lines_with(self.run_state().stdout, "diffstat:"), [f"diffstat: {expected}"])

    def test_G2_diffstat_none_when_unchanged(self):
        self.init_repo({"a.txt": "a\n"})
        self.assertEqual(self.lines_with(self.run_state().stdout, "diffstat:"), ["diffstat: none"])


# --- A4, M4: continue judgment ------------------------------------------------
class ContinueTests(StateTestCase):
    """The handoff file body is never evidence; only the argument tokens are."""

    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())

    def continue_lines(self, *args):
        proc = self.run_state("--resume", *args)
        return proc, self.lines_with(proc.stdout, "continue:")

    def test_A4_continue_token_table(self):
        yes = {"--c": "--c", "--continue": "--continue", "계속": "계속",
               "「계속」": "계속", "work --c": "--c",
               "계속.": "계속", "\"계속\"": "계속"}
        # bare `continue` is not a continue word: it stays a slug selector (`/resume-handoff continue-x`)
        no = ["계속하지 마", "계속해", "yesterday", "continued", "work", "continue", "--cont"]
        for arg, token in yes.items():
            with self.subTest(arg=arg):
                proc, found = self.continue_lines(arg)
                self.assertEqual(len(found), 1, proc.stdout)
                self.assertRegex(found[0], r"^continue: yes \(.*\)$")
                self.assertIn(token, found[0])
        for arg in no:
            with self.subTest(arg=arg):
                proc, found = self.continue_lines(arg)
                self.assertEqual(found, ["continue: no"], proc.stdout)

    def test_A4_no_argument_is_no(self):
        proc, found = self.continue_lines()
        self.assertEqual(found, ["continue: no"], proc.stdout)

    def test_M4_continue_word_only_in_handoff_body_is_no(self):
        text = self.valid_handoff_text().replace(
            "- none\n", "- 「계속」 · --continue · keep going\n")
        self.write_handoff("2026-11-02-newer-session.tmp", text, mtime=2_000_000_000)
        proc, found = self.continue_lines()
        self.assertEqual(found, ["continue: no"], proc.stdout)

    def test_M4_auto_resume_line_is_gone(self):
        text = "**Auto-resume:** yes\n" + self.valid_handoff_text()
        marked = self.write_handoff("2026-11-02-marked-session.tmp", text, mtime=2_000_000_000)
        for args in ((), (str(marked),)):  # a resolved handoff, by newest and by path
            with self.subTest(args=args):
                proc = self.run_state("--resume", *args)
                self.assertTrue(self.lines_with(proc.stdout, "handoff: ")[0].endswith(marked.name), proc.stdout)
                self.assertEqual(self.lines_with(proc.stdout, "handoff auto-resume:"), [], proc.stdout)


# --- M6: candidate content check without a line-count threshold ------------------
class CandidateContentTests(StateTestCase):
    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})

    def handoff_lines(self, proc):
        return self.lines_with(proc.stdout, "handoff: ")

    def test_M6_short_valid_handoff_is_accepted(self):
        short = self.fixture_text("handoff_short_valid.md")
        self.write_handoff("2026-11-01-short-session.tmp", short)
        found = self.handoff_lines(self.run_state("--resume"))
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].endswith("2026-11-01-short-session.tmp"), found[0])

    def test_M6_placeholder_only_handoff_is_rejected(self):
        text = self.fixture_text("handoff_placeholder_only.md")
        self.write_handoff("2026-11-01-blank-session.tmp", text)
        proc = self.run_state("--resume")
        found = self.handoff_lines(proc)
        self.assertEqual(len(found), 1, proc.stdout)
        self.assertIn("none found", found[0])

    def test_M6_placeholder_only_newer_file_loses_to_older_valid_file(self):
        short = self.fixture_text("handoff_short_valid.md")
        blank = self.fixture_text("handoff_placeholder_only.md")
        self.write_handoff("2026-11-01-short-session.tmp", short, mtime=1_700_000_000)
        self.write_handoff("2026-11-02-blank-session.tmp", blank, mtime=1_800_000_000)
        found = self.handoff_lines(self.run_state("--resume"))
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].endswith("2026-11-01-short-session.tmp"), found[0])


# --- M7: undecodable candidate ---------------------------------------------------
class UnreadableCandidateTests(StateTestCase):
    def test_M7_unreadable_candidate_is_skipped_with_warning(self):
        self.init_repo({"a.txt": "a\n"})
        self.write_handoff("2026-11-01-good-session.tmp", self.valid_handoff_text(), mtime=1_700_000_000)
        bad = self.handoffs / "2026-11-02-bad-session.tmp"
        bad.write_bytes(b"\xff\xfe\xfd not utf-8\n" * 20)
        os.utime(bad, (1_800_000_000, 1_800_000_000))
        proc = self.run_state("--resume")
        self.assertNotIn("Traceback", proc.stderr)
        found = self.lines_with(proc.stdout, "handoff: ")
        self.assertEqual(len(found), 1, proc.stdout)
        self.assertTrue(found[0].endswith("2026-11-01-good-session.tmp"), found[0])
        warns = self.lines_with(self.combined(proc), "WARNING: unreadable handoff skipped:")
        self.assertEqual(len(warns), 1, self.combined(proc))
        self.assertIn("2026-11-02-bad-session.tmp", warns[0])


# --- M8: detached HEAD branch comparison -----------------------------------------
class DetachedBranchTests(StateTestCase):
    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.write("a.txt", "b\n")
        self.git("commit", "-q", "-am", "second")

    def printed_branch(self):
        found = self.lines_with(self.run_state().stdout, "branch: ")
        self.assertEqual(len(found), 1)
        return found[0][len("branch: "):]

    def branch_line(self, proc):
        found = self.lines_with(proc.stdout, "handoff branch:")
        self.assertEqual(len(found), 1, proc.stdout)
        return found[0]

    def test_M8_same_detached_commit_is_not_branch_changed(self):
        self.git("checkout", "-q", "--detach", "HEAD~1")
        recorded = self.printed_branch()
        self.assertTrue(recorded.startswith("detached "), recorded)
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text(recorded))
        proc = self.run_state("--resume")
        line = self.branch_line(proc)
        self.assertIn("same", line)
        self.assertNotIn("WARNING: branch changed", self.combined(proc))

    def test_M8_different_detached_commit_is_branch_changed(self):
        self.git("checkout", "-q", "--detach", "HEAD~1")
        recorded = self.printed_branch()
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text(recorded))
        self.git("checkout", "-q", "--detach", "main")
        proc = self.run_state("--resume")
        self.assertIn("WARNING: branch changed", self.branch_line(proc))

    def test_M8_named_branch_with_note_is_same(self):
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text("main (2 ahead)"))
        self.assertIn("same", self.branch_line(self.run_state("--resume")))


# --- M10: checker failures are loud ----------------------------------------------
class CheckerFailureTests(StateTestCase):
    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        self.fake = FIXTURES / "fake_checker.py"

    def run_with_checker(self, checker, mode="exit0"):
        return self.run_state("--resume", extra_env={"HANDOFF_CHECKER": str(checker), "FAKE_CHECKER_MODE": mode})

    def test_M10_missing_checker_warns_and_fails(self):
        proc = self.run_with_checker(self.tmp / "no-such-checker.py")
        self.assertTrue(self.lines_with(self.combined(proc), "WARNING: checker"), self.combined(proc))
        self.assertNotEqual(proc.returncode, 0)

    def test_M10_checker_exit_2_warns_and_fails(self):
        proc = self.run_with_checker(self.fake, "exit2")
        self.assertTrue(self.lines_with(self.combined(proc), "WARNING: checker"), self.combined(proc))
        self.assertNotEqual(proc.returncode, 0)

    def test_M10_checker_exit_0_is_quiet_and_succeeds(self):
        proc = self.run_with_checker(self.fake, "exit0")
        self.assertEqual(self.lines_with(self.combined(proc), "WARNING: checker"), [])
        self.assertEqual(proc.returncode, 0, self.combined(proc))

    def test_M10_checker_exit_1_is_a_finding_not_a_warning(self):
        proc = self.run_with_checker(self.fake, "exit1")
        self.assertEqual(self.lines_with(self.combined(proc), "WARNING: checker"), [])

    def test_M10_checker_stderr_is_cut_to_20_lines(self):
        proc = self.run_with_checker(self.fake, "lines")
        shown = [ln for ln in self.combined(proc).splitlines() if "LINE-" in ln]
        self.assertGreaterEqual(len(shown), 1, self.combined(proc))
        self.assertLessEqual(len(shown), 20)

    def test_M10_checker_stderr_is_cut_to_2000_chars(self):
        proc = self.run_with_checker(self.fake, "chars")
        shown = self.combined(proc).count("ζ")
        self.assertGreaterEqual(shown, 1, self.combined(proc))
        self.assertLessEqual(shown, 2000)


# --- A11: rules file layers -------------------------------------------------------
class RulesFileTests(StateTestCase):
    OUTSIDE = "WARNING: rules file section outside override points:"

    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})

    def project_rules(self, fixture):
        self.write(".claude/handoff-rules.local.md", (FIXTURES / fixture).read_text(encoding="utf-8"))

    def user_rules(self, text):
        p = self.home / ".claude" / "handoff-rules.local.md"
        p.write_text(text, encoding="utf-8", newline="\n")
        return p

    def test_A11_user_rules_file_none_when_absent(self):
        self.assertEqual(self.lines_with(self.run_state().stdout, "user rules file:"), ["user rules file: none"])

    def test_A11_user_rules_file_path_when_present(self):
        p = self.user_rules("# mine\n")
        found = self.lines_with(self.run_state().stdout, "user rules file:")
        self.assertEqual(len(found), 1)
        self.assertEqual(Path(found[0][len("user rules file:"):].strip()).resolve(), p.resolve())

    def test_A11_project_rules_file_line_is_kept(self):
        self.project_rules("rules_allowed.md")
        found = self.lines_with(self.run_state().stdout, "rules file:")
        self.assertEqual(len(found), 1, "`user rules file:` must not match the project line")
        self.assertEqual(Path(found[0][len("rules file:"):].strip()).resolve(),
                         (self.repo / ".claude" / "handoff-rules.local.md").resolve())

    def test_A11_outside_sections_each_warn_once(self):
        self.project_rules("rules_outside.md")
        proc = self.run_state()
        warns = self.lines_with(self.combined(proc), self.OUTSIDE)
        self.assertEqual(len(warns), 2, self.combined(proc))
        self.assertTrue(any("random-notes" in w for w in warns))
        self.assertTrue(any("other-topic" in w for w in warns))
        self.assertEqual(proc.returncode, 0, "a warning must not change the exit code")

    def test_A11_allowed_sections_do_not_warn(self):
        self.project_rules("rules_allowed.md")
        proc = self.run_state()
        self.assertEqual(self.lines_with(self.combined(proc), self.OUTSIDE), [])
        self.assertEqual(proc.returncode, 0)

    def test_A11_paths_section_in_the_project_file_does_not_warn(self):
        self.write(".claude/devenv.local.md", "## paths\nrecords_root: .improve\n")
        proc = self.run_state()
        self.assertEqual(self.lines_with(self.combined(proc), self.OUTSIDE), [], self.combined(proc))

    def test_A11_user_layer_has_no_section_limit(self):
        self.user_rules("# mine\n\n## anything-goes\ntext\n")
        self.assertEqual(self.lines_with(self.combined(self.run_state()), self.OUTSIDE), [])


# --- context-budget: optional line from ~/.claude/scripts/context_budget.py --------
class ContextBudgetTests(StateTestCase):
    PREFIX = "context-budget:"
    WARN = "WARNING: context-budget"

    def setUp(self):
        super().setUp()
        self.use_scripts_without_budget()
        self.init_repo({"a.txt": "a\n"})
        self.scripts = self.home / ".claude" / "scripts"
        self.scripts.mkdir(parents=True)
        self.budget = self.scripts / "context_budget.py"

    def fake_budget(self, stdout, code=0):
        """Fake context_budget.py: prints `stdout` and exits `code` only when called as `--line`."""
        self.budget.write_text(
            "import sys\n"
            "if sys.argv[1:] != ['--line']:\n"
            "    sys.exit(9)\n"
            f"sys.stdout.write({stdout!r})\n"
            f"sys.exit({code})\n",
            encoding="utf-8", newline="\n",
        )

    def test_budget_line_is_printed_in_default_mode(self):
        self.fake_budget("context-budget 2026-11-08 total=1 cap=2 status=ok\n")
        proc = self.run_state()
        self.assertEqual(self.lines_with(proc.stdout, self.PREFIX),
                         [f"{self.PREFIX} context-budget 2026-11-08 total=1 cap=2 status=ok"], proc.stdout)
        self.assertEqual(self.lines_with(self.combined(proc), self.WARN), [])
        self.assertEqual(proc.returncode, 0, self.combined(proc))

    def test_budget_exit_2_still_prints_line_and_does_not_fail(self):
        self.fake_budget("context-budget total=99 status=over\n", code=2)
        proc = self.run_state()
        self.assertEqual(self.lines_with(proc.stdout, self.PREFIX),
                         [f"{self.PREFIX} context-budget total=99 status=over"], proc.stdout)
        self.assertEqual(self.lines_with(self.combined(proc), self.WARN), [])
        self.assertEqual(proc.returncode, 0, self.combined(proc))

    def test_budget_other_exit_code_warns_without_line(self):
        self.fake_budget("context-budget total=1\n", code=3)
        proc = self.run_state()
        self.assertEqual(self.lines_with(proc.stdout, self.PREFIX), [], proc.stdout)
        self.assertEqual(len(self.lines_with(self.combined(proc), self.WARN)), 1, self.combined(proc))
        self.assertEqual(proc.returncode, 0, self.combined(proc))

    def test_budget_empty_output_warns_without_line(self):
        self.fake_budget("", code=0)
        proc = self.run_state()
        self.assertEqual(self.lines_with(proc.stdout, self.PREFIX), [], proc.stdout)
        self.assertEqual(len(self.lines_with(self.combined(proc), self.WARN)), 1, self.combined(proc))
        self.assertEqual(proc.returncode, 0, self.combined(proc))

    def test_budget_script_absent_prints_neither_line_nor_warning(self):
        proc = self.run_state()
        self.assertEqual(self.lines_with(proc.stdout, self.PREFIX), [], proc.stdout)
        self.assertEqual(self.lines_with(self.combined(proc), self.WARN), [])

    def test_budget_not_printed_in_resume_mode(self):
        self.fake_budget("context-budget total=1 status=ok\n")
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        proc = self.run_state("--resume")
        self.assertEqual(self.lines_with(proc.stdout, self.PREFIX), [], proc.stdout)
        self.assertEqual(self.lines_with(self.combined(proc), self.WARN), [])

    def test_budget_multiline_output_keeps_first_line_cut_to_200_chars(self):
        first = "context-budget " + "x" * 300
        self.fake_budget(first + "\nsecond line\n")
        proc = self.run_state()
        found = self.lines_with(proc.stdout, self.PREFIX)
        self.assertEqual(found, [f"{self.PREFIX} {first[:200]}"], proc.stdout)
        self.assertNotIn("second line", proc.stdout)


# --- where the budget script is found: next to handoff_state.py first, else ~/.claude/scripts/ ------
class BudgetLocationTests(StateTestCase):
    REAL_LINE = re.compile(r"^context-budget: context-budget \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ \S+ total=\d+ "
                           r"cap=\d+ status=(ok|over) files=\d+ missing=\d+$")

    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        budget = self.home / ".claude" / "scripts" / "context_budget.py"
        budget.parent.mkdir(parents=True)
        budget.write_text("print('older install')\n", encoding="utf-8")

    def test_budget_sibling_preferred(self):
        proc = self.run_state()  # the engine's scripts/ as shipped: its own context_budget.py is the sibling
        found = self.lines_with(proc.stdout, "context-budget:")
        self.assertEqual(len(found), 1, proc.stdout)
        self.assertRegex(found[0], self.REAL_LINE)
        self.assertNotIn("older install", proc.stdout)

    def test_budget_home_fallback_without_sibling(self):
        self.use_scripts_without_budget()
        proc = self.run_state()
        self.assertEqual(self.lines_with(proc.stdout, "context-budget:"), ["context-budget: older install"],
                         proc.stdout)



def system_python_version():
    """(major, minor) of /usr/bin/python3, or None when it is absent or does not run."""
    if not SYSTEM_PY.is_file():
        return None
    try:
        proc = subprocess.run(
            [str(SYSTEM_PY), "-c", "import sys; print(sys.version_info[0], sys.version_info[1])"],
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    parts = proc.stdout.split()
    return (int(parts[0]), int(parts[1])) if proc.returncode == 0 and len(parts) == 2 else None


SYSTEM_PY_VERSION = system_python_version()


# --- H-1: Python 3.9 ----------------------------------------------------------------
class PythonVersionTests(StateTestCase):
    @unittest.skipUnless(SYSTEM_PY_VERSION and SYSTEM_PY_VERSION < (3, 10),
                         "needs /usr/bin/python3 older than 3.10")
    def test_H1_both_modes_run_on_system_python(self):
        self.init_repo({"a.txt": "a\n"})
        self.write("a.txt", "b\n")
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        for args in ((), ("--resume",)):
            with self.subTest(args=args):
                proc = subprocess.run(
                    [str(SYSTEM_PY), str(SCRIPT), str(self.repo), *args],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    env=self.env(), cwd=str(self.tmp),
                )
                both = self.combined(proc)
                self.assertNotIn("Traceback", both)
                if SYSTEM_PY_VERSION < (3, 9):
                    self.assertEqual(proc.returncode, 2, both)
                    continue
                self.assertEqual(proc.returncode, 0, both)
                files = self.lines_with(proc.stdout, "status file: ")
                self.assertEqual(len(files), 1, both)
                self.assertTrue(Path(files[0][len("status file: "):]).is_file(), both)
                if args:
                    self.assertEqual(len(self.lines_with(proc.stdout, "handoff check: exit 0")), 1, both)

    def test_H1_python_older_than_3_9_exits_2_with_message(self):
        err = StringIO()
        with mock.patch.object(sys, "argv", [str(SCRIPT), str(self.repo)]), \
                mock.patch.object(sys, "version_info", (3, 8, 0)), redirect_stderr(err):
            with self.assertRaises(SystemExit) as ctx:
                runpy.run_path(str(SCRIPT), run_name="__main__")
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("3.9", err.getvalue())


# --- H-5: project key and project-filtered candidates --------------------------------
class ProjectKeyTests(StateTestCase):
    OTHER = "/elsewhere/other-proj"

    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})

    def key_lines(self, proc):
        return self.lines_with(proc.stdout, "project key:")

    def test_H5_project_key_is_toplevel_in_both_modes(self):
        for args in ((), ("--resume",)):
            with self.subTest(args=args):
                self.assertEqual(self.key_lines(self.run_state(*args)), [f"project key: {self.repo.as_posix()}"])

    def test_H5_project_key_of_linked_worktree_is_main_worktree(self):
        wt = self.tmp / "wt"
        self.git("worktree", "add", "-q", "-b", "feat", str(wt))
        proc = self.run_state(cwd=wt)
        self.assertEqual(self.key_lines(proc), [f"project key: {self.repo.as_posix()}"], proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "toplevel:"), [f"toplevel: {wt}"], proc.stdout)

    def test_H5_project_key_outside_git_is_cwd(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        for args in ((), ("--resume",)):
            with self.subTest(args=args):
                proc = self.run_state(*args, cwd=plain)
                self.assertEqual(self.key_lines(proc), [f"project key: {plain.as_posix()}"], proc.stdout)

    def test_H5_newest_other_project_handoff_is_not_chosen(self):
        self.write_handoff("2026-11-01-mine-session.tmp", self.valid_handoff_text(), mtime=1_700_000_000)
        self.write_handoff("2026-11-02-theirs-session.tmp", self.valid_handoff_text(toplevel=self.OTHER),
                           mtime=1_800_000_000)
        proc = self.run_state("--resume")
        found = self.lines_with(proc.stdout, "handoff: ")
        self.assertEqual(len(found), 1, proc.stdout)
        self.assertTrue(found[0].endswith("2026-11-01-mine-session.tmp"), proc.stdout)

    def test_H5_slug_selector_is_filtered_by_project(self):
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text(), mtime=1_700_000_000)
        self.write_handoff("2026-11-02-work-session.tmp", self.valid_handoff_text(toplevel=self.OTHER),
                           mtime=1_800_000_000)
        found = self.lines_with(self.run_state("--resume", "work").stdout, "handoff: ")
        self.assertTrue(found[0].endswith("2026-11-01-work-session.tmp"), found)

    def test_H5_only_other_project_handoffs_is_none_found_with_warning(self):
        self.write_handoff("2026-11-02-theirs-session.tmp", self.valid_handoff_text(toplevel=self.OTHER))
        proc = self.run_state("--resume", "--c")
        self.assertEqual(proc.returncode, 1, self.combined(proc))
        found = self.lines_with(proc.stdout, "handoff: ")
        self.assertEqual(len(found), 1, proc.stdout)
        self.assertTrue(found[0].startswith("handoff: none found for this project"), proc.stdout)
        warns = self.lines_with(self.combined(proc), "WARNING: newest handoff belongs to another project:")
        self.assertEqual(len(warns), 1, self.combined(proc))
        self.assertIn(self.OTHER, warns[0])
        self.assertEqual(self.lines_with(proc.stdout, "handoff check:"), [], proc.stdout)

    def test_H5_legacy_project_line_with_matching_path_is_accepted(self):
        text = self.valid_handoff_text().replace(
            f"**Project:** sample\n**Toplevel:** {self.repo.as_posix()}\n",
            f"**Project:** {self.repo.as_posix()} (legacy note)\n")
        self.assertNotIn("**Toplevel:**", text)
        self.write_handoff("2026-11-01-legacy-session.tmp", text)
        found = self.lines_with(self.run_state("--resume").stdout, "handoff: ")
        self.assertTrue(found[0].endswith("2026-11-01-legacy-session.tmp"), found)

    def test_H5_legacy_project_line_with_tilde_is_expanded(self):
        repo2 = self.home / "work"
        repo2.mkdir()
        self.git("init", "-q", "-b", "main", repo=repo2)
        text = self.valid_handoff_text().replace(
            f"**Project:** sample\n**Toplevel:** {self.repo.as_posix()}\n", "**Project:** ~/work + notes\n")
        self.write_handoff("2026-11-01-tilde-session.tmp", text)
        found = self.lines_with(self.run_state("--resume", cwd=repo2).stdout, "handoff: ")
        self.assertTrue(found[0].endswith("2026-11-01-tilde-session.tmp"), found)

    def test_H5_explicit_path_of_other_project_forces_continue_no(self):
        theirs = self.write_handoff("2026-11-02-theirs-session.tmp", self.valid_handoff_text(toplevel=self.OTHER))
        proc = self.run_state("--resume", str(theirs), "--c")
        self.assertTrue(self.lines_with(proc.stdout, "handoff: ")[0].endswith(theirs.name), proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: no (project mismatch)"], proc.stdout)
        warns = self.lines_with(self.combined(proc), "WARNING: handoff project differs:")
        self.assertEqual(len(warns), 1, self.combined(proc))
        self.assertIn(self.OTHER, warns[0])

    def test_H5_explicit_path_of_this_project_keeps_continue_yes(self):
        mine = self.write_handoff("2026-11-02-mine-session.tmp", self.valid_handoff_text())
        proc = self.run_state("--resume", str(mine), "--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)
        self.assertEqual(self.lines_with(self.combined(proc), "WARNING: handoff project differs:"), [])


# --- M-3: user rules layer outside git --------------------------------------------
class UserRulesOutsideGitTests(StateTestCase):
    def test_M3_user_rules_line_outside_git_in_both_modes(self):
        rules = self.home / ".claude" / "handoff-rules.local.md"
        rules.write_text("# mine\n", encoding="utf-8", newline="\n")
        plain = self.tmp / "plain"
        plain.mkdir()
        for args in ((), ("--resume",)):
            with self.subTest(args=args):
                out = self.run_state(*args, cwd=plain).stdout.splitlines()
                found = [ln for ln in out if ln.startswith("user rules file:")]
                self.assertEqual(len(found), 1, out)
                self.assertEqual(Path(found[0][len("user rules file:"):].strip()).resolve(), rules.resolve())
                top = next(i for i, ln in enumerate(out) if ln.startswith("toplevel:"))
                self.assertLess(out.index(found[0]), top, "user rules line must come before the git check")


# --- M-4: status file name carries a project hash ------------------------------------
class StatusFileNameTests(StateTestCase):
    def test_M4_same_folder_name_in_two_places_gets_two_status_files(self):
        paths = []
        for parent in ("a", "b"):
            repo = self.tmp / parent / "api"
            repo.mkdir(parents=True)
            self.git("init", "-q", "-b", "main", repo=repo)
            (repo / f"only_in_{parent}.txt").write_text("x\n", encoding="utf-8")
            out = self.run_state(cwd=repo).stdout
            found = self.lines_with(out, "status file: ")
            self.assertEqual(len(found), 1, out)
            path = Path(found[0][len("status file: "):])
            self.assertEqual(path.name, self.project_status_name("api", repo.as_posix()))
            paths.append(path)
        self.assertNotEqual(paths[0], paths[1])
        self.assertIn("only_in_a.txt", paths[0].read_text(encoding="utf-8"))
        self.assertIn("only_in_b.txt", paths[1].read_text(encoding="utf-8"))


    def test_L15_two_linked_worktrees_with_one_folder_name_get_two_status_files(self):
        self.init_repo({"a.txt": "a\n"})
        paths = []
        for parent in ("x", "y"):
            wt = self.tmp / parent / "wt"
            wt.parent.mkdir()
            self.git("worktree", "add", "-q", "-b", f"feat-{parent}", str(wt))
            (wt / f"only_in_{parent}.txt").write_text("x\n", encoding="utf-8")
            found = self.lines_with(self.run_state(cwd=wt).stdout, "status file: ")
            self.assertEqual(len(found), 1)
            path = Path(found[0][len("status file: "):])
            self.assertEqual(path.name, self.project_status_name("wt", wt.as_posix()))
            paths.append(path)
        self.assertNotEqual(paths[0], paths[1])
        self.assertIn("only_in_x.txt", paths[0].read_text(encoding="utf-8"))
        self.assertIn("only_in_y.txt", paths[1].read_text(encoding="utf-8"))


# --- M-5: checker crash with exit 1, and the --git argument ---------------------------
class CheckerContractTests(StateTestCase):
    def setUp(self):
        super().setUp()
        self.fake = FIXTURES / "fake_checker.py"

    def run_fake(self, mode, cwd=None):
        return self.run_state("--resume", cwd=cwd,
                              extra_env={"HANDOFF_CHECKER": str(self.fake), "FAKE_CHECKER_MODE": mode})

    def test_M5_checker_exit_1_without_fail_line_is_a_checker_error(self):
        self.init_repo({"a.txt": "a\n"})
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        proc = self.run_fake("crash1")
        both = self.combined(proc)
        self.assertEqual(len(self.lines_with(both, "WARNING: checker")), 1, both)
        self.assertIn("fake checker bug", both)
        self.assertEqual(proc.returncode, 3, both)

    def test_M5_checker_exit_1_with_fail_line_is_a_finding(self):
        self.init_repo({"a.txt": "a\n"})
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        proc = self.run_fake("exit1")
        self.assertEqual(self.lines_with(self.combined(proc), "WARNING: checker"), [])
        self.assertEqual(self.lines_with(proc.stdout, "handoff check:"), ["handoff check: exit 1"], proc.stdout)
        self.assertEqual(proc.returncode, 0, self.combined(proc))

    def test_M2_checker_gets_git_yes_inside_a_repository(self):
        self.init_repo({"a.txt": "a\n"})
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        self.assertIn("--git yes", self.run_fake("argv").stdout)

    def test_M2_checker_gets_git_no_outside_a_repository(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text(toplevel=plain.as_posix()))
        self.assertIn("--git no", self.run_fake("argv", cwd=plain).stdout)


# --- M-11, L-7: argument words ----------------------------------------------------------
class ArgumentWordTests(StateTestCase):
    IGNORED = "WARNING: ignored argument words:"

    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())

    def test_M11_continue_with_extra_words_resumes_newest(self):
        for args in (("계속 진행",), ("계속", "진행"), ("--c", "please")):
            with self.subTest(args=args):
                proc = self.run_state("--resume", *args)
                self.assertRegex(self.lines_with(proc.stdout, "continue:")[0], r"^continue: yes \(")
                found = self.lines_with(proc.stdout, "handoff: ")
                self.assertTrue(found[0].endswith("2026-11-01-work-session.tmp"), proc.stdout)
                warns = self.lines_with(self.combined(proc), self.IGNORED)
                self.assertEqual(len(warns), 1, self.combined(proc))
                self.assertIn(args[-1].split()[-1], warns[0])
                self.assertEqual(proc.returncode, 0, self.combined(proc))

    def test_M11_matching_slug_is_kept_as_selector(self):
        proc = self.run_state("--resume", "work", "--c")
        self.assertTrue(self.lines_with(proc.stdout, "handoff: ")[0].endswith("2026-11-01-work-session.tmp"))
        self.assertEqual(self.lines_with(self.combined(proc), self.IGNORED), [])

    def test_L7_path_argument_keeps_its_spaces(self):
        folder = self.tmp / "picked"
        folder.mkdir()
        exact = folder / "my  handoff.tmp"
        exact.write_text(self.valid_handoff_text(), encoding="utf-8", newline="\n")
        (folder / "my handoff.tmp").write_text(self.valid_handoff_text(), encoding="utf-8", newline="\n")
        proc = self.run_state("--resume", str(exact))
        self.assertEqual(self.lines_with(proc.stdout, "handoff: "), [f"handoff: {exact}"], proc.stdout)


# --- L-2: unfilled template --------------------------------------------------------------
class TemplateCandidateTests(StateTestCase):
    def test_L2_unfilled_template_is_not_a_candidate(self):
        self.init_repo({"a.txt": "a\n"})
        template = TEMPLATE.read_text(encoding="utf-8")
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text(), mtime=1_700_000_000)
        self.write_handoff("2026-11-02-template-session.tmp", template, mtime=1_800_000_000)
        found = self.lines_with(self.run_state("--resume").stdout, "handoff: ")
        self.assertTrue(found[0].endswith("2026-11-01-work-session.tmp"), found)

    def test_L2_template_with_a_filled_toplevel_is_not_a_candidate(self):
        self.init_repo({"a.txt": "a\n"})
        template = TEMPLATE.read_text(encoding="utf-8")
        filled = re.sub(r"^\*\*Toplevel:\*\* .*$", f"**Toplevel:** {self.repo.as_posix()}", template, flags=re.M)
        self.assertNotEqual(filled, template)
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text(), mtime=1_700_000_000)
        self.write_handoff("2026-11-02-template-session.tmp", filled, mtime=1_800_000_000)
        proc = self.run_state("--resume")
        found = self.lines_with(proc.stdout, "handoff: ")
        self.assertTrue(found[0].endswith("2026-11-01-work-session.tmp"), proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "handoff branch:"), ["handoff branch: main -> same"], proc.stdout)

    def test_L2_filled_sections_without_a_next_step_are_not_a_candidate(self):
        self.init_repo({"a.txt": "a\n"})
        text = self.valid_handoff_text().replace("Run the unit tests and read the first failure.", "<the next step>")
        self.write_handoff("2026-11-01-work-session.tmp", text)
        self.assertIn("none found", self.lines_with(self.run_state("--resume").stdout, "handoff: ")[0])

    def test_L2_placeholder_head_lines_are_not_content(self):
        self.init_repo({"a.txt": "a\n"})
        text = (f"# Session: 2026-11-01\n\n**Started:** [time]\n**Toplevel:** {self.repo.as_posix()}\n"
                "**Topic:** [one-line summary]\n\n## Exact Next Step\n\n[the next step]\n")
        self.write_handoff("2026-11-01-heads-session.tmp", text)
        proc = self.run_state("--resume")
        self.assertIn("none found", self.lines_with(proc.stdout, "handoff: ")[0], proc.stdout)


# --- F3: a newer handoff of this project without a usable Exact Next Step is reported ---------------
class NewerSkippedTests(StateTestCase):
    WARN = "WARNING: newer handoff skipped (no usable Exact Next Step):"
    SKIP = "WARNING: newer handoff skipped "
    OLD, NEW = 1_700_000_000, 1_800_000_000
    NEW_NAME = "2026-11-02-new-session.tmp"

    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})

    def broken_text(self, toplevel=None):
        return self.valid_handoff_text(toplevel=toplevel).replace(
            "Run the unit tests and read the first failure.", "[next step]")

    def pair(self, old="2026-11-01-old-session.tmp", new="2026-11-02-new-session.tmp"):
        old_path = self.write_handoff(old, self.valid_handoff_text(), mtime=self.OLD)
        self.write_handoff(new, self.broken_text(), mtime=self.NEW)
        return old_path

    def test_F3_broken_newer_file_is_reported_and_continue_is_no(self):
        old = self.pair()
        proc = self.run_state("--resume", "--c")
        out = self.combined(proc)
        self.assertEqual(self.lines_with(out, "handoff: "), [f"handoff: {old}"], out)
        self.assertEqual(self.lines_with(out, self.WARN), [f"{self.WARN} 2026-11-02-new-session.tmp"], out)
        self.assertEqual(self.lines_with(out, "continue:"), ["continue: no (newer handoff skipped)"], out)
        self.assertEqual(proc.returncode, 0, out)

    def test_F3_continue_is_no_with_the_reason_even_without_a_continue_token(self):
        self.pair()
        out = self.combined(self.run_state("--resume"))
        self.assertEqual(self.lines_with(out, "continue:"), ["continue: no (newer handoff skipped)"], out)

    def test_F3_run_log_records_the_continue_reason(self):
        self.pair()
        self.run_state("--resume", "--c")
        recs = [json.loads(ln) for ln in (self.tmp / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
        resume = [r for r in recs if r["mode"] == "resume"]
        self.assertEqual([r["continue"] for r in resume], ["no (newer handoff skipped)"])
        self.assertTrue(any(w.startswith(self.WARN) for w in resume[0]["warnings"]), resume[0])

    def test_F3_broken_file_of_another_project_is_not_reported(self):
        old = self.write_handoff("2026-11-01-old-session.tmp", self.valid_handoff_text(), mtime=self.OLD)
        other = (self.tmp / "other").as_posix()
        self.write_handoff("2026-11-02-new-session.tmp", self.broken_text(toplevel=other), mtime=self.NEW)
        out = self.combined(self.run_state("--resume", "--c"))
        self.assertEqual(self.lines_with(out, "handoff: "), [f"handoff: {old}"], out)
        self.assertEqual(self.lines_with(out, "WARNING: newer handoff skipped"), [], out)
        self.assertEqual(self.lines_with(out, "continue:"), ["continue: yes (--c)"], out)

    def test_F3_explicit_path_is_not_affected(self):
        old = self.pair()
        out = self.combined(self.run_state("--resume", "--c", str(old)))
        self.assertEqual(self.lines_with(out, "handoff: "), [f"handoff: {old}"], out)
        self.assertEqual(self.lines_with(out, "WARNING: newer handoff skipped"), [], out)
        self.assertEqual(self.lines_with(out, "continue:"), ["continue: yes (--c)"], out)

    def test_F3_only_a_broken_file_is_none_found_with_the_warning(self):
        self.write_handoff("2026-11-02-new-session.tmp", self.broken_text(), mtime=self.NEW)
        proc = self.run_state("--resume")
        out = self.combined(proc)
        self.assertEqual(self.lines_with(out, "handoff: "), ["handoff: none found for this project"], out)
        self.assertEqual(self.lines_with(out, self.WARN), [f"{self.WARN} 2026-11-02-new-session.tmp"], out)
        self.assertEqual(proc.returncode, 1, out)

    def test_F3_warnings_are_capped_at_3_lines(self):
        self.write_handoff("2026-11-01-old-session.tmp", self.valid_handoff_text(), mtime=self.OLD)
        for i in range(5):
            self.write_handoff(f"2026-11-0{i + 2}-broken{i}-session.tmp", self.broken_text(), mtime=self.NEW + i)
        out = self.combined(self.run_state("--resume"))
        warns = self.lines_with(out, self.WARN)
        self.assertEqual(len(warns), 3, out)
        self.assertEqual(warns[0], f"{self.WARN} 2026-11-06-broken4-session.tmp", "newest first")
        self.assertEqual(warns[-1], f"{self.WARN} … and 3 more")

    def test_F3_broken_file_older_than_the_chosen_one_is_not_reported(self):
        self.write_handoff("2026-11-01-old-session.tmp", self.broken_text(), mtime=self.OLD)
        new = self.write_handoff("2026-11-02-new-session.tmp", self.valid_handoff_text(), mtime=self.NEW)
        out = self.combined(self.run_state("--resume", "--c"))
        self.assertEqual(self.lines_with(out, "handoff: "), [f"handoff: {new}"], out)
        self.assertEqual(self.lines_with(out, "WARNING: newer handoff skipped"), [], out)
        self.assertEqual(self.lines_with(out, "continue:"), ["continue: yes (--c)"], out)

    def test_F3_slug_selector_reports_a_newer_broken_match(self):
        old = self.write_handoff("2026-11-01-alpha-session.tmp", self.valid_handoff_text(), mtime=self.OLD)
        self.write_handoff("2026-11-02-alpha2-session.tmp", self.broken_text(), mtime=self.NEW)
        out = self.combined(self.run_state("--resume", "--c", "alpha"))
        self.assertEqual(self.lines_with(out, "handoff: "), [f"handoff: {old}"], out)
        self.assertEqual(self.lines_with(out, self.WARN), [f"{self.WARN} 2026-11-02-alpha2-session.tmp"], out)
        self.assertEqual(self.lines_with(out, "continue:"), ["continue: no (newer handoff skipped)"], out)

    def test_F3_date_selector_reports_a_newer_broken_match(self):
        old = self.write_handoff("2026-11-02-a-session.tmp", self.valid_handoff_text(), mtime=self.OLD)
        self.write_handoff("2026-11-02-b-session.tmp", self.broken_text(), mtime=self.NEW)
        out = self.combined(self.run_state("--resume", "--c", "2026-11-02"))
        self.assertEqual(self.lines_with(out, "handoff: "), [f"handoff: {old}"], out)
        self.assertEqual(self.lines_with(out, self.WARN), [f"{self.WARN} 2026-11-02-b-session.tmp"], out)
        self.assertEqual(self.lines_with(out, "continue:"), ["continue: no (newer handoff skipped)"], out)

    def test_F3_undecodable_file_without_a_head_is_also_skipped_as_not_valid_utf8(self):
        # 18.3 ④: undecodable and its head (read with errors="replace") names no project
        old = self.write_handoff("2026-11-01-old-session.tmp", self.valid_handoff_text(), mtime=self.OLD)
        self.write_raw("2026-11-02-bad-session.tmp", b"\xff\xfe\xfd not utf-8\n" * 20, self.NEW)
        out = self.combined(self.run_state("--resume", "--c"))
        self.assertEqual(self.lines_with(out, "handoff: "), [f"handoff: {old}"], out)
        self.assertEqual(self.lines_with(out, "WARNING: unreadable handoff skipped:"),
                         ["WARNING: unreadable handoff skipped: 2026-11-02-bad-session.tmp"], out)
        self.assertEqual(self.lines_with(out, "WARNING: newer handoff skipped"),
                         [f"{self.SKIP}(not valid UTF-8): 2026-11-02-bad-session.tmp"], out)
        self.assertEqual(self.lines_with(out, "continue:"), ["continue: no (newer handoff skipped)"], out)

    # --- 18.3 (M2): residual paths. Each case is checked newer than and as new as the chosen file. ---
    def write_raw(self, name, data, mtime):
        p = self.handoffs / name
        p.write_bytes(data)
        os.utime(p, (mtime, mtime))
        return p

    def unknown_project_text(self):
        return self.valid_handoff_text().replace("**Project:** sample", "**Project:** [project name]").replace(
            f"**Toplevel:** {self.repo.as_posix()}", "**Toplevel:** [absolute path]")

    def truncated_bytes(self, toplevel=None):
        """A write cut in the middle of a Korean character: the head survives, the tail is not UTF-8."""
        data = (self.valid_handoff_text(toplevel=toplevel) + "\n## Background\n한국어 본문\n").encode("utf-8")
        cut = data.index("한".encode("utf-8")) + 2
        return data[:cut]

    def assert_skipped_both_ways(self, reason, data, extra=()):
        """`data` (bytes) as the newer file: newer, then the same mtime as the chosen file."""
        for when in (self.NEW, self.OLD):
            with self.subTest(mtime="newer" if when == self.NEW else "same"):
                for p in self.handoffs.glob("*-session.tmp"):
                    p.unlink()
                old = self.write_handoff("2026-11-01-old-session.tmp", self.valid_handoff_text(), mtime=self.OLD)
                self.write_raw(self.NEW_NAME, data, when)
                proc = self.run_state("--resume", "--c")
                out = self.combined(proc)
                self.assertNotIn("Traceback", out)
                self.assertEqual(self.lines_with(out, "handoff: "), [f"handoff: {old}"], out)
                self.assertEqual(self.lines_with(out, "WARNING: newer handoff skipped"),
                                 [f"{self.SKIP}({reason}): {self.NEW_NAME}"], out)
                self.assertEqual(self.lines_with(out, "continue:"), ["continue: no (newer handoff skipped)"], out)
                for line in extra:
                    self.assertIn(line, out.splitlines(), out)
                self.assertEqual(proc.returncode, 0, out)

    def test_F3_empty_newer_file_is_skipped(self):
        self.assert_skipped_both_ways("empty file", b"")

    def test_F3_newer_file_with_placeholder_toplevel_and_project_is_skipped(self):
        text = self.unknown_project_text()
        self.assertIsNone(re.search(r"^\*\*(Project|Toplevel):\*\* [^\[]", text, re.M), text)
        broken = text.replace("Run the unit tests and read the first failure.", "[next step]")
        self.assert_skipped_both_ways("project unknown", broken.encode("utf-8"))

    def test_F3_newer_file_of_unknown_project_is_skipped_even_with_a_next_step(self):
        self.assert_skipped_both_ways("project unknown", self.unknown_project_text().encode("utf-8"))

    def test_F3_newer_file_cut_inside_a_utf8_character_is_skipped(self):
        data = self.truncated_bytes()
        with self.assertRaises(UnicodeDecodeError):
            data.decode("utf-8")
        self.assert_skipped_both_ways("not valid UTF-8", data,
                                      extra=[f"WARNING: unreadable handoff skipped: {self.NEW_NAME}"])

    def test_F3_file_without_a_next_step_as_new_as_the_chosen_one_is_skipped(self):
        # catches `>=` written back as `>`: the old suite had no equal-mtime case
        self.assert_skipped_both_ways("no usable Exact Next Step", self.broken_text().encode("utf-8"))

    def test_F3_undecodable_file_of_another_project_keeps_only_its_unreadable_warning(self):
        old = self.write_handoff("2026-11-01-old-session.tmp", self.valid_handoff_text(), mtime=self.OLD)
        self.write_raw(self.NEW_NAME, self.truncated_bytes(toplevel=(self.tmp / "other").as_posix()), self.NEW)
        out = self.combined(self.run_state("--resume", "--c"))
        self.assertEqual(self.lines_with(out, "handoff: "), [f"handoff: {old}"], out)
        self.assertEqual(self.lines_with(out, "WARNING: unreadable handoff skipped:"),
                         [f"WARNING: unreadable handoff skipped: {self.NEW_NAME}"], out)
        self.assertEqual(self.lines_with(out, "WARNING: newer handoff skipped"), [], out)
        self.assertEqual(self.lines_with(out, "continue:"), ["continue: yes (--c)"], out)

    def test_F3_empty_file_older_than_the_chosen_one_is_not_reported(self):
        self.write_raw("2026-11-01-empty-session.tmp", b"", self.OLD - 1)
        new = self.write_handoff("2026-11-02-new-session.tmp", self.valid_handoff_text(), mtime=self.OLD)
        out = self.combined(self.run_state("--resume", "--c"))
        self.assertEqual(self.lines_with(out, "handoff: "), [f"handoff: {new}"], out)
        self.assertEqual(self.lines_with(out, "WARNING: newer handoff skipped"), [], out)
        self.assertEqual(self.lines_with(out, "continue:"), ["continue: yes (--c)"], out)

    def test_F3_valid_file_as_new_as_the_chosen_one_is_not_reported(self):
        self.write_handoff("2026-11-01-a-session.tmp", self.valid_handoff_text(), mtime=self.OLD)
        self.write_handoff("2026-11-01-b-session.tmp", self.valid_handoff_text(), mtime=self.OLD)
        out = self.combined(self.run_state("--resume", "--c"))
        self.assertEqual(self.lines_with(out, "WARNING: newer handoff skipped"), [], out)
        self.assertEqual(self.lines_with(out, "continue:"), ["continue: yes (--c)"], out)

    def test_F3_mixed_reasons_count_as_one_kind_capped_at_3_lines(self):
        self.write_handoff("2026-11-01-old-session.tmp", self.valid_handoff_text(), mtime=self.OLD)
        self.write_raw("2026-11-02-a-session.tmp", b"", self.NEW + 3)
        self.write_raw("2026-11-02-b-session.tmp", self.unknown_project_text().encode("utf-8"), self.NEW + 2)
        self.write_raw("2026-11-02-c-session.tmp", self.truncated_bytes(), self.NEW + 1)
        self.write_raw("2026-11-02-d-session.tmp", self.broken_text().encode("utf-8"), self.NEW)
        out = self.combined(self.run_state("--resume", "--c"))
        self.assertEqual(self.lines_with(out, "WARNING: newer handoff skipped"), [
            f"{self.SKIP}(empty file): 2026-11-02-a-session.tmp",
            f"{self.SKIP}(project unknown): 2026-11-02-b-session.tmp",
            f"{self.SKIP}(not valid UTF-8, no usable Exact Next Step): … and 2 more",
        ], out)
        self.assertEqual(self.lines_with(out, "continue:"), ["continue: no (newer handoff skipped)"], out)

    def test_F3_default_mode_prints_no_skipped_warning(self):
        old = self.pair()
        out = self.combined(self.run_state())
        self.assertEqual(self.lines_with(out, "WARNING: newer handoff skipped"), [], out)
        self.assertEqual(self.lines_with(out, "previous handoff:"), [f"previous handoff: {old}"], out)


# --- F2/17.3: resume mode hides the checker's size warning (a resume cannot shrink the file) ----------
class SizeWarningHiddenTests(StateTestCase):
    SIZE = "WARNING: handoff file is"

    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.fake = FIXTURES / "fake_checker.py"

    def resume_with_fake(self, mode):
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        return self.run_state("--resume", extra_env={"HANDOFF_CHECKER": str(self.fake), "FAKE_CHECKER_MODE": mode})

    def test_F2_size_warning_is_not_shown_in_resume_output(self):
        out = self.combined(self.resume_with_fake("sizewarn"))
        self.assertNotIn(self.SIZE, out)
        self.assertIn("  [PASS] all checks passed", out)
        self.assertEqual(self.lines_with(out, "handoff check:"), ["handoff check: exit 0"], out)

    def test_F2_size_warning_does_not_use_up_the_excerpt_cap(self):
        out = self.combined(self.resume_with_fake("sizewarn_cap"))
        self.assertNotIn(self.SIZE, out)
        self.assertEqual(len([ln for ln in out.splitlines() if ln.startswith("  ")]), 8, out)
        self.assertNotIn("more", out)

    def test_F2_checker_run_record_keeps_the_size_warning(self):
        text = self.valid_handoff_text() + "\n" + "padding line that only adds size\n" * 800
        self.assertGreater(len(text.encode("utf-8")), 24 * 1024)
        self.write_handoff("2026-11-01-work-session.tmp", text)
        proc = self.run_state("--resume")
        self.assertNotIn(self.SIZE, self.combined(proc))
        recs = [json.loads(ln) for ln in (self.tmp / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
        check = [r for r in recs if r["mode"] == "check"]
        self.assertEqual(len(check), 1, recs)
        self.assertTrue(any(ln.startswith(self.SIZE) for ln in check[0]["stdout"]), check[0])
        resume = [r for r in recs if r["mode"] == "resume"]
        self.assertFalse(any(self.SIZE in ln for ln in resume[0]["stdout"]), resume[0])


# --- L-9: exit codes and branch name ----------------------------------------------------
class ExitCodeTests(StateTestCase):
    NON_GIT_HANDOFF = (
        "# Session: 2026-11-01\n\n**Project:** plain\n**Toplevel:** @@TOPLEVEL@@\n**Continues:** none\n\n"
        "## Session State\n\n- **Branch:** n/a\n- **HEAD:** n/a\n- **Uncommitted changes:** n/a\n"
        "- **Unpushed commits:** n/a\n- **Lockfile changed:** n/a\n- **Live subagents:** none\n"
        "- **Live runners:** none\n- **Live scheduled:** none\n\n"
        "## Goal (carried)\n\n- **Origin:** /home/u/.claude/handoffs/2026-11-01-plain-session.tmp · 2026-11-01\n"
        "- **Goal:** Check the plain folder. User: \"check it\"\n"
        "- **Done-when:** the check passes\n- **Constraints:** none\n- **Changes:** none\n\n"
        "## Decisions Made\n\nNo major decisions made this session.\n\n"
        "## Exact Next Step\n\nRun the unit tests.\n"
    )

    def test_L9_outside_git_resume_found_and_passing_exits_0(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        self.write_handoff("2026-11-01-plain-session.tmp",
                           self.NON_GIT_HANDOFF.replace("@@TOPLEVEL@@", plain.as_posix()))
        proc = self.run_state("--resume", cwd=plain)
        self.assertEqual(self.lines_with(proc.stdout, "handoff check:"), ["handoff check: exit 0"], proc.stdout)
        self.assertEqual(proc.returncode, 0, self.combined(proc))

    def test_HC_outside_git_handoff_without_session_state_fails_the_check(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        text = self.NON_GIT_HANDOFF.replace("@@TOPLEVEL@@", plain.as_posix())
        start, end = text.index("## Session State"), text.index("## Goal (carried)")
        self.write_handoff("2026-11-01-plain-session.tmp", text[:start] + text[end:])
        proc = self.run_state("--resume", cwd=plain)
        self.assertEqual(self.lines_with(proc.stdout, "handoff check:"), ["handoff check: exit 1"], proc.stdout)
        self.assertIn("Session State", proc.stdout)

    def test_HC_na_branch_is_not_recorded(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        self.write_handoff("2026-11-01-plain-session.tmp",
                           self.NON_GIT_HANDOFF.replace("@@TOPLEVEL@@", plain.as_posix()))
        proc = self.run_state("--resume", cwd=plain)
        self.assertEqual(self.lines_with(proc.stdout, "handoff branch:"), ["handoff branch: not recorded"], proc.stdout)

    def test_L9_outside_git_default_mode_exits_0(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        proc = self.run_state(cwd=plain)
        self.assertTrue(self.lines_with(proc.stdout, "toplevel: not a git repository"), proc.stdout)
        self.assertEqual(proc.returncode, 0, self.combined(proc))

    def test_L9_branch_without_commits_is_named(self):
        self.git("init", "-q", "-b", "main")
        self.assertEqual(self.lines_with(self.run_state().stdout, "branch: "), ["branch: main"])


# --- L-10: warnings capped per kind -------------------------------------------------------
class WarningCapTests(StateTestCase):
    def test_L10_rules_section_warnings_capped_at_3_lines(self):
        self.init_repo({"a.txt": "a\n"})
        body = "# rules\n\n" + "".join(f"## note-{i}\ntext\n\n" for i in range(6))
        self.write(".claude/handoff-rules.local.md", body)
        proc = self.run_state()
        warns = self.lines_with(proc.stdout, "WARNING: rules file section outside override points:")
        self.assertEqual(len(warns), 3, proc.stdout)
        self.assertIn("and 4 more", warns[-1])

    def test_L10_unreadable_handoff_warnings_capped_at_3_lines(self):
        self.init_repo({"a.txt": "a\n"})
        self.write_handoff("2026-11-01-good-session.tmp", self.valid_handoff_text(), mtime=1_700_000_000)
        for i in range(5):
            (self.handoffs / f"2026-11-0{i + 2}-bad{i}-session.tmp").write_bytes(b"\xff\xfe not utf-8\n")
        proc = self.run_state("--resume")
        warns = self.lines_with(self.combined(proc), "WARNING: unreadable handoff skipped:")
        self.assertEqual(len(warns), 3, self.combined(proc))
        self.assertIn("and 3 more", warns[-1])


# --- A12: run log --------------------------------------------------------------------------
class RunLogTests(StateTestCase):
    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.log = self.tmp / "runs.jsonl"

    def records(self):
        return [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]

    def test_A12_default_mode_appends_one_record(self):
        proc = self.run_state()
        recs = self.records()
        self.assertEqual(len(recs), 1)
        rec = recs[0]
        self.assertEqual((rec["script"], rec["mode"], rec["exit"]), ("handoff_state.py", "handoff", 0))
        self.assertEqual(rec["stdout"], proc.stdout.splitlines())
        self.assertEqual(rec["args"], [str(self.repo)])
        self.assertEqual(Path(rec["toplevel"]).resolve(), self.repo)
        self.assertIsNone(rec["handoff"])
        self.assertIsNone(rec["continue"])
        self.assertIsNone(rec["checker"])

    def test_A12_resume_records_handoff_continue_and_checker(self):
        path = self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        proc = self.run_state("--resume", "--c")
        recs = self.records()
        self.assertEqual([r["mode"] for r in recs], ["check", "resume"], recs)
        check, rec = recs
        self.assertEqual(rec["handoff"], str(path))
        self.assertEqual(rec["continue"], "yes (--c)")
        self.assertEqual(rec["checker"], 0)
        self.assertEqual(rec["exit"], proc.returncode)
        lines = proc.stdout.splitlines()
        self.assertEqual(rec["stdout"], [ln for ln in lines if not ln.startswith(" ")])
        self.assertEqual(rec["omitted_lines"], sum(ln.startswith(" ") for ln in lines))
        self.assertGreater(rec["omitted_lines"], 0, "the checker result line is indented")
        self.assertEqual(check["handoff"], str(path))

    def test_M3_handoff_body_excerpts_stay_out_of_the_log(self):
        items = "".join(f"- SECRET-ITEM-{i} body text that only the handoff may hold, nothing else\n" for i in range(5))
        text = self.valid_handoff_text().replace("## Requirement Changes", f"## What Has NOT Been Tried Yet\n{items}\n## Requirement Changes")
        self.write_handoff("2026-11-01-work-session.tmp", text)
        proc = self.run_state("--resume")
        self.assertIn("SECRET-ITEM-0", proc.stdout, "the checker reports the failing items on screen")
        log = self.log.read_text(encoding="utf-8")
        self.assertNotIn("SECRET-ITEM", log)
        self.assertEqual([r["checker"] for r in self.records() if r["mode"] == "resume"], [1])

    def test_A12_unwritable_log_warns_on_stderr_and_keeps_exit(self):
        blocker = self.tmp / "blocker"
        blocker.write_text("file", encoding="utf-8")
        proc = self.run_state(extra_env={"HANDOFF_LOG": str(blocker / "x" / "runs.jsonl")})
        self.assertEqual(proc.returncode, 0, self.combined(proc))
        self.assertEqual(len(self.lines_with(proc.stderr, "WARNING: run log not written:")), 1, proc.stderr)
        self.assertNotIn("run log", proc.stdout)

    def test_M3_token_in_live_item_name_stays_out_of_the_log(self):
        token = "gh" + "p_" + "Ab3" * 12  # built here, so no complete token sits in any file
        item = "\n".join([f"  - name: worker-{token} (h7)", "    does: reviews the diff",
                          "    decision: Use the sample approach", "    result: /home/u/out/review.md",
                          "    done-when: the transcript ends with end_turn", "    after-return: fold the findings in"])
        text = self.valid_handoff_text().replace("- **Live subagents:** none", "- **Live subagents:**\n" + item)
        self.write_handoff("2026-11-01-work-session.tmp", text)
        proc = self.run_state("--resume")
        self.assertIn(f"live subagent: worker-{token} (h7)", proc.stdout, "the briefing is not redacted")
        self.assertEqual(self.log.read_text(encoding="utf-8").count(token), 0)
        (rec,) = [r for r in self.records() if r["mode"] == "resume"]
        self.assertIn("live subagent: worker-REDACTED (h7) -> lost (no transcript)", rec["stdout"])

    def test_M4_tee_splits_on_newline_only(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("handoff_state_tee", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        tee = mod._Tee(StringIO())
        self.assertEqual(tee.lines(), [])
        tee.write("  a\u2028b\x85c\x0bd\x0ce\x1cf\x1dg\x1eh\n")
        tee.write("next")
        self.assertEqual(tee.lines(), ["  a\u2028b\x85c\x0bd\x0ce\x1cf\x1dg\x1eh", "next"])

    def test_A12_off_writes_nothing(self):
        self.run_state(extra_env={"HANDOFF_LOG": "off"})
        self.assertFalse(self.log.exists())
        self.assertFalse((self.home / ".claude" / "handoffs" / ".state" / "runs.jsonl").exists())


class BrokenCheckerRecordTests(StateTestCase):
    """N2: a check_handoff.py that cannot be imported still leaves a record, with no stdout line in it."""
    BASE_COMMIT = "c34a100e08ab4c4fc09f7ab3abaa31ae36281fad"

    def sources(self):
        """{label: {name: bytes}} of the base-commit and current handoff_state.py + run_log.py."""
        out = {"base": {}, "new": {}}
        for name in ("handoff_state.py", "run_log.py"):
            out["new"][name] = (ROOT / "scripts" / name).read_bytes()
            out["base"][name] = (BASE_SNAPSHOTS / self.BASE_COMMIT[:7] / name).read_bytes()
        out["new"]["rules_layer.py"] = (ROOT / "scripts" / "rules_layer.py").read_bytes()  # imported since WU6
        out["new"]["devenv_state.py"] = (ROOT / "scripts" / "devenv_state.py").read_bytes()  # project key, lean line
        return out

    def test_N2_unloadable_checker_still_writes_an_empty_record(self):
        token = "gh" + "p_" + "Ab3" * 12  # built here, so no complete token sits in any file
        self.init_repo({"a.txt": "a\n"})
        item = "\n".join([f"  - name: worker-{token} (h7)", "    does: reviews the diff",
                          "    decision: Use the sample approach", "    result: /home/u/out/review.md",
                          "    done-when: the transcript ends with end_turn", "    after-return: fold the findings in"])
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text().replace(
            "- **Live subagents:** none", "- **Live subagents:**\n" + item))
        sources = self.sources()
        folder = self.tmp / "scripts"  # one folder for both versions: the checker's traceback names its path
        folder.mkdir()
        (folder / "check_handoff.py").write_text('raise ImportError("broken install")\n', encoding="utf-8")
        for args in ((), ("--resume",)):
            with self.subTest(args=args):
                runs, logs = {}, {}
                for label, files in sources.items():
                    for name, data in files.items():
                        (folder / name).write_bytes(data)
                    logs[label] = self.tmp / f"{label}-{len(args)}.jsonl"
                    runs[label] = subprocess.run(
                        [sys.executable, str(folder / "handoff_state.py"), str(self.repo), *args],
                        capture_output=True, text=True, encoding="utf-8", errors="replace",
                        env=self.env(HANDOFF_LOG=str(logs[label])), cwd=str(self.tmp))
                new, base = runs["new"], runs["base"]
                plan_free = "".join(ln for ln in new.stdout.splitlines(True) if not ln.startswith(("read plan:", "handoff folder:", "handoff file folder:")))  # hofhome-u1: K3
                old_history = self.home / ".claude" / "handoffs" / "history" / f"proj-{hashlib.sha1(self.repo.as_posix().encode('utf-8')).hexdigest()[:8]}.md"  # hofhome-u1: K1
                expected = base.stdout.replace(f"history file: {old_history} ", f"history file: {self.repo / '.devenv-handoff' / 'history.md'} ")  # hofhome-u1: K1
                expected = self.with_lean_default(expected, "lockfile changed:" if args else "diffstat:")  # leanon
                if args:  # hofpart: this copy has no step_parts.py, so a warning names the whole step file
                    expected += f"read step: {self.tmp / 'skills' / 'resume-handoff' / 'steps' / 'exceptions.md'} (whole file)\n"
                self.assertEqual((new.returncode, plan_free), (base.returncode, expected))  # the read plan is new  # hofhome-u1: K1 K3
                self.assertIn("WARNING: placeholder check unavailable", new.stdout)
                recs = [json.loads(ln) for ln in logs["new"].read_text(encoding="utf-8").splitlines()]
                self.assertEqual(len(recs), 1, new.stderr)
                rec = recs[0]
                self.assertEqual((rec["script"], rec["exit"]), ("handoff_state.py", new.returncode))
                self.assertEqual((rec["stdout"], rec["warnings"], rec["omitted_lines"]), ([], [], 0))
                self.assertEqual(logs["new"].read_text(encoding="utf-8").count(token), 0)
                self.assertNotIn("run log not written", new.stderr)


# --- R7: run log signals (project key, caller marker on the checker subprocess) ---------------
class RunSignalTests(StateTestCase):
    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.log = self.tmp / "runs.jsonl"

    def own_records(self):
        recs = [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]
        return [r for r in recs if r["script"] == "handoff_state.py"]

    def key_of(self, proc):
        (line,) = self.lines_with(proc.stdout, "project key: ")
        return line[len("project key: "):]

    def test_R7_record_project_is_project_key(self):
        wt = self.tmp / "wt"
        self.git("worktree", "add", "-q", "-b", "feat", str(wt))
        plain = self.tmp / "plain"
        plain.mkdir()
        for label, cwd in (("git", self.repo), ("linked worktree", wt), ("outside git", plain)):
            for args in ((), ("--resume",)):
                with self.subTest(where=label, args=args):
                    self.log.unlink(missing_ok=True)
                    proc = self.run_state(*args, cwd=cwd)
                    (rec,) = self.own_records()
                    self.assertEqual(rec["project"], self.key_of(proc), proc.stdout)

    def test_R7_checker_gets_caller_env(self):
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        proc = self.run_state("--resume", extra_env={
            "HANDOFF_CHECKER": str(FIXTURES / "fake_checker.py"), "FAKE_CHECKER_MODE": "env"})
        self.assertIn("[PASS] caller=handoff_state.py", proc.stdout, self.combined(proc))

    def test_R7_caller_marker_overrides_a_user_value_on_the_subprocess_only(self):
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        proc = self.run_state("--resume", extra_env={
            "HANDOFF_CHECKER": str(FIXTURES / "fake_checker.py"), "FAKE_CHECKER_MODE": "env",
            "HANDOFF_CALLER": "something-else"})
        self.assertIn("[PASS] caller=handoff_state.py", proc.stdout, self.combined(proc))
        (rec,) = [r for r in self.own_records() if r["mode"] == "resume"]
        self.assertIsNone(rec["caller"], "an unlisted value is never recorded")

    def test_R7_marker_is_not_set_on_the_current_process(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("handoff_state_under_test", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        handoff = self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        env = {k: v for k, v in os.environ.items() if k != "HANDOFF_CALLER"}
        env.update(HANDOFF_CHECKER=str(FIXTURES / "fake_checker.py"), FAKE_CHECKER_MODE="env")
        with mock.patch.dict(os.environ, env, clear=True), redirect_stdout(StringIO()) as out:
            mod.run_checker(handoff, False)
            self.assertNotIn("HANDOFF_CALLER", os.environ)
        self.assertIn("[PASS] caller=handoff_state.py", out.getvalue())

    def test_R7_own_record_caller_null(self):
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        self.run_state("--resume")
        recs = self.own_records()
        self.assertEqual([r["mode"] for r in recs], ["resume"])
        self.assertTrue(all("caller" in r and r["caller"] is None for r in recs), recs)

    def test_R7_real_checker_record_carries_the_caller(self):
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        sid = "0b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d"
        self.run_state("--resume", extra_env={"CLAUDE_CODE_SESSION_ID": sid})
        recs = [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]
        check = [r for r in recs if r["script"] == "check_handoff.py"]
        self.assertEqual([r["caller"] for r in check], ["handoff_state.py"])
        self.assertEqual([r["session_id"] for r in recs], [sid] * len(recs))

    def test_R7_exported_caller_never_stamps_the_own_record(self):
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        for args in ((), ("--resume",)):
            with self.subTest(args=args):
                self.log.unlink(missing_ok=True)
                self.run_state(*args, extra_env={"HANDOFF_CALLER": "handoff_state.py"})
                (rec,) = self.own_records()
                self.assertIsNone(rec["caller"])

    def test_R7_fail_codes_and_bytes_null(self):
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        self.run_state()
        self.run_state("--resume")
        recs = self.own_records()
        self.assertEqual(len(recs), 2)
        for rec in recs:
            with self.subTest(mode=rec["mode"]):
                self.assertIn("fail_codes", rec)
                self.assertIn("handoff_bytes", rec)
                self.assertIsNone(rec["fail_codes"])
                self.assertIsNone(rec["handoff_bytes"])


# --- 14.2: previous handoff and history file (default mode) ------------------------------------
class ChainLinesTests(StateTestCase):
    def history_name(self, folder, key):
        return f"{folder}-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:8]}.md"

    def one(self, proc, prefix):
        found = self.lines_with(proc.stdout, prefix)
        self.assertEqual(len(found), 1, proc.stdout)
        value = found[0][len(prefix):].strip()
        if prefix == "history file:":
            m = re.fullmatch(r"(.+) \((exists|new)\)", value)
            self.assertIsNotNone(m, f"history file line lacks (exists|new): {found[0]}")
            value = m.group(1)
        return value

    def test_L13_history_file_says_new_then_exists(self):
        self.init_repo({"a.txt": "a\n"})
        line = self.lines_with(self.run_state().stdout, "history file:")[0]
        self.assertTrue(line.endswith(" (new)"), line)
        path = Path(line[len("history file:"):-len(" (new)")].strip())
        path.parent.mkdir(parents=True)
        path.write_text("2026-11-01 · k · done · /x\n", encoding="utf-8", newline="\n")
        self.assertEqual(self.lines_with(self.run_state().stdout, "history file:"), [f"history file: {path} (exists)"])

    def test_C2_no_handoff_prints_previous_none(self):
        self.init_repo({"a.txt": "a\n"})
        self.assertEqual(self.one(self.run_state(), "previous handoff:"), "none")

    def test_C2_previous_is_newest_handoff_of_this_project(self):
        self.init_repo({"a.txt": "a\n"})
        mine_old = self.write_handoff("2026-11-01-mine-session.tmp", self.valid_handoff_text(), mtime=1_700_000_000)
        mine_new = self.write_handoff("2026-11-02-mine2-session.tmp", self.valid_handoff_text(), mtime=1_750_000_000)
        self.write_handoff("2026-11-03-theirs-session.tmp", self.valid_handoff_text(toplevel="/elsewhere/other"),
                           mtime=1_800_000_000)
        self.assertEqual(Path(self.one(self.run_state(), "previous handoff:")).resolve(), mine_new.resolve())
        self.assertNotEqual(mine_old, mine_new)

    def test_C2_previous_outside_git_uses_cwd_as_project(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        mine = self.write_handoff("2026-11-01-plain-session.tmp", self.valid_handoff_text(toplevel=plain.as_posix()))
        self.assertEqual(Path(self.one(self.run_state(cwd=plain), "previous handoff:")).resolve(), mine.resolve())

    def test_C2_previous_is_not_printed_in_resume_mode(self):
        self.init_repo({"a.txt": "a\n"})
        self.write_handoff("2026-11-01-mine-session.tmp", self.valid_handoff_text())
        self.assertEqual(self.lines_with(self.run_state("--resume").stdout, "previous handoff:"), [])

    def test_C3_history_file_path_has_folder_and_project_hash(self):
        self.init_repo({"a.txt": "a\n"})
        expected = self.repo / ".devenv-handoff" / "history.md"  # hofhome-u1: K1
        got = Path(self.one(self.run_state(), "history file:"))
        self.assertEqual(got.resolve(), expected.resolve())
        self.assertFalse(got.exists(), "the script prints the path only; the model appends to it")
        self.assertFalse(fnmatch(got.name, "*-session.tmp"))
        self.assertEqual(self.lines_with(self.run_state("--resume").stdout, "history file:"), [])

    def test_C3_history_file_outside_git_is_keyed_by_cwd(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        expected = self.home / ".claude" / "handoffs" / "history" / self.history_name("plain", plain.as_posix())
        self.assertEqual(Path(self.one(self.run_state(cwd=plain), "history file:")).resolve(), expected.resolve())

    def test_C3_history_file_of_linked_worktree_is_the_main_worktrees(self):
        self.init_repo({"a.txt": "a\n"})
        wt = self.tmp / "wt"
        self.git("worktree", "add", "-q", "-b", "feat", str(wt))
        expected = self.repo / ".devenv-handoff" / "history.md"  # hofhome-u1: K1
        self.assertEqual(Path(self.one(self.run_state(cwd=wt), "history file:")).resolve(), expected.resolve())

    def test_C2_default_mode_block_stays_within_18_lines_with_a_previous_handoff(self):  # hofhome-u1: K5
        self.init_repo({"a.txt": "a\n"})
        self.write("a.txt", "b\n")
        self.write("new_untracked_file.txt", "x\n")
        self.write_handoff("2026-11-01-mine-session.tmp", self.valid_handoff_text())
        out = self.run_state().stdout
        self.assertLessEqual(len(out.splitlines()), 18, out)  # hofhome-u1: K5 (15 + handoff folder + handoff file folder or its fixing line + older history file)
        for name in ("a.txt", "new_untracked_file.txt"):
            self.assertNotIn(name, out)


# --- 14.4: head line and commits since the handoff ------------------------------------------------
# --- handoff history append: one command instead of an improvised script ---------------------
class AppendHistoryTests(StateTestCase):
    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.history = self.history_path()

    def history_path(self):
        return Path(self.lines_with(self.run_state().stdout, "history file:")[0][len("history file:"):].rsplit(" (", 1)[0].strip())

    def append(self, text, cwd=None):
        return subprocess.run(
            [sys.executable, str(self.script), str(cwd or self.repo), "--append-history"],
            input=text.encode("utf-8"), capture_output=True,
            env=self.env(), cwd=str(self.tmp),
        )

    @staticmethod
    def out(proc):
        return proc.stdout.decode("utf-8"), proc.stderr.decode("utf-8")

    def test_appends_to_the_history_file_of_default_mode_and_creates_it(self):
        self.assertFalse(self.history.parent.exists())
        proc = self.append("2026-11-12 · k1 · done one · /x\n2026-11-12 · k2 · done two · ok\n")
        stdout, stderr = self.out(proc)
        self.assertEqual(proc.returncode, 0, stderr)
        self.assertEqual(stdout.splitlines()[-1], f"history: appended 2 · skipped 0 · {self.history}")
        self.assertEqual(self.history.read_bytes().decode("utf-8"),
                         "2026-11-12 · k1 · done one · /x\n2026-11-12 · k2 · done two · ok\n")

    def test_existing_key_is_skipped_and_old_lines_stay_byte_for_byte(self):
        self.history.parent.mkdir(parents=True)
        old = "2026-11-01 · k1 · old · /y\n".encode("utf-8")
        self.history.write_bytes(old)
        proc = self.append("2026-11-12 · k1 · again · /x\n2026-11-12 · k3 · new · /z\n")
        self.assertEqual(self.out(proc)[0].splitlines()[-1], f"history: appended 1 · skipped 1 · {self.history}")
        self.assertEqual(self.history.read_bytes(), old + "2026-11-12 · k3 · new · /z\n".encode("utf-8"))

    def test_duplicate_key_inside_one_input_is_written_once(self):
        proc = self.append("2026-11-12 · k1 · a · /x\n2026-11-12 · k1 · b · /y\n")
        self.assertEqual(self.out(proc)[0].splitlines()[-1], f"history: appended 1 · skipped 1 · {self.history}")
        self.assertEqual(self.history.read_text(encoding="utf-8"), "2026-11-12 · k1 · a · /x\n")

    def test_missing_final_newline_gets_one_before_the_new_lines(self):
        self.history.parent.mkdir(parents=True)
        self.history.write_bytes("2026-11-01 · k0 · old · /y".encode("utf-8"))
        proc = self.append("2026-11-12 · k1 · new · /z\n")
        self.assertEqual(proc.returncode, 0, self.out(proc)[1])
        self.assertEqual(self.history.read_text(encoding="utf-8"),
                         "2026-11-01 · k0 · old · /y\n2026-11-12 · k1 · new · /z\n")

    def test_input_without_final_newline_still_ends_the_line(self):
        self.append("2026-11-12 · k1 · new · /z")
        self.assertEqual(self.history.read_text(encoding="utf-8"), "2026-11-12 · k1 · new · /z\n")

    def test_one_bad_line_writes_nothing_and_exits_2_with_its_line_number(self):
        bad_lines = {
            "three fields": "2026-11-12 · k2 · only three",
            "five fields": "2026-11-12 · k2 · a · b · c",
            "bad date": "12/11/2026 · k2 · a · b",
            "empty key": "2026-11-12 ·  · a · b",
        }
        for name, bad in bad_lines.items():
            with self.subTest(name):
                proc = self.append(f"2026-11-12 · k1 · ok · /x\n{bad}\n")
                stdout, stderr = self.out(proc)
                self.assertEqual(proc.returncode, 2, stderr)
                self.assertRegex(stderr, r"line 2\b")
                self.assertFalse(self.history.exists(), "all or nothing")
                self.assertNotIn("history: appended", stdout)

    def test_five_field_line_names_the_comma_workaround(self):
        proc = self.append("2026-11-12 · k1 · C1 · C2 done · /x\n")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("use ',' inside a field", self.out(proc)[1])

    def test_key_match_is_exact_not_a_substring_of_the_old_file(self):
        self.history.parent.mkdir(parents=True)
        self.history.write_text("2026-11-01 · ab · mentions k9 here · /y\n", encoding="utf-8")
        proc = self.append("2026-11-12 · a · x · /1\n2026-11-12 · k9 · y · /2\n")
        self.assertEqual(self.out(proc)[0].splitlines()[-1], f"history: appended 2 · skipped 0 · {self.history}")

    def test_impossible_calendar_date_is_refused(self):
        proc = self.append("2026-13-45 · k1 · a · b\n")
        self.assertEqual(proc.returncode, 2)
        self.assertRegex(self.out(proc)[1], r"line 1\b")
        self.assertFalse(self.history.exists())

    def test_unwritable_history_folder_exits_2_with_one_line_and_no_traceback(self):
        folder = self.history.parent
        folder.parent.mkdir(parents=True, exist_ok=True)
        folder.write_text("a file where the folder should be\n", encoding="utf-8")
        proc = self.append("2026-11-12 · k1 · a · b\n")
        stderr = self.out(proc)[1]
        self.assertEqual(proc.returncode, 2, stderr)
        self.assertEqual(len(stderr.strip().splitlines()), 1, stderr)
        self.assertNotIn("Traceback", stderr)

    def test_extra_argument_is_refused_with_usage(self):
        proc = subprocess.run(
            [sys.executable, str(self.script), str(self.repo), "--append-history", "stray"],
            input=b"2026-11-12 \xc2\xb7 k1 \xc2\xb7 a \xc2\xb7 b\n", capture_output=True, env=self.env(), cwd=str(self.tmp),
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--append-history", self.out(proc)[0] + self.out(proc)[1])
        self.assertFalse(self.history.exists())

    def test_empty_input_creates_no_file(self):
        for text in ("", "\n\n"):
            with self.subTest(text=text):
                proc = self.append(text)
                self.assertEqual(proc.returncode, 0, self.out(proc)[1])
                self.assertEqual(self.out(proc)[0].splitlines()[-1], f"history: appended 0 · skipped 0 · {self.history}")
                self.assertFalse(self.history.exists())

    def test_linked_worktree_uses_the_main_worktrees_history_file(self):
        wt = self.tmp / "proj-wt"
        self.git("worktree", "add", "-q", str(wt), "-b", "side")
        proc = self.append("2026-11-12 · k1 · a · b\n", cwd=wt)
        self.assertEqual(proc.returncode, 0, self.out(proc)[1])
        self.assertTrue(self.history.is_file())


class CarryStoreTests(StateTestCase):
    """`--carry <handoff file>`: the items of the two accumulated sections go to the history file and the body gets
    their line numbers. Expected values are computed here with hashlib and bytes, not with the script's own helpers."""
    FAILED_HEAD = "## What Did NOT Work (and why)"
    DISCARDED_HEAD = "## Discarded Hypotheses"

    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        shown = self.lines_with(self.run_state().stdout, "history file:")[0]
        self.history = Path(shown[len("history file:"):].rsplit(" (", 1)[0].strip())
        self.today = date.today().isoformat()
        self.old_day = (date.today() - timedelta(days=3)).isoformat()

    # --- helpers -----------------------------------------------------------
    def item(self, title, why):
        return f"- **{title}** - failed because: {why}"

    def handoff(self, sections, name="sample-session.tmp"):
        """A handoff file under the temporary HOME; `sections` is (failed lines, discarded lines), None omits one."""
        failed, discarded = sections
        parts = ["# Handoff", "", f"**Toplevel:** {self.repo.as_posix()}", "", "## Session State",
                 "- branch: main", "", "---", ""]
        if failed is not None:
            parts += [self.FAILED_HEAD, ""] + list(failed) + ["", "---", ""]
        parts += ["## Open Work", "- keep this line", ""]
        if discarded is not None:
            parts += [self.DISCARDED_HEAD, ""] + list(discarded) + ["", "---", ""]
        parts += ["tail line", ""]
        return self.write_handoff(name, "\n".join(parts))

    def carry(self, *paths, cwd=None):
        return subprocess.run(
            [sys.executable, str(self.script), str(cwd or self.repo), "--carry", *[str(p) for p in paths]],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=self.env(), cwd=str(self.tmp),
        )

    def load_state(self):
        """scripts/handoff_state.py loaded as a module with HOME set to the temporary home."""
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            spec = importlib.util.spec_from_file_location("handoff_state_carry_test", SCRIPT)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        return mod

    def carry_here(self, mod, path):
        out, err = StringIO(), StringIO()
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}), \
                redirect_stdout(out), redirect_stderr(err):
            code = mod.carry(self.repo, str(path))
        return code, out.getvalue(), err.getvalue()

    def key(self, kind, text):
        return f"{kind}-{hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]}"

    def hist_line(self, kind, text, day=None):
        return f"{day or self.today} · {self.key(kind, text)} · {kind} · {text}"

    def hist_rows(self):
        rows = self.history.read_bytes().split(b"\n")
        return rows[:-1] if rows[-1] == b"" else rows

    def section(self, text, head):
        lines = text.split("\n")
        start = next(i for i, ln in enumerate(lines) if ln.startswith(head)) + 1
        end = start
        while end < len(lines) and not lines[end].startswith("## ") and lines[end] != "---":
            end += 1
        return lines[start:end]

    def counts(self, kind, new, kept, stored, ignored):
        return f"{kind} new={new} kept={kept} stored={stored} ignored={ignored}"

    def assert_untouched(self, proc, path, before, *pieces, history=None):
        """Exit 2, the fixed pieces on stderr, no traceback, the handoff and the history file as they were."""
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        for piece in pieces:
            self.assertIn(piece, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(path.read_bytes(), before)
        if history is None:
            self.assertFalse(self.history.exists())
        else:
            self.assertEqual(self.history.read_bytes(), history)

    def put_history(self, data):
        self.history.parent.mkdir(parents=True, exist_ok=True)
        self.history.write_bytes(data)

    @staticmethod
    def secret():
        return "gh" + "p_" + "a" * 36  # assembled at run time: no complete token in this file

    # --- tests ---------------------------------------------------------------
    def test_carry_gives_new_items_line_numbers_and_a_history_line(self):
        wide = "".join(chr(c) for c in (0xAC00, 0xB098, 0xB2E4))
        failed_item = self.item("Retry loop", "it hid the real error")
        discarded_item = self.item("Cache theory " + wide, "the cache was cold " + wide)
        path = self.handoff(([failed_item], [discarded_item]))
        path.chmod(0o640)
        before = path.read_text(encoding="utf-8")
        proc = self.carry(path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        after = path.read_text(encoding="utf-8")
        rows = self.hist_rows()
        with self.subTest("kinds and numbers"):
            self.assertEqual(self.section(after, self.FAILED_HEAD),
                             ["", f"History: {self.history} · 1 entries", failed_item + " · L1", ""])
            self.assertEqual(self.section(after, self.DISCARDED_HEAD),
                             ["", f"History: {self.history} · 1 entries", discarded_item + " · L2", ""])
        with self.subTest("history line"):
            self.assertEqual(rows, [self.hist_line("did-not-work", failed_item).encode("utf-8"),
                                    self.hist_line("discarded", discarded_item).encode("utf-8")])
        with self.subTest("rest of file"):
            kept = [re.sub(r" · L[0-9]+$", "", ln) for ln in after.split("\n") if not ln.startswith("History: ")]
            self.assertEqual("\n".join(kept), before)
        with self.subTest("mode kept"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        with self.subTest("non-ascii item"):
            columns = rows[1].split(" · ".encode("utf-8"), 3)
            self.assertEqual(columns[1], ("discarded-" + hashlib.sha1(discarded_item.encode("utf-8")).hexdigest()[:8]).encode())
            self.assertEqual(columns[3], discarded_item.encode("utf-8"))
            self.assertIn(wide.encode("utf-8"), columns[3])

    def test_carry_stores_a_folded_item_as_one_joined_line(self):
        head = self.item("Folded", "first part")
        path = self.handoff(([head, "  second part", "  third part"], None))
        proc = self.carry(path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with self.subTest("joined text"):
            self.assertEqual(self.hist_rows(),
                             [self.hist_line("did-not-work", head + " second part third part").encode("utf-8")])
        with self.subTest("pointer on last line"):
            lines = self.section(path.read_text(encoding="utf-8"), self.FAILED_HEAD)
            self.assertEqual(lines[2:5], [head, "  second part", "  third part · L1"])

    def test_carry_keeps_two_items_with_one_title_apart(self):
        one, two = self.item("Same title", "reason one"), self.item("Same title", "reason two")
        path = self.handoff(([one, two], None))
        proc = self.carry(path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.hist_rows(), [self.hist_line("did-not-work", one).encode("utf-8"),
                                            self.hist_line("did-not-work", two).encode("utf-8")])
        self.assertNotEqual(self.key("did-not-work", one), self.key("did-not-work", two))
        lines = self.section(path.read_text(encoding="utf-8"), self.FAILED_HEAD)
        self.assertEqual(lines[2:4], [one + " · L1", two + " · L2"])

    def test_carry_stores_one_item_twice_as_one_line(self):
        item = self.item("Twice", "listed two times")
        path = self.handoff(([item, item], None))
        proc = self.carry(path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.hist_rows(), [self.hist_line("did-not-work", item).encode("utf-8")])
        lines = self.section(path.read_text(encoding="utf-8"), self.FAILED_HEAD)
        self.assertEqual(lines[2:4], [item + " · L1", item + " · L1"])
        self.assertIn(self.counts("did-not-work", 2, 0, 1, 0), proc.stdout)

    def test_carry_ignores_a_broken_history_line_and_writes_a_new_one(self):
        item = self.item("Broken before", "an older cut line")
        key = self.key("did-not-work", item)
        broken = {
            "truncated": f"{self.today} · {key} · did-not-work · {item[:12]}",
            "edited text": f"{self.today} · {key} · did-not-work · {item} edited",
            "wrong label": f"{self.today} · {key} · discarded · {item}",
        }
        for label, line in broken.items():
            with self.subTest(label):
                path = self.handoff(([item], None))
                self.put_history((line + "\n").encode("utf-8"))
                proc = self.carry(path)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(self.hist_rows(), [line.encode("utf-8"),
                                                    self.hist_line("did-not-work", item).encode("utf-8")])
                lines = self.section(path.read_text(encoding="utf-8"), self.FAILED_HEAD)
                self.assertEqual(lines[2], item + " · L2")
                self.assertIn(self.counts("did-not-work", 1, 0, 1, 1), proc.stdout)

    def test_carry_refuses_one_key_with_two_texts(self):
        mod = self.load_state()
        first = self.handoff(([self.item("One", "reason one")], None), "first-session.tmp")
        second = self.handoff(([self.item("Two", "reason two"), self.item("Fresh", "its own key")], None), "second-session.tmp")
        real_key = mod.carry_key
        with mock.patch.object(mod, "carry_key", lambda kind, text: kind + "-00000000" if text.endswith(("reason one", "reason two")) else real_key(kind, text)):
            code, out, err = self.carry_here(mod, first)
            self.assertEqual(code, 0, err)
            history = self.history.read_bytes()
            before = second.read_bytes()
            code, out, err = self.carry_here(mod, second)
        self.assertEqual(code, 2, out + err)
        self.assertEqual(second.read_bytes(), before)
        self.assertEqual(self.history.read_bytes(), history)
        self.assertIn("same key, different text", err)

    def test_carry_with_a_secret_writes_nothing(self):
        token = self.secret()
        with self.subTest("in a section"):
            path = self.handoff(([self.item("Leaky", "it printed " + token), self.item("Fine", "no secret")], None))
            before = path.read_bytes()
            proc = self.carry(path)
            self.assert_untouched(proc, path, before)
            self.assertNotIn(token, proc.stdout + proc.stderr)
            self.assertIn("carry:", proc.stderr)
        with self.subTest("in the head"):
            path = self.handoff(([self.item("Fine", "no secret")], None))
            path.write_text(path.read_text(encoding="utf-8").replace("# Handoff\n", f"# Handoff {token}\n", 1),
                            encoding="utf-8", newline="\n")
            before = path.read_bytes()
            proc = self.carry(path)
            self.assert_untouched(proc, path, before)
            self.assertNotIn(token, proc.stdout + proc.stderr)
        with self.subTest("checker missing"):
            mod = self.load_state()
            path = self.handoff(([self.item("Fine", "no secret")], None))
            before = path.read_bytes()
            with mock.patch.object(mod, "checker_module", lambda: None):
                code, out, err = self.carry_here(mod, path)
            self.assertEqual(code, 2, out + err)
            self.assertIn("secret check unavailable", err)
            self.assertEqual(path.read_bytes(), before)
            self.assertFalse(self.history.exists())

    def test_carry_refuses_an_unknown_line_in_a_section(self):
        item = self.item("Known", "why")
        cases = {
            "prose line": (([item, "A sentence that is no item."], None), "A sentence that is no item.",
                           "What Did NOT Work"),
            "orphan indented line": ((None, [item, "", "  alone and indented"]), "  alone and indented",
                                     "Discarded Hypotheses"),
            "carriage return": (([item + chr(13)], None), item + chr(13), "What Did NOT Work"),
        }
        for label, (sections, bad, name) in cases.items():
            with self.subTest(label):
                path = self.handoff(sections)
                before = path.read_bytes()
                number = before.decode("utf-8").split("\n").index(bad) + 1
                proc = self.carry(path)
                self.assert_untouched(proc, path, before, f"line {number}", name)
        with self.subTest("misplaced history line"):
            variants = (([item, "History: x · 1 entries"], "History: x · 1 entries"),
                        (["History: a · 1 entries", "History: b · 1 entries", item], "History: b · 1 entries"))
            for failed, bad in variants:
                path = self.handoff((failed, None))
                before = path.read_bytes()
                number = before.decode("utf-8").split("\n").index(bad) + 1
                proc = self.carry(path)
                self.assert_untouched(proc, path, before, f"line {number}", "What Did NOT Work")

    def test_carry_leaves_the_file_alone_when_the_history_is_not_written(self):
        path = self.handoff(([self.item("Never stored", "history is blocked")], None))
        before = path.read_bytes()
        self.history.parent.parent.mkdir(parents=True, exist_ok=True)  # hofhome-u1: K1
        self.history.parent.write_text("a file where the history folder should be\n", encoding="utf-8")
        proc = self.carry(path)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("history file not written", proc.stderr)
        self.assertEqual(len(proc.stderr.strip().splitlines()), 1, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(path.read_bytes(), before)

    def test_carry_numbers_right_when_another_line_comes_first(self):
        mod = self.load_state()
        real_append = mod.carry_append
        other = self.hist_line("discarded", "- **Other** - failed because: another session was faster") + "\n"

        def racing(target, payload):
            real_append(target, other.encode("utf-8"))
            real_append(target, payload)

        one, two = self.item("Mine one", "first"), self.item("Mine two", "second")
        path = self.handoff(([one, two], None))
        with mock.patch.object(mod, "carry_append", racing):
            code, out, err = self.carry_here(mod, path)
        self.assertEqual(code, 0, err)
        rows = self.hist_rows()
        lines = self.section(path.read_text(encoding="utf-8"), self.FAILED_HEAD)
        for text, line in ((one, lines[2]), (two, lines[3])):
            number = int(line.rsplit(" · L", 1)[1])
            self.assertEqual(rows[number - 1], self.hist_line("did-not-work", text).encode("utf-8"))

    def test_carry_refuses_a_target_it_cannot_use(self):
        valid = self.handoff(([self.item("Valid", "elsewhere")], None), "inside-session.tmp").read_bytes()
        outside = self.tmp / "outside.md"
        outside.write_bytes(valid)
        link = self.handoffs / "link-session.tmp"
        link.symlink_to(outside)
        folder = self.handoffs / "a-folder"
        folder.mkdir()
        binary = self.handoffs / "binary-session.tmp"
        binary.write_bytes(b"\xff\xfe## What Did NOT Work\n")
        cases = (("outside folder", outside, "outside the handoffs folder"),
                 ("link out", link, "outside the handoffs folder"),
                 ("missing", self.handoffs / "nothing-session.tmp", "not a file"),
                 ("directory", folder, "not a file"),
                 ("not utf8", binary, "not valid UTF-8"))
        for label, target, piece in cases:
            with self.subTest(label):
                proc = self.carry(target)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn(piece, proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertFalse(self.history.exists())
        self.assertEqual(outside.read_bytes(), valid)
        self.assertEqual(binary.read_bytes(), b"\xff\xfe## What Did NOT Work\n")

    def test_carry_twice_gives_the_same_bytes(self):
        path = self.handoff(([self.item("Folded", "part one"), "  part two"], [self.item("Plain", "why")]))
        first = self.carry(path)
        self.assertEqual(first.returncode, 0, first.stderr)
        handoff_bytes, history_bytes = path.read_bytes(), self.history.read_bytes()
        second = self.carry(path)
        self.assertEqual(second.returncode, 0, second.stderr)
        with self.subTest("handoff bytes"):
            self.assertEqual(path.read_bytes(), handoff_bytes)
        with self.subTest("history bytes"):
            self.assertEqual(self.history.read_bytes(), history_bytes)
        with self.subTest("folded item twice"):
            self.assertIn(self.counts("did-not-work", 0, 1, 0, 0) + " · " + self.counts("discarded", 0, 1, 0, 0),
                          second.stdout)

    def test_carry_leaves_a_file_without_the_sections_alone(self):
        cases = {"no section": (None, None),
                 "section without items": (["No failed approaches yet."], ["None."])}
        for label, sections in cases.items():
            with self.subTest(label):
                path = self.handoff(sections)
                before = path.read_bytes()
                proc = self.carry(path)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(path.read_bytes(), before)
                self.assertFalse(self.history.exists())
                self.assertEqual(proc.stdout, "carry: " + self.counts("did-not-work", 0, 0, 0, 0) + " · "
                                 + self.counts("discarded", 0, 0, 0, 0) + f" · {self.history}\n")

    def test_carry_leaves_an_item_with_a_pointer_as_it_is(self):
        base = self.item("Old", "already kept")
        self.put_history((self.hist_line("did-not-work", base) + "\n").encode("utf-8"))
        old = base + " · L1"
        new = self.item("New", "fresh")
        path = self.handoff(([f"History: {self.history} · 1 entries", old, new], None))
        proc = self.carry(path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = self.section(path.read_text(encoding="utf-8"), self.FAILED_HEAD)
        self.assertEqual(lines, ["", f"History: {self.history} · 2 entries", old, new + " · L2", ""])
        self.assertEqual(self.hist_rows(), [self.hist_line("did-not-work", base).encode("utf-8"),
                                            self.hist_line("did-not-work", new).encode("utf-8")])
        self.assertIn(self.counts("did-not-work", 1, 1, 1, 0), proc.stdout)

    def test_carry_history_line_keeps_a_separator_inside_the_text(self):
        item = self.item("Odd · title", "because a · b happened")
        path = self.handoff(([item], None))
        first = self.carry(path)
        self.assertEqual(first.returncode, 0, first.stderr)
        row = self.hist_rows()[0].decode("utf-8")
        self.assertGreater(len(row.split(" · ")), 4)
        columns = row.split(" · ", 3)
        self.assertEqual(len(columns), 4)
        self.assertEqual(columns[1], self.key("did-not-work", item))
        self.assertEqual(columns[3], item)
        second = self.carry(path)
        self.assertIn(self.counts("did-not-work", 0, 1, 0, 0), second.stdout)
        self.assertEqual(len(self.hist_rows()), 1)

    def test_carry_takes_only_a_matching_whole_line_as_valid(self):
        item = self.item("Judged", "by the whole line")
        key = self.key("did-not-work", item)
        day = self.old_day
        filler = self.hist_line("discarded", "- **Filler** - failed because: unrelated", day=day)
        lines = {
            "control": self.hist_line("did-not-work", item, day=day).encode("utf-8"),
            "bad date": f"{self.today[:4]}-13-45 · {key} · did-not-work · {item}".encode("utf-8"),
            "hash differs": f"{day} · {key} · did-not-work · {item} changed".encode("utf-8"),
            "label differs": f"{day} · {key} · discarded · {item}".encode("utf-8"),
            "three columns": f"{day} · {key} · {item}".encode("utf-8"),
            "not utf8": f"{day} · {key} · did-not-work · ".encode("utf-8") + item.encode("utf-8") + b"\xff",
            "unknown kind": f"{day} · {key} · constraint · {item}".encode("utf-8"),
        }
        for label, line in lines.items():
            with self.subTest(label):
                path = self.handoff(([item], None))
                old = filler.encode("utf-8") + b"\n" + line + b"\n"
                self.put_history(old)
                proc = self.carry(path)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                pointer = self.section(path.read_text(encoding="utf-8"), self.FAILED_HEAD)[2]
                if label == "control":
                    self.assertEqual(self.history.read_bytes(), old)
                    self.assertEqual(pointer, item + " · L2")
                    self.assertIn(self.counts("did-not-work", 1, 0, 0, 0), proc.stdout)
                else:
                    self.assertEqual(self.history.read_bytes(),
                                     old + self.hist_line("did-not-work", item).encode("utf-8") + b"\n")
                    self.assertEqual(pointer, item + " · L3")
                    self.assertIn("did-not-work new=1 kept=0 stored=1", proc.stdout)

    def test_carry_counts_lines_by_newline_bytes_blank_lines_included(self):
        item = self.item("Counted", "by newline bytes")
        mine = self.hist_line("did-not-work", item).encode("utf-8")
        cases = {"blank line": (b"\n\n", 2),
                 "lone CR": (b"x" + chr(13).encode("ascii") + b"y\n", 1),
                 "no final newline": (b"abc", 1)}
        for label, (old, count) in cases.items():
            with self.subTest(label):
                path = self.handoff(([item], None))
                self.put_history(old)
                proc = self.carry(path)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                pointer = self.section(path.read_text(encoding="utf-8"), self.FAILED_HEAD)[2]
                self.assertEqual(pointer, item + f" · L{count + 1}")
                self.assertEqual(self.history.read_bytes().split(b"\n")[count], mine)

    def test_carry_keeps_old_history_bytes_and_ends_a_cut_line(self):
        item = self.item("Appended", "after old bytes")
        mine = self.hist_line("did-not-work", item).encode("utf-8")
        filler = self.hist_line("discarded", "- **Filler** - failed because: unrelated", day=self.old_day).encode("utf-8")
        with self.subTest("old bytes kept"):
            path = self.handoff(([item], None))
            old = filler + b"\n" + b"\xff\xfe not text\n"
            self.put_history(old)
            self.assertEqual(self.carry(path).returncode, 0)
            self.assertEqual(self.history.read_bytes(), old + mine + b"\n")
        with self.subTest("cut line gets newline"):
            path = self.handoff(([item], None))
            self.put_history(filler)
            self.assertEqual(self.carry(path).returncode, 0)
            self.assertEqual(self.history.read_bytes(), filler + b"\n" + mine + b"\n")
            lines = self.section(path.read_text(encoding="utf-8"), self.FAILED_HEAD)
            self.assertEqual(lines[2], item + " · L2")

    def test_carry_needs_exactly_one_path(self):
        path = self.handoff(([self.item("Unused", "usage only")], None))
        before = path.read_bytes()
        for label, paths in (("no path", ()), ("two paths", (path, path))):
            with self.subTest(label):
                proc = self.carry(*paths)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn("--carry", proc.stdout)
                self.assertEqual(path.read_bytes(), before)
                self.assertFalse(self.history.exists())

    def test_carry_rewrites_the_history_line_instead_of_adding_one(self):
        first, second, third = (self.item("First", "r1"), self.item("Second", "r2"), self.item("Third", "r3"))
        path = self.handoff(([first], [second]))
        self.assertEqual(self.carry(path).returncode, 0)
        with self.subTest("history line replaced"):
            text = path.read_text(encoding="utf-8").replace(first + " · L1\n", first + " · L1\n" + third + "\n", 1)
            path.write_text(text, encoding="utf-8", newline="\n")
            proc = self.carry(path)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            after = path.read_text(encoding="utf-8")
            self.assertEqual(after.count("History: "), 2)
            self.assertEqual(self.section(after, self.FAILED_HEAD),
                             ["", f"History: {self.history} · 2 entries", first + " · L1", third + " · L3", ""])
            self.assertEqual(self.section(after, self.DISCARDED_HEAD),
                             ["", f"History: {self.history} · 1 entries", second + " · L2", ""])
        with self.subTest("other history path"):
            other = self.tmp / "other"
            other.mkdir()
            self.git("init", "-q", "-b", "main", repo=other)
            (other / ".git" / "info").mkdir(parents=True, exist_ok=True)  # hofhome-u1: K2
            (other / ".git" / "info" / "exclude").write_text("/.devenv-handoff/\n", encoding="utf-8")  # hofhome-u1: K2
            handoff_bytes, history_bytes = path.read_bytes(), self.history.read_bytes()
            proc = self.carry(path, cwd=other)
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn("another history file", proc.stderr)
            self.assertEqual(path.read_bytes(), handoff_bytes)
            self.assertEqual(self.history.read_bytes(), history_bytes)

    def test_carry_prints_its_counts_on_the_last_line(self):
        base = self.item("Kept", "pointer already there")
        one, two, plain = self.item("One", "r1"), self.item("Two", "r2"), self.item("Plain", "r3")
        self.put_history((self.hist_line("did-not-work", base) + "\n" + f"{self.today} · {self.key('discarded', plain)} · discarded · {plain[:10]}\n").encode("utf-8"))
        kept = base + " · L1"
        path = self.handoff(([f"History: {self.history} · 3 entries", kept, one, two], [plain]))
        proc = self.carry(path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "carry: " + self.counts("did-not-work", 2, 1, 2, 0) + " · "
                         + self.counts("discarded", 1, 0, 1, 1) + f" · {self.history}\n")

    def test_carry_command_is_not_a_write_to_the_handoff_for_the_checker(self):
        path = self.handoff(([self.item("Any", "thing")], None))
        spec = importlib.util.spec_from_file_location("check_handoff_carry_test", ROOT / "scripts" / "check_handoff.py")
        checker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(checker)
        command = f"{sys.executable} {SCRIPT} {self.repo} --carry {path}"
        writes = checker.call_writes({"command": command}, "Bash")
        self.assertEqual([w for w in writes if str(path) in w[0]], [])

    def test_carry_command_is_not_judged_a_guarded_write_by_the_evidence_guard(self):
        path = self.handoff(([self.item("Any", "thing")], None))
        spec = importlib.util.spec_from_file_location("hook_read_carry_test", ROOT / "scripts" / "hook_read.py")
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
        command = f"{sys.executable} {SCRIPT} {self.repo} --carry {path}"
        self.assertEqual(hook.evidence_hit("Bash", {"command": command}, str(self.home / ".claude"), str(self.repo)), 0)


class CarryChainTests(StateTestCase):
    """`--carry` with a previous handoff named by `**Continues:**`: its items of the two sections are stored in the
    history file and not written back; the new file keeps only its own items. Expected values are computed here with
    hashlib and bytes, not with the script's own helpers."""
    FAILED_HEAD = "## What Did NOT Work (and why)"
    DISCARDED_HEAD = "## Discarded Hypotheses"

    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        shown = self.lines_with(self.run_state().stdout, "history file:")[0]
        self.history = Path(shown[len("history file:"):].rsplit(" (", 1)[0].strip())
        self.today = date.today().isoformat()
        # the Korean words for "user" and "decision", built from code points so this file keeps to ASCII
        self.user = chr(0xC0AC) + chr(0xC6A9) + chr(0xC790)
        self.mark = " (" + self.user + " " + chr(0xACB0) + chr(0xC815) + ")"

    # --- helpers -----------------------------------------------------------
    def item(self, title, why):
        return f"- **{title}** - failed because: {why}"

    def short(self, title, number, mark=""):
        return f"- **{title}**{mark} · L{number}"

    def handoff(self, sections, name="sample-session.tmp", continues=None):
        """A handoff file under the temporary HOME; `sections` is (failed lines, discarded lines), None omits one;
        `continues` is the text of the head line `**Continues:**` (no such line when None)."""
        failed, discarded = sections
        parts = ["# Handoff", "", f"**Toplevel:** {self.repo.as_posix()}"]
        if continues is not None:
            parts.append(f"**Continues:** {continues}")
        parts += ["", "## Session State", "- branch: main", "", "---", ""]
        if failed is not None:
            parts += [self.FAILED_HEAD, ""] + list(failed) + ["", "---", ""]
        parts += ["## Open Work", "- keep this line", ""]
        if discarded is not None:
            parts += [self.DISCARDED_HEAD, ""] + list(discarded) + ["", "---", ""]
        parts += ["tail line", ""]
        return self.write_handoff(name, "\n".join(parts))

    def chained(self, prev, sections, name, continues=None):
        """A handoff whose head continues the file `prev` (or the given `**Continues:**` text)."""
        return self.handoff(sections, name, str(prev) if continues is None else continues)

    def made(self, sections, name):
        """A previous handoff in the new format: a plain handoff that `--carry` has run on once."""
        path = self.handoff(sections, name)
        proc = self.carry(path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return path

    def old_format(self, sections, name):
        """A previous handoff in the old format: no History line, no pointers."""
        return self.handoff(sections, name)

    def carry(self, *paths, cwd=None):
        return subprocess.run(
            [sys.executable, str(self.script), str(cwd or self.repo), "--carry", *[str(p) for p in paths]],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=self.env(), cwd=str(self.tmp),
        )

    def load_state(self):
        """scripts/handoff_state.py loaded as a module with HOME set to the temporary home."""
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            spec = importlib.util.spec_from_file_location("handoff_state_chain_test", SCRIPT)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        return mod

    def carry_here(self, mod, path):
        out, err = StringIO(), StringIO()
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}), \
                redirect_stdout(out), redirect_stderr(err):
            code = mod.carry(self.repo, str(path))
        return code, out.getvalue(), err.getvalue()

    def key(self, kind, text):
        return f"{kind}-{hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]}"

    def hist_line(self, kind, text, day=None):
        return f"{day or self.today} · {self.key(kind, text)} · {kind} · {text}"

    def hist_rows(self):
        rows = self.history.read_bytes().split(b"\n")
        return rows[:-1] if rows[-1] == b"" else rows

    def number(self, kind, text):
        """The line number of the history line of an item."""
        return self.hist_rows().index(self.hist_line(kind, text).encode("utf-8")) + 1

    def section(self, text, head):
        lines = text.split("\n")
        start = next(i for i, ln in enumerate(lines) if ln.startswith(head)) + 1
        end = start
        while end < len(lines) and not lines[end].startswith("## ") and lines[end] != "---":
            end += 1
        return lines[start:end]

    def counts(self, kind, new, kept, stored, ignored):
        return f"{kind} new={new} kept={kept} stored={stored} ignored={ignored}"

    def put_history(self, data):
        self.history.parent.mkdir(parents=True, exist_ok=True)
        self.history.write_bytes(data)

    def snapshot(self, *paths):
        """The bytes of the given files and of the history file (None when it does not exist)."""
        return [p.read_bytes() for p in paths], (self.history.read_bytes() if self.history.exists() else None)

    def assert_untouched(self, proc, paths, before, *pieces):
        """Exit 2, then the handoffs (this one and the previous one) and the history file as they were, then the
        fixed pieces on stderr."""
        files, history = before
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertEqual([p.read_bytes() for p in paths], files)
        if history is None:
            self.assertFalse(self.history.exists())
        else:
            self.assertEqual(self.history.read_bytes(), history)
        self.assertNotIn("Traceback", proc.stderr)
        for piece in pieces:
            self.assertIn(piece, proc.stderr)

    @staticmethod
    def secret():
        return "gh" + "p_" + "a" * 36  # assembled at run time: no complete token in this file

    # --- tests ---------------------------------------------------------------
    def test_carry_shortens_the_items_of_a_new_format_previous_handoff(self):
        a, b, d = self.item("Alpha", "reason a"), self.item("Beta", "reason b"), self.item("Delta", "reason d")
        prev = self.made(([a, b], [d]), "prev-session.tmp")
        prev_bytes, prefix = prev.read_bytes(), self.history.read_bytes()
        x, y = self.item("Xray", "reason x"), self.item("Yank", "reason y")
        new = self.chained(prev, ([x], [y]), "new-session.tmp")
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        after = new.read_text(encoding="utf-8")
        failed, discarded = self.section(after, self.FAILED_HEAD), self.section(after, self.DISCARDED_HEAD)
        with self.subTest("previous items stored, not written back"):
            self.assertEqual(self.hist_rows()[:3], [self.hist_line(kind, t).encode("utf-8") for kind, t in
                                                    (("did-not-work", a), ("did-not-work", b), ("discarded", d))])
            for title in ("Alpha", "Beta", "Delta"):
                self.assertNotIn(f"**{title}**", after)
        with self.subTest("new items only"):
            self.assertEqual(failed, ["", f"History: {self.history} · 1 entries", x + " · L4", ""])
            self.assertEqual(discarded, ["", f"History: {self.history} · 1 entries", y + " · L5", ""])
        with self.subTest("numbers"):
            old = self.section(prev.read_text(encoding="utf-8"), self.FAILED_HEAD)
            self.assertEqual([ln.rsplit(" · L", 1)[1] for ln in old[2:4]], ["1", "2"])
            self.assertEqual(failed[2].rsplit(" · L", 1)[1], "4")
        with self.subTest("history bytes"):
            self.assertEqual(self.history.read_bytes(), prefix + (self.hist_line("did-not-work", x) + "\n"
                                                                  + self.hist_line("discarded", y) + "\n").encode("utf-8"))
        with self.subTest("entries count"):
            self.assertEqual(failed[1], f"History: {self.history} · 1 entries")
            self.assertEqual(discarded[1], f"History: {self.history} · 1 entries")
        with self.subTest("home path"):
            tilde = (Path("~") / prev.relative_to(self.home)).as_posix()
            again = self.chained(prev, ([x], [y]), "tilde-session.tmp", continues=tilde)
            proc = self.carry(again)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            text = again.read_text(encoding="utf-8")
            self.assertEqual(self.section(text, self.FAILED_HEAD), failed)
            self.assertEqual(self.section(text, self.DISCARDED_HEAD), discarded)
        self.assertEqual(prev.read_bytes(), prev_bytes)

    def test_carry_converts_an_old_format_previous_handoff(self):
        a, d = self.item("Alpha", "reason a"), self.item("Delta", "reason d")
        folded = [self.item("Folded", "first part"), "  second part"]
        prev = self.old_format(([a] + folded, [d]), "old-session.tmp")
        prev_bytes = prev.read_bytes()
        x, y = self.item("Xray", "reason x"), self.item("Yank", "reason y")
        new = self.chained(prev, ([x], [y]), "new-session.tmp")
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        after = new.read_text(encoding="utf-8")
        failed, discarded = self.section(after, self.FAILED_HEAD), self.section(after, self.DISCARDED_HEAD)
        with self.subTest("history order"):
            self.assertEqual(self.hist_rows(), [self.hist_line("did-not-work", a).encode("utf-8"),
                                                self.hist_line("did-not-work", folded[0] + " second part").encode("utf-8"),
                                                self.hist_line("did-not-work", x).encode("utf-8"),
                                                self.hist_line("discarded", d).encode("utf-8"),
                                                self.hist_line("discarded", y).encode("utf-8")])
        with self.subTest("not written back"):
            self.assertEqual(failed, ["", f"History: {self.history} · 1 entries", x + " · L3", ""])
            self.assertEqual(discarded, ["", f"History: {self.history} · 1 entries", y + " · L5", ""])
        with self.subTest("folded item"):
            self.assertNotIn("  second part", after)
            self.assertNotIn("**Folded**", after)
        with self.subTest("numbers"):
            self.assertIn(self.counts("did-not-work", 1, 0, 3, 0), proc.stdout)
            self.assertIn(self.counts("discarded", 1, 0, 2, 0), proc.stdout)
        self.assertEqual(prev.read_bytes(), prev_bytes)

    def test_carry_puts_the_previous_items_before_the_new_ones(self):
        a, b, c = self.item("Alpha", "reason a"), self.item("Beta", "reason b"), self.item("Gamma", "reason c")
        prev = self.made(([a, b, c], None), "prev-session.tmp")
        prev_bytes = prev.read_bytes()
        x, y = self.item("Xray", "reason x"), self.item("Yank", "reason y")
        new = self.chained(prev, ([y, x], None), "new-session.tmp")
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        failed = self.section(new.read_text(encoding="utf-8"), self.FAILED_HEAD)
        with self.subTest("previous only in the history file"):
            self.assertEqual(self.hist_rows()[:3], [self.hist_line("did-not-work", t).encode("utf-8") for t in (a, b, c)])
            self.assertFalse([ln for ln in failed if ln.startswith(("- **Alpha**", "- **Beta**", "- **Gamma**"))], failed)
        with self.subTest("new in written order"):
            self.assertEqual(failed, ["", f"History: {self.history} · 2 entries", y + " · L4", x + " · L5", ""])
        self.assertEqual(prev.read_bytes(), prev_bytes)

    def test_carry_keeps_a_new_item_with_the_title_of_a_previous_item(self):
        old, fresh = self.item("Same", "old"), self.item("Same", "new")
        prev = self.made(([old], None), "prev-session.tmp")
        prev_bytes = prev.read_bytes()
        new = self.chained(prev, ([fresh], None), "new-session.tmp")
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        failed = self.section(new.read_text(encoding="utf-8"), self.FAILED_HEAD)
        self.assertEqual(failed, ["", f"History: {self.history} · 1 entries", fresh + " · L2", ""])
        self.assertEqual(self.hist_rows(), [self.hist_line("did-not-work", old).encode("utf-8"),
                                            self.hist_line("did-not-work", fresh).encode("utf-8")])
        self.assertEqual(prev.read_bytes(), prev_bytes)

    def test_carry_keeps_a_rewritten_previous_item_in_full(self):
        a, b, x = self.item("Alpha", "reason a"), self.item("Beta", "reason b"), self.item("Xray", "reason x")
        prev = self.made(([a, b], None), "prev-session.tmp")
        prev_bytes = prev.read_bytes()
        new = self.chained(prev, ([a, x], None), "new-session.tmp")
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        failed = self.section(new.read_text(encoding="utf-8"), self.FAILED_HEAD)
        with self.subTest("kept in full"):  # this file wrote it again; Beta stays only in the history file
            self.assertEqual(failed, ["", f"History: {self.history} · 2 entries", a + " · L1", x + " · L3", ""])
        with self.subTest("no new history line"):
            rows = self.hist_rows()
            self.assertEqual(rows, [self.hist_line("did-not-work", t).encode("utf-8") for t in (a, b, x)])
            self.assertEqual(sum(1 for row in rows if self.key("did-not-work", a).encode("utf-8") in row), 1)
        self.assertEqual(prev.read_bytes(), prev_bytes)

    def test_carry_keeps_an_item_it_cannot_shorten_in_full(self):
        bare = ["- no title head here", "  folded second part"]
        long81 = "- **" + "t" * 81 + "** - failed because: too long"
        fits80 = "- **" + "u" * 80 + "** - failed because: just fits"
        prev = self.old_format((bare + [long81, fits80], None), "old-session.tmp")
        prev_bytes = prev.read_bytes()
        new = self.chained(prev, ([], None), "new-session.tmp")
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = self.section(new.read_text(encoding="utf-8"), self.FAILED_HEAD)
        with self.subTest("none written back"):  # whether it could be shortened or not, it is only in the history file
            self.assertEqual(lines, ["", f"History: {self.history} · 0 entries", ""])
        self.assertEqual(self.hist_rows(), [self.hist_line("did-not-work", "- no title head here folded second part").encode("utf-8"),
                                            self.hist_line("did-not-work", long81).encode("utf-8"),
                                            self.hist_line("did-not-work", fits80).encode("utf-8")])
        self.assertEqual(prev.read_bytes(), prev_bytes)

    def test_carry_marks_a_shortened_item_that_holds_a_user_decision(self):
        items = [self.item("Both", f'{self.user} said "stop"'), self.item("Quote", 'the log shows "stop"'),
                 self.item("Word", f"{self.user} never asked")]
        prev = self.old_format((items, None), "old-session.tmp")
        new = self.chained(prev, ([], None), "new-session.tmp")
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = self.section(new.read_text(encoding="utf-8"), self.FAILED_HEAD)
        with self.subTest("the user's words stay whole in the history file"):
            self.assertEqual(self.hist_rows(), [self.hist_line("did-not-work", t).encode("utf-8") for t in items])
        with self.subTest("no marked title written back"):
            self.assertEqual(lines, ["", f"History: {self.history} · 0 entries", ""])
            self.assertNotIn(self.mark, new.read_text(encoding="utf-8"))
        with self.subTest("corner quote and word"):
            corner = self.item("Corner", f"{self.user} said " + chr(0x300C) + "stop" + chr(0x300D))
            prev = self.old_format(([corner], None), "corner-old-session.tmp")
            new = self.chained(prev, ([], None), "corner-new-session.tmp")
            proc = self.carry(new)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(self.hist_rows()[3], self.hist_line("did-not-work", corner).encode("utf-8"))
            self.assertNotIn(self.mark, new.read_text(encoding="utf-8"))

    def test_carry_merges_items_with_one_key(self):
        a, b = self.item("Alpha", "reason a"), self.item("Beta", "reason b")
        prev = self.old_format(([a, a, b], None), "old-session.tmp")
        prev_bytes = prev.read_bytes()
        new = self.chained(prev, ([], None), "new-session.tmp")
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with self.subTest("no body line"):
            self.assertEqual(self.section(new.read_text(encoding="utf-8"), self.FAILED_HEAD),
                             ["", f"History: {self.history} · 0 entries", ""])
            self.assertIn("merged=1", proc.stdout)
        with self.subTest("one history line"):
            self.assertEqual(self.hist_rows(), [self.hist_line("did-not-work", a).encode("utf-8"),
                                                self.hist_line("did-not-work", b).encode("utf-8")])
        self.assertEqual(prev.read_bytes(), prev_bytes)

    def test_carry_refuses_a_previous_handoff_it_cannot_use(self):
        with self.subTest("outside folder"):
            outside = self.tmp / "outside.md"
            outside.write_bytes(b"# Handoff\n")
            new = self.chained(outside, ([self.item("Out", "outside")], None), "outside-new-session.tmp")
            before = self.snapshot(new, outside)
            self.assert_untouched(self.carry(new), (new, outside), before, "previous handoff is not under")
        with self.subTest("not utf8"):
            binary = self.handoffs / "binary-prev-session.tmp"
            binary.write_bytes(b"\xff\xfe## What Did NOT Work\n")
            new = self.chained(binary, ([self.item("Bin", "binary")], None), "binary-new-session.tmp")
            before = self.snapshot(new, binary)
            self.assert_untouched(self.carry(new), (new, binary), before, "cannot be read as UTF-8")
        with self.subTest("names itself"):
            own = self.handoffs / "self-session.tmp"
            self.handoff(([self.item("Self", "itself")], None), "self-session.tmp", continues=str(own))
            before = self.snapshot(own)
            self.assert_untouched(self.carry(own), (own,), before, "previous handoff is this file")
        with self.subTest("history missing"):
            prev = self.made(([self.item("Gone", "history removed")], None), "gone-prev-session.tmp")
            self.history.unlink()
            new = self.chained(prev, ([self.item("Gone new", "after the removal")], None), "gone-new-session.tmp")
            before = self.snapshot(new, prev)
            self.assert_untouched(self.carry(new), (new, prev), before, "pointer does not match")
        with self.subTest("other history file"):
            prev = self.made(([self.item("Other", "history path")], None), "other-prev-session.tmp")
            text = prev.read_text(encoding="utf-8")
            prev.write_text(text.replace(f"History: {self.history} ", f"History: {self.tmp / 'other-history.md'} ", 1),
                            encoding="utf-8", newline="\n")
            new = self.chained(prev, ([self.item("Other new", "after the edit")], None), "other-new-session.tmp")
            before = self.snapshot(new, prev)
            self.assert_untouched(self.carry(new), (new, prev), before, "names another history file")
        with self.subTest("unknown line"):  # a line of the previous handoff that is no item is stored as it is
            sentence = "A sentence that is no item."
            prev = self.old_format(([self.item("Known", "why"), sentence], None), "unknown-prev-session.tmp")
            prev_bytes = prev.read_bytes()
            new = self.chained(prev, ([self.item("Unknown new", "after")], None), "unknown-new-session.tmp")
            proc = self.carry(new)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn(self.hist_line("did-not-work", sentence).encode("utf-8"), self.hist_rows())
            self.assertEqual(prev.read_bytes(), prev_bytes)

    def test_carry_acts_alone_when_the_continues_line_names_no_file(self):
        cases = (("no line", None), ("none", "none"),
                 ("missing file", str(self.handoffs / "no-such-prev-session.tmp")),
                 ("relative path", "relative/prev-session.tmp"))
        for label, continues in cases:
            with self.subTest(label):
                one = self.item(f"Solo {label}", "no previous handoff")
                new = self.handoff(([one], None), f"{label.replace(' ', '-')}-session.tmp", continues=continues)
                count = len(self.hist_rows()) if self.history.exists() else 0
                proc = self.carry(new)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertNotIn("chain", proc.stdout)
                self.assertEqual(self.section(new.read_text(encoding="utf-8"), self.FAILED_HEAD),
                                 ["", f"History: {self.history} · 1 entries", one + f" · L{count + 1}", ""])

    def test_carry_with_a_secret_in_a_previous_handoff_writes_nothing(self):
        token = self.secret()
        x = self.item("Xray", "reason x")
        with self.subTest("in an item"):
            prev = self.old_format(([self.item("Leaky", "it printed " + token), self.item("Fine", "no secret")], None),
                                   "leak-session.tmp")
            new = self.chained(prev, ([x], None), "leak-new-session.tmp")
            before = self.snapshot(new, prev)
            proc = self.carry(new)
            self.assert_untouched(proc, (new, prev), before, "chain: ")
            self.assertNotIn(token, proc.stdout + proc.stderr)
        with self.subTest("outside the sections"):
            prev = self.old_format(([self.item("Plain", "no secret here")], None), "outside-session.tmp")
            prev.write_text(prev.read_text(encoding="utf-8").replace("- branch: main", "- note: " + token),
                            encoding="utf-8", newline="\n")
            prev_bytes = prev.read_bytes()
            new = self.chained(prev, ([x], None), "outside-new-session.tmp")
            proc = self.carry(new)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn(token.encode("utf-8"), self.history.read_bytes())
            self.assertNotIn(token, new.read_text(encoding="utf-8"))
            self.assertEqual(prev.read_bytes(), prev_bytes)
        with self.subTest("unpointed item in a new format file"):
            prev = self.made(([self.item("Ok", "stored")], None), "hand-session.tmp")
            kept = self.section(prev.read_text(encoding="utf-8"), self.FAILED_HEAD)[2]
            prev.write_text(prev.read_text(encoding="utf-8").replace(
                kept + "\n", kept + "\n" + self.item("Hand", "wrote " + token) + "\n", 1), encoding="utf-8", newline="\n")
            new = self.chained(prev, ([self.item("Xray two", "reason x two")], None), "hand-new-session.tmp")
            before = self.snapshot(new, prev)
            proc = self.carry(new)
            self.assert_untouched(proc, (new, prev), before, "chain: ")
            self.assertNotIn(token, proc.stdout + proc.stderr)

    def test_carry_with_a_previous_handoff_twice_gives_the_same_bytes(self):
        for label in ("old format previous", "new format previous"):
            with self.subTest(label):
                tag = label.split()[0]
                a, d = self.item(f"Alpha {tag}", "reason a"), self.item(f"Delta {tag}", "reason d")
                folded = [self.item(f"Folded {tag}", "first part"), "  second part"]
                bare = f"- plain {tag} item without a bold title"
                x, y = self.item(f"Xray {tag}", "reason x"), self.item(f"Yank {tag}", "reason y")
                sections = ([a] + folded + [bare], [d])
                prev = (self.old_format if tag == "old" else self.made)(sections, f"{tag}-prev-session.tmp")
                new = self.chained(prev, ([x], [y]), f"{tag}-new-session.tmp")
                prev_bytes = prev.read_bytes()
                first = self.carry(new)
                self.assertEqual(first.returncode, 0, first.stderr)
                num = self.number
                for text in (a, folded[0] + " second part", bare):  # stored once, not written back
                    self.assertEqual(self.hist_rows().count(self.hist_line("did-not-work", text).encode("utf-8")), 1)
                self.assertEqual(self.section(new.read_text(encoding="utf-8"), self.FAILED_HEAD),
                                 ["", f"History: {self.history} · 1 entries",
                                  x + f" · L{num('did-not-work', x)}", ""])
                handoff_bytes, history_bytes = new.read_bytes(), self.history.read_bytes()
                second = self.carry(new)
                self.assertEqual(second.returncode, 0, second.stderr)
                self.assertEqual(second.stdout.count("stored=0"), 2, second.stdout)
                self.assertEqual(new.read_bytes(), handoff_bytes)
                self.assertEqual(self.history.read_bytes(), history_bytes)
                self.assertEqual(prev.read_bytes(), prev_bytes)

    def test_carry_prints_the_chain_counts(self):
        a, b, d = self.item("Alpha", "reason a"), "- no title head here", self.item("Delta", "reason d")
        prev = self.old_format(([a, a, b], [d]), "old-session.tmp")
        prev_bytes = prev.read_bytes()
        x, y = self.item("Xray", "reason x"), self.item("Yank", "reason y")
        new = self.chained(prev, ([x], [y]), "new-session.tmp")
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "carry: " + self.counts("did-not-work", 1, 0, 3, 0) + " · "
                         + self.counts("discarded", 1, 0, 2, 0)
                         + f" · chain taken=3 merged=1 · {self.history}\n")
        self.assertEqual(prev.read_bytes(), prev_bytes)

    def test_carry_takes_a_pointer_shape_only_in_a_section_with_a_history_line(self):
        shaped = self.item("Shaped", "it ends like a pointer") + " · L7"
        path = self.handoff(([shaped], None), "shaped-session.tmp")
        proc = self.carry(path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(self.counts("did-not-work", 1, 0, 1, 0), proc.stdout)
        self.assertEqual(self.hist_rows()[0].split(" · ".encode("utf-8"), 3)[3], shaped.encode("utf-8"))
        self.assertEqual(self.section(path.read_text(encoding="utf-8"), self.FAILED_HEAD)[2], shaped + " · L1")

    def test_carry_refuses_a_pointer_its_history_line_does_not_match(self):
        base, other = self.item("Base", "the text a pointer names"), self.item("Other", "some other text")
        edited = f"{self.today} · {self.key('did-not-work', base)} · did-not-work · {base} edited\n"
        cases = (("line missing", self.hist_line("did-not-work", base) + "\n", 99),
                 ("other text", self.hist_line("did-not-work", other) + "\n", 1),
                 ("other kind", self.hist_line("discarded", base) + "\n", 1),
                 ("broken line", edited, 1))
        for label, row, number in cases:
            with self.subTest(label):
                self.put_history(row.encode("utf-8"))
                path = self.handoff(([f"History: {self.history} · 1 entries", base + f" · L{number}"], None),
                                    f"{label.replace(' ', '-')}-session.tmp")
                before = self.snapshot(path)
                self.assert_untouched(self.carry(path), (path,), before, "pointer does not match")
        with self.subTest("in the previous handoff"):
            self.history.unlink()
            prev = self.made(([base], None), "pointer-prev-session.tmp")
            prev.write_text(prev.read_text(encoding="utf-8").replace(" · L1", " · L99", 1),
                            encoding="utf-8", newline="\n")
            new = self.chained(prev, ([other], None), "pointer-new-session.tmp")
            before = self.snapshot(new, prev)
            self.assert_untouched(self.carry(new), (new, prev), before, "pointer does not match")

    def test_carry_replaces_through_a_link_and_names_its_temporary_file(self):
        mod = self.load_state()
        sub = self.handoffs / "sub"
        sub.mkdir()
        real = sub / "real-session.tmp"
        source = self.handoff(([self.item("Linked", "through a link")], None), "source-session.tmp")
        real.write_bytes(source.read_bytes())
        source.unlink()
        link = self.handoffs / "link-session.tmp"
        link.symlink_to(real)
        before = real.read_bytes()
        calls = []
        real_replace = os.replace

        def watching(src, dst):
            calls.append((Path(src), Path(dst)))
            real_replace(src, dst)

        with mock.patch.object(mod.os, "replace", watching):
            code, out, err = self.carry_here(mod, link)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(calls), 1)
        with self.subTest("link stays a link"):
            self.assertTrue(link.is_symlink())
            self.assertEqual(Path(os.readlink(link)), real)
            self.assertNotEqual(real.read_bytes(), before)
        with self.subTest("temporary name"):
            self.assertFalse(calls[0][0].name.endswith("-session.tmp"))
        with self.subTest("temporary folder"):
            self.assertEqual(calls[0][0].parent, real.resolve().parent)
        with self.subTest("replaces the target"):
            self.assertEqual(calls[0][1], real.resolve())
            self.assertEqual(sorted(p.name for p in sub.iterdir()), ["real-session.tmp"])

    def test_carry_resumes_after_the_handoff_replace_failed(self):
        mod = self.load_state()
        one = self.item("Resumed", "the replace failed once")
        path = self.handoff(([one], None))
        before = path.read_bytes()

        def failing(src, dst):
            raise OSError("replace refused")

        with mock.patch.object(mod.os, "replace", failing):
            code, out, err = self.carry_here(mod, path)
        self.assertEqual(code, 2, out + err)
        self.assertIn("handoff file not written", err)
        with self.subTest("handoff unchanged"):
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(self.hist_rows(), [self.hist_line("did-not-work", one).encode("utf-8")])
        with self.subTest("no temporary left"):
            self.assertEqual(sorted(p.name for p in self.handoffs.iterdir() if p.is_file()), [path.name])
        with self.subTest("rerun resumes"):
            proc = self.carry(path)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn(self.counts("did-not-work", 1, 0, 0, 0), proc.stdout)
            self.assertEqual(self.section(path.read_text(encoding="utf-8"), self.FAILED_HEAD)[2], one + " · L1")

    def test_carry_fills_a_section_without_items_and_needs_the_section(self):
        a, b = self.item("Alpha", "reason a"), self.item("Beta", "reason b")
        prev = self.made(([a, b], None), "prev-session.tmp")
        prev_bytes = prev.read_bytes()
        with self.subTest("empty section gets the History line only"):
            new = self.chained(prev, ([], None), "fill-session.tmp")
            proc = self.carry(new)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(self.section(new.read_text(encoding="utf-8"), self.FAILED_HEAD),
                             ["", f"History: {self.history} · 0 entries", ""])
        with self.subTest("no section"):
            new = self.chained(prev, (None, None), "nosection-session.tmp")
            before = self.snapshot(new, prev)
            self.assert_untouched(self.carry(new), (new, prev), before, "chain: section missing")
        with self.subTest("prose in the section"):
            prose = "No failed approaches yet."
            new = self.chained(prev, ([prose], None), "prose-session.tmp")
            number = new.read_bytes().decode("utf-8").split("\n").index(prose) + 1
            before = self.snapshot(new, prev)
            self.assert_untouched(self.carry(new), (new, prev), before, f"line {number}", "What Did NOT Work")
        self.assertEqual(prev.read_bytes(), prev_bytes)

    def test_carry_stores_an_unpointed_item_of_a_new_format_previous_handoff(self):
        a, b, z = self.item("Alpha", "reason a"), self.item("Beta", "reason b"), self.item("Zulu", "added by hand")
        prev = self.made(([a, b], None), "prev-session.tmp")
        text = prev.read_text(encoding="utf-8")
        last = self.section(text, self.FAILED_HEAD)[3]
        prev.write_text(text.replace(last + "\n", last + "\n" + z + "\n", 1), encoding="utf-8", newline="\n")
        prev_bytes = prev.read_bytes()
        x = self.item("Xray", "reason x")
        new = self.chained(prev, ([x], None), "new-session.tmp")
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with self.subTest("stored, not written back"):
            self.assertEqual(self.section(new.read_text(encoding="utf-8"), self.FAILED_HEAD),
                             ["", f"History: {self.history} · 1 entries", x + " · L4", ""])
            self.assertIn(self.counts("did-not-work", 1, 0, 2, 0), proc.stdout)
        with self.subTest("history lines"):
            self.assertEqual(self.hist_rows(), [self.hist_line("did-not-work", t).encode("utf-8") for t in (a, b, z, x)])
        self.assertEqual(prev.read_bytes(), prev_bytes)

    def test_carry_refuses_a_section_head_that_comes_twice(self):
        again = ["", self.FAILED_HEAD, "", self.item("Second", "in a second section"), "", "---", ""]

        def with_second_head(path, head=None):
            text = path.read_text(encoding="utf-8")
            extra = again if head is None else ["", head, "", self.item("Second", "in a second section"), "", "---", ""]
            path.write_text(text + "\n".join(extra), encoding="utf-8", newline="\n")
            return [i for i, ln in enumerate(path.read_text(encoding="utf-8").split("\n")) if ln == (head or self.FAILED_HEAD)][1] + 1

        with self.subTest("previous head twice"):
            prev = self.old_format(([self.item("First", "in the first section")], None), "twice-prev-session.tmp")
            number = with_second_head(prev)
            new = self.chained(prev, ([self.item("Xray", "reason x")], None), "twice-prev-new-session.tmp")
            before = self.snapshot(new, prev)
            self.assert_untouched(self.carry(new), (new, prev), before, f"chain: line {number}")
        with self.subTest("this file head twice"):
            prev = self.made(([self.item("Third", "stored before")], None), "twice-made-session.tmp")
            new = self.chained(prev, ([self.item("Xray two", "reason x two")], [self.item("Yank", "reason y")]),
                               "twice-new-session.tmp")
            number = with_second_head(new, self.DISCARDED_HEAD)
            before = self.snapshot(new, prev)
            self.assert_untouched(self.carry(new), (new, prev), before, f"chain: line {number}")
        with self.subTest("no previous handoff"):
            alone = self.handoff(([self.item("Solo", "no previous")], None), "twice-alone-session.tmp")
            number = with_second_head(alone)
            before = self.snapshot(alone)
            self.assert_untouched(self.carry(alone), (alone,), before, f"chain: line {number}")


class CarryMoveTests(CarryChainTests):
    """`--carry` with a previous handoff stores the items of its two sections and the Constraints and Changes entries
    of its Goal (carried) in the history file once, and writes only this file's items back into the body. Expected
    history lines are computed here with hashlib (the helpers of CarryChainTests)."""
    SEP = " " + chr(0xB7) + " "  # the field separator of a history line and of the last stdout line
    C1, C2 = "edit src/sync.py only", "keep the queue schema unchanged"
    H1 = 'first change "cover the queue too" : sync job only to sync job and queue'
    H2 = 'second change "drop the queue again" : sync job and queue to sync job only'

    def with_goal(self, path, constraints, changes):
        """`path` with a Goal (carried) section before Session State: Constraints joined by `; `, Changes by ` | `."""
        goal = ["## Goal (carried)", "", "- **Origin:** /home/u/first-session.tmp", "- **Goal:** keep the sync job alive",
                "- **Done-when:** no event is lost", "- **Constraints:** " + ("; ".join(constraints) or "none"),
                "- **Changes:** " + (" | ".join(changes) or "none"), "", "---", "", ""]
        text = path.read_text(encoding="utf-8").replace("## Session State\n", "\n".join(goal) + "## Session State\n", 1)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def last_line(self, proc):
        return proc.stdout.rstrip("\n").split("\n")[-1]

    def test_carry_stores_the_previous_items_and_does_not_write_them_back(self):
        a, b, d = self.item("Alpha", "reason a"), self.item("Beta", "reason b"), self.item("Delta", "reason d")
        prev = self.old_format(([a, b], [d]), "move-prev-session.tmp")
        x, y = self.item("Xray", "reason x"), self.item("Yank", "reason y")
        new = self.chained(prev, ([x], [y]), "move-new-session.tmp")
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rows = self.hist_rows()
        with self.subTest("previous items in the history file"):
            for kind, text in (("did-not-work", a), ("did-not-work", b), ("discarded", d)):
                self.assertEqual(rows.count(self.hist_line(kind, text).encode("utf-8")), 1)
        after = new.read_text(encoding="utf-8")
        with self.subTest("body holds the History line and this file's items"):
            self.assertEqual(self.section(after, self.FAILED_HEAD),
                             ["", f"History: {self.history}{self.SEP}1 entries",
                              f"{x}{self.SEP}L{self.number('did-not-work', x)}", ""])
            self.assertEqual(self.section(after, self.DISCARDED_HEAD),
                             ["", f"History: {self.history}{self.SEP}1 entries",
                              f"{y}{self.SEP}L{self.number('discarded', y)}", ""])
        with self.subTest("no title line of a previous item"):
            for title in ("Alpha", "Beta", "Delta"):
                self.assertNotIn(f"**{title}**", after)
        with self.subTest("lines that are not items go to the history file one by one"):
            numbered = ["1. tried a fixed sleep and the queue overflowed", "2. tried unbounded retry and it never gave up"]
            paragraph = ["We tried a fixed sleep and the queue overflowed,", "  then unbounded retry, which never gave up."]
            loose = self.old_format((numbered + ["", "None."], paragraph), "loose-prev-session.tmp")
            later = self.chained(loose, ([self.item("Zulu", "reason z")], None), "loose-new-session.tmp")
            proc = self.carry(later)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            rows = self.hist_rows()
            for kind, line in [("did-not-work", t) for t in numbered] + [("discarded", t) for t in paragraph]:
                self.assertEqual(rows.count(self.hist_line(kind, line).encode("utf-8")), 1, line)
            self.assertFalse([row for row in rows if row.endswith(self.SEP.encode("utf-8") + b"None.")])
            again = self.carry(later)
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertEqual(self.hist_rows(), rows)

    def test_carry_stores_the_previous_constraints_and_changes_once(self):
        prev = self.with_goal(self.old_format(([self.item("Alpha", "reason a")], None), "once-prev-session.tmp"),
                              [self.C1, self.C2], [self.H1, self.H2])
        new = self.chained(prev, ([self.item("Xray", "reason x")], None), "once-new-session.tmp")
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with self.subTest("one line per entry"):
            rows = self.hist_rows()
            for kind, text in (("constraint", self.C1), ("constraint", self.C2), ("change", self.H1), ("change", self.H2)):
                self.assertEqual(rows.count(self.hist_line(kind, text).encode("utf-8")), 1, (kind, text))
        history, handoff = self.history.read_bytes(), new.read_bytes()
        with self.subTest("the same command again"):
            again = self.carry(new)
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertEqual(self.history.read_bytes(), history)
            self.assertEqual(new.read_bytes(), handoff)
        with self.subTest("another file continuing the same previous one"):
            other = self.chained(prev, ([], None), "once-other-session.tmp")
            proc = self.carry(other)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(self.history.read_bytes(), history)

    def test_carry_prints_the_history_range_of_the_stored_entries(self):
        a, x = self.item("Alpha", "reason a"), self.item("Xray", "reason x")
        prev = self.with_goal(self.old_format(([a], None), "range-prev-session.tmp"), [self.C1, self.C2], [self.H1])
        new = self.chained(prev, ([x], None), "range-new-session.tmp")
        proc = self.carry(new)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        kept = [self.number("constraint", t) for t in (self.C1, self.C2)]
        changed = self.number("change", self.H1)
        with self.subTest("both kinds"):
            self.assertTrue(self.last_line(proc).endswith(
                f"{self.SEP}chain taken=1 merged=0{self.SEP}constraint L{min(kept)}-L{max(kept)}"
                f"{self.SEP}change L{changed}-L{changed}{self.SEP}{self.history}"), proc.stdout)
        with self.subTest("a kind without entries is not printed"):
            only = self.with_goal(self.old_format(([a], None), "range-only-prev-session.tmp"), [self.C1], [])
            proc = self.carry(self.chained(only, ([], None), "range-only-new-session.tmp"))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            number = self.number("constraint", self.C1)
            self.assertTrue(self.last_line(proc).endswith(
                f"{self.SEP}constraint L{number}-L{number}{self.SEP}{self.history}"), proc.stdout)
            self.assertNotIn("change L", proc.stdout)
        with self.subTest("no Goal (carried) in the previous file"):
            plain = self.old_format(([a], None), "range-plain-prev-session.tmp")
            proc = self.carry(self.chained(plain, ([], None), "range-plain-new-session.tmp"))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("constraint L", proc.stdout)
            self.assertNotIn("change L", proc.stdout)

    def test_carry_with_a_secret_in_the_previous_constraints_writes_nothing(self):
        token = self.secret()
        cases = {"in Constraints": ([self.C1, "never paste " + token], []),
                 "in Changes": ([self.C1], [f'a change "keep {token} out" : a to b'])}
        for label, (constraints, changes) in cases.items():
            with self.subTest(label):
                name = label.replace(" ", "-").lower()
                prev = self.with_goal(self.old_format(([self.item("Plain", "no secret")], None),
                                                      f"{name}-prev-session.tmp"), constraints, changes)
                new = self.chained(prev, ([self.item("Xray", "reason x")], None), f"{name}-new-session.tmp")
                before = self.snapshot(new, prev)
                proc = self.carry(new)
                self.assert_untouched(proc, (new, prev), before, "chain: ", "nothing written")
                self.assertNotIn(token, proc.stdout + proc.stderr)


class HeadAndSinceTests(StateTestCase):
    SINCE = "since handoff:"

    def commit_file(self, name):
        self.write(name, f"{name}\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"add {name}")

    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.base_sha = self.git("rev-parse", "HEAD")

    def resume(self, head):
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text(head=head))
        return self.run_state("--resume")

    def test_C4_head_line_in_both_modes_is_the_short_sha(self):
        short = self.git("rev-parse", "--short", "HEAD")
        for args in ((), ("--resume",)):
            with self.subTest(args=args):
                self.assertEqual(self.lines_with(self.run_state(*args).stdout, "head:"), [f"head: {short}"])

    def test_C4_head_is_none_without_commits_and_outside_git(self):
        bare = self.tmp / "bare"
        bare.mkdir()
        self.git("init", "-q", "-b", "main", repo=bare)
        plain = self.tmp / "plain"
        plain.mkdir()
        for where in (bare, plain):
            for args in ((), ("--resume",)):
                with self.subTest(where=where.name, args=args):
                    self.assertEqual(self.lines_with(self.run_state(*args, cwd=where).stdout, "head:"), ["head: none"])

    def test_C4_since_line_counts_commits_and_files(self):
        self.commit_file("b.txt")
        self.commit_file("c.txt")
        self.write("c.txt", "uncommitted edit\n")  # not counted: only commits since the handoff
        proc = self.resume(self.base_sha[:7])
        self.assertEqual(self.lines_with(proc.stdout, self.SINCE), ["since handoff: 2 commits · 2 files changed"], proc.stdout)
        self.assertEqual(self.lines_with(self.combined(proc), "WARNING: 2 commits since"), [])

    def test_C4_since_line_with_no_new_commit(self):
        proc = self.resume(self.base_sha[:7])
        self.assertEqual(self.lines_with(proc.stdout, self.SINCE), ["since handoff: 0 commits · 0 files changed"], proc.stdout)

    def test_C4_nine_commits_do_not_warn_ten_do(self):
        for i in range(9):
            self.commit_file(f"f{i}.txt")
        nine = self.resume(self.base_sha)
        self.assertEqual(self.lines_with(nine.stdout, self.SINCE), ["since handoff: 9 commits · 9 files changed"], nine.stdout)
        self.assertEqual(self.lines_with(self.combined(nine), "WARNING: 9 commits since"), [])
        self.commit_file("f9.txt")
        ten = self.resume(self.base_sha)
        self.assertEqual(self.lines_with(ten.stdout, self.SINCE), ["since handoff: 10 commits · 10 files changed"], ten.stdout)
        self.assertEqual(self.lines_with(self.combined(ten), "WARNING: 10 commits since the handoff"),
                         ["WARNING: 10 commits since the handoff"], ten.stdout)
        self.assertEqual(ten.returncode, 0, self.combined(ten))

    def test_C4_unknown_commit_is_reported(self):
        proc = self.resume("deadbeefdeadbeef")
        self.assertEqual(self.lines_with(proc.stdout, self.SINCE), ["since handoff: unknown (commit not found)"], proc.stdout)

    def test_C4_unsafe_head_value_is_unknown_not_a_git_option(self):
        proc = self.resume("--output=pwned.txt")
        self.assertEqual(self.lines_with(proc.stdout, self.SINCE), ["since handoff: unknown (commit not found)"], proc.stdout)
        self.assertFalse((self.repo / "pwned.txt").exists())
        self.assertFalse((self.tmp / "pwned.txt").exists())

    def test_C4_head_none_or_missing_prints_no_since_line(self):
        self.assertEqual(self.lines_with(self.resume("none").stdout, self.SINCE), [])
        text = self.valid_handoff_text().replace("- **HEAD:** none\n", "")
        self.assertNotIn("**HEAD:**", text)
        self.write_handoff("2026-11-01-work-session.tmp", text)
        self.assertEqual(self.lines_with(self.run_state("--resume").stdout, self.SINCE), [])

    def test_C4_head_with_trailing_note_uses_its_first_word(self):
        self.commit_file("b.txt")
        proc = self.resume(f"{self.base_sha[:7]} (before the refactor)")
        self.assertEqual(self.lines_with(proc.stdout, self.SINCE), ["since handoff: 1 commits · 1 files changed"], proc.stdout)

    def test_C4_since_is_not_printed_in_default_mode_or_outside_git(self):
        self.assertEqual(self.lines_with(self.run_state().stdout, self.SINCE), [])
        plain = self.tmp / "plain"
        plain.mkdir()
        self.write_handoff("2026-11-01-plain-session.tmp", self.valid_handoff_text(toplevel=plain.as_posix(), head="abcdef1"))
        self.assertEqual(self.lines_with(self.run_state("--resume", cwd=plain).stdout, self.SINCE), [])

    def test_C4_resume_block_without_a_handoff_stays_within_16_lines(self):
        for i in range(30):
            self.write(f"untracked_{i}.txt", "u\n")
        out = self.run_state("--resume").stdout
        # leanon: the `lean-mode:` line now always appears (lean mode on by default), one line over the earlier 15
        self.assertLessEqual(len(out.splitlines()), 16, out)


# --- 16.1: subagent state judged from the newest transcript copy ------------------------------------
class LiveSubagentTests(StateTestCase):
    PREFIX = "live subagent:"

    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.now = time.time()

    @staticmethod
    def item(name, item_id, result="/home/u/out/review.md", expected_by=None):
        lines = [f"  - name: {name} ({item_id})" if item_id is not None else f"  - name: {name}",
                 "    does: reviews the diff", "    decision: Use the sample approach", f"    result: {result}",
                 "    done-when: the transcript ends with end_turn", "    after-return: fold the findings in"]
        if expected_by:
            lines.append(f"    expected-by: {expected_by}")
        return "\n".join(lines)

    def resume_with(self, *items):
        text = self.valid_handoff_text().replace("- **Live subagents:** none",
                                                 "- **Live subagents:**\n" + "\n".join(items))
        self.write_handoff("2026-11-01-work-session.tmp", text)
        return self.run_state("--resume")

    def transcript(self, item_id, stops, age_min, project="p1", session="s1", flat=False, path=None, pad=0):
        """A transcript copy whose assistant records end with `stops`, last modified `age_min` minutes ago."""
        if path is None:
            folder = self.home / ".claude" / "projects" / project
            path = (folder if flat else folder / session) / "subagents" / f"agent-{item_id}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        recs = [{"type": "user", "message": {"role": "user", "content": "BODY-TEXT-MARKER " + "y" * pad}}]
        for stop in stops:
            recs.append({"type": "assistant", "message": {"role": "assistant", "stop_reason": stop,
                                                          "content": [{"type": "text", "text": "BODY-TEXT-MARKER"}]}})
        path.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8", newline="\n")
        mtime = self.now - age_min * 60 - 5
        os.utime(path, (mtime, mtime))
        return path

    def states(self, proc):
        return self.lines_with(proc.stdout, self.PREFIX)

    def test_HA_newest_copy_returned_wins_over_an_old_stuck_copy(self):
        self.transcript("a13b28", ["tool_use"], age_min=120, session="s1")
        self.transcript("a13b28", ["tool_use", "end_turn"], age_min=5, session="s2")
        proc = self.resume_with(self.item("review-high", "a13b28"))
        self.assertEqual(self.states(proc), ["live subagent: review-high (a13b28) -> returned (end_turn)"], proc.stdout)

    def test_HA_newest_copy_still_working_is_running_active(self):
        self.transcript("a13b28", ["end_turn"], age_min=120, session="s1")
        self.transcript("a13b28", ["end_turn", "tool_use"], age_min=2, session="s2")
        proc = self.resume_with(self.item("review-high", "a13b28"))
        self.assertEqual(self.states(proc), ["live subagent: review-high (a13b28) -> running? (active 2m ago)"], proc.stdout)

    def test_L6_other_final_stop_reasons_are_returned(self):
        for stop in ("stop_sequence", "max_tokens", "refusal"):
            with self.subTest(stop=stop):
                self.transcript("b1", ["tool_use", stop], age_min=200)
                proc = self.resume_with(self.item("worker", "b1"))
                self.assertEqual(self.states(proc), [f"live subagent: worker (b1) -> returned ({stop})"], proc.stdout)

    def test_HA_idle_stale_and_missing(self):
        for age, stops, expected in ((30, ["tool_use"], "running? (idle 30m)"),
                                     (90, ["tool_use"], "lost (stale 90m)"),
                                     (30, [], "running? (idle 30m)")):
            with self.subTest(age=age, stops=stops):
                self.transcript("c2", stops, age_min=age)
                proc = self.resume_with(self.item("worker", "c2"))
                self.assertEqual(self.states(proc), [f"live subagent: worker (c2) -> {expected}"], proc.stdout)
        proc = self.resume_with(self.item("ghost", "d3"))
        self.assertEqual(self.states(proc), ["live subagent: ghost (d3) -> lost (no transcript)"], proc.stdout)

    def test_HA_expected_by(self):
        past = (datetime.now(timezone.utc) - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
        future = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(timespec="seconds")
        for age, when, expected in ((30, past, "lost (past expected-by)"),
                                    (30, future, "running? (idle 30m)"),
                                    (3, past, "running? (active 3m ago)"),
                                    (30, "after lunch", "running? (idle 30m)")):
            with self.subTest(age=age, when=when):
                self.transcript("e4", ["tool_use"], age_min=age)
                proc = self.resume_with(self.item("worker", "e4", expected_by=when))
                self.assertEqual(self.states(proc), [f"live subagent: worker (e4) -> {expected}"], proc.stdout)

    def test_HA_unusable_id_is_unknown(self):
        for name, item_id in (("worker", None), ("worker", "has space"), ("worker", "../x"), ("worker", "a*b")):
            with self.subTest(item_id=item_id):
                proc = self.resume_with(self.item(name, item_id))
                shown = f"{name} ({item_id})" if item_id is not None else name
                self.assertEqual(self.states(proc), [f"live subagent: {shown} -> unknown (id not usable)"], proc.stdout)

    def test_HA_result_jsonl_and_flat_layout_are_searched(self):
        elsewhere = self.transcript("f5", ["end_turn"], age_min=50, path=self.tmp / "kept" / "agent-f5.jsonl")
        proc = self.resume_with(self.item("worker", "f5", result=str(elsewhere)))
        self.assertEqual(self.states(proc), ["live subagent: worker (f5) -> returned (end_turn)"], proc.stdout)
        self.transcript("f5", ["tool_use"], age_min=1, flat=True)
        proc = self.resume_with(self.item("worker", "f5", result=str(elsewhere)))
        self.assertEqual(self.states(proc), ["live subagent: worker (f5) -> running? (active 1m ago)"], proc.stdout)

    def test_HA_only_the_file_tail_is_read_and_no_body_is_printed(self):
        self.transcript("g6", ["tool_use", "end_turn"], age_min=200, pad=400 * 1024)
        proc = self.resume_with(self.item("worker", "g6"))
        self.assertEqual(self.states(proc), ["live subagent: worker (g6) -> returned (end_turn)"], proc.stdout)
        self.assertNotIn("BODY-TEXT-MARKER", self.combined(proc))

    def test_HA_more_than_five_items_are_capped(self):
        items = [self.item(f"w{i}", f"id{i}") for i in range(7)]
        lines = self.states(self.resume_with(*items))
        self.assertEqual(len(lines), 5, lines)
        self.assertEqual(lines[0], "live subagent: w0 (id0) -> lost (no transcript)")
        self.assertEqual(lines[-1], "live subagent: … and 3 more")

    def test_HA_lines_sit_before_the_check_and_only_in_resume_mode(self):
        self.transcript("h7", ["end_turn"], age_min=5)
        proc = self.resume_with(self.item("worker", "h7"))
        out = proc.stdout.splitlines()
        live = next(i for i, ln in enumerate(out) if ln.startswith(self.PREFIX))
        check = next(i for i, ln in enumerate(out) if ln.startswith("handoff check:"))
        self.assertLess(live, check, proc.stdout)
        self.assertEqual(self.states(self.run_state()), [])
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        self.assertEqual(self.states(self.run_state("--resume")), [])


# --- 16.6: A5 with warnings present ---------------------------------------------------------------
class A5WithWarningsTests(StateTestCase):
    GIT_LINES = ("branch:", "upstream:", "status:", "status file:", "lockfile changed:", "diffstat:", "head:")

    def setUp(self):
        super().setUp()
        names = [f"changed_name_{i:02d}.txt" for i in range(40)]
        self.init_repo({"a.txt": "a\n"})
        for n in names:
            self.write(n, "x\n")
        self.names = names + ["a.txt"]
        self.write("a.txt", "b\n")
        self.write(".claude/handoff-rules.local.md", "".join(f"## note-{i}\ntext\n" for i in range(4)))
        for i in range(2):
            (self.handoffs / f"2026-11-0{i + 1}-bad{i}-session.tmp").write_bytes(b"\xff\xfe not utf-8\n")
        self.use_scripts_without_budget()
        budget = self.home / ".claude" / "scripts" / "context_budget.py"
        budget.parent.mkdir(parents=True)
        budget.write_text("print('budget 42%')\n", encoding="utf-8")

    def check(self, proc, whole_cap):
        out = proc.stdout.splitlines()
        git_lines = [ln for ln in out if ln.startswith(self.GIT_LINES)]
        self.assertLessEqual(len(git_lines), 15, proc.stdout)
        self.assertTrue(any(ln.startswith("WARNING:") for ln in out), proc.stdout)
        for n in self.names:
            self.assertNotIn(n, proc.stdout)
        if whole_cap:
            self.assertLessEqual(len(out), whole_cap, proc.stdout)

    def test_M4_default_mode_with_warnings(self):
        self.check(self.run_state(), whole_cap=25)

    def test_M4_resume_mode_with_warnings(self):
        self.check(self.run_state("--resume"), whole_cap=None)

    def test_AH27_default_cap_with_env(self):
        put_transcript(self.home, FULL)
        proc = self.run_state(extra_env={"CLAUDE_CODE_SESSION_ID": SID})
        self.assertEqual(len(self.lines_with(proc.stdout, "session id: ")), 1, proc.stdout)
        self.check(proc, whole_cap=27)  # spec 16.6: 25, plus the two session lines


# --- L-12: an unexpected error is exit 4 ------------------------------------------------------------
class InternalErrorTests(StateTestCase):
    def test_L12_unexpected_exception_exits_4_with_traceback_tail(self):
        code = (
            "import importlib.util, sys\n"
            f"spec = importlib.util.spec_from_file_location('hs', {str(SCRIPT)!r})\n"
            "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)\n"
            "def boom(*a, **k): raise RuntimeError('state bug here')\n"
            "mod.state_block = boom\n"
            f"sys.exit(mod.run([{str(self.repo)!r}]))\n"
        )
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                              encoding="utf-8", env=self.env())
        self.assertEqual(proc.returncode, 4, self.combined(proc))
        tail = proc.stderr.strip().splitlines()
        self.assertLessEqual(len(tail), 5, proc.stderr)
        self.assertIn("RuntimeError: state bug here", tail[-1])
        rec = json.loads((self.tmp / "runs.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(rec["exit"], 4)


# --- AH: session lines and the resume gate on messages after the last /handoff ----------------------
TRANSCRIPT = Path(__file__).resolve().parent / "fixtures" / "transcript" / "incident.jsonl"
SID = "00000000-0000-4000-8000-000000000001"  # the fixture's session id
M1 = "Move part C to the second round and ship A and B first."
M2 = "검토자에게는 A와 B 문서만 이슈 목록 없이 먼저 보낸다."
A1 = "A and B now, C later"  # the dialog answer of fixture line 33
M3 = "Also keep part D out of this round."  # typed after the handoff was checked
CUT_BEFORE, FULL = 25, 35  # fixture line counts: before M1·M2 are delivered, everything
GATE_BASE = "1c6bbeb"  # handoff_state.py and check_handoff.py before the after-handoff gate
UNRECORDED = "no (unrecorded messages after handoff)"
NOT_CHECKED = "WARNING: after-handoff messages not checked: "
BEFORE_TRANSCRIPT = Path(__file__).resolve().parent / "fixtures" / "transcript" / "before.jsonl"
BEFORE_OK = Path(__file__).resolve().parent / "fixtures" / "transcript" / "before_ok.md"
SID2 = "00000000-0000-4000-8000-000000000002"  # before.jsonl's session id
RELEASE_BASE = "0970c23"  # the release before the Before Handoff gate
BASE_SNAPSHOTS = ROOT / "tests" / "fixtures" / "base"  # scripts/ files of older commits, copied from the original repository


def put_transcript(home, count, extra=()):
    """The first `count` fixture lines plus `extra` lines as ~/.claude/projects/-tmp-demo/<SID>.jsonl."""
    lines = TRANSCRIPT.read_text(encoding="utf-8").splitlines()[:count] + list(extra)
    folder = home / ".claude" / "projects" / "-tmp-demo"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{SID}.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def m3_line():
    return json.dumps({"type": "user", "timestamp": "2026-11-09T07:00:00.000Z", "cwd": "/tmp/demo", "gitBranch": "main",
                       "sessionId": SID, "origin": {"kind": "human"}, "message": {"role": "user", "content": M3}},
                      ensure_ascii=False)


def image_queued_line(text):
    """A queued message delivered as content blocks: the text, then a pasted image."""
    prompt = [{"type": "text", "text": text},
              {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "iVBORw0KGgo="}}]
    return json.dumps({"type": "attachment", "timestamp": "2026-11-09T06:55:42.000Z", "sessionId": SID,
                       "attachment": {"type": "queued_command", "prompt": prompt, "commandMode": "prompt",
                                      "origin": {"kind": "human"}, "timestamp": "2026-11-09T06:55:42.000Z"}},
                      ensure_ascii=False)


def base_scripts(folder, names=("handoff_state.py", "check_handoff.py", "run_log.py"), commit=GATE_BASE):
    """Write the `commit` copies of `names` from tests/fixtures/base into `folder`."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_bytes((BASE_SNAPSHOTS / commit / name).read_bytes())
    return folder


class SessionLineTests(StateTestCase):
    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.use_scripts_without_budget()
        budget =self.home / ".claude" / "scripts" / "context_budget.py"
        budget.parent.mkdir(parents=True)
        budget.write_text("print('budget 42%')\n", encoding="utf-8")

    def assert_session_lines(self, proc, last_state_line, transcript):
        out = proc.stdout.splitlines()
        i = next(n for n, ln in enumerate(out) if ln.startswith(last_state_line))
        self.assertEqual(out[i + 1:i + 5], [f"session id: {SID}", f"transcript: {transcript}", "lean-mode: on (default)",
                                            "context-budget: budget 42%"], proc.stdout)

    def test_AH20_default_session_lines(self):
        path = put_transcript(self.home, FULL)
        env = {"CLAUDE_CODE_SESSION_ID": SID}
        self.assert_session_lines(self.run_state(extra_env=env), "diffstat:", path)
        plain = self.tmp / "plain"
        plain.mkdir()
        proc = self.run_state(extra_env=env, cwd=plain)
        self.assertIn("toplevel: not a git repository", proc.stdout)
        self.assert_session_lines(proc, "head: none", path)
        path.unlink()
        self.assert_session_lines(self.run_state(extra_env=env), "diffstat:", "none (not found)")
        for value in (None, "not-a-uuid"):
            with self.subTest(env=value):
                proc = self.run_state(extra_env={"CLAUDE_CODE_SESSION_ID": value} if value else None)
                self.assertEqual(self.lines_with(proc.stdout, "session id:") + self.lines_with(proc.stdout, "transcript:"),
                                 [], proc.stdout)
        resume = self.run_state("--resume", extra_env=env)
        self.assertNotIn("session id:", resume.stdout, "the lines are /handoff Step 0 only")

    def test_AH20b_session_rule_is_run_log_rule(self):
        import importlib.util
        mods = {}
        for name, path in (("hs", SCRIPT), ("rl", ROOT / "scripts" / "run_log.py")):
            spec = importlib.util.spec_from_file_location(f"{name}_session_rule", path)
            mods[name] = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mods[name])
        self.assertEqual(mods["hs"].SESSION_ID.pattern, mods["rl"].SESSION_ID.pattern)


class ResumeGateTests(StateTestCase):
    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.log = self.tmp / "runs.jsonl"

    def text(self, *quotes, session=SID, toplevel=None):
        text = self.valid_handoff_text(toplevel=toplevel).replace(
            "**Continues:** none", f"**Continues:** none\n**Session:** {session}", 1)
        if quotes:
            text += "\n## After Handoff\n\n" + "".join(f"- 「{q}」 → decision: unchanged\n" for q in quotes)
        return text

    def resume(self, *args, **kw):
        proc = self.run_state("--resume", *args, **kw)
        self.assertEqual(proc.returncode, 0, self.combined(proc))
        self.assertNotIn("Traceback", proc.stderr)
        return proc

    def continue_line(self, proc):
        (line,) = self.lines_with(proc.stdout, "continue:")
        return line

    def gate_lines(self, proc):
        """The after-handoff WARNING line, the indented lines right after it, and their place after `handoff:`."""
        out = proc.stdout.splitlines()
        i = next((n for n, ln in enumerate(out) if "after the last /handoff" in ln or ln.startswith(NOT_CHECKED)), None)
        self.assertIsNotNone(i, f"no after-handoff WARNING line:\n{proc.stdout}")
        j = i + 1
        while j < len(out) and out[j].startswith(("  「", "  … and ")):
            j += 1
        return out[i:j], out[:i]

    def test_AH21_resume_gate_does_not_stop_a_continue_argument(self):
        put_transcript(self.home, FULL, [m3_line()])
        self.write_handoff("2026-11-01-work-session.tmp", self.text(M1, M2, A1))
        proc = self.resume("--c")
        self.assertEqual(self.continue_line(proc), "continue: yes (--c)")
        block, before = self.gate_lines(proc)
        self.assertEqual(block, ["WARNING: 1 user message(s) after the last /handoff are not in the handoff file",
                                 f"  「{M3}」 (07:00:00Z)"], proc.stdout)
        self.assertTrue(before[-1].startswith("handoff: "), proc.stdout)
        self.assertIn("handoff check: exit 0", proc.stdout)

    def test_AH21b_resume_dialog_answer(self):
        put_transcript(self.home, FULL, [m3_line()])
        self.write_handoff("2026-11-01-work-session.tmp", self.text(M1, M2, M3))
        proc = self.resume("--c")
        self.assertEqual(self.continue_line(proc), "continue: yes (--c)")
        self.assertEqual(self.gate_lines(proc)[0][1:], [f"  「{A1}」 (06:56:30Z)"], proc.stdout)

    def test_AH21c_resume_queued_message_with_image(self):
        said = "Ship the screenshot fix first."
        put_transcript(self.home, CUT_BEFORE, [image_queued_line(said)])
        self.write_handoff("2026-11-01-work-session.tmp", self.text())
        proc = self.resume("--c")
        self.assertEqual(self.continue_line(proc), "continue: yes (--c)")
        self.assertEqual(self.gate_lines(proc)[0][1:], [f"  「{said}」 (06:55:42Z)"], proc.stdout)

    def test_AH22_resume_all_quoted(self):
        # fix pass 3: the fixture writes /tmp/demo/handoff.tmp, so a record of this file's own write is added (the
        # baseline is confirmed and no baseline note is printed)
        hf = self.handoffs / "2026-11-01-work-session.tmp"
        wrote = json.dumps({"type": "assistant", "timestamp": "2026-11-09T07:00:30.000Z", "sessionId": SID, "message": {
            "role": "assistant", "content": [{"type": "tool_use", "id": "toolu_hw", "name": "Write",
                                              "input": {"file_path": str(hf), "content": "x"}}]}})
        put_transcript(self.home, FULL, [m3_line(), wrote])
        self.write_handoff("2026-11-01-work-session.tmp", self.text(M1, M2, A1, M3))
        proc = self.resume("--c")
        self.assertEqual(self.continue_line(proc), "continue: yes (--c)")
        self.assertNotIn("after the last /handoff", proc.stdout)
        self.assertNotIn("after-handoff", proc.stdout)

    def test_AH23b_resume_with_two_transcript_copies_is_not_judged(self):
        path = put_transcript(self.home, FULL, [m3_line()])
        copy = self.home / ".claude" / "projects" / "zz-copy" / path.name
        copy.parent.mkdir(parents=True)
        copy.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        self.write_handoff("2026-11-01-work-session.tmp", self.text(M1, M2, A1))
        proc = self.resume("--c")
        self.assertEqual(self.continue_line(proc), "continue: yes (--c)", "an unjudged gate does not change continue")
        self.assertEqual(self.gate_lines(proc)[0], [NOT_CHECKED + "more than one transcript for the session"],
                         proc.stdout)

    def test_AH23_resume_degrade(self):
        self.write_handoff("2026-11-01-work-session.tmp", self.text(M1, M2, A1))
        proc = self.resume("--c")  # no transcript at all
        self.assertEqual(self.continue_line(proc), "continue: yes (--c)")
        self.assertEqual(self.gate_lines(proc)[0], [NOT_CHECKED + "transcript not found"], proc.stdout)
        put_transcript(self.home, FULL, [m3_line()])
        folder = base_scripts(self.tmp / "mixed", names=("check_handoff.py",))
        for name in ("handoff_state.py", "run_log.py", "rules_layer.py", "devenv_state.py"):
            (folder / name).write_bytes((ROOT / "scripts" / name).read_bytes())
        proc = subprocess.run([sys.executable, str(folder / "handoff_state.py"), str(self.repo), "--resume", "--c"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=self.env(), cwd=str(self.tmp))
        self.assertEqual(proc.returncode, 0, self.combined(proc))
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(self.continue_line(proc), "continue: yes (--c)")
        self.assertEqual(self.gate_lines(proc)[0], [NOT_CHECKED + "checker unavailable"], proc.stdout)
        self.assertNotIn(M3, proc.stdout)

    def test_AH24_precedence_overlaps(self):
        put_transcript(self.home, FULL, [m3_line()])
        other = self.tmp / "other"
        other.mkdir()
        explicit = self.tmp / "2026-11-01-other-session.tmp"
        explicit.write_text(self.text(M1, M2, A1, toplevel=other.as_posix()), encoding="utf-8", newline="\n")
        proc = self.resume(str(explicit), "--c")
        self.assertEqual(self.continue_line(proc), "continue: no (project mismatch)")
        block, before = self.gate_lines(proc)
        self.assertEqual(block[1:], [f"  「{M3}」 (07:00:00Z)"], proc.stdout)
        self.assertTrue(before[-1].startswith("WARNING: handoff project differs: "), proc.stdout)
        self.assertTrue(before[-2].startswith("handoff: "), proc.stdout)

        self.write_handoff("2026-11-01-old-session.tmp", self.text(M1, M2, A1), mtime=1_700_000_000)
        self.write_handoff("2026-11-02-new-session.tmp", self.text(M1, M2, A1).replace(
            "Run the unit tests and read the first failure.", "[next step]"), mtime=1_800_000_000)
        proc = self.resume("--c")
        self.assertEqual(self.continue_line(proc), "continue: no (newer handoff skipped)")
        self.assertEqual(self.gate_lines(proc)[0][1:], [f"  「{M3}」 (07:00:00Z)"], proc.stdout)

        (self.handoffs / "2026-11-02-new-session.tmp").unlink()
        self.assertEqual(self.continue_line(self.resume("--c")), "continue: yes (--c)")
        self.assertEqual(self.continue_line(self.resume()), f"continue: {UNRECORDED}")

    def test_AH25_old_handoff_unchanged(self):
        self.use_scripts_without_budget()
        old = base_scripts(self.tmp / "old")
        put_transcript(self.home, FULL, [m3_line()])
        plain = self.valid_handoff_text()
        cases = {"no Session line": plain, "Session none": self.text(session="none"),
                 "Session not a UUID": self.text(session="abc")}
        for label, text in cases.items():
            for env in ({}, {"CLAUDE_CODE_SESSION_ID": SID}):
                with self.subTest(case=label, env=bool(env)):
                    self.write_handoff("2026-11-01-work-session.tmp", text)
                    runs = [subprocess.run([sys.executable, str(script), str(self.repo), "--resume", "--c"],
                                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                                           env=self.env(HANDOFF_LOG="off", **env), cwd=str(self.tmp))
                            for script in (old / "handoff_state.py", self.script)]
                    # the read plan (leanfix) is new output of every resume; everything else stays as it was
                    new = "".join(ln for ln in runs[1].stdout.splitlines(True) if not ln.startswith(("read plan:", "handoff folder:", "handoff file folder:")))  # hofhome-u1: K3
                    self.assertEqual((runs[1].returncode, new),
                                     (runs[0].returncode, self.with_lean_default(runs[0].stdout, "lockfile changed:")))
        default = [subprocess.run([sys.executable, str(script), str(self.repo)], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", env=self.env(HANDOFF_LOG="off"), cwd=str(self.tmp))
                   for script in (old / "handoff_state.py", self.script)]
        new_default = "".join(ln for ln in default[1].stdout.splitlines(True) if not ln.startswith(("handoff folder:", "handoff file folder:")))  # hofhome-u1: K3
        old_history = self.home / ".claude" / "handoffs" / "history" / f"proj-{hashlib.sha1(self.repo.as_posix().encode('utf-8')).hexdigest()[:8]}.md"  # hofhome-u1: K1
        expected = default[0].stdout.replace(f"history file: {old_history} ", f"history file: {self.repo / '.devenv-handoff' / 'history.md'} ")  # hofhome-u1: K1
        expected = self.with_lean_default(expected, "diffstat:")  # leanon
        self.assertEqual((default[1].returncode, new_default), (default[0].returncode, expected))  # hofhome-u1: K1 K3

    def test_AH25b_session_line_in_body_is_not_the_head(self):
        put_transcript(self.home, FULL, [m3_line()])
        self.write_handoff("2026-11-01-work-session.tmp",
                           self.valid_handoff_text() + f"\n## Notes\n\n**Session:** {SID}\n")
        proc = self.resume("--c")
        self.assertEqual(self.continue_line(proc), "continue: yes (--c)")
        self.assertNotIn("after the last /handoff", proc.stdout)
        self.assertNotIn("after-handoff", proc.stdout)

    def test_AH26_privacy(self):
        put_transcript(self.home, FULL, [m3_line()])
        self.write_handoff("2026-11-01-work-session.tmp", self.text(M1, M2, A1))
        proc = self.resume("--c", extra_env={"CLAUDE_CODE_SESSION_ID": "11111111-1111-4111-8111-111111111111"})
        self.assertIn(M3, proc.stdout)
        log = self.log.read_text(encoding="utf-8")
        self.assertEqual(log.count("part D out"), 0)
        recs = [json.loads(ln) for ln in log.splitlines()]
        (rec,) = [r for r in recs if r["script"] == "handoff_state.py"]
        self.assertEqual(rec["continue"], "yes (--c)")
        self.assertIn("WARNING: 1 user message(s) after the last /handoff are not in the handoff file", rec["warnings"])
        self.assertEqual({len(r) for r in recs}, {26})


class ResumeBeforeTests(StateTestCase):
    """The resume briefing's BEFORE HANDOFF block (new-format-spec section 21). Display only: `continue:` is
    decided by the after gate alone."""

    BEFORE_FIRST = "  「「Plan B」 is the one we keep.」 (07:00:30Z)"
    BEFORE_LAST = "  「record the pilot decision」 (07:05:00Z)"
    MISSING = "WARNING: {n} user message(s) before the last /handoff are not in the handoff file"

    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.log = self.tmp / "runs.jsonl"

    def put(self, count=15, extra=()):
        lines = BEFORE_TRANSCRIPT.read_text(encoding="utf-8").splitlines()[:count] + list(extra)
        folder = self.home / ".claude" / "projects" / "-tmp-demo"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{SID2}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    def handoff(self, section=True, session=SID2):
        text = self.valid_handoff_text().replace("**Continues:** none", f"**Continues:** none\n**Session:** {session}", 1)
        if section:
            text += BEFORE_OK.read_text(encoding="utf-8")
        self.write_handoff("2026-11-01-work-session.tmp", text)

    def resume(self, *args):
        proc = self.run_state("--resume", *args)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        return proc

    def block(self, proc):
        """The `before handoff:` line and the indented lines right after it."""
        out = proc.stdout.splitlines()
        i = next((n for n, ln in enumerate(out) if ln.startswith("before handoff:")), None)
        self.assertIsNotNone(i, f"no before handoff line:\n{proc.stdout}")
        j = i + 1
        while j < len(out) and out[j].startswith("  「"):
            j += 1
        return out[i:j]

    def test_BH30_resume_before_block(self):
        self.put()
        self.handoff()
        proc = self.resume("--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)
        block = self.block(proc)
        self.assertEqual(block[0], "before handoff: 6 user message(s)")
        self.assertEqual(len(block), 7, proc.stdout)
        self.assertEqual((block[1], block[6]), (self.BEFORE_FIRST, self.BEFORE_LAST), proc.stdout)
        for ln in block[1:]:
            self.assertFalse(ln.startswith(("  「'", "  「>", "  「<pasted")), ln)
        self.assertNotIn("before the last /handoff", proc.stdout)
        self.assertNotIn("not checked", proc.stdout)

    def test_BH31_resume_before_missing(self):
        self.put()
        self.handoff(section=False)
        proc = self.resume("--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)
        self.assertEqual(len(self.block(proc)), 7, proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "WARNING: 6 user message(s) before"),
                         [self.MISSING.format(n=6)], proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"])

    def test_BH32_order(self):
        extra = [json.dumps({"type": "user", "timestamp": "2026-11-09T07:09:00.000Z", "cwd": "/tmp/demo", "gitBranch": "main",
                             "sessionId": SID2, "origin": {"kind": "human"},
                             "message": {"role": "user", "content": M3}}, ensure_ascii=False)]
        self.put(extra=extra)
        self.handoff()
        proc = self.resume("--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)
        out = proc.stdout.splitlines()
        where = [next(n for n, ln in enumerate(out) if ln.startswith(prefix)) for prefix in
                 ("handoff: ", "WARNING: 1 user message(s) after the last /handoff", "before handoff:", "handoff age:")]
        self.assertEqual(where, sorted(where), proc.stdout)
        self.assertEqual(out[where[1] + 1], f"  「{M3}」 (07:09:00Z)", proc.stdout)

    def test_BH33_degrade(self):
        self.handoff()
        proc = self.resume("--c")  # no transcript
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"])
        self.assertEqual(self.lines_with(proc.stdout, NOT_CHECKED), [NOT_CHECKED + "transcript not found"], proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "before handoff:"), [], proc.stdout)
        self.assertNotIn("before the last /handoff", proc.stdout)
        self.put()
        folder = base_scripts(self.tmp / "mixed", names=("check_handoff.py",), commit=RELEASE_BASE)
        for name in ("handoff_state.py", "run_log.py", "rules_layer.py", "devenv_state.py"):
            (folder / name).write_bytes((ROOT / "scripts" / name).read_bytes())
        proc = subprocess.run([sys.executable, str(folder / "handoff_state.py"), str(self.repo), "--resume", "--c"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=self.env(), cwd=str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, NOT_CHECKED), [NOT_CHECKED + "checker unavailable"], proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "before handoff:"), [], proc.stdout)

    def test_BH34_old_handoff_unchanged(self):
        old = base_scripts(self.tmp / "old", commit=RELEASE_BASE)
        self.put()
        cases = {"no Session line": self.valid_handoff_text(),
                 "Session none": self.valid_handoff_text().replace("**Continues:** none", "**Continues:** none\n**Session:** none", 1)}
        for label, text in cases.items():
            for env in ({}, {"CLAUDE_CODE_SESSION_ID": SID2}):
                with self.subTest(case=label, env=bool(env)):
                    self.write_handoff("2026-11-01-work-session.tmp", text)
                    runs = [subprocess.run([sys.executable, str(script), str(self.repo), "--resume", "--c"],
                                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                                           env=self.env(HANDOFF_LOG="off", **env), cwd=str(self.tmp))
                            for script in (old / "handoff_state.py", SCRIPT)]
                    # the read plan (leanfix) is new output of every resume; everything else stays as it was
                    new = "".join(ln for ln in runs[1].stdout.splitlines(True) if not ln.startswith(("read plan:", "handoff folder:", "handoff file folder:")))  # hofhome-u1: K3
                    self.assertEqual((runs[1].returncode, new),
                                     (runs[0].returncode, self.with_lean_default(runs[0].stdout, "lockfile changed:")))

    def test_BH35_privacy(self):
        self.put()
        self.handoff(section=False)
        self.resume("--c")
        log = self.log.read_text(encoding="utf-8")
        for sentinel in ("regression pilot", "full suite run", "parser check", "Plan B", "pilot decision"):
            self.assertNotIn(sentinel, log)
        recs = [json.loads(ln) for ln in log.splitlines()]
        (rec,) = [r for r in recs if r["script"] == "handoff_state.py"]
        self.assertIn(self.MISSING.format(n=6), rec["warnings"])
        self.assertEqual(rec["continue"], "yes (--c)")
        self.assertEqual({len(r) for r in recs}, {26})

    def test_BH36_default_handoff_field(self):
        self.use_scripts_without_budget()
        old = base_scripts(self.tmp / "old", commit=RELEASE_BASE)
        path = self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        proc = self.run_state()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        (shown,) = self.lines_with(proc.stdout, "previous handoff: ")
        self.assertEqual(shown, f"previous handoff: {path}")
        recs = [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["handoff"] for r in recs], [str(path)])
        before = subprocess.run([sys.executable, str(old / "handoff_state.py"), str(self.repo)], capture_output=True,
                                text=True, encoding="utf-8", errors="replace", env=self.env(HANDOFF_LOG="off"),
                                cwd=str(self.tmp))
        new_stdout = "".join(ln for ln in proc.stdout.splitlines(True) if not ln.startswith(("handoff folder:", "handoff file folder:")))  # hofhome-u1: K3
        old_history = self.home / ".claude" / "handoffs" / "history" / f"proj-{hashlib.sha1(self.repo.as_posix().encode('utf-8')).hexdigest()[:8]}.md"  # hofhome-u1: K1
        expected = before.stdout.replace(f"history file: {old_history} ", f"history file: {self.repo / '.devenv-handoff' / 'history.md'} ")  # hofhome-u1: K1
        expected = self.with_lean_default(expected, "diffstat:")  # leanon
        self.assertEqual((proc.returncode, new_stdout), (before.returncode, expected))  # hofhome-u1: K1 K3
        path.unlink()
        self.run_state()
        recs = [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertIsNone(recs[-1]["handoff"])
        self.assertIn("previous handoff: none", self.run_state().stdout)


# --- M4: work after the last /handoff makes continue: no (m4-after-handoff-plan.md section 3.6) ----------
WORK_SID = "00000000-0000-4000-8000-000000000004"
WORK_UNRECORDED = "no (unrecorded work after handoff)"
WORK_WARNING = "WARNING: {n} work item(s) after the last /handoff are not in the handoff file"
WORK_NOT_CHECKED = "WARNING: after-handoff work not checked: "


def work_line(rec_type, ts, content, **kw):
    rec = {"type": rec_type, "timestamp": ts, "cwd": "/work/p", "sessionId": WORK_SID,
           "message": {"role": rec_type, "content": content}}
    rec.update(kw)
    return json.dumps(rec, ensure_ascii=False)


def work_agent(n, name, ts):
    """An Agent call and its result: the lane `name` with agent id a000…<n>."""
    tid = f"toolu_a{n}"
    use = work_line("assistant", ts, [{"type": "tool_use", "id": tid, "name": "Agent", "input": {
        "name": name, "subagent_type": "demo-tools:builder", "description": "lane", "prompt": "do it"}}])
    res = work_line("user", ts, [{"type": "tool_result", "tool_use_id": tid, "content": "Launched."}],
                    toolUseResult={"status": "async_launched", "agentId": f"a{n:015d}"})
    return [use, res]


class WorkGateTests(StateTestCase):
    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.log = self.tmp / "runs.jsonl"

    def put(self, extra=(), said_after=None):
        lines = [work_line("user", "2026-11-12T13:38:00.000Z", "do the work", origin={"kind": "human"}),
                 work_line("assistant", "2026-11-12T13:39:00.000Z",
                           [{"type": "tool_use", "id": "toolu_h", "name": "Skill", "input": {"skill": "devenv:handoff"}}])]
        lines += list(extra)
        if said_after:
            lines.append(work_line("user", "2026-11-12T13:50:00.000Z", said_after, origin={"kind": "human"}))
        folder = self.home / ".claude" / "projects" / "-tmp-demo"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{WORK_SID}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    def text(self, work=(), toplevel=None):
        text = self.valid_handoff_text(toplevel=toplevel).replace(
            "**Continues:** none", f"**Continues:** none\n**Session:** {WORK_SID}", 1)
        if work:
            text += "\n## Work After Handoff\n\n" + "".join(f"{line}\n" for line in work)
        return text

    def resume(self, *args, script=None):
        cmd = [sys.executable, str(script or self.script), str(self.repo), "--resume", *args]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=self.env(), cwd=str(self.tmp))
        self.assertEqual(proc.returncode, 0, self.combined(proc))
        self.assertNotIn("Traceback", proc.stderr)
        return proc

    def block(self, proc):
        """The work WARNING line and the indented lines right after it, and the lines before it."""
        out = proc.stdout.splitlines()
        i = next((n for n, ln in enumerate(out) if " work item(s) after the last /handoff" in ln
                  or ln.startswith(WORK_NOT_CHECKED)), None)
        self.assertIsNotNone(i, f"no work WARNING line:\n{proc.stdout}")
        j = i + 1
        while j < len(out) and out[j].startswith("  ") and not out[j].startswith("  「"):
            j += 1
        return out[i:j], out[:i]

    def test_M4_work_with_c_continues_and_prints_the_list(self):
        self.put(work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z"))
        self.write_handoff("2026-11-12-work-session.tmp", self.text())
        proc = self.resume("--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)
        block, before = self.block(proc)
        self.assertEqual(block, [WORK_WARNING.format(n=1), "  agent farewell-sonnet-high (a000000000000001) (13:40:59Z)"], proc.stdout)
        self.assertTrue(before[-1].startswith("handoff: "), proc.stdout)
        self.assertIn("handoff check: exit 0", proc.stdout)

    def test_M4_messages_and_work_with_c_continue_and_print_both(self):
        self.put(work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z"), said_after=M3)
        self.write_handoff("2026-11-12-work-session.tmp", self.text())
        proc = self.resume("--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)
        out = proc.stdout.splitlines()
        msg = out.index("WARNING: 1 user message(s) after the last /handoff are not in the handoff file")
        work = out.index(WORK_WARNING.format(n=1))
        self.assertEqual((out[msg + 1], work), (f"  「{M3}」 (13:50:00Z)", msg + 2), proc.stdout)
        self.assertEqual(out[work + 1], "  agent farewell-sonnet-high (a000000000000001) (13:40:59Z)", proc.stdout)

    def test_M4_mismatch_and_skipped_win(self):
        self.put(work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z"))
        other = self.tmp / "other"
        other.mkdir()
        explicit = self.tmp / "2026-11-12-other-session.tmp"
        explicit.write_text(self.text(toplevel=other.as_posix()), encoding="utf-8", newline="\n")
        proc = self.resume(str(explicit), "--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: no (project mismatch)"], proc.stdout)
        self.assertEqual(self.block(proc)[0], [WORK_WARNING.format(n=1), "  agent farewell-sonnet-high (a000000000000001) (13:40:59Z)"])
        self.write_handoff("2026-11-01-old-session.tmp", self.text(), mtime=1_700_000_000)
        self.write_handoff("2026-11-02-new-session.tmp", self.text().replace(
            "Run the unit tests and read the first failure.", "[next step]"), mtime=1_800_000_000)
        proc = self.resume("--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: no (newer handoff skipped)"], proc.stdout)
        self.assertEqual(self.block(proc)[0][0], WORK_WARNING.format(n=1), proc.stdout)

    # contc: a continue argument means "continue here", so unrecorded messages or work no longer stop the resume
    def test_contc_c_with_unrecorded_work_continues(self):
        for token in ("--c", "--continue"):
            with self.subTest(token=token):
                self.put(work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z"))
                self.write_handoff("2026-11-12-work-session.tmp", self.text())
                proc = self.resume(token)
                self.assertEqual(self.lines_with(proc.stdout, "continue:"), [f"continue: yes ({token})"], proc.stdout)
                block, before = self.block(proc)
                self.assertEqual(block, [WORK_WARNING.format(n=1),
                                         "  agent farewell-sonnet-high (a000000000000001) (13:40:59Z)"], proc.stdout)
                self.assertTrue(before[-1].startswith("handoff: "), proc.stdout)

    def test_contc_c_with_unrecorded_messages_continues(self):
        self.put(said_after=M3)
        self.write_handoff("2026-11-12-work-session.tmp", self.text())
        proc = self.resume("--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)
        out = proc.stdout.splitlines()
        msg = out.index("WARNING: 1 user message(s) after the last /handoff are not in the handoff file")
        self.assertEqual(out[msg + 1], f"  「{M3}」 (13:50:00Z)", proc.stdout)
        self.assertTrue(out[msg - 1].startswith("handoff: "), proc.stdout)

    def test_contc_c_with_both_continues_and_prints_both_lists(self):
        self.put(work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z"), said_after=M3)
        self.write_handoff("2026-11-12-work-session.tmp", self.text())
        proc = self.resume("--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)
        self.assertIn("WARNING: 1 user message(s) after the last /handoff are not in the handoff file", proc.stdout)
        self.assertIn(WORK_WARNING.format(n=1), proc.stdout)

    def test_contc_without_a_continue_argument_still_stops(self):
        self.put(work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z"))
        self.write_handoff("2026-11-12-work-session.tmp", self.text())
        proc = self.resume()
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), [f"continue: {WORK_UNRECORDED}"], proc.stdout)
        self.put(said_after=M3)
        proc = self.resume()
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), [f"continue: {UNRECORDED}"], proc.stdout)

    def test_contc_c_does_not_pass_a_skipped_newer_handoff_or_a_mismatch(self):
        self.put(work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z"), said_after=M3)
        other = self.tmp / "other"
        other.mkdir()
        explicit = self.tmp / "2026-11-12-other-session.tmp"
        explicit.write_text(self.text(toplevel=other.as_posix()), encoding="utf-8", newline="\n")
        proc = self.resume(str(explicit), "--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: no (project mismatch)"], proc.stdout)
        self.write_handoff("2026-11-01-old-session.tmp", self.text(), mtime=1_700_000_000)
        self.write_handoff("2026-11-02-new-session.tmp", self.text().replace(
            "Run the unit tests and read the first failure.", "[next step]"), mtime=1_800_000_000)
        proc = self.resume("--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: no (newer handoff skipped)"], proc.stdout)

    def test_M4_recorded_work_keeps_continue(self):
        self.put(work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z"))
        self.write_handoff("2026-11-12-work-session.tmp",
                           self.text(work=["- agent farewell-sonnet-high → dispatched, returned FAREWELL-DONE"]))
        proc = self.resume("--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)
        self.assertNotIn("work item(s)", proc.stdout)
        self.assertNotIn("work not checked", proc.stdout)

    def test_M4_display_cap(self):
        extra = [ln for n in range(1, 8) for ln in work_agent(n, f"lane{n}-sonnet-high", f"2026-11-12T13:4{n}:00.000Z")]
        self.put(extra)
        self.write_handoff("2026-11-12-work-session.tmp", self.text())
        block, _ = self.block(self.resume("--c"))
        self.assertEqual(block, [WORK_WARNING.format(n=7)] + [f"  agent lane{n}-sonnet-high (a{n:015d}) (13:4{n}:00Z)"
                                                              for n in range(1, 6)] + ["  … and 2 more"])

    def test_M4_old_checker_not_checked(self):
        self.put(work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z"))
        self.write_handoff("2026-11-12-work-session.tmp", self.text())
        folder = base_scripts(self.tmp / "mixed", names=("check_handoff.py",))
        for name in ("handoff_state.py", "run_log.py", "rules_layer.py", "devenv_state.py"):
            (folder / name).write_bytes((ROOT / "scripts" / name).read_bytes())
        proc = self.resume("--c", script=folder / "handoff_state.py")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)
        # fix pass 2: the same reason as the messages WARNING is that one line
        self.assertEqual(self.lines_with(proc.stdout, WORK_NOT_CHECKED), [], proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, NOT_CHECKED), [NOT_CHECKED + "checker unavailable"], proc.stdout)
        (self.home / ".claude" / "projects" / "-tmp-demo" / f"{WORK_SID}.jsonl").unlink()
        proc = self.resume("--c")
        self.assertEqual(self.lines_with(proc.stdout, WORK_NOT_CHECKED), [], proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, NOT_CHECKED), [NOT_CHECKED + "transcript not found"], proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)

    def test_M4_run_log_records_reason(self):
        self.put(work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z"))
        self.write_handoff("2026-11-12-work-session.tmp", self.text())
        self.resume("--c")
        recs = [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]
        (rec,) = [r for r in recs if r["script"] == "handoff_state.py"]
        self.assertEqual(rec["continue"], "yes (--c)")
        self.assertIn(WORK_WARNING.format(n=1), rec["warnings"])
        self.assertNotIn("farewell", json.dumps(recs))
        self.assertEqual({len(r) for r in recs}, {26})


    # --- fix pass 2 (judge M 6+ items, judge L resume lines) ---------------------------------------------------
    def test_M4_after_all_lists_every_item(self):
        extra = [ln for n in range(1, 8) for ln in work_agent(n, f"lane{n}-sonnet-high", f"2026-11-12T13:4{n}:00.000Z")]
        self.put(extra)
        self.write_handoff("2026-11-12-work-session.tmp", self.text())
        proc = self.resume("--after-all")
        block, _ = self.block(proc)
        self.assertEqual(block, [WORK_WARNING.format(n=7)] + [
            f"  agent lane{n}-sonnet-high (a{n:015d}) (13:4{n}:00Z)" for n in range(1, 8)], proc.stdout)
        self.assertNotIn("more", "\n".join(block))
        self.assertNotIn("ignored argument words", proc.stdout)
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), [f"continue: {WORK_UNRECORDED}"], proc.stdout)

    def test_M4_same_not_checked_reason_is_one_line(self):
        self.put(work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z"))
        self.write_handoff("2026-11-12-work-session.tmp", self.text())
        (self.home / ".claude" / "projects" / "-tmp-demo" / f"{WORK_SID}.jsonl").unlink()
        proc = self.resume("--c")
        self.assertEqual([ln for ln in proc.stdout.splitlines() if "not checked:" in ln], [NOT_CHECKED + "transcript not found"],
                         proc.stdout)

    def test_M4_other_work_reason_keeps_its_line(self):
        self.put(work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z"))
        self.write_handoff("2026-11-12-work-session.tmp", self.text())
        folder = self.tmp / "nowork"
        folder.mkdir()
        for name in ("handoff_state.py", "run_log.py", "rules_layer.py", "devenv_state.py"):
            (folder / name).write_bytes((ROOT / "scripts" / name).read_bytes())
        (folder / "check_handoff.py").write_text((ROOT / "scripts" / "check_handoff.py").read_text(encoding="utf-8")
                                                 + "\ndel work_after_handoff\n", encoding="utf-8")
        proc = self.resume("--c", script=folder / "handoff_state.py")
        self.assertEqual([ln for ln in proc.stdout.splitlines() if "not checked:" in ln],
                         [WORK_NOT_CHECKED + "checker unavailable"], proc.stdout)

    def test_M4_work_lines_name_the_lane(self):
        notice = work_line("user", "2026-11-12T13:42:00.000Z", "<task-notification>\n<task-id>a000000000000001</task-id>\n"
                           "<status>completed</status>\n</task-notification>",
                           origin={"kind": "task-notification", "producer": "session-task"})
        self.put(work_agent(1, "farewell-sonnet-high", "2026-11-12T13:40:59.000Z") + [notice])
        self.write_handoff("2026-11-12-work-session.tmp", self.text())
        block, _ = self.block(self.resume("--c"))
        self.assertEqual(block, [WORK_WARNING.format(n=2), "  agent farewell-sonnet-high (a000000000000001) (13:40:59Z)",
                                 "  return farewell-sonnet-high (a000000000000001) (13:42:00Z)"])

    # --- fix pass 3 (judge r2 M4 = r3 L3, judge r2 L4) ---------------------------------------------------------
    def dead_after(self, *records):
        """The handoff file written, then `records`, then a /handoff input that ends before writing it."""
        hf = str(self.home / ".claude" / "handoffs" / "2026-11-12-work-session.tmp")
        write = work_line("assistant", "2026-11-12T13:39:30.000Z", [{"type": "tool_use", "id": "toolu_hw", "name": "Write",
                                                                     "input": {"file_path": hf, "content": "x"}}])
        dead = [work_line("assistant", "2026-11-12T16:00:00.000Z", [{"type": "tool_use", "id": "toolu_h2", "name": "Skill",
                                                                     "input": {"skill": "devenv:handoff"}}]),
                work_line("assistant", "2026-11-12T16:00:05.000Z", [{"type": "tool_use", "id": "toolu_hs", "name": "Bash",
                                                                     "input": {"command": "devenv-py handoff_state.py /work/p"}}])]
        return [write, *records, *dead]

    def test_M4_message_gate_keeps_the_written_baseline(self):
        msg = work_line("user", "2026-11-12T13:45:00.000Z", "stop the merge, use plan B", origin={"kind": "human"})
        self.put(self.dead_after(msg))  # exp2_state M1
        self.write_handoff("2026-11-12-work-session.tmp", self.text())
        proc = self.resume("--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)
        self.assertIn("  「stop the merge, use plan B」 (13:45:00Z)", proc.stdout.splitlines())
        self.assertEqual(self.lines_with(proc.stdout, "before handoff:"), ["before handoff: 1 user message(s)"], proc.stdout)
        self.put(self.dead_after(*work_agent(1, "lane1-sonnet-high", "2026-11-12T13:41:00.000Z"), msg))  # M2
        proc = self.resume("--c")
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)
        out = proc.stdout.splitlines()
        self.assertIn("  「stop the merge, use plan B」 (13:45:00Z)", out)
        self.assertIn("  agent lane1-sonnet-high (a000000000000001) (13:41:00Z)", out)

    def test_M4_after_all_in_any_position(self):
        extra = [ln for n in range(1, 8) for ln in work_agent(n, f"lane{n}-sonnet-high", f"2026-11-12T13:4{n}:00.000Z")]
        self.put(extra)
        self.write_handoff("2026-11-12-work-session.tmp", self.text())
        cmd = [sys.executable, str(self.script), str(self.repo), "--after-all", "--resume", "--c"]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=self.env(), cwd=str(self.tmp))
        self.assertEqual(proc.returncode, 0, self.combined(proc))
        self.assertEqual(self.lines_with(proc.stdout, "continue:"), ["continue: yes (--c)"], proc.stdout)
        self.assertEqual(self.block(proc)[0][-1], "  agent lane7-sonnet-high (a000000000000007) (13:47:00Z)", proc.stdout)
        recs = [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(recs[-1]["mode"], "resume")
        proc = subprocess.run([sys.executable, str(self.script), str(self.repo), "--after-all"], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", env=self.env(), cwd=str(self.tmp))
        self.assertEqual(proc.returncode, 2, self.combined(proc))
        self.assertTrue(proc.stdout.startswith("One command shared by"), proc.stdout[:200])  # the usage text
        self.assertNotIn("toplevel:", proc.stdout)

# --- lean-mode: one line from ~/.claude/state/lean-mode.json ------------------------------------------
class LeanModeTests(StateTestCase):
    PREFIX = "lean-mode:"
    SINCE = "2026-11-10T01:02:03Z"
    SECRET = "/synthetic/private/project-dir"

    def setUp(self):
        super().setUp()
        self.init_repo({"a.txt": "a\n"})
        self.log = self.tmp / "runs.jsonl"
        self.state_dir = self.home / ".claude" / "state"
        self.lean = self.state_dir / "lean-mode.json"

    def put(self, data):
        """Write the state file; `data` is a dict (dumped as JSON), str, or bytes (written as is)."""
        self.state_dir.mkdir(parents=True, exist_ok=True)
        if isinstance(data, dict):
            data = json.dumps(data)
        if isinstance(data, str):
            data = data.encode("utf-8")
        self.lean.write_bytes(data)

    def on(self, **extra):
        """`on: true` for this test's own project unless `project=` says otherwise."""
        self.put({"on": True, "since": self.SINCE, "project": self.repo.as_posix(), **extra})

    def lean_lines(self, proc):
        return self.lines_with(proc.stdout, self.PREFIX)

    def test_on_prints_since_in_default_mode(self):
        self.on()
        proc = self.run_state()
        self.assertEqual(proc.returncode, 0, self.combined(proc))
        self.assertEqual(self.lean_lines(proc), [f"lean-mode: on (since {self.SINCE})"], proc.stdout)

    def test_off_prints_off(self):
        self.put({"on": False})
        proc = self.run_state()
        self.assertEqual(self.lean_lines(proc), ["lean-mode: on (default)"], proc.stdout)
        self.put({"on": False, "since": self.SINCE, "project": self.SECRET})
        self.assertEqual(self.lean_lines(self.run_state()), ["lean-mode: on (default)"])

    def test_line_sits_between_session_lines_and_budget(self):
        self.use_scripts_without_budget()
        budget =self.home / ".claude" / "scripts" / "context_budget.py"
        budget.parent.mkdir(parents=True)
        budget.write_text("print('budget 42%')\n", encoding="utf-8")
        self.on()
        proc = self.run_state(extra_env={"CLAUDE_CODE_SESSION_ID": SID})
        out = proc.stdout.splitlines()
        i = next(n for n, ln in enumerate(out) if ln.startswith("session id:"))
        self.assertEqual([ln.split(":")[0] for ln in out[i:i + 4]],
                         ["session id", "transcript", "lean-mode", "context-budget"], proc.stdout)

    def test_project_is_never_printed_or_recorded(self):
        self.on(project=self.SECRET)
        for args in ((), ("--resume",)):
            proc = self.run_state(*args)
            self.assertEqual(self.lean_lines(proc), ["lean-mode: on (default)"], proc.stdout)
            self.assertNotIn(self.SECRET, self.combined(proc))
        self.assertNotIn(self.SECRET, self.log.read_text(encoding="utf-8"))

    def test_missing_file_prints_nothing_and_changes_nothing(self):
        self.use_scripts_without_budget()
        plain = self.run_state()
        self.assertEqual(plain.returncode, 0, self.combined(plain))
        self.assertEqual(self.lean_lines(plain), ["lean-mode: on (default)"])  # order leanon: on by default
        self.state_dir.mkdir(parents=True)  # the directory alone changes nothing
        self.assertEqual(self.run_state().stdout, plain.stdout)
        self.on()
        with_line = self.run_state()
        rest = [ln for ln in with_line.stdout.splitlines(keepends=True) if not ln.startswith(self.PREFIX)]
        plain_rest = [ln for ln in plain.stdout.splitlines(keepends=True) if not ln.startswith(self.PREFIX)]
        self.assertEqual("".join(rest), "".join(plain_rest), "the lean line is the only difference")

    def test_malformed_file_prints_unknown_and_keeps_exit(self):
        cases = {
            "not json": "{nope",
            "empty": "",
            "list": "[true]",
            "string": '"on"',
            "on missing": '{"since": "%s"}' % self.SINCE,
            "on not bool": '{"on": "yes", "since": "%s"}' % self.SINCE,
            "on is 1": '{"on": 1}',
            "on null": '{"on": null}',
            "not utf-8": b"\xff\xfe{\x00",
            "too deep": "[" * 200000,
        }
        for name, data in cases.items():
            with self.subTest(case=name):
                self.put(data)
                proc = self.run_state()
                self.assertEqual(proc.returncode, 0, self.combined(proc))
                self.assertEqual(self.lean_lines(proc), ["lean-mode: unknown"], proc.stdout)
                self.assertNotIn("Traceback", proc.stderr)

    def test_unreadable_file_prints_unknown(self):
        self.lean.mkdir(parents=True)  # a directory where the file should be
        proc = self.run_state()
        self.assertEqual(proc.returncode, 0, self.combined(proc))
        self.assertEqual(self.lean_lines(proc), ["lean-mode: unknown"], proc.stdout)

    def test_bad_since_prints_on_without_it(self):
        bad = ["", "yesterday", "2026-11-10 01:02:03", "2026-11-10T01:02:03", "2026-11-10T01:02:03+09:00",
               "2026-11-10T01:02:03Z\nlean-mode: off", self.SINCE + "\n", "/etc/passwd", "x" * 500,
               " " + self.SINCE, "2026-13-10T01:02:03Z", 20261110, None, ["a"]]
        for value in bad:
            with self.subTest(since=value):
                self.put({"on": True, "since": value, "project": self.repo.as_posix()})
                proc = self.run_state()
                self.assertEqual(proc.returncode, 0, self.combined(proc))
                self.assertEqual(proc.stdout.splitlines().count("lean-mode: on"), 1, proc.stdout)
                self.assertEqual(self.lean_lines(proc), ["lean-mode: on"], proc.stdout)
        self.put({"on": True, "project": self.repo.as_posix()})
        self.assertEqual(self.lean_lines(self.run_state()), ["lean-mode: on"], "no since key")
        for good in ("2026-11-10T01:02:03Z", "2026-11-10T01:02:03.456Z", "2026-11-10T01:02:03+00:00"):
            with self.subTest(since=good):
                self.put({"on": True, "since": good, "project": self.repo.as_posix()})
                self.assertEqual(self.lean_lines(self.run_state()), [f"lean-mode: on (since {good})"])

    def test_matching_project_is_on_in_both_modes(self):
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        self.on(project=self.repo.as_posix() + "/")  # a trailing slash is the same project
        for args in ((), ("--resume",)):
            proc = self.run_state(*args)
            self.assertEqual(self.lean_lines(proc), [f"lean-mode: on (since {self.SINCE})"], proc.stdout)

    def test_project_with_tilde_matches_after_expanduser(self):
        work = self.home / "work"
        work.mkdir()
        self.git("init", "-q", "-b", "main", repo=work)
        self.put({"on": True, "since": self.SINCE, "project": "~/work"})
        self.assertEqual(self.lean_lines(self.run_state(cwd=work)), [f"lean-mode: on (since {self.SINCE})"])
        self.assertEqual(self.lean_lines(self.run_state()), ["lean-mode: on (default)"])

    def test_linked_worktree_uses_the_main_tree_as_project(self):
        tree = self.tmp / "linked"
        self.git("worktree", "add", "-q", "-b", "side", str(tree))
        self.on()  # the main tree
        self.assertEqual(self.lean_lines(self.run_state(cwd=tree)), [f"lean-mode: on (since {self.SINCE})"])
        self.on(project=tree.as_posix())  # the lean skill writes its cwd: the linked tree it was turned on in
        self.assertEqual(self.lean_lines(self.run_state(cwd=tree)), [f"lean-mode: on (since {self.SINCE})"])
        self.on(project=(tree / "sub").as_posix())
        self.assertEqual(self.lean_lines(self.run_state(cwd=tree)), [f"lean-mode: on (since {self.SINCE})"])
        # known limit (spec 21.9): another linked tree of the same repository is not recognised
        other = self.tmp / "linked-other"
        self.git("worktree", "add", "-q", "-b", "side2", str(other))
        self.assertEqual(self.lean_lines(self.run_state(cwd=other)), ["lean-mode: on (default)"])
        self.on(project=str(self.tmp / "linked-x"))
        self.assertEqual(self.lean_lines(self.run_state(cwd=tree)), ["lean-mode: on (default)"])

    def test_project_inside_the_project_key_matches(self):
        for sub in ("sub", "a/b/c", "sub/"):
            with self.subTest(sub=sub):
                self.on(project=f"{self.repo.as_posix()}/{sub}")  # the cwd the lean skill ran in
                for args in ((), ("--resume",)):
                    proc = self.run_state(*args)
                    self.assertEqual(self.lean_lines(proc), [f"lean-mode: on (since {self.SINCE})"], proc.stdout)
        subdir = self.repo / "sub"
        subdir.mkdir()
        self.assertEqual(self.lean_lines(self.run_state(cwd=subdir)), [f"lean-mode: on (since {self.SINCE})"])

    def test_project_prefix_lookalikes_and_dotdot_do_not_match(self):
        repo = self.repo.as_posix()
        for value in (repo + "-other/sub", repo + "x", repo + "//..", repo + "/../elsewhere", repo + "/sub/../../x"):
            with self.subTest(project=value):
                self.on(project=value)
                self.assertEqual(self.lean_lines(self.run_state()), ["lean-mode: on (default)"])

    def test_non_git_cwd_subfolder_matches(self):
        plain = self.tmp / "plain"
        (plain / "deep").mkdir(parents=True)
        self.put({"on": True, "since": self.SINCE, "project": (plain / "deep").as_posix()})
        self.assertEqual(self.lean_lines(self.run_state(cwd=plain)), [f"lean-mode: on (since {self.SINCE})"])

    def test_other_project_is_off_for_another_project(self):
        repo = self.repo.as_posix()
        others = [self.SECRET, repo + "-other", str(self.repo.parent), "", "  ", 7, None, ["x"], {"a": 1}]
        for value in others:
            with self.subTest(project=value):
                self.on(project=value)
                proc = self.run_state()
                self.assertEqual(proc.returncode, 0, self.combined(proc))
                self.assertEqual(self.lean_lines(proc), ["lean-mode: on (default)"], proc.stdout)
        self.put({"on": True, "since": self.SINCE})
        self.assertEqual(self.lean_lines(self.run_state()), ["lean-mode: on (default)"],
                         "no project key")
        self.put({"on": False, "since": self.SINCE, "project": self.SECRET})
        self.assertEqual(self.lean_lines(self.run_state()), ["lean-mode: on (default)"],
                         "an older file's off is not a record of the user's off")

    def test_resume_mode_prints_the_line_too(self):
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        self.on()
        proc = self.run_state("--resume", "--c")
        self.assertEqual(proc.returncode, 0, self.combined(proc))
        self.assertEqual(self.lean_lines(proc), [f"lean-mode: on (since {self.SINCE})"], proc.stdout)
        out = proc.stdout.splitlines()
        self.assertLess(out.index(f"lean-mode: on (since {self.SINCE})"), next(
            n for n, ln in enumerate(out) if ln.startswith("continue:")))
        self.on(project=self.SECRET)
        self.assertEqual(self.lean_lines(self.run_state("--resume")), ["lean-mode: on (default)"])
        self.put({"on": False})
        self.assertEqual(self.lean_lines(self.run_state("--resume")), ["lean-mode: on (default)"])
        self.put("{nope")
        self.assertEqual(self.lean_lines(self.run_state("--resume")), ["lean-mode: unknown"])

    def test_resume_without_handoff_still_prints_it_and_keeps_exit(self):
        self.on()
        proc = self.run_state("--resume")
        self.assertEqual(proc.returncode, 1, self.combined(proc))
        self.assertEqual(self.lean_lines(proc), [f"lean-mode: on (since {self.SINCE})"], proc.stdout)

    def test_resume_without_file_is_unchanged(self):
        self.write_handoff("2026-11-01-work-session.tmp", self.valid_handoff_text())
        plain = self.run_state("--resume")
        self.on()
        with_line = self.run_state("--resume")
        rest = [ln for ln in with_line.stdout.splitlines(keepends=True) if not ln.startswith(self.PREFIX)]
        plain_rest = [ln for ln in plain.stdout.splitlines(keepends=True) if not ln.startswith(self.PREFIX)]
        self.assertEqual("".join(rest), "".join(plain_rest))  # order leanon: plain has `on (default)`
        self.assertEqual(with_line.returncode, plain.returncode)

    def test_run_log_gains_no_key(self):
        self.run_state()
        self.on()
        self.run_state()
        plain, with_line = [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(set(plain), set(with_line))
        self.assertEqual(len(plain), 26, sorted(plain))
        self.assertIn(f"lean-mode: on (since {self.SINCE})", with_line["stdout"])
        self.assertNotIn("lean-mode: on (since", "".join(plain["stdout"]))

    def test_state_file_is_never_written(self):
        self.on()
        before = (self.lean.read_bytes(), self.lean.stat().st_mtime_ns)
        self.run_state()
        self.run_state("--resume")
        self.assertEqual((self.lean.read_bytes(), self.lean.stat().st_mtime_ns), before)
        self.assertEqual(sorted(p.name for p in self.state_dir.iterdir()), ["lean-mode.json"])


class ReadEstimateTests(StateTestCase):
    """The read plan's token estimate (line_tokens, line_pieces) is never below what the reading call counts."""

    # (label, common characters, other non-ASCII characters, ASCII characters, reading call count, measured text);
    # common = Hangul syllable, kana or general symbol. The last seven rows are odd scripts, not real documents.
    MEASURED = [
        ("korean docs", 43864, 1, 69312, 94026, True),
        ("python code", 189, 0, 199559, 74820, True),
        ("python tests", 338, 0, 199224, 79186, True),
        ("english prose", 182, 4, 199494, 69045, True),
        ("korean tables", 25602, 0, 124600, 95085, True),
        ("commit hashes", 0, 0, 200000, 86648, True),
        ("path list", 0, 0, 200000, 82037, True),
        ("json lines", 1155, 0, 196535, 96056, True),
        ("english words", 0, 0, 200000, 54637, True),
        ("korean prose", 48495, 0, 54514, 89294, True),
        ("handoff line 34964", 18652, 0, 16312, 33450, True),
        ("range 17117", 12838, 0, 17116, 26337, True),
        ("range 16250", 12188, 0, 16248, 25224, True),
        ("order 250 lines", 7957, 0, 25962, 25705, True),
        ("order hp2 358 lines", 14306, 0, 37690, 39638, True),
        ("emoji", 0, 50000, 0, 134759, False),
        ("fullwidth", 0, 66666, 0, 153511, False),
        ("jamo", 0, 66666, 0, 200008, False),
        ("hanja", 0, 66666, 0, 139811, False),
        ("kana", 66666, 0, 0, 85491, False),
        ("symbols", 66666, 0, 0, 82410, False),
        ("other scripts", 92889, 0, 14222, 134161, False),
    ]

    def load_state(self):
        """scripts/handoff_state.py loaded as a module with HOME set to the temporary home."""
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            spec = importlib.util.spec_from_file_location("handoff_state_estimate_test", SCRIPT)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        return mod

    @staticmethod
    def line_of(common, rare, ascii_count):
        return chr(0xAC00) * common + chr(0x4E00) * rare + "a" * ascii_count

    def test_estimate_is_not_below_the_tool_count_of_measured_text(self):
        mod = self.load_state()
        for label, common, rare, ascii_count, tool, _real in self.MEASURED:
            with self.subTest(label):
                estimate = mod.line_tokens(self.line_of(common, rare, ascii_count))
                self.assertGreaterEqual(estimate, tool)
                self.assertLessEqual(estimate, tool * 2)

    def test_plan_limits_stand_under_the_read_cap_by_the_least_measured_ratio(self):
        mod = self.load_state()
        worst = max(tool / mod.line_tokens(self.line_of(common, rare, ascii_count))
                    for _label, common, rare, ascii_count, tool, real in self.MEASURED if real)
        with self.subTest("split limit"):
            self.assertLessEqual(mod.SPLIT_TOKENS * worst, 24500)
        with self.subTest("range limit"):
            self.assertLessEqual(mod.PLAN_TOKENS * worst, 20000)

    def test_pieces_of_a_long_line_hold_at_most_the_plan_limit_by_the_same_estimate(self):
        mod = self.load_state()
        cases = {"all common": self.line_of(30000, 0, 0), "mixed": self.line_of(10000, 5000, 20000)}
        for label, line in cases.items():
            with self.subTest(label):
                pieces = mod.line_pieces(line)
                self.assertEqual("".join(pieces), line)
                self.assertTrue(all(mod.line_tokens(p) <= mod.PLAN_TOKENS for p in pieces))
                self.assertGreaterEqual(len(pieces), 2)
                for piece, after in zip(pieces, pieces[1:]):
                    self.assertGreater(mod.line_tokens(piece + after[0]), mod.PLAN_TOKENS)
                if label == "all common":
                    self.assertEqual([len(p) for p in pieces], [9999, 9999, 9999, 3])
                    self.assertEqual([mod.line_tokens(p) for p in pieces], [20000, 20000, 20000, 8])

    def test_a_plan_cuts_its_ranges_by_the_new_estimate(self):
        mod = self.load_state()
        source, long_file = self.tmp / "handoff.md", self.tmp / "long.txt"
        with self.subTest("ranges of 1900"):
            source.write_bytes(("\n".join([self.line_of(1900, 0, 0)] * 10) + "\n").encode("utf-8"))
            ranges, warns, pieces = mod.plan_ranges(source, long_file)
            self.assertEqual([(r["offset"], r["limit"], r["tokens"]) for r in ranges], [(1, 5, 19010), (6, 5, 19010)])
            self.assertEqual(warns, [])
            self.assertEqual(pieces, [])
        with self.subTest("split boundary"):
            source.write_bytes("\n".join(["head", "a" * 49996, "tail"]).encode("utf-8") + b"\n")
            ranges, _warns, pieces = mod.plan_ranges(source, long_file)
            middle = [r for r in ranges if r["offset"] == 2 and r["file"] == str(source)]
            self.assertEqual([(r["offset"], r["limit"], r["tokens"], r["label"]) for r in middle],
                             [(2, 1, 25000, "long line")])
            self.assertEqual(pieces, [])
            source.write_bytes("\n".join(["head", "a" * 50000, "tail"]).encode("utf-8") + b"\n")
            ranges, _warns, pieces = mod.plan_ranges(source, long_file)
            self.assertGreaterEqual(len(pieces), 2)
            self.assertEqual("".join(pieces), "a" * 50000)
            self.assertEqual(len(ranges[1:-1]), len(pieces))
            self.assertTrue(all(r["file"] == str(long_file) for r in ranges[1:-1]))

    def test_estimate_weights_a_character_by_its_class(self):
        mod = self.load_state()
        cases = [
            ("empty", "", 2),
            ("two ascii characters", "ab", 3),
            ("three ascii characters", "abc", 4),
            ("hangul", chr(0xAC00), 4),
            ("kana", chr(0x3042), 4),
            ("middle dot", chr(0xB7), 4),
            ("corner bracket", chr(0x300C), 4),
            ("arrow", chr(0x2192), 4),
            ("cyrillic", chr(0x0416), 4),
            ("cjk ideograph", chr(0x4E00), 6),
            ("jamo", chr(0x3131), 6),
            ("fullwidth", chr(0xFF21), 6),
            ("thai", chr(0x0E01), 6),
            ("emoji", chr(0x1F600), 6),
            ("mixed", chr(0xAC00) * 3 + "abcde" + chr(0x4E00), 15),
        ]
        for label, text, expected in cases:
            with self.subTest(label):
                self.assertEqual(mod.line_tokens(text), expected)


if __name__ == "__main__":
    unittest.main()
