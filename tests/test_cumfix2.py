"""Tests for the second cumulative review fix (cumfix2): the baseline of a resealed order, orders open alongside
whose close failed or that were abandoned, paths a merge brought in, where the seal may be written, the reach of
`--sorted` keys, what `--order-amended` shows, the closed marker `records.py add` asks for, git failures and the run
row time limit, and the gate module list, the W4 parentheses, the raised-by NUL and the reseal reason.

The closing cases reuse the helpers of tests/test_dispatch_check.py (CloseCase: a repository with an ignored improve
layer, an `engine` area and a linked worktree `../wt` on branch feat/x), loaded by file path, so this module imports
no other test module by name and runs as `python -m unittest tests.test_cumfix2.<Class>`. The scripts run with
`--home` (or HOME) pointed at a temporary folder; the real user layer is never read.
"""
import copy
import hashlib
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def load_file(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tdc = load_file("dispatch_cases_cumfix2", ROOT / "tests" / "test_dispatch_check.py")
dc = load_file("dispatch_check_cumfix2", SCRIPTS / "dispatch_check.py")
git = tdc.git
MERGE_RETURN = "수신한 추가 지시 0건\nC1 PASS\n- 주요 결정과 이유: x\n- 더 나은 길: 없음\n"


class Base(tdc.CloseCase):
    def main_branch(self):
        return git(self.top, "branch", "--show-current").stdout.strip()

    def git_c(self, where, *args):
        git(where, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args)

    def seal_path(self, name="demo"):
        return self.top / ".improve" / "state" / "dispatch-seal" / f"{name}.json"

    def changelog(self):
        (self.top / "CHANGELOG.md").write_text("# log\n", encoding="utf-8")
        git(self.top, "add", "CHANGELOG.md")
        self.commit(self.top, "log")

    def lean_text(self, name, write_list, rows="- C1 · run: `git -C . status --porcelain` → 0줄\n"):
        """An order written like this session's commit and merge orders: grade ①, stage 운영, no tree line, the
        given write list and closure rows."""
        text = self.text(name)
        line = next(ln for ln in text.splitlines() if ln.startswith("쓰기 목록:"))
        text = text.replace(line, "쓰기 목록: " + write_list)
        text = text.replace("등급: ④", "등급: ①").replace("단계: 구현", "단계: 운영")
        text = "\n".join(ln for ln in text.splitlines() if not ln.startswith(("작업 트리:", "- C"))) + "\n"
        return text.replace("## 종결 조건\n\n", "## 종결 조건\n\n" + rows)

    def returned(self, name="demo", text=tdc.RETURN):
        (self.area / f"{name}-return.md").write_text(text, encoding="utf-8")


class TestResealBaseline(Base):
    """Decision 1: only an entry `--reseal` wrote (a reason that is not empty) is a baseline; what differs between the
    first entry and the baseline, git status of the trees and other worktrees included, is shown."""

    def test_a_reseal_shows_the_uncommitted_paths_it_takes_in(self):  # /tmp/valx/e2e/reseal.sh
        third = self.tmp / "wt-third"
        git(self.top, "worktree", "add", "-q", "-b", "feat/third", str(third))
        path = self.ready()
        (self.wt / "scripts" / "evil.py").write_text("evil = 1\n", encoding="utf-8")
        (third / "scripts" / "y.py").write_text("y = 3\n", encoding="utf-8")
        self.refuses(path, "close: ../wt: scripts/evil.py changed outside the write list",
                     f"close: worktree {third}: scripts/y.py changed outside the write list")
        self.assertEqual(0, self.run_check("order", "--reseal", "fix pass", str(path)).returncode)
        self.returned()
        out = self.refuses(path, "close: ../wt: scripts/evil.py changed outside the write list before the last "
                                 "reseal: ")
        self.assertEqual("close: FAIL 1", out.splitlines()[-1])  # the lane's own tree only (resealgap)
        self.assertIn("close: main to sort: resealed: ../wt: scripts/evil.py changed", out)
        self.assertIn(f"close: main to sort: resealed: worktree {third}: scripts/y.py changed", out)

    def test_a_worktree_made_before_the_reseal_and_the_entry_are_shown(self):  # mutant m06, judge M
        path = self.ready()
        third = self.tmp / "wt-new"
        git(self.top, "worktree", "add", "-q", "--detach", str(third))
        self.assertEqual(0, self.run_check("order", "--reseal", "fix pass", str(path)).returncode)
        self.returned()
        out = self.closes(path, "--judged", "C8")
        self.assertIn(f"close: main to sort: resealed: worktree {third} new", out)
        self.assertIn("close: resealed: fix pass (entry 2, ", out)

    def test_another_order_is_read_from_its_baseline(self):  # mutant m38
        text = self.text("other").replace("(worktree `../wt` 안) `scripts/x.py` · `tests/`(시험 폴더)",
                                          "(worktree `../wt` 안) `scripts/z.py`")
        other = self.dispatch("other", text)
        self.assertEqual(0, self.run_check("order", "--reseal", "fix pass", str(other)).returncode)
        seal = self.seal_path("other")
        data = json.loads(seal.read_text(encoding="utf-8"))
        forged = copy.deepcopy(data["entries"][-1])
        forged["reason"], forged["made_ns"] = None, time.time_ns()
        forged["texts"] = {k: v.replace("`scripts/z.py`", "`scripts/y.py`") if isinstance(v, str) else v
                           for k, v in forged["texts"].items()}
        data["entries"].append(forged)
        seal.write_text(json.dumps(data), encoding="utf-8")
        path = self.ready()
        (self.wt / "scripts" / "y.py").write_text("y = 9\n", encoding="utf-8")
        self.refuses(path, "close: ../wt: scripts/y.py changed outside the write list")

    def forge(self, reason):
        """Appends a copy of the last seal entry, without a reseal reason, that holds scripts/evil.py as it is now."""
        seal = self.seal_path()
        data = json.loads(seal.read_text(encoding="utf-8"))
        forged = copy.deepcopy(data["entries"][-1])
        status = forged["trees"]["../wt"]["status"]
        for rel in ("scripts/evil.py", "scripts/x.py"):
            status[rel] = hashlib.sha256((self.wt / rel).read_bytes()).hexdigest()
        forged["made_ns"], forged["reason"] = time.time_ns(), reason
        forged.pop("used", None)
        data["entries"].append(forged)
        seal.write_text(json.dumps(data), encoding="utf-8")

    def test_an_entry_without_a_reason_fails_and_is_no_baseline(self):  # /tmp/valsec/lab/e1.py
        path = self.ready()
        (self.wt / "scripts" / "evil.py").write_text("evil = 1\n", encoding="utf-8")
        self.forge(None)
        self.returned()
        self.refuses(path, "close: seal entry without reason: entry 2",
                     "close: ../wt: scripts/evil.py changed outside the write list")

    def test_an_empty_reason_is_no_reason(self):
        path = self.ready()
        (self.wt / "scripts" / "evil.py").write_text("evil = 1\n", encoding="utf-8")
        self.forge("  ")
        self.returned()
        self.refuses(path, "close: seal entry without reason: entry 2",
                     "close: ../wt: scripts/evil.py changed outside the write list")


class TestOpenOrderMask(Base):
    """Decision 2: an order whose close ran and failed, or that was abandoned, no longer turns another order's
    failures into notes (/tmp/valx/e2e/stale2.sh)."""

    def merge_order(self):
        main = self.main_branch()
        self.changelog()
        return main, self.dispatch("mrg", self.lean_text(
            "mrg", f"(엔진 저장소 안) 브랜치 `{main}`(합치기 1개) · `CHANGELOG.md` · `.improve/engine/mrg-return.md`"))

    def rogue(self):
        with (self.top / "CHANGELOG.md").open("a", encoding="utf-8") as fh:
            fh.write("- rogue\n")
        self.commit(self.top, "rogue change on the integration branch")

    def test_an_order_whose_close_failed_masks_nothing(self):
        main, mrg = self.merge_order()
        self.refuses(mrg, "close: return lacks the file .improve/engine/mrg-return.md", flags=())
        self.assertTrue((self.seal_path("mrg").parent / "mrg.close-fail").is_file())
        path = self.ready()
        self.rogue()
        out = self.refuses(path, "close: .: CHANGELOG.md changed outside the write list",
                           f"close: branch {main} moved outside the write list")
        self.assertNotIn("other open order", out)

    def test_an_order_never_closed_masks_until_it_is_abandoned(self):
        main, mrg = self.merge_order()
        path = self.ready()
        self.rogue()
        out = self.closes(path, "--judged", "C8")
        self.assertIn("close: other open order mrg: .: CHANGELOG.md", out)
        proc = self.run_check("close", "--abandon", "--reason", "the lane stopped", str(mrg))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("close: ABANDONED mrg: the lane stopped", proc.stdout)
        self.assertIn("Superseded", proc.stdout)
        marker = json.loads((self.seal_path("mrg").parent / "mrg.closed").read_text(encoding="utf-8"))
        self.assertEqual((True, "the lane stopped"), (marker["abandoned"], marker["reason"]))
        self.refuses(path, "close: .: CHANGELOG.md changed outside the write list",
                     f"close: branch {main} moved outside the write list")
        audit = self.run_check("audit", str(self.area)).stdout
        self.assertIn("audit: mrg closed without a registry row", audit)
        self.assertNotIn("open order mrg", audit)

    def lane_order(self):
        """An order `mrg` that may write CHANGELOG.md in the engine repository, sealed before demo."""
        self.changelog()
        return self.dispatch("mrg", self.lean_text(
            "mrg", "(엔진 저장소 안) `CHANGELOG.md` · `.improve/engine/mrg-return.md`",
            rows="- C1 · run: `test -f CHANGELOG.md` → exit 0\n"))

    def lane_work(self):
        with (self.top / "CHANGELOG.md").open("a", encoding="utf-8") as fh:
            fh.write("- lane work\n")

    def test_a_failed_close_fixed_to_a_pass_masks_again(self):  # first verdict H (P1)
        mrg = self.lane_order()
        path = self.ready()
        self.lane_work()
        self.refuses(mrg, "close: return lacks the file", flags=())
        self.returned("mrg", MERGE_RETURN)
        self.closes(mrg)
        self.assertIn("close: other open order mrg: .: CHANGELOG.md", self.closes(path, "--judged", "C8"))

    def test_a_reseal_lifts_the_failed_closes_before_it(self):  # judge M (T4)
        mrg = self.lane_order()
        path = self.ready()
        self.lane_work()
        self.refuses(mrg, "close: return lacks the file", flags=())
        self.refuses(path, "close: .: CHANGELOG.md changed outside the write list")
        self.assertEqual(0, self.run_check("order", "--reseal", "fix pass", str(mrg)).returncode)
        self.assertIn("close: other open order mrg: .: CHANGELOG.md", self.closes(path, "--judged", "C8"))

    def test_a_failed_close_turns_no_area_path_into_a_note(self):  # mutant m11 (X1)
        mrg = self.lane_order()
        self.refuses(mrg, "close: return lacks the file", flags=())
        path = self.ready()
        (self.area / "stray.md").write_text("x\n", encoding="utf-8")
        self.refuses(path, "close: .improve/engine/stray.md has no source in this area")

    def test_a_close_without_its_seal_records_no_failure(self):  # mutant m39
        self.dispatch("other")  # the seal folder is there
        path = self.order()
        self.work()
        self.refuses(path, "close: no seal for demo")
        self.assertFalse((self.seal_path().parent / "demo.close-fail").exists())

    def test_a_closed_order_cannot_be_abandoned(self):  # mutant m37
        path = self.ready()
        self.closes(path, "--judged", "C8")
        proc = self.run_check("close", "--abandon", "--reason", "x", str(path))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("close: demo is closed already", proc.stdout)

    def test_the_stop_compare_watches_the_failed_close_record(self):  # decision 17
        mrg = self.lane_order()
        self.refuses(mrg, "close: return lacks the file", flags=())
        record = self.seal_path("mrg").parent / "mrg.close-fail"
        es = load_file("evidence_seal_cumfix2", SCRIPTS / "evidence_seal.py")
        claude = self.tmp / "claude"
        (claude / "state").mkdir(parents=True)
        files = es.targets(claude, claude / "state", cwd=self.top, home=self.home)
        self.assertEqual("append", files.get(str(record)))
        before = es.fingerprint(files)
        record.unlink()
        self.assertIn((str(record), "removed"), es.compare(before, es.fingerprint(files, before)))

    def test_abandon_needs_a_reason_and_a_seal(self):
        path = self.order()
        for args in (("--abandon",), ("--abandon", "--reason", "x", "--judged", "C8"),
                     ("--abandon", "--reason", "a\nWARNING: x")):
            with self.subTest(args=args):
                self.assertEqual(2, self.run_check("close", *args, str(path)).returncode)
        proc = self.run_check("close", "--abandon", "--reason", "x", str(path))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("close: no seal for demo", proc.stdout)


class TestMergePaths(Base):
    """Decisions 3, 16 and 19: a path dirty before the seal and committed with the same content is not counted again
    and is shown as `pre-seal:`; a path a merge brought in fails until the main session sorts it (no merge allowance),
    and so does what a merge commit holds apart from merging its parents (/tmp/valx/e2e/run.sh, /tmp/cf2j/lab)."""

    def merge_order(self, extra=""):
        main = self.main_branch()
        return main, self.dispatch("mrg", self.lean_text(
            "mrg", f"(worktree `../wt` 안) 브랜치 `feat/x`(커밋 1개) ; (엔진 저장소 안) 브랜치 `{main}`(합치기 1개) · "
                   f"`CHANGELOG.md` · `.improve/engine/_registry.md` · `.improve/engine/mrg-return.md`{extra}"))

    def test_a_merge_order_in_this_sessions_form_sorts_the_merged_path(self):
        self.changelog()
        demo = self.ready()  # ../wt scripts/x.py changed, not committed
        self.closes(demo, "--judged", "C8")
        with self.registry.open("a", encoding="utf-8") as fh:
            fh.write("| demo | Completed 2026-01-01 10:00 | done |\n")
        _, mrg = self.merge_order()
        self.commit(self.wt, "feat: x")
        self.git_c(self.top, "merge", "--no-ff", "-q", "-m", "Merge feat/x", "feat/x")
        self.returned("mrg", MERGE_RETURN)
        out = self.refuses(mrg, "close: .: scripts/x.py changed outside the write list",
                           "close: main to sort: pre-seal: ../wt: scripts/x.py", flags=())
        self.assertNotIn("merged:", out)
        self.assertNotIn("../wt: scripts/x.py changed", out)
        self.closes(mrg, "--sorted", ".:scripts/x.py", "--reason", "the merge of demo's work")

    def test_a_commit_made_after_the_seal_and_merged_fails(self):  # first verdict H (P2)
        main, mrg = self.merge_order()
        self.git_c(self.top, "switch", "-q", "-c", "tmp")
        (self.top / "scripts" / "evil.py").write_text("evil = 1\n", encoding="utf-8")
        git(self.top, "add", "scripts/evil.py")
        self.commit(self.top, "evil")
        self.git_c(self.top, "switch", "-q", main)
        self.git_c(self.top, "merge", "--no-ff", "-q", "-m", "merge tmp", "tmp")
        git(self.top, "branch", "-D", "tmp")
        self.returned("mrg", MERGE_RETURN)
        self.refuses(mrg, "close: .: scripts/evil.py changed outside the write list", flags=())

    def test_a_change_put_into_the_merge_commit_itself_fails(self):  # judge M (T2EvilMerge)
        (self.wt / "scripts" / "new.py").write_text("n = 1\n", encoding="utf-8")
        git(self.wt, "add", "scripts/new.py")
        self.commit(self.wt, "work on feat/x")  # before the seal: its paths are not counted
        main, mrg = self.merge_order()
        self.git_c(self.top, "merge", "--no-ff", "--no-commit", "-q", "feat/x")
        (self.top / "hooks.json").write_text("{}\n", encoding="utf-8")
        git(self.top, "add", "hooks.json")
        self.git_c(self.top, "commit", "-q", "-m", "merge feat/x")
        self.returned("mrg", MERGE_RETURN)
        out = self.refuses(mrg, "close: .: hooks.json changed outside the write list", flags=())
        self.assertNotIn("scripts/new.py", out)

    def test_a_committed_path_counts_when_its_content_is_not_the_sealed_one(self):
        (self.wt / "scripts" / "x.py").write_text("x = 2\n", encoding="utf-8")  # dirty before the seal
        path = self.dispatch("mrg", self.lean_text(
            "mrg", "(worktree `../wt` 안) 브랜치 `feat/x`(커밋 1개) ; (엔진 저장소 안) `.improve/engine/mrg-return.md`",
            rows="- C1 · run: `git -C ../wt branch --show-current` → `feat/x`\n"))
        (self.wt / "scripts" / "x.py").write_text("x = 3\n", encoding="utf-8")
        self.commit(self.wt, "x = 3")
        self.returned("mrg", MERGE_RETURN)
        self.refuses(path, "close: ../wt: scripts/x.py changed outside the write list", flags=())
        (self.wt / "scripts" / "x.py").write_text("x = 2\n", encoding="utf-8")  # the sealed text, not committed
        self.refuses(path, "close: ../wt: scripts/x.py changed outside the write list", flags=())


class TestSealLocation(Base):
    """Decision 7: `dispatch order` writes no seal into an improve_root git does not ignore (/tmp/valsec/lab/e5.py),
    and publish-check P2 reads the improve_root the layer sets (e4.py)."""

    def tracked(self):
        """Tracked records (`docs/records`) and an improve_root git does not ignore; the sample order there."""
        (self.top / ".claude" / "devenv.local.md").write_text("## paths\nrecords_root: docs/records\n",
                                                             encoding="utf-8")
        area = self.top / "docs" / "records" / "engine"
        area.mkdir(parents=True)
        (area / "_registry.md").write_text("# registry\n\n| report | status | summary |\n|---|---|---|\n",
                                           encoding="utf-8")
        (area / "demo-plan-goal-verdict.md").write_text(tdc.GOAL, encoding="utf-8")
        (self.top / ".gitignore").write_text("/.claude/devenv.local.md\n", encoding="utf-8")
        git(self.top, "add", ".gitignore", "docs")
        self.commit(self.top, "tracked records, improve_root not ignored")
        return self.order(text=self.text().replace(".improve/engine/", "docs/records/engine/"), folder=area)

    def test_an_improve_root_git_does_not_ignore_gets_no_seal(self):
        proc = self.run_check("order", str(self.tracked()))
        self.assertEqual(3, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("improve_root must be git-ignored", proc.stdout)
        self.assertFalse(self.seal_path().exists())
        self.assertFalse(self.seal_path().parent.exists())

    def test_a_dry_run_notes_an_improve_root_git_does_not_ignore(self):
        proc = self.run_check("order", "--dry-run", str(self.tracked()))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("order: note: improve_root must be git-ignored", proc.stdout)
        self.assertIn("order: PASS demo", proc.stdout)

    def test_publish_check_reads_the_configured_improve_root(self):
        repo = self.tmp / "pub"
        repo.mkdir()
        config = self.tmp / "gitconfig"
        config.write_text("", encoding="utf-8")
        good = "keep" + "@example.invalid"
        env = dict(os.environ, HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(config),
                   GIT_AUTHOR_NAME="Dev", GIT_COMMITTER_NAME="Dev", GIT_AUTHOR_EMAIL=good, GIT_COMMITTER_EMAIL=good)

        def g(*args):
            return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True,
                                  env=env)
        g("init", "-q")
        g("checkout", "-q", "-b", "main")
        (repo / "tests").mkdir()
        (repo / "tests" / "test_docs.py").write_text(
            "import re\n\nFORBIDDEN = [\n    ('zz' + 'qq', re.compile('zz' + 'qq')),\n]\n\n\n"
            "def forbidden_exempt(rel, label, line):\n    return False\n", encoding="utf-8")
        (repo / "README.md").write_text("hello\n", encoding="utf-8")
        g("add", "-A")
        g("commit", "-q", "-m", "base")
        g("update-ref", "refs/remotes/origin/main", "HEAD")
        (repo / ".claude").mkdir()
        (repo / ".claude" / "devenv.local.md").write_text("## paths\nimprove_root: .work/imp\n", encoding="utf-8")
        seal = repo / ".work" / "imp" / "state" / "dispatch-seal" / "demo.json"
        seal.parent.mkdir(parents=True)
        seal.write_text("{}\n", encoding="utf-8")
        g("add", "-f", ".work")
        g("commit", "-q", "-m", "feat: z")
        proc = subprocess.run([sys.executable, str(SCRIPTS / "publish_check.py"), "--base", "origin/main", "--email",
                               good], capture_output=True, text=True, encoding="utf-8", cwd=str(repo), env=env,
                              timeout=120)
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("publish: index tracks .work/imp/state/dispatch-seal/demo.json", proc.stdout)


class TestSortedKeys(Base):
    """Decision 8: a `cannot be checked` line is confirmed by no key, and the lines the keys covered are kept in the
    closed marker and shown per key (/tmp/valsec/lab/e7.py E9, e9.py E9b)."""

    def test_another_worktree_that_cannot_be_checked_is_never_confirmed(self):  # E9b
        third = self.tmp / "wt3"
        git(self.top, "worktree", "add", "-q", "-b", "feat/other", str(third))
        path = self.ready()
        gitdir = Path(git(third, "rev-parse", "--absolute-git-dir").stdout.strip())
        (gitdir / "index").write_bytes(b"broken")
        line = f"close: worktree {third}: cannot be checked (git status failed)"
        self.refuses(path, line)
        out = self.refuses(path, line, flags=("--judged", "C8", "--sorted", str(third), "--reason", "x"))
        self.assertNotIn("CONFIRMED (--sorted): worktree", out)

    def test_a_listed_tree_that_cannot_be_checked_is_never_confirmed(self):
        path = self.ready()
        (self.top / ".git" / "worktrees" / "wt" / "index").write_bytes(b"broken index")
        self.refuses(path, "close: ../wt: cannot be checked", flags=("--judged", "C8", "--sorted", "../wt",
                                                                     "--reason", "x"))

    def test_the_lines_a_key_covered_are_kept_and_shown(self):  # E9
        path = self.ready()
        (self.wt / "scripts" / "y.py").write_text("y = 666\n", encoding="utf-8")
        (self.wt / "hooks.json").write_text("{}\n", encoding="utf-8")
        out = self.closes(path, "--judged", "C8", "--sorted", "../wt,no-such-branch", "--reason", "x")
        lines = ["close: CONFIRMED (--sorted): ../wt: hooks.json changed outside the write list",
                 "close: CONFIRMED (--sorted): ../wt: scripts/y.py changed outside the write list"]
        for line in lines:
            self.assertIn(line, out)
        self.assertIn("close: sorted key ../wt: 2 lines", out)
        self.assertIn("close: sorted key no-such-branch: 0 lines", out)
        marker = json.loads(self.marker().read_text(encoding="utf-8"))
        self.assertEqual(lines, marker["confirmed"])


class TestAmendPrint(Base):
    """Decisions 5 and 6 (/tmp/valsec/lab/e7.py E6, E7): with `--order-amended` the appended lines and every widened
    item are shown; a verdict no review round recorded fails, and an implementation tier may not write one."""

    def test_the_appended_lines_and_the_widening_are_shown(self):  # E6
        path = self.ready()
        (self.wt / "scripts" / "y.py").write_text("y = 666\n", encoding="utf-8")
        with path.open("a", encoding="utf-8") as fh:
            fh.write("\n## 발주 뒤 변경\n- C2의 대상 설명을 고침(메인)\n")
            fh.write("- 쓰기 목록 확대: (worktree `../wt` 안) `scripts/`\n")
        out = self.closes(path, "--judged", "C8", "--order-amended")
        for line in ("close: main to sort: amended: ## 발주 뒤 변경",
                     "close: main to sort: amended: - C2의 대상 설명을 고침(메인)",
                     "close: main to sort: amended: - 쓰기 목록 확대: (worktree `../wt` 안) `scripts/`",
                     "close: main to sort: amended: widened: ../wt: `scripts/`"):
            self.assertIn(line, out)

    def test_an_unrecorded_verdict_fails_and_an_implementation_tier_cannot_write_one(self):  # E7
        path = self.dispatch()
        self.work()
        for suffix in ("verdict", "judge-verdict"):
            (self.area / f"demo-{suffix}.md").write_text(tdc.VERDICT, encoding="utf-8")
        self.refuses(path, "C5 · verdict · FAIL · .improve/engine/demo-verdict.md: not recorded in review-rounds.tsv",
                     "C6 · verdict · FAIL · .improve/engine/demo-judge-verdict.md: not recorded")
        data = {"session_id": "00000000-0000-4000-8000-000000000001", "cwd": str(self.top),
                "hook_event_name": "PreToolUse", "tool_name": "Write", "tool_use_id": "toolu_1",
                "agent_id": "a0123456789abcdef", "agent_type": "executor" + "-high",
                "tool_input": {"file_path": str(self.area / "demo-verdict.md"), "content": tdc.VERDICT}}
        root = self.tmp / "claude"
        root.mkdir()
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        proc = subprocess.run([sys.executable, str(SCRIPTS / "hook_read.py"), "--root", str(root)],
                              input=json.dumps(data), capture_output=True, text=True, encoding="utf-8",
                              cwd=str(self.top), env=env, timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        spec = json.loads(proc.stdout).get("hookSpecificOutput") or {}
        self.assertEqual("deny", spec.get("permissionDecision"))
        self.assertIn("verdict", spec.get("permissionDecisionReason", ""))


class TestRecordsClosedMarker(Base):
    """Decision 11: `records.py add` takes a Completed row of an order sealed in the area only when its closed
    marker is there and is not an abandoned one; Active and Superseded rows are taken."""

    def add(self, report, status):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        return subprocess.run([sys.executable, str(SCRIPTS / "records.py"), "add", str(self.top), "engine", report,
                               status, "x"], capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)

    def setUp(self):
        super().setUp()
        (self.area / "_tech-debt.md").write_text("# debt\n\n## Resolved\n", encoding="utf-8")  # records.py's pair

    def test_completed_needs_the_closed_marker(self):
        path = self.ready()
        proc = self.add("demo", "Completed")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("closed marker", proc.stderr)
        self.assertNotIn("| demo |", self.registry.read_text(encoding="utf-8"))
        self.assertEqual(0, self.add("demo-order", "Active").returncode)
        self.assertEqual(0, self.add("free", "Completed").returncode)  # no seal: not an order of the check
        self.closes(path, "--judged", "C8")
        proc = self.add("demo", "Completed")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def test_the_report_forms_name_the_order(self):  # mutant m33, judge M (backticks)
        self.ready()
        for report in ("demo-order", "`demo`", "demo-order.md"):
            with self.subTest(report=report):
                proc = self.add(report, "Completed")
                self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)

    def test_an_unreadable_seal_or_marker_counts(self):  # mutant m34, judge M
        self.ready()
        self.seal_path().write_text("not json", encoding="utf-8")
        self.assertEqual(6, self.add("demo", "Completed").returncode)
        self.dispatch("other")
        (self.seal_path().parent / "other.closed").write_text("", encoding="utf-8")
        proc = self.add("other", "Completed")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("not one dispatch close wrote", proc.stderr)

    def test_a_linked_worktree_reads_the_main_worktrees_seals(self):  # judge M
        (self.top / ".claude" / "devenv.local.md").write_text("## paths\nrecords_root: docs/records\n",
                                                             encoding="utf-8")
        area = self.top / "docs" / "records" / "engine"
        area.mkdir(parents=True)
        (area / "_registry.md").write_text("# registry\n\n| report | status | summary |\n|---|---|---|\n",
                                           encoding="utf-8")
        (area / "_tech-debt.md").write_text("# debt\n\n## Resolved\n", encoding="utf-8")
        (area / "demo-plan-goal-verdict.md").write_text(tdc.GOAL, encoding="utf-8")
        git(self.top, "add", "docs")
        self.commit(self.top, "records")
        git(self.wt, "merge", "-q", "--ff-only", self.main_branch())
        (self.wt / ".claude").mkdir(exist_ok=True)
        shutil.copy(self.top / ".claude" / "devenv.local.md", self.wt / ".claude" / "devenv.local.md")
        order = self.order(text=self.text().replace(".improve/engine/", "docs/records/engine/"), folder=area)
        self.assertEqual(0, self.run_check("order", str(order)).returncode)
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        proc = subprocess.run([sys.executable, str(SCRIPTS / "records.py"), "add", str(self.wt), "engine", "demo",
                               "Completed", "x"], capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("closed marker", proc.stderr)

    def test_audit_and_the_next_order_name_a_completed_row_without_a_marker(self):  # first verdict M
        self.ready()
        with self.registry.open("a", encoding="utf-8") as fh:  # written into the file directly
            fh.write("| `demo` | Completed 2026-01-01 10:00 | done |\n")
        proc = self.run_check("audit", str(self.area))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("audit: demo has a Completed registry row but no closed marker", proc.stdout)
        self.fails(self.order("next"), "order: demo has a Completed registry row but no closed marker")

    def test_an_abandoned_order_takes_superseded_only(self):
        other = self.dispatch("other")
        self.assertEqual(0, self.run_check("close", "--abandon", "--reason", "stopped", str(other)).returncode)
        proc = self.add("other", "Completed")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("abandoned", proc.stderr)
        self.assertEqual(0, self.add("other", "Superseded").returncode)


class TestGitFailure(Base):
    """Decision 9: a git command that fails is `cannot be checked`, never zero or an empty list (close runs in
    process with git_out failing for one command); decision 4: a timed out run row gets SIGTERM, then SIGKILL."""

    def close_failing(self, path, failing, sorted_keys=(), reason=None):
        real = dc.git_out

        def fake(where, *args):
            return None if failing(args) else real(where, *args)
        dc.git_out = fake
        self.addCleanup(setattr, dc, "git_out", real)
        here = os.getcwd()
        os.chdir(self.top)
        self.addCleanup(os.chdir, here)
        code, lines = dc.close(path, self.home, {"C8"}, False, 60, set(sorted_keys), reason)
        return code, "\n".join(lines)

    def test_a_branch_count_that_cannot_be_read_cannot_be_checked(self):
        path = self.dispatch(text=self.text().replace(" ; (엔진 저장소 안)", " · 브랜치 `feat/x`(커밋 1개) ; (엔진 저장소 안)"))
        self.work()
        self.review()
        self.commit(self.wt, "x")
        self.closes(path, "--judged", "C8")
        code, out = self.close_failing(path, lambda a: a[:1] == ("rev-list",) and "--count" in a, ("feat/x",), "x")
        self.assertEqual(6, code, out)
        self.assertIn("close: branch feat/x: cannot be checked (git rev-list failed)", out)
        self.assertNotIn("CONFIRMED (--sorted): branch", out)

    def test_branches_and_worktrees_that_cannot_be_listed_cannot_be_checked(self):
        path = self.ready()
        code, out = self.close_failing(path, lambda a: a[:1] == ("for-each-ref",))
        self.assertEqual(6, code, out)
        self.assertIn("close: branches: cannot be checked (git for-each-ref failed)", out)
        self.assertNotIn("is gone outside the write list", out)
        code, out = self.close_failing(path, lambda a: a[:2] == ("worktree", "list"))
        self.assertEqual(6, code, out)
        self.assertIn("close: worktrees: cannot be checked (git worktree list failed)", out)

    @unittest.skipUnless(os.name == "posix", "process groups and SIGTERM")
    def test_a_timed_out_row_gets_sigterm_first(self):
        flag = self.tmp / "term"
        script = ("import signal, sys, time\n"
                  "def h(*a):\n"
                  f"    open({str(flag)!r}, 'w').write('term')\n"
                  "    sys.exit(0)\n"
                  "signal.signal(signal.SIGTERM, h)\n"
                  "time.sleep(30)\n")
        self.assertIsNone(dc.run_command([sys.executable, "-c", script], self.tmp, 2))
        self.assertTrue(flag.is_file())

    @unittest.skipUnless(os.name == "posix", "process groups and SIGTERM")
    def test_a_row_that_ignores_sigterm_is_killed_after_the_grace(self):
        script = "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\ntime.sleep(60)\n"
        start = time.monotonic()
        self.assertIsNone(dc.run_command([sys.executable, "-c", script], self.tmp, 1))
        self.assertLess(time.monotonic() - start, 15)

    @unittest.skipUnless(os.name == "posix", "process groups and sessions")
    def test_a_row_whose_pipes_another_session_holds_ends(self):  # decision 20
        pid = self.tmp / "pid"
        script = ("import subprocess, sys, time\n"
                  "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'],"
                  " start_new_session=True)\n"
                  f"open({str(pid)!r}, 'w').write(str(child.pid))\n"
                  "time.sleep(60)\n")

        def stop():
            try:
                os.kill(int(pid.read_text(encoding="utf-8")), signal.SIGKILL)
            except (OSError, ValueError):
                pass
        self.addCleanup(stop)
        start = time.monotonic()
        self.assertIsNone(dc.run_command([sys.executable, "-c", script], self.tmp, 1))
        self.assertLess(time.monotonic() - start, 25)

    def test_a_git_failure_at_the_seal_writes_no_seal(self):  # mutant m29
        path = self.order()
        real = dc.git_out
        dc.git_out = lambda where, *args: None if args[:2] == ("worktree", "list") else real(where, *args)
        self.addCleanup(setattr, dc, "git_out", real)
        here = os.getcwd()
        os.chdir(self.top)
        self.addCleanup(os.chdir, here)
        self.assertEqual(3, dc.main(["order", str(path), "--home", str(self.home)]))
        self.assertFalse(self.seal_path().exists())


class TestGateModulesAndW4(Base):
    """Decisions 10 and 13: the gate module list, the W4 parentheses (mutant m8 of the session review), a NUL in the
    raised-by evidence path, the X0 docstring, the reseal reason on one line, and one place for the warning lines."""

    GATES = ("scripts/dispatch_check.py", "scripts/hook_agent.py", "scripts/hook_read.py", "scripts/evidence_seal.py",
             "scripts/review_rounds.py", "scripts/lane_ledger.py", "scripts/publish_check.py",
             "scripts/records_move.py", "scripts/hook_return.py", "scripts/hook_context.py",
             "scripts/review_exempt.py", "scripts/agent_def.py", "scripts/rules_layer.py")

    def test_the_gate_module_list_is_pinned(self):
        # gradeplan G2: the engine holds no gate module list; a project declares its gate paths in `## grade-gates`
        self.assertFalse(hasattr(dc, "GATE_MODULES"))
        for rel in self.GATES:
            self.assertTrue((ROOT / rel).is_file(), rel)

    def grade_three(self, extra):
        text = tdc.Case.text(self, "demo").replace("등급: ④", "등급: ③")
        text = "\n".join(ln for ln in text.splitlines() if not ln.startswith("- C10 ·")) + "\n"
        text = text.replace("역할: worker-a · opus · high\n", f"역할: worker-a · opus · high\n{extra}\n")
        proc = self.run_check("order", "--dry-run", str(self.order(text=text)))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return [ln for ln in proc.stdout.splitlines() if ln.startswith("WARNING: Upgrade basis")]

    def test_w4_reads_no_value_inside_parentheses(self):
        self.assertEqual(1, len(self.grade_three("상향 근거: ①")))
        for extra in ("상향 근거: ② (①, ④ 아님)", "상향 근거: ② (참고, ① 아님)", "상향 근거: ② (예: ②/① 아님)"):
            with self.subTest(extra=extra):
                self.assertEqual([], self.grade_three(extra))

    def test_a_nul_in_the_evidence_path_is_a_failure_line(self):
        text = self.text().replace("역할: worker-a · opus · high\n",
                                   "역할: worker-a · opus · high\n올린 계기: T1 · .improve/engine/x\x00-return.md · "
                                   "더한 것: 구현 뒤 검수 1\n")
        proc = self.run_check("order", "--dry-run", str(self.order(text=text)))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertTrue(lines and all(ln.startswith("order: ") or ln == "grade: proposed ② (1 code path) · header ④"
                                      for ln in lines), proc.stdout + proc.stderr)  # gradeplan G5
        self.assertTrue(any("올린 계기" in ln for ln in lines), proc.stdout)

    def test_the_x0_docstring_names_o14(self):
        line = next(ln for ln in dc.__doc__.splitlines() if ln.strip().startswith("X0"))
        self.assertIn("O14", line)

    def test_a_reseal_reason_is_one_line_without_control_characters(self):  # probe 10.04, e9.py E10
        path = self.dispatch()
        for reason in ("refused\nWARNING: [devenv] fake line", "a\rb", "a\x1b[2Kb", "a b", "a‮b"):
            with self.subTest(reason=reason):
                self.assertEqual(2, self.run_check("order", "--reseal", reason, str(path)).returncode)
        self.assertEqual(1, len(json.loads(self.seal_path().read_text(encoding="utf-8"))["entries"]))

    def test_the_gate_takes_the_warning_lines_from_the_order_check(self):
        hook = load_file("hook_agent_cumfix2", SCRIPTS / "hook_agent.py")
        self.assertEqual(dc.GRADE_WARNINGS, hook.GRADE_WARNINGS)
        self.assertEqual(dc.SKIPPED_WARNING.pattern, hook.SKIPPED_WARNING.pattern)
        text = (SCRIPTS / "hook_agent.py").read_text(encoding="utf-8")
        self.assertNotIn("heavy grade on docs only", text)
        self.assertNotIn("grade warnings skipped \\(", text)


if __name__ == "__main__":
    unittest.main()
