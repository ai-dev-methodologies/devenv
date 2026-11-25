"""Tests for the structure gate in scripts/review_rounds.py (order rcgate-u1): the ledger counts the verdicts with H
of one unit (a key without its `-goal`, `-judge` or `-structure` ending), turns the next step to a structure review at
the third, and records a structure verdict only from a lane's saved return that holds its five parts.

Every run uses a temporary git project and a temporary home (`--home`, with the account's home folder patched to
match); nothing here reads the real home folder or the real ledger: the real ledger rows of two units are kept in this
file.
"""
import contextlib
import importlib.util
import io
import os
import subprocess
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "review_rounds.py"
STATE = Path(".improve") / "state"
OK, USAGE = 0, 2
SESSION = "s1"
LINE2 = "H 0 · M 0 · L 0"
FOUND, NONE = "구조 원인 있음", "구조 원인 없음"
NOT_IN_A_STRUCTURE_STEP = ("fix pass, then", "confirmation round", "exempt-record", "user's yes")

# The twenty rows of units wrgap-u2b and wrgap-f2 in the real ledger (from 2026-11-24T05:26:54Z to
# 2026-11-25T08:21:27Z), in their recorded order: key, round, H, M, L, sha256, UTC time, kept copy.
REAL_ROWS = (
    ("wrgap-u2b-goal", "1", "1", "4", "5", "5ad81a24c92b99f0af07e21914c8226163899e6db11c102bf870dab31485ca25",
     "2026-11-24T05:26:54Z", "review-archive/5760d2cc628a22db798c2e0992c75424-r1.md"),
    ("wrgap-u2b-goal", "2", "0", "1", "2", "545eabe39954ed68bba8b16297222409441908d69b3ad650a1ecad0fd302e45a",
     "2026-11-24T05:31:53Z", "review-archive/5760d2cc628a22db798c2e0992c75424-r2.md"),
    ("wrgap-u2b", "1", "0", "3", "3", "3906e04bafe62e5c80a217327d4b51a105feb3db76529ad6df33a676917f637a",
     "2026-11-24T06:45:17Z", "review-archive/1511e72b4baab9245b20370af8f34c0a-r1.md"),
    ("wrgap-u2b-judge", "1", "0", "1", "0", "7e346f58b0dbc5c89e47df17c6b76cffb32942899efa1a0fc001de95b96696ef",
     "2026-11-24T06:55:57Z", "review-archive/934087eee14cc77411f9bfe29c95fabd-r1.md"),
    ("wrgap-u2b-judge", "2", "1", "1", "0", "402cff520bdd6988e666655e6ad5e11019655ca7d4f7d60bd11e659ed4514a13",
     "2026-11-24T07:36:11Z", "review-archive/934087eee14cc77411f9bfe29c95fabd-r2.md"),
    ("wrgap-u2b", "2", "1", "1", "2", "997062afd6c2cb9942f9ef9a63da0a6bdef3fa8e2541e067b39861793afdb776",
     "2026-11-24T07:38:41Z", "review-archive/1511e72b4baab9245b20370af8f34c0a-r2.md"),
    ("wrgap-u2b-judge", "3", "2", "0", "0", "abe0bbfa36663e2b3135ecf829bece5b98542ef814d5262f07774e8039ad1c5b",
     "2026-11-24T11:19:10Z", "review-archive/934087eee14cc77411f9bfe29c95fabd-r3.md"),
    ("wrgap-u2b", "3", "2", "1", "1", "74363b48860cce97460666e918e012dadb2dc0e2474f6dfe9d72dd21ce9cb8f0",
     "2026-11-24T11:40:29Z", "review-archive/1511e72b4baab9245b20370af8f34c0a-r3.md"),
    ("wrgap-u2b-judge", "4", "1", "0", "0", "59fbcb10c36b348f4f3bd18191bcfe8d5546a785a461a4e3dd98206d9f14e6b2",
     "2026-11-24T12:28:35Z", "review-archive/934087eee14cc77411f9bfe29c95fabd-r4.md"),
    ("wrgap-u2b", "4", "0", "0", "1", "cb6afe30d6090c2e5dc120646b006a2193b1d446d87063ad50fc1f3f5a5a2a02",
     "2026-11-24T12:45:03Z", "review-archive/1511e72b4baab9245b20370af8f34c0a-r4.md"),
    ("wrgap-u2b-judge", "5", "1", "0", "0", "38974730f4a127699f6f35d9cb873478a838c3e6c16e279489e791b17edd781c",
     "2026-11-24T17:39:28Z", "review-archive/934087eee14cc77411f9bfe29c95fabd-r5.md"),
    ("wrgap-u2b", "5", "2", "1", "0", "9e1eaa788c432abbada8ff290ce39ddc153e8dc1d13986d03d1676bac7035656",
     "2026-11-24T18:00:34Z", "review-archive/1511e72b4baab9245b20370af8f34c0a-r5.md"),
    ("wrgap-u2b-judge", "6", "0", "1", "0", "d6efdf5479bc89190b80f8170f4369c1cf0d6cebbdb38b5957d01feb320172a4",
     "2026-11-25T00:21:16Z", "review-archive/934087eee14cc77411f9bfe29c95fabd-r6.md"),
    ("wrgap-u2b", "6", "1", "0", "0", "2750b9256250e764076b3f9cffe4ae851942b7d31f475f5d7320e3a40519c505",
     "2026-11-25T00:29:13Z", "review-archive/1511e72b4baab9245b20370af8f34c0a-r6.md"),
    ("wrgap-u2b", "7", "0", "0", "0", "088abea7a3697eab6da746530ed3fe7146e586db99419f38c5d20bc50557f675",
     "2026-11-25T01:32:32Z", "review-archive/1511e72b4baab9245b20370af8f34c0a-r7.md"),
    ("wrgap-f2-goal", "1", "2", "3", "3", "e9eed02b9c076c347537a7a1654ad8492c5bd2727cc5ed5c27ab667a249f3597",
     "2026-11-25T05:21:52Z", "review-archive/56bc30de289b6ec30cb17164dc768382-r1.md"),
    ("wrgap-f2-goal", "2", "1", "0", "1", "0fab2d6b2c1749f0998e9acfc44a0c208470bcb0628ea4ee4ac815e37af204eb",
     "2026-11-25T05:57:22Z", "review-archive/56bc30de289b6ec30cb17164dc768382-r2.md"),
    ("wrgap-f2-goal", "3", "0", "0", "1", "5cc9a7289f7bc52c0dc7e63b99670790047440f2f79ff6b83fbc21c1c9375021",
     "2026-11-25T07:07:07Z", "review-archive/56bc30de289b6ec30cb17164dc768382-r3.md"),
    ("wrgap-f2-judge", "1", "1", "0", "0", "5e6311217231201e00aa4a1edffff4266880ce73634f3f45676defae25943fee",
     "2026-11-25T07:35:57Z", "review-archive/38ef985e54adaf102b26f48f83056c0a-r1.md"),
    ("wrgap-f2", "1", "2", "2", "1", "b375fc54fd15deb5aaed1f6a61937648fe72f8bdf1cb0f80336026fbb2ef8586",
     "2026-11-25T08:21:27Z", "review-archive/cc7d17a30489705cf78dd342a0b201c6-r1.md"),
)


