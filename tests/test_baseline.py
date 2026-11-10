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
TARGET_ROOTS = ("rules/", "agents/", "commands/")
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
ENGINE_OWNED = {"devenv.local.md", "CLAUDE.md", "state/devenv-baseline.json", "backups/devenv-baseline/"}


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

    def test_shipped_bundle_parses_with_the_plugin_version(self):
        self.assertEqual(json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"],
                         self.bundle.version)
        self.assertEqual(16, len(self.bundle.files))

    def test_every_source_exists_and_targets_stay_in_the_allowed_places(self):
        for src, target in self.bundle.files:
            with self.subTest(target=target):
                self.assertTrue(src.is_file(), src)
                self.assertTrue(target.startswith(TARGET_ROOTS) or target == "devenv.local.md", target)
        listed = {src.resolve() for src, _ in self.bundle.files}
        on_disk = {p.resolve() for p in (BUNDLE / "files").rglob("*") if p.is_file()}
        self.assertEqual(set(), on_disk - listed, "a bundle file the manifest does not list")

    def test_block_has_no_rule_lines_until_the_user_picks_them(self):
        self.assertEqual([], self.bundle.lines)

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
        self.assertEqual(7, len(agents))
        for src, target in agents:
            with self.subTest(target=target):
                fields = frontmatter_fields(src.read_text(encoding="utf-8"))
                self.assertIsNotNone(fields, "no frontmatter")
                self.assertEqual(Path(target).stem, fields.get("name"))
                self.assertIn(fields.get("model"), ALIASES)
                self.assertIn(fields.get("effort"), EFFORTS)

    def test_references_in_the_shipped_bundle_resolve(self):
        targets = {t for _, t in self.bundle.files}
        commands = {Path(t).stem for t in targets if t.startswith("commands/")}
        layer = load(ROOT / "scripts" / "rules_layer.py", "rules_layer_for_bundle")
        scripts = {p.name for p in (ROOT / "scripts").glob("*.py")}
        found = dangling_references(shipped_texts(BUNDLE / "files"), targets, commands=commands,
                                    layer_ids=set(layer.KNOWN_SECTIONS), scripts=scripts)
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

    def test_empty_home_gets_all_files_and_no_claude_md(self):
        m, _ = self.sync("--apply")
        self.assertEqual(("16", "16", "none"), (m.group(3), m.group(11), m.group(9)))
        for src, target in self.files:
            self.assertEqual(src.read_bytes(), (self.home / ".claude" / target).read_bytes(), target)
        self.assertFalse((self.home / ".claude" / "CLAUDE.md").exists())
        m, _ = self.sync("--apply")
        self.assertEqual(("0", "16", "0"), (m.group(3), m.group(5), m.group(11)))

    def test_existing_files_without_a_record_are_all_conflicts(self):
        claude_md = self.home / ".claude" / "CLAUDE.md"
        claude_md.write_bytes("# 사용자 전역 규칙\n- 기존 줄\n".encode("utf-8"))
        before = claude_md.stat().st_mtime_ns
        for _, target in self.files:
            path = self.home / ".claude" / target
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(f"# {target} 개인 한글 판\n".encode("utf-8"))
        m, out = self.sync("--apply")
        self.assertEqual(("0", "16", "0"), (m.group(3), m.group(7), m.group(11)))
        for _, target in self.files:
            self.assertIn(f"conflict-unrecorded {target}", out)
            self.assertEqual(f"# {target} 개인 한글 판\n".encode("utf-8"), (self.home / ".claude" / target).read_bytes())
        self.assertEqual(before, claude_md.stat().st_mtime_ns)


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
        self.assertEqual(["devenv-baseline.json"], sorted(p.name for p in (self.claude / "state").iterdir()
                                                          if p.suffix == ".json"))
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
