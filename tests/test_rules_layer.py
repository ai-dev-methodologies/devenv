"""Tests for scripts/rules_layer.py (rule layers: engine defaults -> user layer -> project layer).

Every test uses a temporary HOME and temporary repositories, so real rules files are never read.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "rules_layer.py"
HANDOFF_STATE = ROOT / "scripts" / "handoff_state.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "state"
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
OUTSIDE = "WARNING: rules file section outside override points:"
NEW = ".claude/devenv.local.md"
LEGACY = ".claude/handoff-rules.local.md"
BOTH_PROJECT = ("WARNING: both .claude/devenv.local.md and .claude/handoff-rules.local.md exist; "
                "using devenv.local.md")
BOTH_USER = ("WARNING: both ~/.claude/devenv.local.md and ~/.claude/handoff-rules.local.md exist; "
             "using devenv.local.md")
CYCLE = ("plan-lane", "approval-points", "critic-lanes", "external-critic", "judge-conditions",
         "review-rounds", "grading", "ledger", "dispatch-check", "priority-queue", "lane-ledger",
         "limits", "naming", "adapters")


def load():
    spec = importlib.util.spec_from_file_location("rules_layer_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude" / "handoffs").mkdir(parents=True)
        self.repo = self.tmp / "proj"
        self.repo.mkdir()
        self.rl = load()
        self.state_script = HANDOFF_STATE

    def use_scripts_without_budget(self):
        """Run a copy of scripts/ without context_budget*.py, so two runs print no budget line with its clock."""
        folder = self.tmp / "engine-scripts"
        folder.mkdir()
        for path in (ROOT / "scripts").glob("*.py"):
            if not path.name.startswith("context_budget"):
                (folder / path.name).write_bytes(path.read_bytes())
        self.state_script = folder / "handoff_state.py"

    def env(self):
        env = {k: v for k, v in os.environ.items() if k not in (
            "HANDOFF_CHECKER", "HANDOFF_LOG", "CLAUDE_CODE_SESSION_ID", "HANDOFF_CALLER")}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8",
                   HANDOFF_LOG=str(self.tmp / "runs.jsonl"))
        return env

    def git(self, *args, repo=None):
        return subprocess.run(["git", *GIT_ID, "-C", str(repo or self.repo), *args], capture_output=True,
                              text=True, encoding="utf-8", env=self.env(), check=True).stdout.strip()

    def init_repo(self, exclude_claude=True):
        self.git("init", "-q", "-b", "main")
        (self.repo / "a.txt").write_bytes(b"a\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        if exclude_claude:  # rules files stay out of `status:` so two runs can be compared byte for byte
            with (self.repo / ".git" / "info" / "exclude").open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(".claude/\n")

    def put(self, path: Path, text: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def run_state(self, cwd=None):
        return subprocess.run([sys.executable, str(self.state_script), str(cwd or self.repo)], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", env=self.env(), cwd=str(self.tmp))

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=self.env(), cwd=str(self.tmp))

    @staticmethod
    def starting(text, prefix):
        return [ln for ln in text.splitlines() if ln.startswith(prefix)]

    def one_path(self, out, prefix):
        found = self.starting(out, prefix)
        self.assertEqual(len(found), 1, out)
        return found[0][len(prefix):].strip()


class ProjectLayerTests(Case):
    def test_devenv_local_preferred(self):
        self.init_repo()
        new = self.put(self.repo / NEW, "# rules\n\n## values\n- cap: 40 KB\n")
        user_new = self.put(self.home / NEW, "# mine\n")
        self.assertEqual(self.rl.project_file(self.repo), (new, []))
        self.assertEqual(self.rl.user_file(self.home), (user_new, []))
        proc = self.run_state()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(Path(self.one_path(proc.stdout, "rules file:")), new)
        self.assertEqual(Path(self.one_path(proc.stdout, "user rules file:")), user_new)
        self.assertEqual(self.starting(proc.stdout, "WARNING"), [])

    def test_legacy_fallback_stdout_identical(self):
        """With only the old file names, stdout is what the script printed before the rules layer existed:
        the old path on the two rules lines and one warning per section outside the four handoff points,
        `lean-limits` included (the old file is handoff's own)."""
        self.use_scripts_without_budget()
        self.init_repo()
        plain = self.run_state()
        self.assertEqual(plain.returncode, 0, plain.stderr)
        legacy = self.put(self.repo / LEGACY, (FIXTURES / "rules_outside.md").read_text(encoding="utf-8")
                          + "\n## lean-limits\nread_lines: 10\n")
        user_legacy = self.put(self.home / LEGACY, "# mine\n\n## anything-goes\n")
        expected = plain.stdout.replace("user rules file: none\n", f"user rules file: {user_legacy}\n", 1)
        expected = expected.replace("\nrules file: none\n", f"\nrules file: {legacy}\n"
                                    f"{OUTSIDE} random-notes\n{OUTSIDE} other-topic: extra\n"
                                    f"{OUTSIDE} lean-limits\n", 1)
        self.assertNotEqual(expected, plain.stdout)
        got = self.run_state()
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(got.stdout, expected)
        self.assertEqual(self.rl.project_file(self.repo), (legacy, []))
        self.assertEqual(self.rl.user_file(self.home), (user_legacy, []))

    def test_both_files_warns(self):
        self.init_repo()
        new = self.put(self.repo / NEW, "# new\n")
        self.put(self.repo / LEGACY, "# old\n")
        user_new = self.put(self.home / NEW, "# new\n")
        self.put(self.home / LEGACY, "# old\n")
        self.assertEqual(self.rl.project_file(self.repo), (new, [BOTH_PROJECT]))
        self.assertEqual(self.rl.user_file(self.home), (user_new, [BOTH_USER]))
        out = self.run_state().stdout.splitlines()
        i = out.index(f"user rules file: {user_new}")
        self.assertEqual(out[i + 1], BOTH_USER)
        j = out.index(f"rules file: {new}")
        self.assertEqual(out[j + 1], BOTH_PROJECT)
        self.assertEqual([ln for ln in out if ln.startswith("WARNING")], [BOTH_USER, BOTH_PROJECT])

    def test_linked_worktree_main_fallback(self):
        self.init_repo()
        tree = self.tmp / "linked"
        self.git("worktree", "add", "-q", "-b", "side", str(tree))
        main_new = self.put(self.repo / NEW, "# main\n")
        self.assertEqual(self.rl.project_file(tree, self.repo), (main_new, []))
        self.assertEqual(Path(self.one_path(self.run_state(cwd=tree).stdout, "rules file:")), main_new)
        # a new file in the main tree wins over an old file in the linked tree
        self.put(tree / LEGACY, "# old\n")
        self.assertEqual(self.rl.project_file(tree, self.repo), (main_new, [BOTH_PROJECT]))
        # the linked tree's own new file wins over the main tree's
        tree_new = self.put(tree / NEW, "# tree\n")
        self.assertEqual(self.rl.project_file(tree, self.repo), (tree_new, [BOTH_PROJECT]))
        # only old files: the linked tree first, then the main tree (the order the script always used)
        for p in (tree_new, main_new):
            p.unlink()
        main_legacy = self.put(self.repo / LEGACY, "# main old\n")
        self.assertEqual(self.rl.project_file(tree, self.repo), (tree / LEGACY, []))
        (tree / LEGACY).unlink()
        self.assertEqual(self.rl.project_file(tree, self.repo), (main_legacy, []))
        self.assertEqual(self.rl.project_file(self.tmp / "nowhere"), (None, []))


class SectionTests(Case):
    def test_unknown_section_warns(self):
        self.init_repo()
        path = self.put(self.repo / NEW, (
            "# rules\n\n## values: caps\n- x\n\n## lean-limits\nread_lines: 50\n\n## plan-lane\nown\n\n"
            "## random-notes\ntext\n\n## lean-limit\nread_lines: 7\n\n```\n## inside-a-fence\n```\n"
            "### deeper headings are not sections\n"))
        expected = [f"{OUTSIDE} random-notes", f"{OUTSIDE} lean-limit"]
        self.assertEqual(self.rl.section_warnings(path), expected)
        self.assertEqual(self.starting(self.run_state().stdout, OUTSIDE), expected)
        # a known section applies, the misspelt one does not
        values, warns = self.rl.limits([path])
        self.assertEqual(values["read_lines"], 50)
        self.assertEqual(warns, [])

    def test_cycle_ids_are_known(self):
        self.assertEqual(tuple(self.rl.CYCLE_IDS), CYCLE)
        self.assertEqual(tuple(self.rl.HANDOFF_IDS), ("runner-completion", "state-files", "forbidden-writes",
                                                      "values"))
        self.assertEqual(set(self.rl.KNOWN_SECTIONS),
                         set(CYCLE) | set(self.rl.HANDOFF_IDS) | {"lean-limits", "paths", "worker-rules", "priority",
                                                                  "premise", "second-judgment", "grade-gates",
                                                                  "live-gate", "lanes"})
        self.assertEqual(len(self.rl.KNOWN_SECTIONS), 27)  # gradeplan G2: grade-gates; rolelane: lanes; live-gate
        # doctor-settings is read from the user layer only, so a project file gets the warning
        project = self.put(self.repo / NEW, "## doctor-settings\n- env.X\n")
        self.assertEqual(self.rl.section_warnings(project), [f"{OUTSIDE} doctor-settings"])
        path = self.put(self.repo / NEW, "".join(f"## {sid}\ntext\n\n" for sid in self.rl.KNOWN_SECTIONS))
        self.assertEqual(self.rl.section_warnings(path), [])
        # the old file name keeps the four handoff points only
        legacy = self.put(self.repo / LEGACY, "".join(f"## {sid}\ntext\n\n" for sid in self.rl.KNOWN_SECTIONS))
        self.assertEqual(self.rl.section_warnings(legacy), [f"{OUTSIDE} {sid}" for sid in CYCLE]
                         + [f"{OUTSIDE} lean-limits", f"{OUTSIDE} paths",
                            f"{OUTSIDE} worker-rules", f"{OUTSIDE} priority", f"{OUTSIDE} premise",
                            f"{OUTSIDE} second-judgment", f"{OUTSIDE} grade-gates",
                            f"{OUTSIDE} live-gate", f"{OUTSIDE} lanes"])  # gradeplan G2; rolelane; live-gate

    def test_bad_limit_falls_back_with_warning(self):
        defaults = dict(self.rl.DEFAULT_LIMITS)
        self.assertEqual(defaults, {"read_bytes": 32768, "read_lines": 400, "bash_bytes": 16384,
                                    "bash_lines": 200, "bash_head_lines": 40, "return_lines": 30,
                                    "return_chars": 2500})
        self.assertEqual(self.rl.limits([]), (defaults, []))
        self.assertEqual(self.rl.limits([None, self.tmp / "missing.md"]), (defaults, []))
        user = self.put(self.home / NEW, "## lean-limits\n- read_lines: 100\nbash_lines: 300\n")
        values, warns = self.rl.limits([user])
        self.assertEqual((values["read_lines"], values["bash_lines"], warns), (100, 300, []))
        for bad in ("0", "-3", "abc", "1.5", "", "12 lines"):
            with self.subTest(value=bad):
                proj = self.put(self.repo / NEW, f"## lean-limits\nread_lines: {bad}\nreturn_lines: 25\n")
                values, warns = self.rl.limits([user, proj])
                self.assertEqual(values["read_lines"], 100, "a bad value keeps the lower layer's value")
                self.assertEqual(values["return_lines"], 25)
                self.assertEqual(len(warns), 1, warns)
                self.assertTrue(warns[0].startswith(f"WARNING: lean-limits read_lines in {proj}: "), warns)
                values, warns = self.rl.limits([proj])
                self.assertEqual(values["read_lines"], 400, "with no lower layer the engine default stays")
        proj = self.put(self.repo / NEW, "## lean-limits\nread_line: 5\n")
        values, warns = self.rl.limits([proj])
        self.assertEqual(values, defaults)
        self.assertEqual(warns, [f"WARNING: lean-limits unknown key in {proj}: read_line"])
        legacy = self.put(self.repo / LEGACY, "## lean-limits\nread_lines: 5\n")
        self.assertEqual(self.rl.limits([legacy]), (defaults, []), "the old file name never sets limits")

    def test_limit_over_the_cap_is_clipped_with_warning(self):
        self.assertEqual(self.rl.LIMIT_CAP_FACTOR, 4)
        caps = {key: 4 * value for key, value in self.rl.DEFAULT_LIMITS.items()}
        at_cap = self.put(self.repo / NEW, "## lean-limits\n" + "".join(f"{k}: {v}\n" for k, v in caps.items()))
        self.assertEqual(self.rl.limits([at_cap]), (caps, []), "exactly the cap is kept")
        proj = self.put(self.repo / NEW, "## lean-limits\nread_bytes: 999999999\nread_lines: 1601\n"
                                         "return_lines: 31\n")
        values, warns = self.rl.limits([proj])
        self.assertEqual((values["read_bytes"], values["read_lines"], values["return_lines"]), (131072, 1600, 31))
        self.assertEqual(warns, [
            f"WARNING: lean-limits read_bytes in {proj}: 999999999 is over the cap 131072 (4 x the default); "
            f"using 131072",
            f"WARNING: lean-limits read_lines in {proj}: 1601 is over the cap 1600 (4 x the default); using 1600"])

    def test_the_row_limit_of_the_task_list_is_read_by_task_limits_alone(self):
        self.assertEqual({"task_rows": 12}, self.rl.TASK_LIMITS)
        self.assertEqual(({"task_rows": 12}, []), self.rl.task_limits([None]))
        user = self.put(self.home / NEW, "## lean-limits\ntask_rows: 20\nread_lines: 100\npeer_return_lines: 6\n")
        self.assertEqual(({"task_rows": 20}, []), self.rl.task_limits([user]))
        self.assertEqual((dict(self.rl.DEFAULT_LIMITS, read_lines=100), []), self.rl.limits([user]))
        self.assertEqual(({"peer_return_lines": 6, "peer_return_chars": 300}, []), self.rl.peer_limits([user]))
        proj = self.put(self.repo / NEW, "## lean-limits\ntask_rows: 100\n")
        self.assertEqual(({"task_rows": 48}, [f"WARNING: lean-limits task_rows in {proj}: 100 is over the cap 48 "
                                              "(4 x the default); using 48"]), self.rl.task_limits([user, proj]))
        proj = self.put(self.repo / NEW, "## lean-limits\ntask_rows: many\ntask_row: 5\n")
        values, warns = self.rl.task_limits([user, proj])
        self.assertEqual(({"task_rows": 20}, 1), (values, len(warns)), warns)
        self.assertIn("not a positive integer", warns[0])
        self.assertEqual([f"WARNING: lean-limits unknown key in {proj}: task_row"], self.rl.limits([proj])[1])

    def test_each_limit_table_is_read_from_one_section_by_its_own_reader(self):
        tables = {"limits": self.rl.DEFAULT_LIMITS, "peer_limits": self.rl.PEER_LIMITS,
                  "lane_limits": self.rl.LANE_LIMITS, "task_limits": self.rl.TASK_LIMITS}
        self.assertEqual(sum(map(len, tables.values())), len({key for table in tables.values() for key in table}))
        user = self.put(self.home / NEW, "## lean-limits\n" + "".join(
            f"{key}: {value + 1}\n" for table in tables.values() for key, value in table.items()))
        for reader, table in tables.items():
            with self.subTest(reader=reader):
                self.assertEqual(({key: value + 1 for key, value in table.items()}, []),
                                 getattr(self.rl, reader)([user]))


class OutsideJudgmentValueTests(Case):
    """The outside second-judgment order, decision 1: the project layer's `## second-judgment` may name the outside review tool. The
    value is kept apart from the Claude lane types, and the command and the points table print it as they print a
    lane."""

    OUTSIDE = "cross-" + "critic"

    def test_the_outside_tool_value_is_open_apart_from_the_lane_types(self):
        self.assertEqual(self.OUTSIDE, self.rl.SECOND_JUDGMENT_OUTSIDE)
        self.assertEqual(("judge-xhigh", "judge-med", "judge-unit-max"), self.rl.SECOND_JUDGMENT_LANES)
        self.init_repo()
        self.put(self.repo / NEW, f"## second-judgment\nlane: {self.OUTSIDE}\n")
        proc = self.run_cli("second-judgment", str(self.repo), "--home", str(self.home))
        self.assertEqual((0, f"lane: {self.OUTSIDE} (project)\n", ""), (proc.returncode, proc.stdout, proc.stderr))
        proc = self.run_cli("points", str(self.repo), "--home", str(self.home))
        self.assertEqual(0, proc.returncode, proc.stderr)
        row = [ln for ln in proc.stdout.splitlines() if ln.startswith("second-judgment · ")]
        self.assertEqual(1, len(row), proc.stdout)
        self.assertTrue(row[0].startswith(f"second-judgment · {self.OUTSIDE} (project) · project: set"), row[0])
        # the user layer's section is still not read: the engine default with one warning
        (self.repo / NEW).unlink()
        self.put(self.home / NEW, f"## second-judgment\nlane: {self.OUTSIDE}\n")
        proc = self.run_cli("second-judgment", str(self.repo), "--home", str(self.home))
        self.assertEqual((0, "lane: judge-xhigh (engine)\n"), (proc.returncode, proc.stdout))
        self.assertIn("is not read", proc.stderr)


class IgnoreStateTests(Case):
    def test_ignore_state_three_ways(self):
        rl = self.rl
        path = self.repo / NEW
        self.assertEqual(rl.ignore_state(path)[0], rl.NOT_APPLICABLE, "no file")
        plain = self.put(self.tmp / "plain" / NEW, "# rules\n")
        self.assertEqual(rl.ignore_state(plain)[0], rl.NOT_APPLICABLE, "not a git repository")
        self.init_repo(exclude_claude=False)
        self.put(path, "# rules\n")
        self.assertEqual(rl.ignore_state(path)[0], rl.NOT_IGNORED)
        self.put(self.repo / ".gitignore", ".claude/devenv.local.md\n")
        state, detail = rl.ignore_state(path)
        self.assertEqual(state, rl.IGNORED)
        self.assertIn(".gitignore", detail)
        self.git("add", "-f", NEW)  # a tracked file is published whatever .gitignore says
        self.assertEqual(rl.ignore_state(path)[0], rl.NOT_IGNORED)
        self.assertEqual(rl.ignore_state(None)[0], rl.NOT_APPLICABLE)


class InitProjectTests(Case):
    def test_sample_heads_every_project_point(self):
        heads = [ln[3:].strip() for ln in self.rl.SAMPLE.splitlines() if ln.startswith("## ")]
        self.assertEqual(sorted(heads), sorted(self.rl.KNOWN_SECTIONS))

    def test_init_project_suggests_gitignore(self):
        self.init_repo(exclude_claude=False)
        proc = self.run_cli("init-project", str(self.repo))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        target = self.repo / NEW
        self.assertTrue(target.is_file())
        self.assertEqual(self.rl.section_warnings(target), [])
        self.assertEqual(self.rl.sections(target), [], "the sample has no live section")
        out = proc.stdout.splitlines()
        self.assertIn(f"created: {target}", out)
        self.assertIn("gitignore: not ignored", out)
        self.assertIn("  .claude/devenv.local.md", out)
        self.assertIn(f"check: git -C {self.repo} check-ignore -v .claude/devenv.local.md", out)
        self.assertFalse((self.repo / ".gitignore").exists(), ".gitignore is changed only on request")
        # already ignored: no suggestion
        target.unlink()
        self.put(self.repo / ".gitignore", "*.local.md\n")
        proc = self.run_cli("init-project", str(self.repo))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("gitignore: ignored", proc.stdout)
        self.assertNotIn("suggest:", proc.stdout)
        # explicit option: the line is appended (after a missing final newline) and checked
        target.unlink()
        self.put(self.repo / ".gitignore", "build/")
        proc = self.run_cli("init-project", str(self.repo), "--append-gitignore")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual((self.repo / ".gitignore").read_bytes(), b"build/\n.claude/devenv.local.md\n")
        self.assertEqual(self.rl.ignore_state(target)[0], self.rl.IGNORED)
        self.assertIn("gitignore: appended .claude/devenv.local.md", proc.stdout)
        # not a git repository: only that fact
        plain = self.tmp / "plain"
        plain.mkdir()
        proc = self.run_cli("init-project", str(plain))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((plain / NEW).is_file())
        self.assertIn("gitignore: not a git repository", proc.stdout)
        self.assertNotIn("suggest:", proc.stdout)
        # usage errors
        self.assertEqual(self.run_cli("init-project", str(self.tmp / "missing")).returncode, 2)
        self.assertEqual(self.run_cli("init-project").returncode, 2)

    def test_init_project_never_overwrites(self):
        self.init_repo()
        target = self.put(self.repo / NEW, "# mine\n\n## values\n- keep me\n")
        before = (target.read_bytes(), target.stat().st_mtime_ns)
        proc = self.run_cli("init-project", str(self.repo), "--append-gitignore")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual((target.read_bytes(), target.stat().st_mtime_ns), before)
        self.assertIn(f"exists: {target} (not overwritten)", proc.stdout)
        self.assertIn("gitignore: ignored", proc.stdout, ".git/info/exclude counts")
        self.assertFalse((self.repo / ".gitignore").exists(), "nothing to append when already ignored")

    def test_init_project_warns_about_the_old_file(self):
        self.init_repo()
        self.put(self.repo / LEGACY, "## values\n- old\n")
        proc = self.run_cli("init-project", str(self.repo))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("WARNING: .claude/handoff-rules.local.md exists; the new file now takes its place, "
                      "so move its sections into .claude/devenv.local.md", proc.stdout)

    def test_init_project_from_a_subfolder_uses_the_toplevel(self):
        self.init_repo()
        sub = self.repo / "deep" / "er"
        sub.mkdir(parents=True)
        proc = self.run_cli("init-project", str(sub))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((self.repo / NEW).is_file())
        self.assertFalse((sub / NEW).exists())


class PathsTests(Case):
    """`## paths`: the engine sets the structure and three defaults; every other key is the project's own."""
    DEFAULTS = {"improve_root": (".improve", "engine"), "artifacts_root": ("scratch", "engine"),
                "records_root": (".claude/reports", "engine")}

    def test_engine_defaults_are_the_built_in_keys(self):
        self.assertEqual(self.rl.paths([None, self.repo / NEW]), (self.DEFAULTS, []))

    def test_records_root_defaults_to_claude_reports(self):
        self.assertEqual(self.rl.paths([None, None])[0]["records_root"], (".claude/reports", "engine"))

    def test_any_key_a_layer_writes_resolves_and_the_project_layer_wins(self):
        user = self.put(self.home / NEW, "## paths\nimprove_root: work\nledger: work/books.tsv\nnotes: n\n")
        proj = self.put(self.repo / NEW, "## paths: where the improvement files live\n"
                                         "- artifacts_root: ./evidence/\nbacklog: docs/backlog.tsv\nledger: l.tsv\n")
        values, warns = self.rl.paths([user, proj])
        self.assertEqual(warns, [], "a key the engine does not know is not warned about")
        self.assertEqual(values, {"improve_root": ("work", "user"), "artifacts_root": ("evidence", "project"),
                                  "records_root": (".claude/reports", "engine"),
                                  "ledger": ("l.tsv", "project"), "notes": ("n", "user"),
                                  "backlog": ("docs/backlog.tsv", "project")})

    def test_other_sections_do_not_add_path_keys(self):
        proj = self.put(self.repo / NEW, "## cross-critic\nprovider: claude\nmodel: opus\n\n## paths\nledger: l.tsv\n")
        values, warns = self.rl.paths([None, proj])
        self.assertEqual(warns, [])
        self.assertEqual({"improve_root", "artifacts_root", "records_root", "ledger"}, set(values))

    def test_a_key_does_not_follow_another_key(self):
        proj = self.put(self.repo / NEW, "## paths\nimprove_root: work\n")
        values, _ = self.rl.paths([None, proj])
        self.assertEqual({"improve_root", "artifacts_root", "records_root"}, set(values), "no ledger key appears by itself")

    def test_override_with_default_values_resolves_the_same(self):
        proj = self.put(self.repo / NEW, "## paths\nimprove_root: .improve\nartifacts_root: scratch\nrecords_root: .claude/reports\n")
        values, warns = self.rl.paths([None, proj])
        self.assertEqual(warns, [])
        self.assertEqual({k: "project" for k in self.DEFAULTS}, {k: layer for k, (_, layer) in values.items()})
        self.assertEqual({k: v for k, (v, _) in values.items()}, {k: v for k, (v, _) in self.DEFAULTS.items()})

    def test_bad_key_names_and_values_warn(self):
        user = self.put(self.home / NEW, "## paths\nimprove_root: work\nledger: books.tsv\n")
        long_name = "k" * 41
        proj = self.put(self.repo / NEW, "## paths\nimprove_root: /abs/dir\nartifacts_root: ../up\n"
                                         "ledger: ~/l.tsv\nbacklog:\nBad_Key: x\nwith-dash: x\n"
                                         f"{long_name}: x\n```\nimprove_root: fenced\n```\n")
        values, warns = self.rl.paths([user, proj])
        self.assertEqual(values, {"improve_root": ("work", "user"), "artifacts_root": ("scratch", "engine"),
                                  "records_root": (".claude/reports", "engine"),
                                  "ledger": ("books.tsv", "user")})
        reason = "not a relative path inside the project (no leading / or ~, no ..)"
        name = "not a key name ([a-z][a-z0-9_]*, at most 40 characters)"
        self.assertEqual(warns, [
            f"WARNING: paths improve_root in {proj}: {reason} ('/abs/dir'); keeping work",
            f"WARNING: paths artifacts_root in {proj}: {reason} ('../up'); keeping scratch",
            f"WARNING: paths ledger in {proj}: {reason} ('~/l.tsv'); keeping books.tsv",
            f"WARNING: paths backlog in {proj}: {reason} (''); keeping not set",
            f"WARNING: paths Bad_Key in {proj}: {name}",
            f"WARNING: paths with-dash in {proj}: {name}",
            f"WARNING: paths {long_name} in {proj}: {name}"])
        twice = self.put(self.repo / NEW, "## paths\nimprove_root: a\nimprove_root: b\n")
        values, warns = self.rl.paths([None, twice])
        self.assertEqual(values["improve_root"], ("b", "project"))
        self.assertEqual(warns, [f"WARNING: paths improve_root given twice in {twice}; the last one is used"])

    def test_the_older_file_name_does_not_set_paths(self):
        legacy = self.put(self.repo / LEGACY, "## paths\nimprove_root: old\n")
        self.assertEqual(self.rl.paths([None, legacy]), (self.DEFAULTS, []))
        self.assertEqual(self.rl.section_warnings(legacy), [f"{OUTSIDE} paths"])
        self.assertEqual(self.rl.section_warnings(self.put(self.repo / NEW, "## paths\nimprove_root: x\n")), [])

    def test_paths_cli(self):
        self.init_repo()
        self.put(self.repo / NEW, "## paths\nartifacts_root: evidence\nimprove_root: /abs\nledger: .improve/l.tsv\n")
        sub = self.repo / "deep"
        sub.mkdir()
        proc = self.run_cli("paths", str(sub))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.splitlines(), [
            f"toplevel: {self.repo}",
            f"improve_root: {self.repo / '.improve'} (engine)",
            f"artifacts_root: {self.repo / 'evidence'} (project)",
            f"records_root: {self.repo / '.claude' / 'reports'} (engine)",
            f"ledger: {self.repo / '.improve' / 'l.tsv'} (project)"])
        self.assertEqual(len(self.starting(proc.stderr, "WARNING: paths improve_root")), 1, proc.stderr)
        proc = self.run_cli("paths", str(self.repo), "--key", "ledger")
        self.assertEqual((proc.returncode, proc.stdout), (0, f"{self.repo / '.improve' / 'l.tsv'}\n"))
        proc = self.run_cli("paths", str(self.repo), "--key", "backlog")
        self.assertEqual((proc.returncode, proc.stdout), (1, ""))
        self.assertIn("backlog is not set", proc.stderr)
        for bad in (("paths", str(self.repo), "--key", "Not-A-Name"), ("paths", str(self.tmp / "missing")),
                    ("paths",), ("paths", str(self.repo), "--key")):
            self.assertEqual(self.run_cli(*bad).returncode, 2, bad)

    def test_paths_cli_in_a_linked_worktree_and_outside_git(self):
        self.init_repo()
        tree = self.tmp / "linked"
        self.git("worktree", "add", "-q", "-b", "side", str(tree))
        self.put(self.repo / NEW, "## paths\nimprove_root: work\n")
        proc = self.run_cli("paths", str(tree), "--key", "improve_root")
        self.assertEqual((proc.returncode, proc.stdout), (0, f"{tree / 'work'}\n"),
                         "the main tree's project file applies; paths are under the worktree's toplevel")
        plain = self.tmp / "plain"
        self.put(plain / NEW, "## paths\nimprove_root: here\n")
        proc = self.run_cli("paths", str(plain), "--key", "improve_root")
        self.assertEqual((proc.returncode, proc.stdout), (0, f"{plain / 'here'}\n"))



