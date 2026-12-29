"""Tests for scripts/records.py (report registry and tech debt file of one area under records_root).

Every test uses a temporary HOME and a temporary repository, so no real rules file or record is read or written.
In-process calls pass a clock to records.main; the command line has no time argument.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

try:
    import fcntl
except ImportError:  # Windows: no lock (not supported by devenv)
    fcntl = None

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "records.py"
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
DASH = "—"
AREA = ".claude/reports/engine"
WAIT = 1.5  # seconds the test holds the lock before it checks the command is still waiting; longer than a start-up
# Runs records.main with `lock` wrapped so that it first creates a marker file: the test then knows the command has
# opened the file and is about to wait for the lock, instead of guessing from a fixed sleep.
SPY = (
    "import importlib.util, sys\n"
    "from pathlib import Path\n"
    "spec = importlib.util.spec_from_file_location('records_spy', sys.argv[1])\n"
    "mod = importlib.util.module_from_spec(spec)\n"
    "spec.loader.exec_module(mod)\n"
    "marker, real = Path(sys.argv[2]), mod.lock\n"
    "def lock(fh):\n"
    "    marker.touch()\n"
    "    real(fh)\n"
    "mod.lock = lock\n"
    "sys.exit(mod.main(sys.argv[3:]))\n"
)
DEBT_TEXT = (
    "# Tech debt (engine)\n\n## Priority\n\n"
    f"- [ ] **TD-030**: thirty {DASH} Impact: b · Source: s · Created: 2026-11-01\n"
    f"- [ ] **TD-002**: two {DASH} Impact: b · Source: s · Created: 2026-11-01\n"
    "\n## Resolved\n"
    f"- [x] **TD-002**: closed {DASH} Resolved: 2026-11-02 10:00\n"
)
KOREAN_DEBT = (
    "# 기술 부채 (engine)\n\n## 우선순위\n\n### 묶음 G\n"
    f"- [ ] **TD-047**: 한 줄 {DASH} Impact: 묶음 G · 등급 ④ · Source: x.md #1 · Created: 2026-11-12\n"
    "\n### 묶음 없음\n"
    f"- [ ] **TD-049**: 다른 줄 {DASH} Impact: 묶음 없음 · Source: y.md · Created: 2026-11-12\n"
    "## Resolved\n"
    f"- [x] **TD-002**: 닫힘 {DASH} Resolved: 2026-11-12 19:10\n"
)
KOREAN_REGISTRY = (
    "# 보고서 등록부 (engine)\n\n| 보고서 이름 | 상태 | 한 줄 요약 |\n|---|---|---|\n"
    "| plan-a | Completed 2026-11-12 17:58 | 계획 |\n"
    "| exec-a | In progress | 실행 중 |\n"
)


def load():
    spec = importlib.util.spec_from_file_location("records_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def clock(*parts):
    return lambda: datetime(*parts)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.records = load()
        self.git("init", "-q", "-b", "main")
        self.put(self.repo / "a.txt", "a\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")

    def env(self):
        return dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8")

    def git(self, *args, repo=None):
        return subprocess.run(["git", *GIT_ID, "-C", str(repo or self.repo), *args], capture_output=True, text=True,
                              encoding="utf-8", env=self.env(), check=True).stdout.strip()

    @staticmethod
    def put(path: Path, text: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        return path

    def layer(self, body: str, repo=None):
        self.put((repo or self.repo) / ".claude" / "devenv.local.md", f"## paths\n{body}\n")

    def cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8",
                              env=self.env(), cwd=str(self.tmp), timeout=60)

    def call(self, *args, now=(2026, 11, 12, 18, 0)):
        """(exit code, stdout, stderr) of records.main in this process with a fixed clock."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.records.main([str(a) for a in args], clock=clock(*now))
        return code, out.getvalue(), err.getvalue()

    def init(self, repo=None, area="engine"):
        code, out, err = self.call("init", repo or self.repo, area)
        self.assertEqual(0, code, out + err)

    def read(self, rel: str, repo=None) -> str:
        with ((repo or self.repo) / rel).open("r", encoding="utf-8", newline="") as fh:
            return fh.read()

    def raw(self, path: Path) -> bytes:
        return path.read_bytes()


