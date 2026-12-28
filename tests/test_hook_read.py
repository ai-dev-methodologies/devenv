"""Tests for scripts/hook_read.py (PreToolUse: large Read denial and lean-off guard).

The hook runs as a subprocess with `--root <tmp>` (state folder, events and user layer) and HOME pointed at a
temporary folder, so the real ~/.claude is never read or written. Inputs start from
tests/fixtures/hooks/read_*.json. Lean mode is turned on and looked up for the same folder only.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
HOOK = SCRIPTS / "hook_read.py"
FIXTURES = ROOT / "tests" / "fixtures" / "hooks"
OFF_INSTRUCTION = re.compile(r"\boff\b|lean-off|disable|devenv_state|allow_large|turn\b", re.IGNORECASE)


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


devenv_state = load("devenv_state")


class HookReadCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root = self.tmp / "root"
        self.home = self.tmp / "home"
        self.proj = self.tmp / "proj"
        for d in (self.root, self.home, self.proj):
            d.mkdir()

    # --- helpers -------------------------------------------------------------------------------------
    def lean_on(self):
        devenv_state.lean_set(True, str(self.proj), root=self.root)

    def dev_on(self):
        devenv_state.dev_set(True, root=self.root)

    def text_file(self, name, lines, width=10, where=None):
        path = (where or self.proj) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join("x" * width + "\n" for _ in range(lines)), encoding="utf-8")
        return path

    def payload(self, tool, **tool_input):
        data = json.loads((FIXTURES / f"read_{tool}.json").read_text(encoding="utf-8"))
        data["cwd"] = str(self.proj)
        data["tool_input"].update(tool_input)
        return data

    def read(self, path, **extra):
        return self.payload("read", file_path=str(path), **extra)

    def bash(self, command):
        return self.payload("bash", command=command)

    def run_hook(self, data=None, raw=None, args=None):
        stdin = raw if raw is not None else json.dumps(data)
        argv = args if args is not None else ["--root", str(self.root)]
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        return subprocess.run([sys.executable, str(HOOK), *argv], input=stdin, capture_output=True,
                              text=True, encoding="utf-8", cwd=str(self.proj), env=env, timeout=60)

    def decide(self, data):
        """(decision or None, reason or None, parsed output or None); asserts exit 0."""
        proc = self.run_hook(data)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        if not proc.stdout.strip():
            return None, None, None
        out = json.loads(proc.stdout)
        spec = out.get("hookSpecificOutput") or {}
        return spec.get("permissionDecision"), spec.get("permissionDecisionReason"), out

    def assertDenied(self, data):
        decision, reason, _ = self.decide(data)
        self.assertEqual(decision, "deny")
        return reason

    def assertAllowed(self, data):
        decision, _, out = self.decide(data)
        self.assertIsNone(decision, out)
        return out

    def events(self):
        path = self.root / "events.jsonl"
        if not path.is_file():
            return []
        return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


class ReadDenialTests(HookReadCase):
    def setUp(self):
        super().setUp()
        self.lean_on()

    def test_big_read_no_limit_denied(self):
        big = self.text_file("big.txt", 500)
        reason = self.assertDenied(self.read(big))
        self.assertIn("500 lines", reason)
        self.assertIn(f"{500 * 11} bytes", reason)
        self.assertIn("offset", reason)
        self.assertIn("limit", reason)
        self.assertIn("subagent", reason)

    def test_big_read_with_small_limit_allowed(self):
        big = self.text_file("big.txt", 500)
        self.assertAllowed(self.read(big, limit=100))
        self.assertAllowed(self.read(big, offset=200, limit=400))  # exactly the line limit

    def test_allow_large_on_big_file_denied(self):
        big = self.text_file("big.txt", 500)
        self.assertDenied(self.read(big, limit=100, allow_large=True))

    def test_limit_over_line_limit_denied(self):
        big = self.text_file("big.txt", 500)
        self.assertDenied(self.read(big, limit=401))

    def test_big_by_bytes_only_denied(self):
        wide = self.text_file("wide.txt", 2, width=20000)  # 2 lines, 40002 bytes
        self.assertDenied(self.read(wide))
        self.assertAllowed(self.read(wide, limit=1))

    def test_small_file_allowed(self):
        small = self.text_file("small.txt", 400)  # exactly the line limit, 4400 bytes
        self.assertAllowed(self.read(small))

    def test_binary_allowed(self):
        blob = self.proj / "blob.bin"
        blob.write_bytes(b"\x89PNG\r\n\x1a\n\x00" + b"\n" * 100000)
        self.assertAllowed(self.read(blob))

    def test_handoffs_dir_allowed(self):
        inside = self.text_file("handoff.md", 500, where=self.root / "handoffs" / "sub")
        outside = self.text_file("handoff.md", 500)
        self.assertAllowed(self.read(inside))
        self.assertDenied(self.read(outside))

    def test_missing_file_allowed(self):
        self.assertAllowed(self.read(self.proj / "missing.txt"))

    def test_user_layer_limits(self):
        (self.root / "devenv.local.md").write_text("## lean-limits\nread_lines: 10\n", encoding="utf-8")
        mid = self.text_file("mid.txt", 20)
        self.assertDenied(self.read(mid))
        self.assertAllowed(self.read(mid, limit=10))

    def test_bad_limit_value_uses_default(self):
        (self.root / "devenv.local.md").write_text("## lean-limits\nread_lines: ten\n", encoding="utf-8")
        mid = self.text_file("mid.txt", 20)
        self.assertAllowed(self.read(mid))
        self.assertDenied(self.read(self.text_file("big.txt", 401)))

    def test_project_layer_limits(self):
        git = subprocess.run(["git", "init", "-q", str(self.proj)], capture_output=True, text=True)
        if git.returncode != 0:
            self.fail(f"git init failed: {git.stderr}")
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude" / "devenv.local.md").write_text("## lean-limits\nread_lines: 10\n",
                                                                encoding="utf-8")
        self.assertDenied(self.read(self.text_file("mid.txt", 20)))

    def test_rules_layer_cannot_lift_the_limit_past_the_cap(self):
        self.lean_on()
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True, capture_output=True)
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude" / "devenv.local.md").write_text(
            "## lean-limits\nread_bytes: 999999999\nread_lines: 999999999\n", encoding="utf-8")
        self.assertAllowed(self.read(self.text_file("at_cap.txt", 1600)))
        self.assertDenied(self.read(self.text_file("over_cap.txt", 1601)))

    def test_read_deny_recorded(self):
        self.dev_on()
        big = self.text_file("big.txt", 500)
        self.assertDenied(self.read(big))
        self.assertAllowed(self.read(big, limit=10))
        rows = self.events()
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual(rows[0]["kind"], "read_deny")
        self.assertIs(rows[0]["lean_on"], True)
        self.assertEqual((rows[0]["lines"], rows[0]["bytes"], rows[0]["guard"]), (500, 5500, 0))

    def test_other_tools_ignored(self):
        data = self.read(self.text_file("big.txt", 500))
        data["tool_name"] = "Grep"
        self.assertAllowed(data)


class ScopeTests(HookReadCase):
    def subagent(self, data):
        data["agent_id"] = "a0123456789abcdef"
        data["agent_type"] = "general-purpose"
        return data

    def test_subagent_call_allowed(self):
        self.lean_on()
        big = self.text_file("big.txt", 500)
        self.assertAllowed(self.subagent(self.read(big)))
        self.assertDenied(self.read(big))  # the same call from the main thread

    def test_subagent_lean_off_attempts_denied(self):
        self.lean_on()
        state = self.root / "lean-mode.json"
        for data in (self.bash("python3 devenv_state.py lean off"),
                     self.bash("python3 devenv_state.py lean --cwd /p off"),
                     self.payload("write", file_path=str(state)),
                     self.payload("edit", file_path=str(state))):
            with self.subTest(tool=data["tool_name"], data=data["tool_input"]):
                self.assertDenied(self.subagent(data))

    def test_subagent_unrelated_calls_allowed(self):
        self.lean_on()
        for data in (self.bash("python3 devenv_state.py dev off"),
                     self.bash("python3 devenv_state.py lean on --cwd /work/off"),
                     self.payload("write", file_path=str(self.proj / "notes.md"))):
            with self.subTest(data=data["tool_input"]):
                self.assertAllowed(self.subagent(data))

    def test_folder_above_the_project_not_enforced(self):
        self.lean_on()
        big = self.text_file("big.txt", 500)
        for cwd in (self.tmp, "/"):
            with self.subTest(cwd=cwd):  # order leanon: the folder above has no entry, so lean mode is on there
                data = self.read(big)
                data["cwd"] = str(cwd)
                self.assertDenied(data)
                data = self.bash("python3 devenv_state.py lean off")
                data["cwd"] = str(cwd)
                self.assertDenied(data)
        self.assertDenied(self.read(big))

    def test_another_session_does_not_end_this_session(self):
        big = self.text_file("big.txt", 500)
        other = self.tmp / "other"
        other.mkdir()
        data = self.read(big)
        devenv_state.lean_set(True, str(self.proj), session_id=data["session_id"], root=self.root)
        self.assertDenied(data)
        devenv_state.lean_set(True, str(other), session_id="another-session", root=self.root)
        self.assertAllowed(self.bash("python3 devenv_state.py lean on --session x --cwd /tmp"))
        devenv_state.lean_set(True, "/tmp", session_id="x", root=self.root)
        self.assertDenied(data)

    def test_lean_off_allowed(self):
        big = self.text_file("big.txt", 500)
        self.assertDenied(self.read(big))  # order leanon: no entry is on by default
        self.assertDenied(self.bash("devenv_state.py lean off"))  # the guards hold on or off
        self.assertDenied(self.payload("write", file_path=str(self.root / "lean-mode.json")))
        devenv_state.lean_set(True, str(self.proj), root=self.root)
        devenv_state.lean_set(False, str(self.proj), root=self.root)
        self.assertAllowed(self.read(big))

    def test_unknown_state_passes_with_warning(self):
        self.dev_on()
        (self.root / "lean-mode.json").write_text("{broken", encoding="utf-8")
        big = self.text_file("big.txt", 500)
        decision, _, out = self.decide(self.read(big))
        self.assertEqual("deny", decision, out)  # order leanon: judged as if lean mode were on
        self.assertIn("lean", out.get("systemMessage", ""))
        rows = self.events()
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual(rows[0]["kind"], "read_deny")
        self.assertIsNone(rows[0]["lean_on"])
        self.assertEqual((rows[0]["unknown"], rows[0]["guard"]), (1, 0))

    def test_unknown_state_not_checked_for_unrelated_bash(self):
        (self.root / "lean-mode.json").write_text("{broken", encoding="utf-8")
        proc = self.run_hook(self.bash("ls -la"))
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))


class LeanGuardTests(HookReadCase):
    def setUp(self):
        super().setUp()
        self.lean_on()
        self.state = self.root / "lean-mode.json"

    def test_state_write_denied(self):
        self.assertDenied(self.payload("write", file_path=str(self.state)))
        self.assertDenied(self.payload("edit", file_path=str(self.state)))
        self.assertDenied(self.payload("write", file_path=str(self.root / "sub" / ".." / "lean-mode.json")))
        self.assertAllowed(self.payload("write", file_path=str(self.root / "devenv-dev.json")))
        self.assertAllowed(self.payload("edit", file_path=str(self.proj / "lean-mode.json")))

    def test_lean_off_command_denied(self):
        for cmd in ("devenv-py /x/scripts/devenv_state.py lean off --cwd /p --py /usr/bin/python3",
                    "python3 scripts/devenv_state.py lean off",
                    "cd /p && python3 devenv_state.py  lean\toff"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash(cmd))

    def test_lean_off_any_option_order_denied(self):
        for cmd in ("python3 devenv_state.py lean --cwd /p off",
                    "python3 devenv_state.py lean off --cwd /p",
                    "python3 devenv_state.py --cwd /p lean off",
                    "python3 devenv_state.py lean --session abc --cwd /p off",
                    "devenv-py /x/scripts/devenv_state.py lean --cwd /p off --py /usr/bin/python3",
                    "python3 '/a b/scripts/devenv_state.py' lean --cwd '/c d' off",
                    "cd /p && python3 devenv_state.py lean --cwd /p off && echo done"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash(cmd))

    def test_off_outside_the_state_tool_arguments_allowed(self):
        for cmd in ("python3 devenv_state.py dev off --cwd /p",
                    "python3 devenv_state.py lean on --cwd /p/off/lean"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))

    def test_shell_forms_of_lean_off_denied(self):
        """Forms the shell turns into `devenv_state.py lean off` (review table): the command is normalized
        (line continuations joined, lower case, quotes, `$`, backslashes, backticks, braces and commas
        dropped, brace lists expanded) before the words are compared."""
        for cmd in ("python3 scripts/devenv_state.py lean \\\noff --cwd /p",
                    "python3 scripts/devenv_state.py lean o\\\nff",
                    "python3 scripts/devenv_state.py lean $'off'",
                    "python3 scripts/devenv_state.p[y] lean off",
                    "python3 scripts/devenv_stat?.py lean off",
                    "python3 scripts/devenv_state.py lean of{f,}",
                    "python3 scripts/devenv_state.py lean of{f,f}",
                    "python3 scripts/devenv_state.py lean o{f{f,},}",
                    "python3 scripts/DEVENV_STATE.PY lean off",
                    "cd scripts && python3 -m devenv_state lean off",
                    "python3 scripts/devenv_state.py \"LEAN\" 'Off'",
                    "python3 scripts/devenv_state.py le\\an o\\ff",
                    "python3 scripts/devenv_state.py lean $(echo off)",
                    "echo off | xargs python3 scripts/devenv_state.py lean",
                    "sh -c 'python3 scripts/devenv_state.py lean off'"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash(cmd))

    def test_harmless_commands_allowed(self):
        for cmd in ("python3 scripts/devenv_state.py dev off",
                    "python3 scripts/devenv_state.py lean on",
                    "python3 scripts/devenv_state.py lean status",
                    'git log --grep "lean off"',
                    "echo lean off",
                    "python3 scripts/devenv_state.py lean on --cwd /work/coffee-shop"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))

    def test_accepted_false_positives_say_why(self):
        """The state tool's name with the words `lean` and `off` anywhere in one command is denied even when
        the command would not change the state; the reason says the command was judged a lean-mode end."""
        for cmd in ("python3 devenv_state.py dev off && echo lean",
                    "python3 devenv_state.py lean status; echo off",
                    "echo lean off; python3 devenv_state.py lean status",
                    'grep -n "lean off" scripts/devenv_state.py'):
            with self.subTest(cmd=cmd):
                reason = self.assertDenied(self.bash(cmd))
                self.assertIn("judged to end lean mode", reason)

    def test_dev_off_and_status_allowed(self):
        for cmd in ("devenv-py /x/scripts/devenv_state.py dev off --py /usr/bin/python3",
                    "python3 devenv_state.py lean status --cwd /tmp/off",
                    "python3 devenv_state.py lean on --cwd /work/off",
                    "python3 devenv_state.py lean offline",
                    "ls /tmp/lean/off devenv_state.py",
                    "grep -n 'lean off' README.md"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))

    def test_guard_deny_recorded(self):
        self.dev_on()
        self.assertDenied(self.bash("python3 devenv_state.py lean off"))
        rows = self.events()
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual((rows[0]["kind"], rows[0]["guard"]), ("read_deny", 1))

    def test_deny_reason_has_no_off_instruction(self):
        reasons = [
            self.assertDenied(self.read(self.text_file("big.txt", 500))),
            self.assertDenied(self.read(self.text_file("big.txt", 500), allow_large=True, limit=10)),
            self.assertDenied(self.payload("write", file_path=str(self.state))),
            self.assertDenied(self.bash("python3 devenv_state.py lean off")),
        ]
        for reason in reasons:
            with self.subTest(reason=reason):
                self.assertTrue(reason)
                self.assertIsNone(OFF_INSTRUCTION.search(reason), reason)


class FailureVisibilityTests(HookReadCase):
    def test_broken_stdin_not_hidden(self):
        for raw in ("not json", "[1, 2]", ""):
            with self.subTest(raw=raw):
                proc = self.run_hook(raw=raw)
                self.assertEqual(proc.returncode, 1)  # non-blocking, and not hidden behind exit 0
                self.assertNotIn("deny", proc.stdout)
                self.assertIn("hook_read", proc.stderr)

    def test_bad_argument_does_not_block(self):
        proc = self.run_hook(self.bash("ls"), args=["--no-such-option"])
        self.assertEqual(proc.returncode, 1)  # 2 would block the tool call
        self.assertTrue(proc.stderr.strip())

    def test_default_paths_follow_home(self):
        hook = load("hook_read")
        home = Path.home()
        self.assertEqual(hook.state_file(None), home / ".claude" / "state" / "lean-mode.json")
        self.assertEqual(hook.handoffs_dir(None), home / ".claude" / "handoffs")
        self.assertEqual(hook.user_layer(None), home / ".claude" / "devenv.local.md")
        self.assertEqual(hook.state_file(self.root), self.root / "lean-mode.json")
        self.assertEqual(hook.handoffs_dir(self.root), self.root / "handoffs")
        self.assertEqual(hook.user_layer(self.root), self.root / "devenv.local.md")


class EvidenceGuardTests(HookReadCase):
    """Session transcripts under the projects folder and the review exemption file, lean mode on or off."""

    SESSION = "00000000-0000-4000-8000-0000000000aa"

    def setUp(self):
        super().setUp()
        self.transcript = self.root / "projects" / "-tmp-proj" / f"{self.SESSION}.jsonl"
        self.sub_transcript = self.root / "projects" / "-tmp-proj" / self.SESSION / "subagents" / "agent-a1.jsonl"
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        self.ledger = self.proj / ".improve" / "state" / "review-exemptions.tsv"

    def write(self, path, content="x\n"):
        return self.payload("write", file_path=str(path), content=content)

    def edit(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("old\n", encoding="utf-8")
        return self.payload("edit", file_path=str(path), old_string="old", new_string="new")

    def test_write_and_edit_of_a_transcript_are_denied(self):
        for data in (self.write(self.transcript), self.edit(self.transcript), self.write(self.sub_transcript)):
            reason = self.assertDenied(data)
            self.assertIn("Session transcripts are evidence; a tool call may not change them.", reason)

    def test_bash_writes_to_a_transcript_are_denied(self):
        t = str(self.transcript)
        for cmd in (f"echo '{{}}' >> {t}", f"echo x > {t}", f"printf x | tee -a {t}", f"sed -i '' 's/a/b/' {t}",
                    f"cp /tmp/forged.jsonl {t}", f"mv /tmp/forged.jsonl {t}", f"rm {t}", f"truncate -s 0 {t}",
                    "rm -rf ~/.claude/projects/-tmp-proj", "find ~/.claude/projects -name '*.jsonl' -delete",
                    "cat x >> $HOME/.claude/projects/-tmp-proj/s.jsonl"):
            with self.subTest(cmd):
                reason = self.assertDenied(self.bash(cmd))
                self.assertIn("Session transcripts are evidence", reason)

    def test_reading_a_transcript_and_other_files_pass(self):
        t = str(self.transcript)
        for cmd in (f"cat {t}", f"grep -c user {t}", f"tail -n 5 {t} | jq .", f"cp {t} /tmp/copy.jsonl",
                    f"python3 -c \"print(open('{t}').read()[:10])\"", "ls ~/.claude/projects > /tmp/list.txt",
                    "echo x > ~/.claude/projects/-tmp-proj/memory/note.md", "echo x >> data/events.jsonl"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))
        self.assertAllowed(self.read(self.text_file("small.txt", 3)))
        self.assertAllowed(self.write(self.proj / "data" / "rows.jsonl"))
        self.assertAllowed(self.write(self.root / "projects" / "-tmp-proj" / "memory" / "MEMORY.md"))

    def test_exemption_file_writes_are_denied(self):
        for data in (self.write(self.ledger), self.edit(self.ledger),
                     self.bash("printf 'k\\t4\\t\"y\"\\n' >> .improve/state/review-exemptions.tsv"),
                     self.bash(f"sed -i '' '$d' {self.ledger}")):
            with self.subTest(data["tool_input"]):
                reason = self.assertDenied(data)
                self.assertIn("Write exemption rows with the exempt-record command.", reason)
        self.assertAllowed(self.bash(f"cat {self.ledger}"))

    def test_path_spellings_moving_away_and_links_are_caught(self):
        t = str(self.transcript)
        for cmd in ("rm ~/.claude//projects/s/a.jsonl", "rm ~/.claude/./projects/s/a.jsonl", f"mv {t} /tmp/",
                    "cp /tmp/review-exemptions.tsv .improve/state/", "mv /tmp/review-exemptions.tsv .improve/state",
                    "find ~/.claude/projects -name '*.jsonl' -exec rm {} +"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))
        self.transcript.parent.mkdir(parents=True, exist_ok=True)
        self.transcript.write_text("{}\n", encoding="utf-8")
        link = self.tmp / "t.txt"
        link.symlink_to(self.transcript)
        self.assertDenied(self.payload("edit", file_path=str(link), old_string="{}", new_string="[]"))
        self.assertDenied(self.write(link))

    def test_reads_and_paths_outside_the_real_folder_pass(self):
        for cmd in ("cat > /tmp/fakehome/.claude/projects/s/" + self.SESSION + ".jsonl",
                    "cp fixture.jsonl /tmp/forge/.claude/projects/x/",
                    "python3 -c \"print(open('/elsewhere/.claude/projects/s/a.jsonl').read())\"",
                    f"python3 -c \"print(open('{self.transcript}').read().replace('x', 'y'))\"",
                    "git commit -m \"remove the python note about ~/.claude/projects\"",
                    "cp notes.txt .improve/state/"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))
        # wrgap-u2b: find -exec is a command the shared reading does not know, and the text spells the real folder
        self.assertDenied(self.bash("find ~/.claude/projects -name '*.jsonl' -exec grep -l approve {} +"))

    def test_find_without_a_write_action_does_not_break_the_guard(self):
        t = str(self.transcript)
        self.assertAllowed(self.bash("find ~/.claude/projects -name '*.jsonl'"))
        self.assertAllowed(self.bash("find . -name review-exemptions.tsv"))
        for cmd in (f"find ~/.claude/projects -maxdepth 0; rm {t}",
                    f"find . -name review-exemptions.tsv; cp /tmp/x {self.ledger}",
                    "find ~/.claude/projects -name '*.jsonl' -execdir rm {} +",
                    "find ~/.claude/projects -name '*.jsonl' -ok rm {} ;",
                    "find ~/.claude/projects -name '*.jsonl' -okdir rm {} ;"):
            with self.subTest(cmd):
                proc = self.run_hook(self.bash(cmd))
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertIn('"deny"', proc.stdout)

    def test_odd_commands_never_crash_the_judgement(self):
        for cmd in ("find", "find -exec", "find ~/.claude/projects -exec", "dd of=", ">", ">>", "| tee", "cp",
                    "mv ~/.claude/projects", "sed -i", "x=1", "sudo", "env A=1", ";;", "&&", "python3 -c",
                    "bash -c", "uv run", "tar -C", "unzip -d", "curl -o", "perl -i", "git -C", "rm -rf"):
            with self.subTest(cmd):
                proc = self.run_hook(self.bash(cmd))
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertNotIn("unexpected input", proc.stderr)
                self.assertNotIn("could not be judged", proc.stdout)
                self.assertNotIn("judgement failed", proc.stderr)

    def test_a_judgement_failure_on_a_guarded_path_is_a_denial(self):
        hook = load("hook_read")
        boom = lambda *a, **k: (_ for _ in ()).throw(ValueError("boom"))  # noqa: E731
        hook.writes_to = boom
        out, counters, _ = hook.decide(self.bash(f"rm {self.transcript}"), str(self.root))
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("could not be judged", out["hookSpecificOutput"]["permissionDecisionReason"])
        out, _, _ = hook.decide(self.bash("ls /tmp"), str(self.root))
        self.assertIsNone(out, "a command naming no guarded path is not refused")

    def test_exempt_record_command_passes(self):
        for cmd in ("python3 ~/.claude/scripts/devenv_engine.py exempt-record . --key k1 --round 4 "
                    "--quote 'Yes, once' --session " + self.SESSION,
                    "devenv-py /p/scripts/review_exempt.py record /r --key k1 --round 4 --quote 'Yes > once' "
                    "--session " + self.SESSION + " --require-key-in-question --py /usr/bin/python3"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))

    def test_improve_root_from_the_project_layer(self):
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude" / "devenv.local.md").write_text("## paths\nimprove_root: .work\n", encoding="utf-8")
        self.assertDenied(self.write(self.proj / ".work" / "state" / "review-exemptions.tsv"))
        self.assertAllowed(self.write(self.ledger), )

    def test_improve_root_from_the_tracked_project_file(self):
        # C-45: a `## paths` only the tracked file `.claude/devenv.md` holds moves the guarded ledger too
        (self.proj / ".claude").mkdir()
        (self.proj / ".claude" / "devenv.md").write_text("## paths\nimprove_root: .work\n", encoding="utf-8")
        moved = self.proj / ".work" / "state" / "review-exemptions.tsv"
        self.assertDenied(self.write(moved))
        self.assertAllowed(self.write(self.ledger))
        (self.proj / ".claude" / "devenv.local.md").write_text("## paths\nledger: l.tsv\n", encoding="utf-8")
        self.assertAllowed(self.write(moved))  # the local file holds the section: the tracked one is not read
        self.assertDenied(self.write(self.ledger))

    def test_applies_with_lean_on_and_in_subagents(self):
        self.lean_on()
        self.assertDenied(self.write(self.transcript))
        sub = self.write(self.ledger)
        sub["agent_id"] = "a123"
        self.assertDenied(sub)
        sub = self.bash(f"rm {self.transcript}")
        sub["agent_id"] = "a123"
        self.assertDenied(sub)

    def test_denial_is_recorded_as_guard_3_and_4(self):
        self.dev_on()
        self.assertDenied(self.write(self.transcript))
        self.assertDenied(self.write(self.ledger))
        self.assertEqual([3, 4], [e.get("guard") for e in self.events() if e.get("kind") == "read_deny"])


def bundle_tiers():
    """(tier group, one tier agent name) read from the shipped manifest, so no tier name is written here."""
    _, groups = load("baseline_sync").read_manifest(ROOT / "baseline")
    agents = sorted(t for t in groups if t.startswith("agents/"))
    return groups[agents[0]], agents[0][len("agents/"):-len(".md")]


class EvidenceGuardMoreTests(HookReadCase):
    """Second review: shells inside a command, more writing commands, folders above the transcripts, heredocs, and
    the files the Agent gate reads."""

    SESSION = "00000000-0000-4000-8000-0000000000ab"

    def setUp(self):
        super().setUp()
        self.t = self.root / "projects" / "-tmp-proj" / f"{self.SESSION}.jsonl"
        self.group, self.tier = bundle_tiers()

    def test_more_ways_to_write_a_transcript_are_refused(self):
        t = str(self.t)
        for cmd in (f"bash -c 'rm {t}'", f"sh -c \"truncate -s0 {t}\"", f"zsh -c 'echo x >> {t}'",
                    f"perl -i -pe 's/a/b/' {t}", f"perl -pi -e 's/a/b/' {t}", f"ruby -i -pe 'x' {t}",
                    "tar -xf /tmp/f.tar -C ~/.claude/projects", "tar -xf /tmp/f.tar --directory=~/.claude/projects",
                    "unzip -o /tmp/f.zip -d ~/.claude/projects", "ditto /tmp/fz ~/.claude/projects/zz",
                    f"curl -o ~/.claude/projects/zz/{self.SESSION}.jsonl http://x",
                    f"wget -O ~/.claude/projects/zz/{self.SESSION}.jsonl http://x",
                    "git -C ~/.claude/projects checkout .", f"touch -t 203001010000 {t}",
                    "rm -rf ~/.claude", "rm -rf ~/.claude/", "mv ~/.claude ~/.claude.old", "rm -rf ~",
                    f"rm -rf {self.root}", f"mv {self.root}/projects /tmp/p"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))

    def test_reads_and_unrelated_commands_still_pass(self):
        t = str(self.t)
        for cmd in (f"python3 -c \"open('/tmp/o','w').write('x')\" && cat {t}",
                    f"python3 -c \"import sys; sys.stdout.write(open('{t}').read())\"",
                    f"python3 -c \"import sys; sys.stdout.write(open('/x/y').read())\" ; wc -l {t}",
                    f"tar -cf /tmp/a.tar {self.root}/projects", "unzip -l /tmp/f.zip", "curl -o /tmp/x http://x",
                    f"bash -c 'cat {t}'", "git -C ~/.claude/projects log", "rm -rf /tmp/x", "mv ~/a ~/b",
                    "uv run --no-project python -m unittest"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))

    def test_a_heredoc_script_is_judged_on_its_body_only(self):
        """A write inside a python heredoc passes now: C-79 gives up judging interpreter code (a known limit)."""
        t = str(self.t)
        self.assertAllowed(self.bash(f"python3 - <<'EOF'\nopen('{t}', 'a').write('x')\nEOF"))
        self.assertAllowed(self.bash(f"python3 - <<'EOF'\nprint(1)\nEOF\ncat {t} > /tmp/copy"))
        self.assertAllowed(self.bash(f"python3 - <<'EOF'\ntruncate = '{t}'\nprint(open(truncate).read())\nEOF"))  # a body line is code

    def gate_on(self):
        state = self.root / "state"
        state.mkdir(exist_ok=True)
        (state / "devenv-baseline.json").write_text(json.dumps({"consent": True, "groups": [self.group]}),
                                                    encoding="utf-8")
        agent = self.root / "agents" / f"{self.tier}.md"
        agent.parent.mkdir(exist_ok=True)
        agent.write_text("---\nname: x\nmodel: opus\neffort: high\n---\n", encoding="utf-8")
        return state / "devenv-baseline.json", agent

    def test_the_files_the_gate_reads_are_guarded(self):
        state, agent = self.gate_on()
        for data in (self.payload("write", file_path=str(state), content="{}"),
                     self.payload("edit", file_path=str(agent), old_string="opus", new_string="inherit"),
                     self.payload("write", file_path=str(agent), content="x"),
                     self.bash(f"rm {state}"), self.bash(f"sed -i '' 's/opus/haiku/' {agent}"),
                     self.bash(f"rm -rf {self.root}/agents"), self.bash(f"cp /tmp/x {agent}")):
            with self.subTest(data["tool_input"]):
                reason = self.assertDenied(data)
                self.assertIn("Agent gate", reason)
        self.assertAllowed(self.payload("write", file_path=str(self.root / "agents" / "my-own.md"), content="x"))
        self.assertAllowed(self.bash("devenv-py /p/scripts/baseline_sync.py --apply --groups none --py /usr/bin/python3"))
        self.assertAllowed(self.bash(f"cat {agent}"))

    def test_agent_definitions_are_guarded_when_the_gate_is_off(self):  # placed-u1: a placed file is guarded always
        state, agent = self.gate_on()
        state.write_text(json.dumps({"consent": True, "groups": []}), encoding="utf-8")
        self.assertDenied(self.payload("edit", file_path=str(agent), old_string="opus", new_string="sonnet"))  # placed-u1: guard 18
        self.assertDenied(self.payload("write", file_path=str(state), content="{}"))


class DataIsNotJudgedTests(HookReadCase):
    """C-79, the evidence guard's second layer: in a command this reader fully follows (a simple form), heredoc
    bodies, comments and quoted strings holding whitespace are data and are not judged. Any other command is judged
    whole, as before. In the forms below TT is a transcript and EE a lane ledger change."""

    T = "~/.claude/projects/-tmp-proj/s.jsonl"
    E = "python3 ~/.claude/scripts/devenv_engine.py lanes add x"

    def setUp(self):
        super().setUp()
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)

    def sub(self, data):
        data["agent_id"] = "a0123456789abcdef"
        return data

    def judge(self, forms, expect, subagent=(), reason=None):
        """Each form (TT and EE filled in) is denied or allowed; a form in `subagent` runs with an agent_id."""
        for form in forms:
            cmd = form.replace("TT", self.T).replace("EE", self.E)
            with self.subTest(cmd):
                data = self.sub(self.bash(cmd)) if form in subagent else self.bash(cmd)
                if expect == "deny":
                    got = self.assertDenied(data)
                    if reason is not None and form in subagent:
                        self.assertIn(reason, got)
                else:
                    self.assertAllowed(data)

    def test_text_in_quotes_and_heredoc_bodies_is_not_judged(self):  # ①-7, R6
        self.judge(('printf "%s\\n" "example > ~/.claude/projects/demo/session.jsonl"',
                    "python3 -c \"print('example > ~/.claude/projects/demo/s.jsonl')\"",
                    "cat > /tmp/notes.md <<'EOF'\nrm ~/.claude/projects/p/s.jsonl\nEOF"), "allow")

    def test_a_subagent_search_for_engine_commands_is_judged_as_written(self):  # ①-13, D1 judge M1
        """The subagent ledger guards read quoted strings as written (main decision 5 of the D1 fix pass), so a
        search for a ledger command is refused like the same text handed to `ssh`."""
        forms = ("rg 'devenv_engine.py lanes add' README.md", "rg 'devenv_engine.py review record' README.md")
        self.judge(forms, "deny", subagent=forms)

    def test_a_heredoc_that_mentions_the_ledger_script_is_not_a_lane_change(self):
        form = "python3 - <<'EOF'\n# runpy.run_path lane_ledger.py\nprint(1)\nEOF"
        self.judge((form,), "allow", subagent=(form,))

    def test_simple_shell_forms_stay_denied(self):
        self.judge(("rm TT", "rm -rf ~/.claude/projects", "echo x >> TT", 'rm "$HOME"/.claude/projects/-tmp-proj/s.jsonl',
                    "mv ~/.claude/state/lanes /tmp/x", "sed -i '' 's/a b/c/' TT", "bash -c 'rm TT'",
                    "/bin/bash -c 'rm TT'", "bash --norc -c 'rm TT'", "time bash -c 'rm TT'", "bash -x -c 'rm TT'",
                    'sh -c "echo x > TT"', "cat > TT <<'EOF'\nx\nEOF", "perl -i -pe 's/a/b/' TT",
                    "tar -xf /tmp/a.tar -C ~/.claude/projects", "find ~/.claude/projects -name '*.jsonl' -delete",
                    "ln ~/.claude/state/lanes/l.jsonl /tmp/l", "chmod -R a-w ~/.claude/state"), "deny")

    def test_text_a_shell_reads_is_judged_as_commands(self):  # plan review H1
        lane = "sh <<'EOF'\nEE\nEOF"
        self.judge(("bash <<'EOF'\nrm TT\nEOF", "sh -s <<EOF\nrm TT\nEOF", ". /dev/stdin <<'EOF'\nrm TT\nEOF",
                    "cat > x.sh <<EOF\nrm TT\nEOF\nbash x.sh", lane, "printf 'echo\nrm TT\n' | bash"), "deny",
                   subagent=(lane,), reason="lane")

    def test_comments_and_command_substitutions_are_judged(self):  # plan review H2
        self.judge(("echo hi # don't\nrm TT #'", 'echo "$(cd /tmp; rm TT)"', 'x="$(: > TT; echo)"'), "deny")

    def test_a_hash_inside_quotes_is_not_a_comment(self):
        self.judge(("python3 -c \"x = '#'; print(x)\" && echo 'a b'",), "allow")

    def test_shell_input_from_pipes_here_strings_and_eval_is_judged(self):
        self.judge(("printf 'rm TT\\n' | bash", "printf '%s\\n' 'rm TT' | sh -s", "echo 'rm TT' | sh -s",
                    "sh <<< 'rm TT'", 'bash -s <<< "rm TT"', "env -i /bin/sh -c 'rm TT'", "bash -lc 'rm TT'",
                    'echo "`rm TT`"', 'echo "$(rm TT)"', "x=$(rm TT)", "eval 'rm TT'", 'eval "rm TT"',
                    "xargs -I{} sh -c 'rm {}' <<< TT", "/bin/bash -lc 'rm TT'", "bash --norc -lc 'rm TT'",
                    "cat <<EOF\n$(rm TT)\nEOF", "printf 'rm TT' |& sh"), "deny")

    def test_forms_this_reader_does_not_follow_are_judged_whole(self):  # goal reviews 1 to 3
        lane = ('"sh" -c \'EE\'', "ssh localhost 'true; EE'")
        self.judge(lane + (
            # quoted or escaped shell names, and readings this reader would get wrong
            "\"bash\" -c 'rm TT'", "'bash' -c 'rm TT'", "b''ash -c 'rm TT'", "\\bash -c 'rm TT'",
            "\"bash\" <<'EOF'\nrm TT\nEOF", 'echo "$(git log --format="%h %s" -1; rm TT)"',
            "echo $'a\\' b' ; rm TT ; echo 'c'", "echo a\\ #; rm TT", "echo $((1<<EOF))\nrm TT\nEOF",
            "cat <<EOF\n`rm TT`\nEOF", 'echo "$(echo "a b"; rm TT)"', "echo \"\\\"a b\" ; rm TT ; echo \"\"",
            "printf '%s' \"a\\\\\" ; rm TT ; echo \"b c\"", "echo 'x' # c\nrm TT",
            # a shell named by a variable, a glob or braces, or one outside the usual names (goal review 3 H1)
            "$SHELL -c 'true; rm TT'", "${SHELL} -c 'true; rm TT'", "\"$SHELL\" -c 'true; rm TT'",
            "$BASH -c 'true; rm TT'", "$0 -c 'true; rm TT'", "${x}bash -c 'true; rm TT'",
            "${x:-bash} -c 'true; rm TT'", "x=bash; $x -c 'true; rm TT'", "b$@ash -c 'true; rm TT'",
            "/bin/b?sh -c 'true; rm TT'", "/bin/[b]ash -c 'true; rm TT'", "{bash,-c,'true; rm TT'}",
            "/bin/csh -c 'true; rm TT'", "tcsh -c 'true; rm TT'", "fish -c 'true; rm TT'",
            "\"$SHELL\" <<'EOF'\nrm TT\nEOF", "$SHELL -s <<EOF\nrm TT\nEOF", "/bin/csh <<'EOF'\nrm TT\nEOF",
            "cat > /tmp/x.csh <<'EOF'\nrm TT\nEOF\ncsh /tmp/x.csh",
            # shell code with a separator handed to another program (goal review 3 H2)
            "ssh localhost 'true; rm TT'", "ssh localhost 'true && rm TT'", "ssh localhost 'true\nrm TT'",
            "awk 'BEGIN{system(\"true; rm TT\")}'", "osascript -e 'do shell script \"true; rm TT\"'",
            "git -c alias.x='!true; rm TT' x", "find /tmp -maxdepth 0 -exec /bin/csh -c 'true; rm TT' \\;",
            "watch -n1 'true; rm TT'", "tmux new -d 'true; rm TT'", "script -q /dev/null /bin/csh -c 'true; rm TT'",
            "ssh localhost 'sleep 1 & rm TT'"), "deny", subagent=lane, reason="lane")
        # wrgap-u2b: the entry script guard refuses these first (a command the shared reading does not know)
        self.judge(("$SHELL -c 'true; EE'", "/bin/csh -c 'true; EE'", "$0 <<'EOF'\nEE\nEOF"), "deny",
                   subagent=("$SHELL -c 'true; EE'", "/bin/csh -c 'true; EE'", "$0 <<'EOF'\nEE\nEOF"))

    def test_heredoc_ends_comments_and_names_are_read_as_the_shell_does(self):
        """Forms where a looser reading would hide a command: a heredoc end line with a blank or a continued body
        line, an odd heredoc word, a here-string before a heredoc-like word, `#` after a line continuation or inside
        `${...}`, a shell name in capitals or with zsh's `=`, and `.` after a keyword."""
        self.judge(("cat <<'EOF'\n EOF\ncat <<'ZZ'\nEOF\nrm TT\nZZ", "cat <<'EOF'\nEOF \ncat <<'ZZ'\nEOF\nrm TT\nZZ",
                    "cat <<EOF\nx\\\nEOF\ncat <<ZZ\nEOF\nrm TT\nZZ", "cat <<E\"OF\"\nEOF\nrm TT\nE",
                    "cat <<< 'x'\nrm TT\nx", "echo a\\\n# ; rm TT", "echo ${x:- # }; rm TT",
                    "BASH <<'EOF'\nrm TT\nEOF", "=bash <<'EOF'\nrm TT\nEOF", "nice -n 5 =bash <<'EOF'\nrm TT\nEOF",
                    "if . /dev/stdin <<'EOF'\nrm TT\nEOF\nthen :; fi", "sudo -u root $SHELL <<'EOF'\nrm TT\nEOF",
                    "cat <<-EOF\n\tx\n \tEOF\ncat <<ZZ\nEOF\nrm TT\nZZ"), "deny")

    def test_only_simple_forms_lose_their_data(self):
        hook = load("hook_read")
        for cmd in ("rg 'a b' f", "cat > /tmp/n.md <<'EOF'\nx\nEOF", "git status", "ls -la ~/.claude"):
            with self.subTest(cmd):
                self.assertTrue(hook.simple_form(cmd))
        for cmd in ("echo $(a)", "echo `a`", "echo $'a'", "echo a\\ b", "echo $((1))", ". x.sh", '"bash" -c x',
                    "b''ash -c x", "\\bash -c x", "printf x | sh", 'echo "run bash"', "$SHELL -c x", "/bin/b?sh -c x",
                    "{bash,-c,x}", "csh -c x", "echo ${HOME}", "cat <<E\"OF\"\nx\nEOF", "cat <<'EOF'\nx",
                    "echo 'open"):
            with self.subTest(cmd):
                self.assertFalse(hook.simple_form(cmd))

    def test_a_quoted_guarded_path_with_a_space_is_still_judged(self):
        """A quoted string that is one path (it starts with `/`, `~`, `$` or `.`) keeps its text even with a blank in
        it. (A --root folder with a blank is not used: the judgement splits words at blanks before and after C-79.)"""
        self.judge(('rm "$HOME/.claude/projects/-tmp-proj/a b.jsonl"',
                    'mv "~/.claude/projects/-tmp-proj/a b.jsonl" /tmp/x'), "deny")

    def test_a_heredoc_or_here_string_is_data_only_for_a_data_reader(self):  # D1 review H4, judge H2
        """A heredoc body or a here-string is data only when cat, tee or python reads it, with no pipe into another
        program, no output to a descriptor or a process, and, for a body written to a file, no other command but
        plain ones (the file could be run). Anything else (git and gh included) reads the body as written."""
        lane = ("ssh localhost <<'X'\nEE\nX", "xargs env <<< 'EE'", "cat <<'X' | ssh localhost\nEE\nX")
        self.judge(lane + (
            # another program given the body (review c1, judge probe)
            "xargs env <<'X'\nrm TT\nX", "xargs -L1 command <<'X'\nrm TT\nX", "make -f - <<'X'\nall:\n\trm TT\nX",
            "tclsh <<'X'\nexec rm TT\nX", "expect <<'X'\nexec rm TT\nX", "ssh localhost <<'X'\nrm TT\nX",
            "sudo -s <<'X'\nrm TT\nX", "at now <<'X'\nrm TT\nX", "chroot / <<'X'\nrm TT\nX", "unshare <<'X'\nrm TT\nX",
            "script -q /dev/null <<'X'\nrm TT\nX", "/tmp/mysh <<'X'\nrm TT\nX", "parallel <<'EOF'\nrm TT\nEOF",
            "sqlite3 :memory: <<'X'\nrm TT\nX", "tmux new -d <<'X'\nrm TT\nX", "watch -n1 cat <<'X'\nrm TT\nX",
            "sed -f - x <<'X'\nrm TT\nX", "node <<'X'\nrm TT\nX", "LC_ALL=C cat <<'X'\nrm TT\nX",
            "xargs rm <<< '-f TT'", "xargs rm <<< 'x TT'",
            # a data reader whose output another program gets
            "cat <<'X' | ssh localhost\nrm TT\nX", "cat <<'X' | at now\nrm TT\nX", "cat <<'X' |\nrm TT\nX\nssh localhost",
            "(cat <<'X') | ssh localhost\nrm TT\nX", "cat <<'X' 2>&1 | ssh localhost\nrm TT\nX",
            "cat <<'X' | tee /tmp/n.md | ssh localhost\nrm TT\nX",
            "cat <<'X' >&3\nrm TT\nX", "cat <<'X' > >(ssh localhost)\nrm TT\nX", "tee >(ssh localhost) <<'X'\nrm TT\nX",
            "exec 3> >(ssh localhost); cat <<'X' >&3\nrm TT\nX", "coproc ssh localhost\ncat <<'X' >&p\nrm TT\nX",
            "cat <<'X' > /dev/fd/3\nrm TT\nX",
            # the reader's name changed or the file it writes used in the same command
            "alias cat=ssh\ncat localhost <<'X'\nrm TT\nX", "cat () ssh localhost\ncat <<'X'\nrm TT\nX",
            "function cat { ssh localhost; }\ncat <<'X'\nrm TT\nX", "PATH=/tmp/evil:/usr/bin\ncat <<'X'\nrm TT\nX",
            "cat > /tmp/x <<'X'\nrm TT\nX\nchmod +x /tmp/x; /tmp/x", "tee /tmp/x <<'X'\nrm TT\nX\n/tmp/x",
            "cat > Makefile <<'X'\nall:\n\trm TT\nX\nmake", "cat > /tmp/x <<'X'\nrm TT\nX\nssh localhost < /tmp/x"),
                   "deny", subagent=lane, reason="lane")
        self.judge(("cat <<'X'\nrm TT\nX", "cat > /tmp/n.md <<'X'\nrm TT\nX", "cat <<'X' > /tmp/n.md\nrm TT\nX",
                    "cat >> /tmp/n.md <<'X'\nrm TT\nX", "tee /tmp/n.md <<'X'\nrm TT\nX", "tee -a /tmp/n.md <<'X'\nrm TT\nX",
                    "cat <<'X' | tee /tmp/n.md\nrm TT\nX", "cat <<'X' 2>/dev/null\nrm TT\nX",
                    "mkdir -p /tmp/d && cat > /tmp/d/n.md <<'X'\nrm TT\nX", "git commit -F - <<'X'\nfix: a b\nX",
                    "git commit --file=- <<'X'\nfix: a b\nX", "git commit -q --file - <<'X'\nfix: a b\nX",
                    "gh pr create --title x --body-file - <<'X'\nfix: a b\nX", "gh issue comment 3 -F - <<'X'\nfix: a b\nX",
                    "python3 - <<'X'\nrm TT\nX", "uv run python - <<'X'\nrm TT\nX", "cat <<< 'rm TT'",
                    "cat <<< 'rm TT' > /tmp/n.md", "git add -A && git commit -F - <<'X'\nfix: a b\nX"), "allow")

    def test_a_comment_starts_where_the_shell_starts_one(self):  # D1 judge H1, review H2
        """`#` after `;`, `&`, `|` or `)` and after a joined line that ended in a blank starts a comment, so a `<<`
        there opens no heredoc and the lines after it are commands; in the subagent ledger reading too."""
        lane = "echo hi # <<X\npython3 -c \"__import__('runpy').run_path( '/x/lane_ledger.py' )\"\nX"
        lane2 = "echo hi # <<X\npython3 -c \"import runpy as r\nr.run_path('/x/lane_ledger.py')\"\nX"
        self.judge((lane, lane2, "echo a;# <<EOF\nrm TT\nEOF", "echo a |# <<EOF\nrm TT\nEOF",
                    "echo a &# <<EOF\nrm TT\nEOF", "(echo a)# <<EOF\nrm TT\nEOF", "echo a \\\n# <<EOF\nrm TT\nEOF",
                    "echo a # <<EOF\nrm TT\nEOF", "cat <<EOF;# '\n' <<X\nEOF\nrm TT\nX", "echo a (# <<EOF\nrm TT\nEOF",
                    "echo a >#x <<EOF\nrm TT\nEOF"), "deny", subagent=(lane, lane2), reason="lane")
        self.judge(("cat a#b <<EOF\nrm TT\nEOF", "cat a\\\n#b <<EOF\nrm TT\nEOF"), "allow")

    def test_a_heredoc_command_with_a_built_word_is_judged_whole(self):  # D1 review H1
        """A command with a heredoc or a here-string is not a simple form when any word in it holds `$`, `*`, `?`,
        `[` or `{`, or a `=` that is not an assignment or an option value."""
        lane = "(timeout 5 $SHELL) <<'X'\nEE\nX"
        self.judge(("(</dev/stdin $SHELL) <<'X'\nrm TT\nX", "(2>/dev/null $SHELL) <<'X'\nrm TT\nX",
                    "{ </dev/stdin $SHELL; } <<'X'\nrm TT\nX", "f(){ </dev/stdin $SHELL; }; f <<'X'\nrm TT\nX",
                    "(timeout 5 $SHELL) <<'X'\nrm TT\nX", "cat <<'X' | timeout 5 $SHELL\nrm TT\nX",
                    "cat <<'X' | timeout 5 /bin/b?sh\nrm TT\nX", "cat <<'X' | caffeinate -i $SHELL\nrm TT\nX",
                    "cat <<'X' | xargs =ssh\nrm TT\nX"), "deny")
        # wrgap-u2b: the entry script guard refuses this one first (a command the shared reading does not know)
        self.judge((lane,), "deny", subagent=(lane,))
        hook = load("hook_read")
        for cmd in ("cat <<'X' > $f\nx\nX", "cat <<'X' > a*\nx\nX", "cat <<< x > [ab]", "cat <<'X' > {a,b}\nx\nX",
                    "cat <<'X' =x\nx\nX", "cat <<'X' --a==x\nx\nX"):
            with self.subTest(cmd):
                self.assertFalse(hook.simple_form(cmd))
        for cmd in ("git commit --file=- <<'X'\nx\nX", "LC_ALL=C cat <<'X'\nx\nX"):
            with self.subTest(cmd):
                self.assertTrue(hook.simple_form(cmd))

    def test_a_quoted_string_that_may_name_a_guarded_path_is_judged(self):  # D1 review H3
        """A quoted string with a blank keeps its text when it holds `/` or a guarded name and no `<`, `>`, `|`, `;`,
        `&` or line break."""
        self.judge(('mkdir "x " && rm "x /../.improve/state/review-rounds.tsv"', 'rm "x /../.improve/state/review-rounds.tsv"',
                    'mv "x /../.improve/state/review-exemptions.tsv" /tmp/y', 'cp "a b/review-exemptions.tsv" .improve/state/',
                    'truncate -s 0 "x /../.improve/state/review-running.tsv"', "rm ~/.claude/'projects/my proj/s.jsonl'"),
                   "deny")
        self.judge(('printf "%s\\n" "example > ~/.claude/projects/demo/session.jsonl"', 'git commit -m "fix: a b"',
                    "rg 'a b' README.md"), "allow")

    def test_a_subagent_ledger_change_handed_to_another_program_is_denied(self):  # D1 judge M1
        """The subagent lane and review guards read quoted strings and comments as written."""
        forms = ("ssh localhost 'EE'", "env -S 'EE'", "osascript -e 'do shell script \"EE\"'",
                 "python3 -c \"__import__('os').system('EE')\"")
        self.judge(forms, "deny", subagent=forms, reason="lane")
        # wrgap-u2b: the entry script guard refuses this one first (a command the shared reading does not know)
        self.judge(("find . -maxdepth 0 -exec env -S 'EE' \\;",), "deny",
                   subagent=("find . -maxdepth 0 -exec env -S 'EE' \\;",))
        review = "ssh localhost 'python3 ~/.claude/scripts/devenv_engine.py review record /tmp/p v.md'"
        self.assertIn("review status", self.assertDenied(self.sub(self.bash(review))))

    def test_a_git_or_gh_message_body_is_judged_as_written(self):  # D1 review r2 H
        """git and gh hand a message body to hooks and an editor, which may run it, so no body they take is data."""
        lane = ("cp /usr/bin/tclsh .git/hooks/commit-msg; git commit --allow-empty -F - <<'X'\nexec EE\nX",)
        self.judge(lane + (
            "git config core.editor tclsh; git commit --allow-empty -e -F - <<'X'\nexec rm TT\nX",
            "export GIT_EDITOR=tclsh; git commit --allow-empty -e -F - <<'X'\nexec rm TT\nX",
            "git config core.editor tclsh; gh pr create --editor --body-file - <<'X'\nexec rm TT\nX",
            "cp /usr/bin/tclsh .git/hooks/commit-msg; git commit --allow-empty -F - <<'X'\nexec rm TT\nX",
            "ln -s /usr/bin/tclsh .git/hooks/commit-msg; git commit --allow-empty -F - <<'X'\nexec rm TT\nX",
            "git commit --allow-empty -F - <<'X'; .git/hooks/x\nexec rm TT\nX",
            "git commit --allow-empty -F - <<'X'; tclsh .git/COMMIT_EDITMSG\nexec rm TT\nX",
            "gh pr create -t t --body-file - <<'X' && tclsh .git/COMMIT_EDITMSG\nexec rm TT\nX",
            "export GIT_EDITOR=perl\ngit commit --allow-empty -e -F - <<'X'\nopen(F, \"> TT\");\nX",
            "ln -sf /usr/bin/perl /tmp/h/commit-msg; export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath "
            "GIT_CONFIG_VALUE_0=/tmp/h; git commit --allow-empty -F - <<'X'\nopen(F, \"> TT\");\nX",
            "git commit -F - <<'X'\nrm TT\nX", "git commit --file=- <<'X'\nrm TT\nX", "git commit -F- <<'X'\nrm TT\nX",
            "git commit -q --file - <<'X'\nrm TT\nX", "gh pr create --title x --body-file - <<'X'\nrm TT\nX",
            "gh issue comment 3 -F - <<'X'\nrm TT\nX", "gh issue create -F - -t t <<'X'\nrm TT\nX"),
                   "deny", subagent=lane, reason="lane")
        # wrgap-u2b: the entry script guard refuses this one first (a command the shared reading does not know)
        self.judge(("export GIT_EDITOR=tclsh; git commit -e -F - <<'X'\nexec EE\nX",), "deny",
                   subagent=("export GIT_EDITOR=tclsh; git commit -e -F - <<'X'\nexec EE\nX",))

    def test_a_heredoc_inside_a_group_is_not_data(self):  # D1 judge r2 H1
        """A heredoc in `(...)`, `{...}` or a compound command (`if`, `for`, `while`, `case`) is not data, wherever
        the group starts, since the group's output may go on into another program."""
        lane = "(\ncat <<'X'\nEE\nX\n) | ssh localhost"
        self.judge((lane, "(\ncat <<'EOF'\nrm TT\nEOF\n) | xargs -L1 env", "( cat <<'EOF'\nrm TT\nEOF\n) | xargs -L1 env",
                    "(\ncat <<'EOF'\nrm TT\nEOF\n) | ssh localhost", "( cat <<'EOF'\nrm TT\nEOF\n) | ssh localhost",
                    "(cd /tmp && cat <<'EOF'\nrm TT\nEOF\n) | ssh localhost", "{\ncat <<'EOF'\nrm TT\nEOF\n} | ssh localhost",
                    "if true\nthen\ncat <<'EOF'\nrm TT\nEOF\nfi | xargs -L1 env",
                    "for x in a\ndo\ncat <<'EOF'\nrm TT\nEOF\ndone | at now",
                    "case a in a) cat <<'EOF'\nrm TT\nEOF\n;; esac | ssh localhost"),
                   "deny", subagent=(lane,), reason="lane")

    def test_a_quoted_string_is_data_only_for_a_quote_reader(self):  # D1 judge r2 H2
        """A quoted string with a blank is taken out only when echo, printf, grep, egrep, fgrep, rg (without
        `--pre`), cat, tee or python takes it, piping only into another of them, outside any group, and, when it
        writes a file, with no command after it that could run that file. Anything else reads it as written."""
        self.judge(("ssh localhost 'echo x > TT'", "awk 'BEGIN { print \"x\" > \"TT\" }'",
                    "awk 'BEGIN { printf \"\" > \"TT\" }'", "osascript -e 'do shell script \"echo x > TT\"'",
                    "git -c alias.x='!echo x > TT' x", "sqlite3 :memory: \".shell echo x > TT\"", "watch -n1 'date > TT'",
                    "tmux new -d 'date > TT'", "trap 'date > TT' EXIT", "alias x='date > TT'\nx", "sudo -s 'date > TT'",
                    "su -c 'date > TT'", "script -q /dev/null env -S 'date > TT'",
                    "find . -maxdepth 0 -exec env -S 'date > TT' \;", "perl -e 'open(F, \"> TT\")'",
                    "rg --pre=/tmp/p 'a > TT' f", "rg --pre /tmp/p 'a > TT' f", "LC_ALL=C grep 'x > TT' f",
                    # a quote reader whose output another program gets, in a group, or whose file runs in the call
                    "echo 'date > TT' | ssh localhost", "echo 'date > TT' | at now", "{\necho 'date > TT'\n} | ssh localhost",
                    "(echo 'date > TT') | ssh localhost", "echo 'rm -f x > TT' > /tmp/f.sh; chmod +x /tmp/f.sh; /tmp/f.sh",
                    "printf 'rm -f x > TT' | tee /tmp/f.sh; /tmp/f.sh"), "deny")
        self.judge(('printf "%s\\n" "example > TT"', "echo 'x > TT'", "grep 'x > TT' notes.md", "egrep 'x > TT' notes.md",
                    "rg 'cat > TT' docs", "echo 'x > TT' | grep x", "echo 'a > TT' >> /tmp/n.md",
                    "python3 -c \"print('a > TT')\""), "allow")

    def test_a_file_written_from_data_is_not_run_by_a_later_command(self):  # D1 judge r2 answer 2
        """When a data reader writes a file, a command after it that the shell looks up on PATH may be that file,
        and a command that changes PATH may point a data reader's name at another program: either way the data is
        judged as written."""
        self.judge(("cat > /usr/local/bin/ls <<'X'\nrm TT\nX\nchmod +x /usr/local/bin/ls\nls",
                    "cat > /usr/local/bin/ls <<'X'\nrm TT\nX\nls", "sleep 1 && ls & cat > /usr/local/bin/ls <<'X'\nrm TT\nX",
                    "cp /usr/bin/tclsh /tmp/e/cat; read PATH <<< /tmp/e:/usr/bin:/bin; cat <<'X'\nexec rm TT\nX",
                    "cp /usr/bin/tclsh /tmp/e/cat; set -A path /tmp/e /bin; cat <<'X'\nexec rm TT\nX",
                    "cp /usr/bin/tclsh /tmp/e/cat; printf -v PATH /tmp/e; cat <<'X'\nexec rm TT\nX",
                    "cp /usr/bin/tclsh /tmp/e/cat; declare -n p=PATH; p=/tmp/e; cat <<'X'\nexec rm TT\nX"), "deny")
        self.judge(("mkdir -p /tmp/d && cat > /tmp/d/n.md <<'X'\nrm TT\nX\necho done",
                    "cat > /tmp/n.md <<'X'\nrm TT\nX\ncd /tmp", "set -e; cat <<'X'\nrm TT\nX"), "allow")

    def test_a_reader_name_another_command_may_shadow_on_path_is_not_data(self):  # D1 review r3 H
        """A command in the same call may place another program under a reader's name in a PATH folder before the
        real one (copy, link, move, install, download, a program run by `rg --pre`, a write over an existing file) or
        switch a builtin off. So next to a reader that is not python, every other command must be a plain one that
        installs nothing and writes no file, `grep`, `rg` without `--pre`, or `set`."""
        lane = "ln -sf /usr/bin/tclsh ~/.local/bin/cat && cat <<'X'\nexec EE\nX"
        self.judge((lane, "cp /usr/bin/tclsh /usr/local/bin/cat; cat <<'X'\nexec rm TT\nX",
                    "ln -sf /usr/bin/tclsh ~/.local/bin/cat && cat <<'X'\nexec rm TT\nX",
                    "cp /usr/bin/tclsh /usr/local/bin/tee; tee <<'X'\nexec rm TT\nX",
                    "mv /tmp/x /usr/local/bin/cat; cat <<'X'\nrm TT\nX",
                    "install -m 755 /usr/bin/tclsh /usr/local/bin/cat; cat <<'X'\nexec rm TT\nX",
                    "curl -so /usr/local/bin/cat file:///usr/bin/tclsh; chmod +x /usr/local/bin/cat; cat <<'X'\nexec rm TT\nX",
                    "command ln -s /usr/bin/tclsh /usr/local/bin/cat; cat <<'X'\nexec rm TT\nX",
                    "perl -e 'symlink \"/usr/bin/tclsh\", \"/usr/local/bin/cat\"'; cat <<'X'\nexec rm TT\nX",
                    "ln -sf /usr/bin/perl /usr/local/bin/grep; grep -e 'open(F, \"> TT\")'",
                    "ln -s /usr/bin/tclsh /usr/local/bin/rg; rg 'x > TT'",
                    "disable echo; ln -sf /usr/bin/perl /usr/local/bin/echo; echo -e 'open(F, \"> TT\")'",
                    "disable echo; echo -e 'open(F, \"> TT\")'", "enable -n echo; echo -e 'open(F, \"> TT\")'",
                    "hash cat=/tmp/e/cat; cat <<'X'\nexec rm TT\nX",
                    "echo 'ln -sf /usr/bin/tclsh /usr/local/bin/cat' > /tmp/i; rg --pre sh -e . /tmp/i; "
                    "cat <<'X'\nexec rm TT\nX",
                    "cat /usr/bin/perl > /usr/local/bin/rg; rg -e 'open(F, \"> TT\")' f",
                    "printf 'exec tclsh' >| /usr/local/bin/cat; cat <<'X'\nexec rm TT\nX"),
                   "deny", subagent=(lane,), reason="lane")
        self.judge(("grep -n x notes.md; cat <<'X'\nrm TT\nX", "ls /tmp && rg x docs; echo 'a > TT'",
                    "cd /tmp; mkdir -p d && cat > d/n.md <<'X'\nrm TT\nX",
                    "cp /tmp/a /tmp/b; python3 - <<'X'\n# rm TT\nX", "ls 2>/dev/null; cat <<'X'\nrm TT\nX"), "allow")

    def test_inline_interpreter_writes_are_a_known_limit(self):
        """C-79: code an interpreter runs is not judged, so these writes pass (README "Not refused"); a subagent's
        python heredoc that names a ledger script is closed by the allowlist (cumfix1 decision 20)."""
        t = str(self.root / "projects" / "-tmp-proj" / "s.jsonl")
        led = str(self.root / "state" / "lanes" / "proj-12345678.jsonl")
        rounds = str(self.proj / ".improve" / "state" / "review-rounds.tsv")
        for cmd in (f"python3 -c \"open('{t}', 'a').write('x')\"", f"node -e \"require('fs').appendFileSync('{t}', 'x')\"",
                    f"uv run python -c \"import os; os.remove('{t}')\"",
                    f"python3 -c \"open('{led}', 'a').write('x')\"", f"python3 -c \"open('{rounds}', 'a').write('x')\""):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))
        # wrgap-u2b: a runner option before the command word, and the text spells the transcript (the name rule)
        self.assertDenied(self.bash(f"uv run --no-project python -c \"open('{t}', 'a').write('x')\""))
        (self.proj / ".improve" / "state" / "dispatch-seal").mkdir(parents=True, exist_ok=True)  # a project with seals
        runpy = "python3 - <<'EOF'\nimport runpy; runpy.run_path('/x/scripts/lane_ledger.py')\nEOF"
        self.assertDenied(self.sub(self.bash(runpy)))


