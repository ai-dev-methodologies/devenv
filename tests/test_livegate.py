"""Tests for the live gate: the `live` closure row, the `## live-gate` section of the project layer, `dispatch live
record` and its ledger, and what `order`, `close`, `merge` and `plan` do with them.

A live result is the outcome of the scenarios of an order run for real at one commit. The names P<n> and N<n> are the
scenarios of the design memo. The cases build on the sandbox of tests/test_dispatch_merge.py (MergeCase: a git
repository with an ignored improve layer and a linked worktree `../wt` on branch `feat/x`); the order here writes
scripts/x.py on that branch with one commit and, unless a case says otherwise, holds the row LIVE_ROW.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dispatch_merge as merge  # noqa: E402  the sandbox helpers; its test classes are not imported
from test_dispatch_check import RETURN, ROOT, git  # noqa: E402

HOOK = ROOT / "scripts" / "hook_read.py"
BASH_FIXTURE = ROOT / "tests" / "fixtures" / "hooks" / "read_bash.json"
LAYER = "## paths\nrecords_root: .improve\n"
LIVE_ROW = "- C9 · live: `feat/x` → green >= 3"
GATE = "\n## live-gate\nlive: scripts/**\n"
TEMPLATE = "Live result: order demo · commit <"  # the line `live record` prints for the session that ran the scenarios
NAMED = re.compile(r"live(?: row| result| record|: )|· live ·")  # words of the live gate, whatever the paths hold
AS_USER = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")


def evidence_seal():
    spec = importlib.util.spec_from_file_location("evidence_seal_live", ROOT / "scripts" / "evidence_seal.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LiveCase(merge.MergeCase):
    def text(self, name="demo", live=LIVE_ROW, items="`scripts/x.py` · 브랜치 `feat/x`(커밋 1개)"):
        text = super().text(name)
        line = next(ln for ln in text.splitlines() if ln.startswith("쓰기 목록:"))
        text = text.replace(line, f"쓰기 목록: (worktree `../wt` 안) {items} ; "
                                  f"(엔진 저장소 안) `.improve/engine/{name}-return.md`")
        last = next(ln for ln in text.splitlines() if ln.startswith("- C8 "))
        return text.replace(last, f"{last}\n{live}") if live else text

    def layer(self, extra="", name="devenv.local.md"):
        (self.top / ".claude" / name).write_text((LAYER if name == "devenv.local.md" else "") + extra,
                                                 encoding="utf-8")

    def work(self, name="demo", ret=RETURN):
        """The lane's one commit and its return."""
        self.put(self.wt, {"scripts/x.py": "x = 2\n"}, "work")
        (self.area / f"{name}-return.md").write_text(ret, encoding="utf-8")

    def worked(self, live=LIVE_ROW):
        """demo sealed (with the live row, or without one), worked and reviewed. The order path."""
        def build():
            path = self.dispatch(text=self.text(live=live))
            self.work()
            self.review()
            return path
        return self.stage("worked" if live else "worked-plain", build)

    def without_the_row_it_closes(self):
        """The same order without its live row closes; then the sandbox is the one with the row. The order path."""
        self.closes(self.worked(live=None), "--judged", "C8")
        self.setUp()  # an empty sandbox again
        return self.worked()

    def tip(self):
        return self.head(self.wt)

    def line(self, green=3, red=0, unrun=0, commit=None, order="demo"):
        return f"Live result: order {order} · commit {commit or self.tip()} · green {green} · red {red} · unrun {unrun}"

    def result(self, *lines):
        path = self.tmp / "result.md"
        path.write_text("# scenarios\n\n" + "\n".join(lines) + "\n\nnotes\n", encoding="utf-8")
        return path

    def live(self, path, result):
        return self.run_check("live", "record", str(path), str(result))

    def recorded(self, path, green=3, red=0, unrun=0):
        proc = self.live(path, self.result(self.line(green, red, unrun)))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return proc.stdout

    @property
    def ledger(self):
        return self.seals / "live.jsonl"

    def rows(self):
        return [json.loads(ln) for ln in self.ledger.read_text(encoding="utf-8").splitlines()]

    def unrecorded(self, path, result, *needles, code=6):
        """`live record` refuses with a `live: ` line that holds each needle and changes nothing beside the seals."""
        def state():
            return {str(p): p.read_bytes() for p in self.seals.rglob("*") if p.is_file()} if self.seals.is_dir() else {}
        before = state()
        proc = self.live(path, result)
        self.assertEqual(code, proc.returncode, proc.stdout + proc.stderr)
        self.assertTrue(proc.stdout.startswith("live: "), proc.stdout + proc.stderr)
        for needle in needles:
            self.assertIn(needle, proc.stdout)
        self.assertEqual(before, state())
        return proc.stdout

    def row_line(self, out):
        found = [ln for ln in out.splitlines() if ln.startswith("C9 · live · ")]
        self.assertEqual(1, len(found), out)
        return found[0]

    def live_fails(self, path, *needles, flags=("--judged", "C8")):
        """The close fails on the live row alone, and the row's line holds each needle."""
        out = self.refuses(path, flags=flags)
        self.assertEqual("close: FAIL 1", out.splitlines()[-1], out)
        row = self.row_line(out)
        self.assertTrue(row.startswith("C9 · live · FAIL · "), row)
        for needle in needles:
            self.assertIn(needle, row)
        self.assertFalse(self.marker().exists())
        return row


