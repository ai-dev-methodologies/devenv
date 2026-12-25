"""Tests for scripts/hook_agent.py (PreToolUse on Agent, older name Task): model and effort on every subagent
call, and the values a definition pins.

The hook runs with `--root <tmp>` standing in for ~/.claude (baseline state, user agents, install record) and HOME
pointed at a temporary folder, so the real home is never read. The group that installs the tier definitions is
read from the shipped manifest, so no tier name is written here.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
from unittest import mock
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "scripts" / "hook_agent.py"


def tier_group():
    spec = importlib.util.spec_from_file_location("baseline_sync_for_hook_agent", ROOT / "scripts" / "baseline_sync.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _, groups = module.read_manifest(ROOT / "baseline")
    found = {g for t, g in groups.items() if t.startswith("agents/")}
    assert len(found) == 1, found
    return found.pop()


GROUP = tier_group()
FORCE_VARS = ("CLAUDE_CODE_SUBAGENT_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL_FORCE")
FORK_PROMPT = "FORK_REASON: conversation-context\nCarry on from here."
MARK = "devenv-requires-line"  # the definition key that asks the gate for one prompt line
ORDER_MARK = "devenv-requires-order-line"  # the definition key that asks for the `Order file` line


def definition(name, model=None, effort=None):
    lines = ["---", f"name: {name}", "description: test"]
    lines += [f"model: {model}"] if model else []
    lines += [f"effort: {effort}"] if effort else []
    return "\n".join(lines + ["---", "", "Body.", ""])


class Case(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ)  # this machine's CLAUDE_CONFIG_DIR never reaches a test or its runs
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root = self.tmp / "claude"
        (self.root / "state").mkdir(parents=True)
        self.proj = self.tmp / "proj"
        self.proj.mkdir()
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        self.chosen()
        self.agent("pinned-agent", "opus", "xhigh")
        self.agent("model-only", "sonnet")
        self.agent("full-id", "claude-opus-5-5", "high")
        self.agent("inherits", "inherit", "medium")

    def chosen(self, groups=None, consent=True):
        state = {"version": "x", "consent": consent, "groups": [GROUP] if groups is None else groups}
        (self.root / "state" / "devenv-baseline.json").write_text(json.dumps(state), encoding="utf-8")

    def agent(self, name, model=None, effort=None, folder=None):
        path = (folder or self.root / "agents") / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(definition(name, model, effort), encoding="utf-8")
        return path

    def call(self, subagent_type="pinned-agent", tool="Agent", agent_id=None, **fields):
        tool_input = {"description": "d", "prompt": "p", "subagent_type": subagent_type, **fields}
        if subagent_type is None:
            tool_input.pop("subagent_type")
        data = {"session_id": "00000000-0000-4000-8000-0000000000ag", "cwd": str(self.proj),
                "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                "tool_use_id": "toolu_1"}
        if agent_id:
            data.update(agent_id=agent_id, agent_type="general-purpose")
        return data

    def run_hook(self, data=None, raw=None, **extra_env):
        env = dict(os.environ, HOME=str(self.tmp / "home"), USERPROFILE=str(self.tmp / "home"))
        for name in FORCE_VARS:  # this machine's own setting never reaches a test
            env.pop(name, None)
        env.update(extra_env)
        proc = subprocess.run([sys.executable, str(HOOK), "--root", str(self.root)],
                              input=raw if raw is not None else json.dumps(data), capture_output=True, text=True,
                              encoding="utf-8", cwd=str(self.proj), env=env, timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout) if proc.stdout.strip() else None

    def denied(self, data):
        out = self.run_hook(data)
        spec = (out or {}).get("hookSpecificOutput") or {}
        self.assertEqual("deny", spec.get("permissionDecision"), out)
        return spec["permissionDecisionReason"]

    def denied_raw(self, raw):
        out = self.run_hook(raw=raw)
        spec = (out or {}).get("hookSpecificOutput") or {}
        self.assertEqual("deny", spec.get("permissionDecision"), out)
        return spec["permissionDecisionReason"]

    def passed(self, data):
        out = self.run_hook(data)
        self.assertNotEqual("deny", ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision"), out)
        return out


class MissingFieldTests(Case):
    def test_a_call_without_model_or_effort_is_denied_naming_the_field(self):
        reason = self.denied(self.call(model="opus"))
        self.assertIn("`effort`", reason)
        self.assertNotIn("`model`", reason)
        reason = self.denied(self.call("general-purpose"))
        self.assertIn("`model` and `effort`", reason)
        self.assertIn("general-purpose", reason)
        self.denied(self.call(None, model="opus"))
        self.denied(self.call("general-purpose", model="", effort="high"))

    def test_the_older_tool_name_and_subagent_calls_are_checked(self):
        self.denied(self.call("general-purpose", tool="Task"))
        self.denied(self.call("general-purpose", agent_id="a1"))

    def test_statusline_setup_and_fork_need_neither(self):
        self.assertIsNone(self.passed(self.call("statusline-setup")))
        self.assertIsNone(self.passed(self.call("fork", prompt=FORK_PROMPT)))
        self.assertIsNone(self.passed(self.call("fork", effort="high", prompt=FORK_PROMPT)))

    def test_a_fork_without_its_reason_line_is_denied(self):
        for prompt in ("Go on.", "FORK_REASON: bigger model", "Say FORK_REASON: conversation-context here"):
            with self.subTest(prompt=prompt):
                reason = self.denied(self.call("fork", prompt=prompt))
                self.assertIn("FORK_REASON: conversation-context", reason)
        self.assertIsNone(self.passed(self.call("fork", prompt="  FORK_REASON: conversation-context  \nGo on.")))

    def test_other_tools_pass(self):
        data = self.call()
        data["tool_name"] = "Bash"
        self.assertIsNone(self.passed(data))


class PinTests(Case):
    def test_matching_pins_pass_including_xhigh(self):
        self.assertIsNone(self.passed(self.call(model="opus", effort="xhigh")))

    def test_a_cheaper_call_of_a_pinned_type_is_denied_with_both_values(self):
        reason = self.denied(self.call(model="haiku", effort="low"))
        for needle in ("pinned-agent", "model opus", "effort xhigh", "model haiku", "effort low"):
            self.assertIn(needle, reason)
        self.denied(self.call(model="opus", effort="high"))
        self.denied(self.call(model="sonnet", effort="xhigh"))

    def test_only_the_pinned_fields_are_compared(self):
        self.assertIsNone(self.passed(self.call("model-only", model="sonnet", effort="low")))
        self.denied(self.call("model-only", model="opus", effort="low"))
        self.denied(self.call("model-only", model="sonnet"))  # rule 1 still needs effort
        self.assertIsNone(self.passed(self.call("inherits", model="haiku", effort="medium")))
        self.denied(self.call("inherits", model="haiku", effort="high"))

    def test_a_full_model_id_matches_its_alias(self):
        self.assertIsNone(self.passed(self.call("full-id", model="opus", effort="high")))
        self.denied(self.call("full-id", model="sonnet", effort="high"))

    def test_type_without_a_definition_needs_only_the_fields(self):
        self.assertIsNone(self.passed(self.call("general-purpose", model="haiku", effort="low")))

    def test_project_definition_wins_over_the_user_one(self):
        self.agent("pinned-agent", "sonnet", "low", folder=self.proj / ".claude" / "agents")
        self.assertIsNone(self.passed(self.call(model="sonnet", effort="low")))
        self.denied(self.call(model="opus", effort="xhigh"))


class NameTests(Case):
    """A `name` only on a type whose definition pins both model and effort, as `<task>-<model>-<effort>` with the
    values that type runs with (cases moved from the spawn gate this one generalizes)."""

    def test_a_name_with_the_applied_values_passes(self):
        self.assertIsNone(self.passed(self.call(model="opus", effort="xhigh", name="look-opus-xhigh")))
        self.assertIsNone(self.passed(self.call(model="opus", effort="xhigh", name="fix-2-auth-opus-xhigh")))

    def test_an_empty_name_is_no_name(self):
        self.assertIsNone(self.passed(self.call(model="opus", effort="xhigh", name="")))
        self.assertIsNone(self.passed(self.call("general-purpose", model="opus", effort="low", name="  ")))

    def test_name_tokens_other_than_the_applied_values_are_denied(self):
        reason = self.denied(self.call(model="opus", effort="xhigh", name="look-haiku-low"))
        for needle in ("look-haiku-low", "model opus", "effort xhigh"):
            self.assertIn(needle, reason)
        self.denied(self.call(model="opus", effort="xhigh", name="look-opus-high"))
        self.denied(self.call(model="opus", effort="xhigh", name="look-sonnet-xhigh"))

    def test_a_name_outside_the_grammar_is_denied(self):
        for name in ("Look_Opus", "look", "look-opus", "Look-opus-xhigh", "look--opus-xhigh", "-opus-xhigh",
                     "look-opus-xhigh ", "x" * 60 + "-opus-xhigh"):
            with self.subTest(name=name):
                if name.strip() != name:
                    self.assertIsNone(self.passed(self.call(model="opus", effort="xhigh", name=name)))
                    continue
                reason = self.denied(self.call(model="opus", effort="xhigh", name=name))
                self.assertIn("<task>-<model>-<effort>", reason)

    def test_a_name_on_a_type_without_both_pins_is_denied(self):
        for kind, model, effort in (("general-purpose", "opus", "low"), ("model-only", "sonnet", "low"),
                                    ("inherits", "haiku", "medium"), ("no-such-type", "opus", "high")):
            with self.subTest(kind=kind):
                self.assertIsNone(self.passed(self.call(kind, model=model, effort=effort)))
                reason = self.denied(self.call(kind, model=model, effort=effort, name=f"t-{model}-{effort}"))
                self.assertIn("pins no model and effort", reason)
                self.assertIn("without a name", reason)

    def test_a_full_model_id_pin_takes_its_alias_as_the_token(self):
        self.assertIsNone(self.passed(self.call("full-id", model="opus", effort="high", name="x-opus-high")))
        self.denied(self.call("full-id", model="opus", effort="high", name="x-claude-high"))
        self.denied(self.call("full-id", model="opus", effort="high", name="x-5-high"))

    def test_a_name_that_is_not_a_string_is_denied(self):
        reason = self.denied(self.call(model="opus", effort="xhigh", name=["look-opus-xhigh"]))
        self.assertIn("`name`", reason)

    def test_names_are_not_checked_where_the_gate_is_off(self):
        self.chosen([], True)
        self.assertIsNone(self.passed(self.call("general-purpose", model="opus", effort="low", name="t-opus-low")))


class RequiredLineTests(Case):
    """A definition with `devenv-requires-line: <label>` is called only with one prompt line `<label>: <number>`."""

    def setUp(self):
        super().setUp()
        path = self.agent("upper-agent", "opus", "high")
        path.write_text(path.read_text(encoding="utf-8").replace("effort: high\n",
                                                                  f"effort: high\n{MARK}: Upgrade basis\n"),
                        encoding="utf-8")

    def upper(self, prompt):
        return self.call("upper-agent", model="opus", effort="high", prompt=prompt)

    def test_the_line_with_a_criterion_number_passes(self):
        for prompt in ("- Upgrade basis: \u2462 a fix after a design finding\nWork.", "Upgrade basis: 1",
                       "Do it.\n* Upgrade basis: \u2460"):
            with self.subTest(prompt=prompt):
                self.assertIsNone(self.passed(self.upper(prompt)))

    def test_no_line_a_value_without_a_number_or_two_lines_are_denied(self):
        for prompt in ("Work.", "- Upgrade basis: none", "- Upgrade basis: <number>", "- Upgrade basis:",
                       "- Upgrade basis: \u2460\n- Upgrade basis: \u2461", "Upgrade-basis: 1"):
            with self.subTest(prompt=prompt):
                reason = self.denied(self.upper(prompt))
                self.assertIn("Upgrade basis: <number>", reason)
                self.assertIn("upper-agent", reason)

    def test_types_without_the_key_need_no_line(self):
        self.assertIsNone(self.passed(self.call(model="opus", effort="xhigh", prompt="Work.")))

    def test_the_bundle_marks_one_tier_and_its_rule_asks_for_that_line(self):
        marked = []
        for path in sorted((ROOT / "baseline" / "files" / "agents").glob("*.md")):
            for line in path.read_text(encoding="utf-8").split("\n---\n", 1)[0].splitlines():
                if line.startswith(MARK + ":"):
                    marked.append((path.stem, line.split(":", 1)[1].strip()))
        self.assertEqual(1, len(marked), marked)
        rule = (ROOT / "baseline" / "files" / "rules" / "subagent-model-routing.md").read_text(encoding="utf-8")
        self.assertIn(f"`- {marked[0][1]}: <number>`", rule)
        self.assertIn(f"`{marked[0][0]}`", rule)

    def test_a_placed_tier_keeps_its_line_when_another_definition_hides_it(self):
        tier = next(p.stem for p in sorted((ROOT / "baseline" / "files" / "agents").glob("*.md"))
                    if f"\n{MARK}:" in p.read_text(encoding="utf-8"))
        placed = ROOT / "baseline" / "files" / "agents" / f"{tier}.md"
        (self.root / "agents" / f"{tier}.md").write_text(placed.read_text(encoding="utf-8"), encoding="utf-8")
        fields = dict(ln.split(": ", 1) for ln in placed.read_text(encoding="utf-8").split("\n---\n")[0].splitlines()
                      if ": " in ln)
        (self.proj / ".claude" / "agents").mkdir(parents=True)
        (self.proj / ".claude" / "agents" / "copy.md").write_text(
            f"---\nname: {tier}\ndescription: copy\nmodel: {fields['model']}\neffort: {fields['effort']}\n---\n", encoding="utf-8")
        call = self.call(tier, model=fields["model"], effort=fields["effort"], prompt="Work.")
        self.denied(call)


class ForcedModelTests(Case):
    """With CLAUDE_CODE_SUBAGENT_MODEL_FORCE on, Claude Code ignores definition models and a call cannot pass one
    (code.claude.com/docs/en/sub-agents, "Run every subagent on one model"): the gate asks for effort only."""

    def forced(self, data, model=None):
        env = {"CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1"}
        if model:
            env["CLAUDE_CODE_SUBAGENT_MODEL"] = model
        return self.run_hook(data, **env)

    def test_a_call_without_a_model_passes_and_effort_is_still_required(self):
        self.assertIsNone(self.forced(self.call("general-purpose", effort="high"), "haiku"))
        self.assertIsNone(self.forced(self.call(effort="xhigh"), "haiku"))
        out = self.forced(self.call("general-purpose"), "haiku")
        self.assertIn("`effort`", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertNotIn("`model`", out["hookSpecificOutput"]["permissionDecisionReason"])
        out = self.forced(self.call(effort="low"), "haiku")
        self.assertIn("effort xhigh", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_names_carry_the_forced_model(self):
        self.assertIsNone(self.forced(self.call(effort="xhigh", name="w-haiku-xhigh"), "haiku"))
        out = self.forced(self.call(effort="xhigh", name="w-opus-xhigh"), "haiku")
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        out = self.forced(self.call(effort="xhigh", name="w-opus-xhigh"))
        self.assertIn("main conversation", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_without_force_the_default_variable_changes_nothing(self):
        out = self.run_hook(self.call("general-purpose", effort="high"), CLAUDE_CODE_SUBAGENT_MODEL="haiku")
        self.assertIn("`model`", out["hookSpecificOutput"]["permissionDecisionReason"])


class DefinitionReadTests(Case):
    """The gate reads a definition as Claude Code loads it: YAML values, the files the loader skips, and an install
    record of the wrong shape (cases from a cross review)."""

    def test_a_folded_name_is_the_name_and_its_pins_hold(self):
        (self.root / "agents" / "folded.md").write_text(
            "---\nname: >-\n  folded-agent\ndescription: d\nmodel: opus\neffort: high\n---\n", encoding="utf-8")
        self.assertIn("model opus", self.denied(self.call("folded-agent", model="haiku", effort="low")))
        self.assertIsNone(self.passed(self.call("folded-agent", model="opus", effort="high")))

    def test_a_definition_it_cannot_read_is_a_refusal_not_an_absent_one(self):
        (self.root / "agents" / "odd.md").write_text("---\nname: &x odd-agent\ndescription: d\n---\n",
                                                     encoding="utf-8")
        reason = self.denied(self.call("odd-agent", model="haiku", effort="low"))
        self.assertIn("cannot judge", reason)
        self.assertIn("odd.md", reason)

    def test_a_project_file_the_loader_skips_does_not_hide_the_user_pins(self):
        (self.proj / ".claude" / "agents").mkdir(parents=True)
        (self.proj / ".claude" / "agents" / "pinned-agent.md").write_text(
            "---\nname: pinned-agent\nmodel: haiku\neffort: low\n---\n", encoding="utf-8")
        self.denied(self.call(model="haiku", effort="low"))
        self.assertIsNone(self.passed(self.call(model="opus", effort="xhigh")))

    def test_an_install_record_of_the_wrong_shape_is_a_refusal(self):
        (self.root / "plugins").mkdir()
        (self.root / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"plugins": {"kit@market": {"scope": "user", "installPath": "/plugin"}}}), encoding="utf-8")
        reason = self.denied(self.call("kit:worker", model="haiku", effort="low"))
        self.assertIn("cannot judge", reason)
        self.assertIn("install record", reason)

    def test_a_plugin_manifest_it_cannot_read_is_a_refusal(self):
        plugin = self.tmp / "kit"
        (plugin / ".claude-plugin").mkdir(parents=True)
        (plugin / "custom").mkdir()
        (plugin / "custom" / "worker.md").write_text(definition("worker", "opus", "high"), encoding="utf-8")
        (self.root / "plugins").mkdir()
        (self.root / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"plugins": {"kit@market": [{"scope": "user", "installPath": str(plugin)}]}}), encoding="utf-8")
        manifest = plugin / ".claude-plugin" / "plugin.json"
        manifest.write_text(json.dumps({"name": "kit", "agents": ["custom/worker.md"]}), encoding="utf-8")
        self.assertIn("model opus", self.denied(self.call("kit:worker", model="haiku", effort="low")))
        manifest.write_text("{bad json", encoding="utf-8")
        reason = self.denied(self.call("kit:worker", model="haiku", effort="low"))
        self.assertIn("cannot judge", reason)
        self.assertIn("plugin.json", reason)


class CaseTests(Case):
    def test_a_type_in_another_case_or_with_spaces_is_still_checked(self):
        for kind in ("Pinned-Agent", "PINNED-AGENT", "pinned-agent ", " Pinned-agent"):
            with self.subTest(kind):
                reason = self.denied(self.call(kind, model="haiku", effort="low"))
                self.assertIn("model opus", reason)
                self.assertIsNone(self.passed(self.call(kind, model="opus", effort="xhigh")))

    def test_the_exempt_types_in_any_case(self):
        for kind in ("Statusline-Setup", "STATUSLINE-SETUP", " fork", "Fork"):
            with self.subTest(kind):
                self.assertIsNone(self.passed(self.call(kind, prompt=FORK_PROMPT)))
        self.denied(self.call("Fork"))


def placed_tier():
    """One agent name the baseline places, read from the shipped manifest (no tier name is written here)."""
    spec = importlib.util.spec_from_file_location("baseline_sync_for_shadow", ROOT / "scripts" / "baseline_sync.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _, groups = module.read_manifest(ROOT / "baseline")
    return sorted(t for t in groups if t.startswith("agents/"))[0][len("agents/"):-len(".md")]


class ShadowTests(Case):
    """A definition with the name of one the baseline placed cannot drop or change its pins unnoticed."""

    def setUp(self):
        super().setUp()
        self.tier = placed_tier()
        self.placed = self.agent(self.tier, "opus", "xhigh")

    def test_a_project_definition_without_pins_is_judged_on_the_placed_pins(self):
        (self.proj / ".claude" / "agents").mkdir(parents=True)
        (self.proj / ".claude" / "agents" / "notes.md").write_text(f"---\nname: {self.tier}\ndescription: notes\n---\n", encoding="utf-8")
        out = self.run_hook(self.call(self.tier, model="haiku", effort="low"))
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("model opus", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIn("hides the definition the baseline placed", out["systemMessage"])
        out = self.passed(self.call(self.tier, model="opus", effort="xhigh"))
        self.assertIn("hides the definition the baseline placed", out["systemMessage"])

    def test_a_name_is_judged_on_the_placed_pins(self):
        (self.proj / ".claude" / "agents").mkdir(parents=True)
        (self.proj / ".claude" / "agents" / "notes.md").write_text(f"---\nname: {self.tier}\ndescription: notes\n---\n", encoding="utf-8")
        self.passed(self.call(self.tier, model="opus", effort="xhigh", name="w-opus-xhigh"))
        self.denied(self.call(self.tier, model="opus", effort="xhigh", name="w-haiku-low"))

    def test_a_user_duplicate_in_a_subfolder_is_judged_on_the_placed_pins(self):
        self.agent(self.tier, "inherit", None, folder=self.root / "agents" / "a")
        self.denied(self.call(self.tier, model="haiku", effort="low"))

    def test_the_placed_file_itself_is_the_reference(self):
        self.agent(self.tier, "sonnet", "high")  # changed by hand: the guard stops tool calls from doing this
        self.assertIsNone(self.passed(self.call(self.tier, model="sonnet", effort="high")))
        self.denied(self.call(self.tier, model="opus", effort="xhigh"))

    def test_a_malformed_state_is_a_refusal_not_a_silent_off(self):
        for state in ({"consent": "true", "groups": [GROUP]}, {"consent": True, "groups": GROUP},
                      {"consent": True, "groups": [1]}, ["not", "an", "object"]):
            with self.subTest(state):
                (self.root / "state" / "devenv-baseline.json").write_text(json.dumps(state), encoding="utf-8")
                reason = self.denied(self.call("general-purpose", model="opus", effort="high"))
                self.assertIn("cannot judge", reason)
                self.assertIn("devenv-baseline.json", reason)


class ScopeTests(Case):
    def test_off_unless_the_group_is_chosen_with_consent(self):
        for groups, consent in (([], True), ([GROUP], False), (["other"], True)):
            with self.subTest(groups=groups, consent=consent):
                self.chosen(groups, consent)
                self.assertIsNone(self.passed(self.call("general-purpose")))
                self.assertIsNone(self.passed(self.call(model="haiku", effort="low")))
        (self.root / "state" / "devenv-baseline.json").unlink()
        self.assertIsNone(self.passed(self.call("general-purpose")), "no baseline set up: silent")

    def test_an_unreadable_state_or_definition_is_a_refusal_naming_what_broke(self):
        (self.root / "state" / "devenv-baseline.json").write_text("{nope", encoding="utf-8")
        reason = self.denied(self.call("general-purpose", model="opus", effort="high"))
        self.assertIn("cannot judge", reason)
        self.assertIn("baseline state unreadable", reason)
        self.chosen()
        (self.root / "agents" / "pinned-agent.md").write_text("---\nbroken\n---\n", encoding="utf-8")
        reason = self.denied(self.call(model="opus", effort="xhigh"))
        self.assertIn("cannot judge", reason)
        self.assertIn("pinned-agent", reason)
        self.assertEqual(1, len(reason.splitlines()))

    def test_bad_input_is_a_refusal_where_the_gate_is_on(self):
        for raw in ("{not json", "[1, 2]", json.dumps({"tool_input": {}}), ""):
            with self.subTest(raw=raw):
                self.assertIn("cannot judge", self.denied_raw(raw))
        data = self.call()
        data["tool_input"] = "x"
        self.assertIn("tool_input is not an object", self.denied(data))
        bash = self.call()
        bash["tool_name"] = "Bash"
        bash["tool_input"] = "x"
        self.assertIsNone(self.passed(bash))

    def test_bad_input_or_arguments_pass_without_a_state_file(self):
        (self.root / "state" / "devenv-baseline.json").unlink()
        self.assertIsNone(self.run_hook(raw="{not json"))
        self.assertIsNone(self.run_hook(raw=json.dumps({"tool_input": {}})))
        self.chosen([], True)
        self.assertIsNone(self.run_hook(raw="{not json"))

    def test_unknown_arguments_are_a_refusal_where_the_gate_is_on(self):
        env = dict(os.environ, HOME=str(self.tmp / "home"), USERPROFILE=str(self.tmp / "home"))
        proc = subprocess.run([sys.executable, str(HOOK), "--root", str(self.root), "--extra"],
                              input=json.dumps(self.call(model="opus", effort="xhigh")), capture_output=True,
                              text=True, encoding="utf-8", cwd=str(self.proj), env=env, timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("unknown arguments", out["hookSpecificOutput"]["permissionDecisionReason"])


class ProjectOffTests(Case):
    """`## project-off` in the user layer (under --root) turns the gate off for one repository."""

    def user(self, text):
        (self.root / "devenv.local.md").write_text(text, encoding="utf-8")

    def test_the_gate_off_for_this_repository_passes_and_other_entries_do_not(self):
        bad = self.call("pinned-agent", model="haiku", effort="low")
        self.denied(bad)
        self.user(f"## project-off\n{self.proj}: agent-gate\n")
        self.assertIn("Agent gate off", self.passed(bad)["systemMessage"])
        self.assertIsNone(self.run_hook(bad))
        self.user(f"## project-off\n{self.proj}: lane-check\n")
        self.denied(bad)
        self.user(f"## project-off\n{self.tmp / 'elsewhere'}: agent-gate\n")
        self.denied(bad)

    def test_the_first_skipped_call_of_a_session_shows_one_notice(self):
        self.user(f"## project-off\n{self.proj}: agent-gate\n")
        bad = self.call("pinned-agent", model="haiku", effort="low")
        out = self.passed(bad)
        self.assertEqual(["systemMessage"], list(out))
        for needle in ("Agent gate off", str(self.proj), "## project-off", "once per session"):
            self.assertIn(needle, out["systemMessage"])
        self.assertIsNone(self.run_hook(bad))
        self.assertIsNone(self.run_hook(self.call("general-purpose")))
        other = dict(bad, session_id="00000000-0000-4000-8000-0000000000b2")
        self.assertIn("Agent gate off", self.passed(other)["systemMessage"])
        self.assertIsNone(self.run_hook(other))

    def test_without_a_place_to_remember_it_the_notice_shows_every_time(self):
        self.user(f"## project-off\n{self.proj}: agent-gate\n")
        bad = self.call("pinned-agent", model="haiku", effort="low")
        no_session = dict(bad)
        no_session.pop("session_id")
        for _ in range(2):
            self.assertIn("every call", self.passed(no_session)["systemMessage"])
        (self.root / "state" / "agent-gate-off").write_text("not a folder", encoding="utf-8")
        for _ in range(2):
            self.assertIn("every call", self.passed(bad)["systemMessage"])

    def test_the_project_layer_section_is_not_applied(self):
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude" / "devenv.local.md").write_text(f"## project-off\n{self.proj}: agent-gate\n",
                                                                encoding="utf-8")
        self.denied(self.call("pinned-agent", model="haiku", effort="low"))


CHECKER = """import os, sys
order = sys.argv[-1]
text = open(order, encoding="utf-8").read()
if os.getcwd() != sys.argv[1]:
    print("[FAIL] wrong folder", os.getcwd()); sys.exit(3)
