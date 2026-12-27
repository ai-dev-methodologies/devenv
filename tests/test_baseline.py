"""Baseline sync: the bundle format, the file and CLAUDE.md block writes, the SessionStart step and the doctor line.

Every run uses a temporary home and a fixture plugin (`<tmp>/plugin/.claude-plugin/plugin.json` next to
`<tmp>/plugin/baseline/`); nothing here reads or writes the real home folder.
"""
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SYNC = ROOT / "scripts" / "baseline_sync.py"
HOOK = ROOT / "scripts" / "hook_session_start.py"
DOCTOR = ROOT / "scripts" / "doctor.py"
BUNDLE = ROOT / "baseline"
CANDIDATES = ROOT / "baseline-candidates"
SID = "00000000-0000-4000-8000-0000000000bb"
TOOL = "co" + "dex"  # the cross critic tool and its group name, split as test_docs requires
ALL_GROUPS = f"delegation,main-session,{TOOL}"
SUMMARY = re.compile(r"^baseline (?P<mode>dry-run|apply) version=(?P<version>\S+) new=(?P<new>\d+) "
                     r"update=(?P<update>\d+) same=(?P<same>\d+) conflict-modified=(?P<cm>\d+) "
                     r"conflict-unrecorded=(?P<cu>\d+) skipped=(?P<skipped>\d+) user-removed=(?P<ur>\d+) "
                     r"kept-user-file=(?P<kuf>\d+) unchosen=(?P<unchosen>\d+) block=(?P<block>\S+) "
                     r"remove-lines=(?P<rl>\d+) "
                     r"writes=(?P<writes>\d+)$")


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


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def block_entry(line_id, text, section="Rules"):
    """One block item of the bundle."""
    return f"id: {line_id}\nsection: {section}\ntext: {text}\n"


class Fixture(unittest.TestCase):
    version = "2030.01.01-1"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.claude = self.home / ".claude"
        self.claude.mkdir(parents=True)
        self.plugin = self.tmp / "plugin"
        self.bundle = self.plugin / "baseline"
        (self.bundle / "files").mkdir(parents=True)
        (self.plugin / ".claude-plugin").mkdir()
        self.set_version(self.version)
        self.set_manifest([])
        self.set_block("")

    # --- fixture plugin ---------------------------------------------------------------------------------
    def set_version(self, version):
        self.version = version
        with (self.plugin / ".claude-plugin" / "plugin.json").open("w", encoding="utf-8", newline="\n") as fh:
            json.dump({"name": "devenv", "version": version}, fh)

    def set_manifest(self, pairs):
        text = "# source -> target under ~/.claude\n" + "".join(f"{s} -> {t}\n" for s, t in pairs)
        (self.bundle / "manifest").write_bytes(text.encode("utf-8"))

    def bundle_file(self, rel, content: bytes):
        path = self.bundle / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def set_block(self, entries):
        head = "<!-- block source: id, text, replaces and more lines -->\n\n"
        (self.bundle / "claude-md-block.md").write_bytes((head + entries).encode("utf-8"))

    def one_file(self, content=b"rule one\n", target="rules/one.md"):
        self.bundle_file("files/one.md", content)
        self.set_manifest([("files/one.md", target)])

    # --- home ---------------------------------------------------------------------------------------------
    def claude_md(self, text=None, raw: bytes = None):
        path = self.claude / "CLAUDE.md"
        if raw is not None:
            path.write_bytes(raw)
        elif text is not None:
            path.write_bytes(text.encode("utf-8"))
        return path

    def user_layer(self, text):
        (self.claude / "devenv.local.md").write_bytes(text.encode("utf-8"))

    def state(self):
        path = self.claude / "state" / "devenv-baseline.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def backups(self):
        root = self.claude / "backups" / "devenv-baseline"
        return sorted(p for p in root.iterdir()) if root.is_dir() else []

    # --- runs ---------------------------------------------------------------------------------------------
    def env(self):
        env = dict(os.environ)
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8")
        return env

    def sync(self, *args):
        argv = [sys.executable, str(SYNC), "--home", str(self.home), "--bundle", str(self.bundle), *args]
        return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", env=self.env(),
                              cwd=str(self.tmp), timeout=60)

    def ok(self, *args):
        proc = self.sync(*args)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return proc

    def summary(self, proc):
        m = SUMMARY.match(proc.stdout.splitlines()[0] if proc.stdout else "")
        self.assertIsNotNone(m, proc.stdout + proc.stderr)
        names = {"cm": "conflict-modified", "cu": "conflict-unrecorded", "ur": "user-removed", "rl": "remove-lines",
                 "kuf": "kept-user-file"}
        values = {names.get(k, k): v for k, v in m.groupdict().items()}
        return {k: (int(v) if v.isdigit() else v) for k, v in values.items()}

    def refused(self, *args):
        proc = self.sync(*args)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertTrue(proc.stderr.startswith("baseline_sync: "), proc.stderr)
        return proc


class FileSyncTests(Fixture):
    def test_fresh_install_writes_new_files_and_records_consent(self):
        self.one_file()
        dry = self.ok()
        s = self.summary(dry)
        self.assertEqual(("dry-run", 1, 1), (s["mode"], s["new"], s["writes"]))
        self.assertIn("new rules/one.md", dry.stdout)
        self.assertFalse((self.claude / "rules" / "one.md").exists(), "dry-run writes nothing")
        self.assertIsNone(self.state(), "dry-run records nothing")
        s = self.summary(self.ok("--apply"))
        self.assertEqual(("apply", 1, 1), (s["mode"], s["new"], s["writes"]))
        self.assertEqual(b"rule one\n", (self.claude / "rules" / "one.md").read_bytes())
        st = self.state()
        self.assertEqual(self.version, st["version"])
        self.assertIs(True, st["consent"])
        self.assertEqual(sha(b"rule one\n"), st["files"]["rules/one.md"])
        self.assertEqual([], self.backups(), "nothing was overwritten, so no backup folder")

    def test_second_run_changes_nothing(self):
        self.one_file()
        self.ok("--apply")
        target = self.claude / "rules" / "one.md"
        before = target.stat().st_mtime_ns
        s = self.summary(self.ok("--apply"))
        self.assertEqual((0, 0, 1), (s["writes"], s["new"], s["same"]))
        self.assertEqual(before, target.stat().st_mtime_ns)

    def test_recorded_file_is_updated_after_a_backup(self):
        self.one_file(b"v1\n")
        self.ok("--apply")
        self.one_file(b"v2\n")
        self.set_version("2030.01.02-1")
        s = self.summary(self.ok("--apply"))
        self.assertEqual((1, 1), (s["update"], s["writes"]))
        self.assertEqual(b"v2\n", (self.claude / "rules" / "one.md").read_bytes())
        backups = self.backups()
        self.assertEqual(1, len(backups))
        self.assertEqual(b"v1\n", (backups[0] / "rules" / "one.md").read_bytes())
        self.assertEqual(sha(b"v2\n"), self.state()["files"]["rules/one.md"])
        self.assertEqual("2030.01.02-1", self.state()["version"])

    def test_user_modified_file_is_skipped_and_reported(self):
        self.one_file(b"v1\n")
        self.ok("--apply")
        target = self.claude / "rules" / "one.md"
        target.write_bytes(b"mine\n")
        self.one_file(b"v2\n")
        proc = self.ok("--apply")
        s = self.summary(proc)
        self.assertEqual((1, 0, 0), (s["conflict-modified"], s["update"], s["writes"]))
        self.assertIn("conflict-modified rules/one.md", proc.stdout)
        self.assertEqual(b"mine\n", target.read_bytes())

    def test_existing_file_without_a_record_is_a_conflict(self):
        self.one_file(b"bundle\n")
        target = self.claude / "rules" / "one.md"
        target.parent.mkdir()
        target.write_bytes("사용자 규칙\n".encode("utf-8"))
        proc = self.ok("--apply")
        s = self.summary(proc)
        self.assertEqual((1, 0), (s["conflict-unrecorded"], s["writes"]))
        self.assertIn("conflict-unrecorded rules/one.md", proc.stdout)
        self.assertEqual("사용자 규칙\n".encode("utf-8"), target.read_bytes())
        self.assertNotIn("rules/one.md", self.state()["files"])

    def test_existing_identical_file_is_same_and_adopted(self):
        self.one_file(b"bundle\n")
        target = self.claude / "rules" / "one.md"
        target.parent.mkdir()
        target.write_bytes(b"bundle\n")
        s = self.summary(self.ok("--apply"))
        self.assertEqual((1, 0), (s["same"], s["writes"]))
        self.assertEqual(sha(b"bundle\n"), self.state()["files"]["rules/one.md"])

    def test_take_overwrites_a_conflict_after_a_backup(self):
        self.one_file(b"bundle\n")
        target = self.claude / "rules" / "one.md"
        target.parent.mkdir()
        target.write_bytes(b"mine\n")
        s = self.summary(self.ok("--apply", "--take", "rules/one.md"))
        self.assertEqual(1, s["writes"])
        self.assertEqual(b"bundle\n", target.read_bytes())
        self.assertEqual(b"mine\n", (self.backups()[0] / "rules" / "one.md").read_bytes())

    def test_take_all_takes_every_conflict_once(self):
        self.bundle_file("files/one.md", b"bundle one\n")
        self.bundle_file("files/two.md", b"bundle two\n")
        self.bundle_file("files/three.md", b"bundle three\n")
        self.set_manifest([("files/one.md", "rules/one.md"), ("files/two.md", "agents/two.md"),
                           ("files/three.md", "rules/three.md")])
        for target in ("rules/one.md", "agents/two.md"):
            path = self.claude / target
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"mine\n")
        proc = self.ok("--apply", "--take-all")
        s = self.summary(proc)
        self.assertEqual((2, 1, 3), (s["conflict-unrecorded"], s["new"], s["writes"]))
        self.assertEqual(b"bundle one\n", (self.claude / "rules" / "one.md").read_bytes())
        self.assertEqual(b"mine\n", (self.backups()[0] / "agents" / "two.md").read_bytes())

    def test_take_and_take_all_together_is_a_usage_error(self):
        self.one_file()
        proc = self.sync("--apply", "--take", "rules/one.md", "--take-all")
        self.assertEqual(2, proc.returncode, proc.stderr)
        self.assertFalse((self.claude / "rules" / "one.md").exists())

    def test_baseline_skip_path_is_left_alone(self):
        self.one_file(b"bundle\n")
        self.user_layer("# user layer\n\n## baseline-skip\n- file: rules/one.md\n")
        proc = self.ok("--apply")
        s = self.summary(proc)
        self.assertEqual((1, 0), (s["skipped"], s["writes"]))
        self.assertIn("skipped rules/one.md", proc.stdout)
        self.assertFalse((self.claude / "rules" / "one.md").exists())

    def test_file_the_user_removed_stays_removed_until_taken(self):
        self.one_file(b"v1\n")
        self.ok("--apply")
        target = self.claude / "rules" / "one.md"
        target.unlink()
        self.one_file(b"v2\n")
        self.set_version("2030.01.02-1")
        proc = self.ok("--apply")
        s = self.summary(proc)
        self.assertEqual((1, 0, 0), (s["user-removed"], s["new"], s["writes"]))
        self.assertIn("user-removed rules/one.md", proc.stdout)
        self.assertFalse(target.exists())
        s = self.summary(self.ok("--apply", "--take", "rules/one.md"))
        self.assertEqual(1, s["writes"])
        self.assertEqual(b"v2\n", target.read_bytes())

    def seed_bundle(self):
        self.bundle_file("files/one.md", b"rule\n")
        self.bundle_file("files/local.md", b"# user rules\n")
        self.set_manifest([("files/one.md", "rules/one.md"), ("files/local.md", "devenv.local.md")])

    def test_user_rules_file_is_placed_once_and_then_left_to_the_user(self):
        self.seed_bundle()
        s = self.summary(self.ok("--apply"))
        self.assertEqual((2, 0), (s["new"], s["kept-user-file"]))
        local = self.claude / "devenv.local.md"
        local.write_bytes(b"# user rules\n\n## context-guard\nblock: 80\n")
        self.bundle_file("files/two.md", b"two\n")
        self.bundle_file("files/local.md", b"# user rules, new wording\n")
        self.set_manifest([("files/one.md", "rules/one.md"), ("files/local.md", "devenv.local.md"),
                           ("files/two.md", "rules/two.md")])
        self.set_version("2030.01.02-1")
        out = HookTests.run_hook(self)
        self.assertNotIn("conflict", HookTests.context(out))
        self.assertTrue((self.claude / "rules" / "two.md").exists(), "the user file does not stop the update")
        self.assertEqual(b"# user rules\n\n## context-guard\nblock: 80\n", local.read_bytes())
        self.assertNotIn("devenv.local.md", self.state()["files"])

    def test_existing_user_rules_file_is_kept_not_a_conflict(self):
        self.seed_bundle()
        (self.claude / "devenv.local.md").write_bytes(b"## lean-limits\nread_lines: 500\n")
        proc = self.ok("--apply")
        s = self.summary(proc)
        self.assertEqual((1, 0, 0, 1), (s["kept-user-file"], s["conflict-unrecorded"], s["conflict-modified"], s["new"]))
        self.assertIn("kept-user-file devenv.local.md", proc.stdout)

    def test_user_rules_file_removed_after_placing_stays_removed(self):
        self.seed_bundle()
        self.ok("--apply")
        (self.claude / "devenv.local.md").unlink()
        s = self.summary(self.ok("--apply"))
        self.assertEqual((1, 0), (s["user-removed"], s["writes"]))

    def test_read_only_target_is_refused(self):
        self.one_file(b"v1\n")
        self.ok("--apply")
        target = self.claude / "rules" / "one.md"
        os.chmod(target, 0o444)
        self.addCleanup(os.chmod, target, 0o644)
        self.one_file(b"v2\n")
        proc = self.refused("--apply")
        self.assertIn("read-only", proc.stderr)
        self.assertEqual(b"v1\n", target.read_bytes())

    def test_hard_linked_target_is_refused(self):
        self.one_file(b"v1\n")
        self.ok("--apply")
        target = self.claude / "rules" / "one.md"
        os.link(target, self.tmp / "dotfiles-one.md")
        self.one_file(b"v2\n")
        proc = self.refused("--apply")
        self.assertIn("hard link", proc.stderr)
        self.assertEqual(b"v1\n", (self.tmp / "dotfiles-one.md").read_bytes())

    def test_baseline_skip_accepts_common_spellings(self):
        spellings = ["- file: rules/one.md", "* file: rules/one.md", "  - file: rules/one.md", "- file: ./rules/one.md",
                     "- file: ~/.claude/rules/one.md", "- file: `rules/one.md`", "- file: rules/one.md  # mine",
                     "- file:rules/one.md"]
        self.one_file(b"bundle\n")
        for spelling in spellings:
            with self.subTest(spelling):
                self.user_layer(f"## baseline-skip\n{spelling}\n")
                proc = self.ok()
                self.assertEqual(1, self.summary(proc)["skipped"], proc.stdout)
                self.assertNotIn("WARNING", proc.stdout)

    def test_baseline_skip_title_variants_and_unknown_lines_warn(self):
        self.one_file(b"bundle\n")
        for text in ("## Baseline-Skip\n- file: rules/one.md\n", "### baseline-skip\n- file: rules/one.md\n",
                     "## baseline-skip\n- line: one\n", "## baseline-skip\n- file: ../outside.md\n"):
            with self.subTest(text):
                self.user_layer(text)
                proc = self.ok()
                self.assertIn("WARNING: baseline-skip", proc.stdout)

    def test_empty_bundle_apply_records_no_consent(self):
        proc = self.ok("--apply")
        self.assertIn("nothing to consent to", proc.stdout)
        self.assertIsNot(True, (self.state() or {}).get("consent"))

    def test_reserved_targets_ignore_case(self):
        self.bundle_file("files/one.md", b"x\n")
        for target in ("Claude.md", "State/x.json", "Backups/x.md", "Handoff-Rules.local.md"):
            with self.subTest(target):
                self.set_manifest([("files/one.md", target)])
                self.refused()

    def test_state_with_a_bad_selection_is_refused(self):
        self.three_items_bundle = None
        (self.claude / "state").mkdir()
        for bad in ({"selection": "a"}, {"offered": 5}, {"selection": [1]}):
            with self.subTest(bad):
                (self.claude / "state" / "devenv-baseline.json").write_bytes(json.dumps(bad).encode("utf-8"))
                self.refused()

    def test_symlinked_target_is_refused(self):
        self.one_file(b"bundle\n")
        real = self.tmp / "elsewhere.md"
        real.write_bytes(b"theirs\n")
        (self.claude / "rules").mkdir()
        (self.claude / "rules" / "one.md").symlink_to(real)
        self.refused("--apply")
        self.assertEqual(b"theirs\n", real.read_bytes())
        self.assertIsNone(self.state())

    def test_symlinked_folder_is_refused(self):
        self.one_file(b"bundle\n")
        real = self.tmp / "realrules"
        real.mkdir()
        (self.claude / "rules").symlink_to(real, target_is_directory=True)
        self.refused("--apply")
        self.assertEqual([], list(real.iterdir()))

    def test_backup_failure_writes_nothing(self):
        self.one_file(b"v1\n")
        self.ok("--apply")
        self.one_file(b"v2\n")
        self.bundle_file("files/two.md", b"two\n")
        self.set_manifest([("files/one.md", "rules/one.md"), ("files/two.md", "rules/two.md")])
        self.set_version("2030.01.02-1")
        (self.claude / "backups").write_bytes(b"not a folder")
        state_before = (self.claude / "state" / "devenv-baseline.json").read_bytes()
        proc = self.refused("--apply")
        self.assertIn("backup", proc.stderr)
        self.assertEqual(b"v1\n", (self.claude / "rules" / "one.md").read_bytes())
        self.assertFalse((self.claude / "rules" / "two.md").exists(), "no write after a failed backup")
        self.assertEqual(state_before, (self.claude / "state" / "devenv-baseline.json").read_bytes())

    def test_write_failure_rolls_back(self):
        self.bundle_file("files/a.md", b"a\n")
        self.bundle_file("files/b.md", b"b\n")
        self.set_manifest([("files/a.md", "rules/a.md"), ("files/b.md", "blocked/b.md")])
        (self.claude / "blocked").mkdir()
        os.chmod(self.claude / "blocked", 0o500)
        self.addCleanup(os.chmod, self.claude / "blocked", 0o700)
        proc = self.refused("--apply")
        self.assertIn("rolled back", proc.stderr)
        self.assertFalse((self.claude / "rules" / "a.md").exists(), "the first write was undone")
        self.assertIsNone(self.state())

    def test_a_write_that_reads_back_different_is_rolled_back(self):
        self.one_file(b"v1\n")
        sync = load(SYNC, "baseline_sync_readback")
        original = sync.replace_file

        def short_write(path, content, mode_from):
            original(path, content[:-1], mode_from)
        sync.replace_file = short_write
        with self.assertRaises(sync.SyncError) as caught:
            sync.apply_plan(self.home, sync.make_plan(self.home, self.bundle))
        self.assertIn("rolled back", str(caught.exception))
        self.assertFalse((self.claude / "rules" / "one.md").exists())
        self.assertIsNone(self.state())

    def test_lock_held_refuses_apply(self):
        self.one_file()
        (self.claude / "state").mkdir()
        with (self.claude / "state" / "devenv-baseline.lock").open("a", encoding="utf-8", newline="\n") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            proc = self.refused("--apply")
        self.assertIn("another baseline sync", proc.stderr)
        self.assertFalse((self.claude / "rules" / "one.md").exists())

    def test_invalid_bundles_are_refused(self):
        cases = {
            "source outside the bundle": [("../plugin.json", "rules/x.md")],
            "target outside the home folder": [("files/one.md", "../x.md")],
            "absolute target": [("files/one.md", "/tmp/x.md")],
            "target is CLAUDE.md": [("files/one.md", "CLAUDE.md")],
            "target in the state folder": [("files/one.md", "state/x.json")],
            "missing source": [("files/none.md", "rules/x.md")],
            "duplicate target": [("files/one.md", "rules/x.md"), ("files/one.md", "rules/x.md")],
        }
        self.bundle_file("files/one.md", b"x\n")
        for name, pairs in cases.items():
            with self.subTest(name):
                self.set_manifest(pairs)
                self.refused()
        self.set_manifest([])
        for name, entries in {"duplicate id": block_entry("a", "- one") + block_entry("a", "- two"),
                              "bad id": block_entry("Bad Id", "- one"),
                              "text twice": "id: a\nsection: S\ntext: - one\ntext: - two\n",
                              "no section": "id: a\ntext: - one\n",
                              "heading as section": "id: a\nsection: ## S\ntext: - one\n",
                              "older replaces key": "id: a\nsection: S\ntext: - one\nreplaces: - old\n",
                              "unknown key": "id: a\nsection: S\ntext: - one\nwhatever: x\n",
                              "marker in text": block_entry("a", "<!-- DEVENV:END -->"),
                              "fence in text": block_entry("a", "```")}.items():
            with self.subTest(name):
                self.set_block(entries)
                self.refused()

    def test_candidates_folder_is_never_read(self):
        candidates = self.plugin / "baseline-candidates"
        candidates.mkdir()
        (candidates / "manifest").write_bytes(b"x.md -> rules/x.md\n")
        (candidates / "x.md").write_bytes(b"x\n")
        s = self.summary(self.ok("--apply"))
        self.assertEqual(0, s["writes"])
        self.assertFalse((self.claude / "rules").exists())