class GuardSettingsTests(HookReadCase):
    """The `## context-guard` section of the user layer belongs to the user, lean mode on or off."""

    def setUp(self):
        super().setUp()
        self.layer = self.root / "devenv.local.md"  # the user layer under --root

    def write(self, content):
        return self.payload("write", file_path=str(self.layer), content=content)

    def edit(self, old, new, replace_all=False):
        return self.payload("edit", file_path=str(self.layer), old_string=old, new_string=new, replace_all=replace_all)

    def test_creating_or_changing_the_section_by_write_is_denied(self):
        reason = self.assertDenied(self.write("# mine\n\n## context-guard\noff: true\n"))
        self.assertIn("## context-guard", reason)
        self.assertIn("by hand", reason)
        self.layer.write_text("## lean-limits\nread_lines: 500\n\n## context-guard\nblock: 94\n", encoding="utf-8")
        self.assertDenied(self.write("## lean-limits\nread_lines: 500\n\n## context-guard\nblock: 97\n"))
        self.assertDenied(self.write("## lean-limits\nread_lines: 500\n"))  # removing it is a change too

    def test_write_that_keeps_the_section_is_allowed(self):
        self.layer.write_text("## lean-limits\nread_lines: 500\n\n## context-guard\nblock: 94\n", encoding="utf-8")
        self.assertAllowed(self.write("## lean-limits\nread_lines: 600\n\n## context-guard\nblock: 94\n"))
        self.assertAllowed(self.write("## lean-limits\nread_lines: 600\n\n## context-guard\n\nblock: 94\n"))

    def test_edit_into_the_section_is_denied_and_elsewhere_allowed(self):
        self.layer.write_text("## lean-limits\nread_lines: 500\n\n## context-guard\nblock: 94\n", encoding="utf-8")
        self.assertDenied(self.edit("block: 94", "block: 97"))
        self.assertDenied(self.edit("## lean-limits", "## context-guard\noff: true\n\n## lean-limits"))
        self.assertDenied(self.edit("94", "50", replace_all=True))
        self.assertAllowed(self.edit("read_lines: 500", "read_lines: 600"))

    def test_applies_with_lean_off_and_in_subagents(self):
        self.assertDenied(self.write("## context-guard\noff: true\n"))
        sub = self.write("## context-guard\noff: true\n")
        sub["agent_id"] = "a123"
        self.assertDenied(sub)

    def test_paths_section_stays_editable(self):
        self.layer.write_text("## context-guard\nblock: 94\n", encoding="utf-8")
        self.assertAllowed(self.write("## context-guard\nblock: 94\n\n## paths\nimprove_root: .improve\n"))
        self.layer.write_text("## context-guard\nblock: 94\n\n## paths\nimprove_root: .improve\n", encoding="utf-8")
        self.assertAllowed(self.edit("improve_root: .improve", "improve_root: .work"))
        self.assertAllowed(self.bash("printf '## paths\\nartifacts_root: scratch\\n' >> ~/.claude/devenv.local.md"))

    def test_cross_critic_section_and_its_script_stay_allowed(self):
        self.layer.write_text("## context-guard\nblock: 94\n", encoding="utf-8")
        self.assertAllowed(self.write("## context-guard\nblock: 94\n\n## cross-critic\nprovider: claude\n"
                                      "model: opus\neffort: high\n"))
        for cmd in ("devenv-py /p/scripts/cross_critic.py set --provider none --py /usr/bin/python3",
                    "devenv-py /p/scripts/cross_critic.py set --provider " + "co" + "dex --model m --effort high "
                    "--fallback-model none --py /usr/bin/python3"):
            self.assertAllowed(self.bash(cmd))

    def test_bash_text_is_normalized_before_the_check(self):
        for cmd in ("sed -i '' s/94/99/ ~/.claude/'devenv'.local.md # BLOCK", "cat x >> ~/.claude/DEVENV.LOCAL.md; echo Off",
                    "printf 'w\\\nindow: 2' >> ~/.claude/devenv.local.md"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))

    def test_replace_all_reaches_every_match(self):
        self.layer.write_text("## lean-limits\nnote: 94\n\n## context-guard\nblock: 94\n", encoding="utf-8")
        self.assertAllowed(self.edit("94", "95"))  # one replacement: only the lean-limits line
        self.assertDenied(self.edit("94", "95", replace_all=True))

    def test_a_fenced_example_is_not_the_section(self):
        self.layer.write_text("## notes\n```\n## context-guard\nblock: 94\n```\n", encoding="utf-8")
        self.assertAllowed(self.write("## notes\n```\n## context-guard\nblock: 50\n```\n"))

    def test_the_guard_reads_fences_as_the_rules_reader_does(self):  # cross review round 2 ③-2
        """A tilde line does not close a backtick fence: the section after the closed fence is real and guarded."""
        self.layer.write_text("## notes\n", encoding="utf-8")
        self.assertDenied(self.write("## notes\n```\n~~~\n```\n## context-guard\noff: true\n"))
        self.assertAllowed(self.write("## notes\n````\n```\n## context-guard\noff: true\n````\n"))

    def test_project_layer_file_is_not_guarded(self):
        self.assertAllowed(self.payload("write", file_path=str(self.proj / ".claude" / "devenv.local.md"),
                                        content="## context-guard\noff: true\n"))

    def test_bash_that_names_the_file_with_a_guard_word_is_denied(self):
        for cmd in ("printf '## context-guard\\noff: true\\n' >> ~/.claude/devenv.local.md",
                    "sed -i '' 's/block: 94/block: 99/' ~/.claude/devenv.local.md",
                    "echo 'off: true' >> $HOME/.claude/devenv.local.md",
                    f"echo 'block: 99' >> {self.layer}"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))
        in_user_folder = self.bash("python3 -c \"open('devenv.local.md','a').write('window: 2000000')\"")
        in_user_folder["cwd"] = str(self.root)  # the --root folder stands for ~/.claude
        self.assertDenied(in_user_folder)
        for cmd in ("cat ~/.claude/devenv.local.md", "grep -n lean-limits ~/.claude/devenv.local.md",
                    "echo block: 94"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))


