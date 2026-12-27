"""Tests for `dispatch close --triage`: the main session sorts each H of the outside second judgment into the commit that
fixed it or a debt line, and the close takes the verdict row as CONFIRMED.

S<n> are the scenarios of the design memo (S16 belongs to the guard's own unit). The cases build on the sandbox of
tests/test_dispatch_merge.py (MergeCase); the order here writes scripts/x.py on branch `feat/x`, and its second judgment
is a verdict of the outside review tool, recorded from a ledger the runner's own writer wrote. A close with the option
runs in this process, where three things are put in place, all in `triage`: the account's home (`pwd.getpwuid`, the one
place review_exempt.account_home reads), the guard's word (`hook_read.ROUNDS_WORDS` with `judge-triage` added; the
command asked about and settings_hit are the real ones) and, only for the user's answer, `exempt_check`.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dispatch_merge as merge  # noqa: E402  the sandbox helpers; its test classes are not imported
from test_dispatch_check import RETURN, ROOT, VERDICT  # noqa: E402

HOOK = ROOT / "scripts" / "hook_read.py"
BASH_FIXTURE = ROOT / "tests" / "fixtures" / "hooks" / "read_bash.json"
ON = "## review-rounds\nrounds: 3\njudge-triage: on\n"
OFF = "## review-rounds\nrounds: 3\n"
LAYER = "## paths\nrecords_root: .improve\n"
OUTSIDE = "\n## second-judgment\nlane: cross-critic\n"
STALL = "H1 · scripts/x.py:1 · class: stall origin: scripts/x.py:1 waits for ever"
REGRESS = "H2 · scripts/x.py:1 · regress: with x = 1 it printed a line, now it prints none"
HEAVY = "H1 · scripts/x.py:1 · class: gate opens wrongly · origin: scripts/x.py:1 lets a red result pass"
JUDGE = ".improve/engine/demo-judge-verdict.md"
ROUND_WAY = ("record one after that commit, and when the round is refused take the way its refusal names (the exemption "
             "question, a cap the user raises, the standing structure review)")
FIRST, JUDGED, FIXED, AGAIN = (f"2026-01-01T00:00:{s}Z" for s in ("05", "10", "20", "30"))


def load_script(name):
    spec = importlib.util.spec_from_file_location(f"{name}_for_triage_tests", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


XV = load_script("cross_verify_run")  # the runner: its ledger writer and tool name are used as they are


def answer(*findings, h=None):
    """A stage 1 answer of the runner's shape with the finding lines given; `h` is the count its line 2 says."""
    h = len(findings) if h is None else h
    body = "\n".join(findings) or "the change holds"
    return f"{'needs changes' if h else 'pass'}\nH {h} · M 0 · L 0\n{body}\nend S1 a1\n"


