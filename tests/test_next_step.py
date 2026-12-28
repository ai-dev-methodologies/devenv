"""Tests for scripts/next_step.py: the one next step of an order, read from its records.

Every case builds a git repository (integration branch `main`, an ignored `.improve` with an `engine` area), writes
the records the engine writes (seal, round ledger, lane record, closed marker, session transcripts) with chosen times
and runs the script with `--home` and HOME pointed at an empty folder.
"""
import ast
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "next_step.py"
ENTRY = "<python> ~/.claude/scripts/devenv_engine.py"
SID = "11111111-2222-3333-4444-555555555555"
NOW = int(time.time())
T0 = NOW - 10000  # the seal; later events count from it


def utc(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def git(cwd, *args, when=None):
    env = dict(os.environ)
    if when is not None:
        env["GIT_COMMITTER_DATE"] = env["GIT_AUTHOR_DATE"] = f"{when} +0000"
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=a@b", "-c", "user.name=a", *args],
                          capture_output=True, text=True, check=True, env=env).stdout.strip()


def load(name):
    spec = importlib.util.spec_from_file_location(f"next_step_test_{name}", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def order_text(name, grade, stage, prior, rows, branch):
    write = ("(worktree `../wt` 안) `scripts/x.py`" + (f" · 브랜치 `{branch}`(커밋 1개)" if branch else "")
             + f" ; (엔진 저장소 안) `.improve/engine/{name}-return.md`")
    body = [f"# 발주: SECRET-TITLE {name}", "", f"영역: engine · 등급: {grade} · 단계: {stage}",
            "목표: SECRET-GOAL. 조항: C-1", "등급 사유: SECRET-REASON", "역할: worker-a · opus · high",
            f"쓰기 목록: {write}", "작업 트리: `../wt`" + (f"(브랜치 `{branch}`)" if branch else ""),
            f"선행: {prior}", "", "## 종결 조건", "",
            "- C1 · run: `git -C ../wt status --porcelain` → 0줄"]
    for n, path in enumerate(rows, 2):
        body.append(f"- C{n} · verdict: `.improve/engine/{path}` → H 0")
    body += ["", "## 반환 형식", "", "첫 줄은 받은 추가 지시 수다.", "종결 조건의 run 행마다 `- C<n>`으로 시작하는 결과 줄을 쓴다.",
             "마지막 두 줄은 「주요 결정과 이유」와 「더 나은 길」로 시작한다.", "수정 패스는 커밋을 고쳐 쓰지 않고 새 커밋을 더한다."]
    return "\n".join(body) + "\n"


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.top = self.tmp / "proj"
        self.top.mkdir()
        git(self.top, "init", "-q", "-b", "main")
        (self.top / ".gitignore").write_text("/.improve/\n/.claude/devenv.local.md\n", encoding="utf-8")
        (self.top / ".claude").mkdir()
        (self.top / ".claude" / "devenv.local.md").write_text("## paths\nrecords_root: .improve\n", encoding="utf-8")
        git(self.top, "add", ".gitignore")
        git(self.top, "commit", "-q", "-m", "base", when=T0 - 5000)
        self.area = self.top / ".improve" / "engine"
        self.area.mkdir(parents=True)
        self.state = self.top / ".improve" / "state"
        self.seals = self.state / "dispatch-seal"
        self.seals.mkdir(parents=True)
        self.registry("")
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / "devenv.local.md").write_text("## review-rounds\nrounds: 3\n", encoding="utf-8")
        self.wt = self.tmp / "wt"
        git(self.top, "worktree", "add", "-q", "-b", "feat/x", str(self.wt))

    # --- records ------------------------------------------------------------------------------------------
    def registry(self, rows):
        (self.area / "_registry.md").write_text("# registry\n\n| report | status | summary |\n|---|---|---|\n" + rows,
                                                encoding="utf-8")

    def order(self, name="demo", grade="②", stage="구현", prior="없음", rows=None, branch="feat/x", age=0):
        rows = [f"{name}-verdict.md"] if rows is None else rows
        path = self.area / f"{name}-order.md"
        path.write_text(order_text(name, grade, stage, prior, rows, branch), encoding="utf-8")
        if age:
            os.utime(path, (NOW - age, NOW - age))
        return path

    def seal(self, name="demo", when=T0, area=None):
        data = {"area": str(area or self.area),
                "entries": [{"made": utc(when), "made_ns": when * 10 ** 9, "reason": None}]}
        (self.seals / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")

    def reseal(self, name="demo", when=T0 + 1000):
        path = self.seals / f"{name}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["entries"].append({"made": utc(when), "made_ns": when * 10 ** 9, "reason": "r"})
        path.write_text(json.dumps(data), encoding="utf-8")

    def verdict(self, file, h=0, record=True, when=T0 + 100, key=None):
        path = self.area / file
        path.write_text(f"# verdict {file}\nH {h} · M 0 · L 0\nSECRET-FINDING\n", encoding="utf-8")
        if record:
            self.record(file, h, when, key)
        return path

    def record(self, file, h, when, key=None):
        key = key or file.split("-verdict")[0]
        ledger = self.state / "review-rounds.tsv"
        text = ledger.read_text(encoding="utf-8") if ledger.exists() else ""
        rnd = sum(ln.startswith(key + "\t") for ln in text.splitlines()) + 1
        data = (self.area / file).read_bytes() if (self.area / file).exists() else f"{key}{rnd}".encode()
        text += "\t".join((key, str(rnd), str(h), "0", "0", hashlib.sha256(data).hexdigest(), utc(when),
                           f"review-archive/{key}-r{rnd}.md")) + "\n"
        ledger.write_text(text, encoding="utf-8")

    def returned(self, name="demo", when=T0 + 50):
        path = self.area / f"{name}-return.md"
        path.write_text("x\n", encoding="utf-8")
        os.utime(path, (when, when))

    def commit(self, when, message="work"):
        (self.wt / "scripts").mkdir(exist_ok=True)
        (self.wt / "scripts" / "x.py").write_text(f"# {message} {when}\n", encoding="utf-8")
        git(self.wt, "add", "scripts/x.py")
        git(self.wt, "commit", "-q", "-m", message, when=when)

    def merge(self):
        git(self.top, "merge", "-q", "--no-ff", "-m", "merge", "feat/x", when=T0 + 900)

    def sent(self, lane, when, order=None, verdict=None):
        targets = []
        if order:
            targets.append(f"order={self.area / f'{order}-order.md'}")
        if verdict:
            targets.append(f"verdict={self.area / verdict}")
        with (self.state / "lane-units.tsv").open("a", encoding="utf-8") as fh:
            fh.write("\t".join([lane, utc(when), *targets]) + "\n")

    def session(self, lane, prompt_at, state="running"):
        """A teammate lane of this session, with its last prompt at `prompt_at`."""
        folder = self.home / ".claude" / "projects" / "-p"
        subs = folder / SID / "subagents"
        subs.mkdir(parents=True, exist_ok=True)
        (folder / f"{SID}.jsonl").write_text(json.dumps({"type": "user", "cwd": str(self.top),
                                                         "message": {"content": "hi"}}) + "\n", encoding="utf-8")
        aid = f"a{lane}-0123456789abcdef"
        (subs / f"agent-{aid}.meta.json").write_text(json.dumps(
            {"agentType": "worker-a", "name": lane, "taskKind": "in_process_teammate"}), encoding="utf-8")
        records = [{"type": "user", "timestamp": utc(prompt_at), "message": {"content": "do it"}}]
        if state == "returned":
            records.append({"type": "assistant", "timestamp": utc(prompt_at + 10),
                            "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": "done"}]}})
        (subs / f"agent-{aid}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")

    def marker(self, name="demo", **extra):
        data = {"order": name, "closed": utc(T0 + 500), "first_closed": (T0 + 500) * 10 ** 9, **extra}
        (self.seals / f"{name}.closed").write_text(json.dumps(data), encoding="utf-8")

    def closed_row(self, *names):
        self.registry("".join(f"| {n} | Completed 2026-01-01 00:00 | ok |\n" for n in names or ("demo",)))

    def judged(self, file, written, recorded, h=1, key=None):
        """A verdict file last written at `written` and put in the ledger at `recorded`."""
        path = self.verdict(file, h=h, when=recorded, key=key)
        os.utime(path, (written, written))
        return path

    # --- running ------------------------------------------------------------------------------------------
    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "DEVENV_USAGE_LOG")}
        env.update(HOME=str(self.home), CLAUDE_CODE_SESSION_ID=SID, DEVENV_USAGE_LOG="off")
        env.update(extra)
        return {k: v for k, v in env.items() if v is not None}

    def run_next(self, target, env=None, script=SCRIPT):
        proc = subprocess.run([sys.executable, str(script), str(target), "--home", str(self.home)],
                              capture_output=True, text=True, encoding="utf-8", cwd=str(self.top),
                              env=env or self.env(), timeout=120)
        return proc

    def ask(self, name="demo", target=None):
        proc = self.run_next(target or self.area / f"{name}-order.md")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertGreaterEqual(len(lines), 1, proc.stderr)
        self.assertLessEqual(len(lines), 3, proc.stdout)
        self.assertNotIn("SECRET", proc.stdout)
        return lines[0], "\n".join(lines[1:])

    def first(self, start, name="demo"):
        line, rest = self.ask(name)
        self.assertTrue(line.startswith(start), f"{line!r} does not start with {start!r}\n{rest}")
        return line, rest