class OrderTests(LiveCase):
    def refused(self, text, *needles):
        proc = self.run_check("order", str(self.order(text=text)))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        for needle in needles:
            self.assertIn(needle, proc.stdout)
        self.assertFalse((self.seals / "demo.json").exists())
        return proc.stdout

    def order_passes(self, text, *notes):
        proc = self.run_check("order", "--dry-run", str(self.order(text=text)))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        found = [ln for ln in proc.stdout.splitlines() if ln.startswith("order: note: ")]
        self.assertEqual(len(notes), len(found), proc.stdout)
        for note, line in zip(notes, found):
            self.assertIn(note, line)
        return proc.stdout

    def test_p0_p1_a_gated_path_without_a_live_row_is_refused(self):
        self.layer(GATE)
        out = self.refused(self.text(live=None), "order: live row missing", "live: `feat/x` → green >= ")
        self.assertEqual(1, sum(ln.startswith("order: ") for ln in out.splitlines()), out)
        self.order_passes(self.text())

    def test_n1_without_the_section_an_order_reads_as_before(self):
        proc = self.run_check("order", "--dry-run", str(self.order(text=self.text(live=None))))
        self.assertEqual((0, ["order: PASS demo", "grade: proposed ② (1 code path) · header ④"], ""),
                         (proc.returncode, proc.stdout.splitlines(), proc.stderr))

    def test_a_path_no_live_glob_matches_asks_for_no_row(self):
        self.layer("\n## live-gate\nlive: skills/**\n")
        self.order_passes(self.text(live=None))

    def test_only_an_implementation_order_is_asked_for_the_row(self):
        self.layer(GATE)
        self.order_passes(self.text(live=None).replace("단계: 구현", "단계: 검증"))

    def test_the_row_takes_one_branch_of_the_write_list_and_a_count_of_one_or_more(self):
        for row, needle in (("- C9 · live: `feat/other` → green >= 3", "C9: live names one branch"),
                            ("- C9 · live: `feat/x` (all) → green >= 3", "C9: live names one branch"),
                            ("- C9 · live: feat/x → green >= 3", "C9: live names one branch"),
                            ("- C9 · live: `feat/x` → green >= 0", "C9: live expects green >= <n>"),
                            ("- C9 · live: `feat/x` → green >= 03", "C9: live expects green >= <n>"),
                            ("- C9 · live: `feat/x` → green 3", "C9: live expects green >= <n>"),
                            ("- C9 · live: `feat/x` → green >= 3 or so", "C9: live expects green >= <n>"),
                            (LIVE_ROW + "\n- C10 · live: `feat/x` → green >= 1", "C10: a second live row")):
            with self.subTest(row=row):
                self.refused(self.text(live=row), needle)

    def test_the_row_names_the_branch_the_live_paths_are_on(self):
        self.layer(GATE)
        git(self.top, "branch", "feat/y")
        self.refused(self.text(live=None, items="`scripts/x.py`"), "order: live row missing", "names no branch")
        text = self.text(live="- C9 · live: `feat/y` → green >= 3").replace(
            "(엔진 저장소 안) ", "(엔진 저장소 안) 브랜치 `feat/y`(커밋 1개) · ")
        self.refused(text, "order: live row names feat/y", "feat/x")
        both = self.text(items="`scripts/x.py` · 브랜치 `feat/x`(커밋 1개) · 브랜치 `feat/y`(커밋 1개)")
        self.refused(both, "order: live row", "feat/x, feat/y", "split the order")

    def test_a_wrong_line_is_refused_with_its_number_and_an_empty_section_gives_a_note(self):
        self.layer("\n## live-gate\nlive: scripts/**\ngate: scripts/x.py\n")
        self.refused(self.text(), "`## live-gate`", "line 6", "not a `live: <glob>` line")
        self.layer("\n## live-gate\nlive: ../x.py\n")
        self.refused(self.text(), "line 5", ".. part")
        self.layer("\n## live-gate\nlive: scripts\\**\n")
        self.refused(self.text(live=None), "line 5", "backslash")
        self.layer("\n## live-gate\n")
        self.order_passes(self.text(live=None), "holds no `live: <glob>` line")

    def test_the_tracked_file_is_read_as_grade_gates_is(self):
        self.layer("## live-gate\nlive: scripts/**\n", "devenv.md")
        self.refused(self.text(live=None), "order: live row missing")
        self.layer("\n## live-gate\nlive: skills/**\n")  # the local section wins whole, and a note says so
        self.order_passes(self.text(live=None), "`## live-gate` in ")

    def test_a_heading_that_only_looks_like_the_section_is_refused(self):
        for text, line in (("  ## live-gate\n  live: scripts/**\n", 5), ("### live-gate\nlive: scripts/**\n", 5),
                           ("## live-gates\nlive: scripts/**\n", 5)):
            with self.subTest(text=text):
                self.layer("\n## values\n" + text)
                self.refused(self.text(live=None), f"line {line} is not a `## live-gate` heading")
        self.layer("\n```\n  ## live-gate\n  live: scripts/**\n```\n")
        self.order_passes(self.text(live=None))

    def test_a_live_folder_that_holds_the_records_leaves_out_the_order_records_only(self):
        docs = self.top / "docs" / "engine"
        docs.mkdir(parents=True)
        (docs / "_registry.md").write_text("# registry\n", encoding="utf-8")
        (self.top / ".claude" / "devenv.local.md").write_text(
            "## paths\nrecords_root: docs\n\n## live-gate\nlive: docs/**\n", encoding="utf-8")
        text = self.text(live=None).replace(".improve/engine/", "docs/engine/").replace("등급: ④", "등급: ②")
        text = "\n".join(ln for ln in text.splitlines() if not ln.startswith(("- C6 ", "선행:"))) + "\n"
        for item, needle in (("docs/guide.md", "live row missing: the write list holds 1 live path"), ("scripts/x.py", None)):
            with self.subTest(item=item):
                path = self.order(text=text.replace("`scripts/x.py`", f"`{item}`"), folder=docs)
                proc = self.run_check("order", "--dry-run", str(path))
                self.assertEqual(6 if needle else 0, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn(needle or "order: PASS demo", proc.stdout)

    def test_n1_an_order_that_only_quotes_the_placeholder_reads_as_before(self):
        text = self.text(live=None).replace("1. 시험을 먼저 쓴다.", "1. `<<live-scenarios>>`를 읽는다.\n\n```\n"
                                            "- C9 · live: `feat/x` → green >= <<live-scenarios>>\n```")
        self.assertIn("<<live-scenarios>>", text)
        self.order_passes(text)

    def test_n1_a_layer_file_that_cannot_be_read_says_what_it_said(self):
        self.layer("\n## grade-gates\ngate: skills/x.py\n")
        (self.top / ".claude" / "devenv.md").write_bytes(b"## x\n\xff\n")
        self.order_passes(self.text(live=None))
        (self.top / ".claude" / "devenv.md").unlink()
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / "handoff-rules.local.md").write_bytes(b"## x\n\xff\n")
        self.order_passes(self.text(live=None), "rules file unreadable")

    def test_the_user_layer_section_is_not_read(self):
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / "devenv.local.md").write_text("## live-gate\nlive: scripts/**\n", encoding="utf-8")
        self.order_passes(self.text(live=None), "only the project layer")


