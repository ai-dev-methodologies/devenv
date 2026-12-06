"""Tests for the structure gate in scripts/review_rounds.py (order rcgate-u1): the ledger counts the verdicts with H
of one unit (a key without its `-goal`, `-judge` or `-structure` ending), turns the next step to a structure review at
the third, and records a structure verdict only from a lane's saved return that holds its five parts.

Every run uses a temporary git project and a temporary home (`--home`, with the account's home folder patched to
match); nothing here reads the real home folder or the real ledger: the real ledger rows of two units are kept in this
file.
"""
import calendar
import contextlib
import datetime
import hashlib
import importlib.util
import io
import os
import re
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
OK, USAGE, FILE_ERROR = 0, 2, 5
SESSION = "0e0e0e0e-1111-4222-8333-444444444444"  # a session id lane_ledger.record_start takes
SESSION2 = "00000000-1111-4222-8333-444444444444"  # a second session, listed before SESSION
LEDGER_AGO = 1200  # run_tool stamps a ledger row this many seconds before now
# a saved return of a named lane: its agent id and its name
LANE_FILE = re.compile(r"(a(.+)-[0-9a-f]{16})-[0-9]+(?:-rewrite)?\.md")
# structdead: the sentence the N check's and the changed-while refusals end with (W2, W3), and the Agent gate's note
# for a structure review while a round of its unit is unrecorded (W1)
HELD = (". If the Agent gate refuses the new lane because the round reserved for the refused lane is still running, "
        "that refusal says when the round lapses or how it is cleared")
NOTE = "{} r{} is reserved, unrecorded; N check refuses structure lanes not started after every unit row"