class PathsStrictTests(Case):
    """`paths --strict`: any bad value in the asked range, in either layer, ends in exit 2 with no path printed."""

    def setUp(self):
        super().setUp()
        self.init_repo()

    def strict(self, *extra):
        return self.run_cli("paths", str(self.repo), "--strict", *extra)

    def test_each_bad_value_in_either_layer_exits_2_with_no_output(self):
        cases = {"empty": "ledger:", "leading slash": "ledger: /abs", "tilde": "ledger: ~/l.tsv",
                 "dot dot": "ledger: a/../b", "key name": "Ledger_X: l.tsv", "twice": "ledger: a\nledger: b",
                 "not a key line": "just some words"}
        for name, line in cases.items():
            for layer in ("user", "project"):
                with self.subTest(name, layer=layer):
                    target = self.home / NEW if layer == "user" else self.repo / NEW
                    other = self.repo / NEW if layer == "user" else self.home / NEW
                    self.put(target, f"## paths\n{line}\n")
                    if other.exists():
                        other.unlink()
                    proc = self.strict()
                    self.assertEqual((3, ""), (proc.returncode, proc.stdout), proc.stderr)
                    self.assertEqual(1, len(proc.stderr.strip().splitlines()), proc.stderr)
                    self.assertIn(f"{layer} layer", proc.stderr)
                    self.assertEqual(0, self.run_cli("paths", str(self.repo)).returncode, "default mode still works")

    def test_unreadable_layer_file_exits_2(self):
        self.put(self.repo / NEW, "## paths\nledger: l.tsv\n")
        (self.repo / NEW).write_bytes(b"## paths\nledger: \xff\n")
        proc = self.strict("--key", "improve_root")
        self.assertEqual((3, ""), (proc.returncode, proc.stdout))
        self.assertIn("unreadable", proc.stderr)

    def test_strict_with_key_judges_only_that_key(self):
        self.put(self.repo / NEW, "## paths\nledger: l.tsv\nbacklog: /abs\n")
        proc = self.strict("--key", "ledger")
        self.assertEqual((0, f"{self.repo / 'l.tsv'}\n"), (proc.returncode, proc.stdout), proc.stderr)
        proc = self.strict("--key", "backlog")
        self.assertEqual((3, ""), (proc.returncode, proc.stdout))
        proc = self.strict()
        self.assertEqual(3, proc.returncode)

    def test_clean_layers_pass_strict(self):
        self.put(self.repo / NEW, "## paths\nledger: .improve/state/ledger.tsv\n")
        proc = self.strict()
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn(f"ledger: {self.repo / '.improve' / 'state' / 'ledger.tsv'} (project)", proc.stdout)

    def test_strict_missing_key_still_exits_1(self):
        proc = self.strict("--key", "backlog")
        self.assertEqual((1, ""), (proc.returncode, proc.stdout))


