"""Tests for the second comparison of a resealed order: `dispatch close` compares the lane's worktree with the baseline
(the last reseal), as before, and with the first seal too, so a path outside the write list that changed before a
reseal fails by name (before_reseal of scripts/dispatch_check.py).

The names K<n>, R<n>, X<n>, H<n>, L<n>, E<n>, O<n>, N<n> and G<n> are the scenarios of the design memo and its reviews.
The cases build on FixCase of tests/test_closefix.py: `demo` writes scripts/x.py and tests/ in `../wt` with one commit
on the branch item `feat/x`, so scripts/y.py is outside its write list. Every case asks for two answers: the one of
before (`before`: the same close, dry, without the second comparison) and the one of now. `stops` holds that the close
passed before and fails now with exactly the lines given, `goes` that it passes both times and `still` that it failed
before; all three hold that each failure line of before is there now.
"""
import json
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_closefix as fix  # noqa: E402  the sandbox helpers; its test classes are not imported
from test_dispatch_check import RETURN, SCRIPT, git  # noqa: E402

JUDGED = fix.JUDGED
SORTED = fix.SORTED
ON_X = " · 브랜치 `feat/x`(커밋 1개)"
X_ITEM = "`scripts/x.py`"
C1 = "- C1 · run: `git -C ../wt branch --show-current` → `feat/x`"
ANY_BRANCH = "- C1 · run: `test -d ../wt/scripts` → exit 0"
LATE = "changed outside the write list before the last reseal"
Y_LATE = f"close: ../wt: scripts/y.py {LATE}"
UNREAD = ("close: ../wt: cannot be checked (git cannot compare it with the first seal): close it again; when it says "
          "so again, the commit of that seal is gone: run its closure rows by hand, merge it by hand once they pass "
          "and give the order up with `dispatch close <order> --abandon --reason <text>`")
OWN_WAY = "put it in the write list, or back as it was with a commit"
NO_FAILURE = re.compile(r"close: (?:main to sort|other open order|resealed|verdicts used|next|sorted key|CONFIRMED|PASS"
                        r"|FAIL|DRY-RUN)\b")
WITHOUT = """import importlib.util, sys
spec = importlib.util.spec_from_file_location("dispatch_check_before", sys.argv.pop(1))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.before_reseal = lambda *args, **kwargs: ([], [])
sys.exit(module.main())
"""
NO_ID = WITHOUT.replace("module.before_reseal = lambda *args, **kwargs: ([], [])",
                        "module.tree_id = lambda where: None")
ID_AT_THE_SECOND_READ = NO_ID.replace("lambda where: None", """(lambda real, seen: lambda where: real(where)
                  if where in seen else seen.add(where))(module.tree_id, set())""")


def failures(out):
    """The failure lines of a close: every `close:` line that is no note, and the rows that ran and failed."""
    return [ln for ln in out.splitlines() if (ln.startswith("close: ") and not NO_FAILURE.match(ln))
            or (" · FAIL · " in ln and not ln.endswith((fix.NOT_RUN, "not run: dry run")))]


class GapCase(fix.FixCase):
    item = "feat/x"  # the branch item the compared tree stands on

    def whole(self, line, way=OWN_WAY):
        """A line that ends in LATE with the next steps the close names after it: `way`, the reseal and what follows."""
        found = re.fullmatch(f"close: (.+?): (.+) {LATE}", line)
        if not found:
            return line
        step = (f"add the next commit on top (or confirm the branch with `--sorted {self.item} --reason <text>`), "
                if self.item else "")
        return (f"{line}: {way}, then run `dispatch order <order> --reseal <reason>`, {step}and have the lane write "
                f"its return again; or confirm the path with `--sorted {found[1]}:{found[2]} --reason <text>`")

    # --- the two answers
    def before(self, path, flags, code=WITHOUT):
        """What the close said before: the same engine without the second comparison (or as `code` patches it), in a
        dry run."""
        proc = subprocess.run([sys.executable, "-c", code, str(SCRIPT), "close", "--dry-run", *flags, str(path),
                               "--home", str(self.home)], capture_output=True, text=True, encoding="utf-8",
                              cwd=str(self.top), timeout=120)
        self.assertIn(proc.returncode, (0, 6), proc.stdout + proc.stderr)
        return proc

    def stops(self, path, *lines, flags=JUDGED):
        self.returned()
        old = self.before(path, flags)
        self.assertEqual((0, []), (old.returncode, failures(old.stdout)), old.stdout)
        out = self.refuses(path, flags=flags)
        self.assertEqual(sorted(map(self.whole, lines)), sorted(failures(out)), out)
        self.assertEqual(f"close: FAIL {len(lines)}", out.splitlines()[-1])
        self.assertFalse(self.marker().exists())
        return out

    def goes(self, path, *flags):
        self.returned()
        old = self.before(path, flags or JUDGED)
        self.assertEqual((0, []), (old.returncode, failures(old.stdout)), old.stdout)
        return self.closes(path, *(flags or JUDGED))

    def closes(self, path, *flags):
        """The close passes; the marker of demo is taken away again, so a case can go on from there."""
        out = super().closes(path, *flags)
        self.marker().unlink(missing_ok=True)
        return out

    def still(self, path, *lines, flags=JUDGED):
        """The close failed before too: each of its lines is there now, and so is each of `lines`."""
        self.returned()
        old = self.before(path, flags)
        self.assertEqual(6, old.returncode, old.stdout)
        out = self.refuses(path, flags=flags)
        wanted = (*failures(old.stdout), *map(self.whole, lines))
        self.assertEqual([], [ln for ln in wanted if ln not in out.splitlines()], out)
        return out

    # --- the ways to a close
    def moved_lane(self, how):
        """y.py dirty before the dispatch, x.py changed after it; then the tree moved to `../wt2`, or a new one made
        there beside it (`beside`), its branch feat/x renamed to feat/y or left for a new feat/y. The order names both
        anew. `spare`: renamed, onto the path of a clean worktree of before the dispatch, moved aside. `refilled`:
        renamed, a new tree at the old path. `copied`: the old tree moved aside and a new one made with its y.py."""
        self.item, moved, aside = "feat/y", self.tmp / "wt2", str(self.tmp / "aside")
        self.put("y = 6\n")
        if how == "spare":
            git(self.top, "worktree", "add", "-q", "--detach", str(moved))
        path = self.dispatch()
        self.put("x = 2\n", "scripts/x.py")
        self.review()
        if how in ("spare", "copied"):
            git(self.top, "worktree", "move", str(moved if how == "spare" else self.wt), aside)
        if how in ("beside", "copied"):
            git(self.top, "worktree", "add", "-q", "-b", "feat/y", str(moved), "feat/x")
        else:
            git(self.wt, *(("checkout", "-q", "-b") if how == "left" else ("branch", "-m")), "feat/y")
            git(self.top, "worktree", "move", str(self.wt), str(moved))
        if how == "refilled":
            git(self.top, "worktree", "add", "-q", "--detach", str(self.wt))
        self.wt = moved
        path.write_text(self.text().replace("../wt", "../wt2").replace("feat/x", "feat/y"), encoding="utf-8")
        return path

    def begun(self, text=None, prepare=None):
        """demo sealed (after `prepare`), one commit of scripts/x.py, reviewed: the order path. Made anew each time: in
        a copied sandbox (`stage`) no tree is the one the seal holds (its inode)."""
        if prepare:
            prepare()
        path = self.dispatch(text=text)
        self.save({"scripts/x.py": "x = 2\n"})
        self.review()
        return path

    def step(self, where=None):
        """The next commit of the lane, inside the write list."""
        self.save({"scripts/x.py": f"x = {time.time_ns()}\n"}, where=where)

    def again(self, path, where=None):
        """The fix pass: the order resealed, then the next commit on top."""
        self.reseal(path)
        self.step(where)

    def y(self, text="y = 5\n", where=None):
        """scripts/y.py committed."""
        self.save({"scripts/y.py": text}, where=where)

    def put(self, text="y = 5\n", rel="scripts/y.py", where=None):
        """A file written and not committed."""
        (where or self.wt).joinpath(rel).write_text(text, encoding="utf-8")

    def merge(self, name, where=None):
        git(where or self.wt, "merge", "-q", "--no-ff", "-m", "m", name)

    def tree(self, name, *how):
        """Another worktree `../wt-<name>`: detached, or as `how` says."""
        where = self.tmp / f"wt-{name}"
        git(self.top, "worktree", "add", "-q", *(how or ("--detach",)), str(where))
        return where

    def branch(self, name, text="y = 5\n"):
        """A branch `name` with one commit of scripts/y.py, its worktree beside the lane's."""
        where = self.tree(name, "-b", f"feat/{name}")
        self.y(text, where)
        return where

    def rewrite_seal(self, change):
        """The seal edited by hand: `change` gets its first entry."""
        path = self.seals / "demo.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data["entries"][0])
        path.write_text(json.dumps(data), encoding="utf-8")