class TriageCase(merge.MergeCase):
    def setUp(self):
        super().setUp()
        (self.home / ".claude").mkdir()
        self.user(ON)
        self.project(LAYER + OUTSIDE)
        self.debts = self.area / "_tech-debt.md"
        self.debts.write_text("# Tech debt (engine)\n\n## Priority\n\n## Resolved\n", encoding="utf-8")

    def user(self, text, home=None, name="devenv.local.md"):
        path = (home or self.home) / ".claude" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def project(self, text):
        (self.top / ".claude" / "devenv.local.md").write_text(text, encoding="utf-8")

    def text(self, name="demo", commits=1):
        text = super().text(name)
        line = next(ln for ln in text.splitlines() if ln.startswith("쓰기 목록:"))
        return text.replace(line, f"쓰기 목록: (worktree `../wt` 안) `scripts/x.py` · 브랜치 `feat/x`(커밋 {commits}개) ; "
                                  f"(엔진 저장소 안) `.improve/engine/{name}-return.md`")

    def worked(self, commits=1):
        """demo sealed, its first commit made, returned, and its first review recorded with H 0. The order path."""
        def build():
            path = self.dispatch(text=self.text(commits=commits))
            self.put(self.wt, {"scripts/x.py": "x = 2\n"}, "work")
            (self.area / "demo-return.md").write_text(RETURN, encoding="utf-8")
            self.first()
            return path
        return self.stage(f"worked-{commits}", build)

    def first(self, text=VERDICT, at=FIRST):
        """The next round of the first review, recorded at `at`."""
        path = self.area / "demo-verdict.md"
        path.write_text(text, encoding="utf-8")
        self.record(path)
        self.stamp("demo", at)

    def judge(self, text, rnd=1):
        """Round `rnd` of the outside second judgment, recorded at JUDGED."""
        tag, stem = ("", "demo-judge") if rnd == 1 else (f".r{rnd}", f"demo-judge-r{rnd}")
        (self.area / ".xv").mkdir(exist_ok=True)
        XV.ledger_append(self.area / ".xv", stem, {"stage": "S1", "lane": XV.TOOL, "kind": "attempt-end",
                                                   "attempt": "a1", "outcome": "completed",
                                                   "answer_sha256": hashlib.sha256(text.encode()).hexdigest()})
        path = self.area / f"demo-judge-verdict{tag}.md"
        path.write_bytes(text.encode())
        self.record(path)
        self.stamp("demo-judge", JUDGED)

    def stamp(self, key, at):
        """The last ledger row of `key` says it was recorded at `at` (a test does not wait for the next second)."""
        ledger = self.top / ".improve" / "state" / "review-rounds.tsv"
        lines = ledger.read_text(encoding="utf-8").splitlines()
        n = max(i for i, ln in enumerate(lines) if ln.startswith(key + "\t"))
        cells = lines[n].split("\t")
        lines[n] = "\t".join((*cells[:6], at, *cells[7:]))
        ledger.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def fix(self, at=FIXED, value=3, where=None):
        """A commit of scripts/x.py whose committer time is `at`. Its full id."""
        with mock.patch.dict(os.environ, {"GIT_COMMITTER_DATE": at, "GIT_AUTHOR_DATE": at}):
            self.put(where or self.wt, {"scripts/x.py": f"x = {value}\n"}, "fix")
        return self.head(where or self.wt)

    def records_run(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "records.py"), args[0], str(self.top), "engine",
                               *args[1:]], capture_output=True, text=True, encoding="utf-8", timeout=60,
                              cwd=str(self.top), env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)))

    def debt(self, text, impact="low", source="demo-judge-verdict.md"):
        """A debt line written by `records debt`. Its number."""
        proc = self.records_run("debt", text, "--impact", impact, "--source", source)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return re.search(r"added: (TD-\d+)", proc.stdout).group(1)

    def triage(self, path, value, *flags, account=None, home=None, words=True, answers=None, meanwhile=None):
        """`dispatch close` with `--triage value`, in this process: (exit code, output). `account` is the account's
        home, `home` the HOME variable (each the sandbox home when not given), `words` whether the guard knows the
        setting's name, `answers` the (key, round) pairs the user answered (None: the real check runs), and
        `meanwhile` what another session does between the ledger check and the reading of the verdict."""
        dc = self.engine()
        load, asked = dc.load_sibling, []

        def sibling(name):
            module = load(name)
            if name == "hook_read":
                if meanwhile:
                    meanwhile()
                known = module.ROUNDS_WORDS.pattern.replace("|judge-triage", "")
                self.assertIn("|rounds)", known)
                module.ROUNDS_WORDS = re.compile(known.replace("|rounds)", "|rounds|judge-triage)") if words else known)
            return module

        def answered(top, key, rnd, home=None):
            asked.append((key, int(rnd)))
            return None if (key, int(rnd)) in answers else "no exemption"

        out, err = io.StringIO(), io.StringIO()
        place = str(home or self.home)
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.dict(os.environ, {"HOME": place, "USERPROFILE": place}))
            stack.enter_context(mock.patch("pwd.getpwuid",
                                           return_value=mock.Mock(pw_dir=str(account or self.home))))
            stack.enter_context(mock.patch.object(dc, "load_sibling", sibling))
            if answers is not None:
                stack.enter_context(mock.patch.object(dc, "exempt_check", answered, create=True))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            code = dc.main(["close", str(path), "--judged", "C8", *(["--triage", value] if value else []), *flags])
        self.asked = asked
        return code, out.getvalue() + err.getvalue()

    def row(self, out, n=6):
        found = [ln for ln in out.splitlines() if ln.startswith(f"C{n} · verdict · ")]
        self.assertEqual(1, len(found), out)
        return found[0]

    def taken(self, path, value, **more):
        """The close passes with this triage. (the row of the second judgment, the marker's `triage`)."""
        code, out = self.triage(path, value, **more)
        self.assertEqual(0, code, out)
        self.assertEqual("close: PASS", out.splitlines()[-1], out)
        row = self.row(out)
        self.assertTrue(row.startswith(f"C6 · verdict · CONFIRMED · {JUDGE}: H "), row)
        return row, json.loads(self.marker().read_text(encoding="utf-8"))["triage"]

    def not_taken(self, path, value, *needles, flags=(), **more):
        """The close fails on the second judgment's row alone, whose line holds each needle; nothing is closed."""
        code, out = self.triage(path, value, *flags, **more)
        self.assertEqual(6, code, out)
        self.assertRegex(out.splitlines()[-1], r"^close: (?:DRY-RUN )?FAIL 1\b", out)
        row = self.row(out)
        self.assertTrue(row.startswith("C6 · verdict · FAIL · "), row)
        for needle in needles:
            self.assertIn(needle, row)
        self.assertFalse(self.marker().exists())
        return row

    def sorted_two(self):
        """H1 (a stall) and H2 (a regression) judged, each with its debt line. (order path, the option's value)."""
        path = self.worked()
        self.judge(answer(STALL, REGRESS))
        one = self.debt("demo r1 H1: waits. Basis: never seen.")
        two = self.debt("demo r1 H2: prints none. Basis: one caller.", impact="medium")
        return path, f"r1:{one}=H1,{two}=H2/stall"


