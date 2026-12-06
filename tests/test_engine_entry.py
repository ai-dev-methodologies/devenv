"""Tests for the fixed entry script the baseline places at ~/.claude/scripts/devenv_engine.py.

Every run uses a fake home with a fake installed_plugins.json that points at a stub engine, so no test depends
on what is installed on this machine. The entry script reads only HOME; it has no test-only argument.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENTRY = ROOT / "baseline" / "files" / "scripts" / "devenv_engine.py"
STUB = '''import json, os, sys
args = sys.argv[1:]
print(json.dumps({"script": os.path.basename(__file__), "args": args, "exe": sys.executable}))
print("stub stderr", file=sys.stderr)
code = int(args[args.index("--exit") + 1]) if "--exit" in args else 0
sys.exit(code)
'''


class EntryCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude" / "plugins").mkdir(parents=True)
        self.engine = self.tmp / "engine"
        (self.engine / "scripts").mkdir(parents=True)
        for name in ("rules_layer.py", "review_exempt.py", "agent_def.py", "lane_ledger.py", "review_rounds.py"):
            (self.engine / "scripts" / name).write_text(STUB, encoding="utf-8")
        self.record({"devenv@devenv": [{"scope": "user", "installPath": str(self.engine), "version": "x"}]})

    def record(self, plugins, raw=None):
        path = self.home / ".claude" / "plugins" / "installed_plugins.json"
        path.write_text(raw if raw is not None else json.dumps({"version": 2, "plugins": plugins}), encoding="utf-8")
        return path

    def run_entry(self, *args, python=None):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        return subprocess.run([python or sys.executable, str(ENTRY), *args], capture_output=True, text=True,
                              encoding="utf-8", env=env, cwd=str(self.tmp), timeout=60)


class DelegationTests(EntryCase):
    def test_paths_runs_the_engine_resolver_with_the_same_python(self):
        proc = self.run_entry("paths", "/some dir", "--key", "a b", "--note", "it's \"quoted\"")
        self.assertEqual(0, proc.returncode, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual("rules_layer.py", out["script"])
        self.assertEqual(["paths", "/some dir", "--key", "a b", "--note", "it's \"quoted\""], out["args"])
        same = os.path.samefile
        self.assertTrue(same(sys.executable, out["exe"]), (sys.executable, out["exe"]))
        # Through a symbolic link: some builds (a macOS framework Python such as Homebrew's) report the link's
        # target in sys.executable, others the link, so the check is on the file, not the path text.
        link = self.tmp / "bin" / "python-under-test"
        link.parent.mkdir()
        link.symlink_to(sys.executable)
        out = json.loads(self.run_entry("paths", ".", python=str(link)).stdout)
        self.assertTrue(same(link, out["exe"]), f"the engine runs with the interpreter that ran the entry script: "
                                                  f"{out['exe']} is not {link}")
        other = self.tmp / "bin" / "not-python"
        other.write_text("", encoding="utf-8")
        self.assertFalse(same(other, out["exe"]), "the file check tells two files apart")
        self.assertEqual("stub stderr\n", proc.stderr)

    def test_priority_and_points_run_the_rules_layer(self):
        for command in ("priority", "points"):
            with self.subTest(command):
                proc = self.run_entry(command, "/some repo", "--home", "/h")
                self.assertEqual(0, proc.returncode, proc.stderr)
                out = json.loads(proc.stdout)
                self.assertEqual(("rules_layer.py", [command, "/some repo", "--home", "/h"]),
                                 (out["script"], out["args"]))
                self.assertEqual(2, self.run_entry(command, ".", "--exit", "2").returncode)

    def test_review_runs_the_round_ledger_script(self):
        proc = self.run_entry("review", "record", "/repo", "/repo/plan-review-verdict.md")
        self.assertEqual(0, proc.returncode, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual("review_rounds.py", out["script"])
        self.assertEqual(["record", "/repo", "/repo/plan-review-verdict.md"], out["args"])
        for code in (2, 3, 5):
            self.assertEqual(code, self.run_entry("review", "status", ".", "--exit", str(code)).returncode)

    def test_exemption_commands_run_the_exemption_script(self):
        for command, lead in (("exempt-record", "record"), ("exempt-check", "check")):
            with self.subTest(command):
                proc = self.run_entry(command, "/repo", "--key", "k", "--round", "4")
                self.assertEqual(0, proc.returncode, proc.stderr)
                out = json.loads(proc.stdout)
                self.assertEqual("review_exempt.py", out["script"])
                self.assertEqual([lead, "/repo", "--key", "k", "--round", "4"], out["args"])
        for code in (1, 3, 5, 6, 7):
            self.assertEqual(code, self.run_entry("exempt-check", ".", "--exit", str(code)).returncode)

    def test_agent_def_runs_the_definition_lookup(self):
        proc = self.run_entry("agent-def", "a", "kit:b", "--cwd", "/repo")
        self.assertEqual(0, proc.returncode, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(("agent_def.py", ["a", "kit:b", "--cwd", "/repo"]), (out["script"], out["args"]))
        self.assertEqual(5, self.run_entry("agent-def", "--all", "--exit", "5").returncode)

    def test_lanes_runs_the_lane_ledger(self):
        proc = self.run_entry("lanes", "add", "wu 2", "--blocker", "lane", "--evidence", "wu-1")
        self.assertEqual(0, proc.returncode, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(("lane_ledger.py", ["add", "wu 2", "--blocker", "lane", "--evidence", "wu-1"]),
                         (out["script"], out["args"]))
        for code in (3, 5, 6):
            self.assertEqual(code, self.run_entry("lanes", "check", "--exit", str(code)).returncode)

    def test_records_runs_the_records_tool(self):
        with (self.engine / "scripts" / "records.py").open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(STUB)
        proc = self.run_entry("records", "add", "/some repo", "engine", "plan a", "Completed", "a | b")
        self.assertEqual(0, proc.returncode, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(("records.py", ["add", "/some repo", "engine", "plan a", "Completed", "a | b"]),
                         (out["script"], out["args"]))
        for code in (1, 2, 3, 5, 6):
            self.assertEqual(code, self.run_entry("records", "check", ".", "engine", "--exit", str(code)).returncode)
        self.assertEqual(2, self.run_entry("--gate", "records", "check", ".", "engine", "--exit", "5").returncode)

    def test_dispatch_runs_the_order_check(self):
        with (self.engine / "scripts" / "dispatch_check.py").open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(STUB)
        proc = self.run_entry("dispatch", "order", "--dry-run", "/some repo/.improve/engine/a b-order.md")
        self.assertEqual(0, proc.returncode, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(("dispatch_check.py", ["order", "--dry-run", "/some repo/.improve/engine/a b-order.md"]),
                         (out["script"], out["args"]))
        for code in (2, 3, 6):
            self.assertEqual(code, self.run_entry("dispatch", "audit", ".", "--exit", str(code)).returncode)
        proc = self.run_entry("--gate", "dispatch", "order", "x-order.md", "--exit", "6")
        self.assertEqual(2, proc.returncode)
        self.assertIn("devenv_engine: --gate: dispatch exited 6; refused", proc.stderr)

    def test_publish_check_runs_the_push_check(self):
        with (self.engine / "scripts" / "publish_check.py").open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(STUB)
        proc = self.run_entry("publish-check", "--base", "origin/main", "--email", "a b", "--no-engine-repo")
        self.assertEqual(0, proc.returncode, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(("publish_check.py", ["--base", "origin/main", "--email", "a b", "--no-engine-repo"]),
                         (out["script"], out["args"]))
        for code in (2, 3, 6):
            self.assertEqual(code, self.run_entry("publish-check", "--exit", str(code)).returncode)
        proc = self.run_entry("--gate", "publish-check", "--exit", "6")
        self.assertEqual(2, proc.returncode)
        self.assertIn("devenv_engine: --gate: publish-check exited 6; refused", proc.stderr)

    def test_exit_code_and_streams_pass_through(self):
        for code in (0, 1, 2, 3):
            with self.subTest(code=code):
                proc = self.run_entry("paths", ".", "--exit", str(code))
                self.assertEqual(code, proc.returncode)
                self.assertTrue(proc.stdout.startswith("{"))

    def test_commands_outside_the_list_are_refused(self):
        for args in (("doctor.py",), ("../../x",), ("init-project", "."), ()):
            with self.subTest(args):
                proc = self.run_entry(*args)
                self.assertEqual(2, proc.returncode)
                self.assertEqual("", proc.stdout)
                self.assertTrue(proc.stderr.startswith("devenv_engine: "), proc.stderr)


class GateModeTests(EntryCase):
    """`--gate`: a PreToolUse hook blocks only on exit 2, so every exit but 0 becomes 2 with a reason line."""

    def test_zero_passes_unchanged(self):
        proc = self.run_entry("--gate", "paths", ".")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("rules_layer.py", json.loads(proc.stdout)["script"])

    def test_every_other_exit_becomes_2_with_a_reason(self):
        for code in (1, 3, 5, 6, 7):
            with self.subTest(code=code):
                proc = self.run_entry("--gate", "exempt-check", ".", "--exit", str(code))
                self.assertEqual(2, proc.returncode)
                self.assertIn("stub stderr", proc.stderr)
                self.assertIn(f"devenv_engine: --gate: exempt-check exited {code}; refused", proc.stderr)

    def test_an_error_of_the_entry_itself_is_a_refusal(self):  # final review M2
        plugins = self.home / ".claude" / "plugins"
        plugins.chmod(0)
        self.addCleanup(plugins.chmod, 0o755)
        proc = self.run_entry("--gate", "paths", ".")
        self.assertEqual(2, proc.returncode, proc.stderr)
        self.assertIn("refused", proc.stderr)

    def test_a_path_error_of_the_entry_is_a_refusal(self):  # cross review 4-1: an OSError in the path check
        self.record({"devenv@devenv": [{"scope": "user", "installPath": "/" + "x" * 300}]})
        proc = self.run_entry("--gate", "paths", ".")
        self.assertEqual(2, proc.returncode, proc.stderr)
        self.assertIn("refused", proc.stderr)

    def test_lanes_exits_but_0_become_2(self):
        for code in (1, 2, 3, 5, 6):
            with self.subTest(lanes=code):
                proc = self.run_entry("--gate", "lanes", "check", "--exit", str(code))
                self.assertEqual(2, proc.returncode)
                self.assertIn(f"devenv_engine: --gate: lanes exited {code}; refused", proc.stderr)
        self.assertEqual(0, self.run_entry("--gate", "lanes", "check").returncode)

    def test_engine_not_found_and_usage_are_refusals(self):
        (self.home / ".claude" / "plugins" / "installed_plugins.json").unlink()
        proc = self.run_entry("--gate", "paths", ".")
        self.assertEqual(2, proc.returncode)
        self.assertIn("engine not found", proc.stderr)
        self.assertIn("exited 4; refused", proc.stderr)
        for args in (("--gate",), ("--gate", "nope")):
            with self.subTest(args):
                self.assertEqual(2, self.run_entry(*args).returncode)

    def test_without_the_flag_codes_pass_through(self):
        self.assertEqual(5, self.run_entry("exempt-check", ".", "--exit", "5").returncode)


class NotFoundTests(EntryCase):
    def assert_not_found(self, reason):
        proc = self.run_entry("paths", ".")
        self.assertEqual((4, ""), (proc.returncode, proc.stdout))
        self.assertEqual(1, len(proc.stderr.strip().splitlines()), proc.stderr)
        self.assertIn(reason, proc.stderr)

    def test_no_install_record(self):
        (self.home / ".claude" / "plugins" / "installed_plugins.json").unlink()
        self.assert_not_found("no install record")

    def test_broken_install_record(self):
        self.record(None, raw="{not json")
        self.assert_not_found("install record unreadable")
        self.record(None, raw='{"plugins": []}')
        self.assert_not_found("install record unreadable")

    def test_no_entry(self):
        self.record({"other@x": [{"scope": "user", "installPath": str(self.engine)}]})
        self.assert_not_found("no devenv entry")

    def test_more_than_one_entry(self):
        other = {"scope": "user", "installPath": str(self.tmp / "other")}
        self.record({"devenv@devenv": [{"scope": "user", "installPath": str(self.engine)}, other]})
        self.assert_not_found("2 devenv entries")

    def test_one_user_entry_among_project_entries_is_chosen(self):
        project = {"scope": "project", "projectPath": "/p", "installPath": str(self.tmp / "other")}
        self.record({"devenv@devenv": [project, {"scope": "user", "installPath": str(self.engine)}]})
        self.assertEqual(0, self.run_entry("paths", ".").returncode)

    def test_script_missing_at_the_install_path(self):
        (self.engine / "scripts" / "rules_layer.py").unlink()
        self.assert_not_found("engine script missing")
        self.record({"devenv@devenv": [{"scope": "user"}]})
        self.assert_not_found("engine script missing")

    def assert_one_line_not_found(self):
        proc = self.run_entry("paths", ".")
        self.assertEqual((4, ""), (proc.returncode, proc.stdout), proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(1, len(proc.stderr.strip().splitlines()), proc.stderr)
        self.assertTrue(proc.stderr.startswith("devenv_engine: engine not found:"), proc.stderr)

    def test_a_path_error_without_the_gate_is_engine_not_found(self):  # cross review round 2 ④-6
        self.record({"devenv@devenv": [{"scope": "user", "installPath": "/" + "x" * 300}]})
        self.assert_one_line_not_found()

    def test_an_unreadable_plugins_folder_without_the_gate_is_engine_not_found(self):
        plugins = self.home / ".claude" / "plugins"
        plugins.chmod(0)
        self.addCleanup(plugins.chmod, 0o755)
        self.assert_one_line_not_found()


if __name__ == "__main__":
    unittest.main()