class StopTests(GapCase):
    """What a reseal hid: passed before, fails now."""

    def test_k0_the_same_change_after_the_reseal_failed_before(self):
        path = self.begun()
        self.reseal(path)
        self.save({"scripts/x.py": "x = 3\n", "scripts/y.py": "y = 5\n"})
        self.assertNotIn(LATE, self.still(path, "close: ../wt: scripts/y.py changed outside the write list"))

    def test_k1_committed_in_the_tree(self):
        path = self.begun()
        self.y()
        self.again(path)
        self.stops(path, Y_LATE)

    def test_o5_two_reseals_after_the_change(self):
        path = self.begun()
        self.y()
        self.reseal(path)
        self.again(path)
        self.stops(path, Y_LATE)

    def test_k2_k2n_not_committed(self):
        path = self.begun()
        self.put()
        self.put("n = 1\n", "scripts/new.py")
        self.again(path)
        self.stops(path, Y_LATE, f"close: ../wt: scripts/new.py {LATE}")

    def test_o4_a_tree_made_after_the_first_seal(self):
        git(self.top, "worktree", "remove", str(self.wt))
        path = self.dispatch()
        git(self.top, "worktree", "add", "-q", str(self.wt), "feat/x")
        self.save({"scripts/x.py": "x = 2\n"})
        self.y()
        self.review()
        self.again(path)
        self.stops(path, Y_LATE)

    def test_r1_r2_a_rewrite_with_the_path_then_a_reseal(self):
        path = self.begun()
        self.reseal(path)
        self.save({"scripts/x.py": "x = 3\n", "scripts/y.py": "y = 9\n"}, amend=True)
        self.still(path)  # cannot be checked, as before
        self.reseal(path)
        self.stops(path, Y_LATE, flags=(*SORTED, "feat/x"))
        self.step()
        self.stops(path, Y_LATE)

    def test_x3_hidden_in_a_merge_of_the_integration_branch(self):
        path = self.begun()
        self.save({"scripts/z.py": "z = 1\n"}, where=self.top)
        git(self.wt, "merge", "-q", "--no-ff", "--no-commit", self.main)
        self.y("y = 8\n")
        self.again(path)
        self.stops(path, Y_LATE)

    def test_x4_a_path_the_integration_branch_brought_changed_again(self):
        path = self.begun()
        self.y("y = 2\n", self.top)
        self.merge(self.main)
        self.y("y = 3\n")
        self.again(path)
        self.stops(path, Y_LATE)

    def test_a_brought_path_changed_and_not_committed(self):
        path = self.begun()
        self.y("y = 2\n", self.top)
        self.merge(self.main)
        self.put("y = 3\n")
        self.again(path)
        self.stops(path, Y_LATE)

    def test_h3m_merged_from_a_branch_made_between_the_seals(self):
        path = self.begun()
        self.branch("third")
        self.merge("feat/third")
        self.again(path)
        self.stops(path, Y_LATE)

    def test_x7_the_main_worktree_switched_to_a_branch_that_holds_it(self):
        path = self.begun()
        self.y()
        git(self.wt, "branch", "feat/z")
        self.reseal(path)
        git(self.top, "checkout", "-q", "feat/z")
        self.step()
        self.stops(path, Y_LATE)

    def test_x5_merged_by_hand_into_the_integration_branch_after_the_reseal(self):
        path = self.begun()
        self.y()
        self.again(path)
        self.merge("feat/x", self.top)
        self.stops(path, Y_LATE, flags=(*SORTED, f".,{self.main}"))

    def test_merged_from_another_branch_item_of_the_order(self):
        text = self.text().replace(ON_X, f"{ON_X} · 브랜치 `feat/old`(커밋 0개)")
        path = self.begun(text, lambda: self.tree("old", "-b", "feat/old"))
        self.y(where=self.tmp / "wt-old")
        self.merge("feat/old")
        self.again(path)
        self.stops(path, Y_LATE)

    def mode(self):
        (self.wt / "scripts" / "y.py").chmod(0o755)

    def test_h8_dirty_before_the_dispatch_and_committed_with_another_mode(self):
        path = self.begun(prepare=lambda: self.put("y = 6\n"))
        self.mode()
        self.y("y = 6\n")
        self.again(path)
        self.stops(path, Y_LATE)

    def test_h8m_only_the_mode_changed(self):
        path = self.begun()
        self.mode()
        self.y("y = 1\n")
        self.again(path)
        self.stops(path, Y_LATE)

    def test_h9c_other_content_staged_and_committed(self):
        path = self.begun(prepare=lambda: self.put("y = 6\n"))
        self.reseal(path)
        self.put("y = 9\n")
        git(self.wt, "add", "scripts/y.py")
        self.put("y = 6\n")
        git(self.wt, "commit", "-q", "-m", "staged")
        self.again(path)
        self.stops(path, Y_LATE)

    def test_h11_the_pointer_of_a_dirty_submodule_moved(self):
        def module(ignore):
            lib = self.tmp / "lib"
            git(self.tmp, "init", "-q", str(lib))
            git(lib, "config", "user.name", "t")
            git(lib, "config", "user.email", "t@example.invalid")
            self.save({"a": "1\n"}, where=lib)
            self.save({"a": "2\n"}, where=lib)
            git(self.wt, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "lib")
            if ignore:
                git(self.wt, "config", "-f", ".gitmodules", "submodule.lib.ignore", "all")
                git(self.wt, "add", ".gitmodules")
            git(self.wt, "commit", "-q", "-m", "lib")
            self.put("dirty\n", "lib/a")
        for ignore in (False, True):  # a setting of the repository that hides the pointer from git diff
            with self.subTest(ignore=ignore):
                self.setUp()
                path = self.begun(prepare=lambda: module(ignore))
                git(self.wt / "lib", "checkout", "-q", "-f", "HEAD~1")
                git(self.wt, "add", "-f", "lib")
                git(self.wt, "commit", "-q", "-m", "pointer")
                self.put("dirty\n", "lib/a")
                self.again(path)
                self.stops(path, f"close: ../wt: lib {LATE}")

    def test_h7_a_name_that_ends_in_a_carriage_return(self):
        path = self.begun()
        self.save({"scripts/x.py\r": "z = 1\n"})
        self.again(path)
        out = self.stops(path, *[ln for ln in failures(self.close(path, *JUDGED).stdout) if LATE in ln])
        self.assertIn("close: FAIL 1", out)
        self.assertIn("close: ../wt: scripts/x.py", out)

    def test_x2_a_commit_of_before_the_first_seal_dropped(self):
        path = self.begun(prepare=self.y)
        git(self.wt, "reset", "-q", "--hard", "HEAD~2")
        self.again(path)
        self.stops(path, Y_LATE)

    def test_x9_the_commit_of_the_first_seal_is_gone(self):
        self.save({"scripts/x.py": "x = 9\n"})
        path = self.dispatch()
        self.save({"scripts/x.py": "x = 2\n"}, amend=True)
        self.review()
        self.reseal(path)
        git(self.wt, "reflog", "expire", "--expire=now", "--all")
        git(self.wt, "gc", "-q", "--prune=now")
        self.step()
        self.stops(path, UNREAD)
        self.stops(path, UNREAD, flags=(*SORTED, "../wt"))  # no key confirms it

    def test_a_head_of_the_first_seal_that_is_no_commit_id(self):
        path = self.begun()
        self.again(path)
        for head in (7, "--output=x", "HEAD", "", ["a"]):
            with self.subTest(head=head):
                self.rewrite_seal(lambda first: first["trees"]["../wt"].update(head=head))
                self.stops(path, UNREAD)

    def test_a_first_seal_that_holds_no_trees(self):
        """Edited by hand: the branch as the seal holds it is the start, and without that nothing can be compared."""
        path = self.begun()
        self.y()
        self.again(path)
        self.rewrite_seal(lambda first: first.update(trees=[]))
        self.stops(path, Y_LATE)
        self.rewrite_seal(lambda first: first.update(branches=[]))
        self.stops(path, UNREAD)

    def test_h1_the_tree_removed_for_a_reseal_and_made_again(self):
        path = self.begun()
        self.y()
        git(self.top, "worktree", "remove", "--force", str(self.wt))
        self.reseal(path)
        git(self.top, "worktree", "add", "-q", str(self.wt), "feat/x")
        self.step()
        self.still(path, Y_LATE)

    def test_o1_o2_the_tree_named_or_placed_otherwise_by_the_reseal(self):
        path = self.begun()
        self.y()
        path.write_text(self.text().replace("worktree `../wt`", f"worktree `{self.wt}`"), encoding="utf-8")
        self.again(path)
        self.stops(path, Y_LATE.replace("../wt", str(self.wt)))
        moved = self.tmp / "wt2"
        git(self.top, "worktree", "move", str(self.wt), str(moved))
        self.wt = moved
        path.write_text(self.text().replace("../wt", "../wt2"), encoding="utf-8")
        self.again(path)
        self.stops(path, Y_LATE.replace("../wt", "../wt2"))

    def test_o9_a_tree_path_of_the_first_seal_put_right(self):
        path = self.dispatch(text=self.text().replace("../wt", "../wt-typo"))
        self.save({"scripts/x.py": "x = 2\n"})
        self.y()
        self.review()
        path.write_text(self.text(), encoding="utf-8")
        self.again(path)
        self.stops(path, Y_LATE)
        self.again(path)  # the entry that put it right is one before the last now
        self.stops(path, Y_LATE)

    def test_a_moved_lane_that_changes_what_was_dirty_or_a_copy_of_it_beside(self):
        for how, text in (("renamed", "y = 7\n"), ("left", "y = 7\n"), ("spare", "y = 7\n"),
                          ("refilled", "y = 7\n"), ("beside", "y = 6\n"), ("copied", "y = 6\n")):
            with self.subTest(how=how):
                self.setUp()
                path = self.moved_lane(how)
                self.put(text)
                self.again(path)
                self.stops(path, Y_LATE.replace("../wt", "../wt2"))

    def test_a_tree_made_again_at_its_path_gets_nothing_of_the_one_before(self):
        path = self.begun(prepare=lambda: self.put("y = 6\n"))
        git(self.top, "worktree", "remove", "--force", str(self.wt))
        (self.top / ".git" / "filler").mkdir()  # takes the inode, should the file system give a free one again
        git(self.top, "worktree", "add", "-q", str(self.wt), "feat/x")
        self.put("y = 6\n")
        self.again(path)
        self.stops(path, Y_LATE)
        first, last = json.loads((self.seals / "demo.json").read_text(encoding="utf-8"))["entries"]
        was, now = (entry["ids"][str(self.wt)] for entry in (first, last))
        self.assertEqual((was[0], True), (now[0], was[1] != now[1]))  # the name is the same

    def test_a_first_seal_without_identities_is_read_by_path_and_branch(self):
        for how in ("spare", "copied", "renamed"):
            with self.subTest(how=how):
                self.setUp()
                path = self.moved_lane(how)
                self.rewrite_seal(lambda first: first.pop("ids", None))
                self.put("y = 6\n")
                self.again(path)
                if how == "spare":
                    self.stops(path, Y_LATE.replace("../wt", "../wt2"))
                else:
                    self.goes(path)

    def test_the_branch_of_a_lane_that_left_a_path_still_named_is_no_source(self):
        self.item, moved = "feat/y", self.tmp / "wt2"
        path = self.begun()
        self.y()
        git(self.wt, "checkout", "-q", "-b", "feat/y")
        git(self.top, "worktree", "move", str(self.wt), str(moved))
        git(self.top, "worktree", "add", "-q", "--detach", str(self.wt))
        self.wt = moved
        text = self.text().replace("../wt", "../wt2").replace("feat/x", "feat/y")
        path.write_text(text.replace(" ; (엔진", " ; (worktree `../wt` 안) `scripts/z.py` ; (엔진", 1), encoding="utf-8")
        self.again(path)
        self.stops(path, Y_LATE.replace("../wt", "../wt2"))

    def test_a_copy_gets_nothing_when_another_identity_is_null(self):
        path = self.moved_lane("copied")
        self.rewrite_seal(lambda first: first["ids"].update({str(self.top): None}))
        self.put("y = 6\n")
        self.again(path)
        self.stops(path, Y_LATE.replace("../wt", "../wt2"))

    def test_t16_t17_the_lane_goes_on_in_another_tree_and_branch(self):
        """T16: the tree moved, its branch renamed or left for a new one. T17: a new tree on a new branch from the
        lane's; the old ones stay."""
        def moved(where):
            git(self.wt, "branch", "-m", "feat/y")
            git(self.top, "worktree", "move", str(self.wt), str(where))

        def left(where):
            git(self.wt, "checkout", "-q", "-b", "feat/y")
            git(self.top, "worktree", "move", str(self.wt), str(where))

        def new(where):
            git(self.top, "worktree", "add", "-q", "-b", "feat/y", str(where), "feat/x")
        self.item = "feat/y"
        for change in (moved, left, new):
            for reseals in (1, 2):
                with self.subTest(change=change.__name__, reseals=reseals):
                    self.setUp()
                    path = self.begun()
                    self.y()
                    where = self.tmp / "wt2"
                    change(where)
                    self.wt = where
                    path.write_text(self.text().replace("../wt", "../wt2").replace("feat/x", "feat/y"),
                                    encoding="utf-8")
                    for _ in range(reseals):
                        self.again(path)
                    self.stops(path, Y_LATE.replace("../wt", "../wt2"))


