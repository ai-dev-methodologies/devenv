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
SUMMARY = re.compile(r"^baseline (dry-run|apply) version=(\S+) new=(\d+) update=(\d+) same=(\d+) "
                     r"conflict-modified=(\d+) conflict-unrecorded=(\d+) skipped=(\d+) block=(\S+) "
                     r"remove-lines=(\d+) writes=(\d+)$")


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def block_entry(line_id, text, replaces=(), more=None):
    """One entry of the block source. `more` maps a replaces index to its continuation lines."""
    out = [f"id: {line_id}", f"text: {text}"]
    for i, old in enumerate(replaces):
        out.append(f"replaces: {old}")
        for cont in (more or {}).get(i, ()):
            out.append(f"more: {cont}")
    return "\n".join(out) + "\n"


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
        keys = ("mode", "version", "new", "update", "same", "conflict-modified", "conflict-unrecorded", "skipped",
                "block", "remove-lines", "writes")
        values = dict(zip(keys, m.groups()))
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

    def test_baseline_skip_path_is_left_alone(self):
        self.one_file(b"bundle\n")
        self.user_layer("# user layer\n\n## baseline-skip\n- file: rules/one.md\n")
        proc = self.ok("--apply")
        s = self.summary(proc)
        self.assertEqual((1, 0), (s["skipped"], s["writes"]))
        self.assertIn("skipped rules/one.md", proc.stdout)
        self.assertFalse((self.claude / "rules" / "one.md").exists())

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
                              "text twice": "id: a\ntext: - one\ntext: - two\n",
                              "unknown key": "id: a\ntext: - one\nwhatever: x\n",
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
    def test_empty_block_never_opens_claude_md(self):
        path = self.claude_md("# mine\n- keep\n")
        before = path.stat().st_mtime_ns
        os.chmod(path, 0)  # unreadable: a run that opened it would fail
        self.addCleanup(os.chmod, path, 0o644)
        s = self.summary(self.ok("--apply"))
        self.assertEqual(("none", 0), (s["block"], s["writes"]))
        self.assertEqual(before, path.stat().st_mtime_ns)

    def test_block_is_created_when_claude_md_is_missing(self):
        self.set_block(block_entry("one", "- Rule one."))
        s = self.summary(self.ok("--apply"))
        self.assertEqual(("new", 1), (s["block"], s["writes"]))
        text = (self.claude / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertEqual(f"<!-- DEVENV:START version={self.version} -->\n- Rule one.\n<!-- DEVENV:END -->\n", text)
        self.assertEqual(sha(b"- Rule one."), self.state()["block_hash"])

    def test_block_is_appended_and_then_updated_in_place(self):
        self.claude_md("# Mine\n\n- my rule\n")
        self.set_block(block_entry("one", "- Rule one."))
        self.ok("--apply")
        text = (self.claude / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Mine\n\n- my rule\n\n<!-- DEVENV:START version="), text)
        with (self.claude / "CLAUDE.md").open("a", encoding="utf-8", newline="\n") as fh:
            fh.write("\n- added after the block\n")
        self.set_block(block_entry("one", "- Rule one, reworded.") + block_entry("two", "- Rule two."))
        self.set_version("2030.01.02-1")
        s = self.summary(self.ok("--apply"))
        self.assertEqual(("update", 1), (s["block"], s["writes"]))
        text = (self.claude / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertEqual("# Mine\n\n- my rule\n\n<!-- DEVENV:START version=2030.01.02-1 -->\n"
                         "- Rule one, reworded.\n- Rule two.\n<!-- DEVENV:END -->\n\n- added after the block\n", text)
        s = self.summary(self.ok("--apply"))
        self.assertEqual(("same", 0), (s["block"], s["writes"]))

    def test_user_modified_block_is_not_replaced(self):
        self.set_block(block_entry("one", "- Rule one."))
        self.ok("--apply")
        path = self.claude / "CLAUDE.md"
        edited = path.read_text(encoding="utf-8").replace("- Rule one.", "- Rule one, my way.")
        path.write_bytes(edited.encode("utf-8"))
        self.set_block(block_entry("one", "- Rule one, new."))
        proc = self.ok("--apply")
        s = self.summary(proc)
        self.assertEqual(("user-modified", 0), (s["block"], s["writes"]))
        self.assertEqual(edited.encode("utf-8"), path.read_bytes())
        proc = self.ok("--apply", "--take", "block")
        s = self.summary(proc)
        self.assertEqual(("user-modified", 1), (s["block"], s["writes"]))
        self.assertIn("block user-modified (take) lines=1", proc.stdout)
        self.assertIn("- Rule one, new.\n", path.read_text(encoding="utf-8"))
        self.assertIn("- Rule one, my way.", (self.backups()[-1] / "CLAUDE.md").read_text(encoding="utf-8"))

    def test_older_lines_stay_while_the_block_is_not_replaced(self):
        self.claude_md("- old rule\n<!-- DEVENV:START version=1 -->\n- my own block\n<!-- DEVENV:END -->\n")
        self.set_block(block_entry("one", "- Rule one.", ["- old rule"]))
        proc = self.ok("--apply")
        s = self.summary(proc)
        self.assertEqual(("unrecorded", 0, 0), (s["block"], s["remove-lines"], s["writes"]))
        self.assertTrue((self.claude / "CLAUDE.md").read_text(encoding="utf-8").startswith("- old rule\n"))

    def test_block_without_a_record_is_a_conflict(self):
        self.claude_md("- mine\n<!-- DEVENV:START version=1 -->\n- old text\n<!-- DEVENV:END -->\n")
        self.set_block(block_entry("one", "- Rule one."))
        s = self.summary(self.ok("--apply"))
        self.assertEqual(("unrecorded", 0), (s["block"], s["writes"]))

    def test_replaces_removes_only_sentence_lines(self):
        original = ("# Title\n"
                    "\n"
                    "- old rule [hook]\n"
                    "## Git hygiene\n"
                    "---\n"
                    "| a | b |\n"
                    "|---|---|\n"
                    "\n"
                    "```\n"
                    "- old rule [hook]\n"
                    "```\n"
                    "old paragraph line\n"
                    "\n"
                    "- tail\n")
        self.claude_md(original)
        replaces = ["- old rule [hook]", "## Git hygiene", "---", "| a | b |", "|---|---|", "", "```",
                    "old paragraph line"]
        self.set_block(block_entry("one", "- Rule one.", replaces))
        dry = self.ok()
        self.assertEqual(2, self.summary(dry)["remove-lines"])
        self.assertIn("remove-line 3: - old rule [hook]", dry.stdout)
        self.assertIn("remove-line 12: old paragraph line", dry.stdout)
        self.ok("--apply")
        text = (self.claude / "CLAUDE.md").read_text(encoding="utf-8")
        before_block = text.split("<!-- DEVENV:START")[0]
        self.assertEqual("# Title\n\n## Git hygiene\n---\n| a | b |\n|---|---|\n\n```\n- old rule [hook]\n```\n"
                         "\n- tail\n\n", before_block)
        self.assertEqual(b"# Title", self.backups()[0].joinpath("CLAUDE.md").read_bytes()[:7])

    def test_wrapped_item_is_kept_unless_every_line_is_listed(self):
        self.claude_md("- first half of a rule\n  second half\n- next\n")
        self.set_block(block_entry("one", "- Rule one.", ["- first half of a rule"]))
        dry = self.ok()
        self.assertEqual(0, self.summary(dry)["remove-lines"])
        self.assertIn("kept-line 1: - first half of a rule (the item continues on the next line)", dry.stdout)
        self.set_block(block_entry("one", "- Rule one.", ["- first half of a rule"], more={0: ["  second half"]}))
        self.ok("--apply")
        text = (self.claude / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("- next\n"), text)

    def test_item_with_nested_items_is_kept(self):
        self.claude_md("- parent rule\n  - child one\n- next\n")
        self.set_block(block_entry("one", "- Rule one.", ["- parent rule"]))
        dry = self.ok()
        self.assertEqual(0, self.summary(dry)["remove-lines"])
        self.assertIn("kept-line 1: - parent rule (the item continues on the next line)", dry.stdout)

    def test_new_claude_md_is_readable_by_others_like_a_normal_file(self):
        self.set_block(block_entry("one", "- Rule one."))
        self.ok("--apply")
        self.assertEqual(0o644, (self.claude / "CLAUDE.md").stat().st_mode & 0o777)

    def test_line_inside_a_paragraph_is_kept(self):
        self.claude_md("A paragraph starts here\nold line\n")
        self.set_block(block_entry("one", "- Rule one.", ["old line"]))
        dry = self.ok()
        self.assertEqual(0, self.summary(dry)["remove-lines"])
        self.assertIn("kept-line 2: old line (the line continues an item above it)", dry.stdout)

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
        self.set_block(block_entry("one", "- Rule one."))
        for name, text in cases.items():
            for args in ((), ("--apply",)):
                with self.subTest(name, args=args):
                    path = self.claude_md(text)
                    proc = self.refused(*args)
                    self.assertIn("CLAUDE.md", proc.stderr)
                    self.assertEqual(text.encode("utf-8"), path.read_bytes())
                    self.assertIsNone(self.state())

    def test_open_fence_at_the_end_refuses_to_append(self):
        path = self.claude_md("- a\n```\ncode without an end\n")
        self.set_block(block_entry("one", "- Rule one."))
        self.refused("--apply")
        self.assertEqual(b"- a\n```\ncode without an end\n", path.read_bytes())

    def test_crlf_and_bom_are_kept(self):
        raw = b"\xef\xbb\xbf# Mine\r\n\r\n- old rule\r\n- keep\r\n"
        path = self.claude_md(raw=raw)
        self.set_block(block_entry("one", "- Rule one.", ["- old rule"]))
        self.ok("--apply")
        data = path.read_bytes()
        self.assertTrue(data.startswith(b"\xef\xbb\xbf# Mine\r\n\r\n- keep\r\n"), data)
        self.assertNotIn(b"- old rule", data)
        self.assertEqual(0, data.count(b"\n") - data.count(b"\r\n"), "every line ends in CRLF")
        self.assertIn(b"\r\n- Rule one.\r\n<!-- DEVENV:END -->\r\n", data)
        self.summary(self.ok("--apply"))
        self.assertEqual(data, path.read_bytes(), "second run changes nothing")

    def test_symlinked_claude_md_is_refused(self):
        real = self.tmp / "dotfiles-CLAUDE.md"
        real.write_bytes(b"- mine\n")
        (self.claude / "CLAUDE.md").symlink_to(real)
        self.set_block(block_entry("one", "- Rule one."))
        proc = self.refused("--apply")
        self.assertIn("symbolic link", proc.stderr)
        self.assertEqual(b"- mine\n", real.read_bytes())

    def test_skipped_line_id_is_not_written_and_its_lines_stay(self):
        self.claude_md("- old one\n- old two\n")
        self.user_layer("## baseline-skip\n- line: two\n")
        self.set_block(block_entry("one", "- Rule one.", ["- old one"]) + block_entry("two", "- Rule two.", ["- old two"]))
        self.ok("--apply")
        text = (self.claude / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertNotIn("- Rule two.", text)
        self.assertIn("- old two\n", text)
        self.assertNotIn("- old one\n", text)

    def test_user_layer_replaces_lines_are_removed_too(self):
        self.claude_md("- 모든 호출은 모델을 명시한다. [hook]\n- keep\n")
        self.user_layer("## baseline-replaces\n- one: - 모든 호출은 모델을 명시한다. [hook]\n")
        self.set_block(block_entry("one", "- Every call names its model."))
        self.ok("--apply")
        text = (self.claude / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("- keep\n"), text)

    def test_drop_line_needs_the_hash_from_the_dry_run(self):
        self.claude_md("- same meaning, other words\n- keep\n")
        self.set_block(block_entry("one", "- Rule one."))
        dry = self.ok("--drop", "1")
        m = re.search(r"^drop-line (1:[0-9a-f]{12}) - same meaning, other words$", dry.stdout, re.M)
        self.assertIsNotNone(m, dry.stdout)
        self.refused("--apply", "--drop", "1")
        self.refused("--apply", "--drop", "1:000000000000")
        self.ok("--apply", "--drop", m.group(1))
        self.assertTrue((self.claude / "CLAUDE.md").read_text(encoding="utf-8").startswith("- keep\n"))

    def test_drop_refuses_structure_lines(self):
        self.claude_md("# Title\n- keep\n")
        self.set_block(block_entry("one", "- Rule one."))
        self.refused("--drop", "1")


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
        if home:
            argv += ["--home", str(self.home)]
        payload = {"session_id": SID, "cwd": str(self.tmp), "hook_event_name": "SessionStart", "source": "startup"}
        proc = subprocess.run(argv, input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8",
                              env=self.env(), cwd=str(self.tmp), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return json.loads(proc.stdout) if proc.stdout.strip() else {}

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
        self.ok("--apply")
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

    def test_refused_claude_md_gives_one_warning_line(self):
        self.set_block(block_entry("one", "- Rule one."))
        self.ok("--apply")
        self.claude_md("<!-- DEVENV:START version=1 -->\n- a\n")
        self.set_version("2030.01.02-1")
        out = self.run_hook()
        ctx = self.context(out)
        self.assertEqual(1, len(ctx.splitlines()), ctx)
        self.assertIn("not applied", ctx)
        self.assertIn("/devenv:setup", ctx)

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

    def test_conflicts_are_counted(self):
        self.one_file(b"v1\n")
        self.ok("--apply")
        (self.claude / "rules" / "one.md").write_bytes(b"mine\n")
        status, evidence = self.check()
        self.assertEqual("WARN", status)
        self.assertIn("conflicts=1", evidence)

    def test_refused_claude_md_fails(self):
        self.set_block(block_entry("one", "- Rule one."))
        self.claude_md("<!-- DEVENV:END -->\n")
        self.assertEqual("FAIL", self.check()[0])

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

    def test_user_only_with_the_sync_script_only(self):
        fields = self.test_docs.frontmatter(self.text)
        self.assertEqual("setup", fields["name"])
        self.assertEqual("true", fields["disable-model-invocation"])
        self.assertEqual(["Bash(" + self.test_docs.SCRIPT_PREFIX + "baseline_sync.py *)"],
                         self.test_docs.allowed_rules(fields["allowed-tools"]))

    def test_dry_run_first_then_questions_then_apply_or_decline(self):
        flat = " ".join(self.text.split())
        steps = [flat.index(s) for s in ("## Step 1: dry-run", "## Step 2: one question per conflict",
                                         "## Step 3: overlapping lines", "## Step 4: apply or decline")]
        self.assertEqual(sorted(steps), steps)
        for needle in ("--take <target>", "--take block", "--drop <N>", "--drop N:HASH", "--apply", "--decline",
                       "## baseline-skip", "## baseline-replaces", "Never pick for the user",
                       "never remove a line the user did not choose"):
            self.assertIn(needle, flat)

    def test_no_personal_traces(self):
        for n, line in enumerate(self.text.splitlines(), 1):
            for rx in self.traces:
                self.assertIsNone(rx.search(line), f"setup:{n}: {line}")


# --- the shipped bundle ------------------------------------------------------------------------------------
# Words that only make sense with one particular plugin suite (split so this file never matches itself).
SUITE_ONLY = [re.compile(p, re.I) for p in (
    "ral" + "plan", "auto" + "pilot", "ultra" + "work", "ultra" + "goal", r"\bral" + r"ph\b", "deep" + "init",
    "omc" + "-", "o" + "mc:", "team" + " mode", "swa" + "rm")]
REF_PATH = re.compile(r"~/\.claude/([A-Za-z0-9._/-]+)")
REF_SKILL = re.compile(r"/devenv:([a-z-]+)")
ENGINE_OWNED = {"devenv.local.md", "CLAUDE.md", "state/devenv-baseline.json", "backups/devenv-baseline/"}


def shipped_texts(folder):
    return {p: p.read_text(encoding="utf-8") for p in sorted(folder.rglob("*")) if p.is_file()}


def dangling_references(texts, targets, skills):
    """References in bundle text that point at nothing the bundle or the engine provides."""
    found = []
    for path, text in texts.items():
        for m in REF_PATH.finditer(text):
            ref = m.group(1).rstrip(".")
            if ref not in targets and ref not in ENGINE_OWNED and not any(ref.startswith(t) for t in ENGINE_OWNED):
                found.append(f"{path.name}: ~/.claude/{ref}")
        for m in REF_SKILL.finditer(text):
            if m.group(1) not in skills:
                found.append(f"{path.name}: /devenv:{m.group(1)}")
    return found


class ShippedBundleTests(unittest.TestCase):
    def setUp(self):
        self.sync = load(SYNC, "baseline_sync_shipped")

    def test_shipped_bundle_parses(self):
        bundle = self.sync.load_bundle(BUNDLE)
        self.assertEqual(json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"],
                         bundle.version)
        for src, target in bundle.files:
            self.assertTrue(src.is_file(), src)

    def test_candidates_folder_has_a_readme(self):
        self.assertTrue((CANDIDATES / "README.md").is_file())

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

    def test_references_in_the_shipped_bundle_resolve(self):
        bundle = self.sync.load_bundle(BUNDLE)
        targets = {t for _, t in bundle.files}
        skills = {p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")}
        texts = shipped_texts(BUNDLE)
        self.assertEqual([], dangling_references(texts, targets, skills))

    def test_reference_check_finds_a_dangling_reference(self):
        texts = {Path("x.md"): "See ~/.claude/rules/missing.md and /devenv:nothing; ~/.claude/rules/ok.md is fine."}
        found = dangling_references(texts, {"rules/ok.md"}, {"setup"})
        self.assertEqual(["x.md: ~/.claude/rules/missing.md", "x.md: /devenv:nothing"], found)


if __name__ == "__main__":
    unittest.main()
