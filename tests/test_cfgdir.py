"""CLAUDE_CONFIG_DIR for the handoff scripts: the session transcript and the subagent transcripts are looked up in
<CLAUDE_CONFIG_DIR>/projects first, and in ~/.claude/projects only when that finds none (never both).

Every test uses a temporary HOME and sets or clears CLAUDE_CONFIG_DIR itself; the real ~/.claude and the real
configuration folder are never read or written. `transcript_copies` keeps its old meaning unless `config_first=True`
is passed (review_exempt.py still looks in ~/.claude only).
"""
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SID = "00000000-0000-4000-8000-0000000000c1"
AGENT = "a1b2c3"


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CfgDirCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.cfg = self.tmp / "cfg"
        self.cfg.mkdir()
        self.default = self.home / ".claude"

    def env(self, cfg=None):
        """HOME is the temporary home; CLAUDE_CONFIG_DIR is `cfg`, or cleared when None."""
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        if cfg is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = str(cfg)

    def put(self, base, key="proj-a", sid=SID):
        path = Path(base) / "projects" / key / f"{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"type": "user"}) + "\n", encoding="utf-8")
        return path

    def put_agent(self, base, session="s1", key="proj-a", agent=AGENT, stop="end_turn", age_min=None, shallow=False):
        """A subagent transcript; `shallow` puts it at projects/<key>/subagents/ (no session folder); `age_min` sets
        its modification time that many minutes back."""
        folder = Path(base) / "projects" / key
        path = (folder if shallow else folder / session) / "subagents" / f"agent-{agent}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        rec = {"type": "assistant", "message": {"role": "assistant", "stop_reason": stop, "content": []}}
        path.write_text(json.dumps(rec) + "\n", encoding="utf-8")
        if age_min is not None:
            when = time.time() - age_min * 60 - 5
            os.utime(path, (when, when))
        return path

    def checker(self):
        return load(SCRIPTS / "check_handoff.py", "check_handoff_cfgdir")

    def state(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return load(SCRIPTS / "handoff_state.py", "handoff_state_cfgdir")


class FindTranscriptTests(CfgDirCase):
    def test_T1_without_the_variable_only_the_default_folder_is_read(self):
        self.env()
        mod = self.checker()
        self.assertIsNone(mod.find_transcript(SID))
        want = self.put(self.default)
        self.assertEqual(want, mod.find_transcript(SID))
        self.assertEqual([want], mod.transcript_copies(SID))
        self.assertEqual([want], mod.transcript_copies(SID, config_first=True))

    def test_T2_a_transcript_only_in_the_config_folder_is_found(self):
        self.env(self.cfg)
        want = self.put(self.cfg)
        mod = self.checker()
        self.assertEqual(want, mod.find_transcript(SID))
        self.assertEqual([want], mod.transcript_copies(SID, config_first=True))

    def test_T2b_the_default_folder_is_the_fallback_when_the_config_folder_has_none(self):
        self.env(self.cfg)
        want = self.put(self.default)
        mod = self.checker()
        self.assertEqual(want, mod.find_transcript(SID))
        self.assertEqual([want], mod.transcript_copies(SID, config_first=True))

    def test_T3_the_two_folders_are_never_merged(self):
        self.env(self.cfg)
        mine, other = self.put(self.cfg), self.put(self.default)
        mod = self.checker()
        self.assertEqual(mine, mod.find_transcript(SID))
        self.assertEqual([mine], mod.transcript_copies(SID, config_first=True), "one copy, not two")
        self.assertEqual([other], mod.transcript_copies(SID), "the default keeps the old meaning: ~/.claude only")

    def test_T3b_two_copies_inside_the_config_folder_are_two(self):
        self.env(self.cfg)
        self.put(self.cfg, key="proj-a")
        self.put(self.cfg, key="proj-b")
        self.assertEqual(2, len(self.checker().transcript_copies(SID, config_first=True)))

    def test_T3c_home_argument_keeps_its_meaning(self):
        self.env(self.cfg)
        other_home = self.tmp / "other"
        want = self.put(other_home / ".claude")
        self.assertEqual([want], self.checker().transcript_copies(SID, other_home))

    def test_T4_a_missing_folder_or_an_empty_value_means_the_default_folder(self):
        for value in (str(self.tmp / "nope"), ""):
            with self.subTest(value=value):
                self.env(self.cfg)
                os.environ["CLAUDE_CONFIG_DIR"] = value
                mod = self.checker()
                want = self.put(self.default)
                self.assertEqual(want, mod.find_transcript(SID))
                want.unlink()

    def test_T4b_a_tilde_value_is_expanded(self):
        self.env(self.cfg)
        os.environ["CLAUDE_CONFIG_DIR"] = "~/moved"
        want = self.put(self.home / "moved")
        self.assertEqual(want, self.checker().find_transcript(SID))

    def test_T4c_a_file_is_not_a_config_folder(self):
        afile = self.tmp / "afile"
        afile.write_text("x", encoding="utf-8")
        self.env(afile)
        want = self.put(self.default)
        self.assertEqual(want, self.checker().find_transcript(SID))

    def test_T4d_the_variable_is_read_at_every_call(self):
        self.env()
        mod = self.checker()
        self.assertIsNone(mod.find_transcript(SID))
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.cfg)
        want = self.put(self.cfg)
        self.assertEqual(want, mod.find_transcript(SID))

    def test_T4e_the_variable_naming_the_default_folder_searches_once(self):
        self.env(self.default)
        want = self.put(self.default)
        mod = self.checker()
        self.assertEqual([want], mod.transcript_copies(SID, config_first=True))
        self.assertEqual(want, mod.find_transcript(SID))