class PassTests(GapCase):
    """What has to go on passing after a reseal."""

    def test_l1_l2_the_order_amended_or_a_row_put_right(self):
        path = self.begun()
        path.write_text(path.read_text(encoding="utf-8") + "\n## 발주 뒤 변경\n\n- fix pass 1\n", encoding="utf-8")
        self.again(path)
        self.goes(path)
        self.setUp()
        path = self.begun(text=self.text(C2="- C2 · run: `test -f ../wt/scripts/none.py` → exit 0"))
        path.write_text(self.text(), encoding="utf-8")
        self.again(path)
        self.goes(path)

    def test_l3_l3b_the_integration_branch_merged_in(self):
        path = self.begun()
        self.save({"scripts/y.py": "y = 2\n", "scripts/z.py": "z = 1\n"}, where=self.top)
        self.merge(self.main)
        self.again(path)
        self.goes(path)
        self.y("y = 3\n", self.top)  # and it moved on before the next reseal
        self.again(path)
        self.goes(path)

    def test_l3_the_lane_goes_on_in_another_tree_and_takes_in_the_integration_branch(self):
        path = self.begun()
        self.y("y = 2\n", self.top)
        where = self.tree("2", "-b", "feat/y")
        self.merge("feat/x", where)
        self.merge(self.main, where)
        path.write_text(self.text().replace("../wt", "../wt-2").replace("feat/x", "feat/y"), encoding="utf-8")
        self.wt = where
        self.again(path)
        self.goes(path)

    def test_l3f_the_integration_branch_fast_forwarded_in(self):
        path = self.dispatch()
        self.y("y = 2\n", self.top)
        git(self.wt, "merge", "-q", "--ff-only", self.main)
        self.review()
        self.again(path)
        self.goes(path)

    def test_l3r_a_rebase_onto_the_integration_branch(self):
        path = self.begun()
        self.y("y = 2\n", self.top)
        git(self.wt, "rebase", "-q", self.main)
        self.again(path)
        self.goes(path)

    def test_l4_another_unit_made_after_the_reseal(self):
        path = self.begun()
        self.again(path)
        where = self.tree("third", "-b", "feat/third")
        self.goes(path, *SORTED, f"feat/third,{where}")

    def test_l5_l5k_a_merge_by_hand_in_the_main_worktree(self):
        path = self.begun()
        self.branch("third")
        self.merge("feat/third", self.top)
        self.again(path)
        self.goes(path)
        self.setUp()
        path = self.begun()
        where = self.tree("third", "-b", "feat/third")
        self.reseal(path)
        self.y(where=where)
        self.merge("feat/third", self.top)
        self.step()
        self.goes(path, *SORTED, f".,feat/third,{self.main}")

    def test_l6_l6w_the_write_list_widened(self):
        path = self.begun()
        self.y()
        self.again(path)
        self.stops(path, Y_LATE)  # then what its line says first
        kept = path.read_text(encoding="utf-8")
        path.write_text(kept.replace(X_ITEM, f"{X_ITEM} · `scripts/y.py`"), encoding="utf-8")
        self.again(path)
        self.goes(path)
        line = "- 쓰기 목록 확대: (worktree `../wt` 안) `scripts/y.py`"
        path.write_text(f"{kept}\n## 발주 뒤 변경\n\n{line}\n", encoding="utf-8")
        self.again(path)
        self.goes(path)  # the line is in the sealed text: no --order-amended

    def test_l7_changed_and_put_back_before_the_reseal(self):
        path = self.begun()
        self.y()
        self.y("y = 1\n")
        self.again(path)
        self.goes(path)

    def test_l8_l9_l10_changed_before_the_dispatch(self):
        def untracked():
            self.put("y = 6\n")
            self.put("n = 1\n", "scripts/new.py")

        def committed():
            self.save({"scripts/y.py": "y = 6\n", "scripts/new.py": "n = 1\n"})
        for name, prepare, change in (("L8: left as it was", untracked, None),
                                      ("L9: committed as it was", untracked, committed),
                                      ("L10: committed before", committed, None)):
            with self.subTest(name=name):
                self.setUp()
                path = self.begun(prepare=prepare)
                if change:
                    change()
                self.again(path)
                self.goes(path)

    def test_l8_a_moved_tree_or_a_path_put_right_keeps_what_was_dirty_before_the_dispatch(self):
        def dirty():
            self.put("y = 6\n")
        path = self.begun(prepare=dirty)
        moved = self.tmp / "wt2"
        git(self.top, "worktree", "move", str(self.wt), str(moved))
        self.wt = moved
        path.write_text(self.text().replace("../wt", "../wt2"), encoding="utf-8")
        self.again(path)
        self.goes(path)
        self.setUp()
        path = self.begun(self.text().replace("../wt", "../wt-typo"), dirty)
        path.write_text(self.text(), encoding="utf-8")
        self.again(path)
        self.goes(path)

    def test_l8_l9_a_lane_moved_and_on_another_branch_keeps_what_was_dirty_before_the_dispatch(self):
        for how in ("renamed", "left", "spare", "refilled"):
            for committed in (False, True):
                with self.subTest(branch=how, committed_as_it_was=committed):
                    self.setUp()
                    path = self.moved_lane(how)
                    if committed:
                        self.y("y = 6\n")
                    self.again(path)
                    self.goes(path)

    def test_a_lane_moved_to_a_new_branch_starts_from_the_sealed_commits(self):
        """`anew`: the new branch leaves the integration branch, without what the old one held at the first seal.
        `detached`: the tree of the first seal stood on a commit no branch held."""
        for how in ("anew", "detached"):
            with self.subTest(how=how):
                self.setUp()
                self.item, moved = "feat/y", self.tmp / "wt2"
                if how == "detached":
                    git(self.wt, "checkout", "-q", "--detach")
                self.y()
                path = self.dispatch()
                git(self.wt, "checkout", "-q", "-b", "feat/y", *([self.main] if how == "anew" else []))
                git(self.top, "worktree", "move", str(self.wt), str(moved))
                self.wt = moved
                self.step()
                self.review()
                path.write_text(self.text().replace("../wt", "../wt2").replace("feat/x", "feat/y"), encoding="utf-8")
                self.again(path)
                self.goes(path)

    def unread(self, *names):
        """The identity of these paths null in the first seal, as when git could not give it."""
        def change(first):
            self.assertLessEqual(set(names), first["ids"].keys())
            first["ids"].update(dict.fromkeys(names))
        self.rewrite_seal(change)

    def test_an_identity_the_first_seal_could_not_read_is_found_by_place(self):
        """`moved_lane` first (`here`: the lane stays). The lane's own identity is null, or (`other`) only that of the
        clean worktree that stood where the lane stands now: the record of the same identity wins."""
        for how, other in (("here", False), ("renamed", False), ("spare", False), ("spare", True)):
            for text in ("y = 6\n", "y = 7\n"):
                with self.subTest(how=how, other=other, text=text):
                    self.setUp()
                    self.item, lane, line = "feat/x", str(self.wt), Y_LATE
                    if how == "here":
                        path = self.begun(prepare=lambda: self.put("y = 6\n"))
                    else:
                        path, line = self.moved_lane(how), Y_LATE.replace("../wt", "../wt2")
                    self.unread(str(self.wt) if other else lane)
                    self.put(text)
                    self.again(path)
                    if text == "y = 6\n":
                        self.goes(path)
                    else:
                        self.stops(path, line)

    def test_an_identity_the_close_cannot_read_is_found_by_place(self):
        path = self.begun(prepare=lambda: self.put("y = 6\n"))
        self.again(path)
        self.returned()
        for text, code, lines in (("y = 6\n", 0, []), ("y = 7\n", 6, [self.whole(Y_LATE)])):
            with self.subTest(text=text):
                self.put(text)
                if code:
                    self.reseal(path)
                    self.step()
                    self.returned()
                proc = self.before(path, JUDGED, NO_ID)
                self.assertEqual((code, lines), (proc.returncode, failures(proc.stdout)), proc.stdout)

    def test_the_seal_reads_an_identity_once_more(self):
        path = self.order("demo", self.text())
        proc = subprocess.run([sys.executable, "-c", ID_AT_THE_SECOND_READ, str(SCRIPT), "order", str(path), "--home",
                               str(self.home)], capture_output=True, text=True, encoding="utf-8", cwd=str(self.top),
                              timeout=120)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        ids = json.loads((self.seals / "demo.json").read_text(encoding="utf-8"))["entries"][0]["ids"]
        self.assertEqual({str(self.wt), str(self.top)}, {where for where, found in ids.items() if found})

    def test_l16_a_deletion_of_before_the_dispatch_committed_as_it_was(self):
        path = self.begun(prepare=lambda: (self.wt / "scripts" / "y.py").unlink())
        git(self.wt, "commit", "-q", "-a", "-m", "gone")
        self.again(path)
        self.goes(path)

    def test_a_link_of_before_the_dispatch_committed_as_it_was(self):
        path = self.begun(prepare=lambda: (self.wt / "scripts" / "link.py").symlink_to("x.py"))
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-q", "-m", "link")
        self.again(path)
        self.goes(path)

    def test_l11_the_key_of_the_path_confirms_it(self):
        path = self.begun()
        self.y()
        self.again(path)
        self.stops(path, Y_LATE)
        out = self.closes(path, *SORTED, "../wt:scripts/y.py")
        self.assertIn(f"close: CONFIRMED (--sorted): {self.whole(Y_LATE)[len('close: '):]}", out)

    def test_l12_l12o_another_order_that_works_in_the_same_tree(self):
        text = super(fix.FixCase, self).text("other")
        line = next(ln for ln in text.splitlines() if ln.startswith("쓰기 목록:"))
        text = text.replace(line, "쓰기 목록: (worktree `../wt` 안) `scripts/y.py` ; (엔진 저장소 안) "
                                  "`.improve/engine/other-return.md`")
        for closed in (False, True):
            with self.subTest(closed=closed):
                self.setUp()
                path = self.dispatch()
                other = self.dispatch("other", text)
                self.y()
                self.review()
                self.review("other")
                (self.area / "other-return.md").write_text(RETURN, encoding="utf-8")
                if closed:
                    self.closes(other, *SORTED, "feat/x")
                    with self.registry.open("a", encoding="utf-8") as fh:
                        fh.write("| other | Completed 2026-01-01 10:00 | done |\n")
                self.again(path)
                self.assertIn("close: other open order other: ../wt: scripts/y.py", self.goes(path).splitlines())

    def test_l13_l13k_a_rewrite_inside_the_write_list(self):
        path = self.begun()
        self.reseal(path)
        self.save({"scripts/x.py": "x = 3\n"}, amend=True)
        self.still(path)  # cannot be checked, as before; then what its line says
        self.reseal(path)
        self.goes(path, *SORTED, "feat/x")
        self.step()
        self.goes(path)

    def test_the_line_of_a_rewritten_branch_followed_to_the_letter_closes(self):
        path = self.begun()
        self.reseal(path)
        self.save({"scripts/x.py": "x = 3\n"}, amend=True)
        out = self.still(path)
        found = re.search(r"seal again with `dispatch order <order> --reseal <reason>`, .*?`(--sorted [^`]*)`", out)
        self.reseal(path)
        self.goes(path, *JUDGED, *[{"<branch>": "feat/x", "<text>": "rewritten"}.get(x, x) for x in found[1].split()])

    def test_l14_a_tree_added_by_the_reseal(self):
        path = self.begun(prepare=lambda: self.tree("four"))
        self.y(where=self.tmp / "wt-four")
        path.write_text(self.text().replace(" ; (엔진", f" ; (worktree `../wt-four` 안) {X_ITEM} ; (엔진", 1),
                        encoding="utf-8")
        self.again(path)
        self.goes(path)

    def test_l15_the_path_put_back_by_a_commit_and_resealed(self):
        path = self.begun()
        self.reseal(path)
        self.save({"scripts/x.py": "x = 3\n", "scripts/y.py": "y = 9\n"}, amend=True)
        self.again(path)
        self.stops(path, Y_LATE)
        self.y("y = 1\n")
        self.still(path)  # O6: put back after the reseal, it is a change since that seal
        self.reseal(path)
        self.goes(path, *SORTED, "feat/x")

    def test_h10_put_back_to_what_it_was_before_the_dispatch(self):
        path = self.begun(prepare=lambda: self.put("y = 6\n"))
        self.y("y = 9\n")
        self.y("y = 6\n")
        self.again(path)
        self.goes(path)

    def test_x5_merged_by_hand_into_the_integration_branch_before_the_reseal(self):
        path = self.begun()
        self.y()
        self.merge("feat/x", self.top)
        self.again(path)
        self.goes(path)

    def test_a_tree_of_another_repository_is_not_compared(self):
        """Its branch has the name of a branch item, and it moved between the seals."""
        def clone():
            git(self.tmp, "clone", "-q", str(self.top), str(self.tmp / "far"))
            git(self.tmp / "far", "checkout", "-q", "-b", "feat/x", "origin/feat/x")
        text = self.text().replace(" ; (엔진", f" ; (worktree `../far` 안) {X_ITEM} ; (엔진", 1)
        path = self.begun(text, clone)
        self.put(where=self.tmp / "far")
        git(self.tmp / "far", "fetch", "-q")  # it knows every commit of the seal, so the first comparison can read it
        self.again(path)
        self.assertIn("close: main to sort: resealed: ../far: scripts/y.py changed", self.goes(path))


