"""Tests for the special file guard (TD-054): a file the hooks read from a user or repository path that is not a regular
file (a FIFO here; a device, socket or folder, or a link to one, takes the same path) is never opened, and the read
takes the reader's existing "cannot read" branch instead of hanging.

Each case runs in a child process under a 20 second timeout, because an open() blocked on a FIFO cannot be
interrupted in this process. Every case builds its own folders under a temporary folder and points HOME there, so the
real ~/.claude is never read or written. Skipped where os.mkfifo does not exist (Windows).
"""
import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
TIMEOUT = 20
SID = "00000000-0000-4000-8000-0000000000f1"
PRELUDE = (
    "import importlib.util, json, sys\n"
    "from pathlib import Path\n"
    "SCRIPTS, ARGS = Path(sys.argv[1]), sys.argv[2:]\n"
    "def load(name):\n"
    "    spec = importlib.util.spec_from_file_location('special_' + name, SCRIPTS / (name + '.py'))\n"
    "    mod = importlib.util.module_from_spec(spec)\n"
    "    spec.loader.exec_module(mod)\n"
    "    return mod\n"
    "def out(value):\n"
    "    print(json.dumps(value))\n"
)


@unittest.skipUnless(hasattr(os, "mkfifo"), "no FIFO on this platform")
class SpecialFileCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.claude = self.home / ".claude"
        self.claude.mkdir(parents=True)

    def fifo(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        os.mkfifo(path)
        return path

    def child(self, body, *args):
        """The JSON the child printed; fails when the child does not end within TIMEOUT."""
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        try:
            proc = subprocess.run([sys.executable, "-c", PRELUDE + body, str(SCRIPTS), *map(str, args)],
                                  capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.tmp),
                                  timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            self.fail(f"hung on a FIFO (no end within {TIMEOUT} s)")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def git_init(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", str(folder)], check=True, capture_output=True, timeout=60)
        return folder

    def hook(self, script, data, *args):
        """(exit code, stdout, stderr) of a hook script fed `data`; fails when it does not end within TIMEOUT."""
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        try:
            proc = subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)], input=json.dumps(data),
                                  capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.tmp),
                                  timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            self.fail(f"{script} hung on a FIFO (no end within {TIMEOUT} s)")
        return proc.returncode, proc.stdout, proc.stderr


class RulesLayerTests(SpecialFileCase):
    def test_rules_layer_section_warnings_fifo(self):
        layer = self.fifo(self.tmp / "proj" / ".claude" / "devenv.local.md")
        found = self.child("out(load('rules_layer').section_warnings(Path(ARGS[0])))\n", layer)
        self.assertEqual([f"WARNING: rules file unreadable: {layer}"], found)

    def test_rules_layer_sections_fifo(self):
        layer = self.fifo(self.tmp / "proj" / ".claude" / "devenv.local.md")
        found = self.child("try:\n"
                           "    load('rules_layer').sections(Path(ARGS[0])); out('read')\n"
                           "except FileNotFoundError:\n"
                           "    out('missing')\n"
                           "except OSError:\n"
                           "    out('unreadable')\n", layer)
        self.assertEqual("unreadable", found)

    def test_rules_layer_append_line_fifo(self):
        gitignore = self.fifo(self.tmp / "proj" / ".gitignore")
        found = self.child("try:\n"
                           "    load('rules_layer').append_line(Path(ARGS[0]), '.claude/devenv.local.md'); out('ok')\n"
                           "except OSError as exc:\n"
                           "    out(type(exc).__name__)\n", gitignore)
        self.assertEqual("OSError", found)