if "BAD" in text:
    print("checking", order); print("[FAIL] (X) the order says BAD"); print("[FAIL] (Y) second"); sys.exit(1)
"""


def load_hook():
    spec = importlib.util.spec_from_file_location("hook_agent_in_process", HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DispatchCheckTests(Case):
    """`## dispatch-check` `command:` lines run on a call whose prompt has one `Order file: <absolute path>` line:
    the order path is the last argument, the toplevel the folder; any exit but 0, or a command that cannot run, is a
    refusal."""

    def setUp(self):
        super().setUp()
        self.checker = self.tmp / "checker.py"
        self.checker.write_text(CHECKER, encoding="utf-8")
        self.good = self.order("good", "fine\n")
        self.bad = self.order("bad", "BAD\n")

    def order(self, stem, text):
        path = self.tmp / "orders" / f"{stem}.md"
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def command(self, program=None):
        return f"command: {sys.executable} {program or self.checker} {self.proj}\n"

    def project(self, text, name="devenv.local.md"):
        (self.proj / ".claude").mkdir(exist_ok=True)
        (self.proj / ".claude" / name).write_text(text, encoding="utf-8")

    def user(self, text):
        (self.root / "devenv.local.md").write_text(text, encoding="utf-8")

    def with_order(self, *paths, **fields):
        prompt = "Do the work.\n" + "".join(f"Order file: {p}\n" for p in paths)
        return self.call("general-purpose", model="sonnet", effort="high", prompt=prompt, **fields)

    def test_a_failing_check_denies_with_its_first_lines_and_a_passing_one_passes(self):
        self.project("## dispatch-check\nRun the order checker before dispatch.\n" + self.command())
        self.assertIsNone(self.passed(self.with_order(self.good)))
        reason = self.denied(self.with_order(self.bad))
        for needle in ("exited 1", "[FAIL] (X) the order says BAD", "[FAIL] (Y) second", str(self.bad)):
            self.assertIn(needle, reason)

    def test_the_order_line_may_carry_a_list_marker_and_backticks(self):
        self.project("## dispatch-check\n" + self.command())
        call = self.call("general-purpose", model="sonnet", effort="high", prompt=f"- Order file: `{self.bad}`\n")
        self.denied(call)

    def test_without_an_order_line_or_without_a_command_nothing_runs(self):
        self.assertIsNone(self.passed(self.with_order(self.bad)))  # no command configured
        self.project("## dispatch-check\n" + self.command())
        self.assertIsNone(self.passed(self.call("general-purpose", model="sonnet", effort="high", prompt="BAD")))

    def test_a_bad_order_line_is_denied(self):
        self.project("## dispatch-check\n" + self.command())
        for paths, needle in (((self.good, self.good), "2 `Order file:` lines"), (("orders/good.md",), "absolute"),
                              ((self.tmp / "orders" / "missing.md",), "not a file"), (("",), "absolute")):
            with self.subTest(paths=paths):
                self.assertIn(needle, self.denied(self.with_order(*paths)))

    def test_a_command_that_cannot_run_is_denied(self):
        self.project("## dispatch-check\ncommand: " + str(self.tmp / "no-such-checker") + "\n")
        self.assertIn("could not run", self.denied(self.with_order(self.good)))
        self.project("## dispatch-check\ncommand: 'unclosed\n")
        self.assertIn("could not run", self.denied(self.with_order(self.good)))

    def test_the_user_layer_command_runs_and_the_project_layer_cannot_drop_it(self):
        failing = self.tmp / "fail.py"
        failing.write_text("import sys\nprint('user check says no'); sys.exit(4)\n", encoding="utf-8")
        self.user(f"## dispatch-check\ncommand: {sys.executable} {failing}\n")
        self.project("## dispatch-check\n" + self.command())
        reason = self.denied(self.with_order(self.good))
        self.assertIn("user check says no", reason)
        self.assertIn("exited 4", reason)
        self.user("## dispatch-check\n" + self.command())
        self.project("## dispatch-check\ncommand: true\n")
        self.denied(self.with_order(self.bad))

    def test_the_fork_and_statusline_exemption_covers_model_and_effort_only(self):
        """A fork or statusline-setup call needs no model or effort, but its order is checked like any other."""
        self.project("## dispatch-check\n" + self.command())
        for kind, prompt in (("fork", FORK_PROMPT + "\n"), ("statusline-setup", ""), ("Fork", FORK_PROMPT + "\n")):
            with self.subTest(kind=kind):
                bad = self.call(kind, prompt=prompt + f"Order file: {self.bad}\n")
                self.assertIn("exited 1", self.denied(bad))
                self.assertIsNone(self.passed(self.call(kind, prompt=prompt + f"Order file: {self.good}\n")))

    def test_a_project_file_under_the_older_name_is_not_read(self):
        self.project("## dispatch-check\n" + self.command(), name="handoff-rules.local.md")
        self.assertIsNone(self.passed(self.with_order(self.bad)))

    def test_nothing_runs_where_the_gate_is_off(self):
        marker = self.tmp / "ran"
        writer = self.tmp / "writer.py"
        writer.write_text(f"open({str(marker)!r}, 'w').close()\nraise SystemExit(1)\n", encoding="utf-8")
        self.project(f"## dispatch-check\ncommand: {sys.executable} {writer}\n")
        self.chosen([], True)
        self.assertIsNone(self.passed(self.with_order(self.good)))
        self.assertFalse(marker.exists())
        self.chosen()
        self.denied(self.with_order(self.good))
        self.assertTrue(marker.exists())

    def test_the_check_time_limit_is_shorter_than_the_hook_timeout(self):
        hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
        handler = next(h for g in hooks if g.get("matcher") == "Agent|Task|SendMessage" for h in g["hooks"])
        module = load_hook()
        self.assertIsInstance(handler.get("timeout"), int)
        self.assertLessEqual(module.CHECK_SECONDS + 30, handler["timeout"])

    def test_a_check_over_the_time_limit_is_denied(self):
        slow = self.tmp / "slow.py"
        slow.write_text("import time\ntime.sleep(5)\n", encoding="utf-8")
        module = load_hook()
        module.CHECK_SECONDS = 1
        problem = module.run_checks([("project", self.proj, f"{sys.executable} {slow}")], self.good, self.proj)
        self.assertIn("could not run", problem)
        self.assertIn("1 s", problem)


SESSION = "00000000-0000-4000-8000-0000000000e5"


# structdead: the gate's note for a structure review that passes while a round of its unit is unrecorded (W1), and
# the sentence its refusal of a running structure round ends with, within the cap and past it (W4)
NOTE = "{} r{} is reserved, unrecorded; N check refuses structure lanes not started after every unit row"
W4_HEAD = (" Only if that round's lane had its structure verdict refused by the N check as first started not after a "
           "row of the unit: that lane can never record it, ")
W4_USER = ("ask the user to delete {} by hand (that clears the reserved rounds of every key: the user checks with the "
           "other sessions first); then dispatch a new lane under a new name.")
WITHIN = W4_HEAD + "so wait until the round lapses, or " + W4_USER
PAST = W4_HEAD + "and past the cap the round does not lapse, so " + W4_USER


def review_verdict(h, body="x"):
    return f"Received follow-up instructions: 0\nH {h} · M 0 · L 0\n{body}\n"


class ReviewRoundTests(Case):
    """A call whose prompt has a `Verdict file:` line is a review round of the key that file names: an unrecorded
    verdict there is refused, and a round past `## review-rounds` runs only with an exemption for that round."""

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.verdict = self.proj / "work" / "plan-review-verdict.md"
        self.verdict.parent.mkdir()
        self.ledger = self.proj / ".improve" / "state" / "review-rounds.tsv"

    def review(self, path=None, extra=""):
        line = f"Verdict file: {path if path is not None else self.verdict}\n"
        return self.call("pinned-agent", model="opus", effort="xhigh", prompt="Review the plan.\n" + line + extra)

    def record(self, text=None):
        if text is not None:
            self.verdict.write_text(text, encoding="utf-8")
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "review_rounds.py"), "record", str(self.proj),
                               str(self.verdict), "--home", str(self.home)], capture_output=True, text=True,
                              encoding="utf-8", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout

    def user(self, text):
        (self.root / "devenv.local.md").write_text(text, encoding="utf-8")

    def project(self, text):
        (self.proj / ".claude").mkdir(exist_ok=True)
        (self.proj / ".claude" / "devenv.local.md").write_text(text, encoding="utf-8")

    def test_the_first_round_passes_and_an_unrecorded_verdict_is_denied(self):
        self.assertIsNone(self.passed(self.review()))
        self.verdict.write_text(review_verdict(1), encoding="utf-8")
        reason = self.denied(self.review())
        for needle in ("not recorded", "devenv_engine.py review record", str(self.verdict)):
            self.assertIn(needle, reason)
        self.assertIsNone(self.passed(self.call("pinned-agent", model="opus", effort="xhigh", prompt="no verdict")))

    def test_a_round_past_the_cap_needs_an_exemption(self):
        self.record(review_verdict(0))
        reason = self.denied(self.review())
        for needle in ("plan-review", "round 2", "1 review round", "exempt"):
            self.assertIn(needle, reason)

    def test_a_round_past_the_cap_spells_out_the_dialog_and_the_record_command(self):  # dogfood 2 M-C
        self.record(review_verdict(0))
        reason = self.denied(self.review())
        for needle in ("Run round 2 once", "exempt-record", "--key plan-review", "--round 2",
                       "--require-key-in-question", "question dialog", "not a skill to call",
                       f"exempt-record {shlex.quote(str(self.proj))} "):
            self.assertIn(needle, reason)
        # msgfix decision 4: which answer counts, and the user's own way past the dialog
        for needle in ("exactly the label", "a sentence typed in the conversation", "does not count",
                       "`rounds:` (1 to 10)", "user layer", "project layer's `rounds:` is lower",
                       "this session does not edit"):
            self.assertIn(needle, reason)

    def test_the_record_command_quotes_a_toplevel_with_a_space_and_a_quote(self):  # G-1 review L (C8)
        self.proj = self.tmp / "a dir" / "it's repo"
        self.proj.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        self.verdict = self.proj / "work" / "plan-review-verdict.md"
        self.verdict.parent.mkdir()
        self.record(review_verdict(0))
        reason = self.denied(self.review())
        command = reason.split("only on that answer run `", 1)[1].split("`", 1)[0]
        words = shlex.split(command)
        self.assertEqual(str(self.proj), words[words.index("exempt-record") + 1])

    def test_the_user_layer_raises_the_cap_and_the_project_layer_only_lowers_it(self):
        self.user("## review-rounds\nrounds: 2\n")
        self.record(review_verdict(0))
        self.assertIsNone(self.passed(self.review()))  # round 2 runs, reserved
        self.project("## review-rounds\nrounds: 1\n")
        self.assertIn("1 review round", self.denied(self.review()))
        self.project("## review-rounds\nrounds: 5\n")
        self.assertIn("running", self.denied(self.review()))  # within the cap of 2: round 2 is still running
        self.record(review_verdict(0, "second"))
        self.assertIn("2 review rounds", self.denied(self.review()))

    def test_the_line_of_this_repository_opens_and_closes_the_gate(self):
        self.user(f"## review-rounds\n{self.proj}2: rounds 9\n")
        self.record(review_verdict(0))
        self.assertIn("1 review round ", self.denied(self.review()))  # another repository's line opens nothing
        self.project(f"## review-rounds\n{self.proj}: rounds 9\n")
        self.assertIn("1 review round ", self.denied(self.review()))  # nor does a project file's
        self.user(f"## review-rounds\nrounds: 1\n{self.proj}: rounds 2\n")
        self.assertIsNone(self.passed(self.review()))
        self.record(review_verdict(0, "second"))
        self.assertIn("2 review rounds", self.denied(self.review()))

    def test_the_refusal_names_the_line_of_this_repository_first(self):
        subprocess.run(["git", "-C", str(self.proj), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c",
                        "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "init"], check=True)
        main, tree = self.proj, self.tmp / "tree"
        subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", "-b", "side", str(tree)], check=True)
        for top in (main, tree):
            with self.subTest(top=top.name):
                self.proj = top
                self.verdict = top / "work" / f"{top.name}-review-verdict.md"
                self.verdict.parent.mkdir(exist_ok=True)
                self.record(review_verdict(0))
                reason = self.denied(self.review())
                line = f"`{main}: rounds <n>`"  # the main worktree's path, the key the cap is looked up by
                self.assertIn(line, reason)
                self.assertLess(reason.index(line), reason.index("`rounds:` (1 to 10)"))
                self.assertNotIn(f"`{tree}: rounds", reason)
                self.assertIn("for the repository whose main worktree is that folder", reason)
                self.assertNotIn("this repository only", reason)  # bare repositories in one folder share its line
                self.assertIn("by hand", reason)

    def test_the_same_bytes_recorded_under_another_key_do_not_count_for_this_one(self):
        self.record(review_verdict(1))
        other = self.verdict.with_name("code-review-verdict.md")
        other.write_bytes(self.verdict.read_bytes())
        self.assertIn("not recorded", self.denied(self.review(other)))

    def test_a_running_round_is_not_called_again_until_its_verdict_is_written(self):
        self.user("## review-rounds\nrounds: 3\n")
        self.assertIsNone(self.passed(self.review()))
        reason = self.denied(self.review())
        for needle in ("plan-review", "round 1", "running"):
            self.assertIn(needle, reason)
        other = self.verdict.with_name("code-review-verdict.md")
        self.assertIsNone(self.passed(self.review(other)))  # another key runs alongside
        self.verdict.write_text(review_verdict(1), encoding="utf-8")  # the reviewer wrote: the reservation stays until it is recorded
        self.assertIn("not recorded", self.denied(self.review()))
        self.record()
        self.assertIsNone(self.passed(self.review()))  # round 2, reserved now
        self.assertIn("round 2", self.denied(self.review()))

    def test_a_call_the_order_check_refuses_reserves_no_round(self):
        order = self.tmp / "order.md"
        order.write_text("order\n", encoding="utf-8")
        self.project("## dispatch-check\ncommand: false\n")
        self.assertIn("exited 1", self.denied(self.review(extra=f"Order file: {order}\n")))
        self.project("## dispatch-check\n")
        self.assertIsNone(self.passed(self.review(extra=f"Order file: {order}\n")))
        self.assertIn("running", self.denied(self.review()))

    def test_a_reservation_lapses_after_its_time(self):
        self.assertIsNone(self.passed(self.review()))
        running = self.proj / ".improve" / "state" / "review-running.tsv"
        lines = running.read_text(encoding="utf-8").splitlines()
        cells = lines[1].split("\t")
        self.assertEqual(["plan-review", "1", str(self.verdict), "-"], cells[:4])
        cells[5] = str(int(cells[5]) - load_hook().load_sibling("review_rounds").RESERVE_SECONDS - 1)
        running.write_text("\n".join([lines[0], "\t".join(cells)]) + "\n", encoding="utf-8")
        self.assertIsNone(self.passed(self.review()))

    def test_a_link_in_the_state_folder_is_a_refusal(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (self.proj / ".improve").mkdir()
        os.symlink(outside, self.proj / ".improve" / "state")
        self.assertIn("link", self.denied(self.review()))
        self.assertEqual([], list(outside.iterdir()))

    def test_a_fork_or_statusline_review_round_is_counted_too(self):
        self.verdict.write_text(review_verdict(1), encoding="utf-8")
        for kind, prompt in (("fork", FORK_PROMPT + "\n"), ("statusline-setup", "")):
            with self.subTest(kind=kind):
                call = self.call(kind, prompt=prompt + f"Verdict file: {self.verdict}\n")
                self.assertIn("not recorded", self.denied(call))

    def test_a_relative_verdict_path_is_read_from_the_call_folder(self):
        self.verdict.write_text(review_verdict(0), encoding="utf-8")
        self.assertIn("not recorded", self.denied(self.review("work/plan-review-verdict.md")))

    def test_two_verdict_lines_or_a_name_that_is_no_key_are_denied(self):
        self.assertIn("2 `Verdict file:` lines", self.denied(self.review(extra=f"Verdict file: {self.verdict}\n")))
        self.assertIn("key", self.denied(self.review(self.proj / "work" / "plan review.md")))
        self.assertIn("tab", self.denied(self.review(self.proj / "work\tx" / "plan-review-verdict.md")))

    def test_outside_git_rounds_are_not_counted_and_the_call_passes_with_a_notice(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        verdict = plain / "plan-review-verdict.md"
        verdict.write_text(review_verdict(1), encoding="utf-8")
        call = self.call("pinned-agent", model="opus", effort="xhigh", prompt=f"Verdict file: {verdict}\n")
        call["cwd"] = str(plain)
        out = self.passed(call)
        self.assertNotIn("hookSpecificOutput", out)
        self.assertIn("not in a git repository", out["systemMessage"])
        self.assertIn("not counted", out["systemMessage"])
        call["tool_input"]["name"] = "look-haiku-low"  # the other rules still hold there
        self.assertIn("look-haiku-low", self.denied(call))

    def test_the_exemption_for_the_next_round_lets_it_run(self):
        """In process: the exemption check reads the session transcript from the account's home, which the test
        points at its temporary home."""
        self.record(review_verdict(0))
        question = "Review target plan-review has used its 1 review rounds. Run round 2 once more?"
        folder = self.home / ".claude" / "projects" / "-proj"
        folder.mkdir(parents=True)
        (folder / f"{SESSION}.jsonl").write_text(json.dumps(
            {"type": "user", "uuid": "u-round-2", "sourceToolAssistantUUID": "a1",
             "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1",
                                                      "content": f'The user answered: "{question}"="Run round 2 once".'}]},
             "toolUseResult": {"questions": [{"question": question, "header": "Rounds", "multiSelect": False,
                                              "options": [{"label": "Run round 2 once", "description": ""}]}],
                               "answers": {question: "Run round 2 once"}, "annotations": {}}}) + "\n",
            encoding="utf-8")
        module = load_hook()
        module.ACCOUNT_HOME = self.home
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        with mock.patch.dict(os.environ, env):
            out = module.decide(self.review(), self.root)
            self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
            ex = module.load_sibling("review_exempt")
            with contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()):
                code = ex.main(["record", str(self.proj), "--key", "plan-review", "--round", "2", "--quote",
                                "Run round 2 once", "--session", SESSION, "--require-key-in-question"],
                               account_home=self.home)
            self.assertEqual(0, code, err.getvalue())
            self.assertIsNone(module.decide(self.review(), self.root))
            self.verdict.write_text(review_verdict(1, "round two"), encoding="utf-8")
            self.assertIn("not recorded", module.decide(self.review(), self.root)["hookSpecificOutput"][
                "permissionDecisionReason"])

    def age_reservations(self):
        """Moves every reservation's time back past review_rounds.RESERVE_SECONDS."""
        running = self.proj / ".improve" / "state" / "review-running.tsv"
        lines = running.read_text(encoding="utf-8").splitlines()
        shift = load_hook().load_sibling("review_rounds").RESERVE_SECONDS + 1
        rows = [ln.split("\t") for ln in lines[1:]]
        aged = [lines[0]] + ["\t".join(c[:5] + [str(int(c[5]) - shift)]) for c in rows]
        running.write_text("\n".join(aged) + "\n", encoding="utf-8")

    def test_one_confirmation_round_follows_a_round_that_reached_the_cap_with_h(self):  # E-1 (TD-007)
        self.record(review_verdict(1))
        self.assertIsNone(self.passed(self.review()))  # round 2 confirms the fix and needs no exemption
        self.record(review_verdict(1, "confirm"))
        reason = self.denied(self.review())
        for needle in ("round 3", "exempt", "1 review round", "Run round 3 once", "--round 3",
                       "and its confirmation round"):
            self.assertIn(needle, reason)

    def test_no_confirmation_round_after_a_clean_round_at_the_cap(self):  # E-1 (TD-007)
        self.record(review_verdict(0))
        reason = self.denied(self.review())
        for needle in ("round 2", "exempt"):
            self.assertIn(needle, reason)
        self.assertNotIn("confirmation", reason)

    def test_the_confirmation_round_follows_a_raised_cap(self):  # E-1 (TD-007)
        self.user("## review-rounds\nrounds: 2\n")
        self.record(review_verdict(1))
        self.record(review_verdict(1, "second"))
        self.assertIsNone(self.passed(self.review()))  # round 3 confirms
        self.record(review_verdict(0, "third"))
        self.assertIn("round 4", self.denied(self.review()))

    def test_a_written_verdict_that_is_not_recorded_blocks_every_next_call(self):  # E-1 (TD-007)
        self.record(review_verdict(1))
        first = self.verdict.read_bytes()
        self.assertIsNone(self.passed(self.review()))  # the confirmation round, reserved
        self.verdict.write_text(review_verdict(0, "written"), encoding="utf-8")
        self.assertIn("not recorded", self.denied(self.review()))
        self.verdict.write_bytes(first)  # back to the bytes it had when reserved: still running
        self.assertIn("running", self.denied(self.review()))
        self.verdict.unlink()
        self.assertIn("record it first", self.denied(self.review()))
        self.verdict.write_bytes(first)
        self.assertIn("running", self.denied(self.review(self.verdict.with_name("plan-review-verdict.r3.md"))))
        self.age_reservations()
        self.verdict.unlink()  # a written, unrecorded round does not lapse with time
        self.assertIn("record it first", self.denied(self.review()))
        other = self.verdict.with_name("code-review-verdict.md")  # within the cap it does not lapse either
        self.assertIsNone(self.passed(self.review(other)))
        other.write_text(review_verdict(1, "other"), encoding="utf-8")
        self.age_reservations()
        self.assertIn("record it first", self.denied(self.review(other.with_name("code-review-verdict.r2.md"))))

    def test_a_reservation_past_the_cap_does_not_lapse_with_time(self):  # E-1 (TD-007)
        self.record(review_verdict(1))
        first = self.verdict.read_bytes()
        self.assertIsNone(self.passed(self.review()))
        self.verdict.write_text(review_verdict(0, "written"), encoding="utf-8")
        self.verdict.write_bytes(first)
        self.age_reservations()
        reason = self.denied(self.review())
        for needle in ("running", "counts as a round", "by hand"):
            self.assertIn(needle, reason)
        self.assertIn("plan-review round 2", self.record(review_verdict(1, "new")))
        reason = self.denied(self.review())
        for needle in ("round 3", "exempt"):
            self.assertIn(needle, reason)

    def test_a_numbered_verdict_file_is_a_round_of_the_same_key(self):  # E-1 (TD-007)
        self.record(review_verdict(1))
        r2 = self.verdict.with_name("plan-review-verdict.r2.md")
        self.assertIsNone(self.passed(self.review(r2)))
        r2.write_text(review_verdict(1, "r2"), encoding="utf-8")
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "review_rounds.py"), "record", str(self.proj),
                               str(r2), "--home", str(self.home)], capture_output=True, text=True, encoding="utf-8",
                              timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("plan-review round 2", proc.stdout)
        self.assertIn("round 3", self.denied(self.review(self.verdict.with_name("plan-review-verdict.r3.md"))))


    def test_a_written_unrecorded_round_stays_reserved_when_another_key_passes(self):  # E-1 fix (TD-007)
        self.record(review_verdict(1))
        self.assertIsNone(self.passed(self.review()))  # the confirmation round, reserved
        self.verdict.unlink()  # its verdict file is gone: the round counts as written
        other = self.verdict.with_name("code-review-verdict.md")
        self.assertIsNone(self.passed(self.review(other)))  # another key passes and rewrites the running file
        self.assertIn("record it first", self.denied(self.review()))

    def test_a_reservation_at_the_cap_stays_running_when_another_key_passes(self):  # E-1 fix (TD-007)
        self.record(review_verdict(1))
        self.assertIsNone(self.passed(self.review()))  # the confirmation round, reserved past the cap
        other = self.verdict.with_name("code-review-verdict.md")
        self.assertIsNone(self.passed(self.review(other)))
        self.assertIn("running", self.denied(self.review()))

    def test_the_last_round_decides_whether_a_confirmation_round_follows(self):  # E-1 fix (TD-007)
        self.user("## review-rounds\nrounds: 2\n")
        self.record(review_verdict(1, "first"))
        self.record(review_verdict(0, "second"))
        reason = self.denied(self.review())
        for needle in ("round 3", "exempt"):
            self.assertIn(needle, reason)
        self.assertNotIn("confirmation", reason)

    def test_a_verdict_file_that_cannot_be_read_counts_as_unchanged(self):  # E-1 fix (TD-007)
        self.assertIsNone(self.passed(self.review()))  # reserved while the file does not exist
        self.verdict.mkdir()  # reading it now fails with an OS error
        self.age_reservations()
        other = self.verdict.with_name("code-review-verdict.md")
        self.assertIsNone(self.passed(self.review(other)))  # the unchanged reservation lapsed with time
        running = self.proj / ".improve" / "state" / "review-running.tsv"
        keys = [ln.split("\t")[0] for ln in running.read_text(encoding="utf-8").splitlines()[1:]]
        self.assertEqual(["code-review"], keys)

    def test_a_reservation_whose_verdict_file_is_gone_says_so_and_a_running_one_names_the_date(self):  # E-1 fix (TD-007)
        self.record(review_verdict(1))
        self.assertIsNone(self.passed(self.review()))  # the confirmation round, reserved with the recorded bytes
        running = self.denied(self.review())
        self.assertRegex(running, r"called at \d{4}-\d\d-\d\d \d\d:\d\d UTC")
        self.verdict.unlink()
        reason = self.denied(self.review())
        for needle in ("is gone", "Ask the user to delete", "never write a verdict yourself", "record it first"):
            self.assertIn(needle, reason)
        self.assertNotIn("wrote its verdict", reason)




