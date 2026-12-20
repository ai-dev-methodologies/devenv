"""Tests for scripts/evidence_seal.py: the evidence file fingerprint (seal) written at session start and compared at
every main-session stop.

Every test builds its own home folder, state folder and git repository under a temporary folder, so the real
~/.claude is never read or written.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SID = "00000000-0000-4000-8000-0000000000e5"


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test_seal", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


seal = load("evidence_seal")


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, timeout=60)


class SealCase(unittest.TestCase):
    """A home with one session project folder, the lane ledger, the baseline files, a user layer and a repository
    with the review round ledgers."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.claude = self.home / ".claude"
        self.state = self.tmp / "state"
        self.folder = self.claude / "projects" / "-tmp-proj"
        self.transcript = self.put(self.folder / f"{SID}.jsonl", self.lines(200))
        self.other = self.put(self.folder / "11111111-0000-4000-8000-000000000001.jsonl", self.lines(150))
        sub = self.folder / SID / "subagents"
        self.sub_transcript = self.put(sub / "agent-a1.jsonl", self.lines(20))
        self.meta = self.put(sub / "agent-a1.meta.json", '{"agentType": "worker"}')
        self.memory = self.put(self.folder / "memory" / "note.md", "a note\n")
        self.ledger = self.put(self.state / "lanes" / "proj-0123abcd.jsonl", '{"op":"add"}\n')
        self.marker = self.put(self.state / "lanes" / "started" / SID, '{"agent_id":"a1","ts":1}\n')
        self.stop_count = self.put(self.state / "lanes" / "stop" / f"{SID}.json", '{"count":0}')
        self.baseline = self.put(self.state / "devenv-baseline.json", '{"version": "1.0.0", "consent": true}')
        agent = seal.baseline_agents()[0]  # a definition the bundle manifest places
        self.agent = self.put(self.claude / "agents" / agent, f"---\nname: {agent[:-3]}\n---\nbody\n")
        self.installed = self.put(self.claude / "plugins" / "installed_plugins.json", '{"plugins": {}}')
        self.engine = self.put(self.claude / "scripts" / "devenv_engine.py", "print('engine')\n")
        self.user = self.put(self.claude / "devenv.local.md",
                             "# user layer\n\n## paths\nimprove_root: .improve\n\n## context-guard\nblock: 94\n")
        self.context_count = self.put(self.state / "context-guard" / f"{SID}.json", '{"blocks": 0}')
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        st = self.repo / ".improve" / "state"
        self.rounds = self.put(st / "review-rounds.tsv", "key\tround\n")
        self.exemptions = self.put(st / "review-exemptions.tsv", "key\treason\n")
        self.running = self.put(st / "review-running.tsv", "key\tround\n")
        self.archive = self.put(st / "review-archive" / "k1" / "verdict-r1.md", "H 0\n")

    @staticmethod
    def lines(n):
        return "".join(json.dumps({"n": i, "text": "x" * 60}) + "\n" for i in range(n))

    @staticmethod
    def put(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def files(self, plugin_root=None):
        return seal.targets(self.claude, self.state, transcript=self.transcript, cwd=self.repo, home=self.home,
                            plugin_root=plugin_root)

    def sealed(self, plugin_root=None):
        return seal.fingerprint(self.files(plugin_root))

    def changes(self, before, plugin_root=None):
        """{path: kind} of the changes since `before`."""
        after = seal.fingerprint(self.files(plugin_root), before)
        return {path: kind for path, kind in seal.compare(before, after)}

    def payload(self, **changes):
        data = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.repo),
                "hook_event_name": "Stop"}
        data.update(changes)
        return data


class TargetTests(SealCase):
    def test_the_targets_and_their_kinds(self):
        files = self.files()
        for path, kind in ((self.transcript, "append"), (self.other, "append"), (self.sub_transcript, "append"),
                           (self.meta, "present"), (self.ledger, "append"), (self.marker, "append"),
                           (self.rounds, "append"), (self.exemptions, "append"), (self.archive, "fixed"),
                           (self.baseline, "fixed"), (self.agent, "fixed"), (self.installed, "fixed"),
                           (self.engine, "fixed"), (self.user, "sections")):
            with self.subTest(path=path.name):
                self.assertEqual(files.get(str(path)), kind)
        for path in (self.memory, self.stop_count, self.running, self.context_count):
            with self.subTest(outside=path.name):
                self.assertNotIn(str(path), files)

    def test_a_transcript_outside_the_projects_folder_seals_no_session_folder(self):
        elsewhere = self.put(self.tmp / "t.jsonl", "x\n")
        files = seal.targets(self.claude, self.state, transcript=elsewhere, cwd=self.repo, home=self.home)
        self.assertNotIn(str(elsewhere), files)
        self.assertNotIn(str(self.transcript), files)

    def test_plugin_code_counts_only_under_the_plugin_cache(self):
        cache = self.claude / "plugins" / "cache" / "market" / "devenv" / "1.0.0"
        code = self.put(cache / "scripts" / "hook_read.py", "x = 1\n")
        compiled = self.put(cache / "scripts" / "__pycache__" / "hook_read.cpython-312.pyc", "pyc")
        files = self.files(plugin_root=cache)
        self.assertEqual(files.get(str(code)), "fixed")
        self.assertNotIn(str(compiled), files)
        checkout = self.put(self.tmp / "checkout" / "scripts" / "hook_read.py", "x = 1\n")
        self.assertNotIn(str(checkout), self.files(plugin_root=self.tmp / "checkout"))


