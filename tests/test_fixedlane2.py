"""Lanes without a name: the lane ledger finds the session in a moved configuration folder and pairs a lane by its
meta description (two or more lanes of one description, after the row, are ambiguous), and a project's `## naming`
line `description: required` holds an Agent call without a name to the naming rule through its description.

The ledger reads the session folder from `projects/` of CLAUDE_CONFIG_DIR first and from ~/.claude/projects only when
that holds none (never both); the stop's count of main transcripts follows the same rule. The Agent gate reads the
project layer's `## naming`; the user layer's `description:` line and an unknown value warn and are not applied.

Every run uses a temporary HOME and a temporary CLAUDE_CONFIG_DIR; this machine's own value never reaches a test.
"""
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_hook_agent as tha
import test_hook_read as thr
import test_lane_ledger as tl
from test_lane_ledger import SID, iso

ROOT = Path(__file__).resolve().parent.parent
VAR = "CLAUDE_CONFIG_DIR"
A, B, C = "a1111111111111111", "a2222222222222222", "a3333333333333333"
AMBIGUOUS = "is ambiguous: 2 lanes share that description; name the agent id"


def no_config_dir(case):
    """Takes CLAUDE_CONFIG_DIR out of the environment for the test (restored after it)."""
    patcher = mock.patch.dict(os.environ)
    patcher.start()
    case.addCleanup(patcher.stop)
    os.environ.pop(VAR, None)


# --- the lane ledger (T6) ------------------------------------------------------------------------------------------
class LedgerCase(tl.CliCase):
    """The session lives in <cfg>/projects; ~/.claude/projects holds none of it unless a test puts it there. The base
    takes this machine's CLAUDE_CONFIG_DIR out of the environment and restores it after the test."""

    task_stop = tl.StoppedLaneTests.task_stop

    def setUp(self):
        super().setUp()
        self.cfg = self.tmp / "cfg"
        self.home_project = self.project
        shutil.rmtree(self.home_project)
        self.project = self.cfg / "projects" / "-proj"
        self.transcript = self.project / f"{SID}.jsonl"
        self.subagents = self.project / SID / "subagents"
        self.subagents.mkdir(parents=True)
        self.transcript.write_text("", encoding="utf-8")
        os.environ[VAR] = str(self.cfg)

    def fresh(self):
        self.setUp()

    def row(self, name, ago=600):
        """A waiting row whose only blocker never holds, so the row shows in `check` until a lane takes it."""
        self.add(name, {"kind": "none"}, ago=ago)

    def put_lane(self, folder, agent_id, description, finished=None, started=None):
        """A lane in another session folder (meta and a transcript with its prompt record)."""
        folder.mkdir(parents=True, exist_ok=True)
        meta = {"agentType": "worker", "description": description, "requestShape": "background", "spawnDepth": 1}
        if finished is not None:
            meta["finished"] = finished
        start = self.now - 60 if started is None else started
        (folder / f"agent-{agent_id}.jsonl").write_text(json.dumps(
            {"type": "user", "isSidechain": True, "timestamp": iso(start), "message": {"role": "user",
                                                                                      "content": "Work."}}) + "\n",
            encoding="utf-8")
        (folder / f"agent-{agent_id}.meta.json").write_text(json.dumps(meta), encoding="utf-8")

    def home_session(self, *names):
        """Main transcripts of this session under ~/.claude/projects, one per project folder name."""
        for name in names:
            path = self.home / ".claude" / "projects" / name / f"{SID}.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")
        return self.home / ".claude" / "projects" / names[0] / SID / "subagents"