class InitTests(Case):
    def test_init_creates_the_empty_pair_and_never_overwrites(self):
        # No .claude folder yet: the closest existing folder is the toplevel itself, which is allowed.
        code, out, err = self.call("init", self.repo, "engine")
        self.assertEqual(0, code, out + err)
        self.assertEqual("# Report registry (engine)\n\n| Report | Status | Summary |\n|---|---|---|\n",
                         self.read(f"{AREA}/_registry.md"))
        self.assertEqual("# Tech debt (engine)\n\n## Priority\n\n## Resolved\n", self.read(f"{AREA}/_tech-debt.md"))
        self.assertIn(f"wrote: {AREA}/_registry.md (tracked)", out)
        self.assertIn(f"wrote: {AREA}/_tech-debt.md (tracked)", out)
        registry = self.repo / AREA / "_registry.md"
        self.put(registry, "kept\n")
        code, out, err = self.call("init", self.repo, "engine")
        self.assertEqual(0, code, out + err)
        self.assertIn(f"exists: {AREA}/_registry.md (not overwritten)", out)
        self.assertIn(f"exists: {AREA}/_tech-debt.md (not overwritten)", out)
        self.assertEqual(b"kept\n", self.raw(registry))

    def test_init_prints_the_union_lines(self):
        code, out, err = self.call("init", self.repo, "engine")
        self.assertEqual(0, code, out + err)
        self.assertIn(".claude/reports/*/_registry.md merge=union", out)
        self.assertIn(".claude/reports/*/_tech-debt.md merge=union", out)
        self.assertIn(f"git -C {self.repo} check-attr merge -- {AREA}/_registry.md", out)
        self.assertFalse((self.repo / ".gitattributes").exists(), "without the flag nothing is appended")

    def test_append_gitattributes_sets_union(self):
        code, out, err = self.call("init", self.repo, "engine", "--append-gitattributes")
        self.assertEqual(0, code, out + err)
        for name in ("_registry.md", "_tech-debt.md"):
            self.assertTrue(self.git("check-attr", "merge", "--", f"{AREA}/{name}").endswith(": merge: union"))
        self.assertTrue(self.git("check-attr", "merge", "--", ".claude/reports/other/_registry.md")
                        .endswith(": merge: union"), "one pattern covers every area")

    def test_append_gitattributes_twice_adds_nothing(self):
        attributes = self.put(self.repo / ".gitattributes",
                              "* text=auto eol=lf\n.claude/reports/*/_registry.md merge=union")
        code, out, err = self.call("init", self.repo, "engine", "--append-gitattributes")
        self.assertEqual(0, code, out + err)
        text = self.read(".gitattributes")
        self.assertEqual(1, text.count(".claude/reports/*/_registry.md merge=union"), text)
        self.assertEqual(1, text.count(".claude/reports/*/_tech-debt.md merge=union"), text)
        self.assertTrue(text.startswith("* text=auto eol=lf\n"), text)
        before = self.raw(attributes)
        code, out, err = self.call("init", self.repo, "engine", "--append-gitattributes")
        self.assertEqual(0, code, out + err)
        self.assertEqual(before, self.raw(attributes))

    def test_special_characters_are_shown_not_appended(self):
        for value in ("rec #1", "!rec", "rec*", "rec?", "rec[1]", "rec\\x"):
            with self.subTest(value=value):
                self.layer(f"records_root: {value}")
                attributes = self.repo / ".gitattributes"
                if attributes.exists():
                    attributes.unlink()
                code, out, err = self.call("init", self.repo, "engine", "--append-gitattributes")
                self.assertEqual(0, code, out + err)
                self.assertFalse(attributes.exists(), f"{value}: nothing is appended")
                self.assertIn("gitattributes: not appended", out)
                self.assertIn(f"{value}/*/_registry.md merge=union", out, "the lines are still shown")
                self.put(attributes, "* text=auto eol=lf\n")
                code, out, err = self.call("init", self.repo, "engine", "--append-gitattributes")
                self.assertEqual((0, b"* text=auto eol=lf\n"), (code, self.raw(attributes)), out + err)

    def test_ignored_records_skip_the_attributes(self):
        self.layer("records_root: .improve")
        self.put(self.repo / ".gitignore", ".improve/\n")
        code, out, err = self.call("init", self.repo, "engine", "--append-gitattributes")
        self.assertEqual(0, code, out + err)
        self.assertIn("gitattributes: not applicable (ignored by git)", out)
        self.assertIn("wrote: .improve/engine/_registry.md (ignored)", out)
        self.assertNotIn("merge=union", out)
        self.assertFalse((self.repo / ".gitattributes").exists())


    def test_append_gitattributes_exits_1_when_git_still_does_not_report_union(self):
        self.put(self.repo / ".claude" / "reports" / ".gitattributes", "* -merge\n")
        code, out, err = self.call("init", self.repo, "engine", "--append-gitattributes")
        self.assertEqual(1, code, out + err)
        self.assertIn("WARNING: git still does not report merge=union", out)
        self.assertIn("gitattributes: appended 2 line(s)", out, "the lines are appended before the check")
        self.assertIn(".claude/reports/*/_registry.md merge=union", self.read(".gitattributes"))
        self.assertEqual("", err, "exit 1 prints no records: line")


class AddTests(Case):
    def test_add_appends_one_row_with_the_minute(self):
        self.init()
        before = self.read(f"{AREA}/_registry.md")
        code, out, err = self.call("add", self.repo, "engine", "plan-a", "Completed", "plan done",
                                   now=(2026, 11, 12, 17, 58, 42))
        self.assertEqual(0, code, out + err)
        self.assertEqual(f"wrote: {AREA}/_registry.md (tracked)\n", out)
        self.assertEqual(before + "| plan-a | Completed 2026-11-12 17:58 | plan done |\n",
                         self.read(f"{AREA}/_registry.md"))
        code, out, err = self.call("add", self.repo, "engine", "plan-a", "Superseded", "by plan-b",
                                   now=(2026, 11, 12, 17, 59))
        self.assertEqual(0, code, out + err)
        self.assertTrue(self.read(f"{AREA}/_registry.md").endswith(
            "| plan-a | Completed 2026-11-12 17:58 | plan done |\n| plan-a | Superseded 2026-11-12 17:59 | by plan-b |\n"))

    def test_add_refuses_a_time_not_later(self):
        self.init()
        registry = self.repo / AREA / "_registry.md"
        with registry.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write("| plan-a | Completed 2026-11-12 17:58 | x |\n| old | Archived 2026-11-12 18:30 | y |\n"
                     "| plan-b | In progress | z |\n")
        before = self.raw(registry)
        for report, now in (("plan-a", (2026, 11, 12, 17, 58)), ("plan-a", (2026, 11, 12, 17, 50)),
                            ("old", (2026, 11, 12, 18, 29))):
            with self.subTest(report=report, now=now):
                code, out, err = self.call("add", self.repo, "engine", report, "Active", "again", now=now)
                self.assertEqual(6, code, out + err)
                self.assertIn("not later", err)
                self.assertEqual(before, self.raw(registry))
        code, out, err = self.call("add", self.repo, "engine", "plan-b", "Active", "a row without a time is skipped",
                                   now=(2026, 11, 12, 17, 0))
        self.assertEqual(0, code, out + err)
        code, out, err = self.call("add", self.repo, "engine", "plan-a", "Active", "a later minute",
                                   now=(2026, 11, 12, 17, 59))
        self.assertEqual(0, code, out + err)

    def test_add_refuses_a_pipe_or_line_break(self):
        self.init()
        registry = self.repo / AREA / "_registry.md"
        before = self.raw(registry)
        for args in (("a|b", "Active", "s"), ("a", "Active", "x|y"), ("a", "Active", "x\ny"), ("a\rb", "Active", "s"),
                     ("a", "Active", "x y"), ("", "Active", "s"), ("a", "Active", " "), ("a", "Done", "s")):
            with self.subTest(args=args):
                code, out, err = self.call("add", self.repo, "engine", *args)
                self.assertEqual(2, code, out + err)
                self.assertEqual(before, self.raw(registry))

    def test_add_without_the_pair_exits_5(self):
        code, out, err = self.call("add", self.repo, "engine", "a", "Active", "s")
        self.assertEqual(5, code, out + err)
        self.assertFalse((self.repo / ".claude").exists(), "nothing is made")
        self.put(self.repo / AREA / "_registry.md", "# Report registry (engine)\n")
        code, out, err = self.call("add", self.repo, "engine", "a", "Active", "s")
        self.assertEqual(5, code, out + err)
        self.assertEqual("# Report registry (engine)\n", self.read(f"{AREA}/_registry.md"))


