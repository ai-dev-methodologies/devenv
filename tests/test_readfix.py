"""Tests for two defects of scripts/hook_read.py (order readfix).

- A report turn reads the repository's own handoff (`<main worktree>/.devenv-handoff/sessions/`) by the session's read
  plan, and takes the ordinary judgement for it when no plan is usable and the call's folder is in that project.
- An implementation tier writes no verdict file with Write or Edit in any records area: the default records folder and
  the `records_root` and `improve_root` a project sets, as well as `.improve`.

Hooks run as child processes with `--root <tmp>` (or a temporary HOME alone), so the real ~/.claude is never read or
written; the git calls are counted in process. This module imports no other test module.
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
SID = "00000000-0000-4000-8000-000000000001"
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
PLAN_LINE = re.compile(r"^read plan: \d+/\d+ file=(.+?) offset=(\d+) limit=(\d+) ")
REPORT = "the user asked for a full table or report this turn"
OVER_LIMIT = "over the lean limit"
VERDICT_DENIED = "an implementation tier"
PLACE = ".devenv-handoff"
IMPLEMENTATION = ("executor" + "-med", "executor" + "-high", "executor" + "-max")
REVIEW = ("reviewer" + "-high", "judge" + "-max")


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_readfix", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


devenv_state = load("devenv_state")
hook_read = load("hook_read")


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root, self.home, self.plain = self.tmp / "root", self.tmp / "home", self.tmp / "plain"
        for d in (self.root, self.home / ".claude", self.plain):
            d.mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("HANDOFF_CHECKER", "HANDOFF_LOG", "CLAUDE_CODE_SESSION_ID", "HANDOFF_CALLER",
                                 "CLAUDE_CONFIG_DIR")}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8", HANDOFF_LOG="off")
        self.proj = self.repo("proj")

    def git(self, where, *args):
        subprocess.run(["git", *GIT_ID, "-C", str(where), *args], check=True, capture_output=True, env=self.env)

    def repo(self, name):
        """A repository with one commit."""
        top = self.tmp / name
        top.mkdir(parents=True)
        self.git(top, "init", "-q", "-b", "main")
        self.git(top, "commit", "-q", "--allow-empty", "-m", "init")
        return top

    def linked(self, of, name):
        """A linked worktree of the repository `of`."""
        self.git(of, "worktree", "add", "-q", "-b", Path(name).name, str(self.tmp / name))
        return self.tmp / name

    def text(self, path, text="small\n"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def link(self, path, target):
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        return path

    def hook(self, data, root=True, where=None):
        """(decision, reason) of one hook run."""
        proc = subprocess.run([sys.executable, str(SCRIPTS / "hook_read.py"),
                               *(["--root", str(self.root)] if root else [])], input=json.dumps(data),
                              capture_output=True, text=True, encoding="utf-8", cwd=str(where or self.proj),
                              env=self.env, timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        spec = (json.loads(proc.stdout).get("hookSpecificOutput") or {}) if proc.stdout.strip() else {}
        return spec.get("permissionDecision") or "allow", spec.get("permissionDecisionReason") or ""

    def data(self, tool, cwd, **tool_input):
        return {"session_id": SID, "cwd": cwd if cwd is None or isinstance(cwd, (int, str)) else str(cwd),
                "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input, "tool_use_id": "toolu_1"}


# ======================================================================================================================
class ReportTurnCase(Case):
    def setUp(self):
        super().setUp()
        self.put_marker()

    def put_marker(self):
        self.text(self.root / "report-turn" / f"{SID}.json", json.dumps({"at": time.time()}))

    def end_report_turn(self):
        (self.root / "report-turn" / f"{SID}.json").unlink()

    def handoff(self, top, name="2026-12-01-x-session.tmp", lines=100):
        return self.text(top / PLACE / "sessions" / name, "".join(f"line {n}\n" for n in range(1, lines + 1)))

    def put_plan(self, *ranges):
        """A read plan in the format handoff_state.py writes."""
        names = sorted({str(r[0]) for r in ranges})
        plan = {"version": 1, "session": SID, "handoff": names[0], "rules": [],
                "files": {n: {"size": os.stat(n).st_size, "mtime_ns": os.stat(n).st_mtime_ns} for n in names},
                "ranges": [{"file": str(p), "offset": o, "limit": n} for p, o, n in ranges]}
        self.text(self.root / "read-plan" / f"{SID}.json", json.dumps(plan))

    def read(self, path, cwd=None, **tool_input):
        return self.hook(self.data("Read", self.proj if cwd is None else cwd, file_path=str(path), **tool_input))

    def passes(self, path, **kw):
        decision, reason = self.read(path, **kw)
        self.assertEqual("allow", decision, reason)

    def refused(self, path, why=REPORT, **kw):
        decision, reason = self.read(path, **kw)
        self.assertEqual("deny", decision, f"{path} {kw}")
        self.assertIn(why, reason)


class PlannedHandoffTests(ReportTurnCase):
    """Decisions 1 and 2: a planned file of the repository's handoff folder, inside its ranges."""

    def test_a_planned_range_of_the_repositorys_handoff_passes(self):  # (a)
        file = self.handoff(self.proj)
        self.put_plan((file, 1, 40), (file, 41, 60))
        self.passes(file, offset=1, limit=40)
        self.passes(file, offset=41, limit=60)
        self.passes(file, offset=50, limit=5)

    def test_a_read_outside_the_planned_ranges_is_refused(self):  # (a)
        file, other = self.handoff(self.proj), self.handoff(self.proj, "2026-11-01-y-session.tmp")
        self.put_plan((file, 1, 40), (file, 41, 40))
        self.refused(file, offset=30, limit=20)  # crosses two ranges
        self.refused(file, offset=81, limit=5)  # in no range
        self.refused(file)
        self.refused(other)  # not in the plan

    def test_a_subfolder_a_linked_worktree_and_a_bare_layout_read_the_plan(self):  # (b)
        file = self.handoff(self.proj)
        (self.proj / "src" / "deep").mkdir(parents=True)
        tree = self.linked(self.proj, "proj-wt")
        self.git(self.tmp, "clone", "-q", "--bare", str(self.proj), str(self.tmp / "hub.git"))
        hub = self.linked(self.tmp / "hub.git", "hub-wt")
        in_hub = self.handoff(hub)
        self.put_plan((file, 1, 100), (in_hub, 1, 100))
        for path, cwd in ((file, self.proj / "src" / "deep"), (file, tree), (in_hub, hub)):
            with self.subTest(cwd=cwd.name):
                self.passes(path, cwd=cwd, offset=1, limit=100)

    def test_a_planned_range_over_the_ordinary_size_limit_is_refused_as_in_an_ordinary_turn(self):
        file = self.handoff(self.proj, lines=900)
        self.put_plan((file, 1, 900))
        self.refused(file, OVER_LIMIT, offset=1, limit=900)
        self.passes(file, offset=1, limit=300)  # the resume skill's reading in parts

    def test_a_plan_opens_nothing_else_of_the_handoff_folder(self):  # (c)
        folder = self.proj / PLACE
        secret = self.text(self.proj / "secret.md")
        closed = [self.text(folder / "history.md"), self.text(folder / "results" / "r.md"),
                  self.text(folder / "sessions" / "old" / "x.tmp"), self.text(self.proj / "sessions" / "x.tmp"),
                  self.text(self.proj / f"x{PLACE}" / "sessions" / "x.tmp"), secret,
                  self.link(folder / "sessions" / "out.tmp", secret)]
        self.put_plan(*[(p, 1, 5) for p in closed])
        for path in closed:
            with self.subTest(path=str(path.relative_to(self.proj))):
                self.refused(path, offset=1, limit=1)

    def test_a_sessions_folder_that_is_a_link_out_is_not_the_place(self):  # (c)
        self.text(self.plain / "x.tmp")
        self.link(self.proj / PLACE / "sessions", self.plain)
        path = self.proj / PLACE / "sessions" / "x.tmp"
        self.put_plan((path, 1, 5))
        self.refused(path, offset=1, limit=1)
        (self.root / "read-plan" / f"{SID}.json").unlink()
        self.refused(path)

    def test_the_plan_the_resume_script_stores_opens_the_repositorys_handoff(self):  # both scripts, one HOME
        (self.proj / ".git" / "info" / "exclude").write_text(f"/{PLACE}/\n", encoding="utf-8")
        body = "\n".join(f"- line {n} " + "\ud55c\uae00 " * 30 for n in range(300))  # Hangul: a range stays under 32 KiB
        file = self.text(self.proj / PLACE / "sessions" / "2026-12-01-x-session.tmp",
                         f"# Session Handoff: sample\n\n**Project:** proj\n**Toplevel:** {self.proj.as_posix()}\n"
                         f"**Continues:** none\n\n## Goal (carried)\n- **Goal:** read it\n\n## Notes\n{body}\n\n"
                         "## Exact Next Step\nRun the tests.\n")
        proc = subprocess.run([sys.executable, str(SCRIPTS / "handoff_state.py"), str(self.proj), "--resume"],
                              capture_output=True, text=True, encoding="utf-8", cwd=str(self.proj),
                              env=dict(self.env, CLAUDE_CODE_SESSION_ID=SID), timeout=120)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        found = [m.groups() for m in map(PLAN_LINE.match, proc.stdout.splitlines()) if m]
        self.assertGreaterEqual(len(found), 2, proc.stdout)
        self.text(self.home / ".claude" / "state" / "report-turn" / f"{SID}.json", json.dumps({"at": time.time()}))
        for name, offset, limit in found:
            self.assertTrue(os.path.samefile(name, file))
            data = self.data("Read", self.proj, file_path=name, offset=int(offset), limit=int(limit))
            decision, reason = self.hook(data, root=False)
            self.assertEqual("allow", decision, reason)
        self.assertIn(REPORT, self.hook(self.data("Read", self.proj, file_path=str(file)), root=False)[1])