class SubagentTests(CfgDirCase):
    ITEM = {"name": f"worker ({AGENT})", "result": "none"}

    def test_T5_a_subagent_copy_only_in_the_config_folder_is_not_lost(self):
        self.env(self.cfg)
        self.put_agent(self.cfg)
        self.assertEqual("returned (end_turn)", self.state().subagent_state(self.ITEM))

    def test_T5b_without_the_variable_a_copy_in_the_default_folder_is_read_as_before(self):
        self.env()
        self.put_agent(self.default)
        self.assertEqual("returned (end_turn)", self.state().subagent_state(self.ITEM))

    def test_T5c_the_default_folder_is_the_fallback_and_the_two_are_not_merged(self):
        self.env(self.cfg)
        self.put_agent(self.default)
        mod = self.state()
        self.assertEqual("returned (end_turn)", mod.subagent_state(self.ITEM), "fallback when the config folder has none")
        self.put_agent(self.cfg, stop="tool_use")
        self.assertTrue(mod.subagent_state(self.ITEM).startswith("running?"), "the config folder's copy decides alone")

    def test_T5d_no_copy_anywhere_is_lost(self):
        self.env(self.cfg)
        self.assertEqual("lost (no transcript)", self.state().subagent_state(self.ITEM))

    def test_T8_the_state_script_prints_the_transcript_of_the_config_folder(self):
        want = self.put(self.cfg)
        env = {k: v for k, v in os.environ.items() if k not in ("HANDOFF_CHECKER", "HANDOFF_CALLER")}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), CLAUDE_CONFIG_DIR=str(self.cfg),
                   CLAUDE_CODE_SESSION_ID=SID, HANDOFF_LOG="off", PYTHONIOENCODING="utf-8")
        work = self.tmp / "work"
        work.mkdir()
        proc = subprocess.run([sys.executable, str(SCRIPTS / "handoff_state.py"), str(work)], cwd=self.tmp, env=env,
                              capture_output=True, text=True, encoding="utf-8")
        self.assertIn(f"transcript: {want}", proc.stdout, (proc.stdout + proc.stderr)[-1500:])