class ConfigFolderTests(LedgerCase):
    def test_a_lane_is_paired_by_its_description_in_the_configuration_folder(self):
        self.row("fix-x")
        self.lane(A, description="fix-x", started=self.now - 60)
        proc = self.cli("check")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("check ok (0 waiting rows hold)", proc.stdout)
        self.lane(A, description="fix-x", started=self.now - 60, finished=True)
        proc = self.cli("done", "fix-x")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn(f"lanes: done fix-x ({A})", proc.stdout)

    def test_the_two_folders_are_never_joined(self):
        self.lane(A, description="only-cfg", finished=True)
        self.put_lane(self.home_session("-proj"), B, "only-home", finished=True)
        proc = self.cli("done", "only-home")
        self.assertEqual(5, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("no lane named 'only-home'", proc.stderr)
        proc = self.cli("done", "only-cfg")
        self.assertEqual(0, proc.returncode, proc.stderr)

    def test_without_the_variable_or_a_folder_or_a_hit_there_home_is_read(self):  # regression: passes before too
        for value in (None, "file", "empty"):
            with self.subTest(value=value):
                self.fresh()
                shutil.rmtree(self.project)
                self.put_lane(self.home_session("-proj"), B, "in-home", finished=True)
                if value is None:
                    os.environ.pop(VAR)
                elif value == "file":
                    os.environ[VAR] = str(self.tmp / "a-file")
                    (self.tmp / "a-file").write_text("", encoding="utf-8")
                else:
                    (self.cfg / "projects").mkdir(parents=True, exist_ok=True)
                proc = self.cli("done", "in-home")
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertIn(f"lanes: done in-home ({B})", proc.stdout)


class AmbiguityTests(LedgerCase):
    def test_two_lanes_of_the_row_description_after_the_row_are_ambiguous_whatever_their_state(self):
        # (A state, A age, B state, B age): B started later; in the last two A returns (or will) after B did
        for a_done, a_age, b_done, b_age in ((None, 0, None, 0), (None, 0, True, 50), (True, 10, True, 100)):
            with self.subTest(a=a_done, b=b_done):
                self.fresh()
                self.row("fix-x")
                self.lane(A, description="fix-x", started=self.now - 300, finished=a_done, age=a_age)
                self.lane(B, description="fix-x", started=self.now - 120, finished=b_done, age=b_age)
                proc = self.cli("check")
                self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
                line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("lanes: waiting row fix-x:")),
                            "")
                self.assertIn("ambiguous", line, proc.stdout)
                for needle in (A, B, "defer fix-x --blocker lane --evidence <agent id>", "done <agent id>",
                               "drop fix-x --note"):
                    self.assertIn(needle, line)

    def test_a_lane_of_that_description_from_before_the_row_makes_no_ambiguity(self):
        self.lane(C, description="fix-x", started=self.now - 3 * 3600)
        self.row("fix-x")
        self.lane(A, description="fix-x", started=self.now - 60)
        proc = self.cli("check")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("check ok (0 waiting rows hold)", proc.stdout)
        self.assertNotIn("ambiguous", proc.stdout + proc.stderr)

    def test_done_and_pending_by_a_shared_description_are_refused(self):
        self.lane(A, description="fix-x", started=self.now - 300, finished=True)
        self.lane(B, description="fix-x", started=self.now - 120, finished=True)
        for args in (("done", "fix-x"), ("pending", "fix-x", "--note", "woken later")):
            with self.subTest(args[0]):
                proc = self.cli(*args)
                self.assertNotEqual(0, proc.returncode, proc.stdout)
                self.assertIn(f"lanes: 'fix-x' {AMBIGUOUS}", proc.stderr)
                self.assertEqual([], self.lines())
        proc = self.cli("done", A)
        self.assertEqual(0, proc.returncode, proc.stderr)

    def test_a_lane_blocker_naming_a_shared_description_does_not_hold(self):
        self.lane(A, description="fix-x", started=self.now - 300)
        self.lane(B, description="fix-x", started=self.now - 120)
        proc = self.cli("add", "next", "--blocker", "lane", "--evidence", "fix-x")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("ambiguous", proc.stderr)
        self.assertIn("name the agent id", proc.stderr)
        proc = self.cli("add", "next", "--blocker", "lane", "--evidence", A)
        self.assertEqual(0, proc.returncode, proc.stderr)


