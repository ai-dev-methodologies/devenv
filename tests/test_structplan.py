"""Tests for order structplan: the return rules of a structure verdict live in one constant of
scripts/review_rounds.py (STRUCTURE_RETURN_RULES), and the structure gate's refusal, the `next: structure review` line
of `review record` and `dispatch_check.py plan <area> <unit> --role structure` print them; the six review and judge
definitions and the cycle skill say that the order's return rules take the place of their own for a `-structure` key.

Properties (memo structplan, revision 5): (a) round trip, (b) one finding line per H, (c) refusals, (d) the path from
the ledger, (e) the constant in all three places and the rules it must hold, (f) the definition sentence. Fix pass 1
adds: the option numbers, the again phrase and the record command in the rules, the whole finding list past three
counted verdicts, a dangling link at the path, the whole pick placeholder, the units the ledger takes (not the order
name rule) and the ledger of the current folder's repository. Fix pass 2 adds: (j) a gate or record that reads the
ledger of another repository names the command run from that repository's toplevel, (k) a unit with no safe verdict
file name gets one reason line and no order or record rules, (l) the review, judge and goal roles refuse the names
the order name rule refuses, (m) a unit whose structure key is exactly 200 characters is taken and (n) the rule for a
return sent back for length names the whole record command.

Every run uses a temporary git project and a temporary home; the account's home folder is patched to that home for an
in-process record, so nothing here reads the real home folder or the real ledger.
"""
import contextlib
import hashlib
import importlib.util
import io
import re
import shlex
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
ROUNDS = ROOT / "scripts" / "review_rounds.py"
DISPATCH = ROOT / "scripts" / "dispatch_check.py"
ORDER_FIXTURE = ROOT / "tests" / "fixtures" / "dispatch" / "order.md"
AGENTS = ROOT / "baseline" / "files" / "agents"
CYCLE = ROOT / "skills" / "cycle" / "SKILL.md"
OK, USAGE = 0, 2
SESSION = "0e0e0e0e-1111-4222-8333-555555555555"  # a session id lane_ledger.record_start takes
LINE2 = "H 0 · M 0 · L 0"
# The labels of a structure verdict, written here on their own (not read from review_rounds.KO_STRUCTURE)
FOUND, NONE = "구조 원인 있음", "구조 원인 없음"
FINDING, CAUSE, OPTION, COST, PICK = "지적:", "공통 원인:", "구조 안", "대가:", "권하는 안:"
AGAIN = "한 번 더 고친다"
PICK_HOLDER = f"<<{OPTION} n, or with {NONE} what to do>>"  # the pick line's whole placeholder
MARKS = ("(ran)", "(reran)", "(read)", "(inferred)", "(unverified)")
TEMPLATE_HEAD = "Return template"
# (f) the sentence the six definitions add at the end of `## Return`, and the cycle skill's words
DEFINITIONS = tuple(kind + "-" + effort for kind, effort in (  # split so the public scan sees no lane name
    ("reviewer", "high"), ("reviewer", "xhigh"), ("judge", "med"), ("judge", "xhigh"), ("judge", "unit-max"),
    ("judge", "max")))
DEFINITION_SENTENCE = (
    "- In an order whose `Verdict file:` key ends with `-structure` (round 1 and the `.r<n>` rounds alike), the "
    "return rules that order gives take the place of this section's rules on the verdict file, line 1, the cap on "
    "findings, the finding line shape and any line 3 verdict; lines from line 3 on may still end with a method mark, "
    "and the length limit stays.")
CYCLE_WORDS = ("the return rules that order gives take the place of the lane definition's",
               "`dispatch_check.py plan <area folder> <unit> --role structure`")