class BacklogTests(TriageCase):
    def test_s1_every_h_in_the_backlog_closes_the_order(self):
        path, value = self.sorted_two()
        code, out = self.triage(path, value, "--dry-run")
        self.assertEqual((0, "close: DRY-RUN PASS (4 rows not run)"), (code, out.splitlines()[-1]), out)
        self.assertFalse(self.marker().exists())
        row, kept = self.taken(path, value)
        self.assertEqual(f"C6 · verdict · CONFIRMED · {JUDGE}: H 2 (round 1) · backlog: TD-001 low (H1); TD-002 medium "
                         f"(H2 as stall)", row)
        digest = hashlib.sha256((self.top / JUDGE).read_bytes()).hexdigest()
        self.assertEqual({"verdict": JUDGE, "round": 1, "sha256": digest, "commits": {},
                          "debts": {"TD-001": ["H1"], "TD-002": ["H2"]}, "classes": {"H2": "stall"}, "answered": []},
                         kept)

    def test_s1_one_debt_line_may_hold_several_h_and_each_light_class_is_taken(self):
        path = self.worked()
        self.judge(answer(*(f"H{n} · scripts/x.py:1 · class: {word}" for n, word in
                            enumerate(("stall · origin: a.py:1", "멈춤 origin: a.py:1", "doc mismatch · origin: a.py:1",
                                       "문서 어긋남 · origin: a.py:1"), 1)),
                          "H5 [H same cause] · scripts/x.py:1 · regress: README says two, one is printed"))
        td = self.debt("demo r1 H1, H2, H3, H4 and H5: small. Basis: rare.")
        row, kept = self.taken(path, f"r1:{td}=H1-H3+H5/doc+H4")
        self.assertTrue(row.endswith("backlog: TD-001 low (H1, H2, H3, H4, H5 as doc)"), row)
        self.assertEqual({"H5": "doc"}, kept["classes"])

    def test_s4_an_h_of_another_class_goes_to_the_backlog_only_on_the_users_answer_for_each(self):
        path = self.worked()
        self.judge(answer(HEAVY, HEAVY.replace("H1", "H2").replace("gate opens wrongly", "data loss")))
        td = self.debt("demo r1 H1 and H2: opens. Basis: needs two writers.")
        value = f"r1:{td}=H1-H2"
        row = self.not_taken(path, value, "H1: ", "gate opens wrongly", "`demo-judge-open-H1` and `round 1`",
                             "`Run round 1 once`", "--key demo-judge-open-H1 --round 1", "H2: ", "data loss")
        self.assertIn("(the exempt check says: review_exempt: ", row)  # the real check ran and refused
        row = self.not_taken(path, value, "H2: ", answers=[("demo-judge-open-H1", 1)])
        self.assertNotIn("H1: ", row)
        self.not_taken(path, value, "H1: ", answers=[("demo-judge-open-H1", 2), ("demo-judge-open-H2", 1)])
        row, kept = self.taken(path, value, answers=[("demo-judge-open-H1", 1), ("demo-judge-open-H2", 1)])
        self.assertTrue(row.endswith("backlog: TD-001 low (H1 the user's answer, H2 the user's answer)"), row)
        self.assertEqual(["H1", "H2"], kept["answered"])

    def test_s11_a_debt_line_that_does_not_carry_the_h_is_refused(self):
        path = self.worked()
        self.judge(answer(STALL))
        good = "demo r1 H1: waits. Basis: rare."
        cases = [(self.debt(good, impact="high"), "Impact: high"), (self.debt(good, impact="unknown"), "Impact: unknown"),
                 (self.debt(good, source="other-judge-verdict.md"), "Source: other-judge-verdict.md"),
                 (self.debt(good, source="demo-judge-verdict.r2.md"), "Source: demo-judge-verdict.r2.md"),
                 (self.debt("demo r1 H1: waits, no reason given."), "no `Basis:`"),
                 (self.debt("demo r1 H1: waits. Basis:"), "no `Basis:`"),
                 (self.debt("demo r1 H10 and H11: waits. Basis: rare."), "does not name H1"),
                 ("TD-099", "holds 0 open lines of it")]
        done = self.debt(good)
        self.assertEqual(0, self.records_run("resolve", done, "fixed").returncode)
        cases.append((done, "resolved"))
        with self.debts.open("a", encoding="utf-8") as fh:
            fh.write(f"- [ ] **TD-050**: {good}\n- [ ] **TD-051**: {good} Impact: low · Source: demo-judge-verdict.md\n")
        cases += [("TD-050", "not a line `records debt` wrote"), ("TD-051", "not a line `records debt` wrote")]
        for td, needle in cases:
            with self.subTest(td=td, needle=needle):
                self.not_taken(path, f"r1:{td}=H1", f"H1: {td}", needle, flags=("--dry-run",))
        self.debts.unlink()
        code, out = self.triage(path, "r1:TD-001=H1", "--dry-run")
        self.assertEqual(6, code, out)
        self.assertIn("H1: TD-001: _tech-debt.md cannot be read", self.row(out))

    def test_s11_the_impact_is_the_one_records_wrote_not_one_in_the_text(self):
        path = self.worked()
        self.judge(answer(STALL))
        dash = chr(0x2014)
        td = self.debt(f"demo r1 H1: waits. Basis: rare. {dash} Impact: low · Source: demo-judge-verdict.md · Created: "
                       f"2026-01-01", impact="high")
        self.not_taken(path, f"r1:{td}=H1", "Impact: high")

    def test_s18_a_line_whose_class_is_not_whole_and_single_is_not_light(self):
        path = self.worked()
        lines = ("H1 · x.py:1 · class: stall, gate opens wrongly · origin: a.py:1",
                 "H2 · x.py:1 · class: stall · origin: a.py:1 · class: data loss",
                 "H3 · x.py:1 · quote: the rule says so", "H4 · x.py:1 · regress: it printed one", "H5 · x.py:1 · broken",
                 "H6 · x.py:1 · class: stalls · origin: a.py:1", "H7 · x.py:1 · class: stall · Class: data loss")
        self.judge(answer(*lines))
        td = self.debt("demo r1 H1 H2 H3 H4 H5 H6 H7: small. Basis: rare.")
        row = self.not_taken(path, f"r1:{td}=H1-H7", answers=[])
        for n in range(1, 8):
            self.assertIn(f"H{n}: ", row)
        self.assertEqual([(f"demo-judge-open-H{n}", 1) for n in range(1, 8)], self.asked)

    def test_s18_the_main_session_names_the_class_of_a_regress_line_alone(self):
        path = self.worked()
        self.judge(answer(HEAVY, STALL.replace("H1", "H2"), "H3 · x.py:1 · quote: the rule says so",
                          "H4 · x.py:1 · class: data loss · regress: it kept the file"))
        td = self.debt("demo r1 H1 H2 H3 H4: small. Basis: rare.")
        row = self.not_taken(path, f"r1:{td}=H1/stall+H2/doc+H3/stall+H4/stall",
                             answers=[(f"demo-judge-open-H{n}", 1) for n in range(1, 5)])
        for n, word in ((1, "stall"), (2, "doc"), (3, "stall"), (4, "stall")):
            self.assertIn(f"H{n}: /{word} names the class of a line with `regress:` and no `class:`", row)