class RecordTests(LiveCase):
    def watched(self):
        return evidence_seal().targets(self.home / ".claude", self.tmp / "state", cwd=self.top, home=self.home,
                                       plugin_root=None)

    def stop_changes(self, before):
        """The Stop compare's changes of this repository since the fingerprint `before`."""
        seal = evidence_seal()
        return seal.compare(before, seal.fingerprint(self.watched(), before))

    def test_a_record_is_appended_with_a_copy(self):
        path = self.worked()
        out = self.recorded(path, green=2, red=1)
        self.assertIn("live: RECORDED demo", out)
        self.assertIn("recorded as reported", out)
        [row] = self.rows()
        self.assertEqual(("demo", str(self.area), "feat/x", self.tip(), 2, 1, 0, 3),
                         tuple(row[k] for k in ("order", "area", "branch", "commit", "green", "red", "unrun", "k")))
        self.assertEqual((self.tmp / "result.md").read_bytes(), (self.seals / row["copy"]).read_bytes())
        inode, held = self.ledger.stat().st_ino, self.ledger.read_bytes()
        self.recorded(path)
        self.assertEqual(inode, self.ledger.stat().st_ino)
        self.assertTrue(self.ledger.read_bytes().startswith(held))
        self.assertEqual(2, len(self.rows()))

    def test_the_stop_compare_sees_no_change_after_a_record_and_a_merge_and_sees_a_rewrite(self):
        path = self.worked()
        before = evidence_seal().fingerprint(self.watched())
        self.recorded(path, green=2, red=1)
        self.assertEqual([], self.stop_changes(before))  # the first record makes the ledger
        self.assertEqual("append", self.watched().get(str(self.ledger)))
        before = evidence_seal().fingerprint(self.watched())
        self.recorded(path)
        self.assertEqual([], self.stop_changes(before))
        self.closes(path, "--judged", "C8")
        self.merges(path)
        before = evidence_seal().fingerprint(self.watched())
        self.assertNotIn(str(self.records), before)  # merges.jsonl is put in place anew by each merge: not watched
        self.save([dict(self.saved()[0], order="again")])
        self.assertEqual([], self.stop_changes(before))
        self.ledger.write_bytes(self.ledger.read_bytes().replace(b'"red": 1', b'"red": 0'))
        self.assertEqual([(str(self.ledger), "rewritten")], self.stop_changes(before))

    def test_the_result_line_is_exactly_one_and_names_the_tip(self):
        path = self.worked()
        tip, other = self.tip(), self.head()
        for lines, needle in (((), "holds no `Live result:` line"),
                              ((self.line(), self.line()), "holds 2 `Live result:` lines"),
                              ((self.line(), "- **Live result:** green 3"), "holds 2 `Live result:` lines"),
                              (("- 합계: 초록 30 · 빨강 3 · 못 돌림 5 / 38",), "holds no `Live result:` line"),
                              ((self.line(commit=tip[:7]),), "is not written as"),
                              ((self.line() + " · all fine",), "is not written as"),
                              ((self.line(red="no"),), "is not written as"),
                              ((self.line(green="\u0663"),), "is not written as"),
                              ((self.line(), "1. Live result: commit x · red 5"), "holds 2 `Live result:` lines"),
                              ((self.line(), "Final live result: red 5"), "holds 2 `Live result:` lines"),
                              ((self.line(), "Live  results: red 5"), "holds 2 `Live result:` lines"),
                              ((self.line(order="other"),), "is of the order other, not of demo"),
                              ((self.line(commit=other),), f"is of {other[:12]}, tip is {tip[:12]}")):
            with self.subTest(lines=lines):
                out = self.unrecorded(path, self.result(*lines), needle)
                self.assertIn(TEMPLATE, out)
                self.assertIn("rev-parse HEAD", out)

    def test_an_input_that_cannot_be_judged_is_refused_with_its_reason(self):
        path = self.worked()
        self.unrecorded(path, self.tmp / "none.md", "cannot be read", "none.md")
        self.unrecorded(path, self.tmp, "cannot be read")
        bad = self.tmp / "bad.md"
        bad.write_bytes(self.line().encode() + b"\n\xff\n")
        self.unrecorded(path, bad, "cannot be read", "UnicodeDecodeError")
        good = self.result(self.line())
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("green >= 3", "green >= 1"), encoding="utf-8")
        self.unrecorded(path, good, "changed after its seal", "--reseal")
        path.write_text(text, encoding="utf-8")
        self.ledger.mkdir()
        self.unrecorded(path, good, "live.jsonl", code=3)
        self.ledger.rmdir()
        git(self.wt, "checkout", "-q", "--detach")
        git(self.top, "branch", "-q", "-D", "feat/x")
        self.unrecorded(path, good, "branch feat/x cannot be read")

    def test_an_order_without_a_seal_or_a_live_row_takes_no_record(self):
        good = self.result(self.line())
        self.unrecorded(self.order(), good, "no seal for demo")
        plain = self.dispatch("plain", self.text("plain", live=None))
        self.unrecorded(plain, good, "has no live row", "--reseal")

    def test_p9_a_smaller_sum_at_the_same_commit_is_refused_with_the_way_out(self):
        path = self.worked()
        self.recorded(path, green=30, red=3, unrun=5)
        out = self.unrecorded(path, self.result(self.line(green=5)), "sum 5 < 38")
        for step in ("--reseal", "new commit", "every scenario left", "write the return again"):
            self.assertIn(step, out)
        self.recorded(path, green=38)
        path.write_text(path.read_text(encoding="utf-8").replace("green >= 3", "green >= 5"), encoding="utf-8")
        proc = self.run_check("order", "--reseal", "33 scenarios left out", str(path))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.unrecorded(path, self.result(self.line(green=5)), "sum 5 < 38")  # the reseal alone does not lift it
        git(self.wt, *AS_USER, "commit", "-q", "--allow-empty", "-m", "33 scenarios left out")
        self.recorded(path, green=5)

    def test_a_last_line_not_written_whole_is_no_result_and_never_becomes_one(self):
        path = self.worked()
        self.recorded(path, green=2, red=1)
        self.ledger.write_bytes(self.ledger.read_bytes()[:-1])  # an append that stopped before its line feed
        self.assertIn("no live record", self.row_line(self.refuses(path)))
        self.recorded(path)
        self.assertEqual(2, len(self.ledger.read_text(encoding="utf-8").splitlines()))
        self.assertNotIn("earlier red", self.row_line(self.closes(path, "--judged", "C8")))

    def test_usage(self):
        path = self.worked()
        for args in (("live", str(path)), ("live", "record", str(path)), ("live", "status", str(path), "x"),
                     ("live", "record", str(path), "x", "y"), ("live", "record", str(path), "x", "--dry-run")):
            with self.subTest(args=args[:2]):
                proc = self.run_check(*args)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("live record <order file> <result file>", proc.stderr)
        self.assertFalse(self.ledger.exists())