class DraftTests(Case):
    def test_a_draft_that_passes_the_check_is_dispatched(self):
        self.order()
        line, rest = self.first(f"next: {ENTRY} dispatch order ")
        self.assertIn("demo-order.md", line)
        self.assertNotIn("no other order", rest)

    def test_a_draft_with_a_format_failure_is_fixed_first(self):
        path = self.order()
        path.write_text(path.read_text(encoding="utf-8").replace("역할: worker-a · opus · high\n", ""),
                        encoding="utf-8")
        line, _ = self.first("main: ")
        self.assertIn("dispatch order --dry-run", line)

    def test_a_grade3_draft_asks_for_the_goal_review_and_then_the_seal(self):
        self.order(grade="③", prior="`.improve/engine/demo-goal-verdict.md`")
        line, _ = self.first("next: ")
        self.assertIn("dispatch plan", line)
        self.assertIn("--role goal", line)
        self.verdict("demo-goal-verdict.md", h=0)
        line, rest = self.first(f"next: {ENTRY} dispatch order ")
        self.assertIn("no other order is named in the prior line", rest)

    def test_a_goal_h_leaves_the_next_round_and_at_grade3_with_a_main_note_two_ways(self):
        self.order(grade="③", prior="`.improve/engine/demo-goal-verdict.md`")
        self.verdict("demo-goal-verdict.md", h=2)
        line, _ = self.first("next: ")
        self.assertIn("--role goal", line)
        (self.area / "main-demo.md").write_text("note\n", encoding="utf-8")
        line, _ = self.first("main: ")
        self.assertIn("--role goal", line)
        self.assertIn("dispatch order", line)

    def test_a_goal_lane_sent_after_the_last_round_is_waited_for(self):
        self.order(grade="③", prior="`.improve/engine/demo-goal-verdict.md`")
        self.sent("goal-lane", T0 + 10, verdict="demo-goal-verdict.md")
        self.first("wait: goal-lane")

    def test_an_order_named_in_the_prior_line_is_waited_for_until_merged(self):
        self.order("other", grade="②")
        self.commit(T0 + 200)
        self.order(prior="`.improve/engine/other-order.md`", branch="feat/y")
        self.first("wait: other,")  # open
        self.marker("other")
        self.closed_row("other")
        self.first("wait: other merge")  # closed, not merged
        self.merge()
        line, rest = self.first(f"next: {ENTRY} dispatch order ")

    def test_an_abandoned_order_without_a_branch_is_done_and_a_non_order_is_no_dependency(self):
        self.closed_row("other")
        self.order("other", branch=None)
        self.order(prior="`.improve/engine/other-order.md` · `.improve/engine/_registry.md`")
        self.first("wait: other,")
        self.marker("other", abandoned="no")
        self.first(f"next: {ENTRY} dispatch order ")
        self.marker("other")
        self.first(f"next: {ENTRY} dispatch order ")

    def test_an_abandoned_unmerged_order_is_waited_for_its_merge(self):
        self.order("other")
        self.commit(T0 + 200)
        self.marker("other", abandoned="no")
        self.closed_row("other")
        self.order(prior="`.improve/engine/other-order.md`", branch="feat/y")
        self.first("wait: other merge")

    def test_a_branch_with_no_commit_yet_is_not_a_finished_dependency(self):
        self.order("other")
        self.order(prior="`.improve/engine/other-order.md`", branch="feat/y")
        self.first("wait: other,")