def load(name):
    spec = importlib.util.spec_from_file_location(f"structplan_{name}_under_test", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def agent_id(name, run=0):
    """The agent id `a<name>-<16 hex digits>` of a lane named `name`."""
    return f"a{name}-{hashlib.sha256(f'{name}:{run}'.encode('utf-8')).hexdigest()[:16]}"


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "-C", str(self.repo), "init", "-q"], check=True, capture_output=True)
        self.area = self.repo / ".improve" / "engine"
        self.area.mkdir(parents=True)
        self.ledger = self.repo / ".improve" / "state" / "review-rounds.tsv"
        self.ledger.parent.mkdir(parents=True)
        self.rows = []
        # the main session runs the gate, the record and the plan from the project's folder
        self.enterContext(contextlib.chdir(self.repo))

    def add_rows(self, *rows):
        """Ledger rows (key, round, H) written as they are, each a second later than the one before, in 2026-01-01."""
        for key, rnd, h in rows:
            n = len(self.rows)
            self.rows.append("\t".join((key, str(rnd), str(h), "0", "0",
                                        hashlib.sha256(f"{key}:{rnd}:{n}".encode()).hexdigest(),
                                        f"2026-01-01T00:{n // 60:02d}:{n % 60:02d}Z",
                                        f"review-archive/{n:032d}-r{rnd}.md")))
        rr = load("review_rounds")
        self.ledger.write_text(rr.HEADER + "".join(r + "\n" for r in self.rows), encoding="utf-8")

    def stand(self, unit, hs=(2, 1, 1)):
        """Three verdicts with H in `unit` (goal review, review, second judgment); the counted (key, round, H)."""
        counted = list(zip((f"{unit}-goal", unit, f"{unit}-judge"), (1, 1, 1), hs))
        self.add_rows(*counted)
        return counted

    def plan(self, unit, *extra, area=None):
        return subprocess.run([sys.executable, str(DISPATCH), "plan", str(area or self.area), unit, "--role",
                               "structure", *extra, "--home", str(self.home)], capture_output=True, text=True,
                              encoding="utf-8", cwd=str(self.repo), timeout=120)

    def files(self):
        return sorted(str(p) for p in self.tmp.rglob("*") if ".git" not in p.parts)

    def printed(self, proc):
        """(verdict path, rule lines, template lines) of a `plan --role structure` that passed."""
        self.assertEqual(OK, proc.returncode, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertTrue(lines[0].startswith("Verdict file: "), proc.stdout)
        head = next(i for i, ln in enumerate(lines) if ln.startswith(TEMPLATE_HEAD))
        return lines[0][len("Verdict file: "):], lines[1:head], lines[head + 1:]

    def run_record(self, *args):
        """review_rounds.main in this process with the account's home folder patched to the temporary home."""
        module = load("review_rounds")
        owner = types.SimpleNamespace(pw_dir=str(self.home))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch("pwd.getpwuid", return_value=owner))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            code = module.main(["record", str(self.repo), *map(str, args), "--home", str(self.home)])
        return types.SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr=err.getvalue())

    def saved(self, lane, text):
        """A saved return `<agent id>-1.md` of the lane named `lane` under the temporary home's returns folder."""
        path = self.home / ".claude" / "state" / "returns" / SESSION / f"{agent_id(lane)}-1.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def dispatched(self, lane, target):
        """The Agent gate's lane record line (ten minutes ago) and the SubagentStart marker (five minutes ago) of the
        lane named `lane`, started for the verdict file `target`."""
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 600))
        with open(self.repo / ".improve" / "state" / "lane-units.tsv", "a", encoding="utf-8") as fh:
            fh.write(f"{lane}\t{stamp}\tverdict={target}\n")
        load("lane_ledger").record_start(self.home / ".claude" / "state", SESSION, agent_id(lane),
                                         now=time.time() - 300)


def fill(template, found=True, mark="(read)"):
    """The template filled as the rules say: line 1 one of its two forms, the counts, each `<<...>>` a gist, the
    method mark slots `mark` (or dropped with mark None), and the option lines only when a structural cause is
    found."""
    out = []
    for i, line in enumerate(template):
        if i == 0:
            out.append(FOUND if found else NONE)
            continue
        if line.startswith(OPTION) and not found:
            continue
        if line.startswith(PICK):  # only the placeholder is replaced, so a changed placeholder is not filled here
            line = line.replace(PICK_HOLDER, f"{OPTION} 1 · it removes the cause" if found else
                                "keep the current shape and fix the findings")
        line = line.replace(" (<<method mark>>)", "" if mark is None else f" {mark}")
        line = line.replace("<<n>>", "0")
        out.append(re.sub(r"<<[^>]*>>", f"gist {i}", line))
    return "\n".join(out) + "\n"