class StopProofCopyTests(LedgerCase):
    def test_two_main_transcripts_in_the_configuration_folder_are_not_trusted(self):
        other = self.project.parent / "-elsewhere" / f"{SID}.jsonl"
        other.parent.mkdir(parents=True)
        other.write_text("", encoding="utf-8")
        os.utime(other, (self.now - 3600, self.now - 3600))
        self.lane(A, description="fix-x", started=self.now - 300)
        self.task_stop(self.now - 100, A)
        proc = self.cli("done", A, "--stopped", "--note", "plan changed")
        self.assertEqual(5, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("this session has 2 main transcripts", proc.stderr)

    def test_two_copies_only_under_home_leave_the_one_in_the_configuration_folder_trusted(self):
        self.home_session("-a", "-b")
        self.lane(A, description="fix-x", started=self.now - 300)
        self.task_stop(self.now - 100, A)
        proc = self.cli("done", A, "--stopped", "--note", "plan changed")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(f"({A}) as stopped: plan changed", proc.stdout)


# --- the Agent gate (T3, T4, T5, T7) -------------------------------------------------------------------------------
class GateCase(tha.Case):  # its base takes CLAUDE_CONFIG_DIR out of the environment
    def layer(self, path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    def project_naming(self, body="description: required\n"):
        self.layer(self.proj / ".claude" / "devenv.local.md", "# rules\n\n## naming\n" + body)

    def user_naming(self, body="description: required\n"):
        self.layer(self.root / "devenv.local.md", "# rules\n\n## naming\n" + body)

    def pinned(self, description, **extra):
        return self.call("pinned-agent", model="opus", effort="xhigh", description=description, **extra)


BAD = ("look around", "look-haiku-low", "look-opus-high", "look-sonnet-xhigh", "Look-Opus-Xhigh", "look-opus", "",
       "   ")


class RequiredTests(GateCase):
    def test_t3_a_description_off_the_rule_is_refused_where_the_project_requires_it(self):
        self.project_naming()
        for description in BAD:
            with self.subTest(description=description):
                reason = self.denied(self.pinned(description))
                self.assertIn("description", reason)
                self.assertIn("`name`", reason)
                self.assertIn("<task>-<model>-<effort>", reason)
        data = self.pinned("x")
        data["tool_input"].pop("description")
        self.assertIn("description", self.denied(data))
        self.assertIsNone(self.passed(self.pinned("look-opus-xhigh")))
        self.assertIsNone(self.passed(self.call("full-id", model="opus", effort="high", description="x-opus-high")))
        self.denied(self.call("full-id", model="opus", effort="high", description="x-claude-high"))

    def test_t3_the_same_calls_pass_without_the_line(self):  # control: passes before too
        for body in (None, "Names are short task words.\n", "pattern: anything\n"):
            with self.subTest(body=body):
                if body is not None:
                    self.project_naming(body)
                for description in BAD:
                    self.assertIsNone(self.passed(self.pinned(description)))

    def test_t4_types_without_both_pins_and_force_without_a_model_are_not_held(self):
        self.project_naming()
        for kind, model, effort in (("model-only", "sonnet", "low"), ("inherits", "haiku", "medium"),
                                    ("general-purpose", "opus", "low"), ("no-such-type", "opus", "high")):
            with self.subTest(kind=kind):
                self.assertIsNone(self.passed(self.call(kind, model=model, effort=effort, description="look around")))
        out = self.run_hook(self.call("pinned-agent", effort="xhigh", description="look around"),
                            CLAUDE_CODE_SUBAGENT_MODEL_FORCE="1")
        self.assertIsNone(out)

    def test_t4_force_with_a_model_holds_the_description_to_that_model(self):
        self.project_naming()
        force = {"CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1", "CLAUDE_CODE_SUBAGENT_MODEL": "haiku"}
        for description in ("w-opus-xhigh", "look around"):
            with self.subTest(description=description):
                out = self.run_hook(self.call("pinned-agent", effort="xhigh", description=description), **force)
                self.assertEqual("deny", ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision"), out)
        self.assertIsNone(self.run_hook(self.call("pinned-agent", effort="xhigh", description="w-haiku-xhigh"),
                                        **force))

    def test_t5_a_call_with_a_name_is_judged_as_before(self):  # regression: passes before too
        self.project_naming()
        self.assertIsNone(self.passed(self.pinned("look around", name="look-opus-xhigh")))
        reason = self.denied(self.pinned("look-opus-xhigh", name="look-haiku-low"))
        self.assertIn("the name `look-haiku-low`", reason)
        reason = self.denied(self.call("model-only", model="sonnet", effort="low", description="d", name="t-sonnet-low"))
        self.assertIn("pins no model and effort", reason)


class WarningTests(GateCase):
    def warnings(self, out):
        return [ln for ln in ((out or {}).get("systemMessage") or "").splitlines() if ln.startswith("WARNING:")]

    def test_t7_the_user_layer_line_warns_and_is_not_applied(self):
        self.user_naming()
        out = self.passed(self.pinned("look around"))
        self.assertEqual(1, len(self.warnings(out)), out)
        self.assertIn("naming", self.warnings(out)[0])

    def test_t7_an_unknown_value_warns_and_is_not_applied(self):
        self.project_naming("description: always\n")
        out = self.passed(self.pinned("look around"))
        self.assertEqual(1, len(self.warnings(out)), out)
        self.assertIn("always", self.warnings(out)[0])

    def test_t7_prose_lines_give_no_warning(self):  # control: passes before too
        self.project_naming("Names are short task words.\n- use the ticket number first\n")
        self.user_naming("Names are short task words.\n")
        self.assertIsNone(self.passed(self.pinned("look around")))


class PointsTests(unittest.TestCase):
    def setUp(self):
        no_config_dir(self)

    def test_points_shows_the_required_line_and_the_gate_reads_the_point(self):
        spec = importlib.util.spec_from_file_location("rules_layer_for_fixedlane2", ROOT / "scripts" / "rules_layer.py")
        rl = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rl)
        self.assertIn("Agent gate", rl.READ_BY["naming"][0])
        with tempfile.TemporaryDirectory() as tmp:
            repo, home = Path(tmp) / "repo", Path(tmp) / "home"
            home.mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            (repo / ".claude").mkdir()
            (repo / ".claude" / "devenv.local.md").write_text("## naming\ndescription: required\n", encoding="utf-8")
            rows = {row[0]: row for row in rl.points(repo, home)[0]}
            self.assertEqual("description required (project)", rows["naming"][1])
            (repo / ".claude" / "devenv.local.md").write_text("## naming\none line\n", encoding="utf-8")
            rows = {row[0]: row for row in rl.points(repo, home)[0]}
            self.assertEqual("set (1 line)", rows["naming"][1])


# --- fixedlane-u2f: the findings of the verdicts on fixedlane-u2 -----------------------------------------------------
class BusyRecordTests(LedgerCase):  # cross review H1
    def test_a_busy_blocker_naming_a_session_record_of_the_configuration_folder_does_not_hold(self):
        for n, record in enumerate((self.transcript, self.lane(A, description="fix-x"))):
            with self.subTest(record=record.name):
                proc = self.cli("add", f"wait-{n}", "--blocker", "busy", "--evidence", str(record))
                self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("are session records, not a runner log", proc.stderr)
        log = self.tmp / "run.log"
        log.write_text("running\n", encoding="utf-8")
        proc = self.cli("add", "wait-run", "--blocker", "busy", "--evidence", str(log))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)


class AgentIdFirstTests(LedgerCase):  # cross review H2
    def test_an_agent_id_names_its_lane_before_a_description_equal_to_it(self):
        self.lane(A, description="first", started=self.now - 300, finished=True)
        self.lane(B, description=A, started=self.now - 120)  # running, its description is A's agent id
        proc = self.cli("add", "next", "--blocker", "lane", "--evidence", A)
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(f"lane: {A} is returned", proc.stderr)
        proc = self.cli("pending", A, "--note", "woken later")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(f"lanes: pending first ({A})", proc.stdout)
        proc = self.cli("done", A)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(f"lanes: done first ({A})", proc.stdout)


class StopTranscriptRootTests(LedgerCase):  # cross review H3
    line = f'lane-close: done {A} --stopped --note "plan changed"'

    def stop(self, last):
        payload = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.repo),
                   "last_assistant_message": last, "background_tasks": []}
        return self.ll.stop_verdict(payload, root=self.root, home=self.home, settings=self.settings, now=self.now)

    def in_home(self, *names, transcript=None):
        """The stop's session in ~/.claude/projects (one main transcript per folder name), the configuration folder
        keeping its own copy; `transcript` replaces the main transcript's file name."""
        self.home_session(*names)
        self.transcript = self.home / ".claude" / "projects" / names[0] / (transcript or f"{SID}.jsonl")
        self.transcript.write_text("", encoding="utf-8")
        self.subagents = self.transcript.with_suffix("") / "subagents"
        self.subagents.mkdir(parents=True)

    def woken_and_stopped(self):
        self.lane(A, name="worker", teammate=True, started=self.now - 300,
                  records=[self.end_turn(self.now - 200), self.wake(self.now - 40)])
        self.main_records(self.user_input(self.now - 60))
        self.task_stop(self.now - 30, "worker")

    def events(self):
        return [ev for ev, _ in self.ll.read_events(self.ledger())]

    def test_copies_are_counted_beside_the_stop_transcript(self):
        with self.subTest("two copies under home, the stop reading one of them"):
            self.in_home("-a", "-b")
            self.woken_and_stopped()
            out = self.stop(self.line)
            blocks = [b for b in out["block"] if b.startswith("close line not applied (")]
            self.assertEqual(1, len(blocks), out["block"])
            self.assertIn("2 main transcripts", blocks[0])
            self.assertEqual([], self.events())
        with self.subTest("a stop transcript that is not the session's main transcript in its folder"):
            self.fresh()
            self.in_home("-a", transcript="other.jsonl")
            self.woken_and_stopped()
            out = self.stop(self.line)
            self.assertEqual(1, len([b for b in out["block"] if b.startswith("close line not applied (")]),
                             out["block"])
            self.assertEqual([], self.events())

    def test_the_one_copy_beside_the_stop_transcript_is_trusted(self):  # control: passes before too
        self.in_home("-a")
        self.woken_and_stopped()
        out = self.stop(self.line)
        self.assertEqual([], out["block"])
        self.assertEqual(1, len(self.events()))


