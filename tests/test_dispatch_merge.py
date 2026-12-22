"""Tests for `dispatch_check.py merge` and for what the close confirms on its own from the merge records it writes
(mergerec): the merge command (DispatchMergeTests) and the close (CloseMergeRecordTests).

The classes moved here from tests/test_dispatch_check.py unchanged; the sandbox they build on (CloseCase: a git
repository with an ignored improve layer, a linked worktree `../wt` on branch `feat/x`, orders written from
tests/fixtures/dispatch/close.md) and the helper `git` come from there. MergeCase builds every test of a class in
the same folder and copies the states several tests start from (stage); see its docstring.
"""
import contextlib
import hashlib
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dispatch_check import CloseCase, FFFD, RETURN, SCRIPT, git  # noqa: E402  the sandbox helpers

HOME_DIR = Path(__file__).resolve().parent.parent  # where an in-process engine run leaves the process standing


class MergeCase(CloseCase):
    """mergerec: the lane ../wt-other (branch feat/other) is made, `demo` is sealed, the order `other` on that lane is
    sealed after it, commits scripts/y.py and closes, and `dispatch merge` merges feat/other into the branch of the
    main worktree before `demo` closes. Helpers only, no test here: tests/test_close_dry_run.py builds on it too.

    The seal, the closed markers, the merge records and git hold absolute paths, so every test of a class builds in
    the same folder (sandbox), and a state several tests start from (stage) is built once per class and copied in
    whole (files, times and git folders) for each later test: each test still starts from that state alone, in any
    order (the sandbox and stage of closesort's MergedCase)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        cls.root, cls.stages = Path(root.name).resolve(), {}

    def sandbox(self) -> Path:
        case = type(self).root / "case"
        if case.exists():
            shutil.rmtree(case)
        case.mkdir()
        self.addCleanup(shutil.rmtree, case, True)
        return case

    def setUp(self):
        super().setUp()
        git(self.top, "config", "user.name", "t")
        git(self.top, "config", "user.email", "t@example.invalid")
        self.main = git(self.top, "branch", "--show-current").stdout.strip()
        self.seals = self.top / ".improve" / "state" / "dispatch-seal"
        self.records = self.seals / "merges.jsonl"

    def stage(self, name, build):
        """The sandbox in the state `build()` makes, and what it returned: built by the first test that asks, kept
        beside the sandbox, and copied over the sandbox for the next ones (shutil.copytree keeps the file times the
        closed markers and the seal compare)."""
        kept = type(self).stages.get(name)
        if kept is None:
            value = build()
            copy = type(self).root / f"stage-{name}"
            shutil.copytree(self.tmp, copy, symlinks=True)
            type(self).stages[name] = (copy, value)
            return value
        os.chdir(HOME_DIR)  # a test that runs the engine in this process may stand in the sandbox
        shutil.rmtree(self.tmp)
        shutil.copytree(kept[0], self.tmp, symlinks=True)
        return kept[1]

    def lane_text(self, name, items, commits=1):
        text = self.text(name).replace("../wt", f"../wt-{name}").replace("feat/x", f"feat/{name}")
        line = next(ln for ln in text.splitlines() if ln.startswith("쓰기 목록:"))
        return text.replace(line, f"쓰기 목록: (worktree `../wt-{name}` 안) {items} · 브랜치 `feat/{name}`(커밋 {commits}개) ; "
                                  f"(엔진 저장소 안) `.improve/engine/{name}-return.md`")

    def lane_tree(self, name="other"):
        where = self.tmp / f"wt-{name}"
        git(self.top, "worktree", "add", "-q", "-b", f"feat/{name}", str(where))
        return where

    def put(self, where, files, message="other lane"):
        for rel, text in files.items():
            (where / rel).parent.mkdir(parents=True, exist_ok=True)
            (where / rel).write_text(text, encoding="utf-8")
            git(where, "add", rel)
        self.commit(where, message)

    def finish(self, name, path, *flags):
        """Writes the return and the verdicts of the order `name` and closes it."""
        (self.area / f"{name}-return.md").write_text(RETURN, encoding="utf-8")
        self.review(name)
        return self.closes(path, "--judged", "C8", *flags)

    def opened(self):
        """demo sealed after ../wt-other was made, `other` sealed after it and its lane commit made, not closed.
        (demo order path, other order path, other worktree)."""
        def build():
            where = self.lane_tree()
            path = self.dispatch()
            lane = self.dispatch("other", self.lane_text("other", "`scripts/y.py`"))
            self.put(where, {"scripts/y.py": "y = 5\n"})
            return path, lane, where
        return self.stage("opened", build)

    def closed(self):
        """opened(), then `other` closed, not merged."""
        def build():
            path, lane, where = self.opened()
            self.finish("other", lane)
            return path, lane, where
        return self.stage("closed", build)

    def merged(self):
        """closed(), then `dispatch merge` of other, and demo worked and reviewed."""
        def build():
            path, lane, where = self.closed()
            self.merges(lane)
            self.work()
            self.review()
            return path, lane, where
        return self.stage("merged", build)

    def late(self):
        """The order of real use (G1): demo sealed, then the lane ../wt-other made, other sealed on it, committed,
        closed and merged by `dispatch merge`, demo worked and reviewed. (demo order path, other order path, other
        worktree)."""
        def build():
            path = self.dispatch()
            where = self.lane_tree()
            lane = self.dispatch("other", self.lane_text("other", "`scripts/y.py`"))
            self.put(where, {"scripts/y.py": "y = 5\n"})
            self.finish("other", lane)
            self.merges(lane)
            self.work()
            self.review()
            return path, lane, where
        return self.stage("late", build)

    def late_rowed(self):
        """late(), with demo's row C2 `python ../wt/tests/move.py` (a script of no lines until a test writes it, as
        in rowed()). (demo order path, other order path, other worktree)."""
        def build():
            (self.wt / "tests" / "move.py").write_text("", encoding="utf-8")
            self.assertIn("`test -f ../wt/scripts/x.py`", self.text())
            path = self.dispatch(text=self.text().replace("`test -f ../wt/scripts/x.py`",
                                                          "`python ../wt/tests/move.py`"))
            where = self.lane_tree()
            lane = self.dispatch("other", self.lane_text("other", "`scripts/y.py`"))
            self.put(where, {"scripts/y.py": "y = 5\n"})
            self.finish("other", lane)
            self.merges(lane)
            self.work()
            self.review()
            return path, lane, where
        return self.stage("late-rowed", build)

    def clone_at(self, where, tip):
        """A clean clone of the toplevel at `tip`, made beside the sandbox; the path to move to `where`."""
        clone = self.tmp / "wt-clone"
        git(self.tmp, "clone", "-q", str(self.top), str(clone))
        git(clone, "checkout", "-q", "--detach", tip)
        return clone

    def side_merge(self, files, removed=(), gitlinks=()):
        """A branch `side` from the toplevel's HEAD with `files` committed (and `removed` taken out again in a second
        commit, `gitlinks` added as submodule pointers), merged by hand with --no-ff and deleted. The record an engine
        merge of it would write is saved for order other, its paths `files` and `gitlinks` without `removed`."""
        git(self.top, "checkout", "-q", "-b", "side")
        for link in gitlinks:  # a folder of its own, so `commit -a` keeps the pointer
            (self.top / link).mkdir(parents=True, exist_ok=True)
            git(self.top, "update-index", "--add", "--cacheinfo", f"160000,{self.head()},{link}")
        self.put(self.top, files, "side")
        if removed:
            git(self.top, "rm", "-q", *removed)
            self.commit(self.top, "side, names removed again")
        git(self.top, "checkout", "-q", self.main)
        git(self.top, "merge", "--no-ff", "-q", "-m", "merge side", "side")
        git(self.top, "branch", "-q", "-D", "side")
        merge, base, tip = (self.head(rev=r) for r in ("HEAD", "HEAD^1", "HEAD^2"))
        paths = [p for p in files if p not in removed] + list(gitlinks)
        self.save([{"order": "other", "area": str(self.area), "branch": "feat/other", "tip": tip, "base": base,
                    "merge": merge, "into": self.main, "tree": str(self.top),
                    "common": str((self.top / ".git").resolve()), "paths": paths, "made_ns": time.time_ns()}])
        return merge

    def merge_run(self, lane, *flags, cwd=None):
        return self.run_check("merge", *flags, str(lane), cwd=cwd)

    def merges(self, lane, cwd=None):
        proc = self.merge_run(lane, cwd=cwd)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return proc.stdout

    def head(self, where=None, rev="HEAD"):
        return git(where or self.top, "rev-parse", rev).stdout.strip()

    def refused(self, lane, reason, cwd=None):
        """`dispatch merge` refuses with a line `merge: <reason>...` and exit 6, merges nothing, records nothing."""
        before = self.head(cwd)
        proc = self.merge_run(lane, cwd=cwd)
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertTrue(any(ln.startswith(f"merge: {reason}") for ln in proc.stdout.splitlines()), proc.stdout)
        self.assertEqual(before, self.head(cwd))
        self.assertFalse(self.records.exists())
        return proc.stdout

    @staticmethod
    def edit_json(path, change):
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    def saved(self):
        """The merge records of merges.jsonl, their done lines left out."""
        rows = [json.loads(ln) for ln in self.records.read_text(encoding="utf-8").splitlines()]
        return [r for r in rows if set(r) != {"done"}]

    @staticmethod
    def done(line: str) -> str:
        """The done line merge_order appends after a record line it wrote and read back (F5)."""
        return json.dumps({"done": hashlib.sha256(line.encode("utf-8")).hexdigest()})

    def save(self, rows):
        lines = [json.dumps(r, ensure_ascii=False, sort_keys=True) for r in rows]
        self.records.write_text("".join(f"{ln}\n{self.done(ln)}\n" for ln in lines), encoding="utf-8")

    def engine(self):
        """The engine script loaded in this process, run from the toplevel (the seams a test swaps)."""
        spec = importlib.util.spec_from_file_location("dispatch_check_mergerec", SCRIPT)
        dc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dc)
        self.addCleanup(os.chdir, HOME_DIR)  # a folder that outlives the sandbox and the class
        os.chdir(self.top)
        return dc

    def rowed(self):
        """merged(), with demo's row C2 `python ../wt/tests/move.py`: a script of no lines until a test writes it,
        run by the close after X2 (move)."""
        def build():
            where = self.lane_tree()
            (self.wt / "tests" / "move.py").write_text("", encoding="utf-8")
            self.assertIn("`test -f ../wt/scripts/x.py`", self.text())
            path = self.dispatch(text=self.text().replace("`test -f ../wt/scripts/x.py`",
                                                          "`python ../wt/tests/move.py`"))
            lane = self.dispatch("other", self.lane_text("other", "`scripts/y.py`"))
            self.put(where, {"scripts/y.py": "y = 5\n"})
            self.finish("other", lane)
            self.merges(lane)
            self.work()
            self.review()
            return path, lane, where
        return self.stage("rowed", build)

    def move(self, *steps):
        """What demo's row C2 does in the toplevel when the close runs it: git commands, one list each."""
        (self.wt / "tests" / "move.py").write_text(
            "import subprocess\n\n\ndef g(*a):\n    return subprocess.run(['git', *a], check=True, capture_output=True, "
            "text=True).stdout.strip()\n\n\n" + "".join(f"{step}\n" for step in steps), encoding="utf-8")

    def lines(self):
        """The two X2 lines the merge of `other` brings to demo's close."""
        return [f"branch {self.main} moved outside the write list", ".: scripts/y.py changed outside the write list"]

    def auto(self, out, rest, order="other"):
        """True when `out` holds `rest` as a line the close confirmed on its own from an engine merge of `order`."""
        return any(ln.startswith("close: CONFIRMED (auto: engine merge ") and ln.endswith(f" of {order}): {rest}")
                   for ln in out.splitlines())

    def failed(self, path, *rests, rows=False):
        """demo's close fails, and each of `rests` is a failure line, never confirmed on its own. Without `rows` the
        close runs in this process as a dry run (the X2 lines do not depend on the rows; it saves a process and the
        rows), with `rows` as the real close the main session runs."""
        if not rows:
            code, lines = self.engine().close(path, self.home, {"C8"}, False, 60, dry=True)
            out = "\n".join(lines)
            self.assertEqual(6, code, out)
            for rest in rests:
                self.assertIn(f"close: {rest}", lines)
                self.assertFalse(self.auto(out, rest), out)
            return out
        out = self.refuses(path, *[f"close: {r}" for r in rests])
        for rest in rests:
            self.assertFalse(self.auto(out, rest), out)
        return out