class SealedTests(Case):
    def setUp(self):
        super().setUp()
        self.order()
        self.seal()

    def test_no_return_and_no_lane_gives_the_order_line(self):
        line, _ = self.first("next: Order file: ")
        self.assertIn(str(self.area / "demo-order.md"), line)

    def test_no_return_with_a_lane_of_an_earlier_session_is_waited_for(self):
        self.sent("worker-a", T0 + 10, order="demo")
        _, rest = self.first("wait: worker-a, sent ")
        self.assertIn("earlier session", rest)

    def test_a_returned_lane_without_a_file_is_read(self):
        self.sent("worker-a", T0 + 10, order="demo")
        self.session("worker-a", T0 + 20, state="returned")
        self.first(f"next: {ENTRY} lanes return worker-a")

    def test_a_running_lane_is_waited_for(self):
        self.sent("worker-a", T0 + 10, order="demo")
        self.session("worker-a", T0 + 20)
        line, rest = self.first("wait: worker-a, sent ")
        self.assertNotIn("earlier session", rest)

    def test_a_return_older_than_the_latest_seal_goes_back_to_the_lane(self):
        self.returned(when=T0 + 50)
        self.reseal(when=T0 + 1000)
        line, _ = self.first("next: Order file: ")
        self.assertNotIn("dispatch close", line)
        self.returned(when=T0 + 1100)
        self.verdict("demo-verdict.md", h=0, when=T0 + 1200)
        self.first(f"next: {ENTRY} dispatch close ")

    def test_a_lane_running_on_a_prompt_after_the_reseal_is_waited_for(self):
        self.sent("worker-a", T0 + 10, order="demo")
        self.returned(when=T0 + 50)
        self.reseal(when=T0 + 1000)
        self.session("worker-a", T0 + 1100)
        self.first("wait: worker-a")

    def test_a_return_and_no_review_asks_for_the_review_lane(self):
        self.returned()
        line, _ = self.first("next: ")
        self.assertIn("dispatch plan", line)
        self.assertIn("--role review", line)
        self.sent("rev", T0 + 60, verdict="demo-verdict.md")
        self.first("wait: rev, sent ")

    def test_h_with_nothing_new_asks_for_the_fix_and_a_commit_asks_for_the_next_round(self):
        self.returned()
        self.verdict("demo-verdict.md", h=1, when=T0 + 100)
        line, _ = self.first("next: fix pass, then review round 2 of 3")
        self.commit(T0 + 200)
        line, _ = self.first("next: ")
        self.assertIn("--role review", line)

    def test_a_fix_lane_running_or_sent_is_waited_for(self):
        self.sent("worker-a", T0 + 10, order="demo")
        self.returned()
        self.verdict("demo-verdict.md", h=1, when=T0 + 100)
        self.session("worker-a", T0 + 300)
        self.first("wait: worker-a")
        self.session("worker-a", T0 + 20, state="returned")
        self.first("next: fix pass")

    def test_a_review_lane_running_on_a_later_prompt_holds_the_next_round(self):
        self.returned()
        self.sent("rev", T0 + 60, verdict="demo-verdict.md")
        self.verdict("demo-verdict.md", h=1, when=T0 + 100)
        self.commit(T0 + 200)
        self.session("rev", T0 + 300)
        self.first("wait: rev")

    def test_past_the_cap_needs_the_users_yes_and_the_confirmation_does_not(self):
        self.returned()
        for h, when in ((0, T0 + 100), (0, T0 + 110), (1, T0 + 120)):  # one H row: no structure review yet
            self.record("demo-verdict.md", h, when)
        line, _ = self.first("next: the cap of 3 rounds is reached with H 1")
        self.assertIn("confirmation round 4", line)
        self.commit(T0 + 200)
        line, _ = self.first("next: ")
        self.assertIn("--role review", line)
        self.record("demo-verdict.md", 1, T0 + 300)
        line, _ = self.first("main: ")
        self.assertIn("round 5", line)

    def test_structure_review_is_asked_then_waited_for_then_the_option_line(self):
        self.returned()
        for when in (T0 + 100, T0 + 110, T0 + 120):
            self.record("demo-verdict.md", 1, when)
        line, _ = self.first("next: ")
        self.assertIn("--role structure", line)
        self.sent("struct", T0 + 130, verdict="demo-structure-verdict.md")
        self.first("wait: struct")
        self.record("demo-structure-verdict.md", 0, T0 + 140)
        line, _ = self.first("main: ")
        self.assertIn("main-demo.md", line)
        rr = load("review_rounds")
        (self.area / "main-demo.md").write_text(f"{rr.KO_STRUCTURE['chosen']} demo-structure r1 · A · why\n",
                                                encoding="utf-8")
        line, _ = self.first("next: ")
        self.assertNotIn("--role structure", line)

    def test_h0_review_closes_with_a_note_for_a_later_commit(self):
        self.returned()
        self.verdict("demo-verdict.md", h=0, when=T0 + 100)
        line, rest = self.first(f"next: {ENTRY} dispatch close ")
        self.assertNotIn("after the last verdict", rest)
        self.commit(T0 + 200)
        line, rest = self.first(f"next: {ENTRY} dispatch close ")
        self.assertIn("after the last verdict", rest)

    def test_a_failed_close_with_no_change_since_is_looked_at_first(self):
        self.returned()
        self.verdict("demo-verdict.md", h=0, when=T0 + 100)
        (self.seals / "demo.close-fail").write_text(f"{(T0 + 200) * 10 ** 9} x failed 1\n", encoding="utf-8")
        line, _ = self.first("main: ")
        self.assertIn("dispatch close --dry-run", line)
        self.commit(T0 + 300)
        self.first(f"next: {ENTRY} dispatch close ")

    def test_a_review_round_that_is_reserved_says_when_it_lapses(self):
        self.returned()
        (self.state / "review-running.tsv").write_text(
            f"demo\t1\t{self.area / 'demo-verdict.md'}\t-\ts\t{NOW - 60}\n", encoding="utf-8")
        line, rest = self.first("wait: ")
        self.assertIn(utc(NOW - 60 + 3600)[11:16], rest)
        self.sent("rev", T0 + 60, verdict="demo-verdict.md")
        line, rest = self.first("wait: rev")
        self.assertIn("earlier session", rest)
        self.assertIn(utc(NOW - 60 + 3600)[11:16], rest)

    def test_a_live_row_without_a_result_asks_for_it(self):
        path = self.area / "demo-order.md"
        path.write_text(path.read_text(encoding="utf-8").replace("→ 0줄\n", "→ 0줄\n- C9 · live: `feat/x` → green >= 1\n"),
                        encoding="utf-8")
        self.returned()
        self.verdict("demo-verdict.md", h=0)
        line, _ = self.first("next: ")
        self.assertIn("dispatch live record", line)