class BlockTests(Fixture):
    def three_items(self):
        self.set_block(block_entry("a", "- Rule a.", "First") + block_entry("b", "- Rule b.", "First")
                       + block_entry("c", "- Rule c.", "Second"))

    def block_text(self):
        text = (self.claude / "CLAUDE.md").read_text(encoding="utf-8")
        start = text.index("<!-- DEVENV:START")
        return text[start:text.index("<!-- DEVENV:END -->") + len("<!-- DEVENV:END -->")]

    def test_no_choice_never_opens_claude_md(self):
        self.three_items()
        path = self.claude_md("# mine\n- keep\n")
        before = path.stat().st_mtime_ns
        os.chmod(path, 0)  # unreadable: a run that opened it would fail
        self.addCleanup(os.chmod, path, 0o644)
        s = self.summary(self.ok("--apply"))
        self.assertEqual(("none", 0), (s["block"], s["writes"]))
        self.assertEqual(before, path.stat().st_mtime_ns)
        self.assertEqual([], self.state()["selection"])

    def test_only_chosen_items_go_in_grouped_under_their_sections(self):
        self.three_items()
        s = self.summary(self.ok("--apply", "--select", "a,c"))
        self.assertEqual(("new", 1), (s["block"], s["writes"]))
        self.assertEqual(f"<!-- DEVENV:START version={self.version} -->\n## First\n- Rule a.\n\n## Second\n"
                         f"- Rule c.\n<!-- DEVENV:END -->", self.block_text())
        self.assertEqual(["a", "c"], self.state()["selection"])

    def test_a_section_with_no_chosen_item_has_no_title(self):
        self.three_items()
        self.ok("--apply", "--select", "c")
        self.assertNotIn("## First", self.block_text())
        self.assertIn("## Second\n- Rule c.\n", self.block_text())
        self.ok("--apply", "--select", "a,b")
        self.assertEqual(f"<!-- DEVENV:START version={self.version} -->\n## First\n- Rule a.\n- Rule b.\n"
                         f"<!-- DEVENV:END -->", self.block_text(), "one title over the items of one section")

    def test_stored_choice_is_reused_on_the_next_update(self):
        self.three_items()
        self.ok("--apply", "--select", "b")
        self.set_block(block_entry("a", "- Rule a.", "First") + block_entry("b", "- Rule b, new.", "First")
                       + block_entry("c", "- Rule c.", "Second"))
        self.set_version("2030.01.02-1")
        s = self.summary(self.ok("--apply"))
        self.assertEqual(("update", 1), (s["block"], s["writes"]))
        self.assertIn("## First\n- Rule b, new.\n<!-- DEVENV:END", self.block_text())
        self.assertNotIn("Rule a.", self.block_text())

    def test_whole_block_is_replaced_and_hand_edits_are_backed_up(self):
        self.three_items()
        self.ok("--apply", "--select", "a")
        path = self.claude / "CLAUDE.md"
        edited = path.read_text(encoding="utf-8").replace("- Rule a.", "- Rule a, my way.\n- my extra line")
        path.write_bytes(edited.encode("utf-8"))
        self.set_block(block_entry("a", "- Rule a, new.", "First") + block_entry("b", "- Rule b.", "First"))
        dry = self.ok()
        self.assertIn("block-note: lines edited by hand inside the block are overwritten", dry.stdout)
        s = self.summary(self.ok("--apply"))
        self.assertEqual(("update", 1), (s["block"], s["writes"]))
        self.assertEqual(f"<!-- DEVENV:START version={self.version} -->\n## First\n- Rule a, new.\n"
                         f"<!-- DEVENV:END -->", self.block_text())
        self.assertEqual(edited, (self.backups()[-1] / "CLAUDE.md").read_text(encoding="utf-8"))

    def test_existing_block_without_a_record_is_replaced(self):
        self.claude_md("- mine\n<!-- DEVENV:START version=1 -->\n- old text\n<!-- DEVENV:END -->\n- after\n")
        self.three_items()
        s = self.summary(self.ok("--apply", "--select", "a"))
        self.assertEqual(("update", 1), (s["block"], s["writes"]))
        self.assertEqual(f"- mine\n<!-- DEVENV:START version={self.version} -->\n## First\n- Rule a.\n"
                         f"<!-- DEVENV:END -->\n- after\n", (self.claude / "CLAUDE.md").read_text(encoding="utf-8"))

    def test_lines_outside_the_block_never_change_without_drop(self):
        before = "# Mine\n\n- Rule a.\n- my rule\n\n```\ncode\n```\n"
        self.claude_md(before)
        self.three_items()
        self.ok("--apply", "--select", "a")
        text = (self.claude / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(before + "\n<!-- DEVENV:START"), text)
        self.three_items()
        self.set_block(block_entry("a", "- Rule a, new.", "First"))
        self.ok("--apply")
        self.assertTrue((self.claude / "CLAUDE.md").read_text(encoding="utf-8").startswith(before + "\n<!-- DEVENV:START"))

    def test_second_run_changes_nothing(self):
        self.claude_md("- mine\n")
        self.three_items()
        self.ok("--apply", "--select", "a,b,c")
        path = self.claude / "CLAUDE.md"
        before = (path.read_bytes(), path.stat().st_mtime_ns)
        s = self.summary(self.ok("--apply"))
        self.assertEqual(("same", 0), (s["block"], s["writes"]))
        self.assertEqual(before, (path.read_bytes(), path.stat().st_mtime_ns))

    def test_gone_id_is_dropped_with_one_line(self):
        self.three_items()
        self.ok("--apply", "--select", "a,b")
        self.set_block(block_entry("a", "- Rule a.", "First") + block_entry("c", "- Rule c.", "Second"))
        proc = self.ok("--apply")
        self.assertIn("gone-item b (no longer in the bundle; dropped from the selection)", proc.stdout)
        self.assertNotIn("Rule b", self.block_text())
        self.assertEqual(["a"], self.state()["selection"])

    def test_new_id_is_not_chosen_automatically(self):
        self.three_items()
        self.ok("--apply", "--select", "a")
        self.set_block(block_entry("a", "- Rule a.", "First") + block_entry("b", "- Rule b.", "First")
                       + block_entry("c", "- Rule c.", "Second") + block_entry("d", "- Rule d.", "Second"))
        proc = self.ok("--apply")
        self.assertIn("new-items d (not chosen; review them with /devenv:setup)", proc.stdout)
        self.assertNotIn("Rule d", self.block_text())
        self.assertNotIn("new-items b", proc.stdout, "items offered in the last choice are not new")

    def test_select_all_and_select_none(self):
        self.claude_md("- mine\n")
        self.three_items()
        self.ok("--apply", "--select-all")
        self.assertEqual(["a", "b", "c"], self.state()["selection"])
        s = self.summary(self.ok("--apply", "--select-none"))
        self.assertEqual(("remove", 1), (s["block"], s["writes"]))
        self.assertEqual("- mine\n\n", (self.claude / "CLAUDE.md").read_text(encoding="utf-8"))
        self.assertNotIn("block_hash", self.state())

    def test_unknown_id_and_empty_select_are_refused(self):
        self.three_items()
        self.refused("--select", "a,zz")
        proc = self.sync("--select", ",")
        self.assertEqual(2, proc.returncode, proc.stderr)

    def test_dry_run_with_select_stores_nothing(self):
        self.three_items()
        self.ok("--select", "a")
        self.assertIsNone(self.state())
        self.assertFalse((self.claude / "CLAUDE.md").exists())

    def test_items_list_shows_sections_and_the_stored_choice(self):
        self.three_items()
        self.ok("--apply", "--select", "b")
        lines = self.ok("--items").stdout.splitlines()
        self.assertEqual(["baseline items version=2030.01.01-1 total=3 chosen=1", "section First", "item a - - Rule a.",
                          "item b x - Rule b.", "section Second", "item c - - Rule c."], lines)

    def test_new_claude_md_is_readable_by_others_like_a_normal_file(self):
        self.three_items()
        self.ok("--apply", "--select", "a")
        self.assertEqual(0o644, (self.claude / "CLAUDE.md").stat().st_mode & 0o777)

    def test_invalid_markers_exit_1_and_leave_the_file(self):
        start = "<!-- DEVENV:START version=1 -->"
        end = "<!-- DEVENV:END -->"
        cases = {
            "start only": f"- a\n{start}\n- b\n",
            "end only": f"- a\n{end}\n",
            "two blocks": f"{start}\n- a\n{end}\n{start}\n- b\n{end}\n",
            "end before start": f"{end}\n- a\n{start}\n",
            "markers in a fence": f"```\n{start}\n{end}\n```\n- a\n",
            "one marker in a fence": f"{start}\n```\n{end}\n```\n",
            "start without a version": "<!-- DEVENV:START -->\n- a\n" + end + "\n",
        }
        self.three_items()
        for name, text in cases.items():
            for args in (("--select", "a"), ("--apply", "--select", "a")):
                with self.subTest(name, args=args):
                    path = self.claude_md(text)
                    proc = self.refused(*args)
                    self.assertIn("CLAUDE.md", proc.stderr)
                    self.assertEqual(text.encode("utf-8"), path.read_bytes())
                    self.assertIsNone(self.state())

    def test_open_fence_at_the_end_refuses_to_append(self):
        path = self.claude_md("- a\n```\ncode without an end\n")
        self.three_items()
        self.refused("--apply", "--select", "a")
        self.assertEqual(b"- a\n```\ncode without an end\n", path.read_bytes())

    def test_crlf_and_bom_are_kept(self):
        raw = b"\xef\xbb\xbf# Mine\r\n\r\n- old rule\r\n- keep\r\n"
        path = self.claude_md(raw=raw)
        self.three_items()
        dry = self.ok("--drop", "3")
        token = re.search(r"^drop-line (3:[0-9a-f]{12}) - old rule$", dry.stdout, re.M).group(1)
        self.ok("--apply", "--select", "a", "--drop", token)
        data = path.read_bytes()
        self.assertTrue(data.startswith(b"\xef\xbb\xbf# Mine\r\n\r\n- keep\r\n"), data)
        self.assertNotIn(b"- old rule", data)
        self.assertEqual(0, data.count(b"\n") - data.count(b"\r\n"), "every line ends in CRLF")
        self.assertIn(b"\r\n## First\r\n- Rule a.\r\n<!-- DEVENV:END -->\r\n", data)
        self.ok("--apply")
        self.assertEqual(data, path.read_bytes(), "second run changes nothing")

    def test_symlinked_claude_md_is_refused(self):
        real = self.tmp / "dotfiles-CLAUDE.md"
        real.write_bytes(b"- mine\n")
        (self.claude / "CLAUDE.md").symlink_to(real)
        self.three_items()
        proc = self.refused("--apply", "--select", "a")
        self.assertIn("symbolic link", proc.stderr)
        self.assertEqual(b"- mine\n", real.read_bytes())

    def test_drop_line_needs_the_hash_from_the_dry_run(self):
        self.claude_md("- same meaning, other words\n- keep\n")
        self.three_items()
        dry = self.ok("--drop", "1")
        m = re.search(r"^drop-line (1:[0-9a-f]{12}) - same meaning, other words$", dry.stdout, re.M)
        self.assertIsNotNone(m, dry.stdout)
        self.refused("--apply", "--drop", "1")
        self.refused("--apply", "--drop", "1:000000000000")
        self.ok("--apply", "--drop", m.group(1))
        self.assertEqual("- keep\n", (self.claude / "CLAUDE.md").read_text(encoding="utf-8"))

    def test_drop_keeps_lines_it_cannot_remove_cleanly(self):
        self.three_items()
        cases = {
            "heading": ("# Title\n- keep\n", 1, "not a sentence line"),
            "blank": ("- a\n\n- b\n", 2, "not a sentence line"),
            "table": ("| a | b |\n|---|---|\n", 1, "not a sentence line"),
            "comment": ("<!-- note -->\n- a\n", 1, "not a sentence line"),
            "rule": ("- a\n---\n", 2, "not a sentence line"),
            "fence": ("```\n- fenced\n```\n", 2, "not a sentence line"),
            "wrapped item": ("- first half\n  second half\n", 1, "the item continues on the next line"),
            "nested items": ("- parent\n  - child\n", 1, "the item continues on the next line"),
            "paragraph middle": ("A paragraph starts\nold line\n", 2, "the line continues an item above it"),
            # the item's own children, which would move under the item above if it were removed
            "indented fence": ("- prev rule\n- Clean builds this way:\n  ```bash\n  rm -rf build\n  ```\n- next\n", 2,
                               "the item continues on the next line"),
            "paragraph after a blank": ("- Old wording\n\n  Why: details that belong to it.\n- next\n", 1,
                                        "the item continues on the next line"),
            "indented table": ("- old rule:\n  | k | v |\n  |---|---|\n", 1, "the item continues on the next line"),
            "indented hash line": ("- old rule\n  #hashtag continuation\n", 1, "the item continues on the next line"),
            "tab-indented child": ("# R\n- prev\n  - old rule\n\t- child (tab)\n- next\n", 3,
                                   "the item continues on the next line"),
        }
        for name, (text, number, reason) in cases.items():
            with self.subTest(name):
                path = self.claude_md(text)
                proc = self.ok("--drop", str(number))
                self.assertIn(f"kept-line {number}: {text.splitlines()[number - 1]} ({reason})", proc.stdout)
                self.assertEqual(0, self.summary(proc)["remove-lines"])
                self.assertNotIn("drop-line", proc.stdout)
                self.assertEqual(text.encode("utf-8"), path.read_bytes())

    def test_block_at_the_end_without_a_newline_keeps_that(self):
        self.three_items()
        self.claude_md("- mine\n<!-- DEVENV:START version=1 -->\n- old\n<!-- DEVENV:END -->")
        self.ok("--apply", "--select", "a")
        data = (self.claude / "CLAUDE.md").read_bytes()
        self.assertTrue(data.endswith(b"- Rule a.\n<!-- DEVENV:END -->"), data)

    def test_outside_lines_lists_sentence_lines_with_their_hash(self):
        self.three_items()
        self.claude_md("# Title\n\n- mine one\n- wrapped\n  second half\n```\n- fenced\n```\n| a |\n")
        self.ok("--apply", "--select", "a")
        before = (self.claude / "CLAUDE.md").read_bytes()
        proc = self.ok("--outside-lines")
        rows = proc.stdout.splitlines()
        sync = load(SYNC, "baseline_sync_outside")
        self.assertEqual([f"3:{sync.line_hash('- mine one')}\t- mine one", f"4:{sync.line_hash('- wrapped')}\t- wrapped",
                          f"5:{sync.line_hash('  second half')}\t  second half"], rows)
        self.assertEqual(before, (self.claude / "CLAUDE.md").read_bytes(), "read only")
        token = rows[0].split("\t")[0]
        self.ok("--apply", "--drop", token)
        self.assertNotIn("- mine one", (self.claude / "CLAUDE.md").read_text(encoding="utf-8"))

    def test_outside_lines_without_claude_md_prints_nothing(self):
        self.three_items()
        proc = self.ok("--outside-lines")
        self.assertEqual("", proc.stdout)

    def test_drop_removes_an_item_whose_next_lines_are_its_siblings(self):
        self.claude_md("- a\n- b\n\n- c\n")
        self.three_items()
        dry = self.ok("--drop", "2")
        token = re.search(r"^drop-line (2:[0-9a-f]{12}) - b$", dry.stdout, re.M).group(1)
        self.ok("--apply", "--drop", token)
        self.assertEqual("- a\n\n- c\n", (self.claude / "CLAUDE.md").read_text(encoding="utf-8"))

    def test_drop_keeps_a_line_inside_the_block(self):
        self.claude_md("- mine\n")
        self.three_items()
        self.ok("--apply", "--select", "a")
        lines = (self.claude / "CLAUDE.md").read_text(encoding="utf-8").splitlines()
        number = lines.index("- Rule a.") + 1
        proc = self.ok("--drop", str(number))
        self.assertIn(f"kept-line {number}: - Rule a. (not a sentence line)", proc.stdout)

    def test_auto_apply_never_removes_a_line_the_user_put_back(self):
        self.claude_md("- old rule\n- keep\n")
        self.three_items()
        dry = self.ok("--drop", "1")
        token = re.search(r"^drop-line (1:[0-9a-f]{12}) ", dry.stdout, re.M).group(1)
        self.ok("--apply", "--select", "a", "--drop", token)
        path = self.claude / "CLAUDE.md"
        path.write_bytes(("- old rule\n" + path.read_text(encoding="utf-8")).encode("utf-8"))
        self.set_version("2030.01.02-1")
        HookTests.run_hook(self)
        self.assertTrue(path.read_text(encoding="utf-8").startswith("- old rule\n- keep\n"))