class HookReadTests(SpecialFileCase):
    def payload(self, tool, layer, **tool_input):
        return {"session_id": SID, "cwd": str(self.tmp), "hook_event_name": "PreToolUse", "tool_name": tool,
                "tool_input": dict(file_path=str(layer), **tool_input)}

    def test_hook_read_file_text_fifo(self):
        root = self.tmp / "root"
        layer = self.fifo(root / "devenv.local.md")  # the user layer under --root
        code, stdout, stderr = self.hook("hook_read.py", self.payload("Write", layer,
                                                                     content="## context-guard\noff: true\n"),
                                         "--root", root)
        self.assertEqual(0, code, stderr)
        self.assertEqual("deny", json.loads(stdout)["hookSpecificOutput"]["permissionDecision"])
        code, stdout, stderr = self.hook("hook_read.py", self.payload("Edit", layer, old_string="block: 94",
                                                                     new_string="block: 97"), "--root", root)
        self.assertEqual(0, code, stderr)  # the guard sees no text, as for a missing file; the stop's `section changed` follows
        self.assertEqual("", stdout.strip())

    def test_devenv_state_read_json_fifo_through_the_read_hook(self):
        root = self.tmp / "root"
        self.fifo(root / "lean-mode.json")
        target = self.tmp / "a.txt"
        target.write_text("a\n", encoding="utf-8")
        code, stdout, stderr = self.hook("hook_read.py", self.payload("Read", target), "--root", root)
        self.assertEqual(0, code, stderr)
        self.assertIn("lean mode state unreadable", json.loads(stdout)["systemMessage"])


class DevenvStateTests(SpecialFileCase):
    def test_devenv_state_read_json_fifo(self):
        state = self.fifo(self.claude / "state" / "lean-mode.json")
        found = self.child("ds = load('devenv_state')\n"
                           "try:\n"
                           "    out(['read', ds.read_json(Path(ARGS[0]))])\n"
                           "except ds.StateError as exc:\n"
                           "    out(['StateError', str(exc)])\n", state)
        self.assertEqual("StateError", found[0])
        self.assertIn("lean-mode.json", found[1])

    def test_devenv_state_regular_bytes_still_reads_a_file_and_a_link_to_one(self):
        path = self.tmp / "plain.json"
        path.write_text('{"on": true}', encoding="utf-8")
        link = self.tmp / "link.json"
        link.symlink_to(path)
        fifo = self.fifo(self.tmp / "pipe.json")
        found = self.child("ds = load('devenv_state')\n"
                           "res = []\n"
                           "for p in ARGS:\n"
                           "    try:\n"
                           "        res.append(ds.regular_bytes(Path(p)).decode('utf-8'))\n"
                           "    except FileNotFoundError:\n"
                           "        res.append('missing')\n"
                           "    except OSError:\n"
                           "        res.append('unreadable')\n"
                           "out(res)\n", path, link, fifo, self.tmp / "none.json", self.tmp)
        self.assertEqual(['{"on": true}', '{"on": true}', "unreadable", "missing", "unreadable"], found)

    def test_a_link_to_a_fifo_is_refused_too(self):
        fifo = self.fifo(self.tmp / "pipe.md")
        link = self.tmp / "devenv.local.md"
        link.symlink_to(fifo)
        found = self.child("out(load('rules_layer').section_warnings(Path(ARGS[0])))\n", link)
        self.assertEqual([f"WARNING: rules file unreadable: {link}"], found)


class HookAgentTests(SpecialFileCase):
    def test_hook_agent__gate_on_fifo(self):  # two underscores: the public scan (test_docs A9) refuses one
        self.fifo(self.claude / "state" / "devenv-baseline.json")
        found = self.child("agent = load('hook_agent')\n"
                           "try:\n"
                           "    out(['on', agent.gate_on(Path(ARGS[0]))])\n"
                           "except agent.Skip as exc:\n"
                           "    out(['Skip', str(exc)])\n", self.claude)
        self.assertEqual("Skip", found[0])
        self.assertIn("baseline state unreadable", found[1])


