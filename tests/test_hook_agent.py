"""Tests for scripts/hook_agent.py (PreToolUse on Agent, older name Task): model and effort on every subagent
call, and the values a definition pins.

The hook runs with `--root <tmp>` standing in for ~/.claude (baseline state, user agents, install record) and HOME
pointed at a temporary folder, so the real home is never read. The group that installs the tier definitions is
read from the shipped manifest, so no tier name is written here.
"""
import importlib.util
import json
import os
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

    def run_hook(self, data=None, raw=None):
        env = dict(os.environ, HOME=str(self.tmp / "home"), USERPROFILE=str(self.tmp / "home"))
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
        self.assertIsNone(self.passed(self.call("fork")))
        self.assertIsNone(self.passed(self.call("fork", effort="high")))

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
                self.assertIsNone(self.passed(self.call(kind)))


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
        (self.proj / ".claude" / "agents" / "notes.md").write_text(f"---\nname: {self.tier}\n---\n", encoding="utf-8")
        out = self.run_hook(self.call(self.tier, model="haiku", effort="low"))
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("model opus", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIn("hides the definition the baseline placed", out["systemMessage"])
        out = self.passed(self.call(self.tier, model="opus", effort="xhigh"))
        self.assertIn("hides the definition the baseline placed", out["systemMessage"])

    def test_a_name_is_judged_on_the_placed_pins(self):
        (self.proj / ".claude" / "agents").mkdir(parents=True)
        (self.proj / ".claude" / "agents" / "notes.md").write_text(f"---\nname: {self.tier}\n---\n", encoding="utf-8")
        self.passed(self.call(self.tier, model="opus", effort="xhigh", name="w-opus-xhigh"))
        self.denied(self.call(self.tier, model="opus", effort="xhigh", name="w-haiku-low"))

    def test_a_user_duplicate_in_a_subfolder_is_judged_on_the_placed_pins(self):
        self.agent(self.tier, "inherit", None, folder=self.root / "agents" / "a")
        self.denied(self.call(self.tier, model="haiku", effort="low"))

    def test_the_placed_file_itself_is_the_reference(self):
        self.agent(self.tier, "sonnet", "high")  # changed by hand: the guard stops tool calls from doing this
        self.assertIsNone(self.passed(self.call(self.tier, model="sonnet", effort="high")))
        self.denied(self.call(self.tier, model="opus", effort="xhigh"))

    def test_a_malformed_state_is_a_warning_not_a_silent_off(self):
        for state in ({"consent": "true", "groups": [GROUP]}, {"consent": True, "groups": GROUP},
                      {"consent": True, "groups": [1]}):
            with self.subTest(state):
                (self.root / "state" / "devenv-baseline.json").write_text(json.dumps(state), encoding="utf-8")
                out = self.passed(self.call("general-purpose"))
                self.assertIn("Agent gate skipped", out["systemMessage"])


class ScopeTests(Case):
    def test_off_unless_the_group_is_chosen_with_consent(self):
        for groups, consent in (([], True), ([GROUP], False), (["other"], True)):
            with self.subTest(groups=groups, consent=consent):
                self.chosen(groups, consent)
                self.assertIsNone(self.passed(self.call("general-purpose")))
                self.assertIsNone(self.passed(self.call(model="haiku", effort="low")))
        (self.root / "state" / "devenv-baseline.json").unlink()
        self.assertIsNone(self.passed(self.call("general-purpose")), "no baseline set up: silent")

    def test_unreadable_state_or_definition_passes_with_one_warning(self):
        (self.root / "state" / "devenv-baseline.json").write_text("{nope", encoding="utf-8")
        out = self.passed(self.call("general-purpose"))
        self.assertIn("[devenv] Agent gate skipped", out["systemMessage"])
        self.chosen()
        (self.root / "agents" / "pinned-agent.md").write_text("---\nbroken\n---\n", encoding="utf-8")
        out = self.passed(self.call(model="haiku", effort="low"))
        self.assertIn("[devenv] Agent gate skipped", out["systemMessage"])
        self.assertEqual(1, len(out["systemMessage"].splitlines()))

    def test_bad_input_passes_with_a_warning(self):
        out = self.run_hook(raw="{not json")
        self.assertIn("Agent gate skipped", out["systemMessage"])
        data = self.call()
        data["tool_input"] = "x"
        self.assertIn("Agent gate skipped", self.run_hook(data)["systemMessage"])


class ProjectOffTests(Case):
    """`## project-off` in the user layer (under --root) turns the gate off for one repository."""

    def user(self, text):
        (self.root / "devenv.local.md").write_text(text, encoding="utf-8")

    def test_the_gate_off_for_this_repository_passes_and_other_entries_do_not(self):
        bad = self.call("pinned-agent", model="haiku", effort="low")
        self.denied(bad)
        self.user(f"## project-off\n{self.proj}: agent-gate\n")
        self.assertIsNone(self.run_hook(bad))
        self.user(f"## project-off\n{self.proj}: lane-check\n")
        self.denied(bad)
        self.user(f"## project-off\n{self.tmp / 'elsewhere'}: agent-gate\n")
        self.denied(bad)

    def test_the_project_layer_section_is_not_applied(self):
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude" / "devenv.local.md").write_text(f"## project-off\n{self.proj}: agent-gate\n",
                                                                encoding="utf-8")
        self.denied(self.call("pinned-agent", model="haiku", effort="low"))


if __name__ == "__main__":
    unittest.main()