class FailedRecloseTests(Case):
    """dispatchfix fix pass 2: a Completed row waits while the closed marker of a sealed order is undone (a later
    close began and did not pass); the marker and the seal are written here as dispatch close leaves them."""

    def setUp(self):
        super().setUp()
        self.layer("records_root: .improve")
        self.init()
        self.seals = self.repo / ".improve" / "state" / "dispatch-seal"

    def add(self, status="Completed", report="demo"):
        code, out, err = self.call("add", self.repo, "engine", report, status, "x")
        return code, err

    def sealed(self, name, undone=False, **keys):
        """An order `name` sealed for the area and closed, its marker undone by a later close with `undone`."""
        self.put(self.seals / f"{name}.json", json.dumps({"area": str(self.repo / ".improve" / "engine")}))
        keys = dict(keys, undone="2026-01-01T00:00:00Z") if undone else keys
        self.put(self.seals / f"{name}.closed", json.dumps({"order": name, **keys}))

    def held(self, report, name):
        code, err = self.add(report=report)
        self.assertEqual((6, f"records: {report}: the last closing check of {name} did not pass after its closed "
                             f"marker was written; fix what it named and close it again (Active and Superseded rows "
                             f"are taken)\n"), (code, err))

    def test_an_undone_marker_holds_the_completed_row_only(self):
        self.sealed("demo", undone=True)
        self.held("demo", "demo")
        self.assertEqual(0, self.add("Active", "demo-order")[0])
        self.sealed("demo")
        self.put(self.seals / "demo.close-fail", "x\n")  # the failed close record is not read here
        self.assertEqual((0, ""), self.add())

    def test_an_abandoned_order_keeps_its_own_reason(self):
        self.sealed("demo", undone=True, abandoned=True)
        self.assertIn("write its row as Superseded", self.add()[1])

    def test_an_order_whose_own_name_ends_in_order_is_found(self):  # fix pass 1, F2
        self.sealed("purchase-order", undone=True)
        for report in ("purchase-order", "`purchase-order`", "purchase-order-order", "purchase-order-order.md"):
            with self.subTest(report=report):
                self.held(report, "purchase-order")
        (self.seals / "purchase-order.closed").unlink()
        self.assertIn("the order purchase-order is sealed and has no closed marker",
                      self.add(report="purchase-order")[1])
        self.sealed("purchase-order")
        self.assertEqual((0, ""), self.add(report="purchase-order"))

    def test_an_order_whose_own_name_ends_in_md_is_found(self):  # fix pass 2, G5 (i)
        self.sealed("purchase.md", undone=True)
        for report in ("purchase.md", "`purchase.md`", "purchase.md-order", "purchase.md-order.md"):
            with self.subTest(report=report):
                self.held(report, "purchase.md")
        (self.seals / "purchase.md.closed").unlink()
        for report in ("purchase.md", "purchase.md-order.md"):
            with self.subTest(report=report, marker=False):
                self.assertIn("the order purchase.md is sealed and has no closed marker", self.add(report=report)[1])
        self.sealed("purchase.md")
        self.assertEqual((0, ""), self.add(report="purchase.md"))
        self.assertEqual((0, ""), self.add(report="purchase.md-order.md"))

    def test_a_report_that_names_two_sealed_orders_waits_for_both(self):  # fix pass 1, F2
        self.sealed("purchase")
        self.sealed("purchase-order", undone=True)
        self.held("purchase-order", "purchase-order")
        self.assertEqual((0, ""), self.add(report="purchase"))
        self.sealed("purchase", undone=True)
        self.sealed("purchase-order")
        self.held("purchase-order", "purchase")
        self.sealed("purchase")
        self.assertEqual((0, ""), self.add(report="purchase-order"))

    def test_an_order_file_name_alone_reads_as_before(self):  # fix pass 1, F2: only `purchase` is sealed
        self.sealed("purchase", undone=True)
        for report in ("purchase", "purchase-order", "purchase-order.md"):
            with self.subTest(report=report):
                self.held(report, "purchase")
        self.sealed("purchase")
        self.assertEqual((0, ""), self.add(report="purchase-order"))