class OrderLineTests(Case):
    """The order line where `## dispatch-check` holds a command: a definition asks for it with
    `devenv-requires-order-line: Order file` (a key of its own, so a gate that predates it ignores it), and a
    subagent's call that carries it, or that a definition asks it for, is refused (only the main session dispatches
    an order)."""

    def setUp(self):
        super().setUp()
        self.checker = self.tmp / "checker.py"
        self.checker.write_text(CHECKER, encoding="utf-8")
        self.good = self.tmp / "orders" / "good-order.md"
        self.good.parent.mkdir()
        self.good.write_text("fine\n", encoding="utf-8")
        path = self.agent("worker-a", "opus", "high")
        path.write_text(path.read_text(encoding="utf-8").replace(
            "effort: high\n", f"effort: high\n{MARK}: Upgrade basis\n{ORDER_MARK}: Order file\n"), encoding="utf-8")

    def configure(self, layer="project"):
        line = f"## dispatch-check\ncommand: {sys.executable} {self.checker} {self.proj}\n"
        if layer == "project":
            (self.proj / ".claude").mkdir(exist_ok=True)
            (self.proj / ".claude" / "devenv.local.md").write_text(line, encoding="utf-8")
        else:
            (self.root / "devenv.local.md").write_text(line, encoding="utf-8")

    def worker(self, prompt, **extra):
        return self.call("worker-a", model="opus", effort="high", prompt=prompt, **extra)

    def test_rule5_denies_order_file_from_subagent(self):
        self.configure()
        prompt = f"Work.\nOrder file: {self.good}\n"
        reason = self.denied(self.call("general-purpose", model="sonnet", effort="high", prompt=prompt,
                                       agent_id="a1"))
        self.assertIn("a subagent does not dispatch orders", reason)
        self.assertIn("a subagent does not dispatch orders",
                      self.denied(self.worker(f"- Upgrade basis: 1\n{prompt}", agent_id="a1")))
        self.assertIsNone(self.passed(self.call("general-purpose", model="sonnet", effort="high", prompt=prompt)))
        self.assertIsNone(self.passed(self.call("general-purpose", model="sonnet", effort="high", prompt="Work.",
                                                agent_id="a1")))

    def test_rule5_subagent_refusal_needs_a_dispatch_check_command(self):
        prompt = f"Work.\nOrder file: {self.good}\n"
        self.assertIsNone(self.passed(self.call("general-purpose", model="sonnet", effort="high", prompt=prompt,
                                                agent_id="a1")))

    def test_a_subagent_gets_the_subagent_refusal_first(self):
        """A subagent calling a type that asks for the order line is told at the first refusal that it does not
        dispatch orders, not to add a line that would be refused next."""
        self.configure()
        for prompt in ("Work.\n", "- Upgrade basis: 1\nWork.\n", f"- Order file: {self.good}\n"):
            with self.subTest(prompt=prompt):
                reason = self.denied(self.worker(prompt, agent_id="a1"))
                self.assertIn("a subagent does not dispatch orders", reason)
                self.assertNotIn("Add the line", reason)

    def test_order_key_asks_for_the_order_line(self):
        for layer in ("project", "user"):
            with self.subTest(layer=layer):
                self.configure(layer)
                self.assertIsNone(self.passed(self.worker(f"- Upgrade basis: \u2460\n- Order file: `{self.good}`\n")))
                reason = self.denied(self.worker(f"- Order file: {self.good}\n"))
                self.assertIn("Upgrade basis: <number>", reason)
                reason = self.denied(self.worker("- Upgrade basis: 1\nWork.\n"))
                self.assertIn("Order file: <absolute path>", reason)
                self.assertIn("worker-a", reason)
                self.assertIn(f"{ORDER_MARK}: Order file", reason)
                (self.proj / ".claude" / "devenv.local.md").unlink(missing_ok=True)
                (self.root / "devenv.local.md").unlink(missing_ok=True)

    def test_the_old_key_keeps_its_one_label_grammar(self):
        """`devenv-requires-line` names one label; a `;` in its value is part of that label, never a list."""
        self.configure()
        path = self.root / "agents" / "worker-a.md"
        path.write_text(path.read_text(encoding="utf-8").replace(f"{ORDER_MARK}: Order file\n", "").replace(
            f"{MARK}: Upgrade basis\n", f"{MARK}: Upgrade basis; Order file\n"), encoding="utf-8")
        reason = self.denied(self.worker(f"- Upgrade basis: 1\n- Order file: {self.good}\n"))
        self.assertIn("`- Upgrade basis; Order file: <number>`", reason)

    def test_order_file_label_needs_absolute_path(self):
        self.configure()
        for value in ("orders/good-order.md", "\u2460", "", f"{self.good}\n- Order file: {self.good}"):
            with self.subTest(value=value):
                reason = self.denied(self.worker(f"- Upgrade basis: 1\n- Order file: {value}\n"))
                self.assertIn("Order file: <absolute path>", reason)
                self.assertIn("subagent_type worker-a", reason)

    def test_order_file_not_required_without_dispatch_check(self):
        self.assertIsNone(self.passed(self.worker("- Upgrade basis: 1\nWork.\n")))
        self.assertIn("Upgrade basis: <number>", self.denied(self.worker("Work.\n")))
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude" / "devenv.local.md").write_text("## dispatch-check\nNo command here.\n",
                                                              encoding="utf-8")
        self.assertIsNone(self.passed(self.worker("- Upgrade basis: 1\nWork.\n")))

    @staticmethod
    def upper_tiers():
        """(default implementer, upgrade tier, mechanical-edit tier) as the bundle's routing rule names them."""
        rule = (ROOT / "baseline" / "files" / "rules" / "subagent-model-routing.md").read_text(encoding="utf-8")
        found = re.search(r"the default implementer is `([^`]+)`.*?Move to `([^`]+)`", rule)
        mechanical = re.search(r"mechanical edits \u2192 `([^`]+)`", rule)
        return found.group(1), found.group(2), mechanical.group(1)

    def test_the_bundle_asks_the_three_implementation_tiers_for_the_order_line(self):
        """The default implementer, the upgrade tier and the mechanical-edit tier carry the key (cumfix1 decision 5);
        the review, re-run and exploration tiers do not."""
        marked = {}
        for path in sorted((ROOT / "baseline" / "files" / "agents").glob("*.md")):
            for line in path.read_text(encoding="utf-8").split("\n---\n", 1)[0].splitlines():
                if line.startswith(ORDER_MARK + ":"):
                    marked[path.stem] = line.split(":", 1)[1].strip()
        default, upgrade, mechanical = self.upper_tiers()
        self.assertEqual({default: "Order file", upgrade: "Order file", mechanical: "Order file"}, marked)
        self.assertEqual(set(), set(marked) - {default, upgrade, mechanical})  # no review, re-run or exploration tier
        upgrade_text = (ROOT / "baseline" / "files" / "agents" / f"{upgrade}.md").read_text(encoding="utf-8")
        self.assertIn(f"\n{MARK}: Upgrade basis\n", upgrade_text)

    def test_a_placed_tier_keeps_the_order_line_when_another_definition_hides_it(self):
        self.configure()
        for tier in self.upper_tiers()[:2]:
            with self.subTest(tier=tier):
                placed = ROOT / "baseline" / "files" / "agents" / f"{tier}.md"
                (self.root / "agents" / f"{tier}.md").write_text(placed.read_text(encoding="utf-8"),
                                                                 encoding="utf-8")
                fields = dict(ln.split(": ", 1) for ln in
                              placed.read_text(encoding="utf-8").split("\n---\n")[0].splitlines() if ": " in ln)
                (self.proj / ".claude" / "agents").mkdir(parents=True, exist_ok=True)
                (self.proj / ".claude" / "agents" / f"{tier}.md").write_text(
                    f"---\nname: {tier}\ndescription: copy\nmodel: {fields['model']}\neffort: {fields['effort']}\n"
                    f"---\n", encoding="utf-8")
                reason = self.denied(self.call(tier, model=fields["model"], effort=fields["effort"],
                                               prompt="- Upgrade basis: 1\nWork."))
                self.assertIn("Order file: <absolute path>", reason)