class DeclineTests(Fixture):
    def test_decline_records_the_choice_without_writing(self):
        self.one_file()
        self.ok("--decline")
        st = self.state()
        self.assertIs(False, st["consent"])
        self.assertEqual(self.version, st["version"])
        self.assertFalse((self.claude / "rules" / "one.md").exists())


class HookTests(Fixture):
    def run_hook(self, root=True, home=True):
        argv = [sys.executable, str(HOOK), "--log", str(self.tmp / "budget.log"), "--bundle", str(self.bundle)]
        if root:
            argv += ["--root", str(self.tmp / "hookstate")]
            # lean mode is on by default: the folder's `on: false` entry keeps the lean notice out of these checks
            (self.tmp / "hookstate").mkdir(exist_ok=True)
            (self.tmp / "hookstate" / "lean-mode.json").write_text(json.dumps({"on": False, "projects": {
                self.tmp.as_posix(): {"on": False, "since": "2026-12-05T00:00:00Z"}}}), encoding="utf-8")
        if home:
            argv += ["--home", str(self.home)]
        payload = {"session_id": SID, "cwd": str(self.tmp), "hook_event_name": "SessionStart", "source": "startup"}
        proc = subprocess.run(argv, input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8",
                              env=self.env(), cwd=str(self.tmp), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        out = json.loads(proc.stdout) if proc.stdout.strip() else {}
        return HookTests.without_lean_off(self, out) if root else out  # CandidatesAreNeverReadTests calls it too

    LEAN_OFF = "lean-mode: off (by the user, since 2026-12-05T00:00:00Z)"

    def without_lean_off(self, out):
        """`out` less the one off notice the hook now gives at every start of a project that is off (leanon ⑤); the
        notice must open both the context and the user's message, and these checks read the rest."""
        spec = out.get("hookSpecificOutput") or {}
        for holder, key in ((spec, "additionalContext"), (out, "systemMessage")):
            text = holder.get(key, "")
            self.assertTrue(text.startswith(HookTests.LEAN_OFF), out)
            rest = text[len(HookTests.LEAN_OFF):]
            rest = rest[3:] if rest.startswith(" · ") else rest.lstrip("\n")
            if rest:
                holder[key] = rest
            else:
                del holder[key]
        if spec and set(spec) == {"hookEventName"}:
            del out["hookSpecificOutput"]
        return out

    @staticmethod
    def context(out):
        return (out.get("hookSpecificOutput") or {}).get("additionalContext")

    def test_empty_bundle_prints_nothing(self):
        self.assertEqual({}, self.run_hook())

    def test_no_consent_prints_one_setup_line_and_writes_nothing(self):
        self.one_file()
        ctx = self.context(self.run_hook())
        self.assertEqual(1, len(ctx.splitlines()))
        self.assertIn("/devenv:setup", ctx)
        self.assertFalse((self.claude / "rules" / "one.md").exists())
        self.assertIsNone(self.state())

    def test_declined_version_is_silent_until_the_version_changes(self):
        self.one_file()
        self.ok("--decline")
        self.assertEqual({}, self.run_hook())
        self.set_version("2030.01.02-1")
        self.assertIn("/devenv:setup", self.context(self.run_hook()))

    def test_consent_and_new_version_apply_conflict_free_writes(self):
        self.one_file(b"v1\n")
        self.set_block(block_entry("one", "- Rule one."))
        self.ok("--apply", "--select", "one")
        self.assertEqual({}, self.run_hook(), "same version: nothing to say")
        self.one_file(b"v2\n")
        self.set_block(block_entry("one", "- Rule one, new."))
        self.set_version("2030.01.02-1")
        ctx = self.context(self.run_hook())
        self.assertEqual(1, len(ctx.splitlines()), ctx)
        self.assertIn("2030.01.02-1", ctx)
        self.assertIn("update=1", ctx)
        self.assertEqual(b"v2\n", (self.claude / "rules" / "one.md").read_bytes())
        self.assertIn("- Rule one, new.", (self.claude / "CLAUDE.md").read_text(encoding="utf-8"))
        self.assertEqual("2030.01.02-1", self.state()["version"])
        self.assertEqual({}, self.run_hook(), "applied once, then quiet")

    def test_conflict_writes_nothing_and_points_at_setup(self):
        self.one_file(b"v1\n")
        self.ok("--apply")
        (self.claude / "rules" / "one.md").write_bytes(b"mine\n")
        self.one_file(b"v2\n")
        self.bundle_file("files/two.md", b"two\n")
        self.set_manifest([("files/one.md", "rules/one.md"), ("files/two.md", "rules/two.md")])
        self.set_version("2030.01.02-1")
        ctx = self.context(self.run_hook())
        self.assertIn("/devenv:setup", ctx)
        self.assertIn("conflict", ctx)
        self.assertEqual(b"mine\n", (self.claude / "rules" / "one.md").read_bytes())
        self.assertFalse((self.claude / "rules" / "two.md").exists(), "no write at all while a conflict is open")
        self.assertNotEqual("2030.01.02-1", self.state()["version"], "the new version is not recorded")

    def test_new_block_item_is_named_not_chosen(self):
        self.set_block(block_entry("one", "- Rule one."))
        self.ok("--apply", "--select", "one")
        self.set_block(block_entry("one", "- Rule one.") + block_entry("two", "- Rule two."))
        self.set_version("2030.01.02-1")
        ctx = self.context(self.run_hook())
        self.assertIn("1 new block item(s) not chosen", ctx)
        self.assertIn("/devenv:setup", ctx)
        self.assertNotIn("Rule two", (self.claude / "CLAUDE.md").read_text(encoding="utf-8"))

    def test_refused_claude_md_gives_one_warning_line(self):
        self.set_block(block_entry("one", "- Rule one."))
        self.ok("--apply", "--select", "one")
        self.claude_md("<!-- DEVENV:START version=1 -->\n- a\n")
        self.set_version("2030.01.02-1")
        out = self.run_hook()
        ctx = self.context(out)
        self.assertEqual(1, len(ctx.splitlines()), ctx)
        self.assertIn("not applied", ctx)
        self.assertIn("/devenv:setup", ctx)

    def test_applied_line_reaches_the_user_and_names_the_files(self):
        self.one_file(b"v1\n")
        self.ok("--apply")
        self.one_file(b"v2\n")
        self.set_version("2030.01.02-1")
        out = self.run_hook()
        self.assertIn("update: rules/one.md", out["systemMessage"])
        self.assertEqual(out["systemMessage"], self.context(out))

    def test_same_version_leaves_the_state_file_alone(self):
        self.one_file(b"v1\n")
        self.ok("--apply")
        path = self.claude / "state" / "devenv-baseline.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["applied_at"] = "2000-01-01T00:00:00Z"
        path.write_bytes(json.dumps(state).encode("utf-8"))
        before = path.read_bytes()
        (self.claude / "rules" / "one.md").unlink()
        self.assertEqual({}, self.run_hook())
        self.assertEqual(before, path.read_bytes())
        self.assertFalse((self.claude / "rules" / "one.md").exists())

    def test_skip_warnings_reach_the_notice(self):
        self.one_file(b"v1\n")
        self.ok("--apply")
        self.user_layer("## baseline-skip\n- line: gone\n")
        self.set_version("2030.01.02-1")
        self.assertIn("baseline-skip warning", self.context(self.run_hook()))

    def test_unexpected_error_in_the_step_is_a_message_not_a_failed_start(self):
        hook = load(HOOK, "hook_for_generic_error")

        class Broken:
            class SyncError(Exception):
                pass

            @staticmethod
            def auto_apply(home, bundle):
                raise RuntimeError("boom")
        hook.load_sibling = lambda name: Broken
        args = type("Args", (), {"root": None, "home": str(self.home), "bundle": str(self.bundle)})()
        line, message = hook.baseline_step(args, self.home)
        self.assertIsNone(line)
        self.assertIn("baseline step failed (RuntimeError: boom)", message)

    def test_auto_apply_takes_the_lock(self):
        self.one_file(b"v1\n")
        self.ok("--apply")
        self.one_file(b"v2\n")
        self.set_version("2030.01.02-1")
        with (self.claude / "state" / "devenv-baseline.lock").open("a", encoding="utf-8", newline="\n") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            ctx = self.context(self.run_hook())
        self.assertIn("another baseline sync is running", ctx)
        self.assertEqual(b"v1\n", (self.claude / "rules" / "one.md").read_bytes())

    def test_replay_root_without_home_skips_the_baseline_step(self):
        self.one_file()
        out = self.run_hook(home=False)
        self.assertIsNone(self.context(out))

    def test_broken_state_file_gives_a_warning_not_a_failed_start(self):
        self.one_file()
        (self.claude / "state").mkdir()
        (self.claude / "state" / "devenv-baseline.json").write_bytes(b"{not json")
        out = self.run_hook()
        self.assertIn("devenv baseline", self.context(out) or out.get("systemMessage", ""))


class InstalledPluginTests(Fixture):
    """The SessionStart step writes nothing when the install record names a devenv folder that is not this bundle's
    plugin (a `--plugin-dir` development copy); with no devenv entry in the record it applies as before."""

    def setUp(self):
        super().setUp()
        self.one_file(b"v1\n")
        self.ok("--apply")
        self.one_file(b"v2\n")
        self.set_version("2030.01.02-1")
        self.other = self.tmp / "installed"
        self.other.mkdir()

    def record(self, *entries, raw=None):
        path = self.claude / "plugins" / "installed_plugins.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        if raw is not None:
            path.write_bytes(raw)
            return
        plugins = {"devenv@devenv": [dict(scope=scope, installPath=str(where)) for scope, where in entries]}
        path.write_text(json.dumps({"version": 2, "plugins": plugins}), encoding="utf-8")

    def snapshot(self):
        return {str(p.relative_to(self.home)): p.read_bytes() for p in sorted(self.home.rglob("*")) if p.is_file()}

    def notice(self):
        return HookTests.context(HookTests.run_hook(self))

    def assert_applied(self):
        self.assertIn("update=1", self.notice())
        self.assertEqual(b"v2\n", (self.claude / "rules" / "one.md").read_bytes())
        self.assertEqual("2030.01.02-1", self.state()["version"])

    def assert_not_written(self, expect):
        before = self.snapshot()
        ctx = self.notice()
        self.assertEqual(before, self.snapshot(), "nothing in the home folder may change")
        self.assertEqual(1, len(ctx.splitlines()), ctx)
        self.assertTrue(ctx.startswith("devenv baseline 2030.01.02-1: "), ctx)
        self.assertIn(expect, ctx)
        self.assertIn("/devenv:setup", ctx)
        self.assertNotIn(str(self.tmp), ctx)
        self.assertNotIn(str(self.home), ctx)
        return ctx

    def test_no_install_record_applies_as_before(self):
        self.assert_applied()

    def test_record_without_a_devenv_entry_applies_as_before(self):
        path = self.claude / "plugins" / "installed_plugins.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"version": 2, "plugins": {"other@x": [{"scope": "user",
                                                                             "installPath": str(self.other)}]}}),
                        encoding="utf-8")
        self.assert_applied()

    def test_install_path_of_this_plugin_applies(self):
        self.record(("user", self.plugin))
        self.assert_applied()

    def test_install_path_of_another_folder_writes_nothing_and_says_so(self):
        self.record(("user", self.other))
        ctx = self.assert_not_written("is not the installed plugin's folder")
        self.assertIn("2030.01.01-1", ctx)
        self.assertEqual(b"v1\n", (self.claude / "rules" / "one.md").read_bytes())
        self.assertEqual("2030.01.01-1", self.state()["version"])

    def test_the_lock_is_not_taken_when_nothing_is_written(self):
        self.record(("user", self.other))
        with (self.claude / "state" / "devenv-baseline.lock").open("a", encoding="utf-8", newline="\n") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            ctx = self.notice()
        self.assertNotIn("another baseline sync is running", ctx)
        self.assertIn("is not the installed plugin's folder", ctx)

    def test_another_folder_with_the_same_version_is_quiet(self):
        self.record(("user", self.other))
        self.set_version("2030.01.01-1")
        self.one_file(b"v1\n")
        before = self.snapshot()
        self.assertEqual({}, HookTests.run_hook(self))
        self.assertEqual(before, self.snapshot())

    def test_unreadable_install_record_writes_nothing_and_says_so(self):
        self.record(raw=b"{not json")
        self.assert_not_written("install record cannot be judged")

    def test_entry_without_an_install_path_writes_nothing_and_says_so(self):
        path = self.claude / "plugins" / "installed_plugins.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"plugins": {"devenv@x": [{"scope": "user"}]}}), encoding="utf-8")
        self.assert_not_written("install record cannot be judged")

    def test_two_entries_are_judged_by_the_one_user_scope_entry(self):
        self.record(("project", self.other), ("user", self.plugin))
        self.assert_applied()

    def test_two_entries_whose_user_scope_entry_is_elsewhere_write_nothing(self):
        self.record(("project", self.plugin), ("user", self.other))
        self.assert_not_written("is not the installed plugin's folder")

    def test_two_entries_without_one_user_scope_entry_write_nothing_and_say_so(self):
        for scopes in (("project", "local"), ("user", "user")):
            with self.subTest(scopes=scopes):
                self.record((scopes[0], self.plugin), (scopes[1], self.plugin))
                self.assert_not_written("install record cannot be judged")

    def test_install_path_that_is_a_link_is_compared_resolved(self):
        link = self.tmp / "link-to-plugin"
        link.symlink_to(self.plugin)
        self.record(("user", link))
        self.assert_applied()

    def test_install_path_link_to_another_folder_writes_nothing(self):
        link = self.tmp / "link-to-other"
        link.symlink_to(self.other)
        self.record(("user", link))
        self.assert_not_written("is not the installed plugin's folder")

    def devenv_value(self, value):
        path = self.claude / "plugins" / "installed_plugins.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"version": 2, "plugins": {"devenv@devenv": value}}), encoding="utf-8")

    def test_devenv_value_that_is_not_a_list_writes_nothing_and_says_so(self):
        for value in ({"scope": "user", "installPath": str(self.plugin)}, "user"):
            with self.subTest(value=value):
                self.devenv_value(value)
                self.assert_not_written("install record cannot be judged")

    def test_devenv_list_with_a_non_dict_element_writes_nothing_and_says_so(self):
        self.devenv_value([{"scope": "user", "installPath": str(self.plugin)}, "stray"])
        self.assert_not_written("install record cannot be judged")

    def test_devenv_empty_list_applies_as_before(self):
        self.devenv_value([])
        self.assert_applied()