class SameRuleTests(CfgDirCase):
    def test_T7_both_files_give_the_same_claude_home(self):
        checker, state = self.checker(), self.state()
        file_ = self.tmp / "afile"
        file_.write_text("x", encoding="utf-8")
        cases = [None, "", "   ", str(self.cfg), str(self.tmp / "nope"), "~/moved", str(self.default), str(file_)]
        (self.home / "moved").mkdir()
        self.default.mkdir()
        for value in cases:
            with self.subTest(value=value):
                self.env(value)
                self.assertEqual(checker.claude_home(), state.claude_home())
        self.env(self.cfg)
        self.assertEqual(self.cfg, checker.claude_home())
        self.env()
        self.assertEqual(self.default, checker.claude_home())


class SubagentEdgeTests(CfgDirCase):
    """Pass 1: what the subagent lookup must keep (never join the two folders, both layouts, no cached value)."""
    ITEM = {"name": f"worker ({AGENT})", "result": "none"}

    def test_P1_the_two_folders_are_not_joined_even_when_the_default_copy_is_newer(self):
        self.env(self.cfg)
        self.put_agent(self.cfg, stop="tool_use", age_min=120)
        self.put_agent(self.default, stop="end_turn", age_min=0)
        self.assertEqual("lost (stale 120m)", self.state().subagent_state(self.ITEM))

    def test_P2_a_copy_without_a_session_folder_is_found_in_the_config_folder(self):
        self.env(self.cfg)
        self.put_agent(self.cfg, shallow=True)
        self.assertEqual("returned (end_turn)", self.state().subagent_state(self.ITEM))

    def test_P3_changing_the_variable_between_two_calls_changes_the_verdict(self):
        other = self.tmp / "cfg2"
        other.mkdir()
        self.env(self.cfg)
        self.put_agent(self.cfg, stop="end_turn")
        self.put_agent(other, stop="tool_use", age_min=0)
        mod = self.state()
        self.assertEqual("returned (end_turn)", mod.subagent_state(self.ITEM))
        os.environ["CLAUDE_CONFIG_DIR"] = str(other)
        self.assertTrue(mod.subagent_state(self.ITEM).startswith("running?"), "the new value is read")


def handoff_lines():
    return (ROOT / "tests" / "fixtures" / "check" / "valid.md").read_text(encoding="utf-8").split("\n")


class GateTests(CfgDirCase):
    """Pass 1: the two handoff gates count and read the transcript of the configuration folder."""
    LATER = "one more thing after the handoff"

    def put_real(self, base, key="proj-a"):
        """A transcript whose /handoff input is followed by a user message and a Write."""
        def rec(**kw):
            return dict({"timestamp": "2026-11-12T13:40:00.000Z", "cwd": "/work/p", "sessionId": SID}, **kw)
        lines = [
            rec(type="user", timestamp="2026-11-12T13:38:00.000Z", origin={"kind": "human"},
                message={"role": "user", "content": "do the work"}),
            rec(type="assistant", timestamp="2026-11-12T13:39:00.000Z", message={"role": "assistant", "content": [
                {"type": "tool_use", "id": "t1", "name": "Skill", "input": {"skill": "devenv:handoff"}}]}),
            rec(type="user", origin={"kind": "human"}, message={"role": "user", "content": self.LATER}),
            rec(type="assistant", message={"role": "assistant", "content": [
                {"type": "tool_use", "id": "t2", "name": "Write",
                 "input": {"file_path": "/work/p/app.py", "content": "x"}}]}),
            rec(type="user", message={"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t2", "content": "ok"}]}, toolUseResult={"type": "create"}),
        ]
        path = Path(base) / "projects" / key / f"{SID}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in lines), encoding="utf-8")
        return path

    def test_G1_two_copies_in_the_config_folder_stop_both_gates(self):
        self.env(self.cfg)
        self.put(self.cfg, key="proj-a")
        self.put(self.cfg, key="proj-b")
        mod = self.checker()
        gates = mod.handoff_gates(SID, handoff_lines())
        self.assertEqual((mod.COPIES_REASON, mod.COPIES_REASON), (gates["msg_reason"], gates["review_reason"]))
        items, reason = mod.work_after_handoff(SID, self.tmp / "h.md", handoff_lines())
        self.assertEqual(([], mod.COPIES_REASON), (items, reason))

    def test_G2_one_config_copy_is_judged_whatever_the_default_folder_holds(self):
        self.env(self.cfg)
        self.put_real(self.cfg)
        self.put(self.default, key="proj-x")
        self.put(self.default, key="proj-y")
        mod = self.checker()
        gates = mod.handoff_gates(SID, handoff_lines())
        self.assertNotEqual(mod.COPIES_REASON, gates["msg_reason"])
        self.assertIn(self.LATER, [msg for msg, _ in gates["after"]], gates)
        items, reason = mod.work_after_handoff(SID, self.tmp / "h.md", handoff_lines())
        self.assertIsNone(reason)
        self.assertEqual(["write"], [kind for kind, _, _ in items], items)