class EntryKindTests(LedgerCase):  # cross review H4
    def test_a_folder_named_as_a_transcript_or_a_file_named_subagents_is_no_session(self):
        for bogus in ("folder", "file"):
            with self.subTest(bogus):
                self.fresh()
                shutil.rmtree(self.project)
                if bogus == "folder":
                    (self.cfg / "projects" / "-x" / f"{SID}.jsonl").mkdir(parents=True)
                else:
                    entry = self.cfg / "projects" / "-x" / SID / "subagents"
                    entry.parent.mkdir(parents=True)
                    entry.write_text("", encoding="utf-8")
                self.put_lane(self.home_session("-proj"), B, "in-home", finished=True)
                proc = self.cli("done", "in-home")
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn(f"lanes: done in-home ({B})", proc.stdout)

    def test_a_folder_named_as_a_transcript_is_no_copy(self):
        (self.project.parent / "-y" / f"{SID}.jsonl").mkdir(parents=True)
        self.lane(A, description="fix-x", started=self.now - 300)
        self.task_stop(self.now - 100, A)
        proc = self.cli("done", A, "--stopped", "--note", "plan changed")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)


class UnreadableNamingTests(GateCase):  # cross review H5, second judgment M1
    def broken(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"# rules\n\n## naming\ndescription: required\n\xff\xfe\n")

    def warnings(self, out):
        return [ln for ln in ((out or {}).get("systemMessage") or "").splitlines() if ln.startswith("WARNING:")]

    def test_a_call_the_naming_line_cannot_change_reads_no_rules_file(self):
        self.broken(self.proj / ".claude" / "devenv.local.md")
        self.broken(self.root / "devenv.local.md")
        self.assertIsNone(self.passed(self.pinned("look around", name="look-opus-xhigh")))
        self.assertIsNone(self.passed(self.call("model-only", model="sonnet", effort="low", description="look around")))
        self.assertIsNone(self.run_hook(self.call("pinned-agent", effort="xhigh", description="look around"),
                                        CLAUDE_CODE_SUBAGENT_MODEL_FORCE="1"))

    def test_an_unreadable_project_layer_refuses_a_call_it_could_hold_and_names_the_file(self):
        path = self.proj / ".claude" / "devenv.local.md"
        self.broken(path)
        reason = self.denied(self.pinned("look around"))
        for needle in (str(path), "UnicodeDecodeError", "`name`"):
            self.assertIn(needle, reason)
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            path.write_text("# rules\n", encoding="utf-8")
            path.chmod(0)
            self.addCleanup(path.chmod, 0o644)
            reason = self.denied(self.pinned("look around"))
            self.assertIn(str(path), reason)
            self.assertIn("PermissionError", reason)

    def test_an_unreadable_user_layer_warns_and_refuses_nothing(self):
        path = self.root / "devenv.local.md"
        path.write_bytes(b"# rules\n\n## project-off\n\xff\n")
        out = self.passed(self.pinned("look around"))
        self.assertEqual(1, len(self.warnings(out)), out)
        self.assertIn(str(path), self.warnings(out)[0])
        self.assertIsNone(self.passed(self.pinned("look around", name="look-opus-xhigh")))  # not read at all
        self.project_naming()
        self.assertIn("description", self.denied(self.pinned("look around")))