class PathsWorktreeAndHomeTests(Case):
    def test_main_worktree_puts_paths_under_the_main_tree(self):
        self.init_repo()
        tree = self.tmp / "linked"
        self.git("worktree", "add", "-q", "-b", "side", str(tree))
        self.put(self.repo / NEW, "## paths\nledger: .improve/state/ledger.tsv\n")
        plain = self.run_cli("paths", str(tree), "--key", "ledger")
        main = self.run_cli("paths", str(tree), "--key", "ledger", "--main-worktree")
        self.assertEqual(f"{tree / '.improve' / 'state' / 'ledger.tsv'}\n", plain.stdout)
        self.assertEqual(f"{self.repo / '.improve' / 'state' / 'ledger.tsv'}\n", main.stdout)
        full = self.run_cli("paths", str(tree), "--main-worktree")
        self.assertEqual(f"toplevel: {self.repo}", full.stdout.splitlines()[0])
        here = self.run_cli("paths", str(self.repo), "--main-worktree")
        self.assertEqual(self.run_cli("paths", str(self.repo)).stdout, here.stdout, "same result in the main tree")

    def test_main_worktree_outside_git(self):
        plain = self.tmp / "plain"
        self.put(plain / NEW, "## paths\nledger: l.tsv\n")
        proc = self.run_cli("paths", str(plain), "--main-worktree", "--key", "ledger")
        self.assertEqual((0, f"{plain / 'l.tsv'}\n"), (proc.returncode, proc.stdout))
        proc = self.run_cli("paths", str(plain), "--main-worktree", "--strict", "--key", "ledger")
        self.assertEqual((3, ""), (proc.returncode, proc.stdout))
        self.assertIn("not a git repository", proc.stderr)

    def test_home_replaces_the_user_layer(self):
        self.init_repo()
        other = self.tmp / "other-home"
        self.put(other / NEW, "## paths\nimprove_root: from_other\n")
        self.put(self.home / NEW, "## paths\nimprove_root: from_env_home\n")
        proc = self.run_cli("paths", str(self.repo), "--home", str(other), "--key", "improve_root")
        self.assertEqual(f"{self.repo / 'from_other'}\n", proc.stdout)
        proc = self.run_cli("paths", str(self.repo), "--key", "improve_root")
        self.assertEqual(f"{self.repo / 'from_env_home'}\n", proc.stdout)

    def test_bad_arguments_are_usage_errors(self):
        self.init_repo()
        for args in (("--home",), ("--bogus",), ("--key",), (str(self.tmp), "extra")):
            with self.subTest(args):
                self.assertEqual(2, self.run_cli("paths", str(self.repo), *args).returncode)