class HookContextTests(SpecialFileCase):
    def test_hook_context_auto_compact_window_fifo(self):
        self.fifo(self.claude / "settings.json")
        found = self.child("out(load('hook_context').auto_compact_window('claude-opus-4-1', ARGS[0]))\n", self.home)
        self.assertEqual([None, "settings.json unreadable (OSError)"], found)

    def test_hook_context_last_text_fifo(self):
        transcript = self.fifo(self.claude / "projects" / "-tmp" / f"{SID}.jsonl")
        self.assertIsNone(self.child("out(load('hook_context').last_text(ARGS[0]))\n", transcript))

    def test_hook_context_tail_usage_fifo(self):
        transcript = self.fifo(self.claude / "projects" / "-tmp" / f"{SID}.jsonl")
        found = self.child("out(load('hook_context').tail_usage(ARGS[0]))\n", transcript)
        self.assertEqual("transcript unreadable (OSError)", found)

    def test_hook_context_load_state_fifo(self):
        folder = self.claude / "state" / "context-guard"
        self.fifo(folder / f"{SID}.json")
        found = self.child("out(load('hook_context').load_state(Path(ARGS[0]), ARGS[1]))\n", folder, SID)
        self.assertEqual({"blocks": 0, "blocked_at": None, "blocked_pct": None, "step": None}, found)

    def test_hook_context_load_lane_state_fifo(self):
        folder = self.claude / "state" / "lanes" / "stop"
        self.fifo(folder / f"{SID}.json")
        found = self.child("out(load('hook_context').load_lane_state(Path(ARGS[0]), ARGS[1]))\n", folder, SID)
        self.assertTrue(found["damaged"])  # a count that cannot be read is said, not started again

    def test_hook_context_handoff_written_fifo(self):
        self.fifo(self.claude / "handoffs" / "2026-11-13-a-session.tmp")
        found = self.child("out(load('hook_context').handoff_written(ARGS[0], 0, ARGS[1]))\n", SID, self.home)
        self.assertFalse(found)


class EvidenceSealTests(SpecialFileCase):
    def setUp(self):
        super().setUp()
        self.state = self.tmp / "state"
        self.seals = self.state / "evidence-seal"

    def test_evidence_seal_read_seal_fifo(self):
        self.fifo(self.seals / f"{SID}.json")
        found = self.child("out(load('evidence_seal').read_seal(ARGS[0], ARGS[1]))\n", self.state, SID)
        self.assertEqual(["broken", None], found)  # damaged, never missing: a missing seal can end in a notice

    def test_evidence_seal_pruned_marker_fifo(self):
        self.fifo(self.seals / f"{SID}.pruned")
        self.assertFalse(self.child("out(load('evidence_seal').pruned_marker(ARGS[0], ARGS[1]))\n", self.state, SID))

    def test_evidence_seal_cleanup_days_fifo(self):
        self.fifo(self.claude / "settings.json")
        found = self.child("seal = load('evidence_seal')\n"
                           "out([seal.cleanup_days(ARGS[0]), seal.CLEANUP_DAYS])\n", self.claude)
        self.assertEqual(found[1], found[0])

    def test_evidence_seal_sections_digest_fifo(self):
        layer = self.fifo(self.claude / "devenv.local.md")
        found = self.child("seal = load('evidence_seal')\n"
                           "out([seal.sections_digest(ARGS[0]), seal.sections_digest(None)])\n", layer)
        self.assertEqual(found[1], found[0])  # read as no text

    def test_evidence_seal_seal_entries_fifo(self):
        order_seal = self.fifo(self.tmp / "repo" / ".improve" / "state" / "dispatch-seal" / "k1.json")
        found = self.child("try:\n"
                           "    out(['read', load('evidence_seal').seal_entries(ARGS[0])])\n"
                           "except FileNotFoundError:\n"
                           "    out(['missing'])\n"
                           "except OSError:\n"
                           "    out(['unreadable'])\n", order_seal)
        self.assertEqual(["unreadable"], found)


