"""doctor.py: static checks, the replay of every registered hook, live firing, developer mode and the skill.

Every check id gets a passing input and a WARN or FAIL input. The replay runs against a copy of the plugin
whose hook scripts or registration are broken on purpose (mutations both ways): a clean copy passes, a
hook that blocks everything, blocks nothing, drops a key from the Bash replacement, a misspelled script in
hooks.json and a missing interpreter all fail. Homes, projects and plugin copies live in temporary folders.
"""
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_docs

ROOT = Path(__file__).resolve().parent.parent
DOCTOR = ROOT / "scripts" / "doctor.py"
SKILL = ROOT / "skills" / "doctor" / "SKILL.md"
SCOPE = "(proves: script, interpreter, registered command line)"
LINE = re.compile(r"^DOCTOR (\S+) (PASS|WARN|FAIL|SKIP) (.*)$")
SUMMARY = re.compile(r"^DOCTOR summary pass=(\d+) warn=(\d+) fail=(\d+) skip=(\d+)$")
REPLAY_IDS = ("replay-session-start", "replay-read", "replay-handback", "replay-bash", "replay-stop", "replay-context",
              "replay-prompt", "replay-subagent-start", "replay-agent", "replay-tasks", "replay-skill-typed",
              "replay-skill-model")
LIVE_IDS = ("live-session-start", "live-read", "live-handback", "live-bash", "live-stop")


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_SAVED_CONFIG_DIR = {}


def setUpModule():
    """A developer's own CLAUDE_CONFIG_DIR must not make a run here write copies into the real configuration folder."""
    _SAVED_CONFIG_DIR.update({k: v for k, v in os.environ.items() if k == "CLAUDE_CONFIG_DIR"})
    os.environ.pop("CLAUDE_CONFIG_DIR", None)


def tearDownModule():
    os.environ.update(_SAVED_CONFIG_DIR)


doctor = load(DOCTOR, "doctor_under_test")
VERSION = load(ROOT / "scripts" / "run_log.py", "run_log_for_doctor_test").VERSION