class GradeFourTests(Case):
    def setUp(self):
        super().setUp()
        self.order(grade="④", rows=["demo-verdict.md", "demo-judge-verdict.md"])
        self.seal()
        self.returned()
        self.verdict("demo-verdict.md", h=0, when=T0 + 100)

    def runner(self, *records, stem="demo-judge"):
        folder = self.area / ".xv"
        folder.mkdir(exist_ok=True)
        tool = load("cross_verify_run").TOOL
        text = "".join(json.dumps(dict(r, stage="S1", lane=tool, time=utc(T0 + 150))) + "\n" for r in records)
        (folder / f"{stem}-xv-ledger.jsonl").write_text(text, encoding="utf-8")

    def test_the_judge_role_is_asked_when_no_attempt_is_there(self):
        line, _ = self.first("next: ")
        self.assertIn("--role judge", line)

    def test_an_open_outside_attempt_is_waited_for(self):
        self.runner({"kind": "attempt-start", "attempt": "a1"})
        line, _ = self.first("wait: ")
        self.assertIn("demo-judge", line)

    def test_a_completed_outside_attempt_without_a_row_is_recorded(self):
        self.runner({"kind": "attempt-start", "attempt": "a1"},
                    {"kind": "attempt-end", "attempt": "a1", "outcome": "completed"})
        line, _ = self.first(f"next: {ENTRY} review record ")
        self.assertIn("demo-judge-verdict.md", line)

    def test_a_failed_or_abandoned_attempt_asks_for_the_judge_again(self):
        self.runner({"kind": "attempt-start", "attempt": "a1"},
                    {"kind": "attempt-end", "attempt": "a1", "outcome": "failed"},
                    {"kind": "attempt-start", "attempt": "a2"}, {"kind": "abandoned", "attempt": "a2"})
        line, _ = self.first("next: ")
        self.assertIn("--role judge", line)

    def test_judge_h_is_the_main_sessions_to_sort_and_then_confirmed_by_review(self):
        self.verdict("demo-judge-verdict.md", h=1, when=T0 + 200, key="demo-judge")
        line, _ = self.first("main: ")
        self.assertIn("--triage", line)
        self.commit(T0 + 300)
        line, _ = self.first("next: ")
        self.assertIn("--role review", line)
        self.record("demo-verdict.md", 0, T0 + 400)
        line, _ = self.first("main: ")
        self.assertIn("--abandon", line)