class SameFileTests(GateCase):  # cross review H6
    def warnings(self, out):
        return [ln for ln in ((out or {}).get("systemMessage") or "").splitlines() if ln.startswith("WARNING:")]

    def test_the_user_file_is_never_the_project_layer(self):
        for form in ("the same path", "a link"):
            with self.subTest(form):
                home = self.tmp / form.replace(" ", "-")
                home.mkdir()
                if form == "a link":
                    (home / ".claude").symlink_to(self.root, target_is_directory=True)
                else:
                    shutil.copytree(self.root, home / ".claude")
                    self.root = home / ".claude"
                self.user_naming()
                data = self.pinned("look around")
                data["cwd"] = str(home)
                out = self.passed(data)
                self.assertEqual(1, len(self.warnings(out)), out)
                self.assertIn("only the project layer sets it", self.warnings(out)[0])


class WaitingRowEvidenceTests(LedgerCase):  # review M, second judgment M2
    def test_a_lane_blocker_naming_a_waiting_row_follows_the_row_whatever_lanes_share_its_name(self):
        self.lane(A, description="review-u2", started=self.now - 3000, finished=True)
        self.lane(B, description="review-u2", started=self.now - 2000, finished=True)
        self.add("review-u2", {"kind": "declared", "evidence": "waits for the other review to land"}, ago=60)
        proc = self.cli("add", "merge-u2", "--blocker", "lane", "--evidence", "review-u2")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.add("review-u2", {"kind": "none"}, ago=30, op="defer")
        proc = self.cli("add", "merge-u3", "--blocker", "lane", "--evidence", "review-u2")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("waiting row review-u2 does not hold", proc.stderr)
        self.assertNotIn("ambiguous", proc.stderr)


class WakeByDescriptionTests(LedgerCase):  # cross review H7
    def send(self, to, ago):
        self.main_records({"type": "assistant", "timestamp": iso(self.now - ago), "message": {"content": [
            {"type": "tool_use", "id": "s1", "name": "SendMessage", "input": {"to": to, "message": "more"}}]}})

    def returned(self):
        self.lane(A, description="fix-x", finished=True, started=self.now - 300,
                  records=[self.end_turn(self.now - 200, "answer a")])
        self.lane(B, description="fix-x", finished=True, started=self.now - 250,
                  records=[self.end_turn(self.now - 100, "answer b")])

    def test_a_message_to_a_shared_description_wakes_neither_lane(self):
        self.returned()
        self.send("fix-x", 50)
        for aid, text in ((A, "answer a"), (B, "answer b")):
            with self.subTest(aid):
                proc = self.cli("return", aid)
                self.assertEqual((0, text + "\n"), (proc.returncode, proc.stdout), proc.stderr)

    def test_a_message_to_an_agent_id_wakes_that_lane(self):  # control
        self.returned()
        self.send(B, 50)
        proc = self.cli("return", B)
        self.assertEqual(5, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("not back yet", proc.stderr)
        proc = self.cli("return", A)
        self.assertEqual((0, "answer a\n"), (proc.returncode, proc.stdout), proc.stderr)


class DiagnosticTests(LedgerCase):  # cross review M1, M2, M3; review L1, L3
    def test_the_ambiguity_line_of_done_and_pending_is_one_line(self):
        self.lane(A, description="fix\nx", started=self.now - 300, finished=True)
        self.lane(B, description="fix\nx", started=self.now - 120, finished=True)
        for args in (("done", "fix\nx"), ("pending", "fix\nx", "--note", "woken later")):
            with self.subTest(args[0]):
                proc = self.cli(*args)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertEqual(1, len(proc.stderr.splitlines()), proc.stderr)
                self.assertIn("'fix\\nx' is ambiguous", proc.stderr)
                self.assertIn(A, proc.stderr)
                self.assertIn(B, proc.stderr)

    def test_check_names_each_agent_id_for_returns_that_share_a_description(self):
        self.lane(A, description="fix-x", started=self.now - 300, finished=True)
        self.lane(B, description="fix-x", started=self.now - 120, finished=True)
        proc = self.cli("check")
        lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("lanes: returned lane")]
        self.assertEqual(2, len(lines), proc.stdout)
        for aid in (A, B):
            mine = [ln for ln in lines if f"lanes done {aid}" in ln]
            self.assertEqual(1, len(mine), lines)
            self.assertIn(f"lanes pending {aid} --note", mine[0])
        self.assertNotIn("lanes done fix-x", proc.stdout)

    def test_the_ways_out_of_an_ambiguous_row_run_as_written(self):
        self.row("fix auth")
        self.lane(A, description="fix auth", started=self.now - 300)
        self.lane(B, description="fix auth", started=self.now - 120, finished=True)
        proc = self.cli("check")
        line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("lanes: waiting row fix auth:")), "")
        cmd = f"{shlex.quote(sys.executable)} {shlex.quote(str(tl.SCRIPT.resolve()))}"
        for needle in (f"`{cmd} defer 'fix auth' --blocker lane --evidence <agent id>`", f"`{cmd} done <agent id>`",
                       f"`{cmd} drop 'fix auth' --note <why>`", "only while that lane runs"):
            self.assertIn(needle, line, proc.stdout)

    def test_return_of_an_ambiguous_row_says_so(self):
        self.row("fix-x")
        self.lane(A, description="fix-x", started=self.now - 300, finished=True)
        self.lane(B, description="fix-x", started=self.now - 120, finished=True)
        proc = self.cli("return", "fix-x")
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("ambiguous", proc.stderr)
        self.assertIn(A, proc.stderr)
        self.assertIn(B, proc.stderr)



