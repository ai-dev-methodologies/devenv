"""Tests for scripts/pair_loop.py: `pair start <order file>` writes the two texts of an implementation and review loop
and prints the two Agent calls, or refuses with a reason and the next step.

Every case builds a git repository (integration branch `main`, an ignored `.improve` with an `engine` area, a worktree
on `feat/x`) and an empty HOME holding the bundled agent definitions; the printed calls go through the real Agent gate
and the printed sentences through the real return gate.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "pair_loop.py"
SID = "11111111-2222-3333-4444-555555555555"
ENTRY = "<python> ~/.claude/scripts/devenv_engine.py"
AGENTS = ROOT / "baseline" / "files" / "agents"
# the types are read from the bundle's lane table, so no tier name is written here
TABLE = dict(ln.split(": ") for ln in (ROOT / "baseline" / "files" / "scripts" / "devenv_lanes.txt").read_text(
    encoding="utf-8").splitlines() if ln and not ln.startswith("#"))
IMPL, UPGRADE, REVIEW = TABLE["implement"], TABLE["implement@4"], TABLE["review"]


def pins(kind):
    """(model, effort) the bundled definition of `kind` pins."""
    text = (AGENTS / f"{kind}.md").read_text(encoding="utf-8")
    return tuple(re.search(rf"^{key}: (\S+)$", text, re.M).group(1) for key in ("model", "effort"))


def role_line(kind):
    return " · ".join((kind, *pins(kind)))


def lane_name(order, part, kind):
    return "-".join((order, part, *pins(kind)))


def load(name):
    spec = importlib.util.spec_from_file_location(f"pair_loop_test_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def utc(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=a@b", "-c", "user.name=a", *args],
                          capture_output=True, text=True, check=True).stdout.strip()


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        claude = self.home / ".claude"
        (claude / "agents").mkdir(parents=True)
        for source in AGENTS.glob("*.md"):
            shutil.copy(source, claude / "agents" / source.name)
        sync = load("baseline_sync")
        _, groups = sync.read_manifest(ROOT / "baseline")
        group = next(g for t, g in groups.items() if t.startswith("agents/"))
        (claude / "state").mkdir()
        (claude / "state" / "devenv-baseline.json").write_text(
            json.dumps({"version": "x", "consent": True, "groups": [group]}), encoding="utf-8")
        self.cap(1)
        self.top = self.tmp / "proj"
        self.top.mkdir()
        git(self.top, "init", "-q", "-b", "main")
        (self.top / ".gitignore").write_text("/.improve/\n/.claude/devenv.local.md\n", encoding="utf-8")
        (self.top / ".claude").mkdir()
        (self.top / ".claude" / "devenv.local.md").write_text("## paths\nrecords_root: .improve\n", encoding="utf-8")
        git(self.top, "add", ".gitignore")
        git(self.top, "commit", "-q", "-m", "base")
        self.area = self.top / ".improve" / "engine"
        self.area.mkdir(parents=True)
        self.state = self.top / ".improve" / "state"
        (self.state / "dispatch-seal").mkdir(parents=True)
        self.wt = self.tmp / "wt"
        git(self.top, "worktree", "add", "-q", "-b", "feat/x", str(self.wt))

    # --- records ------------------------------------------------------------------------------------------
    def cap(self, rounds):
        (self.home / ".claude" / "devenv.local.md").write_text(f"## review-rounds\nrounds: {rounds}\n",
                                                               encoding="utf-8")

    def order(self, name="demo", grade="②", stage="구현", role=role_line(IMPL),
              branches="브랜치 `feat/x`(커밋 1개)", rows=(), head=(), seal=True):
        write = ("(worktree `../wt` 안) `scripts/x.py`" + (f" · {branches}" if branches else "")
                 + f" ; (엔진 저장소 안) `.improve/engine/{name}-return.md`")
        lines = [f"# 발주: {name}", "", f"영역: engine · 등급: {grade} · 단계: {stage}", "목표: g. 조항: C-1",
                 "등급 사유: r", f"역할: {role}", f"쓰기 목록: {write}", "작업 트리: `../wt`(브랜치 `feat/x`)",
                 "선행: 없음", *head, "", "## 종결 조건", "", "- C1 · run: `git -C ../wt status --porcelain` → 0줄",
                 f"- C2 · verdict: `.improve/engine/{name}-verdict.md` → H 0", *rows]
        path = self.area / f"{name}-order.md"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        if seal:
            now = int(time.time()) - 100
            data = {"area": str(self.area),
                    "entries": [{"made": utc(now), "made_ns": now * 10 ** 9, "reason": None}]}
            (self.state / "dispatch-seal" / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
        return path

    def verdict(self, file, h=0, record=True):
        path = self.area / file
        path.write_text(f"Additional instructions received: 0\nH {h} · M 0 · L 0\n{file}\n", encoding="utf-8")
        if record:
            key = file.split("-verdict")[0]
            ledger = self.state / "review-rounds.tsv"
            text = ledger.read_text(encoding="utf-8") if ledger.exists() else ""
            rnd = sum(ln.startswith(key + "\t") for ln in text.splitlines()) + 1
            copy = f"review-archive/{key}-r{rnd}.md"
            (self.state / "review-archive").mkdir(exist_ok=True)
            (self.state / copy).write_bytes(path.read_bytes())
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            text += "\t".join((key, str(rnd), str(h), "0", "0", digest, utc(time.time()), copy)) + "\n"
            ledger.write_text(text, encoding="utf-8")
        return path

    def reserve(self, key="demo", rnd=1, digest="-", session=SID, at=None, file=None):
        row = (key, rnd, file or self.area / f"{key}-verdict.md", digest, session, int(at or time.time()))
        (self.state / "review-running.tsv").write_text("\t".join(str(x) for x in row) + "\n", encoding="utf-8")

    # --- running ------------------------------------------------------------------------------------------
    def env(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_SUBAGENT_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL_FORCE")}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), CLAUDE_CODE_SESSION_ID=SID,
                   DEVENV_USAGE_LOG="off")
        return env

    def start(self, path):
        return subprocess.run([sys.executable, str(SCRIPT), "start", str(path), "--home", str(self.home)],
                              capture_output=True, text=True, encoding="utf-8", cwd=str(self.top), env=self.env(),
                              timeout=120)

    def parse(self, out):
        """(calls, text of the implementation lane, text of the review lane, next line)."""
        calls = [json.loads(ln[len("call: "):]) for ln in out.splitlines() if ln.startswith("call: ")]
        self.assertEqual(2, len(calls), out)
        texts = []
        for call, role in zip(calls, ("impl", "review")):
            found = re.search(r"^Loop text: (.+-" + role + r"\.md)$", call["prompt"], re.M)
            self.assertIsNotNone(found, call["prompt"])
            place = Path(found.group(1))
            self.assertEqual(self.state / "pair", place.parent)
            texts.append(place.read_text(encoding="utf-8"))
        last = out.splitlines()[-1]
        self.assertTrue(last.startswith("next: "), out)
        return calls, texts[0], texts[1], last

    def started(self, path):
        proc = self.start(path)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return self.parse(proc.stdout)

    def rounds(self, out_or_text):
        found = re.search(r"First round of this run: (\d+)\. Last round: (\d+)\.", out_or_text)
        self.assertIsNotNone(found, out_or_text)
        return int(found.group(1)), int(found.group(2))

    def refused(self, path, *needles, code=2):
        """The command ends with `code`, one refusal that holds every needle (reason and next step), nothing written."""
        proc = self.start(path)
        self.assertEqual(code, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual("", proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        for needle in needles:
            self.assertIn(needle, proc.stderr)
        self.assertFalse((self.state / "pair").exists(), "a refusal writes no text")


class StartTests(Case):
    def test_two_calls_and_two_texts(self):
        path = self.order()
        calls, impl, review, _ = self.started(path)
        self.assertEqual([lane_name("demo", "impl", IMPL), lane_name("demo", "review", REVIEW)],
                         [c["name"] for c in calls])
        self.assertEqual([IMPL, REVIEW], [c["subagent_type"] for c in calls])
        self.assertIn(f"Order file: {path}", calls[0]["prompt"].splitlines())
        self.assertIn(f"Verdict file: {self.area / 'demo-verdict.md'}", calls[1]["prompt"].splitlines())
        self.assertNotIn("Order file:", calls[1]["prompt"])  # the gate and `next` read it as the order's lane
        for call in calls:
            self.assertLess(len(json.dumps(call, ensure_ascii=False)), 800)
        self.assertEqual((1, 2), self.rounds(impl))
        self.assertEqual((1, 2), self.rounds(review))
        self.assertIn("demo-verdict.r2.md", review)

    def test_the_same_records_give_the_same_texts(self):  # 통과 1
        path = self.order()
        first = self.start(path)
        texts = self.parse(first.stdout)[1:3]
        second = self.start(path)
        self.assertEqual(0, second.returncode, second.stderr)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(texts, self.parse(second.stdout)[1:3])

    def test_the_texts_hold_what_the_hand_run_taught(self):
        _, impl, review, _ = self.started(self.order())
        for needle in ("When H is 0, in round 1 as in any other", "note any M and L in the return and return to main",
                       "main decides", "never amend or rewrite an earlier commit", "by its number only"):
            self.assertIn(needle, impl)
        for needle in ("do not wait for a detached command", "by its number only", "do not try again",
                       "SendMessage the whole verdict to main", "the finding lines",
                       f"sent to {lane_name('demo', 'impl', IMPL)}",
                       "Keep each check short", "Main only saves it"):
            self.assertIn(needle, review)

    def test_a_live_row_is_named_and_only_then(self):
        _, impl, _, _ = self.started(self.order(rows=("- C3 · live: `feat/x` → green >= 3",)))
        self.assertIn("live scenarios", impl)
        shutil.rmtree(self.state / "pair")
        _, impl, _, _ = self.started(self.order())
        self.assertNotIn("live scenarios", impl)

    def test_an_integration_branch_item_beside_the_one_branch_is_fine(self):
        self.started(self.order(branches="브랜치 `feat/x`(커밋 1개) · 브랜치 `main`(합치기 1개)"))

    def test_names_keep_the_gates_shape(self):
        for name, start in (("My_Unit.2", "my-unit-2-impl-"), ("a" * 80, "a" * 40)):
            with self.subTest(name=name[:10]):
                calls, _, _, _ = self.started(self.order(name=name))
                for call in calls:
                    self.assertRegex(call["name"], r"^[a-z0-9]+(-[a-z0-9]+)*-[a-z]+-(medium|high|xhigh|max)$")
                    self.assertLessEqual(len(call["name"]), 64)
                self.assertTrue(calls[0]["name"].startswith(start), calls[0]["name"])

    def test_the_next_line_tells_main_what_to_do_and_not_to_do(self):
        path = self.order()
        _, _, _, last = self.started(path)
        for needle in ("in one message", f"{ENTRY} next {path}", "only after", "`return file:`", "`Waiting for round`",
                       "`handed to`", "record nothing and run no `next`", "whether to fix", "not `pair start`",
                       "--sorted feat/x --reason", "send the lane whose turn it is", "by its id", "run `pair start` again",
                       "save it as that round's verdict file"):
            self.assertIn(needle, last)


class GateTests(Case):
    """The printed calls and sentences as the real gates see them (통과 3)."""

    def gate(self, call):
        data = {"session_id": SID, "cwd": str(self.top), "hook_event_name": "PreToolUse", "tool_name": "Agent",
                "tool_input": call, "tool_use_id": "toolu_1"}
        proc = subprocess.run([sys.executable, str(SCRIPTS / "hook_agent.py"), "--root", str(self.home / ".claude")],
                              input=json.dumps(data), capture_output=True, text=True, encoding="utf-8",
                              cwd=str(self.top), env=self.env(), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        out = json.loads(proc.stdout) if proc.stdout.strip() else {}
        spec = out.get("hookSpecificOutput") or {}
        self.assertNotEqual("deny", spec.get("permissionDecision"), spec.get("permissionDecisionReason"))
        self.assertNotIn("characters and this gate let", proc.stdout)  # the gate's note on a long prompt

    def test_both_calls_pass_the_real_gate(self):
        calls, _, _, _ = self.started(self.order())
        for call in calls:
            self.gate(call)
        self.assertIn("demo\t1", (self.state / "review-running.tsv").read_text(encoding="utf-8"))

    def test_a_lane_reads_its_text_and_cannot_start_a_loop(self):
        path = self.order()
        self.started(path)
        for tool, given, refused in (("read", {"file_path": str(self.state / "pair" / "demo-impl.md")}, False),
                                     ("bash", {"command": f"python3 ~/.claude/scripts/devenv_engine.py pair start "
                                                          f"{path}"}, True)):
            with self.subTest(tool=tool):
                data = json.loads((ROOT / "tests" / "fixtures" / "hooks" / f"read_{tool}.json").read_text(
                    encoding="utf-8"))
                data["cwd"], data["agent_id"] = str(self.top), "a0123456789abcdef"
                data["tool_input"].update(given)
                proc = subprocess.run([sys.executable, str(SCRIPTS / "hook_read.py"), "--root",
                                       str(self.home / ".claude")], input=json.dumps(data), capture_output=True,
                                      text=True, encoding="utf-8", cwd=str(self.top), env=self.env(), timeout=60)
                self.assertEqual(0, proc.returncode, proc.stderr)
                spec = (json.loads(proc.stdout) if proc.stdout.strip() else {}).get("hookSpecificOutput") or {}
                self.assertEqual(refused, spec.get("permissionDecision") == "deny", proc.stdout)

    def test_grade_4_takes_the_upgrade_line(self):
        path = self.order(grade="④", role=role_line(UPGRADE), head=("- Upgrade basis: ①",))
        calls, _, _, _ = self.started(path)
        self.assertIn("Upgrade basis: ①", calls[0]["prompt"].splitlines())
        for call in calls:
            self.gate(call)

    def test_grade_4_without_the_upgrade_line_is_refused(self):
        self.refused(self.order(grade="④", role=role_line(UPGRADE)), "Upgrade basis", "order")

    def stop(self, lane, kind, text, turn):
        """The return gate on a teammate `lane` of type `kind` that ends with `text`; `turn` is its transcript."""
        sub = self.tmp / "sess" / "subagents"
        sub.mkdir(parents=True, exist_ok=True)
        agent = f"a{lane}-0123456789abcdef"
        (sub / f"agent-{agent}.meta.json").write_text(json.dumps(
            {"agentType": lane, "taskKind": "in_process_teammate", "customAgentType": kind}), encoding="utf-8")
        log = sub / f"agent-{agent}.jsonl"
        log.write_text("".join(json.dumps(r) + "\n" for r in turn), encoding="utf-8")
        data = {"session_id": SID, "transcript_path": str(self.tmp / "sess.jsonl"), "cwd": str(self.top),
                "hook_event_name": "SubagentStop", "stop_hook_active": False, "agent_id": agent, "agent_type": lane,
                "agent_transcript_path": str(log), "last_assistant_message": text}
        proc = subprocess.run([sys.executable, str(SCRIPTS / "hook_return.py"), "stop", "--root",
                               str(self.tmp / "return-state")], input=json.dumps(data), capture_output=True, text=True,
                              encoding="utf-8", cwd=str(self.tmp), env=self.env(), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout) if proc.stdout.strip() else None

    def first_turn(self):
        return [{"type": "user", "message": {"content": '<teammate-message teammate_id="team-lead">go</teammate-message>'}}]

    def peer_turn(self, peer):
        call = {"type": "tool_use", "id": "t1", "name": "SendMessage", "input": {"to": peer, "message": "m"}}
        return [{"type": "assistant", "message": {"stop_reason": "end_turn",
                                                  "content": [{"type": "text", "text": "before"}]}},
                {"type": "user", "message": {"content": f'<teammate-message teammate_id="{peer}">hi</teammate-message>'}},
                {"type": "assistant", "message": {"stop_reason": "tool_use", "content": [call]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1",
                                                          "content": "sent"}]}}]

    def sentence(self, text, start, end):
        """The backticked sentence of `text` that starts and ends as given, its placeholders filled."""
        found = [s for s in re.findall(r"`([^`]+)`", text) if s.startswith(start) and s.endswith(end)]
        self.assertEqual(1, len(set(found)), found)
        return found[0].replace("<n>", "1").replace("<a>", "0").replace("<b>", "2").replace("<c>", "1")

    def test_the_sentences_of_the_texts_pass_the_return_gate(self):
        calls, impl, review, _ = self.started(self.order())
        who, judge = calls[0]["name"], calls[1]["name"]
        waiting = self.sentence(review, "Waiting for round", "(read)")
        handed = self.sentence(impl, "Round <n> handed to", "(ran)")
        said = self.sentence(review, "Round <n>: H <a>", "(ran)")
        self.assertIsNone(self.stop(judge, REVIEW, waiting, self.first_turn()))
        self.assertIsNone(self.stop(who, IMPL, handed, self.first_turn()))
        self.assertIsNone(self.stop(who, IMPL, handed, self.peer_turn(judge)))
        self.assertIsNone(self.stop(judge, REVIEW, said, self.peer_turn(who)))
        # the gate was on: a bare sentence goes back, and the last two were judged as peer turns
        self.assertEqual("block", self.stop(judge, REVIEW, waiting[:-len(" (read)")],
                                            self.first_turn())["decision"])
        long = self.stop(judge, REVIEW, said + "x" * 400, self.peer_turn(who))
        self.assertIn("limit for this turn", long["reason"])


class RoundTests(Case):
    def test_earlier_h_verdicts_of_the_unit_take_rounds_away(self):  # 막음 2
        self.cap(3)
        path = self.order()
        self.verdict("demo-goal-verdict.md", h=1)
        _, impl, _, _ = self.started(path)
        self.assertEqual((1, 2), self.rounds(impl))

    def test_a_new_start_after_a_recorded_round_keeps_the_last_round(self):  # 통과 2
        path = self.order()
        self.verdict("demo-verdict.md", h=1)
        calls, impl, review, _ = self.started(path)
        self.assertEqual((2, 2), self.rounds(impl))
        self.assertIn(f"Verdict file: {self.area / 'demo-verdict.r2.md'}", calls[1]["prompt"])
        self.assertIn(str(self.state / "review-archive" / "demo-r1.md"), impl)
        self.assertIn(str(self.state / "review-archive" / "demo-r1.md"), review)

    def test_a_round_the_user_opened_is_first_and_last(self):
        path = self.order()
        self.verdict("demo-verdict.md", h=1)
        self.verdict("demo-verdict.r2.md", h=0)
        question = "Review target demo has used its rounds. Run round 3 once more?"
        folder = self.home / ".claude" / "projects" / "-p"
        folder.mkdir(parents=True)
        (folder / f"{SID}.jsonl").write_text(json.dumps(
            {"type": "user", "uuid": "u1", "sourceToolAssistantUUID": "a1",
             "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1",
                                                      "content": f'The user answered: "{question}"="Run round 3 once".'}]},
             "toolUseResult": {"questions": [{"question": question, "header": "Rounds", "multiSelect": False,
                                              "options": [{"label": "Run round 3 once", "description": ""}]}],
                               "answers": {question: "Run round 3 once"}, "annotations": {}}}) + "\n",
            encoding="utf-8")
        with mock.patch.dict(os.environ, self.env(), clear=True):
            module = load("pair_loop")
            module.ha.ACCOUNT_HOME = self.home  # the account database is not the temporary home
            exempt = module.ha.load_sibling("review_exempt")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
                code = exempt.main(["record", str(self.top), "--key", "demo", "--round", "3", "--quote",
                                    "Run round 3 once", "--session", SID, "--require-key-in-question"],
                                   account_home=self.home)
            self.assertEqual(0, code, err.getvalue())
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                code = module.main(["start", str(path), "--home", str(self.home)])
        self.assertEqual(0, code, err.getvalue())
        self.assertEqual((3, 3), self.rounds(self.parse(out.getvalue())[1]))


class RefusalTests(Case):
    def test_no_seal(self):
        path = self.order(seal=False)
        self.refused(path, "has no seal", f"{ENTRY} dispatch order {path}")

    def test_grade_1(self):
        path = self.order(grade="①")
        self.refused(path, "grade ①", "no review", f"Order file: {path}")

    def test_a_stage_that_is_not_implementation(self):
        self.refused(self.order(stage="계획"), "stage", "dispatch plan")

    def test_a_header_line_that_cannot_be_read(self):
        path = self.order(grade="x")
        self.refused(path, "header line", f"{ENTRY} dispatch order --dry-run {path}")

    def test_not_one_branch(self):
        for branches, count in (("브랜치 `feat/x`(커밋 1개) · 브랜치 `feat/y`(커밋 1개)", "2"), ("", "0")):
            with self.subTest(count=count):
                self.refused(self.order(branches=branches), f"{count} branches", "split the order")

    def test_an_unrecorded_verdict(self):  # 막음 3
        path = self.order()
        verdict = self.verdict("demo-verdict.md", h=1, record=False)
        self.refused(path, "not in the round ledger", f"{ENTRY} review record {self.top} {verdict}")

    def test_the_unrecorded_verdict_is_named_before_the_reservation(self):
        path = self.order()
        verdict = self.verdict("demo-verdict.md", h=1, record=False)
        self.reserve()
        self.refused(path, f"review record {self.top} {verdict}")

    def test_three_verdicts_with_h_ask_for_a_structure_review(self):  # 막음 2
        self.cap(3)
        path = self.order()
        self.verdict("demo-goal-verdict.md", h=1)
        self.verdict("demo-goal-verdict.r2.md", h=1)
        self.verdict("demo-goal-verdict.r3.md", h=1)
        self.refused(path, "needs a structure review", "demo-structure-verdict.md", "Dispatch one review lane")

    def test_the_round_at_the_cap_said_h_0(self):
        path = self.order()
        self.verdict("demo-verdict.md", h=0)
        self.refused(path, "has used its 1 review round", "exempt-record")

    def test_a_reserved_round(self):
        path = self.order()
        now = int(time.time())
        self.reserve(at=now)
        until = time.strftime("%H:%M UTC", time.gmtime(now + 3600))
        self.refused(path, "round 1 of demo is reserved", until, "send that lane a message by its id")

    def test_a_reservation_that_does_not_lapse(self):
        path = self.order()
        verdict = self.verdict("elsewhere.md", record=False)
        self.reserve(file=verdict, at=time.time() - 7200)  # its verdict file was written and is not recorded
        self.refused(path, "round 1 of demo is reserved", "does not lapse", "record that round")

    def test_a_reservation_whose_call_started_no_lane_is_not_there(self):
        record = self.tmp / "session.jsonl"
        record.write_text("".join(json.dumps(r) + "\n" for r in (
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "toolu_9", "name": "Agent",
                                                          "input": {"name": lane_name("demo", "review", REVIEW)}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_9",
                                                     "is_error": True, "content": "denied"}]}})), encoding="utf-8")
        path = self.order()
        self.reserve(session=f"{SID} toolu_9 {record}")
        self.started(path)

    def test_a_ledger_that_cannot_be_read(self):
        path = self.order()
        (self.state / "review-rounds.tsv").write_text("broken\n", encoding="utf-8")
        self.refused(path, "review-rounds.tsv", code=5)

    def test_a_lane_table_that_cannot_be_read(self):
        path = self.order()
        (self.top / ".claude" / "devenv.local.md").write_text(
            "## paths\nrecords_root: .improve\n## lanes\nreview: no-such-type\n", encoding="utf-8")
        self.refused(path, "no-such-type", "fix that line", code=5)

    def test_a_role_line_the_definition_does_not_pin(self):
        model, effort = pins(IMPL)
        other = "haiku" if model != "haiku" else "opus"
        self.refused(self.order(role=f"{IMPL} · {other} · {effort}"), "role line", IMPL, "change")

    def test_a_role_line_with_a_type_that_has_no_definition(self):
        self.refused(self.order(role="general-purpose · sonnet · high"), "pins no model and effort", "role line")

    def test_usage(self):
        for argv in ([], ["start"], ["start", str(self.area / "none-order.md")], ["start", str(self.top / ".gitignore")],
                     ["begin", "x"]):
            with self.subTest(argv=argv):
                proc = subprocess.run([sys.executable, str(SCRIPT), *argv], capture_output=True, text=True,
                                      encoding="utf-8", cwd=str(self.top), env=self.env(), timeout=60)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("pair start <order file>", proc.stderr)


class ReviewFixTests(Case):
    def test_a_withdrawn_finding_has_a_way_on(self):
        _, impl, review, _ = self.started(self.order())
        self.assertIn("With every H withdrawn, hand the same commit over as the next round; in round 2, return to main "
                      "instead.", impl)
        self.assertIn("run the input again and answer that the finding stands or that you withdraw it", review)

    def test_a_reserved_round_with_no_verdict_file_names_no_record_command(self):
        path = self.order()
        running = str(self.state / "review-running.tsv")
        for label, rounds, rnd, at, lapse in (("past the cap", 1, 2, time.time() - 7200, "does not lapse with time"),
                                              ("within the cap", 0, 1, time.time(), "it lapses at")):
            with self.subTest(label):
                if rounds:
                    self.verdict("demo-verdict.md", h=1)
                else:
                    (self.state / "review-rounds.tsv").unlink(missing_ok=True)
                    (self.area / "demo-verdict.md").unlink(missing_ok=True)
                self.reserve(rnd=rnd, at=at, file=self.area / ("demo-verdict.r2.md" if rounds else "demo-verdict.md"))
                proc = self.start(path)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                for needle in (lapse, "send that lane a message by its id", "ask the user to delete", running):
                    self.assertIn(needle, proc.stderr)
                self.assertNotIn("review record", proc.stderr)

    def test_a_closed_order_is_refused_until_the_close_is_undone(self):
        path = self.order()
        marker = self.state / "dispatch-seal" / "demo.closed"
        data = {"order": "demo", "closed": utc(time.time()), "first_closed": time.time_ns()}
        marker.write_text(json.dumps(data), encoding="utf-8")
        self.refused(path, "is closed", f"{ENTRY} next {path}")
        marker.write_text(json.dumps({**data, "undone": utc(time.time())}), encoding="utf-8")
        self.started(path)

    def test_a_later_round_is_named_a_confirm_round(self):
        _, _, review, _ = self.started(self.order())
        self.assertIn("A later round is a confirm round: it looks only", review)

    def test_the_upgrade_line_is_cut_to_its_number(self):
        for written, number in (("① (" + "가" * 400 + ")", "①"), ("12, " + "x" * 400, "12")):
            with self.subTest(number=number):
                path = self.order(grade="④", role=role_line(UPGRADE), head=(f"- Upgrade basis: {written}",))
                calls, _, _, _ = self.started(path)
                self.assertIn(f"Upgrade basis: {number}", calls[0]["prompt"].splitlines())
                self.assertLess(len(json.dumps(calls[0], ensure_ascii=False)), 800)

    def test_a_missing_work_tree_is_warned_about(self):
        path = self.order()
        proc = self.start(path)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertNotIn("WARNING", proc.stderr)
        git(self.top, "worktree", "remove", str(self.wt))
        proc = self.start(path)
        self.assertEqual(0, proc.returncode, proc.stderr)
        warned = [ln for ln in proc.stderr.splitlines() if "WARNING" in ln]
        self.assertEqual(1, len(warned), proc.stderr)
        self.assertIn(str(self.wt), warned[0])

    def test_pair_runs_through_the_entry_script(self):
        plugins = self.home / ".claude" / "plugins"
        plugins.mkdir()
        (plugins / "installed_plugins.json").write_text(json.dumps(
            {"version": 2, "plugins": {"devenv@devenv": [{"scope": "user", "installPath": str(ROOT),
                                                          "version": "x"}]}}), encoding="utf-8")
        path = self.order()
        proc = subprocess.run([sys.executable, str(ROOT / "baseline" / "files" / "scripts" / "devenv_engine.py"),
                               "pair", "start", str(path)], capture_output=True, text=True, encoding="utf-8",
                              cwd=str(self.top), env=self.env(), timeout=120)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.parse(proc.stdout)


class NameFieldTests(Case):
    def test_the_next_line_asks_for_names_and_says_what_to_do_without_the_field(self):
        path = self.order()
        _, _, _, last = self.started(path)
        for needle in ("each with its `name`", "If the Agent tool has no `name` field, spawn neither",
                       f"dispatch the implementation lane alone with the line `Order file: {path}`",
                       "call the review lane yourself after its return"):
            self.assertIn(needle, last)


class EntryTests(unittest.TestCase):
    def test_the_entry_and_usage_tables_hold_pair(self):
        entry = (ROOT / "baseline" / "files" / "scripts" / "devenv_engine.py").read_text(encoding="utf-8")
        self.assertIn('"pair": ("pair_loop.py", [])', entry)
        self.assertEqual(("start",), load("usage_log").MODES["pair_loop.py"])


if __name__ == "__main__":
    unittest.main()