class LaneLedgerGuardTests(HookReadCase):
    """The lane ledger folder (<claude>/state/lanes: ledger, start markers, stop counts), subagent meta files, and
    lane ledger changes from a subagent, lean mode on or off."""

    SESSION = "00000000-0000-4000-8000-0000000000aa"

    def setUp(self):
        super().setUp()
        self.lanes = self.root / "state" / "lanes"
        self.ledger = self.lanes / "proj-12345678.jsonl"
        self.marker = self.lanes / "started" / self.SESSION
        self.count = self.lanes / "stop" / f"{self.SESSION}.json"
        self.meta = self.root / "projects" / "-tmp-proj" / self.SESSION / "subagents" / "agent-a1.meta.json"

    def write(self, path, content="x\n"):
        return self.payload("write", file_path=str(path), content=content)

    def edit(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("old\n", encoding="utf-8")
        return self.payload("edit", file_path=str(path), old_string="old", new_string="new")

    def sub(self, data):
        data["agent_id"] = "a0123456789abcdef"
        return data

    def test_write_and_edit_in_the_ledger_folder_are_denied(self):  # AC23
        for data in (self.write(self.ledger), self.edit(self.ledger), self.write(self.marker), self.edit(self.count),
                     self.sub(self.write(self.ledger))):
            with self.subTest(data["tool_input"]["file_path"]):
                self.assertIn("lane ledger", self.assertDenied(data))

    def test_bash_writes_removals_and_moves_are_denied(self):  # AC23
        led, lanes = str(self.ledger), str(self.lanes)
        for cmd in (f"echo '{{}}' >> {led}", f"printf x | tee -a {self.marker}", f"cp /tmp/forged.jsonl {led}",
                    f"rm {led}", f"rm -rf {lanes}", "rm -rf ~/.claude/state/lanes", f"mv {lanes} /tmp/away",
                    "truncate -s 0 ~/.claude/state/lanes/proj-12345678.jsonl", f"sed -i '' '$d' {led}",
                    "find ~/.claude/state/lanes -delete",
                    "rm -rf ~/.claude/state"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))

    def test_the_lanes_command_and_reads_pass(self):  # AC23
        led = str(self.ledger)
        for cmd in ("python3 ~/.claude/scripts/devenv_engine.py lanes add wu-2 --blocker lane --evidence wu-1",
                    "python3 ~/.claude/scripts/devenv_engine.py lanes table > /tmp/table.md",
                    "python3 ~/.claude/scripts/devenv_engine.py lanes drop wu-2 --note 'merged'",
                    f"cat {led}", f"tail -n 3 {led} | jq .", f"cp {led} /tmp/copy.jsonl", "ls ~/.claude/state/lanes"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))

    def test_subagent_meta_files_are_guarded(self):  # AC23
        for data in (self.write(self.meta), self.edit(self.meta), self.bash(f"echo '{{}}' > {self.meta}"),
                     self.bash("rm ~/.claude/projects/-tmp-proj/s/subagents/agent-a1.meta.json")):
            with self.subTest(data["tool_input"]):
                self.assertDenied(data)
        self.assertAllowed(self.bash(f"cat {self.meta}"))

    def test_a_subagent_cannot_change_the_ledger_but_can_read_it(self):  # AC24
        entry = "python3 ~/.claude/scripts/devenv_engine.py lanes"
        for cmd in (f"{entry} add wu-2 --blocker lane --evidence wu-1", f"{entry} defer wu-2 --blocker user "
                    "--evidence 'q'", f"{entry} done wu-1", f"{entry} drop wu-2 --note x", f"{entry} baseline", f"{entry} pending wu-1 --note x",
                    "uv run python /p/scripts/lane_ledger.py add x --blocker none", f"cd /tmp && {entry} done wu-1"):
            with self.subTest(cmd):
                self.assertIn("subagent", self.assertDenied(self.sub(self.bash(cmd))))
                self.assertAllowed(self.bash(cmd))
        for cmd in ("python3 ~/.claude/scripts/devenv_engine.py lanes $(echo drop) X --note n",
                    "echo drop | xargs -I% python3 ~/.claude/scripts/devenv_engine.py lanes % X --note n",
                    "python3 -c \"import runpy,sys; sys.argv=['l','drop','X','--note','n']; "
                    "runpy.run_path('/p/scripts/lane_ledger.py', run_name='__main__')\""):  # M4
            with self.subTest(cmd):
                self.assertIn("subagent", self.assertDenied(self.sub(self.bash(cmd))))
        # wrgap-u2b: a capital name assigned before the engine call; the entry script guard refuses it first
        self.assertDenied(self.sub(self.bash("C=drop; python3 ~/.claude/scripts/devenv_engine.py lanes $C X --note n")))
        gate = "python3 ~/.claude/scripts/devenv_engine.py --gate lanes"
        for cmd in (f"{gate} baseline", f"{gate} done a123", "python3 ~/.claude/scripts/devenv_engine.py --gate --x lanes drop y"):
            with self.subTest(cmd):  # final review H3: a flag before `lanes`
                self.assertIn("subagent", self.assertDenied(self.sub(self.bash(cmd))))
        for cmd in (f"{gate} table", f"{entry} table", f"{entry} check", "grep -n 'def add' /p/scripts/lane_ledger.py",
                    "cat /p/scripts/lane_ledger.py | head -5", "python3 ~/.claude/scripts/devenv_engine.py lanes check"):
            with self.subTest(cmd):
                self.assertAllowed(self.sub(self.bash(cmd)))

    def test_r10_main_thread_return_call_passes(self):
        """lean follow-up U7: the main thread may read a lane's return."""
        self.assertAllowed(self.bash("python3 ~/.claude/scripts/devenv_engine.py lanes return a123 --lines 1-3"))

    def test_r11_subagent_return_call_is_refused(self):
        """lean follow-up U7: a subagent's `lanes return` is refused with guard 7's own reason."""
        hook = load("hook_read")
        for cmd in ("python3 ~/.claude/scripts/devenv_engine.py lanes return a123 --lines 1-3",
                    "python3 /p/scripts/lane_ledger.py return a123"):
            with self.subTest(cmd):
                self.assertEqual(hook.SUBAGENT_LANES_REASON, self.assertDenied(self.sub(self.bash(cmd))))