class TestSealFifoBlocks(SpecialFileCase):
    """A seal replaced by a FIFO is a damaged seal: the stop blocks with `seal lost`, even when a marker would turn a
    missing seal into a notice."""

    def setUp(self):
        super().setUp()
        self.state = self.tmp / "state"
        self.seals = self.state / "evidence-seal"
        self.transcript = self.claude / "projects" / "-tmp-proj" / f"{SID}.jsonl"
        self.transcript.parent.mkdir(parents=True)
        self.transcript.write_text('{"n": 1}\n', encoding="utf-8")
        self.cwd = self.tmp / "proj"
        self.cwd.mkdir()
        self.seal = self.fifo(self.seals / f"{SID}.json")

    def stop_hook(self):
        """The Stop hook's output (a dict) after the seal was replaced by a FIFO; fails when it does not end in time."""
        data = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.cwd),
                "hook_event_name": "Stop"}
        code, stdout, stderr = self.hook("hook_context.py", data, "--root", self.state, "--home", self.home)
        self.assertEqual(0, code, stderr)
        return json.loads(stdout)

    def test_hook_context_stop_fifo_seal_blocks_and_commits(self):
        out = self.stop_hook()
        self.assertEqual("block", out.get("decision"))
        self.assertIn("seal lost", out.get("reason", ""))
        self.assertTrue(self.seal.is_file())  # the commit wrote a regular seal in its place

    def test_evidence_seal_prune_fifo(self):
        """Another session's old seal whose .pruned marker is a FIFO: the commit's prune does not hang, so the stop's
        decision is still printed; that seal is left in place (the prune's error branch)."""
        old = self.seals / "aaaa.json"
        old.write_text("{}", encoding="utf-8")
        then = time.time() - 10 * 86400
        os.utime(old, (then, then))
        marker = self.fifo(self.seals / "aaaa.pruned")
        out = self.stop_hook()
        self.assertEqual("block", out.get("decision"))
        self.assertIn("seal lost", out.get("reason", ""))
        self.assertTrue(stat.S_ISFIFO(marker.stat().st_mode))  # refused, not written
        self.assertTrue(old.exists())

    def check(self):
        data = {"session_id": SID, "transcript_path": str(self.transcript), "cwd": str(self.cwd),
                "hook_event_name": "Stop"}
        return self.child("r = load('evidence_seal').check(json.loads(ARGS[0]), ARGS[1], ARGS[2])\n"
                          "out({'changes': r['changes'], 'reason': r['reason'], 'message': r['message']})\n",
                          json.dumps(data), self.state, self.home)

    def test_evidence_seal_check_fifo_with_the_unsealed_marker(self):
        (self.seals / f"{SID}.unsealed").write_text("", encoding="utf-8")
        found = self.check()
        self.assertEqual([[str(self.seal), "seal lost"]], found["changes"])
        self.assertIsNotNone(found["reason"])

    def test_evidence_seal_check_fifo_with_the_pruned_marker(self):
        now = time.time()
        (self.seals / f"{SID}.pruned").write_text(json.dumps({"session": SID, "made": now - 8 * 86400, "pruned": now}),
                                                  encoding="utf-8")
        found = self.check()
        self.assertEqual([[str(self.seal), "seal lost"]], found["changes"])
        self.assertIsNotNone(found["reason"])