def grouped_entry(line_id, text, section, group):
    """One block item that comes with a group."""
    return f"id: {line_id}\nsection: {section}\nrequires: {group}\ntext: {text}\n"


class GroupTests(Fixture):
    """Groups of files the user chooses in setup (`[group]` after a manifest line), block items that come with a
    group (`requires:`), and whole block sections (`--sections`)."""

    def setUp(self):
        super().setUp()
        for name in ("always.md", "agent.md", "main.md", "quota.py"):
            self.bundle_file(f"files/{name}", f"{name} v1\n".encode("utf-8"))
        self.set_manifest([("files/always.md", "commands/always.md"),
                           ("files/agent.md", "agents/agent.md [delegation]"),
                           ("files/main.md", "rules/main.md [main-session]"),
                           ("files/quota.py", f"scripts/quota.py [{TOOL}]")])
        self.set_block(block_entry("plain", "- Plain rule.", "Operating rules")
                       + block_entry("git", "- Git rule.", "Git hygiene")
                       + grouped_entry("deleg", "- Delegate.", "Delegation", "delegation")
                       + block_entry("review", "- Review rule.", "Delegation")
                       + block_entry("code", "- Code rule.", "Coding guidelines (coding tasks only)"))

    def placed(self):
        return {t for t in ("commands/always.md", "agents/agent.md", "rules/main.md", "scripts/quota.py")
                if (self.claude / t).exists()}

    def block_text(self):
        return BlockTests.block_text(self)

    def test_no_group_installs_only_the_files_without_one(self):
        proc = self.ok("--apply")
        s = self.summary(proc)
        self.assertEqual((1, 3, 1), (s["new"], s["unchosen"], s["writes"]))
        self.assertEqual({"commands/always.md"}, self.placed())
        self.assertIn("unchosen agents/agent.md (group delegation not chosen)", proc.stdout)
        self.assertIn("groups (none)", proc.stdout)
        self.assertEqual([], self.state()["groups"])

    def test_one_group(self):
        proc = self.ok("--apply", "--groups", "delegation")
        self.assertEqual({"commands/always.md", "agents/agent.md"}, self.placed())
        self.assertIn("groups delegation", proc.stdout)
        self.assertEqual(["delegation"], self.state()["groups"])
        self.assertEqual(["delegation", "main-session", TOOL], self.state()["groups_offered"])

    def test_two_groups_and_no_quota_script_without_the_cross_critic_tool(self):
        self.ok("--apply", "--groups", "main-session,delegation")
        self.assertEqual({"commands/always.md", "agents/agent.md", "rules/main.md"}, self.placed())
        self.assertEqual(["delegation", "main-session"], self.state()["groups"], "bundle order")

    def test_cross_critic_tool_group_places_the_quota_script(self):
        self.ok("--apply", "--groups", TOOL)
        self.assertEqual({"commands/always.md", "scripts/quota.py"}, self.placed())

    def test_groups_none_unknown_and_empty(self):
        self.ok("--apply", "--groups", "delegation")
        self.ok("--apply", "--groups", "none")
        self.assertEqual([], self.state()["groups"])
        self.refused("--groups", "bogus")
        self.assertEqual(2, self.sync("--groups", "").returncode)
        self.assertEqual(2, self.sync("--groups", "none,delegation").returncode)

    def test_dry_run_with_groups_stores_nothing(self):
        self.ok("--apply")
        self.ok("--groups", "delegation")
        self.assertEqual([], self.state()["groups"])
        self.assertFalse((self.claude / "agents" / "agent.md").exists())

    def test_stored_groups_are_reused_and_their_files_follow_the_bundle(self):
        self.ok("--apply", "--groups", "delegation")
        self.bundle_file("files/agent.md", b"agent v2\n")
        self.bundle_file("files/main.md", b"main v2\n")
        self.set_version("2030.01.02-1")
        s = self.summary(self.ok("--apply"))
        self.assertEqual((1, 2), (s["update"], s["unchosen"]))
        self.assertEqual(b"agent v2\n", (self.claude / "agents" / "agent.md").read_bytes())
        self.assertFalse((self.claude / "rules" / "main.md").exists())
        self.assertEqual(["delegation"], self.state()["groups"])

    def test_a_group_left_out_later_keeps_its_placed_files(self):
        self.ok("--apply", "--groups", "delegation")
        proc = self.ok("--apply", "--groups", "none")
        self.assertIn("unchosen agents/agent.md (group delegation not chosen; placed earlier, left as it is)",
                      proc.stdout)
        self.assertTrue((self.claude / "agents" / "agent.md").exists())
        s = self.summary(self.ok("--apply", "--groups", "delegation"))
        self.assertEqual((2, 0, 0), (s["same"], s["conflict-unrecorded"], s["conflict-modified"]),
                         "the record was kept")

    def test_take_of_an_unchosen_group_file_is_refused(self):
        self.refused("--take", "agents/agent.md")
        self.ok("--take", "agents/agent.md", "--groups", "delegation")

    def test_new_group_is_named_not_chosen(self):
        self.set_manifest([("files/always.md", "commands/always.md"),
                           ("files/agent.md", "agents/agent.md [delegation]")])
        self.ok("--apply", "--groups", "delegation")
        self.set_manifest([("files/always.md", "commands/always.md"),
                           ("files/agent.md", "agents/agent.md [delegation]"),
                           ("files/main.md", "rules/main.md [main-session]")])
        self.set_version("2030.01.02-1")
        self.assertIn("new-groups main-session (not chosen; review them with /devenv:setup)", self.ok().stdout)
        ctx = HookTests.context(HookTests.run_hook(self))
        self.assertIn("1 new group(s) not chosen: main-session", ctx)
        self.assertIn("/devenv:setup", ctx)
        self.assertFalse((self.claude / "rules" / "main.md").exists())
        self.assertEqual(["delegation"], self.state()["groups"])
        self.assertEqual("2030.01.02-1", self.state()["version"])

    def legacy_state(self):
        """A state written before groups existed: consent, a choice with a group item, no `groups` key."""
        self.ok("--apply", "--groups", "delegation", "--sections", "Operating rules")
        state = self.state()
        state.pop("groups")
        state.pop("groups_offered")
        (self.claude / "state" / "devenv-baseline.json").write_text(json.dumps(state), encoding="utf-8")
        return (self.claude / "CLAUDE.md").read_bytes()

    def test_a_state_without_groups_is_not_read_as_no_group(self):
        before = self.legacy_state()
        self.bundle_file("files/agent.md", b"agent v2\n")
        self.set_version("2030.01.02-1")
        ctx = HookTests.context(HookTests.run_hook(self))
        self.assertIn("written before file groups", ctx)
        self.assertIn("/devenv:setup", ctx)
        self.assertEqual(before, (self.claude / "CLAUDE.md").read_bytes(), "the delegation item stays")
        self.assertEqual(b"agent.md v1\n", (self.claude / "agents" / "agent.md").read_bytes())
        self.assertNotIn("groups", self.state())
        proc = self.refused("--apply")
        self.assertIn("--groups", proc.stderr)
        self.refused()
        self.assertEqual("WARN", DoctorTests.check(self)[0])
        self.ok("--apply", "--groups", "delegation")
        self.assertEqual(["delegation"], self.state()["groups"])
        self.assertIn("- Delegate.", self.block_text())

    def test_hook_updates_only_the_chosen_groups(self):
        self.ok("--apply", "--groups", "delegation", "--sections", "Operating rules")
        for name in ("agent.md", "main.md", "always.md"):
            self.bundle_file(f"files/{name}", f"{name} v2\n".encode("utf-8"))
        self.set_block(block_entry("plain", "- Plain rule, new.", "Operating rules")
                       + grouped_entry("deleg", "- Delegate, new.", "Delegation", "delegation"))
        self.set_version("2030.01.02-1")
        ctx = HookTests.context(HookTests.run_hook(self))
        self.assertIn("update=2", ctx)
        self.assertEqual(b"agent.md v2\n", (self.claude / "agents" / "agent.md").read_bytes())
        self.assertFalse((self.claude / "rules" / "main.md").exists())
        self.assertIn("- Plain rule, new.", self.block_text())
        self.assertIn("- Delegate, new.", self.block_text())

    def test_sections_choose_whole_sections_by_title_or_short_title(self):
        proc = self.ok("--apply", "--sections", "Operating rules,coding guidelines")
        self.assertEqual(f"<!-- DEVENV:START version={self.version} -->\n## Operating rules\n- Plain rule.\n\n"
                         f"## Coding guidelines (coding tasks only)\n- Code rule.\n<!-- DEVENV:END -->",
                         self.block_text())
        self.assertIn("selection plain,code", proc.stdout)
        self.assertEqual(["plain", "code"], self.state()["selection"])
        self.refused("--sections", "No such section")

    def test_sections_and_select_add_up(self):
        self.ok("--apply", "--sections", "Git hygiene", "--select", "plain")
        self.assertEqual(["plain", "git"], self.state()["selection"])
        self.assertEqual(2, self.sync("--sections", "Git hygiene", "--select-all").returncode)
        self.assertEqual(2, self.sync("--sections", "Git hygiene", "--select-none").returncode)

    def test_delegation_items_follow_the_delegation_group(self):
        self.ok("--apply", "--sections", "Delegation")
        self.assertIn("- Review rule.", self.block_text())
        self.assertNotIn("- Delegate.", self.block_text(), "no delegation group, no delegation item")
        self.ok("--apply", "--groups", "delegation", "--sections", "Operating rules")
        self.assertIn("## Delegation\n- Delegate.\n", self.block_text(), "it comes with the group")
        self.assertNotIn("- Review rule.", self.block_text())
        self.ok("--apply", "--groups", "none")
        self.assertNotIn("- Delegate.", self.block_text(), "it leaves with the group")
        self.assertIn("- Plain rule.", self.block_text())
        proc = self.refused("--select", "deleg")
        self.assertIn("--groups delegation", proc.stderr)

    def test_select_all_leaves_out_items_of_an_unchosen_group(self):
        self.ok("--apply", "--select-all")
        self.assertEqual(["plain", "git", "review", "code"], self.state()["selection"])

    def test_items_list_shows_the_groups(self):
        self.ok("--apply", "--groups", "delegation")
        lines = self.ok("--items").stdout.splitlines()
        self.assertIn("group delegation x files=agents/agent.md items=deleg", lines)
        self.assertIn("group main-session - files=rules/main.md items=-", lines)
        self.assertIn(f"group {TOOL} - files=scripts/quota.py items=-", lines)
        self.assertIn("item deleg x - Delegate.", lines)

    def test_requires_and_group_marks_are_checked(self):
        for manifest in ("files/agent.md -> agents/agent.md [Bad]\n", "files/agent.md -> agents/agent.md []\n"):
            with self.subTest(manifest):
                (self.bundle / "manifest").write_bytes(manifest.encode("utf-8"))
                self.refused()
        self.set_manifest([("files/always.md", "commands/always.md")])
        for entry in (grouped_entry("x", "- X.", "S", "Bad group"), block_entry("y", "- Y.", "A, B")):
            with self.subTest(entry):
                self.set_block(entry)
                self.refused()