class CloseTests(LiveCase):
    def test_p2_without_a_record_the_order_neither_closes_nor_merges(self):
        path = self.without_the_row_it_closes()
        row = self.live_fails(path, "no live record", self.tip()[:12], "dispatch live record")
        self.assertIn("demo-order.md", row)
        self.refused(path, "demo is not closed")
        self.recorded(path)
        out = self.closes(path, "--judged", "C8")
        self.assertIn("recorded as reported", self.row_line(out))
        self.merges(path)

    def test_p3_a_red_record_fails_with_its_count_and_the_copy(self):
        path = self.without_the_row_it_closes()
        self.recorded(path, green=3, red=1)
        row = self.live_fails(path, "red 1", self.rows()[0]["copy"])
        self.assertNotIn("unrun", row)

    def test_p4_a_green_record_of_an_earlier_commit_does_not_close(self):
        path = self.without_the_row_it_closes()
        old = self.tip()
        self.recorded(path)
        git(self.wt, *AS_USER, "commit", "-q", "--amend", "-m", "work, written again")
        self.assertNotEqual(old, self.tip())
        self.live_fails(path, f"record is of {old[:12]}, tip is {self.tip()[:12]}")

    def test_p5_an_unrun_scenario_fails_with_the_way_out(self):
        path = self.without_the_row_it_closes()
        self.recorded(path, green=3, unrun=1)
        self.live_fails(path, "unrun 1", "--reseal", "new commit", "every scenario left", "write the return again")

    def test_p6_fewer_green_than_the_row_asks_fails(self):
        path = self.without_the_row_it_closes()
        self.recorded(path, green=1)
        self.live_fails(path, "green 1 < 3")

    def test_the_last_record_of_the_commit_wins_and_earlier_red_is_told(self):
        path = self.worked()
        self.recorded(path)
        self.recorded(path, green=2, red=2)
        self.live_fails(path, "green 2 < 3 · red 2")
        self.recorded(path, green=4)
        row = self.row_line(self.closes(path, "--judged", "C8"))
        self.assertTrue(row.startswith("C9 · live · PASS · green 4 · red 0 · unrun 0"), row)
        self.assertIn(f"earlier red: 2 at {self.tip()[:12]}", row)

    def test_a_copy_changed_or_gone_since_the_record_fails(self):
        path = self.worked()
        self.recorded(path)
        copy = self.seals / self.rows()[0]["copy"]
        kept = copy.read_bytes()
        copy.write_bytes(kept + b"more\n")
        self.live_fails(path, "is not the file recorded", copy.name)
        copy.unlink()
        self.live_fails(path, "cannot be read", copy.name)
        self.recorded(path)  # the same result recorded again puts the copy back
        self.assertEqual(kept, copy.read_bytes())
        self.closes(path, "--judged", "C8")

    def test_a_ledger_line_that_says_other_than_its_copy_fails(self):
        path = self.worked()
        self.recorded(path, green=3, red=1)
        kept = self.ledger.read_bytes()
        self.ledger.write_bytes(kept.replace(b'"red": 1', b'"red": 0'))
        self.live_fails(path, "line 1 of ", "does not say what the result copy says")

    def test_the_result_of_another_order_at_the_same_commit_does_not_count(self):
        path = self.worked()
        self.recorded(path)
        self.ledger.write_bytes(self.ledger.read_bytes().replace(b'"order": "demo"', b'"order": "other"'))
        self.live_fails(path, "no live record")

    def close_with(self, path, name, change):
        """The close in this process, `change()` run once right after its function `name` returned. (code, lines)."""
        dc = self.engine()
        real, left = getattr(dc, name), [change]

        def after(*args, **kwargs):
            got = real(*args, **kwargs)
            if left:
                left.pop()()
            return got
        setattr(dc, name, after)
        return dc.close(path, self.home, {"C8"}, False, 60)

    def test_a_branch_moved_while_the_close_runs_fails(self):
        path = self.worked()
        self.recorded(path)
        old = self.tip()
        code, lines = self.close_with(path, "branches", lambda: git(
            self.wt, *AS_USER, "commit", "-q", "--amend", "-m", "written again during the close"))
        self.assertEqual(6, code, lines)
        self.assertIn(f"close: live: branch feat/x moved during the close ({old[:12]} to {self.tip()[:12]}); close it "
                      f"again", lines)
        self.assertFalse(self.marker().exists())

    def test_a_red_result_recorded_while_the_close_runs_fails(self):
        path = self.worked()
        self.recorded(path)
        code, lines = self.close_with(path, "close_rows", lambda: self.recorded(path, green=2, red=1))
        self.assertEqual(6, code, lines)
        self.assertTrue(any(ln.startswith("close: live: the result recorded during the close is not green: green 2 < 3 "
                                          "· red 1") for ln in lines), lines)
        self.assertFalse(self.marker().exists())

    def test_a_tag_of_the_branch_name_does_not_stop_it(self):
        path = self.worked()
        git(self.top, "tag", "feat/x")  # git's short name of the branch is `heads/feat/x` from now on
        self.recorded(path)
        self.closes(path, "--judged", "C8")
        self.merges(path)

    def test_a_ledger_line_that_cannot_be_read_after_the_record_fails_until_a_new_record(self):
        path = self.worked()
        self.recorded(path)
        with self.ledger.open("ab") as fh:
            fh.write(b'{"order": "demo", "red')  # an append that stopped half way
        self.live_fails(path, "line 2", "cannot be read", "live record")
        self.recorded(path)
        self.assertEqual(3, len(self.ledger.read_text(encoding="utf-8").splitlines()))
        self.closes(path, "--judged", "C8")

    def test_the_dry_run_judges_the_live_row_and_writes_nothing(self):
        path = self.worked()
        proc = self.close(path, "--dry-run", "--judged", "C8")
        self.assertEqual((6, "close: DRY-RUN FAIL 1 (4 rows not run)"),
                         (proc.returncode, proc.stdout.splitlines()[-1]), proc.stdout)
        self.assertIn("no live record", self.row_line(proc.stdout))
        self.recorded(path)
        held = self.ledger.read_bytes()
        proc = self.close(path, "--dry-run", "--judged", "C8")
        self.assertEqual((0, "close: DRY-RUN PASS (4 rows not run)"),
                         (proc.returncode, proc.stdout.splitlines()[-1]), proc.stdout)
        self.assertEqual(held, self.ledger.read_bytes())

    def test_p11_an_order_sealed_before_the_section_closes_and_a_reseal_with_the_row_does_not(self):
        path = self.worked(live=None)
        self.layer(GATE)
        self.closes(path, "--judged", "C8")
        path.write_text(path.read_text(encoding="utf-8") + "\n## 발주 뒤 변경\n\n- 메모 한 줄\n", encoding="utf-8")
        self.refuses(path, "order: live row missing", flags=("--judged", "C8", "--order-amended"))
        path.write_text(self.text(), encoding="utf-8")
        proc = self.run_check("order", "--reseal", "the live gate is on", str(path))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.put(self.wt, {"scripts/x.py": "x = 3\n"}, "again")
        (self.area / "demo-return.md").write_text(RETURN, encoding="utf-8")
        self.assertIn("no live record", self.row_line(self.refuses(path)))

    def test_the_way_out_for_a_scenario_that_cannot_run_reaches_a_pass(self):
        path = self.worked()
        self.recorded(path, green=3, unrun=1)
        self.live_fails(path, "unrun 1")
        path.write_text(path.read_text(encoding="utf-8").replace("green >= 3", "green >= 2"), encoding="utf-8")
        proc = self.run_check("order", "--reseal", "scenario 4 cannot run here", str(path))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        git(self.wt, *AS_USER, "commit", "-q", "--allow-empty", "-m", "scenario 4 left out")
        self.recorded(path, green=2)
        (self.area / "demo-return.md").write_text(RETURN, encoding="utf-8")
        self.closes(path, "--judged", "C8")