class ShownTests(GapCase):
    """K3 to K8: what other work shares is shown as a `resealed:` line and does not fail."""

    def shown(self, change, *lines, prepare=None):
        path = self.begun(prepare=prepare)
        change()
        self.again(path)
        out = self.goes(path)
        for line in lines:
            self.assertIn(f"close: main to sort: resealed: {line}", out)

    def test_k3_k4_a_branch_and_a_worktree(self):
        self.shown(lambda: self.tree("third", "-b", "feat/third"), "branch feat/third None -> ",
                   f"worktree {self.tmp / 'wt-third'} new")

    def test_k5_area_files(self):
        self.shown(lambda: [(self.area / name).write_text("s\n", encoding="utf-8")
                            for name in ("stray.md", "demo-extra.md")],
                   ".improve/engine/stray.md new", ".improve/engine/demo-extra.md new")

    def test_k6_committed_in_the_main_worktree(self):
        self.shown(lambda: self.y(where=self.top), "tree . HEAD ", f"branch {self.main} ")

    def test_k7_not_committed_in_the_main_worktree(self):
        self.shown(lambda: self.put(where=self.top), ".: scripts/y.py changed")

    def test_k8_a_sibling_worktree(self):
        third = self.tmp / "wt-third"
        self.shown(lambda: self.put(where=third), f"worktree {third}: scripts/y.py changed",
                   prepare=lambda: self.tree("third"))