class CommitTests(TriageCase):
    def judged(self, *lines):
        path = self.worked(commits=2)
        self.judge(answer(*lines))
        return path

    def test_s2_a_fix_commit_with_a_later_first_round_closes_the_order(self):
        path = self.judged(HEAVY, REGRESS, STALL.replace("H1", "H3"))
        fixed = self.fix()
        self.first(VERDICT + "round 2\n", AGAIN)
        td = self.debt("demo r1 H3: waits. Basis: rare.")
        row, kept = self.taken(path, f"r1:{fixed[:7]}=H1-H2,{td}=H3")
        self.assertEqual(f"C6 · verdict · CONFIRMED · {JUDGE}: H 3 (round 1) · {fixed[:12]}: 2 (heavy H1-H2) · backlog: "
                         f"TD-001 low (H3)", row)
        self.assertEqual(({fixed: ["H1", "H2"]}, {"TD-001": ["H3"]}), (kept["commits"], kept["debts"]))

    def test_s2_the_row_names_the_heavy_h_of_a_commit_apart(self):
        path = self.judged(STALL, *(HEAVY.replace("H1", f"H{n}") for n in (2, 3, 4)), REGRESS.replace("H2", "H5"),
                           HEAVY.replace("H1", "H6"))
        fixed = self.fix()
        self.first(VERDICT + "round 2\n", AGAIN)
        row, _ = self.taken(path, f"r1:{fixed}=H1-H4+H5/doc,{fixed[:9]}=H6")
        self.assertTrue(row.endswith(f"{fixed[:12]}: 6 (heavy H2-H4 H6; H5 as doc)"), row)

    def test_s12_a_commit_the_first_review_did_not_follow_is_refused_with_the_way(self):
        path = self.judged(STALL)
        fixed = self.fix()
        value = f"r1:{fixed[:12]}=H1"
        needle = f"{fixed[:12]}: no round of the first review with H 0 is recorded after it: {ROUND_WAY}"
        self.not_taken(path, value, needle)
        self.first(VERDICT + "round 2\n", FIXED)  # in the same second
        self.not_taken(path, value, needle)
        self.stamp("demo", AGAIN)
        self.taken(path, value)

    def test_s12_a_first_round_after_the_commit_that_left_h_is_no_proof(self):
        path = self.judged(STALL)
        fixed = self.fix()
        self.first("# verdict\nH 1 · M 0 · L 0\n", AGAIN)
        code, out = self.triage(path, f"r1:{fixed}=H1")
        self.assertEqual(6, code, out)
        self.assertIn("with H 0 is recorded after it", self.row(out))
        self.assertIn("C5 · verdict · FAIL", out)

    def test_s12_a_commit_of_before_the_verdict_or_of_another_branch_is_refused(self):
        path = self.judged(STALL)
        for at in ("2026-01-01T00:00:09Z", JUDGED):
            with self.subTest(at=at):
                fixed = self.fix(at)
                self.first(VERDICT + f"after {at}\n", AGAIN)
                self.not_taken(path, f"r1:{fixed}=H1", "not made after the verdict was recorded", JUDGED,
                               flags=("--dry-run", "--sorted", "feat/x", "--reason", "the loop adds a commit"))
                merge.git(self.wt, "reset", "-q", "--hard", "HEAD~1")
        self.fix()
        self.first(VERDICT + "last\n", AGAIN)
        away = self.lane_tree("away")
        other = self.fix(value=4, where=away)
        sort = ("--sorted", f"feat/away,{away}", "--reason", "another lane")
        self.not_taken(path, f"r1:{other}=H1", f"{other[:12]}: it is on no branch of the write list", flags=sort)
        self.not_taken(path, "r1:abcdef0=H1", "abcdef0: no such commit", flags=sort)
        merge.git(self.top, "branch", "abcdef0", "feat/x")  # a branch of that name is not the commit
        self.not_taken(path, "r1:abcdef0=H1", "abcdef0: no such commit",
                       flags=("--sorted", f"feat/away,abcdef0,{away}", "--reason", "another lane"))

    def test_s12_s14b_the_test_option_of_the_first_design_is_unknown(self):
        path = self.judged(STALL)
        fixed = self.fix()
        code, out = self.triage(path, f"r1:{fixed}=H1", "--triage-test", f"{fixed}=python -m unittest test_x")
        self.assertEqual(2, code, out)
        self.assertIn("unknown option --triage-test", out)