class NoPlanTests(ReportTurnCase):
    """Decision 3: without a usable plan the repository's handoff takes the ordinary judgement from its own project."""

    def test_the_projects_own_handoff_takes_the_ordinary_judgement(self):  # (d)
        small, big = self.handoff(self.proj), self.handoff(self.proj, "2026-11-01-y-session.tmp", lines=900)
        (self.proj / "src").mkdir()
        for name in ("missing", "stale"):
            if name == "stale":
                self.put_plan((small, 1, 100))
                os.utime(small, ns=(time.time_ns(), time.time_ns() - 5_000_000_000))
            for cwd in (self.proj, self.proj / "src"):
                with self.subTest(plan=name, cwd=cwd.name):
                    self.passes(small, cwd=cwd)
                    self.refused(big, OVER_LIMIT, cwd=cwd)
                    self.passes(big, cwd=cwd, offset=1, limit=200)

    def test_anything_else_of_the_project_stays_refused(self):  # (c), (d)
        folder = self.proj / PLACE
        secret = self.text(self.proj / "notes.md")
        for path in (secret, self.text(folder / "history.md"), self.text(folder / "results" / "r.md"),
                     self.text(folder / "sessions" / "old" / "x.tmp"),
                     self.link(folder / "sessions" / "out.tmp", secret)):
            with self.subTest(path=str(path.relative_to(self.proj))):
                self.refused(path)

    def test_another_repositorys_handoff_stays_refused(self):  # (d)
        other = self.repo("other")
        file = self.handoff(other)
        self.refused(file)
        self.refused(self.link(self.proj / PLACE / "sessions" / "x.tmp", file))
        self.refused(self.handoff(self.proj), cwd=other)
        self.refused(self.handoff(self.proj), cwd=self.tmp)  # above the project
        self.refused(self.handoff(self.proj), cwd=self.plain)

    def test_a_linked_worktree_and_a_repository_inside_the_project_stay_refused(self):  # (d)
        file = self.handoff(self.proj)
        for cwd in (self.linked(self.proj, "proj-wt"), self.linked(self.proj, "proj/trees/in-wt"),
                    self.repo("proj/nested")):
            with self.subTest(cwd=cwd.name):
                self.refused(file, cwd=cwd)

    def test_a_worktree_with_a_handoff_folder_of_its_own_is_refused_without_a_plan(self):  # (d)
        tree = self.linked(self.proj, "proj-wt")  # its `.git` is a file, as a submodule's is
        self.refused(self.handoff(tree), cwd=tree)
        self.passes(self.handoff(self.proj))  # the main worktree as before

    def test_an_unusable_folder_leaves_the_older_place_only(self):  # decision 3
        file, old = self.handoff(self.proj), self.text(self.root / "handoffs" / "x.tmp")
        for cwd in ("", ".", "no-such-folder", str(self.proj / "gone"), str(self.proj) + "\x00", 3):
            with self.subTest(cwd=cwd):
                self.refused(file, cwd=cwd)
                self.passes(old, cwd=cwd)
        data = self.data("Read", None, file_path=str(file))
        self.assertEqual("deny", self.hook(data)[0])
        del data["cwd"]
        self.assertEqual("deny", self.hook(data)[0])

    def test_outside_git_the_older_place_is_judged_as_before(self):  # (e)
        old = self.handoff(self.root / "x")  # a `sessions` folder elsewhere under the root is not the older place
        file = self.text(self.root / "handoffs" / "x.tmp", "".join(f"line {n}\n" for n in range(1, 901)))
        self.passes(file, cwd=self.plain)
        self.refused(old, cwd=self.plain)
        self.refused(self.text(self.plain / "a.md"), cwd=self.plain)
        self.refused(self.handoff(self.plain), cwd=self.plain)  # no repository: not the fixed place of one
        self.put_plan((file, 1, 400))
        self.passes(file, cwd=self.plain, offset=1, limit=400)
        self.refused(file, cwd=self.plain, offset=300, limit=400)