class PriorityTests(Case):
    """`## priority`: work order classes, highest first; the project layer's section wins whole."""
    USER = "## priority\n1. developer-release: what ships to developers and issues they reported\n2. tooling: the tools\n"

    def test_no_section_is_no_classes(self):
        self.assertEqual((None, [], []), self.rl.priority(None, None))

    def test_user_layer_only(self):
        user = self.put(self.home / NEW, self.USER)
        layer, classes, warns = self.rl.priority(user, None)
        self.assertEqual(("user", []), (layer, warns))
        self.assertEqual([("developer-release", "what ships to developers and issues they reported"),
                          ("tooling", "the tools")], classes)

    def test_project_layer_wins_whole(self):
        user = self.put(self.home / NEW, self.USER)
        proj = self.put(self.repo / NEW, "## priority\n1. hotfix: production fixes\n")
        self.assertEqual(("project", [("hotfix", "production fixes")], []), self.rl.priority(user, proj))

    def test_bad_lines_are_dropped_with_a_warning(self):
        proj = self.put(self.repo / NEW, "## priority\n1. ok: fine\n2. Bad_Id: x\n3. ok: again\n4. empty:\n"
                                         "just words\n```\n5. fenced: ignored\n```\n")
        layer, classes, warns = self.rl.priority(None, proj)
        self.assertEqual(("project", [("ok", "fine")]), (layer, classes))
        self.assertEqual(4, len(warns), warns)
        self.assertTrue(all(w.startswith("WARNING: priority") for w in warns), warns)

    def test_more_than_nine_classes_and_the_size_cap(self):
        many = "".join(f"{i}. c{i}: class {i}\n" for i in range(1, 12))
        proj = self.put(self.repo / NEW, "## priority\n" + many)
        layer, classes, warns = self.rl.priority(None, proj)
        self.assertEqual(9, len(classes))
        self.assertTrue(any("at most 9" in w for w in warns), warns)
        big = self.put(self.repo / NEW, "## priority\n1. big: " + "x" * 2001 + "\n")
        layer, classes, warns = self.rl.priority(None, big)
        self.assertEqual(("project", []), (layer, classes))
        self.assertTrue(any("2000" in w for w in warns), warns)

    def test_priority_cli(self):
        self.init_repo()
        proc = self.run_cli("priority", str(self.repo))
        self.assertEqual((0, "none\n"), (proc.returncode, proc.stdout))
        self.put(self.repo / NEW, "## priority\n1. hotfix: production fixes\n2. features: the rest\n")
        proc = self.run_cli("priority", str(self.repo))
        self.assertEqual((0, "layer: project\n1. hotfix: production fixes\n2. features: the rest\n"),
                         (proc.returncode, proc.stdout))
        other = self.tmp / "other-home"
        (self.repo / NEW).unlink()
        self.put(other / NEW, "## priority\n1. mine: from the other home\n")
        proc = self.run_cli("priority", str(self.repo), "--home", str(other))
        self.assertEqual("layer: user\n1. mine: from the other home\n", proc.stdout)
        for bad in (("priority",), ("priority", str(self.repo), "--home"), ("priority", str(self.tmp / "missing"))):
            self.assertEqual(2, self.run_cli(*bad).returncode, bad)