class FolderChoiceTests(CfgDirCase):
    """Pass 1: how the folder is chosen and how the copies are counted."""

    def test_P4_find_and_copies_choose_the_same_folder(self):
        self.env(self.cfg)
        (self.cfg / "projects" / "proj-a" / f"{SID}.jsonl").mkdir(parents=True)  # a folder named like a transcript
        want = self.put(self.default)
        mod = self.checker()
        self.assertEqual(want, mod.find_transcript(SID))
        self.assertEqual([want], mod.transcript_copies(SID, config_first=True))

    def test_P5_a_relative_value_gives_an_absolute_folder(self):
        (self.tmp / "relcfg").mkdir()
        old = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, old)
        self.env("relcfg")
        for mod in (self.checker(), self.state()):
            with self.subTest(mod=mod.__name__):
                self.assertTrue(mod.claude_home().is_absolute(), mod.claude_home())
                self.assertEqual(Path(os.getcwd()) / "relcfg", mod.claude_home())
        want = self.put(self.tmp / "relcfg")
        self.assertTrue(self.checker().find_transcript(SID).is_absolute())
        self.assertEqual(want.resolve(), self.checker().find_transcript(SID).resolve())

    def test_P6_with_a_home_and_no_usable_variable_only_that_home_is_read(self):
        other = self.tmp / "other"
        self.env()
        self.put(self.default)  # the process's own home must not be read
        want = self.put(other / ".claude")
        mod = self.checker()
        self.assertEqual([want], mod.transcript_copies(SID, other, config_first=True))
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.cfg)
        self.assertEqual([want], mod.transcript_copies(SID, other, config_first=True), "none in cfg: the home's")
        mine = self.put(self.cfg)
        self.assertEqual([mine], mod.transcript_copies(SID, other, config_first=True), "cfg first")

    def test_P7_one_transcript_seen_through_a_link_is_one_copy(self):
        self.env(self.cfg)
        first = self.put(self.cfg, key="proj-a")
        link_dir = self.cfg / "projects" / "proj-b"
        link_dir.symlink_to(first.parent, target_is_directory=True)
        mod = self.checker()
        self.assertEqual(1, len(mod.transcript_copies(SID, config_first=True)))
        link_dir.unlink()
        (self.cfg / "projects" / "proj-c").mkdir()
        (self.cfg / "projects" / "proj-c" / f"{SID}.jsonl").symlink_to(first)
        self.assertEqual(1, len(mod.transcript_copies(SID, config_first=True)))

    def test_P8_distinct_copies_and_the_old_default_count_as_before(self):
        self.env(self.cfg)
        self.put(self.cfg, key="proj-a")
        self.put(self.cfg, key="proj-b")
        mod = self.checker()
        self.assertEqual(2, len(mod.transcript_copies(SID, config_first=True)))
        first = self.put(self.default, key="proj-a")
        (self.default / "projects" / "proj-b").symlink_to(first.parent, target_is_directory=True)
        self.assertEqual(2, len(mod.transcript_copies(SID)), "the default call does not deduplicate")


if __name__ == "__main__":
    unittest.main()