class GitCallTests(ReportTurnCase):
    """(f): the judgement of the second place asks git nothing."""

    def calls(self, path, **tool_input):
        """(git calls, denied) of one judgement in process."""
        seen, popen = [], subprocess.Popen

        class Counting(popen):
            def __init__(self, args, *rest, **kw):
                seen.append(args)
                super().__init__(args, *rest, **kw)
        with mock.patch.object(subprocess, "Popen", Counting), mock.patch.dict(os.environ, self.env, clear=True):
            out, _, _ = hook_read.judged(self.data("Read", self.proj, file_path=str(path), **tool_input),
                                         str(self.root))
        self.assertTrue(all(args[0] == "git" for args in seen))
        return len(seen), out is not None

    def test_the_number_of_git_calls_is_the_same(self):
        devenv_state.lean_set(True, str(self.proj), root=self.root)
        file, other = self.handoff(self.proj), self.text(self.proj / "a.md")
        old = self.text(self.root / "handoffs" / "x.tmp")
        self.put_plan((old, 1, 1))
        lean = 2  # devenv_state.lean_status, before any judgement of the path
        layer = 3  # project_layer, for the limits of the ordinary judgement
        self.assertEqual((lean, False), self.calls(old, offset=1, limit=1))
        self.assertEqual((lean, True), self.calls(other))
        (self.root / "read-plan" / f"{SID}.json").unlink()
        self.assertEqual((lean, False), self.calls(old))
        self.assertEqual((lean, True), self.calls(other))
        self.end_report_turn()
        self.assertEqual((lean, False), self.calls(old))
        self.assertEqual((lean + layer, False), self.calls(other))
        self.assertEqual((lean + layer, False), self.calls(file))

    def test_the_repositorys_handoff_costs_what_it_costs_in_an_ordinary_turn(self):
        devenv_state.lean_set(True, str(self.proj), root=self.root)
        file = self.handoff(self.proj)
        self.put_plan((file, 1, 100))
        planned = self.calls(file, offset=1, limit=100)
        (self.root / "read-plan" / f"{SID}.json").unlink()
        unplanned = self.calls(file)
        self.end_report_turn()
        self.assertEqual([self.calls(file)] * 2, [planned, unplanned])
        self.assertEqual((5, False), planned)