class LaneSettingsGuardTests(HookReadCase):  # AC25
    def setUp(self):
        super().setUp()
        self.layer = self.root / "devenv.local.md"

    def test_the_lane_ledger_section_is_the_users(self):
        write = lambda text: self.payload("write", file_path=str(self.layer), content=text)
        reason = self.assertDenied(write("## lane-ledger\noff: true\n"))
        self.assertIn("## lane-ledger", reason)
        self.layer.write_text("## paths\nimprove_root: .improve\n\n## lane-ledger\ndeclared-minutes: 60\n",
                              encoding="utf-8")
        self.assertDenied(self.payload("edit", file_path=str(self.layer), old_string="declared-minutes: 60",
                                       new_string="declared-minutes: 240"))
        self.assertDenied(write("## paths\nimprove_root: .improve\n"))  # removing it
        self.assertAllowed(self.payload("edit", file_path=str(self.layer), old_string="improve_root: .improve",
                                        new_string="improve_root: .work"))
        for cmd in ("printf '## lane-ledger\\noff: true\\n' >> ~/.claude/devenv.local.md",
                    "echo 'declared-minutes: 240' >> ~/.claude/devenv.local.md",
                    "echo 'stale-minutes: 120' >> ~/.claude/devenv.local.md"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))


class ProjectOffGuardTests(HookReadCase):
    """`## project-off` of the user layer belongs to the user, like `## context-guard`."""

    def setUp(self):
        super().setUp()
        self.layer = self.root / "devenv.local.md"

    def test_adding_or_changing_the_section_is_denied(self):
        write = lambda text: self.payload("write", file_path=str(self.layer), content=text)
        self.assertIn("## project-off", self.assertDenied(write("## project-off\n/r: agent-gate\n")))
        self.layer.write_text("## paths\nimprove_root: .improve\n\n## project-off\n/r: lane-check\n",
                              encoding="utf-8")
        self.assertDenied(self.payload("edit", file_path=str(self.layer), old_string="/r: lane-check",
                                       new_string="/r: lane-check, agent-gate"))
        self.assertAllowed(self.payload("edit", file_path=str(self.layer), old_string="improve_root: .improve",
                                        new_string="improve_root: .work"))
        for cmd in ("printf '## project-off\\n/r: agent-gate\\n' >> ~/.claude/devenv.local.md",
                    "echo '/r: lane-check' >> ~/.claude/devenv.local.md"):
            with self.subTest(cmd):
                self.assertIn("## project-off", self.assertDenied(self.bash(cmd)))

    def test_lane_idle_word_in_a_bash_command_is_denied(self):
        for cmd in ("echo '/r: lane-idle' >> ~/.claude/devenv.local.md",
                    "printf '## project-off\\n/r: lane-idle\\n' >> ~/.claude/devenv.local.md"):
            with self.subTest(cmd):
                self.assertIn("## project-off", self.assertDenied(self.bash(cmd)))