class OtherSpecialFileTests(SpecialFileCase):
    """A device, a socket and a folder are refused like a FIFO (a check that refuses only FIFOs fails here)."""

    READ = ("ds = load('devenv_state')\n"
            "res = []\n"
            "for p in ARGS:\n"
            "    try:\n"
            "        ds.regular_text(p); res.append('read')\n"
            "    except FileNotFoundError:\n"
            "        res.append('missing')\n"
            "    except OSError as exc:\n"
            "        res.append(type(exc).__name__)\n"
            "out(res)\n")

    def test_devenv_state_regular_text_device_links(self):
        found = []
        for i, device in enumerate(("/dev/null", "/dev/zero")):
            link = self.tmp / f"dev{i}.md"
            link.symlink_to(device)
            found.append(link)
        self.assertEqual(["OSError", "OSError"], self.child(self.READ, *found))

    def test_devenv_state_regular_text_socket(self):
        path = self.tmp / "s.sock"
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(sock.close)
        try:
            sock.bind(str(path))
        except OSError as exc:  # a socket path longer than the platform allows
            self.skipTest(f"no unix socket here: {exc}")
        self.assertEqual(["OSError"], self.child(self.READ, path))

    def test_devenv_state_regular_text_folder(self):
        folder = self.tmp / "folder"
        folder.mkdir()
        self.assertEqual(["IsADirectoryError"], self.child(self.READ, folder))  # the message names the folder as before

    def test_devenv_state_regular_text_fifo_after_the_check(self):
        """A file swapped for a FIFO after the path check: the opened file is checked again, without blocking."""
        fifo = self.fifo(self.tmp / "pipe.md")
        found = self.child("ds = load('devenv_state')\n"
                           "ds.regular_check = lambda path: None  # the swap happens after this check\n"
                           "res = []\n"
                           "for read in (ds.regular_text, ds.regular_bytes):\n"
                           "    try:\n"
                           "        read(ARGS[0]); res.append('read')\n"
                           "    except OSError as exc:\n"
                           "        res.append(type(exc).__name__)\n"
                           "out(res)\n", fifo)
        self.assertEqual(["OSError", "OSError"], found)

    def test_hook_context_auto_compact_window_folder(self):
        (self.claude / "settings.json").mkdir()
        found = self.child("out(load('hook_context').auto_compact_window('claude-opus-4-1', ARGS[0]))\n", self.home)
        self.assertEqual([None, "settings.json unreadable (IsADirectoryError)"], found)


class LaneLedgerTests(SpecialFileCase):
    def test_lane_ledger_tail_window_fifo(self):
        transcript = self.fifo(self.claude / "projects" / "-tmp" / f"{SID}.jsonl")
        self.assertEqual([[], True], self.child("out(load('lane_ledger').tail_window(ARGS[0], 4096))\n", transcript))

    def test_lane_ledger_first_record_fifo(self):
        transcript = self.fifo(self.claude / "projects" / "-tmp" / "agent-a1.jsonl")
        self.assertIsNone(self.child("out(load('lane_ledger').first_record(ARGS[0]))\n", transcript))

    def test_lane_ledger_read_events_fifo(self):
        ledger = self.fifo(self.claude / "state" / "lanes" / "proj-0123abcd.jsonl")
        found = self.child("try:\n"
                           "    out(['read', load('lane_ledger').read_events(ARGS[0])])\n"
                           "except FileNotFoundError:\n"
                           "    out(['missing'])\n"
                           "except OSError:\n"
                           "    out(['unreadable'])\n", ledger)
        self.assertEqual(["unreadable"], found)

    def test_lane_ledger_read_markers_fifo(self):
        root = self.claude / "state"
        self.fifo(root / "lanes" / "started" / SID)
        found = self.child("errors = []\n"
                           "out([load('lane_ledger').read_markers(ARGS[0], ARGS[1], errors), errors])\n", root, SID)
        self.assertEqual({}, found[0])
        self.assertEqual(1, len(found[1]))  # said, not read as no marker

    def test_lane_ledger_append_line_fifo(self):
        ledger = self.fifo(self.claude / "state" / "lanes" / "proj-0123abcd.jsonl")
        found = self.child("try:\n"
                           "    load('lane_ledger').append_line(Path(ARGS[0]), {'op': 'add'}); out('written')\n"
                           "except OSError as exc:\n"
                           "    out(type(exc).__name__)\n", ledger)
        self.assertEqual("OSError", found)

    def test_hook_context_stop_transcript_fifo(self):
        """The Stop hook with the session transcript replaced by a FIFO after the seal: it ends and prints a decision."""
        state, cwd = self.tmp / "state", self.tmp / "proj"
        cwd.mkdir()
        transcript = self.claude / "projects" / "-tmp-proj" / f"{SID}.jsonl"
        transcript.parent.mkdir(parents=True)
        transcript.write_text('{"n": 1}\n', encoding="utf-8")
        data = {"session_id": SID, "transcript_path": str(transcript), "cwd": str(cwd),
                "hook_event_name": "SessionStart", "source": "startup"}
        self.assertIsNone(self.child("out(load('evidence_seal').start(json.loads(ARGS[0]), ARGS[1], ARGS[2]))\n",
                                     json.dumps(data), state, self.home))
        transcript.unlink()
        os.mkfifo(transcript)
        code, stdout, stderr = self.hook("hook_context.py", dict(data, hook_event_name="Stop"),
                                         "--root", state, "--home", self.home)
        self.assertEqual(0, code, stderr)
        self.assertEqual("block", json.loads(stdout).get("decision"))