class GateTests(TriageCase):
    def test_s3_each_h_is_sorted_once_and_no_other_number(self):
        path, value = self.sorted_two()
        one, two = value[3:].split(",")
        for wrong, needle in ((f"r1:{one}", "H2 is not sorted"), (f"{value},TD-002=H1", "H1 is sorted 2 times"),
                              (f"{value},TD-002=H7", "H7 is not in the verdict"),
                              (f"r1:{two}", "H1 is not sorted")):
            with self.subTest(wrong=wrong):
                self.not_taken(path, wrong, needle, flags=("--dry-run",))
        self.taken(path, value)

    def test_the_numbered_h_lines_must_be_the_h_of_the_ledger(self):
        path = self.worked()
        for rnd, (text, value) in enumerate(((answer(STALL, h=2), "TD-001=H1"),
                                             (answer(STALL, STALL, h=2), "TD-001=H1"),
                                             (answer(STALL, STALL, REGRESS, h=2), "TD-001=H1+H2/stall")), 1):
            with self.subTest(text=text):
                self.judge(text, rnd)
                source = f"demo-judge-verdict{f'.r{rnd}' if rnd > 1 else ''}.md"
                td = self.debt("demo H1 H2: small. Basis: rare.", source=source)
                self.not_taken(path, f"r{rnd}:{value.replace('TD-001', td)}", "are not the 2 H of the ledger",
                               "--abandon --reason", flags=("--dry-run",))

    def test_s5_a_subagent_neither_closes_with_a_triage_nor_writes_the_marker(self):
        self.dispatch()
        close = ("python3 ~/.claude/scripts/devenv_engine.py dispatch close .improve/engine/demo-order.md --triage "
                 "'r1:69afde1=H1-H4,TD-118=H5'")
        self.assertIsNone(self.decision(close))
        for command in (close, f"{close} --dry-run", "echo '{}' > .improve/state/dispatch-seal/demo.closed"):
            self.assertEqual("deny", self.decision(command, sub=True), command)

    def decision(self, command, sub=False):
        data = json.loads(BASH_FIXTURE.read_text(encoding="utf-8"))
        data.update(cwd=str(self.top))
        data["tool_input"]["command"] = command
        if sub:
            data["agent_id"] = "a0123456789abcdef"
        proc = subprocess.run([sys.executable, str(HOOK), "--root", str(self.tmp / "root")], input=json.dumps(data),
                              capture_output=True, text=True, encoding="utf-8", cwd=str(self.top), timeout=60,
                              env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)))
        self.assertEqual(0, proc.returncode, proc.stderr)
        return (json.loads(proc.stdout).get("hookSpecificOutput") or {}).get("permissionDecision") \
            if proc.stdout.strip() else None

    def test_s6_a_verdict_changed_after_its_record_is_not_taken(self):
        path, value = self.sorted_two()
        with (self.top / JUDGE).open("a", encoding="utf-8") as fh:
            fh.write("one more line\n")
        self.not_taken(path, value, "not recorded in review-rounds.tsv")

    def test_s6_a_verdict_changed_while_the_close_reads_it_is_not_taken(self):
        path, value = self.sorted_two()
        later = answer(STALL, REGRESS.replace("one", "two"))
        self.not_taken(path, value, "cannot be read as it was recorded",
                       meanwhile=lambda: (self.top / JUDGE).write_text(later, encoding="utf-8"))

    def test_s7_the_triage_names_the_last_round(self):
        path, value = self.sorted_two()
        self.judge(answer(STALL, REGRESS + " again"), 2)
        self.not_taken(path, value, "it sorts round 1", "last round is 2")

    def test_s8_the_setting_is_one_line_of_the_user_layer(self):
        path, value = self.sorted_two()
        self.user(ON.replace("rounds: 3", "- rounds: 3\n\n```\njudge-triage: off\n```"))
        code, out = self.triage(path, value, "--dry-run")
        self.assertEqual(0, code, out)
        for text in (OFF, ON.replace(": on", ": off"), ON.replace(": on", ": yes"), ON + "judge-triage: on\n",
                     ON + "judge-triage: off\n", ON + "\n## review-rounds\nJudge_Triage: on\n",
                     ON.replace("judge-t", "Judge-t"), "judge-triage: on\n" + OFF, "## values\njudge-triage: on\n",
                     ON.replace("## review-rounds", "## review-rounds\n```\n")):
            with self.subTest(text=text):
                self.user(text)
                self.not_taken(path, value, "one line `judge-triage: on`", flags=("--dry-run",))
        (self.home / ".claude" / "devenv.local.md").write_bytes(ON.encode() + b"\xff\n")
        elsewhere = self.tmp / "elsewhere"
        self.user(OFF, home=elsewhere)
        self.not_taken(path, value, "whether it is open cannot be read", home=elsewhere, flags=("--dry-run",))
        (self.home / ".claude" / "devenv.local.md").unlink()
        self.not_taken(path, value, "one line `judge-triage: on`", flags=("--dry-run",))
        self.user(ON, name="handoff-rules.local.md")
        self.project(LAYER + OUTSIDE + "\n" + ON)
        self.not_taken(path, value, "one line `judge-triage: on`")

    def test_s9_the_first_reviews_row_takes_no_triage(self):
        path, value = self.sorted_two()
        self.first(f"# verdict\nH 1 · M 0 · L 0\n{STALL}\n")
        code, out = self.triage(path, value)
        self.assertEqual((6, "C5 · verdict · FAIL · .improve/engine/demo-verdict.md: H 1"), (code, self.row(out, 5)), out)
        self.assertTrue(self.row(out).startswith("C6 · verdict · CONFIRMED · "), out)
        self.assertFalse(self.marker().exists())

    def test_s9_a_judgement_row_that_names_the_verdict_takes_no_triage(self):
        text = self.text().replace("- C8 · 판단: 반환 표가 맞다", f"- C8 · 판단: `{JUDGE}`를 읽었다")
        self.assertIn(f"C8 · 판단: `{JUDGE}`", text)
        path = self.dispatch(text=text)
        self.put(self.wt, {"scripts/x.py": "x = 2\n"}, "work")
        (self.area / "demo-return.md").write_text(RETURN, encoding="utf-8")
        self.first()
        self.judge(answer(STALL))
        code, out = self.triage(path, f"r1:{self.debt('demo r1 H1: waits. Basis: rare.')}=H1")
        self.assertEqual(6, code, out)
        self.assertIn(f"C8 · 판단 · FAIL · {JUDGE}: H 1\n", out)

    def test_an_order_without_a_second_judgment_row_takes_no_triage(self):
        text = "\n".join(ln for ln in self.text().replace("등급: ④", "등급: ③").splitlines()
                         if not ln.startswith("- C6 ")) + "\n"
        path = self.dispatch(text=text)
        self.put(self.wt, {"scripts/x.py": "x = 2\n"}, "work")
        (self.area / "demo-return.md").write_text(RETURN, encoding="utf-8")
        self.first()
        code, out = self.triage(path, "r1:TD-001=H1")
        self.assertEqual(6, code, out)
        self.assertIn("close: --triage: no verdict row of this order names demo-judge-verdict.md\n", out)

    def test_s10_only_the_outside_lane_is_triaged(self):
        path, value = self.sorted_two()
        for layer in (LAYER, LAYER + OUTSIDE.replace("cross-critic", "judge-med"), LAYER + OUTSIDE + "lane: judge-med\n"):
            with self.subTest(layer=layer):
                self.project(layer)
                self.not_taken(path, value, "`## second-judgment`", "cross-critic", flags=("--dry-run",))

    def test_s13_the_closed_order_merges_and_takes_a_completed_row(self):
        path, value = self.sorted_two()
        self.taken(path, value)
        self.assertIn("merge: PASS demo", self.merges(path))
        proc = self.records_run("add", "demo", "Completed", "sorted")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def standing(self, commits=1):
        """demo with three verdicts with H in its count (two of the first review, one of the second judgment)."""
        path = self.dispatch(text=self.text(commits=commits))
        self.put(self.wt, {"scripts/x.py": "x = 2\n"}, "work")
        (self.area / "demo-return.md").write_text(RETURN, encoding="utf-8")
        for text in ("# verdict\nH 1 · M 0 · L 0\none\n", "# verdict\nH 1 · M 0 · L 0\ntwo\n", VERDICT):
            self.first(text)
        self.judge(answer(STALL))
        return path

    def test_s14a_a_unit_that_stands_for_a_structure_review_closes_on_the_backlog(self):
        path = self.standing()
        proc = self.run_check("order", "--reseal", "again", str(path))
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("demo needs a structure review", proc.stdout)
        self.taken(path, f"r1:{self.debt('demo r1 H1: waits. Basis: rare.')}=H1")

    def test_s14b_its_fix_commit_waits_for_a_first_round_after_it(self):
        path = self.standing(commits=2)
        self.not_taken(path, f"r1:{self.fix()}=H1", ROUND_WAY)

    def test_s15_an_h_zero_verdict_needs_no_triage_and_takes_none(self):
        path = self.worked()
        self.judge(answer())
        self.not_taken(path, "r1:TD-001=H1", "H 0 has nothing to sort")
        code, out = self.triage(path, None)
        self.assertEqual((0, f"C6 · verdict · PASS · {JUDGE}: H 0 (round 1 in the ledger)"), (code, self.row(out)), out)
        self.assertNotIn("triage", json.loads(self.marker().read_text(encoding="utf-8")))

    def test_s17_a_guard_without_the_word_keeps_the_option_shut(self):
        path, value = self.sorted_two()
        self.not_taken(path, value, "guard", "`judge-triage`", words=False)

    def test_s17_the_setting_is_read_in_the_accounts_home_only(self):
        path, value = self.sorted_two()
        account = self.tmp / "account"
        self.user(OFF, home=account)
        self.not_taken(path, value, "one line `judge-triage: on`", account=account, flags=("--dry-run",))  # HOME has it
        for text in (OFF, ON):
            with self.subTest(text=text):
                self.user(text, home=account)
                self.not_taken(path, value, "--home", "the account's home", account=account, home=account,
                               flags=("--dry-run", "--home", str(self.home)))
        code, out = self.triage(path, value, "--home", str(self.home), "--dry-run")  # --home is the account's home
        self.assertEqual(0, code, out)

    def test_a_value_that_is_no_triage_is_a_usage_error(self):
        path, value = self.sorted_two()
        for wrong in ("H1", "TD-001=H1", "r0:TD-001=H1", "r1:", "r1:TD-001", "r1:TD-001=", "r1:TD-001=H0",
                      "r1:TD-001=M1", "r1:TD-001=H1,", "r1:abc=H1", "r1:main=H1", "r1:TD-1=H2-H1", "r1:TD-1=H1/data",
                      "r1:TD-1=H1-H2/stall", "r1:TD-1=H1 H2"):
            with self.subTest(wrong=wrong):
                code, out = self.triage(path, wrong)
                self.assertEqual(2, code, out)
                self.assertIn("--triage takes", out)
        code, out = self.triage(path, value, "--triage", value)
        self.assertEqual(2, code, out)
        self.assertIn("once", out)
        proc = self.run_check("close", str(path), "--abandon", "--reason", "x", "--triage", value)
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)