class GradeFourReviewRunningTests(Case):
    """A review round that runs is waited for, though the second judgment is not there yet."""

    def setUp(self):
        super().setUp()
        self.order(grade="④", rows=["demo-verdict.md", "demo-judge-verdict.md"])
        self.seal()
        self.returned()
        self.sent("rev", T0 + 60, verdict="demo-verdict.md")

    def test_the_first_round(self):
        self.session("rev", T0 + 70)
        self.first("wait: rev, sent ")

    def test_the_next_round_asked_by_message(self):
        self.verdict("demo-verdict.md", h=1, when=T0 + 100)
        self.commit(T0 + 200)
        self.session("rev", T0 + 300)
        self.first("wait: rev, sent ")


class FixBeforeRecordTests(Case):
    """A round is recorded some time after its verdict is written: what changed in between is seen as changed."""

    def setUp(self):
        super().setUp()
        self.order()
        self.seal()
        self.returned()

    def test_a_commit_between_the_verdict_and_the_record_asks_for_the_next_round(self):
        self.judged("demo-verdict.md", written=T0 + 100, recorded=T0 + 300)
        self.commit(T0 + 200)
        line, _ = self.first("next: ")
        self.assertIn("--role review", line)

    def test_the_numbered_file_of_a_later_round_is_the_one_timed(self):
        self.verdict("demo-verdict.md", h=1, when=T0 + 100)
        self.commit(T0 + 150)
        self.judged("demo-verdict.r2.md", written=T0 + 200, recorded=T0 + 300, key="demo")
        self.commit(T0 + 250)
        line, _ = self.first("next: ")
        self.assertIn("--role review", line)

    def test_a_commit_after_the_record_asks_for_the_next_round(self):
        self.judged("demo-verdict.md", written=T0 + 100, recorded=T0 + 110)
        self.commit(T0 + 200)
        line, _ = self.first("next: ")
        self.assertIn("--role review", line)

    def test_a_commit_before_the_verdict_is_no_fix(self):
        self.commit(T0 + 100)
        self.judged("demo-verdict.md", written=T0 + 200, recorded=T0 + 300)
        self.first("next: fix pass")

    def test_a_verdict_file_of_other_bytes_or_no_file_leaves_the_record_time(self):
        path = self.judged("demo-verdict.md", written=T0 + 100, recorded=T0 + 300)
        self.commit(T0 + 200)
        path.write_text("# edited\nH 1 · M 0 · L 0\n", encoding="utf-8")
        os.utime(path, (T0 + 100, T0 + 100))
        self.first("next: fix pass")
        path.unlink()
        self.first("next: fix pass")