def ledger_module():
    spec = importlib.util.spec_from_file_location("lane_ledger_rcgate_under_test", ROOT / "scripts" / "lane_ledger.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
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


def agent_id(name, run=0):
    """The agent id `a<name>-<16 hex digits>` of a lane named `name`; `run` tells apart lanes started under one name."""
    return f"a{name}-{hashlib.sha256(f'{name}:{run}'.encode('utf-8')).hexdigest()[:16]}"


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
        lock is taken, as another record that lands after the checks. A row's UTC time is LEDGER_AGO seconds before
        now, so a lane line of lane_line (ten minutes ago) is later than the rows and earlier than a return saved now,
        as a lane started after the unit's last verdict and returning later is."""
        module = load()
        argv = ["record", str(self.repo), *map(str, args)] + (["--home", str(self.home)] if home else [])
        owner = types.SimpleNamespace(pw_dir=str(self.home if account is None else account))
        out, err = io.StringIO(), io.StringIO()

        class Earlier(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.datetime.now(tz) - datetime.timedelta(seconds=LEDGER_AGO)

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(module, "datetime", Earlier))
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

    def saved(self, agent, n, text, base=None, session=SESSION, run=0, rewrite=False):
        """A saved return `<agent id>-<n>.md` (`-<n>-rewrite.md` with `rewrite`) of the lane named `agent` (agent_id)
        under `<base>/.claude/state/returns/<session>/` (base: the temporary home)."""
        folder = (self.home if base is None else base) / ".claude" / "state" / "returns" / session
        path = folder / f"{agent_id(agent, run)}-{n}{'-rewrite' if rewrite else ''}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def start(self, ident, when=None, session=SESSION):
        """The SubagentStart marker line of agent id `ident` (lane_ledger.record_start, as the hook writes it) at
        `when` (default five minutes ago: after a lane_line and after the rows of run_tool)."""
        ledger_module().record_start(self.home / ".claude" / "state", session, ident,
                                     now=time.time() - 300 if when is None else when)

    def lane_line(self, name, target, when=None):
        """The Agent gate's lane record line of lane `name` (hook_agent.record_lane): the name, the UTC time `when`
        (default ten minutes ago: after the rows of run_tool, before a start) and `verdict=<target>`."""
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 600 if when is None else when))
        self.lane_raw(f"{name}\t{stamp}\tverdict={target}")

    def lane_raw(self, line):
        """Appends `line` (text, or bytes as they are) and a line break to the lane record."""
        path = self.repo / STATE / "lane-units.tsv"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "ab") as fh:
            fh.write((line if isinstance(line, bytes) else line.encode("utf-8")) + b"\n")

    def record_structure(self, saved, unit="x", name=None, lane=True, **kw):
        """Records a structure verdict from `saved`; with `lane`, the lane its name holds is first recorded as
        dispatched for that verdict file (lane_line) and then as started (start), as the Agent gate and the
        SubagentStart hook record a lane."""
        target = self.work / (name or f"{unit}-structure-verdict.md")
        found = LANE_FILE.fullmatch(Path(saved).name)
        if lane and found:
            self.lane_line(found.group(2), target)
            self.start(found.group(1))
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

    def test_a_recorded_structure_verdict_given_again_without_from_file_is_refused(self):
        # u2b T2: the structure verdict file already holds recorded bytes, so a record without --from-file that got
        # past the structure key's check would end as `already recorded` (exit 0); it is refused and writes nothing
        counted = self.stand("x")
        target = self.work / "x-structure-verdict.md"
        proc = self.record_structure(self.saved("t2", 1, text_of(structure_lines(counted))))
        self.assertEqual(OK, proc.returncode, proc.stderr)
        before = self.ledger.read_bytes()
        proc = self.run_tool(target)
        self.assertEqual(USAGE, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("recorded only from the review lane's saved return", proc.stderr)
        self.assertNotIn("already recorded", proc.stdout)
        self.assertEqual(before, self.ledger.read_bytes())
        self.assertTrue(target.exists())

    def test_two_lines_naming_user_open_say_why_the_users_way_is_off(self):
        # u2b G2: two or more lines of the project layer file naming user-open still turn the user's way off; the
        # refusal now says so. Off for another reason (one line that reads off) keeps the reason as it was.
        self.stand("x")
        module = load()
        rows, state = self.ledger_rows(), self.repo / STATE

        def why():
            return module.gate_problem(rows, state, self.repo, "x", self.work, lambda k, r: None, True)

        project = self.repo / ".claude" / "devenv.local.md"
        project.parent.mkdir()
        project.write_text("## review-rounds\nuser-open: on\n", encoding="utf-8")
        self.assertIsNone(why())
        for text, count in (("## review-rounds\nuser-open: on\n\nThe user-open line above stays on.\n", 2),
                            ("# user_open notes\n## review-rounds\nuser-open: on\nUser-Open: on\n", 3)):
            with self.subTest(count=count):
                project.write_text(text, encoding="utf-8")
                reason = why()
                self.assertIsNotNone(reason)
                self.assertIn("x needs a structure review", reason)
                self.assertNotIn("exempt-record", reason)
                self.assertIn(f"has {count} lines naming user-open", reason)
                self.assertIn("one line `user-open: on`", reason)
                self.assertIn("of a devenv.local.md (or none)", reason)  # ordfile: the file it must be
        project.write_text("## review-rounds\nuser-open: off\n", encoding="utf-8")
        reason = why()
        self.assertIn("x needs a structure review", reason)
        self.assertNotIn("lines naming user-open", reason)


class NewLaneTests(GateCase):
    """Order rcgate-new (memo revision 3): a structure verdict is recorded only under its verdict file's own key (K),
    from the saved return of an agent id first started after the unit's last verdict row (N), whose name's newest lane
    record line at or before that start names this verdict file (D)."""

    def setUp(self):
        super().setUp()
        self.counted = self.stand("x")
        self.text = text_of(structure_lines(self.counted))
        self.target = self.work / "x-structure-verdict.md"
        self.returns = self.home / ".claude" / "state" / "returns"
        self.marker = self.home / ".claude" / "state" / "lanes" / "started" / SESSION
        self.last = self.newest_row()

    def newest_row(self):
        """The UTC epoch of the newest row of x, x-goal and x-judge (T)."""
        return max(calendar.timegm(time.strptime(r[6], "%Y-%m-%dT%H:%M:%SZ")) for r in self.rows_of()
                   if r[0] in ("x", "x-goal", "x-judge"))

    def kept(self):
        """The bytes of every file in the state folder but the lane record: ledger, running rounds, kept copies."""
        state = self.repo / STATE
        return {p.relative_to(state).as_posix(): p.read_bytes() for p in sorted(state.rglob("*"))
                if p.is_file() and p.name != "lane-units.tsv"}

    def refused(self, proc, check, before):
        self.assertEqual(USAGE, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(f"not a new lane ({check} check)", proc.stderr)
        self.assertIn("new review lane under a new name", proc.stderr)
        self.assertFalse(self.target.exists())
        self.assertEqual(before, self.kept())

    def lane_at(self, name, line, start, n=1, run=0, target=None, text=None, session=SESSION):
        """Lane `name` (agent id run `run`) dispatched for `target` at `line` and started at `start`, both in seconds
        after the unit's last verdict row (None: no line, no start); records its saved return `n`. The start and the
        saved return are in `session`."""
        target = self.target if target is None else target
        if line is not None:
            self.lane_line(name, target, when=self.last + line)
        if start is not None:
            self.start(agent_id(name, run), when=self.last + start, session=session)
        saved = self.saved(name, n, self.text if text is None else text, run=run, session=session)
        return self.record_structure(saved, name=target.name, lane=False)

    def test_the_first_start_is_read_across_every_session(self):
        before = self.kept()
        # (a) an old id started in session 1 before the unit stood, woken in session 2 after a new line of its name;
        # its return is in session 2's folder
        self.start(agent_id("g1"), when=self.last - 60)
        self.refused(self.lane_at("g1", 10, 20, session=SESSION2), "N", before)
        # (b) an id started in session 1 while the gate was off (no line), woken in session 2
        self.start(agent_id("g2"), when=self.last - 600)
        self.refused(self.lane_at("g2", 10, 20, session=SESSION2), "N", before)
        # (c) a new id started in session 2 only: it records
        proc = self.lane_at("g3", 10, 20, session=SESSION2)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual(1, len(self.rows_of("x-structure")))

    def test_a_lane_first_started_after_the_last_verdict_for_this_file_records(self):
        # (a) a new name dispatched and started after the unit stood: its first return records
        proc = self.lane_at("p1", 10, 20)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual(1, len(self.rows_of("x-structure")))
        # (b) its reply rewritten for length passes N and D; only the rewrite-name rule of the saved returns refuses it
        rewrite = self.returns / SESSION / f"{agent_id('p1')}-1-rewrite.md"
        rewrite.write_bytes(self.text.encode("utf-8"))
        proc = self.record_structure(rewrite, lane=False)
        self.assertEqual(USAGE, proc.returncode, proc.stdout)
        self.assertIn("rewrite name", proc.stderr)
        self.assertNotIn("not a new lane", proc.stderr)
        # (c) woken again (a second start line) it returns the same verdict: its first start still decides
        self.target.unlink()
        self.start(agent_id("p1"), when=self.last + 90)
        proc = self.record_structure(self.saved("p1", 2, self.text), lane=False)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn("already recorded: x-structure round 1", proc.stdout)
        # (d) the name p2 started again after the unit stood has a new id; its earlier id started long before
        self.new_repo()
        self.stand("x")
        self.target, self.last = self.work / "x-structure-verdict.md", self.newest_row()
        self.start(agent_id("p2", 0), when=self.last - 3600)
        proc = self.lane_at("p2", 10, 20, run=1)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual(1, len(self.rows_of("x-structure")))

    def test_a_lane_not_first_started_after_the_last_verdict_is_refused(self):
        before = self.kept()
        # (a) dispatched with the structure file's line and started before the unit stood
        self.refused(self.lane_at("n1", -120, -60), "N", before)
        # (b) started in the second of the unit's last verdict row
        self.refused(self.lane_at("n2", 0, 0.5), "N", before)
        # (c) an old id woken by a message after a new line of its name names this file
        self.lane_line("n3", self.work / "y-verdict.md", when=self.last - 700)
        self.refused(self.lane_at("n3", 10, -600), "N", before)
        # (d) an old id started while the gate was off (no line), then a new structure line of its name
        self.refused(self.lane_at("n4", 10, -600), "N", before)
        # (e) a woken lane: its second start line after the unit stood is not its first start
        self.start(agent_id("n5"), when=self.last - 60)
        self.refused(self.lane_at("n5", -120, 30), "N", before)
        # (f) a row of the unit whose UTC time cannot be read
        with open(self.ledger, "a", encoding="utf-8", newline="\n") as fh:
            fh.write("x-goal\t9\t0\t0\t0\t" + "0" * 64 + "\t2026-13-01T00:00:00Z\treview-archive/none-r9.md\n")
        proc = self.lane_at("n6", 10, 20)
        self.assertEqual(USAGE, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("not a new lane (N check)", proc.stderr)
        self.assertFalse(self.target.exists())

    def test_the_n_refusal_says_the_gate_holds_a_new_lane_while_the_round_is_live(self):  # structdead W2
        before = self.kept()
        # (a) no start marker: the refusal keeps its words and has no such sentence
        self.assertFalse(self.marker.exists())
        proc = self.lane_at("h2", 10, None)
        self.refused(proc, "N", before)
        self.assertIn("cannot be read from", proc.stderr)
        self.assertNotIn(HELD, proc.stderr)
        self.assertNotIn("Agent gate", proc.stderr)
        # (b) started before the unit's last row: the refusal ends with the sentence
        proc = self.lane_at("h1", -120, -60)
        self.refused(proc, "N", before)
        self.assertIn("first started at", proc.stderr)
        self.assertIn(HELD, proc.stderr)

    def test_the_n_refusal_for_a_row_time_that_cannot_be_read_does_not_send_to_a_new_lane_round(self):  # structdead F7
        # a row of the unit whose UTC time is no calendar date refuses every lane, a new one too: the refusal and its
        # exit stay, without the sentence about the new lane's gate refusal
        held = self.ledger.read_bytes()
        for n, stamp in enumerate(("2026-02-30T00:00:00Z", "2026-13-01T00:00:00Z")):
            with self.subTest(stamp=stamp):
                self.ledger.write_bytes(held)
                with open(self.ledger, "a", encoding="utf-8", newline="\n") as fh:
                    fh.write(f"x-goal\t{9 + n}\t0\t0\t0\t" + "0" * 64 + f"\t{stamp}\treview-archive/none-r{9 + n}.md\n")
                proc = self.lane_at(f"t{n}", 10, 20)
                self.assertEqual(USAGE, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("not a new lane (N check)", proc.stderr)
                self.assertIn(f"recorded at {stamp}", proc.stderr)
                self.assertNotIn(HELD, proc.stderr)
                self.assertNotIn("Agent gate", proc.stderr)
                self.assertFalse(self.target.exists())

    def test_the_start_marker_decides_and_one_that_cannot_be_read_refuses(self):
        before = self.kept()
        # (a) no marker file at all
        self.assertFalse(self.marker.exists())
        self.refused(self.lane_at("s1", 10, None), "N", before)
        # (b) the marker has no line of the id
        self.start(agent_id("other"), when=self.last + 5)
        self.refused(self.lane_at("s2", 10, None), "N", before)
        held = self.marker.read_bytes()
        # (c) a line whose time cannot be read
        self.marker.write_bytes(held + b'{"agent_id":"' + agent_id("s3").encode("utf-8") + b'","ts":"soon"}\n')
        self.refused(self.lane_at("s3", 10, 20), "N", before)
        self.marker.write_bytes(held)
        # (c2) another session's marker holds a broken line of another id, this id's own line is whole
        other = self.marker.parent / SESSION2
        other.write_bytes(b'{"agent_id":"' + agent_id("other").encode("utf-8") + b'","ts":"soon"}\n')
        self.refused(self.lane_at("s5", 10, 20), "N", before)
        other.unlink()
        # (c3) a start time too large to read as a time
        self.start(agent_id("s6"), when=1e20)
        proc = self.lane_at("s6", 10, None)
        self.refused(proc, "N", before)
        self.assertNotIn("Traceback", proc.stderr)
        self.marker.write_bytes(held)
        # (d) the marker is a link, or a folder: exit 5, nothing recorded
        self.start(agent_id("s4"), when=self.last + 20)
        held = self.marker.read_bytes()
        elsewhere = self.tmp / "marker-elsewhere"
        elsewhere.write_bytes(held)
        self.marker.unlink()
        self.marker.symlink_to(elsewhere)
        for case in ("link", "folder"):
            with self.subTest(case=case):
                if case == "folder":
                    self.marker.unlink()
                    self.marker.mkdir()
                proc = self.lane_at("s4", 10, None)
                self.assertEqual(FILE_ERROR, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("start marker", proc.stderr)
                self.assertFalse(self.target.exists())
                self.assertEqual(before, self.kept())
        self.marker.rmdir()
        self.marker.write_bytes(held)
        # (d2) the marker folder `started` or `lanes` is a link: exit 5, nothing recorded
        started = self.marker.parent
        for folder in (started, started.parent):
            with self.subTest(folder=folder.name):
                moved = self.tmp / f"moved-{folder.name}"
                folder.rename(moved)
                folder.symlink_to(moved)
                proc = self.lane_at("s4", None, None)
                self.assertEqual(FILE_ERROR, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("start marker", proc.stderr)
                self.assertFalse(self.target.exists())
                folder.unlink()
                moved.rename(folder)
        # (e) the marker as the hook writes it: the lane records
        proc = self.lane_at("s4", None, None)
        self.assertEqual(OK, proc.returncode, proc.stderr)

    def test_the_newest_lane_line_at_or_before_the_start_names_this_file(self):
        before = self.kept()
        # (a) no lane record at all (the Agent gate off or never passed a named lane)
        self.refused(self.lane_at("d1", None, 20), "D", before)
        # (b) the lane record has lines of other names only, or of the name only after its start
        self.lane_line("other", self.target, when=self.last + 5)
        self.refused(self.lane_at("d2", None, 20), "D", before)
        self.refused(self.lane_at("d3", 30, 20), "D", before)
        # (c) the newest line at or before the start names another file; a later one names this file
        self.lane_line("d4", self.target, when=self.last + 5)
        self.lane_line("d4", self.work / "y-verdict.md", when=self.last + 10)
        self.refused(self.lane_at("d4", 30, 20), "D", before)
        # (d) the newest line at or before the start is not a record line, or one of the name has no time
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.last + 10))
        shapes = ("{n}\t{s}\tverdict=work/x-structure-verdict.md", "{n}\t{s}\tnote", "{n}\t{s}\tseal={t}",
                  "{n}\t{s}", "{n}\t{s}\tverdict={t}\tnote", "{n}\t{s}\tverdict={t}\torder=work/x-order.md",
                  "{n}\tyesterday\tverdict={t}", "{n}", "{n}\t2026-13-01T00:00:00Z\tverdict={t}")
        for i, shape in enumerate(shapes, 5):
            with self.subTest(shape=shape):
                self.lane_line(f"d{i}", self.target, when=self.last + 5)
                self.lane_raw(shape.format(n=f"d{i}", s=stamp, t=self.target))
                self.refused(self.lane_at(f"d{i}", None, 20), "D", before)
        # (e) the line names a link that resolves to this file: the line's own key is not the file's key
        (self.work / "alias-verdict.md").symlink_to(self.target)
        self.lane_line("e1", self.work / "alias-verdict.md", when=self.last + 10)
        self.refused(self.lane_at("e1", None, 20), "D", before)
        (self.work / "alias-verdict.md").unlink()
        # (f) a saved return whose name holds no agent id, or two agent ids
        plain = self.returns / SESSION / "e2-1.md"
        plain.write_bytes(self.text.encode("utf-8"))
        self.lane_line("e2", self.target, when=self.last + 10)
        self.refused(self.record_structure(plain, lane=False), "N", before)
        self.lane_line("e3", self.target, when=self.last + 10)
        self.lane_line("e4", self.target, when=self.last + 10)
        self.start(agent_id("e3"), when=self.last + 20)
        self.start(agent_id("e4"), when=self.last + 20)
        two = self.saved("e3", 1, self.text)
        os.link(two, two.parent / f"{agent_id('e4')}-1.md")
        self.refused(self.record_structure(two, lane=False), "N", before)
        # (g) the lane record is a link, a folder or a FIFO: exit 5 and nothing recorded
        sub = self.work / "sub"
        sub.mkdir()
        self.lane_line("fresh", sub / ".." / self.target.name, when=self.last + 10)  # compared once resolved
        self.start(agent_id("fresh"), when=self.last + 20)
        lanes = self.repo / STATE / "lane-units.tsv"
        held = lanes.read_bytes()
        elsewhere = self.tmp / "lanes-elsewhere.tsv"
        elsewhere.write_bytes(held)
        lanes.unlink()
        lanes.symlink_to(elsewhere)
        fresh = self.saved("fresh", 1, self.text)
        for case in ("link", "folder", "fifo"):
            with self.subTest(case=case):
                if case == "folder":
                    lanes.unlink()
                    lanes.mkdir()
                if case == "fifo":
                    lanes.rmdir()
                    os.mkfifo(lanes)
                proc = self.record_structure(fresh, lane=False)
                self.assertEqual(FILE_ERROR, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("lane-units.tsv", proc.stderr)
                self.assertFalse(self.target.exists())
                self.assertEqual(before, self.kept())
        lanes.unlink()
        # (h) a line of the name that is not UTF-8 is skipped, so the line before it decides: the lane records
        late = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.last + 15))
        lanes.write_bytes(held + f"fresh\t{late}\tverdict=/elsewhere/".encode("utf-8") + b"\xff.md\n")
        proc = self.record_structure(fresh, lane=False)
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual(fresh.read_bytes(), self.target.read_bytes())

    def test_a_refusal_leaves_nothing_and_a_new_lane_records(self):
        # (a) the next step names the structure verdict file by its absolute path, for the prompt's line as it is
        proc = self.run_tool(self.work / "x-judge-verdict.md", "--key", "x-judge")
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertIn(f"`Verdict file: {self.target}`", proc.stdout)
        self.assertIn("new review lane", proc.stdout)
        # (b) K: a structure key given with --key that is not the verdict file's own key is refused first
        before = self.kept()
        self.assertIn("review-running.tsv", before)
        for given, file in (("x-structure", "notes.md"), ("y-structure", "x-structure-verdict.md")):
            with self.subTest(given=given, file=file):
                self.lane_line("k1", self.work / file, when=self.last + 10)
                self.start(agent_id("k1"), when=self.last + 20)
                proc = self.run_tool(self.work / file, "--key", given, "--from-file", self.saved("k1", 1, self.text),
                                     "--line2", LINE2)
                self.assertEqual(USAGE, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn(f"(K check) {given} is a structure verdict", proc.stderr)
                self.assertIn(f"--key {given} is refused", proc.stderr)
                self.assertFalse((self.work / file).exists())
                self.assertEqual(before, self.kept())
        # (c) a refused record leaves no verdict file, ledger row, reservation or kept copy
        self.refused(self.lane_at("old", 10, -60), "N", before)
        # (d) the unit still stands: with user-open on the user's word opens it, with it off only a new lane does
        module = load()
        rows, state = self.ledger_rows(), self.repo / STATE
        why = module.gate_problem(rows, state, self.repo, "x", self.work, lambda k, r: "no row", True)
        self.assertIn("x needs a structure review", why)
        self.assertIn("exempt-record", why)
        self.assertIsNone(module.gate_problem(rows, state, self.repo, "x", self.work, lambda k, r: None, True))
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude" / "devenv.local.md").write_text("## review-rounds\nuser-open: off\n", encoding="utf-8")
        why = module.gate_problem(rows, state, self.repo, "x", self.work, lambda k, r: None, True)
        self.assertIsNotNone(why, "with user-open off the user's word does not open the unit")
        self.assertIn("x needs a structure review", why)
        self.assertNotIn("exempt-record", why)
        # (e) a --from-file that does not resolve is refused by the saved-return check, as before
        proc = self.record_structure(self.returns / SESSION / f"{agent_id('gone')}-1.md")
        self.assertEqual(USAGE, proc.returncode, proc.stdout)
        self.assertIn("is not a saved return under", proc.stderr)
        self.assertNotIn("not a new lane", proc.stderr)
        # (f) a review verdict (no structure key) from a saved return with no agent id, no line, no start records
        plain = self.returns / SESSION / "plain-1.md"
        plain.write_bytes(verdict(1).encode("utf-8"))
        proc = self.run_tool(self.work / "y-verdict.md", "--from-file", plain, "--line2", "H 1 · M 0 · L 0")
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual(1, len(self.rows_of("y")))
        # (g) a new lane records (record_structure: its line, then its start, then its return)
        proc = self.record_structure(self.saved("fresh", 1, self.text))
        self.assertEqual(OK, proc.returncode, proc.stderr)
        self.assertEqual([("x-structure", "1")], [(r[0], r[1]) for r in self.rows_of("x-structure")])

    def failing(self, name="g1", unlink_fails=False, between=None, slash=False):
        """A structure record whose ledger step fails after the verdict file is copied (exit 5): lane `name` was
        dispatched for the verdict file (the Agent gate reserved its round), started, and its saved return is recorded
        while the place of the round's kept copy is a folder; the folder is removed again, so the cause is gone as the
        guidance asks. With `unlink_fails` the removal of the verdict file is refused (a permission error), as the
        file left by a version that did not take its own copy back is. Returns the saved return and the result."""
        self.assertIsNone(self.dispatch(self.target))
        saved = self.saved(name, 1, self.text)
        self.lane_line(name, self.target, when=self.last + 10)
        self.start(agent_id(name), when=self.last + 20)
        block = self.repo / STATE / load().copy_name("x-structure", 1)
        block.mkdir()
        self.before_call = self.kept()  # the state right before the record call (the reservation is made)
        real = os.unlink

        def refuse(at, *a, **kw):
            if str(at) == str(self.target):
                raise PermissionError(13, "denied")
            return real(at, *a, **kw)

        with contextlib.ExitStack() as stack:
            if unlink_fails:
                stack.enter_context(mock.patch("os.unlink", side_effect=refuse))
            if slash:  # the verdict argument as the user typed it, with a `/` at its end
                proc = self.run_tool(f"{self.target}/", "--from-file", saved, "--line2", LINE2, between=between)
            else:
                proc = self.record_structure(saved, name=self.target.name, lane=False, between=between)
        block.rmdir()
        return saved, proc

    def stranded(self, name="g1"):
        """The state a structure record leaves when its ledger step fails after the verdict file is copied and the
        file cannot be removed (failing): the verdict file is there with no ledger row. Returns the saved return and
        the refused record's result."""
        saved, proc = self.failing(name, unlink_fails=True)
        self.assertEqual(FILE_ERROR, proc.returncode, proc.stdout + proc.stderr)
        self.assertTrue(self.target.exists())
        self.assertEqual([], self.rows_of("x-structure"))
        return saved, proc

    def dispatch(self, path):
        """The refusal of the Agent gate's rule 4 for a review lane with the line `Verdict file: <path>`, or None (a
        call that passes reserves its round, as the gate does)."""
        spec = importlib.util.spec_from_file_location("hook_agent_g3guide_under_test", ROOT / "scripts" / "hook_agent.py")
        ha = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ha)
        ha.ACCOUNT_HOME = self.home
        return ha.review_problem(f"review x\nVerdict file: {path}\n", self.home / ".claude", self.repo, [])

    def test_a_structure_record_that_failed_after_the_copy_is_recorded_by_the_way_the_guidance_names(self):
        # g3guide: the probe of the open ways. The way that records (A) is the one the guidance gives.
        saved, failed = self.stranded()
        # (a) the failure says what a verdict file left without a ledger row takes
        for word in ("remove", "same record command", "--from-file and --line2", "no ledger row"):
            self.assertIn(word, failed.stderr)
        # (b) candidate B, the same command with the file left in place: refused, and the refusal gives the same way
        proc = self.record_structure(saved, name=self.target.name, lane=False)
        self.assertEqual(USAGE, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("the verdict file is already there", proc.stderr)
        for word in ("remove", "same record command", "--from-file and --line2"):
            self.assertIn(word, proc.stderr)
        self.assertNotIn("record it without --from-file", proc.stderr)  # that way is closed for a structure key
        # g3guide pass 1 (M1): the file goes only when no row has its bytes; a recorded verdict's file is kept
        self.assertIn("Only when `review status` shows no row", proc.stderr)
        self.assertIn("do not remove the file", proc.stderr)
        self.assertTrue(self.target.exists())
        self.assertEqual([], self.rows_of("x-structure"))
        # (c) the steps as the guidance says them: remove the file, run the same command again
        self.target.unlink()
        proc = self.record_structure(saved, name=self.target.name, lane=False)
        self.assertEqual(OK, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual([("x-structure", "1")], [(r[0], r[1]) for r in self.rows_of("x-structure")])
        self.assertEqual(self.text, self.target.read_text(encoding="utf-8"))

    def test_a_structure_record_that_fails_after_the_copy_takes_its_own_copy_back(self):
        # recclean: the failed call removes the verdict file it copied; the state is the one before the call
        saved, proc = self.failing()
        self.assertEqual(FILE_ERROR, proc.returncode, proc.stdout + proc.stderr)
        self.assertFalse(self.target.exists())
        self.assertEqual([], self.rows_of("x-structure"))
        self.assertEqual(self.before_call, self.kept())  # ledger, reservation and kept copies as before the call
        # the message gives the way that records: the cause, then the same command; no file to remove by hand
        for word in ("was removed", "same record command", "--from-file and --line2"):
            self.assertIn(word, proc.stderr)
        self.assertNotIn("remove that file", proc.stderr)
        self.assertNotIn("no ledger row", proc.stderr)
        # the same command again, as it was, records without a hand
        proc = self.record_structure(saved, name=self.target.name, lane=False)
        self.assertEqual(OK, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual([("x-structure", "1")], [(r[0], r[1]) for r in self.rows_of("x-structure")])
        self.assertEqual(self.text, self.target.read_text(encoding="utf-8"))

    def test_a_verdict_file_that_was_there_before_the_call_is_never_removed(self):
        saved = self.saved("g1", 1, self.text)
        self.lane_line("g1", self.target, when=self.last + 10)
        self.start(agent_id("g1"), when=self.last + 20)
        before = self.kept()
        for label, there in (("same bytes", self.text.encode("utf-8")), ("other bytes", b"an earlier copy\n")):
            with self.subTest(label):
                self.target.write_bytes(there)
                proc = self.record_structure(saved, name=self.target.name, lane=False)
                self.assertEqual(USAGE, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("the verdict file is already there", proc.stderr)
                self.assertTrue(self.target.exists(), "a file that was there before the call is not removed")
                self.assertEqual(there, self.target.read_bytes())
                self.assertEqual(before, self.kept())
                self.assertEqual([], self.rows_of("x-structure"))
                self.target.unlink()

    def test_a_record_that_is_not_a_structure_record_keeps_its_file_after_a_file_error(self):
        plain = self.returns / SESSION / "plain-1.md"
        plain.parent.mkdir(parents=True, exist_ok=True)
        plain.write_bytes(verdict(1).encode("utf-8"))
        block = self.repo / STATE / load().copy_name("y", 1)
        block.mkdir()
        proc = self.run_tool(self.work / "y-verdict.md", "--from-file", plain, "--line2", "H 1 · M 0 · L 0")
        block.rmdir()
        self.assertEqual(FILE_ERROR, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(plain.read_bytes(), (self.work / "y-verdict.md").read_bytes())
        self.assertNotIn("was removed", proc.stderr)

    def test_the_file_taken_back_is_the_one_this_call_made(self):
        # recclean pass 1 (H1): another writer replaced the verdict file after the copy; its bytes are not this call's
        other = self.tmp / "replacement.md"
        other.write_bytes(b"another writer's verdict\n")

        def replace():
            os.replace(other, self.target)

        saved, proc = self.failing(between=replace)
        self.assertEqual(FILE_ERROR, proc.returncode, proc.stdout + proc.stderr)
        self.assertTrue(self.target.exists(), "a file this call did not make is not removed")
        self.assertEqual(b"another writer's verdict\n", self.target.read_bytes())
        self.assertNotIn("was removed", proc.stderr)
        self.assertIn("remove that file", proc.stderr)  # the guidance of a file that stays
        self.assertEqual([], self.rows_of("x-structure"))

    def test_a_recorded_verdict_whose_file_came_back_is_never_removed(self):
        # recclean pass 1 (H2): the key has a row with these bytes (the file alone was lost); the copy is made again
        # and the ledger step fails (a ledger that opens for reading only): the file is the recorded verdict's
        if os.geteuid() == 0:
            self.skipTest("a ledger file mode does not stop the owner root")
        saved = self.saved("g1", 1, self.text)
        proc = self.record_structure(saved, name=self.target.name)
        self.assertEqual(OK, proc.returncode, proc.stdout + proc.stderr)
        self.target.unlink()
        self.ledger.chmod(0o444)
        self.addCleanup(self.ledger.chmod, 0o644)
        proc = self.record_structure(saved, name=self.target.name, lane=False)
        self.assertEqual(FILE_ERROR, proc.returncode, proc.stdout + proc.stderr)
        self.assertTrue(self.target.exists(), "the file of a recorded verdict is not removed")
        self.assertEqual(self.text, self.target.read_text(encoding="utf-8"))
        self.assertEqual(1, len(self.rows_of("x-structure")))
        self.assertNotIn("was removed", proc.stderr)

    def test_a_verdict_argument_with_a_slash_at_its_end_is_taken_back_too(self):
        # recclean pass 1 (M1): the path made, removed and named is the same one
        saved, proc = self.failing(slash=True)
        self.assertEqual(FILE_ERROR, proc.returncode, proc.stdout + proc.stderr)
        self.assertFalse(self.target.exists())
        self.assertIn("was removed", proc.stderr)
        self.assertNotIn(f"{self.target}/", proc.stderr)
        proc = self.run_tool(f"{self.target}/", "--from-file", saved, "--line2", LINE2)
        self.assertEqual(OK, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(1, len(self.rows_of("x-structure")))

    def test_a_copy_that_could_not_be_written_whole_is_removed_where_it_was_made(self):
        # recclean pass 1 (M4): the write fails after three bytes; the half file would refuse the next try
        saved = self.saved("g1", 1, self.text)
        self.lane_line("g1", self.target, when=self.last + 10)
        self.start(agent_id("g1"), when=self.last + 20)
        real, tries = os.fdopen, []

        def flaky(fd, mode="r", *a, **kw):
            handle = real(fd, mode, *a, **kw)
            if mode != "wb" or tries:
                return handle
            tries.append(1)

            class Half:
                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    handle.close()
                    return False

                def write(self, data):
                    handle.write(data[:3])
                    handle.flush()
                    raise OSError(28, "No space left on device")

            return Half()

        with mock.patch("os.fdopen", side_effect=flaky):
            proc = self.record_structure(saved, name=self.target.name, lane=False)
        self.assertNotEqual(OK, proc.returncode, proc.stdout)
        self.assertFalse(self.target.exists(), "a half-written copy is removed")
        self.assertIn("verdict not written", proc.stderr)
        self.assertEqual([], self.rows_of("x-structure"))
        proc = self.record_structure(saved, name=self.target.name, lane=False)
        self.assertEqual(OK, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(self.text, self.target.read_text(encoding="utf-8"))

    def test_the_changed_verdicts_refusal_names_a_new_lane_as_well_as_the_same_one(self):
        # recclean pass 1 (M5): a verdict with H recorded after the lane started fails that lane's next return
        counted = self.counted
        proc = self.record_structure(self.saved("e1", 1, text_of(structure_lines(counted))),
                                     between=lambda: self.assertEqual(OK, self.verdict_of("x", 1).returncode))
        self.assertEqual(USAGE, proc.returncode, proc.stdout)
        self.assertIn("changed while", proc.stderr)
        self.assertIn("the verdict file was removed", proc.stderr)
        self.assertIn("same lane returns again", proc.stderr)
        self.assertIn("dispatch a new review lane under a new name", proc.stderr)

    def test_the_changed_verdicts_refusal_says_the_gate_holds_a_new_lane_while_the_round_is_live(self):  # W3
        proc = self.record_structure(self.saved("e2", 1, text_of(structure_lines(self.counted))),
                                     between=lambda: self.assertEqual(OK, self.verdict_of("x", 1).returncode))
        self.assertEqual(USAGE, proc.returncode, proc.stdout)
        self.assertIn("changed while", proc.stderr)
        self.assertIn("then dispatch a new review lane under a new name and record its saved return" + HELD,
                      proc.stderr)

    def test_the_refusal_of_a_file_left_behind_says_how_to_compare_it_with_the_row(self):
        # recclean pass 1 (M6): `review status` shows the row's sha256 (first 12 digits) to compare with the file's
        saved, failed = self.stranded()
        proc = self.record_structure(saved, name=self.target.name, lane=False)
        self.assertIn("shasum -a 256", proc.stderr)
        self.assertIn("first 12", proc.stderr)
        self.assertIn("Only when `review status` shows no row", proc.stderr)  # the condition stays

    def test_a_file_error_of_a_key_that_is_not_a_structure_key_gets_no_note(self):
        # g3guide pass 1 (L2): the note after a structure record's file error is for structure keys only
        plain = self.returns / SESSION / "plain-1.md"
        plain.parent.mkdir(parents=True, exist_ok=True)
        plain.write_bytes(verdict(1).encode("utf-8"))
        block = self.repo / STATE / load().copy_name("y", 1)
        block.mkdir()
        proc = self.run_tool(self.work / "y-verdict.md", "--from-file", plain, "--line2", "H 1 · M 0 · L 0")
        block.rmdir()
        self.assertEqual(FILE_ERROR, proc.returncode, proc.stdout + proc.stderr)
        self.assertTrue((self.work / "y-verdict.md").exists())
        self.assertNotIn("same record command", proc.stderr)

    def test_a_new_lane_cannot_be_dispatched_while_the_verdict_file_waits_unrecorded(self):
        # g3guide: candidate C, a new lane, is closed by the gate in both forms; the guidance does not point there
        self.stranded()
        # (a) the file the unit's next verdict names: rule 4 asks for the record first
        why = self.dispatch(self.target)
        self.assertIn("is not recorded in the review round ledger", why)
        # (b) another file of the same key: the reserved round wrote its verdict file and is not recorded
        why = self.dispatch(self.work / "x-structure-verdict.r2.md")
        self.assertIn("wrote its verdict file", why)
        self.assertIn("is not recorded", why)
        self.assertEqual([], self.rows_of("x-structure"))


class EarlyStructureLaneTests(GateCase):
    """Order structdead: a structure review lane dispatched while a round of its unit is unrecorded. The gate lets it
    through with a note (W1); its record is refused by the N check once that round is recorded, and the refusals say
    the way on (W2, W4); the gate's judgements and reservations are those of before."""

    def gate(self, path):
        """(refusal or None, advice lines) of the Agent gate's prompt checks for a review lane with the line
        `Verdict file: <path>` (a call that passes reserves its round, as the gate does)."""
        spec = importlib.util.spec_from_file_location("hook_agent_structdead_under_test",
                                                      ROOT / "scripts" / "hook_agent.py")
        ha = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ha)
        ha.ACCOUNT_HOME = self.home
        advice = []
        why = ha.prompt_problem(f"review x\nVerdict file: {path}\n", self.home / ".claude", self.repo, [],
                                advice=advice)
        return why, advice

    def age_reservations(self):
        """Moves every reservation's time back past review_rounds.RESERVE_SECONDS (as the hook tests do)."""
        running = self.repo / STATE / "review-running.tsv"
        lines = running.read_text(encoding="utf-8").splitlines()
        shift = load().RESERVE_SECONDS + 1
        rows = [ln.split("\t") for ln in lines[1:]]
        running.write_text("\n".join([lines[0]] + ["\t".join(c[:5] + [str(int(c[5]) - shift)]) for c in rows])
                           + "\n", encoding="utf-8")

    def test_a_lane_started_before_the_last_verdict_is_refused_and_a_new_one_records_after_the_lapse(self):
        target = self.work / "x-structure-verdict.md"
        running = self.repo / STATE / "review-running.tsv"
        # (a) two verdicts with H recorded; the gate reserves the second judgment's round 1
        for key, h in (("x-goal", 2), ("x", 1)):
            self.assertEqual(OK, self.verdict_of(key, h).returncode)
        judge = self.work / "x-judge-verdict.md"
        self.assertEqual((None, []), self.gate(judge))
        # (b) the structure lane dispatched now passes and reserves its round; the note names the unrecorded round
        why, advice = self.gate(target)
        self.assertIsNone(why)
        self.assertEqual([NOTE.format("x-judge", 1)], advice)
        self.assertIn("x-structure\t1\t", running.read_text(encoding="utf-8"))
        # (c) the second judgment is recorded after the lane started
        judge.write_bytes(verdict(1, body="judge finding").encode("utf-8"))
        self.assertEqual(OK, self.run_tool(judge).returncode)
        counted = [("x-goal", 1, 2), ("x", 1, 1), ("x-judge", 1, 1)]
        text = text_of(structure_lines(counted))
        row_at = calendar.timegm(time.strptime(self.rows_of("x-judge")[0][6], "%Y-%m-%dT%H:%M:%SZ"))
        self.lane_line("s1", target, when=row_at - 20)
        self.start(agent_id("s1"), when=row_at - 10)
        # (d) its structure verdict is refused by the N check, and the refusal says the way on
        proc = self.run_tool(target, "--from-file", self.saved("s1", 1, text), "--line2", LINE2)
        self.assertEqual(USAGE, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("not a new lane (N check)", proc.stderr)
        self.assertIn(HELD, proc.stderr)
        self.assertEqual([], self.rows_of("x-structure"))
        # (e) a new lane under a new name: the gate refuses it while the round is live and says when it lapses
        why, advice = self.gate(target)
        self.assertIn("round 1 of review target x-structure is running", why)
        self.assertRegex(why, r"or at \d\d:\d\d UTC while its verdict file is unchanged")
        self.assertIn("Only if that round's lane had its structure verdict refused by the N check as first started "
                      "not after a row of the unit: that lane can never record it", why)
        self.assertEqual([], advice)
        # (f) once the round has lapsed the new lane passes with no note, and started after the row it records
        self.age_reservations()
        self.assertEqual((None, []), self.gate(target))
        self.lane_line("s2", target, when=row_at + 10)
        self.start(agent_id("s2"), when=row_at + 20)
        proc = self.run_tool(target, "--from-file", self.saved("s2", 1, text), "--line2", LINE2)
        self.assertEqual(OK, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual([("x-structure", "1")], [(r[0], r[1]) for r in self.rows_of("x-structure")])


if __name__ == "__main__":
    unittest.main()