class MergeTests(LiveCase):
    def closed_live(self):
        def build():
            path = self.worked()
            self.recorded(path)
            self.closes(path, "--judged", "C8")
            return path
        return self.stage("closed-live", build)

    def test_the_marker_holds_the_live_commit_and_the_merge_takes_only_the_tip(self):
        path = self.closed_live()
        marker = json.loads(self.marker().read_text(encoding="utf-8"))
        self.assertEqual({"branch": "feat/x", "commit": self.tip(), "k": 3}, marker["live"])
        other = self.head()
        self.edit_json(self.marker(), lambda d: d["live"].update(commit=other))
        self.refused(path, f"the closed marker of demo records the live result of {other[:12]}, not of the tip "
                           f"{self.tip()[:12]}")
        self.edit_json(self.marker(), lambda d: d.pop("live"))
        self.refused(path, "the closed marker of demo records no live result")
        self.edit_json(self.marker(), lambda d: d.update(live={"branch": "feat/x", "commit": self.tip(), "k": 3}))
        self.merges(path)

    def test_a_red_record_made_after_the_close_stops_the_merge(self):
        path = self.closed_live()
        self.recorded(path, green=2, red=1)
        self.refused(path, "the live result of feat/x is not green now: green 2 < 3 · red 1")

    def test_a_reseal_after_the_close_that_asks_for_more_stops_the_merge(self):
        path = self.closed_live()
        self.registry.write_text(self.registry.read_text(encoding="utf-8") + "| demo | Completed | x |\n",
                                 encoding="utf-8")
        path.write_text(path.read_text(encoding="utf-8").replace("green >= 3", "green >= 5"), encoding="utf-8")
        proc = self.run_check("order", "--reseal", "two more scenarios", str(path))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.refused(path, "the live result of feat/x is not green now: green 3 < 5")
        path.write_text(self.text(live=None), encoding="utf-8")
        self.refused(path, "the live row of demo is not the one it was closed with")

    def test_a_red_result_recorded_while_the_merge_runs_stops_it(self):
        path = self.closed_live()
        before, dc = self.head(), self.engine()
        real = dc.git_quiet

        def after(top, *args):
            got = real(top, *args)
            if args[0] == "update-index":  # the last step before the branch moves
                self.recorded(path, green=2, red=1)
            return got
        dc.git_quiet = after
        code, lines = dc.merge_order(path, self.home, False)
        self.assertEqual(6, code, lines)
        self.assertIn("merge: the live result of feat/x is not green now: green 2 < 3 · red 1", lines[0])
        self.assertEqual(before, self.head())
        self.assertFalse(self.records.exists())

    def test_n1_an_order_without_a_live_row_closes_and_merges_as_before(self):
        path = self.worked(live=None)
        self.assertNotRegex(self.closes(path, "--judged", "C8"), NAMED)
        self.assertNotIn("live", json.loads(self.marker().read_text(encoding="utf-8")))
        self.assertNotRegex(self.merges(path), NAMED)
        self.assertEqual([], sorted(p.name for p in self.seals.iterdir() if p.name.startswith("live")))