class BroughtTests(GapCase):
    """What another branch brought: E1 to E4, E3p, E15, E16, O3 and the three limits G2, G3 and G9."""

    def integration(self, how="desk"):
        """The integration branch in a worktree of its own; the main worktree on another branch, or detached."""
        git(self.top, "checkout", "-q", *(("--detach",) if how is None else ("-b", how)))
        git(self.top, "worktree", "add", "-q", str(self.tmp / "wt-int"), self.main)

    def test_e2_e4_the_main_worktree_is_not_on_the_integration_branch(self):
        for how in ("desk", None):
            with self.subTest(main_worktree=how or "detached"):
                self.setUp()
                path = self.begun(prepare=lambda: self.integration(how))
                self.y("y = 2\n", self.tmp / "wt-int")
                self.merge(self.main)
                self.again(path)
                self.goes(path)

    def main_lane(self, change, early=None):
        """The order works in the main worktree itself, on its own branch item feat/m; `change` before the reseal."""
        self.item = "feat/m"
        self.integration("feat/m")
        if early:
            self.y(early, self.top)
        text = self.text()
        line = next(ln for ln in text.splitlines() if ln.startswith("쓰기 목록:"))
        items = f"{X_ITEM} · 브랜치 `feat/m`(커밋 1개) · `tests/`(시험 폴더)"
        back = (self.area / "demo-return.md").relative_to(self.top)
        path = self.dispatch(text=text.replace(line, f"쓰기 목록: (엔진 저장소 안) {items} · `{back}`"))
        self.step(self.top)
        change()
        self.review()
        self.again(path, self.top)
        return path

    def test_e3_e3p_the_lane_in_the_main_worktree_takes_in_the_integration_branch(self):
        def change():
            self.save({"scripts/z.py": "z = 1\n"}, where=self.tmp / "wt-int")
            self.merge(self.main, self.top)
        for early in (None, "y = 4\n"):
            with self.subTest(committed_before_the_seal=early):
                self.setUp()
                self.goes(self.main_lane(change, early))

    def test_the_area_folder_of_tracked_records_is_the_area_checks(self):
        """records_root is not ignored: the return and the verdicts show in the `git status` of the main worktree."""
        layer = self.top / ".claude" / "devenv.local.md"
        layer.write_text("## paths\nrecords_root: records\n", encoding="utf-8")
        (self.top / ".improve" / "engine").rename(self.top / "records")
        (self.top / "records" / "engine").mkdir()
        for path in sorted((self.top / "records").glob("*.md")):
            path.rename(self.top / "records" / "engine" / path.name)
        self.area = self.top / "records" / "engine"
        self.registry = self.area / "_registry.md"
        kept, self.text = self.text, lambda *args, **rows: kept(*args, **rows).replace(".improve/engine", "records/engine")
        self.goes(self.main_lane(lambda: None))

    def test_l17_x10_e6_the_lane_in_the_main_worktree(self):
        self.goes(self.main_lane(lambda: None))
        self.setUp()
        path = self.main_lane(lambda: self.y(where=self.top))
        self.stops(path, f"close: .: scripts/y.py {LATE}")
        git(self.top, "checkout", "-q", "--detach")
        self.stops(path, f"close: .: scripts/y.py {LATE}")
        self.setUp()  # E6: a file the main session left there is not told apart; its key confirms it
        path = self.main_lane(lambda: self.put("n\n", "NOTES.md", self.top))
        self.stops(path, f"close: .: NOTES.md {LATE}")
        self.closes(path, *SORTED, ".:NOTES.md")

    def test_e16_e16s_a_branch_finished_before_the_first_seal(self):
        path = self.begun(prepare=lambda: self.branch("old"))
        self.merge("feat/old")
        self.goes(path, *SORTED, "feat/x")
        self.again(path)
        self.goes(path)

    def test_o3_e15_a_branch_of_before_the_first_seal_that_moved_is_only_shown(self):
        path = self.begun(prepare=lambda: self.tree("old", "-b", "feat/old"))
        self.y(where=self.top)
        self.merge(self.main)
        self.save({"scripts/z.py": "z = 5\n"}, where=self.tmp / "wt-old")
        self.merge("feat/old")
        self.again(path)
        out = self.goes(path)
        for name in (self.main, "feat/old"):
            self.assertIn(f"close: main to sort: resealed: branch {name} ", out)

    def test_e5_a_path_taken_off_the_write_list(self):
        text = self.text()
        path = self.begun(text.replace(X_ITEM, f"{X_ITEM} · `scripts/y.py`"))
        self.y()
        path.write_text(text, encoding="utf-8")
        self.again(path)
        self.stops(path, Y_LATE)

    def far(self, prepare=None, text=None, files=("scripts/y.py",)):
        """E1: origin/<integration branch> is ahead of the local one, and the lane merged it. (path, commit)."""
        path = self.begun(text, prepare)
        far = self.tree("far")
        commit = self.save({rel: "y = 2\n" for rel in files}, where=far)
        git(self.top, "worktree", "remove", str(far))
        git(self.top, "update-ref", f"refs/remotes/origin/{self.main}", commit)
        self.merge(f"origin/{self.main}")
        return path, commit

    def far_line(self, commit, line=Y_LATE):
        return self.whole(line, f"it came with origin/{self.main}, which the local branch {self.main} did not hold at "
                                f"that seal; bring {self.main} up to {commit[:12]}")

    def test_e1_a_merge_of_the_remote_branch_names_the_next_step_and_the_step_closes(self):
        path, commit = self.far()
        self.again(path)
        self.stops(path, self.far_line(commit))
        kept = self.head(self.wt)
        self.closes(path, *SORTED, "../wt:scripts/y.py")  # the way without a reseal
        git(self.top, "merge", "-q", "--ff-only", commit)  # the way with one, in the words of the line
        self.reseal(path)
        self.goes(path, *SORTED, "feat/x")
        self.assertEqual(kept, self.head(self.wt))
        self.step()
        self.goes(path)

    def test_e1_without_a_branch_item_the_line_asks_for_no_commit(self):
        path, commit = self.far(text=self.text().replace(ON_X, ""))
        self.item = None
        self.reseal(path)
        self.stops(path, self.far_line(commit))
        git(self.top, "merge", "-q", "--ff-only", commit)
        self.reseal(path)
        self.goes(path)

    def test_e1_each_path_names_its_own_way(self):
        path, commit = self.far(files=("scripts/y.py", "scripts/z.py"))
        self.y("y = 7\n")  # and one the lane changed itself: no word of the remote branch
        self.again(path)
        self.stops(path, Y_LATE, self.far_line(commit, f"close: ../wt: scripts/z.py {LATE}"))

    def test_the_pushed_branch_of_the_lane_is_no_source(self):
        path = self.begun()
        self.y()
        git(self.top, "update-ref", "refs/remotes/origin/feat/x", self.head(self.wt))
        self.again(path)
        self.stops(path, Y_LATE)

    def test_g2_g3_g9_the_limits_fail_and_their_key_confirms(self):
        long = "".join(f"y{n} = 1\n" for n in range(12))

        def gone(where):
            self.merge("feat/old")
            git(self.top, "worktree", "remove", str(where))
            git(self.top, "branch", "-D", "feat/old")

        def amended(_):
            self.y("y = 2\n", self.top)
            self.merge(self.main)
            self.save({"scripts/y.py": "y = 3\n"}, amend=True, where=self.top)

        def both(_):
            self.y(long.replace("y0 = 1", "y0 = 2"), self.top)
            self.merge("feat/old")
            self.merge(self.main)

        def two_places():
            self.y(long, self.top)
            git(self.wt, "merge", "-q", "--ff-only", self.main)
            self.branch("old", long.replace("y11 = 1", "y11 = 2"))
        for name, prepare, change in (("G2", lambda: self.branch("old"), gone),
                                      ("G3", lambda: self.branch("old"), amended), ("G9", two_places, both)):
            with self.subTest(name=name):
                self.setUp()
                path = self.begun(prepare=prepare)
                change(self.tmp / "wt-old")
                self.again(path)
                self.stops(path, Y_LATE)
                self.closes(path, *SORTED, "../wt:scripts/y.py")


