"""Copies of the placed definitions, rules, commands and CLAUDE.md block in a moved configuration folder.

`/devenv:setup` reads CLAUDE_CONFIG_DIR once, when it applies. When the value is an absolute folder that exists, is no
link and is not ~/.claude, setup also writes the copies Claude Code reads (`agents/`, `rules/`, `commands/` and the
CLAUDE.md block) into that folder and records the folder and the fingerprints in the baseline state (`copies`). The
copies are a separate step after ~/.claude is placed: a copy that cannot be written (edited by hand, a link,
unreadable, not a regular file, a broken marker, a failed write) is skipped with one `copy-note:` line and never
stops, refuses or rolls back the placement under ~/.claude. The next version update and the doctor use the record and
never read the variable. The engine, the gates, the protection and the state stay under ~/.claude.

Every run uses a temporary HOME, a temporary CLAUDE_CONFIG_DIR and a fixture plugin; nothing reads or writes the real
folders.
"""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_baseline
from test_baseline import ROOT, SYNC, DOCTOR, sha, block_entry, load

HOOK_AGENT = ROOT / "scripts" / "hook_agent.py"
BASE_COMMIT = "1e78bf56853a8522447b886ea38e6b0be7c79ee3"
VAR = "CLAUDE_CONFIG_DIR"
# a tier type the shipped manifest places, written in two parts as the public scan of test_docs requires
TIER = "executor" + "-high"
AGENT = f"agents/{TIER}.md"
APPLY = ("--apply", "--groups", "delegation", "--select", "one")
STAMP = re.compile(r"\d{8}T\d{6}Z(-\d+)?")
# what a fresh apply with the groups above puts in the configuration folder
COPY_TARGETS = (AGENT, "rules/r.md", "commands/c.md")


def agent_text(effort="high", body="v1"):
    return f"---\nname: {TIER}\ndescription: test\nmodel: sonnet\neffort: {effort}\n---\n\n{body}\n"


class Base(test_baseline.Fixture):
    """A fixture plugin with one file per kind, a temporary configuration folder and runs without --home."""

    def setUp(self):
        super().setUp()
        self.cfg = self.tmp / "cfg"
        self.cfg.mkdir()
        self.agent_body = agent_text()
        self.rule_body = b"rule v1\n"
        self.write_bundle()
        self.set_block(block_entry("one", "- Rule one."))
        self.sync_module = load(SYNC, "baseline_sync_for_fixedlane")

    def write_bundle(self):
        self.bundle_file("files/a.md", self.agent_body.encode("utf-8"))
        self.bundle_file("files/r.md", self.rule_body)
        self.bundle_file("files/m.md", b"main-session rule\n")
        self.bundle_file("files/c.md", b"command v1\n")
        self.bundle_file("files/s.py", b"print('script')\n")
        self.bundle_file("files/l.md", b"# local\n")
        self.set_manifest([("files/a.md", f"{AGENT} [delegation]"), ("files/r.md", "rules/r.md"),
                           ("files/m.md", "rules/m.md [main-session]"), ("files/c.md", "commands/c.md"),
                           ("files/s.py", "scripts/s.py [delegation]"), ("files/l.md", "devenv.local.md")])

    def bump(self, version="2030.01.02-1", agent_body=None, rule=b"rule v2\n"):
        """A new bundle version with changed agent and rule files."""
        self.agent_body = agent_body or agent_text(body="v2")
        self.rule_body = rule
        self.write_bundle()
        self.set_version(version)

    # --- runs: no --home, so HOME decides and the variable is read -----------------------------------------
    def env_with(self, value=None, home=None):
        env = dict(os.environ)
        env.pop(VAR, None)
        env.update(HOME=str(home or self.home), USERPROFILE=str(home or self.home), PYTHONIOENCODING="utf-8")
        if value is not None:
            env[VAR] = str(value)
        return env

    def run_sync(self, value, *args, home=None, script=SYNC, bundle=None, extra=()):
        argv = [sys.executable, str(script), "--bundle", str(bundle or self.bundle), *extra, *args]
        return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                              env=self.env_with(value, home), cwd=str(self.tmp), timeout=60)

    def apply(self, value, *args):
        proc = self.run_sync(value, *(args or APPLY))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return proc

    def copy_files(self, folder=None):
        folder = folder or self.cfg
        return sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())

    def snapshot(self, claude: Path) -> dict:
        """Every file under a ~/.claude with the baseline record's time fields left out and backup folder names
        made one stamp."""
        out = {}
        for path in sorted(claude.rglob("*")):
            if not path.is_file():
                continue
            rel = STAMP.sub("<stamp>", str(path.relative_to(claude)))
            data = path.read_bytes()
            if rel == "state/devenv-baseline.json":
                record = json.loads(data)
                for key in ("applied_at", "consent_at"):
                    record.pop(key, None)
                data = json.dumps(record, sort_keys=True).encode("utf-8")
            out[rel] = data
        return out

    def copy_state(self):
        return (self.state() or {}).get("copies")

    def auto(self, value=None):
        """The SessionStart step (auto_apply) in its own process with the temporary folder as working directory, so a
        relative copy folder can never land in this checkout; (exit code, notice, stderr)."""
        code = ("import importlib.util, sys\nfrom pathlib import Path\n"
                "spec = importlib.util.spec_from_file_location('bs', sys.argv[1])\n"
                "m = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(m)\n"
                "print(m.auto_apply(Path(sys.argv[2]), Path(sys.argv[3])))\n")
        proc = subprocess.run([sys.executable, "-c", code, str(SYNC), str(self.home), str(self.bundle)],
                              capture_output=True, text=True, encoding="utf-8", env=self.env_with(value),
                              cwd=str(self.tmp), timeout=60)
        return proc.returncode, proc.stdout.strip(), proc.stderr

    def notes(self, proc):
        return [l for l in proc.stdout.splitlines() if l.startswith("copy-note:")]

    def set_copy_root(self, root):
        """Damage the recorded copy folder the way a hand edit of the state file would."""
        path = self.claude / "state" / "devenv-baseline.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["copies"]["root"] = root
        path.write_text(json.dumps(data), encoding="utf-8")