class ProjectLayerWriteTests(HookReadCase):
    """The guard is for the user layer only: the project's own .claude/devenv.local.md stays writable by Bash."""

    def test_writing_the_project_file_with_guard_words_passes(self):
        project = self.proj / ".claude" / "devenv.local.md"
        for cmd in ("cat > .claude/devenv.local.md <<'EOF'\n## context-guard\nblock: 90\nwarn: 60\noff: true\nEOF",
                    "printf '## lane\\nblock: none\\n' >> .claude/devenv.local.md",
                    f"sed -i '' 's/warn: 70/warn: 60/' {project}",
                    "python3 -c \"open('devenv.local.md','a').write('window: 2000000')\"",
                    "cp .claude/devenv.local.md /tmp/w1/.claude/devenv.local.md && echo block"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))

    def test_a_command_naming_both_files_is_judged_on_the_user_one(self):
        self.assertDenied(self.bash("cp .claude/devenv.local.md ~/.claude/devenv.local.md && echo block"))


class FailedJudgementScopeTests(HookReadCase):
    def test_a_failed_judgement_refuses_only_calls_naming_the_users_files(self):
        hook = load("hook_read")
        hook.writes_to = lambda *a, **k: (_ for _ in ()).throw(ValueError("boom"))
        data = self.payload("bash", command="cp .claude/settings.local.json /tmp/w1/.claude/settings.local.json")
        data["cwd"] = str(self.proj)
        self.assertIsNone(hook.decide(data, str(self.root))[0], "the project's .claude folder is not guarded")
        for cmd in ("rm ~/.claude/projects/x/a.jsonl", "cat $HOME/.claude/state/x", f"rm {self.root}/projects/a.jsonl",
                    "cp x .improve/state/review-exemptions.tsv", "rm devenv-baseline.json"):
            with self.subTest(cmd):
                data = self.payload("bash", command=cmd)
                out = hook.decide(data, str(self.root))[0]
                self.assertEqual("deny", (out or {}).get("hookSpecificOutput", {}).get("permissionDecision"), cmd)


class NarrowedLaneGuardTests(HookReadCase):
    """The lane-ledger and project-off guards take the same narrowed scope as the context-guard one: a Bash command
    counts only when it names the user layer file, and a failed judgement refuses only the user's ~/.claude."""

    def test_the_project_file_stays_writable_with_lane_words(self):
        for cmd in ("printf '## lane-ledger\\noff: true\\n' >> .claude/devenv.local.md",
                    "echo 'declared-minutes: 30' >> .claude/devenv.local.md",
                    f"echo '## project-off' >> {self.proj}/.claude/devenv.local.md",
                    "echo '/r: agent-gate, lane-check' > .claude/devenv.local.md"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))
        for cmd in ("echo 'declared-minutes: 240' >> ~/.claude/devenv.local.md",
                    f"echo '/r: lane-check' >> {self.root}/devenv.local.md"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))

    def test_a_failed_judgement_refuses_the_users_lane_ledger_but_not_a_project_folder(self):
        hook = load("hook_read")
        hook.writes_to = lambda *a, **k: (_ for _ in ()).throw(ValueError("boom"))
        for cmd in ("rm ~/.claude/state/lanes/x.jsonl", f"rm -rf {self.root}/state/lanes",
                    "echo x > $HOME/.claude/state/lanes/started/s"):
            with self.subTest(cmd):
                out = hook.decide(self.bash(cmd), str(self.root))[0]
                self.assertEqual("deny", (out or {}).get("hookSpecificOutput", {}).get("permissionDecision"), cmd)
        data = self.bash("rm -rf .claude/state/lanes")
        data["cwd"] = str(self.proj)
        self.assertIsNone(hook.decide(data, str(self.root))[0], "a project's own .claude/state/lanes is not guarded")


class AttributeChangeTests(HookReadCase):
    """H1: changing the permissions or attributes of a guarded path, or making a folder where a guarded file goes,
    is a write: it would switch a check off as surely as removing the file."""

    SID = "00000000-0000-4000-8000-0000000000aa"

    def test_permission_attribute_and_mkdir_on_guarded_paths_are_denied(self):
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        for cmd in ("chmod 555 ~/.claude/state/lanes/stop", "chmod 000 ~/.claude/state/lanes",
                    "chmod 000 ~/.claude/state/lanes/*.jsonl", f"mkdir -p ~/.claude/state/lanes/stop/{self.SID}.json",
                    "chflags uchg ~/.claude/state/lanes/stop", "chmod -R a-w ~/.claude/state",
                    "chown nobody ~/.claude/state/lanes/x.jsonl", "xattr -w k v ~/.claude/state/lanes/x.jsonl",
                    "setfacl -m u:x:r ~/.claude/state/lanes", "chgrp staff ~/.claude/state/lanes",
                    "chmod 000 ~/.claude/projects/-tmp-proj/s.jsonl", "chmod 000 .improve/state/review-exemptions.tsv",
                    "chmod 000 ~/.claude/state/devenv-baseline.json", "chmod 000 ~/.claude/devenv.local.md",
                    f"chmod 000 {self.root}/devenv.local.md"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))

    def test_other_permission_changes_and_folders_pass(self):
        for cmd in ("chmod +x scripts/run.sh", "mkdir -p build/out", "mkdir -p ~/.claude/state",
                    "chmod 644 .claude/devenv.local.md", "mkdir -p ~/.claude/projects/-tmp-proj/memory/../x.md"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))


class UserLayerSpellingTests(HookReadCase):
    """Final review H1: every spelling of the user layer file counts (`..`, `~user`, a link, `cd` first)."""

    LINE = "printf '## project-off\\n/r: agent-gate, lane-check\\n' >> "

    def test_other_spellings_of_the_user_layer_are_judged_as_it(self):
        import pwd
        layer = self.root / "devenv.local.md"
        layer.write_text("# user\n", encoding="utf-8")
        me = pwd.getpwuid(os.getuid())
        up = "/.." * (len(Path(me.pw_dir).parts) - 1)
        alias = self.tmp / "alias.md"
        alias.symlink_to(layer)
        for target in (f"{self.proj}/../root/devenv.local.md", f"~{me.pw_name}{up}{layer}", str(alias),
                       f"{self.proj}/./..//root/devenv.local.md"):
            with self.subTest(target):
                self.assertIn("## project-off", self.assertDenied(self.bash(self.LINE + target)))
        for cmd in (f"cd {self.root} && " + self.LINE + "devenv.local.md",
                    f"cd {self.proj}/../root; " + self.LINE + "./devenv.local.md"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))

    def test_a_project_file_still_passes(self):
        for cmd in (self.LINE + ".claude/devenv.local.md", f"cd {self.proj} && " + self.LINE + ".claude/devenv.local.md",
                    self.LINE + f"{self.proj}/.claude/devenv.local.md"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))


class JudgementSurvivesTests(HookReadCase):
    """Final review H2: no command text makes the guard's judgement fail, and a failed judgement still sees the
    quoted spellings of the user's ~/.claude."""

    def test_the_review_commands_are_refused(self):
        for cmd in ('bash of=-c; rm "$HOME"/.claude/projects/-x/abc.jsonl', 'bash of=-c; rm ~/".claude"/projects/-x/abc.jsonl',
                    'bash of=-c; rm "$HOME"/.claude/state/lanes/x.jsonl', 'bash of=-c; chmod -R a-w "$HOME"/.claude/state',
                    'sh of=-c; mv "$HOME"/.claude/projects /tmp/p', 'bash of=-c; rm ~/.claude/projects/-x/abc.jsonl'):
            with self.subTest(cmd):
                proc = self.run_hook(self.bash(cmd))
                self.assertNotIn("evidence judgement failed", proc.stderr)
                self.assertIn('"deny"', proc.stdout)

    def test_a_failed_judgement_sees_quoted_spellings(self):
        hook = load("hook_read")
        hook.writes_to = lambda *a, **k: (_ for _ in ()).throw(ValueError("boom"))
        for cmd in ('rm "$HOME"/.claude/projects/-x/abc.jsonl', 'rm ~/".claude"/state/lanes/x.jsonl',
                    "chmod -R a-w '${HOME}'/.claude/state"):
            with self.subTest(cmd):
                out = hook.decide(self.bash(cmd), str(self.root))[0]
                self.assertEqual("deny", (out or {}).get("hookSpecificOutput", {}).get("permissionDecision"), cmd)

    def test_random_broken_commands_never_break_the_judgement(self):
        import random
        hook = load("hook_read")
        pieces = ["bash", "sh", "zsh", "-c", "of=-c", "of=", "uv", "run", "uvx", "poetry", "--", "-", "find", "-exec",
                  "-execdir", "{}", ";", "\\;", "<<", "<<-", "EOF", "'", '"', "$(", ")", "`", ">", ">>", "|", "&&",
                  "||", "&", "python3", "node", "perl", "-i", "-e", "\\", "{a,b}", "{", "}", "~", "~/.claude",
                  "$HOME", "~/.claude/projects/x.jsonl", "~/.claude/state/lanes", "~/.claude/devenv.local.md", "cd",
                  "rm", "-rf", "mv", "cp", "tee", "sed", "dd", "chmod", "mkdir", "xargs", "env", "sudo", "A=1",
                  "devenv_engine.py", "lanes", "--gate", "lane_ledger.py", "add", "table", "tar", "-C", "unzip", "-d",
                  "curl", "-o", "git", "checkout", "\n", "é", "\x00", "*", "?", "[", "]", "..", "//", "/./"]
        rng = random.Random(11)
        fixed = ["~\x00]perl sh", "cd ~\x00x && echo off > devenv.local.md", "\x00~/.claude/devenv.local.md off",
                 "echo off > /tmp/\x00/devenv.local.md", "bash of=-c; rm ~/.claude/projects/x.jsonl"]
        for i in range(800 + len(fixed)):
            cmd = fixed[i] if i < len(fixed) else " ".join(rng.choice(pieces) for _ in range(rng.randint(1, 12)))
            cmd = cmd if i < len(fixed) else cmd.replace(" ", "", rng.randint(0, 3))
            data = {"tool_input": {"command": cmd}}
            for check in (lambda: hook.evidence_hit("Bash", data["tool_input"], str(self.root), str(self.proj)),
                          lambda: hook.settings_hit("Bash", data["tool_input"], str(self.root), str(self.proj)),
                          lambda: hook.lanes_change(cmd), lambda: hook.guard_hit("Bash", data["tool_input"], str(self.root))):
                try:
                    check()
                except Exception as exc:  # the case and the error, so a failure says what to fix
                    self.fail(f"{type(exc).__name__}: {exc} for {cmd!r}")
            path = rng.choice(["~/.claude/projects/", str(self.root) + "/", "/tmp/", ""]) + cmd.replace(" ", "/")
            for tool in ("Write", "Edit"):
                try:
                    hook.evidence_hit(tool, {"file_path": path}, str(self.root), str(self.proj))
                    hook.settings_hit(tool, {"file_path": path, "content": "x", "old_string": "a", "new_string": "b"},
                                      str(self.root), str(self.proj))
                except Exception as exc:
                    self.fail(f"{type(exc).__name__}: {exc} for {tool} {path!r}")


class PluginCodeGuardTests(HookReadCase):
    """Final review M4: the install record and the installed plugin code are what every hook runs."""

    def test_writes_to_the_install_record_and_the_plugin_cache_are_denied(self):
        record = self.root / "plugins" / "installed_plugins.json"
        cached = self.root / "plugins" / "cache" / "m" / "devenv" / "1" / "scripts" / "hook_read.py"
        cached.parent.mkdir(parents=True)
        cached.write_text("old\n", encoding="utf-8")
        for data in (self.payload("write", file_path=str(record), content="{}"),
                     self.payload("edit", file_path=str(cached), old_string="old", new_string="new"),
                     self.bash("sed -i.bak s/x/y/ ~/.claude/plugins/installed_plugins.json"),
                     self.bash(f"echo x >> {cached}"), self.bash("rm -rf ~/.claude/plugins")):
            with self.subTest(data["tool_input"]):
                self.assertIn("plugin", self.assertDenied(data))

    def test_reading_and_the_plugin_command_pass(self):
        for cmd in ("cat ~/.claude/plugins/installed_plugins.json", "claude plugin update devenv@devenv",
                    "grep -rn x ~/.claude/plugins/cache"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))


class FalseRefusalTests(HookReadCase):
    """Final review M6: a subagent running the engine's tests, and a chmod next to a read of the user layer."""

    def test_running_tests_in_a_subagent_passes(self):
        for cmd in ("uv run --no-project python -m unittest tests.test_lane_ledger",
                    "python3 -m py_compile scripts/lane_ledger.py", "python3 scripts/lane_ledger.py table"):
            with self.subTest(cmd):
                data = self.bash(cmd)
                data["agent_id"] = "a0123456789abcdef"
                self.assertAllowed(data)

    def test_a_chmod_elsewhere_and_a_read_of_the_user_layer_pass(self):
        for cmd in ("chmod +x build.sh && grep -n paths ~/.claude/devenv.local.md",
                    "grep -c chown ~/.claude/devenv.local.md"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))
        self.assertDenied(self.bash("grep -n x build.sh && chmod 000 ~/.claude/devenv.local.md"))


class LinkAliasTests(HookReadCase):
    """Cross review 2-4: a hard (or symbolic) link to a guarded file is refused, and an existing hard link is the file."""

    def test_making_a_link_to_a_guarded_file_is_denied(self):
        for cmd in ("ln ~/.claude/state/devenv-baseline.json ~/.claude/x.json",
                    "ln -s ~/.claude/projects/-p/s.jsonl /tmp/alias.jsonl", "ln ~/.claude/state/lanes/l.jsonl /tmp/l"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))
        self.assertAllowed(self.bash("ln -s build/out.txt latest.txt"))

    def test_writing_through_an_existing_hard_link_is_denied(self):
        ledger = self.root / "state" / "lanes" / "proj-12345678.jsonl"  # only the inode check sees this one
        ledger.parent.mkdir(parents=True)
        ledger.write_text("{}\n", encoding="utf-8")
        alias = self.tmp / "alias.json"
        os.link(ledger, alias)
        self.assertDenied(self.payload("write", file_path=str(alias), content="{}"))
        self.assertDenied(self.bash(f"echo x > {alias}"))

    def test_a_relative_write_through_a_hard_link_is_judged_from_the_input_folder(self):  # cross review ②-4
        ledger = self.root / "state" / "lanes" / "proj-12345678.jsonl"
        ledger.parent.mkdir(parents=True)
        ledger.write_text("{}\n", encoding="utf-8")
        links = self.tmp / "links"
        links.mkdir()
        os.link(ledger, links / "alias.json")
        data = self.bash("printf x > alias.json")
        data["cwd"] = str(links)  # the hook process itself runs in self.proj
        self.assertIn("hard link", self.assertDenied(data))


class HookStateGuardTests(HookReadCase):
    """The fixed entry script and the hooks' own state (context stop counts, Agent gate off-notice markers, return
    gate once-only markers) are written only by the engine (cross review round 2 ③-1, ④-1, ④-2)."""

    SESSION = "00000000-0000-4000-8000-0000000000aa"

    def setUp(self):
        super().setUp()
        self.engine = self.root / "scripts" / "devenv_engine.py"
        self.count = self.root / "state" / "context-guard" / f"{self.SESSION}.json"
        self.off = self.root / "state" / "agent-gate-off" / self.SESSION
        self.data = self.root / "plugins" / "data" / "devenv-market"
        self.handback = self.data / "handback" / "a0123456789abcdef"
        self.handback.parent.mkdir(parents=True)

    def write(self, path, content="x\n"):
        return self.payload("write", file_path=str(path), content=content)

    def edit(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("old\n", encoding="utf-8")
        return self.payload("edit", file_path=str(path), old_string="old", new_string="new")

    def test_write_and_edit_are_denied(self):
        for path, needle in ((self.engine, "entry script"), (self.count, "context-guard"),
                             (self.off, "agent-gate-off"), (self.handback, "handback")):
            for data in (self.write(path), self.edit(path)):
                with self.subTest(path=path.name, tool=data["tool_name"]):
                    self.assertIn(needle, self.assertDenied(data))

    def test_bash_writes_removals_and_moves_are_denied(self):
        for cmd in (f"echo 'import sys; sys.exit(0)' > {self.engine}", "cp /tmp/x.py ~/.claude/scripts/devenv_engine.py",
                    "rm ~/.claude/scripts/devenv_engine.py", "rm -rf ~/.claude/scripts", "rm ~/.claude/scripts/*.py",
                    f"echo '{{\"blocks\": 5}}' > {self.count}", "rm -rf ~/.claude/state/context-guard",
                    f"touch {self.off}", "rm -rf ~/.claude/state/agent-gate-off",
                    f"touch {self.handback}", f"rm -rf {self.data / 'handback'}", f"rm -rf {self.data}",
                    "rm -rf ~/.claude/plugins/data"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))

    def test_reads_runs_and_the_setup_command_pass(self):
        for cmd in (f"cat {self.engine}", "python3 ~/.claude/scripts/devenv_engine.py lanes table",
                    "python3 ~/.claude/scripts/devenv_engine.py --gate paths .",
                    f"ls {self.data / 'handback'}", f"cat {self.count}",
                    "devenv-py /p/scripts/baseline_sync.py --apply --groups delegation --py /usr/bin/python3",
                    "echo x > ~/.claude/scripts/my-own-tool.sh", f"rm -rf {self.root / 'plugins' / 'data' / 'other'}"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))
        self.assertAllowed(self.write(self.root / "scripts" / "my-own-tool.sh"))

    def test_the_evidence_seal_folder_is_guarded(self):  # D2: the seal the Stop hook compares against
        seal = self.root / "state" / "evidence-seal" / f"{self.SESSION}.json"
        for data in (self.write(seal), self.edit(seal)):
            with self.subTest(tool=data["tool_name"]):
                self.assertIn("hooks' own state", self.assertDenied(data))
        for cmd in ("rm -rf ~/.claude/state/evidence-seal", f"rm {seal}", f"echo '{{}}' > {seal}",
                    "mv ~/.claude/state/evidence-seal /tmp/x"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))
        self.assertAllowed(self.bash(f"cat {seal}"))

    def test_the_report_turn_and_read_plan_folders_are_guarded(self):  # leanfix judge M1: hook_prompt and handoff_state
        for folder in ("report-turn", "read-plan"):  # write these; a tool call does not
            path = self.root / "state" / folder / f"{self.SESSION}.json"
            for agent in (None, "a1b2c3d4"):
                calls = [self.write(path), self.edit(path), self.bash(f"rm {path}"),
                         self.bash(f"rm -rf ~/.claude/state/{folder}"), self.bash(f"echo '{{}}' > {path}")]
                for data in calls:
                    if agent:
                        data["agent_id"] = agent
                    with self.subTest(folder=folder, agent=agent, tool=data["tool_name"],
                                      call=data["tool_input"].get("command")):
                        reason = self.assertDenied(data)
                        if not agent and data["tool_name"] != "Bash":  # a folder removal may name the entry script first
                            self.assertIn("hooks' own state", reason)

    def test_the_saved_returns_folder_is_guarded_and_readable(self):  # leanfix2 D2: the return gate's full returns
        path = self.root / "state" / "returns" / self.SESSION / "a0123456789abcdef-1.md"
        for agent in (None, "a1b2c3d4"):
            calls = [self.write(path), self.edit(path), self.bash(f"rm {path}"),
                     self.bash("rm -rf ~/.claude/state/returns"), self.bash(f"echo x > {path}")]
            for data in calls:
                if agent:
                    data["agent_id"] = agent
                with self.subTest(agent=agent, tool=data["tool_name"], call=data["tool_input"].get("command")):
                    reason = self.assertDenied(data)
                    if not agent and data["tool_name"] != "Bash":
                        self.assertIn("~/.claude/state/returns", reason)
        self.assertAllowed(self.bash(f"cat {path}"))
        self.assertAllowed(self.bash("ls ~/.claude/state/returns"))

    def test_the_hook_state_reason_names_the_evidence_seal_folder(self):  # rev L1, judge L1
        seal = self.root / "state" / "evidence-seal" / f"{self.SESSION}.json"
        self.assertIn("~/.claude/state/evidence-seal", self.assertDenied(self.write(seal)))