class EndToEndTests(LiveCase):
    """Ways of writing the write list that `order` does not read as a live path: each is followed to the commit that
    changes the live path, the close and the merge. A gate after `order` that stops it is pinned here."""

    def sealed(self, write, tree_line=True):
        self.layer(GATE)
        lines = [f"쓰기 목록: {write}" if ln.startswith("쓰기 목록:") else ln for ln in self.text(live=None).splitlines()
                 if tree_line or not ln.startswith("작업 트리:")]
        return self.dispatch(text="\n".join(lines) + "\n")

    def finished(self, path):
        self.review()
        return self.close(path, "--judged", "C8")

    def test_a_subfolder_named_as_the_tree_is_stopped_by_the_close(self):
        path = self.sealed("(worktree `../wt/scripts` 안) `x.py` · 브랜치 `feat/x`(커밋 1개) ; "
                           "(엔진 저장소 안) `.improve/engine/demo-return.md`")
        self.work()
        proc = self.finished(path)
        self.assertEqual(6, proc.returncode, proc.stdout)
        self.assertIn("close: ../wt/scripts: scripts/x.py changed outside the write list", proc.stdout)
        self.refused(path, "demo is not closed")

    def test_a_worktree_the_order_does_not_name_is_stopped_by_the_merge(self):
        path = self.sealed("(엔진 저장소 안) `../wt/scripts/x.py` · 브랜치 `feat/x`(커밋 1개) · "
                           "`.improve/engine/demo-return.md`", tree_line=False)
        self.work()
        self.assertEqual(0, self.finished(path).returncode)
        self.refused(path, "the closed marker of demo records no tree of the write list on feat/x")

    def test_a_link_in_a_live_folder_given_by_its_absolute_path_is_refused_by_the_order(self):
        # closed and merged without a live row before the order matched the path as written too
        (self.top / "lib").mkdir()
        (self.top / "lib" / "x.py").write_text("x = 1\n", encoding="utf-8")
        (self.top / "scripts" / "x.py").unlink()
        (self.top / "scripts" / "x.py").symlink_to("../lib/x.py")
        git(self.top, "add", "lib", "scripts")
        self.commit(self.top, "a link in scripts")
        git(self.wt, "merge", "-q", "--ff-only", self.main)
        with self.assertRaisesRegex(AssertionError, "order: live row missing"):
            self.sealed(f"(worktree `../wt` 안) `{self.wt}/scripts/x.py` · 브랜치 `feat/x`(커밋 1개) ; "
                        "(엔진 저장소 안) `.improve/engine/demo-return.md`")

    def test_a_live_path_widened_into_a_tree_without_a_branch_is_stopped_by_the_close_or_the_merge(self):
        for committed in (True, False):
            with self.subTest(committed=committed):
                if not committed:
                    self.setUp()
                path = self.worked()
                self.layer(GATE)
                self.recorded(path)
                with path.open("a", encoding="utf-8") as fh:
                    fh.write("\n## 발주 뒤 변경\n\n- 쓰기 목록 확대: (엔진 저장소 안) `scripts/y.py`\n")
                (self.top / "scripts" / "y.py").write_text("y = 2\n", encoding="utf-8")
                if committed:
                    self.commit(self.top, "y by hand")
                flags = ("--judged", "C8", "--order-amended")
                if committed:
                    self.refuses(path, f"close: branch {self.main} moved outside the write list", flags=flags)
                    self.refused(path, "demo is not closed")
                else:
                    self.closes(path, *flags)
                    self.refused(path, "the current tree has changes not committed")

    def test_a_reseal_that_asks_for_no_commit_and_fewer_scenarios_takes_no_result_of_the_same_commit(self):
        # recorded, closed and merged with two of three scenarios while a reseal lifted the sum check
        path = self.worked()
        self.recorded(path, green=2, red=1)
        text = path.read_text(encoding="utf-8").replace("green >= 3", "green >= 2").replace("커밋 1개", "커밋 0개")
        path.write_text(text, encoding="utf-8")
        proc = self.run_check("order", "--reseal", "one scenario left out", str(path))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.unrecorded(path, self.result(self.line(green=2)), "sum 2 < 3")