class PlacementTests(Base):
    def test_t1_a_moved_configuration_folder_gets_copies_of_the_chosen_files(self):
        proc = self.apply(self.cfg)
        self.assertEqual(sorted(COPY_TARGETS + ("CLAUDE.md",)), self.copy_files())
        self.assertEqual(self.agent_body.encode("utf-8"), (self.cfg / "agents" / f"{TIER}.md").read_bytes())
        self.assertEqual(b"rule v1\n", (self.cfg / "rules" / "r.md").read_bytes())
        self.assertEqual(b"command v1\n", (self.cfg / "commands" / "c.md").read_bytes())
        for absent in ("scripts", "devenv.local.md", "state", "backups", "rules/m.md"):
            self.assertFalse((self.cfg / absent).exists(), absent)
        text = (self.cfg / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("<!-- DEVENV:START version=2030.01.01-1 -->", text)
        self.assertIn("- Rule one.", text)
        record = self.copy_state()
        self.assertEqual(str(self.cfg.resolve()), record["root"])
        self.assertEqual({t: sha((self.cfg / t).read_bytes()) for t in COPY_TARGETS}, record["files"])
        self.assertIn("copies", proc.stdout)
        # the main lines and the files under ~/.claude are the ones a run without the variable gives
        first = proc.stdout.splitlines()[0]
        self.assertRegex(first, r"^baseline apply version=\S+ new=5 ")

    def test_t1_the_home_layout_does_not_change_with_the_variable(self):
        other = self.tmp / "h_without"
        (other / ".claude").mkdir(parents=True)
        self.apply(self.cfg)
        proc = self.run_sync(None, *APPLY, home=other)
        self.assertEqual(0, proc.returncode, proc.stderr)
        with_var, without = self.snapshot(self.claude), self.snapshot(other / ".claude")
        record = json.loads(with_var["state/devenv-baseline.json"])
        self.assertIn("copies", record)
        record.pop("copies")
        with_var["state/devenv-baseline.json"] = json.dumps(record, sort_keys=True).encode("utf-8")
        self.assertEqual(without, with_var)

    def test_an_explicit_home_never_reads_the_variable(self):
        proc = subprocess.run([sys.executable, str(SYNC), "--home", str(self.home), "--bundle", str(self.bundle),
                               *APPLY], capture_output=True, text=True, encoding="utf-8",
                              env=self.env_with(self.cfg), cwd=str(self.tmp), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual([], self.copy_files())
        self.assertNotIn("copies", self.state())

    def test_the_dry_run_does_not_read_the_variable(self):
        proc = self.run_sync(self.cfg, "--groups", "delegation", "--select", "one")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual([], self.copy_files())
        self.assertNotIn("copies", proc.stdout)

    # --- the rules of ~/.claude apply to the copies ---------------------------------------------------------
    def test_an_existing_copy_file_without_a_record_is_a_conflict_and_is_kept(self):
        (self.cfg / "rules").mkdir()
        (self.cfg / "rules" / "r.md").write_bytes("내 규칙\n".encode("utf-8"))
        proc = self.apply(self.cfg)
        self.assertEqual("내 규칙\n".encode("utf-8"), (self.cfg / "rules" / "r.md").read_bytes())
        self.assertRegex(proc.stdout, r"(?m)^copy conflict-unrecorded rules/r\.md")
        self.assertTrue((self.cfg / "agents" / f"{TIER}.md").exists())
        self.assertNotIn("rules/r.md", self.copy_state()["files"])

    def test_a_hand_edited_copy_is_a_conflict_on_the_next_update_and_stays(self):
        self.apply(self.cfg)
        (self.cfg / "rules" / "r.md").write_bytes(b"mine\n")
        self.bump()
        proc = self.apply(self.cfg)
        self.assertEqual(b"mine\n", (self.cfg / "rules" / "r.md").read_bytes())
        self.assertRegex(proc.stdout, r"(?m)^copy conflict-modified rules/r\.md")
        self.assertEqual(self.agent_body.encode("utf-8"), (self.cfg / "agents" / f"{TIER}.md").read_bytes())

    def test_take_and_take_all_reach_only_home_claude_and_never_a_copy(self):
        """The dry-run lists no copy before the first apply, so `--take` and `--take-all` stay with
        ~/.claude; a copy the user wrote is kept."""
        (self.cfg / "agents").mkdir()
        (self.cfg / "agents" / f"{TIER}.md").write_bytes(b"my agent\n")
        (self.claude / "rules").mkdir()
        (self.claude / "rules" / "r.md").write_bytes(b"my home rule\n")
        for extra in (("--take-all",), ("--take", AGENT, "--take", "rules/r.md")):
            with self.subTest(extra=extra):
                proc = self.apply(self.cfg, *APPLY, *extra)
                self.assertEqual(b"rule v1\n", (self.claude / "rules" / "r.md").read_bytes())
                self.assertEqual(b"my agent\n", (self.cfg / "agents" / f"{TIER}.md").read_bytes())
                self.assertTrue(any(AGENT in n and "edited by hand" in n for n in self.notes(proc)), proc.stdout)
                (self.claude / "rules" / "r.md").write_bytes(b"my home rule\n")

    def test_a_copy_the_user_deleted_is_not_written_again(self):
        self.apply(self.cfg)
        (self.cfg / "commands" / "c.md").unlink()
        self.bump()
        proc = self.apply(self.cfg)
        self.assertFalse((self.cfg / "commands" / "c.md").exists())
        self.assertRegex(proc.stdout, r"(?m)^copy user-removed commands/c\.md")

    def test_an_existing_config_claude_md_keeps_the_user_text_and_is_backed_up(self):
        (self.cfg / "CLAUDE.md").write_bytes("내 지침\n".encode("utf-8"))
        self.apply(self.cfg)
        text = (self.cfg / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("내 지침\n"))
        self.assertIn("- Rule one.", text)
        saved = [p for p in (self.claude / "backups").rglob("CLAUDE.md")]
        self.assertEqual(1, len(saved))
        self.assertEqual("내 지침\n".encode("utf-8"), saved[0].read_bytes())

    def test_a_config_claude_md_with_a_broken_marker_is_not_written_and_one_line_says_so(self):
        broken = b"<!-- DEVENV:END -->\nmine\n"
        (self.cfg / "CLAUDE.md").write_bytes(broken)
        proc = self.apply(self.cfg)
        self.assertEqual(broken, (self.cfg / "CLAUDE.md").read_bytes())
        self.assertIn("- Rule one.", (self.claude / "CLAUDE.md").read_text(encoding="utf-8"))
        self.assertEqual(1, sum(1 for l in proc.stdout.splitlines() if l.startswith("copy-note:")), proc.stdout)
        self.assertTrue((self.cfg / "agents" / f"{TIER}.md").exists())

    def test_a_symbolic_link_folder_in_the_config_folder_is_refused_for_its_files(self):
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        (self.cfg / "agents").symlink_to(elsewhere, target_is_directory=True)
        proc = self.apply(self.cfg)
        self.assertEqual([], list(elsewhere.iterdir()))
        self.assertTrue((self.cfg / "rules" / "r.md").exists())
        self.assertRegex(proc.stdout, r"(?m)^copy skipped " + re.escape(AGENT) + r" .*symbolic link")

    def test_baseline_skip_leaves_the_file_out_of_the_copies_too(self):
        self.user_layer(f"## baseline-skip\n- file: {AGENT}\n")
        self.apply(self.cfg)
        self.assertFalse((self.cfg / "agents" / f"{TIER}.md").exists())
        self.assertTrue((self.cfg / "rules" / "r.md").exists())
        self.assertNotIn(AGENT, self.copy_state()["files"])

    def test_a_read_only_copy_is_skipped_and_home_claude_is_still_updated(self):
        """A copy that cannot be written stays as it is with one note; ~/.claude moves on."""
        self.apply(self.cfg)
        self.bump()
        os.chmod(self.cfg / "rules" / "r.md", 0o444)
        try:
            proc = self.run_sync(self.cfg, *APPLY)
        finally:
            os.chmod(self.cfg / "rules" / "r.md", 0o644)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(b"rule v2\n", (self.claude / "rules" / "r.md").read_bytes())
        self.assertEqual("2030.01.02-1", self.state()["version"])
        self.assertEqual(b"rule v1\n", (self.cfg / "rules" / "r.md").read_bytes())
        self.assertEqual(self.agent_body.encode("utf-8"), (self.cfg / "agents" / f"{TIER}.md").read_bytes())
        notes = self.notes(proc)
        self.assertTrue(any("rules/r.md" in n and "read-only" in n for n in notes), proc.stdout)
        self.assertEqual(sha(b"rule v1\n"), self.copy_state()["files"]["rules/r.md"])

    def test_a_failed_copy_write_does_not_roll_back_home_claude(self):
        """The folder of a copy cannot take a new file; the ~/.claude writes and the version stay."""
        self.apply(self.cfg)
        self.bump()
        os.chmod(self.cfg / "rules", 0o555)
        try:
            proc = self.run_sync(self.cfg, *APPLY)
        finally:
            os.chmod(self.cfg / "rules", 0o755)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual(b"rule v2\n", (self.claude / "rules" / "r.md").read_bytes())
        self.assertEqual(self.agent_body.encode("utf-8"), (self.claude / "agents" / f"{TIER}.md").read_bytes())
        self.assertEqual("2030.01.02-1", self.state()["version"])
        self.assertEqual(b"rule v1\n", (self.cfg / "rules" / "r.md").read_bytes())
        self.assertTrue(any("rules/r.md" in n and "not written" in n for n in self.notes(proc)), proc.stdout)

    def test_a_fifo_or_folder_at_a_copy_is_skipped_without_waiting(self):
        """Only regular files are read; a named pipe would block a read for good."""
        self.apply(self.cfg)
        self.bump()
        (self.cfg / "rules" / "r.md").unlink()
        os.mkfifo(self.cfg / "rules" / "r.md")
        (self.cfg / "commands" / "c.md").unlink()
        (self.cfg / "commands" / "c.md").mkdir()
        proc = self.apply(self.cfg)
        self.assertEqual(b"rule v2\n", (self.claude / "rules" / "r.md").read_bytes())
        notes = self.notes(proc)
        for target in ("rules/r.md", "commands/c.md"):
            self.assertTrue(any(target in n and "not a regular file" in n for n in notes), proc.stdout)

    def test_a_copy_file_that_appears_while_writing_is_not_overwritten(self):
        """A new copy is created only when nothing is there; a file that appeared is the user's."""
        sync = self.sync_module
        self.apply(None)
        plan = sync.make_plan(self.home, self.bundle)
        copy = sync.plan_copies(self.home, plan, self.cfg.resolve())
        (self.cfg / "rules").mkdir()
        (self.cfg / "rules" / "r.md").write_bytes(b"appeared\n")
        done = sync.write_copies(self.home, plan, copy)
        self.assertEqual(b"appeared\n", (self.cfg / "rules" / "r.md").read_bytes())
        self.assertNotIn("rules/r.md", done.files)
        self.assertTrue(any("rules/r.md" in n for n in done.problems), done.problems)

class UnplaceableValueTests(Base):
    """T2: a value that is not an absolute existing folder other than ~/.claude places nothing, and the home layout
    and record are the base commit's, bar the time fields (applied_at, consent_at) and the backup folder name."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.old = Path(tempfile.mkdtemp(prefix="fixedlane-base-"))
        try:
            probe = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", BASE_COMMIT + "^{commit}"],
                                   capture_output=True)
            cls.have_base = probe.returncode == 0
            if cls.have_base:
                archive = subprocess.run(["git", "-C", str(ROOT), "archive", BASE_COMMIT, "scripts"],
                                         capture_output=True, check=True)
                subprocess.run(["tar", "-x", "-C", str(cls.old)], input=archive.stdout, check=True)
        except BaseException:
            shutil.rmtree(cls.old, ignore_errors=True)
            raise

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.old, ignore_errors=True)
        super().tearDownClass()

    def run_scenario(self, name, value, script):
        """Apply, bump the version (an update that needs a backup), apply again; (stdout lines, snapshot)."""
        home = self.tmp / f"home-{name}"
        (home / ".claude").mkdir(parents=True, exist_ok=True)
        lines = []
        shutil.rmtree(self.bundle)
        (self.bundle / "files").mkdir(parents=True)
        self.agent_body, self.rule_body = agent_text(), b"rule v1\n"
        self.write_bundle()
        self.set_block(block_entry("one", "- Rule one."))
        self.set_version("2030.01.01-1")
        for step in range(2):
            if step:
                self.bump()
            proc = self.run_sync(value, *APPLY, home=home, script=script)
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            lines += [STAMP.sub("<stamp>", l) for l in proc.stdout.splitlines()]
        return lines, self.snapshot(home / ".claude")

    def test_t2_unplaceable_values_match_the_base_commit(self):
        if not self.have_base:
            self.skipTest(f"{BASE_COMMIT} is not in this clone")
        (self.tmp / "rel").mkdir()
        link = self.tmp / "link-to-claude"
        cases = {"unset": None, "empty": "", "blank": "   ", "missing": str(self.tmp / "no-such-folder"),
                 "relative": "rel", "same": str(self.tmp / "home-same" / ".claude"),
                 "link": str(link)}
        old_lines, old_snap = self.run_scenario("old", None, self.old / "scripts" / "baseline_sync.py")
        self.assertNotIn("copies", json.loads(old_snap["state/devenv-baseline.json"]))
        for name, value in cases.items():
            if name == "link":
                (self.tmp / "home-link" / ".claude").mkdir(parents=True, exist_ok=True)
                link.symlink_to(self.tmp / "home-link" / ".claude", target_is_directory=True)
            with self.subTest(case=name):
                lines, snap = self.run_scenario(name, value, SYNC)
                notes = [l for l in lines if l.startswith("copy-note:")]
                rest = [l for l in lines if not l.startswith("copy-note:")]
                self.assertEqual(old_lines, rest)
                self.assertEqual(old_snap, snap)
                if name == "unset":
                    self.assertEqual([], notes)
                else:
                    self.assertEqual(2, len(notes), notes)  # one per apply
                    self.assertTrue(all(VAR in n for n in notes), notes)

    def test_t2_an_unplaceable_value_writes_nothing_into_an_existing_folder(self):
        proc = self.apply(self.claude)  # the same folder as ~/.claude, written as a plain path
        self.assertEqual(0, proc.returncode)
        self.assertNotIn("copies", self.state())
        self.assertRegex(proc.stdout, r"(?m)^copy-note: .*same folder")

    def test_t2_a_symbolic_link_to_home_claude_is_the_same_folder(self):
        link = self.tmp / "link"
        link.symlink_to(self.claude, target_is_directory=True)
        proc = self.apply(link)
        self.assertNotIn("copies", self.state())
        self.assertRegex(proc.stdout, r"(?m)^copy-note: .*same folder")

    def test_m2_a_recorded_folder_is_refreshed_when_the_variable_cannot_place(self):
        self.apply(self.cfg)
        self.bump()
        cases = ((None, None), ("", "empty"), (str(self.tmp / "gone"), "not an existing folder"),
                 ("rel", "relative"), (str(self.claude), "same folder"))
        for n, (value, shown) in enumerate(cases):
            with self.subTest(value=value):
                self.bump(version=f"2030.02.0{n}-1", rule=f"rule for {value}\n".encode("utf-8"))
                proc = self.apply(value)
                self.assertEqual(f"rule for {value}\n".encode("utf-8"), (self.cfg / "rules" / "r.md").read_bytes())
                self.assertEqual(str(self.cfg.resolve()), self.copy_state()["root"])
                notes = [l for l in proc.stdout.splitlines() if l.startswith("copy-note:")]
                self.assertEqual(1, len(notes), proc.stdout)
                self.assertIn("recorded", notes[0])
                if shown:
                    self.assertIn(shown, notes[0])


class FollowTheRecordTests(Base):
    def test_t4_a_version_update_refreshes_the_copies_by_the_recorded_folder_only(self):
        self.apply(self.cfg)
        self.bump()
        other = self.tmp / "other"
        other.mkdir()
        with mock.patch.dict(os.environ, {VAR: str(other)}):
            notice = self.sync_module.auto_apply(self.home, self.bundle)
        self.assertEqual(self.agent_body.encode("utf-8"), (self.cfg / "agents" / f"{TIER}.md").read_bytes())
        self.assertEqual(b"rule v2\n", (self.cfg / "rules" / "r.md").read_bytes())
        self.assertEqual([], self.copy_files(other))
        self.assertEqual(str(self.cfg.resolve()), self.copy_state()["root"])
        self.assertEqual({t: sha((self.cfg / t).read_bytes()) for t in COPY_TARGETS}, self.copy_state()["files"])
        self.assertIn("2030.01.02-1", self.state()["version"])
        self.assertIn("copies", notice)

    def test_t4_without_a_record_the_update_places_no_copy_whatever_the_variable_says(self):
        self.apply(None)
        self.bump()
        with mock.patch.dict(os.environ, {VAR: str(self.cfg)}):
            self.sync_module.auto_apply(self.home, self.bundle)
        self.assertEqual([], self.copy_files())
        self.assertNotIn("copies", self.state())
        self.assertEqual(b"rule v2\n", (self.claude / "rules" / "r.md").read_bytes())

    def test_t4_a_missing_recorded_folder_is_told_and_the_home_files_are_still_updated(self):
        self.apply(self.cfg)
        shutil.rmtree(self.cfg)
        self.bump()
        notice = self.sync_module.auto_apply(self.home, self.bundle)
        self.assertFalse(self.cfg.exists())
        self.assertEqual(b"rule v2\n", (self.claude / "rules" / "r.md").read_bytes())
        self.assertIn("copies", notice)
        self.assertIn("not a folder", notice)

    def test_t4_a_hand_edited_copy_does_not_stop_the_update_of_home_claude(self):
        """The copy edited by hand stays, ~/.claude and the version move on."""
        self.apply(self.cfg)
        (self.cfg / "agents" / f"{TIER}.md").write_bytes(b"mine\n")
        self.bump()
        code, notice, err = self.auto()
        self.assertEqual(0, code, err)
        self.assertEqual(b"mine\n", (self.cfg / "agents" / f"{TIER}.md").read_bytes())
        self.assertEqual("2030.01.02-1", self.state()["version"])
        self.assertEqual(b"rule v2\n", (self.claude / "rules" / "r.md").read_bytes())
        self.assertEqual(b"rule v2\n", (self.cfg / "rules" / "r.md").read_bytes())
        self.assertNotIn("nothing written", notice)
        self.assertRegex(notice, r"1 copy problem")

    def test_t4_an_unrecorded_copy_file_does_not_stop_the_update_of_home_claude(self):
        """A same-name file the user put in the folder before the first setup."""
        (self.cfg / "rules").mkdir()
        (self.cfg / "rules" / "r.md").write_bytes(b"my workaround\n")
        self.apply(self.cfg)
        self.bump()
        code, notice, err = self.auto()
        self.assertEqual(0, code, err)
        self.assertEqual(b"rule v2\n", (self.claude / "rules" / "r.md").read_bytes())
        self.assertEqual("2030.01.02-1", self.state()["version"])
        self.assertEqual(b"my workaround\n", (self.cfg / "rules" / "r.md").read_bytes())

    def test_t4_an_unreadable_copy_never_fails_the_session_start(self):
        """A copy that cannot be read is skipped; the step does not raise."""
        self.apply(self.cfg)
        self.bump()
        os.chmod(self.cfg / "rules" / "r.md", 0)
        try:
            code, notice, err = self.auto()
        finally:
            os.chmod(self.cfg / "rules" / "r.md", 0o644)
        self.assertEqual(0, code, err)
        self.assertEqual(b"rule v2\n", (self.claude / "rules" / "r.md").read_bytes())
        self.assertEqual("2030.01.02-1", self.state()["version"])
        self.assertRegex(notice, r"1 copy problem")

    def test_t4_a_read_only_copy_does_not_stop_the_update_of_home_claude(self):
        self.apply(self.cfg)
        self.bump()
        os.chmod(self.cfg / "rules" / "r.md", 0o444)
        try:
            code, notice, err = self.auto()
        finally:
            os.chmod(self.cfg / "rules" / "r.md", 0o644)
        self.assertEqual(0, code, err)
        self.assertEqual(b"rule v2\n", (self.claude / "rules" / "r.md").read_bytes())
        self.assertEqual("2030.01.02-1", self.state()["version"])

    def test_a_new_folder_moves_the_old_record_to_old_copies(self):
        self.apply(self.cfg)
        new = self.tmp / "cfg2"
        new.mkdir()
        self.apply(new)
        state = self.state()
        self.assertEqual(str(new.resolve()), state["copies"]["root"])
        self.assertEqual(sorted(COPY_TARGETS + ("CLAUDE.md",)), self.copy_files(new))
        old = state["old_copies"]
        self.assertEqual([str(self.cfg.resolve())], [o["root"] for o in old])
        self.assertEqual(sorted(COPY_TARGETS), sorted(old[0]["files"]))
        self.assertTrue((self.cfg / "agents" / f"{TIER}.md").exists(), "an old copy is never deleted")


class GateTests(Base):
    def test_t3_a_loosened_copy_does_not_loosen_the_gate(self):
        """Regression: the pin comes from ~/.claude/agents, whatever the copy in the configuration folder says."""
        self.apply(self.cfg)
        copy = self.cfg / "agents" / f"{TIER}.md"
        self.assertTrue(copy.is_file(), "the copy is placed")
        copy.write_text(agent_text(effort="low"), encoding="utf-8")
        proj = self.tmp / "proj"
        proj.mkdir()
        subprocess.run(["git", "init", "-q", str(proj)], check=True)

        def gate(effort):
            data = {"session_id": "00000000-0000-4000-8000-0000000000ag", "cwd": str(proj),
                    "hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": "toolu_1",
                    "tool_input": {"description": "d", "prompt": "p", "subagent_type": TIER,
                                   "model": "sonnet", "effort": effort}}
            env = self.env_with(self.cfg)
            env.pop("CLAUDE_CODE_SUBAGENT_MODEL", None)
            env.pop("CLAUDE_CODE_SUBAGENT_MODEL_FORCE", None)
            proc = subprocess.run([sys.executable, str(HOOK_AGENT), "--root", str(self.claude)],
                                  input=json.dumps(data), capture_output=True, text=True, encoding="utf-8",
                                  cwd=str(proj), env=env, timeout=60)
            self.assertEqual(0, proc.returncode, proc.stderr)
            out = json.loads(proc.stdout) if proc.stdout.strip() else {}
            return (out.get("hookSpecificOutput") or {}).get("permissionDecision"), out

        # the copy says `low`; a call that follows the copy is refused by the ~/.claude pin `high`
        decision, out = gate("low")
        self.assertEqual("deny", decision, out)
        decision, out = gate("high")
        self.assertNotEqual("deny", decision, out)


class DoctorCopyTests(Base):
    def setUp(self):
        super().setUp()
        self.doctor = load(DOCTOR, "doctor_for_fixedlane")

    def lines(self, value=None):
        """The doctor's default output lines of the baseline-drift check (PASS lines folded away)."""
        ctx = self.doctor.Context(home=self.home, cwd=self.tmp, python=sys.executable, plugin_root=self.plugin)
        env = {VAR: str(value)} if value is not None else {}
        with mock.patch.dict(os.environ, env):
            results, internal = self.doctor.guarded("baseline-drift", lambda: self.doctor.check_baseline_drift(ctx))
        self.assertFalse(internal, results)
        self.assertTrue(all(r.id == "baseline-drift" for r in results))
        rendered = self.doctor.render(results)
        return [l for l in rendered if not l.startswith("DOCTOR summary")], results

    def test_a_clean_install_with_copies_has_nothing_to_show(self):
        self.apply(self.cfg)
        shown, results = self.lines()
        self.assertEqual([], shown)
        self.assertEqual(["PASS"], [r.status for r in results])

    def test_t5_an_edited_copy_is_one_warn_line_that_says_it_is_a_copy(self):
        self.apply(self.cfg)
        (self.cfg / "agents" / f"{TIER}.md").write_bytes(b"mine\n")
        shown, results = self.lines()
        mine = [l for l in shown if AGENT in l]
        self.assertEqual(1, len(mine), shown)
        self.assertRegex(mine[0], r"^DOCTOR baseline-drift WARN ")
        self.assertIn("copy", mine[0])
        self.assertIn("differs", mine[0])
        self.assertEqual(1, len(shown), shown)

    def test_t5_a_deleted_copy_is_reported_missing(self):
        self.apply(self.cfg)
        (self.cfg / "rules" / "r.md").unlink()
        shown, _ = self.lines()
        self.assertEqual(1, len(shown), shown)
        self.assertIn("rules/r.md", shown[0])
        self.assertIn("missing", shown[0])

    def test_t5_a_copy_older_than_the_bundle_is_reported_at_the_same_version(self):
        self.apply(self.cfg)
        self.rule_body = b"rule v2\n"
        self.write_bundle()
        shown, _ = self.lines()
        copy_lines = [l for l in shown if "copy" in l]
        self.assertEqual(1, len(copy_lines), shown)
        self.assertIn("rules/r.md", copy_lines[0])
        self.assertIn("older", copy_lines[0])

    def test_t5_a_missing_block_in_the_config_claude_md_is_reported(self):
        self.apply(self.cfg)
        (self.cfg / "CLAUDE.md").write_bytes(b"mine\n")
        shown, _ = self.lines()
        self.assertEqual(1, len(shown), shown)
        self.assertIn("CLAUDE.md", shown[0])

    def test_t5_every_copy_problem_has_its_own_line_and_none_is_cut(self):
        self.apply(self.cfg)
        for target in COPY_TARGETS:
            (self.cfg / target).write_bytes(b"changed\n")
        shown, _ = self.lines()
        self.assertEqual(3, len(shown), shown)
        for target in COPY_TARGETS:
            self.assertEqual(1, sum(target in l for l in shown), shown)
        self.assertTrue(all(len(l) < 600 for l in shown))

    def test_t5_a_changed_root_leaves_an_old_copy_line(self):
        self.apply(self.cfg)
        new = self.tmp / "cfg2"
        new.mkdir()
        self.apply(new)
        shown, _ = self.lines()
        self.assertEqual(1, len(shown), shown)
        self.assertIn("old copy", shown[0])
        self.assertIn(str(self.cfg.resolve()), shown[0])

    def test_t5_a_recorded_folder_that_is_gone_is_reported(self):
        self.apply(self.cfg)
        shutil.rmtree(self.cfg)
        shown, _ = self.lines()
        self.assertEqual(1, len(shown), shown)
        self.assertIn("not a folder", shown[0])

    def test_l4_the_doctor_never_reads_the_variable(self):
        self.apply(self.cfg)
        other = self.tmp / "other-folder"
        other.mkdir()
        (self.cfg / "agents" / f"{TIER}.md").write_bytes(b"mine\n")
        shown, _ = self.lines(value=other)
        self.assertTrue(shown)
        self.assertNotIn("other-folder", "\n".join(shown))
        self.assertEqual([], self.copy_files(other))

    def test_without_a_copy_record_the_check_is_the_one_pair_it_was(self):
        self.apply(None)
        ctx = self.doctor.Context(home=self.home, cwd=self.tmp, python=sys.executable, plugin_root=self.plugin)
        with mock.patch.dict(os.environ, {VAR: str(self.cfg)}):
            out = self.doctor.check_baseline_drift(ctx)
        self.assertIsInstance(out, tuple)
        self.assertEqual("PASS", out[0])
        self.assertEqual([], self.copy_files())


class PathCheckTests(Base):
    """The variable and the recorded folder go through one check before anything is written."""

    def test_a_value_with_spaces_at_the_end_is_kept_as_written(self):
        spaced = self.tmp / "cfg "
        spaced.mkdir()
        self.apply(str(spaced))
        self.assertEqual(sorted(COPY_TARGETS + ("CLAUDE.md",)), self.copy_files(spaced))
        self.assertEqual([], self.copy_files(self.cfg))

    def test_a_value_through_a_missing_folder_places_nothing(self):
        proc = self.apply(str(self.tmp / "missing" / ".." / "cfg"))
        self.assertEqual([], self.copy_files())
        self.assertNotIn("copies", self.state())
        self.assertTrue(any("not an existing folder" in n for n in self.notes(proc)), proc.stdout)

    def test_another_spelling_of_home_claude_is_the_same_folder(self):
        other = self.home / ".CLAUDE"
        if not other.exists():
            self.skipTest("this file system tells letter case apart")
        proc = self.apply(str(other))
        self.assertNotIn("copies", self.state())
        self.assertTrue(any("same folder" in n for n in self.notes(proc)), proc.stdout)

    def test_a_value_that_is_a_link_to_another_folder_places_nothing(self):
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        link = self.tmp / "cfg-link"
        link.symlink_to(elsewhere, target_is_directory=True)
        proc = self.apply(str(link))
        self.assertEqual([], self.copy_files(elsewhere))
        self.assertNotIn("copies", self.state())
        self.assertTrue(any("symbolic link" in n for n in self.notes(proc)), proc.stdout)

    def test_a_recorded_folder_replaced_by_a_link_is_not_followed(self):
        for target in ("elsewhere", "home"):
            with self.subTest(target=target):
                self.apply(self.cfg)
                self.bump(version=f"2030.03.0{len(target)}-1")
                shutil.rmtree(self.cfg)
                dest = self.claude if target == "home" else self.tmp / "elsewhere"
                dest.mkdir(exist_ok=True)
                self.cfg.symlink_to(dest, target_is_directory=True)
                try:
                    before = self.copy_files(dest)
                    code, notice, err = self.auto()
                    self.assertEqual(0, code, err)
                    self.assertIn("copies not refreshed", notice)
                    self.assertEqual(self.agent_body.encode("utf-8"),
                                     (self.claude / "agents" / f"{TIER}.md").read_bytes())
                    if target == "elsewhere":
                        self.assertEqual(before, self.copy_files(dest))
                    else:
                        self.assertFalse((self.claude / "CLAUDE.md").read_text(encoding="utf-8").count(
                            "DEVENV:START") > 1)
                    proc = self.apply(None)
                    if target == "elsewhere":
                        self.assertEqual(before, self.copy_files(dest))
                    self.assertTrue(any("copies not refreshed" in n for n in self.notes(proc)), proc.stdout)
                finally:
                    self.cfg.unlink()
                    self.cfg.mkdir()
                    if target == "elsewhere":
                        shutil.rmtree(dest)

    def test_a_damaged_record_never_writes_into_the_working_folder(self):
        for root in ("", "relative", "  "):
            with self.subTest(root=root):
                self.apply(self.cfg)
                self.bump(version=f"2030.04.0{len(root)}-1")
                (self.tmp / "relative").mkdir(exist_ok=True)
                self.set_copy_root(root)
                before = sorted(p.name for p in self.tmp.iterdir())
                code, notice, err = self.auto()
                self.assertEqual(0, code, err)
                self.assertEqual(before, sorted(p.name for p in self.tmp.iterdir()))
                self.assertEqual([], list((self.tmp / "relative").iterdir()))
                self.assertIn("copies not refreshed", notice)
                self.assertEqual(b"rule v2\n", (self.claude / "rules" / "r.md").read_bytes())
                self.set_copy_root(str(self.cfg.resolve()))


class VariableReadTests(Base):
    """The variable is read by the setup apply alone."""

    class Spy(dict):
        def __init__(self, data):
            super().__init__(data)
            self.reads = 0

        def _seen(self, key):
            if key == VAR:
                self.reads += 1

        def get(self, key, default=None):
            self._seen(key)
            return super().get(key, default)

        def __getitem__(self, key):
            self._seen(key)
            return super().__getitem__(key)

        def __contains__(self, key):
            self._seen(key)
            return super().__contains__(key)

    def spy(self, value):
        data = dict(os.environ)
        data.update({VAR: str(value), "HOME": str(self.home), "USERPROFILE": str(self.home)})
        return self.Spy(data)

    def main(self, *argv):
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            return self.sync_module.main(list(argv))

    def test_the_variable_is_read_zero_times_outside_the_setup_apply(self):
        self.apply(self.cfg)  # a record, so every path has copies to look at
        self.bump()
        other = self.tmp / "other"
        other.mkdir()
        doctor = load(DOCTOR, "doctor_for_fixedlane_reads")
        ctx = doctor.Context(home=self.home, cwd=self.tmp, python=sys.executable, plugin_root=self.plugin)
        runs = {
            "dry-run": lambda: self.main("--bundle", str(self.bundle), "--groups", "delegation"),
            "doctor": lambda: (doctor.check_baseline_drift(ctx), self.sync_module.copy_drift(self.home, self.bundle)),
            # the session start before the explicit home: once that applied the new version, auto_apply has no work
            "session start": lambda: self.assertIsNotNone(self.sync_module.auto_apply(self.home, self.bundle)),
            "explicit home": lambda: self.main("--home", str(self.home), "--bundle", str(self.bundle), *APPLY),
        }
        for name, run in runs.items():
            with self.subTest(path=name):
                spy = self.spy(other)
                with mock.patch.object(os, "environ", spy):
                    run()
                self.assertEqual(0, spy.reads, name)
                self.assertEqual([], self.copy_files(other))

    def test_the_setup_apply_reads_the_variable(self):
        """The spy above sees a read: the setup apply's own one."""
        spy = self.spy(self.cfg)
        with mock.patch.object(os, "environ", spy):
            folder, _ = self.sync_module.copy_target(self.home, {}, read_env=True)
        self.assertEqual(1, spy.reads)
        self.assertEqual(self.cfg.resolve(), folder)

    def test_an_explicit_home_writes_no_copy_even_with_a_record(self):
        """An explicit home places no copy, by the variable or by the record."""
        self.apply(self.cfg)
        (self.cfg / "rules" / "r.md").unlink()
        self.bump()
        proc = subprocess.run([sys.executable, str(SYNC), "--home", str(self.home), "--bundle", str(self.bundle),
                               *APPLY], capture_output=True, text=True, encoding="utf-8",
                              env=self.env_with(self.cfg), cwd=str(self.tmp), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertFalse((self.cfg / "rules" / "r.md").exists())
        self.assertEqual(agent_text().encode("utf-8"), (self.cfg / "agents" / f"{TIER}.md").read_bytes())
        self.assertNotIn("copy", proc.stdout)


class RecordTests(Base):
    """What the record keeps and when a folder is adopted or retired."""

    def test_a_folder_where_nothing_was_placed_does_not_replace_the_record(self):
        self.apply(self.cfg)
        new = self.tmp / "cfg2"
        (new / "rules").mkdir(parents=True)
        (new / "commands").mkdir()
        (new / "rules" / "r.md").write_bytes(b"theirs\n")
        (new / "commands" / "c.md").write_bytes(b"theirs\n")
        proc = self.apply(new, "--apply", "--groups", "none", "--select-none")
        state = self.state()
        self.assertEqual(str(self.cfg.resolve()), state["copies"]["root"])
        self.assertNotIn("old_copies", state)
        self.assertTrue(any("nothing" in n and "cfg2" in n for n in self.notes(proc)), proc.stdout)

    def test_an_old_folder_keeps_its_block_and_the_doctor_sees_a_block_alone(self):
        self.apply(self.cfg)
        for target in COPY_TARGETS:
            (self.cfg / target).unlink()
        new = self.tmp / "cfg2"
        new.mkdir()
        self.apply(new)
        old = self.state()["old_copies"]
        self.assertIn("block_hash", old[0])
        lines = self.sync_module.copy_drift(self.home, self.bundle)
        self.assertTrue(any("old copy" in l and "CLAUDE.md block" in l for l in lines), lines)

    def test_a_recorded_copy_replaced_by_a_link_is_a_doctor_warning(self):
        self.apply(self.cfg)
        elsewhere = self.tmp / "elsewhere.md"
        elsewhere.write_bytes(b"x\n")
        (self.cfg / "rules" / "r.md").unlink()
        (self.cfg / "rules" / "r.md").symlink_to(elsewhere)
        lines = self.sync_module.copy_drift(self.home, self.bundle)
        self.assertTrue(any("rules/r.md" in l and "symbolic link" in l for l in lines), lines)

    def test_a_gone_folder_is_retired_by_setup_and_the_doctor_says_how(self):
        self.apply(self.cfg)
        shutil.rmtree(self.cfg)
        lines = self.sync_module.copy_drift(self.home, self.bundle)
        self.assertEqual(1, len(lines), lines)
        self.assertIn("/devenv:setup", lines[0])
        proc = self.apply(None)
        state = self.state()
        self.assertNotIn("copies", state)
        self.assertEqual([str(self.cfg.resolve())], [o["root"] for o in state["old_copies"]])
        self.assertTrue(any("old_copies" in n for n in self.notes(proc)), proc.stdout)
        self.assertEqual([], self.sync_module.copy_drift(self.home, self.bundle))

    def test_the_session_start_never_retires_a_gone_folder(self):
        self.apply(self.cfg)
        shutil.rmtree(self.cfg)
        self.bump()
        code, _, err = self.auto()
        self.assertEqual(0, code, err)
        self.assertIn("copies", self.state())


class EveryPathTests(Base):
    """Every path that reaches a copy function (the apply's copy step, the dry-run, the doctor, the variable check,
    the SessionStart step) turns a copy fault into one line; the ~/.claude results stay what they are without it."""

    COPY_LINE = re.compile(r"^(copies |copy |copy-note:|copy backup )")

    def unsearchable(self):
        """The recorded folder cannot be searched (mode 000)."""
        self.apply(self.cfg)
        os.chmod(self.cfg, 0)
        self.addCleanup(os.chmod, self.cfg, 0o755)

    def nul_record(self):
        """A hand-damaged record whose folder holds a NUL character."""
        self.apply(self.cfg)
        self.set_copy_root(str(self.cfg.resolve()) + "\x00x")

    def home_lines(self, proc):
        return [l for l in proc.stdout.splitlines() if not self.COPY_LINE.match(l)]

    def test_the_dry_run_keeps_its_home_lines_and_exit_code(self):
        for name, damage in (("unsearchable", self.unsearchable), ("nul", self.nul_record)):
            with self.subTest(input=name):
                damage()
                self.bump(version=f"2030.05.0{len(name)}-1")
                proc = self.run_sync(None, "--groups", "delegation", "--select", "one")
                plain = self.run_sync(None, "--groups", "delegation", "--select", "one",
                                      extra=("--home", str(self.home)))
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                self.assertEqual(self.home_lines(plain), self.home_lines(proc))
                said = [l for l in proc.stdout.splitlines() if self.COPY_LINE.match(l) and "cfg" in l]
                self.assertTrue(said, proc.stdout)
                if name == "unsearchable":  # each copy is its own skip, not one fault for the whole folder
                    self.assertRegex(proc.stdout, r"(?m)^copy skipped " + re.escape(AGENT) + " ")
                os.chmod(self.cfg, 0o755)
                self.set_copy_root(str(self.cfg.resolve()))

    def test_the_doctor_keeps_the_home_result_and_warns_once_for_the_copies(self):
        doctor = load(DOCTOR, "doctor_for_fixedlane_paths")
        ctx = doctor.Context(home=self.home, cwd=self.tmp, python=sys.executable, plugin_root=self.plugin)
        for name, damage in (("unsearchable", self.unsearchable), ("nul", self.nul_record)):
            with self.subTest(input=name):
                damage()
                results, internal = doctor.guarded("baseline-drift", lambda: doctor.check_baseline_drift(ctx))
                self.assertFalse(internal, [r.evidence for r in results])
                home = self.sync_module.drift(self.home, self.bundle)
                self.assertEqual(home[0], results[0].status, [r.evidence for r in results])
                self.assertTrue(any(r.status == "WARN" and "cop" in r.evidence for r in results[1:]),
                                [r.evidence for r in results])
                if name == "unsearchable":
                    self.assertTrue(any(AGENT in r.evidence and "skipped" in r.evidence for r in results[1:]),
                                    [r.evidence for r in results])
                os.chmod(self.cfg, 0o755)
                self.set_copy_root(str(self.cfg.resolve()))

    def test_the_session_start_still_tells_the_home_update(self):
        for name, damage in (("unsearchable", self.unsearchable), ("nul", self.nul_record)):
            with self.subTest(input=name):
                damage()
                self.bump(version=f"2030.06.0{len(name)}-1", rule=f"rule for {name}\n".encode("utf-8"))
                code, notice, err = self.auto()
                self.assertEqual(0, code, err)
                self.assertIn("applied", notice)
                self.assertEqual(self.version, self.state()["version"])
                os.chmod(self.cfg, 0o755)
                self.set_copy_root(str(self.cfg.resolve()))

    def test_the_apply_keeps_its_home_lines_and_exit_code(self):
        cases = (("unsearchable", self.unsearchable, None), ("nul", self.nul_record, None),
                 ("unknown user", lambda: None, "~nosuchuser9" + "/cfg"))
        for name, damage, value in cases:
            with self.subTest(input=name):
                damage()
                self.bump(version=f"2030.07.0{len(name)}-1")
                proc = self.run_sync(value, *APPLY)
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                self.assertRegex(proc.stdout, r"^baseline apply version=")
                self.assertTrue(self.notes(proc), proc.stdout)
                self.assertEqual(self.version, self.state()["version"])
                os.chmod(self.cfg, 0o755)
                if "copies" in self.state():
                    self.set_copy_root(str(self.cfg.resolve()))

    def main(self, *argv):
        """baseline_sync.main in this process with HOME set to the temporary home; (exit code, stdout)."""
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        self.assertEqual(self.home, Path.home())  # never the real home folder
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.sync_module.main(list(argv))
        out.flush()
        err.flush()
        return code, out.buffer.getvalue().decode("utf-8") + err.buffer.getvalue().decode("utf-8")

    def test_a_fault_in_a_copy_function_is_one_line_on_every_path(self):
        """Each path keeps its own guard: a fault injected into a copy function is one line there."""
        sync = self.sync_module
        self.apply(self.cfg)
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home), VAR: str(self.cfg)}
        fault = RuntimeError("injected fault")
        with mock.patch.dict(os.environ, env):
            with self.subTest(path="dry-run"), mock.patch.object(sync, "plan_copies", side_effect=fault):
                code, out = self.main("--bundle", str(self.bundle), "--groups", "delegation", "--select", "one")
                self.assertEqual(0, code, out)
                self.assertRegex(out, r"^baseline dry-run ")
                self.assertRegex(out, r"(?m)^copy-note: .*injected fault")
            with self.subTest(path="setup apply, variable check"), \
                    mock.patch.object(sync, "check_root", side_effect=fault):
                self.bump(version="2030.08.01-1", rule=b"rule a\n")
                code, out = self.main("--bundle", str(self.bundle), *APPLY)
                self.assertEqual(0, code, out)
                self.assertRegex(out, r"(?m)^copy-note: .*injected fault")
                self.assertEqual("2030.08.01-1", self.state()["version"])
            with self.subTest(path="setup apply, copy step"), \
                    mock.patch.object(sync, "plan_copies", side_effect=fault):
                self.bump(version="2030.08.02-1", rule=b"rule b\n")
                code, out = self.main("--bundle", str(self.bundle), *APPLY)
                self.assertEqual(0, code, out)
                self.assertRegex(out, r"(?m)^copy-note: .*injected fault")
            with self.subTest(path="session start"), mock.patch.object(sync, "plan_copies", side_effect=fault):
                self.bump(version="2030.08.03-1", rule=b"rule c\n")
                notice = sync.auto_apply(self.home, self.bundle)
                self.assertIn("applied", notice)
                self.assertIn("injected fault", notice)
                self.assertEqual("2030.08.03-1", self.state()["version"])
            with self.subTest(path="doctor"):
                doctor = load(DOCTOR, "doctor_for_fixedlane_fault")
                ctx = doctor.Context(home=self.home, cwd=self.tmp, python=sys.executable, plugin_root=self.plugin)
                home = sync.drift(self.home, self.bundle)
                with mock.patch.object(sync, "plan_copies", side_effect=fault), \
                        mock.patch.object(doctor, "sibling", lambda name: sync):
                    results, internal = doctor.guarded("baseline-drift", lambda: doctor.check_baseline_drift(ctx))
                self.assertFalse(internal, [r.evidence for r in results])
                self.assertEqual(home[0], results[0].status)
                self.assertTrue(any("injected fault" in r.evidence for r in results[1:]), [r.evidence for r in results])


class FolderMovedBehindALinkTests(Base):
    """The recorded folder was moved and a link left at the old place."""

    def setUp(self):
        super().setUp()
        self.apply(self.cfg)
        self.moved = self.tmp / "cfg-moved"
        self.cfg.rename(self.moved)
        self.cfg.symlink_to(self.moved, target_is_directory=True)

    def test_the_doctor_says_how_to_settle_a_recorded_folder_that_is_a_link(self):
        lines = self.sync_module.copy_drift(self.home, self.bundle)
        self.assertEqual(1, len(lines), lines)
        self.assertIn("symbolic link", lines[0])
        self.assertIn(f"/devenv:setup with {VAR} set to the folder", lines[0])

    def test_an_old_folder_that_is_a_link_to_the_current_one_is_not_an_old_copy(self):
        self.apply(self.moved)
        state = self.state()
        self.assertEqual(str(self.moved.resolve()), state["copies"]["root"])
        self.assertEqual([str(self.cfg)], [o["root"] for o in state["old_copies"]])
        self.assertEqual([], self.sync_module.copy_drift(self.home, self.bundle))


class PathSpellingTests(Base):
    """A recorded or current folder is judged on the characters as written (os.path.lexists and os.path.samefile did
    not normalise them; pathlib drops a closing "/" and "/.", and from Python 3.12 turns "" into ".")."""

    def gone(self, root):
        return self.sync_module.gone_root({"copies": {"root": root}})

    def test_a_closing_slash_after_a_broken_link_is_the_same_as_os_path_lexists(self):
        link = self.tmp / "broken"
        link.symlink_to(self.tmp / "nowhere")
        for text in (str(link), str(link) + "/"):
            with self.subTest(root=text):
                self.assertEqual(not os.path.lexists(text), self.gone(text))

    def test_a_closing_slash_after_a_regular_file_is_the_same_as_os_path_lexists(self):
        plain = self.tmp / "plain"
        plain.write_bytes(b"x")
        for text in (str(plain), str(plain) + "/", str(plain) + "/."):
            with self.subTest(root=text):
                self.assertEqual(not os.path.lexists(text), self.gone(text))

    def old_folder_state(self, now):
        old = self.tmp / "old"
        old.mkdir()
        (old / "f.md").write_bytes(b"x")
        cell = {"root": str(old), "files": {"f.md": {}}}
        return old, {"copies": {"root": now, "files": {}}, "old_copies": [cell]}

    def test_an_empty_current_folder_is_not_the_working_folder_python_312_and_later(self):
        # os.stat("") fails, so an old folder that is the working folder is still an old copy; Path.samefile("")
        # asked for "." from Python 3.12 on, which hid the warning
        old, state = self.old_folder_state("")
        here = Path.cwd()
        os.chdir(old)
        try:
            lines = self.sync_module.old_copy_lines(state, self.home)
        finally:
            os.chdir(here)
        self.assertEqual(1, len(lines), lines)
        self.assertIn("old copy left at", lines[0])

    def test_the_same_folder_spelled_with_a_closing_slash_is_not_an_old_copy(self):
        old, state = self.old_folder_state("")
        state["copies"]["root"] = str(old) + "/"
        self.assertEqual([], self.sync_module.old_copy_lines(state, self.home))

    def test_create_new_refuses_a_file_that_is_there_and_leaves_its_bytes(self):
        target = self.tmp / "there.md"
        target.write_bytes(b"mine\n")
        with self.assertRaises(FileExistsError):
            self.sync_module.create_new(target, b"theirs\n", None)
        self.assertEqual(b"mine\n", target.read_bytes())


if __name__ == "__main__":
    unittest.main()