def load():
    spec = importlib.util.spec_from_file_location("review_rounds_rcgate_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verdict(h=0, m=0, l=0, body="finding one"):
    return f"Received follow-up instructions: 0\nH {h} · M {m} · L {l}\n{body}\n"


def structure_lines(counted, found=True):
    """The lines of a structure verdict in its five-part form: the first line, the H line, one finding line per H of
    each counted verdict, the common cause, two options (when a structural cause is found) and the pick."""
    lines = [FOUND if found else NONE, LINE2]
    for key, rnd, h in counted:
        lines += [f"지적: {key} r{rnd} · finding {i + 1} of {key} round {rnd}" for i in range(h)]
    lines.append("공통 원인: the same check is spread over three places")
    if found:
        lines += ["구조 안 1: one shared check that every place calls · 대가: one more function",
                  "구조 안 2: a table of the places read by one loop · 대가: the table must be kept"]
        lines.append("권하는 안: 구조 안 1 · it removes the cause")
    else:
        lines.append("권하는 안: keep the current shape and fix the findings")
    return lines


def text_of(lines):
    return "\n".join(lines) + "\n"


class GateCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.repos = 0
        self.bodies = 0
        self.new_repo()

    def new_repo(self):
        """A fresh temporary git project: its own ledger and running rounds file."""
        self.repos += 1
        self.repo = self.tmp / f"repo{self.repos}"
        self.repo.mkdir()
        subprocess.run(["git", "-C", str(self.repo), "init", "-q"], check=True, capture_output=True)
        self.work = self.repo / "work"
        self.work.mkdir()
        self.ledger = self.repo / STATE / "review-rounds.tsv"

    def run_tool(self, *args, home=True, account=None, env_home=None, between=None):
        """review_rounds.main in this process; the account's home folder (pwd) is the temporary home unless
        `account` names another folder, and HOME is `env_home` when given. `between` runs right before the ledger
        lock is taken, as another record that lands after the checks."""
        module = load()
        argv = ["record", str(self.repo), *map(str, args)] + (["--home", str(self.home)] if home else [])
        owner = types.SimpleNamespace(pw_dir=str(self.home if account is None else account))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch("pwd.getpwuid", return_value=owner))
            if env_home is not None:
                stack.enter_context(mock.patch.dict(os.environ, {"HOME": str(env_home)}))
            if between is not None:
                held = module.locked_ledger

                def late(*a, **kw):
                    between()
                    return held(*a, **kw)

                stack.enter_context(mock.patch.object(module, "locked_ledger", late))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            code = module.main(argv)
        return types.SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr=err.getvalue())

    def rows_of(self, key=None):
        if not self.ledger.exists():
            return []
        rows = [ln.split("\t") for ln in self.ledger.read_text(encoding="utf-8").split("\n")
                if ln and not ln.startswith("#")]
        return [r for r in rows if key is None or r[0] == key]

    def ledger_rows(self):
        module = load()
        return module.parse_rows(self.ledger.read_text(encoding="utf-8"), self.ledger)

    def reserve(self, key, path):
        """The Agent gate's reservation of round 1 of `key`, so a second judgment's first round is recorded."""
        running = self.repo / STATE / "review-running.tsv"
        running.parent.mkdir(parents=True, exist_ok=True)
        head = "" if running.exists() else load().RUNNING_HEADER
        with open(running, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(f"{head}{key}\t1\t{path}\t-\t-\t{int(time.time())}\n")

    def verdict_of(self, key, h, m=0, l=0):
        """Writes a verdict with H `h` to `work/<key>-verdict.md` (new bytes each time) and records it under `key`;
        round 1 of a `-judge` key is reserved first."""
        self.bodies += 1
        path = self.work / f"{key}-verdict.md"
        path.write_bytes(verdict(h, m, l, body=f"finding {self.bodies}").encode("utf-8"))
        if key.endswith("-judge") and not self.rows_of(key):
            self.reserve(key, path)
        return self.run_tool(path, "--key", key)

    def stand(self, unit):
        """Three verdicts with H in `unit` (goal review H 2, review H 1, second judgment H 1); the counted rows."""
        for key, h in ((f"{unit}-goal", 2), (unit, 1), (f"{unit}-judge", 1)):
            proc = self.verdict_of(key, h)
            self.assertEqual(OK, proc.returncode, proc.stderr)
        return [(f"{unit}-goal", 1, 2), (unit, 1, 1), (f"{unit}-judge", 1, 1)]

    def saved(self, agent, n, text, base=None):
        """A saved return `<agent>-<n>.md` under `<base>/.claude/state/returns/s1/` (base: the temporary home)."""
        path = (self.home if base is None else base) / ".claude" / "state" / "returns" / SESSION / f"{agent}-{n}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def record_structure(self, saved, unit="x", name=None, **kw):
        target = self.work / (name or f"{unit}-structure-verdict.md")
        return self.run_tool(target, "--from-file", saved, "--line2", LINE2, **kw)


class StructureGateTests(GateCase):
    def test_the_third_verdict_with_h_in_one_unit_turns_the_next_step_to_structure_review(self):
        # (a) a verdict with H 0 and the verdicts of another unit are not counted
        for key, h in (("x-goal", 1), ("x-goal", 0), ("y", 1), ("y", 1)):
            proc = self.verdict_of(key, h)
            self.assertEqual(OK, proc.returncode, proc.stderr)
            self.assertNotIn("structure review", proc.stdout)
        proc = self.verdict_of("x", 1)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertNotIn("structure review", proc.stdout)
        # (b) the third verdict with H of unit x
        proc = self.verdict_of("x-judge", 1)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("next: structure review of x", proc.stdout)
        self.assertIn("x-structure-verdict.md", proc.stdout)
        self.assertIn("--from-file", proc.stdout)
        for gone in NOT_IN_A_STRUCTURE_STEP:
            self.assertNotIn(gone, proc.stdout)
        # (c) the same bytes again, and a verdict with H 0 after the state stands
        again = self.run_tool(self.work / "x-judge-verdict.md", "--key", "x-judge")
        self.assertEqual(OK, again.returncode, again.stderr)
        self.assertIn("already recorded", again.stdout)
        self.assertIn("next: structure review of x", again.stdout)
        proc = self.verdict_of("x", 0)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("next: structure review of x", proc.stdout)
        for gone in NOT_IN_A_STRUCTURE_STEP:
            self.assertNotIn(gone, proc.stdout)
        # (d) unit w: the third verdict with H is the goal review's
        for key in ("w", "w-judge"):
            proc = self.verdict_of(key, 1)
            self.assertEqual(OK, proc.returncode, proc.stderr)
            self.assertNotIn("structure review", proc.stdout)
        proc = self.verdict_of("w-goal", 1)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("next: structure review of w", proc.stdout)

    def real_ledger_up_to(self, target):
        """A fresh project whose ledger holds the real rows before the row `target` (key, round); that row's key, H,
        M and L, and its verdict path."""
        self.new_repo()
        index = next(i for i, r in enumerate(REAL_ROWS) if (r[0], r[1]) == target)
        self.ledger.parent.mkdir(parents=True)
        with open(self.ledger, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(load().HEADER + "".join("\t".join(r) + "\n" for r in REAL_ROWS[:index]))
        key, rnd, h, m, l = REAL_ROWS[index][:5]
        return key, int(h), int(m), int(l)

    def record_real(self, target):
        key, h, m, l = self.real_ledger_up_to(target)
        proc = self.verdict_of(key, h, m, l)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn(f"recorded: {key} round {target[1]}:", proc.stdout)
        return proc

    def test_the_real_ledger_rows_of_two_units_stand_at_the_round_the_design_names(self):
        # (a) wrgap-f2 stands at round 1 of its second judgment
        proc = self.record_real(("wrgap-f2-judge", "1"))
        self.assertIn("next: structure review of wrgap-f2", proc.stdout)
        # (b) wrgap-u2b stands at round 2 of its review, the third verdict with H
        proc = self.record_real(("wrgap-u2b", "2"))
        self.assertIn("next: structure review of wrgap-u2b", proc.stdout)
        # (c) the last verdict with H before each of those rows does not stand
        for target in (("wrgap-f2-goal", "2"), ("wrgap-u2b-judge", "2")):
            with self.subTest(target=target):
                proc = self.record_real(target)
                self.assertNotIn("structure review", proc.stdout)

    def test_a_structure_verdict_is_recorded_only_from_a_saved_return_and_only_with_its_five_parts(self):
        counted = self.stand("x")
        target = self.work / "x-structure-verdict.md"
        full = structure_lines(counted)

        def refused(proc):
            self.assertEqual(USAGE, proc.returncode, proc.stdout + proc.stderr)
            self.assertFalse(target.exists())
            self.assertEqual([], self.rows_of("x-structure"))

        # (a) a structure verdict the main session wrote, recorded without --from-file
        target.write_bytes(text_of(full).encode("utf-8"))
        proc = self.run_tool(target)
        self.assertEqual(USAGE, proc.returncode, proc.stdout)
        self.assertEqual([], self.rows_of("x-structure"))
        self.assertIn("--from-file", proc.stderr)
        target.unlink()
        # (b) a saved return without one of the five parts
        cuts = {"first line": lambda ls: ["Additional instructions received: 0"] + ls[1:],
                "findings": lambda ls: [ln for ln in ls if not ln.startswith("지적:")],
                "common cause": lambda ls: [ln for ln in ls if not ln.startswith("공통 원인:")],
                "options": lambda ls: [ln for ln in ls if not ln.startswith("구조 안 ")],
                "pick": lambda ls: [ln for ln in ls if not ln.startswith("권하는 안:")]}
        for n, (case, cut) in enumerate(cuts.items(), 1):
            with self.subTest(case=case):
                refused(self.record_structure(self.saved(f"cut{n}", 1, text_of(cut(full)))))
        # (c) one finding line for x-goal round 1, which had H 2
        one = [ln for ln in full if ln != "지적: x-goal r1 · finding 2 of x-goal round 1"]
        self.assertEqual(len(full) - 1, len(one))
        refused(self.record_structure(self.saved("fewer", 1, text_of(one))))
        # (d) the second option is fixing it once more the current way
        again = [ln if not ln.startswith("구조 안 2:") else "구조 안 2: 지금 방식으로 한 번 더 고친다 · 대가: 없음"
                 for ln in full]
        refused(self.record_structure(self.saved("again", 1, text_of(again))))
        # (e) one option only
        single = [ln for ln in full if not ln.startswith("구조 안 2:")]
        refused(self.record_structure(self.saved("single", 1, text_of(single))))
        # (j) the pick names no option of the verdict (12 is neither 1 nor 2)
        stray = [ln if not ln.startswith("권하는 안:") else "권하는 안: 구조 안 12 · it removes the cause" for ln in full]
        refused(self.record_structure(self.saved("stray", 1, text_of(stray))))
        # (k) the second option has no cost part
        costless = [ln if not ln.startswith("구조 안 2:") else "구조 안 2: a table of the places read by one loop"
                    for ln in full]
        refused(self.record_structure(self.saved("costless", 1, text_of(costless))))
        # (h) --home is not the account's home folder, and the saved return sits under the account's home folder
        acct = self.tmp / "acct"
        proc = self.record_structure(self.saved("acct", 1, text_of(full), base=acct), account=acct)
        refused(proc)
        self.assertIn("--home", proc.stderr)
        # (i) HOME is another folder and --home is left out: the saved place stays under the account's home folder
        elsewhere = self.tmp / "elsewhere"
        refused(self.record_structure(self.saved("moved", 1, text_of(full), base=elsewhere), home=False,
                                      env_home=elsewhere))
        # (f) the whole verdict with a structural cause
        saved = self.saved("whole", 1, text_of(full))
        proc = self.record_structure(saved)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual([("x-structure", "1")], [(r[0], r[1]) for r in self.rows_of("x-structure")])
        self.assertEqual(saved.read_bytes(), target.read_bytes())
        # (g) unit z: a verdict without a structural cause needs no options
        for key in ("z", "z-goal", "z-judge"):
            self.assertEqual(OK, self.verdict_of(key, 1).returncode)
        plain = structure_lines([("z", 1, 1), ("z-goal", 1, 1), ("z-judge", 1, 1)], found=False)
        proc = self.record_structure(self.saved("plain", 1, text_of(plain)), unit="z")
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual(1, len(self.rows_of("z-structure")))

    def test_a_refused_structure_record_does_not_stop_the_unit(self):
        counted = self.stand("x")
        target = self.work / "x-structure-verdict.md"
        full = structure_lines(counted)
        # (a) the first save lacks the common cause and is larger
        broken = [ln for ln in full if not ln.startswith("공통 원인:")] + ["an added note that makes it larger"] * 5
        first = self.saved("a1", 1, text_of(broken))
        proc = self.record_structure(first)
        self.assertEqual(USAGE, proc.returncode, proc.stdout)
        self.assertFalse(target.exists())
        # (b) the same lane's next, smaller save with the same second line records
        second = self.saved("a1", 2, text_of(full))
        self.assertGreater(first.stat().st_size, second.stat().st_size)
        proc = self.record_structure(second)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual(1, len(self.rows_of("x-structure")))
        self.assertEqual(second.read_bytes(), target.read_bytes())
        # (c) a whole, larger earlier save still refuses a smaller later one
        self.new_repo()
        counted = self.stand("x")
        full = structure_lines(counted)
        self.saved("b1", 1, text_of(full + ["a longer closing note"] * 5))
        proc = self.record_structure(self.saved("b1", 2, text_of(full)))
        self.assertEqual(USAGE, proc.returncode, proc.stdout)
        self.assertIn("smaller than the earlier saved return", proc.stderr)
        self.assertFalse((self.work / "x-structure-verdict.md").exists())
        # (d) a verdict with H of x is recorded after the check and before the ledger lock: nothing is recorded, the
        # verdict file is removed, and the lane's next save with that verdict's finding line records
        self.new_repo()
        counted = self.stand("x")
        target = self.work / "x-structure-verdict.md"
        proc = self.record_structure(self.saved("e1", 1, text_of(structure_lines(counted))),
                                     between=lambda: self.assertEqual(OK, self.verdict_of("x", 1).returncode))
        self.assertEqual(USAGE, proc.returncode, proc.stdout)
        self.assertEqual([], self.rows_of("x-structure"))
        self.assertFalse(target.exists())
        self.assertIn("changed while", proc.stderr)
        proc = self.record_structure(self.saved("e1", 2, text_of(structure_lines(counted + [("x", 2, 1)]))))
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual(1, len(self.rows_of("x-structure")))

    def test_after_a_structure_verdict_the_count_starts_again_and_the_second_time_needs_the_user(self):
        counted = self.stand("x")
        # (a) the structure verdict recorded while the state stands asks for the chosen option line
        proc = self.record_structure(self.saved("c1", 1, text_of(structure_lines(counted))))
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("고른 안: x-structure r1 · ", proc.stdout)
        self.assertIn("main-x.md", proc.stdout)
        self.assertNotIn("the user's decision", proc.stdout)
        # (b) the unit state after it
        module = load()
        rows = self.ledger_rows()
        state = module.unit_state(rows, "x")
        self.assertEqual({"unit", "counted", "structures", "standing", "needs_user", "next_verdict", "chosen"},
                         set(state))
        self.assertEqual(("x", [], 1, False, False), (state["unit"], state["counted"], state["structures"],
                                                      state["standing"], state["needs_user"]))
        self.assertFalse(state["chosen"])
        self.assertTrue(module.unit_state(rows, "x", "notes\n고른 안: x-structure r1 · 구조 안 1 · 까닭\n")["chosen"])
        self.assertFalse(module.unit_state(rows, "x", "고른 안: x-structure r2 · 구조 안 1 · 까닭\n")["chosen"])
        # (c) the count starts again from 0
        for _ in range(2):
            proc = self.verdict_of("x", 1)
            self.assertEqual(OK, proc.returncode, proc.stderr)
            self.assertNotIn("structure review", proc.stdout)
        # (d) the third verdict with H after it: the second structure review of x needs the user
        proc = self.verdict_of("x-judge", 1)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("next: structure review of x", proc.stdout)
        self.assertIn("x-structure-verdict.r2.md", proc.stdout)
        self.assertIn("the user's decision", proc.stdout)
        state = module.unit_state(self.ledger_rows(), "x", "고른 안: x-structure r1 · 구조 안 1 · 까닭\n")
        self.assertTrue(state["standing"])
        self.assertTrue(state["needs_user"])
        self.assertTrue(state["chosen"])
        # (e) unit v: a structure verdict recorded before the state stands does not reset the count
        for key in ("v", "v-goal"):
            self.assertEqual(OK, self.verdict_of(key, 1).returncode)
        early = structure_lines([("v", 1, 1), ("v-goal", 1, 1)])
        proc = self.record_structure(self.saved("d1", 1, text_of(early)), unit="v")
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertNotIn("고른 안", proc.stdout)
        proc = self.verdict_of("v-judge", 1)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("next: structure review of v", proc.stdout)
        self.assertIn("v-structure-verdict.r2.md", proc.stdout)
        self.assertNotIn("the user's decision", proc.stdout)
        state = module.unit_state(self.ledger_rows(), "v")
        self.assertEqual((0, False), (state["structures"], state["needs_user"]))
        # (f) the second structure verdict of x, recorded while its state stands again, asks for the user's decision
        second = structure_lines([("x", 2, 1), ("x", 3, 1), ("x-judge", 2, 1)])
        proc = self.record_structure(self.saved("c2", 1, text_of(second)), name="x-structure-verdict.r2.md")
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("고른 안: x-structure r2 · ", proc.stdout)
        self.assertIn("and record the user's decision", proc.stdout)


if __name__ == "__main__":
    unittest.main()