class PlanTests(LiveCase):
    HOLDER = "<<live-scenarios>>"

    def plan(self, name, paths, *flags):
        return self.run_check("plan", str(self.area), name, "--tree", "../wt", "--paths", paths, *flags)

    def test_a_gated_write_list_gets_the_row_and_an_unfilled_one_is_refused(self):
        self.layer(GATE)
        proc = self.plan("made", "scripts/x.py")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        path = self.area / "made-order.md"
        text = path.read_text(encoding="utf-8")
        row = f"live: `feat/x` → green >= {self.HOLDER}"
        self.assertRegex(text, r"(?m)^- C\d+ · " + re.escape(row) + "$")
        filled = text.replace(self.HOLDER, "3")
        for holder, value in (("<<clause>>", "1"), ("<<test-command>>", "x.py")):
            filled = filled.replace(holder, value)
        filled = re.sub(r"<<[a-z-]+>>", "sample", filled)
        path.write_text(filled.replace("green >= 3", f"green >= {self.HOLDER}"), encoding="utf-8")
        out = self.fails(path, "order: unfilled placeholder on line ")
        self.assertEqual(1, sum(ln.startswith("order: ") for ln in out.splitlines()), out)
        path.write_text(filled, encoding="utf-8")
        self.passes(path, "--dry-run")

    def test_an_ungated_write_list_gets_no_row(self):
        plain = self.plan("same", "scripts/x.py", "--dry-run")
        self.assertEqual(0, plain.returncode, plain.stdout + plain.stderr)
        self.assertNotIn("live: ", plain.stdout)
        self.layer("\n## live-gate\nlive: skills/**\n")
        self.assertEqual(plain.stdout, self.plan("same", "scripts/x.py", "--dry-run").stdout)

    def test_a_wrong_line_stops_the_plan(self):
        self.layer("\n## live-gate\nnot a line\n")
        proc = self.plan("wrong", "scripts/x.py")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("line 5: not a `live: <glob>` line", proc.stdout)
        self.assertNotIn("engine defect", proc.stdout)
        self.assertFalse((self.area / "wrong-order.md").exists())


