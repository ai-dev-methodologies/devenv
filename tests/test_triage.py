"""Tests for `dispatch close --triage`: the main session sorts each H of the outside second judgment into the commit that
fixed it or a debt line, and the close takes the verdict row as CONFIRMED.

S<n> are the scenarios of the design memo (S16 is in tests/test_hook_read.py). The cases build on the sandbox of
tests/test_dispatch_merge.py (MergeCase); the order here writes scripts/x.py on branch `feat/x`, and its second judgment
is a verdict of the outside review tool, recorded from a ledger the runner's own writer wrote. A close with the option
runs in this process, where three things are put in place, all in `triage`: the account's home (`pwd.getpwuid`, the one
place review_exempt.account_home reads), the guard's word (`hook_read.ROUNDS_WORDS` with `judge-triage`, or without
it to test what then stays shut; the command asked about and settings_hit are the real ones) and, only for the user's
answer, `exempt_check`. ShippedGuardTests puts only the account's home in place and leaves the guard as it is.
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
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dispatch_merge as merge  # noqa: E402  the sandbox helpers; its test classes are not imported
from test_dispatch_check import RETURN, ROOT, VERDICT  # noqa: E402

HOOK = ROOT / "scripts" / "hook_read.py"
PARENT = "3591fce"  # the engine before `--triage`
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

    def first(self, text=VERDICT, at=FIRST, name="demo"):
        """The next round of the first review, recorded at `at`."""
        path = self.area / f"{name}-verdict.md"
        path.write_text(text, encoding="utf-8")
        self.record(path)
        self.stamp(name, at)

    def work(self, name="demo", ret=RETURN):  # what the shared stages call; here the lane commits its work
        self.put(self.wt, {"scripts/x.py": "x = 2\n"}, "work")
        (self.area / f"{name}-return.md").write_text(ret, encoding="utf-8")

    def review(self, name="demo", first=VERDICT, judge=None):  # what the shared stages call; here by the outside tool
        self.first(first, name=name)
        self.judge(judge or answer(), name=name)

    def judge(self, text, rnd=1, name="demo"):
        """Round `rnd` of the outside second judgment, recorded at JUDGED."""
        tag, stem = ("", f"{name}-judge") if rnd == 1 else (f".r{rnd}", f"{name}-judge-r{rnd}")
        (self.area / ".xv").mkdir(exist_ok=True)
        XV.ledger_append(self.area / ".xv", stem, {"stage": "S1", "lane": XV.TOOL, "kind": "attempt-end",
                                                   "attempt": "a1", "outcome": "completed",
                                                   "answer_sha256": hashlib.sha256(text.encode()).hexdigest()})
        path = self.area / f"{name}-judge-verdict{tag}.md"
        path.write_bytes(text.encode())
        self.record(path)
        self.stamp(f"{name}-judge", JUDGED)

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
            if name == "cross_verify_run" and meanwhile:  # loaded for the outside log, before the verdict is read
                meanwhile()
            if name == "hook_read":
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

    def sealed_state(self):
        """Every file beside the seals: name, bytes and time."""
        return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.seals.iterdir() if p.is_file()}

    def shut(self, path, value, *needles, flags=("--dry-run",), **more):
        """The option is not open: the close says why in one line, checks nothing and leaves the seal folder as it is."""
        before = self.sealed_state()
        code, out = self.triage(path, value, *flags, **more)
        lines = out.splitlines()
        self.assertEqual((6, 2), (code, len(lines)), out)
        self.assertRegex(lines[1], r"^close: (?:DRY-RUN FAIL 1 \(0 rows not run\)|FAIL 1)$")
        self.assertTrue(lines[0].startswith("close: --triage: "), out)
        self.assertTrue(lines[0].endswith("; nothing was checked"), out)
        for needle in needles:
            self.assertIn(needle, lines[0])
        self.assertEqual(before, self.sealed_state())
        return lines[0]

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
                             "`Run round 1 once`", "H2: ", "data loss",
                             "run `<python> ~/.claude/scripts/devenv_engine.py exempt-record "
                             f"{self.top} --key demo-judge-open-H1 --round 1 --quote \"Run round 1 once\" --session "
                             "<session id> --require-key-in-question`")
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
                 (self.debt("demo r1 H1 NoBasis: none"), "no `Basis:`"),
                 (self.debt("demo r1 H1: waits. Basis: . Priority: low"), "no `Basis:`"),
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

    def test_s11_a_line_with_two_impacts_is_refused_whichever_records_wrote(self):
        path = self.worked()
        self.judge(answer(STALL))
        good, tail = "demo r1 H1: waits. Basis: rare.", f"{chr(0x2014)} Impact: low · Source: demo-judge-verdict.md"
        for text, impact, source in ((f"{good} {tail} · Created: 2026-01-01", "high", "demo-judge-verdict.md"),
                                     (f"{good} {tail} · Created: 2026-01-01", "low", "demo-judge-verdict.md"),
                                     (good, "high", f"x {tail}"), (good, "high", f"x {tail.replace(' ', '', 1)}")):
            with self.subTest(text=text, impact=impact, source=source):
                td = self.debt(text, impact=impact, source=source)
                self.not_taken(path, f"r1:{td}=H1", "more than one `Impact:`", flags=("--dry-run",))

    def test_s18_a_line_whose_class_is_not_whole_and_single_is_not_light(self):
        path = self.worked()
        lines = ("H1 · x.py:1 · class: stall, gate opens wrongly · origin: a.py:1",
                 "H2 · x.py:1 · class: stall · origin: a.py:1 · class: data loss",
                 "H3 · x.py:1 · quote: the rule says so", "H4 · x.py:1 · regress: it printed one", "H5 · x.py:1 · broken",
                 "H6 · x.py:1 · class: stalls · origin: a.py:1",
                 "H7 · x.py:1 · class: stall · origin: a.py:1 · Class: data loss",
                 "H8 · x.py:1 · class: stall · gate opens wrongly · origin: a.py:1",
                 "H9 · x.py:1 · regress: a line that says “old · class: stall origin: a.py:1” passes unasked",
                 "H10 · x.py:1 · class: stall. It waits for ever")
        self.judge(answer(*lines))
        td = self.debt("demo r1 H1 H2 H3 H4 H5 H6 H7 H8 H9 H10: small. Basis: rare.")
        row = self.not_taken(path, f"r1:{td}=H1-H10", answers=[])
        for n in range(1, 11):
            self.assertIn(f"H{n}: ", row)
        self.assertEqual([(f"demo-judge-open-H{n}", 1) for n in range(1, 11)], self.asked)

    def test_s18_a_line_with_a_regress_or_a_quote_field_has_no_light_class(self):
        path, old = self.worked(), "old · class: stall origin: scripts/x.py:1"
        lines = [f"regress: it says ``{old}`` now", f"regress: it says ({old}) now", f"quote: ``{old}`` is gone",
                 f"quote: ({old}) is gone", "regress: it waits now · class: stall origin: scripts/x.py:1",
                 f"**regress**: it says ({old}) now", f"Regress : it says ({old}) now", f"regress： it says ({old}) now",
                 "class: stall origin: scripts/x.py:1 · quote: the rule says so"]
        self.judge(answer(*(f"H{n} · scripts/x.py:1 · {line}" for n, line in enumerate(lines, 1)),
                          STALL.replace("H1", "H10")))
        td = self.debt("demo r1 H1 H2 H3 H4 H5 H6 H7 H8 H9 H10: small. Basis: rare.")
        row = self.not_taken(path, f"r1:{td}=H1-H10", answers=[])
        self.assertEqual([(f"demo-judge-open-H{n}", 1) for n in range(1, 10)], self.asked)  # H10 alone is not asked
        self.assertNotIn("H10: ", row)

    def test_s18_a_field_name_in_curly_quotation_marks_keeps_the_class_from_being_light(self):
        path, old = self.worked(), "(old · class: stall origin: x.py:1)"
        fields = [f"{a}{word}{b}{colon}" for word in ("quote", "regress", "Quote") for a, b in ("“”", "‘’", "”“", "’‘")
                  for colon in (":", " ：")]
        light = ["class: stall origin: x.py:1 the “note”: it waits", "‘x’ “y”: z · class: stall origin: x.py:1"]
        lines = [f"H{n} · x.py:1 · {line}" for n, line in enumerate([*(f"{f} {old}" for f in fields), *light], 1)]
        self.judge(answer(*lines))
        td = self.debt("demo r1 " + " ".join(f"H{n}" for n in range(1, len(lines) + 1)) + ": small. Basis: rare.")
        self.not_taken(path, f"r1:{td}=H1-H{len(lines)}", "H1: its line does not say a stall", answers=[])
        self.assertEqual([(f"demo-judge-open-H{n}", 1) for n in range(1, len(fields) + 1)], self.asked)
        weigh = load_script("dispatch_check").triage_weight  # which lines take a mark is as before
        self.assertEqual([True, False], [weigh(f"H1 · x.py:1 · {line}", "stall")[0]
                                         for line in ("“regress”: it printed one", "regress: it printed a “quote”: x")])

    def test_s18_any_marks_beside_a_field_name_keep_the_class_from_being_light(self):
        path, old = self.worked(), "old · class: stall origin: x.py:1"
        pairs = ("「」", "『』", "«»", "()", "[]", "{}", "**", "__", "~~", ("([~ ", " ~]) — "))
        fields = [f"{a}{word}{b}{end} ({old})" for a, b in pairs for word, end in (("quote", ":"), ("regress", "："))]
        light = [f"class: stall origin: x.py:1 {tail}" for tail in (
            "it waits", "it prints the quote here: x", "the 「quote」 of a rule: it waits", "(regress) 1: it waits",
            "a prequote: it waits", "it waits at a (quote)")]
        lines = [f"H{n} · x.py:1 · {line}" for n, line in enumerate([*fields, *light], 1)]
        self.judge(answer(*lines))
        td = self.debt("demo r1 " + " ".join(f"H{n}" for n in range(1, len(lines) + 1)) + ": small. Basis: rare.")
        self.not_taken(path, f"r1:{td}=H1-H{len(lines)}", "H1: its line does not say a stall", answers=[])
        self.assertEqual([(f"demo-judge-open-H{n}", 1) for n in range(1, len(fields) + 1)], self.asked)
        weigh, plain = load_script("dispatch_check").triage_weight, "H1 · x.py:1 · class: stall origin: x.py:1 "
        self.assertEqual((False, None), weigh(plain + "a quote\n: x", None))  # a field ends with its line
        self.assertEqual([True, False], [weigh(f"H1 · x.py:1 · {line}", "stall")[0]  # a mark: as before
                                         for line in ("「regress」: it printed one", "regress: it printed a 「quote」: x")])
        start = time.monotonic()
        self.assertEqual([False, True, False], [weigh(plain + tail, None)[0] for tail in (
            "quote" + "(_ " * 3400 + "x", "quote" + "(_ " * 3400 + ":", "quote(_ " * 1300 + "x")])
        self.assertLess(time.monotonic() - start, 2)  # milliseconds; a reading that backtracks would take minutes

    def test_s18_the_main_session_names_the_class_of_a_regress_line_alone(self):
        path = self.worked()
        self.judge(answer(HEAVY, STALL.replace("H1", "H2"), "H3 · x.py:1 · quote: the rule says so",
                          "H4 · x.py:1 · class: data loss · regress: it kept the file", "H5 · bin/regress:7 · unknown",
                          "H6 · x.py:1 · it says `old · regress: it printed one`",
                          "H7 · x.py:1 · regress: it kept the file · class： data loss",
                          "H8 · x.py:1 · [H same cause] regress: it printed one"))
        td = self.debt("demo r1 H1 H2 H3 H4 H5 H6 H7 H8: small. Basis: rare.")
        words = ("stall", "doc", "stall", "stall", "doc", "stall", "stall")
        row = self.not_taken(path, f"r1:{td}=" + "+".join(f"H{n}/{w}" for n, w in enumerate((*words, "doc"), 1)),
                             answers=[(f"demo-judge-open-H{n}", 1) for n in range(1, 9)])
        for n, word in enumerate(words, 1):
            self.assertIn(f"H{n}: /{word} names the class of a line with a `regress:` field and no `class:`", row)
        self.assertNotIn("H8: ", row)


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
        needle = f"{fixed[:12]}: the last round of the first review is not one with H 0 recorded after it: {ROUND_WAY}"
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
        self.assertIn("is not one with H 0 recorded after it", self.row(out))
        self.assertIn("C5 · verdict · FAIL", out)
        self.first(VERDICT + "the H is closed\n", "2026-01-01T00:00:40Z")  # the last round counts, not the first one
        self.taken(path, f"r1:{fixed}=H1")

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

    def test_an_order_closed_before_is_not_told_to_abandon(self):
        path = self.worked()
        self.judge(answer())
        self.closes(path, "--judged", "C8")
        self.judge(answer(STALL, h=2), 2)
        for flags in (("--dry-run",), ()):
            with self.subTest(flags=flags):
                code, out = self.triage(path, "r2:TD-001=H1", *flags)
                self.assertEqual(6, code, out)
                self.assertIn("are not the 2 H of the ledger", self.row(out))
                self.assertNotIn("--abandon", out)
                self.assertIn("a next round of the second judgment", self.row(out))
                self.assertIn(f"records add {self.top} engine demo Superseded '<summary>'", self.row(out))
        self.assertIn("undone", json.loads(self.marker().read_text(encoding="utf-8")))
        abandon = self.run_check("close", str(path), "--abandon", "--reason", "x")
        self.assertIn("demo is closed already", abandon.stdout)  # the way the text no longer names
        registry = self.registry.read_bytes()  # the two ways it names are open: this row,
        proc = self.records_run("add", "demo", "Superseded", "another order took it")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.registry.write_bytes(registry)
        self.judge(answer().replace("holds", "holds now"), 3)  # and a next round (the bytes of round 1 are recorded)
        self.closes(path, "--judged", "C8")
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
                self.shut(path, value, "one line `judge-triage: on`")
        line = self.shut(path, value, words=False)  # the line alone opens nothing while the guard lacks the word
        self.assertIn("in this version that line does not open it yet: it opens once the Bash guard refuses", line)
        self.assertNotIn("in this version", self.shut(path, value))
        (self.home / ".claude" / "devenv.local.md").write_bytes(ON.encode() + b"\xff\n")
        elsewhere = self.tmp / "elsewhere"
        self.user(OFF, home=elsewhere)
        self.shut(path, value, "whether it is open cannot be read", home=elsewhere)
        (self.home / ".claude" / "devenv.local.md").unlink()
        self.shut(path, value, "one line `judge-triage: on`")
        self.user(ON, name="handoff-rules.local.md")
        self.project(LAYER + OUTSIDE + "\n" + ON)
        self.shut(path, value, "one line `judge-triage: on`", flags=())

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
                self.shut(path, value, "`## second-judgment`", "cross-critic")

    def test_a_verdict_the_outside_tool_did_not_give_is_not_sorted_whatever_the_lane_says_now(self):
        path = self.worked()
        self.project(LAYER + OUTSIDE.replace("cross-critic", "judge-med"))
        verdict = self.top / JUDGE
        verdict.write_text(answer(STALL), encoding="utf-8")  # a Claude judge lane's verdict, numbered as the tool's
        self.record(verdict)
        self.stamp("demo-judge", JUDGED)
        value = f"r1:{self.debt('demo r1 H1: waits. Basis: rare.')}=H1"
        self.project(LAYER + OUTSIDE)  # the lane line changed afterwards
        needles = ("not an answer of the outside review tool", "demo-judge-xv-ledger.jsonl")
        self.not_taken(path, value, *needles)
        log, digest = self.area / ".xv", hashlib.sha256(verdict.read_bytes()).hexdigest()
        log.mkdir()
        end = {"stage": "S1", "lane": XV.TOOL, "kind": "attempt-end", "attempt": "a1", "outcome": "completed",
               "answer_sha256": digest}
        for wrong in ({"answer_sha256": "0" * 64}, {"outcome": "transient"}, {"stage": "S2"}, {"kind": "attempt-start"},
                      {"lane": "claude"}):
            with self.subTest(wrong=wrong):
                XV.ledger_append(log, "demo-judge", {**end, **wrong})
                self.not_taken(path, value, *needles, flags=("--dry-run",))
        XV.ledger_append(log, "other-judge", end)  # another unit's answer
        self.not_taken(path, value, *needles, flags=("--dry-run",))
        ledger = XV.ledger_file(log, "demo-judge")
        held = ledger.read_bytes()
        ledger.write_bytes(held + b"not json\n")
        self.not_taken(path, value, *needles, flags=("--dry-run",))
        ledger.unlink()
        ledger.symlink_to(XV.ledger_file(log, "other-judge"))
        self.not_taken(path, value, *needles, flags=("--dry-run",))
        ledger.unlink()
        ledger.write_bytes(held)
        XV.ledger_append(log, "demo-judge", end)
        self.taken(path, value)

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
        for flags in ((), ("--dry-run",)):
            self.shut(path, value, "in this version the line `judge-triage: on` does not open it yet",
                      "it opens once the Bash guard refuses a command that writes that line",
                      "until then the second judgment needs a round with H 0", words=False, flags=flags)

    def test_s17_an_option_that_is_shut_leaves_a_closed_order_closed(self):
        path = self.worked()
        self.judge(answer())
        self.closes(path, "--judged", "C8")
        self.user(OFF)
        before = self.sealed_state()
        proc = self.close(path, "--judged", "C8", "--triage", "r1:TD-1=H1")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(before, self.sealed_state())
        self.shut(path, "r1:TD-1=H1", flags=())
        self.user(ON)
        self.shut(path, "r1:TD-1=H1", flags=(), words=False)
        self.project(LAYER)
        self.shut(path, "r1:TD-1=H1", flags=())
        self.assertIn("merge: PASS demo", self.merges(path))
        proc = self.records_run("add", "demo", "Completed", "closed")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def test_s17_the_setting_is_read_in_the_accounts_home_only(self):
        path, value = self.sorted_two()
        account = self.tmp / "account"
        self.user(OFF, home=account)
        self.shut(path, value, "one line `judge-triage: on`", account=account)  # HOME has it
        for text in (OFF, ON):
            with self.subTest(text=text):
                self.user(text, home=account)
                self.shut(path, value, "--home", "the account's home", account=account, home=account,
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


class ShippedGuardTests(TriageCase):
    """The option with the guard's words as they are: only the account's home is put in place."""

    def triage(self, path, value, *flags):
        dc, out, home = self.engine(), io.StringIO(), str(self.home)
        with mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}), \
                mock.patch("pwd.getpwuid", return_value=mock.Mock(pw_dir=home)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = dc.main(["close", str(path), "--judged", "C8", "--triage", value, *flags])
        return code, out.getvalue()

    def test_the_users_line_opens_it_and_the_order_closes(self):
        path, value = self.sorted_two()
        row, kept = self.taken(path, value)
        self.assertTrue(row.endswith(": H 2 (round 1) · backlog: TD-001 low (H1); TD-002 medium (H2 as stall)"), row)
        self.assertEqual({"TD-001": ["H1"], "TD-002": ["H2"]}, kept["debts"])
        self.assertIn("merge: PASS demo", self.merges(path))

    def test_without_the_users_line_it_stays_shut(self):
        path, value = self.sorted_two()
        self.user(OFF)
        for flags in ((), ("--dry-run",)):
            with self.subTest(flags=flags):
                line = self.shut(path, value, "it is off: the user opens it by hand with one line `judge-triage: on`",
                                 flags=flags)
                self.assertNotIn("in this version", line)
        self.assertFalse(self.marker().exists())

    def test_a_verdict_the_runners_ledger_does_not_hold_fails_with_that_reason(self):
        path = self.worked()
        self.project(LAYER + OUTSIDE.replace("cross-critic", "judge-med"))  # the lane that gave it, changed afterwards
        verdict = self.top / JUDGE
        verdict.write_text(answer(STALL), encoding="utf-8")
        self.record(verdict)
        self.stamp("demo-judge", JUDGED)
        self.project(LAYER + OUTSIDE)
        self.not_taken(path, f"r1:{self.debt('demo r1 H1: waits. Basis: rare.')}=H1",
                       "it is not an answer of the outside review tool", "holds no completed answer with its sha256")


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

    @classmethod
    def parent_engine(cls):
        """The dispatch script of PARENT, unpacked from this repository's history."""
        proc = subprocess.run(["git", "-C", str(ROOT), "archive", PARENT], capture_output=True)
        if proc.returncode:
            raise unittest.SkipTest(f"commit {PARENT} is not in this checkout")
        root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as tar:
            tar.extractall(root.name)
        return Path(root.name) / "scripts" / "dispatch_check.py"

    def mixed(self, *findings):
        """merged() of the shared sandbox (another order's engine merge moved the main branch after demo's seal), with
        demo's second judgment leaving `findings`. The order path."""
        def build():
            path, lane, _ = self.closed()
            self.merges(lane)
            self.work()
            self.review(judge=answer(*findings))
            return path
        return self.stage(f"mixed-{len(findings)}", build)

    def plain(self, *findings):
        def build():
            path = self.worked()
            self.judge(answer(*findings))
            return path
        return self.stage(f"plain-{len(findings)}", build)

    def seen(self, engine, path, steps):
        """What each step prints with `engine`: a call (its exit code, stdout and stderr whole) and the keys and the
        values, times left out, of demo's closed marker after it; a step that is no list changes the sandbox."""
        out = []
        for step in steps:
            if callable(step):
                step()
                continue
            proc = subprocess.run([sys.executable, str(engine), step[0], str(path), *step[1:], "--home",
                                   str(self.home)], capture_output=True, text=True, encoding="utf-8", timeout=120,
                                  cwd=str(self.top))
            marker = json.loads(self.marker().read_text(encoding="utf-8")) if self.marker().exists() else None
            held = marker and {k: "" if k in ("closed", "undone", "first_closed") else v for k, v in marker.items()}
            text = proc.stdout + proc.stderr
            if step[0] == "merge":  # the merge commit holds the time it was made at
                text = re.sub(r"\b[0-9a-f]{12,64}\b", "<id>", text)
            out.append((step, proc.returncode, text, held))
        return out

    def test_without_the_option_every_close_is_the_one_of_the_parent(self):
        """The same calls on the same sandbox with the engine of PARENT and with this one: output, exit code and closed
        marker are the same, with another order's engine merge in the close and for an order closed before.
        One call differs on purpose since closefix: the second close of "closed, then the return went" has a failure
        before its rows, so its two run rows are not run. There the two run row lines of PARENT are replaced by the new
        line, and the whole output is compared.
        Ceiling: PARENT is the engine before `--triage`. A later unit that changes a close without the option on
        purpose moves PARENT to its own parent."""
        parent, judged = self.parent_engine(), ("--judged", "C8")
        close, merges = ("close", *judged), ("merge",)
        gone = (lambda: (self.area / "demo-return.md").unlink())
        again = (lambda: self.judge(answer(STALL, REGRESS), 2))
        cases = [
            ("h0", ON, self.plain, (), [(*close, "--dry-run"), close, close, (*merges, "--dry-run"), merges]),
            ("h2", ON, self.plain, (STALL, REGRESS), [("close",), close, ("close", "--judged", "C6,C8"),
                                                      (*close, "--sorted", "feat/x", "--reason", "x"), merges,
                                                      ("close", "--abandon", "--reason", "x"), merges]),
            ("h2 off", OFF, self.plain, (STALL, REGRESS), [close]),
            ("merge", ON, self.mixed, (), [(*close, "--dry-run"), close, close, merges]),
            ("merge off", OFF, self.mixed, (), [close]),
            ("merge h2", ON, self.mixed, (STALL, REGRESS), [close]),
            ("closed, then the return went", ON, self.mixed, (), [close, gone, close, merges]),
            ("closed, then a round with H", OFF, self.plain, (), [close, again, close, close, merges]),
        ]
        inputs = 0
        for name, user, build, findings, steps in cases:
            with self.subTest(name=name):
                seen = []
                for engine in (parent, merge.SCRIPT):
                    path = build(*findings)
                    self.user(user)
                    seen.append(self.seen(engine, path, steps))
                if name == "closed, then the return went":
                    step, code, text, held = seen[0][1]
                    text, changed = re.subn(r"(?m)^(C\d+ · run) · PASS · .*$", r"\1 · FAIL · not run: another check "
                                            r"failed first; repair it and close again", text)
                    self.assertEqual(2, changed)
                    seen[0][1] = (step, code, text, held)
                self.assertEqual(seen[0], seen[1])
                inputs += len(seen[0])
                if name == "merge":
                    self.assertIn("CONFIRMED (auto: engine merge", seen[1][1][2])
                    self.assertEqual({"order", "closed", "judged", "sorted", "reason", "confirmed", "auto", "common",
                                      "branches", "list", "first_closed"}, set(seen[1][1][3]))
        self.assertEqual(26, inputs)

    def test_a_triage_beside_another_orders_engine_merge_is_kept_whole(self):
        path = self.mixed(STALL)
        self.user(ON)
        td = self.debt("demo r1 H1: waits. Basis: rare.")
        _, held = self.taken(path, f"r1:{td}=H1")
        self.assertEqual({td: ["H1"]}, held["debts"])
        self.assertTrue(json.loads(self.marker().read_text(encoding="utf-8"))["auto"])