class SecondJudgmentFixBeforeRecordTests(Case):
    def test_a_commit_between_the_second_judgment_and_its_record_is_confirmed_by_review(self):
        self.order(grade="④", rows=["demo-verdict.md", "demo-judge-verdict.md"])
        self.seal()
        self.returned()
        self.verdict("demo-verdict.md", h=0, when=T0 + 100)
        self.judged("demo-judge-verdict.md", written=T0 + 200, recorded=T0 + 400, key="demo-judge")
        self.commit(T0 + 300)
        line, _ = self.first("next: ")
        self.assertIn("--role review", line)


class NotOwnStageTests(Case):
    def test_a_plan_stage_and_a_grade_one_order_close_without_a_review(self):
        for grade, stage in (("③", "계획"), ("①", "구현")):
            with self.subTest(grade=grade, stage=stage):
                self.order(grade=grade, stage=stage, rows=[])
                self.seal()
                self.returned()
                self.first(f"next: {ENTRY} dispatch close ")


class VerdictFileTests(Case):
    def setUp(self):
        super().setUp()
        self.order()
        self.seal()
        self.returned()

    def test_the_smallest_unrecorded_round_is_recorded_first(self):
        self.verdict("demo-verdict.md", record=False)
        self.verdict("demo-verdict.r2.md", record=False)
        line, _ = self.first(f"next: {ENTRY} review record ")
        self.assertTrue(line.endswith("demo-verdict.md"), line)

    def test_a_rewritten_old_round_is_not_recorded_again(self):
        self.verdict("demo-verdict.md", h=1, when=T0 + 100)
        self.verdict("demo-verdict.r2.md", h=0, when=T0 + 110, key="demo")
        (self.area / "demo-verdict.md").write_text("# edited\nH 0 · M 0 · L 0\n", encoding="utf-8")
        self.first(f"next: {ENTRY} dispatch close ")

    def test_an_abandoned_order_is_done_whatever_its_verdict_files(self):
        self.verdict("demo-verdict.md", record=False)
        self.marker(abandoned="no")
        self.first(f"next: {ENTRY} records add ")
        self.closed_row()
        self.first("done")