class DebtTests(Case):
    def test_debt_numbers_after_the_highest(self):
        self.init()
        self.put(self.repo / AREA / "_tech-debt.md", DEBT_TEXT)
        code, out, err = self.call("debt", self.repo, "engine", "new item", "--impact", "bundle B",
                                   "--source", "plan.md #3", now=(2026, 11, 12, 18, 5))
        self.assertEqual(0, code, out + err)
        self.assertIn("TD-031", out)
        lines = self.read(f"{AREA}/_tech-debt.md").splitlines()
        new = f"- [ ] **TD-031**: new item {DASH} Impact: bundle B · Source: plan.md #3 · Created: 2026-11-12"
        at = lines.index("## Resolved")
        self.assertEqual(new, lines[at - 2], "the last item before the blank line that leads `## Resolved`")
        self.assertEqual("", lines[at - 1])
        self.assertEqual(DEBT_TEXT.splitlines(), lines[:at - 2] + lines[at - 1:], "nothing else changes")
        for field in ("text", "impact", "source"):
            with self.subTest(field=field):
                values = {"text": "t", "impact": "i", "source": "s", field: "two\nlines"}
                code, out, err = self.call("debt", self.repo, "engine", values["text"], "--impact", values["impact"],
                                           "--source", values["source"])
                self.assertEqual(2, code, out + err)
        self.put(self.repo / AREA / "_tech-debt.md", "# Tech debt (engine)\n\n## Priority\n")
        code, out, err = self.call("debt", self.repo, "engine", "t", "--impact", "i", "--source", "s")
        self.assertEqual(5, code, out + err)

    def test_debt_in_a_linked_worktree_writes_td_new(self):
        tree = self.tmp / "tree"
        self.git("worktree", "add", "-q", str(tree), "-b", "side")
        self.init(repo=tree)
        self.put(tree / AREA / "_tech-debt.md", DEBT_TEXT)
        code, out, err = self.call("debt", tree, "engine", "from a branch", "--impact", "i", "--source", "s")
        self.assertEqual(0, code, out + err)
        text = self.read(f"{AREA}/_tech-debt.md", repo=tree)
        self.assertIn(f"- [ ] **TD-NEW**: from a branch {DASH} Impact: i", text)
        self.assertNotIn("TD-031", text)
        self.assertFalse((self.repo / AREA).exists(), "the records of a worktree stay in that worktree")
        code, out, err = self.call("resolve", tree, "engine", "TD-NEW", "closed")
        self.assertEqual(2, code, out + err)

    def test_resolve_appends_under_resolved_and_refuses_twice(self):
        self.init()
        path = self.repo / AREA / "_tech-debt.md"
        self.put(path, DEBT_TEXT)
        code, out, err = self.call("resolve", self.repo, "engine", "TD-030", "done in a2", now=(2026, 11, 12, 18, 7))
        self.assertEqual(0, code, out + err)
        text = self.read(f"{AREA}/_tech-debt.md")
        self.assertEqual(DEBT_TEXT + f"- [x] **TD-030**: done in a2 {DASH} Resolved: 2026-11-12 18:07\n", text)
        before = self.raw(path)
        for td in ("TD-030", "TD-002", "TD-099"):
            with self.subTest(td=td):
                code, out, err = self.call("resolve", self.repo, "engine", td, "again")
                self.assertEqual(6, code, out + err)
                self.assertEqual(before, self.raw(path))
        for td in ("TD-NEW", "30", "td-030"):
            with self.subTest(td=td):
                self.assertEqual(2, self.call("resolve", self.repo, "engine", td, "x")[0])

    def test_a_korean_headed_file_is_handled(self):
        self.init()
        debt = self.put(self.repo / AREA / "_tech-debt.md", KOREAN_DEBT)
        registry = self.put(self.repo / AREA / "_registry.md", KOREAN_REGISTRY)
        code, out, err = self.call("debt", self.repo, "engine", "새 줄", "--impact", "묶음 A", "--source", "a.md",
                                   now=(2026, 11, 13, 9, 0))
        self.assertEqual(0, code, out + err)
        lines = self.read(f"{AREA}/_tech-debt.md").splitlines()
        at = lines.index("## Resolved")
        self.assertEqual(f"- [ ] **TD-050**: 새 줄 {DASH} Impact: 묶음 A · Source: a.md · Created: 2026-11-13",
                         lines[at - 1])
        code, out, err = self.call("resolve", self.repo, "engine", "TD-047", "고침", now=(2026, 11, 13, 9, 1))
        self.assertEqual(0, code, out + err)
        self.assertTrue(self.read(f"{AREA}/_tech-debt.md").endswith(
            f"- [x] **TD-002**: 닫힘 {DASH} Resolved: 2026-11-12 19:10\n"
            f"- [x] **TD-047**: 고침 {DASH} Resolved: 2026-11-13 09:01\n"))
        code, out, err = self.call("add", self.repo, "engine", "exec-a", "Completed", "끝", now=(2026, 11, 13, 9, 2))
        self.assertEqual(0, code, out + err)
        self.assertEqual(KOREAN_REGISTRY + "| exec-a | Completed 2026-11-13 09:02 | 끝 |\n", self.read(f"{AREA}/_registry.md"))
        self.assertEqual(6, self.call("add", self.repo, "engine", "plan-a", "Active", "x", now=(2026, 11, 12, 17, 58))[0])
        self.assertTrue(debt.is_file() and registry.is_file())


class CheckTests(Case):
    def test_check_area_and_row(self):
        self.assertEqual(5, self.call("check", self.repo, "engine")[0])
        self.init()
        self.assertEqual((0, ""), self.call("check", self.repo, "engine")[:2])
        self.assertEqual(6, self.call("check", self.repo, "engine", "--row", "plan-a")[0])
        self.assertEqual(0, self.call("add", self.repo, "engine", "plan-a", "Active", "s")[0])
        self.assertEqual(0, self.call("check", self.repo, "engine", "--row", "plan-a")[0])
        self.assertEqual(6, self.call("check", self.repo, "engine", "--row", "plan")[0], "the whole first cell")
        (self.repo / AREA / "_tech-debt.md").unlink()
        self.assertEqual(5, self.call("check", self.repo, "engine")[0])
        self.assertEqual(2, self.call("check", self.repo, "Engine")[0], "an area is a lower-case name")