PLAIN = """C1 · run · PASS · exit 0 · feat/x
C2 · run · PASS · exit 0
C3 · grep0 · PASS · no match
C4 · files0 · PASS · no file
C5 · verdict · PASS · .improve/engine/demo-verdict.md: H 0 (round 1 in the ledger)
C6 · verdict · {row}
C7 · registry · PASS · expected 0 rows, found 0 (0 added after the seal)
C8 · 판단 · CONFIRMED · main confirmed (--judged)
close: verdicts used: .improve/engine/demo-verdict.md (round 1, sha256 {first}), \
.improve/engine/demo-judge-verdict.md (round 1, sha256 {judge})
{end}
"""


class PlainCloseTests(TriageCase):
    def test_s8_without_the_option_the_output_is_the_one_of_before(self):
        """The whole output of a close without the option, as the engine of 3591fce printed it: with the setting off
        and on, for an H 0 verdict and for one that left H."""
        for user in (OFF, ON):
            for findings in ((), (STALL, REGRESS)):
                with self.subTest(user=user, findings=findings):
                    self.setUp()
                    path = self.worked()
                    self.user(user)
                    self.judge(answer(*findings))
                    proc = self.close(path, "--judged", "C8")
                    self.assertEqual("", proc.stderr)
                    self.assertEqual(self.expected(len(findings)), proc.stdout)
                    self.assertEqual(6 if findings else 0, proc.returncode)

    def expected(self, h):
        first, judge = (hashlib.sha256((self.area / f"demo-{n}.md").read_bytes()).hexdigest()[:12]
                        for n in ("verdict", "judge-verdict"))
        end = ("close: FAIL 1" if h else
               f"close: next: write the registry row: <python> ~/.claude/scripts/devenv_engine.py records add {self.top} "
               f"engine demo Completed '<summary>'\nclose: PASS")
        return PLAIN.format(row=f"FAIL · {JUDGE}: H {h}" if h else f"PASS · {JUDGE}: H 0 (round 1 in the ledger)",
                            first=first, judge=judge, end=end)


if __name__ == "__main__":
    unittest.main()