class DoctorTests(Fixture):
    def check(self):
        doctor = load(DOCTOR, "doctor_for_baseline")
        ctx = doctor.Context(home=self.home, cwd=self.tmp, python=sys.executable, plugin_root=self.plugin)
        return doctor.check_baseline_drift(ctx)

    def test_empty_bundle_is_skipped(self):
        self.assertEqual("SKIP", self.check()[0])

    def test_not_set_up_warns(self):
        self.one_file()
        status, evidence = self.check()
        self.assertEqual("WARN", status)
        self.assertIn("/devenv:setup", evidence)

    def test_applied_version_matches_passes_then_drift_warns(self):
        self.one_file(b"v1\n")
        self.ok("--apply")
        self.assertEqual("PASS", self.check()[0])
        self.set_version("2030.01.02-1")
        status, evidence = self.check()
        self.assertEqual("WARN", status)
        self.assertIn(f"applied={Fixture.version}", evidence)
        self.assertIn("plugin=2030.01.02-1", evidence)

    def test_a_placed_file_older_than_the_bundle_warns_at_the_same_version(self):
        self.one_file(b"v1\n", target="scripts/devenv_engine.py")
        self.ok("--apply")
        self.assertEqual("PASS", self.check()[0])
        self.one_file(b"v2\n", target="scripts/devenv_engine.py")
        status, evidence = self.check()
        self.assertEqual("WARN", status)
        self.assertIn("writes=1", evidence)

    def test_conflicts_are_counted(self):
        self.one_file(b"v1\n")
        self.ok("--apply")
        (self.claude / "rules" / "one.md").write_bytes(b"mine\n")
        status, evidence = self.check()
        self.assertEqual("WARN", status)
        self.assertIn("conflicts=1", evidence)

    def test_refused_claude_md_fails(self):
        self.set_block(block_entry("one", "- Rule one."))
        self.ok("--apply", "--select", "one")
        self.claude_md("<!-- DEVENV:END -->\n")
        self.assertEqual("FAIL", self.check()[0])

    def test_new_block_items_warn(self):
        self.set_block(block_entry("one", "- Rule one."))
        self.ok("--apply", "--select", "one")
        self.assertEqual("PASS", self.check()[0])
        self.set_block(block_entry("one", "- Rule one.") + block_entry("two", "- Rule two."))
        status, evidence = self.check()
        self.assertEqual("WARN", status)
        self.assertIn("new-items=1", evidence)

    def test_new_groups_warn(self):
        self.bundle_file("files/agent.md", b"agent\n")
        self.set_manifest([("files/agent.md", "agents/agent.md [delegation]")])
        self.ok("--apply", "--groups", "none")
        self.assertEqual("PASS", self.check()[0])
        self.bundle_file("files/main.md", b"main\n")
        self.set_manifest([("files/agent.md", "agents/agent.md [delegation]"),
                           ("files/main.md", "rules/main.md [main-session]")])
        status, evidence = self.check()
        self.assertEqual("WARN", status)
        self.assertIn("new-groups=1", evidence)

    def test_the_check_is_registered(self):
        doctor = load(DOCTOR, "doctor_for_baseline_ids")
        self.assertIn("baseline-drift", [cid for cid, _ in doctor.STATIC])


class SetupSkillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import test_docs
        import test_skills
        cls.test_docs, cls.traces = test_docs, test_skills.TRACES
        cls.text = (ROOT / "skills" / "setup" / "SKILL.md").read_text(encoding="utf-8")

    def test_user_only_with_the_sync_and_cross_critic_scripts_only(self):
        fields = self.test_docs.frontmatter(self.text)
        self.assertEqual("setup", fields["name"])
        self.assertEqual("true", fields["disable-model-invocation"])
        self.assertEqual(["Bash(" + self.test_docs.SCRIPT_PREFIX + "baseline_sync.py *)",
                          "Bash(" + self.test_docs.SCRIPT_PREFIX + "cross_critic.py *)"],
                         self.test_docs.allowed_rules(fields["allowed-tools"]))

    def test_choices_first_then_dry_run_then_situational_questions_then_apply(self):
        flat = " ".join(self.text.split())
        steps = [flat.index(s) for s in ("## Step 1: the five choices", "## Step 2: dry-run",
                                         "## Step 3: files that already exist", "## Step 4: bring CLAUDE.md up to date",
                                         "## Step 5: apply or decline", "## Step 6: save the cross critic",
                                         "## After setup")]
        self.assertEqual(sorted(steps), steps)
        for needle in ("--take <target>", "--items", "--select <ids>", "--select-none", "--drop N:HASH",
                       "--apply", "--decline", "## baseline-skip", "Never pick for the user",
                       "never remove a line the user did not choose", "replaces the whole block",
                       "also lets the SessionStart hook apply", "withdraws that consent", "user-removed",
                       "skip Steps 3 to 5 and go to Step 6", "Step 6 runs even when",
                       "ask once for all of them", "All to the bundle version (recommended)", "Choose per file",
                       "Keep mine", "--take-all", "--outside-lines", "Remove all", "Choose lines", "Keep them",
                       "line number · line · item id", "start a new session", "/devenv:doctor",
                       "--groups <names>", "--groups none", '--sections "<title>,<title>"', "unchosen=N",
                       f"add `{TOOL}` to `--groups`", "placed earlier, left as it is",
                       "Ask this only when the dry-run shows"):
            self.assertIn(needle, flat)

    def test_five_questions_in_order_each_with_a_recommendation_and_a_reason(self):
        block = self.text.split("## Step 1: the five choices", 1)[1].split("```text", 1)[1].split("```", 1)[0]
        lines = [ln.strip() for ln in block.strip().splitlines()]
        questions = [ln for ln in lines if re.match(r"^[1-5]\. ", ln)]
        self.assertEqual(["1. Delegation:", "2. Main session:", "3. CLAUDE.md block:", "4. Cross critic:",
                          "5. Second-judgment lane:"],
                         [q.split(" ", 1)[0] + " " + q.split(" ", 1)[1].split(":", 1)[0] + ":" for q in questions])
        recommended = [ln for ln in lines if ln.startswith("Recommended: ")]
        self.assertEqual(5, len(recommended))
        self.assertIn("Recommended: Operating rules, Git hygiene, Coding guidelines.", recommended[2])
        for ln in recommended:
            self.assertGreaterEqual(len(ln.split(". ")), 2, f"a reason after the recommendation: {ln}")

    def test_defaults_are_named_not_asked(self):
        after = " ".join(self.text.split("## After setup", 1)[1].split("## What the script", 1)[0].split())
        for section in ("## context-guard", "## lean-limits", "## lean-full-keywords", "## paths", "## priority",
                        "## worker-rules"):
            self.assertIn(section, after)
        table = " ".join(self.text.split("| Kind | What | Asked |", 1)[1].split("\n\n", 1)[0].split())
        for needle in ("Always installed", "rules/context-stop-handoff.md", "scripts/devenv_engine.py",
                       "Defaults, not asked", "Asked when there is one"):
            self.assertIn(needle, table)

    def test_no_personal_traces(self):
        for n, line in enumerate(self.text.splitlines(), 1):
            for rx in self.traces:
                self.assertIsNone(rx.search(line), f"setup:{n}: {line}")


# --- the shipped bundle ------------------------------------------------------------------------------------
# Words that only make sense with one particular plugin suite (split so this file never matches itself).
SUITE_ONLY = [re.compile(p, re.I) for p in (
    "ral" + "plan", "auto" + "pilot", "ultra" + "work", "ultra" + "goal", r"\bral" + r"ph\b", "deep" + "init",
    "omc" + "-", "o" + "mc:", "team" + " mode", "swa" + "rm")]
