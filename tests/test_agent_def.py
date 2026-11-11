"""Tests for scripts/agent_def.py: which definition file a subagent type resolves to, and what it pins.

Every run uses a fake home (user agents, a fake install record) and a fake plugin folder; nothing here reads the
real home folder.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "agent_def.py"
FOUND, NONE, USAGE, BROKEN, RECORD = 0, 1, 2, 3, 5


def definition(name, model="opus", effort="high", extra=""):
    return f"---\nname: {name}\ndescription: test agent\nmodel: {model}\neffort: {effort}\n{extra}---\n\nBody.\n"


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude" / "plugins").mkdir(parents=True)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.plugin = self.tmp / "cache" / "kit" / "1.0.0"
        (self.plugin / ".claude-plugin").mkdir(parents=True)
        (self.plugin / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "kit"}), encoding="utf-8")
        self.record({"kit@market": [{"scope": "user", "installPath": str(self.plugin)}]})

    def record(self, plugins, raw=None):
        path = self.home / ".claude" / "plugins" / "installed_plugins.json"
        path.write_text(raw if raw is not None else json.dumps({"version": 2, "plugins": plugins}), encoding="utf-8")

    def put(self, folder, rel, text):
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def user_agent(self, rel, text):
        return self.put(self.home / ".claude" / "agents", rel, text)

    def project_agent(self, rel, text, top=None):
        return self.put((top or self.repo) / ".claude" / "agents", rel, text)

    def plugin_agent(self, rel, text):
        return self.put(self.plugin / "agents", rel, text)

    def run_tool(self, *args, cwd=None):
        env = dict(os.environ, HOME=str(self.tmp / "not-home"), USERPROFILE=str(self.tmp / "not-home"))
        proc = subprocess.run([sys.executable, str(SCRIPT), *args, "--home", str(self.home),
                               "--cwd", str(cwd or self.repo)], capture_output=True, text=True, encoding="utf-8",
                              env=env, cwd=str(self.tmp), timeout=60)
        lines = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
        return proc, lines

    def one(self, *args, code=FOUND, cwd=None):
        proc, lines = self.run_tool(*args, cwd=cwd)
        self.assertEqual(code, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(1, len(lines), proc.stdout)
        return lines[0]


class SourceTests(Case):
    def test_user_definition_and_its_pinned_fields(self):
        path = self.user_agent("worker.md", definition("worker", "sonnet", "medium",
                                                         "tools: Read, Grep\nomitClaudeMd: true\n"))
        out = self.one("worker")
        self.assertEqual({"found": True, "type": "worker", "source": "user", "path": str(path), "model": "sonnet",
                          "effort": "medium", "tools": "Read, Grep", "omitClaudeMd": True, "shadowed": [],
                          "reason": None}, out)

    def test_missing_keys_are_null_and_a_yaml_tool_list_is_a_list(self):
        self.user_agent("sub/lister.md", "---\nname: lister\ndescription: >\n  folded\n  text\ntools:\n  - Read\n"
                                         "  - Bash\n---\nBody.\n")
        out = self.one("lister")
        self.assertEqual((None, None, ["Read", "Bash"], None),
                         (out["model"], out["effort"], out["tools"], out["omitClaudeMd"]))

    def test_name_comes_from_the_frontmatter_not_the_file_name(self):
        self.user_agent("file-name.md", definition("real-name"))
        self.assertEqual("user", self.one("real-name")["source"])
        self.assertEqual("builtin-unknown", self.one("file-name", code=NONE)["source"])

    def test_project_definition_shadows_the_user_one(self):
        user = self.user_agent("worker.md", definition("worker", "haiku"))
        project = self.project_agent("worker.md", definition("worker", "opus"))
        out = self.one("worker")
        self.assertEqual(("project", str(project), "opus"), (out["source"], out["path"], out["model"]))
        self.assertEqual([{"source": "user", "path": str(user)}], out["shadowed"])

    def test_the_project_folder_closest_to_the_working_folder_wins(self):
        top = self.project_agent("worker.md", definition("worker", "opus"))
        inner_dir = self.repo / "pkg" / "deep"
        inner_dir.mkdir(parents=True)
        inner = self.project_agent("worker.md", definition("worker", "sonnet"), top=self.repo / "pkg")
        out = self.one("worker", cwd=inner_dir)
        self.assertEqual((str(inner), "sonnet"), (out["path"], out["model"]))
        self.assertEqual([{"source": "project", "path": str(top)}], out["shadowed"])
        self.assertEqual(str(top), self.one("worker")["path"], "from the toplevel the inner folder is not seen")

    def test_plugin_definition_by_its_namespaced_type(self):
        path = self.plugin_agent("rescue.md", definition("rescue", "sonnet", "low"))
        nested = self.plugin_agent("review/security.md", definition("security"))
        out = self.one("kit:rescue")
        self.assertEqual(("plugin", str(path), "sonnet", "low"), (out["source"], out["path"], out["model"], out["effort"]))
        self.assertEqual(str(nested), self.one("kit:review:security")["path"], "a subfolder is part of the name")
        self.assertFalse(self.one("rescue", code=NONE)["found"], "a plugin agent needs its plugin prefix")

    def test_plugin_manifest_agents_list_replaces_the_default_folder(self):
        self.plugin_agent("default.md", definition("default"))
        listed = self.put(self.plugin, "custom/listed.md", definition("listed"))
        (self.plugin / ".claude-plugin" / "plugin.json").write_text(
            json.dumps({"name": "kit", "agents": ["./custom/listed.md"]}), encoding="utf-8")
        self.assertEqual(str(listed), self.one("kit:listed")["path"])
        self.assertIn("no agent", self.one("kit:default", code=NONE)["reason"])

    def test_a_manifest_it_cannot_read_is_an_install_record_error_not_an_absent_definition(self):
        listed = self.put(self.plugin, "custom/listed.md", definition("listed", "opus", "high"))
        manifest = self.plugin / ".claude-plugin" / "plugin.json"
        for raw in ("{bad json", "[1, 2]", json.dumps({"name": "kit", "agents": 7}), "\udcff"):
            with self.subTest(raw=raw):
                if raw == "\udcff":
                    manifest.write_bytes(b"\xff\xfe{")
                else:
                    manifest.write_text(raw, encoding="utf-8")
                out = self.one("kit:listed", code=RECORD)
                self.assertFalse(out["found"])
                self.assertIn("plugin.json", out["reason"])
        manifest.unlink()  # no manifest at all: the default folder, as before
        self.assertIn("no agent", self.one("kit:listed", code=NONE)["reason"])
        self.assertTrue(listed.is_file())


class CaseTests(Case):
    def test_types_match_whatever_their_case_and_surrounding_space(self):
        path = self.user_agent("worker.md", definition("worker", "sonnet", "high"))
        rescue = self.plugin_agent("rescue.md", definition("rescue"))
        for asked in ("Worker", "WORKER", " worker ", "wOrKeR"):
            with self.subTest(asked):
                out = self.one(asked)
                self.assertEqual((asked.strip(), str(path)), (out["type"], out["path"]))
        for asked in ("KIT:rescue", "Kit:Rescue", " kit:rescue"):
            with self.subTest(asked):
                self.assertEqual(str(rescue), self.one(asked)["path"])
        self.record({"Kit@market": [{"scope": "user", "installPath": str(self.plugin)}]})
        self.assertEqual(str(rescue), self.one("kit:rescue")["path"], "the install record key in another case")
        self.user_agent("upper.md", definition("Upper-Name"))
        self.assertTrue(self.one("upper-name")["found"])


class NotFoundTests(Case):
    def test_plain_name_without_a_file_is_builtin_or_unknown(self):
        out = self.one("general-purpose", code=NONE)
        self.assertEqual((False, "builtin-unknown", None), (out["found"], out["source"], out["path"]))
        self.assertIn("built-in", out["reason"])

    def test_plugin_not_installed_and_agent_missing_differ(self):
        out = self.one("other:agent", code=NONE)
        self.assertEqual(("plugin", False), (out["source"], out["found"]))
        self.assertIn("not installed", out["reason"])
        out = self.one("kit:nothing", code=NONE)
        self.assertIn("no agent nothing in plugin kit", out["reason"])

    def test_broken_frontmatter_is_a_configuration_error(self):
        for text in ("---\nname: worker\n", "---\nname: worker\nthis is not yaml\n---\n",
                     "---\nname: worker\nname: again\n---\n"):
            with self.subTest(text):
                path = self.user_agent("worker.md", text)
                out = self.one("worker", code=BROKEN)
                self.assertEqual((False, "user", str(path)), (out["found"], out["source"], out["path"]))
                self.assertIn("frontmatter", out["reason"])
        self.user_agent("worker.md", definition("worker"))
        self.plugin_agent("bad.md", "---\nmodel opus\n---\n")
        self.assertEqual(BROKEN, self.run_tool("kit:bad")[0].returncode)

    def test_install_record_unreadable_or_ambiguous_is_its_own_code(self):
        self.plugin_agent("rescue.md", definition("rescue"))
        self.record(None, raw="{not json")
        out = self.one("kit:rescue", code=RECORD)
        self.assertIn("install record", out["reason"])
        self.user_agent("worker.md", definition("worker"))
        self.assertEqual("user", self.one("worker")["source"], "a type outside plugins never reads the record")
        other = {"scope": "user", "installPath": str(self.tmp / "other")}
        self.record({"kit@market": [{"scope": "user", "installPath": str(self.plugin)}, other]})
        self.assertIn("cannot choose", self.one("kit:rescue", code=RECORD)["reason"])
        project = {"scope": "project", "projectPath": "/p", "installPath": str(self.tmp / "other")}
        self.record({"kit@market": [project, {"scope": "user", "installPath": str(self.plugin)}]})
        self.assertTrue(self.one("kit:rescue")["found"], "the one user-scope entry among several")
        self.record({"kit@a": [{"scope": "user", "installPath": str(self.plugin)}],
                     "kit@b": [{"scope": "user", "installPath": str(self.tmp / "other")}]})
        self.one("kit:rescue", code=RECORD)


class DocumentationFileTests(Case):
    def test_files_without_a_name_are_documentation_and_skipped(self):
        user = self.user_agent("rv.md", definition("rv", "opus"))
        self.project_agent("rv.md", "---\ndescription: notes\n---\n")
        self.project_agent("README.md", "# agents\nNo frontmatter here.\n")
        out = self.one("rv")
        self.assertEqual(("user", str(user)), (out["source"], out["path"]), "a name-less file shadows nothing")
        self.user_agent("README.md", "# my agents\n")
        self.user_agent("worker.md", "name: worker\n")
        self.assertEqual("builtin-unknown", self.one("worker", code=NONE)["source"], "no frontmatter, no definition")
        proc, lines = self.run_tool("--all")
        self.assertEqual(FOUND, proc.returncode, proc.stderr)
        self.assertEqual(["rv"], [x["type"] for x in lines])

    def test_inline_comments_are_not_part_of_a_value(self):
        self.user_agent("c.md", "---\nname: c # the name\ndescription: d\nmodel: opus # pinned\neffort: \"high # quoted\"\n---\n")
        out = self.one("c")
        self.assertEqual(("opus", "high # quoted"), (out["model"], out["effort"]))
        self.user_agent("q.md", "---\nname: \"q\" # quoted name\ndescription: d\nmodel: \"opus\" # pinned\neffort: 'high'  # pinned\n---\n")
        out = self.one("q")
        self.assertEqual(("opus", "high"), (out["model"], out["effort"]), "a comment after a quoted value")


class YamlTests(Case):
    """Frontmatter is YAML: a value Claude Code reads one way is read the same way, and a form this reader does not
    support makes the definition unreadable instead of absent."""

    def test_block_folded_quoted_and_multi_line_values_read_as_yaml_does(self):
        cases = {
            "name: >-\n  worker\n": "worker",
            "name: |-\n  worker\n": "worker",
            "name: >\n  worker\n": "worker",
            "name:\n  worker\n": "worker",
            "name: \"wor\\qker\"\n": None,  # not a YAML escape: Claude Code skips the file, this reader stops
            "name: 'worker'\n": "worker",
            "name: \"worker\"\n": "worker",
            "name: wor\n  # a comment line\n": "wor",
        }
        for head, name in cases.items():
            with self.subTest(head=head):
                path = self.user_agent("w.md", f"---\n{head}description: d\nmodel: opus\neffort: high\n---\n")
                if name is None:
                    self.assertEqual(BROKEN, self.run_tool("worker")[0].returncode)
                    continue
                out = self.one(name)
                self.assertEqual(("opus", "high", str(path)), (out["model"], out["effort"], out["path"]))

    def test_a_folded_pin_is_the_pin(self):
        self.user_agent("w.md", "---\nname: worker\ndescription: d\nmodel: >-\n  opus\neffort: |\n  high\n---\n")
        out = self.one("worker")
        self.assertEqual("opus", out["model"])
        self.assertEqual("high", out["effort"].strip())

    def test_flow_and_block_lists(self):
        self.user_agent("w.md", "---\nname: worker\ndescription: d\ntools: [Read, \"Grep\"]\n---\n")
        self.assertEqual(["Read", "Grep"], self.one("worker")["tools"])
        self.user_agent("w.md", "---\nname: worker\ndescription: d\ntools:\n- Read\n- Bash\n---\n")
        self.assertEqual(["Read", "Bash"], self.one("worker")["tools"])

    def test_unsupported_forms_are_unreadable_not_absent(self):
        for head in ("name: &a worker\n", "name: *a\n", "name: !!str worker\n", "name: {a: b}\n",
                     "name: worker: two\n", "name:worker\n", "\tname: worker\n", "model: [opus, [x]]\n"):
            with self.subTest(head=head):
                text = f"---\n{head}description: d\n---\n"
                if not head.startswith(("name", "\t")):
                    text = f"---\nname: worker\n{head}description: d\n---\n"
                self.user_agent("notes.md", text)
                out = self.one("worker", code=BROKEN)
                self.assertFalse(out["found"])
                self.assertIn("notes.md", out["reason"])

    def test_an_unreadable_file_ahead_of_the_match_blocks_it_and_one_behind_does_not(self):
        self.user_agent("worker.md", definition("worker", "opus", "high"))
        self.project_agent("odd.md", "---\nname: &x worker\ndescription: d\nmodel: haiku\n---\n")
        self.assertIn("odd.md", self.one("worker", code=BROKEN)["reason"])
        self.assertEqual(BROKEN, self.run_tool("general-purpose")[0].returncode, "an unknown name cannot be told")
        (self.repo / ".claude" / "agents" / "odd.md").unlink()
        self.project_agent("worker.md", definition("worker", "sonnet", "low"))
        self.user_agent("odd.md", "---\nname: &x other\ndescription: d\n---\n")
        self.assertEqual("project", self.one("worker")["source"])

    def test_nested_mappings_of_other_keys_are_kept_out_of_the_way(self):
        self.user_agent("w.md", "---\nname: worker\ndescription: d\nhooks:\n  PreToolUse:\n    - matcher: Bash\n"
                                "model: opus\neffort: high\n---\n")
        out = self.one("worker")
        self.assertEqual(("opus", "high"), (out["model"], out["effort"]))


class LoaderSkipTests(Case):
    """Claude Code skips a project or user file whose `name` has no `description`, starts with `-`, holds `:` or is
    over 256 characters (code.claude.com/docs/en/sub-agents, "Subagent files Claude Code skips"): so does this."""

    def test_a_definition_without_a_description_hides_nothing(self):
        user = self.user_agent("worker.md", definition("worker", "opus", "high"))
        self.project_agent("worker.md", "---\nname: worker\nmodel: haiku\neffort: low\n---\n")
        out = self.one("worker")
        self.assertEqual(("user", str(user), "opus"), (out["source"], out["path"], out["model"]))
        self.project_agent("worker.md", "---\nname: worker\ndescription:\nmodel: haiku\n---\n")
        self.assertEqual("user", self.one("worker")["source"], "a null description is no description")

    def test_names_the_loader_refuses_are_skipped(self):
        for name in ("-worker", "a:worker", "w" * 257):
            with self.subTest(name=name[:10]):
                self.user_agent("x.md", definition(name))
                proc, _ = self.run_tool("--all")
                self.assertEqual(FOUND, proc.returncode, proc.stderr)
                self.assertEqual([], [x for x in self.run_tool("--all")[1] if x["source"] == "user"])


class RecordShapeTests(Case):
    def test_an_install_record_of_the_wrong_shape_is_an_error_not_an_absent_plugin(self):
        self.plugin_agent("worker.md", definition("worker"))
        for plugins in ({"kit@market": {"scope": "user", "installPath": "/plugin"}}, {"kit@market": ["x"]},
                        ["kit@market"], {"kit@market": None}):
            with self.subTest(plugins=plugins):
                self.record(plugins)
                out = self.one("kit:worker", code=RECORD)
                self.assertIn("install record", out["reason"])


class ManyTests(Case):
    def test_several_types_one_line_each_in_the_order_asked(self):
        self.user_agent("a.md", definition("a"))
        self.plugin_agent("p.md", definition("p"))
        proc, lines = self.run_tool("a", "missing", "kit:p")
        self.assertEqual(NONE, proc.returncode)
        self.assertEqual([("a", True), ("missing", False), ("kit:p", True)], [(x["type"], x["found"]) for x in lines])
        self.user_agent("b.md", "---\nbroken\n---\n")
        proc, _ = self.run_tool("a", "missing", "b")
        self.assertEqual(BROKEN, proc.returncode, "a broken definition outranks a missing one")

    def test_all_lists_every_definition_with_the_shadowed_ones(self):
        self.user_agent("worker.md", definition("worker"))
        self.project_agent("worker.md", definition("worker"))
        self.user_agent("solo.md", definition("solo"))
        self.plugin_agent("p.md", definition("p"))
        proc, lines = self.run_tool("--all")
        self.assertEqual(FOUND, proc.returncode, proc.stderr)
        seen = {(x["type"], x["source"], x["active"]) for x in lines}
        self.assertEqual({("worker", "project", True), ("worker", "user", False), ("solo", "user", True),
                          ("kit:p", "plugin", True)}, seen)

    def test_usage_errors(self):
        for args in ((), ("--all", "a"), ("a", "--bogus"), ("bad name",)):
            with self.subTest(args):
                self.assertEqual(USAGE, self.run_tool(*args)[0].returncode)


if __name__ == "__main__":
    unittest.main()