# --- fixedlane-u2g: the findings of the verdicts on fixedlane-u2f ----------------------------------------------------
class JudgeableCallTests(GateCase):  # cross review H1 (not closed), second judgment M1
    def test_a_description_on_the_rule_passes_whatever_the_project_layer_holds(self):
        path = self.proj / ".claude" / "devenv.local.md"
        path.parent.mkdir(parents=True)
        for body in (b"# rules\n\n## notes\ncaf\xe9\n", b"# rules\n\n## naming\ndescription: required\n\xff\xfe\n"):
            with self.subTest(body=body):
                path.write_bytes(body)
                self.assertIsNone(self.passed(self.pinned("look-opus-xhigh")))
                self.assertIn(str(path), self.denied(self.pinned("look around")))


class UntokenModelTests(GateCase):  # second judgment M2
    def test_a_model_no_name_token_can_carry_is_not_held_by_the_description_line(self):
        self.project_naming()
        seen = self.root / "state" / "agent-naming-off" / self.call()["session_id"]  # its one warning is seen already
        seen.parent.mkdir(parents=True)  # (UntokenModelNoticeTests checks that warning)
        seen.write_text("", encoding="utf-8")
        force = {"CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1", "CLAUDE_CODE_SUBAGENT_MODEL": "opus[1m]"}
        for description in ("look around", "fix-auth-opus-xhigh"):
            with self.subTest(force=description):
                self.assertIsNone(self.run_hook(self.call("pinned-agent", effort="xhigh", description=description),
                                                **force))
        self.agent("bedrock-pinned", "us.anthropic.claude-opus-4-1-20250805-v1:0", "high")
        self.assertIsNone(self.passed(self.call("bedrock-pinned", model="opus", effort="high",
                                                description="look around")))
        self.assertIn("description", self.denied(self.pinned("look around")))  # a token model is still held


class CheckAdvisesIdTests(LedgerCase):  # cross review H2, review M
    def advised(self, proc):
        """{label: the targets of its `lanes done` and `lanes pending` advice} of each returned lane line."""
        out = {}
        for ln in proc.stdout.splitlines():
            if ln.startswith("lanes: returned lane ") and "not handled (" in ln:
                label = ln[len("lanes: returned lane "):ln.index(": not handled")]
                rest = ln[ln.index("not handled ("):]
                out[label] = {rest.split("lanes done ")[1].split()[0].rstrip(","),
                              rest.split("lanes pending ")[1].split()[0]}
        return out

    def test_check_advises_each_returned_lane_by_its_own_agent_id(self):
        self.lane(A, description="first", started=self.now - 300, finished=True)
        self.lane(B, description=A, started=self.now - 120, finished=True)  # B's description is A's agent id
        self.lane(C, name="bg", started=self.now - 100, finished=True)
        proc = self.cli("check")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual({"first": {A}, A: {B}, "bg": {C}}, self.advised(proc), proc.stdout)


class StopOneCopyTests(LedgerCase):  # cross review M1
    line, stop, in_home = StopTranscriptRootTests.line, StopTranscriptRootTests.stop, StopTranscriptRootTests.in_home
    woken_and_stopped, events = StopTranscriptRootTests.woken_and_stopped, StopTranscriptRootTests.events

    def test_two_copies_in_the_configuration_folder_leave_the_one_beside_the_stop_transcript_trusted(self):
        other = self.project.parent / "-elsewhere" / f"{SID}.jsonl"
        other.parent.mkdir(parents=True)
        other.write_text("", encoding="utf-8")
        self.in_home("-a")
        self.woken_and_stopped()
        out = self.stop(self.line)
        self.assertEqual([], out["block"])
        self.assertEqual(1, len(self.events()))


class FilesAmbiguityTests(LedgerCase):  # review L1
    def test_a_files_blocker_naming_a_shared_description_does_not_hold(self):
        self.lane(A, description="fix-x", started=self.now - 300)
        self.lane(B, description="fix-x", started=self.now - 120)
        proc = self.cli("add", "next", "--blocker", "files", "--evidence", "fix-x", "--files", "scripts/a.py")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        for needle in ("files: 'fix-x' is ambiguous", A, B):
            self.assertIn(needle, proc.stderr)


class WaitingRowIdsTests(LedgerCase):  # review L2
    def test_a_broken_waiting_row_names_the_lanes_of_its_description(self):
        self.lane(A, description="review-u2", started=self.now - 3000)
        self.lane(B, description="review-u2", started=self.now - 2000, finished=True)
        self.add("review-u2", {"kind": "none"}, ago=30)
        proc = self.cli("add", "merge-u2", "--blocker", "lane", "--evidence", "review-u2")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        line = next((ln for ln in proc.stderr.splitlines() if "waiting row review-u2 does not hold" in ln), "")
        self.assertIn(f"{A} running", line, proc.stderr)
        self.assertIn(f"{B} returned", line, proc.stderr)
        self.assertNotIn("ambiguous", proc.stderr)
        proc = self.cli("add", "merge-u3", "--blocker", "lane", "--evidence", A)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)