class NoBranchItemTests(GapCase):
    """N0 to N3: the write list names no branch, so the lane's own branch is one of the others in the seal's map."""
    item = None

    def text(self, name="demo", commits=1, **rows):
        return super().text(name, commits, **rows).replace(ON_X, "")

    def test_n0_inside_the_write_list(self):
        path = self.begun()
        self.reseal(path)
        self.goes(path)

    def test_n1_n2_committed(self):
        path = self.begun()
        self.y()
        self.reseal(path)
        self.stops(path, Y_LATE)
        self.step()
        self.stops(path, Y_LATE, flags=(*SORTED, "feat/x"))

    def test_x6n_n3_not_committed_and_detached(self):
        path = self.begun(self.text().replace(C1, ANY_BRANCH),
                          lambda: git(self.wt, "checkout", "-q", "--detach"))
        self.put()
        self.reseal(path)
        self.stops(path, Y_LATE)

    def test_a_moved_tree_is_compared_from_the_first_seal(self):
        for dirty in (False, True):
            with self.subTest(dirty_before_the_dispatch=dirty):
                self.setUp()
                path = self.begun(self.text().replace(C1, ANY_BRANCH), self.put if dirty else lambda: None)
                if not dirty:
                    self.y()
                moved = self.tmp / "wt2"
                git(self.top, "worktree", "move", str(self.wt), str(moved))
                self.wt = moved
                path.write_text(path.read_text(encoding="utf-8").replace("../wt", "../wt2"), encoding="utf-8")
                self.reseal(path)
                if dirty:
                    self.goes(path)
                else:
                    self.stops(path, Y_LATE.replace("../wt", "../wt2"))

    def test_the_branch_of_the_first_seal_is_not_taken_for_another(self):
        path = self.begun(self.text().replace(C1, ANY_BRANCH))
        self.y()
        git(self.wt, "checkout", "-q", "-b", "feat/w")
        self.reseal(path)
        self.stops(path, Y_LATE)

    def test_the_branch_of_the_last_seal_is_not_taken_for_another(self):
        git(self.top, "worktree", "remove", str(self.wt))
        path = self.dispatch(text=self.text().replace(C1, ANY_BRANCH))
        git(self.top, "worktree", "add", "-q", str(self.wt), "feat/x")
        self.save({"scripts/x.py": "x = 2\n"})
        self.y()
        self.review()
        self.reseal(path)
        git(self.wt, "checkout", "-q", "--detach")
        self.stops(path, Y_LATE)

    def test_t06_another_branch_at_the_last_seal_and_a_new_one_now(self):
        path = self.begun(self.text().replace(C1, ANY_BRANCH), lambda: git(self.top, "branch", "feat/b"))
        git(self.wt, "checkout", "-q", "feat/b")
        self.save({"scripts/x.py": "x = 2\n"})
        self.y()
        self.reseal(path)
        git(self.wt, "checkout", "-q", "-b", "feat/new")
        self.step()
        self.stops(path, Y_LATE, flags=(*SORTED, "feat/new"))
        self.reseal(path)  # the branch it stood on at a seal between the first and the last
        self.stops(path, Y_LATE)

    def test_t06_a_detached_head_after_another_branch_at_a_seal(self):
        for listed_only in (False, True):
            with self.subTest(listed_only=listed_only):
                self.setUp()
                path = self.begun(self.text().replace(C1, ANY_BRANCH), lambda: git(self.top, "branch", "feat/b"))
                git(self.wt, "checkout", "-q", "feat/b")
                self.step()
                if not listed_only:
                    self.y()
                self.reseal(path)
                git(self.wt, "checkout", "-q", "--detach")
                self.again(path)
                if listed_only:
                    self.goes(path)
                else:
                    self.stops(path, Y_LATE)

    def test_the_branch_it_stands_on_now_is_not_taken_for_another(self):
        path = self.begun(self.text().replace(C1, ANY_BRANCH), lambda: git(self.top, "branch", "feat/b"))
        self.y()
        git(self.top, "branch", "-f", "feat/b", "feat/x")
        self.reseal(path)
        git(self.wt, "checkout", "-q", "feat/b")
        self.stops(path, Y_LATE)

    def test_l3_the_integration_branch_merged_in(self):
        path = self.begun()
        self.y("y = 2\n", self.top)
        self.merge(self.main)
        self.reseal(path)
        self.goes(path)


if __name__ == "__main__":
    unittest.main()