class EventsTests(SpecialFileCase):
    def test_events_record_fifo(self):
        root = self.claude / "state"
        root.mkdir(parents=True)
        (root / "devenv-dev.json").write_text('{"on": true, "since": "2026-11-13T00:00:00Z"}', encoding="utf-8")
        self.fifo(root / "events.jsonl")
        found = self.child("out(load('events').record('read_deny', lean_on=None, root=ARGS[0], guard=1))\n", root)
        self.assertIsNotNone(found)  # skipped and said, never a hang

    def test_hook_read_deny_is_printed_with_an_events_fifo(self):
        root = self.tmp / "root"
        root.mkdir()
        (root / "devenv-dev.json").write_text('{"on": true, "since": "2026-11-13T00:00:00Z"}', encoding="utf-8")
        self.fifo(root / "events.jsonl")
        layer = root / "devenv.local.md"
        data = {"session_id": SID, "cwd": str(self.tmp), "hook_event_name": "PreToolUse", "tool_name": "Write",
                "tool_input": {"file_path": str(layer), "content": "## context-guard\noff: true\n"}}
        code, stdout, stderr = self.hook("hook_read.py", data, "--root", root)
        self.assertEqual(0, code, stderr)
        self.assertEqual("deny", json.loads(stdout)["hookSpecificOutput"]["permissionDecision"])


class GuardTests(SpecialFileCase):
    def test_hook_read_mkfifo_and_mknod_in_the_seal_folder_are_denied(self):
        (self.claude / "state" / "evidence-seal").mkdir(parents=True)
        for command in ("mkfifo ~/.claude/state/evidence-seal/aaaa.pruned",
                        f"mkfifo ~/.claude/state/evidence-seal/{SID}.json",
                        "mknod ~/.claude/state/evidence-seal/aaaa.pruned p"):
            with self.subTest(command):
                data = {"session_id": SID, "cwd": str(self.tmp), "hook_event_name": "PreToolUse",
                        "tool_name": "Bash", "agent_id": "a1", "tool_input": {"command": command}}
                code, stdout, stderr = self.hook("hook_read.py", data)
                self.assertEqual(0, code, stderr)
                self.assertEqual("deny", json.loads(stdout)["hookSpecificOutput"]["permissionDecision"])

    def test_rules_layer_init_project_fifo_gitignore(self):
        top = self.git_init(self.tmp / "repo")
        self.fifo(top / ".gitignore")
        found = self.child("out(load('rules_layer').init_project(Path(ARGS[0]), append_gitignore=True))\n", top)
        self.assertEqual(0, found[0])
        self.assertTrue(any(line.startswith("gitignore: unknown") for line in found[1]), found[1])


if __name__ == "__main__":
    unittest.main()