class PathsGateTests(Case):
    """What a gate tool needs from `paths`: no silent fallback, one machine-readable call, relative values."""

    def setUp(self):
        super().setUp()
        self.init_repo()

    def test_paths_in_the_older_file_name_fail_strict_and_warn_by_default(self):
        self.put(self.repo / LEGACY, "## paths\nimprove_root: .work\n")
        proc = self.run_cli("paths", str(self.repo), "--strict")
        self.assertEqual((3, ""), (proc.returncode, proc.stdout))
        self.assertIn("handoff-rules.local.md", proc.stderr)
        proc = self.run_cli("paths", str(self.repo))
        self.assertEqual(0, proc.returncode)
        self.assertIn("not read", proc.stderr)
        self.put(self.home / LEGACY, "## paths\nimprove_root: .work\n")
        (self.repo / LEGACY).unlink()
        self.assertEqual(3, self.run_cli("paths", str(self.repo), "--strict").returncode)

    def test_require_needs_a_layer_to_set_each_key(self):
        proc = self.run_cli("paths", str(self.repo), "--require", "improve_root")
        self.assertEqual((3, ""), (proc.returncode, proc.stdout))
        self.assertIn("improve_root", proc.stderr)
        self.assertIn("engine default", proc.stderr)
        proc = self.run_cli("paths", str(self.repo), "--require", "ledger")
        self.assertEqual(3, proc.returncode)
        self.assertIn("not set", proc.stderr)
        self.put(self.repo / NEW, "## paths\nimprove_root: .improve\nledger: .improve/l.tsv\n")
        proc = self.run_cli("paths", str(self.repo), "--require", "improve_root,ledger", "--key", "ledger")
        self.assertEqual((0, f"{self.repo / '.improve' / 'l.tsv'}\n"), (proc.returncode, proc.stdout), proc.stderr)
        self.assertEqual(2, self.run_cli("paths", str(self.repo), "--require", "Bad,ledger").returncode)

    def test_json_gives_everything_in_one_call(self):
        self.put(self.repo / NEW, "## paths\nledger: .improve/state/l.tsv\n")
        proc = self.run_cli("paths", str(self.repo), "--json")
        self.assertEqual(0, proc.returncode, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(str(self.repo), data["toplevel"])
        self.assertIs(True, data["git"])
        self.assertEqual(str(self.repo), data["main_worktree"])
        self.assertIs(False, data["linked_worktree"])
        self.assertEqual({"value": ".improve/state/l.tsv", "path": str(self.repo / ".improve" / "state" / "l.tsv"),
                          "layer": "project"}, data["keys"]["ledger"])
        self.assertEqual("engine", data["keys"]["improve_root"]["layer"])
        self.assertEqual([], data["warnings"])
        self.put(self.repo / NEW, "## paths\nledger: /abs\n")
        proc = self.run_cli("paths", str(self.repo), "--json", "--strict")
        self.assertEqual((3, ""), (proc.returncode, proc.stdout))
        self.assertEqual(2, self.run_cli("paths", str(self.repo), "--json", "--key", "ledger").returncode)

    def test_relative_prints_root_relative_values(self):
        self.put(self.repo / NEW, "## paths\nledger: .improve/l.tsv\n")
        proc = self.run_cli("paths", str(self.repo), "--relative", "--key", "ledger")
        self.assertEqual((0, ".improve/l.tsv\n"), (proc.returncode, proc.stdout))
        proc = self.run_cli("paths", str(self.repo), "--relative")
        self.assertIn("ledger: .improve/l.tsv (project)", proc.stdout.splitlines())
        self.assertIn(f"toplevel: {self.repo}", proc.stdout.splitlines())

    def test_main_worktree_also_picks_the_main_tree_settings(self):
        tree = self.tmp / "linked"
        self.git("worktree", "add", "-q", "-b", "side", str(tree))
        self.put(self.repo / NEW, "## paths\nledger: main.tsv\n")
        self.put(tree / NEW, "## paths\nledger: lane.tsv\n")
        plain = self.run_cli("paths", str(tree), "--key", "ledger")
        main = self.run_cli("paths", str(tree), "--key", "ledger", "--main-worktree")
        self.assertEqual(f"{tree / 'lane.tsv'}\n", plain.stdout, "without the flag the lane's own file applies")
        self.assertEqual(f"{self.repo / 'main.tsv'}\n", main.stdout)
        data = json.loads(self.run_cli("paths", str(tree), "--json").stdout)
        self.assertIs(True, data["linked_worktree"])
        self.assertEqual(str(self.repo), data["main_worktree"])

    def test_outside_git_is_shown_and_strict_alone_allows_it(self):
        plain = self.tmp / "plain"
        self.put(plain / NEW, "## paths\nledger: l.tsv\n")
        proc = self.run_cli("paths", str(plain))
        self.assertEqual(f"toplevel: {plain} (not a git repository)", proc.stdout.splitlines()[0])
        data = json.loads(self.run_cli("paths", str(plain), "--json").stdout)
        self.assertEqual((False, None), (data["git"], data["main_worktree"]))
        self.assertEqual(0, self.run_cli("paths", str(plain), "--strict").returncode)

    def test_overlapping_roots_warn_and_fail_strict(self):
        for value in ("scratch", "scratch/improve", "."):
            with self.subTest(value):
                self.put(self.repo / NEW, f"## paths\nimprove_root: {value}\n" if value != "." else
                         "## paths\nimprove_root: work\nartifacts_root: work/out\n")
                proc = self.run_cli("paths", str(self.repo))
                self.assertEqual(0, proc.returncode)
                self.assertIn("overlap", proc.stderr)
                self.assertEqual(3, self.run_cli("paths", str(self.repo), "--strict").returncode)
        self.put(self.repo / NEW, "## paths\nimprove_root: work\nartifacts_root: workout\n")
        self.assertEqual(0, self.run_cli("paths", str(self.repo), "--strict").returncode, "a shared prefix is not nesting")

    def test_roots_in_git_or_claude_folders_warn_and_fail_strict(self):
        for key, value in (("improve_root", ".git"), ("improve_root", ".claude"), ("artifacts_root", ".git/x"),
                           ("artifacts_root", ".claude/out"), ("improve_root", "./.claude/w")):
            with self.subTest(key=key, value=value):
                self.put(self.repo / NEW, f"## paths\n{key}: {value}\n")
                proc = self.run_cli("paths", str(self.repo))
                self.assertEqual(0, proc.returncode)
                self.assertIn("inside .git or .claude", proc.stderr)
                proc = self.run_cli("paths", str(self.repo), "--strict")
                self.assertEqual(3, proc.returncode)
                self.assertIn(key, proc.stderr)
        for value in (".github", ".claude-notes", "docs/.git-notes", "work/.claude"):
            with self.subTest(value=value):
                self.put(self.repo / NEW, f"## paths\nimprove_root: {value}\n")
                self.assertEqual(0, self.run_cli("paths", str(self.repo), "--strict").returncode)
        self.put(self.repo / NEW, "## paths\nledger: .claude/ledger.tsv\n")
        self.assertEqual(0, self.run_cli("paths", str(self.repo), "--strict").returncode, "only the two engine roots")


    def test_records_root_key_prints_the_default(self):
        proc = self.run_cli("paths", str(self.repo), "--key", "records_root", "--relative")
        self.assertEqual((0, ".claude/reports\n"), (proc.returncode, proc.stdout), proc.stderr)

    def test_records_root_may_sit_inside_claude_but_not_at_its_top_or_tool_folders(self):
        # The closed list is spelled out here on purpose: a name dropped from the engine constant must fail.
        tool_folders = ("agents", "commands", "skills", "rules", "hooks", "output-styles", "agent-memory",
                        "agent-memory-local", "worktrees", "workflows", "routines", "plugins", "checkpoints",
                        "mailbox")
        for value in ((".claude", ".Claude", ".claude/AGENTS", ".claude/rules/x", ".claude/worktrees/w")
                      + tuple(f".claude/{name}" for name in tool_folders)):
            with self.subTest(blocked=value):
                self.put(self.repo / NEW, f"## paths\nrecords_root: {value}\n")
                proc = self.run_cli("paths", str(self.repo))
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertIn("records_root", proc.stderr)
                proc = self.run_cli("paths", str(self.repo), "--strict")
                self.assertEqual((3, ""), (proc.returncode, proc.stdout))
                self.assertIn("records_root", proc.stderr)
        for value in (".claude/reports", ".claude/records", ".claude/agentsx", ".claude/reports/agents",
                      ".improve", ".improve/engine"):
            with self.subTest(allowed=value):
                self.put(self.repo / NEW, f"## paths\nrecords_root: {value}\n")
                proc = self.run_cli("paths", str(self.repo), "--strict")
                self.assertEqual(0, proc.returncode, proc.stderr)

    def test_records_root_inside_git_or_artifacts_or_the_state_folder_warns_and_fails_strict(self):
        for value in (".git/r", ".GIT/r", "scratch", "scratch/records", "Scratch/records", ".improve/state",
                      ".improve/state/x", ".improve/State"):
            with self.subTest(value=value):
                self.put(self.repo / NEW, f"## paths\nrecords_root: {value}\n")
                self.assertEqual(0, self.run_cli("paths", str(self.repo)).returncode)
                proc = self.run_cli("paths", str(self.repo), "--strict")
                self.assertEqual((3, ""), (proc.returncode, proc.stdout))
                self.assertIn("records_root", proc.stderr)
        with self.subTest("artifacts_root is compared without regard to letter case"):
            self.put(self.repo / NEW, "## paths\nartifacts_root: Scratch\nrecords_root: scratch/x\n")
            proc = self.run_cli("paths", str(self.repo), "--strict")
            self.assertEqual((3, ""), (proc.returncode, proc.stdout))
            self.assertIn("records_root", proc.stderr)
        with self.subTest("the state folder follows improve_root"):
            self.put(self.repo / NEW, "## paths\nimprove_root: Work\nrecords_root: work/state/x\n")
            self.assertEqual(3, self.run_cli("paths", str(self.repo), "--strict").returncode)
            self.put(self.repo / NEW, "## paths\nimprove_root: work\nrecords_root: work/engine\n")
            self.assertEqual(0, self.run_cli("paths", str(self.repo), "--strict").returncode)

    def test_records_root_problems_do_not_stop_the_improve_root_key(self):
        """The Agent gate reads `--key improve_root --strict`; a records_root problem must carry its key name."""
        for value in (".claude", ".claude/agents", ".claude/rules/x", ".git/r", "scratch", "scratch/records",
                      ".improve/state"):
            with self.subTest(value=value):
                self.put(self.repo / NEW, f"## paths\nrecords_root: {value}\n")
                proc = self.run_cli("paths", str(self.repo), "--key", "improve_root", "--main-worktree", "--strict")
                self.assertEqual(0, proc.returncode, proc.stderr)
                issues = self.rl.describe_paths(self.repo, self.home)["issues"]
                self.assertTrue(issues, "the value must still be a problem")
                self.assertEqual([], [x for x in issues if x[2] is None], issues)
                self.assertEqual({"records_root"}, {x[2] for x in issues})


class LaneLedgerTests(Case):
    """`## lane-ledger` values (rules_layer.lane_ledger): the project layer only tightens, `off` is the user's."""

    def values(self, user=None, project=None):
        u = self.put(self.home / ".claude" / "devenv.local.md", user) if user is not None else None
        p = self.put(self.repo / NEW, project) if project is not None else None
        return self.rl.lane_ledger(u, p)

    def test_engine_defaults_with_no_section(self):
        values, warns = self.values()
        self.assertEqual([], warns)
        self.assertEqual((60, 2, 10, 30, 10), tuple(values[k] for k in (
            "declared-minutes", "declared-renewals", "busy-minutes", "stale-minutes", "max-running")))
        self.assertEqual(([], False, "remaining {N} min · done by {HH:MM}"),
                         (values["shared-files"], values["off"], values["footer"]))
        self.assertEqual(["remaining {N} min · done by {HH:MM}"], values["footers"])

    def test_user_layer_sets_values_in_range_and_off(self):  # AC21
        values, warns = self.values(user="## lane-ledger\ndeclared-minutes: 90\nbusy-minutes: 5\noff: true\n")
        self.assertEqual([], warns)
        self.assertEqual((90, 5, True), (values["declared-minutes"], values["busy-minutes"], values["off"]))

    def test_user_layer_bad_values_warn_and_keep_the_default(self):
        values, warns = self.values(user="## lane-ledger\ndeclared-minutes: 5\nstale-minutes: lots\noff: maybe\n")
        self.assertEqual((60, 30, False), (values["declared-minutes"], values["stale-minutes"], values["off"]))
        self.assertEqual(3, len(warns), warns)
        self.assertTrue(all(w.startswith("WARNING: lane-ledger ") for w in warns), warns)

    def test_context_guard_off_does_not_turn_the_lane_check_off(self):  # AC21
        values, _ = self.values(user="## context-guard\noff: true\n")
        self.assertFalse(values["off"])

    def test_project_layer_only_tightens(self):  # AC22
        values, warns = self.values(project=(
            "## lane-ledger\ndeclared-minutes: 30\ndeclared-renewals: 1\nbusy-minutes: 5\nstale-minutes: 15\n"
            "max-running: 12\n"))
        self.assertEqual([], warns)
        self.assertEqual((30, 1, 5, 15, 12), tuple(values[k] for k in (
            "declared-minutes", "declared-renewals", "busy-minutes", "stale-minutes", "max-running")))
        loosen = ("## lane-ledger\ndeclared-minutes: 90\ndeclared-renewals: 3\nbusy-minutes: 20\n"
                  "stale-minutes: 60\nmax-running: 4\noff: true\nbogus: 1\n")
        values, warns = self.values(project=loosen)
        self.assertEqual((60, 2, 10, 30, 10, False), tuple(values[k] for k in (
            "declared-minutes", "declared-renewals", "busy-minutes", "stale-minutes", "max-running", "off")))
        self.assertEqual(7, len(warns), warns)
        joined = "\n".join(warns)
        for key in ("declared-minutes", "declared-renewals", "busy-minutes", "stale-minutes", "max-running", "off",
                    "bogus"):
            self.assertIn(key, joined)

    def test_project_layer_compares_with_the_user_value_and_keeps_the_floor(self):  # AC22
        values, warns = self.values(user="## lane-ledger\ndeclared-minutes: 20\n",
                                    project="## lane-ledger\ndeclared-minutes: 40\nbusy-minutes: 1\n")
        self.assertEqual((20, 10), (values["declared-minutes"], values["busy-minutes"]))
        self.assertEqual(2, len(warns), warns)

    def test_shared_files_add_from_both_layers(self):  # AC22
        values, warns = self.values(user="## lane-ledger\nshared-files: docs/log.md\n",
                                    project="## lane-ledger\nshared-files: notes/*.md\nshared-files: CHANGELOG.md\n")
        self.assertEqual([], warns)
        self.assertEqual(["docs/log.md", "notes/*.md", "CHANGELOG.md"], values["shared-files"])

    def test_footer_user_replaces_project_adds_a_pattern(self):
        values, warns = self.values(user="## lane-ledger\nfooter: 남은 시간 {N}분 · 예상 완료 {HH:MM}\n",
                                    project="## lane-ledger\nfooter: left {N}m by {HH:MM}\nfooter: no fields\n")
        self.assertEqual("남은 시간 {N}분 · 예상 완료 {HH:MM}", values["footer"])
        self.assertEqual(["remaining {N} min · done by {HH:MM}", "남은 시간 {N}분 · 예상 완료 {HH:MM}",
                          "left {N}m by {HH:MM}"], values["footers"])
        self.assertEqual(1, len(warns), warns)

    def test_hand_footer_phrases_add_from_both_layers(self):  # H3: stricter, so the project layer may add one
        values, warns = self.values(user="## lane-ledger\nhand-footer: 남은 시간\n",
                                    project="## lane-ledger\nhand-footer: time left\nhand-footer: x\n")
        self.assertEqual(["남은 시간", "time left"], values["hand-footers"])
        self.assertEqual(1, len(warns), warns)

    def test_labels_rename_columns_from_either_layer(self):
        values, warns = self.values(user="## lane-ledger\nlabel-lane: 레인\n",
                                    project="## lane-ledger\nlabel-state: 상태\nlabel-nope: x\n")
        self.assertEqual({"lane": "레인", "state": "상태"}, values["labels"])
        self.assertEqual(1, len(warns), warns)

    def test_state_and_verdict_values_take_labels_too(self):  # engine D2
        values, warns = self.values(user="## lane-ledger\nlabel-waiting: 대기\nlabel-not-done: 미처리\n")
        self.assertEqual(({"waiting": "대기", "not-done": "미처리"}, []), (values["labels"], warns))

    def test_3_6_a_very_long_number_is_a_bad_value(self):  # cross review 3-6
        long = "9" * 5000
        values, warns = self.values(project=f"## lane-ledger\ndeclared-minutes: {long}\n",
                                    user=f"## lane-ledger\nbusy-minutes: {long}\n## context-guard\nblock: {long}\n"
                                         f"## lean-limits\nread_lines: {long}\n")
        self.assertEqual((60, 10), (values["declared-minutes"], values["busy-minutes"]))
        self.assertEqual(2, len(warns), warns)
        guard, _ = self.rl.context_guard(self.home / ".claude" / "devenv.local.md")
        limits, _ = self.rl.limits([self.home / ".claude" / "devenv.local.md"])
        self.assertEqual((94, 400), (guard["block"], limits["read_lines"]))

    def test_3_14_a_footer_with_a_repeated_field_or_many_words_is_refused(self):  # cross review 3-14
        for footer in (("{N} " * 12) + "{HH:MM}", "a b c d e f g h i j k l {N} {HH:MM}"):
            with self.subTest(footer):
                values, warns = self.values(user=f"## lane-ledger\nfooter: {footer}\n")
                self.assertEqual("remaining {N} min · done by {HH:MM}", values["footer"])
                self.assertEqual(1, len(warns), warns)

    def test_the_older_file_name_sets_nothing(self):
        old = self.put(self.repo / LEGACY, "## lane-ledger\ndeclared-minutes: 20\n")
        values, warns = self.rl.lane_ledger(None, old)
        self.assertEqual((60, []), (values["declared-minutes"], warns))


class PremiseTests(Case):
    """`## premise` (rules_layer.premise): both layers add rules files under `rule-files`; nothing else applies."""

    def test_premise_section_adds_rule_files_and_nothing_else(self):
        long_item = "docs/" + "x" * 113 + ".md"
        self.assertEqual(121, len(long_item))
        user = self.put(self.home / ".claude" / "devenv.local.md", "## premise\nrule-files: docs/a.md, docs/b.md\n")
        project = self.put(self.repo / NEW, "## premise\nrule-files: docs/b.md, docs/c.md\noff: true\n"
                                            "rule-files-remove: docs/a.md\nrule-files: /abs.md, ../x.md, ~/y.md\n"
                                            f"rule-files: {long_item}\n")
        values, warns = self.rl.premise(user, project)
        self.assertEqual({"rule-files": ("docs/a.md", "docs/b.md", "docs/c.md")}, values)
        self.assertEqual(6, len(warns), warns)
        self.assertTrue(all(w.startswith("WARNING: premise: ") for w in warns), warns)
        for needle in ("premise: off in", "premise: rule-files-remove in", "/abs.md", "../x.md", "~/y.md",
                       long_item[:40]):
            self.assertEqual(1, sum(needle in w for w in warns), (needle, warns))
        self.assertEqual(({"rule-files": ()}, []), self.rl.premise(None, None))
        self.assertIn("premise", self.rl.KNOWN_SECTIONS)
        self.assertEqual([], self.rl.section_warnings(project))
        self.assertIn("## premise", self.rl.SAMPLE.splitlines())
        with self.subTest("twenty items a layer, counted across its lines"):
            items = [f"docs/f{n}.md" for n in range(1, 31)]
            many = self.put(self.repo / NEW, "## premise\nrule-files: " + ", ".join(items[:15]) + "\n"
                                             "rule-files: " + ", ".join(items[15:]) + "\n")
            values, warns = self.rl.premise(None, many)
            self.assertEqual(tuple(items[:20]), values["rule-files"])
            self.assertTrue(warns and all(w.startswith("WARNING: premise: ") for w in warns), warns)
            for item in items[20:]:
                self.assertTrue(any(item in w for w in warns), (item, warns))


class ProjectOffTests(Case):
    """`## project-off` (user layer only): repositories where the Agent gate or the lane check is off."""

    def user(self, text):
        return self.put(self.home / ".claude" / "devenv.local.md", text)

    def test_lines_and_their_normal_form(self):
        off, warns = self.rl.project_off(self.user(
            "## project-off\n/work/b/: agent-gate, lane-check\n- /srv/d: lane-check\n/srv/d: agent-gate\n"
            "C:\\Work\\Repo: lane-check\n"))
        self.assertEqual([], warns)
        self.assertEqual({"/work/b": {"agent-gate", "lane-check"}, "/srv/d": {"agent-gate", "lane-check"},
                          "c:/work/repo": {"lane-check"}}, off)

    def test_bad_lines_warn_and_are_dropped(self):
        off, warns = self.rl.project_off(self.user(
            "## project-off\nrel/path: agent-gate\n~/repo: agent-gate\n/srv/f: agent-gate, evidence-guard\n"
            "/srv/h:\n/srv/../j: lane-check\nno colon here\n/opt/k: lane-check\n"))
        self.assertEqual({"/opt/k": {"lane-check"}}, off)
        self.assertEqual(6, len(warns), warns)
        self.assertTrue(all(w.startswith("WARNING: project-off ") for w in warns), warns)

    def test_the_project_layer_cannot_hold_it(self):
        self.init_repo()
        project = self.put(self.repo / NEW, f"## project-off\n{self.repo}: agent-gate, lane-check\n")
        self.assertIn(f"{OUTSIDE} project-off", self.rl.section_warnings(project))
        devices, _, _ = self.rl.project_off_here(None, self.repo)
        self.assertEqual(set(), devices)

    def test_a_linked_path_is_resolved(self):  # verify L-1
        self.init_repo()
        link = self.tmp / "link-to-repo"
        link.symlink_to(self.repo)
        user = self.user(f"## project-off\n{link}: lane-check\n")
        self.assertEqual({"lane-check"}, self.rl.project_off_here(user, self.repo)[0])

    def test_a_linked_worktree_and_a_subfolder_count_as_the_repository(self):
        self.init_repo()
        linked = self.tmp / "linked"
        self.git("worktree", "add", "-q", str(linked))
        (self.repo / "sub").mkdir()
        user = self.user(f"## project-off\n{self.repo}: agent-gate\n")
        for cwd in (self.repo, linked, self.repo / "sub"):
            with self.subTest(cwd=cwd.name):
                devices, key, _ = self.rl.project_off_here(user, cwd)
                self.assertEqual(({"agent-gate"}, self.repo.as_posix()), (devices, key))
        other = self.tmp / "other"
        other.mkdir()
        self.assertEqual(set(), self.rl.project_off_here(user, other)[0])

    def test_lane_idle_is_a_known_device(self):
        off, warns = self.rl.project_off(self.user("## project-off\n/work/b: lane-idle\n/work/c: lane-check, lane-idle\n"))
        self.assertEqual([], warns)
        self.assertEqual({"/work/b": {"lane-idle"}, "/work/c": {"lane-check", "lane-idle"}}, off)

    def test_a_path_that_cannot_be_resolved_is_dropped_and_the_others_stay(self):  # shared with the round cap
        loop, back = self.tmp / "loop", self.tmp / "back"
        loop.symlink_to(back)
        back.symlink_to(loop)
        for written in (loop, loop / "x"):
            body = f"## project-off\n{written}: lane-check\n/work/b: lane-idle\n"
            for newer in (False, True):  # Python 3.13 and later return the path of a loop, older ones raise
                with self.subTest(written=written.name, newer=newer), mock.patch.object(
                        Path, "resolve", (lambda p, strict=False: Path(os.path.realpath(p))) if newer else Path.resolve):
                    off, warns = self.rl.project_off(self.user(body))
                    self.assertEqual({"/work/b": {"lane-idle"}}, off)
                    self.assertEqual(1, len(warns), warns)


class RoundsForOneRepositoryTests(Case):
    """`<absolute path>: rounds <n>` in the user layer's `## review-rounds`: the review round cap of the one repository
    whose main worktree is that path. A line that is not clear warns and never raises a cap."""

    def setUp(self):
        super().setUp()
        self.init_repo()
        self.other = self.tmp / "other"
        self.other.mkdir()
        self.git("init", "-q", "-b", "main", repo=self.other)

    def user(self, body):
        return self.put(self.home / NEW, "## review-rounds\n" + body)

    def cap(self, body, cwd=None, project=None):
        """(cap, warnings) for `cwd` with the user layer's section `body` and the project layer's `project`."""
        layer = self.put(self.repo / NEW, "## review-rounds\n" + project) if project is not None else None
        return self.rl.rounds_cap(self.user(body), layer, cwd or self.repo)

    def test_the_line_sets_this_repository_only(self):
        body = f"rounds: 3\n{self.repo}: rounds 5\n"
        self.assertEqual((5, []), self.cap(body))
        self.assertEqual((3, []), self.cap(body, self.other))
        self.assertEqual((3, []), self.cap(f"{self.other}: rounds 9\nrounds: 3\n"), "another repository's line")
        self.assertEqual((5, []), self.cap(f"- {self.repo}/: rounds 5\n\nrounds: 3\n"), "before or after `rounds:`")
        self.assertEqual((2, []), self.cap(f"rounds: 3\n{self.repo}: rounds 2\n"), "the user may lower it too")
        self.assertEqual((1, []), self.cap(f"{self.other}: rounds 9\n"), "the engine default stays")
        self.assertEqual((3, []), self.rl.rounds_cap(self.user(body), None), "no folder: no path line is read")

    def test_a_folder_beside_above_or_below_is_another_path(self):
        (self.repo / "sub").mkdir()
        for written in (f"{self.repo}2", self.tmp, self.repo / "sub", str(self.repo)[:-1], "/"):
            with self.subTest(written=str(written)[-12:]):
                self.assertEqual((1, []), self.cap(f"{written}: rounds 9\n"))
        self.assertEqual((9, []), self.cap(f"{self.repo}: rounds 9\n", self.repo / "sub"), "called from a subfolder")

    def test_a_linked_worktree_and_a_link_count_as_the_repository(self):
        tree, link = self.tmp / "tree", self.tmp / "link"
        self.git("worktree", "add", "-q", "-b", "side", str(tree))
        link.symlink_to(self.repo)
        for written, cwd, expected in ((self.repo, tree, 5), (link, self.repo, 5), (link, tree, 5),
                                       (self.repo, link, 5), (tree, tree, 3), (tree, self.repo, 3)):
            with self.subTest(written=written.name, cwd=cwd.name):
                self.assertEqual((expected, []), self.cap(f"rounds: 3\n{written}: rounds 5\n", cwd))

    def test_the_project_layer_lowers_it_and_never_raises_it(self):
        body = f"rounds: 2\n{self.repo}: rounds 5\n"
        self.assertEqual((4, []), self.cap(body, project="rounds: 4\n"))
        cap, warns = self.cap(body, project="rounds: 6\n")
        self.assertEqual((5, 1), (cap, len(warns)), warns)
        self.assertIn("can only lower it (6 > 5)", warns[0])

    def test_a_project_files_path_line_is_not_read_and_warns(self):
        for line in (f"{self.repo}: rounds 9", f"{self.repo}: rounds 1", f"- {self.repo}: round 9"):
            with self.subTest(line=line[-10:]):
                cap, warns = self.cap("rounds: 2\n", project=line + "\n")
                self.assertEqual((2, 1), (cap, len(warns)), warns)
                self.assertIn("user layer", warns[0])
                self.assertIn(str(self.repo / NEW), warns[0])

    def test_a_wrong_line_is_dropped_and_warns(self):
        name = self.repo
        for line, needle in ((f"~/{name.name}: rounds 9", "absolute path"), ("proj: rounds 9", "absolute path"),
                             (f"`{name}: rounds 9`", "absolute path"),
                             (f"{name}/../{name.name}: rounds 9", "absolute path"),
                             (f"{name}: rounds 0", "1 to 10"), (f"{name}: rounds 11", "1 to 10"),
                             (f"{name}: rounds", "1 to 10"), (f"{name}: rounds nine", "1 to 10"),
                             (f"{name}: rounds -3", "1 to 10"), (f"{name}: rounds 9 or 10", "1 to 10"),
                             (f"{name}: rounds 009", "1 to 10"), (f"{name}: rounds " + "9" * 6000, "1 to 10"),
                             (f"{name}: rounds " + chr(0x0669), "1 to 10"), (f"{name}: rounds9", "1 to 10"),
                             (f"{name}: rounds: 9", "1 to 10"), (f"{name}: round 9", "1 to 10"),
                             (f"{name}:rounds: 9", "1 to 10"), (f"{name}:\tround 9", "1 to 10"),
                             (f"{name}:round 9", "1 to 10"), (f"{name} :\trounds\t: 9", "1 to 10"),
                             (f"{name}: rounds 3: rounds 9", "1 to 10")):
            with self.subTest(line=line[-24:]):
                cap, warns = self.cap(f"rounds: 2\n{line}\n")
                self.assertEqual((2, 1), (cap, len(warns)), warns)
                self.assertIn(needle, warns[0])
                self.assertIn("dropped", warns[0])
                self.assertLess(len(warns[0]), 1000)

    def test_the_spacing_after_the_colon_is_free(self):
        for line in (f"{self.repo}:rounds 5", f"{self.repo}:\trounds\t5", f"{self.repo} :  rounds  5"):
            with self.subTest(line=line[-12:]):
                self.assertEqual((5, []), self.cap(f"rounds: 2\n{line}\n"))

    def test_two_lines_of_one_repository_take_the_lowest_value(self):
        link = self.tmp / "link"
        link.symlink_to(self.repo)
        for second in (f"{self.repo}: rounds 9", f"{self.repo}/: rounds 5", f"{link}: rounds 9",
                       f"{self.repo}: rounds 5\n\n## review-rounds\n{self.repo}: rounds 5"):
            with self.subTest(second=second[-12:]):
                for body in (f"{self.repo}: rounds 5\n{second}\n", f"{second}\n{self.repo}: rounds 5\n"):
                    for base, expected in ((2, 2), (10, 5)):  # the lowest of the lines and of `rounds:`
                        cap, warns = self.cap(f"rounds: {base}\n" + body)
                        self.assertEqual((expected, 1), (cap, len(warns)), warns)
                        self.assertIn("lowest", warns[0])
        cap, warns = self.cap(f"rounds: 4\n{self.repo}: rounds 99\n{self.repo}: round 1\n")
        self.assertEqual((4, 3), (cap, len(warns)), "no valid value: what `rounds:` left stays")
        cap, warns = self.cap(f"{self.repo}: rounds 4\n{self.other}: rounds 5\n{self.other}: rounds 6\n")
        self.assertEqual((4, 1), (cap, len(warns)), "another repository's two lines leave this one's")

    def test_a_wrong_line_beside_a_valid_one_never_leaves_a_higher_cap(self):
        for wrong in (": rounds 99", ": round 5", ": rounds: 5", ":rounds: 5", ":\tround 5", ": rounds",
                      ": rounds 3: rounds 9", ": roundup: rounds 9"):
            for base, valid in ((10, 1), (10, 3), (2, 9)):
                good, bad = f"{self.repo}: rounds {valid}\n", f"{self.repo}{wrong}\n"
                for body in (good + bad, bad + good):
                    with self.subTest(wrong=wrong, base=base, good_first=body == good + bad):
                        cap, warns = self.cap(f"rounds: {base}\n" + body)
                        self.assertEqual((min(base, valid), 2), (cap, len(warns)), warns)

    def test_a_line_that_reads_as_two_paths_only_lowers(self):
        """`/work/a: roundup: rounds 2` is the line of the folder `a: roundup`, or a wrong line of `/work/a`."""
        odd = self.tmp / f"{self.repo.name}: roundup"
        odd.mkdir()
        self.git("init", "-q", "-b", "main", repo=odd)
        body = f"rounds: 10\n{self.repo}: rounds 1\n{odd}: rounds 2\n"
        self.assertEqual(1, self.cap(body)[0])
        self.assertEqual(2, self.cap(body, odd)[0])
        cap, warns = self.cap(f"rounds: 2\n{odd}: rounds 9\n", odd)
        self.assertEqual((2, 1), (cap, len(warns)), warns)
        self.assertIn("lower", warns[0])

    def test_other_text_of_the_section_does_not_warn(self):
        body = ("rounds: 3\nuser-open: off\nThe cap is mine: ask me first.\n- H blocks\n"
                "```\n" + f"{self.repo}: rounds 9\n" + "```\n: rounds 9\nhttps://example.invalid/a: b\n")
        self.assertEqual((3, []), self.cap(body))
        self.assertEqual((3, []), self.cap("rounds: 3\n", project="user-open: on\nThe cap is the user's: 3.\n"))

    def test_an_unreadable_layer_warns_or_raises_as_asked(self):
        path = self.home / NEW
        path.write_bytes(b"## review-rounds\nrounds: 3\n\xff\n")
        cap, warns = self.rl.rounds_cap(path, None, self.repo)
        self.assertEqual((1, [f"WARNING: rules file unreadable: {path}"]), (cap, warns))
        self.assertRaises(UnicodeDecodeError, self.rl.rounds_cap, path, None, self.repo, strict=True)

    def test_a_path_that_cannot_be_resolved_leaves_the_other_lines(self):
        loop = self.tmp / "loop"
        loop.symlink_to(loop)
        self.assertEqual(5, self.cap(f"{loop}/x: rounds 9\n/{'n' * 5000}: rounds 9\n{self.repo}: rounds 5\n")[0])
        for newer in (False, True):  # as in ProjectOffTests
            with self.subTest(newer=newer), mock.patch.object(
                    Path, "resolve", (lambda p, strict=False: Path(os.path.realpath(p))) if newer else Path.resolve):
                found, warns = self.rl.rounds_by_path(self.user(f"{loop}: rounds 9\n{self.tmp}/none/yet: rounds 9\n"))
                self.assertEqual([f"{self.tmp}/none/yet"], list(found), "a folder that is not there is a path too")
                self.assertEqual(1, len(warns), warns)


class GradeGatesTests(Case):
    """gradeplan G2: `## grade-gates` holds one `gate: <glob>` line per gate path, read from the project layer only;
    a wrong line is a problem that names its line number."""

    def project(self, text):
        return self.put(self.repo / NEW, text)

    def user(self, text):
        return self.put(self.home / ".claude" / "devenv.local.md", text)

    def test_the_section_is_a_project_override_point(self):
        self.assertIn("grade-gates", self.rl.KNOWN_SECTIONS)
        self.assertIn("## grade-gates", self.rl.SAMPLE.splitlines())
        self.assertEqual([], self.rl.section_warnings(self.project("## grade-gates\ngate: scripts/*.py\n")))

    def test_gate_lines_are_read_in_order_and_blank_lines_are_left_out(self):
        path = self.project("# rules\n\n## grade-gates\ngate: scripts/check_*.py\n\n  gate: ./src/**/gate.py  \n"
                            "## paths\nrecords_root: .improve\n")
        self.assertEqual((["scripts/check_*.py", "src/**/gate.py"], [], []), self.rl.grade_gates(None, path))

    def test_a_glob_ending_in_a_slash_reads_as_everything_under_it(self):
        # v4 G2 (F6): the `/` at the end is not dropped silently
        path = self.project("## grade-gates\ngate: scripts/\ngate: ./src/gate/\n")
        self.assertEqual((["scripts/**", "src/gate/**"], [], []), self.rl.grade_gates(None, path))

    def test_no_section_or_no_file_is_no_gate(self):
        self.assertEqual(([], [], []), self.rl.grade_gates(None, None))
        self.assertEqual(([], [], []), self.rl.grade_gates(None, self.project("## paths\nrecords_root: .improve\n")))

    def test_a_wrong_line_is_a_problem_with_its_line_number(self):
        for line, why in (("path: scripts/x.py", "not a `gate: <glob>` line"), ("- gate: scripts/x.py", "not a"),
                          ("gate:", "empty"), ("gate:   ", "empty"), ("gate: /etc/x.py", "absolute"),
                          ("gate: ~/x.py", "absolute"), ("gate: scripts/../x.py", ".."), ("gate: ..", ".."),
                          ("some words", "not a"), ("gate: scripts/x.py # memo", "space"),
                          ("gate: my scripts/*.py", "space")):
            with self.subTest(line=line):
                globs, _, problems = self.rl.grade_gates(None, self.project(
                    f"# rules\n## grade-gates\ngate: scripts/a.py\n{line}\n"))
                self.assertEqual(1, len(problems), problems)
                self.assertIn("line 4", problems[0])
                self.assertIn(why, problems[0])

    def test_the_user_layer_section_is_not_read_and_gives_a_note(self):
        user = self.user("## grade-gates\ngate: scripts/x.py\n")
        globs, notes, problems = self.rl.grade_gates(user, None)
        self.assertEqual(([], []), (globs, problems))
        self.assertEqual(1, len(notes), notes)
        self.assertIn("only the project layer", notes[0])
        globs, notes, _ = self.rl.grade_gates(user, self.project("## grade-gates\ngate: src/a.py\n"))
        self.assertEqual(["src/a.py"], globs)
        self.assertEqual(1, len(notes))

    def test_an_unreadable_project_file_or_the_older_name_is_a_problem(self):
        bad = self.put(self.repo / NEW, "")
        bad.write_bytes(b"## grade-gates\ngate: \xff\n")
        self.assertTrue(self.rl.grade_gates(None, bad)[2])
        legacy = self.put(self.repo / LEGACY, "## grade-gates\ngate: scripts/x.py\n")
        globs, _, problems = self.rl.grade_gates(None, legacy)
        self.assertEqual([], globs)
        self.assertTrue(problems)

    def test_live_gate_is_read_by_the_same_rules_and_an_empty_section_gives_a_note(self):
        path = self.project("## grade-gates\ngate: scripts/x.py\n\n## live-gate\nlive: ./scripts/\nlive: skills/**\n")
        self.assertEqual((["scripts/**", "skills/**"], [], []), self.rl.live_gates(None, path))
        self.assertEqual((["scripts/x.py"], [], []), self.rl.grade_gates(None, path))
        self.assertEqual(([], [], []), self.rl.live_gates(None, None))
        globs, notes, problems = self.rl.live_gates(None, self.project("## live-gate\nlive: a.py\ngate: b.py\n"))
        self.assertEqual(([], [], 1), (globs, notes, len(problems)))
        self.assertIn("line 3: not a `live: <glob>` line", problems[0])
        globs, notes, problems = self.rl.live_gates(None, self.project("## live-gate\n\n"))
        self.assertEqual(([], [], 1), (globs, problems, len(notes)))
        self.assertIn("holds no `live: <glob>` line", notes[0])
        legacy = self.put(self.repo / LEGACY, "## live-gate\n")
        self.assertTrue(self.rl.live_gates(None, legacy)[2])

    def test_live_gate_stands_in_the_tracked_file_and_the_points_table_marks_it(self):
        self.init_repo()
        self.put(self.repo / ".claude" / "devenv.md", "## live-gate\nlive: scripts/**\n")

        def row():
            found = self.rl.points(self.repo, self.home)[0]
            return next(r[1:4] for r in found if r[0] == "live-gate")
        self.assertEqual(("set (1 line)", "project: none, tracked: set", "user: none"), row())
        self.put(self.repo / ".claude" / "devenv.md", "## live-gate\nnot a live line\n")
        self.assertTrue(row()[0].startswith("invalid: "), row())


TRACKED = ".claude/devenv.md"


class TrackedFileTests(Case):
    """C-45: `## paths` and `## grade-gates` may stand in the tracked project file `.claude/devenv.md` of the main
    worktree; the local project file wins a section it holds, and no other section is read from the tracked file."""

    def setUp(self):
        super().setUp()
        self.init_repo()

    def tracked(self, text, repo=None):
        return self.put((repo or self.repo) / TRACKED, text)

    def local(self, text):
        return self.put(self.repo / NEW, text)

    def test_the_tracked_file_alone_gives_both_sections(self):
        tracked = self.tracked("A file of repository facts.\n\n## paths\nrecords_root: .improve\n\n"
                               "## grade-gates\ngate: scripts/a.py\ngate: scripts/b/\n")
        self.assertEqual(tracked, self.rl.tracked_file(self.repo))
        values, warns = self.rl.paths([None, None], tracked=tracked)
        self.assertEqual([], warns)
        self.assertEqual((".improve", "project"), values["records_root"])
        self.assertEqual(("scratch", "engine"), values["artifacts_root"])
        self.assertEqual((["scripts/a.py", "scripts/b/**"], [], []), self.rl.grade_gates(None, None, tracked))
        found = self.rl.describe_paths(self.repo, self.home)
        self.assertEqual((".improve", "project"), found["values"]["records_root"])
        self.assertEqual([], found["issues"])
        proc = self.run_cli("paths", str(self.repo), "--key", "records_root", "--strict")
        self.assertEqual((0, f"{self.repo / '.improve'}\n"), (proc.returncode, proc.stdout), proc.stderr)

    def test_the_local_file_wins_a_section_it_holds_whole(self):
        tracked = self.tracked("## paths\nrecords_root: .improve\nledger: t.tsv\n\n"
                               "## grade-gates\ngate: scripts/a.py\n")
        local = self.local("## paths\nimprove_root: work\n\n## grade-gates\ngate: src/b.py\n")
        values, _ = self.rl.paths([None, local], tracked=tracked)
        self.assertEqual({"improve_root": ("work", "project"), "artifacts_root": ("scratch", "engine"),
                          "records_root": (".claude/reports", "engine")}, values,
                         "the tracked section is not read at all, key by key or otherwise")
        self.assertEqual(["src/b.py"], self.rl.grade_gates(None, local, tracked)[0])
        self.assertEqual(("work", "project"), self.rl.describe_paths(self.repo, self.home)["values"]["improve_root"])
        self.assertNotIn("ledger", self.rl.describe_paths(self.repo, self.home)["values"])

    def test_a_local_section_that_hides_the_tracked_one_says_so(self):
        # fix pass 1 (judge M): an empty local section still wins whole; a note names both files
        tracked = self.tracked("## paths\nrecords_root: .improve\n\n## grade-gates\ngate: scripts/a.py\n")
        local = self.local("## grade-gates\n\n## paths\n")
        globs, notes, problems = self.rl.grade_gates(None, local, tracked)
        self.assertEqual(([], []), (globs, problems), "the local section is still the one read")
        self.assertEqual([f"`## grade-gates` in {tracked} is not read; {local} holds the section"], notes)
        found = self.rl.describe_paths(self.repo, self.home)
        self.assertEqual((".claude/reports", "engine"), found["values"]["records_root"])
        self.assertEqual([f"WARNING: paths: `## paths` in {tracked} is not read; {local} holds the section"],
                         found["warnings"])
        self.assertEqual([], found["issues"], "a warning, not a --strict stop")

    def test_no_local_section_gives_no_hiding_note(self):
        tracked = self.tracked("## paths\nrecords_root: .improve\n\n## grade-gates\ngate: scripts/a.py\n")
        local = self.local("## lanes\nimplement: t-impl\n")
        self.assertEqual((["scripts/a.py"], [], []), self.rl.grade_gates(None, local, tracked))
        self.assertEqual([], self.rl.describe_paths(self.repo, self.home)["warnings"])
        self.tracked("A file without the two sections.\n")
        self.local("## grade-gates\ngate: src/b.py\n\n## paths\nimprove_root: work\n")
        self.assertEqual([], self.rl.grade_gates(None, local, self.rl.tracked_file(self.repo))[1])
        self.assertEqual([], self.rl.describe_paths(self.repo, self.home)["warnings"])

    def test_a_local_file_without_the_section_leaves_it_to_the_tracked_file(self):
        tracked = self.tracked("## paths\nrecords_root: .improve\n\n## grade-gates\ngate: scripts/a.py\n")
        local = self.local("## lanes\nimplement: t-impl\n")
        self.assertEqual((".improve", "project"), self.rl.paths([None, local], tracked=tracked)[0]["records_root"])
        self.assertEqual(["scripts/a.py"], self.rl.grade_gates(None, local, tracked)[0])
        only_paths = self.local("## paths\nimprove_root: work\n")  # holds paths only: grade-gates stays tracked
        self.assertEqual(["scripts/a.py"], self.rl.grade_gates(None, only_paths, tracked)[0])
        self.assertEqual((".claude/reports", "engine"),
                         self.rl.paths([None, only_paths], tracked=tracked)[0]["records_root"])

    def test_the_user_layer_stays_below_the_project_layer_key_by_key(self):
        user = self.put(self.home / NEW, "## paths\nimprove_root: u\nartifacts_root: ua\n\n"
                                          "## grade-gates\ngate: x.py\n")
        tracked = self.tracked("## paths\nimprove_root: t\n")
        values, _ = self.rl.paths([user, None], tracked=tracked)
        self.assertEqual(("t", "project"), values["improve_root"])
        self.assertEqual(("ua", "user"), values["artifacts_root"])
        self.assertEqual(("t", "project"), self.rl.describe_paths(self.repo, self.home)["values"]["improve_root"])
        globs, notes, problems = self.rl.grade_gates(user, None, self.tracked("## grade-gates\ngate: y.py\n"))
        self.assertEqual((["y.py"], []), (globs, problems))
        self.assertEqual(1, len(notes), "the user layer's section is still not read")

    def test_no_tracked_file_leaves_everything_as_it_was(self):
        self.assertIsNone(self.rl.tracked_file(self.repo))
        local = self.local("## paths\nimprove_root: work\n\n## grade-gates\ngate: src/b.py\n")
        self.assertEqual(self.rl.paths([None, local]), self.rl.paths([None, local], tracked=None))
        self.assertEqual(self.rl.grade_gates(None, local), self.rl.grade_gates(None, local, None))
        self.assertEqual(([], [], []), self.rl.grade_gates(None, None, None))

    def test_a_linked_worktree_reads_the_main_worktrees_tracked_file(self):
        tree = self.tmp / "linked"
        self.git("worktree", "add", "-q", "-b", "side", str(tree))
        main = self.tracked("## paths\nrecords_root: .improve\n\n## grade-gates\ngate: scripts/a.py\n")
        self.tracked("## paths\nrecords_root: lowered\n\n## grade-gates\ngate: nothing/\n", repo=tree)
        self.assertEqual(main, self.rl.tracked_file(tree, self.repo))
        self.assertEqual(main, self.rl.tracked_file(self.repo))
        self.assertEqual((".improve", "project"), self.rl.describe_paths(tree, self.home)["values"]["records_root"])
        self.assertEqual((".improve", "project"),
                         self.rl.describe_paths(tree, self.home, main_worktree=True)["values"]["records_root"])
        (self.repo / TRACKED).unlink()
        self.assertIsNone(self.rl.tracked_file(tree, self.repo), "the worktree's own copy is never read")
        self.assertEqual((".claude/reports", "engine"),
                         self.rl.describe_paths(tree, self.home)["values"]["records_root"])

    def test_a_problem_in_the_tracked_file_names_that_file(self):
        tracked = self.tracked("## paths\nrecords_root: /abs\n\n## grade-gates\ngate: ../x.py\n")
        values, warns = self.rl.paths([None, None], tracked=tracked)
        self.assertEqual((".claude/reports", "engine"), values["records_root"])
        self.assertEqual(1, len(warns), warns)
        self.assertIn(f"in {tracked}:", warns[0])
        globs, _, problems = self.rl.grade_gates(None, None, tracked)
        self.assertEqual([], globs)
        self.assertEqual([f"`## grade-gates` in {tracked} line 5: the glob has a .. part"], problems)
        proc = self.run_cli("paths", str(self.repo), "--strict")
        self.assertEqual(3, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(f"project layer {tracked}", proc.stderr)

    def test_no_other_section_is_read_from_the_tracked_file(self):
        self.tracked("## naming\ndescription: required\n\n## second-judgment\nlane: judge-med\n\n"
                     "## lean-limits\nread_lines: 10\n\n## priority\n1. a: b\n")
        self.assertEqual((None, []), self.rl.project_file(self.repo), "the tracked file is no project layer file")
        project = self.rl.project_file(self.repo)[0]
        self.assertFalse(self.rl.naming(None, project)[0])
        self.assertEqual(self.rl.DEFAULT_LIMITS, self.rl.limits([None, project])[0])
        self.assertEqual(self.rl.SECOND_JUDGMENT_DEFAULT, self.rl.second_judgment(None, project)[0])
        self.assertIsNone(self.rl.priority(None, project)[0])

    def test_outside_git_no_tracked_file_is_read(self):
        plain = self.tmp / "plain"
        self.tracked("## paths\nrecords_root: .improve\n", repo=plain)
        self.assertEqual((".claude/reports", "engine"),
                         self.rl.describe_paths(plain, self.home)["values"]["records_root"])


if __name__ == "__main__":
    unittest.main()