class DispatchMergeTests(MergeCase):
    """mergerec 2.3: `dispatch merge <order>` merges the one branch of a closed order with --no-ff as its closed
    marker recorded it, and writes the merge record (M1 to M6); the seal and the marker values it reads (S1, K1 to
    K3)."""

    def test_merge_makes_the_merge_and_records_it(self):  # S1, K1 to K3, M5, M6
        path, lane, where = self.closed()
        entry = json.loads((self.seals / "demo.json").read_text(encoding="utf-8"))["entries"][0]
        self.assertEqual((self.main, "feat/x"), (entry["trees"]["."]["on"], entry["trees"]["../wt"]["on"]))
        marker = json.loads(self.marker("other").read_text(encoding="utf-8"))
        tip, base, common = self.head(rev="feat/other"), self.head(), str((self.top / ".git").resolve())
        self.assertEqual(common, marker["common"])
        self.assertEqual({"feat/other": {"tip": tip, "tree": str(where), "paths": ["scripts/y.py"]}},
                         marker["branches"])
        self.assertEqual([["../wt-other", ["`scripts/y.py`", "브랜치 `feat/other`(커밋 1개)"]],
                          [".", ["`.improve/engine/other-return.md`"]]], marker["list"])
        dry = self.merge_run(lane, "--dry-run")
        self.assertEqual((0, ["merge: DRY-RUN PASS other (1 paths)"]), (dry.returncode, dry.stdout.splitlines()),
                         dry.stderr)
        self.assertEqual(base, self.head())
        self.assertFalse(self.records.exists())
        out = self.merges(lane).splitlines()
        merge = self.head()
        self.assertEqual(f"merge: PASS other {merge[:12]}", out[0])
        self.assertEqual(f"{merge} {base} {tip}",
                         git(self.top, "rev-list", "--parents", "-n", "1", merge).stdout.strip())
        self.assertEqual(f"Merge branch 'feat/other' into {self.main}",
                         git(self.top, "log", "-1", "--format=%s").stdout.strip())
        written = self.records.read_text(encoding="utf-8").splitlines()
        self.assertEqual(2, len(written), written)
        self.assertEqual(self.done(written[0]), written[1])  # F5: the record is read only with its done line
        [row] = self.saved()
        self.assertIsInstance(row.pop("made_ns"), int)
        self.assertEqual({"order": "other", "area": str(self.area), "branch": "feat/other", "tip": tip, "base": base,
                          "merge": merge, "into": self.main, "tree": str(self.top), "common": common,
                          "paths": ["scripts/y.py"]}, row)

    def test_only_a_closed_order_with_one_recorded_branch_is_merged(self):  # M1
        path, lane, where = self.opened()
        self.refused(lane, "other is not closed")
        cases = (
            (lambda d: d.update(abandoned=True), "other was abandoned"),
            (lambda d: d.pop("branches"), "the closed marker of other records no merge basis"),
            (lambda d: d.pop("common"), "the closed marker of other records no merge basis"),
            (lambda d: d.update(common=str(self.tmp / "elsewhere" / ".git")),
             "the closed marker of other is of another repository"),
            (lambda d: d["branches"].update({"feat/x": dict(d["branches"]["feat/other"])}),
             "the closed marker of other records 2 branches"),
            (lambda d: d["branches"]["feat/other"].update(tip=None),
             "the closed marker of other records no tip of feat/other"),
            (lambda d: d["branches"]["feat/other"].update(tip=d["branches"]["feat/other"]["tip"][:12]),
             "the closed marker of other records no tip of feat/other"),
            (lambda d: d["branches"]["feat/other"].update(tree=None),
             "the closed marker of other records no tree of the write list on feat/other"),
            (lambda d: d["branches"]["feat/other"].update(paths="scripts/y.py"),
             "the closed marker of other records no paths of feat/other"))
        for n, (change, reason) in enumerate(cases):
            with self.subTest(n=n, reason=reason):
                path, lane, where = self.closed()
                self.edit_json(self.marker("other"), change)
                self.refused(lane, reason)

    def test_a_branch_moved_or_gone_after_the_close_is_not_merged(self):  # M2
        path, lane, where = self.closed()
        self.put(where, {"scripts/y.py": "y = 6\n"}, "after the close")
        self.refused(lane, "branch feat/other is not at the tip its close checked")
        path, lane, where = self.closed()
        git(self.top, "worktree", "remove", "--force", str(where))
        git(self.top, "branch", "-D", "feat/other")
        self.refused(lane, "branch feat/other is not at the tip its close checked")

    def test_the_current_tree_is_a_clean_branch_other_than_the_one_merged(self):  # M3
        path, lane, where = self.closed()
        self.refused(lane, "the current tree is on feat/other, the branch to merge", cwd=where)
        git(self.top, "checkout", "-q", "--detach")
        self.refused(lane, "the current tree is not on a branch")
        path, lane, where = self.closed()
        (self.top / "scripts" / "x.py").write_text("x = 9\n", encoding="utf-8")
        self.refused(lane, "the current tree has changes not committed")
        git(self.top, "checkout", "-q", "--", "scripts/x.py")
        (self.top / "untracked.txt").write_text("u\n", encoding="utf-8")  # a file git does not track is no change
        dry = self.merge_run(lane, "--dry-run")
        self.assertEqual(0, dry.returncode, dry.stdout + dry.stderr)
        (self.top / ".git" / "MERGE_HEAD").write_text(self.head(rev="feat/x") + "\n", encoding="utf-8")
        self.refused(lane, "a merge, rebase, cherry-pick or revert is in progress in the current tree")

    def test_a_conflict_or_a_path_the_marker_does_not_allow_is_not_merged(self):  # M4
        path, lane, where = self.closed()
        (self.top / "scripts" / "y.py").write_text("y = 2\n", encoding="utf-8")
        self.commit(self.top, "main y")
        self.refused(lane, "feat/other does not merge without a conflict")
        path, lane, where = self.closed()
        self.edit_json(self.marker("other"), lambda d: d["branches"]["feat/other"].update(paths=["scripts/z.py"]))
        self.refused(lane, "the merge changes 1 paths outside the write list of other: scripts/y.py")
        self.edit_json(self.marker("other"), lambda d: d["branches"]["feat/other"].update(paths=["scripts/"]))
        self.assertEqual(0, self.merge_run(lane, "--dry-run").returncode)  # a folder item covers what is under it
        git(self.top, "merge", "--no-ff", "-q", "-m", "merged by hand", "feat/other")
        self.refused(lane, "the merge changes no path")

    def test_a_merged_name_that_is_not_plain_utf8_is_not_merged(self):  # M4: the names read as bytes
        for name in ("docs/a\nb.md", f"docs/a{FFFD}.md", b"docs/a\xff.md"):
            with self.subTest(name=name):
                path, lane, where = self.closed()
                if isinstance(name, bytes):  # a name git holds and no file system path spells
                    blob = git(where, "hash-object", "-w", "scripts/y.py").stdout.strip()
                    subprocess.run([b"git", b"-C", os.fsencode(where), b"update-index", b"--add", b"--cacheinfo",
                                    b"100644," + blob.encode("ascii") + b"," + name], check=True, capture_output=True)
                    git(where, "commit", "-q", "-m", "a name")  # not -a: that stages the name's absence on disk
                else:
                    self.put(where, {name: "n\n"}, "a name")
                tip = self.head(where)
                self.edit_json(self.marker("other"), lambda d: d["branches"]["feat/other"].update(
                    tip=tip, paths=["scripts/y.py", "docs/"]))
                self.refused(lane, "the merge changes a path that is not UTF-8" if isinstance(name, bytes) else
                             "the merge changes a path with a control character or U+FFFD")

    def after_the_move(self, act):
        """`dispatch merge` of other run in this process, `act()` run right after the working tree followed the
        branch to the merge commit (G3: `git read-tree -m -u`). (exit code, lines)."""
        dc = self.engine()
        real = dc.git_bytes

        def then(where, *args):
            out = real(where, *args)
            if args[:1] == ("read-tree",):
                act()
            return out
        with mock.patch.object(dc, "git_bytes", then):
            return dc.merge_order(self.area / "other-order.md", self.home, False)

    def test_a_merge_changed_after_git_made_it_is_left_without_a_record(self):  # M5 (F1, G3: the reasons)
        def commit():
            git(self.top, "commit", "-q", "--allow-empty", "-m", "after")

        def sibling():  # the same parents, another tree
            (self.top / "scripts" / "z.py").write_text("z\n", encoding="utf-8")
            git(self.top, "add", "scripts/z.py")
            tree = git(self.top, "write-tree").stdout.strip()
            made = git(self.top, "commit-tree", tree, "-p", "HEAD^1", "-p", "HEAD^2", "-m", "x").stdout.strip()
            git(self.top, "update-ref", "HEAD", made)
        acts = (("the branch is not at it", commit),
                ("the current tree left the branch", lambda: git(self.top, "checkout", "-q", "-b", "elsewhere")),
                ("the branch is not at it", sibling))
        for n, (what, act) in enumerate(acts):
            with self.subTest(n=n, what=what):
                path, lane, where = self.closed()
                code, lines = self.after_the_move(act)
                self.assertEqual(6, code, lines)
                self.assertIn(f"is left without a record ({what})", lines[-1])
                self.assertFalse(self.records.exists())

    def test_a_record_that_cannot_be_written_is_exit_3(self):  # M6
        path, lane, where = self.closed()
        self.records.mkdir()
        proc = self.merge_run(lane)
        self.assertEqual(3, proc.returncode, proc.stdout + proc.stderr)
        merge = self.head()
        self.assertIn(f"merge commit {merge[:12]} is left without a record", proc.stdout)
        self.assertNotIn("merge: PASS", proc.stdout)

    def test_a_record_that_reads_back_otherwise_is_exit_3(self):  # M6: the last line read again
        path, lane, where = self.closed()
        dc = self.engine()
        real = os.write

        def short(fd, data):  # the record line loses a byte on its way to the file
            return real(fd, bytes(data)[:-2] + b"\n") if bytes(data).startswith(b"{") else real(fd, data)
        with mock.patch.object(dc.os, "write", short):
            code, lines = dc.merge_order(lane, self.home, False)
        self.assertEqual(3, code, lines)
        self.assertIn(f"merge commit {self.head()[:12]} is left without a record", lines[-1])
        self.assertFalse(self.records.exists())  # G2: nothing is put in place

    def test_a_record_file_without_a_last_line_feed_gets_one_first(self):  # M6, A6 (F5: the done line)
        path, lane, where = self.closed()
        self.records.write_text('{"broken', encoding="utf-8")
        self.merges(lane)
        text = self.records.read_text(encoding="utf-8").split("\n")
        self.assertEqual(4, len(text), text)  # the broken line, the record, its done line, nothing after
        self.assertEqual((json.dumps({"incomplete": '{"broken'}), self.done(text[1]), ""), (text[0], text[2], text[3]),
                         text)  # Q6: the incomplete piece set aside on a line of its own
        self.assertEqual(self.head(), json.loads(text[1])["merge"])
        self.work()
        self.review()
        out = self.closes(path, "--judged", "C8")
        for rest in self.lines():
            self.assertTrue(self.auto(out, rest), out)
        self.assertIn("close: main to sort: auto: 1 merge record lines not read", out)

    # fix pass 1 (F1 to F9): what the first review (R) and the cross review (X) found
    def ahead_of_the_merge(self, act):
        """`dispatch merge` of other run in this process, `act()` run between the preview and the merge (the
        record path check is the last step before it). (exit code, lines)."""
        dc = self.engine()
        real = dc.git_quiet

        def between(top, *args):
            if args[:1] == ("check-ignore",):
                act()
            return real(top, *args)
        with mock.patch.object(dc, "git_quiet", between):
            return dc.merge_order(self.area / "other-order.md", self.home, False)

    def test_a_hand_merge_after_the_preview_is_not_recorded(self):  # F1 (X H1)
        path, lane, where = self.closed()
        code, lines = self.ahead_of_the_merge(
            lambda: git(self.top, "merge", "--no-ff", "-q", "-m", "merged by hand", "feat/other"))
        self.assertEqual(6, code, lines)
        self.assertIn("nothing was merged", lines[-1])
        self.assertIn("is left unreachable", lines[-1])
        self.assertEqual("merged by hand", git(self.top, "log", "-1", "--format=%s").stdout.strip())
        self.assertFalse(self.records.exists())

    def test_a_branch_switch_after_the_preview_merges_nothing(self):  # F1: HEAD read again before the fast-forward
        path, lane, where = self.closed()
        base = self.head()
        code, lines = self.ahead_of_the_merge(lambda: git(self.top, "checkout", "-q", "-b", "elsewhere"))
        self.assertEqual(6, code, lines)  # the tree left the branch: no branch moves, the other one included
        self.assertIn("nothing was merged", lines[-1])
        self.assertEqual((base, base), (self.head(rev=self.main), self.head(rev="elsewhere")))
        self.assertFalse(self.records.exists())

    def test_an_unfinished_merge_is_named(self):  # F1 (R M1)
        path, lane, where = self.closed()
        code, lines = self.ahead_of_the_merge(lambda: (self.top / ".git" / "MERGE_HEAD").write_text(
            self.head(rev="feat/other") + "\n", encoding="utf-8"))
        self.assertEqual(6, code, lines)
        self.assertIn("nothing was merged", lines[-1])
        self.assertIn("an unfinished merge is left (git merge --abort)", lines[-1])
        self.assertFalse(self.records.exists())

    def test_branch_merge_options_do_not_change_the_merge(self):  # F1 (X M1)
        for options in ("--no-commit", "--squash"):
            with self.subTest(options=options):
                path, lane, where = self.closed()
                base, tip = self.head(), self.head(rev="feat/other")
                git(self.top, "config", f"branch.{self.main}.mergeOptions", options)
                self.merges(lane)
                merge = self.head()
                self.assertEqual(f"{merge} {base} {tip}",
                                 git(self.top, "rev-list", "--parents", "-n", "1", merge).stdout.strip())
                self.assertEqual("", git(self.top, "status", "--porcelain", "--untracked-files=no").stdout)
                self.assertFalse((self.top / ".git" / "MERGE_HEAD").exists())
                self.assertEqual(merge, self.saved()[0]["merge"])

    def test_the_current_tree_path_is_read_whole(self):  # F6 (X H7)
        path, lane, where = self.closed()
        a, b = self.tmp / "wt-a", self.tmp / "wt-a "
        git(self.top, "worktree", "add", "-q", "-b", "into-a", str(a))
        git(self.top, "worktree", "add", "-q", "-b", "into-b", str(b))
        base, tip = self.head(rev="into-b"), self.head(rev="feat/other")
        self.merges(lane, cwd=b)
        merge = self.head(rev="into-b")
        self.assertEqual(f"{merge} {base} {tip}", git(self.top, "rev-list", "--parents", "-n", "1", merge).stdout.strip())
        self.assertEqual(base, self.head(rev="into-a"))
        [row] = self.saved()
        self.assertEqual((str(b), "into-b"), (row["tree"], row["into"]))

    def test_a_subfolder_of_a_worktree_is_no_tree_of_the_marker(self):  # F2 (X H2)
        where = self.lane_tree()
        self.put(where, {"sub/keep.txt": "k\n"}, "a sub folder")
        text = self.lane_text("other", "`p`")
        self.assertIn("(worktree `../wt-other` 안) `p`", text)
        lane = self.dispatch("other", text.replace("(worktree `../wt-other` 안) `p`", "(worktree `../wt-other/sub` 안) `p`"))
        self.put(where, {"p": "outside the sub folder\n"})
        self.finish("other", lane)
        self.assertIsNone(json.loads(self.marker("other").read_text(encoding="utf-8"))["branches"]["feat/other"]["tree"])
        self.refused(lane, "the closed marker of other records no tree of the write list on feat/other")

    def test_merge_needs_the_seal_of_the_order(self):  # F8 (R M3)
        path, lane, where = self.closed()
        (self.seals / "other.json").unlink()
        self.refused(lane, "no seal for other")
        path, lane, where = self.closed()
        self.edit_json(self.seals / "other.json", lambda d: d.update(area=str(self.tmp / "elsewhere")))
        self.refused(lane, "seal of other belongs to")

    def test_a_record_path_git_does_not_ignore_is_exit_3(self):  # F8 (R M3)
        path, lane, where = self.closed()
        (self.top / ".gitignore").write_text(
            "/.improve/*\n!/.improve/state/\n/.improve/state/*\n!/.improve/state/dispatch-seal/\n"
            "/.improve/state/dispatch-seal/*\n!/.improve/state/dispatch-seal/merges.jsonl\n/.claude/devenv.local.md\n",
            encoding="utf-8")
        self.commit(self.top, "the merge records are not ignored")
        before = self.head()
        proc = self.merge_run(lane)
        self.assertEqual(3, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("merge: improve_root must be git-ignored", proc.stdout)
        self.assertEqual(before, self.head())
        self.assertFalse(self.records.exists())

    # fix pass 2 (G1 to G11): what the second judgement (J) and the cross review's second round (Y) found
    def widened_lane(self, files, paths):
        """closed(), then one more commit of other's lane with `files` ({path: text}) and its marker's tip and
        paths set to it (as a close of that commit would record them)."""
        path, lane, where = self.closed()
        self.put(where, files, "more of the lane")
        tip = self.head(where)
        self.edit_json(self.marker("other"), lambda d: d["branches"]["feat/other"].update(tip=tip, paths=paths))
        return path, lane, where

    def test_a_reader_never_sees_a_record_whose_write_can_still_fail(self):  # G2, G11 (Y H1)
        path, lane, where = self.closed()
        dc = self.engine()
        o = dc.Order(path, self.home)
        dc.check_header(o, [])
        entry = json.loads((self.seals / "demo.json").read_text(encoding="utf-8"))["entries"][0]
        here, real, calls, seen = dc.common_dir(self.top), os.fsync, [], []

        def second(fd):  # what a close reads while the second sync waits, and that sync fails
            calls.append(fd)
            if len(calls) == 2:
                seen.append(len(dc.merge_records(o, entry, here)[0]))
                raise OSError("fsync")
            return real(fd)
        with mock.patch.object(dc.os, "fsync", second):
            code, lines = dc.merge_order(lane, self.home, False)
        after = len(dc.merge_records(o, entry, here)[0])
        self.assertEqual((code == 0, code == 0), (bool(seen and seen[0]), bool(after)), (code, lines, seen, after))
        path, lane, where = self.merged()  # a done line without its line feed is not a complete line
        self.records.write_text(self.records.read_text(encoding="utf-8").rstrip("\n"), encoding="utf-8")
        self.assertEqual([], dc.merge_records(o, json.loads((self.seals / "demo.json").read_text(
            encoding="utf-8"))["entries"][0], here)[0])

    def test_the_branch_moves_only_from_the_previewed_tip(self):  # G3 (Y H2)
        path, lane, where = self.closed()
        (self.top / "scripts" / "x.py").write_text("x = 3\n", encoding="utf-8")
        self.commit(self.top, "main moves on before the preview")
        before = self.head(rev="HEAD^1")
        dc = self.engine()
        real = dc.subprocess.run
        done = []

        def reset_first(argv, *args, **kwargs):  # the branch goes back to an ancestor right before it is moved
            if not done and ("--ff-only" in argv or "update-ref" in argv):
                done.append(1)
                real(["git", "-C", str(self.top), "reset", "-q", "--hard", before], check=True, capture_output=True)
            return real(argv, *args, **kwargs)
        with mock.patch.object(dc.subprocess, "run", reset_first):
            code, lines = dc.merge_order(lane, self.home, False)
        self.assertEqual(6, code, lines)
        self.assertIn("nothing was merged", lines[-1])
        self.assertEqual(before, self.head())
        self.assertFalse(self.records.exists())

    def test_a_working_tree_that_cannot_follow_sets_the_branch_back(self):  # G3
        path, lane, where = self.closed()
        base = self.head()
        dc = self.engine()
        real = dc.git_bytes

        def refuse(where_, *args):
            return None if args[:1] == ("read-tree",) else real(where_, *args)
        with mock.patch.object(dc, "git_bytes", refuse):
            code, lines = dc.merge_order(lane, self.home, False)
        self.assertEqual(6, code, lines)
        self.assertIn("the branch is set back", lines[-1])
        self.assertEqual(base, self.head())
        self.assertFalse(self.records.exists())

    def test_a_current_tree_path_with_a_carriage_return_is_read_whole(self):  # G5 (Y H4)
        path, lane, where = self.closed()
        a, b = self.tmp / "wt-a", self.tmp / "wt-a\r"
        git(self.top, "worktree", "add", "-q", "-b", "into-a", str(a))
        git(self.top, "worktree", "add", "-q", "-b", "into-b", str(b))
        base = self.head(rev="into-b")
        self.merges(lane, cwd=b)
        self.assertEqual(base, self.head(rev="into-a"))
        self.assertNotEqual(base, self.head(rev="into-b"))
        self.assertEqual(str(b), self.saved()[0]["tree"])

    def test_an_untracked_file_in_the_way_is_refused_at_the_preview(self):  # G9 (J)
        path, lane, where = self.widened_lane({"scripts/new.py": "n = 1\n"}, ["scripts/"])
        (self.top / "scripts" / "new.py").write_text("the user's\n", encoding="utf-8")
        proc = self.merge_run(lane, "--dry-run")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("merge: the merge would overwrite 1 paths git does not track here: scripts/new.py", proc.stdout)

    def test_an_unfinished_merge_after_the_move_is_not_recorded(self):  # G9 (Y H10)
        path, lane, where = self.closed()
        hook = self.top / ".git" / "hooks" / "post-merge"  # the way the state was left before G3
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\ngit rev-parse HEAD > .git/MERGE_HEAD\n", encoding="utf-8")
        hook.chmod(0o755)
        code, lines = self.after_the_move(lambda: (self.top / ".git" / "MERGE_HEAD").write_text(
            self.head(rev="feat/other") + "\n", encoding="utf-8"))
        self.assertEqual(6, code, lines)
        self.assertIn("is left without a record", lines[-1])
        self.assertIn("an unfinished merge is left (git merge --abort)", lines[-1])
        self.assertFalse(self.records.exists())

    def test_a_merge_that_changes_an_ignore_file_on_the_way_is_refused(self):  # G10 (Y M1)
        text = (self.top / ".gitignore").read_text(encoding="utf-8")
        path, lane, where = self.widened_lane({".gitignore": text + "*.tmp\n"}, ["scripts/y.py", ".gitignore"])
        before = self.head()
        proc = self.merge_run(lane)
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("merge: the merge changes .gitignore", proc.stdout)
        self.assertEqual(before, self.head())
        self.assertFalse(self.records.exists())

    # fix pass 3 (Q1 to Q7): what the cross review's third round (Z) found within the scope of blueprint section 7
    def test_a_replaced_commit_is_not_what_the_merge_reads(self):  # Q4 (Z H4)
        path, lane, where = self.closed()
        tip = self.head(rev="feat/other")
        git(self.top, "checkout", "-q", "--detach", tip)
        (self.top / "scripts" / "y.py").write_text("y = 7\n", encoding="utf-8")
        git(self.top, "add", "scripts/y.py")
        tree = git(self.top, "write-tree").stdout.strip()
        other = git(self.top, "commit-tree", tree, "-p", f"{tip}^1", "-m", "a replacement").stdout.strip()
        git(self.top, "reset", "-q", "--hard")
        git(self.top, "checkout", "-q", self.main)
        git(self.top, "replace", tip, other)
        self.merges(lane)
        self.assertEqual("y = 5\n", git(self.top, "--no-replace-objects", "show", "HEAD:scripts/y.py").stdout)

    def test_a_branch_tip_is_read_by_its_exact_ref(self):  # Q5 (Z H5)
        path, lane, where = self.closed()
        tip = self.head(rev="feat/other")
        git(self.top, "worktree", "remove", "--force", str(where))
        git(self.top, "branch", "-q", "-D", "feat/other")
        git(self.top, "tag", "refs/heads/feat/other", tip)  # a tag that rev-parse would take for the branch
        self.refused(lane, "branch feat/other is not at the tip its close checked")

    def test_a_broken_last_piece_is_not_made_whole_by_the_next_write(self):  # Q6 (Z H8)
        path, lane, where = self.merged()
        dc = self.engine()
        o = dc.Order(path, self.home)
        dc.check_header(o, [])
        entry = json.loads((self.seals / "demo.json").read_text(encoding="utf-8"))["entries"][0]
        here = dc.common_dir(self.top)
        self.records.write_text(self.records.read_text(encoding="utf-8").rstrip("\n"), encoding="utf-8")
        self.assertEqual([], dc.merge_records(o, entry, here)[0])
        self.assertIsNone(dc.append_line(self.records, b'{"x": 1}\n'))
        records, notes = dc.merge_records(o, entry, here)
        self.assertEqual([], records)
        # the record without its done line, the piece set aside, and the line this test wrote
        self.assertEqual(["close: main to sort: auto: 3 merge record lines not read"], notes)

    def test_a_refresh_that_fails_merges_nothing(self):  # Q7 (Z H10)
        path, lane, where = self.closed()
        base = self.head()
        dc = self.engine()
        real = dc.git_quiet

        def failing(top, *args):
            return 1 if args[:1] == ("update-index",) else real(top, *args)
        with mock.patch.object(dc, "git_quiet", failing):
            code, lines = dc.merge_order(lane, self.home, False)
        self.assertEqual(6, code, lines)
        self.assertIn("nothing was merged", lines[-1])
        self.assertEqual(base, self.head())
        self.assertFalse(self.records.exists())

    def test_a_working_tree_that_cannot_follow_says_what_may_be_left(self):  # Q7 (Z M2)
        path, lane, where = self.closed()
        dc = self.engine()
        real = dc.git_bytes

        def refuse(where_, *args):
            return None if args[:1] == ("read-tree",) else real(where_, *args)
        with mock.patch.object(dc, "git_bytes", refuse):
            code, lines = dc.merge_order(lane, self.home, False)
        self.assertEqual(6, code, lines)
        self.assertIn("the index and the working tree may be left half changed", lines[-1])

    # fix pass 4 (T1 to T6): what the cross review's fourth round (W) found within the scope of blueprint section 7
    def test_a_close_with_changes_not_committed_records_no_tip(self):  # T1 (W H1)
        path, lane, where = self.opened()
        (where / "scripts" / "y.py").write_text("y = 6, fixed and not committed\n", encoding="utf-8")
        self.finish("other", lane)  # the close passes as before
        self.assertIsNone(json.loads(self.marker("other").read_text(encoding="utf-8"))["branches"]["feat/other"]["tip"])
        self.refused(lane, "the tree of feat/other had changes not committed when other closed")

    def test_a_close_made_again_keeps_its_first_close_time(self):  # T2 (W H5)
        where = self.lane_tree()
        text = self.lane_text("other", "`scripts/y.py`")
        self.assertIn("→ 0행", text)  # other's registry row is there at both of its closes
        lane = self.dispatch("other", text.replace("→ 0행", "→ 1행"))
        self.put(where, {"scripts/y.py": "y = 5\n"})
        with self.registry.open("a", encoding="utf-8") as fh:  # O12: a closed order has its registry row
            fh.write("| other | Completed 2026-01-01 10:00 | done |\n")
        self.finish("other", lane)
        path = self.dispatch()  # demo is sealed after other closed
        self.closes(lane, "--judged", "C8")  # other closed again, as an upgrade asks
        self.work()
        self.review()
        (where / "scripts" / "y.py").write_text("y = 9\n", encoding="utf-8")  # other's path, not demo's
        self.failed(path, f"worktree {where}: scripts/y.py changed outside the write list")

    def test_an_update_that_fails_after_moving_the_branch_is_not_set_back(self):  # T4 (W M1), U3 (V H1)
        path, lane, where = self.closed()
        base = self.head()
        dc = self.engine()
        real, done = dc.git_bytes, []

        def moved_then_failed(where_, *args):  # the ref moves, then git ends without saying so
            out = real(where_, *args)
            if args[:1] == ("update-ref",) and not done:
                done.append(args[-2])
                return None
            return out
        with mock.patch.object(dc, "git_bytes", moved_then_failed):
            code, lines = dc.merge_order(lane, self.home, False)
        self.assertEqual(6, code, lines)
        # U3: another merge of the order may have made the same commit; its move is never undone
        self.assertIn(f"branch {self.main} is at the merge commit {done[0][:12]}", lines[-1])
        self.assertIn("not set back", lines[-1])
        self.assertEqual(done[0], self.head())
        self.assertNotEqual(base, self.head())
        self.assertFalse(self.records.exists())

    def test_a_marker_of_another_order_is_refused(self):  # T5 (W M2)
        path, lane, where = self.closed()
        self.edit_json(self.marker("other"), lambda d: d.update(order="someone"))
        self.refused(lane, "the closed marker of other names another order")

    def test_a_cherry_pick_sequence_in_progress_is_refused(self):  # T6 (W M3)
        path, lane, where = self.closed()
        (self.top / ".git" / "sequencer").mkdir()
        self.refused(lane, "a merge, rebase, cherry-pick or revert is in progress in the current tree")

    # fix pass 5 (U1 to U8): what the cross review's fifth round (V) found within the scope of blueprint section 7
    def test_a_close_with_a_listed_file_not_added_records_no_tip(self):  # U1 (V H4)
        where = self.lane_tree()
        lane = self.dispatch("other", self.lane_text("other", "`scripts/y.py` · `scripts/h.py`"))
        self.put(where, {"scripts/y.py": "from h import h\n"})
        (where / "scripts" / "h.py").write_text("h = 1\n", encoding="utf-8")  # the helper the commit needs, not added
        self.finish("other", lane)  # the close passes as before
        item = json.loads(self.marker("other").read_text(encoding="utf-8"))["branches"]["feat/other"]
        self.assertEqual((None, True), (item["tip"], item.get("untracked")))
        self.refused(lane, "the tree of feat/other had files git does not track when other closed")

    def test_a_close_whose_row_rewrites_a_tracked_file_records_no_tip(self):  # U1 (V H3)
        where = self.lane_tree()
        (self.wt / "tests" / "gen.py").write_text(  # outside the lane, so the lane gets no file git does not track
            "import sys\nopen(sys.argv[1], 'w').write('y = 5, made again by a row\\n')\n", encoding="utf-8")
        text = self.lane_text("other", "`scripts/y.py`")
        self.assertIn("`test -f ../wt-other/scripts/x.py`", text)
        lane = self.dispatch("other", text.replace("`test -f ../wt-other/scripts/x.py`",
                                                   "`python ../wt/tests/gen.py ../wt-other/scripts/y.py`"))
        self.put(where, {"scripts/y.py": "y = 5\n"})
        self.finish("other", lane)  # the rows pass on what the row wrote; the close passes as before
        item = json.loads(self.marker("other").read_text(encoding="utf-8"))["branches"]["feat/other"]
        self.assertEqual((None, True), (item["tip"], item.get("uncommitted")))
        self.refused(lane, "the tree of feat/other had changes not committed when other closed")

    def test_a_close_whose_tree_cannot_be_read_records_no_tip(self):  # U1, U8 (V M6)
        for flag, key in (("--untracked-files=no", "uncommitted"), ("--others", "untracked")):
            with self.subTest(flag=flag):
                path, lane, where = self.opened()
                (self.area / "other-return.md").write_text(RETURN, encoding="utf-8")
                self.review("other")
                dc = self.engine()
                real = dc.git_bytes

                def unread(where_, *args):
                    return None if flag in args and Path(where_) == where else real(where_, *args)
                with mock.patch.object(dc, "git_bytes", unread):
                    code, lines = dc.close(lane, self.home, {"C8"}, False, 60)
                self.assertEqual(0, code, lines)
                item = json.loads(self.marker("other").read_text(encoding="utf-8"))["branches"]["feat/other"]
                self.assertEqual((None, True), (item["tip"], item.get(key)))

    def test_a_commit_after_the_last_head_read_records_no_tip(self):  # U1: the basis read sees the branch move
        path, lane, where = self.opened()
        (self.area / "other-return.md").write_text(RETURN, encoding="utf-8")
        self.review("other")
        dc = self.engine()
        real, done = dc.git_bytes, []

        def committing(where_, *args):  # the basis read is the last read of the close; a commit lands right before it
            if "--others" in args and Path(where_) == where and not done:
                done.append(1)
                git(where, "commit", "-q", "--allow-empty", "-m", "after the last HEAD read")
            return real(where_, *args)
        with mock.patch.object(dc, "git_bytes", committing):
            code, lines = dc.close(lane, self.home, {"C8"}, False, 60)
        self.assertEqual((0, [1]), (code, done), lines)
        self.assertIsNone(json.loads(self.marker("other").read_text(encoding="utf-8"))["branches"]["feat/other"]["tip"])

    def race(self, record):
        """`dispatch merge` of other in this process while another merge of it in the same tree makes the same commit
        and moves the branch to it first (U3), and writes its record when `record`. (exit code, lines, merge)."""
        dc = self.engine()
        real, made = dc.git_bytes, []

        def first(where_, *args):
            if args[:1] == ("update-ref",) and not made:
                new, base = args[-2:]
                made.append(new)
                real(where_, *args)  # the other merge: the same base, the same commit
                real(where_, "read-tree", "-m", "-u", base, new)
                if record:
                    self.save([{"order": "other", "area": str(self.area), "branch": "feat/other",
                                "tip": self.head(rev="feat/other"), "base": base, "merge": new, "into": self.main,
                                "tree": str(self.top), "common": str((self.top / ".git").resolve()),
                                "paths": ["scripts/y.py"], "made_ns": time.time_ns()}])
            return real(where_, *args)
        with mock.patch.object(dc, "git_bytes", first):
            code, lines = dc.merge_order(self.area / "other-order.md", self.home, False)
        return code, lines, made[0]

    def test_the_same_merge_made_by_another_session_is_left_to_it(self):  # U3 (V H1)
        path, lane, where = self.closed()
        code, lines, new = self.race(True)
        self.assertEqual((0, [f"merge: other is already merged and recorded ({new[:12]}); nothing was done here"]),
                         (code, lines))
        self.assertEqual(new, self.head())
        self.assertEqual("", git(self.top, "status", "--porcelain", "--untracked-files=no").stdout)
        self.assertEqual(1, len(self.saved()))
        path, lane, where = self.closed()
        code, lines, new = self.race(False)
        self.assertEqual(6, code, lines)
        self.assertIn(f"branch {self.main} is at the merge commit {new[:12]}", lines[-1])
        self.assertIn("not set back", lines[-1])
        self.assertEqual(new, self.head())
        self.assertEqual("", git(self.top, "status", "--porcelain", "--untracked-files=no").stdout)
        self.assertFalse(self.records.exists())

    def test_a_write_whose_outcome_cannot_be_read_says_so(self):  # U5 (V M1)
        for step in ("update-ref", "read-tree"):
            with self.subTest(step=step):
                path, lane, where = self.closed()
                dc = self.engine()
                real_bytes, real_tip, calls = dc.git_bytes, dc.branch_tip, []

                def failing(where_, *args):
                    if args[:1] == ("update-ref",):
                        calls.append(1)
                        if step == "update-ref" or len(calls) > 1:  # the move, or the set back, never answers
                            return None
                    if args[:1] == ("read-tree",):
                        return None
                    return real_bytes(where_, *args)

                def tip(where_, name):
                    return None if calls and name == self.main else real_tip(where_, name)
                with mock.patch.object(dc, "git_bytes", failing), mock.patch.object(dc, "branch_tip", tip):
                    code, lines = dc.merge_order(lane, self.home, False)
                self.assertEqual(6, code, lines)
                self.assertIn("cannot be known", lines[-1])
                self.assertIn(f"refs/heads/{self.main}", lines[-1])
                self.assertFalse(self.records.exists())

    def test_a_tree_moved_to_another_branch_during_the_merge_names_both(self):  # U5 (V M2)
        path, lane, where = self.closed()
        base = self.head()
        dc = self.engine()
        real, done = dc.git_bytes, []

        def switch(where_, *args):  # the tree goes to another branch at the same commit right before the move
            if args[:1] == ("update-ref",) and not done:
                done.append(1)
                git(self.top, "checkout", "-q", "-b", "elsewhere")
            return real(where_, *args)
        with mock.patch.object(dc, "git_bytes", switch):
            code, lines = dc.merge_order(lane, self.home, False)
        self.assertEqual(6, code, lines)
        self.assertIn(f"branch {self.main} moved to it", lines[-1])
        self.assertIn("the current tree is on elsewhere", lines[-1])
        self.assertIn("index", lines[-1])
        self.assertEqual(base, self.head(rev="elsewhere"))
        self.assertFalse(self.records.exists())

    def test_a_copy_of_the_order_elsewhere_is_refused(self):  # U6 (V M3)
        path, lane, where = self.closed()
        copy = self.top / "copies" / lane.name
        copy.parent.mkdir()
        shutil.copy(lane, copy)
        self.refused(copy, "the order file given is not other-order.md in its area folder")

    def test_an_untracked_file_on_a_parent_path_is_refused_at_the_preview(self):  # U7 (V M4)
        path, lane, where = self.widened_lane({"dir/file.txt": "f\n"}, ["scripts/y.py", "dir/"])
        (self.top / "dir").write_text("the user's\n", encoding="utf-8")
        proc = self.merge_run(lane, "--dry-run")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("merge: the merge would overwrite 1 paths git does not track here: dir", proc.stdout)

    def test_a_marker_without_its_order_is_refused(self):  # U8 (V M6)
        path, lane, where = self.closed()
        self.edit_json(self.marker("other"), lambda d: d.pop("order"))
        self.refused(lane, "the closed marker of other names another order, or none")

    def closed_twice_ready(self):
        """other sealed with its registry row there at both of its closes (O12), committed and closed once.
        (other order path, other worktree)."""
        where = self.lane_tree()
        text = self.lane_text("other", "`scripts/y.py`")
        self.assertIn("→ 0행", text)
        lane = self.dispatch("other", text.replace("→ 0행", "→ 1행"))
        self.put(where, {"scripts/y.py": "y = 5\n"})
        with self.registry.open("a", encoding="utf-8") as fh:
            fh.write("| other | Completed 2026-01-01 10:00 | done |\n")
        self.finish("other", lane)
        return lane, where

    def test_an_old_marker_keeps_its_file_time_as_the_first_close(self):  # U4, U8 (V M6)
        lane, where = self.closed_twice_ready()
        marker = self.marker("other")
        self.edit_json(marker, lambda d: d.pop("first_closed"))  # a marker written before first_closed
        then = time.time_ns() - 3600 * 10 ** 9
        os.utime(marker, ns=(then, then))
        self.closes(lane, "--judged", "C8")
        self.assertEqual(then, json.loads(marker.read_text(encoding="utf-8"))["first_closed"])

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads a file of mode 0")
    def test_a_marker_that_cannot_be_read_masks_nothing(self):  # U4 (V H5)
        path, lane, where = self.closed()
        marker = self.marker("other")
        first = json.loads(marker.read_text(encoding="utf-8"))["first_closed"]
        later = first + 3600 * 10 ** 9  # closed again since: the file's time is after an order sealed in between
        os.utime(marker, ns=(later, later))
        dc = self.engine()
        self.assertFalse(dc.masks(self.seals, "other", first + 1))
        marker.chmod(0)
        self.addCleanup(marker.chmod, 0o644)
        self.assertFalse(dc.masks(self.seals, "other", first + 1))
        notes = []
        self.assertFalse(dc.masks(self.seals, "other", first + 1, notes))
        self.assertEqual(["close: main to sort: the closed marker of other cannot be read; it masks no other order's "
                          "lines"], notes)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads a file of mode 0")
    def test_a_close_made_again_over_a_marker_that_cannot_be_read_masks_nothing(self):  # U4 (V H5)
        lane, where = self.closed_twice_ready()
        marker = self.marker("other")
        marker.chmod(0)
        out = self.closes(lane, "--judged", "C8")
        self.assertIn("close: main to sort: the closed marker of other cannot be read; its first close time is "
                      "unknown, so it masks no other order's lines", out)
        self.assertEqual(0, json.loads(marker.read_text(encoding="utf-8"))["first_closed"])


class FailedRecloseTests(MergeCase):
    """dispatchfix fix pass 2: a close of a closed order undoes its closed marker before it reads the order file, and
    only a close that passes writes one that counts, so a close that did not pass, whatever stopped it, holds the
    merge and the Completed row until the order closes again."""

    FAILED = ("the last closing check of other did not pass after its closed marker was written; fix what it named "
              "and close it again")

    def rerun(self):
        """`other` closed with a row C2 that runs ../row.py, an empty script outside every tree. Its order path."""
        def build():
            where = self.lane_tree()
            (self.tmp / "row.py").write_text("", encoding="utf-8")
            text = self.lane_text("other", "`scripts/y.py`")
            self.assertIn("`test -f ../wt-other/scripts/x.py`", text)
            lane = self.dispatch("other", text.replace("`test -f ../wt-other/scripts/x.py`",
                                                       "`python ../row.py ../wt-other`"))
            self.put(where, {"scripts/y.py": "y = 5\n"})
            self.finish("other", lane)
            return lane
        return self.stage("rerun", build)

    def data(self):
        return json.loads(self.marker("other").read_text(encoding="utf-8"))

    def completed(self):
        """`records add ... other Completed` on the registry of the area."""
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        return subprocess.run([sys.executable, str(SCRIPT.parent / "records.py"), "add", str(self.top), "engine",
                               "other", "Completed", "x"], capture_output=True, text=True, encoding="utf-8", env=env,
                              timeout=60)

    def held(self, lane):
        """Neither the merge nor the Completed row is taken, each with its reason."""
        self.refused(lane, self.FAILED)
        dry = self.merge_run(lane, "--dry-run")
        self.assertEqual((6, f"merge: {self.FAILED}\n"), (dry.returncode, dry.stdout))
        row = self.completed()
        self.assertEqual((6, f"records: other: {self.FAILED} (Active and Superseded rows are taken)\n"),
                         (row.returncode, row.stderr))
        self.assertNotIn("| other |", self.registry.read_text(encoding="utf-8"))

    def test_a_reclose_that_does_not_pass_holds_the_merge_and_the_completed_row(self):  # G5 (a)
        lane, row = self.area / "other-order.md", self.tmp / "row.py"
        layer = self.top / ".claude" / "devenv.local.md"
        for label, path, change, code, line in (
                ("a closing row fails", row, lambda b: b"raise SystemExit(1)\n", 6, "C2 · run · FAIL"),
                ("no header form", lane, lambda b: b.replace(" · 단계: 구현".encode(), b"", 1), 6, "header line must be"),
                ("an area without a folder", lane, lambda b: b.replace(b"engine", b"nowhere", 1), 6, "does not exist"),
                ("another area that is there", lane, lambda b: b.replace(b"engine", b"else", 1), 6,
                 f"close: seal of other belongs to {self.area}"),
                ("bytes that are not UTF-8", lane, lambda b: b + b"\xff\n", 3, "order: cannot read"),
                ("no order file", lane, None, 3, "order: cannot read"),
                ("a records_root that does not resolve", layer,
                 lambda b: b.replace(b"records_root: .improve", b"records_root: .git/x"), 3, "does not resolve"),
                ("killed while a row runs", row, lambda b: b"import os\nos.kill(os.getppid(), 9)\n", -9, "")):
            with self.subTest(label=label):
                self.assertEqual(lane, self.rerun())
                (self.top / ".improve" / "else").mkdir()
                first, kept = self.data(), path.read_bytes()
                if change is None:
                    path.unlink()
                else:
                    self.assertNotEqual(kept, change(kept))
                    path.write_bytes(change(kept))
                proc = self.close(lane, "--judged", "C8")
                self.assertEqual(code, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn(line, proc.stdout)
                self.assertNotEqual(0, self.merge_run(lane).returncode)
                self.assertNotEqual(0, self.completed().returncode)
                path.write_bytes(kept)  # as it was, and not closed again yet
                undone = self.data()
                self.assertRegex(undone.pop("undone"), r"\A\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\Z")
                self.assertEqual(first, undone)
                self.held(lane)
                self.closes(lane, "--judged", "C8")
                self.assertEqual((set(first), first["first_closed"]), (set(self.data()), self.data()["first_closed"]))
                (self.area / "_tech-debt.md").write_text("# debt\n\n## Resolved\n", encoding="utf-8")  # records.py's pair
                taken = self.completed()
                self.assertEqual(0, taken.returncode, taken.stdout + taken.stderr)
                self.merges(lane)

    def test_a_close_of_another_file_leaves_the_marker_as_it_is(self):  # G5 (b)
        path, lane, where = self.closed()
        text, before = lane.read_text(encoding="utf-8"), self.marker("other").read_bytes()
        other = self.top / ".improve" / "else"
        for label, area in (("its header as it is", "engine"), ("an area without a folder", "nowhere"),
                            ("the area it is in", "else")):
            with self.subTest(label=label):
                copy = self.order("other", text.replace("영역: engine", f"영역: {area}", 1), folder=other)
                self.refuses(copy)
                self.assertEqual(before, self.marker("other").read_bytes())
        copy.write_bytes(b"\xff")
        self.assertEqual(3, self.close(copy).returncode)
        self.refuses(self.order("plain", text))  # in the area folder, never sealed
        self.assertEqual(before, self.marker("other").read_bytes())
        self.assertEqual(["other.closed"], [p.name for p in self.seals.glob("*.closed")])
        self.merges(lane)

    def test_a_link_is_the_order_file_it_leads_to_and_the_one_it_stands_for(self):
        path, lane, where = self.closed()
        link = self.tmp / "link.md"
        link.symlink_to(lane)
        self.assertNotEqual(0, self.close(link, "--judged", "C8").returncode)
        self.held(lane)
        self.closes(lane, "--judged", "C8")
        kept = self.tmp / "kept.md"
        lane.rename(kept)
        lane.symlink_to(kept)  # a link in the order file's own place
        self.refuses(lane, "order is not in its area folder")
        lane.unlink()
        kept.rename(lane)
        self.held(lane)

    def test_a_reclose_only_a_reseal_can_mend_is_resealed_without_a_row(self):  # G5 (c)
        path, lane, where = self.closed()
        told = "other closed without a registry row"
        self.assertIn(told, self.run_check("audit", str(self.area)).stdout)
        lane.write_text(lane.read_text(encoding="utf-8").replace("목표: ", "목표: x ", 1), encoding="utf-8")
        self.refuses(lane, "other-order.md changed after dispatch")
        self.assertNotIn(told, self.run_check("audit", str(self.area)).stdout)
        proc = self.run_check("order", "--reseal", "a fix pass", str(lane))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.held(lane)
        self.put(where, {"scripts/y.py": "y = 6\n"})  # the fix pass: its one commit, and the return written again
        (self.area / "other-return.md").write_text(RETURN, encoding="utf-8")
        self.closes(lane, "--judged", "C8")
        self.assertIn(told, self.run_check("audit", str(self.area)).stdout)
        self.merges(lane)

    def test_a_dry_run_leaves_the_marker_as_it_is(self):  # G5 (d)
        path, lane, where = self.closed()
        before = self.marker("other").read_bytes()
        self.assertEqual(6, self.close(lane, "--dry-run").returncode)
        self.assertEqual(0, self.close(lane, "--dry-run", "--judged", "C8").returncode)
        self.assertEqual(before, self.marker("other").read_bytes())
        self.merges(lane)

    def test_an_older_marker_counts_and_masks_as_before_a_failed_reclose(self):  # G5 (e)
        path, lane, where = self.closed()
        marker, at = self.marker("other"), 1767225605 * 10 ** 9  # 2026-01-01T00:00:05Z
        self.edit_json(marker, lambda d: d.pop("first_closed"))
        os.utime(marker, ns=(at, at))
        self.assertEqual(0, self.merge_run(lane, "--dry-run").returncode)
        masks = self.engine().masks
        self.assertEqual([True, False], [masks(self.seals, "other", at + n) for n in (-1, 0)])
        self.refuses(lane, "C8 · 판단 · FAIL", flags=())
        self.assertEqual(at, self.data()["first_closed"])
        self.assertEqual([True, False], [masks(self.seals, "other", at + n) for n in (-1, 0)])
        self.held(lane)
        self.edit_json(marker, lambda d: (d.pop("undone"), d.update(first_closed="soon")))
        self.assertEqual(0, self.merge_run(lane, "--dry-run").returncode)
        self.refuses(lane, "C8 · 판단 · FAIL", flags=())
        self.assertEqual("soon", self.data()["first_closed"])  # no time first_close reads, and so it stays
        self.held(lane)

    def test_an_abandoned_marker_and_one_that_cannot_be_read_stay(self):  # G5 (f)
        for label, change, why in (("abandoned", lambda d: d.update(abandoned=True), "other was abandoned"),
                                   ("unreadable", None, "the closed marker of other names another order, or none")):
            with self.subTest(label=label):
                path, lane, where = self.closed()
                if change:
                    self.edit_json(self.marker("other"), change)
                else:
                    self.marker("other").write_text("{", encoding="utf-8")
                before = self.marker("other").read_bytes()
                self.refuses(lane, "C8 · 판단 · FAIL", flags=())
                self.assertEqual(before, self.marker("other").read_bytes())
                self.refused(lane, why)
        self.closed()
        self.edit_json(self.marker("other"), lambda d: d.update(abandoned=True, undone="2026-01-01T00:00:00Z"))
        self.refused(lane, "other was abandoned")
        self.assertIn("write its row as Superseded", self.completed().stderr)

    def test_a_first_close_that_fails_writes_no_marker(self):  # G5 (g)
        path, lane, where = self.opened()
        self.refuses(lane, "C5 · verdict · FAIL")
        self.assertFalse(self.marker("other").exists())
        self.assertTrue((self.seals / "other.close-fail").exists())

    def test_a_marker_that_cannot_be_undone_stops_the_close(self):  # G5 (h)
        path, lane, where = self.closed()
        dc, before, out = self.engine(), self.marker("other").read_bytes(), io.StringIO()
        with mock.patch.object(dc, "write_json", side_effect=PermissionError("no")), \
                mock.patch.object(dc, "run_command") as run, contextlib.redirect_stdout(out):
            code = dc.main(["close", "--home", str(self.home), "--judged", "C8", str(lane)])
        self.assertEqual((3, f"close: cannot undo the closed marker {self.marker('other')} (PermissionError); nothing "
                             f"was checked\n"), (code, out.getvalue()))
        run.assert_not_called()
        self.assertEqual(before, self.marker("other").read_bytes())


class CloseMergeRecordTests(MergeCase):
    """mergerec 2.4, 2.5: the close confirms on its own the X2 lines an engine merge brought (the merge records of
    `dispatch merge`), and a closed order masks with the write list its close checked (K3)."""

    def test_an_engine_merge_closes_without_sorted(self):  # the clean input: A1 to A3, K4
        path, lane, where = self.merged()
        merge = self.head()
        out = self.closes(path, "--judged", "C8")
        for rest in self.lines():
            self.assertIn(f"close: CONFIRMED (auto: engine merge {merge[:12]} of other): {rest}", out)
        self.assertNotIn("close: main to sort: auto:", out)
        self.assertIn("close: other open order other: branch feat/other moved", out)
        marker = json.loads(self.marker().read_text(encoding="utf-8"))
        self.assertEqual(([], []), (marker["sorted"], marker["confirmed"]))
        self.assertEqual([{"key": ".:scripts/y.py", "line": f"close: {self.lines()[1]}", "merge": merge},
                          {"key": self.main, "line": f"close: {self.lines()[0]}", "merge": merge}], marker["auto"])

    def test_a_merge_by_hand_fails_as_before(self):  # no record: the lines and the exit code of before
        path, lane, where = self.closed()
        git(self.top, "merge", "--no-ff", "-q", "-m", "merge other", "feat/other")
        self.work()
        self.review()
        out = self.failed(path, *self.lines())
        self.assertNotIn("auto", out)
        self.assertEqual(sorted(f"close: {r}" for r in self.lines()),
                         sorted(ln for ln in out.splitlines() if ln.endswith("outside the write list")))

    def test_a_closed_order_not_merged_masks_as_before(self):  # 2.4: what does not change
        path, lane, where = self.closed()
        self.work()
        self.review()
        out = self.closes(path, "--judged", "C8")
        self.assertIn("close: other open order other: branch feat/other moved", out)
        self.assertNotIn("auto", out)

    def test_a_commit_after_the_engine_merge_confirms_nothing(self):  # A1: every commit of the way, A6
        path, lane, where = self.merged()
        (self.top / "scripts" / "x.py").write_text("x = 7\n", encoding="utf-8")
        self.commit(self.top, "direct")
        out = self.failed(path, *self.lines(), ".: scripts/x.py changed outside the write list")
        self.assertIn(f"close: main to sort: auto: a tree of the write list is not confirmed (commit "
                      f"{self.head()[:12]} is not an engine merge)", out)

    def test_the_branch_the_tree_was_on_at_the_seal_decides(self):  # S1, A1
        for n, change in enumerate((lambda t: t.pop("on"), lambda t: t.update(on=None),
                                    lambda t: t.update(on="feat/x"))):
            with self.subTest(n=n):
                path, lane, where = self.merged()
                self.edit_json(self.seals / "demo.json", lambda d: change(d["entries"][0]["trees"]["."]))
                self.failed(path, *self.lines())
        path, lane, where = self.merged()
        git(self.top, "checkout", "-q", "--detach")
        self.failed(path, *self.lines())

    def test_a_record_counts_only_as_written_for_the_merge(self):  # A1, 2.4: the records the close may use
        path, lane, where = self.merged()
        row = self.saved()[0]
        cases = {"merge": self.head(rev="feat/x"), "base": row["tip"], "tip": row["base"], "into": "feat/x",
                 "tree": str(self.wt), "common": str(self.tmp / "elsewhere" / ".git"), "made_ns": 1,
                 "order": "nobody"}
        for key, value in cases.items():
            with self.subTest(key=key):
                path, lane, where = self.merged()
                self.save([dict(row, **{key: value})])
                self.failed(path, *self.lines())
        path, lane, where = self.merged()
        self.edit_json(self.marker("other"), lambda d: d.update(abandoned=True))
        self.failed(path, *self.lines())

    def test_a_path_line_needs_the_record_and_no_status_at_the_seal_or_now(self):  # A3
        def record(rows):
            rows[0]["paths"] = ["scripts/z.py"]
            return rows
        cases = (lambda: self.save(record(self.saved())),
                 lambda: (self.top / "scripts" / "y.py").write_text("y = 8\n", encoding="utf-8"),
                 lambda: self.edit_json(self.seals / "demo.json", lambda d: d["entries"][0]["trees"]["."].update(
                     status={"scripts/y.py": None})),
                 lambda: self.edit_json(self.seals / "demo.json", lambda d: d["entries"][0]["trees"]["."].update(
                     status=None)))
        for n, change in enumerate(cases):
            with self.subTest(n=n):
                path, lane, where = self.merged()
                change()
                out = self.failed(path, self.lines()[1])
                self.assertTrue(self.auto(out, self.lines()[0]), out)

    def test_an_engine_merge_into_a_branch_of_this_order_is_not_confirmed(self):  # A1, A2
        where = self.lane_tree()
        path = self.dispatch(text=self.text().replace(" ; (엔진 저장소 안)", " · 브랜치 `feat/x`(커밋 1개) ; (엔진 저장소 안)"))
        lane = self.dispatch("other", self.lane_text("other", "`scripts/y.py`"))
        self.put(where, {"scripts/y.py": "y = 5\n"})
        self.finish("other", lane)
        self.merges(lane, cwd=self.wt)
        self.work()
        self.review()
        self.failed(path, "../wt: scripts/y.py changed outside the write list",
                    "branch feat/x moved 1 commits (1 merges), write list says 1 (0 merges)")

    def test_names_the_close_cannot_match_are_not_confirmed(self):  # A5, G8 (Y H8: a submodule pointer)
        path, lane, where = self.closed()
        names = ["docs/ok.md", "docs/a\\b.md", "docs/a\nb.md", "docs/a\tb.md", f"docs/a{FFFD}.md", "docs/a.md "]
        self.side_merge({name: "n\n" for name in names}, gitlinks=["docs/sub"])
        self.work()
        self.review()
        out = self.failed(path, ".: docs/a\\b.md changed outside the write list",
                          ".: docs/a\\nb.md changed outside the write list",
                          ".: docs/a\\tb.md changed outside the write list",
                          f".: docs/a{FFFD}.md changed outside the write list",
                          ".: docs/a.md  changed outside the write list",  # F6: a space at the end of the name
                          ".: docs/sub changed outside the write list")  # G8: a submodule pointer
        for rest in (self.lines()[0], ".: docs/ok.md changed outside the write list"):
            self.assertTrue(self.auto(out, rest), out)

    def test_a_closed_order_masks_with_the_write_list_its_close_checked(self):  # 2.5, K3
        path, lane, where = self.closed()
        with self.registry.open("a", encoding="utf-8") as fh:  # O12: a closed order has its registry row
            fh.write("| other | Completed 2026-01-01 10:00 | done |\n")
        lane.write_text(lane.read_text(encoding="utf-8").replace(
            " ; (엔진 저장소 안)", " ; (worktree `../wt` 안) `scripts/y.py` ; (엔진 저장소 안)"), encoding="utf-8")
        proc = self.run_check("order", "--reseal", "the write list grew after the close", str(lane))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.work()
        self.review()
        (self.wt / "scripts" / "y.py").write_text("y = 3\n", encoding="utf-8")
        self.failed(path, "../wt: scripts/y.py changed outside the write list")
        self.edit_json(self.marker("other"), lambda d: d.pop("list"))  # a marker from before: the seal's text
        self.assertIn("close: other open order other: ../wt: scripts/y.py", self.closes(path, "--judged", "C8"))

    def test_branches_hold_what_the_close_checked(self):  # K0, K2
        git(self.top, "branch", "feat/gone")
        text = self.text().replace(" ; (엔진 저장소 안)", " · 브랜치 `feat/x`(커밋 1개) · 브랜치 `feat/gone`(커밋 1개) ; (엔진 저장소 안)")
        path = self.dispatch(text=text)
        git(self.top, "branch", "-D", "feat/gone")
        self.work()
        self.put(self.wt, {"notes.txt": "sorted\n", "scripts/y.py": "y = 4\n"}, "x")
        self.review()
        with path.open("a", encoding="utf-8") as fh:
            fh.write("\n## 발주 뒤 변경\n\n- 쓰기 목록 확대: (worktree `../wt` 안) `scripts/y.py`\n")
        checked = self.head(rev="feat/x")  # U2: a row that moves it fails the close (test_a_row_that_commits_...)
        self.closes(path, "--judged", "C8", "--order-amended", "--sorted", "feat/gone,../wt:notes.txt", "--reason",
                    "the branch was removed, the note is the user's")
        marker = json.loads(self.marker().read_text(encoding="utf-8"))
        self.assertEqual({"feat/x": {"tip": checked, "tree": str(self.wt),
                                     "paths": ["scripts/x.py", "tests/", "scripts/y.py"]},
                          "feat/gone": {"tip": None, "tree": None, "paths": []}}, marker["branches"])
        self.assertEqual([["../wt", ["`scripts/x.py`", "`tests/`(시험 폴더)", "브랜치 `feat/x`(커밋 1개)",
                                     "브랜치 `feat/gone`(커밋 1개)"]], [".", ["`.improve/engine/demo-return.md`"]]],
                         marker["list"])  # K3: the sealed write list, the widening left out

    def test_a_head_that_moves_during_the_close_takes_the_confirmations_back(self):  # A1: HEAD read again at the end
        path, lane, where = self.rowed()
        self.move("g('commit', '-q', '--allow-empty', '-m', 'row')")
        dry = self.close(path, "--judged", "C8", "--dry-run")  # no row runs: HEAD stays
        self.assertEqual(0, dry.returncode, dry.stdout + dry.stderr)
        for rest in self.lines():
            self.assertTrue(self.auto(dry.stdout, rest), dry.stdout)
        self.failed(path, *self.lines(), rows=True)

    # fix pass 1 (F1 to F9): what the first review (R) and the cross review (X) found
    def test_a_branch_switch_during_the_close_takes_the_confirmations_back(self):  # F4 (X H4)
        moves = (("main = g('branch', '--show-current')", "g('checkout', '-q', '-b', 'side')",  # HEAD stays at M
                  "g('branch', '-f', main, g('commit-tree', 'HEAD^{tree}', '-p', 'HEAD', '-m', 'row'))"),
                 ("g('checkout', '-q', '-b', 'side')",))  # only the branch the tree is on changes
        for n, steps in enumerate(moves):
            with self.subTest(n=n):
                path, lane, where = self.rowed()
                self.move(*steps)
                self.failed(path, *self.lines(), rows=True)

    def test_a_branch_tip_read_apart_from_head_is_not_confirmed(self):  # F3: the move ends where A1's way ends
        path, lane, where = self.merged()
        dc = self.engine()
        other = git(self.top, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "elsewhere").stdout.strip()
        real = dc.branches

        def apart(top):  # the branch map read when the branch is at another commit than the HEAD X2 read
            found = real(top)
            return dict(found, **{self.main: other}) if found else found
        with mock.patch.object(dc, "branches", apart):
            code, lines = dc.close(path, self.home, {"C8"}, False, 60, dry=True)
        self.assertEqual(6, code, lines)
        self.assertIn(f"close: {self.lines()[0]}", lines)
        self.assertTrue(self.auto("\n".join(lines), self.lines()[1]), lines)

    def test_a_path_rewritten_during_the_close_is_taken_back(self):  # F4 (X H5)
        path, lane, where = self.rowed()
        self.move("open('scripts/y.py', 'w').write('y = 9\\n')")
        out = self.failed(path, self.lines()[1], rows=True)
        self.assertTrue(self.auto(out, self.lines()[0]), out)

    def test_a_sealed_branch_value_that_is_not_the_tree_head_confirms_nothing(self):  # F3 (X H3)
        path, lane, where = self.merged()
        sealed = self.head(rev="HEAD^1")
        moved = git(self.top, "commit-tree", f"{sealed}^{{tree}}", "-p", sealed, "-m", "u").stdout.strip()
        self.edit_json(self.seals / "demo.json", lambda d: d["entries"][0]["branches"].update({self.main: moved}))
        self.failed(path, *self.lines())

    def test_an_ordinary_commit_between_two_recorded_merges_confirms_nothing(self):  # F8 (X M2)
        path, lane, where = self.merged()
        (self.top / "scripts" / "x.py").write_text("x = 7\n", encoding="utf-8")
        self.commit(self.top, "between the merges")
        between = self.head()
        git(self.top, "checkout", "-q", "-b", "side")
        self.put(self.top, {"docs/s.md": "s\n"}, "side")
        git(self.top, "checkout", "-q", self.main)
        git(self.top, "merge", "--no-ff", "-q", "-m", "merge side", "side")
        git(self.top, "branch", "-q", "-d", "side")
        first = self.saved()[0]
        self.save([first, dict(first, merge=self.head(), base=between, tip=self.head(rev="HEAD^2"),
                               paths=["docs/s.md"], made_ns=time.time_ns())])
        self.failed(path, *self.lines(), ".: docs/s.md changed outside the write list",
                    ".: scripts/x.py changed outside the write list")

    def test_a_record_without_its_done_line_is_not_used(self):  # F5 (X H6)
        path, lane, where = self.closed()
        dc = self.engine()

        def fails(fd):
            raise OSError("fsync")
        with mock.patch.object(dc.os, "fsync", fails):  # the record line is written, the disk refuses it
            code, lines = dc.merge_order(lane, self.home, False)
        self.assertEqual(3, code, lines)
        self.work()
        self.review()
        self.failed(path, *self.lines())
        path, lane, where = self.merged()
        line = self.records.read_text(encoding="utf-8").splitlines()[0]
        self.records.write_text(line + "\n", encoding="utf-8")  # the record without its done line
        out = self.failed(path, *self.lines())
        self.assertIn("close: main to sort: auto: 1 merge record lines not read", out)

    def test_a_record_line_nested_too_deep_is_one_line_not_read(self):  # F7 (X H10)
        path, lane, where = self.merged()
        with self.records.open("a", encoding="utf-8") as fh:
            fh.write("[" * 100000 + "]" * 100000 + "\n")
        out = self.closes(path, "--judged", "C8")
        for rest in self.lines():
            self.assertTrue(self.auto(out, rest), out)
        self.assertIn("close: main to sort: auto: 1 merge record lines not read", out)

    def sealed_on(self, branch, back=False):
        """demo sealed with the toplevel on `branch` (made at its HEAD), the lane of other closed and merged into the
        branch the toplevel is on then (`back`: the first branch again, at the same commit), demo worked and
        reviewed. (demo order path, other worktree)."""
        git(self.top, "checkout", "-q", "-b", branch)
        where = self.lane_tree()
        path = self.dispatch()
        if back:
            git(self.top, "checkout", "-q", self.main)
        lane = self.dispatch("other", self.lane_text("other", "`scripts/y.py`"))
        self.put(where, {"scripts/y.py": "y = 5\n"})
        self.finish("other", lane)
        self.merges(lane)
        self.work()
        self.review()
        return path, where

    def test_a_branch_name_with_a_replacement_character_is_not_confirmed(self):  # F8 (R M3), A2, A5
        name = f"ma{FFFD}in"
        path, lane, where = self.merged()  # as if the tree had been on that branch since the seal
        git(self.top, "checkout", "-q", "-b", name)
        sealed = self.head(rev="HEAD^1")

        def on(d):
            d["entries"][0]["trees"]["."]["on"] = name
            d["entries"][0]["branches"][name] = sealed
        self.edit_json(self.seals / "demo.json", on)
        self.save([dict(self.saved()[0], into=name)])
        self.failed(path, f"branch {name} moved outside the write list", self.lines()[1])

    def test_a_sealed_branch_name_is_read_whole(self):  # F6 (X H8)
        path, where = self.sealed_on(f"{self.main} ", back=True)
        self.failed(path, *self.lines())

    def test_a_path_name_git_log_reads_lossily_confirms_no_path(self):  # F6 (X H9), G7 (Y H6)
        for name in ("docs/s.md\n", "\n"):  # a name that collapses into docs/s.md, a name of a line feed alone
            with self.subTest(name=name):
                path, lane, where = self.closed()
                self.side_merge({"docs/s.md": "s\n", name: "added and removed again\n"}, removed=[name])
                self.work()
                self.review()
                out = self.failed(path, ".: docs/s.md changed outside the write list")
                self.assertTrue(self.auto(out, self.lines()[0]), out)

    # fix pass 2 (G1 to G11): what the second judgement (J) and the cross review's second round (Y) found
    def test_the_lane_worktree_made_after_this_seal_is_confirmed(self):  # G1 (J M1)
        path, lane, where = self.late()
        line = f"worktree {where} is new outside the write list"
        out = self.closes(path, "--judged", "C8")
        for rest in (*self.lines(), line):
            self.assertTrue(self.auto(out, rest), out)
        for change in (lambda: (where / "scratch.txt").write_text("x\n", encoding="utf-8"),  # not clean
                       lambda: self.put(where, {"scripts/y.py": "y = 6\n"}, "after the merge")):  # not at the tip
            with self.subTest(change=change):
                path, lane, where = self.late()
                change()
                out = self.failed(path, line)
                self.assertTrue(self.auto(out, self.lines()[0]), out)
        path, lane, where = self.late()  # another clean checkout of the merged tip is not the marker's tree
        copy = self.tmp / "wt-copy"
        git(self.top, "worktree", "add", "-q", "--detach", str(copy), "feat/other")
        out = self.failed(path, f"worktree {copy} is new outside the write list")
        self.assertTrue(self.auto(out, line), out)

    def test_a_lane_worktree_changed_during_the_close_is_taken_back(self):  # G1: read again at the end
        def swap(dc, after):
            real = dc.status_paths

            def dirtying(where, *rest, **options):
                if after() and Path(where) == self.tmp / "wt-other" and not done:
                    done.append(1)
                    (self.tmp / "wt-other" / "scratch.txt").write_text("x\n", encoding="utf-8")
                return real(where, *rest, **options)
            return mock.patch.object(dc, "status_paths", dirtying)
        done = []
        code, lines = self.at_the_end(swap, self.late)
        self.assertTrue(done)
        self.assertEqual(6, code, lines)
        self.assertIn(f"close: worktree {self.tmp / 'wt-other'} is new outside the write list", lines)

    def test_a_checkout_that_is_not_the_registered_worktree_is_no_tree_of_the_marker(self):  # G4 (Y H3)
        path, lane, where = self.opened()
        tip, clone = self.head(where), self.tmp / "wt-clone"
        git(self.tmp, "clone", "-q", str(self.top), str(clone))
        git(clone, "checkout", "-q", "-b", "feat/other", tip)
        shutil.move(str(where), str(self.tmp / "wt-away"))  # the registration stays, another checkout takes the path
        shutil.move(str(clone), str(where))
        self.finish("other", lane)
        self.assertIsNone(json.loads(self.marker("other").read_text(encoding="utf-8"))["branches"]["feat/other"]["tree"])

    def test_a_branch_whose_name_holds_a_line_separator_is_its_own_branch(self):  # G5 (Y H9)
        path, lane, where = self.merged()
        git(self.top, "branch", "z " + self.main)
        self.failed(path, f"branch z {self.main} is new outside the write list")  # branch lines print names raw

    def at_the_end(self, swap, stage=None):
        """demo's dry close in this process, the merged state (or `stage()`'s), `swap(dc, after)` patching the engine
        where `after()` says whether the rows ran (the end check runs after them). (exit code, lines)."""
        path, lane, where = (stage or self.merged)()
        dc = self.engine()
        ran, real = [], dc.close_rows

        def rows(*args, **kwargs):
            out = real(*args, **kwargs)
            ran.append(1)
            return out
        with mock.patch.object(dc, "close_rows", rows), swap(dc, lambda: bool(ran)):
            return dc.close(path, self.home, {"C8"}, False, 60, dry=True)

    def test_a_commit_during_the_last_status_read_takes_the_confirmations_back(self):  # G6 (Y H5)
        def swap(dc, after):
            real = dc.status_paths

            def committing(where, *rest, **options):
                if after() and not done:
                    done.append(1)
                    git(self.top, "commit", "-q", "--allow-empty", "-m", "during the status read")
                return real(where, *rest, **options)
            return mock.patch.object(dc, "status_paths", committing)
        done = []
        code, lines = self.at_the_end(swap)
        self.assertTrue(done)
        self.assertEqual(6, code, lines)
        self.assertIn(f"close: {self.lines()[0]}", lines)

    def test_a_branch_tip_that_cannot_be_read_at_the_end_takes_the_confirmations_back(self):  # G11 (Y M2)
        def swap(dc, after):
            real = dc.git_out

            def unread(where, *args):
                if after() and args == ("show-ref", "--verify", "--hash", f"refs/heads/{self.main}"):  # Q5's read
                    return None
                return real(where, *args)
            return mock.patch.object(dc, "git_out", unread)
        code, lines = self.at_the_end(swap)
        self.assertEqual(6, code, lines)
        self.assertIn(f"close: {self.lines()[0]}", lines)

    def test_a_name_of_a_carriage_return_alone_reads_as_before(self):  # G7 (Y H7): no merge record at all
        path = self.dispatch(text=self.text().replace(" ; (엔진 저장소 안)", " · 브랜치 `feat/x`(커밋 1개) ; (엔진 저장소 안)"))
        self.work()
        (self.wt / "\r").write_text("a name of a carriage return\n", encoding="utf-8")
        git(self.wt, "add", "\r")
        self.commit(self.wt, "a name")
        self.review()
        self.closes(path, "--judged", "C8")

    # fix pass 3 (Q1 to Q7): what the cross review's third round (Z) found within the scope of blueprint section 7
    def test_a_lane_line_leans_on_its_target_tree_to_the_end(self):  # Q1 (Z H1)
        path, lane, where = self.late_rowed()
        self.move("g('commit', '-q', '--allow-empty', '-m', 'the target moves during the close')")
        line = f"close: worktree {where} is new outside the write list"
        out = self.refuses(path, line, flags=("--judged", "C8", "--sorted", f"{self.main},.:scripts/y.py",
                                              "--reason", "the target lines sorted by hand"))
        self.assertFalse(self.auto(out, line[len("close: "):]), out)

    def test_a_lane_line_whose_target_lines_were_sorted_is_still_confirmed(self):  # Q1: the target read on its own
        path, lane, where = self.late()
        rest = f"worktree {where} is new outside the write list"
        out = self.closes(path, "--judged", "C8", "--sorted", f"{self.main},.:scripts/y.py", "--reason",
                          "the target lines sorted by hand")
        self.assertTrue(self.auto(out, rest), out)

    def test_a_foreign_checkout_at_the_lane_path_is_not_the_lane(self):  # Q2 (Z H2)
        path, lane, where = self.late()
        clone = self.clone_at(where, self.head(rev="feat/other"))
        shutil.move(str(where), str(self.tmp / "wt-away"))
        shutil.move(str(clone), str(where))
        out = self.failed(path, f"worktree {where} is new outside the write list")
        self.assertTrue(self.auto(out, self.lines()[0]), out)

    def test_a_foreign_checkout_put_at_the_lane_path_during_the_close_is_not_the_lane(self):  # Q2: the end read
        done, lane_tree, clones = [], self.tmp / "wt-other", []

        def stage():
            found = self.late()
            clones.append(self.clone_at(lane_tree, self.head(rev="feat/other")))
            return found

        def swap(dc, after):
            real = dc.status_paths

            def moving(where_, *rest, **options):  # after the rows, a clean clone takes the lane's place
                if after() and not done:
                    done.append(1)
                    shutil.move(str(lane_tree), str(self.tmp / "wt-away"))
                    shutil.move(str(clones[0]), str(lane_tree))
                return real(where_, *rest, **options)
            return mock.patch.object(dc, "status_paths", moving)
        code, lines = self.at_the_end(swap, stage)
        self.assertTrue(done)
        self.assertEqual(6, code, lines)
        self.assertIn(f"close: worktree {lane_tree} is new outside the write list", lines)

    def test_a_commit_during_the_lane_status_read_takes_every_confirmation_back(self):  # Q3 (Z H3)
        def swap(dc, after):
            real = dc.status_paths

            def committing(where_, *rest, **options):
                if after() and Path(where_) == self.tmp / "wt-other" and not done:
                    done.append(1)
                    git(self.top, "commit", "-q", "--allow-empty", "-m", "during the lane's status read")
                return real(where_, *rest, **options)
            return mock.patch.object(dc, "status_paths", committing)
        done = []
        code, lines = self.at_the_end(swap, self.late)
        self.assertTrue(done)
        self.assertEqual(6, code, lines)
        self.assertIn(f"close: {self.lines()[0]}", lines)

    # fix pass 5 (U1 to U8): what the cross review's fifth round (V) found within the scope of blueprint section 7
    def test_a_commit_during_the_close_fails_it_without_a_merge_record(self):  # U2 (V H2)
        path = self.ready()
        dc = self.engine()
        real, done = dc.git_bytes, []

        def committing(where_, *args):  # another session commits a path outside the write list before the log read
            if args[:1] == ("log",) and Path(where_).resolve() == self.wt.resolve() and not done:
                done.append(1)
                (self.wt / "docs").mkdir(exist_ok=True)
                (self.wt / "docs" / "u.md").write_text("u\n", encoding="utf-8")
                git(self.wt, "add", "docs/u.md")
                git(self.wt, "commit", "-q", "-m", "another session", "--", "docs/u.md")
            return real(where_, *args)
        with mock.patch.object(dc, "git_bytes", committing):
            code, lines = dc.close(path, self.home, {"C8"}, False, 60, dry=True)
        self.assertTrue(done)
        self.assertEqual(6, code, lines)
        self.assertTrue(any(ln.startswith("close: ../wt: HEAD moved during the close") for ln in lines), lines)

    def test_a_row_that_commits_fails_the_close(self):  # U2 (V H2): the real close, its rows run
        (self.wt / "tests" / "move.py").write_text(
            "import subprocess\nsubprocess.run(['git', '-C', '../wt', 'commit', '-q', '--allow-empty', '-m', 'row'], "
            "check=True)\n", encoding="utf-8")
        self.assertIn("`test -f ../wt/scripts/x.py`", self.text())
        path = self.dispatch(text=self.text().replace("`test -f ../wt/scripts/x.py`", "`python ../wt/tests/move.py`"))
        self.work()
        self.review()
        self.refuses(path, "close: ../wt: HEAD moved during the close")
        self.assertFalse(self.marker().exists())

    def test_a_submodule_lookup_that_fails_is_named(self):  # U8 (V M5)
        path, lane, where = self.merged()
        dc = self.engine()
        real = dc.git_bytes

        def unread(where_, *args):
            return None if args[:2] == ("--literal-pathspecs", "ls-tree") else real(where_, *args)
        with mock.patch.object(dc, "git_bytes", unread):
            code, lines = dc.close(path, self.home, {"C8"}, False, 60, dry=True)
        out = "\n".join(lines)
        self.assertEqual(6, code, out)
        self.assertIn(f"close: {self.lines()[1]}", lines)
        self.assertIn("close: main to sort: auto: .: scripts/y.py: whether it is a submodule pointer cannot be read "
                      "(git ls-tree failed); its line is not confirmed", lines)
        self.assertTrue(self.auto(out, self.lines()[0]), out)


if __name__ == "__main__":
    unittest.main()