class ClosedTests(Case):
    def setUp(self):
        super().setUp()
        self.order()
        self.seal()
        self.commit(T0 + 200)
        self.marker()

    def test_row_first_then_merge_is_a_decision_then_done(self):
        self.first(f"next: {ENTRY} records add ")
        self.closed_row()
        line, _ = self.first("main: merge or hold")
        self.assertIn("feat/x", line)
        self.assertIn("dispatch merge", line)
        self.merge()
        self.first("done")

    def test_a_main_worktree_on_no_branch_cannot_tell(self):
        self.closed_row()
        git(self.top, "checkout", "-q", "--detach")
        self.first("cannot tell: ")


class CannotTellTests(Case):
    def setUp(self):
        super().setUp()
        self.order()
        self.seal()
        self.returned()

    def test_unreadable_records(self):
        cases = {
            "seal": lambda: (self.seals / "demo.json").write_text("{", encoding="utf-8"),
            "area": lambda: self.seal(area=self.top / "elsewhere"),
            "ledger": lambda: (self.state / "review-rounds.tsv").write_text("junk\n", encoding="utf-8"),
            "marker": lambda: (self.seals / "demo.closed").write_text("{", encoding="utf-8"),
            "close-fail": lambda: (self.seals / "demo.close-fail").write_text("junk\n", encoding="utf-8"),
        }
        for label, break_it in cases.items():
            with self.subTest(label=label):
                self.seal()
                for p in (self.state / "review-rounds.tsv", self.seals / "demo.closed",
                          self.seals / "demo.close-fail"):
                    p.unlink(missing_ok=True)
                break_it()
                line, _ = self.first("cannot tell: ")
                self.assertIn("look at ", line)

    def test_an_inherits_chain_that_loops_cannot_tell(self):
        for name, parent in (("demo", "other"), ("other", "demo")):
            path = self.order(name, grade="③")
            path.write_text(path.read_text(encoding="utf-8").replace("선행: 없음", f"선행: 없음\n이어받음: {parent}"),
                            encoding="utf-8")
        (self.seals / "demo.json").unlink()
        self.first("cannot tell: ")


