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
from unittest import mock
import subprocess
import sys
import tempfile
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
        handler = next(h for g in hooks if g.get("matcher") == "Agent|Task" for h in g["hooks"])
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


if __name__ == "__main__":
    unittest.main()