class PathsTests(Case):
    def test_bad_records_root_exits_3(self):
        for value in (".claude/agents", ".Claude/Rules/x", ".git/r", "scratch/records", "/abs"):
            with self.subTest(value=value):
                self.layer(f"records_root: {value}")
                code, out, err = self.call("init", self.repo, "engine")
                self.assertEqual(3, code, out + err)
                self.assertIn("records_root", err)
                self.assertFalse((self.repo / value.lstrip("/")).exists(), "nothing is made")

    def test_an_area_overlapping_the_state_folder_exits_2(self):
        self.layer("records_root: .improve")
        for area in ("state", "State"):
            with self.subTest(area=area):
                code, out, err = self.call("init", self.repo, area)
                self.assertEqual(2, code, out + err)
                self.assertFalse((self.repo / ".improve").exists())
        self.layer("improve_root: work\nrecords_root: Work")
        code, out, err = self.call("init", self.repo, "state")
        self.assertEqual(2, code, out + err)
        self.layer("records_root: .improve")
        self.assertEqual(0, self.call("init", self.repo, "engine")[0], "the rest of improve_root is allowed")

    def test_a_link_out_of_the_toplevel_exits_3(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude" / "reports").symlink_to(outside, target_is_directory=True)
        code, out, err = self.call("init", self.repo, "engine")
        self.assertEqual(3, code, out + err)
        self.assertEqual([], list(outside.iterdir()), "nothing is written through the link")
        (self.repo / ".claude" / "reports").unlink()
        (self.repo / ".claude" / "reports").symlink_to(self.repo / ".git", target_is_directory=True)
        self.assertEqual(3, self.call("init", self.repo, "engine")[0], "a link into .git")
        self.assertFalse((self.repo / ".git" / "engine").exists())
        (self.repo / ".claude" / "reports").unlink()
        self.init()
        registry = self.repo / AREA / "_registry.md"
        target = self.put(outside / "registry.md", "outside\n")
        registry.unlink()
        registry.symlink_to(target)
        code, out, err = self.call("add", self.repo, "engine", "a", "Active", "s")
        self.assertEqual(3, code, out + err)
        self.assertEqual(b"outside\n", self.raw(target))


    def test_a_record_file_that_is_a_link_exits_5(self):
        # The link stays inside the toplevel, so only the check after the lock catches it.
        self.init()
        victim = self.repo / "a.txt"
        notes = self.put(self.repo / "notes.md", DEBT_TEXT)
        registry, debt = self.repo / AREA / "_registry.md", self.repo / AREA / "_tech-debt.md"
        registry.unlink()
        registry.symlink_to(victim)
        debt.unlink()
        debt.symlink_to(notes)
        code, out, err = self.call("add", self.repo, "engine", "a", "Active", "s")
        self.assertEqual(5, code, out + err)
        self.assertIn("link", err)
        self.assertEqual(b"a\n", self.raw(victim), "nothing is written through the link")
        for args in (("debt", "t", "--impact", "i", "--source", "s"), ("resolve", "TD-030", "x")):
            with self.subTest(command=args[0]):
                code, out, err = self.call(args[0], self.repo, "engine", *args[1:])
                self.assertEqual(5, code, out + err)
                self.assertTrue(debt.is_symlink(), "the link is not replaced")
                self.assertEqual(DEBT_TEXT, self.read("notes.md"))

    def test_a_link_into_a_folder_records_may_not_use_exits_3(self):
        (self.repo / ".claude" / "agents").mkdir(parents=True)
        (self.repo / ".claude" / "reports").symlink_to("agents", target_is_directory=True)
        code, out, err = self.call("init", self.repo, "engine")
        self.assertEqual(3, code, out + err)
        self.assertIn(".claude", err)
        self.assertEqual([], list((self.repo / ".claude" / "agents").iterdir()), "nothing is made in agents")
        self.layer("records_root: .improve")
        (self.repo / ".improve" / "state").mkdir(parents=True)
        (self.repo / ".improve" / "engine").symlink_to("state", target_is_directory=True)
        code, out, err = self.call("init", self.repo, "engine")
        self.assertEqual(3, code, out + err)
        self.assertIn("state", err)
        self.assertEqual([], list((self.repo / ".improve" / "state").iterdir()), "nothing is made in the state folder")

    def test_a_dir_inside_dot_git_exits_3(self):
        code, out, err = self.call("init", self.repo / ".git", "engine")
        self.assertEqual(3, code, out + err)
        self.assertIn(".git", err)
        self.assertEqual([], list((self.repo / ".git").rglob("_registry.md")), "nothing is made in .git")

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "root writes into a read-only folder")
    def test_an_os_error_while_writing_exits_5_without_a_traceback(self):
        self.init()
        self.put(self.repo / AREA / "_tech-debt.md", DEBT_TEXT)
        folder = self.repo / AREA
        os.chmod(folder, 0o555)
        self.addCleanup(os.chmod, folder, 0o755)
        for args in (("debt", "t", "--impact", "i", "--source", "s"), ("resolve", "TD-030", "x")):
            with self.subTest(command=args[0]):
                proc = self.cli(args[0], str(self.repo), "engine", *args[1:])
                self.assertEqual(5, proc.returncode, proc.stdout + proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertTrue(proc.stderr.startswith("records: "), proc.stderr)
                self.assertEqual(DEBT_TEXT, self.read(f"{AREA}/_tech-debt.md"))


@unittest.skipIf(fcntl is None, "no file lock on this platform")
class ConcurrencyTests(Case):
    """The test holds the file lock itself, so the command must wait and then work on the content the holder left."""

    def start(self, *args):
        """The command, started with the SPY wrapper; returns once it has opened the file and called `lock`."""
        marker = self.tmp / "at-lock"
        self.assertFalse(marker.exists())
        proc = subprocess.Popen([sys.executable, "-c", SPY, str(SCRIPT), str(marker), *args], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, encoding="utf-8", env=self.env(), cwd=str(self.tmp))
        deadline = time.monotonic() + 60
        while not marker.exists():
            if proc.poll() is not None or time.monotonic() > deadline:
                out, err = self.finish(proc)
                self.fail(f"the command never reached the lock (exit {proc.returncode}): {out}{err}")
            time.sleep(0.02)
        return proc

    def finish(self, proc):
        try:
            return proc.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise

    def test_debt_waits_for_the_lock_and_numbers_from_the_new_content(self):
        self.init()
        path = self.put(self.repo / AREA / "_tech-debt.md", DEBT_TEXT)
        with path.open("a+", encoding="utf-8", newline="\n") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            proc = self.start("debt", str(self.repo), "engine", "late", "--impact", "i", "--source", "s")
            try:
                time.sleep(WAIT)
                self.assertIsNone(proc.poll(), "debt runs while another writer holds the lock")
                forty = f"- [ ] **TD-040**: forty {DASH} Impact: i · Source: s · Created: 2026-11-12\n"
                replacement = self.put(path.with_name("held.tmp"), DEBT_TEXT.replace("\n## Resolved", forty + "\n## Resolved"))
                os.replace(replacement, path)
            finally:
                fcntl.flock(held, fcntl.LOCK_UN)
        out, err = self.finish(proc)
        self.assertEqual(0, proc.returncode, out + err)
        text = self.read(f"{AREA}/_tech-debt.md")
        self.assertIn("**TD-040**: forty", text, "the holder's line is kept")
        self.assertIn("**TD-041**: late", text, "numbered from the content the holder left")

    def test_add_waits_for_the_lock_and_compares_with_the_new_row(self):
        self.init()
        path = self.repo / AREA / "_registry.md"
        with path.open("a+", encoding="utf-8", newline="\n") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            proc = self.start("add", str(self.repo), "engine", "x", "Active", "now")
            try:
                time.sleep(WAIT)
                self.assertIsNone(proc.poll(), "add runs while another writer holds the lock")
                held.write("| x | Completed 2099-01-01 00:00 | later |\n")
                held.flush()
            finally:
                fcntl.flock(held, fcntl.LOCK_UN)
        out, err = self.finish(proc)
        self.assertEqual(6, proc.returncode, out + err)
        rows = [ln for ln in self.read(f"{AREA}/_registry.md").splitlines() if ln.startswith("| x |")]
        self.assertEqual(["| x | Completed 2099-01-01 00:00 | later |"], rows)


WROTE = f"wrote: {AREA}/_registry.md (tracked)\n"


def item(number: int, impact: str, mark: str = " ") -> str:
    return (f"- [{mark}] **TD-{number:03d}**: item {DASH} Impact: {impact} · Source: s · "
            f"Created: 2026-11-01\n")


class DebtLineCase(Case):
    def setUp(self):
        super().setUp()
        self.init()

    def debts(self, *lines, repo=None):
        self.put((repo or self.repo) / AREA / "_tech-debt.md",
                 "# Tech debt (engine)\n\n## Priority\n\n" + "".join(lines) + "\n## Resolved\n")

    def order(self, name: str, body: str = "nothing named\n", repo=None):
        self.put((repo or self.repo) / AREA / f"{name}-order.md", f"# order {name}\n\n{body}")

    def row(self, report: str, status: str = "Completed", repo=None):
        code, out, err = self.call("add", repo or self.repo, "engine", report, status, "done")
        self.assertEqual((0, ""), (code, err), out)
        return out

    def command(self, repo=None) -> str:
        return (f"{shlex.quote(sys.executable)} ~/.claude/scripts/devenv_engine.py records resolve "
                f"{shlex.quote(str(repo or self.repo))} engine TD-NNN '<commit>'")

    def line(self, what: str, repo=None) -> str:
        return f"next: open debt: {what}; for each one this unit fixed, run {self.command(repo)}\n"


class DebtLineTests(DebtLineCase):
    def test_S2_a_completed_row_names_the_open_debt_of_its_order(self):
        self.debts(item(1, "medium"))
        self.order("plan-a", "Fix TD-001 here.\n")
        out = self.row("plan-a")
        self.assertEqual(WROTE + self.line("named by the order TD-001"), out)
        parts = shlex.split(out.split("; for each one this unit fixed, run ")[1])
        self.assertEqual(["~/.claude/scripts/devenv_engine.py", "records"], parts[1:3])
        argv = [{"TD-NNN": "TD-001", "<commit>": "abc123"}.get(p, p) for p in parts[3:]]
        proc = subprocess.run([parts[0], str(SCRIPT), *argv], capture_output=True, text=True, encoding="utf-8",
                              env=self.env(), cwd=str(self.tmp), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("- [x] **TD-001**: abc123", self.read(f"{AREA}/_tech-debt.md"))

    def test_S2b_a_number_followed_by_a_particle_is_read(self):
        self.debts(item(1, "medium"))
        self.order("plan-a", "TD-001은 닫고 간다.\n")
        self.assertEqual(WROTE + self.line("named by the order TD-001"), self.row("plan-a"))

    def test_S4_a_superseded_row_names_it_too(self):
        self.debts(item(1, "medium"))
        self.order("plan-a", "Fix TD-001 here.\n")
        self.assertEqual(WROTE + self.line("named by the order TD-001"), self.row("plan-a-order.md", "Superseded"))

    def test_S6_an_open_high_item_the_order_does_not_name(self):
        self.debts(item(3, "high (guard)"), item(4, "medium"), item(5, "low"))
        self.order("plan-a")
        self.assertEqual(WROTE + self.line("high TD-003"), self.row("plan-a"))

    def test_S11_eight_numbers_are_named_and_the_rest_counted(self):
        self.debts(*(item(n, "high") for n in range(1, 12)))
        self.order("plan-a")
        shown = ", ".join(f"TD-{n:03d}" for n in range(1, 9))
        self.assertEqual(WROTE + self.line(f"high {shown} and 3 more"), self.row("plan-a"))

    def test_S12_a_debt_file_that_cannot_be_read_is_one_line_and_exit_0(self):
        self.order("plan-a", "Fix TD-001 here.\n")
        (self.repo / AREA / "_tech-debt.md").write_bytes(b"\xff\n")
        code, out, err = self.call("add", self.repo, "engine", "plan-a", "Completed", "done")
        self.assertEqual((0, ""), (code, err), out)
        self.assertEqual(WROTE + "next: the open debt cannot be read (UnicodeDecodeError)\n", out)
        self.assertIn("| plan-a | Completed", self.read(f"{AREA}/_registry.md"))

    @unittest.skipUnless(hasattr(sys, "get_int_max_str_digits"), "int() of this Python takes any number of digits")
    def test_a_number_too_long_to_read_is_one_line_and_exit_0(self):
        self.order("plan-a", "TD-" + "9" * 5000 + "\n")
        proc = self.cli("add", str(self.repo), "engine", "plan-a", "Completed", "done")
        self.assertEqual((0, ""), (proc.returncode, proc.stderr), proc.stdout)
        self.assertEqual(WROTE + "next: the open debt cannot be read (ValueError)\n", proc.stdout)

    def test_P1_a_report_that_is_no_order_gets_no_line(self):
        self.debts(item(1, "high"))
        self.order("plan-a", "Fix TD-001 here.\n")
        self.assertEqual(WROTE, self.row("report-a"))

    def test_P3_an_active_row_gets_no_line(self):
        self.debts(item(1, "high"))
        self.order("plan-a", "Fix TD-001 here.\n")
        self.assertEqual(WROTE, self.row("plan-a", "Active"))

    def test_P5_a_resolved_number_and_an_unnamed_low_item_get_no_line(self):
        self.debts(item(1, "high"), item(2, "low"), item(3, "medium"))
        self.order("plan-a", "Fix TD-001 here.\n")
        self.assertEqual(0, self.call("resolve", self.repo, "engine", "TD-001", "abc")[0])
        self.assertIn("- [ ] **TD-001**", self.read(f"{AREA}/_tech-debt.md"), "resolve leaves the open line")
        self.assertEqual(WROTE, self.row("plan-a"))

    def test_P7_findings_left_in_the_last_round_are_not_announced(self):
        self.debts()
        self.order("plan-a")
        self.put(self.repo / ".improve" / "state" / "review-rounds.tsv",
                 f"plan-a\t1\t0\t3\t4\t{'0' * 64}\t2026-11-12T00:00:00Z\treview-archive/plan-a.md\n")
        self.assertEqual(WROTE, self.row("plan-a"))

    def test_P13_a_sealed_order_without_a_marker_is_refused_as_before(self):
        self.debts(item(1, "high"))
        self.order("plan-a", "Fix TD-001 here.\n")
        self.put(self.repo / ".improve" / "state" / "dispatch-seal" / "plan-a.json",
                 json.dumps({"order": "plan-a", "area": str(self.repo / AREA), "entries": [{}]}))
        code, out, err = self.call("add", self.repo, "engine", "plan-a", "Completed", "done")
        self.assertEqual((6, ""), (code, out), err)
        self.assertEqual("records: plan-a: the order plan-a is sealed and has no closed marker; run dispatch close "
                         "on it first (Active and Superseded rows are taken)\n", err)

    def test_P16_a_linked_worktree_reads_only_its_own_orders_and_debt(self):
        self.debts(item(900, "high"))
        self.order("plan-a", "Fix TD-900 here.\n")
        linked = self.tmp / "linked"
        self.git("worktree", "add", "-q", "-b", "side", str(linked))
        self.init(repo=linked)
        self.order("plan-a", repo=linked)
        self.assertEqual(WROTE, self.row("plan-a", repo=linked))


class UnitsTests(Case):
    """Seals, closed markers, merge records and ledger rows are written as dispatch_check and review_rounds write
    them; only the keys `records units` reads are filled."""

    HOUR = 3_600_000_000_000

    def setUp(self):
        super().setUp()
        self.init()
        self.seals = self.repo / ".improve" / "state" / "dispatch-seal"
        self.seals.mkdir(parents=True)

    @staticmethod
    def text(grade: str, stage: str = "구현", above: str = "", below: str = "") -> str:
        return f"# 발주: x\n\n영역: engine · 등급: {grade} · 단계: {stage}\n{above}\n## 맥락\n{below}\n"

    def unit(self, name: str, grade: str = "③", order: int = 1, paths=None, texts=None, marker=None,
             hours: float = 1.0, area=None):
        """A closed order: one seal entry per text of `texts`, its marker `order` hours after its first entry's day."""
        made = order * 1000 * self.HOUR
        folder = area or self.repo / AREA
        entries = [{"made_ns": made + i * self.HOUR // 10, "texts": {str(folder / f"{name}-order.md"): text}}
                   for i, text in enumerate(texts or [self.text(grade)])]
        self.put(self.seals / f"{name}.json", json.dumps({"order": name, "area": str(folder), "entries": entries}))
        data = marker if marker is not None else {"order": name, "first_closed": made + int(hours * self.HOUR)}
        self.put(self.seals / f"{name}.closed", json.dumps(data))
        if paths:
            record = json.dumps({"order": name, "area": str(folder), "branch": "fix/x", "into": "main",
                                 "tree": str(self.repo), "common": str(self.repo / ".git"), "tip": "a" * 40,
                                 "base": "b" * 40, "merge": "c" * 40, "paths": paths, "made_ns": made}).encode("utf-8")
            done = json.dumps({"done": hashlib.sha256(record).hexdigest()}).encode("ascii")
            with (self.seals / "merges.jsonl").open("ab") as fh:
                fh.write(record + b"\n" + done + b"\n")

    def rounds(self, key: str, *found):
        with (self.seals.parent / "review-rounds.tsv").open("a", encoding="utf-8", newline="\n") as fh:
            for n, (h, m, low) in enumerate(found, 1):
                fh.write(f"{key}\t{n}\t{h}\t{m}\t{low}\t{'0' * 64}\t2026-11-12T00:00:00Z\treview-archive/x.md\n")

    def units(self, *more, repo=None):
        code, out, err = self.call("units", repo or self.repo, "engine", *more)
        self.assertEqual((0, ""), (code, err), out)
        return out.splitlines()

    def test_S14_one_line_per_unit_and_grade_and_one_of_what_is_not_listed(self):
        two = ["scripts/a.py", "scripts/b.py"]
        self.unit("u-same", "③", 1, two, hours=2.1)
        self.rounds("u-same-goal", (1, 2, 0), (0, 1, 1))
        self.rounds("u-same", (0, 3, 4))
        self.rounds("u-same-judge", (2, 1, 1), (0, 0, 0))
        self.unit("u-over", "④", 2, two)
        self.unit("u-under", "②", 3, two)
        self.unit("u-lowered", "②", 4, two, texts=[self.text("②"), self.text("②", above="등급 내림: a reason\n")])
        self.unit("u-nomerge", "①", 5)
        self.unit("u-dropped", "③", 6, marker={"order": "u-dropped", "abandoned": True})
        self.unit("u-look", "③", 7, texts=[self.text("③", stage="탐색")])
        self.unit("u-other", "③", 8, two, area=self.repo / ".claude" / "reports" / "other")
        self.put(self.seals / "u-broken.closed", "{")
        grades = [
            "① 1 unit: same 0 over 0 under 0 lowered 0 unknown 1; units with H: goal 0 of 0, review 0 of 0, "
            "judge 0 of 0",
            "② 2 units: same 0 over 0 under 1 lowered 1 unknown 0; units with H: goal 0 of 0, review 0 of 0, "
            "judge 0 of 0",
            "③ 1 unit: same 1 over 0 under 0 lowered 0 unknown 0; units with H: goal 1 of 1, review 0 of 1, "
            "judge 1 of 1",
            "④ 1 unit: same 0 over 1 under 0 lowered 0 unknown 0; units with H: goal 0 of 0, review 0 of 0, "
            "judge 0 of 0",
            "not listed: 1 abandoned, 0 undone, 1 not read",
        ]
        none = " goal H - review H - judge H -"
        lines = [
            "u-same ③ changed ③ same 2.1h goal H 1>0 review H 0 judge H 2>0 review left M 3 L 4",
            "u-over ④ changed ③ over 1.0h" + none,
            "u-under ② changed ③ under 1.0h" + none,
            "u-lowered ② changed ③ lowered 1.0h" + none,
            "u-nomerge ① changed - unknown 1.0h" + none,
        ]
        self.assertEqual(lines + grades, self.units())
        self.assertEqual(lines[-1:] + grades, self.units("--last", "1"), "--last cuts the unit lines only")
        code, out, err = self.call("units", self.repo, "engine", "--last", "0")
        self.assertEqual((2, ""), (code, out), err)

    def test_S15_a_broken_ledger_line_exits_5_with_one_line(self):
        self.unit("u-same")
        self.put(self.seals.parent / "review-rounds.tsv", "broken\n")
        code, out, err = self.call("units", self.repo, "engine")
        self.assertEqual((5, ""), (code, out), err)
        self.assertTrue(err.startswith("records: ledger line 1 does not parse"), err)
        self.assertEqual(1, len(err.splitlines()), err)

    def test_grade_gates_count_and_a_broken_section_leaves_the_changed_grade_unknown(self):
        self.unit("u-gate", "④", paths=["hooks/x.py"])
        layer = self.repo / ".claude" / "devenv.local.md"
        self.put(layer, "## grade-gates\ngate: hooks/**\n")
        self.assertTrue(self.units()[0].startswith("u-gate ④ changed ④ same "), self.units())
        self.put(layer, "## grade-gates\n- gate: hooks/**\n")
        lines = self.units()
        self.assertTrue(lines[0].startswith("u-gate ④ changed - unknown "), lines)
        said = [ln for ln in lines if ln.startswith("grade-gates not read: ")]
        self.assertEqual(1, len(said), lines)

    def test_a_lowered_line_counts_only_above_the_first_section(self):
        self.unit("u-quoted", "②", paths=["a.py", "b.py"],
                  texts=[self.text("②", below="등급 내림: quoted in the body\n")])
        self.assertTrue(self.units()[0].startswith("u-quoted ② changed ③ under "), self.units())

    def test_an_undone_marker_is_only_counted(self):
        self.unit("u-undone", marker={"order": "u-undone", "first_closed": 1, "undone": "2026-11-12T00:00:00Z"})
        self.assertEqual(["not listed: 0 abandoned, 1 undone, 0 not read"], self.units())

    def test_a_field_after_the_stage_does_not_drop_the_unit(self):
        self.unit("u-field", texts=[self.text("③", stage="구현 · 역할: executor")])
        lines = self.units()
        self.assertTrue(lines[0].startswith("u-field ③ changed - unknown "), lines)

    def test_a_marker_that_names_another_order_is_not_read(self):
        self.unit("u-named", marker={"order": "zz", "first_closed": 5})
        self.assertEqual(["not listed: 0 abandoned, 0 undone, 1 not read"], self.units())

    def test_a_seal_whose_area_is_no_text_is_not_read(self):
        self.unit("u-noarea")
        seal = self.seals / "u-noarea.json"
        data = json.loads(seal.read_text(encoding="utf-8"))
        data["area"] = None
        self.put(seal, json.dumps(data))
        self.assertEqual(["not listed: 0 abandoned, 0 undone, 1 not read"], self.units())

    def test_a_linked_worktree_compares_with_the_main_tree_and_needs_the_area_folder(self):
        self.unit("u-same")
        linked = self.tmp / "linked"
        self.git("worktree", "add", "-q", "-b", "side", str(linked))
        code, out, err = self.call("units", linked, "engine")
        self.assertEqual((5, "", f"records: no area folder: {AREA}\n"), (code, out, err))
        self.init(repo=linked)
        self.assertTrue(self.units(repo=linked)[0].startswith("u-same ③ "), self.units(repo=linked))


if __name__ == "__main__":
    unittest.main()