class ReadOnlyTests(Case):
    def snapshot(self):
        out = {}
        for base in (self.top, self.home):
            for path in sorted(base.rglob("*")):
                if path.is_file():
                    out[str(path)] = path.read_bytes()
        return out

    def test_nothing_is_written_off_developer_mode_and_one_usage_line_on_it(self):
        self.order(grade="③", prior="`.improve/engine/demo-goal-verdict.md`")
        self.verdict("demo-goal-verdict.md")
        engine = self.tmp / "engine"
        shutil.copytree(ROOT / "scripts", engine / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        script = engine / "scripts" / "next_step.py"
        before = self.snapshot()
        env = self.env(DEVENV_USAGE_LOG=None)
        proc = self.run_next(self.area / "demo-order.md", env=env, script=script)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(before, self.snapshot())
        self.assertEqual([], list(engine.rglob("__pycache__")))
        dev = self.home / ".claude" / "state"
        dev.mkdir(parents=True)
        (dev / "devenv-dev.json").write_text(json.dumps({"on": True, "since": utc(T0)}), encoding="utf-8")
        before = self.snapshot()
        proc = self.run_next(self.area / "demo-order.md", env=env, script=script)
        self.assertEqual(0, proc.returncode, proc.stderr)
        after = self.snapshot()
        changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        self.assertEqual(1, len(changed), changed)
        self.assertIn(str(dev / "usage"), changed[0])
        lines = [ln for ln in after[changed[0]].decode().splitlines() if ln]
        self.assertEqual(["next_step.py"], [json.loads(ln)["name"] for ln in lines])
        self.assertEqual([], list(engine.rglob("__pycache__")))


class AreaTests(Case):
    def test_one_line_per_open_order_and_drafts_with_records(self):
        self.order("sealed")
        self.seal("sealed")
        self.order("drafted", grade="③", prior="`.improve/engine/drafted-goal-verdict.md`")
        self.sent("goal-lane", T0 + 10, verdict="drafted-goal-verdict.md")
        self.order("old", age=4 * 86400)
        self.seal("old")
        self.order("untouched")  # no seal, no round, no lane
        self.order("closed")
        self.seal("closed")
        self.marker("closed")
        self.closed_row("closed")
        proc = self.run_next(self.area)
        self.assertEqual(0, proc.returncode, proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertTrue(any(ln.startswith("sealed: next: Order file: ") for ln in lines), proc.stdout)
        self.assertTrue(any(ln.startswith("drafted: wait: goal-lane") for ln in lines), proc.stdout)
        self.assertIn("old", next(ln for ln in lines if "unchanged" in ln))
        self.assertNotIn("untouched", proc.stdout)
        self.assertNotIn("closed:", proc.stdout)
        self.assertIn("lanes table", lines[-1])
        self.assertNotIn("SECRET", proc.stdout)

    def test_an_area_without_open_orders(self):
        proc = self.run_next(self.area)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("no open order", proc.stdout)


class AreaRegistryTests(Case):
    """An old draft the registry records as over is not named among the unchanged ones."""

    def drafts(self, *names):
        for name in names:
            self.order(name, age=4 * 86400)
            self.sent("lane", T0 + 10, order=name)

    def area_output(self):
        proc = self.run_next(self.area)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout

    def test_a_completed_or_superseded_draft_is_left_out(self):
        self.drafts("finished", "replaced", "reopened")
        self.registry("| finished | Completed | ok |\n| `replaced-order.md` | Superseded 2026-01-01 00:00 | ok |\n"
                      "| reopened | Active 2026-01-01 00:00 | ok |\n| reopened | Completed 2026-01-02 00:00 | ok |\n")
        out = self.area_output()
        for name in ("finished", "replaced", "reopened", "unchanged for"):
            self.assertNotIn(name, out)
        self.assertIn("no open order", out)

    def test_an_active_draft_one_with_no_row_and_a_sealed_order_stay(self):
        self.drafts("running", "bare", "again", "sealed")
        self.seal("sealed")
        self.registry("| running | Active 2026-01-01 00:00 | ok |\n| again | Completed 2026-01-01 00:00 | ok |\n"
                      "| again | Active 2026-01-02 00:00 | ok |\n| sealed | Completed 2026-01-01 00:00 | ok |\n")
        out = self.area_output()
        stale = next(ln for ln in out.splitlines() if ln.startswith("unchanged for"))
        self.assertEqual("again, bare, running, sealed", stale.split(": ", 1)[1], out)
        self.assertNotIn("no open order", out)


class UsageTests(Case):
    def test_exit_codes(self):
        self.assertEqual(2, self.run_next(self.area / "nope-order.md").returncode)
        self.assertEqual(2, self.run_next(self.top).returncode)
        (self.top / ".claude" / "devenv.local.md").write_text("## paths\nrecords_root: .git\n", encoding="utf-8")
        self.order()
        self.assertEqual(3, self.run_next(self.area / "demo-order.md").returncode)

    def test_the_entry_and_the_usage_table_name_the_command(self):
        tree = ast.parse((ROOT / "baseline" / "files" / "scripts" / "devenv_engine.py").read_text(encoding="utf-8"))
        table = next(n.value for n in tree.body if isinstance(n, ast.Assign)
                     and any(isinstance(t, ast.Name) and t.id == "COMMANDS" for t in n.targets))
        self.assertEqual(("next_step.py", []), ast.literal_eval(table).get("next"))
        self.assertEqual((), load("usage_log").MODES.get("next_step.py"))


class RealSealTests(Case):
    def test_the_seal_of_the_order_check_is_read(self):
        path = self.order(rows=["demo-verdict.md"])
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "dispatch_check.py"), "order", str(path),
                               "--home", str(self.home)], capture_output=True, text=True, cwd=str(self.top),
                              env=self.env(), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stdout)
        self.first("next: Order file: ")


if __name__ == "__main__":
    unittest.main()