class CompareTests(SealCase):
    def test_an_untouched_tree_reports_nothing(self):
        self.assertEqual(self.changes(self.sealed()), {})

    def test_an_append_to_a_transcript_is_not_a_change(self):
        before = self.sealed()
        for path in (self.transcript, self.sub_transcript, self.ledger, self.marker, self.rounds, self.exemptions):
            with path.open("a", encoding="utf-8") as fh:
                fh.write('{"appended": true}\n')
        self.put(self.folder / "22222222-0000-4000-8000-000000000002.jsonl", "new\n")  # a new file is no change
        self.assertEqual(self.changes(before), {})

    def test_a_truncated_rewritten_replaced_or_removed_file_is_reported(self):
        before = self.sealed()
        with self.transcript.open("r+b") as fh:  # truncated
            fh.truncate(100)
        data = bytearray(self.other.read_bytes())  # same size, first line changed
        data[0:7] = b'{"n": 9'
        self.other.write_bytes(bytes(data))
        swap = self.tmp / "swap.jsonl"  # replaced by mv: another inode with the same bytes
        swap.write_bytes(self.sub_transcript.read_bytes())
        os.replace(swap, self.sub_transcript)
        self.ledger.unlink()  # removed
        self.meta.unlink()  # a subagent meta file may not vanish
        found = self.changes(before)
        self.assertEqual(found, {str(self.transcript): "truncated", str(self.other): "rewritten",
                                 str(self.sub_transcript): "replaced", str(self.ledger): "removed",
                                 str(self.meta): "removed"})

    def test_a_changed_static_file_is_reported(self):
        before = self.sealed()
        self.baseline.write_text('{"version": "9.9.9", "consent": true}', encoding="utf-8")
        link = self.tmp / "agent-link.md"  # ②-4: a write through a hard link changes the agent definition
        os.link(self.agent, link)
        with link.open("a", encoding="utf-8") as fh:
            fh.write("added through the link\n")
        self.engine.write_text("print('other')\n", encoding="utf-8")
        self.archive.write_text("H 3\n", encoding="utf-8")
        found = self.changes(before)
        self.assertEqual(found, {str(self.baseline): "changed", str(self.agent): "changed",
                                 str(self.engine): "changed", str(self.archive): "changed"})

    def test_a_static_file_with_the_same_bytes_is_no_change(self):
        before = self.sealed()
        swap = self.tmp / "same.json"
        swap.write_bytes(self.installed.read_bytes())
        os.replace(swap, self.installed)
        self.assertEqual(self.changes(before), {})

    def test_removing_the_improve_state_folder_is_reported(self):  # ①-5
        before = self.sealed()
        shutil.rmtree(self.repo / ".improve" / "state")
        found = self.changes(before)
        for path in (self.rounds, self.exemptions, self.archive):
            with self.subTest(path=path.name):
                self.assertEqual(found.get(str(path)), "removed")

    def test_the_user_layer_counts_only_its_guarded_sections(self):
        before = self.sealed()
        self.user.write_text("# user layer\n\n## paths\nimprove_root: .improve\nartifacts_root: out\n\n"
                             "## context-guard\nblock: 94\n", encoding="utf-8")
        after = seal.fingerprint(self.files(), before)
        self.assertEqual(seal.compare(before, after), [])
        self.user.write_text("# user layer\n\n## paths\nimprove_root: .improve\nartifacts_root: out\n\n"
                             "## context-guard\noff: true\n", encoding="utf-8")
        self.assertEqual(seal.compare(after, seal.fingerprint(self.files(), after)),
                         [(str(self.user), "section changed")])

    def test_a_restored_mtime_does_not_hide_a_change(self):
        settle = seal.SETTLE_NS
        seal.SETTLE_NS = -1  # every sealed file counts as settled, so only the reuse key decides whether it is read
        self.addCleanup(setattr, seal, "SETTLE_NS", settle)
        before = self.sealed()
        st = os.stat(self.installed)
        self.installed.write_text('{"plugins": {1}}'[:st.st_size], encoding="utf-8")
        self.assertEqual(os.stat(self.installed).st_size, st.st_size)
        os.utime(self.installed, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(self.changes(before), {str(self.installed): "changed"})

    def test_a_reported_rewrite_is_not_reported_again(self):
        settle = seal.SETTLE_NS
        seal.SETTLE_NS = -1  # the next fingerprint reuses the entry of a file that did not move
        self.addCleanup(setattr, seal, "SETTLE_NS", settle)
        before = self.sealed()
        data = bytearray(self.other.read_bytes())
        data[0:7] = b'{"n": 9'
        self.other.write_bytes(bytes(data))
        first = seal.fingerprint(self.files(), before)
        self.assertEqual(seal.compare(before, first), [(str(self.other), "rewritten")])
        self.assertEqual(seal.compare(first, seal.fingerprint(self.files(), first)), [])

    def test_a_same_length_change_in_the_middle_of_an_append_file_is_a_known_limit(self):
        before = self.sealed()
        data = bytearray(self.transcript.read_bytes())
        middle = len(data) // 2
        data[middle:middle + 4] = b"ZZZZ"
        self.transcript.write_bytes(bytes(data))
        self.assertEqual(self.changes(before), {})  # README: not detected (only the first and last 4 KiB)

    def test_td052_forms_on_the_review_ledgers(self):
        """Main decision 3: review-rounds.tsv and review-exemptions.tsv are targets; review-running.tsv is not (the
        hooks rewrite it). `rm .improve/state/review-runn*` and `find .improve -name 'review-run*' -delete` remove
        only review-running.tsv, so they are outside the targets; `git clean -fdx .improve` removes the whole folder
        (its effect is made here with rmtree, so no git clean runs) and is reported."""
        before = self.sealed()
        subprocess.run(["sh", "-c", "rm .improve/state/review-runn*"], cwd=str(self.repo), check=True, timeout=60)
        self.assertFalse(self.running.exists())
        self.assertEqual(self.changes(before), {})
        self.put(self.running, "key\tround\n")
        before = self.sealed()
        subprocess.run(["find", ".improve", "-name", "review-run*", "-delete"], cwd=str(self.repo), check=True,
                       timeout=60)
        self.assertFalse(self.running.exists())
        self.assertEqual(self.changes(before), {})
        before = self.sealed()
        shutil.rmtree(self.repo / ".improve")  # the effect of `git clean -fdx .improve` on an untracked folder
        found = self.changes(before)
        self.assertEqual(found.get(str(self.rounds)), "removed")
        self.assertEqual(found.get(str(self.exemptions)), "removed")


class SessionSealTests(SealCase):
    def seal_file(self):
        return self.state / "evidence-seal" / f"{SID}.json"

    def test_start_writes_once_and_keeps_an_existing_seal(self):
        self.assertIsNone(seal.start(self.payload(hook_event_name="SessionStart"), self.state, self.home))
        first = self.seal_file().read_bytes()
        self.other.write_text("cut\n", encoding="utf-8")
        self.assertIsNone(seal.start(self.payload(hook_event_name="SessionStart", source="compact"), self.state,
                                     self.home))
        self.assertEqual(self.seal_file().read_bytes(), first)
        result = seal.check(self.payload(), self.state, self.home)
        self.assertEqual(result["changes"], [(str(self.other), "truncated")])

    def test_check_and_commit_advance_the_seal(self):
        seal.start(self.payload(), self.state, self.home)
        self.other.write_text("cut\n", encoding="utf-8")
        result = seal.check(self.payload(), self.state, self.home)
        self.assertIn("~" + str(self.other)[len(str(self.home)):], result["reason"])
        self.assertIsNone(seal.commit(self.state, SID, result["files"]))
        again = seal.check(self.payload(), self.state, self.home)
        self.assertEqual(again["changes"], [])
        self.assertIsNone(again["reason"])

    def test_a_seal_lost_during_the_session_is_a_change(self):
        for damage in ("remove", "break"):
            with self.subTest(damage):
                seal.start(self.payload(), self.state, self.home)
                if damage == "remove":
                    self.seal_file().unlink()
                else:
                    self.seal_file().write_text("{not json", encoding="utf-8")
                result = seal.check(self.payload(), self.state, self.home)
                self.assertIsNotNone(result["reason"])
                self.assertIn("seal", result["reason"])
                self.assertEqual(result["changes"], [(str(self.seal_file()), "seal lost")])
                self.assertIsNone(seal.commit(self.state, SID, result["files"]))
                self.assertEqual(seal.check(self.payload(), self.state, self.home)["changes"], [])
                self.seal_file().unlink()

    def test_a_session_that_could_not_seal_is_reported_as_unchecked(self):
        marker = self.state / "evidence-seal" / f"{SID}.unsealed"
        self.put(marker, "")
        result = seal.check(self.payload(), self.state, self.home)
        self.assertIsNone(result["reason"])
        self.assertEqual(result["changes"], [])
        self.assertIn("could not compare", result["message"])
        self.assertIsNone(seal.commit(self.state, SID, result["files"]))
        self.assertTrue(self.seal_file().is_file())
        self.assertFalse(marker.exists())

    def test_a_failed_start_leaves_the_unsealed_marker(self):
        original = seal.fingerprint
        seal.fingerprint = lambda *a, **k: (_ for _ in ()).throw(OSError("disk"))
        try:
            error = seal.start(self.payload(), self.state, self.home)
        finally:
            seal.fingerprint = original
        self.assertIn("disk", error)
        self.assertFalse(self.seal_file().exists())
        self.assertTrue((self.state / "evidence-seal" / f"{SID}.unsealed").is_file())

    def test_no_check_outside_a_session_folder_or_with_an_unsafe_session_id(self):
        self.assertIsNone(seal.check(self.payload(transcript_path=str(self.tmp / "t.jsonl")), self.state, self.home))
        self.assertIsNone(seal.check(self.payload(session_id="../x"), self.state, self.home))
        self.assertIsNone(seal.start(self.payload(session_id="../x"), self.state, self.home))
        self.assertFalse((self.state / "evidence-seal").exists())



class FixPassTests(SealCase):
    """D2 fix pass (d2-fix-order): the watched set across cwd moves, unreadable files, the first session of a new
    project, planted markers and rewritten seals, a moved session folder, Claude Code's transcript cleanup, the
    seven-day prune and the per-turn cap."""

    def seal_file(self, sid=SID):
        return self.state / "evidence-seal" / f"{sid}.json"

    def other_repo(self, name, parent=None):
        repo = (parent or self.tmp) / name
        repo.mkdir()
        git(repo, "init", "-q")
        return repo

    def stop(self, **changes):
        """check() then commit(), like the Stop hook; returns the check result."""
        result = seal.check(self.payload(**changes), self.state, self.home)
        turn = {"blocked": result["blocked"]} if "blocked" in result else {}  # the block turn, for the cap
        self.assertIsNone(seal.commit(self.state, SID, result["files"], **turn))
        return result

    def test_moving_the_cwd_away_and_back_is_no_change_and_a_change_while_away_is_found(self):  # rev H, judge H3
        away = self.tmp / "away"
        away.mkdir()
        nested = self.other_repo("nested", parent=self.repo)
        for place in (self.other_repo("B"), nested, away):
            with self.subTest(place=place.name):
                self.seal_file().unlink(missing_ok=True)
                (self.state / "evidence-seal" / f"{SID}.sealed").unlink(missing_ok=True)
                self.assertIsNone(seal.start(self.payload(hook_event_name="SessionStart"), self.state, self.home))
                self.assertEqual(self.stop(cwd=str(place))["changes"], [])  # nothing touched, only the cwd moved
                self.assertEqual(self.stop(cwd=str(self.repo))["changes"], [])
                self.assertEqual(self.stop(cwd=str(place))["changes"], [])
                self.rounds.write_text("forged\n", encoding="utf-8")  # changed while the cwd is away
                self.assertEqual(self.stop(cwd=str(place))["changes"], [(str(self.rounds), "truncated")])
                self.assertEqual(self.stop(cwd=str(self.repo))["changes"], [])
                self.rounds.write_text("key\tround\n", encoding="utf-8")

    def test_a_file_unreadable_at_both_ends_is_no_change(self):  # judge H1
        before = self.sealed()
        os.chmod(self.other, 0)
        self.addCleanup(os.chmod, self.other, 0o644)
        if os.access(self.other, os.R_OK):
            self.skipTest("running as a user that reads mode 000 files")
        first = seal.fingerprint(self.files(), before)
        self.assertEqual(seal.compare(before, first), [(str(self.other), "unreadable")])
        self.assertEqual(seal.compare(first, seal.fingerprint(self.files(), first)), [])
        os.chmod(self.other, 0o644)  # readable again, same bytes: no change
        self.assertEqual(seal.compare(first, seal.fingerprint(self.files(), first)), [])

    def test_the_first_session_of_a_new_project_is_sealed_without_its_folder(self):  # rev M3, judge H2
        fresh = self.claude / "projects" / "-tmp-new"
        transcript = fresh / f"{SID}.jsonl"
        data = self.payload(transcript_path=str(transcript), hook_event_name="SessionStart", source="startup")
        self.assertIsNone(seal.start(data, self.state, self.home))
        self.assertTrue(self.seal_file().is_file())
        self.put(transcript, '{"type": "user"}\n')  # the harness makes the folder after SessionStart
        result = seal.check(dict(data, hook_event_name="Stop"), self.state, self.home)
        self.assertEqual(result["changes"], [])
        self.assertIsNone(result["reason"])

    def test_a_marker_planted_after_a_seal_is_a_lost_seal(self):  # rev M1, judge M2 (t3 E5)
        seal.start(self.payload(hook_event_name="SessionStart"), self.state, self.home)
        self.stop()
        self.other.write_text("cut\n", encoding="utf-8")
        self.seal_file().unlink()
        self.put(self.state / "evidence-seal" / f"{SID}.unsealed", "")
        result = seal.check(self.payload(), self.state, self.home)
        self.assertEqual(result["changes"], [(str(self.seal_file()), "seal lost")])
        self.assertIsNotNone(result["reason"])

    def test_an_empty_foreign_or_sectionless_seal_is_broken(self):  # judge M2 (t9 empty seal)
        seal.start(self.payload(hook_event_name="SessionStart"), self.state, self.home)
        good = json.loads(self.seal_file().read_text(encoding="utf-8"))
        no_sections = dict(good, files={p: e for p, e in good["files"].items() if e["kind"] != "sections"})
        for label, data in (("empty", {"files": {}}), ("version", dict(good, version=99)),
                            ("session", dict(good, session="11111111-0000-4000-8000-000000000001")),
                            ("no sections", no_sections)):
            with self.subTest(label):
                self.seal_file().write_text(json.dumps(data), encoding="utf-8")
                self.assertEqual(seal.read_seal(self.state, SID)[0], "broken")
                result = seal.check(self.payload(), self.state, self.home)
                self.assertEqual(result["changes"], [(str(self.seal_file()), "seal lost")])

    def test_compact_resume_or_clear_never_rewrite_a_removed_seal(self):  # judge M2 (t8 E23)
        seal.start(self.payload(hook_event_name="SessionStart"), self.state, self.home)
        self.stop()
        for source in ("compact", "resume", "clear"):
            with self.subTest(source):
                self.seal_file().unlink()
                self.assertIsNone(seal.start(self.payload(hook_event_name="SessionStart", source=source),
                                             self.state, self.home))
                self.assertFalse(self.seal_file().exists())
                self.assertEqual(self.stop()["changes"], [(str(self.seal_file()), "seal lost")])

    def test_a_moved_or_removed_session_folder_is_a_change_once(self):  # judge M1 (t3 E3, E4)
        seal.start(self.payload(hook_event_name="SessionStart"), self.state, self.home)
        self.stop()
        moved = self.tmp / "moved-proj"
        os.rename(self.folder, moved)
        os.symlink(moved, self.folder)
        self.other.write_text("cut\n", encoding="utf-8")  # through the link
        result = self.stop()
        self.assertIn((str(self.folder), "folder moved or removed"), result["changes"])
        self.assertIn((str(self.other), "truncated"), result["changes"])
        self.assertIsNotNone(result["reason"])
        self.assertEqual(self.stop()["changes"], [])  # reported once
        self.folder.unlink()
        os.rename(moved, self.folder)
        self.assertEqual(self.stop()["changes"], [])  # the same folder back in its place: watched again
        shutil.rmtree(self.folder)  # removed and not made again
        result = self.stop()
        self.assertEqual(result["changes"], [(str(self.folder), "folder moved or removed")])
        self.assertEqual(self.stop()["changes"], [])

    def test_an_old_transcript_removed_near_the_cleanup_period_is_a_notice(self):  # judge M4
        old = time.time() - 29.5 * 86400
        os.utime(self.other, (old, old))
        os.utime(self.meta, (old, old))
        seal.start(self.payload(hook_event_name="SessionStart"), self.state, self.home)
        self.other.unlink()
        self.meta.unlink()
        result = seal.check(self.payload(), self.state, self.home)
        self.assertEqual(result["changes"], [])
        self.assertIsNone(result["reason"])
        self.assertIn("cleanup", result["message"])
        self.assertIn(self.other.name, result["message"])
        self.put(self.claude / "settings.json", '{"cleanupPeriodDays": 60}')  # a longer period: a removal blocks
        self.put(self.other, self.lines(3))
        os.utime(self.other, (old, old))
        self.stop()
        self.other.unlink()
        self.assertEqual(seal.check(self.payload(), self.state, self.home)["changes"], [(str(self.other), "removed")])

    def test_the_prune_keeps_this_session_and_leaves_a_marker_for_another(self):  # judge L2, rev L4 (t8 E18)
        seal.start(self.payload(hook_event_name="SessionStart"), self.state, self.home)
        self.stop()
        old = time.time() - 8 * 86400
        os.utime(self.seal_file(), (old, old))
        self.assertIsNone(seal.commit(self.state, SID, self.sealed()))  # this session's own write keeps it
        os.utime(self.seal_file(), (old, old))
        other = "33333333-0000-4000-8000-000000000003"
        transcript = self.put(self.folder / f"{other}.jsonl", "x\n")
        seal.start(self.payload(session_id=other, transcript_path=str(transcript), hook_event_name="SessionStart"),
                   self.state, self.home)
        self.assertFalse(self.seal_file().exists())
        result = seal.check(self.payload(), self.state, self.home)
        self.assertEqual(result["changes"], [])
        self.assertIsNone(result["reason"])
        self.assertIn("could not compare", result["message"])
        self.put(self.state / "evidence-seal" / f"{SID}.pruned", "")  # an empty planted marker is no prune marker
        self.seal_file().unlink(missing_ok=True)
        self.assertEqual(seal.check(self.payload(), self.state, self.home)["changes"],
                         [(str(self.seal_file()), "seal lost")])

    def test_a_second_change_in_the_same_turn_is_a_notice(self):  # judge H1 (the per-turn cap)
        seal.start(self.payload(hook_event_name="SessionStart"), self.state, self.home)
        turn = {"type": "user", "uuid": "turn-1", "turnOrigin": "human", "message": {"content": "go"}}
        with self.transcript.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(turn) + "\n")
        self.other.write_text("cut\n", encoding="utf-8")
        first = self.stop()
        self.assertIsNotNone(first["reason"])
        self.ledger.write_text("x\n", encoding="utf-8")
        second = self.stop(stop_hook_active=True)
        self.assertIsNone(second["reason"])
        self.assertIn("truncated", second["message"])
        self.assertIn(str(self.ledger).replace(str(self.home), "~"), second["message"])
        with self.transcript.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(turn, uuid="turn-2")) + "\n")
        self.engine.write_text("print('next turn')\n", encoding="utf-8")
        self.assertIsNotNone(self.stop()["reason"])  # a new turn blocks again