class GuardTests(LiveCase):
    """The evidence guard as it stands already covers the ledger: no guard file changed for the live gate."""

    def decision(self, command, sub=False):
        data = json.loads(BASH_FIXTURE.read_text(encoding="utf-8"))
        data["cwd"] = str(self.top)
        data["tool_input"]["command"] = command
        if sub:
            data["agent_id"] = "a0123456789abcdef"
        proc = subprocess.run([sys.executable, str(HOOK), "--root", str(self.tmp / "root")], input=json.dumps(data),
                              capture_output=True, text=True, encoding="utf-8", cwd=str(self.top), timeout=60,
                              env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)))
        self.assertEqual(0, proc.returncode, proc.stderr)
        return (json.loads(proc.stdout).get("hookSpecificOutput") or {}).get("permissionDecision") \
            if proc.stdout.strip() else None

    def test_n2_n3_only_the_main_session_records_and_no_session_writes_the_ledger(self):
        self.dispatch(text=self.text(live=None))
        record = "python3 ~/.claude/scripts/devenv_engine.py dispatch live record .improve/engine/demo-order.md r.md"
        self.assertEqual("deny", self.decision(record, sub=True))
        self.assertIsNone(self.decision(record))
        for target in ("live.jsonl", "live/demo.md"):
            self.assertEqual("deny", self.decision(f"echo x >> .improve/state/dispatch-seal/{target}"), target)
        self.assertIsNone(self.decision("git merge --no-ff feat/x"))  # N3: a known limit


if __name__ == "__main__":
    unittest.main()