class DoneByIdFirstTests(LedgerCase):  # cross review round 3 H1
    def test_done_and_pending_take_the_lane_whose_agent_id_is_the_target_first(self):
        collisions = {"name": {"name": A}, "prefix": {"agent_id": f"a{A}-0123456789abcdef"},
                      "description": {"description": A}}
        for kind, other in collisions.items():
            with self.subTest(collision=kind):
                self.fresh()
                self.lane(A, description="first", started=self.now - 300, finished=True)
                b = other.get("agent_id", B)
                self.lane(b, name=other.get("name"), description=other.get("description", "second"),
                          started=self.now - 120, finished=True)
                proc = self.cli("pending", A, "--note", "woken later")
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn(f"lanes: pending first ({A})", proc.stdout)
                proc = self.cli("done", A)
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn(f"lanes: done first ({A})", proc.stdout)
                proc = self.cli("check")  # the other lane is still to handle, advised by its own agent id
                self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
                self.assertEqual([{b}], list(CheckAdvisesIdTests.advised(self, proc).values()), proc.stdout)


class EarlyWaitingRowIdsTests(LedgerCase):  # cross review round 3 M1
    def test_a_needs_blocker_on_a_waiting_row_names_the_lanes_of_its_description(self):
        self.lane(A, description="review-u2", started=self.now - 3000)
        self.lane(B, description="review-u2", started=self.now - 2000, finished=True)
        self.add("review-u2", {"kind": "none"}, ago=30)
        proc = self.cli("add", "merge-u2", "--blocker", "lane", "--evidence", "review-u2", "--needs", "scripts/a.py")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        line = next((ln for ln in proc.stderr.splitlines() if "review-u2 is a waiting row" in ln), "")
        self.assertIn(f"lanes with that description, by agent id: {A} running, {B} returned", line, proc.stderr)
        self.assertNotIn("ambiguous", proc.stderr)

    def test_a_cycle_through_a_waiting_row_names_the_lanes_of_its_description(self):
        self.lane(A, description="merge-u2", started=self.now - 3000)
        self.lane(B, description="merge-u2", started=self.now - 2000, finished=True)
        self.add("merge-u2", {"kind": "lane", "evidence": "review-u2"}, ago=30)
        self.add("review-u2", {"kind": "lane", "evidence": "merge-u2"}, ago=20)
        proc = self.cli("check")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("lanes: waiting row merge-u2:")), "")
        self.assertIn(f"cycle through merge-u2; lanes with that description, by agent id: {A} running, {B} returned",
                      line, proc.stdout)