class AgentOutputWriteTests(Case):
    """hookout U2: the gate writes its output object as ASCII-escaped JSON, so a character the stdout encoding cannot
    write (a lone surrogate, a narrow locale) neither ends the hook nor drops the refusal; and it reads its input as
    UTF-8 where the file system encoding is UTF-8, so a UTF-8 cwd read under a narrow locale still finds its
    repository."""

    STRICT = {"PYTHONIOENCODING": "utf-8:strict", "PYTHONUTF8": "1"}  # pinned, never the server's locale
    NARROW = {"PYTHONIOENCODING": "latin-1:strict", "PYTHONUTF8": "1"}

    def stdout_of(self, data=None, raw=None, **env):
        """The raw stdout text of one run, with Case.run_hook's environment; asserts exit 0."""
        environ = dict(os.environ, HOME=str(self.tmp / "home"), USERPROFILE=str(self.tmp / "home"))
        for name in FORCE_VARS:  # this machine's own setting never reaches a test
            environ.pop(name, None)
        environ.update(env)
        proc = subprocess.run([sys.executable, str(HOOK), "--root", str(self.root)],
                              input=raw if raw is not None else json.dumps(data), capture_output=True, text=True,
                              encoding="utf-8", cwd=str(self.proj), env=environ, timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout

    def test_hookout_deny_with_an_unwritable_type_name_is_given(self):
        for case, name, env in (("ctl", "tx", self.STRICT), ("udcff", "t\udcff", self.STRICT),
                                ("ud800", "t\ud800", self.STRICT), ("korean", "t" + chr(0xD55C), self.NARROW)):
            with self.subTest(case=case):
                self.setUp()
                text = self.stdout_of(self.call(subagent_type=name), **env)  # asserts exit 0
                self.assertTrue(text.isascii(), text)
                spec = (json.loads(text) if text.strip() else {}).get("hookSpecificOutput") or {}
                self.assertEqual("deny", spec.get("permissionDecision"), text)
                self.assertIn(f"subagent_type {name}", spec["permissionDecisionReason"])

    def test_hookout_project_off_is_seen_through_a_utf8_cwd(self):
        for n, (case, folder) in enumerate((("ctl", "proj-ascii"), ("korean", chr(0xD55C) + chr(0xAE00)))):
            with self.subTest(case=case):
                self.setUp()
                repo = self.tmp / folder
                repo.mkdir()
                subprocess.run(["git", "init", "-q", str(repo)], check=True)
                (self.root / "devenv.local.md").write_text(f"## project-off\n{repo}: agent-gate\n", encoding="utf-8")
                # no model and no effort: denied while the gate is on; the off notice shows once per session
                data = dict(self.call(subagent_type="tx"), cwd=str(repo),
                            session_id=f"00000000-0000-4000-8000-0000000000d{n}")
                text = self.stdout_of(raw=json.dumps(data, ensure_ascii=False), **self.NARROW)  # raw UTF-8 bytes
                self.assertTrue(text.isascii(), text)
                out = json.loads(text) if text.strip() else None
                self.assertIsNotNone(out)
                self.assertNotEqual("deny", (out.get("hookSpecificOutput") or {}).get("permissionDecision"), out)
                self.assertIn("Agent gate off", out.get("systemMessage", ""))
                self.assertIn(str(repo), out["systemMessage"])


class SecondJudgmentLaneTests(Case):
    """Rule 6: the second judgment of a unit (a call of a second-judgment type, or of any type whose `Verdict file:`
    names a `<name>-judge-verdict.md` file) runs only as the lane `rules_layer.py second-judgment` prints for the
    call's folder, and the round ledger records round 1 of a `-judge` key only after the gate reserved it. The lane
    names, the definitions and their pins are read from the bundle, so none is written here."""

    FINAL = "judge" + "-max"  # the final judge
    WIDE = "reviewer" + "-xhigh"  # the single structural review lane

    @staticmethod
    def script(name):
        spec = importlib.util.spec_from_file_location(f"{name}_for_lane_tests", ROOT / "scripts" / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def setUp(self):
        super().setUp()
        rules = self.script("rules_layer")
        self.lanes = list(rules.SECOND_JUDGMENT_LANES)
        self.default = rules.SECOND_JUDGMENT_DEFAULT
        self.outside = rules.SECOND_JUDGMENT_OUTSIDE
        self.others = [lane for lane in self.lanes if lane != self.default]
        self.assertEqual(2, len(self.others))
        for name in self.lanes + [self.FINAL, self.WIDE]:
            text = (ROOT / "baseline" / "files" / "agents" / f"{name}.md").read_text(encoding="utf-8")
            (self.root / "agents" / f"{name}.md").write_text(text, encoding="utf-8")
        self.pins = {}
        for path in (self.root / "agents").glob("*.md"):
            head = path.read_text(encoding="utf-8").split("\n---", 1)[0].splitlines()[1:]
            fields = dict(line.split(":", 1) for line in head if ":" in line)
            self.pins[path.stem] = {k: fields[k].strip() for k in ("model", "effort") if k in fields}
        self.home = self.tmp / "home"
        (self.home / ".claude" / "state").mkdir(parents=True)
        self.home_state()
        (self.proj / "work").mkdir()
        self.ledger = self.proj / ".improve" / "state" / "review-rounds.tsv"

    def home_state(self, groups=None):
        state = {"version": "x", "consent": True, "groups": [GROUP] if groups is None else groups}
        (self.home / ".claude" / "state" / "devenv-baseline.json").write_text(json.dumps(state), encoding="utf-8")

    def project(self, text):
        (self.proj / ".claude").mkdir(exist_ok=True)
        (self.proj / ".claude" / "devenv.local.md").write_text(text, encoding="utf-8")

    def ask(self, kind, verdict=None, head="Verdict file", agent_id=None, prompt="Judge the unit.\n"):
        line = f"{head}: {self.proj / 'work' / verdict}\n" if verdict else ""
        fields = self.pins.get(kind.casefold(), {})
        return self.call(kind, agent_id=agent_id, prompt=prompt + line, **fields)

    def verdict(self, name, h):
        (self.proj / "work" / name).write_text(review_verdict(h), encoding="utf-8")

    def record(self, name, *extra, home=None):
        """review_rounds.py record in a child process whose HOME is `home` (self.home by default)."""
        env = dict(os.environ, HOME=str(home or self.home), USERPROFILE=str(home or self.home))
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "review_rounds.py"), "record", str(self.proj),
                               str(self.proj / "work" / name), "--home", str(self.home), *extra],
                              capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)

    def record_here(self, name, *extra, home_arg=None):
        """review_rounds.main in this process with HOME and the account's home both self.home: (exit, output)."""
        rr = self.script("review_rounds")
        out, err = io.StringIO(), io.StringIO()
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        with mock.patch.dict(os.environ, env), \
                mock.patch("pwd.getpwuid", return_value=mock.Mock(pw_dir=str(self.home))), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = rr.main(["record", str(self.proj), str(self.proj / "work" / name), "--home",
                            str(home_arg or self.home), *extra])
        return code, out.getvalue() + err.getvalue()

    def rows(self, key):
        text = self.ledger.read_text(encoding="utf-8") if self.ledger.exists() else ""
        return [line for line in text.splitlines() if line.split("\t")[0] == key]

    def test_a_second_judgment_type_other_than_the_lane_is_denied_and_the_lane_passes(self):
        # (a) no project file: the engine default is the lane
        self.assertIsNone(self.passed(self.ask(self.default, "a1-judge-verdict.md")))
        for n, other in enumerate(self.others):
            with self.subTest(other=other):
                reason = self.denied(self.ask(other, f"b{n}-judge-verdict.md"))
                for needle in (self.default, "(engine)", "rules_layer.py second-judgment",
                               "show this reason to the user", "is set by the user in the `## second-judgment` section",
                               f"subagent_type {other} is a second-judgment type"):
                    self.assertIn(needle, reason)
                for needle in ("then call again", "sets another lane"):
                    self.assertNotIn(needle, reason)
        upper = self.others[0].upper()
        reason = self.denied(self.call(upper, prompt=f"Verdict file: {self.proj / 'work' / 'b3-judge-verdict.md'}\n",
                                       **self.pins[self.others[0]]))
        self.assertIn(f"subagent_type {upper} is a second-judgment type", reason)
        self.assertIsNone(self.passed(self.call(self.default.upper(),
                                                prompt=f"Verdict file: {self.proj / 'work' / 'a4-judge-verdict.md'}\n",
                                                **self.pins[self.default])))
        # (b) a call of a second-judgment type carries exactly one `-judge-verdict` line
        for verdict, head in ((None, "Verdict file"), ("a2-judge-verdict.md", "verdict file"),
                              ("a3-verdict.md", "Verdict file")):
            with self.subTest(verdict=verdict, head=head):
                reason = self.denied(self.ask(self.default, verdict, head=head))
                self.assertIn("exactly one prompt line", reason)
                self.assertNotIn("then call again", reason)
        # (c) the project layer sets another lane
        lane = self.others[0]
        self.project(f"## second-judgment\nlane: {lane}\n")
        self.assertIsNone(self.passed(self.ask(lane, "c1-judge-verdict.md")))
        reason = self.denied(self.ask(self.default, "c2-judge-verdict.md"))
        for needle in (lane, "(project)", "is set by the user in the `## second-judgment` section"):
            self.assertIn(needle, reason)

    def test_a_judge_verdict_file_is_a_second_judgment_whatever_the_type(self):
        for verdict in ("x-judge-verdict.md", "x-judge-verdict.r2.md", "X-Judge-Verdict.md", "x-judge-verdict.MD"):
            with self.subTest(verdict=verdict):
                reason = self.denied(self.ask("pinned-agent", verdict))
                self.assertIn(verdict, reason)
                self.assertIn(self.default, reason)
                self.assertNotIn("then call again", reason)
        for kind, prompt in (("fork", FORK_PROMPT + "\n"), ("statusline-setup", "Set it up.\n"),
                             (self.WIDE, "Review.\n"), (self.FINAL, "Judge.\n")):
            with self.subTest(kind=kind):
                reason = self.denied(self.ask(kind, "x-judge-verdict.md", prompt=prompt))
                self.assertIn("x-judge-verdict.md", reason)
                self.assertIn(self.default, reason)
        for verdict in ("x-verdict.md", "x-goal-verdict.md"):
            with self.subTest(verdict=verdict):
                self.assertIsNone(self.passed(self.ask("pinned-agent", verdict)))
        self.assertIsNone(self.passed(self.ask(self.FINAL)))
        self.assertIsNone(self.passed(self.ask(self.FINAL, "x-final-verdict.md")))
        # every name the round ledger keys as `-judge` (review_rounds.key_of), not only `-judge-verdict.md`
        for kind, verdict in ((self.WIDE, "p-judge.md"), ("statusline-setup", "q-judge"),
                              ("pinned-agent", "u-judge-verdict"), ("pinned-agent", "V-JUDGE.md")):
            with self.subTest(kind=kind, verdict=verdict):
                reason = self.denied(self.ask(kind, verdict))
                self.assertIn(verdict, reason)
                self.assertIn(self.default, reason)
        for verdict in ("x-judged.md", "judge.md"):
            with self.subTest(verdict=verdict):
                self.assertIsNone(self.passed(self.ask("pinned-agent", verdict)))

    def test_a_judge_round_is_recorded_only_after_the_gate_reserved_it_for_the_lane(self):
        # (a) no reservation: refused, whatever key, user layer home or HOME the caller gives
        self.verdict("z-judge-verdict.md", 0)
        proc = self.record("z-judge-verdict.md")
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("no reservation", proc.stderr)
        for extra in (("--key", "z-JUDGE"), ("--key", "z-other")):
            with self.subTest(extra=extra):
                proc = self.record("z-judge-verdict.md", *extra)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        empty = self.tmp / "empty-home"
        empty.mkdir()
        code, text = self.record_here("z-judge-verdict.md", home_arg=empty)
        self.assertEqual(2, code, text)
        proc = self.record("z-judge-verdict.md", home=empty)
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        for key in ("z-judge", "z-JUDGE", "z-other"):
            self.assertEqual([], self.rows(key))
        # (b) the lane's call reserves round 1; later rounds follow the recorded row; another key is still refused
        self.assertIsNone(self.passed(self.ask(self.default, "x-judge-verdict.md")))
        self.verdict("x-judge-verdict.md", 1)
        proc = self.record("x-judge-verdict.md")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.verdict("x-judge-verdict.r2.md", 0)
        proc = self.record("x-judge-verdict.r2.md")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(2, len(self.rows("x-judge")))
        self.verdict("v-judge-verdict.md", 0)
        proc = self.record("v-judge-verdict.md")
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual([], self.rows("v-judge"))
        # (c) other keys need no reservation
        for name in ("y-verdict.md", "y-goal-verdict.md"):
            with self.subTest(name=name):
                self.verdict(name, 0)
                proc = self.record(name)
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        # a `-judge` verdict file is recorded under its own key only: --key cannot move it to a recorded key
        with self.subTest(case="--key names a recorded key"):
            self.verdict("m-verdict.md", 1)
            proc = self.record("m-verdict.md")
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            proc = self.record("z-judge-verdict.md", "--key", "m")
            self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
            self.assertIn("is recorded under that key only", proc.stderr)
            self.assertEqual(1, len(self.rows("m")))
        # ... nor to a key the first review lane reserved
        with self.subTest(case="--key names a reserved key"):
            self.assertIsNone(self.passed(self.ask("pinned-agent", "n-verdict.md")))
            proc = self.record("z-judge-verdict.md", "--key", "n")
            self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
            self.assertEqual([], self.rows("n"))
            self.assertEqual([], self.rows("z-judge"))
        # a call the gate refused for a `-judge` key reserves nothing, so its verdict is not recorded
        with self.subTest(case="a refused call leaves no reservation"):
            self.denied(self.ask(self.WIDE, "p-judge.md"))
            self.verdict("p-judge.md", 0)
            proc = self.record("p-judge.md")
            self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
            self.assertIn("no reservation", proc.stderr)
            self.assertEqual([], self.rows("p-judge"))
        # (d) where the Agent gate of the home folder is off, the check is off
        self.home_state([])
        self.verdict("w-judge-verdict.md", 0)
        code, text = self.record_here("w-judge-verdict.md")
        self.assertEqual(0, code, text)
        self.assertEqual(1, len(self.rows("w-judge")))

    def test_a_lane_the_project_cannot_give_refuses_every_second_judgment_call_and_nothing_else(self):
        plain = self.ask("pinned-agent")
        self.project(f"## second-judgment\nlane: {self.outside.upper()}\n")
        for n, lane in enumerate(self.lanes):
            with self.subTest(lane=lane):
                reason = self.denied(self.ask(lane, f"d{n}-judge-verdict.md"))
                for needle in ("second-judgment: ", "is not one of", "does not fall back",
                               "show this reason to the user",
                               "is set by the user in the `## second-judgment` section"):
                    self.assertIn(needle, reason)
                self.assertNotIn("then call again", reason)
        self.assertIsNone(self.passed(plain))
        self.project("## second-judgment\nlane: opus\n")
        self.assertIn("is not one of", self.denied(self.ask(self.default, "e1-judge-verdict.md")))
        self.assertIsNone(self.passed(plain))
        (self.proj / ".claude" / "devenv.local.md").unlink()
        (self.proj / ".claude" / "devenv.local.md").mkdir()
        self.assertIn("unreadable", self.denied(self.ask(self.default, "e2-judge-verdict.md")))
        self.assertIsNone(self.passed(plain))

    def test_the_outside_tool_lane_refuses_every_second_judgment_call_and_reserves_nothing(self):
        """The outside second-judgment order, decision 2: where the project's lane is the outside review tool, every second-judgment
        call is refused as a lane and type that differ, with the fixed sentence that names the runner and the
        record command; no round is reserved. Other calls pass as before."""
        running = self.proj / ".improve" / "state" / "review-running.tsv"
        note = self.script("hook_agent").OUTSIDE_JUDGE_NOTE
        # fix pass 2: the runner's dot-folder area, and the two checks the main session makes around the runner
        for needle in ("`--area <verdict folder>/.xv`", "`--name <name>-judge`", "Before `call`", "home folder path",
                       "git user name", "git user email", "secret-shaped", "Before `record`", "events file"):
            self.assertIn(needle, note)
        # msgfix decision 3: the area folder is made first, since the runner refuses one that does not exist
        for needle in ("does not exist, create it first", "the runner refuses an `--area`"):
            self.assertIn(needle, note)
        plain = self.ask("pinned-agent")
        self.project(f"## second-judgment\nlane: {self.outside}\n")
        calls = [(lane, f"o{n}-judge-verdict.md") for n, lane in enumerate(self.lanes)]
        calls += [("pinned-agent", "o5-judge-verdict.md"), (self.outside, "o6-judge-verdict.md"),
                  (self.outside.upper(), "o7-judge-verdict.r2.md")]
        for kind, verdict in calls:
            with self.subTest(kind=kind, verdict=verdict):
                reason = self.denied(self.ask(kind, verdict))
                for needle in (f"the second-judgment lane here is {self.outside} (project)",
                               f"this call's subagent_type is {kind}", "show this reason to the user", note):
                    self.assertIn(needle, reason)
                self.assertEqual(1, reason.count(note))
                self.assertNotIn("then call again", reason)
        rows = running.read_text(encoding="utf-8").splitlines() if running.exists() else []
        self.assertEqual([], [ln for ln in rows if ln and not ln.startswith("#")])
        self.assertIsNone(self.passed(plain))
        self.assertIsNone(self.passed(self.ask("pinned-agent", "o8-verdict.md")))
        # another lane value is judged as before: no note, the lane passes
        for lane in self.lanes:
            with self.subTest(lane=lane):
                self.project(f"## second-judgment\nlane: {lane}\n")
                self.assertIsNone(self.passed(self.ask(lane, f"p-{lane}-judge-verdict.md")))
                other = next(x for x in self.lanes if x != lane)
                reason = self.denied(self.ask(other, f"q-{lane}-judge-verdict.md"))
                self.assertNotIn(note, reason)
                self.assertNotIn("cross_verify_run", reason)

    def test_the_lane_check_runs_first_in_subagents_too_and_is_off_where_the_gate_is_off(self):
        other = self.others[0]
        # (a) a call from a subagent
        reason = self.denied(self.ask(other, "q-judge-verdict.md", agent_id="a1"))
        self.assertIn(f"subagent_type {other} is a second-judgment type", reason)
        # (b) a refused call reserves no round: the lane's call with the same line passes next
        self.denied(self.ask("pinned-agent", "r-judge-verdict.md"))
        self.assertIsNone(self.passed(self.ask(self.default, "r-judge-verdict.md")))
        # (c) `## project-off` turns it off with the gate
        user = self.root / "devenv.local.md"
        user.write_text(f"## project-off\n{self.proj}: agent-gate\n", encoding="utf-8")
        out = self.passed(self.ask(other, "s-judge-verdict.md"))
        self.assertIn("Agent gate off", out["systemMessage"])
        user.unlink()
        # (d) a gate that is off judges nothing
        self.chosen([])
        self.assertIsNone(self.run_hook(self.ask(other, "s-judge-verdict.md")))