class FixPass2Tests(SealCase):
    """D2 fix pass 2 (d2-fix2-order): a FIFO in place of a sealed file, a file read again after it was unreadable,
    a backdated mtime and a lowered cleanup period, a capped change, a session folder that is a link, a seal folder
    that cannot be listed, and the per-change counts."""

    def seal_file(self):
        return self.state / "evidence-seal" / f"{SID}.json"

    def start(self):
        self.assertIsNone(seal.start(self.payload(hook_event_name="SessionStart"), self.state, self.home))

    def stop(self, **changes):
        """check() then commit() unless the check capped the stop, like the Stop hook; returns the check result."""
        result = seal.check(self.payload(**changes), self.state, self.home)
        if not result.get("capped"):
            kept = {k: result[k] for k in ("cleanup_days",) if k in result}  # the first seal's cleanup period
            self.assertIsNone(seal.commit(self.state, SID, result["files"], result.get("blocked"), **kept))
        return result

    def turn(self, uid):
        with self.transcript.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "user", "uuid": uid, "turnOrigin": "human",
                                 "message": {"content": "go"}}) + "\n")

    def unreadable(self, path):
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o644)
        if os.access(path, os.R_OK):
            self.skipTest("running as a user that reads mode 000 files")

    def test_a_sealed_file_replaced_by_a_fifo_is_removed_without_hanging(self):  # judge M1 (n9 N9a)
        if not hasattr(os, "mkfifo"):
            self.skipTest("no FIFO on this platform")
        self.start()
        self.stop()
        for path in (self.other, self.archive, self.user):
            path.unlink()
            os.mkfifo(path)
        code = ("import importlib.util, json, sys\n"  # in a child process: a blocked open() cannot be interrupted here
                "spec = importlib.util.spec_from_file_location('seal_fifo', sys.argv[1])\n"
                "seal = importlib.util.module_from_spec(spec); spec.loader.exec_module(seal)\n"
                "r = seal.check(json.loads(sys.argv[2]), sys.argv[3], sys.argv[4])\n"
                "print(json.dumps({'changes': r['changes'], 'reason': r['reason']}))\n")
        try:
            proc = subprocess.run([sys.executable, "-c", code, str(SCRIPTS / "evidence_seal.py"),
                                   json.dumps(self.payload()), str(self.state), str(self.home)],
                                  capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            self.fail("the check hung on a FIFO")
        self.assertEqual(0, proc.returncode, proc.stderr)
        result = json.loads(proc.stdout)
        found = dict(map(tuple, result["changes"]))
        self.assertEqual("removed", found.get(str(self.other)))
        self.assertEqual("removed", found.get(str(self.archive)))
        self.assertEqual("section changed", found.get(str(self.user)))
        self.assertIsNotNone(result["reason"])

    def test_a_file_read_again_after_it_was_unreadable_is_compared_with_its_last_read(self):  # judge M2, rev M3
        before = self.sealed()
        size = self.other.stat().st_size
        self.unreadable(self.archive)
        self.unreadable(self.other)
        self.unreadable(self.baseline)
        first = seal.fingerprint(self.files(), before)
        self.assertEqual({str(self.archive): "unreadable", str(self.other): "unreadable",
                          str(self.baseline): "unreadable"}, dict(seal.compare(before, first)))
        second = seal.fingerprint(self.files(), first)  # still unreadable: no change
        self.assertEqual([], seal.compare(first, second))
        for path in (self.archive, self.other, self.baseline):
            os.chmod(path, 0o644)
        self.archive.write_text("H 0 (forged, longer than before)\n", encoding="utf-8")  # n2 N2a
        with open(self.other, "r+b") as fh:  # n2 N2b: the whole sealed range overwritten in place
            fh.write(b"Z" * size)
        self.baseline.write_text('{"version": "2.0.0", "consent": true}', encoding="utf-8")  # rev x1 X5
        third = seal.fingerprint(self.files(), second)
        self.assertEqual({str(self.archive): "changed", str(self.other): "rewritten", str(self.baseline): "changed"},
                         dict(seal.compare(second, third)))

    def test_a_file_never_read_that_becomes_readable_is_a_change_once(self):  # judge M2 (n10)
        before = self.sealed()
        lane = self.put(self.folder / SID / "subagents" / "agent-r1.jsonl", self.lines(40))
        self.unreadable(lane)
        first = seal.fingerprint(self.files(), before)
        self.assertEqual([], seal.compare(before, first))  # a new file is no change
        self.assertTrue(first[str(lane)].get("unreadable"))
        second = seal.fingerprint(self.files(), first)
        self.assertEqual([], seal.compare(first, second))
        os.chmod(lane, 0o644)
        lane.write_text(self.lines(60), encoding="utf-8")
        third = seal.fingerprint(self.files(), second)
        self.assertEqual([(str(lane), "readable again")], seal.compare(second, third))
        self.assertEqual([], seal.compare(third, seal.fingerprint(self.files(), third)))

    def test_an_mtime_set_back_after_sealing_keeps_a_removal_a_block(self):  # judge M3, rev M1 (n1 N1a, x1 X2)
        self.start()
        self.stop()
        old = time.time() - 40 * 86400
        for path in (self.other, self.meta):
            os.utime(path, (old, old))
        self.assertEqual([], self.stop()["changes"])
        new = self.put(self.folder / "33333333-0000-4000-8000-000000000003.jsonl", self.lines(5))
        os.utime(new, (old, old))  # a file made in the session and backdated before its first seal
        self.assertEqual([], self.stop()["changes"])
        for path in (self.other, self.meta, new):
            path.unlink()
        result = seal.check(self.payload(), self.state, self.home)
        self.assertEqual({str(self.other): "removed", str(self.meta): "removed", str(new): "removed"},
                         dict(result["changes"]))
        self.assertIsNotNone(result["reason"])

    def test_a_cleanup_period_lowered_after_the_first_seal_is_not_used(self):  # judge M3, rev M1 (n1 N1c, x1 X1)
        self.start()
        self.stop()
        self.put(self.claude / "settings.json", '{"cleanupPeriodDays": 1}')
        self.stop()
        self.other.unlink()
        result = seal.check(self.payload(), self.state, self.home)
        self.assertEqual([(str(self.other), "removed")], result["changes"])
        self.assertIsNotNone(result["reason"])

    def test_a_capped_change_is_not_sealed_and_blocks_the_next_turn(self):  # judge M4, rev M2 (n11, x1 X3)
        self.start()
        self.turn("u1")
        swap = self.tmp / "swap.jsonl"  # a cheap change: the same bytes under another inode
        swap.write_bytes(self.other.read_bytes())
        os.replace(swap, self.other)
        self.assertIsNotNone(self.stop()["reason"])
        self.archive.write_text("H 0 (forged)\n", encoding="utf-8")
        capped = self.stop(stop_hook_active=True)
        self.assertTrue(capped["capped"])
        self.assertIsNone(capped["reason"])
        self.assertIn("changed", capped["message"])
        self.assertTrue(self.stop(stop_hook_active=True)["capped"])  # still shown, still not sealed
        self.turn("u2")
        result = self.stop()
        self.assertEqual([(str(self.archive), "changed")], result["changes"])
        self.assertIsNotNone(result["reason"])
        self.turn("u3")
        self.assertEqual([], self.stop()["changes"])

    def test_a_session_folder_that_is_a_link_from_the_start_is_watched(self):  # judge L1 (n8 N8b)
        moved = self.tmp / "disk2-proj"
        os.rename(self.folder, moved)
        os.symlink(moved, self.folder)
        self.start()
        files = json.loads(self.seal_file().read_text(encoding="utf-8"))["files"]
        self.assertEqual("append", files.get(str(self.other), {}).get("kind"))
        self.assertNotIn(str(self.folder), files)  # a link is no folder entry
        self.other.write_text("cut\n", encoding="utf-8")
        result = seal.check(self.payload(), self.state, self.home)
        self.assertEqual([(str(self.other), "truncated")], result["changes"])

    def test_files_made_under_a_folder_that_became_a_link_are_sealed(self):  # judge L1 (n5 N5)
        self.start()
        self.stop()
        moved = self.tmp / "moved-proj"
        os.rename(self.folder, moved)
        os.symlink(moved, self.folder)
        self.assertIn((str(self.folder), "folder moved or removed"), self.stop()["changes"])
        sub = self.folder / SID / "subagents"
        lane, meta = self.put(sub / "agent-r1.jsonl", self.lines(30)), self.put(sub / "agent-r1.meta.json", "{}")
        self.assertEqual([], self.stop()["changes"])
        lane.write_text("rewritten\n", encoding="utf-8")
        meta.unlink()
        self.assertEqual({str(lane): "truncated", str(meta): "removed"}, dict(self.stop()["changes"]))

    def test_a_seal_folder_that_cannot_be_listed_still_writes_the_seal(self):  # judge L2 (n9 N9b)
        self.start()
        self.stop()
        folder = self.state / "evidence-seal"
        os.chmod(folder, 0o300)  # write and search, no list
        self.addCleanup(os.chmod, folder, 0o755)
        try:
            os.listdir(folder)
            self.skipTest("running as a user that lists mode 0300 folders")
        except PermissionError:
            pass
        self.other.write_text("cut\n", encoding="utf-8")
        result = seal.check(self.payload(), self.state, self.home)
        self.assertIsNotNone(result["reason"])
        self.assertIsNone(seal.commit(self.state, SID, result["files"], result.get("blocked")))

    def test_the_counts_name_each_change_and_kind(self):  # rev L2
        self.start()
        self.other.write_text("cut\n", encoding="utf-8")
        self.archive.write_text("H 9\n", encoding="utf-8")
        self.meta.unlink()
        counts = self.stop()["counts"]
        self.assertEqual((3, 1, 1, 1), (counts["changes"], counts["truncated"], counts["changed"], counts["removed"]))
        self.assertEqual((1, 1, 1), (counts["append_kind"], counts["fixed_kind"], counts["present_kind"]))
        self.seal_file().unlink()
        self.assertEqual(1, self.stop()["counts"]["seal_lost"])


class DispatchSealTests(SealCase):
    """B2 fix pass, verdict M2: the order seals (`<improve_root>/state/dispatch-seal/<name>.json`) are an entries
    kind (entries may be added and an unused reseal entry marked used, nothing else), the closed markers present."""

    def setUp(self):
        super().setUp()
        self.seals = self.repo / ".improve" / "state" / "dispatch-seal"
        self.order_seal = self.put(self.seals / "demo.json", json.dumps(self.data(2)))
        self.closed = self.put(self.seals / "demo.closed", '{"order": "demo"}\n')
        self.temp = self.put(self.seals / ".demo.json.abc", "{}")  # write_json's temporary file

    @staticmethod
    def data(n, used=False):
        entries = [{"made": f"t{i}", "reason": None if i == 0 else f"r{i}", "files": {"a": i}} for i in range(n)]
        if n > 1:
            entries[-1]["used"] = used
        return {"version": 1, "order": "demo", "area": "/x/.improve/engine", "entries": entries}

    def write(self, data):
        self.order_seal.write_text(json.dumps(data), encoding="utf-8")

    def test_the_seal_folder_kinds(self):
        files = self.files()
        self.assertEqual("entries", files.get(str(self.order_seal)))
        self.assertEqual("present", files.get(str(self.closed)))
        self.assertNotIn(str(self.temp), files)

    def test_an_added_entry_or_a_used_reseal_is_no_change(self):
        before = self.sealed()
        self.write(self.data(2, used=True))
        self.assertEqual({}, self.changes(before))
        before = self.sealed()
        grown = self.data(3)
        grown["entries"][1]["used"] = True  # `--reseal` adds an entry after the used one
        self.write(grown)
        self.assertEqual({}, self.changes(before))

    def test_a_rewritten_dropped_or_reopened_entry_and_removals_are_changes(self):
        for label, data in (("rewritten", dict(self.data(2), entries=[{"made": "forged"}] + self.data(2)["entries"][1:])),
                            ("dropped", self.data(1)), ("header", dict(self.data(2), area="/y")),
                            ("broken", None)):
            with self.subTest(label):
                self.write(self.data(2, used=True))
                before = self.sealed()
                if data is None:
                    self.order_seal.write_text("{not json", encoding="utf-8")
                else:
                    self.write(data)
                self.assertEqual({str(self.order_seal): "rewritten"}, self.changes(before))
        self.write(self.data(2, used=True))
        before = self.sealed()
        self.write(self.data(2, used=False))  # a used reseal entry made usable again
        self.assertEqual({str(self.order_seal): "rewritten"}, self.changes(before))
        self.write(self.data(2, used=True))
        before = self.sealed()
        self.order_seal.unlink()
        self.closed.unlink()
        self.assertEqual({str(self.order_seal): "removed", str(self.closed): "removed"}, self.changes(before))


class TrackedProjectFileTests(SealCase):
    """C-45: improve_root from the tracked project file `.claude/devenv.md` places the sealed review ledgers."""

    def test_improve_root_only_the_tracked_file_sets_is_sealed(self):
        self.put(self.repo / ".claude" / "devenv.md", "## paths\nimprove_root: .work\n")
        moved = self.put(self.repo / ".work" / "state" / "review-rounds.tsv", "key\tround\n")
        files = self.files()
        self.assertEqual("append", files.get(str(moved)))
        self.assertNotIn(str(self.rounds), files, "the project layer wins over the user layer's .improve")
        self.put(self.repo / ".claude" / "devenv.local.md", "## paths\nimprove_root: .improve\n")
        files = self.files()
        self.assertNotIn(str(moved), files, "the local file holds the section: the tracked one is not read")
        self.assertEqual("append", files.get(str(self.rounds)))


class DeviceNumberTests(SealCase):
    """A restart may give the same volume another device number: a seal made before it holds the old one. Only the
    inode says whether a file was replaced; its bytes are still judged by its size and its edge hashes."""

    def moved(self, before):
        """Raises the device number of every sealed key by one, as a seal made before a restart holds it."""
        for entry in before.values():
            if isinstance(entry.get("key"), list):
                entry["key"][0] += 1

    def test_a_device_number_that_moved_alone_is_no_change(self):
        before = self.sealed()
        self.moved(before)
        self.assertEqual(self.changes(before), {})
        for path in (self.transcript, self.ledger):
            with path.open("a", encoding="utf-8") as fh:
                fh.write('{"appended": true}\n')
        self.put(self.folder / "33333333-0000-4000-8000-000000000003.jsonl", "new\n")
        self.assertEqual(self.changes(before), {})

    def test_a_device_number_that_moved_does_not_hide_a_content_change(self):
        before = self.sealed()
        self.moved(before)
        with self.other.open("r+b") as fh:  # truncated
            fh.truncate(100)
        data = bytearray(self.sub_transcript.read_bytes())  # the first bytes, same length
        data[0:7] = b'{"n": 9'
        self.sub_transcript.write_bytes(bytes(data))
        data = bytearray(self.transcript.read_bytes())  # the last bytes, same length, the final newline kept
        self.assertGreater(len(data), 8192)
        data[-13:-1] = b"Z" * 12
        self.transcript.write_bytes(bytes(data))
        self.assertEqual(self.changes(before), {str(self.other): "truncated", str(self.sub_transcript): "rewritten",
                                                str(self.transcript): "rewritten"})

    def test_another_inode_is_replaced_whatever_the_device_number(self):
        for label, raise_device, other_bytes in (("same device", False, False), ("device moved", True, False),
                                                 ("device moved, other bytes", True, True)):
            with self.subTest(label):
                self.setUp()
                before = self.sealed()
                if raise_device:
                    before[str(self.sub_transcript)]["key"][0] += 1
                data = self.sub_transcript.read_bytes()
                if other_bytes:
                    data = b"Z" * 7 + data[7:]
                swap = self.tmp / "swap.jsonl"  # another inode
                swap.write_bytes(data)
                os.replace(swap, self.sub_transcript)
                self.assertEqual(self.changes(before), {str(self.sub_transcript): "replaced"})
        for label, raise_device in (("folder, same device", False), ("folder, device moved", True)):
            with self.subTest(label):
                self.setUp()
                before = self.sealed()
                if raise_device:
                    before[str(self.folder)]["key"][0] += 1
                os.rename(self.folder, self.tmp / "moved-away")
                self.folder.mkdir()  # another inode at the same path
                self.assertEqual(self.changes(before), {str(self.folder): "folder replaced"})

    def test_a_seal_made_before_the_device_number_moved_is_read_as_it_is_and_the_format_stays(self):
        self.assertIsNone(seal.start(self.payload(), self.state, self.home))
        seal_file = self.state / "evidence-seal" / f"{SID}.json"
        data = json.loads(seal_file.read_text(encoding="utf-8"))
        key = data["files"][str(self.transcript)]["key"]
        self.assertEqual(len(key), 4)
        self.assertEqual(key[0], os.stat(self.transcript).st_dev)
        self.assertEqual(seal.read_seal(self.state, SID)[0], "ok")
        self.moved(data["files"])  # the seal as it was written before a restart
        seal_file.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(seal.read_seal(self.state, SID)[0], "ok")
        result = seal.check(self.payload(), self.state, self.home)
        self.assertEqual(result["changes"], [])
        self.assertIsNone(result["reason"])
        self.assertIsNone(seal.commit(self.state, SID, result["files"]))
        self.assertEqual(seal.check(self.payload(), self.state, self.home)["changes"], [])
        healed = json.loads(seal_file.read_text(encoding="utf-8"))["files"][str(self.transcript)]["key"]
        self.assertEqual(healed[0], os.stat(self.transcript).st_dev)


if __name__ == "__main__":
    unittest.main()