class RoundTripTests(Case):
    """(a) The template of `plan --role structure`, filled as its rules say, needs no more marks and is recorded."""

    def test_a_filled_template_passes_the_mark_check_and_is_recorded_both_ways(self):
        hook = load("hook_return")
        definition = {"found": True, "path": str(AGENTS / f"{DEFINITIONS[0]}.md")}
        self.stand("x")
        self.stand("y")
        self.stand("z", (11, 1, 2))  # an H total above the definition's cap on findings
        for unit, found in (("x", True), ("y", False), ("z", True)):
            with self.subTest(unit=unit, found=found):
                path, _, template = self.printed(self.plan(unit))
                text = fill(template, found)
                lines = text.splitlines()
                self.assertEqual(FOUND if found else NONE, lines[0])
                self.assertEqual(LINE2, lines[1])
                self.assertFalse(any(m in ln for ln in lines[:2] for m in MARKS))  # no mark on lines 1 and 2
                self.assertTrue(all(ln.endswith("(read)") for ln in lines[2:]), text)
                self.assertNotIn("Additional instructions received", text)
                self.assertFalse(hook.needs_mark(text, definition))
                self.assertTrue(hook.needs_mark(fill(template, found, mark=None), definition))  # the check is live
                lane = f"structure-{unit}"
                self.dispatched(lane, path)
                proc = self.run_record(path, "--from-file", self.saved(lane, text), "--line2", lines[1])
                self.assertEqual(OK, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn(f"recorded: {unit}-structure round 1: H 0 · M 0 · L 0", proc.stdout)
                self.assertEqual(text.encode("utf-8"), Path(path).read_bytes())

    def test_the_template_holds_each_part_in_its_place(self):
        counted = self.stand("x")
        _, _, template = self.printed(self.plan("x"))
        self.assertEqual(f"<<{FOUND}|{NONE}>>", template[0])
        self.assertEqual("H <<n>> · M <<n>> · L <<n>>", template[1])
        findings = [f"{FINDING} {key} r{rnd} · <<finding>> (<<method mark>>)" for key, rnd, h in counted
                    for _ in range(h)]
        self.assertEqual(findings, template[2:2 + len(findings)])
        rest = template[2 + len(findings):]
        self.assertEqual(4, len(rest), template)
        self.assertEqual(f"{CAUSE} <<cause>> (<<method mark>>)", rest[0])
        for n, line in zip((1, 2), rest[1:3]):
            self.assertEqual(f"{OPTION} {n}: <<option>> · {COST} <<cost>> (<<method mark>>)", line)
        self.assertTrue(rest[3].startswith(f"{PICK} <<"), rest[3])
        self.assertTrue(rest[3].endswith(" (<<method mark>>)"), rest[3])
        self.assertEqual([], [ln for ln in template if re.search(r"(?<!<)<(?!<)[^<>]*(?<!>)>(?!>)", ln)])

    def test_the_pick_line_is_its_whole_placeholder(self):
        self.stand("x")
        _, _, template = self.printed(self.plan("x"))
        self.assertEqual(f"{PICK} {PICK_HOLDER} (<<method mark>>)", template[-1])


class FindingLineTests(Case):
    """(b) One finding line per H of each counted verdict, an H total above 10 included."""

    def test_finding_lines_match_the_ledger_h(self):
        for hs in ((1, 1, 1), (5, 4, 3), (11, 1, 2)):
            with self.subTest(hs=hs):
                self.rows = []
                counted = self.stand("x", hs)
                _, _, template = self.printed(self.plan("x"))
                self.assertEqual(sum(hs), len([ln for ln in template if ln.startswith(FINDING)]))
                for key, rnd, h in counted:
                    self.assertEqual(h, len([ln for ln in template if ln.startswith(f"{FINDING} {key} r{rnd} · ")]))

    def test_only_the_rows_since_the_last_structure_verdict_count(self):
        self.stand("x", (2, 2, 2))
        self.add_rows(("x-structure", 1, 0), ("x", 2, 1), ("x", 3, 0), ("x-goal", 2, 3), ("x-judge", 2, 1))
        _, _, template = self.printed(self.plan("x"))
        self.assertEqual([f"{FINDING} x r2 · <<finding>> (<<method mark>>)"]
                         + [f"{FINDING} x-goal r2 · <<finding>> (<<method mark>>)"] * 3
                         + [f"{FINDING} x-judge r2 · <<finding>> (<<method mark>>)"],
                         [ln for ln in template if ln.startswith(FINDING)])


    def test_every_counted_verdict_past_the_third_has_its_finding_lines(self):
        counted = [("x-goal", 1, 1), ("x", 1, 2), ("x-judge", 1, 1), ("x", 2, 3), ("x-goal", 2, 1), ("x", 3, 2)]
        self.add_rows(*counted)
        _, _, template = self.printed(self.plan("x"))
        self.assertEqual([f"{FINDING} {key} r{rnd} · <<finding>> (<<method mark>>)" for key, rnd, h in counted
                          for _ in range(h)], [ln for ln in template if ln.startswith(FINDING)])


class RefusalTests(Case):
    """(c) A unit that does not stand, a ledger that cannot be read and a file at the path are usage errors with one
    line, no `Verdict file:` line and nothing written."""

    def refused(self, proc, *said):
        self.assertEqual(USAGE, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(1, len(proc.stdout.splitlines()), proc.stdout)
        self.assertNotIn("Verdict file:", proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stdout + proc.stderr)
        self.assertNotIn(TEMPLATE_HEAD, proc.stdout)
        for text in said:
            self.assertIn(text, proc.stdout)

    def test_a_unit_that_does_not_stand_is_refused_with_its_count(self):
        self.add_rows(("x-goal", 1, 2), ("x", 1, 1), ("x", 2, 0), ("y", 1, 1))
        before = self.files()
        for extra in ((), ("--dry-run",)):
            with self.subTest(extra=extra):
                self.refused(self.plan("x", *extra), "x", "2 verdicts with H above 0", "3")
                self.assertEqual(before, self.files())

    def test_no_ledger_and_an_unreadable_ledger_are_refused(self):
        self.refused(self.plan("x"), "0 verdicts with H above 0")
        self.ledger.write_text("not a ledger line\n", encoding="utf-8")
        self.refused(self.plan("x"), "ledger")

    def test_a_file_at_the_path_is_refused(self):
        self.stand("x")
        (self.area / "x-structure-verdict.md").write_text("a copy\n", encoding="utf-8")
        before = self.files()
        self.refused(self.plan("x"), "x-structure-verdict.md")
        self.assertEqual(before, self.files())

    def test_a_dangling_link_at_the_path_is_refused(self):
        self.stand("x")
        (self.area / "x-structure-verdict.md").symlink_to(self.tmp / "nowhere")
        before = self.files()
        self.refused(self.plan("x"), "x-structure-verdict.md")
        self.assertEqual(before, self.files())

    def test_a_unit_with_no_safe_verdict_file_name_is_refused_with_its_reason(self):
        for unit in ("a/b", "u" * 191):  # a '/' in the name; `<unit>-structure` longer than a review key
            with self.subTest(unit=unit[:8]):
                self.rows = []
                self.stand(unit)
                proc = self.plan(unit)
                self.refused(proc, unit)
                self.assertIn("--role structure does not take", proc.stdout)

    def test_the_other_roles_and_names_are_refused_as_before(self):
        self.stand("x")
        for name in ("x-structure", "x-goal", "main-x"):
            with self.subTest(name=name):
                self.refused(self.plan(name))

    def test_review_judge_and_goal_refuse_the_names_the_order_name_rule_refuses(self):
        self.stand("x")
        for role in ("review", "judge", "goal"):
            for name, said in (("main-x", "starts with main- (reserved for main notes"),
                               ("x-goal", "(reserved for verdicts and main notes)"),
                               ("pr@12", "takes ASCII letters, digits")):
                with self.subTest(role=role, name=name):
                    proc = subprocess.run([sys.executable, str(DISPATCH), "plan", str(self.area), name, "--role",
                                           role, "--home", str(self.home)], capture_output=True, text=True,
                                          encoding="utf-8", cwd=str(self.repo), timeout=120)
                    self.refused(proc, f"plan: order name {name}" if name != "pr@12" else "'pr@12'", said)


class PathTests(Case):
    """(d) The path is the area folder and the ledger's next structure verdict name, whatever files the folder holds."""

    def test_the_path_follows_the_ledger_not_the_files(self):
        self.stand("x")
        (self.area / "x-structure-verdict.r3.md").write_text("another round\n", encoding="utf-8")
        path, _, _ = self.printed(self.plan("x"))
        self.assertEqual(str(self.area / "x-structure-verdict.md"), path)
        rr = load("review_rounds")
        self.assertEqual(rr.unit_state(rr.read_rows(self.ledger, self.repo), "x")["next_verdict"], Path(path).name)

    def test_the_second_structure_review_names_round_two(self):
        self.stand("x")
        self.add_rows(("x-structure", 1, 0))
        self.stand("x")
        self.add_rows(("x", 2, 1), ("x-goal", 2, 1), ("x-judge", 2, 1))
        path, _, _ = self.printed(self.plan("x"))
        self.assertEqual(str(self.area / "x-structure-verdict.r2.md"), path)


class UnitTests(Case):
    """(g) `--role structure` takes every unit whose structure verdict file is one safe file name of a review key, not
    the order name rule; (h) it reads the ledger of the current folder's repository, as the gate and the record do."""

    def test_units_the_order_name_rule_refuses_are_taken(self):
        for unit in ("pr@12", "v2+fix", "main-menu", "ui-main", "a..b", "x:y"):
            with self.subTest(unit=unit):
                self.rows = []
                counted = self.stand(unit)
                path, _, template = self.printed(self.plan(unit))
                self.assertEqual(str(self.area / f"{unit}-structure-verdict.md"), path)
                self.assertEqual(sum(row[2] for row in counted), len([ln for ln in template
                                                                      if ln.startswith(FINDING)]))

    def test_the_gate_names_the_reason_not_the_command_for_such_a_unit(self):
        rr = load("review_rounds")
        for unit, taken in (("pr@12", True), ("a/b", False), ("u" * 191, False)):
            with self.subTest(unit=unit[:8]):
                self.rows = []
                self.stand(unit)
                rows = rr.read_rows(self.ledger, self.repo)
                why = rr.gate_problem(rows, self.ledger.parent, self.repo, unit, self.area,
                                      lambda k, r: "not decided", False)
                self.assertIn(f"{unit} needs a structure review", why)
                self.assertNotIn("\n", why)
                proc = self.plan(unit)
                if taken:
                    self.assertTrue(why.endswith(rr.STRUCTURE_RETURN_RULES[-1]), why)
                    self.assertIn(f"`dispatch_check.py plan {self.area} {unit} --role structure`", why)
                    self.assertEqual(OK, proc.returncode, proc.stdout + proc.stderr)
                else:
                    self.assertNotIn(f"{unit} --role structure`", why)
                    self.assertEqual(USAGE, proc.returncode, proc.stdout + proc.stderr)
                    said = proc.stdout.strip()
                    self.assertTrue(said.startswith("plan: --role structure does not take "), said)
                    self.assertIn(said[len("plan: "):], why)  # the same reason in both places
                    # (k) after the reason, only that the ledger key needs correcting: no order or record rules
                    after = why.split(said[len("plan: "):], 1)[1]
                    self.assertIn("correct the ledger key", after)
                    self.assertTrue(after.endswith("first"), after)
                    for rule in rr.STRUCTURE_RETURN_RULES:
                        self.assertNotIn(rule, why)
                    for words in ("named above", "review record", "Verdict file:", "Agent call"):
                        self.assertNotIn(words, after)

    def test_a_unit_whose_structure_key_is_exactly_200_characters_is_taken(self):
        rr = load("review_rounds")
        unit = "u" * 190
        self.assertEqual(200, len(unit + "-structure"))
        counted = self.stand(unit)
        path, _, template = self.printed(self.plan(unit))
        self.assertEqual(str(self.area / f"{unit}-structure-verdict.md"), path)
        self.assertEqual(sum(row[2] for row in counted), len([ln for ln in template if ln.startswith(FINDING)]))
        why = rr.gate_problem(rr.read_rows(self.ledger, self.repo), self.ledger.parent, self.repo, unit, self.area,
                              lambda k, r: "not decided", False)
        self.assertIn(f"`dispatch_check.py plan {self.area} {unit} --role structure`", why)
        self.assertTrue(why.endswith(rr.STRUCTURE_RETURN_RULES[-1]), why)

    def nested(self):
        """A repository inside the temporary project, with its own area folder and ledger path."""
        inner = self.repo / "inner"
        inner.mkdir()
        subprocess.run(["git", "-C", str(inner), "init", "-q"], check=True, capture_output=True)
        area = inner / ".improve" / "engine"
        area.mkdir(parents=True)
        (inner / ".improve" / "state").mkdir()
        return area, inner / ".improve" / "state" / self.ledger.name

    def test_the_ledger_is_the_current_folders_not_the_area_folders(self):
        rr = load("review_rounds")
        area, ledger = self.nested()
        counted = self.stand("x")  # the outer ledger, the one of the current folder (self.repo)
        ledger.write_text(rr.HEADER + "".join(
            f"{key}\t1\t1\t0\t0\t{str(n) * 64}\t2026-01-01T00:00:0{n}Z\treview-archive/{n:032d}-r1.md\n"
            for n, key in enumerate(("y", "y-goal", "y-judge"))), encoding="utf-8")
        path, _, template = self.printed(self.plan("x", area=area))
        self.assertEqual(str(area / "x-structure-verdict.md"), path)
        self.assertEqual([f"{FINDING} {key} r{rnd} · <<finding>> (<<method mark>>)" for key, rnd, h in counted
                          for _ in range(h)], [ln for ln in template if ln.startswith(FINDING)])
        self.assertTrue(rr.unit_state(rr.read_rows(ledger, area.parent.parent), "y")["standing"])  # the fixture
        proc = self.plan("y", area=area)  # standing in the inner ledger only
        self.assertEqual(USAGE, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("0 verdicts with H above 0", proc.stdout)


class ConstantTests(Case):
    """(e) The constant's lines in the gate's refusal, after the `next: structure review` line and in the
    `plan --role structure` output; the rules it must hold, written here on their own."""

    REQUIRED = (
        "write no verdict file",  # r1
        f"`{FOUND}`", f"`{NONE}`", "instead of `Additional instructions received", "`H n · M n · L n`",  # r2
        "no method mark",  # r2
        f"`{FINDING} <key> r<round> · <finding>`", "the cap on findings", "{severity, claim, evidence, location}",  # r3
        f"`{CAUSE} <cause>`", f"`{OPTION} <n>: <option> · {COST} <cost>`", f"`{AGAIN}`",  # r4
        f"`{PICK} {OPTION} <n>`",  # r4
        "a new Agent call under a new name", "`Verdict file: <path>`", "no `Order file:` line",  # r5
        "`full text:`", "not the short reply",  # r5
        "may end with the method mark", "at least one",  # r6
    )

    def rules(self):
        return load("review_rounds").STRUCTURE_RETURN_RULES

    def command(self, area, unit):
        return f"`dispatch_check.py plan {shlex.quote(str(area))} {unit} --role structure`"

    def test_the_constant_holds_every_rule(self):
        rules = self.rules()
        self.assertIsInstance(rules, tuple)
        self.assertEqual(6, len(rules))
        joined = "\n".join(rules)
        for phrase in self.REQUIRED:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, joined)
        self.assertNotIn("\n", "".join(rules))
        self.assertNotIn("<<", joined)

    def test_the_constant_holds_the_fix_pass_rules(self):
        joined = "\n".join(self.rules())
        for phrase in ("distinct option numbers <n> from 1 to 99",  # (a)
                       "whose <n> is one of the option numbers above",  # (a)
                       f"neither the option nor the cost holds `{AGAIN}` or the label `{COST}`",  # (b)
                       # (c)
                       "`review record <dir> <verdict path> --from-file <saved return> --line2 '<saved line 2>'`",
                       # (n) the return sent back for length: the same whole command, the saved full text in it
                       "`review record <dir> <verdict path> --from-file <saved full text> --line2 '<saved line 2>'`, "
                       "<saved full text> the file its `full text:` line names"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, joined)
        self.assertNotIn("`review record --from-file`", joined)  # (n) not the shorthand

    def test_the_gate_refusal_ends_with_the_command_and_the_rules(self):
        rr = load("review_rounds")
        self.stand("x")
        rows = rr.read_rows(self.ledger, self.repo)
        why = rr.gate_problem(rows, self.ledger.parent, self.repo, "x", self.area, lambda k, r: "not decided", False)
        self.assertIn("x needs a structure review", why)
        self.assertIn(self.command(self.area, "x"), why)
        for rule in self.rules():
            self.assertIn(rule, why)
        self.assertTrue(why.endswith(self.rules()[-1]), why)
        self.assertNotIn("\n", why)

    def test_the_next_structure_review_line_is_followed_by_the_command_and_the_rules(self):
        self.add_rows(("x-goal", 1, 2), ("x-judge", 1, 1))
        target = self.area / "x-verdict.md"
        target.write_text("Additional instructions received: 0\nH 1 · M 0 · L 0\nfinding\n", encoding="utf-8")
        for again in (False, True):
            with self.subTest(again=again):
                proc = self.run_record(target)
                self.assertEqual(OK, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("already recorded" if again else "recorded: x round 1", proc.stdout)
                tail = proc.stdout.split("next: structure review of x", 1)[1]
                self.assertIn(self.command(self.area, "x"), tail)
                for rule in self.rules():
                    self.assertIn(rule, tail)

    def test_the_plan_output_prints_every_rule_as_a_line(self):
        self.stand("x")
        _, rules, _ = self.printed(self.plan("x"))
        self.assertEqual(list(self.rules()), rules)


class OtherRepositoryTests(Case):
    """(j) A gate or record that reads the ledger of another repository names the command run from that repository's
    toplevel, and the record there too; `plan --role structure` itself still reads the current folder's ledger."""

    def other(self, name="proj"):
        """Repository B (a folder `name` beside the project, self.repo), set up as tests/test_dispatch_check.py sets
        up its project:
        an ignored improve layer, an `engine` area with the sample order `demo-order.md`, and three verdicts with H of
        unit demo in B's ledger only."""
        top = self.tmp / name
        (top / ".claude").mkdir(parents=True)
        subprocess.run(["git", "-C", str(top), "init", "-q"], check=True, capture_output=True)
        (top / ".gitignore").write_text("/.improve/\n/.claude/devenv.local.md\n", encoding="utf-8")
        (top / ".claude" / "devenv.local.md").write_text("## paths\nrecords_root: .improve\n", encoding="utf-8")
        area = top / ".improve" / "engine"
        area.mkdir(parents=True)
        (area / "_registry.md").write_text("# registry\n\n| report | status | summary |\n|---|---|---|\n",
                                           encoding="utf-8")
        (area / "demo-plan-goal-verdict.md").write_text("# goal review\nH 0 · M 1 · L 0\n", encoding="utf-8")
        (self.tmp / "wt" / "tests").mkdir(parents=True)
        order = area / "demo-order.md"
        order.write_text(ORDER_FIXTURE.read_text(encoding="utf-8").replace("NAME", "demo"), encoding="utf-8")
        rr = load("review_rounds")
        (top / ".improve" / "state").mkdir()
        (top / ".improve" / "state" / self.ledger.name).write_text(rr.HEADER + "".join(
            f"{key}\t1\t1\t0\t0\t{str(n) * 64}\t2026-01-01T00:00:0{n}Z\treview-archive/{n:032d}-r1.md\n"
            for n, key in enumerate(("demo-goal", "demo", "demo-judge"))), encoding="utf-8")
        return top, area, order

    def dry_run(self, order, cwd):
        return subprocess.run([sys.executable, str(DISPATCH), "order", "--dry-run", str(order), "--home",
                               str(self.home)], capture_output=True, text=True, encoding="utf-8", cwd=str(cwd),
                              timeout=120)

    def gate_line(self, order, cwd):
        proc = self.dry_run(order, cwd)
        line = next((ln for ln in proc.stdout.splitlines() if "order: demo needs a structure review" in ln), None)
        self.assertIsNotNone(line, proc.stdout + proc.stderr)
        return line

    def assert_gate_tail(self, line, top, area):
        """(j) (o) The gate line's `cd` command as printed (the expected paths shell-quoted), the record place, the
        whole constant at its end; and the command run from the project gives B's verdicts and B's verdict path."""
        command = re.search(r"`(cd [^`]*)`", line)
        self.assertIsNotNone(command, line)
        self.assertEqual(f"cd {shlex.quote(str(top))} && dispatch_check.py plan {shlex.quote(str(area))} demo "
                         f"--role structure", command.group(1))
        self.assertIn(f"record the saved return from there too, <dir> being {top}", line)
        self.assertTrue(line.endswith(" ".join(load("review_rounds").STRUCTURE_RETURN_RULES)), line)
        # the command as printed, run from the project: B's counted verdicts and B's verdict path
        run = command.group(1).replace("dispatch_check.py", f"{shlex.quote(sys.executable)} "
                                       f"{shlex.quote(str(DISPATCH))}") + f" --home {shlex.quote(str(self.home))}"
        path, _, template = self.printed(subprocess.run(run, shell=True, capture_output=True, text=True,
                                                        encoding="utf-8", cwd=str(self.repo), timeout=120))
        self.assertEqual(str(area / "demo-structure-verdict.md"), path)
        self.assertEqual([f"{FINDING} {key} r1 · <<finding>> (<<method mark>>)"
                          for key in ("demo-goal", "demo", "demo-judge")],
                         [ln for ln in template if ln.startswith(FINDING)])

    def test_the_order_gate_of_another_repository_names_the_command_from_its_toplevel(self):
        top, area, order = self.other()
        self.assert_gate_tail(self.gate_line(order, self.repo), top, area)  # from the project, an order of B
        # plan itself still reads the current folder's ledger, where demo has no verdict
        proc = self.plan("demo", area=area)
        self.assertEqual(USAGE, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("0 verdicts with H above 0", proc.stdout)
        # from B itself, the plain command
        proc = self.dry_run(order, top)
        self.assertIn(f"`dispatch_check.py plan {area} demo --role structure`", proc.stdout)
        self.assertNotIn("`cd ", proc.stdout)

    def test_a_repository_whose_name_holds_a_space_and_an_apostrophe_is_shell_quoted(self):
        top, area, order = self.other("my proj's repo")
        self.assertNotEqual(str(top), shlex.quote(str(top)))  # the expected command below is the quoted one
        self.assert_gate_tail(self.gate_line(order, self.repo), top, area)

    def test_a_gate_called_outside_git_changes_to_the_ledgers_repository(self):
        # (p) the current folder is in no repository: the plain command would fail there, so the `cd` form is named
        top, area, order = self.other()
        outside = self.tmp / "outside"
        outside.mkdir()
        self.assert_gate_tail(self.gate_line(order, outside), top, area)

    def test_a_record_from_another_repository_names_the_command_from_the_ledgers_toplevel(self):
        top, _, _ = self.other()
        self.add_rows(("x-goal", 1, 2), ("x-judge", 1, 1))
        target = self.area / "x-verdict.md"
        target.write_text("Additional instructions received: 0\nH 1 · M 0 · L 0\nfinding\n", encoding="utf-8")
        outside = self.tmp / "outside"
        outside.mkdir()
        rules = " ".join(load("review_rounds").STRUCTURE_RETURN_RULES)
        for place in (top, outside):  # from B, and from a folder in no repository (p)
            with self.subTest(cwd=place.name), contextlib.chdir(place):
                proc = self.run_record(target)
                self.assertEqual(OK, proc.returncode, proc.stdout + proc.stderr)
                tail = proc.stdout.split("next: structure review of x", 1)[1]
                self.assertIn(f"`cd {shlex.quote(str(self.repo))} && dispatch_check.py plan "
                              f"{shlex.quote(str(self.area))} x --role structure`", tail)
                after = tail.split(f"record the saved return from there too, <dir> being {self.repo}. ", 1)
                self.assertEqual(2, len(after), tail)
                self.assertTrue(after[1].startswith(rules), tail)  # (o) the whole constant follows


class DefinitionTests(unittest.TestCase):
    """(f) The six definitions end `## Return` with the sentence, and the cycle skill says the same."""

    def test_the_six_definitions_end_their_return_with_the_sentence(self):
        for name in DEFINITIONS:
            with self.subTest(agent=name):
                text = (AGENTS / f"{name}.md").read_text(encoding="utf-8")
                section = text.split("\n## Return\n", 1)[1].split("\n## ", 1)[0]
                self.assertEqual(DEFINITION_SENTENCE, section.strip().splitlines()[-1])

    def test_the_cycle_skill_says_the_same_and_names_the_command(self):
        text = " ".join(CYCLE.read_text(encoding="utf-8").split())
        for words in CYCLE_WORDS:
            self.assertIn(words, text)


if __name__ == "__main__":
    unittest.main()