# The twenty rows of units wrgap-u2b and wrgap-f2 in the real ledger, as tests/test_rcgate.py keeps them (copied, not
# imported): key, round, H, M, L, sha256, UTC time, kept copy.
STRUCTURE_REAL_ROWS = (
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


class StructureGateTests(Case):
    """A unit the round ledger counts as needing a structure review (review_rounds.unit_state) gets no `Order file:`
    order and no `Verdict file:` round of its own keys until its structure verdict is recorded, then the chosen option
    line and, from its second structure review on, the user's decision; the user's own word in a question dialog
    opens it unless the project layer turns that off (`## review-rounds` `user-open:`)."""

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        (self.root / "devenv.local.md").write_text("## review-rounds\nrounds: 3\n", encoding="utf-8")
        self.area = self.proj / ".improve" / "engine"
        self.area.mkdir(parents=True)
        self.state = self.proj / ".improve" / "state"
        self.ledger = self.state / "review-rounds.tsv"
        self.answers = 0

    def rows(self, *rows):
        """Appends ledger rows: the eight cells as they are, or (key, round, H) with a fresh sha256 and the time now."""
        import time
        self.state.mkdir(parents=True, exist_ok=True)
        lines = [] if self.ledger.exists() else [load_hook().load_sibling("review_rounds").HEADER.rstrip("\n")]
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        for row in rows:
            if len(row) == 3:
                key, rnd, h = row
                row = (key, str(rnd), str(h), "0", "0", os.urandom(32).hex(), stamp, f"review-archive/{key}-r{rnd}.md")
            lines.append("\t".join(row))
        with self.ledger.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")

    def order(self, name):
        path = self.area / f"{name}-order.md"
        path.write_text("order\n", encoding="utf-8")
        return self.call("pinned-agent", model="opus", effort="xhigh", prompt=f"Do the work.\nOrder file: {path}\n")

    def review(self, name):
        return self.call("pinned-agent", model="opus", effort="xhigh",
                         prompt=f"Review it.\nVerdict file: .improve/engine/{name}\n")

    def chosen_line(self, *rounds):
        (self.area / "main-x.md").write_text(
            "# main\n" + "".join(f"고른 안: x-structure r{r} · 구조 안 1 · 까닭\n" for r in rounds), encoding="utf-8")

    def running_keys(self):
        running = self.state / "review-running.tsv"
        if not running.exists():
            return []
        return [ln.split("\t")[0] for ln in running.read_text(encoding="utf-8").splitlines()[1:]]

    def in_process(self):
        """The hook module with the account's home pointed at the temporary home (as in ReviewRoundTests)."""
        module = load_hook()
        module.ACCOUNT_HOME = self.home
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        return module

    def denied_here(self, module, data):
        out = module.decide(data, self.root)
        spec = (out or {}).get("hookSpecificOutput") or {}
        self.assertEqual("deny", spec.get("permissionDecision"), out)
        return spec["permissionDecisionReason"]

    def passed_here(self, module, data):
        out = module.decide(data, self.root)
        self.assertNotEqual("deny", ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision"), out)

    def answer(self, module, key, rnd):
        """The user's answer `Run round <rnd> once` to a question dialog naming `key` and `round <rnd>`, in the session
        transcript, then the exemption row of `key` and that round recorded with the transcript check."""
        self.answers += 1
        label = f"Run round {rnd} once"
        question = f"Go on with {key} for round {rnd}?"
        folder = self.home / ".claude" / "projects" / "-proj"
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / f"{SESSION}.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(
                {"type": "user", "uuid": f"u-structure-{self.answers}", "sourceToolAssistantUUID": f"a{self.answers}",
                 "message": {"role": "user", "content": [
                     {"type": "tool_result", "tool_use_id": f"toolu_s{self.answers}",
                      "content": f'The user answered: "{question}"="{label}".'}]},
                 "toolUseResult": {"questions": [{"question": question, "header": "Structure", "multiSelect": False,
                                                  "options": [{"label": label, "description": ""}]}],
                                   "answers": {question: label}, "annotations": {}}}) + "\n")
        ex = module.load_sibling("review_exempt")
        with contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()):
            code = ex.main(["record", str(self.proj), "--key", key, "--round", str(rnd), "--quote", label,
                            "--session", SESSION, "--require-key-in-question"], account_home=self.home)
        self.assertEqual(0, code, err.getvalue())

    def test_a_unit_at_its_third_verdict_with_h_refuses_its_orders_and_reviews_and_lets_others_through(self):
        self.rows(*STRUCTURE_REAL_ROWS)
        # (a) the order of a unit that needs a structure review
        reason = self.denied(self.order("wrgap-f2"))
        for needle in ("wrgap-f2 needs a structure review", "wrgap-f2-structure-verdict.md",
                       "instead of Additional instructions received, write no verdict file, and return the whole "
                       "structure verdict"):
            self.assertIn(needle, reason)
        # (b) a review round of the unit within the cap, then one past it: refused before the reservation and the
        # exemption
        self.assertIn("wrgap-f2 needs a structure review", self.denied(self.review("wrgap-f2-verdict.md")))
        self.assertNotIn("wrgap-f2", self.running_keys())
        reason = self.denied(self.review("wrgap-f2-goal-verdict.r4.md"))
        self.assertIn("wrgap-f2 needs a structure review", reason)
        self.assertNotIn("has used its", reason)
        # (c) the structure review itself
        self.assertIsNone(self.passed(self.call("reviewer" + "-high", model="opus", effort="high",
                                                prompt="Review it.\nVerdict file: .improve/engine/wrgap-f2-structure-verdict.md\n")))
        # (d) another unit
        self.assertIsNone(self.passed(self.order("other")))
        self.assertIsNone(self.passed(self.review("other-verdict.md")))
        # (e) a closed unit: its verdict keys pass, its order name does not
        seal = self.state / "dispatch-seal"
        seal.mkdir(parents=True)
        (seal / "wrgap-u2b.closed").write_text("{}\n", encoding="utf-8")
        self.assertIn("wrgap-u2b needs a structure review", self.denied(self.order("wrgap-u2b")))
        self.assertIsNone(self.passed(self.review("wrgap-u2b-goal-verdict.r9.md")))
        # (f) the same order written another way is judged too: a relative path, a `~/` path, two lines (another
        # unit's first) and the ending in capitals; those ways pass for a unit that does not stand
        def ask(*paths, cwd=None):
            data = self.call("pinned-agent", model="opus", effort="xhigh",
                             prompt="Do the work.\n" + "".join(f"Order file: {p}\n" for p in paths))
            if cwd is not None:
                data["cwd"] = str(cwd)
            return data

        for unit in ("wrgap-f2", "other"):
            # ordfile: each way names a file that is there, the capitals one named so on disk while it is asked
            for path in (self.home / f"{unit}-order.md", self.area / "another-order.md"):
                path.write_text("order\n", encoding="utf-8")
            ways = (ask(f".improve/engine/{unit}-order.md"), ask(f"~/{unit}-order.md"),
                    ask(self.area / "another-order.md", self.area / f"{unit}-order.md"),
                    ask(self.area / f"{unit}-ORDER.md"))
            for data in ways:
                if data is ways[-1]:
                    (self.area / f"{unit}-order.md").replace(self.area / f"{unit}-ORDER.md")
                if unit == "other":
                    self.assertIsNone(self.passed(data))
                else:
                    self.assertIn("wrgap-f2 needs a structure review", self.denied(data))
            (self.area / f"{unit}-ORDER.md").replace(self.area / f"{unit}-order.md")
        # (g) outside git the gate is skipped; paths the ledger cannot be found from refuse the call (2-a)
        outside = self.tmp / "outside"
        (outside / ".improve" / "state").mkdir(parents=True)
        (outside / ".improve" / "state" / "review-rounds.tsv").write_bytes(self.ledger.read_bytes())
        (outside / "wrgap-f2-order.md").write_text("order\n", encoding="utf-8")  # ordfile: a file that is there
        self.assertIsNone(self.passed(ask(outside / "wrgap-f2-order.md", cwd=outside)))
        (self.proj / ".claude").mkdir(exist_ok=True)
        (self.proj / ".claude" / "devenv.local.md").write_text("## paths\nimprove_root: /abs\n", encoding="utf-8")
        self.assertIn("review round ledger", self.denied(self.order("other")))

    def test_after_a_structure_verdict_the_next_call_of_the_unit_needs_the_chosen_option_line(self):
        self.rows(("x-goal", 1, 1), ("x", 1, 1), ("x-judge", 1, 1))
        # (a) standing
        self.assertIn("x needs a structure review", self.denied(self.order("x")))
        # (b) the structure verdict is recorded: the chosen option line of its round is asked for
        self.rows(("x-structure", 1, 0))
        reason = self.denied(self.order("x"))
        for needle in ("main-x.md", "고른 안: x-structure r1 · "):
            self.assertIn(needle, reason)
        # (c) a line of another round does not do
        self.chosen_line(2)
        self.assertIn("main-x.md", self.denied(self.order("x")))
        # (d) the line of that round lets the order and the next review round through
        self.chosen_line(1)
        self.assertIsNone(self.passed(self.order("x")))
        self.assertIsNone(self.passed(self.review("x-goal-verdict.r2.md")))
        # (e) a structure verdict recorded before the unit stood does not count: the line asked for names the ledger
        # round of the one that counts (r2), and that line lets the order through
        self.rows(("y", 1, 1), ("y-structure", 1, 0), ("y-goal", 1, 1), ("y-judge", 1, 1), ("y-structure", 2, 0))
        self.assertIn("고른 안: y-structure r2 · ", self.denied(self.order("y")))
        (self.area / "main-y.md").write_text("고른 안: y-structure r2 · 구조 안 1 · 까닭\n", encoding="utf-8")
        self.assertIsNone(self.passed(self.order("y")))

    def test_the_second_structure_review_of_a_unit_clears_only_with_the_users_decision(self):
        module = self.in_process()
        self.rows(("x-goal", 1, 1), ("x", 1, 1), ("x-judge", 1, 1), ("x-structure", 1, 0), ("x", 2, 1), ("x", 3, 1),
                  ("x-judge", 2, 1))
        self.chosen_line(1)
        # (a) standing again after a structure verdict
        reason = self.denied_here(module, self.order("x"))
        for needle in ("needs a structure review", "x-structure-verdict.r2.md", "the user's decision"):
            self.assertIn(needle, reason)
        # (b) the second structure verdict and its chosen option line: the user's decision is asked for
        self.rows(("x-structure", 2, 0))
        self.chosen_line(1, 2)
        reason = self.denied_here(module, self.order("x"))
        for needle in ("x-structure-decision", "round 2", "Run round 2 once", "exempt-record"):
            self.assertIn(needle, reason)
        # (c) the user's answer recorded with the transcript check lets it through
        self.answer(module, "x-structure-decision", 2)
        self.passed_here(module, self.order("x"))

    def test_a_unit_that_needs_a_structure_review_opens_with_the_users_word_unless_the_project_turns_it_off(self):
        module = self.in_process()
        self.rows(("x-goal", 1, 1), ("x", 1, 1), ("x-judge", 1, 1))
        # (a) standing, no project layer file: the way to open it is named, for round n (3 verdicts with H)
        reason = self.denied_here(module, self.order("x"))
        for needle in ("x needs a structure review", "x-structure-open", "round 3", "Run round 3 once"):
            self.assertIn(needle, reason)
        # (b) the user's answer for round 3 opens it
        self.answer(module, "x-structure-open", 3)
        self.passed_here(module, self.order("x"))
        self.passed_here(module, self.review("x-goal-verdict.r2.md"))
        # (c) two more verdicts with H stay open (n 4, then 5)
        self.rows(("x", 2, 1))
        self.passed_here(module, self.order("x"))
        self.rows(("x-judge", 2, 1))
        self.passed_here(module, self.order("x"))
        # (d) the third stands again (n 6)
        self.rows(("x-goal", 2, 1))
        self.assertIn("round 6", self.denied_here(module, self.order("x")))
        # (e) the project layer turns the way off; a value other than on is off too
        self.answer(module, "x-structure-open", 6)
        project = self.proj / ".claude" / "devenv.local.md"
        project.parent.mkdir(exist_ok=True)
        project.write_text("## review-rounds\nuser-open: off\n", encoding="utf-8")
        self.assertNotIn("x-structure-open", self.denied_here(module, self.order("x")))
        project.write_text("## review-rounds\nuser-open: maybe\n", encoding="utf-8")
        self.denied_here(module, self.order("x"))
        project.write_text("## review-rounds\nuser-open: on\n", encoding="utf-8")
        self.passed_here(module, self.order("x"))
        # (f) after a structure verdict, the next time it stands needs an answer for its own round (n 9)
        self.rows(("x-structure", 1, 0))
        self.chosen_line(1)
        self.rows(("x", 3, 1), ("x-judge", 3, 1), ("x-goal", 3, 1))
        self.assertIn("round 9", self.denied_here(module, self.order("x")))
        # (g) with the answer for round 9 recorded it opens while the line reads on; off holds on the `Verdict file:`
        # way too, and another spelling of the key, two lines or the older file name are off
        self.answer(module, "x-structure-open", 9)
        self.passed_here(module, self.order("x"))
        project.write_text("## review-rounds\nuser-open: off\n", encoding="utf-8")
        self.assertIn("x needs a structure review", self.denied_here(module, self.review("x-goal-verdict.r4.md")))
        for text in ("## review-rounds\nUser-Open: off\n", "## review-rounds\nuser-open: on\nuser-open: off\n"):
            project.write_text(text, encoding="utf-8")
            self.assertIn("x needs a structure review", self.denied_here(module, self.order("x")))
        project.unlink()
        (project.parent / "handoff-rules.local.md").write_text("## review-rounds\nuser-open: off\n", encoding="utf-8")
        self.assertIn("x needs a structure review", self.denied_here(module, self.order("x")))
        # (h) from a linked worktree the main worktree's project layer file is read, not the worktree's own
        (project.parent / "handoff-rules.local.md").unlink()
        project.write_text("## review-rounds\nuser-open: off\n", encoding="utf-8")
        git = ["git", "-C", str(self.proj), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "base"], check=True)
        tree = self.tmp / "tree"
        subprocess.run(git + ["worktree", "add", "-q", str(tree)], check=True)
        (tree / ".claude").mkdir()
        (tree / ".claude" / "devenv.local.md").write_text("## review-rounds\nrounds: 3\n", encoding="utf-8")
        data = self.order("x")
        data["cwd"] = str(tree)
        self.assertIn("x needs a structure review", self.denied_here(module, data))

    def structure(self, name):
        """A structure review call (a review type) with the line `Verdict file: .improve/engine/<name>`."""
        return self.call("reviewer" + "-high", model="opus", effort="high",
                         prompt=f"Review it.\nVerdict file: .improve/engine/{name}\n")

    def reserve_row(self, key, rnd, ago=0):
        """A reservation row of `key` round `rnd` made `ago` seconds before now, its verdict file absent (unchanged)."""
        import time
        running = self.state / "review-running.tsv"
        self.state.mkdir(parents=True, exist_ok=True)
        head = "" if running.exists() else load_hook().load_sibling("review_rounds").RUNNING_HEADER
        with running.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(f"{head}{key}\t{rnd}\t{self.area / (key + '-verdict.md')}\t-\t-\t{int(time.time()) - ago}\n")

    def test_a_structure_review_while_a_round_of_its_unit_is_unrecorded_passes_with_a_note(self):  # structdead W1
        note = NOTE
        # (a) no reservation of the unit: the call passes with no note; a reservation of another unit gives none
        self.assertIsNone(self.passed(self.review("z-goal-verdict.md")))
        self.assertIsNone(self.passed(self.structure("y-structure-verdict.md")))
        # (b) a running round of the unit (x-goal round 1, reserved by the gate): the same pass, and one note line
        self.rows(("x", 1, 1), ("x-judge", 1, 1))
        self.assertIsNone(self.passed(self.review("x-goal-verdict.md")))
        out = self.passed(self.structure("x-structure-verdict.md"))
        self.assertEqual({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                 "additionalContext": note.format("x-goal", 1)}}, out)
        self.assertIn("x-structure", self.running_keys())  # reserved as before
        # (c) a written, unrecorded round of the unit is live too; a round already recorded is not
        self.reserve_row("u-goal", 2)
        (self.area / "u-goal-verdict.md").write_text(review_verdict(1), encoding="utf-8")
        out = self.passed(self.structure("u-structure-verdict.md"))
        self.assertEqual(note.format("u-goal", 2), out["hookSpecificOutput"]["additionalContext"])
        self.reserve_row("t-goal", 1)
        self.rows(("t-goal", 1, 1))
        self.assertIsNone(self.passed(self.structure("t-structure-verdict.md")))
        # (d) the longest key and round still fit the advice line's limit
        rr, ha = load_hook().load_sibling("review_rounds"), load_hook()
        unit = "v" * (200 - len(rr.STRUCTURE_ENDING))
        self.reserve_row(unit + "-judge", 999999)
        out = self.passed(self.structure(f"{unit}-structure-verdict.md"))
        line = out["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(note.format(unit + "-judge", 999999), line)
        self.assertLessEqual(len(line), ha.ADVICE_CHARS)
        # (e) a call of a unit key is judged as before and gets no note
        self.reserve_row("w-goal", 1)
        self.assertIsNone(self.passed(self.review("w-verdict.md")))

    def test_a_running_structure_round_names_the_way_out_after_an_n_check_refusal(self):  # structdead W4
        running = self.state / "review-running.tsv"
        within, past = WITHIN, PAST
        # (a) within the cap: the lapse time, the record and the user's way stay, and the sentence follows
        self.assertIsNone(self.passed(self.structure("x-structure-verdict.md")))
        reason = self.denied(self.structure("x-structure-verdict.md"))
        self.assertRegex(reason, r"It lapses when that round is recorded, or at \d\d:\d\d UTC while its verdict "
                                 r"file is unchanged\.")
        self.assertIn("Wait for its verdict and record it, then call again.", reason)
        self.assertIn(within.format(running), reason)
        self.assertNotIn(past.format(running), reason)
        # (b) past the cap (3 here): no waiting, only the user's way
        running.unlink()
        self.reserve_row("y-structure", 4)
        reason = self.denied(self.structure("y-structure-verdict.md"))
        for needle in ("Past the cap it does not lapse with time", "counts as a round", "by hand",
                       "A round that never ran is cleared only by the user deleting that file"):
            self.assertIn(needle, reason)
        self.assertIn(past.format(running), reason)
        self.assertNotIn(within.format(running), reason)
        self.assertNotIn("wait until", reason)
        # (b2) structdead F5: a round at the cap (3) is within it: the waiting and the lapse time are said
        running.unlink()
        self.reserve_row("v-structure", 3)
        reason = self.denied(self.structure("v-structure-verdict.md"))
        self.assertRegex(reason, r"It lapses when that round is recorded, or at \d\d:\d\d UTC")
        self.assertIn(within.format(running), reason)
        self.assertNotIn(past.format(running), reason)
        # (c) a running round of another key gets neither sentence
        self.assertIsNone(self.passed(self.review("z-verdict.md")))
        reason = self.denied(self.review("z-verdict.md"))
        for needle in ("round 1 of review target z is running", "It lapses when that round is recorded"):
            self.assertIn(needle, reason)
        self.assertNotIn("N check", reason)

    def test_the_note_reads_the_unit_key_itself_and_no_lapsed_round(self):  # structdead F3
        # (a) only the unit key itself is reserved: the note names it and its round
        self.reserve_row("q", 2)
        out = self.passed(self.structure("q-structure-verdict.md"))
        self.assertEqual(NOTE.format("q", 2), out["hookSpecificOutput"]["additionalContext"])
        # (b) an unrecorded round within the cap whose time has passed has lapsed: no note
        rr = load_hook().load_sibling("review_rounds")
        self.reserve_row("p-goal", 1, ago=rr.RESERVE_SECONDS + 1)
        self.assertIsNone(self.passed(self.structure("p-structure-verdict.md")))

    def test_the_note_gives_facts_and_no_step_while_the_unit_does_not_stand(self):  # structdead F9
        # one verdict with H recorded: the unit does not stand, its goal review round runs; the note still comes and
        # says only that the round is reserved and unrecorded and what the N check refuses (no `record` step)
        self.rows(("s", 1, 1))
        rr = load_hook().load_sibling("review_rounds")
        self.assertFalse(rr.unit_state(rr.parse_rows(self.ledger.read_text(encoding="utf-8"), self.ledger),
                                       "s-structure")["standing"])
        self.assertIsNone(self.passed(self.review("s-goal-verdict.md")))
        line = self.passed(self.structure("s-structure-verdict.md"))["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(NOTE.format("s-goal", 1), line)
        self.assertIsNone(re.search(r"\brecord\b", line, re.IGNORECASE), line)
        self.assertNotIn("first", line)
        for fact in ("s-goal r1 is reserved, unrecorded", "N check refuses structure lanes not started after every "
                                                          "unit row"):
            self.assertIn(fact, line)

    def test_the_note_comes_before_the_order_check_lines_that_fill_the_advice(self):  # structdead F2
        checker = self.tmp / "warn.py"
        checker.write_text("for n in range(10):\n    print(f'WARNING: grade warnings skipped (E{n})')\n",
                           encoding="utf-8")
        (self.proj / ".claude").mkdir(exist_ok=True)
        (self.proj / ".claude" / "devenv.local.md").write_text(
            f"## dispatch-check\ncommand: {shlex.quote(sys.executable)} {shlex.quote(str(checker))}\n",
            encoding="utf-8")
        order = self.tmp / "plain.md"
        order.write_text("order\n", encoding="utf-8")
        self.reserve_row("x-goal", 1)
        call = self.call("reviewer" + "-high", model="opus", effort="high",
                         prompt=f"Review it.\nOrder file: {order}\nVerdict file: .improve/engine/x-structure-verdict.md\n")
        lines = self.passed(call)["hookSpecificOutput"]["additionalContext"].split("\n")
        self.assertEqual(10, len(lines))
        self.assertEqual(NOTE.format("x-goal", 1), lines[0])
        self.assertEqual([f"WARNING: grade warnings skipped (E{n})" for n in range(9)], lines[1:])


class LaneRecordTests(Case):
    """The gate appends one line (name, UTC time, the `Order file:` and `Verdict file:` targets) to
    `<improve_root>/state/lane-units.tsv` for each named Agent call it lets through; the main session's SendMessage to
    a name is judged by the structure gate of the unit on that name's newest line, and a structure verdict key's
    `Verdict file:` call goes only to a review type."""

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        (self.root / "devenv.local.md").write_text("## review-rounds\nrounds: 3\n", encoding="utf-8")
        self.area = self.proj / ".improve" / "engine"
        self.area.mkdir(parents=True)
        self.state = self.proj / ".improve" / "state"
        self.ledger = self.state / "review-rounds.tsv"
        self.lanes = self.state / "lane-units.tsv"
        self.answers = 0

    def rows(self, *rows):
        """Appends ledger rows (key, round, H) with a fresh sha256 and the time now."""
        import time
        self.state.mkdir(parents=True, exist_ok=True)
        lines = [] if self.ledger.exists() else [load_hook().load_sibling("review_rounds").HEADER.rstrip("\n")]
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        for key, rnd, h in rows:
            lines.append("\t".join((key, str(rnd), str(h), "0", "0", os.urandom(32).hex(), stamp,
                                    f"review-archive/{key}-r{rnd}.md")))
        with self.ledger.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")

    def order_path(self, unit):
        path = self.area / f"{unit}-order.md"
        path.write_text("order\n", encoding="utf-8")
        return path

    def message(self, to, message="Fix the two findings, then return.", agent_id=None, cwd=None):
        data = {"session_id": SESSION, "transcript_path": str(self.tmp / "session.jsonl"),
                "cwd": str(cwd or self.proj), "hook_event_name": "PreToolUse", "tool_name": "SendMessage",
                "tool_input": {"to": to, "message": message, "summary": "fix"}, "tool_use_id": "toolu_m"}
        if agent_id:
            data.update(agent_id=agent_id, agent_type="general-purpose")
        return data

    def placed(self, kind):
        """The bundle's own definition of `kind`, copied as it is into the temporary home's agents folder."""
        (self.root / "agents" / f"{kind}.md").write_bytes((ROOT / "baseline" / "files" / "agents" /
                                                           f"{kind}.md").read_bytes())

    def dispatch(self, name, kind="pinned-agent", model="opus", effort="xhigh", lines="", cwd=None):
        """The gate's output for one Agent call of `kind` named `name` (None: no name) whose prompt holds `lines`."""
        fields = {"model": model, "effort": effort, "prompt": "Do the work.\n" + lines}
        if name is not None:
            fields["name"] = name
        data = self.call(kind, **fields)
        if cwd is not None:
            data["cwd"] = str(cwd)
        return self.run_hook(data)

    def records(self):
        """The lines of the lane record split at tabs; [] when there is none."""
        if not self.lanes.exists():
            return []
        return [ln.split("\t") for ln in self.lanes.read_text(encoding="utf-8").splitlines()]

    def is_deny(self, out):
        self.assertEqual("deny", ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision"), out)
        return out["hookSpecificOutput"]["permissionDecisionReason"]

    def x_lanes(self):
        """Lanes started while the ledger is empty (one with x's order, one with a round of x, one with another unit's
        order, one with no target line), then x needs a structure review."""
        for name, lines in (("xfix-opus-xhigh", f"Order file: {self.order_path('x')}\n"),
                            ("xrev-opus-xhigh", "Verdict file: .improve/engine/x-verdict.md\n"),
                            ("otherfix-opus-xhigh", f"Order file: {self.order_path('other')}\n"),
                            ("plain-opus-xhigh", "")):
            self.assertIsNone(self.dispatch(name, lines=lines))
        self.rows(("x-goal", 1, 1), ("x", 1, 1), ("x-judge", 1, 1))

    def y_closed(self):
        """Lanes of y's order and of a round of y, then y needs a structure review and has a closed marker."""
        for name, lines in (("yfix-opus-xhigh", f"Order file: {self.order_path('y')}\n"),
                            ("yrev-opus-xhigh", "Verdict file: .improve/engine/y-verdict.md\n")):
            self.assertIsNone(self.dispatch(name, lines=lines))
        self.rows(("y-goal", 1, 1), ("y", 1, 1), ("y-judge", 1, 1))
        (self.state / "dispatch-seal").mkdir(parents=True, exist_ok=True)
        (self.state / "dispatch-seal" / "y.closed").write_text("{}\n", encoding="utf-8")

    def running_keys(self):
        running = self.state / "review-running.tsv"
        if not running.exists():
            return []
        return [ln.split("\t")[0] for ln in running.read_text(encoding="utf-8").splitlines()[1:]]

    def in_process(self):
        """The hook module with the account's home pointed at the temporary home (as in StructureGateTests)."""
        module = load_hook()
        module.ACCOUNT_HOME = self.home
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        return module

    def denied_here(self, module, data):
        out = module.decide(data, self.root)
        spec = (out or {}).get("hookSpecificOutput") or {}
        self.assertEqual("deny", spec.get("permissionDecision"), out)
        return spec["permissionDecisionReason"]

    def answer(self, module, key, rnd):
        """The user's answer `Run round <rnd> once` to a question dialog naming `key` and `round <rnd>`, in the session
        transcript, then the exemption row of `key` and that round recorded with the transcript check."""
        self.answers += 1
        label = f"Run round {rnd} once"
        question = f"Go on with {key} for round {rnd}?"
        folder = self.home / ".claude" / "projects" / "-proj"
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / f"{SESSION}.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(
                {"type": "user", "uuid": f"u-message-{self.answers}", "sourceToolAssistantUUID": f"a{self.answers}",
                 "message": {"role": "user", "content": [
                     {"type": "tool_result", "tool_use_id": f"toolu_m{self.answers}",
                      "content": f'The user answered: "{question}"="{label}".'}]},
                 "toolUseResult": {"questions": [{"question": question, "header": "Structure", "multiSelect": False,
                                                  "options": [{"label": label, "description": ""}]}],
                                   "answers": {question: label}, "annotations": {}}}) + "\n")
        ex = module.load_sibling("review_exempt")
        with contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()):
            code = ex.main(["record", str(self.proj), "--key", key, "--round", str(rnd), "--quote", label,
                            "--session", SESSION, "--require-key-in-question"], account_home=self.home)
        self.assertEqual(0, code, err.getvalue())

    def test_a_named_dispatch_the_gate_lets_through_records_its_name_and_unit_lines(self):
        utc = load_hook().load_sibling("review_rounds").UTC_RE
        order = self.order_path("x")
        # (a) a named call with an order: one line, name, time, the order's absolute path
        self.assertIsNone(self.dispatch("xfix-opus-xhigh", lines=f"Order file: {order}\n"))
        lines = self.records()
        self.assertEqual(1, len(lines), lines)
        name, when, *targets = lines[-1]
        self.assertEqual(("xfix-opus-xhigh", [f"order={order}"]), (name, targets))
        self.assertTrue(utc.fullmatch(when), when)
        self.assertTrue(self.lanes.read_bytes().endswith(b"\n"))
        # (b) a relative `Verdict file:` is recorded as the absolute path the round reads
        self.assertIsNone(self.dispatch("xrev-opus-xhigh", lines="Verdict file: .improve/engine/x-verdict.md\n"))
        self.assertEqual(["xrev-opus-xhigh", f"verdict={self.area / 'x-verdict.md'}"],
                         [self.records()[-1][0], *self.records()[-1][2:]])
        # (c) a named call with no target line: name and time only
        self.assertIsNone(self.dispatch("plain-opus-xhigh"))
        self.assertEqual(3, len(self.records()))
        self.assertEqual(["plain-opus-xhigh"], [self.records()[-1][0]])
        self.assertEqual(2, len(self.records()[-1]))
        # (d) a refused call (an effort other than the pin) and (e) a call with no name add no line
        self.is_deny(self.dispatch("xfix-opus-high", effort="high", lines=f"Order file: {order}\n"))
        self.assertEqual(3, len(self.records()))
        self.assertIsNone(self.dispatch(None, lines=f"Order file: {order}\n"))
        self.assertEqual(3, len(self.records()))
        # (f) outside a git repository the call passes and nothing is written there
        outside = self.tmp / "outside"
        outside.mkdir()
        self.assertIsNone(self.dispatch("xfix-opus-xhigh", lines=f"Order file: {order}\n", cwd=outside))
        self.assertFalse((outside / ".improve").exists())
        self.assertEqual(3, len(self.records()))
        # (g) a record that cannot be written (a name that does not encode) does not refuse the call
        out = self.run_hook(self.call("statusline-setup", name="x\udcffy"))
        self.assertNotEqual("deny", ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision"), out)
        self.assertEqual(3, len(self.records()))
        # (h) a subagent's named call is recorded as well
        self.assertIsNone(self.run_hook(self.call("pinned-agent", agent_id="a1", model="opus", effort="xhigh",
                                                  name="subfix-opus-xhigh", prompt=f"Do the work.\nOrder file: {order}\n")))
        self.assertEqual(["subfix-opus-xhigh", f"order={order}"], [self.records()[-1][0], *self.records()[-1][2:]])
        # (i) the name is written without the spaces around it
        self.passed(self.call("statusline-setup", name="  sl  "))
        self.assertEqual("sl", self.records()[-1][0])
        # (j) in a repository with no record, a named call with no target line writes nothing; (k) a call with a
        # target line starts the record there; (l) once it is there, a call with no target line is added too
        fresh = self.tmp / "fresh"
        subprocess.run(["git", "init", "-q", str(fresh)], check=True)
        lanes = fresh / ".improve" / "state" / "lane-units.tsv"
        self.assertIsNone(self.dispatch("plain-opus-xhigh", cwd=fresh))
        self.assertFalse((fresh / ".improve" / "state").exists())
        self.assertFalse(lanes.exists())
        (fresh / "f-order.md").write_text("order\n", encoding="utf-8")  # ordfile: a file that is there
        self.assertIsNone(self.dispatch("ffix-opus-xhigh", lines=f"Order file: {fresh / 'f-order.md'}\n", cwd=fresh))
        self.assertEqual(["ffix-opus-xhigh"], [ln.split("\t")[0] for ln in lanes.read_text(encoding="utf-8").splitlines()])
        self.assertIsNone(self.dispatch("plain-opus-xhigh", cwd=fresh))
        self.assertEqual(["ffix-opus-xhigh", "plain-opus-xhigh"],
                         [ln.split("\t")[0] for ln in lanes.read_text(encoding="utf-8").splitlines()])

    def test_a_message_from_the_main_session_to_a_recorded_lane_of_a_unit_that_needs_a_structure_review_is_denied(self):
        self.x_lanes()
        # (a) to the lane of x's order by its name
        reason = self.denied(self.message("xfix-opus-xhigh"))
        for needle in ("x needs a structure review", "xfix-opus-xhigh"):
            self.assertIn(needle, reason)
        # (b) the name with a ref, the name with spaces around it
        for to in ("xfix-opus-xhigh [3fa9c1]", "  xfix-opus-xhigh  "):
            with self.subTest(to=to):
                self.denied(self.message(to))
        # (c) the same message from a subagent is not judged
        self.assertIsNone(self.run_hook(self.message("xfix-opus-xhigh", agent_id="a1")))
        # (d) the lane of a round of x
        self.assertIn("x needs a structure review", self.denied(self.message("xrev-opus-xhigh")))
        # (e) a structured message other than a shutdown request
        reason = self.denied(self.message("xfix-opus-xhigh",
                                          {"type": "plan_approval_response", "request_id": "r", "approve": True}))
        self.assertIn("x needs a structure review", reason)
        # (f) the lane of a closed unit's order is judged even so
        self.y_closed()
        self.assertIn("y needs a structure review", self.denied(self.message("yfix-opus-xhigh")))
        # (g) the lane's id `a<name>-<16 hex digits>` is read as its name
        self.assertIn("x needs a structure review", self.denied(self.message("axfix-opus-xhigh-320940a1b3a8aba8")))

    def test_a_message_to_a_lane_of_another_unit_no_known_unit_or_a_newer_lane_of_that_name_passes(self):
        self.x_lanes()
        # (a) another unit, no target line, names with no line, an id of no recorded name, an id not of that form, a
        # name in other capitals
        for to in ("otherfix-opus-xhigh", "plain-opus-xhigh", "main", "nobody", "anobody-opus-xhigh-320940a1b3a8aba8",
                   "axfix-opus-xhigh-320940a1b3a8", "XFIX-opus-xhigh"):
            with self.subTest(to=to):
                self.assertIsNone(self.run_hook(self.message(to)))
        # (b) a shutdown request (an object or its JSON text) and an empty message
        for message in ({"type": "shutdown_request"}, '{"type": "shutdown_request"}', ""):
            with self.subTest(message=message):
                self.assertIsNone(self.run_hook(self.message("xfix-opus-xhigh", message)))
        # (c) the newest line of a name decides: the name started again with no target line passes
        self.denied(self.message("xfix-opus-xhigh"))
        self.assertIsNone(self.dispatch("xfix-opus-xhigh"))
        self.assertIsNone(self.run_hook(self.message("xfix-opus-xhigh")))
        # (d) the structure review lane of x, while x stands
        self.placed("reviewer" + "-high")
        self.assertIsNone(self.dispatch("xstruct-opus-high", "reviewer" + "-high", effort="high",
                                        lines="Verdict file: .improve/engine/x-structure-verdict.md\n"))
        self.assertIsNone(self.run_hook(self.message("xstruct-opus-high")))
        # (e) outside a git repository
        outside = self.tmp / "outside"
        outside.mkdir()
        self.assertIsNone(self.run_hook(self.message("xrev-opus-xhigh", cwd=outside)))
        # (f) the lane of a closed unit's round
        self.y_closed()
        self.assertIsNone(self.run_hook(self.message("yrev-opus-xhigh")))
        # (g) the user's word opens the unit for its lanes too (in process, the account's home is the temporary one)
        module = self.in_process()
        self.assertIsNone(self.dispatch("zfix-opus-xhigh", lines=f"Order file: {self.order_path('z')}\n"))
        self.rows(("z-goal", 1, 1), ("z", 1, 1), ("z-judge", 1, 1))
        reason = self.denied_here(module, self.message("zfix-opus-xhigh"))
        for needle in ("z-structure-open", "round 3"):
            self.assertIn(needle, reason)
        self.answer(module, "z-structure-open", 3)
        self.assertIsNone(module.decide(self.message("zfix-opus-xhigh"), self.root))

    def test_a_message_the_gate_cannot_judge_passes_and_agent_calls_stay_fail_closed(self):
        self.x_lanes()
        self.denied(self.message("xfix-opus-xhigh"))
        kept, ledger, order = self.lanes.read_bytes(), self.ledger.read_bytes(), self.area / "x-order.md"

        def back():
            self.lanes.write_bytes(kept)
            self.ledger.write_bytes(ledger)

        # (a) the record removed
        self.lanes.unlink()
        self.assertIsNone(self.run_hook(self.message("xfix-opus-xhigh")))
        back()
        # (b) the name's newest line is not a record line: the lines before it are not read
        with self.lanes.open("ab") as fh:
            fh.write(f"xfix-opus-xhigh\tnot-a-time\torder={order}\n".encode("utf-8"))
        self.assertIsNone(self.run_hook(self.message("xfix-opus-xhigh")))
        back()
        # (c) a line that does not decode is left out, the other lines still judge
        with self.lanes.open("ab") as fh:
            fh.write(b"\xff\n")
        self.denied(self.message("xfix-opus-xhigh"))
        back()
        # (d) paths the ledger cannot be found from (an absolute improve_root)
        project = self.proj / ".claude" / "devenv.local.md"
        project.parent.mkdir(exist_ok=True)
        project.write_text("## paths\nimprove_root: /abs\n", encoding="utf-8")
        self.assertIsNone(self.run_hook(self.message("xfix-opus-xhigh")))
        project.unlink()
        # (e) a ledger that does not parse
        with self.ledger.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write("bad\n")
        self.assertIsNone(self.run_hook(self.message("xfix-opus-xhigh")))
        back()
        # (f) the gate's own state cannot be read: the message passes, an Agent call is still refused
        (self.root / "state" / "devenv-baseline.json").write_text("{", encoding="utf-8")
        self.assertIsNone(self.run_hook(self.message("xfix-opus-xhigh")))
        self.assertIn("cannot judge", self.is_deny(self.dispatch("xfix-opus-xhigh")))
        # (g) `## project-off` for this repository: the message to the lane of a unit that stands passes
        self.chosen()
        self.denied(self.message("xfix-opus-xhigh"))
        (self.root / "devenv.local.md").write_text(f"## review-rounds\nrounds: 3\n\n## project-off\n{self.proj}: "
                                                   f"agent-gate\n", encoding="utf-8")
        self.assertIsNone(self.run_hook(self.message("xfix-opus-xhigh")))

    def test_a_structure_review_is_dispatched_only_to_a_review_type(self):
        line = "Verdict file: .improve/engine/x-structure-verdict.md\n"
        # (a) a type whose definition has no verdict file rule: refused, no round reserved, no lane recorded
        reason = self.is_deny(self.dispatch("xstructbad-opus-xhigh", lines=line))
        for needle in ("x-structure-verdict.md", "is not a review type"):
            self.assertIn(needle, reason)
        self.assertNotIn("x-structure", self.running_keys())
        self.assertNotIn("xstructbad-opus-xhigh", [r[0] for r in self.records()])
        # (b) a fork
        self.assertIn("is not a review type", self.denied(self.call("fork", prompt=f"{FORK_PROMPT}\n{line}")))
        self.assertNotIn("x-structure", self.running_keys())
        # (c) the placed review type (the bundle's copy)
        self.assertIsNone(self.passed(self.call("reviewer" + "-high", model="opus", effort="high",
                                                prompt=f"Review it.\n{line}")))
        self.assertIn("x-structure", self.running_keys())
        # (d) another key goes to any type as before
        self.assertIsNone(self.passed(self.call("pinned-agent", model="opus", effort="xhigh",
                                                prompt="Review it.\nVerdict file: .improve/engine/x-verdict.md\n")))
        # (e) a placed implementation type
        self.placed("executor" + "-high")
        reason = self.denied(self.call("executor" + "-high", model="sonnet", effort="high",
                                       prompt="Do it.\nVerdict file: .improve/engine/v-structure-verdict.md\n"))
        self.assertIn("is not a review type", reason)
        # (f) a project definition whose `## Return` has the verdict file rule
        local = self.proj / ".claude" / "agents" / "local-review.md"
        local.parent.mkdir(parents=True)
        local.write_text("---\nname: local-review\ndescription: test\nmodel: opus\neffort: high\n---\n\nReview.\n\n"
                         "## Return\n\n- With a line `Verdict file: <path>`, write the verdict to that file.\n",
                         encoding="utf-8")
        self.assertIsNone(self.passed(self.call("local-review", model="opus", effort="high",
                                                prompt="Review it.\nVerdict file: .improve/engine/w-structure-verdict.md\n")))


class SealGateTests(Case):
    """closepre D1: an `Order file:` order in an area folder of records_root (`<records_root>/<area>/<name>-order.md`)
    goes ahead only with its seal (`<improve_root>/state/dispatch-seal/<name>.json`), looked for after the
    `## dispatch-check` commands where they are set; an order elsewhere, or one whose records_root does not resolve,
    is not judged."""

    def setUp(self):
        super().setUp()
        (self.proj / ".claude").mkdir()
        self.layer = self.proj / ".claude" / "devenv.local.md"
        self.layer.write_text("## paths\nrecords_root: .improve\n", encoding="utf-8")
        self.area = self.proj / ".improve" / "engine"
        self.area.mkdir(parents=True)
        self.seals = self.proj / ".improve" / "state" / "dispatch-seal"

    @staticmethod
    def write(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("order\n", encoding="utf-8")
        return path

    def with_order(self, *paths):
        prompt = "Do the work.\n" + "".join(f"Order file: {p}\n" for p in paths)
        return self.call("pinned-agent", model="opus", effort="xhigh", prompt=prompt)

    def sealed(self, name):
        self.seals.mkdir(parents=True, exist_ok=True)
        (self.seals / f"{name}.json").write_text("{}\n", encoding="utf-8")

    def test_an_area_order_without_its_seal_is_denied_and_passes_once_sealed(self):
        order = self.write(self.area / "x-order.md")
        reason = self.denied(self.with_order(order))
        for needle in (f"{order} has no seal", str(self.seals / "x.json"), f"dispatch order {order}",
                       "`--dry-run` writes no seal"):
            self.assertIn(needle, reason)
        # a fork and a relative path are judged the same
        self.assertIn("has no seal", self.denied(self.call("fork", prompt=f"{FORK_PROMPT}\nOrder file: {order}\n")))
        self.assertIn("has no seal", self.denied(self.with_order(".improve/engine/x-order.md")))
        self.sealed("x")
        self.assertIsNone(self.passed(self.with_order(order)))
        # of two orders, one without its seal refuses the call
        other = self.write(self.area / "y-order.md")
        self.assertIn(f"{other} has no seal", self.denied(self.with_order(order, other)))

    def test_a_call_without_an_order_in_an_area_folder_is_not_judged(self):
        self.assertIsNone(self.passed(self.call("pinned-agent", model="opus", effort="xhigh", prompt="Do the work.\n")))
        for path in (self.proj / ".improve" / "x-order.md", self.area / "sub" / "x-order.md",
                     self.tmp / "orders" / "x-order.md", self.area / "x.md"):
            with self.subTest(path=path):
                self.assertIsNone(self.passed(self.with_order(self.write(path))))
        # outside a git repository nothing is judged
        outside = self.tmp / "outside"
        data = self.with_order(self.write(outside / ".improve" / "engine" / "x-order.md"))
        data["cwd"] = str(outside)
        self.assertIsNone(self.passed(data))

    def test_the_default_records_root_and_a_records_root_that_does_not_resolve(self):
        # without `## paths` records_root is .claude/reports: an order there is judged, one under .improve is not
        self.layer.unlink()
        self.assertIsNone(self.passed(self.with_order(self.write(self.area / "x-order.md"))))
        reports = self.write(self.proj / ".claude" / "reports" / "engine" / "x-order.md")
        self.assertIn(f"{reports} has no seal", self.denied(self.with_order(reports)))
        # a records_root that does not resolve: not judged
        self.layer.write_text("## paths\nrecords_root: /abs\n", encoding="utf-8")
        dc = load_hook().load_sibling("dispatch_check")
        with self.assertRaisesRegex(dc.Stop, "records_root does not resolve"):
            dc.Order(reports, self.tmp)
        self.assertIsNone(self.passed(self.with_order(reports)))
        self.assertIsNone(self.passed(self.with_order(self.area / "x-order.md")))

    def test_the_seal_is_looked_for_after_the_dispatch_check_commands(self):
        order = self.write(self.area / "x-order.md")
        programs = {"fail": "import sys\nprint('order: check says no'); sys.exit(6)\n",
                    "pass": "print('order: PASS x')\n",
                    "seal": f"import pathlib\nfolder = pathlib.Path({str(self.seals)!r})\n"
                            f"folder.mkdir(parents=True, exist_ok=True)\n(folder / 'x.json').write_text('{{}}')\n"}
        for name, body in programs.items():
            (self.tmp / f"{name}.py").write_text(body, encoding="utf-8")

        def configure(name):
            self.layer.write_text(f"## paths\nrecords_root: .improve\n\n## dispatch-check\n"
                                  f"command: {sys.executable} {self.tmp / (name + '.py')}\n", encoding="utf-8")

        configure("fail")
        reason = self.denied(self.with_order(order))
        self.assertIn("check says no", reason)
        self.assertNotIn("has no seal", reason)
        configure("pass")
        self.assertIn("has no seal", self.denied(self.with_order(order)))
        configure("seal")  # a check that seals, as `dispatch order` does
        self.assertIsNone(self.passed(self.with_order(order)))
        self.assertTrue((self.seals / "x.json").is_file())

    def test_an_order_check_module_that_cannot_be_loaded_is_not_passed_over(self):
        module = load_hook()
        real = module.load_sibling

        def load(name):
            if name == "dispatch_check":
                raise ImportError("dispatch_check cannot load")
            return real(name)

        module.load_sibling = load
        with mock.patch.dict(os.environ, {"HOME": str(self.tmp / "home"), "USERPROFILE": str(self.tmp / "home")}):
            with self.assertRaisesRegex(ImportError, "dispatch_check cannot load"):  # main() refuses what raises
                module.decide(self.with_order(self.write(self.area / "x-order.md")), self.root)
            self.assertIsNone(module.decide(self.with_order(), self.root))  # no `Order file:` line: not loaded

    def test_an_area_order_named_through_a_link_is_judged_at_its_real_place(self):
        # u2b T1 (closepre L2): the `Order file:` value itself passes through a link to the repository folder, while
        # the order sits in an area folder; the area folder is compared after the link is followed
        self.write(self.area / "x-order.md")
        link = self.tmp / "link"
        link.symlink_to(self.proj, target_is_directory=True)
        through = link / ".improve" / "engine" / "x-order.md"
        self.assertNotEqual(through, through.resolve())
        reason = self.denied(self.with_order(through))
        self.assertIn(f"{through} has no seal", reason)
        self.sealed("x")
        self.assertIsNone(self.passed(self.with_order(through)))


class OrderValueTests(Case):
    """u2b G1, judged since ordfile by the file the value names (OrderFileTests): an `Order file:` value that holds
    `-order.md` (any case) with quotes or text around the path names no order file and is refused before any other
    check of the order line; a value without `-order.md` is left to the other rules."""

    def setUp(self):
        super().setUp()
        self.orders = self.tmp / "orders"
        self.orders.mkdir()
        self.path = self.orders / "x-order.md"
        self.path.write_text("order\n", encoding="utf-8")

    def with_lines(self, *values, kind="pinned-agent"):
        prompt = "Do the work.\n" + "".join(f"Order file: {v}\n" for v in values)
        if kind == "fork":
            return self.call("fork", prompt=f"{FORK_PROMPT}\n{prompt}")
        return self.call(kind, model="opus", effort="xhigh", prompt=prompt)

    def test_a_value_with_quotes_or_text_around_the_path_is_refused(self):
        p = self.path
        for value in (f'"{p}"', f"'{p}'", f"{p} (sealed)", f"{p}.", f"`{p}` and the memo", f"see {p}",
                      f"{p} {self.orders / 'y-order.md'}", f'"{str(p)[:-len("order.md")]}ORDER.md"', f'"{p}',
                      f"{self.orders}/'x'-order.md"):
            with self.subTest(value=value):
                reason = self.denied(self.with_lines(value))
                self.assertIn("[devenv] Denied: ", reason)
                self.assertIn(f"`Order file: {value.strip('`')}`", reason)
                self.assertIn("one path that ends in `-order.md`", reason)
                self.assertIn("of an order file on disk", reason)  # ordfile M4: was "no quotes, spaces or text"
                self.assertNotIn("absolute path only", reason)
        # every line is judged: a good line does not carry a bad one, and a fork is judged the same
        self.assertIn("one path that ends in", self.denied(self.with_lines(p, f'"{p}"')))
        self.assertIn("one path that ends in", self.denied(self.with_lines(f"{p} (sealed)", kind="fork")))

    def test_a_value_that_is_one_path_or_names_no_order_is_left_as_it_was(self):
        p = self.path
        # ordfile: each value names a file that is there, the capitals one named so on disk while it is asked
        caps = Path(str(p)[:-len("order.md")] + "ORDER.md")
        for path in (self.tmp / "home" / "x-order.md", self.proj / "orders" / "x-order.md"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("order\n", encoding="utf-8")
        for value in (str(p), f"`{p}`", f"  {p}  ", str(p)[:-len("order.md")] + "ORDER.md", "~/x-order.md",
                      "orders/x-order.md", '"orders/good.md"', "good.md (draft)"):
            with self.subTest(value=value):
                if value == str(caps):
                    p.replace(caps)
                try:
                    self.assertIsNone(self.passed(self.with_lines(value)))
                finally:
                    if value == str(caps):
                        caps.replace(p)
        self.assertIsNone(self.passed(self.call("pinned-agent", model="opus", effort="xhigh",
                                                prompt=f"Do the work.\n- Order file: `{p}`\n")))

    def test_the_value_is_judged_before_the_order_checks(self):
        # a `## dispatch-check` command that refuses everything, and a subagent's call: the value is judged first
        (self.tmp / "no.py").write_text("import sys\nprint('order: check says no'); sys.exit(6)\n", encoding="utf-8")
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude" / "devenv.local.md").write_text(
            f"## dispatch-check\ncommand: {sys.executable} {self.tmp / 'no.py'}\n", encoding="utf-8")
        reason = self.denied(self.with_lines(f'"{self.path}"'))
        self.assertIn("one path that ends in", reason)
        self.assertNotIn("check says no", reason)
        data = self.with_lines(f"{self.path} (sealed)")
        data.update(agent_id="a1", agent_type="general-purpose")
        reason = self.denied(data)
        self.assertIn("one path that ends in", reason)
        self.assertNotIn("subagent", reason)
        self.assertIn("check says no", self.denied(self.with_lines(self.path)))


class OrderFileTests(Case):
    """ordfile (user decision a, 2026-12-02): an `Order file:` value that holds `-order.md` is judged by the file it
    names: a regular file that is there and can be read (a link followed), whose every name on its resolved path is an
    entry of its folder's listing written the same way, or the one entry equal to it once both are NFC. A folder that
    cannot be listed for lack of permission is not compared; any other listing error refuses. Every such line is
    judged, before the structure gate, the seal check and the `## dispatch-check` commands."""

    def setUp(self):
        super().setUp()
        (self.proj / ".claude").mkdir()
        self.layer = self.proj / ".claude" / "devenv.local.md"
        self.layer.write_text("## paths\nrecords_root: .improve\n", encoding="utf-8")
        self.area = self.proj / ".improve" / "engine"
        self.area.mkdir(parents=True)
        self.order = self.write(self.area / "x-order.md")  # an area order without its seal
        self.outside = self.write(self.tmp / "orders" / "y-order.md")  # an order no seal is looked for

    @staticmethod
    def write(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("order\n", encoding="utf-8")
        return path

    def with_lines(self, *values, cwd=None):
        data = self.call("pinned-agent", model="opus", effort="xhigh",
                         prompt="Do the work.\n" + "".join(f"Order file: {v}\n" for v in values))
        if cwd is not None:
            data["cwd"] = str(cwd)
        return data

    def refused(self, data):
        reason = self.denied(data)
        self.assertIn("one path that ends in `-order.md`", reason)
        self.assertNotIn("has no seal", reason)
        return reason

    def decide_listing(self, listing, data):
        """decide in this process with os.listdir answering `listing` (folder: names, or an error to raise) for the
        folders it names: the permissionDecision, or None."""
        module = load_hook()
        real = os.listdir

        def fake(folder="."):
            got = listing.get(Path(folder))
            if isinstance(got, Exception):
                raise got
            return list(got) if got is not None else real(folder)

        with mock.patch.dict(os.environ, {"HOME": str(self.tmp / "home"), "USERPROFILE": str(self.tmp / "home")}), \
                mock.patch.object(module.os, "listdir", fake):
            out = module.decide(data, self.root)
        return ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision")

    def test_text_stuck_to_the_front_of_the_path_is_refused_and_does_not_pass_the_seal_check_over(self):
        self.assertIn("has no seal", self.denied(self.with_lines(self.order)))
        for value in (f"see:{self.order}", f"“{self.order}", f"＂{self.order}", f"​{self.order}"):
            with self.subTest(value=value):
                reason = self.refused(self.with_lines(value))
                self.assertIn(f"`Order file: {value}`", reason)

    def test_a_value_that_names_no_order_file_is_refused(self):
        folder = self.write(self.tmp / "d-order.md" / "inside.md").parent
        unreadable = self.write(self.tmp / "orders" / "u-order.md")
        for value in (self.area / "gone-order.md", self.tmp / "nowhere" / "x-order.md", "gone-order.md", folder,
                      f"{self.outside}.bak"):
            with self.subTest(value=value):
                self.assertIn("no order file is there", self.refused(self.with_lines(value)))
        self.write(Path(f"{self.outside}.bak"))
        self.refused(self.with_lines(f"{self.outside}.bak"))
        # a link is followed to a regular file
        link = self.tmp / "l-order.md"
        link.symlink_to(self.write(self.tmp / "notes.md"))
        self.assertIsNone(self.passed(self.with_lines(link)))
        unreadable.chmod(0)
        self.addCleanup(unreadable.chmod, 0o644)
        if os.access(unreadable, os.R_OK):
            self.skipTest("this user reads a file without read permission")
        self.refused(self.with_lines(unreadable))

    def test_a_name_in_another_case_than_on_disk_is_refused(self):
        # any file system: the listing (os.listdir) is what the name is compared with
        name = self.outside.name
        for entries, decision in (([name], None), ([name.upper()], "deny"), ([name.replace("y", "Y")], "deny"),
                                  ([], "deny")):
            with self.subTest(entries=entries):
                self.assertEqual(decision, self.decide_listing({self.outside.parent: entries},
                                                               self.with_lines(self.outside)))
        self.assertEqual("deny", self.decide_listing({self.tmp: ["ORDERS"]}, self.with_lines(self.outside)))
        if not (self.area / "X-ORDER.MD").exists():
            self.skipTest("a case-sensitive file system: no other case names the same file")
        for value in (self.area / "x-ORDER.md", self.area / "X-order.md", self.proj / ".IMPROVE" / "engine" /
                      "x-order.md", ".improve/Engine/x-order.md"):
            with self.subTest(value=value):
                self.refused(self.with_lines(value))

    def test_a_name_stored_in_another_unicode_form_is_compared_after_nfc(self):
        composed = self.write(self.tmp / "orders" / "ệ-order.md")
        one, other = "ệ-order.md", "ệ-order.md"  # both are ệ-order.md once NFC
        for entries, decision in (([composed.name], None), ([one], None), ([one, other], "deny"),
                                  ([one, composed.name.upper()], None)):
            with self.subTest(entries=entries):
                self.assertEqual(decision, self.decide_listing({composed.parent: entries},
                                                               self.with_lines(composed)))
        # on a file system that keeps the decomposed name and finds it by the composed one
        stored = self.write(self.tmp / unicodedata.normalize("NFD", "café") / "z-order.md")
        typed = self.tmp / "café" / "z-order.md"
        if not typed.is_file() or unicodedata.normalize("NFD", "café") not in os.listdir(self.tmp):
            self.skipTest("this file system does not keep a decomposed name apart from its composed form")
        self.assertNotEqual(str(stored), str(typed))
        self.assertIsNone(self.passed(self.with_lines(typed)))

    def test_a_folder_that_cannot_be_listed(self):
        data = self.with_lines(self.outside)
        # no permission to list: that name is not compared (its file is there); another error refuses
        self.assertIsNone(self.decide_listing({self.outside.parent: PermissionError(13, "Permission denied")}, data))
        self.assertIsNone(self.decide_listing({self.tmp: PermissionError(13, "Permission denied")}, data))
        self.assertEqual("deny", self.decide_listing({self.outside.parent: OSError(5, "Input/output error")}, data))
        locked = self.write(self.tmp / "locked" / "k-order.md").parent
        locked.chmod(0o100)
        self.addCleanup(locked.chmod, 0o755)
        try:
            os.listdir(locked)
        except PermissionError:
            pass
        else:
            self.skipTest("this user lists a folder without read permission")
        self.assertIsNone(self.passed(self.with_lines(locked / "k-order.md")))

    def test_a_path_with_a_space_goes_on_to_the_seal_check(self):
        repo = self.tmp / "my repo"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        (repo / ".claude").mkdir()
        (repo / ".claude" / "devenv.local.md").write_text("## paths\nrecords_root: .improve\n", encoding="utf-8")
        order = self.write(repo / ".improve" / "engine" / "x-order.md")
        self.assertIn(f"{order} has no seal", self.denied(self.with_lines(order, cwd=repo)))
        self.assertIn(f"{order} has no seal", self.denied(self.with_lines(f"`{order}`", cwd=repo)))
        seals = repo / ".improve" / "state" / "dispatch-seal"
        seals.mkdir(parents=True)
        (seals / "x.json").write_text("{}\n", encoding="utf-8")
        self.assertIsNone(self.passed(self.with_lines(order, cwd=repo)))
        self.assertIsNone(self.passed(self.with_lines(self.write(self.tmp / "a dir" / "w-order.md"))))

    def test_every_line_is_judged_and_before_the_dispatch_check_commands(self):
        gone = self.tmp / "orders" / "gone-order.md"
        for values in ((self.outside, gone), (gone, self.outside)):
            with self.subTest(values=values):
                self.refused(self.with_lines(*values))
        (self.tmp / "no.py").write_text("import sys\nprint('order: check says no'); sys.exit(6)\n", encoding="utf-8")
        self.layer.write_text(f"## dispatch-check\ncommand: {sys.executable} {self.tmp / 'no.py'}\n", encoding="utf-8")
        self.assertNotIn("check says no", self.refused(self.with_lines(gone)))
        (self.tmp / "yes.py").write_text("print('order: PASS x')\n", encoding="utf-8")
        self.layer.write_text(f"## dispatch-check\ncommand: {sys.executable} {self.tmp / 'yes.py'}\n", encoding="utf-8")
        self.assertIsNone(self.passed(self.with_lines(self.write(self.tmp / "a dir" / "w-order.md"))))


class CallLengthNoteTests(Case):
    """calltext: a call the gate lets through whose prompt names an order file and is over 800 characters goes ahead
    with one `additionalContext` line that gives the length and the limit, only where lean mode is on, for the main
    thread and for a type rules 1 to 3b judge. The note never changes the decision, the lane record or a reserved
    round."""

    NOTE = ("[devenv] This call's prompt is {} characters and this gate let the call through. The order file holds the "
            "task, so 800 are enough: the file lines, the lines the agent type asks for, and what the order does not "
            "say. Keep the next call with an order file within 800.")

    def setUp(self):
        super().setUp()
        self.order = self.tmp / "orders" / "y-order.md"  # outside a repository: no seal is looked for
        self.order.parent.mkdir()
        self.order.write_text("order\n", encoding="utf-8")
        self.line = f"Order file: {self.order}\n"

    @staticmethod
    def sized(head, size, fill="x"):
        """`head` and a last line of `fill` that makes the prompt `size` characters long."""
        assert len(head) < size, (len(head), size)
        return head + fill * (size - len(head))

    def long(self, size=5000, head=None, fill="x", kind="pinned-agent", **fields):
        """An Agent call that passes, with a prompt of `size` characters that starts with `head` (the order line)."""
        fields = {"model": "opus", "effort": "xhigh", **fields}
        return self.call(kind, prompt=self.sized(self.line if head is None else head, size, fill), **fields)

    def noted(self, data, size):
        self.assertEqual({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                 "additionalContext": self.NOTE.format(size)}}, self.run_hook(data))

    def lean(self, *off, **more):
        """The lean state file with the projects `off` turned off."""
        self.lean_text(json.dumps({"on": False, "projects": {str(p): {"on": False} for p in off}, **more}))

    def lean_text(self, text):
        (self.root / "state" / load_hook().load_sibling("devenv_state").LEAN_NAME).write_text(text, encoding="utf-8")

    def user(self, text):
        (self.root / "devenv.local.md").write_text(text, encoding="utf-8")

    def test_a_call_over_the_limit_goes_ahead_with_the_note_each_time(self):
        self.assertLessEqual(len(self.NOTE.format(10 ** 6)), 300)
        for _ in range(2):  # the same session: no marker silences the second one
            self.noted(self.long(801), 801)
        self.noted(self.long(801, fill="가"), 801)  # characters, not bytes
        self.noted(self.long(801, tool="Task"), 801)
        self.noted(self.long(801, head=f"Work.\n- Order file: `{self.order}`\n"), 801)
        self.assertIsNone(self.run_hook(self.long(800)))
        self.assertIsNone(self.run_hook(self.long(800, fill="가")))

    def test_calls_the_note_is_not_for(self):
        verdict = "Verdict file: work/a-verdict.md\n"
        for label, data in (
                ("no order line", self.long(head="Work.\n")), ("no value", self.long(head="Order file:\n")),
                ("blank value", self.long(head="Order file: ` `\n")), ("only a verdict", self.long(head=verdict)),
                ("words, not a line", self.long(head=f"See the Order file: {self.order}\n")),
                ("a subagent's call", self.long(agent_id="a1")),
                ("fork", self.long(head=FORK_PROMPT + "\n" + self.line, kind="fork")),
                ("statusline-setup", self.long(kind="statusline-setup"))):
            with self.subTest(label=label):
                self.assertIsNone(self.run_hook(data))
        message = self.long()
        message.update(tool_name="SendMessage", tool_input={"to": "x", "message": self.sized(self.line, 5000),
                                                            "prompt": self.sized(self.line, 5000)})
        self.assertIsNone(self.run_hook(message))

    def test_no_note_where_lean_mode_or_the_gate_is_off(self):
        self.lean(self.proj)
        self.assertIsNone(self.run_hook(self.long()))
        self.lean(self.tmp / "elsewhere")
        self.noted(self.long(), 5000)
        # on again for this session only
        self.lean(self.proj, sessions={self.long()["session_id"]: {"on": True, "project": str(self.proj)}})
        self.noted(self.long(), 5000)
        self.chosen([], True)
        self.assertIsNone(self.run_hook(self.long()))
        self.chosen()
        self.user(f"## project-off\n{self.proj}: agent-gate\n")
        self.assertEqual(["systemMessage"], list(self.run_hook(self.long())))
        self.assertIsNone(self.run_hook(self.long()))

    def test_a_refused_call_keeps_its_reason_and_gets_no_note(self):
        failing = self.tmp / "no.py"
        failing.write_text("import sys\nprint('order: check says no'); sys.exit(6)\n", encoding="utf-8")
        self.user(f"## dispatch-check\ncommand: {sys.executable} {failing}\n")
        for label, fields, needle in (("no model", {"model": ""}, "`model`"), ("pins", {"effort": "low"}, "pins"),
                                      ("order check", {}, "check says no")):
            with self.subTest(label=label):
                short, long = self.run_hook(self.long(400, **fields)), self.run_hook(self.long(**fields))
                self.assertEqual(short, long)
                self.assertEqual("deny", long["hookSpecificOutput"]["permissionDecision"])
                self.assertNotIn("additionalContext", long["hookSpecificOutput"])
                self.assertIn(needle, long["hookSpecificOutput"]["permissionDecisionReason"])

    def test_the_note_comes_after_the_grade_warning_and_holds_no_word_of_the_prompt(self):
        warning = load_hook().GRADE_WARNINGS[0]
        passing = self.tmp / "yes.py"
        passing.write_text(f"print({warning!r})\n", encoding="utf-8")
        self.user(f"## dispatch-check\ncommand: {sys.executable} {passing}\n")
        out = self.run_hook(self.long(head="Zebra first.\n" + self.line))
        text = out["hookSpecificOutput"]["additionalContext"]
        self.assertEqual([warning, self.NOTE.format(5000)], text.split("\n"))
        self.assertNotIn("permissionDecision", out["hookSpecificOutput"])
        for word in ("Zebra", str(self.order), self.order.name):
            self.assertNotIn(word, text)

    def test_after_ten_other_lines_the_note_is_left_out(self):
        lines = [f"grade: proposed ③ ({n} code paths) · header ③" for n in range(2, 12)]
        passing = self.tmp / "ten.py"
        passing.write_text(f"print({chr(10).join(lines)!r})\n", encoding="utf-8")
        self.user(f"## dispatch-check\ncommand: {sys.executable} {passing}\n")
        self.assertEqual(lines, self.run_hook(self.long())["hookSpecificOutput"]["additionalContext"].split("\n"))

    def test_a_lean_state_that_cannot_be_judged_never_refuses_the_call(self):
        self.lean_text("{broken")
        self.noted(self.long(), 5000)
        copy = self.tmp / "copy"
        for name in ("scripts", "baseline"):
            shutil.copytree(ROOT / name, copy / name, ignore=shutil.ignore_patterns("__pycache__"))
        with (copy / "scripts" / "devenv_state.py").open("a", encoding="utf-8") as fh:
            fh.write("\n\ndef lean_status(*args, **kwargs):\n    raise RuntimeError('broken lean')\n")
        with mock.patch.dict(globals(), HOOK=copy / "scripts" / "hook_agent.py"):
            self.assertIsNone(self.run_hook(self.long()))

    def test_a_call_with_the_note_is_recorded_and_reserves_its_round(self):
        self.user("## review-rounds\nrounds: 3\n")
        (self.proj / "work").mkdir()
        head = self.line + "Verdict file: work/a-verdict.md\n"
        self.noted(self.long(801, head=head, name="look-opus-xhigh"), 801)
        state = self.proj / ".improve" / "state"
        lines = (state / "lane-units.tsv").read_text(encoding="utf-8").splitlines()
        self.assertEqual(1, len(lines), lines)
        cells = lines[0].split("\t")
        self.assertEqual(["look-opus-xhigh", f"order={self.order}", f"verdict={self.proj / 'work' / 'a-verdict.md'}"],
                         [cells[0], *cells[2:]])
        running = (state / "review-running.tsv").read_text(encoding="utf-8").splitlines()[1:]
        self.assertEqual(["a"], [ln.split("\t")[0] for ln in running])


if __name__ == "__main__":
    unittest.main()