# ======================================================================================================================
class VerdictWriteTests(Case):
    """Decision 4: guard 16 covers every records area."""

    def setUp(self):
        super().setUp()
        self.other = self.repo("other")
        self.text(self.other / ".claude" / "devenv.local.md", "## paths\nrecords_root: docs/rec\nimprove_root: work\n")

    def write(self, path, kind=IMPLEMENTATION[1], tool="Write", cwd=None, agent=True):
        extra = {"content": "H 0\n"} if tool == "Write" else {"old_string": "a", "new_string": "b"}
        data = self.data(tool, self.proj if cwd is None else cwd, file_path=str(path), **extra)
        if agent:
            data.update(agent_id="a0123456789abcdef", agent_type=kind)
        return self.hook(data)

    def refused(self, path, **kw):
        decision, reason = self.write(path, **kw)
        self.assertEqual("deny", decision, f"{path} {kw}")
        self.assertIn(VERDICT_DENIED, reason)

    def passes(self, path, **kw):
        self.assertEqual(("allow", ""), self.write(path, **kw), f"{path} {kw}")

    def areas(self):
        """(verdict path, cwd) in the default records folder and in the ones a project sets."""
        tree, other_tree = self.linked(self.proj, "proj-wt"), self.linked(self.other, "other-wt")
        return ((self.proj / ".claude" / "reports" / "engine" / "x-verdict.md", self.proj),
                (self.other / "docs" / "rec" / "engine" / "x-verdict.r2.md", self.other),
                (tree / ".claude" / "reports" / "engine" / "x-verdict.md", tree),
                (other_tree / "docs" / "rec" / "engine" / "x-verdict.r2.md", other_tree),
                (self.other / "docs" / "rec" / "engine" / "x-verdict.md", other_tree))

    def test_an_implementation_tier_writes_no_verdict_in_a_records_folder(self):  # (g)
        for path, cwd in self.areas():
            for tool in ("Write", "Edit"):
                with self.subTest(path=str(path.relative_to(self.tmp)), cwd=cwd.name, tool=tool):
                    self.refused(path, tool=tool, cwd=cwd)
        for kind in IMPLEMENTATION:
            with self.subTest(kind=kind):
                self.refused(self.proj / ".claude" / "reports" / "x-judge-verdict.md", kind=kind)

    def test_the_default_folders_count_where_a_project_sets_others_and_outside_git(self):  # decision 4
        for top in (self.other, self.plain):
            for area in (".claude/reports", ".improve"):
                with self.subTest(top=top.name, area=area):
                    self.refused(top / area / "engine" / "x-verdict.md", cwd=top)

    def test_the_repository_is_the_paths_own_whatever_the_calls_folder_is(self):  # (g)
        path = self.other / "docs" / "rec" / "engine" / "x-verdict.md"
        for cwd in (self.proj, self.plain, "", str(self.proj / "gone"), str(self.proj) + "\x00", 3):
            with self.subTest(cwd=cwd):
                self.refused(path, cwd=cwd)
        data = self.data("Write", None, file_path=str(path), content="x")
        data.update(agent_id="a0123456789abcdef", agent_type=IMPLEMENTATION[1])
        self.assertIn(VERDICT_DENIED, self.hook(data)[1])
        self.passes(path, cwd="", kind=REVIEW[0])

    def test_a_link_is_judged_by_both_of_its_paths(self):  # decision 4
        area = self.other / "docs" / "rec"
        area.mkdir(parents=True)
        self.refused(self.link(self.plain / "in", area) / "x-verdict.md")
        self.refused(self.link(area / "y-verdict.md", self.plain / "y-verdict.md"), cwd=self.other)
        self.refused(self.link(area / "sub", self.plain) / "x-verdict.md", cwd=self.other)
        self.passes(self.link(self.proj / "out", self.plain) / "x-verdict.md")

    def test_a_link_to_a_verdict_counts_by_the_name_of_either_path(self):  # decision 4
        area = self.other / "docs" / "rec" / "engine"
        verdict, note = self.text(area / "x-verdict.md"), self.text(area / "x-return.md")
        link = self.link(self.other / "notes" / "current.md", verdict)
        for tool in ("Write", "Edit"):
            with self.subTest(tool=tool):
                self.refused(link, tool=tool, cwd=self.other)
        link.unlink()
        self.passes(self.link(link, note), cwd=self.other)
        self.refused(self.link(area / "y-verdict.md", note), cwd=self.other)  # the name as written still counts

    def test_a_link_named_as_a_default_folder_counts_as_written(self):  # decision 4
        (self.tmp / "elsewhere").mkdir()
        link = self.link(self.plain / ".improve", self.tmp / "elsewhere")  # outside any repository
        self.refused(link / "engine" / "x-verdict.md", cwd=self.plain)

    def test_other_writers_and_other_places_are_judged_as_before(self):  # (h)
        for path, cwd in self.areas():
            with self.subTest(path=str(path.relative_to(self.tmp)), cwd=cwd.name):
                self.passes(path, cwd=cwd, agent=False)
                for kind in REVIEW:
                    self.passes(path, cwd=cwd, kind=kind)
        for path, cwd in ((self.proj / "docs" / "rec" / "engine" / "x-verdict.md", self.proj),
                          (self.proj / "docs" / "x-verdict.md", self.proj),
                          (self.other / "docs" / "x-verdict.md", self.other),
                          (self.other / "docs" / "recent" / "x-verdict.md", self.other),
                          (self.plain / "x-verdict.md", self.plain),
                          (self.proj / ".claude" / "reports" / "engine" / "x-return.md", self.proj),
                          (self.proj / ".claude" / "reports" / "engine" / "x-verdict.txt", self.proj)):
            with self.subTest(path=str(path.relative_to(self.tmp))):
                self.passes(path, cwd=cwd)
                self.passes(path, cwd=cwd, tool="Edit")

    def test_what_was_refused_stays_refused(self):  # (i)
        inner = self.repo("proj/inner")  # a repository of its own inside the call's repository
        self.text(inner / ".claude" / "devenv.local.md", "## paths\nimprove_root: work\n")
        for folder in (self.proj / ".improve", self.other / "work", inner / "work"):
            (folder / "engine").mkdir(parents=True)
        for path in (self.proj / ".improve" / "engine" / "x-verdict.md", self.other / "work" / "engine" / "x-verdict.md",
                     inner / "work" / "engine" / "x-verdict.md",
                     self.link(self.plain / "a-verdict.md", self.proj / ".improve" / "engine" / "a-verdict.md"),
                     self.link(self.plain / "b-verdict.md", self.other / "work" / "engine" / "b-verdict.md"),
                     self.link(self.tmp / "c-verdict.md", self.other / "work" / "engine" / "c-verdict.md"),
                     self.link(self.plain / "d-verdict.md", inner / "work" / "engine" / "d-verdict.md")):
            for cwd in (self.proj, self.plain):
                with self.subTest(path=str(path.relative_to(self.tmp)), cwd=cwd.name):
                    self.refused(path, cwd=cwd)

    def test_past_the_lookup_cap_a_path_counts_as_a_records_area(self):  # decision 4
        path = str(self.proj / "docs" / "x-verdict.md")
        self.assertFalse(hook_read.writes_verdict({"file_path": path}, str(self.root), str(self.proj)))
        with mock.patch.object(hook_read, "MAX_LOOKUPS", 0):
            self.assertTrue(hook_read.writes_verdict({"file_path": path}, str(self.root), str(self.proj)))


if __name__ == "__main__":
    unittest.main()