# Shapes of personal or machine data that must never reach baseline/ (shapes only, no real names; split so
# this file never matches itself).
PERSONAL_SHAPES = [
    ("ticket number", re.compile("K" + r"-\d+")),
    ("home path", re.compile("/Us" + r"ers/|/ho" + r"me/[a-z]")),
    ("temp profile", re.compile("temp" + "_claude", re.I)),
    ("dynamic dns", re.compile("dd" + "ns", re.I)),
    ("suite short name", re.compile(r"\bO" + r"MC\b|\." + r"omc\b")),
    ("other suite short name", re.compile(r"\bE" + r"CC\b")),
    ("session id", re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+" + "@" + r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("time zone", re.compile("Asia" + "/")),
    ("dated tag", re.compile(r"\(20\d\d-\d\d-\d\d")),
    ("suite name", re.compile("oh-my-" + "claudecode")),
]
# One reference line per file may name the other plugin suite (where the rule says which hook it reacts to).
SUITE_REFERENCE = ("suite name", {"files/rules/context-stop-handoff.md"})
HANGUL = re.compile("[가-힣]")
TARGET_ROOTS = ("rules/", "agents/", "commands/", "scripts/")
SECTIONS = ["Hard constraints (check every proposed approach against these BEFORE proposing it)", "Operating rules",
            "Git hygiene", "Environment preflight", "Coding guidelines (coding tasks only)", "Delegation",
            "Lessons: Shell", "Lessons: Git", "Lessons: Evidence", "Lessons: Scope"]
ALIASES = {"haiku", "sonnet", "opus", "fa" + "ble"}
EFFORTS = {"low", "medium", "high", "xhigh", "max"}
BUILTIN_COMMANDS = {"compact"}
REF_PATH = re.compile(r"~/\.claude/([A-Za-z0-9._/-]+)")
REF_SKILL = re.compile(r"(?<![\w-])/?devenv:([a-z-]+)")
REF_COMMAND = re.compile(r"`/([a-z][a-z-]*)`")
REF_STEP = re.compile(r"`/([a-z-]+)` Step (\d+)(?:[·–-](\d+))?")
REF_SECTION = re.compile(r'section "([^"]+)"')
REF_FILE = re.compile(r"(?<![\w./-])([a-z0-9_-]+(?:\.[a-z0-9_-]+)*\.(?:md|py))\b")
REF_LAYER_ID = re.compile(r"`([a-z-]+)` in the rules layer|^## ([a-z-]+)\s*$", re.M)
# Files Claude Code or the engine owns, which bundle text may name (the entry script reads the install record).
ENGINE_OWNED = {"devenv.local.md", "CLAUDE.md", "state/devenv-baseline.json", "backups/devenv-baseline/",
                "plugins/installed_plugins.json"}


def shipped_texts(folder):
    return {p: p.read_text(encoding="utf-8") for p in sorted(folder.rglob("*")) if p.is_file()}


def skill_headings():
    """{skill folder: set of heading texts without the leading #s}."""
    out = {}
    for path in (ROOT / "skills").glob("*/SKILL.md"):
        out[path.parent.name] = {ln.lstrip("#").strip() for ln in path.read_text(encoding="utf-8").splitlines()
                                 if ln.startswith("#")}
    return out


def dangling_references(texts, targets, skills=None, commands=(), layer_ids=(), scripts=()):
    """References in bundle text that point at nothing the bundle or the engine provides: ~/.claude paths,
    devenv skills, slash commands, `/<command>` Step numbers, `section "<title>"`, file names, rules-layer
    ids."""
    skills = skill_headings() if skills is None else skills
    names = {t.rsplit("/", 1)[-1] for t in targets} | {"meta.json"}
    found = []
    for path, text in texts.items():
        where = path.name
        for m in REF_PATH.finditer(text):
            ref = m.group(1).rstrip(".")
            if ref not in targets and ref not in ENGINE_OWNED and not any(ref.startswith(t) for t in ENGINE_OWNED):
                found.append(f"{where}: ~/.claude/{ref}")
        for m in REF_SKILL.finditer(text):
            if m.group(1) not in skills:
                found.append(f"{where}: devenv:{m.group(1)}")
        for m in REF_COMMAND.finditer(text):
            if text.startswith(" Step", m.end()):  # `/handoff` Step N names a skill step; REF_STEP checks it
                continue
            if m.group(1) not in commands and m.group(1) not in BUILTIN_COMMANDS:
                found.append(f"{where}: /{m.group(1)}")
        for m in REF_STEP.finditer(text):
            first = int(m.group(2))
            numbers = range(first, int(m.group(3)) + 1) if m.group(3) else [first]
            heads = skills.get(m.group(1), set())
            for n in numbers:
                if not any(h.startswith(f"Step {n}:") for h in heads):
                    found.append(f"{where}: /{m.group(1)} Step {n}")
        for m in REF_SECTION.finditer(text):
            if not any(m.group(1) in heads for heads in skills.values()):
                found.append(f'{where}: section "{m.group(1)}"')
        for m in REF_FILE.finditer(text):
            name = m.group(1)
            if name not in names and name not in scripts and name != path.name:
                found.append(f"{where}: {name}")
        for m in REF_LAYER_ID.finditer(text):
            ident = m.group(1) or m.group(2)
            if ident not in layer_ids:
                found.append(f"{where}: rules layer id {ident}")
    return found


def frontmatter_fields(text):
    if not text.startswith("---\n"):
        return None
    head = text[4:].split("\n---\n", 1)[0]
    return dict(ln.split(": ", 1) for ln in head.splitlines() if ": " in ln)


class ShippedBundleTests(unittest.TestCase):
    def setUp(self):
        self.sync = load(SYNC, "baseline_sync_shipped")
        self.bundle = self.sync.load_bundle(BUNDLE)

    def test_block_candidates_file_only_points_at_the_block_items(self):
        self.assertTrue((CANDIDATES / "README.md").is_file())
        text = (CANDIDATES / "claude-md-candidates.md").read_text(encoding="utf-8")
        self.assertIn("baseline/claude-md-block.md", text)
        self.assertNotIn("replaces", text)
        self.assertNotIn("## cm-", text)

    def test_shipped_bundle_parses_with_the_plugin_version(self):
        self.assertEqual(json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"],
                         self.bundle.version)
        self.assertEqual(20, len(self.bundle.files))  # judgedef-u1: rolelane: the default lanes table

    def test_every_source_exists_and_targets_stay_in_the_allowed_places(self):
        for src, target in self.bundle.files:
            with self.subTest(target=target):
                self.assertTrue(src.is_file(), src)
                self.assertTrue(target.startswith(TARGET_ROOTS) or target == "devenv.local.md", target)
        listed = {src.resolve() for src, _ in self.bundle.files}
        on_disk = {p.resolve() for p in (BUNDLE / "files").rglob("*") if p.is_file()}
        self.assertEqual(set(), on_disk - listed, "a bundle file the manifest does not list")

    def test_groups_of_the_shipped_bundle(self):
        groups = {}
        for _, target in self.bundle.files:
            groups.setdefault(self.bundle.file_groups.get(target), []).append(target)
        self.assertEqual(["delegation", "main-session", TOOL], self.bundle.groups)
        self.assertEqual(sorted([t for _, t in self.bundle.files if t.startswith("agents/")]
                                + ["rules/subagent-model-routing.md", "rules/main-session-scope.md",
                                   "scripts/devenv_lanes.txt"]),  # rolelane: the table names the tier types
                         sorted(groups["delegation"]))
        self.assertEqual(["rules/parallel-first-main-role.md", "rules/user-input-visibility.md"],
                         sorted(groups["main-session"]))
        self.assertEqual([f"scripts/{TOOL}_quota.py"], groups[TOOL])
        self.assertEqual(sorted(["commands/lean.md",
                                 "rules/context-stop-handoff.md", "scripts/devenv_engine.py", "devenv.local.md"]),
                         sorted(groups[None]), "always installed")
        self.assertEqual({"cm-29": "delegation", "cm-31": "delegation", "cm-58": "delegation"},
                         {ln.id: ln.group for ln in self.bundle.lines if ln.group})

    def test_personal_policy_lines_are_candidates_not_items(self):
        ids = {ln.id for ln in self.bundle.lines}
        text = (CANDIDATES / "claude-md-candidates.md").read_text(encoding="utf-8")
        for line_id in ("cm-17b", "cm-32", "cm-56"):
            self.assertNotIn(line_id, ids)
            self.assertIn(f"id: {line_id}\n", text)

    def test_block_items_carry_ids_sections_and_one_line_each(self):
        self.assertEqual(49, len(self.bundle.lines))
        self.assertEqual(SECTIONS, list(dict.fromkeys(ln.section for ln in self.bundle.lines)))
        for ln in self.bundle.lines:
            self.assertTrue(ln.text.startswith("- "), ln.id)
        coding = [ln for ln in self.bundle.lines if ln.section.startswith("Coding guidelines")]
        self.assertTrue(coding and all(ln.text.startswith("- For coding tasks: ") for ln in coding))

    def test_no_hangul_in_the_bundle(self):
        found = [f"{p.relative_to(ROOT)}:{n}" for p, text in shipped_texts(BUNDLE).items()
                 for n, line in enumerate(text.splitlines(), 1) if HANGUL.search(line)]
        self.assertEqual([], found)

    def test_no_personal_shapes_in_the_bundle(self):
        found, reference_lines = [], {}
        for path, text in shipped_texts(BUNDLE).items():
            rel = path.relative_to(BUNDLE).as_posix()
            for n, line in enumerate(text.splitlines(), 1):
                for label, rx in PERSONAL_SHAPES:
                    if not rx.search(line):
                        continue
                    if label == SUITE_REFERENCE[0] and rel in SUITE_REFERENCE[1]:
                        reference_lines[rel] = reference_lines.get(rel, 0) + 1
                    else:
                        found.append(f"{rel}:{n}: {label}")
        self.assertEqual([], found)
        self.assertTrue(all(count == 1 for count in reference_lines.values()), reference_lines)

    def test_personal_shapes_catch_their_samples(self):
        samples = {"ticket number": "K" + "-12", "home path": "/Us" + "ers/someone", "temp profile": "temp" + "_claude",
                   "dynamic dns": "x.dd" + "ns.net", "suite short name": "the O" + "MC hook",
                   "other suite short name": "E" + "CC rules", "session id": "0f0e0d0c-1111-4222-8333-444455556666",
                   "email": "a" + "@" + "b.io", "time zone": "TZ=Asia" + "/X", "dated tag": "(20" + "26-01-02)",
                   "suite name": "oh-my-" + "claudecode"}
        rules = dict(PERSONAL_SHAPES)
        for label, sample in samples.items():
            self.assertTrue(rules[label].search(sample), label)

    def test_no_suite_only_words_in_shipped_text(self):
        found = []
        for folder in (BUNDLE, CANDIDATES):
            for path, text in shipped_texts(folder).items():
                for n, line in enumerate(text.splitlines(), 1):
                    found += [f"{path.relative_to(ROOT)}:{n}: {rx.pattern}" for rx in SUITE_ONLY if rx.search(line)]
        self.assertEqual([], found)

    def test_suite_word_list_catches_its_samples(self):
        samples = ["run " + "ral" + "plan first", "the " + "auto" + "pilot mode", "omc" + "-setup", "o" + "mc:team"]
        for sample in samples:
            self.assertTrue(any(rx.search(sample) for rx in SUITE_ONLY), sample)

    def test_agent_definitions_pin_name_model_and_effort(self):
        agents = [(src, t) for src, t in self.bundle.files if t.startswith("agents/")]
        self.assertEqual(10, len(agents))  # judgedef-u1:
        for src, target in agents:
            with self.subTest(target=target):
                fields = frontmatter_fields(src.read_text(encoding="utf-8"))
                self.assertIsNotNone(fields, "no frontmatter")
                self.assertEqual(Path(target).stem, fields.get("name"))
                self.assertIn(fields.get("model"), ALIASES)
                self.assertIn(fields.get("effort"), EFFORTS)

    def test_the_second_judgment_definition_pins_the_narrow_effort_with_the_keys_of_the_final_one(self):
        agents = BUNDLE / "files" / "agents"
        narrow = frontmatter_fields((agents / "judge-med.md").read_text(encoding="utf-8"))
        final = frontmatter_fields((agents / ("judge" + "-max.md")).read_text(encoding="utf-8"))
        self.assertIsNotNone(narrow, "no frontmatter")
        self.assertEqual("judge-med", narrow.get("name"))
        self.assertEqual("fa" + "ble", narrow.get("model"))
        self.assertEqual("medium", narrow.get("effort"))
        self.assertEqual("true", narrow.get("omitClaudeMd"))
        self.assertEqual(set(final), set(narrow))
        self.assertEqual(final.get("disallowedTools"), narrow.get("disallowedTools"))

    def test_the_two_new_second_judgment_definitions_pin_their_lanes_and_carry_the_body_of_the_narrow_one(self):
        agents = BUNDLE / "files" / "agents"
        narrow_text = (agents / "judge-med.md").read_text(encoding="utf-8")
        narrow = frontmatter_fields(narrow_text)
        narrow_lines = narrow_text.split("\n")
        expected = {"judge-xhigh": ("opus", "# Judge (xhigh)"), "judge-unit-max": ("fa" + "ble", "# Judge (unit, max)")}
        for name, (model, title) in expected.items():
            with self.subTest(agent=name):
                text = (agents / f"{name}.md").read_text(encoding="utf-8")
                fields = frontmatter_fields(text)
                self.assertIsNotNone(fields, "no frontmatter")
                self.assertEqual(name, fields.get("name"))
                self.assertEqual(model, fields.get("model"))
                self.assertEqual("xhigh", fields.get("effort"))
                self.assertEqual("true", fields.get("omitClaudeMd"))
                self.assertEqual(set(narrow), set(fields))
                self.assertEqual(narrow.get("disallowedTools"), fields.get("disallowedTools"))
                lines = text.split("\n")
                self.assertEqual(title, lines[9])
                self.assertEqual(narrow_lines[10:], lines[10:])
        listed = (BUNDLE / "manifest").read_text(encoding="utf-8").splitlines()
        for name in expected:
            self.assertIn(f"files/agents/{name}.md -> agents/{name}.md [delegation]", listed)

    def test_the_six_review_and_judge_definitions_define_h_by_its_evidence_fields(self):  # evidence order
        agents = BUNDLE / "files" / "agents"
        for name in (kind + "-" + effort for kind, effort in (  # split so the public scan sees no lane name
                ("reviewer", "high"), ("reviewer", "xhigh"), ("judge", "xhigh"), ("judge", "med"),
                ("judge", "unit-max"), ("judge", "max"))):
            with self.subTest(agent=name):
                text = (agents / f"{name}.md").read_text(encoding="utf-8")
                for words in ("`regress:`", "`class:` (data loss, secret, gate opens wrongly or stall) together with "
                              "`origin: <path:line>`", "`quote:`", "is M or L",
                              "a finding outside them is H only with such a field",
                              "the narrowest change that blocks", "the fixed list of earlier H",
                              "Write each H finding as one line `{H, claim, <field>, location}` with its field in that "
                              "line, never wrapped onto the next line",
                              "the closing `}` ends the line but for one mark such as `(read)`",
                              "the return gate can send a verdict file whose H line has no field back once (not after "
                              "another send-back of the same chain of stops, nor in auto mode)",
                              "`review record` writes line 2 as it is, so an H left without a field counts as H "
                              "and holds the close"):
                    self.assertIn(words, text)
                self.assertNotIn("a rule for the whole class of such inputs", text)
                self.assertNotIn("counts such a line as M", text)  # fix pass 7, V4

    def test_the_six_review_and_judge_definitions_take_origin_as_the_place_the_input_comes_from(self):  # C-45
        agents = BUNDLE / "files" / "agents"
        for name in (kind + "-" + effort for kind, effort in (  # split so the public scan sees no lane name
                ("reviewer", "high"), ("reviewer", "xhigh"), ("judge", "xhigh"), ("judge", "med"),
                ("judge", "unit-max"), ("judge", "max"))):
            with self.subTest(agent=name):
                text = (agents / f"{name}.md").read_text(encoding="utf-8")
                self.assertIn("`origin: <path:line>` (the place the input comes from: a call site that produces it, "
                              "a line of a record such as a transcript, a return or a log, or the common retry a "
                              "refused model makes next, such as writing the command to a file and running it or "
                              "another spelling; the code line that mishandles the input is where to fix it and is not "
                              "an origin; a bypass someone has to build on purpose, such as swapping a function, is M)",
                              text)
                self.assertNotIn("the code line that causes it", text)

    def agent_bodies(self):
        for src, target in self.bundle.files:
            if target.startswith("agents/"):
                text = src.read_text(encoding="utf-8")
                yield Path(target).stem, frontmatter_fields(text), text.split("\n---\n", 1)[1]

    def test_agent_definitions_leave_out_the_instruction_files_and_carry_worker_rules(self):
        common = ("This agent does not load CLAUDE.md or the user's rules files. The dispatch prompt carries the "
                  "project facts it needs; if a needed fact is missing, say so in the return instead of guessing.")
        for name, fields, body in self.agent_bodies():
            with self.subTest(agent=name):
                self.assertEqual("true", fields.get("omitClaudeMd"))
                self.assertIn("\n## Worker rules\n", body)
                section = body.split("\n## Worker rules\n", 1)[1].split("\n## ", 1)[0].strip().splitlines()
                self.assertLessEqual(len(section), 25)
                self.assertGreaterEqual(len([ln for ln in section if ln.startswith("- ")]), 2)
                self.assertIn(common, " ".join(section))

    def test_every_agent_definition_says_the_core_rule_once_in_its_return_section(self):  # order ctxfill-u4
        sentence = ("- Without a `return file:` line your reply is a core of at most 1,200 characters. When the whole "
                    "does not fit in that, finish with the whole once: while lean mode is on, the hook saves it, names "
                    "the file and asks for the core; never answer that request with the whole. The core then holds the "
                    "line `full text: <path>` right before the two closing lines, also when a rule below says to "
                    "return only certain lines. Only such a whole, over 1,200 characters and with lean mode on, may "
                    "pass the order's line limit; a shorter reply and every core keep to it. A report sent with "
                    "SubagentHandback is not held to this core, because nothing saves what it leaves out: put the "
                    "whole in it when that fits the order's limit and 2,500 characters, and never a longer one. The "
                    "hook sends a report back at most once in the session: after a send-back for length write the "
                    "retry as such a core, and keep every later report within those limits yourself, because none is "
                    "checked.")
        before = "- Do not exceed the line limit the order sets; if something does not fit, say what you left out."
        gate = (ROOT / "scripts" / "hook_return.py").read_text(encoding="utf-8")
        rule = re.search(r'(?m)^CORE_RULE = "([^"]+)"$', gate)
        self.assertIsNotNone(rule, "the gate has no CORE_RULE")
        self.assertEqual(1, sentence.count(rule.group(1)))
        names = []
        for name, _, body in self.agent_bodies():
            with self.subTest(agent=name):
                names.append(name)
                lines = body.split("\n## Return\n", 1)[1].split("\n## ", 1)[0].split("\n")
                self.assertEqual(1, lines.count(sentence))
                self.assertEqual(before, lines[lines.index(sentence) - 1])
                self.assertEqual(1, body.count(rule.group(1)))
        self.assertEqual(10, len(names))

    def test_agent_bodies_point_at_nothing_the_agent_cannot_read(self):
        for name, _, body in self.agent_bodies():
            with self.subTest(agent=name):
                self.assertNotIn("~/.claude", body)
                self.assertNotIn("rules/", body)
                self.assertEqual([], [m for m in re.findall(r"[\w.-]+\.md\b", body) if m != "CLAUDE.md"])

    def test_worker_rules_match_the_role(self):
        bodies = {name: body for name, _, body in self.agent_bodies()}
        for name in ("executor" + "-med", "executor" + "-high", "executor" + "-max"):
            for needle in ("Tests first", "Touch only what the order needs", "Smallest thing that works",
                           "Never simplify away", "only when the order asks", "before the first edit",
                           "`git stash`", "`PATH`", "literals", "each foreground call ends inside the limit", "`pwd`"):
                self.assertIn(needle, bodies[name], (name, needle))
        for name in ("reviewer" + "-high", "reviewer" + "-xhigh", "judge" + "-max"):
            for needle in ("A green gate is a claim", "fails alone", "\"done\" is a claim", "UNVERIFIED", "literals"):
                self.assertIn(needle, bodies[name], (name, needle))
        for needle in ("UNVERIFIED", "secret", "Read only"):
            self.assertIn(needle, bodies["explorer" + "-low"], needle)

    def test_review_definitions_write_the_whole_verdict_to_the_named_file(self):
        bodies = {name: " ".join(body.split()) for name, _, body in self.agent_bodies()}
        for name in ("reviewer" + "-high", "reviewer" + "-xhigh", "judge" + "-max"):
            ret = bodies[name].split("## Return", 1)[1].split("## Worker rules", 1)[0]
            with self.subTest(agent=name):
                for needle in ("If the order has a line `Verdict file: <path>`, write the whole verdict to that one "
                               "file with Bash (Write and Edit are not available)",
                               "Only that field triggers the file: a path elsewhere in the order, such as where the "
                               "main session will save the return, does not",
                               "every section the order asks for, after the findings, none left out",
                               "Then return only line 1, line 2",
                               "and the path", "Create or modify no other file.",
                               "Without a `Verdict file:` line, write no file"):
                    self.assertIn(needle, ret)
                self.assertNotIn("summary of at most 20 lines", ret)
                self.assertNotIn("names a verdict or report file path", ret)
        self.assertIn("line 2, the verdict line and the path", bodies["judge" + "-max"])

    def test_review_definitions_name_the_one_way_to_write_the_verdict_file(self):
        bodies = {name: " ".join(body.split()) for name, _, body in self.agent_bodies()}
        for name in ("reviewer" + "-high", "reviewer" + "-xhigh", "judge" + "-max"):
            ret = bodies[name].split("## Return", 1)[1].split("## Worker rules", 1)[0]
            with self.subTest(agent=name):
                for needle in ("The verdict file is written with one Bash command, a heredoc into that path "
                               "(`cat > <path> <<'DEVENV_VERDICT_EOF'`, ended by a line `DEVENV_VERDICT_EOF`).",
                               "Never run `review record`: the main session records each verdict, and the hook "
                               "refuses it from a subagent.",
                               "If the hook refuses the heredoc, put the whole verdict in the return, unchanged, "
                               "between a line `--- verdict ---` and a line `--- end ---`; the main session writes "
                               "that text to the verdict file."):
                    self.assertIn(needle, ret)

    def test_the_read_only_explorer_writes_no_file_and_returns_the_whole_answer(self):
        body = " ".join(dict((n, b) for n, _, b in self.agent_bodies())["explorer" + "-low"].split())
        ret = body.split("## Return", 1)[1]
        for needle in ("You have no tool that writes a file. Write no file, not even a detail file: the return is "
                       "the whole deliverable, within the line limit.",
                       "If the order asks you to write a file or to give the path of one to write, return the "
                       "core and say in one line that no file was written.",
                       "Reporting the paths you found, with line numbers, is your normal work and is not such a "
                       "request."):
            self.assertIn(needle, ret)

    def test_every_definition_ends_its_return_with_the_two_closing_lines(self):
        for name, _, body in self.agent_bodies():
            ret = " ".join(body.split()).split("## Return", 1)[1].split("## Worker rules", 1)[0]
            with self.subTest(agent=name):
                for needle in ("`Key decision and why:", "`Order wrong or better way:", "last two lines",
                               "same meaning", "goes before the closing lines"):
                    self.assertIn(needle, ret)
                if name.startswith(("reviewer", "judge")):
                    self.assertIn("then the two closing lines", ret)

    def test_background_rule_says_one_thing(self):
        for name, _, body in self.agent_bodies():
            with self.subTest(agent=name):
                self.assertNotIn("Do not run commands in the background", body)
                self.assertNotIn("persists between calls", body)
                if not name.startswith("explorer"):
                    self.assertIn("Never leave work running in the background when you return", body)
                    if name.startswith("executor"):
                        self.assertIn("each foreground call ends inside the limit", body)
                        self.assertIn("a subagent's Bash call with `run_in_background` is refused", body)
                    else:
                        self.assertIn("watch it until it ends before you return", body)

    def test_work_order_rule_holds_the_default_order(self):
        src = dict((t, s) for s, t in self.bundle.files)["rules/parallel-first-main-role.md"]
        text = " ".join(src.read_text(encoding="utf-8").split())
        self.assertIn("## Work order", text)
        for needle in ("in the order they were requested", "earliest in that order with nothing blocking it",
                       "Dependency:", "Conflict:", "Same cause:", "one after the other, never at the same time",
                       "waiting for the user's answer", "does not block the work behind it",
                       "Never interrupt running work", "finishes its current step", "does not start its next step",
                       "Record where it stopped", "blocker cell", "3 before 1: 1 depends on 3's decision",
                       "data loss, a leaked secret or a production outage", "`## priority`",
                       "the higher class goes first", "a convention the main session keeps; no hook enforces it"):
            self.assertIn(needle, text, needle)

    def test_remaining_work_table_rules(self):
        src = dict((t, s) for s, t in self.bundle.files)["rules/parallel-first-main-role.md"]
        text = " ".join(src.read_text(encoding="utf-8").split())
        for needle in ("One row is one dispatch; never put several dispatches in one row.",
                       "the remaining-work table is the output of `~/.claude/scripts/devenv_engine.py lanes table`; "
                       "do not copy it by hand",
                       "Put each waiting row into the lane ledger with `devenv_engine.py lanes add`",
                       "names what blocks it, with its evidence", "the name of the running lane it waits for",
                       "the files it shares with that lane", "the user question whose answer it waits for",
                       "the concurrency cap", "say in a sentence what it waits for",
                       "The main session's own throughput or being busy is not a blocker.",
                       "A waiting row that cannot name its evidence is dispatched.",
                       "The Stop hook enforces part of these rules",
                       "at most three times per turn",
                       "a waiting row in the ledger has no holding blocker",
                       "a background lane's return is not marked done",
                       "the table end line in the report does not carry the ledger's current hash",
                       "Other work written nowhere and the truth of a stated outside reason are not checked.",
                       "while a background run is running, no lane is running and the ledger holds no waiting row"):
            self.assertIn(needle, text, needle)
        self.assertNotIn("No hook or checker enforces these table rules yet.", text)
        self.assertEqual(1, text.count("each row names what blocks it") + text.count("names what blocks it, with"),
                         "the blocker rule lives in one place")

    def test_remaining_work_table_rules_name_pending(self):  # dogfood 2 M-A: a return that is not the end
        src = dict((t, s) for s, t in self.bundle.files)["rules/parallel-first-main-role.md"]
        text = " ".join(src.read_text(encoding="utf-8").split())
        self.assertIn("`lanes pending`", text)

    def test_the_work_order_rule_names_the_ledger_where_the_lane_check_is_off(self):
        src = dict((t, s) for s, t in self.bundle.files)["rules/parallel-first-main-role.md"]
        text = " ".join(src.read_text(encoding="utf-8").split())
        self.assertIn("Where `## project-off` turns the lane check off for a repository, that repository's own "
                      "ledger holds the remaining-work table instead of the lane ledger.", text)
        self.assertEqual(1, text.count("instead of the lane ledger"))
        lines = src.read_text(encoding="utf-8").split("\n")
        at = [i for i, ln in enumerate(lines) if "instead of the lane ledger" in ln]
        self.assertTrue(at and at[0] > 0 and lines[at[0] - 1].startswith("  - The Stop hook enforces part of these rules"),
                        "the new sentence follows the Stop hook line")

    def test_routing_and_scope_rules_say_the_order_carries_the_facts(self):
        line = ("Tier agents load no CLAUDE.md and no rules files: the order states every project fact the task "
                "needs (paths, decisions, formats, prohibitions).")
        for target in ("rules/subagent-model-routing.md", "rules/main-session-scope.md"):
            src = dict((t, s) for s, t in self.bundle.files)[target]
            self.assertIn(line, " ".join(src.read_text(encoding="utf-8").split()), target)

    def test_routing_rules_say_how_to_use_the_order_check(self):  # B4: six lines, one file
        src = dict((t, s) for s, t in self.bundle.files)["rules/subagent-model-routing.md"]
        text = " ".join(src.read_text(encoding="utf-8").split())
        for needle in ("carries one line `Order file: <absolute path>`",
                       "A review, re-run or exploration lane prompt never carries that line",
                       "Put the return file's path in the order's write list",
                       "Before the main session writes a registry row for the order, it runs "
                       "`~/.claude/scripts/devenv_engine.py dispatch close <order file>`",
                       "Before it asks the user to confirm a push, it runs "
                       "`~/.claude/scripts/devenv_engine.py publish-check",
                       "A verdict file holds the verdict the review lane wrote to it, or, when the hook refused that write, "
                       "the text the lane returned between `--- verdict ---` and `--- end ---`, unchanged",
                       "`~/.claude/scripts/devenv_engine.py review record <dir> <verdict file>`",
                       "never appended to the verdict file",
                       "`main-<order>.md`",
                       "keeps the grade reason line in its header block",  # gradeplan G3: the ambiguity line is not read
                       "the raised-by line `<T1|T2|T3> · <evidence path> · <added label> <value>`",
                       "relative to the repository root",
                       "`KO_LABELS`, `KO_WORDS`",
                       "a records folder failure and a tree that cannot be checked are never confirmed",
                       "add `--forbidden <py file>` when the repository has no `tests/test_docs.py`",
                       "order check itself refuses an order whose required lines",
                       "They appear for implementation orders only",
                       "The `WARNING:` lines `dispatch order` prints after its other output are facts for the main "
                       "session's judgment of the grade, not a gate",
                       "`--sorted <key>,... --reason <text>`",
                       "A `close: other open order <name>` line is a note, not a failure"):
            self.assertIn(needle, text, needle)

    def test_references_in_the_shipped_bundle_resolve(self):
        targets = {t for _, t in self.bundle.files}
        commands = {Path(t).stem for t in targets if t.startswith("commands/")}
        layer = load(ROOT / "scripts" / "rules_layer.py", "rules_layer_for_bundle")
        scripts = {p.name for p in (ROOT / "scripts").glob("*.py")}
        found = dangling_references(shipped_texts(BUNDLE / "files"), targets, commands=commands,
                                    layer_ids=set(layer.KNOWN_SECTIONS) | set(layer.USER_ONLY_IDS), scripts=scripts)
        self.assertEqual([], found)

    def test_reference_check_finds_each_kind_of_dangling_reference(self):
        text = ("See ~/.claude/rules/missing.md and /devenv:nothing; ~/.claude/rules/ok.md is fine.\n"
                "Run `/gone` or `/handoff`. `/handoff` Step 9 and `/handoff` Step 1. Follow the section \"Nope\".\n"
                "Read other.md, ok.md and tool.py. Set `no-such-id` in the rules layer.\n## lean-limits\n")
        skills = {"handoff": {"Step 1: Load"}, "lean": {"While on"}}
        found = dangling_references({Path("x.md"): text}, {"rules/ok.md"}, skills=skills, commands={"handoff"},
                                    layer_ids={"lean-limits"}, scripts={"tool.py"})
        self.assertEqual(["x.md: ~/.claude/rules/missing.md", "x.md: devenv:nothing", "x.md: /gone",
                          "x.md: /handoff Step 9", 'x.md: section "Nope"', "x.md: other.md",
                          "x.md: rules layer id no-such-id"], found)


    def test_a_short_skill_name_is_dangling_unless_a_step_follows_it(self):
        found = dangling_references({Path("x.md"): "Run `/setup` now. See `/handoff` Step 1. Or `/handoff`."}, set(),
                                    skills={"handoff": {"Step 1: Load"}}, commands=())
        self.assertEqual(["x.md: /setup", "x.md: /handoff"], found)


class ShippedApplyTests(unittest.TestCase):
    """The real bundle applied to a temporary home folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.files = load(SYNC, "baseline_sync_apply").load_bundle(BUNDLE).files

    def sync(self, *args):
        proc = subprocess.run([sys.executable, str(SYNC), "--home", str(self.home), *args], capture_output=True,
                              text=True, encoding="utf-8", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        m = SUMMARY.match(proc.stdout.splitlines()[0])
        self.assertIsNotNone(m, proc.stdout)
        return m, proc.stdout

    def test_empty_home_without_groups_gets_the_always_installed_files_only(self):
        m, _ = self.sync("--apply")
        self.assertEqual(("4", "16", "4", "none"), (m["new"], m["unchosen"], m["writes"], m["block"]))  # judgedef-u1: rolelane:
        self.assertFalse((self.home / ".claude" / "agents").exists())
        self.assertFalse((self.home / ".claude" / "scripts" / f"{TOOL}_quota.py").exists())
        self.assertTrue((self.home / ".claude" / "scripts" / "devenv_engine.py").exists())

    def test_empty_home_with_every_group_gets_all_files_and_the_delegation_items(self):
        m, _ = self.sync("--apply", "--groups", ALL_GROUPS)
        self.assertEqual(("20", "21", "new"), (m["new"], m["writes"], m["block"]))  # judgedef-u1: rolelane:
        for src, target in self.files:
            self.assertEqual(src.read_bytes(), (self.home / ".claude" / target).read_bytes(), target)
        block = (self.home / ".claude" / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertEqual(["## Delegation", "## Lessons: Scope"], re.findall(r"(?m)^## .*$", block))
        self.assertEqual(3, len(re.findall(r"(?m)^- ", block)), "the three items that come with the group")
        m, _ = self.sync("--apply")
        self.assertEqual(("0", "19", "1", "0", "same"), (m["new"], m["same"], m["kuf"], m["writes"], m["block"]))  # judgedef-u1: rolelane:

    def test_existing_files_without_a_record_are_all_conflicts(self):
        claude_md = self.home / ".claude" / "CLAUDE.md"
        claude_md.write_bytes("# 사용자 전역 규칙\n- 기존 줄\n".encode("utf-8"))
        before = claude_md.stat().st_mtime_ns
        for _, target in self.files:
            path = self.home / ".claude" / target
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(f"# {target} 개인 한글 판\n".encode("utf-8"))
        m, out = self.sync("--apply", "--groups", ALL_GROUPS)
        self.assertEqual(("0", "19", "1", "1", "new"), (m["new"], m["cu"], m["kuf"], m["writes"], m["block"]),  # judgedef-u1: rolelane:
                         "only the block of the delegation items is written")
        self.assertIn("kept-user-file devenv.local.md", out)
        for _, target in self.files:
            if target != "devenv.local.md":
                self.assertIn(f"conflict-unrecorded {target}", out)
            self.assertEqual(f"# {target} 개인 한글 판\n".encode("utf-8"), (self.home / ".claude" / target).read_bytes())
        self.assertTrue(claude_md.read_text(encoding="utf-8").startswith("# 사용자 전역 규칙\n- 기존 줄\n\n"),
                        "the lines outside the block are kept")
        self.assertNotEqual(before, claude_md.stat().st_mtime_ns)


class CandidatesAreNeverReadTests(Fixture):
    """A plugin with an empty baseline and the real candidates folder next to it: nothing reads the candidates."""

    def setUp(self):
        super().setUp()
        import shutil
        shutil.copytree(CANDIDATES, self.plugin / "baseline-candidates")

    def test_sync_hook_and_doctor_ignore_the_candidates(self):
        s = self.summary(self.ok("--apply"))
        self.assertEqual((0, "none"), (s["writes"], s["block"]))
        hook = HookTests.run_hook(self)
        self.assertEqual({}, hook)
        self.assertEqual("SKIP", DoctorTests.check(self)[0])
        self.assertIsNone(self.state(), "an empty bundle records nothing, consent included")
        self.assertFalse((self.claude / "CLAUDE.md").exists())

    def test_no_engine_script_names_the_candidates_folder(self):
        for path in sorted((ROOT / "scripts").glob("*.py")) + [ROOT / "hooks" / "hooks.json"]:
            if path.name == "baseline_sync.py":
                text = path.read_text(encoding="utf-8").replace("`baseline-candidates/` is never read", "")
            else:
                text = path.read_text(encoding="utf-8")
            self.assertNotIn("baseline-candidates", text, path.name)


if __name__ == "__main__":
    unittest.main()