def plugin_copy(dst: Path) -> Path:
    for name in ("scripts", "hooks", "skills", ".claude-plugin", "bin", "baseline"):
        shutil.copytree(ROOT / name, dst / name, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(ROOT / "CHANGELOG.md", dst / "CHANGELOG.md")
    return dst


def align_versions(plugin: Path) -> None:
    manifest = plugin / ".claude-plugin" / "plugin.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["version"] = VERSION
    manifest.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def mutate(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"mutation anchor missing in {path.name}: {old!r}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def by_id(results):
    return {r.id: r for r in results}


class DoctorCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doctor-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.claude = self.home / ".claude"
        self.claude.mkdir(parents=True)
        self.proj = self.tmp / "proj"
        self.proj.mkdir()
        self.plugin = ROOT

    def ctx(self, **kw):
        values = dict(home=self.home, cwd=self.proj, python=sys.executable, plugin_root=self.plugin)
        values.update(kw)
        return doctor.Context(**values)

    def static(self, **kw):
        return by_id(doctor.static_checks(self.ctx(**kw)))

    def write(self, path: Path, text: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def git_init(self, folder: Path):
        subprocess.run(["git", "init", "-q", str(folder)], check=True, capture_output=True)


# --- static checks ---------------------------------------------------------------------------------------
class PythonVersionTests(DoctorCase):
    def test_this_interpreter_passes(self):
        r = self.static()["python-version"]
        self.assertEqual("PASS", r.status, r.evidence)

    def test_old_interpreter_fails(self):
        fake = self.write(self.tmp / "python3.9", "#!/bin/sh\necho 3.9.18\n")
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        r = self.static(python=str(fake))["python-version"]
        self.assertEqual("FAIL", r.status)
        self.assertIn("3.9.18", r.evidence)

    def test_missing_interpreter_fails(self):
        r = self.static(python=str(self.tmp / "no-such-python"))["python-version"]
        self.assertEqual("FAIL", r.status)
        self.assertIn("not found", r.evidence)


class PluginVersionTests(DoctorCase):
    def test_three_equal_values_pass_and_a_different_one_fails(self):
        self.plugin = plugin_copy(self.tmp / "plugin")
        align_versions(self.plugin)
        self.assertEqual("PASS", self.static()["plugin-version"].status)
        manifest = self.plugin / ".claude-plugin" / "plugin.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["version"] = "0.0.1"
        manifest.write_text(json.dumps(data), encoding="utf-8")
        r = self.static()["plugin-version"]
        self.assertEqual("FAIL", r.status)
        self.assertIn("0.0.1", r.evidence)


class HookScriptTests(DoctorCase):
    def test_registered_scripts_exist(self):
        self.assertEqual("PASS", self.static()["hook-scripts"].status)

    def test_misspelled_script_fails(self):
        self.plugin = plugin_copy(self.tmp / "plugin")
        mutate(self.plugin / "hooks" / "hooks.json", "scripts/hook_read.py", "scripts/hook_reed.py")
        r = self.static()["hook-scripts"]
        self.assertEqual("FAIL", r.status)
        self.assertIn("hook_reed.py", r.evidence)


class SkillDescriptionTests(DoctorCase):
    def test_short_descriptions_pass_and_a_long_one_fails(self):
        self.assertEqual("PASS", self.static()["skill-description"].status)
        self.plugin = plugin_copy(self.tmp / "plugin")
        mutate(self.plugin / "skills" / "cycle" / "SKILL.md", "description: ", "description: " + "x" * 300)
        r = self.static()["skill-description"]
        self.assertEqual("FAIL", r.status)
        self.assertIn("cycle", r.evidence)


class StateFileTests(DoctorCase):
    def test_missing_files_pass(self):
        found = self.static()
        self.assertEqual("PASS", found["lean-state"].status)
        self.assertEqual("PASS", found["dev-state"].status)

    def test_unreadable_files_fail(self):
        self.write(self.claude / "state" / "lean-mode.json", "{not json")
        self.write(self.claude / "state" / "devenv-dev.json", '{"on": "yes"}')
        found = self.static()
        self.assertEqual("FAIL", found["lean-state"].status)
        self.assertEqual("FAIL", found["dev-state"].status)


class RulesLayerTests(DoctorCase):
    def test_clean_layers_pass(self):
        found = self.static()
        for cid in ("rules-both-files", "rules-sections", "rules-limits"):
            self.assertEqual("PASS", found[cid].status, cid)

    def test_both_user_files_warn(self):
        self.write(self.claude / "devenv.local.md", "# user\n")
        self.write(self.claude / "handoff-rules.local.md", "# old\n")
        r = self.static()["rules-both-files"]
        self.assertEqual("WARN", r.status)
        self.assertIn("both", r.evidence)

    def test_section_outside_override_points_warns(self):
        self.git_init(self.proj)
        self.write(self.proj / ".claude" / "devenv.local.md", "## bogus-section\n")
        r = self.static()["rules-sections"]
        self.assertEqual("WARN", r.status)
        self.assertIn("bogus-section", r.evidence)

    def test_bad_limit_warns(self):
        self.write(self.claude / "devenv.local.md", "## lean-limits\nread_lines: many\n")
        r = self.static()["rules-limits"]
        self.assertEqual("WARN", r.status)
        self.assertIn("read_lines", r.evidence)

    def test_limit_over_the_cap_warns(self):
        self.write(self.claude / "devenv.local.md", "## lean-limits\nreturn_lines: 1000\n")
        r = self.static()["rules-limits"]
        self.assertEqual("WARN", r.status)
        self.assertIn("over the cap 120", r.evidence)


class ContextGuardCheckTests(DoctorCase):
    def test_registered_with_default_values_passes(self):
        r = self.static()["context-guard"]
        self.assertEqual("PASS", r.status, r.evidence)
        self.assertIn("warn=70 block=94 max-blocks=2 window=automatic", r.evidence)

    def test_values_from_the_user_layer_are_shown(self):
        self.write(self.claude / "devenv.local.md", "## context-guard\nwarn: 60\nblock: 80\nwindow: 200000\n")
        r = self.static()["context-guard"]
        self.assertEqual("PASS", r.status, r.evidence)
        self.assertIn("warn=60 block=80 max-blocks=2 window=200000", r.evidence)
        self.write(self.claude / "devenv.local.md", "## context-guard\nwarn: 60\nblock: 90\nwindow: 200000\n")
        r = self.static()["context-guard"]
        self.assertEqual("WARN", r.status, r.evidence)  # 90 is past auto-compaction on a 200,000-token window
        self.assertIn("block 90 is lowered to 81", r.evidence)

    def test_bad_value_warns(self):
        self.write(self.claude / "devenv.local.md", "## context-guard\nblock: 99\n")
        r = self.static()["context-guard"]
        self.assertEqual("WARN", r.status)
        self.assertIn("block", r.evidence)
        self.assertIn("using 94", r.evidence)

    def test_off_warns(self):
        self.write(self.claude / "devenv.local.md", "## context-guard\noff: true\n")
        r = self.static()["context-guard"]
        self.assertEqual("WARN", r.status)
        self.assertIn("off: true", r.evidence)

    def test_project_layer_section_warns_as_not_applied(self):
        self.git_init(self.proj)
        self.write(self.proj / ".claude" / "devenv.local.md", "## context-guard\noff: true\n")
        r = self.static()["context-guard"]
        self.assertEqual("WARN", r.status)
        self.assertIn("not applied", r.evidence)

    def test_effective_levels_are_shown(self):
        r = self.static()["context-guard"]
        self.assertIn("effective block: 94 on a 1000000-token window, 81 on 200000", r.evidence)

    def test_block_above_the_compaction_point_warns_that_it_is_lowered(self):
        self.write(self.claude / "devenv.local.md", "## context-guard\nblock: 97\n")
        r = self.static()["context-guard"]
        self.assertEqual("WARN", r.status)
        self.assertIn("block 97 is lowered", r.evidence)

    def test_unreadable_settings_warn_and_say_the_window_point_is_used(self):
        self.write(self.claude / "settings.json", "{not json")
        r = self.static()["context-guard"]
        self.assertEqual("WARN", r.status)
        self.assertIn("settings.json unreadable", r.evidence)
        self.assertIn("effective block: 94 on a 1000000-token window, 81 on 200000", r.evidence)

    def test_per_model_auto_compact_windows_are_checked(self):
        self.write(self.claude / "settings.json",
                   '{"modelSettings": {"claude-haiku-4-5": {"autoCompactWindow": 150000}, '
                   '"claude-opus-5-5": {"autoCompactWindow": "lots"}}}')
        r = self.static()["context-guard"]
        self.assertEqual("WARN", r.status)
        self.assertIn("claude-haiku-4-5: block 56", r.evidence)
        self.assertIn("claude-opus-5-5: autoCompactWindow 'lots' not understood", r.evidence)

    def test_missing_registration_fails(self):
        self.plugin = plugin_copy(self.tmp / "plugin")
        mutate(self.plugin / "hooks" / "hooks.json", "scripts/hook_context.py", "scripts/hook_contxt.py")
        r = self.static()["context-guard"]
        self.assertEqual("FAIL", r.status)
        self.assertIn("hook_context.py", r.evidence)


class LaneLedgerCheckTests(DoctorCase):
    def test_default_values_pass(self):
        r = self.static()["lane-ledger"]
        self.assertEqual("PASS", r.status, r.evidence)
        self.assertIn("declared-minutes=60 declared-renewals=2 busy-minutes=10 stale-minutes=30", r.evidence)

    def test_user_values_are_shown_and_off_warns(self):
        self.write(self.claude / "devenv.local.md", "## lane-ledger\ndeclared-minutes: 90\n")
        r = self.static()["lane-ledger"]
        self.assertEqual("PASS", r.status, r.evidence)
        self.assertIn("declared-minutes=90", r.evidence)
        self.write(self.claude / "devenv.local.md", "## lane-ledger\noff: true\n")
        r = self.static()["lane-ledger"]
        self.assertEqual("WARN", r.status)
        self.assertIn("off: true", r.evidence)

    def test_project_loosening_warns_as_not_applied(self):
        self.git_init(self.proj)
        self.write(self.proj / ".claude" / "devenv.local.md", "## lane-ledger\noff: true\nbusy-minutes: 30\n")
        r = self.static()["lane-ledger"]
        self.assertEqual("WARN", r.status)
        self.assertIn("busy-minutes", r.evidence)
        self.assertIn("busy-minutes=10", r.evidence)


class ProjectOffCheckTests(DoctorCase):
    def test_no_section_passes(self):
        r = self.static()["project-off"]
        self.assertEqual(("PASS", "no repository listed"), (r.status, r.evidence))

    def test_listed_repositories_are_shown_and_this_one_warns(self):
        self.git_init(self.proj)
        other = self.tmp / "other"
        other.mkdir()
        self.git_init(other)
        other = other.resolve()
        self.write(self.claude / "devenv.local.md", f"## project-off\n{other}: agent-gate\n")
        r = self.static()["project-off"]
        self.assertEqual("PASS", r.status, r.evidence)
        self.assertIn("1 repository listed", r.evidence)
        self.assertIn("other (agent-gate)", r.evidence)
        self.write(self.claude / "devenv.local.md",
                   f"## project-off\n{other}: agent-gate\n{self.proj.resolve()}: lane-check, agent-gate\n")
        r = self.static()["project-off"]
        self.assertEqual("WARN", r.status)
        self.assertIn("this repository: agent-gate, lane-check off", r.evidence)

    def test_a_listed_path_that_is_no_repository_warns(self):  # verify L-1
        self.write(self.claude / "devenv.local.md", f"## project-off\n{self.tmp / 'gone'}: agent-gate\n")
        r = self.static()["project-off"]
        self.assertEqual("WARN", r.status)
        self.assertIn("matches no repository", r.evidence)

    def test_bad_lines_and_a_project_section_warn(self):
        self.git_init(self.proj)
        self.write(self.claude / "devenv.local.md", "## project-off\nrel: agent-gate\n")
        self.assertEqual("WARN", self.static()["project-off"].status)
        self.write(self.claude / "devenv.local.md", "# user\n")
        self.write(self.proj / ".claude" / "devenv.local.md", f"## project-off\n{self.proj.resolve()}: lane-check\n")
        r = self.static()["project-off"]
        self.assertEqual("WARN", r.status)
        self.assertIn("not applied", r.evidence)


class DispatchCheckLineTests(DoctorCase):
    def test_no_command_passes(self):
        r = self.static()["dispatch-check"]
        self.assertEqual(("PASS", "no command: no order is checked"), (r.status, r.evidence))

    def test_both_layers_show_on_one_line(self):
        self.git_init(self.proj)
        self.write(self.claude / "devenv.local.md", "## dispatch-check\ncommand: python3 user_check.py\n")
        self.write(self.proj / ".claude" / "devenv.local.md", "## dispatch-check\ncommand: python3 proj_check.py\n")
        r = self.static()["dispatch-check"]
        self.assertEqual("PASS", r.status, r.evidence)
        self.assertEqual(1, len(r.evidence.splitlines()))
        self.assertIn("user: `python3 user_check.py`", r.evidence)
        self.assertIn("project: `python3 proj_check.py`", r.evidence)
        self.assertIn("the model can change", r.evidence)

    def test_a_command_that_cannot_be_split_warns(self):
        self.write(self.claude / "devenv.local.md", "## dispatch-check\ncommand: 'unclosed\n")
        r = self.static()["dispatch-check"]
        self.assertEqual("WARN", r.status)
        self.assertIn("cannot run", r.evidence)

    def test_a_command_with_a_tilde_warns(self):
        """No shell runs the command, so `~` stays a literal folder name and the check cannot start."""
        self.write(self.claude / "devenv.local.md",
                   "## dispatch-check\ncommand: /usr/bin/python3 ~/.claude/scripts/devenv_engine.py dispatch order\n")
        r = self.static()["dispatch-check"]
        self.assertEqual("WARN", r.status, r.evidence)
        self.assertIn("~/.claude/scripts/devenv_engine.py", r.evidence)
        self.assertIn("absolute path", r.evidence)


class RulesIgnoredTests(DoctorCase):
    def test_not_git_skips(self):
        self.write(self.proj / ".claude" / "devenv.local.md", "# p\n")
        self.assertEqual("SKIP", self.static()["rules-ignored"].status)

    def test_not_ignored_warns_and_ignored_passes(self):
        self.git_init(self.proj)
        self.write(self.proj / ".claude" / "devenv.local.md", "# p\n")
        r = self.static()["rules-ignored"]
        self.assertEqual("WARN", r.status)
        self.assertIn(".claude/devenv.local.md", r.evidence)
        self.write(self.proj / ".gitignore", ".claude/devenv.local.md\n")
        self.assertEqual("PASS", self.static()["rules-ignored"].status)


class PathTests(DoctorCase):
    def test_existing_fenced_and_placeholder_paths_pass(self):
        self.write(self.claude / "docs" / "real.md", "x")
        self.write(self.claude / "rules" / "a.md",
                   "See ~/.claude/docs/real.md, and `~/.claude/docs/`.\n"
                   "Pattern ~/.claude/rules/*.md and ~/.claude/projects/<slug>/memory/.\n"
                   "```\ncat ~/.claude/docs/fenced-missing.md\n```\n")
        r = self.static()["paths"]
        self.assertEqual("PASS", r.status, r.evidence)

    def test_missing_path_warns(self):
        self.write(self.claude / "CLAUDE.md", "Read ~/.claude/docs/gone.md first.\n")
        r = self.static()["paths"]
        self.assertEqual("WARN", r.status)
        self.assertIn("~/.claude/docs/gone.md", r.evidence)
        self.assertIn("CLAUDE.md:1", r.evidence)


class WorkPathsTests(DoctorCase):
    def test_defaults_without_the_folder_pass(self):
        r = self.static()["work-paths"]
        self.assertEqual("PASS", r.status, r.evidence)
        self.assertIn("improve_root .improve (engine)", r.evidence)

    def test_folder_not_ignored_warns_and_ignored_passes(self):
        self.git_init(self.proj)
        (self.proj / ".improve" / "state").mkdir(parents=True)
        r = self.static()["work-paths"]
        self.assertEqual("WARN", r.status)
        self.assertIn(".improve is not ignored by git", r.evidence)
        self.write(self.proj / ".gitignore", ".improve/\n")
        self.assertEqual("PASS", self.static()["work-paths"].status)

    def test_a_bad_value_warns(self):
        self.write(self.proj / ".claude" / "devenv.local.md", "## paths\nimprove_root: ../outside\n")
        r = self.static()["work-paths"]
        self.assertEqual("WARN", r.status)
        self.assertIn("paths improve_root", r.evidence)

    def test_ignored_default_records_root_warns(self):
        self.git_init(self.proj)
        self.write(self.proj / ".gitignore", ".claude/\n")
        (self.proj / ".claude" / "reports" / "engine").mkdir(parents=True)
        r = self.static()["work-paths"]
        self.assertEqual("WARN", r.status, r.evidence)
        self.assertIn(".claude/reports is ignored by git", r.evidence)

    def test_ignored_default_records_root_that_does_not_exist_passes(self):
        self.git_init(self.proj)
        self.write(self.proj / ".gitignore", ".claude/\n")
        r = self.static()["work-paths"]
        self.assertEqual("PASS", r.status, r.evidence)

    def test_records_root_from_a_layer_is_not_judged(self):
        self.git_init(self.proj)
        self.write(self.proj / ".claude" / "devenv.local.md", "## paths\nrecords_root: .improve\n")
        self.write(self.proj / ".gitignore", ".improve/\n")
        (self.proj / ".improve" / "engine").mkdir(parents=True)
        r = self.static()["work-paths"]
        self.assertEqual("PASS", r.status, r.evidence)
        self.assertIn("records_root .improve (project)", r.evidence)

    def test_tracked_default_records_root_passes(self):
        self.git_init(self.proj)
        registry = self.write(self.proj / ".claude" / "reports" / "engine" / "_registry.md", "# registry\n")
        subprocess.run(["git", "-C", str(self.proj), "add", "--", str(registry)], check=True, capture_output=True)
        r = self.static()["work-paths"]
        self.assertEqual("PASS", r.status, r.evidence)
        self.assertIn("records_root .claude/reports (engine)", r.evidence)


class LegacyFileSectionTests(DoctorCase):
    def test_new_sections_in_the_older_user_file_warn(self):
        self.write(self.claude / "handoff-rules.local.md", "## values\nx\n\n## worker-rules\n- rule\n\n## paths\nledger: l\n")
        r = self.static()["rules-sections"]
        self.assertEqual("WARN", r.status, r.evidence)
        self.assertIn("handoff-rules.local.md", r.evidence)
        self.assertIn("read from devenv.local.md only, not applied here: worker-rules, paths", r.evidence)

    def test_new_sections_in_the_older_project_file_warn(self):
        self.git_init(self.proj)
        self.write(self.proj / ".claude" / "handoff-rules.local.md", "## worker-rules\n- rule\n")
        r = self.static()["rules-sections"]
        self.assertEqual("WARN", r.status, r.evidence)
        self.assertIn("worker-rules", r.evidence)


class PriorityCheckTests(DoctorCase):
    def test_no_section_passes(self):
        r = self.static()["priority"]
        self.assertEqual(("PASS", "no priority section"), (r.status, r.evidence))

    def test_section_is_shown_with_its_layer(self):
        self.write(self.claude / "devenv.local.md", "## priority\n1. hotfix: production\n2. rest: other\n")
        r = self.static()["priority"]
        self.assertEqual("PASS", r.status, r.evidence)
        self.assertIn("user layer, 2 classes", r.evidence)

    def test_bad_line_warns(self):
        self.write(self.claude / "devenv.local.md", "## priority\n1. Bad: x\n")
        self.assertEqual("WARN", self.static()["priority"].status)


class WorkerRulesCheckTests(DoctorCase):
    def test_no_section_passes(self):
        r = self.static()["worker-rules"]
        self.assertEqual("PASS", r.status, r.evidence)
        self.assertIn("no worker-rules section", r.evidence)

    def test_section_length_is_shown(self):
        self.write(self.claude / "devenv.local.md", "## worker-rules\n- Use pnpm.\n")
        r = self.static()["worker-rules"]
        self.assertEqual("PASS", r.status, r.evidence)
        self.assertIn("11 of 4000 characters", r.evidence)

    def test_over_the_cap_warns(self):
        self.write(self.claude / "devenv.local.md", "## worker-rules\n- " + "x" * 4001 + "\n")
        r = self.static()["worker-rules"]
        self.assertEqual("WARN", r.status)
        self.assertIn("not injected", r.evidence)

    def test_missing_registration_fails(self):
        self.plugin = plugin_copy(self.tmp / "plugin")
        mutate(self.plugin / "hooks" / "hooks.json", "scripts/hook_subagent_start.py", "scripts/hook_subagnt.py")
        self.assertEqual("FAIL", self.static()["worker-rules"].status)

    def test_ddb_the_worker_rules_line_points_at_the_replay(self):
        for text in (None, "## worker-rules\n- Use pnpm.\n"):
            with self.subTest(text=text):
                if text is not None:
                    self.write(self.claude / "devenv.local.md", text)
                r = self.static()["worker-rules"]
                self.assertEqual("PASS", r.status, r.evidence)
                self.assertTrue(r.evidence.endswith("; whether the hook attaches: replay-subagent-start"), r.evidence)


class ProjectHookScriptTests(DoctorCase):
    def settings(self, name, *commands):
        hooks = [{"type": "command", "command": c} for c in commands]
        self.write(self.proj / ".claude" / name, json.dumps({"hooks": {"PreToolUse": [{"matcher": "Agent",
                                                                                       "hooks": hooks}]}}))

    def test_no_project_hooks_pass(self):
        self.assertEqual("PASS", self.static()["project-hook-scripts"].status)

    def test_existing_scripts_pass_and_a_moved_one_warns(self):
        self.git_init(self.proj)
        self.write(self.proj / ".improve" / "tools" / "gate.py", "pass\n")
        self.settings("settings.local.json", "python3 .improve/tools/gate.py --check",
                      'python3 "$CLAUDE_PROJECT_DIR"/.improve/tools/gate.py', "echo ok",
                      "python3 ${CLAUDE_PROJECT_DIR}/.improve/tools/gate.py")
        r = self.static()["project-hook-scripts"]
        self.assertEqual("PASS", r.status, r.evidence)
        self.settings("settings.json", "python3 $CLAUDE_PROJECT_DIR/old/tools/gate.py", "node $UNKNOWN/x.mjs")
        r = self.static()["project-hook-scripts"]
        self.assertEqual("WARN", r.status)
        self.assertIn("old/tools/gate.py", r.evidence)
        self.assertIn(".claude/settings.json", r.evidence)
        self.assertNotIn("x.mjs", r.evidence, "a path behind an unknown variable is not judged")

    def test_unreadable_settings_fail(self):
        self.write(self.proj / ".claude" / "settings.local.json", "{not json")
        self.assertEqual("FAIL", self.static()["project-hook-scripts"].status)


class SettingsNameTests(DoctorCase):
    def test_no_list_skips(self):
        self.assertEqual("SKIP", self.static()["settings-names"].status)

    def test_missing_name_warns_and_present_names_pass(self):
        self.write(self.claude / "devenv.local.md", "## doctor-settings\n- env.API_TOKEN\n- statusLine\n")
        self.write(self.claude / "settings.json", json.dumps({"env": {"API_TOKEN": "v"}}))
        r = self.static()["settings-names"]
        self.assertEqual("WARN", r.status)
        self.assertIn("statusLine", r.evidence)
        self.assertNotIn("API_TOKEN", r.evidence)
        self.write(self.claude / "settings.local.json", json.dumps({"statusLine": {"type": "command"}}))
        self.assertEqual("PASS", self.static()["settings-names"].status)

    def test_names_with_at_and_slash_are_read(self):
        self.write(self.claude / "devenv.local.md",
                   "## doctor-settings\n- enabledPlugins.demo-kit@demo-market\n- `mcpServers.org/tool`\n")
        self.write(self.claude / "settings.json", json.dumps({"enabledPlugins": {"demo-kit@demo-market": True}}))
        self.write(self.claude / "settings.local.json", json.dumps({"mcpServers": {"org/tool": {}}}))
        r = self.static()["settings-names"]
        self.assertEqual(("PASS", "2 expected names present"), (r.status, r.evidence))
        self.write(self.claude / "settings.local.json", json.dumps({}))
        r = self.static()["settings-names"]
        self.assertEqual("WARN", r.status)
        self.assertIn("1 of 2 expected names missing from settings: mcpServers.org/tool", r.evidence)

    def test_keys_holding_a_dot_are_found(self):
        self.write(self.claude / "devenv.local.md", "## doctor-settings\n- extraKnownMarketplaces.my.market\n"
                   "- extraKnownMarketplaces.my.market.source.repo\n- env.API_TOKEN\n")
        settings = {"extraKnownMarketplaces": {"my.market": {"source": {"repo": "demo/demo"}}}, "env": {"API_TOKEN": "v"}}
        self.write(self.claude / "settings.json", json.dumps(settings))
        r = self.static()["settings-names"]
        self.assertEqual(("PASS", "3 expected names present"), (r.status, r.evidence))
        self.write(self.claude / "devenv.local.md", "## doctor-settings\n- extraKnownMarketplaces.my.other\n")
        r = self.static()["settings-names"]
        self.assertEqual("WARN", r.status)
        self.assertIn("extraKnownMarketplaces.my.other", r.evidence)

    def test_unreadable_list_lines_warn_with_count_and_a_cut_first_line(self):
        long_line = "- env.SECRET_VALUE=abcdefghijklmnopqrstuvwxyz0123456789-tail-kept-out"
        self.write(self.claude / "devenv.local.md", "## doctor-settings\nNames this doctor looks for.\n"
                   f"- env.API_TOKEN\n{long_line}\n- settings.json env.X\n")
        self.write(self.claude / "settings.json", json.dumps({"env": {"API_TOKEN": "v"}}))
        r = self.static()["settings-names"]
        self.assertEqual("WARN", r.status)
        self.assertIn("2 unreadable list line(s) under ## doctor-settings", r.evidence)
        self.assertIn(long_line[:40], r.evidence)
        self.assertNotIn(long_line[:41], r.evidence)
        self.assertNotIn("missing", r.evidence)
        self.write(self.claude / "devenv.local.md", "## doctor-settings\n- settings.json env.X\n")
        r = self.static()["settings-names"]
        self.assertEqual("WARN", r.status)
        self.assertIn("1 unreadable list line(s) under ## doctor-settings", r.evidence)
        self.assertIn("- settings.json env.X", r.evidence)


class LegacyTests(DoctorCase):
    def test_no_older_install_passes(self):
        found = self.static()
        self.assertEqual("PASS", found["legacy-install"].status)
        self.assertEqual("PASS", found["legacy-budget-hook"].status)

    def test_older_scripts_warn(self):
        self.write(self.claude / "scripts" / "run_log.py", "")
        r = self.static()["legacy-install"]
        self.assertEqual("WARN", r.status)
        self.assertIn("run_log.py", r.evidence)

    def test_older_budget_registration_with_engine_hook_warns(self):
        settings = {"hooks": {"SessionStart": [{"hooks": [
            {"type": "command", "command": "python3 ~/.claude/scripts/context_budget.py --record"}]}]}}
        self.write(self.claude / "settings.json", json.dumps(settings))
        r = self.static()["legacy-budget-hook"]
        self.assertEqual("WARN", r.status)
        self.assertIn("duplicate", r.evidence)


class StartLoadTests(DoctorCase):
    def test_small_load_passes_and_over_cap_fails_with_largest_files(self):
        self.write(self.claude / "CLAUDE.md", "x" * 1000)
        self.assertEqual("PASS", self.static()["start-load"].status)
        self.write(self.claude / "rules" / "huge.md", "y" * 50000)
        r = self.static()["start-load"]
        self.assertEqual("FAIL", r.status)
        self.assertIn("huge.md 50000", r.evidence)
        self.assertIn("cap=49152", r.evidence)


class HookErrorTests(DoctorCase):
    def transcript(self, name, *attachments):
        slug = re.sub(r"[^A-Za-z0-9]", "-", str(self.proj.resolve()))
        lines = [json.dumps({"type": "attachment", "attachment": a}) for a in attachments]
        return self.write(self.claude / "projects" / slug / name, "\n".join(lines) + "\n")

    def error(self, command):
        return {"type": "hook_non_blocking_error", "hookEvent": "PreToolUse", "exitCode": "1",
                "stderr": "Failed with non-blocking status code: ENOENT", "command": command}

    def test_no_transcript_skips(self):
        self.assertEqual("SKIP", self.static()["hook-errors"].status)

    def test_devenv_error_warns_and_other_errors_pass(self):
        self.transcript("a.jsonl", self.error("node other-plugin/hook.js"))
        self.assertEqual("PASS", self.static()["hook-errors"].status)
        self.transcript("b.jsonl", self.error("/nonexistent/python3 ${CLAUDE_PLUGIN_ROOT}/scripts/hook_read.py"))
        r = self.static()["hook-errors"]
        self.assertEqual("WARN", r.status)
        self.assertIn("1 ", r.evidence)


class EvidenceTests(DoctorCase):
    def test_evidence_never_contains_setting_values(self):
        secrets = ("sekret-token-123", "secret-cmd-xyz", "sekret-hook-777", "sekret-status")
        settings = {
            "env": {"API_TOKEN": secrets[0]},
            "permissions": {"allow": [f"Bash({secrets[1]})"]},
            "hooks": {"SessionStart": [{"hooks": [
                {"type": "command", "command": f"python3 /x/context_budget.py --token {secrets[2]}"}]}]},
        }
        self.write(self.claude / "settings.json", json.dumps(settings))
        self.write(self.claude / "settings.local.json", json.dumps({"statusLine": secrets[3]}))
        self.write(self.claude / "devenv.local.md",
                   "## doctor-settings\n- env.API_TOKEN\n- permissions.allow\n- statusLine\n- model\n")
        results = doctor.static_checks(self.ctx())
        text = "\n".join(doctor.render(results, verbose=True))
        for value in secrets:
            self.assertNotIn(value, text)
        self.assertIn("model", by_id(results)["settings-names"].evidence)


# --- replay ----------------------------------------------------------------------------------------------
class ReplayTests(DoctorCase):
    def setUp(self):
        super().setUp()
        self.plugin = plugin_copy(self.tmp / "plugin")

    def replay(self, *only, **kw):
        return by_id(doctor.replay_checks(self.ctx(**kw), only=set(only) or None))

    def assertReplay(self, status, *only, **kw):
        found = self.replay(*only, **kw)
        for cid in (only or REPLAY_IDS):
            with self.subTest(check=cid):
                self.assertEqual(status, found[cid].status, found[cid].evidence)
                self.assertTrue(found[cid].evidence.endswith(SCOPE), found[cid].evidence)
        return found

    def test_clean_plugin_replays_pass(self):
        self.assertReplay("PASS")

    def test_one_replay_line_per_registered_hook(self):
        found = self.replay()
        self.assertEqual(12, len(doctor.registrations(self.plugin)))
        self.assertEqual(sorted(REPLAY_IDS), sorted(found))

    def test_new_hook_replays_name_their_cases(self):
        found = self.replay("replay-context", "replay-prompt", "replay-subagent-start")
        self.assertIn("pass low usage", found["replay-context"].evidence)
        self.assertIn("pass with lean off", found["replay-prompt"].evidence)
        self.assertIn("pass a type that is not a tier", found["replay-subagent-start"].evidence)
        self.assertIn("pass a tier without worker-rules", found["replay-subagent-start"].evidence)

    def test_tasks_replay_names_its_cases_and_a_broken_gate_fails(self):
        r = self.replay("replay-tasks")["replay-tasks"]
        self.assertEqual("PASS", r.status, r.evidence)
        cases = ("deny a long TaskCreate subject", "deny a long TaskUpdate subject", "pass a short TaskCreate subject",
                 "pass a short TaskUpdate subject", "pass a long subject with lean off")
        row_cases = ("deny a TaskCreate at 12 rows", "pass a TaskCreate at 11 rows", "pass a TaskUpdate at 12 rows")
        for case in cases + row_cases:
            self.assertIn(case, r.evidence)
        hook = self.plugin / "scripts" / "hook_tasks.py"
        original = hook.read_text(encoding="utf-8")
        for name, old, new, broken in (
                ("denies nothing", "    if n <= SUBJECT_LIMIT:\n", "    if True:\n", cases[:2]),
                ("denies everything", "    if n <= SUBJECT_LIMIT:\n", "    if False:\n", cases[2:4]),
                ("ignores lean off", '    if not unknown and status.get("on") is not True:\n', "    if False:\n",
                 cases[4:]),
                ("counts no rows", "    if n < limit:\n", "    if True:\n", row_cases[:1]),
                ("refuses under the limit", "    if n < limit:\n", "    if False:\n", row_cases[1:2]),
                ("holds an update to the rows", 'data.get("tool_name") != "TaskCreate"', "False", row_cases[2:])):
            with self.subTest(name):
                mutate(hook, old, new)
                evidence = self.assertReplay("FAIL", "replay-tasks")["replay-tasks"].evidence
                for case in broken:
                    self.assertIn(case + ": ", evidence)
                hook.write_text(original, encoding="utf-8")
        mutate(self.plugin / "hooks" / "hooks.json", "TaskCreate|TaskUpdate", "TaskCreate")
        self.assertIn("misses TaskUpdate", self.assertReplay("FAIL", "replay-tasks")["replay-tasks"].evidence)

    def test_tasks_replay_inside_another_repository_does_not_take_its_row_limit(self):
        outer = self.tmp / "outer"
        self.git_init(outer)
        self.write(outer / ".claude" / "devenv.local.md", "## lean-limits\ntask_rows: 5\n")
        (outer / "tmp").mkdir()
        with mock.patch.object(tempfile, "tempdir", str(outer / "tmp")):
            self.assertReplay("PASS", "replay-tasks")

    def test_ddb_replay_subagent_start_names_the_attach_cases(self):
        r = self.replay("replay-subagent-start")["replay-subagent-start"]
        self.assertEqual("PASS", r.status, r.evidence)
        for case in ("inject worker-rules by type name", "inject worker-rules by lane name",
                     "pass a lane name no omitting definition pins"):
            self.assertIn(case, r.evidence)

    def test_ddb_replay_subagent_start_fails_when_the_hook_attaches_nothing(self):
        mutate(self.plugin / "scripts" / "hook_subagent_start.py",
               "    if not omits_claude_md(kind.strip(), cwd.resolve(), claude):", "    if True:")
        r = self.assertReplay("FAIL", "replay-subagent-start")["replay-subagent-start"]
        self.assertIn("inject worker-rules by type name", r.evidence)

    def test_ddb_replay_subagent_start_fails_when_the_hook_attaches_no_lane_name(self):
        mutate(self.plugin / "scripts" / "hook_subagent_start.py",
               "    named = NAME_RE.fullmatch(kind)", "    named = None")
        r = self.assertReplay("FAIL", "replay-subagent-start")["replay-subagent-start"]
        self.assertIn("inject worker-rules by lane name", r.evidence)

    def test_context_replay_names_the_lane_cases_and_a_hook_without_them_fails(self):  # AC27
        found = self.replay("replay-context")
        self.assertEqual("PASS", found["replay-context"].status, found["replay-context"].evidence)
        cases = ("block a waiting row without a holding blocker", "pass a waiting row whose blocker holds",
                 "block a table end line without the ledger hash")
        for case in cases:
            self.assertIn(case, found["replay-context"].evidence)
        mutate(self.plugin / "scripts" / "hook_context.py", "        lane = lane_part(data, root, home)\n",
               "        lane = None\n")
        r = self.assertReplay("FAIL", "replay-context")["replay-context"]
        self.assertIn(cases[0], r.evidence)
        self.assertIn(cases[2], r.evidence)

    def test_a_broken_new_hook_script_fails_its_replay(self):
        for script, cid in (("hook_context.py", "replay-context"), ("hook_prompt.py", "replay-prompt"),
                            ("hook_subagent_start.py", "replay-subagent-start")):
            with self.subTest(script):
                path = self.plugin / "scripts" / script
                original = path.read_text(encoding="utf-8")
                path.write_text("raise SystemExit(1)\n" + original, encoding="utf-8")
                try:
                    self.assertReplay("FAIL", cid)
                finally:
                    path.write_text(original, encoding="utf-8")
                self.assertReplay("PASS", cid)

    def test_read_replay_names_the_lane_cases_and_a_guard_without_them_fails(self):  # AC27
        cases = ("deny Write of the lane ledger", "deny removing the lane ledger folder", "pass the lanes command",
                 "deny a lanes change from a subagent")
        found = self.replay("replay-read")["replay-read"]
        self.assertEqual("PASS", found.status, found.evidence)
        for case in cases:
            self.assertIn(case, found.evidence)
        mutate(self.plugin / "scripts" / "hook_read.py", "    if hit == 6:\n", "    if False:\n")
        mutate(self.plugin / "scripts" / "hook_read.py", "        return 6\n", "        return 0\n")
        r = self.assertReplay("FAIL", "replay-read")["replay-read"]
        self.assertIn(cases[0], r.evidence)

    def test_read_replay_names_the_review_round_cases_and_a_guard_without_them_fails(self):
        cases = ("deny Write of the round ledger", "pass review record", "deny review record in a subagent",
                 "deny user dispatch-check edit", "deny user review-rounds edit")
        found = self.replay("replay-read")["replay-read"]
        self.assertEqual("PASS", found.status, found.evidence)
        for case in cases:
            self.assertIn(case, found.evidence)
        mutate(self.plugin / "scripts" / "hook_read.py", "    if hit == 10:\n", "    if False:\n")
        r = self.assertReplay("FAIL", "replay-read")["replay-read"]
        self.assertIn(cases[0], r.evidence)

    def test_hook_read_blocking_everything_fails(self):
        mutate(self.plugin / "scripts" / "hook_read.py", "    raw = sys.stdin.read()\n",
               "    raw = sys.stdin.read()\n    print(json.dumps(deny('mutant')))\n    return 0\n")
        r = self.assertReplay("FAIL", "replay-read")["replay-read"]
        self.assertIn("pass small Read", r.evidence)

    def test_hook_read_blocking_nothing_fails(self):
        mutate(self.plugin / "scripts" / "hook_read.py", "    raw = sys.stdin.read()\n",
               "    raw = sys.stdin.read()\n    return 0\n")
        r = self.assertReplay("FAIL", "replay-read")["replay-read"]
        self.assertIn("deny large Read", r.evidence)

    def test_hook_read_without_the_evidence_guard_fails(self):
        mutate(self.plugin / "scripts" / "hook_read.py", "    hit = evidence_hit(tool, tool_input, root, data.get(\"cwd\")) if tool != \"Read\" else 0\n",
               "    hit = 0\n")
        r = self.assertReplay("FAIL", "replay-read")["replay-read"]
        self.assertIn("deny Write of a session transcript with lean off", r.evidence)
        self.assertIn("deny Write of the review exemption file with lean off", r.evidence)

    def test_project_off_replay_cases_and_a_hook_that_ignores_the_list_fails(self):
        found = self.replay("replay-agent", "replay-context")
        for cid, case in (("replay-agent", "deny when the project-off list names another repository"),
                          ("replay-agent", "pass a denied call in a repository on the project-off list"),
                          ("replay-context", "pass a row without a blocker in a repository on the project-off list, with a notice")):
            self.assertEqual("PASS", found[cid].status, found[cid].evidence)
            self.assertIn(case, found[cid].evidence)
        mutate(self.plugin / "scripts" / "hook_agent.py", "    if repo is not None:\n        return off_notice(data, claude, repo)\n", "")
        self.assertIn("pass a denied call in a repository on the project-off list",
                      self.assertReplay("FAIL", "replay-agent")["replay-agent"].evidence)
        mutate(self.plugin / "scripts" / "lane_ledger.py",
               '    if "lane-check" in rl.project_off_here(rl.user_file(home)[0], cwd)[0]:', "    if False:")
        self.assertIn("pass a row without a blocker in a repository on the project-off list, with a notice",
                      self.assertReplay("FAIL", "replay-context")["replay-context"].evidence)

    def test_agent_replay_names_its_cases_and_a_gate_that_denies_nothing_fails(self):
        found = self.replay("replay-agent")
        self.assertEqual("PASS", found["replay-agent"].status, found["replay-agent"].evidence)
        for case in ("deny a call without effort", "deny a call below the pinned model and effort",
                     "pass the pinned model and effort", "pass a fork", "deny a bare fork",
                     "pass a pinned name", "deny other name tokens",
                     "deny a name on an unpinned type", "deny a missing required line",
                     "pass a required line", "deny what it cannot judge",
                     "deny an unrecorded verdict",
                     "deny a failing order check"):
            self.assertIn(case, found["replay-agent"].evidence)
        mutate(self.plugin / "scripts" / "hook_agent.py", "    if not gate_on(claude):\n        return None\n",
               "    return None\n")
        r = self.assertReplay("FAIL", "replay-agent")["replay-agent"]
        self.assertIn("deny a call without effort", r.evidence)

    def test_agent_replay_fails_when_names_or_order_checks_are_let_through(self):
        mutate(self.plugin / "scripts" / "hook_agent.py",
               '        problem = coded("name", name_problem(name, kind, pins, found.get("path"), forced))\n',
               "        problem = None\n")
        r = self.assertReplay("FAIL", "replay-agent")["replay-agent"]
        self.assertIn("deny other name tokens", r.evidence)
        mutate(self.plugin / "scripts" / "hook_agent.py", "    return run_checks(commands, order, top, advice)\n",
               "    return None\n")
        self.assertIn("deny a failing order check",
                      self.assertReplay("FAIL", "replay-agent")["replay-agent"].evidence)

    def test_hook_bash_replacing_everything_fails(self):
        mutate(self.plugin / "scripts" / "hook_bash.py", "    if lines <= limits[\"bash_lines\"] and size <= limits[\"bash_bytes\"]:\n        return None\n", "")
        mutate(self.plugin / "scripts" / "hook_bash.py", "    if not unknown and status.get(\"on\") is not True:\n        return None\n", "")
        self.assertReplay("FAIL", "replay-bash")

    def test_hook_bash_replacing_nothing_fails(self):
        mutate(self.plugin / "scripts" / "hook_bash.py", "    answer = decide(", "    answer = None and decide(")
        self.assertReplay("FAIL", "replay-bash")

    def test_bad_format_fails(self):
        # The replacement drops a required key and the hook's own shape check is bypassed: only the
        # doctor's own check of the replacement object can see it.
        mutate(self.plugin / "scripts" / "hook_bash.py", "    problems = output_shape_problems(new, response)\n",
               "    new.pop('interrupted')\n    problems = []\n")
        r = self.assertReplay("FAIL", "replay-bash")["replay-bash"]
        self.assertIn("interrupted", r.evidence)

    def test_hook_return_blocking_everything_fails(self):
        mutate(self.plugin / "scripts" / "hook_return.py", "    if args.point == \"stop\":\n        out = decide_stop",
               "    sys.stdout.write(json.dumps({'decision': 'block', 'reason': 'm'} if args.point == 'stop' else "
               "{'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny', "
               "'permissionDecisionReason': 'm'}}))\n    return 0\n    if args.point == \"stop\":\n        out = decide_stop")
        self.assertReplay("FAIL", "replay-stop", "replay-handback")

    def test_hook_return_blocking_nothing_fails(self):
        mutate(self.plugin / "scripts" / "hook_return.py", "    if args.point == \"stop\":\n        out = decide_stop",
               "    return 0\n    if args.point == \"stop\":\n        out = decide_stop")
        self.assertReplay("FAIL", "replay-stop", "replay-handback")

    def test_session_start_notice_always_or_never_fails(self):
        hook = self.plugin / "scripts" / "hook_session_start.py"
        original = hook.read_text(encoding="utf-8")
        # leanon ⑤: an off now has its own notice; without its branch an off shows the on notice
        mutate(hook, "    if not lean.get(\"on\"):\n        return lean_off_line(lean)\n", "")
        self.assertReplay("FAIL", "replay-session-start")
        hook.write_text(original, encoding="utf-8")
        mutate(hook, "    if text is not None:\n", "    if False:\n")
        self.assertReplay("FAIL", "replay-session-start")

    def test_broken_registration_fails(self):
        mutate(self.plugin / "hooks" / "hooks.json", "scripts/hook_read.py", "scripts/hook_reed.py")
        r = self.assertReplay("FAIL", "replay-read")["replay-read"]
        self.assertIn("hook_reed.py", r.evidence)

    def test_missing_registration_fails(self):
        hooks = self.plugin / "hooks" / "hooks.json"
        data = json.loads(hooks.read_text(encoding="utf-8"))
        del data["hooks"]["SubagentStop"]
        hooks.write_text(json.dumps(data), encoding="utf-8")
        r = self.assertReplay("FAIL", "replay-stop")["replay-stop"]
        self.assertIn("not registered", r.evidence)

    def test_missing_interpreter_fails(self):
        found = self.assertReplay("FAIL", python=str(self.tmp / "no-such-python"))
        self.assertIn("interpreter not found", found["replay-read"].evidence)

    def test_replay_never_touches_real_state(self):
        # A home with developer mode on: a replay that wrote to a default path would grow these files.
        fake = self.tmp / "realhome"
        state = fake / ".claude" / "state"
        handoffs = fake / ".claude" / "handoffs" / ".state"
        self.write(state / "lean-mode.json", json.dumps({"on": True, "project": str(self.proj)}))
        self.write(state / "devenv-dev.json", json.dumps({"on": True, "since": "2026-01-01T00:00:00Z"}))
        self.write(handoffs / "events.jsonl", "")
        self.write(handoffs / "runs.jsonl", "")
        self.write(fake / ".claude" / "logs" / "context-budget.log", "")
        watched = [state, handoffs, fake / ".claude" / "logs"]

        usage = state / "usage"  # the doctor's own run is recorded here: it is looked at line by line below

        def snapshot():
            return {str(p): (p.stat().st_mtime_ns, p.stat().st_size)
                    for folder in watched for p in sorted(folder.rglob("*")) if p != usage and usage not in p.parents}

        before = snapshot()
        env = dict(os.environ, HOME=str(fake), USERPROFILE=str(fake))
        env.pop("HANDOFF_LOG", None)
        env.pop("DEVENV_USAGE_LOG", None)  # the runner's `off` would hide a replay that writes here
        proc = subprocess.run([sys.executable, str(self.plugin / "scripts" / "doctor.py"), "--cwd", str(self.proj),
                               "--python", sys.executable, "--verbose"], capture_output=True, text=True,
                              encoding="utf-8", env=env, timeout=300)
        self.assertNotEqual(2, proc.returncode, proc.stdout + proc.stderr)
        for cid in REPLAY_IDS:
            self.assertIn(f"DOCTOR {cid} PASS", proc.stdout)
        self.assertEqual(before, snapshot())
        found = [(row["kind"], row["name"]) for row in map(json.loads, (
            line for path in usage.glob("*.jsonl") for line in path.read_text(encoding="utf-8").splitlines() if line))]
        self.assertEqual([("command", "doctor.py")], found)  # the doctor's own run and no `skill` line of a replay

    def test_a_skill_hook_that_drops_root_fails_and_leaves_the_real_record_alone(self):
        fake = self.tmp / "realhome"
        self.write(fake / ".claude" / "state" / "devenv-dev.json",
                   json.dumps({"on": True, "since": "2026-01-01T00:00:00Z"}))
        mutate(self.plugin / "scripts" / "hook_usage.py", "root=argv[1] if argv else None)", "root=None)")
        cids = ("replay-skill-typed", "replay-skill-model")
        with mock.patch.dict(os.environ, {"HOME": str(fake), "USERPROFILE": str(fake)}):
            self.assertReplay("FAIL", *cids)
        rows = [line for path in (fake / ".claude" / "state" / "usage").glob("*.jsonl")
                for line in path.read_text(encoding="utf-8").splitlines() if line]
        self.assertEqual([], [line for line in rows if json.loads(line)["kind"] == "skill"])

    def test_skill_replays_name_their_cases_and_fail_on_a_broken_hook(self):
        cids = ("replay-skill-typed", "replay-skill-model")
        found = self.replay(*cids)
        for cid in cids:
            self.assertIn("leave one line while developer mode is on", found[cid].evidence)
            self.assertIn("leave no line while developer mode is off", found[cid].evidence)
        for script, old, new, case in (
                ("hook_usage.py", "    if skill is None:\n", "    if True:\n", "while developer mode is on"),
                ("usage_log.py", '        if state.dev_status(root=root)["state"] != "on":\n', "        if False:\n",
                 "while developer mode is off"),
                ("hook_usage.py", '    cwd = data.get("cwd")\n', '    print(1)\n    cwd = data.get("cwd")\n',
                 "leave one line")):
            with self.subTest(new=new):
                path = self.plugin / "scripts" / script
                original = path.read_text(encoding="utf-8")
                mutate(path, old, new)
                try:
                    for cid, r in self.assertReplay("FAIL", *cids).items():
                        if cid in cids:
                            self.assertIn(case, r.evidence)
                finally:
                    path.write_text(original, encoding="utf-8")

    def test_a_missing_skill_registration_fails_its_own_replay(self):
        hooks = self.plugin / "hooks" / "hooks.json"
        data = json.loads(hooks.read_text(encoding="utf-8"))
        del data["hooks"]["UserPromptExpansion"]
        hooks.write_text(json.dumps(data), encoding="utf-8")
        found = self.replay("replay-skill-typed", "replay-skill-model")
        self.assertEqual(("FAIL", "PASS"), (found["replay-skill-typed"].status, found["replay-skill-model"].status))
        self.assertIn("not registered", found["replay-skill-typed"].evidence)


# --- live ------------------------------------------------------------------------------------------------
class LiveTests(DoctorCase):
    def events(self, *rows):
        path = self.claude / "handoffs" / ".state" / "events.jsonl"
        lines = [json.dumps(dict({"ts": "2026-11-10T00:00:00Z", "lean_on": True}, **row)) for row in rows]
        self.write(path, "\n".join(lines) + "\n")

    def live(self):
        return by_id(doctor.live_checks(self.ctx()))

    def test_no_record_skips(self):
        found = self.live()
        for cid in LIVE_IDS:
            self.assertEqual("SKIP", found[cid].status)
            self.assertTrue(found[cid].evidence.startswith("(no live firing recorded)"))
        self.assertIn("debug", found["live-bash"].evidence)

    def test_current_version_firings_pass(self):
        self.events({"version": VERSION, "kind": "session_start"},
                    {"version": VERSION, "kind": "read_deny", "guard": 0, "unknown": 0},
                    {"version": VERSION, "kind": "handback_deny"},
                    {"version": VERSION, "kind": "bash_replace", "replaced": 1},
                    {"version": VERSION, "kind": "return_block"})
        for cid, r in self.live().items():
            self.assertEqual("PASS", r.status, cid)

    def test_what_does_not_count(self):
        self.events({"version": "1999.01.01-1", "kind": "session_start"},
                    {"version": VERSION, "kind": "read_deny", "guard": 1, "unknown": 0},
                    {"version": VERSION, "kind": "read_deny", "guard": 0, "unknown": 1},
                    {"version": VERSION, "kind": "bash_replace", "replaced": 0},
                    {"version": VERSION, "kind": "return_pass"})
        found = self.live()
        for cid in LIVE_IDS:
            self.assertEqual("SKIP", found[cid].status, cid)
        self.assertIn("guard=1", found["live-read"].evidence)
        self.assertIn("unknown=1", found["live-read"].evidence)

    def test_live_skip_not_counted(self):
        R = doctor.Result
        self.assertEqual(0, doctor.exit_code([R("live-read", "SKIP", "(no live firing recorded)")], False))
        self.assertEqual(1, doctor.exit_code([R("replay-read", "SKIP", "no temporary folder")], False))


# --- output and exit codes -------------------------------------------------------------------------------
class OutputTests(DoctorCase):
    def test_exit_codes(self):
        R = doctor.Result
        self.assertEqual(0, doctor.exit_code([R("paths", "WARN", "x"), R("hook-errors", "SKIP", "x")], False))
        self.assertEqual(1, doctor.exit_code([R("start-load", "FAIL", "x")], False))
        self.assertEqual(2, doctor.exit_code([R("paths", "PASS", "x")], True))
        proc = subprocess.run([sys.executable, str(DOCTOR), "--no-such-option"], capture_output=True, text=True)
        self.assertEqual(2, proc.returncode)

    def test_internal_error_in_a_check_is_skip_and_exit_2(self):
        results, internal = doctor.guarded("paths", lambda: 1 / 0)
        self.assertTrue(internal)
        self.assertEqual("SKIP", results[0].status)
        self.assertIn("internal error", results[0].evidence)

    def run_cli(self, *extra):
        plugin = plugin_copy(self.tmp / "plugin")
        align_versions(plugin)
        env = dict(os.environ)
        env.pop("HANDOFF_LOG", None)
        return subprocess.run([sys.executable, str(plugin / "scripts" / "doctor.py"), "--home", str(self.home),
                               "--cwd", str(self.proj), "--python", sys.executable, *extra],
                              capture_output=True, text=True, encoding="utf-8", env=env, timeout=300)

    def test_clean_run_folds_pass_lines_and_exits_0(self):
        proc = self.run_cli()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertTrue(SUMMARY.match(lines[-1]), lines[-1])
        self.assertEqual("0", SUMMARY.match(lines[-1]).group(3))
        for line in lines[:-1]:
            m = LINE.match(line)
            self.assertIsNotNone(m, line)
            self.assertNotEqual("PASS", m.group(2), line)

    def test_verbose_shows_every_line_and_the_counts_add_up(self):
        proc = self.run_cli("--verbose")
        lines = proc.stdout.splitlines()
        rows = [LINE.match(l) for l in lines[:-1]]
        self.assertTrue(all(rows), lines)
        ids = [m.group(1) for m in rows]
        for cid in REPLAY_IDS + LIVE_IDS + ("python-version", "start-load", "paths"):
            self.assertIn(cid, ids)
        counts = [int(n) for n in SUMMARY.match(lines[-1]).groups()]
        self.assertEqual(len(rows), sum(counts))
        self.assertEqual(sum(1 for m in rows if m.group(2) == "PASS"), counts[0])


# --- developer mode --------------------------------------------------------------------------------------
class DevModeTests(DoctorCase):
    def cli(self, *args):
        env = dict(os.environ)
        env.pop("HANDOFF_LOG", None)
        return subprocess.run([sys.executable, str(DOCTOR), *args, "--home", str(self.home)], capture_output=True,
                              text=True, encoding="utf-8", env=env, timeout=120)

    def test_on_status_off(self):
        self.assertIn("developer mode: on", self.cli("dev", "on").stdout)
        data = json.loads((self.claude / "state" / "devenv-dev.json").read_text(encoding="utf-8"))
        self.assertTrue(data["on"])
        self.assertIn("developer mode: on", self.cli("dev", "status").stdout)
        proc = self.cli("dev", "off")
        self.assertEqual(0, proc.returncode)
        self.assertIn("developer mode: off", proc.stdout)

    def test_report_when_off_names_developer_mode(self):
        proc = self.cli("dev", "report")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("developer mode is off", proc.stdout)
        self.assertNotIn("HANDOFF_LOG", proc.stdout + proc.stderr)

    def test_run_report_default_log_names_developer_mode(self):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        env.pop("HANDOFF_LOG", None)
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "run_report.py")], capture_output=True,
                              text=True, encoding="utf-8", env=env, timeout=120)
        self.assertEqual(2, proc.returncode)
        self.assertIn("developer mode is off", proc.stderr)
        self.assertNotIn("HANDOFF_LOG=off", proc.stderr)

    def test_dev_report_counts(self):
        self.cli("dev", "on")
        rows = [{"version": VERSION, "kind": "read_deny", "guard": 0, "unknown": 0},
                {"version": VERSION, "kind": "read_deny", "guard": 1, "unknown": 0},
                {"version": VERSION, "kind": "return_pass", "bytes": 100},
                {"version": VERSION, "kind": "return_block", "lines": 40, "bytes": 250},
                {"version": "2026.01.01-1", "kind": "handback_deny", "lines": 31, "bytes": 50}]
        path = self.claude / "handoffs" / ".state" / "events.jsonl"
        self.write(path, "\n".join(json.dumps(dict({"ts": "2026-11-10T00:00:00Z"}, **r)) for r in rows)
                   + "\nnot json\n")
        proc = self.cli("dev", "report")
        self.assertEqual(0, proc.returncode, proc.stderr)
        out = proc.stdout
        self.assertIn(f"version {VERSION}: read_deny=2 (guard=1 unknown=0) return_block=1 return_pass=1 "
                      f"return_bytes=350", out)
        self.assertIn("version 2026.01.01-1: handback_deny=1 return_bytes=50", out)
        self.assertIn("1 unreadable", out)
        self.assertIn("run log: none", out)

    def test_dev_off_is_not_guarded_by_the_lean_off_guard(self):
        state = self.tmp / "state"
        load(ROOT / "scripts" / "devenv_state.py", "ds_for_doctor_test").lean_set(True, str(self.proj), root=state)
        payload = {"session_id": "s", "cwd": str(self.proj), "hook_event_name": "PreToolUse", "tool_name": "Bash",
                   "tool_input": {"command": "devenv-py /p/scripts/doctor.py dev off --py /usr/bin/python3"}}
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "hook_read.py"), "--root", str(state)],
                              input=json.dumps(payload), capture_output=True, text=True, timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("", proc.stdout.strip())

    def test_init_project_creates_the_project_file(self):
        env = dict(os.environ)
        proc = subprocess.run([sys.executable, str(DOCTOR), "init-project", "--cwd", str(self.proj)],
                              capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertTrue((self.proj / ".claude" / "devenv.local.md").is_file())
        self.assertIn("created:", proc.stdout)


class ContextBudgetHomeTests(DoctorCase):
    def test_measure_takes_the_home_folder(self):
        budget = load(ROOT / "scripts" / "context_budget.py", "cb_for_doctor_test")
        self.write(self.claude / "CLAUDE.md", "abc")
        rows = dict((str(p), s) for p, s in budget.measure(self.proj, home=self.home))
        self.assertEqual(3, rows[str(self.claude / "CLAUDE.md")])


# --- the skill -------------------------------------------------------------------------------------------
class DoctorSkillTests(test_docs.Base):
    @classmethod
    def setUpClass(cls):
        cls.raw = test_docs.read(SKILL)
        cls.text = " ".join(cls.raw.split())

    def test_user_only_and_one_allowed_rule(self):
        fields = test_docs.frontmatter(self.raw)
        self.assertEqual("doctor", fields.get("name"))
        self.assertEqual("true", fields.get("disable-model-invocation"))
        self.assertLessEqual(len(fields["description"]), 300)
        self.assertEqual([f"Bash({test_docs.SCRIPT_PREFIX}doctor.py *)"],
                         test_docs.allowed_rules(fields.get("allowed-tools")))

    def test_calls_pass_the_hook_interpreter(self):
        call = test_docs.SCRIPT_PREFIX + "doctor.py --cwd ${CLAUDE_PROJECT_DIR} --python ${user_config.python}"
        self.has(call + " " + test_docs.PY_OPTION)
        for arg in ("dev on", "dev off", "dev status", "dev report"):
            self.has(test_docs.SCRIPT_PREFIX + f"doctor.py {arg} " + test_docs.PY_OPTION)
        self.has(test_docs.SCRIPT_PREFIX + "doctor.py init-project --cwd ${CLAUDE_PROJECT_DIR} "
                 + test_docs.PY_OPTION)

    def test_output_is_passed_on_unchanged_with_each_scope(self):
        self.has("Pass the script output on unchanged")
        self.has("script, interpreter, registered command line")
        self.has("(no live firing recorded)")
        self.has("debug")

    def test_no_personal_traces(self):
        for n, line in enumerate(self.raw.splitlines(), 1):
            self.assertIsNone(re.search("[\uac00-\ud7a3]", line), f"{n}: {line}")
            self.assertNotIn("/Us" + "ers/", line)  # split so the public scan never matches this file


if __name__ == "__main__":
    unittest.main()