class UntokenModelNoticeTests(GateCase):  # review M (fixedlane-u2g)
    FORCE = {"CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1", "CLAUDE_CODE_SUBAGENT_MODEL": "opus[1m]"}

    def warnings(self, out):
        return [ln for ln in ((out or {}).get("systemMessage") or "").splitlines() if ln.startswith("WARNING:")]

    def hook(self, data, **env):
        out = self.run_hook(data, **env)
        self.assertNotEqual("deny", ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision"), out)
        return out

    def test_the_required_line_left_out_for_a_model_without_a_name_token_warns_once_per_session(self):
        self.project_naming()
        call = self.call("pinned-agent", effort="xhigh", description="look around")
        found = self.warnings(self.hook(call, **self.FORCE))
        self.assertEqual(1, len(found), found)
        for needle in ("description: required", "'opus[1m]'", "name token", "opus"):
            self.assertIn(needle, found[0])
        self.assertEqual([], self.warnings(self.hook(call, **self.FORCE)))  # once per session
        self.assertEqual([], self.warnings(self.hook(self.call("pinned-agent", effort="xhigh",
                                                               description="w-opus-xhigh"), **self.FORCE)))
        other = dict(call, session_id="00000000-0000-4000-8000-0000000000c2")
        self.assertEqual(1, len(self.warnings(self.hook(other, **self.FORCE))))
        self.agent("bedrock-pinned", "us.anthropic.claude-opus-4-1-20250805-v1:0", "high")
        bedrock = dict(self.call("bedrock-pinned", model="opus", effort="high", description="look around"),
                       session_id="00000000-0000-4000-8000-0000000000c3")
        found = self.warnings(self.hook(bedrock))
        self.assertEqual(1, len(found), found)
        self.assertIn("'us.anthropic.claude-opus-4-1-20250805-v1:0'", found[0])

    def test_no_warning_without_the_line_or_for_a_model_with_a_name_token(self):  # control: passes before too
        call = self.call("pinned-agent", effort="xhigh", description="look around")
        self.assertEqual([], self.warnings(self.hook(call, **self.FORCE)))
        self.project_naming()
        self.assertEqual([], self.warnings(self.hook(self.pinned("look-opus-xhigh"))))
        broken = self.proj / ".claude" / "devenv.local.md"
        broken.write_bytes(b"# rules\n\n## naming\ndescription: required\n\xff\xfe\n")
        self.assertEqual([], self.warnings(self.hook(call, **self.FORCE)))  # unreadable: no notice, no refusal

    def test_a_call_refused_later_in_the_gate_leaves_the_warning_to_the_next_call(self):  # fix pass 1 (2)
        self.project_naming()
        path = self.agent("order-agent", "opus", "xhigh")
        good = path.read_text(encoding="utf-8")
        path.write_text(good.replace("effort: xhigh\n", "effort: xhigh\ndevenv-requires-order-line: Wrong\n"),
                        encoding="utf-8")
        call = self.call("order-agent", effort="xhigh", description="look around")
        out = self.run_hook(call, **self.FORCE)
        self.assertIn("cannot judge", ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecisionReason", ""))
        self.assertEqual([], self.warnings(out))
        path.write_text(good, encoding="utf-8")
        found = self.warnings(self.hook(call, **self.FORCE))  # the same session: the warning was never shown
        self.assertEqual(1, len(found), found)
        self.assertEqual([], self.warnings(self.hook(call, **self.FORCE)))


class MatchOrderTests(LedgerCase):  # fix pass 1 (1): an exact agent id first wherever the ledger names a lane
    def test_a_lane_blocker_by_agent_id_judges_that_lane_whatever_names_it_too(self):
        cases = (("name: A returned, the other running", True, {"name": A}, False, 6),
                 ("name: A running, the other returned", False, {"name": A}, True, 0),
                 ("prefix: A running, the other returned", False, {"agent_id": f"a{A}-0123456789abcdef"}, True, 0),
                 ("prefix: A returned, the other running", True, {"agent_id": f"a{A}-0123456789abcdef"}, False, 6))
        for label, a_done, other, b_done, code in cases:
            with self.subTest(label):
                self.fresh()
                self.lane(A, description="first", started=self.now - 300, finished=True if a_done else None)
                self.lane(other.get("agent_id", B), name=other.get("name"), description="second",
                          started=self.now - 120, finished=True if b_done else None)
                proc = self.cli("add", "merge-u2", "--blocker", "lane", "--evidence", A)
                self.assertEqual(code, proc.returncode, proc.stdout + proc.stderr)
                if code:
                    self.assertIn(f"lane: {A} is returned", proc.stderr)

    def test_a_message_to_an_agent_id_wakes_that_lane_whatever_names_it_too(self):
        self.lane(A, description="first", finished=True, started=self.now - 300,
                  records=[self.end_turn(self.now - 200, "answer a")])
        self.lane(B, name=A, description="second", finished=True, started=self.now - 250,
                  records=[self.end_turn(self.now - 100, "answer b")])
        WakeByDescriptionTests.send(self, A, 50)
        proc = self.cli("return", A)
        self.assertEqual(5, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("not back yet", proc.stderr)
        proc = self.cli("return", B)
        self.assertEqual((0, "answer b\n"), (proc.returncode, proc.stdout), proc.stderr)


class RowBindingOrderTests(LedgerCase):  # fix pass 2, cross review round 5 H1
    def lanes_after_a_row_named_like_an_agent_id(self):
        self.add(A, {"kind": "none"}, ago=600, eta=30)  # a waiting row whose name is an agent id
        self.lane(A, description="other", started=self.now - 120, finished=True)  # unrelated, that agent id
        self.lane(B, name=A, description="second", started=self.now - 60)  # running, the row's name

    def test_a_row_binds_to_the_lane_of_its_name_before_a_lane_of_that_agent_id(self):
        self.lanes_after_a_row_named_like_an_agent_id()
        self.assertEqual(B, self.ctx().bound[A]["agent_id"])
        proc = self.cli("done", A)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        proc = self.cli("table")
        line = next((ln for ln in proc.stdout.splitlines() if f"| {B} |" in ln), "")
        self.assertIn("| 30 min |", line, proc.stdout)  # the row is still there, on its own lane

    def test_done_by_that_agent_id_still_takes_the_lane_of_that_id(self):  # control: passes on 532cb3f too
        self.lanes_after_a_row_named_like_an_agent_id()
        proc = self.cli("done", A)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(f"({A})", proc.stdout)
        self.assertNotIn(B, proc.stdout)


class DepthIdsTests(LedgerCase):  # fix pass 1 (4), review L
    def test_a_chain_too_deep_names_the_lanes_of_the_row_it_stops_at(self):
        last = "r10"
        self.lane(A, description=last, started=self.now - 3000)
        self.lane(B, description=last, started=self.now - 2000, finished=True)
        for n in range(10):
            self.add(f"r{n}", {"kind": "lane", "evidence": f"r{n + 1}"}, ago=60 - n)
        self.add(last, {"kind": "none"}, ago=40)
        proc = self.cli("add", "top", "--blocker", "lane", "--evidence", "r0")
        self.assertEqual(6, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(f"chain deeper than 10; lanes with that description, by agent id: {A} running, {B} returned",
                      proc.stderr)


class StateFolderGuardTests(thr.HookReadCase):  # fix pass 1 (3), second judgment M1(a)
    SESSION = "00000000-0000-4000-8000-0000000000aa"

    def test_every_session_marker_folder_of_the_gate_is_hook_state(self):
        spec = importlib.util.spec_from_file_location("hook_agent_for_fixedlane2", ROOT / "scripts" / "hook_agent.py")
        ha = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ha)
        spec = importlib.util.spec_from_file_location("hook_read_for_fixedlane2", ROOT / "scripts" / "hook_read.py")
        hr = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hr)
        parts = [v for k, v in vars(ha).items()
                 if k.endswith("_PARTS") and isinstance(v, tuple) and v[:1] == ("state",)]
        self.assertIn(("state", "agent-naming-off"), parts)
        for folder in (p[1] for p in parts):
            with self.subTest(folder):
                self.assertIn(folder, hr.HOOK_STATE_FOLDERS)

    def test_a_tool_cannot_write_a_naming_off_marker(self):
        marker = self.root / "state" / "agent-naming-off" / self.SESSION
        self.assertIn("hooks' own state", self.assertDenied(self.payload("write", file_path=str(marker), content="x")))
        for cmd in (f"touch {marker}", f"mkdir -p {marker.parent} && touch {marker}",
                    "mkdir -p ~/.claude/state/agent-naming-off && touch ~/.claude/state/agent-naming-off/x",
                    "rm -rf ~/.claude/state/agent-naming-off"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))


if __name__ == "__main__":
    unittest.main()