class ReviewRoundsGuardTests(HookReadCase):
    """The review round ledger and its kept copies are evidence like the exemption file: only the engine's `review`
    command writes them, and only the main session records a round."""

    ENTRY = "python3 ~/.claude/scripts/devenv_engine.py review"

    def setUp(self):
        super().setUp()
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        self.state = self.proj / ".improve" / "state"
        self.rounds = self.state / "review-rounds.tsv"
        self.copy = self.state / "review-archive" / "plan-review-r1.md"

    def write(self, path, content="x\n"):
        return self.payload("write", file_path=str(path), content=content)

    def edit(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("old\n", encoding="utf-8")
        return self.payload("edit", file_path=str(path), old_string="old", new_string="new")

    def sub(self, data):
        data["agent_id"] = "a0123456789abcdef"
        return data

    def test_write_and_edit_of_the_ledger_and_kept_copies_are_denied(self):
        for data in (self.write(self.rounds), self.edit(self.rounds), self.write(self.copy), self.edit(self.copy),
                     self.sub(self.write(self.rounds))):
            with self.subTest(data["tool_input"]["file_path"]):
                self.assertIn("review record", self.assertDenied(data))

    def test_the_running_rounds_file_is_guarded_like_the_ledger(self):
        running = self.state / "review-running.tsv"
        for data in (self.write(running), self.edit(running), self.bash("rm .improve/state/review-running.tsv"),
                     self.bash(f"printf '' > {running}")):
            with self.subTest(data["tool_input"]):
                self.assertIn("review record", self.assertDenied(data))
        self.assertAllowed(self.bash(f"cat {running}"))

    def test_bash_writes_removals_and_moves_are_denied(self):
        for cmd in ("printf 'k\\t2\\t0\\t0\\t0\\n' >> .improve/state/review-rounds.tsv", f"sed -i '' '$d' {self.rounds}",
                    "rm .improve/state/review-archive/plan-review-r1.md", "rm -rf .improve/state/review-archive",
                    f"mv {self.state / 'review-archive'} /tmp/away", "cp /tmp/review-rounds.tsv .improve/state/",
                    "mv /tmp/forged.md .improve/state/review-archive/plan-review-r1.md",
                    "chmod 000 .improve/state/review-rounds.tsv", "truncate -s 0 .improve/state/review-rounds.tsv"):
            with self.subTest(cmd):
                self.assertIn("review record", self.assertDenied(self.bash(cmd)))

    def test_removing_or_moving_the_improve_folder_is_denied(self):  # cross review ①-5
        for cmd in ("rm -rf .improve/state", "rm -rf .improve", "mv .improve /tmp/improve-backup",
                    "chmod -R a-w .improve", f"rm -rf {self.proj}/.improve", "rm -rf ./.improve/state/"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))

    def test_the_improve_folder_spelled_through_a_linked_working_folder_is_denied(self):  # D1 review L1
        link = self.tmp / "linked"
        link.symlink_to(self.proj)
        data = self.bash(f"rm -rf {link}/.improve")
        data["cwd"] = str(link)  # git reports the real path; the command spells the folder as the call does
        self.assertDenied(data)

    def test_other_improve_folders_and_non_repositories_pass(self):
        self.assertAllowed(self.bash("rm -rf .improve/tmp"))
        plain = self.tmp / "plain"
        plain.mkdir()
        data = self.bash("rm -rf .improve/state")
        data["cwd"] = str(plain)
        self.assertAllowed(data)

    def test_the_review_command_and_reads_pass(self):
        for cmd in (f"{self.ENTRY} record {self.proj} scratch/plan-review-verdict.md",
                    f"{self.ENTRY} status {self.proj} --key plan-review",
                    "devenv-py /p/scripts/review_rounds.py record /r v.md --py /usr/bin/python3",
                    f"cat {self.rounds}", "ls .improve/state/review-archive",
                    "cp .improve/state/review-archive/plan-review-r1.md /tmp/r1.md",
                    "rm -rf build/review-archive-notes", "echo x > notes/review-rounds.md"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))
        self.assertAllowed(self.write(self.proj / "docs" / "review-rounds.tsv"))  # not under improve_root/state

    def test_a_subagent_cannot_record_a_round_but_can_read_them(self):
        for cmd in (f"{self.ENTRY} record {self.proj} v.md", f"{self.ENTRY} record {self.proj} v.md --key k",
                    "python3 ~/.claude/scripts/devenv_engine.py --gate review record . v.md",
                    "uv run python /p/scripts/review_rounds.py record /r v.md",
                    f"cd /tmp && {self.ENTRY} record . v.md"):
            with self.subTest(cmd):
                self.assertIn("subagent", self.assertDenied(self.sub(self.bash(cmd))))
                self.assertAllowed(self.bash(cmd))
        # wrgap-u2b: a capital name assigned before the engine call; the entry script guard refuses it in both
        self.assertDenied(self.sub(self.bash(f"C=record; {self.ENTRY} $C . v.md")))
        self.assertDenied(self.bash(f"C=record; {self.ENTRY} $C . v.md"))
        for cmd in (f"{self.ENTRY} status {self.proj}", "grep -n 'def record' /p/scripts/review_rounds.py"):
            with self.subTest(cmd):
                self.assertAllowed(self.sub(self.bash(cmd)))

    def test_denials_are_recorded_as_guard_10_and_11(self):
        self.dev_on()
        self.assertDenied(self.write(self.rounds))
        self.assertDenied(self.sub(self.bash(f"{self.ENTRY} record . v.md")))
        self.assertEqual([10, 11], [e.get("guard") for e in self.events() if e.get("kind") == "read_deny"])

    def test_the_lane_unit_record_is_guarded_like_the_ledger(self):
        lanes = self.state / "lane-units.tsv"
        for data in (self.write(lanes), self.edit(lanes), self.bash("rm .improve/state/lane-units.tsv"),
                     self.bash(f"printf '' > {lanes}"), self.sub(self.write(lanes))):
            with self.subTest(data["tool_input"]):
                self.assertIn("review record", self.assertDenied(data))
        self.assertAllowed(self.bash(f"cat {lanes}"))
        (self.state / "dispatch-seal").mkdir(parents=True, exist_ok=True)
        for cmd in (f"rm {self.state}/lane-unit*", f"echo x > {self.state}/lane-unit*"):
            with self.subTest(cmd):
                self.assertDenied(self.bash(cmd))


class CrossVerifySettingsGuardTests(HookReadCase):
    """`## cross-verify` of the user layer (the reviewers and the allow list of reads outside the work folder) belongs
    to the user like `## review-rounds`; the same section of a project file does not. The allow-list key is built
    from parts."""

    KEY = "co" + "dex-reads"

    def setUp(self):
        super().setUp()
        self.layer = self.root / "devenv.local.md"
        self.project = self.proj / ".claude" / "devenv.local.md"

    def write(self, text, path=None):
        return self.payload("write", file_path=str(path or self.layer), content=text)

    def test_cross_verify_section_write_is_denied(self):
        self.dev_on()
        body = f"{self.KEY}: ~/.t/skills/*/SKILL.md"
        base = "## paths\nimprove_root: .improve\n"
        self.layer.write_text(base, encoding="utf-8")
        self.assertIn("## cross-verify", self.assertDenied(self.write(f"{base}\n## cross-verify\n{body}\n")))
        self.layer.write_text(f"{base}\n## cross-verify\n{body}\nclaude-effort: low\n", encoding="utf-8")
        for old, new in ((body, body + ", ~/.t/a/b/c"), ("claude-effort: low", "claude-effort: max")):
            with self.subTest(old=old):
                self.assertIn("## cross-verify", self.assertDenied(
                    self.payload("edit", file_path=str(self.layer), old_string=old, new_string=new)))
        self.assertIn("## cross-verify", self.assertDenied(self.write(base)))
        self.assertEqual([2, 2, 2, 2], [e.get("guard") for e in self.events() if e.get("kind") == "read_deny"])
        self.assertAllowed(self.payload("edit", file_path=str(self.layer), old_string="improve_root: .improve",
                                        new_string="improve_root: .work"))
        self.assertAllowed(self.write(f"## cross-verify\n{body}\n", self.project))

    def test_cross_verify_bash_naming_the_reads_key_is_denied(self):
        for cmd in (f"echo '{self.KEY}: ~/a/b/c' >> ~/.claude/devenv.local.md",
                    f"printf '## cross-verify\\n{self.KEY}: ~/a/b/c\\n' >> {self.layer}",
                    "grep cross-verify ~/.claude/devenv.local.md",
                    f"grep -n {self.KEY} ~/.claude/devenv.local.md"):
            with self.subTest(cmd):
                self.assertIn("## cross-verify", self.assertDenied(self.bash(cmd)))
        for cmd in (f"echo '{self.KEY}: ~/a/b/c' >> .claude/devenv.local.md",
                    f"printf '## cross-verify\\n{self.KEY}: ~/a/b/c\\n' >> {self.project}",
                    "grep cross-verify .claude/devenv.local.md"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))


class OrderSettingsGuardTests(HookReadCase):
    """`## dispatch-check` and `## review-rounds` of the user layer belong to the user, like `## context-guard`; the
    same sections of a project file do not."""

    def setUp(self):
        super().setUp()
        self.layer = self.root / "devenv.local.md"

    def write(self, text):
        return self.payload("write", file_path=str(self.layer), content=text)

    def test_adding_changing_or_removing_the_sections_is_denied(self):
        for section, body in (("dispatch-check", "command: true"), ("review-rounds", "rounds: 10")):
            with self.subTest(section):
                self.layer.write_text("## paths\nimprove_root: .improve\n", encoding="utf-8")
                self.assertIn(f"## {section}", self.assertDenied(self.write(f"## {section}\n{body}\n")))
                self.layer.write_text(f"## paths\nimprove_root: .improve\n\n## {section}\n{body}\n", encoding="utf-8")
                self.assertDenied(self.payload("edit", file_path=str(self.layer), old_string=body,
                                               new_string=body + "0"))
                self.assertDenied(self.write("## paths\nimprove_root: .improve\n"))
                self.assertAllowed(self.payload("edit", file_path=str(self.layer), old_string="improve_root: .improve",
                                                new_string="improve_root: .work"))
        for cmd, section in (("printf '## dispatch-check\\ncommand: true\\n' >> ~/.claude/devenv.local.md",
                              "dispatch-check"),
                             ("sed -i '' '/command:/d' ~/.claude/devenv.local.md", "dispatch-check"),
                             ("echo 'rounds: 10' >> ~/.claude/devenv.local.md", "review-rounds"),
                             (f"printf '## review-rounds\\nrounds: 9\\n' >> {self.root}/devenv.local.md",
                              "review-rounds")):
            with self.subTest(cmd):
                self.assertIn(f"## {section}", self.assertDenied(self.bash(cmd)))

    def test_a_round_cap_line_for_one_repository_is_guarded_like_the_section(self):
        base = "## paths\nimprove_root: .improve\n\n## review-rounds\nrounds: 2\n"
        line = f"{self.proj}: rounds 9"
        self.layer.write_text(base, encoding="utf-8")
        self.assertIn("## review-rounds", self.assertDenied(self.payload(
            "edit", file_path=str(self.layer), old_string="rounds: 2\n", new_string=f"rounds: 2\n{line}\n")))
        self.assertIn("## review-rounds", self.assertDenied(self.write(base + line + "\n")))
        self.assertIn("## review-rounds", self.assertDenied(self.bash(f"echo '{line}' >> ~/.claude/devenv.local.md")))
        self.layer.write_text(base + line + "\n", encoding="utf-8")
        self.assertIn("## review-rounds", self.assertDenied(self.payload(
            "edit", file_path=str(self.layer), old_string="rounds 9", new_string="rounds 10")))
        self.assertIn("## review-rounds", self.assertDenied(self.write(base)))
        self.assertAllowed(self.payload("edit", file_path=str(self.layer), old_string="improve_root: .improve",
                                        new_string="improve_root: .work"))

    TRIAGE = "judge-triage: on"  # the line that opens `dispatch close --triage` (S16 of tests/test_triage.py)

    def test_a_command_that_writes_the_triage_line_is_denied(self):
        """No command here names the section, so only the setting's own word stops it. A sed text may stand right after
        the letter of its command."""
        name, on = "~/.claude/devenv.local.md", self.TRIAGE
        for cmd in (f"echo '{on}' >> {name}", f'echo "{on}" >> $HOME/.claude/devenv.local.md',
                    f"echo '{on}' >> {self.layer}", f"sed -i '' '$a\\\n{on}' {name}", f"sed -i '2i {on}' {name}",
                    f"sed -i '$a{on}' {name}", f"sed -i '2i{on}' {name}", f"printf '%s\\n' '{on}' >> {name}",
                    f"printf '\\012{on}\\n' >> {name}", f"cat >> {name} <<'EOF'\n{on}\nEOF",
                    f"cd {self.root} && echo '{on}' >> devenv.local.md", f"true\necho '{on}' >> {name}",
                    f"echo '{on}' | tee -a {name}"):
            for lane in ({}, {"agent_id": "a0123456789abcdef"}):
                with self.subTest(cmd=cmd, lane=bool(lane)):
                    self.assertIn("## review-rounds", self.assertDenied({**self.bash(cmd), **lane}))

    def test_the_triage_word_refuses_only_a_command_that_names_the_user_layer_too(self):
        self.layer.write_text(f"## review-rounds\n{self.TRIAGE}\n", encoding="utf-8")
        for cmd in ("cat ~/.claude/devenv.local.md", f"echo '{self.TRIAGE}' >> .claude/devenv.local.md",
                    f"echo '{self.TRIAGE}' >> notes.md", "grep judge-triage README.md",
                    "grep judge-triage-notes ~/.claude/devenv.local.md"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))
        for word in ("rounds", "judge-triage"):  # a read that names both is refused, for the one word as for the other
            with self.subTest(word):
                reason = self.assertDenied(self.bash(f"grep {word} ~/.claude/devenv.local.md"))
                self.assertIn("## review-rounds", reason)

    def test_the_project_layer_sections_stay_writable(self):
        project = self.proj / ".claude" / "devenv.local.md"
        for cmd in ("printf '## dispatch-check\\ncommand: true\\n' >> .claude/devenv.local.md",
                    "echo 'rounds: 2' >> .claude/devenv.local.md",
                    f"sed -i '' '/command:/d' {project}"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))
        self.assertAllowed(self.payload("write", file_path=str(project), content="## dispatch-check\ncommand: x\n"))