class GridTests(unittest.TestCase):
    """What may go to the backlog unasked is one closed form of a line, so no cell of these grids that is not that form
    passes, whatever separates, quotes or repeats the words."""

    LIGHT = ("stall", "doc mismatch", "멈춤", "문서 어긋남")
    WEIGHTY = ("gate opens wrongly", "data loss", "secret", "게이트가 잘못 열림", "데이터 유실", "비밀", "stalls", "other")
    JOINS = (" · ", "·", ", ", ",", "; ", " / ", "/", " + ", "+", ". ", " (", " and ", " ", ": ", " | ", " - ", " · , ")
    ENDS = (" ", ", ", ". ", " · ", ",", " , ", "· ", " ·. ")
    HEADS = ("H1 · x.py:1 · ", "H1 · ", "H1 · x.py:1 · [H same cause] ", "[H new] H1 · x.py:1 · ")
    QUOTES = ("``", '""', "''", "“”", "‘’", "「」", "『』", "«»")

    @classmethod
    def setUpClass(cls):
        cls.weigh = staticmethod(load_script("dispatch_check").triage_weight)

    def unasked(self, lines):
        """(the lines a debt line takes without the user's answer, with no mark or with one; the number of cells)."""
        cells = [(line, mark) for line in lines for mark in (None, "stall", "doc")]
        return [cell for cell in cells if self.weigh(*cell) == (False, None)], len(cells)

    def test_no_line_with_a_weighty_class_goes_unasked(self):
        values = [w for w in self.WEIGHTY] + [
            v for a in self.LIGHT for b in self.WEIGHTY for j in self.JOINS for v in (f"{a}{j}{b}", f"{b}{j}{a}")]
        lines = [f"{head}class: {v}{end}{tail}" for v in values for head in self.HEADS[:2] for end in self.ENDS
                 for tail in ("origin: a.py:1", "no source")]
        fields = ("class:", "Class:", "class :", "class：", "**class**:", "`class`:", "class =")
        lines += [f"{head}class: {a} · origin: a.py:1 · {field} {b}" for head in self.HEADS for a in self.LIGHT
                  for field in fields for b in self.WEIGHTY]
        lines += [f"{head}{field} {b} · class: {a} · origin: a.py:1" for head in self.HEADS for a in self.LIGHT
                  for field in fields for b in self.WEIGHTY]
        passed, cells = self.unasked(lines)
        self.assertEqual([], passed[:5], f"{len(passed)} of {cells} cells")
        self.assertEqual(110592, cells)

    def test_no_class_in_a_quotation_or_inside_a_text_goes_unasked(self):
        lines = [f"{head}{word}{q[0]}{before}class: {a}{end}origin: a.py:1{after}{q[1]} is what it says"
                 for head in self.HEADS for word in ("regress: the line ", "quote: ", "the note ", "") for q in self.QUOTES
                 for before in ("", "old ", "old · ", "H2 · x.py:2 · ") for a in self.LIGHT for end in (" ", ", ", " · ")
                 for after in ("", " · more")]
        lines += [f"{head}{text}class: {a} origin: a.py:1" for head in self.HEADS for a in self.LIGHT
                  for text in ("it is ", "(", "sub-", "the ", "x.py:2: ")]
        passed, cells = self.unasked(lines)
        self.assertEqual([], passed[:5], f"{len(passed)} of {cells} cells")
        self.assertEqual(37104, cells)

    def test_no_class_beside_a_regress_or_a_quote_field_goes_unasked(self):
        fields = [spelled for w in ("regress", "quote")
                  for spelled in (f"{w}:", f"{w.title()}:", f"{w} :", f"{w}：", f"**{w}**:", f"`{w}`:", f"{w} =")]
        wraps = [*self.QUOTES, ("``", "``"), ("(", ")"), ("〈", "〉"), ("<", ">"), ("„", "‟"), ("", "")]
        lines = [f"{head}{field} it says {a}old · class: {c}{end}origin: a.py:1{b} now" for head in self.HEADS
                 for field in fields for a, b in wraps for c in self.LIGHT for end in self.ENDS]
        lines += [f"{head}class: {c}{end}origin: a.py:1 · {field} it was so" for head in self.HEADS for field in fields
                  for c in self.LIGHT for end in self.ENDS]
        passed, cells = self.unasked(lines)
        self.assertEqual([], passed[:5], f"{len(passed)} of {cells} cells")
        self.assertEqual(80640, cells)
        # the wide spellings only take a light class away: a mark still needs the plain field
        self.assertEqual([True, True, False], [self.weigh(f"H1 · x.py:1 · {field} it printed one", "stall")[0]
                                               for field in ("**regress**:", "Regress :", "regress:")])

    def test_every_line_with_one_light_class_goes_unasked(self):
        lines = [f"{head}class: {a}{end}origin: a.py:1 waits" for head in self.HEADS for a in self.LIGHT
                 for end in self.ENDS]
        lines += [f"H1 · `x.py:1` (\"y\") · class: {a} origin: `a.py:1` the file's end" for a in self.LIGHT]
        self.assertEqual([], [line for line in lines if self.weigh(line, None) != (False, None)])


if __name__ == "__main__":
    unittest.main()