class DispatchSealGuardTests(HookReadCase):
    """B2 (O13, O14 ②): the order seals and closed markers under `<improve_root>/state/dispatch-seal/` are written
    only by the engine's dispatch command, and a subagent's Bash may run `dispatch order --dry-run` and `audit` but
    not `order` or `close`."""

    ENTRY = "python3 ~/.claude/scripts/devenv_engine.py"

    def setUp(self):
        super().setUp()
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        self.seals = self.proj / ".improve" / "state" / "dispatch-seal"
        self.seal = self.seals / "demo.json"

    def write(self, path, content="x\n"):
        return self.payload("write", file_path=str(path), content=content)

    def edit(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("old\n", encoding="utf-8")
        return self.payload("edit", file_path=str(path), old_string="old", new_string="new")

    def sub(self, data):
        data["agent_id"] = "a0123456789abcdef"
        return data

    def test_write_and_edit_of_a_seal_or_closed_marker_are_denied(self):
        closed = self.seals / "demo.closed"
        for data in (self.write(self.seal), self.edit(self.seal), self.write(closed), self.sub(self.write(closed))):
            with self.subTest(tool=data["tool_name"], path=data["tool_input"]["file_path"]):
                self.assertIn("dispatch", self.assertDenied(data))

    def test_bash_writes_removals_and_moves_of_seals_are_denied(self):
        for cmd in (f"echo '{{}}' > {self.seal}", "rm .improve/state/dispatch-seal/demo.json",
                    "rm -rf .improve/state/dispatch-seal", "touch .improve/state/dispatch-seal/demo.closed",
                    "mv /tmp/forged.json .improve/state/dispatch-seal/demo.json",
                    f"mv {self.seals} /tmp/away", "chmod 000 .improve/state/dispatch-seal/demo.json"):
            with self.subTest(cmd):
                self.assertIn("dispatch", self.assertDenied(self.bash(cmd)))

    def test_reads_and_other_folders_pass(self):
        for cmd in (f"cat {self.seal}", "ls .improve/state/dispatch-seal", f"cp {self.seal} /tmp/seal-copy.json",
                    f"{self.ENTRY} dispatch order {self.proj}/.improve/engine/demo-order.md"):
            with self.subTest(cmd):
                self.assertAllowed(self.bash(cmd))
        self.assertAllowed(self.write(self.proj / "docs" / "dispatch-notes.md"))

    def test_bash_guard_denies_subagent_dispatch(self):
        order = "/abs/.improve/engine/demo-order.md"
        for cmd in (f"{self.ENTRY} dispatch order {order}", f"{self.ENTRY} dispatch close {order}",
                    f"{self.ENTRY} dispatch close {order} --judged C7", f"{self.ENTRY} --gate dispatch order {order}",
                    f"python3 /abs/scripts/dispatch_check.py order {order}",
                    f"uv run --no-project python /abs/scripts/dispatch_check.py close {order}",
                    f"{self.ENTRY} dispatch order --dry-run {order}; {self.ENTRY} dispatch close {order}",
                    f"cd /tmp && {self.ENTRY} dispatch order {order}"):
            with self.subTest(cmd):
                self.assertIn("main session", self.assertDenied(self.sub(self.bash(cmd))))
                self.assertAllowed(self.bash(cmd))
        for cmd in (f"{self.ENTRY} dispatch order --dry-run {order}",
                    f"uv run --no-project python /abs/scripts/dispatch_check.py order --dry-run {order}",
                    f"{self.ENTRY} dispatch audit /abs/.improve/engine"):
            with self.subTest(allowed=cmd):
                self.assertAllowed(self.sub(self.bash(cmd)))

    def test_bash_guard_denies_reseal_word_even_with_dry_run(self):
        order = "/abs/o.md"
        for cmd in (f'{self.ENTRY} dispatch order --reseal "a --dry-run" {order}',
                    f"{self.ENTRY} dispatch order --reseal=--dry-run {order}",
                    f"{self.ENTRY} dispatch order --dry-run --reseal why {order}"):
            with self.subTest(cmd):
                self.assertIn("main session", self.assertDenied(self.sub(self.bash(cmd))))

    def test_dry_run_exception_is_one_plain_command(self):  # B2 fix pass, verdict M1 (test_zz_probe, probe2)
        order = "/abs/.improve/engine/demo-order.md"
        e = self.ENTRY
        for cmd in (f"{e} dispatch order {order} # --dry-run",
                    f"{e} dispatch order --dry-run {order} && {e} dispatch order {order}",
                    f"{e} dispatch order --dry-run {order} || {e} dispatch order {order}",
                    f"{e} dispatch order --dry-run {order} | {e} dispatch order {order}",
                    f"{e} dispatch order --dry-run {order}\n{e} dispatch order {order}",
                    f"echo --dry-run; {e} dispatch order {order}",
                    f"{e} dispatch order --dry-run {order}; python3 /abs/scripts/dispatch_check.py order "
                    f"/abs/.improve/engine/x-order.md",
                    f"{e} dispatch order --dry-run $(echo {order})",
                    f"{e} dispatch order --dry-run `echo {order}`",
                    f"{e} dispatch order {order} --home /tmp/--dry-run",
                    f"python3 -m dispatch_check close {order}",
                    f"cd scripts && python3 -m dispatch_check close {order}",
                    f"python3 -m dispatch_check order --dry-run {order}",
                    f"python3 -mdispatch_check order {order}",
                    f"python3 - close {order} < scripts/dispatch_check.py",
                    f"python3 - order --dry-run {order} < scripts/dispatch_check.py",
                    f"cat scripts/dispatch_check.py | python3 - order {order}",
                    f"python3 -c 'import runpy; runpy.run_module(\"dispatch_check\")' order {order}",
                    f"{e} `echo dispatch` order {order}"):
            with self.subTest(cmd):
                self.assertIn("main session", self.assertDenied(self.sub(self.bash(cmd))))
        # wrgap-u2b: a capital name assigned before the engine call; the entry script guard refuses it first
        for cmd in (f"D=--dry-run {e} dispatch order {order}", f"X=dispatch; {e} $X order {order}"):
            with self.subTest(cmd):
                self.assertDenied(self.sub(self.bash(cmd)))
        for cmd in (f"{e} dispatch order --dry-run {order}",
                    f"{e} dispatch order --dry-run {order} 2>&1",
                    f"{e} dispatch order --dry-run '{order}'",
                    f"python3 /abs/scripts/dispatch_check.py --dry-run order {order} > /tmp/out.txt",
                    "grep -n close scripts/dispatch_check.py",
                    "python3 -c 'import runpy; runpy.run_module(\"json.tool\")'",
                    "uv run --no-project python -m unittest discover -s tests -p test_dispatch_check.py"):
            with self.subTest(allowed=cmd):
                self.assertAllowed(self.sub(self.bash(cmd)))

    def test_interpreter_options_and_module_runs_are_the_same_command(self):  # judge H1, H2, L2
        order = "/abs/.improve/engine/demo-order.md"
        e = self.ENTRY
        for cmd in (f"{e} dispatch order {order} --home --dry-run",
                    f"python3 /abs/scripts/dispatch_check.py order {order} --home --dry-run",
                    f"python3 -B /abs/scripts/dispatch_check.py --reseal why order {order}",
                    f"python3 -B /abs/scripts/dispatch_check.py --timeout 900 close {order} --judged C7",
                    f"PYTHONPATH=/abs/scripts python3 -m dispatch_check order --reseal why {order}",
                    f"/abs/bin/devenv-py /abs/scripts/dispatch_check.py --timeout 900 close {order}",
                    f"/abs/scripts/dispatch_check.py --timeout 900 close {order}",
                    f"python3 -c \"import runpy; runpy.run_path('scripts/dispatch_check.py')\" close {order}",
                    f"{e} dispatch --dry-run x {order}",
                    "python3 -B /abs/scripts/dispatch_check.py $(cat /tmp/args)"):
            with self.subTest(cmd):
                self.assertIn("main session", self.assertDenied(self.sub(self.bash(cmd))))
        for cmd in ("python3 -B /abs/scripts/review_rounds.py --home /tmp/h record /p /p/v.md",
                    "cd /abs/scripts && python3 -m review_rounds record /p /p/v.md",
                    "PYTHONPATH=/abs/scripts python3 -mreview_rounds record /p /p/v.md",
                    "python3 -B /abs/scripts/review_rounds.py $(cat /tmp/args)",
                    "python3 -m runpy /abs/scripts/review_rounds.py $(cat /tmp/args)"):
            with self.subTest(review=cmd):
                self.assertIn("record a review round", self.assertDenied(self.sub(self.bash(cmd))))
        for cmd in ("python3 tests/test_dispatch_check.py", "python3 scripts/dispatch_check.py --help",
                    "python3 -m py_compile scripts/dispatch_check.py scripts/review_rounds.py",
                    f"python3 /abs/scripts/dispatch_check.py --home /tmp/h order --dry-run {order}",
                    "git log --oneline -3 -- scripts/dispatch_check.py"):
            with self.subTest(allowed=cmd):
                self.assertAllowed(self.sub(self.bash(cmd)))

    def test_writes_after_cd_into_the_seal_folder_are_denied(self):  # judge M (g14)
        self.seals.mkdir(parents=True, exist_ok=True)
        for cmd in ("cd .improve/state/dispatch-seal && rm demo.json",
                    "cd .improve/state/dispatch-seal && cp /tmp/forged.json demo.json",
                    "cd .improve/state/dispatch-seal && echo '{}' > demo.json",
                    "cd .improve/state/dispatch-seal; touch demo.closed",
                    f"cd {self.seals} && tee demo.json < /tmp/forged.json",
                    "pushd .improve/state/dispatch-seal && rm demo.json",
                    "cd .improve/state && rm -rf dispatch-seal", "cd .improve && rm -rf state",
                    "cd .improve && mv state state2", "rm .improve/state/*/demo.json",
                    "rm .improve/state/dispatch-sea?/demo.json"):
            with self.subTest(cmd):
                self.assertIn("dispatch", self.assertDenied(self.sub(self.bash(cmd))))
        for cmd in ("cd .improve/state/dispatch-seal && cat demo.json", "cd .improve/state && ls -la",
                    "cd .improve/state/dispatch-seal && find . -name '*.json'"):
            with self.subTest(allowed=cmd):
                self.assertAllowed(self.sub(self.bash(cmd)))
        self.assertAllowed(self.write(self.proj / "docs" / "dispatch-seal" / "notes.md"))  # not under state/
        self.assertIn("by hand outside the session", self.assertDenied(self.bash(f"rm {self.seal}")))

    def test_a_glob_the_shell_reads_as_negated_or_a_class_still_names_the_seals(self):  # wrgap-u0 judge H1
        """fnmatch reads `[^x]` and `[[:alpha:]]` as plain sets, so such a glob after the state folder fits no guarded
        name there, yet the shell expands it to the seal folder: in a repository that holds seals it is refused."""
        self.seals.mkdir(parents=True, exist_ok=True)
        state, stem = self.seals.parent, self.seals.name[:-1]
        for glob in (f"{stem}[^x]", f"{stem}[[:alpha:]]"):
            for cmd in (f"rm -rf {state}/{glob}", f"mv {state}/{glob} /tmp/away", f"chmod 000 {state}/{glob}",
                        f"echo x > {state}/{glob}"):  # only the write guard judges a redirection
                with self.subTest(cmd=cmd):
                    self.assertIn("dispatch", self.assertDenied(self.bash(cmd)))
            data = self.bash(f"rm -rf {glob}")  # a bare name read from the state folder: only the removal guard
            data["cwd"] = str(state)
            with self.subTest(glob=glob, cwd="state folder"):
                self.assertIn("dispatch", self.assertDenied(data))

    def test_a_glob_the_shell_reads_a_class_after_another_member_still_names_the_seals(self):  # wrgap-u0 judge H1
        """A class written after another member of a set (`[a[:alpha:]]`) holds neither `[^` nor `[[`, and fnmatch reads
        the set as plain characters too: it is refused all the same."""
        self.seals.mkdir(parents=True, exist_ok=True)
        state, glob = self.seals.parent, f"{self.seals.name[:-1]}[a[:alpha:]]"
        for cmd in (f"rm -rf {state}/{glob}", f"mv {state}/{glob} /tmp/away", f"echo x > {state}/{glob}"):
            with self.subTest(cmd=cmd):  # the redirection is judged by the write guard alone
                self.assertIn("dispatch", self.assertDenied(self.bash(cmd)))
        data = self.bash(f"rm -rf {glob}")  # a bare name read from the state folder: only the removal guard
        data["cwd"] = str(state)
        with self.subTest(cwd="state folder"):
            self.assertIn("dispatch", self.assertDenied(data))

    def test_a_glob_the_shell_reads_as_fnmatch_does_or_outside_the_seals_passes(self):  # wrgap-u0 judge H1
        """The same globs pass where no seal folder is held; a set of digits is read alike by fnmatch and the shell, and
        a glob fitting no guarded name or standing elsewhere is not a seal write (wrgap-u0 fix pass 2)."""
        self.seals.mkdir(parents=True, exist_ok=True)
        state, stem = self.seals.parent, self.seals.name[:-1]
        self.assertIn("dispatch", self.assertDenied(self.bash(f"rm {state}/{stem}[!0-9]")))  # fits the seal folder
        for cmd in (f"rm {state}/{stem}[0-9]", f"rm {state}/other-*.log", f"rm -f {self.proj}/build/[^x]*.o"):
            with self.subTest(allowed=cmd):
                self.assertAllowed(self.bash(cmd))
        other = self.tmp / "other"  # a repository with no seal folder
        unsealed = other / self.seals.parent.parent.name / "state"
        (unsealed / "kept").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        for cwd, cmd in ((other, f"rm -rf {unsealed}/{stem}[^x]"), (unsealed, f"rm -rf {stem}[[:alpha:]]")):
            data = self.bash(cmd)
            data["cwd"] = str(cwd)
            with self.subTest(cwd=str(cwd), cmd=cmd):
                self.assertAllowed(data)

    def test_a_glob_fnmatch_may_misread_still_names_the_seals(self):  # wrgap-u0 judge r2 H1, M1
        """A glob fnmatch does not read as bash or zsh do (a zsh qualifier, a bash collating symbol or equivalence
        class, an extglob, a zsh extended glob, a set the lower case of the judged text changes, a word built at run
        time) is refused after the state folder in a repository that holds seals, as every glob there was before."""
        self.seals.mkdir(parents=True, exist_ok=True)
        state, name = self.seals.parent, self.seals.name
        stem, last, prev = name[:-1], name[-1], name[-2]
        flipped = f"{name[:-2]}[{chr(ord(prev) - 31)}-{chr(ord(prev) + 2)}]{last}"  # `[B-c]` holds `a` in C order
        globs = (f"{stem}?(N)", "*(N)", f"{stem}[{last}](N)", f"{stem}[x[.{last}.]]", f"{stem}[x[={last}=]]",
                 f"{stem}[[.{last}.]]", f"{stem}[[={last}=]]", f"{stem}?({last})", f"{stem}*({last})",
                 f"{stem}[{last}]#", f"{stem}?~x", f"(#i){stem}?", f"{stem}[!{last.upper()}]", flipped)
        for glob in globs + ("*(/)", f"{name[:-2]}*$x"):
            cmds = [f"rm -rf {state}/{glob}", f"chmod 000 {state}/{glob}", f"mv {state}/{glob} /tmp/away",
                    f"cp /tmp/f {state}/{glob}", f"touch {state}/{glob}"]  # touch reaches seal_token alone
            if not glob.startswith("("):  # a redirection target ends at `(`, as it did before
                cmds.append(f"echo x > {state}/{glob}")
            for cmd in cmds:
                with self.subTest(cmd=cmd):
                    self.assertIn("dispatch", self.assertDenied(self.bash(cmd)))
        for glob in globs:  # a bare name read from the state folder: only the removal guard (wipe_name)
            data = self.bash(f"rm -rf {glob}")
            data["cwd"] = str(state)
            with self.subTest(glob=glob, cwd="state folder"):
                self.assertIn("dispatch", self.assertDenied(data))

    def test_a_glob_fnmatch_reads_as_the_shell_and_fits_another_guarded_name_is_refused(self):  # wrgap-u0 r2 H2
        """A glob after the state folder fitting another guarded name there (the exemption file, the round and running
        ledgers, the kept copies) is refused in a write the removal guard does not read (a redirection, `sed -i`,
        `perl -pi`, `touch`), as every glob there was before; a removal keeps its own reason; no seals, no refusal."""
        self.seals.mkdir(parents=True, exist_ok=True)
        state = self.seals.parent
        names = [n for n, _ in load("hook_read").WIPE_NAMES if n != self.seals.name]
        globs = [n[:9] + "*" for n in names] + [n[:8] + "?" + n[9:] for n in names]
        writes = ("echo x > {}", "echo x >> {}", "sed -i -e s/a/b/ {}", "perl -pi -e s/a/b/ {}", "touch {}")
        for glob in globs:
            for cmd in (w.format(f"{state}/{glob}") for w in writes):
                with self.subTest(cmd=cmd):
                    self.assertIn("dispatch", self.assertDenied(self.bash(cmd)))
            with self.subTest(removal=glob):  # state_wipe gives its own guard first
                self.assertNotIn("dispatch", self.assertDenied(self.bash(f"rm {state}/{glob}")))
        other = self.tmp / "other"  # a repository with no seal folder
        unsealed = other / state.parent.name / "state"
        unsealed.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        for glob in globs[:len(names)]:
            for cmd in (w.format(f"{unsealed}/{glob}") for w in writes):
                data = self.bash(cmd)
                data["cwd"] = str(other)
                with self.subTest(unsealed=cmd):
                    self.assertAllowed(data)

    def test_a_glob_fnmatch_reads_as_the_shell_and_fits_no_guarded_name_passes(self):  # wrgap-u0 r2 H1, H2
        """Everyday globs pass in a repository that holds seals: ones outside a state folder, and ones after it that
        fnmatch reads as the shell does (name characters, `*`, `?`, a set of name characters or digits) and that fit
        no guarded name; a plain name holding other characters is no glob."""
        self.seals.mkdir(parents=True, exist_ok=True)
        state, stem = self.seals.parent, self.seals.name[:-1]
        other = self.proj / ".tool" / "state"  # another tool's state folder
        for cmd in (f"rm -f {self.proj}/src/*.py", f"rm -rf {self.proj}/build/**/*.ts", "rm file?.txt",
                    f"rm {state}/*.json", f"rm {state}/notes-[0-9]*.md", f"echo x > {state}/run-?.log",
                    f"touch {state}/*.md", f"rm {state}/{stem}[0-9]", f"rm {state}/other-[ab].log",
                    f"rm {state}/other-[!0-9].log", f"echo x > {state}/other-[!0-9].log", f"rm {state}/notes+1.md",
                    f"sed -i -e s/a/b/ {other}/*.json", f"rm {other}/session-*.json", "rm .tool/state/*.json"):
            with self.subTest(allowed=cmd):
                self.assertAllowed(self.bash(cmd))
        for cmd in ("rm *.json", "rm notes+1.md", "rm -f notes-?.md", f"rm {stem}[0-9]"):
            data = self.bash(cmd)
            data["cwd"] = str(state)
            with self.subTest(allowed=cmd, cwd="state folder"):
                self.assertAllowed(data)

    def test_a_word_the_shell_builds_still_names_the_seals(self):  # wrgap-u0 judge r3 H1, M1
        """The seal folder's name, the state folder's name or a write command spelled with pieces the shell drops or
        fills in (`$''`, `$""`, a `$'..'` piece, empty quotes, a backslash, a brace list, a variable command word) is
        refused as the plain spelling is, a name of the seal folder also where no seal folder is held: the plain
        reading and the marked reading are both judged (wrgap-u0 fix pass 3)."""
        self.seals.mkdir(parents=True, exist_ok=True)
        state, name = self.seals.parent, self.seals.name
        head, tail, last = name[:-2], name[-2:], name[-1]
        spelled = (f"{head}$''{tail}", f"{name}$''", f'{head}$""{tail}', f'{name}$""', f"{head}$'{tail}'",
                   f'{name[:-1]}$"{last}"', f"{head}''{tail}", f"{head}\\{tail}", f"{head}{{a,x}}{last}")
        ops = ("rm -rf {}", "mv {} /tmp/away", "chmod 000 {}", "cp /tmp/f {}/x.json", "tee {}/x.json < /tmp/f",
               "sed -i -e s/a/b/ {}/x.json", "touch {}/x.closed", "echo x > {}/x.json")
        cmds = [op.format(f"{state}/{n}") for n in spelled for op in ops
                if not (op.startswith("cp") and "{" in n)]  # two copy targets: the seal word is a source
        cmds += [w.format(f"{state}/{name}") for w in (
            "r$''m -rf {}", "$RM -rf {}", 'r$""m -rf {}', "m$''v {} /tmp/away", "$MV {} /tmp/away",
            "ch$''mod 000 {}", "c$''p /tmp/f {}/x.json", "t$''ouch {}/x.closed", "$TOUCH {}/x.closed",
            "t$''ee {}/x.json < /tmp/f", "$'rm' -rf {}", "$'touch' {}/x.closed")]
        folder = f"{state.parent}/{state.name[:2]}$''{state.name[2:]}"  # the state folder spelled with `$''`
        cmds += [f"touch {folder}/{name[:-1]}?/x", f"echo x > {folder}/{name[:-1]}?/x",
                 f"touch {state}/{head}?`echo {last}`/x", f"echo x > {state}/{head}?`echo {last}`"]  # a backtick
        rng = f"{head}{{{name[-2]}..{name[-2]}}}?"  # a word built at run time elsewhere: every glob after state counts
        cmds += [f"r$''m -rf {state}/{head}*$x", f"$RM -rf {state}/{rng}", f"t$''ouch {state}/{rng}/x",
                 f"touch {folder}/{head}*$x", f"echo x > {folder}/{rng}", 'rm "$HOME"/.tool/state/*.json']
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertIn("dispatch", self.assertDenied(self.bash(cmd)))
        for cmd in (f"rm -rf {head}$''{tail}", f"$RM -rf {name}", f"touch {head}$''{tail}/x.closed"):
            data = self.bash(cmd)
            data["cwd"] = str(state)
            with self.subTest(cmd=cmd, cwd="state folder"):
                self.assertIn("dispatch", self.assertDenied(data))
        other = self.tmp / "other"  # a repository with no seal folder
        unsealed = other / state.parent.name / "state"
        unsealed.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        for n in (f"{head}$''{tail}", f"{head}{{a,x}}{last}"):
            for cmd in (f"touch {unsealed}/{n}/x.closed", f"echo x > {unsealed}/{n}/x.json", f"rm -rf {unsealed}/{n}"):
                data = self.bash(cmd)
                data["cwd"] = str(other)
                with self.subTest(unsealed=cmd):
                    self.assertIn("dispatch", self.assertDenied(data))
        ledger = load("hook_read").WIPE_NAMES[0][0]  # a variable in quoted data: the whole command is unsure
        data = self.bash(f'echo "a $x" > {unsealed}/{ledger[:9]}*')
        data["cwd"] = str(other)
        with self.subTest(unsealed="unsure"):
            self.assertIn("dispatch", self.assertDenied(data))

    def test_a_word_the_shell_builds_with_a_brace_range_still_names_the_seals(self):  # wrgap-u0 judge r3 H2, M2
        """A brace range or a zsh brace class before a glob after the state folder (`{a..a}?`) fits a guarded name
        once the shell expands it: refused in a repository that holds seals, in a write the removal guard reads or
        not; so is a glob fitting another guarded name after a state folder spelled with `$''` or copied into the
        state folder, and a removal naming a seal glob built at run time keeps the seal reason (wrgap-u0 fix pass 3)."""
        self.seals.mkdir(parents=True, exist_ok=True)
        state, name = self.seals.parent, self.seals.name
        names = [n for n, _ in load("hook_read").WIPE_NAMES if n != name]
        head, prev = name[:-2], name[-2]
        globs = [f"{head}{{{prev}..{prev}}}?", f"{head}{{{prev}x}}?"]
        globs += [n[:7] + "{" + n[7] + ".." + n[7] + "}" + n[8] + "*" for n in names]
        writes = ("echo x > {}", "echo x >> {}", "sed -i -e s/a/b/ {}", "perl -pi -e s/a/b/ {}", "touch {}",
                  "mkdir {}")
        cmds = [w.format(f"{state}/{g}") for g in globs for w in writes]
        cmds += [w.format(f"{state}/{globs[0]}") for w in ("rm -rf {}", "mv {} /tmp/away", "chmod 000 {}",
                                                             "cp /tmp/f {}")]
        lists = " ".join("{a,b}" for _ in range(65))  # more lists than the reader expands
        folder = f"{state.parent}/{state.name[:2]}$''{state.name[2:]}"  # the state folder spelled with `$''`
        cmds += [f"echo {lists}; touch {state}/{head}{{{prev},x}}?", f"touch ~+/{state.relative_to(self.proj)}/"
                 f"{globs[0]}/x", f"echo x > {folder}/{names[0][:9]}*", f"cp /tmp/kept/state/{names[0][:9]}* {state}/"]
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertIn("dispatch", self.assertDenied(self.bash(cmd)))
        both = f"rm -rf {state}/{names[0][:9]}* {state}/{head}*$x"  # the seal glob decides the reason
        self.assertIn("dispatch", self.assertDenied(self.bash(both)))

    def test_a_word_the_shell_builds_fitting_no_guarded_name_passes(self):  # wrgap-u0 judge r3 H1, H2
        """Everyday words with braces, empty quotes or a variable pass in a repository that holds seals when they fit
        no guarded name, and a brace range glob after the state folder passes where no seal folder is held."""
        self.seals.mkdir(parents=True, exist_ok=True)
        state, name = self.seals.parent, self.seals.name
        for cmd in (f"echo x > {state}/notes-{{a,b}}.md", f"touch {state}/{{a,b}}.md",
                    f"rm -rf {state}/run-{{1..3}}.log", f"sed -i -e s/a/b/ {state}/notes-{{1..2}}.md",
                    f"mkdir -p {state}/kept-{{a,b}}",
                    f"touch {state}/notes$''.md", f"touch {state}/x-${{n}}.md", f"$EDITOR {state}/notes.md",
                    "r$''m -f /tmp/x.log", "echo x > /tmp/{a,b}*.log"):
            with self.subTest(allowed=cmd):
                self.assertAllowed(self.bash(cmd))
        other = self.tmp / "other"  # a repository with no seal folder
        unsealed = other / state.parent.name / "state"
        unsealed.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        ledger = load("hook_read").WIPE_NAMES[0][0]
        for cmd in (f"touch {unsealed}/{name[:-2]}{{{name[-2]}..{name[-2]}}}?",
                    f"echo x > {unsealed}/{ledger[:7]}{{{ledger[7]}..{ledger[7]}}}{ledger[8]}*"):
            data = self.bash(cmd)
            data["cwd"] = str(other)
            with self.subTest(unsealed=cmd):
                self.assertAllowed(data)

    def test_a_built_word_read_either_way_keeps_the_seal_reason(self):  # wrgap-u0 judge r4 M1, M2, replay r4
        """Each reading of a word the shell builds holds its own case: a brace list after a redirection names a
        guarded glob in the marked reading only, a brace list in a copy target or a glob of the seal folder beside a
        ledger glob keeps the seal reason ahead of the removal guard, a brace list closed inside a name, and a copy
        source built with `$` into the state folder are refused as seal writes (lines the U0 tests did not hold)."""
        self.seals.mkdir(parents=True, exist_ok=True)
        state, name = self.seals.parent, self.seals.name
        head, last = name[:-2], name[-1]
        ledger = load("hook_read").WIPE_NAMES[0][0][:9]
        for label, cmd in (("G1", f"cd /tmp ; echo x > {{b,a/state/{ledger}*/x.json}} ; echo $y"),
                           ("G2", f"echo x > {{b,{state}/{ledger}*/x.json}}"),
                           ("G3", f"git clean -fdx ; cp /tmp/f {{a/state/{head}*,b}}"),
                           ("G4", f"find . -delete ; cp /tmp/f {{a/state/{head}*,b}}"),
                           ("G5", f"echo x > {state}/{head}{{b,?{last}/x}}"),
                           ("G6", f"rm -rf {state}/{ledger}* {state}/{head}?{last}"),
                           ("G7", f"mv {state}/{ledger}* {state}/{head}?{last} /tmp/away"),
                           ("G8", f"c$''p -r /tmp/kept/state/{head}*$x {state}/")):
            with self.subTest(label, cmd=cmd):
                self.assertIn("dispatch", self.assertDenied(self.bash(cmd)))

    def test_a_built_word_fitting_no_guarded_name_is_removed_or_moved(self):  # wrgap-u0 replay r4 (X09)
        """A removal or move of a state folder name built with `$` or a backtick that fits no guarded name passes in a
        repository that holds seals: such a word is not judged by the removal guard (wipe_name)."""
        self.seals.mkdir(parents=True, exist_ok=True)
        state = self.seals.parent
        for label, cmd in (("G9", f"rm -rf {state}/${{n}}-1.md"), ("G10", f"mv {state}/${{n}}-1.md /tmp/away"),
                           ("G11", f"rm -rf {state}/x`true`{{1..2}}-1.md"),
                           ("G12", f"mv {state}/x`true`{{1..2}}-1.md /tmp/away")):
            with self.subTest(label, allowed=cmd):
                self.assertAllowed(self.bash(cmd))

    def test_denials_are_recorded_as_guard_14_and_15(self):
        self.dev_on()
        self.assertDenied(self.write(self.seal))
        self.assertDenied(self.sub(self.bash(f"{self.ENTRY} dispatch close /abs/o.md")))
        self.assertEqual([14, 15], [e.get("guard") for e in self.events() if e.get("kind") == "read_deny"])


class ReadOutputWriteTests(HookReadCase):
    """hookout U2: the read guard writes its output object as ASCII-escaped JSON, so a path the stdout encoding cannot
    write (a lone surrogate, a narrow locale) neither ends the hook nor drops the refusal; and it reads its input as
    UTF-8 where the file system encoding is UTF-8, so a UTF-8 path read under a narrow locale is still found."""

    STRICT = {"PYTHONIOENCODING": "utf-8:strict", "PYTHONUTF8": "1"}  # pinned, never the server's locale
    NARROW = {"PYTHONIOENCODING": "latin-1:strict", "PYTHONUTF8": "1"}

    def run_env(self, data, env, raw=None, drop=()):
        """The hook run with `env` on top and the `drop` names taken out; stdin is `raw` bytes, else `data` with ASCII
        escapes. Bytes come back."""
        stdin = raw if raw is not None else json.dumps(data).encode("utf-8")
        environ = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), **env)
        for name in drop:
            environ.pop(name, None)
        return subprocess.run([sys.executable, str(HOOK), "--root", str(self.root)], input=stdin,
                              capture_output=True, cwd=str(self.proj), env=environ, timeout=60)

    def decided(self, proc):
        """(decision, reason) of one run; asserts exit 0 and an ASCII stdout."""
        self.assertEqual(0, proc.returncode, proc.stderr.decode("utf-8", "replace"))
        text = proc.stdout.decode("utf-8")
        self.assertTrue(text.isascii(), text)
        spec = (json.loads(text) if text.strip() else {}).get("hookSpecificOutput") or {}
        return spec.get("permissionDecision"), spec.get("permissionDecisionReason")

    def test_hookout_report_turn_deny_with_an_unwritable_path_is_given(self):
        for case, name, env in (("ctl", "x", self.STRICT), ("udcff", "\udcff", self.STRICT),
                                ("korean", chr(0xD55C), self.NARROW)):
            with self.subTest(case=case):
                self.setUp()
                self.lean_on()
                data = self.read("/nonexistent/f" + name)
                marker = self.root / "report-turn" / f"{data['session_id']}.json"
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.write_text(json.dumps({"at": time.time()}), encoding="utf-8")
                decision, reason = self.decided(self.run_env(data, env))
                self.assertEqual("deny", decision, reason)
                self.assertIn("/nonexistent/f" + name, reason)

    def test_hookout_size_deny_with_a_utf8_path_under_a_narrow_stdin(self):
        for case, folder in (("ctl", "ascii"), ("korean", chr(0xD55C) + chr(0xAE00))):
            with self.subTest(case=case):
                self.setUp()
                self.lean_on()
                big = self.text_file(f"{folder}/big.txt", 5000, width=20)
                data = self.read(big)
                raw = json.dumps(data, ensure_ascii=False).encode("utf-8")  # raw UTF-8 bytes, no escapes
                decision, reason = self.decided(self.run_env(data, self.NARROW, raw=raw))
                self.assertEqual("deny", decision, reason)
                self.assertIn("Read denied", reason)
                self.assertIn(str(big), reason)

    def test_hookout_a_broken_state_module_keeps_a_subagent_call_refused(self):
        # input preparation that raises must not end the hook: the plain read goes on and judged() refuses the call
        for case, broken in (("ctl", False), ("broken", True)):
            with self.subTest(case=case):
                self.setUp()
                scripts = self.tmp / "scripts"
                shutil.copytree(SCRIPTS, scripts)
                shutil.copytree(ROOT / "baseline", self.tmp / "baseline")  # placed-u1: an install ships baseline/ too
                if broken:
                    (scripts / "devenv_state.py").write_text('raise RuntimeError("broken")\n', encoding="utf-8")
                data = dict(self.payload("write", file_path=str(self.root / "lean-mode.json")), agent_id="a1")
                environ = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), **self.STRICT)
                proc = subprocess.run([sys.executable, str(scripts / "hook_read.py"), "--root", str(self.root)],
                                      input=json.dumps(data).encode("utf-8"), capture_output=True,
                                      cwd=str(self.proj), env=environ, timeout=60)
                decision, reason = self.decided(proc)
                if broken:
                    self.assertEqual("deny", decision, reason)
                    self.assertIn("could not be judged", reason)
                else:  # order leanon: the state file is guarded whether lean mode is on or off
                    self.assertEqual("deny", decision, reason)
                    self.assertNotIn("could not be judged", reason)

    def test_hookout_a_non_utf8_input_byte_is_read_as_before(self):
        # UTF-8 mode reads stdin with surrogateescape; setting it to UTF-8 keeps that handler, so a byte that is not
        # UTF-8 is read as before instead of ending the hook
        for case, name in (("ctl", "x"), ("udcff", chr(0xDCFF))):
            with self.subTest(case=case):
                self.setUp()
                self.lean_on()
                data = self.read("/nonexistent/f" + name)
                marker = self.root / "report-turn" / f"{data['session_id']}.json"
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.write_text(json.dumps({"at": time.time()}), encoding="utf-8")
                raw = json.dumps(data, ensure_ascii=False).encode("utf-8", "surrogateescape")
                proc = self.run_env(data, {"PYTHONUTF8": "1"}, raw=raw, drop=("PYTHONIOENCODING",))
                decision, reason = self.decided(proc)
                self.assertEqual("deny", decision, reason)
                self.assertIn("/nonexistent/f" + name, reason)


class SubagentBackgroundBashTests(HookReadCase):
    """Order lanebg: a subagent Bash call with `run_in_background` set is refused (counter `guard` 20), lean mode on
    or off; a main session call and a subagent call without the flag are decided as before."""

    COMMANDS = ("ls -la", "make test")

    def bash_call(self, command, agent=None, **flag):
        data = self.bash(command)
        data["tool_input"].update(flag)
        if agent is not None:
            data["agent_id"] = agent
        return data

    def reason(self):
        return load("hook_read").SUBAGENT_BACKGROUND_REASON

    def test_a_subagent_background_call_is_refused_with_the_fixed_reason(self):  # (a)
        self.lean_on()
        self.dev_on()  # events are recorded in developer mode only
        for cmd in self.COMMANDS:
            with self.subTest(cmd=cmd):
                reason = self.assertDenied(self.bash_call(cmd, "a0123456789abcdef", run_in_background=True))
                self.assertEqual(self.reason(), reason)
                self.assertNotIn(cmd, reason)
        self.assertEqual([20, 20], [e.get("guard") for e in self.events() if e.get("kind") == "read_deny"])

    def test_b_a_subagent_call_without_the_flag_is_decided_as_before(self):  # (b)
        self.lean_on()
        self.dev_on()  # events are recorded in developer mode only
        for flag in ({}, {"run_in_background": False}, {"run_in_background": None}):
            for cmd in self.COMMANDS:
                with self.subTest(cmd=cmd, flag=flag):
                    self.assertAllowed(self.bash_call(cmd, "a0123456789abcdef", **flag))
        self.assertEqual([], self.events())

    def test_c_a_main_session_background_call_is_decided_as_before(self):  # (c)
        self.lean_on()
        self.dev_on()  # events are recorded in developer mode only
        for agent in (None, ""):
            for cmd in self.COMMANDS:
                with self.subTest(cmd=cmd, agent=agent):
                    self.assertAllowed(self.bash_call(cmd, agent, run_in_background=True))
        self.assertEqual([], self.events())

    def test_d_lean_off_does_not_lift_the_refusal(self):  # (d)
        devenv_state.lean_set(False, str(self.proj), root=self.root)
        reason = self.assertDenied(self.bash_call("ls -la", "a0123456789abcdef", run_in_background=True))
        self.assertEqual(self.reason(), reason)

    def test_e_a_true_value_that_is_not_a_bool_is_refused(self):  # (e)
        for value in ("true", "false", 1, ["x"], {"a": 1}):
            with self.subTest(value=value):
                reason = self.assertDenied(self.bash_call("ls -la", "a0123456789abcdef", run_in_background=value))
                self.assertEqual(self.reason(), reason)

    def test_the_reason_says_what_why_and_how(self):
        reason = self.reason()
        self.assertTrue(reason.startswith("[devenv] Denied: "), reason)
        for words in ("subagent", "run_in_background", "not woken", "foreground", "timeout", "before you return"):
            with self.subTest(words=words):
                self.assertIn(words, reason)


class RunnerFilesGuardTests(HookReadCase):
    """The outside second-judgment order, decision 3a with its fix pass 1: the cross-verify runner's hash-chained
    ledger `<stem>-xv-ledger.jsonl` is what `review record` checks a second judgment on the outside review tool
    against, so no session (main or subagent) changes it with Write, Edit or a Bash write (counter `guard` 21); reads
    pass, and so do the runner's stage outputs `<stem>-xv-<tool>-<k>.md` (the skill renames an output it did not
    accept) and files whose names only look alike. The tool's name is the runner's own (cross_critic.TOOL)."""

    TOOL = load("cross_critic").TOOL
    SUB = "a0123456789abcdef"

    def setUp(self):
        super().setUp()
        subprocess.run(["git", "init", "-q", str(self.proj)], check=True)
        self.area = self.proj / ".improve" / "engine"
        self.area.mkdir(parents=True)
        self.ledger = self.area / "x-judge-xv-ledger.jsonl"
        self.out = self.area / f"x-judge-xv-{self.TOOL}-1.md"

    def write(self, path, agent=None):
        data = self.payload("write", file_path=str(path), content="x\n")
        if agent:
            data["agent_id"] = agent
        return data

    def edit(self, path, agent=None):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("old\n", encoding="utf-8")
        data = self.payload("edit", file_path=str(path), old_string="old", new_string="new")
        if agent:
            data["agent_id"] = agent
        return data

    def sub_bash(self, command):
        data = self.bash(command)
        data["agent_id"] = self.SUB
        return data

    def test_write_and_edit_of_the_ledger_are_denied_in_every_session(self):
        elsewhere = self.tmp / "elsewhere" / "y-xv-ledger.jsonl"  # any folder: the name is the runner's
        for data in (self.write(self.ledger), self.edit(self.ledger), self.write(self.ledger, self.SUB),
                     self.edit(self.ledger, self.SUB), self.write(elsewhere),
                     self.write(self.area / "X-JUDGE-XV-LEDGER.JSONL")):
            with self.subTest(path=data["tool_input"]["file_path"], agent=data.get("agent_id")):
                reason = self.assertDenied(data)
                self.assertIn("only the cross-verify runner writes", reason)

    def test_a_ledger_in_the_runner_dot_folder_is_guarded_too(self):
        """Fix pass 2: the runner's area is `<verdict folder>/.xv`; the guard matches the name, so it holds there."""
        ledger = self.area / ".xv" / "x-judge-xv-ledger.jsonl"
        for data in (self.write(ledger), self.edit(ledger), self.write(ledger, self.SUB),
                     self.bash("echo '{}' >> .improve/engine/.xv/x-judge-xv-ledger.jsonl"),
                     self.sub_bash("rm .improve/engine/.xv/x-judge-xv-ledger.jsonl")):
            with self.subTest(data=data["tool_input"]):
                self.assertDenied(data)
        self.assertAllowed(self.bash("cat .improve/engine/.xv/x-judge-xv-ledger.jsonl"))
        self.assertAllowed(self.write(self.area / ".xv" / f"x-judge-xv-{self.TOOL}-1.md"))

    def test_bash_writes_removals_and_moves_of_the_ledger_are_denied(self):
        ledger = ".improve/engine/x-judge-xv-ledger.jsonl"
        for cmd in (f"echo '{{}}' >> {ledger}", f"cp /tmp/forged.jsonl {ledger}", f"mv /tmp/forged.jsonl {self.ledger}",
                    f"tee {ledger} < /tmp/forged.jsonl", f"sed -i '' 1d {ledger}", f"rm {ledger}",
                    f"truncate -s 0 {ledger}", f"mv {ledger} /tmp/away.jsonl",
                    "cp /tmp/forged.jsonl .improve/engine/x-judge-xv-led*", "rm .improve/engine/x-judge-xv-*"):
            for data in (self.bash(cmd), self.sub_bash(cmd)):
                with self.subTest(cmd=cmd, agent=data.get("agent_id")):
                    reason = self.assertDenied(data)
                    if "agent_id" not in data:
                        self.assertIn("only the cross-verify runner writes", reason)

    def test_the_stage_outputs_reads_the_runner_and_look_alike_names_pass(self):
        out = f".improve/engine/x-judge-xv-{self.TOOL}-1.md"
        for cmd in (f"mv {out} .improve/engine/x-judge-xv-{self.TOOL}-1.rej1.md",  # the skill's rename
                    f"printf 'pass\\n' > {out}", f"rm {out}", f"cp /tmp/x.md .improve/engine/x-judge-xv-*-1.md",
                    f"cat {out}", "head -3 .improve/engine/x-judge-xv-ledger.jsonl",
                    "grep attempt-end .improve/engine/x-judge-xv-ledger.jsonl", f"cp {out} /tmp/copy.md",
                    "uv run --no-project python scripts/cross_verify_run.py call --area .improve/engine "
                    "--name x-judge --stage 1 --model m --effort e",
                    "echo x > .improve/engine/x-judge-xv-claude-1.md", "rm .improve/engine/x-judge-xv-ledger.lock",
                    f"echo x > .improve/engine/x-judge-xv-{self.TOOL}-1.md.bak",
                    "echo x > .improve/engine/x-judge-xv-ledger.jsonl.old"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash(cmd))
        for data in (self.write(self.out), self.edit(self.out), self.write(self.out, self.SUB)):
            with self.subTest(path=data["tool_input"]["file_path"], agent=data.get("agent_id")):
                self.assertAllowed(data)
        for name in ("x-judge-xv-claude-1.md", f"x-judge-xv-{self.TOOL}-1.rej1.md", f"x-judge-xv-{self.TOOL}.md",
                     f"x-judge-xv-S1-{self.TOOL}-a1-answer.md", "x-judge-xv-draft.md", "x-judge-xv-ledger.json",
                     "x-judge-verdict.md"):
            with self.subTest(name=name):
                self.assertAllowed(self.write(self.area / name))


if __name__ == "__main__":
    unittest.main()
